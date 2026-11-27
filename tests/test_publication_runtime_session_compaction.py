"""Session compaction, original tool records, and failed summary persistence."""

import hashlib
import io
import json
from pathlib import Path

import pytest

from data_agent.agent import compact

from tests.support.publication_runtime import _NativeProductModel
from tests.test_trusted_publication_runtime import _s3_distribution_id_save
from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine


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


def test_s3_original_e07_normal_app_failed_summary_persistence_with_existing_bad_copy_keeps_original(http_engine,monkeypatch):
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 import data_agent.agent.loop as lm
 _,cfg=http_engine;monkeypatch.setattr(cfg,'model_context_tokens',1000000);monkeypatch.setattr(cfg,'model_max_input_tokens',884000);monkeypatch.setattr(cfg,'model_max_output_tokens',16000);monkeypatch.setattr(cfg,'max_tokens',16000)
 records=600;text='分析上传数据，将其命名为experiment；按amount降序交付全部600条原值。';params={'topn_sort_by':'amount','topn_ascending':False,'topn_n':records,'topn_columns':['amount','label'],'topn_output':'records'};model=_NativeProductModel(text,'experiment','top_n',{'name':'experiment','n':records,'sort_by':'amount','ascending':False,'columns':'amount,label'},[{'kind':'table','scope':{'datasets':['experiment'],'metrics':['amount','label'],'parameters':params}}], authorization_permissions='all');manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;sid='compact_integrity';seen=[];real_store=compact._persist_tool_output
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


def test_normal_agentloop_opaque_call_id_and_summary_failure_cannot_escape(http_engine,monkeypatch):
 import io
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 from data_agent.llm.client import ToolCall
 import data_agent.agent.loop as lm
 _,cfg=http_engine;monkeypatch.setattr(cfg,'model_context_tokens',1000000);monkeypatch.setattr(cfg,'model_max_input_tokens',884000);monkeypatch.setattr(cfg,'model_max_output_tokens',16000);monkeypatch.setattr(cfg,'max_tokens',16000);sid='opaque_id';attempts=[];failures=[];real=Path.open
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
