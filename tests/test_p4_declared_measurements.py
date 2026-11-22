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


def declared_input(engine, declaration, *, column='retention', scale='fraction'):
    from tests.test_native_business_contracts import seed
    loop, cfg = engine
    frame = pd.DataFrame({'day': range(1, 8), 'retention': [.55, .42, .31, .24, .18, .13, .1],
                          'other': [.55, .42, .31, .24, .18, .13, .1]})
    loop.context.workspace.add('orders', frame)
    loop.context.workspace.persist_dataset(loop.session_id, 'orders')
    seed(loop)
    original = '请分析orders；'+declaration+'；报告orders的实际D1至D7原值，保留D30未验证边界。'
    from tests.test_native_business_contracts import run
    arguments={'name':'orders','x_col':'day','y_col':column,'zero_values':'keep','value_scale':scale}
    model,output=run(loop,original,[('curve_fitting',arguments)])
    receipts=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='curve_fitting']
    assert len(receipts)==1,output
    rid=receipts[0]['id']
    from data_agent.agent.publication.facts import load_receipt_result
    result=load_receipt_result(session_id=loop.session_id,receipt_id=rid)[2]
    assert [p['y'] for p in result['points']]==frame[column].tolist()
    assert [m['content'] for m in loop.messages if m['role']=='user']==[original]
    assert len(model.audit_requests)==1
    return loop, cfg, rid


@pytest.mark.parametrize('declaration,scale,unit', [
    ('retention是小数比例', 'fraction', 'proportion'),
    ('Retention uses decimal fractions, including zero', 'fraction', 'proportion'),
    ('orders.retention is percentage points', 'percentage_points', 'percent'),
    ('orders.retention是小数比例', 'fraction', 'proportion'),
    ('retention为百分数原值', 'percentage_points', 'percent'),
])
def test_explicit_canonical_scale_resolves_original_owner_without_extra_reply(engine, declaration, scale, unit):
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.confirmation.models import ConfirmationRequest
    from data_agent.agent.request_requirements import resolve_confirmation
    from data_agent.session.history import load_canonical_history
    loop, cfg, rid = declared_input(engine, declaration, scale=scale)
    loaded = ConfirmationStore(cfg.sessions_resolved, loop.session_id).read_only()
    record, = loaded.records.values()
    assert record.status.value == 'resolved' and record.suspension_id == ''
    assert record.response == scale and record.response_id.startswith('canonical_declaration:')
    proof = record.resolution_params['source_declaration']
    assert proof['text'] == declaration and proof['dataset'] == 'orders' and proof['column'] == 'retention'
    history = load_canonical_history(loop.session_id)
    fresh = loop.context.workspace._publication_measurement_candidate(session_id=loop.session_id,
        turn_id=record.turn_id, canonical_history=history, **record.resolution_params['measurement_mapping'])
    assert fresh is not None, (record.resolution_params, loop.context.analysis_state.answer_requirements)
    assert resolve_confirmation(ConfirmationRequest.from_candidate(fresh))['response'] == scale
    original_files = {p: p.read_bytes() for p in (cfg.sessions_resolved / loop.session_id / 'confirmations').iterdir() if p.is_file()}
    host = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict()
    points, = [c for c in host['claims'] if c['basis_refs'][0]['receipt_id'] == rid
               and c['basis_refs'][0]['result_path'] == ['points']]
    assert points['value'][-1]['y']==.1 and points['target']['curve_scale_binding']['unit']==unit
    leaf,=[c for c in host['claims'] if c['basis_refs'][0]['receipt_id']==rid
           and c['basis_refs'][0]['result_path']==['points',6,'y']]
    assert leaf['unit']==unit and leaf['value']==.1
    assert points['unit'] is None  # The mixed table's x/count/weight fields acquire no y unit.
    assert points['target']['curve_scale_binding']['confirmations'][0]['confirmation_id'] == record.confirmation_id
    assert all(p.read_bytes() == raw for p, raw in original_files.items()), 'Proof reads must not create decisions.'
    if scale=='fraction':
        from data_agent.agent.publication.service import PublicationService
        from tests.test_trusted_publication_pipeline import accept_all
        payload=json.loads(draft(_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)))
        snapshot=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
        payload['sections'][0]['parts'].append(_d7_percent_part(snapshot,points))
        answer=compose_component(PublicationService(snapshot,auditor=accept_all),sections=payload['sections']).as_dict()
        assert 'D7 为 10%，这是已核原观测。' in answer['body']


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
    loop, cfg, rid = declared_input(engine, declaration, column=column)
    assert not ConfirmationStore(cfg.sessions_resolved, loop.session_id).read_only().records
    snapshot = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
    points, = [c for c in snapshot.as_dict()['claims'] if c['basis_refs'][0]['receipt_id'] == rid
               and c['basis_refs'][0]['result_path'] == ['points']]
    assert points['unit'] is None and points['target']['curve_display']['source_unit_verified'] is False
    payload = json.loads(draft(snapshot))
    from data_agent.agent.publication.contracts import ContractError
    payload['sections'][0]['parts'].append(_d7_percent_part(snapshot,points))
    submitted=deepcopy(payload['sections'][0]['parts'][-1])
    answer=compose_component(PublicationService(snapshot, auditor=accept_all),sections=payload['sections']).as_dict()
    assert any(issue['code']=='answer_reference_unit' and issue.get('submitted_part')==submitted
               for issue in answer['issues']),answer['issues']
    assert 'D7 为 10%，这是已核原观测。' not in answer['body']
    assert answer['source_snapshot']==snapshot.as_dict()


@pytest.mark.parametrize('fault', ['response', 'dataset', 'column', 'version', 'source_sha'])
def test_forged_declaration_candidate_cannot_create_or_change_an_owner(engine, fault):
    from dataclasses import replace
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.confirmation.models import ConfirmationAnswerError
    from data_agent.session.history import load_canonical_history
    loop, cfg, _ = declared_input(engine, 'retention是小数比例')
    record, = ConfirmationStore(cfg.sessions_resolved, loop.session_id).read_only().records.values()
    candidate = loop.context.workspace._publication_measurement_candidate(session_id=loop.session_id,
        turn_id=record.turn_id, canonical_history=load_canonical_history(loop.session_id),
        **record.resolution_params['measurement_mapping'])
    assert candidate is not None
    parameters = deepcopy(dict(candidate.resolution_params))
    if fault == 'response':parameters['source_declaration']['response'] = 'percentage_points'
    elif fault in {'dataset', 'column'}:parameters['measurement_mapping'][fault] = 'other'
    elif fault == 'version':parameters['source_declaration']['data_identity']['version_id'] = 'foreign_version'
    else:parameters['source_declaration']['source_sha256'] = 'sha256:' + '0' * 64
    files = {p: p.read_bytes() for p in (cfg.sessions_resolved / loop.session_id / 'confirmations').iterdir() if p.is_file()}
    with pytest.raises(ConfirmationAnswerError):
        confirmation_runtime.confirmation_service(loop).bind_source_declaration(replace(candidate, resolution_params=parameters))
    assert all(p.read_bytes() == raw for p, raw in files.items())


@pytest.mark.parametrize('fault', ['source_version', 'canonical_text'])
def test_declaration_read_rechecks_actual_source_and_exact_canonical_text(engine, fault):
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.publication.native import _confirmed_curve_scale
    from data_agent.session.history import load_canonical_history
    loop, cfg, rid = declared_input(engine, 'retention是小数比例')
    record, = ConfirmationStore(cfg.sessions_resolved, loop.session_id).read_only().records.values()
    before = {p: p.read_bytes() for p in (cfg.sessions_resolved / loop.session_id / 'confirmations').iterdir() if p.is_file()}
    if fault == 'source_version':
        loop.prepare_for_bound_upload()
        frame = loop.context.workspace.get('orders').copy()
        frame.loc[0, 'retention'] = .56
        loop.context.workspace.add('orders', frame)
        assert loop.context.workspace.get('orders')['retention'].iloc[-1] == .1
        loop.context.workspace.persist_dataset(loop.session_id, 'orders')
        loop.context.workspace.save_meta(loop.session_id)
    else:
        source = next(m for m in loop.messages if m.get('request_id') == record.resolution_params['measurement_mapping']['source_message_ref'])
        assert 'retention是小数比例' in source['content']
        source['content'] = source['content'].replace('retention是小数比例', 'retention是百分数原值')
        loop._auto_save()
    candidate = loop.context.workspace._publication_measurement_candidate(session_id=loop.session_id,
        turn_id=record.turn_id, canonical_history=load_canonical_history(loop.session_id),
        **record.resolution_params['measurement_mapping'])
    assert candidate is None
    receipt = next(r for r in loop.context.analysis_state.tool_receipts if r['id'] == rid)
    assert _confirmed_curve_scale(loop.context, receipt) is None
    assert all(p.read_bytes() == raw for p, raw in before.items())


def test_same_valued_other_source_cannot_inherit_a_qualified_declaration(engine):
    from tests.test_native_business_contracts import seed, PublicModel
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.confirmation.store import ConfirmationStore
    loop, cfg = engine
    frame = pd.DataFrame({'day': range(1, 8), 'retention': [.55, .42, .31, .24, .18, .13, .1]})
    for name in ['orders', 'other_orders']:
        loop.context.workspace.add(name, frame.copy())
        loop.context.workspace.persist_dataset(loop.session_id, name)
    loop.context.workspace.save_meta(loop.session_id);seed(loop)
    from data_agent.tools.data_io import _record_trust_workflow
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='other_orders',
        df=frame,applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    model = PublicModel([('curve_fitting', {'name': name, 'x_col': 'day', 'y_col': 'retention', 'zero_values': 'keep'})
                         for name in ['orders', 'other_orders']])
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop,original='请分析orders和other_orders；orders.retention是小数比例；分别保留两源的实际原值与来源。')
    loop.run_turn_structured('请分析orders和other_orders；orders.retention是小数比例；分别保留两源的实际原值与来源。')
    receipts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'curve_fitting']
    assert len(receipts) == 2
    leaves = {r['arguments']['name']: next(c for c in resolve_native_products(session_id=loop.session_id,
        receipt_id=r['id'])[0] if c['basis_refs'][0]['result_path'] == ['points', 6, 'y']) for r in receipts}
    assert leaves['orders']['value'] == leaves['other_orders']['value'] == .1
    assert leaves['orders']['unit'] == 'proportion' and leaves['other_orders']['unit'] is None
    record, = ConfirmationStore(cfg.sessions_resolved, loop.session_id).read_only().records.values()
    assert record.resolution_params['measurement_mapping']['dataset'] == 'orders'


def test_existing_reverse_confirmation_is_not_overridden_by_a_declaration(engine):
    from tests.test_native_business_contracts import seed, PublicModel
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.contracts import ContractError
    loop, cfg = engine
    loop.context.workspace.add('orders', pd.DataFrame({'day': range(1, 8), 'retention': [.55, .42, .31, .24, .18, .13, .1]}))
    loop.context.workspace.persist_dataset(loop.session_id, 'orders');seed(loop)
    model = PublicModel([
        ('ask_user_question', {'question': '请确认原字段尺度', 'measurement_mapping': {
            'exact_span': 'retention是小数比例', 'dataset': 'orders', 'column': 'retention',
            'x_column': 'day', 'x_start': 1, 'x_end': 7}}),
        ('curve_fitting', {'name': 'orders', 'x_col': 'day', 'y_col': 'retention', 'zero_values': 'keep'})])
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
    model.actions=[('curve_fitting',{'name':'orders','x_col':'day','y_col':'retention','zero_values':'keep'})]
    loop.resume_turn(active.confirmation_id, 'percentage_points', expected_version=active.version,
                     idempotency_key='actual_reverse_choice')
    receipt, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'curve_fitting']
    assert len(model.authorization_requests)==1
    with pytest.raises(ContractError) as rejected:
        resolve_native_products(session_id=loop.session_id, receipt_id=receipt['id'])
    assert rejected.value.code == 'unit_scope_conflict'
    record, = ConfirmationStore(cfg.sessions_resolved, loop.session_id).read_only().records.values()
    assert record.response == 'percentage_points' and 'source_declaration' not in record.resolution_params
