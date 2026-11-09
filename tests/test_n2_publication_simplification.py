"""Approved identity handoff through actual tools and durable publication.

Fixed main/review authors are local contract witnesses, never natural sign-off.
The sealed 1109 inputs and independent numerical oracles remain separate.
"""
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import time
from zipfile import ZipFile

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import _NativeProductModel, published_refs
from tests.test_n2_request_delivery import RemainingReview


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


class ReceiptAuthor(_NativeProductModel):
    """Select only identities in the actual public request, without state access."""
    def __init__(self, actions, choose, content=()):
        super().__init__('', None, None, None, [], actions, terminal_content=list(content),
                         product_filters=[], batch_actions=True)
        self.bind_new_business = False
        self.choose = choose
        self.views, self.submissions, self.errors = [], [], []

    def chat(self, messages, system='', tools=None, **kwargs):
        try:
            response = super().chat(messages, system=system, tools=tools, **kwargs)
            if '</accepted_answer_contract>\n' in system:
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                self.views.append(deepcopy(view))
                for call in response.tool_calls:
                    if call.name == 'submit_answer':
                        call.arguments['products'] = [slot for slot, row in view['product_slots'].items()
                                                      if self.choose(row)]
                        self.submissions.append(deepcopy(call.arguments))
            return response
        except Exception as exc:
            self.errors.append(repr(exc))
            raise


def comparison(row):
    return (row['kind'] == 'claim' and row.get('target', {}).get('tool') == 'compare_periods'
            and row['target'].get('business_product', {}).get('parameters', {}).get('comparison_output') == 'comparison')


def curve(row):
    product = row.get('target', {}).get('business_product', {})
    return (row['kind'] == 'claim' and row.get('target', {}).get('tool') == 'curve_fitting'
            and (product.get('kind') in {'series', 'fit', 'scenario'}
                 or product.get('parameters', {}).get('curve_output') == 'sensitivity'))


def run_original(engine, tmp_path, scenario, *, omit_points=False, unavailable=False):
    from tests.test_shared_contract_normal_chains import _app, _events, _answer, _cold_refresh_export
    _, cfg = engine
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
        actions = [('start_analysis', {'datasets': names}), ('curve_fitting', {
            'name': names[0], 'x_col': 'day', 'y_col': 'retention',
            'scenario_points': [30], 'value_scale': 'unknown'})]
        choose = lambda row: curve(row) and (not omit_points or row['target']['business_product']['kind'] != 'series')
        content = [{'purpose': 'limitation', 'text': '未来真实留存未知；各族仅为拟合情景，'
                    '未做留出验证、回测或外部验证，不能当作已验证预测。原始尺度与单位未知。'}]
        prompt = matrix['prompts'][0]
    else:
        actions = [('start_analysis', {'datasets': names})]
        actions += [('compare_periods', {'name': n, 'date_col': 'date', 'metrics': ['amount'],
            'period_a': '2026-09-01~2026-09-01', 'period_b': '2026-09-02~2026-09-02'}) for n in names]
        actions += [('create_chart', {'data': n, 'chart_type': 'line', 'x_col': 'date', 'y_col': 'amount',
                     'purpose': 'evidence', 'scale_mode': 'raw', 'title': n}) for n in names]
        choose = lambda row: comparison(row) or row['kind'] == 'artifact'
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
            if not omit_points or system != INSTRUCTIONS:
                return super().chat(messages, system=system, **kwargs)
            view = json.loads(messages[-1]['content'])
            self.wire.append(view)
            # Independent oracle: real points may remain available as context,
            # but the actually selected products must contain the seven rows.
            by_id = {row['id']: row for row in view['claims']}
            delivered = [by_id[p['source']]['value'] for p in view['products'].values()
                         if p['kind'] == 'claim']
            points = [{'x': x, 'y': y} for x, y in zip(range(1,8), [.55,.42,.31,.24,.18,.13,.1])]
            assert not any(isinstance(value,list) and len(value)==7
                           and all(all(row.get(k)==v for k,v in p.items()) for row,p in zip(value,points))
                           for value in delivered)
            decisions = {slot:{'disposition':'gap' if part['kind']=='request' else 'accept',
                'reason':'原七点没有进入拟发布产品；背景目录不能代替交付。' if part['kind']=='request' else '边界说明保留。'}
                for slot,part in view['parts'].items()}
            return Response(text=json.dumps({'command':'submit_review','decisions':decisions},ensure_ascii=False))
    main, reviewer = ReceiptAuthor(actions, choose, content), Review()
    app, manager = _app(main, reviewer)
    sid = 'simplification_'+scenario.lower()
    started = time.monotonic()
    samples = []
    with app.test_client() as http:
        tickets = {}
        for name in names:
            raw = sealed_file(name+'.csv')
            upload = http.post('/api/upload', data={'file': (io.BytesIO(raw), name+'.csv')},
                               content_type='multipart/form-data')
            assert upload.status_code == 200
            tickets[name] = upload.get_json()
        main.tickets = tickets
        dispatched = time.monotonic()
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
        assert not main.errors, main.errors
        loop, saved, answer = _answer(http, manager, sid, events, audit_status='unavailable' if unavailable else 'reviewed')
    elapsed = time.monotonic()-started
    assert len(main.submissions) == len(reviewer.wire) == 1
    assert main.submissions[0]['products']
    assert not any(row['included_by_default'] for row in main.views[-1]['product_slots'].values())
    assert [p['text'] for p in reviewer.wire[0]['parts'].values() if p['kind'] == 'request'] == [prompt]
    assert not any(p.get('request') for p in reviewer.wire[0]['parts'].values())
    assert all('basis_refs' not in c and 'target' not in c for c in reviewer.wire[0]['claims'])
    assert all(p.get('rendered_text') for p in reviewer.wire[0]['products'].values() if p['kind']=='claim')
    assert all(outcome['status'] == 'answered' for outcome in answer['requirement_outcomes']) is (not omit_points and not unavailable)
    cold = _cold_refresh_export(cfg, sid, saved, answer)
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
        'review_measurements':reviewer.measurements,
        'answer': answer, 'export': cold['export'], 'elapsed_seconds': elapsed,
        'provider_calls': 0, 'provider_usage': None, 'natural_semantics': 'unassessed',
        'first_useful_seconds':first_useful,'formal_http_seconds':formal,
        'timing_scope':'HTTP observed actual reply_content with independent required markers; fixed authors, no Provider timing',
        'sse_samples':samples}, ensure_ascii=False, default=str), encoding='utf-8')
    return loop, saved, answer, main, reviewer


@pytest.mark.parametrize('scenario', ['M01', 'M02', 'M03'])
def test_original_products_reach_same_formal_object_and_cold_export(engine, tmp_path, monkeypatch, scenario):
    from plotly.graph_objects import Figure
    def png_unavailable(*args, **kwargs):
        raise OSError('Optional PNG unavailable; actual HTML remains required.')
    monkeypatch.setattr(Figure, 'to_image', png_unavailable)
    loop, saved, answer, main, review = run_original(engine, tmp_path, scenario)
    selected = set(published_refs(answer, 'claim'))
    claims = [c for c in answer['source_snapshot']['claims'] if c['id'] in selected]
    assert all(answer['body'][t['start']:t['end']] == t['rendered_text'] for t in answer['render_trace']
               if t['disposition'] == 'accepted' and t.get('rendered_text'))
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
        products = {tuple(c['basis_refs'][0]['result_path']): c for c in claims}
        points = products[('points',)]
        assert [(p['x'], p['y']) for p in points['value']] == list(zip(range(1, 8), [.55,.42,.31,.24,.18,.13,.1]))
        fits = products[('fits',)]['value']
        assert {f['family'] for f in fits} == {'exponential', 'power', 'logarithmic'}
        assert all(f['parameters'] and isinstance(f['r_squared'], float) for f in fits)
        assert len(products[('scenarios',)]['value']) == 3
        assert '实际观测' in answer['body'] and '0.1' in answer['body'] and points['unit'] is None
        assert '未做留出验证、回测或外部验证' in answer['body']
    else:
        from data_agent.agent.publication.presentation_scope import complete_comparison_metrics
        assert len(claims) == len(answer['artifact_refs']) == 6
        for number in range(1, 7):
            claim, = [c for c in claims if c['scope']['dataset'] == 'M03-source-'+str(number)]
            metric = complete_comparison_metrics(claim, answer['source_snapshot']['claims'])['amount']
            assert [metric[k] for k in ('period_a', 'period_b', 'diff', 'change_pct')] == [10*number,11*number,number,10]
            assert [metric['observation'][k]['source_rows'] for k in ('period_a', 'period_b')] == [1, 1]
        for artifact in answer['artifact_refs']:
            raw = (engine[1].sessions_resolved/loop.session_id/artifact['path']).read_bytes()
            assert artifact['sha256'] == 'sha256:'+hashlib.sha256(raw).hexdigest()
            assert artifact['target']['parameters']['purpose'] == 'evidence'
        # The original same-session short continuation consumes the same AA;
        # no raw data call is offered before the explicit business transition.
        from tests.test_n2_current_evidence import ContinueMain
        from data_agent.agent.publication.runtime import read_answer
        from data_agent.session.history import load_session
        reference = deepcopy(loop.context.analysis_state.accepted_answers[-1])
        prior = deepcopy(loop.context.analysis_state.tool_receipts)
        follow = ContinueMain()
        follow.terminal_content = []
        loop.client = loop.auxiliary_llm_client = follow
        loop.run_turn_structured('好的，继续。')
        assert follow.calls == ['continue_analysis'] and not follow.audit_requests
        assert loop.context.analysis_state.tool_receipts[:len(prior)] == prior
        assert [r['tool_name'] for r in loop.context.analysis_state.tool_receipts[len(prior):]] == ['continue_analysis']
        assert read_answer(loop.session_id, reference) == answer
        before = len(loop.messages)
        loop.messages[:] = loop.compact_context(loop.messages, loop._compact_state, token_threshold=0)
        assert loop._compact_state.has_compacted and len(loop.messages) < before
        loop._last_jsonl_idx = len(loop.messages)
        loop._auto_save()
        message, = [m for m in load_session(loop.session_id)['messages'] if m.get('answer_id') == answer['answer_id']]
        from tests.test_shared_contract_normal_chains import _cold_refresh_export
        assert _cold_refresh_export(engine[1],loop.session_id,message,answer)['export']['status'] == 'exported'


def test_unselected_seven_points_remain_a_named_gap_despite_available_receipts(engine, tmp_path):
    _, _, answer, _, _ = run_original(engine,tmp_path,'M02',omit_points=True)
    selected = set(published_refs(answer,'claim'))
    points, = [c for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['result_path'] == ['points']]
    assert points['id'] not in selected
    assert [(p['x'],p['y']) for p in points['value']] == list(zip(range(1,8),[.55,.42,.31,.24,.18,.13,.1]))
    assert all('原七点没有进入拟发布产品' in r['reason'] for r in answer['requirement_outcomes'])


@pytest.mark.parametrize('scenario', ['M01','M02','M03'])
def test_unavailable_single_review_retains_only_chosen_products_with_visible_gap(engine,tmp_path,monkeypatch,scenario):
    from plotly.graph_objects import Figure
    def no_png(*args,**kwargs):raise OSError('Optional PNG only.')
    monkeypatch.setattr(Figure,'to_image',no_png)
    _,_,answer,main,review = run_original(engine,tmp_path,scenario,unavailable=True)
    assert len(review.wire) == len(review.measurements) == 1
    assert answer['audit_status'] == 'unavailable' and published_refs(answer,'claim')
    assert not [t for t in answer['render_trace'] if t['kind']=='text' and t['disposition']=='accepted']
    assert '本轮发布前语义审核不可用' in answer['body']
    assert '待审开放文字未发布' in answer['body']
    assert all(r['status']=='partial' for r in answer['requirement_outcomes'])
    if scenario == 'M03': assert len(answer['artifact_refs']) == 6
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
            assert feedback['repair']['return_contract'] == definition['parameters']
            assert feedback['repair']['available_products']
            paths = [err['path'] for p in feedback['repair']['parts'] for err in p['errors']]
            assert ['content', 1, 'runs'] in paths and ['content', 1, 'foreign'] in paths
            replacement = {'purpose': 'limitation', 'text': repaired}
            if outcome == 'illegal': replacement = {'purpose': 'limitation', 'runs': {}}
            return Response(tool_calls=[ToolCall('repair', 'submit_answer', {
                'repair_of': definition['parameters']['properties']['repair_of']['const'],
                'replacements': [{'part_id': 'content:0' if outcome == 'change_good' else 'content:1',
                                  'content': replacement}]})])
    main = Main([('start_analysis', {'datasets':['orders']}), ('describe_dataset', {'name':'orders','record_count':True})],
        lambda row: row.get('target', {}).get('statistic') == 'rows',
        [{'purpose':'interpretation','text':good}, {'purpose':'limitation','runs':{},'foreign':True}])
    reviewer = RemainingReview()
    loop.client, loop.auxiliary_llm_client = main, reviewer
    loop.run_turn_structured('报告orders记录数并说明解释和限制。')
    answer = loop._accepted_answer
    assert answer and len(main.repairs) == len(reviewer.wire) == 1
    assert good in answer['body'] and (repaired in answer['body']) is (outcome == 'fixed')
    assert any(c['value'] == 12 for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim'))
    assert _read_meta_file(_session_dir(loop.session_id))['terminal_recovery']['used'] is True
    trace = answer['submission_trace']
    assert bool(trace['recovery_failure']) is (outcome != 'fixed')
    if outcome != 'fixed': assert any(r['status'] != 'answered' for r in answer['requirement_outcomes'])
    else: assert all(r['status']=='answered' for r in answer['requirement_outcomes'])
    (tmp_path/'b-receipt.json').write_text(json.dumps({'feedback':main.repairs,'answer':answer},ensure_ascii=False),encoding='utf-8')


def test_current_phase_offers_no_raw_contract_but_retains_explicit_resume(engine):
    from data_agent.agent.execution_scope import tools_for_scope, WorkspaceScopeSnapshot
    from data_agent.tools.registry import registry
    from data_agent.tools import analysis_flow, eda, sandbox
    names = ['describe_dataset', 'preview_data', 'compare_periods', 'continue_analysis', 'run_python']
    tools = [registry.get(n).to_llm_schema() for n in names]
    projected = tools_for_scope(tools, WorkspaceScopeSnapshot(phase='synthesis'), registry)
    assert {d['name'] for d in projected} == {'continue_analysis', 'run_python'}
    assert next(d for d in projected if d['name']=='run_python')['parameters']['properties']['inputs']['maxItems'] == 0
    assert tools_for_scope(tools, WorkspaceScopeSnapshot(phase='execution'), registry) == tools
    for name in ('start_analysis', 'continue_analysis'):
        definition = registry.get(name)
        assert 'response_projection' not in definition.argument_schema()['properties']
        assert definition.argument_errors({'datasets':['orders'], 'response_projection':{}} if name=='start_analysis'
                                          else {'response_projection':{}})


def test_saved_unconfirmed_description_has_no_candidate_or_default_authority(engine):
    from tests.test_s5_typed_terminal import _computed
    from data_agent.agent.publication.runtime import snapshot_for_turn
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import presentation_products
    loop, _ = engine
    _computed(loop)
    snapshot = snapshot_for_turn(loop).as_dict()
    root, = [r for r in snapshot['requirements'] if r.get('request_root')]
    rows = catalogue(snapshot['claims'],snapshot['artifacts'],state=loop.context.analysis_state)
    receipts = loop.context.analysis_state.tool_receipts
    before = presentation_products(root,rows,receipts)
    old = deepcopy(root)
    old['response_projection'] = {'proposal':{'source_ref':'historical','results':[{
        'kind':'table','scope':{'datasets':['foreign'],'quantity':'ratio',
                              'parameters':{'period_a':'wrong-window'}}}]}}
    after = presentation_products(old,rows,receipts)
    assert before == after and before[0] and not before[1]
    assert {c['id'] for c in snapshot['claims'] if c['target'].get('statistic') in {'rows','sum'}} <= set(after[0])


def test_only_difference_and_negated_total_do_not_select_other_eligible_products(engine):
    import pandas as pd
    from data_agent.tools.data_io import _record_trust_workflow
    loop, _ = engine
    data = pd.read_csv(io.BytesIO(sealed_file('M01-action.csv')),parse_dates=['date'])
    loop.context.workspace.add('M01-action',data)
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='M01-action',
        df=data,applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    main = ReceiptAuthor([('start_analysis',{'datasets':['M01-action']}),('compare_periods',{
        'name':'M01-action','date_col':'date','metrics':['amount'],
        'period_a':'2026-09-07~2026-09-13','period_b':'2026-09-14~2026-09-20'})],
        lambda row: row.get('target',{}).get('business_product',{}).get('quantity')=='difference')
    loop.client,loop.auxiliary_llm_client = main,RemainingReview()
    loop.run_turn_structured('比较M01-action两个原窗口的amount，只报告差值，不展示合计或其他统计；不要作因果结论。')
    answer = loop._accepted_answer
    selected = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim')]
    assert len(selected) == 1 and selected[0]['value'] == 70
    assert selected[0]['target']['business_product']['quantity'] == 'difference'
    assert all(r['status']=='answered' for r in answer['requirement_outcomes'])
    assert not any(p['included_by_default'] for p in main.views[-1]['product_slots'].values())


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
                    product, = [p for p in view['product_slots'].values() if p.get('target',{}).get('statistic')=='rows']
                    ref, = [key for key,row in view['answer_references'].items()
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
    loop.run_turn_structured('报告orders记录数并解释当前范围。')
    answer=loop._accepted_answer
    assert answer and answer['audit_status']=='unavailable' and len(review.wire)==1
    assert any(c['value']==12 for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim'))
    assert '其业务含义仍应' not in answer['body'] and '方法与结果解释未核' in answer['body']
    assert all(r['status']=='partial' for r in answer['requirement_outcomes'])
