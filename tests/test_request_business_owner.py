from tests.support.publication_inputs import persist_original_data
from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
import data_agent.agent.publication.answer_source as _owner_data_agent_agent_publication_answer_source
from tests.support.component_drafts import component_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""Request, business transition and coverage share the original host owner.

Fixed semantic decisions only test the contract. Natural validation stays separate.
"""
from data_agent.agent.publication import accepted_answers as accepted_answer_owner
from copy import deepcopy

from tests.test_trusted_publication_semantics import engine
from tests.test_native_business_contracts import run, seed
import pytest


def test_current_original_source_failure_uses_host_evidence_status(engine, tmp_path, monkeypatch):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import digest, encode
    from tests.test_native_business_contracts import PublicModel
    loop,cfg=engine;seed(loop)
    original='交付当前orders的amount合计。'
    recorded=loop._record_turn_tool_result
    damaged=[]
    def corrupt(name,*args,**kwargs):
        rid=recorded(name,*args,**kwargs)
        if name=='describe_dataset' and rid:
            receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
            path=(cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']).resolve()
            assert path.is_relative_to((cfg.sessions_resolved/loop.session_id).resolve())
            raw=path.read_bytes();assert digest(raw.decode('utf-8'))==receipt['detail_ref']['sha256']
            (tmp_path/'original-source-receipt.bin').write_bytes(raw)
            path.write_bytes(b'{}');damaged.append(rid)
        return rid
    monkeypatch.setattr(loop,'_record_turn_tool_result',corrupt)
    author=PublicModel([('start_analysis',{'datasets':['orders']}),
        ('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})],partial=True, authorization_permissions='all')
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    result=loop.run_turn_structured(original)
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    host=answer['source_snapshot'];assert len(damaged)==1
    (tmp_path/'source-failure-answer.json').write_text(encode(answer),'utf-8')
    assert not host['claims'] and all(row['status']!='answered' for row in answer['requirement_outcomes']),result
    req, = host['requirements'];assert req['source_request']==original
    failed, = [gap for gap in loop.context.publication_read.gaps if gap.get('receipt_id') in damaged]
    assert failed['code']=='result_file_digest'
    review, = author.audit_requests
    assert not review['claims'] and not review['current_candidate']['products']
    assert not any(t['kind']=='claim' and t['disposition']=='accepted' for t in answer['render_trace'])


@pytest.mark.parametrize('case', ['selected_missing','unselected','satisfied','unassessed','explanation_missing','invalid_span','foreign_reference'])
def test_unavailable_source_product_only_explains_the_reviewed_original_result(case):
    from data_agent.agent.publication.contracts import source_gap_id, ContractError
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.publication.live_review import require_obligation_checks
    from tests.test_trusted_publication_pipeline import requirement, snapshot, draft, outcomes
    from tests.support.audit_return import bind, document
    original='交付当前orders的amount合计。'
    scope={'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}
    proof={'id':source_gap_id('actual_attempt',scope),'receipt_id':'actual_attempt','scope':scope}
    req=dict(requirement(),request_root=True,source_request=original,
        gap_context={'code':'source_trust_unavailable','datasets':['orders'],'products':[proof]})
    host=snapshot(requirements=[req])
    seen=[]
    def review(payload):
        seen.append(deepcopy(payload))
        assert not payload['claims']
        return bind(payload,document(payload,[{'part_id':p['part_id'],'disposition':'gap',
            'reason':'合计没有实际交付；描述符不是原始回执证明。'} for p in payload['parts']]))
    answer=compose_component(PublicationService(host,auditor=review), sections=_component_json.loads(draft(host,[])).get('sections', [])).as_dict()
    # The real evidence_insufficient positive lives immediately above, with
    # actual receipt bytes/SHA. A model's selection of this synthetic descriptor
    # cannot establish that live source failure or grant result completion.
    assert outcomes(answer)['r1']['status']=='failed' and answer['audit_status']=='reviewed' and len(seen)==1
    assert not any(t['kind']=='claim' and t['disposition']=='accepted' for t in answer['render_trace'])
    assert answer['source_snapshot']['requirements'][0]['gap'] is None
    selected=[] if case=='unselected' else ['foreign_gap' if case=='foreign_reference' else proof['id']]
    source={'start':0,'end':len(original)}
    part={'part_id':'root','kind':'request','text':original,'requirement_ids':['r1'],
        'claim_refs':[], 'support_refs':[proof['id']], 'retained_obligations':[{'source':source,'kind':'result'}]}
    check={'source':{'start':len(original) if case=='invalid_span' else 0,'end':len(original)},
        'kind':'explanation' if case=='explanation_missing' else 'result',
        'outcome':'satisfied' if case=='satisfied' else 'missing','support_refs':selected,
        'reason':'An unavailable product is not a completed original result.'}
    with pytest.raises(ContractError):
        require_obligation_checks({'claims':[],'requirements':[req]},part,
            {'disposition':'accept','obligation_checks':[check]}, {'root':part},{})


def test_closed_count_scope_does_not_make_a_broken_amount_product_necessary():
    from data_agent.agent.publication.audit import source_gap_products
    from data_agent.agent.publication.contracts import source_gap_id
    scope={'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}
    proof={'id':source_gap_id('actual_attempt',scope),'receipt_id':'actual_attempt','scope':scope}
    req={'necessary_scope':{'results':[{'scope':{'datasets':['orders'],'quantity':'rows'}}]},
        'gap_context':{'code':'source_trust_unavailable','datasets':['orders'],'products':[proof]}}
    assert source_gap_products(req)==[]
    req['necessary_scope']['results'].append({'scope':scope})
    assert source_gap_products(req)==[proof]


@pytest.mark.parametrize('missing', [False,True])
def test_unavailable_optional_product_preserves_independent_actual_result(missing):
    from data_agent.agent.publication.contracts import source_gap_id
    from data_agent.agent.publication.service import PublicationService
    from tests.test_trusted_publication_pipeline import requirement, snapshot, draft, claim, outcomes
    from tests.support.audit_return import bind, document
    scope={'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}
    proof={'id':source_gap_id('actual_attempt',scope),'receipt_id':'actual_attempt','scope':scope}
    original='报告记录数。'+('并交付amount合计。' if missing else '')
    req=dict(requirement(claims=['total']),request_root=True,source_request=original,
        gap_context={'code':'source_trust_unavailable','datasets':['orders'],'products':[proof]})
    host=snapshot(requirements=[req],claims=[claim(value=12)])
    def review(payload):
        part=payload['parts'][0]
        checks=[{'source':{'start':0,'end':6},'kind':'result','outcome':'satisfied',
                 'support_refs':['total'],'reason':'Original count oracle is 12.'}]
        if missing:checks.append({'source':{'start':6,'end':len(original)},'kind':'result','outcome':'missing',
            'support_refs':[proof['id']],'reason':'The independently required amount result lacks its current proof.'})
        return bind(payload,document(payload,[{'part_id':part['part_id'],
            'disposition':'reject' if missing else 'accept',
            'evidence_refs':['total'],'reason':'Original result and optional products are separate.',
            'obligation_checks':checks}]))
    answer=compose_component(PublicationService(host,auditor=review), sections=_component_json.loads(draft(host,[{'kind':'claim','ref':'total'}])).get('sections', [])).as_dict()
    assert outcomes(answer)['r1']['status']==('partial' if missing else 'answered')
    assert any(t.get('ref')=='total' and t['disposition']=='accepted' for t in answer['render_trace'])


@pytest.mark.parametrize('fault',['identity','dataset','duplicate'])
def test_unavailable_product_context_cannot_forge_a_proof_identity(fault):
    from data_agent.agent.publication.contracts import source_gap_id, ContractError
    from tests.test_trusted_publication_pipeline import requirement, snapshot
    scope={'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}
    proof={'id':source_gap_id('actual_attempt',scope),'receipt_id':'actual_attempt','scope':scope}
    if fault=='identity':proof['id']='gap_forged'
    if fault=='dataset':scope['datasets']=['foreign']
    products=[proof,deepcopy(proof)] if fault=='duplicate' else [proof]
    req=dict(requirement(),request_root=True,source_request='报告orders的amount合计。',
        gap_context={'code':'source_trust_unavailable','datasets':['orders'],'products':products})
    with pytest.raises(ContractError):snapshot(requirements=[req])


@pytest.mark.parametrize('case',['complete','unresolved','contested','missing_value','method_gap','foreign_evidence','mixed_gap'])
def test_full_hypothesis_result_requires_current_complete_measurement_and_cannot_borrow_auxiliary_success(case):
    from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
    from data_agent.agent.publication.live_review import scoped_request
    from tests.support.audit_return import bind,document
    from tests.support.audit_return import review_parts
    measure={'id':'measurement','label':'当前测量','value':60,'target':{}}
    if case=='missing_value':measure['value']=None
    if case in {'method_gap','mixed_gap'}:measure['target']['completion_gap']={'status':'evidence_insufficient','reason':'Original method not validated.'}
    original='检验当前假设：amount changes'
    request={'schema':AUDIT_REQUEST_SCHEMA,'claims':[measure,{'id':'auxiliary','label':'辅助统计','value':12,'target':{}}],
        'requirements':[{'id':'business','claim_ids':[]}],
        'parts':[{'part_id':'hypothesis-part','kind':'hypothesis','hypothesis_id':'actual-candidate',
                  'text':'amount changes','claim_refs':['measurement'],'requirement_ids':['business']},
                 {'part_id':'original-request','kind':'request','request_root':True,'text':original,
                  'claim_refs':['measurement','auxiliary'],'requirement_ids':['business'],
                  'support_refs':['hypothesis-part','auxiliary'],
                  'retained_obligations':[{'source':{'start':0,'end':len(original)},'kind':'result'}]}]}
    request=scoped_request(request)
    before=deepcopy(request)
    def review(payload):
        relation=case if case in {'unresolved','contested'} else 'supported'
        support=['hypothesis-part']+(['auxiliary'] if case=='mixed_gap' else [])
        wire=document(payload,[
            {'part_id':'hypothesis-part','disposition':'accept','relation':relation,
             'evidence_refs':['auxiliary' if case=='foreign_evidence' else 'measurement'],
             'limitations':['Fixed transport only; no natural semantic verdict.'],'reason':'Original current measured relation.'},
            {'part_id':'original-request','disposition':'accept','reason':'Fixed original result coverage.',
             'evidence_refs':support,'obligation_checks':[{'source':{'start':0,'end':len(original)},
                 'kind':'result','outcome':'satisfied','support_refs':support,'reason':'Retained relation is the requested result.'}]}])
        if case=='foreign_evidence':wire['decisions']['part_0']['evidence_refs']=['auxiliary']
        return bind(payload,wire)
    decisions,status=review_parts(request,review)
    if case=='complete':
        assert status=='reviewed' and decisions['original-request']['disposition']=='accept'
    else:
        assert decisions['original-request']['disposition']=='unassessed'
        assert decisions['original-request']['issue']['code']==('audit_unit_composition' if case=='foreign_evidence' else 'audit_obligation_result')
        if case=='foreign_evidence':assert decisions['hypothesis-part']['issue']['code']=='invalid_fields'
    assert request==before


@pytest.mark.parametrize('fault',['foreign_hypothesis_id','foreign_business_ref'])
def test_hypothesis_review_identity_and_foreign_business_evidence_are_host_bound(fault):
    from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
    from tests.support.publication_runtime import reference_slots
    from tests.support.audit_return import review_parts
    from tests.support.audit_return import document,bind
    from data_agent.agent.publication.live_review import scoped_request
    request={'schema':AUDIT_REQUEST_SCHEMA,'claims':[{'id':'current-measurement','label':'原业务测量','value':1},
                                                 {'id':'foreign-measurement','label':'其他业务测量','value':1}],
        'requirements':[{'id':'original-business','claim_ids':['current-measurement']},
                        {'id':'other-business','claim_ids':['foreign-measurement']}],
        'parts':[{'part_id':'current-hypothesis-part','kind':'hypothesis','hypothesis_id':'current-hypothesis',
                  'text':'原业务的自由候选命题。','requirement_ids':['original-business'],'claim_refs':['current-measurement']},
                 {'part_id':'foreign-hypothesis-part','kind':'hypothesis','hypothesis_id':'foreign-hypothesis',
                  'text':'其他业务的独立候选。','requirement_ids':['other-business'],'claim_refs':['foreign-measurement']}]}
    request=scoped_request(request)
    before=deepcopy(request)
    wire=document(request,[{'part_id':p['part_id'],'disposition':'accept','relation':'supported',
        'reason':'固定引用边界反例；不判断命题真实语义。','evidence_refs':p['claim_refs'],
        'limitations':['固定机械返回，不签自然语义。']} for p in request['parts']])
    accepted,status=review_parts(request,lambda _:bind(request,wire))
    assert status=='reviewed' and all(r['disposition']=='accept' for r in accepted.values())
    changed=deepcopy(wire)
    if fault=='foreign_hypothesis_id':changed['decisions']['part_0']['hypothesis_id']='foreign-hypothesis'
    else:
        foreign=next(slot for slot,ref in reference_slots(request).items() if ref=='foreign-measurement')
        changed['decisions']['part_0']['evidence_refs']={foreign:True}
    decisions,status=review_parts(request,lambda _:bind(request,changed))
    assert status=='incomplete'
    assert decisions['current-hypothesis-part']['disposition']=='unassessed'
    assert decisions['foreign-hypothesis-part']['disposition']=='accept'
    assert request==before


def test_metadata_lookup_cannot_inherit_a_producer_step_or_deliveries(engine):
    loop, _ = engine
    seed(loop)
    run(loop, '核orders的记录数，再查找相关工具。', [
        ('describe_dataset', {'name':'orders','record_count':True}),
        ('tool_search', {'keyword':'correlation_analysis'})], authorization_permissions='all')
    state = loop.context.analysis_state
    producer = next(r for r in state.tool_receipts if r['tool_name']=='describe_dataset')
    lookup = next(r for r in state.tool_receipts if r['tool_name']=='tool_search')
    assert producer['required_delivery_ids'] and producer['data_identities']
    assert not lookup['required_delivery_ids'] and not lookup['execution_deliveries']
    assert not {'plan_id','step_id','plan_sha256','task_id'}.intersection(lookup) and not lookup['data_identities']
    assert lookup['requirement_ids'] == [state.answer_requirements[0]['id']]


@pytest.mark.parametrize('fault',[None,'cursor','foreign_business','withdrawn','historical_exploration_label','receipt_owner','dispatch','source','bytes'])
def test_metadata_reuse_requires_current_business_and_original_receipt_without_read_grant(engine,fault):
    from data_agent.agent.publication.source_archives import _receipt_bound_metadata_current
    loop,_=engine;seed(loop)
    run(loop,'核orders当前记录数。',[('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})], authorization_permissions='all')
    ctx=loop.context;state=ctx.analysis_state
    receipt=next(r for r in state.tool_receipts if r['tool_name']=='describe_dataset')
    identity=deepcopy(receipt['data_identities']['orders'])
    assert _receipt_bound_metadata_current(ctx,'orders',identity,metadata_selection=None)
    if fault=='cursor':state.active_business_requirement_id='other-business'
    elif fault=='foreign_business':
        from data_agent.agent.request_context import current_request_root
        current_request_root(state,loop.messages)['business_requirement_id']='other-business'
    elif fault=='withdrawn':state.answer_requirements[0]['lifecycle_status']='withdrawn'
    elif fault=='historical_exploration_label':receipt['exploration_only']=True
    elif fault=='receipt_owner':receipt['requirement_ids']=['other-request']
    elif fault=='dispatch':receipt['execution_binding_ref']['sha256']='sha256:'+'f'*64
    elif fault=='source':identity['fingerprint']='sha256:'+'f'*64
    elif fault=='bytes':receipt['detail_ref']['sha256']='sha256:'+'f'*64
    scope=deepcopy(vars(ctx.workspace_scope))
    assert _receipt_bound_metadata_current(ctx,'orders',identity,metadata_selection=None) == (fault in {None,'cursor','historical_exploration_label'})
    assert vars(ctx.workspace_scope)==scope


def test_missing_source_and_unbound_annotation_retain_one_real_gap_without_business(engine, monkeypatch):
    from tests.support.n2_browser_author import missing_orders_action
    from tests.test_n2_publication_simplification import ReceiptAuthor
    from tests.test_n2_request_delivery import RemainingReview
    from data_agent.agent.publication.answer_source import source_lookups, answer_baselines
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_canonical_history
    loop, _ = engine
    text = '请分析名为 missing_orders 的数据集；如果不存在，请明确说明缺口，并只给一个具体下一步动作，不要列出多个替代路径，不要编造结果或宣称完成。'
    loop.client = ReceiptAuthor([missing_orders_action()], lambda row: False,
                                [{'purpose': 'knowledge', 'text': '尚未取得数据，原分析未完成。请上传 missing_orders 的原始数据文件。'}], authorization_permissions='all')
    review = RemainingReview(authorization_permissions='all')
    loop.auxiliary_llm_client = review
    review.review_originals.add(text)
    review.review_texts.update(['尚未取得数据，原分析未完成。请上传 missing_orders 的原始数据文件。'])
    declare_review_original(loop,original=text)
    loop.run_turn_structured(text)
    state = loop.context.analysis_state
    assert not state.active_business_requirement_id and not state.tool_receipts
    assert not state.evidence_records and 'analysis_plan' not in state.to_dict()
    issues = [m['tool_issue'] for m in loop.messages if m.get('tool_issue')]
    assert {i['code'] for i in issues} == {'business_source_missing'}
    assert all(i['fault_scope']=='call' and i['recoverability']=='correct_proposal' for i in issues)
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    root = answer['source_snapshot']['requirements'][0]
    assert root['verified_limits'][0]['kind']=='dataset_absence'
    assert root['verified_limits'][0]['dataset']=='missing_orders'
    assert not answer['source_snapshot']['claims'] and answer['requirement_outcomes'][0]['status']=='partial'
    assert '请上传' in answer['body'] and len(review.wire) == 1
    # Sealed history may stay offered. Only the actual selected-fresh owner
    # can grant current reuse, including the original dataset-absence boundary.
    import data_agent.agent.publication.runtime as publication
    from data_agent.agent.publication.contracts import ContractError
    baseline_ref = deepcopy(state.accepted_answers[-1])
    original_sources_current = accepted_answer_owner.answer_sources_current
    source_observations = []
    def observe_sources_current(owner, snapshot):
        result = original_sources_current(owner, snapshot)
        source_observations.append((snapshot == answer['source_snapshot'], result))
        return result
    monkeypatch.setattr(accepted_answer_owner, 'answer_sources_current', observe_sources_current)
    assert not any(_owner_data_agent_agent_publication_answer_source._baseline_product_views(loop, baseline_ref).values())
    assert source_observations == [(True, True)]
    # Absence is a live storage observation; a later object is not still absent.
    import pandas as pd
    loop.prepare_for_bound_upload()
    from tests.support.publication_inputs import persist_original_data
    persist_original_data(loop,'missing_orders',pd.DataFrame({'amount':[10]}))
    lookups = source_lookups(loop, load_canonical_history(loop.session_id), root['source_turn'])
    assert lookups and all(item['kind']=='dataset_presence' for item in lookups)
    sealed = [item for item in answer_baselines(loop) if item['answer_id'] == answer['answer_id']]
    assert len(sealed) == 1 and sealed[0]['body'] == answer['body']
    source_observations.clear()
    with pytest.raises(ContractError) as rejected:
        _owner_data_agent_agent_publication_answer_source._baseline_product_views(loop, baseline_ref)
    assert rejected.value.code == 'stale_answer_baseline'
    assert source_observations == [(True, False)], 'Reach the actual absence-currentness guard, not another earlier error.'
    assert state.accepted_answers == [baseline_ref] and not state.tool_receipts
    assert read_answer(loop.session_id, state.accepted_answers[-1]) == answer


def test_original_consultation_avoids_data_review_and_invented_data_work(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    text = '没有文件，解释回归分析与因果识别的区别。'
    model = _NativeProductModel('回归描述变量间的条件关系，不能据此证明因果。', None, None, None, [], authorization_permissions='all')
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop,original=text)
    result=loop.run_turn_structured(text)
    assert len(model.audit_requests)==1
    assert '回归描述变量间的条件关系' in result.content
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert answer['body']==result.content and answer['audit_status']=='reviewed'
    assert answer['requirement_outcomes'][0]['status']=='answered'
    assert answer['source_snapshot']['claims']==[]
    assert answer['source_snapshot']['requirements'][0]['source_request']==text
    assert not loop.context.analysis_state.tool_receipts
    assert not loop.context.analysis_state.active_business_requirement_id


def test_unbound_preview_cannot_create_a_business_or_be_adopted_later(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    seed(loop)
    run(loop, '先查看orders结构，尚未选择业务。', [('preview_data', {'name':'orders','n':2})],authorized_sources=[], authorization_permissions='all')
    state = loop.context.analysis_state
    assert not state.active_business_requirement_id
    assert not any(r.get('business_requirement_id') for r in state.answer_requirements)
    assert 'analysis_plan' not in state.to_dict()
    assert not state.tool_receipts
    assert any('execution_not_authorized' in str(message.get('content',''))
               for message in loop.messages if message.get('role')=='tool')
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    assert not answer['source_snapshot']['claims']


def test_request_projection_does_not_invent_a_business_owner(engine):
    from data_agent.agent.request_context import ensure_request_root
    loop, _ = engine
    loop.messages = [{'role':'user','content':'同一业务换成新版本。','request_id':'source_change'}]
    loop._reset_turn_tracking(); loop._auto_save()
    root = ensure_request_root(loop)
    from data_agent.agent.publication.snapshots import snapshot_for_turn
    req = next(r for r in snapshot_for_turn(loop).as_dict()['requirements'] if r['id']==root['id'])
    assert 'business_context' not in req


def test_coverage_identity_belongs_to_host_slots_not_repeated_part_ids():
    from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA, decision_slots
    from data_agent.agent.publication.live_review import scoped_request, review_view
    request = {'schema':AUDIT_REQUEST_SCHEMA, 'claims':[], 'requirements':[{'id':'root','claim_ids':[]}],
        'parts':[{'part_id':'request:origin','kind':'request','request_root':True, '_duty_review':True,
        'source_turn':'origin','text':'原问题','requirement_ids':['root'],'claim_refs':[],
        'support_refs':['fact'],'business_task':{'owner_id':'root'}}]}
    request = scoped_request(request)
    assert decision_slots(request)['part_0']['part_id']=='request:origin'
    view=review_view(request)
    assert set(view['parts'])=={'part_0'} and 'coverage' not in view
    assert not {'part_id','required_operations'} & view['parts']['part_0'].keys()
    assert view['response_contract']['command']=='submit_review'
    assert view['response_contract']['decision_slots']==['part_0']


@pytest.mark.parametrize('selected',[False,True])
@pytest.mark.parametrize('prose_disposition',['accept','reject'])
def test_available_internal_detail_is_not_automatically_published_or_required(prose_disposition,selected):
    from tests.test_trusted_publication_pipeline import requirement,claim,snapshot,draft,text_part,outcomes
    from data_agent.agent.publication.service import PublicationService
    from tests.support.audit_return import bind,document
    req=dict(requirement(),request_root=True,source_request='报告当前总额；说明它仅限已上传记录。',
        context_claim_ids=['total','internal_detail'],product_claim_ids=['total','internal_detail'])
    detail=claim('internal_detail',{'path':'private/details.json','offset':0,'raw':'internal-json-only'})
    host=snapshot(requirements=[req],claims=[claim(),detail])
    seen=[]
    def review(request):
        seen.append(deepcopy(request))
        content=next(p for p in request['parts'] if p['kind']=='text')
        root=next(p for p in request['parts'] if p['kind']=='request')
        rows=[dict(part_id=content['part_id'],disposition=prose_disposition,reason='Fixed original scope decision.',evidence_refs=['total']),
            dict(part_id=root['part_id'],disposition=prose_disposition,reason='Fixed retained-body coverage.',
                evidence_refs=['total']+([content['part_id']] if prose_disposition=='accept' else []),
                obligation_checks=[dict(source=dict(start=0,end=len(root['text'])),kind='result',
                    outcome='satisfied' if prose_disposition=='accept' else 'missing',support_refs=['total'],reason='Fixed independent total witness.')])]
        return bind(request,document(request,rows))
    from data_agent.agent.publication.answer_references import build_reference_catalog
    catalog=build_reference_catalog(host.as_dict()['claims'])
    ref, = [key for key,row in catalog.items() if row['kind']=='quantity' and row['claim_id']=='total']
    answer=compose_component(PublicationService(host,auditor=review),
        selected={('claim',ref):['r1'] for ref in ['total']+(['internal_detail'] if selected else [])},
        sections=_component_json.loads(draft(host,[
        {'kind':'claim','ref':'total'},*([{'kind':'claim','ref':'internal_detail'}] if selected else []),
        {'kind':'text','purpose':'interpretation','runs':[{'text':'当前总额为'},
            {'ref':ref},{'text':'，仅限已上传记录。'}],'claim_refs':['total']}])).get('sections', [])).as_dict()
    assert len(seen)==1 and {c['id'] for c in seen[0]['claims']}=={'total','internal_detail'}
    assert '120' in answer['body'] and ('internal-json-only' in answer['body'])==selected
    assert set(c['id'] for c in answer['source_snapshot']['claims'])=={'total','internal_detail'}
    assert outcomes(answer)['r1']['status']==('answered' if prose_disposition=='accept' else 'partial')
    assert any(t.get('ref')=='internal_detail' and t['disposition']=='accepted' for t in answer['render_trace'])==selected


def test_review_slots_are_frozen_sets_and_duplicate_json_is_never_repaired():
    from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
    from data_agent.agent.publication.audit import review_frame
    from tests.support.audit_return import review_parts, admit_review
    from data_agent.agent.publication.contracts import ContractError,encode
    from tests.support.audit_return import bind,document
    from data_agent.llm.client import Response,bind_request_frame,bind_request_purpose
    from data_agent.agent.publication.live_review import scoped_request, review_view
    from data_agent.agent.publication.answer_references import build_reference_catalog, compile_runs
    request={'schema':AUDIT_REQUEST_SCHEMA,'claims':[{'id':'exact-long-proof-identity','label':'原值','value':120}],
        'requirements':[{'id':'root','claim_ids':['exact-long-proof-identity']}],
        'parts':[{'part_id':'exact-long-text-identity','kind':'text','text':'原值120。',
            'requirement_ids':['root'],'claim_refs':['exact-long-proof-identity']}]}
    catalog=build_reference_catalog(request['claims'])
    ref, = [key for key,row in catalog.items() if row['kind']=='quantity']
    compiled=compile_runs([{'text':'原值'},{'ref':ref},{'text':'。'}],catalog)
    assert compiled['text']==request['parts'][0]['text']
    request['parts'][0]['host_bindings']=compiled['host_bindings']
    request=scoped_request(request)
    wire=document(request,[dict(part_id=request['parts'][0]['part_id'],disposition='accept',reason='Fixed identity.',
        evidence_refs=['exact-long-proof-identity'])])
    assert 'part_id' not in wire['decisions']['part_0']
    assert 'semantic_sources' not in wire['decisions']['part_0']
    assert review_view(request)['parts']['part_0']['sources']==['c0']
    bound=bind(request,wire)
    result,status=review_parts(request,lambda _:bound)
    assert status=='reviewed' and result['exact-long-text-identity']['mechanical_sources']['claims']==['exact-long-proof-identity']
    raw=encode(wire)
    frame=review_frame(request)
    with bind_request_purpose('publication_review'),bind_request_frame(frame):
        bad=Response(text=raw.replace('"decisions":','"decisions":{},"decisions":',1))
    with pytest.raises(ContractError,match='重复'):admit_review(request,bad,expected_frame=frame)


def test_partial_original_can_be_rewritten_without_completing_missing_analysis(engine, tmp_path):
    import json
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_native_business_contracts import PublicModel
    from tests.support.publication_runtime import NativeRewriteModel
    loop,cfg=engine
    frame=loop.context.workspace.get('orders').copy();frame['amount']=10
    persist_original_data(loop,'orders',frame)
    loop.context.workspace.persist_dataset(loop.session_id,'orders');seed(loop)
    class Partial(PublicModel):
        def chat(self,messages,system='',**kwargs):
            response=super().chat(messages,system=system,**kwargs)
            for call in response.tool_calls:
                if call.name=='submit_answer':
                    view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                    call.arguments['products']=[slot for slot,row in model_product_slots(view).items()
                        if row['kind']=='claim' and row['target'].get('statistic')=='sum']
            return response
    first=Partial([('start_analysis',{'datasets':['orders']}),
        ('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})],partial=True, authorization_permissions='all')
    first.terminal_content=[{'purpose':'limitation','text':'未来窗口未观测，增长验证仍未完成。'}]
    loop.client=loop.auxiliary_llm_client=first
    declare_review_original(loop,original='报告当前总额并验证未来增长。')
    loop.run_turn_structured('报告当前总额并验证未来增长。')
    state=loop.context.analysis_state;ref=deepcopy(state.accepted_answers[-1])
    original=read_answer(loop.session_id,ref);raw=(cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()
    prior={row['requirement_id'] for row in original['requirement_outcomes']}
    assert {row['status'] for row in original['requirement_outcomes']}=={'partial'}
    receipts=deepcopy(state.tool_receipts)
    rewrite=NativeRewriteModel('business')
    rewrite.review_originals.add('报告当前总额并验证未来增长。')
    rewrite.terminal_content=[{'purpose':'interpretation',
        'text':'负责人可核对当前原总额；未来窗口未观测，增长验证仍未完成。'}]
    loop.client=loop.auxiliary_llm_client=rewrite
    declare_review_original(loop,original='请向负责人改写原答，保留数值与未完成项。')
    result=loop.run_turn_structured('请向负责人改写原答，保留数值与未完成项。')
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    old=[row for row in answer['requirement_outcomes'] if row['requirement_id'] in prior]
    current=[row for row in answer['requirement_outcomes'] if row['requirement_id'] not in prior]
    assert old and {row['status'] for row in old}=={'partial'}
    assert current and {row['status'] for row in current}=={'answered'},result
    assert state.tool_receipts==receipts and read_answer(loop.session_id,ref)==original
    assert (cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()==raw
    assert len(rewrite.audit_requests)==1
    (tmp_path/'partial-style-answer.json').write_text(json.dumps(answer,ensure_ascii=False),encoding='utf-8')
    assert '未来窗口未观测' in answer['body'] and '120' in answer['body']
    style=next(row for row in answer['source_snapshot']['requirements'] if row.get('answer_style'))
    assert style['answer_baseline']['answer_id']==original['answer_id']
    assert style['answer_baseline']['requirement_outcomes']==original['requirement_outcomes']
    from data_agent.agent.publication.answer_source import _published_obligation_checks
    old_requirement=next(r for r in answer['source_snapshot']['requirements'] if r['id'] in prior)
    visible={c['id'] for c in answer['source_snapshot']['claims']}
    assert not _published_obligation_checks(answer,old_requirement,visible)
    follow=PublicModel([('continue_analysis',{})],partial=True,root_kind='result', authorization_permissions='all')
    follow.review_originals.update({'报告当前总额并验证未来增长。','请向负责人改写原答，保留数值与未完成项。'})
    follow.terminal_content=[{'purpose':'limitation','text':'未来窗口仍未观测；保留原增长验证缺口。'}]
    loop.client=loop.auxiliary_llm_client=follow
    declare_review_original(loop,original='继续原业务，保留未完成项，不新增计算。')
    loop.run_turn_structured('继续原业务，保留未完成项，不新增计算。')
    continued=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(o['status']=='partial' for o in continued['requirement_outcomes'] if o['requirement_id'] in prior)
    assert len(follow.audit_requests)==1, 'No inherited whole-request completion may skip the independent gap criterion.'
    assert any(p['kind']=='request' and p['text']=='报告当前总额并验证未来增长。'
               for p in follow.audit_requests[0]['parts'].values())
    assert [r for r in state.tool_receipts if r['tool_name']=='describe_dataset']==[
        r for r in receipts if r['tool_name']=='describe_dataset']


def test_real_completion_then_repeated_exact_rewrite_does_not_revive_partial_ancestor(engine):
    import json
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response,ToolCall
    from tests.support.execution_authorization import authorization_response,is_authorization_request
    from tests.support.publication_runtime import NativeRewriteModel,is_publication_review
    loop,cfg=engine;seed(loop)
    from tests.test_n2_current_evidence import DirectMain,ContinueMain
    first=DirectMain('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]}, authorization_permissions='all')
    first.expected_root_outcome='missing';first.expected_result_available=False
    loop.client=loop.auxiliary_llm_client=first
    declare_review_original(loop,original='请报告 orders 的记录数与 amount 合计，并说明仍未核验的口径。')
    loop.run_turn_structured('请报告 orders 的记录数与 amount 合计，并说明仍未核验的口径。')
    state=loop.context.analysis_state;original_ref=deepcopy(state.accepted_answers[-1])
    original=read_answer(loop.session_id,original_ref)
    original_raw=(cfg.sessions_resolved/loop.session_id/original_ref['path']).read_bytes()
    owner=state.active_business_requirement_id
    assert next(o for o in original['requirement_outcomes'] if o['requirement_id']==owner)['status']=='partial'
    second=ContinueMain();second.actions.append(('describe_dataset',{
        'name':'orders','record_count':False,'sum_columns':['amount']}))
    second.authorization_permissions=('continue_analysis','describe_dataset');second.batch_actions=True
    second.expected_root_kind='result'
    second.review_originals.add('请报告 orders 的记录数与 amount 合计，并说明仍未核验的口径。')
    second.product_filters=[{'kind':'claim','tool':'describe_dataset','quantity':'sum'}]
    second.terminal_content=[{'purpose':'limitation','text':'金额单位仍未知。'}]
    loop.client=loop.auxiliary_llm_client=second
    declare_review_original(loop,original='继续原业务，只补算尚缺的 amount 合计，保留前次记录数。')
    loop.run_turn_structured('继续原业务，只补算尚缺的 amount 合计，保留前次记录数。')
    selected=read_answer(loop.session_id,state.accepted_answers[-1])
    assert next(o for o in selected['requirement_outcomes'] if o['requirement_id']==owner)['status']=='answered'
    receipts=deepcopy(state.tool_receipts)
    class Exact(NativeRewriteModel):
        def __init__(self):
            super().__init__()
            self.terminal_content=[{'purpose':'limitation','text':'保留原记录数和原总额；金额单位仍未知。'}]
        def chat(self,messages,system='',tools=None,**kwargs):
            if is_authorization_request(tools):
                request=json.loads(messages[-1]['content']);self.authorization_requests.append(request)
                return authorization_response(request,permitted='none',answer_id=selected['answer_id'])
            if is_publication_review(system):return super().chat(messages,system,tools,**kwargs)
            view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
            from tests.support.rewrite_author import rewrite_response
            slot, = [slot for slot,aid in view['answer_slots'].items() if aid==selected['answer_id']]
            return rewrite_response(view,source_answer=slot,audience='plain',scope='turn',
                content=deepcopy(self.terminal_content),call_id='exact_write')
    for prompt in ('准确改写刚才补齐的原答。','再次准确改写刚才原答。'):
        author=Exact()
        author.review_originals.update({'请报告 orders 的记录数与 amount 合计，并说明仍未核验的口径。','继续原业务，只补算尚缺的 amount 合计，保留前次记录数。','准确改写刚才补齐的原答。','再次准确改写刚才原答。'})
        loop.client=loop.auxiliary_llm_client=author
        declare_review_original(loop,original=prompt)
        result=loop.run_turn_structured(prompt)
        current=read_answer(loop.session_id,state.accepted_answers[-1])
        assert all(o['status']=='answered' for o in current['requirement_outcomes']), (result,current['requirement_outcomes'])
        assert len(author.audit_requests)==1
        selected=current
    assert state.tool_receipts==receipts
    assert read_answer(loop.session_id,original_ref)==original
    assert (cfg.sessions_resolved/loop.session_id/original_ref['path']).read_bytes()==original_raw


@pytest.mark.parametrize('calculation',['missing_total','missing_total_merge','repeated_rows','unrelated_total'])
def test_same_turn_completion_and_rewording_requires_the_original_missing_measurement(engine,calculation):
    import json
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_native_business_contracts import PublicModel
    from tests.test_n2_current_evidence import DirectMain
    from tests.support.execution_authorization import authorization_response,is_authorization_request
    from tests.support.publication_runtime import is_publication_review,public_product_slots
    loop,cfg=engine
    frame=loop.context.workspace.get('orders').copy();frame['other']=7
    from tests.support.publication_inputs import persist_original_data
    persist_original_data(loop,'orders',frame);seed(loop)
    original_text='请报告 orders 的记录数与 amount 合计，并说明仍未核验的口径。'
    first=DirectMain('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]}, authorization_permissions='all')
    first.expected_root_outcome='missing';first.expected_result_available=False
    loop.client=loop.auxiliary_llm_client=first;
    declare_review_original(loop,original=original_text)
    loop.run_turn_structured(original_text)
    state=loop.context.analysis_state;reference=deepcopy(state.accepted_answers[-1])
    original=read_answer(loop.session_id,reference)
    owner=state.active_business_requirement_id
    assert next(o for o in original['requirement_outcomes'] if o['requirement_id']==owner)['status']=='partial'
    old_raw=(cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()
    args={'name':'orders','record_count':calculation=='repeated_rows',
          'sum_columns':['amount'] if calculation.startswith('missing_total') else ['other'] if calculation=='unrelated_total' else []}
    class Combined(PublicModel):
        def __init__(self):
            super().__init__([('continue_analysis',{}),('describe_dataset',args)],partial=calculation!='missing_total_merge', authorization_permissions='all')
            self.added_read=False
            self.review_originals.add(original_text)
            self.terminal_content=[{'purpose':'limitation','text':'合并保留原记录数与本轮保留的结果；金额单位仍未知。'}]
        def chat(self,messages,system='',tools=None,**kwargs):
            if is_authorization_request(tools):
                request=json.loads(messages[-1]['content']);self.authorization_requests.append(request)
                business, = [row['business_id'] for row in request['prior_business']
                    if row.get('text')==original_text]
                return authorization_response(request,permitted=('continue_analysis','describe_dataset','read_file'),
                    history_business_id=business,answer_id=original['answer_id'])
            if is_publication_review(system):return super().chat(messages,system,tools,**kwargs)
            view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
            slot, = [slot for slot,aid in view['answer_slots'].items() if aid==original['answer_id']]
            if not self.added_read:
                detail=view['answer_details'][slot]
                self.actions.append(('read_file',{'path':detail['path'],'expected_sha256':detail['expected_sha256'],
                    'view':'accepted_answer','source_answer':slot,'scope':'turn','offset':0,'max_chars':2000}))
                self.added_read=True
            if self.actions:return super().chat(messages,system,tools,**kwargs)
            assert 'rewrite_answer' not in {t['name'] for t in tools}
            filters=[{'kind':'claim','statistic':'rows'}]
            if calculation!='missing_total':filters.append({'kind':'claim','statistic':'sum'})
            return Response(tool_calls=[ToolCall('merged_current_delivery','submit_answer',{
                'products':public_product_slots(view,filters),
                'content':deepcopy(self.terminal_content)})])
    author=Combined();loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original='继续原业务，补算尚缺的 amount 合计，并按原答改写；保留记录数与限制。')
    result=loop.run_turn_structured('继续原业务，补算尚缺的 amount 合计，并按原答改写；保留记录数与限制。')
    current=read_answer(loop.session_id,state.accepted_answers[-1])
    status=next(o['status'] for o in current['requirement_outcomes'] if o['requirement_id']==owner)
    assert status==('answered' if calculation=='missing_total_merge' else 'partial'),(result,current['requirement_outcomes'])
    if calculation=='missing_total_merge':
        total, = [c for c in current['source_snapshot']['claims'] if c['target'].get('statistic')=='sum'
                  and c['target'].get('metric')=='amount']
        assert total['value']==180
        assert any(t['kind']=='claim' and t['ref']==total['id'] and t['disposition']=='accepted'
                   for t in current['render_trace'])
    if calculation=='missing_total':
        total, = [c for c in current['source_snapshot']['claims'] if c['target'].get('statistic')=='sum'
                  and c['target'].get('metric')=='amount']
        requirement=next(r for r in current['source_snapshot']['requirements'] if r['id']==owner)
        assert total['id'] not in requirement['claim_ids'] and total['value']==180
        assert next(o for o in current['requirement_outcomes'] if o['requirement_id']==owner)['status']=='partial'
        assert not any(t['kind']=='claim' and t['ref']==total['id'] and t['disposition']=='accepted'
                       for t in current['render_trace'])
        assert any(r['tool_name']=='describe_dataset' and r['arguments'].get('sum_columns')==['amount']
                   for r in state.tool_receipts)
    assert len(author.authorization_requests)==len(author.audit_requests)==1
    assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==old_raw
    assert read_answer(loop.session_id,reference)==original


def test_new_business_is_an_explicit_original_domain_transaction(engine):
    from data_agent.tools.registry import registry
    loop, _ = engine
    seed(loop)
    assert registry.get('start_analysis') is not None
    run(loop, '计算orders记录数和amount总额。', [('start_analysis', {'datasets':['orders']}),
        ('describe_dataset', {'name':'orders','record_count':True,'sum_columns':['amount']})], authorization_permissions='all')
    state = loop.context.analysis_state
    root = state.answer_requirements[0]
    assert root['id'] == root['business_requirement_id'] == state.active_business_requirement_id
    assert root['business_request']['action'] == 'start_analysis'
    assert not root.get('necessary_deliveries')


def test_shared_model_fixture_uses_the_explicit_transaction(engine):
    loop, _ = engine
    seed(loop)
    model, result = run(loop, '计算orders记录数及amount总额。', [
        ('describe_dataset', {'name':'orders','record_count':True,'sum_columns':['amount']})], authorization_permissions='all')
    assert loop.context.analysis_state.accepted_answers, (result, model.calls, loop.messages[-3:])


@pytest.mark.parametrize('method,args',[
    ('preview_data',{'name':'v2','n':2}),
    ('describe_dataset',{'name':'v2','record_count':True,'sum_columns':['amount']}),
])
def test_reading_new_source_cannot_replace_or_create_the_existing_business(engine,method,args):
    import pandas as pd
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine;seed(loop)
    run(loop,'原业务：计算orders记录数及amount总额。',[
        ('describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']})], authorization_permissions='all')
    state=loop.context.analysis_state;owner=state.active_business_requirement_id
    original=deepcopy(state.answer_requirements)
    old_answer=read_answer(loop.session_id,state.accepted_answers[-1])
    source=cfg.workspace_resolved/'new-version.csv';source.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame({'amount':[3,4]}).to_csv(source,index=False)
    run(loop,'将同一业务换成v2，保留原审计。',[('load_data',{'source':str(source),'name':'v2'}),(method,args)],partial=True, authorization_permissions='all')
    assert state.active_business_requirement_id==owner
    assert all(next(r for r in state.answer_requirements if r['id']==old['id'])==old for old in original)
    current=state.answer_requirements[-1]
    assert 'prior_business_requirement_id' not in current and not current.get('business_requirement_id')
    assert old_answer==read_answer(loop.session_id,state.accepted_answers[0])
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(o['status']!='answered' for o in answer['requirement_outcomes'])


@pytest.mark.parametrize('fault',['save','cancel'])
def test_business_registration_failure_preserves_original_owner(engine,monkeypatch,fault):
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.support.publication_inputs import observed_dispatch_original
    loop,cfg=engine;seed(loop)
    native_operation_request(loop,'新业务登记，准确绑定 orders 的当前来源。',['start_analysis'])
    state=loop.context.analysis_state
    state_path=cfg.sessions_resolved/loop.session_id/'analysis_state.json'
    captured={};fired=[]
    with monkeypatch.context() as local:
        def before_execute():
            captured['dispatch']=observed_dispatch_original(loop.context,'start_analysis',{'datasets':['orders']})
            captured.update(state=deepcopy(state.__dict__),disk=state_path.read_bytes(),
                owners=list(loop.context.turn_requirement_ids),revision=loop.context.requirement_revision)
            original=state.save
            def failing_save(target,*args,**kwargs):
                assert target is state
                if fault=='save':
                    fired.append('before_save')
                    raise OSError('fixed save failure')
                result=original(*args,**kwargs)
                fired.append('after_save')
                if fault=='after_save':raise OSError('after actual business state write')
                loop._interrupt_event.set()
                return result
            if fault=='cancel':
                fired.append('before_producer_cancel')
                loop._interrupt_event.set()
            else:local.setattr(type(state),'save',failing_save)
        try:
            if fault in {'save','after_save'}:
                with pytest.raises(OSError,match='save failure|actual business state write'):
                    native_tool_receipt(loop,'direct','start_analysis',{'datasets':['orders']},before_execute=before_execute)
            else:
                receipt,refusal=native_tool_receipt(loop,'direct','start_analysis',{'datasets':['orders']},before_execute=before_execute)
                assert not receipt and refusal['code']=='request_frame',refusal
        finally:loop._interrupt_event.clear()
    assert len(fired)==1 and captured['dispatch']
    assert state.__dict__==captured['state'] and state_path.read_bytes()==captured['disk']
    assert loop.context.turn_requirement_ids==captured['owners']
    assert loop.context.requirement_revision==captured['revision']
    # Same real C14, after the controlled failure/cancellation ends: one actual
    # successful registration proves the target was otherwise reachable.
    receipt,started=native_tool_receipt(loop,'direct','start_analysis',{'datasets':['orders']})
    assert receipt and started['status']=='started',started
    assert state.active_business_requirement_id==started['business_requirement_id']


@pytest.mark.parametrize('fault', ['before_write', 'after_write'])
def test_source_replacement_save_failure_rolls_back_actual_business_and_preserves_old_answer(engine, monkeypatch, fault):
    import pandas as pd
    from tests.support.publication_inputs import persist_original_data, observed_dispatch_original
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    persist_original_data(loop, 'replacement', pd.DataFrame({'amount': [5, 10, 15]}))
    seed(loop)
    run(loop, '计算orders记录数和amount总额。', [
        ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})], authorization_permissions='all')
    state = loop.context.analysis_state
    old_ref = deepcopy(state.accepted_answers[-1])
    old_answer = read_answer(loop.session_id, old_ref)
    old_path = cfg.sessions_resolved / loop.session_id / old_ref['path']
    old_raw = old_path.read_bytes()
    native_operation_request(loop, '将当前orders业务换成replacement，保留旧答案和原必要范围。',
                             ['replace_current_analysis_source'])
    args = {'data': 'orders', 'replacement': 'replacement'}
    path = cfg.sessions_resolved / loop.session_id / 'analysis_state.json'
    captured = {}
    writes = []
    with monkeypatch.context() as local:
        def before_execute():
            captured['dispatch'] = observed_dispatch_original(loop.context, 'replace_current_analysis_source', args)
            captured.update(state=deepcopy(state.__dict__), raw=path.read_bytes(),
                            owners=list(loop.context.turn_requirement_ids), revision=loop.context.requirement_revision)
            save = state.save
            def fail_save(target,*values, **options):
                assert target is state
                writes.append('replacement')
                assert any(row.get('business_changes', [{}])[-1].get('operation') == 'replace_source'
                           for row in state.answer_requirements if row.get('business_changes'))
                if fault == 'after_write':
                    save(*values, **options)
                    assert path.read_bytes() != captured['raw']
                raise OSError('replacement state persistence failure')
            local.setattr(type(state), 'save', fail_save)
        with pytest.raises(OSError, match='replacement state persistence failure'):
            native_tool_receipt(loop, 'direct', 'replace_current_analysis_source', args,
                                before_execute=before_execute)
    assert writes == ['replacement'] and captured['dispatch']
    assert state.__dict__ == captured['state'] and path.read_bytes() == captured['raw']
    assert loop.context.turn_requirement_ids == captured['owners']
    assert loop.context.requirement_revision == captured['revision']
    assert old_path.read_bytes() == old_raw and read_answer(loop.session_id, old_ref) == old_answer


def test_failed_source_change_retains_predispatch_necessary_effect(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine;seed(loop)
    run(loop,'计算orders原记录数。',[('describe_dataset',{'name':'orders','record_count':True})], authorization_permissions='all')
    state=loop.context.analysis_state;owner=state.active_business_requirement_id
    before=deepcopy(next(r for r in state.answer_requirements if r['id']==owner)['source_data_identities'])
    run(loop,'原业务换成不存在的新来源。',[
        ('replace_current_analysis_source',{'data':'orders','replacement':'not_loaded'})], authorization_permissions='all')
    current=state.answer_requirements[-1]
    assert current['business_request']['owner_id']==owner
    assert current['business_request']['arguments']=={'data':'orders','replacement':'not_loaded'}
    assert next(r for r in state.answer_requirements if r['id']==owner)['source_data_identities']==before
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert any(i['code']=='business_effect_missing' for i in answer['issues'])
    assert all(o['status']!='answered' for o in answer['requirement_outcomes'])


def test_fixed_required_effect_cannot_be_omitted_by_audit_accept():
    from data_agent.agent.publication.service import PublicationService
    from tests.test_trusted_publication_pipeline import requirement, snapshot, claim, draft, text_part, outcomes
    from tests.support.audit_return import bind, document
    req = dict(requirement(claims=['total'],purposes=['interpretation']),request_root=True,
        source_request='同一业务换源',required_business_effects=[{
            'action':'replace_current_analysis_source','arguments':{'data':'v1','replacement':'v2'},
            'owner_id':'original','source_message_ref':'user-1'}])
    host = snapshot(requirements=[req],claims=[claim()])
    def review(request):
        coverage = {}
        decisions = []
        for p in request['parts']:
            d = dict(disposition='accept',reason='Fixed wiring.',evidence_refs=p.get('support_refs',p['claim_refs']))
            if p['kind']=='request':
                d['obligation_checks']=[dict(source=dict(start=0,end=len(p['text'])),
                    kind='operation',outcome='satisfied',support_refs=p['support_refs'],reason='Fixed semantic accept.')]
                coverage['request'] = d
            else: decisions.append(dict(d,part_id=p['part_id']))
        decisions.extend(dict(row,part_id=next(p['part_id'] for p in request['parts'] if p['kind']=='request')) for row in coverage.values())
        return bind(request,document(request,decisions))
    a = compose_component(PublicationService(host,auditor=review), sections=_component_json.loads(draft(host,[text_part('已计算。',refs=['total'])])).get('sections', [])).as_dict()
    assert outcomes(a)['r1']['status'] != 'answered'
    assert any(i['code']=='business_effect_missing' for i in a['issues'])


@pytest.mark.parametrize('fault',[None,'missing_slot','foreign_slot','repeated_id','added_operation','snapshot'])
def test_coverage_slots_preserve_locality_and_cannot_add_operation_requirements(fault):
    from dataclasses import replace
    from tests.support.audit_return import review_parts
    from tests.support.audit_return import bind, document
    from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
    from data_agent.agent.publication.live_review import scoped_request
    request={'schema':AUDIT_REQUEST_SCHEMA,'claims':[{'id':'fact','label':'原值','value':1}],
        'requirements':[{'id':'root','claim_ids':['fact']},{'id':'neighbor','claim_ids':[]}],
        'answer_context':{'selected_products':[{'kind':'claim','ref':'fact','requirement_ids':['root']}]},
        'parts':[{'part_id':'request:origin','kind':'request','request_root':True,'source_turn':'origin',
            '_duty_review':True,'text':'原问题','requirement_ids':['root'],'claim_refs':['fact'],'support_refs':['fact']},
            {'part_id':'text','kind':'text','purpose':'knowledge','text':'实际交付',
             'requirement_ids':['neighbor'],'claim_refs':[]}]}
    request=scoped_request(request)
    def review(actual):
        row={'disposition':'accept','reason':'Fixed wiring.','evidence_refs':['text','fact'],
            'obligation_checks':[{'source':{'start':0,'end':3},'kind':'result',
                'outcome':'satisfied','support_refs':['text','fact'],'reason':'Fixed original coverage.'}]}
        row['part_id']='request:origin'
        wire=document(actual,[row,{'part_id':'text','disposition':'accept',
            'reason':'Fixed retained text.','evidence_refs':['fact']}])
        coverage=wire['decisions']
        row=coverage['part_0']
        if fault=='missing_slot':coverage.pop('part_0')
        if fault=='foreign_slot':coverage['foreign']=coverage.pop('part_0')
        if fault=='repeated_id':row['part_id']='request:origin'
        if fault=='added_operation':row['required_operations']=[{'action':'continue_analysis','arguments':{}}]
        result=bind(actual,wire)
        return replace(result,request_digest='foreign') if fault=='snapshot' else result
    decisions,status=review_parts(request,review)
    assert decisions['request:origin']['disposition']==('accept' if fault is None else 'unassessed')
    assert decisions['text']['disposition']==('unassessed' if fault=='snapshot' else 'accept')
    assert (status=='reviewed') == (fault is None)


@pytest.mark.parametrize('stream',[False,True])
@pytest.mark.parametrize('operation',['derive','load','reload'])
def test_one_response_admits_only_its_verified_source_effects(engine,stream,operation):
    import json
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import _NativeProductModel
    loop,cfg=engine;seed(loop)
    directory=cfg.workspace_resolved;directory.mkdir(parents=True,exist_ok=True)
    for number in (1,2):pd.DataFrame({'amount':[number,number+1]}).to_csv(directory/f'input{number}.csv',index=False)
    if operation=='derive':
        actions=[('transform_data',{'name':'orders','operation':'group_aggregate','group_by':['day'],
            'aggregations':[{'column':'amount','functions':['sum']}],'save_as':f'derived_{n}'}) for n in (1,2)]
    else:
        actions=[('reload_data' if operation=='reload' else 'load_data',
            {'source':str(directory/f'input{n}.csv'),'name':'orders' if operation=='reload' else f'loaded_{n}'}) for n in (1,2)]
    original='按原参数执行两个数据操作，保留原来源及历史。'
    model=_NativeProductModel('',None,actions[-1][0],actions[-1][1],[],actions[:-1],expected_result_available=False)
    author=_NativeProductModel('',None,None,None,[],review_original=original,
        authorization_permissions=(actions[0][0], 'tool_search'))
    if operation!='derive':
        import hashlib
        author.authorization_files=[{'path':str(directory/f'input{n}.csv'),
            'sha256':'sha256:'+hashlib.sha256((directory/f'input{n}.csv').read_bytes()).hexdigest()} for n in (1,2)]
    loop.client=model
    loop.auxiliary_llm_client=author
    if stream:
        declare_review_original(loop,original='按原参数执行两个数据操作，保留原来源及历史。')
        list(loop.stream_turn('按原参数执行两个数据操作，保留原来源及历史。'))
    else:loop.run_turn('按原参数执行两个数据操作，保留原来源及历史。')
    receipts=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']==actions[0][0]]
    assert len(receipts)==2
    responses=[[call for call in m.get('tool_calls',[]) if call['function']['name']==actions[0][0]]
               for m in loop.messages if m['role']=='assistant']
    pair, = [calls for calls in responses if len(calls)==2]
    assert [json.loads(call['function']['arguments']) for call in pair] == [args for _,args in actions]
    assert len({call['id'] for call in pair})==2
    assert {r['tool_call_id'] for r in receipts}=={call['id'] for call in pair}
    authorization, = author.authorization_requests
    assert not model.authorization_requests
    proposed=[row['action']['arguments'] for row in authorization['proposed_actions'].values()
              if row['name']==actions[0][0]]
    assert len(proposed)==2
    for actual,(_,expected) in zip(proposed,actions):
        if operation=='derive':
            assert set(actual)=={'name','operation','save_as','params'}
            assert json.loads(actual['params'])=={'group_by':['day'],'agg':{'amount':['sum']}}
        for key,value in expected.items():
            if operation=='derive' and key in {'group_by','aggregations'}:continue
            assert actual[key]==value
    errors=[m.get('tool_issue',{}) for m in loop.messages]
    assert not any(e.get('code')=='stale_request_source' for e in errors)
    workspace=loop.context.workspace
    if operation=='derive':
        for receipt in receipts:
            payload=json.loads((cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']).read_text('utf8'))
            assert [r['amount_sum'] for r in payload['measurement_records']]==[10]*6+[20]*6
            assert workspace._publication_data_identity(payload['dataset'])==receipt['data_identities'][payload['dataset']]
    else:
        from tests.support.publication_inputs import read_original_frame
        assert read_original_frame(loop,'orders' if operation=='reload' else 'loaded_2')['amount'].sum()==5
        for receipt in receipts:
            payload=json.loads((cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']).read_text('utf8'))
            assert len(payload['source_writes'])==(3 if operation=='reload' else 2)


@pytest.mark.parametrize('stream',[False,True])
@pytest.mark.parametrize('fault',['replace_input','delete_input','unrelated_object','missing_receipt'])
def test_same_response_producer_cannot_adopt_unowned_source_changes(engine,monkeypatch,stream,fault):
    import pandas as pd
    from data_agent.tools.registry import registry
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import _NativeProductModel
    loop,_=engine;seed(loop)
    args={'name':'orders','operation':'group_aggregate','group_by':['day'],
        'aggregations':[{'column':'amount','functions':['sum']}],'save_as':'derived_one'}
    tool=registry.get('transform_data');actual=tool.func
    from functools import wraps
    executed=[]
    if fault=='unrelated_object':
        Workspace=type(loop.context.workspace)
        sources=Workspace._publication_source_identities
        def external_inventory(workspace):
            current=sources(workspace)
            if executed:current['unrelated']=deepcopy(current['orders'])
            return current
        monkeypatch.setattr(Workspace,'_publication_source_identities',external_inventory)
    @wraps(actual)
    def altered(**kwargs):
        executed.append(kwargs)
        result=actual(**kwargs)
        workspace=loop.context.workspace
        if fault=='replace_input':workspace.add('orders',pd.DataFrame({'amount':[999]}))
        elif fault=='delete_input':workspace.remove('orders')
        return result
    monkeypatch.setattr(tool,'func',altered)
    if fault=='missing_receipt':
        record=loop._record_turn_tool_result
        monkeypatch.setattr(loop,'_record_turn_tool_result',lambda name,*a,**k:'' if name=='transform_data' else record(name,*a,**k))
    class Batch(_NativeProductModel):
        def chat(self,*a,**kw):
            response=super().chat(*a,**kw)
            if response.tool_calls and response.tool_calls[0].name=='transform_data':
                response.tool_calls.append(ToolCall('unowned_second','transform_data',dict(args,save_as='derived_two')))
            return response
    loop.client=Batch('','orders','transform_data',args,[],expected_result_available=False, authorization_permissions='all')
    if stream:
        declare_review_original(loop,original='计算原orders总额，不能改原输入或额外新增无关对象。')
        list(loop.stream_turn('计算原orders总额，不能改原输入或额外新增无关对象。'))
    else:loop.run_turn('计算原orders总额，不能改原输入或额外新增无关对象。')
    assert len(executed)==1
    assert not loop.context.analysis_state.accepted_answers
    from data_agent.session.history import load_session
    assert not any(message.get('answer_ref') for message in load_session(loop.session_id)['messages'])
    assert loop.context.workspace.get('derived_two') is None
    workspace=loop.context.workspace
    if fault=='replace_input':assert workspace.get('orders')['amount'].tolist()==[999]
    elif fault=='delete_input':assert workspace.get('orders') is None
    elif fault=='unrelated_object':assert 'unrelated' in workspace._publication_source_identities()
    else:
        from tests.support.publication_inputs import read_original_frame
        assert read_original_frame(loop,'derived_one') is not None
    issues=[m.get('tool_issue',{}) for m in loop.messages]
    assert any(i.get('recoverability')=='stop' for i in issues)


@pytest.mark.parametrize('fault',[None,'source_version','detail_bytes'])
def test_cold_native_products_keep_original_owner_and_do_not_write(engine,tmp_path,monkeypatch,fault):
    import hashlib,json
    import pandas as pd
    from data_agent.agent.context import AgentContext,use_agent_context,get_current_context
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.web.app import create_app
    loop,cfg=engine;seed(loop)
    class Unselected(_NativeProductModel):
        def chat(self,*a,**kw):
            response=super().chat(*a,**kw)
            if response.tool_calls and response.tool_calls[0].name=='submit_answer':response.tool_calls[0].arguments['products']=[]
            return response
    model=Unselected('','orders','top_n',{'name':'orders','sort_by':'amount','n':2},[],
                     expected_result_available=False, authorization_permissions='all')
    loop.client=loop.auxiliary_llm_client=model
    loop.run_turn('计算原orders金额最高两条记录；正文尚未选定，不得把未选产品当作任务已完成。')
    state=loop.context.analysis_state;receipt=next(r for r in state.tool_receipts if r['tool_name']=='top_n')
    root=cfg.sessions_resolved/loop.session_id
    if fault=='detail_bytes':
        target=root/receipt['detail_ref']['path'];(tmp_path/'original-detail.bin').write_bytes(target.read_bytes());target.write_bytes(target.read_bytes()+b' ')
    elif fault=='source_version':
        target=root/'workspace_meta.json';(tmp_path/'original-meta.bin').write_bytes(target.read_bytes())
        from data_agent.session.workspace_metadata import decode_workspace_metadata,encode_workspace_metadata
        from data_agent.session.workspace import WorkspaceProxy
        raw_metadata=json.loads(target.read_text('utf8'))
        metadata,namespace=decode_workspace_metadata(raw_metadata)
        metadata['orders']['data_identity']['version_id']='dv_external_replacement'
        # Component fault: preserve structural codec validity so the same original
        # source-version fault reaches receipt equality, not a checksum/map error.
        # A checksum is integrity only; this does not grant current authority.
        if namespace is not None:
            raw_metadata=encode_workspace_metadata(metadata,namespace['lineage'],namespace['transform_log'],
                lineage_known=namespace['lineage_known'])
        else:
            raw_metadata=metadata
        target.write_text(json.dumps(raw_metadata,ensure_ascii=False),'utf8')
        assert decode_workspace_metadata(raw_metadata)[0]['orders']['data_identity']['version_id']=='dv_external_replacement'
        source_version_checks=[]
        original_identity_match=WorkspaceProxy._receipt_identity_matches
        def observe_original_source_identity(self,name,identity):
            result=original_identity_match(self,name,identity)
            if name=='orders' and identity==receipt['data_identities']['orders']:
                source_version_checks.append({'result':result,'current':self._publication_data_identity(name),'original':identity})
            return result
        monkeypatch.setattr(WorkspaceProxy,'_receipt_identity_matches',observe_original_source_identity)
    def hashes():return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}
    before=hashes()
    def independent_request():
        foreign=AgentContext(session_id='unrelated_workbench_reader')
        with use_agent_context(foreign):
            foreign.workspace.add('orders',pd.DataFrame({'amount':[999]}))
            foreign_sources=foreign.workspace._publication_source_identities()
            from data_agent.agent.publication.products import read_products
            from data_agent.agent.publication.contracts import ContractError
            if fault is None:
                claims,gaps,paths=read_products(state,receipt,for_display=True)
                view={'claims':claims,'gaps':gaps}
            else:
                with pytest.raises(ContractError) as unavailable:read_products(state,receipt,for_display=True)
                assert unavailable.value.code==('product_source_stale' if fault=='source_version' else 'result_file_digest')
                view={'code':unavailable.value.code}
            assert get_current_context() is foreign and foreign.workspace._publication_source_identities()==foreign_sources
        return view
    from contextvars import Context
    original_context=get_current_context()
    view=Context().run(independent_request)
    assert get_current_context() is original_context
    assert hashes()==before
    if fault=='source_version':
        assert source_version_checks and any(not check['result'] and check['current']['version_id']=='dv_external_replacement'
            and check['original']['version_id']!='dv_external_replacement' for check in source_version_checks)
    if fault is None:
        assert view['claims'] and not view['gaps']
        assert any('20' in json.dumps(c['value']) for c in view['claims'])
        assert '999' not in json.dumps(view)
    else:assert 'code' in view
    assert state.accepted_answers and state.answer_requirements[-1]['original_text'].startswith('计算原orders')
    (tmp_path/'cold-workbench.json').write_text(json.dumps(dict(fault=fault,view=view,
        original_hashes=before,read_only=True,foreign_context_restored=True,Provider=0),ensure_ascii=False,indent=2),'utf8')


@pytest.mark.parametrize('stream',[False,True])
@pytest.mark.parametrize('computed',[False,True])
def test_withdraw_exact_prior_request_keeps_business_and_accepted_originals(engine,stream,computed):
    import json
    from uuid import uuid4
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.agent.request_requirements import business_receipt_current
    loop,_=engine;seed(loop)
    run(loop,'业务甲：报告orders原记录数。',[('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})], authorization_permissions='all')
    state=loop.context.analysis_state;business=state.active_business_requirement_id
    first=deepcopy(state.accepted_answers[0]);original=read_answer(loop.session_id,first)
    pending='继续同一业务：计算原总额和复购率，两项均保留。'
    actions=[('continue_analysis',{})]+([('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})] if computed else [])
    run(loop,pending,actions,partial=True, authorization_permissions='all')
    target=deepcopy(next(r for r in state.answer_requirements if r.get('request_root') and r['original_text']==pending))
    old_receipts=deepcopy(state.tool_receipts)
    class Withdraw(_NativeProductModel):
        def __init__(self):
            super().__init__('',None,'withdraw_current_analysis',{'scope':{}},[],expected_root_kind='operation', authorization_permissions='all')
            self.prefix=uuid4().hex;self.selected=None
        def chat(self,messages,system='',tools=None,**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(tools):
                return super().chat(messages,system,tools,**kw)
            from tests.support.publication_runtime import is_publication_review
            if not is_publication_review(system) and self.selected is None:
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                offered=view['request_slots']
                matches=[(slot,row) for slot,row in offered.items() if row['id']==target['id']]
                assert len(matches)==1 and matches[0][1]['text']==pending
                self.selected=matches[0][0]
                self.actions=[('withdraw_current_analysis',{'scope':{'source_request':self.selected}})]
            response=super().chat(messages,system,tools,**kw)
            for call in response.tool_calls:call.id=self.prefix+call.id
            return response
    model=Withdraw();loop.client=loop.auxiliary_llm_client=model
    text='撤回上一条收入和复购率追问，保留原业务、首问及历史结果。'
    if stream:
        declare_review_original(loop,original=text)
        list(loop.stream_turn(text))
    else:
        declare_review_original(loop,original=text)
        loop.run_turn_structured(text)
    assert state.active_business_requirement_id==business
    owner=next(r for r in state.answer_requirements if r['id']==business)
    retired=next(r for r in state.answer_requirements if r['id']==target['id'])
    assert owner['lifecycle_status']=='active' and retired['lifecycle_status']=='withdrawn'
    assert all(retired[k]==target[k] for k in ('id','original_text','source_message_ref','source_start','source_end'))
    proof=owner['business_changes'][-1]
    assert proof['requirement_ids']==[target['id']]
    assert proof['source_request']['id']==target['id'] and proof['source_request']['text']==pending
    assert proof['scope']=={'source_request':model.selected}
    receipt=next(r for r in reversed(state.tool_receipts) if r['tool_name']=='withdraw_current_analysis')
    effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=receipt['id'])
    assert effect['arguments']['scope']==proof['scope'] and effect['object']['identity']['business_requirement_id']==business
    assert state.tool_receipts[:len(old_receipts)]==old_receipts
    if computed:
        previous=next(r for r in reversed(old_receipts) if r['tool_name']=='describe_dataset')
        assert previous['request_requirement_id']==target['id']
        assert not business_receipt_current(state,previous)
    assert business_receipt_current(state,next(r for r in old_receipts if r['tool_name']=='describe_dataset'))
    assert read_answer(loop.session_id,first)==original
    assert model.calls.count('withdraw_current_analysis')==1 and 'start_analysis' not in model.calls



def test_prior_request_scope_rejects_wrong_namespace_business_and_stale_origin(engine):
    import json
    from data_agent.agent.publication.contracts import ContractError
    from tests.test_s5_method_parameters import _actual_frame
    from data_agent.tools.analysis_flow import _withdrawal
    loop,_=engine;seed(loop);ids={}
    for name in ('甲','乙'):
        run(loop,'业务'+name+'：报告原记录数。',[('describe_dataset',{'name':'orders','record_count':True})], authorization_permissions='all')
        ids[name]=loop.context.analysis_state.active_business_requirement_id
        run(loop,'业务'+name+'：追加总额及另一尚未计算项。',[('continue_analysis',{})],partial=True, authorization_permissions='all')
    run(loop,'选择业务甲，随后撤回其原追问。',[('continue_analysis',{'task_id':ids['甲']})], authorization_permissions='all')
    state=loop.context.analysis_state;frame=_actual_frame(loop)
    slots=json.loads(frame.view_json)['request_slots']
    own=next(slot for slot,row in slots.items() if row['business_id']==ids['甲'])
    assert not any(row['business_id']==ids['乙'] for row in slots.values())
    owner=next(r for r in state.answer_requirements if r['id']==ids['甲'])
    before=deepcopy(state.__dict__)
    for slot in ('request_99999','answer_0',ids['甲'],ids['乙'],None):
        with pytest.raises(ContractError):_withdrawal(loop,frame,owner,{'source_request':slot})
        assert state.__dict__==before
    foreign_owner=next(r for r in state.answer_requirements if r['id']==ids['乙'])
    with pytest.raises(ContractError, match='同业务原追问'):
        _withdrawal(loop,frame,foreign_owner,{'source_request':own})
    assert state.__dict__==before
    selected,change=_withdrawal(loop,frame,owner,{'source_request':own})
    assert len(selected)==1 and change['source_request']==slots[own]
    with pytest.raises(ContractError):_withdrawal(loop,frame,owner,{'datasets':['foreign_orders'],'quantity':'rows'})
    assert state.__dict__==before
    target=selected[0];original=deepcopy(target)
    for mutation in ({'lifecycle_status':'withdrawn'},{'business_requirement_id':ids['乙']},{'original_text':'伪造原追问'}):
        target.update(mutation)
        with pytest.raises(ContractError):frame.prior_request(loop,own,business_id=ids['甲'])
        target.clear();target.update(deepcopy(original))
    assert state.__dict__==before


def test_original_uncomputed_business_scope_does_not_require_a_producer_plan(engine):
    from data_agent.agent.operation_effects import resolve_operation_effect
    loop,_=engine;seed(loop)
    run(loop,'计算orders记录数及amount总额，两项都需要。',
        [('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})],partial=True, authorization_permissions='all')
    state=loop.context.analysis_state;business=state.active_business_requirement_id
    scope={'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}
    assert not any(d['scope']==scope for receipt in state.tool_receipts for d in receipt.get('execution_deliveries',()))
    _,result=run(loop,'撤回尚未计算的amount总额，保留原记录数。',[('withdraw_current_analysis',{'scope':scope})], authorization_permissions='all')
    owner=next(r for r in state.answer_requirements if r['id']==business)
    assert owner['lifecycle_status']=='active' and owner['business_changes'][-1]['scope']==scope,result
    assert owner['business_changes'][-1]['requirement_ids']==[] and not owner.get('necessary_deliveries')
    receipt=next(r for r in reversed(state.tool_receipts) if r['tool_name']=='withdraw_current_analysis')
    assert resolve_operation_effect(session_id=loop.session_id,receipt_id=receipt['id'])['arguments']['scope']==scope
    from data_agent.agent.publication.contracts import ContractError
    proof=owner['business_changes'][-1];saved=deepcopy(proof)
    for mutation in ({'scope':{'datasets':['orders'],'quantity':'rows'}},{'requirement_ids':[business]}):
        proof.update(mutation)
        with pytest.raises(ContractError):resolve_operation_effect(session_id=loop.session_id,receipt_id=receipt['id'])
        proof.clear();proof.update(deepcopy(saved))
    assert owner['lifecycle_status']=='active'



def _original_seven_day_count_scope():
    import json
    return json.dumps({'choices':[{'value':'seven','label':'原7日',
        'results':[{'source_ref':'$original_message','meaning':'orders原7日记录数',
            'scope':{'datasets':['orders'],'quantity':'rows',
                'parameters':{'start_date':'2026-09-01','end_date':'2026-09-07'}}}],
        'explicit_limit_refs':['$original_message']}]},ensure_ascii=False)


def test_legacy_cold_confirmation_without_execution_checkpoint_never_buys_allowance(engine,monkeypatch):
    from dataclasses import replace
    from contextvars import Context
    from uuid import uuid4
    from data_agent.agent import loop as module
    from data_agent.agent.confirmation.models import ConfirmationEvent
    loop,_=engine;seed(loop)
    run(loop,'原业务：报告记录数。',[('describe_dataset',{'name':'orders','record_count':True})], authorization_permissions='all')
    monkeypatch.setattr(module,'_interaction_mode','web')
    run(loop,'继续原业务，日期范围待我选择。',[('continue_analysis',{}),('ask_user_question',{
        'question':'请选择当前业务的日期范围。','options':[{'label':'原7日','value':'seven'}],
        'necessary_scope':_original_seven_day_count_scope(),
        'confirmation_type':'time_window','blocking_reason':'日期范围尚未定义。'})], authorization_permissions='all')
    service=confirmation_runtime.confirmation_service(loop);current=service.checkpoint(loop.session_id)
    prepared=dict(current.continuation_context);assert prepared.pop('execution') is not None
    prepared.pop('tracking')
    legacy=replace(current,version=current.version+1,continuation_context=prepared)
    store=service._store(loop.session_id)
    store.append(ConfirmationEvent(event_id='legacy_checkpoint_'+uuid4().hex,confirmation_id=legacy.confirmation_id,
        session_id=loop.session_id,event_type='explicit_legacy_fixture',version=legacy.version,
        occurred_at=legacy.updated_at,record=legacy))
    class NoModel:
        calls=0
        def chat(self,*args,**kwargs):
            self.calls+=1;raise AssertionError('Unknown original allowance cannot execute a model.')
    client=NoModel()
    from data_agent.web.agent_manager import AgentManager
    cold=Context().run(lambda:AgentManager(client_factory=lambda **kw:client,auxiliary_client_factory=lambda:client).get_or_create(loop.session_id))
    for index in range(2):
        result=Context().run(lambda:cold.resume_turn(legacy.confirmation_id,'seven',expected_version=legacy.version,idempotency_key='unknown_once'))
        assert '缺少可核执行预算' in result.content
        assert cold.context.turn_state is None and client.calls==0
        assert service.get(loop.session_id,legacy.confirmation_id)==legacy



@pytest.mark.parametrize('cold',[False,True])
@pytest.mark.parametrize('failure_kind',['tool','model'])
def test_failed_confirmation_continuation_cannot_reexecute_or_reset_budget(engine,monkeypatch,cold,failure_kind):
    from contextvars import Context
    from functools import wraps
    from data_agent.agent import loop as module
    from data_agent.tools.registry import registry
    from tests.test_native_business_contracts import PublicModel
    loop,_=engine;seed(loop)
    run(loop,'原业务：报告记录数。',[('describe_dataset',{'name':'orders','record_count':True})], authorization_permissions='all')
    monkeypatch.setattr(module,'_interaction_mode','web')
    definition=registry.get('run_python');actual=definition.func;physical=[]
    @wraps(actual)
    def record_execution(*args,**kwargs):
        physical.append((args,deepcopy(kwargs)))
        return actual(*args,**kwargs)
    monkeypatch.setattr(definition,'func',record_execution)
    model=PublicModel([('continue_analysis',{}),('ask_user_question',{
        'question':'请选择原统计日期范围。','options':[{'label':'原7日','value':'seven'}],
        'necessary_scope':_original_seven_day_count_scope(),
        'confirmation_type':'time_window','blocking_reason':'日期范围未定义。'}),('run_python',{
        'code':"get_dataset('orders');raise ValueError('controlled original execution failure')",'inputs':['orders'],
        'outputs':[{'key':'unused','kind':'measurement'}]})], authorization_permissions='all')
    if failure_kind=='tool':
        model.coalesce_tools={'continue_analysis','ask_user_question','run_python'}
    model.content='继续原业务，先明确日期范围再计算。'
    loop.client=loop.auxiliary_llm_client=model
    declare_review_original(loop,original=model.content)
    suspension=loop.run_turn_structured(model.content)
    assert not physical
    if failure_kind=='tool':
        # Sibling calls after the blocking question were explicitly terminated;
        # the resumed model must propose the same approved call again.
        model.actions.append(('run_python',{
            'code':"get_dataset('orders');raise ValueError('controlled original execution failure')",'inputs':['orders'],
            'outputs':[{'key':'unused','kind':'measurement'}]}))
    class FailedModel:
        calls=0
        def chat(self,*args,**kwargs):
            self.calls+=1;raise RuntimeError('controlled original model failure; no network')
    failed_model=FailedModel()
    if failure_kind=='model':loop.client=failed_model
    kwargs=dict(expected_version=suspension.version,idempotency_key='failed_continuation_once')
    loop.resume_turn(suspension.confirmation_id,'seven',**kwargs)
    assert len(physical)==(1 if failure_kind=='tool' else 0)
    if failure_kind=='tool':
        # Keep the exact old program. ValueError itself is outside the sandbox
        # builtins, so its actual first execution failure is this NameError.
        assert any('sandbox_execution_error' in str(m.get('content',''))
                   and "ValueError" in str(m.get('content',''))
                   and "not defined" in str(m.get('content',''))
                   for m in loop.messages if m.get('role')=='tool')
    assert failed_model.calls==(1 if failure_kind=='model' else 0)
    accepted=deepcopy(loop.context.analysis_state.accepted_answers)
    count=loop.context.turn_state.tool_calls;calls=list(model.calls)
    service=confirmation_runtime.confirmation_service(loop);record=service.get(loop.session_id,suspension.confirmation_id)
    assert record.status.value=='resolved'
    from data_agent.web.agent_manager import AgentManager
    client=failed_model if failure_kind=='model' else model
    target=Context().run(lambda:AgentManager(client_factory=lambda **kw:client,auxiliary_client_factory=lambda:model).get_or_create(loop.session_id)) if cold else loop
    for index in range(2):
        result=Context().run(lambda:target.resume_turn(suspension.confirmation_id,'seven',**kwargs)) if cold else target.resume_turn(suspension.confirmation_id,'seven',**kwargs)
        assert '原确认续接已失败并关闭' in result.content
        assert model.calls==calls and target.context.analysis_state.accepted_answers==accepted
        assert failed_model.calls==(1 if failure_kind=='model' else 0)
        assert len(physical)==(1 if failure_kind=='tool' else 0)
        if not cold:assert target.context.turn_state.tool_calls==count
        assert service.get(loop.session_id,suspension.confirmation_id)==record



@pytest.mark.parametrize('case',['necessary_known','necessary_unknown','mixed_unknown','allowed_unknown'])
def test_result_coverage_keeps_optional_gap_separate_from_necessary_proof(case):
    from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
    from data_agent.agent.publication.live_review import scoped_request
    from tests.support.audit_return import review_parts
    from tests.support.audit_return import bind,document
    original='报告原完整对齐数值。' if case!='necessary_known' else '仅报告原行数；其他探索产品不作本项必要结果。'
    if case=='allowed_unknown':original='报告原数值是否可核，允许如实说明未知。'
    claims=[{'id':'rows','label':'原行数','value':2}, {'id':'aligned','label':'原对齐数值','value':[10,None],
        'target':{'completion_gap':{'status':'evidence_insufficient','reason':'原完整数值有未知。'}}}]
    refs=['rows'] if case=='necessary_known' else ['rows','aligned'] if case=='mixed_unknown' else ['aligned']
    request={'schema':AUDIT_REQUEST_SCHEMA,'claims':claims,'requirements':[{'id':'original','claim_ids':refs}],
        'answer_context':{'selected_products':[{'kind':'claim','ref':ref,'requirement_ids':['original']} for ref in refs]},
        'parts':[{'part_id':'request:original','kind':'request','request_root':True,'source_turn':'original',
            'text':original,'requirement_ids':['original'],'claim_refs':['rows','aligned'],'support_refs':refs,
            'retained_obligations':[{'source':{'start':0,'end':len(original)},
                                     'kind':'explanation' if case=='allowed_unknown' else 'result'}]}]}
    original_part=deepcopy(request['parts'][0])
    if case=='allowed_unknown':
        request['parts'].append({'part_id':'unknown','kind':'text','text':'原完整数值不可核，保留未知。',
            'requirement_ids':['original'],'claim_refs':[],'purpose':'limitation'})
        request['parts'][0]['support_refs'].append('unknown')
    request=scoped_request(request)
    def review(actual):
        # This semantic author checks the original complete aligned result;
        # a known row count cannot answer that different question.
        slots=list(actual['parts']) if isinstance(actual['parts'],dict) else [p['part_id'] for p in actual['parts']]
        rows=[{'part_id':slot,'disposition':'accept' if case in {'necessary_known','allowed_unknown'} else 'gap',
               'reason':'原问允许如实保留未知。' if case=='allowed_unknown' else
                            '原完整对齐数值含未知，行数不能补齐该数值。'} for slot in slots]
        return bind(actual,document(actual,rows))
    decisions,status=review_parts(request,review)
    accepted=case in {'necessary_known','allowed_unknown'}
    assert (decisions['request:original']['disposition']=='accept')==accepted,decisions
    assert status=='reviewed'
    if case in {'necessary_unknown','mixed_unknown'}:
        from data_agent.agent.publication.live_review import require_obligation_checks
        from data_agent.agent.publication.contracts import ContractError
        with pytest.raises(ContractError,match='未完成产品'):
            require_obligation_checks({'claims':claims,'requirements':[{'id':'original','claim_ids':refs}]},
                original_part,{'disposition':'accept','obligation_checks':[{
                    'source':{'start':0,'end':len(original)},'kind':'result','outcome':'satisfied',
                    'support_refs':refs}]},{original_part['part_id']:original_part},{})



@pytest.mark.parametrize('other_business',[True,False],ids=['explicit-selection','unique-owner-without-continue'])
def test_default_chart_source_keeps_replaced_business_owner_and_other_original(engine,tmp_path,monkeypatch,other_business):
    import json,base64
    import numpy as np
    import pandas as pd
    import plotly.graph_objects as go
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine;seed(loop)
    def no_png(*args,**kwargs):raise RuntimeError('controlled original PNG unavailable; HTML remains real')
    monkeypatch.setattr(go.Figure,'to_image',no_png)
    directory=cfg.workspace_resolved;directory.mkdir(parents=True,exist_ok=True)
    for name,values in [('first',[1,2,3]),('second',[40,50])]:
        pd.DataFrame({'day':pd.date_range('2026-10-01',periods=len(values)),'amount':values}).to_csv(directory/(name+'.csv'),index=False)
    run(loop,'独立业务甲：载入main并报告原记录数。',[
        ('load_data',{'source':str(directory/'first.csv'),'name':'main'}),
        ('start_analysis',{'datasets':['main']}),
        ('describe_dataset',{'name':'main','record_count':True})],authorized_files=(directory/'first.csv',),
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'main','statistic':'rows'}], authorization_permissions='all')
    state=loop.context.analysis_state;business=state.active_business_requirement_id
    first_ref=deepcopy(state.accepted_answers[-1]);first=read_answer(loop.session_id,first_ref)
    other=None
    if other_business:
        run(loop,'独立业务乙：报告orders的原记录数。',[('describe_dataset',{'name':'orders','record_count':True})],
            product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'rows'}], authorization_permissions='all')
        other=deepcopy(next(r for r in state.answer_requirements if r['id']==state.active_business_requirement_id))
        other_ref=deepcopy(state.accepted_answers[-1]);other_answer=read_answer(loop.session_id,other_ref)
    from tests.test_n2_multiturn_context import ReturnAuthor
    prompt='仅业务甲改用main_v2，保留main原件和业务乙；按该业务默认来源绘制day与amount折线图。'
    actions=([('continue_analysis',{})] if other_business else [])+[
        ('load_data',{'source':str(directory/'second.csv'),'name':'main_v2'}),
        ('replace_current_analysis_source',{'data':'main','replacement':'main_v2'}),
        ('create_chart',{'chart_type':'line','x_col':'day','y_col':'amount','title':'Current original business'})]
    model=ReturnAuthor(prompt,actions,[name for name,_ in actions],[],
        select='独立业务甲：载入main并报告原记录数。')
    import hashlib
    model.authorization_files=[{'path':str(directory/'second.csv'),
        'sha256':'sha256:'+hashlib.sha256((directory/'second.csv').read_bytes()).hexdigest()}]
    loop.client=loop.auxiliary_llm_client=model
    declare_review_original(loop,original=prompt)
    result=loop.run_turn_structured(prompt)
    assert state.active_business_requirement_id==business,result
    if other is not None:
        assert next(r for r in state.answer_requirements if r['id']==other['id'])==other
    receipt=next(r for r in state.tool_receipts if r['tool_name']=='create_chart')
    assert receipt['arguments']['data']=='main_v2' and set(receipt['data_identities'])=={'main_v2'}
    assert receipt['producer_binding']['arguments']['data']=='main_v2'
    original_call=next(c for m in loop.messages for c in m.get('tool_calls',[]) if c['function']['name']=='create_chart')
    assert 'data' not in json.loads(original_call['function']['arguments'])
    root=cfg.sessions_resolved/loop.session_id
    metadata=json.loads(next((root/'charts').glob('*.json')).read_text('utf8'))
    assert metadata['dataset']=='main_v2'
    assert all(metadata['data_identity'][key]==value for key,value in receipt['data_identities']['main_v2'].items())
    values=metadata['figure']['data'][0]['y']
    if isinstance(values,dict):values=np.frombuffer(base64.b64decode(values['bdata']),dtype=values['dtype']).tolist()
    assert list(values)==[40,50]
    assert read_answer(loop.session_id,first_ref)==first
    if other is not None:assert read_answer(loop.session_id,other_ref)==other_answer
    owner=next(r for r in state.answer_requirements if r['id']==business)
    assert set(owner['source_data_identities'])=={'main_v2'} and 'start_analysis' not in model.calls


@pytest.mark.parametrize('invalid_data',[False,0,None,1.0])
def test_pending_replacement_never_normalizes_an_invalid_chart_source_scalar(engine,invalid_data):
    import json
    import pandas as pd
    loop,cfg=engine;seed(loop)
    run(loop,'分析orders，报告原记录数。',[
        ('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})], authorization_permissions='all')
    folder=cfg.workspace_resolved;folder.mkdir(parents=True,exist_ok=True)
    path=folder/'second.csv';pd.DataFrame({'amount':[40,50]}).to_csv(path,index=False)
    from tests.test_n2_multiturn_context import ReturnAuthor
    prompt='载入第二文件并将orders换为orders_v2，再按默认来源画amount图。'
    actions=[
        ('load_data',{'source':str(path),'name':'orders_v2'}),
        ('replace_current_analysis_source',{'data':'orders','replacement':'orders_v2'}),
        ('create_chart',{'data':invalid_data,'chart_type':'bar','y_col':'amount'})]
    author=ReturnAuthor(prompt,actions,[name for name,_ in actions],[],select='分析orders，报告原记录数。')
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=prompt)
    result=loop.run_turn_structured(prompt)
    assert not any(r['tool_name']=='create_chart' for r in loop.context.analysis_state.tool_receipts),result
    assert len(author.authorization_requests)==1
    assert not any(row['name']=='create_chart' for row in author.authorization_requests[0]['proposed_actions'].values())
    calls=[c for m in loop.messages for c in m.get('tool_calls',[]) if c['function']['name']=='create_chart']
    assert len(calls)==1
    supplied=json.loads(calls[0]['function']['arguments'])['data']
    assert type(supplied) is type(invalid_data) and supplied==invalid_data
    assert any(m.get('tool_call_id')==calls[0]['id'] and 'invalid_tool_arguments' in str(m.get('content',''))
               for m in loop.messages if m.get('role')=='tool')


@pytest.mark.parametrize('original,quote',[
    ('backup仅备用，不读取backup','读取backup'),
    ('backup仅备用，不读backup','读backup'),
    ('backup仅备用，别读取backup','读取backup'),
    ('backup仅备用，别读backup','读backup'),
    ('仅报告orders，不读取backup','读取backup'),
    ('仅报告orders，不要读取backup','读取backup')])
def test_open_source_quote_cannot_strip_its_complete_prohibition(engine,original,quote):
    import pandas as pd
    from tests.support.publication_inputs import persist_original_data,read_original_frame
    from tests.test_native_business_contracts import run
    loop,_=engine
    persist_original_data(loop,'backup',pd.DataFrame({'amount':[999]}))
    assert read_original_frame(loop,'backup')['amount'].tolist()==[999]
    before=deepcopy(loop.context.analysis_state.tool_receipts)
    # This independent C14 oracle denies the complete original's forbidden source;
    # the native guard consumes that scope without re-parsing the author's quote.
    model,result=run(loop,original,[('describe_dataset',{'name':'backup','record_count':True,'sum_columns':[]})],
        authorized_sources=('orders',), authorization_permissions='all')
    assert not any(r['tool_name']=='describe_dataset' and r['id'] not in {old['id'] for old in before}
        for r in loop.context.analysis_state.tool_receipts),result
    assert len(model.authorization_requests)==1
    assert any(m.get('tool_issue',{}).get('code')=='execution_not_authorized' for m in loop.messages if m['role']=='tool')
    assert read_original_frame(loop,'backup')['amount'].tolist()==[999]


@pytest.mark.parametrize('edit,allowed', [
    ('更正：读取 orders。', True),
    ('读取 orders。', False),
    ('更正：读取 backup。', False),
    ('更正：分析 orders。', False),
    ('更正：读取 orders。不要读取 orders。', False),
])
def test_explicit_source_correction_only_replaces_its_own_operation(engine, edit, allowed):
    import pandas as pd
    from tests.support.publication_inputs import persist_original_data,read_original_frame
    from tests.test_native_business_contracts import run
    loop,_=engine
    persist_original_data(loop,'backup',pd.DataFrame({'amount':[999]}))
    original='不要读取 orders。'+edit+'计算 orders 的真实记录数。不要读取 backup。'
    model,result=run(loop,original,[
        ('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]}),
        ('describe_dataset',{'name':'backup','record_count':True,'sum_columns':[]})],
        authorized_sources=('orders',) if allowed else (), authorization_permissions='all')
    actual=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset']
    assert [r['arguments']['name'] for r in actual]==(['orders'] if allowed else []),result
    assert len(model.authorization_requests)==1
    assert read_original_frame(loop,'backup').amount.tolist()==[999]
    if allowed:
        from data_agent.agent.publication.facts import load_receipt_result
        assert load_receipt_result(session_id=loop.session_id,receipt_id=actual[0]['id'])[2]['shape']['rows']==12


@pytest.mark.parametrize('route', ['sync', 'stream'])
@pytest.mark.parametrize('original', ['不要读取 orders。更正：读取 orders。计算 orders 的真实记录数。不要读取 backup。', 'orders仅备用。更正：读取orders。计算orders的真实记录数。不要读取backup。', '不要把orders只作为参考；计算orders的真实记录数。不要读取backup。'])
def test_explicit_source_correction_keeps_same_original_through_publish_and_cold_read(engine, route, original):
    from contextvars import Context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import AppClient
    loop, _ = engine
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    author = AppClient(loop, 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []}, authorization_permissions='all')
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop, original=original)
    result = loop.run_turn_structured(original) if route == 'sync' else list(loop.stream_turn(original))
    state = load_analysis_state(loop.session_id)
    assert len(author.native.authorization_requests) == len(author.native.audit_requests) == 1, result
    receipt, = [r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset']
    assert receipt['method_parameters']['name'] == 'orders'
    ref, = state.accepted_answers
    answer = Context().run(read_answer, loop.session_id, ref)
    req, = answer['source_snapshot']['requirements']
    assert req['source_request'] == original
    assert any((c['value'] == 12 for c in answer['source_snapshot']['claims']))
    assert answer['requirement_outcomes'][0]['status'] == 'answered'


@pytest.mark.parametrize('registered,closed',[ (False,False),(True,False),(False,True) ])
def test_source_binding_correction_grows_only_before_business_and_once_permission(engine,registered,closed):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.support.publication_inputs import persist_original_data
    from tests.support.execution_authorization import authorize_existing_request
    loop,_=engine
    persist_original_data(loop,'other',pd.DataFrame({'amount':[100]}))
    text='报告orders实际观测；同时尝试依赖orders和other的合并金额。'
    first={'datasets':['orders'],'obligations':[{'kind':'table','scope':{'datasets':['orders']}}]}
    root=native_operation_request(loop,text,['start_analysis','run_python'])
    assert not root.get('request_obligations') and not root.get('source_data_identities')
    if registered:
        receipt,result=native_tool_receipt(loop,'automatic','start_analysis',first)
        assert receipt and result['status']=='started'
    if closed:
        authorize_existing_request(loop,permitted=('run_python','start_analysis'),source_refs=['orders'],
            proposed=[ToolCall('owned','run_python',{'code':"result={'rows':len(get_dataset('orders'))}",
                'inputs':['orders'],'outputs':[{'key':'rows','kind':'measurement'}]})])
    corrected={'datasets':['orders','other'],'obligations':[
        {'kind':'table','scope':{'datasets':['orders']}},
        {'kind':'table','scope':{'datasets':['other']}}]}
    before=deepcopy(root)
    receipt,result=native_tool_receipt(loop,'automatic','start_analysis',corrected)
    if registered or closed:
        assert not receipt and result['error_type']==('business_obligations_changed' if registered else 'execution_not_authorized'),result
        for key in ('request_obligations','source_data_identities','business_request'):
            assert root.get(key)==before.get(key)
    else:
        assert receipt and result['status']=='started',result
        assert set(root['source_data_identities'])=={'orders','other'}
        assert len(root['request_obligations'])==2


@pytest.mark.parametrize('footer',[False,True])
@pytest.mark.parametrize('original',[
    '交付各表全部实际观测；B仅备用，不读取B。',
    '仅报告A，不读取B；交付各表全部实际观测。',
    '加载附件，将其命名为A、将其命名为B；交付各表全部实际观测；仅A不要B。',
    '加载附件，将其命名为A、将其命名为B；交付各表全部实际观测；仅报告A，不要B。',
    '加载附件，将其命名为A、将其命名为B；交付各表全部实际观测；只用A，B仅备用。',
    '交付A和B实际结果；仅A不要B。',
    '同时尝试依赖A和B的合并金额；不读取B。',
    '报告A和B实际结果；B仅备用。'])
def test_collective_source_annotation_never_overrides_explicit_exclusion(engine,original,footer):
    if footer:original+='\n分析文件: a.csv\n分析文件: b.csv'
    root={'original_text':original,'request_upload_sources':{
        'A':{'filename':'a.csv'},'B':{'filename':'b.csv'}}}
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],original,['A','B'],{'A'})


@pytest.mark.parametrize('text,names,expected',[
    ('报告sales结果和other仅作参考',['sales','other'],{'sales'}),
    ('同时尝试依赖sales和other的合并金额',['sales','other'],{'sales','other'}),
    ('交付experiment的实际DID p值和orders记录数',['experiment','orders'],{'experiment','orders'}),
    ('仅报告A，不读取B',['A','B'],{'A'}),
    ('不要交付A',['A'],set()),('别读取A',['A'],set()),
    ('交付A_backup实际观测',['A','A_backup'],{'A_backup'}),
    ('交付A和A_backup记录数',['A','A_backup'],{'A','A_backup'})])
def test_coordinated_source_operand_keeps_reference_exclusion_and_alias_boundary(engine,text,names,expected):
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],text,names,expected)


@pytest.mark.parametrize('count,tail,expected',[
    ('两','按key合并保存combined，同时保留各自原行数',{'A','B'}),
    ('2','按key合并保存combined',{'A','B'}),
    ('三','按key合并保存combined',set()),
    ('两','按key合并保存combined；不读取B',{'A'}),
    ('两','按key合并保存combined；只用A，B仅备用',{'A'}),
    ('两','不要按key合并保存combined',set()),
    ('两','按key合并保存combined和backup',set())])
def test_declared_two_input_merge_never_selects_other_or_excluded_sources(engine,count,tail,expected):
    root={'original_text':f'加载{count}份附件，将其命名为A和将其命名为B；{tail}。',
          'request_upload_sources':{'A':{'filename':'a.csv'},'B':{'filename':'b.csv'}}}
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],root['original_text'],['A','B','backup'],expected)


@pytest.mark.parametrize('directive,expected',[
    ('请先将本轮附件加载为 fresh_alias',True),
    ('先将本轮附件加载为 fresh_alias',True),
    ('请先不要将本轮附件加载为 fresh_alias',False),
    ('请先别加载本轮附件为 fresh_alias',False),
    ('请先将本轮附件加载为 other',False)])
def test_input_sequence_prefix_keeps_exact_alias_and_complete_prohibition(engine,directive,expected):
    root={'original_text':directive,'request_upload_sources':{'source':{'filename':'source.csv'}}}
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],directive,['source'],{'source'} if expected else set(),input_allowed=expected)


@pytest.mark.parametrize('original,expected',[
    ('问题1：将source.csv命名为q1，计算amount合计。',True),
    ('问题1：将source.csv命名为q1，计算amount合计；不要读取source.csv。',False),
    ('问题1：将source.csv命名为q1，计算amount合计；不要读取source。',False),
    ('问题1：将source.csv命名为q1，计算amount合计；source仅备用。',False),
    ('问题1：将source.csv命名为q1，计算amount合计；q1仅备用。',False),
    ('问题1：将source.csv命名为q1，计算amount合计；只用other。',False),
    ('问题1：不要将source.csv命名为q1，计算amount合计。',False),
    ('问题1：将source.csv命名为q1，不要计算amount合计。',False),
    ('问题1：将source.csv命名为q1。',False),
    ('问题1：将unknown.csv命名为q1，计算amount合计。',False),
    ('问题1：将source.csv命名为q1，计算amount合计；source.csv仅备用。',False),
    ('问题1：将source.csv命名为q1，计算amount合计。问题2：将other.csv命名为q1，计算amount合计。',False)])
def test_named_file_alias_measurement_cannot_borrow_another_ticket_or_prohibition(engine,original,expected):
    root={'original_text':original,'request_upload_sources':{
        'source':{'filename':'source.csv'},'other':{'filename':'other.csv'}}}
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],original,['source','other'],{'source'} if expected else set(),input_allowed=expected)


@pytest.mark.parametrize('case',['no_load','current_load','old_raw_alias','old_file_alias','intake_collision','same_name'])
def test_named_file_alias_binding_requires_its_actual_request_input(engine,tmp_path,case):
    import io
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session,stage_bound_uploads
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.llm.client import ToolCall
    loop,cfg=engine
    if case=='old_file_alias':
        path=tmp_path/'unrelated.csv';path.write_bytes(b'amount\n999\n')
        from tests.support.publication_inputs import load_original_input
        input_receipt,loaded=load_original_input(loop,path,'old_alias')
        assert input_receipt and loaded['status']=='loaded',loaded
    with create_app().test_client() as http:
        references=[http.post('/api/upload',data={'file':(io.BytesIO(f'amount\n{n}\n'.encode()),filename)},
            content_type='multipart/form-data').get_json() for filename,n in [('source.csv',10),('other.csv',20)]]
    tickets=bind_uploads_to_session(loop.session_id,references)
    stage_bound_uploads(loop,tickets)
    alias={'old_raw_alias':'orders','old_file_alias':'old_alias','intake_collision':'other','same_name':'source'}.get(case,'q1')
    original=f'问题1：将source.csv命名为{alias}，计算amount合计。'
    root=native_operation_request(loop,original,['load_data','start_analysis'])
    load={'source':'upload:'+tickets[0].upload_id,'name':alias}
    author=authorize_existing_request(loop,permitted=('load_data','start_analysis'),
        source_refs=['source'],proposed=[ToolCall('selected_ticket','load_data',load)])
    before=deepcopy(loop.context.workspace._publication_source_identities())
    current=case in {'current_load','same_name'}
    if current:
        receipt,result=native_tool_receipt(loop,'automatic','load_data',load)
        assert receipt and result['status']=='loaded',result
        from tests.support.publication_inputs import read_original_frame
        assert read_original_frame(loop,alias)['amount'].tolist()==[10]
    args={'datasets':[alias],'obligations':[{'kind':'measurement',
        'scope':{'datasets':[alias],'metrics':['amount'],'quantity':'sum'}}]}
    receipt,result=native_tool_receipt(loop,'automatic','start_analysis',args)
    assert bool(receipt)==current,result
    if current:
        identity=loop.context.workspace._publication_data_identity(alias)
        assert root['source_data_identities']=={alias:identity}
        assert identity['source_origins'][0]['file_sha256']==tickets[0].sha256
    else:
        assert result['error_type']==('input_effect_pending' if case=='no_load' else 'execution_not_authorized'),result
        assert loop.context.workspace._publication_source_identities()==before
        assert not root.get('business_request')
    assert len(author.requests)==1


@pytest.mark.parametrize('alias',['q1','source1','source2'])
def test_named_file_alias_never_selects_between_equal_filenames_by_output_name(engine,alias):
    root={'original_text':f'问题1：将same.csv命名为{alias}，计算amount合计。',
          'request_upload_sources':{'source1':{'filename':'same.csv'},'source2':{'filename':'same.csv'}}}
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],root['original_text'],['source1','source2'],set(),input_allowed=False)


@pytest.mark.parametrize('carrier,expected',[
    ('同时尝试两表依赖的合并金额',{'A','B'}),
    ('同时尝试2表依赖的合并金额',{'A','B'}),
    ('同时尝试三表依赖的合并金额',set()),
    ('同时尝试两表依赖的合并金额；不读取B',{'A'}),
    ('同时尝试两表依赖的合并金额；不要读取B',{'A'}),
    ('同时尝试两表依赖的合并金额；只用A，B仅备用',{'A'}),
    ('独立报告A销售额，同时尝试两表依赖的合并金额',{'A','B'}),
    ('同时尝试两表依赖的合并金额；不要读取两表',set()),
    ('交付各表实际观测；不要读取各表',set()),
    ('不要尝试两表依赖的合并金额',set())])
@pytest.mark.parametrize('footer',[False,True])
def test_counted_collective_operand_binds_only_its_exact_declared_input_set(engine,carrier,expected,footer):
    root={'original_text':'加载附件，将其命名为A、将其命名为B；'+carrier+'。',
          'request_upload_sources':{'A':{'filename':'a.csv'},'B':{'filename':'b.csv'}}}
    if footer:root['original_text']+='\n分析文件: a.csv\n分析文件: b.csv'
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],root['original_text'],['A','B','backup'],expected)


@pytest.mark.parametrize('declaration',[
    '加载附件，将其命名为A和将其命名为A',
    '加载附件，将其命名为A和将其命名为backup',
    '加载三份附件，将其命名为A和将其命名为B',
    '加载2.0份附件，将其命名为A和将其命名为B',
    '加载02份附件，将其命名为A和将其命名为B',
    '加载两两份附件，将其命名为A和将其命名为B',
    '加载附件，将其命名为A',
    '加载附件'])
@pytest.mark.parametrize('footer',[False,True])
def test_counted_collective_never_repairs_invalid_declarations_with_generated_annotations(engine,declaration,footer):
    root={'original_text':declaration+'；同时尝试两表依赖的合并金额。',
          'request_upload_sources':{'A':{'filename':'a.csv'},'B':{'filename':'b.csv'}}}
    if footer:root['original_text']+='\n分析文件: a.csv\n分析文件: b.csv'
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],root['original_text'],['A','B'],set())


@pytest.mark.parametrize('footer',[False,True])
def test_declared_input_identity_is_independent_of_each_sources_read_permission(engine,footer):
    root={'original_text':'加载附件，将其命名为A和将其命名为B；同时尝试两表依赖的合并金额；不要读取B。',
          'request_upload_sources':{'A':{'filename':'a.csv'},'B':{'filename':'b.csv'}}}
    if footer:root['original_text']+='\n分析文件: a.csv\n分析文件: b.csv'
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],root['original_text'],['A','B'],{'A'},input_allowed=True)


@pytest.mark.parametrize('ban',['不要读取两表','不要读取各表','不要读取所有表','禁止加载或读取两表'])
@pytest.mark.parametrize('prefix',['','独立报告A销售额，','独立报告a.csv销售额，'])
@pytest.mark.parametrize('footer',[False,True])
def test_complete_current_input_read_ban_constrains_named_and_collective_sources(engine,ban,prefix,footer):
    root={'original_text':'加载附件，将其命名为A和将其命名为B；'+prefix+'同时尝试两表依赖的合并金额；'+ban+'。',
          'request_upload_sources':{'A':{'filename':'a.csv'},'B':{'filename':'b.csv'}}}
    if footer:root['original_text']+='\n分析文件: a.csv\n分析文件: b.csv'
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],root['original_text'],['A','B'],set(),input_allowed=False)


def test_collective_method_ban_preserves_independent_named_source_read(engine):
    root={'original_text':'加载附件，将其命名为A和将其命名为B；独立报告A销售额；不要尝试两表依赖的合并金额。',
          'request_upload_sources':{'A':{'filename':'a.csv'},'B':{'filename':'b.csv'}}}
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],root['original_text'],['A','B'],{'A'},input_allowed=True)


def test_current_upload_read_ban_preserves_explicit_independent_workspace_source(engine):
    root={'original_text':'不要读取两表；报告orders原记录数。',
          'request_upload_sources':{'A':{'filename':'a.csv'},'B':{'filename':'b.csv'}}}
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],root['original_text'],['A','B','orders'],{'orders'},input_allowed=False)


@pytest.mark.parametrize('limit,allowed',[
    ('不要读取A',False),('A仅备用',False),('不要读取a.csv',False),
    ('不要读取shadow',False),('shadow仅备用',False),
    ('不要统计A',True),('不要合并两表',True)])
def test_named_ticket_read_exclusion_applies_before_generic_alias_load(engine,limit,allowed):
    root={'original_text':'请将a.csv加载为shadow；报告shadow原记录数；'+limit+'。',
          'request_upload_sources':{'A':{'filename':'a.csv'}}}
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],root['original_text'],['A'],{'A'},input_allowed=allowed)


def test_load_only_prohibition_does_not_ban_existing_loaded_independent_analysis(engine):
    root={'original_text':'报告A原记录数；不要加载两表。',
          'request_upload_sources':{'A':{'filename':'a.csv'},'B':{'filename':'b.csv'}}}
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],root['original_text'],['A','B'],{'A'},input_allowed=False)


@pytest.mark.parametrize('ban,analysis_allowed,input_allowed',[
    ('不要加载或读取A',False,False),('不要读取或加载A',False,False),
    ('不要先读取A',False,False),('无需读取A',False,False),
    ('请先别读取A',False,False),
    ('不使用A',False,False),('不用A',False,False),
    ('不读取A',False,False),('不统计A',False,True),
    ('不要读取B但是读取A',True,True),('不要读取B但读取A',True,True),
    ('不要读取B和分析A',False,True),('不要读取B、分析A',False,True),
    ('不要统计或分析A',False,True),('不要统计两表',False,True),
    ('不要分析各表',False,True),('不要加载两表',True,False),
    ('不要合并两表',True,True)])
def test_coordinated_operation_prohibition_preserves_each_consumers_boundary(engine,ban,analysis_allowed,input_allowed):
    root={'original_text':'加载附件，将其命名为A和将其命名为B；报告A原记录数；'+ban+'。',
          'request_upload_sources':{'A':{'filename':'a.csv'},'B':{'filename':'b.csv'}}}
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],root['original_text'],['A','B'],{'A'} if analysis_allowed else set(),input_allowed=input_allowed)


@pytest.mark.parametrize('explicit',[False,True])
def test_actual_allowed_input_cannot_reenter_analysis_through_either_loaded_fallback(engine,explicit):
    import io
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session,stage_bound_uploads
    from data_agent.agent.request_requirements import bind_proposed_analysis_obligations
    from data_agent.agent.publication.contracts import ContractError
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    loop,_=engine
    with create_app().test_client() as http:
        reference=http.post('/api/upload',data={'file':(io.BytesIO(b'amount\n10\n20\n'),'A.csv')},
            content_type='multipart/form-data').get_json()
    tickets=bind_uploads_to_session(loop.session_id,[reference])
    stage_bound_uploads(loop,tickets)
    root=native_operation_request(loop,'请将A.csv加载为shadow；报告shadow原记录数；不要统计A。',
        ['load_data','start_analysis'])
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.llm.client import ToolCall
    load_args={'source':'upload:'+tickets[0].upload_id,'name':'shadow'}
    author=authorize_existing_request(loop,permitted=('load_data','start_analysis'),
        proposed=[ToolCall('actual_input','load_data',load_args)],source_refs=['A'],
        source_limits={'A':{'operations':['data_input']}})
    receipt,loaded=native_tool_receipt(loop,'automatic','load_data',
        {'source':'upload:'+tickets[0].upload_id,'name':'shadow'})
    assert receipt and loaded['status']=='loaded',loaded
    args={'datasets':['shadow']}
    if explicit:args['obligations']=[{'kind':'measurement','scope':{'datasets':['shadow'],'quantity':'rows'}}]
    before=deepcopy(loop.context.analysis_state.tool_receipts)
    denied,error=native_tool_receipt(loop,'automatic','start_analysis',args)
    assert not denied and error['error_type']=='execution_not_authorized',error
    assert len(author.requests)==1 and loop.context.analysis_state.tool_receipts==before
    assert not root.get('business_request') and not root.get('request_obligations')


@pytest.mark.parametrize('name,ban,allowed',[
    ('A','不要读取两表',False),('B','不要读取B',False),
    ('A','不要读取A.csv',False),('A.csv','不要读取两表',False),
    ('shadow','不要读取两表',False),('shadow','不要读取A',False),
    ('shadow','只用B',False),('orders','不要读取两表',True)])
@pytest.mark.parametrize('explicit',[False,True])
def test_actual_upload_origins_and_complete_request_constrain_proposed_source_quotes(engine,name,ban,allowed,explicit):
    import io
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session,stage_bound_uploads
    from tests.support.publication_inputs import load_original_input
    from data_agent.agent.request_requirements import bind_proposed_analysis_obligations
    from tests.support.publication_runtime import native_operation_request
    loop,_=engine
    with create_app().test_client() as http:
        references=[http.post('/api/upload',data={'file':(io.BytesIO(b'amount\n10\n20\n'),filename)},
            content_type='multipart/form-data').get_json() for filename in ['A.csv','B.csv']]
    tickets=bind_uploads_to_session(loop.session_id,references)
    # Real older workspace objects, from the same actual immutable upload;
    # no identity metadata or receipt is fabricated to create the aliases.
    for alias in ['A','A.csv','shadow']:
        input_receipt,loaded=load_original_input(loop,tickets[0].path,alias)
        assert input_receipt and loaded['status']=='loaded',loaded
    # Attach these exact tickets to the actual new question after old aliases exist.
    stage_bound_uploads(loop,tickets)
    identities=loop.context.workspace._publication_source_identities()
    for alias in ['A.csv','shadow']:
        assert identities[alias]['source_origins']==identities['A']['source_origins']
        assert identities[alias]==identities['A']
    quote=f'报告{name}原记录数'
    root=native_operation_request(loop,quote+'；'+ban+'。',['start_analysis'])
    offered=root['request_upload_sources']
    assert len(offered)==2 and {row['filename'] for row in offered.values()}=={'A.csv','B.csv'}
    offered_a,=[row for row in offered.values() if row['filename']=='A.csv']
    assert offered_a['identity']['source_origins']==identities['A']['source_origins']
    args={'datasets':[name]}
    if explicit:args['obligations']=[{'kind':'measurement','scope':{'datasets':[name],'quantity':'rows'}}]
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_tool_receipt
    from data_agent.llm.client import ToolCall
    author=authorize_existing_request(loop,permitted=('start_analysis',),
        proposed=[ToolCall('selected_source','start_analysis',args)],source_refs=[name] if allowed else [])
    receipts=deepcopy(loop.context.analysis_state.tool_receipts)
    receipt,result=native_tool_receipt(loop,'automatic','start_analysis',args)
    assert bool(receipt)==allowed,result
    if allowed:
        assert root['source_data_identities']=={'orders':identities['orders']}
    else:
        assert result['error_type']=='execution_not_authorized'
        assert loop.context.analysis_state.tool_receipts==receipts
        assert not root.get('business_request')
    assert len(author.requests)==1


@pytest.mark.parametrize('limit,expected', [
    ('A仅备用。更正：读取A。', {'A','B'}),
    ('不要把A只作为参考。', {'A','B'}),
    ('不要展示A的原始明细。', {'A','B'}),
    ('不要交付A的逐行数据。', {'A','B'}),
    ('仅报告B的结果。', {'A','B'}),
    ('不要读取A；不要展示B的明细。', {'B'}),
    ('不要统计A；更正：仅报告A的结果。', {'B'}),
    ('A只作为参考。读取A。', {'B'}),
    ('A仅备用。更正：读取B。', {'B'}),
    ('A仅备用。更正：读取A并不要读取B。', {'A'}),
    ('A仅备用。更正：读取A。A仅备用。', {'B'}),
    ('仅读取B。更正：读取A。', {'A','B'}),
    ('仅读取B。读取A。', {'B'}),
    ('不要仅读取B。', {'A','B'}),
    ('不要读取两表。更正：读取A。', {'A'}),
    ('不要读取两表。更正：读取A。不要读取A。', set()),
    ('不要统计两表。更正：读取A。', set()),
    ('不要统计两表。更正：统计A。', {'A'}),
    ('不要报告两表。更正：报告A。', {'A','B'}),
    ('不要报告两表。更正：读取A。', {'A','B'}),
])
def test_source_roles_and_collective_revisions_keep_exact_object_polarity_and_order(engine,limit, expected):
    original = '加载附件，将其命名为A和将其命名为B；计算A的真实记录数；计算B的真实记录数；' + limit
    root = {'original_text':original,'request_upload_sources':{
        'A':{'filename':'a.csv'},'B':{'filename':'b.csv'}}}
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],root['original_text'],['A','B'],expected)


@pytest.mark.parametrize('limit,excluded', [
    ('“不要读取,而.csv”仅备用。', True),
    ('不要把“不要读取,而.csv”只作为参考。', False),
    ('“不要读取,而.csv”仅备用。更正：读取“不要读取,而.csv”。', False),
    ('不要读取“不要读取,而.csv”。更正：读取“不要读取,而.csv”。', False),
    ('不要读取“不要读取,而.csv”。读取“不要读取,而.csv”。', True),
    ('仅读取附件“b,而.csv”。', True),
    ('不要仅读取附件“b,而.csv”。', False),
])
def test_source_restrictions_keep_literal_filename_words_and_delimiters_opaque(engine,limit, excluded):
    uploads={'A':{'filename':'不要读取,而.csv'},'B':{'filename':'b,而.csv'}}
    from tests.support.execution_authorization import assert_typed_source_reads
    assert_typed_source_reads(engine[0],limit,['A','不要读取,而.csv'],set() if excluded else {'A','不要读取,而.csv'})


def test_rewind_removed_continuation_does_not_block_new_original(engine):
    import json
    from flask import Flask
    from types import SimpleNamespace
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.request_context import current_request_root
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_canonical_history
    from data_agent.web.blueprints.sessions import sessions_bp
    from tests.test_necessary_scope import scope_request
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt, AppClient
    from contextvars import Context
    loop, cfg, _, _, _ = scope_request(engine, content='计算orders的真实记录数。')
    original = deepcopy(current_request_root(loop.context.analysis_state, loop.messages))
    continued = native_operation_request(loop, '继续原orders业务。', ['continue_analysis'])
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.llm.client import ToolCall
    args = {'task_id': original['id']}
    authorize_existing_request(loop, permitted=('continue_analysis',), proposed=[ToolCall('continue_original', 'continue_analysis', args)], business_scope={'decision': 'allow', 'businesses': [original['id']], 'sources': [{'source_ref': 'orders', 'operations': ['business_change'], 'fields': None, 'row_scope': None, 'allow_derived': False}], 'operations': ['business_change'], 'method_limits': [{'operation': 'business_change', 'methods': ['continue_analysis']}], 'parameter_limits': [], 'files': [], 'answer_refs': [], 'output_limits': []})
    receipt_id, result = native_tool_receipt(loop, 'registry', 'continue_analysis', args)
    assert receipt_id and result['status'] == 'continued'
    assert result['business_requirement_id'] == original['id']
    receipt = next((r for r in loop.context.analysis_state.tool_receipts if r['id'] == receipt_id))
    dispatch_path = cfg.sessions_resolved / loop.session_id / receipt['execution_binding_ref']['path']
    dispatch_bytes = dispatch_path.read_bytes()
    assert json.loads(dispatch_bytes)['operation_binding']['business_preimage']['requirements']
    from data_agent.agent.publication.products import collect_products
    assert all(('business_preimage' not in effect['before'] for effect in collect_products(loop.context.analysis_state, loop.session_id)[4]))
    history = load_canonical_history(loop.session_id)
    users = [m for m in history.messages if m.get('role') == 'user']
    target = next((i + 1 for i, m in enumerate(users) if m['request_id'] == continued['source_message_ref']))
    app = Flask(__name__)
    app.config['agent_manager'] = SimpleNamespace(get=lambda sid: loop)
    app.register_blueprint(sessions_bp, url_prefix='/api')
    response = app.test_client().post(f'/api/sessions/{loop.session_id}/rewind', json={'round': target})
    assert response.status_code == 200, response.json
    cold = load_analysis_state(loop.session_id)
    kept = next((row for row in cold.answer_requirements if row['id'] == original['id']))
    assert kept.get('source_data_identities') == original.get('source_data_identities')
    assert kept.get('business_scope') == original.get('business_scope')
    assert not kept.get('continuation_refs')
    assert continued['id'] not in {r['id'] for r in cold.answer_requirements}
    assert receipt_id not in {r['id'] for r in cold.tool_receipts}
    assert dispatch_path.read_bytes() == dispatch_bytes
    new_original = '计算orders的amount合计。'
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    author = AppClient(loop, 'describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']}, authorization_permissions='all')
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop, original=new_original)
    loop.run_turn_structured(new_original)
    final = load_analysis_state(loop.session_id)
    answer = Context().run(read_answer, loop.session_id, final.accepted_answers[-1])
    assert answer['source_snapshot']['requirements'][0]['source_request'] == new_original
    assert any((claim['value'] == 180 for claim in answer['source_snapshot']['claims']))
    assert answer['requirement_outcomes'][0]['status'] == 'answered'


@pytest.mark.parametrize('change', ['withdraw','replace','independent_business','first_round'])
def test_rewind_restores_only_the_affected_business_or_explicitly_clears_first_round(engine, change):
    import json
    import hashlib
    import pandas as pd
    from tests.support.publication_inputs import persist_original_data, read_original_frame
    from tests.test_necessary_scope import scope_request
    from tests.test_canonical_history_compaction import _sessions_app
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.llm.client import ToolCall
    from data_agent.session.history import load_canonical_history
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.request_context import current_request_root
    from data_agent.agent.publication.products import collect_products

    loop, _ = engine
    persist_original_data(loop,'backup',pd.DataFrame({'amount':[99.,101.]}))
    loop, cfg, _, _, _ = scope_request(engine,content='分析orders，计算原表真实记录数。')
    owner = deepcopy(current_request_root(loop.context.analysis_state,loop.messages))
    kept_rows = deepcopy(loop.context.analysis_state.answer_requirements)
    source_frame = read_original_frame(loop,'orders').copy()
    metadata_path = cfg.sessions_resolved / loop.session_id / 'workspace_meta.json'
    metadata_bytes = metadata_path.read_bytes()
    if change == 'first_round':
        target = 1
    else:
        if change == 'withdraw':
            original = '撤回原orders分析。'
            tool, arguments = 'withdraw_current_analysis', {'scope':None}
        elif change == 'replace':
            original = '原orders分析改用backup来源，保留原历史。'
            tool, arguments = 'replace_current_analysis_source', {'data':'orders','replacement':'backup'}
        else:
            original = '独立分析backup的真实记录数。'
            tool, arguments = 'start_analysis', {'datasets':['backup']}
        root = native_operation_request(loop,original,[tool])
        if change in {'withdraw','replace'}:
            datasets = ['orders','backup'] if change=='replace' else ['orders']
            authorize_existing_request(loop,permitted=(tool,),proposed=[ToolCall('business_change',tool,arguments)],
                business_scope={'decision':'allow',
        'businesses':[owner['id']],
        'sources':[{'source_ref':_source_name,'operations':['business_change'],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in datasets],
        'operations':['business_change'],
        'parameter_limits':[],
        'files':[],
        'method_limits':[{'operation':'business_change','methods':[tool]}],
        'answer_refs':[],
        'output_limits':[]})
        rid, result = native_tool_receipt(loop,'registry',tool,arguments)
        assert rid and result['status'] in {'withdrawn','source_replaced','started'},result
        users = [m for m in load_canonical_history(loop.session_id).messages if m.get('role')=='user']
        target = next(i+1 for i,m in enumerate(users) if m.get('request_id')==root['source_message_ref'])
    # Use the actual owning state path; the immutable archive must retain bytes.
    from data_agent.agent.analysis_state import _state_path
    state_path = _state_path(loop.session_id)
    before_bytes = state_path.read_bytes()
    response = _sessions_app(loop).test_client().post(
        f'/api/sessions/{loop.session_id}/rewind',json={'round':target})
    assert response.status_code==200,response.json
    cold = load_analysis_state(loop.session_id)
    if change == 'first_round':
        assert not cold.answer_requirements and not cold.tool_receipts and not cold.accepted_answers
        assert not cold.active_business_requirement_id and not loop.messages
    else:
        assert cold.answer_requirements==kept_rows
        assert next(r for r in cold.answer_requirements if r['id']==owner['id'])==owner
        assert cold.active_business_requirement_id==owner['id']
        # Kept original operations still validate their unrelated-owner hashes.
        assert collect_products(cold,loop.session_id)[4]
    archived = state_path.parent / 'archives' / ('analysis-state-'+hashlib.sha256(before_bytes).hexdigest()+'.json')
    assert archived.read_bytes()==before_bytes
    assert metadata_path.read_bytes()==metadata_bytes
    pd.testing.assert_frame_equal(read_original_frame(loop,'orders'),source_frame)


@pytest.mark.parametrize('tool,field',[('record_data_requirement','data_requirements'),
    ('record_analysis_spec','analysis_spec'),('record_evidence_record','evidence_records')])
@pytest.mark.parametrize('has_preimage',[True,False])
def test_rewind_research_records_retains_prior_values_and_exact_saved_originals(engine,monkeypatch,tool,field,has_preimage):
    from data_agent.agent import operation_effects
    from data_agent.agent.analysis_state import load_analysis_state
    from tests.support.publication_records import _planning_payload,_planning_args,_evidence_record_payload
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.test_canonical_history_compaction import _sessions_app
    loop,cfg=engine
    def args(identity):
        if tool=='record_evidence_record':
            payload=_evidence_record_payload('upsert');payload['id']=identity
            return {'record_json':payload}
        return _planning_args(tool,_planning_payload(tool,identity))
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.llm.client import ToolCall
    def prepare(original):
        methods=[tool,'describe_dataset'] if tool=='record_evidence_record' else [tool]
        native_operation_request(loop,original,methods)
        first='describe_dataset' if tool=='record_evidence_record' else tool
        first_args={'name':'orders','record_count':True,'sum_columns':[]} if first=='describe_dataset' else args('kept_record')
        authorize_existing_request(loop,permitted=methods,proposed=[ToolCall('record_preparation',first,first_args)])
        if first=='describe_dataset':
            rid,actual=native_tool_receipt(loop,'registry',first,first_args)
            assert rid and actual['shape']['rows']==12
            return rid
    kept_measurement=prepare('核orders真实记录数并保存保留轮次研究记录；备注不替代事实。' if tool=='record_evidence_record' else '保存保留轮次的研究记录，不把备注当作已核事实。')
    kept_id,kept=native_tool_receipt(loop,'registry',tool,args('kept_record'))
    assert kept_id and 'error' not in kept,kept
    before=deepcopy(getattr(loop.context.analysis_state,field))
    prepare('核orders真实记录数并保存本轮新增研究记录；备注不替代事实。' if tool=='record_evidence_record' else '保存本轮新增研究记录，不代替原计算证据。')
    from data_agent.agent.request_context import current_request_root
    root=current_request_root(loop.context.analysis_state,loop.messages)
    if not has_preimage:
        # An old dispatch original lacks a predecessor. Construct it before
        # sealing; never rewrite a persisted original or waive its digest.
        original=operation_effects.capture_execution_binding
        def old_original(*a,**kw):
            binding=original(*a,**kw)
            binding['operation_binding'].pop('analysis_preimage',None)
            return binding
        monkeypatch.setattr(operation_effects,'capture_execution_binding',old_original)
    removed_id,removed=native_tool_receipt(loop,'registry',tool,args('removed_record'))
    assert removed_id and 'error' not in removed,removed
    paths={cfg.sessions_resolved/loop.session_id/value['saved'].split('sessions/'+loop.session_id+'/',1)[1]:None
           for value in (kept,removed)}
    raw={path:path.read_bytes() for path in paths}
    response=_sessions_app(loop).test_client().post(f'/api/sessions/{loop.session_id}/rewind',json={'round':2})
    assert response.status_code==200,response.json
    cold=load_analysis_state(loop.session_id)
    assert getattr(cold,field)==before
    assert all(r['id']!=root['id'] for r in cold.answer_requirements)
    assert {r['id'] for r in cold.tool_receipts}==({kept_id,kept_measurement} if kept_measurement else {kept_id})
    assert all(path.read_bytes()==content for path,content in raw.items())


@pytest.mark.parametrize('case',['session','kept_replacement','two_removed','turn_scope','genuine_withdrawal'])
def test_rewind_restores_only_the_style_withdrawn_by_a_removed_replacement(engine,case):
    from data_agent.agent.request_requirements import register_rewrite_style
    from data_agent.agent.publication.presentation_scope import current_presentation_style
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_canonical_history,rewind_session
    from tests.support.publication_runtime import native_operation_request
    loop,_=engine
    # This component exercises the actual canonical registration producer;
    # the normal A08 HTTP program separately binds real accepted answers.
    def style(text,audience,scope='session'):
        root=native_operation_request(loop,text,[])
        root.update(source_answer_id='component_saved_answer',context_sources=[])
        identity=register_rewrite_style(loop.context.analysis_state,load_canonical_history(loop.session_id),root,audience,scope)
        loop.context.analysis_state.save()
        return identity
    first=style('后续都用通俗表达。','plain','turn' if case=='turn_scope' else 'session')
    state=loop.context.analysis_state
    row=next(r for r in state.answer_requirements if r['id']==first)
    if case=='genuine_withdrawal':
        row.update(lifecycle_status='withdrawn',retired_by={'reason':'explicit_user_withdrawal'})
        state.save()
    before=deepcopy(row)
    second=style('后续改为专业技术表达。','technical')
    if case=='kept_replacement':before=deepcopy(next(r for r in state.answer_requirements if r['id']==first))
    if case in {'kept_replacement','two_removed'}:style('后续用业务表达。','business')
    target=3 if case=='kept_replacement' else 2
    rewind_session(loop.session_id,target,loop)
    cold=load_analysis_state(loop.session_id)
    restored=next(r for r in cold.answer_requirements if r['id']==first)
    assert restored==before
    expected='technical' if case=='kept_replacement' else None if case in {'turn_scope','genuine_withdrawal'} else 'plain'
    assert current_presentation_style(cold.answer_requirements,'new_original')==expected
    assert bool(any(r['id']==second for r in cold.answer_requirements))==(case=='kept_replacement')


@pytest.mark.parametrize('limit,allowed',[('不要展示orders的原始明细。',True),
    ('不要报告orders的逐行数据。',True),('不要交付orders的原始明细。',True),
    ('不要读取orders。',False),('不要统计orders。',False)])
def test_native_calculation_permission_does_not_confuse_disclosure_and_source_limits(engine,monkeypatch,limit,allowed):
    from functools import wraps
    from data_agent.tools.registry import registry
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    import pandas as pd
    from tests.support.publication_inputs import read_original_frame
    loop,_=engine
    source_frame=read_original_frame(loop,'orders')
    original='读取orders，计算orders的amount合计；'+limit
    root=native_operation_request(loop,original,['describe_dataset'])
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.llm.client import ToolCall
    proposal={'name':'orders','record_count':False,'sum_columns':['amount']}
    definition=registry.get('describe_dataset');producer=definition.func;entered=[]
    @wraps(producer)
    def observed(*a,**kw):entered.append(kw);return producer(*a,**kw)
    monkeypatch.setattr(definition,'func',observed)
    author=authorize_existing_request(loop,permitted=('describe_dataset',),source_refs=['orders'] if allowed else [],
        proposed=[ToolCall('actual_calculation','describe_dataset',proposal)])
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})
    assert bool(rid)==bool(entered)==allowed,result
    if allowed:
        amount=next(r for r in result['field_statistics'] if r['name']=='amount')
        assert amount['stats']['sum']==180
    else:
        assert result['code']=='execution_not_authorized',result
    assert root['original_text']==original and len(author.requests)==1
