"""Original evidence references, cache revalidation, and tool budgets across sessions."""
from tests.support.component_drafts import model_product_slots
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from data_agent.agent.publication import runtime as _publication_owner

import hashlib
import io
import json
import os
from pathlib import Path

import pytest

from data_agent.agent.publication.contracts import encode

from tests.support.publication_runtime import (
    _NativeProductModel,
    audit_execution_errors,
    draft,
    published_refs,
    request,
)
from tests.test_trusted_publication_semantics import engine, execute
from tests.test_shared_contract_normal_chains import engine as http_engine
from tests.support.publication_inputs import load_original_input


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
  from data_agent.llm.client import _tool_payload
  c=get_config();v=json.loads(system.split('</accepted_answer_contract>\n',1)[1]);pol=resolve_request_budget(c.model_id,c,c.max_tokens)
  names={(t.get('function') or t)['name'] for t in tools or []}
  self.requests.append({'view':v,'tools_closed':not names or names<={'submit_answer'},'offered_tools':sorted(names),'budget':pol.estimate([{'role':'system','content':system}]+messages,_tool_payload(tools) if tools else None)})


@pytest.mark.parametrize('mode',['soft','hard'])
def test_s3_original_e05_normal_large(engine,monkeypatch,mode):
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 origin,cfg=engine;origin._reset_turn_tracking()
 monkeypatch.setattr(cfg,'model_context_tokens',1000000);monkeypatch.setattr(cfg,'model_max_input_tokens',884000 if mode=='soft' else 120000);monkeypatch.setattr(cfg,'model_max_output_tokens',16000);monkeypatch.setattr(cfg,'max_tokens',16000)
 name='experiment';n=3000;text='分析上传数据，将其命名为experiment；按amount降序交付全部3000条amount和label记录，保持完整尾部和原值。'+('并解释排行含义。' if mode=='hard' else '不添加解释。')
 args={'name':name,'sort_by':'amount','ascending':False,'n':n,'columns':'amount,label'};params={'topn_sort_by':'amount','topn_ascending':False,'topn_n':n,'topn_columns':['amount','label'],'topn_output':'records'}
 model=_S3OriginalBudgetModel(text, name, 'top_n', args, [{'kind': 'table', 'scope': {'datasets': [name], 'metrics': ['amount', 'label'], 'parameters': params}}], preparatory_calls=[('start_analysis',{'datasets':[name]})], product_filters=[{'kind':'claim','tool':'top_n','parameters':params}], authorization_permissions=('load_data','start_analysis','top_n','tool_search'));model.explain=mode=='hard';manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;sid='original_e05_'+mode
 raw=('amount,label\n'+''.join(str(i)+','+'字段'*30+str(i)+'\n' for i in range(n))).encode()
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;resp=h.post('/api/chat',json={'session_id':sid,'message':text,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in resp.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=h.get('/api/sessions/'+sid).get_json()
 saved=load_session(sid);msg=saved['messages'][-1];answer=read_answer(sid,msg['answer_ref']) if msg.get('answer_ref') else None
 _s3_budget_output(cfg,'normal_'+mode,{'requests':model.requests,'calls':model.calls,'events':events,'saved':saved,'answer':answer,'ticket':ticket,'raw_sha256':hashlib.sha256(raw).hexdigest(),'session_dir':str(cfg.sessions_resolved/sid),'provider_calls':0,'refresh':refresh},model=model)
 assert answer is not None,events
 assert [name for name in model.calls if name!="tool_search"]==["load_data",'start_analysis','top_n']
 assert all(x['budget']['tokens']<=x['budget']['input_allowance'] for x in model.requests)
 final=model.requests[-1]['view'];assert bool(final.get('model_view_issue'))==(mode=='hard'),[(len(x['view'].get('claims',[])),x['budget']['tokens'],x['view'].get('model_view_issue')) for x in model.requests]
 claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim')];rows=next(c['value'] for c in claims if isinstance(c['value'],list));assert len(rows)==n and rows[0]['amount']==2999 and rows[-1]['amount']==0
 assert '| 2999 |' in answer['body'] and '| 0 |' in answer['body']
 # The full published AA is a separate reader from the 91-page raw result.
 # Read every view page at its unchanged 2000-character bound, sharing only
 # this immutable read segment. Keep the whole text once plus page metadata.
 from data_agent.agent.publication import accepted_answers,answer_source
 from tests.support.sdk_metrics import measured_native_calls
 import time
 reference=msg['answer_ref'];path=cfg.sessions_resolved/sid/reference['path'];physical=path.read_bytes()
 parse=accepted_answers._parse_accepted_answer;decoded=[]
 def actual_parse(*args,**kwargs):
  decoded.append(args[1]['answer_id'])
  return parse(*args,**kwargs)
 monkeypatch.setattr(accepted_answers,'_parse_accepted_answer',actual_parse)
 pages=[];pieces=[];reads={};offset=0;wall=time.perf_counter_ns();cpu=time.process_time_ns()
 with measured_native_calls('original_e05_full_aa_'+mode):
  while True:
   page=answer_source.source_page(manager.get(sid).context,reference['path'],
    expected_sha256=reference['sha256'],source_answer=reference['answer_id'],scope='turn',
    offset=offset,max_chars=2000,limit=None,reads=reads)
   assert page['offset']==offset and page['end_offset']==offset+len(page['content'])
   assert page['returned_chars']<=2000 and page['sha256']==reference['sha256'].removeprefix('sha256:')
   pieces.append(page['content']);pages.append({k:v for k,v in page.items() if k!='content'})
   if page['next_offset'] is None:break
   assert page['next_offset']==page['end_offset']>offset
   offset=page['next_offset']
 wall=time.perf_counter_ns()-wall;cpu=time.process_time_ns()-cpu
 restored=''.join(pieces);view=json.loads(restored);view_sha='sha256:'+hashlib.sha256(restored.encode()).hexdigest()
 assert decoded==[reference['answer_id']]
 assert len(reads['views'])==len(reads['source_texts'])==1
 assert all(page['view_sha256']==view_sha for page in pages)
 assert [p['offset'] for p in pages]==list(range(0,len(restored),2000))
 assert pages[-1]['end_offset']==len(restored) and pages[-1]['next_offset'] is None
 expected=[{'amount':i,'label':'字段'*30+str(i)} for i in range(2999,-1,-1)]
 assert rows==expected and view['body']==answer['body']
 assert next(c['value'] for c in view['claims'] if isinstance(c['value'],list))==expected
 assert path.read_bytes()==physical
 _s3_budget_output(cfg,'full_aa_reader_'+mode,{'view_text':restored,'pages':pages,
  'view_sha256':view_sha,'aa_bytes':len(physical),'body_bytes':len(answer['body'].encode()),
  'snapshot_bytes':len(encode(answer['source_snapshot']).encode()),
  'trace_bytes':len(encode(answer['render_trace']).encode()),'wall_ns':wall,'cpu_ns':cpu,
  'parse_count':len(decoded),'projection_entries':len(reads['views']),
  'serialization_entries':len(reads['source_texts']),'provider_calls':0})
 if mode=='soft':assert final['model_view_budget']['expanded_past_soft_target']
 else:assert answer['requirement_outcomes'][0]['status']=='partial' and '预算' in answer['requirement_outcomes'][0]['reason']


@pytest.mark.parametrize('codec',['original','unicode_crlf'])
def test_s3_original_e05_reference_reader_all_pages(engine,codec):
 import pandas as pd
 from data_agent.agent.publication.runtime import model_publication_context
 from data_agent.tools.registry import registry
 from tests.support.publication_runtime import native_operation_request,native_tool_receipt
 loop,cfg=engine;frame=pd.DataFrame({'amount':range(3000),'label':['row-'+str(i) for i in range(3000)]})
 source=cfg.workspace_resolved/'inbox/large-orders.csv';source.parent.mkdir(parents=True,exist_ok=True);frame.to_csv(source,index=False)
 loaded,input_result=load_original_input(loop,source,'orders',action='reload_data');assert loaded and input_result['status']=='loaded'
 native_operation_request(loop,'报告全部条数',['top_n','read_file'])
 rid,_=native_tool_receipt(loop,'automatic','top_n',{'name':'orders','n':3000})
 host=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop);before=host.as_dict();v=json.loads(_publication_owner.publication_prompt(loop).split('</accepted_answer_contract>\n',1)[1])
 d=next(x for x in v['product_details'] if x['receipt_id']==rid);fp=cfg.sessions_resolved/loop.session_id/d['result_ref'];raw=fp.read_bytes();digest=hashlib.sha256(raw).hexdigest();args={'path':d['result_ref'],'expected_sha256':d['file_sha256'],'offset':0}
 from data_agent.tools.file_ops import _read_file_page
 # The second text codec keeps every original record/value and exercises real
 # Unicode and CRLF bytes at the same bounded reader, without host preparation.
 if codec=='unicode_crlf':
  payload=json.loads(raw)
  payload['reader_note']='完整 Unicode 文本 🙂'
  raw=json.dumps(payload,ensure_ascii=False,indent=2).replace('\n','\r\n').encode('utf-8')
  fp=cfg.workspace_resolved/'inbox/complete-unicode-crlf.json'
  fp.write_bytes(raw)
 digest=hashlib.sha256(raw).hexdigest()
 text=raw.decode('utf-8').replace('\r\n','\n').replace('\r','\n')
 pages=[];offset=0
 from tests.support.sdk_metrics import measured_native_calls
 with measured_native_calls('original_e05_reader_'+codec):
  while True:
   page=_read_file_page(fp,str(fp),offset=offset,max_chars=2000,expected_sha256=digest)
   pages.append(page)
   assert page['offset']==offset and page['sha256']==digest and page['max_chars']==2000
   assert page['end_offset']==offset+len(page['content']) and page['returned_chars']<=2000
   if page['next_offset'] is None:break
   assert page['next_offset']==page['end_offset']>offset
   offset=page['next_offset']
 restored=''.join(page['content'] for page in pages)
 assert restored==text
 assert len(pages)==91 and [page['offset'] for page in pages]==list(range(0,len(text),2000))
 detail=json.loads(restored)
 assert len(detail['records'])==3000 and detail['records'][0]['amount']==2999 and detail['records'][-1]['amount']==0
 assert detail['records'][-1]['label']=='row-0' and fp.read_bytes()==raw
 if codec=='unicode_crlf':
  assert b'\r\n' in raw and detail['reader_note']=='完整 Unicode 文本 🙂'
 _s3_budget_output(cfg,'reader_'+codec,{'reference':d,'physical_sha256':digest,
  'raw_hex':raw.hex(),'pages':pages,'successful_pages':len(pages),'provider_calls':0})
 assert host.as_dict()==before


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('fault',['none','hash','tail'])
def test_s3_original_e05_reference_cross_interface(engine,route,fault):
 import pandas as pd
 from data_agent.agent.publication.runtime import model_publication_context
 from data_agent.tools.registry import registry
 from tests.support.publication_runtime import native_operation_request,native_tool_receipt
 loop,cfg=engine;frame=pd.DataFrame({'amount':range(3000),'label':['row-'+str(i) for i in range(3000)]})
 source=cfg.workspace_resolved/'inbox/large-orders.csv';source.parent.mkdir(parents=True,exist_ok=True);frame.to_csv(source,index=False)
 loaded,input_result=load_original_input(loop,source,'orders',action='reload_data');assert loaded and input_result['status']=='loaded'
 native_operation_request(loop,'报告全部条数',['top_n','read_file'])
 rid,_=native_tool_receipt(loop,'automatic','top_n',{'name':'orders','n':3000})
 host=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop);before=host.as_dict();v=json.loads(_publication_owner.publication_prompt(loop).split('</accepted_answer_contract>\n',1)[1])
 d=next(x for x in v['product_details'] if x['receipt_id']==rid);fp=cfg.sessions_resolved/loop.session_id/d['result_ref'];raw=fp.read_bytes();digest=hashlib.sha256(raw).hexdigest();args={'path':d['result_ref'],'expected_sha256':d['file_sha256'],'offset':0}
 if fault=='hash':args['expected_sha256']='0'*64
 if fault=='tail':fp.write_bytes(raw+b'changed')
 pages=[];routed=[]
 text_view=raw.decode().replace('\r\n','\n').replace('\r','\n')
 last=(len(text_view)-1)//2000*2000
 from tests.support.sdk_metrics import measured_native_calls
 with measured_native_calls('original_e05_'+route+'_'+fault):
  for offset in dict.fromkeys((0,2000,last)):
   args['offset']=offset
   page_receipt,page=native_tool_receipt(loop,route,'read_file',args)
   routed.append({'offset':offset,'receipt_id':page_receipt,'result':page})
   if page.get('error'):
    assert not page_receipt
    break
   assert page_receipt and page['content']==text_view[offset:offset+2000]
   assert page['max_chars']==2000 and page['sha256']==digest
   assert page['offset']==offset and page['end_offset']==offset+len(page['content'])
   pages.append(page)
 _s3_budget_output(cfg,'cross_'+route+'_'+fault,{'view':v,'host':before,'reference':d,
  'physical_sha256':digest,'raw_hex':raw.hex(),'routed_pages':routed,
  'successful_pages':len(pages),'provider_calls':0})
 if fault!='none':
  assert not pages and page['error_type']==('file_changed' if fault=='hash' else 'execution_not_authorized')
 else:
  assert len(routed)==3 and routed[0]['offset']==0
  assert pages[0]['next_offset']==routed[1]['offset']==2000
  assert pages[-1]['next_offset'] is None and pages[-1]['end_offset']==len(text_view)
 assert host.as_dict()==before


class _S3OriginalReferenceModel(_S3OriginalBudgetModel):
 def __init__(self,*a,fault=False,**kw):super().__init__(*a, **kw);self.read_step=0;self.pages=[];self.reference=None;self.fault=fault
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
    # Wrong SHA rejects this exact read. The independently computed count
    # remains legal; do not invent a transport failure from a recoverable call.
    assert page['error_type']=='file_changed'
  response=super().chat(messages,system=system,tools=tools,**kw)
  if main and response.tool_calls[0].name=='submit_answer':
   response.tool_calls[0].arguments['products']=[slot for slot,p in model_product_slots(v).items()
    if p.get('target',{}).get('business_product',{}).get('parameters',{}).get('topn_output')=='n']
  return response


@pytest.mark.parametrize('fault',[False,True])
def test_s3_original_e05_normal_original_detail_read(http_engine,monkeypatch,fault):
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 _,cfg=http_engine;monkeypatch.setattr(cfg,'model_context_tokens',1000000);monkeypatch.setattr(cfg,'model_max_input_tokens',884000);monkeypatch.setattr(cfg,'model_max_output_tokens',16000);monkeypatch.setattr(cfg,'max_tokens',16000)
 text='分析上传数据，将其命名为experiment；只报告按amount降序排行的返回记录条数，n=3000，不展示排行明细，不解释。';params={'topn_sort_by':'amount','topn_ascending':False,'topn_n':3000,'topn_columns':['amount','label'],'topn_output':'n'};model=_S3OriginalReferenceModel(text, 'experiment', 'top_n', {'name': 'experiment', 'n': 3000, 'sort_by': 'amount', 'ascending': False, 'columns': 'amount,label'}, [{'kind': 'measurement', 'scope': {'datasets': ['experiment'], 'metrics': ['amount', 'label'], 'quantity': 'count', 'parameters': params}}], fault=fault, authorization_permissions=('load_data','top_n','read_file','tool_search'));manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;sid='original_e05_reference_'+str(fault);raw=('amount,label\n'+''.join(str(i)+',row-'+str(i)+'\n' for i in range(3000))).encode()
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;resp=h.post('/api/chat',json={'session_id':sid,'message':text,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in resp.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
 saved=load_session(sid);msg=saved['messages'][-1];answer=read_answer(sid,msg['answer_ref']) if msg.get('answer_ref') else None
 _s3_budget_output(cfg,'normal_reference_'+str(fault),{'requests':model.requests,'calls':model.calls,'pages':model.pages,'reference':model.reference,'events':events,'saved':saved,'answer':answer,'ticket':ticket,'raw_sha256':hashlib.sha256(raw).hexdigest(),'session_dir':str(cfg.sessions_resolved/sid),'provider_calls':0},model=model)
 if fault:
  loop=manager.get(sid)
  issues=[value for kind,value in events if kind=='tool_issue']
  assert any(value['name']=='read_file' and value['code']=='file_changed' for value in issues)
  reads=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='read_file']
  assert len(reads)==1 and reads[0]['arguments']['offset']==0
  assert model.pages[-1]['error_type']=='file_changed'
  assert audit_execution_errors(loop.messages)==''
 assert answer is not None,events
 assert [name for name in model.calls if name!="tool_search"]==["load_data",'top_n','read_file','read_file'] and len(model.pages)==2,events
 assert '3000' in answer['body'] and 'row-0' not in answer['body']
 if fault:assert 'file_changed' in encode(model.pages[-1])
 else:assert 'row-0' in model.pages[-1]['content'] and model.pages[-1]['sha256']==model.reference['file_sha256']


@pytest.mark.parametrize('change',['new_receipt','tamper','missing'])
def test_s3_original_e09_cached_publication_refreshes_exact_evidence(engine,change):
 from data_agent.session.history import load_canonical_history
 from data_agent.agent.publication.contracts import PreparedDraft,ContractError
 from data_agent.agent.publication.service import PublicationService
 loop,cfg=engine;request(loop,'报告当前真实行数',{'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}});rid,_=execute(loop,'describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]});first=component_snapshot(loop);before=first.as_dict();old_service=PublicationService(first);loop._publication_service=old_service;assert not getattr(loop,"_publication_audit_used",False)
 receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid);path=cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path'];physical=path.read_bytes()
 if change=='new_receipt':execute(loop,'describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})
 elif change=='tamper':path.write_bytes(physical+b'changed')
 else:path.unlink()
 second=component_snapshot(loop);assert second.digest!=first.digest and first.as_dict()==before
 with pytest.raises(ContractError) as stale:_publication_owner.publish(loop,PreparedDraft(draft(first),first.digest))
 reason={"code":stale.value.code,"reason":str(stale.value)};assert stale.value.code=="request_terminal_draft"
 second=component_snapshot(loop)  # Recheck after rejected issued identity; no second review budget is granted.
 body,error=component_candidate(loop,snapshot=second,sections=_component_json.loads(draft(second)).get('sections', []));assert error is None;answer=loop._accepted_answer;assert loop._publication_service is not old_service
 assert answer['source_snapshot']==second.as_dict() and answer['snapshot_digest']==second.digest
 assert persist_component_answer(loop,{'role':'assistant'},body) is None
 saved=load_canonical_history(loop.session_id)
 _s3_budget_output(cfg,'cache_'+change,{'before':before,'first_digest':first.digest,'after':second.as_dict(),'answer':answer,'saved':saved.messages,'old_draft_rejection':reason,'source_path':str(path),'source_preimage_hex':physical.hex(),'provider_calls':0})
 if change=='new_receipt':assert answer['requirement_outcomes'][0]['status']=='answered' and len(second.as_dict()['claims'])>len(before['claims'])
 else:assert not second.as_dict()['claims'] and answer['requirement_outcomes'][0]['status'] in {'not_computed','evidence_insufficient'} and '已完成' not in body


@pytest.mark.parametrize('change',['tamper','missing'])
def test_s3_original_e09_normal_app_late_evidence_change_cannot_commit_old_package(http_engine,monkeypatch,change):
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 from data_agent.agent.publication import runtime
 _,cfg=http_engine;
 text='分析上传数据，将其命名为experiment；按amount降序交付全部四组原值。';params={'topn_sort_by':'amount','topn_ascending':False,'topn_n':4,'topn_columns':['group','amount'],'topn_output':'records'};model=_S3OriginalBudgetModel(text, 'experiment', 'top_n', {'name': 'experiment', 'n': 4, 'sort_by': 'amount', 'ascending': False, 'columns': 'group,amount'}, [{'kind': 'table', 'scope': {'datasets': ['experiment'], 'metrics': ['group', 'amount'], 'parameters': params}}], preparatory_calls=[('start_analysis',{'datasets':['experiment']})], product_filters=[{'kind':'claim','tool':'top_n','parameters':params}], authorization_permissions=('load_data','start_analysis','top_n','tool_search'));manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;sid='original_e09_'+change;seen=[];original=runtime.publish
 def late(loop,raw):
  if loop.session_id==sid and not seen:
   seen.append({'raw':raw,'issued_snapshot':loop._publication_runtime[1].as_dict(),'issued_digest':loop._publication_runtime[1].digest});receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='top_n');path=cfg.sessions_resolved/sid/receipt['detail_ref']['path'];seen[0]['path']=str(path);seen[0]['preimage_hex']=path.read_bytes().hex()
   if change=='tamper':path.write_bytes(path.read_bytes()+b'changed')
   else:path.unlink()
  try:
   result=original(loop,raw)
   if result[1] is not None:
    seen[0]['returned_error']=result[1]
   return result
  except runtime.ContractError as exc:
   seen[0]['failure_code']=exc.code;seen[0]['failure_reason']=str(exc);raise
 monkeypatch.setattr(runtime,'publish',late)
 from data_agent.agent.publication import snapshots
 verify=snapshots._verify_publication_products
 def observe_products(loop,host,read):
  try:return verify(loop,host,read)
  except (runtime.ContractError,FileNotFoundError) as exc:
   if loop.session_id==sid and seen:
    seen[0].setdefault('commit_product_failure',{'type':type(exc).__name__,'code':getattr(exc,'code',None)})
   raise
 monkeypatch.setattr(snapshots,'_verify_publication_products',observe_products)
 commit=runtime.commit
 def observe_commit(loop,*args,**kw):
  result=commit(loop,*args,**kw)
  if loop.session_id==sid and seen:seen[0]['commit_error']=result
  return result
 monkeypatch.setattr(runtime,'commit',observe_commit)
 raw=b'group,amount\nA,1\nB,2\nC,3\nD,999\n'
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;resp=h.post('/api/chat',json={'session_id':sid,'message':text,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in resp.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=h.get('/api/sessions/'+sid).get_json()
 saved=load_session(sid);last=saved['messages'][-1];answer=read_answer(sid,last['answer_ref']) if last.get('answer_ref') else None
 _s3_budget_output(cfg,'normal_cache_'+change,{'fault':seen,'calls':model.calls,'requests':model.requests,'events':events,'saved':saved,'refresh':refresh,'answer':answer,'provider_calls':0},model=model)
 assert answer is None and len(seen)==1 and [name for name in model.calls if name!='tool_search']==['load_data','start_analysis','top_n'],events
 assert [d['status'] for k,d in events if k=='turn_end']==['failed']
 assert not any(m.get('answer_ref') for m in saved['messages'])
 assert not any('| D | 999 |' in str(d.get('text','')) for k,d in events if k=='text_delta')
 loop=manager.get(sid)
 assert seen[0]['commit_product_failure']==({'type':'ContractError','code':'result_file_digest'}
   if change=='tamper' else {'type':'FileNotFoundError','code':None})
 assert 'publication_snapshot' in seen[0]['commit_error']
 assert not loop.context.analysis_state.accepted_answers


@pytest.mark.parametrize('behavior',['answer','tool_again','transport','savefail'])
def test_s3_original_e10_normal_app_tool_budget_preserves_independent_fact_and_missing_goal(http_engine,monkeypatch,behavior):
 from data_agent.agent.loop import AgentLoop
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 _,cfg=http_engine;original=AgentLoop._prepare_analysis_turn;sid='e10_'+hashlib.sha256(behavior.encode('utf-8')).hexdigest()[:8]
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
   if '<accepted_answer_contract>' in system and names and names<={'submit_answer'}:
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
 text='分析上传数据，将其命名为experiment；报告原表行数和按amount降序的全部四组记录，保留无法计算的具体缺口。';params={'topn_sort_by':'amount','topn_ascending':False,'topn_n':4,'topn_columns':['group','amount'],'topn_output':'records'};model=FinalizationModel(text, 'experiment', 'top_n', {'name': 'experiment', 'n': 4, 'sort_by': 'amount', 'ascending': False, 'columns': 'group,amount'}, [{'kind': 'measurement', 'scope': {'datasets': ['experiment'], 'quantity': 'rows'}}, {'kind': 'table', 'scope': {'datasets': ['experiment'], 'metrics': ['group', 'amount'], 'parameters': params}}], preparatory_calls=[('describe_dataset', {'name': 'experiment','record_count':True,'sum_columns':[]})], expected_result_available=False, batch_actions=False, authorization_permissions=('load_data','describe_dataset','top_n','tool_search'));manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;raw=b'group,amount\nA,1\nB,2\nC,3\nD,999\n'
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;response=h.post('/api/chat',json={'session_id':sid,'message':text,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=h.get('/api/sessions/'+sid).get_json()
 saved=load_session(sid);msg=saved['messages'][-1];answer=read_answer(sid,msg['answer_ref']) if msg.get('answer_ref') else None;state=manager.get(sid).context.analysis_state;turn=manager.get(sid).context.turn_state
 _s3_budget_output(cfg,'normal_tool_budget_'+behavior,{'events':events,'saved':saved,'refresh':refresh,'answer':answer,'receipts':state.tool_receipts,'calls':model.calls,'requests':model.requests,'executed_nonmeta_calls':turn.tool_calls,'max_tool_calls':turn.budget.max_tool_calls,'provider_calls':0},model=model)
 assert model.requests and model.requests[-1]['tools_closed']
 assert model.requests[-1]['offered_tools']==['submit_answer']
 assert len(model.requests)<=5, 'A closed tool response cannot request repeated main rounds.'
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
 # Execution-guard refusal also closes this loop's execution phase; the
 # BudgetExceeded capacity classification itself remains a separate rule.
 assert BudgetExceeded('guard',code=cause).closes_tools == (cause in {'tool_calls','elapsed_time','fallback_calls'})
 closes=True
 assert bool(loop._turn_budget_exhaustion)==closes and bool(loop._turn_finalization_mode)==closes
 offered={t['name'] for t in loop._tools_for_current_round()}
 if closes:
  assert offered=={'submit_answer'}
  assert not any(e['type']=='error' for e in events)
 else:assert 'describe_dataset' in offered
 messages=[m for m in loop.messages if m.get('tool_call_id')=='blocked'];assert len(messages)==1
 issue=json.JSONDecoder().raw_decode(messages[0]['content'])[0]
 assert issue['code']==cause and issue['phase']=='admission'
 assert not any(r['tool_name']=='describe_dataset' for r in loop.context.analysis_state.tool_receipts)
 _s3_budget_output(cfg,'executor_'+route+'_'+cause,{'events':events,'messages':loop.messages,'budget_closed':loop._turn_budget_exhaustion,'tool_receipts':loop.context.analysis_state.tool_receipts,'provider_calls':0})
