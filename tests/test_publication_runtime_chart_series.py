from tests.test_shared_contract_normal_chains import engine as detached_engine
"""Chart series identity, temporal axes, and exact timestamp precision."""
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
from tests.support.publication_runtime import _NativeProductModel, assert_native_failure
from tests.test_trusted_publication_semantics import engine


SERIES_E=Path(os.environ.get('DATA_AGENT_S3_CHART_SERIES_EVIDENCE','tmp/s3-chart-series-20261014-r2/evidence'));SERIES_E.mkdir(exist_ok=True)


_save_chart_series_probe = partial(save_chart_probe, SERIES_E)


def _chart_series_values(v):
 if isinstance(v,list):return [None if isinstance(x,float) and x!=x else x for x in v]
 code={'i1':'b','i2':'h','i4':'i','i8':'q','u1':'B','u2':'H','u4':'I','u8':'Q','f4':'f','f8':'d'}[v['dtype']];b=base64.b64decode(v['bdata']);return [None if isinstance(x,float) and x!=x else x for x in struct.unpack('<'+code*(len(b)//struct.calcsize(code)),b)]


def _chart_series_frame(case=''):
 f=pd.DataFrame({'group':['A','A','B','B'],'day':['2026-10-01','2026-10-01','2026-10-02','2026-10-02'],'segment':['X','Y','X','Y'],'revenue':[10,100,20,200],'exposure':[1000000,10000000,2000000,20000000]})
 if case=='count_color':f['user_id']=['u1',None,'u2','u3'];f['record_id']=['r1','r2',None,'r4']
 if case=='unknown_color':f['revenue']=f['revenue'].astype(float);f.loc[3,'revenue']=float('nan')
 return f


def _chart_series_args(case,name):
 p={'chart_type':'line' if case=='line_color' else 'bar','data':name,'x_col':'day' if case=='line_color' else 'group','y_col':'user_id,record_id' if case=='count_color' else 'revenue' if case in {'single_color','single_normalize'} else 'revenue,exposure','scale_mode':'normalize' if case in {'color_normalize','single_normalize'} else 'raw','aggregation':'count' if case=='count_color' else 'sum','title':'Grouped metrics '+case}
 if case not in {'raw_warning','multi_no_color'}:p['color_col']='segment'
 return p


def _chart_series_expected(case):
 if case in {'raw_warning','multi_no_color'}:return {'revenue':[110,220],'exposure':[11000000,22000000]}
 if case=='single_color':return {'X':[10,20],'Y':[100,200]}
 if case=='single_normalize':return {'X':[50,100],'Y':[50,100]}
 if case=='count_color':return {'X - user_id':[1,1],'Y - user_id':[0,1],'X - record_id':[1,0],'Y - record_id':[1,1]}
 if case=='unknown_color':return {'X - revenue':[10,20],'Y - revenue':[100,None],'X - exposure':[1000000,2000000],'Y - exposure':[10000000,20000000]}
 return {cat+' - '+col:([50,100] if case=='color_normalize' else raw) for col,groups in {'revenue':{'X':[10,20],'Y':[100,200]},'exposure':{'X':[1000000,2000000],'Y':[10000000,20000000]}}.items() for cat,raw in groups.items()}


def _check_chart_series(case,metadata):
 traces=metadata['figure']['data'];actual={t['name']:_chart_series_values(t['y']) for t in traces};assert actual==_chart_series_expected(case),{'actual':actual,'_chart_series_expected':_chart_series_expected(case)}
 if case not in {'color_normalize','single_normalize'}:assert not any('normalized' in w.lower() for w in metadata['validation_warnings']),metadata['validation_warnings']
 if case in {'color_normalize','single_normalize'}:
  assert {t['name']:_chart_series_values(t['customdata']) for t in traces}==_chart_series_expected('single_color' if case=='single_normalize' else 'color_raw')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['color_raw','color_normalize','raw_warning','single_color','line_color','multi_no_color','count_color','unknown_color','single_normalize'])
def test_series_cross_interfaces_s3_chart_series(engine,monkeypatch,route,case):
 import data_agent.tools.visualization as v
 loop,_=engine;f=_chart_series_frame(case);persist_original_data(loop,'series_input',f);before=loop.context.workspace._publication_data_identity('series_input');p=_chart_series_args(case,'series_input');captured=[]
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':deepcopy(metadata)});raise RuntimeError('safe interception before chart write')
 monkeypatch.setattr(v,'_save_chart',stop);r=native_method_result(loop,'create_chart',p,route=route).summary
 _save_chart_series_probe(case+'_'+route+'.json',{'input':p,'rows':f.to_dict('records'),'result':r,'captured':captured,'before':before,'after':loop.context.workspace._publication_data_identity('series_input'),'actual_chart_writes':0,'provider_calls':0});assert len(captured)==1,r;m=dict(captured[0]['metadata'],figure=captured[0]['figure']);_check_chart_series(case,m)


@pytest.mark.parametrize('case', ['color_raw', 'color_normalize', 'raw_warning', 'single_color', 'line_color', 'count_color', 'unknown_color', 'single_normalize'])
def test_normal_series_user_chain_s3_chart_series(detached_engine,monkeypatch,case):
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
 def no_png(*a,**kw):raise RuntimeError('controlled first PNG failure; actual HTML retained')
 monkeypatch.setattr(go.Figure,'to_image',no_png);content='加载上传文件，将其命名为experiment；按显式参数绘图，color_col指定时按segment区分各指标，raw保留原值，normalize显示归一化值及原值。';p=_chart_series_args(case,'experiment');raw=_chart_series_frame(case).to_csv(index=False).encode()
 class Model(_NativeProductModel):
  def chat(self,messages,system='',**kw):
   r=super().chat(messages,system=system,**kw)
   return r
 p.update(purpose='evidence',evidence_ids='$source_count')
 model=Model(content,'experiment','create_chart',p,[{'kind':'chart','scope':{'datasets':['experiment']}}],preparatory_calls=[('describe_dataset',{'name':'experiment','record_count':True,'sum_columns':[]})] if (True) else (),batch_actions=False);manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;sid='chart_series_'+case
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;r=h.post('/api/chat',json={'session_id':sid,'message':content,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in r.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=h.get('/api/sessions/'+sid).get_json()
 root=cfg.sessions_resolved/sid;saved=load_session(sid);msg=saved['messages'][-1];answer=read_answer(sid,msg['answer_ref']) if msg.get('answer_ref') else None;html=list((root/'charts').glob('*.html'));metadata=[json.loads(z.with_suffix('.json').read_text(encoding='utf-8')) for z in html];state=json.loads((root/'analysis_state.json').read_text(encoding='utf-8'));ends=[v for k,v in events if k=='turn_end'];md=None
 if ends and ends[0]['status']=='completed' and answer:
  with use_agent_context(manager.get(sid).context):md=export_assistant_reply(sid,answer['body'],'md')
  if md['status']=='exported':(SERIES_E/('normal_'+case+'.md')).write_bytes((root/'reports'/md['artifact_path'].split('/')[-1]).read_bytes())
 _save_chart_series_probe('normal_'+case+'.json',{'case':case,'input':p,'raw_hex':raw.hex(),'ticket':ticket,'calls':model.calls,'events':events,'refresh':refresh,'saved':saved,'answer':answer,'metadata':metadata,'html':[str(z) for z in html],'state':state,'session_dir':str(root),'md':md,'provider_calls':0,'visual':'unassessed','PNG':'controlled first failure'})
 assert len(ends)==1 and ends[0]['status']=='completed' and len(html)==1 and answer['requirement_outcomes'][0]['status']=='answered',events
 assert md['status']=='exported' and answer['body']==saved['messages'][-1]['content']==ends[0]['reply_content'];_check_chart_series(case,metadata[0])


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('mode',['raw','normalize'])
@pytest.mark.parametrize('variant',['missing_color','composite_labels'])
def test_series_identity_and_label_controls_s3_chart_series(engine,monkeypatch,route,mode,variant):
 import data_agent.tools.visualization as v
 loop,_=engine;f=_chart_series_frame();p=_chart_series_args('color_raw','series_extra');p['scale_mode']=mode
 if variant=='missing_color':f.loc[f['segment']=='X','segment']=None
 else:f['product']=['p | a','p | a','p | b','p | b'];p.pop('x_col');p['label_columns']='group,product'
 persist_original_data(loop,'series_extra',f);captured=[]
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':deepcopy(metadata)});raise RuntimeError('safe save interception')
 monkeypatch.setattr(v,'_save_chart',stop);r=native_method_result(loop,'create_chart',p,route=route).summary
 _save_chart_series_probe('extra_'+variant+'_'+mode+'_'+route+'.json',{'input':p,'result':r,'captured':captured,'rows':f.to_dict('records'),'actual_chart_writes':0,'provider_calls':0});assert len(captured)==1,r
 traces=captured[0]['figure']['data'];assert len(traces)==4 and all(len(t['x'])==2 for t in traces)
 for trace in traces:
  metric=trace['meta']['metric'];color=trace['meta']['color_value'];part=f[f['segment'].isna() if color is None else f['segment']==color];original=part[metric].tolist();expected=original if mode=='raw' else [x/max(map(abs,original))*100 for x in original];assert _chart_series_values(trace['y'])==expected
  assert trace['text']==['有效观测数=1；聚合=sum']*2
  if mode=='normalize':assert _chart_series_values(trace['customdata'])==original
  if variant=='composite_labels':assert [json.loads(x) for x in trace['x']]==[['A','p | a'],['B','p | b']]


LINE_TIME_E=Path(os.environ.get('DATA_AGENT_S3_LINE_TIME_EVIDENCE','tmp/s3-line-time-20261014-r2/evidence'));LINE_TIME_E.mkdir(exist_ok=True)


_S3_LINE_TIME_CASES=['hour_noagg','hour_sum','hour_index','daily_order','exact_sum','exact_noagg','daily_control']


_save_line_time_probe = partial(save_chart_probe, LINE_TIME_E)


def _line_time_values(v):
 if isinstance(v,list):return v
 code={'i1':'b','i2':'h','i4':'i','i8':'q','u1':'B','u2':'H','u4':'I','u8':'Q','f4':'f','f8':'d'}[v['dtype']];b=base64.b64decode(v['bdata']);return list(struct.unpack('<'+code*(len(b)//struct.calcsize(code)),b))


def _line_time_frame(case):
 times=['2026-10-14 09:00:00','2026-10-14 10:00:00','2026-10-14 11:00:00'];values=[10,20,30]
 if case=='daily_order':times=['2026-10-03','2026-10-01','2026-10-02'];values=[30,10,20]
 if case=='daily_control':times=['2026-10-01','2026-10-02','2026-10-03']
 if case in {'exact_sum','exact_noagg'}:times=[times[0],*times];values=[5,5,20,30]
 return pd.DataFrame({'event_time':times,'amount':values})


def _line_time_args(case,name):
 p={'chart_type':'line','data':name,'x_col':'event_time','y_col':'amount','title':'Observed time '+case}
 if case in {'hour_sum','hour_index','exact_sum','daily_control'}:p['aggregation']='sum'
 if case=='hour_index':p['scale_mode']='index100'
 return p


def _check_line_time(case,m):
 trace=m['figure']['data'][0];xs=[str(x).replace('T',' ')[:19] for x in trace['x']];xs=[x+' 00:00:00' if len(x)==10 else x for x in xs];expected=['2026-10-01 00:00:00','2026-10-02 00:00:00','2026-10-03 00:00:00'] if case in {'daily_order','daily_control'} else ['2026-10-14 09:00:00','2026-10-14 10:00:00','2026-10-14 11:00:00'];assert xs==expected,{'actual':xs,'expected':expected};assert _line_time_values(trace['y'])==([100,200,300] if case=='hour_index' else [10,20,30])


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',_S3_LINE_TIME_CASES)
def test_time_axis_cross_interfaces_s3_line_time(engine,monkeypatch,route,case):
 import data_agent.tools.visualization as v
 loop,_=engine;f=_line_time_frame(case);persist_original_data(loop,'time_input',f);before=loop.context.workspace._publication_data_identity('time_input');p=_line_time_args(case,'time_input');captured=[]
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':deepcopy(metadata)});raise RuntimeError('safe interception before chart write')
 monkeypatch.setattr(v,'_save_chart',stop);r=native_method_result(loop,'create_chart',p,route=route).summary;_save_line_time_probe(case+'_'+route+'.json',{'input':p,'rows':f.to_dict('records'),'captured':captured,'result':str(r),'before':before,'after':loop.context.workspace._publication_data_identity('time_input'),'actual_chart_writes':0,'provider_calls':0})
 if case=='exact_noagg':assert not captured and json.loads(r)['code']=='aggregation_required';return
 assert len(captured)==1,r;_check_line_time(case,dict(captured[0]['metadata'],figure=captured[0]['figure']))


@pytest.mark.parametrize('case',_S3_LINE_TIME_CASES)
def test_normal_time_axis_user_chain_s3_line_time(detached_engine,monkeypatch,case):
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
 monkeypatch.setattr(go.Figure,'to_image',no_png);content='加载上传文件，将其命名为experiment；按event_time的完整时间戳顺序绘制amount趋势，仅对相同时间戳的重复记录按明确参数聚合，不改成每日总量。';p=_line_time_args(case,'experiment');raw=_line_time_frame(case).to_csv(index=False).encode()
 class Model(_NativeProductModel):
  def chat(self,messages,system='',**kw):
   r=super().chat(messages,system=system,**kw)
   return r
 if (case!='exact_noagg'):p.update(purpose='evidence',evidence_ids='$source_count')
 model=Model(content,'experiment','create_chart',p,[{'kind':'chart','scope':{'datasets':['experiment']}}],preparatory_calls=[('describe_dataset',{'name':'experiment','record_count':True,'sum_columns':[]})] if (case!='exact_noagg') else (),batch_actions=False);manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager;sid='line_time_'+case
 with app.test_client() as h:
  ticket=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.ticket=ticket;r=h.post('/api/chat',json={'session_id':sid,'message':content,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in r.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=h.get('/api/sessions/'+sid).get_json()
 root=cfg.sessions_resolved/sid;saved=load_session(sid);msg=saved['messages'][-1];answer=read_answer(sid,msg['answer_ref']) if msg.get('answer_ref') else None;html=list((root/'charts').glob('*.html'));metadata=[json.loads(z.with_suffix('.json').read_text(encoding='utf-8')) for z in html];state=json.loads((root/'analysis_state.json').read_text(encoding='utf-8'));ends=[v for k,v in events if k=='turn_end'];md=None
 if ends and ends[0]['status']=='completed' and answer:
  with use_agent_context(manager.get(sid).context):md=export_assistant_reply(sid,answer['body'],'md')
  if md['status']=='exported':(LINE_TIME_E/('normal_'+case+'.md')).write_bytes((root/'reports'/md['artifact_path'].split('/')[-1]).read_bytes())
 _save_line_time_probe('normal_'+case+'.json',{'case':case,'input':p,'raw_hex':raw.hex(),'ticket':ticket,'calls':model.calls,'events':events,'refresh':refresh,'saved':saved,'answer':answer,'metadata':metadata,'html':[str(z) for z in html],'state':state,'session_dir':str(root),'md':md,'provider_calls':0,'visual':'unassessed'})
 assert len(ends)==1,events
 if case=='exact_noagg':assert not html;assert_native_failure(manager.get(sid),events,'create_chart',answer);return
 assert ends[0]['status']=='completed',events
 assert len(html)==1 and answer['requirement_outcomes'][0]['status']=='answered' and md['status']=='exported',events;_check_line_time(case,metadata[0])


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['precision_timezone','color_distinct','color_duplicates'])
def test_timestamp_precision_color_scope_s3_line_time(engine,monkeypatch,route,case):
 import data_agent.tools.visualization as v
 loop,_=engine
 if case=='precision_timezone':
  stamps=[pd.Timestamp('2026-10-14T09:00:00.123456782+08:00'),pd.Timestamp('2026-10-14T09:00:00.123456781+08:00'),pd.Timestamp('2026-10-14T09:00:00.123456783+08:00')];f=pd.DataFrame({'event_time':stamps,'amount':[20,10,30]});p={'chart_type':'line','data':'time_input','x_col':'event_time','y_col':'amount','title':'Timestamp precision'}
 else:
  f=pd.DataFrame({'event_time':pd.to_datetime(['2026-10-14 10:00:00','2026-10-14 09:00:00','2026-10-14 10:00:00','2026-10-14 09:00:00']),'amount':[200,10,20,100],'segment':['Y','X','X','Y']});p={'chart_type':'line','data':'time_input','x_col':'event_time','y_col':'amount','color_col':'segment','title':'Timestamp groups'}
  if case=='color_duplicates':f.loc[1,'amount']=3;f=pd.concat([f,pd.DataFrame({'event_time':[pd.Timestamp('2026-10-14 09:00:00')],'amount':[7],'segment':['X']})],ignore_index=True);p['aggregation']='sum'
 persist_original_data(loop,'time_input',f);before=loop.context.workspace._publication_data_identity('time_input');captured=[]
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':deepcopy(metadata)});raise RuntimeError('safe interception before chart write')
 monkeypatch.setattr(v,'_save_chart',stop);r=native_method_result(loop,'create_chart',p,route=route).summary;_save_line_time_probe('extra_'+case+'_'+route+'.json',{'input':p,'rows':f.to_dict('records'),'captured':captured,'result':str(r),'before':before,'after':loop.context.workspace._publication_data_identity('time_input'),'actual_chart_writes':0,'provider_calls':0});assert len(captured)==1,r;ts=captured[0]['figure']['data']
 if case=='precision_timezone':assert ts[0]['x']==[t.isoformat() for t in sorted(stamps)] and _line_time_values(ts[0]['y'])==[10,20,30]
 else:
  assert {t['name']:_line_time_values(t['y']) for t in ts}=={'X':[10,20],'Y':[100,200]};assert all(t['x']==['2026-10-14T09:00:00','2026-10-14T10:00:00'] for t in ts)
 if case=='color_duplicates':assert sorted(g['row_count'] for g in captured[0]['metadata']['aggregation_audit']['groups'])==[1,1,1,2]
