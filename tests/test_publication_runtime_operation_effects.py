"""App publication of file, skill, allocation, and data transformation effects."""

import json
import pytest

from tests.support.publication_runtime import (
    _NativeProductModel,
    app_with_manager,
    published_refs,
    upload_csv,
)
from tests.support.review_observation import observe_review
from tests.test_trusted_publication_runtime import _s3_distribution_id_save
from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize("case",["features","clean","conversion","derive_field","write","edit","load_skill","unload_skill","enable_skill","disable_skill","delete_skill","optimize_good","optimize_not_found","transform_filter","transform_select","transform_rename","transform_sort","transform_group","transform_resample","transform_melt","transform_pivot"])
def test_normal_app_operation_or_allocation_actual_plan_sse_save_refresh_export(engine,case,tmp_path,monkeypatch):
    import io,hashlib
    import pandas as pd
    from tests.support.native_publication_cases import _operation_spec
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;dataset="" if case in {"write","edit","load_skill","unload_skill","enable_skill","disable_skill","delete_skill"} else "experiment"
    if case.endswith("skill"):
        from data_agent.skills.loader import SkillLoader
        import data_agent.tools.skill_tools as skill_tools
        file=tmp_path/"isolated_skills/fixture/SKILL.md";file.parent.mkdir(parents=True)
        file.write_text("---\nname: fixture\nenabled: true\n---\nfixture instructions",encoding="utf-8")
        loader=SkillLoader(file.parent.parent);loader.discover();monkeypatch.setattr(skill_tools,"_loader",lambda:loader)
        if case in {"unload_skill","disable_skill","delete_skill"}:loader.load("fixture")
        if case=="enable_skill":loader.set_enabled("fixture",False)
    calls={"features":("derive_features",{"name":dataset,"feature_type":"lag_features","columns":"amount","save_as":"features"}),
        "clean":("clean_data",{"name":dataset,"deduplicate":True}),
        "conversion":("apply_type_conversion",{"name":dataset,"column":"amount","target_type":"numeric"}),
        "derive_field":("derive_field",{"name":dataset,"field_name":"double","expression":"amount * 2"}),
        "write":("write_file",{"path":"result.txt","content":"中文操作结果\n"}),
        "edit":("edit_file",{"path":"output/result.txt","old_text":"before","new_text":"after"}),
        "transform_filter":("transform_data",{"name":dataset,"operation":"filter","condition":"amount > 0"}),
        "transform_select":("transform_data",{"name":dataset,"operation":"select","columns":["amount"]}),
        "transform_rename":("transform_data",{"name":dataset,"operation":"rename","rename_mapping":{"amount":"value"}}),
        "transform_sort":("transform_data",{"name":dataset,"operation":"sort","sort_by":["group"],"ascending":False}),
        "transform_group":("transform_data",{"name":dataset,"operation":"group_aggregate","group_by":["group"],"aggregations":[{"column":"amount","functions":["sum"]}]}),
        "transform_resample":("transform_data",{"name":dataset,"operation":"resample","date_col":"day","freq":"W","resample_agg":{"amount":"sum"}}),
        "transform_melt":("transform_data",{"name":dataset,"operation":"pivot","melt_id_vars":["group"],"melt_value_vars":["amount"]}),
        "transform_pivot":("transform_data",{"name":dataset,"operation":"pivot","pivot_index":"group","pivot_columns":"day","pivot_values":"amount"})}
    if case.endswith("skill"):calls[case]=(case,{"name":"fixture"})
    if case.startswith("optimize"):
        tool="what_if_simulation";constraints='{"A":{"max":5}}' if case=="optimize_not_found" else '{}'
        args={"name":dataset,"mode":"optimize","target_metric":"amount","dimension":"group","goal_pct":100 if case=="optimize_not_found" else 10,"constraints":constraints}
        specs=[{"kind":"scenario","scope":{"datasets":[dataset],"metrics":["amount"],"parameters":{"simulation_mode":"optimize","goal_pct":args["goal_pct"],"allocation_constraints":json.loads(constraints)}}}]
    else:
        tool,args=calls[case];specs=[_operation_spec(tool,args,[dataset] if dataset else [])]
    content=("处理上传数据，将其命名为"+dataset+"；" if dataset else "")+"只完成指定操作或约束分配候选，不增加统计解释。"
    class AllocationReviewModel(_NativeProductModel):
        def observe_host_review(self, review):
            super().observe_host_review(review)
            part,=[p for p in review['parts'] if p.get('request_root')]
            if not case.startswith("optimize"):
                return
            assert part["text"] == content
            candidates = [c for c in review["claims"] if c.get("target", {}).get("tool") == "what_if_simulation"
                and c["target"].get("business_product", {}).get("kind") == "scenario"]
            assert len(candidates) == 1
            candidate = candidates[0]
            assert candidate["target"]["dataset"] == "experiment" and candidate["target"]["parameters"] == args
            assert candidate["target"]["business_product"]["parameters"] == {
                "simulation_mode": "optimize", "goal_pct": 100 if case == "optimize_not_found" else 10,
                "allocation_constraints": {"A": {"max": 5}} if case == "optimize_not_found" else {}}
            if case == "optimize_not_found":
                assert candidate["value"] is None
                assert candidate["target"]["completion_gap"]["status"] == "evidence_insufficient"
                assert "不证明数学不可行" in candidate["target"]["completion_gap"]["reason"]
            else:
                assert not candidate["target"].get("completion_gap")
                assert sum(row["required_change"] for row in candidate["value"]) == pytest.approx(20)

        def review_live(self,view):
            response=super().review_live(view)
            if case=='optimize_not_found':
                doc=json.loads(response.text)
                for row in doc['decisions'].values():row['reason']='本次约束分配未得到可核候选；缺少所请求结果，不证明数学不可行。'
                response.text=json.dumps(doc,ensure_ascii=False)
            return response

    model=AllocationReviewModel(content,dataset,tool,args,specs,
        expected_result_available=(case != "optimize_not_found") if case.startswith("optimize") else None)
    if case.startswith("optimize"):
        from copy import deepcopy
        auxiliary=AllocationReviewModel(content,dataset,tool,deepcopy(args),deepcopy(specs),expected_result_available=case!="optimize_not_found")
        manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    else:
        manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app = app_with_manager(manager)
    sid="s3_effect_app_"+case
    if case=="edit":
        file=cfg.sessions_resolved/sid/"output/result.txt";file.parent.mkdir(parents=True);file.write_text("before",encoding="utf-8")
    data=pd.DataFrame({"group":["A","B"],"amount":[100.,100.],"day":["2026-10-01","2026-10-02"]}).to_csv(index=False).encode("utf-8")
    with app.test_client() as http, observe_review(auxiliary if case.startswith("optimize") else model):
        uploads=[]
        if dataset:
            ticket=upload_csv(http, data, "experiment.csv")
            assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket;uploads=[ticket]
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":uploads})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if case=="optimize_not_found" else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0]
    if case.startswith("optimize"):
        c=next(c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim'))
        assert not auxiliary.review_failures, auxiliary.review_failures
        assert answer["audit_status"] == "reviewed" and len(auxiliary.audit_requests) == 1
        if case=="optimize_not_found":
            assert c["value"] is None and c["target"]["completion_gap"]["status"] == "evidence_insufficient"
            assert "不证明数学不可行" in answer["body"]
            coverage = [t for t in answer["render_trace"] if t["kind"] == "request"]
            assert len(coverage) == 1 and coverage[0]["disposition"] == "reject"
            missing=coverage[0]['obligation_checks']
            assert missing and all(c['outcome']=='missing' and c['support_refs']==[] for c in missing)
            cursor=0
            for check in sorted(missing,key=lambda c:c['source']['start']):
                assert check['source']['start']==cursor
                cursor=check['source']['end']
            assert cursor==len(content)  # No part of the original allocation request is silently dropped.
        else:assert sum(r["required_change"] for r in c["value"])==pytest.approx(20)
    else:
        assert published_refs(answer,'effect') and not req["claim_ids"]
        effect=next(e for e in answer["source_snapshot"]["effects"] if e["id"]==published_refs(answer,'effect')[0])
        assert effect["action"]==tool and effect["session_id"]==sid and "操作完成" in answer["body"]
        if case=="write":assert (cfg.sessions_resolved/sid/"output/result.txt").read_text(encoding="utf-8")==args["content"]
        elif case=="edit":assert (cfg.sessions_resolved/sid/"output/result.txt").read_text(encoding="utf-8")=="after"
        elif case.endswith("skill"):
            assert effect["object"]["kind"]=="skill" and not effect["data_identities"]
        else:assert effect["object"]["identity"]["parent_version_ids"]==[effect["before"]["source_data_identities"][dataset]["version_id"]]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    if case.startswith("optimize"):
        from data_agent.agent.context import use_agent_context
        with use_agent_context(manager.get(sid).context):exported=export_assistant_reply(sid,answer["body"],"md")
    else:
        exported=export_assistant_reply(sid,answer["body"],"md")
        assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]==tool)
    if case == "optimize_not_found":
        # The observer checks the original result bytes; the reviewer above gets only its public request.
        original = (cfg.sessions_resolved / sid / receipt["detail_ref"]["path"]).read_bytes()
        assert "sha256:" + hashlib.sha256(original).hexdigest() == receipt["detail_ref"]["sha256"]
        result = json.loads(original)
        assert result["status"] == "candidate_not_found"
        assert result["baseline"] == 200 and result["target"] == 400 and result["gap"] == 200
        assert result["projected"] is None and result["actual_pct"] is None and result["breakdown"] == []
        assert result["constraints"] == {"A": {"max": 5}} and result["default_bounds"] == {"min": -100, "max": 100}
    from data_agent.agent.operation_contracts import direct_operation
    assert receipt['required_delivery_ids']==[d['id'] for d in receipt['execution_deliveries']]
    assert receipt['required_delivery_ids'] and receipt['request_requirement_id'] in receipt['requirement_ids']
    if direct_operation(tool,args):
        assert not receipt['plan_id'] and not receipt['step_id'] and receipt['operation_binding']['session_id']==sid
    else:
        assert receipt['plan_id'] and receipt['step_id'].startswith('step_')

    if case.startswith("optimize"):
        from copy import deepcopy
        from data_agent.agent.context import use_agent_context
        from data_agent.agent.publication.facts import load_receipt_result,load_execution_plan
        from data_agent.session.history import list_artifacts
        from tests.support.rendered_text import has_number,has_record,has_pair,visible_text,table_rows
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
        raw,binding,plan,detail=inspect_receipt(receipt)
        _s3_distribution_id_save("simulation_allocation_"+case+"_raw",dict(args=args,raw_hex=data.hex(),ticket=ticket,events=events,receipt=receipt,raw=raw,binding=binding,plan=plan,detail=detail,plan_originals=plan_originals,answer=answer,saved=saved,refreshed=refreshed))
        assert receipt["arguments"]==args and raw["method"]=="share_allocation_sequential_clipping"
        source=pd.read_csv(io.BytesIO(data));assert source["group"].tolist()==["A","B"] and source["amount"].tolist()==[100.,100.]
        assert raw["basis_by_dimension"]=={"A":100.,"B":100.} and raw["baseline"]==200 and raw["default_bounds"]=={"min":-100,"max":100}
        assert raw["goal_pct"]==args["goal_pct"] and raw["constraints"]==json.loads(args["constraints"])
        assert raw["target"]==pytest.approx(200*(1+args["goal_pct"]/100)) and raw["gap"]==pytest.approx(raw["target"]-200)
        if case=="optimize_good":
            assert raw["status"]=="candidate_verified" and raw["projected"]==pytest.approx(220) and raw["actual_pct"]==pytest.approx(10)
            assert raw["verification"]=={"all_bounds_satisfied":True,"target_satisfied":True}
            expected_rows=[dict(dimension_value=group,current=100.,required_change=10.,required_pct=10.,min_pct=-100,max_pct=100,constrained=False) for group in ["A","B"]]
            assert len(raw["breakdown"])==2 and {r["dimension_value"] for r in raw["breakdown"]}=={"A","B"}
            for actual in raw["breakdown"]:
                expected=next(r for r in expected_rows if r["dimension_value"]==actual["dimension_value"])
                for key,value in expected.items():assert actual[key]==(pytest.approx(value) if type(value) in {int,float} else value)
            visible_product=inspect_product(c,"breakdown",raw["breakdown"],receipt)
        else:
            assert raw["status"]=="candidate_not_found" and raw["projected"] is None and raw["actual_pct"] is None and raw["breakdown"]==[]
            assert c["value"] is None and c["target"]["completion_gap"]["status"]=="evidence_insufficient"
            assert c["basis_refs"][0]["receipt_id"]==receipt["id"] and c["basis_refs"][0]["data_identities"]==receipt["data_identities"]
            traces=[t for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==c["id"] and t.get("disposition")=="accepted"];assert traces
            for trace in traces:assert answer["body"][trace["start"]:trace["end"]]==trace["rendered_text"] and req["id"] in trace["requirement_ids"] and "未知" in visible_text(trace["rendered_text"])
            visible_product=dict(product_id=c["id"],traces=traces)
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
        _s3_distribution_id_save("simulation_allocation_"+case+"_complete",dict(args=args,raw_hex=data.hex(),ticket=ticket,events=events,receipt=receipt,raw=raw,binding=binding,plan=plan,detail=detail,plan_originals=plan_originals,visible_product=visible_product,answer=answer,saved=saved,refreshed=refreshed,md=exported,markdown_path=str(markdown),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_audit_requests=auxiliary.audit_requests,provider_calls=0,session_dir=str(cfg.sessions_resolved/sid)))


def test_normal_app_skill_session_loading_global_admin_and_visible_effects(engine,tmp_path,monkeypatch):
    import data_agent.agent.loop as module
    import data_agent.config_resolver as resolver
    from data_agent.skills.loader import SkillLoader
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.support.native_publication_cases import _operation_spec
    file=tmp_path/"session_skills/fixture/SKILL.md";file.parent.mkdir(parents=True)
    file.write_text("---\nname: fixture\nenabled: true\n---\nPRIVATE_SESSION_INSTRUCTION",encoding="utf-8")
    owner=SkillLoader(file.parent.parent);owner.discover();monkeypatch.setattr(module,"_skill_loader",owner)
    monkeypatch.setattr(resolver,"resolve_skills_dirs",lambda:[file.parent.parent])
    class Observe(_NativeProductModel):
        def __init__(self,*a):super().__init__(*a);self.systems=[]
        def chat(self,*a,**kw):
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kw.get('tools')):return super().chat(*a,**kw)
            self.systems.append(kw.get("system",""));return super().chat(*a,**kw)
    specs=[("load_skill",{"name":"fixture"}),("write_file",{"path":"separate.txt","content":"session B"})]
    models=[Observe("只完成指定操作", "",tool,args,[_operation_spec(tool,args)]) for tool,args in specs]
    pending=iter(models);current=[]
    def factory(**kw):current[:]=[next(pending)];return current[0]
    manager=AgentManager(client_factory=factory,auxiliary_client_factory=lambda:current[0])
    app = app_with_manager(manager)
    with app.test_client() as http:
        for sid in ("skill_app_a","skill_app_b"):
            response=http.post("/api/chat",json={"session_id":sid,"message":"只完成指定操作"})
            events=[json.loads(b.split("\ndata: ",1)[1]) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event: turn_end")]
            assert len(events)==1 and events[0]["status"]=="completed"
            saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
            assert answer["requirement_outcomes"][0]["status"]=="answered" and answer["body"]==events[0]["reply_content"]
            assert any(m.get("answer_ref")==saved["answer_ref"] for m in http.get("/api/sessions/"+sid).get_json()["messages"])
        assert any("PRIVATE_SESSION_INSTRUCTION" in s for s in models[0].systems)
        assert all("PRIVATE_SESSION_INSTRUCTION" not in s for s in models[1].systems)
        assert manager.get("skill_app_a")._skill_loader.list_loaded()
        assert not manager.get("skill_app_b")._skill_loader.list_loaded()
        http.post("/api/skills/fixture/disable")
        assert not manager.get("skill_app_a")._skill_loader.list_loaded()
        assert not manager.get("skill_app_a")._skill_loader.get_prompt_injections()


@pytest.mark.parametrize("strategy",["keep","drop","fill_mean","fill_mode","fill_constant"])
def test_normal_app_cleaning_actual_new_table_partial_save_refresh_export(engine,strategy):
    import hashlib
    import pandas as pd
    from tests.support.native_publication_cases import _operation_spec
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;args={"name":"experiment","missing_strategy":strategy,"fill_value":"0"}
    content="处理上传数据，将其命名为experiment；按指定缺失策略清洗全部列，保留新表和未解决缺失。"
    model=_NativeProductModel(content,"experiment","clean_data",args,[_operation_spec("clean_data",args,["experiment"])],expected_result_available=strategy not in {"fill_mean","fill_median"})
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app = app_with_manager(manager)
    sid="s3_cleaning_"+strategy
    frame=pd.DataFrame({"amount":[1.,None],"text":["a",None]});data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=upload_csv(http, data, "experiment.csv")
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    partial=strategy in {"fill_mean","fill_median"}
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if partial else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0];assert published_refs(answer,'effect') and not req["claim_ids"]
    effect=next(e for e in answer["source_snapshot"]["effects"] if e["id"]==published_refs(answer,'effect')[0])
    handling=effect["details"]["missing_handling"]
    assert handling["filled"]==(0 if strategy in {"keep","drop"} else 1 if partial else 2)
    assert handling["remaining"]==(2 if strategy=="keep" else 1 if partial else 0)
    assert ("操作部分完成" if partial else "操作完成") in answer["body"] and "text" in answer["body"]
    from data_agent.agent.context import use_agent_context
    with use_agent_context(manager.get(sid).context):
        child=manager.get(sid).context.workspace.get(effect["object"]["name"])
        assert int(child.isna().sum().sum())==handling["remaining"]
        if strategy in {"fill_mean","fill_median","fill_mode"}:assert child["amount"].tolist()==[1.,1.]
        elif strategy=="fill_constant":assert child["amount"].tolist()==[1.,0.]
        elif strategy=="drop":assert len(child)==1
        assert int(manager.get(sid).context.workspace.get("experiment").isna().sum().sum())==2
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="clean_data")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]


@pytest.mark.parametrize("kind",["numeric","datetime","bool","numeric_with_suffix","category"])
def test_normal_app_type_conversion_actual_new_table_partial_save_refresh_export(engine,kind):
    import hashlib
    import pandas as pd
    from tests.support.native_publication_cases import _operation_spec
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;args={"name":"experiment","column":"value","target_type":kind}
    content="处理上传数据，将其命名为experiment；按指定类型转换，保留新表并报告未转换坏值。"
    model=_NativeProductModel(content,"experiment","apply_type_conversion",args,[_operation_spec("apply_type_conversion",args,["experiment"])],expected_result_available=kind=="category")
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app = app_with_manager(manager)
    sid="s3_conversion_"+kind
    values={"numeric":["1","bad"],"datetime":["2026-10-10","bad"],"bool":["yes","unknown"],"numeric_with_suffix":["1元","bad"],"category":["a","b"]}[kind]
    frame=pd.DataFrame({"value":values});data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=upload_csv(http, data, "experiment.csv")
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    partial=kind!="category"
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if partial else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0];assert published_refs(answer,'effect') and not req["claim_ids"]
    effect=next(e for e in answer["source_snapshot"]["effects"] if e["id"]==published_refs(answer,'effect')[0])
    audit=effect["details"]["conversion_audit"][0]
    assert audit["converted_values"]==(1 if partial else 2) and audit["conversion_failures"]==(1 if partial else 0)
    assert audit["original_missing"]==0 and audit["new_missing"]==(1 if kind in {"numeric","datetime"} else 0)
    assert ("操作部分完成" if partial else "操作完成") in answer["body"] and "value" in answer["body"]
    from data_agent.agent.context import use_agent_context
    with use_agent_context(manager.get(sid).context):
        child=manager.get(sid).context.workspace.get(effect["object"]["name"])["value"]
        assert int(child.isna().sum())==audit["new_missing"]
        if kind=="category":assert str(child.dtype)=="category" and child.tolist()==["a","b"]
        elif kind in {"bool","numeric_with_suffix"}:assert child.iloc[1]==values[1]
        assert manager.get(sid).context.workspace.get("experiment")["value"].tolist()==values
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="apply_type_conversion")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]


@pytest.mark.parametrize("wire",["structured","legacy"])
def test_normal_app_transform_merge_two_uploads_actual_parents_sse_save_export(engine,wire):
    import hashlib
    from tests.support.native_publication_cases import _operation_spec
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response
    _,cfg=engine
    args={"name":"experiment","operation":"merge"}
    if wire=="legacy":args["params"]='{"other_name":"second","on":"key","how":"outer"}'
    else:args.update(other_name="second",merge_on="key",merge_how="outer")
    content="加载两份输入，分别将其命名为experiment和将其命名为second；仅按key外连接并保留真实新表。"
    model=_NativeProductModel(content,"experiment","transform_data",args,[_operation_spec("transform_data",args,["experiment","second"])],business_datasets=["experiment","second"]);model.tickets={}
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app = app_with_manager(manager)
    sid="s3_transform_merge_"+wire
    with app.test_client() as http:
        for name,data in [("experiment",b"key,amount\n1,10\n2,20\n"),("second",b"key,extra\n2,100\n3,200\n")]:
            ticket=upload_csv(http, data, name+".csv")
            assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.tickets[name]=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":list(model.tickets.values())})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"] and answer["requirement_outcomes"][0]["status"]=="answered",answer
    req=answer["source_snapshot"]["requirements"][0];assert published_refs(answer,'effect') and not req["claim_ids"]
    effect=next(e for e in answer["source_snapshot"]["effects"] if e["id"]==published_refs(answer,'effect')[0])
    assert set(effect["before"]["source_data_identities"])=={"experiment","second"}
    assert len(effect["object"]["identity"]["parent_version_ids"])==2
    from data_agent.agent.context import use_agent_context
    with use_agent_context(manager.get(sid).context):
        child=manager.get(sid).context.workspace.get(effect["object"]["name"])
        assert child["key"].tolist()==[1,2,3] and child.loc[child["key"]==2,"extra"].iloc[0]==100
        assert child["amount"].notna().sum()==2 and child["extra"].notna().sum()==2
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")


@pytest.mark.parametrize("delivery",["operation","table"])
def test_normal_app_transform_resample_partial_actual_values_sse_save_refresh_export(engine,delivery):
    import hashlib
    import pandas as pd
    from tests.support.native_publication_cases import _operation_spec
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;args={"name":"experiment","operation":"resample","date_col":"day","freq":"D","resample_agg":{"amount":"sum"}}
    content="处理上传数据，将其命名为experiment；按日重采样，保留真实零、未知值、新表与未覆盖的原范围。"
    specs=[_operation_spec("transform_data",args,["experiment"])] if delivery=="operation" else [{"kind":"table","scope":{"datasets":["experiment"]}}]
    model=_NativeProductModel(content,"experiment","transform_data",args,specs,expected_result_available=False)
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app = app_with_manager(manager)
    sid="s3_resample_"+delivery
    frame=pd.DataFrame({"day":["2026-10-01","2026-10-01","2026-10-03","2026-10-04","bad"],"amount":[1.,None,None,0.,100.]});data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=upload_csv(http, data, "experiment.csv")
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]=="partial",answer
    req=answer["source_snapshot"]["requirements"][0]
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="transform_data")
    effect=next(e for e in answer["source_snapshot"]["effects"] if e["receipt_id"]==receipt["id"])
    assert effect["details"]["resample_audit"]=={"source_rows":5,"effective_rows":4,"excluded_rows":1,"missing_date_rows":0,"invalid_date_rows":1}
    if delivery=="operation":assert published_refs(answer,'effect') and not req["claim_ids"] and "操作部分完成" in answer["body"]
    else:
        claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
        table=next(c for c in claims if c["basis_refs"][0]["result_path"]==["measurement_records"])
        assert [r["amount"] for r in table["value"]]==[1.,None,None,0.] and "未知" in answer["body"]
    from data_agent.agent.context import use_agent_context
    with use_agent_context(manager.get(sid).context):
        child=manager.get(sid).context.workspace.get(effect["object"]["name"])
        assert child["amount"].fillna(-999).tolist()==[1.,-999,-999,0.]
        assert len(manager.get(sid).context.workspace.get("experiment"))==5
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]
