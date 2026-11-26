"""Confirmation conflict, stale versions, and recovery through the HTTP entry point."""
from data_agent.agent.confirmation import runtime as confirmation_runtime

import hashlib
import io
import json
from copy import deepcopy

import pytest

from data_agent.agent.publication.contracts import encode

from tests.support.publication_runtime import _NativeProductModel, read_sse_events as _askq_events
from tests.support.session_publication import (
    _comparison_products,
    _s3_assert_exact_evidence,
)
from tests.test_shared_contract_normal_chains import engine


@pytest.mark.parametrize('restart', [False, True])
@pytest.mark.parametrize('mode', ['zero_version', 'old_version', 'future_version', 'conflict_same_key', 'conflict_new_key', 'write_before_applying', 'write_after_resolved', 'legacy_collision'])
def test_s3_r07_normal_http_conflict_old_version_and_recovery_fault(engine, monkeypatch, restart, mode):
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.llm.client import Response
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.confirmation.actions import ResolutionActionRegistry
    _, cfg = engine
    content = '加载上传数据并将其命名为experiment，比较amount的变化；由我选择比较范围。'
    params = {'comparison_date_col': 'day', 'comparison_dimensions': [], 'comparison_formulas': {}, 'period_a': '2026-10-01~2026-10-07', 'period_b': '2026-10-08~2026-10-14', 'comparison_output': 'comparison'}
    specs = [{'kind': 'table', 'scope': {'datasets': ['experiment'], 'metrics': ['amount'], 'parameters': params}}]
    model = _NativeProductModel(content, 'experiment', 'compare_periods', {'name': 'experiment', 'date_col': 'day', 'metrics': 'amount', 'period_a': params['period_a'], 'period_b': params['period_b']}, specs, product_filters=_comparison_products('experiment'), authorization_permissions='all')
    model.actions.insert(0, ('ask_user_question', {'question': '请选择experiment的比较窗口。', 'confirmation_type': 'time_window', 'blocking_reason': '当前原请求未指定两期范围。', 'options': [{'label': '近七日对比前七日', 'value': 'last_7_vs_previous_7'}, {'label': '近三十日对比前三十日', 'value': 'last_30_vs_previous_30'}]}))
    model.necessary_scope_proposal = {'choices': [{'value': 'last_7_vs_previous_7', 'label': '近七日对比前七日', 'results': [{'source_ref': '$original_message', 'meaning': '比较experiment的amount在原两期的变化', 'scope': {'datasets': ['experiment'], 'metrics': ['amount'], 'parameters': {'period_a': params['period_a'], 'period_b': params['period_b']}}}], 'explicit_limit_refs': ['$original_message']}, {'value': 'last_30_vs_previous_30', 'label': '近三十日对比前三十日', 'results': [{'source_ref': '$original_message', 'meaning': '比较experiment的amount在所选两个三十日窗口的变化', 'scope': {'datasets': ['experiment'], 'metrics': ['amount'], 'parameters': {'window_days': 30}}}], 'explicit_limit_refs': ['$original_message']}]}
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    manager = factory()
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'r07_' + hashlib.sha256((mode + '_' + str(restart)).encode('utf-8')).hexdigest()[:8]
    raw = ('day,amount\n' + ''.join((f'2026-10-{i:02d},{(10 if i <= 7 else 20)}\n' for i in range(1, 15)))).encode()
    out = Path(os.environ['DATA_AGENT_S3_ASK_EVIDENCE'])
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
        assert record.source == 'host_necessary_scope.v1', 'the public question proposes; the original request and real user choice own scope'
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
    for sequence in (resumed, replay):
        terminal = next((d for e, d in sequence if e == 'turn_end'))
        assert terminal['reply_id'] == last['reply_id'] and terminal['reply_content'] == answer['body']
    with use_agent_context(loop.context):
        identity = loop.context.workspace._publication_data_identity('experiment')
    save()
    md = answer['body'].encode('utf-8')
    assert answer['body'] in md.decode('utf-8').replace('\r\n', '\n')
    capture.update(answer=answer, refreshed=refreshed, view=view, state=loop.context.analysis_state.to_dict(), identity=identity, record=confirmation_runtime.confirmation_service(loop).get(sid, active['confirmation_id']).to_dict(), after_events_hex=events_path.read_bytes().hex())
    save()
    (out / (stem + '.md')).write_bytes(md)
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
