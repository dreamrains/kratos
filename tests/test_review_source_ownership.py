"""Source roles remain separate from product selection and completion."""
from copy import deepcopy

import pytest

from data_agent.agent.publication.answer_references import build_reference_catalog, compile_runs
from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA, reference_slots
from data_agent.agent.publication.contracts import ContractError, digest
from data_agent.agent.publication.review_sources import mechanical_source_refs
from data_agent.agent.publication.answer_references import part_reference_catalog, validate_host_bindings
from data_agent.agent.publication.live_review import scoped_request, review_view
from tests.support.audit_return import bind
from data_agent.agent.publication.audit import review_parts


def request(text='原值与边界。'):
    claims = [
        {'id': 'owned', 'label': '当前计数', 'value': 7, 'unit': 'records',
         'scope': {'dataset': 'current.csv'}, 'target': {'tool': 'count'}},
        {'id': 'other', 'label': '另一范围同值', 'value': 7, 'unit': 'records',
         'scope': {'dataset': 'other.csv'}, 'target': {'tool': 'count'}},
    ]
    requirements = [
        {'id': 'r', 'text': '当前请求', 'source_request': '至少7条才能继续。', 'source_turn': 'msg_r', 'claim_ids': ['owned']},
        {'id': 'elsewhere', 'text': '其他请求', 'source_request': '另一请求。', 'source_turn': 'msg_other', 'claim_ids': ['other']},
    ]
    part = {'part_id': 'p', 'kind': 'text', 'purpose': 'interpretation', 'text': text, 'requirement_ids': ['r'],
            'claim_refs': ['owned'], 'support_refs': ['p', 'other_text', 'artifact', 'effect']}
    return {'schema': AUDIT_REQUEST_SCHEMA, 'snapshot_digest':digest('source'), 'draft_digest':digest(text),
            'claims': claims, 'requirements': requirements,
            'parts': [part], 'answer_context': {'artifacts': [{'id': 'artifact'}], 'effects': [{'id': 'effect'}]}}


def alias(q, identity):
    return next(key for key, value in reference_slots(q).items() if value == identity)


def compiled(q, claim_id='owned'):
    catalog = build_reference_catalog(q['claims'])
    ref = next(key for key, row in catalog.items() if row.get('claim_id') == claim_id and row['kind'] == 'quantity')
    result = compile_runs([{'text': '原值'}, {'ref': ref}, {'text': '。'}], catalog)
    q['parts'][0]['text'] = result['text']
    return result['host_bindings']


def test_semantic_catalog_is_part_scoped_stable_and_excludes_deliveries():
    q = request()
    q['parts'][0]['host_bindings'] = compiled(q)
    active = scoped_request(q)
    assert active['parts'][0]['review_claim_refs'] == ['owned']
    catalog = part_reference_catalog(active, active['parts'][0])
    assert {row['claim_id'] for row in catalog.values() if row['kind']=='quantity'} == {'owned'}
    changed = deepcopy(q)
    changed['claims'].reverse()
    changed['requirements'].reverse()
    assert part_reference_catalog(scoped_request(changed), changed['parts'][0]) == catalog
    changed['claims'] = [claim for claim in changed['claims'] if claim['id'] == 'owned']
    assert part_reference_catalog(scoped_request(changed), changed['parts'][0]) == catalog
    view = review_view(active)
    assert len(view['claims']) == 1 and view['parts']['part_0']['sources'] == ['c0']
    assert not {'semantic_sources','response_contract','reference_catalog'} & view.keys()


def test_explicit_empty_semantic_selection_never_selects_scope_or_reason_defaults():
    q = request()
    assert scoped_request(q)['parts'][0]['review_claim_refs'] == []
    q['parts'][0]['host_bindings'] = compiled(q)
    assert scoped_request(q)['parts'][0]['review_claim_refs'] == ['owned']


def test_authored_coordinate_name_never_grants_observation_or_quantity():
    from data_agent.agent.publication.review_contract import quantity_atoms
    from data_agent.agent.publication.answer_references import compile_runs
    from tests.test_single_review_v8 import request as empty_request
    q=empty_request('标签名称D7。',curve=False,root=True)
    compiled=compile_runs([{'text':'标签名称'},{'coordinate_label':'D7'},{'text':'。'}],{})
    q['parts'][0]['host_bindings']=compiled['host_bindings']
    q['parts'][1]['unsettled_ranges']=[{'source':{'start':0,'end':len(q['parts'][1]['text'])},'kind':'result'}]
    active=scoped_request(q)
    assert quantity_atoms(active,active['parts'][0])==[]
    assert active['parts'][0]['review_claim_refs']==[]
    result,_=review_parts(active,lambda actual:bind(actual,{'command':'submit_review',
        'decisions':{'part_0':{'disposition':'accept'}}}))
    assert result['p']['disposition']=='accept' and result['root']['disposition']!='accept'
    bad=deepcopy(q);bad['parts'][0]['text']+='实际观测为5%。'
    # A new full text identity still cannot create a measurement from a name.
    from data_agent.agent.publication.contracts import digest
    for binding in bad['parts'][0]['host_bindings']:binding['text_sha256']=digest(bad['parts'][0]['text'])
    active=scoped_request(bad)
    assert [atom['literal'] for atom in quantity_atoms(active,active['parts'][0])]==['5%']
    result,_=review_parts(active,lambda actual:bind(actual,{'command':'submit_review',
        'decisions':{'part_0':{'disposition':'accept'}}}))
    assert result['p']['issue']['code']=='audit_numeric_coverage'


def test_source_date_context_keeps_its_owner_without_granting_equal_numbers():
    from data_agent.agent.publication.review_contract import quantity_atoms
    q=request('当前时间范围为2026-09-01至2026-09-12。')
    for claim in q['claims']:
        claim['scope']['time_scope']='2026-09-01/2026-09-12'
    active=scoped_request(q)
    assert active['parts'][0]['review_claim_refs']==['owned']
    view=review_view(active)
    assert len(view['claims'])==1 and view['claims'][0]['dataset']=='current.csv'
    assert view['claims'][0]['range']=='2026-09-01/2026-09-12'
    assert quantity_atoms(active,active['parts'][0])==[]
    part=dict(active['parts'][0],text=active['parts'][0]['text']+'裸值7。')
    assert [atom['literal'] for atom in quantity_atoms(active,part)]==['7']


@pytest.mark.parametrize('selection', [['p'], ['artifact'], ['effect'], ['e999'], [True], {'s_0': True}, None])
def test_semantic_selection_rejects_other_namespaces_and_wrong_shapes(selection):
    q = scoped_request(request())
    # The reviewer can no longer select sources, in any former namespace or
    # shape. A forged field fails at the actual current verdict boundary.
    result, status = review_parts(q, lambda actual: bind(actual, {'command':'submit_review',
        'decisions':{'part_0':{'disposition':'accept','semantic_sources':selection}}}))
    assert status != 'reviewed' and result['p']['disposition']=='unassessed'


def test_duplicate_or_other_part_semantic_handle_is_not_silently_filtered():
    q = request()
    bindings = compiled(q)
    q['parts'][0]['host_bindings'] = bindings + deepcopy(bindings)
    with pytest.raises(ContractError): validate_host_bindings(q, q['parts'][0])
    other = dict(q['parts'][0], part_id='other_text', requirement_ids=['elsewhere'], claim_refs=['other'])
    q['parts'].append(other)
    q['parts'][0]['host_bindings'] = compiled(q, 'other')
    with pytest.raises(ContractError): validate_host_bindings(q, q['parts'][0])


def test_mechanical_projection_uses_validated_binding_without_reexecuting_compiler(monkeypatch):
    q = request()
    bindings = compiled(q)
    import data_agent.agent.publication.answer_references as compiler

    def forbidden(*args, **kwargs):
        raise AssertionError('Source projection must not run compilation again.')

    monkeypatch.setattr(compiler, 'compile_runs', forbidden)
    monkeypatch.setattr(compiler, 'validate_host_bindings', forbidden)
    wrapper = {'kind': 'numeric_literal', 'role': 'quantity', 'status': 'literal_bound', 'binding': bindings[0]}
    assert mechanical_source_refs(q, q['parts'][0], [wrapper], bindings) == {
        'claims': ['owned'], 'requirements': [], 'rules': []}


@pytest.mark.parametrize('fault', ['foreign', 'value', 'scope', 'span', 'hash'])
def test_canonical_proof_cannot_be_borrowed_across_current_identity_or_part(fault):
    q = request()
    bindings = compiled(q, 'other' if fault == 'foreign' else 'owned')
    if fault == 'value':
        q['claims'][0]['value'] = 8
    elif fault == 'scope':
        bindings[0]['proof']['scope']['dataset'] = 'other.csv'
    elif fault == 'span':
        bindings[0]['source']['start'] = 0
    elif fault == 'hash':
        bindings[0]['proof']['claim_sha256'] = digest('foreign')
    with pytest.raises(ContractError):
        mechanical_source_refs(q, q['parts'][0], [], bindings)


def test_hypothetical_expression_has_real_input_sources_but_no_delivery_grant():
    q = request()
    q['claims'][0] = {'id': 'owned', 'label': '原观测', 'value': [{'x': 1, 'y': .55}], 'unit': None,
        'scope': {'dataset': 'current.csv'}, 'target': {'tool': 'curve_fitting', 'business_product': {'kind': 'series'}}}
    catalog = build_reference_catalog(q['claims'])
    ref = next(k for k, v in catalog.items() if v.get('claim_id') == 'owned' and v['kind'] == 'quantity')
    result = compile_runs([{'text': '假设原值为比例，则'},
        {'expression': {'op': 'percentage_display', 'inputs': [{'ref': ref}]},
         'display': {'style': 'percent', 'decimals': 0}, 'asserted_as': 'hypothetical',
         'scale_binding': 'assume_fraction', 'assumption': '假设原值为比例'}, {'text': '。'}], catalog)
    q['parts'][0]['text'] = result['text']
    assert result['host_bindings'][0]['proof']['authority'] == 'hypothetical_only'
    assert result['selected_claim_refs'] == []
    assert mechanical_source_refs(q, q['parts'][0], [], result['host_bindings']) == {
        'claims': ['owned'], 'requirements': [], 'rules': []}
    assert q['claims'][0]['unit'] is None


def test_original_threshold_proof_exposes_value_and_rule_origins_separately():
    q = request('至少7条才能继续。')
    part = q['parts'][0]
    catalog = part_reference_catalog(q, part)
    rule, = [key for key, row in catalog.items() if row['kind']=='request_literal']
    value, = [key for key, row in catalog.items() if row['kind']=='quantity']
    result = compile_runs([{'text':'至少'},{'ref':rule},{'text':'条才能继续。原值'},
                           {'ref':value},{'text':'条。'}], catalog)
    part.update(text=result['text'], host_bindings=result['host_bindings'])
    bindings = validate_host_bindings(q, part)
    assert mechanical_source_refs(q, part, [], bindings) == {'claims':['owned'], 'requirements':['r'], 'rules':[]}
    assert bindings[0]['proof']['authority']=='original_user_literal_only_not_result_or_data_unit'
    broken = deepcopy(bindings)
    broken[0]['proof'].pop('source_sha256')
    with pytest.raises(ContractError): mechanical_source_refs(q, part, [], broken)


def test_rules_keep_the_actual_selected_key_instead_of_matching_same_numbers():
    q = request('方法要求2组。')
    q['claims'][0]['target']['tool'] = 'curve_fitting'
    part = q['parts'][0]; catalog = part_reference_catalog(q, part)
    ref = next(key for key, row in catalog.items() if row.get('rule_id')=='comparison_multiple_groups')
    result = compile_runs([{'text':'方法要求'}, {'ref':ref}, {'text':'组。'}], catalog)
    part.update(text=result['text'], host_bindings=result['host_bindings'])
    proofs = validate_host_bindings(q, part)
    assert mechanical_source_refs(q, part, [], proofs) == {
        'claims': [], 'requirements': [], 'rules': ['comparison_multiple_groups']}
    proofs[0]['proof'].pop('rule_id')
    with pytest.raises(ContractError):
        mechanical_source_refs(q, q['parts'][0], [], proofs)


def test_examples_labels_and_failed_checks_never_become_fact_sources():
    q = request('例如7条，仅为示例。')
    part = q['parts'][0]
    result = compile_runs([{'example':{'label':'例如', 'constants':{'count':7}, 'runs':[
        {'text':'例如'},{'constant':'count'},{'text':'条，仅为示例。'}]}}], {})
    assert result['text']==part['text'] and result['claim_refs']==result['selected_claim_refs']==[]
    part['host_bindings']=result['host_bindings']
    bindings = validate_host_bindings(q, part)
    proofs = [{'kind': 'action_threshold', 'status': 'unassessed',
                'binding': {'claim_id': 'owned'}},
               {'kind': 'coordinate_label', 'status': 'literal_bound', 'proof': {'claim_id': 'owned'}}]
    assert mechanical_source_refs(q, part, proofs, bindings) == {'claims': [], 'requirements': [], 'rules': []}
    # The current owner ignores unassessed evidence; it does not revive a
    # model-authored verdict when the old duplicate field is supplied.
    retired = deepcopy(proofs)
    retired[-2]['review_verdict'] = 'unassessed'
    with pytest.raises(ContractError) as error:
        mechanical_source_refs(q, part, retired, [])
    assert error.value.code == 'audit_source'
