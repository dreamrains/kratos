import json
from pathlib import Path

import data_agent.config as config_module
from data_agent.config import AgentConfig
from data_agent.web.app import create_app


def _make_client(tmp_path: Path, monkeypatch):
    cfg = AgentConfig(WORKSPACE_DIR=tmp_path / "workspace", SESSIONS_DIR=tmp_path / "sessions")
    monkeypatch.setattr(config_module, "_config", cfg)
    app = create_app()
    return app.test_client()


class TestEvidenceSearchAPI:
    def test_search_empty_returns_empty(self, tmp_path: Path, monkeypatch):
        client = _make_client(tmp_path, monkeypatch)
        resp = client.get("/api/management/evidence/search?q=test")
        assert resp.status_code == 200
        assert resp.get_json() == []

    def test_search_after_indexing(self, tmp_path: Path, monkeypatch):
        cfg = AgentConfig(WORKSPACE_DIR=tmp_path / "workspace", SESSIONS_DIR=tmp_path / "sessions")
        monkeypatch.setattr(config_module, "_config", cfg)

        sessions_dir = tmp_path / "sessions"
        session_dir = sessions_dir / "s1"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text(
            json.dumps({"session_id": "s1", "project_name": "test"}),
        )
        (session_dir / "conversation.json").write_text(
            json.dumps([{"role": "user", "content": "Revenue analysis for Q1"}]),
        )

        from data_agent.knowledge.evidence import EvidenceStore
        EvidenceStore(cfg.knowledge_dir, sessions_dir=sessions_dir).index_session("s1")

        app = create_app()
        client = app.test_client()
        resp = client.get("/api/management/evidence/search?q=Revenue")
        assert resp.status_code == 200
        results = resp.get_json()
        assert len(results) == 1
        assert "Revenue" in results[0]["summary"]

    def test_search_with_project_filter(self, tmp_path: Path, monkeypatch):
        cfg = AgentConfig(WORKSPACE_DIR=tmp_path / "workspace", SESSIONS_DIR=tmp_path / "sessions")
        monkeypatch.setattr(config_module, "_config", cfg)

        sessions_dir = tmp_path / "sessions"
        session_dir = sessions_dir / "s1"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text(
            json.dumps({"session_id": "s1", "project_name": "alpha"}),
        )
        (session_dir / "conversation.json").write_text(
            json.dumps([{"role": "user", "content": "Revenue analysis"}]),
        )

        from data_agent.knowledge.evidence import EvidenceStore
        EvidenceStore(cfg.knowledge_dir, sessions_dir=sessions_dir).index_session("s1")

        app = create_app()
        client = app.test_client()

        right = client.get("/api/management/evidence/search?q=Revenue&project_id=alpha")
        assert len(right.get_json()) == 1

        wrong = client.get("/api/management/evidence/search?q=Revenue&project_id=wrong")
        assert wrong.get_json() == []
