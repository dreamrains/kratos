"""Provider-free witnesses for host-bound segment verdicts."""
import pytest

from data_agent.agent.publication import live_review
from tests.support.audit_return import review_parts
from tests.support.audit_return import bind
from tests.test_single_review_v8 import request


def _scoped(text='比较之前应先核对分组和观察口径。'):
    q = request(text, curve=False, root=True)
    q['answer_context'] = {'nodes': []}
    return live_review.scoped_request(q)


def test_review_has_only_assigned_duties_and_no_coverage_slots():
    view = live_review.review_view(_scoped())
    assert set(view) == {'protocol', 'parts', 'claims', 'duties'}
    assert view['protocol'] == live_review.PROTOCOL
    assert view['parts']['part_0']['duties'] == ['d0']
    assert view['duties'] == {'d0': '说明所需字段和限制。'}
    assert view['claims'] == []


@pytest.mark.parametrize('verdict, expected', [('accept', 'accept'), ('gap', 'reject')])
def test_only_retained_prose_settles_its_host_bound_duty(verdict, expected):
    q = _scoped()
    raw = {'command':'submit_review','decisions':{'part_0':{'disposition':verdict,'reason':'固定见证。'}}}
    decisions, status = review_parts(q, lambda actual: bind(actual, raw))
    assert status == 'reviewed'
    assert decisions['root']['disposition'] == expected
    check, = decisions['root']['obligation_checks']
    assert check['source'] == {'start': 0, 'end': len(q['parts'][1]['text'])}
    assert check['outcome'] == ('satisfied' if verdict == 'accept' else 'missing')


@pytest.mark.parametrize('field', ['semantic_sources', 'origin_ranges', 'obligation_checks'])
def test_retired_decision_fields_cannot_admit_a_segment(field):
    q = _scoped()
    raw = {'command':'submit_review','decisions':{'part_0':{'disposition':'accept',field:[]}}}
    decisions, status = review_parts(q, lambda actual: bind(actual, raw))
    assert status != 'reviewed'
    assert decisions['p']['disposition'] != 'accept'
    assert decisions['root']['disposition'] != 'accept'


def test_retired_coverage_envelope_cannot_change_host_completion():
    q = _scoped()
    raw = {'command':'submit_review','decisions':{'part_0':{'disposition':'accept'}},'coverage':{}}
    decisions, status = review_parts(q, lambda actual: bind(actual, raw))
    assert status == 'unavailable'
    assert decisions['root']['disposition'] != 'accept'


def test_scope_keeps_relevant_evidence_independently_of_the_reference_count():
    q = _scoped(' '.join(f'观测{i}值' for i in range(21)))
    q['claims'] = [{'id': f'c{i}', 'label': f'观测{i}值', 'value': i} for i in range(22)]
    q['parts'][0]['claim_refs'] = [c['id'] for c in q['claims']]
    view = live_review.review_view(live_review.scoped_request(q))
    assert [claim['value'] for claim in view['claims']] == list(range(21))
