"""Bounded witnesses for original R5 handoffs, not natural acceptance.

v6 migration (P4): the operand/coordinate directory boundaries are
witnessed on their live owners (part_reference_catalog + verify_literal /
compile_runs); the model-side quantity-binding schema and the historical
continuation-coverage reader retired with the old wire (continuation
identity is owned by the requirements/turns business suites). The two
normal-HTTP witnesses stay unchanged.
"""
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_publication_audit_view import host_reviews
from tests.test_single_review_v8 import request, operands
from data_agent.agent.publication.answer_references import part_reference_catalog, verify_literal

FIXTURE = Path('tests/fixtures/bounded-handoff-20261104')


def test_part_scoped_directories_keep_the_foreign_curve_handle_unusable():
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.live_review import scoped_request
    q = request('D7/D1约为18.2%。')
    q['parts'].append(dict(deepcopy(q['parts'][0]), part_id='independent_limit', text='D30仍未知。'))
    narrower = deepcopy(q)
    narrower['requirements'].append({'id': 'r2', 'source_turn': 'other', 'source_request': '独立限制。', 'claim_ids': []})
    narrower['parts'][1]['requirement_ids'] = ['r2']
    narrower['parts'][1]['claim_refs'] = []
    live = scoped_request(dict(narrower, answer_context={'nodes': []}))
    # The independent part's evidence scope never includes the foreign curve.
    assert live['parts'][1].get('review_claim_refs', live['parts'][1]['claim_refs']) == []
    catalog = part_reference_catalog(narrower, narrower['parts'][1])
    foreign = next(ref for ref, item in part_reference_catalog(q, q['parts'][0]).items()
                   if item['kind'] == 'quantity' and item['claim_id'] == 'curve')
    assert all(item.get('claim_id') != 'curve' for item in catalog.values())
    with pytest.raises(ContractError):
        verify_literal({'ref': foreign}, catalog, '18.2%', context_text=narrower['parts'][1]['text'])
    # Reference-sharing must not change the original accepting arithmetic path.
    from tests.support.audit_return import bind, document, review_parts
    original = scoped_request(dict(request('D7/D1约为18.2%。'), answer_context={'nodes': []}))
    raw = document(original, [{'part_id': 'p', 'disposition': 'accept', 'reason': 'Fixed ratio witness.'}])
    result, status = review_parts(original, lambda actual: bind(actual, raw))
    assert status == 'reviewed' and result['p']['disposition'] == 'accept'
    assert result['p']['host_bindings'][-1]['proof']['operation'] == 'ratio'


def test_coordinate_directory_excludes_real_preview_scalar_but_keeps_curve_x():
    # Claim an actual coordinate quantity, distinct from the D1 label role.
    q = request('实际观测坐标为1，原值为0.55。')
    preview = {'id': 'preview', 'label': '真实预览', 'value': [{'day': 1, 'retention': .55}],
               'unit': None, 'scope': {'dataset': 'retention'}, 'target': {'tool': 'preview_data'}}
    q['claims'].insert(0, preview)
    q['parts'][0]['claim_refs'].insert(0, 'preview')
    catalog = part_reference_catalog(q, q['parts'][0])
    scalar = next(k for k, v in catalog.items() if v['kind']=='quantity' and v['claim_id'] == 'preview' and v['path'] == [0, 'day'])
    actual_x = next(k for k, v in catalog.items() if v['kind']=='coordinate' and v['claim_id']=='curve' and v['coordinate']['x']==1)
    from data_agent.agent.publication.answer_references import compile_runs
    from data_agent.agent.publication.contracts import ContractError
    assert catalog[scalar]['coordinate'] is None and catalog[actual_x]['coordinate']['x'] == 1
    with pytest.raises(ContractError):
        compile_runs([{'ref':scalar,'display':'coordinate'}],catalog)
    scalar_proof=verify_literal({'ref':scalar},catalog,'1',context_text=q['parts'][0]['text'])
    coordinate_proof=verify_literal({'ref':actual_x},catalog,'1',context_text=q['parts'][0]['text'])
    assert scalar_proof['kind']=='quantity' and coordinate_proof['kind']=='coordinate'


def test_continuation_fixture_bytes_remain_readable():
    manifest = json.loads((FIXTURE / 'manifest.json').read_text('utf-8'))
    raw = (FIXTURE / 'continuation-source.json').read_bytes()
    assert 'sha256:' + hashlib.sha256(raw).hexdigest() == manifest['fixture_sha256']
    q = json.loads(raw)
    current = next(p for p in q['parts'] if p['text'] == '好的，继续。')
    req = next(r for r in q['requirements'] if r['id'] in current['requirement_ids'])
    owner = next(r for r in q['requirements'] if r['id'] == req['business_context']['owner_id'])
    assert req['business_request'] == {'action': 'continue_analysis', 'owner_id': owner['id'],
        'source_message_ref': req['source_turn'], 'arguments': {'task_id': owner['id']}}
    # Continuation identity (withdrawn owner / foreign owner / message / task)
    # is adjudicated by the requirements/turns business-owner suites; the
    # sealed bytes stay readable as the original record.


def _upload(http):
    raw = (FIXTURE / 'M01-sales.csv').read_bytes()
    ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'M01-sales.csv')},
                       content_type='multipart/form-data')
    assert ticket.status_code == 200
    value = ticket.get_json()
    assert value['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
    return value


def _saved(cfg, sid):
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    saved = next(m for m in reversed(load_session(sid)['messages']) if m.get('answer_id'))
    answer = read_answer(sid, saved['answer_ref'])
    assert saved['content'] == answer['body'] and saved['answer_id'] == answer['answer_id']
    return saved, answer


def test_normal_http_native_short_continuation_preserves_real_products_cold_and_export(engine, monkeypatch, tmp_path, host_reviews,no_retired_intent_decision):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_shared_contract_normal_chains import _app, _events, _cold_refresh_export
    from data_agent.agent.publication import runtime
    _, cfg = engine
    main = _NativeProductModel('', 'orders', 'describe_dataset',
        {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']}, [], expected_result_available=True)
    reviewer = _NativeProductModel('', None, None, {}, [], expected_root_kind='result', expected_result_available=True)
    app, manager = _app(main, reviewer)
    original_collect = runtime.collect_products
    counts = {'task_collect': 0, 'other_collect': 0}
    def observed(*args, **kwargs):
        import sys
        parent = sys._getframe(1).f_code.co_name
        counts['task_collect' if parent == '_task_delivery_projection' else 'other_collect'] += 1
        return original_collect(*args, **kwargs)
    monkeypatch.setattr(runtime, 'collect_products', observed)
    sid = 'bounded_native_continuation'
    with app.test_client() as http:
        main.ticket = _upload(http)
        first = _events(http.post('/api/chat', json={'session_id': sid,
            'message': '加载附件为orders；给出记录数和amount合计，保留未知单位与限制。', 'uploads': [main.ticket]}))
        assert [v['status'] for k, v in first if k == 'turn_end'] == ['completed']
        active = manager.get(sid)
        owner = active.context.analysis_state.active_business_requirement_id
        assert owner
        first_saved, first_answer = _saved(cfg, sid)
        first_ref = deepcopy(first_saved['answer_ref'])
        first_path = cfg.sessions_resolved / sid / first_ref['path']
        first_bytes = first_path.read_bytes()
        first_requirement = next(r for r in first_answer['source_snapshot']['requirements'] if r['id'] == owner)
        first_outcome = next(o for o in first_answer['requirement_outcomes'] if o['requirement_id'] == owner)
        assert first_outcome['status'] == 'answered' and first_answer['audit_status'] == 'reviewed'
        assert first_requirement['source_request'] == '加载附件为orders；给出记录数和amount合计，保留未知单位与限制。'
        # Replay the exact old method on the same real state. A task with no
        # owning receipt must still be {}, but need not reconstruct all other
        # products before proving that refusal. Successful tasks remain fresh.
        from data_agent.agent.context import use_agent_context
        from data_agent.session.task_manager import task_manager
        import importlib
        task_module = importlib.import_module('data_agent.session.task_manager')
        import time
        receipt = next(r for r in active.context.analysis_state.tool_receipts
                       if r.get('tool_name') == 'describe_dataset')
        task = task_manager.get(receipt['task_id'])
        assert task and task['status'] == 'completed' and task['completed_by'] == 'verified_deliveries'
        assert task['analysis_plan_id'] == receipt['plan_id'] and task['step_id'] == receipt['step_id']
        assert task['plan_sha256'] == receipt['plan_sha256'] and task['id'] == receipt['task_id']
        assert counts['task_collect'] >= 1
        unowned = dict(deepcopy(task), id=task['id'] + 1000000)
        baseline = (FIXTURE / 'task_projection.before.py.txt').read_bytes()
        manifest = json.loads((FIXTURE / 'manifest.json').read_text('utf-8'))
        assert 'sha256:' + hashlib.sha256(baseline).hexdigest() == manifest['task_projection_before_fixture_sha256']
        namespace = dict(vars(task_module))
        exec(compile(baseline, 'exact-before-task-projection', 'exec'), namespace)
        costs = {}
        with use_agent_context(active.context):
            for name, method in [('before', namespace['_task_delivery_projection']),
                                 ('current', type(task_manager)._task_delivery_projection)]:
                count = counts['task_collect']
                started = time.perf_counter()
                value = method(task_manager, unowned)
                costs[name] = {'seconds': time.perf_counter() - started,
                               'actual_full_collect_calls': counts['task_collect'] - count}
                assert value == {}
        assert costs['before']['actual_full_collect_calls'] == 1
        assert costs['current']['actual_full_collect_calls'] == 0
        (tmp_path / 'task-projection-same-input-cost.json').write_text(json.dumps(costs), 'utf-8')
        follow = _NativeProductModel('', None, None, {}, [], expected_root_kind='result',
            expected_result_available=True, preparatory_calls=[('continue_analysis', {'task_id': owner})])
        active.client = follow
        review_count = len(reviewer.audit_requests)
        host_review_count = len(host_reviews)
        second = _events(http.post('/api/chat', json={'session_id': sid, 'message': '好的，继续。'}))
        assert [v['status'] for k, v in second if k == 'turn_end'] == ['completed']
        saved, answer = _saved(cfg, sid)
        assert answer['audit_status'] == 'not_applicable'
        assert len(reviewer.audit_requests) == review_count
        assert len(host_reviews) == host_review_count
        assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])
        values = [c['value'] for c in answer['source_snapshot']['claims']]
        assert 12 in values and 120 in values
        current_requirement = next(r for r in answer['source_snapshot']['requirements']
                                   if r['source_request'] == '好的，继续。')
        assert current_requirement['id'] != owner
        assert current_requirement['business_context']['owner_id'] == owner
        assert current_requirement['business_request'] == {
            'action': 'continue_analysis', 'arguments': {'task_id': owner},
            'owner_id': owner, 'source_message_ref': current_requirement['source_turn']}
        inherited = next(r for r in answer['source_snapshot']['requirements'] if r['id'] == owner)['inherited_answer']
        assert answer['answer_id'] != first_answer['answer_id']
        assert inherited['answer_ref'] == first_ref and inherited['reply_id'] == first_saved['reply_id']
        assert inherited['business_requirement_id'] == inherited['requirement_id'] == owner
        assert inherited['source_turn'] == first_requirement['source_turn']
        assert inherited['source_snapshot_digest'] == first_answer['snapshot_digest']
        assert inherited['outcome'] == first_outcome
        # Compare actual inherited support to the original accepted AA; never
        # manufacture a new grant or ask the reviewer to re-prove old receipts.
        original_support = [t for t in first_answer['render_trace']
                            if owner in t.get('requirement_ids', []) and t['disposition'] == 'accepted']
        assert original_support and len(inherited['support']) == len(original_support)
        assert {(p['kind'], p['ref']) for p in inherited['products']} == {
            (t['kind'], t['ref']) for t in original_support if t['kind'] in {'claim', 'artifact', 'effect'}}
        for support, original in zip(inherited['support'], original_support):
            assert all(support[key] == original.get(key) for key in ('part_id', 'kind', 'ref', 'start', 'end'))
            assert support['rendered_sha256'] == (digest(original['rendered_text'])
                if original.get('rendered_text') is not None else None)
            assert support.get('obligation_checks', []) == original.get('obligation_checks', [])
        inherited_trace = next(t for t in answer['render_trace'] if t['kind'] == 'inherited_requirement' and t['ref'] == owner)
        assert inherited_trace['disposition'] == 'accepted' and inherited_trace['inherited_answer'] == inherited
        assert inherited_trace['start'] is None and inherited_trace['end'] is None and inherited_trace['rendered_text'] is None
        public_owner = next(r for r in answer['source_snapshot']['requirements'] if r['id'] == owner)
        assert public_owner['inherited_answer']['answer_ref']['answer_id'] == first_answer['answer_id']
        assert public_owner['inherited_answer']['outcome'] == first_outcome
        assert first_path.read_bytes() == first_bytes
        assert runtime.read_answer(sid, first_ref) == first_answer
        assert follow.calls == ['continue_analysis']
        assert len(reviewer.authorization_requests) == 2
        assert len(reviewer.audit_requests) == 1
    result = _cold_refresh_export(cfg, sid, saved, answer)
    assert result['export']['status'] == 'exported'
    first_refreshed = [m for m in result['refresh']['messages'] if m.get('answer_ref') == first_ref]
    assert len(first_refreshed) == 1 and first_refreshed[0]['content'] == first_answer['body']
    assert first_path.read_bytes() == first_bytes
    assert counts['task_collect'] >= 2  # Includes the exact old shadow read above; not two current-owner reads.
    (tmp_path / 'actual-task-collect-baseline.json').write_text(json.dumps(counts), 'utf-8')


from data_agent.agent.publication.contracts import digest


def test_completed_continuation_cannot_answer_new_unobserved_work(engine,no_retired_intent_decision):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.runtime import read_answer
    loop, _ = engine
    from tests.test_native_business_contracts import seed
    seed(loop)
    first = _NativeProductModel('', 'orders', 'describe_dataset',
        {'name':'orders','record_count':True,'sum_columns':['amount']}, [],
        expected_result_available=True)
    loop.client = first
    loop.auxiliary_llm_client = first
    loop.run_turn_structured('报告orders记录数与amount合计，保留单位未知与观察限制。')
    owner = loop.context.analysis_state.active_business_requirement_id
    old_ref = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    old = read_answer(loop.session_id, old_ref)
    assert owner and all(row['status']=='answered' for row in old['requirement_outcomes'])
    follow = _NativeProductModel('', None, None, {}, [], expected_result_available=True,
        preparatory_calls=[('continue_analysis', {'task_id':owner})])
    loop.client = follow
    loop.auxiliary_llm_client = follow
    loop.run_turn_structured('好的，继续；还要交付尚未观察的未来月份结果。')
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    current = next(r for r in answer['source_snapshot']['requirements'] if r['id']!=owner and r.get('request_root'))
    outcome = next(r for r in answer['requirement_outcomes'] if r['requirement_id']==current['id'])
    assert outcome['status']!='answered'
    assert not any(t['kind']=='continuation' and t['ref']==current['id'] for t in answer['render_trace'])
    assert follow.calls==['continue_analysis']
    assert read_answer(loop.session_id, old_ref)==old


def test_duplicate_refusal_finalizes_existing_results_without_retry_or_budget_reset(engine, tmp_path):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_shared_contract_normal_chains import _app, _events, _cold_refresh_export
    _, cfg = engine
    from dataclasses import asdict
    from data_agent.agent.execution_control import ToolExecutionBudget
    class Main(_NativeProductModel):
        stopped_on_refusal = False
        def observe_budget(self):
            state = manager.get(sid).context.turn_state
            if not hasattr(self, 'budget_samples'):
                self.budget_samples = []
                self.initial_state, self.initial_budget = state, state.budget
            self.budget_samples.append({'same_state': state is self.initial_state,
                'same_budget': state.budget is self.initial_budget, 'budget': asdict(state.budget),
                'tool_calls': state.tool_calls, 'chart_calls': state.chart_calls,
                'fallback_calls': state.fallback_calls, 'call_order': list(state._call_order),
                'receipt_ids': list(state.tool_receipt_ids), 'successful_calls': sorted(state.successful_calls)})
        def chat(self, messages, system='', tools=None, **kw):
            self.observe_budget()
            if any(m.get('role') == 'tool' and 'Low-value duplicate tool call for preview_data' in str(m.get('content'))
                   for m in messages):
                self.stopped_on_refusal = True
                self.actions = []  # One authored final proposal using already public products.
            return super().chat(messages, system=system, tools=tools, **kw)
    main = Main('', 'orders', None, {}, [], expected_root_kind='result', expected_result_available=True,
        preparatory_calls=[('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']}),
            ('preview_data', {'name': 'orders', 'n': 3}), ('preview_data', {'name': 'orders', 'n': 3}),
            ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})])
    reviewer = _NativeProductModel('', None, None, {}, [], expected_root_kind='result', expected_result_available=True)
    app, manager = _app(main, reviewer)
    sid = 'bounded_refusal_finalization'
    with app.test_client() as http:
        main.ticket = _upload(http)
        response = http.post('/api/chat', json={'session_id': sid,
            'message': '加载附件为orders，计算记录数和amount合计；不补算已拒绝的工具提议。', 'uploads': [main.ticket]})
        (tmp_path / 'refusal-sse.original.txt').write_bytes(response.get_data())
        main.observe_budget()
        (tmp_path / 'refusal-budget.original.json').write_text(json.dumps(main.budget_samples), 'utf-8')
        events = _events(response)
        assert [v['status'] for k, v in events if k == 'turn_end'] == ['completed']
        issue = next(v for k, v in events if k == 'tool_issue' and v['code'] == 'execution_guard')
        assert issue['name'] == 'preview_data' and issue['tool_call_id']
        source = cfg.sessions_resolved / sid / 'conversation.json'
        assert source.resolve().is_relative_to((cfg.sessions_resolved / sid).resolve())
        raw = source.read_bytes()
        (tmp_path / 'refusal-conversation.original.json').write_bytes(raw)
        messages = json.loads(raw)
        rejected = [m for m in messages if m.get('role') == 'tool'
                    and m.get('tool_call_id') == issue['tool_call_id']]
        assert len(rejected) == 1
        internal_issue = rejected[0]['tool_issue']
        assert internal_issue['code'] == issue['code']
        assert internal_issue['recoverability'] == 'finalize'
        assert not [v for k, v in events if k == 'error']
        loop = manager.get(sid)
        assert loop._turn_finalization_mode and loop._turn_budget_exhaustion['code'] == 'execution_guard'
        samples = main.budget_samples
        assert samples[0]['budget'] == asdict(ToolExecutionBudget(profile='analysis'))
        assert samples[0]['tool_calls'] == 0 and samples[0]['receipt_ids'] == []
        assert all(s['same_state'] and s['same_budget'] and s['budget'] == samples[0]['budget'] for s in samples)
        for prior, current in zip(samples, samples[1:]):
            assert all(current[key] >= prior[key] for key in ('tool_calls', 'chart_calls', 'fallback_calls'))
            assert current['call_order'][:len(prior['call_order'])] == prior['call_order']
            assert current['receipt_ids'][:len(prior['receipt_ids'])] == prior['receipt_ids']
            assert set(prior['successful_calls']) <= set(current['successful_calls'])
        receipts = loop.context.analysis_state.tool_receipts
        assert samples[-1]['call_order'] == ['tool_search', 'load_data', 'start_analysis', 'describe_dataset', 'preview_data']
        assert samples[-1]['tool_calls'] == len(receipts) == 5
        assert samples[-1]['receipt_ids'] == [r['id'] for r in receipts]
        assert [r['tool_name'] for r in receipts] == samples[-1]['call_order']
        assert main.stopped_on_refusal and main.calls.count('preview_data') == 2
        assert main.calls.count('describe_dataset') == 1
        assert len(reviewer.authorization_requests) == len(reviewer.audit_requests) == 1
        saved, answer = _saved(cfg, sid)
        values = [c['value'] for c in answer['source_snapshot']['claims']]
        assert 12 in values and 120 in values
        assert any('duplicate tool call' in str(m.get('content')) for m in loop.messages if m.get('role') == 'tool')
    cold = _cold_refresh_export(cfg, sid, saved, answer)
    (tmp_path / 'refusal-tail-qualified.json').write_text(json.dumps({
        'answer_id': answer['answer_id'], 'answer_ref': saved['answer_ref'],
        'body_sha256': 'sha256:' + hashlib.sha256(answer['body'].encode()).hexdigest(),
        'cold': cold, 'budget_samples': samples, 'actual_receipts': receipts}, ensure_ascii=False), 'utf-8')
