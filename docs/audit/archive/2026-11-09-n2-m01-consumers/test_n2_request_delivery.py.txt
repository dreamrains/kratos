"""Request display and local settlement through the normal loop and saved AA.

Fixed authors establish host boundaries; natural semantic acceptance is separate.
"""
from copy import deepcopy
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_native_business_contracts import seed
from tests.support.publication_runtime import _NativeProductModel, published_refs


class DirectMain(_NativeProductModel):
    def __init__(self, tool, arguments, *, content=(), dataset='orders'):
        super().__init__('', dataset, tool, arguments, [], terminal_content=list(content),
                         product_filters=[], expected_result_available=True)
        self.live = []
        self.offered = []

    def chat(self, messages, system='', **kwargs):
        response = super().chat(messages, system=system, **kwargs)
        if any(call.name == 'submit_answer' for call in response.tool_calls):
            from data_agent.agent.context import get_current_context
            from data_agent.agent.publication.products import current_results
            state = get_current_context().analysis_state
            root = next(r for r in reversed(state.answer_requirements) if r.get('request_root'))
            self.live = current_results(state, current_request=root)
            self.offered = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])['product_slots']
            for call in response.tool_calls:
                call.arguments = {'content': deepcopy(self.terminal_content)}
        return response


class RemainingReview(_NativeProductModel):
    def __init__(self):
        super().__init__('', None, None, {}, [])
        self.wire = []

    def chat(self, messages, system='', **kwargs):
        from data_agent.agent.publication.live_review import INSTRUCTIONS
        from data_agent.llm.client import Response
        if system != INSTRUCTIONS:
            return super().chat(messages, system=system, **kwargs)
        q = json.loads(messages[-1]['content'])
        self.wire.append(q)
        decisions = {slot: ({'disposition': 'accept', 'relation': 'unresolved', 'limitations': [],
                             'reason': 'Independent fixed prose witness.'} if part['kind'] == 'hypothesis' else
                            {'disposition': 'accept', 'reason': 'Independent fixed prose witness.'})
                     for slot, part in q['parts'].items()}
        return Response(text=json.dumps({'command': 'submit_review', 'decisions': decisions}))


@pytest.mark.parametrize('position', ['before_products','after_products'])
def test_default_host_products_honor_the_authored_position(engine, position):
    from data_agent.agent.publication.runtime import read_answer
    loop, _ = engine
    seed(loop)
    note='这里解释已核统计的读取范围，不作因果推断。'
    main=DirectMain('describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']},
                    content=[{'position':position,'purpose':'interpretation','text':note}])
    reviewer=RemainingReview()
    loop.client,loop.auxiliary_llm_client=main,reviewer
    loop.run_turn_structured('报告orders记录数和amount合计，解释口径。')
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in answer['requirement_outcomes']),answer['issues']
    fact=answer['body'].index('记录数')
    assert (answer['body'].index(note)<fact) is (position=='before_products')
    assert '180' in answer['body'] and len(reviewer.wire)==1


def test_completed_request_does_not_resurrect_its_unselected_preview(engine):
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.agent.publication.products import current_results
    from data_agent.agent.trust_view import build_trust_view
    loop,_=engine
    seed(loop)
    main=DirectMain('describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']})
    main.actions.insert(0,('preview_data',{'name':'orders','n':12}))
    loop.client=loop.auxiliary_llm_client=main
    loop.run_turn_structured('报告orders记录数和amount合计。')
    state=loop.context.analysis_state
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert any('源表当前顺序前行预览' in g['rendered_content'] for g in main.live)
    assert current_results(state)==[]
    view=build_trust_view(state,session_id=loop.session_id)
    assert not view['workbench']['current_results']
    published=set(published_refs(answer,'claim'))
    assert published.issubset({c['id'] for c in view['workbench']['verified_conclusions']})
    assert read_answer(loop.session_id,state.accepted_answers[-1])==answer


@pytest.mark.parametrize('fault',['ambiguous','changed_source','outside_window','foreign_ids','aggregation'])
def test_host_chart_binding_never_guesses_ambiguous_changed_or_foreign_evidence(engine, tmp_path, monkeypatch, fault):
    import pandas as pd
    from data_agent.agent.context import get_current_context
    import data_agent.tools.visualization as visualization
    loop,cfg=engine
    frame=pd.DataFrame({'day':pd.to_datetime(['2026-09-01','2026-09-02']),'amount':[10,11]})
    if fault=='outside_window':
        frame['plot_day']=pd.to_datetime(['2026-09-01','2026-09-03'])
    loop.context.workspace.add('orders',frame)
    seed(loop)
    args={'name':'orders','date_col':'day','metrics':'amount',
          'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}
    observed={}
    if fault=='changed_source':
        original=visualization._host_comparison_chart_evidence
        def source_changed_at_producer(dataset,x_col,y_col,data):
            # Probe at the real producer, where the actual frame is admitted.
            # The source changes externally; its plotted values stay identical.
            assert len(original(dataset,x_col,y_col,data))==1
            ctx=get_current_context()
            changed=frame.copy();changed['source_revision_marker']='v2'
            from concurrent.futures import ThreadPoolExecutor
            from contextvars import Context
            before=ctx.workspace.get_data_identity('orders')
            # An external test actor changes the fixture; the executing tool
            # keeps its original protected scope and cannot broaden it.
            with ThreadPoolExecutor(max_workers=1) as external:
                external.submit(lambda:Context().run(lambda:ctx.workspace.add('orders',changed))).result()
            assert ctx.workspace.get_data_identity('orders')!=before
            declined=original(dataset,x_col,y_col,changed)
            assert declined==[]
            observed['changed_source_declined']=True
            return declined
        monkeypatch.setattr(visualization,'_host_comparison_chart_evidence',source_changed_at_producer)
    main=DirectMain('compare_periods',args)
    if fault=='ambiguous':main.actions.append(('compare_periods',dict(args)))
    chart={'data':'orders','chart_type':'bar','x_col':'day','y_col':'amount','purpose':'evidence','scale_mode':'raw'}
    if fault=='outside_window':chart['x_col']='plot_day'
    if fault=='foreign_ids':chart['evidence_ids']='foreign-product'
    if fault=='aggregation':
        chart['aggregation']='count'
        # This counter must reach the real chart producer without depending
        # on the optional external static renderer.
        import plotly.graph_objects as go
        def no_png(*args,**kwargs):raise RuntimeError('local static renderer unavailable')
        monkeypatch.setattr(go.Figure,'to_image',no_png)
    main.actions.append(('create_chart',chart))
    loop.client=loop.auxiliary_llm_client=main
    events=list(loop.stream_turn('比较orders两个原日窗口的amount，展示原值证据图。'))
    (tmp_path/'chart-guard-events.json').write_text(json.dumps(events,ensure_ascii=False,default=str),encoding='utf-8')
    rejected=[e for e in events if e['type'] in {'error','tool_issue'}]
    assert any(e.get('code')=='chart_validation' for e in rejected),rejected
    if fault=='changed_source':assert observed.get('changed_source_declined')
    assert not [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='create_chart']
    assert not list((cfg.sessions_resolved/loop.session_id/'charts').glob('*.html'))


@pytest.mark.parametrize('constant', [True, False])
def test_normal_diagnostic_review_receives_actual_spread_and_can_refute_prose(engine, constant):
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.llm.client import Response
    loop, _ = engine
    if constant:
        frame = loop.context.workspace.get('orders').copy()
        frame['amount'] = 15
        loop.context.workspace.add('orders', frame)
    seed(loop)
    class SpreadReview(RemainingReview):
        def chat(self, messages, system='', **kwargs):
            if system != INSTRUCTIONS:
                return super().chat(messages, system=system, **kwargs)
            q = json.loads(messages[-1]['content'])
            self.wire.append(q)
            std, = [c['value'] for c in q['claims'] if c['label']=='amount：std']
            assert (std == 0) is constant
            choices = {slot:{'disposition':'accept','reason':'Source spread checked.'}
                       for slot in q['parts']}
            if not constant:
                for choice in choices.values():
                    choice.update(disposition='fix', fixed_text='当前数值列存在变异，应保留观测分布。')
            return Response(text=json.dumps({'command':'submit_review','decisions':choices}))
    main = DirectMain('describe_dataset', {'name':'orders'}, content=[
        {'purpose':'interpretation','text':'amount列所有取值相同、无变异。'}])
    reviewer = SpreadReview()
    loop.client, loop.auxiliary_llm_client = main, reviewer
    loop.run_turn_structured('描述orders的amount分布并解释当前数据变异。')
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert len(reviewer.wire)==1 and answer['audit_status']=='reviewed', answer['issues']
    assert ('amount列所有取值相同、无变异。' in answer['body']) is constant
    if not constant:
        assert '当前数值列存在变异，应保留观测分布。' in answer['body']


@pytest.mark.parametrize('tool', ['read_file', 'list_files'])
def test_analysis_supporting_file_read_stays_out_of_primary_results_and_saved_reply(engine, tool):
    from data_agent.agent.publication.runtime import read_answer
    loop, cfg = engine
    cfg.project_resolved.mkdir(parents=True, exist_ok=True)
    original = b'{"internal_diagnostic_marker":"not_an_analysis_delivery","status":"ok"}'
    path = cfg.project_resolved/'internal-diagnostic.json'
    path.write_bytes(original)
    seed(loop)
    main = DirectMain('describe_dataset', {'name':'orders','record_count':True,'sum_columns':['amount']})
    main.actions.insert(0, (tool, {'path':path.name} if tool=='read_file' else {'pattern':'*.json'}))
    loop.client = loop.auxiliary_llm_client = main
    loop.run_turn_structured('分析orders并报告记录数和amount合计，保留来源。')
    state = loop.context.analysis_state
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    supporting = [c for c in answer['source_snapshot']['claims'] if c['target'].get('tool')==tool]
    assert supporting and any(r['tool_name']==tool for r in state.tool_receipts)
    assert not set(published_refs(answer,'claim')).intersection(c['id'] for c in supporting)
    assert not {r['ref'] for r in main.offered.values() if r['included_by_default']}.intersection(c['id'] for c in supporting)
    for body in [answer['body'], *[g['rendered_content'] for g in main.live]]:
        assert 'internal_diagnostic_marker' not in body and path.name not in body
    assert '180' in answer['body'] and path.read_bytes()==original


def test_actual_preview_workbench_shares_context_and_keeps_every_original_field(engine):
    loop, _ = engine
    seed(loop)
    main = DirectMain('preview_data', {'name':'orders', 'n':12})
    main.expected_result_available = False
    loop.client = loop.auxiliary_llm_client = main
    loop.run_turn_structured('分析orders，先预览原始记录；本轮不把预览作为完整分析结论。')
    preview, = [g for g in main.live if '源表当前顺序前行预览' in g['rendered_content']]
    body = preview['rendered_content']
    assert body.count('来源与口径：orders；') == 1
    assert body.count('仅源表当前顺序前行预览；不表示全表交付、随机样本或总体推断。') == 1
    for date in range(1,13):
        assert '2026-09-' + str(date).zfill(2) in body
    assert all(label.replace('_', '\\_') in body for label in ['amount','day','requested_rows','returned_rows','source_rows','preview_limit','row_order','first_rows','columns'])
    assert '| 12 |' in body and '| 50 |' in body


def test_normal_version_and_date_proofs_keep_current_part_evidence(engine):
    from data_agent.agent.publication.runtime import read_answer
    loop, _ = engine
    seed(loop)
    class LabelMain(DirectMain):
        def chat(self, messages, system='', **kwargs):
            response = super().chat(messages, system=system, **kwargs)
            for call in response.tool_calls:
                if call.name != 'submit_answer': continue
                view = json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                refs = view['answer_references']
                version = next(k for k,r in refs.items() if r['kind']=='identifier' and r.get('text','').startswith('dv_'))
                date = next(k for k,r in refs.items() if r['kind']=='date')
                value = next(k for k,r in refs.items() if r['kind']=='quantity' and r.get('path')==[])
                call.arguments = {'content':[{'purpose':'interpretation','runs':[
                    {'text':'当前来源版本 '},{'ref':version},{'text':'；观测日期标签 '},{'ref':date},
                    {'text':'；所引用原值 '},{'ref':value},{'text':'。这些只描述当前范围，不表示因果。'}]}]}
            return response
    main = LabelMain('compare_periods', {'name':'orders','date_col':'day','metrics':'amount',
        'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'})
    reviewer = RemainingReview()
    loop.client, loop.auxiliary_llm_client = main, reviewer
    result = loop.run_turn_structured('请比较当前一个来源在 2026-09-01 与 2026-09-02 的金额变化，并保留全部来源。正文逐来源给出两日金额、绝对变化、相对变化和记录数。')
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert answer['audit_status']=='reviewed' and not answer['issues'], (result,answer['issues'])
    assert len(reviewer.wire)==1
    assert len(reviewer.wire[0]['claims'])==len(answer['source_snapshot']['claims'])
    text, = [t for t in answer['render_trace'] if t['kind']=='text' and t['disposition']=='accepted']
    assert {b['kind'] for b in text['host_bindings']} == {'identifier','date','quantity'}


@pytest.mark.parametrize('kind', ['rows', 'sum', 'mixed'])
def test_original_closed_clause_is_host_settled_and_only_remainder_is_reviewed(engine, kind):
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    loop, cfg = engine
    seed(loop)
    text = '只报告当前orders记录数。' if kind != 'sum' else '只报告当前orders的amount合计。'
    content = []
    if kind == 'mixed':
        text += '解释比较前应固定什么口径。'
        content = [{'purpose': 'interpretation', 'text': '比较前应固定来源、字段与统计口径。'}]
    main = DirectMain('describe_dataset', {'name':'orders', 'record_count':True, 'sum_columns':['amount']}, content=content)
    reviewer = RemainingReview()
    loop.client, loop.auxiliary_llm_client = main, reviewer
    result = loop.run_turn_structured(text)
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert all(row['status'] == 'answered' for row in answer['requirement_outcomes']), (result, answer['issues'])
    assert len(reviewer.wire) == (1 if kind == 'mixed' else 0)
    assert answer['audit_status'] == ('reviewed' if kind == 'mixed' else 'not_applicable')
    refs = published_refs(answer, 'claim')
    assert len(refs) == 1
    claim, = [c for c in answer['source_snapshot']['claims'] if c['id'] in refs]
    assert claim['value'] == (180 if kind == 'sum' else 12)
    assert claim['target']['statistic'] == ('sum' if kind == 'sum' else 'rows')
    trace, = [t for t in answer['render_trace'] if t['kind'] == 'request']
    assert trace['host_obligation_checks'][0]['support_refs'] == refs
    assert trace['semantic_reviewed'] is (kind == 'mixed')
    if kind == 'mixed':
        q, = reviewer.wire
        assert 'requests' not in q
        assert list(q['duties'].values()) == [
            '解释比较前应固定什么口径。']
    from data_agent.agent.publication.renderer import claim_text
    extra, = [c for c in answer['source_snapshot']['claims']
              if c['target'].get('statistic') == ('rows' if kind == 'sum' else 'sum')]
    assert extra['value'] == (12 if kind == 'sum' else 180)
    # Workbench may group scalars in a table; scope/limitations need not be
    # repeated after every cell. The unrequested fact remains inspectable there.
    from data_agent.agent.publication.renderer import _shown_claim_value
    extra_cell = '| ' + extra['label'] + ' | ' + _shown_claim_value(extra, for_table=True) + ' |'
    assert main.live and all(extra_cell not in group.get('reply_content', '') for group in main.live)
    assert any(extra_cell in group['rendered_content'] for group in main.live)
    assert {r['ref'] for r in main.offered.values() if r['included_by_default']} == set(refs)
    saved = load_session(loop.session_id)
    message = next(m for m in saved['messages'] if m.get('answer_id') == answer['answer_id'])
    assert message['content'] == answer['body']
    exported = export_assistant_reply(loop.session_id, format='markdown', reply_id=message['reply_id'],
                                      title='Bounded original delivery', include_charts=False)
    assert not exported.get('error'), exported
    assert read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1]) == answer


def test_missing_required_quantity_and_empty_draft_cannot_claim_mechanical_completion(engine):
    from data_agent.agent.publication.runtime import read_answer
    loop, _ = engine
    seed(loop)
    main = DirectMain('describe_dataset', {'name':'orders', 'record_count':True, 'sum_columns':[]})
    # Existing independent author reports the missing original result.
    reviewer = _NativeProductModel('', None, None, {}, [], expected_root_kind='result',
                                  expected_root_outcome='missing', expected_result_available=False)
    loop.client, loop.auxiliary_llm_client = main, reviewer
    loop.run_turn_structured('报告orders记录数和amount合计。')
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert not reviewer.audit_requests
    assert all(r['status'] != 'answered' for r in answer['requirement_outcomes'])
    assert any(t['kind'] == 'claim' and t['disposition'] == 'accepted' for t in answer['render_trace'])
    assert not any(t.get('host_obligation_checks') for t in answer['render_trace'])


def test_limited_metric_quantity_pairs_do_not_publish_the_cross_product(engine):
    from data_agent.agent.publication.runtime import read_answer
    loop, _ = engine
    data = loop.context.workspace.get('orders').copy()
    data['cost'] = range(1, len(data)+1)
    loop.context.workspace.add('orders', data)
    seed(loop)
    main = DirectMain('describe_dataset', {'name':'orders','record_count':True,
                                          'sum_columns':['amount','cost']})
    loop.client = loop.auxiliary_llm_client = main
    loop.run_turn_structured('只报告orders的amount合计和cost均值。')
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert answer['audit_status']=='not_applicable'
    refs = set(published_refs(answer, 'claim'))
    actual = {(c['target'].get('metric'), c['target'].get('statistic'), c['value'])
              for c in answer['source_snapshot']['claims'] if c['id'] in refs}
    assert actual == {('amount','sum',180), ('cost','mean',6.5)}


@pytest.mark.parametrize('limited', [False, True])
def test_original_m01_windows_and_difference_only_share_live_and_saved_selection(engine, limited):
    import pandas as pd
    from pathlib import Path
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.agent.publication.renderer import claim_text
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    loop, _ = engine
    data = pd.read_csv('tests/fixtures/s5rf02-m01/M01-action.csv', parse_dates=['date'])
    loop.context.workspace.add('M01-action', data)
    from data_agent.tools.data_io import _record_trust_workflow
    loop.context.workspace.save_meta(loop.session_id)
    _record_trust_workflow(session_id=loop.session_id, state=loop.context.analysis_state, dataset='M01-action',
        df=data, applied=[], needs_confirm=[], quality={}, interpretation_data={}, detail_path='')
    prompt = json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))[
        'scenario_inputs']['M01']['prompts'][3]
    if limited:
        prompt = '比较M01-action两个原窗口的amount，只报告差值，不展示其他统计。'
    main = DirectMain('compare_periods', {'name':'M01-action','date_col':'date',
        'metrics':'amount' if limited else 'amount,campaign_cost,net_contribution,orders',
        'period_a':'2026-09-07~2026-09-13','period_b':'2026-09-14~2026-09-20'}, dataset='M01-action')
    main.expected_result_available = False  # Deliberately no authored advice/coverage.
    loop.client = loop.auxiliary_llm_client = main
    loop.run_turn_structured(prompt)
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    claims = answer['source_snapshot']['claims']
    selected = set(published_refs(answer, 'claim'))
    quantities = {r['id']:r['quantity'] for r in catalogue(claims)}
    assert selected
    assert {r['ref'] for r in main.offered.values() if r['included_by_default']} == selected
    live = '\n'.join(g.get('reply_content', '') for g in main.live)
    workbench = '\n'.join(g['rendered_content'] for g in main.live)
    for claim in claims:
        rendered = claim_text(claim, context=claims).split('\n\n', 1)[0]
        if claim['id'] in selected:
            traces = [t for t in answer['render_trace'] if t['kind'] == 'claim' and t['ref'] == claim['id']
                      and t['disposition'] == 'accepted']
            assert len(traces) == 1 and traces[0]['rendered_text']
            assert answer['body'][traces[0]['start']:traces[0]['end']] == traces[0]['rendered_text']
            if not isinstance(claim['value'], (dict, list)):
                assert str(claim['value']) in live
        if limited and quantities[claim['id']] != 'difference' and not isinstance(claim['value'], (dict, list)):
            assert rendered not in live and rendered not in answer['body']
            assert str(claim['value']) in workbench
    if limited:
        assert len(selected) == 1 and {quantities[c] for c in selected} == {'difference'}
        assert next(c['value'] for c in claims if c['id'] in selected) == 70
    else:
        values = [c['value'] for c in claims if c['id'] in selected]
        assert all(value in values for value in [700,770,140,175,560,595,70,77])
        assert '2026-09-07' in live and '2026-09-20' in live
        for metric, a, b in [('amount',700,770),('campaign_cost',140,175),
                             ('net_contribution',560,595),('orders',70,77)]:
            escaped = metric.replace('_', '\\_')
            section = answer['body'].split(escaped + '（求和）', 1)[1].split('来源与口径', 1)[0]
            assert f'| {a}.0 | {b}.0 | {float(b-a)} |' in section
        # No authored advice is supplied: products cannot prove the user's AND rule.
        assert all(r['status'] != 'answered' for r in answer['requirement_outcomes'])
    saved = load_session(loop.session_id)
    message = next(m for m in saved['messages'] if m.get('answer_id') == answer['answer_id'])
    assert message['content'] == answer['body']
    exported = export_assistant_reply(loop.session_id, format='markdown', reply_id=message['reply_id'],
                                      title='Original window products', include_charts=False)
    assert not exported.get('error'), exported


@pytest.mark.parametrize('scope',['named','all','negated_all'])
def test_explicit_quantity_in_broad_analysis_does_not_auto_select_extra_statistics(engine,scope):
    """A broad verb preserves the named result; only explicit all selects extras."""
    from data_agent.agent.publication.runtime import read_answer
    loop,_=engine;seed(loop)
    text='请分析当前orders记录数。'
    if scope=='all':text+='请报告全部结果。'
    if scope=='negated_all':text+='不要全部结果。'
    main=DirectMain('describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']})
    loop.client=loop.auxiliary_llm_client=main
    result=loop.run_turn_structured(text)
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    refs=set(published_refs(answer,'claim'))
    claims={c['id']:c for c in answer['source_snapshot']['claims']}
    rows,=[c for c in claims.values() if c['target'].get('statistic')=='rows']
    total,=[c for c in claims.values() if c['target'].get('metric')=='amount' and c['target'].get('statistic')=='sum']
    mean,=[c for c in claims.values() if c['target'].get('metric')=='amount' and c['target'].get('statistic')=='mean']
    assert (rows['value'],total['value'],mean['value'])==(12,180,15)
    assert rows['id'] in refs
    assert (total['id'] in refs)==(scope=='all'),result
    assert (mean['id'] in refs)==(scope=='all'),result
    if scope!='all':assert refs=={rows['id']}
    assert {row['ref'] for row in main.offered.values() if row['included_by_default']}==refs
