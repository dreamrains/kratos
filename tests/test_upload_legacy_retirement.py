"""Retired upload decisions remain inspectable and cannot execute or block.

The C19 producer is tested separately with real ticket/choice/input chains.
These checks exercise the existing durable confirmation owner and normal loop.
"""
from data_agent.agent.confirmation import runtime as confirmation_runtime
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from dataclasses import replace

import pytest


def _candidate(session_id, *, source="host_upload_object.v1", action="bind_uploaded_objects"):
    from data_agent.agent.confirmation.models import AnswerMode, ConfirmationOption, QuestionCandidate
    return QuestionCandidate(
        confirmation_id="old_upload_choice", session_id=session_id, turn_id="old_turn",
        decision_key=session_id+":old-upload", source=source, operation="bind_uploaded_objects",
        question="Which existing object?", decision_impact="The object controls the input target.",
        answer_mode=AnswerMode.SINGLE_SELECT, options=(ConfirmationOption("Business", "business"),),
        blocking_surfaces=("upload_object_binding",), skippable=True, resolution_action=action,
        resolution_params={"confirmation_type":"file_scope", "decision_kind":"file_scope",
                           "missing_value":"attachment_object_relation",
                           "affected_operations":["reload_data","replace_current_analysis_source"]})


@pytest.mark.parametrize("marker", ["source", "action"])
@pytest.mark.parametrize("status", ["pending", "suspended", "resolved", "failed"])
def test_retired_upload_originals_are_readable_but_never_actionable(tmp_path, monkeypatch, marker, status):
    from data_agent.agent.confirmation.models import ConfirmationEvent, ConfirmationRecord, ConfirmationRequest, ConfirmationStatus
    from data_agent.agent.confirmation.policy import RequestDisposition
    from data_agent.agent.confirmation.actions import ResolutionContext, UnknownResolutionAction
    from data_agent.agent.confirmation.runtime import build_action_registry, confirmation_session_state
    from data_agent.agent.confirmation.service import ConfirmationService, InvalidConfirmationTransition
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.loop import AgentLoop
    from data_agent.config import get_config
    cfg=get_config()
    monkeypatch.setattr(cfg,"sessions_dir",tmp_path/"sessions")
    monkeypatch.setattr(cfg,"workspace_dir",tmp_path/"workspace")
    sid="old_upload_"+marker+"_"+status
    candidate=_candidate(sid, source="host_upload_object.v1" if marker=="source" else "unrecognized_old_source",
                         action="bind_uploaded_objects" if marker=="action" else "record_confirmation_answer")
    record=ConfirmationRecord.from_request(ConfirmationRequest.from_candidate(candidate),now="2026-10-01T00:00:00Z")
    record=replace(record,status=ConfirmationStatus(status),
                   suspension_id="old_suspension" if status=="suspended" else "",
                   response="business" if status=="resolved" else None,
                   response_id="old_response" if status=="resolved" else "",
                   failure_reason="historical failure" if status=="failed" else "")
    store=ConfirmationStore(cfg.sessions_resolved,sid)
    store.append(ConfirmationEvent(event_id="original_legacy_event",confirmation_id=record.confirmation_id,
        session_id=sid,event_type="legacy_fixture",version=record.version,occurred_at=record.updated_at,record=record))
    before={p.name:p.read_bytes() for p in store.directory.iterdir() if p.is_file()}
    service=ConfirmationService(cfg.sessions_resolved,action_registry=build_action_registry())
    assert service.get(sid,record.confirmation_id)==record
    assert service.request(candidate).disposition==RequestDisposition.REJECTED
    assert service.checkpoint(sid) is None and service.restore(sid) is None
    assert confirmation_session_state(service,sid)=={
        "active_confirmation":None,"queued_confirmation_count":0,"failed_confirmation_count":0}
    for operation in (
        lambda:service.respond(sid,record.confirmation_id,"business",record.version,"new_answer"),
        lambda:service.skip(sid,record.confirmation_id,record.version,"new_skip"),
        lambda:service.cancel(sid,record.confirmation_id,record.version,"new_cancel"),
    ):
        with pytest.raises(InvalidConfirmationTransition,match="obsolete"):
            operation()
    loop=AgentLoop(client=object(),session_id=sid)
    assert confirmation_runtime.load_suspension(loop, record.confirmation_id) is None
    from data_agent.session.history import committed_answer_refs
    from data_agent.session.run_state import read_durable_run

    response = loop.resume_turn(record.confirmation_id, "business")
    assert response.execution_notice and response.answer_id is None
    assert read_durable_run(sid)["reason"] == "confirmation_rejected"
    events = list(loop.resume_turn_streaming(record.confirmation_id, "business"))
    error, = (event for event in events if event["type"] == "error")
    assert error["code"] == "confirmation_rejected"
    assert read_durable_run(sid)["status"] == "failed"
    assert not committed_answer_refs(sid)
    assert service.get(sid,record.confirmation_id)==record
    assert {p.name:p.read_bytes() for p in store.directory.iterdir() if p.is_file()}==before
    with pytest.raises(UnknownResolutionAction):
        service.action_registry.apply("bind_uploaded_objects",ResolutionContext(sid,record.confirmation_id,{}),
                                      "business","unregistered-old-action")
    assert not loop.context.analysis_state.tool_receipts


def test_current_record_only_file_scope_is_not_retired(tmp_path):
    from data_agent.agent.confirmation.policy import RequestDisposition
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.agent.confirmation.runtime import build_action_registry
    from data_agent.agent.confirmation.service import ConfirmationService
    from data_agent.agent.confirmation_policy import is_obsolete_confirmation_record
    # This checks only the shared lifecycle discrimination. Actual current C19
    # ticket, raw SHA, target and choice validity stay in the complete C19 family.
    candidate=replace(_candidate("current_upload",source="host_upload_object_binding.v1",action="record_confirmation_answer"),
                      operation="select_uploaded_objects")
    assert not is_obsolete_confirmation_record(candidate)
    service=ConfirmationService(tmp_path,action_registry=build_action_registry())
    result=service.request(candidate)
    assert result.disposition==RequestDisposition.CONFIRMATION
    card=service.checkpoint(candidate.session_id)
    resolved=service.respond(candidate.session_id,card.confirmation_id,"business",card.version,"actual_choice")
    assert resolved.status==ConfirmationStatus.RESOLVED and resolved.response=="business"


def test_normal_and_restored_managers_never_install_the_retired_upload_action(tmp_path,monkeypatch):
    from data_agent.config import get_config
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import save_session
    cfg=get_config()
    monkeypatch.setattr(cfg,"sessions_dir",tmp_path/"sessions")
    monkeypatch.setattr(cfg,"workspace_dir",tmp_path/"workspace")
    manager=AgentManager(client_factory=lambda **_:object(),auxiliary_client_factory=lambda:object())
    fresh=manager.get_or_create(session_id="fresh_no_old_upload")
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.session.history import load_canonical_history
    restored_sid="restored_no_old_upload"
    original_messages=[{"role":"user","request_id":"original_restore_request",
                        "content":"保留这条原请求及其状态，不恢复旧附件动作。"}]
    save_session(original_messages,restored_sid,extra_meta={"publication_schema":CURRENT_ANSWER_SCHEMA})
    state=AnalysisSessionState(restored_sid,goal="original persisted recovery goal")
    state.save()
    history=load_canonical_history(restored_sid)
    state_file = cfg.sessions_resolved / restored_sid / "analysis_state.json"
    original_state = state_file.read_bytes()
    restored=manager.get_or_create(session_id=restored_sid)
    assert restored.messages==original_messages==history.messages
    assert restored.context.analysis_state.goal=="original persisted recovery goal"
    assert restored.context.analysis_state.session_id==restored_sid
    after=load_canonical_history(restored_sid)
    assert (after.revision,after.sha256,after.messages)==(history.revision,history.sha256,history.messages)
    assert state_file.read_bytes() == original_state
    assert not (cfg.sessions_resolved / restored_sid / "conversation.json").exists()
    for loop in (fresh,restored):
        assert "bind_uploaded_objects" not in confirmation_runtime.confirmation_service(loop).action_registry._handlers
        assert not hasattr(loop,"_bind_current_uploads") and not hasattr(loop,"_after_confirmation_resolution")
