"""Current entry/host authority; scripted authors do not sign natural semantics."""
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
import json
from copy import deepcopy

import pytest

from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('loaded', [False, True])
def test_greeting_uses_one_isolated_answer_without_project_data_or_legacy_decision(
        engine, loaded):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import _NativeProductModel, public_request_original

    loop, _ = engine
    if not loaded:
        loop.context.workspace.remove('orders')
    before = deepcopy(loop.context.workspace.list_datasets())
    assert bool(before) == loaded
    calls = []

    class Greeting(_NativeProductModel):
        model_id = 'private/o01-greeting'
        max_tokens = 4096

        def chat(self, messages, system='', tools=None, **kwargs):
            marker = '</accepted_answer_contract>\n'
            if marker in system:
                _, original = public_request_original(json.loads(system.split(marker, 1)[1]), messages)
                calls.append(original)
                assert [m['content'] for m in messages if m['role'] == 'user'] == ['你好']
            return super().chat(messages, system, tools, **kwargs)

    author = Greeting('你好。请说明你的分析目标。', None, None, None, [], authorization_permissions='all')
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop,original='你好')
    result = loop.run_turn_structured('你好')
    assert calls == ['你好'] and result.content == '你好。请说明你的分析目标。'
    assert not author.authorization_requests
    review, = author.audit_requests
    assert not review['claims'] and not review['products']
    assert loop.context.workspace.list_datasets() == before
    assert not loop.context.analysis_state.tool_receipts
    assert 'analysis_plan' not in loop.context.analysis_state.to_dict()
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert answer['body'] == result.content
    assert answer['source_snapshot']['claims'] == [] and answer['source_snapshot']['data_identities'] == {}
    assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])


@pytest.mark.parametrize('question', ['你好，请计算orders的amount合计，保留方法边界。', 'Hello, please calculate the amount total in orders and retain the method boundary.'])
def test_greeting_cannot_swallow_actual_calculation_or_authorize_itself(engine, question):
    from tests.support.publication_runtime import AppClient
    from tests.test_execution_authorization import PermissionClient, install, accepted
    loop, _ = engine
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    main = AppClient(loop, 'describe_dataset', {'name': 'orders', 'sum_columns': ['amount']}, authorization_permissions='all')
    main.native.actions = [('start_analysis', {'datasets': ['orders']}), ('describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']})]
    main.native.batch_actions = True
    author = PermissionClient(request=question, permitted=('start_analysis', 'describe_dataset'), main=main)
    install(loop, author, 'direct')
    declare_review_original(loop, original=question)
    result = loop.run_turn_structured(question)
    answer = accepted(loop)
    assert result.content == answer['body'] and '180' in answer['body']
    values = [c['value'] for c in answer['source_snapshot']['claims'] if c['target'].get('metric') == 'amount' and c['target'].get('statistic') == 'sum']
    assert values == [180]
    assert len(author.authorizations) == len(main.native.audit_requests) == 1
    assert [r['tool_name'] for r in loop.context.analysis_state.tool_receipts] == ['start_analysis', 'describe_dataset']
    assert all((o['status'] == 'answered' for o in answer['requirement_outcomes']))
    root = next((r for r in loop.context.analysis_state.answer_requirements if r.get('request_root')))
    assert root['original_text'] == question
    assert not loop.context.analysis_state.pending_confirmations


@pytest.mark.parametrize('streaming', [False, True])
def test_cold_confirmed_scope_preserves_original_permission_and_review_boundary(
        engine, streaming, monkeypatch):
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    import data_agent.agent.loop as loop_module
    from data_agent.session.history import load_canonical_history
    from data_agent.web.agent_manager import AgentManager
    from tests.test_execution_authorization import (
        _confirmation_author, CHOICE_REQUEST, install, accepted)

    monkeypatch.setattr(loop_module, '_interaction_mode', 'web')
    loop, _ = engine
    author = _confirmation_author(loop)
    native = author.main.native
    native.actions.insert(1, ('start_analysis', {'datasets': ['orders']}))
    native.batch_actions = True
    native.coalesce_tools = {'start_analysis', 'describe_dataset'}
    question = CHOICE_REQUEST
    install(loop, author, 'direct')
    declare_review_original(loop,original=question)
    first = loop.run_turn_structured(question)
    assert isinstance(first, SuspendedForConfirmation)
    record = confirmation_runtime.confirmation_service(loop).get(loop.session_id, first.confirmation_id)
    assert record.spec_version == 'necessary_scope.v2' and record.options[0].value == 'rows'
    root = next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    assert not root.get('execution_authorization') and not author.authorizations
    original_owner = root['source_message_ref']
    manager = AgentManager(client_factory=lambda **kw: author, auxiliary_client_factory=lambda: author)
    cold = manager.get_or_create(loop.session_id)
    assert cold._last_jsonl_idx == len(cold.messages)
    assert len([m for m in cold.messages if m.get('request_id') == original_owner]) == 1
    if streaming:
        events = list(cold.resume_turn_streaming(record.confirmation_id, 'rows',
            expected_version=record.version, idempotency_key='o01_cold_resume'))
        assert not [e for e in events if e['type'] in {'error', 'suspended'}]
    else:
        assert cold.resume_turn(record.confirmation_id, 'rows', expected_version=record.version,
            idempotency_key='o01_cold_resume').content
    current = next(r for r in cold.context.analysis_state.answer_requirements if r.get('request_root'))
    assert current['original_text'] == question and current['source_message_ref'] == original_owner
    if author.authorizations:
        authorization, = author.authorizations
        assert authorization['binding']['request_id'] == original_owner
        assert {item['name'] for item in authorization['proposed_actions'].values()} <= native.coalesce_tools
    answer = accepted(cold)
    assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])
    assert any(c['value'] == 12 and c['target'].get('statistic') == 'rows'
               for c in answer['source_snapshot']['claims'])
    assert [r['tool_name'] for r in cold.context.analysis_state.tool_receipts] == ['start_analysis', 'describe_dataset']
    assert confirmation_runtime.confirmation_service(cold).get(cold.session_id, record.confirmation_id).response == 'rows'
    assert len(author.main.native.audit_requests) == 0
    assert answer['audit_status'] == 'not_applicable'
    saved = load_canonical_history(cold.session_id)
    owner = next(m for m in reversed(saved.messages) if m.get('answer_ref'))
    assert owner['content'] == answer['body']




from pathlib import Path
from types import SimpleNamespace

_ORIGINAL_SOURCES = json.loads((Path(__file__).parent / 'fixtures' /
    'o01-original-request-sources.json').read_text(encoding='utf-8'))['requests']


@pytest.mark.parametrize('original', _ORIGINAL_SOURCES, ids=[f'original-{i:03}' for i in range(len(_ORIGINAL_SOURCES))])
def test_original_classifier_inputs_survive_current_lossless_source_contract(original):
    """Positional encoding only. Current normal effects have separate witnesses.

    Old data-summary text is retained as historical context, not promoted to
    a dataset receipt, an execution permission, or a semantic completion.
    """
    from data_agent.agent.request_context import request_source_view, public_request_source, expand_request_source
    from data_agent.agent.publication.contracts import ContractError
    question = original['question']
    history = SimpleNamespace(messages=[{'role':'user', 'request_id':'original', 'content':question}], sha256='unit-history')
    source = request_source_view(SimpleNamespace(session_id='o01-sources'), history=history)
    assert source['text'] == question and source['request_id'] == 'original'
    assert len({r['ref'] for r in source['spans']}) == len(source['spans'])
    for row in source['spans']:
        assert row['text'] == question[row['start']:row['end']]
    public = public_request_source(source, history.messages)
    if question == '':
        with pytest.raises(ContractError) as error:
            expand_request_source(public, history.messages)
        assert error.value.code == 'request_source_view'
    else:
        decoded = expand_request_source(public, history.messages)
        assert next(r['text'] for r in decoded['spans'] if r['ref']==decoded['message_ref']) == question
        assert [(r['ref'],r['text']) for r in decoded['spans']] == [(r['ref'],r['text']) for r in source['spans']]
    assert 'original_context' in original and original['original_nodes']


@pytest.mark.parametrize('fault', ['offset', 'different_whole', 'missing_whole', 'old_shape',
                                  'message_index', 'message_role', 'message_bytes'])
def test_public_source_contract_rejects_positional_corruption(fault):
    from data_agent.agent.request_context import request_source_view, public_request_source, expand_request_source
    from data_agent.agent.publication.contracts import ContractError
    question = '你好；保留原问题，计算结果。'
    messages = [{'role':'user','request_id':'negative','content':question}]
    source = public_request_source(request_source_view(SimpleNamespace(session_id='o01-negative'),
        history=SimpleNamespace(messages=messages,sha256='unit-history')), messages)
    if fault == 'offset':
        source['spans'][0]['end'] = len(question)+1
    elif fault == 'different_whole':
        next(r for r in source['spans'] if r['ref']==source['message_ref'])['text'] = '缩小'
    elif fault == 'missing_whole':
        source['spans'] = [r for r in source['spans'] if r['ref']!=source['message_ref']]
    elif fault == 'message_index':
        source['text_in_history'] = True
    elif fault == 'message_role':
        messages[0]['role'] = 'assistant'
    elif fault == 'message_bytes':
        messages[0]['content'] += '请删掉原问。'
    else:
        for row in source['spans']:
            row['text'] = question[row.pop('start'):row.pop('end')]
    with pytest.raises(ContractError) as error:
        expand_request_source(source, messages)
    assert error.value.code == 'request_source_view'



def test_source_refs_reuse_one_full_sha_and_preserve_original_position_identity(monkeypatch):
    from data_agent.agent.request_context import request_source_view, public_request_source
    from data_agent.agent.publication import contracts
    from data_agent.agent.publication.contracts import encode
    original = ('A，保留中间条件；A，retain the exact original scope.\n' * 120) + '结束。'
    history = SimpleNamespace(messages=[{'role': 'user', 'request_id': 'request', 'content': original}], sha256='history')
    original_digest = contracts.digest
    counted = []
    def observe(value):
        if value == original:
            counted.append(value)
        return original_digest(value)
    monkeypatch.setattr(contracts, 'digest', observe)
    view = request_source_view(SimpleNamespace(session_id='source_identity'), history=history)
    public = public_request_source(view, history.messages)
    assert len(counted) == 1
    sha = original_digest(original)
    assert public['text_sha256'] == sha
    for row in view['spans']:
        expected = 'src_' + original_digest(encode([['source_identity', 'request', sha], row['start'], row['end']])).removeprefix('sha256:')[:24]
        assert row['ref'] == expected and row['text'] == original[row['start']:row['end']]
    duplicates = [row for row in view['spans'] if row['text'] == 'A，']
    assert len(duplicates) > 1 and len({row['ref'] for row in duplicates}) == len(duplicates)
