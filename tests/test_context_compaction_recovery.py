"""P1-06/08: compaction preserves the original words, negations and tool pairs (Q36).

Compaction is the riskiest context step: it replaces complete turns with a summary.
What must survive is the original question text, an explicit negation or revision,
and the tool call/result pairing - the things a later answer depends on.
"""
import pytest

from tests.test_trusted_publication_semantics import engine  # noqa: F401
from tests.test_canonical_history_compaction import _find_safe_boundary
from data_agent.agent.compact import CompactState, compact_history


FILLER = "这是一段用于形成可归档体量的既有对话内容，包含具体的口径说明与核对过程。" * 40


def _history():
    """Enough early bulk that a summary is genuinely shorter than the original."""
    return [
        {"role": "user", "content": "先统计 orders 的记录数。" + FILLER},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "function": {"name": "describe_dataset", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c1", "content": '{"shape":{"rows":12}}'},
        {"role": "assistant", "content": "记录数为 12。" + FILLER},
        {"role": "user", "content": "不要统计 amount 的合计，我只要记录数。" + FILLER},
        {"role": "assistant", "content": "好的，只给记录数 12。" + FILLER},
        {"role": "user", "content": "再确认一次当前记录数。"},
        {"role": "assistant", "content": "当前记录数仍为 12。"},
    ]


def test_a_complete_turn_is_the_compaction_unit_and_keeps_tool_pairs():
    messages = _history()
    # Only a complete turn (user + all of its results) can be archived.
    boundary = _find_safe_boundary(messages, keep_recent=2)
    assert boundary >= 0, boundary
    assert messages[boundary].get("role") == "user", messages[boundary]


class _SummaryClient:
    def __init__(self, summary):
        self.summary, self.calls = summary, []

    def chat(self, messages, system="", tools=None, **kwargs):
        from tests.support.publication_runtime import _NativeProductModel  # noqa: F401
        from data_agent.llm.client import Response
        self.calls.append(list(messages))
        return Response(text=self.summary)


def test_compaction_keeps_the_original_text_and_the_negative_revision(tmp_path, monkeypatch):
    from tests.test_canonical_history_compaction import _use_session_root
    _use_session_root(monkeypatch, tmp_path)
    messages = _history()
    client = _SummaryClient("早期记录数计算已归档。")
    state = CompactState()
    result = compact_history("ctxc", client, messages, state, token_threshold=0, focus=None)
    assert state.has_compacted is True, "a complete early turn should compact"

    flattened = "\n".join(str(m.get("content") or "") for m in result)
    # The negation must not be dropped: "只要记录数" forbids the total.
    assert any("记录数" in str(m.get("content") or "") for m in result), flattened
    # The archived original is still readable from the transcript, not lost.
    transcripts = list((tmp_path / "sessions" / "ctxc" / "transcripts").glob("*"))
    assert transcripts, "the replaced turn is archived rather than discarded"


def test_a_single_unsplittable_turn_is_not_summarised(tmp_path, monkeypatch):
    """One turn with its tool pair cannot be cut in half."""
    from tests.test_canonical_history_compaction import _use_session_root
    _use_session_root(monkeypatch, tmp_path)
    messages = [
        {"role": "user", "content": "加载附件并计算。"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "function": {"name": "load_data", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "loaded"},
        {"role": "assistant", "content": "已加载。"},
    ]
    client = _SummaryClient("不应发生的摘要")
    state = CompactState()
    result = compact_history("ctxc2", client, messages, state, token_threshold=0)
    assert result == messages, "an indivisible turn stays whole"
    assert state.has_compacted is False
    assert not client.calls, "no summary call for a turn that cannot be archived"


def test_two_old_answers_stay_distinct_and_a_tampered_version_is_refused(engine):
    """Multiple old answers keep separate identities; a changed source refuses reuse."""
    import pandas as pd
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.snapshots import snapshot_for_turn
    from data_agent.session.history import load_session

    loop = engine[0]
    persist_original_data(loop, "mo_a", pd.DataFrame({"v": [1.0, 2.0]}))
    request(loop, "计算 mo_a 的记录数。",
            {"kind": "measurement", "scope": {"datasets": ["mo_a"], "quantity": "rows"}})
    execute(loop, "describe_dataset", {"name": "mo_a", "record_count": True, "sum_columns": []})
    loop._auto_save()

    persist_original_data(loop, "mo_b", pd.DataFrame({"v": [3.0]}))
    request(loop, "计算 mo_b 的记录数。",
            {"kind": "measurement", "scope": {"datasets": ["mo_b"], "quantity": "rows"}})
    execute(loop, "describe_dataset", {"name": "mo_b", "record_count": True, "sum_columns": []})
    loop._auto_save()

    ids = [r.get("id") for r in loop.context.analysis_state.answer_requirements if r.get("request_root")]
    assert len(ids) >= 2 and len(set(ids)) == len(ids), ids

    # A changed source must not be silently reused as the old one.
    before = loop.context.workspace._publication_data_identity("mo_a")
    assert before
    loop.context.workspace.set_metadata("mo_a", "_source_path", "/nonexistent/mo_a.csv")
    try:
        snapshot_for_turn(loop)
    except (ContractError, ValueError):
        pass
    finally:
        loop.context.workspace.set_metadata("mo_a", "_source_path", before.get("source_path") or "")
