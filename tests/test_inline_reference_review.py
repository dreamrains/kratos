"""Single-review boundaries for host references and unchanged free prose."""
from copy import deepcopy

import pytest

from data_agent.agent.publication.answer_references import (
    compile_runs, part_reference_catalog,
)
from data_agent.agent.publication.audit import (
    AUDIT_REQUEST_SCHEMA, admit_review, audit_tool_definition, reference_slots,
    review_parts, review_view,
)
from data_agent.agent.publication.contracts import ContractError, digest, encode
from data_agent.agent.publication.review_contract import RETURN_SCHEMA, quantity_atoms
from data_agent.llm.client import Response
from tests.support.audit_return import bind as bind_review


def request(text='', *, scalar=False, root=False):
    claim = ({'id': 'value', 'label': '实际均值', 'value': 7, 'unit': None,
              'scope': {'dataset': 'M02-retention.csv'},
              'target': {'tool': 'descriptive_statistics', 'business_product': {'kind': 'measurement'}}}
             if scalar else
             {'id': 'curve', 'label': '原七点',
              'value': [{'x': i+1, 'y': v} for i, v in enumerate([.55, .42, .31, .24, .18, .13, .1])],
              'unit': None, 'scope': {'dataset': 'M02-retention.csv', 'population': 'same seven points', 'time_scope': 'D1-D7'},
              'target': {'tool': 'curve_fitting', 'business_product': {'kind': 'series'}}})
    original = '报告M02-retention.csv在2026-01-02的结果及D1至D7、D30边界。'
    q = {'schema': AUDIT_REQUEST_SCHEMA, 'snapshot_digest': digest('snapshot'),
         'draft_digest': digest(text), 'claims': [claim],
         'requirements': [{'id': 'r', 'source_turn': 'msg_original', 'source_request': original,
                           'claim_ids': [claim['id']]}],
         'parts': [{'part_id': 'p', 'kind': 'text', 'purpose': 'interpretation', 'text': text,
                    'requirement_ids': ['r'], 'claim_refs': [claim['id']]}]}
    if root:
        q['parts'].append({'part_id': 'root', 'kind': 'request', 'request_root': True,
                           'source_turn': 'msg_original', 'text': original,
                           'requirement_ids': ['r'], 'claim_refs': [], 'support_refs': ['p']})
    return q


def handle(q, path, *, kind='quantity'):
    return next(key for key, row in part_reference_catalog(q, q['parts'][0]).items()
                if row['kind'] == kind and row.get('path') == path)


def bind(q, runs):
    compiled = compile_runs(runs, part_reference_catalog(q, q['parts'][0]))
    q['parts'][0].update(text=compiled['text'], host_bindings=compiled['host_bindings'])
    return q


def refs(q, *ids):
    return {slot: True for slot, identity in reference_slots(q).items() if identity in ids}


def row(q, **extra):
    return {'disposition': 'accept', 'reason': 'Independent original-contract witness.',
            'evidence_refs': refs(q, 'r'), 'professional_checks': [], **extra}


def evaluate(q, decision, *, result=False, support_unit=None):
    calls = []
    coverage = ({'request': {'disposition': 'accept', 'reason': 'Complete required scalar is actually retained.',
                  'obligation_checks': [{'source': {'quote': q['parts'][-1]['text']}, 'kind': 'result',
                      'outcome': 'satisfied', 'support_refs': refs(q, 'p'), 'reason': 'Actual published result.'}]}}
                if result else {})
    if support_unit is not None:
        check = coverage['request']['obligation_checks'][0]
        check['support_refs'] = {}
        check['support_units'] = [{'part': 'part_0', 'unit': support_unit}]

    def reviewer(actual):
        from tests.support.review_contract_author import current_text_wire, current_coverage_wire
        calls.append(deepcopy(actual))
        authored=current_text_wire(actual,actual['parts'][0],decision)
        return bind_review(actual, {'command': 'submit_review', 'decisions': {'part_0': authored},
            'coverage': {key:current_coverage_wire(actual['parts'][-1],value) for key,value in coverage.items()}})

    decisions, status = review_parts(q, reviewer)
    assert len(calls) == 1 and calls[0] == q
    return decisions, status


def test_exact_host_reference_remains_in_single_semantic_review_without_second_numeric_return():
    q = request()
    bind(q, [{'text': '原值为'}, {'ref': handle(q, [0, 'y'])}, {'text': '，尺度仍未知。'}])
    view = review_view(q)
    assert view['parts'][0]['quantity_atoms'] == []
    schema = audit_tool_definition(q)['parameters']['properties']['decisions']['properties']['part_0']['oneOf'][0]
    assert 'quantity_bindings' not in schema['properties'] and 'numeric_bindings' not in schema['properties']
    decisions, status = evaluate(q, row(q))
    assert status == 'reviewed' and decisions['p']['disposition'] == 'accept'
    assert decisions['p']['professional_proofs'][0]['status'] == 'host_bound'
    decisions, _ = evaluate(q, row(q, disposition='reject', reason='Meaning contradicts the source limitation.'))
    assert decisions['p']['disposition'] == 'reject'


def test_bound_value_does_not_exempt_an_unbound_quantity_in_the_same_text():
    q = request()
    bind(q, [{'ref': handle(q, [0, 'y'])}, {'text': '=55%。'}])
    atoms = quantity_atoms(q, q['parts'][0])
    assert [a['literal'] for a in atoms] == ['55%']
    decisions, status = evaluate(q, row(q, quantity_bindings=[]))
    assert status != 'reviewed' and decisions['p']['issue']['code'] == 'audit_numeric_coverage'
    assert q['parts'][0]['text'] == '0.55=55%。'


def test_current_review_does_not_accept_the_retired_numeric_return_field():
    q = request('无需新增数值。')
    decisions, status = evaluate(q, row(q, numeric_bindings=[]))
    assert status != 'reviewed' and decisions['p']['issue']['code'] == 'audit_return_schema'


@pytest.mark.parametrize('fault', ['span', 'text', 'proof', 'foreign'])
def test_model_or_stale_host_metadata_cannot_grant_numeric_exemption(fault):
    q = request()
    bind(q, [{'text': '值'}, {'ref': handle(q, [0, 'y'])}])
    bound = q['parts'][0]['host_bindings'][0]
    if fault == 'span':
        bound['source']['start'] = 0
    elif fault == 'text':
        q['parts'][0]['text'] = '值0.56'
    elif fault == 'proof':
        bound['proof']['value'] = .56
    else:
        q['requirements'][0]['claim_ids'] = []
        q['parts'][0]['claim_refs'] = []
    with pytest.raises(ContractError):
        review_view(q)


def test_full_repeated_filename_date_and_list_syntax_leave_actual_quantity_unbound():
    q = request('M02-retention.csv与M02-retention.csv，日期2026-01-02。\n1. 提升20%。')
    view = review_view(q)['parts'][0]
    assert [a['literal'] for a in view['quantity_atoms']] == ['20%']
    labels = [r for r in view['literal_roles'] if r['literal'] == 'M02-retention.csv']
    assert len(labels) == 2 and labels[0]['source'] != labels[1]['source']
    assert any(r['kind'] == 'date' and r['literal'] == '2026-01-02' for r in view['literal_roles'])
    assert any(r['kind'] == 'list_marker' and r['literal'] == '1' for r in view['literal_roles'])


def test_units_rebind_exact_host_spans_instead_of_copying_parent_proofs():
    q = request()
    bind(q, [{'text': '独立解释。原值'}, {'ref': handle(q, [0, 'y'])}, {'text': '。'}])
    parent = deepcopy(q['parts'][0]['host_bindings'][0])
    decisions, status = evaluate(q, {'units': [
        dict(row(q), end_after='独立解释。', group=0), dict(row(q), end_after=None, group=1)]})
    assert status == 'reviewed' and decisions['p']['disposition'] == 'accept'
    first, second = decisions['p']['units']
    assert first['host_bindings'] == []
    bound = second['host_bindings'][0]
    assert bound['source'] == {'start': 2, 'end': 6}
    assert bound['text_sha256'] == digest(second['text']) != parent['text_sha256']
    assert bound['proof'] == parent['proof'] and second['text'] == '原值0.55。'


def test_split_cannot_create_a_list_marker_from_an_inline_unproved_quantity():
    q = request('先说明，1. 项目。')
    decisions, status = evaluate(q, {'units': [
        dict(row(q), end_after='先说明，', group=0), dict(row(q), end_after=None, group=1)]})
    assert status != 'reviewed'
    assert decisions['p']['units'][1]['decision']['issue']['code'] == 'audit_numeric_coverage'


def authored_slice(q, original, start, end):
    q['parts'][0].update(text=original[start:end], text_origin={
        'parent_part_id': 'author_parent', 'text': original, 'sha256': digest(original),
        'source': {'start': start, 'end': end}, 'substring_sha256': digest(original[start:end])})
    return q


def test_author_partition_keeps_original_inline_quantity_role():
    original = '前文说明，1. 项目。'
    q = authored_slice(request(), original, original.index('1'), len(original))
    view = review_view(q)['parts'][0]
    assert view['literal_roles'] == []
    assert [atom['literal'] for atom in view['quantity_atoms']] == ['1']
    decisions, status = evaluate(q, row(q, quantity_bindings=[]))
    assert status != 'reviewed' and decisions['p']['issue']['code'] == 'audit_numeric_coverage'


@pytest.mark.parametrize('original,substring', [('原值0.55', '55'), ('M02-retention.csv', 'retention.csv')])
def test_author_partition_cannot_cut_a_numeric_atom_or_full_source_label(original, substring):
    q = authored_slice(request(), original, original.index(substring), len(original))
    with pytest.raises(ContractError) as exc:
        review_view(q)
    assert exc.value.code == 'audit_literal_units'


def test_review_partition_after_author_partition_preserves_original_syntax():
    original = '父前缀。合法说明，1. 项目。'
    q = authored_slice(request(), original, original.index('合法'), len(original))
    decisions, status = evaluate(q, {'units': [
        dict(row(q), end_after='合法说明，', group=0), dict(row(q), end_after=None, group=1)]})
    assert status != 'reviewed'
    assert decisions['p']['units'][0]['decision']['disposition'] == 'accept'
    assert decisions['p']['units'][1]['decision']['issue']['code'] == 'audit_numeric_coverage'


@pytest.mark.parametrize('scalar', [True, False])
def test_only_retained_complete_scalar_reference_can_satisfy_result_obligation(scalar):
    q = request(scalar=scalar, root=True)
    bind(q, [{'text': '当前结果'}, {'ref': handle(q, [] if scalar else [0, 'y'])}, {'text': '。'}])
    decisions, status = evaluate(q, row(q), result=True)
    assert decisions['p']['disposition'] == 'accept'
    if scalar:
        assert status == 'reviewed' and decisions['root']['disposition'] == 'accept'
    else:
        assert status != 'reviewed' and decisions['root']['issue']['code'] == 'audit_obligation_result'


def test_free_prose_reference_joins_the_same_host_binding_and_result_path():
    q = request('实际标量7。', root=True)
    q['claims'].append(request(scalar=True)['claims'][0])
    q['requirements'][0]['claim_ids'].append('value')
    q['parts'][0]['claim_refs'].append('value')
    binding = {'token': 'n0', 'run': {'ref': handle(q, [])}}
    decisions, status = evaluate(q, row(q, quantity_bindings=[binding]), result=True)
    assert status == 'reviewed' and decisions['root']['disposition'] == 'accept'
    bound, = decisions['p']['host_bindings']
    assert bound['literal'] == '7' and bound['source'] == {'start': 4, 'end': 5}
    assert bound['text_sha256'] == digest(q['parts'][0]['text'])
    assert bound['proof']['claim_id'] == 'value' and bound['proof']['path'] == []


def test_rejected_scalar_unit_cannot_support_the_retained_explanation_result():
    q = request(scalar=True, root=True)
    bind(q, [{'text': '合法解释。数值'}, {'ref': handle(q, [])}, {'text': '。'}])
    decision = {'units': [dict(row(q), end_after='合法解释。', group=0),
        dict(row(q, disposition='reject', reason='The numeric sentence has an invalid interpretation.'),
             end_after=None, group=1)]}
    decisions, status = evaluate(q, decision, result=True, support_unit=0)
    assert decisions['p']['units'][0]['decision']['disposition'] == 'accept'
    assert decisions['p']['units'][0]['host_bindings'] == []
    assert decisions['p']['units'][1]['decision']['disposition'] == 'reject'
    assert status != 'reviewed' and decisions['root']['issue']['code'] == 'audit_obligation_result'


def test_ordinary_noncurve_prose_does_not_acquire_a_new_per_number_gate():
    q = request('建议按3个步骤说明。', scalar=True)
    atoms = quantity_atoms(q, q['parts'][0])
    assert [(a['id'], a['literal'], a['number'], a['unit']) for a in atoms] == [('n0', '3', '3', 'raw')]
    part = review_view(q)['parts'][0]
    assert part['quantity_atoms'] == atoms and part['quantity_coverage'] == 'explicit_only'
    # Optional numeric references do not impose a new proof of ordinary prose.
    decisions, status = evaluate(q, row(q))
    assert status == 'reviewed' and decisions['p']['disposition'] == 'accept'
    assert decisions['p']['host_bindings'] == []


def test_free_percentage_point_expression_keeps_its_own_display_constraints():
    from jsonschema import Draft7Validator
    from data_agent.agent.publication.review_contract import quantity_binding_schema
    q = request('变化45个百分点。')
    q['claims'][0]['target']['curve_scale_binding'] = {'unit': 'proportion'}
    binding = {'token': 'n0', 'run': {
        'expression': {'op': 'percentage_point_change',
                       'inputs': [{'ref': handle(q, [6, 'y'])}, {'ref': handle(q, [0, 'y'])}]}}}
    Draft7Validator(quantity_binding_schema(q, q['parts'][0])).validate([binding])
    decisions, status = evaluate(q, row(q, quantity_bindings=[binding]))
    assert status == 'reviewed' and decisions['p']['disposition'] == 'accept'
    assert decisions['p']['host_bindings'][0]['literal'] == '45个百分点'
    # A quantity cannot borrow the expression-only display, and removing the
    # actual source scale still fails at the shared expression arithmetic owner.
    invalid = deepcopy(binding)
    invalid['run'] = {'ref': handle(q, [0, 'y']), 'display': {'style': 'percentage_points', 'decimals': 0}}
    assert list(Draft7Validator(quantity_binding_schema(q, q['parts'][0])).iter_errors([invalid]))
    q['claims'][0]['target'].pop('curve_scale_binding')
    binding['run']['expression']['inputs'] = [{'ref': handle(q, [6, 'y'])}, {'ref': handle(q, [0, 'y'])}]
    decisions, status = evaluate(q, row(q, quantity_bindings=[binding]))
    assert status != 'reviewed' and decisions['p']['issue']['code'] == 'answer_reference_unit'
    assert '百分点变化须有同一已核或完整明示假设尺度' in decisions['p']['issue']['reason']


def test_wire_sharing_restores_exact_nodes_scoped_catalogs_and_original_digest():
    from data_agent.agent.publication.review_wire import compact_review_view, expand_review_view
    q = request('原值0.55。')
    q['parts'].append(dict(deepcopy(q['parts'][0]), part_id='p2'))
    other = deepcopy(q['claims'][0])
    other['id'] = 'other_curve'
    other['scope']['dataset'] = 'other.csv'
    q['claims'].append(other)
    q['requirements'].append(dict(deepcopy(q['requirements'][0]), id='r2', claim_ids=['other_curve']))
    q['parts'].append(dict(deepcopy(q['parts'][0]), part_id='p3', requirement_ids=['r2'], claim_refs=['other_curve']))
    q['answer_context'] = {'nodes': q['parts'] + [{'kind': 'claim', 'ref': 'curve'}]}
    before = deepcopy(q)
    full = review_view(q)
    compact = compact_review_view(full)
    assert q == before and encode(expand_review_view(compact)) == encode(full)
    assert compact['answer_context']['nodes'][:3] == [{'part_ref': pid} for pid in ('p', 'p2', 'p3')]
    assert compact['answer_context']['nodes'][3] == {'kind': 'claim', 'ref': 'curve'}
    first, second, third = [p['reference_catalog_ref'] for p in compact['parts']]
    assert first == second and third != first
    assert len(compact['reference_catalogs']) == 2
    from data_agent.agent.publication.audit import review_frame
    assert 'request_digest' not in compact['response_contract']['properties']
    assert review_frame(q).request_digest == digest(encode(q))
    assert len(encode(compact).encode()) < len(encode(full).encode())
    # Equal values from a foreign scope are never unioned into the first part.
    first_ids = {r.get('claim_id') for r in compact['reference_catalogs'][first].values()}
    assert 'curve' in first_ids and 'other_curve' not in first_ids


def test_factored_schema_preserves_valid_invalid_and_const_data_semantics():
    from jsonschema import Draft7Validator
    from data_agent.agent.publication.review_wire import shared_schema, compact_review_view, expand_review_view
    q = request('原值0.55。')
    q['parts'].append(dict(deepcopy(q['parts'][0]), part_id='p2'))
    full = review_view(q)
    compact = compact_review_view(full)
    a, b = full['response_contract'], compact['response_contract']
    Draft7Validator.check_schema(b)
    from tests.support.review_contract_author import current_text_wire
    value = {'command': 'submit_review',
        'decisions': {'part_0': current_text_wire(q,q['parts'][0],row(q,quantity_bindings=[])),
                      'part_1': current_text_wire(q,q['parts'][1],row(q,quantity_bindings=[]))}, 'coverage': {}}
    for faulty in (False, True):
        candidate = deepcopy(value)
        if faulty:
            candidate['decisions']['part_1']['units'][0]['quantity_choices'] = {'n0': {'run': {'ref': 'foreign'}}}
        assert Draft7Validator(a).is_valid(candidate) == Draft7Validator(b).is_valid(candidate) == (not faulty)
    # JSON objects that happen to have schema keywords inside const/enum stay
    # data. Existing reference scopes are left to their original producer.
    data = {'properties': {'must_remain_data': {'type': 'string'}}}
    schema = {'type': 'object', 'properties': {'a': {'const': data}, 'b': {'enum': [data]}}}
    assert shared_schema(schema) == schema
    existing = {'definitions': {'s_existing': {'const': data}}, '$ref': '#/definitions/s_existing'}
    assert shared_schema(existing) == existing
    custom = deepcopy(full)
    custom['response_contract'] = existing
    assert expand_review_view(compact_review_view(custom)) == custom


def test_host_unit_ranges_merge_without_rewriting_the_original_or_granting_candidates():
    from data_agent.agent.publication.review_contract import proposed_units
    q = request('合法解释。原值0.55，尺度未知。')
    before = deepcopy(q)
    offered = proposed_units(q,q['parts'][0])
    assert ''.join(u['text'] for u in offered) == q['parts'][0]['text']
    source = {'first': offered[0]['id'], 'last': offered[-1]['id']}
    selected = {'n0': {'run': {'ref': handle(q,[0,'y'])}}}
    unit = {'source': source, 'group': 0, 'disposition': 'accept', 'reason': 'Original raw quantity and limitation.',
            'semantic_sources': [], 'professional_checks': [], 'quantity_choices': selected}
    def submit(actual, row):
        return bind_review(actual,{'command':'submit_review','decisions':{'part_0':{'units':[row]}},'coverage':{}})
    result,status=review_parts(q,lambda actual:submit(actual,unit))
    assert status=='reviewed' and result['p']['disposition']=='accept'
    assert ''.join(u['text'] for u in result['p']['units'])==q['parts'][0]['text']
    assert result['p']['mechanical_sources']['claims']==['curve'] and result['p']['semantic_sources']==[]
    unselected=deepcopy(unit)
    unselected['quantity_choices']={}
    result,status=review_parts(q,lambda actual:submit(actual,unselected))
    assert status!='reviewed' and result['p']['issue']['code']=='audit_numeric_coverage'
    assert q==before
