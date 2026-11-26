from tests.support.source_units import external_source_write
from tests.support.component_drafts import model_product_slots
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
from data_agent.agent.publication import runtime as _publication_owner
import json as _component_json
from tests.support.component_drafts import compose_component
"""Canonical source declarations retain the existing scale and receipt fences."""
from copy import deepcopy
import json

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_trusted_publication_runtime import draft


def declared_input(engine, declaration, *, column='retention', scale='fraction', proposal_scale=None, accepted=True):
    from tests.test_native_business_contracts import seed
    loop, cfg = engine
    frame = pd.DataFrame({'day': range(1, 8), 'retention': [0.55, 0.42, 0.31, 0.24, 0.18, 0.13, 0.1], 'other': [0.55, 0.42, 0.31, 0.24, 0.18, 0.13, 0.1]})
    persist_original_data(loop, 'orders', frame)
    loop.context.workspace.persist_dataset(loop.session_id, 'orders')
    seed(loop)
    original = '请分析orders；' + declaration + '；报告orders的实际D1至D7原值，保留D30未验证边界。'
    from tests.test_native_business_contracts import run
    arguments = {'name': 'orders', 'x_col': 'day', 'y_col': column, 'zero_values': 'keep', 'value_scale': scale, 'source_declaration': {'source_ref': '$original_message', 'scale': proposal_scale or scale}}
    model, output = run(loop, original, [('curve_fitting', arguments)], constraint_verdicts={'source_scale_declaration': 'accept' if accepted else 'gap'}, authorization_permissions='all', product_filters=[{'kind': 'claim', 'tool': 'curve_fitting', 'dataset': 'orders', 'product_kind': 'series'}])
    receipts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'curve_fitting']
    assert len(receipts) == 1, output
    rid = receipts[0]['id']
    from data_agent.agent.publication.facts import load_receipt_result
    result = load_receipt_result(session_id=loop.session_id, receipt_id=rid)[2]
    assert [p['y'] for p in result['points']] == frame[column].tolist()
    assert [m['content'] for m in loop.messages if m['role'] == 'user'] == [original]
    assert len(model.audit_requests) == 1
    return (loop, cfg, rid)


@pytest.mark.parametrize('declaration,scale,unit', [
    ('retention是小数比例', 'fraction', 'proportion'),
    ('Retention uses decimal fractions, including zero', 'fraction', 'proportion'),
    ('orders.retention is percentage points', 'percentage_points', 'percent'),
    ('orders.retention是小数比例', 'fraction', 'proportion'),
    ('retention为百分数原值', 'percentage_points', 'percent'),
    ('该retention列按0到1记比例，0.10就是10%', 'fraction', 'proportion'),
])
def test_explicit_canonical_scale_resolves_original_owner_without_extra_reply(engine, declaration, scale, unit):
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.confirmation.declared_measurements import receipt_declaration
    from data_agent.agent.publication.service import PublicationService
    from tests.test_trusted_publication_pipeline import accept_all
    loop, cfg, rid = declared_input(engine, declaration, scale=scale)
    assert not ConfirmationStore(cfg.sessions_resolved, loop.session_id).read_only().records
    receipt = next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    proof = receipt_declaration(loop.context, receipt)
    assert proof['schema']=='canonical_source_scale.v2' and proof['origin']=='explicit_source_declaration'
    assert proof['scale']==scale and proof['dataset']=='orders' and proof['column']=='retention'
    snapshot = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
    points, = [c for c in snapshot.as_dict()['claims'] if c['basis_refs'][0]['receipt_id']==rid
        and c['basis_refs'][0]['result_path']==['points']]
    leaf, = [c for c in snapshot.as_dict()['claims'] if c['basis_refs'][0]['receipt_id']==rid
        and c['basis_refs'][0]['result_path']==['points',6,'y']]
    assert points['value'][-1]['y']==leaf['value']==.1
    assert points['unit'] is leaf['unit'] is None
    assert not points['target']['curve_scale_binding']['confirmations']
    assert points['target']['source_scale_declaration']==proof
    seen=[]
    def original_review(request):
        seen.append(deepcopy(request))
        return accept_all(request)
    answer=compose_component(PublicationService(snapshot,auditor=original_review),
        sections=json.loads(draft(snapshot))['sections']).as_dict()
    assert len(seen)==1
    part, = [p for p in seen[0]['parts'] if p.get('purpose')=='source_scale_declaration']
    assert declaration in part['text'] and part['source_scale_declaration']==proof
    expected='10%（原值 0.1）' if scale=='fraction' else '0.1%（原值 0.1）'
    assert expected in answer['body'] and '源单位未独立核定' in answer['body']
    assert answer['source_snapshot']==snapshot.as_dict(), 'Display approval cannot alter original facts.'
    assert any(t.get('source_scale_declaration')==proof and t.get('semantic_reviewed')
        and t['disposition']=='accepted' for t in answer['render_trace'])


def _d7_percent_part(snapshot, points):
    from data_agent.agent.publication.answer_references import build_reference_catalog
    leaf, = [c for c in snapshot.as_dict()['claims']
             if c['basis_refs'][0]['receipt_id']==points['basis_refs'][0]['receipt_id']
             and c['basis_refs'][0]['result_path']==['points',6,'y']]
    catalog=build_reference_catalog([points,leaf])
    coordinate, = [key for key,row in catalog.items()
                    if row['kind']=='coordinate' and row['coordinate']['x']==7]
    quantity, = [key for key,row in catalog.items()
                  if row['kind']=='quantity' and row['claim_id']==leaf['id']]
    return {'kind':'text','purpose':'interpretation','claim_refs':[points['id'],leaf['id']],
            'runs':[{'text':'D'},{'ref':coordinate,'display':{'style':'raw','decimals':0}},
                    {'text':' 为 '},{'ref':quantity,'display':{'style':'percent','decimals':0}},
                    {'text':'，这是已核原观测。'}]}


@pytest.mark.parametrize('declaration,column', [
    ('按小数比例呈现', 'retention'),
    ('If observed, retention uses decimal fractions', 'retention'),
    ('Example: retention uses decimal fractions', 'retention'),
    ('retention is not decimal fractions', 'retention'),
    ('"Retention uses decimal fractions"', 'retention'),
    ('```\nRetention uses decimal fractions\n```', 'retention'),
    ('foreign.retention uses decimal fractions', 'retention'),
    ('Retention uses decimal fractions; retention is percentage points', 'retention'),
    ('retention不是小数比例', 'retention'),
    ('如果条件成立，retention是小数比例', 'retention'),
    ('原文“retention是小数比例”', 'retention'),
    ('```\nretention是小数比例\n```', 'retention'),
    ('```\nretention是小数比例', 'retention'),
    ('retention是小数比例；retention是百分数原值', 'retention'),
    ('foreign.retention是小数比例', 'retention'),
    ('retention是小数比例', 'other'),
])
def test_presentation_negation_quote_conflict_and_other_scope_never_grant_scale(engine, declaration, column):
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.publication.contracts import encode
    from tests.test_trusted_publication_pipeline import accept_all
    loop, cfg, rid = declared_input(engine, declaration, column=column,accepted=False)
    assert not ConfirmationStore(cfg.sessions_resolved, loop.session_id).read_only().records
    from data_agent.agent.publication.accepted_answers import read_answer
    saved=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert '10%（原值 0.1）' not in saved['body']
    snapshot = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
    points, = [c for c in snapshot.as_dict()['claims'] if c['basis_refs'][0]['receipt_id'] == rid
               and c['basis_refs'][0]['result_path'] == ['points']]
    assert points['unit'] is None and points['target']['curve_display']['source_unit_verified'] is False
    payload = json.loads(draft(snapshot))
    from data_agent.agent.publication.contracts import ContractError
    payload['sections'][0]['parts'].append(_d7_percent_part(snapshot,points))
    submitted=deepcopy(payload['sections'][0]['parts'][-1])
    def reject_invalid_declaration(request):
        from tests.support.audit_return import bind,document
        return bind(request,document(request,[{'part_id':part['part_id'],
            'disposition':'gap' if part.get('purpose')=='source_scale_declaration' else 'accept',
            'reason':'独立判据：该原文不是当前实际列的明确源尺度声明。' if part.get('purpose')=='source_scale_declaration' else '保留独立原值。'}
            for part in request['parts']]))
    answer=compose_component(PublicationService(snapshot, auditor=reject_invalid_declaration),sections=payload['sections']).as_dict()
    assert any(issue['code']=='answer_reference_unit' and issue.get('submitted_part')==submitted
               for issue in answer['issues']),answer['issues']
    assert 'D7 为 10%，这是已核原观测。' not in answer['body']
    assert answer['source_snapshot']==snapshot.as_dict()
    assert '10%（原值 0.1）' not in answer['body']


@pytest.mark.parametrize('fault', ['scale','dataset','column','version','source_sha','message_ref','offset'])
def test_forged_declaration_cannot_rebind_a_successful_original(engine, fault):
    from data_agent.agent.confirmation.declared_measurements import receipt_declaration
    from data_agent.agent.publication.contracts import ContractError
    loop,cfg,rid=declared_input(engine,'retention是小数比例')
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    forged=deepcopy(receipt)
    declaration=forged['source_scale_declaration']
    if fault=='scale': declaration['scale']='percentage_points'
    elif fault in {'dataset','column'}: declaration[fault]='other'
    elif fault=='version': declaration['data_identity']['version_id']='foreign_version'
    elif fault=='source_sha': declaration['source_ref']['sha256']='sha256:'+'0'*64
    elif fault=='message_ref': declaration['source_ref']['message_ref']='msg_foreign'
    else: declaration['source_ref']['end']+=1
    path=cfg.sessions_resolved/loop.session_id/receipt['execution_binding_ref']['path']
    before=path.read_bytes()
    with pytest.raises(ContractError) as rejected:
        receipt_declaration(loop.context,forged)
    assert rejected.value.code=='execution_parameter_binding'
    assert path.read_bytes()==before and receipt_declaration(loop.context,receipt)['scale']=='fraction'


@pytest.mark.parametrize('fault', ['source_version','canonical_text'])
def test_declaration_read_rechecks_actual_source_and_exact_canonical_text(engine, fault):
    from data_agent.agent.confirmation.declared_measurements import receipt_declaration
    from data_agent.agent.publication.contracts import ContractError
    loop,cfg,rid=declared_input(engine,'retention是小数比例')
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    path=cfg.sessions_resolved/loop.session_id/receipt['execution_binding_ref']['path']
    before=path.read_bytes()
    if fault=='source_version':
        loop.prepare_for_bound_upload()
        frame=loop.context.workspace.get('orders').copy()
        frame.loc[0,'retention']=.56
        external_source_write(loop,'orders',frame)
        from tests.support.publication_inputs import read_original_frame
        assert read_original_frame(loop,'orders').loc[0,'retention']==.56
    else:
        message=next(m for m in loop.messages if m.get('request_id')==receipt['source_scale_declaration']['source_ref']['message_ref'])
        message['content']=message['content'].replace('retention是小数比例','retention是百分数原值')
        loop._auto_save()
    with pytest.raises((ContractError,ValueError)):
        receipt_declaration(loop.context,receipt)
    assert path.read_bytes()==before


def test_same_valued_other_source_cannot_inherit_a_qualified_declaration(engine):
    from tests.test_native_business_contracts import seed, PublicModel
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.confirmation.store import ConfirmationStore
    loop, cfg = engine
    frame = pd.DataFrame({'day': range(1, 8), 'retention': [.55, .42, .31, .24, .18, .13, .1]})
    for name in ['orders', 'other_orders']:
        persist_original_data(loop,name,frame.copy())
        loop.context.workspace.persist_dataset(loop.session_id, name)
    loop.context.workspace.save_meta(loop.session_id);seed(loop)
    from data_agent.tools.data_io import _record_trust_workflow
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='other_orders',
        df=frame,applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    model = PublicModel([('curve_fitting', {'name': name, 'x_col': 'day', 'y_col': 'retention', 'zero_values': 'keep',
        **({'source_declaration':{'source_ref':'$original_message','scale':'fraction'}} if name=='orders' else {})})
                         for name in ['orders', 'other_orders']], authorization_permissions='all')
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop,original='请分析orders和other_orders；orders.retention是小数比例；分别保留两源的实际原值与来源。')
    loop.run_turn_structured('请分析orders和other_orders；orders.retention是小数比例；分别保留两源的实际原值与来源。')
    receipts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'curve_fitting']
    assert len(receipts) == 2
    leaves = {r['arguments']['name']: next(c for c in resolve_native_products(session_id=loop.session_id,
        receipt_id=r['id'])[0] if c['basis_refs'][0]['result_path'] == ['points', 6, 'y']) for r in receipts}
    assert leaves['orders']['value'] == leaves['other_orders']['value'] == .1
    assert leaves['orders']['unit'] is leaves['other_orders']['unit'] is None
    assert leaves['orders']['target']['source_scale_declaration']['dataset']=='orders'
    assert 'source_scale_declaration' not in leaves['other_orders']['target']
    assert not ConfirmationStore(cfg.sessions_resolved,loop.session_id).read_only().records


def test_existing_reverse_confirmation_is_not_overridden_by_a_declaration(engine):
    from tests.test_native_business_contracts import seed, PublicModel
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.contracts import ContractError
    loop, cfg = engine
    persist_original_data(loop,'orders',pd.DataFrame({'day': range(1, 8), 'retention': [.55, .42, .31, .24, .18, .13, .1]}))
    loop.context.workspace.persist_dataset(loop.session_id, 'orders');seed(loop)
    model = PublicModel([
        ('ask_user_question', {'question': '请确认原字段尺度', 'measurement_mapping': {
            'exact_span': 'retention是小数比例', 'dataset': 'orders', 'column': 'retention',
            'x_column': 'day', 'x_start': 1, 'x_end': 7}}),
        ('curve_fitting', {'name': 'orders', 'x_col': 'day', 'y_col': 'retention', 'zero_values': 'keep'})], authorization_permissions='all')
    model.coalesce_tools={'ask_user_question','curve_fitting'}
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop,original='请分析orders；retention是小数比例；报告实际D1至D7原值和原限制。')
    loop.run_turn_structured('请分析orders；retention是小数比例；报告实际D1至D7原值和原限制。')
    active = confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
    assert active is not None and active.status.value == 'suspended'
    assert len(model.authorization_requests)==1
    assert {p['name'] for p in model.authorization_requests[0]['proposed_actions'].values()}=={'ask_user_question','curve_fitting'}
    # The same-response curve was physically terminated at the question. The
    # resumed author re-proposes that exact already offered action on a fresh
    # frame; the original C14 still supplies the only permission decision.
    assert not any(r['tool_name']=='start_analysis' for r in loop.context.analysis_state.tool_receipts)
    model.business_started=True
    model.actions=[('curve_fitting',{'name':'orders','x_col':'day','y_col':'retention','zero_values':'keep',
        'source_declaration':{'source_ref':'$original_message','scale':'fraction'}})]
    loop.resume_turn(active.confirmation_id, 'percentage_points', expected_version=active.version,
                     idempotency_key='actual_reverse_choice')
    receipt, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'curve_fitting']
    assert len(model.authorization_requests)==1
    with pytest.raises(ContractError) as rejected:
        resolve_native_products(session_id=loop.session_id, receipt_id=receipt['id'])
    assert rejected.value.code == 'unit_scope_conflict'
    record, = ConfirmationStore(cfg.sessions_resolved, loop.session_id).read_only().records.values()
    assert record.response == 'percentage_points' and 'source_declaration' not in record.resolution_params


@pytest.mark.parametrize('scale',['raw','unconfirmed'])
def test_typed_raw_or_unconfirmed_never_inherits_the_fraction_display_parameter(engine,scale):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_,rid=declared_input(engine,'retention保留原值，单位尚未确认。',proposal_scale=scale)
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert '10%（原值 0.1）' not in answer['body']
    claims=[claim for claim in answer['source_snapshot']['claims']
        if claim['basis_refs'][0]['receipt_id']==rid]
    assert all(claim['unit'] is None for claim in claims)
    assert all(claim['target']['source_scale_declaration']['scale']==scale for claim in claims)
    assert not any(receipt['tool_name']=='ask_user_question' for receipt in loop.context.analysis_state.tool_receipts)


def test_reviewed_declaration_keeps_grade_and_exact_bytes_after_cold_refresh_and_download(engine):
    from contextvars import Context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from tests.test_shared_contract_normal_chains import _app
    loop,cfg,rid=declared_input(engine,'该retention列按0到1记比例，0.10就是10%。')
    reference=deepcopy(loop.context.analysis_state.accepted_answers[-1])
    answer=read_answer(loop.session_id,reference)
    assert '10%（原值 0.1）' in answer['body'] and '源单位未独立核定' in answer['body']
    original=(cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()
    receipts=deepcopy(loop.context.analysis_state.tool_receipts)
    def cold_read():
        app,manager=_app(object(),object())
        with app.test_client() as http:
            response=http.get('/api/sessions/'+loop.session_id)
            assert response.status_code==200
            assert any(row.get('answer_ref')==reference and row['content']==answer['body']
                for row in response.get_json()['messages'])
            restored=manager.get_or_create(session_id=loop.session_id)
            with use_agent_context(restored.context):
                assert read_answer(loop.session_id,reference)==answer
            assert restored.context.analysis_state.tool_receipts==receipts
            message,=[row for row in response.get_json()['messages'] if row.get('answer_ref')==reference]
            evidence=http.get('/api/sessions/'+loop.session_id+'/replies/'+message['reply_id']+'/evidence')
            assert evidence.status_code==200
            body=evidence.get_json()['body']
            assert body==answer['body'] and evidence.get_json()['answer_id']==answer['answer_id']
            assert evidence.headers['X-Accepted-Answer-SHA256']==reference['sha256']
            assert '源单位未独立核定' in body and '原值 0.1' in body
        assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==original
    Context().run(cold_read)


@pytest.mark.parametrize('declared,original,shown',[
    ('fraction','retention按0到1记录比例，0.10就是10%。','10%（原值 0.1）'),
    ('percentage_points','retention按百分点记录，0.10就是0.10%。','0.1%（原值 0.1）'),
])
def test_source_declaration_display_does_not_require_a_second_parameter_declaration(engine,declared,original,shown):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_,rid=declared_input(engine,original,scale='unknown',proposal_scale=declared)
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    assert receipt['method_parameters']['value_scale']=='unknown'
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert shown in answer['body'] and '源单位未独立核定' in answer['body']
    assert any(claim['value']==.1 and claim['unit'] is None for claim in answer['source_snapshot']['claims'])



def test_optional_cumulative_curve_member_reuses_its_exact_saved_scale_verdict(engine):
    from contextvars import Context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.renderer import accepted_render_rows
    from tests.test_n2_multiturn_context import ReturnAuthor, run
    loop,_,rid=declared_input(engine,'该retention列按0到1记比例，0.10就是10%。',scale='unknown')
    state=loop.context.analysis_state
    original=next(message['content'] for message in loop.messages if message.get('request_id'))
    curve_ref=deepcopy(state.accepted_answers[-1])
    curve_answer=read_answer(loop.session_id,curve_ref)
    visible={row['ref'] for row in accepted_render_rows(curve_answer,{'claim'},visible=True)}
    curve=next(claim for claim in curve_answer['source_snapshot']['claims']
        if claim['id'] in visible and claim['basis_refs'][0]['result_path']==['points'])
    assert curve['target']['source_scale_declaration']['scale']=='fraction'
    sdk=[]
    question='沿用原曲线业务，补充 orders 的真实记录数。'
    counted=run(loop,ReturnAuthor(question,[('continue_analysis',{}),
        ('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})],
        ('continue_analysis','describe_dataset'),[],select=original,statistic='rows'),sdk,streaming=True, authorization_permissions='all')
    count_ref=deepcopy(state.accepted_answers[-1])
    count_visible={row['ref'] for row in accepted_render_rows(counted,{'claim'},visible=True)}
    count=next(claim for claim in counted['source_snapshot']['claims']
        if claim['id'] in count_visible and claim['target'].get('statistic')=='rows')
    assert count['value']==7
    current='保留原记录数，并附上那份已发布曲线的原观测点和尺度说明；不重算。'
    default={'answer_ref':count_ref['answer_id'],'product_refs':[count['id']]}
    class Author(ReturnAuthor):
        def __init__(self):
            super().__init__(current,[('continue_analysis',{'readback':default})],
                             ('continue_analysis',),[],select=original)
            self.readback_permissions.append({'answer_ref':curve_ref['answer_id'],'product_refs':[curve['id']]})
        def chat(self,messages,system='',tools=None,**kwargs):
            view=json.loads(system.split('</accepted_answer_contract>\n',1)[1]) if '</accepted_answer_contract>\n' in system else None
            response=super().chat(messages,system=system,tools=tools,**kwargs)
            for call in response.tool_calls:
                if call.name=='submit_answer':
                    slot,=[slot for slot,row in model_product_slots(view).items() if row['ref']==curve['id']]
                    call.arguments['products']=[slot]
                    call.raw_arguments=json.dumps(call.arguments,ensure_ascii=False)
            return response
    before=deepcopy(state.tool_receipts)
    author=Author()
    answer=run(loop,author,sdk,streaming=True, authorization_permissions='all')
    assert [receipt['tool_name'] for receipt in state.tool_receipts[len(before):] if receipt['tool_name']!='tool_search']==['continue_analysis']
    assert sum(receipt['tool_name']=='curve_fitting' for receipt in state.tool_receipts)==1
    assert '10%（原值 0.1）' in answer['body'] and '源单位未独立核定' in answer['body']
    assert any(trace.get('purpose')=='source_scale_declaration'
        and trace.get('source_answer_id')==curve_ref['answer_id'] and trace['disposition']=='accepted'
        for trace in answer['render_trace'])
    assert len(author.audit_requests)==1
    assert not any(part.get('purpose')=='source_scale_declaration'
                   for part in author.audit_requests[0]['parts'].values())
    reference=deepcopy(state.accepted_answers[-1])
    assert Context().run(read_answer,loop.session_id,reference)==answer
    assert read_answer(loop.session_id,curve_ref)==curve_answer
