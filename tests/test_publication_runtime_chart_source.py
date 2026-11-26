from data_agent.agent.publication.runtime import model_product_slots
from tests.test_shared_contract_normal_chains import engine as detached_engine
"""Original chart sources, actual artifacts, and saved publication."""
from tests.support.publication_runtime import native_method_result
from tests.support.publication_inputs import persist_original_data

import io
import json
import os
from copy import deepcopy
from pathlib import Path

import pandas as pd
import pytest

from data_agent.tools.registry import registry

from tests.support.publication_records import _record_row
from tests.support.publication_runtime import _NativeProductModel
from tests.test_trusted_publication_semantics import engine


_s3chart_out=Path(os.environ.get('DATA_AGENT_S3_CHART_SOURCE_EVIDENCE','tmp/s3-chart-source-20261014-r2/evidence'));_s3chart_out.mkdir(parents=True,exist_ok=True)


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['missing','missing_json','unavailable','explicit','main','largest'])
def test_original_chart_source_contract_s3_chart_source(engine,monkeypatch,route,case):
 import data_agent.tools.visualization as module
 loop,cfg=engine;owner=loop.context.workspace
 if case in {'unavailable','main','largest'}:persist_original_data(loop,'alternative',pd.DataFrame({'day':pd.date_range('2026-10-01',periods=20),'amount':list(range(100,120))}))
 if case=='main':persist_original_data(loop,'main',pd.DataFrame({'day':pd.to_datetime(['2026-10-01']),'amount':[777]}))
 names=list(owner._publication_source_identities());before={n:owner._publication_data_identity(n) for n in names};reads=[];saved=[]
 class View:
  def list_datasets(self):return owner.list_datasets()
  def get(self,name):reads.append(name);return None if case=='unavailable' and name=='orders' else owner.get(name)
  def __getattr__(self,key):return getattr(owner,key)
 monkeypatch.setattr(module,'workspace',View())
 def stop(fig,title,metadata):saved.append({'metadata':deepcopy(metadata),'figure':json.loads(fig.to_json())});raise RuntimeError('probe stops before chart file write')
 monkeypatch.setattr(module,'_save_chart',stop);p={'chart_type':'line','x_col':'day','y_col':'amount'}
 if case in {'missing','missing_json'}:p['data']='not_loaded'
 elif case in {'unavailable','explicit'}:p['data']='orders'
 elif case in {'main','largest'}:p['data']='main' if case=='main' else 'alternative'
 if case=='missing_json':p['data_json']='[{"day":"2026-10-01","amount":999}]'
 result=native_method_result(loop,'create_chart',p,route=route).summary;after={n:owner._publication_data_identity(n) for n in names}
 (_s3chart_out/(case+'_'+route+'.json')).write_text(json.dumps({'case':case,'route':route,'input':p,'reads':reads,'save_called':saved,'result':result,'before':before,'after':after,'actual_chart_writes':0,'provider_calls':0},ensure_ascii=False,indent=2,default=str),encoding='utf-8');assert before==after
 if case in {'missing','missing_json','unavailable'}:
  assert not saved,'Explicit unavailable source reached chart save through fallback'
  d=json.loads(result)
  if case=='unavailable':
   assert d['error_type']=='chart_validation' and d['error_code']=='chart_dataset_unavailable' and reads==['orders']
  else:
   # Unknown input identities are refused by actual C14 admission before a
   # renderer can select data_json or fall back to another registered source.
   assert d['code']=='execution_not_authorized' and d['phase']=='admission' and reads==[]
 else:
  expected='main' if case=='main' else 'alternative' if case=='largest' else 'orders';assert len(saved)==1 and saved[0]['metadata']['dataset']==expected and reads==[expected]


@pytest.mark.parametrize('case',['explicit','omitted','main','largest','missing'])
def test_normal_chart_source_upload_actual_artifact_sse_save_refresh_export_s3_chart_source(detached_engine,monkeypatch,case):
 import plotly.graph_objects as go
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 from data_agent.tools.report import export_assistant_reply
 from data_agent.agent.context import use_agent_context
 from data_agent.llm.client import Response
 from data_agent.agent.publication.contracts import encode
 from tests.test_n2_multiturn_context import fixed_client
 from tests.test_n2_publication_simplification import ReceiptAuthor
 from tests.test_shared_contract_normal_chains import _app
 _,cfg=detached_engine;
 def png_unavailable(*args,**kw):raise RuntimeError('controlled static renderer unavailable; actual HTML remains the requested artifact')
 monkeypatch.setattr(go.Figure,'to_image',png_unavailable)
 inputs={'experiment':b'day,amount\n2026-10-01,10\n2026-10-02,20\n'}
 if case in {'main','largest'}:inputs['alternative']=b'day,amount\n2026-10-01,100\n2026-10-02,200\n2026-10-03,300\n'
 if case=='main':inputs={'main':inputs['experiment'],'alternative':inputs['alternative']}
 selected='main' if case=='main' else 'alternative' if case=='largest' else 'experiment';content='加载上传文件，'+ '；'.join('将其命名为'+n for n in inputs)+'；'+('针对指定来源not_loaded绘制amount折线图，不能改用别的数据。' if case=='missing' else '按指定来源绘制day与amount折线图。' if case=='explicit' else '保留工具原默认来源选择，绘制day与amount折线图。')
 args={'chart_type':'line','x_col':'day','y_col':'amount','title':'Source selection check'}
 # The existing fixed semantic author selects the original intended source;
 # the retired host main/largest fallback has no new-request authority.
 args['data']='not_loaded' if case=='missing' else selected
 args['purpose']='evidence'
 start=('start_analysis',{'datasets':list(inputs)})
 actions=[start]
 if case!='missing':
  actions.extend(('describe_dataset',{'name':name,'record_count':True}) for name in inputs)
 actions.append(('create_chart',args))
 class ChartAuthor(ReceiptAuthor):
  def chat(self,messages,system='',tools=None,**kwargs):
   marker='</accepted_answer_contract>\n'
   if case!='missing' and marker in system and self.actions and self.actions[0][0]=='create_chart':
    view=json.loads(system.split(marker,1)[1])
    proof,=[row['ref'] for row in model_product_slots(view).values()
            if _record_row(row) and row['target']['dataset']==selected]
    self.actions[0][1]['evidence_ids']=proof
   return super().chat(messages,system=system,tools=tools,**kwargs)
 model=ChartAuthor(actions,lambda row:row['kind']=='artifact' or _record_row(row))
 model.batch_actions=case=='missing'
 reviewer=_NativeProductModel('',None,None,{},[],expected_result_available=case!='missing',
                             authorization_permissions=('load_data','tool_search','start_analysis','describe_dataset','create_chart'))
 sdk=[]
 app,manager=_app(fixed_client(model,sdk),fixed_client(reviewer,sdk));sid='chart_source_'+case;uploads={}
 aliases='加载附件，'+'和'.join('将其命名为'+name for name in inputs)+'。'
 sources=''.join('\n分析文件: '+name+'.csv' for name in inputs)
 attribution='' if case=='missing' else (
  ''.join('分析'+name+'.csv。统计'+name+'.csv的记录数。' for name in inputs))
 prompt=aliases+attribution+'\n'+content+sources
 reviewer.review_originals.add(prompt)
 reviewer.review_titles.add('Source selection check')
 with app.test_client() as http:
  for name,raw in inputs.items():
   t=http.post('/api/upload',data={'file':(io.BytesIO(raw),name+'.csv')},content_type='multipart/form-data').get_json();model.tickets[name]=t;uploads[name]={'raw_hex':raw.hex(),'ticket':t}
  response=http.post('/api/chat',json={'session_id':sid,'message':prompt,'uploads':list(model.tickets.values())});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=http.get('/api/sessions/'+sid).get_json()
 root=cfg.sessions_resolved/sid;saved=load_session(sid);state=json.loads((root/'analysis_state.json').read_text(encoding='utf-8'));html=list((root/'charts').glob('*.html'));ends=[v for k,v in events if k=='turn_end'];answer=None;md=None;metadata=None
 if case!='missing':
  msg=saved['messages'][-1];answer=read_answer(sid,msg['answer_ref']);assert len(html)==1;metadata=json.loads(html[0].with_suffix('.json').read_text(encoding='utf-8'));loop=manager.get(sid)
  with use_agent_context(loop.context):md=export_assistant_reply(sid,answer['body'],'md')
  mdpath=root/'reports'/md['artifact_path'].split('/')[-1];(_s3chart_out/('normal_'+case+'.md')).write_bytes(mdpath.read_bytes())
 (_s3chart_out/('normal_'+case+'.json')).write_text(json.dumps({'case':case,'content':content,'input':args,'selected':selected,'uploads':uploads,'events':events,'refresh':refresh,'saved':saved,'state':state,'html':[str(p) for p in html],'metadata':metadata,'answer':answer,'md':md,'session_dir':str(root),'provider_calls':0,'visual_oracle':'unassessed','static_renderer':'controlled failure, not PNG acceptance'},ensure_ascii=False,indent=2),encoding='utf-8');assert len(ends)==1
 if case=='missing':
  assert ends[0]['status']=='completed' and not html and not any(r['tool_name']=='create_chart' for r in state['tool_receipts'])
  failed=next(m for m in reversed(saved['messages']) if m.get('answer_ref'));missing=read_answer(sid,failed['answer_ref'])
  assert all(r['status']!='answered' for r in missing['requirement_outcomes'])
  limits = [limit for row in missing['source_snapshot']['requirements'] for limit in row.get('verified_limits', [])]
  assert any(limit['kind']=='dataset_absence' and limit['dataset']=='not_loaded'
             and limit['tool_name']=='create_chart' for limit in limits)
  return
 assert ends[0]['status']=='completed' and answer['requirement_outcomes'][0]['status']=='answered' and len(answer['artifact_refs'])==1;assert metadata['dataset']==selected and metadata['static_image']['status']=='failed';assert answer['body']==saved['messages'][-1]['content']==ends[0]['reply_content'];assert answer['body'] in mdpath.read_text(encoding='utf-8')
