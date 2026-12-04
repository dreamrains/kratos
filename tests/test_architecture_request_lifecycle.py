from __future__ import annotations
from tests.support.publication_runtime import _NativeProductModel

import json
import threading
import time
from types import SimpleNamespace as NS

import pytest

from data_agent.llm.client import LLMClient
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import native_operation_request,native_tool_receipt
from tests.support.publication_inputs import persist_original_data


def test_provider_request_has_a_host_wall_clock_deadline_without_retrying_inflight_work():
    calls = []
    release = threading.Event()

    def stalled_transport(**kwargs):
        calls.append(kwargs)
        release.wait(1)

    client = LLMClient(model_id="test/model", timeout=0.05, transport=stalled_transport)
    started = time.monotonic()
    with pytest.raises(TimeoutError, match="host wall-clock deadline"):
        client.chat([])
    elapsed = time.monotonic() - started
    release.set()

    assert elapsed < 0.5
    assert len(calls) == 1


def test_default_silent_truncation_is_one_request_not_a_budget_upgrade():
    calls = []
    def transport(**kw):
        calls.append(kw)
        return NS(choices=[NS(message=NS(content="", tool_calls=None), finish_reason="length")])
    result = LLMClient(model_id="test/model", max_tokens=2000, transport=transport).chat([])
    assert result.finish_reason == "length"
    assert len(calls) == 1 and calls[0]["max_tokens"] == 2000 and calls[0]["num_retries"] == 0


def test_evidence_nested_parameter_errors_precede_missing_receipts(engine):
    loop,_=engine
    native_operation_request(loop,"保存fit注解；真实嵌套tool_calls和confidence错误应先准确拒绝，不虚构回执。",["record_evidence_record"])
    payload = dict(claim="fit", dataset="retention", method="power", tool_calls="curve_fitting, run_python",
                   result_summary="fit", limitations=[], confidence="高")
    from data_agent.tools.evidence_input import validate_input
    error=validate_input(payload)
    assert error['error_type']=='invalid_evidence_arguments'
    assert {item['path'] for item in error['details']}=={'record_json.tool_calls','record_json.confidence'}
    # The registered entry rejects the same two fields before a producer or receipt lookup.
    receipt,result=native_tool_receipt(loop,'automatic','record_evidence_record',{'record_json':json.dumps(payload,ensure_ascii=False)})
    assert not receipt and not loop.context.analysis_state.evidence_records
    assert result['error_type']=='invalid_tool_arguments' and result['phase']=='admission'
    assert {tuple(item['path']) for item in json.loads(result['error'])}=={('record_json','tool_calls'),('record_json','confidence')}


def test_artifact_references_resolve_with_session_isolation(tmp_path):
    from data_agent.session.artifact_paths import resolve_reference
    project, sessions = tmp_path / "project", tmp_path / "isolated_sessions"
    options = dict(project=project, sessions=sessions, session_id="own")
    expected = sessions / "own" / "tool_outputs" / "call_detail.json"
    assert resolve_reference("tool_outputs/call_detail.json", **options) == expected
    assert resolve_reference("sessions/own/tool_outputs/call_detail.json", **options) == expected
    for reference in ["sessions/other/tool_outputs/call_detail.json", "tool_outputs/../conversation.json", str(sessions / "other" / "output" / "a")]:
        with pytest.raises(ValueError):
            resolve_reference(reference, **options)


def test_error_event_cannot_end_as_completed(tmp_path, monkeypatch):
    from data_agent.web.blueprints import chat
    from data_agent.web.event_bus import EventQueue
    from data_agent.session import run_state
    monkeypatch.setattr("data_agent.session.history._sessions_dir", lambda: tmp_path)
    monkeypatch.setattr(chat, "_token_usage", lambda loop: None)
    runs = run_state.RunStates()
    from data_agent.agent.execution import TurnExecution
    from threading import Event

    saved = []
    loop = NS(session_id="one", messages=[], _interrupt_event=Event(), _auto_save=lambda: saved.append(True))
    execution = TurnExecution(loop, runs, runs.begin("one", "turn"))
    eq = EventQueue()
    chat._feed_events(eq, loop, "turn", execution.stream(iter([{"type": "error", "message": "Provider failed"}])), runs)
    text = "".join(eq.iter())
    assert '"status": "failed"' in text and '"status": "completed"' not in text
    assert runs.snapshot("one")["status"] == "failed"
    assert loop.messages[-1]["content"] == runs.snapshot("one")["notice"]
    assert "Provider failed" not in loop.messages[-1]["content"]
    assert loop.messages[-2]["execution_error"]["messages"] == ["Provider failed"]
    assert saved


def test_cancelling_stays_busy_until_terminal_state(tmp_path, monkeypatch):
    from data_agent.session import run_state
    monkeypatch.setattr("data_agent.session.history._sessions_dir", lambda: tmp_path)
    runs = run_state.RunStates()
    runs.begin("one", "turn1")
    runs.request_stop("one", "turn1", lambda: None)
    with pytest.raises(run_state.SessionBusy):
        runs.begin("one", "turn2")
    runs.finish("one", "turn1", "cancelled")
    assert run_state.RunStates().snapshot("one")["status"] == "cancelled"
    runs.begin("one", "turn2")
    observer = run_state.RunStates()
    assert observer.snapshot("one")["status"] == "running"
    runs.finish("one", "turn2", "completed")


def test_failed_annotation_keeps_error_budget_and_corrected_arguments_can_recover():
    from data_agent.agent.execution_control import TurnExecutionState
    state = TurnExecutionState()
    state.record_tool_call("run_python", {})
    state.record_tool_success()
    state.record_tool_call("record_evidence_record", {"bad": 1})
    state.record_tool_error("record_evidence_record", {"bad": 1}, "invalid args")
    assert not hasattr(state,"pending_fallback_resolution")
    state.consecutive_errors = 3
    state.ensure_can_call("record_evidence_record", {"corrected": True})
    state.record_tool_call("record_evidence_record", {"corrected": True})
    state.record_tool_success()
    assert not hasattr(state,"pending_fallback_resolution")


@pytest.mark.parametrize('interrupt', [False, True])
def test_sandbox_timeout_leaves_no_running_child(interrupt):
    import multiprocessing
    import time
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.tools.sandbox import _execute_isolated
    before = {child.pid for child in multiprocessing.active_children()}
    started = time.monotonic()
    if interrupt:
        with pytest.raises(ContractError) as cancelled:
            _execute_isolated('sum(range(10000000000))', 30, {}, lambda: time.monotonic() - started >= 0.1)
        assert cancelled.value.code == 'cancelled' and time.monotonic() - started < 10
    else:
        with pytest.raises(TimeoutError):
            _execute_isolated('sum(range(10000000000))', 0.1, {})
    assert {child.pid for child in multiprocessing.active_children()} == before


def test_sandbox_process_can_only_read_its_dataset_snapshot():
    import pandas as pd
    from data_agent.tools.sandbox import _execute_isolated
    out, result, typed, status, reads = _execute_isolated("get_dataset('own')['value'].sum()", 15, {"own": pd.DataFrame({"value": [2, 3]})})
    assert result == "5"
    assert (typed, status, reads) == (5, "available", ["own"])
    _, rejected, _, _, rejected_reads = _execute_isolated("get_dataset('other')", 15, {"own": pd.DataFrame({"value": [2, 3]})})
    assert "dataset_outside_current_task_scope" in rejected
    assert rejected_reads == []


def test_curve_chart_uses_receipted_values_and_rejects_modified_details(tmp_path, monkeypatch):
    import pandas as pd
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.config import get_config
    from data_agent.tools.result_reference import load_result_reference
    monkeypatch.setattr(get_config(), "sessions_dir", tmp_path / "sessions")
    loop = AgentLoop(client=object(), auxiliary_llm_client=_NativeProductModel('',None,None,{},[]), session_id="curve-result")
    persist_original_data(loop,"retention",pd.DataFrame({"x":range(1,7),"y":[.5,.3,.24,.18,.15,.14]}))
    with use_agent_context(loop.context):
        native_operation_request(loop,'拟合retention原x/y六观测并核原拟合曲线；不借事后手建回执授方法。',['curve_fitting'])
        rid,result=native_tool_receipt(loop,'registry','curve_fitting',{'name':'retention','x_col':'x','y_col':'y'},result_kind='tool')
        assert rid
        reference = loop.context.analysis_state.tool_receipts[-1]["detail_ref"]["path"]
        payload, binding = load_result_reference(reference)
        assert payload["chart_data"][0]["actual"] == 0.5
        best = payload["fits"][0]
        assert [row[best["family"] + "_fit"] for row in payload["chart_data"]] == best["predicted"]
        path = tmp_path / "sessions" / "curve-result" / reference
        changed = json.loads(path.read_text(encoding="utf-8"))
        changed["chart_data"][0]["actual"] = 0
        path.write_text(json.dumps(changed), encoding="utf-8")
        from data_agent.agent.publication.contracts import ContractError
        with pytest.raises(ContractError) as rejected:
            load_result_reference(reference)
        assert rejected.value.code=='result_file_digest'
