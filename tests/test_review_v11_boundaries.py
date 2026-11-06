"""Independent boundaries of the current source/range ownership contract."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import zipfile

import pytest

from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA, admit_review, review_frame, review_parts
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


def admitted(q, document):
    frame = review_frame(q)
    with bind_request_purpose('publication_review'), bind_request_frame(frame):
        response = Response(text=encode(document))
    return admit_review(q, response, expected_frame=frame)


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


@pytest.mark.parametrize('same_group', [False, True])
def test_wrong_child_quantity_preserves_only_independent_neighbor(same_group):
    q = request('数量为7。合法说明。')
    cut = q['parts'][0]['text'].index('。') + 1
    quantity, = [key for key, row in part_reference_catalog(q, q['parts'][0]).items()
                 if row['kind'] == 'quantity' and row['claim_id'] == 'count' and row['path'] == []]
    rows = [{'source': span, 'group': group, 'disposition': 'accept', 'reason': '明确原来源。',
             'semantic_sources': [], 'professional_checks': [],
             'quantity_choices': {'n0': {'run': {'ref': quantity}}}}
            for span, group in [({'start': 0, 'end': cut}, 0),
                                ({'start': cut, 'end': len(q['parts'][0]['text'])}, 0 if same_group else 1)]]
    result, status = review_parts(q, lambda actual: admitted(actual,
        {'command': 'submit_review', 'decisions': {'part_0': {'units': rows}}, 'coverage': {}}))
    assert status == ('unavailable' if same_group else 'incomplete')
    first, second = result['p']['units']
    assert second['decision']['issue']['code'] == 'audit_numeric_coverage'
    if same_group:
        assert first['decision']['disposition'] != 'accept'
        assert first['decision']['issue']['code'] == 'audit_unit_dependency'
    else:
        assert first['decision']['disposition'] == 'accept'
        assert first['text'] == '数量为7。'
        assert first['decision']['mechanical_sources']['claims'] == ['count']


def test_explicit_original_user_unit_keeps_legal_percentage_rule_without_copying_values():
    q = request('规则阈值为25%。')
    q['requirements'][0]['source_request'] = '以比例0.25作为这个规则的阈值。'
    # The unit phrase and the quantity are actual, explicitly selected original
    # intervals. No threshold.value/unit or duplicate check verdict is supplied.
    row = {'source': {'start': 0, 'end': len(q['parts'][0]['text'])}, 'group': 0,
           'disposition': 'accept', 'reason': '原规则明确声明比例。', 'semantic_sources': [],
           'professional_checks': [{'kind': 'action_threshold', 'quantity': {'token': 'n0'},
               'asserted_as': 'applicable_rule', 'basis': {'kind': 'user_rule', 'requirement_ref': 'e0',
                   'quantity': {'token': 'n0'}, 'unit_source': {'start': 1, 'end': 3}}}]}
    # e slots are host-owned, not assumed to be in a particular order.
    from data_agent.agent.publication.audit import reference_slots
    row['professional_checks'][0]['basis']['requirement_ref'] = next(k for k, v in reference_slots(q).items() if v == 'r')
    result, status = review_parts(q, lambda actual: admitted(actual,
        {'command': 'submit_review', 'decisions': {'part_0': {'units': [row]}}, 'coverage': {}}))
    assert status == 'reviewed'
    proof, = result['p']['professional_proofs']
    assert proof['status'] == 'source_bound_semantic'
    assert proof['binding']['source_unit'] == 'proportion'
    assert proof['binding']['unit_source'] == {'start': 1, 'end': 3}
    assert proof['binding']['source_quantities'][0]['literal'] == '0.25'
    assert 'review_verdict' not in proof
    assert result['p']['mechanical_sources']['requirements'] == ['r']


@pytest.mark.parametrize('bad_checks', [None, [None], 'not a list', [
    {'kind': 'explanation', 'outcome': 'satisfied', 'support_refs': [], 'reason': '错字段类型。'}]])
def test_known_malformed_coverage_owner_cannot_erase_independent_valid_prose(bad_checks):
    q = request('原问说明。')
    q['requirements'][0]['request_root'] = True
    q['parts'].append({'part_id': 'root', 'kind': 'request', 'purpose': 'request_coverage',
        'request_root': True, 'source_turn': 'user_0', 'text': '原问说明。',
        'requirement_ids': ['r'], 'claim_refs': [], 'support_refs': ['p']})
    row = {'source': {'start': 0, 'end': len(q['parts'][0]['text'])}, 'group': 0,
           'disposition': 'accept', 'reason': '独立合法说明。',
           'semantic_sources': [], 'professional_checks': []}
    result, status = review_parts(q, lambda actual: admitted(actual, {'command': 'submit_review',
        'decisions': {'part_0': {'units': [row]}}, 'coverage': {'request': {
            'disposition': 'accept', 'reason': '已知root内的坏字段。', 'obligation_checks': bad_checks}}}))
    assert status == 'incomplete'
    assert result['p']['disposition'] == 'accept'
    assert result['root']['issue']['code'] == 'audit_return_schema'
    assert result['root']['issue']['submitted_decision']['obligation_checks'] == bad_checks


def test_source_selection_cannot_turn_a_declared_missing_tail_into_completion():
    q = request('解释定义，并计算实际总额。')
    q['requirements'][0]['request_root'] = True
    q['parts'].append({'part_id': 'root', 'kind': 'request', 'purpose': 'request_coverage',
        'request_root': True, 'source_turn': 'user_0', 'text': q['parts'][0]['text'],
        'requirement_ids': ['r'], 'claim_refs': [], 'support_refs': ['p']})
    from data_agent.agent.publication.audit import reference_slots
    support = next(k for k, v in reference_slots(q).items() if v == 'p')
    result, status = review_parts(q, lambda actual: admitted(actual, {'command': 'submit_review',
        'decisions': {'part_0': {'units': [{'source': {'start': 0, 'end': len(q['parts'][0]['text'])},
            'group': 0, 'disposition': 'accept', 'reason': '解释文字自身可保。',
            'semantic_sources': [], 'professional_checks': []}]}},
        'coverage': {'request': {'disposition': 'accept', 'reason': '仍有尾段缺口。', 'obligation_checks': [
            {'source': {'start': 0, 'end': 4}, 'kind': 'explanation', 'outcome': 'satisfied',
             'support_refs': {support: True}, 'reason': '解释本身已核。'},
            {'source': {'start': 5, 'end': len(q['parts'][0]['text'])}, 'kind': 'result', 'outcome': 'missing',
             'support_refs': {}, 'reason': '未计算实际总额。'}]}}}))
    assert status == 'incomplete'
    assert result['p']['disposition'] == 'accept'
    assert result['root']['issue']['code'] == 'audit_obligation_missing'


@pytest.mark.parametrize('typed', [False, True])
def test_complete_current_identifier_with_numeric_suffix_is_not_a_scientific_claim(typed):
    from data_agent.agent.publication.audit import review_view
    from data_agent.agent.publication.answer_references import compile_runs
    q = request('使用的数据集：sku1e')
    q['claims'][0]['scope']['dataset'] = 'sku1e'
    if typed:
        catalog = part_reference_catalog(q, q['parts'][0])
        ref, = [k for k, v in catalog.items() if v['kind'] == 'identifier' and v['text'] == 'sku1e']
        compiled = compile_runs([{'text': '使用的数据集：'}, {'ref': ref, 'display': 'label'}], catalog)
        assert compiled['text'] == q['parts'][0]['text']
        q['parts'][0]['host_bindings'] = compiled['host_bindings']
    view = review_view(q)
    part = view['parts'][0]
    assert part['quantity_atoms'] == []
    assert any(r['literal'] == 'sku1e' and r['kind'] == 'identifier' for r in part['literal_roles'])
    result, status = review_parts(q, lambda actual: admitted(actual, {'command': 'submit_review',
        'decisions': {'part_0': {'units': [{'source': {'start': 0, 'end': len(part['text'])},
            'group': 0, 'disposition': 'accept', 'reason': '这里只标识真实当前名称。',
            'semantic_sources': [], 'professional_checks': []}]}}, 'coverage': {}}))
    assert status == 'reviewed' and result['p']['disposition'] == 'accept'


def test_example_quantity_must_belong_to_its_own_proposition():
    q = request('示例数量7。另一个数量8。')
    cut = q['parts'][0]['text'].index('。')+1
    q['parts'].append({'part_id': 'safe', 'kind': 'text', 'purpose': 'interpretation',
        'text': '独立合法说明。', 'requirement_ids': ['r'], 'claim_refs': ['count']})
    bad = {'source': {'start': 0, 'end': len(q['parts'][0]['text'])}, 'group': 0,
        'disposition': 'accept', 'reason': '例子不授事实。', 'semantic_sources': [],
        'professional_checks': [{'source': {'start': 0, 'end': cut}, 'kind': 'action_threshold',
            'quantity': {'token': 'n1'}, 'asserted_as': 'illustration',
            'basis': {'kind': 'explicit_example', 'label': {'start': 0, 'end': cut}}}]}
    safe = {'source': {'start': 0, 'end': len(q['parts'][1]['text'])}, 'group': 0,
            'disposition': 'accept', 'reason': '独立合法。', 'semantic_sources': [], 'professional_checks': []}
    result, status = review_parts(q, lambda actual: admitted(actual, {'command': 'submit_review',
        'decisions': {'part_0': {'units': [bad]}, 'part_1': {'units': [safe]}}, 'coverage': {}}))
    assert status == 'incomplete'
    assert result['p']['issue']['code'] == 'audit_professional_source'
    assert result['safe']['disposition'] == 'accept'


def test_shared_history_requirement_is_projected_once_without_destroying_host_proof():
    from data_agent.agent.publication.audit import review_view
    q = request('继续阅读旧结果。')
    identity = {'answer_id': 'original', 'content_sha256': digest('原正文'), 'snapshot_digest': digest('原快照')}
    inherited = {'answer_ref': identity, 'reply_id': 'original_reply', 'business_requirement_id': 'business',
        'requirement_id': 'old', 'source_turn': 'old_user', 'source_snapshot_digest': identity['snapshot_digest'],
        'outcome': {'requirement_id': 'old', 'source_turn': 'old_user', 'status': 'answered', 'reason': ''},
        'support': [{'obligation_checks': [{'source': {'start': 0, 'end': 3}, 'kind': 'result',
            'outcome': 'satisfied', 'reason': '原实际审核。'}]}], 'products': [{'host_proof': 'retained'}]}
    baseline = {'answer_id': 'original', 'body': '原正文', 'requirements': [
        {'id': 'old', 'text': '原问题', 'inherited_answer': inherited}]}
    q['requirements'][0]['business_answer_baselines'] = [baseline]
    q['answer_context'] = {'business_history': [baseline]}
    original = deepcopy(q)
    view = review_view(q)
    first = view['requirements'][0]['business_answer_baselines'][0]['requirements'][0]['inherited_answer']
    second = view['answer_context']['business_history'][0]['requirements'][0]['inherited_answer']
    assert first == second and first['answer_id'] == 'original'
    assert 'answer_ref' not in first and 'products' not in first and 'support' not in first
    assert first['outcome'] == inherited['outcome']
    assert q == original and q['requirements'][0]['business_answer_baselines'][0]['requirements'][0]['inherited_answer']['products']


def test_malformed_curve_quantity_is_local_and_has_no_usable_numeric_prefix():
    from data_agent.agent.publication.audit import review_view
    q = request('SSE=8.51e−。')
    q['claims'][0].update(value=[{'x': 1, 'y': .55}], unit=None,
        target={'tool': 'curve_fitting', 'business_product': {'kind': 'series'}})
    q['parts'].append({'part_id': 'safe', 'kind': 'text', 'purpose': 'interpretation',
        'text': '这里只描述当前观测，不能外推验证。', 'requirement_ids': ['r'], 'claim_refs': ['count']})
    view = review_view(q)
    atoms = view['parts'][0]['quantity_atoms']
    assert len(atoms) == 1 and atoms[0]['literal'] == '8.51e−'
    assert atoms[0]['parse_error'] and atoms[0]['number'] is None
    assert view['parts'][0]['quantity_offer']['candidates'] == {}
    decisions = {'part_'+str(i): {'units': [{'source': {'start': 0, 'end': len(p['text'])},
        'group': 0, 'disposition': 'accept', 'reason': '固定语义作者用于宿主近失配挑战。',
        'semantic_sources': [], 'professional_checks': []}]} for i, p in enumerate(q['parts'])}
    result, status = review_parts(q, lambda actual: admitted(actual,
        {'command': 'submit_review', 'decisions': decisions, 'coverage': {}}))
    assert status == 'incomplete'
    assert result['p']['issue']['code'] == 'audit_numeric_coverage'
    assert result['safe']['disposition'] == 'accept'


def test_wire_sharing_retains_every_field_of_the_actual_sealed_m03_review():
    root = Path(__file__).resolve().parents[1] / 'artifacts/n2-source-owner-20261104-r1'
    name = 'provider-requests/0037-request.json'
    manifest = {row['path']: row for row in json.loads((root/'journeys-originals-manifest.json').read_text('utf-8'))}
    with zipfile.ZipFile(root/'journeys-originals.zip') as archive:
        raw = archive.read(name)
    assert hashlib.sha256(raw).hexdigest() == manifest[name]['sha256']
    from data_agent.agent.publication.review_wire import compact_review_view, expand_review_view
    captured = json.loads(json.loads(raw)['messages'][1]['content'])
    original = expand_review_view(captured)
    before = deepcopy(original)
    shared = compact_review_view(original)
    assert original == before
    assert len(shared['claims']) == len(original['claims']) == 102
    assert shared['wire_layout']['shared_locations']
    assert encode(expand_review_view(shared)) == encode(original)
    assert len(encode(shared).encode('utf-8')) < len(encode(original).encode('utf-8'))
    # A user value resembling the layout marker remains original user data.
    foreign = deepcopy(original)
    foreign['claims'][0]['value'] = {'$shared': 'a_literal_user_value'}
    assert expand_review_view(compact_review_view(foreign)) == foreign
