from concurrent.futures import ThreadPoolExecutor

import pytest

from data_agent.agent.confirmation.models import AnswerMode, ConfirmationEvent, ConfirmationOption, ConfirmationRecord, ConfirmationRequest, ConfirmationStatus, QuestionCandidate
from data_agent.agent.confirmation.policy import RequestDisposition
from data_agent.agent.confirmation.actions import ResolutionActionRegistry
from data_agent.agent.confirmation.models import ConfirmationAnswerError
from data_agent.agent.confirmation.service import ConfirmationResolutionFailed, ConfirmationService, ConfirmationVersionConflict, InvalidConfirmationTransition, SkipNotAllowed
from data_agent.agent.confirmation.store import ConfirmationStore, StoreIntegrityError


def _candidate(index=1, **overrides):
    values = {
        "confirmation_id": f"cf_{index}",
        "session_id": "session_1",
        "turn_id": "turn_1",
        "decision_key": f"decision_{index}",
        "source": "question_detector",
        "operation": "period_compare",
        "question": "Which metric should be compared?",
        "decision_impact": "The metric changes every reported value.",
        "answer_mode": AnswerMode.SINGLE_SELECT,
        "options": (
            ConfirmationOption("Revenue", "revenue"),
            ConfirmationOption("Orders", "orders"),
        ),
        "blocking_surfaces": ("analysis_execution",),
        "skippable": False,
        "resolution_action": "choose_metric",
        "resolution_params": {
            "analysis_spec_id": "spec_1",
            "confirmation_type": "metric_definition",
            "decision_kind": "metric_definition",
            "missing_value": "对比指标口径",
            "affected_operations": ["period_compare"],
        },
        "data_version": "data_v1",
        "spec_version": "spec_v1",
    }
    values.update(overrides)
    return QuestionCandidate(**values)


def _service(tmp_path, *, fail_action=False):
    calls = []
    registry = ResolutionActionRegistry()

    def choose_metric(context, answer):
        calls.append(answer)
        if fail_action:
            raise RuntimeError("state update failed")
        return {"metric": answer}

    registry.register("choose_metric", choose_metric)
    sequence = iter(range(1, 1000))
    service = ConfirmationService(
        tmp_path,
        action_registry=registry,
        clock=lambda: "2026-06-21T00:00:00Z",
        id_factory=lambda prefix: f"{prefix}_{next(sequence)}",
    )
    return service, registry, calls


def _append_obsolete_id_collision(tmp_path):
    candidate = _candidate(
        confirmation_id="cf_1",
        operation="metric_scope",
        resolution_action="resolve_file_relationship",
        resolution_params={"confirmation_type": "metric_scope", "decision_kind": "metric_definition", "missing_value": "对比指标", "affected_operations": ["period_compare"]},
    )
    record = ConfirmationRecord.from_request(
        ConfirmationRequest.from_candidate(candidate),
        now="2026-06-20T00:00:00Z",
    )
    ConfirmationStore(tmp_path, "session_1").append(
        ConfirmationEvent.requested(record, event_id="event_obsolete_collision")
    )
    return record


def test_service_allows_only_one_suspended_confirmation(tmp_path):
    service, _, _ = _service(tmp_path)
    first = service.request(_candidate(1))
    second = service.request(_candidate(2))

    active = service.checkpoint("session_1")

    assert active.confirmation_id == first.record.confirmation_id
    assert service.checkpoint("session_1") == active
    assert service.get("session_1", second.record.confirmation_id).status == ConfirmationStatus.PENDING


def test_response_uses_expected_version_and_applies_once(tmp_path):
    service, _, calls = _service(tmp_path)
    service.request(_candidate())
    active = service.checkpoint("session_1")

    resolved = service.respond(
        "session_1",
        active.confirmation_id,
        answer="revenue",
        expected_version=active.version,
        idempotency_key="answer_1",
    )
    repeated = service.respond(
        "session_1",
        active.confirmation_id,
        answer="revenue",
        expected_version=active.version,
        idempotency_key="answer_1",
    )

    assert resolved.status == ConfirmationStatus.RESOLVED
    assert repeated == resolved
    assert calls == ["revenue"]


def test_pending_confirmation_cannot_be_answered_before_suspension(tmp_path):
    service, _, _ = _service(tmp_path)
    pending = service.request(_candidate()).record

    with pytest.raises(InvalidConfirmationTransition):
        service.respond(
            "session_1",
            pending.confirmation_id,
            "revenue",
            pending.version,
            "answer_1",
        )


def test_stale_version_is_rejected_without_action(tmp_path):
    service, _, calls = _service(tmp_path)
    service.request(_candidate())
    active = service.checkpoint("session_1")

    with pytest.raises(ConfirmationVersionConflict):
        service.respond(
            "session_1",
            active.confirmation_id,
            "revenue",
            active.version - 1,
            "answer_1",
        )
    assert calls == []


def test_invalid_option_keeps_question_suspended(tmp_path):
    service, _, calls = _service(tmp_path)
    service.request(_candidate())
    active = service.checkpoint("session_1")

    with pytest.raises(ConfirmationAnswerError):
        service.respond(
            "session_1",
            active.confirmation_id,
            "unknown",
            active.version,
            "answer_1",
        )

    assert service.get("session_1", active.confirmation_id) == active
    assert calls == []


def test_record_only_single_select_accepts_free_text_answer(tmp_path):
    """ask_user_question-style confirmations accept a custom free-text answer,
    mirroring the CLI "或直接输入回答" affordance. Regression for the web error
    "answer must match one available option" when a user types instead of picking
    an option. Only record-only actions allow this; state-driving actions stay strict.
    """
    from data_agent.agent.confirmation.runtime import build_action_registry

    sequence = iter(range(1, 1000))
    service = ConfirmationService(
        tmp_path,
        action_registry=build_action_registry(),
        clock=lambda: "2026-06-21T00:00:00Z",
        id_factory=lambda prefix: f"{prefix}_{next(sequence)}",
    )
    service.request(
        _candidate(resolution_action="record_confirmation_answer", skippable=True)
    )
    active = service.checkpoint("session_1")

    resolved = service.respond(
        "session_1",
        active.confirmation_id,
        answer="我直接把链接发给你",  # free text, not a predefined option value
        expected_version=active.version,
        idempotency_key="answer_1",
    )

    assert resolved.status == ConfirmationStatus.RESOLVED
    assert resolved.response == "我直接把链接发给你"


def test_record_only_multi_select_accepts_free_text_answer(tmp_path):
    """MULTI_SELECT record-only confirmations accept custom free-text answers
    (parity with single-select and the CLI). State-driving multi-select must
    keep requiring exact option values."""
    from data_agent.agent.confirmation.runtime import build_action_registry

    sequence = iter(range(1, 1000))
    service = ConfirmationService(
        tmp_path,
        action_registry=build_action_registry(),
        clock=lambda: "2026-06-21T00:00:00Z",
        id_factory=lambda prefix: f"{prefix}_{next(sequence)}",
    )
    service.request(
        _candidate(
            answer_mode=AnswerMode.MULTI_SELECT,
            resolution_action="record_confirmation_answer",
            skippable=True,
        )
    )
    active = service.checkpoint("session_1")

    resolved = service.respond(
        "session_1",
        active.confirmation_id,
        answer=["我直接发链接", "另外补充一条说明"],  # not predefined option values
        expected_version=active.version,
        idempotency_key="answer_1",
    )

    assert resolved.status == ConfirmationStatus.RESOLVED
    assert resolved.response == ["我直接发链接", "另外补充一条说明"]


def test_state_driving_multi_select_rejects_free_text_answer(tmp_path):
    """State-driving MULTI_SELECT confirmations stay strict: an answer with a
    non-option value is rejected (no silent no-op on the state update)."""
    service, _, _ = _service(tmp_path)
    service.request(
        _candidate(
            answer_mode=AnswerMode.MULTI_SELECT,
            resolution_action="choose_metric",
            skippable=True,
        )
    )
    active = service.checkpoint("session_1")

    with pytest.raises(ConfirmationAnswerError):
        service.respond(
            "session_1",
            active.confirmation_id,
            answer=["revenue", "anything not an option"],
            expected_version=active.version,
            idempotency_key="answer_1",
        )


def test_skip_requires_explicit_permission(tmp_path):
    service, _, _ = _service(tmp_path)
    service.request(_candidate())
    active = service.checkpoint("session_1")

    with pytest.raises(SkipNotAllowed):
        service.skip("session_1", active.confirmation_id, active.version, "skip_1")


def test_skippable_confirmation_transitions_to_skipped(tmp_path):
    service, _, _ = _service(tmp_path)
    service.request(_candidate(skippable=True))
    active = service.checkpoint("session_1")

    skipped = service.skip(
        "session_1", active.confirmation_id, active.version, "skip_1"
    )

    assert skipped.status == ConfirmationStatus.SKIPPED
    assert skipped.response_id == "skip_1"


def test_cancel_active_confirmation_releases_next_queue_item(tmp_path):
    service, _, _ = _service(tmp_path)
    service.request(_candidate(1))
    service.request(_candidate(2))
    active = service.checkpoint("session_1")

    cancelled = service.cancel(
        "session_1", active.confirmation_id, active.version, "cancel_1"
    )
    next_active = service.checkpoint("session_1")

    assert cancelled.status == ConfirmationStatus.CANCELLED
    assert next_active.confirmation_id == "cf_2"


def test_pending_confirmation_can_expire(tmp_path):
    service, _, _ = _service(tmp_path)
    pending = service.request(_candidate()).record

    expired = service.expire(
        "session_1", pending.confirmation_id, pending.version, "spec replaced"
    )

    assert expired.status == ConfirmationStatus.EXPIRED
    assert expired.failure_reason == "spec replaced"


def test_action_failure_persists_failed_state(tmp_path):
    service, _, calls = _service(tmp_path, fail_action=True)
    service.request(_candidate())
    active = service.checkpoint("session_1")

    with pytest.raises(ConfirmationResolutionFailed) as exc:
        service.respond(
            "session_1",
            active.confirmation_id,
            "revenue",
            active.version,
            "answer_1",
        )

    assert exc.value.record.status == ConfirmationStatus.FAILED
    assert service.get("session_1", active.confirmation_id).status == ConfirmationStatus.FAILED
    assert calls == ["revenue"]


def test_failed_resolution_blocks_next_queue_item(tmp_path):
    service, _, _ = _service(tmp_path, fail_action=True)
    service.request(_candidate(1))
    service.request(_candidate(2))
    active = service.checkpoint("session_1")
    with pytest.raises(ConfirmationResolutionFailed):
        service.respond(
            "session_1", active.confirmation_id, "revenue", active.version, "answer_1"
        )

    blocker = service.checkpoint("session_1")

    assert blocker.status == ConfirmationStatus.FAILED
    assert blocker.confirmation_id == "cf_1"
    assert service.get("session_1", "cf_2").status == ConfirmationStatus.PENDING


def test_service_restores_active_confirmation_from_disk(tmp_path):
    service, registry, _ = _service(tmp_path)
    service.request(_candidate())
    active = service.checkpoint("session_1")
    restored_service = ConfirmationService(tmp_path, action_registry=registry)

    assert restored_service.restore("session_1") == active


def test_safe_default_requires_host_verified_origin_ic1(tmp_path):
    """IC1/Q12 契约更新：原断言 truthy safe_default 直接 advisory；
    新契约下默认值必须来自宿主可验证来源——模型自报默认不再降级。"""
    service, _, _ = _service(tmp_path)

    claimed = service.request(_candidate(safe_default="Use daily revenue."))
    assert claimed.disposition == RequestDisposition.CONFIRMATION

    verified = service.request(
        _candidate(safe_default="Use daily revenue.", resolution_params={
            "analysis_spec_id": "spec_1",
            "confirmation_type": "metric_definition",
            "decision_kind": "metric_definition",
            "missing_value": "对比指标口径",
            "affected_operations": ["period_compare"],
            "default_origin": "user_request",
        })
    )
    assert verified.disposition == RequestDisposition.ADVISORY
    assert verified.record is None


def test_matching_resolved_decision_is_reused(tmp_path):
    service, _, _ = _service(tmp_path)
    service.request(_candidate(1, decision_key="shared_decision"))
    active = service.checkpoint("session_1")
    service.respond(
        "session_1", active.confirmation_id, "revenue", active.version, "answer_1"
    )

    result = service.request(_candidate(2, decision_key="shared_decision"))

    assert result.disposition == RequestDisposition.REUSED
    assert result.record is None
    assert result.reused_confirmation_id == "cf_1"


def test_matching_open_decision_is_not_queued_twice(tmp_path):
    service, _, _ = _service(tmp_path)
    first = service.request(_candidate(1, decision_key="shared_decision"))

    repeated = service.request(_candidate(2, decision_key="shared_decision"))

    assert repeated.record == first.record
    assert service.checkpoint("session_1").confirmation_id == "cf_1"


def test_retired_record_id_collision_is_rejected_without_changing_originals(tmp_path):
    service, _, _ = _service(tmp_path)
    obsolete = _append_obsolete_id_collision(tmp_path)
    candidate = _candidate(
        confirmation_id="cf_1",
        operation="metric_scope",
        resolution_action="choose_metric",
        resolution_params={"confirmation_type": "metric_scope", "decision_kind": "metric_definition", "missing_value": "对比指标", "affected_operations": ["period_compare"]},
    )

    folder=tmp_path/'session_1'
    before={p.relative_to(folder):p.read_bytes() for p in folder.rglob('*') if p.is_file()}
    for _ in range(2):
        with pytest.raises(ConfirmationVersionConflict):service.request(candidate)
    assert service.get("session_1", "cf_1") == obsolete
    records = service._store("session_1").load_records()
    assert set(records) == {"cf_1"}
    assert before=={p.relative_to(folder):p.read_bytes() for p in folder.rglob('*') if p.is_file()}


@pytest.mark.parametrize('retired', ['type','action','state_update'])
def test_retired_method_approval_has_no_registered_action_or_state_effect(tmp_path,retired):
    from copy import deepcopy
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.agent.confirmation.runtime import build_action_registry
    from data_agent.agent.confirmation.actions import ResolutionContext,UnknownResolutionAction
    registry=build_action_registry()
    context=ResolutionContext('session_1','retired_method',{'state_updates':{
        'method_confirmation':{'analysis_spec_id':'spec_1','playbook_id':'retention_lifecycle'}}})
    with pytest.raises(UnknownResolutionAction):
        registry.apply('confirm_method',context,'confirm_method','retired_resolution')
    state=AnalysisSessionState(session_id='session_1')
    state.analysis_spec={'id':'spec_1','goal':'Original current business'}
    before=deepcopy(state.to_dict())
    state.apply_state_updates(dict(context.parameters)['state_updates'],answer='confirm_method')
    assert state.to_dict()==before and not hasattr(state,'_apply_method_confirmation')
    candidate=_candidate(resolution_params={'confirmation_type':'scope_confirmation'},resolution_action='record_confirmation_answer')
    from dataclasses import replace
    if retired=='type':candidate=replace(candidate,resolution_params={'confirmation_type':'method_confirmation'})
    elif retired=='action':candidate=replace(candidate,resolution_action='confirm_method')
    else:candidate=replace(candidate,resolution_params=dict(context.parameters))
    service=ConfirmationService(tmp_path,action_registry=registry)
    assert service.request(candidate).disposition==RequestDisposition.REJECTED
    assert not [p for p in tmp_path.rglob('*') if p.is_file()]


def test_user_operations_reject_obsolete_record_without_writing_events(tmp_path):
    service, _, _ = _service(tmp_path)
    obsolete = _append_obsolete_id_collision(tmp_path)
    events_path = tmp_path / "session_1" / "confirmations" / "events.jsonl"
    before_events = events_path.read_bytes()

    operations = (
        lambda: service.respond(
            "session_1", obsolete.confirmation_id, "revenue", obsolete.version, "answer_old"
        ),
        lambda: service.skip(
            "session_1", obsolete.confirmation_id, obsolete.version, "skip_old"
        ),
        lambda: service.cancel(
            "session_1", obsolete.confirmation_id, obsolete.version, "cancel_old"
        ),
    )
    for operation in operations:
        with pytest.raises(InvalidConfirmationTransition, match="obsolete"):
            operation()

    assert service.get("session_1", obsolete.confirmation_id) == obsolete
    assert events_path.read_bytes() == before_events


def test_internal_expire_can_archive_obsolete_record(tmp_path):
    service, _, _ = _service(tmp_path)
    obsolete = _append_obsolete_id_collision(tmp_path)

    expired = service.expire(
        "session_1",
        obsolete.confirmation_id,
        obsolete.version,
        "retired confirmation workflow",
    )

    assert expired.status == ConfirmationStatus.EXPIRED
    assert expired.failure_reason == "retired confirmation workflow"


def test_reused_confirmation_id_rejects_a_different_contract(tmp_path):
    service, _, _ = _service(tmp_path)
    service.request(_candidate())

    with pytest.raises(ConfirmationVersionConflict, match="confirmation_id"):
        service.request(_candidate(decision_key="another_decision"))
    assert service.checkpoint("session_1").confirmation_id == "cf_1"


def test_empty_response_id_is_rejected_without_transition(tmp_path):
    service, _, calls = _service(tmp_path)
    service.request(_candidate())
    active = service.checkpoint("session_1")

    with pytest.raises(ConfirmationAnswerError, match="idempotency_key"):
        service.respond(
            "session_1", active.confirmation_id, "revenue", active.version, ""
        )

    assert service.get("session_1", active.confirmation_id) == active
    assert calls == []


def test_repeated_skip_with_same_key_returns_terminal_record(tmp_path):
    service, _, _ = _service(tmp_path)
    service.request(_candidate(skippable=True))
    active = service.checkpoint("session_1")
    skipped = service.skip(
        "session_1", active.confirmation_id, active.version, "skip_1"
    )

    repeated = service.skip(
        "session_1", active.confirmation_id, active.version, "skip_1"
    )

    assert repeated == skipped


def test_store_corruption_blocks_service_transition(tmp_path):
    service, _, _ = _service(tmp_path)
    service.request(_candidate())
    events_path = tmp_path / "session_1" / "confirmations" / "events.jsonl"
    with events_path.open("ab") as handle:
        handle.write(b"not-json\n")

    with pytest.raises(StoreIntegrityError):
        service.checkpoint("session_1")


def test_concurrent_answers_apply_only_one_resolution(tmp_path):
    service, _, calls = _service(tmp_path)
    service.request(_candidate())
    active = service.checkpoint("session_1")

    def answer(value):
        try:
            return service.respond(
                "session_1",
                active.confirmation_id,
                value,
                active.version,
                f"answer_{value}",
            )
        except (ConfirmationVersionConflict, InvalidConfirmationTransition):
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(answer, ("revenue", "orders")))

    assert sum(result is not None for result in results) == 1
    assert len(calls) == 1


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("key", ["same", "different"])
def test_s3_r07_conflicting_answer_preserves_original_resolution_and_events(tmp_path,restart,key):
    import json,os
    from pathlib import Path
    service,registry,calls=_service(tmp_path);service.request(_candidate());active=service.checkpoint("session_1")
    resolved=service.respond("session_1",active.confirmation_id,"revenue",active.version,"answer_once")
    path=tmp_path/"session_1"/"confirmations"/"events.jsonl";before=path.read_bytes()
    if restart:
        new_registry=ResolutionActionRegistry();new_registry.register("choose_metric",lambda context,answer: calls.append(answer) or {"metric":answer})
        service=ConfirmationService(tmp_path,action_registry=new_registry)
    with pytest.raises(ConfirmationVersionConflict):
        service.respond("session_1",active.confirmation_id,"orders",active.version,"answer_once" if key=="same" else "another_answer")
    assert service.get("session_1",active.confirmation_id)==resolved and path.read_bytes()==before and calls==["revenue"]
    assert service.respond("session_1",active.confirmation_id,"revenue",active.version,"answer_once")==resolved
    assert calls==["revenue"] and path.read_bytes()==before
    out=Path(os.environ["DATA_AGENT_S3_ASK_EVIDENCE"])
    (out/(f"r07_conflict_{restart}_{key}.json")).write_text(json.dumps({"record":resolved.to_dict(),"events_hex":before.hex(),"calls":calls,"restart":restart,"provider_calls":0},indent=2),encoding="utf-8")


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("point", ["response_received", "applying", "resolved"])
@pytest.mark.parametrize("when", ["before", "after"])
def test_s3_r07_event_write_failure_replay_never_reapplies_uncertain_action(tmp_path,monkeypatch,restart,point,when):
    import json,os
    from pathlib import Path
    service,registry,calls=_service(tmp_path);service.request(_candidate());active=service.checkpoint("session_1")
    append=ConfirmationStore.append;fired=[]
    def fail_once(store,event):
        if event.event_type==point and not fired:
            fired.append(True)
            if when=="after":append(store,event)
            raise OSError("injected original event write "+when+" "+point)
        return append(store,event)
    monkeypatch.setattr(ConfirmationStore,"append",fail_once)
    with pytest.raises(OSError):service.respond("session_1",active.confirmation_id,"revenue",active.version,"answer_once")
    monkeypatch.setattr(ConfirmationStore,"append",append)
    record=service.get("session_1",active.confirmation_id);before_calls=list(calls)
    events=tmp_path/"session_1"/"confirmations"/"events.jsonl";before=events.read_bytes()
    if restart:
        new_registry=ResolutionActionRegistry();new_registry.register("choose_metric",lambda context,answer: calls.append(answer) or {"metric":answer})
        service=ConfirmationService(tmp_path,action_registry=new_registry)
    error=None
    try:repeated=service.respond("session_1",active.confirmation_id,"revenue",active.version,"answer_once")
    except (ConfirmationVersionConflict,InvalidConfirmationTransition) as exc:repeated=None;error=type(exc).__name__
    after=service.get("session_1",active.confirmation_id)
    out=Path(os.environ["DATA_AGENT_S3_ASK_EVIDENCE"])
    (out/(f"r07_store_{point}_{when}_{restart}.json")).write_text(json.dumps({"point":point,"when":when,"restart":restart,"record":record.to_dict(),"after":after.to_dict(),"before_calls":before_calls,"calls":calls,"error":error,"before_events_hex":before.hex(),"after_events_hex":events.read_bytes().hex(),"provider_calls":0},indent=2),encoding="utf-8")
    assert len(fired)==1 and len(calls)<=1
    if record.status==ConfirmationStatus.SUSPENDED:
        assert repeated.status==ConfirmationStatus.RESOLVED and calls==["revenue"]
    elif record.status==ConfirmationStatus.RESOLVED:
        assert repeated==record and calls==before_calls==["revenue"] and events.read_bytes()==before
    else:
        assert repeated is None and error and after==record and calls==before_calls and events.read_bytes()==before


def test_s3_r09_concurrent_equivalent_open_candidates_share_one_record(tmp_path):
    from dataclasses import replace
    from threading import Barrier
    import json, os
    from pathlib import Path
    service, registry, calls = _service(tmp_path)
    other = ConfirmationService(tmp_path, action_registry=registry)
    barrier = Barrier(2)
    def arrive(index):
        candidate = replace(_candidate(index+1), decision_key="same_business_decision", turn_id="arrival_"+str(index))
        barrier.wait(timeout=10)
        return (service if index == 0 else other).request(candidate)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(arrive, range(2)))
    active = service.checkpoint("session_1")
    loaded = ConfirmationStore(tmp_path, "session_1").load()
    out=Path(os.environ["DATA_AGENT_S3_ASK_EVIDENCE"])
    (out/"r09_service_concurrent.json").write_text(json.dumps({"ids":[r.record.confirmation_id for r in results],"records":{k:v.to_dict() for k,v in loaded.records.items()},"events":[e.to_dict() for e in loaded.events_by_id.values()],"calls":calls,"provider_calls":0},indent=2),encoding="utf-8")
    assert len(loaded.records) == 1 and {r.record.confirmation_id for r in results} == {active.confirmation_id}
    assert [e.event_type for e in loaded.events_by_id.values()] == ["requested", "suspended"] and calls == []
