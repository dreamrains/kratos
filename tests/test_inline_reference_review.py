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
from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
from tests.support.audit_return import review_parts
from data_agent.agent.publication.contracts import ContractError, digest, encode
from data_agent.agent.publication.live_review import quantity_atoms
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


def named_unbound(q, text):
    """The numbers of one text the host names for the review as not host-bound."""
    from data_agent.agent.publication.live_review import review_view
    part, = [part for part in review_view(scoped(q))['parts'].values() if part.get('text') == text]
    return part.get('unbound_quantities', [])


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


def test_source_version_binding_survives_lean_review_and_changed_version_is_rejected():
    from data_agent.agent.publication.answer_references import source_version_labels, validate_host_bindings
    from data_agent.agent.publication.contracts import public_claim_target
    q = request(scalar=True)
    q['claims'][0]['basis_refs'] = [{'data_identities':{
        'M02-retention.csv':{'version_id':'dv_actual_source_1'}}}]
    catalog = part_reference_catalog(q, q['parts'][0])
    version, = [key for key, row in catalog.items() if row.get('text') == 'dv_actual_source_1']
    bind(q, [{'text':'本段仅引用当前来源版本 '}, {'ref':version}, {'text':'。'}])
    expected = deepcopy(q['parts'][0]['host_bindings'])
    lean = deepcopy(q)
    lean['claim_source_labels'] = {c['id']:sorted(source_version_labels(c)) for c in q['claims']}
    lean['claims'] = [{k:public_claim_target(v) if k == 'target' else v for k,v in c.items()
                      if k != 'basis_refs'} for c in lean['claims']]
    assert validate_host_bindings(lean, lean['parts'][0]) == expected
    scoped(lean)  # This failed before any Provider dispatch in the original M01 chain.
    changed = deepcopy(lean)
    changed['claim_source_labels']['value'] = ['dv_changed_source_2']
    with pytest.raises(ContractError):
        validate_host_bindings(changed, changed['parts'][0])


def test_label_origins_keep_full_host_identity_without_offering_extra_quantity():
    from data_agent.agent.publication.answer_references import build_reference_catalog, source_version_labels, validate_host_bindings
    q = request(scalar=True)
    q['claims'][0]['scope']['time_scope'] = '2026-01-02'
    other = deepcopy(q['claims'][0]); other.update(id='other',value=999)
    q['claims'].append(other)
    catalog = part_reference_catalog(q, q['parts'][0])
    date = next(k for k,r in catalog.items() if r['kind']=='date' and r['text']=='2026-01-02')
    bind(q,[{'text':'原日期标签 '},{'ref':date},{'text':'。'}])
    labels = {k:r for k,r in build_reference_catalog(q['claims'],requirements=q['requirements']).items()
              if r['kind'] in {'identifier','date','version'}}
    q['claim_source_labels'] = {c['id']:sorted(source_version_labels(c)) for c in q['claims']}
    q['reference_labels'] = labels
    q['claims'] = q['claims'][:1]
    q['parts'][0]['review_claim_refs'] = ['value']
    assert validate_host_bindings(q,q['parts'][0])
    narrowed = part_reference_catalog(q,q['parts'][0])
    assert {r['claim_id'] for r in narrowed.values() if r['kind']=='quantity'} == {'value'}
    broken = deepcopy(q)
    broken['reference_labels'][date]['kind'] = 'quantity'
    with pytest.raises(ContractError):
        part_reference_catalog(broken,broken['parts'][0])


@pytest.mark.parametrize('difference',['source','range','method'])
def test_lean_label_context_keeps_each_distinct_source_range_and_method(difference):
    from data_agent.agent.publication.live_review import review_view
    q = request(scalar=True)
    q['claims'][0]['scope']['time_scope'] = '2026-01-02'
    other = deepcopy(q['claims'][0]); other.update(id='other',value=999)
    if difference == 'source': other['scope']['dataset'] = 'another-source.csv'
    if difference == 'range': other['scope']['time_scope'] = '2026-01-02~2026-01-04'
    if difference == 'method': other['target']['business_product']['parameters'] = {'filters':{'channel':'a'}}
    q['claims'].append(other)
    q['requirements'][0]['claim_ids'].append('other')
    q['parts'][0]['claim_refs'].append('other')
    date = next(k for k,r in part_reference_catalog(q,q['parts'][0]).items()
                if r['kind']=='date' and r['text']=='2026-01-02')
    bind(q,[{'text':'日期标签 '},{'ref':date},{'text':'，各自范围保持独立。'}])
    assert len(review_view(scoped(q))['claims']) == 2


def test_bound_value_does_not_hide_an_unbound_quantity_in_the_same_text():
    q = request()
    bind(q, [{'ref': handle(q, [0, 'y'])}, {'text': '=55%。'}])
    atoms = quantity_atoms(q, q['parts'][0])
    assert [a['literal'] for a in atoms] == ['55%']
    # The host names the handwritten number for the review and leaves the
    # decision to it; an accept stands, with the bound value still proven.
    assert named_unbound(q, q['parts'][0]['text']) == ['55%']
    result, status = evaluate(scoped(q), {'p': 'accept'})
    assert status == 'reviewed' and result['p']['disposition'] == 'accept'
    assert result['p']['professional_status'] == 'bound_checks'
    assert q['parts'][0]['text'] == '0.55=55%。'


def test_review_keeps_refuting_current_facts_without_a_statistic_keyword():
    from data_agent.agent.publication.live_review import review_view
    views = []
    for spread in (0, 10):
        q = request('当前数值列所有取值相同、无变异。', scalar=True)
        q['claims'][0].update(label='amount：样本标准差', value=spread)
        q['claims'][0]['target'].update(tool='describe_dataset', metric='amount', statistic='std')
        scoped_q = scoped(q)
        assert scoped_q['parts'][0]['review_claim_refs'] == ['value']
        views.append(review_view(scoped_q))
    assert views[0]['parts'] == views[1]['parts']
    assert views[0]['claims'][0]['value'] == 0
    assert views[1]['claims'][0]['value'] == 10
    assert views[0] != views[1]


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
    from data_agent.agent.publication.live_review import quantity_atoms as pending_atoms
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
    from data_agent.agent.publication.live_review import quantity_atoms as pending_atoms
    original = '前文说明，1. 项目。'
    q = authored_slice(request(), original, original.index('1'), len(original))
    # The sliced child's leading enumeration stays a pending quantity, not an
    # exempt role: the host names it for the review, and nothing is bound by it.
    assert [atom['literal'] for atom in pending_atoms(q, q['parts'][0])] == ['1']
    assert named_unbound(q, q['parts'][0]['text']) == ['1']
    result, status = evaluate(scoped(q), {'p': 'accept'})
    assert status == 'reviewed' and result['p']['disposition'] == 'accept'
    assert result['p']['professional_status'] == 'semantic_only'


@pytest.mark.parametrize('original,substring', [('原值0.55', '55'), ('M02-retention.csv', 'retention.csv')])
def test_author_partition_cannot_cut_a_numeric_atom_or_full_source_label(original, substring):
    from data_agent.agent.publication.live_review import quantity_atoms
    q = authored_slice(request(), original, original.index(substring), len(original))
    with pytest.raises(ContractError) as exc:
        quantity_atoms(q, q['parts'][0])
    assert exc.value.code == 'audit_literal_units'


def test_ordinary_prose_number_is_named_for_the_review_which_decides():
    # A handwritten number is no longer a host refusal. The review sees it
    # named, and may keep it, refuse it, or correct the wording while keeping
    # it; a correction never adds a number that is neither bound nor original.
    q = request('建议按3个步骤说明。', scalar=True)
    assert named_unbound(q, q['parts'][0]['text']) == ['3']
    result, status = evaluate(scoped(q), {'p': 'accept'})
    assert status == 'reviewed' and result['p']['disposition'] == 'accept'
    assert result['p']['professional_status'] == 'semantic_only'
    result, status = evaluate(scoped(q), {'p': {'disposition': 'gap', 'reason': '建议数量未经核实。'}})
    assert result['p']['disposition'] == 'reject'
    result, status = evaluate(scoped(q), {'p': {'disposition': 'correct',
                                                'text': '建议按3个步骤说明（数量为手写值）。'}})
    assert status == 'reviewed' and result['p']['disposition'] == 'accept' and result['p']['correction']
    result, status = evaluate(scoped(q), {'p': {'disposition': 'correct', 'text': '建议按4个步骤说明。'}})
    assert status != 'reviewed' and result['p']['issue']['code'] == 'audit_correction_quantity'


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


@pytest.mark.parametrize('text,numbers', [
    ('累积至少1–2个成熟cohort后才能评估。', ['1', '2']),
    ('D7比D1降低45个百分点。', ['45个百分点']),
    ('retention 单位未声明，0.55=55% 为按值读取。', ['0.55', '55%']),
])
def test_original_m02_numbers_are_named_for_the_review_and_a_refusal_keeps_the_request_open(text, numbers):
    # Exact former M02 challenge inputs; the live review owner is exercised
    # directly, without repeating upload/fit/publication for every numeral. The
    # host names each handwritten number (D7 and D1 are names, not numbers) and
    # no longer refuses the segment; a review that refuses it leaves the
    # request open instead of inheriting a satisfied check.
    q=request(text,root=True)
    span={'start':0,'end':len(q['parts'][1]['text'])}
    q['parts'][1]['retained_obligations']=[{'source':span,'kind':'result'}]
    before=deepcopy(q)
    assert named_unbound(q,text)==numbers
    decisions,status=evaluate(scoped(q),{'p':'gap','root':{
        'disposition':'accept','evidence_refs':['p'],'reason':'Fixed expected complete explanation.',
        'obligation_checks':[{'source':span,'kind':'result','outcome':'satisfied',
            'support_refs':['p'],'reason':'Fixed required explanation is retained.'}]}})
    # The duty ledger exited: what keeps the request open is the contradiction
    # inside the one review — it refused the only text the coverage is built on.
    assert status=='incomplete'
    assert decisions['p']['disposition']=='reject'
    assert decisions['root']['issue']['code']=='audit_unit_composition'
    assert decisions['root']['disposition']=='unassessed'
    assert q==before
