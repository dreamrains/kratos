"""压缩 ACK 不窃取持久回复身份，也不进入公开消息。

历史反例曾在会话导出中暴露；该产品已经退出。当前保留原回复 ID、
压缩边界合成 ACK 隔离，以及非压缩位置真实 ACK 原文三条独有断言。
"""

import json

from data_agent.config import get_config
from data_agent.session.history import save_session
from data_agent.session.public_messages import public_messages

_COMPACTED_USER = "[Context compressed at turn boundary]\n## 结构化摘要"
_FINAL_ANSWER = "## 最终结论\n12 条订单，合计 120。"
_ORIGINAL_REPLY_ID = "reply_original_group"


def _save_compacted_session(tmp_path, monkeypatch, sid):
    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    # 模拟压缩后的持久化历史：recent 里的回答消息携带原组 id
    save_session([
        {"role": "user", "content": _COMPACTED_USER},
        {"role": "assistant", "content": "好的，继续。"},
        {"role": "assistant", "content": _FINAL_ANSWER, "reply_id": _ORIGINAL_REPLY_ID},
    ], sid)


def test_compaction_ack_does_not_steal_reply_identity(tmp_path, monkeypatch):
    _save_compacted_session(tmp_path,monkeypatch,'ack-export-1')
    from data_agent.session.history import load_session
    from data_agent.session.public_messages import assistant_replies
    raw=load_session('ack-export-1')['messages']
    projected=public_messages(raw,'ack-export-1')
    replies=assistant_replies(raw,'ack-export-1')
    assert replies[-1]['reply_id']==_ORIGINAL_REPLY_ID
    assert replies[-1]['content']==_FINAL_ANSWER
    assert next(m for m in projected if m.get('reply_id')==_ORIGINAL_REPLY_ID)['content']==_FINAL_ANSWER


def test_compaction_ack_is_not_projected(tmp_path, monkeypatch):
    _save_compacted_session(tmp_path,monkeypatch,'ack-export-2')
    raw=json.loads((tmp_path/'sessions'/'ack-export-2'/'conversation.json').read_text(encoding='utf-8'))
    projected=public_messages(raw,'ack-export-2')
    assert all(m.get('content')!='好的，继续。' for m in projected)
    assert any(m.get('content')==_FINAL_ANSWER for m in projected)


def test_genuine_ack_wording_away_from_marker_is_kept(tmp_path, monkeypatch):
    """不在压缩标记邻接位的"好的，继续。"是真实陈述，不得剔除。"""
    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    save_session([
        {"role": "user", "content": "请继续"},
        {"role": "assistant", "content": "好的，继续。"},
        {"role": "assistant", "content": _FINAL_ANSWER},
    ], "ack-export-3")

    projected = public_messages(
        json.loads(
            (tmp_path / "sessions" / "ack-export-3" / "conversation.json").read_text(encoding="utf-8")
        ),
        "ack-export-3",
    )
    assert any(msg.get("content") == "好的，继续。" for msg in projected)
