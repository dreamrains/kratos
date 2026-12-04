"""Chat SSE streaming endpoint — core of the Web API."""

from __future__ import annotations

from data_agent.agent.confirmation import runtime as confirmation_runtime

import json
import threading
import uuid

from flask import Blueprint, Response, current_app, jsonify, request

from data_agent.web.event_bus import SSEEvent, EventQueue

chat_bp = Blueprint("chat", __name__)
from data_agent.session.public_messages import PUBLIC_EXECUTION_FAILURE as _PUBLIC_EXECUTION_FAILURE
from data_agent.session.public_messages import stop_notice


def _token_usage(loop) -> dict | None:
    from data_agent.config import get_config
    from data_agent.llm.request_policy import request_budget_status
    return request_budget_status(get_config(), loop.messages, getattr(loop,"_request_budget_estimate",None))


def _restore_execution_workspace(manager, loop, turn_id, runs):
    restore = getattr(manager, "restore_deferred_workspace", None)
    if restore is not None:
        try:
            restore(loop)
        except Exception:
            if runs is not None:
                runs.finish(loop.session_id, turn_id, "failed", reason="workspace_restore_failed")
            raise


def _feed_events(eq: EventQueue, loop, turn_id: str, gen, runs=None):
    """Drain a stream_turn/resume generator into the EventQueue (runs in background thread)."""
    from data_agent.web.run_state import StaleRun
    def _pct_payload():
        tu = _token_usage(loop)
        return tu if tu else {}

    status = "completed"
    errors = []
    replay_reply_id = ""
    stop_code, stop_tool = "", None  # cause of a turn the host stopped

    def finish(terminal_status):
        notice = ""
        reply = {}
        reply_artifacts = None
        reply_placements = None
        def settle():
            nonlocal terminal_status, notice, reply, reply_artifacts, reply_placements
            from data_agent.llm.request_policy import close_stream
            close_stream(gen)
            durable = runs.snapshot(loop.session_id) if runs is not None else {}
            published = (durable.get("turn_id") == turn_id and durable.get("status") == "completed"
                         and durable.get("answer_id"))
            if published:
                terminal_status = "completed"
            notice = ""
            stopped = bool(stop_code) and (terminal_status == "failed" or published)
            if stopped and published:
                # The cause is public; provider text and diagnostics stay internal.
                # A delivered stop keeps the canonical reply equal to the answer body.
                # Its notice was saved with the committed answer: the live stream
                # shows the same persisted text a cold read shows.
                notice = durable.get("notice") or ""
            elif stopped:
                notice = "**执行停止：** " + stop_notice(stop_code, tool_name=stop_tool) + "，未生成可交付的正式答复。"
            elif terminal_status == "failed":
                notice = "**执行失败：** " + _PUBLIC_EXECUTION_FAILURE
            elif terminal_status == "cancelled":
                notice = "**已停止：** 本轮执行已取消，未完成的分析不代表有效结论。"
            if terminal_status == "failed" and errors:
                # Keep originals in the same canonical history for auditing,
                # separate from model content and every public projection.
                loop.messages.append({"role": "system", "content": "本轮执行失败，内部诊断已记录。",
                    "execution_internal": True, "execution_error": {"turn_id": turn_id, "messages": list(errors)}})
            if notice and not published:
                # One canonical message feeds live UI, history and exact evidence. Keep
                # lifecycle metadata out of provider-specific message schemas.
                messages = loop.messages
                if not messages or messages[-1].get("content") != notice:
                    messages.append({"role": "assistant", "content": notice})
            if not published:
                loop._auto_save()
            from data_agent.session.public_messages import assistant_replies
            from data_agent.web.reply_presentation import accepted_reply_presentation
            from data_agent.session.history import load_session
            snapshot = load_session(loop.session_id) or {}
            replies = assistant_replies(snapshot.get("messages", []), loop.session_id)
            saved_messages = snapshot.get("messages", [])
            last_user = max((i for i, msg in enumerate(saved_messages) if msg.get("role") == "user"), default=-1)
            has_current_reply = any(msg.get("role") == "assistant" for msg in saved_messages[last_user + 1:])
            reply = replies[-1] if replies and has_current_reply else {}
            accepted = getattr(loop, '_accepted_answer', None)
            analysis = getattr(getattr(loop, 'context', None), 'analysis_state', None)
            committed = [ref for ref in getattr(analysis, 'accepted_answers', ())
                         if accepted and ref.get('answer_id') == accepted['answer_id']]
            if published or committed:
                answer_id = durable["answer_id"] if published else accepted["answer_id"]
                owners = [item for item in replies if item.get('answer_id') == answer_id]
                if (len(owners) != 1 or accepted and owners[0]['content'] != accepted['body']
                        or not published and len(committed) != 1):
                    raise ValueError('The committed answer has no unique canonical public reply')
                reply = owners[0]
            if terminal_status == "completed" and replay_reply_id:
                owners = [item for item in replies if item["reply_id"] == replay_reply_id]
                if len(owners) != 1:
                    raise ValueError("Replayed accepted reply identity is not unique")
                reply = owners[0]
            if reply.get("answer_ref"):
                reply_artifacts, reply_placements = accepted_reply_presentation(reply, loop.session_id, replies)
            return terminal_status, {"notice": notice, **({"answer_id": reply["answer_id"]} if reply.get("answer_id") else {}),
                                     **({"execution_stopped": True} if published and durable.get("execution_stopped") else {})}
        if runs is not None:
            state = runs.finish(loop.session_id, turn_id, terminal_status, finalize=settle)
        else:
            settle()
            state = {}
        eq.put(SSEEvent("turn_end", {
            "session_id": loop.session_id, "turn_id": turn_id,
            "reply_id": reply.get("reply_id"), "reply_content": reply.get("content"),
            "reply_artifacts": reply_artifacts, "reply_placements": reply_placements,
            "answer_id": reply.get("answer_id"),
            "status": terminal_status, "run_state": state, "execution_notice": notice, **_pct_payload(),
        }))

    labels = {}
    if runs is not None:
        loop._web_publication_attempt = turn_id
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
                if event.get("reply_id"):
                    replay_reply_id = event["reply_id"]
                eq.put(SSEEvent("text_delta", {"text": event["text"], "turn_id": event.get("turn_id") or turn_id}))
            elif etype == "_execution_stopped":
                stop_code, stop_tool = event["code"], event.get("tool_name")
            elif etype == "_response":
                pass  # Internal event, skip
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
                finish("suspended")
                return
            elif etype == "error":
                status = "failed"
                errors.append(str(event["message"]))
                public_message = (stop_notice(stop_code, tool_name=stop_tool) + "。" if stop_code
                                  else _PUBLIC_EXECUTION_FAILURE)
                eq.put(SSEEvent("error", {"message": public_message}))
        if getattr(loop, "_interrupt_event", None) is not None and loop._interrupt_event.is_set():
            status = "cancelled"
        finish(status)
    except StaleRun:
        # This queue belongs to the old run. It cannot finalize history or
        # replace a later durable state. The original stream is closed below.
        return
    except Exception as exc:
        eq.put(SSEEvent("error", {"message": _PUBLIC_EXECUTION_FAILURE}))
        errors.append(str(exc))
        try:
            finish("failed")
        except Exception:
            # Persistence/teardown failure is not proof of a durable terminal.
            notice = "执行状态无法完整保存，请勿将本轮视为分析完成。"
            if runs is not None:
                try:
                    runs.finish(loop.session_id, turn_id, "unknown", reason=type(exc).__name__, notice=notice)
                except StaleRun:
                    return
            eq.put(SSEEvent("turn_end", {
                "session_id": loop.session_id, "turn_id": turn_id, "status": "unknown",
                "execution_notice": notice,
            }))
    finally:
        if getattr(loop, "_web_publication_attempt", None) == turn_id:
            loop._web_publication_attempt = None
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

    manager = current_app.config["agent_manager"]
    open_deferred = getattr(manager, "get_or_create_deferred", None) if upload_references == [] else None
    open_session = open_deferred or manager.get_or_create
    options={'session_id':session_id,'model_id':model_id}
    if 'project_name' in data:options['project_name']=data['project_name']
    try:
        agent_loop = open_session(**options)
    except ValueError as exc:
        return jsonify({'error':str(exc),'code':getattr(exc,'code','session_project')}),422

    turn_id = f"t_{uuid.uuid4().hex[:6]}"
    eq = EventQueue()
    sid = agent_loop.session_id
    from data_agent.web.run_state import SessionBusy
    runs = getattr(manager, "runs", None)
    try:
        if runs is not None:
            runs.begin(sid, turn_id, prepare=getattr(agent_loop, 'clear_interrupt', None))
        else:
            agent_loop.clear_interrupt()
        agent_loop._web_interrupt_prepared = True
    except SessionBusy as exc:
        return jsonify({"error": str(exc), "session_id": sid}), 409

    if open_deferred is None:
        _restore_execution_workspace(manager, agent_loop, turn_id, runs)
    upload_turn_context = ""
    try:
        from data_agent.session.uploads import (
            UploadBindingError,
            bind_uploads_to_session,
            stage_bound_uploads,
        )

        bound_uploads = bind_uploads_to_session(sid, upload_references)
        upload_turn_context = stage_bound_uploads(agent_loop, bound_uploads)
    except UploadBindingError as exc:
        if runs is not None:
            runs.finish(sid, turn_id, "failed", reason="upload_rejected")
        response = jsonify({"error": str(exc), "session_id": sid})
        response.status_code = 422
        response.headers["X-Data-Agent-Session-Id"] = sid
        return response

    def run_in_thread():
        eq.put(SSEEvent("turn_start", {
            "session_id": sid,
            "turn_id": turn_id,
            **(_token_usage(agent_loop) or {}),
        }))
        stream_options = {}
        if upload_turn_context:
            stream_options["turn_context"] = upload_turn_context
        if open_deferred is not None:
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
        agent_loop = manager.get_or_create(session_id=session_id)

    try:
        confirmation_runtime.confirmation_service(agent_loop).get(agent_loop.session_id, confirmation_id)
    except KeyError:
        return jsonify({"error": f"runtime confirmation {confirmation_id} not found"}), 404

    turn_id = f"t_{uuid.uuid4().hex[:6]}"
    eq = EventQueue()
    sid = agent_loop.session_id
    from data_agent.web.run_state import SessionBusy
    runs = getattr(manager, "runs", None)
    try:
        if runs is not None:
            runs.begin(sid, turn_id, prepare=getattr(agent_loop, 'clear_interrupt', None))
        else:
            agent_loop.clear_interrupt()
    except SessionBusy as exc:
        return jsonify({"error": str(exc), "session_id": sid}), 409

    _restore_execution_workspace(manager, agent_loop, turn_id, runs)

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
