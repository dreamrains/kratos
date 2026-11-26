from data_agent.llm.client import ToolCall
from data_agent.agent import operation_effects
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from tests.support.publication_runtime import audit_execution_errors
from tests.support.publication_runtime import audit_reasons
from tests.test_trusted_publication_semantics import engine
"""Publication contract tests: extensions. Shared fixtures have one owner."""
from copy import deepcopy
from data_agent.agent.publication.contracts import encode
from data_agent.session.history import load_session
from data_agent.session.history import save_session
from data_agent.tools.registry import ToolRegistry
from data_agent.tools.registry import registry
from pathlib import Path
from tests.support.native_publication_cases import _operation_spec
from tests.test_trusted_publication_semantics import execute
from types import SimpleNamespace
import asyncio
import builtins
import hashlib
import io
import json
import pytest
from tests.support.publication_runtime import _NativeProductModel, draft, request,native_tool_receipt,native_operation_request,native_method_result

_SKILLS_CATALOG_OUT=Path('tmp/s3-skills-catalog-20261013-r1')


_SKILLS_CATALOG_CASE_OUT=_SKILLS_CATALOG_OUT


def _setup_skills_catalog(engine, tmp_path, monkeypatch, empty):
 import data_agent.skills.catalogue as catalogue
 import data_agent.tools.skill_tools as tools
 root=tmp_path/'method_materials';root.mkdir()
 if not empty:
  for name in ['catalog_on','catalog_off']:
   p=root/name/'SKILL.md';p.parent.mkdir();p.write_text('---\nname: '+name+'\ndescription: Catalogue fixture\nversion: "1.0"\n---\nFixture reference only.',encoding='utf-8')
 monkeypatch.setattr(catalogue,'MATERIALS_ROOT',root)
 monkeypatch.setattr(tools,'MATERIALS_ROOT',root)
 return catalogue,root


@pytest.mark.parametrize('empty',[False,True])
@pytest.mark.parametrize('route',['store','registry'])
def test_actual_skill_catalogue_can_be_empty_without_missing_data(engine,tmp_path,monkeypatch,empty,route):
 owner,root=_setup_skills_catalog(engine,tmp_path,monkeypatch,empty)
 loop,_=engine
 if route=='store':result={'skills':owner.method_catalogue()[0]}
 else:
  native_operation_request(loop,'仅列出当前静态方法目录，保真实空目录及所有来源字节。',['list_skills'])
  rid,result=native_tool_receipt(loop,'registry','list_skills',{});assert rid,result
 assert len(result['skills'])==(0 if empty else 2)
 for row in result['skills']:
  assert set(row)=={'name','description','version','path','sha256'}
  assert row['sha256']=='sha256:'+hashlib.sha256(owner.method_path(row['path']).read_bytes()).hexdigest()


@pytest.mark.parametrize('empty',[False,True])
def test_normal_standalone_skill_catalogue_delivers_actual_scope(engine,tmp_path,monkeypatch,empty):
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 _,cfg=engine;owner,root=_setup_skills_catalog(engine,tmp_path,monkeypatch,empty);sid='skills_catalog_'+str(empty)
 content='只列出当前静态分析方法材料名称、说明及版本；空目录也如实列出，不需要数据文件。'
 script=_NativeProductModel(content,'','list_skills',{},[_skills_catalog_spec()]);manager=AgentManager(client_factory=lambda **kw:script,auxiliary_client_factory=lambda:script);app=create_app();app.config['agent_manager']=manager
 with app.test_client() as http:
  response=http.post('/api/chat',json={'session_id':sid,'message':content});refreshed=http.get('/api/sessions/'+sid).get_json()
 saved=load_session(sid);answer=read_answer(sid,saved['messages'][-1]['answer_ref']) if saved['messages'][-1].get('answer_ref') else None
 assert answer is not None and answer['requirement_outcomes'][0]['status']=='answered'
 assert answer['source_snapshot']['data_identities']=={} and len(answer['source_snapshot']['claims'])==1
 assert answer['source_snapshot']['claims'][0]['value']==owner.method_catalogue()[0]
 assert '单位未知' not in answer['body'] and (not empty or '0项' in answer['body'])
 from data_agent.tools.report import export_assistant_reply
 export=export_assistant_reply(sid,answer['body'],'md');assert export['status']=='exported'
 md=cfg.sessions_resolved/sid/'reports'/export['artifact_path'].split('/')[-1];assert answer['body'] in md.read_text(encoding='utf-8')
 assert refreshed['messages'][-1]['content']==answer['body']


def _skills_catalog_spec():
 return {'kind':'table','scope':{'parameters':{'catalog_scope':'current_visible','catalog_output':'skills'}}}


@pytest.mark.parametrize('fault',['result','missing_binding','session','permission','directories','file_sha','snapshot_sha','arguments','source','add_source','remove_source','configuration'])
def test_skills_catalog_rejects_tampered_result_source_configuration_and_loading(engine,tmp_path,monkeypatch,fault):
 from data_agent.agent.publication.native import resolve_native_products
 from tests.test_r3_comparison_host_claims import _tamper
 import data_agent.skills.catalogue as catalogue
 import data_agent.tools.skill_tools as tools
 loop,cfg=engine;owner,root=_setup_skills_catalog(engine,tmp_path,monkeypatch,False);rid,result=execute(loop,'list_skills',{});receipt=loop.context.analysis_state.tool_receipts[-1]
 if fault=='result':result['skills'][0]['description']='forged description';_tamper(loop,cfg,rid,result)
 elif fault=='missing_binding':receipt.pop('skills_binding')
 elif fault in {'session','permission','directories','file_sha','snapshot_sha'}:
  binding=receipt['skills_binding']
  if fault=='session':binding['session_id']='another_session'
  elif fault=='permission':binding['permission_scope']='another_permission'
  elif fault=='directories':binding['directories'][0]['path']=str(tmp_path/'another')
  elif fault=='file_sha':binding['files'][0]['sha256']='sha256:'+'0'*64
  else:binding['snapshot_sha256']='sha256:'+'0'*64
 elif fault=='arguments':receipt['arguments']={'name':'catalog_on'}
 elif fault=='source':(root/'catalog_on/SKILL.md').write_text('changed source',encoding='utf-8')
 elif fault=='add_source':p=root/'new/SKILL.md';p.parent.mkdir();p.write_text('new source',encoding='utf-8')
 elif fault=='remove_source':(root/'catalog_on/SKILL.md').unlink()
 else:monkeypatch.setattr(catalogue,'MATERIALS_ROOT',tmp_path/'another');monkeypatch.setattr(tools,'MATERIALS_ROOT',tmp_path/'another')
 with pytest.raises((ValueError,OSError)):resolve_native_products(session_id=loop.session_id,receipt_id=rid)


@pytest.mark.parametrize('fault',['read_denied','parse_failure','missing_materials'])
def test_skills_catalog_unreadable_or_unverified_source_is_not_empty_success(engine,tmp_path,monkeypatch,fault):
 from data_agent.tools.skill_tools import _capture_skills_binding
 import data_agent.skills.catalogue as catalogue
 loop,cfg=engine;owner,root=_setup_skills_catalog(engine,tmp_path,monkeypatch,False)
 if fault=='read_denied':
  original=Path.read_bytes
  def read(path):
   if path.name=='SKILL.md':raise PermissionError('injected actual read denial')
   return original(path)
  monkeypatch.setattr(Path,'read_bytes',read)
 elif fault=='parse_failure':(root/'catalog_on/SKILL.md').write_text('---\n[invalid\n---\nbody',encoding='utf-8')
 else:monkeypatch.setattr(catalogue,'MATERIALS_ROOT',tmp_path/'absent')
 with pytest.raises((ValueError,OSError)):_capture_skills_binding(loop.context)
 native_operation_request(loop,'列出当前方法材料；来源不可读、坏元信息或目录缺失时须报告故障，不能称为空目录。',['list_skills'])
 rid,result=native_tool_receipt(loop,'automatic','list_skills',{})
 assert not rid and result['error_type']=='workspace_scope_guard_error' and 'skills' not in result
 assert not loop.context.analysis_state.accepted_answers


@pytest.mark.parametrize('kind',['measurement','forecast','chart','fit','series','scenario'])
def test_skills_catalog_cannot_borrow_dataset_or_method_authority(kind):
 from data_agent.agent.delivery_contracts import delivery_schema
 from jsonschema import Draft7Validator
 value=_skills_catalog_spec();value['kind']=kind
 if kind=='measurement':value['scope']['quantity']='count'
 assert list(Draft7Validator(delivery_schema()).iter_errors(dict(value,requirement_id='rq',label='wrong kind')))


@pytest.mark.parametrize('fault',['datasets','metrics','quantity','no_scope','wrong_scope','wrong_output'])
def test_skills_catalog_scope_requires_exact_metadata_only_boundary(fault):
 from data_agent.agent.delivery_contracts import validate_business_scope
 scope=_skills_catalog_spec()['scope']
 if fault=='datasets':scope['datasets']=['orders']
 elif fault=='metrics':scope['metrics']=['amount']
 elif fault=='quantity':scope['quantity']='mean'
 elif fault=='no_scope':scope['parameters'].pop('catalog_scope')
 elif fault=='wrong_scope':scope['parameters']['catalog_scope']='all_system_files'
 else:scope['parameters']['catalog_output']='unknown_catalogue'
 with pytest.raises(ValueError):validate_business_scope(scope,required=True,metadata=True)


_CONV_EXPORT_OUT=Path('tmp/s3-conversation-export-20261013-r1')
_CONV_EXPORT_MESSAGES=[{'role':'user','content':'原始问题 ORIGINAL_USER'}, {'role':'assistant','content':'历史原文 ORIGINAL_ASSISTANT。这里只是保存的旧会话文本，不能升级为当前数据事实。'}]


def _conv_capture(n,v):
 from data_agent.config import get_config
 cfg=get_config();p=_CONV_EXPORT_OUT/'evidence'/cfg.sessions_resolved.parents[1].name;p.mkdir(parents=True,exist_ok=True)
 with (p/(n+'.json')).open('x',encoding='utf-8') as f:json.dump(v,f,ensure_ascii=False,indent=2)


@pytest.mark.parametrize('route',['tool','registry','api'])
@pytest.mark.parametrize('fmt',['markdown','txt','pdf'])
def test_conv_export_format_agreement(engine,tmp_path,monkeypatch,route,fmt):
 from data_agent.web.app import create_app
 _,cfg=engine;loop=engine[0];sid=loop.session_id;save_session(_CONV_EXPORT_MESSAGES,sid)
 if route in {'tool','registry'}:
  loop.messages=deepcopy(load_session(sid)['messages']);loop._last_jsonl_idx=len(loop.messages)
  native_operation_request(loop,'仅将本会话已保存的公开原消息导出为'+fmt+'，不做新的数据计算。',['export_conversation'])
  response=native_method_result(loop,'export_conversation',{'format':fmt},route='direct' if route=='tool' else 'registry')
  result=response.data or json.loads(response.summary);status=None;mime=None
  if result.get('status')=='deferred':
   from tests.support.publication_runtime import finish_deferred_report
   result=finish_deferred_report(loop,'仅将本会话已保存的公开原消息导出为'+fmt+'，不做新的数据计算。',{'format':fmt})
 else:
  with create_app().test_client() as http:response=http.get('/api/sessions/'+sid+'/export?format='+fmt);result=response.get_json(silent=True) or {'raw':response.get_data(as_text=True)};status=response.status_code;mime=response.mimetype
 files=[{'path':str(p),'sha256':__import__('hashlib').sha256(p.read_bytes()).hexdigest()} for p in (cfg.sessions_resolved/sid/'reports').glob('*')]
 _conv_capture(route+'_'+fmt,{'format':fmt,'route':route,'result':result,'status':status,'mime':mime,'files':files,'provider_calls':0})
 if fmt in {'markdown','pdf'}:assert result.get('status') in {'exported','degraded'};return
 assert result.get('error_type') in {'unsupported_export_format','invalid_tool_arguments'} and not files


@pytest.mark.parametrize('fmt',['markdown','html','html_chart','pdf','pdf_missing','pdf_failed','pdf_empty','storage_failed','direct_native','custom_title'])
def test_conv_export_normal_standalone_actual_file(engine,tmp_path,monkeypatch,fmt):
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.agent.publication.accepted_answers import read_answer
 origin,cfg=engine;origin._reset_turn_tracking();sid='export_only_'+fmt
 case=fmt;fmt='pdf' if case.startswith('pdf') else 'html' if case=='html_chart' or case in {'direct_native','custom_title'} else 'markdown' if case=='storage_failed' else fmt
 if case in {'pdf_missing','pdf_failed','pdf_empty'}:_conv_pdf_fault(monkeypatch,case)
 if case=='storage_failed':
  from data_agent.tools import report
  monkeypatch.setattr(report,'_conversation_outputs',lambda *a,**kw:(_ for _ in ()).throw(OSError('injected export storage failure')))
 content='只把本会话已保存的用户与助手消息导出为'+fmt+'文件，不做新数据分析。';args={'title':'Exact conversation','format':fmt,'include_charts':case=='html_chart'}
 warmup='请说明会话导出的用途。'
 if case=='custom_title':args['title']='Explicit custom title'
 from tests.support.publication_runtime import _NativeProductModel
 export_model=_NativeProductModel(content,None,'export_conversation',args,[{'kind':'operation','scope':{'operation':{'action':'export_conversation','arguments':args}}}],
     expected_result_available=case not in {'pdf_missing','pdf_failed','pdf_empty'})
 class ExportModel:
  warming=True
  def __init__(self):
   self.warm=_NativeProductModel('会话导出用于保存已经交流的公开消息，便于之后查看和分享；保存文本本身不验证数据结论。',None,None,None,[])
  @property
  def calls(self):return export_model.calls
  def chat_once(self,*a,**kw):return self.chat(*a,**kw)
  def chat(self,*a,**kw):return (self.warm if self.warming else export_model).chat(*a,**kw)
  def stream_chat_structured(self,*a,**kw):return (self.warm if self.warming else export_model).stream_chat_structured(*a,**kw)
 model=ExportModel();manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager
 with app.test_client() as http:
  first=http.post('/api/chat',json={'session_id':sid,'message':warmup});first_raw=first.get_data(as_text=True);assert first.status_code==200 and 'turn_end' in first_raw;model.warming=False
  if case=='html_chart':
   from data_agent.session.history import session_charts_dir
   charts=session_charts_dir(sid);(charts/'example.json').write_text(json.dumps({'title':'Example','purpose':'exploratory','validation_status':'valid','figure':{'data':[{'type':'bar','x':[1],'y':[2]}]}}),encoding='utf-8');(charts/'example.html').write_text('<html><body>chart</body></html>',encoding='utf-8')
  response=http.post('/api/chat',json={'session_id':sid,'message':content});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=http.get('/api/sessions/'+sid).get_json()
  from data_agent.agent.publication.facts import read_receipt_payload
  actual=[read_receipt_payload(manager.get(sid).context,row) for row in manager.get(sid).context.analysis_state.tool_receipts if row['tool_name']=='export_conversation']
  result=next((row for row in reversed(actual) if row.get('status') in {'exported','degraded'} or row.get('error')),{});main=result.get('artifact_path') or result.get('fallback_artifact_path');download=http.get('/api/files/'+main) if main else None;download_bytes=download.get_data() if download else b'';download_status=download.status_code if download else None
 saved=load_session(sid);refs=[m['answer_ref'] for m in saved['messages'] if m.get('answer_ref')];answer=read_answer(sid,refs[-1]) if refs else None;files=[{'path':str(p),'content':p.read_text(encoding='utf-8') if p.suffix!='.pdf' else None,'sha256':__import__('hashlib').sha256(p.read_bytes()).hexdigest()} for p in (cfg.sessions_resolved/sid/'reports').glob('*')]
 _conv_capture('normal_'+case,{'warmup_sse':first_raw,'response_status':response.status_code,'response_text':response.get_data(as_text=True),'answer':answer,'events':events,'saved':saved,'refreshed':refresh,'files':files,'download_hex':download_bytes.hex(),'download_status':download_status,'model_calls':model.calls,'session_dir':str(cfg.sessions_resolved/sid),'provider_calls':0})
 if case=='storage_failed':
  assert not files and 'conversation_export_failed' in ' '.join(m.get('content','') for m in manager.get(sid).messages if m.get('role')=='tool')
  assert [d['status'] for e,d in events if e=='turn_end']==['failed']
  assert len(refs)==2 and sum(r['tool_name']=='export_conversation' for r in manager.get(sid).context.analysis_state.tool_receipts)==2
  assert answer['requirement_outcomes'][0]['status']=='not_computed' and manager.get(sid)._post_commit_export_failed
  assert 'injected export storage failure' in audit_execution_errors(manager.get(sid).messages)
  assert 'injected export storage failure' not in next(d['execution_notice'] for e,d in events if e=='turn_end')
  return
 from data_agent.agent.operation_effects import resolve_operation_effect
 effects=[effect for row in manager.get(sid).context.analysis_state.tool_receipts if row['tool_name']=='export_conversation' and (effect:=resolve_operation_effect(session_id=sid,receipt_id=row['id']))]
 assert answer and answer['requirement_outcomes'][0]['status']=='not_computed' and files and len(effects)==1
 assert not answer['source_snapshot']['effects'] and any(row.get('purpose')=='report_title' and row['disposition']=='accepted' for row in answer['render_trace'])
 assert download_status==200 and __import__('hashlib').sha256(download_bytes).hexdigest()==result['outputs'][0]['sha256'][7:]
 if case=='pdf':
  from pypdf import PdfReader
  from io import BytesIO
  extracted=''.join(''.join(page.extract_text().split()) for page in PdfReader(BytesIO(download_bytes)).pages)
  assert '会话导出用于保存已经交流的公开消息' in extracted
 assert not answer['source_snapshot']['claims'] and not answer['source_snapshot']['data_identities']
 assert ('PDF未生成' in manager.get(sid)._post_commit_export_notice)==(case in {'pdf_missing','pdf_failed','pdf_empty'})
 from data_agent.tools.report import export_assistant_reply
 exported=export_assistant_reply(sid,answer['body'],'md');assert exported['status']=='exported'
 md=cfg.sessions_resolved/sid/'reports'/exported['artifact_path'].split('/')[-1];folder=_CONV_EXPORT_OUT/'evidence'/cfg.sessions_resolved.parents[1].name;(folder/('normal_'+case+'.md')).write_bytes(md.read_bytes())
 assert answer['body'] in md.read_text(encoding='utf-8')


def _conv_pdf_fault(monkeypatch,case):
 import sys,types
 if case=='pdf_missing':monkeypatch.setitem(sys.modules,'xhtml2pdf',None);return
 import xhtml2pdf
 def render(*args,**kw):
  if case=='pdf_failed':kw['dest'].write(b'PARTIAL_NO_PDF');raise OSError('injected PDF failure')
  return types.SimpleNamespace(err=0)
 monkeypatch.setattr(xhtml2pdf.pisa,'CreatePDF',render)


def _conv_unit_effect(engine,monkeypatch,include_charts=False):
 from data_agent.agent.operation_effects import resolve_operation_effect
 from data_agent.session.history import load_session
 loop,cfg=engine
 request(loop,'说明会话导出用途',kind='knowledge')
 snap=component_snapshot(loop);r=snap.as_dict()['requirements'][0]
 body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[r['id']],'parts':[{'kind':'text','purpose':'knowledge','text':'公开会话用于保存已经交流的消息，不验证数据结论。','claim_refs':[]}]}]})).get('sections', []));assert error is None and persist_component_answer(loop,{'role':'assistant'},body) is None
 source_answer=cfg.sessions_resolved/loop.session_id/load_session(loop.session_id)['messages'][-1]['answer_ref']['path']
 if include_charts:
  from data_agent.session.history import session_charts_dir
  charts=session_charts_dir(loop.session_id);(charts/'example.json').write_text(json.dumps({'title':'Example','purpose':'exploratory','validation_status':'valid','figure':{'data':[{'type':'bar','x':[1],'y':[2]}]}}),encoding='utf-8');(charts/'example.html').write_text('<html><body>chart</body></html>',encoding='utf-8')
 args={'title':'Exact owned conversation','format':'markdown','include_charts':include_charts};spec={'kind':'operation','scope':{'operation':{'action':'export_conversation','arguments':args}}}
 request(loop,'只导出当前公开会话',spec);rid,result=execute(loop,'export_conversation',args)
 assert result['status']=='deferred' and resolve_operation_effect(session_id=loop.session_id,receipt_id=rid) is None
 from tests.support.publication_runtime import finish_deferred_report
 result=finish_deferred_report(loop,'只导出当前公开会话',args)
 rid=next(row['id'] for row in reversed(loop.context.analysis_state.tool_receipts) if row['tool_name']=='export_conversation')
 effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
 assert effect['object']['identity']['sha256']==result['outputs'][0]['sha256']
 return loop,cfg,rid,result,effect,source_answer


@pytest.mark.parametrize('change',['output','manifest','arguments','before_session','permission','before_source','result_source','result_parameters','result_status','result_path','result_outputs','history','answer_source','chart_source'])
def test_conv_export_original_scope_and_source_tamper_rejected(engine,monkeypatch,change):
 from data_agent.agent.operation_effects import resolve_operation_effect
 from tests.test_r3_comparison_host_claims import _tamper
 from data_agent.session.history import load_canonical_history,save_session
 loop,cfg,rid,result,effect,source_answer=_conv_unit_effect(engine,monkeypatch,change=='chart_source');receipt=loop.context.analysis_state.tool_receipts[-1];sdir=cfg.sessions_resolved/loop.session_id
 if change=='output':(cfg.sessions_resolved.parent/result['artifact_path']).write_text('changed bytes',encoding='utf-8')
 elif change=='manifest':
  p=sdir/'artifacts.json';rows=json.loads(p.read_text(encoding='utf-8'));next(r for r in rows if r['path']==result['artifact_path'])['type']='report_pdf';p.write_text(json.dumps(rows),encoding='utf-8')
 elif change=='arguments':receipt['arguments']['title']='OTHER'
 elif change=='before_session':receipt['operation_binding']['session_id']='OTHER'
 elif change=='permission':receipt['operation_binding']['permission_scope']='OTHER'
 elif change=='before_source':receipt['operation_binding']['source_snapshot']['public_messages_sha256']='sha256:'+'0'*64
 elif change=='answer_source':source_answer.write_bytes(source_answer.read_bytes()+b' ')
 elif change=='chart_source':(sdir/'charts/example.html').write_text('changed chart source',encoding='utf-8')
 elif change=='history':
  messages=list(load_canonical_history(loop.session_id).messages);messages[0]['content']='changed original';save_session(messages,loop.session_id,extra_meta={'publication_schema':CURRENT_ANSWER_SCHEMA},merge_protect=False)
 else:
  if change=='result_source':result['source_binding']['session_id']='OTHER'
  elif change=='result_parameters':result['parameters']['title']='OTHER'
  elif change=='result_status':result['status']='degraded'
  elif change=='result_path':result['artifact_path']='sessions/other/reports/forged.md'
  else:result['outputs'][0]['sha256']='sha256:'+'0'*64
  _tamper(loop,cfg,rid,result)
 with pytest.raises((ValueError,OSError,KeyError)):resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)


@pytest.mark.parametrize('change',['output','answer_source','before_rebind'])
def test_conv_export_final_commit_rechecks_original_source_and_output(engine,monkeypatch,change):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.review_observation import observed_turn,observe_commit
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.facts import load_receipt_result
    loop,cfg=engine
    warm=_NativeProductModel('公开会话用于保存已经交流的消息，不验证数据结论。',None,None,None,[])
    loop.client=loop.auxiliary_llm_client=warm
    observed_turn(loop,'请说明会话导出的用途。')
    original_ref=loop.context.analysis_state.accepted_answers[-1]
    source_answer=cfg.sessions_resolved/loop.session_id/original_ref['path']
    original_bytes=source_answer.read_bytes()
    args={'title':'Exact owned conversation','format':'markdown','include_charts':False}
    original='只导出当前公开会话'
    model=_NativeProductModel(original,None,'export_conversation',args,[_operation_spec('export_conversation',args)])
    loop.client=loop.auxiliary_llm_client=model
    def change_before_commit(loop,message,body):
        answer=loop._accepted_answer
        assert answer['audit_status']=='reviewed' and not answer['source_snapshot']['effects']
        assert any(row.get('purpose')=='report_title' and row['disposition']=='accepted' for row in answer['render_trace'])
        receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='export_conversation')
        result=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'],operation=True)[2]
        assert result['status']=='deferred'
        if change=='output':return
        if change=='answer_source':source_answer.write_bytes(original_bytes+b' ')
        else:receipt['operation_binding']['source_snapshot']['history_revision']+=1
    if change=='output':
        from data_agent.tools import report
        read_outputs=report._conversation_outputs
        def corrupt_output(session_id,result):
            path=result.get('artifact_path') or result.get('fallback_artifact_path')
            if path:(cfg.sessions_resolved.parent/path).write_text('changed after render',encoding='utf-8')
            return read_outputs(session_id,result)
        monkeypatch.setattr(report,'_conversation_outputs',corrupt_output)
    with observe_commit(change_before_commit) as records:
        observed_turn(loop,original)
    if change=='output':
        assert len(records)==1 and not records[0]['error']
        assert loop._post_commit_export_failed and not list((cfg.sessions_resolved/loop.session_id/'reports').glob('*'))
        assert source_answer.read_bytes()==original_bytes
        return
    assert len(records)==1 and records[0]['error'],records
    assert records[0]['before'].messages==records[0]['after'].messages
    assert loop.context.analysis_state.accepted_answers==[original_ref]
    assert not any(m.get('answer_ref') and m['answer_ref']!=original_ref for m in load_session(loop.session_id)['messages'])


@pytest.mark.parametrize('change',['append','rewrite','remove'])
def test_conv_export_persisted_prefix_identity_allows_only_appends(engine,monkeypatch,change):
 from data_agent.tools.report import _conversation_source
 from data_agent.session.history import push_messages,load_canonical_history,save_session
 loop,cfg,rid,result,effect,source_answer=_conv_unit_effect(engine,monkeypatch);source=result['source_binding']
 if change=='append':
  push_messages(loop.session_id,[{'role':'tool','content':'unrelated later result','tool_call_id':'later'}]);assert _conversation_source(loop.session_id,False,source)[1]==source;return
 messages=list(load_canonical_history(loop.session_id).messages)
 if change=='rewrite':messages[0]['content']='changed prefix'
 else:messages=messages[1:]
 save_session(messages,loop.session_id,extra_meta={'publication_schema':CURRENT_ANSWER_SCHEMA},merge_protect=False)
 with pytest.raises(ValueError):_conversation_source(loop.session_id,False,source)


@pytest.mark.parametrize('fault',['output','manifest','readback','pdf_write'])
def test_conv_export_caught_storage_failure_preserves_existing_files_and_manifest(engine,monkeypatch,fault):
 from data_agent.tools import report
 from data_agent.utils import atomic_files
 loop,cfg=engine;save_session(_CONV_EXPORT_MESSAGES,loop.session_id);first=report.export_session_history(loop.session_id,format='markdown');assert first['status']=='exported'
 sdir=cfg.sessions_resolved/loop.session_id;root=sdir/'reports';before={str(p.relative_to(sdir)):p.read_bytes() for p in root.iterdir()};before['artifacts.json']=(sdir/'artifacts.json').read_bytes()
 original=atomic_files.write_text_atomic;original_bytes=atomic_files.write_bytes_atomic
 def write(path,content):
  original(path,content)
  if fault=='output' and path.parent==root or fault=='manifest' and path.name=='artifacts.json':raise OSError('injected export storage failure')
 def write_bytes(path,content):original_bytes(path,content);raise OSError('injected PDF storage failure')
 if fault=='readback':monkeypatch.setattr(report,'_conversation_outputs',lambda *a,**kw:(_ for _ in ()).throw(OSError('injected export readback')))
 elif fault=='pdf_write':monkeypatch.setattr(atomic_files,'write_bytes_atomic',write_bytes)
 else:monkeypatch.setattr(atomic_files,'write_text_atomic',write)
 result=report.export_session_history(loop.session_id,format='pdf' if fault=='pdf_write' else 'html');assert result['error_type']=='conversation_export_failed'
 after={str(p.relative_to(sdir)):p.read_bytes() for p in root.iterdir()};after['artifacts.json']=(sdir/'artifacts.json').read_bytes();assert after==before


@pytest.mark.parametrize('case',['undeclared','other_action','wrong_title','wrong_chart_option'])
def test_conv_export_normal_guard_requires_matching_operation_before_writing(engine,monkeypatch,case):
 from data_agent.agent.operation_contracts import operation_spec
 loop,cfg=engine;args={'title':'Exact','format':'html','include_charts':False}
 if case=='undeclared':request(loop,'请导出会话')
 else:
  declared=deepcopy(args)
  if case=='wrong_title':declared['title']='OTHER'
  if case=='wrong_chart_option':declared['include_charts']=True
  action='record_analysis_spec' if case=='other_action' else 'export_conversation';values={'spec_json':'{}'} if case=='other_action' else declared
  request(loop,'请执行精确声明操作',{'kind':'operation','scope':{'operation':{'action':action,'arguments':values}}})
 error=loop._current_task_scope_guard('export_conversation',args);assert error and json.loads(error)['error_type']=='operation_plan_required'
 assert not list((cfg.sessions_resolved/loop.session_id/'reports').glob('*'))


@pytest.mark.parametrize('kind',['measurement','table','fit','forecast','chart'])
def test_conv_export_effect_cannot_be_used_as_data_fact(kind):
 from data_agent.agent.delivery_contracts import validate_business_scope
 scope={'operation':{'action':'export_conversation','arguments':{'format':'html'}}}
 with pytest.raises(ValueError):validate_business_scope(scope,required=True,measurement=kind=='measurement',metadata=kind=='table')





@pytest.mark.parametrize('fault',['source','rebound_receipt'])
def test_skills_catalog_commit_rechecks_original_binding_after_render(engine,tmp_path,monkeypatch,fault):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.review_observation import observed_turn,observe_commit
    from data_agent.tools.skill_tools import _skills_catalog_snapshot
    loop,cfg=engine
    owner,root=_setup_skills_catalog(engine,tmp_path,monkeypatch,False)
    original='列出当前Skills目录'
    model=_NativeProductModel(original,None,'list_skills',{},[_skills_catalog_spec()])
    def change_before_commit(loop,message,body):
        assert loop._accepted_answer['requirement_outcomes'][0]['status']=='answered'
        if True:
            path=root/'catalog_on/SKILL.md'
            path.write_text(path.read_text('utf-8')+'\nChanged instructions.',encoding='utf-8')
            if fault=='rebound_receipt':
                next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='list_skills')['skills_binding']=_skills_catalog_snapshot(loop.context)[1]
    loop.client=loop.auxiliary_llm_client=model
    with observe_commit(change_before_commit) as records:
        observed_turn(loop,original)
    assert len(records)==1,records
    record,=records
    assert record['error'],record
    assert record['before'].messages==record['after'].messages
    assert not loop.context.analysis_state.accepted_answers


@pytest.mark.parametrize('route',['direct','registry','automatic'])
@pytest.mark.parametrize('fault',['unlisted','changed','forged_catalog','no_producer'])
def test_static_method_reads_follow_actual_current_catalogue_without_directory_grants(engine,tmp_path,monkeypatch,route,fault):
    from tests.support.execution_authorization import authorize_existing_request
    loop,_=engine;owner,root=_setup_skills_catalog(engine,tmp_path,monkeypatch,False)
    selected='methods/catalog_on/SKILL.md';source=root/'catalog_on/SKILL.md';raw=source.read_bytes()
    other=root/'catalog_on/private.txt';other.write_bytes(raw)
    native_operation_request(loop,'列出当前静态方法目录并读取catalog_on材料原文片段；只引用目录实际列出的材料，不安装或注入。',['list_skills','read_file'])
    author=authorize_existing_request(loop,proposed=[ToolCall('catalogue','list_skills',{}) if fault!='no_producer' else ToolCall('unproduced_read','read_file',{'path':selected})],permitted=['list_skills','read_file'],
        files=[{'path':str(source.resolve()),'sha256':'sha256:'+hashlib.sha256(raw).hexdigest()}])
    receipt=None
    if fault!='no_producer':
        rid,result=native_tool_receipt(loop,route,'list_skills',{});assert rid and len(result['skills'])==2
        receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
        binding=deepcopy(receipt['skills_binding'])
    target=selected
    if fault=='unlisted':target='methods/catalog_on/private.txt'
    elif fault=='changed':source.write_bytes(raw+b'changed')
    elif fault=='forged_catalog':
        target='methods/catalog_on/private.txt'
        receipt['skills_binding']['files'].append({'path':str(other.resolve()),'sha256':'sha256:'+hashlib.sha256(raw).hexdigest()})
    candidate=other if fault in {'unlisted','forged_catalog'} else source
    read=Path.read_bytes;reads=[]
    def observe(path):
        if path.resolve()==candidate.resolve():reads.append(str(path))
        return read(path)
    with monkeypatch.context() as patch:
        patch.setattr(Path,'read_bytes',observe)
        denied,result=native_tool_receipt(loop,route,'read_file',{'path':target})
    assert not denied and result['error_type']=='execution_not_authorized'
    if fault in {'unlisted','forged_catalog','no_producer'}:assert not reads
    if fault=='changed':source.write_bytes(raw)
    elif fault=='forged_catalog':receipt['skills_binding']=binding
    elif fault=='no_producer':
        rid,catalogue=native_tool_receipt(loop,route,'list_skills',{});assert rid and len(catalogue['skills'])==2
    good,page=native_tool_receipt(loop,route,'read_file',{'path':selected,'expected_sha256':'sha256:'+hashlib.sha256(raw).hexdigest()})
    assert good and page['content']==raw.decode('utf-8').replace('\r\n','\n').replace('\r','\n')[:2000]
    assert source.read_bytes()==raw and len(author.requests)==1
    assert not loop.context.analysis_state.accepted_answers
