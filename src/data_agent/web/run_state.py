"""Durable execution status; deliberately separate from analytical validity."""
from __future__ import annotations

from datetime import datetime, timezone
import errno
from contextlib import contextmanager
import json
import os
import threading

from data_agent.session.history import _session_dir, _session_location, _session_path, session_is_deleted
from data_agent.session import history_store


ACTIVE = {"running", "cancelling"}


class SessionBusy(RuntimeError):
    pass


class StaleRun(RuntimeError):
    pass


def read_durable_run(sid, *, sessions_root=None):
    if session_is_deleted(sid, sessions_root=sessions_root):
        return {}
    location = _session_location(sid) if sessions_root is None else _session_path(sessions_root.resolve(), sid)
    state = history_store.read_run(location.parent, sid)
    if state is not None:
        return state
    path = location / "run_state.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _lock_attempt(path, *, create=False):
    """Hold an OS lock until terminal settlement or process exit."""
    handle = path.open("a+b" if create else "r+b")
    try:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        handle.close()
        if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            raise SessionBusy("该会话仍在执行或停止中，请等待执行结束。") from exc
        raise
    return handle


def _attempt_is_live(sid):
    try:
        with _lock_attempt(_attempt_path(sid)):
            return False
    except FileNotFoundError:
        return False
    except SessionBusy:
        return True


def _attempt_path(sid):
    session = _session_location(sid)
    return session.parent / ".active-runs" / session.name


class RunStates:
    def __init__(self):
        self._lock = threading.RLock()
        self._active = {}
        self._attempt_locks = {}

    def _read(self, sid):
        return read_durable_run(sid)

    def _write(self, sid, state, *, expected_attempt=None, expected_status=None):
        location = _session_location(sid)
        state = {**state, "session_id": sid, "updated_at": datetime.now(timezone.utc).isoformat()}
        try:
            return history_store.write_run(location.parent, sid, state, expected_attempt=expected_attempt,
                                           expected_status=expected_status)
        except history_store.StaleHistoryWrite as exc:
            raise StaleRun(str(exc)) from exc

    def snapshot(self, sid):
        with self._lock:
            durable = self._read(sid)
            active = self._active.get(sid)
            state = durable if not active or durable.get("status") == "completed" else active
            if state.get("status") in ACTIVE and sid not in self._active and not _attempt_is_live(sid):
                # Snapshot after a server restart must never claim success.
                # The owning runtime is gone: heal the stale row too, or the
                # disk keeps claiming "running" forever (the process died
                # mid-turn) and misleads any file-level reader.
                try:
                    state = self._write(sid, {**state, "status": "unknown", "reason": "runtime_restarted"},
                                        expected_attempt=state.get("turn_id"), expected_status=state["status"])
                except StaleRun:
                    state = self._read(sid)
            return dict(state)

    def begin(self, sid, turn_id, *, prepare=None):
        from data_agent.agent.confirmation.service import _session_lock
        if session_is_deleted(sid):
            raise SessionBusy("会话已删除。")
        # A new physical turn and a CLI/Web history edit share the existing
        # session lock; neither may cross the other's idle-state check.
        with self._lock, _session_lock(_session_dir(sid).parent, sid):
            if sid in self._active:
                raise SessionBusy("该会话仍在执行或停止中，请等待执行结束。")
            path = _attempt_path(sid)
            path.parent.mkdir(exist_ok=True)
            handle = _lock_attempt(path, create=True)
            try:
                previous = self._read(sid)
                if prepare is not None:
                    prepare()
                state = self._write(sid, {"turn_id": turn_id, "status": "running"},
                                    expected_attempt=previous.get("turn_id"))
            except StaleRun as exc:
                handle.close()
                raise SessionBusy("该会话已启动新的请求。") from exc
            except BaseException:
                handle.close()
                raise
            self._active[sid] = state
            self._attempt_locks[sid] = handle
            return state

    @contextmanager
    def hold_idle_session(self, sid):
        """Exclude another execution attempt while applying a workspace edit."""
        from data_agent.agent.confirmation.service import _session_lock

        path = _attempt_path(sid)
        with self._lock, _session_lock(path.parent.parent, sid):
            if self.snapshot(sid).get("status") in ACTIVE | {"unknown"}:
                raise SessionBusy("会话尚未结束当前请求。")
            path.parent.mkdir(exist_ok=True)
            with _lock_attempt(path, create=True):
                yield

    def request_stop(self, sid, target_turn, interrupt):
        """Select and interrupt one run under the begin/finish ownership lock."""
        with self._lock:
            state = self._active.get(sid)
            if not target_turn or not state or state['turn_id'] != target_turn:
                return {'status': 'stale', 'run_state': self.snapshot(sid)}
            if state:
                try:
                    self._active[sid] = self._write(sid, {**state, 'status': 'cancelling'},
                                                    expected_attempt=target_turn)
                except StaleRun:
                    return {'status': 'stale', 'run_state': self._read(sid)}
                if self._active[sid]["status"] == "completed":
                    return {'status': 'stale', 'run_state': self.snapshot(sid)}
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
            try:
                return self._write(sid, {"turn_id": turn_id, "status": status, **details}, expected_attempt=turn_id)
            finally:
                self._active.pop(sid, None)
                self._attempt_locks.pop(sid).close()
