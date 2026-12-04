"""Confirmation reuse, current upload scope, and original follow-up delivery."""

from data_agent.session.history import committed_answer_refs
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
            previous = load_canonical_history(sid)
            legacy = deepcopy(previous.messages)
            legacy[-1]['reply_id'] = accepted['reply_id']
            save_session(legacy, session_id=sid, expected_history_revision=previous.revision,
                         expected_history_sha256=previous.sha256)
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
            assert not committed_answer_refs(manager.get(sid).session_id)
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
            assert not committed_answer_refs(manager.get(sid).session_id)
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
    assert saved['messages'] == history['messages'] and len(committed_answer_refs(loop.session_id)) == 1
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


@pytest.mark.parametrize('restart', [False, True])
@pytest.mark.parametrize('prior_answer', [False, True])
def test_s3_normal_related_upload_revalidates_question_before_new_answer(http_engine, restart, prior_answer):
    """Public model proposals plus real upload/chat/resume and persisted artifacts."""
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    previous, cfg = http_engine
    previous._reset_turn_tracking()
    first_text = '加载上传数据并将其命名为experiment，比较amount的变化；由我选择比较范围。'
    replacement = '上传附件是experiment的新版，请替换原目标并比较新版amount的变化；由我重新选择比较范围。'

    def parameters(start):
        return {'comparison_date_col': 'day', 'comparison_dimensions': [], 'comparison_formulas': {}, 'period_a': f'2026-10-{start:02d}~2026-10-{start + 6:02d}', 'period_b': f'2026-10-{start + 7:02d}~2026-10-{start + 13:02d}', 'comparison_output': 'comparison'}

    def comparison(name, start):
        params = parameters(start)
        return {'name':name, 'date_col':'day', 'metrics':'amount',
                'period_a':params['period_a'], 'period_b':params['period_b']}

    def window_question(name, start):
        args = comparison(name, start)
        return {'question': f"请选择{name}的比较范围，按 {args['period_a']} 对 {args['period_b']} 比较吗？",
                'confirmation_type':'time_window','blocking_reason':'原问将两期比较窗口留给用户选择。',
                'options':[{'label':'采用所列七日窗口','value':'last_7_vs_previous_7'},
                           {'label':'另选范围','value':'revise_scope'}]}

    model = _NativeProductModel(first_text, 'experiment', 'compare_periods', comparison('experiment',1), [],
        [('start_analysis', {'datasets':['experiment']}), ('ask_user_question',window_question('experiment',1))],
        product_filters=_comparison_products('experiment'))
    reviewer = _NativeProductModel('',None,None,None,[])
    reviewer.review_originals.update((first_text, replacement))
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: reviewer)
    manager = factory()
    app = create_app()
    app.config['agent_manager'] = manager
    model.coalesce_tools = frozenset({'compare_periods'})
    sid = f'related_upload_{restart}_{prior_answer}'
    raw = ('day,amount\n' + ''.join((f'2026-10-{i:02d},{(10 if i <= 7 else 20)}\n' for i in range(1, 15)))).encode()
    newer = ('day,amount\n' + ''.join((f'2026-10-{i:02d},{(30 if i <= 21 else 50)}\n' for i in range(15, 29)))).encode()

    def resume_payload(active, key):
        return {'session_id': sid, 'confirmation_id': active['confirmation_id'], 'expected_version': active['version'], 'idempotency_key': key, 'user_response': 'last_7_vs_previous_7'}
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'experiment.csv')}, content_type='multipart/form-data').get_json()
        model.ticket = ticket
        first = _askq_events(http.post('/api/chat', json={'session_id': sid, 'message': first_text, 'uploads': [ticket]}))
        old = http.get('/api/sessions/' + sid).get_json()['active_confirmation']
        assert old and old['confirmation_type'] == 'time_window' and old['question'] == window_question('experiment',1)['question'], first
        assert {o['value'] for o in old['options']} == {'last_7_vs_previous_7', 'revise_scope'}
        first_resume = []
        old_answer = None
        old_saved = None
        if prior_answer:
            first_resume = _askq_events(http.post('/api/chat/resume', json=resume_payload(old, 'old_once')))
            old_saved = load_session(sid)['messages'][-1]
            old_answer = read_answer(sid, old_saved['answer_ref'])
            assert all((o['status'] == 'answered' for o in old_answer['requirement_outcomes'])), first_resume
        if restart:
            manager = factory()
            app.config['agent_manager'] = manager
        old_paths = [p for p in (cfg.sessions_resolved / sid / 'data').glob('experiment.*') if p.suffix in {'.parquet', '.pkl'}]
        assert len(old_paths) == 1, old_paths
        old_path, = old_paths
        old_persisted_sha = hashlib.sha256(old_path.read_bytes()).hexdigest()
        model.dataset = 'experiment_v2'
        model.args = comparison('experiment_v2', 15)
        model.actions = [('replace_current_analysis_source', {'data':'experiment','replacement':'experiment_v2'}),
                         ('ask_user_question',window_question('experiment_v2',15)), ('compare_periods',model.args)]
        model.product_filters = _comparison_products('experiment_v2') + [
            {'kind':'claim','tool':'compare_periods','dataset':'experiment_v2','metric':'amount','quantity':'difference'}]
        new_ticket = http.post('/api/upload', data={'file': (io.BytesIO(newer), 'experiment_v2.csv')}, content_type='multipart/form-data').get_json()
        model.ticket = new_ticket
        model.loaded = False
        changed = _askq_events(http.post('/api/chat', json={'session_id': sid, 'message': replacement, 'uploads': [new_ticket]}))
        current = http.get('/api/sessions/' + sid).get_json()['active_confirmation']
        assert current and current['confirmation_id'] != old['confirmation_id'], changed
        loop = manager.get(sid)
        service = confirmation_runtime.confirmation_service(loop)
        old_record = service.get(sid, old['confirmation_id'])
        assert old_record.status.value == ('resolved' if prior_answer else 'expired')
        assert old_record.response == ('last_7_vs_previous_7' if prior_answer else None)
        new_record = service.get(sid, current['confirmation_id'])
        assert new_record.data_version != old_record.data_version
        assert new_record.source == 'ask_user_question' and new_record.response is None
        assert current['question'] == window_question('experiment_v2',15)['question']
        assert current['options'] == [option.to_dict() for option in new_record.options]
        assert old['question'] == window_question('experiment',1)['question']
        calls_before = list(model.calls)
        stale = _askq_events(http.post('/api/chat/resume', json=resume_payload(old, 'old_stale')))
        assert [d['status'] for e, d in stale if e == 'turn_end'] == ['failed'], stale
        assert model.calls == calls_before
        if restart:
            manager = factory()
            app.config['agent_manager'] = manager
        final = _askq_events(http.post('/api/chat/resume', json=resume_payload(current, 'new_once')))
        calls = list(model.calls)
        replay = _askq_events(http.post('/api/chat/resume', json=resume_payload(current, 'new_once')))
        refreshed = http.get('/api/sessions/' + sid).get_json()
        view = http.get('/api/sessions/'+sid+'/replies/'+next(m['reply_id'] for m in reversed(load_session(sid)['messages']) if m.get('answer_ref'))+'/evidence').get_json()
    saved = load_session(sid)
    last = next((m for m in reversed(saved['messages']) if m.get('answer_ref')))
    answer = read_answer(sid, last['answer_ref'])
    loop = manager.get(sid)
    for events, status in [(first, 'suspended'), (changed, 'suspended'), (final, 'completed'), (replay, 'completed')]:
        assert [d['status'] for e, d in events if e == 'turn_end'] == [status], events
    assert model.calls == calls and model.calls.count('compare_periods') == 1 + int(prior_answer)
    assert answer['body'] == last['content'] == next((d['reply_content'] for e, d in final if e == 'turn_end'))
    assert answer['requirement_outcomes'] and all(row['status'] == 'answered' for row in answer['requirement_outcomes'])
    assert refreshed['active_confirmation'] is None
    published = [m for m in refreshed['messages'] if m.get('answer_ref') == last['answer_ref']]
    assert len(published) == 1 and published[0]['content'] == answer['body'] and (published[0]['reply_id'] == last['reply_id'])
    _s3_assert_exact_evidence(view, answer)
    if old_answer:
        assert read_answer(sid, old_saved['answer_ref']) == old_answer
    accepted = {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    comparisons = [c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in accepted and _s3_original_comparison_product(c, 'experiment_v2', ['metrics'], 'table')]
    assert len(comparisons) == 1 and comparisons[0]['amount']['exact_aggregates'] == {'period_a': 210.0, 'period_b': 350.0, 'diff': 140.0}, comparisons
    assert any((c['id'] in accepted and c.get('target', {}).get('metric') == 'amount' and _s3_original_comparison_product(c, 'experiment_v2', ['metrics', 'amount', 'exact_aggregates', 'diff'], 'measurement', 'difference') and (c['value'] == 140) for c in answer['source_snapshot']['claims']))
    with use_agent_context(loop.context):
        identity = loop.context.workspace._publication_data_identity('experiment_v2')
    assert hashlib.sha256(old_path.read_bytes()).hexdigest() == old_persisted_sha
    assert identity['source_origins'][0]['file_sha256'] == new_ticket['sha256'] == 'sha256:' + hashlib.sha256(newer).hexdigest()
    out = Path(os.environ.get('DATA_AGENT_S3_ASK_EVIDENCE', str(cfg.sessions_resolved / 'evidence')))
    out.mkdir(parents=True, exist_ok=True)
    stem = f'normal_related_upload_{restart}_{prior_answer}'
    (out / (stem + '.json')).write_text(json.dumps({'raw_hex': raw.hex(), 'new_hex': newer.hex(), 'ticket': ticket, 'new_ticket': new_ticket, 'first': first, 'old': old, 'first_resume': first_resume, 'old_answer': old_answer, 'changed': changed, 'current': current, 'old_record': old_record.to_dict(), 'new_record': new_record.to_dict(), 'stale': stale, 'final': final, 'replay': replay, 'answer': answer, 'saved': saved, 'refreshed': refreshed, 'view': view, 'identity': identity, 'main_request_sources': model.request_sources, 'review_requests': reviewer.audit_requests, 'state': loop.context.analysis_state.to_dict(), 'calls': calls, 'provider_calls': 0}, ensure_ascii=False, indent=2, default=str), encoding='utf-8')


@pytest.mark.parametrize('restart', [False, True])
def test_s3_normal_unbound_old_question_new_request_current_source_once_save_refresh(http_engine, restart):
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    previous, cfg = http_engine
    previous._reset_turn_tracking()
    left_goal = '分别独立分析left的amount净收益'
    right_goal = '分别独立分析right的amount净收益'
    first_text = '文件甲将其命名为left，文件乙将其命名为right；' + left_goal + '；' + right_goal + '；两表不合并，共同的券成本口径由我先回答。'
    second_text = '改为只比较right的amount变化，不再处理前两项净收益；比较范围由我选择。'
    params = {'comparison_date_col': 'day', 'comparison_dimensions': [], 'comparison_formulas': {}, 'period_a': '2026-10-01~2026-10-07', 'period_b': '2026-10-08~2026-10-14', 'comparison_output': 'comparison'}
    cost = {'question':'left、right 各自的净收益是否扣除各自的券成本？',
            'options':[{'label':'扣除','value':'include'},{'label':'不扣除','value':'exclude'}],
            'confirmation_type':'metric_scope','blocking_reason':'两表各自的成本范围尚由用户选择。'}
    window = {'question':'right的amount按哪两个统计窗口比较？',
              'options':[{'label':'10月1日至7日 对 10月8日至14日','value':'window7'},
                         {'label':'暂不确定','value':'unknown'}],
              'confirmation_type':'time_window','blocking_reason':'当前比较窗口未确定。'}
    comparison = {'name':'right','date_col':'day','metrics':['amount'],
                  'period_a':params['period_a'],'period_b':params['period_b']}
    class TicketAuthor(_NativeProductModel):
        def chat(self, messages, system='', tools=None, **kwargs):
            if self.actions and self.actions[0][0] == 'load_data' and '</accepted_answer_contract>' in system:
                import re
                references = {match.group(1) for message in messages
                              for match in re.finditer(r'- right[.]csv [(]upload_id=[^,]+, source=(upload:[^,]+),',
                                                       str(message.get('content', '')))
                              if '<uploaded_data_context>' in str(message.get('content', ''))}
                assert len(references) == 1, '新版原问从实际对话中选择上轮 right 的票据'
                self.actions[0] = ('load_data', {'source':references.pop(), 'name':'right'})
            return super().chat(messages, system=system, tools=tools, **kwargs)

    model = TicketAuthor(first_text, None, None, None, [], [('ask_user_question',cost)], terminal_content=[],
        product_filters=_comparison_products('right') + [
            {'kind':'claim','tool':'compare_periods','dataset':'right','metric':'amount','quantity':'difference'}])
    reviewer = _NativeProductModel('',None,None,None,[])
    reviewer.review_originals.update((first_text,second_text))
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: reviewer)
    manager = factory()
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'unbound_new_request_' + str(restart)
    raws = {name: ('day,amount,coupon_cost\n' + ''.join((f"2026-10-{i:02d},{((10 if i <= 7 else 20) if name == 'left' else 30 if i <= 7 else 50)},2\n" for i in range(1, 15)))).encode() for name in ['left', 'right']}
    with app.test_client() as http:
        tickets = [http.post('/api/upload', data={'file': (io.BytesIO(raws[name]), name + '.csv')}, content_type='multipart/form-data').get_json() for name in ['left', 'right']]
        first = _askq_events(http.post('/api/chat', json={'session_id': sid, 'message': first_text, 'uploads': tickets}))
        old = http.get('/api/sessions/' + sid).get_json()['active_confirmation']
        assert old['confirmation_type'] == 'metric_scope' and old['question'] == cost['question']
        assert {o['value'] for o in old['options']} == {'include','exclude'}
        original_loop = manager.get(sid)
        original = confirmation_runtime.confirmation_service(original_loop).get(sid,old['confirmation_id'])
        assert original.source == 'ask_user_question' and original.response is None
        assert not original_loop.context.analysis_state.active_business_requirement_id
        assert not any(r.get('business_requirement_id') for r in original_loop.context.analysis_state.answer_requirements)
        if restart:
            manager = factory()
            app.config['agent_manager'] = manager
        model.actions = [('load_data',{}), ('start_analysis',{'datasets':['right']}), ('ask_user_question',window),
                         ('compare_periods',comparison)]
        second = _askq_events(http.post('/api/chat', json={'session_id': sid, 'message': second_text}))
        current = http.get('/api/sessions/' + sid).get_json()['active_confirmation']
        assert current and current['confirmation_id'] != old['confirmation_id']
        assert current['confirmation_type'] == 'time_window' and current['question'] == window['question']
        assert {o['value'] for o in current['options']} == {'window7','unknown'}
        service = confirmation_runtime.confirmation_service(manager.get(sid))
        expired = service.get(sid, old['confirmation_id'])
        assert expired.status.value == 'expired' and expired.response is None
        assert expired.resolution_params == original.resolution_params
        fresh = service.get(sid,current['confirmation_id'])
        assert fresh.source == 'ask_user_question' and fresh.response is None
        before = list(model.calls)
        stale = _askq_events(http.post('/api/chat/resume', json={'session_id': sid, 'confirmation_id': old['confirmation_id'], 'expected_version': old['version'], 'idempotency_key': 'old_unbound_stale', 'user_response': 'include'}))
        assert model.calls == before
        if restart:
            manager = factory()
            app.config['agent_manager'] = manager
        payload = {'session_id': sid, 'confirmation_id': current['confirmation_id'], 'expected_version': current['version'], 'idempotency_key': 'current_bound_once', 'user_response': 'window7'}
        final = _askq_events(http.post('/api/chat/resume', json=payload))
        calls = list(model.calls)
        replay = _askq_events(http.post('/api/chat/resume', json=payload))
        refreshed = http.get('/api/sessions/' + sid).get_json()
        view = http.get('/api/sessions/'+sid+'/replies/'+next(m['reply_id'] for m in reversed(load_session(sid)['messages']) if m.get('answer_ref'))+'/evidence').get_json()
    saved = load_session(sid)
    last = next((m for m in reversed(saved['messages']) if m.get('answer_ref')), None)
    assert last is not None, final
    answer = read_answer(sid, last['answer_ref'])
    loop = manager.get(sid)
    for events, status in [(first, 'suspended'), (second, 'suspended'), (stale, 'failed'), (final, 'completed'), (replay, 'completed')]:
        assert [d['status'] for e, d in events if e == 'turn_end'] == [status], events
    assert model.calls == calls and [name for name in calls if name != 'tool_search'] == ['ask_user_question','load_data', 'start_analysis', 'ask_user_question', 'compare_periods']
    assert answer['body'] == last['content'] == next((d['reply_content'] for e, d in final if e == 'turn_end'))
    current_roots = [r for r in answer['source_snapshot']['requirements'] if r['text'] == second_text]
    assert len(current_roots) == 1
    outcomes = {o['requirement_id']: o['status'] for o in answer['requirement_outcomes']}
    assert outcomes[current_roots[0]['id']] == 'answered'
    old_roots = [r for r in loop.context.analysis_state.answer_requirements if r.get('original_text') == first_text]
    assert len(old_roots) == 1 and (not old_roots[0].get('business_requirement_id'))
    accepted = {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    values = [c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in accepted and _s3_original_comparison_product(c, 'right', ['metrics'], 'table')]
    assert len(values) == 1 and values[0]['amount']['exact_aggregates'] == {'period_a': 210.0, 'period_b': 350.0, 'diff': 140.0}
    assert any((c['id'] in accepted and _s3_original_comparison_product(c, 'right', ['metrics', 'amount', 'exact_aggregates', 'diff'], 'measurement', 'difference') and (c['value'] == 140) for c in answer['source_snapshot']['claims']))
    assert len([m for m in refreshed['messages'] if m.get('answer_ref') == last['answer_ref']]) == 1 and refreshed['active_confirmation'] is None
    _s3_assert_exact_evidence(view, answer)
    with use_agent_context(loop.context):
        identity = loop.context.workspace._publication_data_identity('right')
    assert identity['source_origins'][0]['file_sha256'] == tickets[1]['sha256'] == 'sha256:' + hashlib.sha256(raws['right']).hexdigest()
    assert tickets[0]['sha256'] != tickets[1]['sha256']
    out = Path(os.environ.get('DATA_AGENT_S3_ASK_EVIDENCE', str(cfg.sessions_resolved / 'evidence')))
    out.mkdir(parents=True, exist_ok=True)
    stem = 'normal_unbound_new_request_' + str(restart)
    (out / (stem + '.json')).write_text(json.dumps({'raw_hex': {n: r.hex() for n, r in raws.items()}, 'tickets': tickets, 'first_text': first_text, 'second_text': second_text, 'first': first, 'old': old, 'original': original.to_dict(), 'second': second, 'current': current, 'expired': expired.to_dict(), 'fresh': fresh.to_dict(), 'stale': stale, 'final': final, 'replay': replay, 'answer': answer, 'saved': saved, 'refreshed': refreshed, 'view': view, 'identity': identity, 'main_request_sources': model.request_sources, 'review_requests': reviewer.audit_requests, 'state': loop.context.analysis_state.to_dict(), 'calls': calls, 'provider_calls': 0}, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
