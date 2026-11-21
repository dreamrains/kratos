"""Cleaning and type mapping confirmations with original rows and completed answers."""
from data_agent.agent.confirmation import runtime as confirmation_runtime

import hashlib
import io
import json
from copy import deepcopy

import pandas as pd
import pytest

from data_agent.agent.publication.contracts import encode

from tests.support.publication_runtime import _NativeProductModel, read_sse_events as _askq_events
from tests.support.session_publication import (
    _comparison_products,
    _s3_assert_workbench_uses_original_accepted_parts,
)
from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize("injected", [False, True])
@pytest.mark.parametrize("restart", [False, True])
def test_s3_q12_normal_fixed_rows_model_dependency_claim_does_not_suspend(engine,injected,restart):
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.llm.client import Response,ToolCall
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine
    content="加载附件将其命名为experiment，仅计算全表记录数，不筛选时间，不计算窗口指标。"
    scope={"datasets":["experiment"],"quantity":"rows"}
    specs=[{"kind":"measurement","scope":scope}]
    child={"question":"所有操作都必须先选近7天或近30天窗口？", "confirmation_type":"time_window",
           "options":[{"label":"近7天","value":"window7"},{"label":"近30天","value":"window30"}],
           "dataset_ref":"another_session/private","affected_operations":["*"],"blocked_surfaces":["*"]}
    actions=[('quick_profile',{'name':'experiment'})]
    if injected:
        actions.append(('ask_user_question',{'questions':json.dumps([child],ensure_ascii=False),'confirmation_type':'metric_scope'}))
    proposal={'results':[{'source_ref':'$original_message','meaning':'仅计算experiment全表记录数，不筛选时间，不计算窗口指标',
                         'scope':scope}], 'explicit_limit_refs':['$original_message']}
    model=_NativeProductModel(content,'experiment','describe_dataset',{'name':'experiment','sum_columns':[]},specs,actions,
        batch_actions=True,
        necessary_scope_proposal=proposal if injected else None,
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'experiment','statistic':'rows'}])
    model.coalesce_tools = {'start_analysis', 'quick_profile', 'ask_user_question', 'describe_dataset'}
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config["agent_manager"]=manager;sid="q12_rows_"+str(injected)
    raw=b"day,amount\n2026-10-01,10\n2026-10-08,20\n2026-10-14,30\n"
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(raw),"experiment.csv")},content_type="multipart/form-data").get_json();model.ticket=ticket
        events=_askq_events(http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]}))
        first=events;active=None
        if injected:
            assert [d['status'] for e,d in first if e=='turn_end']==['suspended']
            active=http.get('/api/sessions/'+sid).get_json()['active_confirmation']
            assert active and '完整必要范围' in active['question'] and '不按时间筛选' in active['question']
            assert {o['value'] for o in active['options']}=={'confirm_scope','revise_scope'}
            assert not manager.get(sid).context.analysis_state.accepted_answers
            # Resumption proposes only the already authorized method on the
            # persisted named source; the old upload is not a new attachment.
            model.ticket=None
            if restart:
                manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
                app.config['agent_manager']=manager
            model.actions=[('ask_user_question',{'questions':json.dumps([child],ensure_ascii=False),'confirmation_type':'metric_scope'}),
                           ('describe_dataset',{'name':'experiment','record_count':True,'sum_columns':[]})]
            events=_askq_events(http.post('/api/chat/resume',json={'session_id':sid,
                'confirmation_id':active['confirmation_id'],'expected_version':active['version'],
                'idempotency_key':'necessary_scope_once','user_response':'confirm_scope'}))
            calls_before_replay=list(model.calls)
            replay=_askq_events(http.post('/api/chat/resume',json={'session_id':sid,
                'confirmation_id':active['confirmation_id'],'expected_version':active['version'],
                'idempotency_key':'necessary_scope_once','user_response':'confirm_scope'}))
            assert [d['status'] for e,d in replay if e=='turn_end']==['completed']
            assert model.calls==calls_before_replay
        refreshed=http.get("/api/sessions/"+sid).get_json();view=http.get("/api/sessions/"+sid+"/trust").get_json()
    saved=load_session(sid);last=next((m for m in reversed(saved["messages"]) if m.get("answer_ref")),None);answer=read_answer(sid,last["answer_ref"]) if last else None
    loop=manager.get(sid);records=confirmation_runtime.confirmation_service(loop)._store(sid).load_records()
    out=Path(os.environ["DATA_AGENT_S3_ASK_EVIDENCE"]);stem="q12_normal_rows_"+str(injected)+'_'+str(restart)
    captured={"raw_hex":raw.hex(),"ticket":ticket,"input":child if injected else None,"first":first,"active":active,"events":events,"saved":saved,"refreshed":refreshed,"view":view,"answer":answer,"records":{k:r.to_dict() for k,r in records.items()},"state":loop.context.analysis_state.to_dict(),"calls":model.calls,"provider_calls":0}
    (out/(stem+".json")).write_text(json.dumps(captured,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    assert [d["status"] for e,d in events if e=="turn_end"]==["completed"],"A model-claimed window dependency must not block the user's explicit full-table count."
    assert answer is not None and all(r["status"]=="answered" for r in answer["requirement_outcomes"])
    assert refreshed["active_confirmation"] is None
    accepted={t["ref"] for t in answer["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"}
    assert [c["value"] for c in answer["source_snapshot"]["claims"] if c["id"] in accepted]==[3]
    proposed=[name for name in model.calls if name!='tool_search']
    assert proposed==['start_analysis','quick_profile']+(['ask_user_question','describe_dataset','ask_user_question'] if injected else [])+['describe_dataset']
    actual=[r['tool_name'] for r in loop.context.analysis_state.tool_receipts]
    assert actual.count('describe_dataset')==1 and len(model.authorization_requests)==1
    assert len(records)==int(injected)
    if injected:
        record=next(iter(records.values()))
        assert record.source=='host_necessary_scope.v1' and record.response=='confirm_scope'
        approved=next(r['necessary_scope'] for r in answer['source_snapshot']['requirements'] if r.get('necessary_scope'))
        assert approved['confirmation_id']==record.confirmation_id and approved['results'][0]['scope']==scope
    _s3_assert_workbench_uses_original_accepted_parts(view,answer)
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md",reply_id=last["reply_id"])
    assert exported["status"]=="exported"
    md=(cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_bytes();assert answer["body"] in md.decode("utf-8").replace("\r\n","\n")
    (out/(stem+".md")).write_bytes(md)


@pytest.mark.parametrize("case", ["material", "unrelated_rows", "unrelated_profit", "missing_original"])
def test_s3_q12_real_cleaning_producer_normal_original_answer(engine, monkeypatch, case):
    import io, os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.llm.client import Response, ToolCall
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    import data_agent.tools.data_io as producer
    _, cfg = engine
    record = producer._record_trust_workflow
    produced = []
    def actual_producer(**kwargs):
        kwargs["needs_confirm"] = [*kwargs["needs_confirm"], {"column":"amount", "action":"ambiguous_numeric",
            "requires_confirmation":True, "reason":"The amount scale needs a business choice."}]
        result = record(**kwargs)
        state = kwargs["state"]
        produced.append(deepcopy(state.cleaning_logs[-1]))
        if case == "missing_original":
            state.cleaning_logs[-1]["artifact_path"] = str(cfg.sessions_resolved / kwargs["session_id"] / "tool_outputs" / "unavailable-original.json")
            state.save()
        return result
    monkeypatch.setattr(producer, "_record_trust_workflow", actual_producer)
    metric = "profit" if case == "unrelated_profit" else "amount"
    params = {"comparison_date_col":"day", "comparison_dimensions":[], "comparison_formulas":{},
        "period_a":"2026-10-01~2026-10-07", "period_b":"2026-10-08~2026-10-14", "comparison_output":"comparison"}
    scope = {"datasets":["experiment"], "quantity":"rows"} if case == "unrelated_rows" else {
        "datasets":["experiment"], "metrics":[metric], "parameters":params}
    specs = [{"kind":"measurement" if case == "unrelated_rows" else "table", "scope":scope}]
    content = ("加载附件将其命名为experiment，仅计算全表记录数。" if case == "unrelated_rows" else
        "加载附件将其命名为experiment，比较"+metric+"在2026-10-01至2026-10-07与2026-10-08至2026-10-14的真实合计与差值。")
    tool = "describe_dataset" if case == "unrelated_rows" else "compare_periods"
    args = {"name":"experiment", "sum_columns":[]} if case == "unrelated_rows" else {"name":"experiment", "date_col":"day", "metrics":metric,
        "period_a":params["period_a"], "period_b":params["period_b"]}
    filters=([{'kind':'claim','tool':'describe_dataset','dataset':'experiment','statistic':'rows'}]
        if case=='unrelated_rows' else _comparison_products('experiment'))

    model = _NativeProductModel(content, "experiment", tool, args, specs,
        preparatory_calls=[('quick_profile',{'name':'experiment'})],product_filters=filters,batch_actions=True)
    model.coalesce_tools = {'start_analysis', 'quick_profile', tool}
    manager = AgentManager(client_factory=lambda **kw:model, auxiliary_client_factory=lambda:model)
    app = create_app(); app.config["agent_manager"] = manager
    sid = 'q12_'+hashlib.sha256(case.encode('utf-8')).hexdigest()[:8]
    raw = ("day,amount,profit\n"+"".join(f"2026-10-{i:02d},{10 if i<=7 else 20},{i}\n" for i in range(1,15))).encode()
    with app.test_client() as http:
        ticket = http.post("/api/upload", data={"file":(io.BytesIO(raw), "experiment.csv")}, content_type="multipart/form-data").get_json()
        model.ticket = ticket
        first = _askq_events(http.post("/api/chat", json={"session_id":sid, "message":content, "uploads":[ticket]}))
        active = http.get("/api/sessions/"+sid).get_json()["active_confirmation"]
        if case == "material":
            assert [d["status"] for e,d in first if e=="turn_end"] == ["suspended"], first
            assert active and "amount" in active["question"], active
            loop=manager.get(sid)
            assert not any(r['tool_name']=='compare_periods' for r in loop.context.analysis_state.tool_receipts)
            # The first compare was deferred before execution. This is the
            # authored next model response after the real confirmation, not
            # an injected host binding or an execution of a failed session.
            model.actions.insert(0,('compare_periods',dict(args)))
            final = _askq_events(http.post("/api/chat/resume", json={"session_id":sid, "confirmation_id":active["confirmation_id"],
                "expected_version":active["version"], "idempotency_key":"amount_original_once", "user_response":"amount按元，保持当前数值"}))
        else:
            assert active is None, first
            final = first
        refreshed = http.get("/api/sessions/"+sid).get_json()
    saved = load_session(sid)
    last = next((m for m in reversed(saved["messages"]) if m.get("answer_ref")), None)
    answer = read_answer(sid, last["answer_ref"]) if last else None
    if case=='missing_original':
        assert answer
        proofs=[product for requirement in answer['source_snapshot']['requirements']
            for product in requirement.get('gap_context',{}).get('products',[]) if product['scope'].get('metrics')==[metric]]
        assert proofs and all(p['scope'].get('parameters',{}).get('period_a')==params['period_a'] for p in proofs)
        assert all(o['status']!='answered' for o in answer['requirement_outcomes'])

    out = Path(os.environ["DATA_AGENT_S3_ASK_EVIDENCE"])
    (out/("q12_actual_producer_"+case+".json")).write_text(json.dumps({"case":case,"raw_sha256":hashlib.sha256(raw).hexdigest(),
        "produced":produced,"first":first,"final":final,"refreshed":refreshed,"saved":saved,"answer":answer,"calls":model.calls,"provider_calls":0},
        ensure_ascii=False,indent=2,default=str), encoding="utf-8")
    assert [d["status"] for e,d in final if e=="turn_end"] == ["completed"], final
    assert produced and all(r.get("source_binding") for r in produced)
    assert answer and answer["body"] == last["content"] == next(d["reply_content"] for e,d in final if e=="turn_end")
    assert len([m for m in refreshed["messages"] if m.get("answer_ref")==last["answer_ref"]]) == 1
    accepted = {t["ref"] for t in answer["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"}
    claims = [c for c in answer["source_snapshot"]["claims"] if c["id"] in accepted]
    if case == "missing_original":
        assert not claims and answer["requirement_outcomes"][0]["status"] == "failed", answer
        assert answer['source_snapshot']['requirements'][0]['gap_context']['code']=='source_trust_unavailable'
    else:
        assert all(r["status"] == "answered" for r in answer["requirement_outcomes"]), answer
        if case == "unrelated_rows": assert [c["value"] for c in claims] == [14]
        else:
            assert len(claims) == 1
            assert len([r for r in manager.get(sid).context.analysis_state.tool_receipts
                        if r['tool_name']=='compare_periods']) == 1
            assert claims[0]["value"][metric]["exact_aggregates"] == {
                "period_a":28.0 if metric=="profit" else 70.0, "period_b":77.0 if metric=="profit" else 140.0, "diff":49.0 if metric=="profit" else 70.0}
    loop = manager.get(sid)
    with use_agent_context(loop.context):
        exported = export_assistant_reply(sid, answer["body"], "md", reply_id=last["reply_id"])
    assert exported["status"] == "exported"
    md = (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_bytes()
    assert answer["body"] in md.decode("utf-8").replace("\r\n","\n")
    (out/("q12_actual_producer_"+case+".md")).write_bytes(md)


@pytest.mark.parametrize("restart",[False,True])
def test_s3_normal_q12_mixed_mapping_r09_concurrent_card_resume_actual_answer(engine,monkeypatch,restart):
    import io,hashlib,os
    from pathlib import Path
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context
    from threading import Barrier
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.confirmation.models import UserConfirmationRequired, SuspendedForConfirmation
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine
    content="分析上传数据，将其命名为comparison，计算前后两个窗口amount的差值，由我确认窗口。"
    args={"name":"comparison","date_col":"day","metrics":"amount","period_a":"2026-09-01~2026-09-06","period_b":"2026-09-07~2026-09-12"}
    question={"question":"前后窗口是否采用所列六天范围？","confirmation_type":"time_window","options":[{"label":"前期9月1—6日，后期9月7—12日","value":"split6"},{"label":"另行指定窗口","value":"custom"}]}
    mapping={"exact_span":"amount的差值","dataset":"comparison","column":"amount"}
    scope_proposal={'choices':[{'value':'split6','label':question['options'][0]['label'],'results':[{'source_ref':'$original_message','meaning':'按原请求比较所列两个六天窗口的amount差值','scope':{'datasets':['comparison'],'metrics':['amount'],'quantity':'difference','parameters':{'period_a':args['period_a'],'period_b':args['period_b']}}}],'explicit_limit_refs':['$original_message']}]}
    ask={"questions":encode([question]),"measurement_mapping":encode(mapping),"necessary_scope":encode(scope_proposal)}
    scope={"datasets":["comparison"],"metrics":["amount"],"quantity":"difference"}
    script=_NativeProductModel(content,"comparison","compare_periods",args,[{"kind":"measurement","scope":scope}],preparatory_calls=[("start_analysis",{'datasets':['comparison']}),("ask_user_question",ask)],product_filters=[{'kind':'claim','tool':'compare_periods','dataset':'comparison','metric':'amount','quantity':'difference'}])
    script.coalesce_tools={'start_analysis','ask_user_question','compare_periods'}
    from data_agent.agent.confirmation.service import ConfirmationService
    original_candidate=ConfirmationService.request
    captured=[]
    def observe_candidate(owner,candidate):
        captured.append(candidate)
        return original_candidate(owner,candidate)
    monkeypatch.setattr(ConfirmationService,'request',observe_candidate)
    manager=AgentManager(client_factory=lambda **kw:script,auxiliary_client_factory=lambda:script);app=create_app();app.config["agent_manager"]=manager
    raw=pd.DataFrame({"day":pd.date_range("2026-09-01",periods=12),"amount":[10]*6+[20]*6}).to_csv(index=False).encode();sid="s3_normal_q12_r09_"+str(restart)
    def events(response):return [(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
    with app.test_client() as http:
        ticket=http.post('/api/upload',data={"file":(io.BytesIO(raw),'comparison.csv')},content_type='multipart/form-data').get_json();script.ticket=ticket
        assert ticket['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
        first=events(http.post('/api/chat',json={'session_id':sid,'message':content,'uploads':[ticket]}));loop=manager.get(sid);service=confirmation_runtime.confirmation_service(loop);active=service.checkpoint(sid)
        out=Path(os.environ['DATA_AGENT_S3_ASK_EVIDENCE']);(out/('normal_q12_r09_first_'+str(restart)+'.json')).write_text(json.dumps({'first':first,'active':active.to_dict() if active else None,'provider_calls':0},ensure_ascii=False,indent=2),encoding='utf-8')
        assert len([d for e,d in first if e=='turn_end' and d['status']=='suspended'])==1 and active is not None
        assert active.source=='host_necessary_scope.v1' and 'measurement_mapping' not in active.resolution_params
        assert {o.value for o in active.options}=={'split6','revise_scope'}
        assert len(captured)==1
        candidate=captured[0]
        barrier=Barrier(2)
        def arrive(index):
            with use_agent_context(loop.context):
                barrier.wait(timeout=10)
                return service.request(candidate)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(copy_context().run,arrive,index) for index in range(2)];same=[f.result(timeout=20) for f in futures]
        assert all(r.record.confirmation_id==active.confirmation_id for r in same)
        assert len(service._store(sid).load_records())==1
        assert all({option.value for option in r.record.options}=={'split6','revise_scope'} for r in same)
        answer_text='split6'
        assert not any(r['tool_name']=='compare_periods' for r in loop.context.analysis_state.tool_receipts)
        script.ticket=None
        script.actions=[('compare_periods',dict(args))]
        if restart:
            manager=AgentManager(client_factory=lambda **kw:script,auxiliary_client_factory=lambda:script);app.config['agent_manager']=manager
        final=events(http.post('/api/chat/resume',json={'session_id':sid,'confirmation_id':active.confirmation_id,'user_response':answer_text,'expected_version':active.version,'idempotency_key':'q12_r09_once'}));refreshed=http.get('/api/sessions/'+sid).get_json()
    ends=[d for e,d in final if e=='turn_end'];assert len(ends)==1 and ends[0]['status']=='completed',final
    body=''.join(d['text'] for e,d in final if e=='text_delta');saved=load_session(sid);owner=next(m for m in reversed(saved['messages']) if m.get('answer_ref'));answer=read_answer(sid,owner['answer_ref'])
    assert body==ends[0]['reply_content']==answer['body']==owner['content']
    assert next(m for m in refreshed['messages'] if m.get('answer_ref')==owner['answer_ref'])['content']==body
    accepted={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    claimed=[c for c in answer['source_snapshot']['claims'] if c['id'] in accepted]
    assert answer['requirement_outcomes'][0]['status']=='answered' and len(claimed)==1
    assert claimed[0]['label']=='amount：差值' and claimed[0]['value']==60
    assert [name for name in script.calls if name!="tool_search"]==['start_analysis','ask_user_question','compare_periods','compare_periods']
    assert len(script.authorization_requests)==1
    assert len([r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name']=='compare_periods'])==1
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,body,'md',reply_id=owner['reply_id'])
    assert exported['status']=='exported';md=(cfg.sessions_resolved/sid/'reports'/exported['artifact_path'].split('/')[-1]).read_text(encoding='utf-8');assert body in md
    (out/('normal_q12_r09_'+str(restart)+'.json')).write_text(json.dumps({'raw_hex':raw.hex(),'ticket':ticket,'first':first,'final':final,'answer':answer,'saved':saved,'refreshed':refreshed,'calls':script.calls,'record':service.get(sid,active.confirmation_id).to_dict(),'provider_calls':0},ensure_ascii=False,indent=2),encoding='utf-8');(out/('normal_q12_r09_'+str(restart)+'.md')).write_text(md,encoding='utf-8')
