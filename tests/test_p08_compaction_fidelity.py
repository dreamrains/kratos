"""P1-6 子项 2：压缩摘要保真。

RED 素材为 Codex 批次 M03 会话 52a61396f8e6 真实回放：compact_context 后
摘要声称"当前对话历史中仅包含用户提出的分析请求，未包含数据加载结果、
分析执行过程、数值结论"，而该会话已加载 6 个数据集并执行多步对比——
截断喂给摘要模型的 JSON 与宽松摘要共同造成了这条失实元主张。

治理分层：摘要保真属于开放语义；宿主保存真实调用、成对返回状态和原件。
数字、工具名或相似措辞不证明摘要完整，也不把提议／失败升级为成功。
"""

from types import SimpleNamespace
import pytest

from data_agent.agent.compact import CompactState, compact_history


LYING_SUMMARY = (
    "## 数据分析对话历史结构化摘要\n"
    "> 说明：当前对话历史中仅包含用户提出的分析请求，未包含数据加载结果、"
    "分析执行过程、数值结论。\n"
)

HONEST_SUMMARY = (
    "## 数据分析对话历史结构化摘要\n"
    "- 已加载 M03-source-1（2 行）与 M03-source-2（2 行）；\n"
    "- compare_periods 对比完成：合计 210 与 231，差异 +10%。\n"
)


class _ScriptedClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages=None, system=""):
        self.calls.append({"messages": messages, "system": system})
        return SimpleNamespace(text=self.replies.pop(0) if self.replies else "")


def _execution_messages() -> list[dict]:
    """含真实执行轨迹的消息序列（load×2 + compare_periods + 数值结果）。"""
    def tool_call(call_id, name, arguments):
        return {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": call_id, "type": "function",
                            "function": {"name": name, "arguments": arguments}}],
        }

    return [
        {"role": "user", "content": "请分别比较当前六个来源"},
        tool_call("tc_1", "load_data", '{"name": "M03-source-1.csv"}'),
        {"role": "tool", "tool_call_id": "tc_1", "content": '{"rows": 2, "columns": 3}'},
        tool_call("tc_2", "load_data", '{"name": "M03-source-2.csv"}'),
        {"role": "tool", "tool_call_id": "tc_2", "content": '{"rows": 2, "columns": 3}'},
        tool_call("tc_3", "compare_periods", '{"period_a": "2026-09-01~2026-09-02", "period_b": "2026-09-08~2026-09-09"}'),
        {"role": "tool", "tool_call_id": "tc_3", "content": '{"metrics": {"合计": {"period_a": 210, "period_b": 231}}}'},
        {"role": "assistant", "content": "六来源合计 210 与 231。"},
        {"role": "user", "content": "继续"},
    ] + [{"role": "user", "content": f"filler {i}"} for i in range(11)]


def _run_compact(tmp_path, monkeypatch, client):
    from data_agent.config import get_config

    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    state = CompactState()
    result = compact_history("compaction_fidelity", client, _execution_messages(), state)
    return result, state


def _compressed_user_text(result: list[dict]) -> str:
    return next(m["content"] for m in result if m.get("canonical_transcript") and "Context compressed" in str(m.get("content")))


def test_execution_ledger_survives_persistently_lying_summary(tmp_path, monkeypatch):
    """失实摘要不得覆盖真实调用台账或原件。"""
    client = _ScriptedClient([LYING_SUMMARY, LYING_SUMMARY])

    result, _state = _run_compact(tmp_path, monkeypatch, client)

    text = _compressed_user_text(result)
    assert "[Deterministically preserved execution ledger" in text
    assert "load_data" in text and "compare_periods" in text
    # No keyword recognizer decides this sentence's truth. Its original remains
    # inspectable, while the actual paired responses have their own status.
    assert 'Generated summary is reference material' in text
    assert text.count('"status": "response_recorded"')==3
    from data_agent.session.history import read_canonical_prefix
    marker=result[0]
    exact=read_canonical_prefix('compaction_fidelity',marker['canonical_transcript'],marker)
    assert any('"period_a": 210, "period_b": 231' in row.get('content','') for row in exact)


def test_bad_summary_preserves_exact_archive_without_second_request(tmp_path, monkeypatch):
    """一次不实摘要后仍可从归档取得原执行和数值。"""
    client = _ScriptedClient([LYING_SUMMARY, HONEST_SUMMARY])

    result, _state = _run_compact(tmp_path, monkeypatch, client)

    text = _compressed_user_text(result)
    from data_agent.session.history import read_canonical_prefix
    marker = result[0]
    original = read_canonical_prefix("compaction_fidelity", marker["canonical_transcript"], marker)
    assert any("合计 210 与 231" in m["content"] for m in original)
    assert "[Deterministically preserved execution ledger" in text
    assert len(client.calls) == 1 and client.replies == [HONEST_SUMMARY]


def test_honest_summary_is_used_without_revision(tmp_path, monkeypatch):
    """首稿如实：不触发修订，摘要原样采用并附台账。"""
    client = _ScriptedClient([HONEST_SUMMARY])

    result, _state = _run_compact(tmp_path, monkeypatch, client)

    text = _compressed_user_text(result)
    assert "合计 210 与 231" in text
    assert "[Deterministically preserved execution ledger" in text
    assert len(client.calls) == 1


@pytest.mark.parametrize('summary',[
    '2026：仅包含用户提出的分析请求。',
    'Only the request is summarized; original results remain archived.',
    'The source was loaded and compared; the required limitations remain unresolved.',
])
def test_summary_digits_or_absent_digits_never_select_or_discard_originals(tmp_path,monkeypatch,summary):
    client=_ScriptedClient([summary])
    result,_=_run_compact(tmp_path,monkeypatch,client)
    text=_compressed_user_text(result)
    assert summary in text and 'Generated summary is reference material' in text
    assert text.count('"status": "response_recorded"')==3 and len(client.calls)==1


def test_call_ledger_distinguishes_proposal_failure_refusal_and_actual_receipt():
    from data_agent.agent.compact import _execution_ledger
    import json
    def proposal(identity,name):
        return {'role':'assistant','tool_calls':[{'id':identity,'function':{'name':name,'arguments':'{"name":"orders"}'}}]}
    rows=[proposal('same','describe_dataset'),
        {'role':'tool','tool_call_id':'same','content':'Error',
         'tool_issue':{'code':'bad_input','phase':'execution','recoverability':'correct_proposal'}},
        proposal('same','describe_dataset'),
        {'role':'tool','tool_call_id':'same','content':'{"sum":120}',
         'tool_receipt_ref':{'receipt_id':'actual_receipt','detail_ref':{'path':'tool_outputs/exact.json','sha256':'sha256:'+'1'*64}}},
        proposal('denied','load_data'),
        {'role':'tool','tool_call_id':'denied','content':'Not allowed','permission_refusal':{'scope':'source'}},
        proposal('skipped','create_chart'),
        {'role':'tool','tool_call_id':'skipped','content':json.dumps({'error':'Stopped before dispatch','error_type':'early_termination'})},
        proposal('unknown','run_python')]
    before=json.dumps(rows,sort_keys=True)
    ledger=_execution_ledger(rows)
    assert [(row['call_id'],row['status']) for row in ledger]==[
        ('same','reported_failure'),('same','receipt_recorded'),('denied','refused'),
        ('skipped','not_dispatched'),('unknown','no_response')]
    assert ledger[1]['receipt_ref']==rows[3]['tool_receipt_ref'] and 'receipt_ref' not in ledger[0]
    assert json.dumps(rows,sort_keys=True)==before
