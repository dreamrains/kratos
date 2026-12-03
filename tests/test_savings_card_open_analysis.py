"""The archived open question through the current upload, stream and reply readers."""
from base64 import b64decode
from hashlib import sha256
import io
import json
from pathlib import Path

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
            self.chart_slots = public_product_slots(view, [{'kind': 'artifact'}])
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
    from data_agent.session import history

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

    write_snapshot = history._write_json_atomic
    history_bytes = []

    def observe_snapshot(path, value):
        write_snapshot(path, value)
        if path.parent.name == 'open_savings_card' and path.name == 'conversation.json':
            history_bytes.append(path.stat().st_size)

    monkeypatch.setattr(Path, 'open', observe_history_write)
    monkeypatch.setattr(history, '_write_json_atomic', observe_snapshot)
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
                    'history_snapshot_bytes': history_bytes, 'history_opened_for_write': writes}
        (tmp_path / 'open-savings-card.json').write_text(json.dumps(evidence, ensure_ascii=False), encoding='utf-8')
        names = [event for event, _ in events]
        assert names.index('llm_call_start') < names.index('tool_call') < names.index('tool_result')
        assert 'suspended' not in names and 'draft_delta' not in names
        assert not any(word in json.dumps(events) for word in (PRIVATE, 'PRIVATE_DECLARATION', '[[value:private]]'))
        assert history_bytes and all(item['file'] != 'conversation.jsonl' for item in writes)
        end, = [row for event, row in events if event == 'turn_end']
        if fault == 'save':
            assert len(attempted_save) == 1 and len(reviewer.audit_requests) == 1
            assert end['status'] == 'failed' and not end.get('answer_id') and 'text_delta' not in names
            assert not any(m.get('answer_ref') for m in load_session(sid)['messages'])
            return
        assert end['status'] == 'completed' and end['answer_id'], events[-4:]
        assert len(reviewer.audit_requests) == 1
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
    sid = 'savings_card_income_' + choice
    raw = (Path('reference/test_doc') / FILE).read_bytes()
    assert sha256(raw).hexdigest() == SOURCE_HASH
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), FILE)}).get_json()
        assert ticket['sha256'] == 'sha256:' + SOURCE_HASH
        author.tickets = {'orders': ticket}
        initial = _events(http.post('/api/chat', json={'session_id': sid, 'message': INCOME_ORIGINAL, 'uploads': [ticket]}))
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
