"""Confirmed changes retain the original necessary-result owner and history."""
from data_agent.agent.confirmation import runtime as confirmation_runtime
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
from data_agent.agent.publication import runtime as _publication_owner
import json
from copy import deepcopy

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_necessary_scope import scope_request, effective, answer
from tests.support.publication_runtime import native_operation_request,native_tool_receipt,kernel_request_frame
from data_agent.agent.confirmation.models import UserConfirmationRequired


@pytest.mark.parametrize('route',['direct','registry'])
def test_named_scope_replacement_retains_original_need_identity_and_sibling(engine,route):
    from data_agent.llm.client import ToolCall
    old_sum={'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}
    rows={'datasets':['orders'],'quantity':'rows'}
    required=[{'meaning':'全表记录数','scope':rows},{'meaning':'amount的合计','scope':old_sum}]
    loop,_,frame,_,signal=scope_request(engine,results=required,route=route,
        content='计算orders全表记录数和amount合计，不按时间筛选。')
    active=confirmation_runtime.suspend_confirmation(loop, signal,turn_id='original_scope',frame=frame)
    original=answer(loop,active,'confirm_scope')
    first=next(r for r in effective(loop) if r.get('confirmed_necessary_scope'))
    old_ids={d['scope']['quantity']:d['id'] for d in first['necessary_deliveries']}
    original_bytes=json.dumps(original.to_dict(),sort_keys=True,ensure_ascii=False)
    content='将原amount合计改为amount均值；全表记录数仍须保留。'
    describe = {'name':'orders','record_count':True}
    native_operation_request(loop,content,['continue_analysis','ask_user_question','describe_dataset'],
        proposed=[ToolCall('continue_scope_change','continue_analysis',{}),
                  ToolCall('describe_confirmed_scope','describe_dataset',describe)])
    receipt,continued=native_tool_receipt(loop,'registry','continue_analysis',{})
    assert receipt and continued['business_requirement_id']==first['business_requirement_id']
    frame=kernel_request_frame(loop,['ask_user_question'])
    source=json.loads(frame.request_source_json)['message_ref']
    new_scope={'datasets':['orders'],'metrics':['amount'],'quantity':'mean'}
    proposal={'results':[{'source_ref':source,'meaning':'amount均值','scope':new_scope,
        'replaces':{'confirmation_id':original.confirmation_id,'scope':old_sum}}], 'explicit_limit_refs':[source]}
    from data_agent.tools.registry import registry
    with pytest.raises(UserConfirmationRequired) as raised:
        args={'question':'只替换原amount必要项','necessary_scope':json.dumps(proposal,ensure_ascii=False)}
        native_tool_receipt(loop,route,'ask_user_question',args)
    frame=loop._active_request_frame
    changed=confirmation_runtime.suspend_confirmation(loop, raised.value,turn_id='named_change',frame=frame)
    assert '替换' in changed.question and 'sum' in changed.question and 'mean' in changed.question
    before=next(r for r in effective(loop) if r['id']==first['id'])
    assert {d['scope']['quantity'] for d in before['necessary_deliveries']}=={'rows','sum'}
    chosen=answer(loop,changed,'confirm_scope')
    after=effective(loop);owner=next(r for r in after if r['id']==first['id'])
    assert {d['scope']['quantity']:d['id'] for d in owner['necessary_deliveries']}=={
        'rows':old_ids['rows'],'mean':old_ids['sum']}
    current=next(r for r in after if r['source_message_ref']==frame.request_id)
    assert not current.get('necessary_deliveries') and current['necessary_delivery_refs']==[old_ids['sum']]
    assert owner['confirmed_necessary_scope']['confirmation_id']==original.confirmation_id
    assert owner['confirmed_necessary_scope']['scope_changes'][-1]['confirmation_id']==chosen.confirmation_id
    assert json.dumps(confirmation_runtime.confirmation_service(loop).get(loop.session_id,original.confirmation_id).to_dict(),
        sort_keys=True,ensure_ascii=False)==original_bytes
    state_before=deepcopy(loop.context.analysis_state.answer_requirements)
    assert all(not r.get('confirmed_necessary_scope') for r in state_before)
    executed,result=native_tool_receipt(loop,'registry','describe_dataset',describe)
    assert executed,result
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.deliveries import project_deliveries
    claims,artifacts,gaps,_,effects=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={executed})
    _,projection=project_deliveries(after,claims,artifacts,effects=effects,product_gaps=gaps,state=loop.context.analysis_state)
    assert projection[old_ids['rows']]['gap'] is None and projection[old_ids['sum']]['gap'] is None


def change_scope(loop,confirmation_id,before,after,content,*,turn_id):
    native_operation_request(loop,content,['continue_analysis','ask_user_question'])
    receipt,continued=native_tool_receipt(loop,'registry','continue_analysis',{})
    assert receipt and continued['status']=='continued'
    frame=kernel_request_frame(loop,['ask_user_question'])
    source=json.loads(frame.request_source_json)['message_ref']
    proposal={'results':[{'source_ref':source,'meaning':content,'scope':after,
        'replaces':{'confirmation_id':confirmation_id,'scope':before}}], 'explicit_limit_refs':[source]}
    from data_agent.tools.registry import registry
    with pytest.raises(UserConfirmationRequired) as raised:
        native_tool_receipt(loop,'registry','ask_user_question',{'question':'只变更具名必要项',
            'necessary_scope':json.dumps(proposal,ensure_ascii=False)})
    frame=loop._active_request_frame
    active=confirmation_runtime.suspend_confirmation(loop, raised.value,turn_id=turn_id,frame=frame)
    return active,frame,raised.value


def test_two_named_changes_use_durable_event_order_and_keep_original_sibling_after_cold_load(engine):
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.request_requirements import load_confirmed_scope_requirements
    from data_agent.session.history import load_canonical_history
    rows={'datasets':['orders'],'quantity':'rows'}
    total={'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}
    mean={**total,'quantity':'mean'};maximum={**total,'quantity':'max'}
    loop,_,frame,_,signal=scope_request(engine,results=[{'meaning':'全表记录数','scope':rows},
        {'meaning':'amount合计','scope':total}],content='计算orders全表记录数和amount合计。')
    original=answer(loop,confirmation_runtime.suspend_confirmation(loop, signal,turn_id='initial_scope',frame=frame),'confirm_scope')
    initial=next(r for r in effective(loop) if r.get('confirmed_necessary_scope'))
    ids={d['scope']['quantity']:d['id'] for d in initial['necessary_deliveries']}
    active,frame,signal=change_scope(loop,original.confirmation_id,total,mean,
        '只将amount合计改为均值，记录数保持。',turn_id='scope_mean')
    first=answer(loop,active,'confirm_scope')
    original_bytes=json.dumps(original.to_dict(),sort_keys=True,ensure_ascii=False)
    first_bytes=json.dumps(first.to_dict(),sort_keys=True,ensure_ascii=False)
    assert isinstance(confirmation_runtime.suspend_confirmation(loop, signal,turn_id='same_change_reuse',frame=frame),str)
    active,_,_=change_scope(loop,first.confirmation_id,mean,maximum,
        '只将amount均值改为最大值，记录数保持。',turn_id='scope_max')
    assert '替换旧必要范围' in active.question and 'mean' in active.question and 'max' in active.question
    second=answer(loop,active,'confirm_scope')
    restored=load_confirmed_scope_requirements(load_analysis_state(loop.session_id),load_canonical_history(loop.session_id))
    original_root=next(r for r in restored if r['id']==initial['id'])
    assert {d['scope']['quantity']:d['id'] for d in original_root['necessary_deliveries']}=={'rows':ids['rows'],'max':ids['sum']}
    assert [c['confirmation_id'] for c in original_root['confirmed_necessary_scope']['scope_changes']]==[
        first.confirmation_id,second.confirmation_id]
    host=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict()
    projected=next(r for r in host['requirements'] if r['id']==initial['id'])
    assert projected['necessary_scope']==original_root['confirmed_necessary_scope']
    assert json.dumps(confirmation_runtime.confirmation_service(loop).get(loop.session_id,original.confirmation_id).to_dict(),
        sort_keys=True,ensure_ascii=False)==original_bytes
    assert json.dumps(confirmation_runtime.confirmation_service(loop).get(loop.session_id,first.confirmation_id).to_dict(),
        sort_keys=True,ensure_ascii=False)==first_bytes


def test_partial_metric_replacement_keeps_unselected_metric_and_its_unit_binding(engine):
    original={'datasets':['orders'],'metrics':['amount','cost'],'quantity':'sum',
              'parameters':{'source_unit_columns':{'amount':'currency','cost':'currency'}}}
    loop,_,frame,_,signal=scope_request(engine,results=[{'meaning':'amount和cost各自合计','scope':original}],
        content='计算orders的amount和cost各自合计；单位取currency。')
    first=answer(loop,confirmation_runtime.suspend_confirmation(loop, signal,turn_id='two_metrics',frame=frame),'confirm_scope')
    root=next(r for r in effective(loop) if r.get('confirmed_necessary_scope'))
    need=root['necessary_deliveries'][0]['id']
    before={'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}
    after={'datasets':['orders'],'metrics':['amount'],'quantity':'mean'}
    active,_,_=change_scope(loop,first.confirmation_id,before,after,
        '只将amount合计替换为均值，cost合计与其单位口径保持。',turn_id='amount_only')
    answer(loop,active,'confirm_scope')
    root=next(r for r in effective(loop) if r['id']==root['id'])
    kept=next(d for d in root['necessary_deliveries'] if d['scope']['metrics']==['cost'])
    changed=next(d for d in root['necessary_deliveries'] if d['scope']['metrics']==['amount'])
    assert kept['id']==need and kept['scope']=={'datasets':['orders'],'metrics':['cost'],'quantity':'sum',
        'parameters':{'source_unit_columns':{'cost':'currency'}}}
    assert changed['id']!=need and changed['scope']==after


@pytest.mark.parametrize('fault',['overlap','expanded_denominator'])
def test_invalid_combined_replacements_are_rejected_before_any_new_card(engine,fault):
    from data_agent.agent.publication.contracts import ContractError
    original=({'datasets':['orders'],'metrics':['amount','cost','profit'],'quantity':'sum'}
        if fault=='overlap' else None)
    originals=([{'meaning':'三指标各自合计','scope':original}] if original else [
        {'meaning':'指标'+str(i)+'合计','scope':{'datasets':['orders'],'metrics':['metric_'+str(i)],'quantity':'sum'}}
        for i in range(32)])
    loop,_,frame,_,signal=scope_request(engine,results=originals,
        content='保留列明的全部必要合计项，未经具名选择不缩减其他项。')
    first=answer(loop,confirmation_runtime.suspend_confirmation(loop, signal,turn_id='original_set',frame=frame),'confirm_scope')
    native_operation_request(loop,'只更替列明子范围，保留所有其他必要项。',['continue_analysis','ask_user_question'])
    receipt,result=native_tool_receipt(loop,'registry','continue_analysis',{})
    assert receipt and result['status']=='continued'
    frame=kernel_request_frame(loop,['ask_user_question'])
    source=json.loads(frame.request_source_json)['message_ref']
    selections=([(['amount','cost'],'mean'),(['cost','profit'],'max')] if fault=='overlap' else [
        (['metric_0'],'mean'),(['metric_0'],'max')])
    results=[]
    for metrics,quantity in selections:
        old_scope={'datasets':['orders'],'metrics':metrics,'quantity':'sum'}
        results.append({'source_ref':source,'meaning':'具名新必要结果','scope':{**old_scope,'quantity':quantity},
            'replaces':{'confirmation_id':first.confirmation_id,'scope':old_scope}})
    from data_agent.tools.registry import registry
    with pytest.raises(UserConfirmationRequired) as raised:
        native_tool_receipt(loop,'registry','ask_user_question',{'question':'按具名范围更替',
            'necessary_scope':json.dumps({'results':results,'explicit_limit_refs':[source]})})
    frame=loop._active_request_frame
    before=deepcopy(loop.context.analysis_state.answer_requirements)
    with pytest.raises(ContractError) as rejected:
        confirmation_runtime.suspend_confirmation(loop, raised.value,turn_id='invalid_combination',frame=frame)
    assert rejected.value.code==('necessary_scope_overlap' if fault=='overlap' else 'necessary_scope_choices')
    assert rejected.value.recoverability=='correct_proposal'
    assert loop.context.analysis_state.answer_requirements==before
    assert len(confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records())==1


def test_pending_named_change_cannot_authorize_after_another_real_choice_changed_its_target(engine):
    from data_agent.agent.confirmation.runtime import build_necessary_scope_candidate,confirmation_binding_is_current
    total={'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}
    loop,_,frame,_,signal=scope_request(engine,results=[{'meaning':'amount合计','scope':total}])
    original=answer(loop,confirmation_runtime.suspend_confirmation(loop, signal,turn_id='sum',frame=frame),'confirm_scope')
    native_operation_request(loop,'将原合计更替为新选择的统计口径。',['continue_analysis','ask_user_question'])
    receipt,result=native_tool_receipt(loop,'registry','continue_analysis',{})
    assert receipt and result['status']=='continued'
    frame=kernel_request_frame(loop,['ask_user_question'])
    source=json.loads(frame.request_source_json)['message_ref']
    def proposal(quantity):
        return {'results':[{'source_ref':source,'meaning':'amount的'+quantity,
            'scope':{**total,'quantity':quantity},
            'replaces':{'confirmation_id':original.confirmation_id,'scope':total}}],'explicit_limit_refs':[source]}
    candidates=[build_necessary_scope_candidate(loop,frame,proposal(q),turn_id='pending_'+q) for q in ('mean','max')]
    service=confirmation_runtime.confirmation_service(loop)
    first=service.request(candidates[0]).record
    second=service.request(candidates[1]).record
    first=service.checkpoint(loop.session_id,eligible_ids={first.confirmation_id})
    second=service.checkpoint(loop.session_id,eligible_ids={second.confirmation_id})
    chosen=answer(loop,second,'confirm_scope')
    assert not confirmation_binding_is_current(first,context=loop.context,scope=loop.context.workspace_scope)
    required=next(r for r in effective(loop) if r['id']==original.resolution_params['necessary_scope']['requirement_id'])
    assert [d['scope']['quantity'] for d in required['necessary_deliveries']]==['max']
    assert required['confirmed_necessary_scope']['scope_changes'][-1]['confirmation_id']==chosen.confirmation_id
