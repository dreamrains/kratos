"""Bounded witnesses for original R5 handoffs, not natural acceptance."""
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path

import pytest
from jsonschema import Draft7Validator

from tests.test_trusted_publication_semantics import engine
from tests.test_single_review_v8 import request, evaluate, row, operands, ratio_bindings
from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA, coverage_slots
from data_agent.agent.publication.historical_audit import review_view, json_review_schema
from data_agent.agent.publication.contracts import encode, digest
from data_agent.agent.publication.historical_review_contract import quantity_binding_schema, continuation_coverage_source
from data_agent.agent.publication.review_contract import quantity_atoms
from data_agent.agent.publication.answer_references import part_reference_catalog, public_reference_catalog

FIXTURE = Path('tests/fixtures/bounded-handoff-20261104')


def test_shared_operand_view_roundtrips_every_original_allowed_operand_and_atom():
    q = request('D7/D1约为18.2%。')
    q['parts'].append(dict(deepcopy(q['parts'][0]), part_id='independent_limit', text='D30仍未知。'))
    original = deepcopy(q)
    view = review_view(q)
    assert q == original and 'operand_catalogs' not in view
    for p in view['parts']:
        source = next(x for x in q['parts'] if x['part_id'] == p['part_id'])
        # Professional source selection needs this scoped directory even when
        # all literal quantities are already host-bound or absent.
        assert p['reference_catalog'] == public_reference_catalog(part_reference_catalog(q, source))
        assert p['quantity_atoms'] == quantity_atoms(q, source)
        assert 'operand_catalog' not in p and 'numeric_atoms' not in p
    from data_agent.agent.publication.audit import review_frame
    assert 'request_digest' not in view['response_contract']['properties']
    assert review_frame(q).request_digest == digest(encode(q))
    narrower = deepcopy(q)
    narrower['requirements'].append({'id': 'r2', 'source_turn': 'other', 'source_request': '独立限制。', 'claim_ids': []})
    narrower['parts'][1]['requirement_ids'] = ['r2']
    narrower['parts'][1]['claim_refs'] = []
    scoped = review_view(narrower)
    assert 'reference_catalog' in scoped['parts'][0]
    assert [(a['id'], a['literal'], a['number']) for a in scoped['parts'][1]['quantity_atoms']] == [('n0', '30', '30')]
    assert scoped['parts'][1]['quantity_coverage'] == 'explicit_only'
    assert scoped['parts'][1]['reference_catalog'] == public_reference_catalog(part_reference_catalog(narrower,narrower['parts'][1]))
    assert all(item.get('claim_id')!='curve' for item in scoped['parts'][1]['reference_catalog'].values())
    # Keep the visible D30 atom and prove that the actual foreign curve handle
    # cannot acquire authority in this independent part's narrower directory.
    foreign = next(ref for ref, item in part_reference_catalog(q, q['parts'][0]).items()
                   if item['kind'] == 'quantity' and item['claim_id'] == 'curve')
    assert list(Draft7Validator(quantity_binding_schema(narrower, narrower['parts'][1])).iter_errors(
        [{'token': 'n0', 'run': {'ref': foreign}}]))
    # Reference-sharing must not change the original accepting arithmetic path.
    result, status = evaluate(request('D7/D1约为18.2%。'),
                              {'part_0': row(request('D7/D1约为18.2%。'),
                                             quantity_bindings=ratio_bindings(request('D7/D1约为18.2%。')))})
    assert status == 'reviewed' and result['p']['disposition'] == 'accept'


def test_coordinate_schema_excludes_real_preview_scalar_but_keeps_legal_raw_and_curve_x():
    # Claim an actual coordinate quantity, distinct from the D1 label role.
    q = request('实际观测坐标为1，原值为0.55。')
    preview = {'id': 'preview', 'label': '真实预览', 'value': [{'day': 1, 'retention': .55}],
               'unit': None, 'scope': {'dataset': 'retention'}, 'target': {'tool': 'preview_data'}}
    q['claims'].insert(0, preview)
    q['parts'][0]['claim_refs'].insert(0, 'preview')
    catalog = part_reference_catalog(q, q['parts'][0])
    scalar = next(k for k, v in catalog.items() if v['kind']=='quantity' and v['claim_id'] == 'preview' and v['path'] == [0, 'day'])
    actual_x = next(k for k, v in catalog.items() if v['kind']=='coordinate' and v['claim_id']=='curve' and v['coordinate']['x']==1)
    schema = quantity_binding_schema(q, q['parts'][0])
    bad = [{'token': 'n0', 'run': {'ref': scalar, 'display': 'coordinate'}}]
    good = [{'token': 'n0', 'run': {'ref': actual_x}}]
    assert list(Draft7Validator(schema).iter_errors(bad))
    Draft7Validator(schema).validate(good)
    Draft7Validator(schema).validate([{'token': 'n0', 'run': {'ref': scalar}}])
    assert catalog[scalar]['coordinate'] is None and catalog[actual_x]['coordinate']['x'] == 1
    from data_agent.agent.publication.answer_references import compile_runs, verify_literal
    from data_agent.agent.publication.contracts import ContractError
    with pytest.raises(ContractError):
        compile_runs([{'ref':scalar,'display':'coordinate'}],catalog)
    scalar_proof=verify_literal({'ref':scalar},catalog,'1',context_text=q['parts'][0]['text'])
    coordinate_proof=verify_literal({'ref':actual_x},catalog,'1',context_text=q['parts'][0]['text'])
    assert scalar_proof['kind']=='quantity' and coordinate_proof['kind']=='coordinate'


@pytest.mark.parametrize('fault', ['none', 'withdrawn', 'foreign_owner', 'foreign_message', 'wrong_task'])
def test_original_short_continuation_has_exact_distinct_coverage_identity(fault):
    manifest = json.loads((FIXTURE / 'manifest.json').read_text('utf-8'))
    raw = (FIXTURE / 'continuation-source.json').read_bytes()
    assert 'sha256:' + hashlib.sha256(raw).hexdigest() == manifest['fixture_sha256']
    # Retain the immutable original fixture; exercise its same identity fields
    # in an explicitly authored current request, never a runtime v8 fallback.
    q = json.loads(raw)
    q['schema'] = AUDIT_REQUEST_SCHEMA
    current = next(p for p in q['parts'] if p['text'] == '好的，继续。')
    req = next(r for r in q['requirements'] if r['id'] in current['requirement_ids'])
    owner = next(r for r in q['requirements'] if r['id'] == req['business_context']['owner_id'])
    if fault == 'withdrawn': owner['withdrawn'] = True
    elif fault == 'foreign_owner': req['business_request']['owner_id'] = 'foreign'
    elif fault == 'foreign_message': req['business_request']['source_message_ref'] = 'foreign'
    elif fault == 'wrong_task': req['business_request']['arguments']['task_id'] = 'foreign'
    origin = continuation_coverage_source(q, current)
    if fault != 'none':
        assert origin is None  # No broadened original-text scope from an invalid binding.
        return
    assert origin['quote'] == '好的，继续。' and origin['text_sha256'] == digest(current['text'])
    roots = coverage_slots(q)
    assert roots[origin['business_coverage_slot']]['text'] == owner['source_request']
    slot = next(k for k, p in roots.items() if p['part_id'] == current['part_id'])
    wire = json_review_schema(q)['properties']['coverage']['properties'][slot]
    source = wire['properties']['obligation_checks']['items']['properties']['source']
    Draft7Validator(source).validate({'start':0,'end':len(current['text'])})
    assert list(Draft7Validator(source).iter_errors({'start':0,'end':len(owner['source_request'])}))
    assert review_view(q)['parts'][-1]['obligation_source'] == origin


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


def test_normal_http_native_short_continuation_preserves_real_products_cold_and_export(engine, monkeypatch, tmp_path):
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
        second = _events(http.post('/api/chat', json={'session_id': sid, 'message': '好的，继续。'}))
        assert [v['status'] for k, v in second if k == 'turn_end'] == ['completed']
        saved, answer = _saved(cfg, sid)
        assert answer['audit_status'] == 'reviewed'
        assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])
        values = [c['value'] for c in answer['source_snapshot']['claims']]
        assert 12 in values and 120 in values
        current = next(p for p in reviewer.audit_requests[-1]['parts'] if p['text'] == '好的，继续。')
        current_requirement = next(r for r in answer['source_snapshot']['requirements']
                                   if r['id'] in current['requirement_ids'])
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
        public_owner = next(r for r in reviewer.audit_requests[-1]['requirements'] if r['id'] == owner)
        assert public_owner['inherited_answer']['answer_id'] == first_answer['answer_id']
        assert public_owner['inherited_answer']['outcome'] == first_outcome
        assert all(owner not in p['requirement_ids'] for p in reviewer.audit_requests[-1]['parts'] if p.get('request_root'))
        assert first_path.read_bytes() == first_bytes
        assert runtime.read_answer(sid, first_ref) == first_answer
        assert follow.calls == ['continue_analysis']
        assert len(reviewer.authorization_requests) == len(reviewer.audit_requests) == 2
    result = _cold_refresh_export(cfg, sid, saved, answer)
    assert result['export']['status'] == 'exported'
    first_refreshed = [m for m in result['refresh']['messages'] if m.get('answer_ref') == first_ref]
    assert len(first_refreshed) == 1 and first_refreshed[0]['content'] == first_answer['body']
    assert first_path.read_bytes() == first_bytes
    assert counts['task_collect'] >= 2  # Includes the exact old shadow read above; not two current-owner reads.
    (tmp_path / 'actual-task-collect-baseline.json').write_text(json.dumps(counts), 'utf-8')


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
