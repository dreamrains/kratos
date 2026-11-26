from tests.support.source_units import external_source_write
"""Original intent through real tools, the original card and durable choices."""
from data_agent.agent.confirmation import runtime as confirmation_runtime
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
from data_agent.agent.publication import runtime as _publication_owner
import json
from copy import deepcopy

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import native_operation_request, native_tool_receipt, kernel_request_frame
from data_agent.agent.confirmation.models import UserConfirmationRequired
from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.request_requirements import load_confirmed_scope_requirements
from data_agent.session.history import load_canonical_history


def withdraw_original(loop,business,scope):
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.llm.client import ToolCall
    args={'scope':scope}
    authorize_existing_request(loop,permitted=('withdraw_current_analysis','ask_user_question'),
        proposed=[ToolCall('withdraw_original','withdraw_current_analysis',args)],
        business_scope={'decision':'allow',
        'businesses':[business],
        'sources':[{'source_ref':_source_name,'operations':['business_change','confirmation'],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in list(scope.get('datasets',[]))],
        'operations':['business_change','confirmation'],
        'parameter_limits':[],
        'files':[],
        'method_limits':[{'operation':'business_change','methods':['withdraw_current_analysis']},
                         {'operation':'confirmation','methods':['ask_user_question']}],
        'answer_refs':[],
        'output_limits':[]})
    return native_tool_receipt(loop,'registry','withdraw_current_analysis',args)


def scope_request(engine, *, results=None, route='direct',content='计算orders全表记录数；不按时间筛选。',bind_business=True):
    loop,cfg=engine
    # The engine's memory-only seed is insufficient for normal native plans.
    # Establish the actual source/cleaning/dataset contract through ingestion,
    # in a separate original preparation request, never by writing a contract.
    path=cfg.workspace_resolved/'inbox'/'scope-original.csv';path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(('day,amount\n'+''.join(f'2026-09-{i:02d},{10 if i<=6 else 20}\n' for i in range(1,13))).encode())
    native_operation_request(loop,'按scope-original.csv更新orders当前来源，保留旧版本。',['reload_data'])
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.llm.client import ToolCall
    import hashlib
    authorize_existing_request(loop,permitted='all',proposed=[ToolCall('source','reload_data',{'source':str(path),'name':'orders'})],files=[{'path':str(path),'sha256':'sha256:'+hashlib.sha256(path.read_bytes()).hexdigest()}])
    loaded,result=native_tool_receipt(loop,'registry','reload_data',{'source':str(path),'name':'orders'})
    assert loaded and result['status']=='loaded',result
    native_operation_request(loop,content,['start_analysis','ask_user_question'])
    if bind_business:
        receipt,data=native_tool_receipt(loop,'registry','start_analysis',{'datasets':['orders']})
        assert receipt and data['status']=='started'
    frame=kernel_request_frame(loop,['ask_user_question'])
    source=json.loads(frame.request_source_json)['message_ref']
    proposal={'results':results or [{'source_ref':source,'meaning':'orders全部记录的行数，不按时间筛选',
                                    'scope':{'datasets':['orders'],'quantity':'rows'}}],
              'explicit_limit_refs':[source]}
    for result in proposal['results']:result.setdefault('source_ref',source)
    from data_agent.tools.registry import registry
    args={'question':'这段问句不能自己生成必要范围','necessary_scope':json.dumps(proposal,ensure_ascii=False)}
    with pytest.raises(UserConfirmationRequired) as raised:
        native_tool_receipt(loop,route,'ask_user_question',args)
    frame=loop._active_request_frame
    return loop,cfg,frame,proposal,raised.value


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('prior_business',[False,True])
def test_current_root_scope_confirmation_does_not_grant_or_require_a_separate_business(engine,route,prior_business):
    from dataclasses import replace
    from data_agent.agent.local_analysis_permission import necessary_scope_binding
    from data_agent.agent.request_context import current_request_root
    from data_agent.agent.confirmation.runtime import confirmation_binding_is_current
    loop,_,frame,proposal,signal=scope_request(engine,route=route,bind_business=prior_business)
    prior=loop.context.analysis_state.active_business_requirement_id
    if prior_business:
        content=proposal['results'][0]['meaning']
        native_operation_request(loop,content,['ask_user_question'])
        frame=kernel_request_frame(loop,['ask_user_question'])
        source=json.loads(frame.request_source_json)['message_ref']
        proposal={'results':[dict(source_ref=source,meaning=content,scope={'datasets':['orders'],'quantity':'rows'})],
                  'explicit_limit_refs':[source]}
        signal.necessary_scope=json.dumps(proposal,ensure_ascii=False)
        from tests.support.execution_authorization import authorize_existing_request
        from data_agent.llm.client import ToolCall
        authorize_existing_request(loop,permitted=('ask_user_question','describe_dataset'),source_refs=['orders'],
            proposed=[ToolCall('root_scope','ask_user_question',{'question':signal.question,
                'necessary_scope':signal.necessary_scope})])
        with pytest.raises(UserConfirmationRequired) as raised:
            native_tool_receipt(loop,route,'ask_user_question',{'question':signal.question,
                'necessary_scope':signal.necessary_scope})
        signal=raised.value
        frame=loop._active_request_frame
    state=loop.context.analysis_state;root=current_request_root(state,loop.messages)
    assert not root.get('business_requirement_id') and root['id']!=prior
    before=deepcopy(state.answer_requirements);receipts=deepcopy(state.tool_receipts)
    active=confirmation_runtime.suspend_confirmation(loop,signal,turn_id='root_scope',frame=frame)
    record=confirmation_runtime.confirmation_service(loop).get(loop.session_id,active.confirmation_id)
    payload=record.resolution_params['necessary_scope']
    assert payload['requirement_id']==payload['business_requirement_id']==root['id']
    assert record.spec_version=='necessary_scope.v2'
    assert set(record.resolution_params['necessary_scope_binding']['objects'])=={'orders'}
    assert state.answer_requirements==before and state.tool_receipts==receipts
    assert state.active_business_requirement_id==prior
    assert not any(r.get('confirmed_necessary_scope') for r in effective(loop))
    denied=replace(loop.context.workspace_scope,phase='execution',allowed_datasets=frozenset())
    assert necessary_scope_binding(loop.context,denied,payload) is None
    wrong=deepcopy(payload);wrong['business_requirement_id']='another_root'
    assert necessary_scope_binding(loop.context,loop.context.workspace_scope,wrong) is None
    assert confirmation_binding_is_current(record,context=loop.context,scope=loop.context.workspace_scope)
    answer(loop,active,'confirm_scope')
    projected=next(r for r in effective(loop) if r['id']==root['id'])
    assert [d['scope'] for d in projected['necessary_deliveries']]==[{'datasets':['orders'],'quantity':'rows'}]
    # The real current C14 scope, rather than this business choice, owns reads.
    assert necessary_scope_binding(loop.context,denied,payload) is None
    rid,result=native_tool_receipt(loop,route,'describe_dataset',{'name':'orders','record_count':True})
    assert rid and result['shape']['rows']==12,result
    assert root['business_requirement_id']==root['id'] and state.active_business_requirement_id==root['id']
    assert prior is None or prior!=root['id']
    assert not any(r['tool_name']=='start_analysis' for r in state.tool_receipts[len(receipts):])
    native_operation_request(loop,'New independent original; do not borrow a previous card.',['ask_user_question'])
    assert not confirmation_binding_is_current(record,context=loop.context,scope=loop.context.workspace_scope)


def effective(loop):
    return load_confirmed_scope_requirements(loop.context.analysis_state,load_canonical_history(loop.session_id))


def answer(loop,active,value):
    service=confirmation_runtime.confirmation_service(loop)
    return service.respond(session_id=loop.session_id,confirmation_id=active.confirmation_id,
        expected_version=active.version,idempotency_key='scope_'+value,answer=value)


@pytest.mark.parametrize('route',['direct','registry'])
def test_original_scope_proposal_needs_real_choice_and_is_reused_once(engine,route):
    loop,_,frame,proposal,signal=scope_request(engine,route=route)
    before=deepcopy(loop.context.analysis_state.answer_requirements)
    active=confirmation_runtime.suspend_confirmation(loop, signal,turn_id='first_scope',frame=frame)
    assert loop.context.analysis_state.answer_requirements==before
    assert not any(r.get('confirmed_necessary_scope') for r in effective(loop))
    weak=UserConfirmationRequired('需要近7日还是近30日？',[{'label':'近7日','value':'7'},{'label':'近30日','value':'30'}],confirmation_type='time_window')
    ordinary=confirmation_runtime.suspend_confirmation(loop, weak,turn_id='before_answer',frame=frame)
    ordinary_record=answer(loop,ordinary,'7')
    assert ordinary_record.resolution_action=='record_confirmation_answer'
    assert not any(r.get('confirmed_necessary_scope') for r in effective(loop))
    record=answer(loop,active,'confirm_scope')
    current=next(r for r in effective(loop) if r['id']==record.resolution_params['necessary_scope']['requirement_id'])
    assert current['confirmed_necessary_scope']['confirmation_id']==record.confirmation_id
    assert len(current['necessary_deliveries'])==1 and current['necessary_deliveries'][0]['scope']==proposal['results'][0]['scope']
    assert isinstance(confirmation_runtime.suspend_confirmation(loop, weak,turn_id='after_answer',frame=frame),str)
    assert isinstance(confirmation_runtime.suspend_confirmation(loop, signal,turn_id='repeat_scope',frame=frame),str)
    proposal['results'][0]['meaning']='同一原范围换一种显示措辞，仍计算当前来源全表记录数'
    signal.necessary_scope=json.dumps(proposal)
    assert isinstance(confirmation_runtime.suspend_confirmation(loop, signal,turn_id='reworded_scope',frame=frame),str)
    assert len(confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records())==2
    assert loop.context.analysis_state.answer_requirements==before


@pytest.mark.parametrize('choice',['revise_scope','arbitrary prose','skip','cancel'])
def test_scope_decline_skip_cancel_and_prose_never_grant_closed_scope(engine,choice):
    loop,_,frame,_,signal=scope_request(engine)
    active=confirmation_runtime.suspend_confirmation(loop, signal,turn_id='scope',frame=frame)
    service=confirmation_runtime.confirmation_service(loop)
    if choice in {'skip','cancel'}:
        getattr(service,choice)(loop.session_id,active.confirmation_id,active.version,'scope_'+choice)
    else:answer(loop,active,choice)
    assert not any(r.get('confirmed_necessary_scope') or r.get('necessary_deliveries') for r in effective(loop))


@pytest.mark.parametrize('fault',['missing_dataset','foreign_dataset','unknown_ref','tool_plan','producer_output','invalid_json'])
def test_invalid_scope_is_rejected_before_any_card_or_state_write(engine,fault):
    loop,_,frame,proposal,signal=scope_request(engine)
    before=deepcopy(loop.context.analysis_state.answer_requirements)
    if fault=='missing_dataset':proposal['results'][0]['scope']={'quantity':'rows'}
    if fault=='foreign_dataset':proposal['results'][0]['scope']['datasets']=['private']
    if fault=='unknown_ref':proposal['results'][0]['source_ref']='not_an_offered_source'
    if fault=='tool_plan':proposal['results'][0]['scope']['operation']={'action':'run_python','arguments':{}}
    if fault=='producer_output':proposal['results'][0]['scope']['parameters']={'forecast_output':'forecast'}
    signal.necessary_scope='{' if fault=='invalid_json' else json.dumps(proposal)
    with pytest.raises(ContractError) as rejected:
        confirmation_runtime.suspend_confirmation(loop, signal,turn_id='invalid_scope',frame=frame)
    assert rejected.value.fault_scope=='call' and rejected.value.recoverability=='correct_proposal'
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()
    assert loop.context.analysis_state.answer_requirements==before


def test_pending_scope_versions_and_new_request_ownership_cannot_be_bypassed(engine):
    from data_agent.agent.confirmation.service import ConfirmationVersionConflict
    from data_agent.agent.confirmation.runtime import confirmation_binding_is_current
    loop,_,frame,_,signal=scope_request(engine)
    active=confirmation_runtime.suspend_confirmation(loop, signal,turn_id='scope',frame=frame)
    service=confirmation_runtime.confirmation_service(loop);record=service._store(loop.session_id).load_records()[active.confirmation_id]
    with pytest.raises(ConfirmationVersionConflict):
        service.respond(session_id=loop.session_id,confirmation_id=active.confirmation_id,
            expected_version=active.version-1,idempotency_key='bad_version',answer='confirm_scope')
    assert confirmation_binding_is_current(record,context=loop.context,scope=loop.context.workspace_scope)
    native_operation_request(loop,'新业务只分析orders金额，不沿用旧计数范围。',['start_analysis'])
    assert not confirmation_binding_is_current(record,context=loop.context,scope=loop.context.workspace_scope)
    assert not any(r.get('confirmed_necessary_scope') for r in effective(loop))


@pytest.mark.parametrize('units',[False,True])
def test_confirmed_scope_is_derived_again_after_cold_load_and_preserves_metric_sibling(engine,units):
    from data_agent.agent.analysis_state import load_analysis_state
    scopes=[{'meaning':'金额和成本各自求和','scope':{'datasets':['orders'],'metrics':['amount','cost'],'quantity':'sum'}}]
    if units:scopes[0]['scope']['parameters']={'source_unit_columns':{'amount':'currency','cost':'currency'}}
    loop,cfg,frame,_,signal=scope_request(engine,results=scopes)
    active=confirmation_runtime.suspend_confirmation(loop, signal,turn_id='scope',frame=frame);record=answer(loop,active,'confirm_scope')
    raw=deepcopy(loop.context.analysis_state.answer_requirements)
    native_operation_request(loop,'撤回amount求和，保留cost。',['withdraw_current_analysis'])
    receipt,result=withdraw_original(loop,record.resolution_params['necessary_scope']['business_requirement_id'],
        {'datasets':['orders'],'metrics':['amount'],'quantity':'sum'})
    assert receipt and result['status']=='withdrawn'
    original=next(r for r in effective(loop) if r['id']==record.resolution_params['necessary_scope']['requirement_id'])
    assert [d['scope']['metrics'] for d in original['necessary_deliveries']]==[['cost']]
    if units:assert original['necessary_deliveries'][0]['scope']['parameters']['source_unit_columns']=={'cost':'currency'}
    cold=load_analysis_state(loop.session_id)
    restored=load_confirmed_scope_requirements(cold,load_canonical_history(loop.session_id))
    assert next(r for r in restored if r['id']==original['id'])['necessary_deliveries']==original['necessary_deliveries']
    assert all(not r.get('confirmed_necessary_scope') for r in cold.answer_requirements)
    # The durable authorization remains the original user choice, not a cached
    # requirement flag or a second mutable ledger.
    assert record.response=='confirm_scope' and not any(r.get('confirmed_necessary_scope') for r in raw)


def test_real_same_business_source_replacement_rebinds_original_confirmed_scope(engine):
    loop,_,frame,_,signal=scope_request(engine)
    active=confirmation_runtime.suspend_confirmation(loop, signal,turn_id='scope',frame=frame);record=answer(loop,active,'confirm_scope')
    from tests.support.source_units import external_source_write
    from contextvars import Context
    external_source_write(loop,'revised',pd.DataFrame({'amount':[8,9]}))
    # A verified independent persisted input, rather than an ungranted write
    # through the old request's read facade, supplies the next C14 source view.
    loop._restore_workspace()
    native_operation_request(loop,'原任务改用revised，保持原必要结果。',['replace_current_analysis_source'])
    receipt,result=native_tool_receipt(loop,'registry','replace_current_analysis_source',{'data':'orders','replacement':'revised'})
    assert receipt and result['status']=='source_replaced'
    original=next(r for r in effective(loop) if r['id']==record.resolution_params['necessary_scope']['requirement_id'])
    assert original['necessary_deliveries'][0]['scope']=={'datasets':['revised'],'quantity':'rows'}
    assert set(original['source_data_identities'])=={'revised'}
    assert original['confirmed_necessary_scope']['confirmation_id']==record.confirmation_id


def test_cached_scope_without_original_confirmation_cannot_authorize(engine):
    loop,_,frame,_,signal=scope_request(engine)
    root=next(r for r in loop.context.analysis_state.answer_requirements if r.get('source_message_ref')==frame.request_id)
    root['confirmed_necessary_scope']={'results':[{'scope':{'datasets':['orders'],'quantity':'rows'}}]}
    root['necessary_deliveries']=[{'id':'cached','kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}}]
    assert not any(r.get('confirmed_necessary_scope') or r.get('necessary_deliveries') for r in effective(loop))
    weak=UserConfirmationRequired('选择哪个时间窗口？',[{'label':'7日','value':'7'},{'label':'30日','value':'30'}],confirmation_type='time_window')
    ordinary=confirmation_runtime.suspend_confirmation(loop, weak,turn_id='cached_scope')
    record=answer(loop,ordinary,'7')
    assert record.resolution_action=='record_confirmation_answer'
    assert not any(r.get('confirmed_necessary_scope') or r.get('necessary_deliveries') for r in effective(loop))


@pytest.mark.parametrize('change',['source_version','read_permission'])
def test_scope_card_cannot_authorize_after_relevant_identity_changes(engine,change):
    from dataclasses import replace
    from data_agent.agent.confirmation.runtime import confirmation_binding_is_current
    loop,_,frame,_,signal=scope_request(engine)
    active=confirmation_runtime.suspend_confirmation(loop, signal,turn_id='scope',frame=frame)
    record=confirmation_runtime.confirmation_service(loop).get(loop.session_id,active.confirmation_id)
    scope=loop.context.workspace_scope
    if change=='source_version':external_source_write(loop,'orders',pd.DataFrame({'amount':[999]}),restore=True)
    else:scope=replace(scope,phase='execution',allowed_datasets=frozenset())
    assert not confirmation_binding_is_current(record,context=loop.context,scope=scope)
    assert not any(r.get('confirmed_necessary_scope') for r in effective(loop))


def test_confirmed_result_cannot_borrow_same_source_product_from_other_business(engine):
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.deliveries import project_deliveries
    from data_agent.llm.client import ToolCall
    loop,_,frame,_,signal=scope_request(engine)
    active=confirmation_runtime.suspend_confirmation(loop, signal,turn_id='scope',frame=frame);record=answer(loop,active,'confirm_scope')
    start={'datasets':['orders']}
    profile_args={'name':'orders'}
    measure={'name':'orders','record_count':True}
    actions = [ToolCall('owner_start', 'start_analysis', start), ToolCall('owner_profile', 'quick_profile', profile_args),
               ToolCall('owner_measure', 'describe_dataset', measure)]
    native_operation_request(loop,'另建业务计算orders记录数，原任务不执行。',[call.name for call in actions], proposed=actions)
    rid,started=native_tool_receipt(loop,'registry','start_analysis',start)
    assert rid and started['status']=='started'
    kernel_request_frame(loop,['quick_profile','describe_dataset'],proposed=actions[1:])
    profiled,profile=native_tool_receipt(loop,'registry','quick_profile',profile_args)
    assert profiled,profile
    rid,actual=native_tool_receipt(loop,'registry','describe_dataset',measure)
    assert rid,actual
    claims,artifacts,gaps,_,effects=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={rid})
    original=next(r for r in effective(loop) if r['id']==record.resolution_params['necessary_scope']['requirement_id'])
    _,projection=project_deliveries([original],claims,artifacts,effects=effects,product_gaps=gaps,state=loop.context.analysis_state)
    assert any(c['value']==12 for c in claims if c['target'].get('statistic')=='rows')
    assert all(not p['claim_ids'] and p['gap'] for p in projection.values())


@pytest.mark.parametrize('selection',['whole_rows','amount_sum'])
def test_original_scope_choice_confirms_only_selected_complete_alternative(engine,selection):
    loop,_,frame,proposal,signal=scope_request(engine,content='计算orders的全表行数或amount总和，由我选择；不要额外分析。')
    source=proposal['results'][0]['source_ref']
    scopes={'whole_rows':{'datasets':['orders'],'quantity':'rows'},
            'amount_sum':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}
    signal.necessary_scope=json.dumps({'choices':[{'value':value,'label':value,
        'results':[{'source_ref':source,'meaning':('全表行数' if value=='whole_rows' else 'amount总和'),'scope':scope}],
        'explicit_limit_refs':[source]} for value,scope in scopes.items()]})
    active=confirmation_runtime.suspend_confirmation(loop, signal,turn_id='choose_original_scope',frame=frame)
    assert not any(r.get('confirmed_necessary_scope') for r in effective(loop))
    assert {o['value'] for o in active.options}=={'whole_rows','amount_sum','revise_scope'}
    record=answer(loop,active,selection)
    approved=next(r for r in effective(loop) if r.get('confirmed_necessary_scope'))
    assert [d['scope'] for d in approved['necessary_deliveries']]==[scopes[selection]]
    assert len(confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records())==1
    assert record.response==selection


def test_noncanonical_scope_choice_value_is_rejected_before_card(engine):
    loop,_,frame,proposal,signal=scope_request(engine)
    signal.necessary_scope=json.dumps({'choices':[dict(value=' whole_rows ',label='全表行数',**proposal)]})
    with pytest.raises(ContractError) as rejected:
        confirmation_runtime.suspend_confirmation(loop, signal,turn_id='invalid_choice_value',frame=frame)
    assert rejected.value.code=='necessary_scope_choices' and rejected.value.recoverability=='correct_proposal'
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()


@pytest.mark.parametrize('selections',[['whole_rows'],['amount_sum'],['whole_rows','amount_sum'],
                                       ['whole_rows','revise_scope'],['arbitrary prose']])
def test_original_multiselect_scope_uses_only_exact_confirmed_combination(engine,selections):
    loop,_,frame,proposal,signal=scope_request(engine,content='从orders的全表行数和amount总和中选择所需结果，可多选。')
    source=proposal['results'][0]['source_ref']
    scopes={'whole_rows':{'datasets':['orders'],'quantity':'rows'},
            'amount_sum':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}
    signal.necessary_scope=json.dumps({'multi_select':True,'choices':[{'value':v,'label':v,
        'results':[{'source_ref':source,'meaning':v,'scope':s}],'explicit_limit_refs':[]}
        for v,s in scopes.items()]})
    active=confirmation_runtime.suspend_confirmation(loop, signal,turn_id='choose_several',frame=frame)
    record=confirmation_runtime.confirmation_service(loop).respond(session_id=loop.session_id,confirmation_id=active.confirmation_id,
        expected_version=active.version,idempotency_key='exact_combination',answer=selections)
    approved=[r for r in effective(loop) if r.get('confirmed_necessary_scope')]
    if set(selections).issubset(scopes):
        assert len(approved)==1
        assert {json.dumps(d['scope'],sort_keys=True) for d in approved[0]['necessary_deliveries']}=={
            json.dumps(scopes[v],sort_keys=True) for v in selections}
    else:assert not approved
    assert record.response==selections


def test_ordinary_answer_does_not_expand_the_approved_necessary_scope(engine):
    loop,_,frame,_,signal=scope_request(engine)
    active=confirmation_runtime.suspend_confirmation(loop, signal,turn_id='scope',frame=frame);answer(loop,active,'confirm_scope')
    extra=UserConfirmationRequired('净收益是否还必须计算券成本？',
        [{'label':'必须','value':'include'},{'label':'不需要','value':'exclude'}],confirmation_type='metric_scope')
    ordinary=confirmation_runtime.suspend_confirmation(loop, extra,turn_id='ordinary_extra',frame=frame)
    record=answer(loop,ordinary,'include')
    assert record.resolution_action=='record_confirmation_answer'
    assert len(confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records())==2
    assert all(d['scope']=={'datasets':['orders'],'quantity':'rows'} for r in effective(loop) for d in r.get('necessary_deliveries',[]))


def test_durable_scope_reaches_real_host_snapshot_and_rejects_duplicate_need_identity(engine):
    from data_agent.agent.request_requirements import validate_confirmed_necessary_scope
    loop,_,frame,_,signal=scope_request(engine)
    active=confirmation_runtime.suspend_confirmation(loop, signal,turn_id='scope_snapshot',frame=frame)
    record=answer(loop,active,'confirm_scope')
    snapshot=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict()
    current=next(r for r in snapshot['requirements'] if r['id']==record.resolution_params['necessary_scope']['requirement_id'])
    confirmed=current['necessary_scope']
    assert confirmed['confirmation_id']==record.confirmation_id
    assert confirmed['scope_changes']==[]
    assert confirmed['results'][0]['owner_requirement_id']==current['id']
    assert confirmed['results'][0]['current_confirmation_id']==record.confirmation_id
    assert confirmed['results'][0]['source']['original_text']==current['source_request']
    corrupted=deepcopy(confirmed)
    corrupted['results'].append(deepcopy(corrupted['results'][0]))
    with pytest.raises(ContractError) as rejected:
        validate_confirmed_necessary_scope(corrupted)
    assert rejected.value.code=='necessary_scope_shape'
    assert all(not r.get('confirmed_necessary_scope') for r in loop.context.analysis_state.answer_requirements)


def test_old_scope_record_cannot_gain_new_protocol_authority(engine):
    from dataclasses import replace
    from data_agent.agent.request_requirements import confirmed_scope_requirements
    loop,_,frame,_,signal=scope_request(engine)
    active=confirmation_runtime.suspend_confirmation(loop, signal,turn_id='new_scope',frame=frame)
    record=answer(loop,active,'confirm_scope')
    before=deepcopy(effective(loop))
    with pytest.raises(ContractError) as rejected:
        confirmed_scope_requirements(loop.context.analysis_state,load_canonical_history(loop.session_id),
            [replace(record,spec_version='necessary_scope.v1')])
    assert rejected.value.code=='necessary_scope_protocol'
    assert effective(loop)==before
    assert confirmation_runtime.confirmation_service(loop).get(loop.session_id,record.confirmation_id)==record


def two_source_scope_request(engine, *, prior_b=False):
    loop,cfg=engine
    for name,values in [('A',[1,2]),('B',[5,6,7])]:
        path=cfg.workspace_resolved/'inbox'/(name+'.csv');path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text('amount\n'+''.join(str(v)+'\n' for v in values),encoding='utf-8')
        native_operation_request(loop,'载入原文件为'+name+'。',['load_data'])
        from tests.support.execution_authorization import authorize_existing_request
        from data_agent.llm.client import ToolCall
        import hashlib
        authorize_existing_request(loop,permitted='all',proposed=[ToolCall('source','load_data',{'source':str(path),'name':name})],files=[{'path':str(path),'sha256':'sha256:'+hashlib.sha256(path.read_bytes()).hexdigest()}])
        receipt,result=native_tool_receipt(loop,'registry','load_data',{'source':str(path),'name':name})
        assert receipt and result['status']=='loaded',result
    native_operation_request(loop,'本业务先保留B行数。' if prior_b else '本次从A或B的全表记录数中选择一个，不追加其他分析。',
        ['start_analysis','ask_user_question'])
    receipt,result=native_tool_receipt(loop,'registry','start_analysis',{'datasets':['A','B']})
    assert receipt and result['status']=='started'
    def card(proposal,frame,turn):
        from data_agent.tools.registry import registry
        with pytest.raises(UserConfirmationRequired) as raised:
            native_tool_receipt(loop,'registry','ask_user_question',{'question':'请选择本次完整必要范围',
                'necessary_scope':json.dumps(proposal,ensure_ascii=False)})
        frame=loop._active_request_frame
        return confirmation_runtime.suspend_confirmation(loop, raised.value,turn_id=turn,frame=frame)
    previous=None
    if prior_b:
        frame=kernel_request_frame(loop,['ask_user_question'])
        source=json.loads(frame.request_source_json)['message_ref']
        previous=answer(loop,card({'results':[{'source_ref':source,'meaning':'B的全表记录数',
            'scope':{'datasets':['B'],'quantity':'rows'}}],'explicit_limit_refs':[source]},frame,'prior_B'),'confirm_scope')
        native_operation_request(loop,'继续本业务，本次从A或B的全表记录数中选择一个，原义务不自动撤回。',
            ['continue_analysis','ask_user_question'])
        receipt,result=native_tool_receipt(loop,'registry','continue_analysis',{'task_id':previous.resolution_params['necessary_scope']['business_requirement_id']})
        assert receipt and result['status']=='continued'
    frame=kernel_request_frame(loop,['ask_user_question'])
    source=json.loads(frame.request_source_json)['message_ref']
    proposal={'choices':[{'value':name.lower(),'label':name+'全表记录数',
        'results':[{'source_ref':source,'meaning':name+'的全表记录数','scope':{'datasets':[name],'quantity':'rows'}}],
        'explicit_limit_refs':[source]} for name in ('A','B')]}
    return loop,cfg,frame,card(proposal,frame,'two_sources'),previous


@pytest.mark.parametrize('changed',['A','B'])
@pytest.mark.parametrize('fault',['version','permission'])
def test_resolved_choice_keeps_only_selected_source_applicability_without_rewriting_original(engine,changed,fault):
    from dataclasses import replace
    from data_agent.agent.confirmation.runtime import confirmation_binding_is_current
    loop,_,_,active,_=two_source_scope_request(engine)
    record=answer(loop,active,'a')
    original=json.dumps(record.to_dict(),ensure_ascii=False,sort_keys=True)
    assert set(record.resolution_params['necessary_scope_binding']['objects'])=={'A','B'}
    scope=loop.context.workspace_scope
    if fault=='version':
        external_source_write(loop,changed,pd.DataFrame({'amount':[20,30,40,50]}),restore=True)
        loop.context.workspace.persist_dataset(loop.session_id,changed)
        loop.context.workspace.save_meta(loop.session_id)
    else:
        scope=replace(scope,phase='execution',allowed_datasets=frozenset({'A','B'}-{changed}))
    assert confirmation_binding_is_current(record,context=loop.context,scope=scope)==(changed=='B')
    approved=next(r for r in effective(loop) if r['id']==record.resolution_params['necessary_scope']['requirement_id'])
    assert [d['scope'] for d in approved['necessary_deliveries']]==[{'datasets':['A'],'quantity':'rows'}]
    assert set(approved['source_data_identities'])=={'A'}
    stored=confirmation_runtime.confirmation_service(loop).get(loop.session_id,record.confirmation_id)
    assert stored.data_version==record.data_version
    assert json.dumps(stored.to_dict(),ensure_ascii=False,sort_keys=True)==original


@pytest.mark.parametrize('fault',['version','permission'])
def test_pending_choices_keep_all_dependencies_and_a_cached_resolved_flag_does_not_select_a_source(engine,fault):
    from dataclasses import replace
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.agent.confirmation.runtime import confirmation_binding_is_current
    loop,_,_,active,_=two_source_scope_request(engine)
    record=confirmation_runtime.confirmation_service(loop).get(loop.session_id,active.confirmation_id)
    scope=loop.context.workspace_scope
    if fault=='version':
        external_source_write(loop,'B',pd.DataFrame({'amount':[99]}),restore=True)
        loop.context.workspace.persist_dataset(loop.session_id,'B')
        loop.context.workspace.save_meta(loop.session_id)
    else:scope=replace(scope,phase='execution',allowed_datasets=frozenset({'A'}))
    assert not confirmation_binding_is_current(record,context=loop.context,scope=scope)
    forged=replace(record,status=ConfirmationStatus.RESOLVED,response='a',response_id='not-a-durable-response')
    assert not confirmation_binding_is_current(forged,context=loop.context,scope=scope)
    assert confirmation_runtime.confirmation_service(loop).get(loop.session_id,record.confirmation_id)==record
    assert not any(r.get('confirmed_necessary_scope') for r in effective(loop))


def test_withdrawing_other_existing_scope_keeps_exact_selected_source_choice(engine):
    from data_agent.agent.confirmation.runtime import confirmation_binding_is_current
    loop,_,_,active,prior=two_source_scope_request(engine,prior_b=True)
    selected=answer(loop,active,'a')
    original=json.dumps(selected.to_dict(),ensure_ascii=False,sort_keys=True)
    native_operation_request(loop,'只撤回B的原行数义务，A的已选范围保持。',['withdraw_current_analysis'])
    receipt,result=withdraw_original(loop,prior.resolution_params['necessary_scope']['business_requirement_id'],
        {'datasets':['B'],'quantity':'rows'})
    assert receipt and result['status']=='withdrawn',result
    native_operation_request(loop,'继续同一业务，复用仍有效的A选择，不新增必要结果。',['continue_analysis'])
    receipt,result=native_tool_receipt(loop,'registry','continue_analysis',{'task_id':selected.resolution_params['necessary_scope']['business_requirement_id']})
    assert receipt and result['status']=='continued'
    assert confirmation_binding_is_current(selected,context=loop.context,scope=loop.context.workspace_scope)
    projected=effective(loop)
    current=next(r for r in projected if r['id']==selected.resolution_params['necessary_scope']['requirement_id'])
    old=next(r for r in projected if r['id']==prior.resolution_params['necessary_scope']['requirement_id'])
    assert [d['scope'] for d in current['necessary_deliveries']]==[{'datasets':['A'],'quantity':'rows'}]
    assert not old['necessary_deliveries']
    assert json.dumps(confirmation_runtime.confirmation_service(loop).get(loop.session_id,selected.confirmation_id).to_dict(),
        ensure_ascii=False,sort_keys=True)==original


def test_omitted_dataset_consultation_choice_is_durable_without_data_execution_grant(engine):
    """One real store choice: pending deps remain, selected consult grants no data."""
    from dataclasses import replace
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.confirmation.runtime import confirmation_binding_is_current
    from data_agent.agent.request_context import current_request_root
    from data_agent.agent.local_analysis_permission import necessary_scope_binding
    from data_agent.web.agent_manager import AgentManager
    loop, cfg, frame, proposal, signal = scope_request(
        engine, bind_business=False,
        content='先确认主任务：计算orders的amount合计，或者只讨论方法且不执行数据计算。')
    source = proposal['results'][0]['source_ref']
    signal.necessary_scope = json.dumps({'choices': [
        {'value': 'sum', 'label': '计算amount合计',
         'results': [{'source_ref': source, 'meaning': '计算orders的amount合计',
                      'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}}],
         'explicit_limit_refs': [source]},
        {'value': 'consult', 'label': '只讨论方法',
         'results': [{'source_ref': source, 'meaning': '只讨论方法，不执行数据计算', 'scope': {}}],
         'explicit_limit_refs': [source]},
    ]}, ensure_ascii=False)
    state = loop.context.analysis_state
    root = current_request_root(state, loop.messages)
    assert root and not root.get('business_requirement_id')
    original_requirements = deepcopy(state.answer_requirements)
    original_receipts = deepcopy(state.tool_receipts)
    active = confirmation_runtime.suspend_confirmation(loop, signal, turn_id='consult_scope', frame=frame)
    service = confirmation_runtime.confirmation_service(loop)
    pending = service.get(loop.session_id, active.confirmation_id)
    frozen = deepcopy(pending.to_dict())
    assert pending.resolution_params['necessary_scope']['choices'][1]['results'][0]['scope'] == {}
    assert set(pending.resolution_params['necessary_scope_binding']['objects']) == {'orders'}
    assert {o['value'] for o in active.options} == {'sum', 'consult', 'revise_scope'}
    assert confirmation_binding_is_current(pending, context=loop.context, scope=loop.context.workspace_scope)
    assert not any(r.get('confirmed_necessary_scope') for r in effective(loop))
    # Pending means all offered source dependencies still matter: the empty
    # alternative cannot bypass the original sum alternative's permission.
    denied = replace(loop.context.workspace_scope, phase='execution', allowed_datasets=frozenset())
    assert necessary_scope_binding(loop.context, denied, pending.resolution_params['necessary_scope']) is None
    assert not confirmation_binding_is_current(pending, context=loop.context, scope=denied)
    record = answer(loop, active, 'consult')
    assert record.response == 'consult' and record.response_id
    assert record.resolution_params['necessary_scope_binding'] == pending.resolution_params['necessary_scope_binding']
    assert confirmation_binding_is_current(record, context=loop.context, scope=loop.context.workspace_scope)
    # An empty selected dependency set cannot bypass durable source/payload
    # identity. These are local record copies, never rewrites of the store.
    frozen_resolved = deepcopy(record.to_dict())
    for fault in ('foreign_owner', 'proposal_digest'):
        forged_params = deepcopy(record.to_dict()['resolution_params'])
        if fault == 'foreign_owner':
            forged_params['necessary_scope']['business_requirement_id'] = 'foreign-business'
        else:
            forged_params['necessary_scope_binding']['proposal_sha256'] = 'sha256:' + '0' * 64
        forged = replace(record, resolution_params=forged_params)
        assert not confirmation_binding_is_current(forged, context=loop.context, scope=loop.context.workspace_scope)
        assert record.to_dict() == frozen_resolved
        assert service.get(loop.session_id, record.confirmation_id).to_dict() == frozen_resolved
    approved = next(r for r in effective(loop) if r['id'] == root['id'])
    assert [r['scope'] for r in approved['confirmed_necessary_scope']['results']] == [{}]
    assert approved['necessary_deliveries'] == [] and approved['source_data_identities'] == {}
    assert not approved.get('business_requirement_id')
    assert state.answer_requirements == original_requirements
    assert state.tool_receipts == original_receipts
    # A selected explanation scope never becomes a selected business or grants
    # permission for an original real numerical producer.
    numeric = {'name': 'orders', 'date_col': 'day', 'metrics': 'amount',
               'period_a': '2026-09-01~2026-09-06', 'period_b': '2026-09-07~2026-09-12'}
    receipt, rejected = native_tool_receipt(loop, 'registry', 'compare_periods', numeric)
    assert not receipt and rejected['error_type'] == 'execution_not_authorized'
    assert state.tool_receipts == original_receipts
    loop._auto_save()
    manager = AgentManager(client_factory=lambda **kw: object(), auxiliary_client_factory=lambda: object())
    from contextvars import Context
    def inspect_cold():
        cold = manager.get_or_create(loop.session_id)
        assert cold is not loop and cold.context.analysis_state is not state
        with use_agent_context(cold.context):
            restored = confirmation_runtime.confirmation_service(cold).get(cold.session_id, record.confirmation_id)
            assert restored.to_dict() == frozen_resolved and record.to_dict() == frozen_resolved
            assert confirmation_binding_is_current(restored, context=cold.context, scope=cold.context.workspace_scope)
            projected = next(r for r in effective(cold) if r['id'] == root['id'])
            assert [r['scope'] for r in projected['confirmed_necessary_scope']['results']] == [{}]
            assert projected['necessary_deliveries'] == [] and projected['source_data_identities'] == {}
            assert not projected.get('business_requirement_id')
            # Cold restoration above is read-only; a numerical attempt below owns
            # a real new canonical occurrence of the selected consultation meaning.
            # It must reach the actual business-binding guard, not borrow an old turn.
            native_operation_request(cold,
                projected['confirmed_necessary_scope']['results'][0]['meaning'],
                ['compare_periods'])
            new_root = current_request_root(cold.context.analysis_state, cold.messages)
            assert new_root['id'] != root['id'] and not new_root.get('business_requirement_id')
            from tests.support.execution_authorization import authorize_existing_request
            from data_agent.llm.client import ToolCall
            author=authorize_existing_request(cold,permitted='none',
                proposed=[ToolCall('consultation_attempt','compare_periods',numeric)])
            assert len(author.requests)==1
            receipt, rejected = native_tool_receipt(cold, 'registry', 'compare_periods', numeric)
            assert not receipt and rejected['error_type'] == 'execution_not_authorized'
            assert cold.context.analysis_state.tool_receipts == original_receipts
    Context().run(inspect_cold)
    assert pending.to_dict() == frozen
    assert not any(r.get('confirmed_necessary_scope') for r in state.answer_requirements)

def test_scope_schema_diagnostic_reaches_real_type_paths_and_keeps_root_ambiguity(engine,monkeypatch):
    """Seven malformed shapes through the real adapter; no fabricated ValidationError."""
    from jsonschema import Draft202012Validator
    from data_agent.agent.analysis_state import _state_path
    from data_agent.agent.confirmation.runtime import build_necessary_scope_candidate
    from data_agent.agent.delivery_contracts import validate_business_scope
    from data_agent.agent.request_requirements import necessary_scope_schema
    from tests.test_necessary_scope_amendment import _ORIGINAL, _CHANGE, _offer

    marker='private_scope_value_not_for_error_body'
    loop,_,frame,proposal,_=scope_request(engine,content=_ORIGINAL)
    # This is the documented minimal object with an actual current dataset.
    # It proves the existing grammar, not completion, authorization or a new card.
    minimal=deepcopy(proposal)
    minimal['results'][0]['scope']={'datasets':['orders']}
    assert not list(Draft202012Validator(necessary_scope_schema()).iter_errors(minimal))
    assert validate_business_scope(minimal['results'][0]['scope'])=={'datasets':['orders']}

    fixed=deepcopy(proposal);fixed['results'][0]['scope']=marker
    choice={'choices':[dict(deepcopy(proposal),value='whole_rows',label='全表记录数')]}
    choice['choices'][0]['results'][0]['scope']=marker
    replacement=deepcopy(proposal)
    # Deliberately only a structural reference: schema must reject the scope
    # before replacement identity resolution. The existing replacement cases
    # own the real prior-confirmation positive and identity guards.
    replacement['results'][0]['replaces']={'confirmation_id':'schema_only_not_an_authorization','scope':marker}
    ambiguous=deepcopy(proposal)
    ambiguous['choices']=[dict(deepcopy(proposal),value='whole_rows',label='全表记录数')]
    cases=[
        ('fixed',fixed,['results',0,'scope'],'necessary_scope_proposal',True),
        ('choices',choice,['choices',0,'results',0,'scope'],'necessary_scope_proposal',True),
        ('replaces',replacement,['results',0,'replaces','scope'],'necessary_scope_proposal',True),
        ('ambiguous',ambiguous,[],'necessary_scope_proposal',False),
        ('missing',{},[],'necessary_scope_proposal',False),
    ]

    def reject_group(frame,cases):
        state=loop.context.analysis_state
        store=confirmation_runtime.confirmation_service(loop)._store(loop.session_id)
        original_records=deepcopy(store.read_only().records)
        original_state=deepcopy(state.to_dict())
        paths=[_state_path(loop.session_id),store.events_path,store.snapshot_path]
        def owned_bytes():
            return {str(path):path.read_bytes() if path.exists() else None for path in paths}
        original_bytes=owned_bytes()
        save_calls=[]
        real_save=state.save
        def observed_save(*args,**kwargs):
            save_calls.append((args,kwargs))
            return real_save(*args,**kwargs)
        with monkeypatch.context() as patch:
            patch.setattr(state,'save',observed_save)
            for name,payload,path,code,is_type in cases:
                with pytest.raises(ContractError) as rejected:
                    build_necessary_scope_candidate(loop,frame,json.dumps(payload,ensure_ascii=False),
                        turn_id=frame.request_id)
                error=rejected.value
                assert error.code==code,(name,error.code,str(error))
                assert error.path==['necessary_scope',*path],(name,error.path)
                assert error.fault_scope=='call' and error.recoverability=='correct_proposal'
                if is_type:
                    assert '字段约束=type' in str(error) and '需要类型=object' in str(error)
                    assert '实际类型=str' in str(error)
                else:
                    assert '字段约束=oneOf' in str(error) and '需要类型=' not in str(error)
                assert marker not in str(error)
                assert state.to_dict()==original_state
                assert store.read_only().records==original_records
                assert owned_bytes()==original_bytes
        assert save_calls==[]

    reject_group(frame,cases)
    # Reuse the original real named-delta offer, with its actual offered refs
    # and withdrawal. Two type negatives share that one preparation.
    original_business=next(r['id'] for r in loop.context.analysis_state.answer_requirements if r['original_text']==_ORIGINAL)
    native_operation_request(loop,_CHANGE,['withdraw_current_analysis','ask_user_question'])
    rid,result=withdraw_original(loop,original_business,{'datasets':['orders'],'quantity':'rows'})
    assert rid and result['status']=='withdrawn',result
    frame,amendment=_offer(loop)
    before=deepcopy(amendment);before['amendments'][0]['before']=marker
    after=deepcopy(amendment);after['amendments'][0]['after'][0]['scope']=marker
    reject_group(frame,[
        ('before',before,['amendments',0,'before'],'scope_amendment_proposal',True),
        ('after',after,['amendments',0,'after',0,'scope'],'scope_amendment_proposal',True),
    ])


def test_scope_argument_normalization_preserves_the_authors_nonmonetary_question(engine):
    from data_agent.agent.execution_authorization import canonical_action_arguments
    from data_agent.agent.request_context import current_request_root
    from pandas.api.types import is_numeric_dtype

    original = ('检查orders的amount单位。amount是设备读数，不是销售金额。先提出仅扣代金券成本或也扣渠道成本的口径；'
                '用户选择后再说明成本差异，不要求合计设备读数。')
    loop, _, _, _, _ = scope_request(engine, content=original)
    root = current_request_root(loop.context.analysis_state, loop.messages)
    identity = loop.context.workspace._publication_data_identity('orders')
    root['request_upload_sources'] = {'orders': {'filename':'scope-original.csv', 'identity':identity}}
    # Reach every data/request predicate of the removed online shortcut.
    assert root['original_text']==original and identity['role']=='analysis'
    assert 'confirmation_order' not in root
    assert loop.context.workspace._receipt_identity_matches('orders', identity)
    assert [column for column, dtype in loop.context.workspace._native_input_schema('orders').items()
            if is_numeric_dtype(dtype)] == ['amount']
    assert loop._publication_request_source['request_id'] == root['source_message_ref']
    arguments = {'question':'设备读数不是金额；应采用哪种成本边界？',
        'options':[{'label':'仅扣代金券成本','value':'coupon'},
                   {'label':'同时扣代金券和渠道成本','value':'both'}],
        'confirmation_type':'scope_confirmation','blocking_reason':'成本边界未决，不能改写为设备读数合计。'}
    before = deepcopy(arguments)
    assert canonical_action_arguments(loop, 'ask_user_question', arguments) == before
    assert arguments == before and 'necessary_scope' not in arguments
    assert root['original_text'] == original


def test_typed_scope_card_keeps_original_question_and_reason_across_reuse(engine):
    loop, _, frame, _, signal = scope_request(engine)
    signal.question = '是否确认orders全表记录数，不按时间筛选？'
    signal.blocking_reason = '筛选范围会改变记录数，必须先确认。'
    active = confirmation_runtime.suspend_confirmation(loop, signal, turn_id='original_display', frame=frame)
    record = confirmation_runtime.confirmation_service(loop).get(loop.session_id, active.confirmation_id)
    assert record.question.startswith(signal.question + '\n')
    assert record.decision_impact.startswith(signal.blocking_reason + '\n')
    assert active.question==record.question and active.blocking_reason==record.decision_impact
    public = confirmation_runtime.confirmation_record_to_session_payload(record)
    assert public['question']==record.question and public['blocking_reason']==record.decision_impact
    assert record.resolution_params['necessary_scope']['results'][0]['scope'] == {
        'datasets':['orders'],'quantity':'rows'}
    before = record.to_dict()
    changed = UserConfirmationRequired(**deepcopy(vars(signal)))
    changed.question = '不能用后来的显示文本替换原卡'
    changed.blocking_reason = '不能改写首次理由'
    reused = confirmation_runtime.suspend_confirmation(loop, changed, turn_id='same_scope', frame=frame)
    assert reused.confirmation_id == active.confirmation_id
    assert confirmation_runtime.confirmation_service(loop).get(loop.session_id, active.confirmation_id).to_dict() == before


@pytest.mark.parametrize('choice',['confirm_scope','revise_scope','skip','pending'])
def test_current_business_task_scope_comes_from_original_card_in_warm_and_cold_views(engine,choice):
    from contextvars import Context
    from data_agent.agent.publication.answer_source import business_task_binding
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.context import use_agent_context
    loop,cfg,frame,_,signal=scope_request(engine)
    active=confirmation_runtime.suspend_confirmation(loop,signal,turn_id='task_scope',frame=frame)
    if choice=='skip':
        confirmation_runtime.confirmation_service(loop).skip(loop.session_id,active.confirmation_id,active.version,'skip_task_scope')
    elif choice!='pending':
        answer(loop,active,choice)
    root=next(r for r in loop.context.analysis_state.answer_requirements
              if r.get('request_root') and r.get('business_requirement_id')==r['id']
              and r['source_message_ref']==frame.request_id)
    raw=deepcopy(loop.context.analysis_state.answer_requirements)
    native_operation_request(loop,'继续先前orders业务；确认口径须沿原卡，不能由旧答摘要代替。',['continue_analysis'])
    view=business_task_binding(loop.context)
    task,=[t for t in view['tasks'] if t['id']==root['id']]
    if choice=='confirm_scope':
        projected=next(r for r in effective(loop) if r['id']==root['id'])
        assert task['necessary_scope']==projected['confirmed_necessary_scope']
        assert task['necessary_scope']['confirmation_id']==active.confirmation_id
        assert task['necessary_scope']['results'][0]['scope']=={'datasets':['orders'],'quantity':'rows'}
        assert task['source_data_identities']==projected['source_data_identities']
        assert view['sources']['orders']==task['source_data_identities']['orders']
    else:
        assert 'necessary_scope' not in task
    assert all(loop.context.analysis_state.answer_requirements[i]==r for i,r in enumerate(raw))
    loop._auto_save()
    manager=AgentManager(client_factory=lambda **kw:object(),auxiliary_client_factory=lambda:object())
    def cold_view():
        cold=manager.get_or_create(loop.session_id)
        assert cold is not loop
        with use_agent_context(cold.context):
            assert business_task_binding(cold.context)==view
    Context().run(cold_view)
