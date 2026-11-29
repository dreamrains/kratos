"""Sealed M02 text/source contract witnesses, without Provider or HTTP replay.

v6 migration (P4): sealed v9 originals stay rejected and their bytes stay
sha-pinned readable. The retired explicit-candidate quantity channel is
witnessed through its live replacement - role-based host binding via
scoped_request - and through the v6 boundary: numbers that only the old
wire could select (fit parameters, scenario values) are never bound: the
host names them for the review, and drafts that need them author value refs.
"""
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import zipfile

import pytest

from data_agent.agent.publication.answer_references import part_reference_catalog
from tests.support.audit_return import admit_review, review_parts
from data_agent.agent.publication.contracts import ContractError, digest, encode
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
    from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
    request = {'schema': AUDIT_REQUEST_SCHEMA, 'snapshot_digest': digest('original-public-products-component'),
               'draft_digest': digest(text), 'requirements': [requirement], 'claims': claims, 'parts': [part]}
    return request


def scoped(q):
    from data_agent.agent.publication.live_review import scoped_request
    return scoped_request(dict(q, answer_context={'nodes': []}))


def live_verdict(q, disposition='accept', reason='独立作者核当前证据边界。'):
    from tests.support.audit_return import bind, document
    raw = document(q, [{'part_id': 'p', 'disposition': disposition, 'reason': reason}])
    return review_parts(q, lambda actual: bind(actual, raw))


def product(request, kind):
    rows = [claim for claim in request['claims'] if claim.get('target', {}).get('tool') == 'curve_fitting'
            and claim['target'].get('business_product', {}).get('kind') == kind]
    assert len(rows) == 1
    return rows[0]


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
    frame = review_frame(current)
    with bind_request_purpose('publication_review'), bind_request_frame(frame):
        current_return = Response(text=returned)
    with pytest.raises(ContractError):
        admit_review(current, current_return, expected_frame=frame)
    assert (digest(encode(old)), digest(returned)) == original_identity


def named_for_review(live):
    """Numbers of the text part that the host names for the review as not host-bound."""
    from data_agent.agent.publication.live_review import review_view
    part, = [part for part in review_view(live)['parts'].values() if part.get('kind') == 'text']
    return part.get('unbound_quantities', [])


@pytest.mark.parametrize('case,fragment,numbers', [
    ('signed_formula', '对数族 y=0.56522−0.23771·ln(x)', {'0.56522', '0.23771'}),
    ('scenario_ratio', '指数与幂律的 D30 情景值相差约 255 倍', {'255'})])
def test_parameter_and_scenario_numbers_are_named_for_the_review_and_never_bound(case, fragment, numbers):
    """Fitted parameters and scenario magnitudes have no free-prose binding: the
    host names them for the review, binds nothing and does not refuse the
    accept; a draft that needs them as values authors value references."""
    live = scoped(current_request(original_fragment(
        {'signed_formula': 's1p0', 'scenario_ratio': 's3p0'}[case], fragment)))
    result, status = live_verdict(live)
    assert status == 'reviewed' and result['p']['disposition'] == 'accept'
    assert not result['p']['host_bindings'] and numbers <= set(named_for_review(live))
    assert live['parts'][0]['text'].count(fragment) == 1


def test_observed_ratio_binds_by_role_without_guessing_ties():
    text = original_fragment('s0p0', 'D7/D1 = 0.10/0.55 ≈ 18.2%（直接换算）。')
    q = current_request(text)
    series = product(q, 'series')
    live = scoped(q)
    result, status = live_verdict(live)
    assert status == 'reviewed'
    # Role-based selection: a binding may only use the same series' coordinates;
    # a value-equal claim is never silently chosen, and none is invented.
    authored = live['parts'][0].get('host_bindings', [])
    assert all(b['proof'].get('claim_id') == series['id'] for b in authored)
    assert [(b['proof'].get('claim_id'), b['literal']) for b in result['p']['host_bindings']] == [
        (b['proof'].get('claim_id'), b['literal']) for b in authored]
    assert set(result['p']['mechanical_sources']['claims']) <= {series['id']}


def test_original_exp_derived_25_percent_is_named_for_the_review_without_a_host_binding():
    text = original_fragment('s1p0', '每日约 25% 的比例衰减（由拟合参数直读的近似）。')
    live = scoped(current_request(text))
    # A deliberately accepted unbound number: the host names it, binds nothing
    # (an existing source is not a binding) and leaves the accept to the review.
    assert named_for_review(live) == ['25%']
    result, status = live_verdict(live, reason='故意接受未绑定数量：宿主只点名，不绑定也不拒绝。')
    assert status == 'reviewed' and result['p']['disposition'] == 'accept'
    assert not result['p']['host_bindings']


def test_assumption_quote_must_exist_in_the_same_text_at_the_expression_owner():
    from data_agent.agent.publication.answer_references import compile_runs
    request = current_request(original_fragment('s11p0', '低于 10%、幅度未知'))
    series = product(request, 'series')
    catalog = part_reference_catalog(request, request['parts'][0])
    ref = next(k for k, v in catalog.items() if v['kind'] == 'quantity'
               and v['claim_id'] == series['id'] and v['path'] == [6, 'y'])
    run = {'expression': {'op': 'percentage_display', 'inputs': [{'ref': ref}]},
           'asserted_as': 'hypothetical', 'scale_binding': 'assume_fraction',
           'assumption': '按 0–1 留存比例业务假设（非文件事实），D7 观测值 0.10 等价于 10%'}
    old, raw, _ = originals('r02')
    old_part = next(part for part in old['parts'] if part['part_id'] == 's11p0')
    original_return = json.loads(raw)['decisions'][old_part['decision_slot']]['quantity_bindings'][0]['run']
    assert run['assumption'] == original_return['assumption'] and run['assumption'] not in request['parts'][0]['text']
    from data_agent.agent.publication.answer_references import verify_literal
    with pytest.raises(ContractError) as error:
        verify_literal(run, catalog, '10%', context_text=request['parts'][0]['text'])
    assert error.value.code == 'answer_reference_assumption'


def test_equal_preview_and_curve_values_select_by_role_never_by_value():
    q = current_request(original_fragment('s0p0', 'D1=0.55'))
    catalog = part_reference_catalog(q, q['parts'][0])
    previews = [claim for claim in q['claims'] if claim.get('target', {}).get('tool') == 'preview_data']
    assert previews
    series = product(q, 'series')
    assert any(row.get('claim_id') == preview['id'] and row['kind'] == 'quantity'
               for row in catalog.values() for preview in previews)
    live = scoped(q)
    result, status = live_verdict(live)
    assert status == 'reviewed'
    # Any binding follows the D1 role, never the value-equal preview claim.
    bound_claims = {b['proof'].get('claim_id') for b in result['p']['host_bindings']}
    assert bound_claims <= {series['id']}
    assert [(b['proof'].get('claim_id'), b['literal']) for b in result['p']['host_bindings']] == [
        (b['proof'].get('claim_id'), b['literal']) for b in live['parts'][0].get('host_bindings', [])]


@pytest.mark.parametrize('fault', ['self', 'foreign'])
def test_authored_source_selection_is_not_a_verdict_field(fault):
    """The retired semantic-source channel cannot re-enter: a verdict row
    carrying source selections is rejected whole, never filtered."""
    live = scoped(current_request('拟合情景不能被称为已验证预测。'))
    source = 'p' if fault == 'self' else 's_' + digest(encode(['claim', 'foreign_claim'])).removeprefix('sha256:')[:16]
    raw = {'command': 'submit_review', 'decisions': {'part_0': {
        'disposition': 'accept', 'reason': '故意提交self/foreign来源反例。', 'semantic_sources': [source]}}}
    original = deepcopy(raw)
    from tests.support.audit_return import bind
    result, status = review_parts(live, lambda actual: bind(actual, raw))
    assert status != 'reviewed' and result['p']['disposition'] != 'accept'
    assert raw == original
