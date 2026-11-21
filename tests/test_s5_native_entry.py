"""Native business admission across the actual model, domain and receipt boundary."""
from tests.support.publication_runtime import declare_review_original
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
    from data_agent.tools.data_io import _record_trust_workflow
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine
    loop.context.workspace.add('orders',pd.DataFrame({'amount':[10]*12}))
    loop.context.workspace.save_meta(loop.session_id)
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='orders',
        df=loop.context.workspace.get('orders'),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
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
    assert 'rewrite_answer' in before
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
    assert 'rewrite_answer' not in tools  # The execution round cannot combine a pure rewrite.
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
    assert not state.analysis_plan and not state.tool_receipts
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
    assert not loop.context.analysis_state.analysis_plan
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
    loop.context.workspace.add('orders', pd.DataFrame({'amount':[10] * 12}))
    loop.context.workspace.save_meta(loop.session_id)
    from data_agent.tools.data_io import _record_trust_workflow
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='orders',
        df=loop.context.workspace.get('orders'),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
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
    materials = [view['rewrite_material'] for view in transport.main_views if view.get('rewrite_material')]
    assert len(materials) == (2 if fault == 'diag12_upgrade' else 1)
    assert all(m['body'] == first['body'] and m['answer_id'] == first['answer_id'] for m in materials)
    expected = 2 if fault == 'split_calls' else 1
    assert sum(r['tool_name']=='describe_dataset' for r in state.tool_receipts) == expected
    from data_agent.agent.publication.facts import load_execution_plan
    receipts=[r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    assert len({r['step_id'] for r in receipts})==expected
    for receipt in receipts:
        registered=load_execution_plan(loop.context,receipt)
        assert any(step['step_id']==receipt['step_id'] and {d['id'] for d in step['required_deliveries']}==set(receipt['required_delivery_ids']) for step in registered['method_plan'])
    assert 1 <= len(state.analysis_plan['method_plan']) <= expected
    if fault == 'split_calls':
        from data_agent.session.task_manager import task_manager
        tasks = [t for t in task_manager.list_all() if t.get('analysis_plan_id') == state.analysis_plan['id']]
        assert len(tasks) == 2 and all(t['status'] == 'completed' for t in tasks)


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
    loop._get_system_prompt()
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    if fault == 'source': loop.context.workspace.add('orders',pd.DataFrame({'amount':[999]}))
    if fault == 'cancel': loop._interrupt_event.set()
    if fault == 'owner': frame = replace(frame,session_id='foreign')
    events = loop._invoke_tool(SimpleNamespace(name='describe_dataset',id='bad',arguments={'name':'orders','record_count':True,'sum_columns':['amount']}),0,frame)
    assert any(e['type']=='error' for e in events)
    assert not loop.context.analysis_state.analysis_plan
    assert not any(r.get('parent_request_id') for r in loop.context.analysis_state.answer_requirements)


@pytest.mark.parametrize('fault',['artifact','activation'])
def test_native_domain_transaction_rolls_back_after_artifact_failure(engine, monkeypatch, fault):
    from types import SimpleNamespace
    from copy import deepcopy
    from data_agent.agent.request_context import ensure_request_root, request_source_view
    from data_agent.agent.publication.turns import RequestFrame, admit_native_call
    from data_agent.tools.registry import registry
    from data_agent.tools.data_io import _record_trust_workflow
    import data_agent.tools.analysis_flow as plans
    loop, _ = engine
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='orders',
        df=loop.context.workspace.get('orders'),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    loop.messages = [{'role':'user','content':'计算记录数及amount合计','request_id':'original'}]
    loop._reset_turn_tracking(); loop._auto_save(); ensure_request_root(loop)
    loop._publication_request_source = request_source_view(loop)
    loop._get_system_prompt()
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    from data_agent.agent.publication.turns import bind_turn_owner
    from data_agent.tools.analysis_flow import start_analysis
    loop._active_request_frame=frame
    with bind_turn_owner(loop,frame):start_analysis(['orders'])
    loop._get_system_prompt()
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round())
    loop._active_request_frame=frame
    before = deepcopy(loop.context.analysis_state.__dict__)
    from data_agent.session.history import list_artifacts
    from data_agent.session.task_manager import task_manager
    artifacts_before=deepcopy(list_artifacts(loop.session_id))
    tasks_before={p.name:p.read_bytes() for p in task_manager.dir.glob('*.json')}
    fired = []
    def fail(*args, **kwargs):
        fired.append(fault)
        raise OSError('intentional original artifact failure')
    if fault=='artifact':monkeypatch.setattr(plans,'_write_analysis_artifact',fail)
    else:monkeypatch.setattr(task_manager,'activate_registered_step',fail)
    with pytest.raises(OSError) as raised:
        admit_native_call(loop,frame,SimpleNamespace(id='one',name='describe_dataset'),registry.get('describe_dataset'),
                          {'name':'orders','record_count':True,'sum_columns':['amount']})
    assert str(raised.value) == 'intentional original artifact failure'
    assert fired == [fault]
    state = loop.context.analysis_state
    assert state.answer_requirements == before['answer_requirements']
    assert state.requirement_revision == before['requirement_revision']
    assert state.analysis_plan == before['analysis_plan']
    assert list_artifacts(loop.session_id)==artifacts_before
    assert {p.name:p.read_bytes() for p in task_manager.dir.glob('*.json')}==tasks_before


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
    from data_agent.tools.data_io import _record_trust_workflow
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine
    loop.context.workspace.add('orders',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=30),
        'x':range(1,31),'amount':range(1,31)}))
    loop.context.workspace.save_meta(loop.session_id)
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='orders',
        df=loop.context.workspace.get('orders'),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    model=_NativeProductModel('计算当前原方法的完整结果','orders',tool,args,[])
    loop.client=model;loop.auxiliary_llm_client=model
    text='请列出当前会话可见数据；找不到 missing_orders 时只说明缺口。' if tool=='list_data' else '请实际计算当前orders的'+tool+'完整结果，保留方法边界。'
    declare_review_original(loop,original=text)
    result=list(loop.stream_turn(text)) if streaming else loop.run_turn_structured(text)
    state=loop.context.analysis_state
    assert state.accepted_answers, result
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(r['status']=='answered' for r in answer['requirement_outcomes']),answer
    receipt=next(r for r in state.tool_receipts if r['tool_name']==tool)
    assert receipt['required_delivery_ids']
    assert bool(receipt['step_id'])==(tool!='list_data')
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
    loop.context.workspace.remove('orders')
    for i in range(count):loop.context.workspace.add('visible_'+str(i),pd.DataFrame({'amount':[i]}))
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
    assert not loop.context.analysis_state.analysis_plan


@pytest.mark.parametrize('later_plan',[False,True])
def test_native_receipt_cannot_rewrite_original_selected_parameters(engine,later_plan):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.tools.data_io import _record_trust_workflow
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='orders',
        df=loop.context.workspace.get('orders'),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    model=_NativeProductModel('计算amount分布','orders','distribution_analysis',{'name':'orders','columns':'amount'},[])
    loop.client=model;loop.auxiliary_llm_client=model
    declare_review_original(loop,original='计算orders中amount的原分布。')
    loop.run_turn_structured('计算orders中amount的原分布。')
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='distribution_analysis')
    if later_plan:
        # A different current plan must not erase the immutable producing
        # plan's argument authority. Its registered original remains present.
        loop.context.analysis_state.analysis_plan=None
    receipt['arguments']['columns']='day'
    with pytest.raises(ContractError) as caught:resolve_native_products(session_id=loop.session_id,receipt_id=receipt['id'])[0]
    assert caught.value.code=='execution_parameter_binding'


def test_completed_requests_do_not_consume_future_execution_plan_capacity(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.tools.data_io import _record_trust_workflow
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='orders',
        df=loop.context.workspace.get('orders'),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    originals=[]
    for turn in range(13):
        model=_NativeProductModel('本次只核记录数','orders','describe_dataset',{'name':'orders','record_count':True},[])
        loop.client=model;loop.auxiliary_llm_client=model
        declare_review_original(loop,original=f'第{turn+1}个独立请求，请核orders当前记录数。')
        result=loop.run_turn_structured(f'第{turn+1}个独立请求，请核orders当前记录数。')
        state=loop.context.analysis_state
        assert len(state.accepted_answers)==turn+1,result
        answer=read_answer(loop.session_id,state.accepted_answers[-1])
        assert all(r['status']=='answered' for r in answer['requirement_outcomes']), (turn,answer)
        originals.append((state.accepted_answers[-1].copy(),answer))
    assert len([r for r in state.tool_receipts if r['tool_name']=='describe_dataset'])==13
    assert len(state.analysis_plan['method_plan'])<=12
    for ref,original in originals:assert read_answer(loop.session_id,ref)==original


def test_new_native_call_keeps_prior_failure_without_borrowing_its_step(engine,monkeypatch):
    from copy import deepcopy
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.tools import eda
    from data_agent.tools.data_io import _record_trust_workflow
    loop,_=engine
    state=loop.context.analysis_state
    _record_trust_workflow(session_id=loop.session_id,state=state,dataset='orders',
        df=loop.context.workspace.get('orders'),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    model=_NativeProductModel('计算分布','orders','distribution_analysis',{'name':'orders','columns':'amount'},[])
    loop.client=model;loop.auxiliary_llm_client=model
    with monkeypatch.context() as fault:
        fault.setattr(eda,'_distribution_columns',lambda *a,**kw:(_ for _ in ()).throw(ValueError('frozen original execution failure')))
        declare_review_original(loop,original='请计算orders的amount分布。')
        loop.run_turn_structured('请计算orders的amount分布。')
    first=state.analysis_plan['method_plan'][0]
    original=next(r for r in state.answer_requirements if r['id'] in first['requirement_ids'])
    deliveries=deepcopy(first['required_deliveries'])
    model=_NativeProductModel('独立核记录数','orders','describe_dataset',{'name':'orders','record_count':True},[])
    loop.client=model;loop.auxiliary_llm_client=model
    declare_review_original(loop,original='另一个独立请求：只核orders记录数。')
    result=loop.run_turn_structured('另一个独立请求：只核orders记录数。')
    receipt=next(r for r in state.tool_receipts if r['tool_name']=='describe_dataset')
    assert receipt['step_id']!=first['step_id'],(result,receipt,state.analysis_plan)
    assert receipt['requirement_ids']!=first['requirement_ids']
    assert not next(r for r in state.answer_requirements if r['id']==original['id']).get('necessary_deliveries')
    assert next(s for s in state.analysis_plan['method_plan'] if s['step_id']==first['step_id'])['required_deliveries']==deliveries
    assert any(s['step_id']==first['step_id'] for s in state.analysis_plan['method_plan'])
