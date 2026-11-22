"""Original task dependencies survive a genuine business choice and cold read."""
import io
import json
from copy import deepcopy
from uuid import uuid4

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import _NativeProductModel, is_publication_review, public_product_slots


def events(response):
    return [(block.split('\n',1)[0][7:],json.loads(block.split('\ndata: ',1)[1]))
            for block in response.get_data(as_text=True).split('\n\n') if block.startswith('event:')]


class PausedTaskAuthor(_NativeProductModel):
    original=('分析上传的 experiment.csv，将其命名为experiment。先创建本会话任务，'
              '再让我选择报告全表记录数或平均金额；确认后交付所选结果并将任务标为完成。')

    def __init__(self,phase='initial',missing_update=False,typed_operations=False,scope_limit_all=False,producer_before_choice=True,replay_producer=False):
        if not producer_before_choice:
            self.original=('分析上传的 experiment.csv，将其命名为experiment。先让我选择报告全表记录数或平均金额；'
                '确认后创建本会话任务、交付所选结果并将任务标为完成。')
        super().__init__(self.original,'experiment','describe_dataset',{'name':'experiment','record_count':True,'sum_columns':[]},
            [{'kind':'measurement','scope':{'datasets':['experiment'],'quantity':'rows'}}])
        from data_agent.agent.operation_contracts import operation_spec
        from tests.support.publication_runtime import declare_review_original
        task_ref={'producer_index':0 if producer_before_choice else 2,'result_path':['task','id']}
        declarations=[dict(kind='operation',scope=dict(operation=operation_spec(name,arguments)))
            for name,arguments in [('task_create',{'subject':'PAUSED_LOCAL_TASK'}),
                ('task_update',{'task_id':task_ref,'status':'completed','result_summary':'chosen business result'})]]
        declare_review_original(self,original=self.original,proposals=declarations if typed_operations else ())
        self.phase=phase;self.missing_update=missing_update;self.task_id=None;self.typed_operations=typed_operations
        self.scope_limit_all=scope_limit_all
        self.producer_before_choice=producer_before_choice;self.replay_producer=replay_producer

    def chat(self,messages,system='',tools=None,**kwargs):
        from tests.support.execution_authorization import is_authorization_request
        from data_agent.llm.client import Response,ToolCall
        if is_authorization_request(tools) or is_publication_review(system):
            return super().chat(messages,system=system,tools=tools,**kwargs)
        view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
        for message in messages:
            if message.get('role')!='tool' or message.get('name') not in {'task_create','task_update'}:continue
            try:raw=json.JSONDecoder().raw_decode(message['content'].lstrip())[0]
            except (TypeError,ValueError):continue
            if message['name']=='task_create' and raw.get('task'):
                self.task_id=raw['task']['id'];assert type(self.task_id) is int
        if self.phase=='initial':
            source=view['request_source']['message_ref']
            choices=[{'value':value,'label':label,'results':[{'source_ref':source,'meaning':label,'scope':scope}],
                      'explicit_limit_refs':[source] if self.scope_limit_all else []} for value,label,scope in (
                ('rows','报告experiment全表记录数',{'datasets':['experiment'],'quantity':'rows'}),
                ('mean','报告experiment的amount平均金额',{'datasets':['experiment'],'metrics':['amount'],'quantity':'mean'}))]
            ref={'producer_index':0,'result_path':['task','id']}
            calls=[('task_create',{'subject':'PAUSED_LOCAL_TASK'}),('start_analysis',{'datasets':['experiment']}),
                ('ask_user_question',{'necessary_scope':{'choices':choices}}),
                ('task_get',{'task_id':ref}),('task_update',{'task_id':ref,'status':'completed','result_summary':'chosen business result'}),
                ('describe_dataset',self.args),('describe_dataset',{'name':'experiment'})]
            if not self.producer_before_choice:
                calls=[calls[1],calls[2],calls[0],*calls[3:]]
                ref['producer_index']=2
            if self.typed_operations:
                start=next(args for name,args in calls if name=='start_analysis')
                start['obligations']=[{'dataset':'experiment','source_text':quote,'kind':'operation','action_index':index}
                    for quote,index in [('创建本会话任务',0 if self.producer_before_choice else 2),('将任务标为完成',4)]]
        elif self.phase=='resume':
            if self.producer_before_choice:
                assert type(self.task_id) is int,'Cold author must read the original public producer result'
                calls=[];task_ref=self.task_id
            else:
                calls=[('task_create',{'subject':'PAUSED_LOCAL_TASK'})]
                task_ref={'producer_index':0,'result_path':['task','id']}
            calls.append(('task_get',{'task_id':task_ref}))
            if not self.missing_update:
                calls.append(('task_update',{'task_id':task_ref,'status':'completed','result_summary':'chosen business result'}))
            calls.append(('describe_dataset',self.args))
        else:
            if self.replay_producer:
                self.replay_producer=False
                return Response(tool_calls=[ToolCall(uuid4().hex,'task_create',{'subject':'PAUSED_LOCAL_TASK'})])
            slots=public_product_slots(view,[{'kind':'claim','tool':'describe_dataset','dataset':'experiment','statistic':'rows'},
                {'kind':'effect','action':'task_create'},{'kind':'effect','action':'task_update'}])
            return Response(tool_calls=[ToolCall(uuid4().hex,'submit_answer',{'content':[],'products':slots})])
        offered={(tool.get('function') or tool)['name'] for tool in tools or []}
        missing=next((name for name,_ in calls if name not in offered),None)
        if missing:return Response(tool_calls=[ToolCall(uuid4().hex,'tool_search',{'keyword':missing})])
        self.calls.extend(name for name,_ in calls)
        self.phase='resume' if self.phase=='initial' else 'terminal'
        return Response(tool_calls=[ToolCall(uuid4().hex,name,deepcopy(args)) for name,args in calls])

    def review_live(self,request):
        self.validate_review_input(request)
        from data_agent.llm.client import Response
        self.audit_requests.append(deepcopy(request))
        rows=[c for c in request['claims'] if c.get('dataset')=='experiment' and c['label']=='记录数']
        assert len(rows)==1 and type(rows[0]['value']) is int and rows[0]['value']==3 and rows[0]['unit']=='条'
        assert all(p['kind']=='request' and (p['text'].split('\n分析文件: ',1)[0]==self.original or
            p['purpose']=='business_obligation' and p['text'] in {'先创建本会话任务','创建本会话任务','将任务标为完成'}) for p in request['parts'].values())
        created=[t for p in request['products'].values() if p.get('action')=='task_create'
                 for t in p['object']['identity']['tasks']]
        completed=[t for p in request['products'].values() if p.get('action')=='task_update'
                   for t in p['object']['identity']['tasks'] if t['status']=='completed']
        assert len(created)==1 and created[0]['subject']=='PAUSED_LOCAL_TASK' and created[0]['status']=='pending'
        updated=len(completed)==1 and all(completed[0][k]==created[0][k] for k in ('id','instance_id','subject'))
        decisions={slot:{'disposition':'accept' if updated else 'gap',
            'reason':'原问还要求把同一任务完成；选择统计范围不撤销任务操作，实际任务更新和三条记录均须保留。'}
            for slot in request['parts']}
        return Response(text=json.dumps({'command':'submit_review','decisions':decisions},ensure_ascii=False))


@pytest.mark.parametrize('cold',[False,True])
@pytest.mark.parametrize('fault',['none','missing_update','producer_detail'])
@pytest.mark.parametrize('typed_operations',[False,True])
def test_same_c14_task_result_survives_real_choice_and_cold_resume(engine,cold,fault,typed_operations,tmp_path,scope_limit_all=False,producer_before_choice=True,replay_producer=False):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.task_manager import task_manager
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    _,cfg=engine
    from tests.test_n2_multiturn_context import fixed_client
    first_sdk=[];resumed_sdk=[]
    first_author=PausedTaskAuthor(typed_operations=typed_operations,scope_limit_all=scope_limit_all,
        producer_before_choice=producer_before_choice,replay_producer=replay_producer)
    first_client=fixed_client(first_author,first_sdk)
    manager=AgentManager(client_factory=lambda **kw:first_client,auxiliary_client_factory=lambda:first_client)
    app=create_app();app.config['agent_manager']=manager
    sid='task_choice_'+str(cold)+'_'+fault
    with app.test_client() as http:
        ticket=http.post('/api/upload',data={'file':(io.BytesIO(b'amount\n10\n20\n30\n'),'experiment.csv')},content_type='multipart/form-data').get_json()
        first=events(http.post('/api/chat',json={'session_id':sid,'message':first_author.original,'uploads':[ticket]}))
        (tmp_path/'initial-events.json').write_text(json.dumps(first,ensure_ascii=False,indent=2),encoding='utf-8')
        assert [d['status'] for name,d in first if name=='turn_end']==['suspended'],first
        loop=manager.get(sid);active=http.get('/api/sessions/'+sid).get_json()['active_confirmation']
        assert 'rows' in {option['value'] for option in active['options']}
        original_roots=deepcopy(loop.context.analysis_state.answer_requirements)
        producers=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='task_create']
        assert len(producers)==int(producer_before_choice)
        assert not [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] in {'task_get','task_update','describe_dataset'}]
        assert not loop.context.analysis_state.accepted_answers and len(first_author.authorization_requests)==1
        if producer_before_choice:
            detail=cfg.sessions_resolved/sid/producers[0]['detail_ref']['path'];original_detail=detail.read_bytes()
            task_id=json.loads(original_detail)['task']['id'];assert type(task_id) is int
            assert task_manager.get(task_id)['status']=='pending'
        author=PausedTaskAuthor('resume',fault=='missing_update',typed_operations,scope_limit_all,
            producer_before_choice,replay_producer) if cold else first_author
        if not cold:author.missing_update=fault=='missing_update'
        if cold:
            resumed_client=fixed_client(author,resumed_sdk)
            manager=AgentManager(client_factory=lambda **kw:resumed_client,auxiliary_client_factory=lambda:resumed_client)
            app.config['agent_manager']=manager
        if fault=='producer_detail':detail.write_bytes(original_detail+b' ')
        payload={'session_id':sid,'confirmation_id':active['confirmation_id'],'expected_version':active['version'],
                 'idempotency_key':'task_choice_once','user_response':'rows'}
        final=events(http.post('/api/chat/resume',json=payload))
        current=manager.get(sid);state=current.context.analysis_state
        (tmp_path/'actual-sdk-frames.json').write_text(json.dumps(first_sdk+resumed_sdk,ensure_ascii=False,indent=2),encoding='utf-8')
        assert sum(row['purpose']=='execution_authorization' for row in first_sdk+resumed_sdk)==1
        (tmp_path/'confirmation-original-and-scope.json').write_text(json.dumps({'original':first_author.original,
            'card':active,'submitted':payload,'root_before':original_roots,'root_after':state.answer_requirements,
            'events':final},ensure_ascii=False,indent=2),encoding='utf-8')
        assert len(first_author.authorization_requests)+(len(author.authorization_requests) if cold else 0)==1
        assert len([r for r in state.tool_receipts if r['tool_name']=='task_create'])==1
        if fault=='producer_detail':
            assert not [r for r in state.tool_receipts if r['tool_name'] in {'task_get','task_update'}]
            assert any(d.get('code')=='result_file_digest' for name,d in final if name in {'tool_issue','error'}),final
            assert not state.accepted_answers
            return
        assert len([r for r in state.tool_receipts if r['tool_name']=='task_get'])==1
        assert len([r for r in state.tool_receipts if r['tool_name']=='task_update'])==int(fault=='none')
        producer,=[r for r in state.tool_receipts if r['tool_name']=='task_create']
        task_id=json.loads((cfg.sessions_resolved/sid/producer['detail_ref']['path']).read_text('utf-8'))['task']['id']
        if replay_producer:
            feedback=[d for name,d in final if name=='tool_result' and d.get('name')=='task_create'
                      and d.get('web',{}).get('status')=='already_executed']
            assert len(feedback)==1,final
            assert feedback[0]['tool_call_id']!=producer['tool_call_id']
            assert len([r for r in state.tool_receipts if r['tool_name']=='task_create'])==1
            created=json.loads((cfg.sessions_resolved/sid/producer['detail_ref']['path']).read_text('utf-8'))['task']
            assert task_manager.get(task_id)['instance_id']==created['instance_id']
        assert task_manager.get(task_id)['status']==('completed' if fault=='none' else 'pending')
        answer=read_answer(sid,state.accepted_answers[-1])
        assert all(o['status']=='answered' for o in answer['requirement_outcomes']) is (fault=='none'),answer
        assert len(author.audit_requests)==1,'Compound original is not sealed by the selected statistical scope alone'
        calls=list(author.calls);count=len(state.tool_receipts)
        replay=events(http.post('/api/chat/resume',json=payload))
        assert author.calls==calls and len(state.tool_receipts)==count
        assert read_answer(sid,state.accepted_answers[-1])==answer
        assert load_session(sid)['messages'][-1]['answer_ref']['answer_id']==answer['answer_id']
        assert 'PAUSED_LOCAL_TASK' in answer['body']


@pytest.mark.parametrize('cold',[False,True])
def test_statistical_card_whole_message_reference_never_closes_uncovered_task(engine,cold,tmp_path):
    test_same_c14_task_result_survives_real_choice_and_cold_resume(engine,cold,'missing_update',False,tmp_path,True)


@pytest.mark.parametrize('cold',[False,True])
@pytest.mark.parametrize('typed_operations',[False,True])
def test_same_c14_unexecuted_task_producer_resumes_with_actual_new_sdk_ids(engine,cold,typed_operations,tmp_path):
    test_same_c14_task_result_survives_real_choice_and_cold_resume(engine,cold,'none',typed_operations,tmp_path,
        producer_before_choice=False)


@pytest.mark.parametrize('cold',[False,True])
def test_completed_task_producer_cannot_reopen_with_a_new_sdk_call_id(engine,cold,tmp_path):
    test_same_c14_task_result_survives_real_choice_and_cold_resume(engine,cold,'none',True,tmp_path,
        replay_producer=True)
