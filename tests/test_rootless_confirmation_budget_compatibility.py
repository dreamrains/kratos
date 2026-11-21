"""Record-only components use the kernel; native continuations keep original C14."""
from data_agent.agent.confirmation import runtime as confirmation_runtime
from copy import deepcopy
from dataclasses import asdict
from types import MappingProxyType

import pytest
from tests.test_confirmation_runtime import _s3_bound_question_fixture
from tests.test_trusted_publication_semantics import engine


class NoModel:
    def chat(self, *args, **kwargs):
        raise AssertionError('No C14/main/audit call belongs to a record-only component')


def _cold(loop):
    from data_agent.web.agent_manager import AgentManager
    return AgentManager(client_factory=lambda **_: NoModel(),
                        auxiliary_client_factory=lambda: NoModel()).get_or_create(loop.session_id)


def _question(loop, *, empty=False, state_action=False, standalone=True):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.confirmation.models import UserConfirmationRequired
    if empty:
        loop.context.turn_requirement_ids = []
        loop.context.analysis_state.answer_requirements = []
        loop.context.analysis_state.save()
    loop.client = loop.auxiliary_llm_client = NoModel()
    request = UserConfirmationRequired(
        question='当前orders的计算窗口是什么？',
        options=[{'label': '10月1日至7日', 'value': 'window7'}],
        confirmation_type='time_window', state_updates='{"stage":"plan"}' if state_action else '')
    with use_agent_context(loop.context):
        if standalone:
            assert not state_action  # The standalone witness is strictly record-only.
            candidate = confirmation_runtime.build_direct_question_candidate(
                session_id=loop.session_id, turn_id=loop._publication_turn_id,
                message_version=len(loop.messages), request=request)
            candidate = confirmation_runtime.bind_confirmation_candidate(candidate, context=loop.context,
                scope=loop._AgentLoop__context_operation('refresh'), request_id=loop._publication_turn_id)
            assert candidate.resolution_action == 'record_confirmation_answer'
            result = confirmation_runtime.confirmation_service(loop).request(candidate)
            record = result.record
            assert record is not None and not record.continuation_context
            suspension = confirmation_runtime.confirmation_record_to_loop_result(record, {'messages': loop._serialize_messages()})
        else:
            # Deliberate unsupported execution probe, never a positive control path.
            suspension = confirmation_runtime.suspend_confirmation(loop, request, turn_id=loop._publication_turn_id)
            record = confirmation_runtime.confirmation_service(loop).get(loop.session_id, suspension.confirmation_id)
    loop._auto_save()
    store = confirmation_runtime.confirmation_service(loop)._store(loop.session_id)
    assert isinstance(record.resolution_params, MappingProxyType)
    assert store.read_only().records[record.confirmation_id] == record
    return suspension, record, store


def _append_fault(store, record, label, mutate):
    from data_agent.agent.confirmation.models import ConfirmationEvent, ConfirmationRecord
    payload = record.to_dict()
    payload.update(confirmation_id=record.confirmation_id + '_' + label,
                   suspension_id=record.suspension_id + '_' + label, version=1)
    mutate(payload)
    hostile = ConfirmationRecord.from_dict(payload)
    store.append(ConfirmationEvent(event_id='fault_' + hostile.confirmation_id,
        confirmation_id=hostile.confirmation_id, session_id=hostile.session_id,
        event_type='qualification_hostile_capture', version=1,
        occurred_at=hostile.updated_at, record=hostile))
    return store.read_only().records[hostile.confirmation_id]


def _state_fields(state):
    value = asdict(state)
    value.pop('started_at')
    value['successful_calls'] = sorted(value['successful_calls'])
    return value


@pytest.mark.parametrize('cold', [False, True])
def test_record_only_component_uses_real_service_without_restoring_execution(tmp_path, monkeypatch, cold):
    from data_agent.agent.execution_control import TurnExecutionState
    from data_agent.agent.confirmation.models import ConfirmationStatus
    loop, _ = _s3_bound_question_fixture(tmp_path, monkeypatch, session_id='record_only_budget')
    _, record, store = _question(loop)
    before = loop.context.turn_state
    def forbidden(*args, **kwargs):
        raise AssertionError('record-only service must not restore an execution checkpoint')
    monkeypatch.setattr(TurnExecutionState, 'from_checkpoint', classmethod(forbidden))
    if cold:
        loop = _cold(loop)
        assert loop.context.turn_state is None
        before = None
    service = confirmation_runtime.confirmation_service(loop)
    resolved = service.respond(loop.session_id, record.confirmation_id, 'window7', record.version, 'record_only_once')
    assert resolved.status == ConfirmationStatus.RESOLVED and resolved.response == 'window7'
    assert not resolved.continuation_context and loop.context.turn_state is before
    raw = store.events_path.read_bytes()
    service.respond(loop.session_id, record.confirmation_id, 'window7', record.version, 'record_only_once')
    assert store.events_path.read_bytes() == raw and loop.context.turn_state is before


@pytest.mark.parametrize('state_action', [False, True])
def test_empty_component_records_only_and_cannot_restore_state_action_execution(tmp_path, monkeypatch, state_action):
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.confirmation.models import ConfirmationStatus
    loop, _ = _s3_bound_question_fixture(tmp_path, monkeypatch, session_id='empty_control')
    susp, record, store = _question(loop, empty=True, state_action=state_action, standalone=not state_action)
    before_stage = loop.context.analysis_state.stage
    loop = _cold(loop)
    raw = store.events_path.read_bytes()
    if state_action:
        with pytest.raises(ContractError) as caught:
            confirmation_runtime.resolve_confirmation(loop, susp, 'window7', expected_version=record.version,
                                                       idempotency_key='empty_state_rejected')
        assert caught.value.code == 'execution_authorization_origin'
        assert store.events_path.read_bytes() == raw and loop.context.turn_state is None
    else:
        resolved = confirmation_runtime.confirmation_service(loop).respond(
            loop.session_id, record.confirmation_id, 'window7', record.version, 'empty_record_once')
        assert resolved.status == ConfirmationStatus.RESOLVED and loop.context.turn_state is None
    assert loop.context.analysis_state.stage == before_stage


@pytest.mark.parametrize('fault', ['missing_captured_requirement', 'foreign_binding', 'foreign_live_origin', 'pending_live_origin'])
def test_rootless_execution_probe_cannot_restore_budget_or_apply_answer(tmp_path, monkeypatch, fault):
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.execution_control import TurnExecutionState
    loop, _ = _s3_bound_question_fixture(tmp_path, monkeypatch, session_id='control_provenance')
    susp, record, store = _question(loop, standalone=False)
    if fault == 'missing_captured_requirement':
        captured = record.continuation_context['requirement_ids']
        loop.context.analysis_state.answer_requirements = [r for r in loop.context.analysis_state.answer_requirements if r['id'] not in captured]
        loop.context.analysis_state.save()
    target = record
    if fault == 'foreign_binding':
        target = _append_fault(store, record, fault, lambda p: p['resolution_params']['host_binding'].update(session_id='another_session'))
    active = _cold(loop)
    if fault in ('foreign_live_origin', 'pending_live_origin'):
        active.context.turn_state = TurnExecutionState.from_checkpoint(record.continuation_context['execution'])
        setattr(active.context.turn_state, '_budget_policy_origin' if fault == 'foreign_live_origin' else '_authorization_pending_binding',
                {'request_id': 'another_request'})
    before = active.context.turn_state
    raw = store.events_path.read_bytes()
    pending = confirmation_runtime.load_suspension(active, target.confirmation_id)
    with pytest.raises(ContractError) as caught:
        confirmation_runtime.resolve_confirmation(active, pending, 'window7', expected_version=target.version, idempotency_key=fault)
    assert caught.value.code == 'execution_authorization_origin'
    assert active.context.turn_state is before and store.events_path.read_bytes() == raw


@pytest.mark.parametrize('bad_state', [None, []])
def test_corrupt_execution_probe_preserves_original_typed_checkpoint_refusal(tmp_path, monkeypatch, bad_state):
    loop, _ = _s3_bound_question_fixture(tmp_path, monkeypatch, session_id='control_corrupt')
    _, record, store = _question(loop, standalone=False)
    def corrupt(payload):
        payload['continuation_context']['execution']['state'] = bad_state
    target = _append_fault(store, record, 'bad_state', corrupt)
    active = _cold(loop)
    raw = store.events_path.read_bytes()
    pending = confirmation_runtime.load_suspension(active, target.confirmation_id)
    with pytest.raises(ValueError, match='^invalid_execution_checkpoint_state$'):
        confirmation_runtime.resolve_confirmation(active, pending, 'window7', expected_version=target.version,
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
    record = confirmation_runtime.confirmation_service(loop).get(loop.session_id, first.confirmation_id)
    store = confirmation_runtime.confirmation_service(loop)._store(loop.session_id)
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
        pending = confirmation_runtime.load_suspension(active, target.confirmation_id)
        assert pending is not None
        with pytest.raises(ContractError) as caught:
            confirmation_runtime.resolve_confirmation(active, pending, 'rows', expected_version=target.version,
                                                 idempotency_key=fault)
        assert caught.value.code == 'execution_authorization_origin'
        assert active.context.turn_state is None and store.events_path.read_bytes() == raw
    assert next(r for r in originals if r.get('request_root'))['execution_authorization'] == original_auth
    assert len(author.authorizations) == 1
