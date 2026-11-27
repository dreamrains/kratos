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

import pytest

from tests.test_n2_publication_simplification import MATRIX, ReceiptAuthor, comparison, comparison_registration, sealed_file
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
    def __init__(self, original, missing, *, authorization_permissions='none'):
        super().__init__(originals=[original],texts=['各来源单位未声明；相邻两日比较不证明因果。'],
                         proposals=comparison_registration(M03_SOURCES,original,chart_type='bar')[1]['obligations'],
                         authorization_permissions=authorization_permissions)
        self.original, self.missing = original, tuple(missing)

    def chat(self, messages, system='', **kwargs):
        from data_agent.agent.publication.live_review import INSTRUCTIONS
        from data_agent.llm.client import Response
        response = super().chat(messages, system=system, **kwargs)
        if system != INSTRUCTIONS or not self.missing:
            return response
        body = json.loads(response.text)
        requests = {slot: part for slot, part in self.wire[-1]['parts'].items()
                    if part['kind']=='request' and part.get('purpose')!='business_obligation'}
        assert requests and any(self.original in part['text'] for part in requests.values())
        for slot in requests:
            body['decisions'][slot] = {'disposition':'gap',
                'reason':'原问要求的逐源图表尚未交付：' + '、'.join(self.missing)}
        return Response(text=json.dumps(body, ensure_ascii=False))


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

    def __init__(self, sources, *, raw_scale=True, render_charts=True, chart_request=M03_PROMPT, authorization_permissions='none'):
        comparisons = [('compare_periods', {
            'name': n, 'date_col': 'date', 'metrics': ['amount'],
            'period_a': '2026-09-01~2026-09-01', 'period_b': '2026-09-02~2026-09-02'}) for n in sources]
        start = (comparison_registration(sources, chart_request,chart_type='bar') if chart_request
                 else ('start_analysis', {'datasets': sources}))
        super().__init__([start] + comparisons,
                         lambda row: comparison(row) or row['kind']=='artifact' and row.get('target',{}).get('tool')=='create_chart',
                         [{'purpose': 'limitation', 'text': '各来源单位未声明；相邻两日比较不证明因果。'}], authorization_permissions=authorization_permissions)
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
    app, manager = _app(ReceiptAuthor([], lambda row: False, authorization_permissions='all'), RemainingReview(authorization_permissions='all'))
    sid = 'm03_bounded_charts_' + tmp_path.name
    author = _M03Author(M03_SOURCES, raw_scale=chart_mode == 'explicit_raw',
                        render_charts=chart_mode != 'missing', authorization_permissions='all')
    if chart_mode == 'omitted_scale':
        # 3623c00 #0001 stitched the two sentences around the disclosure
        # instruction and the upload annotations. The six verified tickets
        # and original scope decide which sources are registered.
        stitched = ('请分别比较当前六个来源在 2026-09-01 与 2026-09-02 的金额变化，并保留全部来源。'
                    '正文逐来源给出两日金额、绝对变化、相对变化和记录数；'
                    '请同时展示六个来源各自的图表，保留原单位与来源身份。')
        assert stitched not in M03_PROMPT
        for obligation in author.actions[0][1]['obligations']:
            obligation['source_ref']='src_noncontinuous_stitched'
    review = _ChartCoverageReview(M03_PROMPT, M03_SOURCES if chart_mode=='missing' else (), authorization_permissions='all')
    review.authorization_permissions = 'all'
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
        assert len(compares) == 6
        from data_agent.agent.publication.presentation_scope import complete_comparison_metrics
        accepted=published_refs(answer,'claim')
        facts=[c for c in answer['source_snapshot']['claims'] if c['id'] in accepted]
        for number,name in enumerate(M03_SOURCES,1):
            claim,=[c for c in facts if c['scope']['dataset']==name
                and c['basis_refs'][0]['result_path']==['metrics']]
            metric=complete_comparison_metrics(claim,answer['source_snapshot']['claims'])['amount']
            assert [metric[k] for k in ('period_a','period_b','diff','change_pct')]==[10*number,11*number,number,10]
            assert [metric['observation'][k]['source_rows'] for k in ('period_a','period_b')]==[1,1]
            receipt,=[r for r in compares if r['method_parameters']['name']==name]
            assert receipt['method_parameters']['period_a']=='2026-09-01~2026-09-01'
            assert receipt['method_parameters']['period_b']=='2026-09-02~2026-09-02'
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



@pytest.mark.parametrize('mode', ['synonym', 'each_attachment', 'synonym_missing', 'reenabled',
                                 'forbidden', 'forbidden_late', 'unproposed', 'partial_chart'])
def test_m03_per_source_chart_directive_and_rejection_through_http(tmp_path, isolated_storage, html_charts, mode):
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
    # The proposal quotes the latest effective instruction, never a stitched
    # cancellation/revision sentence or the upload annotation.
    chart_request = request
    if mode == 'reenabled':
        chart_request = request.replace('先不要画图。更正一下，', '')
    model = _M03Author(M03_SOURCES, raw_scale=False, render_charts=mode != 'synonym_missing',
                       chart_request=chart_request if mode not in {'forbidden', 'forbidden_late'} else None, authorization_permissions='all')
    if mode == 'unproposed':
        # Missing optional registration cannot cancel the original chart duty.
        # Preserve the full request in the independent semantic review; no
        # obsolete second registration or keyword-based host duty is added.
        model.actions[0][1].pop('obligations')
        model.charts = []
    if mode in {'forbidden', 'forbidden_late', 'unproposed', 'partial_chart'}:
        model.charts = model.charts[:1]
    missing_original = (M03_SOURCES[1:] if mode=='partial_chart' else M03_SOURCES
                        if mode in {'unproposed','synonym_missing'} else ())
    reviewer = _ChartCoverageReview(request, missing_original, authorization_permissions='all')
    reviewer.authorization_permissions = (('load_data','start_analysis','compare_periods','tool_search')
        if mode in {'forbidden','forbidden_late'} else
        ('load_data','start_analysis','compare_periods','create_chart','tool_search'))
    reviewer.review_titles.update(name+' 两日金额对比' for name in M03_SOURCES)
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
    proposal,=c14['proposed_actions'].values()
    assert proposal['name']=='load_data'
    first=model.tickets[M03_SOURCES[0]]
    assert proposal['action']['arguments']=={'name':M03_SOURCES[0],'source':'upload:'+first['upload_id'],'fmt':'','context':''}
    pending = answer['source_snapshot']['requirements'][0].get('pending_deliveries', [])
    missing = {name for d in pending if d['kind'] == 'chart' for name in d['datasets']}
    accepted = [a for a in answer['source_snapshot']['artifacts'] if a['id'] in published_refs(answer, 'artifact')]
    outcome, = answer['requirement_outcomes']
    (tmp_path / 'm03-chart-directive.json').write_text(json.dumps({
        'request': request, 'events': events, 'authorization': c14, 'answer': answer,
        'chart_receipts': charts, 'comparison_receipts': comparisons,
    }, ensure_ascii=False), encoding='utf-8')
    if mode in {'synonym', 'each_attachment', 'reenabled'}:
        assert len(charts) == len(accepted) == 6 and not missing
        assert outcome['status'] == 'answered'
    elif mode == 'partial_chart':
        chart, = charts
        artifact, = accepted
        assert chart['arguments']['data'] == artifact['target']['dataset'] == M03_SOURCES[0]
        assert not missing and outcome['status'] == 'partial'
        assert all(name in outcome['reason'] for name in M03_SOURCES[1:])
    else:
        assert not charts and not accepted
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
            assert outcome['status'] == 'answered'
            assert any(name == 'tool_issue' and event.get('name') == 'create_chart'
                       and event.get('code') == 'execution_not_authorized' for name, event in events)


def test_m03_preview_feedback_preserves_one_authorization(tmp_path, isolated_storage):
    from data_agent.llm.client import Response, ToolCall

    class PreviewAfterFeedback(_M03Author):
        attempted_preview = False

        def chat(self, messages, system='', tools=None, **kwargs):
            if ('</accepted_answer_contract>\n' not in system or not self.actions
                    or self.actions[0][0] != 'compare_periods'):
                return super().chat(messages, system, tools, **kwargs)
            offered = {tool.get('function', tool)['name'] for tool in tools or []}
            for name in ('preview_data', 'compare_periods'):
                if name not in offered:
                    return Response(tool_calls=[ToolCall('find-' + name, 'tool_search', {'keyword': name})])
            previews = [ToolCall('preview-' + name, 'preview_data', {'name': name, 'n': 2}) for name in M03_SOURCES]
            if not self.attempted_preview:
                self.attempted_preview = True
                return Response(tool_calls=[ToolCall('first-split-preview', previews[0].name, previews[0].arguments)])
            compares = [ToolCall('compare-' + args['name'], name, args) for name, args in self.actions]
            self.actions.clear()
            return Response(tool_calls=[*previews[1:], *compares])

    request = '先分别预览六个来源的前两行，然后再执行下面的比较。\n' + M03_PROMPT
    author = PreviewAfterFeedback(M03_SOURCES, chart_request=M03_PROMPT, render_charts=False, authorization_permissions='all')
    author.batch_actions = False
    review = _ChartCoverageReview(request, M03_SOURCES, authorization_permissions='all')
    review.authorization_permissions = ('load_data','start_analysis','preview_data','compare_periods','tool_search')
    app, manager = _app(author, review)
    sid = 'm03_preview_feedback'
    with app.test_client() as http:
        author.tickets = {name: _upload(http, name) for name in M03_SOURCES}
        events = _events(http.post('/api/chat', json={
            'session_id': sid, 'message': request, 'uploads': list(author.tickets.values()),
        }))
        loop, _, answer = _answer(http, manager, sid, events)
    first_preview,=[r for r in loop.context.analysis_state.tool_receipts if r['tool_call_id']=='first-split-preview']
    assert first_preview['tool_name']=='preview_data' and first_preview['arguments']=={'name':M03_SOURCES[0],'n':2}
    c14, = review.authorization_requests
    actions = c14['proposed_actions']
    proposal,=actions.values()
    assert proposal['name']=='load_data' and proposal['action']['arguments']=={
        'name':M03_SOURCES[0],'source':'upload:'+author.tickets[M03_SOURCES[0]]['upload_id'],'fmt':'','context':''}
    receipts = loop.context.analysis_state.tool_receipts
    assert [r['arguments']['name'] for r in receipts if r['tool_name'] == 'preview_data'
            and r['arguments']['n'] == 2] == M03_SOURCES
    assert [r['arguments']['name'] for r in receipts if r['tool_name'] == 'compare_periods'] == M03_SOURCES
    assert [r['tool_name'] for r in receipts if r['tool_name'] in {'preview_data', 'compare_periods'}] == (
        ['preview_data'] * 6 + ['compare_periods'] * 6)
    assert answer['requirement_outcomes'][0]['status'] == 'partial'
    (tmp_path / 'm03-preview-feedback-wire.json').write_text(json.dumps(
        {'request': request, 'events': events, 'authorization': c14, 'answer': answer}, ensure_ascii=False), 'utf-8')


@pytest.mark.parametrize('fault', ['metric', 'window'])
def test_m03_chart_license_rejects_wrong_metric_or_window(tmp_path, isolated_storage, html_charts, fault):
    app, manager = _app(ReceiptAuthor([], lambda row: False, authorization_permissions='all'), RemainingReview(authorization_permissions='all'))
    sid = 'm03_chart_negative_' + tmp_path.name

    class _WrongMetric(_M03Author):
        def __init__(self, sources, *, authorization_permissions='none'):
            super().__init__(sources, authorization_permissions=authorization_permissions)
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

    author = _WrongMetric(M03_SOURCES, authorization_permissions='all')
    review = RemainingReview(proposals=comparison_registration(M03_SOURCES,M03_PROMPT,chart_type='bar')[1]['obligations'],
                            authorization_permissions='all')
    review.authorization_permissions = 'all'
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
        (tmp_path / 'm03-rejected-chart-wire.json').write_text(json.dumps({
            'events': events, 'authorizations': review.authorization_requests,
        }, ensure_ascii=False), encoding='utf-8')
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


@pytest.mark.parametrize('new_manager', [False, True])
@pytest.mark.parametrize('equivalent_step', [False, True])
def test_m06_confirmed_missing_object_renders_one_host_next_step(tmp_path, isolated_storage, new_manager, equivalent_step):
    app, manager = _app(ReceiptAuthor([], lambda row: False, authorization_permissions='all'), RemainingReview(authorization_permissions='all'))
    sid = 'm06_missing_next_' + tmp_path.name
    actions = [missing_orders_action()]
    request = M06_PROMPT
    if equivalent_step:
        alternative = '找不到这张表就只说现在该先做什么'
        request = request.replace('并只给一个具体下一步动作', alternative)
    next_step='下一步：请上传 missing_orders 对应的原始文件；收到文件前不执行分析。'
    author = ReceiptAuthor(actions, lambda row: False,
                           [{'purpose': 'knowledge', 'text': '尚未取得该数据集；原分析未完成。'},
                            {'purpose':'conditional_action','text':next_step}], authorization_permissions='all')
    review = RemainingReview(authorization_permissions='all')
    review.authorization_permissions = 'all'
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
        authorization, = review.authorization_requests
        proposal, = authorization['proposed_actions'].values()
        assert proposal['name']=='start_analysis'
        assert proposal['action']['arguments']=={'datasets':['missing_orders']}
        assert authorization['source_identities']=={}
        outcomes = [o['status'] for o in answer['requirement_outcomes'] if o['requirement_id'] == root['id']]
        assert outcomes and outcomes[0] != 'answered', outcomes
    question = '团队复盘会上讨论容易跑题，请只给一个具体下一步动作。'
    consultation = ReceiptAuthor([], lambda _: False, [{'purpose': 'knowledge',
        'text': '会前发一份议程，请每位参与者带来一条观察。'}], authorization_permissions='all')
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
    review = NegativeReview(originals=[request],texts=[part['text'] for part in content],authorization_permissions='none')
    app, manager = _app(model, review)
    if mode=='wrong-object':
        import pandas as pd
        from contextvars import Context
        from data_agent.agent.context import use_agent_context
        from tests.support.publication_inputs import persist_original_data
        private=manager.get_or_create('missing_scope')
        def seed_private():
            with use_agent_context(private.context):
                persist_original_data(private,'other_orders',pd.DataFrame({'private_amount':[997]}))
        Context().run(seed_private)
    with app.test_client() as http:
        events = _events(http.post('/api/chat', json={'session_id': 'missing_scope', 'message': request}))
        (tmp_path/'missing-source-current-originals.json').write_text(json.dumps({
            'original':request,'mode':mode,'events':events,'authorization':review.authorization_requests,
            'review':review.wire,'author_errors':model.errors},ensure_ascii=False),encoding='utf-8')
        _, _, answer = _answer(http, manager, 'missing_scope', events)
    authorization, = review.authorization_requests
    proposal, = authorization['proposed_actions'].values()
    assert proposal['name']=='start_analysis'
    assert proposal['action']['arguments']=={'datasets':['other_orders' if mode=='wrong-object' else 'missing_orders']}
    assert any(name=='tool_issue' and event.get('code')=='execution_not_authorized'
               for name,event in events)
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
