"""Durable record-only control restoration; native C14 remains strict.

The native-budget suite and all four control families remain required.
These current record-only cards grant no state or data action permission.
"""
from copy import deepcopy
from dataclasses import asdict
from types import MappingProxyType

import pytest

from tests.test_confirmation_runtime import _s3_bound_question_fixture
from tests.test_trusted_publication_semantics import engine


class NoModel:
    def chat(self, *args, **kwargs):
        raise AssertionError('No C14/main/audit call belongs to control restoration')


def _cold(loop):
    from data_agent.web.agent_manager import AgentManager
    return AgentManager(client_factory=lambda **_: NoModel(),
                        auxiliary_client_factory=lambda: NoModel()).get_or_create(loop.session_id)


def _question(loop, *, empty=False, state_action=False):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.confirmation.models import SuspendedForConfirmation, UserConfirmationRequired
    if empty:
        # A genuine host component with no captured requirements, not a fake record.
        loop.context.turn_requirement_ids = []
        loop.context.analysis_state.answer_requirements = []
        loop.context.analysis_state.save()
    loop.client = loop.auxiliary_llm_client = NoModel()
    with use_agent_context(loop.context):
        result = loop._suspend_for_confirmation_request(UserConfirmationRequired(
            question='当前orders的计算窗口是什么？',
            options=[{'label': '10月1日至7日', 'value': 'window7'}],
            confirmation_type='time_window',
            state_updates='{"stage":"plan"}' if state_action else ''),
            turn_id=loop._publication_turn_id)
    assert isinstance(result, SuspendedForConfirmation)
    loop._auto_save()  # Actual original persistence owner; no calculation/model call.
    service = loop._confirmation_runtime()
    record = service.get(loop.session_id, result.confirmation_id)
    assert isinstance(record.continuation_context, MappingProxyType)
    assert isinstance(record.resolution_params, MappingProxyType)
    store = service._store(loop.session_id)
    assert store.read_only().records[record.confirmation_id] == record
    assert record.continuation_context['execution']['schema'] == 'turn_execution_checkpoint.v1'
    return result, record, store


def _append_fault(store, record, label, mutate):
    """Deliberate hostile durable input; never a positive host provenance oracle."""
    from data_agent.agent.confirmation.models import ConfirmationEvent, ConfirmationRecord
    payload = record.to_dict()
    payload.update(confirmation_id=record.confirmation_id + '_' + label,
                   suspension_id=record.suspension_id + '_' + label, version=1)
    mutate(payload)
    hostile = ConfirmationRecord.from_dict(payload)
    store.append(ConfirmationEvent(
        event_id='fault_' + hostile.confirmation_id,
        confirmation_id=hostile.confirmation_id, session_id=hostile.session_id,
        event_type='qualification_hostile_capture', version=1,
        occurred_at=hostile.updated_at, record=hostile))
    actual = store.read_only().records[hostile.confirmation_id]
    assert isinstance(actual.continuation_context, MappingProxyType)
    return actual


def _state_fields(state):
    value = asdict(state)
    value.pop('started_at')
    value['successful_calls'] = sorted(value['successful_calls'])
    return value


@pytest.mark.parametrize('cold', [False, True])
def test_real_store_rootless_control_restores_original_budget_without_c14(tmp_path, monkeypatch, cold):
    import data_agent.agent.loop as module
    from data_agent.agent.execution_control import TurnExecutionState
    from data_agent.agent.confirmation.models import ConfirmationStatus
    loop, _ = _s3_bound_question_fixture(tmp_path, monkeypatch, session_id='rootless_budget')
    susp, record, store = _question(loop)
    checkpoint = deepcopy(record.continuation_context['execution'])
    before = loop.context.turn_state
    started = before.started_at
    # This original component consumed no counted tool: do not inject a counter.
    assert checkpoint['state']['tool_calls'] == 0
    assert record.resolution_params['host_binding']['status'] == 'host_bound'
    restores, validations = [], []
    original_restore = TurnExecutionState.from_checkpoint
    def restore(cls, value):
        actual = original_restore(value)
        restores.append((deepcopy(value), actual))
        return actual
    monkeypatch.setattr(TurnExecutionState, 'from_checkpoint', classmethod(restore))
    original_validate = module._validate_execution_budget
    def validate(*args, **kwargs):
        validations.append((args, kwargs))
        return original_validate(*args, **kwargs)
    monkeypatch.setattr(module, '_validate_execution_budget', validate)
    if cold:
        loop = _cold(loop)
        assert loop.context.turn_state is None
    loop._resolve_runtime_confirmation(susp, 'window7', expected_version=record.version,
                                       idempotency_key='rootless_original_once')
    current = loop.context.turn_state
    assert validations == []  # Only these two new canonical selection lookups are bypassed.
    if cold:
        assert len(restores) == 1 and restores[0][0] == checkpoint
        assert current is restores[0][1]
    else:
        assert restores == [] and current is before and current.started_at == started
    assert _state_fields(current) == checkpoint['state']
    assert current.elapsed_seconds >= checkpoint['elapsed_seconds']
    assert not hasattr(current, '_budget_policy_origin')
    resolved = store.read_only().records[record.confirmation_id]
    assert resolved.status == ConfirmationStatus.RESOLVED and resolved.response == 'window7'
    assert resolved.continuation_context['execution'] == checkpoint
    raw = store.events_path.read_bytes()
    loop._resolve_runtime_confirmation(susp, 'window7', expected_version=record.version,
                                       idempotency_key='rootless_original_once')
    assert store.events_path.read_bytes() == raw
    assert _state_fields(loop.context.turn_state) == checkpoint['state']


@pytest.mark.parametrize('state_action', [False, True])
def test_real_empty_capture_is_record_only_not_an_unbound_state_action(tmp_path, monkeypatch, state_action):
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.confirmation.models import ConfirmationStatus
    loop, _ = _s3_bound_question_fixture(tmp_path, monkeypatch, session_id='empty_control')
    susp, record, store = _question(loop, empty=True, state_action=state_action)
    assert record.continuation_context['requirement_ids'] == []
    assert record.resolution_params['host_binding'] == {
        'status': 'request_only', 'session_id': loop.session_id,
        'request_id': record.continuation_context['turn_id']}
    before_stage = loop.context.analysis_state.stage
    loop = _cold(loop)
    raw = store.events_path.read_bytes()
    if state_action:
        with pytest.raises(ContractError) as caught:
            loop._resolve_runtime_confirmation(susp, 'window7', expected_version=record.version,
                                               idempotency_key='empty_state_rejected')
        assert caught.value.code == 'execution_authorization_origin'
        assert loop.context.turn_state is None
        assert store.events_path.read_bytes() == raw
    else:
        loop._resolve_runtime_confirmation(susp, 'window7', expected_version=record.version,
                                           idempotency_key='empty_record_once')
        assert store.read_only().records[record.confirmation_id].status == ConfirmationStatus.RESOLVED
        assert _state_fields(loop.context.turn_state) == record.continuation_context['execution']['state']
    assert loop.context.analysis_state.stage == before_stage


def test_actual_control_capture_missing_requirement_foreign_binding_and_live_origins_stay_strict(tmp_path, monkeypatch):
    from data_agent.agent.publication.contracts import ContractError
    loop, _ = _s3_bound_question_fixture(tmp_path, monkeypatch, session_id='control_provenance')
    susp, record, store = _question(loop)
    original_requirements = deepcopy(loop.context.analysis_state.answer_requirements)
    for fault in ('missing_captured_requirement', 'foreign_binding', 'foreign_live_origin', 'pending_live_origin'):
        loop.context.analysis_state.answer_requirements = deepcopy(original_requirements)
        if fault == 'missing_captured_requirement':
            captured = record.continuation_context['requirement_ids']
            loop.context.analysis_state.answer_requirements = [r for r in original_requirements if r['id'] not in captured]
        loop.context.analysis_state.save()
        active = _cold(loop)
        target = record
        if fault == 'foreign_binding':
            def foreign(payload):
                payload['resolution_params']['host_binding']['session_id'] = 'another_session'
            target = _append_fault(store, record, fault, foreign)
        if fault in ('foreign_live_origin', 'pending_live_origin'):
            # Host fault on a genuine live state: this is deliberately NOT a positive grant.
            from data_agent.agent.execution_control import TurnExecutionState
            active.context.turn_state = TurnExecutionState.from_checkpoint(record.continuation_context['execution'])
            setattr(active.context.turn_state,
                    '_budget_policy_origin' if fault == 'foreign_live_origin' else '_authorization_pending_binding',
                    {'request_id': 'another_request'})
        before = active.context.turn_state
        raw = store.events_path.read_bytes()
        pending = active._load_confirmation_for_resume(target.confirmation_id)
        assert pending is not None
        with pytest.raises(ContractError) as caught:
            active._resolve_runtime_confirmation(pending, 'window7', expected_version=target.version,
                                                 idempotency_key=fault)
        assert caught.value.code == 'execution_authorization_origin'
        assert active.context.turn_state is before
        assert store.events_path.read_bytes() == raw


@pytest.mark.parametrize('bad_state', [None, []])
def test_real_store_corrupt_control_checkpoint_reaches_original_typed_restore_error(tmp_path, monkeypatch, bad_state):
    loop, _ = _s3_bound_question_fixture(tmp_path, monkeypatch, session_id='control_corrupt')
    _, record, store = _question(loop)
    def corrupt(payload):
        payload['continuation_context']['execution']['state'] = bad_state
    target = _append_fault(store, record, 'bad_state', corrupt)
    active = _cold(loop)
    raw = store.events_path.read_bytes()
    pending = active._load_confirmation_for_resume(target.confirmation_id)
    assert pending is not None
    with pytest.raises(ValueError, match='^invalid_execution_checkpoint_state$'):
        active._resolve_runtime_confirmation(pending, 'window7', expected_version=target.version,
                                             idempotency_key='corrupt_never_applied')
    assert active.context.turn_state is None and store.events_path.read_bytes() == raw


def test_actual_native_capture_cannot_become_rootless_by_deletion_or_typed_legacy_disguise(engine, monkeypatch):
    import data_agent.agent.loop as module
    from data_agent.agent.publication.contracts import ContractError, digest, encode
    from tests.test_execution_authorization import CHOICE_REQUEST, _confirmation_author, install
    from tests.test_execution_budget_selection import BudgetAuthor
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    monkeypatch.setattr(module, '_interaction_mode', 'web')
    loop, _ = engine
    base = _confirmation_author(loop)
    author = BudgetAuthor(loop, profile='deep', request=CHOICE_REQUEST,
                          permitted=base.permitted, main=base.main)
    install(loop, author, 'direct')
    first = loop.run_turn_structured(CHOICE_REQUEST)  # One native producer, shared by all three faults.
    assert isinstance(first, SuspendedForConfirmation)
    record = loop._confirmation_runtime().get(loop.session_id, first.confirmation_id)
    store = loop._confirmation_runtime()._store(loop.session_id)
    originals = deepcopy(loop.context.analysis_state.answer_requirements)
    root = next(r for r in originals if r.get('request_root'))
    assert record.continuation_context['requirement_ids'] == [root['id']]
    assert root['id'] == 'rq_' + digest(encode([loop.session_id, root['source_message_ref'], 'request'])).removeprefix('sha256:')[:20]
    original_auth = deepcopy(root['execution_authorization'])
    for fault in ('root_removed', 'flag_removed_request_kind', 'typed_legacy_disguise'):
        requirements = deepcopy(originals)
        if fault == 'root_removed':
            requirements = [r for r in requirements if r['id'] != root['id']]
        else:
            changed = next(r for r in requirements if r['id'] == root['id'])
            changed.pop('request_root', None)
            if fault == 'typed_legacy_disguise':
                for key in ('execution_authorization', 'budget_selection', 'business_request',
                            'business_requirement_id', 'confirmed_necessary_scope'):
                    changed.pop(key, None)
                changed['semantic_kind'] = 'result'
        loop.context.analysis_state.answer_requirements = requirements
        loop.context.analysis_state.active_business_requirement_id = ''
        loop.context.analysis_state.save()
        target = record
        if fault == 'typed_legacy_disguise':
            def disguise(payload):
                # Deliberate real-Store hostile legacy shape retains native deterministic ID.
                payload['source'] = 'ask_user_question'
                payload['resolution_action'] = 'record_confirmation_answer'
                payload['resolution_params'] = {'confirmation_type': 'time_window', 'host_binding': {
                    'status': 'host_bound', 'session_id': loop.session_id,
                    'requirements': [{'id': root['id'], 'business_scope': root.get('business_scope', {})}],
                    'requirement_sources': [{key: root[key] for key in
                        ('id', 'source_message_ref', 'source_start', 'source_end', 'original_text')}]}}
            target = _append_fault(store, record, fault, disguise)
        active = _cold(loop)
        assert active.context.turn_state is None
        raw = store.events_path.read_bytes()
        pending = active._load_confirmation_for_resume(target.confirmation_id)
        assert pending is not None
        with pytest.raises(ContractError) as caught:
            active._resolve_runtime_confirmation(pending, 'rows', expected_version=target.version,
                                                 idempotency_key=fault)
        assert caught.value.code == 'execution_authorization_origin'
        assert active.context.turn_state is None and store.events_path.read_bytes() == raw
    assert next(r for r in originals if r.get('request_root'))['execution_authorization'] == original_auth
    assert len(author.authorizations) == 1
