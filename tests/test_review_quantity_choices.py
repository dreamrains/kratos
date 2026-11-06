"""Quantity choices retain source ambiguity and the original compiler boundary."""
from copy import deepcopy

import pytest

from data_agent.agent.publication.answer_references import part_reference_catalog
from data_agent.agent.publication.contracts import ContractError, digest, encode
from data_agent.agent.publication.historical_review_contract import require_quantity_bindings
from data_agent.agent.publication.review_quantities import (
    normalize_quantity_choices, quantity_choice_schema, quantity_offer,
)


def context(text):
    # The seven values are the unchanged original M02 observations.
    claim = {'id': 'curve', 'label': '原七点', 'value': [
        {'x': index + 1, 'y': value} for index, value in enumerate([.55, .42, .31, .24, .18, .13, .10])],
        'unit': None, 'scope': {'dataset': 'M02-retention', 'population': 'same seven', 'time_scope': 'D1-D7'},
        'limitations': [], 'target': {'tool': 'curve_fitting', 'business_product': {'kind': 'series'}}}
    requirement = {'id': 'r', 'source_turn': 'msg', 'source_request': '计算D1至D7；D30可以未知。M02-retention.csv',
                   'claim_ids': ['curve'], 'context_claim_ids': ['curve']}
    request = {'claims': [claim], 'requirements': [requirement]}
    part = {'kind': 'text', 'part_id': 'p', 'purpose': 'interpretation', 'text': text,
            'claim_refs': ['curve'], 'requirement_ids': ['r']}
    return request, part


def ref(catalog, claim_id, path, kind='quantity'):
    return next(key for key, row in catalog.items()
                if row['kind'] == kind and row.get('claim_id') == claim_id and row.get('path') == path)


def ratio_run(request, part):
    catalog = part_reference_catalog(request, part)
    return {'expression': {'op': 'ratio', 'inputs': [{'ref': ref(catalog, 'curve', [6, 'y'])}, {'ref': ref(catalog, 'curve', [0, 'y'])}]}}


def test_original_ratio_choice_is_explicit_and_rechecked_by_quantity_owner():
    request, part = context('D7/D1约为18.2%。')
    offer = quantity_offer(request, part)
    atom, = offer['atoms']
    candidate, = [key for key, row in offer['candidates'].items() if row.get('run') == ratio_run(request, part)]
    assert atom['literal'] == '18.2%' and offer['deferred_tokens'] == []
    assert set(offer) == {'atoms', 'candidates', 'deferred_tokens'}
    assert all(set(row) in ({'token', 'run'}, {'token', 'rule'}) for row in offer['candidates'].values())
    normalized = normalize_quantity_choices(request, part, {atom['id']: {'candidate': candidate}})
    proofs = require_quantity_bindings(request, part, normalized)
    assert len(proofs) == 1
    assert proofs[0]['binding']['proof']['exact_result'].startswith('18.1818')
    assert proofs[0]['binding']['literal'] == '18.2%'
    # Selection can be partial before original parent-to-child translation.
    assert normalize_quantity_choices(request, part, {}) == []
    with pytest.raises(ContractError, match='剩余数量'):
        require_quantity_bindings(request, part, [])


def test_equal_values_from_distinct_sources_remain_distinct_unselected_candidates():
    request, part = context('原值0.55。')
    for cid in ('first', 'second'):
        request['claims'].append({'id': cid, 'label': cid, 'value': .55, 'unit': None, 'scope': {'dataset': cid},
                                  'target': {'tool': 'describe_dataset'}})
        request['requirements'][0]['context_claim_ids'].append(cid)
        part['claim_refs'].append(cid)
    catalog = part_reference_catalog(request, part)
    offer = quantity_offer(request, part)
    found = {row['run']['ref']: key for key, row in offer['candidates'].items()
             if 'run' in row and 'ref' in row['run']}
    assert ref(catalog, 'first', []) in found and ref(catalog, 'second', []) in found
    assert found[ref(catalog, 'first', [])] != found[ref(catalog, 'second', [])]
    assert quantity_offer(dict(request, claims=list(reversed(request['claims']))), part) == offer


def test_original_rounded_parameter_and_scientific_notation_get_exact_precision_choices():
    request, part = context('参数−0.2858；SSE=8.5e-05。')
    request['claims'].append({'id': 'fit', 'label': '拟合参数', 'value': {'b': -.28583215, 'sse': .0000851166},
                              'unit': None, 'scope': {'dataset': 'M02-retention'},
                              'target': {'tool': 'curve_fitting', 'business_product': {'kind': 'fit'}}})
    request['requirements'][0]['context_claim_ids'].append('fit')
    part['claim_refs'].append('fit')
    offer = quantity_offer(request, part)
    catalog = part_reference_catalog(request, part)
    selections = {}
    for atom, path in zip(offer['atoms'], [['b'], ['sse']]):
        run = {'ref': ref(catalog, 'fit', path)}
        key, = [key for key, row in offer['candidates'].items() if row.get('run') == run]
        selections[atom['id']] = {'candidate': key}
    proofs = require_quantity_bindings(request, part, normalize_quantity_choices(request, part, selections))
    assert [proof['literal'] for proof in proofs] == ['−0.2858', '8.5e-05']


def test_unknown_percent_scale_and_exp_derived_claim_are_not_guessed():
    request, part = context('55%。')
    offer = quantity_offer(request, part)
    assert [atom['literal'] for atom in offer['atoms']] == ['55%']
    assert not offer['candidates'] and not offer['deferred_tokens']
    catalog = part_reference_catalog(request, part)
    invalid = {'expression': {'op': 'percentage_display', 'inputs': [{'ref': ref(catalog, 'curve', [0, 'y'])}]}}
    with pytest.raises(ContractError, match='尺度'):
        normalize_quantity_choices(request, part, {offer['atoms'][0]['id']: {'run': invalid}})
    invalid['expression']['op'] = 'exp'
    with pytest.raises(ContractError):
        normalize_quantity_choices(request, part, {offer['atoms'][0]['id']: {'run': invalid}})


def test_hypothesis_remains_explicit_and_bound_to_exact_unchanged_text():
    request, part = context('若按比例解释，55%。')
    offer = quantity_offer(request, part)
    assert not offer['candidates']
    atom, = offer['atoms']
    catalog = part_reference_catalog(request, part)
    run = {'expression': {'op': 'percentage_display', 'inputs': [{'ref': ref(catalog, 'curve', [0, 'y'])}]},
           'asserted_as': 'hypothetical',
           'scale_binding': 'assume_fraction', 'assumption': '若按比例解释'}
    normalized = normalize_quantity_choices(request, part, {atom['id']: {'run': run}})
    proof, = require_quantity_bindings(request, part, normalized)
    assert proof['binding']['proof']['authority'] == 'hypothetical_only'
    run['assumption'] = '若原文件已经证明比例'
    with pytest.raises(ContractError, match='假设'):
        normalize_quantity_choices(request, part, {atom['id']: {'run': run}})


@pytest.mark.parametrize('limit_name', ['MAX_SEARCH_STEPS_PER_ATOM', 'MAX_MATCHES_PER_ATOM'])
def test_budget_exhaustion_defers_entire_atom_without_losing_explicit_run(monkeypatch, limit_name):
    from data_agent.agent.publication import review_quantities
    request, part = context('18.2%。')
    monkeypatch.setattr(review_quantities, limit_name, 0)
    offer = quantity_offer(request, part)
    atom, = offer['atoms']
    assert offer['deferred_tokens'] == [atom['id']] and offer['candidates'] == {}
    part['_quantity_offer'] = offer
    normalized = normalize_quantity_choices(request, part, {atom['id']: {'run': ratio_run(request, part)}})
    assert len(require_quantity_bindings(request, part, normalized)) == 1


def test_candidate_cannot_move_to_another_token_or_survive_a_source_change():
    request, part = context('18.2%；0.13。')
    offer = quantity_offer(request, part)
    atom, other = offer['atoms']
    candidate = next(key for key, row in offer['candidates'].items() if row['token'] == atom['id'])
    with pytest.raises(ContractError):
        normalize_quantity_choices(request, part, {other['id']: {'candidate': candidate}})
    with pytest.raises(ContractError):
        normalize_quantity_choices(request, part, {'n999': {'candidate': candidate}})
    part['_quantity_offer'] = offer
    request['claims'][0]['value'][6]['y'] = .11
    with pytest.raises(ContractError):
        normalize_quantity_choices(request, part, {atom['id']: {'candidate': candidate}})


@pytest.mark.parametrize('literal', ['0.05', '5%'])
def test_rule_candidate_retains_exact_rule_id_and_never_claims_measurement_authority(literal):
    request, part = context('阈值' + literal + '。')
    text = '- 显著性阈值: 0.05'
    layers = [{'scope': 'global', 'source': 'project_rules', 'text': text, 'sha256': digest(text)}]
    request['rule_context'] = {'prompt': '<project_rules>\n' + text + '\n</project_rules>', 'layers': layers,
                               'sha256': digest(encode(layers))}
    offer = quantity_offer(request, part)
    atom, = offer['atoms']
    key, = [key for key, row in offer['candidates'].items() if row.get('rule') == 'project_alpha']
    normalized = normalize_quantity_choices(request, part, {atom['id']: {'candidate': key}})
    assert normalized == [{'token': atom['id'], 'rule': 'project_alpha'}]
    proof, = require_quantity_bindings(request, part, normalized)
    assert proof['role'] == 'rule' and proof['binding']['authority'] == 'project_statistical_convention_only'


def test_request_local_offer_is_reused_without_search_and_schema_keeps_rejection_possible(monkeypatch):
    from data_agent.agent.publication import review_quantities
    request, part = context('18.2%。')
    part['_quantity_offer'] = quantity_offer(request, part)
    frozen = deepcopy(part['_quantity_offer'])
    def forbidden(*args, **kwargs):
        raise AssertionError('request-local offer must not repeat candidate search')
    monkeypatch.setattr(review_quantities, '_atom_candidates', forbidden)
    assert quantity_offer(request, part) == frozen
    schema = quantity_choice_schema(request, part)
    assert not schema.get('required') and schema['additionalProperties'] is False
    assert normalize_quantity_choices(request, part, {}) == []
    assert part['_quantity_offer'] == frozen


def test_large_exact_original_value_is_not_lost_to_rounding_context():
    value = 10 ** 60
    request, part = context('原数' + str(value) + '。')
    request['claims'].append({'id': 'large', 'label': '完整原数', 'value': value, 'unit': None,
                              'scope': {'dataset': 'original'}, 'target': {'tool': 'describe_dataset'}})
    request['requirements'][0]['context_claim_ids'].append('large')
    part['claim_refs'].append('large')
    catalog = part_reference_catalog(request, part)
    offer = quantity_offer(request, part)
    atom, = offer['atoms']
    key, = [key for key, row in offer['candidates'].items() if row.get('run') == {'ref': ref(catalog, 'large', [])}]
    proof, = require_quantity_bindings(request, part,
        normalize_quantity_choices(request, part, {atom['id']: {'candidate': key}}))
    assert proof['binding']['proof']['value'] == value


def test_full_original_log_formula_retains_signed_parameter_identity():
    request, part = context('对数族 y=0.56522−0.23771·ln(x)。')
    request['claims'].append({'id': 'fit', 'label': '对数族原参数',
        'value': {'a': .56522015, 'b': -.23771293}, 'unit': None, 'scope': {'dataset': 'M02-retention'},
        'target': {'tool': 'curve_fitting', 'business_product': {'kind': 'fit'}}})
    request['requirements'][0]['context_claim_ids'].append('fit')
    part['claim_refs'].append('fit')
    catalog = part_reference_catalog(request, part)
    offer = quantity_offer(request, part)
    assert [atom['literal'] for atom in offer['atoms']] == ['0.56522', '0.23771']
    choices = {}
    for atom, key in zip(offer['atoms'], ['a', 'b']):
        run = ({'ref': ref(catalog, 'fit', [key])} if key == 'a' else
               {'expression': {'op': 'negate', 'inputs': [{'ref': ref(catalog, 'fit', ['b'])}]}})
        cid, = [cid for cid, row in offer['candidates'].items() if row.get('run') == run]
        choices[atom['id']] = {'candidate': cid}
    proofs = require_quantity_bindings(request, part, normalize_quantity_choices(request, part, choices))
    assert proofs[1]['binding']['proof']['bindings'][0]['value'] == -.23771293
    assert proofs[1]['binding']['proof']['expression']['op'] == 'negate'
    for proof in proofs:
        span = proof['source']
        assert part['text'][span['start']:span['end']] == proof['literal']


def test_spaced_percentage_points_bind_complete_unit_and_keep_hypothesis():
    request, part = context('若按比例解释，D1到D7变化为−45 个百分点。')
    offer = quantity_offer(request, part)
    atom, = offer['atoms']
    assert atom['literal'] == '−45 个百分点' and atom['unit'] == 'percentage_points'
    assert not offer['candidates']  # The source unit remains unknown.
    catalog = part_reference_catalog(request, part)
    run = {'expression': {'op': 'percentage_point_change',
                          'inputs': [{'ref': ref(catalog, 'curve', [0, 'y'])}, {'ref': ref(catalog, 'curve', [6, 'y'])}]},
           'asserted_as': 'hypothetical',
           'scale_binding': 'assume_fraction', 'assumption': '若按比例解释'}
    proof, = require_quantity_bindings(request, part,
        normalize_quantity_choices(request, part, {atom['id']: {'run': run}}))
    assert proof['binding']['literal'] == '−45 个百分点'
    assert proof['binding']['proof']['authority'] == 'hypothetical_only'
    assert proof['binding']['proof']['actual_scale_verified'] is False


def test_inline_enumeration_does_not_exempt_parenthesized_unbacked_measurement():
    from data_agent.agent.publication.answer_references import literal_roles
    request, part = context('理由：(1) 已读取原值；(2) 未验证外推。实测：(40)；无据值999。')
    roles = literal_roles(request, part)
    assert [role['literal'] for role in roles if role['kind'] == 'list_marker'] == ['1', '2']
    offer = quantity_offer(request, part)
    assert [atom['literal'] for atom in offer['atoms']] == ['40', '999']
    assert not offer['candidates']


def test_noncurve_text_can_select_original_quantity_without_forcing_unrelated_prose_numbers():
    claim = {'id': 'total', 'label': '原合计', 'value': 120, 'unit': None,
             'scope': {'dataset': 'M01-sales'}, 'target': {'tool': 'describe_dataset'}}
    requirement = {'id': 'r', 'source_turn': 'msg', 'source_request': '解释原合计。',
                   'claim_ids': [], 'context_claim_ids': ['total']}
    request = {'claims': [claim], 'requirements': [requirement]}
    part = {'kind': 'text', 'part_id': 'p', 'purpose': 'interpretation', 'text': '原合计120。另一个数40尚无依据。',
            'claim_refs': ['total'], 'requirement_ids': ['r']}
    offer = quantity_offer(request, part)
    assert [row['literal'] for row in offer['atoms']] == ['120', '40']
    catalog = part_reference_catalog(request, part)
    chosen, = [key for key, row in offer['candidates'].items() if row.get('run') == {'ref': ref(catalog, 'total', [])}]
    normalized = normalize_quantity_choices(request, part, {offer['atoms'][0]['id']: {'candidate': chosen}})
    proof, = require_quantity_bindings(request, part, normalized)
    assert proof['binding']['proof']['value'] == 120
    # Optional binding adds only the selected original value's authority. The
    # unbound ordinary sentence still belongs to the separate semantic review.
    assert require_quantity_bindings(request, part, []) == []
