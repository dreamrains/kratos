from tests.support.publication_runtime import native_method_call, native_method_result
from tests.support.publication_inputs import persist_original_data
"""Native statistical methods, independent oracles, and method readiness."""
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer

import json

import pandas as pd
import pytest

from tests.support.native_method_cases import (
    _ab_frame,
    _correlation_frame,
    _correlation_oracle,
    _did_frame,
    _factor_args,
    _factor_frame,
    _periods_args,
    _periods_frame,
)
from tests.support.native_publication_cases import _s1_register, _save_native_case_observation, declared_product_ids, declared_delivery_gaps
from tests.support.rendered_text import has_matrix_cell, visible_text
from tests.test_trusted_publication_semantics import engine, execute


def _declared_delivery_gap(loop, *, delivery_id=None):
    # Check the precise original delivery failure, before the request root's
    # combined evidence summary. No result or expected status is synthesized.
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.deliveries import project_deliveries
    state=loop.context.analysis_state
    claims,artifacts,gaps,_,effects=collect_products(state,loop.session_id)
    _,projection=project_deliveries(state.answer_requirements,claims,artifacts,
        effects=effects,product_gaps=gaps,state=state)
    selected=projection.values() if delivery_id is None else [projection[delivery_id]]
    statuses={p['gap']['status'] for p in selected if p['gap']}
    assert len(statuses)==1,projection
    return statuses.pop()


@pytest.mark.parametrize("method",["pearson","spearman","kendall"])
@pytest.mark.parametrize("columns",["","x,y,weak,constant,sparse,category,missing"])
def test_correlation_all_public_methods_preserve_full_matrix_and_undefined_cells(engine,method,columns):
    from data_agent.tools.registry import registry
    loop,_=engine;frame=_correlation_frame();persist_original_data(loop, "orders",frame)
    output=native_method_result(loop, "correlation_analysis",{"name":"orders","columns":columns,"method":method})
    result=json.loads(output.summary)
    names=["x","y","weak","constant","sparse"]
    assert result["columns_analyzed"]==names
    matrix=result["correlation_matrix"]
    assert set(matrix)==set(names)
    for a in names:
        assert set(matrix[a])==set(names)
        for b in names:
            assert matrix[a][b]==_correlation_oracle(frame[a],frame[b],method),(a,b,method)
            assert result["pairwise_counts"][a][b]==sum(pd.notna(x) and pd.notna(y) for x,y in zip(frame[a],frame[b]))
    assert matrix["x"]["weak"]==0 and matrix["constant"]["x"] is None
    assert result["method"]==method
    assert result["excluded_columns"]==(["category","missing"] if columns else ["category"])
    assert "NaN" not in output.summary and "Infinity" not in output.summary
    assert all(abs(r["correlation"])>0.3 for r in result["high_correlations"])
    assert any("因果" in text for text in result["limitations"])


@pytest.mark.parametrize("method",["pearson","spearman","kendall"])
def test_correlation_dispatch_receipt_matrix_answer_and_reload_keep_metrics_and_method(engine,method):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    from data_agent.agent.delivery_contracts import MINIMAL_PRODUCT_CONTRACTS
    from data_agent.tools.registry import registry
    loop,_=engine;frame=_correlation_frame();persist_original_data(loop, "orders",frame)
    from tests.support.publication_runtime import _NativeProductModel
    loop.auxiliary_llm_client=_NativeProductModel('explicit fact mechanism review',None,None,{},[], authorization_permissions='all')
    scope={"datasets":["orders"],"metrics":["x","weak","constant"],"parameters":{"correlation_method":method}}
    plan=_s1_register(loop,"交付x、weak和constant完整相关矩阵",[{"kind":"table","scope":scope}])
    rid,result=execute(loop,"correlation_analysis",{"name":"orders","columns":"x,weak,constant","method":method})
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    assert receipt['execution_binding_ref'] and set(plan['requirement_ids'])<=set(receipt['requirement_ids'])
    snap=component_snapshot(loop);host=snap.as_dict();req=host["requirements"][0]
    assert not declared_delivery_gaps(loop),req
    claims=[c for c in host["claims"] if c["id"] in declared_product_ids(host)]
    matrix=next(c for c in claims if c["basis_refs"][0]["result_path"]==["correlation_matrix"])
    assert matrix["value"]["x"]["weak"]==0 and matrix["value"]["x"]["constant"] is None
    assert matrix["unit"]=="无量纲"
    assert set(matrix["target"]["business_product"]["metrics"])=={"x","weak","constant"}
    body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1]
    stored=read_answer(loop.session_id,saved["answer_ref"])
    assert stored["body"]==body==saved["content"] and all(has_matrix_cell(body, row, column, "未知" if value is None else str(value)) for row, entries in result["correlation_matrix"].items() for column, value in entries.items())
    assert registry.capability_for("correlation_analysis")["output_contract"]==MINIMAL_PRODUCT_CONTRACTS["correlation_analysis"]


@pytest.mark.parametrize("fault",["method","metric","receipt_method","matrix_shape","coefficient_range"])
def test_correlation_wrong_method_metric_or_original_contract_cannot_complete_goal(engine,fault):
    from tests.test_r3_comparison_host_claims import _tamper
    loop,cfg=engine;persist_original_data(loop, "orders",_correlation_frame())
    scope={"datasets":["orders"],"metrics":["x","y"],"parameters":{"correlation_method":"spearman"}}
    _s1_register(loop,"交付原方法与原指标矩阵",[{"kind":"table","scope":scope}])
    args={"name":"orders","columns":"x,weak" if fault=="metric" else "x,y","method":"pearson" if fault=="method" else "spearman"}
    rid,result=execute(loop,"correlation_analysis",args)
    if fault=="receipt_method":result["method"]="pearson"
    if fault=="matrix_shape":result["correlation_matrix"]["x"].pop("y")
    if fault=="coefficient_range":result["correlation_matrix"]["x"]["y"]=2
    if fault not in {"method","metric"}:_tamper(loop,cfg,rid,result)
    req=component_snapshot(loop).as_dict()["requirements"][0]
    assert declared_delivery_gaps(loop) and _declared_delivery_gap(loop)==("not_computed" if fault=="metric" else "failed") and not declared_product_ids(component_snapshot(loop).as_dict()),req
    if fault!="metric":assert ("product_scope_mismatch" if fault=="method" else "result_contract_mismatch") in ';'.join(gap['reason'] for gap in declared_delivery_gaps(loop))


def test_correlation_unknown_method_never_silently_becomes_pearson(engine):
    from data_agent.tools.eda import correlation_analysis
    loop,_=engine
    result=json.loads(native_method_call(loop, 'correlation_analysis', "orders",method="unknown"))
    assert result["error_type"]=="invalid_tool_arguments" and "correlation_matrix" not in result


@pytest.mark.parametrize("method",["pearson","spearman","kendall"])
@pytest.mark.parametrize("values",[[1.0],[1.0,float("inf"),float("-inf"),float("nan")],[7.0,7.0]])
def test_correlation_undefined_single_column_is_unknown_not_one(engine,method,values):
    from data_agent.tools.registry import registry
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"x":values}))
    result=json.loads(native_method_result(loop, "correlation_analysis",{"name":"orders","columns":"x,x","method":method}).summary)
    assert result["columns_analyzed"]==["x"]
    assert result["correlation_matrix"]=={"x":{"x":None}}
    assert result["pairwise_counts"]["x"]["x"]==sum(pd.notna(x) and abs(x)!=float("inf") for x in values)
    assert result["high_correlations"]==[]


@pytest.mark.parametrize("missing",[(0,0),(0,1),(1,0),(1,1)])
def test_did_missing_cell_has_unknown_effect_and_no_inference_or_zero_imputation(engine,missing):
    from data_agent.tools.registry import registry
    loop,_=engine;persist_original_data(loop, "orders",_did_frame(missing=missing))
    result=json.loads(native_method_result(loop, "causal_analysis",{"name":"orders","treatment_col":"treat","outcome_col":"outcome","time_col":"period"}).summary)
    assert result["status"]=="limited" and result["reason_code"]=="missing_did_cell"
    assert result["did_effect"] is None and result["ci_95"] is None and result["p_value"] is None
    assert result["cell_counts"][f"treatment={missing[0]}_period={missing[1]}"]==0
    assert result["group_means"][f"treatment={missing[0]}_period={missing[1]}"] is None
    assert result["assumptions"]["parallel_trends"]=="unverified"


@pytest.mark.parametrize("singleton",[False,True])
def test_did_four_cell_point_estimate_and_independent_variance_oracle(engine,singleton):
    import math
    from data_agent.tools.registry import registry
    loop,_=engine;persist_original_data(loop, "orders",_did_frame(singleton=singleton))
    result=json.loads(native_method_result(loop, "causal_analysis",{"name":"orders","treatment_col":"treat","target_col":"outcome","time_col":"period"}).summary)
    assert result["did_effect"]==4 and result["treatment_diff"]==5 and result["control_diff"]==1
    assert result["assumptions"]=={"parallel_trends":"unverified","independent_groups":"unverified"}
    assert "warning" not in result  # Baseline levels do not identify a pre-trend.
    assert any("独立" in v for v in result["limitations"])
    if singleton:
        assert result["status"]=="limited" and result["reason_code"]=="insufficient_did_cell_variance"
        assert result["standard_error"] is None and result["ci_95"] is None and result["p_value"] is None and result["significant_at_005"] is None
    else:
        # Each [-1,+1] pair has sample variance 2; sum of 4 variance/n terms=4.
        assert result["standard_error"]==2 and result["ci_95"]==[.08,7.92]
        assert result["p_value"]==round(math.erfc(2/math.sqrt(2)),6)


@pytest.mark.parametrize("fault",["nonbinary_treatment","nonbinary_time","infinite_outcome","conflicting_alias"])
def test_did_rejects_inputs_that_do_not_represent_declared_binary_cells(engine,fault):
    from data_agent.tools.registry import registry
    loop,_=engine;frame=_did_frame();args={"name":"orders","treatment_col":"treat","outcome_col":"outcome","time_col":"period"}
    if fault=="nonbinary_treatment":frame.loc[0,"treat"]=2
    if fault=="nonbinary_time":
        frame["period"]=frame["period"].astype(float);frame.loc[0,"period"]=.5
    if fault=="infinite_outcome":
        frame["outcome"]=frame["outcome"].astype(float);frame.loc[0,"outcome"]=float("inf")
    if fault=="conflicting_alias":args["target_col"]="treat"
    persist_original_data(loop, "orders",frame)
    result=json.loads(native_method_result(loop, "causal_analysis",args).summary)
    assert "error" in result and "did_effect" not in result


@pytest.mark.parametrize("case",["complete","singletons","missing_cell"])
def test_did_prebound_effect_and_interval_keep_separate_answer_gaps(engine,case):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    loop,_=engine;persist_original_data(loop, "orders",_did_frame(missing=(1,1) if case=="missing_cell" else None,singleton=case=="singletons"))
    from tests.support.publication_runtime import _NativeProductModel
    loop.auxiliary_llm_client=_NativeProductModel('explicit fact mechanism review',None,None,{},[], authorization_permissions='all')
    scope={"datasets":["orders"],"metrics":["outcome"],"parameters":{"causal_method":"did"}}
    specs=[{"kind":"measurement","scope":dict(scope,quantity="value",parameters={**scope["parameters"],"causal_output":"effect"})},
           {"kind":"table","scope":dict(scope,parameters={**scope["parameters"],"causal_output":"confidence_interval"})}]
    plan=_s1_register(loop,"报告原DID点估计及95%区间，不把未知当零",specs)
    rid,result=execute(loop,"causal_analysis",{"name":"orders","treatment_col":"treat","outcome_col":"outcome","time_col":"period","method":"did"})
    snap=component_snapshot(loop);req=snap.as_dict()["requirements"][0]
    claims={c["basis_refs"][0]["result_path"][0]:c for c in snap.as_dict()["claims"] if c["id"] in declared_product_ids(snap.as_dict())}
    assert claims["did_effect"]["value"]==(None if case=="missing_cell" else 4)
    assert claims["ci_95"]["value"]==([.08,7.92] if case=="complete" else None)
    if case=="complete":assert not declared_delivery_gaps(loop)
    else:assert {gap['status'] for gap in declared_delivery_gaps(loop)}=={'evidence_insufficient'}
    body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));assert error is None
    status=loop._accepted_answer["requirement_outcomes"][0]["status"]
    assert status==({"complete":"answered","singletons":"partial","missing_cell":"evidence_insufficient"}[case])
    if case=='missing_cell':
        assert result['group_means']=={'treatment=0_period=0':10.,'treatment=0_period=1':11.,
                                      'treatment=1_period=0':20.,'treatment=1_period=1':None}
    if case!="complete":assert "未知" in body and "显著" not in body
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    accepted=read_answer(loop.session_id,load_session(loop.session_id)["messages"][-1]["answer_ref"])
    assert accepted["body"]==body and accepted["requirement_outcomes"][0]["status"]==status


@pytest.mark.parametrize("fault",["effect","p_value","variance","assumptions","metric","missing_effect","singleton_interval"])
def test_did_tampered_original_contract_never_authorizes_an_effect_or_inference(engine,fault):
    from tests.test_r3_comparison_host_claims import _tamper
    loop,cfg=engine;persist_original_data(loop, "orders",_did_frame(missing=(1,1) if fault=="missing_effect" else None,singleton=fault=="singleton_interval"))
    scope={"datasets":["orders"],"metrics":["outcome"],"quantity":"value","parameters":{"causal_method":"did","causal_output":"effect"}}
    _s1_register(loop,"交付原DID点估计",[{"kind":"measurement","scope":scope}])
    rid,result=execute(loop,"causal_analysis",{"name":"orders","treatment_col":"treat","outcome_col":"outcome","time_col":"period"})
    if fault=="effect":result["did_effect"]=999
    if fault=="p_value":result["p_value"]=0
    if fault=="variance":result["cell_variances"]["treatment=0_period=0"]=-1
    if fault=="assumptions":result["assumptions"]["parallel_trends"]="verified"
    if fault=="metric":result["outcome_col"]="other"
    if fault=="missing_effect":result["did_effect"]=-21
    if fault=="singleton_interval":result["ci_95"]=[4,4]
    _tamper(loop,cfg,rid,result)
    req=component_snapshot(loop).as_dict()["requirements"][0]
    assert not declared_product_ids(component_snapshot(loop).as_dict()) and declared_delivery_gaps(loop) and _declared_delivery_gap(loop)=="failed",req
    assert "result_contract_mismatch" in ';'.join(gap['reason'] for gap in declared_delivery_gaps(loop))


@pytest.mark.parametrize("tool",["correlation_analysis","causal_analysis","compare_periods"])
def test_method_capability_evidence_fields_exist_in_actual_result_and_contract(engine,tool):
    from data_agent.tools.registry import registry
    from data_agent.agent.delivery_contracts import MINIMAL_PRODUCT_CONTRACTS
    loop,_=engine
    if tool=="correlation_analysis":
        persist_original_data(loop, "orders",_correlation_frame());args={"name":"orders"}
    elif tool=="compare_periods":
        persist_original_data(loop, "orders",_periods_frame());args=_periods_args()
    else:
        persist_original_data(loop, "orders",_did_frame());args={"name":"orders","treatment_col":"treat","outcome_col":"outcome","time_col":"period"}
    result=json.loads(native_method_result(loop, tool,args).summary);cap=registry.capability_for(tool)
    assert set(cap['evidence_fields'])<=set(result)
    assert cap['output_contract']==MINIMAL_PRODUCT_CONTRACTS[tool]


@pytest.mark.parametrize("fault",["three_groups","unknown_method","nonfinite","bad_metric","paired_u","paired_chi2"])
def test_ab_never_ignores_groups_changes_explicit_method_or_accepts_invalid_measurements(engine,fault):
    from data_agent.tools.statistics import ab_test
    from data_agent.tools.registry import registry
    loop,_=engine;frame=_ab_frame("paired" if fault.startswith("paired_") else "independent")
    args={"name":"orders","group_col":"group","metric_col":"amount","method":"ttest"}
    if fault=="three_groups":frame=pd.concat([frame,pd.DataFrame({"group":["C","C"],"amount":[100,200]})],ignore_index=True)
    if fault=="unknown_method":args["method"]="typo"
    if fault in {"nonfinite","bad_metric"}:
        frame["amount"]=frame["amount"].astype(object);frame.loc[0,"amount"]=float("inf") if fault=="nonfinite" else "bad"
    if fault.startswith("paired_"):args.update(unit_col="unit",method="mannwhitneyu" if fault=="paired_u" else "chi2")
    persist_original_data(loop, "orders",frame)
    raw=native_method_call(loop, 'ab_test', **args) if fault=="unknown_method" else native_method_result(loop, "ab_test",args).summary
    result=json.loads(raw)
    assert "error" in result and "test" not in result and "difference" not in result


@pytest.mark.parametrize("aggregation",["sum","mean"])
def test_ab_unit_aggregation_precedes_independent_or_paired_design(aggregation):
    from data_agent.tools.statistics import _ab_test_result
    frame=_ab_frame("unpaired_units")
    result=json.loads(_ab_test_result(frame,"group","amount",method="ttest",unit_col="unit",unit_aggregation=aggregation))
    assert result["design"]=="independent" and result["analysis_unit"]=="unit"
    assert result["groups"]["A"]["n"]==result["groups"]["B"]["n"]==2
    expected=4.5 if aggregation=="sum" else 3.5
    assert result["difference"]["absolute"]==expected
    assert result["source_rows"]==6 and result["complete_case_rows"]==6


@pytest.mark.parametrize("case",["paired","one_pair","degenerate"])
def test_ab_paired_or_degenerate_sample_does_not_fabricate_inference(case):
    from data_agent.tools.statistics import _ab_test_result
    frame=_ab_frame(case)
    result=json.loads(_ab_test_result(frame,"group","amount",method="ttest",unit_col="unit" if case!="degenerate" else ""))
    assert result["difference"]["absolute"]==({"paired":3,"one_pair":1,"degenerate":1}[case])
    json.dumps(result,allow_nan=False)
    if case=="paired":
        # Differences 1,3,5: mean=3, sample variance=4, df=2.
        import math
        t=3/math.sqrt(4/3);p=1-t/math.sqrt(t*t+2)
        assert result["test"]["statistic"]==round(t,4) and result["test"]["p_value"]==round(p,6)
        assert result["difference"]["confidence_interval_95"]==[-1.9683,7.9683]
        assert result["paired_sample_size"]==3 and result["excluded_unpaired_units"]==0
        assert result["wilcoxon_signed_rank"]["p_value"]==.25  # 2/2^3 sign assignments.
    else:
        assert result["status"]=="limited" and result["test"]["p_value"] is None
        assert result["test"]["statistic"] is None and result["test"]["significant"] is None
        assert result["difference"].get("confidence_interval_95") is None
        if case=="one_pair":assert result["design"]=="paired" and result["paired_sample_size"]==1


@pytest.mark.parametrize("method",["auto","ttest","mannwhitneyu","chi2"])
def test_ab_each_public_method_has_independent_numeric_oracle_and_actual_method(method):
    import math,itertools
    from data_agent.tools.statistics import _ab_test_result
    frame=_ab_frame()
    if method=="chi2":frame=pd.DataFrame({"group":["A"]*10+["B"]*10,"amount":[0]*8+[1]*2+[0]*2+[1]*8})
    result=json.loads(_ab_test_result(frame,"group","amount",method=method))
    assert result["requested_method"]==method and result["design"]=="independent"
    assert result["metric_col"]=="amount" and result["test"]["p_value"] is not None
    if method in {"auto","ttest"}:
        assert result["method"]=="ttest" and result["difference"]["absolute"]==3
        assert result["test"]["statistic"]==round(3/math.sqrt(2/3),4)
        # Student t df=4 survival by numerical quadrature, no scipy test oracle.
        t=3/math.sqrt(2/3);steps=20000;h=t/steps
        density=lambda x: math.gamma(2.5)/(math.sqrt(4*math.pi)*math.gamma(2))*(1+x*x/4)**-2.5
        mass=h/3*(density(0)+density(t)+sum((4 if i%2 else 2)*density(i*h) for i in range(1,steps)))
        assert result["test"]["p_value"]==round(1-2*mass,6)
        assert result["test"]["difference_direction"]=="second_minus_first"
    elif method=="mannwhitneyu":
        # Complete separation: only the two extreme allocations among C(6,3).
        assert result["test"]["statistic"]==0 and result["test"]["p_value"]==round(2/math.comb(6,3),6)
    else:
        # Existing Yates correction: four cells (abs(O-E)-.5)^2/E => 5.
        assert result["test"]["statistic"]==5 and result["test"]["dof"]==1
        assert result["test"]["p_value"]==round(math.erfc(math.sqrt(5/2)),6)
        assert result["contingency_table"]=={"A":{"0":8,"1":2},"B":{"0":2,"1":8}}
    assert result["assumptions"]["random_assignment"]=="unverified"
    assert any("因果" in item for item in result["limitations"])


@pytest.mark.parametrize("case",["independent","paired","one_pair","degenerate"])
def test_ab_prebound_effect_and_inference_have_separate_business_deliveries(engine,case):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    loop,_=engine;persist_original_data(loop, "orders",_ab_frame(case))
    from tests.support.publication_runtime import _NativeProductModel
    loop.auxiliary_llm_client=_NativeProductModel('explicit fact mechanism review',None,None,{},[], authorization_permissions='all')
    params={"ab_method":"ttest"};scope={"datasets":["orders"],"metrics":["amount"]}
    specs=[{"kind":"measurement","scope":dict(scope,quantity="difference",parameters=dict(params,ab_output="difference"))},
           {"kind":"measurement","scope":dict(scope,quantity="value",parameters=dict(params,ab_output="p_value"))}]
    _s1_register(loop,"交付A/B差值和p值，保留配对与未知推断边界",specs)
    args={"name":"orders","group_col":"group","metric_col":"amount","method":"ttest"}
    if case in {"paired","one_pair"}:args["unit_col"]="unit"
    rid,result=execute(loop,"ab_test",args);snap=component_snapshot(loop);req=snap.as_dict()["requirements"][0]
    claims=[c for c in snap.as_dict()["claims"] if c["id"] in declared_product_ids(snap.as_dict())]
    assert {c["target"]["business_product"]["parameters"]["ab_output"] for c in claims}=={"difference","p_value"}
    assert all(c["target"]["business_product"]["metrics"]==["amount"] for c in claims)
    body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));assert error is None
    status="partial" if case in {"one_pair","degenerate"} else "answered"
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]==status
    if status=="partial":assert "未知" in body
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=read_answer(loop.session_id,load_session(loop.session_id)["messages"][-1]["answer_ref"])
    assert saved["body"]==body and saved["requirement_outcomes"][0]["status"]==status


@pytest.mark.parametrize("fault",["metric","method","difference","p_value","degenerate_p","wrong_goal_method","wrong_goal_metric"])
def test_ab_wrong_business_binding_or_original_contract_cannot_close_delivery(engine,fault):
    from tests.test_r3_comparison_host_claims import _tamper
    loop,cfg=engine;persist_original_data(loop, "orders",_ab_frame("degenerate" if fault=="degenerate_p" else "independent"))
    scope={"datasets":["orders"],"metrics":["cost" if fault=="wrong_goal_metric" else "amount"],"quantity":"difference","parameters":{"ab_method":"mannwhitneyu" if fault=="wrong_goal_method" else "ttest","ab_output":"difference"}}
    _s1_register(loop,"交付指定指标和方法的A/B差值",[{"kind":"measurement","scope":scope}])
    rid,result=execute(loop,"ab_test",{"name":"orders","group_col":"group","metric_col":"amount","method":"ttest"})
    if fault=="metric":result["metric_col"]="cost"
    if fault=="method":result["requested_method"]="mannwhitneyu"
    if fault=="difference":result["difference"]["absolute"]=999
    if fault=="p_value":result["test"]["p_value"]=1.5
    if fault=="degenerate_p":result["test"]["p_value"]=0
    if not fault.startswith("wrong_goal"):_tamper(loop,cfg,rid,result)
    req=component_snapshot(loop).as_dict()["requirements"][0]
    assert not declared_product_ids(component_snapshot(loop).as_dict()) and declared_delivery_gaps(loop) and _declared_delivery_gap(loop)==("not_computed" if fault=="wrong_goal_metric" else "failed"),req


@pytest.mark.parametrize("values",[[1,2,4,5],[1,1,2,2],[1,1,1,1]])
def test_ab_auto_unassessed_normality_uses_existing_rank_test_without_inventing_assumptions(engine,values):
    from data_agent.tools.statistics import ab_test
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"group":["A","A","B","B"],"amount":values}))
    result=json.loads(native_method_call(loop, 'ab_test', "orders","group","amount"))
    assert result["method"]=="mannwhitneyu" and result["requested_method"]=="auto"
    assert all(row["status"]=="unassessed" and row["p_value"] is None for row in result["normality"].values())
    assert "不足" in result["selection_reason"] and result["test"]["p_value"] is not None
    json.dumps(result,allow_nan=False)


@pytest.mark.parametrize("values,mean,std,skew,kurt,reason",[
    ([5.,5.,5.],5.,0.,None,None,"constant_sample"),
    ([1.,3.],2.,1.,0.,-2.,"insufficient_sample"),
    ([7.],7.,0.,None,None,"insufficient_sample"),
    ([None,None],None,None,None,None,"insufficient_sample"),
    ([1.,float("inf"),3.],2.,1.,0.,-2.,"insufficient_sample"),
    ([1.,2.,3.,4.],2.5,1.118,0.,-1.36,""),
])
def test_distribution_degenerate_and_finite_ranges_keep_each_actual_column(engine,values,mean,std,skew,kurt,reason):
    from data_agent.tools.eda import distribution_analysis
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"amount":pd.Series(values,dtype=float)}))
    raw=native_method_call(loop, 'distribution_analysis', "orders","amount");result=json.loads(raw)
    json.loads(raw,parse_constant=lambda value:pytest.fail("nonfinite JSON "+value))
    row=result["amount"]
    assert (row["mean"],row["std"],row["skewness"],row["kurtosis"])==(mean,std,skew,kurt)
    count=sum(v is not None and v!=float("inf") for v in values)
    audit=row["observation"]
    assert audit=={"source_rows":len(values),"missing_count":values.count(None),"excluded_nonfinite":values.count(float("inf")),"count":count}
    normality=row["normality_test"]
    assert "is_normal" not in normality and normality["reason"]==reason
    if reason:assert normality["p_value"] is None and normality["reject_normality"] is None and normality["conclusion"]=="unknown"
    else:assert normality["p_value"]==pytest.approx(.971877,abs=1e-6) and normality["reject_normality"] is False and normality["conclusion"]=="not_rejected"
    assert row["status"]==("partial" if float("inf") in values else "complete")


@pytest.mark.parametrize("columns",["missing","amount,amount","text","amount,text"])
def test_distribution_explicit_invalid_column_selection_is_rejected_as_a_whole(engine,columns):
    from data_agent.tools.eda import distribution_analysis
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"amount":[1.,2.],"text":["a","b"]}))
    result=json.loads(native_method_call(loop, 'distribution_analysis', "orders",columns))
    assert result["error_type"]=="invalid_parameter" and "amount" not in result


def test_distribution_shapiro_upper_bound_remains_unassessed_with_descriptive_values(engine):
    from data_agent.tools.eda import distribution_analysis
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"amount":range(5000)}))
    row=json.loads(native_method_call(loop, 'distribution_analysis', "orders","amount"))["amount"]
    assert row["count"]==5000 and row["mean"]==2499.5 and row["normality_test"]["reason"]=="sample_limit"
    assert row["normality_test"]["p_value"] is None


@pytest.mark.parametrize("case,expected,partial",[("single",7.,False),("missing",None,True),("nonfinite",2.,True)])
def test_distribution_actual_mean_keeps_unknown_or_excluded_scope_in_original_goal(engine,case,expected,partial):
    loop,_=engine;values={"single":[7.],"missing":[None,None],"nonfinite":[1.,float("inf"),3.]}[case]
    persist_original_data(loop, "orders",pd.DataFrame({"amount":pd.Series(values,dtype=float)}))
    _s1_register(loop,"交付amount均值",[{"kind":"measurement","scope":{"datasets":["orders"],"metrics":["amount"],"quantity":"mean"}}])
    rid,result=execute(loop,"distribution_analysis",{"name":"orders","columns":"amount"})
    host=component_snapshot(loop).as_dict();req=host["requirements"][0]
    claims=[c for c in host["claims"] if c["id"] in declared_product_ids(host)]
    assert len(claims)==1 and claims[0]["value"]==expected
    assert bool(declared_delivery_gaps(loop))==partial
    if partial:assert {gap['status'] for gap in declared_delivery_gaps(loop)}=={'evidence_insufficient'}


@pytest.mark.parametrize("fault",["count","missing","status","normality","quantile"])
def test_distribution_closed_adapter_rejects_scope_or_inference_tampering(engine,monkeypatch,tmp_path,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"amount":[1.,2.,3.,4.]}))
    rid,result=execute(loop,"distribution_analysis",{"name":"orders","columns":"amount"});original=native.load_receipt_result;mutations=[]
    def changed(**kw):
        context,receipt,result,binding=original(**kw)
        assert receipt["id"]==rid
        original_result=deepcopy(result);result=deepcopy(result);row=result["amount"]
        if fault=="count":row["count"]+=1
        elif fault=="missing":row["observation"]["missing_count"]+=1
        elif fault=="status":row["status"]="partial"
        elif fault=="quantile":row["quantiles"]["25%"]+=1
        else:row["normality_test"]["conclusion"]="normality_proven"
        assert result!=original_result
        mutations.append({"receipt_id":receipt["id"],"detail_ref":dict(receipt["detail_ref"]),"data_identities":dict(binding["data_identities"]),
            "result_sha256":binding["result_sha256"],"original_result":original_result,"mutated_result":result})
        return context,receipt,result,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    with pytest.raises(ValueError) as rejected:native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    _save_native_case_observation(tmp_path,loop,"distribution-adapter-rejection",fault=fault,mutations=mutations,
        rejected_type=type(rejected.value).__name__,rejected_code=getattr(rejected.value,"code",None))
    assert mutations, "The real original receipt must be loaded and changed before rejection."
    assert isinstance(rejected.value,ContractError) and rejected.value.code=="result_contract_mismatch"


@pytest.mark.parametrize("values,expected",[([1.,2.,3.,4.],[1.,1.75,2.5,3.25,4.]),([7.],[7.]*5),([None,None],[None]*5)])
def test_distribution_promised_five_number_summary_has_linear_quantiles_and_original_claims(engine,values,expected):
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"amount":pd.Series(values,dtype=float)}))
    rid,result=execute(loop,"distribution_analysis",{"name":"orders","columns":"amount"});row=result["amount"]
    assert row["quantile_interpolation"]=="linear"
    keys=["min","25%","50%","75%","max"]
    assert [row["quantiles"][k] for k in keys]==expected
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    for key,value in zip(keys,expected):
        claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["amount","quantiles",key])
        assert claim["value"]==value and claim["target"]["statistic"]==key and claim["target"]["deliverable"]
        assert bool(claim["target"].get("completion_gap"))==(value is None)


@pytest.mark.parametrize("args",[{"features":"amount,x"},{"features":"x,x"},{"features":"missing"},{"unit_col":"absent"},{"time_col":"absent"}])
def test_factor_explicit_leakage_duplicate_missing_columns_refuse(engine,args):
    from data_agent.tools.ml import attribution_analysis
    loop,_=engine;persist_original_data(loop, "orders",_factor_frame())
    kw=_factor_args();kw.update(args);raw=native_method_call(loop, 'attribution_analysis', **kw)
    assert "error" in json.loads(raw),raw


@pytest.mark.parametrize("case",["constant","short","collinear"])
def test_factor_undefined_inference_is_strict_unknown_with_specific_gap(engine,case):
    from data_agent.tools.ml import attribution_analysis
    loop,_=engine;persist_original_data(loop, "orders",_factor_frame(case))
    raw=native_method_call(loop, 'attribution_analysis', **_factor_args());r=json.loads(raw,parse_constant=lambda v:(_ for _ in ()).throw(ValueError(v)))
    assert r["status"]=="limited" and r["completion_gaps"] and r["claim_ceiling"]=="associational"
    if case=="constant":
        assert r["reason_code"]=="constant_target"
        assert all(row["coefficient"] is None and row["confidence_interval_95"]==[None,None] and row["p_value"] is None and row["p_value_holm"] is None and row["reliable"] is None for row in r["estimates"])
        assert all(row["pearson_r"] is None and row["p_value"] is None for row in r["bivariate_associations"])


def test_factor_original_ols_hc3_holm_vif_has_independent_balanced_oracle(engine):
    import math
    from scipy.stats import norm
    from data_agent.tools.ml import attribution_analysis
    loop,_=engine;persist_original_data(loop, "orders",_factor_frame())
    r=json.loads(native_method_call(loop, 'attribution_analysis', **_factor_args()));rows={v["feature"]:v for v in r["estimates"]}
    # Orthogonal balanced design: standardized beta=[2,3]/sqrt(14), HC3 variance=(16/13)^2/(16*14).
    se=1/(math.sqrt(16*14)*(1-3/16));critical=norm.ppf(.975)
    for col,beta in {"x":2/math.sqrt(14),"z":3/math.sqrt(14)}.items():
        assert rows[col]["coefficient"]==round(beta,8) and rows[col]["vif"]==1.
        assert rows[col]["confidence_interval_95"]==[round(beta-critical*se,8),round(beta+critical*se,8)]
        assert rows[col]["p_value"]==round(2*norm.sf(abs(beta/se)),8)
    assert rows["z"]["p_value_holm"]==round(min(1.,4*norm.sf(abs((3/math.sqrt(14))/se))),8)
    assert r["observation"]["source_rows"]==r["effective_n"]==16 and r["observation"]["excluded_rows"]==0


def test_factor_real_complete_cases_excluded_features_and_scope_metadata(engine):
    from data_agent.tools.ml import attribution_analysis
    loop,_=engine;frame=_factor_frame("scope");frame["constant"]=1.;frame["text"]="unknown";persist_original_data(loop, "orders",frame)
    r=json.loads(native_method_call(loop, 'attribution_analysis', **dict(_factor_args(unit_col="unit",time_col="time"),features="x,z,constant,text")))
    assert r["excluded_features"]=={"constant":"constant_or_non_numeric","text":"constant_or_non_numeric"}
    assert r["observation"]["effective_rows"]==16
    assert r["unit_observation"]["missing_rows"]==1 and r["unit_observation"]["distinct_units"]==8 and r["unit_observation"]["repeated_units"]==7
    assert r["time_observation"]["missing_rows"]==1 and r["time_observation"]["invalid_rows"]==1 and r["time_observation"]["valid_rows"]==14 and r["time_observation"]["distinct_times"]==2
    assert r["time_observation"]["range"]==["2026-09-01T00:00:00","2026-09-02T00:00:00"]
    assert any("未按单位聚类" in v and "时间" in v for v in r["limitations"])


def test_factor_joint_exclusions_are_disclosed_without_changing_numeric_coercion(engine):
    from data_agent.tools.ml import attribution_analysis
    loop,_=engine;frame=_factor_frame();frame["z"]=frame.z.astype(object);frame.loc[0,"x"]=None;frame.loc[1,"amount"]=float("inf");frame.loc[2,"z"]="bad";persist_original_data(loop, "orders",frame)
    r=json.loads(native_method_call(loop, 'attribution_analysis', **_factor_args()))
    assert r["observation"]["source_rows"]==16 and r["observation"]["effective_rows"]==13 and r["observation"]["excluded_rows"]==3
    assert r["observation"]["columns"]["x"]["missing_rows"]==1 and r["observation"]["columns"]["amount"]["nonfinite_rows"]==1 and r["observation"]["columns"]["z"]["non_numeric_rows"]==1
    assert r["completion_gaps"]


@pytest.mark.parametrize("fault",["coefficient","scope","parameters","ceiling","unit","pvalue"])
def test_factor_closed_adapter_rejects_forged_inference_scope_or_method(engine,monkeypatch,tmp_path,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine;persist_original_data(loop, "orders",_factor_frame())
    rid,_=execute(loop,"attribution_analysis",_factor_args(unit_col="unit",time_col="time"));original=native.load_receipt_result;mutations=[]
    def changed(**kw):
        context,receipt,r,binding=original(**kw)
        assert receipt["id"]==rid
        assert binding["data_identities"]==receipt["data_identities"]
        original_result=deepcopy(r);r=deepcopy(r)
        if fault=="coefficient":r["estimates"][0]["coefficient"]=999.
        elif fault=="scope":r.setdefault("observation",{})["effective_rows"]=999
        elif fault=="parameters":r["parameters"]["features"]=["amount"]
        elif fault=="ceiling":r["claim_ceiling"]="causal"
        elif fault=="unit":r.setdefault("unit_observation",{})["distinct_units"]=999
        else:r["estimates"][0]["p_value_holm"]=1.
        assert r!=original_result
        mutations.append({"receipt_id":receipt["id"],"detail_ref":deepcopy(receipt["detail_ref"]),
            "data_identities":deepcopy(binding["data_identities"]),"result_sha256":binding["result_sha256"],
            "original_result":original_result,"mutated_result":deepcopy(r)})
        return context,receipt,r,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    with pytest.raises(ValueError) as rejected:native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    _save_native_case_observation(tmp_path,loop,"factor-source-rejection",fault=fault,mutations=mutations,
        rejected_type=type(rejected.value).__name__,rejected_code=getattr(rejected.value,"code",None),rejected_message=str(rejected.value))
    assert mutations, "Real original result must load and the selected original field must change before rejection."
    assert isinstance(rejected.value,ContractError) and rejected.value.code=="result_contract_mismatch"


@pytest.mark.parametrize("fault",[None,"features","unit","time","metric","kind"])
def test_factor_exact_dispatch_and_business_parameters(engine,tmp_path,fault):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.rendered_text import has_record
    loop,_=engine;persist_original_data(loop, "orders",_factor_frame())
    params={"factor_features":["x","z"],"factor_unit_col":"unit","factor_time_col":"time","factor_output":"estimates"}
    if fault=="features":params["factor_features"]=["x"]
    if fault=="unit":params["factor_unit_col"]=""
    if fault=="time":params["factor_time_col"]=""
    spec={"kind":"fit" if fault=="kind" else "table","scope":{"datasets":["orders"],"metrics":["x" if fault=="metric" else "amount"],"parameters":params}}
    source_identity=loop.context.workspace._publication_data_identity("orders")
    plan=_s1_register(loop,"交付调整关联和方法边界",[spec])
    rid,result=execute(loop,"attribution_analysis",_factor_args(unit_col="unit",time_col="time"))
    snapshot=component_snapshot(loop)
    row=snapshot.as_dict()["requirements"][0]
    assert bool(declared_delivery_gaps(loop))==bool(fault),row
    host=snapshot.as_dict();receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    _save_native_case_observation(tmp_path,loop,"factor-formal",fault=fault,plan=plan,receipt=receipt,result=result,source_identity=source_identity,host=host)
    if fault is not None:
        assert not declared_product_ids(snapshot.as_dict()), "Mismatched required scope must not claim this result; other host products remain inspectable."
        return
    assert receipt["arguments"]==_factor_args(unit_col="unit",time_col="time") and receipt['execution_binding_ref'] and set(plan['requirement_ids'])<=set(receipt['requirement_ids'])
    assert receipt["data_identities"]["orders"]==source_identity
    import math
    from scipy.stats import norm
    se=1/(math.sqrt(16*14)*(1-3/16));critical=norm.ppf(.975)
    betas={"x":2/math.sqrt(14),"z":3/math.sqrt(14)}
    raw_p={feature:float(2*norm.sf(abs(beta/se))) for feature,beta in betas.items()}
    corrected={"z":min(1.,2*raw_p["z"]),"x":min(1.,max(2*raw_p["z"],raw_p["x"]))}
    expected={feature:{"coefficient":round(beta,8),"confidence_interval_95":[round(beta-critical*se,8),round(beta+critical*se,8)],
        "p_value":round(raw_p[feature],8),"p_value_holm":round(corrected[feature],8),"vif":1.,"reliable":True} for feature,beta in betas.items()}
    measured={item["feature"]:item for item in result["estimates"]}
    assert set(measured)==set(expected)
    for feature,values in expected.items():assert all(measured[feature][key]==value for key,value in values.items())
    assert result["effective_n"]==16 and result["observation"]["source_rows"]==result["observation"]["effective_rows"]==16 and result["observation"]["excluded_rows"]==0
    assert result["method_contract"]=="analysis_method_result.v1" and result["method"]=="adjusted_factor_relationships" and result["claim_ceiling"]=="associational"
    assert result["data_identity"]==source_identity and result["parameters"]=={"target":"amount","features":["x","z"],"analysis_unit":"unit","time_col":"time"}
    assert result["unit_observation"]=={"column":"unit","supplied":True,"effective_rows":16,"missing_rows":0,"distinct_units":8,"repeated_units":8,"rows_in_repeated_units":16,"used_for_grouping":False,"used_as_feature":False}
    assert result["time_observation"]=={"column":"time","supplied":True,"effective_rows":16,"missing_rows":0,"invalid_rows":0,"valid_rows":16,"distinct_times":2,"duplicate_rows":14,"range":["2026-09-01T00:00:00","2026-09-02T00:00:00"],"used_for_correlation_correction":False,"used_as_feature":False}
    result_path=["estimates"]
    required={c["id"] for c in host["claims"] if c["id"] in declared_product_ids(host)}
    products=[c for c in host["claims"] if c["id"] in required and c["basis_refs"][0]["receipt_id"]==rid and c["basis_refs"][0]["result_path"]==result_path]
    assert len(products)==1
    claim=products[0];assert claim["value"]==result[result_path[0]]
    assert claim["target"]["business_product"]["metrics"]==["amount"] and claim["target"]["business_product"]["parameters"]==params
    assert claim["basis_refs"][0]["data_identities"]["orders"]==source_identity
    assert set(result["limitations"]).issubset(claim["limitations"])
    loop.auxiliary_llm_client=_NativeProductModel("explicit factor formal mechanism review",None,None,{},[],review_proposals=plan['deliveries'], authorization_permissions='all')
    from tests.support.publication_runtime import declare_review_original
    declare_review_original(loop,original=plan['original_text'])
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    assert all(has_record(body,{"feature":feature,**{key:value for key,value in values.items() if key!="confidence_interval_95"}}) for feature,values in expected.items())
    assert all(limit in visible_text(body) for limit in result["limitations"])
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1];accepted=read_answer(loop.session_id,saved["answer_ref"])
    assert accepted["body"]==body==saved["content"] and accepted["source_snapshot"]["claims"]==host["claims"]
    assert accepted["answer_id"]==saved["answer_ref"]["answer_id"]==loop._accepted_answer["answer_id"]
    assert accepted["requirement_outcomes"][0]["status"]=="answered"
    _save_native_case_observation(tmp_path,loop,"factor-published-saved",expected=expected,answer=accepted,message=saved)


def test_factor_auto_features_and_original_ratio_identity_exclusion_remain_explicit(engine):
    from data_agent.tools.ml import attribution_analysis
    loop,_=engine;frame=_factor_frame();persist_original_data(loop, "orders",frame)
    r=json.loads(native_method_call(loop, 'attribution_analysis', "orders","amount",unit_col="unit",time_col="time"))
    assert r["parameters"]["features"]==["x","z","noise"] and r["parameters"]["target"]=="amount"
    assert len(r["bivariate_associations"])==3
    frame=pd.DataFrame({"events":[float(i*i+1) for i in range(1,17)],"users":[float(i) for i in range(1,17)]});frame["ratio"]=frame.events/frame.users
    from tests.support.source_units import changed_original_data
    from tests.support.publication_runtime import native_operation_request
    with changed_original_data(loop,'orders',frame) as current:
        native_operation_request(current,'核当前orders中ratio与events、users的数学关系；恒等构造不能解释因果。',['attribution_analysis'])
        r=json.loads(native_method_call(current,'attribution_analysis','orders','ratio',features='events,users'))
        assert r['excluded_features']['events']=='mathematical_identity_with_target' and r['completion_gaps']
        assert r['observation']['effective_rows']==16 and r['observation']['columns']['events']['used_for_filter'] is False


def test_factor_features_constant_after_joint_filter_do_not_create_nan_design(engine):
    from data_agent.tools.ml import attribution_analysis
    loop,_=engine;frame=_factor_frame();frame.loc[frame.x<0,"z"]=None;persist_original_data(loop, "orders",frame)
    r=json.loads(native_method_call(loop, 'attribution_analysis', **_factor_args()),parse_constant=lambda v:(_ for _ in ()).throw(ValueError(v)))
    assert r["excluded_features"]["x"]=="constant_after_complete_case_filter"
    assert r["observation"]["effective_rows"]==8 and r["observation"]["excluded_rows"]==8
    assert all(row["feature"]!="x" for row in r["estimates"])


@pytest.mark.parametrize("tool",["quick_profile","assess_readiness"])
@pytest.mark.parametrize("case",["empty","infinite","unused_missing"])
def test_diagnostic_does_not_assert_method_readiness_or_block_independent_columns(engine,tool,case):
    from data_agent.tools.registry import registry
    loop,_=engine
    frame=pd.DataFrame({"amount":pd.Series(dtype="float64")}) if case=="empty" else pd.DataFrame({"amount":[1.,float("inf"),3.]}) if case=="infinite" else pd.DataFrame({"amount":[10.,20.,30.],"unused":[None]*3})
    persist_original_data(loop, "orders",frame)
    result=json.loads(native_method_result(loop, tool,{"name":"orders"}).summary)
    assert result["readiness" if tool=="quick_profile" else "overall"]==("blocked" if case=="empty" else "ready_with_warnings"),result
    assert result["method_preconditions_verified"] is False
    if case=="infinite":assert result["column_diagnostics"]["amount"]["nonfinite_count"]==1
    if case=="unused_missing":assert result["column_diagnostics"]["unused"]["missing_count"]==3


def test_quick_profile_same_shape_new_version_does_not_reuse_old_missingness(engine):
    from data_agent.tools.registry import registry
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"amount":[1.,2.,3.]}))
    first=json.loads(native_method_result(loop, "quick_profile",{"name":"orders"}).summary)
    from tests.support.source_units import changed_original_data
    from tests.support.publication_runtime import native_operation_request
    with changed_original_data(loop,'orders',pd.DataFrame({'amount':[1.,None,None]})) as current:
        native_operation_request(current,'核对当前新版orders的缺失情况。',['quick_profile'])
        second=json.loads(native_method_result(current,'quick_profile',{'name':'orders'}).summary)
        assert second['columns'][0]['missing_pct']==pytest.approx(66.67)
        assert second!=first


@pytest.mark.parametrize("compact",[False,True])
def test_quick_profile_quality_counts_all_missing_columns_not_only_threshold_failures(engine,compact):
    from data_agent.tools.registry import registry
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"amount":[1.,2.,3.,None]}))
    result=json.loads(native_method_result(loop, "quick_profile",{"name":"orders","compact":compact}).summary)
    assert result["quality"]["missing"]==1,result


@pytest.mark.parametrize("tool,compact",[("quick_profile",False),("quick_profile",True),("assess_readiness",False)])
@pytest.mark.parametrize("fault",[None,"parameter","output"])
def test_diagnostic_dispatch_preserves_actual_parameters_and_output(engine,tmp_path,tool,compact,fault):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.rendered_text import has_record
    loop,_=engine
    params={"profile_compact":compact} if tool=="quick_profile" else {"readiness_intent":"classification"}
    args={"name":"orders",**({"compact":compact} if tool=="quick_profile" else {"intent":"classification"})}
    if fault=="parameter":params.update(profile_compact=not compact) if tool=="quick_profile" else params.update(readiness_intent="forecast")
    params["diagnostic_output"]="overall" if tool=="quick_profile" and fault=="output" else "readiness" if tool=="assess_readiness" and fault=="output" else "column_diagnostics"
    source_identity=loop.context.workspace._publication_data_identity("orders")
    plan=_s1_register(loop,"报告实际列级诊断，不验证方法前提",[{"kind":"table","scope":{"datasets":["orders"],"parameters":params}}])
    rid,result=execute(loop,tool,args);snapshot=component_snapshot(loop);host=snapshot.as_dict();row=host["requirements"][0]
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    _save_native_case_observation(tmp_path,loop,"diagnostic-formal-"+tool+"-"+str(compact),fault=fault,plan=plan,receipt=receipt,result=result,source_identity=source_identity,host=host)
    assert bool(declared_delivery_gaps(loop))==bool(fault),row
    if fault is not None:
        assert not declared_product_ids(snapshot.as_dict()), "Wrong diagnostic parameters/output cannot gain delivery credit."
        return
    assert receipt['execution_binding_ref'] and set(plan['requirement_ids'])<=set(receipt['requirement_ids'])
    assert receipt["arguments"]==args and receipt["data_identities"]["orders"]==source_identity
    expected={"day":{"source_rows":12,"observed_count":12,"missing_count":0,"unique_values":12,"finite_count":None,"nonfinite_count":0},
        "amount":{"source_rows":12,"observed_count":12,"missing_count":0,"unique_values":2,"finite_count":12,"nonfinite_count":0}}
    assert result["column_diagnostics"]==expected and result["method_preconditions_verified"] is False
    claims=[c for c in host["claims"] if c["id"] in declared_product_ids(host)]
    assert len(claims)==1 and claims[0]["value"]==expected
    claim=claims[0]
    assert claim["target"]["business_product"]["metrics"]==["day","amount"]
    assert claim["target"]["business_product"]["parameters"]==params
    assert claim["basis_refs"][0]["receipt_id"]==rid and claim["basis_refs"][0]["result_path"]==["column_diagnostics"]
    assert claim["basis_refs"][0]["data_identities"]["orders"]==source_identity
    assert set(result["limitations"]).issubset(claim["limitations"])
    loop.auxiliary_llm_client=_NativeProductModel('explicit diagnostic fact mechanism review',None,None,{},[],review_proposals=plan['deliveries'], authorization_permissions='all')
    from tests.support.publication_runtime import declare_review_original
    declare_review_original(loop,original=plan['original_text'])
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    assert all(has_record(body,dict({"条目":name},**values)) for name,values in expected.items())
    assert all(limit in visible_text(body) for limit in result["limitations"])
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1];accepted=read_answer(loop.session_id,saved["answer_ref"])
    assert accepted["body"]==body==saved["content"] and accepted["source_snapshot"]["claims"]==host["claims"]
    assert accepted["requirement_outcomes"][0]["status"]=="answered"
    _save_native_case_observation(tmp_path,loop,"diagnostic-published-saved-"+tool+"-"+str(compact),answer=accepted,message=saved)


@pytest.mark.parametrize("tool",["quick_profile","assess_readiness"])
@pytest.mark.parametrize("fault",["counts","readiness","method"])
def test_diagnostic_closed_source_guard_rejects_forged_counts_or_method_validation(engine,monkeypatch,tmp_path,tool,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine;rid,_=execute(loop,tool,{"name":"orders"});original=native.load_receipt_result;mutations=[]
    def changed(**kw):
        ctx,receipt,result,binding=original(**kw)
        assert receipt["id"]==rid
        original_result=deepcopy(result);result=deepcopy(result)
        if fault=="counts":result["column_diagnostics"]["amount"]["missing_count"]=99
        if fault=="readiness":result["readiness" if tool=="quick_profile" else "overall"]="blocked"
        if fault=="method":result["method_preconditions_verified"]=True
        assert result!=original_result
        mutations.append({"receipt_id":receipt["id"],"detail_ref":dict(receipt["detail_ref"]),"data_identities":dict(binding["data_identities"]),
            "result_sha256":binding["result_sha256"],"original_result":original_result,"mutated_result":result})
        return ctx,receipt,result,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    with pytest.raises(ContractError) as rejected:native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    _save_native_case_observation(tmp_path,loop,"diagnostic-source-rejection-"+tool,fault=fault,mutations=mutations,
        rejected_type=type(rejected.value).__name__,rejected_code=getattr(rejected.value,"code",None))
    assert mutations, "The real original receipt must be loaded and changed before rejection."
    assert isinstance(rejected.value,ContractError) and rejected.value.code=="result_contract_mismatch"


from tests.support.execution_authorization import business_scope as scope
from tests.support.publication_runtime import native_tool_receipt
from tests.test_trusted_publication_semantics import engine as core_engine

@pytest.mark.parametrize('fields_allowed', [True, False])
@pytest.mark.parametrize('metadata', [True, False])
@pytest.mark.parametrize('unit_column', ['PRIVATE_UNIT_FIELD_Alice', 'row'])
def test_ab_original_group_order_and_unit_footer_follow_actual_output_roles(core_engine, monkeypatch, fields_allowed, metadata, unit_column):
    import json
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication import native
    from data_agent.agent.publication.products import read_products
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    first = 'PRIVATE_GROUP_B_Alice'
    second = 'PRIVATE_GROUP_A_Alice'
    persist_original_data(loop, 'orders', pd.DataFrame({'bucket': [first] * 4 + [second] * 4, 'amount': [10.0, 10.0, 11.0, 11.0, 2.0, 2.0, 3.0, 3.0], unit_column: ['b1', 'b1', 'b2', 'b2', 'a1', 'a1', 'a2', 'a2']}))
    args = {'name': 'orders', 'group_col': 'bucket', 'metric_col': 'amount', 'method': 'ttest', 'unit_col': unit_column, 'unit_aggregation': 'sum'}
    original = 'Report the exact second-minus-first unit-aggregated difference and only permitted method information. Keep private unit and group identities out unless permitted; source group order must survive canonical JSON.'
    root = native_operation_request(loop, original, ['ab_test'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'difference', 'parameters': {'ab_method': 'ttest', 'ab_output': 'difference'}}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('inference',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': None if fields_allowed else ['amount'], 'row_scope': None, 'granularities': ['aggregate', 'metadata'] if metadata else ['aggregate']}]
    author = authorize_existing_request(loop, permitted=['ab_test'], business_scope=permission, proposed=[ToolCall('actual_ab_order', 'ab_test', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'ab_test', args)
    assert result['group_order'] == [first, second] and result['difference']['absolute'] == -16.0
    assert result['groups'][first]['mean'] == 21.0 and result['groups'][second]['mean'] == 5.0
    assert result['groups'][first]['n'] == result['groups'][second]['n'] == 2 and result['unit_aggregation'] == 'sum'
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    loader = native.load_receipt_result

    def canonicalized(**kwargs):
        context, record, payload, binding = loader(**kwargs)
        return (context, record, json.loads(json.dumps(payload, sort_keys=True)), binding)
    with monkeypatch.context() as patch:
        patch.setattr(native, 'load_receipt_result', canonicalized)
        canonical_claims, _ = native.resolve_native_products(session_id=loop.session_id, receipt_id=rid)
    canonical = next((row for row in canonical_claims if row['basis_refs'][0]['result_path'] == ['difference', 'absolute']))
    assert canonical['value'] == -16.0 and canonical['target']['ab_method']['group_order'] == [first, second]
    claims, _ = read_products(loop.context.analysis_state, receipt)
    claim, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['difference', 'absolute']]
    from data_agent.agent.execution_authorization import publication_output_scope
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions, product_detail_paths, quantity_reference_ids
    from data_agent.agent.publication.answer_references import build_reference_catalog
    output_scope = publication_output_scope(loop)
    rows = catalogue(claims, state=loop.context.analysis_state)
    assert claim['id'] not in disclosure_exclusions(*output_scope, rows, claims, [], [])
    paths = product_detail_paths(output_scope, claims, [])[claim['id']]
    base = ['target', 'ab_method']
    assert all(([*base, key] in paths for key in ('method', 'design', 'unit_aggregation')))
    assert ([*base, 'analysis_unit'] in paths) is (metadata and fields_allowed)
    assert ([*base, 'group_order', 0] in paths) is fields_allowed
    catalog = build_reference_catalog(claims)
    quantities = quantity_reference_ids(output_scope, claims, rows)
    assert any((key in quantities and row.get('claim_id') == claim['id'] and (row.get('path') == []) and (row['value'] == -16) for key, row in catalog.items()))
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)


@pytest.mark.parametrize('fields_allowed,metadata,unit_column', [(True, True, 'PRIVATE_UNIT_FIELD_Alice'), (True, False, 'row'), (False, True, 'row')])
def test_ab_original_group_order_and_unit_footer_follow_actual_output_roles_publication(core_engine, monkeypatch, fields_allowed, metadata, unit_column):
    import json
    import pandas as pd
    from contextvars import Context
    from copy import deepcopy
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime, native
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from data_agent.agent.publication.contracts import ContractError, encode
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel, expand_answer_references
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    first = 'PRIVATE_GROUP_B_Alice'
    second = 'PRIVATE_GROUP_A_Alice'
    persist_original_data(loop, 'orders', pd.DataFrame({'bucket': [first] * 4 + [second] * 4, 'amount': [10.0, 10.0, 11.0, 11.0, 2.0, 2.0, 3.0, 3.0], unit_column: ['b1', 'b1', 'b2', 'b2', 'a1', 'a1', 'a2', 'a2']}))
    args = {'name': 'orders', 'group_col': 'bucket', 'metric_col': 'amount', 'method': 'ttest', 'unit_col': unit_column, 'unit_aggregation': 'sum'}
    original = 'Report the exact second-minus-first unit-aggregated difference and only permitted method information. Keep private unit and group identities out unless permitted; source group order must survive canonical JSON.'
    root = native_operation_request(loop, original, ['ab_test'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'difference', 'parameters': {'ab_method': 'ttest', 'ab_output': 'difference'}}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('inference',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': None if fields_allowed else ['amount'], 'row_scope': None, 'granularities': ['aggregate', 'metadata'] if metadata else ['aggregate']}]
    author = authorize_existing_request(loop, permitted=['ab_test'], business_scope=permission, proposed=[ToolCall('actual_ab_order', 'ab_test', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'ab_test', args)
    assert result['group_order'] == [first, second] and result['difference']['absolute'] == -16.0
    assert result['groups'][first]['mean'] == 21.0 and result['groups'][second]['mean'] == 5.0
    assert result['groups'][first]['n'] == result['groups'][second]['n'] == 2 and result['unit_aggregation'] == 'sum'
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    loader = native.load_receipt_result

    def canonicalized(**kwargs):
        context, record, payload, binding = loader(**kwargs)
        return (context, record, json.loads(json.dumps(payload, sort_keys=True)), binding)
    with monkeypatch.context() as patch:
        patch.setattr(native, 'load_receipt_result', canonicalized)
        canonical_claims, _ = native.resolve_native_products(session_id=loop.session_id, receipt_id=rid)
    canonical = next((row for row in canonical_claims if row['basis_refs'][0]['result_path'] == ['difference', 'absolute']))
    assert canonical['value'] == -16.0 and canonical['target']['ab_method']['group_order'] == [first, second]
    claims, _ = read_products(loop.context.analysis_state, receipt)
    claim, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['difference', 'absolute']]
    runtime.publication_prompt(loop)
    read = loop._publication_runtime
    if fields_allowed and metadata:
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        host = read.snapshot.as_dict()
        mechanical = deepcopy(host)
        assert freeze_host_snapshot(**mechanical).digest == read.snapshot.digest
        for fault in ('missing', 'extra', 'bad_order', 'wrong_owner', 'bad_tool'):
            broken = deepcopy(mechanical)
            target = next((row for row in broken['claims'] if row['id'] == claim['id']))['target']
            if fault == 'missing':
                target.pop('ab_method')
            elif fault == 'extra':
                target['ab_method']['raw_note'] = 'PRIVATE_UNUSED_Alice'
            elif fault == 'bad_order':
                target['ab_method']['group_order'] = [first, first]
            elif fault == 'bad_tool':
                target['tool'] = []
            else:
                target['ranking_method'] = {}
            with pytest.raises(ContractError):
                freeze_host_snapshot(**broken)

        def wrong_order(**kwargs):
            context, record, payload, binding = loader(**kwargs)
            payload = deepcopy(payload)
            payload['group_order'].reverse()
            return (context, record, payload, binding)
        with monkeypatch.context() as patch:
            patch.setattr(native, 'load_receipt_result', wrong_order)
            with pytest.raises(ContractError) as refused:
                native.resolve_native_products(session_id=loop.session_id, receipt_id=rid)
            assert refused.value.code == 'result_contract_mismatch'
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    slot, = [slot for slot, row in expand_answer_references(json.loads(frame.view_json)).items() if row.get('kind') == 'quantity' and row.get('claim_id') == claim['id'] and (row.get('path') == [])]
    reviewer = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    reviewer.review_texts = {'The exact second-minus-first difference is -16.'}
    loop.auxiliary_llm_client = reviewer
    response = Response(tool_calls=[ToolCall('formal_ab_difference', 'submit_answer', {'products': [], 'content': [{'purpose': 'interpretation', 'runs': [{'text': 'The exact second-minus-first difference is '}, {'ref': slot, 'display': {'style': 'raw', 'decimals': 0}}, {'text': '.'}]}]})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and 'The exact second-minus-first difference is -16.' in body
    from tests.support.rendered_text import visible_text
    displayed = visible_text(body)
    assert (first in displayed and second in displayed) is fields_allowed
    if unit_column != 'row':
        assert (unit_column in displayed) is (metadata and fields_allowed)
    assert ('部分组身份／单位字段详情未获' in body) is (not fields_allowed or not metadata)
    answer = loop._accepted_answer
    paths = accepted_product_detail_paths(answer, 'claim', claim['id'])
    base = ['target', 'ab_method']
    assert [*base, 'method'] in paths and [*base, 'design'] in paths and ([*base, 'unit_aggregation'] in paths)
    assert ([*base, 'analysis_unit'] in paths) is (metadata and fields_allowed)
    assert ([*base, 'group_order', 0] in paths) is fields_allowed
    public = build_view(answer, 'turn')[0]
    if not fields_allowed:
        assert first not in encode(public) and second not in encode(public)
    if unit_column != 'row':
        assert (unit_column in visible_text(public['body'])) is (metadata and fields_allowed)
        if not (metadata and fields_allowed):
            assert unit_column not in encode(public)
    assert len(author.requests) == len(reviewer.audit_requests) == 1
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    assert read_answer(loop.session_id, reference) == answer
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    reply = next((row for row in load_session(loop.session_id)['messages'] if row.get('answer_ref') == reference))
    text = answer['body']
    displayed = visible_text(text, html=False)
    assert (first in displayed and second in displayed) is fields_allowed
    if unit_column != 'row':
        assert (unit_column in displayed) is (metadata and fields_allowed)
    assert path.read_bytes() == raw and len(author.requests) == len(reviewer.audit_requests) == 1
