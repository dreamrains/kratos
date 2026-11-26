"""Existing C14 chooses original host budgets; no extra model or authority."""
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from copy import deepcopy
from dataclasses import asdict
import hashlib
import json

import pytest

from tests.test_shared_contract_normal_chains import engine
from tests.test_execution_authorization import (
    ANALYSIS, CONCEPT, CHOICE_REQUEST, PermissionClient, AppClient,
    _confirmation_author, accepted, install, run,
)
from tests.support.execution_authorization import is_authorization_request
from tests.support.publication_runtime import prepare_original_request

OMITTED = object()
REPORT = '请给我完整分析报告：只计算当前 orders 的实际记录数，保持原方法与来源。'


class BudgetAuthor(PermissionClient):
    def __init__(self, loop, *, profile=OMITTED, **kwargs):
        super().__init__(**kwargs)
        self.loop = loop
        self.profile = profile
        self.main_budgets = []

    def chat(self, messages, system='', tools=None, **kwargs):
        front = is_authorization_request(tools)
        if not front and '</accepted_answer_contract>\n' in str(system):
            state = self.loop.context.turn_state
            self.main_budgets.append((state, asdict(state.budget), state.tool_calls))
        response = super().chat(messages, system=system, tools=tools, **kwargs)
        if front and self.profile is not OMITTED:
            payload = response.tool_calls[0].arguments
            payload['budget_profile'] = self.profile
            response.tool_calls[0].raw_arguments = json.dumps(payload, ensure_ascii=False)
        return response


def _proposed_count():
    from data_agent.llm.client import ToolCall
    return [ToolCall('original_budget_action','describe_dataset',
        {'name':'orders','record_count':True,'sum_columns':[]})]


def authorize(loop, profile=OMITTED, *, text=ANALYSIS, route='direct'):
    from data_agent.agent.execution_authorization import authorize_once
    root = prepare_original_request(loop, text)
    state = loop.context.turn_state
    author = BudgetAuthor(loop, profile=profile, request=text, permitted='none')
    install(loop, author, route)
    authorize_once(loop, proposed=_proposed_count())
    return root, state, author


@pytest.mark.parametrize('route', ['direct', 'sdk'])
@pytest.mark.parametrize('profile,expected,fallback,text', [
    (OMITTED, 130, 8, ANALYSIS), ('interactive', 50, 3, CONCEPT),
    ('analysis', 130, 8, ANALYSIS), ('deep', 200, 15, REPORT),
])
def test_same_c14_typed_budget_binds_after_actual_proposal_without_granting_tools(engine, route, profile, expected, fallback, text):
    from data_agent.agent.execution_authorization import authorization_needed, require_tool_permission
    from data_agent.agent.publication.contracts import ContractError
    loop, cfg = engine
    root, state, author = authorize(loop, profile, text=text, route=route)
    started = state.started_at
    record = root['execution_authorization']
    assert loop.context.turn_state is state
    assert (state.budget.max_tool_calls, state.budget.max_fallback_calls) == (expected, fallback)
    assert state.budget.profile == ('analysis' if profile is OMITTED else profile)
    assert record['budget_selection']['origin'] == ('default' if profile is OMITTED else 'explicit')
    request_path = cfg.sessions_resolved / loop.session_id / record['request_ref']['path']
    response_path = cfg.sessions_resolved / loop.session_id / record['response_ref']['path']
    request_raw, response_raw = request_path.read_bytes(), response_path.read_bytes()
    request = json.loads(request_raw)
    actual = json.loads(response_raw)['tool_calls'][0]
    assert json.loads(actual['raw_arguments']) == actual['arguments']
    assert ('budget_profile' in actual['arguments']) is (profile is not OMITTED)
    assert request['input']['binding'] == record['binding']
    assert request['input']['current_request']['text'] == text
    assert request['input']['budget_policy']['host_restrictions'] == {}
    assert record['business_scope']['decision'] == 'deny' and record['business_scope']['operations'] == [] and not authorization_needed(loop)
    with pytest.raises(ContractError) as denied:
        require_tool_permission(loop, 'describe_dataset', {'name':'orders','record_count':True,'sum_columns':[]})
    assert denied.value.code == 'execution_not_authorized'
    events = list(loop._model_round(1, streaming=False))
    assert any(e['type'] == '_response' for e in events), events
    assert len(author.authorizations) == len(author.main_budgets) == 1
    assert author.main_budgets[0] == (state, asdict(state.budget), 0)
    assert state.started_at == started and state.tool_calls == state.fallback_calls == 0
    assert request_path.read_bytes() == request_raw and response_path.read_bytes() == response_raw


def test_explicit_deep_budget_reaches_real_native_producer_on_same_execution_object(engine, monkeypatch):
    from data_agent.tools.registry import registry
    loop, _ = engine
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    main = AppClient(loop, 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []}, authorization_permissions='all')
    author = BudgetAuthor(loop, profile='deep', request=REPORT, permitted=('start_analysis', 'describe_dataset'), main=main)
    install(loop, author, 'sdk')
    dispatched = []
    execute = registry.execute

    def observe(name, arguments):
        state = loop.context.turn_state
        dispatched.append((name, state, state.budget.profile, state.budget.max_tool_calls, state.tool_calls))
        return execute(name, arguments)
    monkeypatch.setattr(registry, 'execute', observe)
    body, events = run(loop, REPORT, True)
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    answer = accepted(loop)
    state = loop.context.turn_state
    assert [(n, p, cap, count) for n, _, p, cap, count in dispatched] == [('describe_dataset', 'deep', 200, 1)]
    assert all((s is state for _, s, _, _, _ in dispatched))
    assert len(author.authorizations) == len(main.native.audit_requests) == 1
    assert body == answer['body'] and any((c['value'] == 12 and c['target'].get('statistic') == 'rows' for c in answer['source_snapshot']['claims']))


@pytest.mark.parametrize('value', ['unbounded', 200, None, {'profile': 'deep'}])
def test_invalid_new_profile_is_typed_rejection_not_a_budget_or_tool_grant(engine, value):
    loop, cfg = engine
    root, state, author = authorize(loop, value)
    record = root['execution_authorization']
    assert record['status'] == 'rejected' and record['error_code'] == 'execution_authorization_contract'
    assert 'budget_selection' not in record and record['business_scope'] is None
    assert state.budget.profile == 'analysis' and state.budget.max_tool_calls == 130
    raw = json.loads((cfg.sessions_resolved / loop.session_id / record['response_ref']['path']).read_bytes())
    assert raw['tool_calls'][0]['arguments']['budget_profile'] == value
    assert len(author.authorizations) == 1 and not loop.context.analysis_state.tool_receipts


@pytest.mark.parametrize('host_profile,tool_limit,fallback_limit', [('analysis', 6, 2), ('interactive', 50, 3)])
def test_tighter_host_limits_are_original_input_not_model_numeric_allowance(engine, host_profile, tool_limit, fallback_limit):
    from data_agent.agent.execution_authorization import authorize_once, validate_execution_budget
    from data_agent.agent.execution_control import TurnExecutionState
    loop, _ = engine
    root = prepare_original_request(loop, REPORT)
    state = loop.context.turn_state
    state.budget.profile = host_profile
    state.budget.max_tool_calls = tool_limit
    state.budget.max_fallback_calls = fallback_limit
    state.budget.max_elapsed_seconds = 300
    state.budget.max_chart_calls = 4
    original = asdict(state.budget)
    started = state.started_at
    author = BudgetAuthor(loop, profile='deep', request=REPORT, permitted='none')
    install(loop, author, 'direct')
    authorize_once(loop, proposed=_proposed_count())
    assert loop.context.turn_state is state and state.started_at == started
    assert state.budget.profile == 'deep'
    assert (state.budget.max_tool_calls, state.budget.max_fallback_calls) == (tool_limit, fallback_limit)
    assert {k: v for k, v in asdict(state.budget).items() if k != 'profile'} == {k: v for k, v in original.items() if k != 'profile'}
    assert author.authorizations[0]['budget_policy']['host_restrictions'] == {
        'max_tool_calls': tool_limit, 'max_fallback_calls': fallback_limit}
    state.record_tool_call('describe_dataset', {'name': 'orders'})
    state.record_tool_error('describe_dataset', {'name': 'orders'}, {'code': 'controlled_owner_error'})
    checkpoint = state.checkpoint()
    restored = TurnExecutionState.from_checkpoint(checkpoint)
    validate_execution_budget(loop, state=restored)
    assert restored.tool_calls == 1 and restored.tool_errors == state.tool_errors
    assert restored.seen_calls == state.seen_calls and restored.budget == state.budget
    assert restored.elapsed_seconds >= checkpoint['elapsed_seconds']
    assert root['execution_authorization']['budget_selection']['max_tool_calls'] == tool_limit


def test_decided_response_can_apply_once_after_local_application_interruption_without_another_call(engine, monkeypatch):
    from data_agent.agent.execution_authorization import authorize_once, authorization_needed
    from data_agent.agent.execution_control import TurnExecutionState
    loop, _ = engine
    root = prepare_original_request(loop, REPORT)
    state = loop.context.turn_state
    started = state.started_at
    author = BudgetAuthor(loop, profile='deep', request=REPORT, permitted='none')
    install(loop, author, 'direct')
    set_attribute = TurnExecutionState.__setattr__
    observed = []
    def interrupt(actual, name, value):
        if actual is state and name == 'budget' and value.profile == 'deep':
            observed.append(root['execution_authorization']['status'])
            raise InterruptedError('Controlled post-durable pre-application interruption')
        return set_attribute(actual, name, value)
    with monkeypatch.context() as fault:
        fault.setattr(TurnExecutionState, '__setattr__', interrupt)
        with pytest.raises(InterruptedError):
            authorize_once(loop, proposed=_proposed_count())
    assert observed == ['decided'] and len(author.authorizations) == 1
    assert state.budget.profile == 'analysis' and state.tool_calls == 0
    assert not authorization_needed(loop)
    authorize_once(loop, proposed=_proposed_count())
    assert loop.context.turn_state is state and state.started_at == started
    assert state.budget.profile == 'deep' and state.budget.max_tool_calls == 200
    assert state.tool_calls == 0 and len(author.authorizations) == 1


@pytest.mark.parametrize('fault', ['projection', 'live_limit', 'live_profile'])
def test_budget_projection_and_post_authorization_state_drift_reject_at_real_owner(engine, fault):
    from data_agent.agent.execution_authorization import validate_execution_budget
    from data_agent.agent.publication.contracts import ContractError
    loop, _ = engine
    root, state, author = authorize(loop, 'deep', text=REPORT)
    if fault == 'projection':
        root['execution_authorization']['budget_selection']['profile'] = 'interactive'
        loop.context.analysis_state.save()
    elif fault == 'live_limit':
        state.budget.max_tool_calls = 201
    else:
        state.budget.profile = 'analysis'
    with pytest.raises(ContractError) as rejected:
        validate_execution_budget(loop)
    assert rejected.value.code == ('execution_authorization_original' if fault == 'projection' else 'execution_authorization_budget_state')
    assert len(author.authorizations) == 1 and not loop.context.analysis_state.tool_receipts


@pytest.mark.parametrize('cold', [False, True])
def test_actual_confirmation_checkpoint_keeps_selected_profile_counts_elapsed_and_once_front(engine, monkeypatch, cold):
    import data_agent.agent.loop as loop_module
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.web.agent_manager import AgentManager
    monkeypatch.setattr(loop_module, '_interaction_mode', 'web')
    loop, _ = engine
    original_author = _confirmation_author(loop)
    original_author.main.native.actions.insert(0, ('start_analysis', {'datasets': ['orders']}))
    # The queue now explicitly starts its business, just as the original
    # constructor detects when a preparatory start control is provided.
    author = BudgetAuthor(loop, profile='deep', request=CHOICE_REQUEST,
                          permitted=original_author.permitted, main=original_author.main)
    install(loop, author, 'direct')
    declare_review_original(loop,original=CHOICE_REQUEST)
    first = loop.run_turn_structured(CHOICE_REQUEST)
    assert isinstance(first, SuspendedForConfirmation)
    record = confirmation_runtime.confirmation_service(loop).get(loop.session_id, first.confirmation_id)
    checkpoint = deepcopy(record.continuation_context['execution'])
    before = loop.context.turn_state
    assert checkpoint['state']['budget']['profile'] == 'deep'
    assert checkpoint['state']['budget']['max_tool_calls'] == 200 and checkpoint['state']['tool_calls'] > 0
    original = deepcopy(next(r['execution_authorization'] for r in loop.context.analysis_state.answer_requirements if r.get('request_root')))
    if cold:
        manager = AgentManager(client_factory=lambda **_: author, auxiliary_client_factory=lambda: author)
        loop = manager.get_or_create(loop.session_id)
        author.loop = loop
    events = list(loop.resume_turn_streaming(record.confirmation_id, 'rows', expected_version=record.version,
                                             idempotency_key='budget_actual_resume'))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    current = loop.context.turn_state
    assert cold or current is before
    assert current.budget.profile == 'deep' and current.budget.max_tool_calls == 200
    assert current.tool_calls > checkpoint['state']['tool_calls']
    assert current._call_order[:len(checkpoint['state']['_call_order'])] == checkpoint['state']['_call_order']
    assert current.tool_errors == checkpoint['state']['tool_errors']
    assert current.elapsed_seconds >= checkpoint['elapsed_seconds']
    assert next(r['execution_authorization'] for r in loop.context.analysis_state.answer_requirements if r.get('request_root')) == original
    assert len(author.authorizations)==1
    assert len(author.main.native.audit_requests)==1
    assert accepted(loop)['requirement_outcomes'][0]['status'] == 'answered'


def test_cold_checkpoint_budget_drift_reaches_budget_guard_before_restoring_or_applying_choice(engine, monkeypatch):
    import data_agent.agent.loop as loop_module
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.execution_control import TurnExecutionState
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.web.agent_manager import AgentManager
    monkeypatch.setattr(loop_module, '_interaction_mode', 'web')
    loop, _ = engine
    base = _confirmation_author(loop)
    base.main.native.actions.insert(0,('start_analysis',{'datasets':['orders']}))
    author = BudgetAuthor(loop, profile='deep', request=CHOICE_REQUEST, permitted=base.permitted, main=base.main)
    install(loop, author, 'direct')
    declare_review_original(loop,original=CHOICE_REQUEST)
    first = loop.run_turn_structured(CHOICE_REQUEST)
    record = confirmation_runtime.confirmation_service(loop).get(loop.session_id, first.confirmation_id)
    raw_checkpoint = deepcopy(record.continuation_context['execution'])
    cold = AgentManager(client_factory=lambda **_: author, auxiliary_client_factory=lambda: author).get_or_create(loop.session_id)
    restore = TurnExecutionState.from_checkpoint
    observed = []
    def changed(cls, value):
        actual = restore(value)
        observed.append(deepcopy(value))
        actual.budget.max_tool_calls += 1
        return actual
    monkeypatch.setattr(TurnExecutionState, 'from_checkpoint', classmethod(changed))
    with use_agent_context(cold.context):
        suspension = confirmation_runtime.load_suspension(cold, record.confirmation_id)
        with pytest.raises(ContractError) as rejected:
            confirmation_runtime.resolve_confirmation(cold, suspension, 'rows', expected_version=record.version, idempotency_key='bad_budget_restore')
    assert rejected.value.code == 'execution_authorization_budget_state' and observed == [raw_checkpoint]
    assert cold.context.turn_state is None and len(author.authorizations) == 1
    assert confirmation_runtime.confirmation_service(cold).get(cold.session_id, record.confirmation_id).response is None


def test_direct_host_without_turn_budget_uses_exact_v1_and_old_checkpoint_not_new_choice(engine):
    from data_agent.agent.execution_authorization import authorize_once, authorization_needed, validate_execution_budget
    from data_agent.agent.execution_control import ToolExecutionBudget, TurnExecutionState
    from data_agent.agent.request_context import ensure_request_root
    from data_agent.session.history import save_session
    loop, cfg = engine
    assert loop.context.turn_state is None
    loop._reset_turn_tracking()
    loop.messages.append({'role': 'user', 'content': CONCEPT, 'request_id': 'original_host_component'})
    save_session(loop.messages, loop.session_id, extra_meta={'publication_schema': CURRENT_ANSWER_SCHEMA}, merge_protect=False)
    root = ensure_request_root(loop)
    author = BudgetAuthor(loop, request=CONCEPT, permitted='none')
    install(loop, author, 'sdk')
    authorize_once(loop, proposed=_proposed_count())
    record = root['execution_authorization']
    raw = (cfg.sessions_resolved / loop.session_id / record['request_ref']['path']).read_bytes()
    request = json.loads(raw)
    assert 'budget_policy' not in request['input'] and 'budget_selection' not in record
    assert 'budget_profile' not in request['tools'][0]['parameters']['properties']
    assert loop.context.turn_state is None and not authorization_needed(loop)
    original = TurnExecutionState(ToolExecutionBudget(profile='deep'))
    original.record_tool_call('describe_dataset', {'name': 'orders'})
    checkpoint = original.checkpoint()
    restored = TurnExecutionState.from_checkpoint(checkpoint)
    validate_execution_budget(loop, state=restored)
    assert restored.tool_calls == 1 and restored.budget.profile == 'deep' and restored.budget.max_tool_calls == 200
    assert len(author.authorizations) == 1 and hashlib.sha256(raw).hexdigest() == record['request_ref']['sha256'].removeprefix('sha256:')
    # A real main call cannot turn the budget-free host component into an
    # unlimited normal task, or start another front call.
    events = list(loop._model_round(1, streaming=False))
    assert [e['code'] for e in events if e['type'] == '_round_failure'] == ['execution_authorization_budget_state']
    assert not [e for e in events if e['type'] in {'llm_call_start', '_response'}]
    assert not author.main_views and len(author.authorizations) == 1


def test_normal_model_entry_with_lost_budget_stops_before_front_or_main(engine):
    loop, _ = engine
    prepare_original_request(loop, ANALYSIS)
    author = BudgetAuthor(loop, profile='deep', request=ANALYSIS, permitted='all')
    install(loop, author, 'direct')
    loop.context.turn_state = None
    events = list(loop._model_round(1, streaming=False))
    assert [e['code'] for e in events if e['type'] == '_round_failure'] == ['execution_authorization_budget_state']
    assert not author.authorizations and not author.main_views


def test_legacy_v1_unsolicited_profile_stays_an_unknown_field_rejection(engine):
    from data_agent.agent.execution_authorization import authorize_once, authorization_needed
    from data_agent.agent.execution_control import ToolExecutionBudget, TurnExecutionState
    from data_agent.agent.request_context import ensure_request_root
    from data_agent.session.history import save_session
    loop, cfg = engine
    loop._reset_turn_tracking()
    loop.messages.append({'role': 'user', 'content': CONCEPT, 'request_id': 'legacy_host_with_own_budget'})
    save_session(loop.messages, loop.session_id, extra_meta={'publication_schema': CURRENT_ANSWER_SCHEMA}, merge_protect=False)
    root = ensure_request_root(loop)
    state = TurnExecutionState(ToolExecutionBudget(profile='interactive'))
    loop.context.turn_state = state  # Existing direct-host owner, not a fresh native selection.
    author = BudgetAuthor(loop, profile='deep', request=CONCEPT, permitted='none')
    install(loop, author, 'sdk')
    authorize_once(loop, proposed=_proposed_count())
    record = root['execution_authorization']
    assert 'budget_policy' not in author.authorizations[0]
    assert record['status'] == 'rejected' and record['error_code'] == 'execution_authorization_contract'
    assert record['business_scope'] is None and 'budget_selection' not in record
    assert state.budget.profile == 'interactive' and state.budget.max_tool_calls == 50
    assert loop.context.turn_state is state and not authorization_needed(loop)
    response = json.loads((cfg.sessions_resolved / loop.session_id / record['response_ref']['path']).read_bytes())
    assert response['tool_calls'][0]['arguments']['budget_profile'] == 'deep'
    assert len(author.authorizations) == 1


def test_foreign_fresh_initialization_marker_cannot_be_reinterpreted_as_component_compatibility(engine):
    from data_agent.agent.execution_authorization import authorize_once
    from data_agent.agent.publication.contracts import ContractError
    loop, _ = engine
    prepare_original_request(loop, REPORT)
    loop.context.turn_state._budget_policy_origin = (loop.session_id, 'other_request')
    author = BudgetAuthor(loop, profile='deep', request=REPORT, permitted='none')
    install(loop, author, 'direct')
    with pytest.raises(ContractError) as rejected:
        authorize_once(loop, proposed=_proposed_count())
    assert rejected.value.code == 'execution_authorization_budget_state' and not author.authorizations


@pytest.mark.parametrize('fault', ['limit', 'count', 'elapsed'])
def test_front_inflight_budget_or_consumption_change_cannot_acquire_late_profile(engine, fault):
    from data_agent.agent.execution_authorization import authorize_once
    from data_agent.agent.publication.contracts import ContractError
    loop, _ = engine
    root = prepare_original_request(loop, REPORT)
    state = loop.context.turn_state
    author = BudgetAuthor(loop, profile='deep', request=REPORT, permitted='none')
    def changed():
        if fault == 'limit':
            state.budget.max_tool_calls = 201
        elif fault == 'count':
            state.record_tool_call('describe_dataset', {'name': 'orders'})
        else:
            state.started_at += 1
    author.after_authorization = changed
    install(loop, author, 'sdk')
    with pytest.raises(ContractError) as rejected:
        authorize_once(loop, proposed=_proposed_count())
    assert rejected.value.code == 'stale_execution_authorization'
    assert root['execution_authorization']['status'] == 'unavailable'
    assert root['execution_authorization']['business_scope'] is None and 'budget_selection' not in root['execution_authorization']
    assert len(author.authorizations) == 1 and not author.main_views
