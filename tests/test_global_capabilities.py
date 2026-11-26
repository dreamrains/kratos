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


def test_rule_persistence_show_merges_only_global_and_current_session(tmp_path,monkeypatch):
    from data_agent.config import get_config
    from data_agent.knowledge.rules import ProjectRules
    from data_agent.tools import knowledge_tools
    from data_agent.tools.registry import registry
    from data_agent.agent.context import AgentContext,use_agent_context
    from data_agent.session.workspace import Workspace
    cfg=get_config();monkeypatch.setattr(cfg,"sessions_dir",tmp_path/"sessions")
    rules=ProjectRules(path=tmp_path/"global_rules.md");rules.path.write_text("GLOBAL_RULE",encoding="utf-8")
    rules._session_knowledge_path("rules_A").write_text("LOCAL_A",encoding="utf-8")
    rules._session_knowledge_path("rules_B").write_text("LOCAL_B",encoding="utf-8")
    monkeypatch.setattr(knowledge_tools,"get_project_rules",lambda:rules)
    for sid,own,other in [("rules_A","LOCAL_A","LOCAL_B"),("rules_B","LOCAL_B","LOCAL_A")]:
        from data_agent.agent.loop import AgentLoop
        loop=AgentLoop(client=object(),session_id=sid)
        with use_agent_context(loop.context):
            native_operation_request(loop,'显示当前会话规则及全局规则，不读取其他会话规则。',['show_project_rules'])
            from data_agent.llm.client import ToolCall
            from tests.support.execution_authorization import authorize_existing_request
            authorize_existing_request(loop,permitted=('show_project_rules',),
                proposed=[ToolCall('current_rules','show_project_rules',{})])
            receipt,result=native_tool_receipt(loop,'registry','show_project_rules',{},result_kind='tool')
            assert not result.is_error,result
            value=result.summary
            assert "GLOBAL_RULE" in value and own in value and other not in value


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
        assert client.get('/api/skills').get_json() == rows
        assert client.post('/api/skills',json={'name':'new','source':'arbitrary'}).status_code == 405
        assert client.post('/api/skills/full_report/disable').status_code == 404
