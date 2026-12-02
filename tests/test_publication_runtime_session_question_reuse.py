"""Confirmation reuse, current upload scope, and original follow-up delivery."""
from data_agent.agent.confirmation import runtime as confirmation_runtime

import hashlib
import io
import json
from copy import deepcopy

import pytest

from data_agent.agent.publication.contracts import encode

from tests.support.publication_runtime import (
    _NativeProductModel,
    read_sse_events as _askq_events,
)
from tests.support.session_publication import (
    _comparison_products,
    _s3_assert_exact_evidence,
)
from tests.test_shared_contract_normal_chains import engine as http_engine


def _s3_original_comparison_product(claim,dataset,path,kind,quantity=None):
 """Locate the original native product by its actual receipt and result path."""
 target=claim.get('target',{});product=target.get('business_product',{});basis=claim.get('basis_refs',[])
 return (target.get('tool')=='compare_periods' and target.get('dataset')==dataset
     and claim.get('scope',{}).get('dataset')==dataset and len(basis)==1
     and basis[0].get('tool_name')=='compare_periods' and basis[0].get('result_path')==path
     and product.get('kind')==kind and product.get('metrics')==['amount']
     and product.get('parameters',{}).get('comparison_output')==('comparison' if kind=='table' else 'measurement')
     and (quantity is None or product.get('quantity')==quantity))


@pytest.mark.parametrize('restart', [False, True])
def test_s3_normal_auto_window_answer_then_equivalent_followup_is_not_suspended(http_engine, monkeypatch, restart):
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    _, cfg = http_engine
    first_text = '加载上传数据并将其命名为experiment，比较amount的变化；由我选择比较范围。'
    followup = '再次比较experiment的amount，沿用同一比较范围。'
    params = {'comparison_date_col': 'day', 'comparison_dimensions': [], 'comparison_formulas': {}, 'period_a': '2026-10-01~2026-10-07', 'period_b': '2026-10-08~2026-10-14', 'comparison_output': 'comparison'}
    specs = [{'kind': 'table', 'scope': {'datasets': ['experiment'], 'metrics': ['amount'], 'parameters': params}}]

    class Model(_NativeProductModel):
        second = False

        def chat(self, messages, system='', tools=None, **kw):
            if self.second and '</accepted_answer_contract>\n' in system:
                from tests.support.rewrite_author import read_first
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                reference, = view['answer_slots'].values()
                assert reference == self.first_id
                read = read_first(view, messages)
                if read:
                    return read
            return super().chat(messages, system=system, tools=tools, **kw)
    question = {'question': '请选择experiment的比较范围。', 'confirmation_type': 'time_window', 'blocking_reason': '两期窗口决定比较量，原请求尚未选择。', 'options': [{'label': '10月1—7日对比10月8—14日', 'value': 'last_7_vs_previous_7'}, {'label': '仅按前四日与后四日比较', 'value': 'four_days'}]}
    model = Model(first_text, 'experiment', 'compare_periods', {'name': 'experiment', 'date_col': 'day', 'metrics': 'amount', 'period_a': params['period_a'], 'period_b': params['period_b']}, specs, [('ask_user_question', question)], product_filters=_comparison_products('experiment'))
    model.review_originals.update((first_text, followup))
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    manager = factory()
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'auto_window_' + str(restart)
    raw = ('day,amount\n' + ''.join((f'2026-10-{i:02d},{(10 if i <= 7 else 20)}\n' for i in range(1, 15)))).encode()
    events = lambda response: [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'experiment.csv')}, content_type='multipart/form-data').get_json()
        model.ticket = ticket
        first = events(http.post('/api/chat', json={'session_id': sid, 'message': first_text, 'uploads': [ticket]}))
        detail = http.get('/api/sessions/' + sid).get_json()
        active = detail.get('active_confirmation')
        assert active and active['confirmation_type'] == 'time_window', {'events': first, 'detail': detail}
        assert active['question'] == question['question']
        resumed = events(http.post('/api/chat/resume', json={'session_id': sid, 'confirmation_id': active['confirmation_id'], 'expected_version': active['version'], 'idempotency_key': 'window_once', 'user_response': 'last_7_vs_previous_7'}))
        saved_first = load_session(sid)
        accepted_first = read_answer(sid, saved_first['messages'][-1]['answer_ref'])
        assert accepted_first['requirement_outcomes'][0]['status'] == 'answered', resumed
        if restart:
            manager = factory()
            app.config['agent_manager'] = manager
        model.first_id = accepted_first['answer_id']
        model.second = True
        second = events(http.post('/api/chat', json={'session_id': sid, 'message': followup}))
        refreshed = http.get('/api/sessions/' + sid).get_json()
        trust = http.get('/api/sessions/'+sid+'/replies/'+next(m['reply_id'] for m in reversed(load_session(sid)['messages']) if m.get('answer_ref'))+'/evidence').get_json()
    saved = load_session(sid)
    loop = manager.get(sid)
    last = next((m for m in reversed(saved['messages']) if m.get('answer_ref')), None)
    answer = read_answer(sid, last['answer_ref']) if last else None
    _s3_assert_exact_evidence(trust, answer)
    out = Path(os.environ.get('DATA_AGENT_S3_ASK_EVIDENCE', str(cfg.sessions_resolved / 'evidence')))
    out.mkdir(parents=True, exist_ok=True)
    (out / ('normal_auto_window_' + str(restart) + '.json')).write_text(json.dumps({'raw_hex': raw.hex(), 'ticket': ticket, 'first': first, 'active': active, 'resumed': resumed, 'second': second, 'saved': saved, 'refreshed': refreshed, 'trust': trust, 'answer': answer, 'first_answer': accepted_first, 'state': loop.context.analysis_state.to_dict(), 'calls': model.calls, 'provider_calls': 0}, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    assert not [e for e in second if e[0] in {'suspended', 'error'}], second
    assert len([e for e in second if e[0] == 'turn_end']) == 1
    assert [e[1]['status'] for e in second if e[0] == 'turn_end'] == ['completed']
    assert refreshed['active_confirmation'] is None
    assert answer['body'] == last['content'] and all((r['status'] == 'answered' for r in answer['requirement_outcomes']))
    original_ref = saved_first['messages'][-1]['answer_ref']
    assert read_answer(sid, original_ref) == accepted_first
    original_products = {c['id'] for c in accepted_first['source_snapshot']['claims']}
    current_products = {c['id'] for c in trust['claims']}
    assert current_products and current_products <= original_products
    assert any(isinstance(c['value'], dict) and c['value'].get('amount', {}).get('exact_aggregates')
               == {'period_a': 70, 'period_b': 140, 'diff': 70} for c in trust['claims'])
    assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'compare_periods']) == 1


@pytest.mark.parametrize('restart', [False, True])
@pytest.mark.parametrize('mode', ['zero_version', 'old_version', 'future_version', 'conflict_same_key', 'conflict_new_key', 'write_before_applying', 'write_after_resolved', 'legacy_collision'])
def test_s3_r07_normal_http_conflict_old_version_and_recovery_fault(http_engine, tmp_path, monkeypatch, restart, mode):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.confirmation.actions import ResolutionActionRegistry
    _, cfg = http_engine
    content = '加载上传数据并将其命名为experiment，比较amount的变化；由我选择比较范围。'
    params = {'comparison_date_col': 'day', 'comparison_dimensions': [], 'comparison_formulas': {}, 'period_a': '2026-10-01~2026-10-07', 'period_b': '2026-10-08~2026-10-14', 'comparison_output': 'comparison'}
    specs = [{'kind': 'table', 'scope': {'datasets': ['experiment'], 'metrics': ['amount'], 'parameters': params}}]
    model = _NativeProductModel(content, 'experiment', 'compare_periods', {'name': 'experiment', 'date_col': 'day', 'metrics': 'amount', 'period_a': params['period_a'], 'period_b': params['period_b']}, specs, product_filters=_comparison_products('experiment'))
    model.actions.insert(0, ('ask_user_question', {'question': '请选择experiment的比较窗口。', 'confirmation_type': 'time_window', 'blocking_reason': '当前原请求未指定两期范围。', 'options': [{'label': '近七日对比前七日', 'value': 'last_7_vs_previous_7'}, {'label': '近三十日对比前三十日', 'value': 'last_30_vs_previous_30'}]}))
    model.review_originals.add(content)
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    manager = factory()
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'r07_' + hashlib.sha256((mode + '_' + str(restart)).encode('utf-8')).hexdigest()[:8]
    raw = ('day,amount\n' + ''.join((f'2026-10-{i:02d},{(10 if i <= 7 else 20)}\n' for i in range(1, 15)))).encode()
    out = tmp_path
    stem = f'r07_normal_{mode}_{restart}'
    capture = {'mode': mode, 'restart': restart, 'raw_hex': raw.hex(), 'provider_calls': 0}
    action_calls = []
    apply = ResolutionActionRegistry.apply

    def observed_apply(self, name, context, answer, resolution_id):
        if context.session_id == sid:
            action_calls.append({'action': name, 'answer': answer, 'resolution_id': resolution_id})
        return apply(self, name, context, answer, resolution_id)
    monkeypatch.setattr(ResolutionActionRegistry, 'apply', observed_apply)

    def save():
        capture.update(saved=load_session(sid), calls=list(model.calls), action_calls=list(action_calls))
        (out / (stem + '.json')).write_text(json.dumps(capture, ensure_ascii=False, indent=2, default=str), encoding='utf-8')

    def payload(active, key='answer_once', response='last_7_vs_previous_7'):
        return {'session_id': sid, 'confirmation_id': active['confirmation_id'], 'expected_version': active['version'], 'idempotency_key': key, 'user_response': response}
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'experiment.csv')}, content_type='multipart/form-data').get_json()
        model.ticket = ticket
        capture['ticket'] = ticket
        first = _askq_events(http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]}))
        capture['first'] = first
        active = http.get('/api/sessions/' + sid).get_json()['active_confirmation']
        assert active, first
        loop = manager.get(sid)
        record = confirmation_runtime.confirmation_service(loop).get(sid, active['confirmation_id'])
        capture['original_record'] = record.to_dict()
        assert record.question == '请选择experiment的比较窗口。'
        assert record.confirmation_id == active['confirmation_id']
        events_path = cfg.sessions_resolved / sid / 'confirmations/events.jsonl'
        before = events_path.read_bytes()
        calls_before = list(model.calls)
        if restart:
            manager = factory()
            app.config['agent_manager'] = manager
        if mode.startswith('conflict') or mode == 'legacy_collision':
            completed = _askq_events(http.post('/api/chat/resume', json=payload(active)))
            capture['completed'] = completed
            original_saved = load_session(sid)
            accepted = next((m for m in reversed(original_saved['messages']) if m.get('answer_ref')))
            original_answer = read_answer(sid, accepted['answer_ref'])
            before = events_path.read_bytes()
            calls_before = list(model.calls)
            action_before = list(action_calls)
            bad = payload(active, 'answer_once' if mode == 'conflict_same_key' else 'different_key', 'last_30_vs_previous_30')
        elif mode.endswith('version'):
            bad = payload(active, 'stale_answer')
            bad['expected_version'] = {'zero_version': 0, 'old_version': active['version'] - 1, 'future_version': active['version'] + 1}[mode]
            action_before = list(action_calls)
        else:
            append = ConfirmationStore.append
            fired = []
            target = 'applying' if mode == 'write_before_applying' else 'resolved'

            def injected(store, event):
                if store.session_id == sid and event.event_type == target and (not fired):
                    fired.append(event.event_id)
                    if mode == 'write_after_resolved':
                        append(store, event)
                    raise OSError('original confirmation event write failure ' + mode)
                return append(store, event)
            monkeypatch.setattr(ConfirmationStore, 'append', injected)
            bad = payload(active)
            action_before = list(action_calls)
        rejected = _askq_events(http.post('/api/chat/resume', json=bad))
        capture['rejected'] = rejected
        if mode.startswith('write_'):
            monkeypatch.setattr(ConfirmationStore, 'append', append)
        capture['record_after_rejected'] = confirmation_runtime.confirmation_service(manager.get(sid)).get(sid, active['confirmation_id']).to_dict()
        capture['before_events_hex'] = before.hex()
        capture['after_rejected_events_hex'] = events_path.read_bytes().hex()
        save()
        assert [d['status'] for e, d in rejected if e == 'turn_end'] == ['failed'], 'A stale/conflicting/faulted response cannot report completed.'
        assert model.calls == calls_before
        if not mode.startswith('write_'):
            assert action_calls == action_before and events_path.read_bytes() == before
        if mode.startswith('conflict') or mode == 'legacy_collision':
            conflict_history = load_session(sid)['messages']
            assert conflict_history[:len(original_saved['messages'])] == original_saved['messages']
            tail = conflict_history[len(original_saved['messages']):]
            assert len(tail) == 2
            assert tail[0]['role'] == 'system' and tail[0].get('execution_internal') is True
            assert isinstance(tail[0].get('execution_error'), dict) and tail[0]['execution_error'].get('turn_id') and tail[0]['execution_error'].get('messages')
            assert tail[1]['role'] == 'assistant'
            from data_agent.session.public_messages import public_messages
            before_public = public_messages(original_saved['messages'], sid)
            after_public = public_messages(conflict_history, sid)
            assert after_public[:-1] == before_public and after_public[-1]['role'] == 'assistant'
            assert '执行失败' in conflict_history[-1]['content'] and (not conflict_history[-1].get('answer_ref'))
            assert read_answer(sid, accepted['answer_ref']) == original_answer
            assert conflict_history[-1]['reply_id'] != accepted['reply_id'], 'A failed execution notice must not share the original AcceptedAnswer reply identity.'
        if mode == 'legacy_collision':
            from data_agent.session.history import save_session, load_canonical_history
            legacy = deepcopy(load_session(sid)['messages'])
            legacy[-1]['reply_id'] = accepted['reply_id']
            save_session(legacy, session_id=sid)
            manager.get(sid).messages = deepcopy(legacy)
            frozen = load_canonical_history(sid)
            capture['historical_before'] = {'messages': frozen.messages, 'sha256': frozen.sha256}
            history_files = {p.name: p.read_bytes().hex() for p in (cfg.sessions_resolved / sid).glob('conversation.*')}
            capture['historical_files_before'] = history_files
            capture['original_answer_bytes'] = (cfg.sessions_resolved / sid / accepted['answer_ref']['path']).read_bytes().hex()
            capture['historical_events_before'] = events_path.read_bytes().hex()
            projected = http.get('/api/sessions/' + sid).get_json()
            capture['historical_projection'] = projected
            save()
            assert load_canonical_history(sid).sha256 == frozen.sha256
            assert projected['messages'][-1]['reply_id'] != accepted['reply_id'] and projected['messages'][-1]['reply_id'].startswith('legacy_')
        if restart:
            manager = factory()
            app.config['agent_manager'] = manager
        resumed = _askq_events(http.post('/api/chat/resume', json=payload(active)))
        capture['resumed'] = resumed
        save()
        if mode == 'write_before_applying':
            assert [d['status'] for e, d in resumed if e == 'turn_end'] == ['failed']
            assert not action_calls and model.calls == calls_before
            assert not manager.get(sid).context.analysis_state.accepted_answers
            assert confirmation_runtime.confirmation_service(manager.get(sid)).get(sid, active['confirmation_id']).status.value == 'response_received'
            capture['recovery_scope'] = 'fail-closed orphan preserved; automatic completion is not assessed'
            save()
            return
        if mode == 'write_after_resolved':
            record = confirmation_runtime.confirmation_service(manager.get(sid)).get(sid, active['confirmation_id'])
            assert len(fired) == 1 and record.status.value == 'resolved' and (record.response == 'last_7_vs_previous_7')
            assert len(action_calls) == 1 and model.calls == calls_before and (model.calls.count('compare_periods') == 0)
            assert [d['status'] for e, d in resumed if e == 'turn_end'] == ['failed']
            closed_events = events_path.read_bytes()
            continuation = encode(record.to_dict()['continuation_context'])
            replay = _askq_events(http.post('/api/chat/resume', json=payload(active)))
            capture['replay'] = replay
            assert [d['status'] for e, d in replay if e == 'turn_end'] == ['failed']
            assert model.calls == calls_before and len(action_calls) == 1 and (events_path.read_bytes() == closed_events)
            assert encode(confirmation_runtime.confirmation_service(manager.get(sid)).get(sid, active['confirmation_id']).to_dict()['continuation_context']) == continuation
            assert not manager.get(sid).context.analysis_state.accepted_answers
            assert not any((m.get('answer_ref') for m in load_session(sid)['messages']))
            capture['recovery_scope'] = 'Original action resolved once; failed continuation remains closed without another model/action call.'
            save()
            return
        assert [d['status'] for e, d in resumed if e == 'turn_end'] == ['completed'], resumed
        calls = list(model.calls)
        actions = list(action_calls)
        history = load_session(sid)
        replay = _askq_events(http.post('/api/chat/resume', json=payload(active)))
        capture['replay'] = replay
        refreshed = http.get('/api/sessions/' + sid).get_json()
        view = http.get('/api/sessions/'+sid+'/replies/'+next(m['reply_id'] for m in reversed(load_session(sid)['messages']) if m.get('answer_ref'))+'/evidence').get_json()
    saved = load_session(sid)
    last = next((m for m in reversed(saved['messages']) if m.get('answer_ref')))
    answer = read_answer(sid, last['answer_ref'])
    loop = manager.get(sid)
    assert [d['status'] for e, d in replay if e == 'turn_end'] == ['completed']
    assert model.calls == calls and action_calls == actions and (len(actions) == 1) and (model.calls.count('compare_periods') == 1)
    assert saved['messages'] == history['messages'] and len(loop.context.analysis_state.accepted_answers) == 1
    assert refreshed['active_confirmation'] is None
    assert answer['body'] == last['content'] and all((o['status'] == 'answered' for o in answer['requirement_outcomes']))
    _s3_assert_exact_evidence(view, answer)
    comparison, = [claim for claim in answer['source_snapshot']['claims']
                   if _s3_original_comparison_product(claim, 'experiment', ['metrics'], 'table')]
    public, = [claim for claim in view['claims'] if claim['id'] == comparison['id']]
    assert public['value'] == comparison['value']
    assert comparison['value']['amount']['exact_aggregates'] == {
        'period_a': 70, 'period_b': 140, 'diff': 70}
    for sequence in (resumed, replay):
        terminal = next((d for e, d in sequence if e == 'turn_end'))
        assert terminal['reply_id'] == last['reply_id'] and terminal['reply_content'] == answer['body']
    with use_agent_context(loop.context):
        identity = loop.context.workspace._publication_data_identity('experiment')
    save()
    capture.update(answer=answer, refreshed=refreshed, view=view, state=loop.context.analysis_state.to_dict(), identity=identity, record=confirmation_runtime.confirmation_service(loop).get(sid, active['confirmation_id']).to_dict(), after_events_hex=events_path.read_bytes().hex())
    save()
    if mode == 'legacy_collision':
        current = load_canonical_history(sid)
        capture['historical_after'] = {'messages': current.messages, 'sha256': current.sha256}
        capture['historical_files_after'] = {p.name: p.read_bytes().hex() for p in (cfg.sessions_resolved / sid).glob('conversation.*')}
        save()
        assert capture['historical_after'] == capture['historical_before']
        assert capture['historical_files_after'] == capture['historical_files_before']
        assert saved['messages'][-1]['reply_id'] == last['reply_id']
        assert refreshed['messages'][-1]['reply_id'] == capture['historical_projection']['messages'][-1]['reply_id']
        assert events_path.read_bytes().hex() == capture['historical_events_before']
        assert (cfg.sessions_resolved / sid / last['answer_ref']['path']).read_bytes().hex() == capture['original_answer_bytes']
