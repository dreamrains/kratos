"""Replay incompatible live proposals at the production consumer boundaries."""
from data_agent.agent.confirmation import runtime as confirmation_runtime
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import kernel_request_frame, native_operation_request, native_method_result


ORIGINALS = Path('artifacts/n2-request-delivery-20261105-r1/real-originals.zip')
ORIGINALS_SHA256 = '6062e5862103ac4f83b16e8b0899a9db1a63320313912dd4e143bb389d9e6cbd'


def original_member(name):
    if not ORIGINALS.is_file():
        pytest.skip('原件不足：'+str(ORIGINALS)+'；未回放、未验证原提议。')
    assert hashlib.sha256(ORIGINALS.read_bytes()).hexdigest() == ORIGINALS_SHA256
    with ZipFile(ORIGINALS) as archive:
        return archive.read(name)


def original_call(session_id, tool, *, scope=False):
    messages = json.loads(original_member(f'sessions/{session_id}/conversation.json'))
    calls = [json.loads(call['function']['arguments']) for message in messages
             for call in message.get('tool_calls', []) if call['function']['name'] == tool]
    if scope:
        calls = [call for call in calls if call.get('necessary_scope')]
    result, = calls
    return result


def test_original_python_bad_parameter_is_rejected_by_actual_sdk_schema(engine, monkeypatch):
    import pandas as pd
    from data_agent.tools import sandbox  # Register the actual Python tool.
    from data_agent.tools.registry import registry
    from tests.support.publication_inputs import persist_original_data

    loop, _ = engine
    persist_original_data(loop, 'M02-retention', pd.read_csv(io.BytesIO(original_member('fixtures/M02-retention.csv'))))
    messages = json.loads(original_member('sessions/ea9a8e1369e5/conversation.json'))
    question = next(m['content'] for m in messages if m['role'] == 'user')
    native_operation_request(loop, question, ['run_python'])
    executions = []
    def forbid_child(*args, **kwargs):
        executions.append(True)
        raise AssertionError('The original invalid business parameter cannot start a child')
    monkeypatch.setattr(sandbox, '_execute_isolated', forbid_child)
    arguments = original_call('ea9a8e1369e5', 'run_python')
    original_arguments = deepcopy(arguments)
    tool = registry.get(sandbox.run_python.__name__)
    assert tool.argument_errors(arguments)[0]['path'] == ['business_parameters', 'business_params_declared']
    result = native_method_result(loop, 'run_python', arguments)
    assert result.data['code'] == 'invalid_tool_arguments'
    assert result.data['recoverability'] == 'correct_proposal'
    assert result.data['fault_scope'] == 'call'
    assert not executions and not loop.context.analysis_state.tool_receipts
    assert arguments == original_arguments
    assert not tool.argument_errors(dict(arguments, business_parameters={'x_start': 1, 'x_end': 7}))
    assert not tool.argument_errors(dict(arguments, business_parameters=None))


def test_explicit_comparison_survives_scope_proposal_about_unobserved_action(engine):
    import pandas as pd
    from data_agent.agent.confirmation.runtime import build_necessary_scope_candidate
    from data_agent.agent.publication.contracts import ContractError

    loop, _ = engine
    captured = json.loads(original_member('provider-requests/0011-request.json'))
    view = json.loads(captured['messages'][0]['content'].split('</accepted_answer_contract>\n', 1)[1])
    # The sealed original is a read-only v1 view; only the new kernel frame
    # below executes the current public protocol.
    prompt = view['answer_request']['text']
    # Bind the original question to this occurrence. Its captured source refs
    # are remapped by exact source text, never by choice label or position.
    from tests.support.publication_inputs import load_original_input
    receipt,loaded=load_original_input(loop,'tests/fixtures/s5rf02-m01/M01-action.csv','M01-action')
    assert receipt and loaded['status']=='loaded',loaded
    native_operation_request(loop, prompt, ['ask_user_question'])
    frame = kernel_request_frame(loop, ['ask_user_question'])
    old = {row['ref']: row['text'] for row in view['request_source']['spans']}
    current_spans = json.loads(frame.request_source_json)['spans']
    def current_ref(quote):
        matches = [row for row in current_spans if row['text'] == quote]
        assert len(matches) == 1, 'An archived source quote must identify one actual current span'
        row, = matches
        assert prompt[row['start']:row['end']] == quote
        return row['ref']
    proposal = json.loads(original_call('456479081bf5', 'ask_user_question', scope=True)['necessary_scope'])
    for choice in proposal['choices']:
        choice['explicit_limit_refs'] = [current_ref(old[ref]) for ref in choice['explicit_limit_refs']]
        for result in choice['results']:
            result['source_ref'] = current_ref(old[result['source_ref']])
    state = loop.context.analysis_state
    before = deepcopy(state.answer_requirements)
    with pytest.raises(ContractError) as rejected:
        build_necessary_scope_candidate(loop, frame, proposal, turn_id='scope_replay')
    assert rejected.value.code == 'necessary_scope_explicit_windows'
    assert rejected.value.recoverability == 'correct_proposal'
    assert state.answer_requirements == before
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()

    # A real unresolved choice can still use the original card if the explicit
    # independent comparison survives in both options.
    for choice in proposal['choices']:
        choice['results'].append({'source_ref': current_ref(prompt), 'meaning': '保留原两个七日窗口的金额比较。',
            'scope': {'datasets': ['M01-action'], 'metrics': ['amount'], 'quantity': 'sum',
                      'parameters': {'period_a': '2026-09-07~2026-09-13', 'period_b': '2026-09-14~2026-09-20'}}})
    candidate = build_necessary_scope_candidate(loop, frame, proposal, turn_id='scope_replay')
    assert candidate.source == 'host_necessary_scope.v1'
    assert len(candidate.resolution_params['necessary_scope']['choices']) == 2
    assert state.answer_requirements == before
