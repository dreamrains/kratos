"""Original requests own completion; selected methods own their real products."""
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_native_business_contracts import run, seed


@pytest.mark.parametrize('tool,args', [
    ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']}),
    ('analyze_time_series', {'name': 'orders', 'date_col': 'day', 'value_col': 'amount'}),
])
def test_selected_method_does_not_create_user_obligations(engine, tool, args):
    loop, _ = engine
    seed(loop)
    run(loop, '描述orders的amount观测及其限制。', [(tool, args)])
    state = loop.context.analysis_state
    assert state.accepted_answers
    from data_agent.agent.publication.accepted_answers import read_answer
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    assert all(row['status'] == 'answered' for row in answer['requirement_outcomes'])
    assert len(state.answer_requirements) == 1
    original = state.answer_requirements[0]
    assert original['request_root'] and not original.get('necessary_deliveries')
    receipt = next(r for r in state.tool_receipts if r['tool_name'] == tool)
    assert receipt['requirement_ids'] == [original['id']]
    assert receipt['required_delivery_ids']  # execution outputs remain bound


def test_current_product_does_not_need_a_mandatory_delivery(engine):
    from data_agent.agent.workbench_view import build_workbench_view
    loop, _ = engine
    seed(loop)
    run(loop, '报告orders记录数。', [('describe_dataset', {
        'name': 'orders', 'record_count': True, 'sum_columns': []})])
    state = loop.context.analysis_state
    saved = deepcopy(state.answer_requirements)
    saved_answers = state.accepted_answers
    try:
        state.accepted_answers = []  # observe the same persisted pre-answer product
        for req in state.answer_requirements:
            req.pop('necessary_deliveries', None)
        products = build_workbench_view(state)['current_results']
        assert any(p['status'] == 'ready' and '12' in p['rendered_content'] for p in products)
        assert all('/0项' not in p.get('label', '') for p in products)
    finally:
        state.answer_requirements = saved
        state.accepted_answers = saved_answers


def test_verified_direction_does_not_prove_a_free_statement():
    from data_agent.agent.hypotheses import update_hypotheses_from_evidence
    candidate = {'id': 'set', 'plan_id': 'plan', 'dataset': 'orders', 'hypotheses': [{
        'id': 'h1', 'claim': 'amount严格逐日增加', 'claim_type': 'descriptive',
        'decision_rule': {'predicate': 'changed', 'metrics': ['amount']},
        'verification_level': 'verifiable', 'status': 'proposed'}]}
    result = update_hypotheses_from_evidence(candidate, [], native_directions={
        'amount': [{'direction': 'increased', 'receipt_id': 'actual-trend'}]})
    assert result['hypotheses'][0]['status'] not in {'supported', 'refuted', 'contested'}


def test_display_selection_keeps_auxiliary_profile_available_without_rendering_it(engine):
    import json
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import _NativeProductModel,published_refs
    class SelectedCount(_NativeProductModel):
        def chat(self,messages,system='',**kwargs):
            result=super().chat(messages,system,**kwargs)
            for call in result.tool_calls:
                if call.name=='submit_answer':
                    view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                    call.arguments['products']=[key for key,value in view['product_slots'].items()
                        if value['kind']=='claim' and value['target'].get('statistic')=='rows']
            return result
    loop,_=engine;seed(loop)
    loop.client=loop.auxiliary_llm_client=SelectedCount('', 'orders','describe_dataset',
        {'name':'orders','record_count':True,'sum_columns':[]},[])
    declare_review_original(loop,original='只报告当前orders记录数。')
    result=loop.run_turn_structured('只报告当前orders记录数。')
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    root=next(r for r in answer['source_snapshot']['requirements'] if r.get('request_root'))
    assert set(root['claim_ids'])==set(published_refs(answer,'claim'))
    assert set(root['product_claim_ids'])<=set(root['context_claim_ids'])
    assert '12 条' in answer['body'],result
    assert 'missing_count' not in answer['body'] and 'top_values' not in answer['body']
    assert len(root['product_claim_ids'])>len(published_refs(answer,'claim'))==1


@pytest.mark.parametrize('streaming', [False, True])
@pytest.mark.parametrize('tool,args,parameter', [
    ('describe_dataset', {'name':'orders','record_count':True,'sum_columns':['amount']}, 'rows'),
    ('top_n', {'name':'orders','n':12,'sort_by':'amount','ascending':False,'columns':'amount'}, 'n'),
    ('compare_periods', {'name':'orders','date_col':'day','metrics':'amount','period_a':'2026-09-01~2026-09-06','period_b':'2026-09-07~2026-09-12'}, 'difference'),
])
def test_terminal_display_choice_is_not_an_obligation_or_workbench_filter(engine,streaming,tool,args,parameter):
    import json
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.workbench_view import build_workbench_view
    from tests.support.publication_runtime import _NativeProductModel,NativeRewriteModel,published_refs
    class CountOnly(_NativeProductModel):
        def chat(self,messages,system='',tools=None,**kw):
            response=super().chat(messages,system,tools,**kw)
            if 'accepted_answer_contract' in system and response.tool_calls[0].name=='submit_answer':
                from data_agent.agent.request_context import current_request_root
                self.before_submit = build_workbench_view(loop.context.analysis_state,
                    current_request=current_request_root(loop.context.analysis_state, loop.messages))
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                slots=view['product_slots']
                chosen=[slot for slot,p in slots.items() if p['kind']=='claim' and
                    (parameter=='difference' and p['label']=='amount：差值' or p['target'].get('statistic')==parameter or
                     p['target'].get('business_product',{}).get('parameters',{}).get('topn_output')==parameter)]
                assert len(chosen)==1,slots
                response.tool_calls[0].arguments['products']=chosen
            return response
    loop,_=engine;seed(loop)
    model=CountOnly('', 'orders',tool,args,[])
    loop.client=loop.auxiliary_llm_client=model
    content='只报告amount前后两期差值，不展示其他统计。' if parameter=='difference' else '只报告返回的记录数，不展示明细或合计。'
    declare_review_original(loop,original=content)
    result=list(loop.stream_turn(content)) if streaming else loop.run_turn_structured(content)
    state=loop.context.analysis_state
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    root=next(r for r in answer['source_snapshot']['requirements'] if r.get('request_root'))
    assert not root['claim_ids'] and not next(r for r in state.answer_requirements if r.get('request_root')).get('necessary_deliveries')
    assert len(published_refs(answer,'claim'))==1 and ('60' if parameter=='difference' else '12') in answer['body'],result
    assert '180' not in answer['body']
    workbench=build_workbench_view(state)
    assert {c['id'] for c in workbench['verified_conclusions']}==set(published_refs(answer,'claim'))
    receipt=next(r for r in state.tool_receipts if r['tool_name']==tool)
    from data_agent.agent.publication.products import read_products
    products,_=read_products(state,receipt)
    assert set(root['product_claim_ids'])<={c['id'] for c in products} and len(root['product_claim_ids'])>1
    assert any(p['receipt_id']==receipt['id'] and p['status']=='ready' and p['rendered_content']
        for p in model.before_submit['current_results'])
    # Current results precede publication. Once complete, the workbench reads
    # the exact accepted members; unselected products remain in the catalogue.
    assert workbench['current_results'] == []
    request=model.audit_requests[-1]
    retained=set(published_refs(answer,'claim'))
    selected_claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in retained]
    assert len(request['current_candidate']['products']) == 1
    product, = [request['products'][slot] for slot in request['current_candidate']['products']]
    source, = [c for c in request['claims'] if c['id']==product['source']]
    assert (source['label'],source['value']) == (selected_claims[0]['label'],selected_claims[0]['value'])
    assert set(request['unselected_evidence']) == {c['id'] for c in request['claims']} - {source['id']}
    assert all(set(part.get('products',[])) <= set(request['current_candidate']['products'])
               for part in request['parts'].values())
    receipts=deepcopy(state.tool_receipts)
    loop.client=loop.auxiliary_llm_client=NativeRewriteModel()
    declare_review_original(loop,original='以大白话保持原答案。')
    result=loop.run_turn_structured('以大白话保持原答案。')
    rewritten=read_answer(loop.session_id,state.accepted_answers[-1])
    assert set(published_refs(rewritten,'claim'))==retained,result
    assert state.tool_receipts==receipts and read_answer(loop.session_id,state.accepted_answers[-2])==answer


def test_independent_request_does_not_reopen_a_prior_incomplete_original(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    seed(loop)
    run(loop, '计算orders的记录数和amount合计。', [('describe_dataset', {
        'name': 'orders', 'record_count': True, 'sum_columns': []})], partial=True)
    old = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert any(o['status'] != 'answered' for o in old['requirement_outcomes'])
    run(loop, '另一个独立请求：只报告当前orders记录数。', [('describe_dataset', {
        'name': 'orders', 'record_count': True, 'sum_columns': []})])
    current = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert not {r['requirement_id'] for r in old['requirement_outcomes']} & {r['requirement_id'] for r in current['requirement_outcomes']}
    assert all(o['status'] == 'answered' for o in current['requirement_outcomes'])
    assert old == read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-2])


@pytest.mark.parametrize('streaming', [False, True])
@pytest.mark.parametrize('tool,args', [
    ('describe_dataset', {'name':'orders','record_count':True,'sum_columns':['amount']}),
    ('compare_periods', {'name':'orders','date_col':'day','metrics':'amount',
        'period_a':'2026-09-01~2026-09-06','period_b':'2026-09-07~2026-09-12'}),
    ('analyze_time_series', {'name':'orders','date_col':'day','value_col':'amount'}),
    ('create_chart', {'data':'orders','chart_type':'line','x_col':'day','y_col':'amount'}),
])
def test_exact_rewrite_reuses_all_original_native_families_without_reexecution(engine, monkeypatch, streaming, tool, args):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import NativeRewriteModel
    if tool == 'create_chart':
        from plotly.graph_objects import Figure
        def png_unavailable(*a, **kw): raise OSError('Fixed optional PNG unavailability; actual HTML remains required.')
        monkeypatch.setattr(Figure, 'to_image', png_unavailable)
    loop, _ = engine
    seed(loop)
    run(loop, '请执行orders的'+tool+'并保留原结果。', [(tool, args)])
    state = loop.context.analysis_state
    original = read_answer(loop.session_id, state.accepted_answers[-1])
    receipts = deepcopy(state.tool_receipts)
    model = NativeRewriteModel()
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop,original='以简明方式保留原结果。')
    result = list(loop.stream_turn('以简明方式保留原结果。')) if streaming else loop.run_turn_structured('以简明方式保留原结果。')
    assert len(state.accepted_answers) == 2, result
    current = read_answer(loop.session_id, state.accepted_answers[-1])
    if tool=='create_chart':
        # The original exploratory chart is not formal evidence. A rewrite
        # cannot promote it merely because its HTML exists.
        assert not original['artifact_refs'] and not current['artifact_refs']
        old_ids={r['requirement_id'] for r in original['requirement_outcomes']}
        assert all(r['status']!='answered' for r in current['requirement_outcomes']
                   if r['requirement_id'] in old_ids),current
    else:
        assert all(r['status']=='answered' for r in current['requirement_outcomes']), current
    for kind in ['claim', 'artifact', 'effect']:
        refs = {t['ref'] for t in original['render_trace'] if t['kind']==kind and t['disposition']=='accepted'}
        assert refs <= {t['ref'] for t in current['render_trace'] if t['kind']==kind and t['disposition']=='accepted'}
    assert state.tool_receipts == receipts
    assert original == read_answer(loop.session_id, state.accepted_answers[0])
    assert len(model.audit_requests) == 1


def test_derived_output_identity_is_not_an_extra_original_input_obligation(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.request_requirements import business_receipt_current
    from data_agent.agent.workbench_view import build_workbench_view
    loop, _ = engine
    frame = loop.context.workspace.get('orders').copy(); frame['group'] = 'all'
    loop.context.workspace.add('orders', frame); seed(loop)
    run(loop, '按group计算orders的amount原合计。', [('transform_data', {
        'name':'orders', 'operation':'group_aggregate','group_by':['group'],
        'aggregations':[{'column':'amount','functions':['sum']}]} )])
    state = loop.context.analysis_state
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    receipt = next(r for r in state.tool_receipts if r['tool_name']=='transform_data')
    assert len(receipt['data_identities']) == 2
    assert business_receipt_current(state, receipt)
    ids={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    assert any(c['id'] in ids and c['basis_refs'][0]['result_path']==['measurement_records']
               and c['value'][0]['amount_sum']==180 for c in answer['source_snapshot']['claims'])
    assert ids <= {c['id'] for c in build_workbench_view(state)['verified_conclusions']}

    # Additional kernel reader qualification reuses this real original child;
    # no new upload, numerical execution, user prompt or semantic audit.
    from data_agent.agent.publication.snapshots import _hypothesis_execution_context
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.source_archives import verified_child_contract_producer
    from tests.support.publication_runtime import native_tool_receipt
    from data_agent.config import get_config
    state=loop.context.analysis_state;cfg=get_config()
    old_answer_ref=deepcopy(state.accepted_answers[-1]);answer_path=cfg.sessions_resolved/loop.session_id/old_answer_ref['path'];old_answer_raw=answer_path.read_bytes()
    old_answers=deepcopy(state.accepted_answers);original_source=deepcopy(next(r for r in state.answer_requirements if r['id']==state.active_business_requirement_id))
    child=next(name for name in receipt['data_identities'] if name not in original_source['source_data_identities'])
    assert verified_child_contract_producer(loop.context,child,receipt['id'])
    counted_state=loop.context.turn_state;budget=counted_state.budget;cap=budget.max_tool_calls
    main=loop.client;audits=len(main.audit_requests);calls=list(main.calls)
    hid,registered=native_tool_receipt(loop,'automatic','propose_hypotheses',{'data':'orders','candidates':[
        {'statement':'orders原分组amount合计为180。','claim_type':'descriptive','target_metrics':['amount']}]})
    assert not hid and registered['code']=='execution_not_authorized'
    assert not state.hypothesis_sets
    # Read-only owner metadata for the kernel reader, not a registered
    # candidate or a fabricated candidate artifact. Normal M04/ABC paths own
    # candidate production and SHA qualification.
    candidate={'business_requirement_id':original_source['id'],'dataset':'orders',
        'source_data_identity':deepcopy(original_source['source_data_identities']['orders']),
        'plan_id':state.analysis_plan['id']}
    table,=[c for c in resolve_native_products(session_id=loop.session_id,receipt_id=receipt['id'])[0]
        if any(b['result_path']==['measurement_records'] for b in c['basis_refs'])]
    assert table['value'][0]['amount_sum']==180
    assert child in table['basis_refs'][0]['data_identities']
    assert loop.context.workspace_scope.phase=='synthesis'
    scope=deepcopy(vars(loop.context.workspace_scope))
    assert loop.context.workspace.list_datasets()=={} and loop.context.workspace.get('orders') is None and loop.context.workspace.get(child) is None
    projected=_hypothesis_execution_context(loop.context,candidate,[table])
    assert any(e['receipt_id']==receipt['id'] and child in e['data_identities'] for e in projected['executions'])
    assert vars(loop.context.workspace_scope)==scope
    snapshots=[p for p in (cfg.sessions_resolved/loop.session_id/'data').glob(child+'.*') if p.suffix in {'.pkl','.parquet'}]
    assert len(snapshots)==1
    original=snapshots[0];original_raw=original.read_bytes();preserved=original.with_suffix(original.suffix+'.preserved-h03');assert not preserved.exists()
    original.rename(preserved)
    try:
        with pytest.raises(ContractError) as caught:
            _hypothesis_execution_context(loop.context,candidate,[table])
        assert caught.value.code=='hypothesis_execution_context'
        assert '测量原回执的业务、来源或结果身份不符' in str(caught.value)
        assert not original.exists() and preserved.read_bytes()==original_raw
        assert vars(loop.context.workspace_scope)==scope and loop.context.workspace.get(child) is None
    finally:
        preserved.rename(original)
    assert original.read_bytes()==original_raw
    assert _hypothesis_execution_context(loop.context,candidate,[table])==projected
    assert counted_state is loop.context.turn_state and budget is counted_state.budget and budget.max_tool_calls==cap
    assert main.calls==calls and len(main.audit_requests)==audits==1
    assert state.accepted_answers==old_answers and answer_path.read_bytes()==old_answer_raw


@pytest.mark.parametrize('streaming', [False, True])
def test_same_alias_verified_reload_rebinds_the_original_business(engine, streaming, monkeypatch):
    import pandas as pd
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg = engine
    folder=cfg.workspace_resolved;folder.mkdir(parents=True,exist_ok=True)
    first_file=folder/'first.csv';new_file=folder/'new.csv'
    dates=['2026-09-01','2026-09-02']
    pd.DataFrame({'date':dates,'amount':[1,2]}).to_csv(first_file,index=False)
    pd.DataFrame({'date':dates,'amount':[3,4]}).to_csv(new_file,index=False)
    run(loop,'分析账本：报告book记录数和amount合计。',[
        ('load_data',{'source':str(first_file),'name':'book'}),
        ('start_analysis',{'datasets':['book']}),
        ('describe_dataset',{'name':'book','record_count':True,'sum_columns':['amount']})])
    state=loop.context.analysis_state;business=state.active_business_requirement_id
    original=read_answer(loop.session_id,state.accepted_answers[-1])
    before=deepcopy(next(r for r in state.answer_requirements if r['id']==business)['source_data_identities'])
    from tests.test_native_business_contracts import PublicModel
    model=PublicModel([
        ('reload_data',{'source':str(new_file),'name':'book'}),
        ('replace_current_analysis_source',{'data':'book','replacement':'book'}),
        ('describe_dataset',{'name':'book','record_count':True,'sum_columns':['amount']})])
    loop.client=loop.auxiliary_llm_client=model
    declare_review_original(loop,original='同一账本业务改用新文件，保留原接受答案。')
    result=list(loop.stream_turn('同一账本业务改用新文件，保留原接受答案。')) if streaming else loop.run_turn_structured('同一账本业务改用新文件，保留原接受答案。')
    owner=next(r for r in state.answer_requirements if r['id']==business)
    assert state.active_business_requirement_id==business, result
    assert owner['source_data_identities'] != before
    assert any(c['operation']=='replace_source' and c['data']==c['replacement']=='book' for c in owner['business_changes'])
    current=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in current['requirement_outcomes']),current
    assert '7（单位未知）' in current['body']
    assert original==read_answer(loop.session_id,state.accepted_answers[0])
    if not streaming:
        # A new exact rewrite retains the latest answer after a source change.
        # Its optional historical-route read keeps the explicit selection and
        # must reject overwritten original bytes before any archive reuse.
        from data_agent.agent.publication import source_archives
        from tests.support.publication_runtime import NativeRewriteModel
        hydrate=source_archives._hydrate_current_trust_ref
        active=[]; delegated_selections=[]; archived_reads=[]
        def observed(item, **kwargs):
            selection=kwargs.get('metadata_selection')
            if active and active[-1] is not None:
                delegated_selections.append((deepcopy(active[-1]),deepcopy(selection)))
                assert selection==active[-1]
            active.append(selection)
            try:
                if selection is not None and not archived_reads:
                    # Probe the real route reader with this actual frame's
                    # qualified selection; baseline product collection itself
                    # does not consume optional routes.
                    archived_reads.append(None)
                    old_route=next(r for r in state.route_proposals if r['dataset']=='book'
                        and r['source_binding']['data_identity']!=loop.context.workspace._publication_data_identity('book'))
                    view=observed(old_route,metadata_selection=selection)
                    archived_reads[0]=view
                    import json
                    (cfg.workspace_resolved/'actual-route-selection-probe.json').write_text(
                        json.dumps({'selection':selection,'scope':vars(loop.context.workspace_scope),'view':view},
                                   ensure_ascii=False,default=str,indent=2),encoding='utf-8')
                return hydrate(item,**kwargs)
            finally:active.pop()
        monkeypatch.setattr(source_archives,'_hydrate_current_trust_ref',observed)
        before_receipts=deepcopy(state.tool_receipts)
        latest_ref=deepcopy(state.accepted_answers[-1])
        before_raw=(cfg.sessions_resolved/loop.session_id/latest_ref['path']).read_bytes()
        class LatestBookRewrite(NativeRewriteModel):
            def chat(self,messages,system='',tools=None,**kwargs):
                import json
                from tests.support.execution_authorization import is_authorization_request,authorization_response
                from tests.support.publication_runtime import is_publication_review
                from data_agent.llm.client import Response,ToolCall
                if is_authorization_request(tools):
                    doc=json.loads(messages[-1]['content'])
                    self.authorization_requests.append(deepcopy(doc))
                    return authorization_response(doc,permitted=(),history_answer_id=latest_ref['answer_id'])
                if not is_publication_review(system):
                    view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                    if not view.get('rewrite_material'):
                        slot,=[slot for slot,aid in view['answer_slots'].items() if aid==latest_ref['answer_id']]
                        return Response(tool_calls=[ToolCall('latest-book-rewrite','rewrite_answer',
                            {'source_answer':slot,'audience':'plain','scope':'turn'})])
                    assert view['rewrite_material']['answer_id']==latest_ref['answer_id']
                return super().chat(messages,system=system,tools=tools,**kwargs)
        loop.client=loop.auxiliary_llm_client=LatestBookRewrite()
        declare_review_original(loop,original='保留原口径与结果，将最新账本答复改写为简述，不新增计算。')
        rewritten=loop.run_turn_structured('保留原口径与结果，将最新账本答复改写为简述，不新增计算。')
        latest=read_answer(loop.session_id,state.accepted_answers[-1])
        assert state.accepted_answers[-1]!=latest_ref, rewritten
        assert all(o['status']=='answered' for o in latest['requirement_outcomes'])
        assert delegated_selections and archived_reads
        assert archived_reads[0]['trust_resolution']=={
            'status':'unassessed','reason':'Original artifact bytes changed.'}
        assert state.tool_receipts==before_receipts
        assert (cfg.sessions_resolved/loop.session_id/latest_ref['path']).read_bytes()==before_raw


@pytest.mark.parametrize('changed', [False, True])
def test_same_alias_without_this_requests_verified_new_load_cannot_change_the_business(engine, changed):
    import pandas as pd
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine;seed(loop)
    run(loop,'计算orders原合计。',[('describe_dataset',{'name':'orders','sum_columns':['amount']})])
    state=loop.context.analysis_state;business=state.active_business_requirement_id
    original=read_answer(loop.session_id,state.accepted_answers[-1])
    before=deepcopy(next(r for r in state.answer_requirements if r['id']==business)['source_data_identities'])
    if changed:
        loop.context.workspace.add('orders',pd.DataFrame({'amount':[999]}))
    run(loop,'仅尝试绑定同名当前对象。',[('replace_current_analysis_source',{'data':'orders','replacement':'orders'})])
    owner=next(r for r in state.answer_requirements if r['id']==business)
    assert owner['source_data_identities']==before and not owner.get('business_changes')
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert not any(e['action']=='replace_current_analysis_source' for e in answer['source_snapshot']['effects'])
    assert original==read_answer(loop.session_id,state.accepted_answers[0])


def test_exact_execution_step_input_identity_preserves_business_scope_and_partial_gap(engine, monkeypatch, tmp_path):
    """Actual child step closure and actual incomplete method use distinct owners."""
    from tests.test_filter_scope_proof import _native_describe, _ProductViewEvidence
    from data_agent.session.task_manager import task_manager
    observations = _ProductViewEvidence(tmp_path, engine[0].session_id)
    observations.delegate(monkeypatch)
    loop, cfg, _, mean = _native_describe(engine)
    state = loop.context.analysis_state
    original = next(r for r in state.answer_requirements if r['id'] == state.active_business_requirement_id)
    business_sources = deepcopy(original['source_data_identities'])
    assert set(business_sources) == {'original'}, 'A step subject must not rewrite original business identity.'
    tasks = task_manager.list_active_for_scope(session_id=loop.session_id, project_name=loop.context.project_name or '')
    child, = [t for t in tasks if t.get('dataset_inputs') == ['native_child']]
    assert child['status'] == 'completed' and child['completed_by'] == 'verified_deliveries'
    projection = task_manager._task_delivery_projection(child)
    assert child['required_delivery_ids'] and all(projection[d]['gap'] is None for d in child['required_delivery_ids'])
    assert original['source_data_identities'] == business_sources
    observations.save('step-local-positive', task=child, projection=projection, original_business_sources=business_sources,
                      actual_child_identity=loop.context.workspace._publication_data_identity('native_child'))
    # Challenge actual task input contracts, never replace matcher/guard output.
    for key, value in [('analysis_plan_id', 'foreign-plan'), ('plan_sha256', 'sha256:' + '0' * 64), ('step_id', 'foreign-step')]:
        altered = deepcopy(child); altered[key] = value
        assert not task_manager._task_delivery_projection(altered)
    receipt = next(r for r in state.tool_receipts if r['id'] == mean['basis_refs'][0]['receipt_id'])
    original_identity = deepcopy(receipt['data_identities']['native_child'])
    try:
        receipt['data_identities']['native_child']['fingerprint'] = 'sha256:' + '0' * 64
        wrong = task_manager._task_delivery_projection(child)
        assert not wrong or not all(d in wrong and wrong[d]['gap'] is None for d in child['required_delivery_ids'])
        observations.save('step-local-wrong-receipt-identity', task=child, projection=wrong)
    finally:
        receipt['data_identities']['native_child'] = original_identity
    path = (cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']).resolve()
    assert path.is_relative_to((cfg.sessions_resolved / loop.session_id).resolve())
    before = path.read_bytes()
    try:
        path.write_bytes(before + b'\n')
        missing = task_manager._task_delivery_projection(child)
        assert not missing or not all(d in missing and missing[d]['gap'] is None for d in child['required_delivery_ids'])
        observations.save('step-local-original-digest-refusal', task=child, projection=missing)
    finally:
        path.write_bytes(before)
    assert original['source_data_identities'] == business_sources
    observations.save('step-local-original-business-preserved', original_business_sources=business_sources)
    # The selected real-resample witness asserts the actual TaskManager partial gap
    # in its original legacy-input setup; no duplicate synthesis-time metadata seed.
