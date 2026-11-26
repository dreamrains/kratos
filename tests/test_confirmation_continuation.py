from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
from tests.support.publication_runtime import is_publication_review
from copy import deepcopy
import json

import pytest

from data_agent.agent.confirmation.continuation import (
    ContinuationIntegrityError,
    ContinuationRecord,
    ContinuationStatus,
    ContinuationStore,
)


def _continuation(**overrides):
    values = {
        "confirmation_id": "cf_metric_1",
        "session_id": "session_1",
        "turn_id": "turn_1",
        "message_version": 12,
        "completed_tool_call_ids": ("tool_1", "tool_2"),
        "blocked_operation": "period_compare",
        "request_identity": "sha256:request",
        "status": ContinuationStatus.SUSPENDED,
    }
    values.update(overrides)
    return ContinuationRecord(**values)


def test_continuation_round_trip_preserves_completed_tools(tmp_path):
    store = ContinuationStore(tmp_path, "session_1")
    continuation = _continuation()

    store.save(continuation)

    assert store.load("cf_metric_1") == continuation


def test_continuation_rejects_duplicate_completed_tool_ids():
    with pytest.raises(ValueError, match="unique"):
        _continuation(completed_tool_call_ids=("tool_1", "tool_1"))


def test_continuation_detects_payload_tampering(tmp_path):
    store = ContinuationStore(tmp_path, "session_1")
    store.save(_continuation())
    path = store.path_for("cf_metric_1")
    envelope = json.loads(path.read_text(encoding="utf-8"))
    envelope["payload"]["message_version"] = 99
    path.write_text(json.dumps(envelope), encoding="utf-8")

    with pytest.raises(ContinuationIntegrityError, match="checksum"):
        store.load("cf_metric_1")


def test_continuation_rejects_confirmation_id_mismatch(tmp_path):
    store = ContinuationStore(tmp_path, "session_1")
    store.save(_continuation())

    with pytest.raises(ContinuationIntegrityError, match="not found"):
        store.load("cf_other")


def test_store_rejects_continuation_for_another_session(tmp_path):
    store = ContinuationStore(tmp_path, "session_2")

    with pytest.raises(ContinuationIntegrityError, match="session"):
        store.save(_continuation())


def test_continuation_supports_terminal_statuses():
    assert _continuation(status=ContinuationStatus.RESUMED).status == ContinuationStatus.RESUMED
    assert _continuation(status=ContinuationStatus.CANCELLED).status == ContinuationStatus.CANCELLED
    assert _continuation(status=ContinuationStatus.FAILED).status == ContinuationStatus.FAILED


def test_save_fsyncs_and_atomically_replaces_file(tmp_path):
    synced = []
    store = ContinuationStore(
        tmp_path,
        "session_1",
        sync_file=lambda descriptor: synced.append(descriptor),
    )

    store.save(_continuation())

    assert len(synced) == 1
    assert not store.path_for("cf_metric_1").with_suffix(".json.tmp").exists()


from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize("streaming", [False, True])
def test_s3_p3_no_record_and_reused_questions_close_original_tool_calls(engine, streaming):
    from collections import Counter
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    loop, cfg = engine
    content = "加载p3.csv并计算orders的amount两期差值，窗口由我选择，不需要批准技术方法。"
    raw = loop.context.workspace.get("orders").to_csv(index=False).encode("utf-8")
    loop.context.workspace.remove("orders")
    source = cfg.workspace_resolved / "inbox" / "p3.csv"
    source.parent.mkdir(parents=True, exist_ok=True); source.write_bytes(raw)
    scope = {"datasets": ["orders"], "metrics": ["amount"], "quantity": "difference"}
    question = {"question": "前后窗口采用9月1至6日和7至12日吗？", "confirmation_type": "time_window", "options": [{"label": "两个六天窗口", "value": "split6"}, {"label": "另定", "value": "custom"}]}
    # Fixed author proposal: only split6 defines a complete pair of windows.
    # The original unselected custom/另定 remains in the original call input;
    # the existing host revise_scope option carries its non-granting edit role.
    question["necessary_scope"] = json.dumps({"choices": [{
        "value": "split6", "label": "两个六天窗口",
        "results": [{"source_ref": "$original_message",
            "meaning": "计算orders的amount在9月1至6日与7至12日的两期差值（后期减前期），不要求批准技术方法。",
            "scope": dict(scope, parameters={
                "period_a": "2026-09-01~2026-09-06",
                "period_b": "2026-09-07~2026-09-12"})}],
        "explicit_limit_refs": ["$original_message"]}]}, ensure_ascii=False)
    method = {"question": "是否使用留存方法继续？", "confirmation_type": "method_confirmation", "options": [{"label": "同意", "value": "yes"}]}
    malformed = {"question": "Choose time window", "confirmation_type": "time_window", "options": [{"label": "First", "value": "duplicate"}, {"label": "Second", "value": "duplicate"}]}
    class Model(_NativeProductModel):
        def chat(self,messages,system='',**kwargs):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kwargs.get('tools'), **{k: v for k, v in kwargs.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kwargs.get('tools')):
                return super().chat(messages,system=system,**kwargs)
            after_card = []
            if not is_publication_review(system):
                if self.actions and self.actions[0][0] == 'load_data':
                    offered = {tool.get('function', tool)['name'] for tool in kwargs['tools']}
                    missing = next((name for name in ('load_data', 'compare_periods') if name not in offered), None)
                    if missing:
                        from data_agent.llm.client import ToolCall
                        return Response(tool_calls=[ToolCall('find_' + missing, 'tool_search', {'keyword': missing})])
                    after_card = self.actions[-2:]
                    self.actions = self.actions[:-2]
                if len(self.actions)==2 and self.actions[0][0]=='ask_user_question':
                    original=next(m['content'] for m in messages if m.get('role')=='tool' and 'Suspended for user confirmation. confirmation_id=' in str(m.get('content')))
                    reference=original.partition('confirmation_id=')[2].strip()
                    self.actions[0]=('ask_user_question',dict(question,question='换个说法：这次采用哪两个六天窗口？',reuse_decision_id=reference))
            response=super().chat(messages,system=system,**kwargs)
            if after_card:
                self.actions.extend(after_card)
            if any(call.name=='ask_user_question' and call.arguments.get('necessary_scope')
                    and not call.arguments.get('reuse_decision_id') for call in response.tool_calls):
                from data_agent.llm.client import ToolCall
                # The real card precedes this pending comparison in the same
                # response. Loading must not execute it before the window choice.
                response.tool_calls.append(ToolCall('pending_comparison', 'compare_periods', deepcopy(args)))
            for call in response.tool_calls:
                if call.name=='submit_answer':
                    view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                    call.arguments['products']=[slot for slot,item in model_product_slots(view).items()
                        if item['kind']=='claim' and item['label']=='amount：差值']
            return response
    args = {"name": "orders", "date_col": "day", "metrics": "amount", "period_a": "2026-09-01~2026-09-06", "period_b": "2026-09-07~2026-09-12"}
    model = Model(content, "orders", "compare_periods", args, [{"kind": "measurement", "scope": scope}], preparatory_calls=[("load_data", {"source":str(source),"name":"orders"}), ("start_analysis", {"datasets":["orders"]}), ("ask_user_question", method), ("ask_user_question", malformed), ("ask_user_question", question), ("ask_user_question", question)], batch_actions=True)
    import hashlib
    model.authorization_permissions=('load_data','start_analysis','ask_user_question','compare_periods','tool_search')
    model.authorization_files=[{'path':str(source),'sha256':'sha256:'+hashlib.sha256(raw).hexdigest()}]
    loop.client = model; loop.auxiliary_llm_client = model
    if streaming:
        declare_review_original(loop,original=content)
        first = list(loop.stream_turn(content))
        assert len([e for e in first if e["type"] == "suspended"]) == 1 and not [e for e in first if e["type"] == "error"]
        active = confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
        final = list(loop.resume_turn_streaming(active.confirmation_id, "split6", expected_version=active.version, idempotency_key="p3_once"))
        assert not [e for e in final if e["type"] in {"error", "suspended"}]
        body = "".join(e["text"] for e in final if e["type"] == "text_delta")
    else:
        declare_review_original(loop,original=content)
        first = loop.run_turn_structured(content)
        assert isinstance(first, SuspendedForConfirmation)
        active = confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
        body = loop.resume_turn(active.confirmation_id, "split6", expected_version=active.version, idempotency_key="p3_once").content
    stored = load_session(loop.session_id)
    call_ids = [c["id"] for m in stored["messages"] if m["role"] == "assistant" for c in m.get("tool_calls", [])]
    responses = [m["tool_call_id"] for m in stored["messages"] if m["role"] == "tool"]
    assert Counter(call_ids) == Counter(responses) and all(n == 1 for n in Counter(responses).values())
    assert [name for name in model.calls if name!="tool_search"] == ["load_data","start_analysis"] + ["ask_user_question"] * 4 + ["compare_periods"]
    malformed_ids = {c["id"] for m in stored["messages"] for c in m.get("tool_calls", [])
                     if json.loads(c["function"]["arguments"]) == malformed}
    malformed_results = [m for m in stored["messages"] if m.get("tool_call_id") in malformed_ids]
    # Record-only clarification now reaches its existing card contract;
    # malformed options still cannot create an actionable record.
    assert len(malformed_ids) == len(malformed_results) == 1
    assert "option values must be unique" in str(malformed_results[0])
    records = confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()
    assert len(records) == 1 and next(iter(records.values())).response == "split6"
    last = next(m for m in reversed(stored["messages"]) if m.get("answer_ref"))
    answer = read_answer(loop.session_id, last["answer_ref"])
    assert answer["body"] == last["content"] == body and answer["requirement_outcomes"][0]["status"] == "answered"
    accepted = {t["ref"] for t in answer["render_trace"] if t["kind"] == "claim" and t["disposition"] == "accepted"}
    claims = [c for c in answer["source_snapshot"]["claims"] if c["id"] in accepted]
    assert [(c["label"], c["value"]) for c in claims] == [("amount：差值", 60)]
    export = export_assistant_reply(loop.session_id, body, "md", reply_id=last["reply_id"])
    assert export["status"] == "exported" and body in (cfg.sessions_resolved / loop.session_id / "reports" / export["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
