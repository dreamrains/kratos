from data_agent.config import AgentConfig
import data_agent.config as config
from data_agent.project_manager import ProjectManager


def test_project_manager_uses_projects_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, '_config', AgentConfig(WORKSPACE_DIR=tmp_path / "workspace", _env_file=None))
    mgr = ProjectManager()
    created = mgr.create("revenue", description="Revenue analysis")
    assert created["name"] == "revenue"
    assert (tmp_path / "workspace" / "projects" / "revenue" / "meta.yaml").exists()


def test_new_session_registration_is_idempotent_and_keeps_its_project(tmp_path, monkeypatch):
    from data_agent.session.history import save_session, load_session
    import pytest
    cfg = AgentConfig(
        WORKSPACE_DIR=tmp_path / "workspace",
        SESSIONS_DIR=tmp_path / "sessions",
        _env_file=None,
    )
    monkeypatch.setattr(config, '_config', cfg)
    mgr = ProjectManager()
    mgr.create("revenue")
    save_session([{'role': 'user', 'content': '原项目会话'}], 's1', extra_meta={'project_name': 'revenue'})
    mgr.register_session('revenue', 's1')
    path = cfg.projects_dir / 'revenue' / 'meta.yaml'
    raw = path.read_bytes()
    mgr.register_session('revenue', 's1')
    assert mgr.get('revenue')['sessions'] == ['s1'] and path.read_bytes() == raw
    mgr.create('other')
    other = (cfg.projects_dir / 'other' / 'meta.yaml').read_bytes()
    with pytest.raises(ValueError, match='saved project owner'):
        mgr.register_session('other', 's1')
    with pytest.raises(ValueError, match='saved project owner'):
        mgr.register_session('revenue', 'missing')
    assert (cfg.projects_dir / 'other' / 'meta.yaml').read_bytes() == other
    assert load_session('s1')['project_name'] == 'revenue'
    assert path.read_bytes() == raw
