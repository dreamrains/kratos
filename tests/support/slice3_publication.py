"""Shared offline setup for original publication and tool-receipt scenarios."""

from __future__ import annotations

from data_agent.agent import operation_effects

import json

from data_agent.tools.registry import registry


def _joint_trust_original(loop, dataset, frame, blocked=False):
    from data_agent.tools.data_io import _record_trust_workflow
    loop.context.workspace.add(dataset,frame)
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,
        dataset=dataset,df=loop.context.workspace.get(dataset),applied=[],needs_confirm=[],
        quality={"quality_score":0 if blocked else 100,
                 "block_issues":["Original F-BAD-OTHER: source cannot support formal analysis"] if blocked else []},
        interpretation_data={"grain":"aggregate","columns_classified":{"key_metrics":["amount"]}},detail_path="")


def _joint_http_answer(*args,**kwargs):
    from tests.support.review_observation import observe_review
    with observe_review(kwargs.get('auxiliary_client') or kwargs.get('model') or (args[2] if len(args)>2 else None)):
        return _joint_http_answer_impl(*args,**kwargs)


def _joint_http_answer_impl(engine,tmp_path,model,names,frames,sid,filenames=None,auxiliary_client=None,expected_status='completed',*,export_markdown=True,sdk_requests=None):
    import io,hashlib
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine
    main, auxiliary = model, auxiliary_client or model
    from tests.support.publication_runtime import declare_review_original
    input_author=model.delegate if hasattr(model,'delegate') else model
    content=input_author.content
    declare_review_original(input_author,original=content)
    declare_review_original(auxiliary,original=content,proposals=getattr(input_author,'specs',()))
    if sdk_requests is not None:
        from tests.test_n2_multiturn_context import fixed_client
        main, auxiliary = fixed_client(main, sdk_requests), fixed_client(auxiliary, sdk_requests)
    factory=lambda:AgentManager(client_factory=lambda **kw:main,auxiliary_client_factory=lambda:auxiliary)
    manager=factory();app=create_app();app.config["agent_manager"]=manager;tickets={};input_sha={}
    with app.test_client() as http:
        for name,frame in zip(names,frames):
            raw=frame.to_csv(index=False).encode("utf-8");ticket=http.post("/api/upload",data={"file":(io.BytesIO(raw),(filenames or {}).get(name,name+".csv"))},content_type="multipart/form-data").get_json()
            input_sha[name]="sha256:"+hashlib.sha256(raw).hexdigest();assert ticket["sha256"]==input_sha[name];tickets[name]=ticket
        if hasattr(model,"tickets"):model.tickets=tickets
        else:model.ticket=tickets[names[0]]
        content=model.delegate.content if hasattr(model,"delegate") else model.content
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":list(tickets.values())})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        refresh=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)
    transport_path=tmp_path/(sid+'-http-transport.json')
    assert not transport_path.exists(),transport_path
    transport_path.write_text(json.dumps({'status_code':response.status_code,'content_type':response.content_type,
        'raw_response':response.get_data(as_text=True),'events':events,'refresh':refresh,'session_saved':saved is not None,
        'input_sha256':input_sha,'tickets':tickets,'Provider':0},ensure_ascii=False,indent=2),encoding='utf-8')
    assert saved is not None,{'transport':str(transport_path),'status_code':response.status_code,'body':response.get_data(as_text=True)}
    message=next((m for m in reversed(saved["messages"]) if m.get("answer_ref")),None)
    answer=read_answer(sid,message["answer_ref"]) if message else None;ends=[v for k,v in events if k=="turn_end"]
    initial={"events":events,"saved":saved,"answer":answer,"calls":model.calls,"input_sha256":input_sha,"tickets":tickets}
    (tmp_path/"joint-normal-initial.json").write_text(json.dumps(initial,ensure_ascii=False,indent=2),encoding="utf-8")
    if sdk_requests is not None:
        (tmp_path/'actual-sdk.json').write_text(json.dumps(sdk_requests, ensure_ascii=False), 'utf8')
    assert len(ends)==1 and ends[0]['status']==expected_status,events
    if expected_status=='failed':
        assert answer is None and not any(m.get('answer_ref') for m in saved['messages'])
        assert not any(k=='text_delta' for k,value in events)
        (tmp_path/'joint-normal-final.json').write_text(json.dumps(dict(initial,refresh=refresh,
            blocked_exports=['md: no AcceptedAnswer','html: no AcceptedAnswer'],Provider=0,remote_MCP=0,
            visual='unassessed'),ensure_ascii=False,indent=2),'utf8')
        return manager.get(sid),None
    assert answer,events
    assert answer["body"]==message["content"]==ends[0]["reply_content"] and not any(k=="confirmation_required" for k,v in events)
    assert any(m.get("answer_ref")==message["answer_ref"] and m["content"]==answer["body"] for m in refresh["messages"])
    exported = None
    if export_markdown:
        with use_agent_context(manager.get(sid).context):exported=export_assistant_reply(sid,answer["body"],"md",reply_id=message["reply_id"])
        assert exported["status"]=="exported" and answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    app.config["agent_manager"]=factory()
    with app.test_client() as http:cold=http.get("/api/sessions/"+sid).get_json()
    assert any(m.get("answer_ref")==message["answer_ref"] and m["content"]==answer["body"] for m in cold["messages"])
    assert read_answer(sid,message["answer_ref"])==answer
    (tmp_path/"joint-normal-final.json").write_text(json.dumps(dict(initial,refresh=refresh,cold=cold,export=exported,Provider=0,remote_MCP=0,visual="unassessed"),ensure_ascii=False,indent=2),encoding="utf-8")
    return manager.get(sid),answer


def _p1_original_call(loop,route,tool,args):
    assert route in {"direct","registry"}, "Receipt kernels use direct/registry;normal AgentLoop is verified separately."
    binding=operation_effects.capture_execution_binding(loop, tool,args);plan=loop.context.analysis_state.analysis_plan;step=plan["method_plan"][0]
    binding.update(plan_id=plan["id"],plan_sha256=plan["plan_sha256"],step_id=step["step_id"],requirement_ids=step["requirement_ids"],required_delivery_ids=[d["id"] for d in step["required_deliveries"]])
    call=registry.get(tool).func(**args) if route=="direct" else registry.execute(tool,args)
    summary=call if isinstance(call,str) else call.summary
    try:raw=(getattr(call,"data",None) or json.loads(summary))
    except ValueError:raw=None
    rid=loop._record_turn_tool_result(tool,summary,args,"p1_actual_"+str(len(loop.context.analysis_state.tool_receipts)),raw,execution_binding=binding)
    return rid,raw,summary
