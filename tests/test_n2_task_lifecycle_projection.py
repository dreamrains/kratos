"""Durable run state and actual progress, independent of answer validity."""

from data_agent.session.history import committed_answer_refs
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine


@pytest.mark.parametrize('terminal',['failed','cancelled','unknown'])
def test_owned_run_termination_survives_cold_read_without_creating_an_answer(engine,terminal,tmp_path):
    from data_agent.session.run_state import RunStates
    loop,cfg=engine
    sid=loop.session_id
    live=RunStates();live.begin(sid,'turn_owned');live.begin('another_session','turn_other')
    live.progress(sid,'turn_owned','actual native calculation')
    assert live.snapshot(sid)['status']=='running'
    if terminal=='unknown':
        cold=RunStates()
        assert cold.snapshot(sid)['status']=='running'
        # Model the loss of this process-owned lock while its running row remains.
        live._attempt_locks.pop(sid).close()
        assert cold.snapshot(sid)['status']=='unknown'
        assert cold.snapshot(sid)['reason']=='runtime_restarted'
    else:
        if terminal=='cancelled':
            interrupted=[]
            assert live.request_stop(sid,'turn_owned',lambda:interrupted.append(True))['status']=='cancelling'
            assert interrupted==[True]
        live.finish(sid,'turn_owned',terminal)
        assert RunStates().snapshot(sid)['status']==terminal
    assert live.snapshot('another_session')['status']=='running'
    assert not committed_answer_refs(loop.session_id)
    from data_agent.session.run_state import read_durable_run
    assert read_durable_run(sid)['status'] == terminal


def test_native_progress_uses_actual_definition_and_keeps_parameters_at_the_call_owner(engine):
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import registry
    loop,_=engine
    goal='原问包含所有指标、未来条件和来源，这些义务继续由原问保存。'
    labels=[]
    for i,name in enumerate(('describe_dataset','compare_periods','run_python')):
        args={'name':'orders','metrics':['amount']} if name!='run_python' else {'inputs':['orders']}
        call=ToolCall('progress_'+str(i),name,args)
        original=json.dumps(args,sort_keys=True)
        event=loop._tool_progress_event(call,i)
        assert event['name']==name and event['tool_call_id']==call.id and event['round']==i
        assert set(event)=={'type','tool_call_id','name','round','progress_label'}
        assert json.dumps(call.arguments,sort_keys=True)==original
        assert event['progress_label']==registry.get(name).description.split('。',1)[0].split('\n',1)[0]
        assert goal not in event['progress_label']
        labels.append(event['progress_label'])
    assert len(set(labels))==3


def test_completed_run_with_unselected_program_output_does_not_answer_the_original(http_engine):
    import io
    from tests.test_n2_publication_simplification import ReceiptAuthor
    from tests.test_n2_request_delivery import RemainingReview
    from tests.test_shared_contract_normal_chains import _app, _events
    class UnresolvedReview(RemainingReview):
        def chat(self,messages,system='',**kwargs):
            response=super().chat(messages,system=system,**kwargs)
            if self.wire:
                body=json.loads(response.text)
                for slot,part in self.wire[-1]['parts'].items():
                    if part['kind']=='request':
                        body['decisions'][slot]={'disposition':'gap','reason':'The requested count was not delivered.'}
                response.text=json.dumps(body)
            return response
    author=ReceiptAuthor([('start_analysis',{'datasets':['orders']}),
        ('run_python',{'code':"df=get_dataset('orders'); result={'value':len(df)}",
        'inputs':['orders'],'outputs':[{'key':'value','kind':'measurement'} ]})],lambda row:False)
    app,manager=_app(author,UnresolvedReview(originals=['请计算当前订单记录数。']));sid='unselected_execution'
    with app.test_client() as http:
        ticket=http.post('/api/upload',data={'file':(io.BytesIO(b'amount\n10\n20\n'),'orders.csv')},content_type='multipart/form-data').get_json()
        author.tickets={'orders':ticket}
        events=_events(http.post('/api/chat',json={'session_id':sid,'message':'请计算当前订单记录数。','uploads':[ticket]}))
        assert not author.errors
        assert [d['status'] for e,d in events if e=='turn_end']==['completed']
        saved=http.get('/api/sessions/'+sid).get_json()
    loop=manager.get(sid)
    assert any(r['tool_name']=='run_python' for r in loop.context.analysis_state.tool_receipts)
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    with use_agent_context(loop.context):
        answers=[read_answer(sid,m['answer_ref']) for m in saved['messages'] if m.get('answer_ref')]
    outcomes=[o for a in answers for o in a['requirement_outcomes']]
    assert outcomes and all(o['status']!='answered' for o in outcomes)
    assert saved['run_state']['status']=='completed'
