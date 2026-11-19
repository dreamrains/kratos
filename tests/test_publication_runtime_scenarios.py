"""App publication of sensitivity and model scenarios with their original inputs and limitations."""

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


@pytest.mark.parametrize("case",["eleven","numeric","reverse","zero_reverse"])
def test_normal_app_sensitivity_actual_upload_plan_visible_unknown_and_export(engine,case):
    import io,hashlib,pandas as pd
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from copy import deepcopy
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_receipt_result,load_execution_plan
    from data_agent.session.history import list_artifacts
    from tests.support.rendered_text import has_number,has_record,has_pair,visible_text,table_rows
    _,cfg=engine
    plan_originals=[]
    def inspect_receipt(actual_receipt):
        loop=manager.get(sid)
        with use_agent_context(loop.context):
            _,loaded,result,binding=load_receipt_result(session_id=sid,receipt_id=actual_receipt["id"])
            plan=load_execution_plan(loop.context,actual_receipt)
        assert loaded==actual_receipt and plan["id"]==actual_receipt["plan_id"] and plan["plan_sha256"]==actual_receipt["plan_sha256"]
        step=next(s for s in plan["method_plan"] if s["step_id"]==actual_receipt["step_id"])
        assert step["method"]==actual_receipt["tool_name"] and step["method_parameters"]==actual_receipt["arguments"]
        def execution_payload(document):
            payload=deepcopy(document)
            for key in ("id","created_at","review_status","plan_sha256","requirement_revision"):payload.pop(key,None)
            for actual_step in payload["method_plan"]:actual_step.pop("plan_id",None)
            return payload
        expected_payload=execution_payload(plan)
        expected_digest="sha256:"+hashlib.sha256(json.dumps(expected_payload,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()
        assert expected_digest==plan["plan_sha256"]==actual_receipt["plan_sha256"]
        matched=[];prefix="sessions/"+sid+"/"
        with use_agent_context(loop.context):artifacts=list_artifacts(sid)
        for artifact in artifacts:
            reference=str(artifact.get("path","")).replace("\\","/")
            if artifact.get("type")!="analysis_plan" or not reference.startswith(prefix+"analysis_flow/"):continue
            path=cfg.sessions_resolved/sid/reference[len(prefix):];raw_bytes=path.read_bytes();candidate=json.loads(raw_bytes)
            if candidate.get("id")!=actual_receipt["plan_id"] or candidate.get("plan_sha256")!=actual_receipt["plan_sha256"]:continue
            assert "sha256:"+hashlib.sha256(raw_bytes).hexdigest()==artifact["sha256"]
            actual_payload=execution_payload(candidate)
            assert actual_payload==expected_payload
            assert "sha256:"+hashlib.sha256(json.dumps(actual_payload,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()==candidate["plan_sha256"]==actual_receipt["plan_sha256"]
            matched.append(dict(artifact=artifact,path=str(path),bytes_hex=raw_bytes.hex(),raw_sha256=hashlib.sha256(raw_bytes).hexdigest(),plan=candidate))
        assert matched;plan_originals.extend(matched)
        detail=cfg.sessions_resolved/sid/actual_receipt["detail_ref"]["path"];detail_bytes=detail.read_bytes()
        assert "sha256:"+hashlib.sha256(detail_bytes).hexdigest()==actual_receipt["detail_ref"]["sha256"] and json.loads(detail_bytes)==result
        identity=actual_receipt["data_identities"]["experiment"]
        assert binding["data_identities"]["experiment"]==identity
        assert any(origin.get("file_sha256")==ticket["sha256"] and origin.get("session_id")==sid for origin in identity.get("source_origins",[]))
        return result,binding,plan,dict(path=str(detail),raw_sha256=hashlib.sha256(detail_bytes).hexdigest(),bytes_hex=detail_bytes.hex())
    def inspect_product(claim,path,expected,result_receipt):
        basis=claim["basis_refs"][0]
        assert basis["receipt_id"]==result_receipt["id"] and basis["result_path"]==[path] and basis["data_identities"]==result_receipt["data_identities"]
        assert claim["target"]["dataset"]=="experiment" and claim["target"]["parameters"]==result_receipt["arguments"]
        assert claim["value"]==expected and claim["id"] in set(req.get("claim_ids",[]))|set(req.get("product_claim_ids",[]))
        traces=[t for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==claim["id"] and t.get("disposition")=="accepted"]
        assert traces
        for trace in traces:
            text=trace["rendered_text"];assert answer["body"][trace["start"]:trace["end"]]==text and req["id"] in trace["requirement_ids"]
            if isinstance(expected,list):
                assert len(table_rows(text)[0])==len(expected)+1
                for row in expected:assert has_record(text,row)
            elif isinstance(expected,dict):
                for label,value in expected.items():
                    if value is None:assert has_pair(text,label,"未知")
                    elif type(value) in {float,int}:assert has_number(text,label,value)
            elif expected is None:assert "未知" in visible_text(text)
            else:assert has_number(text,path,expected)
        return dict(product_id=claim["id"],path=path,traces=traces)
    frame=pd.DataFrame({"group":["A","B"],"amount":[100.,200.]})
    args={"name":"experiment","mode":"sensitivity","metric":"amount","dimension":"group"}
    params={"simulation_dimension":"group"}
    reverse=case in {"reverse","zero_reverse"}
    if reverse:
        if case=="zero_reverse":frame["amount"]=[100.,-100.]
        args["target_value"]="100" if case=="zero_reverse" else "600"
        params.update(simulation_mode="sensitivity_reverse",simulation_target=float(args["target_value"]))
    else:
        if case=="eleven":frame=pd.DataFrame({"group":[str(i) for i in range(11)],"amount":[100.]*11})
        if case=="numeric":frame["group"]=[1,2];args["dim_value"]="1";params["simulation_dimension_value"]="1"
        args["change_pct"]=10;params.update(simulation_mode="sensitivity",simulation_change_pct=10)
    outputs=["baseline_total" if reverse else "baseline","breakdown"]
    specs=[{"kind":"scenario","scope":{"datasets":["experiment"],"metrics":["amount"],"parameters":dict(params,simulation_output=output)}} for output in outputs]
    content="处理上传数据，将其命名为experiment；按指定敏感性算术情景保留基线与全部分组，不能反推的结果显示未知。"
    model=_NativeProductModel(content,"experiment","what_if_simulation",args,specs,expected_result_available=case!='zero_reverse')
    auxiliary=_NativeProductModel(content,"experiment","what_if_simulation",deepcopy(args),deepcopy(specs),expected_result_available=case!='zero_reverse')
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app = app_with_manager(manager)
    sid="s3_sensitivity_"+case
    data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=upload_csv(http, data, "experiment.csv")
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        _s3_distribution_id_save("simulation_sensitivity_"+case+"_http",dict(args=args,raw_hex=data.hex(),ticket=ticket,events=events,response_status=response.status_code,session_dir=str(cfg.sessions_resolved/sid)))
        ends=[json.loads(b.split("\ndata: ",1)[1]) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event: turn_end")]
        assert len(ends)==1 and ends[0]["status"]=="completed"
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if case=="zero_reverse" else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0]
    claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    rows=next(c["value"] for c in claims if c["basis_refs"][0]["result_path"]==["breakdown"])
    assert len(rows)==len(frame)
    if case=="zero_reverse":assert all(r["required_change"] is None for r in rows) and "未知" in answer["body"]
    elif reverse:assert sum(r["required_change"] for r in rows)==pytest.approx(300)
    elif case=="numeric":assert sum(r["change"] for r in rows)==pytest.approx(10)
    else:assert sum(r["change"] for r in rows)==pytest.approx(110)
    assert [name for name in model.calls if name!="tool_search"]==["start_analysis","what_if_simulation"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    with use_agent_context(manager.get(sid).context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")

    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="what_if_simulation")
    raw,binding,plan,detail=inspect_receipt(receipt)
    _s3_distribution_id_save("simulation_sensitivity_"+case+"_raw",dict(receipt=receipt,raw=raw,binding=binding,plan_originals=plan_originals,detail=detail,answer=answer,saved=saved,refreshed=refreshed))
    assert receipt["arguments"]==args and raw["scenario_parameters"]==params and raw["claim_ceiling"]=="arithmetic_scenario"
    source=pd.read_csv(io.BytesIO(data));basis={str(row.group):float(row.amount) for row in source.itertuples(index=False)}
    assert raw["basis_by_dimension"]==basis
    if case=="eleven":assert len(basis)==11 and set(basis)=={str(i) for i in range(11)}
    if case=="numeric":assert basis=={"1":100.,"2":200.} and args["dim_value"]=="1"
    total=sum(basis.values());expected_rows=[]
    if reverse:
        target=float(args["target_value"]);gap=target-total;unknown=total==0 and gap!=0
        for group,value in basis.items():
            change=None if unknown else gap*value/total
            expected_rows.append(dict(dimension_value=group,current=value,required_change=change,required_pct=None if change is None else change/value*100))
        assert raw["baseline_total"]==total and raw["target"]==target and raw["gap"]==gap
        assert raw["required_total_pct"]==(None if unknown else gap/total*100) and raw["status"]==("limited" if unknown else "arithmetic_complete")
    else:
        for group,value in basis.items():
            projected=value*(1+args["change_pct"]/100) if not args.get("dim_value") or group==args["dim_value"] else value
            expected_rows.append(dict(dimension_value=group,baseline=value,projected=projected,change=projected-value))
        projected=sum(row["projected"] for row in expected_rows);impact=projected-total
        assert raw["baseline"]["total"]==pytest.approx(total) and raw["projected"]["total"]==pytest.approx(projected)
        assert raw["impact"]["absolute"]==pytest.approx(impact) and raw["impact"]["relative_pct"]==pytest.approx(impact/total*100)
    assert len(raw["breakdown"])==len(expected_rows)
    actual_rows={row["dimension_value"]:row for row in raw["breakdown"]};assert set(actual_rows)==set(basis)
    for expected in expected_rows:
        actual=actual_rows[expected["dimension_value"]]
        assert set(actual)==set(expected)
        for key,value in expected.items():
            assert actual[key]==(pytest.approx(value) if type(value) in {int,float} else value)
    visible_products=[]
    for path in (["baseline_total","target","gap","required_total_pct","breakdown"] if reverse else ["baseline","projected","impact","breakdown"]):
        product=next(c for c in claims if c["basis_refs"][0]["result_path"]==[path])
        visible_products.append(inspect_product(product,path,raw[path],receipt))
    if case=="zero_reverse":
        assert req["gap"] is None and raw["required_total_pct"] is None
        products_by_path={c["basis_refs"][0]["result_path"][0]:c for c in claims}
        assert all(products_by_path[path]["target"]["completion_gap"]["status"]=="evidence_insufficient" for path in ("breakdown","required_total_pct"))
        assert all(not products_by_path[path]["target"].get("completion_gap") for path in ("baseline_total","target","gap"))
        coverage=[trace for trace in answer["render_trace"] if trace["kind"]=="request" and req["id"] in trace["requirement_ids"]]
        assert len(coverage)==1 and coverage[0]["disposition"]=="reject"
        assert [(check["kind"],check["outcome"],check["support_refs"]) for check in coverage[0]["obligation_checks"]]==[("result","missing",[])]
    else:assert req["gap"] is None
    assert response.status_code==200 and not any(e=="error" for e,d in events)
    assert model is not auxiliary and manager.get(sid).client is model and manager.get(sid).auxiliary_llm_client is auxiliary
    assert answer["audit_status"]=="reviewed" and len(auxiliary.audit_requests)==1 and not model.audit_requests
    assert any(m.get("answer_ref")==saved["answer_ref"] and m.get("content")==answer["body"] for m in refreshed["messages"])
    answer_bytes=(cfg.sessions_resolved/sid/saved["answer_ref"]["path"]).read_bytes()
    assert "sha256:"+hashlib.sha256(answer_bytes).hexdigest()==saved["answer_ref"]["sha256"] and json.loads(answer_bytes)==answer
    assert "sha256:"+hashlib.sha256(answer["body"].encode("utf-8")).hexdigest()==answer["content_sha256"]==saved["answer_sha256"]
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1];assert markdown.is_file()
    markdown_bytes=markdown.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    _s3_distribution_id_save("simulation_sensitivity_"+case+"_complete",dict(args=args,raw_hex=data.hex(),ticket=ticket,events=events,receipt=receipt,raw=raw,binding=binding,plan_originals=plan_originals,detail=detail,independent_basis=basis,expected_rows=expected_rows,visible_products=visible_products,answer=answer,saved=saved,refreshed=refreshed,md=exported,markdown_path=str(markdown),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_audit_requests=auxiliary.audit_requests,provider_calls=0,session_dir=str(cfg.sessions_resolved/sid)))


def test_normal_app_model_scenario_reuses_actual_trained_model_and_persists(engine):
    import io,hashlib
    import pandas as pd
    from tests.support.native_method_cases import _ml_frame
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from copy import deepcopy
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_receipt_result,load_execution_plan
    from data_agent.session.history import list_artifacts
    from tests.support.rendered_text import has_number,has_record,has_pair,visible_text,table_rows
    import numpy as np
    from functools import wraps
    from sklearn.ensemble import RandomForestRegressor
    from data_agent.tools import ml
    from data_agent.tools.registry import registry
    from data_agent.agent.context import get_current_context
    _,cfg=engine
    plan_originals=[]
    def inspect_receipt(actual_receipt):
        loop=manager.get(sid)
        with use_agent_context(loop.context):
            _,loaded,result,binding=load_receipt_result(session_id=sid,receipt_id=actual_receipt["id"])
            plan=load_execution_plan(loop.context,actual_receipt)
        assert loaded==actual_receipt and plan["id"]==actual_receipt["plan_id"] and plan["plan_sha256"]==actual_receipt["plan_sha256"]
        step=next(s for s in plan["method_plan"] if s["step_id"]==actual_receipt["step_id"])
        assert step["method"]==actual_receipt["tool_name"] and step["method_parameters"]==actual_receipt["arguments"]
        def execution_payload(document):
            payload=deepcopy(document)
            for key in ("id","created_at","review_status","plan_sha256","requirement_revision"):payload.pop(key,None)
            for actual_step in payload["method_plan"]:actual_step.pop("plan_id",None)
            return payload
        expected_payload=execution_payload(plan)
        expected_digest="sha256:"+hashlib.sha256(json.dumps(expected_payload,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()
        assert expected_digest==plan["plan_sha256"]==actual_receipt["plan_sha256"]
        matched=[];prefix="sessions/"+sid+"/"
        with use_agent_context(loop.context):artifacts=list_artifacts(sid)
        for artifact in artifacts:
            reference=str(artifact.get("path","")).replace("\\","/")
            if artifact.get("type")!="analysis_plan" or not reference.startswith(prefix+"analysis_flow/"):continue
            path=cfg.sessions_resolved/sid/reference[len(prefix):];raw_bytes=path.read_bytes();candidate=json.loads(raw_bytes)
            if candidate.get("id")!=actual_receipt["plan_id"] or candidate.get("plan_sha256")!=actual_receipt["plan_sha256"]:continue
            assert "sha256:"+hashlib.sha256(raw_bytes).hexdigest()==artifact["sha256"]
            actual_payload=execution_payload(candidate)
            assert actual_payload==expected_payload
            assert "sha256:"+hashlib.sha256(json.dumps(actual_payload,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()==candidate["plan_sha256"]==actual_receipt["plan_sha256"]
            matched.append(dict(artifact=artifact,path=str(path),bytes_hex=raw_bytes.hex(),raw_sha256=hashlib.sha256(raw_bytes).hexdigest(),plan=candidate))
        assert matched;plan_originals.extend(matched)
        detail=cfg.sessions_resolved/sid/actual_receipt["detail_ref"]["path"];detail_bytes=detail.read_bytes()
        assert "sha256:"+hashlib.sha256(detail_bytes).hexdigest()==actual_receipt["detail_ref"]["sha256"] and json.loads(detail_bytes)==result
        identity=actual_receipt["data_identities"]["experiment"]
        assert binding["data_identities"]["experiment"]==identity
        assert any(origin.get("file_sha256")==ticket["sha256"] and origin.get("session_id")==sid for origin in identity.get("source_origins",[]))
        return result,binding,plan,dict(path=str(detail),raw_sha256=hashlib.sha256(detail_bytes).hexdigest(),bytes_hex=detail_bytes.hex())
    def inspect_product(claim,path,expected,result_receipt):
        basis=claim["basis_refs"][0]
        assert basis["receipt_id"]==result_receipt["id"] and basis["result_path"]==[path] and basis["data_identities"]==result_receipt["data_identities"]
        assert claim["target"]["dataset"]=="experiment" and claim["target"]["parameters"]==result_receipt["arguments"]
        assert claim["value"]==expected and claim["id"] in set(req.get("claim_ids",[]))|set(req.get("product_claim_ids",[]))
        traces=[t for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==claim["id"] and t.get("disposition")=="accepted"]
        assert traces
        for trace in traces:
            text=trace["rendered_text"];assert answer["body"][trace["start"]:trace["end"]]==text and req["id"] in trace["requirement_ids"]
            if isinstance(expected,list):
                assert len(table_rows(text)[0])==len(expected)+1
                for row in expected:assert has_record(text,row)
            elif isinstance(expected,dict):
                for label,value in expected.items():
                    if value is None:assert has_pair(text,label,"未知")
                    elif type(value) in {float,int}:assert has_number(text,label,value)
            elif expected is None:assert "未知" in visible_text(text)
            else:assert has_number(text,path,expected)
        return dict(product_id=claim["id"],path=path,traces=traces)
    content="处理上传数据，将其命名为experiment；先训练当前回归模型，再给x加10%的模型情景均值和差值，不作因果推断。"
    specs=[{"kind":"scenario","scope":{"datasets":["experiment"],"metrics":["target"],"parameters":{"simulation_mode":"predict","simulation_feature_changes":{"x":10},"simulation_output":output}}} for output in ("baseline","projected","impact")]
    train=("regression_analysis",{"name":"experiment","target_col":"target","features":"x,z","method":"rf"})
    model=_NativeProductModel(content,"experiment","what_if_simulation",{"name":"experiment","mode":"predict","target_col":"target","feature_changes":"{\"x\":10}"},specs,preparatory_calls=[train])
    auxiliary=_NativeProductModel(content,"experiment","what_if_simulation",{"name":"experiment","mode":"predict","target_col":"target","feature_changes":"{\"x\":10}"},deepcopy(specs),preparatory_calls=deepcopy([train]))
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app = app_with_manager(manager)
    sid="s3_model_scenario"
    data=_ml_frame(False).to_csv(index=False).encode("utf-8")
    predict_calls=[];observed_models={};original_predict=RandomForestRegressor.predict
    original_train=registry.get("regression_analysis").func;original_scenario=registry.get("what_if_simulation").func;original_c15_owner=ml._classification_training_origin
    @wraps(original_predict)
    def observe_predict(self,*args,**kwargs):
        returned=original_predict(self,*args,**kwargs);context=get_current_context();x=args[0] if args else kwargs["X"]
        observed_models[id(self)]=self
        predict_calls.append(dict(model_id=id(self),model_type=type(self).__name__,parameters=deepcopy(self.get_params(deep=False)),session_id=context.session_id if context is not None else None,input=np.asarray(x).tolist(),predictions=np.asarray(returned).tolist()))
        return returned
    with pytest.MonkeyPatch.context() as spy:
        spy.setattr(RandomForestRegressor,"predict",observe_predict)
        with app.test_client() as http:
            ticket=upload_csv(http, data, "experiment.csv")
            assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
            response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
            events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
            _s3_distribution_id_save("simulation_model_http",dict(raw_hex=data.hex(),ticket=ticket,events=events,predict_calls=predict_calls,response_status=response.status_code,session_dir=str(cfg.sessions_resolved/sid)))
            ends=[json.loads(b.split("\ndata: ",1)[1]) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event: turn_end")]
            assert len(ends)==1 and ends[0]["status"]=="completed"
            refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"] and answer["requirement_outcomes"][0]["status"]=="answered",answer
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_receipt_result
    with use_agent_context(manager.get(sid).context):
        receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="what_if_simulation")
        _,_,raw,_=load_receipt_result(session_id=sid,receipt_id=receipt["id"])
    n=raw["effective_rows"];pred=raw["scenario_predictions"]
    assert raw["baseline"]==round(sum(pred["baseline"])/n,4) and raw["projected"]==round(sum(pred["projected"])/n,4)
    assert raw["model_identity"]["kind"]=="regression" and raw["model_reused"] is True
    assert [name for name in model.calls if name!="tool_search"]==["start_analysis","regression_analysis","what_if_simulation"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    with use_agent_context(manager.get(sid).context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")

    loop=manager.get(sid);trained=next(r for r in loop.context.analysis_state.tool_receipts if r["tool_name"]=="regression_analysis")
    training,training_binding,training_plan,training_detail=inspect_receipt(trained)
    actual,scenario_binding,scenario_plan,scenario_detail=inspect_receipt(receipt);assert actual==raw
    _s3_distribution_id_save("simulation_model_raw",dict(training_receipt=trained,training=training,training_binding=training_binding,training_plan=training_plan,receipt=receipt,raw=raw,binding=scenario_binding,plan=scenario_plan,plan_originals=plan_originals,predict_calls=predict_calls,answer=answer,saved=saved,refreshed=refreshed))
    assert trained["arguments"]==train[1] and receipt["arguments"]=={"name":"experiment","mode":"predict","target_col":"target","feature_changes":"{\"x\":10}"}
    source=pd.read_csv(io.BytesIO(data));assert len(source)==40 and source.columns.tolist()==["x","z","target"]
    X=source[["x","z"]].to_numpy(dtype=float);changed=X.copy();changed[:,0]=changed[:,0]*1.1
    assert len(predict_calls)==3 and all(record["session_id"]==sid for record in predict_calls)
    holdout=[record for record in predict_calls if len(record["input"])==8];base=[record for record in predict_calls if record["input"]==X.tolist()];projected=[record for record in predict_calls if record["input"]==changed.tolist()]
    assert len(holdout)==len(base)==len(projected)==1 and len({record["model_id"] for record in predict_calls})==1
    actual_model=observed_models[base[0]["model_id"]];assert type(actual_model) is RandomForestRegressor
    assert actual_model.get_params(deep=False)["n_estimators"]==100 and actual_model.get_params(deep=False)["random_state"]==42
    with use_agent_context(loop.context):key=ml._model_key("experiment","regression","target")
    assert ml._trained_models[key] is actual_model
    metadata=ml._trained_model_metadata[key]
    assert metadata["kind"]=="regression" and metadata["target_col"]=="target" and metadata["feature_cols"]==["x","z"]
    with use_agent_context(loop.context):assert loop.context.workspace.get_data_identity("experiment")==metadata["data_identity"]==trained["data_identities"]["experiment"]==receipt["data_identities"]["experiment"]
    assert raw["model_identity"]=={key:metadata.get(key) for key in ("model_key","kind","target_col","feature_cols","data_identity")}
    assert raw["model_reused"] is True and raw["model_type"]=="RandomForestRegressor" and raw["feature_changes"]=={"x":10}
    assert raw["source_rows"]==raw["effective_rows"]==40 and raw["excluded_missing_rows"]==0
    assert training["evaluation"]["y_pred"]==holdout[0]["predictions"] and training["train_size"]==32 and training["test_size"]==8
    permutation=np.random.RandomState(42).permutation(40);assert holdout[0]["input"]==X[permutation[:8]].tolist()
    assert training["evaluation"]["y_true"]==source["target"].to_numpy(dtype=float)[permutation[:8]].tolist()
    assert raw["scenario_predictions"]=={"baseline":base[0]["predictions"],"projected":projected[0]["predictions"]}
    baseline_mean=sum(base[0]["predictions"])/40;projected_mean=sum(projected[0]["predictions"])/40;impact=projected_mean-baseline_mean
    expected={"baseline":round(baseline_mean,4),"projected":round(projected_mean,4),"impact":{"absolute":round(impact,4),"relative_pct":round(impact/abs(baseline_mean)*100,2) if baseline_mean else None}}
    assert all(raw[path]==value for path,value in expected.items()) and raw["claim_ceiling"]=="model_scenario"
    req=answer["source_snapshot"]["requirements"][0];assert req["gap"] is None
    claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,"claim")];visible_products=[]
    for path,value in expected.items():
        product=next(c for c in claims if c["basis_refs"][0]["result_path"]==[path]);visible_products.append(inspect_product(product,path,value,receipt))
        for trace in visible_products[-1]["traces"]:assert all(limit in visible_text(trace["rendered_text"]) for limit in raw["limitations"])
    assert registry.get("regression_analysis").func is original_train and registry.get("what_if_simulation").func is original_scenario and ml._classification_training_origin is original_c15_owner
    assert response.status_code==200 and not any(e=="error" for e,d in events)
    assert model is not auxiliary and manager.get(sid).client is model and manager.get(sid).auxiliary_llm_client is auxiliary
    assert answer["audit_status"]=="reviewed" and len(auxiliary.audit_requests)==1 and not model.audit_requests
    assert any(m.get("answer_ref")==saved["answer_ref"] and m.get("content")==answer["body"] for m in refreshed["messages"])
    answer_bytes=(cfg.sessions_resolved/sid/saved["answer_ref"]["path"]).read_bytes()
    assert "sha256:"+hashlib.sha256(answer_bytes).hexdigest()==saved["answer_ref"]["sha256"] and json.loads(answer_bytes)==answer
    assert "sha256:"+hashlib.sha256(answer["body"].encode("utf-8")).hexdigest()==answer["content_sha256"]==saved["answer_sha256"]
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1];assert markdown.is_file()
    markdown_bytes=markdown.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    _s3_distribution_id_save("simulation_model_complete",dict(raw_hex=data.hex(),ticket=ticket,events=events,predict_calls=predict_calls,training_receipt=trained,training=training,training_binding=training_binding,training_plan=training_plan,training_detail=training_detail,receipt=receipt,raw=raw,binding=scenario_binding,plan=scenario_plan,detail=scenario_detail,plan_originals=plan_originals,model_metadata={key:deepcopy(value) for key,value in metadata.items() if not key.startswith("_")},expected=expected,baseline_mean_unrounded=baseline_mean,projected_mean_unrounded=projected_mean,impact_unrounded=impact,visible_products=visible_products,answer=answer,saved=saved,refreshed=refreshed,md=exported,markdown_path=str(markdown),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_audit_requests=auxiliary.audit_requests,original_c15_owner_preserved=ml._classification_training_origin is original_c15_owner,provider_calls=0,session_dir=str(cfg.sessions_resolved/sid)))
