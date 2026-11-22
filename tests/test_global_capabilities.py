import json
from pathlib import Path


def _reset_config(monkeypatch, tmp_path):
    import data_agent.config as config

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(config, "_config", None)

















# S3 rules: a failed durable update must never become an in-memory prompt rule.
import pytest


def _rule_write_fault(monkeypatch, path, content, fault):
    text_write,bytes_write,replace = Path.write_text,Path.write_bytes,Path.replace
    state={"fired":False}
    def candidate(p,value):
        return p.parent==path.parent and value==(content.encode("utf-8") if isinstance(value,bytes) else content)
    def write_text(p,value,*args,**kw):
        if not state["fired"] and p==path and candidate(p,value):
            state["fired"]=True
            if fault=="partial":text_write(p,value[:2],*args,**kw)
            elif fault=="after_replace":text_write(p,value,*args,**kw)
            raise OSError("injected rule write "+fault)
        return text_write(p,value,*args,**kw)
    def write_bytes(p,value,*args,**kw):
        if not state["fired"] and candidate(p,value) and fault in {"deny","partial"}:
            state["fired"]=True
            if fault=="partial":bytes_write(p,value[:2],*args,**kw)
            raise OSError("injected rule write "+fault)
        return bytes_write(p,value,*args,**kw)
    def commit(p,target,*args,**kw):
        if not state["fired"] and Path(target)==path and p.read_bytes()==content.encode("utf-8"):
            state["fired"]=True
            if fault=="after_replace":replace(p,target,*args,**kw)
            raise OSError("injected rule write "+fault)
        return replace(p,target,*args,**kw)
    monkeypatch.setattr(Path,"write_text",write_text)
    monkeypatch.setattr(Path,"write_bytes",write_bytes)
    monkeypatch.setattr(Path,"replace",commit)
    return state


@pytest.mark.parametrize("existing",[False,True])
@pytest.mark.parametrize("fault",["deny","partial","before_replace","after_replace"])
def test_rule_persistence_registry_failure_preserves_disk_cache_and_next_prompt(tmp_path,monkeypatch,existing,fault):
    from data_agent.knowledge.rules import ProjectRules
    from data_agent.tools import knowledge_tools
    from data_agent.tools.registry import registry
    from data_agent.agent.context import AgentContext,use_agent_context
    from data_agent.session.workspace import Workspace
    path=tmp_path/"knowledge/project_rules.md";path.parent.mkdir(parents=True)
    old="OLD_RULE：按真实来源回答。\n";new="NEW_RULE：不应注入失败的规则。\n"
    if existing:path.write_bytes(old.encode("utf-8"))
    rules=ProjectRules(path=path)
    if existing:assert rules.content==old
    previous=(rules._content,rules._loaded)
    monkeypatch.setattr(knowledge_tools,"_project_rules",rules)
    fault_state=_rule_write_fault(monkeypatch,path,new,fault)
    with use_agent_context(AgentContext(session_id="rules_current",workspace=Workspace())):
        result=registry.execute("update_project_rules",{"content":new})
        assert fault_state["fired"] and json.loads(result.summary).get("error"),result.summary
        assert (rules._content,rules._loaded)==previous
        assert path.exists()==existing
        if existing:
            assert path.read_bytes()==old.encode("utf-8")
            assert registry.execute("show_project_rules",{}).summary=="<project_rules>\n"+old+"\n</project_rules>"
            assert ProjectRules(path=path).content==old
    assert not list(path.parent.glob(".atomic-*.tmp"))


@pytest.mark.parametrize("content",["", "中文\n规则二", "line1\r\nline2\rfinal", "x"*10000])
def test_rule_persistence_update_matches_exact_durable_reload(tmp_path,content):
    from data_agent.knowledge.rules import ProjectRules
    path=tmp_path/"project_rules.md";rules=ProjectRules(path=path)
    result=rules.update(content)
    assert "已更新" in result
    assert rules.content==ProjectRules(path=path).content==content
    assert path.read_bytes()==content.encode("utf-8")


@pytest.mark.parametrize("fault",["deny","partial","before_replace","after_replace"])
def test_rule_persistence_default_creation_failure_has_no_ghost_file_or_cache(tmp_path,monkeypatch,fault):
    from data_agent.knowledge.rules import ProjectRules
    path=tmp_path/"project_rules.md";rules=ProjectRules(path=path)
    state=_rule_write_fault(monkeypatch,path,rules._default_rules(),fault)
    with pytest.raises(OSError):rules.load()
    assert state["fired"] and not path.exists() and rules._content=="" and not rules._loaded


def test_rule_persistence_show_merges_only_global_and_current_session(tmp_path,monkeypatch):
    from data_agent.config import get_config
    from data_agent.knowledge.rules import ProjectRules
    from data_agent.tools import knowledge_tools
    from data_agent.tools.registry import registry
    from data_agent.agent.context import AgentContext,use_agent_context
    from data_agent.session.workspace import Workspace
    cfg=get_config();monkeypatch.setattr(cfg,"sessions_dir",tmp_path/"sessions")
    rules=ProjectRules(path=tmp_path/"global_rules.md");rules.update("GLOBAL_RULE")
    rules.update_session_rules("rules_A","LOCAL_A")
    rules.update_session_rules("rules_B","LOCAL_B")
    monkeypatch.setattr(knowledge_tools,"_project_rules",rules)
    for sid,own,other in [("rules_A","LOCAL_A","LOCAL_B"),("rules_B","LOCAL_B","LOCAL_A")]:
        with use_agent_context(AgentContext(session_id=sid,workspace=Workspace())):
            value=registry.execute("show_project_rules",{}).summary
            assert "GLOBAL_RULE" in value and own in value and other not in value


@pytest.mark.parametrize("mode",["session","object","promote","migrate"])
@pytest.mark.parametrize("existing",[False,True])
@pytest.mark.parametrize("fault",["partial","after_replace"])
def test_rule_persistence_shared_writer_preserves_helper_destination_and_source(tmp_path,monkeypatch,mode,existing,fault):
    from data_agent.config import get_config
    from data_agent.knowledge.rules import ProjectRules
    cfg=get_config();monkeypatch.setattr(cfg,"sessions_dir",tmp_path/"sessions");monkeypatch.setattr(cfg,"workspace_dir",tmp_path/"workspace")
    rules=ProjectRules(path=tmp_path/"global.md")
    source=rules._session_knowledge_path("source") if mode=="promote" else rules._object_knowledge_path("source")
    source.parent.mkdir(parents=True,exist_ok=True);source.write_bytes("SOURCE\r\n规则".encode("utf-8"))
    target=rules._session_knowledge_path("target") if mode=="session" else rules._object_knowledge_path("target")
    target.parent.mkdir(parents=True,exist_ok=True)
    old="OLD\r\n规则";new="NEW\r\n规则"
    if existing:target.write_bytes(old.encode("utf-8"))
    expected=((old+"\n---\n") if existing else "")+"SOURCE\r\n规则" if mode in {"promote","migrate"} else new
    state=_rule_write_fault(monkeypatch,target,expected,fault)
    with pytest.raises(OSError):
        if mode=="session":rules.update_session_rules("target",new)
        elif mode=="object":rules.update_object_rules("target",new)
        elif mode=="promote":rules.promote_to_object("source","target")
        else:rules.migrate_between_objects("source","source","target")
    assert state["fired"] and target.exists()==existing
    if existing:assert target.read_bytes()==old.encode("utf-8")
    assert source.read_bytes()=="SOURCE\r\n规则".encode("utf-8")
    assert not list(target.parent.glob(".atomic-*.tmp"))


@pytest.mark.parametrize("mode",["session","object","promote","migrate"])
def test_rule_persistence_shared_writer_exact_merge_and_reload(tmp_path,monkeypatch,mode):
    from data_agent.config import get_config
    from data_agent.knowledge.rules import ProjectRules
    cfg=get_config();monkeypatch.setattr(cfg,"sessions_dir",tmp_path/"sessions");monkeypatch.setattr(cfg,"workspace_dir",tmp_path/"workspace")
    rules=ProjectRules(path=tmp_path/"global.md");text="中文\r\n第二行"
    if mode=="session":
        rules.update_session_rules("target",text);path=rules._session_knowledge_path("target");loaded=rules._load_session_rules("target")
    elif mode=="object":
        rules.update_object_rules("target",text);path=rules._object_knowledge_path("target");loaded=rules._load_object_rules("target")
    else:
        rules.update_object_rules("target","OLD")
        if mode=="promote":rules.update_session_rules("source",text);assert rules.promote_to_object("source","target")=={"promoted":True}
        else:rules.update_object_rules("source",text);assert rules.migrate_between_objects("source","source","target")=={"migrated":True}
        text="OLD\n---\n"+text;path=rules._object_knowledge_path("target");loaded=rules._load_object_rules("target")
    assert path.read_bytes()==text.encode("utf-8") and loaded==text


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


def test_static_method_directory_and_exact_read_have_no_management_state():
    from data_agent.skills.catalogue import method_catalogue, method_path
    from data_agent.tools.skill_tools import list_skills
    import hashlib
    rows, originals = method_catalogue()
    assert {r['name'] for r in rows} == {'full_report','ecommerce_promotion'}
    assert all(set(r) == {'name','description','version','path','sha256'} for r in rows)
    assert all(r['description'] for r in rows)
    assert json.loads(list_skills())['skills'] == rows
    for r in rows:
        assert 'sha256:' + hashlib.sha256(method_path(r['path']).read_bytes()).hexdigest() == r['sha256']
    with pytest.raises(ValueError): method_path('methods/../../config.py')
    from data_agent.tools.registry import registry
    assert not {'load_skill','unload_skill','enable_skill','disable_skill','delete_skill','write_file','edit_file'}.intersection(registry.tool_names)
    from data_agent.web.app import create_app
    with create_app().test_client() as client:
        assert client.get('/api/skills').get_json() == rows
        assert client.post('/api/skills',json={'name':'new','source':'arbitrary'}).status_code == 405
        assert client.post('/api/skills/full_report/disable').status_code == 404
