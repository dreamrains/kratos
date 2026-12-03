"""Durable execution status; deliberately separate from analytical validity."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import threading

from data_agent.session.history import _session_dir, _session_location
from data_agent.utils.atomic_files import write_text_atomic


ACTIVE = {"running", "cancelling"}


class SessionBusy(RuntimeError):
    pass


class StaleRun(RuntimeError):
    pass


class RunStates:
    def __init__(self):
        self._lock = threading.RLock()
        self._active = {}

    def _read(self, sid):
        path = _session_location(sid) / "run_state.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def _write(self, sid, state):
        path = _session_dir(sid) / "run_state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        state = {**state, "session_id": sid, "updated_at": datetime.now(timezone.utc).isoformat()}
        write_text_atomic(path, json.dumps(state, ensure_ascii=False))
        return state

    def snapshot(self, sid):
        with self._lock:
            state = self._active.get(sid) or self._read(sid)
            if state.get("status") in ACTIVE and sid not in self._active:
                # Snapshot after a server restart must never claim success.
                # The owning runtime is gone: heal the stale file too, or the
                # disk keeps claiming "running" forever (the process died
                # mid-turn) and misleads any file-level reader.
                state = self._write(sid, {**state, "status": "unknown", "reason": "runtime_restarted"})
            return dict(state)

    def begin(self, sid, turn_id, *, prepare=None):
        from data_agent.agent.confirmation.service import _session_lock
        # A new physical turn and a CLI/Web history edit share the existing
        # session lock; neither may cross the other's idle-state check.
        with self._lock, _session_lock(_session_dir(sid).parent, sid):
            if sid in self._active:
                raise SessionBusy("该会话仍在执行或停止中，请等待执行结束。")
            if prepare is not None:
                prepare()
            state = self._write(sid, {"turn_id": turn_id, "status": "running"})
            self._active[sid] = state
            return state

    def request_stop(self, sid, target_turn, interrupt):
        """Select and interrupt one run under the begin/finish ownership lock."""
        with self._lock:
            state = self._active.get(sid)
            if not target_turn or not state or state['turn_id'] != target_turn:
                return {'status': 'stale', 'run_state': self.snapshot(sid)}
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

    def finish(self, sid, turn_id, status, *, finalize=None, **details):
        with self._lock:
            active = self._active.get(sid)
            state = active or self._read(sid)
            if state.get('turn_id') != turn_id:
                raise StaleRun("stale turn cannot finish the current run")
            if active is None:
                if finalize is None and state.get('status') == status and status not in ACTIVE:
                    return dict(state)
                raise StaleRun('a terminal or orphaned run cannot be finished again')
            if finalize is not None:
                status, settled = finalize()
                details.update(settled)
            final = self._write(sid, {"turn_id": turn_id, "status": status, **details})
            self._active.pop(sid, None)
            return final
