from tests.test_shared_contract_normal_chains import engine as detached_engine
"""Chart selectors and handling of explicit parameters."""
from tests.support.publication_runtime import native_method_result
from tests.support.publication_inputs import persist_original_data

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
from tests.support.publication_runtime import _NativeProductModel, assert_native_call_refusal
from tests.test_trusted_publication_semantics import engine


PARTIAL_SELECTORS_E=Path(os.environ.get('DATA_AGENT_S3_CHART_SELECTORS_EVIDENCE','tmp/s3-chart-partial-selectors-20261014-r2/evidence'));PARTIAL_SELECTORS_E.mkdir(exist_ok=True)


_S3_PARTIAL_SELECTORS_CASES=['line_yonly','bar_yonly','box_yonly','scatter_xonly','scatter_yonly','line_default','bar_default','box_default','scatter_default','scatter_explicit']


_save_partial_selectors_probe = partial(save_chart_probe, PARTIAL_SELECTORS_E)


def _partial_selectors_values(v):
 if isinstance(v,list):return v
 code={'i1':'b','i2':'h','i4':'i','i8':'q','u1':'B','u2':'H','u4':'I','u8':'Q','f4':'f','f8':'d'}[v['dtype']];b=base64.b64decode(v['bdata']);return list(struct.unpack('<'+code*(len(b)//struct.calcsize(code)),b))


def _partial_selectors_frame(case):return pd.DataFrame({'a':[1,2,3],'b':[10,20,30],'c':[100,200,300]})


def _partial_selectors_args(case,name):
 typ,mode=case.split('_',1);p={'chart_type':typ,'data':name,'title':'Explicit selected measure '+case}
 if mode=='yonly':p['y_col']='b' if typ!='scatter' else 'c'
 if mode=='xonly':p['x_col']='c'
 if mode=='explicit':p.update(x_col='c',y_col='b')
 return p


def _check_partial_selectors(case,m):
 ts=m['figure']['data'];typ,mode=case.split('_',1)
 if mode=='yonly':assert len(ts)==1 and _partial_selectors_values(ts[0]['y'])==([100,200,300] if typ=='scatter' else [10,20,30]),ts
 elif mode=='xonly':assert _partial_selectors_values(ts[0]['x'])==[100,200,300],ts
 elif mode=='explicit':assert _partial_selectors_values(ts[0]['x'])==[100,200,300] and _partial_selectors_values(ts[0]['y'])==[10,20,30]
 elif typ=='scatter':assert _partial_selectors_values(ts[0]['x'])==[1,2,3] and _partial_selectors_values(ts[0]['y'])==[10,20,30]
 else:assert {t['name']:_partial_selectors_values(t['y']) for t in ts}=={'a':[1,2,3],'b':[10,20,30],'c':[100,200,300]}


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',_S3_PARTIAL_SELECTORS_CASES)
def test_partial_selectors_cross_interfaces_s3_chart_selectors(engine,monkeypatch,route,case):
 import data_agent.tools.visualization as v
 loop,_=engine;f=_partial_selectors_frame(case);persist_original_data(loop,'time_input',f);before=loop.context.workspace._publication_data_identity('time_input');p=_partial_selectors_args(case,'time_input');captured=[]
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':deepcopy(metadata)});raise RuntimeError('safe interception before chart write')
 monkeypatch.setattr(v,'_save_chart',stop);r=native_method_result(loop,'create_chart',p,route=route).summary;_save_partial_selectors_probe(case+'_'+route+'.json',{'input':p,'rows':f.to_dict('records'),'captured':captured,'result':str(r),'before':before,'after':loop.context.workspace._publication_data_identity('time_input'),'actual_chart_writes':0,'provider_calls':0})
 if case in {'scatter_xonly','scatter_yonly'}:assert not captured and json.loads(r)['code']=='incomplete_scatter_axes';return
 assert len(captured)==1,r;_check_partial_selectors(case,dict(captured[0]['metadata'],figure=captured[0]['figure']))


@pytest.mark.parametrize('case', ['line_yonly', 'bar_default', 'box_yonly', 'scatter_xonly', 'scatter_yonly', 'scatter_explicit'])
def test_normal_partial_selectors_user_chain_s3_chart_selectors(detached_engine,monkeypatch,case):
 import plotly.graph_objects as go
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 from data_agent.tools.report import export_assistant_reply
 from data_agent.agent.context import use_agent_context
 from data_agent.llm.client import Response
 from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
 _,cfg=detached_engine;
 def no_png(*a,**kw):raise RuntimeError('controlled first PNG failure;HTML retained')
 monkeypatch.setattr(go.Figure,'to_image',no_png);content='加载上传文件，将其命名为experiment；严格按我明确指定的轴列和指标绘图，不得改选其他列。';p=_partial_selectors_args(case,'experiment');raw=_partial_selectors_frame(case).to_csv(index=False).encode()
 class Model(_NativeProductModel):
  def chat(self,messages,system='',**kw):
   r=super().chat(messages,system=system,**kw)
   return r
 if (case not in {'scatter_xonly','scatter_yonly'}):p.update(purpose='evidence',evidence_ids='$source_count')
 model=Model(content,'experiment','create_chart',p,[{'kind':'chart','scope':{'datasets':['experiment']}}],authorization_permissions=('tool_search','load_data','start_analysis','create_chart')+(('describe_dataset',) if (case not in {'scatter_xonly','scatter_yonly'}) else ()),preparatory_calls=[('describe_dataset',{'name':'experiment','record_count':True,'sum_columns':[]})] if (case not in {'scatter_xonly','scatter_yonly'}) else (),batch_actions=False);manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;sid='partial_selector_'+case
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;r=h.post('/api/chat',json={'session_id':sid,'message':content,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in r.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=h.get('/api/sessions/'+sid).get_json()
 root=cfg.sessions_resolved/sid;saved=load_session(sid);msg=saved['messages'][-1];answer=read_answer(sid,msg['answer_ref']) if msg.get('answer_ref') else None;html=list((root/'charts').glob('*.html'));metadata=[json.loads(z.with_suffix('.json').read_text(encoding='utf-8')) for z in html];state=json.loads((root/'analysis_state.json').read_text(encoding='utf-8'));ends=[v for k,v in events if k=='turn_end'];md=None
 if ends and ends[0]['status']=='completed' and answer:
  with use_agent_context(manager.get(sid).context):md=export_assistant_reply(sid,answer['body'],'md')
  if md['status']=='exported':(PARTIAL_SELECTORS_E/('normal_'+case+'.md')).write_bytes((root/'reports'/md['artifact_path'].split('/')[-1]).read_bytes())
 _save_partial_selectors_probe('normal_'+case+'.json',{'case':case,'input':p,'raw_hex':raw.hex(),'ticket':ticket,'calls':model.calls,'events':events,'refresh':refresh,'saved':saved,'answer':answer,'metadata':metadata,'html':[str(z) for z in html],'state':state,'session_dir':str(root),'md':md,'provider_calls':0,'visual':'unassessed'})
 assert len(ends)==1,events
 if case in {'scatter_xonly','scatter_yonly'}:
  assert not html
  assert_native_call_refusal(manager.get(sid),events,'create_chart',answer,
   code='incomplete_scatter_axes',arguments=p,original_request=content)
  assert len(model.audit_requests)==len(model.authorization_requests)==1
  return
 assert ends[0]['status']=='completed',events
 assert len(html)==1 and answer['requirement_outcomes'][0]['status']=='answered' and md['status']=='exported',events;_check_partial_selectors(case,metadata[0])


CHART_PARAMETERS_E=Path(os.environ.get('DATA_AGENT_S3_CHART_PARAMETERS_EVIDENCE','tmp/s3-chart-ignored-parameters-20261014-r2/evidence-promoted'));CHART_PARAMETERS_E.mkdir(exist_ok=True)


_save_chart_parameters_probe = partial(save_chart_probe, CHART_PARAMETERS_E)


_S3_CHART_PARAMETERS_CASES=['box_color','histogram_color','pie_color','box_aggregation','histogram_aggregation','scatter_aggregation']


def _chart_parameters_frame(case):return pd.DataFrame({'group':['A','A','B','B'],'segment':['X','Y','X','Y'],'a':[1,2,3,4],'b':[10,20,30,40]})


def _chart_parameters_args(case,name):
 typ,mode,*rest=case.split('_');p={'chart_type':typ,'data':name,'x_col':'a' if typ=='scatter' else '' if typ=='histogram' else 'group','y_col':'b','title':'Explicit requested parameter '+case}
 if typ=='pie':p['aggregation']='sum'
 if not rest:p['color_col' if mode=='color' else 'aggregation']='segment' if mode=='color' else 'sum'
 return p


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',_S3_CHART_PARAMETERS_CASES+[c+'_control' for c in _S3_CHART_PARAMETERS_CASES])
def test_explicit_chart_parameter_cannot_be_silently_ignored_s3_chart_parameters(engine,monkeypatch,route,case):
 from data_agent.tools import visualization as v
 loop,_=engine;f=_chart_parameters_frame(case);persist_original_data(loop,'parameter_input',f);captured=[];p=_chart_parameters_args(case,'parameter_input')
 def stop(fig,title,metadata):captured.append({'figure':fig.to_plotly_json(),'metadata':metadata});raise RuntimeError('intercepted before write')
 monkeypatch.setattr(v,'_save_chart',stop);r=native_method_result(loop,'create_chart',p,route=route).summary
 _save_chart_parameters_probe(case+'_'+route+'.json',{'input':p,'rows':f.to_dict('records'),'captured':captured,'result':str(r),'provider_calls':0,'actual_chart_writes':0})
 if case.endswith('_control'):assert len(captured)==1;return
 assert not captured,'Unsupported explicit parameter reached chart _save_chart_parameters_probe and was ignored'
 error=json.loads(str(r));assert error['phase']=='admission' and error['code']==('unsupported_chart_color' if '_color' in case else 'unsupported_chart_aggregation')


@pytest.mark.parametrize('case',['box_color','box_color_control','histogram_color_control','pie_color_control','scatter_aggregation_control'])
def test_normal_rejection_reason_reaches_final_answer_s3_chart_parameters(detached_engine,monkeypatch,case):
 import plotly.graph_objects as go
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 from data_agent.tools.report import export_assistant_reply
 from data_agent.agent.context import use_agent_context
 from data_agent.llm.client import Response
 from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
 _,cfg=detached_engine;
 def no_png(*a,**kw):raise RuntimeError('controlled first PNG failure;HTML retained')
 monkeypatch.setattr(go.Figure,'to_image',no_png);content='加载上传文件，将其命名为experiment；严格按我明确指定的轴列和指标绘图，不得改选其他列。';p=_chart_parameters_args(case,'experiment');raw=_chart_parameters_frame(case).to_csv(index=False).encode()
 class Model(_NativeProductModel):
  def chat(self,messages,system='',**kw):
   r=super().chat(messages,system=system,**kw)
   return r
 if (case.endswith('_control')):p.update(purpose='evidence',evidence_ids='$source_count')
 model=Model(content,'experiment','create_chart',p,[{'kind':'chart','scope':{'datasets':['experiment']}}],authorization_permissions=('tool_search','load_data','start_analysis','create_chart')+(('describe_dataset',) if (case.endswith('_control')) else ()),preparatory_calls=[('describe_dataset',{'name':'experiment','record_count':True,'sum_columns':[]})] if (case.endswith('_control')) else (),batch_actions=False);manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;sid='chart_error_'+case
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;r=h.post('/api/chat',json={'session_id':sid,'message':content,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in r.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=h.get('/api/sessions/'+sid).get_json()
 root=cfg.sessions_resolved/sid;saved=load_session(sid);msg=saved['messages'][-1];answer=read_answer(sid,msg['answer_ref']) if msg.get('answer_ref') else None;html=list((root/'charts').glob('*.html'));metadata=[json.loads(z.with_suffix('.json').read_text(encoding='utf-8')) for z in html];state=json.loads((root/'analysis_state.json').read_text(encoding='utf-8'));ends=[v for k,v in events if k=='turn_end'];md=None
 if ends and ends[0]['status']=='completed' and answer:
  with use_agent_context(manager.get(sid).context):md=export_assistant_reply(sid,answer['body'],'md')
  if md['status']=='exported':(CHART_PARAMETERS_E/('normal_'+case+'.md')).write_bytes((root/'reports'/md['artifact_path'].split('/')[-1]).read_bytes())
 _save_chart_parameters_probe('normal_'+case+'.json',{'case':case,'input':p,'raw_hex':raw.hex(),'ticket':ticket,'calls':model.calls,'events':events,'refresh':refresh,'saved':saved,'answer':answer,'metadata':metadata,'html':[str(z) for z in html],'state':state,'session_dir':str(root),'md':md,'provider_calls':0,'visual':'unassessed'})
 assert len(ends)==1,events
 if case.endswith('_control'):assert ends[0]['status']=='completed' and len(html)==1 and answer['requirement_outcomes'][0]['status']=='answered',events;return
 assert not html
 assert_native_call_refusal(manager.get(sid),events,'create_chart',answer,
  code={'box_color':'unsupported_chart_color'}[case],arguments=p,original_request=content)
 assert len(model.audit_requests)==len(model.authorization_requests)==1
