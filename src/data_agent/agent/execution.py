"""Settle physical executions for all Loop entry points."""

from datetime import datetime, timezone
import uuid

from data_agent.session.public_messages import PUBLIC_EXECUTION_FAILURE, stop_notice
from data_agent.session.run_state import StaleRun, session_runs


class TurnExecution:
    def __init__(self, loop, runs, state):
        self.loop = loop
        self.runs = runs
        self.request_id = state["request_id"]
        self.turn_id = state["turn_id"]
        self.status = "completed"
        self.stop = None
        self.errors = []
        self.replay_reply_id = ""
        self.finished = False
        self.rejection = None
        self.replay = state if state["status"] == "completed" else None

    @classmethod
    def begin(cls, loop, *, runs=session_runs, request_id=None, retry=False):
        turn_id = f"t_{uuid.uuid4().hex}"
        state = runs.begin(loop.session_id, turn_id, request_id=request_id, prepare=loop.clear_interrupt, retry=retry)
        return cls(loop, runs, state)

    def replay_body(self):
        from data_agent.session.public_messages import public_reply

        reply = public_reply(self.loop.session_id, self.replay["reply_id"])
        if not reply or reply.get("answer_id") not in {None, self.replay["answer_id"]}:
            raise StaleRun("The committed reply is unavailable.")
        return reply["content"]

    def __enter__(self):
        self.loop._execution_attempt = self
        return self

    def __exit__(self, exc_type, exc, traceback):
        try:
            if exc is not None and isinstance(exc, Exception):
                self.errors.append(str(exc))
                self.status = "failed"
            if not self.finished:
                self.finish()
        finally:
            if getattr(self.loop, "_execution_attempt", None) is self:
                self.loop._execution_attempt = None

    def observe(self, event):
        kind = event["type"]
        if kind == "_execution_stopped":
            self.stop = (event["code"], event.get("tool_name"))
        elif kind == "error":
            self.status = "failed"
            if event.get("code") == "confirmation_rejected":
                self.rejection = event["code"]
            else:
                self.errors.append(str(event["message"]))
            event = {**event, "public_message": self.error_message()}
        elif kind == "suspended":
            self.status = "suspended"
        elif event.get("reply_id") and kind == "text_delta":
            self.replay_reply_id = event["reply_id"]
        return event

    def error_message(self):
        if self.stop:
            return stop_notice(self.stop[0], tool_name=self.stop[1]) + "。"
        return PUBLIC_EXECUTION_FAILURE

    def completed_state(self, answer_id, **details):
        return {"session_id": self.loop.session_id, "turn_id": self.turn_id, "request_id": self.request_id,
                "answer_id": answer_id, "status": "completed",
                "updated_at": datetime.now(timezone.utc).isoformat(), **details}

    def finish(self, *, reason=None):
        reason = reason or self.rejection
        loop = self.loop
        sid = loop.session_id
        durable = self.runs.snapshot(sid)
        if durable.get("turn_id") != self.turn_id or durable.get("request_id") != self.request_id:
            raise StaleRun("The execution no longer owns terminal settlement.")
        self.finished = True
        if durable.get("status") == "completed" and durable.get("answer_id"):
            return self.runs.finish(sid, self.turn_id, "completed")

        if loop._interrupt_event.is_set():
            self.status = "cancelled"
        elif self.status == "completed" and not self.replay_reply_id:
            self.status = "failed"
        if self.status == "failed":
            notice = ("**执行停止：** " + self.error_message().removesuffix("。") + "，未生成可交付的正式答复。"
                      if self.stop else "**执行失败：** " + PUBLIC_EXECUTION_FAILURE)
        elif self.status == "cancelled":
            notice = "**已停止：** 本轮执行已取消，未完成的分析不代表有效结论。"
        else:
            notice = ""
        if self.status == "failed" and self.errors:
            loop.messages.append({"role": "system", "content": "本轮执行失败，内部诊断已记录。",
                "execution_internal": True, "execution_error": {"turn_id": self.turn_id, "messages": self.errors}})
        if notice and reason is None:
            loop.messages.append({"role": "assistant", "content": notice, "execution_turn_id": self.turn_id})
        details = {"notice": notice}
        if self.replay_reply_id:
            from data_agent.session.history import load_reply_records

            owner = next((message for message in load_reply_records(sid, self.replay_reply_id)
                          if message.get("answer_ref")), None)
            if owner is None:
                return self.runs.finish(sid, self.turn_id, "unknown", reason="committed_reply_unavailable")
            details.update(reply_id=self.replay_reply_id, answer_id=owner["answer_id"])
        if reason:
            details["reason"] = reason
        try:
            if not self.replay_reply_id and reason is None:
                loop._auto_save()
                if notice:
                    details["reply_id"] = loop.messages[-1].get("reply_id")
        except Exception:
            return self.runs.finish(sid, self.turn_id, "unknown",
                notice="执行状态无法完整保存，请勿将本轮视为分析完成。", reason="terminal_save_failed")
        return self.runs.finish(sid, self.turn_id, self.status, **details)

    def stream(self, events):
        from data_agent.llm.request_policy import close_stream

        if self.replay:
            yield {"type": "text_delta", "text": self.replay_body(), "reply_id": self.replay["reply_id"]}
            yield {"type": "_turn_end", "run_state": self.replay}
            return
        with self:
            try:
                for event in events:
                    yield self.observe(event)
            except GeneratorExit:
                if self.status == "completed":
                    self.status = "failed"
                raise
            except StaleRun:
                raise
            except Exception as exc:
                yield self.observe({"type": "error", "message": str(exc)})
            finally:
                close_stream(events)
            state = self.finish()
        yield {"type": "_turn_end", "run_state": state}
