from tests.support.publication_inputs import verified_dispatch_original
from tests.support.publication_inputs import persist_original_data
"""Original non-M05 capabilities through the actual public native entry.

Existing algorithm/source/permission suites remain the numerical oracle. These
cases expose lost admission across model selection, original transaction and
accepted delivery, rather than reconstructing a public plan in the fixture.
"""
from tests.support.publication_runtime import declare_review_original
import pytest

from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('tool',['ab_test','causal_analysis','forecast','classification'])
def test_internal_method_choice_is_not_a_business_confirmation_license(engine,tool):
    from data_agent.tools.registry import registry
    assert registry.get(tool).capability.requires_confirmation is False


@pytest.mark.parametrize('tool,arguments,path', [
    ('preview_data',{'n':3},['data']),
    ('quick_profile',{},['column_diagnostics']),
    ('assess_readiness',{'intent':'trend'},['column_diagnostics']),
    ('detect_data_quality',{},['issues']),
    ('suggest_column_types',{},['suggestions']),
    ('interpret_dataset',{},['columns_classified']),
    ('correlation_analysis',{'columns':'x,amount','method':'spearman'},['correlation_matrix']),
    ('analyze_time_series',{'date_col':'day','value_col':'amount'},['data_points']),
    ('forecast',{'target_col':'amount','date_col':'day','periods':3},['forecast']),
    ('classification',{'target_col':'group','features':'x','method':'logistic'},['metrics']),
    ('regression_analysis',{'target_col':'amount','features':'x','method':'linear'},['metrics']),
    ('ab_test',{'group_col':'group','metric_col':'amount','unit_col':'user_id','method':'ttest'},['groups']),
    ('causal_analysis',{'treatment_col':'treatment','outcome_col':'amount','time_col':'post'},['did_effect']),
    ('create_chart',{'data':'orders','chart_type':'line','x_col':'day','y_col':'amount'},None),
    ('top_n',{'sort_by':'amount','n':3,'columns':'x,amount'},['records']),
    ('segmentation_analysis',{'features':'x,amount','n_clusters':2},['total_samples']),
    ('cohort_analysis',{'user_col':'user_id','time_col':'day'},['cohorts']),
    ('funnel_analysis',{'mode':'aggregate','step_col':'stage','count_col':'volume','steps':'A,B,C'},['overall_conversion']),
    ('contribute_decomposition',{'metric':'amount','dimension':'group','date_col':'day',
        'period_a':'2026-09-01~2026-09-30','period_b':'2026-10-01~2026-10-30'},['total_change']),
    ('attribution_analysis',{'target_col':'amount','features':'x','unit_col':'user_id'},['effective_n']),
    ('what_if_simulation',{'metric':'amount','dimension':'group','change_pct':10},['projected']),
])
def test_original_family_selection_reaches_receipted_delivery(engine,monkeypatch,tool,arguments,path):
    import pandas as pd
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_native_business_contracts import seed
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine
    if tool=='create_chart':
        # This contract test verifies real HTML/metadata with the original
        # optional PNG failure path. It does not certify static image export.
        from plotly.graph_objects import Figure
        def png_unavailable(*args,**kwargs):raise OSError('Frozen unavailable PNG renderer; HTML/source proof remains real.')
        monkeypatch.setattr(Figure,'to_image',png_unavailable)
    frame=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=60),
        'x':range(1,61),'amount':[2*i+1 for i in range(1,61)],
        'group':[i%2 for i in range(60)],'user_id':range(60),
        'treatment':[(i//2)%2 for i in range(60)],'post':[i%2 for i in range(60)],
        'stage':['A','B','C']*20,'volume':[3,2,1]*20})
    persist_original_data(loop,'orders',frame)
    seed(loop)
    args=arguments if tool=='create_chart' else dict(name='orders',**arguments)
    class FamilyAuthor(_NativeProductModel):
        def chat(self,messages,system='',tools=None,**kwargs):
            if '</accepted_answer_contract>\n' in system and self.actions and self.actions[0][0]=='create_chart':
                from tests.support.component_drafts import model_product_slots
                import json
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                proof,=[row['ref'] for row in model_product_slots(view).values()
                        if row.get('target',{}).get('statistic')=='rows']
                self.actions[0][1]['evidence_ids']=proof
            return super().chat(messages,system=system,tools=tools,**kwargs)
    preparation=[('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})] if tool=='create_chart' else []
    if tool=='create_chart':args=dict(args,purpose='evidence')
    model=FamilyAuthor('计算原方法的完整结果','orders',tool,args,[],preparation,
        batch_actions=False,product_filters=[{'kind':'artifact' if tool=='create_chart' else 'claim','tool':tool,'dataset':'orders'}])
    loop.client=model;loop.auxiliary_llm_client=model
    declare_review_original(loop,original='请实际执行orders的'+tool+'，完整交付结果及限制。')
    from tests.support.sdk_metrics import measured_native_calls
    with measured_native_calls('family_'+tool):
        result=loop.run_turn_structured('请实际执行orders的'+tool+'，完整交付结果及限制。')
    state=loop.context.analysis_state
    assert state.accepted_answers,result
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(r['status']=='answered' for r in answer['requirement_outcomes']),answer
    receipt=next(r for r in state.tool_receipts if r['tool_name']==tool)
    dispatch,_ = verified_dispatch_original(loop,receipt)
    assert dispatch['request_requirement_id'] in dispatch['requirement_ids'] and receipt['required_delivery_ids']
    assert not {'plan_id','plan_sha256','step_id','task_id'}.intersection(receipt)
    assert 'record_analysis_plan' not in model.calls
    if tool=='create_chart':
        from data_agent.tools.registry import registry
        assert registry.get(tool).capability.output_contract['kinds']==['chart']
        artifact=next(a for a in answer['source_snapshot']['artifacts'] if a['target']['receipt_id']==receipt['id'])
        assert artifact['target']['parameters']['x_col']=='day' and artifact['target']['parameters']['y_col']=='amount'
        assert artifact['target']['data_identities']['orders']==receipt['data_identities']['orders']
        return
    claim=next(c for c in answer['source_snapshot']['claims']
        if c['basis_refs'][0]['receipt_id']==receipt['id'] and c['basis_refs'][0]['result_path']==path)
    assert claim['scope']['dataset']=='orders'
    value=claim['value']
    if tool=='preview_data':assert len(value)==3 and value[0]['amount']==3
    if tool=='correlation_analysis':assert value['x']['amount']==1.0
    if tool=='analyze_time_series':assert value==60
    if tool=='forecast':assert len(value)==3
    if tool=='regression_analysis':assert value['r2']==pytest.approx(1.0)
    if tool=='top_n':assert [r['amount'] for r in value]==[121,119,117]
    if tool in {'segmentation_analysis','attribution_analysis'}:assert value==60
    if tool=='funnel_analysis':assert value==pytest.approx(1/3,abs=.0001)
    if tool=='contribute_decomposition':assert value==1800
    if tool=='what_if_simulation':assert value['total']==4092
