from tests.support.reference_materials import reference_item,reference_status
from pathlib import Path

from data_agent.knowledge.library import KnowledgeLibrary
from data_agent.knowledge.models import KnowledgeStatus


def test_create_search_and_read_knowledge_item(tmp_path: Path):
    library = KnowledgeLibrary(tmp_path / "knowledge")

    item = reference_item(library,
        title="GMV definition",
        domain="ecommerce",
        content="GMV = paid order amount excluding canceled orders.",
        summary="Defines GMV.",
        tags=["metric", "revenue"],
    )

    assert item.status == KnowledgeStatus.ACTIVE
    assert item.domain == "ecommerce"
    assert (tmp_path / "knowledge" / "library" / "ecommerce").exists()

    loaded = library.get(item.id)
    assert loaded is not None
    assert loaded.content == "GMV = paid order amount excluding canceled orders."

    results = library.search("paid canceled", domain="ecommerce")
    assert [result.id for result in results] == [item.id]


def test_deprecated_knowledge_is_hidden_from_default_search(tmp_path: Path):
    library = KnowledgeLibrary(tmp_path / "knowledge")
    item = reference_item(library,
        title="Old rule",
        domain="general",
        content="Use the old rule.",
        summary="Old rule.",
    )

    reference_status(library,item.id,KnowledgeStatus.DEPRECATED)

    assert library.get(item.id).status == KnowledgeStatus.DEPRECATED
    assert library.search("old rule") == []
    assert library.search("old rule", include_deprecated=True)[0].id == item.id


# S3: independent disk/SQLite oracles across the existing public interfaces.
import json
import ast
import pytest


def _knowledge_storage_fixture(engine, monkeypatch):
    from data_agent.tools import knowledge_tools
    from data_agent.web.app import create_app
    loop, cfg = engine
    library = KnowledgeLibrary(cfg.knowledge_dir)
    monkeypatch.setattr(knowledge_tools, "_knowledge_library", library)
    app = create_app()
    app.config["PROPAGATE_EXCEPTIONS"] = False
    return library, app.test_client()


@pytest.mark.parametrize("route",["library","registry","http"])
def test_knowledge_storage_missing_source_is_not_fabricated_as_empty(engine,monkeypatch,route):
    library,http = _knowledge_storage_fixture(engine,monkeypatch)
    item = reference_item(library, "Original", "general", "OLD CONTENT")
    (library.root/item.path).unlink()
    if route=="library":
        with pytest.raises(FileNotFoundError): library.get(item.id)
    elif route=="registry":
        from tests.support.publication_runtime import native_method_result
        assert "error" in json.loads(native_method_result(engine[0],"search_knowledge",{"query":"Original"}).summary)
    else:
        assert http.get("/api/management/knowledge/search?q=Original").status_code == 500

from tests.test_trusted_publication_semantics import engine
