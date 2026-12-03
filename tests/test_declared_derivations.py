"""Q39: the six one-layer derivations reach review, save and a cold read.

The review counterexample was not that arithmetic was missing: sum/product and
the four binary operations existed. The break was in the wire between them -
the public catalogue offers short opaque slots (``q…``) while the declaration
fence was evaluated as if the author had written stable references, and the
evaluated result had no catalogue row shape for the renderer and the scalar
consumers downstream.

These witnesses drive a real upload ticket, the real publication view and one
review, then read the slots the host actually offered and put those exact names
in the declaration fence. Expected values come from the CSV written here,
never from the arithmetic owner.
"""
from __future__ import annotations

import io
import json
import pathlib

import pandas as pd
import pytest

ROWS = 12
AMOUNT = 10
TOTAL = ROWS * AMOUNT

from tests.test_trusted_publication_semantics import engine  # noqa: E402,F401


def _csv_bytes() -> bytes:
    return pd.DataFrame({"day": [f"2026-09-{d:02d}" for d in range(1, ROWS + 1)],
                         "amount": [AMOUNT] * ROWS}
                        ).to_csv(index=False).encode("utf-8")


def _run_turn(content, *, dataset="orders", tool="describe_dataset", args=None, specs=None,
              terminal_fence=None, author=None):
    """One real HTTP turn over a real upload ticket; returns the author's view."""
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app

    factory = author or _capturing_author
    raw = _csv_bytes()
    model = factory(
        content, dataset, tool,
        args or {"name": dataset, "record_count": True, "sum_columns": ["amount"]},
        specs or [{"kind": "measurement",
                   "scope": {"datasets": [dataset], "quantity": "rows"}}],
        terminal_content=[{'purpose':'interpretation','text':terminal_fence or content}])
    manager = AgentManager(client_factory=lambda **kw: model,
                          auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config["agent_manager"] = manager
    session_id = "q39_" + str(abs(hash(content)) % 1000000) + "_" + str(id(model))
    with app.test_client() as http:
        ticket = http.post("/api/upload",
                           data={"file": (io.BytesIO(raw), dataset + ".csv")},
                           content_type="multipart/form-data").get_json()
        assert ticket and ticket.get("upload_id"), ticket
        model.ticket = ticket
        response = http.post("/api/chat", json={"session_id": session_id,
                                                "message": content,
                                                "uploads": [ticket]})
        body = response.get_data(as_text=True)
        events = [(block.split("\n", 1)[0][7:], json.loads(block.split("\ndata: ", 1)[1]))
                  for block in body.split("\n\n") if block.startswith("event:")]
    return session_id, model, events


def _scalars(model):
    """The quantity slots this host offered, as the author saw them."""
    view = model.last_publication_view
    assert view is not None, "the author received no publication view"
    return {slot: row for slot, row in (view.get("answer_references") or {}).items()
            if row.get("kind") == "quantity" and row.get("path") == []}


def _capturing_author(*args, _rewrite=None, **kwargs):
    """The real fixed author, plus the publication view it was actually given.

    ``_rewrite`` optionally rewrites the author's terminal draft from the view it
    was offered; it receives the author and the response it is about to send.
    """
    from tests.support.publication_runtime import _NativeProductModel

    class Capturing(_NativeProductModel):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.last_publication_view = None

        def chat(self, messages, system="", tools=None, **kw):
            if "</accepted_answer_contract>\n" in system:
                # Exactly the payload this author is asked to answer from.
                self.last_publication_view = json.loads(
                    system.split("</accepted_answer_contract>\n", 1)[1])
            response = super().chat(messages, system=system, tools=tools, **kw)
            if _rewrite is not None:
                _rewrite(self, response)
            return response

    return Capturing(*args, **kwargs)


def test_the_host_offers_a_short_quantity_slot_for_a_real_row_count():
    """The slot the author must cite is a short opaque name, not the claim id."""
    session_id, model, events = _run_turn("计算 orders 的记录数并给出推导。")
    scalars = _scalars(model)
    assert scalars, (events, model.calls)
    slot, row = next((s, r) for s, r in scalars.items() if r.get("value") == ROWS)
    assert slot.startswith("q") and len(slot) == 9, slot
    # The claim identity is not the wire name; the author never sees it as a slot.
    assert row.get("claim_id") and row["claim_id"] != slot


def test_a_declaration_using_the_offered_short_slot_evaluates_to_the_real_sum():
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session

    expected = "记录数合计为 24 条。"

    def declare(model, response):
        if response.tool_calls or not response.text or response.text.startswith("{"):
            return
        rows = [(slot,row) for slot,row in _scalars(model).items() if row.get("unit") == "条" and row["value"] == ROWS]
        slot, _ = rows[0]
        declaration = [{"id":"total", "op":"sum", "inputs":[slot, slot]}]
        response.text = ("```calculations\n" + json.dumps(declaration) + "\n```\n\n"
                         + "记录数合计为 [[value:total]] 条。")
        model.review_texts.add(expected)

    def author(*args, **kwargs):
        return _capturing_author(*args, _rewrite=declare, **kwargs)

    sid, model, events = _run_turn("计算 orders 的记录数，并把记录数与自身相加。", author=author)
    terminal, = [payload for name,payload in events if name == "turn_end"]
    assert terminal["status"] == "completed", terminal
    assert expected in terminal["reply_content"]
    assert len(model.audit_requests) == 1
    message, = [m for m in load_session(sid)["messages"] if m.get("answer_id")]
    answer = read_answer(sid, message["answer_ref"])
    assert answer["answer_id"] == terminal["answer_id"]
    assert answer["body"] == terminal["reply_content"] and answer["audit_status"] == "reviewed"
    assert all(r["status"] == "answered" for r in answer["requirement_outcomes"])
    original, = [c for c in answer["source_snapshot"]["claims"] if c["target"].get("statistic") == "rows"]
    assert original["value"] == ROWS
    part, = [r for r in answer["render_trace"] if r["kind"] == "text" and r["disposition"] == "accepted"]
    assert part["mechanical_sources"]["claims"] == [original["id"]]


@pytest.mark.parametrize("operation,expected", [
    ("sum", ROWS + ROWS),
    ("product", ROWS * ROWS),
])
def test_variadic_operations_repeat_one_offered_slot(operation, expected):
    """The frozen contract allows explicitly repeating one real identity."""
    session_id, model, events = _run_turn(
        "计算 orders 的记录数与金额合计，并推导差值、和与积。")
    scalars = _scalars(model)
    rows_slot = next((s for s, r in scalars.items()
                      if r.get("value") == ROWS and r.get("unit") == "条"), None)
    assert rows_slot, (scalars, model.calls)
    view = model.last_publication_view
    catalog = dict(view.get("answer_references") or {})

    from data_agent.agent.publication.answer_expressions import evaluate
    evaluated = evaluate({"op": operation,
                          "inputs": [{"ref": rows_slot}, {"ref": rows_slot}]}, catalog)
    assert int(evaluated["value"]) == expected, (operation, evaluated["value"])


def test_two_quantities_of_different_units_are_refused_not_mixed():
    """A count and an amount are different original quantities; no ratio exists."""
    session_id, model, events = _run_turn(
        "计算 orders 的记录数与金额合计，并推导差值、和与积。")
    scalars = _scalars(model)
    rows_slot = next((s for s, r in scalars.items()
                      if r.get("value") == ROWS and r.get("unit") == "条"), None)
    # The amount total has no asserted unit here, so it is a different dimension.
    total_slot = next((s for s, r in scalars.items()
                       if r.get("value") == TOTAL and r.get("unit") is None), None)
    assert rows_slot, (scalars, model.calls)
    if total_slot is None:
        pytest.skip("this view did not qualify the amount total as an ununit scalar")
    view = model.last_publication_view
    catalog = dict(view.get("answer_references") or {})

    from data_agent.agent.publication.answer_expressions import evaluate
    from data_agent.agent.publication.contracts import ContractError
    with pytest.raises(ContractError) as refused:
        evaluate({"op": "sum", "inputs": [{"ref": rows_slot}, {"ref": total_slot}]}, catalog)
    assert refused.value.code == "answer_reference_operand"


def test_a_declared_result_is_a_quantity_row_the_renderer_reads():
    """A declared result carries the row shape downstream consumers read."""
    from data_agent.agent.publication.answer_expressions import declared_scalar_row, evaluate
    from data_agent.agent.publication.numeric_literals import _format, _number

    catalog = {"r1": {"kind": "quantity", "claim_id": "c_probe", "path": [],
                      "value": ROWS, "unit": "条",
                      "claim_sha256": "sha256:" + "0" * 64,
                      "scope": {"datasets": ["orders"]}, "curve_operand": False,
                      "coordinate": None, "product_slots": [],
                      "producer_role": {"kind": "producer_value"}, "arithmetic_group": None,
                      "_claim": {"id": "c_probe", "target": {"tool": "describe_dataset"},
                                 "value": ROWS, "unit": "条",
                                 "scope": {"datasets": ["orders"]}, "limitations": []}}}
    evaluated = evaluate({"op": "sum", "inputs": [{"ref": "r1"}, {"ref": "r1"}]}, catalog)
    row = declared_scalar_row("c1", evaluated)
    assert row["kind"] == "quantity", row
    assert row["value"] == ROWS * 2, row
    assert row["claim_id"] == "c1" and row["path"] == [], row
    assert row["producer_role"] == {"kind": "declared_arithmetic_result"}, row
    assert row["declared_references"] == ["r1"], row
    assert _format(_number(row["value"]), 0, "raw")[0] == str(ROWS * 2), row


def test_a_declaration_naming_an_unoffered_slot_stays_a_named_issue():
    """A name the host did not offer is foreign, not guessed or silently dropped."""
    from data_agent.agent.publication.answer_expressions import evaluate
    from data_agent.agent.publication.contracts import ContractError

    with pytest.raises(ContractError) as refused:
        evaluate({"op": "sum", "inputs": [{"ref": "qdeadbeef"}, {"ref": "qdeadbeef"}]}, {})
    assert refused.value.code == "answer_reference_foreign"


def test_a_declared_sum_reaches_the_prepared_draft_with_the_real_value(engine):
    """The declared value is in the draft the host prepares, from the offered slot."""
    from data_agent.agent.publication import runtime as publication_runtime
    from data_agent.agent.publication.turns import prepare_terminal_draft, RequestFrame
    from data_agent.agent.request_context import ensure_request_root
    from data_agent.llm.client import Response
    from tests.support.component_drafts import component_snapshot
    from tests.support.publication_inputs import persist_original_data

    import pandas as pd

    loop, cfg = engine
    persist_original_data(loop, "decl_orders",
                          pd.DataFrame({"amount": [AMOUNT] * ROWS}))
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    request(loop, "计算 decl_orders 的记录数并推导合计。",
            {"kind": "measurement",
             "scope": {"datasets": ["decl_orders"], "quantity": "rows"}})
    execute(loop, "describe_dataset",
            {"name": "decl_orders", "record_count": True, "sum_columns": []})
    claim = next(c for c in component_snapshot(loop).as_dict()["claims"]
                 if c["target"].get("statistic") == "rows")
    assert claim["value"] == ROWS, claim

    ensure_request_root(loop)
    view = json.loads(publication_runtime.publication_prompt(loop)
                      .split("</accepted_answer_contract>\n", 1)[1])
    slots = {slot: row for slot, row in (view.get("answer_references") or {}).items()
             if row.get("kind") == "quantity" and row.get("path") == []
             and row.get("claim_id") == claim["id"]}
    assert slots, view.get("answer_references")
    slot = next(iter(slots))

    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    from tests.support.markdown_emitter import markdown_from_typed
    draft = markdown_from_typed({"content": [{"runs": [
        {"text": "记录数合计为 "},
        {"expression": {"op": "sum", "inputs": [slot, slot]}},
        {"text": " 条。"}]}], "products": []})
    response = Response(text=draft)
    response.request_frame = frame
    prepared = prepare_terminal_draft(loop, response)
    body = json.loads(prepared.encoded)
    rendered = json.dumps(body, ensure_ascii=False)
    # The declared arithmetic is in the reviewed draft at its real value.
    assert str(ROWS + ROWS) in rendered, rendered[:800]
    assert claim["value"] == ROWS


def test_an_empty_draft_is_not_recorded_as_answered(engine):
    """A blank draft with no real product is not a completed answer."""
    from tests.support.component_drafts import (
        component_candidate, component_snapshot, persist_component_answer,
    )
    from tests.support.publication_inputs import persist_original_data
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute

    import pandas as pd

    loop, cfg = engine
    persist_original_data(loop, "empty_orders", pd.DataFrame({"amount": [AMOUNT] * ROWS}))
    root = request(loop, "计算 empty_orders 的记录数。",
                   {"kind": "measurement",
                    "scope": {"datasets": ["empty_orders"], "quantity": "rows"}})
    execute(loop, "describe_dataset",
            {"name": "empty_orders", "record_count": True, "sum_columns": []})
    snapshot = component_snapshot(loop)
    body, error = component_candidate(loop, snapshot=snapshot, sections=[])
    if error is None:
        assert persist_component_answer(loop, {"role": "assistant"}, body) is None
    outcomes = (loop._accepted_answer or {}).get("requirement_outcomes") or []
    states = {row["requirement_id"]: row["status"] for row in outcomes}
    assert states.get(root["id"]) != "answered", (states, body, error)


def test_a_pure_product_answer_still_publishes():
    """A draft that selects a real product and adds no prose still completes."""
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session

    original = "计算 pure_orders 的记录数。"

    def select_count(model, response):
        if response.tool_calls or not response.text or response.text.startswith("{"):
            return
        claim_id, = [row['claim_id'] for row in _scalars(model).values()
                     if row['value'] == ROWS and row.get('unit') == '条']
        slot, = [key for key, row in model.last_publication_view['product_slots'].items()
                 if row['kind'] == 'claim' and row['ref'] == claim_id]
        response.text = f'[[product:{slot}]]'

    def author(*args, **kwargs):
        return _capturing_author(*args, _rewrite=select_count, **kwargs)

    sid, model, events = _run_turn(original, dataset='pure_orders', author=author,
                                   args={'name': 'pure_orders', 'record_count': True, 'sum_columns': []})
    terminal, = [payload for name, payload in events if name == 'turn_end']
    assert terminal['status'] == 'completed'
    audit, = model.audit_requests
    assert [row['text'] for row in audit['parts'].values() if row['kind'] == 'request'] == [original]
    message, = [row for row in load_session(sid)['messages'] if row.get('answer_ref')]
    answer = read_answer(sid, message['answer_ref'])
    assert answer['body'] == terminal['reply_content'] and '12' in answer['body']
    assert {row['status'] for row in answer['requirement_outcomes']} == {'answered'}
    choice, = [row for row in answer['render_trace'] if row['kind'] == 'claim' and row['disposition'] == 'accepted']
    claim, = [row for row in answer['source_snapshot']['claims'] if row['id'] == choice['ref']]
    assert claim['target']['statistic'] == 'rows' and claim['value'] == ROWS and claim['unit'] == '条'


def test_a_draft_whose_references_all_fail_is_not_answered(engine):
    """Every bad reference withheld leaves nothing delivered; not "answered"."""
    from tests.support.component_drafts import (
        component_candidate, component_snapshot, persist_component_answer,
    )
    from tests.support.publication_inputs import persist_original_data
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute

    import pandas as pd

    loop, cfg = engine
    persist_original_data(loop, "bad_ref_orders", pd.DataFrame({"amount": [AMOUNT] * ROWS}))
    root = request(loop, "计算 bad_ref_orders 的记录数。",
                   {"kind": "measurement",
                    "scope": {"datasets": ["bad_ref_orders"], "quantity": "rows"}})
    execute(loop, "describe_dataset",
            {"name": "bad_ref_orders", "record_count": True, "sum_columns": []})
    snapshot = component_snapshot(loop)
    body, error = component_candidate(
        loop, snapshot=snapshot,
        sections=[{"requirement_ids": [root["id"]], "parts": [{
            "kind": "text", "runs": [{"text": "合计为 "}, {"ref": "qdeadbeef"}, {"text": "。"}]}]}])
    if error is None:
        assert persist_component_answer(loop, {"role": "assistant"}, body) is None
    outcomes = (loop._accepted_answer or {}).get("requirement_outcomes") or []
    states = {row["requirement_id"]: row["status"] for row in outcomes}
    assert states.get(root["id"]) != "answered", (states, body, error)
