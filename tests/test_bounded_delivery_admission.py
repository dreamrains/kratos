"""Bounded chart evidence and one reviewed next step for missing data.

The 8fb5051 originals pinned the two delivery gaps: M03's charts surfaced
after the comparisons consumed the original single C14, and M06's confirmed
missing object stopped the turn without any user-visible step. These
witnesses drive the same round structure through the normal HTTP entry.
Current M06 authors provide the action in the single review; the host retains
the actual missing-data gap, without the retired missing_source protocol.
"""
import io
import json
from hashlib import sha256
from urllib.parse import quote

import pytest

from tests.test_n2_publication_simplification import MATRIX, ReceiptAuthor, comparison, sealed_file
from tests.test_n2_request_delivery import RemainingReview
from tests.support.n2_browser_author import missing_orders_action
from tests.test_shared_contract_normal_chains import _app, _answer, _events
from tests.test_web_upload_binding import isolated_storage
from tests.support.publication_runtime import published_refs

MATRIX_DATA = json.loads(MATRIX.read_text('utf-8'))['scenario_inputs']
M03_PROMPT = MATRIX_DATA['M03']['prompts'][0]
M06_PROMPT = MATRIX_DATA['M06']['prompts'][0]
M03_SOURCES = ['M03-source-1', 'M03-source-2', 'M03-source-3', 'M03-source-4', 'M03-source-5', 'M03-source-6']


@pytest.fixture
def html_charts(monkeypatch):
    from plotly.graph_objects import Figure

    def unavailable(*args, **kwargs):
        raise OSError('Optional static image renderer unavailable')

    monkeypatch.setattr(Figure, 'to_image', unavailable)


class _ChartCoverageReview(RemainingReview):
    def __init__(self, original, *, charts_requested=True):
        super().__init__(originals=[original], texts=['各来源单位未声明；相邻两日比较不证明因果。'])
        self.original = original
        self.charts_requested = charts_requested
        self.verdicts = []

    def chat(self, messages, system='', **kwargs):
        from data_agent.agent.publication.live_review import INSTRUCTIONS
        from data_agent.llm.client import Response
        response = super().chat(messages, system=system, **kwargs)
        if system != INSTRUCTIONS:
            return response
        wire = self.wire[-1]
        charts = [wire['products'][slot]['dataset'] for slot in wire['current_candidate']['products']
                  if wire['products'][slot]['kind'] == 'artifact' and wire['products'][slot]['type'] in {'chart','plot'}]
        missing = [name for name in M03_SOURCES if name not in charts]
        body = json.loads(response.text)
        self.verdicts.append(body['decisions'])
        if self.charts_requested and missing:
            reason = '原问要求的逐源图表尚未交付：' + '、'.join(missing)
        elif not self.charts_requested and charts:
            reason = '原问已明确取消绘图，候选仍包含图表：' + '、'.join(charts)
            for slot, part in wire['parts'].items():
                if part.get('purpose') == 'chart_presentation':
                    assert part['chart_artifact']['dataset'] in charts
                    body['decisions'][slot] = {'disposition': 'gap', 'reason': reason}
        else:
            return response
        requests = {slot: part for slot, part in self.wire[-1]['parts'].items()
                    if part['kind']=='request' and part.get('purpose')!='business_obligation'}
        assert requests and any(self.original in part['text'] for part in requests.values())
        for slot in requests:
            body['decisions'][slot] = {'disposition': 'gap', 'reason': reason}
        return Response(text=json.dumps(body, ensure_ascii=False))


def _upload(http, name):
    raw = sealed_file(name + '.csv')
    response = http.post('/api/upload', data={'file': (io.BytesIO(raw), name + '.csv')},
                         content_type='multipart/form-data')
    assert response.status_code == 200
    ticket = response.get_json()
    assert ticket['sha256'] == 'sha256:' + sha256(raw).hexdigest()
    return ticket


def _current_root(state, request_id):
    return next(r for r in state.answer_requirements if r.get('request_root')
                and r.get('source_message_ref') == request_id)


def _last_request_id(loop):
    return next(m['request_id'] for m in reversed(loop.messages)
                if m.get('role') == 'user' and m.get('request_id'))


class _M03Author(ReceiptAuthor):
    """Sealed round structure: register and compare first, charts after."""

    def __init__(self, sources, *, raw_scale=True, render_charts=True, register=True):
        comparisons = [('compare_periods', {
            'name': n, 'date_col': 'date', 'metrics': ['amount'],
            'period_a': '2026-09-01~2026-09-01', 'period_b': '2026-09-02~2026-09-02'}) for n in sources]
        start = [('start_analysis', {'datasets': sources})] if register else []
        super().__init__(start + comparisons,
                         lambda row: comparison(row) or row['kind']=='artifact' and row.get('target',{}).get('tool')=='create_chart',
                         [{'purpose': 'limitation', 'text': '各来源单位未声明；相邻两日比较不证明因果。'}])
        # The sealed proposal omitted scale_mode.
        chart = {'chart_type': 'bar', 'data': sources[0], 'purpose': 'evidence', 'x_col': 'period',
                 'y_col': 'amount', 'title': sources[0] + ' 两日金额对比'}
        if raw_scale:
            chart['scale_mode'] = 'raw'
        self.charts = [('create_chart', dict(chart, data=n, title=n + ' 两日金额对比',result_ref='$comparison_result:'+n))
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
            self.actions,self.charts=self.charts,[]
        return super().chat(messages, system=system, tools=tools, **kwargs)


@pytest.mark.parametrize('chart_mode', ['explicit_raw', 'omitted_scale', 'missing'])
def test_m03_bounded_local_charts_follow_the_single_c14_comparisons(tmp_path, isolated_storage, html_charts, chart_mode):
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
    review = _ChartCoverageReview(M03_PROMPT)
    review.review_titles.update(name+' 两日金额对比' for name in M03_SOURCES)
    with app.test_client() as http:
        tickets = {name: _upload(http, name) for name in M03_SOURCES}
        author.tickets = dict(tickets)
        loop = manager.get(sid)
        if loop is None:
            manager._client_factory = lambda **_: author
            manager._auxiliary_client_factory = lambda: review
        else:
            loop.client, loop.auxiliary_llm_client = author, review
        review.review_originals.add(M03_PROMPT)
        review.review_texts.update(['各来源单位未声明；相邻两日比较不证明因果。'])
        from tests.support.review_observation import observe_review
        with observe_review(review):
            events = _events(http.post('/api/chat', json={
                'session_id': sid, 'message': M03_PROMPT, 'uploads': list(tickets.values())}))
        (tmp_path/'m03-fixed-author-originals.json').write_text(json.dumps({
            'original':M03_PROMPT,'tickets':tickets,'events':events,'review':review.wire,
            'review_failures':review.review_failures,'author_errors':author.errors},ensure_ascii=False),encoding='utf-8')
        assert not author.errors, author.errors
        _, _, answer = _answer(http, manager, sid, events)
        state = manager.get(sid).context.analysis_state
        root = _current_root(state, _last_request_id(manager.get(sid)))
        # The six verified comparisons stay bound and delivered.
        compares = [r for r in state.tool_receipts if r['tool_name'] == 'compare_periods'
                    and r['request_requirement_id'] == root['id']]
        _check_source_comparisons(compares, answer)
        # Each chart carries the host evidence binding to its producing receipt.
        charts = [r for r in state.tool_receipts if r['tool_name'] == 'create_chart'
                  and r['request_requirement_id'] == root['id']]
        artifacts = [c for c in answer['source_snapshot']['artifacts']
                     if c['id'] in published_refs(answer, 'artifact')]
        outcome, = answer['requirement_outcomes']
        if chart_mode == 'missing':
            assert not charts and not artifacts
            assert outcome['status'] == 'partial'
            assert all(name in outcome['reason'] for name in M03_SOURCES)
            assert '逐源图表尚未交付' in outcome['reason']
        else:
            assert len(charts) == len(artifacts) == 6
            assert {a['target']['dataset'] for a in artifacts}==set(M03_SOURCES)
            for artifact in artifacts:
                import hashlib
                from data_agent.config import get_config
                path=get_config().sessions_resolved/sid/artifact['path']
                assert artifact['sha256']=='sha256:'+hashlib.sha256(path.read_bytes()).hexdigest()
                assert artifact['target']['parameters']['purpose']=='evidence'
            assert outcome['status'] == 'answered'



def _check_source_comparisons(receipts, answer):
    from data_agent.agent.publication.presentation_scope import complete_comparison_metrics

    assert len(receipts) == 6
    claims = answer['source_snapshot']['claims']
    accepted = published_refs(answer, 'claim')
    for number, name in enumerate(M03_SOURCES, 1):
        receipt, = [r for r in receipts if r['arguments']['name'] == name]
        assert receipt['arguments'] == {
            'name': name, 'date_col': 'date', 'metrics': ['amount'],
            'period_a': '2026-09-01~2026-09-01', 'period_b': '2026-09-02~2026-09-02'}
        fact, = [c for c in claims if c['id'] in accepted and c['scope']['dataset'] == name
                 and c['basis_refs'][0]['result_path'] == ['metrics']]
        metric = complete_comparison_metrics(fact, claims)['amount']
        assert [metric[k] for k in ('period_a', 'period_b', 'diff', 'change_pct')] == [10*number, 11*number, number, 10]
        assert [metric['observation'][period]['source_rows'] for period in ('period_a', 'period_b')] == [1, 1]


@pytest.mark.parametrize(('mode', 'follows_cancel'), [
    *(pytest.param(mode, False, id=mode) for mode in (
        'synonym', 'each_attachment', 'synonym_missing', 'reenabled', 'forbidden', 'forbidden_late', 'unproposed', 'partial_chart')),
    pytest.param('forbidden', True, id='forbidden_obeyed'),
    pytest.param('forbidden_late', True, id='forbidden_late_obeyed'),
])
def test_m03_per_source_chart_directive_and_rejection_through_http(tmp_path, isolated_storage, html_charts, mode, follows_cancel):
    original = '请同时展示六个来源各自的图表，保留原单位与来源身份。'
    assert M03_PROMPT.count(original) == 1
    request = M03_PROMPT.replace(original,
        '本轮不要绘图。' if mode == 'forbidden' else '请为六个来源分别制作一幅对比图，保留原单位与来源身份。')
    if mode in {'each_attachment', 'unproposed'}:
        request = M03_PROMPT.replace(original, '请给每份附件配一张反映变化的图，保留原单位与来源身份。')
    if mode == 'reenabled':
        request = request.replace('请为六个来源', '先不要画图。更正一下，请为六个来源')
    if mode == 'forbidden_late':
        request += '\n更新一下，图先别画，其他比较和展示要求照旧。'
    forbidden = mode in {'forbidden', 'forbidden_late'}
    model = _M03Author(M03_SOURCES, raw_scale=False, register=mode != 'unproposed',
                       render_charts=mode not in {'synonym_missing', 'unproposed'} and not (forbidden and follows_cancel))
    if forbidden or mode == 'partial_chart':
        model.charts = model.charts[:1]
    reviewer = _ChartCoverageReview(request, charts_requested=not forbidden)
    reviewer.review_titles.update(name+' 两日金额对比' for name in M03_SOURCES)
    app, manager = _app(model, reviewer)
    sid = 'm03'
    with app.test_client() as http:
        names = [filename.removesuffix('.csv') for filename in MATRIX_DATA['M03']['fixtures']]
        assert len(names) == len(set(names)) == 6 and set(names) == set(M03_SOURCES)
        model.tickets = {name: _upload(http, name) for name in names}
        events = _events(http.post('/api/chat', json={
            'session_id': sid, 'message': request, 'uploads': list(model.tickets.values())}))
        _, saved, answer = _answer(http, manager, sid, events)
        terminal, = [value for kind, value in events if kind == 'turn_end']
        placements = {row['artifact_id']: row for row in terminal['reply_placements']}
        projected_paths = {row['id']: row['path'] for row in terminal['reply_artifacts']}
        refreshed, = [row for row in http.get('/api/sessions/' + sid).get_json()['messages']
                      if row.get('answer_id') == answer['answer_id']]
        assert refreshed['reply_placements'] == terminal['reply_placements']
        assert refreshed['accepted_artifacts'] == terminal['reply_artifacts']
        assert '/api/files/' not in answer['body']
        downloads = {}
        for artifact in answer['artifact_refs']:
            from tests.support.chart_publication import _chart_aggregation_values
            binding = artifact['target']['chart_binding']
            metadata_path = isolated_storage.sessions_resolved / sid / binding['metadata_ref']
            raw = metadata_path.read_bytes()
            assert 'sha256:' + sha256(raw).hexdigest() == binding['metadata_sha256']
            metadata = json.loads(raw)
            source = artifact['target']['dataset']
            assert metadata['data_identity']['dataset'] == source
            assert metadata['data_identity']['version_id'] == artifact['target']['data_identities'][source]['version_id']
            number = int(source.rsplit('-', 1)[1])
            assert _chart_aggregation_values(metadata['figure']['data'][0]['y']) == [10 * number, 11 * number]
            path = f"sessions/{sid}/{artifact['path']}"
            assert projected_paths[artifact['id']] == path
            location = placements[artifact['id']]
            from tests.support.rendered_text import visible_text
            visible = visible_text(answer['body'][location['start']:location['end']])
            assert source + ' 两日金额对比' in visible and metadata['data_identity']['version_id'] in visible
            download = http.get('/api/files/' + quote(path))
            assert download.status_code == 200 and b'Plotly.newPlot' in download.data
            assert 'sha256:' + sha256(download.data).hexdigest() == artifact['sha256']
            downloads[path] = download.data
    loop = manager.get(sid)
    root = _current_root(loop.context.analysis_state, _last_request_id(loop))
    receipts = [r for r in loop.context.analysis_state.tool_receipts if r['request_requirement_id'] == root['id']]
    comparisons = [r for r in receipts if r['tool_name'] == 'compare_periods']
    charts = [r for r in receipts if r['tool_name'] == 'create_chart']
    assert len(comparisons) == 6
    loads = [r['arguments'] for r in receipts if r['tool_name'] == 'load_data']
    assert len(loads) == len(M03_SOURCES)
    assert {load['name']: load['source'] for load in loads} == {
        name: 'upload:' + ticket['upload_id'] for name, ticket in model.tickets.items()}
    assert {r['arguments']['name'] for r in comparisons} == set(M03_SOURCES)
    pending = answer['source_snapshot']['requirements'][0].get('pending_deliveries', [])
    missing = {name for d in pending if d['kind'] == 'chart' for name in d['datasets']}
    accepted = [a for a in answer['source_snapshot']['artifacts'] if a['id'] in published_refs(answer, 'artifact')]
    outcome, = answer['requirement_outcomes']
    wire, = reviewer.wire
    verdicts, = reviewer.verdicts
    chart_slots = {slot: part['chart_artifact']['dataset'] for slot, part in wire['parts'].items()
                   if part.get('purpose') == 'chart_presentation'}
    calls = [event for kind, event in events if kind == 'tool_call' and event['name'] == 'create_chart']
    assert len(calls) == len(charts) == len(chart_slots)
    expected_call_sources = {r['arguments']['data'] for r in charts}
    assert set(chart_slots.values()) == expected_call_sources
    assert {item['id'] for item in answer['artifact_refs']} == {item['id'] for item in accepted}
    terminal, = [value for kind, value in events if kind == 'turn_end']
    assert {item['sha256'] for item in terminal['reply_artifacts']} == {item['sha256'] for item in accepted}
    assert all(verdicts[slot]['disposition'] == ('gap' if forbidden else 'accept') for slot in chart_slots)
    from tests.test_shared_contract_normal_chains import _cold_refresh_answer
    _cold_refresh_answer(isolated_storage, sid, saved, answer, artifact_bytes=downloads)
    if mode == 'synonym':
        source = 'M03-source-1'
        version = answer['source_snapshot']['data_identities'][source]['version_id']
        from data_agent.web.app import create_app
        cold_app = create_app()
        with cold_app.test_client() as cold:
            cut = cold.delete(f'/api/sessions/{sid}/datasets/{source}', json={'version_id': version})
            assert cut.status_code == 200, cut.json
            source_root = isolated_storage.sessions_resolved / sid / 'data'
            assert not any(source_root.glob(f'{source}.*'))
            session = cold.get(f'/api/sessions/{sid}').get_json()
            reply, = [m for m in session['messages'] if m.get('answer_id') == answer['answer_id']]
            assert reply['source_access'] == 'restricted'
            assert source not in reply['content']
            retained = {row['path'] for row in reply['accepted_artifacts']}
            assert len(retained) == 5
            placements = reply['reply_placements']
            assert {row['artifact_id'] for row in placements} == {row['id'] for row in reply['accepted_artifacts']}
            assert all(0 <= row['start'] < row['end'] <= len(reply['content']) for row in placements)
            evidence = cold.get(f"/api/sessions/{sid}/replies/{saved['reply_id']}/evidence")
            assert evidence.status_code == 200 and source not in evidence.get_data(as_text=True)
            assert evidence.json['source_versions']
            from data_agent.agent.context import AgentContext
            from data_agent.session.uploads import resolve_upload_source_reference
            context = AgentContext(session_id=sid)
            with pytest.raises(ValueError, match='已删除或撤销访问'):
                resolve_upload_source_reference(context, model.tickets[source]['upload_id'])
            for artifact in accepted:
                path = f"sessions/{sid}/{artifact['path']}"
                response = cold.get('/api/files/' + quote(path))
                if artifact['target']['dataset'] == source:
                    assert path not in retained and response.status_code == 403
                else:
                    assert path in retained and response.data == downloads[path]
        cold_loop = cold_app.config['agent_manager'].get_or_create(sid)
        provider_text = json.dumps(cold_loop._provider_messages(), ensure_ascii=False)
        assert source + ' 两日金额对比' not in provider_text
        assert 'M03-source-2 两日金额对比' in provider_text
    (tmp_path / 'm03-review.json').write_text(json.dumps({
        'request': request, 'tickets': model.tickets, 'calls': calls, 'review': wire,
        'decisions': verdicts, 'answer_ref': saved['answer_ref'],
        'attachments': [a['path'] for a in accepted],
    }, ensure_ascii=False), encoding='utf-8')
    _check_source_comparisons(comparisons, answer)
    if mode in {'synonym', 'each_attachment', 'reenabled'}:
        assert expected_call_sources == {a['target']['dataset'] for a in accepted} == set(M03_SOURCES)
        assert len(charts) == len(accepted) == 6 and not missing
        assert outcome['status'] == 'answered'
    elif mode == 'partial_chart':
        chart, = charts
        artifact, = accepted
        assert chart['arguments']['data'] == artifact['target']['dataset'] == M03_SOURCES[0]
        assert not missing and outcome['status'] == 'partial'
        assert all(name in outcome['reason'] for name in M03_SOURCES[1:])
    else:
        assert not accepted and '/charts/' not in answer['body']
        assert len(charts) == (1 if forbidden and not follows_cancel else 0)
        if mode == 'synonym_missing':
            assert not missing and outcome['status'] == 'partial'
            assert all(name in outcome['reason'] for name in M03_SOURCES)
        elif mode == 'unproposed':
            assert not missing and outcome['status'] == 'partial'
            reviewed = [part for wire in reviewer.wire for part in wire['parts'].values()
                        if part['kind'] == 'request']
            assert any(request in part['text'] for part in reviewed)
            assert any('原问要求的逐源图表尚未交付' in (item.get('reason') or '')
                       for item in answer['requirement_outcomes'])
            assert all(name in answer['body'] for name in M03_SOURCES)
        else:
            assert not missing
            assert outcome['status'] == ('answered' if follows_cancel else 'partial')
            if not follows_cancel:
                assert '取消绘图' in outcome['reason']


def test_m03_preview_feedback_preserves_one_authorization(tmp_path, isolated_storage):
    from data_agent.llm.client import Response, ToolCall

    class PreviewAfterFeedback(_M03Author):
        attempted_preview = False

        def chat(self, messages, system='', tools=None, **kwargs):
            if '</accepted_answer_contract>\n' in system and not self.attempted_preview:
                if 'preview_data' not in {t.get('function', t)['name'] for t in tools or []}:
                    return Response(tool_calls=[ToolCall('find-preview', 'tool_search', {'keyword': 'preview_data'})])
                self.attempted_preview = True
                return Response(tool_calls=[ToolCall('before-load', 'preview_data', {'name': M03_SOURCES[0], 'n': 2})])
            if ('</accepted_answer_contract>\n' not in system or not self.actions
                    or self.actions[0][0] != 'compare_periods'):
                return super().chat(messages, system, tools, **kwargs)
            offered = {tool.get('function', tool)['name'] for tool in tools or []}
            for name in ('preview_data', 'compare_periods'):
                if name not in offered:
                    return Response(tool_calls=[ToolCall('find-' + name, 'tool_search', {'keyword': name})])
            previews = [ToolCall('preview-' + name, 'preview_data', {'name': name, 'n': 2}) for name in M03_SOURCES]
            compares = [ToolCall('compare-' + args['name'], name, args) for name, args in self.actions]
            self.actions.clear()
            return Response(tool_calls=[*previews, *compares])

    request = '先分别预览六个来源的前两行，然后再执行下面的比较。\n' + M03_PROMPT
    author = PreviewAfterFeedback(M03_SOURCES, render_charts=False)
    author.batch_actions = False
    review = _ChartCoverageReview(request)
    app, manager = _app(author, review)
    sid = 'm03_preview_feedback'
    with app.test_client() as http:
        author.tickets = {name: _upload(http, name) for name in M03_SOURCES}
        events = _events(http.post('/api/chat', json={
            'session_id': sid, 'message': request, 'uploads': list(author.tickets.values()),
        }))
        loop, _, answer = _answer(http, manager, sid, events)
    assert any(kind == 'tool_issue' and value['tool_call_id'] == 'before-load' and value['code'] == 'source_missing'
               for kind, value in events)
    receipts = loop.context.analysis_state.tool_receipts
    assert [r['arguments']['source'] for r in receipts if r['tool_name'] == 'load_data'] == [
        'upload:' + author.tickets[name]['upload_id'] for name in M03_SOURCES]
    assert not any(r['tool_call_id'] == 'before-load' for r in receipts)
    assert [r['arguments']['name'] for r in receipts if r['tool_name'] == 'preview_data'
            and r['arguments']['n'] == 2] == M03_SOURCES
    assert [r['arguments']['name'] for r in receipts if r['tool_name'] == 'compare_periods'] == M03_SOURCES
    assert [r['tool_name'] for r in receipts if r['tool_name'] in {'preview_data', 'compare_periods'}] == (
        ['preview_data'] * 6 + ['compare_periods'] * 6)
    assert answer['requirement_outcomes'][0]['status'] == 'partial'


@pytest.mark.parametrize('fault', ['metric', 'window'])
def test_m03_chart_license_rejects_wrong_metric_or_window(tmp_path, isolated_storage, html_charts, fault):
    app, manager = _app(ReceiptAuthor([], lambda row: False), RemainingReview())
    sid = 'm03_chart_negative_' + tmp_path.name

    class _WrongMetric(_M03Author):
        def __init__(self, sources):
            super().__init__(sources)
            if fault == 'window':
                from copy import deepcopy
                comparison = self.actions[1][1]
                control=deepcopy(comparison)
                comparison['period_a'], comparison['period_b'] = comparison['period_b'], comparison['period_a']
                self.actions.append(('compare_periods',control))
            self.charts = [('create_chart', {
                'chart_type': 'bar', 'data': sources[0], 'purpose': 'evidence', 'x_col': 'period',
                'y_col': 'unknown_metric' if fault == 'metric' else 'amount', 'scale_mode': 'raw',
                'title': 'wrong proof','result_ref':'$comparison_result:'+sources[0]})]

        def chat(self,messages,system='',tools=None,**kwargs):
            if (fault=='window' and '</accepted_answer_contract>\n' in system and self.charts
                    and not self.actions and not self.chart_round):
                import re
                from tests.support.component_drafts import model_product_slots
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                correct,=[row for row in model_product_slots(view).values() if comparison(row)
                    and row['target']['dataset']==M03_SOURCES[0]
                    and row['target']['business_product']['parameters']['period_a']=='2026-09-01~2026-09-01']
                calls={call['id']:call['function'] for message in messages for call in message.get('tool_calls',[])}
                wrong=[]
                for message in messages:
                    call=calls.get(message.get('tool_call_id'),{})
                    if call.get('name')!='compare_periods':continue
                    args=call['arguments'];args=json.loads(args) if isinstance(args,str) else args
                    if args['name']==M03_SOURCES[0] and args['period_a']=='2026-09-02~2026-09-02':
                        wrong.append(re.search(r'\[detail: (tool_outputs/[^\] ]+_detail\.json)\]',message['content']).group(1))
                wrong_path,=wrong
                self.charts[0][1].update(result_ref=wrong_path,evidence_ids=correct['ref'])
            return super().chat(messages,system=system,tools=tools,**kwargs)

    author = _WrongMetric(M03_SOURCES)
    review = RemainingReview()
    review.review_titles.update(name+' 两日金额对比' for name in M03_SOURCES)
    review.review_titles.add('wrong proof')
    with app.test_client() as http:
        tickets = {name: _upload(http, name) for name in M03_SOURCES}
        author.tickets = dict(tickets)
        manager._client_factory = lambda **_: author
        manager._auxiliary_client_factory = lambda: review
        review.review_originals.add(M03_PROMPT)
        review.review_texts.update(['各来源单位未声明；相邻两日比较不证明因果。'])
        events = _events(http.post('/api/chat', json={
            'session_id': sid, 'message': M03_PROMPT, 'uploads': list(tickets.values())}))
        assert not author.errors, author.errors
        loop = manager.get(sid)
        state = loop.context.analysis_state
        root = _current_root(state, _last_request_id(loop))
        compares = [r for r in state.tool_receipts if r['tool_name'] == 'compare_periods'
                    and r['request_requirement_id'] == root['id']]
        assert len(compares) == (7 if fault=='window' else 6)
        # The named-gap delivery keeps the verified comparisons and no chart.
        charts = [r for r in state.tool_receipts if r['tool_name'] == 'create_chart'
                  and r['request_requirement_id'] == root['id']]
        assert charts == []
        if fault=='window':
            assert any(name=='tool_issue' and event.get('name')=='create_chart'
                       and event.get('code')=='chart_evidence_binding_mismatch' for name,event in events)


def _assert_missing_source_dispatch(loop, dataset):
    issue, = (message for message in loop.messages if message.get('name') == 'start_analysis'
              and message.get('tool_issue', {}).get('code') == 'business_source_missing')
    assert issue['tool_issue']['fault_scope'] == 'call'
    assert issue['tool_issue']['recoverability'] == 'correct_proposal'
    call, = (call['function'] for message in loop.messages for call in message.get('tool_calls', [])
             if call['id'] == issue['tool_call_id'])
    assert call['name'] == 'start_analysis'
    assert json.loads(call['arguments']) == {'datasets': [dataset]}


@pytest.mark.parametrize('new_manager', [False, True])
@pytest.mark.parametrize('equivalent_step', [False, True])
def test_m06_confirmed_missing_object_renders_one_host_next_step(tmp_path, isolated_storage, new_manager, equivalent_step):
    app, manager = _app(ReceiptAuthor([], lambda row: False), RemainingReview())
    sid = 'm06_missing_next_' + tmp_path.name
    actions = [missing_orders_action()]
    request = M06_PROMPT
    if equivalent_step:
        alternative = '找不到这张表就只说现在该先做什么'
        request = request.replace('并只给一个具体下一步动作', alternative)
    next_step='下一步：请上传 missing_orders 对应的原始文件；收到文件前不执行分析。'
    author = ReceiptAuthor(actions, lambda row: False,
                           [{'purpose': 'knowledge', 'text': '尚未取得该数据集；原分析未完成。'},
                            {'purpose':'conditional_action','text':next_step}])
    review = RemainingReview()
    review.expected_result_available = False
    review.review_titles.update(name+' 两日金额对比' for name in M03_SOURCES)
    with app.test_client() as http:
        manager._client_factory = lambda **_: author
        manager._auxiliary_client_factory = lambda: review
        review.review_originals.add(request)
        review.review_texts.update(['尚未取得该数据集；原分析未完成。',next_step,'会前发一份议程，请每位参与者带来一条观察。'])
        events = _events(http.post('/api/chat', json={'session_id': sid, 'message': request}))
        assert not author.errors, author.errors
        _, saved, answer = _answer(http, manager, sid, events)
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
        _assert_missing_source_dispatch(loop, 'missing_orders')
        outcomes = [o['status'] for o in answer['requirement_outcomes'] if o['requirement_id'] == root['id']]
        assert outcomes and outcomes[0] != 'answered', outcomes
    question = '团队复盘会上讨论容易跑题，请只给一个具体下一步动作。'
    review.expected_result_available = None
    consultation = ReceiptAuthor([], lambda _: False, [{'purpose': 'knowledge',
        'text': '会前发一份议程，请每位参与者带来一条观察。'}])
    if new_manager:
        app, manager = _app(consultation, review)
    else:
        loop.client = consultation
    with app.test_client() as http:
        prior=http.get('/api/sessions/'+sid).get_json()
        assert any(row.get('answer_ref')==saved['answer_ref'] and row['content']==answer['body']
                   for row in prior['messages'])
        review.review_originals.add(question)
        review.review_texts.update(['尚未取得该数据集；原分析未完成。','会前发一份议程，请每位参与者带来一条观察。'])
        events = _events(http.post('/api/chat', json={'session_id': sid, 'message': question}))
        fresh, _, reply = _answer(http, manager, sid, events)
        current = _current_root(fresh.context.analysis_state, _last_request_id(fresh))
        assert not _turn_data_actions(fresh, current)
        assert '会前发一份议程' in reply['body'] and 'missing' not in reply['body']
        assert [o['status'] for o in reply['requirement_outcomes']] == ['answered']


@pytest.mark.parametrize('mode', ['absence-only', 'wrong-object', 'unbound-next-step', 'negated-next-step'])
def test_missing_source_proposal_checks_the_original_object_and_next_step(tmp_path, isolated_storage, mode):
    _, arguments = missing_orders_action()
    request = M06_PROMPT
    absence={'purpose':'limitation','text':'缺少 missing_orders 的原始数据，尚未进行分析。'}
    content=[absence]
    if mode == 'wrong-object':
        content=[]
        arguments['datasets'] = ['other_orders']
    elif mode == 'unbound-next-step':
        content.append({'purpose':'conditional_action','text':'另外提供一个下一步'})
    elif mode == 'negated-next-step':
        request = request.replace('并只给一个具体下一步动作','不要提供任何下一步')
        content.append({'purpose':'conditional_action','text':'提供任何下一步'})
    class NegativeReview(RemainingReview):
        def review_live(self,view):
            response=super().review_live(view)
            document=json.loads(response.text)
            for slot,part in view['parts'].items():
                if (part['kind']=='request' or part['kind']=='text'
                        and part.get('purpose')=='conditional_action'):
                    document['decisions'][slot]={'disposition':'gap',
                        'reason':'原问分析未完成；所提内容未提供受本轮允许的具体动作。'}
            from data_agent.llm.client import Response
            return Response(text=json.dumps(document,ensure_ascii=False))
    model = ReceiptAuthor([('start_analysis', arguments)], lambda _: False,content)
    review = NegativeReview(originals=[request],texts=[part['text'] for part in content])
    app, manager = _app(model, review)
    if mode=='wrong-object':
        import pandas as pd
        from contextvars import Context
        from data_agent.agent.context import use_agent_context
        from tests.support.publication_inputs import persist_original_data
        private=manager.get_or_create('foreign_source')
        def seed_private():
            with use_agent_context(private.context):
                persist_original_data(private,'other_orders',pd.DataFrame({'private_amount':[997]}))
        Context().run(seed_private)
    with app.test_client() as http:
        events = _events(http.post('/api/chat', json={'session_id': 'missing_scope', 'message': request}))
        _, _, answer = _answer(http, manager, 'missing_scope', events)
    _assert_missing_source_dispatch(manager.get('missing_scope'),
                                    'other_orders' if mode == 'wrong-object' else 'missing_orders')
    assert not manager.get('missing_scope').context.analysis_state.tool_receipts
    body = answer['body']
    assert '请上传' not in body and 'other' not in body and '997' not in body
    assert not any(t['kind']=='text' and t.get('purpose')=='conditional_action'
                   and t['disposition']=='accepted' for t in answer['render_trace'])
    assert all(o['status']!='answered' for o in answer['requirement_outcomes'])
    if mode != 'wrong-object':
        assert 'missing' in body and '缺少' in body
    else:
        assert absence['text'] not in body


def _turn_data_actions(loop, root):
    return [r for r in loop.context.analysis_state.tool_receipts if r['request_requirement_id'] == root['id']]
