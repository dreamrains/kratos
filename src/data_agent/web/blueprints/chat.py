"""Chat SSE streaming endpoint — core of the Web API."""

from __future__ import annotations

from data_agent.agent.confirmation import runtime as confirmation_runtime

import json
import threading

from flask import Blueprint, Response, current_app, jsonify, request

from data_agent.session.public_messages import PUBLIC_EXECUTION_FAILURE
from data_agent.session.run_state import SessionBusy, StaleRun, bind_client_request, session_runs
from data_agent.web.event_bus import SSEEvent, EventQueue

chat_bp = Blueprint("chat", __name__)


def _token_usage(loop) -> dict | None:
    from data_agent.config import get_config
    from data_agent.llm.request_policy import request_budget_status
    return request_budget_status(get_config(), loop.messages, getattr(loop,"_request_budget_estimate",None))


def _feed_events(eq: EventQueue, loop, turn_id: str, gen, runs=None):
    """Drain a stream_turn/resume generator into the EventQueue (runs in background thread)."""
    def _pct_payload():
        return _token_usage(loop) or {}

    def emit_terminal(state):
        from data_agent.session.public_messages import public_reply
        from data_agent.web.reply_presentation import accepted_reply_presentation

        reply = {}
        artifacts = placements = None
        if reply_id := state.get("reply_id"):
            reply = public_reply(loop.session_id, reply_id)
            if reply.get("answer_ref"):
                artifacts, placements = accepted_reply_presentation(reply, loop.session_id)
        eq.put(SSEEvent("turn_end", {
            "session_id": loop.session_id, "turn_id": turn_id, "reply_id": reply.get("reply_id"),
            "reply_content": reply.get("content"), "reply_artifacts": artifacts, "reply_placements": placements,
            "answer_id": reply.get("answer_id"), "status": state["status"], "run_state": state,
            "execution_notice": state.get("notice", ""), **_pct_payload(),
        }))

    labels = {}
    try:
        for event in gen:
            etype = event["type"]
            if etype == "llm_call_start":
                eq.put(SSEEvent("llm_call_start", {"round": event["round"], "purpose": event.get("purpose", "main"), "turn_id": turn_id, **_pct_payload()}))
            elif etype == "tool_call":
                label = event.get('progress_label', event['name'])
                labels[event['tool_call_id']] = label
                if runs is not None:
                    runs.progress(loop.session_id,turn_id,'正在处理：'+label)
                eq.put(SSEEvent("tool_call", {
                    "tool_call_id": event["tool_call_id"],
                    "name": event["name"],
                    "round": event["round"],
                    "progress_label": label, "turn_id": turn_id,
                }))
            elif etype == "tool_result":
                result = event.get('web')
                if result and result.get('files'):
                    from data_agent.web.reply_presentation import tool_delivery_summary
                    result = {**result, 'summary': tool_delivery_summary(result['summary'], result['files'], loop.session_id)}
                if runs is not None:
                    failed = (result or {}).get('status')=='failed'
                    runs.progress(loop.session_id,turn_id,('未完成：' if failed else '已处理：')+
                        labels.get(event['tool_call_id'],event['name'])+'；正在整理已取得的结果。')
                eq.put(SSEEvent("tool_result", {
                    "tool_call_id": event["tool_call_id"],
                    "name": event["name"],
                    "web": result,
                    "duration_ms": event.get("duration_ms"), "turn_id": turn_id,
                }))
            elif etype == "products_changed":
                original = next((m['request_id'] for m in reversed(loop.messages)
                                 if m.get('role') == 'user' and m.get('request_id')), None)
                loop._web_inflight_product_owner = (turn_id, original)
                if runs is not None:
                    runs.products_changed(loop.session_id, turn_id)
                eq.put(SSEEvent("products_changed", {"session_id": loop.session_id,
                    "turn_id": turn_id}))
            elif etype == "tool_issue":
                # Recoverable call rejection is progress, not a durable run end.
                eq.put(SSEEvent("tool_issue", {"tool_call_id": event.get("tool_call_id"),
                    "name": event.get("name"), "code": event.get("issue", {}).get("code")}))
            elif etype == "text_delta":
                eq.put(SSEEvent("text_delta", {"text": event["text"], "turn_id": event.get("turn_id") or turn_id}))
            elif etype == "_turn_end":
                emit_terminal(event["run_state"])
            elif etype == "suspended":
                eq.put(SSEEvent("suspended", {
                    "confirmation_id": event.get("confirmation_id") or event["suspension_id"],
                    "suspension_id": event["suspension_id"],
                    "version": event.get("version"),
                    "question": event["question"],
                    "options": event["options"],
                    "context": event["context"],
                    "multi_select": event.get("multi_select"),
                    "allow_free_text": event.get("allow_free_text"),
                    "confirmation_type": event.get("confirmation_type"),
                    "blocking_reason": event.get("blocking_reason"),
                    "related_spec_id": event.get("related_spec_id"),
                }))
            elif etype == "error":
                eq.put(SSEEvent("error", {"message": event.get("public_message", PUBLIC_EXECUTION_FAILURE)}))
    except StaleRun:
        return
    except Exception:
        eq.put(SSEEvent("error", {"message": PUBLIC_EXECUTION_FAILURE}))
        state = runs.snapshot(loop.session_id) if runs is not None else {}
        if state.get("turn_id") == turn_id:
            if state.get("status") == "completed" and state.get("answer_id"):
                eq.put(SSEEvent("turn_end", {"session_id": loop.session_id, "turn_id": turn_id,
                    "status": "completed", "run_state": state}))
            else:
                eq.put(SSEEvent("turn_end", {"session_id": loop.session_id, "turn_id": turn_id,
                    "status": "unknown", "execution_notice": "执行状态暂无法读取。"}))
    finally:
        from data_agent.llm.request_policy import close_stream
        try:
            close_stream(gen)
        finally:
            eq.close()


def _sse_response(eq: EventQueue) -> Response:
    return Response(
        eq.iter(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            # Connection framing belongs to the WSGI server. A hop-by-hop
            # keep-alive header here can conflict with its terminating frame.
            "X-Accel-Buffering": "no",
        },
    )


@chat_bp.post("/chat")
def chat():
    """SSE streaming chat endpoint."""
    data = request.get_json(force=True)
    message = data.get("message", "")
    session_id = data.get("session_id")
    model_id = data.get("model_id")
    upload_references = data.get("uploads", [])
    if "consultation_only" in data:
        return jsonify({"error": "请通过普通对话提交原问题。", "code": "retired_consultation_option"}), 422

    request_id = None
    if "request_key" in data:
        try:
            session_id, request_id = bind_client_request(data["request_key"], session_id=session_id, inputs={
                key: data[key] for key in ("message", "project_name", "model_id", "uploads") if key in data
            })
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 422
        except SessionBusy as exc:
            return jsonify({"error": str(exc)}), 409

    manager = current_app.config["agent_manager"]
    open_deferred = getattr(manager, "get_or_create_deferred", None)
    open_session = open_deferred or manager.get_or_create
    options={'session_id':session_id,'model_id':model_id}
    if 'project_name' in data:options['project_name']=data['project_name']
    try:
        agent_loop = open_session(**options)
    except ValueError as exc:
        return jsonify({'error':str(exc),'code':getattr(exc,'code','session_project')}),422

    eq = EventQueue()
    sid = agent_loop.session_id
    runs = getattr(manager, "runs", session_runs)
    try:
        execution = agent_loop.begin_execution(runs=runs, request_id=request_id)
    except SessionBusy as exc:
        return jsonify({"error": str(exc), "session_id": sid}), 409
    turn_id = execution.turn_id

    upload_turn_context = ""
    try:
        from data_agent.session.uploads import (
            UploadBindingError,
            bind_uploads_to_session,
            stage_bound_uploads,
        )

        if not execution.replay:
            restore = getattr(manager, "restore_deferred_workspace", None)
            if (upload_references or open_deferred is None) and restore is not None:
                restore(agent_loop)
            bound_uploads = bind_uploads_to_session(sid, upload_references)
            upload_turn_context = stage_bound_uploads(agent_loop, bound_uploads)
    except UploadBindingError as exc:
        execution.status = "failed"
        execution.finish(reason="upload_rejected")
        response = jsonify({"error": str(exc), "session_id": sid})
        response.status_code = 422
        response.headers["X-Data-Agent-Session-Id"] = sid
        return response
    except Exception:
        execution.status = "failed"
        execution.finish(reason="workspace_restore_failed")
        raise

    def run_in_thread():
        eq.put(SSEEvent("turn_start", {
            "session_id": sid,
            "turn_id": turn_id,
            **(_token_usage(agent_loop) or {}),
        }))
        stream_options = {"execution": execution}
        if upload_turn_context:
            stream_options["turn_context"] = upload_turn_context
        if open_deferred is not None and not upload_references:
            stream_options["prepare_execution"] = lambda: manager.restore_deferred_workspace(agent_loop)
        stream = agent_loop.stream_turn(message, **stream_options)
        _feed_events(eq, agent_loop, turn_id, stream, runs=runs)

    t = threading.Thread(target=run_in_thread, daemon=True)
    t.start()
    response = _sse_response(eq)
    # The client needs the durable id before it starts consuming the stream.
    # Keeping it in a response header makes pending-session migration robust
    # even when an intermediary coalesces the first SSE event.
    response.headers["X-Data-Agent-Session-Id"] = sid
    return response


@chat_bp.post("/chat/resume")
def resume_chat():
    """Resume a suspended turn after user answers ask_user_question."""
    data = request.get_json(force=True)
    session_id = str(data.get("session_id") or "").strip()
    confirmation_id = str(data.get("confirmation_id") or "").strip()
    expected_version = data.get("expected_version")
    idempotency_key = str(data.get("idempotency_key") or "").strip()
    user_response = data.get("user_response", "")

    if not confirmation_id:
        return jsonify({"error": "confirmation_id is required"}), 400
    if expected_version is None:
        return jsonify({"error": "expected_version is required"}), 400
    if not idempotency_key:
        return jsonify({"error": "idempotency_key is required"}), 400
    try:
        expected_version = int(expected_version)
    except (TypeError, ValueError):
        return jsonify({"error": "expected_version must be an integer"}), 400

    if not session_id:
        return jsonify({"error": f"Session {session_id} not found"}), 404
    manager = current_app.config["agent_manager"]
    agent_loop = manager.get(session_id)
    from data_agent.agent.publication.runtime import require_writable, ReadOnlySessionError
    try:
        require_writable(session_id)
    except ReadOnlySessionError as exc:
        return jsonify({"error": str(exc)}), 409
    if not agent_loop:
        from data_agent.session.history import load_session
        if not session_id or not load_session(session_id):
            return jsonify({"error": f"Session {session_id} not found"}), 404
        open_session = getattr(manager, "get_or_create_deferred", manager.get_or_create)
        agent_loop = open_session(session_id=session_id)

    try:
        confirmation_runtime.confirmation_service(agent_loop).get(agent_loop.session_id, confirmation_id)
    except KeyError:
        return jsonify({"error": f"runtime confirmation {confirmation_id} not found"}), 404

    eq = EventQueue()
    sid = agent_loop.session_id
    runs = getattr(manager, "runs", session_runs)
    try:
        execution = agent_loop.begin_execution(runs=runs, confirmation_id=confirmation_id)
    except SessionBusy as exc:
        return jsonify({"error": str(exc), "session_id": sid}), 409
    turn_id = execution.turn_id
    restore = getattr(manager, "restore_deferred_workspace", None)
    if restore is not None:
        try:
            restore(agent_loop)
        except Exception:
            execution.status = "failed"
            execution.finish(reason="workspace_restore_failed")
            raise

    def run_in_thread():
        eq.put(SSEEvent("turn_start", {
            "session_id": sid,
            "turn_id": turn_id,
            **(_token_usage(agent_loop) or {}),
        }))
        _feed_events(eq, agent_loop, turn_id,
                     agent_loop.resume_turn_streaming(
                         confirmation_id,
                         user_response,
                         expected_version=expected_version,
                         idempotency_key=idempotency_key,
                         execution=execution,
                     ), runs=runs)

    t = threading.Thread(target=run_in_thread, daemon=True)
    t.start()
    return _sse_response(eq)


@chat_bp.post("/chat/interrupt")
def interrupt_chat():
    """Request interrupt of the current turn."""
    data = request.get_json(force=True)
    session_id = data.get("session_id", "")
    target_turn = data.get("turn_id")

    manager = current_app.config["agent_manager"]
    agent_loop = manager.get(session_id)
    if not agent_loop:
        return jsonify({"error": f"Session {session_id} not found"}), 404

    return jsonify(manager.runs.request_stop(session_id, target_turn, agent_loop.request_interrupt))


@chat_bp.get("/models")
def list_models():
    """Return current model info and available model list."""
    from data_agent.config import get_config
    cfg = get_config()

    # Read recent models from sessions for a dynamic list
    recent_models = set()
    recent_models.add(cfg.model_id)
    try:
        from data_agent.session.history import _read_meta_file, _sessions_dir
        for d in _sessions_dir().iterdir():
            if not d.is_dir():
                continue
            model = _read_meta_file(d).get("model_id")
            if model:
                recent_models.add(model)
    except Exception:
        pass

    all_models = sorted(recent_models, key=lambda m: (m != cfg.model_id, m))

    return jsonify({
        "current": cfg.model_id,
        "api_base": cfg.api_base,
        "models": all_models,
    })


# ── Config ──────────────────────────────────────────────────


@chat_bp.get("/config")
def get_config_info():
    """Return current LLM config (key masked)."""
    from data_agent.config import get_config
    cfg = get_config()
    key = cfg.api_key or ""
    masked = ("*" * (len(key) - 4) + key[-4:]) if len(key) > 4 else "****" if key else ""
    return jsonify({
        "model_id": cfg.model_id,
        "api_base": cfg.api_base or "",
        "api_key_masked": masked,
        "has_key": bool(key),
        # C04/P5-11: the user's filled-in main-model effort. Empty means the
        # user set none, which must not be shown or stored as a default tier.
        "main_reasoning_effort": getattr(cfg, "main_reasoning_effort", ""),
        "reasoning_effort_values": ["low", "high", "max", "unsupported"],
    })


@chat_bp.post("/config")
def update_config_info():
    """Update LLM config at runtime and persist to .env."""
    data = request.get_json(force=True)
    from data_agent.config import update_runtime_config, persist_config_to_env
    allowed = ("model_id", "api_base", "api_key", "main_reasoning_effort")
    filtered = {k: v for k, v in data.items() if k in allowed}
    effort = filtered.get("main_reasoning_effort")
    if effort is not None and effort not in ("", "low", "high", "max", "unsupported"):
        return jsonify({"error": "推理强度只接受 low／high／max／unsupported，或留空表示未设置。"}), 400
    changed = update_runtime_config(filtered)
    if changed:
        persist_config_to_env(changed)
    return jsonify({"updated": list(changed.keys())})
