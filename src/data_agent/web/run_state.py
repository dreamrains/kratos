"""Durable execution status; deliberately separate from analytical validity."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import threading

from data_agent.session.history import _session_dir
from data_agent.utils.atomic_files import replace_file


ACTIVE = {"running", "cancelling"}


class SessionBusy(RuntimeError):
    pass


class RunStates:
    def __init__(self):
        self._lock = threading.RLock()
        self._active = {}

    def _read(self, sid):
        path = _session_dir(sid) / "run_state.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def _write(self, sid, state):
        path = _session_dir(sid) / "run_state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        state = {**state, "session_id": sid, "updated_at": datetime.now(timezone.utc).isoformat()}
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        replace_file(temporary, path)
        return state

    def snapshot(self, sid):
        with self._lock:
            state = self._active.get(sid) or self._read(sid)
            if state.get("status") in ACTIVE and sid not in self._active:
                # Snapshot after a server restart must never claim success.
                # The owning runtime is gone: heal the stale file too, or the
                # disk keeps claiming "running" forever (the process died
                # mid-turn) and misleads any file-level reader.
                from data_agent.session.history import load_session
                from data_agent.session.task_manager import task_manager
                saved = load_session(sid) or {}
                task_manager.finish_execution(sid, saved.get('project_name',''), status='unknown',
                                              step_ids=state.get('owned_step_ids'))
                state = self._write(sid, {**state, "status": "unknown", "reason": "runtime_restarted"})
            return {key: value for key, value in state.items() if key != 'owned_step_ids'}

    def begin(self, sid, turn_id, *, prepare=None):
        with self._lock:
            if sid in self._active:
                raise SessionBusy("该会话仍在执行或停止中，请等待执行结束。")
            if prepare is not None:
                prepare()
            state = self._write(sid, {"turn_id": turn_id, "status": "running", "owned_step_ids": []})
            self._active[sid] = state
            return state

    def admit_step(self, sid, turn_id, step_id):
        """Persist the existing run's ownership before its native action executes."""
        with self._lock:
            current = self._active.get(sid)
            if not current or current['turn_id'] != turn_id or current['status'] != 'running':
                raise SessionBusy("原执行已离开当前运行。")
            ids = current.get('owned_step_ids', [])
            if step_id not in ids:
                self._active[sid] = self._write(sid, {**current, 'owned_step_ids': [*ids, step_id]})

    def request_stop(self, sid, target_turn, interrupt):
        """Select and interrupt one run under the begin/finish ownership lock."""
        with self._lock:
            state = self._active.get(sid)
            if target_turn and (not state or state['turn_id'] != target_turn):
                return {'status': 'stale', 'run_state': self.snapshot(sid)}
            # Identity-free clients retain the existing session stop semantics.
            if state:
                self._active[sid] = self._write(sid, {**state, 'status': 'cancelling'})
            interrupt()
            return {'status': 'cancelling', 'run_state': self.snapshot(sid)}

    def products_changed(self, sid, turn_id):
        with self._lock:
            state = self._active.get(sid)
            if state and state.get('turn_id') == turn_id and state.get('status') == 'running':
                state['product_revision'] = state.get('product_revision', 0) + 1

    def progress(self, sid, turn_id, message):
        with self._lock:
            state = self._active.get(sid)
            if state and state.get('turn_id')==turn_id and state.get('status')=='running':
                state['progress_message'] = message

    def finish(self, sid, turn_id, status, **details):
        with self._lock:
            state = self._active.get(sid)
            if state and state["turn_id"] != turn_id:
                raise RuntimeError("stale turn cannot finish the current run")
            final = self._write(sid, {"turn_id": turn_id, "status": status, **details})
            self._active.pop(sid, None)
            return final
