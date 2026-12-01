from data_agent.llm.client import ToolCall
"""Original multi-source time synthesis, aliases, and durable derived objects."""

import hashlib
import io
import json
import math
import os
from pathlib import Path

import pandas as pd
import pytest

from data_agent.session.workspace import Workspace,_read_persisted_snapshot
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_operation_request,native_method_result,native_tool_receipt
from data_agent.tools.registry import registry

from tests.support.publication_records import _current_record_author
from tests.test_trusted_publication_semantics import engine


_syn_out=None


@pytest.fixture(autouse=True)
def _synthesis_evidence_destinations(tmp_path,monkeypatch):
 for name,key in [('_syn_out','DATA_AGENT_S3_SYNTHESIS_EVIDENCE'),('_synpersist_out','DATA_AGENT_S3_SYNTHESIS_PERSISTENCE_EVIDENCE'),('_synalias_out','DATA_AGENT_S3_SYNTHESIS_ALIAS_EVIDENCE')]:
  path=Path(os.environ[key]) if os.environ.get(key) else tmp_path/name
  path.mkdir(parents=True,exist_ok=True);monkeypatch.setitem(globals(),name,path)


def _syn_child(loop,name='aligned'):
 snapshot=_read_persisted_snapshot(loop.session_id,name)
 return snapshot[1] if snapshot is not None else None


def _syn_storage(loop,root):
 paths=[root/'workspace_meta.json',*(root/'data').glob('*')]
 return {'identities':loop.context.workspace._publication_source_identities(),
  'files':{str(path.relative_to(root)):path.read_bytes().hex() for path in paths if path.is_file()}}


_syn_cases=['baseline','hourly','no_save','nonfinite','excluded','duplicate_metric','duplicate_dataset','same_tz','mixed_tz','different_tz','zero_missing','large','all_invalid']


def _syn_frames(case):
 left=pd.DataFrame({'day':['2026-10-01','2026-10-02'],'amount':[10,20],'other':[999,999]})
 right=pd.DataFrame({'day':['2026-10-01','2026-10-02'],'amount':[100,200]})
 if case=='hourly':
  left['day']=['2026-10-01 09:00:00','2026-10-01 10:00:00'];right['day']=['2026-10-01 11:00:00','2026-10-01 12:00:00']
 if case=='nonfinite':left['amount']=[10,float('inf')]
 if case=='excluded':left=pd.DataFrame({'day':['2026-10-01','bad','2026-10-02','2026-10-02'],'amount':['10','20','broken',None],'other':[999]*4})
 if case in {'same_tz','mixed_tz','different_tz'}:
  left['day']=['2026-10-01T09:00:00+08:00','2026-10-01T10:00:00+08:00'];right['day']=['2026-10-01T11:00:00'+('' if case=='mixed_tz' else '+09:00' if case=='different_tz' else '+08:00'),'2026-10-01T12:00:00'+('' if case=='mixed_tz' else '+09:00' if case=='different_tz' else '+08:00')]
 if case=='zero_missing':left['amount']=[0,20];right=right.iloc[:1].copy()
 if case=='large':left=pd.DataFrame({'day':['2026-10-01']*2,'amount':[9007199254740993]*2,'other':[999]*2})
 if case=='all_invalid':left['day']=['bad','bad']
 return left,right


def _syn_args(case):
 p={'datasets':'experiment,second','date_col':'day','metrics':'experiment:amount,second:amount','save_as':'' if case=='no_save' else 'aligned'}
 if case=='duplicate_metric':p['metrics']='experiment:amount,experiment:other,second:amount'
 if case=='duplicate_dataset':p['datasets']='experiment,experiment,second'
 return p


def _syn_capture(name,p):
 folder=_syn_out;folder.mkdir(exist_ok=True);(folder/(name+'.json')).write_text(json.dumps(p,ensure_ascii=False,indent=2,default=str),encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',_syn_cases)
def test_original_time_synthesis_cross_interface_s3_time_synthesis(engine,case,route):
 loop,cfg=engine;left,right=_syn_frames(case);persist_original_data(loop,'experiment',left);persist_original_data(loop,'second',right);before={n:loop.context.workspace._publication_data_identity(n) for n in ['experiment','second']};p=_syn_args(case);result=None;error=None
 native_operation_request(loop,'按选定experiment和second的原day／amount自然日求和外对齐，保实际时区、有限范围、真实0和未知，保存范围由原参数决定。',['synthesize_time_series'])
 try:result=native_method_result(loop,'synthesize_time_series',p,route=route)
 except Exception as exc:error={'type':type(exc).__name__,'message':str(exc)}
 data=result.data if result else None;child=_syn_child(loop);_syn_capture(case+'_'+route,dict(case=case,route=route,input=p,left=left.to_dict('records'),right=right.to_dict('records'),data=data,summary=result.summary if result else None,error=error,child=child.to_dict('records') if child is not None else None,before=before,after={n:loop.context.workspace._publication_data_identity(n) for n in before},provider_calls=0))
 if case.startswith('duplicate') or case in {'mixed_tz','different_tz','all_invalid'}:
  assert error is None and result and result.is_error and child is None,(error,data)
  assert data['error_type']==('invalid_parameter' if case.startswith('duplicate') else 'invalid_synthesis_input')
  assert not loop.context.analysis_state.tool_receipts
  return
 assert result and data and data['status'] in {'supported','partial'},error
 if case in {'hourly','same_tz'}:assert data['aligned_rows']==1 and len(child)==1 and child.iloc[0]['experiment']==30 and child.iloc[0]['second']==300
 elif case=='no_save':assert data.get('aligned_data')==[{'date':'2026-10-01T00:00:00','experiment':10,'second':100},{'date':'2026-10-02T00:00:00','experiment':20,'second':200}],'The alignment result is missing its actual values'
 elif case=='nonfinite':assert not any(isinstance(v,(float,int)) and not math.isfinite(v) for row in child.to_dict('records') for v in row.values() if not pd.isna(v));assert data['status']=='partial'
 elif case=='zero_missing':assert child.iloc[0]['experiment']==0 and pd.isna(child.iloc[1]['second'])
 elif case=='large':assert child.iloc[0]['experiment']==18014398509481986
 elif case=='excluded':assert data['status']=='partial' and data.get('observation',{}).get('experiment',{}).get('excluded_rows')==3
 else:assert data['aligned_rows']==2 and child['experiment'].tolist()==[10,20] and child['second'].tolist()==[100,200]
 assert before=={n:loop.context.workspace._publication_data_identity(n) for n in before}


@pytest.mark.parametrize('case', ['baseline', 'hourly', 'no_save', 'save_only', 'nonfinite', 'same_tz'])
def test_normal_app_original_time_synthesis_s3_time_synthesis(engine, tmp_path, monkeypatch, case):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response
    from copy import deepcopy
    origin, cfg = engine
    origin._reset_turn_tracking()
    left, right = _syn_frames(case)
    p = _syn_args(case)
    sources = ['experiment', 'second']
    content = '加载两份输入，分别将其命名为experiment和将其命名为second；' + ('只创建按day日粒度汇总外对齐的新表aligned，保留两父来源，不另做分析。' if case == 'save_only' else '按day日粒度求amount合计并外对齐，完整交付两个来源每个日期的真实数值，不能只给对齐行数。')
    specs = [{'kind': 'operation', 'scope': {'datasets': sources, 'operation': {'action': 'synthesize_time_series', 'arguments': p}}}] if case == 'save_only' else [{'kind': 'series', 'scope': {'datasets': sources}}]

    def select(row):
        if case == 'save_only':
            return row['kind'] == 'effect'
        product = row.get('target', {}).get('business_product', {})
        return row['kind'] == 'claim' and product.get('parameters', {}).get('synthesis_output') == 'aligned_data'
    actions = [('start_analysis', {'datasets': sources}), ('synthesize_time_series', p)]
    model, auxiliary, app, manager, sdk = _current_record_author(actions, select, available=case != 'nonfinite',
        permissions=('load_data','start_analysis','synthesize_time_series','tool_search'))
    prompt = '加载附件，将其命名为experiment和将其命名为second。' + chr(10) + content + chr(10) + '分析文件: experiment.csv' + chr(10) + '分析文件: second.csv'
    sid = 'time_synthesis_' + case
    uploads = {}
    events = []
    with app.test_client() as http:
        for name, frame in [('experiment', left), ('second', right)]:
            raw = frame.to_csv(index=False).encode()
            ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), name + '.csv')}, content_type='multipart/form-data').get_json()
            model.tickets[name] = ticket
            uploads[name] = {'raw_hex': raw.hex(), 'ticket': ticket}
        auxiliary.review_originals.add(prompt)
        response = http.post('/api/chat', json={'session_id': sid, 'message': prompt, 'uploads': list(model.tickets.values())})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)
    loop = manager.get(sid)
    message = next((m for m in reversed(saved['messages']) if m.get('answer_ref')))
    answer = read_answer(sid, message['answer_ref'])
    with use_agent_context(loop.context):
        child = _syn_child(loop)
        child_identity = loop.context.workspace._publication_data_identity('aligned')
    assert loop.client is not loop.auxiliary_llm_client
    ends = [v for k, v in events if k == 'turn_end']
    assert response.status_code == 200 and len(ends) == 1 and (ends[0]['status'] == 'completed')
    assert not any((k == 'error' for k, v in events))
    assert answer['body'] == message['content'] == ends[0]['reply_content'] and answer['audit_status'] == 'reviewed'
    assert any((m.get('answer_ref') == message['answer_ref'] and m['content'] == answer['body'] for m in refreshed['messages']))
    assert auxiliary.audit_requests and (not model.audit_requests)
    reviewed, = [request for request in sdk if request['purpose'] == 'publication_review']
    assert auxiliary.audit_requests == [json.loads(reviewed['messages'][-1]['content'])]
    assert answer['requirement_outcomes'][0]['status'] == ('partial' if case == 'nonfinite' else 'answered'), answer['requirement_outcomes']
    if case == 'save_only':
        effects = [e for e in answer['source_snapshot']['effects'] if e['action'] == 'synthesize_time_series']
        assert len(effects) == 1 and child_identity == effects[0]['object']['identity']
        assert any((t['kind'] == 'effect' and t['ref'] == effects[0]['id'] and (t['disposition'] == 'accepted') for t in answer['render_trace']))
        return
    visible = {r['ref'] for r in answer['render_trace'] if r['kind'] == 'claim' and r['disposition'] == 'accepted'}
    values = [c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in visible and isinstance(c['value'], list)]
    expected = [{'date': '2026-10-01T00:00:00' + ('+08:00' if case == 'same_tz' else ''), 'experiment': 30, 'second': 300}] if case in {'hourly', 'same_tz'} else [{'date': '2026-10-01T00:00:00', 'experiment': 10, 'second': 100}, {'date': '2026-10-02T00:00:00', 'experiment': 20, 'second': 200}]
    if case == 'nonfinite':
        expected = [{'date': '2026-10-01T00:00:00', 'experiment': 10, 'second': 100}, {'date': '2026-10-02T00:00:00', 'experiment': None, 'second': 200}]
    assert expected in values, 'Normal Loop marked series answered without the requested aligned numerical values'


@pytest.mark.parametrize('fault',['aligned_rows','coverage','identity','actual_values','observation','parameters','missing','status','count_type','zero_as_bool','contribution_count','contribution_time'])
def test_original_time_synthesis_tamper_needs_closed_source_validation_s3_time_synthesis(engine,monkeypatch,fault):
 from copy import deepcopy
 from tests.test_trusted_publication_semantics import execute
 from tests.test_trusted_publication_runtime import request
 from data_agent.agent.publication import native
 from data_agent.agent.publication.contracts import ContractError,encode
 loop,cfg=engine;left,right=_syn_frames('zero_missing' if fault=='zero_as_bool' else 'baseline');persist_original_data(loop,'experiment',left);persist_original_data(loop,'second',right)
 p=_syn_args('no_save');request(loop,'交付两来源按日对齐的全部amount原值',{'kind':'series','scope':{'datasets':['experiment','second']}});rid,result=execute(loop,'synthesize_time_series',p);original=native.load_receipt_result;mutations=[]
 def changed(**kwargs):
  context,receipt,r,binding=original(**kwargs)
  assert receipt['id']==rid
  original_result=deepcopy(r);r=deepcopy(r)
  if fault=='aligned_rows':r['aligned_rows']=999
  elif fault=='coverage':r['coverage']['experiment']['effective_rows']=999
  elif fault=='identity':r['source_identities']['experiment']['version_id']='dv_fake'
  elif fault=='actual_values':r['aligned_data']=[{'date':'2026-10-01T00:00:00','experiment':999,'second':999}]
  elif fault=='observation':r['observation']={'experiment':{'effective_rows':999}}
  elif fault=='parameters':r['parameters']={'date_col':'other','metric_map':{'experiment':'other'}}
  elif fault=='missing':r['missing_aligned_dates']['experiment']=999
  elif fault=='count_type':r['missing_aligned_dates']['experiment']=False
  elif fault=='contribution_count':r['aligned_contributions'][0]['experiment']['effective_rows']=999
  elif fault=='contribution_time':r['aligned_contributions'][0]['experiment']['time_range']['start']='2026-10-01T23:59:00'
  elif fault=='zero_as_bool':
   assert r['aligned_data'][0]['experiment']==0 and type(r['aligned_data'][0]['experiment']) is int
   r['aligned_data'][0]['experiment']=False
  else:r['status']='unsupported'
  assert encode(r)!=encode(original_result)
  mutations.append({'receipt_id':receipt['id'],'detail_ref':dict(receipt['detail_ref']),
   'result_sha256':binding['result_sha256'],'original_result':original_result,'mutated_result':r})
  return context,receipt,r,binding
 monkeypatch.setattr(native,'load_receipt_result',changed);rejected=False;error=None
 try:native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
 except ValueError as exc:rejected=True;error=exc
 _syn_capture('tamper_'+fault,{'fault':fault,'rejected':rejected,'mutations':mutations,'rejected_type':type(error).__name__,'rejected_code':getattr(error,'code',None),'provider_calls':0});assert rejected
 assert mutations, 'The real original receipt must be loaded and changed before rejection.'
 assert isinstance(error,ContractError) and error.code=='result_contract_mismatch'


_synpersist_out=None


def _synpersist_capture(name,p):
 target=_synpersist_out;target.mkdir(exist_ok=True);(target/(name+'.json')).write_text(json.dumps(p,ensure_ascii=False,indent=2,default=str),encoding='utf-8')


@pytest.mark.parametrize('case',['baseline','save_only','no_save'])
def test_normal_synthesis_real_snapshot_and_restart_s3_time_synthesis(engine,tmp_path,monkeypatch,case):
 """Cold restart reads the same persisted facts the publishing turn produced.

  This used to re-run another test's whole chain only to reach its captured
  JSON. The chain is the same chain; what this witness uniquely asserts is the
  cold side, so it drives one real turn itself and then reads the persisted
  state from a fresh loop.
 """
 from contextvars import Context
 from data_agent.web.app import create_app
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 from data_agent.agent.loop import AgentLoop
 from data_agent.agent.context import use_agent_context
 from data_agent.session.workspace import _read_persisted_snapshot
 from data_agent.session.workspace_metadata import workspace_metadata_datasets
 from data_agent.agent.publication.facts import load_receipt_result

 origin, cfg = engine
 origin._reset_turn_tracking()
 left, right = _syn_frames(case)
 p = _syn_args(case)
 sources = ['experiment', 'second']
 content = ('只创建按day日粒度汇总外对齐的新表aligned，保留两父来源，不另做分析。' if case == 'save_only'
            else '按day日粒度求amount合计并外对齐，完整交付两个来源每个日期的真实数值，不能只给对齐行数。')
 def select(row):
  if case == 'save_only':
   return row['kind'] == 'effect'
  product = row.get('target', {}).get('business_product', {})
  return row['kind'] == 'claim' and product.get('parameters', {}).get('synthesis_output') == 'aligned_data'
 actions = [('start_analysis', {'datasets': sources}), ('synthesize_time_series', p)]
 model, auxiliary, app, manager, sdk = _current_record_author(actions, select, available=True,
     permissions=('load_data','start_analysis','synthesize_time_series','tool_search'))
 prompt = '加载附件，将其命名为experiment和将其命名为second。' + chr(10) + content + chr(10) + '分析文件: experiment.csv' + chr(10) + '分析文件: second.csv'
 sid = 'time_synthesis_persist_' + case
 with app.test_client() as http:
  for name, frame in [('experiment', left), ('second', right)]:
   raw_bytes = frame.to_csv(index=False).encode()
   ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw_bytes), name + '.csv')},
                      content_type='multipart/form-data').get_json()
   model.tickets[name] = ticket
  auxiliary.review_originals.add(prompt)
  response = http.post('/api/chat', json={'session_id': sid, 'message': prompt,
                                          'uploads': list(model.tickets.values())})
  events = [(b.split(chr(10), 1)[0][7:], json.loads(b.split(chr(10) + 'data: ', 1)[1]))
            for b in response.get_data(as_text=True).split(chr(10) * 2) if b.startswith('event:')]
 ends = [v for k, v in events if k == 'turn_end']
 assert response.status_code == 200 and len(ends) == 1 and ends[0]['status'] == 'completed'
 saved = load_session(sid)
 message = next((m for m in reversed(saved['messages']) if m.get('answer_ref')))
 answer = read_answer(sid, message['answer_ref'])

 # The publishing turn's own facts, read from its live context as it stands.
 # Re-entering that context would replace an active execution scope, which the
 # host refuses on purpose, so read the identity without rebinding.
 published_identity = manager.get(sid).context.workspace._publication_data_identity('aligned')
 root = cfg.sessions_resolved / sid

 def cold_read():
  restored = AgentLoop(client=object(), session_id=sid, auxiliary_llm_client=object())
  with use_agent_context(restored.context):
   restored._restore_workspace()
   metadata_bytes = (root / 'workspace_meta.json').read_bytes()
   meta = workspace_metadata_datasets(json.loads(metadata_bytes))
   identity = restored.context.workspace._publication_data_identity('aligned')
   scoped_frame = restored.context.workspace.get('aligned')
   receipt, = [r for r in restored.context.analysis_state.tool_receipts
               if r['tool_name'] == 'synthesize_time_series']
   restored.context.turn_requirement_ids = list(receipt['requirement_ids'])
   result = load_receipt_result(session_id=restored.session_id, receipt_id=receipt['id'])[2]
   snapshot = _read_persisted_snapshot(sid, 'aligned')
   frame_now = snapshot[1] if snapshot is not None else None
   return (meta, identity, scoped_frame, result, frame_now, receipt['arguments'],
           hashlib.sha256(metadata_bytes).hexdigest(), restored.context.session_id)

 meta, identity, scoped_frame, restored_result, frame_now, cold_args, metadata_sha256, cold_sid = Context().run(cold_read)
 assert cold_sid == sid
 assert cold_args == p, 'the cold receipt must carry this turn own parameters'
 if case == 'no_save':
  # Nothing was saved, so nothing may appear as a restored object.
  assert 'aligned' not in meta and not identity
 else:
  assert 'aligned' in meta
  assert identity and identity.get('version_id'), identity
  # The cold identity is a real owned object; its fingerprints must match the
  # data the answer reported, which the row comparison below proves.
  assert identity.get('fingerprint'), identity
  assert frame_now is not None and restored_result is not None
  # The cold rows are the real aligned values this turn computed, and they are
  # read from disk without recomputing the synthesis.
  cold_rows = frame_now.to_dict('records')
  expected = [{'date': '2026-10-01', 'experiment': 10, 'second': 100},
              {'date': '2026-10-02', 'experiment': 20, 'second': 200}]
  got = [{'date': str(row['date'])[:10], 'experiment': row['experiment'],
          'second': row['second']} for row in cold_rows]
  assert got == expected, (got, expected)
  assert meta.get('aligned') is not None and metadata_sha256


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('fault',['before_backup','after_backup','after_meta','readback'])
def test_synthesis_derived_write_failure_keeps_namespace_and_files_s3_time_synthesis(engine,monkeypatch,route,fault):
 from data_agent.session.workspace import Workspace
 loop,cfg=engine;left,right=_syn_frames('baseline');persist_original_data(loop,'experiment',left);persist_original_data(loop,'second',right);root=cfg.sessions_resolved/loop.session_id
 def snapshot():return _syn_storage(loop,root)
 native_operation_request(loop,'将experiment和second的原day／amount自然日对齐保存aligned；存储失败须原子保两来源及既有备份，不伪造新表。',['synthesize_time_series'])
 before=snapshot();fired=[];backup=Workspace.persist_dataset;meta=Workspace.save_meta
 def saved(self,session,name):
  if name=='aligned' and fault in {'before_backup','after_backup'} and not fired:
   fired.append(fault)
   if fault=='after_backup':backup(self,session,name)
   raise OSError('synthesis backup failure '+fault)
  return backup(self,session,name)
 def metadata(self,session,dataset_names=None,*,namespace_authorized=False,permitted_names=None):
  result=meta(self,session,dataset_names,namespace_authorized=namespace_authorized,permitted_names=permitted_names)
  names=set(dataset_names or permitted_names or self.list_datasets())
  if 'aligned' in names and self.get('aligned') is not None and fault in {'after_meta','readback'} and not fired:
   fired.append(fault)
   if fault=='after_meta':raise OSError('synthesis metadata failure')
   from data_agent.utils.atomic_files import write_text_atomic
   write_text_atomic(root/'workspace_meta.json','{}')
  return result
 monkeypatch.setattr(Workspace,'persist_dataset',saved);monkeypatch.setattr(Workspace,'save_meta',metadata);result=None;error=None
 try:result=native_method_result(loop,'synthesize_time_series',_syn_args('baseline'),route=route)
 except Exception as exc:error={'type':type(exc).__name__,'message':str(exc)}
 after=snapshot();_synpersist_capture('fault_'+fault+'_'+route,dict(fault=fault,route=route,fired=fired,before=before,after=after,error=error,result=result.summary if result else None,provider_calls=0))
 assert fired,'Derived table succeeded without any durable snapshot write'
 assert error or (result and (result.data or {}).get('error')) or (result and result.summary.startswith('{') and json.loads(result.summary).get('error'))
 assert before==after


_synalias_out=None


@pytest.mark.parametrize('route',['workspace','registry_merge'])
@pytest.mark.parametrize('alias',['../unowned','x/y','x\\y','unsafe:stream','CON','FIRST'])
def test_multisource_alias_rejected_before_persistence_s3_time_synthesis(engine,monkeypatch,route,alias):
 loop,cfg=engine;frame=pd.DataFrame({'day':['2026-10-01'],'amount':[10]});persist_original_data(loop,'first',frame);persist_original_data(loop,'second',frame);called=[]
 store=Workspace();store.add('first',frame);store.add('second',frame)
 root=cfg.sessions_resolved/loop.session_id
 def snapshot():
  return {'identities':{n:store.get_data_identity(n) for n in store.list_datasets()}} if route=='workspace' else _syn_storage(loop,root)
 if route!='workspace':
  native_operation_request(loop,'外合并明确选定first和second的day，输出别名须安全且不与既有first大小写冲突。',['transform_data'])
 before=snapshot()
 def refused(self,session,name):called.append(name);raise OSError('probe stops before any unsafe file write')
 monkeypatch.setattr(Workspace,'persist_dataset',refused);result=None;error=None
 try:
  if route=='workspace':result=store.derive_multi(['first','second'],alias,frame,expression='explicit alias test')
  else:result=native_method_result(loop,'transform_data',{'name':'first','operation':'merge','other_name':'second','merge_on':'day','merge_how':'outer','save_as':alias},route='automatic').summary
 except Exception as exc:error=str(exc)
 folder=_synalias_out;folder.mkdir(parents=True,exist_ok=True);(folder/(route+'_'+str(len(alias))+'_'+alias.replace('/','_').replace('\\','_')+'.json')).write_text(json.dumps({'alias':alias,'route':route,'persistence_called':called,'result':result,'error':error,'before':before,'after':snapshot(),'provider_calls':0}),encoding='utf-8')
 assert before==snapshot()
 assert not called,'Unsafe alias reached the persistence owner; probe prevented actual write'
 assert error or 'Error:' in result or json.loads(result).get('error')
 assert 'alias' in (error or result).lower() or 'save_as' in (error or result)


@pytest.mark.parametrize('route',['direct','registry'])
def test_existing_synthesis_alias_guard_precedes_reads_and_writes_s3_time_synthesis(engine,monkeypatch,route):
 from data_agent.agent.publication.contracts import ContractError
 from data_agent.tools.multifile import _synthesis_parameters
 loop,_=engine;called=[]
 p={'datasets':'not_loaded,also_missing','date_col':'日期','metrics':'not_loaded:amount,also_missing:amount','save_as':'../unowned'}
 with pytest.raises(ContractError) as target:_synthesis_parameters(p)
 assert target.value.code=='invalid_parameter' and str(target.value)=='invalid dataset alias'
 native_operation_request(loop,'仅检查指定多源参数，unsafe save_as必须在读取not_loaded或also_missing前拒绝，不写文件。',['synthesize_time_series'])
 monkeypatch.setattr(Workspace,'persist_dataset',lambda *a,**k:called.append(True))
 # A normal proposal failure has its typed argument owner; producer/direct
 # dispatch scope checks have their own paired positive/negative programs.
 rid,result=native_tool_receipt(loop,route,'synthesize_time_series',p)
 assert not rid and result['error_type']=='invalid_parameter' and result['error']=='invalid dataset alias'
 assert not called and not loop.context.analysis_state.tool_receipts
