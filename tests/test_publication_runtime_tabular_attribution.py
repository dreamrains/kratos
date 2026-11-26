from tests.support.rendered_text import span_text
from data_agent.tools.registry import registry
from tests.support.publication_inputs import verified_dispatch_original,observed_dispatch_original
"""Publication of contribution arithmetic and factor estimates with original scope."""

import hashlib
import json
from copy import deepcopy

import pytest

from tests.support.publication_runtime import (
    _NativeProductModel,
    app_with_manager,
    published_refs,
    read_sse_events,
    upload_csv,
)
from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize("case",["mean_regular","mean_new","mean_gone","mean_missing","sum_zero","sum_many","sum_daily"])
def test_normal_app_contribution_observed_arithmetic_unknown_mean_scope_sse_save_refresh_export(engine,case):
    import hashlib,math
    import pandas as pd
    from tests.support.native_method_cases import _contribution_frame,_contribution_args
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_execution_binding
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
    app = app_with_manager(manager)
    sid="s3_cb_"+case;data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=upload_csv(http, data, "experiment.csv")
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events = read_sse_events(response)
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
    assert receipt["execution_binding_ref"] and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]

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
    assert receipt["arguments"]==args and receipt["execution_binding_ref"]
    with use_agent_context(loop.context):original_dispatch,dispatch_proof=verified_dispatch_original(loop,receipt)
    assert original_dispatch['method_parameters']==registry.get(original_dispatch['method']).effective_arguments(args)
    assert original_dispatch["method"]=="contribute_decomposition" and original_dispatch["method_parameters"]==registry.get(original_dispatch['method']).effective_arguments(args)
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
            text=span_text(answer, trace);assert answer["body"][trace["start"]:trace["end"]]==text and req["id"] in trace["requirement_ids"]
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
    _s3_distribution_id_save("normal_contribution_"+case,dict(case=case,raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,events=events,answer=answer,saved=saved,refreshed=refreshed,values=values,expected_rows=expected_rows,expected_periods=expected_periods,expected_audit=expected_audit,receipt=receipt,dispatch=original_dispatch,dispatch_proof=dispatch_proof,visible_products=visible_products,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_calls=auxiliary.calls,auxiliary_audit_requests=auxiliary.audit_requests,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))


@pytest.mark.parametrize("case",["regular","constant","collinear","short","missing","excluded","scope"])
def test_normal_app_factor_original_ols_unknown_and_scope_sse_save_refresh_export(engine,case):
    import hashlib,math
    from tests.support.native_method_cases import _factor_frame,_factor_args
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_execution_binding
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
    app = app_with_manager(manager)
    sid="s3_factor_"+case;data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=upload_csv(http, data, "experiment.csv")
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events = read_sse_events(response)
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
    assert receipt["execution_binding_ref"] and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]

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
    if case=='missing':
        from tests.support.publication_inputs import read_original_frame
        from data_agent.agent.publication.source_archives import hydrate_refs
        # The direct method oracle retains bad/non-numeric. HTTP also runs
        # the original loader's documented >=90% numeric conversion first.
        identity=receipt['data_identities']['experiment']
        metadata=json.loads((cfg.sessions_resolved/sid/'workspace_meta.json').read_bytes())['datasets']
        raw_name,=[name for name,info in metadata.items() if info['data_identity']['version_id'] in identity['parent_version_ids']]
        raw_input=read_original_frame(loop,raw_name);analysis_input=read_original_frame(loop,'experiment')
        assert raw_input.loc[2,'z']=='bad' and pd.isna(analysis_input.loc[2,'z'])
        assert identity['expression']=='automatic safe type parsing at load'
        with use_agent_context(loop.context):records=hydrate_refs(loop.context.analysis_state.cleaning_logs,trust_records=True)
        conversions=[d for r in records if r.get('dataset')=='experiment' for d in r.get('decisions',[])
            if d.get('column')=='z' and d.get('action')=='object_to_numeric']
        assert len(conversions)==1 and conversions[0]['decision_type']=='notify_auto'
        assert '15/16' in conversions[0]['reason']
        assert expected_columns['z']['missing_rows']==0 and expected_columns['z']['non_numeric_rows']==1
        expected_columns['z'].update(missing_rows=1,non_numeric_rows=0)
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
    assert receipt["arguments"]==args and receipt["execution_binding_ref"]
    with use_agent_context(loop.context):original_dispatch,dispatch_proof=verified_dispatch_original(loop,receipt)
    assert original_dispatch['method_parameters']==registry.get(original_dispatch['method']).effective_arguments(args)
    assert original_dispatch["method"]=="attribution_analysis" and original_dispatch["method_parameters"]==registry.get(original_dispatch['method']).effective_arguments(args)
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
            text=span_text(answer, trace);assert answer["body"][trace["start"]:trace["end"]]==text and req["id"] in trace["requirement_ids"]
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
    _s3_distribution_id_save("normal_factor_"+case,dict(case=case,raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,events=events,answer=answer,saved=saved,refreshed=refreshed,values=values,expected_estimates=expected_estimates,expected_audit=expected_audit,expected_unit=expected_unit,expected_time=expected_time,receipt=receipt,dispatch=original_dispatch,dispatch_proof=dispatch_proof,visible_products=visible_products,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_calls=auxiliary.calls,auxiliary_audit_requests=auxiliary.audit_requests,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))


def test_normal_app_factor_auto_features_preserves_empty_dispatch_and_actual_columns(engine,monkeypatch):
    import math
    import numpy as np
    from pathlib import Path
    from scipy.stats import norm,t as student_t
    from tests.support.native_method_cases import _factor_frame
    from tests.test_trusted_publication_runtime import _s3_distribution_id_save
    from tests.support.rendered_text import table_rows,has_record,visible_text
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session,list_artifacts
    from data_agent.agent.context import get_current_context,use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.facts import load_execution_binding,load_receipt_result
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
        state=context.analysis_state
        assert not any(v['tool_name']==tool for v in state.tool_receipts)
        original=observed_dispatch_original(context,tool,parameters)
        dispatch=original['binding']
        assert all('factor_features' not in d['scope'].get('parameters',{}) and 'factor_unit_col' not in d['scope'].get('parameters',{}) and 'factor_time_col' not in d['scope'].get('parameters',{}) for d in dispatch['execution_deliveries'])
        observation={'session_id':context.session_id,'arguments':deepcopy(parameters),
            'dispatch':dispatch,'original':original,'producer_identity_preserved':True,'delegate_returned':False}
        dispatches.append(observation)
        _s3_distribution_id_save("factor_auto_predispatch_"+str(len(dispatches)),dict(proposals=proposals,dispatch=observation))
        result=original_execute(tool,parameters)
        observation["delegate_returned"]=True
        observation["returned_result"]=deepcopy(result.data) if result.data is not None else json.loads(result.summary)
        assert registry.get(tool).func is producer
        return result
    monkeypatch.setattr(registry,"execute",observe_execute)
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app = app_with_manager(manager)
    sid="s3_factor_auto_features"
    data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=upload_csv(http, data, "experiment.csv")
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events = read_sse_events(response)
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
    assert receipt['execution_binding_ref']['sha256']==before_call['original']['sha256']
    assert receipt['required_delivery_ids']==[d['id'] for d in before_call['dispatch']['execution_deliveries']]
    assert any(origin.get("file_sha256")==ticket["sha256"] for origin in receipt["data_identities"]["experiment"].get("source_origins",[]))
    assert Path(before_call['original']['path']).read_bytes()==bytes.fromhex(before_call['original']['raw_hex'])
    with use_agent_context(loop.context):
        original_dispatch,dispatch_proof=verified_dispatch_original(loop,receipt)
        _,loaded_receipt,result,binding=load_receipt_result(session_id=sid,receipt_id=receipt["id"])
    assert original_dispatch==before_call['dispatch']
    assert loaded_receipt==receipt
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
        text=span_text(answer, trace);assert answer["body"][trace["start"]:trace["end"]]==text and req["id"] in trace["requirement_ids"]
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
    _s3_distribution_id_save("normal_factor_auto_features",dict(raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,proposals=proposals,dispatches=dispatches,events=events,answer=answer,saved=saved,refreshed=refreshed,receipt=receipt,dispatch=original_dispatch,dispatch_proof=dispatch_proof,result=result,binding=binding,detail_path=str(detail_file),detail_sha256=hashlib.sha256(detail_bytes).hexdigest(),expected_estimates=expected_estimates,expected_associations=expected_associations,visible_product=claim,accepted_traces=traces,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_audit_requests=auxiliary.audit_requests,registered_producer_identity_preserved=registry.get("attribution_analysis").func is producer,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))
