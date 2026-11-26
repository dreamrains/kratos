"""Original diag03 proposal/call and host-owned executable parameters."""
from data_agent.agent.publication.snapshots import snapshot_for_turn
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from jsonschema import Draft7Validator

from tests.test_trusted_publication_semantics import engine


def _prepare(loop):
    # Keep the exact original question and CSV, using the existing real upload,
    # canonical input, recorded assistant call and normal admission path.
    from tests.test_s5_request_tool_contract import _original_business
    _original_business(loop)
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


def _dispatch(loop, response, round_num):
    # Record precisely the proposal attached to this actual frame. Normal
    # scheduling owns the sole C14; calling _invoke_tool alone cannot grant it.
    loop.messages.append({'role':'assistant','content':response.text or '',
        'tool_calls':[{'id':call.id,'type':'function','function':{
            'name':call.name,'arguments':call.raw_arguments or json.dumps(call.arguments)}}
            for call in response.tool_calls]})
    return list(loop._process_tool_calls(response,round_num))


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


@pytest.mark.parametrize('supplied',[{}, {'name':'M01-sales'}, {'name':'orders'},
    {'name':'M01-sales','record_count':True,'sum_columns':['amount']}])
def test_actual_native_parameters_are_not_filled_from_an_old_plan(engine,monkeypatch,supplied):
    from data_agent.tools.registry import registry
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    loop,_=engine;_prepare(loop)
    owner=loop.context.analysis_state.active_business_requirement_id
    before=deepcopy(next(r for r in loop.context.analysis_state.answer_requirements if r['id']==owner))
    before_receipts=deepcopy(loop.context.analysis_state.tool_receipts)
    before_sources=deepcopy(loop.context.workspace._publication_source_identities())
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
    events=_dispatch(loop,response,1)
    assert response.tool_calls[0].arguments==supplied
    assert json.loads(response.tool_calls[0].raw_arguments)==supplied
    issues=[e for e in events if e['type']=='tool_issue']
    if not supplied or supplied.get('name')=='orders':
        assert [e['issue']['code'] for e in issues]==['execution_not_authorized' if supplied else 'invalid_tool_arguments']
        assert not seen and loop.context.analysis_state.tool_receipts==before_receipts
        assert next(r for r in loop.context.analysis_state.answer_requirements if r['id']==owner)==before
    else:
        assert not issues,events
        assert seen==[('describe_dataset',supplied)]
        receipt,=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset']
        assert receipt['arguments']==supplied
        from data_agent.agent.publication.facts import load_receipt_result
        loop._auto_save()
        _,_,data,_=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])
        assert any(e['type']=='tool_result' for e in events)
        assert data['shape']['rows']==12
        stats=next(f['stats'] for f in data['field_statistics'] if f['name']=='amount')
        if supplied.get('record_count'):
            assert stats['sum']==120
        else:
            # Ordinary full-profile defaults are real computation, with the
            # original wire arguments preserved and no forced registration.
            assert stats['sum']==120 and stats['mean']==10
    assert loop.context.analysis_state.active_business_requirement_id==owner
    assert loop.context.workspace._publication_source_identities()==before_sources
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


@pytest.mark.parametrize('fault',['stale_frame','outside_scope'])
def test_actual_call_cannot_bypass_frozen_frame_or_original_business_scope(engine,monkeypatch,fault):
    from tests.test_s5_request_tool_contract import _original_business
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import registry
    loop,_=engine;_original_business(loop)
    frame=_actual_frame(loop)
    if fault=='stale_frame':loop.context.analysis_state.requirement_revision+=1
    seen=[];monkeypatch.setattr(registry,'_before_hooks',[lambda *args:seen.append(args)])
    events=loop._invoke_tool(ToolCall('original-boundary','describe_dataset',{
        'name':'orders' if fault=='outside_scope' else 'M01-sales','record_count':True}),1,frame)
    assert any(e['type']=='tool_issue' for e in events),events
    assert not seen and not any(r['tool_name']=='describe_dataset' for r in loop.context.analysis_state.tool_receipts)


def test_explicit_native_parameters_keep_defaults_and_actual_topn_result(engine):
    from data_agent.llm.client import ToolCall, Response
    loop,_=engine;_prepare(loop)
    frame=_actual_frame(loop)
    response=Response(tool_calls=[ToolCall('discover-topn','tool_search',{'keyword':'top_n'})])
    response.request_frame=frame
    discovered=_dispatch(loop,response,1)
    assert not any(e['type']=='tool_issue' for e in discovered),discovered
    grant,=[r['execution_authorization'] for r in loop.context.analysis_state.answer_requirements if r.get('execution_authorization')]
    frame=_actual_frame(loop)
    args={'name':'M01-sales','sort_by':'amount','n':2}
    response=Response(tool_calls=[ToolCall('top2','top_n',args)])
    response.request_frame=frame
    events=_dispatch(loop,response,2)
    assert not any(e['type']=='tool_issue' for e in events),events
    transport = getattr(loop.client.transport, '_sdk_metrics_original', loop.client.transport)
    assert not transport.authorization_requests
    assert [r['execution_authorization'] for r in loop.context.analysis_state.answer_requirements if r.get('execution_authorization')]==[grant]
    assert sum(bool(r.get('execution_authorization')) for r in loop.context.analysis_state.answer_requirements)==1
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='top_n')
    from data_agent.agent.publication.facts import load_receipt_result
    loop._auto_save()
    _,_,result,_=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])
    assert any(e['type']=='tool_result' for e in events)
    assert len(result['records'])==2 and result['parameters']['n']==2
    assert receipt['arguments']==args
