"""Source roles remain separate from product selection and completion."""
from copy import deepcopy

import pytest

from data_agent.agent.publication.answer_references import build_reference_catalog, compile_runs
from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA, reference_slots
from data_agent.agent.publication.historical_audit import require_professional_checks
from data_agent.agent.publication.contracts import ContractError, digest
from tests.support.review_contract_author import selected_reference
from data_agent.agent.publication.historical_review_contract import require_quantity_bindings
from data_agent.agent.publication.review_sources import mechanical_source_refs
from data_agent.agent.publication.historical_audit import semantic_source_catalog, semantic_source_schema, select_semantic_sources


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
    part = {'part_id': 'p', 'kind': 'text', 'text': text, 'requirement_ids': ['r'],
            'claim_refs': ['owned'], 'support_refs': ['p', 'other_text', 'artifact', 'effect']}
    return {'schema': AUDIT_REQUEST_SCHEMA, 'claims': claims, 'requirements': requirements,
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
    catalog = semantic_source_catalog(q, q['parts'][0])
    assert {row['ref'] for row in catalog.values()} == {'r', 'owned'}
    assert all(reference_slots(q)[key] == item['ref'] for key, item in catalog.items())
    changed = deepcopy(q)
    changed['claims'].reverse()
    changed['requirements'].reverse()
    assert semantic_source_catalog(changed, changed['parts'][0]) == catalog
    changed['claims'] = [claim for claim in changed['claims'] if claim['id'] == 'owned']
    assert semantic_source_catalog(changed, changed['parts'][0]) == catalog
    schema = semantic_source_schema(q, q['parts'][0])
    assert schema['uniqueItems'] is True and set(schema['items']['enum']) == set(catalog)


def test_explicit_empty_semantic_selection_never_selects_scope_or_reason_defaults():
    q = request()
    assert select_semantic_sources(q, q['parts'][0], []) == []
    key = next(k for k, v in semantic_source_catalog(q, q['parts'][0]).items() if v['ref'] == 'owned')
    assert select_semantic_sources(q, q['parts'][0], [key]) == ['owned']


@pytest.mark.parametrize('selection', [['p'], ['artifact'], ['effect'], ['e999'], [True], {'s_0': True}, None])
def test_semantic_selection_rejects_other_namespaces_and_wrong_shapes(selection):
    q = request()
    with pytest.raises(ContractError, match='来源'):
        select_semantic_sources(q, q['parts'][0], selection)


def test_duplicate_or_other_part_semantic_handle_is_not_silently_filtered():
    q = request()
    key = next(iter(semantic_source_catalog(q, q['parts'][0])))
    with pytest.raises(ContractError):
        select_semantic_sources(q, q['parts'][0], [key, key])
    other = dict(q['parts'][0], part_id='other_text', requirement_ids=['elsewhere'], claim_refs=['other'])
    q['parts'].append(other)
    foreign = next(k for k, v in semantic_source_catalog(q, other).items() if v['ref'] == 'other')
    with pytest.raises(ContractError):
        select_semantic_sources(q, q['parts'][0], [foreign])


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
    check = {'source': {'start': 0, 'end': len(part['text'])}, 'kind': 'action_threshold',
        'quantity': {'token': 'n0'},
        'basis': {'kind': 'current_product', 'quantity_ref': selected_reference(q, part, 'owned', [])},
        'asserted_as': 'applicable_rule',
        'rule_origin': {'kind': 'user_rule', 'requirement_ref': alias(q, 'r'), 'quantity': {'token': 'n0'}, 'source': {'start': 0, 'end': len(part['text'])}}}
    proofs = require_professional_checks(q, part, [check], 'accept')
    assert mechanical_source_refs(q, part, proofs, []) == {'claims': ['owned'], 'requirements': ['r'], 'rules': []}
    broken = deepcopy(proofs)
    broken[0].pop('rule_origin')
    with pytest.raises(ContractError):
        mechanical_source_refs(q, part, broken, [])


def test_rules_keep_the_actual_selected_key_instead_of_matching_same_numbers():
    q = request('方法要求2组。')
    q['claims'][0]['target']['tool'] = 'curve_fitting'
    proofs = require_quantity_bindings(q, q['parts'][0], [{'token': 'n0', 'rule': 'comparison_multiple_groups'}])
    assert mechanical_source_refs(q, q['parts'][0], proofs, []) == {
        'claims': [], 'requirements': [], 'rules': ['comparison_multiple_groups']}
    proofs[0].pop('rule_id')
    with pytest.raises(ContractError):
        mechanical_source_refs(q, q['parts'][0], proofs, [])


def test_examples_labels_and_failed_checks_never_become_fact_sources():
    q = request('例如7条，仅为示例。')
    part = q['parts'][0]
    check = {'source': {'start': 0, 'end': len(part['text'])}, 'kind': 'action_threshold',
        'quantity': {'token': 'n0'},
        'basis': {'kind': 'explicit_example', 'label': {'start': 0, 'end': len(part['text'])}},
        'asserted_as': 'illustration'}
    proofs = require_professional_checks(q, part, [check], 'accept')
    missing_rule = deepcopy(check)
    missing_rule.update(asserted_as='applicable_rule', basis={
        'kind': 'current_product',
        'quantity_ref': selected_reference(q, part, 'owned', [])})
    unassessed = require_professional_checks(q, part, [missing_rule], 'reject')
    assert unassessed[0]['status'] == 'unassessed'
    assert unassessed[0]['binding']['claim_id'] == 'owned'
    invalid_example = dict(deepcopy(check), asserted_as='applicable_rule')
    invalid = require_professional_checks(q, part, [invalid_example], 'reject')
    assert invalid[0]['status'] == 'invalid'
    proofs += unassessed + invalid
    proofs += [{'kind': 'action_threshold', 'status': 'unassessed',
                'binding': {'claim_id': 'owned'}},
               {'kind': 'coordinate_label', 'status': 'literal_bound', 'proof': {'claim_id': 'owned'}}]
    assert mechanical_source_refs(q, part, proofs, []) == {'claims': [], 'requirements': [], 'rules': []}
    # The current owner ignores unassessed evidence; it does not revive a
    # model-authored verdict when the old duplicate field is supplied.
    retired = deepcopy(proofs)
    retired[-2]['review_verdict'] = 'unassessed'
    with pytest.raises(ContractError) as error:
        mechanical_source_refs(q, part, retired, [])
    assert error.value.code == 'audit_source'
