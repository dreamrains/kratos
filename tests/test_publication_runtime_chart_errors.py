"""Chart failure evidence, original request bindings, and visible reasons."""
from data_agent.agent import operation_effects

import base64
import io
import json
import os
import struct
from copy import deepcopy
from functools import partial
from pathlib import Path

import pandas as pd
import pytest

from data_agent.tools.registry import registry

from tests.support.chart_publication import save_chart_probe
from tests.support.publication_runtime import _NativeProductModel, assert_native_call_refusal, request
from tests.test_trusted_publication_semantics import engine


CHART_ERROR_E=Path(os.environ.get('DATA_AGENT_S3_CHART_ERROR_EVIDENCE','tmp/s3-chart-error-delivery-20261014-r3/evidence-promoted'));CHART_ERROR_E.mkdir(exist_ok=True)


_S3_CHART_ERROR_CASES=['scatter_incomplete','heat_aggregation','histogram_multi']


_save_chart_error_probe = partial(save_chart_probe, CHART_ERROR_E)


def _chart_error_frame(case):return pd.DataFrame({'a':[1,2,3],'b':[10,20,30],'c':[100,200,300]})


def _chart_error_args(case,name):
 p={'chart_type':'scatter','data':name,'x_col':'c','title':'Known typed rejection'}
 if case=='heat_aggregation':p.update(chart_type='heatmap',x_col='a',y_col='b',aggregation='mean')
 if case=='histogram_multi':p.update(chart_type='histogram',x_col='',y_col='b,c')
 return p


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',_S3_CHART_ERROR_CASES)
def test_s3_chart_error_failed_producer_result_is_retained_with_binding(engine,route,case):
 from data_agent.tools.visualization import create_chart
 loop,cfg=engine;loop.context.workspace.add('error_input',_chart_error_frame(case));request(loop,'交付指定图表，明确失败原因',{'kind':'chart','scope':{'datasets':['error_input']}});plan=loop.context.analysis_state.analysis_plan;step=plan['method_plan'][0];p=_chart_error_args(case,'error_input');binding=operation_effects.capture_execution_binding(loop, 'create_chart',p);binding.update(plan_id=plan['id'],plan_sha256=plan['plan_sha256'],step_id=step['step_id'],requirement_ids=step['requirement_ids'],required_delivery_ids=[d['id'] for d in step['required_deliveries']]);r=create_chart(**p) if route=='direct' else registry.execute('create_chart',p);summary=str(r) if route=='direct' else r.summary;structured=json.loads(summary) if route=='direct' else r.data;rid=loop._record_turn_tool_result('create_chart',summary,p,'failed-chart-call',structured,execution_binding=binding);_save_chart_error_probe('record_'+case+'_'+route+'.json',{'input':p,'structured_error':structured,'binding':binding,'recorded_id':rid,'receipts':loop.context.analysis_state.tool_receipts,'provider_calls':0,'scope':'unit-isolated before-execution fixture binding;not normal app'});assert structured.get('error_type')=='chart_validation';assert not rid, 'A failed producer must not grant a successful receipt'
 from data_agent.agent.publication.deliveries import project_deliveries
 _,projection=project_deliveries(loop.context.analysis_state.answer_requirements,[])
 gap=projection[step['required_deliveries'][0]['id']]['gap']
 assert gap['status']=='failed' and structured['error'] in gap['reason'], 'Known typed rejection must survive in the existing necessary-delivery gap'


@pytest.mark.parametrize('case',_S3_CHART_ERROR_CASES+['scatter_independent'])
def test_s3_chart_error_normal_rejection_reason_reaches_final_answer(engine,monkeypatch,case):
 import plotly.graph_objects as go
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 from data_agent.tools.report import export_assistant_reply
 from data_agent.agent.context import use_agent_context
 from data_agent.llm.client import Response
 from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
 _,cfg=engine;monkeypatch.setattr(cfg,'mcp_enabled',False)
 def no_png(*a,**kw):raise RuntimeError('controlled first PNG failure;HTML retained')
 monkeypatch.setattr(go.Figure,'to_image',no_png);content='加载上传文件，将其命名为experiment；严格按我明确指定的轴列和指标绘图，不得改选其他列。';p=_chart_error_args(case,'experiment');p.update({'y_col':'b'} if case=='scatter_independent' else {});raw=_chart_error_frame(case).to_csv(index=False).encode()
 class Model(_NativeProductModel):
  def chat(self,messages,system='',**kw):
   r=super().chat(messages,system=system,**kw)
   return r
 first_arguments=_chart_error_args('scatter_incomplete','experiment') if case=='scatter_independent' else p
 model=Model(content,'experiment','create_chart',first_arguments,[{'kind':'chart','scope':{'datasets':['experiment']}}],authorization_permissions=('tool_search','load_data','start_analysis','create_chart'));manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;sid='chart_error_'+case
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;r=h.post('/api/chat',json={'session_id':sid,'message':content,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in r.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=h.get('/api/sessions/'+sid).get_json()
 root=cfg.sessions_resolved/sid;saved=load_session(sid);msg=saved['messages'][-1];answer=read_answer(sid,msg['answer_ref']) if msg.get('answer_ref') else None;html=list((root/'charts').glob('*.html'));metadata=[json.loads(z.with_suffix('.json').read_text(encoding='utf-8')) for z in html];state=json.loads((root/'analysis_state.json').read_text(encoding='utf-8'));ends=[v for k,v in events if k=='turn_end'];md=None
 if ends and ends[0]['status']=='completed' and answer:
  with use_agent_context(manager.get(sid).context):md=export_assistant_reply(sid,answer['body'],'md')
  if md['status']=='exported':(CHART_ERROR_E/('normal_'+case+'.md')).write_bytes((root/'reports'/md['artifact_path'].split('/')[-1]).read_bytes())
 _save_chart_error_probe('normal_'+case+'.json',{'case':case,'input':first_arguments,'independent_success_input':p,'raw_hex':raw.hex(),'ticket':ticket,'calls':model.calls,'events':events,'refresh':refresh,'saved':saved,'answer':answer,'metadata':metadata,'html':[str(z) for z in html],'state':state,'session_dir':str(root),'md':md,'provider_calls':0,'visual':'unassessed'})
 assert not html
 code={'scatter_incomplete':'incomplete_scatter_axes','scatter_independent':'incomplete_scatter_axes',
  'heat_aggregation':'unsupported_heatmap_parameters','histogram_multi':'single_chart_measure_required'}[case]
 assert_native_call_refusal(manager.get(sid),events,'create_chart',answer,
  code=code,arguments=first_arguments,original_request=content)
 assert len(model.audit_requests)==len(model.authorization_requests)==1
 if case!='scatter_independent':return
 failed_loop=manager.get(sid);failed_state=failed_loop.context.analysis_state.to_dict()
 sid=sid+'_new';model=Model(content,'experiment','create_chart',p,[{'kind':'chart','scope':{'datasets':['experiment']}}],authorization_permissions=('tool_search','load_data','start_analysis','create_chart'))
 with app.test_client() as http:
  ticket=http.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket
  reply=http.post('/api/chat',json={'session_id':sid,'message':content,'uploads':[ticket]})
  later=[(chunk.split('\n',1)[0][7:],json.loads(chunk.split('\ndata: ',1)[1])) for chunk in reply.get_data(as_text=True).split('\n\n') if chunk.startswith('event:')]
  independent_refresh=http.get('/api/sessions/'+sid).get_json()
 assert failed_loop.context.analysis_state.to_dict()==failed_state
 root=cfg.sessions_resolved/sid;saved=load_session(sid);answer=read_answer(sid,saved['messages'][-1]['answer_ref']);html=list((root/'charts').glob('*.html'))
 assert [value['status'] for kind,value in later if kind=='turn_end']==['completed'] and len(html)==1
 assert answer['requirement_outcomes'][0]['status']=='answered' and model.calls.count('create_chart')==1
 metadata=json.loads(html[0].with_suffix('.json').read_text('utf-8'));figure=metadata['figure'];assert len(figure['data'])==1 and figure['data'][0]['type']=='scatter'
 assert answer['body']==saved['messages'][-1]['content']==independent_refresh['messages'][-1]['content']
 trace=figure['data'][0]
 def values(value):
  if isinstance(value,list):return value
  c={'i1':'b','i2':'h','i4':'i','i8':'q','f8':'d'}[value['dtype']];data=base64.b64decode(value['bdata'])
  return list(struct.unpack('<'+c*(len(data)//struct.calcsize(c)),data))
 assert values(trace['x'])==[100,200,300] and values(trace['y'])==[10,20,30]
 assert len(model.audit_requests)==len(model.authorization_requests)==1
 with use_agent_context(manager.get(sid).context):export=export_assistant_reply(sid,answer['body'],'md')
 assert export['status']=='exported' and answer['body'] in (root/'reports'/export['artifact_path'].split('/')[-1]).read_text('utf-8')
 _save_chart_error_probe('normal_independent_success.json',{'events':later,'saved':saved,'answer':answer,'metadata':metadata,'failed_state_unchanged':True,'Provider':0})


def _chart_error_attempt(loop):
 from data_agent.tools.visualization import create_chart
 loop.context.workspace.add('error_input',_chart_error_frame('scatter_incomplete'))
 request(loop,'交付指定图表，明确失败原因',{'kind':'chart','scope':{'datasets':['error_input']}})
 plan=loop.context.analysis_state.analysis_plan;step=plan['method_plan'][0];p=_chart_error_args('scatter_incomplete','error_input');binding=operation_effects.capture_execution_binding(loop, 'create_chart',p)
 binding.update(plan_id=plan['id'],plan_sha256=plan['plan_sha256'],step_id=step['step_id'],requirement_ids=step['requirement_ids'],required_delivery_ids=[d['id'] for d in step['required_deliveries']])
 r=create_chart(**p);return p,binding,json.loads(str(r)),step


@pytest.mark.parametrize('fault',['unbound','session','arguments','plan','digest','step','requirement','delivery','identity','source','error_type'])
def test_s3_chart_error_failed_attempt_cannot_borrow_other_binding(engine,fault):
 loop,_=engine;p,b,e,step=_chart_error_attempt(loop);state=loop.context.analysis_state;before=deepcopy(state.answer_requirements)
 if fault=='unbound':b=None
 elif fault=='session':b.setdefault('producer_binding',{})['session_id']='other'
 elif fault=='arguments':p=dict(p,y_col='b')
 elif fault=='plan':b['plan_id']='other'
 elif fault=='digest':b['plan_sha256']='other'
 elif fault=='step':b['step_id']='other'
 elif fault=='requirement':b['requirement_ids']=['other']
 elif fault=='delivery':b['required_delivery_ids']=['other']
 elif fault=='identity':b['input_data_identities']['error_input']['version_id']='other'
 elif fault=='source':p=dict(p,data='orders')
 elif fault=='error_type':e['error_type']='untrusted'
 rid=loop._record_turn_tool_result('create_chart',json.dumps(e),p,'invalid-binding',e,execution_binding=b)
 _save_chart_error_probe('guard_'+fault+'.json',{'fault':fault,'binding':b,'arguments':p,'error':e,'requirements_unchanged':state.answer_requirements==before,'recorded_id':rid,'provider_calls':0})
 assert not rid and state.answer_requirements==before


@pytest.mark.parametrize('change',['plan','source'])
def test_s3_chart_error_failure_reason_is_not_reused_after_binding_changes(engine,change):
 from data_agent.agent.publication.deliveries import project_deliveries
 loop,_=engine;p,b,e,step=_chart_error_attempt(loop);loop._record_turn_tool_result('create_chart',json.dumps(e),p,'bound-failure',e,execution_binding=b);state=loop.context.analysis_state
 _,before=project_deliveries(state.answer_requirements,[]);assert before[step['required_deliveries'][0]['id']]['gap']['status']=='failed'
 if change=='plan':state.analysis_plan=dict(state.analysis_plan,id='changed')
 else:loop.context.workspace.add('error_input',pd.DataFrame({'a':[4,5,6],'b':[40,50,60],'c':[400,500,600]}))
 _,after=project_deliveries(state.answer_requirements,[]);gap=after[step['required_deliveries'][0]['id']]['gap'];_save_chart_error_probe('stale_'+change+'.json',{'before':before,'after':after,'provider_calls':0});assert gap['status']=='not_computed' and e['error'] not in gap['reason']


def test_s3_chart_error_failed_annotation_save_rolls_back(engine,monkeypatch):
 loop,_=engine;p,b,e,step=_chart_error_attempt(loop);state=loop.context.analysis_state;before=deepcopy(state.answer_requirements)
 def fail():raise OSError('controlled existing goal persistence failure')
 monkeypatch.setattr(state,'save',fail)
 with pytest.raises(OSError,match='controlled existing goal'):loop._record_turn_tool_result('create_chart',json.dumps(e),p,'persist-fail',e,execution_binding=b)
 assert state.answer_requirements==before
 _save_chart_error_probe('save_rollback.json',{'requirements_unchanged':True,'provider_calls':0})
