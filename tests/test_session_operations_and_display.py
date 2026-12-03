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
    assert "    value = 1\n    total = value + 1" in texts, texts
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

@pytest.mark.parametrize("withheld", [None, "caption", "column_label", "row_label", "limitation", "unavailable"])
def test_a_withheld_display_text_keeps_the_needed_values_and_note(engine, withheld):
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import HardRequestTimeout, Response
    from tests.support.rendered_text import visible_text
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute

    loop, cfg = engine
    name = _load(loop, cfg, "saved_display")
    original = "计算 saved_display 的记录数并展示。"
    request(loop, original, {"kind": "measurement", "scope": {"datasets": [name], "quantity": "rows"}})
    execute(loop, "describe_dataset", {"name": name, "record_count": True, "sum_columns": []})
    values = {"caption": "本表范围", "column_label": "统计指标", "row_label": "样本行数",
              "limitation": "只覆盖本表；记录未经业务实体去重。"}
    display = {"product": "product_0", "title": values["caption"], "columns": {"label": values["column_label"]},
               "rows": {"value": values["row_label"]}, "note": values["limitation"]}
    code = "    example = '[[value:literal]]'\n    print(example)"
    text = "```presentation\n" + json.dumps([display], ensure_ascii=False) + "\n```\n\n[[product:product_0]]\n\n" + code
    reviews = []

    class Reviewer:
        def chat_once(self, messages, **kwargs):
            view = json.loads(messages[-1]["content"])
            reviews.append(view)
            if withheld == "unavailable":
                raise HardRequestTimeout("Fixed review unavailable")
            decisions = {}
            for slot, part in view["parts"].items():
                keep = withheld is None or part["text"] != values[withheld]
                decisions[slot] = {"disposition": "accept" if keep else "gap",
                                   "reason": "按原问保留。" if keep else "此项显示文案未获核定。"}
            return Response(text=json.dumps({"command": "submit_review", "decisions": decisions}, ensure_ascii=False))

    loop.auxiliary_llm_client = Reviewer()
    prepared = _draft(loop, text)
    body, error = runtime.publish(loop, prepared)
    assert error is None
    view, = reviews
    positions = [p for p in view["parts"].values() if p.get("purpose") == "product_presentation" and p["text"] in values.values()]
    assert {p["text"] for p in positions} == set(values.values())
    assert len({p["presentation_position"]["slot"] for p in positions}) == 4
    candidate = view["rendered_candidate"]
    assert all(v in candidate for v in values.values()) and "```presentation" not in candidate
    assert code in candidate and (code in body) == (withheld != "unavailable")
    assert all((v in body) == (withheld not in {role, "unavailable"}) for role, v in values.items())
    assert f"{ROWS} 条" in body and name in visible_text(body) and "```presentation" not in body
    if withheld in {"limitation", "unavailable"}:
        assert "未作业务实体去重" in body
    assert runtime.commit(loop, {"role": "assistant", "content": body}, body) is None
    saved = load_session(loop.session_id)["messages"][-1]
    stored = read_answer(loop.session_id, saved["answer_ref"])
    assert stored["body"] == body and stored["audit_status"] == ("unavailable" if withheld == "unavailable" else "reviewed")
    observed = [t for t in stored["render_trace"] if t.get("proposed_text") in values.values()]
    assert len(observed) == 4 and len({t["part_id"] for t in observed}) == 4
    assert all((t["disposition"] == "accepted") ==
               (withheld != "unavailable" and t["proposed_text"] != values.get(withheld)) for t in observed)
