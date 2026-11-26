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
        batch_actions=False,product_filters=[{'kind':'artifact' if tool=='create_chart' else 'claim','tool':tool,'dataset':'orders'}], authorization_permissions='all')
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


from tests.test_trusted_publication_semantics import engine as core_engine

def test_load_is_basic_and_actual_interpretation_owns_rich_metadata(core_engine, tmp_path, monkeypatch):
    import hashlib, json
    from pathlib import Path
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.source_archives import hydrate_refs
    from tests.support.publication_runtime import kernel_request_frame
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_tool_receipt
    from data_agent.tools import data_understand, auto_insight
    from data_agent.utils import data_features
    loop, cfg = core_engine
    source = tmp_path/'requested.csv'
    source.write_text('date,amount,channel\n2026-01-01,10,a\n2026-01-02,20,b\n2026-01-03,30,a\n2026-01-04,40,b\n', encoding='utf-8')
    original = '加载 requested.csv 为 selected，再按需要解释它的字段和可用分析方法。'
    kernel_request_frame(loop, ['load_data','interpret_dataset'], original)
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import EXECUTION_DOMAINS
    methods=('load_data','interpret_dataset')
    domains=sorted({EXECUTION_DOMAINS[name] for name in methods})
    allowed={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':domains,'fields':None,'row_scope':None,'allow_derived':True} for _source_name in [str(source)]],
        'operations':domains,
        'parameter_limits':[],
        'method_limits':[{'operation':domain,'methods':[name for name in methods if EXECUTION_DOMAINS[name]==domain]}
            for domain in domains],
        'files':[{'path':str(source),'sha256':'sha256:'+hashlib.sha256(source.read_bytes()).hexdigest()}],
        'answer_refs':[],
        'output_limits':[]}
    authorize_existing_request(loop, permitted=('load_data','interpret_dataset'),
        business_scope=allowed,
        proposed=[ToolCall('first_input','load_data',{'source':str(source),'name':'selected'})])
    def no_deep_analysis(*args, **kwargs):
        pytest.fail('Loading cannot implicitly profile, interpret, inspect peer frames or scan insights.')
    with monkeypatch.context() as patch:
        patch.setattr(data_understand, '_quick_profile_result', no_deep_analysis)
        patch.setattr(data_understand, '_interpret_result', no_deep_analysis)
        patch.setattr(auto_insight, 'auto_insight_scan', no_deep_analysis)
        patch.setattr(data_features, 'detect_cross_dataset_relationships', no_deep_analysis)
        loaded, result = native_tool_receipt(loop, 'automatic', 'load_data', {'source':str(source),'name':'selected'})
    assert loaded and result['status']=='loaded'
    state=loop.context.analysis_state
    initial, = [r for r in state.dataset_contracts if r['dataset']=='selected']
    old_path=Path(initial['artifact_path']); old_raw=old_path.read_bytes()
    base=json.loads(old_raw)
    assert base['row_count']==4 and base['column_count']==3
    assert not any(base['field_roles'].values()) and not base['supported_analyses'] and not base['unsupported_analyses']
    assert not [r for r in state.route_proposals if r['dataset']=='selected']
    interpreted, payload = native_tool_receipt(loop, 'automatic', 'interpret_dataset', {'name':'selected'})
    assert interpreted and payload['data_shape']=={'rows':4,'columns':3}
    current, = [r for r in state.dataset_contracts if r['dataset']=='selected']
    assert current['id']!=initial['id'] and old_path.read_bytes()==old_raw
    assert current['source_binding']['producer_receipt_id']==interpreted
    with use_agent_context(loop.context):
        rich, = hydrate_refs([current], trust_records=True)
    assert rich['trust_resolution']['status']=='current'
    assert 'amount' in rich['field_roles']['metrics'] and rich['field_roles']['date']==['date']
    assert set(rich['supported_analyses'])>={'trend','period_compare'}
    assert [r for r in state.route_proposals if r['dataset']=='selected']
    cold=load_analysis_state(loop.session_id)
    assert [r for r in cold.dataset_contracts if r['dataset']=='selected']==[current]
    assert old_path.read_bytes()==old_raw


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
@pytest.mark.parametrize('explicit', [False, True])
def test_business_omission_and_explicit_none_preserve_actual_original_and_dispatch(core_engine, route, explicit):
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    from tests.support.publication_inputs import verified_dispatch_original
    loop, _ = core_engine
    original = '分析 orders，报告其真实记录数。'
    native_operation_request(loop, original, ['start_analysis'])
    arguments = {'datasets':['orders'], **({'obligations':None} if explicit else {})}
    receipt_id, result = native_tool_receipt(loop, route, 'start_analysis', arguments)
    assert receipt_id and result['status'] == 'started'
    assert result['original_request'] == original
    receipt = next(r for r in loop.context.analysis_state.tool_receipts if r['id'] == receipt_id)
    binding, _ = verified_dispatch_original(loop, receipt)
    assert receipt['arguments'] == arguments
    assert binding['method_parameters']['obligations'] is None
    assert not any(k in receipt for k in ('plan_id', 'step_id', 'task_id'))
    owner = next(r for r in loop.context.analysis_state.answer_requirements if r['id'] == result['business_requirement_id'])
    assert owner['original_text'] == original and set(owner['source_data_identities']) == {'orders'}
