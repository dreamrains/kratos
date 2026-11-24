import json

from data_agent.config import get_config
def _use_tmp_state(tmp_path):
    cfg = get_config()
    old_sessions = cfg.sessions_dir
    cfg.sessions_dir = tmp_path / "sessions"
    return cfg, old_sessions


def _restore_state(cfg, old_sessions):
    cfg.sessions_dir = old_sessions
def test_web_capabilities_describe_cli_parity_and_local_mode():
    from data_agent.web.app import create_app

    app = create_app()
    client = app.test_client()
    resp = client.get("/api/capabilities")

    assert resp.status_code == 200
    body = resp.get_json()
    assert body["terminology"]["primary_entity"] == "project"
    assert body["mode"]["profile"] == "local_personal_client"
    assert body["mode"]["local_execution"] is True
    assert body["privacy"]["default_host"] == "127.0.0.1"
    assert body['privacy']['llm_role'] == 'request_understanding_analysis_and_explanation'
    assert '/api/upload' in body['endpoints'] and '/api/uploads' not in body['endpoints']
    assert any(rule.rule=='/api/upload' and 'POST' in rule.methods for rule in app.url_map.iter_rules())

    command_names = {item["name"] for item in body["commands"]}
    assert {"project", "analysis", "export"} <= command_names
    assert "report" not in command_names

    assert "tasks" not in command_names
    assert client.get("/api/tasks").status_code == 404

    project = next(item for item in body["commands"] if item["name"] == "project")
    assert project["variants"] == ["create", "list", "select"]
    assert project["cli"] == ["/project create", "/project list", "/project select"]
    assert project["api"] == ["/api/projects", "/api/sessions"]

    export = next(item for item in body["commands"] if item["name"] == "export")
    assert set(export["formats"]) == {"markdown", "html"}
    assert all("pdf" not in entry for entry in export["cli"])
    assert all("pdf" not in entry for entry in export["api"])

    capability_ids = {item["id"] for item in body["capabilities"]}
    assert "fallback.python" in capability_ids
    assert "artifact.conversation_export" in capability_ids
    assert "artifact.analysis_brief" not in capability_ids
    assert "artifact.formal_report" not in capability_ids
    assert "/api/sessions/<session_id>/report" not in body["endpoints"]


def test_web_analysis_state_endpoint_and_reset(tmp_path):
    cfg, old_sessions = _use_tmp_state(tmp_path)
    session_id = "web_analysis_state"
    state_dir = tmp_path / "sessions" / session_id
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "analysis_state.json").write_text(
        json.dumps(
            {
                "session_id": session_id,
                "project_name": "Revenue",
                "goal": "分析收入下降原因",
                "stage": "execute",
                "data_state": "data_loaded",
                "data_requirements": [{"id": "req_1", "goal": "收入分析"}],
                "analysis_spec": {"id": "spec_1", "goal": "收入下降归因"},
                "evidence_records": [{"id": "ev_1", "claim": "收入下降主要来自渠道 A"}],
                "pending_confirmations": [{"id": "cf_1", "status": "pending"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    try:
        from data_agent.web.app import create_app

        client = create_app().test_client()
        resp = client.get(f"/api/sessions/{session_id}/analysis")

        assert resp.status_code == 200
        body = resp.get_json()
        assert "state" not in body and "goal" not in body["summary"]
        from data_agent.agent.analysis_state import load_analysis_state
        assert load_analysis_state(session_id).goal == "分析收入下降原因"
        assert body["summary"]["requirements"] == 1
        assert body["summary"]["has_spec"] is True
        assert body["summary"]["evidence_records"] == 1
        assert body["summary"]["workflow_notes"] == 1
        assert body["summary"]["pending_confirmations"] == 0

        reset_resp = client.post(f"/api/sessions/{session_id}/analysis/reset")
        assert reset_resp.status_code == 200
        reset_body = reset_resp.get_json()
        assert "state" not in reset_body and "goal" not in reset_body["summary"]
        assert load_analysis_state(session_id).goal == ""
        assert reset_body["summary"]["stage"] == "discover"
        assert reset_body["summary"]["evidence_records"] == 0
    finally:
        _restore_state(cfg, old_sessions)
