"""Original requests own completion; selected methods own their real products."""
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
    from data_agent.agent.publication.runtime import read_answer
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    assert all(row['status'] == 'answered' for row in answer['requirement_outcomes'])
    assert len(state.answer_requirements) == 1
    original = state.answer_requirements[0]
    assert original['request_root'] and not original.get('necessary_deliveries')
    receipt = next(r for r in state.tool_receipts if r['tool_name'] == tool)
    assert receipt['requirement_ids'] == [original['id']]
    assert receipt['required_delivery_ids']  # execution outputs remain bound


def test_current_product_does_not_need_a_mandatory_delivery(engine):
    from data_agent.agent.publication.products import current_results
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
        products = current_results(state)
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
    from data_agent.agent.publication.runtime import read_answer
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
    result=loop.run_turn_structured('只报告当前orders记录数。')
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    root=next(r for r in answer['source_snapshot']['requirements'] if r.get('request_root'))
    assert root['claim_ids']==[] and set(root['product_claim_ids'])<=set(root['context_claim_ids'])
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
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.agent.workbench_view import build_workbench_view
    from tests.support.publication_runtime import _NativeProductModel,NativeRewriteModel,published_refs
    class CountOnly(_NativeProductModel):
        def chat(self,messages,system='',tools=None,**kw):
            response=super().chat(messages,system,tools,**kw)
            if 'accepted_answer_contract' in system and response.tool_calls[0].name=='submit_answer':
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
        for p in workbench['current_results'])
    request=model.audit_requests[-1]
    retained=set(published_refs(answer,'claim'))
    for part in request['parts']:
        assert not (set(root['product_claim_ids'])-retained).intersection(part.get('support_refs',[]))
    receipts=deepcopy(state.tool_receipts)
    loop.client=loop.auxiliary_llm_client=NativeRewriteModel()
    result=loop.run_turn_structured('以大白话保持原答案。')
    rewritten=read_answer(loop.session_id,state.accepted_answers[-1])
    assert set(published_refs(rewritten,'claim'))==retained,result
    assert state.tool_receipts==receipts and read_answer(loop.session_id,state.accepted_answers[-2])==answer


def test_independent_request_does_not_reopen_a_prior_incomplete_original(engine):
    from data_agent.agent.publication.runtime import read_answer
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
    from data_agent.agent.publication.runtime import read_answer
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
    result = list(loop.stream_turn('以简明方式保留原结果。')) if streaming else loop.run_turn_structured('以简明方式保留原结果。')
    assert len(state.accepted_answers) == 2, result
    current = read_answer(loop.session_id, state.accepted_answers[-1])
    assert all(r['status']=='answered' for r in current['requirement_outcomes']), current
    for kind in ['claim', 'artifact', 'effect']:
        refs = {t['ref'] for t in original['render_trace'] if t['kind']==kind and t['disposition']=='accepted'}
        assert refs <= {t['ref'] for t in current['render_trace'] if t['kind']==kind and t['disposition']=='accepted'}
    assert state.tool_receipts == receipts
    assert original == read_answer(loop.session_id, state.accepted_answers[0])
    assert len(model.audit_requests) == 1


def test_derived_output_identity_is_not_an_extra_original_input_obligation(engine):
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.agent.publication.requirements import business_receipt_current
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


@pytest.mark.parametrize('streaming', [False, True])
def test_same_alias_verified_reload_rebinds_the_original_business(engine, streaming):
    import pandas as pd
    from data_agent.agent.publication.runtime import read_answer
    loop,cfg = engine
    folder=cfg.workspace_resolved;folder.mkdir(parents=True,exist_ok=True)
    first_file=folder/'first.csv';new_file=folder/'new.csv'
    pd.DataFrame({'amount':[1,2]}).to_csv(first_file,index=False)
    pd.DataFrame({'amount':[3,4]}).to_csv(new_file,index=False)
    run(loop,'分析账本：报告book记录数和amount合计。',[
        ('load_data',{'source':str(first_file),'name':'book'}),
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
    result=list(loop.stream_turn('同一账本业务改用新文件，保留原接受答案。')) if streaming else loop.run_turn_structured('同一账本业务改用新文件，保留原接受答案。')
    owner=next(r for r in state.answer_requirements if r['id']==business)
    assert state.active_business_requirement_id==business, result
    assert owner['source_data_identities'] != before
    assert any(c['operation']=='replace_source' and c['data']==c['replacement']=='book' for c in owner['business_changes'])
    current=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in current['requirement_outcomes']),current
    assert '7（单位未知）' in current['body']
    assert original==read_answer(loop.session_id,state.accepted_answers[0])


@pytest.mark.parametrize('changed', [False, True])
def test_same_alias_without_this_requests_verified_new_load_cannot_change_the_business(engine, changed):
    import pandas as pd
    from data_agent.agent.publication.runtime import read_answer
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
