from copy import deepcopy
from tests.support.publication_inputs import verified_dispatch_original
from tests.support.publication_inputs import persist_original_data, read_original_frame
from tests.support.publication_runtime import native_method_call, native_method_result
"""Native funnel, cohort, segmentation, ranking, and contribution analysis."""
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer

import json

import pandas as pd
import pytest

from tests.support.native_method_cases import (
    _cohort_axis_frame,
    _contribution_args,
    _contribution_frame,
)
from tests.support.native_publication_cases import (
    _operation_spec,
    _s1_register,
    _save_native_case_observation,
    declared_product_ids,
    declared_delivery_gaps,
)
from tests.support.rendered_text import table_rows, visible_text
from tests.test_trusted_publication_semantics import engine, execute


@pytest.mark.parametrize("window,expected",[(0,1),(2,1),(1,0)])
def test_funnel_earliest_valid_path_preserves_adjacent_window(engine,window,expected):
    loop,_=engine
    persist_original_data(loop, "orders",pd.DataFrame({"uid":[1]*3,"event":["B","A","B"],"time":["2026-01-01 09:00","2026-01-01 10:00","2026-01-01 12:00"]}))
    _,r=execute(loop,"funnel_analysis",{"name":"orders","mode":"steps","user_col":"uid","event_col":"event","time_col":"time","steps":"A,B","window_hours":window})
    assert [s["count"] for s in r["steps"]]==[1,expected]
    assert r["temporal_order_verified"] is True


@pytest.mark.parametrize("mode",["steps","aggregate","rates"])
def test_funnel_overall_uses_full_source_and_keeps_every_group(engine,mode):
    loop,_=engine
    if mode=="steps":
        rows=[{"uid":i,"event":"A","dim":"all" if i<10 else "Y"} for i in range(100)]+[{"uid":i,"event":"B","dim":"all"} for i in range(10)]
        frame=pd.DataFrame(rows);args={"user_col":"uid","event_col":"event","steps":"A,B"}
    elif mode=="aggregate":
        frame=pd.DataFrame({"step":["A","B","A","B"],"count":[10,10,90,0],"dim":["all","all","Y","Y"]});args={"step_col":"step","count_col":"count","steps":"A,B"}
    else:
        frame=pd.DataFrame({"A":[1.]*100,"B":[1.]*10+[0.]*90,"dim":["all"]*10+["Y"]*90});args={"rate_cols":"A,B"}
    persist_original_data(loop, "orders",frame)
    rid,r=execute(loop,"funnel_analysis",dict(name="orders",mode=mode,dimension="dim",**args))
    assert r["overall_conversion"]==.1 and set(r["dimension_funnels"])=={"all","Y"}
    assert r["dimension_funnels"]["all"]["overall_conversion"]==1.
    from data_agent.agent.publication.native import resolve_native_products
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    for key in ["steps","overall_conversion","dimension_funnels"]:
        assert next(c for c in claims if c["basis_refs"][0]["result_path"]==[key])["value"]==r[key]


def test_funnel_aggregate_sums_duplicate_steps_before_inferred_order(engine):
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"step":["A","A","B"],"count":[10,20,5]}))
    _,r=execute(loop,"funnel_analysis",{"name":"orders","mode":"aggregate","step_col":"step","count_col":"count"})
    assert [(s["step"],s["count"]) for s in r["steps"]]==[("A",30),("B",5)]
    assert r["step_order"]=="inferred_from_aggregate_counts"


@pytest.mark.parametrize("counts",[[-1,2],[1.5,2],[float("inf"),2]])
def test_funnel_aggregate_invalid_counts_are_rejected(engine,counts):
    from data_agent.tools.eda import funnel_analysis
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"step":["A","B"],"count":counts}))
    r=native_method_call(loop, 'funnel_analysis', "orders",mode="aggregate",step_col="step",count_col="count")
    assert isinstance(r,str) and r.startswith("Error:"),r


@pytest.mark.parametrize("counts,steps,expected",[([0,0],"A,B",[0,0]),([10],"A,B",[10,None])])
def test_funnel_missing_step_and_zero_denominator_stay_unknown(engine,counts,steps,expected):
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"step":["A","B"][:len(counts)],"count":counts}))
    parameters={'funnel_mode':'aggregate','funnel_steps':steps,'funnel_step_col':'step','funnel_count_col':'count'}
    _s1_register(loop,"交付漏斗步骤及整体比例",[
        {'kind':'table','scope':{'datasets':['orders'],'parameters':dict(parameters,funnel_output='steps')}},
        {'kind':'measurement','scope':{'datasets':['orders'],'quantity':'value',
                                     'parameters':dict(parameters,funnel_output='overall_conversion')}}])
    _,r=execute(loop,"funnel_analysis",{"name":"orders","mode":"aggregate","step_col":"step","count_col":"count","steps":steps})
    assert [s["count"] for s in r["steps"]]==expected and r["overall_conversion"] is None
    assert {gap['status'] for gap in declared_delivery_gaps(loop)}=={'evidence_insufficient'}


@pytest.mark.parametrize("values",[[80.,40.],[.4,.8],[float("inf"),.2],[-.1,0.]])
def test_funnel_rates_invalid_cumulative_proportions_refuse_without_clipping(engine,values):
    from data_agent.tools.eda import funnel_analysis
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"A":[values[0]],"B":[values[1]]}))
    r=native_method_call(loop, 'funnel_analysis', "orders",mode="rates",rate_cols="A,B")
    assert isinstance(r,str) and r.startswith("Error:"),r


def test_funnel_rates_retains_column_means_effective_counts_and_unknown_people(engine):
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"A":[.8,.6,None],"B":[.4,.2,None]}))
    _,r=execute(loop,"funnel_analysis",{"name":"orders","mode":"rates","rate_cols":"A,B"})
    assert [s["cumulative_rate"] for s in r["steps"]]==[.7,.3]
    assert [s["count"] for s in r["steps"]]==[None,None]
    assert [s["effective_n"] for s in r["steps"]]==[2,2]
    assert r["steps"][1]["step_conversion"]==pytest.approx(.3/.7,abs=1e-4)
    assert r["overall_conversion"]==pytest.approx(.3/.7,abs=1e-4)
    assert "累积率列均值之比" in " ".join(r["limitations"])


def test_funnel_without_time_only_delivers_set_containment(engine):
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"uid":[1,1],"event":["B","A"]}))
    _,r=execute(loop,"funnel_analysis",{"name":"orders","mode":"steps","user_col":"uid","event_col":"event","steps":"A,B"})
    assert [s["count"] for s in r["steps"]]==[1,1] and r["temporal_order_verified"] is False
    assert "集合包含" in " ".join(r["limitations"])


@pytest.mark.parametrize("fault",["steps","overall","dimension","parameters","temporal","operands"])
def test_funnel_closed_adapter_rejects_original_receipt_tampering(engine,monkeypatch,tmp_path,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"step":["A","B"],"count":[100,10],"dim":["X","X"]}))
    rid,_=execute(loop,"funnel_analysis",{"name":"orders","mode":"aggregate","step_col":"step","count_col":"count","steps":"A,B","dimension":"dim"});original=native.load_receipt_result;mutations=[]
    def changed(**kw):
        context,receipt,r,binding=original(**kw)
        assert receipt["id"]==rid
        original_result=deepcopy(r);r=deepcopy(r)
        if fault=="steps":r["steps"][0]["count"]=101
        elif fault=="overall":r["overall_conversion"]=1.
        elif fault=="dimension":r["dimension_funnels"]={}
        elif fault=="parameters":r["parameters"]={}
        elif fault=="operands":r['overall_operands']['denominator']=999
        else:r["temporal_order_verified"]=True
        assert r!=original_result
        mutations.append({"receipt_id":receipt["id"],"detail_ref":dict(receipt["detail_ref"]),"data_identities":dict(binding["data_identities"]),
            "result_sha256":binding["result_sha256"],"original_result":original_result,"mutated_result":r})
        return context,receipt,r,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    with pytest.raises(ValueError) as rejected:native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    _save_native_case_observation(tmp_path,loop,"funnel-adapter-rejection",fault=fault,mutations=mutations,
        rejected_type=type(rejected.value).__name__,rejected_code=getattr(rejected.value,"code",None))
    assert mutations, "The real original receipt must be loaded and changed before rejection."
    assert isinstance(rejected.value,ContractError) and rejected.value.code=="result_contract_mismatch"


def test_funnel_rates_ratio_uses_original_means_before_display_rounding(engine):
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"A":[.5],"B":[.33335]}))
    _,r=execute(loop,"funnel_analysis",{"name":"orders","mode":"rates","rate_cols":"A,B"})
    assert r["steps"][1]["step_conversion"]==r["overall_conversion"]==.6667
    assert r['overall_operands']=={'numerator':.33335,'denominator':.5}


@pytest.mark.parametrize("fault",[None,"mode","steps","column","dimension","window"])
def test_funnel_typed_delivery_requires_exact_original_business_parameters(engine,tmp_path,fault):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.rendered_text import has_record
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"step":["A","B"],"count":[100,10],"dim":["X","X"]}))
    params={"funnel_mode":"aggregate","funnel_steps":"A,B","funnel_step_col":"step","funnel_count_col":"count","funnel_dimension":"dim","funnel_window_hours":0,"funnel_output":"steps"}
    if fault:params[{"mode":"funnel_mode","steps":"funnel_steps","column":"funnel_count_col","dimension":"funnel_dimension","window":"funnel_window_hours"}[fault]]={"mode":"rates","steps":"B,A","column":"wrong","dimension":"wrong","window":1}[fault]
    identity=loop.context.workspace._publication_data_identity("orders")
    declaration=_s1_register(loop,"交付指定漏斗步骤",[{"kind":"table","scope":{"datasets":["orders"],"parameters":params}}])
    args={"name":"orders","mode":"aggregate","step_col":"step","count_col":"count","steps":"A,B","dimension":"dim"}
    rid,result=execute(loop,"funnel_analysis",args);snapshot=component_snapshot(loop);host=snapshot.as_dict();req=host["requirements"][0]
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    _save_native_case_observation(tmp_path,loop,"funnel-formal-scope",fault=fault,declaration=declaration,receipt=receipt,result=result,host=host)
    assert bool(declared_product_ids(host))==(fault is None)
    if fault is not None:
        assert not declared_product_ids(component_snapshot(loop).as_dict())
        return
    assert not declared_delivery_gaps(loop) and set(declaration['requirement_ids'])<=set(verified_dispatch_original(loop,receipt)[0]['requirement_ids'])
    assert receipt["arguments"]==args
    assert receipt["data_identities"]["orders"]==identity
    expected_steps=[{"step":"A","count":100},{"step":"B","count":10,"step_conversion":.1}]
    assert result["steps"]==expected_steps and result["overall_conversion"]==.1
    assert result["dimension_funnels"]["X"]["steps"]==expected_steps and result["dimension_funnels"]["X"]["overall_conversion"]==.1
    assert result["parameters"]=={"mode":"aggregate","user_col":"","event_col":"","time_col":"","steps":"A,B","step_col":"step","count_col":"count","rate_cols":"","dimension":"dim","window_hours":0}
    assert result["analysis_unit"]=="reported_counts" and result["temporal_order_verified"] is False
    claims=[c for c in host["claims"] if c["id"] in declared_product_ids(host)]
    assert len(claims)==1 and claims[0]["value"]==expected_steps
    claim=claims[0]
    assert claim["target"]["business_product"]["parameters"]==dict(params,funnel_user_col="",funnel_event_col="",funnel_time_col="",funnel_rate_cols="")
    assert claim["basis_refs"][0]["receipt_id"]==rid and claim["basis_refs"][0]["data_identities"]["orders"]==identity
    loop.auxiliary_llm_client=_NativeProductModel('explicit funnel fact mechanism review',None,None,{},[],review_original=declaration['original_text'],review_proposals=declaration['deliveries'], authorization_permissions='all')
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    assert has_record(body,{"step":"A","count":100}) and has_record(body,{"step":"B","count":10,"step_conversion":.1})
    assert "不证明人数去重或时间顺序" in visible_text(body)
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1];accepted=read_answer(loop.session_id,saved["answer_ref"])
    assert accepted["body"]==body==saved["content"] and accepted["source_snapshot"]["claims"]==host["claims"]
    assert accepted["requirement_outcomes"][0]["status"]=="answered"
    _save_native_case_observation(tmp_path,loop,"funnel-published-saved",answer=accepted,message=saved)


def test_funnel_all_eleven_groups_and_missing_dimension_are_retained(engine):
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"step":["A","B"]*12,"count":[10,1]*12,"dim":sum(([str(i)]*2 for i in range(11)),[])+[None,None]}))
    _,r=execute(loop,"funnel_analysis",{"name":"orders","mode":"aggregate","step_col":"step","count_col":"count","steps":"A,B","dimension":"dim"})
    assert len(r["dimension_funnels"])==12 and r["steps"][0]["count"]==120 and r["overall_conversion"]==.1


def test_cohort_complete_age_axis_distinguishes_observed_zero_and_future_unknown(engine):
    loop,_=engine;persist_original_data(loop, "orders",_cohort_axis_frame())
    _,r=execute(loop,"cohort_analysis",{"name":"orders","user_col":"user","time_col":"day"})
    assert r["age_axis"]==[0,1,2]
    assert r["cohorts"]==[
        {"cohort":"2026-01","size":2,"retention":{"month_0":100.,"month_1":0.,"month_2":50.},"user_counts":{"month_0":2,"month_1":0,"month_2":1}},
        {"cohort":"2026-02","size":1,"retention":{"month_0":100.,"month_1":0.,"month_2":None},"user_counts":{"month_0":1,"month_1":0,"month_2":None}}]
    assert r["final_month_incomplete"] is True and r["status"]=="complete"


def test_cohort_exclusion_audit_counts_union_without_losing_valid_months(engine):
    loop,_=engine;frame=_cohort_axis_frame()
    bad=pd.DataFrame({"user":[None,"u4","u5",None],"day":["2026-03-02",None,"bad-date","bad-date"]})
    persist_original_data(loop, "orders",pd.concat([frame,bad],ignore_index=True))
    _s1_register(loop,"交付留存矩阵",[{'kind':'table','scope':{'datasets':['orders'],
        'parameters':{'cohort_user_col':'user','cohort_time_col':'day','cohort_event_col':'','cohort_output':'cohorts'}}}])
    _,r=execute(loop,"cohort_analysis",{"name":"orders","user_col":"user","time_col":"day"})
    assert r["observation"]=={"source_rows":8,"effective_rows":4,"excluded_rows":4,"missing_user_rows":2,"missing_time_rows":1,"invalid_time_rows":2}
    assert r["status"]=="partial" and r["cohorts"][0]["retention"]["month_2"]==50.
    host=component_snapshot(loop).as_dict();req=host["requirements"][0]
    assert declared_product_ids(host) and {gap['status'] for gap in declared_delivery_gaps(loop)}=={'evidence_insufficient'}
    assert any(c["value"]==r["cohorts"] for c in host["claims"] if c["id"] in declared_product_ids(host))


def test_cohort_explicit_absent_event_column_refuses_without_silent_omission(engine):
    from data_agent.tools.eda import cohort_analysis
    loop,_=engine;persist_original_data(loop, "orders",_cohort_axis_frame())
    r=native_method_call(loop, 'cohort_analysis', "orders","user","day",event_col="missing")
    error=json.loads(r)
    assert error=={"error":"列不存在：missing","error_type":"column_missing","code":"column_missing",
        "path":["event_col"],"phase":"execution","fault_scope":"call","recoverability":"correct_proposal"}


def test_cohort_user_dedup_and_real_last_calendar_day_remain_original_method(engine):
    from data_agent.tools.eda import cohort_analysis
    loop,_=engine;frame=_cohort_axis_frame();frame.loc[1,"day"]="2026-03-31"
    persist_original_data(loop, "orders",pd.concat([frame,frame],ignore_index=True))
    r=json.loads(native_method_call(loop, 'cohort_analysis', "orders","user","day",event_col="type"))
    assert [row["size"] for row in r["cohorts"]]==[2,1] and r["cohorts"][0]["retention"]["month_2"]==50.
    assert r["observation"]["effective_rows"]==8 and r["final_month_incomplete"] is False
    assert r["parameters"]=={"user_col":"user","time_col":"day","event_col":"type"}


@pytest.mark.parametrize("fault",["age","count","rate","window","audit","status","parameters"])
def test_cohort_closed_adapter_rejects_matrix_scope_or_receipt_tampering(engine,monkeypatch,tmp_path,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine;persist_original_data(loop, "orders",_cohort_axis_frame())
    rid,_=execute(loop,"cohort_analysis",{"name":"orders","user_col":"user","time_col":"day"});original=native.load_receipt_result;mutations=[]
    def changed(**kw):
        context,receipt,r,binding=original(**kw)
        assert receipt["id"]==rid
        original_result=deepcopy(r);r=deepcopy(r)
        if fault=="age":r["age_axis"]=[0,2]
        elif fault=="count":r["cohorts"][0]["size"]=3
        elif fault=="rate":r["cohorts"][0]["retention"]["month_2"]=100.
        elif fault=="window":r["observation_window"]=["2026-01-01","2026-04-01"]
        elif fault=="audit":r["observation"]={}
        elif fault=="status":r["status"]="partial"
        else:r["parameters"]={"user_col":"wrong"}
        assert r!=original_result
        mutations.append({"receipt_id":receipt["id"],"detail_ref":dict(receipt["detail_ref"]),"data_identities":dict(binding["data_identities"]),
            "result_sha256":binding["result_sha256"],"original_result":original_result,"mutated_result":r})
        return context,receipt,r,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    with pytest.raises(ValueError) as rejected:native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    _save_native_case_observation(tmp_path,loop,"cohort-adapter-rejection",fault=fault,mutations=mutations,
        rejected_type=type(rejected.value).__name__,rejected_code=getattr(rejected.value,"code",None))
    assert mutations, "The real original receipt must be loaded and changed before rejection."
    assert isinstance(rejected.value,ContractError) and rejected.value.code=="result_contract_mismatch"


@pytest.mark.parametrize("fault",[None,"user","time","event"])
def test_cohort_formal_delivery_binds_exact_user_time_and_event_columns(engine,tmp_path,fault):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.rendered_text import has_record,has_pair,has_number
    loop,_=engine;persist_original_data(loop, "orders",_cohort_axis_frame())
    params={"cohort_user_col":"user","cohort_time_col":"day","cohort_event_col":"type","cohort_output":"cohorts"}
    if fault:params["cohort_"+fault+"_col"]="wrong"
    identity=loop.context.workspace._publication_data_identity("orders")
    declaration=_s1_register(loop,"交付指定留存矩阵",[{"kind":"table","scope":{"datasets":["orders"],"parameters":params}}])
    args={"name":"orders","user_col":"user","time_col":"day","event_col":"type"}
    rid,result=execute(loop,"cohort_analysis",args);snapshot=component_snapshot(loop);host=snapshot.as_dict();req=host["requirements"][0]
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    _save_native_case_observation(tmp_path,loop,"cohort-formal-scope",fault=fault,declaration=declaration,receipt=receipt,result=result,host=host)
    assert bool(declared_product_ids(host))==(fault is None)
    if fault is not None:
        assert not declared_product_ids(component_snapshot(loop).as_dict())
        return
    assert not declared_delivery_gaps(loop) and set(declaration['requirement_ids'])<=set(verified_dispatch_original(loop,receipt)[0]['requirement_ids'])
    assert receipt["arguments"]==args and receipt["data_identities"]["orders"]==identity
    expected=[{"cohort":"2026-01","size":2,"retention":{"month_0":100.,"month_1":0.,"month_2":50.},"user_counts":{"month_0":2,"month_1":0,"month_2":1}},
        {"cohort":"2026-02","size":1,"retention":{"month_0":100.,"month_1":0.,"month_2":None},"user_counts":{"month_0":1,"month_1":0,"month_2":None}}]
    assert result["cohorts"]==expected and result["age_axis"]==[0,1,2]
    assert result["parameters"]=={"user_col":"user","time_col":"day","event_col":"type"}
    assert result["analysis_unit"]=="distinct_user" and result["cohort_definition"]=="first_observed_event_month"
    assert result["observation_window"]==["2026-01-01","2026-03-01"] and result["final_month_incomplete"] is True
    claims=[c for c in host["claims"] if c["id"] in declared_product_ids(host)]
    assert len(claims)==1 and claims[0]["value"]==expected
    claim=claims[0]
    assert claim["target"]["business_product"]["parameters"]==params
    assert claim["basis_refs"][0]["receipt_id"]==rid and claim["basis_refs"][0]["data_identities"]["orders"]==identity
    assert not claim["target"].get("completion_gap"), "Future months remain unknown without inventing an incomplete observed cohort."
    loop.auxiliary_llm_client=_NativeProductModel('explicit cohort fact mechanism review',None,None,{},[],review_original=declaration['original_text'],review_proposals=declaration['deliveries'], authorization_permissions='all')
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    tables=table_rows(body)
    assert tables[0]==[["cohort","size"],["2026-01","2"],["2026-02","1"]]
    for i,row in enumerate(expected,1):
        marker="\n\n第 "+str(i)+" 项\n\n"
        assert body.count(marker)==1
        section=body.split(marker,1)[1]
        if i<len(expected):section=section.split("\n\n第 "+str(i+1)+" 项\n\n",1)[0]
        retention=section.split("retention\n\n",1)[1].split("\n\nuser\\_counts\n\n",1)[0]
        counts=section.split("\n\nuser\\_counts\n\n",1)[1]
        for key,part in [("retention",retention),("user_counts",counts)]:
            shown=table_rows(part)[0]
            assert shown[0]==["字段","原值"] and [r[0] for r in shown[1:]]==list(row[key])
            for month,value in row[key].items():
                assert has_pair(part,month,"未知") if value is None else has_number(part,month,value)
    assert all(limit in visible_text(body) for limit in ["首次观测事件不等于真实首次","不能解释为零留存","event_col仅声明事件列，不筛选事件值"])
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1];accepted=read_answer(loop.session_id,saved["answer_ref"])
    assert accepted["body"]==body==saved["content"] and accepted["source_snapshot"]["claims"]==host["claims"]
    assert accepted["requirement_outcomes"][0]["status"]=="answered"
    _save_native_case_observation(tmp_path,loop,"cohort-published-saved",answer=accepted,message=saved)


def test_cohort_all_unusable_observations_return_audited_error_without_invented_cohorts(engine):
    from data_agent.tools.eda import cohort_analysis
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"user":[None,"u1"],"day":["bad",None]}))
    r=json.loads(native_method_call(loop, 'cohort_analysis', "orders","user","day"))
    assert r["error"]=="没有可用用户与事件时间" and r["status"]=="not_computed"
    assert r["observation"]=={"source_rows":2,"effective_rows":0,"excluded_rows":2,"missing_user_rows":1,"missing_time_rows":1,"invalid_time_rows":1}
    assert "cohorts" not in r


def test_cohort_original_user_column_named_period_does_not_overwrite_entity_identity(engine):
    loop,_=engine;frame=_cohort_axis_frame().rename(columns={"user":"period"});persist_original_data(loop, "orders",frame)
    _,r=execute(loop,"cohort_analysis",{"name":"orders","user_col":"period","time_col":"day"})
    assert [row["size"] for row in r["cohorts"]]==[2,1]


@pytest.mark.parametrize("values,requested,actual",[([1.,1.,1.,1.],3,1),([1.,10.,100.],3,3),([1.,10.,None],2,2)])
def test_segmentation_actual_nonempty_clusters_unknown_std_and_scope(engine,values,requested,actual):
    from data_agent.tools.eda import segmentation_analysis
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"x":values}))
    r=json.loads(native_method_call(loop, 'segmentation_analysis', "orders","x",requested))
    assert r["requested_n_clusters"]==requested and r["n_clusters"]==actual==len(r["clusters"])
    assert all(c["size"]>0 for c in r["clusters"])
    assert sum(c["size"] for c in r["clusters"])==r["total_samples"]==sum(v is not None for v in values)
    assert all(c["profile"]["x"]["std"] is None for c in r["clusters"] if c["size"]==1)
    assert r["observation"]=={"source_rows":len(values),"effective_rows":sum(v is not None for v in values),"excluded_rows":sum(v is None for v in values),"missing_by_feature":{"x":sum(v is None for v in values)}}
    assert r["status"]=="partial" and r["analysis_unit"]=="input_record"
    assert r["parameters"]=={"features":["x"],"n_clusters":requested,"scaler":"StandardScaler","algorithm":"KMeans","random_state":42,"n_init":10}
    assert "NaN" not in json.dumps(r) and "Infinity" not in json.dumps(r)


def test_segmentation_existing_scaler_kmeans_and_original_profile_oracle(engine,monkeypatch):
    from data_agent.tools.eda import segmentation_analysis
    from sklearn.cluster import KMeans
    import numpy as np
    calls=[]
    def model(**kwargs):
        calls.append(kwargs);return KMeans(**kwargs)
    monkeypatch.setattr("sklearn.cluster.KMeans",model)
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"x":[0.,0.,10.,10.],"y":[1.,3.,11.,13.]}))
    r=json.loads(native_method_call(loop, 'segmentation_analysis', "orders"," x, y ",2))
    assert calls==[{"n_clusters":2,"random_state":42,"n_init":10}]
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.config import get_config
    receipt,=[row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='segmentation_analysis']
    stages=[{'reader':'producer','fits':len(calls)}]
    for reader in ('first_projection','repeat_projection'):
        claims,_=resolve_native_products(session_id=loop.session_id,receipt_id=receipt['id'])
        assert next(c for c in claims if c['basis_refs'][0]['result_path']==['clusters'])['value']==r['clusters']
        stages.append({'reader':reader,'fits':len(calls)})
    from contextvars import Context
    from data_agent.agent.publication.products import read_products
    cold,_=Context().run(read_products,loop.context.analysis_state,receipt)
    assert next(c for c in cold if c['basis_refs'][0]['result_path']==['clusters'])['value']==r['clusters']
    stages.append({'reader':'cold_projection','fits':len(calls)})
    (get_config().sessions_resolved/loop.session_id/'segmentation-read-counts.json').write_text(
        json.dumps(stages,ensure_ascii=False,indent=2),encoding='utf8')
    assert stages==[{'reader':reader,'fits':1} for reader in
        ('producer','first_projection','repeat_projection','cold_projection')],stages
    assert r["status"]=="complete" and r["requested_n_clusters"]==r["n_clusters"]==2
    profiles=sorted(r["clusters"],key=lambda c:c["profile"]["x"]["mean"])
    assert [(c["size"],c["percentage"],c["profile"]["x"]["mean"],c["profile"]["y"]["mean"]) for c in profiles]==[(2,50.,0.,2.),(2,50.,10.,12.)]
    assert all(c["profile"]["x"]["std"]==0. and c["profile"]["y"]["std"]==round(np.sqrt(2),4) for c in profiles)


@pytest.mark.parametrize("features,values,n",[("x,x",[1.,2.],1),("missing",[1.,2.],1),("x",["a","b"],1),("x",[float("inf"),2.],1),("x",[float("-inf"),2.],1),("",[1.,2.],1),("x",[None,None],1),("x",[1.,2.],0),("x",[1.,2.],-1),("x",[1.,2.],3)])
def test_segmentation_invalid_features_nonfinite_or_cluster_count_refuse(engine,features,values,n):
    from data_agent.tools.eda import segmentation_analysis
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"x":values}))
    r=native_method_call(loop, 'segmentation_analysis', "orders",features,n)
    if n <= 0:
        issue=json.loads(r)
        assert {key:issue[key] for key in ('code','path','phase','fault_scope','recoverability')}=={
            'code':'invalid_tool_arguments','path':['n_clusters'],'phase':'admission',
            'fault_scope':'call','recoverability':'correct_proposal'}
        assert not any(row['tool_name']=='segmentation_analysis' for row in loop.context.analysis_state.tool_receipts)
    else:
        assert r.startswith("Error:"),r


def test_segmentation_missing_scope_is_union_and_nonfinite_cannot_hide_in_dropped_row(engine):
    from data_agent.tools.eda import segmentation_analysis
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"x":[0.,10.,None,None],"y":[1.,11.,None,3.]}))
    r=json.loads(native_method_call(loop, 'segmentation_analysis', "orders","x,y",2))
    assert r["observation"]=={"source_rows":4,"effective_rows":2,"excluded_rows":2,"missing_by_feature":{"x":2,"y":1}}
    from tests.support.source_units import changed_original_data
    from tests.support.publication_runtime import native_operation_request
    with changed_original_data(loop,'orders',pd.DataFrame({'x':[0.,10.,float('inf')],'y':[1.,11.,None]})) as current:
        native_operation_request(current,'核当前orders的x、y分群；非有限数不能被缺失筛选隐藏。',['segmentation_analysis'])
        assert native_method_call(current,'segmentation_analysis','orders','x,y',2).startswith('Error:')


@pytest.mark.parametrize("fault",["size","std","actual_count","parameters","audit","status","limits"])
def test_segmentation_closed_adapter_rejects_original_profiles_scope_and_receipt_tampering(engine,monkeypatch,tmp_path,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"x":[0.,0.,10.,10.],"y":[1.,3.,11.,13.]}))
    rid,_=execute(loop,"segmentation_analysis",{"name":"orders","features":"x,y","n_clusters":2});original=native.load_receipt_result;mutations=[]
    def changed(**kw):
        context,receipt,r,binding=original(**kw)
        assert receipt["id"]==rid
        original_result=deepcopy(r);r=deepcopy(r)
        if fault=="size":r["clusters"][0]["size"]+=1
        elif fault=="std":r["clusters"][0]["profile"]["y"]["std"]=0.
        elif fault=="actual_count":r["n_clusters"]=3
        elif fault=="parameters":r["parameters"]["n_init"]=1
        elif fault=="audit":r["observation"]["excluded_rows"]=1
        elif fault=="status":r["status"]="partial"
        else:r["limitations"]=[]
        assert r!=original_result
        mutations.append({"receipt_id":receipt["id"],"detail_ref":dict(receipt["detail_ref"]),"data_identities":dict(binding["data_identities"]),
            "result_sha256":binding["result_sha256"],"original_result":original_result,"mutated_result":r})
        return context,receipt,r,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    with pytest.raises(ValueError) as rejected:native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    _save_native_case_observation(tmp_path,loop,"segmentation-adapter-rejection",fault=fault,mutations=mutations,
        rejected_type=type(rejected.value).__name__,rejected_code=getattr(rejected.value,"code",None))
    assert mutations, "The real original receipt must be loaded and changed before rejection."
    assert isinstance(rejected.value,ContractError) and rejected.value.code=="result_contract_mismatch"


@pytest.mark.parametrize("fault",[None,"features","count","metric","type"])
def test_segmentation_formal_delivery_requires_exact_features_requested_clusters_and_kind(engine,tmp_path,fault):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.rendered_text import has_record
    from decimal import Decimal
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"x":[0.,0.,10.,10.],"y":[1.,3.,11.,13.]}))
    params={"segmentation_features":["x","y"],"segmentation_n_clusters":2,"segmentation_output":"clusters"}
    scope={"datasets":["orders"],"metrics":["x","y"],"parameters":params};kind="table"
    if fault=="features":params["segmentation_features"]=["y","x"]
    elif fault=="count":params["segmentation_n_clusters"]=3
    elif fault=="metric":scope["metrics"]=["wrong"]
    elif fault=="type":kind="measurement";scope["quantity"]="value"
    identity=loop.context.workspace._publication_data_identity("orders")
    declaration=_s1_register(loop,"交付指定特征和请求簇数的分群",[{"kind":kind,"scope":scope}])
    args={"name":"orders","features":"x,y","n_clusters":2}
    rid,result=execute(loop,"segmentation_analysis",args);snapshot=component_snapshot(loop);host=snapshot.as_dict();req=host["requirements"][0]
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    _save_native_case_observation(tmp_path,loop,"segmentation-formal-scope",fault=fault,declaration=declaration,receipt=receipt,result=result,host=host)
    assert bool(declared_product_ids(host))==(fault is None)
    if fault is not None:
        assert not declared_product_ids(component_snapshot(loop).as_dict())
        return
    assert not declared_delivery_gaps(loop) and set(declaration['requirement_ids'])<=set(verified_dispatch_original(loop,receipt)[0]['requirement_ids'])
    assert receipt["arguments"]==args and receipt["data_identities"]["orders"]==identity
    clusters=result["clusters"]
    expected=[{"size":2,"percentage":50.,"profile":{"x":{"mean":0.,"std":0.},"y":{"mean":2.,"std":1.4142}}},
        {"size":2,"percentage":50.,"profile":{"x":{"mean":10.,"std":0.},"y":{"mean":12.,"std":1.4142}}}]
    ordered=sorted(clusters,key=lambda c:c["profile"]["x"]["mean"])
    assert [{k:c[k] for k in ("size","percentage","profile")} for c in ordered]==expected
    assert result["requested_n_clusters"]==result["n_clusters"]==2 and result["total_samples"]==sum(c["size"] for c in clusters)==4
    assert result["parameters"]=={"features":["x","y"],"n_clusters":2,"scaler":"StandardScaler","algorithm":"KMeans","random_state":42,"n_init":10}
    assert result["analysis_unit"]=="input_record" and result["status"]=="complete"
    claims=[c for c in host["claims"] if c["id"] in declared_product_ids(host)]
    assert len(claims)==1 and claims[0]["value"]==clusters
    claim=claims[0]
    assert claim["target"]["business_product"]["parameters"]==params and claim["target"]["business_product"]["metrics"]==["x","y"]
    assert claim["basis_refs"][0]["receipt_id"]==rid and claim["basis_refs"][0]["data_identities"]["orders"]==identity
    loop.auxiliary_llm_client=_NativeProductModel('explicit segmentation fact mechanism review',None,None,{},[],review_original=declaration['original_text'],review_proposals=declaration['deliveries'], authorization_permissions='all')
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    cluster_trace=body
    outer=table_rows(cluster_trace)[0]
    assert set(outer[0])=={"cluster_id","percentage","size"} and len(outer)==len(clusters)+1
    source_by_id={c["cluster_id"]:c for c in clusters}
    assert len(source_by_id)==len(clusters)
    displayed_ids=[];display_profiles=[]
    for i,shown in enumerate(outer[1:],1):
        cid=int(shown[outer[0].index("cluster_id")]);assert Decimal(shown[outer[0].index("cluster_id")])==cid and cid in source_by_id
        cluster=source_by_id[cid];displayed_ids.append(cid)
        assert Decimal(shown[outer[0].index("size")])==cluster["size"] and Decimal(shown[outer[0].index("percentage")])==Decimal(str(cluster["percentage"]))
        marker="\n\n第 "+str(i)+" 项\n\n"
        assert cluster_trace.count(marker)==1
        section=cluster_trace.split(marker,1)[1]
        if i<len(clusters):section=section.split("\n\n第 "+str(i+1)+" 项\n\n",1)[0]
        profile=section.split("profile\n\n",1)[1]
        shown_profile=table_rows(profile)[0]
        assert set(shown_profile[0])=={"条目","mean","std"} and len(shown_profile)==3
        assert {r[shown_profile[0].index("条目")] for r in shown_profile[1:]}=={"x","y"}
        for feature,stats in cluster["profile"].items():assert has_record(profile,{"条目":feature,"mean":stats["mean"],"std":stats["std"]})
        display_profiles.append({"cluster_id":cid,"profile":profile})
    assert len(set(displayed_ids))==len(clusters) and set(displayed_ids)==set(source_by_id)
    assert all(limit in visible_text(body) for limit in ["簇编号只是当前模型标签，不代表业务等级","不证明记录等于独立用户","ddof=1样本标准差"])
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1];accepted=read_answer(loop.session_id,saved["answer_ref"])
    assert accepted["body"]==body==saved["content"] and accepted["source_snapshot"]["claims"]==host["claims"]
    assert accepted["requirement_outcomes"][0]["status"]=="answered"
    _save_native_case_observation(tmp_path,loop,"segmentation-published-saved",answer=accepted,message=saved,display_profiles=display_profiles)


def test_segmentation_storage_validation_without_raw_grant_does_not_expose_frame(engine):
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"x":[1.,2.,10.,11.]}))
    rid,r=execute(loop,"segmentation_analysis",{"name":"orders","features":"x","n_clusters":2})
    loop._auto_save();loop._reset_turn_tracking()
    boundary=WorkspaceScopeSnapshot(phase="idle",session_id=loop.session_id,allowed_datasets=frozenset())
    with loop.context.bind_workspace_scope(boundary):
        assert loop.context.workspace.get("orders") is None
        claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in claims if c["basis_refs"][0]["result_path"]==["clusters"])==r["clusters"]
        assert loop.context.workspace.get("orders") is None


@pytest.mark.parametrize("args",[{"n":-1},{"n":0},{"n":True},{"n":1.5},{"columns":"missing"},{"columns":"id,missing"},{"columns":"id,id"},{"sort_by":"missing"}])
def test_topn_invalid_requested_range_or_columns_refuse_without_derived_object(engine,args):
    from data_agent.tools.eda import top_n
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"id":["A","B","C","D"],"amount":[1.,2.,3.,4.]}))
    result=native_method_call(loop, 'top_n', "orders",save_as="ranked",**args)
    if 'n' in args:
        issue=json.loads(result)
        assert {key:issue[key] for key in ('code','path','phase','fault_scope','recoverability')}=={
            'code':'invalid_tool_arguments','path':['n'],'phase':'admission',
            'fault_scope':'call','recoverability':'correct_proposal'}
        assert not any(row['tool_name']=='top_n' for row in loop.context.analysis_state.tool_receipts)
    else:
        assert result.startswith("Error:"),result
    assert loop.context.workspace.get("ranked") is None


@pytest.mark.parametrize("ascending,columns,n,ids",[(False,"",2,["D","C"]),(True,"id,amount",2,["A","B"]),(False,"id",10,["D","C","B","A"])])
def test_topn_original_values_actual_sort_scope_and_real_derived_table(engine,ascending,columns,n,ids):
    from data_agent.tools.eda import top_n
    loop,_=engine;amount=[.123456789012345,.223456789012345,.323456789012345,.423456789012345]
    persist_original_data(loop, "orders",pd.DataFrame({"id":["A","B","C","D"],"amount":amount}))
    r=json.loads(native_method_call(loop, 'top_n', "orders",n=n,ascending=ascending,columns=columns,save_as="ranked"))
    assert [row["id"] for row in r["records"]]==ids
    assert r["sort_by"]=="amount" and r["ascending"] is ascending and r["n"]==len(ids)
    assert r["parameters"]=={"sort_by":"amount","ascending":ascending,"n":n,"columns":columns.split(",") if columns else ["id","amount"]}
    assert r["observation"]=={"source_rows":4,"returned_rows":len(ids)}
    if columns!="id":assert r["records"][0]["amount"]==amount[0 if ascending else 3]
    derived=read_original_frame(loop,"ranked");assert derived.to_dict("records")==r["records"]
    assert loop.context.workspace._publication_data_identity("ranked")["parent_version_ids"]==[loop.context.workspace._publication_data_identity("orders")["version_id"]]


@pytest.mark.parametrize("fault",["records","n","sort","direction","parameters"])
def test_topn_closed_adapter_rejects_ranking_receipt_tampering(engine,monkeypatch,tmp_path,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"amount":[.123456789012345,.423456789012345]}))
    rid,_=execute(loop,"top_n",{"name":"orders","sort_by":"amount","n":1});original=native.load_receipt_result;mutations=[]
    def changed(**kw):
        context,receipt,r,binding=original(**kw)
        assert receipt["id"]==rid
        original_result=deepcopy(r);r=deepcopy(r)
        if fault=="records":r["records"][0]["amount"]=0
        elif fault=="n":r["n"]=99
        elif fault=="sort":r["sort_by"]="other"
        elif fault=="direction":r["ascending"]=True
        else:r.setdefault("parameters",{})["n"]=99
        assert r!=original_result
        mutations.append({"receipt_id":receipt["id"],"detail_ref":dict(receipt["detail_ref"]),"data_identities":dict(binding["data_identities"]),
            "result_sha256":binding["result_sha256"],"original_result":original_result,"mutated_result":r})
        return context,receipt,r,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    with pytest.raises(ValueError) as rejected:native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    _save_native_case_observation(tmp_path,loop,"topn-adapter-rejection",fault=fault,mutations=mutations,
        rejected_type=type(rejected.value).__name__,rejected_code=getattr(rejected.value,"code",None))
    assert mutations, "The real original receipt must be loaded and changed before rejection."
    assert isinstance(rejected.value,ContractError) and rejected.value.code=="result_contract_mismatch"


@pytest.mark.parametrize("fault",[None,"sort","direction","n","columns","metric","kind"])
def test_topn_exact_delivery_parameters_do_not_match_other_rankings(engine,tmp_path,fault):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.rendered_text import has_record
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"id":["A","B"],"amount":[1.,2.]}))
    params={"topn_sort_by":"amount","topn_ascending":False,"topn_n":1,"topn_columns":["id","amount"],"topn_output":"records"}
    scope={"datasets":["orders"],"metrics":["id","amount"],"parameters":params};kind="table"
    if fault=="sort":params["topn_sort_by"]="id"
    elif fault=="direction":params["topn_ascending"]=True
    elif fault=="n":params["topn_n"]=2
    elif fault=="columns":params["topn_columns"]=["amount","id"]
    elif fault=="metric":scope["metrics"]=["other"]
    elif fault=="kind":kind="measurement";scope["quantity"]="value"
    identity=loop.context.workspace._publication_data_identity("orders")
    declaration=_s1_register(loop,"交付当前原值排行",[{"kind":kind,"scope":scope}])
    args={"name":"orders","n":1}
    rid,result=execute(loop,"top_n",args);snapshot=component_snapshot(loop);host=snapshot.as_dict();req=host["requirements"][0]
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    _save_native_case_observation(tmp_path,loop,"topn-formal-scope",fault=fault,declaration=declaration,receipt=receipt,result=result,host=host)
    assert bool(declared_product_ids(host))==(fault is None)
    assert not host["effects"]
    if fault is not None:
        assert not declared_product_ids(component_snapshot(loop).as_dict())
        return
    assert not declared_delivery_gaps(loop) and set(declaration['requirement_ids'])<=set(verified_dispatch_original(loop,receipt)[0]['requirement_ids'])
    assert receipt["arguments"]==args and receipt["data_identities"]["orders"]==identity
    assert result["records"]==[{"id":"B","amount":2.}] and result["n"]==1
    assert result["parameters"]=={"sort_by":"amount","ascending":False,"n":1,"columns":["id","amount"]}
    assert result["observation"]=={"source_rows":2,"returned_rows":1}
    claims=[c for c in host["claims"] if c["id"] in declared_product_ids(host)]
    assert len(claims)==1 and claims[0]["value"]==[{"id":"B","amount":2.}]
    assert claims[0]["target"]["business_product"]["parameters"]==params
    assert claims[0]["basis_refs"][0]["receipt_id"]==rid and claims[0]["basis_refs"][0]["data_identities"]["orders"]==identity
    loop.auxiliary_llm_client=_NativeProductModel('explicit TopN fact mechanism review',None,None,{},[],review_original=declaration['original_text'],review_proposals=declaration['deliveries'], authorization_permissions='all')
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    shown=table_rows(body)[0]
    assert shown[0]==["id","amount"] and len(shown)==2 and has_record(body,{"id":"B","amount":2.})
    assert "降序" in body and "请求前 1 条记录" in body
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1];accepted=read_answer(loop.session_id,saved["answer_ref"])
    assert accepted["body"]==body==saved["content"] and accepted["source_snapshot"]["claims"]==host["claims"]
    assert accepted["requirement_outcomes"][0]["status"]=="answered"
    _save_native_case_observation(tmp_path,loop,"topn-published-saved",answer=accepted,message=saved)


@pytest.mark.parametrize("fault",[None,"parent","missing_predispatch","changed_object","foreign_session"])
def test_topn_real_operation_effect_validates_new_object_parent_parameters_and_permissions(engine,monkeypatch,tmp_path,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    from tests.support.publication_runtime import _NativeProductModel
    loop,_=engine;args={"name":"orders","sort_by":"amount","n":2,"save_as":"ranked"}
    source_identity=loop.context.workspace._publication_data_identity("orders")
    declaration=_s1_register(loop,"只保存指定排行新表",[_operation_spec("top_n",args,["orders"])])
    rid,result=execute(loop,"top_n",args);receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    before_receipt=deepcopy(receipt);before_child=loop.context.workspace._publication_data_identity("ranked")
    parent_aliases_receipt_source=receipt["operation_binding"]["source_data_identities"]["orders"] is receipt["data_identities"]["orders"]
    if fault=="parent":receipt["operation_binding"]["source_data_identities"]["orders"]["version_id"]="foreign"
    elif fault=="missing_predispatch":receipt.pop("operation_binding",None)
    elif fault=="changed_object":
        from tests.support.source_units import external_source_write
        loop.prepare_for_bound_upload();external_source_write(loop, "ranked",pd.DataFrame({"amount":[-1.]}))
    after_receipt=deepcopy(receipt);after_child=loop.context.workspace._publication_data_identity("ranked")
    if fault=="changed_object":
        from data_agent.session.workspace import _read_persisted_snapshot
        changed_info,changed_frame=_read_persisted_snapshot(loop.session_id,"ranked")
        after_child=changed_info['data_identity']
        assert changed_frame['amount'].tolist()==[-1.]
    from data_agent.agent import operation_effects
    original_loader=operation_effects.load_receipt_result;load_attempts=[]
    def observe_load(**kwargs):
        observation={"arguments":dict(kwargs),"returned":False};load_attempts.append(observation)
        try:loaded=original_loader(**kwargs)
        except ValueError as exc:
            observation.update(raised_type=type(exc).__name__,raised_code=getattr(exc,"code",None),raised_message=str(exc));raise
        _,actual_receipt,actual_result,binding=loaded
        observation.update(returned=True,receipt_id=actual_receipt["id"],detail_ref=dict(actual_receipt["detail_ref"]),
            result_sha256=binding["result_sha256"],data_identities=deepcopy(binding["data_identities"]),actual_result=deepcopy(actual_result))
        return loaded
    monkeypatch.setattr(operation_effects,"load_receipt_result",observe_load)
    if fault:
        with pytest.raises(ValueError) as rejected:resolve_operation_effect(session_id="foreign" if fault=="foreign_session" else loop.session_id,receipt_id=rid)
        _save_native_case_observation(tmp_path,loop,"topn-operation-rejection",fault=fault,before_receipt=before_receipt,after_receipt=after_receipt,
            before_child=before_child,after_child=after_child,parent_aliases_receipt_source=parent_aliases_receipt_source,load_attempts=load_attempts,
            rejected_type=type(rejected.value).__name__,rejected_code=getattr(rejected.value,"code",None),rejected_message=str(rejected.value))
        assert load_attempts and load_attempts[0]["arguments"]["receipt_id"]==rid
        if fault=="foreign_session":
            assert not load_attempts[0]["returned"] and isinstance(rejected.value,ContractError) and rejected.value.code=="result_session"
        elif fault=="missing_predispatch":
            assert before_receipt.get("operation_binding") and "operation_binding" not in after_receipt
            assert not load_attempts[0]["returned"] and isinstance(rejected.value,ContractError) and rejected.value.code=="execution_parameter_binding"
        elif fault=="changed_object":
            assert before_child!=after_child and after_child["version_id"]!=before_child["version_id"]
            assert not load_attempts[0]["returned"] and getattr(rejected.value,"code",None) is None and "earlier data version" in str(rejected.value)
        else:
            assert before_receipt["operation_binding"]["source_data_identities"]["orders"]["version_id"]!="foreign"
            assert after_receipt["operation_binding"]["source_data_identities"]["orders"]["version_id"]=="foreign"
            if load_attempts[0]["returned"]:assert isinstance(rejected.value,ContractError) and rejected.value.code=="operation_parent"
            else:
                assert after_receipt["data_identities"]["orders"]["version_id"]==("foreign" if parent_aliases_receipt_source else source_identity["version_id"])
                assert isinstance(rejected.value,ContractError) and rejected.value.code=="execution_parameter_binding"
    else:
        effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
        assert effect["object"]["identity"]==loop.context.workspace._publication_data_identity("ranked")
        snapshot=component_snapshot(loop);host=snapshot.as_dict();req=host["requirements"][0]
        assert not declared_delivery_gaps(loop) and declared_product_ids(host, 'effect')=={effect['id']} and not declared_product_ids(host)
        assert load_attempts and load_attempts[0]["returned"]
        assert set(declaration['requirement_ids'])<=set(verified_dispatch_original(loop,receipt)[0]['requirement_ids']) and receipt["arguments"]==args
        assert effect["receipt_id"]==rid and effect["object"]["name"]=="ranked" and effect["permission_scope"]=="current_request_dataset"
        assert effect["before"]["source_data_identities"]["orders"]==source_identity and effect["object"]["identity"]["parent_version_ids"]==[source_identity["version_id"]]
        assert len(result["records"])==2 and [r["amount"] for r in result["records"]]==[20,20] and result["observation"]=={"source_rows":12,"returned_rows":2}
        from data_agent.agent.publication.facts import load_receipt_result
        assert load_receipt_result(session_id=loop.session_id,receipt_id=rid)[2]==result
        assert loop.context.workspace._publication_persisted_identity_matches("ranked",effect["object"]["identity"])
        loop.auxiliary_llm_client=_NativeProductModel('explicit TopN effect mechanism review',None,None,{},[],review_original=declaration['original_text'],review_proposals=declaration['deliveries'], authorization_permissions='all')
        body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
        assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered" and "操作完成" in body and "ranked" in visible_text(body)
        assert any(t.get("kind")=="effect" and t.get("ref")==effect["id"] and t.get("disposition")=="accepted" for t in loop._accepted_answer["render_trace"])
        assert persist_component_answer(loop,{"role":"assistant"},body) is None
        saved=load_session(loop.session_id)["messages"][-1];accepted=read_answer(loop.session_id,saved["answer_ref"])
        assert accepted["body"]==body==saved["content"] and accepted["source_snapshot"]["effects"]==host["effects"]
        assert accepted["requirement_outcomes"][0]["status"]=="answered"
        _save_native_case_observation(tmp_path,loop,"topn-operation-published-saved",answer=accepted,message=saved,effect=effect,load_attempts=load_attempts)


def test_topn_operation_without_new_target_refuses_and_collision_keeps_original(engine):
    from data_agent.agent.operation_contracts import operation_spec
    from data_agent.tools.eda import top_n
    loop,_=engine
    with pytest.raises(ValueError):operation_spec("top_n",{"name":"orders","n":1})
    before=loop.context.workspace._publication_data_identity("orders")
    r=json.loads(native_method_call(loop, 'top_n', "orders",sort_by="amount",n=1,save_as="orders"));assert "error" in r
    assert loop.context.workspace._publication_data_identity("orders")==before


def test_topn_missing_values_and_dates_preserve_original_sort_and_unknown_serialization(engine):
    from data_agent.tools.eda import top_n
    loop,_=engine;persist_original_data(loop, "orders",pd.DataFrame({"amount":[None,0.,.423456789012345],"day":pd.to_datetime([None,"2026-10-01","2026-10-02"])}))
    r=json.loads(native_method_call(loop, 'top_n', "orders",n=10))
    assert [row["amount"] for row in r["records"]]==[.423456789012345,0.,None]
    assert r["records"][0]["day"]=="2026-10-02T00:00:00" and r["records"][-1]["day"] is None
    assert r["observation"]=={"source_rows":3,"returned_rows":3}


@pytest.mark.parametrize("case,expected,parts",[("regular",15.,{"A":5.,"B":10.}),("new",50.,{"A":5.,"B":45.}),("gone",-50.,{"A":-30.,"B":-20.})])
def test_contribution_mean_observed_weighted_terms_never_fabricate_absent_group_mean(engine,case,expected,parts):
    from data_agent.tools.eda import contribute_decomposition
    loop,_=engine;persist_original_data(loop, "orders",_contribution_frame(case))
    r=native_method_call(loop, 'contribute_decomposition', **_contribution_args()).data;rows={row["value"]:row for row in r["decomposition"]}
    assert r["total_change"]==expected and {k:v["contribution"] for k,v in rows.items()}==parts
    assert sum(v["contribution"] for v in rows.values())==expected
    assert r["period_a"]["rows"]==(1 if case=="new" else 2) and r["period_b"]["rows"]==(1 if case=="gone" else 2)
    if case=="new":assert rows["B"]["period_a_mean"] is None and rows["B"]["weight_a"]==0 and rows["B"]["count_a"]==0
    if case=="gone":assert rows["B"]["period_b_mean"] is None and rows["B"]["weight_b"]==0 and rows["B"]["count_b"]==0
    assert r["percentage_denominators"]=={"contribution_pct":"abs(total_change)","total_change_pct":"abs(period_a.value)"}


@pytest.mark.parametrize("aggregation",["sum","mean"])
def test_contribution_real_exclusion_union_and_period_counts_are_visible(engine,aggregation):
    from data_agent.tools.eda import contribute_decomposition
    loop,_=engine;persist_original_data(loop, "orders",_contribution_frame("missing"))
    r=native_method_call(loop, 'contribute_decomposition', **_contribution_args(aggregation)).data
    assert r["observation"]=={"source_rows":7,"effective_rows":4,"excluded_rows":3,"missing_time":1,"invalid_time":1,"missing_metric":1,"missing_dimension":1,"outside_period_rows":0,"overlap_rows":0}
    assert r["status"]=="partial" and r["period_a"]["rows"]==r["period_b"]["rows"]==2
    assert sum(row["count_a"] for row in r["decomposition"])==2
    assert sum(row["count_b"] for row in r["decomposition"])==2
    assert r["total_change"]==(30. if aggregation=="sum" else 15.)
    assert any("因果" in v for v in r["limitations"])


@pytest.mark.parametrize("fault",["mean","contribution","counts","scope","parameters","denominator","actual_window","reference_date","boolean_count"])
def test_contribution_closed_adapter_rejects_original_measurement_range_or_method_tampering(engine,monkeypatch,tmp_path,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError,encode
    loop,_=engine;persist_original_data(loop, "orders",_contribution_frame("new"))
    rid,_=execute(loop,"contribute_decomposition",_contribution_args());original=native.load_receipt_result;mutations=[]
    def changed(**kw):
        context,receipt,r,binding=original(**kw)
        assert receipt["id"]==rid
        assert binding["data_identities"]==receipt["data_identities"]
        original_result=deepcopy(r);r=deepcopy(r)
        if fault=="mean":next(row for row in r["decomposition"] if row["value"]=="B")["period_a_mean"]=0.
        elif fault=="contribution":r["decomposition"][0]["contribution"]=999.
        elif fault=="counts":r["decomposition"][0]["count_a"]=99
        elif fault=="scope":r.setdefault("observation",{})["effective_rows"]=999
        elif fault=="parameters":r.setdefault("parameters",{})["agg_func"]="sum"
        elif fault=="actual_window":r['period_a']['range'][1]='2026-09-02'
        elif fault=="reference_date":r['reference_date']='2030-01-01T00:00:00'
        elif fault=="boolean_count":r['period_a']['rows']=True
        else:r["percentage_denominators"]={}
        assert encode(r)!=encode(original_result)
        mutations.append({"receipt_id":receipt["id"],"detail_ref":deepcopy(receipt["detail_ref"]),
            "data_identities":deepcopy(binding["data_identities"]),"result_sha256":binding["result_sha256"],
            "original_result":original_result,"mutated_result":deepcopy(r)})
        return context,receipt,r,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    with pytest.raises(ValueError) as rejected:native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    _save_native_case_observation(tmp_path,loop,"contribution-source-rejection",fault=fault,mutations=mutations,
        rejected_type=type(rejected.value).__name__,rejected_code=getattr(rejected.value,"code",None),rejected_message=str(rejected.value))
    assert mutations, "Real original result must load and the selected original field must change before rejection."
    assert isinstance(rejected.value,ContractError) and rejected.value.code=="result_contract_mismatch"


@pytest.mark.parametrize("fault",[None,"dimension","aggregation","date","window","metric","kind"])
def test_contribution_exact_business_window_dimension_and_aggregation_binding(engine,tmp_path,fault):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.rendered_text import has_record
    loop,_=engine;persist_original_data(loop, "orders",_contribution_frame())
    params={"decomposition_dimension":"group","decomposition_aggregation":"mean","decomposition_date_col":"day","period_a":"2026-09-01~2026-09-01","period_b":"2026-10-01~2026-10-01","decomposition_output":"decomposition"}
    scope={"datasets":["orders"],"metrics":["amount"],"parameters":params};kind="table"
    if fault=="dimension":params["decomposition_dimension"]="other"
    elif fault=="aggregation":params["decomposition_aggregation"]="sum"
    elif fault=="date":params["decomposition_date_col"]="other_day"
    elif fault=="window":params["period_a"]="2026-09-01~2026-09-02"
    elif fault=="metric":scope["metrics"]=["other"]
    elif fault=="kind":kind="measurement";scope["quantity"]="value"
    source_identity=loop.context.workspace._publication_data_identity("orders")
    declaration=_s1_register(loop,"交付指定原窗口的均值贡献分解",[{"kind":kind,"scope":scope}])
    rid,result=execute(loop,"contribute_decomposition",_contribution_args())
    snapshot=component_snapshot(loop)
    req=snapshot.as_dict()["requirements"][0];assert bool(declared_product_ids(snapshot.as_dict()))==(fault is None)
    host=snapshot.as_dict();receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    _save_native_case_observation(tmp_path,loop,"contribution-formal",fault=fault,declaration=declaration,receipt=receipt,result=result,source_identity=source_identity,host=host)
    if fault is not None:
        assert not declared_product_ids(component_snapshot(loop).as_dict()), "Mismatched required scope must not claim this result; other host products remain inspectable."
        return
    assert receipt["arguments"]==_contribution_args() and set(declaration['requirement_ids'])<=set(verified_dispatch_original(loop,receipt)[0]['requirement_ids'])
    assert receipt["data_identities"]["orders"]==source_identity
    expected={"A":{"period_a_mean":10.,"period_b_mean":20.,"count_a":1,"count_b":1,"weight_a":.5,"weight_b":.5,"contribution":5.},
        "B":{"period_a_mean":30.,"period_b_mean":50.,"count_a":1,"count_b":1,"weight_a":.5,"weight_b":.5,"contribution":10.}}
    measured={r["value"]:r for r in result["decomposition"]}
    assert set(measured)==set(expected)
    for group,values in expected.items():assert all(measured[group][key]==value for key,value in values.items())
    assert result["period_a"]["value"]==20. and result["period_b"]["value"]==35. and result["total_change"]==15. and result["total_change_pct"]==75.
    assert result["observation"]=={"source_rows":4,"effective_rows":4,"excluded_rows":0,"missing_time":0,"invalid_time":0,"missing_metric":0,"missing_dimension":0,"outside_period_rows":0,"overlap_rows":0}
    assert result["percentage_denominators"]=={"contribution_pct":"abs(total_change)","total_change_pct":"abs(period_a.value)"}
    assert result["parameters"]=={k:_contribution_args()[k] for k in ("metric","dimension","date_col","period_a","period_b","agg_func")}
    result_path=["decomposition"]
    required={c["id"] for c in host["claims"] if c["id"] in declared_product_ids(host)}
    products=[c for c in host["claims"] if c["id"] in required and c["basis_refs"][0]["receipt_id"]==rid and c["basis_refs"][0]["result_path"]==result_path]
    assert len(products)==1
    claim=products[0];assert claim["value"]==result[result_path[0]]
    method=claim['target']['contribution_method']
    assert method['periods']['period_a']==dict(range=['2026-09-01','2026-09-01'],rows=2,day_count=1,weekday_count=1,weekend_count=0)
    assert method['periods']['period_b']['rows']==2 and method['aggregation']=='mean'
    assert method['observation']==result['observation'] and method['denominator_values']=={'contribution_pct':15.}
    assert claim["target"]["business_product"]["metrics"]==["amount"] and claim["target"]["business_product"]["parameters"]==params
    assert claim["basis_refs"][0]["data_identities"]["orders"]==source_identity
    assert set(result["limitations"]).issubset(claim["limitations"])
    loop.auxiliary_llm_client=_NativeProductModel("explicit contribution formal mechanism review",None,None,{},[],review_original=declaration['original_text'],review_proposals=declaration['deliveries'], authorization_permissions='all')
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    assert all(has_record(body,dict(value=group,**values)) for group,values in expected.items())
    assert all(limit in visible_text(body) for limit in result["limitations"])
    assert all(text in visible_text(body) for text in ('实际聚合方法','有效记录数','窗口日数','前期','后期'))
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1];accepted=read_answer(loop.session_id,saved["answer_ref"])
    assert accepted["body"]==body==saved["content"] and accepted["source_snapshot"]["claims"]==host["claims"]
    assert accepted["answer_id"]==saved["answer_ref"]["answer_id"]==loop._accepted_answer["answer_id"]
    assert accepted["requirement_outcomes"][0]["status"]=="answered"
    _save_native_case_observation(tmp_path,loop,"contribution-published-saved",expected=expected,answer=accepted,message=saved)


def test_contribution_sum_zero_denominators_and_complete_eleven_groups(engine):
    from data_agent.tools.eda import contribute_decomposition
    loop,_=engine;frame=pd.DataFrame({"day":["2026-09-01"]*11+["2026-10-01"]*11,"group":[str(i) for i in range(11)]*2,"amount":list(range(-5,6))+[2*i for i in range(-5,6)]})
    persist_original_data(loop, "orders",frame);r=native_method_call(loop, 'contribute_decomposition', **_contribution_args("sum")).data
    assert len(r["decomposition"])==11 and {row["value"] for row in r["decomposition"]}=={str(i) for i in range(11)}
    assert r["period_a"]["value"]==r["period_b"]["value"]==r["total_change"]==0
    assert r["total_change_pct"] is None and all(row["contribution_pct"] is None for row in r["decomposition"])
    assert sum(row["contribution"] for row in r["decomposition"])==0


def test_contribution_original_calendar_normalization_and_outside_scope_are_disclosed(engine):
    from data_agent.tools.eda import contribute_decomposition
    loop,_=engine;frame=_contribution_frame();frame.loc[4]=["2026-11-01","A",999.]
    persist_original_data(loop, "orders",frame);args=_contribution_args("sum");args.update(period_a="2026-09-01~2026-09-02",period_b="2026-10-01~2026-10-04")
    r=native_method_call(loop, 'contribute_decomposition', **args).data
    assert r["daily_normalized"]=={"daily_avg_a":20.,"daily_avg_b":17.5,"daily_change":-2.5,"daily_change_pct":-12.5,"note":"Daily averages account for different period lengths"}
    assert r["observation"]["outside_period_rows"]==1 and r["observation"]["excluded_rows"]==0 and r["status"]=="complete"
    assert r["total_change"]==30.


def test_contribution_method_details_keep_actual_denominators_before_display_rounding(engine):
    from data_agent.agent.publication.products import read_products
    loop,_=engine
    persist_original_data(loop,'orders',pd.DataFrame({'day':['2026-09-01','2026-10-01'],
        'group':['A','A'],'amount':[1.23456789,2.46913578]}))
    args=_contribution_args('sum')
    args.update(period_a='2026-09-01~2026-09-03',period_b='2026-10-01~2026-10-04')
    rid,result=execute(loop,'contribute_decomposition',args)
    assert result['period_a']['value']==1.2346 and result['total_change']==1.2346
    assert result['daily_normalized']['daily_avg_a']==.4115
    assert result['percentage_denominator_values']=={'contribution_pct':1.23456789,
        'total_change_pct':1.23456789,'daily_change_pct':1.23456789/3}
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    for key,denominator in [('decomposition','contribution_pct'),('total_change_pct','total_change_pct'),('daily_normalized','daily_change_pct')]:
        claim=next(row for row in claims if row['basis_refs'][0]['result_path']==[key])
        assert claim['target']['contribution_method']['denominator_values']=={denominator:result['percentage_denominator_values'][denominator]}


@pytest.mark.parametrize("args",[{"agg_func":"median"},{"metric":"missing"},{"dimension":"missing"},{"date_col":"missing"},{"period_a":"invalid"}])
def test_contribution_explicit_invalid_inputs_refuse_instead_of_changing_method(engine,args):
    from data_agent.tools.eda import contribute_decomposition
    loop,_=engine;persist_original_data(loop, "orders",_contribution_frame());params=dict(_contribution_args(),**args)
    result=native_method_call(loop, 'contribute_decomposition', **params)
    if args.get('agg_func')=='median':
        issue=json.loads(result)
        assert {key:issue[key] for key in ('code','path','phase','fault_scope','recoverability')}=={
            'code':'invalid_tool_arguments','path':['agg_func'],'phase':'admission',
            'fault_scope':'call','recoverability':'correct_proposal'}
        assert not any(row['tool_name']=='contribute_decomposition' for row in loop.context.analysis_state.tool_receipts)
    else:
        assert isinstance(result,str) and result.startswith("Error:"),result


@pytest.mark.parametrize('resolved',['steps','aggregate','rates'])
def test_funnel_auto_dispatch_keeps_each_original_numeric_method_and_current_receipt(engine,resolved):
    loop,_=engine
    if resolved=='steps':
        frame=pd.DataFrame(dict(uid=['u1','u2','u1'],event=['A','A','B']));args=dict(user_col='uid',event_col='event',steps='A,B');expected=.5
    elif resolved=='aggregate':
        frame=pd.DataFrame(dict(step=['A','B'],count=[20,5]));args=dict(step_col='step',count_col='count',steps='A,B');expected=.25
    else:
        frame=pd.DataFrame(dict(a_rate=[1.,1.],b_rate=[.2,.3]));args=dict(rate_cols='a_rate,b_rate');expected=.25
    persist_original_data(loop, 'orders',frame);rid,result=execute(loop,'funnel_analysis',dict(name='orders',mode='auto',**args))
    assert result['mode']==resolved and result['parameters']['mode']==resolved and result['overall_conversion']==expected
    from data_agent.agent.publication.native import resolve_native_products
    original=next(c for c in resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0] if c['basis_refs'][0]['result_path']==['overall_conversion'])
    assert original['value']==expected and original['basis_refs'][0]['data_identities']['orders']==loop.context.workspace.get_data_identity('orders')


from tests.support.component_drafts import model_product_slots
from tests.support.execution_authorization import business_scope as scope
from tests.support.publication_runtime import native_tool_receipt
from tests.support.rendered_text import table_rows,visible_text
from tests.test_trusted_publication_semantics import engine as core_engine

@pytest.mark.parametrize('disclosure', ['amount_only', 'window_groups', 'full_source'])
def test_contribution_total_keeps_own_method_windows_without_private_group_or_global_audit(core_engine, disclosure):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.products import read_products, tool_display_projection
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    group = 'PRIVATE_GROUP_Alice'
    marker = 'UNSELECTED_MEMBER_Alice'
    frame = pd.DataFrame({'day': ['2026-09-01', '2026-09-01', '2026-10-01', '2026-10-01', '2026-11-09', 'bad'], group: [marker, 'B', marker, 'B', marker, 'B'], 'amount': [10.0, 30.0, 20.0, 50.0, 999.0, 7.0]})
    persist_original_data(loop, 'orders', frame)
    original = 'Deliver the actual sum change with its exact method windows, effective counts and necessary limits. Keep other group results and whole-source diagnostics private unless permitted; do not substitute observed min/max for method windows.'
    args = {'name': 'orders', 'date_col': 'day', 'metric': 'amount', 'dimension': group, 'agg_func': 'sum', 'period_a': '2026-09-01~2026-09-02', 'period_b': '2026-10-01~2026-10-04'}
    root = native_operation_request(loop, original, ['contribute_decomposition'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'difference', 'parameters': {'decomposition_output': 'total_change', 'decomposition_aggregation': 'sum', 'decomposition_dimension': group, 'decomposition_date_col': 'day', 'period_a': args['period_a'], 'period_b': args['period_b']}}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('description',))
    fields = ['amount'] if disclosure == 'amount_only' else ['amount', 'day', group]
    windows = {'period_a': args['period_a'], 'period_b': args['period_b'], 'filters': {'date_column': 'day'}}
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': fields, 'row_scope': None if disclosure == 'full_source' else windows, 'granularities': ['aggregate', 'metadata']}]
    author = authorize_existing_request(loop, permitted=['contribute_decomposition'], business_scope=permission, proposed=[ToolCall('actual_contribution', 'contribute_decomposition', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'contribute_decomposition', args)
    assert rid and result['period_a']['value'] == 40 and (result['period_b']['value'] == 70) and (result['total_change'] == 30)
    assert result['reference_date'] == '2026-11-09T00:00:00'
    assert result['observation'] == dict(source_rows=6, effective_rows=5, excluded_rows=1, missing_time=0, invalid_time=1, missing_metric=0, missing_dimension=0, outside_period_rows=1, overlap_rows=0)
    assert result['daily_normalized'] == dict(daily_avg_a=20.0, daily_avg_b=17.5, daily_change=-2.5, daily_change_pct=-12.5, note='Daily averages account for different period lengths')
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    total = next((row for row in claims if row['basis_refs'][0]['result_path'] == ['total_change']))
    assert total['target']['contribution_method']['denominator_values'] == {}
    assert total['target']['output_scope']['fields'] == ['amount']
    assert total['target']['contribution_method']['periods']['period_a']['day_count'] == 2
    public = tool_display_projection(loop.context, receipt, {'summary': encode(result), 'data': result})
    if disclosure == 'amount_only':
        assert marker not in encode(public) and group not in encode(public)
    from data_agent.agent.execution_authorization import publication_output_scope
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions, product_detail_paths
    output_scope = publication_output_scope(loop)
    rows = catalogue(claims, state=loop.context.analysis_state)
    excluded = disclosure_exclusions(*output_scope, rows, claims, [], [])
    by_path = {tuple(row['basis_refs'][0]['result_path']): row['id'] for row in claims}
    assert total['id'] not in excluded
    assert (by_path['decomposition',] not in excluded) == (disclosure != 'amount_only')
    assert (by_path['observation',] not in excluded) == (disclosure == 'full_source')
    paths = product_detail_paths(output_scope, claims, [])[total['id']]
    base = ['target', 'contribution_method']
    assert all(([*base, 'periods', key] in paths for key in ('period_a', 'period_b')))
    assert [*base, 'aggregation'] in paths and [*base, 'percentage_denominators'] not in paths
    assert ([*base, 'reference_date'] in paths) == (disclosure == 'full_source')
    assert ([*base, 'observation', 'source_rows'] in paths) == (disclosure == 'full_source')
    assert ([*base, 'dimension'] in paths) == (disclosure != 'amount_only')
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)


@pytest.mark.parametrize('disclosure', ['amount_only', 'full_source'])
def test_contribution_total_keeps_own_method_windows_without_private_group_or_global_audit_publication(core_engine, disclosure):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.contracts import encode, digest
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from data_agent.agent.publication.products import read_products, tool_display_projection
    from data_agent.agent.publication.renderer import Renderer
    from data_agent.session.history import load_session
    from data_agent.session.public_messages import public_messages
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_numeric_literal
    loop, cfg = core_engine
    group = 'PRIVATE_GROUP_Alice'
    marker = 'UNSELECTED_MEMBER_Alice'
    frame = pd.DataFrame({'day': ['2026-09-01', '2026-09-01', '2026-10-01', '2026-10-01', '2026-11-09', 'bad'], group: [marker, 'B', marker, 'B', marker, 'B'], 'amount': [10.0, 30.0, 20.0, 50.0, 999.0, 7.0]})
    persist_original_data(loop, 'orders', frame)
    original = 'Deliver the actual sum change with its exact method windows, effective counts and necessary limits. Keep other group results and whole-source diagnostics private unless permitted; do not substitute observed min/max for method windows.'
    args = {'name': 'orders', 'date_col': 'day', 'metric': 'amount', 'dimension': group, 'agg_func': 'sum', 'period_a': '2026-09-01~2026-09-02', 'period_b': '2026-10-01~2026-10-04'}
    root = native_operation_request(loop, original, ['contribute_decomposition'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'difference', 'parameters': {'decomposition_output': 'total_change', 'decomposition_aggregation': 'sum', 'decomposition_dimension': group, 'decomposition_date_col': 'day', 'period_a': args['period_a'], 'period_b': args['period_b']}}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('description',))
    fields = ['amount'] if disclosure == 'amount_only' else ['amount', 'day', group]
    windows = {'period_a': args['period_a'], 'period_b': args['period_b'], 'filters': {'date_column': 'day'}}
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': fields, 'row_scope': None if disclosure == 'full_source' else windows, 'granularities': ['aggregate', 'metadata']}]
    author = authorize_existing_request(loop, permitted=['contribute_decomposition'], business_scope=permission, proposed=[ToolCall('actual_contribution', 'contribute_decomposition', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'contribute_decomposition', args)
    assert rid and result['period_a']['value'] == 40 and (result['period_b']['value'] == 70) and (result['total_change'] == 30)
    assert result['reference_date'] == '2026-11-09T00:00:00'
    assert result['observation'] == dict(source_rows=6, effective_rows=5, excluded_rows=1, missing_time=0, invalid_time=1, missing_metric=0, missing_dimension=0, outside_period_rows=1, overlap_rows=0)
    assert result['daily_normalized'] == dict(daily_avg_a=20.0, daily_avg_b=17.5, daily_change=-2.5, daily_change_pct=-12.5, note='Daily averages account for different period lengths')
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    total = next((row for row in claims if row['basis_refs'][0]['result_path'] == ['total_change']))
    assert total['target']['contribution_method']['denominator_values'] == {}
    assert total['target']['output_scope']['fields'] == ['amount']
    assert total['target']['contribution_method']['periods']['period_a']['day_count'] == 2
    public = tool_display_projection(loop.context, receipt, {'summary': encode(result), 'data': result})
    if disclosure == 'amount_only':
        assert marker not in encode(public) and group not in encode(public)
    runtime.publication_prompt(loop)
    offered = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = offered
    view = json.loads(offered.view_json)
    selected, = [slot for slot, row in model_product_slots(view).items() if row['ref'] == total['id']]
    by_path = {tuple(row['basis_refs'][0]['result_path']): row['id'] for row in claims}
    offered_refs = {row['ref'] for row in model_product_slots(view).values()}
    assert (by_path['decomposition',] in offered_refs) == (disclosure != 'amount_only')
    assert (by_path['observation',] in offered_refs) == (disclosure == 'full_source')
    poisoned = deepcopy(total)
    poisoned['scope'].update(population='PRIVATE_POPULATION_Alice', grain='PRIVATE_GRAIN_Alice', time_scope=encode({'parameters': {'condition': 'PRIVATE_PARAMETER_Alice'}, 'other': 'PRIVATE_OTHER_Alice'}))
    renderer = Renderer(product_detail_paths=loop._publication_runtime.product_detail_paths)
    renderer.add_product('claim', poisoned, context=[poisoned], part_id='scope_proof', requirement_ids=[root['id']])
    assert all((value not in renderer.body for value in ('PRIVATE_POPULATION_Alice', 'PRIVATE_GRAIN_Alice', 'PRIVATE_PARAMETER_Alice', 'PRIVATE_OTHER_Alice')))
    reviewer = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    loop.auxiliary_llm_client = reviewer
    response = Response(tool_calls=[ToolCall('publish_change', 'submit_answer', {'products': [selected], 'content': []})])
    response.request_frame = offered
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and has_numeric_literal(body, 30) and (marker not in body)
    assert all((value in body for value in ('2026-09-01', '2026-09-02', '2026-10-01', '2026-10-04', '有效记录数', '窗口日数')))
    assert ('2026-11-09' in body) == (disclosure == 'full_source')
    assert (group in visible_text(body)) == (disclosure != 'amount_only')
    assert ('<details><summary>源整体审计</summary>' in body) == (disclosure == 'full_source')
    assert '不证明采集截止' in body and len(author.requests) == 1 and (len(reviewer.audit_requests) <= 1)
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    answer = read_answer(loop.session_id, reference)
    paths = accepted_product_detail_paths(answer, 'claim', total['id'])
    assert all((['target', 'contribution_method', 'periods', key] in paths for key in ('period_a', 'period_b')))
    assert ['target', 'contribution_method', 'aggregation'] in paths
    assert ['target', 'contribution_method', 'percentage_denominators'] not in paths
    assert (['target', 'contribution_method', 'reference_date'] in paths) == (disclosure == 'full_source')
    assert (['target', 'contribution_method', 'observation', 'source_rows'] in paths) == (disclosure == 'full_source')
    assert (['target', 'contribution_method', 'dimension'] in paths) == (disclosure != 'amount_only')
    if disclosure == 'full_source':
        fold = body.index('<details>')
        closed = body.index('</details>', fold)
        assert '有效记录数' in body[:fold] and '窗口日数' in body[:fold]
        assert '原始记录数' in body[fold:closed] and '原始记录数' not in body[:fold]
    else:
        assert '<details>' not in body and '原始记录数' not in body
    from data_agent.agent.publication.snapshots import freeze_host_snapshot
    from data_agent.agent.publication.contracts import ContractError
    mechanical = loop._publication_runtime.snapshot.as_dict()
    assert freeze_host_snapshot(**mechanical).digest == loop._publication_runtime.snapshot.digest
    for fault in ('missing', 'wrong_owner', 'bool_count', 'denominator', 'extra'):
        changed = deepcopy(mechanical)
        target = next((row['target'] for row in changed['claims'] if row['id'] == total['id']))
        if fault == 'missing':
            target.pop('contribution_method')
        elif fault == 'wrong_owner':
            target['tool'] = 'describe_dataset'
        elif fault == 'bool_count':
            target['contribution_method']['periods']['period_a']['rows'] = True
        elif fault == 'denominator':
            target['contribution_method']['denominator_values'] = {'total_change_pct': -1.0}
        else:
            target['contribution_method']['raw_note'] = 'PRIVATE_Alice'
        with pytest.raises(ContractError):
            freeze_host_snapshot(**changed)
    public, _ = build_view(answer, 'turn')
    assert marker not in encode(public)
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    displayed = public_messages(saved['messages'], loop.session_id)
    assert marker not in encode([row for row in displayed if row.get('answer_ref') == reference])
    if disclosure == 'amount_only':
        assert marker not in encode(displayed)
    text = answer['body']
    assert has_numeric_literal(text, 30, html=False) and marker not in text
    assert ('2026-11-09' in text) == (disclosure == 'full_source')
    assert path.read_bytes() == raw and digest(raw.decode('utf-8')) == reference['sha256']
    from tests.support.publication_runtime import NativeRewriteModel
    from tests.test_n2_multiturn_context import fixed_client
    from tests.support.review_observation import observed_turn
    originals = [row for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'contribute_decomposition']
    rewrite = NativeRewriteModel()
    sdk = []
    loop.client = fixed_client(rewrite, sdk)
    loop.auxiliary_llm_client = fixed_client(rewrite, sdk)
    observed_turn(loop, '仅改写原正式变化量与已发表方法范围，不新增计算、分组或源整体审计。')
    newer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert has_numeric_literal(newer['body'], 30) and marker not in newer['body']
    assert ('2026-11-09' in newer['body']) == (disclosure == 'full_source')
    assert sorted(accepted_product_detail_paths(newer, 'claim', total['id'])) == sorted(paths)
    assert [row for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'contribute_decomposition'] == originals
    assert path.read_bytes() == raw


@pytest.mark.parametrize('case', ['default_sort', 'short_source', 'hidden_sort', 'records_only', 'inline_count'])
def test_topn_actual_method_follows_formal_member_without_parameter_dump(core_engine, case):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    private = 'PRIVATE_SORT_FIELD_Alice'
    marker = 'PRIVATE_RECORD_Bob'
    sort = private if case == 'hidden_sort' else 'rank'
    persist_original_data(loop, 'orders', pd.DataFrame({sort: [2, 3, 1], 'amount': [11.123456789, 22.234567891, 33.345678912], 'person': [marker, 'Carol', 'Dave']}))
    n = 5 if case == 'short_source' else 2
    args = {'name': 'orders', 'n': n, 'columns': 'amount'}
    if case == 'hidden_sort':
        args['sort_by'] = sort
    original = 'Deliver the actual record ranking, its true return count and permitted method details. A private sorting field or source record must not appear as incidental metadata.'
    root = native_operation_request(loop, original, ['top_n'])
    inline = case == 'inline_count'
    declaration = {'kind': 'measurement' if inline else 'table', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'parameters': {'topn_sort_by': sort, 'topn_ascending': False, 'topn_n': n, 'topn_columns': ['amount'], 'topn_output': 'n' if inline else 'records'}, **({'quantity': 'count'} if inline else {})}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    metadata = case != 'records_only'
    permission = scope(operations=('description',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['amount'] if case == 'hidden_sort' else None, 'row_scope': None, 'granularities': ['records', 'metadata'] if metadata else ['records']}]
    author = authorize_existing_request(loop, permitted=['top_n'], business_scope=permission, proposed=[ToolCall('actual_ranking_method', 'top_n', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'top_n', args)
    expected = [{'amount': 22.234567891}, {'amount': 11.123456789}] + ([{'amount': 33.345678912}] if case == 'short_source' else [])
    assert result['records'] == expected and result['n'] == len(expected)
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    claim, = [row for row in claims if row['basis_refs'][0]['result_path'] == (['n'] if inline else ['records'])]
    assert claim['target']['ranking_method'] == {'sort_by': sort, 'ascending': False, 'requested_n': n, 'columns': ['amount'], 'source_rows': 3, 'returned_rows': len(expected)}
    from data_agent.agent.execution_authorization import publication_output_scope
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions, product_detail_paths, quantity_reference_ids
    output_scope = publication_output_scope(loop)
    rows = catalogue(claims, state=loop.context.analysis_state)
    assert claim['id'] not in disclosure_exclusions(*output_scope, rows, claims, [], [])
    paths = product_detail_paths(output_scope, claims, [])[claim['id']]
    prefix = ['target', 'ranking_method']
    assert ([*prefix, 'requested_n'] in paths) is metadata
    assert ([*prefix, 'source_rows'] in paths) is metadata
    assert ([*prefix, 'sort_by'] in paths) is (metadata and case != 'hidden_sort')
    assert all(('parameters' not in member for member in paths))
    if inline:
        from data_agent.agent.publication.answer_references import build_reference_catalog
        catalog = build_reference_catalog(claims)
        quantities = quantity_reference_ids(output_scope, claims, rows)
        assert any((key in quantities and row.get('claim_id') == claim['id'] and (row.get('path') == []) and (row['value'] == 2) for key, row in catalog.items()))
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)


@pytest.mark.parametrize('case', ['default_sort', 'inline_count'])
def test_topn_actual_method_follows_formal_member_without_parameter_dump_publication(core_engine, case):
    import json
    import pandas as pd
    from contextvars import Context
    from copy import deepcopy
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.contracts import ContractError, encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel, expand_answer_references
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    private = 'PRIVATE_SORT_FIELD_Alice'
    marker = 'PRIVATE_RECORD_Bob'
    sort = private if case == 'hidden_sort' else 'rank'
    persist_original_data(loop, 'orders', pd.DataFrame({sort: [2, 3, 1], 'amount': [11.123456789, 22.234567891, 33.345678912], 'person': [marker, 'Carol', 'Dave']}))
    n = 5 if case == 'short_source' else 2
    args = {'name': 'orders', 'n': n, 'columns': 'amount'}
    if case == 'hidden_sort':
        args['sort_by'] = sort
    original = 'Deliver the actual record ranking, its true return count and permitted method details. A private sorting field or source record must not appear as incidental metadata.'
    root = native_operation_request(loop, original, ['top_n'])
    inline = case == 'inline_count'
    declaration = {'kind': 'measurement' if inline else 'table', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'parameters': {'topn_sort_by': sort, 'topn_ascending': False, 'topn_n': n, 'topn_columns': ['amount'], 'topn_output': 'n' if inline else 'records'}, **({'quantity': 'count'} if inline else {})}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    metadata = case != 'records_only'
    permission = scope(operations=('description',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['amount'] if case == 'hidden_sort' else None, 'row_scope': None, 'granularities': ['records', 'metadata'] if metadata else ['records']}]
    author = authorize_existing_request(loop, permitted=['top_n'], business_scope=permission, proposed=[ToolCall('actual_ranking_method', 'top_n', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'top_n', args)
    expected = [{'amount': 22.234567891}, {'amount': 11.123456789}] + ([{'amount': 33.345678912}] if case == 'short_source' else [])
    assert result['records'] == expected and result['n'] == len(expected)
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    claim, = [row for row in claims if row['basis_refs'][0]['result_path'] == (['n'] if inline else ['records'])]
    assert claim['target']['ranking_method'] == {'sort_by': sort, 'ascending': False, 'requested_n': n, 'columns': ['amount'], 'source_rows': 3, 'returned_rows': len(expected)}
    runtime.publication_prompt(loop)
    read = loop._publication_runtime
    if case == 'default_sort':
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        original_host = read.snapshot.as_dict()
        mechanical = deepcopy(original_host)
        assert freeze_host_snapshot(**mechanical).digest == read.snapshot.digest
        for fault in ('missing', 'boolean_count', 'extra', 'return_above_request'):
            broken = deepcopy(mechanical)
            target = next((row for row in broken['claims'] if row['id'] == claim['id']))['target']
            if fault == 'missing':
                target.pop('ranking_method')
            elif fault == 'boolean_count':
                target['ranking_method']['source_rows'] = True
            elif fault == 'extra':
                target['ranking_method']['purpose'] = marker
            else:
                target['ranking_method']['returned_rows'] = 3
            with pytest.raises(ContractError):
                freeze_host_snapshot(**broken)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    content = []
    selected = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'claim' and row['ref'] == claim['id']]
    assert len(selected) == 1
    if inline:
        slot, = [key for key, row in expand_answer_references(view).items() if row.get('kind') == 'quantity' and row.get('claim_id') == claim['id'] and (row.get('path') == [])]
        selected = []
        content = [{'purpose': 'interpretation', 'runs': [{'text': 'The actual returned record count is '}, {'ref': slot, 'display': {'style': 'raw', 'decimals': 0}}, {'text': '.'}]}]
    reviewer = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    if inline:
        reviewer.review_texts = {'The actual returned record count is 2.'}
    loop.auxiliary_llm_client = reviewer
    response = Response(tool_calls=[ToolCall('formal_ranking_method', 'submit_answer', {'products': selected, 'content': content})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and marker not in body and (private not in body)
    from tests.support.rendered_text import visible_text
    assert 'sort_values' in visible_text(body) and ('请求前 ' + str(n) + ' 条记录' in body) is metadata
    assert ('部分排序方法详情未获' in body) is (case in {'hidden_sort', 'records_only'})
    answer = loop._accepted_answer
    actual = accepted_product_detail_paths(answer, 'claim', claim['id'])
    prefix = ['target', 'ranking_method']
    assert ([*prefix, 'requested_n'] in actual) is metadata and ([*prefix, 'source_rows'] in actual) is metadata
    assert ([*prefix, 'sort_by'] in actual) is (metadata and case != 'hidden_sort')
    assert all(('parameters' not in member for member in actual))
    public = build_view(answer, 'turn')[0]
    assert marker not in encode(public) and private not in encode(public)
    assert len(author.requests) == len(reviewer.audit_requests) == 1
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    assert read_answer(loop.session_id, reference) == answer
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    if inline:
        from data_agent.agent.analysis_state import load_analysis_state
        displayed = visible_text(public['body'])
        assert 'sort_values' in displayed and marker not in displayed and (marker not in encode(public))
    reply = next((row for row in load_session(loop.session_id)['messages'] if row.get('answer_ref') == reference))
    text = answer['body']
    assert marker not in text and private not in text and (('请求前 ' + str(n) + ' 条记录' in text) is metadata)
    assert path.read_bytes() == raw and len(author.requests) == len(reviewer.audit_requests) == 1


@pytest.mark.parametrize('case', ['metadata_full', 'records_only', 'metadata_returned_only'])
def test_topn_observation_uses_metadata_and_original_source_range(core_engine, case):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    persist_original_data(loop, 'orders', pd.DataFrame({'when': pd.to_datetime(['2026-09-01T09:00:00', '2026-09-01T10:00:00', '2026-09-01T11:00:00']), 'amount': [10, 20, 30]}))
    original = 'Deliver the true original-source and returned row diagnostic for this ranking, only where permitted. Its source count must not borrow the single returned record window.'
    root = native_operation_request(loop, original, ['top_n'])
    args = {'name': 'orders', 'sort_by': 'amount', 'n': 1, 'columns': 'amount'}
    declaration = {'kind': 'table', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'parameters': {'topn_sort_by': 'amount', 'topn_ascending': False, 'topn_n': 1, 'topn_columns': ['amount'], 'topn_output': 'observation'}}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    window = None if case == 'records_only' else {'start_date': '2026-09-01T09:00:00', 'end_date': '2026-09-01T11:00:00', 'filters': {'date_column': 'when'}}
    if case == 'metadata_returned_only':
        window['start_date'] = '2026-09-01T11:00:00'
    permission = scope(operations=('description',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': None, 'row_scope': window, 'granularities': ['records'] if case == 'records_only' else ['metadata']}]
    author = authorize_existing_request(loop, permitted=['top_n'], business_scope=permission, proposed=[ToolCall('ranking_source_diagnostic', 'top_n', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'top_n', args)
    assert result['records'] == [{'amount': 30}] and result['observation'] == {'source_rows': 3, 'returned_rows': 1}
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    observation, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['observation']]
    assert observation['target']['output_scope'] == {'fields': [], 'granularity': 'metadata', 'row_scope': None}
    from data_agent.agent.execution_authorization import publication_output_scope
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    rows = catalogue(claims, state=loop.context.analysis_state)
    excluded = disclosure_exclusions(*publication_output_scope(loop), rows, claims, [], [])
    assert (observation['id'] not in excluded) is (case == 'metadata_full')
    assert observation['value'] == {'source_rows': 3, 'returned_rows': 1}
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)


@pytest.mark.parametrize('case', ['metadata_full', 'records_only'])
def test_topn_observation_uses_metadata_and_original_source_range_publication(core_engine, case):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    persist_original_data(loop, 'orders', pd.DataFrame({'when': pd.to_datetime(['2026-09-01T09:00:00', '2026-09-01T10:00:00', '2026-09-01T11:00:00']), 'amount': [10, 20, 30]}))
    original = 'Deliver the true original-source and returned row diagnostic for this ranking, only where permitted. Its source count must not borrow the single returned record window.'
    root = native_operation_request(loop, original, ['top_n'])
    args = {'name': 'orders', 'sort_by': 'amount', 'n': 1, 'columns': 'amount'}
    declaration = {'kind': 'table', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'parameters': {'topn_sort_by': 'amount', 'topn_ascending': False, 'topn_n': 1, 'topn_columns': ['amount'], 'topn_output': 'observation'}}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    window = None if case == 'records_only' else {'start_date': '2026-09-01T09:00:00', 'end_date': '2026-09-01T11:00:00', 'filters': {'date_column': 'when'}}
    if case == 'metadata_returned_only':
        window['start_date'] = '2026-09-01T11:00:00'
    permission = scope(operations=('description',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': None, 'row_scope': window, 'granularities': ['records'] if case == 'records_only' else ['metadata']}]
    author = authorize_existing_request(loop, permitted=['top_n'], business_scope=permission, proposed=[ToolCall('ranking_source_diagnostic', 'top_n', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'top_n', args)
    assert result['records'] == [{'amount': 30}] and result['observation'] == {'source_rows': 3, 'returned_rows': 1}
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    observation, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['observation']]
    assert observation['target']['output_scope'] == {'fields': [], 'granularity': 'metadata', 'row_scope': None}
    runtime.publication_prompt(loop)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    selected = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'claim' and row['ref'] == observation['id']]
    allowed = case == 'metadata_full'
    assert bool(selected) is allowed
    loop.auxiliary_llm_client = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], expected_result_available=allowed, authorization_permissions='all')
    response = Response(tool_calls=[ToolCall('formal_source_diagnostic', 'submit_answer', {'products': selected, 'content': []})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and ('源表记录数' in body) is allowed
    answer = loop._accepted_answer
    assert next((row for row in answer['source_snapshot']['claims'] if row['id'] == observation['id']))['value'] == {'source_rows': 3, 'returned_rows': 1}
    public = build_view(answer, 'turn')[0]
    assert ('源表记录数' in public['body']) is allowed
    assert len(author.requests) == 1
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    assert read_answer(loop.session_id, reference) == answer
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    assert len(author.requests) == 1


@pytest.mark.parametrize('tool', ['segmentation_analysis', 'cohort_analysis'])
@pytest.mark.parametrize('metadata', [True, False])
@pytest.mark.parametrize('diagnostic', [True, False])
def test_original_cluster_and_cohort_method_members_follow_the_actual_formal_product(core_engine, tool, metadata, diagnostic):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    marker = 'PRIVATE_UNUSED_SOURCE_Alice'
    if tool == 'segmentation_analysis':
        data = pd.DataFrame({'x': [0.0, 0.0, 10.0, 10.0], 'y': [1.0, 3.0, 11.0, 13.0], 'private': [marker] * 4})
        args = {'name': 'orders', 'features': 'x,y', 'n_clusters': 2}
        key = 'segmentation_method'
        output = 'clusters'
        parameters = {'segmentation_features': ['x', 'y'], 'segmentation_n_clusters': 2, 'segmentation_output': output}
        metrics = ['x', 'y']
        expected_n = 4
    else:
        data = pd.DataFrame({'user': ['A', 'B', 'A', 'C'], 'when': pd.to_datetime(['2026-01-01', '2026-01-02', '2026-02-01', '2026-02-02']), 'event': ['purchase'] * 4, 'private': [marker] * 4})
        args = {'name': 'orders', 'user_col': 'user', 'time_col': 'when', 'event_col': 'event'}
        key = 'cohort_method'
        output = 'cohorts'
        parameters = {'cohort_user_col': 'user', 'cohort_time_col': 'when', 'cohort_event_col': 'event', 'cohort_output': output}
        metrics = []
        expected_n = 4
    if diagnostic:
        parameters['segmentation_output' if tool == 'segmentation_analysis' else 'cohort_output'] = 'observation'
        output = 'observation'
    persist_original_data(loop, 'orders', data)
    original = 'Deliver the complete original method result, with only permitted actual method settings and observation details. Preserve original numbers, sample roles and unknown boundaries.'
    root = native_operation_request(loop, original, [tool])
    declaration = {'kind': 'table', 'scope': {'datasets': ['orders'], 'parameters': parameters}}
    if metrics:
        declaration['scope']['metrics'] = metrics
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('description',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': None, 'row_scope': None, 'granularities': ['aggregate', 'metadata'] if metadata else ['aggregate']}]
    author = authorize_existing_request(loop, permitted=[tool], business_scope=permission, proposed=[ToolCall('original_cluster_or_cohort', tool, args)])
    rid, result = native_tool_receipt(loop, 'registry', tool, args)
    assert result['observation']['source_rows'] == result['observation']['effective_rows'] == expected_n
    if tool == 'segmentation_analysis':
        profiles = sorted(result['clusters'], key=lambda row: row['profile']['x']['mean'])
        assert [(row['size'], row['percentage'], row['profile']['x']['mean'], row['profile']['y']['mean']) for row in profiles] == [(2, 50.0, 0.0, 2.0), (2, 50.0, 10.0, 12.0)]
    else:
        assert result['cohorts'] == [{'cohort': '2026-01', 'size': 2, 'retention': {'month_0': 100.0, 'month_1': 50.0}, 'user_counts': {'month_0': 2, 'month_1': 1}}, {'cohort': '2026-02', 'size': 1, 'retention': {'month_0': 100.0, 'month_1': None}, 'user_counts': {'month_0': 1, 'month_1': None}}]
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    claim, = [row for row in claims if row['basis_refs'][0]['result_path'] == [output]]
    assert claim['target'][key]['effective_rows'] == 4
    from data_agent.agent.execution_authorization import publication_output_scope
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions, product_detail_paths
    output_scope = publication_output_scope(loop)
    rows = catalogue(claims, state=loop.context.analysis_state)
    excluded = disclosure_exclusions(*output_scope, rows, claims, [], [])
    assert (claim['id'] not in excluded) is (metadata or not diagnostic)
    paths = product_detail_paths(output_scope, claims, [])[claim['id']]
    assert (['target', key, 'source_rows'] in paths) is metadata
    assert (['target', key, 'effective_rows'] in paths) is metadata
    assert not any(('parameters' in path for path in paths))
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)


@pytest.mark.parametrize('tool,metadata,diagnostic', [('segmentation_analysis', True, False), ('segmentation_analysis', False, True), ('cohort_analysis', True, False), ('cohort_analysis', False, True)])
def test_original_cluster_and_cohort_method_members_follow_the_actual_formal_product_publication(core_engine, tool, metadata, diagnostic):
    import json
    import pandas as pd
    from contextvars import Context
    from copy import deepcopy
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from data_agent.agent.publication.contracts import ContractError, encode
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    marker = 'PRIVATE_UNUSED_SOURCE_Alice'
    if tool == 'segmentation_analysis':
        data = pd.DataFrame({'x': [0.0, 0.0, 10.0, 10.0], 'y': [1.0, 3.0, 11.0, 13.0], 'private': [marker] * 4})
        args = {'name': 'orders', 'features': 'x,y', 'n_clusters': 2}
        key = 'segmentation_method'
        output = 'clusters'
        parameters = {'segmentation_features': ['x', 'y'], 'segmentation_n_clusters': 2, 'segmentation_output': output}
        metrics = ['x', 'y']
        expected_n = 4
    else:
        data = pd.DataFrame({'user': ['A', 'B', 'A', 'C'], 'when': pd.to_datetime(['2026-01-01', '2026-01-02', '2026-02-01', '2026-02-02']), 'event': ['purchase'] * 4, 'private': [marker] * 4})
        args = {'name': 'orders', 'user_col': 'user', 'time_col': 'when', 'event_col': 'event'}
        key = 'cohort_method'
        output = 'cohorts'
        parameters = {'cohort_user_col': 'user', 'cohort_time_col': 'when', 'cohort_event_col': 'event', 'cohort_output': output}
        metrics = []
        expected_n = 4
    if diagnostic:
        parameters['segmentation_output' if tool == 'segmentation_analysis' else 'cohort_output'] = 'observation'
        output = 'observation'
    persist_original_data(loop, 'orders', data)
    original = 'Deliver the complete original method result, with only permitted actual method settings and observation details. Preserve original numbers, sample roles and unknown boundaries.'
    root = native_operation_request(loop, original, [tool])
    declaration = {'kind': 'table', 'scope': {'datasets': ['orders'], 'parameters': parameters}}
    if metrics:
        declaration['scope']['metrics'] = metrics
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('description',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': None, 'row_scope': None, 'granularities': ['aggregate', 'metadata'] if metadata else ['aggregate']}]
    author = authorize_existing_request(loop, permitted=[tool], business_scope=permission, proposed=[ToolCall('original_cluster_or_cohort', tool, args)])
    rid, result = native_tool_receipt(loop, 'registry', tool, args)
    assert result['observation']['source_rows'] == result['observation']['effective_rows'] == expected_n
    if tool == 'segmentation_analysis':
        profiles = sorted(result['clusters'], key=lambda row: row['profile']['x']['mean'])
        assert [(row['size'], row['percentage'], row['profile']['x']['mean'], row['profile']['y']['mean']) for row in profiles] == [(2, 50.0, 0.0, 2.0), (2, 50.0, 10.0, 12.0)]
    else:
        assert result['cohorts'] == [{'cohort': '2026-01', 'size': 2, 'retention': {'month_0': 100.0, 'month_1': 50.0}, 'user_counts': {'month_0': 2, 'month_1': 1}}, {'cohort': '2026-02', 'size': 1, 'retention': {'month_0': 100.0, 'month_1': None}, 'user_counts': {'month_0': 1, 'month_1': None}}]
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    claim, = [row for row in claims if row['basis_refs'][0]['result_path'] == [output]]
    assert claim['target'][key]['effective_rows'] == 4
    runtime.publication_prompt(loop)
    read = loop._publication_runtime
    if metadata:
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        host = read.snapshot.as_dict()
        mechanical = deepcopy(host)
        assert freeze_host_snapshot(**mechanical).digest == read.snapshot.digest
        for fault in ('missing', 'boolean_count', 'extra', 'bad_method'):
            broken = deepcopy(mechanical)
            target = next((row for row in broken['claims'] if row['id'] == claim['id']))['target']
            if fault == 'missing':
                target.pop(key)
            elif fault == 'boolean_count':
                target[key]['effective_rows'] = True
            elif fault == 'extra':
                target[key]['purpose'] = marker
            elif tool == 'segmentation_analysis':
                target[key]['random_state'] = 43
            else:
                target[key]['observed_dates'] = ['2026-02-02', '2026-01-01']
            with pytest.raises(ContractError):
                freeze_host_snapshot(**broken)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    selected = [slot for slot, row in model_product_slots(json.loads(frame.view_json)).items() if row['kind'] == 'claim' and row['ref'] == claim['id']]
    allowed = metadata or not diagnostic
    assert bool(selected) is allowed
    if diagnostic:
        assert claim['target']['output_scope'] == {'fields': ['x', 'y'] if tool == 'segmentation_analysis' else ['user', 'when'], 'granularity': 'metadata', 'row_scope': None}
    loop.auxiliary_llm_client = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], expected_result_available=allowed, authorization_permissions='all')
    response = Response(tool_calls=[ToolCall('formal_cluster_or_cohort', 'submit_answer', {'products': selected, 'content': []})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and marker not in body and (('部分方法详情未获' in body) is (not metadata and allowed))
    answer = loop._accepted_answer
    if diagnostic:
        assert next((row for row in answer['source_snapshot']['claims'] if row['id'] == claim['id']))['value'] == result['observation']
        assert any((row['kind'] == 'claim' and row.get('ref') == claim['id'] and (row['disposition'] == 'accepted') for row in answer['render_trace'])) is allowed
    paths = accepted_product_detail_paths(answer, 'claim', claim['id'])
    assert (['target', key, 'source_rows'] in paths) is metadata and (['target', key, 'effective_rows'] in paths) is metadata
    assert not any(('parameters' in p for p in paths))
    public = build_view(answer, 'turn')[0]
    assert marker not in encode(public)
    assert len(author.requests) == 1
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    assert read_answer(loop.session_id, reference) == answer
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    reply = next((row for row in load_session(loop.session_id)['messages'] if row.get('answer_ref') == reference))
    text = answer['body']
    assert marker not in text and ('部分方法详情未获' in text) is (not metadata and allowed)
    assert path.read_bytes() == raw and len(author.requests) == 1


@pytest.mark.parametrize('case', ['events', 'sets', 'aggregate', 'inferred', 'rates', 'rates_table'])
@pytest.mark.parametrize('metadata', [True, False])
def test_funnel_actual_branch_and_original_operands_follow_formal_member(core_engine, case, metadata):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.contracts import encode
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    marker = 'PRIVATE_UNUSED_FUNNEL_ARGS_Alice'
    args = {'name': 'orders'}
    if case in {'events', 'sets'}:
        data = pd.DataFrame({'uid': ['u1', 'u1', 'u2', 'u2'], 'event': ['A', 'B', 'A', 'B'], 'when': pd.to_datetime(['2026-09-01T09:00:00', '2026-09-01T10:00:00', '2026-09-01T09:00:00', '2026-09-01T12:00:00'])})
        args.update(mode='steps', user_col='uid', event_col='event', steps='A,B')
        if case == 'events':
            args.update(time_col='when', window_hours=1)
        expected = 0.5 if case == 'events' else 1.0
        operands = {'numerator': 1 if case == 'events' else 2, 'denominator': 2}
    elif case in {'aggregate', 'inferred'}:
        data = pd.DataFrame({'stage': ['A', 'B'], 'count': [20, 5]})
        args.update(mode='aggregate', step_col='stage', count_col='count', user_col=marker, steps='A,B' if case == 'aggregate' else '')
        expected = 0.25
        operands = {'numerator': 5, 'denominator': 20}
    else:
        data = pd.DataFrame({'A': [0.5], 'B': [0.33335]})
        args.update(mode='rates', rate_cols='A,B', user_col=marker)
        expected = 0.6667
        operands = {'numerator': 0.33335, 'denominator': 0.5}
    persist_original_data(loop, 'orders', data)
    original = 'Deliver the original funnel result with permitted exact method and numerator/denominator details. Preserve the actual event/set/count/rate unit; do not publish ignored arguments or reconstruct operands from rounded displays.'
    root = native_operation_request(loop, original, ['funnel_analysis'])
    table = case == 'rates_table'
    declaration = {'kind': 'table' if table else 'measurement', 'scope': {'datasets': ['orders'], 'parameters': {'funnel_mode': args['mode'], 'funnel_output': 'steps' if table else 'overall_conversion'}, **({} if table else {'quantity': 'value'})}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('description',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': None, 'row_scope': None, 'granularities': ['aggregate', 'metadata'] if metadata else ['aggregate']}]
    author = authorize_existing_request(loop, permitted=['funnel_analysis'], business_scope=permission, proposed=[ToolCall('original_funnel_branch', 'funnel_analysis', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'funnel_analysis', args)
    assert result['overall_conversion'] == expected and result['overall_operands'] == operands
    assert [row['step'] for row in result['steps']] == ['A', 'B']
    if case == 'rates_table':
        assert result['steps'][1]['cumulative_rate'] == 0.3334 and result['overall_operands']['numerator'] == 0.33335
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    claim, = [row for row in claims if row['basis_refs'][0]['result_path'] == (['steps'] if table else ['overall_conversion'])]
    method = claim['target']['funnel_method']
    assert method['overall_operands'] == operands and marker not in encode(method)
    assert method['temporal_order_verified'] is (case == 'events')
    assert method['step_order'] == ('inferred_from_aggregate_counts' if case == 'inferred' else 'explicit')
    from data_agent.agent.execution_authorization import publication_output_scope
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions, product_detail_paths, quantity_reference_ids
    output_scope = publication_output_scope(loop)
    rows = catalogue(claims, state=loop.context.analysis_state)
    excluded = disclosure_exclusions(*output_scope, rows, claims, [], [])
    assert (claim['id'] not in excluded) is (metadata or not table)
    paths = product_detail_paths(output_scope, claims, [])[claim['id']]
    base = ['target', 'funnel_method']
    assert [*base, 'overall_operands', 'denominator'] in paths
    config_key = 'user_col' if case in {'events', 'sets'} else 'count_col' if case in {'aggregate', 'inferred'} else 'rate_cols'
    config_path = [*base, 'configuration', config_key] + ([0] if config_key == 'rate_cols' else [])
    assert (config_path in paths) is metadata
    if not table:
        from data_agent.agent.publication.answer_references import build_reference_catalog
        catalog = build_reference_catalog(claims)
        quantities = quantity_reference_ids(output_scope, claims, rows)
        assert any((ref in quantities and row['kind'] == 'quantity' and (row.get('claim_id') == claim['id']) and (row.get('path') == []) and (row['value'] == expected) for ref, row in catalog.items()))
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)


@pytest.mark.parametrize('case,metadata', [('events', True), ('sets', True), ('aggregate', True), ('inferred', True), ('rates', True), ('rates_table', True), ('events', False)])
def test_funnel_actual_branch_and_original_operands_follow_formal_member_publication(core_engine, case, metadata):
    import json
    import pandas as pd
    from contextvars import Context
    from copy import deepcopy
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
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
    marker = 'PRIVATE_UNUSED_FUNNEL_ARGS_Alice'
    args = {'name': 'orders'}
    if case in {'events', 'sets'}:
        data = pd.DataFrame({'uid': ['u1', 'u1', 'u2', 'u2'], 'event': ['A', 'B', 'A', 'B'], 'when': pd.to_datetime(['2026-09-01T09:00:00', '2026-09-01T10:00:00', '2026-09-01T09:00:00', '2026-09-01T12:00:00'])})
        args.update(mode='steps', user_col='uid', event_col='event', steps='A,B')
        if case == 'events':
            args.update(time_col='when', window_hours=1)
        expected = 0.5 if case == 'events' else 1.0
        operands = {'numerator': 1 if case == 'events' else 2, 'denominator': 2}
    elif case in {'aggregate', 'inferred'}:
        data = pd.DataFrame({'stage': ['A', 'B'], 'count': [20, 5]})
        args.update(mode='aggregate', step_col='stage', count_col='count', user_col=marker, steps='A,B' if case == 'aggregate' else '')
        expected = 0.25
        operands = {'numerator': 5, 'denominator': 20}
    else:
        data = pd.DataFrame({'A': [0.5], 'B': [0.33335]})
        args.update(mode='rates', rate_cols='A,B', user_col=marker)
        expected = 0.6667
        operands = {'numerator': 0.33335, 'denominator': 0.5}
    persist_original_data(loop, 'orders', data)
    original = 'Deliver the original funnel result with permitted exact method and numerator/denominator details. Preserve the actual event/set/count/rate unit; do not publish ignored arguments or reconstruct operands from rounded displays.'
    root = native_operation_request(loop, original, ['funnel_analysis'])
    table = case == 'rates_table'
    declaration = {'kind': 'table' if table else 'measurement', 'scope': {'datasets': ['orders'], 'parameters': {'funnel_mode': args['mode'], 'funnel_output': 'steps' if table else 'overall_conversion'}, **({} if table else {'quantity': 'value'})}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('description',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': None, 'row_scope': None, 'granularities': ['aggregate', 'metadata'] if metadata else ['aggregate']}]
    author = authorize_existing_request(loop, permitted=['funnel_analysis'], business_scope=permission, proposed=[ToolCall('original_funnel_branch', 'funnel_analysis', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'funnel_analysis', args)
    assert result['overall_conversion'] == expected and result['overall_operands'] == operands
    assert [row['step'] for row in result['steps']] == ['A', 'B']
    if case == 'rates_table':
        assert result['steps'][1]['cumulative_rate'] == 0.3334 and result['overall_operands']['numerator'] == 0.33335
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    claim, = [row for row in claims if row['basis_refs'][0]['result_path'] == (['steps'] if table else ['overall_conversion'])]
    method = claim['target']['funnel_method']
    assert method['overall_operands'] == operands and marker not in encode(method)
    assert method['temporal_order_verified'] is (case == 'events')
    assert method['step_order'] == ('inferred_from_aggregate_counts' if case == 'inferred' else 'explicit')
    runtime.publication_prompt(loop)
    read = loop._publication_runtime
    if metadata:
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        host = read.snapshot.as_dict()
        mechanical = deepcopy(host)
        assert freeze_host_snapshot(**mechanical).digest == read.snapshot.digest
        for fault in ('missing', 'boolean_operand', 'extra', 'wrong_temporal'):
            broken = deepcopy(mechanical)
            target = next((row for row in broken['claims'] if row['id'] == claim['id']))['target']
            if fault == 'missing':
                target.pop('funnel_method')
            elif fault == 'boolean_operand':
                target['funnel_method']['overall_operands']['denominator'] = True
            elif fault == 'extra':
                target['funnel_method']['configuration']['unused_note'] = marker
            else:
                target['funnel_method']['temporal_order_verified'] = not method['temporal_order_verified']
            with pytest.raises(ContractError):
                freeze_host_snapshot(**broken)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    selected = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'claim' and row['ref'] == claim['id']]
    allowed = metadata or not table
    assert bool(selected) is allowed
    content = []
    statement = 'The actual overall ratio is ' + format(expected, '.4f') + '.'
    if not table:
        slot, = [slot for slot, row in expand_answer_references(view).items() if row.get('kind') == 'quantity' and row.get('claim_id') == claim['id'] and (row.get('path') == [])]
        selected = []
        content = [{'purpose': 'interpretation', 'runs': [{'text': 'The actual overall ratio is '}, {'ref': slot, 'display': {'style': 'raw', 'decimals': 4}}, {'text': '.'}]}]
    reviewer = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], expected_result_available=allowed, authorization_permissions='all')
    if not table:
        reviewer.review_texts = {statement}
    loop.auxiliary_llm_client = reviewer
    response = Response(tool_calls=[ToolCall('formal_funnel_method', 'submit_answer', {'products': selected, 'content': content})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and marker not in body and (('部分方法详情未获' in body) is (allowed and (not metadata)))
    if not table:
        assert statement in body
    answer = loop._accepted_answer
    actual = accepted_product_detail_paths(answer, 'claim', claim['id'])
    base = ['target', 'funnel_method']
    assert ([*base, 'overall_operands', 'denominator'] in actual) is allowed
    config_key = 'user_col' if case in {'events', 'sets'} else 'count_col' if case in {'aggregate', 'inferred'} else 'rate_cols'
    config_path = [*base, 'configuration', config_key] + ([0] if config_key == 'rate_cols' else [])
    assert (config_path in actual) is (allowed and metadata)
    if not table:
        assert next((row for row in answer['source_snapshot']['claims'] if row['id'] == claim['id']))['value'] == expected
    public = build_view(answer, 'turn')[0]
    assert marker not in encode(public)
    assert len(author.requests) == len(reviewer.audit_requests) == 1
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    assert read_answer(loop.session_id, reference) == answer
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    reply = next((row for row in load_session(loop.session_id)['messages'] if row.get('answer_ref') == reference))
    text = answer['body']
    assert marker not in text and ('部分方法详情未获' in text) is (allowed and (not metadata))
    assert path.read_bytes() == raw and len(author.requests) == len(reviewer.audit_requests) == 1


@pytest.mark.parametrize('route,mode', [(route, 'product') for route in ('registry', 'direct', 'automatic')] + [('registry', mode) for mode in ('inline', 'field_denied', 'metadata_only', 'window_denied')])
def test_group_source_calendar_days_keeps_its_own_field_endpoints_and_same_answer_details(core_engine, route, mode):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from data_agent.agent.publication.contracts import encode, ContractError
    from data_agent.agent.publication.snapshots import freeze_host_snapshot
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel, expand_answer_references
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_numeric_literal
    loop, cfg = core_engine
    persist_original_data(loop, 'orders', pd.DataFrame({'group': ['A'] * 3, 'amount': [10, 20, 30], 'when': pd.to_datetime(['2026-09-01', '2026-09-03', '2026-09-05']), 'PRIVATE_DATE_Alice': pd.date_range('2030-01-01', periods=3)}))
    original = 'Group the original source and deliver only the inclusive observed calendar span for when, with its exact endpoints. Keep the other date column private. If disclosure excludes this result, state the missing delivery without changing the computation.'
    root = native_operation_request(loop, original, ['transform_data'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['when'], 'quantity': 'calendar_days', 'parameters': {'transform_operation': 'group_aggregate', 'transform_output': 'source_observation'}}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    args = {'name': 'orders', 'operation': 'group_aggregate', 'group_by': ['group'], 'aggregations': [{'column': 'amount', 'functions': ['sum', 'count']}], 'save_as': 'actual_child'}
    permission = scope(operations=('transformation',))
    permission['sources'][0]['allow_derived'] = True
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['amount', 'group'] if mode == 'field_denied' else ['when'], 'row_scope': {'start_date': '2026-09-01', 'end_date': '2026-09-03', 'filters': {'date_column': 'when'}} if mode == 'window_denied' else None, 'granularities': ['metadata'] if mode == 'metadata_only' else ['aggregate', 'metadata']}]
    author = authorize_existing_request(loop, permitted=['transform_data'], business_scope=permission, proposed=[ToolCall('original_group', 'transform_data', args)])
    rid, result = native_tool_receipt(loop, route, 'transform_data', args)
    assert rid and result['rows'] == 1 and (result['measurement_records'] == [{'group': 'A', 'amount_sum': 60, 'amount_count': 3}])
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    days, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['source_observation', 'observation_window', 'columns', 'when']]
    assert days['value'] == 5 and days['target']['output_scope']['fields'] == ['when']
    assert set(days['target']['observed_date_columns']['columns']) == {'when'}
    assert days['derivation']['operand_paths'] == [['source_observation', 'observation_window', 'columns', 'when', key] for key in ('min', 'max')]
    whole = next((row for row in claims if row['basis_refs'][0]['result_path'] == ['source_observation']))
    assert whole['target']['output_scope'] == {'fields': ['when', 'PRIVATE_DATE_Alice'], 'granularity': 'metadata', 'row_scope': None}
    from data_agent.agent.publication.products import tool_display_projection
    progress = tool_display_projection(loop.context, receipt, {'summary': encode(result), 'data': result})
    assert 'PRIVATE_DATE_Alice' not in encode(progress) and '2030-' not in encode(progress)
    runtime.publication_prompt(loop)
    read = loop._publication_runtime
    mechanical = read.snapshot.as_dict()
    assert freeze_host_snapshot(**mechanical).digest == read.snapshot.digest
    if mode == 'product' and route == 'registry':
        broken = deepcopy(mechanical)
        target = next((row['target'] for row in broken['claims'] if row['id'] == days['id']))
        target['observed_date_columns']['columns']['wrong_column'] = target['observed_date_columns']['columns'].pop('when')
        with pytest.raises(ContractError):
            freeze_host_snapshot(**broken)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    selected = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'claim' and row['ref'] == days['id']]
    assert whole['id'] not in {row['ref'] for row in model_product_slots(view).values()}
    allowed = mode in {'product', 'inline'}
    assert bool(selected) == allowed
    reviewer = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    loop.auxiliary_llm_client = reviewer
    content = []
    if mode == 'inline':
        slot, = [key for key, row in expand_answer_references(view).items() if row['kind'] == 'quantity' and row.get('claim_id') == days['id'] and (row['path'] == [])]
        reviewer.review_texts = {'Observed inclusive days: 5.'}
        selected = []
        content = [{'purpose': 'interpretation', 'runs': [{'text': 'Observed inclusive days: '}, {'ref': slot, 'decimals': 0}, {'text': '.'}]}]
    response = Response(tool_calls=[ToolCall('publish_original_days', 'submit_answer', {'products': selected, 'content': content})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and 'PRIVATE_DATE_Alice' not in body and ('2030-' not in body)
    if allowed:
        assert has_numeric_literal(body, 5) and '2026-09-01' in body and ('2026-09-05' in body) and ('采集截止' in body)
    else:
        assert not has_numeric_literal(body, 5) and '2026-09-05' not in body
        assert any((row['status'] != 'answered' for row in loop._accepted_answer['requirement_outcomes']))
    assert len(author.requests) == 1 and len(reviewer.audit_requests) <= 1
    answer = loop._accepted_answer
    paths = accepted_product_detail_paths(answer, 'claim', days['id'])
    assert (['target', 'observed_date_columns', 'columns', 'when'] in paths) == allowed
    assert not any(('PRIVATE_DATE_Alice' in path for path in paths))
    public, _ = build_view(answer, 'turn')
    assert public['body'] == body
    if route != 'registry':
        return
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    file = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = file.read_bytes()
    assert read_answer(loop.session_id, reference) == answer
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    if allowed:
        assert '2026-09-05' in encode(public)
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    text = answer['body']
    assert ('2026-09-05' in text) == allowed and 'PRIVATE_DATE_Alice' not in text and ('2030-' not in text)
    assert file.read_bytes() == raw
