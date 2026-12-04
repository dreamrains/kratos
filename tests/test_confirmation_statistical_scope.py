"""A real statistical choice survives durable confirmation and resume.

The retired generic todo operations are approved exits. Their original independent
3-row/mean-20 oracle remains on actual native products through HTTP and cold read.
"""

from data_agent.session.history import committed_answer_refs
from copy import deepcopy
import io
import json

import pytest

from tests.test_shared_contract_normal_chains import engine
from tests.support.publication_runtime import _NativeProductModel


def events(response):
    return [(block.split('\n',1)[0][7:],json.loads(block.split('\ndata: ',1)[1]))
            for block in response.get_data(as_text=True).split('\n\n') if block.startswith('event:')]


class StatisticalChoiceAuthor(_NativeProductModel):
    original='加载上传的 experiment.csv，并命名为experiment；让我选择报告全表记录数或amount平均金额，确认后交付所选统计。'

    def __init__(self,choice,*,resuming=False):
        quantity='rows' if choice=='rows' else 'mean'
        scope={'datasets':['experiment'],'quantity':quantity,**({'metrics':['amount']} if choice=='mean' else {})}
        super().__init__(self.original,'experiment','describe_dataset',
            {'name':'experiment',**({'record_count':True,'sum_columns':[]} if choice=='rows' else {})},
            [{'kind':'measurement','scope':scope}],
            preparatory_calls=[] if resuming else [('ask_user_question',{'necessary_scope':json.dumps({'choices':[
                {'value':value,'label':label,'results':[{'source_ref':'$original_message','meaning':label,'scope':selected}],
                 'explicit_limit_refs':['$original_message']} for value,label,selected in (
                    ('rows','报告experiment全表记录数',{'datasets':['experiment'],'quantity':'rows'}),
                    ('mean','报告experiment的amount平均金额',{'datasets':['experiment'],'metrics':['amount'],'quantity':'mean'}))]},ensure_ascii=False)})],
            product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'experiment','statistic':quantity}],
            expected_result_available=True,expected_root_kind='result')


@pytest.mark.parametrize('cold',[False,True])
@pytest.mark.parametrize('choice',['rows','mean'])
def test_same_c14_statistical_choice_keeps_exact_product_and_cold_resume(engine,cold,choice,tmp_path):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_n2_multiturn_context import fixed_client
    _,cfg=engine
    first_sdk,resumed_sdk=[],[]
    initial=StatisticalChoiceAuthor(choice)
    client=fixed_client(initial,first_sdk)
    manager=AgentManager(client_factory=lambda **kw:client,auxiliary_client_factory=lambda:client)
    app=create_app();app.config['agent_manager']=manager
    sid='statistical_choice_'+choice+'_'+str(cold)
    with app.test_client() as http:
        ticket=http.post('/api/upload',data={'file':(io.BytesIO(b'amount\n10\n20\n30\n'),'experiment.csv')},content_type='multipart/form-data').get_json()
        initial.ticket=ticket
        first=events(http.post('/api/chat',json={'session_id':sid,'message':initial.original,'uploads':[ticket]}))
        assert [d['status'] for name,d in first if name=='turn_end']==['suspended'],first
        loop=manager.get(sid);active=http.get('/api/sessions/'+sid).get_json()['active_confirmation']
        assert {'rows','mean'} <= {option['value'] for option in active['options']}
        assert not any(r['tool_name']=='describe_dataset' for r in loop.context.analysis_state.tool_receipts)
        assert not committed_answer_refs(loop.session_id)
        if cold:
            resumed=StatisticalChoiceAuthor(choice,resuming=True)
            second=fixed_client(resumed,resumed_sdk)
            manager=AgentManager(client_factory=lambda **kw:second,auxiliary_client_factory=lambda:second)
            app.config['agent_manager']=manager
        payload={'session_id':sid,'confirmation_id':active['confirmation_id'],'expected_version':active['version'],
                 'idempotency_key':'statistical_choice_once','user_response':choice}
        final=events(http.post('/api/chat/resume',json=payload))
        state=manager.get(sid).context.analysis_state
        assert [d['status'] for name,d in final if name=='turn_end']==['completed'],final
        measured,=[r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
        raw=(cfg.sessions_resolved/sid/measured['detail_ref']['path']).read_bytes()
        result=json.loads(raw);assert result['shape']['rows']==3
        if choice=='mean':assert result['field_statistics'][0]['stats']['mean']==20
        answer=read_answer(sid,committed_answer_refs(state.session_id)[-1])
        selected={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
        facts=[c for c in answer['source_snapshot']['claims'] if c['id'] in selected and c['target'].get('statistic')==choice]
        assert len(facts)==1 and facts[0]['value']==(3 if choice=='rows' else 20)
        assert facts[0]['basis_refs'][0]['receipt_id']==measured['id']
        assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
        assert sum(r['purpose']=='publication_review' for r in first_sdk+resumed_sdk)==1
        count=len(state.tool_receipts)
        replay=events(http.post('/api/chat/resume',json=payload))
        assert len(state.tool_receipts)==count and read_answer(sid,committed_answer_refs(state.session_id)[-1])==answer
        assert load_session(sid)['messages'][-1]['answer_ref']['answer_id']==answer['answer_id']
        manager=AgentManager(client_factory=lambda **kw:object(),auxiliary_client_factory=lambda:object())
        app.config['agent_manager']=manager
        refreshed=http.get('/api/sessions/'+sid).get_json()
        assert any(m.get('content')==answer['body'] and m.get('answer_ref',{}).get('answer_id')==answer['answer_id'] for m in refreshed['messages'])
        assert (cfg.sessions_resolved/sid/measured['detail_ref']['path']).read_bytes()==raw
    (tmp_path/'statistical-choice.json').write_text(json.dumps(dict(first=first,final=final,replay=replay,sdk=first_sdk+resumed_sdk,answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf8')


@pytest.mark.parametrize('case', ['single', 'batch', 'foreign_get', 'foreign_update',
                                  'foreign_batch', 'foreign_block', 'foreign_create'])
def test_original_task_request_keeps_only_its_authorized_upload_count(engine, case):
    from hashlib import sha256
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response, ToolCall
    from data_agent.session.history import load_session
    from data_agent.tools.registry import registry
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from tests.support.publication_runtime import published_refs

    _, cfg = engine
    original = '分析上传数据，将其命名为experiment；先维护本会话任务，再报告真实记录数。'
    limitation = '当前不提供通用待办维护；本次只核上传表的记录数。'
    retired = {'task_create', 'task_update', 'task_get', 'task_list'}
    assert retired.isdisjoint(registry.tool_names)
    old_dir = cfg.project_resolved / 'tasks'
    old_dir.mkdir(parents=True)
    foreign = old_dir / 'task_19.json'
    archived = b'{"id":19,"session_id":"private_session","subject":"PRIVATE_OTHER_SESSION"}'
    foreign.write_bytes(archived)
    local = {'producer_index': 0, 'result_path': ['task', 'id']}
    proposals = {
        'single': ('task_create', {'subject': 'LOCAL_TASK'}),
        'batch': ('task_create', {'tasks': json.dumps([{'subject': 'LOCAL_TASK'}])}),
        'foreign_get': ('task_get', {'task_id': 19}),
        'foreign_update': ('task_update', {'task_id': 19, 'status': 'deleted'}),
        'foreign_batch': ('task_update', {'updates': json.dumps([{'task_id': local, 'status': 'failed'},
                                                                 {'task_id': 19, 'status': 'completed'}])}),
        'foreign_block': ('task_update', {'task_id': local, 'addBlocks': '[19]'}),
        'foreign_create': ('task_create', {'tasks': json.dumps([{'subject': 'INJECTED', 'session_id': 'private_session'}])})}
    tool, arguments = proposals[case]

    class Author(_NativeProductModel):
        proposed = False

        def chat(self, messages, system='', tools=None, **kwargs):
            if '</accepted_answer_contract>\n' in system:
                offered = {item.get('function', item)['name'] for item in tools or []}
                assert retired.isdisjoint(offered)
                if not self.proposed:
                    self.proposed = True
                    return Response(tool_calls=[ToolCall('retired_original', tool, deepcopy(arguments))])
            return super().chat(messages, system=system, tools=tools, **kwargs)

    author = Author(original, 'experiment', 'describe_dataset', {'name': 'experiment', 'record_count': True}, [],
                    terminal_content=[{'text': limitation}], expected_result_available=False,
                    product_filters=[{'kind': 'claim', 'dataset': 'experiment', 'statistic': 'rows'}])
    manager = AgentManager(client_factory=lambda **_: author, auxiliary_client_factory=lambda: author)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'original_task_' + case
    source = b'amount\n10\n20\n30\n'
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(source), 'experiment.csv')},
                           content_type='multipart/form-data').get_json()
        assert ticket['sha256'] == 'sha256:' + sha256(source).hexdigest()
        author.ticket = ticket
        result = events(http.post('/api/chat', json={'session_id': sid, 'message': original, 'uploads': [ticket]}))
        loop = manager.get(sid)
        attempted, = [m for m in loop.messages if m.get('tool_call_id') == 'retired_original']
        assert attempted['name'] == tool and attempted['tool_issue']['code'] == 'tool_not_offered'
        receipts = loop.context.analysis_state.tool_receipts
        assert retired.isdisjoint(r['tool_name'] for r in receipts)
        measured, = [r for r in receipts if r['tool_name'] == 'describe_dataset']
        assert measured['arguments']['name'] == 'experiment'
        saved = load_session(sid)['messages'][-1]
        answer = read_answer(sid, saved['answer_ref'])
        fact, = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
        assert fact['value'] == 3 and fact['basis_refs'][0]['receipt_id'] == measured['id']
        end, = [data for kind, data in result if kind == 'turn_end']
        assert end['reply_content'] == saved['content'] == answer['body'] and limitation in answer['body']
        assert [r['status'] for r in answer['requirement_outcomes']] == ['partial'] and len(author.audit_requests) == 1
        app.config['agent_manager'] = AgentManager(client_factory=lambda **_: object())
        cold = http.get('/api/sessions/' + sid).get_json()
        assert any(m.get('answer_ref') == saved['answer_ref'] and m['content'] == answer['body'] for m in cold['messages'])
        assert 'PRIVATE_OTHER_SESSION' not in json.dumps([result, cold])
    assert list(old_dir.iterdir()) == [foreign] and foreign.read_bytes() == archived
