"""Current entry/host authority; scripted authors do not sign natural semantics."""
import json
from copy import deepcopy

import pytest

from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('loaded', [False, True])
def test_greeting_uses_one_isolated_answer_without_project_data_or_legacy_decision(
        engine, loaded, no_retired_intent_decision):
    from data_agent.llm.client import Response
    from data_agent.agent.publication.runtime import read_answer

    loop, _ = engine
    if not loaded:
        loop.context.workspace.remove('orders')
    before = deepcopy(loop.context.workspace.list_datasets())
    assert bool(before) == loaded
    calls = []

    class Greeting:
        model_id = 'private/o01-greeting'
        max_tokens = 4096

        def for_purpose(self, **kwargs):
            return self

        def chat_once(self, messages, system='', response_format=None, **kwargs):
            calls.append((messages, system, response_format))
            assert messages == [{'role': 'user', 'content': '你好'}]
            assert response_format == {'type': 'json_object'}
            return Response(text=json.dumps({'answer': '你好。请说明你的分析目标。',
                                             'needs_analysis': False}, ensure_ascii=False))

        def chat(self, *args, **kwargs):
            raise AssertionError('A verified greeting needs no controlled fallback or review.')

    loop.client = loop.auxiliary_llm_client = Greeting()
    result = loop.run_turn_structured('你好')
    assert len(calls) == 1 and result.content == '你好。请说明你的分析目标。'
    assert loop.context.workspace.list_datasets() == before
    assert not loop.context.analysis_state.tool_receipts
    assert not loop.context.analysis_state.analysis_plan
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert answer['body'] == result.content
    assert answer['source_snapshot']['claims'] == [] and answer['source_snapshot']['data_identities'] == {}
    assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])


@pytest.mark.parametrize('question', [
    '你好，请计算orders的amount合计，保留方法边界。',
    'Hello, please calculate the amount total in orders and retain the method boundary.',
])
def test_greeting_cannot_swallow_actual_calculation_or_authorize_itself(
        engine, question, no_retired_intent_decision):
    from tests.support.publication_runtime import AppClient
    from tests.test_execution_authorization import PermissionClient, install, accepted

    loop, _ = engine
    main = AppClient(loop, 'describe_dataset', {'name': 'orders', 'sum_columns': ['amount']})
    author = PermissionClient(request=question,
                              permitted=('start_analysis', 'describe_dataset'), main=main)
    install(loop, author, 'direct')
    result = loop.run_turn_structured(question)
    answer = accepted(loop)
    assert result.content == answer['body'] and '180' in answer['body']
    values = [c['value'] for c in answer['source_snapshot']['claims']
              if c['target'].get('metric') == 'amount' and c['target'].get('statistic') == 'sum']
    assert values == [180]
    assert len(author.authorizations) == len(main.native.audit_requests) == 1
    assert [r['tool_name'] for r in loop.context.analysis_state.tool_receipts] == [
        'start_analysis', 'describe_dataset']
    assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])
    root = next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    assert root['original_text'] == question
    assert not loop.context.analysis_state.pending_confirmations


@pytest.mark.parametrize('streaming', [False, True])
@pytest.mark.parametrize('open_explanation', [False, True])
def test_cold_confirmed_scope_preserves_original_permission_and_review_boundary(
        engine, streaming, open_explanation, monkeypatch, no_retired_intent_decision):
    from data_agent.agent.loop import SuspendedForConfirmation
    import data_agent.agent.loop as loop_module
    from data_agent.session.history import load_canonical_history
    from data_agent.web.agent_manager import AgentManager
    from tests.test_execution_authorization import (
        _confirmation_author, CHOICE_REQUEST, install, accepted)

    monkeypatch.setattr(loop_module, '_interaction_mode', 'web')
    loop, _ = engine
    author = _confirmation_author(loop)
    question = CHOICE_REQUEST
    if open_explanation:
        question = '请先让我选择 orders 的全部记录数或 amount 合计，计算所选结果并解释结果的适用范围。'
        author.request = question
        author.main.native.content = '该记录数描述当前来源的观测范围，不代表因果关系或未来变化。'
        # The selection only resolves the metric; it does not limit away the
        # original explanation. This is an explicit author, not a text parser.
        for choice in author.main.native.necessary_scope_proposal['choices']:
            choice['explicit_limit_refs'] = []
    install(loop, author, 'direct')
    first = loop.run_turn_structured(question)
    assert isinstance(first, SuspendedForConfirmation)
    record = loop._confirmation_runtime().get(loop.session_id, first.confirmation_id)
    assert record.spec_version == 'necessary_scope.v2' and record.options[0].value == 'rows'
    root = next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    original = deepcopy(root['execution_authorization'])
    manager = AgentManager(client_factory=lambda **kw: author, auxiliary_client_factory=lambda: author)
    cold = manager.get_or_create(loop.session_id)
    assert cold._last_jsonl_idx == len(cold.messages)
    assert len([m for m in cold.messages if m.get('request_id') == original['binding']['request_id']]) == 1
    if streaming:
        events = list(cold.resume_turn_streaming(record.confirmation_id, 'rows',
            expected_version=record.version, idempotency_key='o01_cold_resume'))
        assert not [e for e in events if e['type'] in {'error', 'suspended'}]
    else:
        assert cold.resume_turn(record.confirmation_id, 'rows', expected_version=record.version,
            idempotency_key='o01_cold_resume').content
    current = next(r for r in cold.context.analysis_state.answer_requirements if r.get('request_root'))
    assert current['original_text'] == question and current['execution_authorization'] == original
    assert len(author.authorizations) == 1
    answer = accepted(cold)
    assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])
    assert any(c['value'] == 12 and c['target'].get('statistic') == 'rows'
               for c in answer['source_snapshot']['claims'])
    assert [r['tool_name'] for r in cold.context.analysis_state.tool_receipts] == ['start_analysis', 'describe_dataset']
    assert cold._confirmation_runtime().get(cold.session_id, record.confirmation_id).response == 'rows'
    assert len(author.main.native.audit_requests) == int(open_explanation)
    assert answer['audit_status'] == ('reviewed' if open_explanation else 'not_applicable')
    if open_explanation:
        assert author.main.native.content in answer['body']
    saved = load_canonical_history(cold.session_id)
    owner = next(m for m in reversed(saved.messages) if m.get('answer_ref'))
    assert owner['content'] == answer['body']
