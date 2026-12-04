"""运行状态的冷读、孤儿恢复及过期尝试隔离。"""

import json
import pytest

from data_agent.session.run_state import RunStates, read_durable_run


def _seed_run_state(tmp_path, sid="s1", status="running", turn_id="t1"):
    directory = tmp_path / sid
    directory.mkdir(parents=True)
    (directory / "run_state.json").write_text(
        json.dumps({
            "turn_id": turn_id, "status": status, "session_id": sid,
            "updated_at": "2026-09-05T16:08:29+00:00",
        }),
        encoding="utf-8",
    )
    return directory


def _runs(tmp_path, monkeypatch):
    monkeypatch.setattr("data_agent.session.history._sessions_dir", lambda: tmp_path)
    return RunStates()


def test_orphan_running_state_is_healed_on_disk(tmp_path, monkeypatch):
    directory = _seed_run_state(tmp_path, status="running")
    original = (directory / "run_state.json").read_bytes()
    runs = _runs(tmp_path, monkeypatch)
    assert runs.snapshot("s1") == {}
    runs._write("s1", {"turn_id": "t1", "request_id": "msg_original", "status": "running"})

    snap = runs.snapshot("s1")

    assert snap["status"] == "unknown"
    assert snap["request_id"] == "msg_original"
    assert snap["reason"] == "runtime_restarted"
    healed = read_durable_run("s1")
    assert healed["status"] == "unknown"
    assert healed["reason"] == "runtime_restarted"
    assert (directory / "run_state.json").read_bytes() == original


def test_active_running_state_is_not_healed(tmp_path, monkeypatch):
    directory = _seed_run_state(tmp_path, status="completed")
    runs = _runs(tmp_path, monkeypatch)
    runs.begin("s1", "t2")  # begin 覆盖磁盘为 running 并持有内存态

    snap = runs.snapshot("s1")

    assert snap["status"] == "running"
    on_disk = read_durable_run("s1")
    assert on_disk["status"] == "running"
    assert "reason" not in on_disk
    assert json.loads((directory / "run_state.json").read_bytes())["status"] == "completed"


def test_terminal_state_is_returned_untouched(tmp_path, monkeypatch):
    _seed_run_state(tmp_path, status="failed")
    runs = _runs(tmp_path, monkeypatch)
    runs._write("s1", {"turn_id": "t1", "request_id": "msg_original", "status": "failed"})

    snap = runs.snapshot("s1")

    assert snap["status"] == "failed"
    assert "reason" not in snap



def test_shared_admission_busy_rejects_without_rewriting_original_run(tmp_path,monkeypatch):
    import pytest
    from data_agent.session.run_state import SessionBusy
    runs=_runs(tmp_path,monkeypatch);runs.begin('s1','original');path=tmp_path/'session-history.sqlite3';original=path.read_bytes()
    observer = RunStates()
    for status in ('running','cancelling'):
        if status=='cancelling':runs.request_stop('s1', 'original', lambda: None);original=path.read_bytes()
        with pytest.raises(SessionBusy):runs.begin('s1','overlap')
        with pytest.raises(SessionBusy):observer.begin('s1','overlap')
        assert observer.snapshot('s1')['status'] == status
        assert path.read_bytes()==original and runs.snapshot('s1')['turn_id']=='original'
    runs.begin('s2','independent');runs.finish('s2','independent','completed')
    runs.finish('s1','original','completed');assert runs.begin('s1','after')['turn_id']=='after'


@pytest.mark.parametrize('late_status',['completed','failed','cancelled','unknown','suspended'])
def test_late_finish_cannot_replace_a_newer_terminal_or_repeat_finalization(tmp_path,monkeypatch,late_status):
    from data_agent.session.run_state import StaleRun
    runs=_runs(tmp_path,monkeypatch)
    runs.begin('s1','old');runs.finish('s1','old','completed')
    runs.begin('s1','new');current=runs.finish('s1','new','completed',notice='Current delivery retained')
    path = tmp_path / "session-history.sqlite3"
    original = path.read_bytes()
    with pytest.raises(StaleRun):
        runs.finish("s1", "old", late_status, notice="Must not be written")
    with pytest.raises(StaleRun):
        runs.finish("s1", "new", late_status, notice="Must not be written")
    assert path.read_bytes() == original
    assert runs.finish('s1','new','completed')==current and path.read_bytes()==original
    assert RunStates().snapshot('s1')==current


def test_current_finalization_holds_begin_boundary_until_history_work_closes(tmp_path, monkeypatch):
    from threading import Event, Thread
    from types import SimpleNamespace

    from data_agent.agent.execution import TurnExecution
    from data_agent.session.run_state import SessionBusy

    runs = _runs(tmp_path, monkeypatch)
    entered, released = Event(), Event()

    def save():
        entered.set()
        assert released.wait(5)

    loop = SimpleNamespace(session_id="s1", messages=[], _interrupt_event=Event(), _auto_save=save)
    execution = TurnExecution(loop, runs, runs.begin("s1", "current"))
    ending = Thread(target=execution.finish)
    ending.start()
    try:
        assert entered.wait(5)
        with pytest.raises(SessionBusy):
            RunStates().begin("s1", "next")
    finally:
        released.set()
        ending.join(5)
    assert not ending.is_alive()
    assert runs.snapshot("s1")["status"] == "failed"
    assert runs.begin("s1", "next")["turn_id"] == "next"
    runs.finish("s1", "next", "completed")


def test_orphaned_running_record_cannot_be_finished_by_a_new_manager(tmp_path,monkeypatch):
    from data_agent.session.run_state import StaleRun
    directory=_seed_run_state(tmp_path);runs=_runs(tmp_path,monkeypatch)
    original=(directory/'run_state.json').read_bytes()
    runs._write("s1", {"turn_id": "t1", "request_id": "msg_original", "status": "running"})
    with pytest.raises(StaleRun):runs.finish('s1','t1','completed')
    assert (directory/'run_state.json').read_bytes()==original
    assert runs.snapshot('s1')['status']=='unknown'


def test_old_sse_tail_cannot_append_history_after_replacement_finished(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from data_agent.web.blueprints import chat
    from data_agent.web.event_bus import EventQueue
    runs=_runs(tmp_path,monkeypatch)
    runs.begin('s1','old');runs.finish('s1','old','completed')
    runs.begin('s1','new');runs.finish('s1','new','completed')
    path=tmp_path/'session-history.sqlite3';original=path.read_bytes();saved=[]
    messages=[{'role':'user','content':'The current original question'}]
    loop=SimpleNamespace(session_id='s1',messages=list(messages),_auto_save=lambda:saved.append(True))
    eq=EventQueue()
    chat._feed_events(eq,loop,'old',iter(()),runs)
    assert ''.join(eq.iter())=='' and saved==[] and loop.messages==messages
    assert path.read_bytes()==original and runs.snapshot('s1')['turn_id']=='new'
