"""Provider-free witnesses for host-bound segment verdicts."""
import data_agent.agent.publication.review_contract as _owner_data_agent_agent_publication_review_contract
import pytest

from data_agent.agent.publication import live_review
from tests.support.audit_return import review_parts
from tests.support.audit_return import bind
from tests.test_single_review_v8 import request
from tests.test_shared_contract_normal_chains import engine as http_engine


def _scoped(text='比较之前应先核对分组和观察口径。'):
    q = request(text, curve=False, root=True)
    q['answer_context'] = {'nodes': []}
    return live_review.scoped_request(q)


def test_review_has_only_assigned_duties_and_no_coverage_slots(http_engine):
    import json
    from tests.test_n2_multiturn_context import fixed_client
    from tests.test_n2_publication_simplification import ReceiptAuthor
    from tests.test_n2_request_delivery import RemainingReview
    from tests.test_shared_contract_normal_chains import _app, _answer, _events

    prompt = '说明所需字段和限制。'
    content = '比较之前应先核对分组和观察口径。'
    author = ReceiptAuthor([], lambda row: False, [{'purpose': 'knowledge', 'text': content}], authorization_permissions='all')
    reviewer = RemainingReview(authorization_permissions='all')
    reviewer.authorization_permissions = 'none'
    requests = []
    app, manager = _app(fixed_client(author, requests), fixed_client(reviewer, requests))
    sid = 'review_duty_only'
    with app.test_client() as http:
        reviewer.review_originals.add(prompt)
        reviewer.review_texts.update([content])
        events = _events(http.post('/api/chat', json={'session_id': sid, 'message': prompt}))
        _, _, answer = _answer(http, manager, sid, events)
    sent, = [row for row in requests if row.get('response_format') == {'type': 'json_object'}
             and any(m.get('role') == 'system' and m.get('content') == live_review.INSTRUCTIONS for m in row['messages'])]
    view, = reviewer.wire
    assert json.loads(sent['messages'][-1]['content']) == view
    assert set(view) == {'protocol', 'parts', 'claims', 'products', 'unselected_evidence',
                         'current_candidate', 'historical_delivery', 'rendered_candidate', 'response_contract',
                         'current_disclosure','prior_context'}
    assert view['historical_delivery']==[]
    assert view['current_candidate']=={'segments':['part_0'],'products':[]}
    assert view['protocol'] == _owner_data_agent_agent_publication_review_contract.PROTOCOL
    assert 'duties' not in view and 'coverage' not in view
    assert view['response_contract'] == {'command': 'submit_review', 'keys': ['command', 'decisions'],
                                         'decision_slots': ['part_0', 'part_1']}
    assert view['parts']['part_0']['text'] == content
    assert view['parts']['part_1']['text'] == prompt
    assert view['parts']['part_1']['segments'] == ['part_0']
    assert view['claims'] == []
    assert view['products'] == {} and view['unselected_evidence'] == []
    assert answer['body'] == view['rendered_candidate'] and content in answer['body']


@pytest.mark.parametrize('verdict, expected', [('accept', 'accept'), ('gap', 'reject')])
def test_only_retained_prose_settles_its_host_bound_duty(verdict, expected):
    q = _scoped()
    raw = {'command':'submit_review','decisions':{'part_0':{'disposition':verdict,'reason':'固定见证。'}}}
    old, old_status = review_parts(q, lambda actual: bind(actual, raw))
    assert old_status == 'incomplete' and old['root']['issue']['code'] == 'audit_missing_decision'
    raw['decisions']['part_1'] = {'disposition':verdict,'reason':'明确核对本次完整原问及实际保留正文。'}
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


def test_retired_service_mode_cannot_disable_current_duty_and_identity_guards():
    from data_agent.agent.publication.service import PublicationService
    with pytest.raises(TypeError):
        PublicationService(object(),live_review=False)


def test_accepted_d7_segment_cannot_settle_separate_d30_duty():
    from data_agent.agent.publication.answer_references import compile_runs, part_reference_catalog
    q = request('D7 只描述已观察到的留存。', root=True)
    q['answer_context'] = {'nodes': []}
    part = q['parts'][0]
    catalog = part_reference_catalog(q, part)
    ref, = [key for key, value in catalog.items() if value['kind']=='coordinate' and value['value']==7]
    compiled = compile_runs([{'text':'D'}, {'ref':ref,'display':'coordinate'}, {'text':' 只描述已观察到的留存。'}], catalog)
    part.update(text=compiled['text'], host_bindings=compiled['host_bindings'])
    q['parts'][1]['text'] = '说明 D7。说明 D30。'
    q = live_review.scoped_request(q)
    view = live_review.review_view(q)
    # The complete original stays visible. Accepting the D7 segment cannot
    # implicitly settle the still-open D30 part of that same original.
    assert 'duties' not in view
    assert view['parts']['part_1']['text'] == '说明 D7。说明 D30。'
    assert view['parts']['part_1']['segments'] == ['part_0']
    raw = {'command':'submit_review','decisions':{
        'part_0':{'disposition':'accept','reason':'D7 描述有效。'},
        'part_1':{'disposition':'gap','reason':'保留D7观测说明；D30证据边界仍未交付。'}}}
    text_only = {'command':'submit_review','decisions':{'part_0':dict(raw['decisions']['part_0'])}}
    old, old_status = review_parts(q, lambda actual: bind(actual, text_only))
    assert old_status == 'incomplete' and old['p']['disposition'] == 'accept'
    assert old['root']['issue']['code'] == 'audit_missing_decision'
    decisions, _ = review_parts(q, lambda actual: bind(actual, raw))
    assert decisions['p']['disposition'] == 'accept'
    assert decisions['root']['disposition'] == 'reject'
    # Current one-original semantics does not return the retired per-span
    # coverage matrix. The accepted segment and unresolved original are both
    # checked, rather than inventing a second completed result from its text.
    check, = decisions['root']['obligation_checks']
    assert check['outcome'] == 'missing'
    assert check['source'] == {'start':0,'end':len(q['parts'][1]['text'])}
    assert 'D30' in decisions['root']['reason']


def test_scope_keeps_host_assigned_evidence_independently_of_prose_mentions_and_count():
    q = _scoped(' '.join(f'观测{i}值' for i in range(21)))
    q['claims'] = [{'id': f'c{i}', 'label': f'观测{i}值', 'value': i} for i in range(22)]
    q['parts'][0]['claim_refs'] = [c['id'] for c in q['claims']]
    view = live_review.review_view(live_review.scoped_request(q))
    # c21 is admitted current-task evidence. Not mentioning it in prose does
    # not authorize the reviewer projection to erase a possible counterexample.
    assert [claim['value'] for claim in view['claims']] == list(range(22))


def test_host_numeric_gap_reaches_reviewer_and_one_fix_keeps_useful_prose():
    q = _scoped('建议1：先核对字段和适用限制；至少收集8周才可分析。')
    row = live_review.review_view(q)['parts']['part_0']
    from data_agent.agent.publication.live_review import quantity_atoms
    assert [a['literal'] for a in quantity_atoms(q,q['parts'][0])]==['1','8']
    assert 'host_issues' not in row  # Host diagnosis no longer delegates mechanical repair to audit.
    invalid = {'command':'submit_review','decisions':{'part_0':{'disposition':'accept','reason':'内容清楚。'}}}
    result, status = review_parts(q, lambda actual:bind(actual, invalid))
    assert status == 'incomplete'  # A returned semantic vote is not a transport outage.
    assert result['p']['disposition'] != 'accept'
    fixed = {'command':'submit_review','decisions':{'part_0':{'disposition':'fix',
        'fixed_text':'建议：先核对所需字段、粒度与适用限制；口径不一致时停止直接比较。',
        'reason':'保留字段和限制说明，去除无据的硬时长门槛。'},
        'part_1':{'disposition':'accept','reason':'纠偏后实际正文完整保留原字段方案及适用限制。'}}}
    result, status = review_parts(q, lambda actual:bind(actual, fixed))
    assert status == 'reviewed' and result['p']['disposition'] == 'accept'
    assert '先核对所需字段' in result['p']['correction']['text']
    assert '8周' not in result['p']['correction']['text']
