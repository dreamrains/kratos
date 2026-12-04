"""Session CRUD, exact reply/evidence reads, and rewind endpoints."""

from __future__ import annotations

import json
from pathlib import Path

from flask import Blueprint, Response, current_app, jsonify, request, send_file

from data_agent.session.history import (
    CanonicalHistoryConflict,
    delete_artifact,
    list_sessions,
    load_session,
    load_canonical_history,
    branch_rounds,
    delete_session,
    session_is_deleted,
    _session_dir,
)

sessions_bp = Blueprint("sessions", __name__)


@sessions_bp.get("/sessions")
def get_sessions():
    project_name = request.args.get("project_name", "")
    return jsonify(list_sessions(project_name=project_name))


@sessions_bp.get("/sessions/<session_id>")
def get_session(session_id: str):
    try:
        data = load_session(session_id, materialize_answers=False)
    except (ValueError, OSError, KeyError, TypeError):
        return jsonify({"error": "正式答复的正文或身份暂不可核，未展示该会话。"}), 409
    if not data:
        return jsonify({"error": "Session not found"}), 404

    from data_agent.agent.publication.runtime import is_read_only_session
    data["read_only"] = is_read_only_session(data)

    from data_agent.config import get_config
    from data_agent.llm.request_policy import request_budget_status
    cfg = get_config()
    manager = current_app.config["agent_manager"]
    loop = manager.get(session_id)
    data["token_usage"] = request_budget_status(cfg, loop.messages if loop else data.get("messages", []),
                    getattr(loop,"_request_budget_estimate",None) if loop else None)

    from data_agent.agent.confirmation.runtime import build_action_registry, confirmation_session_state, historical_confirmation_payloads
    from data_agent.agent.request_requirements import confirmation_ids_for_request
    from data_agent.agent.confirmation.service import ConfirmationService

    service = ConfirmationService(
        cfg.sessions_resolved,
        action_registry=build_action_registry(),
    )
    state=None
    if not data['read_only']:
        from data_agent.agent.analysis_state import load_analysis_state,AnalysisStateRestoreError
        try:
            persisted=load_analysis_state(session_id)
            state=loop.context.analysis_state if loop else persisted
        except AnalysisStateRestoreError as exc:
            data.update(read_only=True,read_only_reason=str(exc),analysis_state_issue={'code':exc.code})
    if data["read_only"]:
        # Preserve old event/snapshot bytes; no resumable card in another protocol.
        data.update(active_confirmation=None, queued_confirmation_count=0, failed_confirmation_count=0,
                    historical_confirmations=[])
    else:
        messages = data.get('messages', [])
        loaded = service._store(session_id).read_only()
        records = loaded.records if loaded.integrity_status == 'ok' else {}
        eligible = confirmation_ids_for_request(state, messages, records)
        data.update(confirmation_session_state(service, session_id, eligible_ids=eligible, records=records))
        active = data['active_confirmation'] or {}
        data['historical_confirmations'] = historical_confirmation_payloads(
            state, messages, records, active_id=active.get('confirmation_id'),
            context=loop.context if loop else None, project_name=data.get('project_name'))
    runs = getattr(current_app.config["agent_manager"], "runs", None)
    data["run_state"] = runs.snapshot(session_id) if runs is not None else {}
    from data_agent.session.public_messages import public_messages
    from data_agent.web.reply_presentation import accepted_reply_presentation, tool_delivery_summary
    try:
        public = public_messages(data.get("messages", []), session_id)
        replies = [message for message in public if message.get("answer_ref") or message.get("inherited_answer_ref")]
        for message in replies:
            message["accepted_artifacts"], message["reply_placements"] = accepted_reply_presentation(
                message, session_id, replies)
        for message in public:
            if message.get('role') == 'tool' and (files := message.get('public_file_refs')):
                message['content'] = tool_delivery_summary(message['content'], files,
                                                           message.get('inherited_from') or session_id)
        data["messages"] = public
    except (ValueError, KeyError, TypeError):
        return jsonify({"error": "正式答复的正文或身份暂不可核，未展示该会话。"}), 409

    return jsonify(data)



@sessions_bp.get('/sessions/<session_id>/replies/<reply_id>/evidence')
def get_reply_evidence(session_id: str, reply_id: str):
    """The exact original reply's formal evidence, including cold history."""
    from pathlib import Path
    from data_agent.session.history import load_reply_records
    from data_agent.session.public_messages import accepted_reply_evidence
    from data_agent.agent.publication.contracts import digest,encode
    if session_id in {'.','..'} or Path(session_id).name!=session_id or '\\' in session_id:
        return jsonify({'error':'Invalid session identity'}),400
    try:
        view,original_sha=accepted_reply_evidence(load_reply_records(session_id, reply_id),session_id,reply_id)
    except LookupError:return jsonify({'error':'Accepted reply not found'}),404
    except (ValueError,OSError,KeyError,TypeError):
        return jsonify({'error':'Saved evidence identity or original bytes are unavailable'}),409
    response=jsonify(view)
    response.headers['X-Accepted-Answer-SHA256']=original_sha
    response.headers['X-Accepted-View-SHA256']=digest(encode(view))
    response.headers['Cache-Control']='no-store'
    return response




@sessions_bp.get("/sessions/<session_id>/run-state")
def get_run_state(session_id):
    runs = getattr(current_app.config["agent_manager"], "runs", None)
    return jsonify(runs.snapshot(session_id) if runs is not None else {})


@sessions_bp.delete("/sessions/<session_id>")
def remove_session(session_id: str):
    ok = delete_session(session_id)
    manager = current_app.config["agent_manager"]
    manager.remove(session_id)
    return jsonify({"deleted": ok})


@sessions_bp.delete("/sessions/<session_id>/datasets/<name>")
@sessions_bp.post("/sessions/<session_id>/datasets/<name>/revoke")
def remove_dataset_access(session_id: str, name: str):
    from data_agent.session.source_revocation import revoke_dataset_version
    from data_agent.session.run_state import SessionBusy

    version_id = (request.get_json(silent=True) or {}).get("version_id")
    if not isinstance(version_id, str) or not version_id:
        return jsonify({"error": "须指定要删除或撤权的数据版本。"}), 400
    manager = current_app.config["agent_manager"]
    try:
        with manager.runs.hold_idle_session(session_id):
            revoke_dataset_version(session_id, name, version_id, delete=request.method == "DELETE")
            manager.remove(session_id)
    except (LookupError, FileNotFoundError):
        return jsonify({"error": "指定数据版本不存在或已换版。"}), 404
    except SessionBusy as exc:
        return jsonify({"error": str(exc)}), 409
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"version_id": version_id, "access": "revoked"})


# ── Branch (P1-03) ──────────────────────────────────────────
#
# Going back and trying something else is a session branch, not a rollback of
# business state. branch_session inherits the chat only; analysis authority,
# datasets, confirmations, receipts and accepted answers belong to the new
# session and are not copied from the parent. That is what makes "A, continue,
# branch, B" use only the history that is still valid.


@sessions_bp.post("/sessions/<session_id>/branch")
def create_branch(session_id: str):
    from data_agent.session.history import branch_session
    data = request.get_json(silent=True) or {}
    name = data.get("branch_name") or ""
    if not isinstance(name, str):
        return jsonify({"error": "branch_name 须为字符串。"}), 400
    through_round = data.get("through_round")
    if through_round is not None and (type(through_round) is not int or through_round < 0):
        return jsonify({"error": "through_round 须为非负整数轮次。"}), 400
    runs = getattr(current_app.config["agent_manager"], "runs", None)
    if runs is not None:
        run = runs.snapshot(session_id)
        if run.get("status") in {"running", "cancelling", "unknown"}:
            return jsonify({"error": "session_busy", "run_state": run,
                            "message": "会话仍在执行、停止中或运行状态未确定，未创建分支。"}), 409
    result = branch_session(session_id, name, through_round=through_round)
    if not result.get("success"):
        return jsonify(result), 409 if result.get("error_type") == "session_busy" else 400
    return jsonify(result)


@sessions_bp.get("/sessions/<session_id>/branches")
def list_session_branches(session_id: str):
    from data_agent.session.history import list_branches
    return jsonify({"branches": list_branches(session_id)})


# ── Rewind ──────────────────────────────────────────────────


@sessions_bp.get("/sessions/<session_id>/rewind-info")
def rewind_info(session_id: str):
    """Return conversation rounds for rewind UI."""
    snapshot = load_canonical_history(session_id)
    if not snapshot.message_count:
        return jsonify({"error":"Session not found"}), 404
    try:
        rounds = branch_rounds(snapshot.messages, session_id)
    except (ValueError, OSError, KeyError, TypeError):
        return jsonify({"error": "branch_source_unavailable", "message": "无法读取原会话归档。"}), 409
    result = []
    for i, rnd in enumerate(rounds):
        user_text = ""
        assistant_summary = ""
        for msg in rnd:
            role = msg.get("role", "")
            if role == "user" and not (msg.get("confirmation_request_id") or isinstance(msg.get("confirmation_display"),dict)):
                content = msg.get("content", "")
                user_text = content[:100] if isinstance(content, str) else "(non-text)"
            elif role == "assistant" and not assistant_summary:
                content = msg.get("content", "")
                if isinstance(content, str) and content.strip():
                    assistant_summary = content[:80]

        result.append({
            "round": i + 1,
            "message_count": len(rnd),
            "user_text": user_text,
            "assistant_summary": assistant_summary,
        })

    return jsonify({"rounds": result, "total_messages": sum(map(len, rounds))})






def _analysis_summary_payload(state) -> dict:
    pending = [c for c in state.pending_confirmations if c.get("status") == "pending"]
    return {
        "summary": {
            "stage": state.stage,
            "data_state": state.data_state,
            "requirements": len(state.data_requirements),
            "has_spec": bool(state.analysis_spec),
            "evidence_records": len(state.evidence_records),
            "insight_records": len(state.insight_records),
            "pending_confirmations": 0,
            "workflow_notes": len(pending),
            "recommended_paths": len(state.last_recommended_paths),
        },
    }


@sessions_bp.get("/sessions/<session_id>/analysis")
def get_analysis_state(session_id: str):
    """Return progress counts; formal evidence is owned by the accepted reply."""
    if session_is_deleted(session_id):
        return jsonify({"error": "Session not found"}), 404
    from data_agent.agent.analysis_state import load_analysis_state

    manager = current_app.config.get("agent_manager")
    loop = manager.get(session_id) if manager is not None else None
    saved_state = load_analysis_state(session_id)
    state = loop.context.analysis_state if loop is not None else saved_state
    view = _analysis_summary_payload(state)
    runs = getattr(manager, 'runs', None)
    active = runs.snapshot(session_id) if runs is not None else {}
    if loop is not None and loop.context.session_id == session_id and active.get('status') == 'running':
        from data_agent.agent.context import use_agent_context
        from data_agent.agent.request_context import current_request_root
        from data_agent.agent.publication.products import current_request_products
        root = current_request_root(state, load_canonical_history(session_id).messages)
        if root is not None and getattr(loop, '_web_inflight_product_owner', None) == (
                active['turn_id'], root['source_message_ref']):
            with use_agent_context(loop.context):
                results = current_request_products(loop.context, root, getattr(loop, '_inflight_product_owners', None))
            if runs.snapshot(session_id) == active:
                view['inflight_revision'] = {'turn_id': active['turn_id'], 'version': active.get('product_revision', 0)}
                content = '\n\n'.join(row['reply_content'] for row in results if row.get('reply_content'))
                if content:
                    view['inflight_reply'] = {'turn_id': active['turn_id'], 'content': content}
                    charts = [a for row in results for a in row.get('reply_artifacts', ())]
                    if charts:
                        view['inflight_reply']['artifacts'] = charts
    return jsonify(view)




@sessions_bp.post("/sessions/<session_id>/analysis/reset")
def reset_session_analysis_state(session_id: str):
    """Reset analysis state without deleting conversation, datasets, or artifacts."""
    if session_is_deleted(session_id):
        return jsonify({"error": "Session not found"}), 404
    from data_agent.agent.analysis_state import load_analysis_state, reset_analysis_state

    project_name = load_analysis_state(session_id).project_name
    state = reset_analysis_state(session_id, project_name=project_name)
    return jsonify(_analysis_summary_payload(state))


# ── Session Artifacts ───────────────────────────────────────


@sessions_bp.get("/sessions/<session_id>/artifacts-list")
def session_artifacts(session_id: str):
    """List artifacts for a specific session."""
    from data_agent.session.public_messages import public_artifacts
    loop=current_app.config['agent_manager'].get(session_id)
    return jsonify(public_artifacts(session_id,context=loop.context if loop else None))


@sessions_bp.delete("/sessions/<session_id>/artifacts/<artifact_id>")
def remove_artifact(session_id: str, artifact_id: str):
    """Delete the selected stable identity, never a filtered list position."""
    if session_is_deleted(session_id):
        return jsonify({"error": "Session not found"}), 404
    try:
        ok = delete_artifact(session_id, artifact_id)
    except (ValueError,OSError,KeyError,TypeError):
        return jsonify({'error':'Artifact identity is unavailable or changed'}),409
    if not ok:
        return jsonify({"error": "Artifact not found"}), 404
    return jsonify({"deleted": True})
