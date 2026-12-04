"""P1-06/08 etc: context supply, stable prefix and readback (Q36).

This is an audit, not a new feature: the plan says already-correct behaviour is
verified rather than rebuilt. Each witness below states one property and observes
it directly; anything the repository cannot show mechanically is reported as
unassessed rather than claimed.
"""

from data_agent.session.history import committed_answer_refs
import json

import pandas as pd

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


def _captured_requests(loop, question):
    """Capture one complete main-author turn at the actual SDK boundary."""
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_n2_multiturn_context import fixed_client

    author = _NativeProductModel(question, "orders", "describe_dataset",
        {"name": "orders", "record_count": True, "sum_columns": []},
        [{"kind": "measurement", "scope": {"datasets": ["orders"], "quantity": "rows"}}])
    requests = []
    loop.client = loop.auxiliary_llm_client = fixed_client(author, requests)
    previous = len(committed_answer_refs(loop.session_id))
    events = list(loop.stream_turn(question))
    assert not any(e["type"] in {"suspended", "error"} for e in events), events
    assert len(committed_answer_refs(loop.session_id)) == previous + 1
    return [r for r in requests if r["purpose"] == "main"]


def _system(request):
    return next(m["content"] for m in request["messages"] if m["role"] == "system")


def test_the_instruction_and_schema_are_stable_across_a_changed_state(engine):
    """The standing instruction and tool schema do not move with the data.

    A turn's own identity and its history revision legitimately change between
    turns. What a provider cache could key on is the standing instruction and
    the tool schema; those must stay byte-identical, and the per-turn state
    must actually change (otherwise this proves nothing).
    """
    from tests.support.publication_inputs import persist_original_data

    loop, _ = engine
    persist_original_data(loop, "orders", pd.DataFrame({"amount": [10] * 12}))
    first_turn = _captured_requests(loop, "计算 orders 的记录数。")
    initial = _captured_requests(loop, "计算 orders 的记录数。")
    followup = _captured_requests(loop, "再确认一次 orders 的记录数。")

    def parts(request):
        system = _system(request)
        prefix, delimiter, _ = system.partition("<untrusted_session_context>")
        assert delimiter and prefix.strip()
        contract = system.split("<accepted_answer_contract>", 1)[1].split("</accepted_answer_contract>", 1)[0]
        assert contract.strip() and request["tools"]
        return (prefix, contract), json.dumps(request["tools"], sort_keys=True), system

    old_tools = {t["function"]["name"]: t for t in first_turn[0]["tools"]}
    with_history = {t["function"]["name"]: t for t in initial[0]["tools"]}
    assert with_history.keys() - old_tools.keys() == {"read_file", "continue_analysis", "withdraw_current_analysis"}
    assert old_tools == {k: with_history[k] for k in old_tools}
    first, second = parts(initial[0]), parts(followup[0])
    # Standing instruction: identical bytes across the two turns.
    assert first[0] == second[0], (len(first[0]), len(second[0]))
    # Tool schema: identical bytes; this is request data, not a cache claim.
    assert first[1] == second[1]
    # The state really did change, so the comparison is not vacuous.
    assert first[2] != second[2], "the second turn must carry a changed state"



def test_replacing_the_source_changes_the_request_state(engine):
    """A different source produces a different request state, not a stale copy."""
    from tests.support.publication_inputs import persist_original_data

    loop, _ = engine
    persist_original_data(loop, "orders", pd.DataFrame({"amount": [10] * 12}))
    question = "计算 orders 的记录数。"

    def current_count(requests):
        view = json.loads(_system(requests[-1]).split("</accepted_answer_contract>\n", 1)[1])
        targets = view["catalog_context"]["targets"]
        offered = {slot["ref"] for slot in view["product_slots"].values() if slot["kind"] == "claim"}
        rows = [dict(zip(view["claim_fields"], row)) for row in view["claims"]]
        current, = [row for row in rows if row["id"] in offered and
                    targets[row["target_ref"]].get("statistic") == "rows"]
        return current["id"], current["value"]

    first = _captured_requests(loop, question)
    assert "- orders: 12 rows x 1 cols, columns: amount" in _system(first[0])
    first_id, first_count = current_count(first)
    from tests.support.source_units import changed_original_data
    with changed_original_data(loop, "orders", pd.DataFrame({"amount": [7] * 5})) as reopened:
        second = _captured_requests(reopened, question)
        assert "- orders: 5 rows x 1 cols, columns: amount" in _system(second[0])
        second_id, second_count = current_count(second)
    assert first_id != second_id
    assert (first_count, second_count) == (12, 5)
