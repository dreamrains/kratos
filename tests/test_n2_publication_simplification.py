"""Approved identity handoff through actual tools and durable publication.

Fixed main/review authors are local contract witnesses, never natural sign-off.
The sealed 1109 inputs and independent numerical oracles remain separate.
"""

from data_agent.session.history import committed_answer_refs
from tests.support.rendered_text import span_text
from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import declare_review_original
from tests.support.publication_runtime import expand_answer_references as _current_answer_references
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
import data_agent.agent.publication.products as _owner_data_agent_agent_publication_products
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import time
from zipfile import ZipFile

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine
from tests.test_shared_contract_normal_chains import engine as detached_engine
from tests.support.publication_runtime import _NativeProductModel, published_refs
from tests.test_n2_request_delivery import RemainingReview
from tests.support.markdown_emitter import markdown_from_typed


SEALED = Path('artifacts/n2-natural-20261109-r1')
MATRIX = Path('scripts/testing/p08_real_matrix_contract.json')
ACTION = ('只有下一同口径七日窗口净贡献不低于基准期，且成本每单不高于本期，'
          '两者同时满足才考虑小规模受控试验；否则暂停增加预算并复核。'
          '下一窗口未观测，不能判定任一分支已触发。当前比较是描述性观察，不证明因果。')


def sealed_file(name):
    manifest = json.loads((SEALED/'run-members.json').read_text('utf-8'))
    member = 'fixtures/'+name
    with ZipFile(SEALED/'run-originals.zip') as archive:
        raw = archive.read(member)
    assert hashlib.sha256(raw).hexdigest() == manifest[member]['sha256']
    assert len(raw) == manifest[member]['bytes']
    return raw


def comparison_registration(sources, original, metric='amount', date_column='date', chart_type='line'):
    """Independent M03 scopes; runtime contains no M03 or amount/date template."""
    periods={'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}
    obligations=[]
    for source in sources:
        for kind,scope in (
            ('table',{'datasets':[source],'metrics':[metric],'parameters':{
                **periods,'comparison_date_col':date_column,'comparison_output':'comparison'}}),
            ('chart',{'datasets':[source],'metrics':[metric],'parameters':{
                **periods,'filters':{'date_column':date_column},'chart_type':chart_type}}),
        ):
            obligations.append({'kind':kind,'scope':scope})
    return 'start_analysis',{'datasets':list(sources),'obligations':obligations}


def curve_registration(sources, original):
    """Current typed metadata for the unchanged M02 question and chosen method."""
    quote=original.partition('\n分析文件: ')[0]
    scope={'datasets':list(sources),'metrics':['retention'],'quantity':'value',
           'parameters':{'zero_values':'exclude','scenario_points':[30]}}
    return ('start_analysis',{'datasets':list(sources),'obligations':[
        {'kind':kind,'source_ref':{'message_ref':'$original_message','start':0,'end':len(quote)},'scope':deepcopy(scope)} for kind in ('series','fit','scenario')]+[
        {'kind':kind,'source_ref':{'message_ref':'$original_message','start':0,'end':len(quote)},'scope':{'datasets':list(sources),'metrics':['retention']}}
        for kind in ('interpretation','limitation')]})


def hypothesis_registration(sources, original):
    """Explicit open investigation goals; relations remain in the one review."""
    quote=original.partition('\n分析文件: ')[0]
    return ('start_analysis',{'datasets':list(sources),'obligations':[
        {'kind':kind,'source_ref':{'message_ref':'$original_message','start':0,'end':len(quote)},'scope':{'datasets':list(sources),'metrics':['amount']}}
        for kind in ('interpretation','limitation')]})


def resolve_comparison_chart_inputs(actions, messages, view):
    calls={call['id']:call['function'] for message in messages for call in message.get('tool_calls',())}
    for action,arguments in actions:
        marker=arguments.get('result_ref','') if action=='create_chart' else ''
        if not marker.startswith('$comparison_result:'):continue
        source=marker.partition(':')[2]
        matches=[]
        for message in messages:
            call=calls.get(message.get('tool_call_id'),{})
            if call.get('name')!='compare_periods':continue
            supplied=json.loads(call['arguments']) if isinstance(call['arguments'],str) else call['arguments']
            if supplied.get('name')!=source:continue
            import re
            if match:=re.search(r'\[detail: (tool_outputs/[^\] ]+_detail\.json)\]',message.get('content','')):
                matches.append(match.group(1))
        assert len(set(matches))==1, (source,matches)
        candidates=[row for row in model_product_slots(view).values()
            if comparison(row) and row['target']['dataset']==source]
        assert len(candidates)==1,(source,candidates)
        arguments['result_ref']=matches[0]
        arguments['evidence_ids']=candidates[0]['ref']

class ReceiptAuthor(_NativeProductModel):
    """Select only identities in the actual public request, without state access."""
    def __init__(self, actions, choose, content=()):
        proposals=[proposal for name,args in actions if name in {'start_analysis','continue_analysis'}
            for proposal in args.get('obligations',()) if 'kind' in proposal and 'scope' in proposal]
        super().__init__('',None,None,None,[],actions,terminal_content=list(content),
                         product_filters=[],batch_actions=True,review_proposals=proposals)
        if any(name=='create_chart' and args.get('result_ref','').startswith('$comparison_result:') for name,args in actions):
            self.coalesce_tools={'compare_periods'}
        self.choose = choose
        self.views, self.submissions, self.errors = [], [], []

    def chat(self, messages, system='', tools=None, **kwargs):
        try:
            if '</accepted_answer_contract>\n' in system:
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                resolve_comparison_chart_inputs(self.actions if self.actions and self.actions[0][0]=='create_chart' else [],messages,view)
            response = super().chat(messages, system=system, tools=tools, **kwargs)
            if '</accepted_answer_contract>\n' in system:
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                self.views.append(deepcopy(view))
                if not response.tool_calls:
                    # The frozen terminal is Markdown; the base author already applied
                    # the chooser. Record the same intent the typed call used to carry.
                    import re
                    self.submissions.append({'content':deepcopy(self.terminal_content),
                        'products':re.findall(r'\[\[product:([^\]]+)\]\]', response.text)})
            return response
        except Exception as exc:
            import traceback
            self.errors.append({'exception':repr(exc),'traceback':traceback.format_exc(),
                                'system':system,'messages':deepcopy(messages)})
            raise


def comparison(row):
    return (row['kind'] == 'claim' and row.get('target', {}).get('tool') == 'compare_periods'
            and row['target'].get('business_product', {}).get('parameters', {}).get('comparison_output') == 'comparison')


def curve(row):
    product = row.get('target', {}).get('business_product', {})
    return (row['kind'] == 'claim' and row.get('target', {}).get('tool') == 'curve_fitting'
            and (product.get('kind') in {'series', 'fit', 'scenario'}
                 or product.get('parameters', {}).get('curve_output') == 'sensitivity'))




def test_original_view_chart_publishes_exact_owned_evidence_link(http_engine, tmp_path, monkeypatch):
    from urllib.parse import quote
    from plotly.graph_objects import Figure
    from data_agent.tools import _utils
    from tests.support.publication_runtime import NativeRewriteModel
    from tests.test_shared_contract_normal_chains import _app, _answer, _cold_refresh_answer, _events

    _, cfg = http_engine
    original_name = _utils.sanitize_filename
    # Exercise a real registered filename containing a space, the distinct
    # URL-encoding assertion of the original fixture. Keep the writers intact.
    monkeypatch.setattr(_utils, 'sanitize_filename',
        lambda title: 'current chart' if title == 'current_chart' else original_name(title))
    def png_unavailable(*args, **kwargs):
        raise OSError('Optional static export unavailable; actual HTML remains required.')
    monkeypatch.setattr(Figure, 'to_image', png_unavailable)

    class ChartAuthor(ReceiptAuthor):
        def chat(self, messages, system='', tools=None, **kwargs):
            if '</accepted_answer_contract>\n' in system and self.actions and self.actions[0][0] == 'create_chart':
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                proof, = [row['ref'] for row in model_product_slots(view).values()
                          if row.get('target', {}).get('statistic') == 'rows']
                self.actions[0][1]['evidence_ids'] = proof
            return super().chat(messages, system=system, tools=tools, **kwargs)

    main = ChartAuthor([
        ('start_analysis', {'datasets': ['orders']}),
        ('describe_dataset', {'name': 'orders', 'record_count': True}),
        ('create_chart', {'data': 'orders', 'chart_type': 'line', 'x_col': 'day', 'y_col': 'amount',
                          'title': 'current chart', 'purpose': 'evidence', 'scale_mode': 'raw'}),
    ], lambda row: row['kind'] == 'artifact' or row.get('target', {}).get('statistic') == 'rows')
    main.batch_actions = False
    reviewer = RemainingReview()
    app, manager = _app(main, reviewer)
    sid, prompt = 'p2_original_view_chart', '查看图表'
    raw = b'day,amount\n2026-10-01,10\n2026-10-02,20\n'
    with app.test_client() as http:
        upload = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'orders.csv')})
        assert upload.status_code == 200
        ticket = upload.get_json()
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
        main.tickets = {'orders': ticket}
        setup = ('加载附件，将其命名为orders。分析orders.csv。统计orders.csv的记录数。\n'
                 '加载上传文件，将其命名为orders；按指定来源绘制day与amount折线图。\n分析文件: orders.csv')
        reviewer.review_originals.add(setup)
        reviewer.review_titles.add('current chart')
        produced = _events(http.post('/api/chat', json={'session_id': sid, 'message': setup, 'uploads': [ticket]}))
        (tmp_path / 'chart-producer-http.json').write_text(json.dumps({'events': produced, 'views': main.views,
            'review': reviewer.wire, 'errors': main.errors}, ensure_ascii=False), encoding='utf-8')
        loop, first_message, first = _answer(http, manager, sid, produced)
        loop.client = NativeRewriteModel()
        declare_review_original(loop, original=prompt)
        reviewer.review_originals.add(prompt)
        events = _events(http.post('/api/chat', json={'session_id': sid, 'message': prompt}))
        (tmp_path / 'original-chart-http.json').write_text(json.dumps({'prompt': prompt, 'events': events,
            'views': main.views, 'review': reviewer.wire, 'errors': main.errors}, ensure_ascii=False), encoding='utf-8')
        loop, saved, answer = _answer(http, manager, sid, events)
        artifact, = answer['artifact_refs']
        assert [artifact] == first['artifact_refs']
        chart = artifact['target']['chart_binding']
        assert artifact['session_id'] == sid and chart['publication_level'] == 'result_bound'
        root = cfg.sessions_resolved / sid
        html = (root / artifact['path']).read_bytes()
        assert artifact['sha256'] == 'sha256:' + hashlib.sha256(html).hexdigest()
        meta_bytes = (root / chart['metadata_ref']).read_bytes()
        meta = json.loads(meta_bytes)
        assert chart['metadata_sha256'] == 'sha256:' + hashlib.sha256(meta_bytes).hexdigest()
        receipt, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'create_chart']
        describe, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'describe_dataset']
        assert chart['result_sha256'] == receipt['structured_result_sha256']
        proof, = meta['evidence_products'].values()
        assert proof['receipt_ids'] == [describe['id']]
        assert meta['dataset'] == 'orders' and meta['publication_level'] == 'result_bound'
        assert [value[:10] for value in meta['figure']['data'][0]['x']] == ['2026-10-01', '2026-10-02']
        completed, = [data for event, data in events if event == 'turn_end']
        public, = completed['reply_artifacts']
        location, = [item for item in completed['reply_placements'] if 'artifact_id' in item]
        prior, = [item for item in completed['reply_placements'] if 'reply_id' in item]
        assert prior['reply_id'] == first_message['reply_id']
        assert answer['body'][prior['start']:prior['end']] == '查看已交付的结果与口径'
        assert '/?session_id=' not in answer['body']
        assert public['id'] == location['artifact_id'] == artifact['id']
        assert public['path'] == f"sessions/{sid}/{artifact['path']}"
        assert 'current chart' in answer['body'][location['start']:location['end']]
        link = '/api/files/' + quote(public['path'], safe='/')
        assert 'charts/current%20chart_' in link and link not in answer['body']
        downloaded = http.get(link)
        assert downloaded.status_code == 200 and downloaded.data == html
        original, = [r for r in answer['source_snapshot']['requirements'] if r.get('request_root')
                     and r.get('source_request') == prompt]
        outcome, = [r for r in answer['requirement_outcomes'] if r['requirement_id'] == original['id']]
        assert outcome['status'] == 'answered'
    cold = _cold_refresh_answer(cfg, sid, saved, answer)
    retained, = [row for row in cold['refresh']['messages'] if row.get('answer_id') == answer['answer_id']]
    assert retained['reply_placements'] == completed['reply_placements']
    (tmp_path / 'original-chart-result.json').write_text(json.dumps({'answer': answer, 'meta': meta, 'url': link,
        'html_sha256': artifact['sha256'], 'evidence': cold['evidence']}, ensure_ascii=False), encoding='utf-8')


def run_original(engine, tmp_path, scenario, omit_points=False, unavailable=False, reduced=False,
                 review_budget=None, omit_m03_comparisons=False, chart_purpose='evidence', explicit_selection=True):
    from tests.test_shared_contract_normal_chains import _app, _events, _answer, _cold_refresh_answer
    fixture_loop, cfg = engine
    fixture_loop._reset_turn_tracking()
    matrix = json.loads(MATRIX.read_text('utf-8'))['scenario_inputs'][scenario]
    names = [Path(f).stem for f in matrix['fixtures']]
    if scenario == 'M01':
        names = ['M01-action']
        metrics = ['amount', 'campaign_cost', 'net_contribution', 'orders',
                   {'name': 'cost_per_order', 'formula': {'operator': 'ratio_of_sums',
                    'numerator': 'campaign_cost', 'denominator': 'orders'}}]
        actions = [('start_analysis', {'datasets': names}), ('compare_periods', {
            'name': names[0], 'date_col': 'date', 'metrics': metrics,
            'period_a': '2026-09-07~2026-09-13', 'period_b': '2026-09-14~2026-09-20'})]
        choose, content = comparison, [{'purpose': 'conditional_action', 'text': ACTION}]
        prompt = matrix['prompts'][3]
    elif scenario == 'M02':
        actions = [curve_registration(names,matrix['prompts'][0]), ('curve_fitting', {
            'name': names[0], 'x_col': 'day', 'y_col': 'retention',
            'scenario_points': [30], 'value_scale': 'unknown'})]
        choose = lambda row: curve(row) and (not omit_points or row['target']['business_product']['kind'] != 'series')
        content = [{'purpose': 'limitation', 'text': '未来真实留存未知；各族仅为拟合情景，'
                    '未做留出验证、回测或外部验证，不能当作已验证预测。原始尺度与单位未知。'}]
        prompt = matrix['prompts'][0]
    else:
        actions = [comparison_registration(names, matrix['prompts'][0])]
        actions += [('compare_periods', {'name': n, 'date_col': 'date', 'metrics': ['amount'],
            'period_a': '2026-09-01~2026-09-01', 'period_b': '2026-09-02~2026-09-02'}) for n in names]
        actions += [('create_chart', {'data': n, 'chart_type': 'line', 'x_col': 'period', 'y_col': 'amount', 'result_ref':'$comparison_result:'+n,
                     'purpose': chart_purpose, 'scale_mode': 'raw', 'title': n}) for n in names]
        choose = lambda row: comparison(row) or row['kind'] == 'artifact'
        if omit_m03_comparisons:
            choose = lambda row: row['kind']=='artifact'  # Omit comparisons; host still includes all required tables.
        content = [{'purpose': 'limitation', 'text': '各来源分别比较原值，单位未声明；'
                    '相邻两日不是同比，不合并为跨来源业务总额，也不能证明因果。'}]
        prompt = matrix['prompts'][0]
    class Review(RemainingReview):
        measurements = []
        def chat_once(self, messages, system='', **kwargs):
            started = time.monotonic()
            row = {'request_bytes':len(json.dumps({'messages':messages,'system':system},ensure_ascii=False).encode('utf-8')),
                   'provider_usage':None,'actual_provider_calls':0,'author_invocations':1,'response_bytes':None}
            try:
                response = super().chat_once(messages, system=system, **kwargs)
                row.update(response_bytes=len(response.text.encode('utf-8')),response=response.text)
                return response
            finally:
                row['local_author_elapsed_seconds'] = time.monotonic()-started
                self.measurements.append(row)
        def chat(self, messages, system='', **kwargs):
            from data_agent.agent.publication.live_review import INSTRUCTIONS
            from data_agent.llm.client import Response, HardRequestTimeout
            if unavailable and system == INSTRUCTIONS:
                self.wire.append(json.loads(messages[-1]['content']))
                raise HardRequestTimeout('Controlled original single review unavailable.')
            if omit_points and system == INSTRUCTIONS:
                view = json.loads(messages[-1]['content'])
                self.wire.append(view)
                response = self.review_live(view)
                points, = [c for c in view['claims'] if c['label'] == 'curve_fitting：points']
                assert points['id'] in view['unselected_evidence']
                assert not any(p.get('source') == points['id'] for p in view['products'].values())
                assert '实际观测\n\n' not in view['rendered_candidate']
                decisions = json.loads(response.text)
                root, = [slot for slot, p in view['parts'].items() if p['kind'] == 'request' and p['text'] == prompt]
                decisions['decisions'][root] = {'disposition':'gap', 'reason':'缺少原问要求的七天逐点观测。'}
                return Response(text=json.dumps(decisions, ensure_ascii=False))
            if chart_purpose == 'exploratory' and system == INSTRUCTIONS:
                view = json.loads(messages[-1]['content'])
                self.wire.append(view)
                self.validate_review_input(view)
                chart_count = sum(p['kind'] == 'artifact' for p in view['products'].values())
                assert chart_count == 0
                reason = '已算六来源的比较。六张探索图不能满足原问的正式图交付。'
                decisions = {slot:{'disposition':'gap' if part['kind']=='request' else 'accept',
                    'reason':reason}
                    for slot,part in view['parts'].items()}
                return Response(text=json.dumps({'command':'submit_review','decisions':decisions}, ensure_ascii=False))
            return super().chat(messages, system=system, **kwargs)
    expected_proposals = [dict(kind=proposal['kind'], scope=deepcopy(proposal['scope']))
        for proposal in (curve_registration(names,prompt) if scenario=='M02' else comparison_registration(names,prompt))[1]['obligations']] if scenario in {'M02','M03'} else []
    main, reviewer = ReceiptAuthor(actions, choose, content), Review(proposals=expected_proposals)
    if scenario == 'M03':
        main.coalesce_tools = {'compare_periods'}
        reviewer.review_titles.update(names)
    app, manager = _app(main, reviewer)
    sdk = []
    if scenario == 'M02' or review_budget is not None:
        from tests.test_n2_multiturn_context import fixed_client

        manager._client_factory = lambda **_: fixed_client(main, sdk)
        def auxiliary_client():
            client = fixed_client(reviewer, sdk)
            if review_budget is not None:
                fork_client = client.for_purpose

                def for_purpose(**kwargs):
                    fork = fork_client(**kwargs)
                    if kwargs.get('max_tokens') is not None:
                        fork._budget_config = cfg.model_copy(update={'model_max_input_tokens': review_budget})
                    return fork

                client.for_purpose = for_purpose
            return client

        manager._auxiliary_client_factory = auxiliary_client
    sid = 'simplification_'+scenario.lower()
    started = time.monotonic()
    samples = []
    prior_turns = []
    with app.test_client() as http:
        if scenario == 'M01':
            # All four original prompts share this actual HTTP session. The
            # earlier three are re-observed on this candidate, never borrowed
            # from 4076's three natural passes.
            answers = [
                'p值是在零假设和模型前提成立时，观察到当前或更极端数据的概率；'
                '不是零假设为真的概率，也不是结论正确率。显著不等于效应大，应结合效应量、区间和设计；'
                '未拒绝零假设不证明没有差异，不能由关联直接推断因果。',
                '留存方案需用户标识、首购日期、返访或复购日期、观察截止日期和一致时区。'
                '按首购期划分队列，先确定哪些用户达到目标日龄，再统计成熟队列中发生返访的比例。'
                '区分未成熟、缺失与真实零留存，检查去重、身份变化、观察覆盖及渠道分组口径。'
                '比较保持同一分母和窗口，报告不确定性；描述性差异不证明干预因果。长期数据未取得时保留未知。',
                '当前上传销售数据只作描述性观察，amount单位未声明，不能推出因果或总体趋势。'
                '建议先核对订单标识和业务口径，再收集同口径后续数据；口径改变或无法复核时停止比较。']
            for number in range(3):
                early = ReceiptAuthor([] if number<2 else [('start_analysis',{'datasets':['M01-sales']}),
                    ('describe_dataset',{'name':'M01-sales','record_count':True,'sum_columns':['amount']})],
                    lambda row: row.get('target',{}).get('statistic') in {'rows','sum'},
                    [{'purpose':'knowledge' if number<2 else 'interpretation','text':answers[number]}])
                early_review = RemainingReview()
                if number == 0:
                    # The app factory resolves the current session lazily.
                    manager._client_factory = lambda **_: early
                    manager._auxiliary_client_factory = lambda: early_review
                else:
                    current_loop = manager.get(sid)
                    current_loop.client,current_loop.auxiliary_llm_client = early,early_review
                uploads=[]
                if number==2:
                    upload=http.post('/api/upload',data={'file':(io.BytesIO(sealed_file('M01-sales.csv')),'M01-sales.csv')},
                                     content_type='multipart/form-data')
                    assert upload.status_code==200
                    early.tickets={'M01-sales':upload.get_json()};uploads=list(early.tickets.values())
                early_review.review_originals.add(matrix['prompts'][number])
                early_review.review_texts.update([answers[number]])
                ev=_events(http.post('/api/chat',json={'session_id':sid,'message':matrix['prompts'][number], 'uploads':uploads}))
                (tmp_path/('early-'+str(number)+'.json')).write_text(json.dumps({'events':ev,'author_errors':early.errors,
                    'main_views':early.views,'calls':early.calls,'review':early_review.wire},ensure_ascii=False),encoding='utf-8')
                assert not early.errors,early.errors
                _,old_saved,old_answer=_answer(http,manager,sid,ev,audit_status='reviewed')
                assert all(r['status']=='answered' for r in old_answer['requirement_outcomes'])
                assert len(early_review.wire)==1 and not early.errors
                if number<2:
                    assert not [r for r in manager.get(sid).context.analysis_state.tool_receipts]
                    assert old_answer['source_snapshot']['mode']=='consultation'
                    assert not old_answer['source_snapshot']['data_identities'] and not old_answer['source_snapshot']['uses_result_context']
                else:
                    products=[c for c in old_answer['source_snapshot']['claims'] if c['id'] in published_refs(old_answer,'claim')]
                    assert {c['value'] for c in products} == {12,120}
                prior_turns.append({'prompt':matrix['prompts'][number],'answer':old_answer,'events':ev})
            current_loop=manager.get(sid)
            current_loop.client,current_loop.auxiliary_llm_client = main,reviewer
        tickets = {}
        for name in names:
            raw = sealed_file(name+'.csv')
            upload = http.post('/api/upload', data={'file': (io.BytesIO(raw), name+'.csv')},
                               content_type='multipart/form-data')
            assert upload.status_code == 200
            tickets[name] = upload.get_json()
        main.tickets = tickets
        dispatched = time.monotonic()
        reviewer.review_originals.add(prompt)
        reviewer.review_texts.update([item['text'] for item in content])
        response = http.post('/api/chat', json={'session_id': sid, 'message': prompt,
                                                'uploads': list(tickets.values())})
        stream = response.response
        def observed_stream():
            for chunk in stream:
                samples.append({'elapsed_seconds':time.monotonic()-dispatched,
                                'chunk':chunk.decode('utf-8') if isinstance(chunk,bytes) else chunk})
                yield chunk
        response.response = observed_stream()
        events = _events(response)
        (tmp_path/'http-events.json').write_text(json.dumps(events,ensure_ascii=False),encoding='utf-8')
        if sdk:
            (tmp_path/'actual-sdk.json').write_text(json.dumps(sdk, ensure_ascii=False), encoding='utf-8')
        assert not main.errors, main.errors
        audit_unavailable = unavailable or reduced or review_budget is not None
        loop, saved, answer = _answer(http, manager, sid, events,
                                      audit_status='unavailable' if audit_unavailable else 'reviewed')
    if scenario == 'M02':
        audit_calls = [row for row in sdk if row['purpose'] == 'publication_review']
        if audit_calls:
            sdk_audit, = audit_calls
            observed = loop._publication_review_metrics
            reviewer.measurements.append({'request_bytes': len(json.dumps(sdk_audit['messages'],
                ensure_ascii=False).encode('utf-8')), 'provider_usage': None, 'actual_provider_calls': 0,
                'author_invocations': 1, 'response_bytes': observed.get('response_bytes'),
                'local_author_elapsed_seconds': observed['sdk_wall_seconds']})
        from tests.support.publication_runtime import public_request_original
        requests = [row for row in sdk if row['purpose'] == 'main']
        messages = requests[0]['messages']
        first = json.loads(messages[0]['content'].split('</accepted_answer_contract>\n', 1)[1])
        dataset = 'M02-retention'
        _, submitted = public_request_original(first, messages[1:])
        assert submitted == matrix['prompts'][0]
        assert first['current_uploads']['prior_objects'] == []
        uploaded, = first['current_uploads']['uploads']
        assert uploaded['upload_id'] == tickets[dataset]['upload_id']
        assert uploaded['sha256'].removeprefix('sha256:') == hashlib.sha256(sealed_file(dataset+'.csv')).hexdigest()
        first_calls = [c for m in requests[1]['messages'] for c in m.get('tool_calls', [])]
        load, = first_calls
        assert load['function']['name'] == 'load_data'
        load_args = {'source': 'upload:' + uploaded['upload_id'], 'name': dataset}
        assert json.loads(load['function']['arguments']) == load_args
        registration, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'start_analysis']
        assert registration['arguments'] == {'datasets': [dataset]}
        fit, = [row for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'curve_fitting']
        assert fit['arguments'] == actions[1][1]
        assert fit['data_identities'] == answer['source_snapshot']['data_identities']
        loaded,=[row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='load_data']
        assert loaded['tool_call_id'] == load['id'] and loaded['arguments'] == load_args
        assert loaded['data_identities'][dataset]==fit['data_identities'][dataset]
        from tests.support.publication_inputs import verified_dispatch_original
        binding,_=verified_dispatch_original(loop,fit)
        assert binding['method_parameters']==fit['method_parameters']
        assert binding['input_data_identities'][dataset]==loaded['data_identities'][dataset]
    elapsed = time.monotonic()-started
    assert len(main.submissions) == 1
    assert bool(main.submissions[0].get('products')) is explicit_selection
    # The host marks no default product. The fixed author selects every product
    # the scenario offered, so the offered set is what must reach the answer.
    defaults = [model_product_slots(main.views[-1])[slot] for slot in main.submissions[0]['products']]
    if scenario == 'M03' and chart_purpose == 'evidence':
        assert {row['ref'] for row in defaults if row['kind'] == 'artifact'} >= set(published_refs(answer, 'artifact'))
        assert all(row['kind'] == 'artifact' or comparison(row) for row in defaults)
    elif scenario == 'M03':
        # Host-verified comparison tables are necessary results even when the
        # charts are exploratory; exploration charts never become formal
        # products by default.
        assert not published_refs(answer, 'artifact')
        assert defaults and all(comparison(row) for row in defaults)
    elif scenario=='M02':
        expected_kinds = {'fit', 'scenario'} if omit_points else {'series', 'fit', 'scenario'}
        assert {row['target']['business_product']['kind'] for row in defaults} == expected_kinds
    else:
        assert defaults and all(comparison(row) for row in defaults)
    if review_budget is None:
        assert len(reviewer.wire) == 1
        view, = reviewer.wire
        assert [p['text'] for p in view['parts'].values() if p['kind'] == 'request' and p.get('purpose')!='business_obligation'] == [prompt]
        assert not any(p.get('request') for p in view['parts'].values())
        assert all('basis_refs' not in c and 'target' not in c for c in view['claims'])
        assert view['rendered_candidate']
    else:
        assert not reviewer.wire and not any(r['purpose'] == 'publication_review' for r in sdk)
        assert any(i['code'] == 'request_context_capacity' for i in answer['issues']), answer['issues']
    assert all(outcome['status'] == 'answered' for outcome in answer['requirement_outcomes']) is (
        chart_purpose != 'exploratory' and not omit_points and not audit_unavailable)

    cold = _cold_refresh_answer(cfg, sid, saved, answer)
    required = {'M01':['700.0','770.0','560.0','595.0','2.2727'],
                'M02':['实际观测\n\n','0.55','0.42','0.31','0.24','0.18','0.13','0.1'],
                'M03':['M03-source-'+str(i) for i in range(1,7)]}[scenario]
    first_useful, formal = None, None
    for sample in samples:
        for block in sample['chunk'].split('\n\n'):
            if not block.startswith('event:') or '\ndata: ' not in block:continue
            kind, data = block.split('\ndata: ',1)
            value = json.loads(data)
            if first_useful is None and all(marker in value.get('reply_content','') for marker in required):
                first_useful = sample['elapsed_seconds']
            if kind.strip()=='event: turn_end':formal = sample['elapsed_seconds']
    (tmp_path/'local-receipt.json').write_text(json.dumps({'scenario': scenario, 'original': prompt,
        'main_views': main.views, 'submissions': main.submissions, 'review_requests': reviewer.wire,
        'prior_original_turns':prior_turns,
        'review_measurements':reviewer.measurements,
        'answer': answer, 'evidence': cold['evidence'], 'elapsed_seconds': elapsed,
        'provider_calls': 0, 'provider_usage': None, 'natural_semantics': 'unassessed',
        'first_useful_seconds':first_useful,'formal_http_seconds':formal,
        'timing_scope':'HTTP observed actual reply_content with independent required markers; fixed authors, no Provider timing',
        'sse_samples':samples}, ensure_ascii=False, default=str), encoding='utf-8')
    return loop, saved, answer, main, reviewer


@pytest.mark.parametrize('scenario', ['M01', 'M02', 'M03', 'M03-omitted', 'M03-exploratory'])
def test_original_products_reach_same_formal_object_and_cold_export(detached_engine, tmp_path, monkeypatch, scenario):
    engine=detached_engine
    from plotly.graph_objects import Figure
    def png_unavailable(*args, **kwargs):
        raise OSError('Optional PNG unavailable; actual HTML remains required.')
    monkeypatch.setattr(Figure, 'to_image', png_unavailable)
    from data_agent.agent.publication import deliveries, native, runtime
    from data_agent.agent.publication import turns
    rebuilds = []

    def watch(original):
        def observed(*args, **kwargs):
            if checking_terminal[0]:
                rebuilds.append(original.__name__)
            return original(*args, **kwargs)
        return observed

    checking_terminal = [False]
    if scenario == 'M02':
        prepare = turns._prepare_terminal_draft

        def checked_terminal(*args, **kwargs):
            checking_terminal[0] = True
            try:
                return prepare(*args, **kwargs)
            finally:
                checking_terminal[0] = False

        monkeypatch.setattr(turns, '_prepare_terminal_draft', checked_terminal)
        monkeypatch.setattr(_owner_data_agent_agent_publication_snapshots, 'snapshot_for_turn', watch(_owner_data_agent_agent_publication_snapshots.snapshot_for_turn))
        monkeypatch.setattr(deliveries, 'catalogue', watch(deliveries.catalogue))
        monkeypatch.setattr(native, '_native_products', watch(native._native_products))
    omit_m03_comparisons = scenario == 'M03-omitted'
    exploratory_m03 = scenario == 'M03-exploratory'
    loop, saved, answer, main, review = run_original(
        engine, tmp_path, 'M03' if omit_m03_comparisons or exploratory_m03 else scenario,
        omit_m03_comparisons=omit_m03_comparisons, chart_purpose='exploratory' if exploratory_m03 else 'evidence')
    selected = set(published_refs(answer, 'claim'))
    claims = [c for c in answer['source_snapshot']['claims'] if c['id'] in selected]
    assert all(answer['body'][t['start']:t['end']] == span_text(answer, t) for t in answer['render_trace']
               if t['disposition'] == 'accepted' and span_text(answer, t))
    if scenario == 'M01':
        from data_agent.agent.publication.presentation_scope import complete_comparison_metrics
        table, = claims
        metrics = complete_comparison_metrics(table, answer['source_snapshot']['claims'])
        for name, a, b in [('amount', 700, 770), ('campaign_cost', 140, 175),
                            ('net_contribution', 560, 595), ('orders', 70, 77), ('cost_per_order', 2, 2.2727)]:
            assert metrics[name]['period_a'] == a and metrics[name]['period_b'] == b
            assert metrics[name]['diff'] == pytest.approx(b-a)
        assert ACTION in answer['body']
        assert '2026-09-07' in answer['body'] and '2026-09-20' in answer['body']
    elif scenario == 'M02':
        receipt, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'curve_fitting']
        assert 'product_ref' not in receipt and not rebuilds
        products = {tuple(c['basis_refs'][0]['result_path']): c for c in claims}
        points = products[('points',)]
        assert [(p['x'], p['y']) for p in points['value']] == list(zip(range(1, 8), [.55,.42,.31,.24,.18,.13,.1]))
        fits = products[('fits',)]['value']
        assert {f['family'] for f in fits} == {'exponential', 'power', 'logarithmic'}
        assert all(f['parameters'] and isinstance(f['r_squared'], float) for f in fits)
        import math
        observed=[.55,.42,.31,.24,.18,.13,.1]
        mean=sum(observed)/len(observed)
        for fit in fits:
            residual=sum((y-pred)**2 for y,pred in zip(observed,fit['predicted']))
            assert fit['r_squared'] == pytest.approx(1-residual/sum((y-mean)**2 for y in observed),abs=1e-8)
        scenarios=products[('scenarios',)]['value']
        assert len(scenarios) == 3 and len({s['value'] for s in scenarios})==3
        for scenario in scenarios:
            a,b=scenario['parameters']['a'],scenario['parameters']['b']
            expected=(a*math.exp(b*30) if scenario['family']=='exponential' else
                      a*30**b if scenario['family']=='power' else a+b*math.log(30))
            assert scenario['x']==30 and abs(scenario['value']-expected)<.0005
            assert scenario['status']=='unvalidated' and scenario['validation']=='none'
            assert scenario['observed_x_range']==[1.,7.]
        assert min(s['value'] for s in scenarios)<0
        assert '实际观测' in answer['body'] and '0.1' in answer['body'] and points['unit'] is None
        assert '未做留出验证、回测或外部验证' in answer['body']
    else:
        from data_agent.agent.publication.presentation_scope import complete_comparison_metrics
        assert len(answer['artifact_refs']) == (0 if exploratory_m03 else 6)
        assert len(claims) == 6
        if omit_m03_comparisons:
            authored=[model_product_slots(main.views[-1])[slot] for slot in main.submissions[-1]['products']]
            assert authored and all(row['kind']=='artifact' for row in authored)
            assert all(outcome['status']=='answered' for outcome in answer['requirement_outcomes'])
        for number in range(1,7):
            claim, = [c for c in claims if c['scope']['dataset'] == 'M03-source-'+str(number)]
            metric = complete_comparison_metrics(claim, answer['source_snapshot']['claims'])['amount']
            assert [metric[k] for k in ('period_a', 'period_b', 'diff', 'change_pct')] == [10*number,11*number,number,10]
            assert [metric['observation'][k]['source_rows'] for k in ('period_a', 'period_b')] == [1, 1]
        for artifact in answer['artifact_refs']:
            raw = (engine[1].sessions_resolved/loop.session_id/artifact['path']).read_bytes()
            assert artifact['sha256'] == 'sha256:'+hashlib.sha256(raw).hexdigest()
            assert artifact['target']['parameters']['purpose'] == 'evidence'
        from tests.test_n2_current_evidence import ContinueMain
        from tests.test_n2_multiturn_context import fixed_client
        from tests.test_shared_contract_normal_chains import _app, _cold_refresh_answer, _events
        from data_agent.agent.publication.accepted_answers import read_answer
        from data_agent.session.history import load_canonical_history, load_session

        state = loop.context.analysis_state
        workspace = engine[1].sessions_resolved / loop.session_id
        if exploratory_m03:
            charts = [r for r in state.tool_receipts if r['tool_name'] == 'create_chart']
            assert len(charts) == 6 and all(r['arguments']['purpose'] == 'exploratory' for r in charts)
            files = {p.name:p.read_bytes() for p in (workspace/'charts').glob('*.html')}
            assert len(files) == 6
            assert any(o['status'] != 'answered' for o in answer['requirement_outcomes'])
        reference = deepcopy(committed_answer_refs(state.session_id)[-1])
        prior = deepcopy(state.tool_receipts)
        sid = loop.session_id
        interlude = ReceiptAuthor([], lambda _: False, [{'purpose':'knowledge',
            'text':'右偏分布的尾部朝向较大的取值。'}])
        app, warm = _app(interlude, RemainingReview(originals=['什么是右偏分布？'],texts=['右偏分布的尾部朝向较大的取值。']))
        # A single complete turn cannot be archived before a newer user turn.
        with app.test_client() as http:
            side = _events(http.post('/api/chat', json={'session_id': sid, 'message': '什么是右偏分布？'}))
            warm_loop = warm.get(sid)
            assert warm_loop is not None
            assert [r['status'] for e,r in side if e=='turn_end'] == ['completed']
            assert warm_loop.context.analysis_state.tool_receipts == prior
            before = load_canonical_history(sid)
            response = http.post('/api/compact', json={'session_id': sid})
            assert response.status_code == 200, response.get_json()
            compacted = load_canonical_history(sid)
            assert compacted == before and response.json['saved'] > 0, response.get_json()
            from data_agent.session.history import load_model_context
            prefix = compacted.messages[:load_model_context(sid)['stop']]
            assert any(m.get('answer_ref') == reference for m in prefix)

        def forbid_repeat(*args, **kwargs):
            raise AssertionError('Cold continuation recalculated a completed source.')
        from data_agent.tools import eda
        monkeypatch.setattr(eda, '_period_comparison_result', forbid_repeat)
        class ColdFollow(ContinueMain):
            def review_live(self, view):
                response = super().review_live(view)
                if exploratory_m03:
                    assert not any(p['kind'] == 'artifact' for p in view['products'].values())
                    doc = json.loads(response.text)
                    for slot, part in view['parts'].items():
                        if part['kind'] == 'request':
                            doc['decisions'][slot] = {'disposition':'gap', 'reason':'原问的正式图仍未交付。'}
                    response.text = json.dumps(doc, ensure_ascii=False)
                return response

        follow = ColdFollow()
        follow.terminal_content = []
        follow.review_originals.update(json.loads(MATRIX.read_text('utf-8'))['scenario_inputs']['M03']['prompts'])
        original_matrix=json.loads(MATRIX.read_text('utf-8'))['scenario_inputs']['M03']
        original_names=[Path(name).stem for name in original_matrix['fixtures']]
        declare_review_original(follow,original=original_matrix['prompts'][0],
            proposals=comparison_registration(original_names,original_matrix['prompts'][0])[1]['obligations'])
        dispatches = []
        app, cold = _app(follow, object())
        client = fixed_client(follow, dispatches)
        cold._client_factory = lambda **_: client
        cold._auxiliary_client_factory = client.for_purpose
        with app.test_client() as http:
            assert cold.get(sid) is None and warm_loop is not None
            refreshed = http.get('/api/sessions/' + sid).get_json()
            assert any(m.get('answer_ref') == reference and m['content'] == answer['body']
                       for m in refreshed['messages'])
            original = json.loads(MATRIX.read_text('utf-8'))['scenario_inputs']['M03']['prompts'][1]
            events = _events(http.post('/api/chat', json={'session_id': sid, 'message': original}))
            (tmp_path / 'cold-followup-events.json').write_text(json.dumps(events, ensure_ascii=False), 'utf-8')
            terminal, = [r for e, r in events if e == 'turn_end']
            assert terminal['status'] == 'completed', events
            resumed = cold.get(sid)
            assert resumed is not warm_loop and resumed is not loop
            fresh = resumed.context.analysis_state
            message, = [m for m in load_session(sid)['messages'] if m.get('answer_ref') and m.get('reply_id') == terminal['reply_id']]
            latest = read_answer(sid, message['answer_ref'])
            assert latest['body'] == terminal['reply_content']
        assert follow.calls == ['continue_analysis']
        review_call, = follow.audit_requests
        history, = review_call['historical_delivery']
        assert history['answer_id'] == reference['answer_id'] and history['products']
        assert fresh.tool_receipts[:len(prior)] == prior
        assert [r['tool_name'] for r in fresh.tool_receipts[len(prior):]] == ['continue_analysis']
        assert read_answer(sid, reference) == answer
        assert all(o['status'] == 'answered' for o in latest['requirement_outcomes']) is not exploratory_m03, latest['issues']
        if exploratory_m03:
            assert not latest['artifact_refs']
            assert all(review_call['products'][ref]['kind'] != 'artifact' for ref in history['products'])
            assert {p.name:p.read_bytes() for p in (workspace/'charts').glob('*.html')} == files
        else:
            trace, = [r for r in latest['render_trace'] if r['kind'] == 'continuation']
            assert trace['answer_ref'] == reference
            assert saved['reply_id'] in latest['body']
        # The completed continuation links back to the six original charts.
        # Verify the linked public owners and chart bytes without copying them.
        original_public, = [m for m in refreshed['messages'] if m.get('answer_ref') == reference]
        public_charts = original_public.get('accepted_artifacts', [])
        assert {a['id']: a['sha256'] for a in public_charts} == {a['id']: a['sha256'] for a in answer['artifact_refs']}
        assert all(hashlib.sha256((engine[1].sessions_resolved / sid / a['path']).read_bytes()).hexdigest()
                   == a['sha256'].removeprefix('sha256:') for a in answer['artifact_refs'])
        with app.test_client() as http:
            for chart in public_charts:
                chart_bytes = http.get('/api/files/' + chart['path'])
                assert chart_bytes.status_code == 200
                assert 'sha256:' + hashlib.sha256(chart_bytes.data).hexdigest() == chart['sha256']
        _cold_refresh_answer(engine[1], sid, message, latest)
        (tmp_path / 'cold-followup-sdk.json').write_text(json.dumps(dispatches, ensure_ascii=False), 'utf-8')


def test_original_six_source_http_reaches_real_review_capacity(http_engine, tmp_path, monkeypatch):
    from plotly.graph_objects import Figure

    def png_unavailable(*args, **kwargs):
        raise OSError('Optional PNG unavailable; actual HTML remains required.')
    monkeypatch.setattr(Figure, 'to_image', png_unavailable)
    loop, _, answer, _, _ = run_original(http_engine, tmp_path, 'M03', review_budget=1024)
    assert not answer['artifact_refs'] and len(published_refs(answer, 'claim')) == 6
    originals=answer['source_snapshot']['artifacts']
    assert len(originals)==6 and sum(r['tool_name']=='create_chart' for r in loop.context.analysis_state.tool_receipts)==6
    for chart in originals:
        raw=(http_engine[1].sessions_resolved/loop.session_id/chart['path']).read_bytes()
        assert chart['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
    graph_trace=[row for row in answer['render_trace'] if row['kind']=='artifact']
    assert len(graph_trace)==6 and all(row['disposition']!='accepted' for row in graph_trace)
    assert all(r['status'] == 'partial' for r in answer['requirement_outcomes'])
    assert '本轮发布前语义审核不可用' in answer['body']


def test_omitted_seven_observations_leave_a_reviewed_gap_and_keep_the_actual_fits(http_engine, tmp_path):
    _, _, answer, _, _ = run_original(http_engine,tmp_path,'M02',omit_points=True)
    selected = set(published_refs(answer,'claim'))
    points, = [c for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['result_path'] == ['points']]
    assert points['id'] not in selected and '实际观测\n\n' not in answer['body']
    assert [(p['x'],p['y']) for p in points['value']] == list(zip(range(1,8),[.55,.42,.31,.24,.18,.13,.1]))
    assert {c['target']['business_product']['kind'] for c in answer['source_snapshot']['claims']
            if c['id'] in selected} == {'fit','scenario'}
    assert '拟合模型与误差' in answer['body'] and '未来真实留存未知' in answer['body']
    assert answer['audit_status'] == 'reviewed'
    assert all(r['status'] == 'partial' and '七天逐点观测' in r['reason'] for r in answer['requirement_outcomes'])


@pytest.mark.parametrize('selection', ['omitted', 'empty', 'null_then_repair'])
def test_original_six_required_charts_survive_missing_model_selections_and_one_repair(http_engine, tmp_path, monkeypatch, selection):
    from data_agent.llm.client import Response, ToolCall
    from plotly.graph_objects import Figure
    original_chat = ReceiptAuthor.chat
    repairs = []

    def submit_without_selection(author, messages, system='', tools=None, **kwargs):
        if getattr(author, '_sent_null_selection', False):
            feedback = json.loads(messages[-1]['content'])
            assert not repairs and feedback['code']=='typed_terminal_schema'
            assert any(row['path']==['products'] for row in feedback['repair']['errors'])
            assert [tool['name'] for tool in tools]==['submit_answer']
            assert 'products' in tools[0]['parameters']['properties']
            repaired = {'content':deepcopy(author.terminal_content), 'products':[]}
            repairs.append({'feedback':feedback, 'arguments':deepcopy(repaired)})
            return Response(text=markdown_from_typed(repaired))
        response = original_chat(author, messages, system=system, tools=tools, **kwargs)
        for call in response.tool_calls:
            if call.name != 'submit_answer':
                continue
            if selection=='omitted':
                call.arguments.pop('products')
            else:
                call.arguments['products'] = None if selection=='null_then_repair' else []
                author._sent_null_selection = selection=='null_then_repair'
            author.submissions[-1] = deepcopy(call.arguments)
        return response

    monkeypatch.setattr(ReceiptAuthor, 'chat', submit_without_selection)
    monkeypatch.setattr(Figure, 'to_image', lambda *a, **k: (_ for _ in ()).throw(OSError('Optional PNG')))
    _, _, answer, main, review = run_original(http_engine, tmp_path, 'M03', explicit_selection=False)
    assert len(review.wire)==1 and len(repairs)==(1 if selection=='null_then_repair' else 0)
    assert len(answer['artifact_refs'])==6 and len(published_refs(answer, 'claim'))==6
    assert all(outcome['status']=='answered' for outcome in answer['requirement_outcomes'])
    assert len({artifact['target']['dataset'] for artifact in answer['artifact_refs']})==6
    assert all(artifact['target']['chart_binding']['publication_level']=='result_bound'
               for artifact in answer['artifact_refs'])
    assert all(not submission.get('products') for submission in main.submissions)
    (tmp_path/'original-scope-without-selection.json').write_text(json.dumps({
        'selection':selection, 'submissions':main.submissions, 'repair':repairs,
        'review':review.wire, 'answer':answer}, ensure_ascii=False), encoding='utf-8')


@pytest.mark.parametrize('scenario', ['M01','M02','M03'])
def test_unavailable_single_review_retains_only_chosen_products_with_visible_gap(http_engine,tmp_path,monkeypatch,scenario):
    from plotly.graph_objects import Figure
    def no_png(*args,**kwargs):raise OSError('Optional PNG only.')
    monkeypatch.setattr(Figure,'to_image',no_png)
    _,_,answer,main,review = run_original(http_engine,tmp_path,scenario,unavailable=True)
    assert len(review.wire) == len(review.measurements) == 1
    assert answer['audit_status'] == 'unavailable' and published_refs(answer,'claim')
    assert not [t for t in answer['render_trace'] if t['kind']=='text' and t['disposition']=='accepted']
    assert '本轮发布前语义审核不可用' in answer['body']
    assert '待审开放文字未发布' in answer['body']
    original = json.loads(MATRIX.read_text('utf-8'))['scenario_inputs'][scenario]['prompts'][3 if scenario=='M01' else 0]
    current_ids = {r['id'] for r in answer['source_snapshot']['requirements'] if r.get('source_request') == original}
    assert current_ids and all(r['status']=='partial' for r in answer['requirement_outcomes'] if r['requirement_id'] in current_ids)
    if scenario == 'M03':
        assert not answer['artifact_refs'] and len(answer['source_snapshot']['artifacts'])==6
        for chart in answer['source_snapshot']['artifacts']:
            raw=(http_engine[1].sessions_resolved/answer['source_snapshot']['session_id']/chart['path']).read_bytes()
            assert chart['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
    if scenario == 'M02': assert '实际观测\n\n' in answer['body']
    if scenario == 'M01': assert ACTION not in answer['body']


@pytest.mark.parametrize('outcome', ['fixed', 'illegal', 'change_good'])
def test_b_one_allowance_preserves_selection_good_text_and_exact_contract(engine, outcome, tmp_path):
    from data_agent.llm.client import Response, ToolCall
    from tests.test_native_business_contracts import seed
    from data_agent.session.history import _read_meta_file, _session_dir
    loop, _ = engine
    seed(loop)
    good, repaired = '已核结果仅描述当前观测范围。', '当前结果不能证明因果。'
    class Main(ReceiptAuthor):
        repairs = []
        def chat(self, messages, system='', tools=None, **kwargs):
            definition = next((d for d in tools or [] if 'repair_of' in d['parameters'].get('properties', {})), None)
            if definition is None:
                return super().chat(messages, system=system, tools=tools, **kwargs)
            feedback = json.loads(messages[-1]['content'])
            self.repairs.append(feedback)
            assert [d['name'] for d in tools] == ['submit_answer']
            schema = definition['parameters']['properties']
            assert schema['repair_of']['const'] == feedback['repair']['repair_of']
            assert feedback['repair']['available_products']
            paths = [err['path'] for p in feedback['repair']['parts'] for err in p['errors']]
            assert ['content', 1, 'runs'] in paths and ['content', 1, 'foreign'] in paths
            assert ['content', 2, 'product'] in paths
            assert {p['part_id'] for p in feedback['repair']['parts']} == {'content:1','content:2'}
            replacement = {'purpose': 'limitation', 'text': repaired}
            if outcome == 'illegal': replacement = {'purpose': 'limitation', 'runs': {}}
            view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
            chosen, = [slot for slot,row in model_product_slots(view).items() if row.get('target',{}).get('statistic')=='rows']
            return Response(tool_calls=[ToolCall('repair', 'submit_answer', {
                'repair_of': definition['parameters']['properties']['repair_of']['const'],
                'replacements': [{'part_id': 'content:0' if outcome == 'change_good' else 'content:1',
                                  'content': replacement}, {'part_id':'content:2','content':{'product':chosen}}]})])
    main = Main([('start_analysis', {'datasets':['orders']}), ('describe_dataset', {'name':'orders','record_count':True})],
        lambda row: row.get('target', {}).get('statistic') == 'rows',
        [{'purpose':'interpretation','text':good}, {'purpose':'limitation','runs':{},'foreign':True},
         {'product':'product_9999999'}])
    reviewer = RemainingReview()
    loop.client, loop.auxiliary_llm_client = main, reviewer
    reviewer.review_originals.add('报告orders记录数并说明解释和限制。')
    reviewer.review_texts.update([good,repaired])
    declare_review_original(loop,original='报告orders记录数并说明解释和限制。')
    result = loop.run_turn_structured('报告orders记录数并说明解释和限制。')
    answer = loop._accepted_answer
    assert answer and len(main.repairs) == len(reviewer.wire) == 1, (result, main.errors)
    assert good in answer['body'] and (repaired in answer['body']) is (outcome == 'fixed')
    assert any(c['value'] == 12 for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim'))
    assert _read_meta_file(_session_dir(loop.session_id))['terminal_recovery']['used'] is True
    from data_agent.agent.publication.turns import terminal_recovery_checkpoint
    loop._turn_finalization_recovery_used=False
    loop._terminal_repair=None
    assert terminal_recovery_checkpoint(loop)['used'] is True
    trace = answer['submission_trace']
    assert bool(trace['recovery_failure']) is (outcome != 'fixed')
    if outcome != 'fixed':
        # The illegal proposal remains rejected and B remains spent. Only the
        # retained composition and this local author's whole-request vote can
        # settle completion; rejected optional drafts have no separate veto.
        assert all(r['status'] == 'answered' for r in answer['requirement_outcomes'])
        assert not any(i['code']=='audit_unadmitted_submission' for i in answer['issues'])
    else:
        assert all(r['status']=='answered' for r in answer['requirement_outcomes'])
        assert answer['body'].index(good) < answer['body'].index(repaired)
        accepted = [t for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted']
        assert len(accepted)==1
    (tmp_path/'b-receipt.json').write_text(json.dumps({'feedback':main.repairs,'answer':answer},ensure_ascii=False),encoding='utf-8')


def test_rewrite_repair_wire_admits_only_parts_that_can_merge_into_the_original():
    from types import SimpleNamespace

    from jsonschema import Draft7Validator

    from data_agent.agent.publication.turns import _assemble_part_repair, terminal_tool_definitions

    original = {'content': [
        {'purpose': 'interpretation', 'text': '原有效段保留。'},
        {'purpose': 'limitation', 'runs': []},
    ]}
    # Source and prose share one terminal; part repair retains the same draft.
    terminal, = terminal_tool_definitions()
    assert terminal['name']=='submit_answer'
    Draft7Validator(terminal['parameters']).validate({
        'source_answer':'answer_0','audience':'business','scope':'turn',
        'content':[{'purpose':'interpretation','text':'原有效段保留。'}]})
    repair = {'token': 'same-draft', 'channel': 'submit_answer', 'parts': ['content:1'], 'arguments': original}
    from data_agent.agent.analysis_state import AnalysisSessionState
    repair_schema = terminal_tool_definitions(SimpleNamespace(
        _terminal_repair=repair, context=SimpleNamespace(analysis_state=AnalysisSessionState('repair_wire')),
        messages=[]))[0]['parameters']
    replacement = {'repair_of': repair['token'], 'replacements': [
        {'part_id': 'content:1', 'content': {'purpose': 'limitation', 'text': '仅覆盖当前快照。'}},
    ]}
    assert not Draft7Validator(repair_schema).is_valid({**replacement, 'replacements': [
        {'part_id': 'content:1', 'content': original['content'][1]},
    ]})
    Draft7Validator(repair_schema).validate(replacement)
    merged, channel = _assemble_part_repair(repair, replacement)
    terminal = next(tool for tool in terminal_tool_definitions() if tool['name'] == channel)
    Draft7Validator(terminal['parameters']).validate(merged)
    assert merged['content'][0] == original['content'][0]
    assert merged['content'][1] == replacement['replacements'][0]['content']


def test_current_phase_offers_no_raw_contract_but_retains_explicit_resume(engine):
    from data_agent.agent.execution_scope import tools_for_scope, WorkspaceScopeSnapshot
    from data_agent.tools.registry import registry
    from data_agent.tools import analysis_flow, eda, sandbox
    names = ['describe_dataset', 'preview_data', 'compare_periods', 'continue_analysis', 'run_python']
    tools = [registry.get(n).to_llm_schema() for n in names]
    assert tools_for_scope(tools,WorkspaceScopeSnapshot(phase='idle'),registry)==tools
    projected = tools_for_scope(tools, WorkspaceScopeSnapshot(phase='error'), registry)
    assert {d['name'] for d in projected} == {'continue_analysis', 'run_python'}
    assert next(d for d in projected if d['name']=='run_python')['parameters']['properties']['inputs']['maxItems'] == 0
    assert tools_for_scope(tools, WorkspaceScopeSnapshot(phase='execution'), registry) == tools
    for name in ('start_analysis', 'continue_analysis'):
        definition = registry.get(name)
        assert 'response_projection' not in definition.argument_schema()['properties']
        assert definition.argument_errors({'datasets':['orders'], 'response_projection':{}} if name=='start_analysis'
                                          else {'response_projection':{}})


def _observe_original_m05_terminal(monkeypatch, observe):
    from data_agent.agent.publication import turns
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from tests.support.m05_transport import M05Transport, _original_prompts
    from tests.test_shared_contract_normal_chains import _app, _events, _answer

    original_terminal = turns.prepare_terminal_draft
    visited = []

    def terminal(loop, response):
        snapshot = loop._publication_runtime.snapshot.as_dict()
        assert {(c['target'].get('statistic'), c['value']) for c in snapshot['claims']
                if c['target'].get('statistic') in {'rows', 'sum'}} == {('rows', 12), ('sum', 120)}
        observe(loop, response, snapshot, original_terminal)
        visited.append(response.request_frame.request_id)
        return original_terminal(loop, response)

    monkeypatch.setattr(turns, 'prepare_terminal_draft', terminal)
    transport = M05Transport(original_calculation=_original_prompts()[0])
    client = LLMClient(model_id='private/m05-offline', max_tokens=4096,
                       transport=transport, request_policy=ONE_SHOT)
    app, manager = _app(client, client.for_purpose())
    scenario = json.loads(MATRIX.read_text('utf-8'))['scenario_inputs']['M05']
    name, = scenario['fixtures']
    sid = 'original_terminal_regression'
    with app.test_client() as http:
        uploaded = http.post('/api/upload', data={'file': (io.BytesIO(sealed_file(name)), name)})
        assert uploaded.status_code == 200
        events = _events(http.post('/api/chat', json={'session_id': sid,
            'message': scenario['prompts'][0], 'uploads': [uploaded.get_json()]}))
        _answer(http, manager, sid, events)
    assert len(visited) == 1
    assert [call['tools'] for call in transport.calls if call['role'] == 'main'] == [
        ['load_data'], ['start_analysis', 'describe_dataset'], ['submit_answer']]


def test_saved_unconfirmed_description_has_no_candidate_or_default_authority(http_engine, monkeypatch):
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import presentation_products

    def observe(loop, response, snapshot, prepare):
        root, = [r for r in snapshot['requirements'] if r.get('request_root')]
        state = loop.context.analysis_state
        rows = catalogue(snapshot['claims'], snapshot['artifacts'], state=state)
        before = presentation_products(root, rows, state.tool_receipts)
        old = deepcopy(root)
        old['response_projection'] = {'proposal':{'source_ref':'historical','results':[{
            'kind':'table','scope':{'datasets':['foreign'],'quantity':'ratio',
                                  'parameters':{'period_a':'wrong-window'}}}]}}
        after = presentation_products(old, rows, state.tool_receipts)
        # A saved historical description changes nothing.  (This projection
        # reads the snapshot rows, so the live request binding is exercised by
        # tests/test_n2c_s4_host_inclusion.py.)
        assert before == after and before[0]
        assert {c['id'] for c in snapshot['claims'] if c['target'].get('statistic') in {'rows','sum'}} <= set(after[0])

    _observe_original_m05_terminal(monkeypatch, observe)


def test_only_difference_and_negated_total_do_not_select_other_eligible_products(engine):
    from tests.support.publication_inputs import load_original_input
    loop,cfg=engine
    source=cfg.workspace_resolved/'inbox'/'M01-action.csv'
    source.parent.mkdir(parents=True,exist_ok=True)
    raw=sealed_file('M01-action.csv')
    source.write_bytes(raw)
    receipt,loaded=load_original_input(loop,source,'M01-action')
    assert receipt and loaded['status']=='loaded' and source.read_bytes()==raw,loaded
    main = ReceiptAuthor([('start_analysis',{'datasets':['M01-action']}),('compare_periods',{
        'name':'M01-action','date_col':'date','metrics':['amount'],
        'period_a':'2026-09-07~2026-09-13','period_b':'2026-09-14~2026-09-20'})],
        lambda row: row.get('target',{}).get('business_product',{}).get('quantity')=='difference')
    loop.client,loop.auxiliary_llm_client = main,RemainingReview()
    loop.auxiliary_llm_client.review_originals.add('比较M01-action两个原窗口的amount，只报告差值，不展示合计或其他统计；不要作因果结论。')
    declare_review_original(loop,original='比较M01-action两个原窗口的amount，只报告差值，不展示合计或其他统计；不要作因果结论。')
    loop.run_turn_structured('比较M01-action两个原窗口的amount，只报告差值，不展示合计或其他统计；不要作因果结论。')
    answer = loop._accepted_answer
    selected = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim')]
    assert len(selected) == 1 and selected[0]['value'] == 70
    assert selected[0]['target']['business_product']['quantity'] == 'difference'
    assert all(r['status']=='answered' for r in answer['requirement_outcomes'])
    # The host marks no default product; the author selects the one original difference.
    assert all('included_by_default' not in p for p in model_product_slots(main.views[-1]).values())
    authored=[model_product_slots(main.views[-1])[slot] for slot in main.submissions[-1]['products']]
    assert len(authored)==1 and authored[0]['target']['business_product']['quantity']=='difference'


@pytest.mark.parametrize('fault', [None,'source','unit','limit','value'])
def test_review_groups_only_exact_receipt_children_without_erasing_distinctions(fault):
    from data_agent.agent.publication.live_review import _group_evidence
    parent = {'id':'parent','value':[{'x':1,'y':.1}],'unit':None,'limitations':['unverified'],
              'basis_refs':[{'receipt_id':'r','data_identities':{'source':'v1'},'result_path':['points']}]}
    child = {'id':'child','value':.1,'unit':None,'limitations':['unverified'],
             'basis_refs':[{'receipt_id':'r','data_identities':{'source':'v1'},'result_path':['points',0,'y']}]}
    if fault=='source':child['basis_refs'][0]['data_identities']={'other':'v1'}
    if fault=='unit':child['unit']='ratio'
    if fault=='limit':child['limitations'].append('independent counterevidence')
    if fault=='value':child['value']=.2
    claims={'parent':parent,'child':child}
    assert _group_evidence(claims,['parent','child'],set()) == (['parent'] if fault is None else ['parent','child'])
    assert _group_evidence(claims,['parent','child'],{'child'}) == ['parent','child']


def test_unavailable_review_preserves_explicit_inline_product_without_open_text(engine):
    from tests.test_native_business_contracts import seed
    from data_agent.llm.client import HardRequestTimeout
    loop,_ = engine
    seed(loop)
    class Main(ReceiptAuthor):
        def chat(self,messages,system='',**kwargs):
            response=super().chat(messages,system=system,**kwargs)
            for call in response.tool_calls:
                if call.name=='submit_answer':
                    view=self.views[-1]
                    product, = [p for p in model_product_slots(view).values() if p.get('target',{}).get('statistic')=='rows']
                    ref, = [key for key,row in _current_answer_references(view).items()
                            if row.get('claim_id')==product['ref'] and row.get('path')==[] and row['kind']=='quantity']
                    call.arguments['content']=[{'purpose':'interpretation','runs':[{'text':'当前记录数为'}, {'ref':ref},
                        {'text':'；其业务含义仍应结合当前范围理解。'}]}]
            return response
    class Review(RemainingReview):
        def chat_once(self,messages,system='',**kwargs):
            self.wire.append(json.loads(messages[-1]['content']))
            raise HardRequestTimeout('Single original review unavailable.')
    main=Main([('start_analysis',{'datasets':['orders']}),('describe_dataset',{'name':'orders','record_count':True})],lambda p:False)
    review=Review()
    loop.client,loop.auxiliary_llm_client=main,review
    review.review_originals.add('报告orders记录数并解释当前范围。')
    declare_review_original(loop,original='报告orders记录数并解释当前范围。')
    loop.run_turn_structured('报告orders记录数并解释当前范围。')
    answer=loop._accepted_answer
    assert answer and answer['audit_status']=='unavailable' and len(review.wire)==1
    assert any(c['value']==12 for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim'))
    assert '其业务含义仍应' not in answer['body'] and '方法与结果解释未核' in answer['body']
    assert all(r['status']=='partial' for r in answer['requirement_outcomes'])


def test_commit_invalidation_preserves_actual_optional_selection_without_prior_delivery(engine,tmp_path,monkeypatch):
    import data_agent.agent.publication.runtime as runtime
    from data_agent.agent.publication.contracts import digest
    from plotly.graph_objects import Figure
    def no_png(*args,**kwargs):raise OSError('Optional PNG only.')
    monkeypatch.setattr(Figure,'to_image',no_png)
    original=runtime._commit
    retain=runtime._retain_unchanged_deliveries
    def observed_retention(*args,**kwargs):
        try:return retain(*args,**kwargs)
        except Exception:
            import traceback
            (tmp_path/'retention-failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
            raise
    monkeypatch.setattr(runtime,'_retain_unchanged_deliveries',observed_retention)
    build_snapshot = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn
    narrowed_refs = []
    def observe_snapshot(*args, **kwargs):
        if kwargs.get('excluded_artifacts'):
            narrowed_refs.append((kwargs['excluded_artifacts'], set(kwargs['issued_receipts'])))
        return build_snapshot(*args, **kwargs)
    monkeypatch.setattr(_owner_data_agent_agent_publication_snapshots, 'snapshot_for_turn', observe_snapshot)
    changed=[]
    active = False
    collect = _owner_data_agent_agent_publication_products.collect_products
    reads = []
    def observe_collect(*args, **kwargs):
        if active:
            reads.append(kwargs.get('receipt_ids'))
        return collect(*args, **kwargs)
    monkeypatch.setattr(_owner_data_agent_agent_publication_products, 'collect_products', observe_collect)
    def invalidate_one_actual_chart(loop,message,text):
        nonlocal active
        answer=loop._accepted_answer
        if answer and not changed:
            assert not committed_answer_refs(loop.session_id)
            assert len(answer['artifact_refs']) == 6
            artifact=answer['artifact_refs'][0]
            path=engine[1].sessions_resolved/loop.session_id/artifact['path']
            raw=path.read_bytes()
            assert artifact['sha256'] == 'sha256:'+hashlib.sha256(raw).hexdigest()
            (tmp_path/'invalidated-chart.original.html').write_bytes(raw)
            path.write_bytes(raw+b'\n<!-- controlled late integrity fault -->')
            changed.append(artifact['id'])
        active = True
        try:
            return original(loop,message,text)
        finally:
            active = False
    monkeypatch.setattr(runtime,'_commit',invalidate_one_actual_chart)
    _,_,answer,_,review=run_original(engine,tmp_path,'M03',reduced=True)
    assert len(review.wire)==1 and len(changed)==1
    (excluded, issued), = narrowed_refs
    assert excluded == {changed[0]} and issued
    assert reads == [issued]
    assert len(answer['artifact_refs'])==5 and changed[0] not in {a['id'] for a in answer['artifact_refs']}
    assert len(published_refs(answer,'claim'))==6
    assert all(r['status']=='partial' for r in answer['requirement_outcomes'])
    assert not any(r.get('prior_deliveries') for r in answer['source_snapshot']['requirements'])
    assert not [t for t in answer['render_trace'] if t['kind']=='text' and t['disposition']=='accepted']
    assert '提交前部分产物失效' in answer['body']


@pytest.mark.parametrize('fault', ['optional_chart', 'inline_source'])
def test_commit_recovery_keeps_only_current_reviewed_inline_text(engine, tmp_path, monkeypatch, fault):
    import pandas as pd
    import data_agent.agent.publication.runtime as runtime
    from contextvars import Context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from data_agent.llm.client import Response
    from plotly.graph_objects import Figure
    from tests.support.publication_inputs import persist_original_data, read_original_frame
    from tests.support.source_units import external_source_write
    from tests.test_native_business_contracts import seed

    loop, cfg = engine
    persist_original_data(loop, 'peers', pd.DataFrame({'amount':[2, 4, 6]}))
    seed(loop)
    original_orders = read_original_frame(loop, 'orders')
    prompt = '报告orders和peers各自记录数，绘制orders原值图；解释orders记录数仅限当前观测，不证明因果。'
    text = 'orders当前记录数为12；这里只解释当前观测，不证明因果。'

    class Main(ReceiptAuthor):
        def chat(self, messages, system='', **kwargs):
            if '</accepted_answer_contract>\n' in system:
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                rows = [row for row in model_product_slots(view).values()
                        if row.get('target', {}).get('statistic')=='rows'
                        and row.get('target', {}).get('dataset')=='orders']
                if rows and self.actions and self.actions[0][0]=='create_chart':
                    self.actions[0][1]['evidence_ids'] = rows[0]['ref']
            response = super().chat(messages, system=system, **kwargs)
            if '</accepted_answer_contract>\n' in system and not response.tool_calls:
                row, = rows
                ref, = [key for key, item in _current_answer_references(view).items()
                        if item.get('claim_id')==row['ref'] and item.get('path')==[] and item['kind']=='quantity']
                response.text += '\n\norders当前记录数为[[value:' + ref + ']]；这里只解释当前观测，不证明因果。'
            return response

    class Review(RemainingReview):
        def chat(self, messages, system='', **kwargs):
            response = super().chat(messages, system=system, **kwargs)
            if system == INSTRUCTIONS:
                result = json.loads(response.text)
                for slot, part in self.wire[-1]['parts'].items():
                    if part['kind']=='text':
                        assert part['text']==text and part['sources']
                        result['decisions'][slot]['segment_sources_only'] = True
                return Response(text=json.dumps(result, ensure_ascii=False))
            return response

    main = Main([('start_analysis', {'datasets':['orders','peers']}),
        ('describe_dataset', {'name':'orders','record_count':True}),
        ('describe_dataset', {'name':'peers','record_count':True}),
        ('create_chart', {'data':'orders','chart_type':'line','x_col':'day','y_col':'amount',
                          'purpose':'evidence','scale_mode':'raw','title':'current orders'})],
        lambda row: row['kind']=='artifact' or row.get('target',{}).get('statistic')=='rows')
    main.batch_actions = False
    reviewer = Review(originals=[prompt], texts=[text])
    reviewer.review_titles.add('current orders')
    loop.client, loop.auxiliary_llm_client = main, reviewer
    declare_review_original(loop, original=prompt)
    monkeypatch.setattr(Figure, 'to_image', lambda *a, **k: (_ for _ in ()).throw(OSError('Optional PNG')))
    original_commit = runtime._commit
    before = []

    def change_actual_product(target, message, body):
        candidate = deepcopy(target._accepted_answer)
        assert not before and text in body
        part, = [p for p in candidate['render_trace'] if p['kind']=='text' and p['disposition']=='accepted']
        assert candidate['audit_status']=='reviewed' and part['inline_claim_refs'] and part['segment_sources_only']
        assert all(r['status']=='answered' for r in candidate['requirement_outcomes'])
        before.append(candidate)
        if fault == 'optional_chart':
            artifact, = candidate['artifact_refs']
            path = cfg.sessions_resolved / target.session_id / artifact['path']
            raw = path.read_bytes()
            assert artifact['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
            (tmp_path/'chart-before-fault.html').write_bytes(raw)
            path.write_bytes(raw+b'\n<!-- actual late fault -->')
        else:
            identity = candidate['source_snapshot']['data_identities']['orders']
            assert target.context.workspace._receipt_identity_matches('orders', identity)
            external_source_write(target, 'orders', original_orders.iloc[:-1])
            assert not target.context.workspace._receipt_identity_matches('orders', identity)
        return original_commit(target, message, body)

    monkeypatch.setattr(runtime, '_commit', change_actual_product)
    result = loop.run_turn_structured(prompt)
    assert committed_answer_refs(loop.session_id), (result.content, [
        failure['exception'] for failure in main.errors], len(reviewer.wire), len(before))
    reference, = committed_answer_refs(loop.session_id)
    answer = read_answer(loop.session_id, reference)
    assert len(before)==len(reviewer.wire)==1, (result, main.errors)
    assert answer['audit_status']=='unavailable' and not answer['artifact_refs']
    assert all(r['status']=='partial' for r in answer['requirement_outcomes'])
    retained = [p for p in answer['render_trace'] if p['kind']=='text' and p['disposition']=='accepted']
    assert bool(retained) is (fault=='optional_chart')
    assert (text in answer['body']) is (fault=='optional_chart')
    if retained:
        part, = retained
        assert span_text(answer, part)==text and part['inline_claim_refs'] and part['segment_sources_only']
        for inline in [p for p in answer['render_trace'] if p.get('inline')]:
            assert answer['body'][inline['start']:inline['end']]==span_text(answer, inline)=='12'
            assert inline['ref'] in part['inline_claim_refs']
    products = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    assert any(c['value']==3 and c['scope']['dataset']=='peers' for c in products)
    assert any(c['value']==12 and c['scope']['dataset']=='orders' for c in products) is (fault=='optional_chart')
    raw = (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()
    assert Context().run(lambda: read_answer(loop.session_id, reference))==answer
    markdown=answer['body']
    assert Context().run(lambda:read_answer(loop.session_id,reference))['answer_id']==answer['answer_id']
    if fault == 'optional_chart':
        assert '### current orders' not in markdown
    assert (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()==raw


def test_original_1109_illegal_repair_stays_rejected_without_mapping_foreign_identity(http_engine, monkeypatch):
    from tests.test_s5_typed_terminal import _submission
    from data_agent.agent.publication.contracts import ContractError
    raw=(SEALED/'M01-part-repair-actual.json').read_bytes()
    frozen=hashlib.sha256(raw).hexdigest()
    original=json.loads((SEALED/'manifest.json').read_text('utf-8'))['files']['M01-part-repair-actual.json']
    assert frozen==original['sha256'] and len(raw)==original['bytes']
    proposals=json.loads(raw)
    assert proposals and 'repair_of' in proposals[0]

    def observe(loop, response, snapshot, prepare):
        before = deepcopy(loop.context.analysis_state.__dict__)
        with pytest.raises(ContractError) as error:
            prepare(loop, _submission(response.request_frame, deepcopy(proposals[0])))
        assert error.value.code == 'typed_terminal_schema'
        assert loop.context.analysis_state.__dict__ == before

    _observe_original_m05_terminal(monkeypatch, observe)
    assert hashlib.sha256((SEALED/'M01-part-repair-actual.json').read_bytes()).hexdigest()==frozen


def test_retired_product_votes_and_unconfirmed_proposal_have_no_live_producer():
    import inspect
    from data_agent.agent.publication import live_review,service,audit,presentation_scope
    from data_agent.tools.registry import registry
    assert not hasattr(presentation_scope,'bind_response_projection')
    for owner in (live_review,service,audit):
        text=inspect.getsource(owner)
        assert 'projection_product' not in text and 'projection_request' not in text
    for name in ('start_analysis','continue_analysis'):
        assert 'response_projection' not in json.dumps(registry.get(name).to_llm_schema())


def test_original_1109_illegal_audit_aggregate_slots_are_not_translated_into_current_votes():
    from data_agent.agent.publication.live_review import scoped_request
    from tests.test_single_review_v8 import request
    from tests.support.audit_return import review_parts,bind
    member='provider-requests/0011-response.json'
    with ZipFile(SEALED/'run-originals.zip') as archive:raw=archive.read(member)
    manifest=json.loads((SEALED/'run-members.json').read_text('utf-8'))[member]
    assert hashlib.sha256(raw).hexdigest()==manifest['sha256'] and len(raw)==manifest['bytes']
    captured=json.loads(raw)
    assert isinstance(captured,dict)
    original=json.loads(captured['choices'][0]['message']['content'])
    frozen=deepcopy(original)
    assert {'text','request'} <= set(original['decisions'])
    q=scoped_request(request('说明当前证据边界。',curve=False,root=True))
    decisions,status=review_parts(q,lambda actual:bind(actual,deepcopy(original)))
    assert status!='reviewed' and decisions['root']['disposition']!='accept'
    assert original==frozen


@pytest.mark.parametrize('member,receipt_id',[
    ('sessions/05f5d3d03443/analysis_state.json','tr_0d53b73ece27'),
    ('sessions/5d1aac98dfd1/analysis_state.json','tr_316b13fe3b98'),
    ('sessions/f4d3df0dd73f/analysis_state.json','tr_243653d25385'),
    ('sessions/f4d3df0dd73f/analysis_state.json','tr_dd35d9088c81'),
])
def test_saved_proposal_receipt_keeps_exact_identity_without_live_admission(member,receipt_id,tmp_path):
    from data_agent.tools import analysis_flow  # register current live contracts
    from data_agent.agent.operation_contracts import operation_spec
    from data_agent.agent.publication.contracts import ContractError
    manifest=json.loads((SEALED/'run-members.json').read_text('utf-8'))[member]
    with ZipFile(SEALED/'run-originals.zip') as archive:raw=archive.read(member)
    assert hashlib.sha256(raw).hexdigest()==manifest['sha256'] and len(raw)==manifest['bytes']
    (tmp_path/'original-analysis-state.json').write_bytes(raw)
    receipt=next(r for r in json.loads(raw)['tool_receipts'] if r['id']==receipt_id)
    frozen=deepcopy(receipt)
    with pytest.raises(ContractError) as error:
        operation_spec(receipt['tool_name'],receipt['arguments'])
    assert error.value.code=='operation_arguments'
    invalid=deepcopy(receipt)
    invalid['arguments']['response_projection']['source_ref']=42
    with pytest.raises(ContractError):operation_spec(invalid['tool_name'],invalid['arguments'])
    invalid=deepcopy(receipt)
    invalid['arguments']['foreign_execution_grant']=True
    with pytest.raises(ContractError):operation_spec(invalid['tool_name'],invalid['arguments'])
    assert receipt==frozen
