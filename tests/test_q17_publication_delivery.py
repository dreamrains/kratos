"""Accepted composition and downloads through the original savings-card request."""

from hashlib import sha256
import io
import json
from pathlib import Path
import re

import pytest

from data_agent.llm.client import Response, StreamComplete
from tests.support.publication_runtime import public_product_slots
from tests.test_savings_card_open_analysis import (
    ADVICE, CHART_TITLE, FILE, ORIGINAL, OVERVIEW, REPEAT, SOURCE_HASH, STRUCTURE, TREND,
    SavingsCardAuthor, savings_card_reviewer,
)
from tests.test_shared_contract_normal_chains import _app, _events, engine  # noqa: F401


EXPORT_REQUEST = ORIGINAL + '，并导出每周售价合计表。'
EMPTY = '## 待核归因'
FALSE_CAUSE = '渠道投放缩减已证实导致了订单下降。'
EXPORT_NOTE = '每周售价合计表可下载。'


class PublicationAuthor(SavingsCardAuthor):
    def __init__(self, *, export=False, fault=False):
        super().__init__()
        self.export = export
        self.inject_fault = fault
        if export:
            self.actions.append(('export_data', {'name': 'weekly', 'path': 'output/week.csv', 'fmt': 'csv'}))

    def stream_chat_structured(self, *args, **kwargs):
        for event in super().stream_chat_structured(*args, **kwargs):
            if isinstance(event, StreamComplete) and not event.response.tool_calls:
                if self.inject_fault:
                    event.response.text = event.response.text.replace('## 下一步核查',
                        '\n\n'.join([EMPTY, FALSE_CAUSE, '## 下一步核查']))
                if self.export:
                    system = kwargs['system'].split('</accepted_answer_contract>\n', 1)[1]
                    selected, = public_product_slots(json.loads(system), [{'kind': 'artifact', 'tool': 'export_data'}])
                    event.response.text += '\n\n' + EXPORT_NOTE + '\n\n[[product:' + selected + ']]'
            yield event


def publication_reviewer(*, export=False, fault=False):
    reviewer = savings_card_reviewer()
    if export:
        reviewer.review_originals = {EXPORT_REQUEST}
        reviewer.review_texts.add(EXPORT_NOTE)
    original = reviewer.review_live
    if fault:
        reviewer.review_texts.update((EMPTY, FALSE_CAUSE))

        def review(view):
            response = original(view)
            decisions = json.loads(response.text)
            slot, = [key for key, part in view['parts'].items() if part['text'] == FALSE_CAUSE]
            decisions['decisions'][slot] = {'disposition': 'gap', 'reason': '没有渠道投放记录。'}
            return Response(text=json.dumps(decisions, ensure_ascii=False))

        reviewer.review_live = review
    return reviewer


def assert_savings_card_value(body):
    """Check the outcome's metric identity, actual scope and strength of claims."""
    for expression in (
        r'71\s*笔订单',
        r'按用户\s*ID\s*去重有\s*63\s*人',
        r'售价列合计\s*2502，单位未声明，实收及退款金额未知',
        r'月卡有\s*50\s*笔，售价合计\s*2250，占全部售价的\s*89\.9%',
        r'两笔及以上订单的为\s*7\s*人，占\s*63\s*人的\s*11\.1%',
        r'不能判断到期续费',
        r'按支付时间归入以周日截止的日历周',
        r'最后一周只有\s*3\s*笔、合计\s*135，原表支付时间只到\s*5\s*月\s*6\s*日',
        r'下降原因仍待验证.*促销变化和渠道构成都可能影响趋势',
        r'若拿到投放及退款记录，先按同一完整周分渠道核对，再决定是否调整预算',
    ):
        assert re.search(expression, body), expression
    for historical_error in (
        '月卡是绝对收入主力', '增长靠拉新驱动', '已证实导致了订单下降',
        '实际变换方法：group', 'transform\\_data', 'measurement\\_records',
    ):
        assert historical_error not in body, historical_error
    assert '## 一、数据概况\n\n##' not in body
    assert body.count('2502') == 1


def test_historical_attribution_fails_with_all_correct_numbers():
    correct = '\n\n'.join([OVERVIEW, STRUCTURE, REPEAT, TREND, ADVICE])
    assert_savings_card_value(correct)
    with pytest.raises(AssertionError, match='增长靠拉新驱动'):
        assert_savings_card_value(correct + '\n\n**增长靠拉新驱动**')


def test_publication_composition(engine, monkeypatch):
    from plotly.graph_objects import Figure

    def html_only(*args, **kwargs):
        raise OSError('Exercise the actual HTML chart.')

    monkeypatch.setattr(Figure, 'to_image', html_only)
    raw = (Path('reference/test_doc') / FILE).read_bytes()
    assert sha256(raw).hexdigest() == SOURCE_HASH
    author = PublicationAuthor(export=True, fault=True)
    reviewer = publication_reviewer(export=True, fault=True)
    app, _ = _app(author, reviewer)
    with app.test_client() as http:
        response = http.post('/api/upload', data={'file': (io.BytesIO(raw), FILE)})
        assert response.status_code == 200
        ticket = response.get_json()
        author.tickets = {'orders': ticket}
        events = _events(http.post('/api/chat', json={
            'session_id': 'card', 'message': EXPORT_REQUEST, 'uploads': [ticket],
        }))
        end, = [payload for name, payload in events if name == 'turn_end']
        assert end['status'] == 'completed' and end['answer_id'], events[-4:]
        audit, = reviewer.audit_requests
        candidate = audit['rendered_candidate']
        assert EMPTY + '\n\n' + FALSE_CAUSE in candidate
        body = end['reply_content']
        assert EMPTY not in body and FALSE_CAUSE not in body
        assert_savings_card_value(body)
        positions = [body.index(text) for text in (OVERVIEW, STRUCTURE, TREND, CHART_TITLE, ADVICE, EXPORT_NOTE)]
        assert positions == sorted(positions)
        assert '/api/files/' not in body and '[[product:' not in body
        artifacts = {item['type']: item for item in end['reply_artifacts']}
        chart = artifacts['chart']
        data = next(item for item in artifacts.values() if item['type'] != 'chart')
        placed = {item['artifact_id']: body[item['start']:item['end']] for item in end['reply_placements']}
        assert CHART_TITLE in placed[chart['id']]
        assert data['id'] in placed
        for artifact in (chart, data):
            opened = http.get('/api/files/' + artifact['path'])
            assert opened.status_code == 200 and artifact['sha256'] == 'sha256:' + sha256(opened.data).hexdigest()
            if artifact == chart:
                assert b'Plotly.newPlot' in opened.data
            else:
                import pandas as pd
                weekly = pd.read_csv(io.BytesIO(opened.data))
                assert weekly['售价'].tolist() == [1128, 555, 432, 252, 135]

    # A fresh Web manager reads the same AcceptedAnswer and original files.
    cold, _ = _app(PublicationAuthor(), publication_reviewer())
    with cold.test_client() as http:
        saved, = [row for row in http.get('/api/sessions/card').get_json()['messages'] if row.get('answer_id')]
        assert (saved['answer_id'], saved['content']) == (end['answer_id'], body)
        assert saved['reply_placements'] == end['reply_placements']
        assert saved['accepted_artifacts'] == end['reply_artifacts']
