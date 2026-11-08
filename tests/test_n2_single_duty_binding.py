"""Duty bindings are computed once at dispatch and consumed post-return."""
from copy import deepcopy
import pytest

from data_agent.agent.publication import live_review
from data_agent.agent.publication.audit import review_parts
from data_agent.agent.publication.contracts import encode
from tests.support.audit_return import bind
from tests.test_single_review_v8 import request


def _wire(q):
    q = deepcopy(q)
    q.setdefault('answer_context', {})['nodes'] = []
    q['wire_protocol'] = live_review.PROTOCOL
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


def test_scoped_request_freezes_the_binding_rows():
    q = _wire(request('完整解释原问题并保留限制。', curve=True, root=True))
    stored = q.get('_request_units')
    assert isinstance(stored, list)
    ids = {row['part_id'] for row in stored}
    assert ids and all(pid in {p['part_id'] for p in q['parts']} for pid in ids)
    for row in stored:
        assert isinstance(row['members'], list)
        assert set(row['members']) <= {p['part_id'] for p in q['parts']}
        assert all(row[key].startswith('sha256:') for key in ('root_sha256','members_sha256','presentations_sha256'))


@pytest.mark.parametrize('changed_range', [False, True])
def test_duty_only_vote_uses_actual_products_and_a_failed_settlement_is_not_reviewed(changed_range):
    q = request('保留原观测限制。', curve=True, root=True)
    root = q['parts'][-1]
    root.update(text='保留原观测限制。', claim_refs=['curve'], support_refs=['curve'], _duty_review=True,
                unsettled_ranges=[{'source':{'start':0,'end':len('保留原观测限制。')},
                                   'kind':'explanation', 'purposes':['limitation']}])
    q['parts'] = [root]
    q = live_review.scoped_request(q)
    if changed_range:
        q['parts'][0]['unsettled_ranges'][0]['source']['end'] = 1
    decisions, status = review_parts(q, lambda actual: bind(actual, {
        'command':'submit_review', 'decisions':{'part_0':{
            'disposition':'accept', 'reason':'固定作者核原观测限制；不创造数据事实。'}}}))
    decision = decisions[root['part_id']]
    if changed_range:
        assert status != 'reviewed' and decision['disposition'] == 'unassessed'
        assert decision['issue']['code'] == 'audit_unit_identity'
    else:
        assert status == 'reviewed' and decision['disposition'] == 'accept'
        assert decision['obligation_checks'][0]['support_refs'] == ['curve']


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
