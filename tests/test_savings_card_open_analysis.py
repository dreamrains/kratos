"""The archived open question through the current upload, stream and reply readers."""
from base64 import b64decode
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import sys

import pandas as pd
import numpy as np
import pytest

from data_agent.llm.client import Response, StreamComplete, StreamTextDelta
from data_agent.agent.publication.answer_references import expand_reference_tables
from tests.support.publication_runtime import _NativeProductModel, public_product_slots
from tests.test_shared_contract_normal_chains import _app, _events, engine  # noqa: F401


ORIGINAL = '分析一下这份数据'
FILE = '省钱卡订单.xlsx'
SOURCE_HASH = '9475ab522503a735a49cd82346d655d9a38040e951a52c08b6b621f98323d4d3'
CHART_TITLE = '每周订单售价合计（末周不完整）'
OVERVIEW = '本表共 71 笔订单，按用户 ID 去重有 63 人。售价列合计 2502，单位未声明，实收及退款金额未知。'
STRUCTURE = '月卡有 50 笔，售价合计 2250，占全部售价的 89.9%；周卡 21 笔、252。'
REPEAT = '同一用户 ID 有两笔及以上订单的为 7 人，占 63 人的 11.1%。这个口径只表示重复下单，不能判断到期续费。'
TREND = '按支付时间归入以周日截止的日历周，逐周合计原售价。最后一周只有 3 笔、合计 135，原表支付时间只到 5 月 6 日。'
ADVICE = '下降原因仍待验证：促销变化和渠道构成都可能影响趋势。若拿到投放及退款记录，先按同一完整周分渠道核对，再决定是否调整预算。'
PRIVATE = 'PRIVATE_UNREVIEWED_CANDIDATE'
BAD_LINE = '把售价直接记作实收：'


class SavingsCardAuthor(_NativeProductModel):
    def __init__(self, fault=None):
        super().__init__('', None, None, None, [], [
            ('preview_data', {'name': 'orders'}),
            ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['售价']}),
            ('transform_data', {'name': 'orders', 'operation': 'group_aggregate', 'group_by': ['商品名称'],
                'aggregations': [{'column': '售价', 'functions': ['size', 'sum']}], 'save_as': 'card_types'}),
            ('transform_data', {'name': 'orders', 'operation': 'group_aggregate', 'group_by': ['user_id'],
                'aggregations': [{'column': '售价', 'functions': ['size']}], 'save_as': 'order_counts'}),
            ('transform_data', {'name': 'orders', 'operation': 'resample', 'date_col': '支付时间',
                'freq': 'W', 'resample_agg': {'售价': 'sum'}, 'save_as': 'weekly'}),
            ('describe_dataset', {'name': 'weekly', 'record_count': True, 'sum_columns': ['售价']}),
            ('create_chart', {'chart_type': 'line', 'data': 'weekly', 'x_col': '支付时间',
                'y_col': '售价', 'title': CHART_TITLE, 'purpose': 'evidence', 'evidence_ids': '$source_count'}),
        ], batch_actions=False)
        self.chart_slots = []
        self.fault = fault

    def stream_chat_structured(self, *args, **kwargs):
        response = super().chat(*args, **kwargs)
        if not response.tool_calls:
            view = json.loads(kwargs['system'].split('</accepted_answer_contract>\n', 1)[1])
            self.chart_slots = public_product_slots(view, [{'kind': 'artifact', 'tool': 'create_chart'}])
            assert len(self.chart_slots) == 1
            extra = []
            if self.fault == 'bad_reference':
                extra.append('待核口径使用 [[value:unknown_ref]]。')
            if self.fault in {'withheld', 'invalid_correction'}:
                sums = public_product_slots(view, [{'kind': 'claim', 'tool': 'describe_dataset',
                    'dataset': 'orders', 'metric': '售价', 'statistic': 'sum'}])
                from tests.support.component_drafts import model_product_slots
                ref, = [model_product_slots(view)[s]['ref'] for s in sums]
                scalar, = [name for name, row in expand_reference_tables(view).items()
                           if row.get('claim_id') == ref and row.get('path') == []]
                extra.append(BAD_LINE + '[[value:' + scalar + ']]。')
            body = '\n\n'.join([
                '## 数据概况', OVERVIEW, *extra, '## 月卡与周卡', STRUCTURE, REPEAT,
                '## 按周走势', TREND, '[[product:' + self.chart_slots[0] + ']]',
                '## 下一步核查', ADVICE,
            ])
            # Deliberately fragment an internal candidate before its final response.
            for part in (PRIVATE, '\n```calcul', 'ations\nPRIVATE_DECLARATION\n```', '\n[[value:private]]'):
                yield StreamTextDelta(part)
            response.text = body
        yield StreamComplete(response)


def savings_card_reviewer(fault=None):
    class Reviewer(_NativeProductModel):
        def review_live(self, view):
            if fault not in {'withheld', 'invalid_correction'}:
                return super().review_live(view)
            slot, = [key for key, part in view['parts'].items() if part['text'].startswith(BAD_LINE)]
            assert '2502' in view['parts'][slot]['text']
            self.review_texts.add(view['parts'][slot]['text'])
            decisions = json.loads(super().review_live(view).text)
            decisions['decisions'][slot] = {'disposition': 'gap', 'reason': '售价原值不能给出实收。'}
            if fault == 'invalid_correction':
                decisions['decisions'][slot].update(disposition='fix', fixed_text='实收为 {{b999}}。')
            return Response(text=json.dumps(decisions, ensure_ascii=False))
    reviewer = Reviewer('', None, None, None, [], review_original=ORIGINAL)
    reviewer.review_texts.update(('数据概况', '月卡与周卡', '按周走势', '下一步核查',
                                  '## 数据概况', '## 月卡与周卡', '## 按周走势', '## 下一步核查',
                                  OVERVIEW, STRUCTURE, REPEAT, TREND, ADVICE))
    reviewer.review_titles.add(CHART_TITLE)
    return reviewer


@pytest.mark.parametrize('fault', [None, 'bad_reference', 'withheld', 'invalid_correction', 'save'])
def test_original_savings_card_question_preserves_values_and_keeps_candidate_private(engine, tmp_path, monkeypatch, fault):
    from plotly.graph_objects import Figure
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.context import use_agent_context
    from data_agent.session import history, history_store

    def html_only(*args, **kwargs):
        raise OSError('Use the real HTML file in this witness')

    monkeypatch.setattr(Figure, 'to_image', html_only)
    writes = []
    open_original = Path.open

    def observe_history_write(path, mode='r', *args, **kwargs):
        if any(flag in mode for flag in ('w', 'a', 'x')) and path.parent.name == 'open_savings_card':
            if path.name == 'conversation.jsonl' or path.name.startswith('conversation.json.'):
                writes.append({'file': path.name, 'mode': mode})
        return open_original(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', observe_history_write)
    raw = (Path('reference/test_doc') / FILE).read_bytes()
    assert sha256(raw).hexdigest() == SOURCE_HASH
    frame = pd.read_excel(io.BytesIO(raw), dtype={'user_id': str})
    assert (len(frame), frame['user_id'].nunique(), frame['售价'].sum()) == (71, 63, 2502)
    assert int(frame['user_id'].value_counts().ge(2).sum()) == 7
    assert round(100 * frame.loc[frame['商品名称'].eq('月卡'), '售价'].sum() / frame['售价'].sum(), 1) == 89.9
    weekly = frame.groupby(pd.Grouper(key='支付时间', freq='W'))['售价'].sum()
    assert weekly.tolist() == [1128, 555, 432, 252, 135]
    assert frame['支付时间'].max().day == 6
    author = SavingsCardAuthor(fault)
    reviewer = savings_card_reviewer(fault)
    attempted_save = []
    if fault == 'save':
        from data_agent.session import history

        def fail_save(session_id, messages, assistant_message, state, answer, *args, **kwargs):
            attempted_save.append(answer['answer_id'])
            raise OSError('Original accepted-answer write unavailable')

        monkeypatch.setattr(history, 'commit_accepted_answer', fail_save)
    app, manager = _app(author, reviewer)
    sid = 'open_savings_card'
    with app.test_client() as http:
        uploaded = http.post('/api/upload', data={'file': (io.BytesIO(raw), FILE)})
        assert uploaded.status_code == 200
        ticket = uploaded.get_json()
        assert ticket['sha256'] == 'sha256:' + SOURCE_HASH
        author.tickets = {'orders': ticket}
        events = _events(http.post('/api/chat', json={'session_id': sid, 'message': ORIGINAL, 'uploads': [ticket]}))
        evidence = {'events': events, 'review': reviewer.audit_requests, 'calls': author.calls,
                    'history_opened_for_write': writes}
        (tmp_path / 'open-savings-card.json').write_text(json.dumps(evidence, ensure_ascii=False), encoding='utf-8')
        names = [event for event, _ in events]
        assert names.index('llm_call_start') < names.index('tool_call') < names.index('tool_result')
        assert 'suspended' not in names and 'draft_delta' not in names
        assert not any(word in json.dumps(events) for word in (PRIVATE, 'PRIVATE_DECLARATION', '[[value:private]]'))
        assert not writes
        end, = [row for event, row in events if event == 'turn_end']
        if fault == 'save':
            assert len(attempted_save) == 1 and len(reviewer.audit_requests) == 1
            assert end['status'] == 'failed' and not end.get('answer_id') and 'text_delta' not in names
            assert not any(m.get('answer_ref') for m in load_session(sid)['messages'])
            return
        assert end['status'] == 'completed' and end['answer_id'], events[-4:]
        assert len(reviewer.audit_requests) == 1
        meta, canonical = history_store.read_history(history._sessions_dir(), sid)
        assert meta['history_revision'] and meta['message_count'] == len(canonical)
        stored_answer, = [row for row in canonical if row.get('answer_id') == end['answer_id']]
        assert stored_answer.get('answer_ref') and 'content' not in stored_answer
        published_run = history_store.read_run(history._sessions_dir(), sid)
        assert published_run['answer_id'] == end['answer_id'] and published_run['status'] == 'completed'
        reply, = [m for m in load_session(sid)['messages'] if m.get('answer_id') == end['answer_id']]
        saved = read_answer(sid, reply['answer_ref'])
        body = saved['body']
        for paragraph in (OVERVIEW, STRUCTURE, REPEAT, TREND, ADVICE):
            assert paragraph in body and paragraph in reviewer.audit_requests[0]['rendered_candidate']
        assert body == end['reply_content'] and body.index(OVERVIEW) < body.index(STRUCTURE) < body.index(TREND)
        assert BAD_LINE not in body and 'unknown_ref' not in body
        assert body.count('2502') == 1
        if fault in {'bad_reference', 'invalid_correction'}:
            assert saved['issues'], saved['render_trace']
        assert 'transform_data' not in body and 'measurement_records' not in body and 'group_aggregate' not in body
        assert len(end['reply_artifacts']) == 1
        path = end['reply_artifacts'][0]['path']
        chart = http.get('/api/files/' + path)
        assert chart.status_code == 200 and b'Plotly.newPlot' in chart.data
        loop = manager.get(sid)
        chart_receipt, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'create_chart']
        with use_agent_context(loop.context):
            _, _, chart_output, _ = load_receipt_result(session_id=sid, receipt_id=chart_receipt['id'])
            results = {row['arguments']['save_as']: load_receipt_result(session_id=sid, receipt_id=row['id'])[2]
                       for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'transform_data'}
        groups = {row['商品名称']: (row['售价_size'], row['售价_sum'])
                  for row in results['card_types']['measurement_records']}
        assert groups == {'月卡': (50, 2250), '周卡': (21, 252)}
        users = results['order_counts']['measurement_records']
        assert len(users) == 63 and sum(row['售价_size'] >= 2 for row in users) == 7
        from data_agent.config import get_config
        chart_meta = json.loads((get_config().sessions_resolved / sid / chart_output['chart_metadata_ref']).read_bytes())
        trace = chart_meta['figure']['data'][0]
        series = trace['y']
        if isinstance(series, dict):
            series = np.frombuffer(b64decode(series['bdata'], validate=True), dtype=series['dtype']).tolist()
        assert series == weekly.tolist()
        assert pd.to_datetime(trace['x']).tolist() == weekly.index.tolist()
        refreshed = http.get('/api/sessions/' + sid).get_json()
        current, = [m for m in refreshed['messages'] if m.get('answer_id') == end['answer_id']]
        assert current['content'] == body and current['accepted_artifacts'] == end['reply_artifacts']
        process = [m for m in refreshed['messages'] if m['role'] == 'tool']
        assert any(m['progress_status'] == 'done' for m in process)
        if fault is None:
            evidence_route = '/replies/' + current['reply_id'] + '/evidence'
            original_evidence = http.get('/api/sessions/' + sid + evidence_route)
            assert original_evidence.status_code == 200
            branch = http.post('/api/sessions/' + sid + '/branch', json={'branch_name': '历史结果'}).get_json()
            assert branch['success'], branch
            child = branch['session_id']
            _, stored_branch = history_store.read_history(history._sessions_dir(), child)
            inherited, = [row for row in stored_branch if row.get('inherited_answer_ref')]
            assert inherited['inherited_answer_ref']['answer_id'] == end['answer_id']
            assert 'content' not in inherited and not inherited.get('answer_ref')
            assert http.delete('/api/sessions/' + sid).get_json()['deleted']

            from data_agent.web.app import create_app
            cold = create_app().test_client()
            assert cold.get('/api/sessions/' + sid).status_code == 404
            assert cold.get('/api/sessions/' + sid + evidence_route).status_code == 404
            assert cold.get('/api/files/' + path).status_code == 404
            child_reply, = [m for m in cold.get('/api/sessions/' + child).get_json()['messages']
                            if m.get('answer_id') == end['answer_id']]
            assert child_reply['content'] == body and child_reply['reply_id'] == current['reply_id']
            scoped, = child_reply['accepted_artifacts']
            assert scoped['path'] == path
            assert child_reply['reply_placements'] == current['reply_placements']
            assert cold.get('/api/files/' + path + '?' + scoped['reply_query']).data == chart.data
            from data_agent.session.history import list_analyses
            listed, = [row for row in list_analyses(child) if row['reply_id'] == current['reply_id']]
            assert listed['body'] == body
            assert cold.get('/api/files/' + path, query_string={'session_id': child, 'reply_id': 'unrelated'}).status_code == 404
            preserved = cold.get('/api/sessions/' + child + evidence_route)
            assert preserved.data == original_evidence.data
            assert preserved.headers['X-Accepted-Answer-SHA256'] == original_evidence.headers['X-Accepted-Answer-SHA256']
            version = saved['source_snapshot']['data_identities']['orders']['version_id']
            revoke_route = f'/api/sessions/{sid}/datasets/orders/revoke'
            wrong_version = cold.post(revoke_route, json={'version_id': version + '_wrong'})
            assert wrong_version.status_code == 404, wrong_version.json
            assert cold.get('/api/files/' + path + '?' + scoped['reply_query']).status_code == 200
            assert cold.post(revoke_route, json={'version_id': version}).status_code == 200
            restricted = cold.get('/api/sessions/' + child).get_json()
            restricted_reply, = [msg for msg in restricted['messages'] if msg.get('answer_id') == end['answer_id']]
            assert restricted_reply['source_access'] == 'restricted'
            assert '2502' not in restricted_reply['content'] and not restricted_reply['accepted_artifacts']
            assert restricted_reply['reply_placements'] == []
            listed, = [row for row in list_analyses(child) if row['reply_id'] == current['reply_id']]
            assert listed['body'] == restricted_reply['content']
            evidence = cold.get('/api/sessions/' + child + evidence_route)
            assert evidence.status_code == 200 and evidence.json['source_access'] == 'restricted'
            assert '2502' not in evidence.get_data(as_text=True)
            assert cold.get('/api/files/' + path + '?' + scoped['reply_query']).status_code == 404
            assert read_answer(sid, reply['answer_ref']) == saved


INCOME_ORIGINAL = '按这份省钱卡订单计算收入。'
INCOME_QUESTION = '本次的“收入”是售价列合计，还是扣除退款后的实际到账？'


def savings_card_income_clients(choice):
    allowed = choice == 'listed_price'
    explanation = ('按本次确认，仅汇总原售价列，合计 2502，单位未声明。'
                   if allowed else '本表没有实际到账或退款金额，无法计算实收。需要交易入账和退款明细。')
    actions = [('ask_user_question', {
        'question': INCOME_QUESTION, 'confirmation_type': 'metric_scope',
        'blocking_reason': '售价列与实际到账的口径不同，会改变收入结果。',
        'options': [{'label': '仅按售价列合计', 'value': 'listed_price'},
                    {'label': '按实际到账核实', 'value': 'cash_receipt'}],
    })]
    if allowed:
        actions.append(('describe_dataset', {'name': 'orders', 'sum_columns': ['售价']}))
    author = _NativeProductModel(explanation, None, None, None, [], actions, batch_actions=False,
                                 terminal_content=[{'text': explanation}], product_filters=[])
    reviewer = _NativeProductModel('', None, None, None, [], review_original=INCOME_ORIGINAL,
                                   expected_result_available=allowed)
    reviewer.review_texts.add(explanation)
    return author, reviewer, explanation


@pytest.mark.parametrize('choice', ['listed_price', 'cash_receipt'])
def test_savings_card_income_scope_uses_original_file_and_actual_confirmation(engine, choice):
    from data_agent.agent.confirmation import runtime as confirmation_runtime
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer

    allowed = choice == 'listed_price'
    author, reviewer, explanation = savings_card_income_clients(choice)
    app, manager = _app(author, reviewer)
    raw = (Path('reference/test_doc') / FILE).read_bytes()
    assert sha256(raw).hexdigest() == SOURCE_HASH
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), FILE)}).get_json()
        assert ticket['sha256'] == 'sha256:' + SOURCE_HASH
        author.tickets = {'orders': ticket}
        original_payload = {'message': INCOME_ORIGINAL, 'uploads': [ticket], 'request_key': 'savings-income-first-send'}
        initial_response = http.post('/api/chat', json=original_payload)
        sid = initial_response.headers['X-Data-Agent-Session-Id']
        initial = _events(initial_response)
        initial_run, = [row['run_state'] for event, row in initial if event == 'turn_end']
        assert http.post('/api/chat', json=original_payload).status_code == 409
        assert http.post('/api/chat', json={**original_payload, 'message': '改变的报价口径'}).status_code == 409
        card, = [row for event, row in initial if event == 'suspended']
        assert card['question'] == INCOME_QUESTION and {row['value'] for row in card['options']} == {'listed_price', 'cash_receipt'}
        loop = manager.get(sid)
        service = confirmation_runtime.confirmation_service(loop)
        before = service.checkpoint(sid)
        assert before.confirmation_id == card['confirmation_id']
        assert 'describe_dataset' not in author.calls and not reviewer.audit_requests
        choice_payload = {'session_id': sid, 'confirmation_id': before.confirmation_id, 'user_response': choice,
                          'expected_version': before.version, 'idempotency_key': 'savings_income_scope'}
        events = _events(http.post('/api/chat/resume', json=choice_payload))
        end, = [row for event, row in events if event == 'turn_end']
        assert end['status'] == 'completed' and end.get('answer_id'), events[-4:]
        assert end['run_state']['request_id'] == initial_run['request_id']
        assert end['run_state']['turn_id'] != initial_run['turn_id']
        assert len(reviewer.audit_requests) == 1
        assert service.get(sid, before.confirmation_id).response == choice
        reply, = [m for m in load_session(sid)['messages'] if m.get('answer_id') == end['answer_id']]
        answer = read_answer(sid, reply['answer_ref'])
        assert answer['body'] == end['reply_content'] and explanation in answer['body']
        assert answer['source_snapshot']['confirmation_refs']
        measured = [row for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'describe_dataset']
        if allowed:
            assert len(measured) == 1 and measured[0]['arguments']['sum_columns'] == ['售价']
            assert any(row['value'] == 2502 for row in answer['source_snapshot']['claims'])
        else:
            assert not measured and '2502' not in answer['body']
            assert all(row['status'] != 'answered' for row in answer['requirement_outcomes'])
        calls_before_replay = list(author.calls)
        cold_app, _ = _app(author, reviewer)
        with cold_app.test_client() as cold:
            first_send_retry = cold.post('/api/chat', json=original_payload)
            assert first_send_retry.headers['X-Data-Agent-Session-Id'] == sid
            retry_end, = [row for event, row in _events(first_send_retry) if event == 'turn_end']
            assert retry_end['reply_id'] == end['reply_id'] and retry_end['answer_id'] == end['answer_id']
            assert retry_end['reply_content'] == end['reply_content']
            replay = _events(cold.post('/api/chat/resume', json=choice_payload))
            replay_end, = [row for event, row in replay if event == 'turn_end']
            assert replay_end['status'] == 'completed' and replay_end['answer_id'] == end['answer_id']
            assert replay_end['reply_content'] == end['reply_content']
        assert author.calls == calls_before_replay and len(reviewer.audit_requests) == 1
        assert [m['answer_ref'] for m in load_session(sid)['messages'] if m.get('answer_ref')] == [reply['answer_ref']]


def _crash_savings_publication(phase, session_id):
    from data_agent.llm.client import LLMClient
    import sqlite3

    from data_agent.session import history_store
    from data_agent.web.app import create_app
    from data_agent.config import get_config

    def forbidden(*args, **kwargs):
        raise AssertionError('A real provider is outside this regression')

    LLMClient.chat = LLMClient.chat_once = LLMClient.stream_chat_structured = forbidden
    if phase == 'cold':
        with create_app().test_client() as http:
            response = http.get('/api/sessions/' + session_id)
            assert response.status_code == 200
            payload = response.get_json()
        originals = list((get_config().sessions_resolved / session_id / 'analyses').glob('answer_*.json'))
        answers = [m for m in payload['messages'] if m.get('answer_id')]
        print(json.dumps({
            'run': payload['run_state'],
            'answers': [(m['answer_id'], m['reply_id'], m['content']) for m in answers],
            'originals': len(originals),
        }))
        return

    author, reviewer, _ = savings_card_income_clients('listed_price')
    app, _ = _app(author, reviewer)
    with app.test_client() as http:
        uploaded = http.post('/api/upload', data={'file': (io.BytesIO((Path('reference/test_doc') / FILE).read_bytes()), FILE)})
        ticket = uploaded.get_json()
        assert uploaded.status_code == 200 and ticket['sha256'] == 'sha256:' + SOURCE_HASH
        author.tickets = {'orders': ticket}
        events = _events(http.post('/api/chat', json={'session_id': session_id, 'message': INCOME_ORIGINAL,
                                                     'uploads': [ticket]}))
        card, = [row for event, row in events if event == 'suspended']
        connect = sqlite3.connect

        class CrashAtCommit(sqlite3.Connection):
            def commit(self):
                row = self.execute("SELECT state FROM runs WHERE session_id = ?", (session_id,)).fetchone()
                state = json.loads(row[0]) if row else {}
                if state.get("status") != "completed" or not state.get("answer_id"):
                    return super().commit()
                reference, = (json.loads(raw) for (raw,) in self.execute(
                    "SELECT payload FROM messages WHERE session_id = ? ORDER BY ordinal", (session_id,))
                    if json.loads(raw).get("reply_id") == state["reply_id"] and json.loads(raw).get("answer_ref"))
                assert reference["answer_ref"]["answer_id"] == state["answer_id"]
                assert state["request_id"]
                if phase == "before_commit":
                    os._exit(61)
                super().commit()
                os._exit(62)

        def instrumented_connect(*args, **kwargs):
            return connect(*args, factory=CrashAtCommit, **kwargs)

        history_store.sqlite3.connect = instrumented_connect
        _events(http.post('/api/chat/resume', json={
            'session_id': session_id, 'confirmation_id': card['confirmation_id'],
            'expected_version': card['version'], 'idempotency_key': 'sqlite-crash',
            'user_response': 'listed_price',
        }))
    raise AssertionError('Missing process interruption at the publication boundary')


@pytest.mark.parametrize(('phase', 'exit_code'), [('before_commit', 61), ('after_commit', 62)])
def test_savings_card_cold_run_and_reply_agree_after_process_interruption(tmp_path, phase, exit_code):
    environment = dict(os.environ, SESSIONS_DIR=str(tmp_path / 'sessions'), WORKSPACE_DIR=str(tmp_path / 'workspace'),
                       API_KEY='offline-only', API_BASE='http://127.0.0.1:9', MODEL_CONTEXT_TOKENS='1000000',
                       MODEL_MAX_OUTPUT_TOKENS='128000', MODEL_TOKENIZER='tiktoken:o200k_base',
                       DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED='0')
    environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    child = [sys.executable, '-c', 'import sys; from tests.test_savings_card_open_analysis import '
             '_crash_savings_publication; _crash_savings_publication(*sys.argv[1:])']
    sid = 'savings_interrupted'
    interrupted = subprocess.run([*child, phase, sid], env=environment, capture_output=True, timeout=60)
    assert interrupted.returncode == exit_code, interrupted.stderr.decode(errors='replace')
    cold = subprocess.run([*child, 'cold', sid], env=environment, capture_output=True, timeout=30, check=True)
    result = json.loads(cold.stdout.splitlines()[-1])
    assert result['originals'] == 1
    if phase == 'before_commit':
        assert result['run']['status'] == 'unknown' and not result['answers']
    else:
        (answer_id, reply_id, body), = result['answers']
        assert result['run']['status'] == 'completed' and result['run']['answer_id'] == answer_id
        assert result['run']['reply_id'] == reply_id and result['run']['request_id']
        assert '售价列' in body and '2502' in body and '单位未声明' in body
