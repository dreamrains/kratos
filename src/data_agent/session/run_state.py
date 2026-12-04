"""Durable execution status; deliberately separate from analytical validity."""
from __future__ import annotations

from datetime import datetime, timezone
import errno
import hashlib
from contextlib import contextmanager
import json
import os
import threading
import uuid

from data_agent.session.history import _session_location, _session_path, session_is_deleted
from data_agent.session import history_store


ACTIVE = {"running", "cancelling"}


class SessionBusy(RuntimeError):
    pass


class StaleRun(RuntimeError):
    pass


def bind_client_request(key, *, session_id, inputs):
    from data_agent.session.history import _sessions_dir

    if not isinstance(key, str) or not key.strip() or len(key) > 128:
        raise ValueError("请求重试键须为 1 到 128 个字符。")
    if session_id is not None:
        _session_location(session_id)
    encoded = json.dumps(inputs, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    try:
        return history_store.bind_request(
            _sessions_dir(), key=hashlib.sha256(key.encode()).hexdigest(), session_id=session_id,
            proposed_session=session_id or uuid.uuid4().hex[:12], proposed_request="msg_" + uuid.uuid4().hex,
            input_sha256=hashlib.sha256(encoded.encode()).hexdigest(),
        )
    except history_store.StaleHistoryWrite as exc:
        raise SessionBusy("该重试键已用于其他会话或输入，或会话已删除。") from exc


def read_durable_run(sid, *, sessions_root=None):
    if session_is_deleted(sid, sessions_root=sessions_root):
        return {}
    location = _session_location(sid) if sessions_root is None else _session_path(sessions_root.resolve(), sid)
    return history_store.read_run(location.parent, sid) or {}


def read_archived_run(sid, *, sessions_root):
    """Expose historical bytes for audit without creating execution ownership."""
    path = _session_path(sessions_root.resolve(), sid) / "run_state.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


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

    def _write(self, sid, state, *, expected_attempt=None, expected_status=None,
               expected_request=history_store._UNSET):
        location = _session_location(sid)
        state = {**state, "session_id": sid, "updated_at": datetime.now(timezone.utc).isoformat()}
        try:
            return history_store.write_run(location.parent, sid, state, expected_attempt=expected_attempt,
                                           expected_status=expected_status, expected_request=expected_request)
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
                                        expected_attempt=state.get("turn_id"), expected_status=state["status"],
                                        expected_request=state.get("request_id"))
                except StaleRun:
                    state = self._read(sid)
            return dict(state)

    def begin(self, sid, turn_id, *, request_id=None, prepare=None, retry=False):
        from data_agent.agent.confirmation.service import _session_lock
        if session_is_deleted(sid):
            raise SessionBusy("会话已删除。")
        # A new physical turn and a CLI/Web history edit share the existing
        # session lock; neither may cross the other's idle-state check.
        with self._lock, _session_lock(_session_location(sid).parent, sid):
            if sid in self._active:
                raise SessionBusy("该会话仍在执行或停止中，请等待执行结束。")
            path = _attempt_path(sid)
            path.parent.mkdir(parents=True, exist_ok=True)
            handle = _lock_attempt(path, create=True)
            try:
                previous = self._read(sid)
                if previous.get("status") in ACTIVE:
                    previous = self._write(sid, {**previous, "status": "unknown", "reason": "runtime_restarted"},
                                           expected_attempt=previous["turn_id"], expected_status=previous["status"],
                                           expected_request=previous.get("request_id"))
                if retry:
                    recorded = history_store.read_request_state(path.parent.parent, sid, request_id)
                    if recorded and recorded.get("answer_id") and recorded.get("reply_id"):
                        handle.close()
                        return recorded
                    if recorded:
                        raise SessionBusy("该请求已登记，请查看会话中的执行状态或待答确认。")
                if request_id is not None and previous.get("request_id") == request_id and previous.get("status") == "unknown":
                    raise SessionBusy("该请求的执行结果待核，暂不能重新执行。")
                state = self._write(sid, {"turn_id": turn_id, "request_id": request_id or "msg_" + uuid.uuid4().hex,
                                          "status": "running"},
                                    expected_attempt=previous.get("turn_id"), expected_status=previous.get("status"),
                                    expected_request=previous.get("request_id"))
                if prepare is not None:
                    try:
                        prepare()
                    except BaseException:
                        self._write(sid, {**state, "status": "failed", "reason": "execution_setup_failed"},
                                    expected_attempt=turn_id, expected_status="running",
                                    expected_request=state["request_id"])
                        raise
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
            path.parent.mkdir(parents=True, exist_ok=True)
            handle = _lock_attempt(path, create=True)
        with handle:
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
                                                    expected_attempt=target_turn,
                                                    expected_request=state["request_id"])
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

    def finish(self, sid, turn_id, status, **details):
        with self._lock:
            active = self._active.get(sid)
            state = active or self._read(sid)
            if state.get('turn_id') != turn_id:
                raise StaleRun("stale turn cannot finish the current run")
            if active is None:
                if state.get("status") == status and status not in ACTIVE and not details:
                    return dict(state)
                raise StaleRun('a terminal or orphaned run cannot be finished again')
            try:
                durable = self._read(sid)
                if (durable.get("turn_id"), durable.get("request_id")) != (turn_id, state["request_id"]):
                    raise StaleRun("The active execution changed before terminal settlement.")
                if durable.get("status") == "completed" and durable.get("answer_id"):
                    return durable
                return self._write(sid, {"turn_id": turn_id, "request_id": state["request_id"], "status": status, **details},
                                   expected_attempt=turn_id, expected_request=state["request_id"],
                                   expected_status=state["status"])
            finally:
                self._active.pop(sid, None)
                self._attempt_locks.pop(sid).close()


session_runs = RunStates()
