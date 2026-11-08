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
