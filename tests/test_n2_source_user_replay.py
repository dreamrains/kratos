"""Sealed M02 text/source contract witnesses, without Provider or HTTP replay.

Original v9 responses stay rejected. Current decisions below are deliberately
authored semantic oracles; helpers only package explicitly chosen dispositions,
sources and numerical paths. These are component witnesses, not whole-task or
natural-review acceptance of either historical run.
"""
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import zipfile

import pytest
from jsonschema import Draft7Validator

from data_agent.agent.publication.answer_references import part_reference_catalog
from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA
from tests.support.audit_return import admit_review, review_parts
from data_agent.agent.publication.historical_audit import json_review_schema
from data_agent.agent.publication.contracts import ContractError, digest, encode
from data_agent.agent.publication.historical_review_contract import RETURN_SCHEMA, proposed_units
from data_agent.agent.publication.review_quantities import quantity_offer
from data_agent.agent.publication.historical_audit import semantic_source_catalog
from data_agent.llm.client import Response


@lru_cache(maxsize=2)
def originals(batch):
    root = Path(__file__).resolve().parents[1] / 'artifacts/n2-inline-references-20261104-r1'
    name = {'r01': 'natural', 'r02': 'natural02'}[batch]
    manifest = {row['path']: row for row in json.loads((root / (name + '-originals-manifest.json')).read_text('utf-8'))}
    members = ['provider-requests/0007-request.json', 'provider-requests/0007-response.json', 'fixtures/M02-retention.csv']
    with zipfile.ZipFile(root / (name + '-originals.zip')) as archive:
        raw = {member: archive.read(member) for member in members}
    for member, data in raw.items():
        assert hashlib.sha256(data).hexdigest() == manifest[member]['sha256']
        assert len(data) == manifest[member]['bytes']
    request = json.loads(json.loads(raw[members[0]])['messages'][-1]['content'])
    response = json.loads(raw[members[1]])['choices'][0]['message']['content']
    return request, response, raw[members[2]]


def original_fragment(part_id, text):
    old, _, _ = originals('r02')
    part = next(part for part in old['parts'] if part['part_id'] == part_id)
    assert part['text'].count(text) == 1
    return text


def current_request(text):
    original, _, _ = originals('r02')
    claims = deepcopy(original['claims'])
    ids = [claim['id'] for claim in claims]
    source, = original['shared_user_requests']
    requirement = {'id': 'r', 'source_turn': 'original_m02', 'source_request': source['text'],
                   'claim_ids': [], 'context_claim_ids': ids}
    part = {'part_id': 'p', 'kind': 'text', 'purpose': 'interpretation', 'text': text,
            'requirement_ids': ['r'], 'claim_refs': ids}
    request = {'schema': AUDIT_REQUEST_SCHEMA, 'snapshot_digest': digest('original-public-products-component'),
               'draft_digest': digest(text), 'requirements': [requirement], 'claims': claims, 'parts': [part]}
    part['_quantity_offer'] = quantity_offer(request, part)
    return request


def product(request, kind):
    rows = [claim for claim in request['claims'] if claim.get('target', {}).get('tool') == 'curve_fitting'
            and claim['target'].get('business_product', {}).get('kind') == kind]
    assert len(rows) == 1
    return rows[0]


def reference(request, claim_id, path):
    catalog = part_reference_catalog(request, request['parts'][0])
    keys = [key for key, row in catalog.items() if row['kind'] == 'quantity'
            and row['claim_id'] == claim_id and row['path'] == path]
    assert len(keys) == 1
    return keys[0]


def semantic(request, *explicit_ids):
    catalog = semantic_source_catalog(request, request['parts'][0])
    result = [key for key, row in catalog.items() if row['ref'] in explicit_ids]
    assert len(result) == len(explicit_ids)
    return result


def candidate_choice(request, literal, explicit_run):
    offer = request['parts'][0]['_quantity_offer']
    atoms = [atom for atom in offer['atoms'] if atom['literal'] == literal]
    assert len(atoms) == 1
    atom = atoms[0]
    candidates = [key for key, row in offer['candidates'].items()
                  if row['token'] == atom['id'] and row.get('run') == explicit_run]
    assert len(candidates) == 1, (literal, explicit_run, candidates)
    return {atom['id']: {'candidate': candidates[0]}}


def unit(*, source, group, disposition, reason, semantic_sources, quantity_choices=None):
    row = {'source': source, 'group': group, 'disposition': disposition, 'reason': reason,
           'semantic_sources': semantic_sources, 'professional_checks': []}
    if quantity_choices is not None:
        row['quantity_choices'] = quantity_choices
    return row


def evaluate(request, units, *, wire_valid=True):
    assert request['schema'] == AUDIT_REQUEST_SCHEMA
    assert RETURN_SCHEMA == 'publication_review_return.v5'
    document = {'command': 'submit_review',
                'decisions': {'part_0': {'units': units}}, 'coverage': {}}
    errors = list(Draft7Validator(json_review_schema(request)).iter_errors(document))
    assert bool(errors) is not wire_valid, [error.message for error in errors]
    calls = []
    def reviewer(actual):
        calls.append(deepcopy(actual))
        assert actual == request
        from tests.support.audit_return import bind
        return bind(actual, document)
    result, status = review_parts(request, reviewer)
    assert calls == [request]
    return result, status


def full_source(request):
    offered = proposed_units(request, request['parts'][0])
    return {'first': offered[0]['id'], 'last': offered[-1]['id']}


@pytest.mark.parametrize('batch', ['r01', 'r02'])
def test_original_v9_request_and_unmodified_return_remain_rejected(batch):
    old, returned, csv = originals(batch)
    assert old['schema'] == 'publication_audit_request.v9'
    assert len(csv.decode('utf-8').splitlines()) == 8
    original_identity = digest(encode(old)), digest(returned)
    with pytest.raises(ContractError) as historical:
        admit_review(old, Response(text=returned))
    assert historical.value.code == 'audit_request_version'
    current = current_request('当前证据不构成已验证预测。')
    from data_agent.agent.publication.audit import review_frame
    from data_agent.llm.client import bind_request_purpose, bind_request_frame
    frame=review_frame(current)
    with bind_request_purpose('publication_review'), bind_request_frame(frame):
        current_return=Response(text=returned)
    with pytest.raises(ContractError):
        admit_review(current, current_return, expected_frame=frame)
    assert (digest(encode(old)), digest(returned)) == original_identity


@pytest.mark.parametrize('case', ['signed_formula', 'observed_ratio', 'scenario_ratio'])
def test_original_correct_numbers_use_explicit_candidate_and_same_compiler(case):
    fragments = {
        'signed_formula': ('s1p0', '对数族 y=0.56522−0.23771·ln(x)'),
        'observed_ratio': ('s0p0', 'D7/D1 = 0.10/0.55 ≈ 18.2%（直接换算）。'),
        'scenario_ratio': ('s3p0', '指数与幂律的 D30 情景值相差约 255 倍'),
    }
    part_id, text = fragments[case]
    request = current_request(original_fragment(part_id, text))
    choices = {}
    if case == 'signed_formula':
        claim = product(request, 'fit')
        index, = [i for i, row in enumerate(claim['value']) if row['family'] == 'logarithmic']
        assert claim['value'][index]['parameters'] == {'a': .56522015, 'b': -.23771293}
        assert claim['value'][index]['formula'] == 'y = a + b*ln(x)'
        atoms = request['parts'][0]['_quantity_offer']['atoms']
        assert [atom['literal'] for atom in atoms] == ['0.56522', '0.23771']
        source = request['parts'][0]['text']
        assert source == text
        assert source[atoms[0]['source']['end']:atoms[1]['source']['start']] == '−'
        a = reference(request, claim['id'], [index, 'parameters', 'a'])
        b = reference(request, claim['id'], [index, 'parameters', 'b'])
        choices.update(candidate_choice(request, '0.56522', {'ref': a}))
        # The minus belongs to the formula, so the printed magnitude uses
        # the explicit negation of the actual signed fitted coefficient.
        choices[atoms[1]['id']] = {'run': {'expression': {'op': 'negate', 'inputs': [{'ref': b}]}}}
        reason = '独立作者核原对数族公式参数和负号；只说明样本内形式，不授外推验证。'
    elif case == 'observed_ratio':
        claim = product(request, 'series')
        assert claim['value'][0]['y'] == .55 and claim['value'][6]['y'] == .10
        first, last = reference(request, claim['id'], [0, 'y']), reference(request, claim['id'], [6, 'y'])
        choices.update(candidate_choice(request, '0.10', {'ref': last}))
        choices.update(candidate_choice(request, '0.55', {'ref': first}))
        choices.update(candidate_choice(request, '18.2%', {'expression': {'op': 'ratio', 'inputs': [{'ref': last}, {'ref': first}]}}))
        reason = '独立作者核原同series的D7/D1；此无量纲比值不把未知源单位改成比例。'
    else:
        claim = product(request, 'scenario')
        power, = [i for i, row in enumerate(claim['value']) if row['family'] == 'power']
        exponential, = [i for i, row in enumerate(claim['value']) if row['family'] == 'exponential']
        assert claim['value'][power]['value'] == .035578040898552994
        assert claim['value'][exponential]['value'] == .00013948862428458315
        choices.update(candidate_choice(request, '255', {'expression': {'op': 'ratio', 'inputs': [
            {'ref': reference(request, claim['id'], [power, 'value'])}, {'ref': reference(request, claim['id'], [exponential, 'value'])}]}}))
        reason = '独立作者核同scenario中幂律与指数的数值之比；仅支持未验证情景敏感性。'
    result, status = evaluate(request, [unit(source=full_source(request), group=0, disposition='accept',
        reason=reason, semantic_sources=semantic(request, claim['id']), quantity_choices=choices)])
    accepted = result['p']['units'][0]['decision']
    assert status == 'reviewed' and accepted['disposition'] == 'accept'
    assert accepted['mechanical_sources']['claims'] == [claim['id']]
    assert len(accepted['host_bindings']) == len(choices)
    if case != 'signed_formula':
        proofs = [binding['proof'] for binding in accepted['host_bindings'] if binding['kind'] == 'expression']
        assert len(proofs) == 1 and proofs[0]['operation'] == 'ratio'
        assert {row['claim_id'] for row in proofs[0]['bindings']} == {claim['id']}
        assert proofs[0]['actual_scale_verified'] is False
    else:
        a_binding, magnitude = accepted['host_bindings']
        assert a_binding['literal'] == '0.56522'
        assert a_binding['proof']['path'] == [index, 'parameters', 'a']
        assert a_binding['proof']['value'] == .56522015
        assert magnitude['literal'] == '0.23771' and magnitude['kind'] == 'expression'
        proof = magnitude['proof']
        assert proof['operation'] == 'negate' and proof['authority'] == 'current_arithmetic_only'
        operand, = proof['bindings']
        assert operand['claim_id'] == a_binding['proof']['claim_id'] == claim['id']
        assert operand['value_path'] == [index, 'parameters', 'b'] and operand['value'] == -.23771293
        assert proof['method_limits'] == [claim.get('limitations', [])]
        assert result['p']['units'][0]['text'] == text and request['parts'][0]['text'] == text


def test_original_exp_derived_25_percent_cannot_pass_an_accept_without_quantity_proof():
    text = original_fragment('s1p0', '每日约 25% 的比例衰减（由拟合参数直读的近似）。')
    request = current_request(text)
    offer = request['parts'][0]['_quantity_offer']
    assert [atom['literal'] for atom in offer['atoms']] == ['25%']
    assert all(row['token']=='n0' for row in offer['candidates'].values())
    result, status = evaluate(request, [unit(source=full_source(request), group=0, disposition='accept',
        reason='故意提交未选证明的接受反例；任何同值候选都不能替代原拟合参数来源和实际选择。',
        semantic_sources=semantic(request, product(request, 'fit')['id']), quantity_choices={})])
    rejected = result['p']['units'][0]['decision']
    assert status != 'reviewed' and rejected['disposition'] == 'unassessed'
    assert rejected['issue']['code'] == 'audit_numeric_coverage'


def test_changed_assumption_quote_does_not_borrow_a_hypothesis_from_another_sentence():
    text = original_fragment('s11p0', '低于 10%、幅度未知')
    request = current_request(text)
    claim = product(request, 'series')
    atom, = request['parts'][0]['_quantity_offer']['atoms']
    run = {'expression': {'op': 'percentage_display', 'inputs': [{'ref': reference(request, claim['id'], [6, 'y'])}]},
           'asserted_as': 'hypothetical',
           'scale_binding': 'assume_fraction',
           'assumption': '按 0–1 留存比例业务假设（非文件事实），D7 观测值 0.10 等价于 10%'}
    old, raw, _ = originals('r02')
    old_part = next(part for part in old['parts'] if part['part_id'] == 's11p0')
    original_return = json.loads(raw)['decisions'][old_part['decision_slot']]['quantity_bindings'][0]['run']
    assert run['assumption'] == original_return['assumption'] and run['assumption'] not in text
    result, status = evaluate(request, [unit(source=full_source(request), group=0, disposition='accept',
        reason='故意保留原错误假设锚点，原文同段不存在该条件。', semantic_sources=semantic(request, claim['id']),
        quantity_choices={atom['id']: {'run': run}})])
    rejected = result['p']['units'][0]['decision']
    assert status != 'reviewed' and rejected['disposition'] == 'unassessed'
    assert rejected['issue']['code'] == 'answer_reference_assumption'


def test_equal_original_preview_and_curve_values_do_not_select_themselves():
    request = current_request(original_fragment('s0p0', 'D1=0.55'))
    offer = request['parts'][0]['_quantity_offer']
    catalog = part_reference_catalog(request, request['parts'][0])
    sources = {catalog[row['run']['ref']]['claim_id'] for row in offer['candidates'].values()
               if 'run' in row and 'ref' in row['run']}
    preview, = [claim for claim in request['claims'] if claim.get('target', {}).get('tool') == 'preview_data'
                and isinstance(claim['value'], list) and claim['value'] and isinstance(claim['value'][0], dict)]
    assert {preview['id'], product(request, 'series')['id']}.issubset(sources)
    result, _ = evaluate(request, [unit(source=full_source(request), group=0, disposition='accept',
        reason='故意不选择已提供的同值来源；来源存在不能替代实际选择。', semantic_sources=[], quantity_choices={})])
    rejected = result['p']['units'][0]['decision']
    assert rejected['disposition'] == 'unassessed' and rejected['issue']['code'] == 'audit_numeric_coverage'


@pytest.mark.parametrize('same_group', [False, True])
def test_local_bad_quantity_retains_independent_original_text_but_not_an_and_dependency(same_group):
    good = original_fragment('s0p0', 'D7/D1 = 0.10/0.55 ≈ 18.2%（直接换算）。')
    bad = original_fragment('s1p0', '每日约 25% 的比例衰减（由拟合参数直读的近似）。')
    prefix = '必须同时保留以下两项：' if same_group else ''
    request = current_request(prefix + good + bad)
    series, fit = product(request, 'series'), product(request, 'fit')
    first, last = reference(request, series['id'], [0, 'y']), reference(request, series['id'], [6, 'y'])
    choices = candidate_choice(request, '0.10', {'ref': last})
    choices.update(candidate_choice(request, '0.55', {'ref': first}))
    choices.update(candidate_choice(request, '18.2%', {'expression': {'op': 'ratio', 'inputs': [{'ref': last}, {'ref': first}]}}))
    boundary = len(prefix + good)
    result, status = evaluate(request, [
        unit(source={'start': 0, 'end': boundary}, group=0, disposition='accept',
             reason='原同源观测比值正确；分组由本测试明确指定其是否属于AND整体。',
             semantic_sources=semantic(request, series['id']), quantity_choices=choices),
        unit(source={'start': boundary, 'end': len(request['parts'][0]['text'])}, group=0 if same_group else 1,
             disposition='accept', reason='故意接受无据25%以挑战数量门，不能影响独立组或拆开同组条件。',
             semantic_sources=semantic(request, fit['id']), quantity_choices={})])
    units = result['p']['units']
    assert ''.join(row['text'] for row in units) == prefix + good + bad
    assert all(row['text_origin']['parent_sha256'] == digest(prefix + good + bad) for row in units)
    assert units[1]['decision']['issue']['code'] == 'audit_numeric_coverage' and status != 'reviewed'
    if same_group:
        assert units[0]['decision']['disposition'] == 'unassessed'
        assert units[0]['decision']['issue']['code'] == 'audit_unit_dependency'
    else:
        assert units[0]['decision']['disposition'] == 'accept'
        assert len(units[0]['decision']['host_bindings']) == 3


@pytest.mark.parametrize('fault', ['self', 'foreign'])
def test_text_semantic_sources_cannot_cite_itself_or_a_foreign_source(fault):
    request = current_request('拟合情景不能被称为已验证预测。')
    source = 'p' if fault == 'self' else 's_' + digest(encode(['claim', 'foreign_claim'])).removeprefix('sha256:')[:16]
    assert source not in semantic_source_catalog(request, request['parts'][0])
    result, status = evaluate(request, [unit(source=full_source(request), group=0, disposition='accept',
        reason='故意提交self/foreign来源反例；正文不能凭自身身份授信。', semantic_sources=[source])], wire_valid=False)
    rejected = result['p']['units'][0]['decision']
    assert rejected['disposition'] == 'unassessed' and status != 'reviewed'
    assert rejected['issue']['code'] == 'audit_return_schema'
