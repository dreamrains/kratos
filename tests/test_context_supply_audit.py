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
