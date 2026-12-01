"""P1-06/08 etc: context supply, stable prefix and readback (Q36).

This is an audit, not a new feature: the plan says already-correct behaviour is
verified rather than rebuilt. Each witness below states one property and observes
it directly; anything the repository cannot show mechanically is reported as
unassessed rather than claimed.
"""
import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine  # noqa: F401


def test_common_tools_are_directly_offered_and_specialised_ones_are_on_demand(engine):
    """Common tools need no search; a specialised analysis tool is not forced in."""
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import kernel_request_frame

    loop, _ = engine
    persist_original_data(loop, "ctx_tools", pd.DataFrame({"a": [1, 2]}))
    kernel_request_frame(loop, ["describe_dataset"])
    offered = {tool["name"] for tool in loop._tools_for_current_round()}
    assert {"describe_dataset", "preview_data", "ask_user_question",
            "record_evidence_record", "start_analysis", "tool_search"} <= offered, sorted(offered)
    assert "correlation_analysis" not in offered, "specialised analysis stays on demand"


def test_the_same_state_offers_a_stable_tool_contract_and_source_digest(engine):
    """A stable prefix needs the same tool set and source text for the same state."""
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import kernel_request_frame

    loop, _ = engine
    persist_original_data(loop, "ctx_prefix", pd.DataFrame({"a": [1, 2]}))
    kernel_request_frame(loop, ["describe_dataset"])
    first_tools = [tool["name"] for tool in loop._tools_for_current_round()]
    first_digest = loop._publication_request_source.get("text_sha256")
    loop._round_tools_cache = None
    second_tools = [tool["name"] for tool in loop._project_tools_for_round()]
    assert first_tools == second_tools
    assert first_digest == loop._publication_request_source.get("text_sha256")


def test_reading_a_receipt_result_twice_returns_the_same_original(engine):
    """Reading is not computing: two reads of one receipt agree and keep the values."""
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    from data_agent.agent.publication import facts

    loop, _ = engine
    persist_original_data(loop, "ctx_read", pd.DataFrame({"amount": [10.0, 20.0]}))
    request(loop, "计算 ctx_read 的记录数。",
            {"kind": "measurement", "scope": {"datasets": ["ctx_read"], "quantity": "rows"}})
    execute(loop, "describe_dataset", {"name": "ctx_read", "record_count": True, "sum_columns": []})
    loop._auto_save()
    receipt = next(r for r in reversed(loop.context.analysis_state.tool_receipts)
                   if r["tool_name"] == "describe_dataset")
    first = facts.load_receipt_result(session_id=loop.session_id, receipt_id=receipt["id"])[2]
    second = facts.load_receipt_result(session_id=loop.session_id, receipt_id=receipt["id"])[2]
    assert first == second
    assert first["shape"]["rows"] == 2, "the original value is preserved, not recomputed"


def test_a_partial_request_is_never_recorded_as_answered(engine):
    """partial does not get renamed to complete."""
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import request
    from tests.test_trusted_publication_semantics import execute

    loop, _ = engine
    persist_original_data(loop, "ctx_partial", pd.DataFrame({"amount": [1.0]}))
    request(loop, "计算 ctx_partial 的记录数。",
            {"kind": "measurement", "scope": {"datasets": ["ctx_partial"], "quantity": "rows"}})
    execute(loop, "describe_dataset", {"name": "ctx_partial", "record_count": True, "sum_columns": []})
    # No published answer exists yet, so nothing may claim the request is answered.
    state = loop.context.analysis_state
    roots = [r for r in state.answer_requirements if r.get("request_root")]
    assert roots, "the request root exists"
    assert all(r.get("lifecycle_status") != "answered" for r in roots
               if "lifecycle_status" in r), "an unpublished request is not answered"


def _captured_requests(monkeypatch, loop, turns):
    """Run real turns over a local fixed transport and return every SDK request."""
    from copy import deepcopy
    from types import SimpleNamespace as NS

    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from tests.support.publication_runtime import _NativeProductModel

    class Recorder(_NativeProductModel):
        pass

    model = Recorder("计算 orders 的记录数。", "orders", "describe_dataset",
                     {"name": "orders", "record_count": True, "sum_columns": []},
                     [{"kind": "measurement",
                       "scope": {"datasets": ["orders"], "quantity": "rows"}}])
    seen = []

    def transport(**kwargs):
        seen.append(deepcopy({key: value for key, value in kwargs.items()
                              if key not in {"api_key", "api_base"}}))
        messages = kwargs.get("messages") or []
        system = messages[0].get("content", "") if messages else ""
        response = model.chat(messages, system=system, tools=kwargs.get("tools"))
        calls = [NS(id=call.id, function=NS(name=call.name,
                                            arguments=json.dumps(call.arguments, ensure_ascii=False)))
                 for call in (response.tool_calls or [])]
        return NS(choices=[NS(message=NS(content=response.text or "", tool_calls=calls),
                             finish_reason="tool_calls" if calls else "stop")],
                  usage={"prompt_tokens": 100, "completion_tokens": 20})

    client = LLMClient(model_id="private/ctx-audit", max_tokens=4096,
                       transport=transport, request_policy=ONE_SHOT)
    loop.client = client
    loop.auxiliary_llm_client = client.for_purpose()
    for message in turns:
        list(loop.stream_turn(message))
    return seen


def test_the_instruction_and_schema_are_stable_across_a_changed_state(engine):
    """The standing instruction and tool schema do not move with the data.

    A turn's own identity and its history revision legitimately change between
    turns. What a provider cache could key on is the standing instruction and
    the tool schema; those must stay byte-identical, and the per-turn state
    must actually change (otherwise this proves nothing).
    """
    import json

    from tests.support.publication_inputs import persist_original_data

    loop, _ = engine
    persist_original_data(loop, "orders", pd.DataFrame({"amount": [10] * 12}))
    seen = _captured_requests(None, loop,
                              ["计算 orders 的记录数。", "再确认一次 orders 的记录数。"])
    assert len(seen) >= 2, seen

    def parts(request):
        messages = request.get("messages") or []
        system = next((m.get("content", "") for m in messages
                       if m.get("role") == "system"), "")
        # The standing instruction is the leading paragraph of the system text
        # up to the first contract block; it does not carry this turn's state.
        instruction = system.split("</accepted_answer_contract>", 1)[0]
        return instruction, json.dumps(request.get("tools") or [], sort_keys=True), system

    first, second = parts(seen[0]), parts(seen[1])
    # Standing instruction: identical bytes across the two turns.
    assert first[0] == second[0], (len(first[0]), len(second[0]))
    # Tool schema: identical bytes; this is request data, not a cache claim.
    assert first[1] == second[1]
    # The state really did change, so the comparison is not vacuous.
    assert first[2] != second[2], "the second turn must carry a changed state"



def test_replacing_the_source_changes_the_request_state(engine):
    """A different source produces a different request state, not a stale copy."""
    import json

    from tests.support.publication_inputs import persist_original_data

    loop, _ = engine
    persist_original_data(loop, "orders", pd.DataFrame({"amount": [10] * 12}))
    first = _captured_requests(None, loop, ["计算 orders 的记录数。"])
    assert first, "the first turn must emit a request"

    def state_of(request):
        messages = request.get("messages") or []
        system = next((m.get("content", "") for m in messages
                       if m.get("role") == "system"), "")
        return system

    before = state_of(first[0])
    from tests.support.source_units import changed_original_data
    with changed_original_data(loop, "orders", pd.DataFrame({"amount": [7] * 5})) as reopened:
        second = _captured_requests(None, reopened, ["再计算 orders 的记录数。"])
    assert second, "the replaced turn must emit a request"
    after = state_of(second[0])
    # The request content tracks the current data, so a replaced source is a
    # different state rather than the previous one repeated.
    assert before != after
