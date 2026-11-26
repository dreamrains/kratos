from data_agent.agent.publication.renderer import expand_presentation_slots
from tests.support.publication_inputs import read_original_frame
"""Native business admission across the actual model, domain and receipt boundary."""
from tests.support.publication_runtime import declare_review_original
from tests.support.publication_inputs import persist_original_data,verified_dispatch_original
import json

import pytest

from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('fault',['extra_top','extra_row','missing_row','missing_field','wrong_disposition','wrong_bool','duplicate_key','malformed_json'])
def test_sdk_review_observer_refuses_independent_contract_faults(fault):
    import json
    from tests.support.sdk_roundtrip import validate_review_wire
    view={'response_contract':{'command':'submit_review','keys':['command','decisions'],'decision_slots':['part_0']},
        'parts':{'part_0':{'return_contract':{'accept':{'required':['disposition'],'optional':['reason','segment_sources_only']}}}}}
    good={'command':'submit_review','decisions':{'part_0':{'disposition':'accept','reason':'独立正常正控'}}}
    assert validate_review_wire(view,json.dumps(good,ensure_ascii=False))==good
    bad=json.loads(json.dumps(good))
    if fault=='extra_top':bad['extra']=True
    if fault=='extra_row':bad['decisions']['part_0']['extra']=True
    if fault=='missing_row':bad['decisions']={}
    if fault=='missing_field':bad['decisions']['part_0'].pop('disposition')
    if fault=='wrong_disposition':bad['decisions']['part_0']['disposition']='trust_me'
    if fault=='wrong_bool':bad['decisions']['part_0']['segment_sources_only']=1
    raw=json.dumps(bad)
    if fault=='duplicate_key':raw=raw.replace('"disposition": "accept"','"disposition": "accept", "disposition": "accept"')
    if fault=='malformed_json':raw=raw[:-2]
    with pytest.raises((AssertionError,json.JSONDecodeError)):validate_review_wire(view,raw)


@pytest.mark.parametrize('original',['',' ',None,False,12])
def test_finite_m05_author_requires_explicit_nonempty_original(original):
    from tests.support.m05_transport import M05Transport
    with pytest.raises(TypeError):M05Transport()
    with pytest.raises(ValueError):M05Transport(original_calculation=original)


@pytest.mark.parametrize('streaming',[False,True])
def test_wrong_m05_original_cannot_authorize_a_second_answer(engine,streaming):
    import pandas as pd
    from tests.support.m05_transport import M05Transport,_original_prompts
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine
    persist_original_data(loop,'orders',pd.DataFrame({'amount':[10]*12}))
    loop.context.workspace.save_meta(loop.session_id)
    # Wrong history selector is the only changed author input. The permission
    # oracle still sees and authorizes the unchanged actual first question.
    replay=M05Transport(original_calculation=_original_prompts()[0])
    loop.client=LLMClient(model_id='private/wrong-original-negative',max_tokens=65536,transport=replay,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()
    def run(text):
        declare_review_original(loop,original=text)
        return list(loop.stream_turn(text)) if streaming else loop.run_turn_structured(text)
    run('请先计算当前记录数和amount总额，说明证据限制。')
    state=loop.context.analysis_state
    assert len(state.accepted_answers)==1
    ref=state.accepted_answers[0];old=read_answer(loop.session_id,ref)
    path=cfg.sessions_resolved/loop.session_id/ref['path'];raw=path.read_bytes()
    run('请面向业务负责人改写，保留数字和限制。')
    assert len(state.accepted_answers)==1
    assert len(replay.authorization_requests)==2 and len(replay.audit_requests)==1
    assert sum(r['tool_name']=='describe_dataset' for r in state.tool_receipts)==1
    assert read_answer(loop.session_id,ref)==old and path.read_bytes()==raw


def test_native_contract_removes_model_registration_and_repeated_parameters(engine):
    from data_agent.tools.registry import registry
    loop, _ = engine
    # A private contract view still needs its canonical request and the actual typed front owner.
    loop._reset_turn_tracking()
    loop.messages.append({'role':'user','content':'请描述当前orders数据。','request_id':'native-contract-view'})
    loop._prepare_analysis_turn('请描述当前orders数据。')
    loop._auto_save()
    from data_agent.agent.request_context import ensure_request_root
    ensure_request_root(loop)
    before={t['name'] for t in loop._tools_for_current_round()}
    assert 'submit_answer' in before and 'rewrite_answer' not in before
    from data_agent.agent.execution_authorization import authorize_once
    from tests.support.execution_authorization import FixedAuthorizationClient
    front=FixedAuthorizationClient(permitted=('describe_dataset',))
    previous_auxiliary=loop.auxiliary_llm_client
    try:
        loop.auxiliary_llm_client=front
        from data_agent.llm.client import ToolCall
        authorize_once(loop,proposed=[ToolCall('actual_proposal','describe_dataset',{'name':'orders','record_count':True})])
    finally:
        loop.auxiliary_llm_client=previous_auxiliary
    assert len(front.requests)==1
    assert front.requests[0]['current_request']['text']=='请描述当前orders数据。'
    assert front.requests[0]['binding']['request_id']=='native-contract-view'
    tools = {t['name']: t for t in loop._tools_for_current_round()}
    assert 'record_analysis_plan' not in registry.tool_names
    assert {'describe_dataset', 'submit_answer'} <= tools.keys()
    assert 'rewrite_answer' not in tools  # All answers share the same terminal.
    params = tools['describe_dataset']['parameters']['properties']
    assert {'name', 'record_count', 'sum_columns'} <= params.keys()
    assert not {'source_ref', 'plan_json', 'business_spec', 'delivery_refs'} & params.keys()
    assert 'turn_proposal' not in tools['submit_answer']['parameters']['properties']




@pytest.mark.parametrize('streaming',[False,True])
def test_synthetic_retired_registration_crosses_current_sdk_without_regaining_authority(engine,streaming):
    """New current-contract witness; not recovered diag13 responses or schema."""
    from copy import deepcopy
    from data_agent.llm.client import LLMClient,_request_purpose
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_unknown_first_answer_review import _ordinary_sdk_response
    from jsonschema import Draft7Validator
    from types import SimpleNamespace as NS
    loop,_=engine
    original='计算当前orders记录数及amount合计。'
    submitted={'plan_json':{'plan':{'turn_proposal':{'synthetic':'retired authority negative'}}}}
    untouched=deepcopy(submitted);requests=[];main_count=0
    def transport(**kwargs):
        nonlocal main_count
        purpose=_request_purpose.get();requests.append({'purpose':purpose,'request':{k:deepcopy(v) for k,v in kwargs.items() if k not in {'api_key','api_base'}}})
        assert kwargs['num_retries']==0
        if purpose=='execution_authorization':pytest.fail('Retired unoffered registration cannot create a C14 proposal')
        if purpose=='publication_review':
            view=json.loads(kwargs['messages'][-1]['content'])
            wire={'command':'submit_review','decisions':{slot:{'disposition':'gap','reason':'旧登记未执行统计，原问结果仍缺。'} for slot in view['parts']}}
            return NS(choices=[NS(message=NS(content=json.dumps(wire,ensure_ascii=False),tool_calls=[]),finish_reason='stop')])
        offered={t['function']['name']:t['function']['parameters'] for t in kwargs['tools']}
        assert 'record_analysis_plan' not in offered
        assert list(Draft7Validator(offered['submit_answer']).iter_errors({'content':[],'turn_proposal':{}}))
        main_count+=1
        if main_count==1:return _ordinary_sdk_response('record_analysis_plan',submitted,stream=kwargs.get('stream',False))
        assert main_count==2
        return _ordinary_sdk_response('submit_answer',{'content':[{'purpose':'limitation','text':'旧登记工具不可用，尚未执行当前统计。'}]},stream=kwargs.get('stream',False))
    loop.client=LLMClient(model_id='private/retired-registration-negative',max_tokens=65536,transport=transport,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()
    if streaming:
        declare_review_original(loop,original=original)
        list(loop.stream_turn(original))
    else:
        declare_review_original(loop,original=original)
        loop.run_turn_structured(original)
    state=loop.context.analysis_state
    assert submitted==untouched and 'record_analysis_plan' not in registry.tool_names
    assert not state.tool_receipts
    assert not state.active_business_requirement_id
    refused=[m for m in loop.messages if m.get('name')=='record_analysis_plan']
    assert len(refused)==1 and 'tool_not_offered' in refused[0]['content']
    raw=next(c['function']['arguments'] for m in loop.messages for c in m.get('tool_calls',[])
             if c['function']['name']=='record_analysis_plan')
    assert json.loads(raw)==submitted
    assert all(r['purpose']!='execution_authorization' for r in requests)
    assert main_count==2 and sum(r['purpose']=='publication_review' for r in requests)==1
    assert len(state.accepted_answers)==1
    for ref in state.accepted_answers:
        answer=read_answer(loop.session_id,ref)
        assert any(o['status']!='answered' for o in answer['requirement_outcomes'])
        assert not answer['source_snapshot']['claims']
    root,=state.answer_requirements
    assert root['request_root'] and root['original_text']==original


def test_original_request_exists_before_any_model_selected_business_child(engine):
    from data_agent.agent.request_context import ensure_request_root
    loop, _ = engine
    loop.messages = [{'role':'user','content':'请计算记录数、amount总额并按渠道比较。','request_id':'original'}]
    loop._reset_turn_tracking()
    loop._auto_save()
    root = ensure_request_root(loop)
    assert root['original_text'] == loop.messages[0]['content']
    assert root['request_root'] is True and not root.get('necessary_deliveries')
    assert ensure_request_root(loop)['id'] == root['id']
    assert len(loop.context.analysis_state.answer_requirements) == 1


@pytest.mark.parametrize('args', [
    {'name':'orders','record_count':'true','sum_columns':['amount']},
    {'name':'orders','record_count':True,'sum_columns':['missing']},
    {'name':'orders','record_count':True,'sum_columns':['amount'],'plan':{}},
])
def test_bad_native_arguments_leave_no_executable_half_plan(engine, args):
    from data_agent.agent.request_context import ensure_request_root
    from data_agent.agent.publication.turns import admit_native_call, RequestFrame
    from data_agent.tools.registry import registry
    from types import SimpleNamespace
    loop, _ = engine
    loop.messages = [{'role':'user','content':'计算记录数及amount合计','request_id':'original'}]
    loop._reset_turn_tracking(); loop._auto_save(); ensure_request_root(loop)
    from data_agent.agent.request_context import request_source_view
    loop._publication_request_source = request_source_view(loop)
    loop._get_system_prompt()
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    with pytest.raises(ValueError):
        admit_native_call(loop, frame, SimpleNamespace(id='bad',name='describe_dataset'), registry.get('describe_dataset'), args)
    assert not loop.context.analysis_state.tool_receipts
    assert len(loop.context.analysis_state.answer_requirements) == 1


@pytest.mark.parametrize('streaming', [False, True])
@pytest.mark.parametrize('fault', [None, 'split_calls', 'diag12_upgrade', 'omit_amount'])
def test_native_two_turns_use_real_producer_and_exact_answer_once(engine, streaming, fault):
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.m05_transport import M05Transport
    import pandas as pd
    loop, _ = engine
    persist_original_data(loop,'orders', pd.DataFrame({'amount':[10] * 12}))
    loop.context.workspace.save_meta(loop.session_id)
    original = '请先计算当前记录数和amount总额，说明证据限制。'
    transport = M05Transport(fault=fault, original_calculation=original)
    loop.client = LLMClient(model_id='private/native-offline', max_tokens=65536, transport=transport, request_policy=ONE_SHOT)
    loop.auxiliary_llm_client = loop.client.for_purpose()
    def run(text):
        if streaming:
            declare_review_original(loop,original=text)
            return list(loop.stream_turn(text))
        declare_review_original(loop,original=text)
        return loop.run_turn_structured(text)
    run(original)
    state = loop.context.analysis_state
    assert state.accepted_answers, loop.messages[-3:]
    first = read_answer(loop.session_id, state.accepted_answers[-1])
    emitted = {t['ref'] for t in first['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    values = [c['value'] for c in first['source_snapshot']['claims'] if c['id'] in emitted]
    if fault == 'omit_amount':
        assert 12 in values and 120 not in values
        assert any(o['status'] != 'answered' for o in first['requirement_outcomes'])
        assert [p['text'] for p in transport.audit_requests[0]['parts'].values() if p['kind'] == 'request'] == [original]
        return
    assert 12 in values and 120 in values
    assert '12' in first['body'] and '120' in first['body']
    assert all(o['status'] == 'answered' for o in first['requirement_outcomes'])
    run('请面向业务负责人改写，保留数字和限制。')
    assert len(state.accepted_answers) == 2, loop.messages[-3:]
    second = read_answer(loop.session_id, state.accepted_answers[-1])
    assert second['body'] != first['body'] and '120' in second['body']
    if fault == 'diag12_upgrade':
        assert any(o['status'] != 'answered' for o in second['requirement_outcomes'])
        assert '可直接作为对账与汇报口径' not in second['body']
    else:
        assert all(o['status'] == 'answered' for o in second['requirement_outcomes'])
    assert len(transport.audit_requests) == 2
    ref, = [r for r in transport.authorization_requests if r.get('proposed_rewrite')]
    assert ref['proposed_rewrite']['answer_ref']['answer_id'] == first['answer_id']
    materials = transport.rewrite_materials
    assert len(materials) == (2 if fault == 'diag12_upgrade' else 1)
    assert all(m['body'] == first['body'] and m['answer_id'] == first['answer_id'] for m in materials)
    expected = 2 if fault == 'split_calls' else 1
    assert sum(r['tool_name']=='describe_dataset' for r in state.tool_receipts) == expected
    receipts=[r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    originals=[verified_dispatch_original(loop,r) for r in receipts]
    assert len({r['execution_binding_ref']['path'] for r in receipts})==expected
    from data_agent.tools.registry import registry
    assert all(binding['method_parameters']==registry.get('describe_dataset').effective_arguments(receipt['arguments'])
               for receipt,(binding,_) in zip(receipts,originals))
    assert len(transport.authorization_requests)==2
    assert sum(r['current_request']['text']==original for r in transport.authorization_requests)==1


@pytest.mark.parametrize('fault', ['source', 'cancel', 'owner'])
def test_frame_change_cannot_create_native_step_or_execute(engine, fault):
    from types import SimpleNamespace
    from dataclasses import replace
    import pandas as pd
    from data_agent.agent.request_context import ensure_request_root, request_source_view
    from data_agent.agent.publication.turns import RequestFrame
    loop, _ = engine
    loop.messages = [{'role':'user','content':'计算记录数及amount合计','request_id':'original'}]
    loop._reset_turn_tracking(); loop._auto_save(); ensure_request_root(loop)
    loop._publication_request_source = request_source_view(loop)
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.llm.client import ToolCall
    authorize_existing_request(loop,permitted=('describe_dataset',),proposed=[ToolCall('original_count','describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']})])
    loop._get_system_prompt()
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    if fault == 'source':
        from tests.support.source_units import external_source_write
        external_source_write(loop,'orders',pd.DataFrame({'amount':[999]}))
    if fault == 'cancel': loop._interrupt_event.set()
    if fault == 'owner': frame = replace(frame,session_id='foreign')
    events = loop._invoke_tool(SimpleNamespace(name='describe_dataset',id='bad',arguments={'name':'orders','record_count':True,'sum_columns':['amount']}),0,frame)
    if fault=='source':
        issue,=[event for event in events if event['type']=='tool_issue']
        assert issue['issue']['code']=='stale_request_source' and issue['issue']['recoverability']=='correct_proposal',events
        from tests.support.publication_inputs import read_original_frame
        assert read_original_frame(loop,'orders')['amount'].tolist()==[999]
    else:assert any(event['type']=='error' for event in events),events
    assert not loop.context.analysis_state.tool_receipts
    assert not any(r.get('parent_request_id') for r in loop.context.analysis_state.answer_requirements)


def test_native_domain_transaction_rolls_back_after_actual_persistence_failure(engine,monkeypatch):
    from copy import deepcopy
    from types import SimpleNamespace
    from tests.support.publication_runtime import native_operation_request,kernel_request_frame
    from data_agent.agent.publication.turns import admit_native_call
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import registry
    from data_agent.session.history import list_artifacts
    loop,cfg=engine
    native_operation_request(loop,'Compute the current record count and amount sum.',[])
    args={'name':'orders','record_count':True,'sum_columns':['amount']}
    frame=kernel_request_frame(loop,['describe_dataset'],proposed=[ToolCall('one','describe_dataset',args)])
    state=loop.context.analysis_state;before=deepcopy(state.__dict__)
    path=cfg.sessions_resolved/loop.session_id/'analysis_state.json';raw=path.read_bytes()
    artifacts_before=deepcopy(list_artifacts(loop.session_id));save=state.save;fired=[]
    def fail_once(*args,**kwargs):
        if not fired:
            fired.append('actual_state_write')
            raise OSError('intentional original persistence failure')
        return save(*args,**kwargs)
    monkeypatch.setattr(state,'save',fail_once)
    with pytest.raises(OSError,match='intentional original persistence failure'):
        admit_native_call(loop,frame,SimpleNamespace(id='one',name='describe_dataset'),registry.get('describe_dataset'),args)
    assert fired==['actual_state_write']
    assert state.answer_requirements==before['answer_requirements']
    assert state.requirement_revision==before['requirement_revision']
    assert state.tool_receipts==before['tool_receipts'] and path.read_bytes()==raw
    assert list_artifacts(loop.session_id)==artifacts_before
@pytest.mark.parametrize('streaming',[False,True])
@pytest.mark.parametrize('tool,args,expected',[
    ('compare_periods',{'name':'orders','date_col':'day','metrics':'amount',
        'period_a':'2026-09-01~2026-09-15','period_b':'2026-09-16~2026-09-30'},[120,345,225]),
    ('distribution_analysis',{'name':'orders','columns':'amount'},[15.5]),
    ('curve_fitting',{'name':'orders','x_col':'x','y_col':'amount','scenario_points':[35]},[]),
    ('list_data',{},[]),
])
def test_original_non_describe_native_choices_reach_real_products(engine,streaming,tool,args,expected):
    """Raw S4 counterexamples plus an independent family; no legacy plan shim."""
    import pandas as pd
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine
    persist_original_data(loop,'orders',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=30),
        'x':range(1,31),'amount':range(1,31)}))
    loop.context.workspace.save_meta(loop.session_id)
    model=_NativeProductModel('计算当前原方法的完整结果','orders',tool,args,[],product_filters=[{'kind':'claim','tool':tool}])
    loop.client=model;loop.auxiliary_llm_client=model
    text='请列出当前会话可见数据；找不到 missing_orders 时只说明缺口。' if tool=='list_data' else '请实际计算当前orders的'+tool+'完整结果，保留方法边界。'
    declare_review_original(loop,original=text)
    result=list(loop.stream_turn(text)) if streaming else loop.run_turn_structured(text)
    state=loop.context.analysis_state
    assert state.accepted_answers, result
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    if tool=='list_data':
        from data_agent.agent.publication.products import collect_products
        cfg=__import__('data_agent.config',fromlist=['get_config']).get_config()
        products=collect_products(state,loop.session_id)
        (cfg.sessions_resolved/loop.session_id/'catalog_diagnostics.json').write_text(json.dumps(dict(
            claims=products[0],gaps=products[2],requirements=state.answer_requirements),ensure_ascii=False),encoding='utf-8')
    assert all(r['status']=='answered' for r in answer['requirement_outcomes']),answer
    receipt=next(r for r in state.tool_receipts if r['tool_name']==tool)
    assert receipt['required_delivery_ids']
    binding,_=verified_dispatch_original(loop,receipt)
    from data_agent.tools.registry import registry
    assert binding['method']==tool
    assert binding['method_parameters']==registry.get(tool).effective_arguments(receipt['arguments'])
    assert 'record_analysis_plan' not in model.calls
    claims=[c for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['receipt_id']==receipt['id']]
    values=[c['value'] for c in claims]
    assert all(value in values for value in expected), values
    if tool=='curve_fitting':
        points=next(c['value'] for c in claims if c['basis_refs'][0]['result_path']==['points'])
        fits=next(c['value'] for c in claims if c['basis_refs'][0]['result_path']==['fits'])
        scenarios=next(c['value'] for c in claims if c['basis_refs'][0]['result_path']==['scenarios'])
        assert [p['x'] for p in points]==list(range(1,31))
        assert {f['family'] for f in fits}=={'power','exponential','logarithmic'}
        assert len(scenarios)==3 and all(s['x']==35 and s['validation']=='none' for s in scenarios)
    if tool=='list_data':
        datasets=next(c['value'] for c in claims if c['basis_refs'][0]['result_path']==['datasets'])
        assert 'orders' in datasets


@pytest.mark.parametrize('streaming',[False,True])
@pytest.mark.parametrize('count',[0,20])
def test_native_empty_catalog_is_bound_metadata_and_does_not_fabricate_data(engine,streaming,count):
    import pandas as pd
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine
    from data_agent.session.workspace import Workspace
    loop._reset_turn_tracking()
    store=Workspace()
    for i in range(count):
        name='visible_'+str(i)
        store.add(name,pd.DataFrame({'amount':[i]}))
        assert store.persist_dataset(loop.session_id,name)
    store.save_meta(loop.session_id)
    loop.context.workspace=store
    model=_NativeProductModel('核当前可见目录',None,'list_data',{},[])
    loop.client=model;loop.auxiliary_llm_client=model
    declare_review_original(loop,original='核当前可见数据目录；没有文件时说明缺口。')
    result=list(loop.stream_turn('核当前可见数据目录；没有文件时说明缺口。')) if streaming else loop.run_turn_structured('核当前可见数据目录；没有文件时说明缺口。')
    assert loop.context.analysis_state.accepted_answers,result
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert all(c['scope']['dataset'] is None and c['unit'] is None for c in answer['source_snapshot']['claims'])
    claim=next(c for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['result_path']==['datasets'])
    assert set(claim['value'])=={'visible_'+str(i) for i in range(count)}
    assert claim['basis_refs'][0]['catalog_binding']['session_id']==loop.session_id
@pytest.mark.parametrize('later_request',[False,True])
def test_native_receipt_cannot_rewrite_original_selected_parameters(engine,later_request):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine
    model=_NativeProductModel('计算amount分布','orders','distribution_analysis',{'name':'orders','columns':'amount'},[])
    loop.client=model;loop.auxiliary_llm_client=model
    declare_review_original(loop,original='计算orders中amount的原分布。')
    loop.run_turn_structured('计算orders中amount的原分布。')
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='distribution_analysis')
    original_binding,proof=verified_dispatch_original(loop,receipt)
    if later_request:
        from tests.support.publication_runtime import native_operation_request
        native_operation_request(loop,'A new independent request cannot change a previous dispatch.',[])
    assert verified_dispatch_original(loop,receipt)==(original_binding,proof)
    receipt['arguments']['columns']='day'
    with pytest.raises(ContractError) as caught:resolve_native_products(session_id=loop.session_id,receipt_id=receipt['id'])[0]
    assert caught.value.code=='execution_parameter_binding'


def test_completed_requests_do_not_consume_future_execution_plan_capacity(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine
    originals=[]
    for turn in range(13):
        model=_NativeProductModel('本次只核记录数','orders','describe_dataset',{'name':'orders','record_count':True},[],product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'rows'}])
        loop.client=model;loop.auxiliary_llm_client=model
        declare_review_original(loop,original=f'第{turn+1}个独立请求，请核orders当前记录数。')
        result=loop.run_turn_structured(f'第{turn+1}个独立请求，请核orders当前记录数。')
        state=loop.context.analysis_state
        assert len(state.accepted_answers)==turn+1,result
        answer=read_answer(loop.session_id,state.accepted_answers[-1])
        assert all(r['status']=='answered' for r in answer['requirement_outcomes']), (turn,answer)
        originals.append((state.accepted_answers[-1].copy(),answer))
    assert len([r for r in state.tool_receipts if r['tool_name']=='describe_dataset'])==13
    assert len({r['execution_binding_ref']['path'] for r in state.tool_receipts if r['tool_name']=='describe_dataset'})==13
    for ref,original in originals:assert read_answer(loop.session_id,ref)==original


def test_new_native_call_keeps_prior_failure_without_borrowing_its_step(engine,monkeypatch):
    from copy import deepcopy
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.tools import eda
    loop,_=engine
    state=loop.context.analysis_state
    model=_NativeProductModel('计算分布','orders','distribution_analysis',{'name':'orders','columns':'amount'},[])
    loop.client=model;loop.auxiliary_llm_client=model
    with monkeypatch.context() as fault:
        fault.setattr(eda,'_distribution_columns',lambda *a,**kw:(_ for _ in ()).throw(ValueError('frozen original execution failure')))
        declare_review_original(loop,original='请计算orders的amount分布。')
        loop.run_turn_structured('请计算orders的amount分布。')
    original=next(r for r in state.answer_requirements if r.get('request_root'))
    before_original=deepcopy(original)
    from data_agent.config import get_config
    outputs=get_config().sessions_resolved/loop.session_id/'tool_outputs'
    dispatches={p:p.read_bytes() for p in outputs.glob('dispatch_*_detail.json')}
    assert dispatches and not any(r['tool_name']=='distribution_analysis' for r in state.tool_receipts)
    model=_NativeProductModel('独立核记录数','orders','describe_dataset',{'name':'orders','record_count':True},[])
    loop.client=model;loop.auxiliary_llm_client=model
    declare_review_original(loop,original='另一个独立请求：只核orders记录数。')
    result=loop.run_turn_structured('另一个独立请求：只核orders记录数。')
    receipt=next(r for r in state.tool_receipts if r['tool_name']=='describe_dataset')
    binding,_=verified_dispatch_original(loop,receipt)
    assert binding['request_requirement_id']!=original['id']
    assert original['id'] not in receipt['requirement_ids']
    assert next(r for r in state.answer_requirements if r['id']==original['id'])==before_original
    assert all(path.read_bytes()==raw for path,raw in dispatches.items())


@pytest.mark.parametrize('streaming',[False,True])
@pytest.mark.parametrize('fault',['presentation_header','presentation_body'])
def test_real_feedback_repair_keeps_original_header_method_and_limit_positions(engine,streaming,fault):
    import pandas as pd
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.tools.report import _publication_appendix
    from tests.support.m05_transport import M05Transport
    loop,cfg=engine
    persist_original_data(loop,'orders',pd.DataFrame({'amount':[10]*12}))
    original='请先计算当前记录数和amount总额，说明证据限制。'
    transport=M05Transport(fault=fault,original_calculation=original)
    loop.client=LLMClient(model_id='private/native-offline',max_tokens=65536,transport=transport,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()
    declare_review_original(loop,original=original)
    if streaming:list(loop.stream_turn(original))
    else:loop.run_turn_structured(original)
    state=loop.context.analysis_state
    assert len(state.accepted_answers)==1,loop.messages[-2:]
    ref=state.accepted_answers[0];answer=read_answer(loop.session_id,ref)
    assert all(text in answer['body'] for text in ('Verified metric','Verified method','Verified limitation','12','120'))
    assert '999999' not in answer['body'] and all(row['status']=='answered' for row in answer['requirement_outcomes'])
    feedback=[m for m in loop.messages if m.get('context_kind')=='terminal_feedback']
    assert len(feedback)==1 and json.loads(feedback[0]['content'])['code']=='terminal_parts_repair'
    before,after=[view for view in transport.main_views if expand_presentation_slots(view)][-2:]
    assert {row['slot'] for row in transport.original_presentation}<={row['slot'] for row in expand_presentation_slots(after)}
    assert len(transport.authorization_requests)==len(transport.audit_requests)==1
    assert sum(row['tool_name']=='describe_dataset' for row in state.tool_receipts)==1
    raw=(cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()
    view,_=build_view(answer,'turn');assert view['method_detail_status']=='complete'
    assert '必要方法详情已公开' in _publication_appendix(answer)
    assert build_view(read_answer(loop.session_id,ref),'turn')[0]==view
    assert (cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()==raw


@pytest.mark.parametrize('streaming',[False,True])
@pytest.mark.parametrize('drift',['move','source','rules'])
def test_real_feedback_repair_cannot_move_position_or_reuse_changed_source_or_rules(engine,streaming,drift):
    import pandas as pd
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.m05_transport import M05Transport
    loop,_=engine
    original_data=pd.DataFrame({'amount':[10]*12})
    persist_original_data(loop,'orders',original_data)
    original='请先计算当前记录数和amount总额，说明证据限制。'
    transport=M05Transport(fault='presentation_move' if drift=='move' else 'presentation_header',original_calculation=original)
    if drift=='source':
        from tests.support.source_units import external_source_write
        transport.before_repair=lambda:external_source_write(loop,'orders',original_data.iloc[:-1].copy())
    elif drift=='rules':
        def change_rules():
            from data_agent.knowledge.rules import get_project_rules
            from data_agent.agent.publication.review_rules import validate_rule_context
            rules=get_project_rules();path=rules._session_knowledge_path(loop.session_id)
            path.parent.mkdir(parents=True,exist_ok=True);path.write_text('Use exact original field identities.\n- significance_alpha: 0.03',encoding='utf-8')
            loop._effective_rule_context=rules.prompt_snapshot(session_id=loop.session_id)
            validate_rule_context(loop._effective_rule_context)
        transport.before_repair=change_rules
    loop.client=LLMClient(model_id='private/native-offline',max_tokens=65536,transport=transport,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()
    declare_review_original(loop,original=original)
    if streaming:list(loop.stream_turn(original))
    else:loop.run_turn_structured(original)
    assert len([m for m in loop.messages if m.get('context_kind')=='terminal_feedback'])==1
    assert len(transport.authorization_requests)==1 and sum(r['tool_name']=='describe_dataset' for r in loop.context.analysis_state.tool_receipts)==1
    if drift=='move':
        answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
        assert 'Verified metric' not in answer['body'] and '999999' not in answer['body']
        assert answer['submission_trace']['recovery_failure']['code']=='terminal_repair_parts'
    else:assert not loop.context.analysis_state.accepted_answers


def test_formal_method_status_distinguishes_coverage_gaps_and_old_unproved_records(engine):
    import pandas as pd
    from copy import deepcopy
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.tools.report import _publication_appendix
    from tests.support.m05_transport import M05Transport
    loop,cfg=engine
    persist_original_data(loop,'orders',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=12),'amount':[10]*12}))
    original='请先计算当前记录数和amount总额，说明证据限制。'
    transport=M05Transport(original_calculation=original)
    loop.client=LLMClient(model_id='private/native-offline',max_tokens=65536,transport=transport,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()
    declare_review_original(loop,original=original);loop.run_turn_structured(original)
    reference=loop.context.analysis_state.accepted_answers[-1];answer=read_answer(loop.session_id,reference)
    raw=(cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()
    complete,_=build_view(answer,'turn');assert complete['method_detail_status']=='complete'
    limited=deepcopy(answer)
    for row in limited['render_trace']:
        row['product_detail_paths']=[]
    assert build_view(limited,'turn')[0]['method_detail_status']=='partial'
    assert '必要方法详情部分未公开' in _publication_appendix(limited)
    legacy=deepcopy(answer)
    for row in legacy['render_trace']:row.pop('product_detail_paths',None)
    assert build_view(legacy,'turn')[0]['method_detail_status']=='unknown'
    assert '不足以核定' in _publication_appendix(legacy)
    assert all(build_view(candidate,'turn')[0]['body']==answer['body'] for candidate in (limited,legacy))
    assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==raw


def test_pure_consultation_method_details_are_not_applicable(engine):
    from tests.test_n2_consultation_review_boundary import FixedAuthor,turn
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    loop,_=engine
    author=FixedAuthor('均值是合计除以非缺失数量。')
    turn(loop,'解释均值的含义，不计算当前数据。',author,False)
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert build_view(answer,'turn')[0]['method_detail_status']=='not_applicable'
