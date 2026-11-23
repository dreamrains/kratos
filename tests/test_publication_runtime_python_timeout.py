"""Python timeout contracts, original computation, and budget accounting."""

import hashlib
import io
import json
import os
from pathlib import Path

import pytest

from data_agent.tools.registry import registry
from tests.support.publication_runtime import native_operation_request,native_tool_receipt
from data_agent.agent.publication.contracts import ContractError

from tests.support.publication_records import _current_record_author, _record_row
from tests.test_trusted_publication_semantics import engine


_s3py_out=None


@pytest.fixture(autouse=True)
def _python_evidence_destination(tmp_path,monkeypatch):
 import sys
 output=Path(os.environ['DATA_AGENT_S3_PYTHON_EVIDENCE']) if os.environ.get('DATA_AGENT_S3_PYTHON_EVIDENCE') else tmp_path/'evidence'
 output.mkdir(parents=True,exist_ok=True)
 monkeypatch.setattr(sys.modules[__name__],'_s3py_out',output)



_s3py_bad=[True,1.75,'1',0,-1,31]


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('timeout',_s3py_bad)
def test_rejected_before_subprocess_s3_python_timeout(engine,monkeypatch,route,timeout):
 import data_agent.tools.sandbox as module
 loop,_=engine;calls=[];rejections=[]
 def observed(code,seconds,datasets,stop_requested):
  assert callable(stop_requested) and not stop_requested()
  calls.append(seconds);return ('',"{'calculation':{'value':2}}",{'calculation':{'value':2}},'available',[])
 monkeypatch.setattr(module,'_execute_isolated',observed)
 params={'code':"result={'calculation':{'value':1+1}}",'inputs':[],'outputs':[{'key':'calculation','kind':'table'}]}
 invalid={**params,'timeout':timeout}
 native_operation_request(loop,'只做封闭算术1+1，超时须为1至30的真实整数，错误提议不能启动子进程。',['run_python'])
 def rejected_before_actual_positive():
  if route=='direct':
   with pytest.raises(ContractError) as error:registry.get('run_python').func(**invalid)
   assert error.value.code=='execution_dispatch_binding'
   d=error.value.as_tool_error(phase='admission')
  else:
   error=registry.execute('run_python',invalid)
   assert error.is_error and error.data['error_type']=='invalid_tool_arguments'
   d=error.data
  assert not calls
  rejections.append(d)
 rid,result=native_tool_receipt(loop,route,'run_python',params,before_execute=rejected_before_actual_positive)
 assert rid and calls==[30] and result['result_data']=={'calculation':{'value':2}}
 assert len(rejections)==1 and rejections[0]['error']
 (_s3py_out/(route+'_'+type(timeout).__name__+'_'+str(timeout)+'.json')).write_text(json.dumps({'input':invalid,
  'invalid_dispatches':[],'positive_dispatches':calls,'rejection':rejections[0],'positive':result,'provider_calls':0},ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('seconds',[None,1,30])
def test_valid_timeout_original_executor_contract_s3_python_timeout(engine,monkeypatch,route,seconds):
 import data_agent.tools.sandbox as module
 loop,_=engine
 native_operation_request(loop,'只做封闭算术1+1，保原timeout默认30、显式1／30以及原子进程重放参数。',['run_python'])
 calls=[]
 def observed(code,timeout,datasets,stop_requested):
  assert callable(stop_requested) and not stop_requested()
  calls.append(timeout);return ('',"{'calculation':{'value':2}}",{'calculation':{'value':2}},'available',[])
 monkeypatch.setattr(module,'_execute_isolated',observed);p={'code':"result={'calculation':{'value':1+1}}",'inputs':[],'outputs':[{'key':'calculation','kind':'table'}]}
 if seconds is not None:p['timeout']=seconds
 rid,d=native_tool_receipt(loop,route,'run_python',p)
 assert rid
 assert calls==[30 if seconds is None else seconds] and d['result_data']=={'calculation':{'value':2}} and d['replay']['timeout_seconds']==calls[0]


@pytest.mark.parametrize('case', ['default', 'max', 'bool'])
def test_normal_upload_reject_correct_calculate_save_export_s3_python_timeout(engine,monkeypatch,case):
 import data_agent.tools.sandbox as module
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 from data_agent.tools.report import export_assistant_reply
 from data_agent.agent.context import use_agent_context
 from data_agent.agent.publication.facts import load_receipt_result
 origin,cfg=engine;origin._reset_turn_tracking();content='分析上传数据，将其命名为experiment；用受限Python计算当前记录数与amount合计，保留真实来源和原值。'
 code="df=get_dataset('experiment')\nresult={'calculation':{'rows':len(df),'amount_sum':int(df['amount'].sum())}}"
 good={'code':code,'inputs':['experiment'],'outputs':[{'key':'calculation','kind':'table'}]}
 if case=='max':good['timeout']=30
 bad={'bool':True,'float':1.75,'string':'1','zero':0,'negative':-1,'oversized':31}
 preparatory=[('start_analysis',{'datasets':['experiment']}),
              ('describe_dataset',{'name':'experiment','record_count':True,'sum_columns':['amount']})]
 if case in bad:preparatory.append(('run_python',dict(good,timeout=bad[case])))
 model,reviewer,app,manager,sdk=_current_record_author(preparatory+[('run_python',good)],lambda row:
  _record_row(row) or row.get('target',{}).get('tool')=='run_python'
  or row.get('target',{}).get('statistic')=='sum')
 prompt='加载附件，将其命名为experiment。分析experiment.csv。\n'+content+'\n分析文件: experiment.csv'
 sid='sandbox_timeout_'+case;raw=b'amount\n10\n20\n30\n'
 with app.test_client() as http:
  ticket=http.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data').get_json();model.tickets={'experiment':ticket}
  reviewer.review_originals.add(prompt)
  response=http.post('/api/chat',json={'session_id':sid,'message':prompt,'uploads':[ticket]});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=http.get('/api/sessions/'+sid).get_json()
 saved=load_session(sid);loop=manager.get(sid);msg=saved['messages'][-1];answer=read_answer(sid,msg['answer_ref']);ends=[v for k,v in events if k=='turn_end'];assert len(ends)==1 and ends[0]['status']=='completed'
 with use_agent_context(loop.context):md=export_assistant_reply(sid,answer['body'],'md')
 root=cfg.sessions_resolved/sid;mdpath=root/'reports'/md['artifact_path'].split('/')[-1];(_s3py_out/('normal_'+case+'.md')).write_bytes(mdpath.read_bytes());receipts=json.loads((root/'analysis_state.json').read_text(encoding='utf-8'))['tool_receipts'];native=next(r for r in receipts if r['tool_name']=='run_python' and r['arguments']==good)
 detail=root/native['detail_ref']['path'];assert 'sha256:'+hashlib.sha256(detail.read_bytes()).hexdigest()==native['detail_ref']['sha256'];loaded=json.loads(detail.read_text(encoding='utf-8'));assert loaded['replay']['timeout_seconds']==30 and loaded['result_data']=={'calculation':{'rows':3,'amount_sum':60}}
 (_s3py_out/('normal_'+case+'.json')).write_text(json.dumps({'case':case,'input':good,'invalid':bad.get(case),'content':content,'raw_hex':raw.hex(),'ticket':ticket,'executor_observation':'unit guard probes only; normal app verified through actual receipt/replay/data','events':events,'saved':saved,'refresh':refresh,'answer':answer,'receipt':native,'result':loaded,'all_receipts':receipts,'md':md,'session_dir':str(root),'provider_calls':0},ensure_ascii=False,indent=2,default=str),encoding='utf-8')
 assert answer['requirement_outcomes'][0]['status']=='answered' and answer['body']==msg['content']==ends[0]['reply_content'];assert ticket['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest();assert answer['body'] in mdpath.read_text(encoding='utf-8')
 values=[c['value'] for c in answer['source_snapshot']['claims'] if c['target'].get('tool')=='run_python'];assert {'rows':3,'amount_sum':60} in values
 assert any(c['value']==3 and c['target'].get('statistic')=='rows' for c in answer['source_snapshot']['claims'])
 assert any(c['value']==60 and c['target'].get('statistic')=='sum' for c in answer['source_snapshot']['claims'])
 if case in bad:
  errors=[m['tool_issue'] for m in loop.messages if m.get('tool_issue',{}).get('code') in {'invalid_tool_arguments','sandbox_timeout_parameter'}]
  assert errors and errors[0]['fault_scope']=='call' and errors[0]['recoverability']=='correct_proposal'
  assert any(k=='tool_result' and v.get('web',{}).get('status')=='failed' for k,v in events)
  assert len([r for r in receipts if r['tool_name']=='run_python'])==1


@pytest.mark.parametrize('error',['invalid_tool_arguments','sandbox_timeout_parameter','sandbox_execution_error'])
def test_failed_python_retains_budget_without_result_obligation_s3_python_timeout(error):
 from data_agent.agent.execution_control import TurnExecutionState,ToolExecutionBudget
 state=TurnExecutionState(ToolExecutionBudget(profile='analysis',max_tool_calls=20));args={'code':'1+1','timeout':31};state.record_tool_call('run_python',args);state.record_tool_error('run_python',args,error)
 assert state.tool_calls==state.fallback_calls==len(state.tool_errors)==1 and not hasattr(state,"pending_fallback_resolution")
 state.ensure_can_call('run_python',{'code':'1+1','timeout':30})
 state.record_tool_call('run_python',args);state.record_tool_error('run_python',args,error)
 from data_agent.agent.execution_control import BudgetExceeded
 with pytest.raises(BudgetExceeded):state.ensure_can_call('run_python',args)


def test_successful_python_adds_no_annotation_or_preview_obligation_s3_python_timeout():
 from data_agent.agent.execution_control import TurnExecutionState,ToolExecutionBudget
 state=TurnExecutionState(ToolExecutionBudget(profile='analysis'));state.record_tool_call('run_python',{'code':'1+1'});state.record_tool_success()
 assert not hasattr(state,'pending_fallback_resolution') and state.tool_calls==state.fallback_calls==1
 state.ensure_can_call('preview_data',{'name':'experiment'})
 state.record_tool_call('record_evidence_record',{});state.record_tool_success()
 assert state.tool_calls==state.fallback_calls==1 and not state.tool_errors
