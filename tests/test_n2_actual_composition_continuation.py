"""Counterexamples from the sealed N2 batch; fixed authors are local witnesses."""
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('excluded_error', [False, True])
def test_complete_retained_answer_is_not_vetoed_by_an_excluded_optional_proposal(excluded_error):
    from tests.test_single_review_v8 import request
    from tests.support.audit_return import review_parts, bind
    from data_agent.agent.publication.live_review import scoped_request, review_view
    q = request('所需字段为用户标识和事件日期；字段缺失时保持未知，当前说明不执行数据分析。', curve=False, root=True)
    q['answer_context'] = {'nodes': []}
    if excluded_error:
        q['parts'][1]['submission_issues'] = [{'code': 'answer_reference_foreign',
            'part_id': 'excluded_optional', 'path': [], 'reason': 'Excluded optional proposal.'}]
    q = scoped_request(q)
    view = review_view(q)
    # The original question and actually retained complete paragraph are fixed.
    assert view['parts']['part_1']['text'] == '说明所需字段和限制。'
    result, status = review_parts(q, lambda actual: bind(actual, {
        'command': 'submit_review', 'decisions': {'part_0': {'disposition': 'accept'},
        'part_1': {'disposition': 'accept', 'reason': '所需字段及未知边界在当前正文完整保留。'}}}))
    assert status == 'reviewed' and result['root']['disposition'] == 'accept'
    assert 'submission_issues' not in view['parts']['part_1']


def _sealed_partial_continuation():
    path = Path('artifacts/n2-natural-20261109-r2/M03-prior-delivery-normal-input.json')
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == 'ec61110f4a328086274ea31529f19355a3c8d53e5aabafac0534430ae1db5a19'
    packet = json.loads(raw)
    # Request29 was dispatched before its own AA existed. Keep precisely the
    # registered earlier AA, not the later cold-read snapshot's current reply.
    earlier = [b for b in packet['baselines'] if not any(
        r.get('request_root') and r['source_turn'] == packet['request_id']
        for r in b['requirements'])]
    assert len(earlier) == 1 and len(earlier[0]['published_products']) == 42
    from data_agent.agent.publication.continuation_view import partial_delivery_refs
    # The captured normal input lacked both canonical duty and current proofs.
    # It remains a negative; a component positive needs the actual AA objects.
    assert not packet['host']['claims'] and not packet['host']['artifacts']
    assert not partial_delivery_refs(packet['host'], packet['request_id'], earlier)
    member='sessions/3c22f66c5388/analyses/answer_c33644fed7b141c8dc5d0533.json'
    original=Path('artifacts/n2-natural-20261109-r2/deferred-originals/M03-prior-answer.original.json').read_bytes()
    manifest=json.loads(Path('artifacts/n2-natural-20261109-r2/run-members.json').read_bytes())
    assert len(original)==manifest[member]['bytes']
    assert 'sha256:'+hashlib.sha256(original).hexdigest()==manifest[member]['sha256']
    answer=json.loads(original)
    assert answer['answer_id']==earlier[0]['answer_id'] and answer['session_id']==earlier[0]['session_id']
    snapshot=answer['source_snapshot']
    assert snapshot['requirements']==earlier[0]['requirements']
    host=deepcopy(packet['host'])
    host['requirements']=[*deepcopy(snapshot['requirements']), *[r for r in host['requirements']
        if r.get('request_root') and r['source_turn']==packet['request_id']]]
    host.update({key:deepcopy(snapshot.get(key,[])) for key in ('claims','artifacts','effects')})
    return host, packet['request_id'], earlier


@pytest.mark.parametrize('fault', [None, 'missing_current_proofs', 'changed_original', 'not_continuation'])
def test_real_partial_delivery_is_known_by_actual_identity_without_a_projection_gate(fault):
    from data_agent.agent.publication.continuation_view import partial_delivery_refs
    host, request_id, earlier = _sealed_partial_continuation()
    previous_id = earlier[0]['requirement_outcomes'][0]['requirement_id']
    previous = next(r for r in host['requirements'] if r['id'] == previous_id)
    current = next(r for r in host['requirements'] if r.get('request_root') and r['source_turn'] == request_id)
    assert 'direct_product_refs' not in previous  # unconfirmed projections retired
    if fault == 'missing_current_proofs':
        host.update(claims=[], artifacts=[], effects=[])
    elif fault == 'changed_original':
        previous['source_request'] = '只保留另一项已经修订的任务。'
    elif fault == 'not_continuation':
        current['source_request'] = '请另行分析另一问题。'
        current['business_context']['owner_id'] = current['id']
    carried = partial_delivery_refs(host, request_id, earlier)
    if fault:
        assert not carried
    else:
        assert set(carried) == {previous_id}
        row, = carried[previous_id]
        assert row['answer_id'] == earlier[0]['answer_id']
        expected = {kind: {p['ref'] for p in earlier[0]['published_products'] if p['kind'] == kind}
                    for kind in ('claim', 'artifact', 'effect')}
        assert len(expected['claim']) == 36 and len(expected['artifact']) == 6
        assert {kind: set(refs) for kind, refs in row['products'].items()} == dict(expected, artifact=set())
        # These exact archived graphs were exploratory. Their old appearance
        # remains historical data, and cannot confer current formal evidence.
        artifacts={a['id']:a for a in host['artifacts']}
        assert set(artifacts)==expected['artifact']
        assert all(a['target']['parameters']['purpose']=='exploratory' and a['sha256'].startswith('sha256:')
                   and a['path'].endswith('.html') for a in artifacts.values())
        assert {a['target']['dataset'] for a in artifacts.values()}=={f'M03-source-{i}' for i in range(1,7)}
        # No complete comparison/background product was invented or selected.
        assert row['products']['effect'] == []


@pytest.mark.parametrize('required_missing', [False, True])
def test_illegal_B_stays_rejected_while_actual_complete_or_missing_scope_controls_outcome(engine, required_missing):
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_n2_publication_simplification import ReceiptAuthor
    from tests.test_n2_request_delivery import RemainingReview, seed
    from tests.support.publication_runtime import published_refs
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    loop, _ = engine
    seed(loop)
    original = '报告orders记录数，并给出下一次读取失败时暂停发布、核对来源和权限通过后才恢复的条件建议。'
    complete = '本次只描述当前读取范围。若下次读取失败，暂停发布；只有来源与权限核对均通过后才恢复。'
    good = '本次只描述当前读取范围。' if required_missing else complete

    class Main(ReceiptAuthor):
        def __init__(self, *, authorization_permissions='none'):
            super().__init__([('start_analysis', {'datasets': ['orders']}),
                ('describe_dataset', {'name': 'orders', 'record_count': True})],
                lambda row: row.get('target', {}).get('statistic') == 'rows', [
                {'purpose': 'interpretation', 'text': good},
                {'purpose': 'conditional_action', 'runs': [
                    {'text': '失败则暂停，核对通过再恢复。'}, {'ref': 'foreign-excluded-proposal'}]}], authorization_permissions=authorization_permissions)
            self.repairs = []

        def chat(self, messages, system='', tools=None, **kwargs):
            definition = next((d for d in tools or []
                if 'repair_of' in d['parameters'].get('properties', {})), None)
            if definition is None:
                return super().chat(messages, system=system, tools=tools, **kwargs)
            feedback = json.loads(messages[-1]['content'])
            self.repairs.append(deepcopy(feedback))
            assert feedback['recovery_remaining'] == 0
            return Response(tool_calls=[ToolCall('illegal_once', 'submit_answer', {
                'repair_of': definition['parameters']['properties']['repair_of']['const'],
                'replacements': [{'content': {'text': '非法缺part_id。'}}, 'illegal-array-member']})])

    class Review(RemainingReview):
        def chat(self, messages, system='', **kwargs):
            response = super().chat(messages, system=system, **kwargs)
            if system == INSTRUCTIONS:
                view = json.loads(messages[-1]['content'])
                assert all('foreign-excluded-proposal' not in p.get('text', '') for p in view['parts'].values())
                document = json.loads(response.text)
                if required_missing:
                    # Independently known requested action is truly absent;
                    # no product's row-count limits supply pause/resume advice.
                    assert not any(complete in p.get('text', '') for p in view['parts'].values())
                    for slot, part in view['parts'].items():
                        if part['kind'] == 'request':
                            document['decisions'][slot] = {'disposition': 'gap',
                                'reason': '缺少读取失败时暂停及来源与权限核对通过后才恢复的条件建议。'}
                response = Response(text=json.dumps(document, ensure_ascii=False))
            return response

    main, reviewer = Main(authorization_permissions='all'), Review(authorization_permissions='all')
    loop.client, loop.auxiliary_llm_client = main, reviewer
    reviewer.review_originals.add(original)
    reviewer.review_texts.update([good])
    declare_review_original(loop,original=original)
    loop.run_turn_structured(original)
    answer = loop._accepted_answer
    assert answer and good in answer['body'] and '非法缺part_id' not in answer['body']
    assert len(main.repairs) == len(reviewer.wire) == 1
    assert answer['submission_trace']['recovery_failure']
    assert loop._turn_finalization_recovery_used
    assert any(c['value'] == 12 for c in answer['source_snapshot']['claims']
               if c['id'] in published_refs(answer, 'claim'))
    assert all(r['status'] == 'answered' for r in answer['requirement_outcomes']) is (not required_missing)
    assert read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])['body'] == answer['body']
