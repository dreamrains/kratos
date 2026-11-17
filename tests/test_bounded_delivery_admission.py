"""Bounded local chart license and the M06 host-rendered single next step.

The 8fb5051 originals pinned the two delivery gaps: M03's charts surfaced
after the comparisons consumed the original single C14, and M06's confirmed
missing object stopped the turn without any user-visible step. These
witnesses drive the same round structure through the normal HTTP entry.
"""
import io
import json

import pytest

from tests.test_n2_publication_simplification import MATRIX, ReceiptAuthor, comparison_registration, sealed_file
from tests.test_n2_request_delivery import RemainingReview
from tests.support.n2_browser_author import missing_orders_action
from tests.test_shared_contract_normal_chains import _app, _answer, _events
from tests.test_web_upload_binding import isolated_storage
from tests.support.publication_runtime import published_refs

MATRIX_DATA = json.loads(MATRIX.read_text('utf-8'))['scenario_inputs']
M03_PROMPT = MATRIX_DATA['M03']['prompts'][0]
M06_PROMPT = MATRIX_DATA['M06']['prompts'][0]
M03_SOURCES = ['M03-source-1', 'M03-source-2', 'M03-source-3', 'M03-source-4', 'M03-source-5', 'M03-source-6']


def _upload(http, name):
    raw = sealed_file(name + '.csv')
    response = http.post('/api/upload', data={'file': (io.BytesIO(raw), name + '.csv')},
                         content_type='multipart/form-data')
    assert response.status_code == 200
    return response.get_json()


def _current_root(state, request_id):
    return next(r for r in state.answer_requirements if r.get('request_root')
                and r.get('source_message_ref') == request_id)


def _last_request_id(loop):
    return next(m['request_id'] for m in reversed(loop.messages)
                if m.get('role') == 'user' and m.get('request_id'))


class _M03Author(ReceiptAuthor):
    """Sealed round structure: register and compare first, charts after."""

    def __init__(self, sources, *, raw_scale=True, render_charts=True, chart_request=M03_PROMPT):
        comparisons = [('compare_periods', {
            'name': n, 'date_col': 'date', 'metrics': ['amount'],
            'period_a': '2026-09-01~2026-09-01', 'period_b': '2026-09-02~2026-09-02'}) for n in sources]
        start = (comparison_registration(sources, chart_request) if chart_request
                 else ('start_analysis', {'datasets': sources}))
        super().__init__([start] + comparisons,
                         lambda row: row.get('target', {}).get('tool') in {'compare_periods', 'create_chart'}
                         and (row.get('kind') != 'claim' or row.get('target', {}).get('statistic') in {'sum', 'rows', 'difference'}),
                         [{'purpose': 'limitation', 'text': '各来源单位未声明；相邻两日比较不证明因果。'}])
        # The sealed proposal omitted scale_mode.
        chart = {'chart_type': 'bar', 'data': sources[0], 'purpose': 'evidence', 'x_col': 'date',
                 'y_col': 'amount', 'title': sources[0] + ' 两日金额对比'}
        if raw_scale:
            chart['scale_mode'] = 'raw'
        self.charts = [('create_chart', dict(chart, data=n, title=n + ' 两日金额对比'))
                       for n in sources] if render_charts else []
        self.chart_round = False

    def chat(self, messages, system='', tools=None, **kwargs):
        from data_agent.llm.client import Response, ToolCall
        offered = {(tool.get('function', tool))['name'] for tool in tools} if tools else set()
        # Discovery first, as in the sealed run; charts only after the
        # executed comparisons.
        if ('</accepted_answer_contract>\n' in system and self.charts and not self.actions
                and not self.chart_round):
            if 'create_chart' not in offered:
                return Response(tool_calls=[ToolCall('find_charts', 'tool_search',
                                                     {'keyword': 'create_chart 图表'})])
            self.chart_round = True
            batch, self.charts = self.charts, []
            return Response(tool_calls=[ToolCall(f'chart_{i}', name, args)
                                        for i, (name, args) in enumerate(batch)])
        return super().chat(messages, system=system, tools=tools, **kwargs)


@pytest.mark.parametrize('chart_mode', ['explicit_raw', 'omitted_scale', 'missing'])
def test_m03_bounded_local_charts_follow_the_single_c14_comparisons(tmp_path, isolated_storage, chart_mode):
    app, manager = _app(ReceiptAuthor([], lambda row: False), RemainingReview())
    sid = 'm03_bounded_charts_' + tmp_path.name
    author = _M03Author(M03_SOURCES, raw_scale=chart_mode == 'explicit_raw',
                        render_charts=chart_mode != 'missing')
    if chart_mode == 'omitted_scale':
        # 3623c00 #0001 stitched the two sentences around the disclosure
        # instruction and the upload annotations. The six verified tickets
        # and original scope decide which sources are registered.
        stitched = ('请分别比较当前六个来源在 2026-09-01 与 2026-09-02 的金额变化，并保留全部来源。'
                    '正文逐来源给出两日金额、绝对变化、相对变化和记录数；'
                    '请同时展示六个来源各自的图表，保留原单位与来源身份。')
        assert stitched not in M03_PROMPT
        author.actions[0][1]['obligations'] = [
            {'dataset': name, 'source_text': stitched} for name in M03_SOURCES]
    review = RemainingReview()
    review.authorization_permissions = 'all'
    with app.test_client() as http:
        tickets = {name: _upload(http, name) for name in M03_SOURCES}
        author.tickets = dict(tickets)
        loop = manager.get(sid)
        if loop is None:
            manager._client_factory = lambda **_: author
            manager._auxiliary_client_factory = lambda: review
        else:
            loop.client, loop.auxiliary_llm_client = author, review
        events = _events(http.post('/api/chat', json={
            'session_id': sid, 'message': M03_PROMPT, 'uploads': list(tickets.values())}))
        assert not author.errors, author.errors
        _, _, answer = _answer(http, manager, sid, events)
        state = manager.get(sid).context.analysis_state
        root = _current_root(state, _last_request_id(manager.get(sid)))
        # The six verified comparisons stay bound and delivered.
        compares = [r for r in state.tool_receipts if r['tool_name'] == 'compare_periods'
                    and r['request_requirement_id'] == root['id']]
        assert len(compares) == 6
        # Exactly one authorization SDK round: the charts never reopen C14.
        assert len(review.authorization_requests) == 1, review.authorization_requests
        # Each chart carries the host evidence binding to its producing receipt.
        charts = [r for r in state.tool_receipts if r['tool_name'] == 'create_chart'
                  and r['request_requirement_id'] == root['id']]
        artifacts = [c for c in answer['source_snapshot']['artifacts']
                     if c['id'] in published_refs(answer, 'artifact')]
        outcome, = answer['requirement_outcomes']
        if chart_mode == 'missing':
            assert not charts and not artifacts
            assert outcome['status'] == 'partial'
            gaps = answer['source_snapshot']['requirements'][0]['pending_deliveries']
            assert {d['datasets'][0] for d in gaps if d['kind'] == 'chart'} == set(M03_SOURCES)
        else:
            assert len(charts) == len(artifacts) == 6
            assert outcome['status'] == 'answered'



@pytest.mark.parametrize('mode', ['synonym', 'synonym_missing', 'forbidden', 'unproposed'])
def test_m03_per_source_chart_directive_and_rejection_through_http(tmp_path, isolated_storage, mode):
    original = '请同时展示六个来源各自的图表，保留原单位与来源身份。'
    assert M03_PROMPT.count(original) == 1
    request = M03_PROMPT.replace(original,
        '本轮不要绘图。' if mode == 'forbidden' else '请给每个来源画一张图，保留原单位与来源身份。')
    model = _M03Author(M03_SOURCES, raw_scale=False, render_charts=mode != 'synonym_missing',
                       chart_request=request if mode in {'synonym', 'synonym_missing'} else None)
    if mode in {'forbidden', 'unproposed'}:
        model.charts = model.charts[:1]
    class Review(RemainingReview):
        def chat(self, messages, system='', **kwargs):
            from data_agent.agent.publication.live_review import INSTRUCTIONS
            from data_agent.llm.client import Response
            response = super().chat(messages, system=system, **kwargs)
            if mode != 'unproposed' or system != INSTRUCTIONS:
                return response
            body = json.loads(response.text)
            for slot, part in self.wire[-1]['parts'].items():
                if part['kind'] == 'request':
                    body['decisions'][slot] = {'disposition': 'gap', 'reason': '原问要求的逐源图表尚未交付。'}
            return Response(text=json.dumps(body, ensure_ascii=False))

    reviewer = Review()
    reviewer.authorization_permissions = 'all'
    app, manager = _app(model, reviewer)
    sid = 'm03_per_source_' + tmp_path.name
    with app.test_client() as http:
        model.tickets = {name: _upload(http, name) for name in M03_SOURCES}
        events = _events(http.post('/api/chat', json={
            'session_id': sid, 'message': request, 'uploads': list(model.tickets.values())}))
        (tmp_path / 'm03-chart-directive-wire.json').write_text(json.dumps({
            'request': request, 'events': events, 'authorization': reviewer.authorization_requests,
        }, ensure_ascii=False), encoding='utf-8')
        _, _, answer = _answer(http, manager, sid, events)
    loop = manager.get(sid)
    root = _current_root(loop.context.analysis_state, _last_request_id(loop))
    receipts = [r for r in loop.context.analysis_state.tool_receipts if r['request_requirement_id'] == root['id']]
    comparisons = [r for r in receipts if r['tool_name'] == 'compare_periods']
    charts = [r for r in receipts if r['tool_name'] == 'create_chart']
    assert len(comparisons) == 6
    c14, = reviewer.authorization_requests
    assert {slot['name'] for slot in c14['proposed_actions'].values()} == {'compare_periods'}
    pending = answer['source_snapshot']['requirements'][0]['pending_deliveries']
    missing = {d['datasets'][0] for d in pending if d['kind'] == 'chart'}
    accepted = [a for a in answer['source_snapshot']['artifacts'] if a['id'] in published_refs(answer, 'artifact')]
    outcome, = answer['requirement_outcomes']
    (tmp_path / 'm03-chart-directive.json').write_text(json.dumps({
        'request': request, 'events': events, 'authorization': c14, 'answer': answer,
        'chart_receipts': charts, 'comparison_receipts': comparisons,
    }, ensure_ascii=False), encoding='utf-8')
    if mode == 'synonym':
        assert len(charts) == len(accepted) == 6 and not missing
        assert outcome['status'] == 'answered'
    else:
        assert not charts and not accepted
        if mode == 'synonym_missing':
            assert missing == set(M03_SOURCES) and outcome['status'] == 'partial'
        else:
            assert not missing
            assert outcome['status'] == ('partial' if mode == 'unproposed' else 'answered')
            assert any(name == 'tool_issue' and event.get('name') == 'create_chart'
                       and event.get('code') == 'execution_not_authorized' for name, event in events)


@pytest.mark.parametrize('fault', ['metric', 'window'])
def test_m03_chart_license_rejects_wrong_metric_or_window(tmp_path, isolated_storage, fault):
    app, manager = _app(ReceiptAuthor([], lambda row: False), RemainingReview())
    sid = 'm03_chart_negative_' + tmp_path.name

    class _WrongMetric(_M03Author):
        def __init__(self, sources):
            super().__init__(sources)
            if fault == 'window':
                comparison = self.actions[1][1]
                comparison['period_a'], comparison['period_b'] = comparison['period_b'], comparison['period_a']
            self.charts = [('create_chart', {
                'chart_type': 'bar', 'data': sources[0], 'purpose': 'evidence', 'x_col': 'date',
                'y_col': 'unknown_metric' if fault == 'metric' else 'amount', 'scale_mode': 'raw', 'title': 'wrong proof'})]

    author = _WrongMetric(M03_SOURCES)
    review = RemainingReview()
    review.authorization_permissions = 'all'
    with app.test_client() as http:
        tickets = {name: _upload(http, name) for name in M03_SOURCES}
        author.tickets = dict(tickets)
        manager._client_factory = lambda **_: author
        manager._auxiliary_client_factory = lambda: review
        events = _events(http.post('/api/chat', json={
            'session_id': sid, 'message': M03_PROMPT, 'uploads': list(tickets.values())}))
        (tmp_path / 'm03-rejected-chart-wire.json').write_text(json.dumps({
            'events': events, 'authorizations': review.authorization_requests,
        }, ensure_ascii=False), encoding='utf-8')
        assert not author.errors, author.errors
        loop = manager.get(sid)
        state = loop.context.analysis_state
        root = _current_root(state, _last_request_id(loop))
        compares = [r for r in state.tool_receipts if r['tool_name'] == 'compare_periods'
                    and r['request_requirement_id'] == root['id']]
        assert len(compares) == 6
        # The named-gap delivery keeps the verified comparisons and no chart.
        charts = [r for r in state.tool_receipts if r['tool_name'] == 'create_chart'
                  and r['request_requirement_id'] == root['id']]
        assert charts == []


@pytest.mark.parametrize('new_manager', [False, True])
def test_m06_confirmed_missing_object_renders_one_host_next_step(tmp_path, isolated_storage, new_manager):
    app, manager = _app(ReceiptAuthor([], lambda row: False), RemainingReview())
    sid = 'm06_missing_next_' + tmp_path.name
    actions = [missing_orders_action()]
    author = ReceiptAuthor(actions, lambda row: False,
                           [{'purpose': 'knowledge', 'text': '尚未取得该数据集；原分析未完成。'}])
    review = RemainingReview()
    review.authorization_permissions = 'all'
    with app.test_client() as http:
        manager._client_factory = lambda **_: author
        manager._auxiliary_client_factory = lambda: review
        events = _events(http.post('/api/chat', json={'session_id': sid, 'message': M06_PROMPT}))
        assert not author.errors, author.errors
        _, _, answer = _answer(http, manager, sid, events)
        loop = manager.get(sid)
        state = loop.context.analysis_state
        root = _current_root(state, _last_request_id(loop))
        # Zero data-computation receipts; nothing was fabricated.
        compute = [r for r in state.tool_receipts if r['request_requirement_id'] == root['id']
                   and r['tool_name'] not in {'start_analysis'}]
        assert compute == []
        body = answer['body']
        assert 'missing' in body and '上传' in body
        assert body.count('下一步') == 1, body
        assert not review.authorization_requests
        outcomes = [o['status'] for o in answer['requirement_outcomes'] if o['requirement_id'] == root['id']]
        assert outcomes and outcomes[0] != 'answered', outcomes
    question = '团队复盘会上讨论容易跑题，请只给一个具体下一步动作。'
    consultation = ReceiptAuthor([], lambda _: False, [{'purpose': 'knowledge',
        'text': '会前发一份议程，请每位参与者带来一条观察。'}])
    if new_manager:
        app, manager = _app(consultation, review)
    else:
        loop.client = consultation
    with app.test_client() as http:
        events = _events(http.post('/api/chat', json={'session_id': sid, 'message': question}))
        fresh, _, reply = _answer(http, manager, sid, events)
        current = _current_root(fresh.context.analysis_state, _last_request_id(fresh))
        assert not _turn_data_actions(fresh, current)
        assert '会前发一份议程' in reply['body'] and 'missing_orders' not in reply['body']
        assert [o['status'] for o in reply['requirement_outcomes']] == ['answered']


@pytest.mark.parametrize('mode', ['absence-only', 'wrong-object', 'unbound-next-step', 'negated-next-step'])
def test_missing_source_proposal_checks_the_original_object_and_next_step(tmp_path, isolated_storage, mode):
    _, arguments = missing_orders_action()
    request = M06_PROMPT
    proposal = arguments['missing_source']
    if mode == 'absence-only':
        del proposal['next_step_text']
    elif mode == 'wrong-object':
        arguments['datasets'] = ['other_orders']
    elif mode == 'unbound-next-step':
        proposal['next_step_text'] = '另外提供一个下一步'
    else:
        request = request.replace(proposal['next_step_text'], '不要提供任何下一步')
        proposal['next_step_text'] = '提供任何下一步'  # Exact substring, with omitted negation.
    model = ReceiptAuthor([('start_analysis', arguments)], lambda _: False)
    review = RemainingReview()
    app, manager = _app(model, review)
    with app.test_client() as http:
        events = _events(http.post('/api/chat', json={'session_id': 'missing_scope', 'message': request}))
        _, _, answer = _answer(http, manager, 'missing_scope', events, audit_status='incomplete')
    assert not review.authorization_requests
    assert not manager.get('missing_scope').context.analysis_state.tool_receipts
    body = answer['body']
    assert '请上传' not in body and 'other_orders' not in body
    if mode == 'absence-only':
        assert 'missing' in body and '缺少' in body
    else:
        assert not any(req.get('gap_context', {}).get('code') == 'dataset_missing'
                       for req in answer['source_snapshot']['requirements'])


def _turn_data_actions(loop, root):
    return [r for r in loop.context.analysis_state.tool_receipts if r['request_requirement_id'] == root['id']]
