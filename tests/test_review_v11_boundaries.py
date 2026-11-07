"""Independent boundaries of the current source/range ownership contract.

v6 migration (P4): range/atom walkers stay witnessed on their owners
(review_contract), the inherited-answer projection on contracts, and the
unbindable-atom guard on the live verdict protocol. The model-side unit
grouping, professional unit_source, coverage-misplacement and
example-proposition channels retired with the old wire; their live
settlement equivalents are owned by the duty-review suites.
"""
from copy import deepcopy

import pytest

from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA
from tests.support.audit_return import review_parts
from data_agent.agent.publication.answer_references import part_reference_catalog
from data_agent.agent.publication.contracts import digest, encode
from data_agent.llm.client import Response, bind_request_frame, bind_request_purpose


def request(text):
    claim = {'id': 'count', 'label': '原记录数', 'value': 7, 'unit': 'records',
             'scope': {'dataset': 'current'}, 'limitations': [],
             'target': {'tool': 'aggregate_data', 'deliverable': True,
                        'business_product': {'kind': 'measurement'}}}
    req = {'id': 'r', 'source_turn': 'user_0', 'source_request': text,
           'claim_ids': ['count'], 'context_claim_ids': ['count']}
    part = {'part_id': 'p', 'kind': 'text', 'purpose': 'interpretation',
            'text': text, 'requirement_ids': ['r'], 'claim_refs': ['count']}
    return {'schema': AUDIT_REQUEST_SCHEMA, 'snapshot_digest': digest('current host fixture'),
            'draft_digest': digest(text), 'requirements': [req], 'claims': [claim], 'parts': [part]}


def scoped(q):
    from data_agent.agent.publication.live_review import scoped_request
    return scoped_request(dict(q, answer_context={'nodes': []}))


@pytest.mark.parametrize('cycle', ['self', 'two_parents'])
def test_cyclic_original_parent_is_a_contract_refusal(cycle):
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.review_contract import part_numeric_atoms
    q = request('原记录数7。')
    first = q['parts'][0]
    second = deepcopy(first)
    second['part_id'] = 'other'
    def origin(parent):
        return {'parent_part_id': parent['part_id'], 'parent_sha256': digest(parent['text']),
                'start': 0, 'end': len(parent['text']), 'unit_sha256': digest(parent['text'])}
    if cycle == 'self':
        first['text_origin'] = origin(first)
    else:
        first['text_origin'] = origin(second)
        second['text_origin'] = origin(first)
        q['parts'].append(second)
    with pytest.raises(ContractError, match='父来源循环') as error:
        part_numeric_atoms(q, first)
    assert error.value.code == 'audit_literal_units'


@pytest.mark.parametrize('typed', [False, True])
def test_complete_current_identifier_with_numeric_suffix_is_not_a_scientific_claim(typed):
    """The atom walker keeps sku1e an identifier, never a numeric claim.

    Live scoping note: a bare dataset-name mention does not describe its
    measurement claim (_describes_claim), so the segment's evidence scope
    drops the claim; the walker-level guarantee is the owner contract here.
    """
    from data_agent.agent.publication.answer_references import compile_runs, literal_roles
    from data_agent.agent.publication.review_contract import quantity_atoms
    q = request('使用的数据集：sku1e')
    q['claims'][0]['scope']['dataset'] = 'sku1e'
    part = q['parts'][0]
    if typed:
        catalog = part_reference_catalog(q, part)
        ref, = [k for k, v in catalog.items() if v['kind'] == 'identifier' and v['text'] == 'sku1e']
        compiled = compile_runs([{'text': '使用的数据集：'}, {'ref': ref, 'display': 'label'}], catalog)
        assert compiled['text'] == part['text']
        part['host_bindings'] = compiled['host_bindings']
        assert [b['kind'] for b in part['host_bindings']] == ['identifier']
    assert quantity_atoms(q, part) == []
    assert any(r['literal'] == 'sku1e' and r['kind'] == 'identifier' for r in literal_roles(q, part))


def test_shared_history_requirement_is_projected_once_without_destroying_host_proof():
    from data_agent.agent.publication.contracts import public_inherited_answer
    q = request('继续阅读旧结果。')
    identity = {'answer_id': 'original', 'content_sha256': digest('原正文'), 'snapshot_digest': digest('原快照')}
    inherited = {'answer_ref': identity, 'reply_id': 'original_reply', 'business_requirement_id': 'business',
        'requirement_id': 'old', 'source_turn': 'old_user', 'source_snapshot_digest': identity['snapshot_digest'],
        'outcome': {'requirement_id': 'old', 'source_turn': 'old_user', 'status': 'answered', 'reason': ''},
        'support': [{'obligation_checks': [{'source': {'start': 0, 'end': 3}, 'kind': 'result',
            'outcome': 'satisfied', 'reason': '原实际审核。'}]}], 'products': [{'host_proof': 'retained'}]}
    baseline = {'answer_id': 'original', 'body': '原正文', 'requirements': [
        {'id': 'old', 'text': '原问题', 'inherited_answer': inherited}]}
    q['requirements'][0]['business_answer_baselines'] = [deepcopy(baseline)]
    q['answer_context'] = {'business_history': [deepcopy(baseline)]}
    original = deepcopy(q)
    # The public projection keeps identity/outcome/obligations, never the
    # private support/products/receipt proofs, and is idempotent per object.
    first = public_inherited_answer(deepcopy(inherited))
    second = public_inherited_answer(deepcopy(inherited))
    assert first == second and first['answer_id'] == 'original'
    assert 'answer_ref' not in first and 'products' not in first and 'support' not in first
    assert first['outcome'] == inherited['outcome']
    assert q == original and q['requirements'][0]['business_answer_baselines'][0]['requirements'][0]['inherited_answer']['products']


def test_malformed_curve_quantity_is_local_and_has_no_usable_numeric_prefix():
    from data_agent.agent.publication.review_contract import quantity_atoms
    from tests.support.audit_return import bind, document
    q = request('SSE=8.51e−。')
    q['claims'][0].update(value=[{'x': 1, 'y': .55}], unit=None,
        target={'tool': 'curve_fitting', 'business_product': {'kind': 'series'}})
    q['parts'].append({'part_id': 'safe', 'kind': 'text', 'purpose': 'interpretation',
        'text': '这里只描述当前观测，不能外推验证。', 'requirement_ids': ['r'], 'claim_refs': ['count']})
    atoms = quantity_atoms(q, q['parts'][0])
    assert len(atoms) == 1 and atoms[0]['literal'] == '8.51e−'
    assert atoms[0]['parse_error'] and atoms[0]['number'] is None
    live = scoped(q)
    verdicts = [{'part_id': 'p', 'disposition': 'accept', 'reason': '固定语义作者用于宿主近失配挑战。'},
                {'part_id': 'safe', 'disposition': 'accept', 'reason': '只描述当前观测。'}]
    raw = document(live, verdicts)
    result, status = review_parts(live, lambda actual: bind(actual, raw))
    assert status != 'reviewed'
    assert result['p']['issue']['code'] == 'audit_numeric_coverage'
    assert result['safe']['disposition'] == 'accept'
