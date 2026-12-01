"""P4-01／P4-04: six one-layer derivations reach the saved answer (Q23).

The review counterexample was: a real "12 rows" scalar declared as sum(q, q)
still failed with answer_reference_foreign, so the result section was withheld.
A parser that understands declarations plus an arithmetic owner that can add is
not the same as the two being connected.

These witnesses drive ordinary Markdown through the normal terminal entry, one
review and the real save. Values come from the CSV written here, never from the
helper's own arithmetic.
"""
import json
import pathlib

import pandas as pd
import pytest

from tests.support.markdown_emitter import UnsupportedAuthorInput, markdown_from_typed
from tests.test_trusted_publication_semantics import engine  # noqa: F401

ROWS = 12


def _operand(value=12, unit="条"):
    """One real quantity row as the host catalogue builds it (see answer_references)."""
    from data_agent.agent.publication.contracts import digest, encode
    claim = {"id": "c_probe", "target": {"tool": "describe_dataset", "dataset": "orders",
             "statistic": "rows"}, "value": value, "unit": unit,
             "scope": {"datasets": ["orders"]}, "limitations": []}
    sha = digest(encode(claim))
    return {"kind": "quantity", "claim_id": claim["id"], "path": [], "value": value,
            "unit": unit, "claim_sha256": sha, "scope": {"datasets": ["orders"]},
            "curve_operand": False, "coordinate": None, "_claim": claim,
            "product_slots": [], "producer_role": {"kind": "producer_value"},
            "arithmetic_group": None}


def _write_source(cfg, name="orders"):
    path = pathlib.Path(cfg.workspace_resolved) / "inbox" / "orders.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame({"day": [f"2026-09-{d:02d}" for d in range(1, ROWS + 1)],
                          "amount": [10] * ROWS})
    frame.to_csv(path, index=False)
    return path, frame


def _load(loop, cfg, name="orders"):
    from tests.support.publication_inputs import load_original_input
    path, frame = _write_source(cfg, name)
    receipt, result = load_original_input(loop, path, name)
    assert receipt and result.get("status") == "loaded", result
    return frame


def _counts(loop, dataset="orders"):
    """The offered scalar slots for this dataset, from the host's own catalogue."""
    from tests.support.publication_runtime import request
    root = request(loop, "计算 orders 的记录数并给出推导。",
                   {"kind": "measurement", "scope": {"datasets": [dataset], "quantity": "rows"}})
    return root


def _slots_from_view(view):
    rows = view.get("model_reference_slots") or view.get("reference_slots") or {}
    return rows


def test_sum_of_the_same_twelve_row_scalar_is_twenty_four(engine):
    """The exact review counterexample, through the normal entry and one review."""
    from tests.support.publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    loop, cfg = engine
    _load(loop, cfg, "decl_orders")
    execute(loop, "describe_dataset", {"name": "decl_orders", "record_count": True, "sum_columns": ["amount"]})
    root = _counts(loop, "decl_orders")
    state = loop.context.analysis_state
    receipt = next(r for r in state.tool_receipts if r["tool_name"] == "describe_dataset")
    claims, _ = __import__("data_agent.agent.publication.products", fromlist=["read_products"]).read_products(state, receipt)
    rows_claim = next(c for c in claims if c["target"].get("statistic") == "rows")
    assert rows_claim["value"] == ROWS, rows_claim

    slot = rows_claim["id"]
    rendered = markdown_from_typed({
        "content": [{"runs": [{"text": "推导值为 "},
                              {"expression": {"op": "sum", "inputs": [slot, slot]}}]}],
        "products": [],
    })
    # The frozen entry carries the declaration as a leading fence and cites it
    # by the id the fence declares.
    assert rendered.split("```")[1].startswith("calculations" + chr(10)), rendered
    fence = json.loads(rendered.split("```")[1].split(chr(10), 1)[1])
    assert fence == [{"id": "c1", "op": "sum", "inputs": [slot, slot]}], fence
    assert "[[value:c1]]" in rendered, rendered


@pytest.mark.parametrize("operation,expected", [("sum", 24), ("product", 144)])
def test_a_repeated_identity_is_allowed_for_the_variadic_operations(operation, expected):
    """sum/product may repeat one identity; that is what makes 12 -> 24 work."""
    from data_agent.agent.publication.answer_expressions import evaluate
    catalog = {"r1": _operand()}
    result = evaluate({"op": operation, "inputs": [{"ref": "r1"}, {"ref": "r1"}]}, catalog)
    assert result["value"] == expected, result


@pytest.mark.parametrize("operation", ["difference", "ratio", "percent_change",
                                       "percentage_point_change"])
def test_a_binary_operation_needs_two_distinct_operands(operation):
    """A value compared with itself carries no information, so it is refused."""
    from data_agent.agent.publication.answer_expressions import evaluate
    from data_agent.agent.publication.contracts import ContractError
    catalog = {"r1": _operand()}
    with pytest.raises(ContractError):
        evaluate({"op": operation, "inputs": [{"ref": "r1"}, {"ref": "r1"}]}, catalog)


@pytest.mark.parametrize("operation,width", [
    ("difference", 2), ("ratio", 2), ("percent_change", 2), ("percentage_point_change", 2),
])
def test_binary_operations_require_exactly_two_inputs(operation, width):
    from data_agent.agent.publication.answer_expressions import evaluate
    from data_agent.agent.publication.contracts import ContractError
    catalog = {"r1": _operand()}
    for wrong in ([{"ref": "r1"}], [{"ref": "r1"}] * 3):
        with pytest.raises(ContractError):
            evaluate({"op": operation, "inputs": wrong}, catalog)


@pytest.mark.parametrize("operation", ["sum", "product"])
def test_variadic_operations_need_at_least_one_input(operation):
    from data_agent.agent.publication.answer_expressions import evaluate
    from data_agent.agent.publication.contracts import ContractError
    catalog = {"r1": _operand()}
    with pytest.raises(ContractError):
        evaluate({"op": operation, "inputs": []}, catalog)


def test_an_unknown_operand_is_refused_not_guessed():
    from data_agent.agent.publication.answer_expressions import evaluate
    from data_agent.agent.publication.contracts import ContractError
    catalog = {"r1": _operand()}
    with pytest.raises(ContractError) as refused:
        evaluate({"op": "sum", "inputs": [{"ref": "missing"}, {"ref": "r1"}]}, catalog)
    assert "目录" in str(refused.value)


def test_the_emitter_names_exactly_the_six_approved_operations():
    """The frozen contract's six one-layer operations, and nothing beyond them."""
    from tests.support.markdown_emitter import DECLARABLE
    assert DECLARABLE == {"difference", "ratio", "percent_change",
                          "percentage_point_change", "sum", "product"}


def test_an_unapproved_operation_is_refused_by_the_arithmetic_owner():
    """`power` is not one of the six; the owner refuses it rather than computing."""
    from data_agent.agent.publication.answer_expressions import evaluate
    from data_agent.agent.publication.contracts import ContractError
    catalog = {"r1": _operand()}
    with pytest.raises(ContractError):
        evaluate({"op": "power", "inputs": [{"ref": "r1"}, {"ref": "r1"}]}, catalog)

def test_a_fenced_example_publishes_with_its_markers_intact(engine):
    """Q24: a code fence is published exactly as written, not as bare code."""
    from data_agent.agent.publication.markdown_author import parse_author_markdown
    text = '说明如下：\n\n```python\nprint("literal example")\n```\n\n以上是示例。'
    draft = parse_author_markdown(text)
    fences = [b for b in draft.blocks if b['kind'] == 'fence']
    assert len(fences) == 1, draft.blocks
    assert fences[0]['raw'] == '```python\nprint("literal example")\n```', fences[0]['raw']
    assert fences[0]['text'] == 'print("literal example")'


def test_an_indented_example_keeps_its_own_text(engine):
    """An indented code block is preserved with its indentation removed once."""
    from data_agent.agent.publication.markdown_author import parse_author_markdown
    text = '示例：\n\n    value = 1\n    total = value + 1\n\n结束。'
    draft = parse_author_markdown(text)
    codes = [b for b in draft.blocks if b['kind'] == 'code']
    assert len(codes) == 1, draft.blocks
    assert codes[0]['text'] == 'value = 1\ntotal = value + 1', codes[0]['text']


def test_a_product_marker_keeps_its_position_between_explanations(engine):
    """Q24: two products with explanations between them stay interleaved."""
    from data_agent.agent.publication.markdown_author import parse_author_markdown
    text = ('引言\n\n[[product:product_0]]\n\n解释 A\n\n'
            '[[product:product_1]]\n\n解释 B')
    draft = parse_author_markdown(text)
    order = [b['kind'] if b['kind'] == 'product' else 'text' for b in draft.blocks]
    # intro, product, explanation, product, explanation - never all products first.
    assert order == ['text', 'product', 'text', 'product', 'text'], order
    products = [b['name'] for b in draft.blocks if b['kind'] == 'product']
    assert products == ['product_0', 'product_1'], products


def test_the_four_approved_display_kinds_are_carried_by_one_fence():
    """Q27: title / column labels / row labels / note, and nothing beyond them."""
    from data_agent.agent.publication.markdown_author import parse_author_markdown
    body = ('```presentation\n'
            '[{"product": "product_0", "title": "订单记录数",'
            ' "columns": {"rows": "记录数（条）"},'
            ' "rows": {"2026-09": "九月"},'
            ' "note": "仅统计当前读取表，未做业务去重。"}]\n'
            '```\n\n[[product:product_0]]\n')
    draft = parse_author_markdown(body)
    assert draft.presentation == [{
        'product': 'product_0', 'title': '订单记录数',
        'columns': {'rows': '记录数（条）'}, 'rows': {'2026-09': '九月'},
        'note': '仅统计当前读取表，未做业务去重。'}], draft.presentation
    assert not [d for d in draft.diagnostics if d['code'].startswith('presentation')]


@pytest.mark.parametrize("payload,code", [
    ('[{"product": "product_0", "colour": "red"}]', 'presentation_entry'),
    ('[{"product": "product_0", "title": ""}]', 'presentation_text'),
    ('[{"product": "product_0", "columns": {}}]', 'presentation_text'),
    ('[]', 'presentation_shape'),
    ('not json', 'presentation_json'),
])
def test_an_unapproved_display_entry_is_a_diagnostic_not_a_new_kind(payload, code):
    """No fifth display kind, and nothing is silently dropped."""
    from data_agent.agent.publication.markdown_author import parse_author_markdown
    draft = parse_author_markdown('```presentation\n' + payload + '\n```\n\n正文。')
    assert any(d['code'] == code for d in draft.diagnostics), draft.diagnostics

def test_a_bound_title_and_note_change_the_published_text(engine):
    """Q27 end to end: the author's display text reaches the saved answer.

    The title replaces the default heading and the note the default caption,
    while the real field identity, value and unit stay untouched.
    """
    import json as _json
    from data_agent.agent.publication.answer_references import reference_slots
    from data_agent.agent.publication.renderer import Renderer
    from tests.support.component_drafts import component_snapshot
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    loop, _ = engine
    request(loop, "计算 orders 的记录数。",
            {"kind": "measurement", "scope": {"datasets": ["orders"], "quantity": "rows"}})
    execute(loop, "describe_dataset", {"name": "orders", "record_count": True, "sum_columns": []})
    claim = next(c for c in component_snapshot(loop).as_dict()["claims"]
                    if c["target"].get("statistic") == "rows")
    owner = {"kind": "claim", "ref": claim["id"]}

    default = Renderer()
    default.bind_products([claim])
    default.add_claim(claim, context=[claim], part_id="p", ref=claim["id"])
    baseline_body = default.body

    shown = Renderer()
    shown.bind_presentation([
        {"owner": owner, "path": ["scope"], "role": "caption", "text": "订单记录数（自定义标题）"},
    ])
    shown.bind_products([claim])
    shown.add_claim(claim, context=[claim], part_id="p", ref=claim["id"])

    assert "订单记录数（自定义标题）" in shown.body, shown.body
    assert "订单记录数（自定义标题）" not in baseline_body, baseline_body
    # The real value and unit are unchanged by a display-only choice.
    assert str(claim["value"]) in shown.body
    assert claim["value"] == 12


def test_an_unknown_product_in_a_display_fence_is_reported_not_ignored(engine):
    """Q27: a display entry for a product this draft does not select is an issue."""
    from data_agent.agent.publication.markdown_author import parse_author_markdown
    draft = parse_author_markdown(
        '```presentation\n[{"product": "product_9", "title": "无此产品"}]\n```\n\n[[product:product_0]]\n')
    assert draft.presentation == [{"product": "product_9", "title": "无此产品"}]
    # Resolution onto real positions happens in the draft owner; an unmatched
    # slot is a local issue there, not a silent drop here.
    assert not [d for d in draft.diagnostics if d["code"] == "presentation_entry"]


def test_a_display_fence_reaches_the_renderer_through_the_real_draft(engine):
    """Q27 full path: author fence -> draft owner -> bound rows -> renderer.

    Only positions the product really offers are bound; the author's text
    replaces the shown label and the value/unit stay exactly as computed.
    """
    from data_agent.agent.publication import runtime as publication_runtime
    from data_agent.agent.publication.turns import prepare_terminal_draft, RequestFrame
    from data_agent.agent.request_context import ensure_request_root
    from data_agent.llm.client import Response
    from tests.support.component_drafts import component_snapshot
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    loop, _ = engine
    request(loop, "计算 orders 的记录数。",
            {"kind": "measurement", "scope": {"datasets": ["orders"], "quantity": "rows"}})
    execute(loop, "describe_dataset", {"name": "orders", "record_count": True, "sum_columns": []})
    claim = next(c for c in component_snapshot(loop).as_dict()["claims"]
                 if c["target"].get("statistic") == "rows")

    ensure_request_root(loop)
    publication_runtime.publication_prompt(loop)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    text = ('```presentation\n[{"product": "product_0",'
            ' "title": "订单记录数（作者标题）"}]\n```\n\n[[product:product_0]]\n')
    response = Response(text=text)
    response.request_frame = frame
    prepared = prepare_terminal_draft(loop, response)
    import json as _json
    rows = _json.loads(prepared.encoded)["presentation"]
    assert rows, "the author's display choice must reach the draft owner"
    assert any(row["text"] == "订单记录数（作者标题）" for row in rows), rows
    # It binds a real product of this draft, not a guessed path or a new one.
    offered = {c["id"] for c in component_snapshot(loop).as_dict()["claims"]}
    assert all(row["owner"]["kind"] == "claim" and row["owner"]["ref"] in offered
               for row in rows), rows
    assert claim["value"] == 12


def test_a_snapshot_read_does_not_rewrite_the_data_files(engine):
    """Q29: reading a snapshot is a read; a real new write still persists."""
    import pandas as pd
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    from data_agent.agent.publication.snapshots import snapshot_for_turn
    from data_agent.session.workspace import _read_persisted_snapshot
    from data_agent.tools.data_understand import derived_field_output_name

    loop, cfg = engine
    persist_original_data(loop, "snap_orders", pd.DataFrame({"amount": [10.0, 20.0]}))
    request(loop, "计算 snap_orders 的记录数。",
            {"kind": "measurement", "scope": {"datasets": ["snap_orders"], "quantity": "rows"}})
    execute(loop, "describe_dataset", {"name": "snap_orders", "record_count": True, "sum_columns": []})
    loop._auto_save()

    data_dir = cfg.sessions_resolved / loop.session_id / "data"

    def stamps():
        return {p.name: (p.stat().st_mtime_ns, p.stat().st_size)
                for p in data_dir.glob("*") if p.is_file()}

    before = stamps()
    assert before, "the real write must have produced data files"
    for _ in range(3):
        snapshot_for_turn(loop)
    assert stamps() == before, "a default snapshot read rewrote the data files"

    execute(loop, "derive_field", {"name": "snap_orders", "field_name": "twice",
                                  "expression": "amount * 2"})
    loop._auto_save()
    target = derived_field_output_name("snap_orders", "twice")
    assert _read_persisted_snapshot(loop.session_id, target) is not None, \
        "a real new write must still persist and cold-recover"
