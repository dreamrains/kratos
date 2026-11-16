from tests.support.review_observation import observe_review
from tests.support.publication_runtime import is_publication_review
from tests.support.publication_runtime import published_refs
from tests.support.publication_runtime import audit_reasons
from tests.test_trusted_publication_semantics import engine
"""Publication contract tests: tabular. Shared fixtures have one owner."""
from copy import deepcopy
from data_agent.agent.publication.contracts import encode
from tests.test_trusted_publication_semantics import execute
import hashlib
import json
import pytest
from tests.support.publication_runtime import _NativeProductModel, draft, request

@pytest.mark.parametrize("case",["mean_regular","mean_new","mean_gone","mean_missing","sum_zero","sum_many","sum_daily"])
def test_normal_app_contribution_observed_arithmetic_unknown_mean_scope_sse_save_refresh_export(engine,case):
    import io,hashlib,math
    import pandas as pd
    from tests.test_trusted_publication_native_families import _contribution_frame,_contribution_args
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_execution_plan
    from tests.support.rendered_text import table_rows,has_record,has_pair,has_number,visible_text
    from tests.test_trusted_publication_runtime import _s3_distribution_id_save
    _,cfg=engine;variant=case.split("_",1)[1];frame=_contribution_frame(variant)
    if variant=="zero":frame["amount"]=[-10.,10.,-20.,20.]
    elif variant=="many":frame=pd.DataFrame({"day":["2026-09-01"]*11+["2026-10-01"]*11,"group":["G"+str(i) for i in range(11)]*2,"amount":[float(i+1) for i in range(11)]+[float(2*(i+1)) for i in range(11)]})
    aggregation=case.split("_",1)[0];args=_contribution_args(aggregation,"experiment")
    if variant=="daily":args.update(period_a="2026-09-01~2026-09-02",period_b="2026-10-01~2026-10-04")
    params={"decomposition_dimension":"group","decomposition_aggregation":aggregation,"decomposition_date_col":"day","period_a":args["period_a"],"period_b":args["period_b"]}
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"metrics":["amount"],"parameters":dict(params,decomposition_output=output)}} for output in ["decomposition","observation","period_a","period_b"]]
    specs += [{"kind":"measurement","scope":{"datasets":["experiment"],"metrics":["amount"],"quantity":"difference","parameters":dict(params,decomposition_output="total_change")}}]
    if variant=="daily":specs.append({"kind":"table","scope":{"datasets":["experiment"],"metrics":["amount"],"parameters":dict(params,decomposition_output="daily_normalized")}})
    if variant=="zero":specs.append({"kind":"measurement","scope":{"datasets":["experiment"],"metrics":["amount"],"quantity":"relative_change","parameters":dict(params,decomposition_output="total_change_pct")}})
    content="分析上传数据，将其命名为experiment；按group分解amount的两期变化，保留完整分组、实际条数、未知均值与排除范围，不作因果归因。"
    model=_NativeProductModel(content,"experiment","contribute_decomposition",args,specs,expected_result_available=variant not in {'missing','zero'})
    auxiliary=_NativeProductModel(content,"experiment","contribute_decomposition",deepcopy(args),deepcopy(specs),expected_result_available=variant not in {'missing','zero'})
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_cb_"+case;data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    loop=manager.get(sid)
    assert model is not auxiliary and loop.client is model and loop.auxiliary_llm_client is auxiliary
    assert response.status_code==200 and not any(kind=="error" for kind,value in events)
    assert answer["audit_status"]=="reviewed" and saved["answer_ref"]["answer_id"]==answer["answer_id"]
    assert auxiliary.audit_requests and not model.audit_requests
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if variant in {"missing","zero"} else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    values={c["basis_refs"][0]["result_path"][0]:c["value"] for c in claims};rows={r["value"]:r for r in values["decomposition"]}
    expected={"mean_regular":15.,"mean_new":50.,"mean_gone":-50.,"mean_missing":15.,"sum_zero":0.,"sum_many":66.,"sum_daily":30.}[case]
    assert values["total_change"]==expected and sum(r["contribution"] for r in rows.values())==expected
    if variant=="new":assert rows["B"]["period_a_mean"] is None and rows["B"]["count_a"]==0 and rows["B"]["contribution"]==45.
    if variant=="gone":assert rows["B"]["period_b_mean"] is None and rows["B"]["count_b"]==0 and rows["B"]["contribution"]==-20.
    if variant=="many":assert set(rows)=={"G"+str(i) for i in range(11)} and all(rows["G"+str(i)]["contribution"]==i+1 for i in range(11))
    if variant=="zero":assert values["total_change_pct"] is None and all(r["contribution_pct"] is None for r in rows.values()) and "未知" in answer["body"]
    if variant=="daily":assert values["daily_normalized"]["daily_change"]==-2.5 and values["daily_normalized"]["daily_change_pct"]==-12.5
    audit=values["observation"];assert audit["source_rows"]==len(frame) and audit["excluded_rows"]==(3 if variant=="missing" else 0)
    assert values["period_a"]["rows"]==sum(r["count_a"] for r in rows.values()) and values["period_b"]["rows"]==sum(r["count_b"] for r in rows.values())
    assert "不识别因果" in answer["body"] and "abs(总变化)" in answer["body"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    assert any(m.get("answer_ref")==saved["answer_ref"] and m["content"]==answer["body"] for m in refreshed["messages"])
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown_file=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]
    assert markdown_file.is_file()
    markdown_bytes=markdown_file.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="contribute_decomposition")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]

    # Independent observation arithmetic from the original fixture, not the producer/revalidator.
    from datetime import date
    valid=[]
    for record in frame.to_dict("records"):
        try:day=date.fromisoformat(str(record["day"]))
        except (ValueError,TypeError):continue
        if pd.isna(record["group"]) or pd.isna(record["amount"]):continue
        valid.append(dict(day=day,group=str(record["group"]),amount=float(record["amount"])))
    a0,a1=[date.fromisoformat(x) for x in args["period_a"].split("~")]
    b0,b1=[date.fromisoformat(x) for x in args["period_b"].split("~")]
    a=[r for r in valid if a0<=r["day"]<=a1];b=[r for r in valid if b0<=r["day"]<=b1]
    a_value=sum(r["amount"] for r in a)/(len(a) if aggregation=="mean" else 1)
    b_value=sum(r["amount"] for r in b)/(len(b) if aggregation=="mean" else 1)
    change=b_value-a_value;expected_rows={}
    for group in sorted({r["group"] for r in a+b}):
        ga=[r["amount"] for r in a if r["group"]==group];gb=[r["amount"] for r in b if r["group"]==group]
        if aggregation=="mean":
            ma=sum(ga)/len(ga) if ga else None;mb=sum(gb)/len(gb) if gb else None
            wa=len(ga)/len(a);wb=len(gb)/len(b)
            term_a=wa*(ma-a_value) if ga else 0.;term_b=wb*(mb-a_value) if gb else 0.;part=term_b-term_a
            row=dict(value=group,count_a=len(ga),count_b=len(gb),period_a_mean=round(ma,4) if ma is not None else None,period_b_mean=round(mb,4) if mb is not None else None,weight_a=round(wa,4),weight_b=round(wb,4))
        else:
            part=sum(gb)-sum(ga);row=dict(value=group,count_a=len(ga),count_b=len(gb),period_a=round(sum(ga),4),period_b=round(sum(gb),4))
        row.update(contribution=round(part,4),contribution_pct=round(part/abs(change)*100,2) if change else None,direction="positive" if part>0 else "negative" if part<0 else "neutral")
        expected_rows[group]=row
    assert rows==expected_rows
    expected_audit=dict(source_rows=len(frame),effective_rows=len(valid),excluded_rows=len(frame)-len(valid),missing_time=1 if variant=="missing" else 0,invalid_time=1 if variant=="missing" else 0,missing_metric=1 if variant=="missing" else 0,missing_dimension=1 if variant=="missing" else 0,outside_period_rows=sum(not(a0<=r["day"]<=a1 or b0<=r["day"]<=b1) for r in valid),overlap_rows=sum(a0<=r["day"]<=a1 and b0<=r["day"]<=b1 for r in valid))
    assert audit==expected_audit
    expected_periods={}
    for key,items,lo,hi,value in [("period_a",a,a0,a1,a_value),("period_b",b,b0,b1,b_value)]:
        from datetime import timedelta
        dates=[lo+timedelta(days=i) for i in range((hi-lo).days+1)]
        expected_periods[key]=dict(rows=len(items),label=args[key],range=[str(lo),str(hi)],value=round(value,4),day_count=len(dates),weekday_count=sum(d.weekday()<5 for d in dates),weekend_count=sum(d.weekday()>=5 for d in dates))
        assert values[key]==expected_periods[key]
    if variant=="daily":assert values["daily_normalized"]==dict(daily_avg_a=20.,daily_avg_b=17.5,daily_change=-2.5,daily_change_pct=-12.5,note="Daily averages account for different period lengths")
    assert receipt["arguments"]==args and receipt["plan_sha256"]
    with use_agent_context(loop.context):original_plan=load_execution_plan(loop.context,receipt)
    assert original_plan["id"]==receipt["plan_id"] and original_plan["plan_sha256"]==receipt["plan_sha256"]
    original_step=next(step for step in original_plan["method_plan"] if step["step_id"]==receipt["step_id"])
    assert original_step["method"]=="contribute_decomposition" and original_step["method_parameters"]==args
    assert sum(r["tool_name"]=="contribute_decomposition" for r in loop.context.analysis_state.tool_receipts)==1 and model.calls.count("contribute_decomposition")==1
    assert any(o.get("file_sha256")==ticket["sha256"] for o in receipt["data_identities"]["experiment"].get("source_origins",[]))
    required_outputs={spec["scope"]["parameters"]["decomposition_output"] for spec in specs}
    observed_outputs=set();visible_products=[]
    for claim in claims:
        basis=claim["basis_refs"][0]
        if basis["tool_name"]!="contribute_decomposition":continue
        key=basis["result_path"][0]
        if key not in required_outputs:continue
        assert claim["value"]==values[key]
        assert basis["receipt_id"]==receipt["id"] and basis["data_identities"]==receipt["data_identities"]
        assert claim["target"]["business_product"]["parameters"]==dict(params,decomposition_output=key)
        assert claim["id"] in set(req.get("claim_ids",[]))|set(req.get("product_claim_ids",[]))
        traces=[t for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==claim["id"] and t.get("disposition")=="accepted"]
        assert traces
        for trace in traces:
            text=trace["rendered_text"];assert answer["body"][trace["start"]:trace["end"]]==text and req["id"] in trace["requirement_ids"]
            if key=="decomposition":
                shown=table_rows(text)[0]
                assert len(shown)==len(expected_rows)+1 and set(shown[0])==set(next(iter(expected_rows.values())))
                for row in expected_rows.values():assert has_record(text,row)
            elif key in expected_periods:
                period=expected_periods[key]
                for field,value in period.items():
                    if field=="range":
                        assert has_record(text,{"序号":1,"原值":value[0]}) and has_record(text,{"序号":2,"原值":value[1]})
                    elif isinstance(value,(int,float)):assert has_number(text,field,value)
                    else:assert has_pair(text,field,value)
            elif key=="observation":
                for field,value in expected_audit.items():assert has_number(text,field,value)
            elif key=="daily_normalized":
                for field,value in values[key].items():assert has_pair(text,field,value) if isinstance(value,str) else has_number(text,field,value)
            elif key=="total_change":assert claim["value"]==round(change,4) and has_number(text.split("\n\n",1)[0],key,round(change,4))
            else:assert claim["value"] is None and "未知" in visible_text(text.split("\n\n",1)[0])
            visible_products.append(dict(id=claim["id"],path=key,trace=trace))
        observed_outputs.add(key)
    assert observed_outputs==required_outputs
    _s3_distribution_id_save("normal_contribution_"+case,dict(case=case,raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,events=events,answer=answer,saved=saved,refreshed=refreshed,values=values,expected_rows=expected_rows,expected_periods=expected_periods,expected_audit=expected_audit,receipt=receipt,original_plan=original_plan,visible_products=visible_products,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_calls=auxiliary.calls,auxiliary_audit_requests=auxiliary.audit_requests,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))


@pytest.mark.parametrize("case",["regular","constant","collinear","short","missing","excluded","scope"])
def test_normal_app_factor_original_ols_unknown_and_scope_sse_save_refresh_export(engine,case):
    import io,hashlib,math
    from tests.test_trusted_publication_native_families import _factor_frame,_factor_args
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_execution_plan
    from tests.support.rendered_text import table_rows,has_record,has_pair,has_number,visible_text
    from tests.test_trusted_publication_runtime import _s3_distribution_id_save
    _,cfg=engine;frame=_factor_frame(case);args=_factor_args("experiment",unit_col="unit",time_col="time")
    features=["x","z","constant","text"] if case=="excluded" else ["x","z"];args["features"]=",".join(features)
    params={"factor_features":features,"factor_unit_col":"unit","factor_time_col":"time"}
    outputs=["estimates","observation","unit_observation","time_observation"]
    if case=="collinear":outputs.append("bivariate_associations")
    if case=="excluded":outputs.append("excluded_features")
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"metrics":["amount"],"parameters":dict(params,factor_output=output)}} for output in outputs]
    content="分析上传数据，将其命名为experiment；用原按行OLS和HC3交付amount与x、z的调整关联、真实筛样及单位时间范围，未知推断保留，不作因果归因。"
    model=_NativeProductModel(content,"experiment","attribution_analysis",args,specs,expected_result_available=case not in {'constant','collinear','short','missing','excluded'})
    auxiliary=_NativeProductModel(content,"experiment","attribution_analysis",deepcopy(args),deepcopy(specs),expected_result_available=case not in {'constant','collinear','short','missing','excluded'})
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_factor_"+case;data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    loop=manager.get(sid)
    assert model is not auxiliary and loop.client is model and loop.auxiliary_llm_client is auxiliary
    assert response.status_code==200 and not any(kind=="error" for kind,value in events)
    assert answer["audit_status"]=="reviewed" and saved["answer_ref"]["answer_id"]==answer["answer_id"]
    assert auxiliary.audit_requests and not model.audit_requests
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if case in {"constant","collinear","short","missing","excluded"} else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    values={c["basis_refs"][0]["result_path"][0]:c["value"] for c in claims}
    if case=="regular":assert {r["feature"]:r["coefficient"] for r in values["estimates"]}=={"x":round(2/math.sqrt(14),8),"z":round(3/math.sqrt(14),8)}
    if case=="constant":assert all(r["coefficient"] is None and r["p_value_holm"] is None and r["reliable"] is None for r in values["estimates"]) and "未知" in answer["body"]
    if case=="collinear":assert len(values["bivariate_associations"])==2
    if case=="excluded":assert set(values["excluded_features"])=={"constant","text"}
    audit=values["observation"];assert audit["source_rows"]==len(frame) and audit["excluded_rows"]==(3 if case=="missing" else 0)
    assert values["unit_observation"]["used_for_grouping"] is False and values["time_observation"]["used_for_correlation_correction"] is False
    if case=="scope":assert values["time_observation"]["invalid_rows"]==1 and values["time_observation"]["missing_rows"]==1 and values["unit_observation"]["missing_rows"]==1
    assert "不识别因果" in answer["body"] and "未按单位聚类" in answer["body"] and "独立性仍未验证" in answer["body"]
    assert "NaN" not in answer["body"] and "Infinity" not in answer["body"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    assert any(m.get("answer_ref")==saved["answer_ref"] and m["content"]==answer["body"] for m in refreshed["messages"])
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown_file=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]
    assert markdown_file.is_file()
    markdown_bytes=markdown_file.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="attribution_analysis")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]

    # Matrix/normal-form oracle independent of the production OLS/HC3 owner.
    import numpy as np
    import pandas as pd
    from scipy.stats import norm,t as student_t
    numeric={}
    for field in ["amount",*features]:
        vals=[]
        for value in frame[field]:
            try:vals.append(float(value))
            except (ValueError,TypeError):vals.append(float("nan"))
        numeric[field]=np.asarray(vals)
    mask=np.isfinite(np.column_stack([numeric[f] for f in ["amount","x","z"]])).all(axis=1)
    n=int(mask.sum());expected_estimates=[]
    if case=="short":
        assert numeric["x"].tolist()==[-1.,-1.,-1.] and numeric["z"].tolist()==[-1.,-1.,1.] and numeric["amount"].tolist()==[-6.,-4.,0.]
        assert mask.tolist()==[True,True,True] and n==3
    if case in {"constant","short"}:
        expected_estimates=[dict(feature=f,coefficient=None,confidence_interval_95=[None,None],p_value=None,p_value_holm=None,vif=None,reliable=None) for f in (["z"] if case=="short" else ["x","z"])]
    elif case!="collinear":
        x=np.column_stack([numeric[f][mask] for f in ["x","z"]]);y=numeric["amount"][mask]
        x=(x-x.mean(axis=0))/x.std(axis=0,ddof=0);y=(y-y.mean())/y.std(ddof=0)
        design=np.column_stack([np.ones(n),x]);inverse=np.linalg.inv(design.T@design);beta=inverse@design.T@y
        leverage=np.einsum("ij,jk,ik->i",design,inverse,design);residual=y-design@beta
        adjusted=residual/(1-leverage);covariance=inverse@(design.T@(design*adjusted[:,None]**2))@inverse
        se=np.sqrt(np.diag(covariance))[1:];raw=2*norm.sf(np.abs(beta[1:]/se));order=np.argsort(raw)
        corrected=np.empty(2);running=0.
        for rank,index in enumerate(order):running=max(running,min(1.,(2-rank)*raw[index]));corrected[index]=running
        vif=1/(1-float(np.corrcoef(x.T)[0,1])**2);critical=norm.ppf(.975)
        for i,field in enumerate(["x","z"]):
            lo,hi=beta[i+1]-critical*se[i],beta[i+1]+critical*se[i]
            expected_estimates.append(dict(feature=field,coefficient=round(float(beta[i+1]),8),confidence_interval_95=[round(float(lo),8),round(float(hi),8)],p_value=round(float(raw[i]),8),p_value_holm=round(float(corrected[i]),8),vif=round(vif,8),reliable=bool(corrected[i]<.05 and (lo>0 or hi<0))))
    assert values["estimates"]==expected_estimates
    expected_columns={}
    for field in ["amount",*features]:
        raw=frame[field];numbers=numeric[field];missing=raw.isna().to_numpy()
        expected_columns[field]=dict(missing_rows=int(missing.sum()),non_numeric_rows=int((~missing & np.isnan(numbers)).sum()),nonfinite_rows=int((~np.isnan(numbers) & ~np.isfinite(numbers)).sum()),used_for_filter=(field in {"amount","z"} if case=="short" else field in {"amount","x","z"}))
    expected_audit=dict(source_rows=len(frame),effective_rows=n,excluded_rows=len(frame)-n,columns=expected_columns)
    assert audit==expected_audit
    selected=frame.loc[mask];units=[None if pd.isna(v) else str(v) for v in selected["unit"]]
    from collections import Counter
    counts=Counter(v for v in units if v is not None)
    expected_unit=dict(column="unit",supplied=True,effective_rows=n,missing_rows=units.count(None),distinct_units=len(counts),repeated_units=sum(v>1 for v in counts.values()),rows_in_repeated_units=sum(v for v in counts.values() if v>1),used_for_grouping=False,used_as_feature=False)
    from datetime import datetime
    times=[];missing_time=invalid_time=0
    for value in selected["time"]:
        if pd.isna(value):missing_time+=1;continue
        try:times.append(datetime.fromisoformat(str(value)).isoformat())
        except ValueError:invalid_time+=1
    expected_time=dict(column="time",supplied=True,effective_rows=n,missing_rows=missing_time,invalid_rows=invalid_time,valid_rows=len(times),distinct_times=len(set(times)),duplicate_rows=len(times)-len(set(times)),range=[min(times),max(times)] if times else [None,None],used_for_correlation_correction=False,used_as_feature=False)
    assert values["unit_observation"]==expected_unit and values["time_observation"]==expected_time
    if case=="collinear":
        expected_associations=[]
        for field in ["x","z"]:
            x=numeric[field][mask];y=numeric["amount"][mask];r=float(np.dot(x-x.mean(),y-y.mean())/math.sqrt(np.dot(x-x.mean(),x-x.mean())*np.dot(y-y.mean(),y-y.mean())))
            pvalue=float(2*student_t.sf(abs(r)*math.sqrt((n-2)/(1-r*r)),n-2))
            expected_associations.append(dict(feature=field,pearson_r=round(r,8),p_value=round(pvalue,8),n_pairs=n))
        assert values["bivariate_associations"]==expected_associations
    assert receipt["arguments"]==args and receipt["plan_sha256"]
    with use_agent_context(loop.context):original_plan=load_execution_plan(loop.context,receipt)
    assert original_plan["id"]==receipt["plan_id"] and original_plan["plan_sha256"]==receipt["plan_sha256"]
    original_step=next(step for step in original_plan["method_plan"] if step["step_id"]==receipt["step_id"])
    assert original_step["method"]=="attribution_analysis" and original_step["method_parameters"]==args
    assert sum(r["tool_name"]=="attribution_analysis" for r in loop.context.analysis_state.tool_receipts)==1 and model.calls.count("attribution_analysis")==1
    assert any(o.get("file_sha256")==ticket["sha256"] for o in receipt["data_identities"]["experiment"].get("source_origins",[]))
    visible_products=[];observed_outputs=set()
    for claim in claims:
        basis=claim["basis_refs"][0]
        if basis["tool_name"]!="attribution_analysis":continue
        key=basis["result_path"][0]
        if key not in outputs:continue
        assert claim["value"]==values[key]
        assert basis["receipt_id"]==receipt["id"] and basis["data_identities"]==receipt["data_identities"]
        assert claim["target"]["business_product"]["parameters"]==dict(params,factor_output=key)
        assert claim["id"] in set(req.get("claim_ids",[]))|set(req.get("product_claim_ids",[]))
        traces=[t for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==claim["id"] and t.get("disposition")=="accepted"]
        assert traces
        for trace in traces:
            text=trace["rendered_text"];assert answer["body"][trace["start"]:trace["end"]]==text and req["id"] in trace["requirement_ids"]
            if key=="estimates":
                if case=="short":
                    assert claim["target"].get("completion_gap",{}).get("status")=="evidence_insufficient"
                    assert "x（constant_or_non_numeric）" in visible_text(text)
                if not expected_estimates:assert "该结果为空（0项）。" in text
                else:
                    shown=table_rows(text)[0]
                    assert len(shown)==len(expected_estimates)+1 and [r[shown[0].index("feature")] for r in shown[1:]]==[r["feature"] for r in claim["value"]]
                    for i,row in enumerate(expected_estimates,1):
                        assert has_record(text,{k:v for k,v in row.items() if k!="confidence_interval_95"})
                        marker="\n\n第 "+str(i)+" 项\n\n";assert text.count(marker)==1
                        section=text.split(marker,1)[1]
                        if i<len(expected_estimates):section=section.split("\n\n第 "+str(i+1)+" 项\n\n",1)[0]
                        interval=section.split("confidence\\_interval\\_95\n\n",1)[1]
                        for ordinal,value in enumerate(row["confidence_interval_95"],1):assert has_record(interval,{"序号":ordinal,"原值":value})
            elif key=="observation":
                for field in ["source_rows","effective_rows","excluded_rows"]:assert has_number(text,field,expected_audit[field])
                for field,counts in expected_columns.items():assert has_record(text,dict({"条目":field},**counts))
            elif key in {"unit_observation","time_observation"}:
                oracle=expected_unit if key=="unit_observation" else expected_time
                for field,value in oracle.items():
                    if field=="range":
                        for ordinal,item in enumerate(value,1):assert has_record(text,{"序号":ordinal,"原值":item})
                    elif isinstance(value,bool):assert has_pair(text,field,"true" if value else "false")
                    elif isinstance(value,(int,float)):assert has_number(text,field,value)
                    else:assert has_pair(text,field,value)
            elif key=="excluded_features":
                assert values[key]=={"constant":"constant_or_non_numeric","text":"constant_or_non_numeric"}
                for field,value in values[key].items():assert has_pair(text,field,value)
            else:
                shown=table_rows(text)[0];assert len(shown)==3
                for row in expected_associations:assert has_record(text,row)
            visible_products.append(dict(id=claim["id"],path=key,trace=trace))
        observed_outputs.add(key)
    assert observed_outputs==set(outputs)
    _s3_distribution_id_save("normal_factor_"+case,dict(case=case,raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,events=events,answer=answer,saved=saved,refreshed=refreshed,values=values,expected_estimates=expected_estimates,expected_audit=expected_audit,expected_unit=expected_unit,expected_time=expected_time,receipt=receipt,original_plan=original_plan,visible_products=visible_products,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_calls=auxiliary.calls,auxiliary_audit_requests=auxiliary.audit_requests,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))


@pytest.mark.parametrize("case",["linear","zero","constant","missing","irregular","many","short"])
def test_normal_app_time_series_original_windows_heuristics_scope_sse_save_refresh_export(engine,case):
    import io,hashlib
    from tests.test_trusted_publication_native_families import _time_series_frame,_time_series_args
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;frame=_time_series_frame(case);args=_time_series_args("experiment")
    params={"time_series_date_col":"day","time_series_value_col":"amount"}
    outputs=["statistics","trend","observation","date_range"]
    if len(frame)>=10:outputs.extend(["window_comparisons","change_points"])
    if len(frame)>=14:outputs.extend(["autocorrelation","seasonality"])
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"metrics":["amount"],"parameters":dict(params,time_series_output=output)}} for output in outputs]
    content="分析上传数据，将其命名为experiment；按原逐记录算法交付amount的时间统计、趋势和完整滑窗、自相关候选，公开有效范围与未知值，不作季节性或预测验证。"
    model=_NativeProductModel(content,"experiment","analyze_time_series",args,specs,expected_result_available=case not in {'zero','constant','missing','short'})
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_timeseries_"+case;data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if case in {"zero","constant","missing","short"} else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    values={c["basis_refs"][0]["result_path"][0]:c["value"] for c in claims}
    audit=values["observation"];assert audit["source_rows"]==len(frame) and audit["excluded_rows"]==(4 if case=="missing" else 0)
    if case=="linear":assert values["statistics"]["mean"]==15.5 and values["trend"]["slope"]==1. and len(values["autocorrelation"])==15
    if case=="zero":
        mid=next(r for r in values["window_comparisons"] if r["index"]==15)
        assert mid["absolute_change"]==10. and mid["change_pct"] is None and mid["threshold_exceeded"] is None
    if case=="many":assert len(values["window_comparisons"])==len(values["change_points"])==24 and {r["index"] for r in values["change_points"]}==set(range(8,32))
    if case=="constant":assert values["seasonality"]["autocorrelation"] is None and values["trend"]["p_value"] is None
    if case=="short":assert values["trend"]["slope"] is None and values["statistics"]["mean"]==1.5
    if case=="irregular":assert values["trend"]["slope"]==1. and audit["duplicate_date_rows"]==1 and audit["unique_dates"]==3
    if "seasonality" in values:assert values["seasonality"]["seasonality_validated"] is False
    assert "不证明季节性" in answer["body"] and "每条排序观测" in answer["body"] and "未校正时间相关" in answer["body"]
    assert "NaN" not in answer["body"] and "Infinity" not in answer["body"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="analyze_time_series")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]


@pytest.mark.parametrize("case",["hourly","single","missing","duplicates","short","irregular"])
def test_normal_app_forecast_original_points_unknown_bands_scope_sse_save_refresh_export(engine,case):
    import io,hashlib
    import pandas as pd
    from tests.test_trusted_publication_native_families import _forecast_frame,_forecast_args
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;frame=_forecast_frame(case);args=_forecast_args("experiment",case=case)
    params={"forecast_periods":args["periods"],"forecast_date_col":"day","forecast_method":"auto"}
    outputs=["forecast","observation"] if case in {"short","irregular"} else ["forecast","backtest","interval","observation","date_range"]
    specs=[{"kind":"forecast" if output=="forecast" else "table","scope":{"datasets":["experiment"],"metrics":["amount"],"parameters":dict(params,forecast_output=output)}} for output in outputs]
    content="分析上传数据，将其命名为experiment；按原auto有序留出末值/线性候选交付amount未来点预测、真实有效范围及残差启发带，保留完整时间戳和未知边界，不声称95%预测覆盖。"
    model=_NativeProductModel(content,"experiment","forecast",args,specs,expected_result_available=case not in {'single','missing','short','irregular'})
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_forecast46_"+case;data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if case in {"single","missing","short","irregular"} else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    values={c["basis_refs"][0]["result_path"][0]:c["value"] for c in claims}
    audit=values["observation"];assert audit["source_rows"]==len(frame) and audit["excluded_rows"]==(5 if case=="missing" else 0)
    if case=="hourly":
        assert [r["yhat"] for r in values["forecast"]]==[31.,32.,33.]
        assert [pd.Timestamp(r["date"]) for r in values["forecast"]]==list(pd.date_range("2026-09-02 06:00:00",periods=3,freq="h"))
    if case=="duplicates":assert [r["yhat"] for r in values["forecast"]]==[62.,64.,66.] and audit["collapsed_duplicate_rows"]==30
    if case=="single":
        assert values["forecast"][0]["yhat"]==round(float(frame.amount.iloc[-1]),8)
        assert values["forecast"][0]["yhat_lower"] is values["forecast"][0]["yhat_upper"] is None
    if case in {"short","irregular"}:assert "forecast" not in values
    else:
        assert values["interval"]["coverage_probability"] is None and values["interval"]["future_uncertainty_validated"] is False
        assert "未校准" in answer["body"] and "不表示95%预测覆盖" in answer["body"]
    assert "NaN" not in answer["body"] and "Infinity" not in answer["body"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="forecast")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]


@pytest.mark.parametrize("case",["regular","missing","nonfinite","unknown","zero","invalid_date","new_group","ratio","ratio_missing"])
def test_normal_app_period_comparison_real_sums_unknown_scope_sse_save_refresh_export(engine,case):
    import io,hashlib
    from tests.test_trusted_publication_native_families import _periods_frame,_periods_args
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;frame=_periods_frame("regular" if case.startswith("ratio") else case);args=_periods_args("experiment")
    if case=="new_group":args["dimensions"]="group"
    if case.startswith("ratio"):
        frame["orders"]=1.
        if case=="ratio_missing":frame.loc[0,"orders"]=None
        args.update(metrics="cost_per_order",metric_formulas={"cost_per_order":{"operator":"ratio_of_sums","numerator":"amount","denominator":"orders"}})
    metric=args["metrics"];params={"comparison_date_col":"day","comparison_dimensions":["group"] if case=="new_group" else [],"comparison_formulas":args.get("metric_formulas",{}),"period_a":args["period_a"],"period_b":args["period_b"]}
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"metrics":[metric],"parameters":dict(params,comparison_output=output)}} for output in ["comparison","observation"]]
    content="分析上传数据，将其命名为experiment；比较2026-09-01至2026-09-02与2026-09-03至2026-09-04两个含首尾日期窗口的原数值合计、差值、日均或显式窗口比率，交付真实各期各组范围和未知值，不把未观测补零，不声称显著或因果。"
    model=_NativeProductModel(content,"experiment","compare_periods",args,specs,expected_result_available=case in {"regular","ratio"})
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_periods48_"+case;data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("answered" if case in {"regular","ratio"} else "partial"),answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    values={c["basis_refs"][0]["result_path"][0]:c["value"] for c in claims}
    audit=values["observation"];assert audit["source_rows"]==len(frame) and audit["date_excluded_rows"]==(2 if case=="invalid_date" else 0)
    if case=="new_group":
        item=next(r for r in values["comparisons"] if r["dimension"]=="B")[metric]
        assert item["exact_aggregates"]=={"a":None,"b":40.,"diff":None} and item["observation"]["a"]["source_rows"]==0
    else:
        item=values["metrics"][metric];expected={"regular":30.,"missing":20.,"nonfinite":20.,"unknown":None,"zero":0.,"invalid_date":30.,"ratio":15.,"ratio_missing":None}[case]
        assert item["exact_aggregates"]["period_a"]==expected and item["exact_aggregates"]["period_b"]==(35. if case.startswith("ratio") else 70.)
        if not case.startswith("ratio"):assert item["daily_avg_b"]==35. and item["observation"]["period_b"]["effective_rows"]==2
        else:assert item["aggregation"]["operand_sums"]["period_b"]=={"numerator":70.,"denominator":2.}
    assert "描述性算术" in answer["body"] and "不授予因果或预测验证" in answer["body"]
    assert "NaN" not in answer["body"] and "Infinity" not in answer["body"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="compare_periods")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]


@pytest.mark.parametrize("tool,case,compact",[("quick_profile","unused_missing",False),("quick_profile","infinite",True),("assess_readiness","infinite",False),("assess_readiness","regular",False)])
def test_normal_app_diagnostic_actual_columns_method_boundary_sse_save_refresh_export(engine,tool,case,compact):
    import io,hashlib,pandas as pd
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;frame=pd.DataFrame({"amount":[1.,2.,3.]})
    if case=="infinite":frame.loc[1,"amount"]=float("inf")
    if case=="unused_missing":frame["unused"]=None
    args={"name":"experiment",**({"compact":compact} if tool=="quick_profile" else {"intent":"classification"})}
    params={"profile_compact":compact} if tool=="quick_profile" else {"readiness_intent":"classification"}
    status_key="readiness" if tool=="quick_profile" else "overall"
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"parameters":dict(params,diagnostic_output=key)}} for key in ["column_diagnostics",status_key]]
    content="请载入上传数据为experiment，交付列级基础诊断和检查状态；无关列问题不能阻断独立分析，诊断不代表任何方法前提已验证。"
    model=_NativeProductModel(content,"experiment",tool,args,specs);manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_diagnostic49_"+tool+"_"+case;data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]=="answered",answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')];values={c["basis_refs"][0]["result_path"][0]:c["value"] for c in claims}
    assert values[status_key]=="ready_with_warnings"
    assert values["column_diagnostics"]["amount"]["source_rows"]==3
    assert values["column_diagnostics"]["amount"]["nonfinite_count"]==(1 if case=="infinite" else 0)
    if case=="unused_missing":assert values["column_diagnostics"]["unused"]["missing_count"]==3
    assert "具体可行性由所选方法" in answer["body"] and "不授予统计、预测或因果验证" in answer["body"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]==tool)
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]


def test_rehearsal_reads_exact_shared_business_and_delivery_scopes_from_public_view():
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    scopes=[{"datasets":["original"],"metrics":["amount"]},
            {"datasets":["original"],"parameters":{"period_a":"2026-09-01~2026-09-02","period_b":"2026-09-03~2026-09-04"},"quantity":"sum"}]
    view={"snapshot_digest":"frozen","requirements":[],"claims":[],"artifacts":[],
          "model_view_schema":"publication_model_view.v1","catalog_context":{"scopes":scopes},
          "execution_targets":[{"id":"original_goal","business_scope_ref":0,"necessary_deliveries":[{"id":"original_delivery","scope_ref":1}]}]}
    before=deepcopy(view)
    decoded=ScriptedClient._current_host_snapshot([],"</accepted_answer_contract>\n"+encode(view))
    target=decoded["execution_targets"][0]
    assert target["business_scope"]==scopes[0] and target["necessary_deliveries"][0]["scope"]==scopes[1]
    assert "business_scope_ref" not in target and "scope_ref" not in target["necessary_deliveries"][0]
    assert decoded["snapshot_digest"]==view["snapshot_digest"] and view==before


@pytest.mark.parametrize("fmt,replace,fault", [(f, r, "") for f in ["csv", "tsv", "excel", "json", "jsonl"] for r in [False, True]] + [("csv", True, f) for f in ["clean", "derive", "persist", "meta", "trust", "state"]])
def test_normal_app_file_formats_reload_before_plan_preserve_exact_sources_and_delivery(engine, monkeypatch, fmt, replace, fault):
    import io
    import pandas as pd
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response, ToolCall
    _, cfg = engine
    suffix = {"excel": "xlsx"}.get(fmt, fmt)
    def payload(frame):
        if fmt == "excel":
            stream = io.BytesIO(); frame.to_excel(stream, index=False); return stream.getvalue()
        if fmt in {"csv", "tsv"}: return frame.to_csv(index=False, sep="\t" if fmt == "tsv" else ",").encode("utf-8")
        return frame.to_json(orient="records", lines=fmt == "jsonl", force_ascii=False).encode("utf-8")
    data = payload(pd.DataFrame({"amount": [11, 29], "label": ["甲", "乙"]}))
    second = cfg.workspace_resolved / "inbox" / ("replacement." + suffix)
    second.parent.mkdir(parents=True, exist_ok=True)
    second_bytes = payload(pd.DataFrame({"amount": [7, 13, 22], "label": ["新甲", "新乙", "新丙"]}))
    second.write_bytes(second_bytes)
    content = "载入上传数据，将其命名为experiment；报告当前实际记录数。"
    class FileModel(_NativeProductModel):
        phase=0;reconfigured=False
        def chat(self,messages,system='',**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kw.get('tools')):
                return super().chat(messages,system=system,**kw)
            if not is_publication_review(system) and self.phase==1 and not self.reconfigured:
                self.reconfigured=True;self.bind_new_business=False
                self.actions=[('reload_data',{'name':'experiment','source':'replacement.'+suffix})]
                if not fault:self.actions += [('replace_current_analysis_source',{'data':'experiment','replacement':'experiment'}),('quick_profile',{'name':'experiment'}),('describe_dataset',{'name':'experiment','record_count':True,'sum_columns':[]})]
            response=super().chat(messages,system=system,**kw)
            if not is_publication_review(system) and response.tool_calls and response.tool_calls[0].name=='submit_answer':
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                response.tool_calls[0].arguments['products']=[slot for slot,p in view['product_slots'].items() if p['kind']=='claim' and p.get('target',{}).get('tool')=='describe_dataset' and p['target'].get('statistic')=='rows']
            return response
    model=FileModel(content,'experiment','describe_dataset',{'name':'experiment','record_count':True,'sum_columns':[]},[],
        [('quick_profile',{'name':'experiment'}),('start_analysis',{'datasets':['experiment']})])
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app(); app.config["agent_manager"] = manager
    sid = "s3_file_" + fmt + ("_reload" if replace else "_load")
    with app.test_client() as http:
        ticket = http.post("/api/upload", data={"file": (io.BytesIO(data), "experiment." + suffix)}, content_type="multipart/form-data").get_json()
        assert ticket["sha256"] == "sha256:" + hashlib.sha256(data).hexdigest(); model.ticket = ticket
        response = http.post("/api/chat", json={"session_id": sid, "message": content, "uploads": [ticket]})
        events = [(b.split("\n", 1)[0][7:], json.loads(b.split("\ndata: ", 1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends = [d for e, d in events if e == "turn_end"]
        assert len(ends) == 1 and ends[0]["status"] == "completed", events
        prior_saved = load_session(sid)["messages"][-1]
        prior_answer = read_answer(sid, prior_saved["answer_ref"])
        assert prior_answer["requirement_outcomes"][0]["status"] == "answered"
        if replace:
            model.phase = 1; model.step = 0
            model.content = "明确加载replacement新版并替换原目标，报告experiment新版实际记录数。"
            if fault:
                import data_agent.tools.data_clean as clean
                from data_agent.session.workspace import Workspace
                from data_agent.tools import data_io
                from data_agent.agent.analysis_state import AnalysisSessionState
                owner, method = ((clean, "auto_clean") if fault == "clean" else
                                 (Workspace, "derive") if fault == "derive" else
                                 (Workspace, "persist_dataset") if fault == "persist" else
                                 (Workspace, "save_meta") if fault == "meta" else
                                 (data_io, "_persist_trust_record") if fault == "trust" else
                                 (AnalysisSessionState, "save"))
                original = getattr(owner, method)
                def fail(*a, **kw):
                    if fault in {"persist", "meta", "state"}:
                        import inspect
                        if not any(f.function == "commit" and f.filename.endswith("data_io.py") for f in inspect.stack()):
                            return original(*a, **kw)
                    if fault != "clean": original(*a, **kw)
                    raise RuntimeError("injected app ingestion " + fault)
                monkeypatch.setattr(owner, method, fail)
            response = http.post("/api/chat", json={"session_id": sid, "message": model.content})
            events = [(b.split("\n", 1)[0][7:], json.loads(b.split("\ndata: ", 1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
            ends = [d for e, d in events if e == "turn_end"]
            assert len(ends)==1 and ends[0]['status']==('failed' if fault else 'completed'),events
            assert read_answer(sid,prior_saved['answer_ref'])==prior_answer
            if fault:
                host=manager.get(sid);state=host.context.analysis_state
                assert state.accepted_answers==[prior_saved['answer_ref']]
                assert not any(r['tool_name']=='reload_data' for r in state.tool_receipts)
                from contextvars import Context
                from data_agent.agent.context import use_agent_context
                def check_rollback_sources():
                    with use_agent_context(host.context):
                        assert host.context.workspace._publication_data_identity('experiment')['source_origins'][0]['file_sha256']==ticket['sha256']
                        assert not host.context.workspace._publication_data_identity('experiment__history')
                Context().run(check_rollback_sources)
                assert [n for n in model.calls if n not in {'tool_search','load_data'}]==['quick_profile','start_analysis','describe_dataset','reload_data']
                refreshed=http.get('/api/sessions/'+sid).get_json()
                assert any(m.get('answer_ref')==prior_saved['answer_ref'] for m in refreshed['messages'])
                (cfg.sessions_resolved/sid/'rollback-original.json').write_text(json.dumps({'fault':fault,'events':events,'answer':prior_answer,'state':state.to_dict(),'Provider':0},ensure_ascii=False,indent=2),'utf-8')
                return
        refreshed = http.get("/api/sessions/" + sid).get_json()
    saved = load_session(sid)["messages"][-1]; answer = read_answer(sid, saved["answer_ref"])
    assert answer["body"] == saved["content"] == ends[0]["reply_content"]
    req = next(r for r in answer["source_snapshot"]["requirements"] if not r["withdrawn"])
    assert next(o for o in answer["requirement_outcomes"] if o["requirement_id"] == req["id"])["status"] == ("evidence_insufficient" if fault else "answered"), answer
    assert [c["value"] for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')] == ([] if fault else [3 if replace else 2])
    from data_agent.agent.context import use_agent_context
    with use_agent_context(manager.get(sid).context):
        ws = manager.get(sid).context.workspace
        identity = ws._publication_data_identity("experiment")
        assert identity["source_origins"][0]["file_sha256"] == "sha256:" + hashlib.sha256(second_bytes if replace and not fault else data).hexdigest()
        from data_agent.session.workspace_metadata import workspace_metadata_datasets
        meta = workspace_metadata_datasets(json.loads((cfg.sessions_resolved / sid / "workspace_meta.json").read_text(encoding="utf-8")))
        parents = [item["data_identity"] for item in meta.values() if item["data_identity"]["version_id"] in identity["parent_version_ids"]]
        assert len(parents) == 1 and parents[0]["role"] == "raw"
        assert parents[0]["source_origins"] == identity["source_origins"]
        if replace and not fault:
            assert ws._publication_data_identity("experiment__history")["source_origins"][0]["file_sha256"] == ticket["sha256"]
            assert ws._publication_data_identity("experiment__history")["version_id"] != identity["version_id"]
    chain = ["quick_profile", "start_analysis", "describe_dataset"]
    assert [n for n in model.calls if n not in {'tool_search','load_data'}]==chain+(['reload_data','replace_current_analysis_source','quick_profile','describe_dataset'] if replace else [])
    if replace:
        active=manager.get(sid).context.analysis_state.answer_requirements[0]
        assert active['business_changes'][-1]['operation']=='replace_source' and active['business_changes'][-1]['data']=='experiment'
    receipt = next(r for r in reversed(manager.get(sid).context.analysis_state.tool_receipts) if r["tool_name"] == "describe_dataset")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_")
    assert any(m.get("answer_ref") == saved["answer_ref"] for m in refreshed["messages"])
    exported = export_assistant_reply(sid, answer["body"], "md",reply_id=saved["reply_id"])
    assert answer["body"] in (cfg.sessions_resolved / sid / "reports" / exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")


def test_pending_multisource_replacement_only_requires_load_for_attempted_source(engine):
    import pandas as pd
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.agent.publication.facts import load_execution_plan
    loop, cfg = engine; ws = loop.context.workspace; state = loop.context.analysis_state
    from data_agent.tools.data_io import load_data, reload_data
    # Materialize only the original fixture inputs through the existing loader.
    # This setup is separate from the two finite-authorized canonical turns below.
    initial_frames = {"orders": ws.get("orders").copy(deep=True), "stable": pd.DataFrame({"amount": [5, 6]})}
    for name, frame in initial_frames.items():
        initial_source = cfg.workspace_resolved / "inbox" / ("original_" + name + ".csv")
        initial_source.parent.mkdir(parents=True, exist_ok=True)
        initial_source.write_bytes(frame.to_csv(index=False).encode("utf-8"))
        loaded = json.loads((reload_data if name == "orders" else load_data)(str(initial_source), name))
        assert loaded["status"] == "loaded" and loaded["dataset"] == name
        assert ws.get(name).shape == frame.shape and ws.get(name)["amount"].tolist() == frame["amount"].tolist()
    stable = deepcopy(ws._publication_data_identity("stable"))
    original_orders = deepcopy(ws._publication_data_identity("orders"))
    specs = [{"kind": "measurement", "scope": {"datasets": [n], "quantity": "rows"}} for n in ["orders", "stable"]]
    actions = [("start_analysis", {"datasets": ["orders", "stable"]})]
    actions += [("describe_dataset", {"name": name, "record_count": True, "sum_columns": []}) for name in ["orders", "stable"]]
    initial = _NativeProductModel("", None, None, None, specs, actions, expected_root_kind="result", terminal_content=[],
        product_filters=[{"kind": "claim", "tool": "describe_dataset", "quantity": "rows"}],
        authorization_permissions=("tool_search", "start_analysis", "describe_dataset"))
    loop.client = loop.auxiliary_llm_client = initial
    first = loop.run_turn_structured("统计两表记录数")
    assert first.content and len(state.accepted_answers) == 1
    prior_ref = deepcopy(state.accepted_answers[0]); prior_answer = read_answer(loop.session_id, prior_ref)
    prior_path = cfg.sessions_resolved / loop.session_id / prior_ref["path"]; prior_bytes = prior_path.read_bytes()
    prior_claims = [c for c in prior_answer["source_snapshot"]["claims"] if c["id"] in published_refs(prior_answer, "claim")]
    assert {(c["target"]["dataset"], c["value"]) for c in prior_claims} == {("orders", 12), ("stable", 2)}
    assert prior_answer["audit_status"] == "reviewed" and len(initial.audit_requests) == len(initial.authorization_requests) == 1
    assert all(o["status"] == "answered" for o in prior_answer["requirement_outcomes"])
    owner_id = state.active_business_requirement_id
    owner = next(r for r in state.answer_requirements if r["id"] == owner_id)
    assert owner["business_requirement_id"] == owner_id and owner["original_text"] == "统计两表记录数"
    assert owner["source_data_identities"] == {"orders": original_orders, "stable": stable}
    content = "加载orders新版替换原目标，保留stable同版并统计两表记录数。"
    source = cfg.workspace_resolved / "inbox" / "orders_new.csv"; source.parent.mkdir(parents=True, exist_ok=True); source.write_text("amount\n99\n", encoding="utf-8")
    args = {"source": str(source), "name": "orders"}
    before_receipts = {r["id"] for r in state.tool_receipts}
    actions = [("reload_data", args), ("replace_current_analysis_source", {"data": "orders", "replacement": "orders"})]
    actions += [("describe_dataset", {"name": name, "record_count": True, "sum_columns": []}) for name in ["orders", "stable"]]
    replacement = _NativeProductModel("", None, None, None, specs, actions, expected_root_kind="result", terminal_content=[],
        product_filters=[{"kind": "claim", "tool": "describe_dataset", "quantity": "rows"},
            {"kind": "effect", "action": "reload_data"}, {"kind": "effect", "action": "replace_current_analysis_source"}],
        authorization_permissions=("tool_search", "reload_data", "replace_current_analysis_source", "describe_dataset"))
    assert replacement.bind_new_business is False
    loop.client = loop.auxiliary_llm_client = replacement
    final = loop.run_turn_structured(content)
    assert final.content and len(state.accepted_answers) == 2
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    selected = [c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer, "claim")]
    assert {(c["target"]["dataset"], c["value"]) for c in selected} == {("orders", 1), ("stable", 2)}
    assert answer["audit_status"] == "reviewed" and len(replacement.audit_requests) == len(replacement.authorization_requests) == 1
    assert all(o["status"] == "answered" for o in answer["requirement_outcomes"])
    assert prior_path.read_bytes() == prior_bytes and read_answer(loop.session_id, prior_ref) == prior_answer
    assert state.active_business_requirement_id == owner_id
    owner = next(r for r in state.answer_requirements if r["id"] == owner_id)
    assert owner["source_data_identities"]["stable"] == stable == ws._publication_data_identity("stable")
    assert owner["source_data_identities"]["orders"] == ws._publication_data_identity("orders")
    assert owner["source_data_identities"]["orders"]["fingerprint"] != original_orders["fingerprint"]
    # The completed plan denies model-facing raw reads. Inspect the durable
    # original through its existing read-only owner without granting a scope.
    assert loop.context.workspace_scope.phase == "synthesis"
    assert ws.get("orders") is None and ws.get("stable") is None
    from data_agent.session.workspace import _read_persisted_snapshot
    for name, expected_values in (("orders", [99]), ("stable", [5, 6])):
        persisted = _read_persisted_snapshot(loop.session_id, name, sessions_root=cfg.sessions_resolved)
        assert persisted is not None
        saved_meta, saved_frame = persisted
        current_receipts = [r for r in state.tool_receipts if r["id"] not in before_receipts
                            and r["tool_name"] == "describe_dataset" and r["arguments"]["name"] == name]
        assert len(current_receipts) == 1
        assert (saved_meta["data_identity"] == current_receipts[0]["data_identities"][name]
                == owner["source_data_identities"][name] == ws._publication_data_identity(name))
        assert saved_frame["amount"].tolist() == expected_values
    new_receipts = [r for r in state.tool_receipts if r["id"] not in before_receipts]
    loaded = [r for r in new_receipts if r["tool_name"] in {"load_data", "reload_data"}]
    assert len(loaded) == 1 and loaded[0]["tool_name"] == "reload_data" and loaded[0]["arguments"] == args
    assert [name for name in replacement.calls if name != "tool_search"] == ["reload_data", "replace_current_analysis_source", "describe_dataset", "describe_dataset"]
    change = owner["business_changes"][-1]
    assert change["operation"] == "replace_source" and change["data"] == change["replacement"] == "orders"
    assert change["reload_receipt_id"] == loaded[0]["id"] and change["old_identity"] == original_orders
    assert change["new_identity"] == ws._publication_data_identity("orders")
    measurements = [r for r in new_receipts if r["tool_name"] == "describe_dataset"]
    assert {r["arguments"]["name"] for r in measurements} == {"orders", "stable"} and len(measurements) == 2
    for receipt in measurements:
        plan = load_execution_plan(loop.context, receipt)
        step = next(s for s in plan["method_plan"] if s["step_id"] == receipt["step_id"])
        assert step["combination_mode"] == "independent" and step["dataset_inputs"] == [receipt["arguments"]["name"]]
        assert receipt["required_delivery_ids"] == [d["id"] for d in receipt["execution_deliveries"]]
        assert receipt["required_delivery_ids"] and receipt["request_requirement_id"] in receipt["requirement_ids"]


@pytest.mark.parametrize("case", ["select", "with", "empty", "collision"])
def test_normal_app_sql_snapshot_plan_delivery_and_failed_replacement(engine, tmp_path, case):
    import sqlalchemy
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.context import use_agent_context
    _, cfg = engine
    database = tmp_path / "app.sqlite"
    connection = "sqlite:///" + str(database)
    db = sqlalchemy.create_engine(connection)
    with db.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE incoming (amount INTEGER, code TEXT)")
        conn.exec_driver_sql("INSERT INTO incoming VALUES (7, '12%'), (13, '2026-10-11'), (22, 'raw')")
    db.dispose()
    query = "WITH observed AS (SELECT * FROM incoming) SELECT * FROM observed" if case == "with" else "SELECT * FROM incoming"
    if case == "empty": query += " WHERE 1=0"
    content = "从指定数据库载入查询结果，命名为experiment，报告本次查询实际记录数。"
    specs = [{"kind":"measurement","scope":{"datasets":["experiment"],"quantity":"rows"}}]
    model=_NativeProductModel(content,"experiment","describe_dataset",{"name":"experiment"},specs,
        preparatory_calls=[("load_sql",{"name":"experiment","connection_string":connection,"query":query})])
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app(); app.config["agent_manager"] = manager
    sid = "s3_sql_" + case
    def finish(response):
        assert response.status_code == 200
        events = [(b.split("\n", 1)[0][7:], json.loads(b.split("\ndata: ", 1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends = [d for e, d in events if e == "turn_end"]
        assert len(ends) == 1 and ends[0]["status"] == "completed", events
        saved = load_session(sid)["messages"][-1]
        answer = read_answer(sid, saved["answer_ref"])
        assert answer["body"] == saved["content"] == ends[0]["reply_content"]
        return saved, answer
    with app.test_client() as http:
        saved, answer = finish(http.post("/api/chat", json={"session_id": sid, "message": content}))
        assert answer["requirement_outcomes"][0]["status"] == "answered", answer
        active = next(r for r in answer["source_snapshot"]["requirements"] if not r["withdrawn"])
        row_claim = next(c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim'))
        assert row_claim["value"] == (0 if case == "empty" else 3)
        with use_agent_context(manager.get(sid).context):
            ws = manager.get(sid).context.workspace
            original_identity = ws._publication_data_identity("experiment")
            origin = original_identity["source_origins"][0]
            assert origin["kind"] == "sql_query" and origin["query_sha256"] == "sha256:" + hashlib.sha256(query.encode()).hexdigest()
            import pandas as pd
            backup = cfg.sessions_resolved / sid / "data" / "experiment.parquet"
            frame = pd.read_parquet(backup) if backup.exists() else pd.read_pickle(backup.with_suffix(".pkl"))
            assert frame["code"].tolist() == ([] if case == "empty" else ["12%", "2026-10-11", "raw"])
            from data_agent.session.workspace_metadata import workspace_metadata_datasets
            meta = workspace_metadata_datasets(json.loads((cfg.sessions_resolved / sid / "workspace_meta.json").read_text(encoding="utf-8")))
            assert meta["experiment"]["data_identity"] == original_identity
            parents = [d["data_identity"] for d in meta.values() if d["data_identity"]["version_id"] in original_identity["parent_version_ids"]]
            assert len(parents) == 1 and parents[0]["role"] == "raw" and parents[0]["source_origins"] == original_identity["source_origins"]
        assert [n for n in model.calls if n!="tool_search"]==["load_sql","start_analysis","describe_dataset"]
        receipt = next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"] == "describe_dataset")
        assert receipt["plan_id"] and receipt["step_id"].startswith("step_")
        if case == "collision":
            prior = deepcopy(answer)
            accepted=deepcopy(manager.get(sid).context.analysis_state.accepted_answers)
            model=_NativeProductModel("尝试重新载入同名SQL对象，不得覆盖既有来源。",None,"load_sql",
                {"name":"experiment","connection_string":connection,"query":query},[],expected_root_kind="operation")
            manager.get(sid).client=manager.get(sid).auxiliary_llm_client=model
            response=http.post("/api/chat",json={"session_id":sid,"message":model.content})
            failed=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
            assert [d["status"] for e,d in failed if e=="turn_end"]==["failed"],failed
            assert read_answer(sid,saved["answer_ref"])==prior
            assert manager.get(sid).context.analysis_state.accepted_answers==accepted
            with use_agent_context(manager.get(sid).context):
                assert ws._publication_data_identity("experiment")==original_identity
                assert not ws._publication_data_identity("experiment__history")
            assert [n for n in model.calls if n!="tool_search"]==["load_sql"]
        refreshed = http.get("/api/sessions/" + sid).get_json()
        assert any(m.get("answer_ref") for m in refreshed["messages"])
    exported = export_assistant_reply(sid, answer["body"], "md")
    assert exported["status"] == "exported"
    assert answer["body"] in (cfg.sessions_resolved / sid / "reports" / exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    database.unlink()  # Restoring an accepted query snapshot never re-queries a live database.
    restored_manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    restored = restored_manager.get_or_create(sid)
    with use_agent_context(restored.context):
        assert restored.context.workspace._publication_data_identity("experiment") == original_identity
    original_answer = read_answer(sid, saved["answer_ref"])
    assert original_answer["body"] == saved["content"]


@pytest.mark.parametrize("case", ["write", "unsupported"])
def test_normal_app_sql_read_only_refusal_has_exact_visible_reason(engine, tmp_path, case):
    import sqlite3
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response, ToolCall
    _, cfg = engine
    database = tmp_path / "refusal.sqlite"
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE incoming(amount INTEGER)")
        conn.executemany("INSERT INTO incoming VALUES (?)", [(7,), (13,), (22,)])
    connection = "sqlite:///" + str(database) if case == "write" else "postgresql://user:secret@example.test/db"
    query = "WITH observed AS (SELECT 1) DELETE FROM incoming RETURNING amount" if case == "write" else "SELECT 1"
    content = "从指定数据库查询载入experiment，报告本次查询记录数。"
    model=_NativeProductModel(content,None,"load_sql",
        {"name":"experiment","connection_string":connection,"query":query},[],expected_root_kind="operation")
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app(); app.config["agent_manager"] = manager; sid = "s3_sql_refusal_" + case
    with app.test_client() as http:
        response = http.post("/api/chat", json={"session_id": sid, "message": content})
        events = [(b.split("\n", 1)[0][7:], json.loads(b.split("\ndata: ", 1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends = [d for e, d in events if e == "turn_end"]
        assert len(ends)==1 and ends[0]["status"]=="failed",events
        assert not manager.get(sid).context.analysis_state.accepted_answers
        assert "secret" not in ends[0]["execution_notice"]
        assert [n for n in model.calls if n!="tool_search"]==["load_sql"]
        diagnostic="\n".join(m.get("content","") for m in manager.get(sid).messages if m.get("role")=="tool")
        assert "只读" in diagnostic and ("拒绝数据变更" if case=="write" else "未支持") in diagnostic
        refreshed=http.get("/api/sessions/"+sid).get_json()
        assert not any(m.get("answer_ref") for m in refreshed["messages"])
    with sqlite3.connect(database) as conn:
        assert conn.execute("SELECT amount FROM incoming ORDER BY amount").fetchall() == [(7,), (13,), (22,)]


@pytest.mark.parametrize("other_failed", [False, True])
def test_sql_source_failure_clears_on_verified_retry_only_for_same_source(engine, other_failed):
    from data_agent.tools.registry import registry
    from tests.support.publication_runtime import bind_pre_root_requirements as bind_requirements
    loop, _ = engine
    request(loop, "载入指定SQL来源并报告记录数")
    req = loop.context.analysis_state.answer_requirements[-1]
    req["business_scope"] = {"datasets": ["sql_retry"] + (["second"] if other_failed else [])}
    def run(name, connection, query):
        args = {"name": name, "connection_string": connection, "query": query}
        binding = loop._capture_tool_execution_binding("load_sql", args)
        result = registry.execute("load_sql", args)
        try: structured = result.data or json.loads(result.summary)
        except ValueError: structured = None
        return loop._record_turn_tool_result("load_sql", result.summary, args, "sql_" + name + "_" + str(len(loop._turn_tools_used)), structured, execution_binding=binding)
    assert not run("sql_retry", "postgresql://unused/db", "SELECT 1")
    assert bind_requirements(loop.context.analysis_state, [])[req["id"]]["gap"]["status"] == "failed"
    if other_failed: assert not run("second", "postgresql://unused/db", "SELECT 1")
    assert run("sql_retry", "sqlite://", "SELECT 7 AS amount")
    assert set(req["source_binding"]["load_failures"]) == ({"second"} if other_failed else set())
    gap = bind_requirements(loop.context.analysis_state, [])[req["id"]]["gap"]
    assert gap["status"] == ("failed" if other_failed else "not_computed")
    assert loop.context.workspace.get("sql_retry")["amount"].tolist() == [7]


@pytest.mark.parametrize("tool", ["export_data", "export_output"])
def test_json_export_exact_finite_time_missing_and_native_values(engine, tool):
    from pathlib import Path
    from datetime import date, datetime, time, timezone
    import pandas as pd
    from data_agent.tools.registry import registry
    loop, cfg = engine
    stamp = pd.Timestamp("2026-10-11T12:34:56.123456789+08:00")
    frame = pd.DataFrame({"value": [0.423456789012345, 1.2345678901234567, 5e-324],
        "integer": pd.Series([9007199254740993, -9007199254740993, None], dtype="Int64"),
        "time": [stamp, pd.NaT, stamp], "flag": pd.Series([True, False, None], dtype="boolean"),
        "text": ["中文", "", None], "object": [date(2026, 10, 11), datetime(2026, 10, 11, 12, 34, 56, 123456, tzinfo=timezone.utc), time(12, 34, 56, 123456, tzinfo=timezone.utc)]})
    loop.context.workspace.add("exact", frame)
    args = {"name": "exact", "path": str(cfg.workspace_resolved / "data/exact.json"), "fmt": "json"}
    if tool == "export_output": args["output_type"] = "data"
    result = registry.execute(tool, args); data = result.data or json.loads(result.summary)
    assert "error" not in data, data
    expected = [{"value": float(frame.iloc[i]["value"]), "integer": [9007199254740993, -9007199254740993, None][i],
        "time": None if i == 1 else stamp.isoformat(), "flag": [True, False, None][i], "text": ["中文", "", None][i],
        "object": ["2026-10-11", "2026-10-11T12:34:56.123456+00:00", "12:34:56.123456+00:00"][i]} for i in range(3)]
    original = Path(data["destination"]).read_bytes()
    assert json.loads(original) == expected
    assert (cfg.sessions_resolved.parent / data["artifact_path"]).read_bytes() == original
    assert data["sha256"] == "sha256:" + hashlib.sha256(original).hexdigest()
    assert frame.equals(loop.context.workspace.get("exact"))


@pytest.mark.parametrize("tool", ["export_data", "export_output"])
@pytest.mark.parametrize("case", ["positive_inf", "negative_inf", "decimal", "complex", "bytes", "column_type", "duplicate_columns"])
def test_json_export_refuses_lossy_values_before_file_or_download(engine, tool, case):
    from decimal import Decimal
    from pathlib import Path
    import pandas as pd
    from data_agent.tools.registry import registry
    from data_agent.session.history import load_session
    loop, cfg = engine
    values = {"positive_inf": float("inf"), "negative_inf": -float("inf"), "decimal": Decimal("1.234567890123456789"), "complex": 1+2j, "bytes": b"abc"}
    frame = pd.DataFrame({"value": [values.get(case, 1)]})
    if case == "column_type": frame.columns = [1]
    if case == "duplicate_columns": frame = pd.DataFrame([[1, 2]], columns=["value", "value"])
    loop.context.workspace.add("lossy", frame)
    destination = cfg.workspace_resolved / "data/existing.json"; destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(b"old immutable working contents")
    before = deepcopy(load_session(loop.session_id))
    args = {"name": "lossy", "path": str(destination), "fmt": "json"}
    if tool == "export_output": args["output_type"] = "data"
    result = registry.execute(tool, args); data = result.data or json.loads(result.summary)
    assert "error" in data and "JSON" in data["error"], data
    assert destination.read_bytes() == b"old immutable working contents"
    assert not list((cfg.sessions_resolved / loop.session_id / "output").glob("export_*"))
    assert load_session(loop.session_id) == before


@pytest.mark.parametrize('tool,case', [('export_data', 'csv'), ('export_data', 'excel'), ('export_data', 'json'), ('export_output', 'csv'), ('export_output', 'excel'), ('export_output', 'json'), ('export_data', 'positive_inf'), ('export_output', 'negative_inf'), ('export_data', 'excel_high'), ('export_output', 'excel_time'), ('export_data', 'excel_bytes'), ('export_output', 'excel_bytes')])
def test_normal_app_export_alias_format_exact_download_sse_refresh_and_saved_identity(engine, tool, case):
    from pathlib import Path
    import pandas as pd
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response
    _, cfg = engine
    denied = case in {"positive_inf", "negative_inf", "excel_bytes"}
    fmt = "json" if case in {"positive_inf","negative_inf"} else "excel" if case.startswith("excel_") else case
    content = "只将当前experiment完整导出为指定格式文件，提供本次下载。"
    args = {"name": "experiment", "path": "output/current." + {"excel": "xlsx"}.get(fmt, fmt), "fmt": fmt}
    if tool == "export_output": args["output_type"] = "data"
    specs = [{"kind": "artifact", "scope": {"datasets": ["experiment"]}}]
    ExportModel=_NativeProductModel
    model = ExportModel(content, "experiment", tool, args, specs)
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    sid = "s3_export_" + tool + "_" + case
    loop = manager.get_or_create(sid)
    frame = pd.DataFrame({"amount": [0.423456789012345, 2.5], "text": ["中文", "original"]})
    if fmt == "json":
        frame["amount"] = [1.2345678901234567, 5e-324]
        frame["when"] = [pd.Timestamp("2026-10-11T12:34:56.123456789+08:00"), pd.NaT]
    if case == "excel_high":
        frame["amount"] = [1.2345678901234567, 2.5]
        frame["large"] = pd.Series([9007199254740993, 42], dtype="Int64")
        frame["text"] = ["=1+1", "plain"]
    if case == "excel_time":
        frame["when"] = [pd.Timestamp("2026-10-11T12:34:56.123456789+08:00"), pd.NaT]
        frame["elapsed"] = [pd.Timedelta("1 days 00:00:00.123456789"), pd.NaT]
    if case == "excel_bytes": frame["raw_bytes"] = [b"abc", b"def"]
    if case in {"positive_inf","negative_inf"}: frame["amount"] = [float("inf") if case == "positive_inf" else -float("inf"), 2.5]
    with use_agent_context(loop.context):
        loop.context.workspace.add("experiment", frame)
        identity = loop.context.workspace._publication_data_identity("experiment")
        from data_agent.tools.data_io import _record_trust_workflow
        _record_trust_workflow(session_id=sid, state=loop.context.analysis_state, dataset="experiment", df=frame, applied=[], needs_confirm=[], quality={}, interpretation_data={}, detail_path="")
    app = create_app(); app.config["agent_manager"] = manager
    with app.test_client() as http:
        response = http.post("/api/chat", json={"session_id": sid, "message": content})
        events = [(b.split("\n", 1)[0][7:], json.loads(b.split("\ndata: ", 1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends = [d for e, d in events if e == "turn_end"]
        if denied:
            assert len(ends)==1 and ends[0]["status"]=="failed",events
            assert not loop.context.analysis_state.accepted_answers
            assert not list((cfg.sessions_resolved/sid/"output").glob("export_*"))
            assert any(m.get("role")=="tool" and ("Excel导出拒绝" if case=="excel_bytes" else "JSON导出拒绝") in m.get("content","") for m in loop.messages)
            assert not any(r["tool_name"]==tool for r in loop.context.analysis_state.tool_receipts)
            assert not any(m.get("answer_ref") for m in http.get("/api/sessions/"+sid).get_json()["messages"])
            return
        assert len(ends)==1 and ends[0]["status"]=="completed",events
        saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
        assert answer["body"]==saved["content"]==ends[0]["reply_content"]
        assert answer["requirement_outcomes"][0]["status"] == "answered", answer
        req = next(r for r in answer["source_snapshot"]["requirements"] if not r["withdrawn"])
        assert published_refs(answer,"artifact") and not req["claim_ids"]
        artifact = next(a for a in answer["source_snapshot"]["artifacts"] if a["id"] == published_refs(answer,"artifact")[0])
        download = http.get("/api/files/sessions/" + sid + "/" + artifact["path"])
        assert download.status_code == 200, artifact
        actual = cfg.sessions_resolved / sid / artifact["path"]
        assert download.data == actual.read_bytes()
        if fmt == "json":
            records = json.loads(download.data)
            assert [r["amount"] for r in records] == frame["amount"].tolist()
            assert [r["when"] for r in records] == [frame.iloc[0]["when"].isoformat(), None]
        elif case == "excel_time":
            from openpyxl import load_workbook
            workbook = load_workbook(actual,data_only=False);sheet=workbook.active
            assert sheet["C2"].value==frame["when"].iloc[0].isoformat() and sheet["C2"].data_type=="s"
            assert sheet["D2"].value==frame["elapsed"].iloc[0].isoformat() and sheet["D2"].data_type=="s"
            assert sheet["C3"].value is None and sheet["D3"].value is None
            assert "时间或时长转文本" in answer["body"] and "when" in answer["body"] and "elapsed" in answer["body"]
            workbook.close()
        elif case == "excel_high":
            from openpyxl import load_workbook
            workbook = load_workbook(actual, data_only=False); sheet = workbook.active
            assert sheet['A2'].value == '1.2345678901234567' and sheet['A2'].data_type == 's'
            assert sheet['C2'].value == '9007199254740993' and sheet['C2'].data_type == 's'
            assert sheet['B2'].value == '=1+1' and sheet['B2'].data_type == 's'
            assert sheet['A3'].value == 2.5 and sheet['A3'].data_type == 'n'
            assert '数值转文本' in answer['body'] and 'amount' in answer['body'] and 'large' in answer['body']
            workbook.close()
        else:
            restored = pd.read_csv(actual) if fmt == "csv" else pd.read_excel(actual)
            assert restored["amount"].tolist() == frame["amount"].tolist()
            assert restored["text"].tolist() == frame["text"].tolist()
        refreshed = http.get("/api/sessions/" + sid).get_json()
        assert any(m.get("answer_ref") == saved["answer_ref"] for m in refreshed["messages"])
        working = cfg.sessions_resolved / sid / "output" / ("current." + {"excel": "xlsx"}.get(fmt, fmt))
        working.write_bytes(b"later working file overwrite")
        assert http.get("/api/files/sessions/" + sid + "/" + artifact["path"]).data == download.data
    assert [n for n in model.calls if n!="tool_search"]==["start_analysis",tool]
    receipt = next(r for r in loop.context.analysis_state.tool_receipts if r["tool_name"] == tool)
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_")
    assert receipt["data_identities"]["experiment"] == identity
    if case == "excel_high":
        from data_agent.agent.publication.facts import load_receipt_result
        with use_agent_context(loop.context):
            _, _, raw, _ = load_receipt_result(session_id=sid, receipt_id=receipt['id'])
        assert raw['format_audit']['numeric_as_text_total'] == 2
    exported = export_assistant_reply(sid, answer["body"], "md")
    assert answer["body"] in (cfg.sessions_resolved / sid / "reports" / exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")


@pytest.mark.parametrize("tool", ["export_data", "export_output"])
def test_excel_export_numeric_text_mapping_and_literal_strings(engine, tool):
    from pathlib import Path
    from decimal import Decimal
    import pandas as pd
    from openpyxl import load_workbook
    from data_agent.tools.registry import registry
    loop, cfg = engine
    frame = pd.DataFrame({"amount": [1.2345678901234567, 2.5, -0.0],
        "large": pd.Series([9007199254740993, 42, None], dtype="Int64"),
        "text": ["=1+1", "plain", "中文"], "decimal": [Decimal("1.234567890123456789"), Decimal("2.5"), None]})
    loop.context.workspace.add("excel_exact", frame)
    args = {"name": "excel_exact", "path": str(cfg.workspace_resolved / "data/exact.xlsx"), "fmt": "excel"}
    if tool == "export_output": args["output_type"] = "data"
    result = registry.execute(tool, args); data = result.data or json.loads(result.summary)
    assert "error" not in data, data
    workbook = load_workbook(data["destination"], data_only=False); sheet = workbook.active
    assert [(sheet[f"A{i}"].value, sheet[f"A{i}"].data_type) for i in range(2, 5)] == [("1.2345678901234567", "s"), (2.5, "n"), ("-0.0", "s")]
    assert [(sheet[f"B{i}"].value, sheet[f"B{i}"].data_type) for i in range(2, 4)] == [("9007199254740993", "s"), (42, "n")]
    assert sheet['C2'].value == '=1+1' and sheet['C2'].data_type == 's'
    assert sheet['D2'].value == '1.234567890123456789' and sheet['D2'].data_type == 's'
    assert sheet['D3'].value == 2.5 and sheet['D3'].data_type == 'n'
    audit = data['format_audit']; assert audit['numeric_as_text_total'] == 4
    assert [(c['column'], c['numeric_as_text_count'], c['literal_string_count']) for c in audit['columns']] == [('amount', 2, 0), ('large', 1, 0), ('text', 0, 3), ('decimal', 1, 0)]
    assert '不能直接' in audit['limitation'] and '数值转文本' in data['message']
    workbook.close()
    cached = load_workbook(data['destination'], data_only=True);assert cached.active['C2'].value == '=1+1';cached.close()
    original = Path(data['destination']).read_bytes()
    assert (cfg.sessions_resolved.parent / data['artifact_path']).read_bytes() == original
    assert data['sha256'] == 'sha256:' + hashlib.sha256(original).hexdigest()
    assert loop.context.workspace.get('excel_exact').equals(frame)


@pytest.mark.parametrize("tool", ["export_data", "export_output"])
def test_excel_export_refuses_silent_text_truncation_before_overwrite(engine, tool):
    import pandas as pd
    from data_agent.tools.registry import registry
    loop, cfg = engine
    loop.context.workspace.add('long_text', pd.DataFrame({'text': ['x' * 33000]}))
    destination = cfg.workspace_resolved / 'data/old.xlsx';destination.parent.mkdir(parents=True, exist_ok=True);destination.write_bytes(b'old contents')
    args = {'name': 'long_text', 'path': str(destination), 'fmt': 'excel'}
    if tool == 'export_output': args['output_type'] = 'data'
    result = registry.execute(tool, args);data = result.data or json.loads(result.summary)
    assert 'error' in data and 'Excel' in data['error'], data
    assert destination.read_bytes() == b'old contents'
    assert not list((cfg.sessions_resolved / loop.session_id / 'output').glob('export_*'))


def _list_catalog_fixture(loop):
    import pandas as pd
    frame = pd.DataFrame({f"c_{i:02d}": [i, i + 1] for i in range(12)})
    loop.context.workspace.add("catalog", frame)
    for i in range(12):
        loop.context.workspace.derive("catalog", f"derived_{i:02d}", frame, "fixture transformation " + str(i))
    return frame


def test_list_data_full_columns_history_and_receipt_scope(engine):
    from data_agent.tools.registry import registry
    loop, _ = engine
    frame = _list_catalog_fixture(loop)
    rid, result = execute(loop, "list_data", {})
    assert isinstance(result, dict), result
    assert result["datasets"]["catalog"]["column_names"] == list(frame.columns)
    assert len(result["transform_history"]) == 12
    assert result["transform_history"][0] == {"from": "catalog", "op": "derive", "to": "derived_00"}
    assert result["transform_history"][-1]["to"] == "derived_11"
    receipt = loop.context.analysis_state.tool_receipts[-1]
    assert set(receipt["dataset_refs"]) == set(result["datasets"]) == set(receipt["data_identities"])
    from data_agent.agent.publication.native import resolve_native_products
    facts = resolve_native_products(session_id=loop.session_id, receipt_id=rid)[0]
    assert {tuple(c["basis_refs"][0]["result_path"]) for c in facts} == {("datasets",), ("transform_history",)}
    assert all(c["target"]["business_product"]["kind"] == "table" for c in facts)
    assert facts[0]["basis_refs"][0]["data_identities"] == receipt["data_identities"]


@pytest.mark.parametrize("phase", ["planning", "execution", "synthesis", "error"])
def test_list_data_keeps_existing_visibility_and_never_leaks_hidden_parent(engine, phase):
    import pandas as pd
    from data_agent.tools.registry import registry
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    loop, _ = engine
    _list_catalog_fixture(loop)
    loop.context.workspace.add("secret", pd.DataFrame({"secret_column": [999]}))
    scope = WorkspaceScopeSnapshot(phase=phase, session_id=loop.session_id, allowed_datasets=frozenset({"derived_11"}))
    with loop.context.bind_workspace_scope(scope):
        result = registry.execute("list_data", {}).data
    assert isinstance(result, dict), result
    expected = {"derived_11"} if phase in {"planning", "execution"} else set()
    assert set(result["datasets"]) == expected
    assert result["transform_history"] == []
    assert "secret" not in encode(result) and "catalog" not in encode(result)
    if expected:
        assert result["datasets"]["derived_11"]["derived_from"] is None
        assert "data_identity" not in result["datasets"]["derived_11"] and "metadata" not in result["datasets"]["derived_11"]


@pytest.mark.parametrize("fault", ["missing_column", "missing_history", "invented_rows", "extra_dataset", "old_version", "foreign_session"])
def test_list_data_receipt_rejects_incomplete_forged_or_stale_catalog(engine, fault):
    import pandas as pd
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.native import resolve_native_products
    loop, _ = engine
    _list_catalog_fixture(loop)
    binding = loop._capture_tool_execution_binding("list_data", {})
    result = registry.execute("list_data", {}).data
    assert isinstance(result, dict)
    if fault == "missing_column": result["datasets"]["catalog"]["column_names"].pop()
    elif fault == "missing_history": result["transform_history"].pop(0)
    elif fault == "invented_rows": result["datasets"]["catalog"]["rows"] = 999
    elif fault == "extra_dataset": result["datasets"]["invented"] = deepcopy(result["datasets"]["catalog"])
    rid = loop._record_turn_tool_result("list_data", encode(result), {}, "catalog_tamper", result, execution_binding=binding)
    if fault == "old_version": loop.context.workspace.add("catalog", pd.DataFrame({"changed": [1]}))
    with pytest.raises((ValueError, OSError)):
        resolve_native_products(session_id="foreign" if fault == "foreign_session" else loop.session_id, receipt_id=rid)[0]


def test_list_data_existing_table_delivery_is_complete_and_explicit(engine):
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish
    loop, _ = engine
    _list_catalog_fixture(loop)
    names = sorted(loop.context.workspace.list_datasets())
    specs = [{"kind": "table", "scope": {"datasets": names, "parameters": {"catalog_output": key}}} for key in ("datasets", "transform_history")]
    request(loop, "列出当前授权数据集的全部字段和完整变换历史", specs)
    execute(loop, "list_data", {})
    snapshot = snapshot_for_turn(loop)
    body, error = publish(loop, draft(snapshot))
    from tests.support.rendered_text import visible_text
    visible = visible_text(body)
    assert error is None
    assert all("c_" + str(i).zfill(2) in visible for i in range(12))
    assert all("derived_" + str(i).zfill(2) in visible for i in range(12))
    assert loop._accepted_answer["requirement_outcomes"][0]["status"] == "answered"
    assert len(snapshot.as_dict()["requirements"][0]["claim_ids"]) == 2


@pytest.mark.parametrize("scoped", [False, True])
def test_normal_app_list_data_plan_sse_saved_refresh_and_md_export(engine, scoped):
    import pandas as pd
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response, ToolCall
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    _, cfg = engine
    names = ["catalog"] if scoped else ["catalog"] + [f"derived_{i:02d}" for i in range(12)]
    content = "列出指定数据集的全部字段和完整变换历史：" + ",".join(names)
    scope = {"datasets": names}
    specs = [{"kind": "table", "scope": dict(scope, parameters={"catalog_output": key})} for key in ("datasets", "transform_history")]
    CatalogModel=_NativeProductModel
    model = CatalogModel(content, None, "list_data", {}, specs)
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    sid = "s3_list_" + str(scoped)
    loop = manager.get_or_create(sid)
    with use_agent_context(loop.context):
        frame = _list_catalog_fixture(loop)
        loop.context.workspace.add("secret", pd.DataFrame({"hidden_marker": [999]}))
        from data_agent.tools.data_io import _record_trust_workflow
        for name in names:
            _record_trust_workflow(session_id=sid, state=loop.context.analysis_state, dataset=name, df=frame, applied=[], needs_confirm=[], quality={}, interpretation_data={}, detail_path="")
    with use_agent_context(loop.context):
        # Existing authorization window only; it is not a synthetic user goal
        # that the new metadata request could accidentally complete.
        from data_agent.session.task_manager import task_manager
        plan=task_manager.create_plan(session_id=sid,source="analysis_plan")
        task=task_manager.create("原已授权执行窗口",session_id=sid,plan_id=plan["id"],
            analysis_plan_id="existing_authorized_analysis",step_id="existing_step",
            dataset_inputs=names,dataset_contract_ids=["existing_contract"],combination_mode="independent")
        task_manager.update(task["id"],status="in_progress")
    app = create_app(); app.config["agent_manager"] = manager
    with app.test_client() as http:
        response = http.post("/api/chat", json={"session_id": sid, "message": content})
        events = [(b.split("\n", 1)[0][7:], json.loads(b.split("\ndata: ", 1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends = [d for e, d in events if e == "turn_end"]
        assert len(ends) == 1 and ends[0]["status"] == "completed", events
        saved = load_session(sid)["messages"][-1]; answer = read_answer(sid, saved["answer_ref"])
        assert answer["body"] == saved["content"] == ends[0]["reply_content"]
        assert answer["requirement_outcomes"][0]["status"] == "answered", answer
        from tests.support.rendered_text import visible_text
        visible=visible_text(answer["body"])
        assert "c_11" in visible and "hidden_marker" not in visible and "secret" not in visible
        req = next(r for r in answer["source_snapshot"]["requirements"] if not r["withdrawn"])
        facts = {c["basis_refs"][0]["result_path"][0]: c["value"] for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')}
        # Scoped execution may include verified derived descendants of catalog;
        # those existing permissions must be retained, never unrelated secret.
        assert set(facts["datasets"]) == {"catalog", *[f"derived_{i:02d}" for i in range(12)]}
        assert len(facts["transform_history"]) == 12 and facts["transform_history"][0]["to"] == "derived_00"
        refreshed = http.get("/api/sessions/" + sid).get_json()
        assert any(m.get("answer_ref") == saved["answer_ref"] for m in refreshed["messages"])
    assert [n for n in model.calls if n!="tool_search"]==["list_data"]
    receipt = next(r for r in loop.context.analysis_state.tool_receipts if r["tool_name"] == "list_data")
    assert not receipt["step_id"] and not receipt["plan_id"] and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]
    assert set(receipt["data_identities"]) == set(facts["datasets"])
    exported = export_assistant_reply(sid, answer["body"], "md")
    assert answer["body"] in (cfg.sessions_resolved / sid / "reports" / exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")


def test_list_data_empty_visible_scope_does_not_assert_empty_session(engine):
    from data_agent.tools.registry import registry
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    loop, _ = engine
    assert loop.context.workspace.exists("orders")
    with loop.context.bind_workspace_scope(WorkspaceScopeSnapshot(phase="execution", session_id=loop.session_id)):
        result = registry.execute("list_data", {}).data
    assert result == {"scope": "current_visible_datasets", "datasets": {}, "transform_history": []}


def test_list_data_same_alias_in_other_session_cannot_leak_or_reuse_catalog(engine):
    import pandas as pd
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.native import resolve_native_products
    loop, _ = engine
    _list_catalog_fixture(loop)
    rid, before = execute(loop, "list_data", {})
    other = AgentLoop(client=object(), session_id="catalog_other_session")
    with use_agent_context(other.context):
        other.context.workspace.add("catalog", pd.DataFrame({"foreign_marker": [123]}))
        current = registry.execute("list_data", {}).data
        assert set(current["datasets"]) == {"catalog"} and current["datasets"]["catalog"]["column_names"] == ["foreign_marker"]
        with pytest.raises(ValueError):
            resolve_native_products(session_id=other.session_id, receipt_id=rid)[0]
    assert registry.execute("list_data", {}).data == before


def test_list_data_host_rechecks_changed_history_without_changing_frame_version(engine):
    from data_agent.agent.publication.native import resolve_native_products
    loop, _ = engine
    _list_catalog_fixture(loop)
    rid, result = execute(loop, "list_data", {})
    loop.context.workspace.log_transform("catalog", "later_operation", "derived_00")
    with pytest.raises(ValueError, match="目录"):
        resolve_native_products(session_id=loop.session_id, receipt_id=rid)[0]


def _catalog_metadata_specs():
    return [{"kind":"table","scope":{"datasets":[],"parameters":{"catalog_scope":"current_visible","catalog_output":key}}} for key in ("datasets","transform_history")]


def test_catalog_metadata_empty_formal_delivery_uses_session_scope(engine):
    from data_agent.agent.publication.runtime import read_answer
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish, commit
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    from data_agent.session.history import load_session
    loop,_=engine
    request(loop,"列出当前授权可见数据",_catalog_metadata_specs()[0])
    with loop.context.bind_workspace_scope(WorkspaceScopeSnapshot(phase="execution",session_id=loop.session_id)):
        rid,result=execute(loop,"list_data",{})
    assert result["datasets"]=={} and loop.context.workspace.exists("orders")
    receipt=loop.context.analysis_state.tool_receipts[-1]
    assert receipt["catalog_binding"]["session_id"]==loop.session_id
    assert receipt["catalog_binding"]["scope_fingerprint"]==receipt["scope_fingerprint"]
    snapshot=snapshot_for_turn(loop)
    body,error=publish(loop,draft(snapshot))
    assert error is None and "单位未知" not in body and "授权可见" in body
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    assert snapshot.as_dict()["data_identities"]=={}
    assert all(c["scope"]["dataset"] is None and c["basis_refs"][0]["catalog_binding"] for c in snapshot.as_dict()["claims"])
    assert commit(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1]
    assert read_answer(loop.session_id,saved["answer_ref"])["body"]==body


@pytest.mark.parametrize("kind",["measurement","forecast","chart","fit","scenario"])
def test_catalog_metadata_cannot_replace_normal_data_identity(kind):
    from data_agent.agent.analysis_plan_contracts import delivery_schema
    from jsonschema import Draft7Validator
    scope=_catalog_metadata_specs()[0]["scope"]
    if kind=="measurement":scope["quantity"]="rows"
    errors=list(Draft7Validator(delivery_schema()).iter_errors({"requirement_id":"rq","kind":kind,"label":"fake","scope":scope}))
    assert errors


@pytest.mark.parametrize("fault",["scope","session","digest","missing_binding","added_visible","history"])
def test_catalog_metadata_rejects_tampered_scope_or_changed_namespace(engine,fault):
    import pandas as pd
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine
    rid,_=execute(loop,"list_data",{})
    receipt=loop.context.analysis_state.tool_receipts[-1]
    if fault=="scope":receipt["catalog_binding"]["scope"]["allowed_datasets"]=["invented"]
    elif fault=="session":receipt["catalog_binding"]["session_id"]="foreign"
    elif fault=="digest":receipt["catalog_binding"]["snapshot_sha256"]="sha256:"+"0"*64
    elif fault=="missing_binding":receipt.pop("catalog_binding",None)
    elif fault=="added_visible":loop.context.workspace.add("new_visible",pd.DataFrame({"x":[1]}))
    else:loop.context.workspace.log_transform("orders","new_history","orders")
    with pytest.raises((ValueError,OSError)):
        resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]


def test_catalog_metadata_commit_rechecks_namespace_after_render(engine):
    import pandas as pd
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish, commit
    loop,_=engine
    request(loop,"列出当前授权可见目录",_catalog_metadata_specs()[0])
    execute(loop,"list_data",{})
    snapshot=snapshot_for_turn(loop)
    body,error=publish(loop,draft(snapshot))
    assert error is None and loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    loop.context.workspace.add("late_visible",pd.DataFrame({"x":[1]}))
    assert commit(loop,{"role":"assistant"},body)
    assert loop.context.analysis_state.accepted_answers==[]


def test_normal_app_catalog_metadata_empty_plan_sse_refresh_export(engine):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response,ToolCall
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    _,cfg=engine
    content="列出当前授权可见的数据集和全部变换历史"
    specs=_catalog_metadata_specs()
    EmptyCatalogModel=_NativeProductModel
    model=EmptyCatalogModel(content,None,"list_data",{},specs)
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    sid="s3_empty_catalog_metadata"
    loop=manager.get_or_create(sid)
    app=create_app();app.config["agent_manager"]=manager
    with app.test_client() as http:
        response=http.post("/api/chat",json={"session_id":sid,"message":content})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"]
        assert len(ends)==1 and ends[0]["status"]=="completed",events
        saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
        assert answer["body"]==saved["content"]==ends[0]["reply_content"]
        assert answer["requirement_outcomes"][0]["status"]=="answered",answer
        facts={c["basis_refs"][0]["result_path"][0]:c["value"] for c in answer["source_snapshot"]["claims"]}
        assert facts=={"datasets":{},"transform_history":[]} and answer["source_snapshot"]["data_identities"]=={}
        assert "单位未知" not in answer["body"] and "授权可见" in answer["body"]
        assert any(m.get("answer_ref")==saved["answer_ref"] for m in http.get("/api/sessions/"+sid).get_json()["messages"])
    assert [n for n in model.calls if n!="tool_search"]==["list_data"]
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["tool_name"]=="list_data")
    assert not receipt["step_id"] and not receipt["plan_id"] and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]
    assert receipt["data_identities"]=={} and receipt["catalog_binding"]["session_id"]==sid
    exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    # Qualification of the new known-empty persistence/cold branch, using the
    # same original HTTP/SSE/MD chain above rather than another user task.
    from unittest.mock import patch
    from data_agent.session.workspace import Workspace, workspace
    from data_agent.session.workspace_metadata import decode_workspace_metadata
    from data_agent.agent.context import use_agent_context
    path=cfg.sessions_resolved/sid/'workspace_meta.json';original_meta=path.read_bytes()
    objects,namespace=decode_workspace_metadata(json.loads(original_meta))
    assert objects=={} and namespace['lineage_known'] is True
    assert namespace['lineage']=={} and namespace['transform_log']==[]
    cold=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app.config['agent_manager']=cold;calls=list(model.calls)
    with app.test_client() as http:current=http.get('/api/sessions/'+sid+'/trust').get_json()
    assert cold.get(sid) is None and model.calls==calls
    expected={c['id'] for c in answer['source_snapshot']['claims']}
    assert expected and expected<={c['id'] for c in current['workbench']['verified_conclusions']}
    restores=[];actual_restore=Workspace.restore_persisted_namespace_metadata
    def observe_empty_restore(owner,actual_sid):
        result=actual_restore(owner,actual_sid)
        if actual_sid==sid:restores.append((result,owner._lineage_known,owner.get_transform_log() if result else None))
        return result
    with patch.object(Workspace,'restore_persisted_namespace_metadata',observe_empty_restore):
        restored=cold.get_or_create(sid)
    assert restores==[(True,True,[])] and restored is not loop and model.calls==calls
    with use_agent_context(restored.context):assert workspace.get_transform_log()==[]
    assert path.read_bytes()==original_meta and read_answer(sid,saved['answer_ref'])['body']==answer['body']


@pytest.mark.parametrize("phase",["synthesis","error","planning"])
def test_catalog_metadata_denied_phases_cannot_authorize_empty_facts(engine,phase):
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine
    with loop.context.bind_workspace_scope(WorkspaceScopeSnapshot(phase=phase,session_id=loop.session_id)):
        rid,_=execute(loop,"list_data",{})
    with pytest.raises(ValueError):resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]


def test_catalog_metadata_replays_exact_scope_without_leaking_hidden_parent(engine):
    import pandas as pd
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine
    _list_catalog_fixture(loop)
    with loop.context.bind_workspace_scope(WorkspaceScopeSnapshot(phase="execution",session_id=loop.session_id,allowed_datasets=frozenset({"derived_11"}))):
        rid,result=execute(loop,"list_data",{})
    loop.context.workspace.add("unrelated_hidden",pd.DataFrame({"secret":[1]}))
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    assert claims[0]["value"]==result["datasets"]
    assert set(result["datasets"])=={"derived_11"} and result["datasets"]["derived_11"]["derived_from"] is None
    assert "unrelated_hidden" not in encode(claims)


def test_catalog_metadata_does_not_allow_empty_identity_for_other_tool(engine):
    from data_agent.agent.publication.facts import load_receipt_result
    loop,_=engine
    rid,_=execute(loop,"describe_dataset",{"name":"orders"})
    receipt=loop.context.analysis_state.tool_receipts[-1]
    receipt["data_identities"]={};receipt["dataset_refs"]=[]
    receipt["catalog_binding"]=loop.context.workspace._publication_catalog_result()["binding"]
    with pytest.raises(ValueError):load_receipt_result(session_id=loop.session_id,receipt_id=rid)


@pytest.mark.parametrize("scope",[{"datasets":[]},{"parameters":{"catalog_output":"datasets"},"datasets":[]},{"parameters":{"catalog_scope":"current_visible"},"datasets":[]}])
def test_catalog_metadata_required_table_scope_needs_explicit_selector_and_output(scope):
    from data_agent.agent.publication.deliveries import validate_business_scope
    with pytest.raises(ValueError):validate_business_scope(scope,required=True,metadata=True)


@pytest.mark.parametrize("case", ["persist", "meta", "state"])
def test_normal_app_sql_persistence_failure_has_no_ghost_dataset_after_restart(engine, tmp_path, monkeypatch, case):
    import sqlite3
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response, ToolCall
    _, cfg = engine
    database = tmp_path / "refusal.sqlite"
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE incoming(amount INTEGER)")
        conn.executemany("INSERT INTO incoming VALUES (?)", [(7,), (13,), (22,)])
    connection = "sqlite:///" + str(database)
    query = "SELECT * FROM incoming"
    content = "从指定数据库查询载入experiment，报告本次查询记录数。"
    model=_NativeProductModel(content,None,"load_sql",
        {"name":"experiment","connection_string":connection,"query":query},[],expected_root_kind="operation")
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app(); app.config["agent_manager"] = manager; sid = "s3_sql_refusal_" + case
    from data_agent.session.workspace import Workspace
    from data_agent.agent.analysis_state import AnalysisSessionState
    owner,method=(AnalysisSessionState,"save") if case=="state" else (Workspace,"save_meta") if case=="meta" else (Workspace,"persist_dataset")
    original=getattr(owner,method);attempted=[]
    def fail(*a,**kw):
        import inspect
        value=original(*a,**kw)
        if any(f.function=="commit" and f.filename.endswith("data_io.py") for f in inspect.stack()):
            attempted.append(True)
            raise OSError("injected SQL ingestion durable write failure")
        return value
    monkeypatch.setattr(owner,method,fail)
    with app.test_client() as http:
        response = http.post("/api/chat", json={"session_id": sid, "message": content})
        events = [(b.split("\n", 1)[0][7:], json.loads(b.split("\ndata: ", 1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends = [d for e, d in events if e == "turn_end"]
        assert len(ends)==1 and ends[0]["status"]=="failed",events
        assert not manager.get(sid).context.analysis_state.accepted_answers
        assert "secret" not in ends[0]["execution_notice"]
        assert [n for n in model.calls if n!="tool_search"]==["load_sql"]
        assert attempted
        refreshed=http.get("/api/sessions/"+sid).get_json()
        assert not any(m.get("answer_ref") for m in refreshed["messages"])
    with sqlite3.connect(database) as conn:
        assert conn.execute("SELECT amount FROM incoming ORDER BY amount").fetchall() == [(7,), (13,), (22,)]
    from data_agent.agent.context import use_agent_context
    for current in [manager.get(sid), AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model).get_or_create(sid)]:
        with use_agent_context(current.context):
            assert not current.context.workspace.exists("experiment")
            assert not current.context.workspace.exists("experiment__raw")
        assert not current.context.analysis_state.dataset_contracts
    data_dir=cfg.sessions_resolved/sid/"data"
    assert not data_dir.exists() or not list(data_dir.iterdir())


@pytest.mark.parametrize("tool", ["export_data", "export_output"])
@pytest.mark.parametrize("case", ["nanoseconds", "aware", "microseconds", "time", "duration", "native_datetime", "native_date", "native_time", "missing", "bytes", "complex", "period"])
def test_excel_temporal_roundtrip_and_undefined_type_refusal(engine, tmp_path, tool, case):
    from datetime import datetime,date,time
    from openpyxl import load_workbook
    from data_agent.tools.registry import registry
    import pandas as pd
    loop,cfg=engine
    values={"nanoseconds":pd.Timestamp("2026-10-11T12:34:56.123456789"),"aware":pd.Timestamp("2026-10-11T12:34:56.123456789+08:00"),"microseconds":datetime(2026,10,11,12,34,56,123456),"time":time(12,34,56,123456),"duration":pd.Timedelta("1 days 00:00:00.123456789"),"native_datetime":datetime(2026,10,11,12,34,56,123000),"native_date":date(2026,10,11),"native_time":time(12,34,56,123000),"missing":None,"bytes":b"abc","complex":1+2j,"period":pd.Period("2026-10",freq="M")}
    value=values[case];frame=pd.DataFrame({"value":pd.Series([value],dtype=object)})
    loop.context.workspace.add("temporal",frame)
    destination=cfg.workspace_resolved/"data/temporal.xlsx";destination.parent.mkdir(parents=True,exist_ok=True);destination.write_bytes(b"old destination")
    args={"name":"temporal","path":str(destination),"fmt":"excel"}
    if tool=="export_output":args["output_type"]="data"
    result=registry.execute(tool,args)
    if case in {"bytes","complex","period"}:
        assert result.data["error_type"]=="tool_execution_error" and "Excel导出拒绝" in result.data["error"]
        assert destination.read_bytes()==b"old destination"
        assert not list((cfg.sessions_resolved/loop.session_id/"output").glob("export_*"))
        return
    info=json.loads(result.summary);book=load_workbook(destination,data_only=False);cell=book.active.cell(2,1)
    text=case in {"nanoseconds","aware","microseconds","time","duration"}
    if text:assert cell.value==value.isoformat() and cell.data_type=="s"
    elif case=="missing":assert cell.value is None
    elif case=="native_date":assert cell.value.date()==value and cell.data_type=="d"
    else:assert cell.value==value and cell.data_type=="d"
    audit=info["format_audit"]
    assert audit["temporal_as_text_total"]==int(text)
    assert audit["columns"][0]["temporal_as_text_count"]==int(text)
    if text:assert "时间或时长转文本" in info["message"]
    book.close();pd.testing.assert_frame_equal(loop.context.workspace.get("temporal"),frame)


def _export_failure(monkeypatch, destination, output, fmt, phase):
    """Inject one storage/encoding failure; retain actual partial bytes."""
    from pathlib import Path
    from data_agent.tools import data_io
    from data_agent.session import history
    import pandas as pd
    fired = []
    previous_destination = destination.read_bytes() if destination.exists() else None
    if phase == "serialize":
        if fmt == "csv":
            original = pd.DataFrame.to_csv
            def fail(frame, path_or_buf=None, *args, **kwargs):
                if not fired:
                    fired.append(phase)
                    if isinstance(path_or_buf, (str, Path)):
                        Path(path_or_buf).write_bytes(b"partial CSV")
                    elif path_or_buf is not None:
                        path_or_buf.write(b"partial CSV")
                    raise OSError("injected export serialize failure")
                return original(frame, path_or_buf, *args, **kwargs)
            monkeypatch.setattr(pd.DataFrame, "to_csv", fail)
        else:
            method = "_serialize_json_export" if fmt == "json" else "_serialize_excel_export"
            original = getattr(data_io, method)
            def fail(*args, **kwargs):
                value = original(*args, **kwargs)
                if not fired:
                    fired.append(phase)
                    raise OSError("injected export serialize failure")
                return value
            monkeypatch.setattr(data_io, method, fail)
    elif phase in {"temporary", "snapshot"}:
        original = Path.write_bytes
        def fail(path, data):
            committed_destination = destination.exists() and destination.read_bytes() != previous_destination
            selected = (path.parent == destination.parent and path.name.startswith(".atomic-")) if phase == "temporary" else (committed_destination and path.parent == output and (path.name.startswith("export_") or path.name.startswith(".atomic-")))
            if selected and not fired:
                fired.append(phase)
                original(path, b"partial export bytes")
                raise OSError("injected export " + phase + " failure")
            return original(path, data)
        monkeypatch.setattr(Path, "write_bytes", fail)
    elif phase in {"replace", "after_replace"}:
        original = Path.replace
        def fail(path, target):
            if Path(target).resolve() == destination.resolve() and not fired:
                fired.append(phase)
                if phase == "after_replace": original(path, target)
                raise OSError("injected export " + phase + " failure")
            return original(path, target)
        monkeypatch.setattr(Path, "replace", fail)
    else:
        assert phase == "manifest"
        original = history.register_artifact
        def fail(*args, **kwargs):
            value = original(*args, **kwargs)
            if not fired:
                fired.append(phase)
                raise OSError("injected export manifest failure")
            return value
        monkeypatch.setattr(history, "register_artifact", fail)
    return fired


@pytest.mark.parametrize("tool", ["export_data"])
@pytest.mark.parametrize("fmt", ["csv", "json", "excel"])
@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("phase", ["serialize", "temporary", "replace", "after_replace", "snapshot", "manifest"])
def test_export_failure_preserves_previous_bytes_artifacts_and_source(engine, monkeypatch, tool, fmt, existing, phase):
    from pathlib import Path
    from data_agent.tools.registry import registry
    import pandas as pd
    loop, cfg = engine
    destination = cfg.workspace_resolved / "data" / ("existing." + {"excel": "xlsx"}.get(fmt, fmt))
    destination.parent.mkdir(parents=True, exist_ok=True)
    args = {"name": "orders", "path": str(destination), "fmt": fmt}
    if tool == "export_output": args["output_type"] = "data"
    own = cfg.sessions_resolved / loop.session_id
    if existing:
        prior = registry.execute(tool, args)
        assert not (prior.data or {}).get("error"), prior.summary
    before = {p.relative_to(own).as_posix(): p.read_bytes() for p in own.rglob("*") if p.is_file()}
    previous = destination.read_bytes() if existing else None
    changed = loop.context.workspace.get("orders").copy(deep=True)
    changed["amount"] += 1
    loop.context.workspace.add("orders", changed)
    frame = loop.context.workspace.get("orders").copy(deep=True)
    identity = loop.context.workspace.get_data_identity("orders")
    with monkeypatch.context() as fault:
        fired = _export_failure(fault, destination, own / "output", fmt, phase)
        result = registry.execute(tool, args)
    assert fired == [phase]
    assert (result.data or {}).get("error"), result.summary
    assert destination.read_bytes() == previous if existing else not destination.exists()
    assert {p.relative_to(own).as_posix(): p.read_bytes() for p in own.rglob("*") if p.is_file()} == before
    assert not list(destination.parent.glob(".atomic-*.tmp"))
    assert loop.context.workspace.get_data_identity("orders") == identity
    pd.testing.assert_frame_equal(loop.context.workspace.get("orders"), frame)


@pytest.mark.parametrize('tool,fmt,phase', [('export_data', 'csv', 'temporary'), ('export_data', 'json', 'snapshot'), ('export_data', 'excel', 'manifest'), ('export_output', 'csv', 'manifest'), ('export_output', 'json', 'temporary'), ('export_output', 'excel', 'snapshot')])
def test_normal_app_failed_export_keeps_old_download_after_version_change_refresh_and_restart(engine, monkeypatch, tool, fmt, phase):
    import pandas as pd
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.tools.data_io import _record_trust_workflow
    _, cfg = engine
    content = "只将当前experiment完整导出为指定格式文件，提供本次下载。"
    args = {"name": "experiment", "path": "output/current." + {"excel": "xlsx"}.get(fmt, fmt), "fmt": fmt}
    if tool == "export_output": args["output_type"] = "data"
    ExportModel=_NativeProductModel
    model = ExportModel(content, "experiment", tool, args, [{"kind": "artifact", "scope": {"datasets": ["experiment"]}}])
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    sid = "s3_atomic_" + tool + "_" + fmt + "_" + phase
    loop = manager.get_or_create(sid)
    def install(values):
        frame = pd.DataFrame({"amount": values, "text": ["中文", "original"]})
        with use_agent_context(loop.context):
            loop.context.workspace.add("experiment", frame)
            _record_trust_workflow(session_id=sid, state=loop.context.analysis_state, dataset="experiment", df=frame, applied=[], needs_confirm=[], quality={}, interpretation_data={}, detail_path="")
    install([10, 20])
    app = create_app(); app.config["agent_manager"] = manager
    def turn(http):
        response = http.post("/api/chat", json={"session_id": sid, "message": model.content})
        events = [(b.split("\n", 1)[0][7:], json.loads(b.split("\ndata: ", 1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends = [d for e, d in events if e == "turn_end"]
        assert len(ends) == 1 and ends[0]["status"] == "completed", events
        saved = load_session(sid)["messages"][-1]
        answer = read_answer(sid, saved["answer_ref"])
        assert answer["body"] == saved["content"] == ends[0]["reply_content"]
        return saved, answer
    own = cfg.sessions_resolved / sid; working = own / "output" / ("current." + {"excel": "xlsx"}.get(fmt, fmt))
    with app.test_client() as http:
        first_saved, first = turn(http)
        assert first["requirement_outcomes"][-1]["status"] == "answered", first
        artifact = first["source_snapshot"]["artifacts"][0]
        download_url = "/api/files/sessions/" + sid + "/" + artifact["path"]
        old_download = http.get(download_url).data; old_working = working.read_bytes()
        manifest = (own / "artifacts.json").read_bytes()
        published = {p.name: p.read_bytes() for p in (own / "output").glob("export_*")}
        prior_receipts = {r["id"] for r in loop.context.analysis_state.tool_receipts if r["tool_name"] == tool}
        install([30, 40]); current_identity = loop.context.workspace.get_data_identity("experiment")
        model=_NativeProductModel("将当前experiment新版重新完整导出为指定格式文件，提供本次下载。",
            "experiment",tool,args,[{"kind":"artifact","scope":{"datasets":["experiment"]}}])
        loop.client=loop.auxiliary_llm_client=model
        accepted=deepcopy(loop.context.analysis_state.accepted_answers)
        with monkeypatch.context() as fault:
            fired=_export_failure(fault,working,own/"output",fmt,phase)
            response=http.post("/api/chat",json={"session_id":sid,"message":model.content})
            events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        assert fired==[phase] and [d["status"] for e,d in events if e=="turn_end"]==["failed"],events
        assert loop.context.analysis_state.accepted_answers==accepted
        assert working.read_bytes() == old_working
        current_manifest = json.loads((own / "artifacts.json").read_bytes())
        previous_manifest = json.loads(manifest)
        assert all(entry in current_manifest for entry in previous_manifest)
        assert [entry for entry in current_manifest if entry["type"] == "file"] == [entry for entry in previous_manifest if entry["type"] == "file"]
        additions = [entry for entry in current_manifest if entry not in previous_manifest]
        assert all(entry["type"] not in {"accepted_answer","file"} for entry in additions)
        assert {p.name: p.read_bytes() for p in (own / "output").glob("export_*")} == published
        assert not list((own / "output").glob(".atomic-*.tmp"))
        assert http.get(download_url).data == old_download
        assert read_answer(sid, first_saved["answer_ref"]) == first
        assert [n for n in model.calls if n!="tool_search"]==["start_analysis",tool]
        assert {r["id"] for r in loop.context.analysis_state.tool_receipts if r["tool_name"] == tool} == prior_receipts
        assert loop.context.workspace.get_data_identity("experiment") == current_identity
        refreshed = http.get("/api/sessions/" + sid).get_json()
        assert {m.get("answer_ref", {}).get("path") for m in refreshed["messages"] if m.get("answer_ref")} >= {first_saved["answer_ref"]["path"]}
        exported = export_assistant_reply(sid, first["body"], "md")
        assert first["body"] in (own / "reports" / exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    restarted = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app.config["agent_manager"] = restarted
    with app.test_client() as http:
        assert http.get(download_url).data == old_download
        assert any(m.get("answer_ref") == first_saved["answer_ref"] for m in http.get("/api/sessions/" + sid).get_json()["messages"])
    assert read_answer(sid, first_saved["answer_ref"]) == first


@pytest.mark.parametrize("n", [-1, 0, 51, 100, True, 1.5, "10", None])
def test_preview_rejects_unsupported_requested_row_count_before_reading(engine, monkeypatch, n):
    from data_agent.tools import data_understand
    from data_agent.tools.registry import registry
    called = []
    monkeypatch.setattr(data_understand, "get_df", lambda name: called.append(name))
    result = registry.execute("preview_data", {"name": "orders", "n": n})
    assert (result.data or {}).get("error"), result.summary
    assert called == []


@pytest.mark.parametrize("case,n,total,expected", [("default", None, 60, 10), ("one", 1, 60, 1), ("ten", 10, 60, 10), ("limit", 50, 60, 50), ("short", 50, 3, 3), ("empty", 10, 0, 0)])
def test_preview_original_values_order_and_explicit_requested_returned_source_scope(engine, case, n, total, expected):
    import pandas as pd
    from data_agent.tools.registry import registry
    loop, _ = engine
    frame = pd.DataFrame({"row_id": range(total), "amount": [0.423456789012345] * total})
    loop.context.workspace.add("preview_source", frame)
    identity = loop.context.workspace.get_data_identity("preview_source")
    args = {"name": "preview_source"}
    if n is not None: args["n"] = n
    result = registry.execute("preview_data", args)
    data = result.data
    assert not (data or {}).get("error"), result.summary
    assert data["data"] == frame.head(expected).to_dict("records")
    assert data["rows"] == expected and data["shape"] == {"rows": total, "columns": 2}
    assert data["observation"] == {"requested_rows": 10 if n is None else n, "returned_rows": expected, "source_rows": total, "preview_limit": 50, "row_order": "current_dataset_order", "scope": "first_rows"}
    assert "预览" in result.summary and "请求" in result.summary and "实际" in result.summary and "源表" in result.summary
    pd.testing.assert_frame_equal(loop.context.workspace.get("preview_source"), frame)
    assert loop.context.workspace.get_data_identity("preview_source") == identity


@pytest.mark.parametrize("fault", ["value", "order", "rows", "columns", "shape", "requested", "returned", "total"])
def test_preview_closed_adapter_rejects_changed_records_or_scope(engine, monkeypatch, fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    loop, _ = engine
    rid, _ = execute(loop, "preview_data", {"name": "orders", "n": 2})
    original = native.load_receipt_result
    def changed(**kwargs):
        context, receipt, result, binding = original(**kwargs); result = deepcopy(result)
        if fault == "value": result["data"][0]["amount"] = 999
        elif fault == "order": result["data"].reverse()
        elif fault == "rows": result["rows"] = 99
        elif fault == "columns": result["columns"] = ["other"]
        elif fault == "shape": result["shape"]["rows"] = 999
        else: result.setdefault("observation", {})[{"requested": "requested_rows", "returned": "returned_rows", "total": "source_rows"}[fault]] = 999
        return context, receipt, result, binding
    monkeypatch.setattr(native, "load_receipt_result", changed)
    with pytest.raises(ValueError): native.resolve_native_products(session_id=loop.session_id, receipt_id=rid)[0]


@pytest.mark.parametrize("phase", ["planning", "synthesis", "error"])
def test_preview_cannot_read_record_values_in_forbidden_scope(engine, phase):
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    from data_agent.tools.registry import registry
    loop, _ = engine
    with loop.context.bind_workspace_scope(WorkspaceScopeSnapshot(phase=phase)):
        result = registry.execute("preview_data", {"name": "orders", "n": 2})
    assert (result.data or {}).get("error"), result.summary
    assert not (result.data or {}).get("data")


@pytest.mark.parametrize("requested", [1, 2])
def test_preview_delivery_matches_exact_requested_row_count(engine, requested):
    from tests.support.publication_runtime import snapshot_for_turn
    loop, _ = engine
    request(loop, "交付当前前两行预览", [{"kind": "table", "scope": {"datasets": ["orders"], "parameters": {"preview_n": requested, "preview_output": "data"}}}])
    execute(loop, "preview_data", {"name": "orders", "n": 2})
    req = snapshot_for_turn(loop).as_dict()["requirements"][0]
    assert bool(req["claim_ids"]) == (requested == 2)


@pytest.mark.parametrize('case', ['default', 'limit', 'empty', 'rejected'])
def test_normal_app_preview_actual_upload_formal_plan_scope_sse_save_refresh_and_export(engine, case):
    import io
    import pandas as pd
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _, cfg = engine
    total = 0 if case == "empty" else 3 if case == "short" else 60
    n = 1 if case == "one" else 50 if case in {"limit", "short"} else 100 if case == "rejected" else 10
    expected = min(n, total)
    frame = pd.DataFrame({"row_id": range(total), "amount": range(total)})
    content = "预览上传数据，将其命名为experiment；按源表当前顺序提供前" + str(n) + "行，并说明请求行数、实际返回数和源表总行数，不能把预览说成全表交付。"
    params = {} if case == "rejected" else {"preview_n": n}
    specs = [{"kind": "table", "scope": {"datasets": ["experiment"], "parameters": dict(params, preview_output=output)}} for output in ["data", "observation"]]
    args = {"name": "experiment"}
    if case != "default": args["n"] = n
    class PreviewReviewModel(_NativeProductModel):
        def observe_host_review(self, review):
            super().observe_host_review(review)
            part,=[p for p in review['parts'] if p.get('request_root')]
            assert part["text"] == content
            previews = [c for c in review["claims"] if c.get("target", {}).get("tool") == "preview_data"]
            if case == "rejected":
                assert n == 100 and not previews
            else:
                products = [c for c in previews if c["target"].get("business_product", {}).get("kind") == "table"]
                assert len(products) == 2
                values = {c["target"]["business_product"]["parameters"]["preview_output"]: c["value"] for c in products}
                assert all(c["target"]["dataset"] == "experiment" and c["target"]["parameters"] == args
                    and c["target"]["business_product"]["parameters"]["preview_n"] == n for c in products)
                assert values["data"] == [{"row_id": i, "amount": i} for i in range(expected)]
                assert values["observation"] == {"preview_limit": 50, "requested_rows": n, "returned_rows": expected,
                    "row_order": "current_dataset_order", "scope": "first_rows", "source_rows": total}

        def review_live(self,view):
            response=super().review_live(view)
            if case=='rejected':
                doc=json.loads(response.text)
                for row in doc['decisions'].values():row['reason']='本次前100行预览未计算；数据载入不代替所请求的预览结果。'
                response.text=json.dumps(doc,ensure_ascii=False)
            return response

    model = PreviewReviewModel(content, "experiment", "preview_data", args, specs, expected_result_available=case != "rejected")
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app(); app.config["agent_manager"] = manager
    sid = "s3_preview_" + case; raw = frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http, observe_review(model):
        ticket = http.post("/api/upload", data={"file": (io.BytesIO(raw), "preview.csv")}, content_type="multipart/form-data").get_json()
        assert ticket["sha256"] == "sha256:" + hashlib.sha256(raw).hexdigest(); model.ticket = ticket
        response = http.post("/api/chat", json={"session_id": sid, "message": content, "uploads": [ticket]})
        events = [(b.split("\n", 1)[0][7:], json.loads(b.split("\ndata: ", 1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends = [d for e, d in events if e == "turn_end"]
        assert len(ends) == 1 and ends[0]["status"] == "completed", events
        refreshed = http.get("/api/sessions/" + sid).get_json()
    saved = load_session(sid)["messages"][-1]; answer = read_answer(sid, saved["answer_ref"])
    assert answer["body"] == saved["content"] == ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"] == ("partial" if case == "rejected" else "answered"), answer
    assert answer["audit_status"] == "reviewed" and len(model.audit_requests) == 1
    if case == "rejected":
        coverage = [t for t in answer["render_trace"] if t["kind"] == "request"]
        assert len(coverage) == 1 and coverage[0]["disposition"] == "reject"
        missing=coverage[0]['obligation_checks']
        assert missing and all(c['outcome']=='missing' and c['support_refs']==[] for c in missing)
        # Host-owned segments must still cover the entire unfulfilled original.
        cursor=0
        for check in sorted(missing,key=lambda c:c['source']['start']):
            assert check['source']['start']==cursor
            cursor=check['source']['end']
        assert cursor==len(content)
        rejected = [m for m in load_session(sid)["messages"] if m.get("role") == "tool" and m.get("name") == "preview_data"]
        assert len(rejected) == 1
        issue, _ = json.JSONDecoder().raw_decode(rejected[0]["content"])
        assert issue["code"] == "invalid_tool_arguments" and issue["phase"] == "admission" and issue["path"] == ["n"]
        assert any(error["path"] == ["n"] and "100" in error["message"] and "50" in error["message"] for error in json.loads(issue["error"]))
        assert not any(c["target"]["tool"] == "preview_data" for c in answer["source_snapshot"]["claims"])
        assert not any(r["tool_name"] == "preview_data" for r in manager.get(sid).context.analysis_state.tool_receipts)
    else:
        values = {c["basis_refs"][0]["result_path"][0]: c["value"] for c in answer["source_snapshot"]["claims"] if c["target"]["tool"] == "preview_data"}
        assert values["data"] == frame.head(expected).to_dict("records")
        assert values["observation"]["requested_rows"] == n and values["observation"]["returned_rows"] == expected and values["observation"]["source_rows"] == total
        assert "预览" in answer["body"] and "全表" in answer["body"]
        receipt = next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"] == "preview_data")
        assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]
    assert [name for name in model.calls if name!="tool_search"]==["load_data", "start_analysis", "preview_data"]
    loaded = [r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"] == "load_data"]
    assert len(loaded) == 1 and loaded[0]["arguments"] == {"source": "upload:" + ticket["upload_id"], "name": "experiment"}
    assert ticket["filename"] == "preview.csv"
    upload_directory = cfg.sessions_resolved / sid / "uploads" / ticket["upload_id"]
    upload_path = upload_directory / ticket["filename"]
    record_path = upload_directory / "upload.json"
    assert upload_directory.resolve().is_relative_to((cfg.sessions_resolved / sid).resolve())
    assert not upload_directory.is_symlink() and not upload_path.is_symlink() and not record_path.is_symlink()
    original_record = json.loads(record_path.read_text(encoding="utf-8"))
    assert original_record["status"] == "loaded" and original_record["session_id"] == sid
    assert original_record["upload_id"] == ticket["upload_id"] and original_record["filename"] == ticket["filename"]
    assert upload_path.read_bytes() == raw
    assert original_record["size"] == ticket["size"] == len(raw)
    assert original_record["sha256"] == ticket["sha256"] == "sha256:" + hashlib.sha256(raw).hexdigest()
    source_id = "sha256:" + hashlib.sha256(str(upload_path.resolve()).encode("utf-8")).hexdigest()
    assert loaded[0]["operation_binding"]["input_file"]["source_id"] == source_id
    assert loaded[0]["data_identities"]["experiment"]["source_origins"] == [{"kind": "uploaded_file",
        "file_sha256": ticket["sha256"], "source_id": source_id, "session_id": sid}]
    assert loaded[0]["operation_binding"]["input_file"]["sha256"] == ticket["sha256"]
    assert loaded[0]["data_identities"]["experiment"]["source_origins"][0]["file_sha256"] == ticket["sha256"]
    assert any(m.get("answer_ref") == saved["answer_ref"] for m in refreshed["messages"])
    exported = export_assistant_reply(sid, answer["body"], "md")
    assert answer["body"] in (cfg.sessions_resolved / sid / "reports" / exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")




def test_normal_app_factor_auto_features_preserves_empty_dispatch_and_actual_columns(engine,monkeypatch):
    import io,math
    import numpy as np
    from pathlib import Path
    from scipy.stats import norm,t as student_t
    from tests.test_trusted_publication_native_families import _factor_frame
    from tests.test_trusted_publication_runtime import _s3_distribution_id_save
    from tests.support.rendered_text import table_rows,has_record,visible_text
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session,list_artifacts
    from data_agent.agent.context import get_current_context,use_agent_context
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.agent.publication.facts import load_execution_plan,load_receipt_result
    from data_agent.tools.registry import registry
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;frame=_factor_frame()
    args={"name":"experiment","target_col":"amount","features":""}
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"metrics":["amount"],"parameters":{"factor_output":"estimates"}}}]
    content="Use the uploaded data as experiment; keep automatic numeric feature selection for amount and report all adjusted-association estimates with original method limitations. Do not specify unit or time roles and do not claim causality."
    proposals=[];dispatches=[]
    class ObservedAutoPrimary(_NativeProductModel):
        def chat(self,*positional,**keywords):
            response=super().chat(*positional,**keywords)
            for call in response.tool_calls:
                if call.name=="attribution_analysis":
                    proposals.append({"id":call.id,"name":call.name,"arguments":deepcopy(call.arguments),"raw_arguments":call.raw_arguments})
                    _s3_distribution_id_save("factor_auto_proposal_"+str(len(proposals)),dict(proposal=proposals[-1],args=args,specs=specs))
                    assert {k:v for k,v in call.arguments.items() if k!="necessary_scope"}==args
            return response
    model=ObservedAutoPrimary(content,"experiment","attribution_analysis",deepcopy(args),deepcopy(specs),expected_result_available=True)
    auxiliary=_NativeProductModel(content,"experiment","attribution_analysis",deepcopy(args),deepcopy(specs),expected_result_available=True)
    assert model.actions[-1]==("attribution_analysis",args) and model.args==args
    producer=registry.get("attribution_analysis").func;original_execute=registry.execute
    def observe_execute(name,params):
        tool,parameters=name,params
        if tool!="attribution_analysis":return original_execute(tool,parameters)
        assert parameters==args and registry.get(tool).func is producer
        context=get_current_context();assert context is not None
        state=context.analysis_state;plan=deepcopy(state.analysis_plan)
        steps=[s for s in plan["method_plan"] if s.get("method")==tool and s.get("method_parameters")==args]
        assert len(steps)==1 and not any(v["tool_name"]==tool for v in state.tool_receipts)
        step=steps[0]
        assert all("factor_features" not in d["scope"].get("parameters",{}) and "factor_unit_col" not in d["scope"].get("parameters",{}) and "factor_time_col" not in d["scope"].get("parameters",{}) for d in step["required_deliveries"])
        prefix="sessions/"+context.session_id+"/";originals=[]
        for artifact in list_artifacts(context.session_id):
            reference=str(artifact.get("path","")).replace("\\","/")
            if artifact.get("type")!="analysis_plan" or not reference.startswith(prefix+"analysis_flow/"):continue
            location=cfg.sessions_resolved/context.session_id/reference[len(prefix):]
            raw=location.read_bytes();document=json.loads(raw)
            if document.get("id")!=plan["id"] or document.get("plan_sha256")!=plan["plan_sha256"]:continue
            assert "sha256:"+hashlib.sha256(raw).hexdigest()==artifact["sha256"]
            assert document["method_plan"]==plan["method_plan"]
            originals.append({"artifact":deepcopy(artifact),"path":str(location),"raw_sha256":hashlib.sha256(raw).hexdigest(),"raw_hex":raw.hex(),"plan":document})
        assert originals, "An immutable registered plan must exist before the real automatic producer executes."
        observation={"session_id":context.session_id,"arguments":deepcopy(parameters),"plan":plan,"step":deepcopy(step),"originals":originals,"producer_identity_preserved":True,"delegate_returned":False}
        dispatches.append(observation)
        _s3_distribution_id_save("factor_auto_predispatch_"+str(len(dispatches)),dict(proposals=proposals,dispatch=observation))
        result=original_execute(tool,parameters)
        observation["delegate_returned"]=True
        observation["returned_result"]=deepcopy(result.data) if result.data is not None else json.loads(result.summary)
        assert registry.get(tool).func is producer
        return result
    monkeypatch.setattr(registry,"execute",observe_execute)
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_factor_auto_features"
    data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        _s3_distribution_id_save("factor_auto_http_returned",dict(raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,proposals=proposals,dispatches=dispatches,response_status=response.status_code,events=events,session_dir=str(cfg.sessions_resolved/sid)))
        ends=[d for e,d in events if e=="turn_end"]
        assert response.status_code==200 and not any(e=="error" for e,d in events)
        assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    loop=manager.get(sid);saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert model is not auxiliary and loop.client is model and loop.auxiliary_llm_client is auxiliary
    assert not model.audit_requests and len(auxiliary.audit_requests)==1
    assert answer["audit_status"]=="reviewed" and answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["answer_id"]==saved["answer_ref"]["answer_id"] and answer["requirement_outcomes"][0]["status"]=="answered"
    assert any(m.get("answer_ref")==saved["answer_ref"] and m["content"]==answer["body"] for m in refreshed["messages"])
    assert len(proposals)==len(dispatches)==1 and model.calls.count("attribution_analysis")==1
    receipts=[v for v in loop.context.analysis_state.tool_receipts if v["tool_name"]=="attribution_analysis"];assert len(receipts)==1
    receipt=receipts[0];before_call=dispatches[0]
    assert before_call["delegate_returned"] and receipt["arguments"]==args==before_call["arguments"]
    assert receipt["plan_id"]==before_call["plan"]["id"] and receipt["plan_sha256"]==before_call["plan"]["plan_sha256"] and receipt["step_id"]==before_call["step"]["step_id"]
    assert receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]==[d["id"] for d in before_call["step"]["required_deliveries"]]
    assert any(origin.get("file_sha256")==ticket["sha256"] for origin in receipt["data_identities"]["experiment"].get("source_origins",[]))
    for original in before_call["originals"]:assert Path(original["path"]).read_bytes()==bytes.fromhex(original["raw_hex"])
    with use_agent_context(loop.context):
        original_plan=load_execution_plan(loop.context,receipt)
        _,loaded_receipt,result,binding=load_receipt_result(session_id=sid,receipt_id=receipt["id"])
    assert original_plan["id"]==before_call["plan"]["id"] and original_plan["plan_sha256"]==before_call["plan"]["plan_sha256"]
    assert original_plan["method_plan"]==before_call["plan"]["method_plan"] and loaded_receipt==receipt
    assert result==before_call["returned_result"] and binding["data_identities"]==receipt["data_identities"]
    detail_file=cfg.sessions_resolved/sid/receipt["detail_ref"]["path"];detail_bytes=detail_file.read_bytes()
    assert "sha256:"+hashlib.sha256(detail_bytes).hexdigest()==receipt["detail_ref"]["sha256"] and json.loads(detail_bytes)==result
    features=["x","z","noise"]
    assert result["parameters"]=={"target":"amount","features":features,"analysis_unit":"","time_col":""}
    assert result["method_contract"]=="analysis_method_result.v1" and result["method"]=="adjusted_factor_relationships" and result["claim_ceiling"]=="associational"
    assert result["data_identity"]==receipt["data_identities"]["experiment"] and result["effective_n"]==16
    assert result["status"]=="supported" and not result["completion_gaps"] and result["excluded_features"]=={} and result["unstable_features"]==[]
    expected_columns={f:dict(missing_rows=0,non_numeric_rows=0,nonfinite_rows=0,used_for_filter=True) for f in ["amount",*features]}
    assert result["observation"]==dict(source_rows=16,effective_rows=16,excluded_rows=0,columns=expected_columns)
    assert result["unit_observation"]=={"column":"","supplied":False} and result["time_observation"]=={"column":"","supplied":False}
    # Independent balanced-design geometry and HC3 sandwich, not a production-owner oracle.
    design_values=frame[features].to_numpy(dtype=float);target=frame["amount"].to_numpy(dtype=float)
    assert np.all(design_values.mean(axis=0)==0) and np.all(design_values.std(axis=0,ddof=0)==1)
    assert float(target.mean())==0. and float(target.var(ddof=0))==14.
    design=np.column_stack([np.ones(16),design_values]);normalized_target=target/math.sqrt(14)
    inverse=np.linalg.pinv(design);coefficients=inverse@normalized_target
    residual=normalized_target-design@coefficients;leverage=np.diag(design@inverse)
    assert leverage.tolist()==pytest.approx([.25]*16)
    covariance=inverse@np.diag((residual/(1-leverage))**2)@inverse.T
    errors=np.sqrt(np.maximum(np.diag(covariance),0));critical=norm.ppf(.975)
    betas={"x":2/math.sqrt(14),"z":3/math.sqrt(14),"noise":1/math.sqrt(14)}
    raw_p=[float(2*norm.sf(abs(coefficients[i]/errors[i]))) if errors[i]>0 else 0. for i in range(1,4)]
    order=sorted(range(3),key=lambda i:raw_p[i]);corrected=[0.]*3;floor=0.
    for rank,i in enumerate(order):floor=max(floor,min(1.,(3-rank)*raw_p[i]));corrected[i]=floor
    expected_estimates=[];expected_associations=[]
    for i,feature in enumerate(features,1):
        beta=betas[feature];assert coefficients[i]==pytest.approx(beta,abs=1e-14)
        interval=[round(float(coefficients[i]-critical*errors[i]),8),round(float(coefficients[i]+critical*errors[i]),8)]
        assert interval==[round(beta,8),round(beta,8)]
        expected_estimates.append(dict(feature=feature,coefficient=round(beta,8),confidence_interval_95=interval,p_value=round(raw_p[i-1],8),p_value_holm=round(corrected[i-1],8),vif=1.,reliable=True))
        statistic=beta*math.sqrt(14/(1-beta*beta))
        expected_associations.append(dict(feature=feature,pearson_r=round(beta,8),p_value=round(float(2*student_t.sf(abs(statistic),14)),8),n_pairs=16))
    assert result["estimates"]==expected_estimates and result["bivariate_associations"]==expected_associations and result["vif"]=={f:1. for f in features}
    req=answer["source_snapshot"]["requirements"][0]
    assert req["gap"] is None and req["source_request"]==content
    assert req["id"] in {d["requirement_id"] for d in receipt["execution_deliveries"]}
    published=published_refs(answer,"claim")
    products=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published and c["basis_refs"][0]["receipt_id"]==receipt["id"] and c["basis_refs"][0]["result_path"]==["estimates"]]
    assert len(products)==1
    claim=products[0];assert claim["value"]==expected_estimates and claim["basis_refs"][0]["data_identities"]==receipt["data_identities"]
    assert claim["target"]["business_product"]["parameters"]=={"factor_features":features,"factor_unit_col":"","factor_time_col":"","factor_output":"estimates"}
    traces=[t for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==claim["id"] and t.get("disposition")=="accepted"];assert traces
    for trace in traces:
        text=trace["rendered_text"];assert answer["body"][trace["start"]:trace["end"]]==text and req["id"] in trace["requirement_ids"]
        shown=table_rows(text)[0]
        assert len(shown)==4 and [r[shown[0].index("feature")] for r in shown[1:]]==features
        for i,row in enumerate(expected_estimates,1):
            assert has_record(text,{k:v for k,v in row.items() if k!="confidence_interval_95"})
            marker="\n\n\u7b2c "+str(i)+" \u9879\n\n";assert text.count(marker)==1
            section=text.split(marker,1)[1]
            if i<3:section=section.split("\n\n\u7b2c "+str(i+1)+" \u9879\n\n",1)[0]
            interval=section.split("confidence\\_interval\\_95\n\n",1)[1]
            for ordinal,value in enumerate(row["confidence_interval_95"],1):assert has_record(interval,{"\u5e8f\u53f7":ordinal,"\u539f\u503c":value})
        assert all(limit in visible_text(text) for limit in result["limitations"])
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown_file=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1];assert markdown_file.is_file()
    markdown_bytes=markdown_file.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    _s3_distribution_id_save("normal_factor_auto_features",dict(raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,proposals=proposals,dispatches=dispatches,events=events,answer=answer,saved=saved,refreshed=refreshed,receipt=receipt,original_plan=original_plan,result=result,binding=binding,detail_path=str(detail_file),detail_sha256=hashlib.sha256(detail_bytes).hexdigest(),expected_estimates=expected_estimates,expected_associations=expected_associations,visible_product=claim,accepted_traces=traces,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_audit_requests=auxiliary.audit_requests,registered_producer_identity_preserved=registry.get("attribution_analysis").func is producer,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))
