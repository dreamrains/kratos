"""Confirmation reuse, current upload scope, and original follow-up delivery."""
from data_agent.agent.confirmation import runtime as confirmation_runtime
from tests.support.publication_runtime import declare_review_original

import hashlib
import io
import json
from copy import deepcopy

import pytest

from data_agent.agent.publication.contracts import encode

from tests.support.execution_authorization import is_authorization_request
from tests.support.publication_runtime import (
    _NativeProductModel,
    is_publication_review,
    read_sse_events as _askq_events,
)
from tests.support.session_publication import (
    _comparison_products,
    _s3_assert_workbench_uses_original_accepted_parts,
    _s3_original_authorization,
)
from tests.test_trusted_publication_semantics import engine


def _s3_original_comparison_product(claim,dataset,path,kind,quantity=None):
 """Locate the original native product by its actual receipt and result path."""
 target=claim.get('target',{});product=target.get('business_product',{});basis=claim.get('basis_refs',[])
 return (target.get('tool')=='compare_periods' and target.get('dataset')==dataset
     and claim.get('scope',{}).get('dataset')==dataset and len(basis)==1
     and basis[0].get('tool_name')=='compare_periods' and basis[0].get('result_path')==path
     and product.get('kind')==kind and product.get('metrics')==['amount']
     and product.get('parameters',{}).get('comparison_output')==('comparison' if kind=='table' else 'measurement')
     and (quantity is None or product.get('quantity')==quantity))


@pytest.mark.parametrize("restart", [False, True])
def test_s3_normal_auto_window_answer_then_equivalent_followup_is_not_suspended(engine, monkeypatch, restart):
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    _, cfg = engine
    first_text = "加载上传数据并将其命名为experiment，比较amount的变化；由我选择比较范围。"
    followup = "再次比较experiment的amount，沿用同一比较范围。"
    params = {"comparison_date_col":"day", "comparison_dimensions":[], "comparison_formulas":{}, "period_a":"2026-10-01~2026-10-07", "period_b":"2026-10-08~2026-10-14", "comparison_output":"comparison"}
    specs = [{"kind":"table", "scope":{"datasets":["experiment"], "metrics":["amount"], "parameters":params}}]
    class Model(_NativeProductModel):
        second=False;continued=False
        def chat(self,messages,system='',tools=None,**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            if is_authorization_request(tools):
                permitted=(('tool_search','continue_analysis','compare_periods') if self.second else
                    ('load_data','tool_search','start_analysis','ask_user_question','compare_periods'))
                return _s3_original_authorization(self,messages,tools,permitted=permitted)
            if not is_publication_review(system) and self.second and not self.continued:
                self.continued=True;self.bind_new_business=False
                self.batch_actions=True
                self.coalesce_tools={'continue_analysis','compare_periods'}
                self.actions=[('continue_analysis',{}),('compare_periods',{'name':'experiment','date_col':'day','metrics':'amount','period_a':params['period_a'],'period_b':params['period_b']})]
            response=super().chat(messages,system=system,tools=tools,**kw)
            if not is_publication_review(system) and response.tool_calls[0].name=='submit_answer':
                from tests.support.publication_runtime import public_product_slots
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                slots=public_product_slots(view,_comparison_products('experiment'))
                # A repeated exact calculation supplies an original answer
                # reference through the existing readback, without a new slot.
                assert len(slots)==int(not self.second)
                response.tool_calls[0].arguments['products']=slots
            return response
    question={'question':'请选择experiment的比较范围。','confirmation_type':'time_window','blocking_reason':'两期窗口决定比较量，原请求尚未选择。',
        'options':[{'label':'10月1—7日对比10月8—14日','value':'last_7_vs_previous_7'},{'label':'仅按前四日与后四日比较','value':'four_days'}]}
    model=Model(first_text,'experiment','compare_periods',{'name':'experiment','date_col':'day','metrics':'amount','period_a':params['period_a'],'period_b':params['period_b']},specs,
        [('start_analysis',{'datasets':['experiment']}),('ask_user_question',question)],
        necessary_scope_proposal={'choices':[
            {'value':'last_7_vs_previous_7','label':'10月1—7日对比10月8—14日',
             'results':[{'source_ref':'$original_message','meaning':'比较experiment的amount在所选两期的变化',
                'scope':{'datasets':['experiment'],'metrics':['amount'],'parameters':{'period_a':params['period_a'],'period_b':params['period_b']}}}],
             'explicit_limit_refs':['$original_message']},
            {'value':'four_days','label':'仅按前四日与后四日比较',
             'results':[{'source_ref':'$original_message','meaning':'比较experiment的amount在前四日与后四日的变化',
                'scope':{'datasets':['experiment'],'metrics':['amount'],'parameters':{'period_a':'2026-10-01~2026-10-04','period_b':'2026-10-11~2026-10-14'}}}],
             'explicit_limit_refs':['$original_message']} ]})
    factory = lambda: AgentManager(client_factory=lambda **kw:model, auxiliary_client_factory=lambda:model)
    manager = factory(); app = create_app(); app.config["agent_manager"] = manager
    sid = "auto_window_" + str(restart)
    raw = ("day,amount\n" + "".join(f"2026-10-{i:02d},{10 if i<=7 else 20}\n" for i in range(1,15))).encode()
    events = lambda response: [(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
    with app.test_client() as http:
        ticket = http.post("/api/upload", data={"file":(io.BytesIO(raw),"experiment.csv")}, content_type="multipart/form-data").get_json(); model.ticket=ticket
        first = events(http.post("/api/chat",json={"session_id":sid,"message":first_text,"uploads":[ticket]}))
        detail = http.get("/api/sessions/"+sid).get_json(); active = detail.get("active_confirmation")
        assert active and active["confirmation_type"] == "scope_confirmation", {"events":first,"detail":detail}
        resumed = events(http.post("/api/chat/resume",json={"session_id":sid,"confirmation_id":active["confirmation_id"],"expected_version":active["version"],"idempotency_key":"window_once","user_response":"last_7_vs_previous_7"}))
        saved_first = load_session(sid); accepted_first = read_answer(sid,saved_first["messages"][-1]["answer_ref"])
        assert accepted_first["requirement_outcomes"][0]["status"] == "answered", resumed
        if restart:
            manager = factory(); app.config["agent_manager"] = manager
        model.second = True
        second = events(http.post("/api/chat",json={"session_id":sid,"message":followup}))
        refreshed = http.get("/api/sessions/"+sid).get_json()
        trust = http.get("/api/sessions/"+sid+"/trust").get_json()
    saved = load_session(sid); loop = manager.get(sid)
    last = next((m for m in reversed(saved["messages"]) if m.get("answer_ref")),None)
    answer = read_answer(sid,last["answer_ref"]) if last else None
    _s3_assert_workbench_uses_original_accepted_parts(trust, answer, (accepted_first,))
    out = Path(os.environ.get("DATA_AGENT_S3_ASK_EVIDENCE",str(cfg.sessions_resolved/"evidence")));out.mkdir(parents=True,exist_ok=True)
    (out/("normal_auto_window_"+str(restart)+".json")).write_text(json.dumps({"raw_hex":raw.hex(),"ticket":ticket,"first":first,"active":active,"resumed":resumed,"second":second,"saved":saved,"refreshed":refreshed,"trust":trust,"answer":answer,"first_answer":accepted_first,"state":loop.context.analysis_state.to_dict(),"calls":model.calls,"provider_calls":0},ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    assert not [e for e in second if e[0] in {"suspended","error"}], second
    assert len([e for e in second if e[0]=="turn_end"]) == 1
    assert [e[1]["status"] for e in second if e[0]=="turn_end"] == ["completed"]
    assert refreshed["active_confirmation"] is None
    assert answer["body"] == last["content"] and all(r["status"]=="answered" for r in answer["requirement_outcomes"])
    original_ref=saved_first["messages"][-1]["answer_ref"]
    readback, = [part for part in answer['render_trace'] if part['kind']=='continuation']
    assert readback['answer_ref']==original_ref and read_answer(sid,original_ref)==accepted_first
    assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='compare_periods'])==1
    with use_agent_context(loop.context):
        original_export=export_assistant_reply(sid,accepted_first["body"],"md",reply_id=saved_first["messages"][-1]["reply_id"])
        exported=export_assistant_reply(sid,answer["body"],"md",reply_id=last["reply_id"])
    assert original_export["status"] == exported["status"] == "exported"
    (out/("normal_auto_window_"+str(restart)+".md")).write_bytes((cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_bytes())


@pytest.mark.parametrize("restart",[False,True])
def test_s3_normal_record_only_cost_then_necessary_window_restores_exact_answer(engine,restart):
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response,ToolCall
    _,cfg=engine
    content="加载上传数据并将其命名为experiment，我将回答成本口径和窗口；计算amount的分期合计，不要求计算净收益。"
    cost={"question":"净收益的成本是否包含券成本？","options":[{"label":"包含","value":"include"},{"label":"不包含","value":"exclude"}]}
    window={"question":"比较窗口采用近7天还是近30天？","options":[{"label":"近7天","value":"window7"},{"label":"近30天","value":"window30"}],"confirmation_type":"time_window"}
    params={"comparison_date_col":"day","comparison_dimensions":[],"comparison_formulas":{},"period_a":"2026-10-01~2026-10-07","period_b":"2026-10-08~2026-10-14","comparison_output":"comparison"}
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"metrics":["amount"],"parameters":params}}]
    # The requested ordinary cost answer records no calculation authority.
    # The actual comparison still waits for its original necessary window.
    original_questions=[cost,window]
    scope_choice={'choices':[{'value':'window7','label':window['options'][0]['label'],
        'results':[{'source_ref':'$original_message','meaning':'比较amount两个相邻七日窗口的分期原值和差值；不要求计算净收益',
            'scope':{'datasets':['experiment'],'metrics':['amount'],'quantity':'difference',
                'parameters':{'period_a':params['period_a'],'period_b':params['period_b']}}}],
        'explicit_limit_refs':['$original_message']}]}
    cost_args=dict(cost,confirmation_type='metric_scope',blocking_reason='成本口径由用户决定。')
    batch_args={'questions':json.dumps(original_questions,ensure_ascii=False),
        'confirmation_type':'metric_scope','blocking_reason':'只有比较窗口仍缺失。',
        'necessary_scope':encode(scope_choice)}
    model=_NativeProductModel(content,"experiment","compare_periods",{"name":"experiment","date_col":"day","metrics":"amount","period_a":params["period_a"],"period_b":params["period_b"]},specs,
        [('start_analysis',{'datasets':['experiment']}),('ask_user_question',cost_args),('ask_user_question',batch_args)],
        product_filters=_comparison_products("experiment"))
    factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    manager=factory();app=create_app();app.config["agent_manager"]=manager;sid="mixed_card_"+str(restart)
    raw=("day,amount\n"+"".join(f"2026-10-{i:02d},{10 if i<=7 else 20}\n" for i in range(1,15))).encode()
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(raw),"experiment.csv")},content_type="multipart/form-data").get_json();model.ticket=ticket
        first=_askq_events(http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]}));active=http.get("/api/sessions/"+sid).get_json()["active_confirmation"]
        assert active and active['question']==cost['question'],first
        cost_events=_askq_events(http.post('/api/chat/resume',json={'session_id':sid,
            'confirmation_id':active['confirmation_id'],'expected_version':active['version'],
            'idempotency_key':'ordinary_cost_once','user_response':'include'}))
        ordinary=confirmation_runtime.confirmation_service(manager.get(sid)).get(sid,active['confirmation_id'])
        assert ordinary.resolution_action=='record_confirmation_answer' and ordinary.response=='include'
        assert not ordinary.resolution_params.get('state_updates')
        active=http.get('/api/sessions/'+sid).get_json()['active_confirmation']
        batch=active
        assert batch and batch['confirmation_type']=='scope_confirmation' and content in batch['question'],first
        assert batch['question']!=cost['question']
        visible=batch['options'];assert {o['value'] for o in visible}=={'window7','revise_scope'}
        assert [q['question'] for q in original_questions]==[cost['question'],window['question']]
        payload={"session_id":sid,"confirmation_id":batch["confirmation_id"],"expected_version":batch["version"],"idempotency_key":"window_once","user_response":"window7"}
        if restart:manager=factory();app.config["agent_manager"]=manager
        final=_askq_events(http.post("/api/chat/resume",json=payload));calls=list(model.calls)
        replay=_askq_events(http.post("/api/chat/resume",json=payload));refreshed=http.get("/api/sessions/"+sid).get_json();view=http.get("/api/sessions/"+sid+"/trust").get_json()
    saved=load_session(sid);loop=manager.get(sid);last=next(m for m in reversed(saved["messages"]) if m.get("answer_ref"));answer=read_answer(sid,last["answer_ref"])
    service=confirmation_runtime.confirmation_service(loop);record=service.get(sid,batch["confirmation_id"])
    assert record.source=='host_necessary_scope.v1' and record.response=='window7'
    assert len(service._store(sid).load_records())==2
    assert record.resolution_params['necessary_scope']['choices'][0]['results'][0]['scope']=={
        'datasets':['experiment'],'metrics':['amount'],'quantity':'difference',
        'parameters':{'period_a':params['period_a'],'period_b':params['period_b']}}
    assert set(record.resolution_params['necessary_scope_binding']['objects'])=={'experiment'}
    accepted={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    comparisons=[c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in accepted and _s3_original_comparison_product(c,'experiment',['metrics'],'table')]
    assert len(comparisons)==1 and comparisons[0]['amount']['exact_aggregates']=={'period_a':70.0,'period_b':140.0,'diff':70.0}
    assert any(c['id'] in accepted and _s3_original_comparison_product(c,'experiment',['metrics','amount','exact_aggregates','diff'],'measurement','difference') and c['value']==70 for c in answer['source_snapshot']['claims'])
    assert model.calls==calls and model.calls.count("compare_periods")==1
    assert refreshed["active_confirmation"] is None and all(r["status"]=="answered" for r in answer["requirement_outcomes"])
    for events,status in [(first,"suspended"),(cost_events,"suspended"),(final,"completed"),(replay,"completed")]:
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]==status
    assert answer["body"]==last["content"]==next(d["reply_content"] for e,d in final if e=="turn_end")
    _s3_assert_workbench_uses_original_accepted_parts(view, answer)
    out=Path(os.environ.get("DATA_AGENT_S3_ASK_EVIDENCE",str(cfg.sessions_resolved/"evidence")));out.mkdir(parents=True,exist_ok=True)
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md",reply_id=last["reply_id"])
    assert exported["status"]=="exported"
    (out/("normal_mixed_card_"+str(restart)+".md")).write_bytes((cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_bytes())
    (out/("normal_mixed_card_"+str(restart)+".json")).write_text(json.dumps({"raw_hex":raw.hex(),"ticket":ticket,"first":first,"final":final,"replay":replay,"original_questions":original_questions,"visible":visible,"record":record.to_dict(),"answer":answer,"saved":saved,"refreshed":refreshed,"view":view,"state":loop.context.analysis_state.to_dict(),"calls":calls,"provider_calls":0},ensure_ascii=False,indent=2,default=str),encoding="utf-8")


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("prior_answer", [False, True])
def test_s3_normal_related_upload_revalidates_question_before_new_answer(engine, restart, prior_answer):
    """Public model proposals plus real upload/chat/resume and persisted artifacts."""
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response
    _, cfg = engine
    first_text = "加载上传数据并将其命名为experiment，比较amount的变化；由我选择比较范围。"
    replacement = "上传附件是experiment的新版，请替换原目标并比较新版amount的变化；由我重新选择比较范围。"
    def parameters(start):
        return {"comparison_date_col":"day", "comparison_dimensions":[], "comparison_formulas":{},
                "period_a":f"2026-10-{start:02d}~2026-10-{start+6:02d}",
                "period_b":f"2026-10-{start+7:02d}~2026-10-{start+13:02d}", "comparison_output":"comparison"}
    def specs(params):
        return [{"kind":"table", "scope":{"datasets":["experiment"],"metrics":["amount"],"parameters":params}}]
    question={'question':'请选择experiment的比较范围。','confirmation_type':'time_window','blocking_reason':'两期范围由用户决定。',
        'options':[{'label':'原数据的两个相邻七日窗口','value':'last_7_vs_previous_7'},{'label':'暂不确定','value':'unknown'}]}
    def scope_choice(dataset, params, replaces=None):
        result={'source_ref':'$original_message','meaning':'比较amount在所列两个相邻七日窗口的原值及差值；不推断因果',
            'scope':{'datasets':[dataset],'metrics':['amount'],'quantity':'difference','parameters':{'period_a':params['period_a'],'period_b':params['period_b']}}}
        if replaces is not None:result['replaces']=deepcopy(replaces)
        return {'choices':[{'value':'last_7_vs_previous_7','label':params['period_a']+' 对 '+params['period_b'],
            'results':[result],'explicit_limit_refs':['$original_message']}]}
    class Model(_NativeProductModel):
        replacing=False;reconfigured=False;next_scope=None
        def chat(self,messages,system='',**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            if is_authorization_request(kw.get('tools')):
                permitted=(('load_data','tool_search','replace_current_analysis_source','ask_user_question','compare_periods') if self.replacing else
                    ('load_data','tool_search','start_analysis','ask_user_question','compare_periods'))
                return _s3_original_authorization(self,messages,kw['tools'],permitted=permitted)
            if not is_publication_review(system) and self.replacing and not self.reconfigured:
                self.reconfigured=True;self.bind_new_business=False
                self.actions=[('replace_current_analysis_source',{'data':'experiment','replacement':'experiment_v2'}),('ask_user_question',dict(question,necessary_scope=encode(self.next_scope))),('compare_periods',dict(self.args))]
            return super().chat(messages,system=system,**kw)
    params=parameters(1)
    model=Model(first_text,'experiment','compare_periods',{'name':'experiment','date_col':'day','metrics':'amount','period_a':params['period_a'],'period_b':params['period_b']},specs(params),
        [('start_analysis',{'datasets':['experiment']}),('ask_user_question',dict(question,necessary_scope=encode(scope_choice('experiment',params))))],product_filters=_comparison_products('experiment'))
    factory=lambda:AgentManager(client_factory=lambda **kw:model, auxiliary_client_factory=lambda:model)
    manager=factory();app=create_app();app.config["agent_manager"]=manager
    model.coalesce_tools = frozenset({'compare_periods'})
    sid=f"related_upload_{restart}_{prior_answer}"
    raw=("day,amount\n"+"".join(f"2026-10-{i:02d},{10 if i<=7 else 20}\n" for i in range(1,15))).encode()
    newer=("day,amount\n"+"".join(f"2026-10-{i:02d},{30 if i<=21 else 50}\n" for i in range(15,29))).encode()
    def resume_payload(active,key):
        return {"session_id":sid,"confirmation_id":active["confirmation_id"],"expected_version":active["version"],"idempotency_key":key,"user_response":"last_7_vs_previous_7"}
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(raw),"experiment.csv")},content_type="multipart/form-data").get_json();model.ticket=ticket
        first=_askq_events(http.post("/api/chat",json={"session_id":sid,"message":first_text,"uploads":[ticket]}))
        old=http.get("/api/sessions/"+sid).get_json()["active_confirmation"]
        assert old and old["confirmation_type"]=="scope_confirmation" and first_text in old['question'],first
        assert {o['value'] for o in old['options']}=={'last_7_vs_previous_7','revise_scope'}
        first_resume=[];old_answer=None;old_saved=None
        if prior_answer:
            first_resume=_askq_events(http.post("/api/chat/resume",json=resume_payload(old,"old_once")))
            old_saved=load_session(sid)["messages"][-1];old_answer=read_answer(sid,old_saved["answer_ref"])
            assert all(o["status"]=="answered" for o in old_answer["requirement_outcomes"]),first_resume
        if restart:manager=factory();app.config["agent_manager"]=manager
        old_paths=[p for p in (cfg.sessions_resolved/sid/'data').glob('experiment.*') if p.suffix in {'.parquet','.pkl'}]
        assert len(old_paths)==1,old_paths
        old_path,=old_paths
        old_persisted_sha=hashlib.sha256(old_path.read_bytes()).hexdigest()
        params=parameters(15);model.replacing=True;model.content=replacement;model.step=0
        # The actual replace transaction rebinds the old selected source name;
        # only a resolved original card can name an old necessary scope.
        old_scope={'datasets':['experiment_v2'],'metrics':['amount'],'quantity':'difference',
            'parameters':{'period_a':'2026-10-01~2026-10-07','period_b':'2026-10-08~2026-10-14'}}
        model.next_scope=scope_choice('experiment_v2',params,
            {'confirmation_id':old['confirmation_id'],'scope':old_scope} if prior_answer else None)
        model.dataset="experiment_v2";model.specs=[{"kind":"table","scope":{"datasets":["experiment_v2"],"metrics":["amount"],"parameters":params}}];model.args=dict(model.args,name="experiment_v2",period_a=params["period_a"],period_b=params["period_b"]);model.product_filters=_comparison_products("experiment_v2")
        new_ticket=http.post("/api/upload",data={"file":(io.BytesIO(newer),"experiment_v2.csv")},content_type="multipart/form-data").get_json();model.ticket=new_ticket;model.loaded=False
        declare_review_original(model,original=replacement,proposals=model.specs)
        changed=_askq_events(http.post("/api/chat",json={"session_id":sid,"message":replacement,"uploads":[new_ticket]}))
        current=http.get("/api/sessions/"+sid).get_json()["active_confirmation"]
        assert current and current["confirmation_id"]!=old["confirmation_id"],changed
        loop=manager.get(sid);service=confirmation_runtime.confirmation_service(loop);old_record=service.get(sid,old["confirmation_id"])
        assert old_record.status.value==("resolved" if prior_answer else "expired")
        assert old_record.response==("last_7_vs_previous_7" if prior_answer else None)
        new_record=service.get(sid,current["confirmation_id"])
        assert new_record.data_version!=old_record.data_version
        assert new_record.source=='host_necessary_scope.v1' and set(new_record.resolution_params['necessary_scope_binding']['objects'])=={'experiment_v2'}
        new_result=new_record.resolution_params['necessary_scope']['choices'][0]['results'][0]
        assert new_result['scope']=={'datasets':['experiment_v2'],'metrics':['amount'],'quantity':'difference','parameters':{'period_a':params['period_a'],'period_b':params['period_b']}}
        assert ('replaces' in new_result)==prior_answer
        if prior_answer:
            assert new_result['replaces']['current_confirmation_id']==old['confirmation_id']
            assert new_result['replaces']['scope']==old_scope
            # The original public card renders option descriptions too; both
            # template entrypoints display these exact host-authored bytes.
            assert current['options']==[option.to_dict() for option in new_record.options]
            visible_card='\n'.join([current['question'],*[option['description'] for option in current['options']]])
            assert '替换旧必要范围' in visible_card and '2026-10-01~2026-10-07' in visible_card and '2026-10-15~2026-10-21' in visible_card
            assert new_record.response is None, 'A newly displayed replacement proposal is still unconfirmed'
        calls_before=list(model.calls)
        stale=_askq_events(http.post("/api/chat/resume",json=resume_payload(old,"old_stale")))
        assert [d["status"] for e,d in stale if e=="turn_end"]==["failed"],stale
        assert model.calls==calls_before
        if restart:manager=factory();app.config["agent_manager"]=manager
        final=_askq_events(http.post("/api/chat/resume",json=resume_payload(current,"new_once")))
        calls=list(model.calls)
        replay=_askq_events(http.post("/api/chat/resume",json=resume_payload(current,"new_once")))
        refreshed=http.get("/api/sessions/"+sid).get_json();view=http.get("/api/sessions/"+sid+"/trust").get_json()
    saved=load_session(sid);last=next(m for m in reversed(saved["messages"]) if m.get("answer_ref"));answer=read_answer(sid,last["answer_ref"]);loop=manager.get(sid)
    for events,status in [(first,"suspended"),(changed,"suspended"),(final,"completed"),(replay,"completed")]:
        assert [d["status"] for e,d in events if e=="turn_end"]==[status],events
    assert model.calls==calls and model.calls.count("compare_periods")==1+int(prior_answer)
    assert answer["body"]==last["content"]==next(d["reply_content"] for e,d in final if e=="turn_end")
    assert {o["requirement_id"]:o["status"] for o in answer["requirement_outcomes"]}=={r["id"]:("withdrawn" if r["withdrawn"] else "answered") for r in answer["source_snapshot"]["requirements"]},answer
    assert refreshed["active_confirmation"] is None
    published=[m for m in refreshed["messages"] if m.get("answer_ref")==last["answer_ref"]]
    assert len(published)==1 and published[0]["content"]==answer["body"] and published[0]["reply_id"]==last["reply_id"]
    _s3_assert_workbench_uses_original_accepted_parts(view,answer)
    if old_answer:assert read_answer(sid,old_saved["answer_ref"])==old_answer
    accepted={t["ref"] for t in answer["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"}
    comparisons=[c["value"] for c in answer["source_snapshot"]["claims"] if c["id"] in accepted and _s3_original_comparison_product(c,'experiment_v2',['metrics'],'table')]
    assert len(comparisons)==1 and comparisons[0]["amount"]["exact_aggregates"]=={"period_a":210.0,"period_b":350.0,"diff":140.0},comparisons
    assert any(c['id'] in accepted and c.get('target',{}).get('metric')=='amount' and _s3_original_comparison_product(c,'experiment_v2',['metrics','amount','exact_aggregates','diff'],'measurement','difference') and c['value']==140 for c in answer['source_snapshot']['claims'])
    with use_agent_context(loop.context):
        identity=loop.context.workspace._publication_data_identity("experiment_v2")
        exported=export_assistant_reply(sid,answer["body"],"md",reply_id=last["reply_id"])
    assert hashlib.sha256(old_path.read_bytes()).hexdigest()==old_persisted_sha
    assert identity["source_origins"][0]["file_sha256"]==new_ticket["sha256"]=="sha256:"+hashlib.sha256(newer).hexdigest()
    assert exported["status"]=="exported"
    out=Path(os.environ.get("DATA_AGENT_S3_ASK_EVIDENCE",str(cfg.sessions_resolved/"evidence")));out.mkdir(parents=True,exist_ok=True)
    stem=f"normal_related_upload_{restart}_{prior_answer}"
    (out/(stem+".json")).write_text(json.dumps({"raw_hex":raw.hex(),"new_hex":newer.hex(),"ticket":ticket,"new_ticket":new_ticket,"first":first,"old":old,"first_resume":first_resume,"old_answer":old_answer,"changed":changed,"current":current,"old_record":old_record.to_dict(),"new_record":new_record.to_dict(),"stale":stale,"final":final,"replay":replay,"answer":answer,"saved":saved,"refreshed":refreshed,"view":view,"identity":identity,"state":loop.context.analysis_state.to_dict(),"calls":calls,"provider_calls":0},ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    (out/(stem+".md")).write_bytes((cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_bytes())


@pytest.mark.parametrize("restart",[False,True])
def test_s3_normal_unbound_old_question_new_request_current_source_once_save_refresh_export(engine,restart):
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response,ToolCall
    _,cfg=engine
    left_goal="分别独立分析left的amount净收益";right_goal="分别独立分析right的amount净收益"
    first_text="文件甲将其命名为left，文件乙将其命名为right；"+left_goal+"；"+right_goal+"；两表不合并，共同的券成本口径由我先回答。"
    second_text="改为只比较right的amount变化，不再处理前两项净收益；比较范围由我选择。"
    params={"comparison_date_col":"day","comparison_dimensions":[],"comparison_formulas":{},"period_a":"2026-10-01~2026-10-07","period_b":"2026-10-08~2026-10-14","comparison_output":"comparison"}
    specs=[{"kind":"table","scope":{"datasets":["right"],"metrics":["amount"],"parameters":params}}]
    # Fixed author explicitly supplies both independent net obligations and
    # the two real cost choices. It is not inferred from the cost question.
    cost_proposal={'choices':[{'value':value,'label':label,
        'results':[{'source_ref':'$original_message',
            'meaning':name+'独立交付全表amount账面净收益；'+meaning,
            'scope':{'datasets':[name],'metrics':['amount','coupon_cost'],'quantity':'value'}} for name in ['left','right']],
        'explicit_limit_refs':['$original_message']} for value,label,meaning in [
            ('include','扣除','扣除同表coupon_cost；两表不合并'),
            ('exclude','不扣除','不扣除coupon_cost，按同表amount原值；两表不合并')]]}
    current_proposal={'choices':[{'value':'window7','label':'10月1日至7日 对 10月8日至14日',
        'results':[{'source_ref':'$original_message','meaning':'仅比较right的amount两个七日窗口原值与差值，不再处理前两项净收益',
            'scope':{'datasets':['right'],'metrics':['amount'],'quantity':'difference',
                'parameters':{'period_a':params['period_a'],'period_b':params['period_b']}}}],
        'explicit_limit_refs':['$original_message']}]}
    class Model(_NativeProductModel):
        phase=1;cost_asked=False;window_asked=False;reconfigured=False
        def chat(self,messages,system="",**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            if is_authorization_request(kw.get('tools')):
                # Original phase1 says the common cost choice must be answered first.
                # It receives only its pending full-scope question, no execution grant.
                permitted=(('ask_user_question',) if self.phase==1 else
                    ('load_data','tool_search','start_analysis','ask_user_question','compare_periods'))
                return _s3_original_authorization(self,messages,kw['tools'],permitted=permitted)
            if self.phase==1 and not self.cost_asked:
                self.cost_asked=True;self.calls.append("ask_cost")
                source=json.loads(system.split('</accepted_answer_contract>\n',1)[1])['request_source']['message_ref']
                original=deepcopy(cost_proposal)
                for choice in original['choices']:
                    for result in choice['results']:result['source_ref']=source
                    choice['explicit_limit_refs']=[source]
                return Response(tool_calls=[ToolCall("old_cost","ask_user_question",{"question":"净收益定义是否扣除券成本？","options":[{"label":"扣除","value":"include"},{"label":"不扣除","value":"exclude"}],"confirmation_type":"metric_scope","blocking_reason":"原业务定义未明确，回答只用于本次请求。",'necessary_scope':encode(original)})])
            if self.phase==2 and not self.reconfigured:
                self.reconfigured=True;self.bind_new_business=False
                self.actions=[('start_analysis',{'datasets':['right']}),('ask_user_question',{
                    'question':'right的amount按哪两个统计窗口比较？','options':[{'label':'10月1日至7日 对 10月8日至14日','value':'window7'},{'label':'暂不确定','value':'unknown'}],
                    'confirmation_type':'time_window','blocking_reason':'当前比较窗口未确定。','necessary_scope':encode(current_proposal)}),('compare_periods',dict(self.args))]
            return super().chat(messages,system=system,**kw)
    model=Model(first_text,"right","compare_periods",{"name":"right","date_col":"day","metrics":"amount","period_a":params["period_a"],"period_b":params["period_b"]},specs,product_filters=_comparison_products("right"))
    factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    manager=factory();app=create_app();app.config["agent_manager"]=manager;sid="unbound_new_request_"+str(restart)
    raws={name:("day,amount,coupon_cost\n"+"".join(f"2026-10-{i:02d},{(10 if i<=7 else 20) if name=='left' else (30 if i<=7 else 50)},2\n" for i in range(1,15))).encode() for name in ["left","right"]}
    with app.test_client() as http:
        tickets=[http.post("/api/upload",data={"file":(io.BytesIO(raws[name]),name+".csv")},content_type="multipart/form-data").get_json() for name in ["left","right"]];model.tickets=dict(zip(["left","right"],tickets))
        first=_askq_events(http.post("/api/chat",json={"session_id":sid,"message":first_text,"uploads":tickets}));old=http.get("/api/sessions/"+sid).get_json()["active_confirmation"]
        assert old and old['confirmation_type']=='scope_confirmation' and first_text in old['question'],first
        assert {o['value'] for o in old['options']}=={'include','exclude','revise_scope'}
        original_loop=manager.get(sid);original=confirmation_runtime.confirmation_service(original_loop).get(sid,old['confirmation_id'])
        assert original.source=='host_necessary_scope.v1' and original.spec_version=='necessary_scope.v2'
        assert original.response is None and set(original.resolution_params['necessary_scope_binding']['objects'])=={'left','right'}
        payload_scope=original.resolution_params['necessary_scope']
        assert all([r['scope']['datasets'] for r in choice['results']]==[['left'],['right']] for choice in payload_scope['choices'])
        assert payload_scope['business_requirement_id']==payload_scope['requirement_id']
        assert not original_loop.context.analysis_state.active_business_requirement_id and not original_loop.context.analysis_state.analysis_plan
        assert all(not r.get('business_requirement_id') for r in original_loop.context.analysis_state.answer_requirements if r.get('request_root'))
        from data_agent.agent.request_requirements import load_confirmed_scope_requirements
        from data_agent.session.history import load_canonical_history
        assert not any(r.get('confirmed_necessary_scope') for r in load_confirmed_scope_requirements(original_loop.context.analysis_state,load_canonical_history(sid)))
        if restart:manager=factory();app.config["agent_manager"]=manager
        model.phase=2;model.content=second_text
        declare_review_original(model,original=second_text,proposals=model.specs)
        second=_askq_events(http.post("/api/chat",json={"session_id":sid,"message":second_text}));current=http.get("/api/sessions/"+sid).get_json()["active_confirmation"]
        assert current and current['confirmation_id']!=old['confirmation_id'] and current['confirmation_type']=='scope_confirmation' and second_text in current['question'],second
        assert {o['value'] for o in current['options']}=={'window7','revise_scope'}
        service=confirmation_runtime.confirmation_service(manager.get(sid));expired=service.get(sid,old["confirmation_id"])
        assert expired.status.value=="expired" and expired.response is None and expired.resolution_params==original.resolution_params
        fresh=service.get(sid,current['confirmation_id']);assert fresh.source=='host_necessary_scope.v1' and set(fresh.resolution_params['necessary_scope_binding']['objects'])=={'right'}
        assert fresh.response is None
        assert not any(r.get('confirmed_necessary_scope') for r in load_confirmed_scope_requirements(manager.get(sid).context.analysis_state,load_canonical_history(sid)))
        assert fresh.resolution_params['necessary_scope']['choices'][0]['results'][0]['scope']=={
            'datasets':['right'],'metrics':['amount'],'quantity':'difference',
            'parameters':{'period_a':params['period_a'],'period_b':params['period_b']}}
        before=list(model.calls)
        stale=_askq_events(http.post("/api/chat/resume",json={"session_id":sid,"confirmation_id":old["confirmation_id"],"expected_version":old["version"],"idempotency_key":"old_unbound_stale","user_response":"include"}));assert model.calls==before
        if restart:manager=factory();app.config["agent_manager"]=manager
        payload={"session_id":sid,"confirmation_id":current["confirmation_id"],"expected_version":current["version"],"idempotency_key":"current_bound_once","user_response":"window7"}
        final=_askq_events(http.post("/api/chat/resume",json=payload));calls=list(model.calls);replay=_askq_events(http.post("/api/chat/resume",json=payload))
        refreshed=http.get("/api/sessions/"+sid).get_json();view=http.get("/api/sessions/"+sid+"/trust").get_json()
    saved=load_session(sid);last=next((m for m in reversed(saved["messages"]) if m.get("answer_ref")),None);assert last is not None,final
    answer=read_answer(sid,last["answer_ref"]);loop=manager.get(sid)
    for events,status in [(first,"suspended"),(second,"suspended"),(stale,"failed"),(final,"completed"),(replay,"completed")]:assert [d["status"] for e,d in events if e=="turn_end"]==[status],events
    assert model.calls==calls and [name for name in calls if name!="tool_search"]==["ask_cost","start_analysis","ask_user_question","compare_periods"]
    assert len(model.authorization_requests)==2 and [r['current_request']['text'] for r in model.authorization_requests]==[first_text,second_text]
    assert answer["body"]==last["content"]==next(d["reply_content"] for e,d in final if e=="turn_end")
    # The cancelled request never acquired a business owner. Keep its
    # original root and question as history; do not invent two planner goals.
    current_roots=[r for r in answer['source_snapshot']['requirements'] if r['text']==second_text]
    assert len(current_roots)==1
    outcomes={o['requirement_id']:o['status'] for o in answer['requirement_outcomes']}
    assert outcomes[current_roots[0]['id']]=='answered'
    old_roots=[r for r in loop.context.analysis_state.answer_requirements if r.get('original_text')==first_text]
    assert len(old_roots)==1 and not old_roots[0].get('business_requirement_id')
    accepted={t["ref"] for t in answer["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"};values=[c["value"] for c in answer["source_snapshot"]["claims"] if c["id"] in accepted and _s3_original_comparison_product(c,'right',['metrics'],'table')]
    assert len(values)==1 and values[0]["amount"]["exact_aggregates"]=={"period_a":210.0,"period_b":350.0,"diff":140.0}
    assert any(c['id'] in accepted and _s3_original_comparison_product(c,'right',['metrics','amount','exact_aggregates','diff'],'measurement','difference') and c['value']==140 for c in answer['source_snapshot']['claims'])
    assert len([m for m in refreshed["messages"] if m.get("answer_ref")==last["answer_ref"]])==1 and refreshed["active_confirmation"] is None
    _s3_assert_workbench_uses_original_accepted_parts(view,answer)
    with use_agent_context(loop.context):
        identity=loop.context.workspace._publication_data_identity("right");exported=export_assistant_reply(sid,answer["body"],"md",reply_id=last["reply_id"])
    assert identity["source_origins"][0]["file_sha256"]==tickets[1]["sha256"]=="sha256:"+hashlib.sha256(raws["right"]).hexdigest()
    assert tickets[0]["sha256"]!=tickets[1]["sha256"] and exported["status"]=="exported"
    md=(cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_bytes();assert answer["body"] in md.decode("utf-8").replace("\r\n","\n")
    out=Path(os.environ.get("DATA_AGENT_S3_ASK_EVIDENCE",str(cfg.sessions_resolved/"evidence")));out.mkdir(parents=True,exist_ok=True);stem="normal_unbound_new_request_"+str(restart)
    (out/(stem+".json")).write_text(json.dumps({"raw_hex":{n:r.hex() for n,r in raws.items()},"tickets":tickets,"first_text":first_text,"second_text":second_text,"first":first,"old":old,"original":original.to_dict(),"second":second,"current":current,"expired":expired.to_dict(),"fresh":fresh.to_dict(),"stale":stale,"final":final,"replay":replay,"answer":answer,"saved":saved,"refreshed":refreshed,"view":view,"identity":identity,"state":loop.context.analysis_state.to_dict(),"calls":calls,"provider_calls":0},ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    (out/(stem+".md")).write_bytes(md)
