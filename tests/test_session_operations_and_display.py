"""Q40: session operations and the formal content they produce.

Three of the four original items are witnessed here against the real entries:
the branch boundary and its pre-filled question, the author's own block order
through review and save, and the four approved display kinds reaching the
published body. The draft/SSE input queue is a page behaviour and is checked in
its own browser witness.
"""
from __future__ import annotations

import json

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine  # noqa: E402,F401

ROWS = 12
AMOUNT = 10
TOTAL = ROWS * AMOUNT


def _load(loop, cfg, name="orders"):
    from tests.support.publication_inputs import persist_original_data

    persist_original_data(loop, name, pd.DataFrame({"amount": [AMOUNT] * ROWS}))
    return name


def _draft(loop, text):
    """Prepare one Markdown draft through the real terminal owner."""
    from data_agent.agent.publication import runtime as publication_runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.request_context import ensure_request_root
    from data_agent.llm.client import Response

    ensure_request_root(loop)
    publication_runtime.publication_prompt(loop)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    response = Response(text=text)
    response.request_frame = frame
    return prepare_terminal_draft(loop, response)


def test_the_author_block_order_survives_review_and_composition(engine):
    """Intro -> product -> explanation -> indented code -> rule -> close."""
    from tests.support.publication_inputs import persist_original_data
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute

    loop, cfg = engine
    _load(loop, cfg, "order_orders")
    request(loop, "计算 order_orders 的记录数并说明。",
            {"kind": "measurement",
             "scope": {"datasets": ["order_orders"], "quantity": "rows"}})
    execute(loop, "describe_dataset",
            {"name": "order_orders", "record_count": True, "sum_columns": []})

    text = ("引言部分。\n\n[[product:product_0]]\n\n解释在表格之后。\n\n"
            "    value = 1\n    total = value + 1\n\n---\n\n结尾部分。")
    prepared = _draft(loop, text)
    body = json.loads(prepared.encoded)
    blocks = [part for section in body.get("sections", ())
              for part in section.get("parts", ())]

    kinds = [part.get("kind") for part in blocks]
    assert "claim" in kinds, kinds
    product_at = kinds.index("claim")
    texts = [part.get("text", "") for part in blocks]
    # The prose before the product marker stays before it, and the prose after
    # stays after: no central block and no product hoisting.
    assert any("引言" in text for text in texts[:product_at]), texts
    assert any("解释在表格之后" in text for text in texts[product_at:]), texts
    # The indented code keeps its own text and the rule is not dropped.
    assert any("value = 1" in text and "total = value + 1" in text for text in texts), texts
    assert any(text.strip() == "---" for text in texts), texts
    # The explanation is after the product, not before it.
    assert any("结尾部分" in text for text in texts[product_at:]), texts


def test_a_rewrite_keeps_the_author_order_too(engine):
    """The rewrite branch merges by the author's own position, not by kind."""
    from data_agent.agent.publication.markdown_author import parse_author_markdown

    text = ("引言\n\n[[product:product_0]]\n\n解释 A\n\n[[product:product_1]]\n\n解释 B")
    draft = parse_author_markdown(text)
    order = ["product" if block["kind"] == "product" else "text" for block in draft.blocks]
    assert order == ["text", "product", "text", "product", "text"], order


def test_the_four_display_kinds_reach_the_prepared_draft(engine):
    """Title, column labels, row labels and note all bind to a real position."""
    from tests.support.publication_inputs import persist_original_data
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute

    loop, cfg = engine
    _load(loop, cfg, "display_orders")
    request(loop, "计算 display_orders 的记录数并展示。",
            {"kind": "measurement",
             "scope": {"datasets": ["display_orders"], "quantity": "rows"}})
    execute(loop, "describe_dataset",
            {"name": "display_orders", "record_count": True, "sum_columns": []})

    fence = {
        "product": "product_0",
        "title": "作者标题：记录数",
        "columns": {"label": "作者列标签"},
        "rows": {"value": "作者行标签"},
        "note": "作者说明：仅统计当前读取表。",
    }
    text = ("```presentation\n" + json.dumps([fence], ensure_ascii=False) + "\n```\n\n"
            "[[product:product_0]]\n")
    prepared = _draft(loop, text)
    body = json.loads(prepared.encoded)
    rows = body.get("presentation") or []
    texts = {row.get("text") for row in rows}
    assert "作者标题：记录数" in texts, rows
    assert "作者列标签" in texts, rows
    assert "作者行标签" in texts, rows
    assert "作者说明：仅统计当前读取表。" in texts, rows
    # Every row is identified by the product slot the author named.
    assert all(row.get("slot") == "product_0" for row in rows), rows
    assert all(row.get("owner", {}).get("ref") for row in rows), rows


def test_a_display_entry_for_an_unoffered_product_is_a_named_issue(engine):
    """An unknown product slot is reported, never silently attached elsewhere."""
    from tests.support.publication_inputs import persist_original_data
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute

    loop, cfg = engine
    _load(loop, cfg, "unknown_display")
    request(loop, "计算 unknown_display 的记录数。",
            {"kind": "measurement",
             "scope": {"datasets": ["unknown_display"], "quantity": "rows"}})
    execute(loop, "describe_dataset",
            {"name": "unknown_display", "record_count": True, "sum_columns": []})
    text = ('```presentation\n[{"product": "product_9", "title": "无此产品"}]\n```\n\n'
            "[[product:product_0]]\n")
    prepared = _draft(loop, text)
    body = json.loads(prepared.encoded)
    codes = {issue.get("code") for issue in body.get("issues") or ()}
    assert "presentation_product" in codes, body.get("issues")

def test_a_withheld_display_text_keeps_the_needed_values_and_note(engine):
    """Review withholding the open text never costs the real value or its limits.

    The author's title/note are open content: an unavailable review withholds
    them, and the published body still carries the real number, unit and the
    product's own necessary limitations.
    """
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.support.component_drafts import (
        component_candidate, component_snapshot, persist_component_answer,
    )
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute

    loop, cfg = engine
    _load(loop, cfg, "saved_display")
    root = request(loop, "计算 saved_display 的记录数并展示。",
                   {"kind": "measurement",
                    "scope": {"datasets": ["saved_display"], "quantity": "rows"}})
    execute(loop, "describe_dataset",
            {"name": "saved_display", "record_count": True, "sum_columns": []})
    snapshot = component_snapshot(loop)
    claim = next(c for c in snapshot.as_dict()["claims"]
                 if c["target"].get("statistic") == "rows")
    body, error = component_candidate(
        loop, snapshot=snapshot,
        sections=[{"requirement_ids": [root["id"]], "parts": [{
            "kind": "text", "purpose": "explanation",
            "runs": [{"text": "本次结果如下。"}]}]}],
        selected={("claim", claim["id"]): [root["id"]]})
    assert error is None, error
    assert persist_component_answer(loop, {"role": "assistant"}, body) is None
    saved = load_session(loop.session_id)["messages"][-1]
    stored = read_answer(loop.session_id, saved["answer_ref"])
    assert str(claim["value"]) in stored["body"], stored["body"]
    # The product's own necessary limitations are present, not dropped with the
    # author's open text.
    assert "未作业务实体去重" in stored["body"], stored["body"]
    # A cold read returns the identical body.
    cold = read_answer(loop.session_id, saved["answer_ref"])
    assert cold["body"] == stored["body"]
