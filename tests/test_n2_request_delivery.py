from tests.support.component_drafts import model_product_slots
from tests.support.publication_inputs import persist_original_data
"""Request display and local settlement through the normal loop and saved AA.

Fixed authors establish host boundaries; natural semantic acceptance is separate.
"""
from tests.support.publication_runtime import declare_review_original
from tests.support.publication_runtime import expand_answer_references as _current_answer_references
from copy import deepcopy
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_native_business_contracts import seed
from tests.support.publication_runtime import _NativeProductModel, published_refs


class DirectMain(_NativeProductModel):

    def __init__(self, tool, arguments, *, content=(), dataset='orders', authorization_permissions='none'):
        super().__init__('', dataset, tool, arguments, [], terminal_content=list(content), product_filters=[], expected_result_available=True, authorization_permissions=authorization_permissions)
        self.live = []
        self.offered = []

    def chat(self, messages, system='', **kwargs):
        response = super().chat(messages, system=system, **kwargs)
        if any((call.name == 'submit_answer' for call in response.tool_calls)):
            from data_agent.agent.context import get_current_context
            state = get_current_context().analysis_state
            root = next((r for r in reversed(state.answer_requirements) if r.get('request_root')))
            self.live = current_request_products(_product_context(), root)
            self.offered = model_product_slots(json.loads(system.split('</accepted_answer_contract>\n', 1)[1]))
            for call in response.tool_calls:
                call.arguments = {'content': deepcopy(self.terminal_content)}
        return response


class RemainingReview(_NativeProductModel):
    def __init__(self, originals=(), texts=(), hypotheses=(), proposals=(), *, authorization_permissions='none'):
        super().__init__('', None, None, {}, [], review_proposals=proposals, authorization_permissions=authorization_permissions)
        self.review_originals.update(originals)
        self.review_texts.update(texts)
        self.review_hypotheses.update(hypotheses)
        self.wire = []

    def chat(self, messages, system='', **kwargs):
        from data_agent.agent.publication.live_review import INSTRUCTIONS
        from data_agent.llm.client import Response
        if system != INSTRUCTIONS:
            return super().chat(messages, system=system, **kwargs)
        q = json.loads(messages[-1]['content'])
        self.wire.append(q)
        return self.review_live(q)



@pytest.mark.parametrize('position', ['before_products','after_products'])
def test_default_host_products_honor_the_authored_position(engine, position):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    seed(loop)
    note='这里解释已核统计的读取范围，不作因果推断。'
    main=DirectMain('describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']},
                    content=[{'position':position,'purpose':'interpretation','text':note}], authorization_permissions='all')
    main.specs=[{'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}},{'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}]
    main.actions.insert(0,('start_analysis',{'datasets':['orders']}))
    reviewer=RemainingReview(authorization_permissions='all')
    loop.client,loop.auxiliary_llm_client=main,reviewer
    reviewer.review_originals.add('报告orders记录数和amount合计，解释口径。')
    reviewer.review_texts.update([note])
    declare_review_original(loop,original='报告orders记录数和amount合计，解释口径。',proposals=main.specs)
    loop.run_turn_structured('报告orders记录数和amount合计，解释口径。')
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in answer['requirement_outcomes']),answer['issues']
    fact=answer['body'].index('记录数')
    assert (answer['body'].index(note)<fact) is (position=='before_products')
    assert '180' in answer['body'] and len(reviewer.wire)==1


def test_completed_request_does_not_resurrect_its_unpermitted_preview(engine, tmp_path):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.products import current_request_products
    from data_agent.agent.publication.answer_source import build_view
    loop,_=engine
    seed(loop)
    main=DirectMain('describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']}, authorization_permissions='all')
    main.authorization_permissions=('start_analysis','describe_dataset')
    main.actions.insert(0,('preview_data',{'name':'orders','n':12}))
    main.specs=[{'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}},{'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}]
    main.actions.insert(0,('start_analysis',{'datasets':['orders']}))
    loop.client=loop.auxiliary_llm_client=main
    declare_review_original(loop,original='报告orders记录数和amount合计。',proposals=main.specs)
    result=loop.run_turn_structured('报告orders记录数和amount合计。')
    state=loop.context.analysis_state
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    (tmp_path/'preview-events.json').write_text(json.dumps({'calls':main.calls,
        'authorizations':main.authorization_requests,'messages':loop.messages,
        'receipts':state.tool_receipts,'live':main.live},ensure_ascii=False),encoding='utf-8')
    previews = [r for r in state.tool_receipts if r['tool_name']=='preview_data']
    assert previews == []
    preview_error, = [json.JSONDecoder().raw_decode(m['content'])[0]
        for m in loop.messages if m.get('role')=='tool' and m.get('name')=='preview_data']
    assert preview_error['code']=='execution_not_authorized'
    assert len(main.authorization_requests)==1
    from data_agent.agent.request_context import current_request_root
    assert current_request_products(loop.context,current_request_root(state,loop.messages))==[]
    view,_=build_view(answer,'turn')
    published=set(published_refs(answer,'claim'))
    assert published.issubset({c['id'] for c in view['claims']})
    assert read_answer(loop.session_id,state.accepted_answers[-1])==answer


@pytest.mark.parametrize('fault',['ambiguous','changed_source','outside_window','foreign_ids','aggregation'])
def test_host_chart_binding_never_guesses_ambiguous_changed_or_foreign_evidence(engine, tmp_path, monkeypatch, fault):
    import pandas as pd
    from data_agent.agent.context import get_current_context
    import data_agent.tools.visualization as visualization
    loop,cfg=engine
    frame=pd.DataFrame({'day':pd.to_datetime(['2026-09-01','2026-09-02']),'amount':[10,11]})
    if fault=='ambiguous':
        frame['control'] = [1, 2]
    if fault=='outside_window':
        frame['plot_day']=pd.to_datetime(['2026-09-01','2026-09-03'])
    persist_original_data(loop,'orders',frame)
    seed(loop)
    args={'name':'orders','date_col':'day','metrics':'amount',
          'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}
    observed={}
    if fault=='changed_source':
        original=visualization._chart_evidence
        def source_changed_at_producer(evidence_ids,dataset,result_binding):
            # The actual explicit evidence binder is reached with a valid proof.
            products,unresolved,unbound=original(evidence_ids,dataset,result_binding)
            assert len(products)==1 and not unresolved and not unbound
            ctx=get_current_context()
            changed=frame.copy();changed['source_revision_marker']='v2'
            from tests.support.source_units import external_source_write
            from tests.support.publication_inputs import read_original_frame
            before=ctx.workspace.get_data_identity('orders')
            external_source_write(loop,'orders',changed)
            persisted=read_original_frame(loop,'orders')
            pd.testing.assert_frame_equal(persisted,changed)
            assert not ctx.workspace._receipt_identity_matches('orders',before)
            pd.testing.assert_frame_equal(persisted[['day','amount']],frame)
            proof=original(evidence_ids,dataset,result_binding)
            assert proof==({},[],evidence_ids), 'The chart proof accepted the previous durable source version.'
            observed['changed_source_declined']=True
            return proof
        monkeypatch.setattr(visualization,'_chart_evidence',source_changed_at_producer)
    class ChartMain(DirectMain):
        def chat(self,messages,system='',**kwargs):
            response=super().chat(messages,system=system,**kwargs)
            if fault=='changed_source' and any(call.name=='create_chart' for call in response.tool_calls):
                from tests.support.publication_runtime import public_product_slots
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                for call in response.tool_calls:
                    if call.name=='create_chart':
                        slot,=public_product_slots(view,[{'kind':'claim','tool':'compare_periods','metric':'amount','quantity':'difference'}])
                        call.arguments['evidence_ids']=model_product_slots(view)[slot]['ref']
            return response
    main=ChartMain('compare_periods',args, authorization_permissions='all')
    main.batch_actions = True
    main.coalesce_tools = {'start_analysis', 'compare_periods'}
    main.actions.insert(0, ('start_analysis', {'datasets':['orders']}))
    if fault=='ambiguous':
        main.actions.append(('compare_periods',dict(args, metrics=['amount','control'])))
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
    declare_review_original(loop,original='比较orders两个原日窗口的amount，展示原值证据图。')
    events=list(loop.stream_turn('比较orders两个原日窗口的amount，展示原值证据图。'))
    (tmp_path/'chart-guard-events.json').write_text(json.dumps(events,ensure_ascii=False,default=str),encoding='utf-8')
    (tmp_path/'chart-guard-observed.json').write_text(json.dumps(observed,ensure_ascii=False),encoding='utf-8')
    comparisons = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='compare_periods']
    assert len(comparisons) == (2 if fault=='ambiguous' else 1), events
    rejected=[e for e in events if e['type'] in {'error','tool_issue'}]
    if fault=='foreign_ids':
        assert any(e.get('code')=='chart_validation' for e in rejected),rejected
    elif fault=='changed_source':
        assert observed.get('changed_source_declined')
        issues=[e['issue'] for e in rejected if e['type']=='tool_issue' and e.get('name')=='create_chart']
        assert len(issues)==1 and issues[0]['code']=='chart_evidence_binding_mismatch',rejected
        from tests.support.publication_inputs import read_original_frame
        assert read_original_frame(loop,'orders')['source_revision_marker'].tolist()==['v2','v2']
    else:
        issues=[e['issue'] for e in rejected if e['type']=='tool_issue' and e.get('name')=='create_chart']
        assert len(issues)==1 and issues[0]['code']=='chart_evidence_required',rejected
        assert issues[0]['phase']=='proposal' and issues[0]['recoverability']=='correct_proposal'
        assert issues[0]['fault_scope']=='call' and issues[0]['path']==['evidence_ids']
    assert not [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='create_chart']
    assert not list((cfg.sessions_resolved/loop.session_id/'charts').glob('*.html'))
    if fault!='foreign_ids':
        code='chart_evidence_binding_mismatch' if fault=='changed_source' else 'chart_evidence_required'
        assert any(m.get('name')=='create_chart' and m.get('tool_issue',{}).get('code')==code
                   for m in loop.messages)


@pytest.mark.parametrize('constant', [True, False])
def test_normal_diagnostic_review_receives_actual_spread_and_can_refute_prose(engine, constant):
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response
    loop, _ = engine
    if constant:
        frame = loop.context.workspace.get('orders').copy()
        frame['amount'] = 15
        persist_original_data(loop,'orders',frame)
    seed(loop)
    class SpreadReview(RemainingReview):
        def chat(self, messages, system='', **kwargs):
            if system != INSTRUCTIONS:
                return super().chat(messages, system=system, **kwargs)
            q = json.loads(messages[-1]['content'])
            self.wire.append(q)
            self.validate_review_input(q)
            std, = [c['value'] for c in q['claims'] if c['label']=='amount：std']
            assert (std == 0) is constant
            choices = {slot:{'disposition':'accept','reason':'Source spread checked.'}
                       for slot in q['parts']}
            if not constant:
                for slot, choice in choices.items():
                    if q['parts'][slot]['kind']=='text':
                        choice.update(disposition='fix', fixed_text='当前数值列存在变异，应保留观测分布。')
            return Response(text=json.dumps({'command':'submit_review','decisions':choices}))
    main = DirectMain('describe_dataset', {'name':'orders'}, content=[
        {'purpose':'interpretation','text':'amount列所有取值相同、无变异。'}], authorization_permissions='all')
    reviewer = SpreadReview(authorization_permissions='all')
    loop.client, loop.auxiliary_llm_client = main, reviewer
    reviewer.review_originals.add('描述orders的amount分布并解释当前数据变异。')
    reviewer.review_texts.update(['amount列所有取值相同、无变异。'])
    declare_review_original(loop,original='描述orders的amount分布并解释当前数据变异。')
    loop.run_turn_structured('描述orders的amount分布并解释当前数据变异。')
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert len(reviewer.wire)==1 and answer['audit_status']=='reviewed', answer['issues']
    assert ('amount列所有取值相同、无变异。' in answer['body']) is constant
    if not constant:
        assert '当前数值列存在变异，应保留观测分布。' in answer['body']


@pytest.mark.parametrize('tool', ['read_file', 'list_files'])
def test_analysis_supporting_file_read_stays_out_of_primary_results_and_saved_reply(engine, tool, tmp_path):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    cfg.project_resolved.mkdir(parents=True, exist_ok=True)
    original = b'{"internal_diagnostic_marker":"not_an_analysis_delivery","status":"ok"}'
    path = cfg.project_resolved/'internal-diagnostic.json'
    path.write_bytes(original)
    seed(loop)
    class AnalysisProducts(DirectMain):
        def chat(self, messages, system='', **kwargs):
            response=super().chat(messages,system=system,**kwargs)
            for call in response.tool_calls:
                if call.name=='submit_answer':
                    view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                    call.arguments['products']=[slot for slot,row in model_product_slots(view).items()
                        if row['kind']=='claim' and row['target'].get('tool')=='describe_dataset'
                        and row['target'].get('statistic') in {'rows','sum'}]
            return response
    main = AnalysisProducts('describe_dataset', {'name':'orders','record_count':True,'sum_columns':['amount']}, authorization_permissions='all')
    main.authorization_files=[{'path':str(path),'sha256':'sha256:'+__import__('hashlib').sha256(original).hexdigest()}]
    main.actions.insert(0, (tool, {'path':path.name} if tool=='read_file' else {'pattern':'*.json'}))
    proposals=[{'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}},{'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}]
    main.actions.insert(0, ('start_analysis', {'datasets':['orders'], 'obligations':proposals}))
    loop.client = loop.auxiliary_llm_client = main
    declare_review_original(loop,original='分析orders并报告记录数和amount合计，保留来源。',proposals=proposals)
    loop.run_turn_structured('分析orders并报告记录数和amount合计，保留来源。')
    state = loop.context.analysis_state
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    (tmp_path/'supporting-read.json').write_text(json.dumps({'calls':main.calls,
        'authorizations':main.authorization_requests,'messages':loop.messages,
        'answer':answer},ensure_ascii=False),encoding='utf-8')
    supporting = [c for c in answer['source_snapshot']['claims'] if c['target'].get('tool')==tool]
    assert supporting and any(r['tool_name']==tool for r in state.tool_receipts)
    assert not set(published_refs(answer,'claim')).intersection(c['id'] for c in supporting)
    assert not {r['ref'] for r in main.offered.values() if r['included_by_default']}.intersection(c['id'] for c in supporting)
    for body in [answer['body'], *[g['reply_content'] for g in main.live]]:
        assert 'internal_diagnostic_marker' not in body and path.name not in body
    assert '180' in answer['body'] and path.read_bytes()==original
    authorization, = main.authorization_requests
    assert {row['name'] for row in authorization['proposed_actions'].values()} == {'start_analysis',tool,'describe_dataset'}


def test_exploratory_preview_keeps_actual_sdk_fields_without_formal_membership(engine, monkeypatch):
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    seed(loop)
    import sys
    from data_agent.agent.publication import products as product_owner
    from data_agent.agent.publication import native
    preview_reads = []
    render, project = current_request_products, native._native_products
    in_workbench = False
    def observe_workbench(*args, **kwargs):
        nonlocal in_workbench
        in_workbench = True
        try:return render(*args,**kwargs)
        finally:in_workbench = False
    def observe_product(context, receipt, *args, **kwargs):
        if in_workbench:preview_reads.append(receipt['id'])
        return project(context,receipt,*args,**kwargs)
    monkeypatch.setattr(sys.modules[__name__],'current_request_products',observe_workbench)
    monkeypatch.setattr(native,'_native_products',observe_product)
    main = DirectMain('preview_data', {'name':'orders', 'n':12}, authorization_permissions='all')
    main.actions.append(('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]}))
    main.expected_result_available = False
    loop.client = loop.auxiliary_llm_client = main
    from tests.support.review_observation import observed_turn
    result=observed_turn(loop,'分析orders，先预览原始记录；本轮不把预览作为完整分析结论。')
    assert not result.content.startswith('⚠'), result.content
    receipt, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='preview_data']
    _, actual, original, _ = load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])
    assert actual == receipt
    wire, = [m['content'] for m in loop.messages
             if m.get('role')=='tool' and m.get('name')=='preview_data']
    assert wire.startswith('前行预览：请求 12 行，实际返回 12 行，源表共 12 行。')
    assert receipt['detail_ref']['path'] in wire
    assert original['columns'] == ['day','amount'] and original['shape'] == {'rows':12,'columns':2}
    assert original['observation'] == {'requested_rows':12,'returned_rows':12,'source_rows':12,
        'preview_limit':50,'row_order':'current_dataset_order','scope':'first_rows'}
    assert [row['amount'] for row in original['data']] == [10]*6+[20]*6
    assert [str(row['day'])[:10] for row in original['data']] == [f'2026-09-{day:02}' for day in range(1,13)]
    import re
    for day, amount in enumerate([10]*6+[20]*6,1):
        assert re.search(rf'2026-09-{day:02}\s+{amount}\b',wire)
    assert not any(g['receipt_id']==receipt['id'] for g in main.live)
    assert receipt['id'] not in preview_reads
    measured, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset']
    _,_,count_original,_=load_receipt_result(session_id=loop.session_id,receipt_id=measured['id'])
    assert count_original['shape']['rows']==12 and measured['id']!=receipt['id']
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    retained=set(published_refs(answer,'claim'))
    assert not any(c['id'] in retained and any(b['receipt_id']==receipt['id'] for b in c['basis_refs'])
                   for c in answer['source_snapshot']['claims'])
    authorization, = main.authorization_requests
    assert {'preview_data','describe_dataset'} <= {r['name'] for r in authorization['proposed_actions'].values()}


def test_normal_version_and_date_proofs_keep_current_part_evidence(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    seed(loop)
    expected_version = loop.context.workspace.get_data_identity('orders')['version_id']
    expected_prose = f'当前来源版本 {expected_version}；观测日期标签 2026-09-01；所引用原值 10。这些只描述当前范围，不表示因果。'
    class LabelMain(DirectMain):
        def chat(self, messages, system='', **kwargs):
            response = super().chat(messages, system=system, **kwargs)
            for call in response.tool_calls:
                if call.name != 'submit_answer': continue
                view = json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                refs = _current_answer_references(view)
                version = next(k for k,r in refs.items() if r['kind']=='identifier' and r.get('text')==expected_version)
                date = next(k for k,r in refs.items() if r['kind']=='date' and r.get('text')=='2026-09-01')
                value = next(k for k,r in refs.items() if r['kind']=='quantity' and r.get('path')==[] and r.get('value')==10)
                call.arguments = {'content':[{'purpose':'interpretation','runs':[
                    {'text':'当前来源版本 '},{'ref':version},{'text':'；观测日期标签 '},{'ref':date},
                    {'text':'；所引用原值 '},{'ref':value,'decimals':0},{'text':'。这些只描述当前范围，不表示因果。'}]}]}
            return response
    main = LabelMain('compare_periods', {'name':'orders','date_col':'day','metrics':'amount',
        'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}, authorization_permissions='all')
    reviewer = RemainingReview(authorization_permissions='all')
    loop.client, loop.auxiliary_llm_client = main, reviewer
    reviewer.review_originals.add('请比较当前一个来源在 2026-09-01 与 2026-09-02 的金额变化，并保留全部来源。正文逐来源给出两日金额、绝对变化、相对变化和记录数。')
    reviewer.review_texts.update([expected_prose])
    declare_review_original(loop,original='请比较当前一个来源在 2026-09-01 与 2026-09-02 的金额变化，并保留全部来源。正文逐来源给出两日金额、绝对变化、相对变化和记录数。')
    result = loop.run_turn_structured('请比较当前一个来源在 2026-09-01 与 2026-09-02 的金额变化，并保留全部来源。正文逐来源给出两日金额、绝对变化、相对变化和记录数。')
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert answer['audit_status']=='reviewed' and not answer['issues'], (result,answer['issues'])
    assert len(reviewer.wire)==1
    from tests.test_native_source_catalog import _assert_review_wire_matches_answer
    _assert_review_wire_matches_answer(answer, reviewer.wire[0])
    text, = [t for t in answer['render_trace'] if t['kind']=='text' and t['disposition']=='accepted']
    assert {b['kind'] for b in text['host_bindings']} == {'identifier','date','quantity'}


@pytest.mark.parametrize('kind', ['rows', 'sum', 'mixed'])
def test_original_exact_quantity_uses_one_review_and_only_its_required_product(engine, kind):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    loop, cfg = engine
    seed(loop)
    text = '只报告当前orders记录数。' if kind != 'sum' else '只报告当前orders的amount合计。'
    content = []
    if kind == 'mixed':
        text += '解释比较前应固定什么口径。'
        content = [{'purpose': 'interpretation', 'text': '比较前应固定来源、字段与统计口径。'}]
    main = DirectMain('describe_dataset', {'name': 'orders', 'record_count': kind != 'sum', 'sum_columns': ['amount'] if kind == 'sum' else []}, content=content, authorization_permissions='all')
    main.specs=[{'kind':'measurement','scope':{'datasets':['orders'],**({'metrics':['amount']} if kind=='sum' else {}),'quantity':'sum' if kind=='sum' else 'rows'}}]
    main.actions.insert(0,('start_analysis',{'datasets':['orders']}))
    reviewer = RemainingReview(authorization_permissions='all')
    loop.client, loop.auxiliary_llm_client = (main, reviewer)
    reviewer.review_originals.add(text)
    reviewer.review_texts.update(['比较前应固定来源、字段与统计口径。'])
    declare_review_original(loop,original=text,proposals=main.specs)
    result = loop.run_turn_structured(text)
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert all((row['status'] == 'answered' for row in answer['requirement_outcomes'])), (result, answer['issues'])
    assert len(reviewer.wire) == 1
    assert answer['audit_status'] == 'reviewed'
    refs = published_refs(answer, 'claim')
    assert len(refs) == 1
    claim, = [c for c in answer['source_snapshot']['claims'] if c['id'] in refs]
    assert claim['value'] == (180 if kind == 'sum' else 12)
    assert claim['target']['statistic'] == ('sum' if kind == 'sum' else 'rows')
    trace, = [t for t in answer['render_trace'] if t['kind'] == 'request']
    assert trace['semantic_reviewed'] is True
    q, = reviewer.wire
    assert [p['text'] for p in q['parts'].values() if p['kind'] == 'request' and p.get('purpose')!='business_obligation'] == [text]
    declared = [p for p in q['parts'].values() if p.get('purpose')=='business_obligation']
    assert len(declared)==1 and declared[0]['text']==text and declared[0]['products']
    assert len(q['current_candidate']['products']) == 1
    from data_agent.agent.publication.renderer import claim_text
    extras = [c for c in answer['source_snapshot']['claims'] if c['id'] not in refs and type(c['value']) in {int, float}]
    assert extras
    extra = extras[0]
    from data_agent.agent.publication.renderer import _shown_claim_value
    extra_cell = '| ' + extra['label'] + ' | ' + _shown_claim_value(extra, for_table=True) + ' |'
    assert main.live and all((extra_cell not in group.get('reply_content', '') for group in main.live))
    assert extra['id'] in {row['ref'] for row in main.offered.values()}
    assert {r['ref'] for r in main.offered.values() if r['included_by_default']} == set(refs)
    saved = load_session(loop.session_id)
    message = next((m for m in saved['messages'] if m.get('answer_id') == answer['answer_id']))
    assert message['content'] == answer['body']
    assert read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1]) == answer


def test_missing_required_quantity_and_empty_draft_cannot_claim_mechanical_completion(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    seed(loop)
    main = DirectMain('describe_dataset', {'name':'orders', 'record_count':True, 'sum_columns':[]}, authorization_permissions='all')
    main.specs=[{'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}},{'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}]
    main.actions.insert(0,('start_analysis',{'datasets':['orders']}))
    # Existing independent author reports the missing original result.
    reviewer = _NativeProductModel('', None, None, {}, [], expected_root_kind='result',
                                  expected_root_outcome='missing', expected_result_available=False,review_original='报告orders记录数和amount合计。', authorization_permissions='all')
    loop.client, loop.auxiliary_llm_client = main, reviewer
    original = '报告orders记录数和amount合计。'
    declare_review_original(loop,original=original,proposals=main.specs)
    loop.run_turn_structured(original)
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    review, = reviewer.audit_requests
    assert [part['text'] for part in review['parts'].values() if part['kind'] == 'request' and part.get('purpose')!='business_obligation'] == [original]
    assert len([p for p in review['parts'].values() if p.get('purpose')=='business_obligation'])==2
    assert all(r['status'] != 'answered' for r in answer['requirement_outcomes'])
    selected = {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    assert [(c['target']['statistic'], c['value']) for c in answer['source_snapshot']['claims']
            if c['id'] in selected] == [('rows', 12)]
    assert not any(t.get('host_obligation_checks') for t in answer['render_trace'])


@pytest.mark.parametrize('omit_mean', [False, True], ids=['both-results', 'missing-mean'])
@pytest.mark.parametrize('batched', [False, True], ids=['split-actions', 'same-batch'])
def test_limited_metric_quantity_pairs_do_not_publish_the_cross_product(engine, omit_mean, batched):
    from tests.test_n2_multiturn_context import ReturnAuthor, run

    loop, _ = engine
    data = loop.context.workspace.get('orders').copy()
    data['cost'] = range(1, len(data)+1)
    persist_original_data(loop,'orders',data)
    seed(loop)
    original = '只报告orders的amount合计和cost均值。'
    pairs = {('amount', 'sum'), ('cost', 'mean')}

    class ExactProducts(ReturnAuthor):
        def review_live(self,view):
            response=super().review_live(view)
            if omit_mean:
                body=json.loads(response.text)
                for slot,row in view['parts'].items():
                    if row['kind']=='request' and row.get('purpose')!='business_obligation':
                        body['decisions'][slot]={'disposition':'gap','reason':'测量结果（orders / cost / 均值）：未计算'}
                response.text=json.dumps(body,ensure_ascii=False)
            return response

        def chat(self, messages, system='', tools=None, **kwargs):
            response = super().chat(messages, system=system, tools=tools, **kwargs)
            for call in response.tool_calls:
                if call.name == 'submit_answer':
                    view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                    call.arguments['products'] = [
                        slot for slot, row in model_product_slots(view).items()
                        if (row.get('target', {}).get('metric'), row.get('target', {}).get('statistic')) in pairs
                    ]
            return response

    author = ExactProducts(original, [
        ('start_analysis', {'datasets': ['orders'],'obligations':[
            {'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}},
            {'kind':'measurement','scope':{'datasets':['orders'],'metrics':['cost'],'quantity':'mean'}}]}),
        ('describe_dataset', {'name': 'orders', 'record_count': False,
                              'sum_columns': ['amount'] if omit_mean else ['amount', 'cost']}),
    ], ('start_analysis', 'describe_dataset'), [], select=None)
    if not batched:
        author.authored_business_batch.clear()
        author.batch_actions=False
    sdk = []
    answer = run(loop, author, sdk, streaming=True)
    c14 = [row for row in sdk if row['purpose'] == 'execution_authorization']
    assert len(c14) <= 1
    if c14:
        proposed = json.loads(c14[0]['messages'][-1]['content'])['proposed_actions'].values()
        assert {row['name'] for row in proposed} == ({'start_analysis', 'describe_dataset'} if batched else {'start_analysis'})
    assert sum(row['purpose'] == 'publication_review' for row in sdk) == 1
    assert all(o['status'] == 'answered' for o in answer['requirement_outcomes']) is not omit_mean
    if omit_mean:
        assert '测量结果（orders / cost / 均值）：未计算' in answer['body']
    assert answer['audit_status'] == 'reviewed'
    refs = set(published_refs(answer, 'claim'))
    actual = {(c['target'].get('metric'), c['target'].get('statistic'), c['value'])
              for c in answer['source_snapshot']['claims'] if c['id'] in refs}
    assert actual == ({('amount', 'sum', 180)} if omit_mean else {('amount', 'sum', 180), ('cost', 'mean', 6.5)})




@pytest.mark.parametrize('scope',['named','all','negated_all'])
def test_explicit_quantity_in_broad_analysis_does_not_auto_select_extra_statistics(engine,scope):
    """A broad verb preserves the named result; only explicit all selects extras."""
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine;seed(loop)
    text='请分析当前orders记录数。'
    if scope=='all':text+='请报告全部结果。'
    if scope=='negated_all':text+='不要全部结果。'
    class SelectedResults(DirectMain):
        def chat(self, messages, system='', **kwargs):
            response=super().chat(messages,system=system,**kwargs)
            for call in response.tool_calls:
                if call.name=='submit_answer':
                    view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                    call.arguments['products']=[slot for slot,row in model_product_slots(view).items()
                        if row['kind']=='claim' and (scope=='all' or row['target'].get('statistic')=='rows')]
            return response
    main=SelectedResults('describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']}, authorization_permissions='all')
    loop.client=loop.auxiliary_llm_client=main
    declare_review_original(loop,original=text)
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
    if scope!='all':
        assert refs=={rows['id']}
        # The actual producer exposes more than the original nine incidental
        # statistics. None creates a new obligation beside the named count.
        assert len(claims.keys()-refs)>=9
    assert all(row['status']=='answered' for row in answer['requirement_outcomes'])
    assert not answer['issues']
    assert {row['ref'] for row in main.offered.values() if row['included_by_default']}<=refs

from data_agent.agent.publication.products import current_request_products
from data_agent.agent.context import get_current_context as _product_context
