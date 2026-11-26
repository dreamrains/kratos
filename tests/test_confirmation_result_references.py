"""Retained producer/consumer obligations across a real choice and cold resume.

The former task-result suite's general todo operations are retired. Its shared
oracles use an actual derived input and export: one C14, original 10/20/30,
new SDK IDs after a choice, a missing required effect, and corrupt originals.
"""
from copy import deepcopy
from uuid import uuid4
import io
import json

import pandas as pd
import pytest

from data_agent.llm.client import Response, ToolCall, StreamComplete
from tests.support.execution_authorization import is_authorization_request
from tests.support.publication_runtime import (
    _NativeProductModel, is_publication_review, public_product_slots, public_request_original,
)
from tests.test_trusted_publication_semantics import engine


ORIGINAL = ('分析上传的experiment.csv并命名为experiment；生成仅含amount原值的prepared表。'
            '让我选择报告experiment全表记录数或amount平均金额，确认后交付所选统计；'
            '同时必须将prepared原值导出为output/selected.csv，统计选择不撤回这项导出。')
PRODUCER = {'name': 'experiment', 'operation': 'select', 'columns': ['amount'], 'save_as': 'prepared'}


def _original(case):
    if case == 'producer_after_choice':
        return ('分析上传的experiment.csv并命名为experiment；先让我选择报告experiment全表记录数或amount平均金额。'
                '确认后生成仅含amount原值的prepared表并交付所选统计；同时必须将prepared原值导出为'
                'output/selected.csv，统计选择不撤回这项导出。')
    return ORIGINAL


def _events(response):
    return [(block.split('\n', 1)[0][7:], json.loads(block.split('\ndata: ', 1)[1]))
            for block in response.get_data(as_text=True).split('\n\n') if block.startswith('event:')]


class ProducerAuthor:
    """Finite main replies; no auxiliary verdicts or private host state."""
    def __init__(self, case, *, resumed=False):
        self.case = case
        self.phase = 'resume' if resumed else 'load'
        self.ticket = None
        self.calls = []
        self.issued_ids = []
        self.observed_producer = None

    def chat(self, messages, system='', tools=None, **kwargs):
        from tests.support.fixed_compaction import fixed_compaction_response
        compacted = fixed_compaction_response(self, messages, system=system, tools=tools, **kwargs)
        if compacted is not None:
            return compacted
        assert not is_authorization_request(tools) and not is_publication_review(system)
        view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
        source, original = public_request_original(view, messages)
        assert original.split('\n分析文件: ', 1)[0] == _original(self.case)
        offered = {(t.get('function') or t)['name'] for t in tools or []}
        before_choice = self.case != 'producer_after_choice'
        produced = []
        for message in messages:
            if message.get('role') != 'tool' or message.get('name') != 'transform_data':
                continue
            try:
                result = json.JSONDecoder().raw_decode(message['content'].lstrip())[0]
            except (ValueError, TypeError):
                continue
            if result.get('dataset') == 'prepared' and result.get('rows') == 3:
                produced.append(result)
        if produced:
            self.observed_producer = deepcopy(produced[-1])
        phase = self.phase
        if phase == 'load':
            args = {'source': _NativeProductModel.current_upload_source(view, self.ticket), 'name': 'experiment'}
            calls, following = [('load_data', args)], 'initial'
        elif phase == 'initial':
            choices = [{'value': value, 'label': label, 'results': [{'source_ref': source,
                'meaning': label, 'scope': scope}], 'explicit_limit_refs': [source]} for value, label, scope in (
                ('rows', '报告experiment全表记录数', {'datasets': ['experiment'], 'quantity': 'rows'}),
                ('mean', '报告experiment的amount平均金额',
                 {'datasets': ['experiment'], 'metrics': ['amount'], 'quantity': 'mean'}))]
            ask = ('ask_user_question', {'necessary_scope': {'choices': choices}})
            producer = ('transform_data', deepcopy(PRODUCER))
            calls = [('start_analysis', {'datasets': ['experiment']})]
            calls += [producer, ask] if before_choice else [ask, producer]
            # These physical proposals must remain unissued at the real card.
            calls += [('export_data', {'name': 'prepared', 'path': 'output/selected.csv'}),
                      ('describe_dataset', {'name': 'experiment', 'record_count': True, 'sum_columns': []})]
            following = 'resume'
        elif phase == 'resume' and not before_choice and not produced:
            calls, following = [('transform_data', deepcopy(PRODUCER))], 'consume'
        elif phase in {'resume', 'consume'}:
            assert produced, 'Consumer needs the actual public producer result, including after a cold resume'
            actual_name = produced[-1]['dataset']
            calls = [] if self.case == 'missing_export' else [
                ('export_data', {'name': actual_name, 'path': 'output/selected.csv'})]
            calls.append(('describe_dataset', {'name': 'experiment', 'record_count': True, 'sum_columns': []}))
            following = 'replay' if self.case == 'replay_producer' else 'terminal'
        elif phase == 'replay':
            # A new physical SDK ID cannot repeat the same source-version effect.
            calls, following = [('transform_data', deepcopy(PRODUCER))], 'terminal'
        else:
            assert phase == 'terminal'
            self.phase = 'submitted'
            slots = public_product_slots(view, [
                {'kind': 'claim', 'tool': 'describe_dataset', 'dataset': 'experiment', 'statistic': 'rows'},
                {'kind': 'effect', 'action': 'transform_data'},
                {'kind': 'artifact', 'tool': 'export_data', 'dataset': 'prepared'}])
            return Response(tool_calls=[ToolCall(uuid4().hex, 'submit_answer', {'content': [], 'products': slots})])
        missing = next((name for name, _ in calls if name not in offered), None)
        if missing:
            return Response(tool_calls=[ToolCall(uuid4().hex, 'tool_search', {'keyword': missing})])
        self.phase = following
        self.calls.extend(name for name, _ in calls)
        physical = [ToolCall(uuid4().hex, name, deepcopy(args)) for name, args in calls]
        self.issued_ids.extend(call.id for call in physical)
        return Response(tool_calls=physical)

    def stream_chat_structured(self, *args, **kwargs):
        yield StreamComplete(self.chat(*args, **kwargs))


class OriginalReview(_NativeProductModel):
    def __init__(self, case):
        super().__init__(_original(case), 'experiment', 'describe_dataset', {'name': 'experiment'}, [
            {'kind': 'measurement', 'scope': {'datasets': ['experiment'], 'quantity': 'rows'}},
            {'kind': 'measurement', 'scope': {'datasets': ['experiment'], 'metrics': ['amount'], 'quantity': 'mean'}},
            {'kind': 'artifact', 'scope': {'datasets': ['prepared']}}], authorization_permissions='all')

    def review_live(self, view):
        self.validate_review_input(view)
        self.audit_requests.append(deepcopy(view))
        counts = [c for c in view['claims'] if c.get('dataset') == 'experiment' and c['label'] == '记录数']
        assert len(counts) == 1 and type(counts[0]['value']) is int and counts[0]['value'] == 3
        effects = {p.get('action') for p in view['products'].values()}
        exports = [p for p in view['products'].values() if p['kind'] == 'artifact'
                   and p.get('dataset') == 'prepared' and p.get('type') == 'file'
                   and all(p.get('parameters', {}).get(k) == v for k, v in
                           {'name': 'prepared', 'path': 'output/selected.csv', 'fmt': 'csv'}.items())]
        complete = 'transform_data' in effects and len(exports) == 1
        decisions = {slot: {'disposition': 'accept' if complete or part.get('purpose') == 'business_obligation' else 'gap',
            'reason': '三条原记录及所选统计不能代替原问必需的prepared原值导出；原卡未撤回导出。'}
            for slot, part in view['parts'].items()}
        return Response(text=json.dumps({'command': 'submit_review', 'decisions': decisions}, ensure_ascii=False))


@pytest.mark.parametrize('cold', [False, True])
@pytest.mark.parametrize('case', ['complete', 'missing_export', 'producer_detail',
                                   'producer_after_choice', 'replay_producer'])
def test_real_producer_choice_consumer_keeps_one_original_c14_and_effect(engine, tmp_path, cold, case):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_n2_multiturn_context import fixed_client
    _, cfg = engine
    first_sdk, second_sdk = [], []
    original = _original(case)
    observations = {'case': case, 'cold': cold, 'original': original,
                    'input_bytes_hex': b'amount\n10\n20\n30\n'.hex(), 'Provider': 0, 'remote_MCP': 0}
    def capture(stage, **values):
        observations.update(stage=stage, **deepcopy(values))
        observations['sdk'] = first_sdk + second_sdk
        (tmp_path / 'producer-choice-current.json').write_text(
            json.dumps(observations, ensure_ascii=False, indent=2), encoding='utf-8')
    first, review = ProducerAuthor(case), OriginalReview(case)
    def manager_for(author, auxiliary, sdk):
        primary = fixed_client(author, sdk)
        aux = fixed_client(auxiliary, sdk)
        return AgentManager(client_factory=lambda **kw: primary, auxiliary_client_factory=lambda: aux)
    manager = manager_for(first, review, first_sdk)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'producer_choice_' + str(cold) + '_' + case
    with app.test_client() as http:
        first.ticket = http.post('/api/upload', data={'file': (io.BytesIO(b'amount\n10\n20\n30\n'), 'experiment.csv')},
                                 content_type='multipart/form-data').get_json()
        initial = _events(http.post('/api/chat', json={'session_id': sid, 'message': original, 'uploads': [first.ticket]}))
        capture('initial', initial=initial, ticket=first.ticket)
        assert [d['status'] for e, d in initial if e == 'turn_end'] == ['suspended'], initial
        state = manager.get(sid).context.analysis_state
        active = http.get('/api/sessions/' + sid).get_json()['active_confirmation']
        capture('card', card=active, initial_state=state.to_dict())
        assert active and 'rows' in {o['value'] for o in active['options']}
        producers = [r for r in state.tool_receipts if r['tool_name'] == 'transform_data']
        assert len(producers) == int(case != 'producer_after_choice')
        assert not [r for r in state.tool_receipts if r['tool_name'] in {'export_data', 'describe_dataset'}]
        assert not state.accepted_answers and len(review.authorization_requests) == 1
        original_detail = None
        if producers:
            detail = cfg.sessions_resolved / sid / producers[0]['detail_ref']['path']
            original_detail = detail.read_bytes()
            assert json.loads(original_detail)['dataset'] == 'prepared'
        author, auxiliary = first, review
        if cold:
            author, auxiliary = ProducerAuthor(case, resumed=True), OriginalReview(case)
            manager = manager_for(author, auxiliary, second_sdk)
            app.config['agent_manager'] = manager
        if case == 'producer_detail':
            (tmp_path / 'producer-original.json').write_bytes(original_detail)
            detail.write_bytes(original_detail + b' ')
        payload = {'session_id': sid, 'confirmation_id': active['confirmation_id'],
                   'expected_version': active['version'], 'idempotency_key': 'producer_choice_once', 'user_response': 'rows'}
        from contextvars import Context
        resumed = Context().run(http.post, '/api/chat/resume', json=payload)
        capture('resume_http', resume_status=resumed.status_code, resume_body=resumed.get_data(as_text=True))
        final = _events(resumed)
        state = manager.get(sid).context.analysis_state
        capture('resume', resume=final, submitted=payload, resumed_state=state.to_dict())
        assert sum(r['purpose'] == 'execution_authorization' for r in first_sdk + second_sdk) == 1
        assert len([r for r in state.tool_receipts if r['tool_name'] == 'transform_data']) == 1
        if case == 'producer_detail':
            assert not [r for r in state.tool_receipts if r['tool_name'] == 'export_data']
            assert detail.read_bytes() == original_detail + b' '
            for reference in state.accepted_answers:
                partial = read_answer(sid, reference)
                assert not [a for a in partial['source_snapshot']['artifacts']
                            if a.get('target', {}).get('dataset') == 'prepared']
                roots = {r['id'] for r in state.answer_requirements if r.get('request_root')}
                pending = [o for o in partial['requirement_outcomes'] if o['requirement_id'] in roots]
                assert pending and all(o['status'] != 'answered' for o in pending)
            return
        assert author.observed_producer and author.observed_producer['rows'] == 3
        assert [d['status'] for e, d in final if e == 'turn_end'] == ['completed'], final
        assert len([r for r in state.tool_receipts if r['tool_name'] == 'export_data']) == int(case != 'missing_export')
        answer = read_answer(sid, state.accepted_answers[-1])
        assert any(c['target'].get('dataset') == 'experiment' and c['label'] == '记录数' and c['value'] == 3
                   for c in answer['source_snapshot']['claims'])
        root_outcomes = [o for o in answer['requirement_outcomes']
                         if o['requirement_id'] in {r['id'] for r in state.answer_requirements if r.get('request_root')}]
        assert root_outcomes and all(o['status'] == 'answered' for o in root_outcomes) is (case != 'missing_export')
        assert len(auxiliary.audit_requests) == 1
        if case != 'missing_export':
            path = cfg.sessions_resolved / sid / 'output/selected.csv'
            assert pd.read_csv(path)['amount'].tolist() == [10, 20, 30]
        if case == 'replay_producer':
            assert len([d for e, d in final if e == 'tool_result' and d.get('name') == 'transform_data'
                        and d.get('web', {}).get('status') == 'already_executed']) == 1
        if cold:
            assert set(author.issued_ids).isdisjoint(first.issued_ids)
        calls, receipts = list(author.calls), deepcopy(state.tool_receipts)
        replay = _events(http.post('/api/chat/resume', json=payload))
        capture('replayed', replay=replay, answer=answer)
        assert author.calls == calls and state.tool_receipts == receipts
        assert read_answer(sid, state.accepted_answers[-1]) == answer
        assert load_session(sid)['messages'][-1]['answer_ref']['answer_id'] == answer['answer_id']
