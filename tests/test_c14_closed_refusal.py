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
                                  'origin', 'requires', 'response_sha', 'source', 'history', 'rules', 'permission_owner', 'scope_guard', 'frame_guard', 'inspector'])
def test_nonpermission_requires_intact_contract_originals_frame_and_real_owners(engine, monkeypatch, fault):
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.turns import RequestFrame
    from data_agent.session.history import push_messages
    import pandas as pd
    loop, cfg = engine
    physical = []
    author = PermissionClient(bad=('describe_dataset', {'name': 'orders'}))
    actual = author.chat
    changed = []
    def chat(messages, system='', tools=None, **kwargs):
        response = actual(messages, system=system, tools=tools, **kwargs)
        if response.tool_calls and response.tool_calls[0].name == 'describe_dataset' and not changed:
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
            elif fault == 'requires':
                monkeypatch.setattr(tool, 'requires', ['different_prerequisite'])
            elif fault == 'response_sha':
                root = next(r for r in loop.context.analysis_state.answer_requirements if r.get('execution_authorization'))
                p = cfg.sessions_resolved / loop.session_id / root['execution_authorization']['response_ref']['path']
                p.write_bytes(p.read_bytes() + b' ')
            elif fault == 'source':
                loop.context.workspace.add('orders', pd.DataFrame({'amount': [999]}))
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


def _kernel(loop, monkeypatch, tools, permitted):
    from tests.support import execution_authorization as support
    from tests.support.publication_runtime import kernel_request_frame
    original = support.FixedAuthorizationClient
    monkeypatch.setattr(support, 'FixedAuthorizationClient', lambda **kw: original(permitted=permitted))
    return kernel_request_frame(loop, tools, '执行明确获准的文件操作；禁止当前数据计算。')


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
    frame = _kernel(loop, monkeypatch, ['describe_dataset', 'list_files'], ('describe_dataset', 'list_files'))
    tool = registry.get('describe_dataset')
    monkeypatch.setattr(tool, 'description', tool.description + ' changed')
    calls = [ToolCall('files', 'list_files', {'pattern': '*.txt'})]
    calls.insert(position, ToolCall('changed', 'describe_dataset', {'name': 'orders'}))
    physical = []
    monkeypatch.setattr(registry, 'execute', lambda *a: physical.append(a))
    events = list(loop._process_tool_calls(_response(loop, frame, calls), 1))
    assert not physical and not loop.context.analysis_state.tool_receipts
    assert any(e.get('code') == 'tool_contract_changed' for e in events)
    results = [m for m in loop.messages if m.get('role') == 'tool' and m.get('tool_call_id') in {'files', 'changed'}]
    assert len(results) == 2 and len({m['tool_call_id'] for m in results}) == 2
    assert 'Not dispatched' in next(m['content'] for m in results if m['tool_call_id'] == 'files')


def test_local_refusal_keeps_independent_call_and_blocks_declared_dependency(engine, monkeypatch):
    from data_agent.tools.registry import registry, ToolDefinition
    from data_agent.llm.client import ToolCall
    loop, cfg = engine
    invoked = []
    child = ToolDefinition('c14_child', 'Explicit dependency witness', lambda: invoked.append('child'),
        {'type': 'object', 'properties': {}}, requires=['describe_dataset'])
    monkeypatch.setitem(registry._tools, 'c14_child', child)
    cfg.project_resolved.mkdir(parents=True, exist_ok=True)
    (cfg.project_resolved / 'right.txt').write_text('independent', encoding='utf-8')
    frame = _kernel(loop, monkeypatch, ['list_files', 'c14_child'], ('list_files', 'c14_child'))
    calls = [ToolCall('denied', 'describe_dataset', {'name': 'orders'}),
             ToolCall('dependent', 'c14_child', {}), ToolCall('independent', 'list_files', {'pattern': '*.txt'})]
    events = list(loop._process_tool_calls(_response(loop, frame, calls), 1))
    assert not invoked and not any(e['type'] == 'error' for e in events)
    assert [r['tool_name'] for r in loop.context.analysis_state.tool_receipts] == ['list_files']
    child_message = next(m for m in loop.messages if m.get('tool_call_id') == 'dependent')
    assert child_message['tool_issue']['code'] == 'tool_dependency_unavailable'
    assert child_message['tool_issue']['phase'] == 'dependency'
    assert loop.context.turn_state.tool_calls == 1


def test_repeated_closed_refusals_keep_the_original_error_limit_without_physical_calls(engine, monkeypatch):
    from data_agent.llm.client import ToolCall
    loop, _ = engine
    frame = _kernel(loop, monkeypatch, [], ())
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
    if changed_source:
        loop.context.workspace.add('orders', pd.DataFrame({'amount': [999]}))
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
        assert any(r['status'] != 'answered' for r in answer['requirement_outcomes'])
        assert answer['audit_status'] != 'reviewed'
