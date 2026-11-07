"""Single-review boundaries for host references and unchanged free prose.

v6 migration (P4): verdicts are authored per segment on the scoped
request; the model-side unit partition and quantity-choice channels are
retired. Binding boundaries are witnessed on their live owners
(bind_free_literals/quantity_atoms/literal_roles/compile_runs); sliced
span rebinding keeps its coverage in test_answer_references.
"""
from copy import deepcopy

import pytest

from data_agent.agent.publication.answer_references import (
    compile_runs, part_reference_catalog,
)
from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA
from tests.support.audit_return import review_parts
from data_agent.agent.publication.contracts import ContractError, digest, encode
from data_agent.agent.publication.review_contract import quantity_atoms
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


def bind(q, runs, *, index=0):
    compiled = compile_runs(runs, part_reference_catalog(q, q['parts'][index]))
    q['parts'][index].update(text=compiled['text'], host_bindings=compiled['host_bindings'])
    return q


def scoped(q, *, nodes=()):
    from data_agent.agent.publication.live_review import scoped_request
    return scoped_request(dict(q, answer_context={'nodes': list(nodes)}))


def evaluate(q, verdicts):
    """Author v6 verdicts per segment slot; the host owns evidence/settlement."""
    from tests.support.audit_return import document
    calls = []
    def reviewer(actual):
        calls.append(deepcopy(actual))
        rows = [dict(part_id=pid, disposition=value) if isinstance(value, str)
                else dict(part_id=pid, **value)
                for pid, value in verdicts.items()]
        return bind_review(actual, document(actual, rows))
    result, status = review_parts(q, reviewer)
    assert len(calls) == 1
    return result, status


def test_exact_host_reference_survives_verdicts_without_a_second_numeric_return():
    q = request()
    bind(q, [{'text': '原值为'}, {'ref': handle(q, [0, 'y'])}, {'text': '，尺度仍未知。'}])
    before = deepcopy(q['parts'][0]['host_bindings'])
    q = scoped(q)
    result, status = evaluate(q, {'p': 'accept'})
    assert status == 'reviewed' and result['p']['disposition'] == 'accept'
    assert [b['source'] for b in result['p']['host_bindings']] == [b['source'] for b in before]
    assert result['p']['professional_proofs'][0]['status'] == 'host_bound'
    result, _ = evaluate(q, {'p': {'disposition': 'gap', 'reason': 'Meaning contradicts the source limitation.'}})
    assert result['p']['disposition'] == 'reject'


def test_bound_value_does_not_exempt_an_unbound_quantity_in_the_same_text():
    q = request()
    bind(q, [{'ref': handle(q, [0, 'y'])}, {'text': '=55%。'}])
    atoms = quantity_atoms(q, q['parts'][0])
    assert [a['literal'] for a in atoms] == ['55%']
    result, status = evaluate(scoped(q), {'p': 'accept'})
    assert status != 'reviewed' and result['p']['issue']['code'] == 'audit_numeric_coverage'
    assert q['parts'][0]['text'] == '0.55=55%。'


def test_current_review_does_not_accept_the_retired_numeric_return_field():
    q = scoped(request('无需新增数值。'))
    raw = {'command': 'submit_review', 'decisions': {'part_0': {
        'disposition': 'accept', 'reason': 'Fixed.', 'numeric_bindings': []}}}
    result, status = review_parts(q, lambda actual: bind_review(actual, raw))
    assert status != 'reviewed' and result['p']['disposition'] != 'accept'


@pytest.mark.parametrize('fault', ['span', 'text', 'proof', 'foreign'])
def test_model_or_stale_host_metadata_cannot_grant_numeric_exemption(fault):
    from data_agent.agent.publication.live_review import review_view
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
        review_view(scoped(q))


def test_repeated_filename_date_and_list_syntax_leave_actual_quantity_unbound():
    from data_agent.agent.publication.answer_references import literal_roles
    from data_agent.agent.publication.review_contract import quantity_atoms as pending_atoms
    q = request('M02-retention.csv与M02-retention.csv，日期2026-01-02。\n1. 提升20%。')
    assert [a['literal'] for a in pending_atoms(q, q['parts'][0])] == ['20%']
    labels = [r for r in literal_roles(q, q['parts'][0]) if r['literal'] == 'M02-retention.csv']
    assert len(labels) == 2 and labels[0]['source'] != labels[1]['source']
    assert any(r['kind'] == 'date' and r['literal'] == '2026-01-02' for r in literal_roles(q, q['parts'][0]))
    assert any(r['kind'] == 'list_marker' and r['literal'] == '1' for r in literal_roles(q, q['parts'][0]))


def authored_slice(q, original, start, end):
    q['parts'][0].update(text=original[start:end], text_origin={
        'parent_part_id': 'author_parent', 'text': original, 'sha256': digest(original),
        'source': {'start': start, 'end': end}, 'substring_sha256': digest(original[start:end])})
    return q


def test_author_partition_keeps_original_inline_quantity_role():
    from data_agent.agent.publication.review_contract import quantity_atoms as pending_atoms
    original = '前文说明，1. 项目。'
    q = authored_slice(request(), original, original.index('1'), len(original))
    # The sliced child's leading enumeration stays a pending quantity, not an
    # exempt role; accept without a binding is rejected.
    assert [atom['literal'] for atom in pending_atoms(q, q['parts'][0])] == ['1']
    result, status = evaluate(scoped(q), {'p': 'accept'})
    assert status != 'reviewed' and result['p']['issue']['code'] == 'audit_numeric_coverage'


@pytest.mark.parametrize('original,substring', [('原值0.55', '55'), ('M02-retention.csv', 'retention.csv')])
def test_author_partition_cannot_cut_a_numeric_atom_or_full_source_label(original, substring):
    from data_agent.agent.publication.review_contract import part_numeric_atoms
    q = authored_slice(request(), original, original.index(substring), len(original))
    with pytest.raises(ContractError) as exc:
        part_numeric_atoms(q, q['parts'][0])  # shared atom walker guards every cut
    assert exc.value.code == 'audit_literal_units'


def test_ordinary_prose_number_requires_binding_or_an_authored_fix():
    # v6 boundary: an unbound number can no longer ride an accept as ordinary
    # prose; the author fixes the wording or the segment stays a named gap.
    q = request('建议按3个步骤说明。', scalar=True)
    result, status = evaluate(scoped(q), {'p': 'accept'})
    assert status != 'reviewed' and result['p']['issue']['code'] == 'audit_numeric_coverage'
    result, status = evaluate(scoped(q), {'p': {'disposition': 'gap', 'reason': '建议数量未绑定。'}})
    assert result['p']['disposition'] == 'reject'


def test_percentage_point_expression_keeps_its_constraints_at_the_expression_owner():
    q = request('变化45个百分点。')
    q['claims'][0]['target']['curve_scale_binding'] = {'unit': 'proportion'}
    compiled = compile_runs([{'text': '变化'}, {'expression': {'op': 'percentage_point_change',
        'inputs': [{'ref': handle(q, [6, 'y'])}, {'ref': handle(q, [0, 'y'])}]},
        'display': {'style': 'percentage_points', 'decimals': 0}}, {'text': '。'}],
        part_reference_catalog(q, q['parts'][0]))
    assert compiled['text'] == q['parts'][0]['text'] == compiled['text']
    binding = compiled['host_bindings'][0]
    assert binding['literal'] == '45个百分点' and binding['proof']['operation'] == 'percentage_point_change'
    # A bare quantity cannot borrow the expression-only display style.
    with pytest.raises(ContractError):
        compile_runs([{'text': '变化'}, {'ref': handle(q, [0, 'y']),
            'display': {'style': 'percentage_points', 'decimals': 0}}, {'text': '。'}],
            part_reference_catalog(q, q['parts'][0]))
    # Removing the actual source scale still fails at the shared arithmetic owner.
    q['claims'][0]['target'].pop('curve_scale_binding')
    with pytest.raises(ContractError) as exc:
        compile_runs([{'text': '变化'}, {'expression': {'op': 'percentage_point_change',
            'inputs': [{'ref': handle(q, [6, 'y'])}, {'ref': handle(q, [0, 'y'])}]},
            'display': {'style': 'percentage_points', 'decimals': 0}}, {'text': '。'}],
            part_reference_catalog(q, q['parts'][0]))
    assert '百分点' in str(exc.value)
