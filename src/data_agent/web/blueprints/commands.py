"""Slash command execution via chat message.

Commands are sent as regular chat messages (e.g. "/help") and processed
by the AgentLoop through its normal message handling pipeline.
"""

from flask import Blueprint, current_app, jsonify, request

commands_bp = Blueprint("commands", __name__)


@commands_bp.post("/commands/<name>")
def execute_command(name: str):
    """Execute a slash command by injecting it as a chat message."""
    data = request.get_json(silent=True) or {}
    session_id = data.get("session_id")
    args = data.get("args", "")

    if not session_id:
        return jsonify({"error": "session_id is required"}), 400

    manager = current_app.config["agent_manager"]
    agent_loop = manager.get(session_id)
    if not agent_loop:
        return jsonify({"error": f"Session {session_id} not found"}), 404

    command_text = f"/{name}"
    if args:
        command_text += f" {args}"

    # For web, commands are handled as regular chat input through the /api/chat endpoint.
    # This endpoint is a fallback for direct command invocation.
    return jsonify({
        "message": "Use /api/chat with the command as the message text.",
        "command": command_text,
    })


@commands_bp.post("/compact")
def compact_context():
    """Manually compact the conversation context for a session."""
    from data_agent.agent.compact import estimate_tokens
    from data_agent.agent.publication.runtime import is_read_only_session
    from data_agent.session.history import (
        CanonicalHistoryConflict,
        load_canonical_history,
        load_session,
    )

    data = request.get_json(silent=True) or {}
    session_id = data.get("session_id")
    focus = data.get("focus") or None

    if not session_id:
        return jsonify({"error": "session_id is required"}), 400

    manager = current_app.config["agent_manager"]
    agent_loop = manager.get(session_id)
    saved = load_session(session_id)
    if not agent_loop and not saved:
        return jsonify({"error": f"Session {session_id} not found"}), 404
    runs = getattr(manager, "runs", None)
    run = runs.snapshot(session_id) if runs is not None else {}
    if run.get("status") in {"running", "cancelling", "unknown"}:
        return jsonify({"error": "session_busy", "run_state": run,
                        "message": "会话仍在执行、停止中或运行状态未确定，未压缩上下文。"}), 409
    if is_read_only_session(saved):
        return jsonify({"error": "会话仅供读取，无法压缩上下文。", "error_type": "legacy_session_readonly"}), 409
    if not agent_loop:
        agent_loop = manager.get_or_create(session_id=session_id)

    snapshot = load_canonical_history(session_id)
    if snapshot.message_count == 0 and agent_loop.messages:
        return jsonify({
            "error": "canonical_history_unavailable",
            "message": "持久化会话历史不可用，未执行压缩。",
        }), 409

    before_tokens = estimate_tokens(snapshot.messages)

    if snapshot.message_count <= 10:
        return jsonify({
            "message": "对话历史较短，无需压缩。",
            "before_tokens": before_tokens,
            "after_tokens": before_tokens,
        })

    try:
        previous, compacted = agent_loop.compact_model_context(snapshot, focus=focus, token_threshold=0)
    except CanonicalHistoryConflict:
        return jsonify({
            "error": "canonical_history_conflict",
            "message": "压缩期间会话已有新消息，已放弃写回并保留最新历史。",
        }), 409

    before_tokens = estimate_tokens(previous)
    after_tokens = estimate_tokens(compacted)

    return jsonify({
        "message": f"上下文已压缩：{before_tokens} → {after_tokens} tokens（节省 {before_tokens - after_tokens}）"
            if compacted is not previous else "当前历史没有可独立压缩的完整早期轮次，已保留原对话。",
        "before_tokens": before_tokens,
        "after_tokens": after_tokens,
        "saved": before_tokens - after_tokens,
        "history_revision": snapshot.revision,
    })
