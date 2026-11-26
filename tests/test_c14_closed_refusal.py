"""Approved E: closed non-permission never hides a broken execution fence."""
from copy import deepcopy
import json
import pytest

from tests.test_trusted_publication_semantics import engine, execute
from tests.test_execution_authorization import PermissionClient, install, run, CONCEPT, EXPLANATION


@pytest.mark.parametrize('route', ['direct', 'sdk'])
@pytest.mark.parametrize('streaming', [False, True])
def test_stable_closed_nonpermission_reaches_original_answer_without_execution(engine, monkeypatch, route, streaming):
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    physical = []
    monkeypatch.setattr(registry, 'execute', lambda *args: physical.append(args))
    author = PermissionClient(bad=('describe_dataset', {'name': 'orders'}))
    install(loop, author, route)
    body, events = run(loop, CONCEPT, streaming)
    assert EXPLANATION in body and not physical and not loop.context.analysis_state.tool_receipts
    assert len(author.authorizations) == len(author.review.audit_requests) == 1
    message = next(m for m in loop.messages if m.get('permission_refusal'))
    proof = message['permission_refusal']
    assert proof['status'] == 'closed_nonpermission' and proof['tool_name'] == 'describe_dataset'
    assert message['tool_issue']['fault_scope'] == 'call' and message['tool_issue']['recoverability'] == 'correct_proposal'
    assert '未获许可' in message['public_summary'] and '参数' not in message['public_summary']
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert answer['body'] == body and not answer['source_snapshot']['claims']
    assert answer['requirement_outcomes'][0]['status'] == 'answered'
    if streaming:
        assert not any(e['type'] in {'error', 'suspended'} for e in events)
        assert '未获许可' in next(e['web']['summary'] for e in events if e['type'] == 'tool_result')
    assert loop.context.turn_state.tool_calls == 0


@pytest.mark.parametrize('fault', ['description', 'callable', 'code_filename', 'declare', 'input_fields',
                                  'origin', 'response_sha', 'history', 'rules', 'permission_owner', 'scope_guard', 'frame_guard', 'inspector'])
def test_nonpermission_requires_intact_contract_originals_frame_and_real_owners(engine, monkeypatch, fault):
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.turns import RequestFrame
    from data_agent.session.history import push_messages
    loop, cfg = engine
    physical = []
    author = PermissionClient(bad=('describe_dataset', {'name': 'orders'}))
    actual = author.chat
    changed = []
    if fault=='response_sha':
        from data_agent.agent import execution_authorization
        authorize=execution_authorization.authorize_proposed_actions
        def tamper_after_original(*args,**kwargs):
            yield from authorize(*args,**kwargs)
            root=next(r for r in loop.context.analysis_state.answer_requirements if r.get('execution_authorization'))
            record=root['execution_authorization']
            assert record['status']=='decided' and len(author.authorizations)==1
            path=cfg.sessions_resolved/loop.session_id/record['response_ref']['path']
            original=path.read_bytes()
            import hashlib
            assert 'sha256:'+hashlib.sha256(original).hexdigest()==record['response_ref']['sha256']
            path.write_bytes(original+b' ')
            changed.append(fault)
        monkeypatch.setattr(execution_authorization,'authorize_proposed_actions',tamper_after_original)
    def chat(messages, system='', tools=None, **kwargs):
        response = actual(messages, system=system, tools=tools, **kwargs)
        if fault!='response_sha' and response.tool_calls and response.tool_calls[0].name == 'describe_dataset' and not changed:
            changed.append(fault)
            tool = registry.get('describe_dataset')
            if fault in {'description', 'origin'}:
                monkeypatch.setattr(tool, fault, getattr(tool, fault) + '.changed')
            elif fault == 'callable':
                monkeypatch.setattr(tool, 'func', lambda **kw: physical.append(kw))
            elif fault == 'code_filename':
                monkeypatch.setattr(tool.func, '__code__', tool.func.__code__.replace(co_filename='changed-owner.py'))
            elif fault in {'declare', 'input_fields'}:
                monkeypatch.setattr(tool, fault, lambda *a, **kw: [])
            elif fault == 'history':
                push_messages(loop.session_id, [{'role': 'user', 'content': 'different original', 'request_id': 'foreign'}])
            elif fault == 'rules':
                loop._effective_rule_context = {'changed': True}
            else:
                fn = (loop._invoke_tool_prepared.__defaults__[1] if fault == 'permission_owner' else
                      loop._invoke_tool_prepared.__defaults__[0] if fault == 'scope_guard' else
                      RequestFrame.require_offered_tool if fault == 'frame_guard' else
                      RequestFrame.require_offered_tool.__kwdefaults__['_inspect'])
                monkeypatch.setattr(fn, '__code__', fn.__code__.replace(co_filename='changed-guard.py'))
        return response
    monkeypatch.setattr(author, 'chat', chat)
    monkeypatch.setattr(registry, 'execute', lambda *a: physical.append(a))
    install(loop, author, 'direct')
    body, _ = run(loop, CONCEPT, False)
    assert changed == [fault] and not physical and not loop.context.analysis_state.tool_receipts
    assert not author.review.audit_requests and len(author.main_views) == 1
    assert EXPLANATION not in body and not loop.context.analysis_state.accepted_answers
    assert not any(m.get('permission_refusal') for m in loop.messages)


def test_declined_source_change_keeps_independent_knowledge_without_data_execution(engine,monkeypatch):
    import pandas as pd
    from data_agent.tools.registry import registry
    from tests.support.source_units import external_source_write
    from tests.support.publication_inputs import read_original_frame
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine
    physical=[];changed=[]
    author=PermissionClient(bad=('describe_dataset',{'name':'orders'}))
    original=author.chat
    identity=loop.context.workspace._publication_data_identity('orders')
    def chat(messages,system='',**kwargs):
        response=original(messages,system=system,**kwargs)
        if response.tool_calls and response.tool_calls[0].name=='describe_dataset' and not changed:
            external_source_write(loop,'orders',pd.DataFrame({'amount':[999]}))
            assert read_original_frame(loop,'orders')['amount'].tolist()==[999]
            assert not loop.context.workspace._receipt_identity_matches('orders',identity)
            changed.append(True)
        return response
    monkeypatch.setattr(author,'chat',chat)
    monkeypatch.setattr(registry,'execute',lambda *args:physical.append(args))
    install(loop,author,'direct')
    body,events=run(loop,CONCEPT,True)
    assert changed and EXPLANATION in body and not physical and not loop.context.analysis_state.tool_receipts
    assert len(author.main_views)==2 and len(author.authorizations)==len(author.review.audit_requests)==1
    message,=[row for row in loop.messages if row.get('permission_refusal')]
    assert message['permission_refusal']['status']=='closed_nonpermission'
    assert not any(event['type'] in {'error','suspended'} for event in events)
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert answer['body']==body and not answer['source_snapshot']['claims']
    assert all(row['status']=='answered' for row in answer['requirement_outcomes'])
    assert loop.context.turn_state.tool_calls==0


def _kernel(loop, tools, permitted, proposed):
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import kernel_request_frame
    kernel_request_frame(loop, tools, '执行明确获准的文件操作；禁止当前数据计算。')
    author = authorize_existing_request(loop, permitted=permitted, proposed=proposed)
    assert len(author.requests) == 1
    return kernel_request_frame(loop, tools)


def _response(loop, frame, calls):
    from data_agent.llm.client import Response, bind_request_frame
    loop.messages.append({'role': 'assistant', 'content': '', 'tool_calls': [
        {'id': c.id, 'type': 'function', 'function': {'name': c.name, 'arguments': json.dumps(c.arguments)}} for c in calls]})
    with bind_request_frame(frame):
        return Response(tool_calls=calls)


@pytest.mark.parametrize('position', [0, 1])
def test_batch_hard_fence_prevents_even_an_earlier_independent_dispatch(engine, monkeypatch, position):
    from data_agent.tools.registry import registry
    from data_agent.llm.client import ToolCall
    loop, _ = engine
    calls = [ToolCall('files', 'list_files', {'pattern': '*.txt'})]
    calls.insert(position, ToolCall('changed', 'describe_dataset', {'name': 'orders'}))
    frame = _kernel(loop, ['describe_dataset', 'list_files'], ('describe_dataset', 'list_files'), calls)
    tool = registry.get('describe_dataset')
    monkeypatch.setattr(tool, 'description', tool.description + ' changed')
    physical = []
    monkeypatch.setattr(registry, 'execute', lambda *a: physical.append(a))
    events = list(loop._process_tool_calls(_response(loop, frame, calls), 1))
    assert not physical and not loop.context.analysis_state.tool_receipts
    assert any(e.get('code') == 'tool_contract_changed' for e in events)
    results = [m for m in loop.messages if m.get('role') == 'tool' and m.get('tool_call_id') in {'files', 'changed'}]
    assert len(results) == 2 and len({m['tool_call_id'] for m in results}) == 2
    assert 'Not dispatched' in next(m['content'] for m in results if m['tool_call_id'] == 'files')


def test_local_refusal_preserves_independent_metadata_and_real_model_prerequisite(engine, monkeypatch):
    from data_agent.llm.client import ToolCall
    loop,_=engine
    from data_agent.tools import ml
    monkeypatch.setattr(ml,'_trained_models',{})
    monkeypatch.setattr(ml,'_trained_model_metadata',{})
    calls=[ToolCall('denied','describe_dataset',{'name':'orders'}),
           ToolCall('no_model','shap_analysis',{'name':'orders','target_col':'amount'}),
           ToolCall('independent','list_data',{})]
    frame=_kernel(loop,['shap_analysis','list_data'],('shap_analysis','list_data'),calls)
    events=list(loop._process_tool_calls(_response(loop,frame,calls),1))
    assert not any(r['tool_name']=='shap_analysis' for r in loop.context.analysis_state.tool_receipts)
    assert [r['tool_name'] for r in loop.context.analysis_state.tool_receipts]==['list_data'], events
    refused=next(m for m in loop.messages if m.get('tool_call_id')=='denied')
    assert refused['tool_issue']['code']=='execution_not_authorized'
    missing=next(m for m in loop.messages if m.get('tool_call_id')=='no_model')
    payload=json.JSONDecoder().raw_decode(missing['content'])[0]
    assert payload.get('error') and not payload.get('shap_importance')
    assert payload.get('error_type') not in {'execution_not_authorized','request_frame_missing'}
    assert any(e['type']=='tool_result' and e['name']=='list_data' for e in events)


def test_repeated_closed_refusals_keep_the_original_error_limit_without_physical_calls(engine, monkeypatch):
    from data_agent.llm.client import ToolCall
    loop, _ = engine
    frame = _kernel(loop, [], (), [ToolCall('0', 'describe_dataset', {'name': 'orders'})])
    for i in range(3):
        events = loop._invoke_tool(ToolCall(str(i), 'describe_dataset', {'name': 'orders'}), 1, frame)
    assert loop.context.turn_state.tool_calls == 0 and not loop.context.analysis_state.tool_receipts
    assert loop._turn_budget_exhaustion and not any(m.get('name') == 'describe_dataset' and m.get('resolves') for m in loop.messages)
    issues = [m['tool_issue'] for m in loop.messages if m.get('tool_issue')]
    assert [i['recoverability'] for i in issues] == ['correct_proposal', 'correct_proposal', 'finalize']


@pytest.mark.parametrize('changed_source', [False, True])
def test_hard_stop_preserves_only_independent_pinned_verified_products(engine, monkeypatch, changed_source):
    from tests.support.publication_runtime import request, kernel_request_frame
    from tests.test_publication_runtime_files import _file_spec
    from data_agent.tools.registry import registry
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.accepted_answers import read_answer
    import pandas as pd
    loop, _ = engine
    request(loop, '报告amount原合计并列目录；失败项不称完成。', [
        {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}},
        _file_spec('list_files', pattern='*.txt')])
    execute(loop, 'describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']})
    frame = kernel_request_frame(loop, ['list_files'])
    # A kernel-only frame has no actual publication products. Pin through the
    # normal request producer before testing preservation of an already seen fact.
    frame = next(e['response'].request_frame for e in loop._model_round(1, streaming=False) if e['type'] == '_response')
    pinned = [claim for claim in json.loads(frame.products_json)['claim'].values()
              if claim.get('target',{}).get('statistic')=='sum'
              and claim.get('target',{}).get('metric')=='amount']
    assert len(pinned)==1 and pinned[0]['value']==180
    if changed_source:
        from tests.support.source_units import external_source_write
        from tests.support.publication_inputs import read_original_frame
        identity = loop.context.workspace._publication_data_identity('orders')
        assert loop.context.workspace._receipt_identity_matches('orders', identity)
        external_source_write(loop, 'orders', pd.DataFrame({'amount':[999]}))
        assert read_original_frame(loop, 'orders')['amount'].tolist()==[999]
        assert not loop.context.workspace._receipt_identity_matches('orders', identity)
    tool = registry.get('list_files')
    monkeypatch.setattr(tool, 'description', tool.description + ' changed')
    before = deepcopy(loop.context.analysis_state.tool_receipts)
    events = list(loop._process_tool_calls(_response(loop, frame, [ToolCall('bad', 'list_files', {'pattern': '*.txt'})]), 1))
    assert loop.context.analysis_state.tool_receipts == before
    if changed_source:
        assert not loop.context.analysis_state.accepted_answers and any(e['type'] == 'error' for e in events)
    else:
        assert any(e['type'] == 'finalized' for e in events)
        answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
        assert '180' in answer['body'] and '999' not in answer['body']
        assert len(loop.context.analysis_state.accepted_answers) == 1
        saved, = [message for message in loop.messages if message.get('answer_id') == answer['answer_id']]
        assert saved['content'] == answer['body']
        assert read_answer(loop.session_id, saved['answer_ref']) == answer
        assert any(r['status'] != 'answered' for r in answer['requirement_outcomes'])
        assert answer['audit_status'] != 'reviewed'
