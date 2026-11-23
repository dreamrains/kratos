from tests.support.reference_materials import reference_item,reference_status
"""Read-only reference library and evidence-store edge cases."""

import json
import math
from pathlib import Path

from data_agent.knowledge.evidence import EvidenceStore
from data_agent.knowledge.library import KnowledgeLibrary
from data_agent.knowledge.models import (
    EvidenceKind,
    KnowledgeStatus,
)


# ── Knowledge Library ─────────────────────────────────────────────────


class TestKnowledgeLibraryList:
    def test_retired_origin_remains_data_but_is_never_current_reference_discovery(self, tmp_path: Path):
        from data_agent.knowledge.retrieval import KnowledgeRetrievalService
        library = KnowledgeLibrary(tmp_path / 'knowledge')
        imported = reference_item(library, 'needle formal', 'general', 'needle 42', source='import')
        user = reference_item(library, 'needle controlled', 'general', 'needle 5')
        historical = reference_item(library, 'needle historical', 'general', 'needle 999', source='memory_promotion')
        path = library.root / historical.path
        original = path.read_bytes()
        assert library.get(historical.id).source == 'memory_promotion'
        assert library.get(historical.id).content == 'needle 999'
        with library.db.connect() as conn:
            before = tuple(conn.execute('SELECT * FROM knowledge_items WHERE id=?', (historical.id,)).fetchone())
        archived = path.with_suffix('.unavailable')
        path.rename(archived)  # Search must exclude this origin before trying its unavailable original.
        assert {i.id for i in library.list()} == {imported.id, user.id}
        assert {i.id for i in library.search('needle')} == {imported.id, user.id}
        reader = KnowledgeRetrievalService(root=library.root, sessions_dir=tmp_path / 'sessions')
        found = reader.retrieve('needle')
        assert {i.id for i in found.knowledge_items} == {imported.id, user.id}
        composed = reader.compose_prompt_context(found)
        assert '42' in composed and '999' not in composed
        with library.db.connect() as conn:
            after = tuple(conn.execute('SELECT * FROM knowledge_items WHERE id=?', (historical.id,)).fetchone())
        assert after == before and archived.read_bytes() == original

    def test_list_with_combined_domain_and_status(self, tmp_path: Path):
        library = KnowledgeLibrary(tmp_path / "knowledge")
        reference_item(library, "A", "ecommerce", "Content A")
        reference_item(library, "B", "ecommerce", "Content B")
        b_id = reference_item(library, "C", "general", "Content C").id
        reference_status(library,b_id,KnowledgeStatus.DEPRECATED)

        active_ecom = library.list(domain="ecommerce", status="active")
        assert len(active_ecom) == 2
        assert all(i.domain == "ecommerce" for i in active_ecom)

        deprecated_general = library.list(domain="general", status="deprecated")
        assert len(deprecated_general) == 1
        assert deprecated_general[0].id == b_id

    def test_list_no_filters_returns_all(self, tmp_path: Path):
        library = KnowledgeLibrary(tmp_path / "knowledge")
        reference_item(library, "A", "ecommerce", "Content A")
        reference_item(library, "B", "general", "Content B")

        all_items = library.list()
        assert len(all_items) == 2

    def test_list_empty_result(self, tmp_path: Path):
        library = KnowledgeLibrary(tmp_path / "knowledge")
        assert library.list(domain="nonexistent") == []


class TestKnowledgeLibrarySearch:
    def test_search_no_results(self, tmp_path: Path):
        library = KnowledgeLibrary(tmp_path / "knowledge")
        reference_item(library, "Metric", "general", "Revenue definition")
        assert library.search("xyzzy no match") == []

    def test_search_empty_query_terms_returns_empty(self, tmp_path: Path):
        library = KnowledgeLibrary(tmp_path / "knowledge")
        reference_item(library, "Metric", "general", "Revenue definition")
        assert library.search("   ") == []

    def test_search_respects_limit(self, tmp_path: Path):
        library = KnowledgeLibrary(tmp_path / "knowledge")
        for i in range(10):
            reference_item(library, f"Revenue item {i}", "general", f"Revenue definition {i}")
        results = library.search("Revenue", limit=3)
        assert len(results) <= 3

    def test_search_chinese_content(self, tmp_path: Path):
        library = KnowledgeLibrary(tmp_path / "knowledge")
        reference_item(library,
            "GMV定义",
            "ecommerce",
            "GMV = 已支付订单金额，排除取消订单。",
            summary="GMV指标定义",
            tags=["指标"],
        )
        results = library.search("GMV 排除")
        assert len(results) == 1
        assert "GMV" in results[0].title

    def test_search_finds_by_tag(self, tmp_path: Path):
        library = KnowledgeLibrary(tmp_path / "knowledge")
        reference_item(library, "Metric", "general", "Content", tags=["revenue", "kpi"])
        results = library.search("kpi")
        assert len(results) == 1


class TestKnowledgeLibraryEdgeCases:
    def test_get_nonexistent_returns_none(self, tmp_path: Path):
        library = KnowledgeLibrary(tmp_path / "knowledge")
        assert library.get("kn_nonexistent") is None

    def test_deprecated_item_content_still_readable(self, tmp_path: Path):
        library = KnowledgeLibrary(tmp_path / "knowledge")
        item = reference_item(library, "Rule", "general", "Original content")
        reference_status(library,item.id,KnowledgeStatus.DEPRECATED)
        loaded = library.get(item.id)
        assert loaded is not None
        assert loaded.content == "Original content"
        assert loaded.status == KnowledgeStatus.DEPRECATED

# ── Evidence Store ────────────────────────────────────────────────────


class TestEvidenceStoreGet:
    def test_get_returns_indexed_record(self, tmp_path: Path):
        sessions_dir = tmp_path / "sessions"
        session_dir = sessions_dir / "s1"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text(
            json.dumps({"session_id": "s1", "project_name": "test"}),
        )
        (session_dir / "conversation.json").write_text(
            json.dumps([{"role": "user", "content": "Hello world"}]),
        )

        store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
        store.index_session("s1")
        record = store.get("ev_s1_0")
        assert record is not None
        assert record.session_id == "s1"
        assert "Hello world" in record.content

    def test_get_nonexistent_returns_none(self, tmp_path: Path):
        store = EvidenceStore(tmp_path / "knowledge", sessions_dir=tmp_path / "sessions")
        assert store.get("ev_nonexistent_0") is None


class TestEvidenceStoreEdgeCases:
    def test_index_empty_session_returns_zero(self, tmp_path: Path):
        sessions_dir = tmp_path / "sessions"
        session_dir = sessions_dir / "empty"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text("{}")
        (session_dir / "conversation.json").write_text("[]")

        store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
        assert store.index_session("empty") == 0

    def test_index_session_skips_non_dict_messages(self, tmp_path: Path):
        sessions_dir = tmp_path / "sessions"
        session_dir = sessions_dir / "mixed"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text("{}")
        (session_dir / "conversation.json").write_text(
            json.dumps([
                {"role": "user", "content": "Valid"},
                "not a dict",
                42,
                {"role": "assistant", "content": "Also valid"},
            ]),
        )

        store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
        count = store.index_session("mixed")
        assert count == 2

    def test_index_multiple_sessions(self, tmp_path: Path):
        sessions_dir = tmp_path / "sessions"
        for sid in ("s1", "s2"):
            d = sessions_dir / sid
            d.mkdir(parents=True)
            (d / "meta.json").write_text(
                json.dumps({"session_id": sid, "project_name": "proj"}),
            )
            (d / "conversation.json").write_text(
                json.dumps([{"role": "user", "content": f"Message in {sid}"}]),
            )

        store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
        assert store.index_session("s1") == 1
        assert store.index_session("s2") == 1

        results = store.search("Message")
        assert len(results) == 2

    def test_search_without_project_filter(self, tmp_path: Path):
        sessions_dir = tmp_path / "sessions"
        session_dir = sessions_dir / "s1"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text(
            json.dumps({"session_id": "s1", "project_name": "alpha"}),
        )
        (session_dir / "conversation.json").write_text(
            json.dumps([{"role": "user", "content": "Revenue analysis"}]),
        )

        store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
        store.index_session("s1")

        results = store.search("Revenue", project_id="")
        assert len(results) == 1

    def test_search_wrong_project_returns_empty(self, tmp_path: Path):
        sessions_dir = tmp_path / "sessions"
        session_dir = sessions_dir / "s1"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text(
            json.dumps({"session_id": "s1", "project_name": "alpha"}),
        )
        (session_dir / "conversation.json").write_text(
            json.dumps([{"role": "user", "content": "Revenue analysis"}]),
        )

        store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
        store.index_session("s1")

        results = store.search("Revenue", project_id="wrong_project")
        assert results == []

    def test_index_session_with_chinese_content(self, tmp_path: Path):
        sessions_dir = tmp_path / "sessions"
        session_dir = sessions_dir / "cn_session"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text(
            json.dumps({"session_id": "cn_session", "project_name": "游戏分析"}),
            encoding="utf-8",
        )
        (session_dir / "conversation.json").write_text(
            json.dumps([
                {"role": "user", "content": "请分析游戏A的留存率"},
                {"role": "assistant", "content": "正在分析留存数据，DAU环比增长15%"},
            ], ensure_ascii=False),
            encoding="utf-8",
        )

        store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
        count = store.index_session("cn_session")
        assert count == 2

        results = store.search("留存率", project_id="游戏分析")
        assert len(results) >= 1
        assert "留存" in results[0].content

    def test_index_nonexistent_session_returns_zero(self, tmp_path: Path):
        store = EvidenceStore(tmp_path / "knowledge", sessions_dir=tmp_path / "sessions")
        assert store.index_session("nonexistent") == 0

    def test_index_session_with_project_id_meta(self, tmp_path: Path):
        """Test that project_id field in meta.json is also read."""
        sessions_dir = tmp_path / "sessions"
        session_dir = sessions_dir / "s1"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text(
            json.dumps({"session_id": "s1", "project_id": "my_project"}),
        )
        (session_dir / "conversation.json").write_text(
            json.dumps([{"role": "user", "content": "Hello"}]),
        )

        store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
        store.index_session("s1")

        record = store.get("ev_s1_0")
        assert record.project_id == "my_project"

    def test_search_empty_query_returns_empty(self, tmp_path: Path):
        sessions_dir = tmp_path / "sessions"
        session_dir = sessions_dir / "s1"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text("{}")
        (session_dir / "conversation.json").write_text(
            json.dumps([{"role": "user", "content": "Hello"}]),
        )

        store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
        store.index_session("s1")
        assert store.search("   ") == []

    def test_search_zero_limit_returns_empty(self, tmp_path: Path):
        sessions_dir = tmp_path / "sessions"
        session_dir = sessions_dir / "s1"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text("{}")
        (session_dir / "conversation.json").write_text(
            json.dumps([{"role": "user", "content": "Hello"}]),
        )

        store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
        store.index_session("s1")
        assert store.search("Hello", limit=0) == []

    def test_message_with_non_string_content(self, tmp_path: Path):
        """Test that messages with dict/list content are JSON-serialized."""
        sessions_dir = tmp_path / "sessions"
        session_dir = sessions_dir / "s1"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text("{}")
        (session_dir / "conversation.json").write_text(
            json.dumps([{"role": "assistant", "content": {"type": "text", "text": "Nested"}}]),
        )

        store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
        count = store.index_session("s1")
        assert count == 1
        record = store.get("ev_s1_0")
        assert "Nested" in record.content

    def test_reindex_session_updates_evidence(self, tmp_path: Path):
        sessions_dir = tmp_path / "sessions"
        session_dir = sessions_dir / "s1"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text("{}", encoding="utf-8")
        (session_dir / "conversation.json").write_text(
            json.dumps([{"role": "user", "content": "Version 1"}]),
            encoding="utf-8",
        )

        store = EvidenceStore(tmp_path / "knowledge", sessions_dir=sessions_dir)
        store.index_session("s1")
        assert store.search("Version 1")

        (session_dir / "conversation.json").write_text(
            json.dumps([
                {"role": "user", "content": "Version 2 updated"},
                {"role": "assistant", "content": "Version 2 confirmed"},
            ]),
            encoding="utf-8",
        )
        store.index_session("s1")

        results = store.search("Version")
        assert len(results) == 2
        summaries = [r.summary for r in results]
        assert any("Version 2 updated" in s for s in summaries)
        assert any("Version 2 confirmed" in s for s in summaries)
        # Old evidence should be gone
        assert not any("Version 1" in s for s in summaries)
