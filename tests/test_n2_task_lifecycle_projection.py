"""Execution termination is durable; task display cannot grant answer completion."""
from pathlib import Path
import json

import pytest

from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('terminal',['failed','cancelled','unknown'])
def test_failure_stop_and_lost_runtime_close_only_owned_execution_and_survive_cold_read(engine,terminal,tmp_path):
    from data_agent.session.task_manager import task_manager,TaskManager
    loop,cfg=engine
    sid=loop.session_id
    plan=task_manager.create_plan(session_id=sid,goal='实际分析',source='analysis_plan')
    own=task_manager.create('执行步骤',session_id=sid,plan_id=plan['id'],analysis_plan_id='ap',step_id='S1')
    task_manager.update(own['id'],status='in_progress')
    pending=task_manager.create('后续步骤',session_id=sid,plan_id=plan['id'],analysis_plan_id='ap',step_id='S2')
    manual=task_manager.create('用户明确管理的待办',session_id=sid,plan_id=plan['id'])
    other=task_manager.create('其他会话',session_id='other',plan_id=plan['id'],step_id='S3')
    if terminal=='unknown':
        from data_agent.web.run_state import RunStates
        live=RunStates();live.begin(sid,'turn_lost')
        live.admit_step(sid,'turn_lost','S1')
        live.admit_step(sid,'turn_lost','S2')
        assert live.snapshot(sid)['status']=='running'
        cold=RunStates();assert cold.snapshot(sid)['status']=='unknown'
        assert cold.snapshot(sid)['reason']=='runtime_restarted'
    else:
        loop._finish_execution(terminal)
    cold=TaskManager(tasks_dir=task_manager.dir)
    for task in (own,pending):
        stored=cold.get(task['id'])
        assert stored['status']=='failed' and stored['execution_terminal_status']==terminal
        assert stored['closure_reason']=='execution_'+terminal
    assert cold.get(manual['id'])['status']=='pending'
    assert cold.get(other['id'])['status']=='pending'
    assert cold.get_active_plan_id(sid,'')==plan['id']  # Terminal history is still a scope anchor, not raw permission.
    assert not loop.context.analysis_state.accepted_answers
    (tmp_path/'terminal-tasks.json').write_text(json.dumps(cold.list_for_scope(session_id=sid),ensure_ascii=False),'utf-8')


def test_task_api_read_is_projection_and_explicit_management_remains_available(engine):
    from data_agent.session.task_manager import task_manager
    from data_agent.web.app import create_app
    loop,_=engine
    task=task_manager.create('用户显式待办',session_id=loop.session_id)
    before=task_manager._path(task['id']).read_bytes()
    app=create_app()
    with app.test_client() as http:
        assert http.get('/api/tasks?session_id='+loop.session_id).status_code==200
        assert task_manager._path(task['id']).read_bytes()==before
        response=http.patch('/api/tasks/'+str(task['id']),json={'status':'completed'})
        assert response.status_code==200 and response.get_json()['status']=='completed'
    assert not loop.context.analysis_state.accepted_answers


def test_native_progress_titles_use_actual_tool_definition_not_copied_business_goal(engine):
    from data_agent.agent.workflow_projection import _step_subject
    goal='原问包含所有指标、未来条件和来源，这些义务继续由原问保存。'
    labels=[_step_subject({'method':m,'goal':goal},i) for i,m in enumerate(('describe_dataset','compare_periods','run_python'))]
    assert len(set(labels))==3 and all(goal not in label for label in labels)
    assert '窗口' in labels[1] and 'Python' in labels[2]
    assert _step_subject({'task':'用户明确的独立待办'},1)=='用户明确的独立待办'


def test_completed_response_with_unselected_result_closes_progress_without_answering_question(engine):
    import io
    from tests.test_n2_publication_simplification import ReceiptAuthor
    from tests.test_n2_request_delivery import RemainingReview
    from tests.test_shared_contract_normal_chains import _app, _events
    from data_agent.session.task_manager import task_manager, TaskManager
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
        'inputs':['orders'],'outputs':[{'key':'value','kind':'measurement'}],'purpose':'original count with unselected output'})],lambda row:False)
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
    tasks=TaskManager(tasks_dir=task_manager.dir).list_for_scope(session_id=sid)
    assert tasks and all(t['status'] not in {'pending','blocked','in_progress'} for t in tasks)
    assert any(t['status']=='closed_by_publication' and t['closure_reason']=='superseded_by_publication' for t in tasks)
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    with use_agent_context(loop.context):
        answers=[read_answer(sid,m['answer_ref']) for m in saved['messages'] if m.get('answer_ref')]
    outcomes=[o for a in answers for o in a['requirement_outcomes']]
    assert outcomes and all(o['status']!='answered' for o in outcomes)
    assert saved['run_state']['status']=='completed'


@pytest.mark.parametrize('endpoint',['scoped_list','single','ready','all'])
def test_task_reads_reconcile_lost_runtime_before_session_page(engine,endpoint):
    from data_agent.session.task_manager import task_manager,TaskManager
    from data_agent.web.run_state import RunStates
    from data_agent.web.app import create_app
    loop,_=engine;sid=loop.session_id
    plan=task_manager.create_plan(session_id=sid,goal='original live execution',source='analysis_plan')
    task=task_manager.create('execution',session_id=sid,plan_id=plan['id'],analysis_plan_id='ap',step_id='S1')
    task_manager.update(task['id'],status='in_progress')
    manual=task_manager.create('explicit user task',session_id=sid)
    live=RunStates();live.begin(sid,'lost-turn')
    live.admit_step(sid,'lost-turn','S1')
    url={'scoped_list':'/api/tasks?session_id='+sid,'single':'/api/tasks/'+str(task['id']),
         'ready':'/api/tasks?ready_only=true&session_id='+sid,'all':'/api/tasks'}[endpoint]
    active_app=create_app();active_app.config['agent_manager'].runs=live
    with active_app.test_client() as http:
        assert http.get(url).status_code==200
        assert task_manager.get(task['id'])['status']=='in_progress'
    # Independent runtime owner, task page is read before any session/run-state GET.
    cold_app=create_app()
    with cold_app.test_client() as http:
        assert http.get(url).status_code==200
    stored=TaskManager(tasks_dir=task_manager.dir).get(task['id'])
    assert stored['status']=='failed' and stored['execution_terminal_status']=='unknown'
    assert task_manager.get(manual['id'])['status']=='pending'
    assert not loop.context.analysis_state.accepted_answers

@pytest.mark.parametrize('terminal', ['completed', 'failed', 'unknown'])
def test_independent_turn_does_not_close_unrelated_blocked_task(engine, terminal):
    from data_agent.session.task_manager import task_manager
    from data_agent.web.run_state import RunStates
    from tests.test_n2_consultation_review_boundary import FixedAuthor, turn

    loop, _ = engine
    sid = loop.session_id
    plan = task_manager.create_plan(session_id=sid, goal='旧分析', source='analysis_plan')
    task = task_manager.create('等原窗口确认', session_id=sid, plan_id=plan['id'],
                               analysis_plan_id='old-ap', step_id='old-step')
    task_manager.update(task['id'], status='blocked')
    if terminal == 'unknown':
        RunStates().begin(sid, 'new-topic')
        assert RunStates().snapshot(sid)['status'] == 'unknown'
    else:
        author = FixedAuthor('右偏分布的右尾较长。')
        if terminal == 'failed':
            def fail(*args, **kwargs):
                raise RuntimeError('fixed independent author failure')
            author.chat = fail
        body, events = turn(loop, '独立话题，什么是右偏分布？', author, False)
        if terminal == 'completed':
            assert body == author.answer and loop._accepted_answer is not None
        else:
            assert loop._accepted_answer is None
    assert task_manager.get(task['id'])['status'] == 'blocked'
