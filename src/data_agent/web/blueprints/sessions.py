"""Session CRUD, rewind, and export endpoints."""

from __future__ import annotations

import json
from pathlib import Path

from flask import Blueprint, Response, current_app, jsonify, request, send_file

from data_agent.session.history import (
    CanonicalHistoryConflict,
    delete_artifact,
    list_artifacts,
    list_sessions,
    load_session,
    load_canonical_history,
    save_session,
    delete_session,
    _session_dir,
)

sessions_bp = Blueprint("sessions", __name__)


@sessions_bp.get("/sessions")
def get_sessions():
    project_name = request.args.get("project_name", "")
    return jsonify(list_sessions(project_name=project_name))


@sessions_bp.get("/sessions/<session_id>")
def get_session(session_id: str):
    data = load_session(session_id)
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
    try:
        data["messages"] = public_messages(data.get("messages", []), session_id, include_accepted_artifacts=True)
    except (ValueError, KeyError, TypeError):
        return jsonify({"error": "正式答复的正文或身份暂不可核，未展示该会话。"}), 409

    return jsonify(data)


@sessions_bp.post("/sessions/<session_id>/export-reply")
def export_reply(session_id: str):
    """Export only a persisted assistant reply and its own validated charts."""
    from data_agent.tools.report import export_assistant_reply
    body = request.get_json(force=True)
    result = export_assistant_reply(session_id, body.get("content"), body.get("format", "markdown"), reply_id=body.get("reply_id", ""))
    return jsonify(result), (400 if result.get("error") else 200)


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


# ── Rewind ──────────────────────────────────────────────────


def _get_rounds(messages: list[dict]) -> list[dict]:
    """Group messages into conversation rounds for rewind UI."""
    rounds = []
    current = []
    for msg in messages:
        control = bool(msg.get('confirmation_request_id') or isinstance(msg.get('confirmation_display'),dict))
        if msg.get("role") == "user" and not control and current:
            rounds.append(current)
            current = [msg]
        else:
            current.append(msg)
    if current:
        rounds.append(current)
    return rounds


@sessions_bp.get("/sessions/<session_id>/rewind-info")
def rewind_info(session_id: str):
    """Return conversation rounds for rewind UI."""
    from data_agent.session.public_messages import _expanded_public_history
    snapshot = load_canonical_history(session_id)
    if not snapshot.message_count:
        return jsonify({"error":"Session not found"}), 404
    messages = _expanded_public_history(snapshot.messages, session_id, strict=True)

    rounds = _get_rounds(messages)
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

    return jsonify({"rounds": result, "total_messages": len(messages)})


@sessions_bp.post("/sessions/<session_id>/rewind")
def rewind_session(session_id: str):
    """Rewind session to the state before a specific round.

    Removes the selected round and all subsequent rounds, returning
    the user message from that round so the caller can populate an
    input for re-editing (ChatGPT/Claude style).
    """
    from contextlib import ExitStack
    from data_agent.agent.confirmation.service import _session_lock
    from data_agent.config import get_config
    from data_agent.session.history import _history_lock
    from data_agent.web.run_state import ACTIVE

    data = request.get_json(force=True)
    round_num = data.get("round")
    if type(round_num) is not int or round_num < 1:
        return jsonify({"error":"Invalid round number"}), 400
    manager = current_app.config["agent_manager"]
    runs = getattr(manager, 'runs', None)
    # begin/finish, native tools, confirmation commands and history CAS keep
    # their existing owners. Hold them across this one idle-session edit.
    with ExitStack() as locks:
        if runs is not None:
            locks.enter_context(runs._lock)
            run = runs.snapshot(session_id)
            if run.get('status') in ACTIVE | {'unknown'}:
                return jsonify({'error':'session_busy', 'run_state':run,
                    'message':'会话仍在执行、停止中或运行状态未确定，未回退。'}), 409
        loop = manager.get(session_id)
        if loop is not None and getattr(loop, '_tool_lock', None) is not None:
            locks.enter_context(loop._tool_lock)
        locks.enter_context(_session_lock(get_config().sessions_resolved, session_id))
        locks.enter_context(_history_lock)
        try:
            return _rewind_idle_session(session_id, round_num, loop, runs=runs)
        except CanonicalHistoryConflict:
            return jsonify({'error':'canonical_history_conflict',
                'message':'回退期间会话已有新消息，已保留最新历史。'}), 409
        except (OSError, ValueError) as error:
            current_app.logger.exception('Rewind transaction failed for %s', session_id)
            return jsonify({'error':'rewind_state_transaction',
                'message':'回退未完成，已保留回退前的历史与业务状态。'}), 409


def _rewind_idle_session(session_id, round_num, loop, *, runs=None):
    from datetime import datetime
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.public_messages import _expanded_public_history
    from data_agent.utils.atomic_files import rollback_atomic_writes, write_text_atomic, write_bytes_atomic

    snapshot = load_canonical_history(session_id)
    if not snapshot.message_count:
        return jsonify({'error':'Session not found'}), 404
    messages = _expanded_public_history(snapshot.messages, session_id, strict=True)
    rounds = _get_rounds(messages)
    if round_num > len(rounds):
        return jsonify({'error':f'Round {round_num} exceeds total rounds ({len(rounds)})'}), 400
    target = next((m.get('content', '') for m in rounds[round_num - 1] if m.get('role') == 'user'), '')
    truncated = messages[:sum(len(r) for r in rounds[:round_num - 1])]
    removed = len(messages) - len(truncated)
    state = load_analysis_state(session_id)
    from copy import deepcopy
    previous = deepcopy(state.to_dict())
    previous_run = runs.snapshot(session_id) if runs is not None else {}
    state.rewind_requests(truncated, messages)
    ts = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    path = _session_dir(session_id) / 'rewind_snapshots' / f'rewind_{ts}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    import hashlib
    history_originals = {}
    for name in ('conversation.json','conversation.jsonl','meta.json'):
        original_path = _session_dir(session_id) / name
        if original_path.exists():
            raw = original_path.read_bytes()
            archived = path.parent / (path.stem + '-' + name)
            history_originals[name] = (archived, raw, 'sha256:'+hashlib.sha256(raw).hexdigest())
    loop_before = dict(vars(loop)) if loop is not None else None
    context_before = ({key:getattr(loop.context,key) for key in
        ('analysis_state','turn_state','publication_read','turn_receipt_ids','turn_requirement_ids','requirement_revision')}
        if loop is not None else None)
    scope_before = getattr(loop.context, 'workspace_scope', None) if loop is not None else None
    try:
        with rollback_atomic_writes():
            for archived,raw,sha in history_originals.values():
                write_bytes_atomic(archived,raw)
                if archived.read_bytes()!=raw:
                    raise OSError('Original canonical history could not be archived exactly')
            write_text_atomic(path, json.dumps({'messages':snapshot.messages, 'analysis_state':previous,
                'history_originals':{name:{'path':'rewind_snapshots/'+value[0].name,'sha256':value[2]}
                    for name,value in history_originals.items()},
                'history_revision':snapshot.revision, 'history_sha256':snapshot.sha256,
                'run_state':previous_run, 'rewound_at':ts}, ensure_ascii=False, indent=2))
            save_session(truncated, session_id, merge_protect=False,
                expected_history_revision=snapshot.revision, expected_history_sha256=snapshot.sha256,
                index_evidence=False)
            state.save(archive_current=True)
            written = load_canonical_history(session_id)
            from data_agent.session.history import _history_sha256
            if written.sha256 != _history_sha256(truncated):
                raise OSError('Rewound canonical history differs from the retained prefix')
            cold = load_analysis_state(session_id)
            if cold.to_dict() != state.to_dict():
                raise OSError('Rewound business state differs after cold readback')
            if runs is not None and previous_run:
                runs._write(session_id, {'turn_id':'', 'status':'idle', 'reason':'history_rewound',
                    'history_revision':written.revision})
            if loop is not None:
                loop.context.analysis_state = state
                loop.messages = written.messages
                if callable(getattr(loop, '_reset_turn_tracking', None)):
                    loop._reset_turn_tracking()
                    loop.context.turn_state = None
                    loop.context.publication_read = None
                    loop.context.requirement_revision = state.requirement_revision
                    loop._current_uploads = {}
                    loop._publication_request_source = {}
                    loop._publication_request_view = {}
                    loop._publication_terminal_products = {}
                    loop._publication_terminal_requirements = []
                    from data_agent.agent.compact import CompactState
                    loop._compact_state = CompactState()
                loop._last_jsonl_idx = len(written.messages)
                loop.invalidate_prompt_cache()
    except BaseException:
        if loop is not None:
            loop.__dict__.clear()
            loop.__dict__.update(loop_before)
            for key,value in context_before.items():
                setattr(loop.context,key,value)
            if scope_before is not None and callable(getattr(loop, '_AgentLoop__context_operation', None)):
                loop._AgentLoop__context_operation('bind_dispatch', scope_before)
        raise
    from data_agent.session.history import _try_index_session_evidence
    _try_index_session_evidence(session_id)
    return jsonify({'message':f'Rewound to before round {round_num}, removed {removed} messages',
        'removed':removed, 'round':round_num, 'user_message':target if isinstance(target,str) else '',
        'history_revision':written.revision})


# ── Export ──────────────────────────────────────────────────


@sessions_bp.get("/sessions/<session_id>/export")
def export_session(session_id: str):
    """Export session analysis results as HTML or Markdown file."""
    from data_agent.tools.report import export_session_history
    fmt = request.args.get("format", "html").lower()
    if not load_session(session_id):
        return jsonify({"error":"Session not found"}), 404
    result = export_session_history(session_id,format=fmt)
    return jsonify(result), (400 if result.get("error_type") == "unsupported_export_format" else 500 if result.get("error") else 200)


def _analysis_state_payload(state) -> dict:
    from data_agent.web.event_bus import _json_safe
    pending = [c for c in state.pending_confirmations if c.get("status") == "pending"]
    return {
        "state": _json_safe(state.to_dict()),
        "summary": {
            "goal": state.goal,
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
    """Return the session-scoped analysis state for Web workbench panels."""
    from data_agent.agent.analysis_state import load_analysis_state

    state = load_analysis_state(session_id)
    return jsonify(_analysis_state_payload(state))


@sessions_bp.get("/sessions/<session_id>/trust")
def get_session_trust_view(session_id: str):
    """Return the bounded, read-only Workbench view for a session."""
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.trust_view import build_trust_view
    from data_agent.config import get_config

    state_path = get_config().sessions_resolved / session_id / "analysis_state.json"
    state = load_analysis_state(session_id) if state_path.exists() else None
    # Use only an existing same-session owner; never create a fake cold owner.
    manager = current_app.config.get("agent_manager")
    loop = manager.get(session_id) if manager is not None else None
    runs = getattr(manager, 'runs', None)
    active = runs.snapshot(session_id) if runs is not None else {}
    root = None
    if state is not None and active.get('status') == 'running':
        from data_agent.agent.request_context import current_request_root
        from data_agent.session.history import load_canonical_history
        root = current_request_root(state, load_canonical_history(session_id).messages)
        if root is not None and getattr(loop, '_web_inflight_product_owner', None) != (
                active['turn_id'], root['source_message_ref']):
            root = None
    if loop is not None and loop.context.session_id == session_id:
        from data_agent.agent.context import use_agent_context
        with use_agent_context(loop.context):
            view = build_trust_view(state, session_id=session_id, current_request=root)
    else:
        view = build_trust_view(state, session_id=session_id, current_request=root)
    if root is not None and runs.snapshot(session_id) == active:
        view['inflight_revision'] = {'turn_id': active['turn_id'], 'version': active.get('product_revision', 0)}
        results = view['workbench'].get('current_results', [])
        content = '\n\n'.join(row['reply_content'] for row in results if row.get('reply_content'))
        if content:
            view['inflight_reply'] = {'turn_id': active['turn_id'], 'content': content}
            charts = [a for row in results for a in row.get('reply_artifacts', [])]
            if charts:
                view['inflight_reply']['artifacts'] = charts
    return jsonify(view)


@sessions_bp.post("/sessions/<session_id>/analysis/reset")
def reset_session_analysis_state(session_id: str):
    """Reset analysis state without deleting conversation, datasets, or artifacts."""
    from data_agent.agent.analysis_state import load_analysis_state, reset_analysis_state

    project_name = load_analysis_state(session_id).project_name
    state = reset_analysis_state(session_id, project_name=project_name)
    return jsonify(_analysis_state_payload(state))


# ── Session Artifacts ───────────────────────────────────────


@sessions_bp.get("/sessions/<session_id>/artifacts-list")
def session_artifacts(session_id: str):
    """List artifacts for a specific session."""
    return jsonify(list_artifacts(session_id))


@sessions_bp.delete("/sessions/<session_id>/artifacts/<int:artifact_index>")
def remove_artifact(session_id: str, artifact_index: int):
    """Delete an artifact by its index in the session's manifest."""
    ok = delete_artifact(session_id, artifact_index)
    if not ok:
        return jsonify({"error": "Artifact not found"}), 404
    return jsonify({"deleted": True})
