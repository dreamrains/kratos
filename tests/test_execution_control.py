from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
import json as _component_json
from tests.support.component_drafts import component_draft
from data_agent.agent.publication import runtime as _publication_owner
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_agent.agent.analysis_state import AnalysisSessionState
from data_agent.agent.context import AgentContext, use_agent_context
from data_agent.agent.execution_control import (
    BudgetExceeded,
    ToolExecutionBudget,
    TurnExecutionState,
)

from data_agent.llm.client import Response, ToolCall
from data_agent.agent.loop import AgentLoop
from data_agent.session.workspace import Workspace


@pytest.fixture(autouse=True)
def isolated_execution_control_storage(tmp_path,monkeypatch):
    from data_agent.config import get_config
    cfg=get_config()
    monkeypatch.setattr(cfg,"sessions_dir",tmp_path/"sessions")
    monkeypatch.setattr(cfg,"workspace_dir",tmp_path/"workspace")
def _produce_current_execution_metadata(context, state, dataset, metric):
    """Exercise loop integration with the actual producer and current owned data."""
    import pandas as pd
    from data_agent.tools.data_io import _record_trust_workflow
    context.analysis_state = state
    context.workspace.add(dataset, pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=14), metric: list(range(1, 15)),
    }))
    state.set_active_dataset(dataset)
    state.active_scope["active_mode"] = "data_loaded"
    with use_agent_context(context):
        _record_trust_workflow(session_id=state.session_id, state=state, dataset=dataset,
            df=context.workspace.get(dataset), applied=[], needs_confirm=[], quality={},
            interpretation_data={"columns_classified":{"time_columns":["date"], "key_metrics":[metric]}},
            detail_path="")


def _loaded_context() -> str:
    return "- main: 20 rows x 4 cols, columns: date, revenue, cost, user_id"


def test_budget_soft_and_hard_thresholds():
    state = TurnExecutionState(ToolExecutionBudget(profile="interactive", max_tool_calls=6, max_fallback_calls=2))

    state.record_tool_call("list_data", {})
    state.record_tool_call("describe_dataset", {})
    # run_python retains both physical tool and Python budgets
    state.record_tool_call("run_python", {})
    # An annotation remains meta; it cannot grant proof or clear a result duty
    state.record_tool_call("record_evidence_record", {})
    state.record_tool_success()

    assert state.tool_calls == 3  # list_data + describe_dataset + run_python
    assert not hasattr(state,"pending_fallback_resolution")

    state.record_tool_call("create_chart", {})
    state.record_tool_call("preview_data", {})
    # tool_calls = 5, ceil(6*0.75) = 5 → should_converge
    assert state.should_converge is True
    assert state.should_restrict_exploration is False

    state.record_tool_call("analyze_time_series", {})
    assert state.should_restrict_exploration is True  # 6 >= ceil(6*0.85) = 6

    try:
        state.ensure_can_call("list_data", {})
    except BudgetExceeded as exc:
        assert "tool call budget" in str(exc).lower()
    else:
        raise AssertionError("expected hard budget to stop further tool calls")


def test_python_success_adds_no_resolution_duty_or_tool_specific_permission():
    state=TurnExecutionState(ToolExecutionBudget(profile='analysis',max_tool_calls=10))
    state.record_tool_call('run_python',{'code':'explore'});state.record_tool_success()
    assert not hasattr(state,'pending_fallback_resolution') and state.fallback_calls==1
    for tool,args in [('synthesize_time_series',{'datasets':'a,b','save_as':'combined'}),
            ('compare_periods',{'name':'combined'}),('transform_data',{'name':'combined','operation':'group_aggregate'}),
            ('preview_data',{'name':'unrelated'})]:
        state.ensure_can_call(tool,args);state.record_tool_call(tool,args);state.record_tool_success()
    state.record_tool_call('record_evidence_record',{});state.record_tool_success()
    assert state.tool_calls==5 and state.fallback_calls==1


def test_chart_calls_are_not_limited_by_chart_count():
    state = TurnExecutionState(ToolExecutionBudget(profile="analysis", max_tool_calls=20, max_fallback_calls=2))

    for idx in range(8):
        args = {"chart_type": "bar", "data": "pay", "x_col": "month", "y_col": f"metric_{idx}"}
        state.ensure_can_call("create_chart", args)
        state.record_tool_call("create_chart", args)
        state.record_tool_success()

    assert state.chart_calls == 8
    assert state.should_restrict_exploration is False


def test_duplicate_chart_call_is_treated_as_low_value_exploration():
    state = TurnExecutionState(ToolExecutionBudget(profile="analysis", max_tool_calls=20))
    args = {"chart_type": "bar", "data": "pay", "x_col": "month", "y_col": "revenue"}

    state.ensure_can_call("create_chart", args)
    state.record_tool_call("create_chart", args)
    state.record_tool_success()

    try:
        state.ensure_can_call("create_chart", args)
    except BudgetExceeded as exc:
        assert "duplicate" in str(exc).lower() or "low-value" in str(exc).lower()
    else:
        raise AssertionError("expected duplicate chart to be blocked")


def test_original_preview_duplicate_guard_keeps_first_physical_budget_and_receipt():
    from data_agent.agent.execution_control import ToolExecutionBudget, TurnExecutionState, BudgetExceeded
    state = TurnExecutionState(ToolExecutionBudget(profile='analysis'))
    args = {'name': 'orders', 'n': 3}
    budget = state.budget
    state.ensure_can_call('preview_data', args, source_version='original_orders')
    state.record_tool_call('preview_data', args, source_version='original_orders')
    state.record_tool_success()
    before = (state.tool_calls, list(state._call_order), set(state.successful_calls))
    with pytest.raises(BudgetExceeded, match='Low-value duplicate tool call for preview_data') as caught:
        state.ensure_can_call('preview_data', args, source_version='original_orders')
    assert caught.value.code == 'execution_guard' and state.budget is budget
    assert (state.tool_calls, state._call_order, state.successful_calls) == before


def test_transform_duplicate_is_scoped_to_source_version():
    state = TurnExecutionState(ToolExecutionBudget(profile="analysis", max_tool_calls=20))
    args = {"name": "sales", "operation": "group_aggregate", "group_by": ["channel"]}
    state.ensure_can_call("transform_data", args, source_version="dv_v1")
    state.record_tool_call("transform_data", args, source_version="dv_v1")
    state.record_tool_success()
    with pytest.raises(BudgetExceeded, match="duplicate"):
        state.ensure_can_call("transform_data", args, source_version="dv_v1")
    state.ensure_can_call("transform_data", args, source_version="dv_v2")
    state.record_tool_call("transform_data", args, source_version="dv_v2")
    state.record_tool_success()
    assert state.tool_calls == 2
    with pytest.raises(BudgetExceeded, match="duplicate"):
        state.ensure_can_call("transform_data", args, source_version="dv_v2")


def test_elapsed_time_budget_blocks_more_tools():
    state = TurnExecutionState(ToolExecutionBudget(profile="analysis", max_elapsed_seconds=1))
    state.started_at -= 2

    try:
        state.ensure_can_call("list_data", {})
    except BudgetExceeded as exc:
        assert "time budget" in str(exc).lower()
    else:
        raise AssertionError("expected elapsed time budget to block tool calls")


def test_large_tool_output_is_persisted_before_llm_context(tmp_path, monkeypatch):
    from data_agent.agent.compact import persist_large_output
    from data_agent.config import get_config

    monkeypatch.setattr(get_config(), "sessions_dir", tmp_path / "sessions")
    output = persist_large_output("large_output", "tc_big", "x" * 20000)

    assert "<persisted-output>" in output
    assert len(output) < 3000
    # P4/E07: 持久化文件名带内容摘要，同 id 不同内容不得复用旧文件
    stored = list((tmp_path / "sessions" / "large_output" / "tool_outputs").glob("tc_big__*.txt"))
    assert stored
    assert stored[0].read_text(encoding="utf-8") == "x" * 20000


def test_run_python_success_keeps_budget_without_requiring_annotation():
    state=TurnExecutionState(ToolExecutionBudget())
    args={'purpose':'unsupported custom check','code':'1 + 1'}
    state.ensure_can_call('run_python',args);state.record_tool_call('run_python',args);state.record_tool_success()
    state.ensure_can_call('preview_data',{'name':'main'})
    state.ensure_can_call('record_evidence_record',{'record_json':'{}'})
    assert state.tool_calls==state.fallback_calls==1 and not hasattr(state,'pending_fallback_resolution')


def test_repeated_tool_error_is_blocked_after_two_failures():
    state = TurnExecutionState(ToolExecutionBudget())
    args = {"name": "main", "target_col": "missing"}

    state.record_tool_error("forecast", args, '{"error":"column missing"}')
    state.record_tool_error("forecast", args, '{"error":"column missing"}')

    try:
        state.ensure_can_call("forecast", args)
    except BudgetExceeded as exc:
        assert "repeated tool error" in str(exc).lower()
    else:
        raise AssertionError("expected repeated forecast error to be blocked")


class _OfflineNullClient:
    def chat(self, messages, tools=None, system=None):
        return Response(text="")


class _OneToolClient:
    def __init__(self,tool_name,args):
        from tests.support.publication_runtime import _NativeProductModel
        self.native=_NativeProductModel('',None,tool_name,args,[],expected_result_available=False, authorization_permissions='all')
    def chat(self,messages,tools=None,system=None):
        return self.native.chat(messages,tools=tools,system=system or '')


from tests.test_trusted_publication_semantics import engine


class _EvidenceThenFinalClient:
    def __init__(self, *, bad_proposal=True):
        self.bad_proposal=bad_proposal
        self.sent_bad=False
        from tests.support.publication_runtime import _NativeProductModel
        evidence={'claim':'retention follows a power-law decay curve','dataset':'main',
            'method':'log-linear retention formula fit','tool_calls':['run_python'],
            'result_summary':'R(t)=0.1917*t^(-0.7335) describes the observed retention curve.',
            'limitations':['aggregate retention data only'],'confidence':'high'}
        self.system_prompts=[]
        self.native=_NativeProductModel('',None,'record_evidence_record',{'record_json':json.dumps(evidence)},[],
            preparatory_calls=[('run_python',{'inputs':[],'outputs':[{'key':'constant','kind':'measurement'}],
                'code':"result={'constant':1+1}",'purpose':'compute constant'})],
            expected_result_available=False,expected_root_kind='result', authorization_permissions='all')
    def chat_once(self,messages,tools=None,system=None,response_format=None,**kwargs):
        return self.chat(messages,tools=tools,system=system)
    def chat(self,messages,tools=None,system=None):
        self.system_prompts.append(system or '')
        if self.bad_proposal and '</accepted_answer_contract>\n' in (system or '') and not self.sent_bad:
            self.sent_bad=True
            return Response(tool_calls=[ToolCall('original_unbound_annotation','record_evidence_record',self.native.args)])
        return self.native.chat(messages,tools=tools,system=system or '')


def test_legacy_route_proposals_do_not_create_implicit_question_sync(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine;state=loop.context.analysis_state
    state.route_proposals=[{'id':'old_route','label':'Revenue trend','direction':'trend'}]
    model=_NativeProductModel('',None,None,None,[],expected_result_available=False,expected_root_kind='result',terminal_content=[{'purpose':'limitation','text':'尚未执行当前数据分析，没有已核统计结果，不能给出分析结论。'}], authorization_permissions='all')
    loop.client=loop.auxiliary_llm_client=model
    declare_review_original(loop,original='please analyze this dataset')
    result=loop.run_turn_structured('please analyze this dataset')
    assert not isinstance(result,SuspendedForConfirmation),result
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert answer['requirement_outcomes'][0]['status']!='answered' and not answer['source_snapshot']['claims']
    assert not state.pending_confirmations and not state.tool_receipts and len(model.audit_requests)==1
    assert state.route_proposals==[{'id':'old_route','label':'Revenue trend','direction':'trend'}]


def _request_window_question(loop):
    from tests.support.publication_runtime import _NativeProductModel

    question = '本次比较用哪个观察窗口？'
    arguments = {
        'question': question,
        'options': [{'label':'最近一周', 'value':'week'}, {'label':'最近一个月', 'value':'month'}],
        'confirmation_type':'time_window',
        'blocking_reason':'比较结果和有效分母随用户选择的窗口改变。',
    }
    author = _NativeProductModel('', None, None, None, [], [('ask_user_question', arguments)],
                                 authorization_permissions=('ask_user_question',))
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop,original='先确认我想比较最近一周还是最近一个月，再说明这两个窗口的口径。')
    result = loop.run_turn_structured('先确认我想比较最近一周还是最近一个月，再说明这两个窗口的口径。')
    return question, result


def test_registered_business_question_uses_durable_confirmation_runtime(engine):
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.agent.confirmation.models import SuspendedForConfirmation

    loop, cfg = engine
    question, result = _request_window_question(loop)
    assert isinstance(result, SuspendedForConfirmation)
    assert result.question == question and result.confirmation_id == result.suspension_id
    assert result.version >= 2
    assert (cfg.sessions_resolved / loop.session_id / "confirmations" / "events.jsonl").exists()
    assert list(cfg.sessions_resolved.glob("suspension_*.json")) == []
    record = confirmation_runtime.confirmation_service(loop).get(loop.session_id, result.confirmation_id)
    assert record.status == ConfirmationStatus.SUSPENDED and record.source == "ask_user_question"


def test_structured_loop_relationship_diagnostic_does_not_suspend(monkeypatch):



    from tests.support.publication_runtime import _NativeProductModel
    class FinalClient(_NativeProductModel):
        def __init__(self):
            super().__init__('',None,None,None,[],expected_result_available=False,expected_root_kind='result', authorization_permissions='all')

    ctx = AgentContext(session_id="auto_file_relationship_gate", workspace=Workspace())
    state = AnalysisSessionState(session_id="auto_file_relationship_gate", data_state="data_loaded")
    state.active_scope["active_dataset"] = "orders"
    state.active_scope["active_mode"] = "data_loaded"
    state.file_relationships = [{
        "relationship_id": "rel_orders_history",
        "file_ids": ["file_old", "file_new"],
        "status": "possibly_linked",
        "requires_confirmation": True,
        "confirmation_type": "file_relationship_confirmation",
    }]
    ctx.analysis_state = state
    loop = AgentLoop(client=FinalClient(), session_id="auto_file_relationship_gate")
    loop.context = ctx

    with use_agent_context(ctx):
        declare_review_original(loop,original="analyze revenue trend")
        result = loop.run_turn_structured("analyze revenue trend")

    from data_agent.agent.loop import FinalResponse

    assert isinstance(result, FinalResponse)
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]!="answered" and "analysis continued" not in result.content
    assert state.accepted_answers
    assert state.pending_confirmations == []


def test_ordinary_topic_does_not_duplicate_existing_legacy_suspension(engine):
    from copy import deepcopy
    from tests.test_n2_consultation_review_boundary import FixedAuthor, turn

    loop, _ = engine
    state = loop.context.analysis_state
    state.pending_confirmations = [
        {"id":"existing_confirmation", "status":"pending", "suspension_id":"susp_existing",
         "question":"Already suspended?", "options":[{"label":"Yes","value":"yes"}],
         "state_updates":json.dumps({"stage":"scope"})},
        {"id":"second_confirmation", "status":"pending", "suspension_id":"susp_second",
         "question":"Also suspended?", "options":[{"label":"Yes","value":"yes"}],
         "state_updates":json.dumps({"stage":"plan"})},
    ]
    before = deepcopy(state.pending_confirmations)
    body, events = turn(loop, '换个话题，什么是方差？', FixedAuthor('方差衡量数据围绕均值的离散程度。'), True)
    assert body and not any(e['type'] == 'suspended' for e in events)
    assert state.pending_confirmations == before
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records


def test_current_business_question_does_not_promote_other_pending_record(engine):
    from copy import deepcopy
    from data_agent.agent.confirmation.models import SuspendedForConfirmation

    loop, _ = engine
    state = loop.context.analysis_state
    state.pending_confirmations = [
        {"id":"old_confirmation", "status":"pending", "suspension_id":"susp_old",
         "question":"Old question?", "options":[{"label":"Old","value":"old"}],
         "state_updates":json.dumps({"stage":"scope"})},
        {"id":"new_confirmation", "status":"pending",
         "question":"Unbound question?", "options":[{"label":"New","value":"new"}],
         "state_updates":json.dumps({"stage":"plan"})},
    ]
    before = deepcopy(state.pending_confirmations)
    question, result = _request_window_question(loop)
    assert isinstance(result, SuspendedForConfirmation) and result.question == question
    assert result.confirmation_id == result.suspension_id
    assert state.pending_confirmations == before
    records = confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records
    assert set(records) == {result.confirmation_id}


def test_ordinary_topic_does_not_promote_unregistered_preexisting_confirmation(engine):
    from copy import deepcopy
    from tests.test_n2_consultation_review_boundary import FixedAuthor, turn

    loop, _ = engine
    state = loop.context.analysis_state
    state.pending_confirmations = [{
        "id":"preexisting_confirmation", "status":"pending", "question":"Resume this question?",
        "options":[{"label":"Resume","value":"resume"}], "state_updates":json.dumps({"stage":"plan"}),
    }]
    before = deepcopy(state.pending_confirmations)
    reply, events = turn(loop, '另一个问题：中位数怎么理解？',
                         FixedAuthor('中位数是把观测值排序后位于中间的数。'), True)
    assert reply and not any(e['type'] == 'suspended' for e in events)
    assert state.pending_confirmations == before
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records


def test_legacy_route_proposals_do_not_create_implicit_question_stream(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine;state=loop.context.analysis_state
    state.route_proposals=[{'id':'old_route','label':'Revenue trend','direction':'trend'}]
    model=_NativeProductModel('',None,None,None,[],expected_result_available=False,expected_root_kind='result',terminal_content=[{'purpose':'limitation','text':'尚未执行当前数据分析，没有已核统计结果，不能给出分析结论。'}], authorization_permissions='all')
    loop.client=loop.auxiliary_llm_client=model
    declare_review_original(loop,original='please analyze this dataset')
    result=list(loop.stream_turn('please analyze this dataset'))
    assert not [e for e in result if e['type'] in {'suspended','error'}],result
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert answer['requirement_outcomes'][0]['status']!='answered' and not answer['source_snapshot']['claims']
    assert not state.pending_confirmations and not state.tool_receipts and len(model.audit_requests)==1
    assert state.route_proposals==[{'id':'old_route','label':'Revenue trend','direction':'trend'}]


def test_incomplete_hypothesis_audit_fails_once_in_sync_loop(engine,monkeypatch):
    from tests.test_trusted_publication_runtime import AppClient
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine
    content="检验 H1 并显示当前状态"
    from tests.support.publication_runtime import _NativeProductModel
    loop.client=loop.auxiliary_llm_client=_NativeProductModel('',None,None,None,[],expected_result_available=False,expected_root_kind='result',terminal_content=[{'purpose':'limitation','text':'H1没有已登记的完整命题和可核证据，未完成检验，不给支持或反驳结论。'}], authorization_permissions='all')
    if False:
        declare_review_original(loop,original=content)
        events=list(loop.stream_turn(content))
        assert not [e for e in events if e["type"]=="error"]
        body="".join(e["text"] for e in events if e["type"]=="text_delta")
    else:
        declare_review_original(loop,original=content)
        body=loop.run_turn_structured(content).content
    saved=load_session(loop.session_id)
    answer=read_answer(loop.session_id,saved["messages"][-1]["answer_ref"])
    assert body==answer["body"] and not answer["source_snapshot"]["claims"]
    assert answer["requirement_outcomes"][0]["status"]!="answered"
    assert not loop.context.analysis_state.hypothesis_sets and len(loop.client.audit_requests)==1
    assert not [t for t in answer["render_trace"] if t["kind"]=="claim"]
    assert len(loop.context.analysis_state.accepted_answers)==1


def test_incomplete_hypothesis_audit_fails_once_in_stream_loop(engine,monkeypatch):
    from tests.test_trusted_publication_runtime import AppClient
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine
    content="检验 H1 并显示当前状态"
    from tests.support.publication_runtime import _NativeProductModel
    loop.client=loop.auxiliary_llm_client=_NativeProductModel('',None,None,None,[],expected_result_available=False,expected_root_kind='result',terminal_content=[{'purpose':'limitation','text':'H1没有已登记的完整命题和可核证据，未完成检验，不给支持或反驳结论。'}], authorization_permissions='all')
    if True:
        declare_review_original(loop,original=content)
        events=list(loop.stream_turn(content))
        assert not [e for e in events if e["type"]=="error"]
        body="".join(e["text"] for e in events if e["type"]=="text_delta")
    else:
        declare_review_original(loop,original=content)
        body=loop.run_turn_structured(content).content
    saved=load_session(loop.session_id)
    answer=read_answer(loop.session_id,saved["messages"][-1]["answer_ref"])
    assert body==answer["body"] and not answer["source_snapshot"]["claims"]
    assert answer["requirement_outcomes"][0]["status"]!="answered"
    assert not loop.context.analysis_state.hypothesis_sets and len(loop.client.audit_requests)==1
    assert not [t for t in answer["render_trace"] if t["kind"]=="claim"]
    assert len(loop.context.analysis_state.accepted_answers)==1


@pytest.mark.parametrize('bad_proposal',[True,False])
def test_annotation_never_supplies_formula_or_hidden_verification_in_normal_loop(monkeypatch,bad_proposal):



    workspace_obj = Workspace()
    ctx = AgentContext(session_id="loop_synthesis_policy", workspace=workspace_obj)
    state = AnalysisSessionState(session_id="loop_synthesis_policy")
    state.analysis_spec = {
        "playbook_id": "retention_lifecycle",
        "question_type": "diagnostic",
        "confirmation_policy": {"requires_confirmation": False},
        "limitations": ["aggregate retention data"],
    }
    ctx.analysis_state = state
    client = _EvidenceThenFinalClient(bad_proposal=bad_proposal)
    client.native.actions=[]
    client.native.terminal_content=[{'purpose':'limitation','text':'未计算留存公式；没有可核结果，无法验证函数关系。'}]
    loop = AgentLoop(client=client, auxiliary_llm_client=client, session_id="loop_synthesis_policy")
    loop.context = ctx
    client.loop=loop
    declare_review_original(client.native,original='analyze retention formula')
    if not bad_proposal:client.native.review_texts.add(client.native.content)

    with use_agent_context(ctx):
        result = loop.run_turn("analyze retention formula")

    answer=loop._accepted_answer
    assert answer is not None, loop.messages
    if bad_proposal:
        # An unbound annotation cannot create the business it tries to prove.
        assert answer['body']==result and answer['requirement_outcomes'][0]['status']!='answered'
        assert not answer['source_snapshot']['claims'] and len(state.accepted_answers)==1
        assert len(client.native.audit_requests)==1 and '0.1917' not in result
        refused=[m for m in loop.messages if m.get('tool_call_id')=='original_unbound_annotation']
        assert len(refused)==1,refused
        assert refused[0]['tool_issue']['code']=='missing_tool_receipt'
        assert (refused[0]['tool_issue']['phase'],refused[0]['tool_issue']['fault_scope'],
                refused[0]['tool_issue']['recoverability'])==('admission','call','correct_proposal')
    else:
        assert answer['body']==result and answer['requirement_outcomes'][0]['status']!='answered'
        assert not answer['source_snapshot']['claims'] and '0.1917' not in result and 'final answer' not in result
        assert state.accepted_answers and len(client.native.audit_requests)==1
    main=[prompt for prompt in client.system_prompts if 'accepted_answer_contract' in prompt]
    assert main and not any('<synthesis_policy' in prompt for prompt in main)
    assert not state.evidence_records and not state.verification_reports


def test_prepare_turn_keeps_route_proposals_as_context_without_classifying(engine, monkeypatch):
    from data_agent.agent.request_context import current_request_root



    loop, _ = engine
    state = loop.context.analysis_state
    proposals = [{"id":"route_trend","label":"Revenue trend","direction":"trend"}]
    state.route_proposals = proposals
    content = "help me explore this dataset"
    loop._begin_turn_input(content)
    loop._prepare_analysis_turn(content)
    root = current_request_root(state, loop.messages)
    assert root['original_text'] == content
    assert state.route_proposals == proposals
    assert loop.context.turn_state._budget_policy_origin == (loop.session_id, root['source_message_ref'])


@pytest.mark.parametrize("historical_report", [False, True])
def test_unverified_historical_evidence_and_report_never_become_current_facts(engine,historical_report):
    from tests.test_trusted_publication_runtime import request,draft
    loop,_=engine
    state=loop.context.analysis_state
    state.evidence_records=[{"id":"ev_old","claim":"Retention rose 500%","result_summary":"Retention fell from 30% to 20%","confidence":"high"}]
    request(loop,"计算当前留存",{'kind': 'series', 'scope': {'datasets': ['orders']}})
    if historical_report: state.verification_reports=[{"id":"old_failure","overall_status":"fail"}]
    from tests.support.publication_runtime import kernel_request_frame
    kernel_request_frame(loop,[],"计算当前留存")
    snapshot=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
    assert snapshot.as_dict()["claims"]==[]
    assert "<accepted_answer_contract>" in _publication_owner.publication_prompt(loop)
    body,error=_publication_owner.publish(loop,component_draft(snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', [])))
    assert error is None and "未完成" in body and "500%" not in body
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]!="answered"






# ── P7-L3/B06: the turn budget must stay armed through real loop paths ──


def test_prepare_analysis_turn_keeps_execution_budget_armed(tmp_path, monkeypatch):
    """registry.reset_groups 不得清掉 turn_state（B06 根因回归）。"""
    from data_agent.agent.loop import AgentLoop

    loop = AgentLoop(client=None, session_id="budget_armed")
    loop._reset_turn_tracking()
    loop.auxiliary_llm_client = None

    from tests.support.publication_runtime import kernel_request_frame
    kernel_request_frame(loop,[],"分析销售趋势")
    loop._prepare_analysis_turn("分析销售趋势")

    turn_state = loop.context.turn_state
    assert turn_state is not None, "activate_tool_groups 不得把刚装配的预算状态清成 None"
    assert turn_state.budget.max_tool_calls and turn_state.budget.max_tool_calls > 0
    # 分组激活本身不受影响
    assert loop.context.active_tool_groups


def test_streaming_loop_enforces_tool_budget_and_stops_execution(tmp_path, monkeypatch):
    """超过预算的真实工具调用必须被阻止：budget_exceeded 消息＋有限收据＋错误事件。"""
    import csv
    import os

    inbox = tmp_path / "ws" / "inbox"
    inbox.mkdir(parents=True)
    fixture = inbox / "F-SALES.csv"
    with fixture.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "channel", "amount", "order_id"])
        for index in range(12):
            writer.writerow([f"2026-09-{index + 1:02d}", "A", 10, index + 1])

    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path / "ws"))
    monkeypatch.setenv("SESSIONS_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("API_BASE", "http://127.0.0.1:9")

    from data_agent import config as config_module
    from data_agent.config import AgentConfig

    monkeypatch.setattr(config_module, "_config", AgentConfig(
        WORKSPACE_DIR=tmp_path / "ws",
        SESSIONS_DIR=tmp_path / "sessions",
    ))

    from data_agent.agent.loop import AgentLoop
    from data_agent.llm.client import Response, ToolCall, StreamComplete

    from tests.support.publication_runtime import _NativeProductModel
    class BurstModel(_NativeProductModel):
        sent=False
        def chat(self,messages,system='',tools=None,**kwargs):
            from tests.support.execution_authorization import is_authorization_request
            from tests.support.publication_runtime import is_publication_review
            if is_authorization_request(tools) or is_publication_review(system):
                return super().chat(messages,system=system,tools=tools,**kwargs)
            offered={(t.get('function') or t)['name'] for t in tools or []}
            if 'accepted_answer_contract' in system and not self.sent:
                missing=next((name for name in ('load_data','start_analysis','transform_data') if name not in offered),None)
                if missing:return Response(tool_calls=[ToolCall('discover_'+missing,'tool_search',{'keyword':missing})])
                self.sent=True;self.actions=[]
                return Response(tool_calls=[
                    ToolCall('original_load','load_data',{'source':'F-SALES.csv','name':'budget_sales'}),
                    ToolCall('original_start','start_analysis',{'datasets':['budget_sales']}),
                    *[ToolCall(f'r2-{number}','transform_data',{
                    'name':'budget_sales','operation':'group_aggregate','group_by':['channel'],
                    'aggregations':[{'column':'amount','functions':['sum']}],'save_as':f'budget_{number}'})
                    for number in range(1,206)]])
            return super().chat(messages,system=system,tools=tools,**kwargs)
    model=BurstModel('', 'budget_sales','transform_data',{'name':'budget_sales','operation':'group_aggregate',
        'group_by':['channel'],'aggregations':[{'column':'amount','functions':['sum']}],'save_as':'budget_1'},[],
        preparatory_calls=[('load_data',{'source':'F-SALES.csv','name':'budget_sales'})],expected_result_available=False, authorization_permissions='all')
    import hashlib
    model.authorization_files=[{'path':str(fixture.resolve()),'sha256':'sha256:'+hashlib.sha256(fixture.read_bytes()).hexdigest()}]
    loop=AgentLoop(client=model,session_id='budget_stream')
    from data_agent.agent import loop as loop_module
    from data_agent.agent.execution_control import ToolExecutionBudget
    def budget(**kwargs):
        return ToolExecutionBudget(**dict(kwargs,max_tool_calls=6))
    monkeypatch.setattr(loop_module,'ToolExecutionBudget',budget)
    declare_review_original(loop,original='【B06-BUDGET】请执行大量分析以触发预算边界')
    events=list(loop.stream_turn('【B06-BUDGET】请执行大量分析以触发预算边界'))
    (tmp_path/'budget-events.json').write_text(json.dumps({'events':events,'messages':loop.messages,
        'budget':vars(loop.context.turn_state.budget),'calls':loop.context.turn_state.tool_calls},
        ensure_ascii=False,indent=2,default=str),'utf-8')

    error_events = [event for event in events if event.get("type") == "error"]
    assert not any("budget" in str(event.get("message", "")).lower() for event in error_events)
    budget_issue=next(event for event in events if event.get('type')=='tool_issue' and event['issue']['code']=='tool_calls')
    paired=next(event for event in events if event.get('type')=='tool_result' and event['tool_call_id']==budget_issue['tool_call_id'])
    assert paired['web']['status']=='failed' and budget_issue['issue']['recoverability']=='finalize'
    assert not any(event.get('code')=='tool_contract_changed' for event in events)
    proposed={f'r2-{n}' for n in range(1,206)}
    returned=[m['tool_call_id'] for m in loop.messages if m.get('role')=='tool' and m.get('tool_call_id') in proposed]
    assert len(returned)==205 and set(returned)==proposed
    assert loop._turn_budget_exhaustion["code"] == "tool_calls"
    assert {t['name'] for t in loop._tools_for_current_round()}=={'submit_answer'}
    receipts = loop.context.analysis_state.tool_receipts
    budget_messages = [
        message for message in loop.messages
        if message.get("role") == "tool"
        and message.get("tool_call_id")==budget_issue["tool_call_id"]
    ]
    assert budget_messages, "被阻止的调用必须留下 budget_exceeded 工具消息"
    executed = [r for r in receipts if r.get("tool_name") == "transform_data"]
    max_calls = loop.context.turn_state.budget.max_tool_calls
    assert len(executed) <= max_calls, (
        f"实际执行 {len(executed)} 次非元工具调用，超出预算 {max_calls}"
    )


def test_confirmation_checkpoint_preserves_physical_limits_errors_and_duplicates():
    import json
    from data_agent.agent.execution_control import TurnExecutionState,ToolExecutionBudget,BudgetExceeded
    state=TurnExecutionState(ToolExecutionBudget(max_tool_calls=2,max_fallback_calls=1))
    state.record_tool_call('run_python',{'code':'result=1','inputs':[]},source_version='original')
    state.record_tool_success();state.tool_receipt_ids.append('real_original_receipt')
    state.record_tool_error('describe_dataset',{'name':'orders'},{'code':'source_missing'})
    restored=TurnExecutionState.from_checkpoint(json.loads(json.dumps(state.checkpoint())))
    assert restored.tool_calls==1 and restored.fallback_calls==1 and restored.consecutive_errors==1
    assert restored.tool_receipt_ids==['real_original_receipt'] and restored.budget==state.budget
    with pytest.raises(BudgetExceeded):restored.ensure_can_call('run_python',{'code':'result=2','inputs':[]})
    restored.ensure_can_call('describe_dataset',{'name':'different_orders'})
    restored.record_tool_call('describe_dataset',{'name':'different_orders'},source_version='original')
    restored.record_tool_success()
    with pytest.raises(BudgetExceeded) as error:restored.ensure_can_call('list_data',{})
    assert error.value.code=='tool_calls'
    # Duplicate/error history remains independent of the physical limit.
    state.budget.max_tool_calls=20;state.budget.max_fallback_calls=20
    state.record_tool_call('preview_data',{'name':'orders'},source_version='original')
    state.record_tool_success()
    restored=TurnExecutionState.from_checkpoint(state.checkpoint())
    with pytest.raises(BudgetExceeded):restored.ensure_can_call('preview_data',{'name':'orders'},source_version='original')
    restored.record_tool_error('describe_dataset',{'name':'orders'},{'code':'source_missing'})
    with pytest.raises(BudgetExceeded):restored.ensure_can_call('describe_dataset',{'name':'orders'})


def test_confirmation_checkpoint_does_not_reset_elapsed_time_after_restart(monkeypatch):
    import data_agent.agent.execution_control as module
    monkeypatch.setattr(module.time,'monotonic',lambda:100.)
    monkeypatch.setattr(module.time,'time',lambda:200.)
    state=module.TurnExecutionState(module.ToolExecutionBudget(max_elapsed_seconds=20),started_at=85.)
    checkpoint=state.checkpoint()
    monkeypatch.setattr(module.time,'monotonic',lambda:30.)
    monkeypatch.setattr(module.time,'time',lambda:205.)
    restored=module.TurnExecutionState.from_checkpoint(checkpoint)
    with pytest.raises(module.BudgetExceeded) as error:restored.ensure_can_call('describe_dataset',{'name':'orders'})
    assert restored.elapsed_seconds==20 and error.value.code=='elapsed_time'


@pytest.mark.parametrize('streaming',[False,True])
@pytest.mark.parametrize('fault',['invalid_tool_arguments','tool_not_offered'])
def test_early_proposal_failures_consume_original_error_allowance_without_execution(engine,monkeypatch,streaming,fault):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_native_business_contracts import seed
    from data_agent.tools.registry import registry
    loop,_=engine;seed(loop)
    content='仅报告orders的原记录数；不能执行的部分保留准确缺口。'
    final=_NativeProductModel(content,'orders',None,None,[],expected_result_available=False,
        expected_root_kind='result',review_original=content, authorization_permissions='all')
    proposals=[];physical=[]
    class OriginalAuthor:
        def for_purpose(self,**kwargs):return self
        def chat(self,messages,system='',tools=None,**kwargs):
            if '</accepted_answer_contract>\n' in system and len(proposals)<3:
                index=len(proposals);proposals.append(index)
                name='describe_dataset' if fault=='invalid_tool_arguments' else 'not_a_current_tool'
                args={'name':'orders','record_count':'false'} if fault=='invalid_tool_arguments' else {}
                return Response(tool_calls=[ToolCall('original-invalid-'+str(index),name,args)])
            return final.chat(messages,system=system,tools=tools,**kwargs)
        def stream_chat_structured(self,*args,**kwargs):
            from data_agent.llm.client import StreamComplete
            yield StreamComplete(self.chat(*args,**kwargs))
    author=OriginalAuthor();loop.client=loop.auxiliary_llm_client=author
    monkeypatch.setattr(registry,'execute',lambda *args:physical.append(args))
    declare_review_original(loop,original=content)
    if streaming:events=list(loop.stream_turn(content))
    else:loop.run_turn_structured(content);events=[]
    state=loop.context.turn_state
    assert len(proposals)==state.budget.max_repeated_tool_errors+1==3
    issues=[m['tool_issue'] for m in loop.messages if m.get('tool_issue')]
    assert [r['code'] for r in issues[:2]]==[fault,fault]
    assert issues[-1]['code']=='execution_guard' and issues[-1]['recoverability']=='finalize'
    assert loop._turn_budget_exhaustion['code']=='execution_guard'
    assert not physical and state.tool_calls==0 and not loop.context.analysis_state.tool_receipts
    assert len(final.audit_requests)<=1


@pytest.mark.parametrize('fault',['counter','limit','time','unknown'])
def test_confirmation_checkpoint_rejects_corruption_without_new_allowance(fault):
    from data_agent.agent.execution_control import TurnExecutionState
    checkpoint=TurnExecutionState().checkpoint()
    if fault=='counter':checkpoint['state']['tool_calls']=-1
    elif fault=='limit':checkpoint['state']['budget']['max_tool_calls']='130'
    elif fault=='time':checkpoint['elapsed_seconds']=float('nan')
    else:checkpoint['state']['invented']=0
    with pytest.raises(ValueError):TurnExecutionState.from_checkpoint(checkpoint)
