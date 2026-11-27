"""Explicit user questions, suspension, resumption, and overlapping requests."""
from data_agent.agent.confirmation import runtime as confirmation_runtime

import io
import json
import os
from copy import deepcopy
from pathlib import Path

import pytest

from data_agent.agent.confirmation.models import UserConfirmationRequired
from data_agent.tools.registry import registry

from tests.support.execution_authorization import authorization_response, is_authorization_request
from tests.support.publication_runtime import _NativeProductModel, read_sse_events as _askq_events, native_tool_receipt,native_operation_request
from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine


_askq_out=None


@pytest.fixture(autouse=True)
def _question_evidence_destination(tmp_path,monkeypatch):
 path=Path(os.environ['DATA_AGENT_S3_ASK_EVIDENCE']) if os.environ.get('DATA_AGENT_S3_ASK_EVIDENCE') else tmp_path/'evidence'
 path.mkdir(parents=True,exist_ok=True);monkeypatch.setitem(globals(),'_askq_out',path)



_askq_cases=['single','one','four','five','malformed','not_array','empty','bad_late']


def _askq_inputs(case):
 qs=[{'question':f'业务口径{i+1}采用全表还是另选？','options':[{'label':'全表','value':'all','description':'使用全部已上传记录'},{'label':'另选','value':'custom','description':'说明具体口径'}]} for i in range(5)]
 base={'confirmation_type':'metric_scope','blocking_reason':'用户要求计算前明确业务口径，不能代答。'}
 if case=='single':return dict(base,question=qs[0]['question'],options=qs[0]['options'])
 raw=json.dumps(qs[:1 if case=='one' else 4 if case=='four' else 5],ensure_ascii=False)
 if case=='malformed':raw='[{"question":"业务口径未完整'
 if case=='not_array':raw=json.dumps({'question':'真实多问题请求错误形状'},ensure_ascii=False)
 if case=='empty':raw='[]'
 if case=='bad_late':raw=json.dumps([qs[0],42],ensure_ascii=False)
 return dict(base,question='错误回退：只回答第一项',questions=raw)


def _askq_capture(name,payload):
 target=_askq_out;target.mkdir(exist_ok=True)
 (target/(name+'.json')).write_text(json.dumps(payload,ensure_ascii=False,indent=2,default=str),encoding='utf-8')


def _askq_same_visible_questions(visible, expected):
 rows=[]
 for question in expected:
  row=dict(question);row['options']=[dict(option,description=option.get('description','')) for option in question.get('options',[])];rows.append(row)
 return len(visible)==len(rows) and len({q.get('question_id') for q in visible})==len(rows) and all(q.get('question_id') for q in visible) and [{k:v for k,v in q.items() if k!='question_id'} for q in visible]==rows


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',_askq_cases)
def test_explicit_question_input_not_silently_replaced_s3_ask_question(engine,case,route):
 loop,cfg=engine;args=_askq_inputs(case);before=[];result=None;error=None;signal=None
 native_operation_request(loop,'仅展示给定原业务问题及全部选项；坏多问题结构须明确拒绝，不静默截短或换回第一题。',['ask_user_question'])
 def actual_producer_checkpoint():before.append(deepcopy(loop.context.analysis_state.to_dict()))
 try:
  _,actual=native_tool_receipt(loop,route,'ask_user_question',args,before_execute=actual_producer_checkpoint,result_kind='native')
  result=actual if isinstance(actual,str) else actual.summary if hasattr(actual,'summary') else json.dumps(actual,ensure_ascii=False)
 except UserConfirmationRequired as exc:signal={'question':exc.question,'options':exc.options,'context':exc.context,'multi_select':exc.multi_select}
 except Exception as exc:error={'type':type(exc).__name__,'message':str(exc)}
 after=deepcopy(loop.context.analysis_state.to_dict());_askq_capture(case+'_'+route,dict(case=case,route=route,input=args,result=result,error=error,signal=signal,before=before,after=after,provider_calls=0));assert len(before)==1 and before[0]==after
 if case in {'single','one','four'}:
  assert signal is not None
  if case in {'one','four'}:assert json.loads(signal['context'])==json.loads(args['questions'])
  else:assert signal['question']==args['question'] and signal['options']==args['options']
 else:
  assert signal is None,'Explicit unsupported multi-question input must not suspend with a truncated or fallback question'
  assert error or (result and json.loads(result).get('error'))


@pytest.mark.parametrize('case', ['single', 'four', 'bad_late'])
def test_normal_loop_question_suspend_resume_and_original_fact_s3_ask_question(engine, tmp_path, monkeypatch, case):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response, ToolCall
    origin, cfg = engine
    origin._reset_turn_tracking()
    content = '加载上传数据并命名为experiment，先询问业务口径；我答复后再按全表计算真实记录数。若询问参数有错先明确报告，不能把缺失问题当作已回答。'
    args = _askq_inputs(case)
    corrected = dict(_askq_inputs('one'))
    corrected['questions'] = json.dumps([{'question': '修正后业务口径：是否采用全部上传记录？', 'options': [{'label': '全表', 'value': 'all'}, {'label': '另选', 'value': 'custom'}]}], ensure_ascii=False)
    original_args = deepcopy(args)
    proposal = {'choices': [{'value': 'all', 'label': '全表', 'results': [{'source_ref': '$original_message', 'meaning': '按原请求采用全部上传记录计算experiment实际行数，不另造时间范围', 'scope': {'datasets': ['experiment'], 'quantity': 'rows'}}], 'explicit_limit_refs': ['$original_message']}]}
    if case != 'bad_late':
        args = dict(args, necessary_scope=json.dumps(proposal, ensure_ascii=False))
    corrected = dict(corrected, necessary_scope=json.dumps(proposal, ensure_ascii=False))
    preparatory = [('start_analysis', {'datasets': ['experiment']}), ('ask_user_question', args)] + ([('ask_user_question', corrected)] if case == 'bad_late' else [])
    model = _NativeProductModel(content, 'experiment', 'describe_dataset', {'name': 'experiment', 'record_count': True, 'sum_columns': []}, [{'kind': 'measurement', 'scope': {'datasets': ['experiment'], 'quantity': 'rows'}}], preparatory_calls=preparatory, authorization_permissions='all')
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'ask_' + case
    raw = b'amount\n10\n20\n30\n'
    resume_events = []
    answer = None
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'experiment.csv')}, content_type='multipart/form-data').get_json()
        model.ticket = ticket
        first = _askq_events(http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]}))
        detail = http.get('/api/sessions/' + sid).get_json()
        active = detail.get('active_confirmation')
        expected_args = args if case in {'single', 'one', 'four'} else corrected
        valid_active = active and content in active['question'] and ({o['value'] for o in active['options']} == {'all', 'revise_scope'})
        if valid_active:
            record = confirmation_runtime.confirmation_service(manager.get(sid)).get(sid, active['confirmation_id'])
            assert record.source == 'host_necessary_scope.v1' and record.resolution_params['necessary_scope']['choices'][0]['results'][0]['scope'] == {'datasets': ['experiment'], 'quantity': 'rows'}
            user_response = 'all'
            resume_events = _askq_events(http.post('/api/chat/resume', json={'session_id': sid, 'confirmation_id': active['confirmation_id'], 'expected_version': active['version'], 'idempotency_key': sid + '_answer', 'user_response': user_response}))
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)
    loop = manager.get(sid)
    last = next((m for m in reversed(saved.get('messages', [])) if m.get('answer_ref')), None)
    if last:
        answer = read_answer(sid, last['answer_ref'])
    assert 'ask_user_question' in model.calls
    assert valid_active, 'Invalid original request must be refused; only a complete corrected request may become pending'
    assert active is not None
    assert content in active['question'] and {o['value'] for o in active['options']} == {'all', 'revise_scope'}
    if case == 'four':
        assert len(json.loads(original_args['questions'])) == 4
        assert [q['question'] for q in json.loads(original_args['questions'])] == [f'业务口径{i + 1}采用全表还是另选？' for i in range(4)]
    if case == 'bad_late':
        assert model.calls.count('ask_user_question') == 2
    assert answer and answer['requirement_outcomes'][0]['status'] == 'answered'
    assert refreshed['active_confirmation'] is None
    assert all((b['tool_name'] == 'describe_dataset' for c in answer['source_snapshot']['claims'] for b in c['basis_refs']))
    assert any((c['value'] == 3 for c in answer['source_snapshot']['claims']))


def test_shared_web_actual_overlap_rejects_before_intake_then_admits_after_terminal(http_engine, tmp_path, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    _, cfg = http_engine
    monkeypatch.setattr(cfg, 'project_dir', tmp_path / 'project')
    cfg.project_resolved.mkdir(parents=True, exist_ok=True)
    entered = threading.Event()
    release = threading.Event()
    sid = 'shared_overlap'
    content = '仅导出当前会话为first并保留导出效果。'

    def model_for(content):
        return _NativeProductModel(content,None,None,None,[],
            terminal_content=[{'purpose':'limitation','text':'当前不支持会话文档导出；该请求未完成，没有生成文件。'}],
            review_original=content,expected_result_available=False,authorization_permissions='none')

    class Gate:

        def __init__(self):
            self.delegate = model_for(content)
            self.blocked = False
            self.classifications = 0
            self.authorization_requests = []

        def chat(self, messages, system='', **kw):
            if is_authorization_request(kw.get('tools')):
                request = json.loads(messages[-1]['content'])
                self.authorization_requests.append(deepcopy(request))
                return authorization_response(request, permitted=())
            if system == '你是一个JSON输出器，只返回JSON，不要其他内容。':
                self.classifications += 1
            elif not self.blocked:
                self.blocked = True
                entered.set()
                assert release.wait(15), 'overlap oracle did not release original request'
            return self.delegate.chat(messages, system=system, **kw)

        def chat_once(self, messages, system='', response_format=None, **kw):
            assert response_format=={'type':'json_object'}
            return self.chat(messages,system=system,**kw)

        def stream_chat_structured(self, *a, **kw):
            from data_agent.llm.client import StreamTextDelta, StreamComplete
            response = self.chat(*a, **kw)
            if response.text:
                yield StreamTextDelta(response.text)
            yield StreamComplete(response)
    model = Gate()
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    root = cfg.sessions_resolved / sid

    def send(payload):
        with app.test_client() as http:
            response = http.post('/api/chat', json=payload)
            return (response.status_code, response.get_data(as_text=True))
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(send, dict(session_id=sid, message=content))
        try:
            assert entered.wait(15), 'original AgentLoop did not reach public model boundary'
            assert model.authorization_requests == []
            assert any(m.get('role')=='user' and m.get('content')==content
                       for m in load_session(sid)['messages'])
            before = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}
            calls = list(model.delegate.calls)
            classifications = model.classifications
            competing = workers.submit(send, dict(session_id=sid, message='竞争请求不得进入原需求', uploads=[dict(upload_id='not-a-real-ticket')]))
            status, rejected = competing.result(timeout=10)
            after = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}
            assert status == 409 and json.loads(rejected)['session_id'] == sid
            assert before == after and calls == model.delegate.calls and (classifications == model.classifications)
            assert model.authorization_requests == [], 'Rejected overlap must not enter independent authorization either'
            assert manager.runs.snapshot(sid)['status'] == 'running'
        finally:
            release.set()
        status, raw = first.result(timeout=30)
    events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in raw.split('\n\n') if b.startswith('event:')]
    ends = [v for k, v in events if k == 'turn_end']
    first_message = next((m for m in reversed(load_session(sid)['messages']) if m.get('answer_ref')))
    answer = read_answer(sid, first_message['answer_ref'])
    originals = {p: p.read_bytes() for p in root.rglob('*.json') if p.parent.name in {'analyses', 'analysis_flow', 'tool_outputs'}}
    assert status == 200 and len(ends) == 1 and (ends[0]['status'] == 'completed') and (ends[0]['reply_content'] == answer['body'])
    assert [name for name in model.delegate.calls if name != 'tool_search'] == [] and answer['requirement_outcomes'][0]['status'] != 'answered'
    assert '当前不支持会话文档导出' in answer['body']
    assert manager.runs.snapshot(sid)['status'] == 'completed'
    model.delegate = model_for('仅导出当前会话为second并保留导出效果。')
    status, raw_after = send(dict(session_id=sid, message=model.delegate.content))
    after_events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in raw_after.split('\n\n') if b.startswith('event:')]
    after_ends = [v for k, v in after_events if k == 'turn_end']
    assert status == 200 and len(after_ends) == 1 and (after_ends[0]['status'] == 'completed') and (after_ends[0]['turn_id'] != ends[0]['turn_id'])
    assert [name for name in model.delegate.calls if name != 'tool_search'] == [] and all((p.read_bytes() == v for p, v in originals.items()))
    assert model.authorization_requests == []
    app.config['agent_manager'] = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    with app.test_client() as http:
        cold = http.get('/api/sessions/' + sid).get_json()
    assert any((m.get('answer_ref') == first_message['answer_ref'] and m['content'] == answer['body'] for m in cold['messages']))
    assert not any((m.get('role') == 'user' and m.get('content') == '竞争请求不得进入原需求' for m in load_session(sid)['messages']))


@pytest.mark.parametrize("route",["assign","projection"])
@pytest.mark.parametrize("accepted",[False,True])
def test_s3_r07_execution_notice_keeps_accepted_reply_identity_separate(route,accepted):
    from data_agent.session.public_messages import assign_reply_ids,assistant_replies
    answer={"role":"assistant","content":"原接受答案：3行。","reply_id":"original_reply"}
    if accepted:
        from data_agent.agent.publication.contracts import digest
        sha=digest(answer['content'])
        answer.update(answer_id="original_answer",answer_ref={"answer_id":"original_answer","content_sha256":sha},answer_sha256=sha)
    notice={"role":"assistant","content":"执行失败：冲突回答。"}
    if route=="projection":notice["reply_id"]="failure_reply"
    messages=[{"role":"user","content":"计算全表记录数。"},answer,notice]
    if route=="assign":
        assign_reply_ids(messages)
        assert (messages[1]["reply_id"]!=messages[2]["reply_id"]) is accepted
        assert messages[1]["reply_id"]=="original_reply"
    else:
        replies=assistant_replies(messages,"s3_identity")
        assert len(replies)==(2 if accepted else 1)
        assert replies[0]["reply_id"]=="original_reply"
        if accepted:
            assert replies[0]["content"]==answer["content"] and replies[0]["answer_ref"]==answer["answer_ref"]
            assert replies[1]["reply_id"]=="failure_reply" and not replies[1].get("answer_ref")
