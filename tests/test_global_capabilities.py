from data_agent.llm.client import ToolCall
import json
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import native_operation_request,native_tool_receipt
from pathlib import Path


def _reset_config(monkeypatch, tmp_path):
    import data_agent.config as config

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(config, "_config", None)

















# S3 rules: a failed durable update must never become an in-memory prompt rule.
import pytest




def test_retired_remote_tools_and_management_have_no_runtime_surface():
    from data_agent.tools import discover_tools
    from data_agent.tools.registry import registry
    from data_agent.config import AgentConfig
    from data_agent.web.app import create_app

    discover_tools()
    retired = {'add_mcp_server', 'enable_mcp_server', 'disable_mcp_server',
               'delete_mcp_server', 'list_mcp_servers', 'call_mcp_tool', 'export_output'}
    assert retired.isdisjoint(registry.tool_names)
    assert all(not tool.origin.startswith('mcp:') for tool in registry._tools.values())
    assert 'mcp_enabled' not in AgentConfig.model_fields
    app = create_app()
    assert all('/mcp/' not in route.rule for route in app.url_map.iter_rules())
    with app.test_client() as client:
        assert client.get('/api/mcp/servers').status_code == 404
        assert client.post('/api/mcp/servers', json={'name': 'retired'}).status_code == 404
        assert '/api/mcp/servers' not in client.get('/api/capabilities').get_json()['endpoints']


def test_static_method_directory_and_exact_read_have_no_management_state(engine):
    from data_agent.skills.catalogue import method_catalogue, method_path
    import hashlib
    rows, originals = method_catalogue()
    assert {r['name'] for r in rows} == {'full_report','ecommerce_promotion'}
    assert all(set(r) == {'name','description','version','path','sha256'} for r in rows)
    assert all(r['description'] for r in rows)
    loop,_=engine
    native_operation_request(loop,'列出当前受版本控制的只读方法材料并读取所列原文片段，保真实文件身份和目录；不启用、安装或注入技能。',['list_skills','read_file'])
    from tests.support.execution_authorization import authorize_existing_request
    author=authorize_existing_request(loop,proposed=[ToolCall('catalogue','list_skills',{})],permitted=['list_skills','read_file'],
        files=[{'path':row['path'],'sha256':row['sha256']} for row in rows])
    receipt,result=native_tool_receipt(loop,'registry','list_skills',{})
    assert receipt and result['skills']==rows
    for r in rows:
        raw=method_path(r['path']).read_bytes()
        assert 'sha256:'+hashlib.sha256(raw).hexdigest()==r['sha256']
        read,page=native_tool_receipt(loop,'registry','read_file',{'path':r['path'],'expected_sha256':r['sha256'].removeprefix('sha256:')})
        assert read,page
        assert page['content']==raw.decode('utf-8').replace('\r\n','\n').replace('\r','\n')[:2000]
    assert len(author.requests)==1
    with pytest.raises(ValueError): method_path('methods/../../config.py')
    from data_agent.tools.registry import registry
    assert not {'load_skill','unload_skill','enable_skill','disable_skill','delete_skill','write_file','edit_file'}.intersection(registry.tool_names)
    from data_agent.web.app import create_app
    with create_app().test_client() as client:
        public=client.get('/api/skills').get_json()
        assert [{k:v for k,v in row.items() if k!='content'} for row in public] == rows
        from data_agent.skills.catalogue import MATERIALS_ROOT
        for name in ('full_report','ecommerce_promotion'):
            raw=(MATERIALS_ROOT/name/'SKILL.md').read_bytes()
            row,=[item for item in public if item['name']==name]
            assert row['content']==raw.decode('utf-8').replace('\r\n','\n')
            assert row['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
        html=client.get('/').get_data(as_text=True)
        assert 'x-text="skill.content"' in html and '查看方法原文' in html
        assert client.post('/api/skills',json={'name':'new','source':'arbitrary'}).status_code == 405
        assert client.post('/api/skills/full_report/disable').status_code == 404


def test_removed_peripheral_products_have_no_tools_commands_or_routes():
    from data_agent.tools import discover_tools
    from data_agent.tools.registry import registry
    from data_agent.web.app import create_app
    discover_tools()
    retired={'export_conversation','search_knowledge','retrieve_knowledge_context','show_project_rules'}
    assert retired.isdisjoint(registry._tools) and 'export_data' in registry._tools
    app=create_app()
    routes={r.rule for r in app.url_map.iter_rules()}
    assert not {f'/api/sessions/<session_id>/{suffix}' for suffix in ('trust','export','export-reply')} & routes
    assert not any(r.startswith(('/api/management/','/api/knowledge/')) for r in routes)
    with app.test_client() as http:
        capabilities=http.get('/api/capabilities').get_json()
        assert {'export','report'}.isdisjoint(c['name'] for c in capabilities['commands'])
        assert not any('export-reply' in path or path.endswith('/trust') for path in capabilities['endpoints'])
        html=http.get('/').get_data(as_text=True)
        assert "togglePopover('export-'" not in html and 'kratos-export.svg' not in html
        assert '仅供查阅与导出' not in html and '历史会话仅供查阅，请新建会话开始分析。' in html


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
    assert {"project", "analysis"} <= command_names
    assert not {"report","export"} & command_names

    assert "tasks" not in command_names
    assert client.get("/api/tasks").status_code == 404

    project = next(item for item in body["commands"] if item["name"] == "project")
    assert project["variants"] == ["create", "list", "select"]
    assert project["cli"] == ["/project create", "/project list", "/project select"]
    assert project["api"] == ["/api/projects", "/api/sessions"]

    capability_ids = {item["id"] for item in body["capabilities"]}
    assert "fallback.python" in capability_ids
    assert "artifact.conversation_export" not in capability_ids
    assert "artifact.analysis_brief" not in capability_ids
    assert "artifact.formal_report" not in capability_ids
    assert "/api/sessions/<session_id>/report" not in body["endpoints"]
