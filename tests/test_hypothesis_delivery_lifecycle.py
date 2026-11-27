"""Declared H lifecycle: real receipts and formal fragments, fixed SDK only.

Offline fixtures use no Provider calls.
The fixture checks original means 20/30 and six exact rows independently;
the fixed reviewer supplies only finite semantic votes on its actual request.
"""
from tests.support.rendered_text import span_text
from copy import deepcopy
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_filter_scope_proof import _frame, _run_filter_actions, CONDITION, WINDOW


class WindowReview:
    def __init__(self, original, declaration, statement, *, missing_chart=False, wrong_window=False, chart_declaration=None, chart_title=None):
        from tests.support.publication_runtime import _NativeProductModel
        self.guard = _NativeProductModel('', None, None, None, [], review_original=original,
                                         review_proposals=[declaration, *([chart_declaration] if chart_declaration else [])])
        self.guard.review_hypotheses.add(statement)
        self.original, self.statement = original, statement
        self.missing_chart, self.wrong_window = missing_chart, wrong_window
        self.requests = []
        self.chart_title=chart_title
        if chart_title is not None:self.guard.review_titles.add(chart_title)

    def chat_once(self, messages, system='', response_format=None, **kwargs):
        assert response_format == {'type': 'json_object'}
        return self.chat(messages, system=system, **kwargs)

    def chat(self, messages, system='', tools=None, **kwargs):
        from data_agent.agent.publication.live_review import INSTRUCTIONS
        from data_agent.llm.client import Response
        if system != INSTRUCTIONS:
            return self.guard.chat(messages, system=system, tools=tools, **kwargs)
        view = json.loads(messages[-1]['content'])
        self.guard.validate_review_input(view)
        self.requests.append(deepcopy(view))
        assert len(self.requests) == 1
        assert any(claim['dataset'] == 'native_child' and claim['value'] == 30
                   and 'mean' in claim['label'] for claim in view['claims'])
        executions = [row for context in view['hypothesis_execution_contexts'].values()
                      for row in context['executions']]
        from data_agent.tools.data_transform import literal_date_filter_scope
        assert any(row['method']=='transform_data' and literal_date_filter_scope(row['arguments'])['parameters']==WINDOW for row in executions)
        assert any(row['method'] == 'describe_dataset' and row['arguments']['name'] == 'native_child'
                   for row in executions)
        votes = {}
        for slot, part in view['parts'].items():
            row = dict(disposition='accept', reason='Original six bounded rows support only their window mean.')
            if part['kind'] == 'hypothesis':
                assert part['text'] == self.statement
                row.update(relation='supported', limitations=['仅原窗口均值；不代表全表，不证明因果。'])
                if self.wrong_window:
                    row.update(disposition='gap', relation='unresolved', limitations=['原执行窗口不同，原命题未完成。'])
            elif part['kind'] in {'style','constraint'}:
                assert part.get('purpose')=='chart_presentation' and part['text']==self.chart_title
            else:
                assert part['kind'] == 'request'
                if part.get('purpose') != 'business_obligation':
                    assert part['text'] in self.guard.review_originals
                    if self.missing_chart or self.wrong_window:
                        row.update(disposition='gap', reason='原图尚未交付。' if self.missing_chart else '原窗口未完成。')
            votes[slot] = row
        return Response(text=json.dumps(dict(command='submit_review', decisions=votes), ensure_ascii=False))


def _window_subject(engine, tmp_path, *, missing_chart=False, wrong_window=False, lose_optional_chart=False):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame
    from tests.support.component_drafts import component_draft
    from tests.test_n2_multiturn_context import fixed_client
    loop, cfg = engine
    frame = _frame()
    assert frame['amount'].mean() == 20
    selected = frame[(frame['day'] >= '2026-09-07') & (frame['day'] <= '2026-09-12')]
    assert selected['row_id'].tolist() == [6, 7, 8, 9, 10, 11]
    assert selected['amount'].tolist() == [30] * 6
    path = cfg.workspace_resolved / 'inbox' / 'literal-original.csv'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(frame.to_csv(index=False), encoding='utf-8')
    requested = dict(WINDOW, start_date='2026-09-06') if wrong_window else dict(WINDOW)
    statement = 'original在' + requested['start_date'] + '至2026-09-12的amount均值为30。'
    original = ('读取literal-original.csv并命名为original，精确筛选原窗口；检验命题“' + statement +
                '”并交付当前证据，不把子表均值当成全表均值。' + ('还需交付原窗口图。' if missing_chart else
                '另交付当前分析数据的独立图，图件不作为命题的证据依赖。' if lose_optional_chart else ''))
    declaration = dict(kind='hypothesis', scope=dict(datasets=['original'], metrics=['amount'], parameters=requested))
    chart_declaration = (dict(kind='chart', scope=dict(datasets=['original'], metrics=['amount']))
                         if missing_chart or lose_optional_chart else None)
    chart_evidence_id = 'windowplot'
    chart_arguments = dict(data='native_child', chart_type='line', x_col='day', y_col='amount',
        purpose='evidence', scale_mode='raw', title='原窗口必需图' if missing_chart else '独立可选原窗口图',
        evidence_ids=chart_evidence_id)
    actions = [
        ('load_data', dict(source=str(path), name='original')),
        ('start_analysis', dict(datasets=['original'], obligations=[dict(item, source_ref='$original_message')
            for item in [declaration, *([chart_declaration] if chart_declaration else [])]])),
        ('propose_hypotheses', dict(data='original', candidates=[dict(statement=statement,
            claim_type='descriptive', target_metrics=['amount'])])),
        ('transform_data', dict(name='original', operation='filter', condition=CONDITION, save_as='native_child')),
        ('describe_dataset', dict(name='native_child', record_count=True, sum_columns=['amount'])),
    ]
    if missing_chart or lose_optional_chart:
        # Existing research-record mode binds the actual describe receipt.
        # It supplies chart provenance, never a formal H relation or task vote.
        actions.append(('record_evidence_record', dict(record_json=dict(id=chart_evidence_id,
            claim='实际筛选后的六行amount均值为30，仅描述该窗口。', dataset='native_child',
            method='describe_dataset', tool_calls=['describe_dataset'],
            result_summary='实际六行amount均值30；不代替全表均值。',
            limitations=['只说明实际筛选窗口，不证明全表或因果。'], confidence='medium'))))
    if lose_optional_chart:
        # The same original response/C14 owns the actual chart producer and
        # its canonical request binding, just as for the preceding measurement.
        actions.append(('create_chart', chart_arguments))
    from tests.support.execution_authorization import FixedAuthorizationClient
    from hashlib import sha256
    author=FixedAuthorizationClient(permitted=('load_data','start_analysis','propose_hypotheses',
        'transform_data','describe_dataset','record_evidence_record','create_chart'),
        files=[{'path':str(path.resolve()),'sha256':'sha256:'+sha256(path.read_bytes()).hexdigest()}])
    root, results = _run_filter_actions(loop, original, actions, authorization_author=author)
    state = loop.context.analysis_state
    from data_agent.agent.publication.source_archives import verified_filter_scope
    diagnostic=verified_filter_scope(loop.context,'native_child',[root['id']])
    from data_agent.agent.publication.facts import resolve_source_operation
    producer=next(r for r in state.tool_receipts if r['tool_name']=='transform_data')
    try:effect_diagnostic=resolve_source_operation(session_id=loop.session_id,receipt_id=producer['id'])
    except Exception as exc:effect_diagnostic={'error':str(exc),'code':getattr(exc,'code',type(exc).__name__)}
    from data_agent.agent.publication.source_archives import verified_dataset_contract_producer
    from data_agent.session.workspace import _read_persisted_snapshot
    import pandas as pd
    frame_diagnostics={}
    for name in ['original','native_child']:
        live=loop.context.workspace.get(name)
        saved=_read_persisted_snapshot(loop.session_id,name)
        try:pd.testing.assert_frame_equal(live,saved[1],check_dtype=True,check_index_type=True,check_column_type=True,check_names=True,check_exact=True);comparison='equal'
        except Exception as exc:comparison=str(exc)
        frame_diagnostics[name]=comparison
    effect_diagnostic['verified_child']=bool(verified_dataset_contract_producer(loop.context,'native_child',producer['id']))
    effect_diagnostic['frames']=frame_diagnostics
    effect_diagnostic['source_path']=loop.context.workspace.get_metadata('original','_source_path')
    (tmp_path/'live-filter-proof.json').write_text(json.dumps(dict(proof=diagnostic,effect=effect_diagnostic,scope=vars(loop.context.workspace_scope)),ensure_ascii=False,indent=2,default=list),encoding='utf-8')
    from data_agent.agent.publication.facts import load_execution_binding
    measurement=next(row for row in state.tool_receipts if row['id']==results[4][0])
    dispatch=load_execution_binding(loop.context,measurement)
    assert dispatch['method']=='describe_dataset'
    assert dispatch['method_parameters']['name']=='native_child'
    assert measurement['request_requirement_id']==root['id']
    assert not hasattr(state,'analysis_plan')
    reviewer = WindowReview(original, declaration, statement, missing_chart=missing_chart, wrong_window=wrong_window,
                            chart_declaration=chart_declaration,chart_title=chart_arguments['title'] if lose_optional_chart else None)
    sdk = []
    loop.auxiliary_llm_client = fixed_client(reviewer, sdk)
    with use_agent_context(loop.context):
        runtime.publication_prompt(loop)
        snapshot = loop._publication_runtime.snapshot
        response_frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
        loop._active_request_frame = response_frame
        sections = []
        if lose_optional_chart:
            artifact, = snapshot.as_dict()['artifacts']
            sections = [dict(requirement_ids=[root['id']], parts=[dict(kind='artifact', ref=artifact['id'])])]
        body, error = runtime.publish(loop, component_draft(snapshot, sections=sections))
        assert error is None
        if lose_optional_chart:
            artifact, = loop._accepted_answer['artifact_refs']
            target = (cfg.sessions_resolved / loop.session_id / artifact['path']).resolve()
            assert target.is_relative_to((cfg.sessions_resolved / loop.session_id).resolve())
            (tmp_path / 'chart-before-loss.html').write_bytes(target.read_bytes())
            (tmp_path / 'chart-before-loss-ref.json').write_text(
                json.dumps(artifact, ensure_ascii=False, indent=2), encoding='utf-8')
            target.unlink()  # Isolated actual artifact loss immediately before commit.
        assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    answer = loop._accepted_answer
    assert len(reviewer.requests) == 1 and sum(row['purpose'] == 'publication_review' for row in sdk) == 1
    assert answer['source_snapshot']['hypotheses'][0]['dataset'] == 'original'
    assert any(claim.get('target', {}).get('source_scope', {}).get('source_dataset') == 'original'
               for claim in answer['source_snapshot']['claims'])
    return loop, cfg, root, reviewer, answer, results[4][0], dict(original=original, declaration=declaration, statement=statement)


@pytest.mark.parametrize('case', ['complete', 'blocked_chart', 'wrong_window', 'receipt_bytes', 'new_version'])
def test_current_hypothesis_window_dependency_and_cold_proofs(engine,tmp_path,case):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.products import collect_products
    from data_agent.web.agent_manager import AgentManager
    from contextvars import Context
    loop,cfg,root,reviewer,answer,receipt_id,_=_window_subject(engine,tmp_path,
        missing_chart=case=='blocked_chart',wrong_window=case=='wrong_window')
    state=loop.context.analysis_state
    reference=deepcopy(state.accepted_answers[-1])
    answer_path=cfg.sessions_resolved/loop.session_id/reference['path']
    original_answer=answer_path.read_bytes()
    trace,=[part for part in answer['render_trace'] if part['kind']=='hypothesis']
    if case=='blocked_chart':
        assert trace['disposition']=='accepted' and trace['delivery_ids']
        assert any(row['status']=='partial' for row in answer['requirement_outcomes'])
        assert not answer['artifact_refs']
    elif case=='wrong_window':
        assert trace['relation'] not in {'supported','refuted','contested'} and not trace.get('delivery_ids')
        assert span_text(answer, trace) is None
        assert trace['disposition']!='accepted' and '未完成' in answer['body']
        assert answer['source_snapshot']['hypotheses'][0]['text'] in answer['source_snapshot']['requirements'][0]['source_request']
        assert any(row['status']!='answered' for row in answer['requirement_outcomes'])
    else:
        assert trace['disposition']=='accepted' and trace['relation']=='supported'
        assert all(row['status']=='answered' for row in answer['requirement_outcomes'])
        assert trace['delivery_ids'] and trace['claim_refs']
    if case=='receipt_bytes':
        receipt=next(row for row in state.tool_receipts if row['id']==receipt_id)
        detail=cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']
        detail.write_bytes(detail.read_bytes()+b'changed')
    elif case=='new_version':
        from tests.support.source_units import external_source_write
        external_source_write(loop,'original',_frame().assign(amount=[99]*12))
    def cold_read():
        restored=AgentManager(client_factory=lambda **_:object(),auxiliary_client_factory=lambda:object()).get_or_create(loop.session_id)
        with use_agent_context(restored.context):
            return collect_products(restored.context.analysis_state,loop.session_id,
                metadata_selection={'root_ids':trace['requirement_ids'],
                    'data_identities':answer['source_snapshot']['data_identities']})
    products=Context().run(cold_read)
    claims={c['id']:c for c in products[0]}
    if case=='complete':
        assert all(cid in claims for cid in trace['claim_refs'])
        assert any(c['value']==30 and c['target'].get('statistic')=='mean' for c in claims.values())
    elif case in {'receipt_bytes','new_version'}:
        assert any(cid not in claims for cid in trace['claim_refs'])
    if case in {'complete','new_version'}:
        from data_agent.agent.hypotheses import candidate_execution_scope
        from data_agent.agent.analysis_state import load_analysis_state
        candidate,=answer['source_snapshot']['hypotheses']
        contexts=answer['source_snapshot']['hypothesis_execution_contexts']
        with use_agent_context(loop.context):
            warm=candidate_execution_scope(state,candidate,contexts)
        cold=Context().run(lambda:candidate_execution_scope(load_analysis_state(loop.session_id),candidate,contexts))
        assert warm['state']==cold['state']==('current' if case=='complete' else 'unassessed')
    assert read_answer(loop.session_id,reference)==answer
    assert answer_path.read_bytes()==original_answer
    assert len(reviewer.requests)==1


def test_current_hypothesis_new_actual_measurement_reaudits_and_unchanged_continuation_reuses(engine,tmp_path):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import _NativeProductModel,declare_review_original
    from tests.support.review_observation import observed_turn
    from tests.test_n2_multiturn_context import fixed_client
    loop,cfg,root,_,old,_,inputs=_window_subject(engine,tmp_path)
    state=loop.context.analysis_state
    original_ref=deepcopy(state.accepted_answers[-1])
    original_path=cfg.sessions_resolved/loop.session_id/original_ref['path']
    raw=original_path.read_bytes()
    prompt='继续检验原窗口命题，另计算original全表amount均值；全表均值不得冒充原窗口均值。'
    declaration=dict(kind='measurement',scope=dict(datasets=['original'],metrics=['amount'],quantity='mean'))
    main=_NativeProductModel(prompt,'original','describe_dataset',
        dict(name='original',record_count=False,sum_columns=['amount']),[declaration],
        preparatory_calls=[('continue_analysis',{})],
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'original','quantity':'mean'}], authorization_permissions='all')
    reviewer=WindowReview(inputs['original'],inputs['declaration'],inputs['statement'])
    reviewer.guard.authorization_permissions=('continue_analysis','describe_dataset','tool_search')
    reviewer.guard.authorization_source_refs=('original','native_child')
    declare_review_original(reviewer.guard,original=prompt,proposals=[declaration])
    sdk=[]
    loop.client,loop.auxiliary_llm_client=main,fixed_client(reviewer,sdk)
    observed_turn(loop,prompt)
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert len(reviewer.requests)==1 and sum(row['purpose']=='publication_review' for row in sdk)==1
    assert any(c['dataset']=='original' and c['value']==20 and 'mean' in c['label'] for c in reviewer.requests[0]['claims'])
    trace,=[part for part in answer['render_trace'] if part['kind']=='hypothesis']
    assert trace['relation']=='supported' and trace['semantic_reviewed'] is True
    assert any(c['value']==30 and c['target'].get('statistic')=='mean' and c.get('target',{}).get('source_scope') for c in answer['source_snapshot']['claims'])
    assert any(c['value']==20 and c['target'].get('statistic')=='mean' and c['scope']['dataset']=='original' for c in answer['source_snapshot']['claims'])
    assert read_answer(loop.session_id,original_ref)==old and original_path.read_bytes()==raw
    followup='继续原窗口命题，保留原正式答复，不新增测量。'
    continued=_NativeProductModel(followup,None,'continue_analysis',{},[],expected_result_available=None, authorization_permissions='all')
    declare_review_original(continued,original=inputs['original'],proposals=[inputs['declaration'],declaration])
    loop.client=loop.auxiliary_llm_client=continued
    count=len(state.tool_receipts)
    observed_turn(loop,followup)
    latest=read_answer(loop.session_id,state.accepted_answers[-1])
    assert [r['tool_name'] for r in state.tool_receipts[count:]]==['continue_analysis']
    assert any(part['kind']=='hypothesis' for req in latest['source_snapshot']['requirements'] for prior in req.get('prior_deliveries',()) for part in prior.get('text_parts',()))
    assert all(part['kind']!='hypothesis' for q in continued.audit_requests for part in q['parts'].values())
    assert read_answer(loop.session_id,original_ref)==old and original_path.read_bytes()==raw


def test_current_hypothesis_commit_recovery_keeps_the_same_formal_fragment_without_reaudit(engine, tmp_path, monkeypatch):
    from plotly.graph_objects import Figure
    from data_agent.agent.publication.accepted_answers import read_answer
    monkeypatch.setattr(Figure, 'to_image', lambda *a, **k: (_ for _ in ()).throw(OSError('Use actual HTML')))
    loop, cfg, _, _, answer, _, inputs = _window_subject(engine, tmp_path, lose_optional_chart=True)
    trace, = [part for part in answer['render_trace'] if part['kind']=='hypothesis']
    assert trace['ref'] and trace['disposition']=='accepted' and trace['semantic_reviewed'] is True
    assert trace['relation']=='supported' and inputs['statement'] in span_text(answer, trace)
    assert trace['delivery_ids'] and not answer['artifact_refs']
    assert all(ref in {claim['id'] for claim in answer['source_snapshot']['claims']} for ref in trace['claim_refs'])
    reference = loop.context.analysis_state.accepted_answers[-1]
    assert read_answer(loop.session_id, reference)==answer
    assert any(issue['code']=='publication_product_invalidated' for issue in answer['issues'])


@pytest.mark.parametrize('fault',[None,'business_original'])
def test_hypothesis_cold_metadata_check_uses_exact_owner_without_raw_access(engine,tmp_path,monkeypatch,fault):
    from contextvars import Context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.hypotheses import candidate_execution_scope
    from data_agent.session.workspace import WorkspaceProxy
    loop,cfg,root,reviewer,answer,_,_=_window_subject(engine,tmp_path)
    reference=deepcopy(loop.context.analysis_state.accepted_answers[-1])
    path=cfg.sessions_resolved/loop.session_id/reference['path']
    original=path.read_bytes()
    state=load_analysis_state(loop.session_id)
    part,=answer['source_snapshot']['hypotheses']
    if fault:
        owner=next(r for r in state.answer_requirements if r['id']==part['business_requirement_id'])
        owner['original_text']='changed original business'
    def forbidden(*args,**kwargs):raise AssertionError('Cold metadata verification cannot acquire raw-data access')
    monkeypatch.setattr(WorkspaceProxy,'get',forbidden)
    result=Context().run(lambda:candidate_execution_scope(state,part,
        answer['source_snapshot']['hypothesis_execution_contexts']))
    assert result['state']==('unassessed' if fault else 'current'),result
    assert path.read_bytes()==original and len(reviewer.requests)==1


from tests.support.publication_runtime import AppClient, declare_review_original
from tests.test_trusted_publication_semantics import engine as core_engine

def test_hypotheses_use_actual_measurements_without_a_plan(core_engine):
    from tests.support.publication_runtime import _NativeProductModel
    loop,_=core_engine
    original='检验 orders 的 amount 变化，保留竞争解释和证据不足边界。'
    statement='orders 的 amount 随时间上升。'
    actions=[('propose_hypotheses',{'data':'orders','candidates':[
        {'statement':statement,'claim_type':'descriptive','target_metrics':['amount']},
        {'statement':'orders 的 amount 在观测窗口内保持不变。','claim_type':'descriptive','target_metrics':['amount']}]}),
        ('analyze_time_series',{'name':'orders','date_col':'day','value_col':'amount'})]
    author=_NativeProductModel('',None,None,None,[],actions,batch_actions=False, authorization_permissions='all')
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    from data_agent.agent.publication.accepted_answers import read_answer
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    source=answer['source_snapshot']
    assert len(source['hypotheses'])==2
    assert source['hypothesis_execution_contexts']
    assert any(c['target'].get('tool')=='analyze_time_series' for c in source['claims'])
    assert len(author.authorization_requests)==1
    for context in source['hypothesis_execution_contexts'].values():
        assert context['business_requirement_id']
        assert all(row['execution_binding_ref'] for row in context['executions'])



def _three_original_hypothesis_requests(engine):
    """Three original requests through the native business and once-review chain."""
    from tests.test_native_business_contracts import PublicModel,seed,register_current_hypotheses
    from tests.support.review_observation import observed_turn
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine;seed(loop)
    source,=[p for p in (cfg.sessions_resolved/loop.session_id/'data').iterdir()
             if p.name in {'orders.parquet','orders.pkl'}]
    source_bytes=source.read_bytes()
    assert loop.context.workspace.get('orders')['amount'].tolist()==[10]*6+[20]*6
    originals=['当前描述假设','需要区分订单量因果影响','保留当前 amount 趋势原测量']
    class Model(PublicModel):
        def __init__(self,actions):
            super().__init__(actions, root_kind='result', batch_actions=True, authorization_permissions='all')
            self.coalesce_tools = {'continue_analysis', 'analyze_time_series'}
            for original in ['登记这些竞争假设；本轮仅登记候选，不验证成立。',*originals]:
                declare_review_original(self,original=original)
            from data_agent.tools.registry import registry
            for name,arguments in self.actions:assert not registry.get(name).argument_errors(arguments)
            self.hypothesis_relations={'amount changes':'supported','orders cause amount changes':'unresolved'}
            self.product_filters=[{'kind':'claim','tool':'analyze_time_series','dataset':'orders','parameters':{'time_series_output':'trend'}}]
        def observe_host_review(self,request):
            super().observe_host_review(request)
            for part in (p for p in request['parts'] if p['kind']=='hypothesis'):
                refs=[c['id'] for c in request['claims'] if c['id'] in part['claim_refs']
                    and c.get('target',{}).get('business_product',{}).get('parameters',{}).get('time_series_output')=='trend']
                assert refs
            assert any(r['text']==self.current_content for r in request['requirements'])
        def review_live(self,view):
            response=super().review_live(view)
            document=json.loads(response.text)
            for slot,part in view['parts'].items():
                if part['kind']=='request' and part['text']==originals[1]:
                    document['decisions'][slot].update(disposition='gap',reason='候选解释：orders cause amount changes 仍未决；描述性趋势不能证明订单量因果影响。')
            from data_agent.llm.client import Response
            return Response(text=json.dumps(document,ensure_ascii=False))
    register_current_hypotheses(loop,[
        {'statement':'amount changes','claim_type':'descriptive','target_metrics':['amount'],'decision_rule':{'predicate':'changed'}},
        {'statement':'orders cause amount changes','claim_type':'causal','target_metrics':['amount'],'decision_rule':{'predicate':'changed'}}])
    trend=('analyze_time_series',{'name':'orders','date_col':'day','value_col':'amount'})
    for content,actions in zip(originals,[[('continue_analysis',{}),trend],[('continue_analysis',{}),trend],[('continue_analysis',{})]]):
        model=Model(actions);model.current_content=content;loop.client=loop.auxiliary_llm_client=model
        before=len(loop.context.analysis_state.accepted_answers)
        observed_turn(loop,content)
        assert len(loop.context.analysis_state.accepted_answers)==before+1 and len(model.audit_requests)==1
        answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
        current=next(r for r in answer['source_snapshot']['requirements'] if r['text']==content)
        status=next(o['status'] for o in answer['requirement_outcomes'] if o['requirement_id']==current['id'])
        assert status==('partial' if content==originals[1] else 'answered')
    assert source.read_bytes()==source_bytes
    return loop.context.analysis_state


def test_three_original_hypothesis_requests_keep_exact_facts_relations_and_readable_gap(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.renderer import accepted_render_rows,rendered_text
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from contextvars import Context
    state=_three_original_hypothesis_requests(engine);loop,cfg=engine
    answers=[read_answer(loop.session_id,r) for r in state.accepted_answers]
    supported=[r for a in answers for r in accepted_render_rows(a,{'hypothesis'},visible=True) if r.get('relation')=='supported']
    unresolved=[(a,r) for a in answers for r in accepted_render_rows(a,{'hypothesis'},visible=True) if r.get('relation')=='unresolved']
    assert supported and unresolved
    a,r=next((a,r) for a,r in unresolved if 'orders cause amount changes' in rendered_text(a,r)
        and any(req['source_request']=='需要区分订单量因果影响' for req in a['source_snapshot']['requirements']))
    assert r['semantic_reviewed'] and '未决' in rendered_text(a,r)
    root=next(req for req in a['source_snapshot']['requirements'] if req['source_request']=='需要区分订单量因果影响')
    outcome=next(o for o in a['requirement_outcomes'] if o['requirement_id']==root['id'])
    assert outcome['status']=='partial'
    request_trace=next(t for t in a['render_trace'] if t['kind']=='gap' and t.get('ref')==root['id'])
    explanation=rendered_text(a,request_trace)
    assert explanation and explanation not in {ref['answer_id'] for ref in state.accepted_answers}
    assert '需要区分订单量因果影响' in explanation and ('未核' in explanation or '未完成' in explanation)
    assert '候选解释：orders cause amount changes' in rendered_text(a,r) and '未决' in rendered_text(a,r)
    before={cfg.sessions_resolved/loop.session_id/ref['path']:(cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes() for ref in state.accepted_answers}
    app=create_app();app.config['agent_manager']=AgentManager(client_factory=lambda **_:object())
    def cold():
        with app.test_client() as http:
            for answer in answers:
                message=next(m for m in load_session(loop.session_id)['messages'] if m.get('answer_id')==answer['answer_id'])
                response=http.get('/api/sessions/'+loop.session_id+'/replies/'+message['reply_id']+'/evidence')
                assert response.status_code==200 and response.get_json()['body']==answer['body']
                assert read_answer(loop.session_id,message['answer_ref'])==answer
    Context().run(cold)
    assert all(path.read_bytes()==raw for path,raw in before.items())


def test_original_hypothesis_archive_fault_preserves_independent_actual_measurements(engine):
    from data_agent.agent.publication.snapshots import snapshot_for_turn
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.products import read_products
    from pathlib import Path
    state=_three_original_hypothesis_requests(engine);loop,cfg=engine
    before=read_answer(loop.session_id,state.accepted_answers[-1])
    healthy=snapshot_for_turn(loop,_save=False).as_dict()
    assert healthy['hypotheses'] and healthy['claims']
    original=Path(state.hypothesis_sets[0]['artifact_path']);raw=original.read_bytes()
    original.write_bytes(b'{}')
    try:
        broken=snapshot_for_turn(loop,_save=False).as_dict()
        assert not broken.get('hypotheses')
        assert any(read_products(state,r)[0] for r in state.tool_receipts if r['tool_name']=='analyze_time_series')
        assert read_answer(loop.session_id,state.accepted_answers[-1])==before
    finally:original.write_bytes(raw)


def test_original_hypothesis_source_change_rejects_current_measurements_and_keeps_history(engine):
    import pandas as pd
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.source_units import changed_original_data
    state=_three_original_hypothesis_requests(engine);loop,cfg=engine
    originals=[read_answer(loop.session_id,r) for r in state.accepted_answers]
    receipt=next(r for r in state.tool_receipts if r['tool_name']=='analyze_time_series')
    assert read_products(state,receipt)[0]
    before=loop.context.workspace._publication_data_identity('orders')
    with changed_original_data(loop,'orders',pd.DataFrame({'amount':[99]})) as changed:
        assert changed.context.workspace._publication_data_identity('orders')!=before
        with pytest.raises(ValueError):read_products(changed.context.analysis_state,receipt)
        assert [read_answer(loop.session_id,r) for r in state.accepted_answers]==originals


def test_named_version_replacement_keeps_original_answers_and_publishes_only_new_measurement(engine):
    from tests.test_native_business_contracts import PublicModel
    state=_three_original_hypothesis_requests(engine);loop,cfg=engine
    from data_agent.agent.publication.accepted_answers import read_answer
    old_ids={r['ref'] for ref in state.accepted_answers for r in read_answer(loop.session_id,ref)['render_trace'] if r['kind'] in {'claim','hypothesis'} and r['disposition']=='accepted'}
    originals={cfg.sessions_resolved/loop.session_id/ref['path']:(cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()
        for ref in state.accepted_answers}
    source=cfg.project_resolved/'orders-new.csv';source.parent.mkdir(parents=True,exist_ok=True)
    source.write_text('amount\n99\n',encoding='utf-8')
    content='当前新版 amount 合计'
    class Model(PublicModel):
        def __init__(self):
            super().__init__([('reload_data',{'source':str(source),'name':'orders'}),
                ('replace_current_analysis_source',{'data':'orders','replacement':'orders'}),
                ('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})],root_kind='result', authorization_permissions='all')
            self.review_originals.update({'登记这些竞争假设；本轮仅登记候选，不验证成立。','当前描述假设','需要区分订单量因果影响','保留当前 amount 趋势原测量'})
            self.review_hypotheses.update({'amount changes','orders cause amount changes'})
            from data_agent.tools.registry import registry
            for name,arguments in self.actions:assert not registry.get(name).argument_errors(arguments)
            self.product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','metric':'amount','statistic':'sum'},
                {'kind':'effect','action':'reload_data'},{'kind':'effect','action':'replace_current_analysis_source'}]
        def observe_host_review(self,request):
            super().observe_host_review(request)
            support=[c for c in request['claims'] if c.get('target',{}).get('tool')=='describe_dataset'
                and c['target'].get('metric')=='amount' and c['target'].get('statistic')=='sum']
            assert len(support)==1 and support[0]['value']==99
        def review_live(self,view):
            response=super().review_live(view)
            document=json.loads(response.text)
            for slot,part in view['parts'].items():
                if part['kind']=='hypothesis' or part['kind']=='request' and part['text']!=content:
                    document['decisions'][slot].update(disposition='gap',
                        reason='Original new sum is computed; old hypotheses have not been reverified on the new source.')
            from data_agent.llm.client import Response
            return Response(text=json.dumps(document,ensure_ascii=False))
    model=Model()
    from hashlib import sha256
    model.authorization_files=[{'path':str(source.resolve()),'sha256':'sha256:'+sha256(source.read_bytes()).hexdigest()}]
    loop.client=loop.auxiliary_llm_client=model
    from tests.support.review_observation import observed_turn
    before=len(state.accepted_answers);observed_turn(loop,content)
    assert len(state.accepted_answers)==before+1 and len(model.audit_requests)==1
    assert all(p.read_bytes()==raw for p,raw in originals.items())
    from data_agent.agent.publication.answer_source import build_view
    answer=read_answer(loop.session_id,state.accepted_answers[-1]);view,_=build_view(answer,'turn')
    assert any(c['value']==99 for c in view['claims'])
    assert not old_ids & {c['id'] for c in view['claims']}
    assert not any(r.get('semantic_reviewed') and r.get('relation') in {'supported','refuted'} for r in answer['render_trace'] if r['kind']=='hypothesis')
