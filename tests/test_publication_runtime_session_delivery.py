"""Original receipt scope, accepted answers, Workbench projection, and exact delivery."""
from data_agent.agent import operation_effects
from data_agent.agent.confirmation import runtime as confirmation_runtime
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot

import hashlib
import io
import json
from pathlib import Path

import pandas as pd
import pytest

from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA

from tests.support.execution_authorization import is_authorization_request
from tests.support.publication_runtime import (
    NativeRewriteModel,
    _NativeProductModel,
    is_publication_review,
    request,
)
from tests.support.rendered_text import has_numeric_literal
from tests.support.session_publication import (
    _s3_assert_workbench_uses_original_accepted_parts,
    _s3_original_authorization,
)
from tests.test_trusted_publication_runtime import _s3_distribution_id_save
from tests.test_trusted_publication_semantics import engine


class _S3OriginalScopeProxy:
 active=None
 def chat_once(self, messages, system='', response_format=None, **kwargs):
     assert response_format == {'type': 'json_object'}
     return self.chat(messages, system=system, **kwargs)
 def chat(self,*a,**kw):return self.active.chat(*a,**kw)
 def stream_chat_structured(self,*a,**kw):return self.active.stream_chat_structured(*a,**kw)


class _S3OriginalScopeFollowup(NativeRewriteModel):
 def __init__(self,text,answer):
  super().__init__();self.text=text;self.answer=answer
 def chat(self,messages,system='',**kw):
  from tests.support.fixed_compaction import fixed_compaction_response
  _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
  if _summary_response is not None:
      return _summary_response
  if is_authorization_request(kw.get('tools')):
      # The original followup explicitly asks for exact re-delivery, no compute.
      return _s3_original_authorization(self,messages,kw['tools'],permitted=())
  if is_publication_review(system):return super().chat(messages,system,**kw)
  from data_agent.llm.client import Response,ToolCall
  view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
  slots=[slot for slot,answer in view['answer_slots'].items() if answer==self.answer]
  assert len(slots)==1,'Exact originally requested accepted answer must be offered.'
  return Response(tool_calls=[ToolCall('exact_original','rewrite_answer',dict(source_answer=slots[0],audience='plain',scope='turn',content=[]))])


def test_s3_original_e02_receipt_scope_preserved_across_five_plans_and_exact_export(engine,monkeypatch):
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.products import collect_products
 from data_agent.agent.publication.accepted_answers import read_answer
 from data_agent.agent.publication.facts import load_receipt_result
 from data_agent.agent.context import use_agent_context
 from data_agent.tools.report import export_assistant_reply
 _,cfg=engine;monkeypatch.setattr(cfg,'mcp_enabled',False);proxy=_S3OriginalScopeProxy();manager=AgentManager(client_factory=lambda **kw:proxy,auxiliary_client_factory=lambda:proxy);app=create_app();app.config['agent_manager']=manager;sid='original_receipt_scope';turns=[];first=None
 with app.test_client() as h:
  for i in range(1,6):
   name='q'+str(i);text='分析上传数据，将其命名为'+name+'；按amount降序交付全部四组记录，保留原值。';args={'name':name,'sort_by':'amount','ascending':False,'n':4,'columns':'group,amount'};params={'topn_sort_by':'amount','topn_ascending':False,'topn_n':4,'topn_columns':['group','amount'],'topn_output':'records'};model=_NativeProductModel(text,name,'top_n',args,[{'kind':'table','scope':{'datasets':[name],'metrics':['group','amount'],'parameters':params}}]);raw=('group,amount\nA,1\nB,2\nC,3\nD,'+str(999*i)+'\n').encode();ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),name+'.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;proxy.active=model;resp=h.post('/api/chat',json={'session_id':sid,'message':text,'uploads':[ticket]});events=[(x.split('\n',1)[0][7:],json.loads(x.split('\ndata: ',1)[1])) for x in resp.get_data(as_text=True).split('\n\n') if x.startswith('event:')];msg=load_session(sid)['messages'][-1];answer=read_answer(sid,msg['answer_ref']);turns.append({'name':name,'raw_hex':raw.hex(),'ticket':ticket,'events':events,'answer':answer,'calls':model.calls})
   assert len([d for k,d in events if k=='turn_end'])==1 and answer['requirement_outcomes'][-1]['status']=='answered',answer
   if i==1:first=answer['answer_id']
  text='请只重新交付原答案'+first+'的q1四组排行，不重新计算，也不引用其他来源。';proxy.active=_S3OriginalScopeFollowup(text,first);resp=h.post('/api/chat',json={'session_id':sid,'message':text});events=[(x.split('\n',1)[0][7:],json.loads(x.split('\ndata: ',1)[1])) for x in resp.get_data(as_text=True).split('\n\n') if x.startswith('event:')];refresh=h.get('/api/sessions/'+sid).get_json()
 root=cfg.sessions_resolved/sid;saved=load_session(sid);last=read_answer(sid,saved['messages'][-1]['answer_ref']);state=json.loads((root/'analysis_state.json').read_text(encoding='utf-8'));receipts=state['tool_receipts'];first_receipt=next(r for r in receipts if r['tool_name']=='top_n' and r['arguments']['name']=='q1');ctx=manager.get(sid).context
 with use_agent_context(ctx):
  direct=load_receipt_result(session_id=sid,receipt_id=first_receipt['id']);filtered=collect_products(ctx.analysis_state,sid,receipt_ids={first_receipt['id']});ambiguous=export_assistant_reply(sid,last['body'],'md');md=export_assistant_reply(sid,last['body'],'md',reply_id=saved['messages'][-1]['reply_id'])
 with app.test_client() as h:
  api_content=h.post('/api/sessions/'+sid+'/export-reply',json={'content':last['body'],'format':'md'});api_id=h.post('/api/sessions/'+sid+'/export-reply',json={'reply_id':saved['messages'][-1]['reply_id'],'format':'md'})
 import os
 O=Path(os.environ.get('DATA_AGENT_S3_ORIGINAL_SCOPE_EVIDENCE',str(cfg.sessions_resolved/'scope_evidence')));O.mkdir(parents=True,exist_ok=True)
 with (O/'before-export-assert.json').open('x',encoding='utf-8') as f:json.dump({'answer':last,'state':state,'direct':md,'ambiguous':ambiguous,'api_content':{'status':api_content.status_code,'body':api_content.get_json()},'api_id':{'status':api_id.status_code,'body':api_id.get_json()},'session_dir':str(root),'turns':turns,'filtered_claims':filtered[0],'first_receipt':first_receipt,'provider_calls':0},f,ensure_ascii=False,indent=2,default=str)
 assert ambiguous['error_type']=='ambiguous_reply' and api_content.status_code==400 and api_content.get_json()['error_type']=='ambiguous_reply'
 assert 'artifact_path' in md and api_id.status_code==200
 mdpath=root/'reports'/md['artifact_path'].split('/')[-1]
 with (O/'actual.md').open('xb') as f:f.write(mdpath.read_bytes())
 with (O/'actual.json').open('x',encoding='utf-8') as f:json.dump({'turns':turns,'followup':{'text':text,'events':events,'refresh':refresh,'answer':last},'state':state,'first_receipt':first_receipt,'direct_result':direct[2],'filtered_claims':filtered[0],'session_dir':str(root),'md':md,'provider_calls':0},f,ensure_ascii=False,indent=2,default=str)
 assert len({r['plan_id'] for r in receipts if r.get('plan_id')})==5
 assert all(r['arguments'].get('name')!='q1' for r in receipts[-4:])
 assert all(c['basis_refs'][0]['receipt_id']==first_receipt['id'] for c in filtered[0]) and filtered[0]
 admitted={x['ref'] for x in last['render_trace'] if x['kind']=='claim' and x['disposition']=='accepted'};claims=[c for c in last['source_snapshot']['claims'] if c['id'] in admitted];assert claims and all(c['scope']['dataset']=='q1' for c in claims)
 assert '| D | 999 |' in last['body'] and not has_numeric_literal(last['body'], '1998') and all(c['value']!=4995 for c in claims)
 assert all(o['status']=='answered' for o in last['requirement_outcomes'])
 assert last['body'] in mdpath.read_text(encoding='utf-8')
 idpath=cfg.sessions_resolved.parent/api_id.get_json()['artifact_path']
 assert last['body'] in idpath.read_text(encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
def test_distribution_business_table_actual_direct_and_registry(engine,route):
 from data_agent.tools.registry import registry
 from data_agent.tools.eda import distribution_analysis
 from data_agent.agent.publication.contracts import encode
 loop,cfg=engine;loop.context.workspace.add('orders',pd.DataFrame({'amount':[1.,2.,3.,4.]}));scope={'datasets':['orders'],'metrics':['amount']};request(loop,'交付amount完整分布统计',{'kind':'table','scope':scope});args={'name':'orders','columns':'amount'}
 binding=operation_effects.capture_execution_binding(loop, 'distribution_analysis',args);plan=loop.context.analysis_state.analysis_plan;step=plan['method_plan'][0];binding.update(plan_id=plan['id'],plan_sha256=plan['plan_sha256'],step_id=step['step_id'],requirement_ids=step['requirement_ids'],required_delivery_ids=[d['id'] for d in step['required_deliveries']])
 result=registry.execute('distribution_analysis',args) if route=='registry' else distribution_analysis(**args);text=result.summary if hasattr(result,'summary') else result;data=result.data if hasattr(result,'data') and result.data else json.loads(text);loop._record_turn_tool_result('distribution_analysis',text,args,'display_'+route,data,execution_binding=binding);host=component_snapshot(loop);body,error=component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[]})).get('sections', []));a=loop._accepted_answer;table=next(c for c in a['source_snapshot']['claims'] if c['basis_refs'][0]['result_path']==['amount']);_s3_distribution_id_save("distribution_"+route,{'tool_result':data,'answer':a,'body':body,'source_table':table,'raw_structure_visible':'"quantile_interpolation"' in body and '"normality_test"' in body,'provider_calls':0,'display_implemented':True})
 assert error is None and table['value']['mean']==2.5 and [table['value']['quantiles'][k] for k in ['min','25%','50%','75%','max']]==[1.,1.75,2.5,3.25,4.]
 assert '"quantile_interpolation"' not in body and '"normality_test"' not in body
 assert '总体标准差' in body and '1.75' in body and '0.9718770585603881' in body and '未拒绝正态性' in body


@pytest.mark.parametrize("conclusion,p_value,expected",[("not_rejected",0.9718770585603881,"未拒绝正态性"),("rejected",0.000000123456789012345,"拒绝正态性"),("unknown",None,"未知")])
def test_distribution_business_table_precision_unknown_and_literal_cells(conclusion,p_value,expected):
 from data_agent.agent.publication.renderer import _business_table
 from data_agent.tools.report import _markdown_to_html
 value={"count":4,"mean":0.423456789012345,"std":1.118,"skewness":0.,"kurtosis":-1.36,
        "quantiles":{"min":None,"25%":1.75,"50%":2.5,"75%":3.25,"max":4.},
        "quantile_interpolation":"linear","observation":{"source_rows":5,"count":4,"missing_count":0,"excluded_nonfinite":1},
        "normality_test":{"conclusion":conclusion,"p_value":p_value,"reason":"未知原因|<script>bad()</script>" if p_value is None else ""}}
 claim={"label":"amount|<img src=x onerror=ops>","target":{"tool":"distribution_analysis","business_product":{"kind":"table","parameters":{},"metrics":["amount"]}},"value":value}
 body=_business_table(claim,());html=_markdown_to_html(body)
 assert "0.423456789012345" in body and expected in body
 assert "<table>" in html and "<script>" not in html and "<img " not in html
 assert "amount" in html and "onerror=ops" in html
 if p_value is None:assert "未知原因" in body and "未知" in body
 else:assert str(p_value) in body


def test_s3_normal_workbench_eight_facts_and_pending_gap_keep_one_accepted_answer(engine):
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
    _,cfg=engine
    requested="报告记录数及amount的唯一值数、最小值、最大值、合计、均值、中位数、样本标准差"
    missing="判断这些观测能否证明促销增量"
    content="加载上传数据并将其命名为experiment；"+requested+"；"+missing+"。"
    expected={"rows":3,"unique_values":3,"min":10,"max":30,"sum":60,"mean":20,"50%":20,"std":10}
    specs=[{"kind":"measurement","scope":{"datasets":["experiment"],"quantity":q,**({"metrics":["amount"]} if q!="rows" else {})}} for q in expected]
    class Model(_NativeProductModel):
        def chat(self,messages,system='',tools=None,**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            response=super().chat(messages,system=system,tools=tools,**kw)
            if not is_publication_review(system) and response.tool_calls and response.tool_calls[0].name=='submit_answer':
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                selected=[slot for slot,p in view['product_slots'].items() if p['kind']=='claim' and p.get('target',{}).get('tool')=='describe_dataset' and p['target'].get('statistic') in expected]
                assert len(selected)==8
                response.tool_calls[0].arguments['products']=selected
            return response
    model=Model(content,'experiment','describe_dataset',{'name':'experiment'},specs,expected_result_available=False,
        terminal_content=[{'purpose':'limitation','text':'促销增量缺少对照，不能由这些原观测证明，仍未完成。'}],authorization_permissions=('load_data', 'tool_search', 'start_analysis', 'describe_dataset'))
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config["agent_manager"]=manager
    sid="workbench_eight";raw=b"amount\n10\n20\n30\n"
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(raw),"experiment.csv")},content_type="multipart/form-data").get_json();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        refreshed=http.get("/api/sessions/"+sid).get_json();view=http.get("/api/sessions/"+sid+"/trust").get_json()
    saved=load_session(sid);last=saved["messages"][-1];answer=read_answer(sid,last["answer_ref"]);loop=manager.get(sid)
    _s3_assert_workbench_uses_original_accepted_parts(view, answer)
    out=Path(os.environ.get("DATA_AGENT_S3_ASK_EVIDENCE",str(cfg.sessions_resolved/"evidence")));out.mkdir(parents=True,exist_ok=True)
    with use_agent_context(loop.context):
        exports={fmt:export_assistant_reply(sid,answer["body"],fmt,reply_id=last["reply_id"]) for fmt in ["md","html"]}
    (out/"normal_workbench_eight.json").write_text(json.dumps({"raw_hex":raw.hex(),"ticket":ticket,"events":events,"view":view,"saved":saved,"refreshed":refreshed,"answer":answer,"state":loop.context.analysis_state.to_dict(),"exports":exports,"provider_calls":0},ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    wb=view["workbench"];assert wb["verified_total"]==len(wb["verified_conclusions"])==8
    accepted={t["ref"] for t in answer["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"}
    values={c["target"]["statistic"]:c["value"] for c in answer["source_snapshot"]["claims"] if c["id"] in accepted}
    assert values==expected
    assert len(wb["pending_findings"])==1
    pending=wb["pending_findings"][0];assert missing in pending["claim"] and pending["status_label"]=="部分完成"
    assert pending["basis"] and not pending["basis"].startswith("ans_") and pending["gap"] and pending["next_step"]
    assert pending["id"] not in {c["id"] for c in wb["verified_conclusions"]}
    ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed"
    assert answer["body"]==last["content"]==ends[0]["reply_content"]
    assert next(m for m in reversed(refreshed["messages"]) if m.get("reply_id")==last["reply_id"])["content"]==answer["body"]
    for fmt,result in exports.items():
        assert result["status"]=="exported"
        (out/("normal_workbench_eight."+fmt)).write_bytes((cfg.sessions_resolved/sid/"reports"/result["artifact_path"].split("/")[-1]).read_bytes())


@pytest.mark.parametrize("multi",[False,True])
@pytest.mark.parametrize("ambient",["none","other_session"])
def test_s3_normal_cli_original_values_in_owned_context_plan_save_refresh_export(tmp_path,monkeypatch,multi,ambient):
    import os
    from pathlib import Path
    from contextlib import nullcontext
    import data_agent.session.task_manager as tasks
    import data_agent.tools.interaction as ui
    from data_agent.tools import discover_tools
    from data_agent.config import get_config
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context,get_current_context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    discover_tools();cfg=get_config()
    from data_agent.tools.task_tools import task_manager as workflow_manager
    assert workflow_manager is tasks.task_manager, "test fixture must use the original single task owner"
    monkeypatch.setattr(cfg,"sessions_dir",tmp_path/"sessions");monkeypatch.setattr(cfg,"workspace_dir",tmp_path/"workspace")
    monkeypatch.setattr(cfg,"mcp_enabled",False);monkeypatch.setattr(cfg,"skill_auto_discover",False)
    monkeypatch.setattr(tasks.task_manager,"_dir",tmp_path/"tasks");monkeypatch.setattr(tasks.task_manager,"_next_id_val",0)
    raw=b"amount,orders\n10,1\n20,2\n30,3\n";source=cfg.workspace_resolved/"inbox"/"experiment.csv";source.parent.mkdir(parents=True);source.write_bytes(raw)
    content="载入experiment.csv为experiment，按我随后选择的字段计算合计。"
    chosen=["amount","orders"] if multi else ["amount"]
    specs=[{"kind":"measurement","scope":{"datasets":["experiment"],"metrics":[column],"quantity":"sum"}} for column in chosen]
    question={'question':'需要哪几个字段的合计？','options':[{'label':'销售金额','value':'amount'},{'label':'订单数','value':'orders'}],
        'multi_select':multi,'confirmation_type':'metric_scope','blocking_reason':'所选字段决定本次合计的对象。'}
    model=_NativeProductModel(content,'experiment','describe_dataset',{'name':'experiment'},specs,
        [('load_data',{'source':'experiment.csv','name':'experiment'}),('start_analysis',{'datasets':['experiment']}),
         ('ask_user_question',question),('quick_profile',{'name':'experiment'})],
        necessary_scope_proposal={'multi_select':multi,'choices':[
            {'value':'amount','label':'销售金额', 'results':[{'source_ref':'$original_message','meaning':'amount列的实际合计',
                'scope':{'datasets':['experiment'],'metrics':['amount'],'quantity':'sum'}}], 'explicit_limit_refs':[]},
            {'value':'orders','label':'订单数', 'results':[{'source_ref':'$original_message','meaning':'orders列的实际合计',
                'scope':{'datasets':['experiment'],'metrics':['orders'],'quantity':'sum'}}], 'explicit_limit_refs':[]}]},
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'experiment','statistic':'sum','metric':column} for column in chosen])
    sid="normal_cli_"+str(multi)+"_"+ambient
    loop=AgentLoop(client=model,auxiliary_llm_client=model,session_id=sid)
    other=AgentLoop(client=None,session_id="unrelated_ambient") if ambient=="other_session" else None
    monkeypatch.setattr(ui,"_robust_input",lambda *a,**kw:"1,2" if multi else "1")
    with use_agent_context(other.context) if other else nullcontext():
        original_context=get_current_context();reply=loop.run_turn(content)
        assert get_current_context() is original_context
    saved=load_session(sid);last=next((m for m in reversed(saved["messages"]) if m.get("answer_ref")),None)
    assert last is not None,{"reply":reply,"calls":model.calls}
    answer=read_answer(sid,last["answer_ref"])
    records=confirmation_runtime.confirmation_service(loop)._store(sid).load_records();assert len(records)==1
    record=next(iter(records.values()));assert record.response==(["amount","orders"] if multi else "amount") and record.status.value=="resolved"
    assert record.resolution_params["necessary_scope_binding"]["session_id"]==sid
    assert reply==last["content"]==answer["body"] and all(o["status"]=="answered" for o in answer["requirement_outcomes"])
    assert [name for name in model.calls if name!="tool_search"]==["load_data","start_analysis","ask_user_question","quick_profile","describe_dataset"]
    accepted={t["ref"] for t in answer["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"}
    assert sorted(c["value"] for c in answer["source_snapshot"]["claims"] if c["id"] in accepted)==([6,60] if multi else [60])
    app=create_app();app.config["agent_manager"]=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    with app.test_client() as http:
        refreshed=http.get("/api/sessions/"+sid).get_json();view=http.get("/api/sessions/"+sid+"/trust").get_json()
    published=[m for m in refreshed["messages"] if m.get("answer_ref")==last["answer_ref"]];assert len(published)==1 and published[0]["content"]==answer["body"]
    assert refreshed["active_confirmation"] is None
    _s3_assert_workbench_uses_original_accepted_parts(view,answer)
    with use_agent_context(loop.context):
        identity=loop.context.workspace._publication_data_identity("experiment")
        exported=export_assistant_reply(sid,answer["body"],"md",reply_id=last["reply_id"])
    assert identity["source_origins"][0]["file_sha256"]=="sha256:"+hashlib.sha256(raw).hexdigest()
    assert exported["status"]=="exported"
    md=(cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_bytes();assert answer["body"] in md.decode("utf-8").replace("\r\n","\n")
    out=Path(os.environ.get("DATA_AGENT_S3_ASK_EVIDENCE",str(tmp_path/"evidence")));out.mkdir(parents=True,exist_ok=True);stem="normal_cli_"+str(multi)+"_"+ambient
    (out/(stem+".json")).write_text(json.dumps({"raw_hex":raw.hex(),"answer":answer,"saved":saved,"refreshed":refreshed,"view":view,"identity":identity,"record":record.to_dict(),"state":loop.context.analysis_state.to_dict(),"calls":model.calls,"provider_calls":0},ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    (out/(stem+".md")).write_bytes(md)
