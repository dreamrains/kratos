"""Stop-target binding on the normal HTTP entry.

The interrupt interface requires the actual ``turn_id``. A stop that names an
earlier turn must be reported ``stale`` and must not end the run that replaced
it; a stop that names the current turn still cancels it and persists
``cancelled``.
"""
import json
import threading
import pytest


from tests.test_shared_contract_normal_chains import _Main, _app
from tests.test_trusted_publication_semantics import engine  # noqa: F401


class BlockingMain(_Main):
    """Hold the main model inside the first round until the test releases it."""

    def __init__(self):
        super().__init__([], [])
        self.entered = threading.Event()
        self.release = threading.Event()

    def chat(self, messages, system='', tools=None, **kwargs):
        self.entered.set()
        assert self.release.wait(60), 'blocking main author was never released'
        return super().chat(messages, system=system, tools=tools, **kwargs)


def _turn(app, sid, message, results, key):
    try:
        with app.test_client() as client:
            response = client.post('/api/chat', json={'session_id': sid, 'message': message})
            results[key] = response.get_data(as_text=True)
    except BaseException as exc:  # noqa: BLE001 - the witness reports it
        results[key + '_error'] = repr(exc)


def _event(body, name):
    for block in (body or '').split('\n\n'):
        if block.startswith('event: ' + name):
            return json.loads(block.split('\ndata: ', 1)[1])
    return None


def _run_state(http, sid):
    return http.get('/api/sessions/' + sid + '/run-state').get_json()


def _stopped_turn(app, sid, main):
    """Run one turn and stop it through the interface; return its turn id."""
    main.entered.clear()
    main.release.clear()
    result = {}
    thread = threading.Thread(target=_turn, args=(app, sid, '第一轮问题。', result, 'body'))
    thread.start()
    assert main.entered.wait(60), ('turn never reached the main model', result)
    with app.test_client() as http:
        turn_id = _run_state(http, sid)['turn_id']
        stop = http.post('/api/chat/interrupt', json={'session_id': sid, 'turn_id': turn_id})
        assert stop.get_json()['status'] == 'cancelling', stop.get_json()
    main.release.set()
    thread.join(60)
    assert not thread.is_alive(), ('turn did not finish', result)
    assert _event(result['body'], 'turn_end')['status'] == 'cancelled', result
    return turn_id


def test_late_stop_from_a_previous_turn_does_not_end_the_next_turn(engine):
    cfg, app, manager, main = _fresh(engine)
    sid = 'stop_target_binding'
    earlier_turn = _stopped_turn(app, sid, main)

    main.entered.clear()
    main.release.clear()
    second = {}
    thread = threading.Thread(target=_turn, args=(app, sid, '第二轮问题。', second, 'body'))
    thread.start()
    assert main.entered.wait(60), ('turn B never reached the main model', second)

    with app.test_client() as http:
        live = _run_state(http, sid)
        assert live['turn_id'] != earlier_turn
        late = http.post('/api/chat/interrupt',
                         json={'session_id': sid, 'turn_id': earlier_turn})
        late_body = late.get_json()
    assert late_body['status'] == 'stale', late_body
    assert late_body['run_state']['turn_id'] == live['turn_id'], late_body
    assert late_body['run_state']['status'] == 'running', late_body

    main.release.set()
    thread.join(60)
    assert not thread.is_alive(), ('turn B did not finish', second)
    end = _event(second['body'], 'turn_end')
    assert end['status'] != 'cancelled', {
        'meaning': 'a late stop that named an earlier turn ended the next turn',
        'turn_b': second['body'], 'late_stop': late_body,
    }
    with app.test_client() as http:
        assert _run_state(http, sid)['status'] != 'cancelled'
    assert cfg is not None


def _fresh(engine):
    _, cfg = engine
    main = BlockingMain()
    app, manager = _app(main, object())
    return cfg, app, manager, main


@pytest.mark.parametrize('target', [None, ''])
def test_identity_free_stop_cannot_interrupt_the_current_run(engine, target):
    cfg, app, manager, _ = _fresh(engine)
    sid = 'stop_requires_identity'
    loop = manager.get_or_create(session_id=sid)
    manager.runs.begin(sid, 'current')
    path = cfg.sessions_resolved / 'session-history.sqlite3'
    before = path.read_bytes()
    payload = {'session_id':sid}
    if target is not None:
        payload['turn_id'] = target
    with app.test_client() as http:
        result = http.post('/api/chat/interrupt', json=payload).get_json()
    assert result['status'] == 'stale'
    assert result['run_state']['turn_id'] == 'current' and result['run_state']['status'] == 'running'
    assert not loop._interrupt_event.is_set() and path.read_bytes() == before
    manager.runs.finish(sid, 'current', 'completed')


def test_stop_naming_the_current_turn_cancels_it_and_persists_cancelled(engine):
    cfg, app, manager, main = _fresh(engine)
    sid = 'stop_target_binding_current'
    result = {}
    thread = threading.Thread(target=_turn, args=(app, sid, '第一轮问题。', result, 'body'))
    thread.start()
    assert main.entered.wait(60), ('turn never reached the main model', result)

    with app.test_client() as http:
        turn_id = _run_state(http, sid)['turn_id']
        stop = http.post('/api/chat/interrupt', json={'session_id': sid, 'turn_id': turn_id})
        body = stop.get_json()
        assert body['status'] == 'cancelling', body
        assert body['run_state']['turn_id'] == turn_id, body
        assert body['run_state']['status'] == 'cancelling', body
        # A repeated stop for the same turn stays idempotent.
        repeated = http.post('/api/chat/interrupt',
                             json={'session_id': sid, 'turn_id': turn_id}).get_json()
        assert repeated['status'] == 'cancelling', repeated
        assert repeated['run_state']['turn_id'] == turn_id, repeated

    main.release.set()
    thread.join(60)
    assert not thread.is_alive(), ('turn did not finish', result)
    assert _event(result['body'], 'turn_end')['status'] == 'cancelled', result
    with app.test_client() as http:
        durable = _run_state(http, sid)
    assert durable['status'] == 'cancelled', durable
    assert durable['turn_id'] == turn_id, durable
    assert cfg is not None


def test_stop_paused_before_atomic_admission_cannot_cancel_replacement(engine, monkeypatch):
    """A ends and B starts while A's real HTTP stop is waiting for admission."""
    _, app, manager, main = _fresh(engine)
    sid = 'stop_atomic_replacement'
    first, stop, second = {}, {}, {}
    a = threading.Thread(target=_turn, args=(app, sid, 'A', first, 'body'))
    a.start()
    assert main.entered.wait(60)
    with app.test_client() as http:
        old = _run_state(http, sid)['turn_id']
    entered, release = threading.Event(), threading.Event()
    actual = manager.runs.request_stop

    def delayed(*args, **kwargs):
        entered.set()
        assert release.wait(60)
        return actual(*args, **kwargs)
    monkeypatch.setattr(manager.runs, 'request_stop', delayed)

    def stopping():
        with app.test_client() as http:
            stop.update(http.post('/api/chat/interrupt', json={'session_id': sid, 'turn_id': old}).get_json())
    worker = threading.Thread(target=stopping)
    worker.start()
    assert entered.wait(60)
    main.release.set()
    a.join(60)
    assert not a.is_alive()
    main.entered.clear()
    main.release.clear()
    b = threading.Thread(target=_turn, args=(app, sid, 'B', second, 'body'))
    b.start()
    assert main.entered.wait(60)
    release.set()
    worker.join(60)
    assert not worker.is_alive() and stop['status'] == 'stale', stop
    assert not manager.get(sid)._interrupt_event.is_set()
    main.release.set()
    b.join(60)
    assert not b.is_alive()
    assert _event(second['body'], 'turn_end')['status'] == 'completed', second
    with app.test_client() as http:
        assert _run_state(http, sid)['status'] == 'completed'


def test_stop_identity_check_and_signal_hold_the_begin_finish_boundary(engine):
    from data_agent.session.run_state import RunStates
    runs = RunStates()
    sid = 'stop_atomic_signal'
    signal, released, switching, switched = (threading.Event() for _ in range(4))
    shared = threading.Event()
    runs.begin(sid, 'A')

    def interrupt():
        signal.set()
        assert released.wait(60)
        shared.set()
    stop = threading.Thread(target=lambda: runs.request_stop(sid, 'A', interrupt))
    stop.start()
    assert signal.wait(60)

    def replace():
        switching.set()
        runs.finish(sid, 'A', 'cancelled')
        runs.begin(sid, 'B', prepare=shared.clear)
        switched.set()
    replacement = threading.Thread(target=replace)
    replacement.start()
    assert switching.wait(60)
    assert not switched.wait(.05), 'finish/begin escaped the stop identity lock'
    released.set()
    stop.join(60)
    replacement.join(60)
    assert not stop.is_alive() and not replacement.is_alive()
    assert switched.is_set() and not shared.is_set()
    assert runs.snapshot(sid)['turn_id'] == 'B' and runs.snapshot(sid)['status'] == 'running'
