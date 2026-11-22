"""Original diag08 proposal and complete responsibility boundaries, no Provider."""
from copy import deepcopy
import json
from pathlib import Path

import pandas as pd
import pytest
from tests.test_trusted_publication_semantics import engine


@pytest.fixture
def original_request(engine):
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.turns import RequestFrame, bind_turn_owner
    from data_agent.tools.registry import registry
    _, cfg = engine
    # Exact original request/session references in a NEW isolated fixture root;
    # no historical session, data or receipt is modified or trusted as current.
    user = json.loads(Path('tests/fixtures/s5-refactor-diag08/original-request.json').read_text('utf-8'))
    args = json.loads(Path('tests/fixtures/s5-refactor-diag08/original-plan-03.json').read_text('utf-8'))
    loop = AgentLoop(client=object(),session_id='0b92c60fe9c1')
    with use_agent_context(loop.context):
        from data_agent.tools.data_io import _record_trust_workflow
        data = pd.read_csv('tests/fixtures/s5-refactor-diag02/M01-sales.csv')
        loop.context.workspace.add('M01-sales',data)
        _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='M01-sales',
            df=data,applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
        loop._reset_turn_tracking()
        loop.messages.append(deepcopy(user))
        loop._auto_save()
        loop._prepare_analysis_turn(user["content"])
        loop._get_system_prompt()
        frame = RequestFrame.capture(loop,tools=loop._tools_for_current_round())
        loop._active_request_frame = frame
        yield loop,frame,args


def test_diag08_original_accepted_proposal_is_rejected_before_any_state_change(original_request):
    from data_agent.agent.publication.turns import bind_turn_owner
    from data_agent.tools.registry import registry
    loop,frame,args=original_request
    before=deepcopy(loop.context.analysis_state.__dict__)
    with bind_turn_owner(loop,frame):result=registry.execute('record_analysis_plan',args)
    assert result.data and result.data.get('error'), 'Original rows+order_id must not be accepted then fail after computing.'
    assert result.data['code']=='unknown_tool'
    assert 'record_analysis_plan' not in registry.tool_names
    assert loop.context.analysis_state.__dict__==before


def test_host_reminder_is_neither_current_request_nor_compaction_boundary(engine):
    from data_agent.agent.compact import _find_safe_boundary
    loop,_=engine
    messages=[{'role':'user','request_id':'original','content':'分析订单总额'}]
    messages += [{'role':'assistant','content':'progress'} for _ in range(24)]
    messages += [{'role':'user','content':'old host reminder without request_id'}]
    assert loop._build_retrieval_query(messages)=='分析订单总额'
    messages += [{'role':'assistant','content':'progress'} for _ in range(12)]
    assert _find_safe_boundary(messages,10)==0
    loop.messages=messages
    loop.context.user_quality_requirements='解释限制'
    loop.context.turn_state=type('Budget',(),{'should_converge':True})()
    loop._quality_reminder_injected=False
    loop._maybe_inject_quality_reminder()
    assert loop.messages[-1]['role']=='system' and loop._build_retrieval_query(loop.messages)=='分析订单总额'


@pytest.mark.parametrize('fatal',[False,True])
def test_located_tool_issue_keeps_public_results_and_global_fault_still_stops(original_request,monkeypatch,fatal):
    from functools import wraps
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import registry
    from data_agent.session.public_messages import public_messages
    loop,original_frame,_=original_request;tool=registry.get('describe_dataset')
    from data_agent.agent.publication.turns import RequestFrame
    actual=tool.func
    faults=[]
    @wraps(actual)
    def failed(**arguments):
        faults.append(arguments)
        if fatal:raise ContractError('stale_request_source','private changed source')
        raise ContractError('delivery_mismatch','private internal scope',path=['bindings',1],fault_scope='delivery',recoverability='continue')
    monkeypatch.setattr(tool,'func',failed)
    from tests.support.execution_authorization import authorize_existing_request
    permission=authorize_existing_request(loop,permitted=('start_analysis','describe_dataset'),proposed=[
        ToolCall('actual-start','start_analysis',{'datasets':['M01-sales']}),
        ToolCall('actual-describe','describe_dataset',{'name':'M01-sales','record_count':True,'sum_columns':['amount']})])
    assert permission.requests[0]['current_request']['text']==json.loads(Path('tests/fixtures/s5-refactor-diag08/original-request.json').read_text('utf-8'))['content']
    loop._get_system_prompt()
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    assert frame.request_id==original_frame.request_id
    started=loop._invoke_tool(ToolCall('fault-business','start_analysis',{'datasets':['M01-sales']}),0,frame)
    assert not any(e['type']=='error' for e in started),started
    loop._get_system_prompt()
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    events=loop._invoke_tool(ToolCall('single-fault','describe_dataset',{'name':'M01-sales','record_count':True,'sum_columns':['amount']}),1,frame)
    assert len(faults)==1,events
    issues=[e['issue'] for e in events if e['type']=='tool_issue']
    assert len(issues)==1,events
    assert any(e['type']=='error' for e in events)==fatal
    if not fatal:assert issues[0]['path']==['bindings',1]
    private='private changed source' if fatal else 'private internal scope'
    assert private not in json.dumps(public_messages(loop.messages))
    assert private not in json.dumps(next(e['web'] for e in events if e['type']=='tool_result'))
    assert private in loop.messages[-1]['content']


def test_timeout_and_legacy_json_share_one_typed_result_and_do_not_acquire_success():
    import time
    from data_agent.tools.registry import ToolResult,ToolRegistry
    result=ToolResult(summary='{"error":"column text is not a policy"}')
    assert result.is_error and result.data['recoverability']=='stop'
    registry=ToolRegistry();registry.add('slow','closed timeout',lambda:time.sleep(.02))
    registry.set_timeout('slow',.001)
    timeout=registry.execute('slow',{})
    assert timeout.is_error and timeout.data['code']=='tool_timeout' and timeout.data['recoverability']=='stop'
    assert not registry._get_executed_tools()
    registry.add('bad_result','not successful',lambda:ToolResult(summary='{"error":"closed failure"}'))
    seen=[]
    registry.add('dependent','requires actual success',lambda:seen.append(True),requires=['bad_result'])
    assert registry.execute('bad_result',{}).is_error
    assert registry.execute('dependent',{}).data['code']=='tool_prerequisite' and not seen


def test_original_diag08_mixed_discovery_is_not_discarded_with_invalid_registration(original_request):
    from types import SimpleNamespace
    from data_agent.llm.client import ToolCall
    loop,frame,_=original_request
    original_request_id=frame.request_id
    from data_agent.agent.publication.turns import RequestFrame
    # Discovery and a retired unoffered name do not constitute an executable
    # proposal. Neither can consume or manufacture the once C14.
    from data_agent.agent.request_context import current_request_root
    assert not current_request_root(loop.context.analysis_state,loop.messages).get('execution_authorization')
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    assert frame.request_id==original_request_id
    original=json.loads(Path('tests/fixtures/s5-refactor-diag08/original-batch-01.json').read_text('utf-8'))
    calls=[ToolCall(c['id'],c['name'],json.loads(c['arguments']),raw_arguments=c['arguments']) for c in original]
    loop.messages.append({'role':'assistant','content':'','tool_calls':[
        {'id':c['id'],'type':'function','function':{'name':c['name'],'arguments':c['arguments']}} for c in original]})
    events=list(loop._process_tool_calls(SimpleNamespace(tool_calls=calls,request_frame=frame),1))
    assert any(e['type']=='tool_result' and e['name']=='tool_search' for e in events)
    issue=next(e['issue'] for e in events if e['type']=='tool_issue')
    assert issue['code']=='tool_not_offered' and issue['recoverability']=='correct_proposal'
    assert 'analysis_plan' not in loop.context.analysis_state.to_dict()
    assert not current_request_root(loop.context.analysis_state,loop.messages).get('execution_authorization')
