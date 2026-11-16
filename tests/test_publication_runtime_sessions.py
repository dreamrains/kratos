from tests.support.publication_runtime import is_publication_review
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from tests.support.publication_runtime import audit_execution_errors
from tests.support.publication_runtime import published_refs
from tests.support.rendered_text import has_numeric_literal
from tests.test_trusted_publication_semantics import engine
"""Publication contract tests: sessions. Shared fixtures have one owner."""
from copy import deepcopy
from data_agent.agent import compact
from data_agent.agent.publication.contracts import encode
from pathlib import Path
from tests.test_trusted_publication_semantics import execute
import hashlib
import io
import json
import os
import pandas as pd
import pytest
from tests.support.publication_runtime import _NativeProductModel, draft, request
from tests.support.execution_authorization import is_authorization_request, authorization_response
from tests.support.publication_runtime import read_sse_events as _askq_events
from tests.test_trusted_publication_runtime import _s3_distribution_id_save

def _s3_original_authorization(model,messages,tools,*,permitted):
    """A named original-input oracle on the real independent typed call."""
    assert is_authorization_request(tools)
    value=json.loads(messages[-1]['content'])
    if value['schema']=='request_execution_authorization.v3':
        assert value['proposed_actions'].keys()==value['tool_catalog'].keys()
        assert all(item['name']==value['tool_catalog'][slot]['name']
                   for slot,item in value['proposed_actions'].items())
    else:
        assert value['schema']=='request_execution_authorization.v2'
    model.authorization_requests.append(deepcopy(value))
    return authorization_response(value,permitted=permitted)


class _S3OriginalScopeProxy:
 active=None
 def chat_once(self, messages, system='', response_format=None, **kwargs):
     assert response_format == {'type': 'json_object'}
     return self.chat(messages, system=system, **kwargs)
 def chat(self,*a,**kw):return self.active.chat(*a,**kw)
 def stream_chat_structured(self,*a,**kw):return self.active.stream_chat_structured(*a,**kw)


from tests.support.publication_runtime import NativeRewriteModel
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
 from data_agent.agent.publication.runtime import read_answer,collect_products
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


def _s3_original_comparison_product(claim,dataset,path,kind,quantity=None):
 """Locate the original native product by its actual receipt and result path."""
 target=claim.get('target',{});product=target.get('business_product',{});basis=claim.get('basis_refs',[])
 return (target.get('tool')=='compare_periods' and target.get('dataset')==dataset
     and claim.get('scope',{}).get('dataset')==dataset and len(basis)==1
     and basis[0].get('tool_name')=='compare_periods' and basis[0].get('result_path')==path
     and product.get('kind')==kind and product.get('metrics')==['amount']
     and product.get('parameters',{}).get('comparison_output')==('comparison' if kind=='table' else 'measurement')
     and (quantity is None or product.get('quantity')==quantity))


def _comparison_products(dataset):
 return [{'kind':'claim','tool':'compare_periods','dataset':dataset,'product_kind':'table',
          'parameters':{'comparison_output':'comparison'}}]


def _s3_budget_evidence(cfg):
 p=Path(os.environ.get('DATA_AGENT_S3_ORIGINAL_BUDGET_EVIDENCE',str(cfg.sessions_resolved/'budget_evidence')));p.mkdir(parents=True,exist_ok=True);return p


def _s3_budget_output(cfg,name,value,*,model=None):
 if model is not None:
  # Old requests are main-call input-budget observations. Preserve them and
  # report the new front call and original once review as separate actual
  # fixture invocations, including their combined observed physical count.
  assert len(model.authorization_requests)==1
  counts={'authorization':len(model.authorization_requests),'main':len(model.requests),'review':len(model.audit_requests)}
  value=dict(value,authorization_requests=model.authorization_requests,audit_requests=model.audit_requests,
      llm_calls_by_purpose=counts,observed_physical_llm_calls=sum(counts.values()))
 with (_s3_budget_evidence(cfg)/(name+'.json')).open('x',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2,default=str)


class _S3OriginalBudgetModel(_NativeProductModel):
 def __init__(self,*a,**kw):
  # These fixed authors request original upload statistics/ranking/details;
  # this list comes from that input family, never products or audit outcomes.
  kw.setdefault('authorization_permissions',('load_data','tool_search','start_analysis','describe_dataset','top_n','read_file'))
  super().__init__(*a,**kw);self.requests=[]
 def chat(self,messages,system='',tools=None,**kw):
  if '<accepted_answer_contract>' in system:self.observe(messages,system,tools)
  return super().chat(messages,system=system,tools=tools,**kw)
 def observe(self,messages,system,tools):
  from data_agent.llm.request_policy import resolve_request_budget
  from data_agent.config import get_config
  from data_agent.llm.client import _convert_tools
  c=get_config();v=json.loads(system.split('</accepted_answer_contract>\n',1)[1]);pol=resolve_request_budget(c.model_id,c,c.max_tokens)
  names={(t.get('function') or t)['name'] for t in tools or []}
  self.requests.append({'view':v,'tools_closed':not names or names<={'submit_answer','rewrite_answer'},'offered_tools':sorted(names),'budget':pol.estimate([{'role':'system','content':system}]+messages,_convert_tools(tools) if tools else None)})


@pytest.mark.parametrize('mode',['soft','hard'])
def test_s3_original_e05_normal_large(engine,monkeypatch,mode):
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.runtime import read_answer
 _,cfg=engine
 monkeypatch.setattr(cfg,'mcp_enabled',False);monkeypatch.setattr(cfg,'model_context_tokens',1000000);monkeypatch.setattr(cfg,'model_max_input_tokens',884000 if mode=='soft' else 120000);monkeypatch.setattr(cfg,'model_max_output_tokens',16000);monkeypatch.setattr(cfg,'max_tokens',16000)
 name='experiment';n=3000;text='分析上传数据，将其命名为experiment；按amount降序交付全部3000条amount和label记录，保持完整尾部和原值。'+('并解释排行含义。' if mode=='hard' else '不添加解释。')
 args={'name':name,'sort_by':'amount','ascending':False,'n':n,'columns':'amount,label'};params={'topn_sort_by':'amount','topn_ascending':False,'topn_n':n,'topn_columns':['amount','label'],'topn_output':'records'}
 model=_S3OriginalBudgetModel(text,name,'top_n',args,[{'kind':'table','scope':{'datasets':[name],'metrics':['amount','label'],'parameters':params}}]);model.explain=mode=='hard';manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;sid='original_e05_'+mode
 raw=('amount,label\n'+''.join(str(i)+','+'字段'*30+str(i)+'\n' for i in range(n))).encode()
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;resp=h.post('/api/chat',json={'session_id':sid,'message':text,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in resp.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=h.get('/api/sessions/'+sid).get_json()
 saved=load_session(sid);msg=saved['messages'][-1];answer=read_answer(sid,msg['answer_ref']) if msg.get('answer_ref') else None
 _s3_budget_output(cfg,'normal_'+mode,{'requests':model.requests,'calls':model.calls,'events':events,'saved':saved,'answer':answer,'ticket':ticket,'raw_sha256':hashlib.sha256(raw).hexdigest(),'session_dir':str(cfg.sessions_resolved/sid),'provider_calls':0,'refresh':refresh},model=model)
 assert answer is not None,events
 assert [name for name in model.calls if name!="tool_search"]==["start_analysis",'top_n']
 assert all(x['budget']['tokens']<=x['budget']['input_allowance'] for x in model.requests)
 final=model.requests[-1]['view'];assert bool(final.get('model_view_issue'))==(mode=='hard'),[(len(x['view'].get('claims',[])),x['budget']['tokens'],x['view'].get('model_view_issue')) for x in model.requests]
 claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim')];rows=next(c['value'] for c in claims if isinstance(c['value'],list));assert len(rows)==n and rows[0]['amount']==2999 and rows[-1]['amount']==0
 assert '| 2999 |' in answer['body'] and '| 0 |' in answer['body']
 if mode=='soft':assert final['model_view_budget']['expanded_past_soft_target']
 else:assert answer['requirement_outcomes'][0]['status']=='partial' and '预算' in answer['requirement_outcomes'][0]['reason']


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('fault',['none','hash','tail'])
def test_s3_original_e05_reference_cross_interface(engine,route,fault):
 import pandas as pd
 from data_agent.agent.publication.runtime import model_publication_context
 from tests.support.publication_runtime import snapshot_for_turn
 from data_agent.tools.registry import registry
 from data_agent.tools.file_ops import read_file
 from tests.support.publication_runtime import native_operation_request,native_tool_receipt
 from tests.support.publication_runtime import publication_prompt
 loop,cfg=engine;frame=pd.DataFrame({'amount':range(3000),'label':['row-'+str(i) for i in range(3000)]});loop.context.workspace.add('orders',frame)
 assert loop.context.workspace.persist_dataset(loop.session_id,'orders');loop.context.workspace.save_meta(loop.session_id)
 native_operation_request(loop,'报告全部条数',['interpret_dataset','start_analysis','top_n'])
 from tests.test_native_business_contracts import seed
 seed(loop)
 native_tool_receipt(loop,'automatic','start_analysis',{'datasets':['orders']})
 rid,_=native_tool_receipt(loop,'automatic','top_n',{'name':'orders','n':3000})
 host=snapshot_for_turn(loop);before=host.as_dict();v=json.loads(publication_prompt(loop).split('</accepted_answer_contract>\n',1)[1])
 d=next(x for x in v['product_details'] if x['receipt_id']==rid);fp=cfg.sessions_resolved/loop.session_id/d['result_ref'];raw=fp.read_bytes();digest=hashlib.sha256(raw).hexdigest();args={'path':d['result_ref'],'expected_sha256':d['file_sha256'],'offset':0}
 if fault=='hash':args['expected_sha256']='0'*64
 if fault=='tail':fp.write_bytes(raw+b'changed')
 pages=[];offsets=[]
 for _ in range(1000):
  r=registry.execute('read_file',args) if route=='registry' else read_file(**args);s=r.summary if hasattr(r,'summary') else r
  if s.startswith('Error:') or (hasattr(r,'data') and isinstance(r.data,dict) and r.data.get('error')):break
  page=json.loads(s);pages.append(page);offsets.append(page['offset'])
  if page['next_offset'] is None:break
  args['offset']=page['next_offset']
 else:raise AssertionError('unbounded read')
 _s3_budget_output(cfg,'cross_'+route+'_'+fault,{'view':v,'host':before,'reference':d,'physical_sha256':digest,'raw_hex':raw.hex(),'pages':pages,'error':s if fault!='none' else None,'provider_calls':0})
 if fault!='none':assert not pages and 'file_changed' in s
 else:
  restored=''.join(p['content'] for p in pages);assert restored==raw.decode().replace('\r\n','\n');detail=json.loads(restored);assert len(detail['records'])==3000 and detail['records'][-1]['amount']==0;assert all(p['sha256']==digest for p in pages)
 assert host.as_dict()==before


class _S3OriginalReferenceModel(_S3OriginalBudgetModel):
 def __init__(self,*a,fault=False,**kw):super().__init__(*a,**kw);self.read_step=0;self.pages=[];self.reference=None;self.fault=fault
 def chat(self,messages,system='',tools=None,**kw):
  from data_agent.llm.client import Response,ToolCall
  main='<accepted_answer_contract>' in system
  v=json.loads(system.split('</accepted_answer_contract>\n',1)[1]) if main else {}
  if main and not self.actions and self.read_step<2:
   self.observe(messages,system,tools)
   offered={(t['function'] if 'function' in t else t)['name'] for t in tools or []}
   if 'read_file' not in offered:
    self.calls.append('tool_search')
    return Response(tool_calls=[ToolCall('e05_search','tool_search',{'keyword':'read_file'})])
   if self.read_step==0:
    self.reference=v['product_details'][-1];args={'path':self.reference['result_ref'],'expected_sha256':self.reference['file_sha256'],'offset':0}
   else:
    page=json.JSONDecoder().raw_decode(next(m['content'] for m in reversed(messages) if m.get('role')=='tool'))[0]
    self.pages.append(page);args={'path':self.reference['result_ref'],'expected_sha256':('0'*64 if self.fault else self.reference['file_sha256']),'offset':max(0,page['total_chars']-2000)}
   self.read_step+=1;self.calls.append('read_file')
   return Response(tool_calls=[ToolCall('e05_read_'+str(self.read_step),'read_file',args)])
  if main and self.read_step==2 and not getattr(self,'read_done',False):
   self.read_done=True
   page=json.JSONDecoder().raw_decode(next(m['content'] for m in reversed(messages) if m.get('role')=='tool'))[0]
   self.pages.append(page)
   if self.fault:
    # This execution error ends its owned turn; no accepted replacement is
    # manufactured. The public failure itself is asserted by the test.
    raise AssertionError('Failed original-read turn must already have stopped.')
  response=super().chat(messages,system=system,tools=tools,**kw)
  if main and response.tool_calls[0].name=='submit_answer':
   response.tool_calls[0].arguments['products']=[slot for slot,p in v['product_slots'].items()
    if p.get('target',{}).get('business_product',{}).get('parameters',{}).get('topn_output')=='n']
  return response


@pytest.mark.parametrize('fault',[False,True])
def test_s3_original_e05_normal_original_detail_read(engine,monkeypatch,fault):
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.runtime import read_answer
 _,cfg=engine;monkeypatch.setattr(cfg,'mcp_enabled',False);monkeypatch.setattr(cfg,'model_context_tokens',1000000);monkeypatch.setattr(cfg,'model_max_input_tokens',884000);monkeypatch.setattr(cfg,'model_max_output_tokens',16000);monkeypatch.setattr(cfg,'max_tokens',16000)
 text='分析上传数据，将其命名为experiment；只报告按amount降序排行的返回记录条数，n=3000，不展示排行明细，不解释。';params={'topn_sort_by':'amount','topn_ascending':False,'topn_n':3000,'topn_columns':['amount','label'],'topn_output':'n'};model=_S3OriginalReferenceModel(text,'experiment','top_n',{'name':'experiment','n':3000,'sort_by':'amount','ascending':False,'columns':'amount,label'},[{'kind':'measurement','scope':{'datasets':['experiment'],'metrics':['amount','label'],'quantity':'count','parameters':params}}],fault=fault);manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;sid='original_e05_reference_'+str(fault);raw=('amount,label\n'+''.join(str(i)+',row-'+str(i)+'\n' for i in range(3000))).encode()
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;resp=h.post('/api/chat',json={'session_id':sid,'message':text,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in resp.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
 saved=load_session(sid);msg=saved['messages'][-1];answer=read_answer(sid,msg['answer_ref']) if msg.get('answer_ref') else None
 _s3_budget_output(cfg,'normal_reference_'+str(fault),{'requests':model.requests,'calls':model.calls,'pages':model.pages,'reference':model.reference,'events':events,'saved':saved,'answer':answer,'ticket':ticket,'raw_sha256':hashlib.sha256(raw).hexdigest(),'session_dir':str(cfg.sessions_resolved/sid),'provider_calls':0},model=model)
 if fault:
  assert answer is None and [d['status'] for e,d in events if e=='turn_end']==['failed'],events
  assert 'file_changed' in audit_execution_errors(manager.get(sid).messages)
  assert not any('file_changed' in str(d.get('execution_notice','')) for e,d in events if e=='turn_end')
  assert [name for name in model.calls if name!="tool_search"]==["start_analysis",'top_n','read_file','read_file']
  return
 assert answer is not None,events
 assert [name for name in model.calls if name!="tool_search"]==["start_analysis",'top_n','read_file','read_file'] and len(model.pages)==2,events
 assert '3000' in answer['body'] and 'row-0' not in answer['body']
 if fault:assert 'file_changed' in encode(model.pages[-1])
 else:assert 'row-0' in model.pages[-1]['content'] and model.pages[-1]['sha256']==model.reference['file_sha256']


@pytest.mark.parametrize('change',['new_receipt','tamper','missing'])
def test_s3_original_e09_cached_publication_refreshes_exact_evidence(engine,change):
 from tests.support.publication_runtime import snapshot_for_turn
 from tests.support.publication_runtime import publish, commit
 from data_agent.session.history import load_canonical_history
 from data_agent.agent.publication.contracts import PreparedDraft,ContractError
 from tests.support.publication_runtime import PublicationService
 loop,cfg=engine;request(loop,'报告当前真实行数',{'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}});rid,_=execute(loop,'describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]});first=snapshot_for_turn(loop);before=first.as_dict();old_service=PublicationService(first);loop._publication_service=old_service;assert not getattr(loop,"_publication_audit_used",False)
 receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid);path=cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path'];physical=path.read_bytes()
 if change=='new_receipt':execute(loop,'describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})
 elif change=='tamper':path.write_bytes(physical+b'changed')
 else:path.unlink()
 second=snapshot_for_turn(loop);assert second.digest!=first.digest and first.as_dict()==before
 with pytest.raises(ContractError) as stale:publish(loop,PreparedDraft(draft(first),first.digest))
 reason={"code":stale.value.code,"reason":str(stale.value)};assert stale.value.code=="request_terminal_draft"
 second=snapshot_for_turn(loop)  # Recheck after rejected issued identity; no second review budget is granted.
 body,error=publish(loop,draft(second));assert error is None;answer=loop._accepted_answer;assert loop._publication_service is not old_service
 assert answer['source_snapshot']==second.as_dict() and answer['snapshot_digest']==second.digest
 assert commit(loop,{'role':'assistant'},body) is None
 saved=load_canonical_history(loop.session_id)
 _s3_budget_output(cfg,'cache_'+change,{'before':before,'first_digest':first.digest,'after':second.as_dict(),'answer':answer,'saved':saved.messages,'old_draft_rejection':reason,'source_path':str(path),'source_preimage_hex':physical.hex(),'provider_calls':0})
 if change=='new_receipt':assert answer['requirement_outcomes'][0]['status']=='answered' and len(second.as_dict()['claims'])>len(before['claims'])
 else:assert not second.as_dict()['claims'] and answer['requirement_outcomes'][0]['status'] in {'not_computed','evidence_insufficient'} and '已完成' not in body


@pytest.mark.parametrize('change',['tamper','missing'])
def test_s3_original_e09_normal_app_late_evidence_change_cannot_commit_old_package(engine,monkeypatch,change):
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.runtime import read_answer
 from data_agent.agent.publication import runtime
 _,cfg=engine;monkeypatch.setattr(cfg,'mcp_enabled',False)
 text='分析上传数据，将其命名为experiment；按amount降序交付全部四组原值。';params={'topn_sort_by':'amount','topn_ascending':False,'topn_n':4,'topn_columns':['group','amount'],'topn_output':'records'};model=_S3OriginalBudgetModel(text,'experiment','top_n',{'name':'experiment','n':4,'sort_by':'amount','ascending':False,'columns':'group,amount'},[{'kind':'table','scope':{'datasets':['experiment'],'metrics':['group','amount'],'parameters':params}}]);manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;sid='original_e09_'+change;seen=[];original=runtime.publish
 def late(loop,raw):
  if loop.session_id==sid and not seen:
   seen.append({'raw':raw,'issued_snapshot':loop._publication_runtime[1].as_dict(),'issued_digest':loop._publication_runtime[1].digest});receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='top_n');path=cfg.sessions_resolved/sid/receipt['detail_ref']['path'];seen[0]['path']=str(path);seen[0]['preimage_hex']=path.read_bytes().hex()
   if change=='tamper':path.write_bytes(path.read_bytes()+b'changed')
   else:path.unlink()
  try:return original(loop,raw)
  except runtime.ContractError as exc:
   seen[0]['failure_code']=exc.code;seen[0]['failure_reason']=str(exc);raise
 monkeypatch.setattr(runtime,'publish',late)
 raw=b'group,amount\nA,1\nB,2\nC,3\nD,999\n'
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;resp=h.post('/api/chat',json={'session_id':sid,'message':text,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in resp.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=h.get('/api/sessions/'+sid).get_json()
 saved=load_session(sid);last=saved['messages'][-1];answer=read_answer(sid,last['answer_ref']) if last.get('answer_ref') else None
 _s3_budget_output(cfg,'normal_cache_'+change,{'fault':seen,'calls':model.calls,'requests':model.requests,'events':events,'saved':saved,'refresh':refresh,'answer':answer,'provider_calls':0},model=model)
 assert answer is None and len(seen)==1 and [name for name in model.calls if name!='tool_search']==['start_analysis','top_n'],events
 assert [d['status'] for k,d in events if k=='turn_end']==['failed']
 assert not any(m.get('answer_ref') for m in saved['messages'])
 assert not any('| D | 999 |' in str(d.get('text','')) for k,d in events if k=='text_delta')
 loop=manager.get(sid)
 assert seen[0]['failure_code']=='request_terminal_draft' and 'stale_terminal_products' in seen[0]['failure_reason']
 assert not loop.context.analysis_state.accepted_answers


def _s3_compact_integrity_evidence(cfg):
 import os
 p=Path(os.environ.get('DATA_AGENT_S3_COMPACT_INTEGRITY_EVIDENCE',str(cfg.sessions_resolved/'compact_integrity_evidence')));p.mkdir(parents=True,exist_ok=True);return p


def _s3_compact_integrity_output(cfg,name,data):
 with (_s3_compact_integrity_evidence(cfg)/(name+'.json')).open('x',encoding='utf-8') as f:json.dump(data,f,ensure_ascii=False,indent=2,default=str)


@pytest.mark.parametrize('mode',['large','micro','wrapper'])
def test_s3_original_e07_existing_unverified_original_not_claimed_or_deleted(engine,monkeypatch,mode):
 from data_agent.tools.registry import ToolResult
 from types import SimpleNamespace
 import data_agent.agent.loop as lm
 loop,cfg=engine;content='original\n'+'x'*20000+'\nD=999';path=compact._content_addressed_path(compact._session_tool_outputs_dir(loop.session_id),'same',content);path.write_bytes(b'preexisting different content');before=path.read_bytes()
 if mode=='large':result=compact.persist_large_output(loop.session_id,'same',content)
 elif mode=='micro':
  msgs=[{'role':'tool','tool_call_id':'same','content':content}]+[{'role':'tool','tool_call_id':'recent'+str(i),'content':'recent'} for i in range(compact.KEEP_RECENT)];compact.micro_compact(loop.session_id,msgs);result=msgs[0]['content']
 else:
  monkeypatch.setattr(lm,'persist_detail',lambda *a,**kw:(_ for _ in ()).throw(OSError('injected detail failure')));result=loop._compact_tool_output(ToolResult(summary=content),SimpleNamespace(id='same',name='top_n'))
 _s3_compact_integrity_output(cfg,mode,{'result':result,'original':content,'path':str(path),'preexisting_hex':before.hex(),'exists_after':path.exists(),'bytes_after_hex':path.read_bytes().hex() if path.exists() else None,'provider_calls':0})
 assert result==content, 'unverified existing path must not replace original tool content'
 assert path.exists() and path.read_bytes()==before, 'preexisting file must be preserved'


def test_s3_original_e07_normal_app_failed_summary_persistence_with_existing_bad_copy_keeps_original(engine,monkeypatch):
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.runtime import read_answer
 import data_agent.agent.loop as lm
 _,cfg=engine;monkeypatch.setattr(cfg,'mcp_enabled',False);monkeypatch.setattr(cfg,'model_context_tokens',1000000);monkeypatch.setattr(cfg,'model_max_input_tokens',884000);monkeypatch.setattr(cfg,'model_max_output_tokens',16000);monkeypatch.setattr(cfg,'max_tokens',16000)
 records=600;text='分析上传数据，将其命名为experiment；按amount降序交付全部600条原值。';params={'topn_sort_by':'amount','topn_ascending':False,'topn_n':records,'topn_columns':['amount','label'],'topn_output':'records'};model=_NativeProductModel(text,'experiment','top_n',{'name':'experiment','n':records,'sort_by':'amount','ascending':False,'columns':'amount,label'},[{'kind':'table','scope':{'datasets':['experiment'],'metrics':['amount','label'],'parameters':params}}]);manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;sid='compact_integrity';seen=[];real_store=compact._persist_tool_output
 def failed_original(session,key,content):
  if session==sid and len(content)>compact.PERSIST_THRESHOLD:
   path=compact._content_addressed_path(compact._session_tool_outputs_dir(session),key,content);path.write_bytes(b'preexisting different content');seen.append({'path':str(path),'original':content,'before_hex':path.read_bytes().hex()});value=real_store(session,key,content);seen[-1]['result']=value if value is not None else content;seen[-1]['after_hex']=path.read_bytes().hex() if path.exists() else None;return value
  return real_store(session,key,content)
 monkeypatch.setattr(compact,'_persist_tool_output',failed_original)
 raw=('amount,label\n'+''.join(str(i)+',row-'+str(i)+'\n' for i in range(records))).encode()
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;resp=h.post('/api/chat',json={'session_id':sid,'message':text,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in resp.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
 saved=load_session(sid);last=saved['messages'][-1];answer=read_answer(sid,last['answer_ref']) if last.get('answer_ref') else None
 _s3_compact_integrity_output(cfg,'normal',{'seen':seen,'events':events,'saved':saved,'answer':answer,'calls':model.calls,'raw_hex':raw.hex(),'ticket':ticket,'provider_calls':0})
 assert answer and seen and seen[0]['result']==seen[0]['original'], 'normal fallback advertised an invalid original copy'
 assert seen[0]['before_hex']==seen[0]['after_hex'] and '| 599 |' in answer['body'] and '| 0 |' in answer['body']


def _s3_compact_original_record(cfg,name,value):
 with (_s3_compact_integrity_evidence(cfg)/(name+'.json')).open('x',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2)


@pytest.mark.parametrize('size',[10000,20000])
def test_s3_original_e06_medium_large_tail_and_second_micro_compaction(engine,size):
 from data_agent.agent.compact import persist_large_output,micro_compact
 _,cfg=engine;sid='original_compact_'+str(size);body='head\n'+'x'*size+'\nTAIL_VALUE_D=999';preview=persist_large_output(sid,'same-id',body);messages=[{'role':'tool','tool_call_id':'same-id','content':body}]+[{'role':'tool','tool_call_id':'recent'+str(i),'content':'recent'+str(i)} for i in range(8)];recent=[dict(m) for m in messages[1:]];micro_compact(sid,messages);root=cfg.sessions_resolved/sid/'tool_outputs';before={p.name:p.read_bytes() for p in root.iterdir()};assert len(before)==1 and next(iter(before.values())).decode().replace('\r\n','\n')==body and messages[1:]==recent;first=messages[0]['content'];assert first.startswith('[Compacted:');micro_compact(sid,messages);after={p.name:p.read_bytes() for p in root.iterdir()};assert after==before and messages[0]['content']==first
 _s3_compact_original_record(cfg,'tail_'+str(size),{'size':size,'original_sha256':hashlib.sha256(body.encode()).hexdigest(),'root':str(root),'files':{n:hashlib.sha256(v).hexdigest() for n,v in before.items()},'tail':'TAIL_VALUE_D=999','first_summary':first,'second_summary':messages[0]['content'],'large_preview':preview,'original_retained':True,'provider_calls':0})


def test_s3_original_e07_same_tool_id_different_content_preserves_two_originals(engine):
 from data_agent.agent.compact import persist_large_output
 _,cfg=engine;sid='original_same_id';one='x'*20000+'TAIL_ONE=999';two='x'*20000+'TAIL_TWO=1998';a=persist_large_output(sid,'same-id',one);b=persist_large_output(sid,'same-id',two);root=cfg.sessions_resolved/sid/'tool_outputs';files={p.name:p.read_text(encoding='utf-8') for p in root.iterdir()};assert len(files)==2 and set(files.values())=={one,two} and a!=b
 _s3_compact_original_record(cfg,'same_id',{'root':str(root),'files':{n:hashlib.sha256(v.encode()).hexdigest() for n,v in files.items()},'tails':['TAIL_ONE=999','TAIL_TWO=1998'],'provider_calls':0})


@pytest.mark.parametrize('mode',['large','micro'])
def test_s3_original_e07_failed_write_never_claims_saved_or_replaces_original(engine,monkeypatch,mode):
 from data_agent.agent.compact import persist_large_output,micro_compact
 _,cfg=engine;sid='original_failure_'+mode;body='x'*20000+'TAIL_VALUE=999';root=cfg.sessions_resolved/sid/'tool_outputs';root.mkdir(parents=True);real=Path.open
 def fail(p,*args,**kwargs):
  if p.parent==root and args and args[0]=='x':raise OSError('controlled owned result write failure')
  return real(p,*args,**kwargs)
 monkeypatch.setattr(Path,'open',fail)
 if mode=='large':
  assert persist_large_output(sid,'id',body)==body
 else:
  msgs=[{'role':'tool','tool_call_id':'old','content':body}]+[{'role':'tool','tool_call_id':str(i),'content':'recent'} for i in range(8)];micro_compact(sid,msgs);assert msgs[0]['content']==body
 assert not list(root.iterdir());_s3_compact_original_record(cfg,'failure_'+mode,{'root':str(root),'original_sha256':hashlib.sha256(body.encode()).hexdigest(),'files':[],'saved_claim':False,'original_retained':True,'provider_calls':0})


@pytest.mark.parametrize('mode',['large','micro'])
@pytest.mark.parametrize('copy',['valid','invalid_utf8'])
def test_s3_original_e07_existing_copy_validated_without_mutation(engine,mode,copy):
 from data_agent.agent import compact
 _,cfg=engine;sid='original_copy_'+mode+'_'+copy;content='x'*20000+'TAIL=999';root=compact._session_tool_outputs_dir(sid);path=compact._content_addressed_path(root,'same',content);before=content.encode() if copy=='valid' else b'\xff\xfe';path.write_bytes(before);mtime=path.stat().st_mtime_ns
 if mode=='large':result=compact.persist_large_output(sid,'same',content)
 else:
  msgs=[{'role':'tool','tool_call_id':'same','content':content}]+[{'role':'tool','tool_call_id':str(i),'content':'recent'} for i in range(8)];compact.micro_compact(sid,msgs);result=msgs[0]['content']
 assert path.read_bytes()==before and path.stat().st_mtime_ns==mtime
 assert (result!=content)==(copy=='valid')
 _s3_compact_integrity_output(cfg,'copy_'+mode+'_'+copy,{'original':content,'before_hex':before.hex(),'after_hex':path.read_bytes().hex(),'result':result,'path':str(path),'mtime_unchanged':True,'provider_calls':0})


@pytest.mark.parametrize('behavior',['answer','tool_again','transport','savefail'])
def test_s3_original_e10_normal_app_tool_budget_preserves_independent_fact_and_missing_goal(engine,monkeypatch,behavior):
 from data_agent.agent.loop import AgentLoop
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.runtime import read_answer
 _,cfg=engine;monkeypatch.setattr(cfg,'mcp_enabled',False);original=AgentLoop._prepare_analysis_turn;sid='e10_'+hashlib.sha256(behavior.encode('utf-8')).hexdigest()[:8]
 def prepare(loop,*a,**kw):
  result=original(loop,*a,**kw)
  if loop.session_id==sid:loop.context.turn_state.budget.max_tool_calls=2
  return result
 monkeypatch.setattr(AgentLoop,'_prepare_analysis_turn',prepare)
 class FinalizationModel(_S3OriginalBudgetModel):
  def chat(self,messages,system='',tools=None,**kw):
   from tests.support.fixed_compaction import fixed_compaction_response
   _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
   if _summary_response is not None:
       return _summary_response
   names={(t.get('function') or t)['name'] for t in tools or []}
   if '<accepted_answer_contract>' in system and names and names<={'submit_answer','rewrite_answer'}:
    self.observe(messages,system,tools)
    if behavior=='transport':raise ConnectionError('controlled terminal transport failure')
    from data_agent.llm.client import Response,ToolCall
    if behavior=='tool_again':return Response(tool_calls=[ToolCall('closed_attempt','top_n',self.args)])
    from tests.support.publication_runtime import public_product_slots
    view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
    return Response(tool_calls=[ToolCall('budget_terminal','submit_answer',{'content':[],'products':public_product_slots(view,[{'kind':'claim','tool':'describe_dataset','statistic':'rows'}])})])
   return super().chat(messages,system=system,tools=tools,**kw)
 if behavior=='savefail':
  import data_agent.session.history as store
  monkeypatch.setattr(store,'commit_accepted_answer',lambda *a,**kw:(_ for _ in ()).throw(OSError('controlled final save failure')))
 text='分析上传数据，将其命名为experiment；报告原表行数和按amount降序的全部四组记录，保留无法计算的具体缺口。';params={'topn_sort_by':'amount','topn_ascending':False,'topn_n':4,'topn_columns':['group','amount'],'topn_output':'records'};model=FinalizationModel(text,'experiment','top_n',{'name':'experiment','n':4,'sort_by':'amount','ascending':False,'columns':'group,amount'},[{'kind':'measurement','scope':{'datasets':['experiment'],'quantity':'rows'}},{'kind':'table','scope':{'datasets':['experiment'],'metrics':['group','amount'],'parameters':params}}],preparatory_calls=[('describe_dataset',{'name':'experiment'})],expected_result_available=False);manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;raw=b'group,amount\nA,1\nB,2\nC,3\nD,999\n'
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;response=h.post('/api/chat',json={'session_id':sid,'message':text,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=h.get('/api/sessions/'+sid).get_json()
 saved=load_session(sid);msg=saved['messages'][-1];answer=read_answer(sid,msg['answer_ref']) if msg.get('answer_ref') else None;state=manager.get(sid).context.analysis_state;turn=manager.get(sid).context.turn_state
 _s3_budget_output(cfg,'normal_tool_budget_'+behavior,{'events':events,'saved':saved,'refresh':refresh,'answer':answer,'receipts':state.tool_receipts,'calls':model.calls,'requests':model.requests,'executed_nonmeta_calls':turn.tool_calls,'max_tool_calls':turn.budget.max_tool_calls,'provider_calls':0},model=model)
 assert model.requests and model.requests[-1]['tools_closed']
 assert model.requests[-1]['offered_tools']==['rewrite_answer','submit_answer']
 ends=[v for k,v in events if k=='turn_end'];assert len(ends)==1
 if behavior in {'transport','savefail','tool_again'}:
  assert not answer and ends[0]['status']=='failed'
  assert turn.tool_calls==2 and not any(r['tool_name']=='top_n' for r in state.tool_receipts)
  return
 assert answer and answer['requirement_outcomes'][0]['status']=='partial',events
 assert ends[0]['status']=='completed' and ends[0]['reply_content']==answer['body']==msg['content']
 assert turn.tool_calls==2 and not any(r['tool_name']=='top_n' for r in state.tool_receipts)
 assert manager.get(sid)._turn_budget_exhaustion['code']=='tool_calls'
 assert '4' in answer['body'] and '| D | 999 |' not in answer['body']
 assert len([v for k,v in events if k=='turn_end'])==1


@pytest.mark.parametrize('route',['sync','stream'])
@pytest.mark.parametrize('cause',['tool_calls','elapsed_time','fallback_calls','execution_guard'])
def test_s3_original_e10_cross_executor_budget_reason_and_closure(engine,monkeypatch,route,cause):
 from data_agent.agent.execution_control import BudgetExceeded,TurnExecutionState
 from data_agent.llm.client import ToolCall
 from tests.support.publication_runtime import kernel_response
 loop,cfg=engine;loop._reset_turn_tracking();tc=ToolCall('blocked','describe_dataset',{'name':'orders'})
 response=kernel_response(loop,[tc]);state=loop.context.turn_state
 assert isinstance(state,TurnExecutionState)
 def block(*args,**kwargs):raise BudgetExceeded('language-independent guard',code=cause)
 monkeypatch.setattr(state,'ensure_can_call',block)
 if route=='sync':events=loop._invoke_tool(tc,1,response.request_frame)
 else:events=list(loop._process_tool_calls(response,1))
 closes=cause in {'tool_calls','elapsed_time','fallback_calls'}
 assert bool(loop._turn_budget_exhaustion)==closes and bool(loop._turn_finalization_mode)==closes
 offered={t['name'] for t in loop._tools_for_current_round()}
 if closes:
  assert offered=={'submit_answer','rewrite_answer'}
  assert not any(e['type']=='error' for e in events)
 else:assert 'describe_dataset' in offered
 messages=[m for m in loop.messages if m.get('tool_call_id')=='blocked'];assert len(messages)==1
 issue=json.JSONDecoder().raw_decode(messages[0]['content'])[0]
 assert issue['code']==cause and issue['phase']=='admission'
 assert not any(r['tool_name']=='describe_dataset' for r in loop.context.analysis_state.tool_receipts)
 _s3_budget_output(cfg,'executor_'+route+'_'+cause,{'events':events,'messages':loop.messages,'budget_closed':loop._turn_budget_exhaustion,'tool_receipts':loop.context.analysis_state.tool_receipts,'provider_calls':0})


@pytest.mark.parametrize('route',['direct','registry'])
def test_distribution_business_table_actual_direct_and_registry(engine,route):
 from data_agent.tools.registry import registry
 from data_agent.tools.eda import distribution_analysis
 from tests.support.publication_runtime import snapshot_for_turn
 from tests.support.publication_runtime import publish
 from data_agent.agent.publication.contracts import encode
 loop,cfg=engine;loop.context.workspace.add('orders',pd.DataFrame({'amount':[1.,2.,3.,4.]}));scope={'datasets':['orders'],'metrics':['amount']};request(loop,'交付amount完整分布统计',{'kind':'table','scope':scope});args={'name':'orders','columns':'amount'}
 binding=loop._capture_tool_execution_binding('distribution_analysis',args);plan=loop.context.analysis_state.analysis_plan;step=plan['method_plan'][0];binding.update(plan_id=plan['id'],plan_sha256=plan['plan_sha256'],step_id=step['step_id'],requirement_ids=step['requirement_ids'],required_delivery_ids=[d['id'] for d in step['required_deliveries']])
 result=registry.execute('distribution_analysis',args) if route=='registry' else distribution_analysis(**args);text=result.summary if hasattr(result,'summary') else result;data=result.data if hasattr(result,'data') and result.data else json.loads(text);loop._record_turn_tool_result('distribution_analysis',text,args,'display_'+route,data,execution_binding=binding);host=snapshot_for_turn(loop);body,error=publish(loop,encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[]}));a=loop._accepted_answer;table=next(c for c in a['source_snapshot']['claims'] if c['basis_refs'][0]['result_path']==['amount']);_s3_distribution_id_save("distribution_"+route,{'tool_result':data,'answer':a,'body':body,'source_table':table,'raw_structure_visible':'"quantile_interpolation"' in body and '"normality_test"' in body,'provider_calls':0,'display_implemented':True})
 assert error is None and table['value']['mean']==2.5 and [table['value']['quantiles'][k] for k in ['min','25%','50%','75%','max']]==[1.,1.75,2.5,3.25,4.]
 assert '"quantile_interpolation"' not in body and '"normality_test"' not in body
 assert '总体标准差' in body and '1.75' in body and '0.9718770585603881' in body and '未拒绝正态性' in body


def test_normal_agentloop_opaque_call_id_and_summary_failure_cannot_escape(engine,monkeypatch):
 import io
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.runtime import read_answer
 from data_agent.llm.client import ToolCall
 import data_agent.agent.loop as lm
 _,cfg=engine;monkeypatch.setattr(cfg,'mcp_enabled',False);monkeypatch.setattr(cfg,'model_context_tokens',1000000);monkeypatch.setattr(cfg,'model_max_input_tokens',884000);monkeypatch.setattr(cfg,'model_max_output_tokens',16000);monkeypatch.setattr(cfg,'max_tokens',16000);sid='opaque_id';attempts=[];failures=[];real=Path.open
 def guard(p,*a,**kw):
  if a and a[0] in {'x','w','wb','xb'} and p.drive.lower()=='d:' and p.name.startswith('unowned'):
   attempts.append(str(p.resolve()));raise OSError('safely intercepted before unowned write')
  if a and a[0]=='x' and p.suffix=='.txt' and p.parent==cfg.sessions_resolved/sid/'tool_outputs':
   failures.append(str(p));raise OSError('controlled full summary failure')
  return real(p,*a,**kw)
 monkeypatch.setattr(Path,'open',guard)
 class Model(_NativeProductModel):
  def chat(self,*a,**kw):
   r=super().chat(*a,**kw)
   if r.has_tool_calls:r.tool_calls=[ToolCall('D:unowned',c.name,c.arguments) if c.name=='top_n' else c for c in r.tool_calls]
   return r
 n=600;text='分析上传数据，将其命名为experiment；按amount降序交付全部600条原值。';params={'topn_sort_by':'amount','topn_ascending':False,'topn_n':n,'topn_columns':['amount','label'],'topn_output':'records'};model=Model(text,'experiment','top_n',{'name':'experiment','sort_by':'amount','ascending':False,'n':n,'columns':'amount,label'},[{'kind':'table','scope':{'datasets':['experiment'],'metrics':['amount','label'],'parameters':params}}],authorization_permissions=('load_data', 'tool_search', 'start_analysis', 'top_n'));manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;raw=('amount,label\n'+''.join(str(i)+',row-'+str(i)+'\n' for i in range(n))).encode()
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;r=h.post('/api/chat',json={'session_id':sid,'message':text,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in r.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
 saved=load_session(sid);a=read_answer(sid,saved['messages'][-1]['answer_ref']);root=cfg.sessions_resolved/sid;_s3_distribution_id_save('opaque_normal',{'attempts':attempts,'summary_failures':failures,'events':events,'saved':saved,'answer':a,'tool_files':[str(p) for p in (root/'tool_outputs').iterdir()],'session_dir':str(root),'unowned_writes':0,'provider_calls':0})
 assert not attempts, 'unsafe writes were blocked by test interceptor, not by product'
 assert '| 599 |' in a['body'] and '| 0 |' in a['body']

 assert failures,'The fault must reach the current unique original persistence path'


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


@pytest.mark.parametrize("restart", [False, True])
def test_s3_normal_auto_window_answer_then_equivalent_followup_is_not_suspended(engine, monkeypatch, restart):
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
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


def test_s3_normal_workbench_eight_facts_and_pending_gap_keep_one_accepted_answer(engine):
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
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


@pytest.mark.parametrize("restart",[False,True])
def test_s3_normal_single_card_filters_reused_method_and_restores_one_batch_answer(engine,restart):
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response,ToolCall
    _,cfg=engine
    content="加载上传数据并将其命名为experiment，我将回答成本口径和窗口；计算amount的分期合计，不要求计算净收益。"
    cost={"question":"净收益的成本是否包含券成本？","options":[{"label":"包含","value":"include"},{"label":"不包含","value":"exclude"}]}
    method={"question":"是否使用留存方法继续分析？","options":[{"label":"按此方法继续","value":"yes"}],"confirmation_type":"method_confirmation"}
    window={"question":"比较窗口采用近7天还是近30天？","options":[{"label":"近7天","value":"window7"},{"label":"近30天","value":"window30"}],"confirmation_type":"time_window"}
    params={"comparison_date_col":"day","comparison_dimensions":[],"comparison_formulas":{},"period_a":"2026-10-01~2026-10-07","period_b":"2026-10-08~2026-10-14","comparison_output":"comparison"}
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"metrics":["amount"],"parameters":params}}]
    # Original questions remain authored in order. The unrelated cost
    # proposal has no dependency proof and must not acquire a blocking card.
    # Group reuse/advisory/answer-order remains the lower protocol owner's
    # original test; this normal HTTP path has one real necessary-scope card.
    original_questions=[cost,method,window]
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
        batch=active
        assert batch and batch['confirmation_type']=='scope_confirmation' and content in batch['question'],first
        assert batch['question']!=cost['question']
        visible=batch['options'];assert {o['value'] for o in visible}=={'window7','revise_scope'}
        assert [q['question'] for q in original_questions]==[cost['question'],method['question'],window['question']]
        assert any(m.get('tool_issue',{}).get('code')=='necessary_scope_required' for m in manager.get(sid).messages)
        payload={"session_id":sid,"confirmation_id":batch["confirmation_id"],"expected_version":batch["version"],"idempotency_key":"window_once","user_response":"window7"}
        if restart:manager=factory();app.config["agent_manager"]=manager
        final=_askq_events(http.post("/api/chat/resume",json=payload));calls=list(model.calls)
        replay=_askq_events(http.post("/api/chat/resume",json=payload));refreshed=http.get("/api/sessions/"+sid).get_json();view=http.get("/api/sessions/"+sid+"/trust").get_json()
    saved=load_session(sid);loop=manager.get(sid);last=next(m for m in reversed(saved["messages"]) if m.get("answer_ref"));answer=read_answer(sid,last["answer_ref"])
    service=loop._confirmation_runtime();record=service.get(sid,batch["confirmation_id"])
    assert record.source=='host_necessary_scope.v1' and record.response=='window7'
    assert len(service._store(sid).load_records())==1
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
    for events,status in [(first,"suspended"),(final,"completed"),(replay,"completed")]:
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]==status
    assert answer["body"]==last["content"]==next(d["reply_content"] for e,d in final if e=="turn_end")
    _s3_assert_workbench_uses_original_accepted_parts(view, answer)
    out=Path(os.environ.get("DATA_AGENT_S3_ASK_EVIDENCE",str(cfg.sessions_resolved/"evidence")));out.mkdir(parents=True,exist_ok=True)
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md",reply_id=last["reply_id"])
    assert exported["status"]=="exported"
    (out/("normal_mixed_card_"+str(restart)+".md")).write_bytes((cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_bytes())
    (out/("normal_mixed_card_"+str(restart)+".json")).write_text(json.dumps({"raw_hex":raw.hex(),"ticket":ticket,"first":first,"final":final,"replay":replay,"original_questions":original_questions,"visible":visible,"record":record.to_dict(),"answer":answer,"saved":saved,"refreshed":refreshed,"view":view,"state":loop.context.analysis_state.to_dict(),"calls":calls,"provider_calls":0},ensure_ascii=False,indent=2,default=str),encoding="utf-8")


def _s3_assert_workbench_uses_original_accepted_parts(view, answer, prior_answers=()):
    original = {t["ref"]: t["rendered_text"] for accepted in (*prior_answers, answer) for t in accepted["render_trace"]
                if t["kind"] == "claim" and t["disposition"] == "accepted"}
    assert {c["id"]: c["summary"] for c in view["workbench"]["verified_conclusions"]} == original


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("prior_answer", [False, True])
def test_s3_normal_related_upload_revalidates_question_before_new_answer(engine, restart, prior_answer):
    """Public model proposals plus real upload/chat/resume and persisted artifacts."""
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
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
        old_persisted_sha=hashlib.sha256((cfg.sessions_resolved/sid/"data"/"experiment.pkl").read_bytes()).hexdigest()
        params=parameters(15);model.replacing=True;model.content=replacement;model.step=0
        # The actual replace transaction rebinds the old selected source name;
        # only a resolved original card can name an old necessary scope.
        old_scope={'datasets':['experiment_v2'],'metrics':['amount'],'quantity':'difference',
            'parameters':{'period_a':'2026-10-01~2026-10-07','period_b':'2026-10-08~2026-10-14'}}
        model.next_scope=scope_choice('experiment_v2',params,
            {'confirmation_id':old['confirmation_id'],'scope':old_scope} if prior_answer else None)
        model.dataset="experiment_v2";model.specs=[{"kind":"table","scope":{"datasets":["experiment_v2"],"metrics":["amount"],"parameters":params}}];model.args=dict(model.args,name="experiment_v2",period_a=params["period_a"],period_b=params["period_b"]);model.product_filters=_comparison_products("experiment_v2")
        new_ticket=http.post("/api/upload",data={"file":(io.BytesIO(newer),"experiment_v2.csv")},content_type="multipart/form-data").get_json();model.ticket=new_ticket;model.loaded=False
        changed=_askq_events(http.post("/api/chat",json={"session_id":sid,"message":replacement,"uploads":[new_ticket]}))
        current=http.get("/api/sessions/"+sid).get_json()["active_confirmation"]
        assert current and current["confirmation_id"]!=old["confirmation_id"],changed
        loop=manager.get(sid);service=loop._confirmation_runtime();old_record=service.get(sid,old["confirmation_id"])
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
    assert hashlib.sha256((cfg.sessions_resolved/sid/"data"/"experiment.pkl").read_bytes()).hexdigest()==old_persisted_sha
    assert identity["source_origins"][0]["file_sha256"]==new_ticket["sha256"]=="sha256:"+hashlib.sha256(newer).hexdigest()
    assert exported["status"]=="exported"
    out=Path(os.environ.get("DATA_AGENT_S3_ASK_EVIDENCE",str(cfg.sessions_resolved/"evidence")));out.mkdir(parents=True,exist_ok=True)
    stem=f"normal_related_upload_{restart}_{prior_answer}"
    (out/(stem+".json")).write_text(json.dumps({"raw_hex":raw.hex(),"new_hex":newer.hex(),"ticket":ticket,"new_ticket":new_ticket,"first":first,"old":old,"first_resume":first_resume,"old_answer":old_answer,"changed":changed,"current":current,"old_record":old_record.to_dict(),"new_record":new_record.to_dict(),"stale":stale,"final":final,"replay":replay,"answer":answer,"saved":saved,"refreshed":refreshed,"view":view,"identity":identity,"state":loop.context.analysis_state.to_dict(),"calls":calls,"provider_calls":0},ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    (out/(stem+".md")).write_bytes((cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_bytes())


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
    from data_agent.agent.publication.runtime import read_answer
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
    records=loop._confirmation_runtime()._store(sid).load_records();assert len(records)==1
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


@pytest.mark.parametrize("restart",[False,True])
def test_s3_normal_unbound_old_question_new_request_current_source_once_save_refresh_export(engine,restart):
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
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
            if not is_publication_review(system):self.observe_loaded_uploads(json.loads(system.split('</accepted_answer_contract>\n',1)[1]))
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
        original_loop=manager.get(sid);original=original_loop._confirmation_runtime().get(sid,old['confirmation_id'])
        assert original.source=='host_necessary_scope.v1' and original.spec_version=='necessary_scope.v2'
        assert original.response is None and set(original.resolution_params['necessary_scope_binding']['objects'])=={'left','right'}
        payload_scope=original.resolution_params['necessary_scope']
        assert all([r['scope']['datasets'] for r in choice['results']]==[['left'],['right']] for choice in payload_scope['choices'])
        assert payload_scope['business_requirement_id']==payload_scope['requirement_id']
        assert not original_loop.context.analysis_state.active_business_requirement_id and not original_loop.context.analysis_state.analysis_plan
        assert all(not r.get('business_requirement_id') for r in original_loop.context.analysis_state.answer_requirements if r.get('request_root'))
        from data_agent.agent.publication.requirements import load_confirmed_scope_requirements
        from data_agent.session.history import load_canonical_history
        assert not any(r.get('confirmed_necessary_scope') for r in load_confirmed_scope_requirements(original_loop.context.analysis_state,load_canonical_history(sid)))
        if restart:manager=factory();app.config["agent_manager"]=manager
        model.phase=2;model.content=second_text
        second=_askq_events(http.post("/api/chat",json={"session_id":sid,"message":second_text}));current=http.get("/api/sessions/"+sid).get_json()["active_confirmation"]
        assert current and current['confirmation_id']!=old['confirmation_id'] and current['confirmation_type']=='scope_confirmation' and second_text in current['question'],second
        assert {o['value'] for o in current['options']}=={'window7','revise_scope'}
        service=manager.get(sid)._confirmation_runtime();expired=service.get(sid,old["confirmation_id"])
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


@pytest.mark.parametrize("injected", [False, True])
@pytest.mark.parametrize("restart", [False, True])
def test_s3_q12_normal_fixed_rows_model_dependency_claim_does_not_suspend(engine,injected,restart):
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.llm.client import Response,ToolCall
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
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
        actions.extend([('ask_user_question',{'questions':json.dumps([child],ensure_ascii=False),'confirmation_type':'metric_scope'})]*2)
    proposal={'results':[{'source_ref':'$original_message','meaning':'仅计算experiment全表记录数，不筛选时间，不计算窗口指标',
                         'scope':scope}], 'explicit_limit_refs':['$original_message']}
    model=_NativeProductModel(content,'experiment','describe_dataset',{'name':'experiment','sum_columns':[]},specs,actions,
        batch_actions=not injected,
        necessary_scope_proposal=proposal if injected else None,
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'experiment','statistic':'rows'}])
    if not injected:
        model.coalesce_tools = {'quick_profile', 'describe_dataset'}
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
            if restart:
                manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
                app.config['agent_manager']=manager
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
    loop=manager.get(sid);records=loop._confirmation_runtime()._store(sid).load_records()
    out=Path(os.environ["DATA_AGENT_S3_ASK_EVIDENCE"]);stem="q12_normal_rows_"+str(injected)+'_'+str(restart)
    captured={"raw_hex":raw.hex(),"ticket":ticket,"input":child if injected else None,"first":first,"active":active,"events":events,"saved":saved,"refreshed":refreshed,"view":view,"answer":answer,"records":{k:r.to_dict() for k,r in records.items()},"state":loop.context.analysis_state.to_dict(),"calls":model.calls,"provider_calls":0}
    (out/(stem+".json")).write_text(json.dumps(captured,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    assert [d["status"] for e,d in events if e=="turn_end"]==["completed"],"A model-claimed window dependency must not block the user's explicit full-table count."
    assert answer is not None and all(r["status"]=="answered" for r in answer["requirement_outcomes"])
    assert refreshed["active_confirmation"] is None
    accepted={t["ref"] for t in answer["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"}
    assert [c["value"] for c in answer["source_snapshot"]["claims"] if c["id"] in accepted]==[3]
    assert [name for name in model.calls if name!="tool_search"]==["start_analysis","quick_profile"]+(["ask_user_question"]*2 if injected else [])+["describe_dataset"]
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


@pytest.mark.parametrize("restart",[False,True])
@pytest.mark.parametrize("mode",["zero_version","old_version","future_version","conflict_same_key","conflict_new_key","write_before_applying","write_after_resolved","legacy_collision"])
def test_s3_r07_normal_http_conflict_old_version_and_recovery_fault(engine,monkeypatch,restart,mode):
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.llm.client import Response
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.confirmation.actions import ResolutionActionRegistry
    _,cfg=engine
    content="加载上传数据并将其命名为experiment，比较amount的变化；由我选择比较范围。"
    params={"comparison_date_col":"day","comparison_dimensions":[],"comparison_formulas":{},"period_a":"2026-10-01~2026-10-07","period_b":"2026-10-08~2026-10-14","comparison_output":"comparison"}
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"metrics":["amount"],"parameters":params}}]
    model=_NativeProductModel(content,"experiment","compare_periods",{"name":"experiment","date_col":"day","metrics":"amount","period_a":params["period_a"],"period_b":params["period_b"]},specs,product_filters=_comparison_products("experiment"))
    model.actions.insert(0,('ask_user_question',{'question':'请选择experiment的比较窗口。','confirmation_type':'time_window','blocking_reason':'当前原请求未指定两期范围。',
        'options':[{'label':'近七日对比前七日','value':'last_7_vs_previous_7'},{'label':'近三十日对比前三十日','value':'last_30_vs_previous_30'}]}))
    model.actions.insert(0,('start_analysis',{'datasets':['experiment']}));model.bind_new_business=False
    model.necessary_scope_proposal={'choices':[
        {'value':'last_7_vs_previous_7','label':'近七日对比前七日',
         'results':[{'source_ref':'$original_message','meaning':'比较experiment的amount在原两期的变化',
            'scope':{'datasets':['experiment'],'metrics':['amount'],'parameters':{'period_a':params['period_a'],'period_b':params['period_b']}}}],
         'explicit_limit_refs':['$original_message']},
        {'value':'last_30_vs_previous_30','label':'近三十日对比前三十日',
         'results':[{'source_ref':'$original_message','meaning':'比较experiment的amount在所选两个三十日窗口的变化',
            'scope':{'datasets':['experiment'],'metrics':['amount'],'parameters':{'window_days':30}}}],
         'explicit_limit_refs':['$original_message']} ]}
    factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    manager=factory();app=create_app();app.config["agent_manager"]=manager
    sid='r07_'+hashlib.sha256((mode+'_'+str(restart)).encode('utf-8')).hexdigest()[:8];raw=("day,amount\n"+"".join(f"2026-10-{i:02d},{10 if i<=7 else 20}\n" for i in range(1,15))).encode()
    out=Path(os.environ["DATA_AGENT_S3_ASK_EVIDENCE"]);stem=f"r07_normal_{mode}_{restart}";capture={"mode":mode,"restart":restart,"raw_hex":raw.hex(),"provider_calls":0}
    action_calls=[];apply=ResolutionActionRegistry.apply
    def observed_apply(self,name,context,answer,resolution_id):
        if context.session_id==sid:action_calls.append({"action":name,"answer":answer,"resolution_id":resolution_id})
        return apply(self,name,context,answer,resolution_id)
    monkeypatch.setattr(ResolutionActionRegistry,"apply",observed_apply)
    def save():
        capture.update(saved=load_session(sid),calls=list(model.calls),action_calls=list(action_calls))
        (out/(stem+".json")).write_text(json.dumps(capture,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    def payload(active,key="answer_once",response="last_7_vs_previous_7"):
        return {"session_id":sid,"confirmation_id":active["confirmation_id"],"expected_version":active["version"],"idempotency_key":key,"user_response":response}
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(raw),"experiment.csv")},content_type="multipart/form-data").get_json();model.ticket=ticket;capture["ticket"]=ticket
        first=_askq_events(http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]}));capture["first"]=first
        active=http.get("/api/sessions/"+sid).get_json()["active_confirmation"];assert active,first
        loop=manager.get(sid);record=loop._confirmation_runtime().get(sid,active["confirmation_id"]);capture["original_record"]=record.to_dict()
        assert record.source=="host_necessary_scope.v1", "the public question proposes; the original request and real user choice own scope"
        events_path=cfg.sessions_resolved/sid/"confirmations/events.jsonl"
        before=events_path.read_bytes();calls_before=list(model.calls)
        if restart:manager=factory();app.config["agent_manager"]=manager
        if mode.startswith("conflict") or mode=="legacy_collision":
            completed=_askq_events(http.post("/api/chat/resume",json=payload(active)));capture["completed"]=completed
            original_saved=load_session(sid);accepted=next(m for m in reversed(original_saved["messages"]) if m.get("answer_ref"));original_answer=read_answer(sid,accepted["answer_ref"])
            before=events_path.read_bytes();calls_before=list(model.calls);action_before=list(action_calls)
            bad=payload(active,"answer_once" if mode=="conflict_same_key" else "different_key","last_30_vs_previous_30")
        elif mode.endswith("version"):
            bad=payload(active,"stale_answer")
            bad["expected_version"]={"zero_version":0,"old_version":active["version"]-1,"future_version":active["version"]+1}[mode]
            action_before=list(action_calls)
        else:
            append=ConfirmationStore.append;fired=[]
            target="applying" if mode=="write_before_applying" else "resolved"
            def injected(store,event):
                if store.session_id==sid and event.event_type==target and not fired:
                    fired.append(event.event_id)
                    if mode=="write_after_resolved":append(store,event)
                    raise OSError("original confirmation event write failure "+mode)
                return append(store,event)
            monkeypatch.setattr(ConfirmationStore,"append",injected);bad=payload(active);action_before=list(action_calls)
        rejected=_askq_events(http.post("/api/chat/resume",json=bad));capture["rejected"]=rejected
        if mode.startswith("write_"):monkeypatch.setattr(ConfirmationStore,"append",append)
        capture["record_after_rejected"]=manager.get(sid)._confirmation_runtime().get(sid,active["confirmation_id"]).to_dict();capture["before_events_hex"]=before.hex();capture["after_rejected_events_hex"]=events_path.read_bytes().hex();save()
        assert [d["status"] for e,d in rejected if e=="turn_end"]==["failed"], "A stale/conflicting/faulted response cannot report completed."
        assert model.calls==calls_before
        if not mode.startswith("write_"):
            assert action_calls==action_before and events_path.read_bytes()==before
        if mode.startswith("conflict") or mode=="legacy_collision":
            conflict_history=load_session(sid)["messages"]
            assert conflict_history[:len(original_saved["messages"])]==original_saved["messages"]
            tail=conflict_history[len(original_saved['messages']):]
            assert len(tail)==2
            assert tail[0]['role']=='system' and tail[0].get('execution_internal') is True
            assert isinstance(tail[0].get('execution_error'),dict) and tail[0]['execution_error'].get('turn_id') and tail[0]['execution_error'].get('messages')
            assert tail[1]['role']=='assistant'
            from data_agent.session.public_messages import public_messages
            before_public=public_messages(original_saved['messages'],sid)
            after_public=public_messages(conflict_history,sid)
            assert after_public[:-1]==before_public and after_public[-1]['role']=='assistant'
            assert "执行失败" in conflict_history[-1]["content"] and not conflict_history[-1].get("answer_ref")
            assert read_answer(sid,accepted["answer_ref"])==original_answer
            assert conflict_history[-1]["reply_id"]!=accepted["reply_id"], "A failed execution notice must not share the original AcceptedAnswer reply identity."
        if mode=="legacy_collision":
            from data_agent.session.history import save_session,load_canonical_history
            legacy=deepcopy(load_session(sid)["messages"]);legacy[-1]["reply_id"]=accepted["reply_id"]
            save_session(legacy,session_id=sid)
            manager.get(sid).messages=deepcopy(legacy)
            frozen=load_canonical_history(sid)
            capture["historical_before"]={"messages":frozen.messages,"sha256":frozen.sha256}
            history_files={p.name:p.read_bytes().hex() for p in (cfg.sessions_resolved/sid).glob("conversation.*")}
            capture["historical_files_before"]=history_files
            capture["original_answer_bytes"]=(cfg.sessions_resolved/sid/accepted["answer_ref"]["path"]).read_bytes().hex()
            capture["historical_events_before"]=events_path.read_bytes().hex()
            projected=http.get("/api/sessions/"+sid).get_json();capture["historical_projection"]=projected;save()
            assert load_canonical_history(sid).sha256==frozen.sha256
            assert projected["messages"][-1]["reply_id"]!=accepted["reply_id"] and projected["messages"][-1]["reply_id"].startswith("legacy_")
        if restart:manager=factory();app.config["agent_manager"]=manager
        resumed=_askq_events(http.post("/api/chat/resume",json=payload(active)));capture["resumed"]=resumed;save()
        if mode=="write_before_applying":
            assert [d["status"] for e,d in resumed if e=="turn_end"]==["failed"]
            assert not action_calls and model.calls==calls_before
            assert not manager.get(sid).context.analysis_state.accepted_answers
            assert manager.get(sid)._confirmation_runtime().get(sid,active["confirmation_id"]).status.value=="response_received"
            capture["recovery_scope"]="fail-closed orphan preserved; automatic completion is not assessed";save();return
        if mode=="write_after_resolved":
            record=manager.get(sid)._confirmation_runtime().get(sid,active['confirmation_id'])
            assert len(fired)==1 and record.status.value=='resolved' and record.response=='last_7_vs_previous_7'
            assert len(action_calls)==1 and model.calls==calls_before and model.calls.count('compare_periods')==0
            assert [d['status'] for e,d in resumed if e=='turn_end']==['failed']
            closed_events=events_path.read_bytes();continuation=encode(record.to_dict()['continuation_context'])
            replay=_askq_events(http.post('/api/chat/resume',json=payload(active)));capture['replay']=replay
            assert [d['status'] for e,d in replay if e=='turn_end']==['failed']
            assert model.calls==calls_before and len(action_calls)==1 and events_path.read_bytes()==closed_events
            assert encode(manager.get(sid)._confirmation_runtime().get(sid,active['confirmation_id']).to_dict()['continuation_context'])==continuation
            assert not manager.get(sid).context.analysis_state.accepted_answers
            assert not any(m.get('answer_ref') for m in load_session(sid)['messages'])
            capture['recovery_scope']='Original action resolved once; failed continuation remains closed without another model/action call.';save();return
        assert [d["status"] for e,d in resumed if e=="turn_end"]==["completed"],resumed
        calls=list(model.calls);actions=list(action_calls);history=load_session(sid)
        replay=_askq_events(http.post("/api/chat/resume",json=payload(active)));capture["replay"]=replay
        refreshed=http.get("/api/sessions/"+sid).get_json();view=http.get("/api/sessions/"+sid+"/trust").get_json()
    saved=load_session(sid);last=next(m for m in reversed(saved["messages"]) if m.get("answer_ref"));answer=read_answer(sid,last["answer_ref"]);loop=manager.get(sid)
    assert [d["status"] for e,d in replay if e=="turn_end"]==["completed"]
    assert model.calls==calls and action_calls==actions and len(actions)==1 and model.calls.count("compare_periods")==1
    assert saved["messages"]==history["messages"] and len(loop.context.analysis_state.accepted_answers)==1
    assert refreshed["active_confirmation"] is None
    assert answer["body"]==last["content"] and all(o["status"]=="answered" for o in answer["requirement_outcomes"])
    _s3_assert_workbench_uses_original_accepted_parts(view,answer)
    for sequence in (resumed,replay):
        terminal=next(d for e,d in sequence if e=="turn_end")
        assert terminal["reply_id"]==last["reply_id"] and terminal["reply_content"]==answer["body"]
    with use_agent_context(loop.context):
        identity=loop.context.workspace._publication_data_identity("experiment")
        exported=export_assistant_reply(sid,answer["body"],"md",reply_id=last["reply_id"])
    capture["exported"]=exported;save()
    assert exported.get("status")=="exported",exported
    md=(cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_bytes();assert answer["body"] in md.decode("utf-8").replace("\r\n","\n")
    capture.update(answer=answer,refreshed=refreshed,view=view,state=loop.context.analysis_state.to_dict(),identity=identity,record=loop._confirmation_runtime().get(sid,active["confirmation_id"]).to_dict(),after_events_hex=events_path.read_bytes().hex());save();(out/(stem+".md")).write_bytes(md)
    if mode=="legacy_collision":
        current=load_canonical_history(sid)
        capture["historical_after"]={"messages":current.messages,"sha256":current.sha256}
        capture["historical_files_after"]={p.name:p.read_bytes().hex() for p in (cfg.sessions_resolved/sid).glob("conversation.*")}
        save()
        assert capture["historical_after"]==capture["historical_before"]
        assert capture["historical_files_after"]==capture["historical_files_before"]
        assert saved["messages"][-1]["reply_id"]==last["reply_id"]
        assert refreshed["messages"][-1]["reply_id"]==capture["historical_projection"]["messages"][-1]["reply_id"]
        assert events_path.read_bytes().hex()==capture["historical_events_before"]
        assert (cfg.sessions_resolved/sid/last["answer_ref"]["path"]).read_bytes().hex()==capture["original_answer_bytes"]


@pytest.mark.parametrize("case", ["material", "unrelated_rows", "unrelated_profit", "missing_original"])
def test_s3_q12_real_cleaning_producer_normal_original_answer(engine, monkeypatch, case):
    import io, os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.llm.client import Response, ToolCall
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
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
    model.coalesce_tools = {'quick_profile', tool}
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
        assert not claims and answer["requirement_outcomes"][0]["status"] == "evidence_insufficient", answer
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
def test_s3_normal_q12_mixed_mapping_r09_concurrent_card_resume_actual_answer(engine,restart):
    import io,hashlib,os
    from pathlib import Path
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context
    from threading import Barrier
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import UserConfirmationRequired,SuspendedForConfirmation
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
    manager=AgentManager(client_factory=lambda **kw:script,auxiliary_client_factory=lambda:script);app=create_app();app.config["agent_manager"]=manager
    raw=pd.DataFrame({"day":pd.date_range("2026-09-01",periods=12),"amount":[10]*6+[20]*6}).to_csv(index=False).encode();sid="s3_normal_q12_r09_"+str(restart)
    def events(response):return [(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
    with app.test_client() as http:
        ticket=http.post('/api/upload',data={"file":(io.BytesIO(raw),'comparison.csv')},content_type='multipart/form-data').get_json();script.ticket=ticket
        assert ticket['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
        first=events(http.post('/api/chat',json={'session_id':sid,'message':content,'uploads':[ticket]}));loop=manager.get(sid);service=loop._confirmation_runtime();active=service.checkpoint(sid)
        out=Path(os.environ['DATA_AGENT_S3_ASK_EVIDENCE']);(out/('normal_q12_r09_first_'+str(restart)+'.json')).write_text(json.dumps({'first':first,'active':active.to_dict() if active else None,'provider_calls':0},ensure_ascii=False,indent=2),encoding='utf-8')
        assert len([d for e,d in first if e=='turn_end' and d['status']=='suspended'])==1 and active is not None
        assert active.source=='host_necessary_scope.v1' and 'measurement_mapping' not in active.resolution_params
        assert {o.value for o in active.options}=={'split6','revise_scope'}
        from data_agent.agent.publication.turns import RequestFrame
        frame=RequestFrame.capture(loop);source=json.loads(frame.request_source_json)['message_ref']
        repeated=deepcopy(scope_proposal)
        for choice in repeated['choices']:
            choice['results'][0]['source_ref']=source;choice['explicit_limit_refs']=[source]
        barrier=Barrier(2)
        def arrive(index):
            with use_agent_context(loop.context):
                barrier.wait(timeout=10)
                return loop._suspend_for_confirmation_request(UserConfirmationRequired(question=question['question'],options=[],context=ask['questions'],measurement_mapping=ask['measurement_mapping'],necessary_scope=encode(repeated)),turn_id='arrival_'+str(index),frame=frame)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(copy_context().run,arrive,index) for index in range(2)];same=[f.result(timeout=20) for f in futures]
        assert all(isinstance(r,SuspendedForConfirmation) and r.confirmation_id==active.confirmation_id for r in same)
        assert len(service._store(sid).load_records())==1
        assert all({option['value'] for option in r.options}=={'split6','revise_scope'} for r in same)
        answer_text='split6' 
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
    assert [name for name in script.calls if name!="tool_search"]==['start_analysis','ask_user_question','compare_periods']
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,body,'md',reply_id=owner['reply_id'])
    assert exported['status']=='exported';md=(cfg.sessions_resolved/sid/'reports'/exported['artifact_path'].split('/')[-1]).read_text(encoding='utf-8');assert body in md
    (out/('normal_q12_r09_'+str(restart)+'.json')).write_text(json.dumps({'raw_hex':raw.hex(),'ticket':ticket,'first':first,'final':final,'answer':answer,'saved':saved,'refreshed':refreshed,'calls':script.calls,'record':service.get(sid,active.confirmation_id).to_dict(),'provider_calls':0},ensure_ascii=False,indent=2),encoding='utf-8');(out/('normal_q12_r09_'+str(restart)+'.md')).write_text(md,encoding='utf-8')

