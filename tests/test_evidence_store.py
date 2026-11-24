import json
from pathlib import Path

import pytest

from data_agent.knowledge.evidence import EvidenceStore
from data_agent.knowledge.models import EvidenceKind
from tests.test_trusted_publication_semantics import engine


def _write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def test_index_session_messages_and_search(tmp_path: Path):
    sessions_dir = tmp_path / "sessions"
    session_dir = sessions_dir / "s1"
    session_dir.mkdir(parents=True)
    _write_json(
        session_dir / "meta.json",
        {"session_id": "s1", "project_name": "sales", "saved_at": "2026-05-23 10:00:00"},
    )
    _write_json(
        session_dir / "conversation.json",
        [
            {"role": "user", "content": "Please analyze net revenue by channel."},
            {"role": "assistant", "content": "I will compare channels using net revenue."},
        ],
    )

    store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
    indexed = store.index_session("s1")

    assert indexed == 2
    results = store.search("net revenue", project_id="sales")
    assert len(results) == 2
    assert results[0].kind == EvidenceKind.MESSAGE
    assert "net revenue" in results[0].content.lower()


def test_index_session_reads_jsonl_and_ignores_other_sessions(tmp_path: Path):
    sessions_dir = tmp_path / "sessions"
    session_dir = sessions_dir / "s1"
    other_dir = sessions_dir / "s2"
    session_dir.mkdir(parents=True)
    other_dir.mkdir(parents=True)
    _write_json(session_dir / "meta.json", {"project_name": "sales"})
    _write_json(other_dir / "meta.json", {"project_name": "ops"})
    (session_dir / "conversation.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"role": "user", "content": "conversion funnel dipped"}, ensure_ascii=False),
                "not-json",
                json.dumps({"role": "assistant", "content": {"metric": "conversion"}}, ensure_ascii=False),
            ]
        ),
        encoding="utf-8",
    )
    (other_dir / "conversation.json").write_text(
        json.dumps([{"role": "user", "content": "conversion should not be indexed"}]),
        encoding="utf-8",
    )

    store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)

    assert store.index_session("s1") == 2
    assert store.search("conversion", project_id="ops") == []
    assert len(store.search("conversion", project_id="sales")) == 2


def test_content_ref_cannot_escape_sessions_dir(tmp_path: Path):
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "conversation.json").write_text(
        json.dumps([{"role": "user", "content": "secret outside content"}]),
        encoding="utf-8",
    )

    store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
    with store.db.connect() as conn:
        conn.execute(
            """
            INSERT INTO evidence_records
            (id, session_id, project_id, kind, content_ref, summary, embedding_ref, created_at, tags)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "ev_escape",
                "..",
                "",
                EvidenceKind.MESSAGE.value,
                "../outside:message:0",
                "malicious",
                "",
                "2026-05-23T10:00:00",
                "[]",
            ),
        )

    record = store.get("ev_escape")

    assert record is not None
    assert record.content == ""


def test_reindex_unchanged_projection_keeps_original_rows_and_database_bytes(tmp_path: Path):
    sessions = tmp_path / "sessions"
    session = sessions / "unchanged"
    session.mkdir(parents=True)
    metadata = {"project_name": "sales", "saved_at": "2026-10-25 12:00:00"}
    messages = [{"role": "user", "content": "Report the uploaded file records."}]
    _write_json(session / "meta.json", metadata)
    _write_json(session / "conversation.json", messages)
    store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions)
    assert store.index_session("unchanged") == 1
    with store.db.connect() as conn:
        before = [dict(row) for row in conn.execute("SELECT * FROM evidence_records ORDER BY id")]
    original_bytes = store.db.path.read_bytes()
    (tmp_path / "index-before.sqlite3").write_bytes(original_bytes)

    _write_json(session / "meta.json", dict(metadata, saved_at="2026-10-25 12:00:01"))
    assert store.index_session("unchanged") == 1
    with store.db.connect() as conn:
        after = [dict(row) for row in conn.execute("SELECT * FROM evidence_records ORDER BY id")]
    current_bytes = store.db.path.read_bytes()
    (tmp_path / "index-after.sqlite3").write_bytes(current_bytes)
    _write_json(tmp_path / "index-projections.json", {"before": before, "after": after})

    assert before == after
    assert before[0]["created_at"] == "2026-10-25 12:00:00"
    assert current_bytes == original_bytes
    assert store.get("ev_unchanged_0").content == messages[0]["content"]


@pytest.mark.parametrize("change", ["content", "position", "rejected", "deleted"])
def test_reindex_real_source_changes_replace_only_current_session_evidence(tmp_path: Path, change):
    sessions = tmp_path / "sessions"
    session = sessions / "changed"
    other = sessions / "other"
    session.mkdir(parents=True)
    other.mkdir()
    metadata = {"project_name": "sales", "saved_at": "2026-10-25 12:00:00"}
    messages = [{"role": "user", "content": "fresh metric"},
        {"role": "assistant", "content": "stable original"}]
    _write_json(session / "meta.json", metadata)
    _write_json(session / "conversation.json", messages)
    _write_json(other / "conversation.json", [{"role": "user", "content": "other session original"}])
    store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions)
    assert store.index_session("other") == 1 and store.index_session("changed") == 2
    with store.db.connect() as conn:
        before = {row["id"]: dict(row) for row in conn.execute("SELECT * FROM evidence_records")}
    if change == "content":
        messages[0]["content"] = "updated metric"
    elif change == "position":
        messages.insert(0, {"role": "assistant", "content": "new original position"})
    elif change == "rejected":
        messages[0]["publication_rejected"] = True
    else:
        messages.pop(0)
    _write_json(session / "conversation.json", messages)
    _write_json(session / "meta.json", dict(metadata, saved_at="2026-10-25 12:00:01"))

    assert store.index_session("changed") == {"content": 2, "position": 3, "rejected": 1, "deleted": 1}[change]
    with store.db.connect() as conn:
        after = {row["id"]: dict(row) for row in conn.execute("SELECT * FROM evidence_records")}
    assert after["ev_other_0"] == before["ev_other_0"]
    if change in {"content", "rejected"}:
        assert after["ev_changed_1"] == before["ev_changed_1"]
    if change == "content":
        assert store.get("ev_changed_0").content == "updated metric"
        assert after["ev_changed_0"]["summary"] == "updated metric"
        assert after["ev_changed_0"]["created_at"] == "2026-10-25 12:00:01"
    elif change == "position":
        assert store.get("ev_changed_1").content == "fresh metric"
        assert after["ev_changed_1"]["content_ref"] == "changed:message:1"
        assert store.get("ev_changed_2").content == "stable original"
    elif change == "rejected":
        assert store.get("ev_changed_0") is None
    else:
        assert store.get("ev_changed_1") is None
        assert store.get("ev_changed_0").content == "stable original"


def test_search_limit_and_missing_or_invalid_refs(tmp_path: Path):
    sessions_dir = tmp_path / "sessions"
    session_dir = sessions_dir / "s1"
    session_dir.mkdir(parents=True)
    _write_json(
        session_dir / "conversation.json",
        [
            {"role": "user", "content": "alpha alpha beta"},
            {"role": "assistant", "content": "alpha beta"},
        ],
    )
    store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
    store.index_session("s1")

    assert store.search("alpha", limit=0) == []
    assert [item.content for item in store.search("alpha", limit=1)] == ["alpha alpha beta"]
    assert store._content_for_ref("s1:message:not-int") == ""
    assert store._content_for_ref("s1:message:99") == ""


def test_reindex_session_removes_stale_evidence(tmp_path: Path):
    sessions_dir = tmp_path / "sessions"
    session_dir = sessions_dir / "s1"
    session_dir.mkdir(parents=True)
    _write_json(session_dir / "meta.json", {"project_name": "sales"})
    _write_json(
        session_dir / "conversation.json",
        [
            {"role": "user", "content": "fresh metric"},
            {"role": "assistant", "content": "stale metric"},
        ],
    )
    store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)

    assert store.index_session("s1") == 2
    _write_json(
        session_dir / "conversation.json",
        [
            {"role": "user", "content": "fresh metric"},
            {"role": "assistant", "content": ""},
        ],
    )

    assert store.index_session("s1") == 1
    assert [item.content for item in store.search("fresh", project_id="sales")] == ["fresh metric"]
    assert store.search("stale", project_id="sales") == []
    assert store.get("ev_s1_1") is None


def test_content_ref_must_match_row_session_id(tmp_path: Path):
    sessions_dir = tmp_path / "sessions"
    s1_dir = sessions_dir / "s1"
    s2_dir = sessions_dir / "s2"
    s1_dir.mkdir(parents=True)
    s2_dir.mkdir(parents=True)
    _write_json(s1_dir / "conversation.json", [{"role": "user", "content": "session one content"}])
    _write_json(s2_dir / "conversation.json", [{"role": "user", "content": "session two secret"}])

    store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
    with store.db.connect() as conn:
        conn.execute(
            """
            INSERT INTO evidence_records
            (id, session_id, project_id, kind, content_ref, summary, embedding_ref, created_at, tags)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "ev_mismatch",
                "s1",
                "",
                EvidenceKind.MESSAGE.value,
                "s2:message:0",
                "mismatch",
                "",
                "2026-05-23T10:00:00",
                "[]",
            ),
        )

    record = store.get("ev_mismatch")

    assert record is not None
    assert record.content == ""


@pytest.mark.parametrize('change',['rejected','deleted','unreadable'])
def test_retrieval_cannot_use_a_stored_summary_after_the_original_disappears_without_reindex(tmp_path,change):
    sessions=tmp_path/'sessions';session=sessions/'s1';session.mkdir(parents=True)
    path=session/'conversation.json'
    message={'role':'assistant','content':'candidate calculation 999 needs verification'}
    _write_json(path,[message])
    store=EvidenceStore(tmp_path/'knowledge',sessions_dir=sessions)
    assert store.index_session('s1')==1
    assert len(store.search('999'))==1
    with store.db.connect() as connection:
        before=dict(connection.execute('SELECT * FROM evidence_records').fetchone())
    if change=='rejected':_write_json(path,[dict(message,publication_rejected=True)])
    elif change=='deleted':_write_json(path,[])
    else:path.write_text('{broken original',encoding='utf-8')
    # The index itself is preserved as historical data. It cannot manufacture
    # a retrievable original from a previously matching summary.
    assert store.get('ev_s1_0').content==''
    assert store.search('999')==[]
    with store.db.connect() as connection:
        assert dict(connection.execute('SELECT * FROM evidence_records').fetchone())==before


@pytest.mark.parametrize('role,text',[
    ('assistant','This is correct; a quoted correction is not a user revision.'),
    ('user','引用原话“不是”，不要把这个引用当作更正。'),
    ('user','Correction: compare the examples; no named business transaction is selected.'),
    ('user','请解释 incorrect 和 correct 的差异。')])
def test_words_and_old_index_labels_never_create_a_typed_user_correction(tmp_path,role,text):
    sessions=tmp_path/'sessions';session=sessions/'words';session.mkdir(parents=True)
    _write_json(session/'conversation.json',[{'role':role,'content':text}])
    store=EvidenceStore(tmp_path/'knowledge',sessions_dir=sessions)
    assert store.index_session('words')==1
    with store.db.connect() as conn:
        conn.execute('UPDATE evidence_records SET kind=? WHERE id=?',
                     (EvidenceKind.USER_CORRECTION.value,'ev_words_0'))
    original=store.db.path.read_bytes()
    record=store.get('ev_words_0')
    assert record.kind==EvidenceKind.MESSAGE and record.content==text
    assert store.db.path.read_bytes()==original  # Historical label stays data, not a migrated authority.


def test_real_named_delta_index_keeps_original_card_scope_and_revision_after_compaction(engine,tmp_path):
    from contextvars import Context
    from data_agent.agent.compact import compact_history,CompactState
    from data_agent.session.history import save_session,load_canonical_history
    from data_agent.llm.client import Response
    from data_agent.agent.compact import COMPACTION_INSTRUCTIONS
    from tests.support.publication_runtime import native_operation_request
    from tests.test_necessary_scope_amendment import _setup,_suspend,_CHANGE,_ORIGINAL
    from tests.test_necessary_scope import answer
    loop,cfg,frame,proposal,_=_setup(engine)
    active=_suspend(loop,frame,proposal)
    selected=answer(loop,active,'confirm_amendment')
    loop._auto_save()
    state=loop.context.analysis_state
    root,=[r for r in state.answer_requirements if r.get('request_root') and r['original_text']==_CHANGE]
    owner,=[r for r in state.answer_requirements if r.get('request_root') and r['original_text']==_ORIGINAL]
    state_path=cfg.sessions_resolved/loop.session_id/'analysis_state.json'
    store=EvidenceStore(tmp_path/'index',sessions_dir=cfg.sessions_resolved)
    store.index_session(loop.session_id)
    record,=[r for r in store.search('orders',limit=100) if r.kind==EvidenceKind.USER_CORRECTION]
    assert record.content==_CHANGE and record.content_ref==loop.session_id+':request:'+root['source_message_ref']
    assert {'business:'+owner['id'],'request:'+root['id'],'dataset:orders',
            'history_revision:'+str(root['source_history_revision']),
            'confirmation:'+selected.confirmation_id,'response:'+selected.response_id,
            'operation:withdraw','operation:scope_amendment'} <= set(record.tags)
    # Two later independent requests move the real change out of the retained
    # tail. Bounded background material makes actual compaction worthwhile.
    native_operation_request(loop,'Archive-only background.\n'+
        'Background reference paragraph; it does not revise the orders business.\n\n'*250,[])
    for original in ('Independent consultation one.','Independent consultation two.'):
        native_operation_request(loop,original,[])
    loop._auto_save()
    private=state_path.read_bytes()
    class Summary:
        def chat(self,messages,system='',tools=None):
            assert system==COMPACTION_INSTRUCTIONS and tools is None
            supplied=json.loads(messages[0]['content'])
            assert set(supplied)=={'focus','archive','messages'}
            assert any(m.get('request_id')==root['source_message_ref'] and m['content']==_CHANGE
                       for m in supplied['messages'])
            return Response(text='The original business and typed changes remain in the canonical archive.')
    compacted=compact_history(loop.session_id,Summary(),loop.messages,CompactState(),token_threshold=1024)
    save_session(compacted,loop.session_id,merge_protect=False)
    assert all(m.get('request_id')!=root['source_message_ref'] for m in compacted)
    assert load_canonical_history(loop.session_id).messages==compacted
    Context().run(lambda:store.index_session(loop.session_id))
    cold=EvidenceStore(tmp_path/'index',sessions_dir=cfg.sessions_resolved)
    restored=Context().run(lambda:cold.get(record.id))
    assert restored.content==record.content and restored.content_ref==record.content_ref
    assert restored.kind==EvidenceKind.USER_CORRECTION and restored.tags==record.tags
    assert state_path.read_bytes()==private
    archive=cfg.sessions_resolved/loop.session_id/'transcripts'/compacted[0]['canonical_transcript']['filename']
    original_archive=archive.read_bytes()
    archive.write_bytes(b'changed archive')
    database=cold.db.path.read_bytes()
    rejected=Context().run(lambda:cold.get(record.id))
    assert rejected.content=='' and rejected.kind==EvidenceKind.MESSAGE and rejected.tags==[]
    assert not [r for r in Context().run(lambda:cold.search('orders',limit=100)) if r.kind==EvidenceKind.USER_CORRECTION]
    assert cold.db.path.read_bytes()==database and state_path.read_bytes()==private
    assert original_archive!=archive.read_bytes()
