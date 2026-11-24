import json

from data_agent.knowledge.evidence import EvidenceStore
from data_agent.knowledge.models import EvidenceKind


def test_index_session_keeps_tool_records_and_original_correction_text_without_revision_authority(tmp_path):
    sessions_dir = tmp_path / "sessions"
    session_dir = sessions_dir / "s1"
    session_dir.mkdir(parents=True)
    (session_dir / "meta.json").write_text(
        json.dumps({"project_name": "ecommerce", "saved_at": "2026-05-23T10:00:00"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (session_dir / "conversation.json").write_text(
        json.dumps(
            [
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"id": "call_1", "function": {"name": "record_evidence_record", "arguments": "{}"}}
                    ],
                },
                {
                    "role": "tool",
                    "tool_call_id": "call_1",
                    "name": "record_evidence_record",
                    "content": '{"claim":"GMV excludes canceled orders","confidence":0.9}',
                },
                {"role": "user", "content": "纠正一下：GMV 还要排除退款订单"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
    assert store.index_session("s1") >= 3

    tool_call = store.get("ev_s1_0")
    assert tool_call is not None
    assert tool_call.kind == EvidenceKind.TOOL_CALL

    records = store.search("GMV", project_id="ecommerce")
    kinds = {record.kind for record in records}

    assert EvidenceKind.ANALYSIS_RESULT in kinds
    assert EvidenceKind.MESSAGE in kinds and EvidenceKind.USER_CORRECTION not in kinds
    assert store.get('ev_s1_2').content=='纠正一下：GMV 还要排除退款订单'


def test_index_words_and_role_cannot_create_a_named_revision(tmp_path):
    sessions=tmp_path/'sessions';session=sessions/'words';session.mkdir(parents=True)
    messages=[{'role':role,'content':text} for role,text in [
        ('assistant','This is correct.'),('assistant','This is incorrect.'),
        ('user','引用“不是”：请解释这句话。'),('user','不要按这条更正改变范围。'),
        ('user','Correction: use October instead of September.')]]
    (session/'conversation.json').write_bytes(json.dumps(messages,ensure_ascii=False).encode('utf-8'))
    store=EvidenceStore(tmp_path/'knowledge',sessions_dir=sessions)
    assert store.index_session('words')==len(messages)
    for index,original in enumerate(messages):
        record=store.get('ev_words_'+str(index))
        assert record.kind==EvidenceKind.MESSAGE and record.content==original['content']
