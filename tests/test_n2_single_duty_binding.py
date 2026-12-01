"""Duty bindings are computed once at dispatch and consumed post-return."""
import data_agent.agent.publication.review_contract as _owner_data_agent_agent_publication_review_contract
from copy import deepcopy
import io
import json
import pytest

from data_agent.agent.publication import live_review
from data_agent.agent.publication.audit import review_parts
from data_agent.agent.publication.contracts import digest, encode
from tests.support.audit_return import bind
from tests.test_single_review_v8 import request
from tests.test_shared_contract_normal_chains import engine as http_engine


def _wire(q):
    q = deepcopy(q)
    q.setdefault('answer_context', {})['nodes'] = []
    q['wire_protocol'] = _owner_data_agent_agent_publication_review_contract.PROTOCOL
    return live_review.scoped_request(q)


def test_duty_bindings_derive_once_per_review(monkeypatch):
    q = _wire(request('完整解释原问题并保留限制。', curve=True, root=True))
    frozen = deepcopy(q['_request_units'])
    def redispatch_forbidden(*args, **kwargs):
        raise AssertionError('The original request membership must not be re-derived after dispatch.')
    monkeypatch.setattr(live_review, 'scoped_request', redispatch_forbidden)
    view = live_review.review_view(q)
    assert view['parts'], 'view built with segments'
    decisions, status = review_parts(deepcopy(q), lambda actual: bind(actual, {
        'command': 'submit_review',
        'decisions': {slot: {'disposition': 'accept', 'reason': '固定作者一次裁决。'} for slot in view['parts']}}))
    assert status in ('reviewed', 'incomplete'), status
    assert q['_request_units'] == frozen


@pytest.fixture
def curve_review(http_engine, monkeypatch):
    from data_agent.agent.publication.review_contract import decision_slots
    from tests.test_n2_multiturn_context import fixed_client
    from tests.test_n2_publication_simplification import ReceiptAuthor, sealed_file, MATRIX
    from tests.test_n2_request_delivery import RemainingReview
    from tests.test_shared_contract_normal_chains import _app, _answer, _events

    original = '说明D1至D7原值及D30边界，保留合法解释。'
    scoped = live_review.scoped_request
    captured = []

    def run(content, *, changed_range=False):
        frozen, sent = [], []
        def observe_scope(request):
            actual = scoped(request)
            frozen.append(deepcopy(actual))
            if changed_range:
                # Tamper the membership digest of the request unit instead of a
                # retired duty-range carrier: the review must still see the
                # binding it was dispatched with and refuse the mismatch.
                unit, = actual['_request_units']
                root = next(part for part in actual['parts'] if part['part_id'] == unit['part_id'])
                root['membership_sha256'] = digest('changed range')
            return actual

        monkeypatch.setattr(live_review, 'scoped_request', observe_scope)
        real_review_parts = review_parts

        def observe_review_parts(q, decide):
            decisions, status = real_review_parts(q, decide)
            captured.append(decisions)
            return decisions, status

        # service.py binds the owner at import time, so the observer replaces
        # that binding rather than the module attribute it was read from.
        monkeypatch.setattr('data_agent.agent.publication.service.review_parts', observe_review_parts)
        scenario = json.loads(MATRIX.read_bytes())['scenario_inputs']['M02']
        filename, = scenario['fixtures']
        from pathlib import Path
        filename = Path(filename).name
        name = Path(filename).stem
        author = ReceiptAuthor([('start_analysis', {'datasets': [name]}),
            ('curve_fitting', {'name': name, 'x_col': 'day', 'y_col': 'retention',
                               'scenario_points': [30], 'value_scale': 'unknown'})],
            lambda row: row.get('target', {}).get('business_product', {}).get('kind') == 'series',
            [{'purpose': 'limitation', 'text': content}])
        reviewer = RemainingReview(originals=[scenario['prompts'][0] + '\n' + original],texts=[content])
        app, manager = _app(fixed_client(author, sent), fixed_client(reviewer, sent))
        sid = 'curve_duty_review'
        with app.test_client() as http:
            upload = http.post('/api/upload', data={'file': (io.BytesIO(sealed_file(filename)), filename)})
            assert upload.status_code == 200
            author.tickets = {name: upload.get_json()}
            events = _events(http.post('/api/chat', json={'session_id': sid,
                                                         'message': scenario['prompts'][0] + '\n' + original,
                                                         'uploads': list(author.tickets.values())}))
            _, _, answer = _answer(http, manager, sid, events,
                                   audit_status='incomplete' if changed_range else 'reviewed')
        assert not author.errors
        request, = frozen
        wire, = reviewer.wire
        dispatched, = [row for row in sent if any(m.get('role') == 'system'
            and m.get('content') == live_review.INSTRUCTIONS for m in row['messages'])]
        assert json.loads(dispatched['messages'][-1]['content']) == wire
        slots = {part['part_id']: slot for slot, part in decision_slots(request).items()}
        decision, = captured
        return request, wire, decision, slots, answer
    return run


def test_scoped_request_freezes_the_binding_rows(curve_review):
    request, wire, _, slots, _ = curve_review('完整解释原问题并保留限制。')
    by_id = {part['part_id']: part for part in request['parts']}
    unit, = request['_request_units']
    root = by_id[unit['part_id']]
    assert root['kind'] == 'request' and root['text'].splitlines()[-1] == '说明D1至D7原值及D30边界，保留合法解释。'
    members = [by_id[pid] for pid in unit['members']]
    assert [part['text'] for part in members] == ['完整解释原问题并保留限制。']
    assert unit['root_sha256'] == digest(encode(root))
    assert unit['members_sha256'] == digest(encode(members))
    disclosed = wire['parts'][slots[unit['part_id']]]
    assert disclosed['membership_sha256'] == unit['members_sha256']
    assert disclosed['segments'] == [slots[part['part_id']] for part in members]


@pytest.mark.parametrize('changed_range', [False, True])
def test_duty_only_vote_uses_actual_products_and_a_failed_settlement_is_not_reviewed(curve_review, changed_range):
    request, wire, decisions, _, answer = curve_review('保留原观测限制。', changed_range=changed_range)
    unit, = request['_request_units']
    decision = decisions[unit['part_id']]
    actual = {row['ref'] for row in answer['render_trace']
              if row['kind'] == 'claim' and row['disposition'] == 'accepted'}
    selected = [c for c in request['claims'] if c['id'] in actual]
    sources = {c['id']: c for c in wire['claims']}
    assert sorted(sources[row['source']]['label'] for row in wire['products'].values()) == sorted(c['label'] for c in selected)
    series, = [c for c in selected if c['target']['business_product']['kind'] == 'series']
    assert [row['y'] for row in series['value']] == [.55, .42, .31, .24, .18, .13, .1]
    if changed_range:
        assert decision['disposition'] == 'unassessed'
        assert decision['issue']['code'] == 'audit_unit_identity'
        assert any(row['status'] != 'answered' for row in answer['requirement_outcomes'])
    else:
        assert decision['disposition'] == 'accept' and '保留原观测限制。' in answer['body']
        # The typed obligation ledger left production with P1-01. The same
        # binding is on the part's own support_refs: the accepted vote names
        # the original request unit and the products it actually shows.
        row = next(part for part in request['parts'] if part['part_id'] == unit['part_id'])
        assert set(row['support_refs']) >= set(actual)


@pytest.mark.parametrize('field', ['obligation_checks','professional_checks','evidence_refs'])
def test_duty_only_invalid_vote_retains_its_admission_error(field):
    q = request('保留原观测限制。', curve=True, root=True)
    root = q['parts'][-1]
    root.update(text='保留原观测限制。', claim_refs=['curve'], support_refs=['curve'], _duty_review=True)
    q['parts'] = [root]
    q = live_review.scoped_request(q)
    value = {'disposition':'accept','reason':'不能恢复旧决定权。',field:[]}
    decisions,status=review_parts(q,lambda actual:bind(actual,{
        'command':'submit_review','decisions':{'part_0':value}}))
    assert status != 'reviewed' and decisions[root['part_id']]['disposition']=='unassessed'
    issue=decisions[root['part_id']]['issue']
    assert issue['code']=='invalid_fields' and field in issue['submitted_decision']


def test_duty_only_missing_vote_is_not_a_completed_review():
    q = request('保留原观测限制。', curve=True, root=True)
    root = q['parts'][-1]
    root.update(text='保留原观测限制。', claim_refs=['curve'], support_refs=['curve'], _duty_review=True)
    q['parts'] = [root]
    q = live_review.scoped_request(q)
    decisions,status=review_parts(q,lambda actual:bind(actual,{
        'command':'submit_review','decisions':{}}))
    assert status != 'reviewed' and decisions[root['part_id']]['disposition']=='unassessed'
