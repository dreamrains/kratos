from tests.support.rendered_text import span_text
from tests.support.publication_inputs import verified_dispatch_original
"""App publication of funnels, cohorts, segmentation, and ranked results."""

import json
import pytest

from tests.support.publication_runtime import (
    _NativeProductModel,
    app_with_manager,
    published_refs,
    upload_csv,
)
from tests.test_trusted_publication_runtime import _s3_distribution_id_save
from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize("case",["ordered","sets","aggregate","rates","missing","zero","inferred"])
def test_normal_app_funnel_actual_upload_exact_plan_full_results_sse_save_refresh_export(engine,case):
    import hashlib
    from copy import deepcopy
    from tests.support.rendered_text import has_record,has_number,has_pair,visible_text
    from data_agent.agent.context import use_agent_context
    import pandas as pd
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine
    content="分析上传数据，将其命名为experiment；交付指定漏斗的步骤、整体比例和分组，保留未知与方法边界。"
    if case in {"ordered","sets"}:
        frame=pd.DataFrame({"uid":[1]*3,"event":["B","A","B"],"time":["2026-01-01 09:00","2026-01-01 10:00","2026-01-01 11:00"]})
        args={"mode":"steps","user_col":"uid","event_col":"event","steps":"A,B","time_col":"time" if case=="ordered" else ""}
        expected=[1,1];overall=1.
    elif case=="rates":
        frame=pd.DataFrame({"A":[1.]*100,"B":[1.]*10+[0.]*90,"dim":["X"]*10+["Y"]*90})
        args={"mode":"rates","rate_cols":"A,B","dimension":"dim"};expected=[None,None];overall=.1
    else:
        frame=pd.DataFrame({"step":["A","B","A","B"],"count":[10,10,90,0],"dim":["X","X","Y","Y"]})
        args={"mode":"aggregate","step_col":"step","count_col":"count","steps":"A,B","dimension":"dim"};expected=[100,10];overall=.1
        if case=="missing":frame=frame.iloc[[0,2]];expected=[100,None];overall=None
        if case=="zero":frame["count"]=0;expected=[0,0];overall=None
        if case=="inferred":args["steps"]=""
    params={"funnel_mode":args["mode"],"funnel_steps":args.get("steps",""),"funnel_dimension":args.get("dimension","")}
    scope={"datasets":["experiment"],"parameters":params}
    specs=[{"kind":"table","scope":dict(scope,parameters=dict(params,funnel_output="steps"))},
           {"kind":"measurement","scope":dict(scope,quantity="value",parameters=dict(params,funnel_output="overall_conversion"))}]
    if args.get("dimension"):specs.append({"kind":"table","scope":dict(scope,parameters=dict(params,funnel_output="dimension_funnels"))})
    model=_NativeProductModel(content,"experiment","funnel_analysis",deepcopy(dict(name="experiment",**args)),deepcopy(specs),expected_result_available=case not in {'missing','zero'})
    auxiliary=_NativeProductModel(content,"experiment","funnel_analysis",deepcopy(dict(name="experiment",**args)),deepcopy(specs),expected_result_available=case not in {'missing','zero'})
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app = app_with_manager(manager)
    sid="s3_funnel_"+case
    data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=upload_csv(http, data, "experiment.csv")
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"]);loop=manager.get(sid)
    assert model is not auxiliary and loop.client is model and loop.auxiliary_llm_client is auxiliary
    assert response.status_code==200 and not any(kind=="error" for kind,value in events)
    assert answer["audit_status"]=="reviewed" and saved["answer_ref"]["answer_id"]==answer["answer_id"]
    assert auxiliary.audit_requests and not model.audit_requests
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if case in {"missing","zero"} else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    values={c["basis_refs"][0]["result_path"][0]:c["value"] for c in claims}
    assert [s["count"] for s in values["steps"]]==expected and values["overall_conversion"]==overall
    if args.get("dimension"):assert set(values["dimension_funnels"])=={"X","Y"}
    step_names=["A","B"]
    step_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["steps"])
    step_trace=next(span_text(answer, t) for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==step_claim["id"] and t.get("disposition")=="accepted")
    assert step_trace in answer["body"]
    overall_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["overall_conversion"])
    overall_trace=next(span_text(answer, t) for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==overall_claim["id"] and t.get("disposition")=="accepted")
    assert overall_trace in answer["body"]
    assert "overall_conversion：未知" in visible_text(overall_trace) if overall is None else has_number(overall_trace,"overall_conversion",overall)
    for label,count in zip(step_names,expected):assert has_record(step_trace,{"step":label,"count":count})
    assert values["steps"][1]["step_conversion"]==overall
    assert has_record(step_trace,{"step":"B","step_conversion":overall})
    group_sections={}
    if args.get("dimension"):
        group_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["dimension_funnels"])
        group_trace=next(span_text(answer, t) for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==group_claim["id"] and t.get("disposition")=="accepted")
        assert group_trace in answer["body"]
        assert group_trace.count("\n\nX\n\n")==group_trace.count("\n\nY\n\n")==1
        group_sections={"X":group_trace.split("\n\nX\n\n",1)[1].split("\n\nY\n\n",1)[0],"Y":group_trace.split("\n\nY\n\n",1)[1]}
        group_counts={"X":[10,10],"Y":[90,0]} if case not in {"rates","missing","zero"} else {"X":[None,None],"Y":[None,None]} if case=="rates" else {"X":[10,None],"Y":[90,None]} if case=="missing" else {"X":[0,0],"Y":[0,0]}
        for label,counts in group_counts.items():
            part=values["dimension_funnels"][label];ratio=None if case in {"missing","zero"} else 1. if label=="X" else 0.
            assert [s["count"] for s in part["steps"]]==counts and part["overall_conversion"]==ratio
            assert part["steps"][1]["step_conversion"]==ratio
            for step,count in zip(step_names,counts):assert has_record(group_sections[label],{"step":step,"count":count})
            assert has_record(group_sections[label],{"step":"B","step_conversion":ratio})
            assert has_pair(group_sections[label],"overall_conversion","未知") if ratio is None else has_number(group_sections[label],"overall_conversion",ratio)
    if case=="rates":
        assert [s["cumulative_rate"] for s in values["steps"]]==[1.,.1]
        assert [s["effective_n"] for s in values["steps"]]==[100,100]
        for step,value in zip(step_names,[1.,.1]):assert has_record(step_trace,{"step":step,"count":None,"cumulative_rate":value,"effective_n":100})
        for label,rates,n in [("X",[1.,1.],10),("Y",[1.,0.],90)]:
            part=values["dimension_funnels"][label]
            assert [s["cumulative_rate"] for s in part["steps"]]==rates and [s["effective_n"] for s in part["steps"]]==[n,n]
            for step,value in zip(step_names,rates):assert has_record(group_sections[label],{"step":step,"count":None,"cumulative_rate":value,"effective_n":n})
    if case=="rates":assert "累积率列均值之比" in answer["body"] and values["steps"][1]["cumulative_rate"]==.1
    if case=="sets":assert "集合包含" in answer["body"]
    if case=="inferred":assert "降序推断" in answer["body"]
    if case in {"missing","zero"}:assert "未知" in answer["body"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    assert any(m.get("answer_ref")==saved["answer_ref"] and m["content"]==answer["body"] for m in refreshed["messages"])
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown_file=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]
    assert markdown_file.is_file()
    markdown_bytes=markdown_file.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="funnel_analysis")
    dispatch, _ = verified_dispatch_original(manager.get(sid), receipt)
    assert dispatch['execution_authorization_ref']
    assert all(k not in receipt for k in ('plan_id','plan_sha256','step_id','task_id'))
    assert receipt['required_delivery_ids']==[d['id'] for d in receipt['execution_deliveries']]

    assert receipt["arguments"]==dict(name="experiment",**args)
    assert any(origin.get("file_sha256")==ticket["sha256"] for origin in receipt["data_identities"]["experiment"].get("source_origins",[]))
    assert all(c["basis_refs"][0]["receipt_id"]==receipt["id"] and c["basis_refs"][0]["data_identities"]==receipt["data_identities"] for c in claims)
    assert values["steps"][0]["step"]=="A" and values["steps"][1]["step"]=="B"
    if case=="inferred":assert receipt["arguments"]["steps"]=="" and step_claim["target"]["business_product"]["parameters"]["funnel_steps"]==""
    if case=="ordered":assert step_claim["target"]["business_product"]["parameters"]["funnel_time_col"]=="time"
    if case=="sets":assert step_claim["target"]["business_product"]["parameters"]["funnel_time_col"]==""
    _s3_distribution_id_save("normal_funnel_"+case,dict(case=case,raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,events=events,answer=answer,saved=saved,refreshed=refreshed,values=values,receipt=receipt,group_sections=group_sections,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_calls=auxiliary.calls,auxiliary_audit_requests=auxiliary.audit_requests,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))


@pytest.mark.parametrize("case",["regular","excluded","month_end","event_column","duplicate","single_month"])
def test_normal_app_cohort_complete_months_actual_scope_sse_save_refresh_export(engine,case):
    import hashlib
    from copy import deepcopy
    from tests.support.rendered_text import table_rows,has_pair,has_number,visible_text
    from data_agent.agent.context import use_agent_context
    import pandas as pd
    from tests.support.native_method_cases import _cohort_axis_frame
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;frame=_cohort_axis_frame()
    if case=="excluded":frame=pd.concat([frame,pd.DataFrame({"user":[None,"u4","u5",None],"day":["2026-03-02",None,"bad-date","bad-date"]})],ignore_index=True)
    if case=="month_end":frame.loc[1,"day"]="2026-03-31"
    if case=="duplicate":frame=pd.concat([frame,frame],ignore_index=True)
    if case=="single_month":frame=frame.iloc[[0,2]]
    args={"name":"experiment","user_col":"user","time_col":"day","event_col":"type" if case=="event_column" else ""}
    content="分析上传数据，将其命名为experiment；按user和day报告首次观测月的完整去重用户留存矩阵与真实排除范围。"
    params={"cohort_user_col":"user","cohort_time_col":"day","cohort_event_col":args["event_col"]}
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"parameters":dict(params,cohort_output=output)}} for output in ["cohorts","observation"]]
    model=_NativeProductModel(content,"experiment","cohort_analysis",deepcopy(args),deepcopy(specs),expected_result_available=case!='excluded')
    auxiliary=_NativeProductModel(content,"experiment","cohort_analysis",deepcopy(args),deepcopy(specs),expected_result_available=case!='excluded')
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app = app_with_manager(manager)
    sid="s3_cohort_"+case
    data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=upload_csv(http, data, "experiment.csv")
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"]);loop=manager.get(sid)
    assert model is not auxiliary and loop.client is model and loop.auxiliary_llm_client is auxiliary
    assert response.status_code==200 and not any(kind=="error" for kind,value in events)
    assert answer["audit_status"]=="reviewed" and saved["answer_ref"]["answer_id"]==answer["answer_id"]
    assert auxiliary.audit_requests and not model.audit_requests
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if case=="excluded" else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    values={c["basis_refs"][0]["result_path"][0]:c["value"] for c in claims}
    rows=values["cohorts"];assert rows[0]["size"]==2 and rows[0]["retention"]["month_0"]==100.
    if case=="single_month":assert len(rows)==1 and rows[0]["retention"]=={"month_0":100.}
    else:
        assert rows[0]["retention"]=={"month_0":100.,"month_1":0.,"month_2":50.}
        assert rows[1]["retention"]=={"month_0":100.,"month_1":0.,"month_2":None}
        assert rows[0]["user_counts"]=={"month_0":2,"month_1":0,"month_2":1} and "未知" in answer["body"]
    expected_rows=[{"cohort":"2026-01","size":2,"retention":{"month_0":100.,"month_1":0.,"month_2":50.},"user_counts":{"month_0":2,"month_1":0,"month_2":1}},
        {"cohort":"2026-02","size":1,"retention":{"month_0":100.,"month_1":0.,"month_2":None},"user_counts":{"month_0":1,"month_1":0,"month_2":None}}]
    if case=="single_month":expected_rows=[{"cohort":"2026-01","size":2,"retention":{"month_0":100.},"user_counts":{"month_0":2}}]
    assert rows==expected_rows
    matrix_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["cohorts"])
    matrix_trace=next(span_text(answer, t) for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==matrix_claim["id"] and t.get("disposition")=="accepted")
    assert matrix_trace in answer["body"] and bool(matrix_claim["target"].get("completion_gap"))==(case=="excluded")
    assert table_rows(matrix_trace)[0]==[["cohort","size"]]+[[r["cohort"],str(r["size"])] for r in expected_rows]
    visible_sections=[]
    for i,row in enumerate(expected_rows,1):
        marker="\n\n第 "+str(i)+" 项\n\n"
        assert matrix_trace.count(marker)==1
        section=matrix_trace.split(marker,1)[1]
        if i<len(expected_rows):section=section.split("\n\n第 "+str(i+1)+" 项\n\n",1)[0]
        retention=section.split("retention\n\n",1)[1].split("\n\nuser\\_counts\n\n",1)[0]
        counts=section.split("\n\nuser\\_counts\n\n",1)[1]
        for key,part in [("retention",retention),("user_counts",counts)]:
            shown=table_rows(part)[0]
            assert shown[0]==["字段","原值"] and [r[0] for r in shown[1:]]==list(row[key])
            for month,value in row[key].items():
                assert has_pair(part,month,"未知") if value is None else has_number(part,month,value)
        visible_sections.append({"cohort":row["cohort"],"retention":retention,"user_counts":counts})
    audit=values["observation"]
    assert audit["source_rows"]==len(frame) and audit["excluded_rows"]==(4 if case=="excluded" else 0)
    assert audit["effective_rows"]==(2 if case=="single_month" else 8 if case=="duplicate" else 4)
    expected_audit={"source_rows":2 if case=="single_month" else 8 if case in {"duplicate","excluded"} else 4,
        "effective_rows":2 if case=="single_month" else 8 if case=="duplicate" else 4,"excluded_rows":4 if case=="excluded" else 0,
        "missing_user_rows":2 if case=="excluded" else 0,"missing_time_rows":1 if case=="excluded" else 0,"invalid_time_rows":2 if case=="excluded" else 0}
    assert audit==expected_audit
    audit_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["observation"])
    audit_trace=next(span_text(answer, t) for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==audit_claim["id"] and t.get("disposition")=="accepted")
    assert audit_trace in answer["body"]
    for field,value in expected_audit.items():assert has_number(audit_trace,field,value)
    window=["2026-01-01","2026-01-15" if case=="single_month" else "2026-03-31" if case=="month_end" else "2026-03-01"]
    assert all(day in matrix_trace for day in window)
    assert all(limit in visible_text(matrix_trace) for limit in ["首次观测事件不等于真实首次","不能解释为零留存","event_col仅声明事件列，不筛选事件值"])
    assert "首次观测" in answer["body"] and "末月可能不完整" in answer["body"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    assert any(m.get("answer_ref")==saved["answer_ref"] and m["content"]==answer["body"] for m in refreshed["messages"])
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown_file=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]
    assert markdown_file.is_file()
    markdown_bytes=markdown_file.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="cohort_analysis")
    dispatch, _ = verified_dispatch_original(manager.get(sid), receipt)
    assert dispatch['execution_authorization_ref']
    assert all(k not in receipt for k in ('plan_id','plan_sha256','step_id','task_id'))
    assert receipt['required_delivery_ids']==[d['id'] for d in receipt['execution_deliveries']]

    assert receipt["arguments"]==args
    assert any(origin.get("file_sha256")==ticket["sha256"] for origin in receipt["data_identities"]["experiment"].get("source_origins",[]))
    assert all(c["basis_refs"][0]["receipt_id"]==receipt["id"] and c["basis_refs"][0]["data_identities"]==receipt["data_identities"] for c in claims)
    assert matrix_claim["target"]["business_product"]["parameters"]==dict(params,cohort_output="cohorts")
    _s3_distribution_id_save("normal_cohort_"+case,dict(case=case,raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,events=events,answer=answer,saved=saved,refreshed=refreshed,rows=rows,expected_rows=expected_rows,observation=audit,receipt=receipt,visible_sections=visible_sections,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_calls=auxiliary.calls,auxiliary_audit_requests=auxiliary.audit_requests,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))


@pytest.mark.parametrize("case",["regular","constant","singletons","missing","duplicate","single_cluster"])
def test_normal_app_segmentation_actual_clusters_unknown_std_scope_sse_save_refresh_export(engine,case):
    import hashlib
    from copy import deepcopy
    from decimal import Decimal
    from tests.support.rendered_text import table_rows,has_record,has_number
    from data_agent.agent.context import use_agent_context
    import pandas as pd
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;frame=pd.DataFrame({"x":[0.,0.,10.,10.],"y":[1.,3.,11.,13.]});requested=2;expected=2
    if case=="constant":frame=pd.DataFrame({"x":[1.]*4,"y":[2.]*4});requested=3;expected=1
    elif case=="singletons":frame=pd.DataFrame({"x":[1.,10.,100.],"y":[2.,20.,200.]});requested=expected=3
    elif case=="missing":frame.loc[4]=[None,15.]
    elif case=="duplicate":frame=pd.DataFrame({"x":[0.,0.,0.,10.,10.,10.],"y":[1.,1.,1.,11.,11.,11.]})
    elif case=="single_cluster":frame=pd.DataFrame({"x":[1.,2.,3.],"y":[2.,3.,4.]});requested=expected=1
    content="分析上传数据，将其命名为experiment；按x和y聚类，交付实际非空簇、请求与实际簇数和排除范围，保留未知及方法边界。"
    args={"name":"experiment","features":"x,y","n_clusters":requested}
    params={"segmentation_features":["x","y"],"segmentation_n_clusters":requested}
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"metrics":["x","y"],"parameters":dict(params,segmentation_output=output)}} for output in ["clusters","observation"]]
    specs += [{"kind":"measurement","scope":{"datasets":["experiment"],"metrics":["x","y"],"quantity":"count","parameters":dict(params,segmentation_output=output)}} for output in ["requested_n_clusters","n_clusters"]]
    model=_NativeProductModel(content,"experiment","segmentation_analysis",deepcopy(args),deepcopy(specs),expected_result_available=case not in {'constant','singletons','missing'})
    auxiliary=_NativeProductModel(content,"experiment","segmentation_analysis",deepcopy(args),deepcopy(specs),expected_result_available=case not in {'constant','singletons','missing'})
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app = app_with_manager(manager)
    sid="s3_seg_"+case
    data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=upload_csv(http, data, "experiment.csv")
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"]);loop=manager.get(sid)
    assert model is not auxiliary and loop.client is model and loop.auxiliary_llm_client is auxiliary
    assert response.status_code==200 and not any(kind=="error" for kind,value in events)
    assert answer["audit_status"]=="reviewed" and saved["answer_ref"]["answer_id"]==answer["answer_id"]
    assert auxiliary.audit_requests and not model.audit_requests
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if case in {"constant","singletons","missing"} else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    values={c["basis_refs"][0]["result_path"][0]:c["value"] for c in claims}
    assert values["requested_n_clusters"]==requested and values["n_clusters"]==expected==len(values["clusters"])
    assert all(c["size"]>0 for c in values["clusters"])
    assert values["observation"]=={"source_rows":len(frame),"effective_rows":4 if case=="missing" else len(frame),"excluded_rows":1 if case=="missing" else 0,"missing_by_feature":{"x":1 if case=="missing" else 0,"y":0}}
    assert sum(c["size"] for c in values["clusters"])==values["observation"]["effective_rows"]
    if case=="singletons":assert all(c["profile"]["x"]["std"] is None for c in values["clusters"]) and "未知" in answer["body"]
    if case=="constant":assert values["clusters"][0]["profile"]["x"]=={"mean":1.,"std":0.} and "不能制造" in answer["body"]
    if case in {"regular","missing"}:
        ordered=sorted(values["clusters"],key=lambda c:c["profile"]["x"]["mean"])
        assert [c["profile"]["y"] for c in ordered]==[{"mean":2.,"std":1.4142},{"mean":12.,"std":1.4142}]
    clusters=values["clusters"]
    expected_profiles=[{"size":2,"percentage":50.,"profile":{"x":{"mean":0.,"std":0.},"y":{"mean":2.,"std":1.4142}}},
        {"size":2,"percentage":50.,"profile":{"x":{"mean":10.,"std":0.},"y":{"mean":12.,"std":1.4142}}}]
    if case=="constant":expected_profiles=[{"size":4,"percentage":100.,"profile":{"x":{"mean":1.,"std":0.},"y":{"mean":2.,"std":0.}}}]
    elif case=="singletons":expected_profiles=[{"size":1,"percentage":33.33,"profile":{"x":{"mean":x,"std":None},"y":{"mean":2*x,"std":None}}} for x in [1.,10.,100.]]
    elif case=="duplicate":expected_profiles=[{"size":3,"percentage":50.,"profile":{"x":{"mean":0.,"std":0.},"y":{"mean":1.,"std":0.}}},{"size":3,"percentage":50.,"profile":{"x":{"mean":10.,"std":0.},"y":{"mean":11.,"std":0.}}}]
    elif case=="single_cluster":expected_profiles=[{"size":3,"percentage":100.,"profile":{"x":{"mean":2.,"std":1.},"y":{"mean":3.,"std":1.}}}]
    assert [{k:c[k] for k in ("size","percentage","profile")} for c in sorted(clusters,key=lambda c:c["profile"]["x"]["mean"])]==expected_profiles
    cluster_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["clusters"])
    cluster_trace=next(span_text(answer, t) for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==cluster_claim["id"] and t.get("disposition")=="accepted")
    assert cluster_trace in answer["body"] and bool(cluster_claim["target"].get("completion_gap"))==(case in {"constant","singletons","missing"})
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
    for key,value in [("requested_n_clusters",requested),("n_clusters",expected)]:
        count_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==[key])
        count_trace=next(span_text(answer, t) for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==count_claim["id"] and t.get("disposition")=="accepted")
        assert count_trace in answer["body"] and has_number(count_trace.split("\n\n",1)[0],key,value)
        assert not count_claim["target"].get("completion_gap"), "Known requested/actual cluster counts retain their independent availability."
    audit_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["observation"])
    audit_trace=next(span_text(answer, t) for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==audit_claim["id"] and t.get("disposition")=="accepted")
    assert audit_trace in answer["body"]
    assert not audit_claim["target"].get("completion_gap"), "The truthful exclusion audit remains available when cluster descriptions are partial."
    for key in ("source_rows","effective_rows","excluded_rows"):assert has_number(audit_trace,key,values["observation"][key])
    missing_trace=audit_trace.split("\n\nmissing\\_by\\_feature\n\n",1)[1]
    assert has_number(missing_trace,"x",1 if case=="missing" else 0) and has_number(missing_trace,"y",0)
    assert "不证明因果" in answer["body"] and "输入记录" in answer["body"]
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
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="segmentation_analysis")
    dispatch, _ = verified_dispatch_original(manager.get(sid), receipt)
    assert dispatch['execution_authorization_ref']
    assert all(k not in receipt for k in ('plan_id','plan_sha256','step_id','task_id'))
    assert receipt['required_delivery_ids']==[d['id'] for d in receipt['execution_deliveries']]

    assert receipt["arguments"]==args
    assert any(origin.get("file_sha256")==ticket["sha256"] for origin in receipt["data_identities"]["experiment"].get("source_origins",[]))
    assert all(c["basis_refs"][0]["receipt_id"]==receipt["id"] and c["basis_refs"][0]["data_identities"]==receipt["data_identities"] for c in claims)
    assert cluster_claim["target"]["business_product"]["parameters"]==dict(params,segmentation_output="clusters")
    _s3_distribution_id_save("normal_segmentation_"+case,dict(case=case,raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,events=events,answer=answer,saved=saved,refreshed=refreshed,values=values,expected_profiles=expected_profiles,receipt=receipt,display_profiles=display_profiles,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_calls=auxiliary.calls,auxiliary_audit_requests=auxiliary.audit_requests,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))


@pytest.mark.parametrize("case",["descending","ascending","columns","oversized","save","operation_only"])
def test_normal_app_topn_original_precision_exact_range_and_real_effect_sse_save_refresh_export(engine,case,monkeypatch):
    import hashlib
    from copy import deepcopy
    from decimal import Decimal
    from tests.support.rendered_text import table_rows,has_record,has_number,visible_text
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.products import read_products
    import pandas as pd
    from tests.support.native_publication_cases import _operation_spec
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;frame=pd.DataFrame({"id":["A","B","C","D"],"amount":[.123456789012345,.223456789012345,.323456789012345,.423456789012345]})
    ascending=case=="ascending";columns="id" if case=="columns" else "";n=10 if case=="oversized" else 2
    content="分析上传数据，将其命名为experiment；按amount交付指定记录排行，保留原值与真实范围，并按指定参数保存新表。"
    args={"name":"experiment","sort_by":"amount","n":n,"ascending":ascending,"columns":columns}
    selected=["id"] if columns else ["id","amount"]
    params={"topn_sort_by":"amount","topn_ascending":ascending,"topn_n":n,"topn_columns":selected}
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"metrics":selected,"parameters":dict(params,topn_output=output)}} for output in ["records","observation"]]
    specs += [{"kind":"measurement","scope":{"datasets":["experiment"],"metrics":selected,"quantity":"count","parameters":dict(params,topn_output="n")}}]
    if case in {"save","operation_only"}:
        args["save_as"]="ranked"
        if case=="operation_only":specs=[]
        specs.append(_operation_spec("top_n",args,["experiment"]))
    class RankingModel(_NativeProductModel):
        def __init__(self,*a,**kw):
            super().__init__(*a,**kw)
            if case=="save":
                # The second read observes the completed write in a fresh
                # actual request frame, never an old response's source snapshot.
                self.actions.append(("top_n",{k:v for k,v in args.items() if k!="save_as"}))
        def chat(self,*a,**kw):
            response=super().chat(*a,**kw)
            if any(c.name=="top_n" for c in response.tool_calls):request_threads.append(get_ident())
            return response
    model=RankingModel(content,"experiment","top_n",deepcopy(args),deepcopy(specs))
    auxiliary=_NativeProductModel(content,"experiment","top_n",deepcopy(args),deepcopy(specs))
    from threading import get_ident
    from functools import wraps
    from data_agent.tools.registry import registry
    execution_threads=[];request_threads=[];execution_calls=[]
    from data_agent.tools.registry import get_read_only_tools
    assert "top_n" not in get_read_only_tools(registry,for_parallel=True)
    original_execute=registry.execute
    @wraps(original_execute)
    def observe_execute(name,params):
        if name=="top_n":execution_threads.append(get_ident());execution_calls.append(deepcopy(params))
        return original_execute(name,params)
    monkeypatch.setattr(registry,"execute",observe_execute)
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app = app_with_manager(manager)
    sid="s3_tn_"+case;data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=upload_csv(http, data, "experiment.csv")
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    assert len(execution_threads)==(2 if case=="save" else 1)
    assert execution_threads==request_threads
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"]);loop=manager.get(sid)
    assert model is not auxiliary and loop.client is model and loop.auxiliary_llm_client is auxiliary
    assert response.status_code==200 and not any(kind=="error" for kind,value in events)
    assert saved["answer_ref"]["answer_id"]==answer["answer_id"]
    if case == 'operation_only':
        assert answer['audit_status']=='not_applicable' and not auxiliary.audit_requests
        trace, = [t for t in answer['render_trace'] if t['kind']=='request']
        checked = {c['kind']: c['support_refs'] for c in trace['host_obligation_checks']}
        assert set(checked) == {'presentation','result','operation'}
        assert set(checked['result']) == set(published_refs(answer,'claim'))
        assert checked['operation'] == published_refs(answer,'effect')
        from data_agent.agent.publication.presentation_scope import mechanical_settlements
        snapshot = answer['source_snapshot']
        requirement, = snapshot['requirements']
        without_effect, pending = mechanical_settlements(
            requirement, snapshot['claims'], set(checked['result']), effects=snapshot['effects'])
        assert {c['kind'] for c in without_effect} == {'presentation','result'}
        assert [d['kind'] for d in pending] == ['operation']
        without_rank, pending = mechanical_settlements(
            requirement, snapshot['claims'], set(checked['operation']), effects=snapshot['effects'])
        assert [c['kind'] for c in without_rank] == ['operation']
        assert any(d.get('kind') == 'result' for d in pending)
    else:
        assert answer["audit_status"]=="reviewed" and auxiliary.audit_requests
    assert not model.audit_requests
    top_receipts=[r for r in loop.context.analysis_state.tool_receipts if r["tool_name"]=="top_n"]
    assert len(top_receipts)==(2 if case=="save" else 1)
    assert execution_calls==([args,{k:v for k,v in args.items() if k!="save_as"}] if case=="save" else [args])
    receipt_by_id={r["id"]:r for r in top_receipts}
    writes=[r for r in top_receipts if r["arguments"].get("save_as")]
    reads=[r for r in top_receipts if not r["arguments"].get("save_as")]
    assert len(writes)==(1 if case in {"save","operation_only"} else 0) and len(reads)==(0 if case=="operation_only" else 1)
    top_dispatches = {r['id']: verified_dispatch_original(loop, r)[0] for r in top_receipts}
    assert all(d['execution_authorization_ref'] for d in top_dispatches.values())
    assert all(all(k not in r for k in ('plan_id','plan_sha256','step_id','task_id')) for r in top_receipts)
    assert all(any(origin.get("file_sha256")==ticket["sha256"] for origin in r["data_identities"]["experiment"].get("source_origins",[])) for r in top_receipts)
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]=="answered",answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    owner_product_observations=[]
    if case!="operation_only":
        values={c["basis_refs"][0]["result_path"][0]:c["value"] for c in claims}
        assert [r["id"] for r in values["records"]]==(["A","B"] if ascending else ["D","C","B","A"] if n==10 else ["D","C"])
        assert values["n"]==min(n,4) and values["observation"]=={"source_rows":4,"returned_rows":min(n,4)}
        if not columns:assert values["records"][0]["amount"]==(.123456789012345 if ascending else .423456789012345)
        assert "输入记录" in answer["body"] and "不预先舍入" in answer["body"]
        amounts={"A":.123456789012345,"B":.223456789012345,"C":.323456789012345,"D":.423456789012345}
        expected_ids=["A","B"] if ascending else ["D","C","B","A"] if n==10 else ["D","C"]
        expected_records=[dict({"id":identifier},**({"amount":amounts[identifier]} if "amount" in selected else {})) for identifier in expected_ids]
        assert values["records"]==expected_records and all(set(row)==set(selected) for row in values["records"])
        if case=="save":
            rank_claims=[c for c in claims if c["basis_refs"][0]["result_path"]==["records"]]
            assert rank_claims, "The original requested ranking must actually be accepted and displayed."
            available_products=[];rank_owners=[]
            with use_agent_context(loop.context):
                for actual_owner in top_receipts:
                    observation={"receipt_id":actual_owner["id"],"arguments":deepcopy(actual_owner["arguments"]),"returned":False}
                    owner_product_observations.append(observation)
                    try:actual_products,actual_gaps=read_products(loop.context.analysis_state,actual_owner)
                    except ValueError as exc:
                        observation.update(raised_type=type(exc).__name__,raised_code=getattr(exc,"code",None),raised_message=str(exc))
                        continue
                    observation.update(returned=True,products=deepcopy(actual_products),gaps=deepcopy(actual_gaps))
                    available_products.extend((actual_owner,product) for product in actual_products)
            expected_by_path={"records":expected_records,"observation":{"source_rows":4,"returned_rows":min(n,4)},"n":min(n,4)}
            selected_products=[c for c in claims if c["basis_refs"][0]["result_path"] in [["records"],["observation"],["n"]]]
            assert {c["basis_refs"][0]["result_path"][0] for c in selected_products}==set(expected_by_path)
            assert len({c["id"] for c in selected_products})==len(selected_products)
            for claim in selected_products:
                output=claim["basis_refs"][0]["result_path"][0]
                matching=[(actual_owner,product) for actual_owner,product in available_products if product["id"]==claim["id"]]
                assert len(matching)==1, "Every accepted product must identify one real currently verified native product."
                actual_owner,actual_product=matching[0]
                assert actual_product["value"]==claim["value"]==expected_by_path[output]
                assert actual_product["basis_refs"]==claim["basis_refs"] and claim["basis_refs"][0]["receipt_id"]==actual_owner["id"]
                assert actual_product["target"]["business_product"]==claim["target"]["business_product"]
                assert claim["target"]["business_product"]["parameters"]==dict(params,topn_output=output)
                assert actual_product["scope"]["dataset"]==claim["scope"]["dataset"]=="experiment" and actual_product["target"]["business_product"]["metrics"]==selected
                assert {k:v for k,v in actual_owner["arguments"].items() if k!="save_as"}=={k:v for k,v in args.items() if k!="save_as"}
                assert actual_owner["data_identities"]["experiment"]==req["business_context"]["source_data_identities"]["experiment"]
                assert top_dispatches[actual_owner["id"]]["input_data_identities"]["experiment"]==actual_owner["input_data_identities"]["experiment"]
                assert any(d["id"] in actual_owner["required_delivery_ids"] and d["requirement_id"]==req["id"] and d["scope"].get("parameters",{}).get("topn_output")==output for d in actual_owner["execution_deliveries"])
                if actual_owner["arguments"].get("save_as"):assert actual_owner["id"]==writes[0]["id"] and actual_owner["arguments"]["save_as"]=="ranked"
                else:assert actual_owner["id"]==reads[0]["id"]
                assert claim["id"] in set(req.get("claim_ids",[])+req.get("product_claim_ids",[]))
                traces=[t for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==claim["id"] and t.get("disposition")=="accepted"]
                assert traces
                for trace in traces:
                    rendered=span_text(answer, trace)
                    assert req["id"] in trace["requirement_ids"] and answer["body"][trace["start"]:trace["end"]]==rendered
                    if output=="records":
                        shown=table_rows(rendered)[0]
                        assert shown[0]==selected and len(shown)==len(expected_records)+1
                        for displayed,expected_row in zip(shown[1:],expected_records):
                            assert displayed[selected.index("id")]==expected_row["id"]
                            if "amount" in selected:assert Decimal(displayed[selected.index("amount")])==Decimal(str(expected_row["amount"]))
                        assert ("升序" if ascending else "降序") in rendered and "请求前 "+str(n)+" 条记录" in rendered
                    elif output=="observation":assert has_record(rendered,{"源表记录数":4,"实际返回记录数":min(n,4)})
                    else:assert has_number(rendered.split("\n\n",1)[0],"n",min(n,4))
                if output=="records":rank_owners.append(actual_owner)
            assert len(rank_owners)==len(rank_claims)
        else:
            rank_claims=[c for c in claims if c["basis_refs"][0]["result_path"]==["records"]]
            assert len(rank_claims)==1
            rank_claim=rank_claims[0];rank_owner=receipt_by_id[rank_claim["basis_refs"][0]["receipt_id"]]
            available_records=[]
            with use_agent_context(loop.context):
                for actual_owner in top_receipts:
                    observation={"receipt_id":actual_owner["id"],"arguments":deepcopy(actual_owner["arguments"]),"returned":False}
                    owner_product_observations.append(observation)
                    try:actual_products,actual_gaps=read_products(loop.context.analysis_state,actual_owner)
                    except ValueError as exc:
                        observation.update(raised_type=type(exc).__name__,raised_code=getattr(exc,"code",None),raised_message=str(exc))
                        continue
                    actual_records=[product for product in actual_products if product["basis_refs"][0]["result_path"]==["records"]]
                    observation.update(returned=True,records=deepcopy(actual_records),gaps=deepcopy(actual_gaps))
                    available_records.extend((actual_owner,product) for product in actual_records)
            selected_records=[(actual_owner,product) for actual_owner,product in available_records if product["id"]==rank_claim["id"]]
            assert len(selected_records)==1, "The selected ranking must be a real currently verified native product, not just a receipt ID."
            actual_owner,actual_rank=selected_records[0]
            assert actual_owner["id"]==rank_owner["id"] and actual_rank["value"]==rank_claim["value"]==expected_records
            assert actual_rank["basis_refs"]==rank_claim["basis_refs"]
            assert actual_rank["target"]["business_product"]==rank_claim["target"]["business_product"]
            assert actual_rank["scope"]["dataset"]==rank_claim["scope"]["dataset"]=="experiment"
            assert actual_rank["target"]["business_product"]["metrics"]==selected
            assert {k:v for k,v in actual_owner["arguments"].items() if k!="save_as"}=={k:v for k,v in args.items() if k!="save_as"}
            if actual_owner["arguments"].get("save_as"):
                assert case=="save" and actual_owner["id"]==writes[0]["id"] and actual_owner["arguments"]["save_as"]=="ranked"
            else:assert actual_owner["id"]==reads[0]["id"]
            assert rank_claim["id"] in set(req.get("claim_ids",[])+req.get("product_claim_ids",[]))
            assert req["id"] in next(t["requirement_ids"] for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==rank_claim["id"] and t.get("disposition")=="accepted")
            rank_trace=next(span_text(answer, t) for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==rank_claim["id"] and t.get("disposition")=="accepted")
            assert rank_trace in answer["body"] and rank_claim["target"]["business_product"]["parameters"]==dict(params,topn_output="records")
            shown=table_rows(rank_trace)[0]
            assert shown[0]==selected and len(shown)==len(expected_records)+1
            for displayed,expected_row in zip(shown[1:],expected_records):
                assert displayed[selected.index("id")]==expected_row["id"]
                if "amount" in selected:assert Decimal(displayed[selected.index("amount")])==Decimal(str(expected_row["amount"]))
            assert ("升序" if ascending else "降序") in rank_trace and "请求前 "+str(n)+" 条记录" in rank_trace
            observation_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["observation"])
            observation_trace=next(span_text(answer, t) for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==observation_claim["id"] and t.get("disposition")=="accepted")
            assert observation_trace in answer["body"] and has_record(observation_trace,{"源表记录数":4,"实际返回记录数":min(n,4)})
            number_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["n"])
            number_trace=next(span_text(answer, t) for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==number_claim["id"] and t.get("disposition")=="accepted")
            assert number_trace in answer["body"] and has_number(number_trace.split("\n\n",1)[0],"n",min(n,4))
            for claim in [rank_claim,observation_claim,number_claim]:
                owner=receipt_by_id[claim["basis_refs"][0]["receipt_id"]]
                assert claim["basis_refs"][0]["data_identities"]==owner["data_identities"]
                assert all(owner["arguments"].get(k)==v for k,v in {"name":"experiment","sort_by":"amount","n":n,"ascending":ascending,"columns":columns}.items())
    else:assert req["claim_ids"]==[]
    if case in {"save","operation_only"}:
        assert len(published_refs(answer,'effect'))==1 and "操作完成" in answer["body"]
        effect=next(e for e in answer["source_snapshot"]["effects"] if e["id"]==published_refs(answer,'effect')[0])
        assert effect["object"]["name"]=="ranked" and effect["object"]["identity"]["parent_version_ids"]==[effect["before"]["source_data_identities"]["experiment"]["version_id"]]
        write_receipt=writes[0]
        assert effect["receipt_id"]==write_receipt["id"] and write_receipt["arguments"]==args and effect["permission_scope"]=="current_task_dataset"
        assert effect["before"]["source_data_identities"]["experiment"]==write_receipt["data_identities"]["experiment"]
        effect_trace=next(span_text(answer, t) for t in answer["render_trace"] if t.get("kind")=="effect" and t.get("ref")==effect["id"] and t.get("disposition")=="accepted")
        assert effect_trace in answer["body"] and "ranked" in visible_text(effect_trace)
        if case=="save":assert all(owner["data_identities"]["experiment"]==effect["before"]["source_data_identities"]["experiment"] for owner in rank_owners)
        from data_agent.agent.context import use_agent_context
        context=manager.get(sid).context
        from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
        with use_agent_context(context):
            from tests.support.publication_inputs import read_original_frame
            actual=read_original_frame(manager.get(sid), "ranked")
            assert actual["amount"].tolist()==[.423456789012345,.323456789012345]
            child_records=[{"id":"D","amount":.423456789012345},{"id":"C","amount":.323456789012345}]
            assert actual.to_dict("records")==child_records and context.workspace._publication_persisted_identity_matches("ranked",effect["object"]["identity"])
            if case=="save":assert values["records"]==child_records
            with context.bind_workspace_scope(WorkspaceScopeSnapshot(phase="idle",session_id=sid,allowed_datasets=frozenset())):
                from data_agent.agent.publication.facts import load_receipt_result
                original_receipt,=[r for r in context.analysis_state.tool_receipts if r['tool_name']=='top_n']
                stored=load_receipt_result(session_id=sid,receipt_id=original_receipt['id'])[2]
                assert [r["amount"] for r in stored["records"]]==[.423456789012345,.323456789012345]
                assert context.workspace.get("ranked") is None
    else:assert published_refs(answer,'effect')==[]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    assert any(m.get("answer_ref")==saved["answer_ref"] and m["content"]==answer["body"] for m in refreshed["messages"])
    from data_agent.agent.context import use_agent_context
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown_file=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]
    assert markdown_file.is_file()
    markdown_bytes=markdown_file.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="top_n")
    dispatch, _ = verified_dispatch_original(manager.get(sid), receipt)
    assert dispatch['execution_authorization_ref']
    assert all(k not in receipt for k in ('plan_id','plan_sha256','step_id','task_id'))
    assert receipt['required_delivery_ids']==[d['id'] for d in receipt['execution_deliveries']]

    published_claim_owners=[{"claim_id":c["id"],"path":c["basis_refs"][0]["result_path"],"receipt_id":c["basis_refs"][0]["receipt_id"]} for c in claims]
    _s3_distribution_id_save("normal_topn_"+case,dict(case=case,raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,events=events,answer=answer,saved=saved,refreshed=refreshed,top_receipts=top_receipts,published_claim_owners=published_claim_owners,owner_product_observations=owner_product_observations,execution_calls=execution_calls,execution_threads=execution_threads,request_threads=request_threads,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_calls=auxiliary.calls,auxiliary_audit_requests=auxiliary.audit_requests,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))
