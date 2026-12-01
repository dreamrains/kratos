"""B.3 / T-02: one parse per answer, and every query sees the same result (Q30).

The review found `rendered_text._read` creating a parser on every call, so the
seven query functions each re-parsed the same saved body. The plan had recorded
this as "no implementation exists"; that was wrong.
"""
import pytest

BODY = ("记录数为 12 条。\n\n"
        "| 指标 | 已核值与单位 |\n| --- | --- |\n| amount：sum | 180（单位未知） |\n\n"
        "比例 18.2%。")


def test_the_same_body_is_parsed_once_for_all_queries():
    from tests.support import rendered_text as rt
    rt._parsed.cache_clear()
    calls = []
    real = rt.mistune.create_markdown if hasattr(rt, "mistune") else None
    import mistune
    orig = mistune.create_markdown
    def counting(*args, **kwargs):
        calls.append(1)
        return orig(*args, **kwargs)
    mistune.create_markdown = counting
    try:
        rt.visible_text(BODY)
        rt.table_rows(BODY)
        rt.has_pair(BODY, "amount：sum", "180（单位未知）")
        rt.has_number(BODY, "amount：sum", 180)
        rt.has_numeric_literal(BODY, 18.2)
        rt.has_record(BODY, {"amount：sum": "180（单位未知）"})
        rt.has_matrix_cell(BODY, "指标", "已核值与单位", "amount：sum")
    finally:
        mistune.create_markdown = orig
    assert len(calls) == 1, f"expected one parse for seven queries, saw {len(calls)}"


def test_different_bodies_are_parsed_separately_and_never_share_results():
    from tests.support import rendered_text as rt
    rt._parsed.cache_clear()
    first = rt.visible_text("甲 1。")
    second = rt.visible_text("乙 2。")
    assert "甲" in first and "乙" not in first
    assert "乙" in second and "甲" not in second
    # Asking again is a cache hit, not a stale cross-answer result.
    assert rt.visible_text("甲 1。") == first


def test_the_query_semantics_are_unchanged():
    """Numbers, precision and dates keep their original meaning."""
    from tests.support import rendered_text as rt
    assert rt.has_number(BODY, "amount：sum", 180)
    assert not rt.has_number(BODY, "amount：sum", 181)
    assert rt.has_numeric_literal(BODY, 18.2)
    assert rt.has_pair(BODY, "amount：sum", "180（单位未知）")
    assert "记录数为 12 条。" in rt.visible_text(BODY)
    assert rt.table_rows(BODY)[0][0] == ["指标", "已核值与单位"]


def test_span_text_still_reads_the_exact_saved_span():
    from tests.support.rendered_text import span_text
    answer = {"body": "前文 精确跨度 后文"}
    assert span_text(answer, {"start": 3, "end": 7}) == "精确跨度"
    assert span_text(answer, {}) is None
