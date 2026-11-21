"""Unique named-delta guards; original v2, numerical and app matrices remain."""
from data_agent.agent.confirmation import runtime as confirmation_runtime
import data_agent.agent.request_requirements as _owner_data_agent_agent_request_requirements
from data_agent.agent.publication import runtime as _publication_owner
import json
from copy import deepcopy
from dataclasses import replace

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_necessary_scope import scope_request, effective, answer
from tests.support.publication_runtime import native_operation_request, native_tool_receipt, kernel_request_frame
from data_agent.agent.confirmation.models import UserConfirmationRequired
from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.confirmation.runtime import confirmation_binding_is_current


_ORIGINAL='计算orders全部记录数及amount均值；同时说明原数据和方法限制，保留其他义务。'
_BEFORE={'datasets':['orders'],'metrics':['amount'],'quantity':'mean'}
_AFTER={**_BEFORE,'parameters':{'start_date':'2026-09-07','end_date':'2026-09-12','filters':{'date_column':'day'}}}
_CHANGE='将原amount均值改为2026-09-07至2026-09-12；撤回全表记录数，其他原义务和历史保持。'


def _offer(loop, before=None, after=None):
    # The model may name only the catalogue actually offered for this response.
    kernel_request_frame(loop,['ask_user_question'])
    _publication_owner.publication_prompt(loop)
    frame=kernel_request_frame(loop,['ask_user_question'])
    view=json.loads(frame.view_json)
    original=[key for key,row in view['original_request_slots'].items() if row['original_text']==_ORIGINAL]
    assert len(original)==1,view['original_request_slots']
    current=json.loads(frame.request_source_json)['message_ref']
    proposal={'schema':'necessary_scope_amendment.v1','amendments':[{
        'original_ref':original[0],'source_ref':current,'before':deepcopy(before or _BEFORE),
        'after':[{'meaning':'原amount均值仅更换具名日期窗口','scope':deepcopy(after or _AFTER)}]}],
        'explicit_limit_refs':[current]}
    return frame,proposal


def _setup(engine):
    # Real ingestion and original business; no initial scope card is created.
    loop,cfg,_,_,_=scope_request(engine,content=_ORIGINAL)
    initial=deepcopy(loop.context.analysis_state.answer_requirements)
    native_operation_request(loop,_CHANGE,['withdraw_current_analysis','ask_user_question'])
    rid,result=native_tool_receipt(loop,'registry','withdraw_current_analysis',{
        'scope':{'datasets':['orders'],'quantity':'rows'}})
    assert rid and result['status']=='withdrawn',result
    frame,proposal=_offer(loop)
    return loop,cfg,frame,proposal,initial


def _suspend(loop,frame,proposal):
    from data_agent.tools.registry import registry
    with pytest.raises(UserConfirmationRequired) as raised:
        registry.execute('ask_user_question',{'question':'只确认原公开引用的本次具名变更',
            'necessary_scope':json.dumps(proposal,ensure_ascii=False)})
    return confirmation_runtime.suspend_confirmation(loop, raised.value,turn_id=frame.request_id,frame=frame)


def _entries(loop):
    return [e for r in effective(loop) if r.get('request_root')
            for e in r.get('recorded_scope_amendments',[]) if e['owner_requirement_id']==r['id']]


def test_named_delta_real_choice_preserves_unclosed_original_siblings_and_cold_replay(engine):
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.request_requirements import load_confirmed_scope_requirements
    from data_agent.session.history import load_canonical_history
    loop,_,frame,proposal,initial=_setup(engine)
    raw=deepcopy(loop.context.analysis_state.answer_requirements)
    active=_suspend(loop,frame,proposal)
    record=confirmation_runtime.confirmation_service(loop).get(loop.session_id,active.confirmation_id)
    assert record.source=='host_necessary_scope_amendment.v1'
    assert record.resolution_action=='record_confirmation_answer'
    assert _ORIGINAL in record.question and '非历史完整确认' in record.question
    assert not _entries(loop) and not any(r.get('necessary_deliveries') for r in effective(loop))
    assert loop.context.analysis_state.answer_requirements==raw
    assert confirmation_binding_is_current(record,context=loop.context,scope=loop.context.workspace_scope)
    selected=answer(loop,active,'confirm_amendment')
    projected=effective(loop)
    old=next(r for r in projected if r['original_text']==_ORIGINAL)
    assert old['original_text']==_ORIGINAL and not old.get('confirmed_necessary_scope')
    assert old['business_changes'][-1]['scope']=={'datasets':['orders'],'quantity':'rows'}
    entries=_entries(loop)
    assert len(entries)==1 and entries[0]['full_scope_confirmed'] is False
    assert entries[0]['original']['original_text']==_ORIGINAL
    assert entries[0]['before']==_BEFORE and entries[0]['after']==proposal['amendments'][0]['after']
    owner=next(r for r in projected if r['id']==entries[0]['owner_requirement_id'])
    assert [d['scope'] for d in owner['necessary_deliveries']]==[_AFTER]
    assert not old.get('necessary_deliveries')
    assert selected.response=='confirm_amendment' and selected.response_id==entries[0]['response_id']
    assert loop.context.analysis_state.answer_requirements==raw
    cold=load_confirmed_scope_requirements(load_analysis_state(loop.session_id),load_canonical_history(loop.session_id))
    assert cold==projected
    # No second mutable cached scope is an authority on either raw owner.
    assert all(not r.get('confirmed_necessary_scope') and not r.get('recorded_scope_amendments') for r in raw)
    assert all(any(r['id']==oldr['id'] and r['original_text']==oldr['original_text'] for r in raw) for oldr in initial)


@pytest.mark.parametrize('choice',['revise_scope','arbitrary prose','skip','cancel'])
def test_decline_skip_cancel_and_free_text_do_not_create_after_needs(engine,choice):
    loop,_,frame,proposal,_=_setup(engine)
    active=_suspend(loop,frame,proposal);service=confirmation_runtime.confirmation_service(loop)
    if choice in {'skip','cancel'}:
        getattr(service,choice)(loop.session_id,active.confirmation_id,active.version,'amend_'+choice)
    else:
        answer(loop,active,choice)
    assert not _entries(loop)
    assert not any(r.get('confirmed_necessary_scope') or r.get('necessary_deliveries') for r in effective(loop))
    old=next(r for r in effective(loop) if r['original_text']==_ORIGINAL)
    assert old['business_changes'][-1]['scope']=={'datasets':['orders'],'quantity':'rows'}


@pytest.mark.parametrize('fault,code',[
    ('old_ref','scope_amendment_origin'),('current_ref','request_source_ref'),
    ('quantity','scope_amendment_subject'),('overlap','scope_amendment_overlap'),
    ('capacity','scope_amendment_proposal')])
def test_nonoffered_sources_changed_subject_overlap_and_capacity_reject_before_card(engine,fault,code):
    from data_agent.agent.confirmation.runtime import build_necessary_scope_candidate
    loop,_,frame,proposal,_=_setup(engine)
    # A valid current card candidate is a positive precondition for every fault.
    valid=build_necessary_scope_candidate(loop,frame,proposal,turn_id=frame.request_id)
    assert valid.source=='host_necessary_scope_amendment.v1'
    if fault=='old_ref':proposal['amendments'][0]['original_ref']='not_offered_original'
    if fault=='current_ref':proposal['amendments'][0]['source_ref']='not_offered_current'
    if fault=='quantity':proposal['amendments'][0]['after'][0]['scope']['quantity']='sum'
    if fault=='overlap':proposal['amendments'].append(deepcopy(proposal['amendments'][0]))
    if fault=='capacity':proposal['amendments'][0]['after']*=33
    before=deepcopy(loop.context.analysis_state.answer_requirements)
    with pytest.raises(ContractError) as rejected:_suspend(loop,frame,proposal)
    assert rejected.value.code==code
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records
    assert loop.context.analysis_state.answer_requirements==before


@pytest.mark.parametrize('fault',['version','permission','canonical_origin','candidate_payload'])
def test_pending_card_currentness_uses_actual_source_permission_canonical_and_durable_payload(engine,fault):
    from data_agent.session.history import save_session
    loop,_,frame,proposal,_=_setup(engine)
    active=_suspend(loop,frame,proposal);service=confirmation_runtime.confirmation_service(loop)
    record=service.get(loop.session_id,active.confirmation_id)
    scope=loop.context.workspace_scope
    assert confirmation_binding_is_current(record,context=loop.context,scope=scope)
    before=service._store(loop.session_id).events_path.read_bytes()
    if fault=='version':
        loop.context.workspace.add('orders',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=12),'amount':[99]*12}))
        loop.context.workspace.persist_dataset(loop.session_id,'orders');loop.context.workspace.save_meta(loop.session_id)
    elif fault=='permission':scope=replace(scope,phase='execution',allowed_datasets=frozenset())
    elif fault=='canonical_origin':
        actual=deepcopy(loop.messages)
        next(m for m in actual if m.get('role')=='user' and m.get('content')==_ORIGINAL)['content']=_ORIGINAL+' 变更'
        save_session(actual,loop.session_id,merge_protect=False)
    else:
        original_params=record.to_dict()['resolution_params']
        params=deepcopy(original_params)
        params['necessary_scope_amendment']['amendments'][0]['after'][0]['scope']['parameters']['start_date']='2026-09-08'
        assert params!=original_params
        assert record.resolution_params['necessary_scope_amendment']['amendments'][0]['after'][0]['scope']['parameters']['start_date']=='2026-09-07'
        record=replace(record,resolution_params=params)
    assert not confirmation_binding_is_current(record,context=loop.context,scope=scope)
    assert service._store(loop.session_id).events_path.read_bytes()==before
    assert not _entries(loop)


def test_stale_actual_source_is_rejected_at_original_resume_before_answer_application(engine):
    from data_agent.agent.confirmation.service import ConfirmationVersionConflict
    from data_agent.agent.confirmation.models import ConfirmationStatus
    loop,_,frame,proposal,_=_setup(engine)
    active=_suspend(loop,frame,proposal)
    loop.context.workspace.add('orders',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=12),'amount':[88]*12}))
    loop.context.workspace.persist_dataset(loop.session_id,'orders');loop.context.workspace.save_meta(loop.session_id)
    with pytest.raises(ConfirmationVersionConflict):
        confirmation_runtime.resolve_confirmation(loop, active,'confirm_amendment',expected_version=active.version,idempotency_key='actual_stale')
    record=confirmation_runtime.confirmation_service(loop).get(loop.session_id,active.confirmation_id)
    assert record.status==ConfirmationStatus.EXPIRED and not record.response_id
    assert not _entries(loop)


def test_same_card_reuses_once_and_later_change_must_name_latest_selected_before(engine):
    from data_agent.agent.confirmation.runtime import build_necessary_scope_candidate
    loop,_,frame,proposal,_=_setup(engine)
    active=_suspend(loop,frame,proposal);first=answer(loop,active,'confirm_amendment')
    original_bytes=json.dumps(first.to_dict(),sort_keys=True,ensure_ascii=False)
    assert isinstance(_suspend(loop,frame,proposal),str)
    assert len(confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records)==1
    native_operation_request(loop,'只将已选9月7日至12日均值改为9月1日至6日；其他原义务和历史保持。',
        ['continue_analysis','ask_user_question'])
    rid,result=native_tool_receipt(loop,'registry','continue_analysis',{})
    assert rid and result['status']=='continued'
    after={**_BEFORE,'parameters':{'start_date':'2026-09-01','end_date':'2026-09-06','filters':{'date_column':'day'}}}
    frame,bad=_offer(loop,before=_BEFORE,after=after)
    with pytest.raises(ContractError) as rejected:build_necessary_scope_candidate(loop,frame,bad,turn_id=frame.request_id)
    assert rejected.value.code=='scope_amendment_target'
    frame,good=_offer(loop,before=_AFTER,after=after)
    second=answer(loop,_suspend(loop,frame,good),'confirm_amendment')
    entries=_entries(loop)
    assert len(entries)==2 and entries[0]['effective_after']==[]
    assert entries[1]['effective_after']==good['amendments'][0]['after']
    assert second.confirmation_id!=first.confirmation_id
    assert json.dumps(confirmation_runtime.confirmation_service(loop).get(loop.session_id,first.confirmation_id).to_dict(),
        sort_keys=True,ensure_ascii=False)==original_bytes
    assert not any(r.get('confirmed_necessary_scope') for r in effective(loop))


def test_actual_resolved_write_failure_and_corrupt_event_order_never_grant_after(engine,monkeypatch):
    from data_agent.agent.confirmation.store import ConfirmationStore
    loop,_,frame,proposal,_=_setup(engine)
    active=_suspend(loop,frame,proposal)
    append=ConfirmationStore.append
    def fail_resolved(store,event):
        if event.event_type=='resolved':raise OSError('injected actual resolved append failure')
        return append(store,event)
    with monkeypatch.context() as patch:
        patch.setattr(ConfirmationStore,'append',fail_resolved)
        with pytest.raises(OSError,match='actual resolved append'):answer(loop,active,'confirm_amendment')
    assert not _entries(loop)
    store=confirmation_runtime.confirmation_service(loop)._store(loop.session_id)
    raw=store.events_path.read_bytes();lines=raw.splitlines(keepends=True)
    assert len(lines)>=4
    store.events_path.write_bytes(b''.join(reversed(lines)))
    assert store.read_only().integrity_status=='corrupt'
    with pytest.raises(ContractError) as rejected:effective(loop)
    assert rejected.value.code=='necessary_scope_store'
    assert all(not r.get('recorded_scope_amendments') for r in loop.context.analysis_state.answer_requirements)


def test_cached_partial_projection_reentry_recovers_only_exact_derived_ids_from_real_choice(engine):
    from types import SimpleNamespace
    from data_agent.agent.request_requirements import load_confirmed_scope_requirements, _project_scope_amendments
    from data_agent.session.history import load_canonical_history
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg,frame,proposal,_=_setup(engine)
    earlier={**_BEFORE,'parameters':{'start_date':'2026-09-01','end_date':'2026-09-06','filters':{'date_column':'day'}}}
    proposal['amendments'][0]['after'].append({'meaning':'同次真实选择保留前6天均值作为另一明确窗口','scope':earlier})
    selected=answer(loop,_suspend(loop,frame,proposal),'confirm_amendment')
    old=next(r for r in loop.context.analysis_state.answer_requirements if r['original_text']==_ORIGINAL)
    # No prior scope card exists here. Preserve the whole original text and
    # the real interpretation execution declaration without promoting it to
    # a necessary scope. True typed v2 siblings remain in their full matrix.
    sibling,=declare_goal_deliveries(loop,[(old['id'],'interpretation',{})])
    original_execution_plan=deepcopy(loop.context.analysis_state.analysis_plan)
    assert sibling in [d for step in original_execution_plan['method_plan'] for d in step['required_deliveries']]
    import hashlib
    from data_agent.session.history import list_artifacts
    own=(cfg.sessions_resolved/loop.session_id).resolve();prefix='sessions/'+loop.session_id+'/'
    originals=[]
    for registered in list_artifacts(loop.session_id):
        if registered['type']!='analysis_plan':continue
        assert registered['path'].startswith(prefix)
        path=(own/registered['path'][len(prefix):]).resolve()
        assert path.is_relative_to(own/'analysis_flow')
        plan_raw=path.read_bytes()
        assert 'sha256:'+hashlib.sha256(plan_raw).hexdigest()==registered['sha256']
        if json.loads(plan_raw)==original_execution_plan:originals.append((deepcopy(registered),path,plan_raw))
    assert len(originals)==1
    registered_plan,plan_path,registered_raw=originals[0]
    native_operation_request(loop,'只撤回orders的amount均值（2026-09-07至2026-09-12）；保留orders的amount均值（2026-09-01至2026-09-06）及原解释义务。',
        ['withdraw_current_analysis'])
    rid,result=native_tool_receipt(loop,'registry','withdraw_current_analysis',{'scope':deepcopy(_AFTER)})
    assert rid and result['status']=='withdrawn',result
    from data_agent.agent.request_context import current_request_root
    assert current_request_root(loop.context.analysis_state,loop.messages)['execution_authorization']['allowed_contracts']
    history=load_canonical_history(loop.session_id)
    projected=effective(loop)
    entry=next(e for r in projected for e in r.get('recorded_scope_amendments',[])
        if e['confirmation_id']==selected.confirmation_id)
    assert len(entry['after'])==2 and entry['effective_after']==[proposal['amendments'][0]['after'][1]]
    owner=next(r for r in projected if r['id']==entry['owner_requirement_id'])
    derived=[d for d in owner.get('necessary_deliveries',[]) if d['scope']==earlier]
    assert len(derived)==1
    cache=SimpleNamespace(**vars(loop.context.analysis_state))
    cache.answer_requirements=deepcopy(projected)
    # Same real store reentry is idempotent and does not duplicate index1.
    replay=load_confirmed_scope_requirements(cache,history)
    assert replay==projected
    excluded=load_confirmed_scope_requirements(cache,history,exclude_confirmation_id=selected.confirmation_id)
    missing=_project_scope_amendments(cache,history,deepcopy(projected),[],{})
    for result in (excluded,missing):
        assert not any(d['id']==derived[0]['id'] for r in result for d in r.get('necessary_deliveries',[]))
        original=next(r for r in result if r['id']==old['id'])
        assert original['original_text']==_ORIGINAL
        assert not any(d['id']==sibling['id'] for d in original.get('necessary_deliveries',[]))
        assert loop.context.analysis_state.analysis_plan==original_execution_plan
        assert registered_plan in list_artifacts(loop.session_id)
        assert plan_path.read_bytes()==registered_raw
        assert 'sha256:'+hashlib.sha256(registered_raw).hexdigest()==registered_plan['sha256']
        assert not any(r.get('recorded_scope_amendments') or r.get('confirmed_necessary_scope') for r in result)
    malformed=deepcopy(projected)
    next(r for r in malformed if r['id']==owner['id'])['recorded_scope_amendments']=[{'unknown_cache':True}]
    with pytest.raises(ContractError) as rejected:_project_scope_amendments(cache,history,malformed,[],{})
    assert rejected.value.code=='scope_amendment_cache'


def test_amendment_whole_original_owner_keeps_legitimate_partial_citations(engine):
    from data_agent.session.history import save_session, load_canonical_history
    loop,_,frame,proposal,_=_setup(engine)
    offered=json.loads(frame.request_source_json)
    partials=[s for s in offered['spans'] if s['ref']!=offered['message_ref']
              and '2026-09-07' in s['text'] and '均值' in s['text']]
    limits=[s for s in offered['spans'] if s['ref']!=offered['message_ref'] and '其他原义务' in s['text']]
    assert partials and limits
    change=min(partials,key=lambda s:s['end']-s['start'])
    limit=min(limits,key=lambda s:s['end']-s['start'])
    assert change['end']-change['start']<len(offered['text'])
    assert limit['end']-limit['start']<len(offered['text'])
    proposal['amendments'][0]['source_ref']=change['ref']
    proposal['explicit_limit_refs']=[limit['ref']]
    active=_suspend(loop,frame,proposal)
    record=confirmation_runtime.confirmation_service(loop).get(loop.session_id,active.confirmation_id)
    payload=record.resolution_params['necessary_scope_amendment']
    assert payload['amendments'][0]['original']['original_text']==_ORIGINAL
    assert payload['amendments'][0]['original']['source_end']==len(_ORIGINAL)
    assert payload['amendments'][0]['change_source']=={
        'source_message_ref':frame.request_id,'source_start':change['start'],
        'source_end':change['end'],'original_text':change['text']}
    assert payload['explicit_limits']==[{'source_message_ref':frame.request_id,
        'source_start':limit['start'],'source_end':limit['end'],'original_text':limit['text']}]
    assert confirmation_binding_is_current(record,context=loop.context,scope=loop.context.workspace_scope)
    # Unrelated later history does not replace either exact original citation.
    actual=deepcopy(loop.messages)+[{'role':'assistant','content':'保持原问和所选出处，未新增业务指令。'}]
    save_session(actual,loop.session_id,merge_protect=False)
    assert confirmation_binding_is_current(record,context=loop.context,scope=loop.context.workspace_scope)
    chosen=answer(loop,active,'confirm_amendment')
    assert _entries(loop)[0]['confirmation_id']==chosen.confirmation_id
    assert _entries(loop)[0]['effective_after']==proposal['amendments'][0]['after']
    store=confirmation_runtime.confirmation_service(loop)._store(loop.session_id)
    selected_bytes=store.events_path.read_bytes()
    # The same whole-owner invariant also applies to actual resolved replay.
    changed=deepcopy(load_canonical_history(loop.session_id).messages)
    next(m for m in changed if m.get('role')=='user' and m.get('content')==_ORIGINAL)['content']=_ORIGINAL+' 变更'
    save_session(changed,loop.session_id,merge_protect=False)
    with pytest.raises(ContractError) as refused:effective(loop)
    assert refused.value.code=='scope_amendment_origin'
    assert store.events_path.read_bytes()==selected_bytes


def _selected_amendment_native_mean(engine):
    """One real selected delta and its actual formal filter/describe products."""
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.operation_effects import resolve_operation_effect
    from tests.test_filter_scope_proof import _run_filter_actions
    loop,cfg,frame,proposal,_=_setup(engine)
    active=_suspend(loop,frame,proposal)
    pending_events=confirmation_runtime.confirmation_service(loop)._store(loop.session_id).events_path.read_bytes()
    selected=answer(loop,active,'confirm_amendment')
    root, ((_, continued), (produced, result), (described, detail)) = _run_filter_actions(loop,
        '继续同一orders业务，按已选日期范围生成子表，并报告子表amount均值。', [
            ('continue_analysis', {}),
            ('transform_data', {'name':'orders','operation':'filter',
                'condition':"day >= '2026-09-07' and day <= '2026-09-12'",'save_as':'orders_selected_window'}),
            ('describe_dataset', {'name':'orders_selected_window','record_count':True,'sum_columns':['amount']})])
    assert continued['status']=='continued'
    assert root['business_requirement_id'] == selected.resolution_params['necessary_scope_amendment']['business_requirement_id']
    assert produced and result.get('dataset')=='orders_selected_window',result
    assert described and detail.get('shape',{}).get('rows')==6,detail
    native=resolve_native_products(session_id=loop.session_id,receipt_id=described)[0]
    mean,=[c for c in native if c['target'].get('statistic')=='mean' and c['target'].get('metric')=='amount']
    # scope_request's frozen source is six10 followed by six20, independent of
    # this producer's result. The separate normal HTTP Window keeps its30.
    assert mean['value']==20 and mean['target']['source_scope']['parameters']==_AFTER['parameters']
    projected=effective(loop)
    owner=next(r for r in projected if r['id']==selected.resolution_params['necessary_scope_amendment']['requirement_id'])
    delivery,=owner['necessary_deliveries']
    assert delivery['scope']==_AFTER and not owner.get('confirmed_necessary_scope')
    assert owner['recorded_scope_amendments'][0]['full_scope_confirmed'] is False
    effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=produced)
    return loop,cfg,selected,owner,delivery,mean,effect,pending_events


def _read_amendment_ownership(state, history):
    from data_agent.agent.request_requirements import load_confirmed_scope_requirements
    ownership = {}
    load_confirmed_scope_requirements(state, history, amendment_ownership=ownership)
    return ownership


def _observe_amendment_projection(monkeypatch,state,requirement,mean,*,use_scope=True):
    """Project the actual Store once and observe what reaches the matcher."""
    from data_agent.agent.publication import deliveries,requirements
    from data_agent.session.history import load_canonical_history
    original_matches=deliveries.matches
    calls=[];proof_reads=[]
    ownership = {}
    if use_scope:
        ownership = _read_amendment_ownership(state, load_canonical_history(state.session_id))
        proof_reads.append([{'owner_id':key[0],'need_id':key[1],**deepcopy(value)} for key,value in ownership.items()])
    def reopened(*args,**kwargs):
        pytest.fail('The matcher must consume the provided proof without replaying the Store.')
    def match(delivery,row,expected,*,explicit=False):
        result=original_matches(delivery,row,expected,explicit=explicit)
        calls.append({'delivery_id':delivery['id'],'delivery':deepcopy(delivery),
            'row_id':row['id'],'row_kind':row['kind'],'declared_delivery_ids':deepcopy(row['declared_delivery_ids']),
            'requires_execution_binding':row.get('requires_execution_binding',False),
            'explicit':explicit,'matched':result})
        return result
    with monkeypatch.context() as patch:
        patch.setattr(_owner_data_agent_agent_request_requirements,'load_confirmed_scope_requirements',reopened)
        patch.setattr(deliveries,'matches',match)
        rows,projection=deliveries.project_deliveries([requirement],[mean],state=state,amendment_ownership=ownership)
    return {'rows':rows,'projection':projection,'matches':calls,'owner_proof_reads':proof_reads}


def test_selected_amendment_need_ownership_comes_from_real_store_not_cached_scope(engine,monkeypatch,tmp_path):
    from contextvars import Context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_canonical_history
    loop,cfg,selected,owner,delivery,mean,_,pending_events=_selected_amendment_native_mean(engine)
    state=loop.context.analysis_state;history=load_canonical_history(loop.session_id)
    proof=_read_amendment_ownership(state,history)
    key=(owner['id'],delivery['id']);assert set(proof)=={key}
    assert proof[key]['delivery']==delivery
    assert proof[key]['source_data_identities']==owner['source_data_identities']
    assert proof[key]['confirmation_id']==selected.confirmation_id and proof[key]['response_id']==selected.response_id
    cold=Context().run(lambda:_read_amendment_ownership(load_analysis_state(loop.session_id),load_canonical_history(loop.session_id)))
    assert cold==proof  # Own-session Store replay only, not a cold-frame grant.
    store=confirmation_runtime.confirmation_service(loop)._store(loop.session_id)
    before_events=store.events_path.read_bytes();before_snapshot=store.snapshot_path.read_bytes()
    before_requirements=deepcopy(state.answer_requirements);before_receipts=deepcopy(state.tool_receipts);before_plan=deepcopy(state.analysis_plan)
    positive=_observe_amendment_projection(monkeypatch,state,owner,mean)
    (tmp_path/'selected-amendment-positive.json').write_text(json.dumps(positive,ensure_ascii=False,indent=2),encoding='utf-8')
    assert positive['owner_proof_reads'] and len(positive['owner_proof_reads'])==1
    assert positive['matches'] and all(row['explicit'] is True and row['matched'] is True for row in positive['matches'])
    assert positive['projection'][delivery['id']]['claim_ids']==[mean['id']] and positive['projection'][delivery['id']]['gap'] is None
    assert all(delivery['id'] not in row['declared_delivery_ids'] for row in positive['matches'])
    # Replay the real pre-choice event prefix, then remove the actual original
    # log. The resolved snapshot and caller cache must not grant either case.
    absent=tmp_path/'selected-amendment-events.absent'
    for fault in ('unselected','missing_original'):
        if fault=='unselected':store.events_path.write_bytes(pending_events)
        else:store.events_path.rename(absent)
        try:
            loaded=store.read_only()
            assert loaded.integrity_status=='ok'
            if fault=='unselected':
                assert loaded.records and all(r.status.value!='resolved' for r in loaded.records.values())
            else:assert not loaded.records
            assert _read_amendment_ownership(state,history)=={}
            forged=deepcopy(owner)
            forged['_scope_amendment_subjects']=[{'claimed_selected_need':deepcopy(delivery)}]
            missing=_observe_amendment_projection(monkeypatch,state,forged,mean)
            (tmp_path/('selected-amendment-'+fault+'.json')).write_text(json.dumps(missing,ensure_ascii=False,indent=2),encoding='utf-8')
            assert missing['matches'] and all(row['explicit'] is False and row['matched'] is False for row in missing['matches'])
            assert not missing['projection'][delivery['id']]['claim_ids'] and missing['projection'][delivery['id']]['gap']
            if fault=='unselected':assert store.events_path.read_bytes()==pending_events
            else:assert not store.events_path.exists()
            assert store.snapshot_path.read_bytes()==before_snapshot
        finally:
            if fault=='unselected':store.events_path.write_bytes(before_events)
            else:absent.rename(store.events_path)
    assert _read_amendment_ownership(state,history)==proof
    assert store.events_path.read_bytes()==before_events and store.snapshot_path.read_bytes()==before_snapshot
    assert state.answer_requirements==before_requirements and state.tool_receipts==before_receipts and state.analysis_plan==before_plan


def test_selected_amendment_need_does_not_authorize_unselected_sibling_or_other_subject(engine,monkeypatch,tmp_path):
    from data_agent.agent.publication.deliveries import catalogue,matches
    from data_agent.session.history import load_canonical_history
    loop,_,selected,owner,delivery,mean,effect,_=_selected_amendment_native_mean(engine)
    state=loop.context.analysis_state
    proof=_read_amendment_ownership(state,load_canonical_history(loop.session_id))
    assert proof[(owner['id'],delivery['id'])]['delivery']==delivery
    original_row,=catalogue([mean],state=state)
    expected=owner['source_data_identities']
    assert not matches(delivery,original_row,expected) and matches(delivery,original_row,expected,explicit=True)
    positive=_observe_amendment_projection(monkeypatch,state,owner,mean)
    assert positive['matches'] and all(row['explicit'] is True and row['matched'] is True for row in positive['matches'])
    assert positive['projection'][delivery['id']]['claim_ids']==[mean['id']]
    store=confirmation_runtime.confirmation_service(loop)._store(loop.session_id)
    before_events=store.events_path.read_bytes();before_snapshot=store.snapshot_path.read_bytes()
    before_requirements=deepcopy(state.answer_requirements);before_receipts=deepcopy(state.tool_receipts);before_plan=deepcopy(state.analysis_plan)
    evidence={'positive':positive,'negative_cases':[]}
    for fault in ('sibling','different_window','full_parent','business','current_identity','delivery_owner','label'):
        changed=deepcopy(owner);changed_delivery=deepcopy(delivery)
        if fault=='sibling':
            # Caller-only adversarial ID; no receipt/execution ID is rewritten.
            changed_delivery['id']='need_'+'0'*24
            assert changed_delivery['id']!=delivery['id'] and (owner['id'],changed_delivery['id']) not in proof
        elif fault=='different_window':changed_delivery['scope']['parameters']['start_date']='2026-09-08'
        elif fault=='full_parent':changed_delivery['scope'].pop('parameters')
        elif fault=='business':changed['business_requirement_id']='unknown_other_business'
        elif fault=='current_identity':changed['source_data_identities']['orders']['fingerprint']='sha256:'+'0'*64
        elif fault=='delivery_owner':changed_delivery['requirement_id']='unknown_other_owner'
        else:changed_delivery['label']='Unselected caller description'
        changed['necessary_deliveries']=([deepcopy(delivery),changed_delivery]
            if fault=='sibling' else [changed_delivery])
        observed=_observe_amendment_projection(monkeypatch,state,changed,mean)
        evidence['negative_cases'].append({'fault':fault,**observed})
        (tmp_path/'selected-amendment-boundaries.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
        # Check the *new eligibility* at the original matcher call. A wrong
        # range/identity failing a later old predicate alone cannot satisfy this.
        rejected=[row for row in observed['matches'] if row['delivery']==changed_delivery]
        assert rejected and all(row['explicit'] is False for row in rejected),fault
        assert all(row['matched'] is False for row in rejected),fault
        assert not observed['projection'][changed_delivery['id']]['claim_ids'],fault
        if fault=='sibling':
            assert len(observed['owner_proof_reads'])==1 and observed['owner_proof_reads'][0]
            kept=[row for row in observed['matches'] if row['delivery']==delivery]
            assert kept and all(row['explicit'] is True and row['matched'] is True for row in kept)
            assert observed['projection'][delivery['id']]['claim_ids']==[mean['id']]
    # An ordinary unknown dl parameter with no v1 projection markers must not
    # add a selected-amendment Store query. This is a read-path control only;
    # its caller-only ID is never written to a receipt or granted execution.
    ordinary=deepcopy(owner);ordinary_delivery=deepcopy(delivery)
    ordinary_delivery['id']='dl_unselected_read_hint_control'
    ordinary['necessary_deliveries']=[ordinary_delivery]
    ordinary.pop('recorded_scope_amendments',None);ordinary.pop('_scope_amendment_subjects',None)
    ordinary_observation=_observe_amendment_projection(monkeypatch,state,ordinary,mean,use_scope=False)
    evidence['ordinary_delivery_read_path']=ordinary_observation
    (tmp_path/'selected-amendment-boundaries.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    assert ordinary_observation['owner_proof_reads']==[]
    assert ordinary_observation['matches'] and all(row['explicit'] is False and row['matched'] is False
        for row in ordinary_observation['matches'])
    assert not ordinary_observation['projection'][ordinary_delivery['id']]['claim_ids']
    # Narrow pure row controls preserve the old declaration gate. They make no
    # claim about executing an operation or proving an arbitrary Python method.
    python_row=deepcopy(original_row);python_row['requires_execution_binding']=True
    python_accepted=matches(delivery,python_row,expected,explicit=True)
    operation_row=deepcopy(original_row);operation_row['kind']='operation'
    operation_delivery=deepcopy(delivery);operation_delivery['kind']='operation'
    operation_delivery['scope']={'datasets':['orders'],'operation':{'action':effect['action'],'arguments':effect['arguments']}}
    operation_accepted=matches(operation_delivery,operation_row,expected,explicit=True)
    evidence['old_declaration_controls']={'python_requires_execution_binding':python_accepted,
        'operation_requires_original_declaration':operation_accepted,'scope':'Pure original matches declaration gate only; no native method claim'}
    (tmp_path/'selected-amendment-boundaries.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    assert not python_accepted and not operation_accepted
    assert _read_amendment_ownership(state,load_canonical_history(loop.session_id))==proof
    assert store.events_path.read_bytes()==before_events and store.snapshot_path.read_bytes()==before_snapshot
    assert state.answer_requirements==before_requirements and state.tool_receipts==before_receipts and state.analysis_plan==before_plan
