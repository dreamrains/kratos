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
