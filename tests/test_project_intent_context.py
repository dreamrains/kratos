from tests.support.publication_runtime import _NativeProductModel
from tests.test_trusted_publication_semantics import engine
import json
import sys

import pandas as pd

from data_agent.agent.analysis_state import load_analysis_state
from data_agent.agent.context import AgentContext, use_agent_context
from data_agent.agent.loop import AgentLoop
from tests.support.publication_runtime import native_operation_request,native_tool_receipt,native_method_call
from tests.support.publication_inputs import persist_original_data

from data_agent.session.workspace import Workspace, workspace
from data_agent.tools.registry import registry


def test_workspace_is_isolated_by_agent_context(engine):
    origin,_=engine;origin._reset_turn_tracking()
    a=AgentLoop(client=object(),auxiliary_llm_client=_NativeProductModel('',None,None,{},[],authorization_permissions=('list_data',)),session_id='ctx_a');b=AgentLoop(client=object(),auxiliary_llm_client=_NativeProductModel('',None,None,{},[],authorization_permissions=('list_data',)),session_id='ctx_b')
    for loop,name,column in [(a,'a_only','a'),(b,'b_only','b')]:
        with use_agent_context(loop.context):persist_original_data(loop,name,pd.DataFrame({column:[1 if column=='a' else 2]}))
    for loop,name,other in [(a,'a_only','b_only'),(b,'b_only','a_only'),(a,'a_only','b_only')]:
        with use_agent_context(loop.context):
            assert not workspace.list_datasets()
            native_operation_request(loop,'仅列出本会话的'+name+'准确来源元信息，不读取另一个会话或继承其许可。',['list_data'])
            rid,result=native_tool_receipt(loop,'registry','list_data',{})
            assert rid and set(result['datasets'])=={name}
            assert name in workspace.list_datasets() and other not in workspace.list_datasets()
            loop._reset_turn_tracking()
            assert not workspace.list_datasets() and workspace.get(name) is None


def test_tool_groups_are_isolated_by_agent_context():
    ctx_a = AgentContext(session_id="tools_a", workspace=Workspace())
    ctx_b = AgentContext(session_id="tools_b", workspace=Workspace())

    with use_agent_context(ctx_a):
        registry.reset_groups()
        registry.activate_groups({"report"})
        assert "report" in ctx_a.active_tool_groups

    with use_agent_context(ctx_b):
        registry.reset_groups()
        assert "report" not in ctx_b.active_tool_groups
        assert ctx_b.active_tool_groups == {"core"}


def test_turn_intent_planner_core_cases(engine,monkeypatch):
    from tests.support.publication_runtime import prepare_original_request
    loop,_=engine

    for original in ['I want to evaluate whether a savings card should keep operating. What data do I need?',
            'filter revenue','报告','review dataset structure and suggest useful analysis paths']:
        root=prepare_original_request(loop,original)
        assert root['original_text']==original and not root.get('necessary_deliveries')
        assert not loop.context.analysis_state.analysis_spec and 'analysis_plan' not in loop.context.analysis_state.to_dict()
    assert not loop.context.analysis_state.pending_confirmations

def test_build_system_prompt_escapes_literal_json_examples():
    from data_agent.agent.prompts import build_system_prompt

    loaded = "- main: 10 rows x 3 cols, columns: date, revenue, channel"
    cases = [
        "filter revenue",
        "analyze revenue trend",
        "generate a complete analysis report",
    ]

    for user_input in cases:
        prompt = build_system_prompt(
            tool_list="load_data, create_chart",
            session_context=loaded,
            user_input=user_input,
        )
        assert "load_data, create_chart" in prompt
        assert loaded in prompt and "<untrusted_session_context>" in prompt
        assert "{tool_list}" not in prompt and "{session_context}" not in prompt

def test_report_prompt_uses_conversation_synthesis_instead_of_report_tools(engine):
    from data_agent.agent.prompts import build_system_prompt
    from tests.support.publication_runtime import _NativeProductModel

    loaded = "- main: 10 rows x 3 cols, columns: date, revenue, channel"
    prompt = build_system_prompt(
        tool_list="create_chart, record_evidence_record, export_conversation",
        session_context=loaded,
        user_input="generate a complete analysis report",
    )

    assert "record_evidence_record" in prompt
    assert "submit_answer" in prompt
    assert "<accepted_turn>" not in prompt
    loop, _ = engine
    content = "The report should explain the evidence and the scope of its conclusions."
    author = _NativeProductModel(content, None, None, None, [])
    loop.client = loop.auxiliary_llm_client = author
    from tests.support.review_observation import observed_turn
    reply = observed_turn(loop,"generate a complete analysis report").content
    assert content in reply
    assert len(author.audit_requests) == 1
    assert not author.calls
    assert len(loop.context.analysis_state.accepted_answers) == 1

def test_data_command_parses_multiple_quoted_paths_and_context():
    from data_agent.agent.repl import _format_data_command_prompt, _parse_data_command_args

    args = (
        '"C:\\Users\\duguy\\Desktop\\card_flow.xlsx" '
        '"C:\\Users\\duguy\\Desktop\\card_orders.xlsx"\n'
        "# 概述\n"
        "分析省钱卡收益"
    )

    parsed = _parse_data_command_args(args)

    assert parsed.paths == [
        "C:\\Users\\duguy\\Desktop\\card_flow.xlsx",
        "C:\\Users\\duguy\\Desktop\\card_orders.xlsx",
    ]
    assert parsed.context == "# 概述\n分析省钱卡收益"
    assert parsed.data_file == "C:\\Users\\duguy\\Desktop\\card_flow.xlsx; C:\\Users\\duguy\\Desktop\\card_orders.xlsx"

    prompt = _format_data_command_prompt(parsed)
    assert "card_flow.xlsx" in prompt
    assert "card_orders.xlsx" in prompt
    assert "分析省钱卡收益" in prompt


def test_load_data_does_not_classify_user_desktop_as_system_path():
    if sys.platform != "win32":
        return

    from data_agent.tools.data_io import _resolve_source

    try:
        _resolve_source("C:\\Users\\duguy\\Desktop\\missing_data_file.xlsx")
    except FileNotFoundError:
        pass
    except ValueError as exc:
        raise AssertionError("user Desktop files should not be treated as system paths") from exc


def test_session_project_name_is_canonical(tmp_path):
    from data_agent import config
    from data_agent.config import AgentConfig
    from data_agent.session.history import load_session, list_sessions, save_session

    old_cfg = config._config
    config._config = AgentConfig(WORKSPACE_DIR=tmp_path / "workspace", SESSIONS_DIR=tmp_path / "sessions")
    try:
        sid = save_session(
            [{"role": "user", "content": "hello"}],
            "project_session",
            extra_meta={"project_name": "savings_card"},
        )
        loaded = load_session(sid)
        assert loaded["project_name"] == "savings_card"
        assert "object_name" not in loaded

        sessions = list_sessions(project_name="savings_card")
        assert len(sessions) == 1
        assert sessions[0]["project_name"] == "savings_card"
        assert "object_name" not in sessions[0]
    finally:
        config._config = old_cfg


def test_session_meta_uses_project_name_only(tmp_path):
    from data_agent import config
    from data_agent.config import AgentConfig
    from data_agent.session.history import load_session, save_session

    old_cfg = config._config
    config._config = AgentConfig(WORKSPACE_DIR=tmp_path / "workspace", SESSIONS_DIR=tmp_path / "sessions")
    try:
        save_session([{"role": "user", "content": "hello"}], "s1", extra_meta={"project_name": "revenue"})
        loaded = load_session("s1")
        assert loaded["project_name"] == "revenue"
        assert "object_name" not in loaded
    finally:
        config._config = old_cfg


def test_history_save_preserves_project_without_legacy_writer_or_existing_session_move(tmp_path, monkeypatch):
    import pytest
    import data_agent.config as config
    import data_agent.session.history as history
    from data_agent.config import AgentConfig
    cfg = AgentConfig(WORKSPACE_DIR=tmp_path / 'workspace', SESSIONS_DIR=tmp_path / 'sessions', _env_file=None)
    monkeypatch.setattr(config, '_config', cfg)
    messages = [{'role': 'user', 'content': '原项目的完整历史'}]
    history.save_session(messages, 'owner', extra_meta={'project_name': 'revenue'})
    # Ordinary save/rewind callers may omit unrelated metadata; that is not an
    # authorized move or unbind of this existing session.
    history.save_session(messages, 'owner')
    assert history.load_session('owner')['project_name'] == 'revenue'
    root = cfg.sessions_resolved / 'owner'
    before = {path.name: path.read_bytes() for path in root.iterdir() if path.is_file()}
    for extra in ({'project_name': 'other'}, {'project_name': None}, {'object_name': 'other'},
                  {'project_name': 'revenue', 'object_name': 'ignored-old-alias'}):
        with pytest.raises(ValueError, match='project cannot be changed|project_name only'):
            history.save_session(messages, 'owner', extra_meta=extra)
        assert {path.name: path.read_bytes() for path in root.iterdir() if path.is_file()} == before
    history.save_session([], 'unbound')
    with pytest.raises(ValueError, match='project cannot be changed'):
        history.save_session([], 'unbound', extra_meta={'project_name': 'revenue'})
    assert history.load_session('unbound')['project_name'] is None


def test_unbound_session_state_and_artifacts_use_global_sessions_dir(tmp_path):
    from data_agent import config
    from data_agent.config import AgentConfig
    from data_agent.session.history import load_session, save_session

    old_cfg = config._config
    config._config = AgentConfig(WORKSPACE_DIR=tmp_path / "workspace", SESSIONS_DIR=tmp_path / "sessions")
    loop=AgentLoop(client=object(),auxiliary_llm_client=_NativeProductModel('',None,None,{},[],authorization_permissions=('record_data_requirement',)),session_id='unbound_session',project_name=None)
    ctx=loop.context
    try:
        sid = save_session([{"role": "user", "content": "hello"}], "unbound_session")
        loaded = load_session(sid)
        loop.messages=loaded['messages'];loop._last_jsonl_idx=len(loop.messages)
        assert loaded["project_name"] is None
        assert "object_name" not in loaded

        with use_agent_context(ctx):
            requirement = {
                "goal": "understand available data",
                "must_have_data": ["dataset schema"],
                "recommended_data": ["business definitions"],
                "optional_data": ["benchmarks"],
                "missing_limitations": ["cannot make strong conclusions without real metrics"],
                "minimum_viable_analysis": "profile the loaded datasets",
            }
            native_operation_request(loop,'仅保存本会话的数据需求草案，不创建通用任务、不读取数据：'+json.dumps(requirement),['record_data_requirement'])
            result=json.loads(native_method_call(loop,'record_data_requirement',json.dumps(requirement)))

        assert result["saved"].startswith("sessions/unbound_session/analysis_flow/")
        assert (tmp_path / "sessions" / "unbound_session" / "analysis_flow").is_dir()
        assert not (tmp_path / "workspace" / "sessions" / "unbound_session").exists()
    finally:
        config._config = old_cfg


def test_new_session_project_selection_keeps_owner_and_session_rules(tmp_path,monkeypatch):
    from data_agent import config
    from data_agent.config import AgentConfig
    from data_agent.project_manager import get_project_manager
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from data_agent.session.history import load_session,session_knowledge_dir
    import pytest
    cfg=AgentConfig(WORKSPACE_DIR=tmp_path/'workspace',SESSIONS_DIR=tmp_path/'sessions')
    monkeypatch.setattr(config,'_config',cfg)
    spaces=get_project_manager();spaces.create('analysis_project');spaces.create('other_project')
    manager=AgentManager(client_factory=lambda **kw:object(),auxiliary_client_factory=lambda:object())
    loop=manager.get_or_create(project_name='analysis_project')
    sid=loop.session_id;local=session_knowledge_dir(sid)/'project_rules.md';local.write_text('session only rule',encoding='utf-8')
    assert load_session(sid)['project_name']=='analysis_project'
    assert sid in spaces.get('analysis_project')['sessions']
    assert not (cfg.projects_dir/'analysis_project/knowledge/project_rules.md').exists()
    before=(cfg.sessions_resolved/sid/'meta.json').read_bytes()
    with pytest.raises(ValueError,match='cannot be changed'):
        manager.get_or_create(sid,project_name='other_project')
    assert manager.get(sid) is loop and loop.context.project_name=='analysis_project'
    assert (cfg.sessions_resolved/sid/'meta.json').read_bytes()==before
    assert local.read_text(encoding='utf-8')=='session only rule'
    cold=AgentManager(client_factory=lambda **kw:object(),auxiliary_client_factory=lambda:object()).get_or_create(sid)
    assert cold is not loop and cold.context.project_name=='analysis_project'
    app=create_app();app.config['agent_manager']=manager
    with app.test_client() as http:
        refused=http.post('/api/chat',json={'session_id':sid,'project_name':'other_project','message':'do not move'})
        assert refused.status_code==422 and refused.get_json()['code']=='session_project'
        assert {p['name'] for p in http.get('/api/projects').get_json()}=={'analysis_project','other_project'}
    assert (cfg.sessions_resolved/sid/'meta.json').read_bytes()==before
    assert not spaces.get('other_project')['sessions']


def test_system_prompt_does_not_load_project_knowledge(tmp_path, monkeypatch):
    import data_agent.agent.loop as loop_module
    from data_agent import config
    from data_agent.config import AgentConfig

    old_cfg = config._config
    config._config = AgentConfig(WORKSPACE_DIR=tmp_path / "workspace", SESSIONS_DIR=tmp_path / "sessions")

    calls = []

    class FakeRules:
        def prompt_snapshot(self, session_id=None):
            object_name = None
            calls.append(("rules", object_name, session_id))
            return {"prompt": "session-only rules"}

    monkeypatch.setattr('data_agent.knowledge.rules.get_project_rules',lambda:FakeRules())

    try:
        agent = loop_module.AgentLoop(client=object(), session_id="s1", project_name="project_a")
        from tests.support.publication_runtime import prepare_original_request
        with use_agent_context(agent.context):
            root = prepare_original_request(agent, 'hello')
            assert root['original_text'] == 'hello'
            assert 'session-only rules' in agent._build_system_prompt()
    finally:
        config._config = old_cfg

    assert calls == [("rules", None, "s1")]
    assert all(object_name is None for _, object_name, _ in calls)
    assert all(session_id == "s1" for _, _, session_id in calls)


def test_registry_exposes_tool_capability_metadata():
    from data_agent.tools import analysis_flow as _analysis_flow
    from data_agent.tools.registry import registry

    spec_cap = registry.capability_for("record_analysis_spec")
    assert spec_cap["capability_id"] == "artifact.analysis_spec"

    python_cap = registry.capability_for("run_python")
    assert python_cap["category"] == "fallback"

    funnel_tools = registry.tools_for_capability("analysis.funnel")
    assert "funnel_analysis" in funnel_tools or registry.capability_for("funnel_analysis")["capability_id"] == "analysis.funnel"


def test_analysis_state_records_requirement_and_spec(tmp_path):
    from data_agent import config
    from data_agent.config import AgentConfig

    old_cfg = config._config
    config._config = AgentConfig(PROJECT_DIR=tmp_path / "project", SESSIONS_DIR=tmp_path / "sessions")
    loop=AgentLoop(client=object(),auxiliary_llm_client=_NativeProductModel('',None,None,{},[],authorization_permissions=('record_data_requirement', 'record_analysis_spec')),session_id='analysis_state_test',project_name='savings_card')
    ctx=loop.context
    try:
        with use_agent_context(ctx):
            requirement = {
                "goal": "evaluate savings card operations",
                "must_have_data": ["card_users", "orders", "costs"],
                "recommended_data": ["channel", "city"],
                "optional_data": ["survey"],
                "missing_limitations": ["without a comparable control group, causal claims are limited"],
                "minimum_viable_analysis": "compare before and after purchase",
            }
            native_operation_request(loop,'保存原省钱卡数据需求及评估方案，保前后30天、原方法与局限性，仅作为研究材料，不执行计算或创建任务。',['record_data_requirement','record_analysis_spec'])
            requirement_result=json.loads(native_method_call(loop,'record_data_requirement',json.dumps(requirement)))
            assert requirement_result["type"] == "data_requirement"
            assert requirement_result["requirement_id"]

            spec = {
                "goal": "evaluate savings card operations",
                "question_type": "evaluation",
                "metrics": ["revenue", "retention"],
                "dimensions": ["channel"],
                "time_scope": "30 days before and after purchase",
                "required_data": ["orders"],
                "method_plan": [
                    {
                        "step": "check data quality",
                        "node_type": "data_check",
                        "required_capability": "data.profile",
                        "expected_output": "profile summary",
                        "evidence_requirements": ["missingness"],
                    },
                    {
                        "step": "compare revenue before and after purchase",
                        "node_type": "analysis",
                        "required_capability": "analysis.period_compare",
                        "expected_output": "period comparison",
                        "confirmation_policy": {"requires_confirmation": False},
                    },
                ],
                "limitations": ["non-randomized data"],
            }
            spec_result=json.loads(native_method_call(loop,'record_analysis_spec',json.dumps(spec)))
            assert spec_result["type"] == "analysis_spec"
            assert spec_result["analysis_spec_id"]
            assert 'workflow' not in spec_result
        state = load_analysis_state("analysis_state_test", "savings_card")
        assert len(state.data_requirements) == 1
        assert state.analysis_spec is not None
        assert state.stage == "plan"
    finally:
        config._config = old_cfg
