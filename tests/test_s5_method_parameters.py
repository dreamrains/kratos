"""Original diag03 proposal/call and host-owned executable parameters."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from jsonschema import Draft7Validator

from tests.test_trusted_publication_semantics import engine


def _prepare(loop):
    import pandas as pd
    from data_agent.tools.data_io import _record_trust_workflow
    data = pd.read_csv('tests/fixtures/s5-refactor-diag02/M01-sales.csv')
    loop.context.workspace.add('M01-sales', data)
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='M01-sales',
        df=data,applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    loop._reset_turn_tracking()
    original=json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))['scenario_inputs']['M05']['prompts'][0]
    loop.messages.append({'role':'user','content':original,'request_id':'original_diag03'})
    loop._prepare_analysis_turn(original)
    from data_agent.llm.client import ToolCall
    frame = _actual_frame(loop)
    events = loop._invoke_tool(ToolCall('original-business','start_analysis',{'datasets':['M01-sales']}),0,frame)
    assert not any(e['type']=='error' for e in events), events
    return json.loads(Path('tests/fixtures/s5-refactor-diag03/original-plan-proposals.json').read_text('utf-8'))[3]


def _actual_frame(loop):
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from tests.support.m05_transport import ExplicitAuthorizationTransport
    # Explicit original-input oracles for these method/schema/discovery axes.
    # Pure expression requests used by sibling frame tests grant no tools.
    def permitted(request):
        original=json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))['scenario_inputs']['M05']['prompts'][0]
        current=request['current_request']['text']
        if current==original:
            return ('start_analysis','describe_dataset','tool_search','top_n')
        if current in {'只改变表达。','按原答案给业务负责人改写'}:
            return ()
        raise AssertionError('Method-frame author needs an explicit original-input permission oracle: '+repr(current))
    transport=ExplicitAuthorizationTransport(
        lambda **_: NS(choices=[NS(message=NS(content='',tool_calls=[]),finish_reason='stop')]),
        permitted=permitted)
    loop.client=LLMClient(model_id='private/m05-offline',max_tokens=4096,
        transport=transport,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()
    events=list(loop._model_round(1,streaming=False))
    assert any(e['type']=='_response' for e in events), events
    return next(e['response'].request_frame for e in events if e['type']=='_response')


def test_original_diag03_parameters_are_rejected_atomically_by_the_actual_tool(engine):
    from data_agent.agent.publication.turns import admit_native_call
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.tools.registry import registry
    from data_agent.llm.client import ToolCall
    loop,_=engine;payload=_prepare(loop)
    frame=_actual_frame(loop)
    original=payload['plan_json']['plan']['steps'][0]['method_parameters']
    assert set(original)=={'columns','include_dataset_stats','statistics'}
    before=deepcopy(loop.context.analysis_state.__dict__)
    args=dict(original,name='M01-sales')
    with pytest.raises(ContractError) as error:
        admit_native_call(loop,frame,ToolCall('original-invalid','describe_dataset',args),registry.get('describe_dataset'),args)
    assert error.value.code=='invalid_tool_arguments'
    assert loop.context.analysis_state.__dict__==before
    assert 'record_analysis_plan' not in registry.tool_names


@pytest.mark.parametrize('supplied',[{}, {'name':'M01-sales'}, {'name':'orders'}])
def test_actual_native_parameters_are_not_filled_from_an_old_plan(engine,monkeypatch,supplied):
    from data_agent.tools.registry import registry
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    loop,_=engine;_prepare(loop)
    owner=loop.context.analysis_state.active_business_requirement_id
    before=deepcopy(next(r for r in loop.context.analysis_state.answer_requirements if r['id']==owner))
    actual=[]
    def transport(**kwargs):
        actual.append(deepcopy(kwargs))
        schema=next(t['function']['parameters'] for t in kwargs['tools'] if t['function']['name']=='describe_dataset')
        Draft7Validator.check_schema(schema)
        assert bool(list(Draft7Validator(schema).iter_errors(supplied)))==(not supplied)
        return NS(choices=[NS(message=NS(content='',tool_calls=[NS(id='actual_describe',
            function=NS(name='describe_dataset',arguments=json.dumps(supplied)))]),finish_reason='tool_calls')])
    loop.client=LLMClient(model_id='private/m05-offline',max_tokens=4096,transport=transport,request_policy=ONE_SHOT)
    response=next(e['response'] for e in loop._model_round(1,streaming=False) if e['type']=='_response')
    seen=[];monkeypatch.setattr(registry,'_before_hooks',[lambda name,args:seen.append((name,args))])
    events=loop._invoke_tool(response.tool_calls[0],1,response.request_frame)
    assert response.tool_calls[0].arguments==supplied
    issues=[e for e in events if e['type']=='tool_issue']
    if not supplied:
        assert issues and not seen
        assert not any(r['tool_name']=='describe_dataset' for r in loop.context.analysis_state.tool_receipts)
    else:
        assert not issues,events
        assert seen==[('describe_dataset',supplied)]
        receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset')
        assert receipt['arguments']==supplied
        # Name-only describe is bounded exploration, including another visible
        # source. It cannot alter the original business or gain formal output
        # authority from the preceding registration.
        assert not receipt.get('product_ref') and not receipt.get('required_delivery_ids')
        assert loop.context.analysis_state.active_business_requirement_id==owner
        assert next(r for r in loop.context.analysis_state.answer_requirements if r['id']==owner)==before
        if supplied['name']=='orders':
            from data_agent.agent.publication.runtime import snapshot_for_turn
            host=snapshot_for_turn(loop).as_dict()
            original=next(r for r in host['requirements'] if r['id']==owner)
            selected=set(original.get('product_claim_ids',[]))
            assert not any(c['id'] in selected and c['scope']['dataset']=='orders' for c in host['claims'])


@pytest.mark.parametrize('arguments',[{'name':123},{'name':'M01-sales','columns':['amount']}])
def test_native_invalid_types_and_unknown_arguments_use_the_exported_contract(engine,arguments):
    from data_agent.tools.registry import registry
    loop,_=engine;_prepare(loop)
    exported=next(t for t in loop._tools_for_current_round() if t['name']=='describe_dataset')['parameters']
    assert list(Draft7Validator(exported).iter_errors(arguments))
    result=registry.execute('describe_dataset',arguments)
    assert result.data.get('code')=='invalid_tool_arguments'


@pytest.mark.parametrize('fault',['stale_plan','outside_scope'])
def test_actual_call_cannot_bypass_frozen_plan_identity_or_original_business_scope(engine,monkeypatch,fault):
    from tests.test_s5_request_tool_contract import _original_plan
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import registry
    loop,_=engine;_original_plan(loop)
    frame=_actual_frame(loop)
    if fault=='stale_plan':loop.context.analysis_state.analysis_plan['method_plan'][0]['method_parameters']['name']='orders'
    seen=[];monkeypatch.setattr(registry,'_before_hooks',[lambda *args:seen.append(args)])
    events=loop._invoke_tool(ToolCall('original-boundary','describe_dataset',{
        'name':'orders' if fault=='outside_scope' else 'M01-sales','record_count':True}),1,frame)
    assert any(e['type']=='tool_issue' for e in events),events
    assert not seen and not any(r['tool_name']=='describe_dataset' for r in loop.context.analysis_state.tool_receipts)


def test_explicit_native_parameters_keep_defaults_and_actual_topn_result(engine):
    from data_agent.llm.client import ToolCall
    loop,_=engine;_prepare(loop)
    frame=_actual_frame(loop)
    discovered=loop._invoke_tool(ToolCall('discover-topn','tool_search',{'keyword':'top_n'}),1,frame)
    assert not any(e['type']=='tool_issue' for e in discovered),discovered
    frame=_actual_frame(loop)
    args={'name':'M01-sales','sort_by':'amount','n':2}
    events=loop._invoke_tool(ToolCall('top2','top_n',args),2,frame)
    assert not any(e['type']=='tool_issue' for e in events),events
    result=next(e['web']['data'] for e in events if e['type']=='tool_result')
    assert len(result['records'])==2 and result['parameters']['n']==2
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='top_n')
    assert receipt['arguments']==args
