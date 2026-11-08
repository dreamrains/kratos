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
def test_cold_confirmed_scope_preserves_original_permission_and_review_boundary(
        engine, streaming, monkeypatch, no_retired_intent_decision):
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
    assert len(author.main.native.audit_requests) == 0
    assert answer['audit_status'] == 'not_applicable'
    saved = load_canonical_history(cold.session_id)
    owner = next(m for m in reversed(saved.messages) if m.get('answer_ref'))
    assert owner['content'] == answer['body']


@pytest.mark.parametrize('streaming', [False, True])
def test_cold_style_choice_preserves_open_original_review_and_forbids_execution(
        engine, streaming, monkeypatch, no_retired_intent_decision):
    from data_agent.agent.loop import SuspendedForConfirmation
    import data_agent.agent.loop as loop_module
    from data_agent.web.agent_manager import AgentManager
    from tests.test_execution_authorization import PermissionClient, STYLE_REQUEST, EXPLANATION, install, accepted
    monkeypatch.setattr(loop_module, '_interaction_mode', 'web')
    loop, _ = engine
    original_data = loop.context.workspace.get('orders').copy(deep=True)
    author = PermissionClient(request=STYLE_REQUEST, permitted=('ask_user_question',), ask=True)
    install(loop, author, 'direct')
    first = loop.run_turn_structured(STYLE_REQUEST)
    assert isinstance(first, SuspendedForConfirmation)
    record = loop._confirmation_runtime().get(loop.session_id, first.confirmation_id)
    assert record.spec_version != 'necessary_scope.v2'
    root = next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    permission = deepcopy(root['execution_authorization'])
    manager = AgentManager(client_factory=lambda **kw: author, auxiliary_client_factory=lambda: author)
    cold = manager.get_or_create(loop.session_id)
    selected = record.options[0].value
    if streaming:
        events = list(cold.resume_turn_streaming(record.confirmation_id, selected,
            expected_version=record.version, idempotency_key='o01_cold_style'))
        assert not [e for e in events if e['type'] in {'error', 'suspended'}]
    else:
        assert cold.resume_turn(record.confirmation_id, selected, expected_version=record.version,
            idempotency_key='o01_cold_style').content
    current = next(r for r in cold.context.analysis_state.answer_requirements if r.get('request_root'))
    assert current['execution_authorization'] == permission and current['original_text'] == STYLE_REQUEST
    assert not current.get('confirmed_necessary_scope')
    assert len(author.authorizations) == len(author.review.audit_requests) == 1
    answer = accepted(cold)
    assert answer['audit_status'] == 'reviewed' and EXPLANATION in answer['body']
    assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])
    assert not cold.context.analysis_state.tool_receipts
    assert not answer['source_snapshot']['claims'] and not answer['source_snapshot']['data_identities']
    assert cold.context.workspace.get('orders').equals(original_data)
    assert cold._confirmation_runtime().get(cold.session_id, record.confirmation_id).response == selected


from pathlib import Path
from types import SimpleNamespace

_ORIGINAL_SOURCES = json.loads((Path(__file__).parent / 'fixtures' /
    'o01-original-request-sources.json').read_text(encoding='utf-8'))['requests']


@pytest.mark.parametrize('original', _ORIGINAL_SOURCES, ids=[f'original-{i:03}' for i in range(len(_ORIGINAL_SOURCES))])
def test_original_classifier_inputs_survive_current_lossless_source_contract(original, no_retired_intent_decision):
    """Positional encoding only. Current normal effects have separate witnesses.

    Old data-summary text is retained as historical context, not promoted to
    a dataset receipt, an execution permission, or a semantic completion.
    """
    from data_agent.agent.publication.turns import request_source_view, public_request_source, expand_request_source
    from data_agent.agent.publication.contracts import ContractError
    question = original['question']
    history = SimpleNamespace(messages=[{'role':'user', 'request_id':'original', 'content':question}], sha256='unit-history')
    source = request_source_view(SimpleNamespace(session_id='o01-sources'), history=history)
    assert source['text'] == question and source['request_id'] == 'original'
    assert len({r['ref'] for r in source['spans']}) == len(source['spans'])
    for row in source['spans']:
        assert row['text'] == question[row['start']:row['end']]
    public = public_request_source(source)
    if question == '':
        with pytest.raises(ContractError) as error:
            expand_request_source(public)
        assert error.value.code == 'request_source_view'
    else:
        decoded = expand_request_source(public)
        assert next(r['text'] for r in decoded['spans'] if r['ref']==decoded['message_ref']) == question
        assert [(r['ref'],r['text']) for r in decoded['spans']] == [(r['ref'],r['text']) for r in source['spans']]
    assert 'original_context' in original and original['original_nodes']


@pytest.mark.parametrize('fault', ['offset', 'different_whole', 'missing_whole'])
def test_public_source_contract_rejects_positional_corruption(fault, no_retired_intent_decision):
    from data_agent.agent.publication.turns import request_source_view, public_request_source, expand_request_source
    from data_agent.agent.publication.contracts import ContractError
    question = '你好；保留原问题，计算结果。'
    source = public_request_source(request_source_view(SimpleNamespace(session_id='o01-negative'),
        history=SimpleNamespace(messages=[{'role':'user','request_id':'negative','content':question}],sha256='unit-history')))
    if fault == 'offset':
        source['spans'][0]['end'] = len(question)+1
    elif fault == 'different_whole':
        next(r for r in source['spans'] if r['ref']==source['message_ref'])['text'] = '缩小'
    else:
        source['spans'] = [r for r in source['spans'] if r['ref']!=source['message_ref']]
    with pytest.raises(ContractError) as error:
        expand_request_source(source)
    assert error.value.code == 'request_source_view'
