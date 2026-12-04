"""会话持久化管理：以 sessions/<session_id>/ 为核心组织。"""

from __future__ import annotations

import json
import os
import hashlib
import logging
import uuid
import threading
from dataclasses import dataclass, field
from datetime import datetime
from functools import wraps
from pathlib import Path
from typing import Any, Optional

from data_agent.config import get_config
from data_agent.session import history_store

logger = logging.getLogger(__name__)
_artifact_manifest_lock = threading.RLock()
_history_lock = threading.RLock()


def _history_synchronized(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        with _history_lock:
            return func(*args, **kwargs)
    return wrapper


@dataclass(frozen=True)
class CanonicalHistorySnapshot:
    """One deterministic view of the canonical messages at a committed revision."""

    messages: list[dict]
    revision: int
    sha256: str
    message_count: int
    metadata: dict = field(default_factory=dict, compare=False)

    def matches_records(self) -> bool:
        if self.metadata.get("history_hash_kind") == "canonical_rows":
            return self.sha256 == _history_sha256(self.messages)
        return self.sha256 in {_history_sha256(self.messages), _serialized_history_sha256(self.messages)}


class CanonicalHistoryConflict(RuntimeError):
    """Raised when a caller tries to replace a stale history snapshot."""


def _sessions_dir() -> Path:
    return get_config().sessions_resolved


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _session_location(session_id: str) -> Path:
    return _session_path(_sessions_dir(), session_id)


def _session_path(root: Path, session_id: str) -> Path:
    if not session_id or session_id in {".", ".."} or any(c in session_id for c in "/\\:"):
        raise ValueError("Invalid session id")
    return root / session_id


def _session_dir(session_id: str) -> Path:
    d = _session_location(session_id)
    d.mkdir(parents=True, exist_ok=True)
    for sub in ("analyses", "charts"):
        (d / sub).mkdir(exist_ok=True)
    return d






# ── 封存历史读取 ─────────────────────────────────────────

def _history_sha256(messages: list[dict]) -> str:
    return _serialized_history_sha256(_message_records(messages))


def _serialized_history_sha256(messages: list[dict]) -> str:
    payload = json.dumps(
        messages,
        default=str,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _read_meta_file(sdir: Path) -> dict:
    canonical = history_store.read_metadata(sdir.parent, sdir.name)
    if canonical is not None:
        return {} if canonical.get("deleted") else canonical
    return _read_archived_metadata(sdir)


def _read_archived_metadata(sdir: Path) -> dict:
    path = sdir / "meta.json"
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _read_canonical_snapshot(sdir: Path, *, materialize_answers=False) -> CanonicalHistorySnapshot:
    stored = history_store.read_history(sdir.parent, sdir.name)
    if stored is None:
        return _read_archived_snapshot(sdir)
    meta, messages = stored
    if meta.get("deleted"):
        return CanonicalHistorySnapshot([], 0, _history_sha256([]), 0, meta)
    if materialize_answers:
        _materialize_replies(sdir, messages)
    return CanonicalHistorySnapshot(messages, meta["history_revision"], meta["history_sha256"], len(messages), meta)


def _archived_records(sdir: Path):
    messages = []
    meta = {}
    hashes = {}
    failures = []
    for name in ("meta.json", "conversation.json", "conversation.jsonl", "run_state.json"):
        path = sdir / name
        if not path.is_file():
            continue
        try:
            raw = path.read_bytes()
            hashes[name] = "sha256:" + hashlib.sha256(raw).hexdigest()
            if name == "run_state.json":
                continue  # Historical evidence, never an execution owner.
            text = raw.decode("utf-8")
            if name == "meta.json":
                meta = json.loads(text)
                if not isinstance(meta, dict):
                    meta = {}
                    raise ValueError("metadata is not an object")
            elif name == "conversation.json":
                value = json.loads(text)
                if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
                    raise ValueError("conversation is not an array of messages")
                messages.extend(value)
            else:
                for line_number, line in enumerate(text.splitlines(), 1):
                    if not line.strip():
                        continue
                    try:
                        message = json.loads(line)
                        if not isinstance(message, dict):
                            raise ValueError("message is not an object")
                        messages.append(message)
                    except ValueError as exc:
                        failures.append(f"{name}:{line_number}: {exc}")
        except (ValueError, OSError) as exc:
            failures.append(f"{name}: {exc}")
    return messages, meta, hashes, failures


def _read_archived_snapshot(sdir: Path) -> CanonicalHistorySnapshot:
    messages, meta, _, _ = _archived_records(sdir)
    try:
        revision = max(0, int(meta.get("history_revision", 0)))
    except (TypeError, ValueError):
        revision = 0
    return CanonicalHistorySnapshot(messages, revision, _serialized_history_sha256(messages), len(messages), meta)


def history_migration_record(sdir: Path) -> dict:
    """Report archived order, surviving original references and actual migration state."""
    from data_agent.agent.compact import validate_tool_message_sequence

    archived, _, hashes, failures = _archived_records(sdir)
    stored = history_store.read_history(sdir.parent, sdir.name)
    status = "canonical" if stored is not None else "damaged" if failures else "archive" if hashes else "absent"
    messages = stored[1] if stored is not None else archived
    reply_ids = []
    for message in messages:
        if message.get("answer_ref") or message.get("inherited_answer_ref"):
            try:
                _referenced_body(sdir, message)
                reply_ids.append(message.get("reply_id"))
            except (ValueError, KeyError, TypeError, OSError) as exc:
                failures.append(f"reply {message.get('reply_id')}: {exc}")
    return {"status": status, "files": hashes, "messages": len(messages),
            "roles": [message.get("role") for message in messages],
            "request_ids": [message["request_id"] for message in messages if message.get("request_id")],
            "tool_pair_issues": validate_tool_message_sequence(messages), "answer_reply_ids": reply_ids,
            "issues": failures}


def load_reply_records(session_id: str, reply_id: str) -> list[dict]:
    """Read a requested reply without materializing its unrelated predecessors."""
    sdir = _session_location(session_id)
    rows = history_store.read_reply_rows(sdir.parent, session_id, reply_id)
    if rows or session_is_deleted(session_id):
        return rows
    from data_agent.session.public_messages import _expanded_public_history

    snapshot = _read_canonical_snapshot(sdir)
    return [message for message in _expanded_public_history(snapshot.messages, session_id)
            if message.get("reply_id") == reply_id]


def committed_answer_refs(session_id: str) -> list[dict]:
    """Read locally owned formal answer references from canonical message rows."""
    sdir = _session_location(session_id)
    rows = history_store.read_answer_rows(sdir.parent, session_id)
    if rows is None:
        rows = _read_archived_snapshot(sdir).messages
    if any("canonical_transcript" in row for row in rows):
        from data_agent.session.public_messages import _expanded_public_history

        rows = _expanded_public_history(rows, session_id)
    return [m["answer_ref"] for m in rows if m.get("role") == "assistant"
            and isinstance(m.get("answer_ref"), dict) and isinstance(m.get("reply_id"), str)
            and m.get("answer_id") == m["answer_ref"].get("answer_id")
            and not (m.get("inherited_from") or m.get("publication_rejected") or m.get("execution_internal"))]


def _materialize_replies(sdir, messages):
    for message in messages:
        if not (message.get("answer_ref") or message.get("inherited_answer_ref")):
            continue
        try:
            message["content"] = _referenced_body(sdir, message)
        except (ValueError, OSError, KeyError, TypeError):
            # Keep the canonical reference. The owning reply projection reports the gap.
            message.pop("content", None)


def _referenced_body(sdir: Path, message: dict) -> str:
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.public_messages import reply_original

    owner, reference = reply_original(message, sdir.name)
    _session_path(sdir.parent, owner)
    return read_answer(owner, reference, sessions_root=sdir.parent)["body"]


@_history_synchronized
def load_canonical_history(session_id: str, *, sessions_root: Path | None = None,
                           materialize_answers: bool = True) -> CanonicalHistorySnapshot:
    """Read the exact persisted history identity used by compaction and CAS."""
    root = _sessions_dir() if sessions_root is None else sessions_root.resolve()
    return _read_canonical_snapshot(_session_path(root, session_id), materialize_answers=materialize_answers)


def load_model_context(session_id: str, *, sessions_root: Path | None = None) -> dict:
    location = _session_location(session_id) if sessions_root is None else _session_path(sessions_root, session_id)
    return history_store.read_model_context(location.parent, session_id) or {}


@_history_synchronized
def save_model_context(session_id: str, state, base: CanonicalHistorySnapshot) -> None:
    """Change the model's view at this revision while retaining the canonical rows."""
    location = _session_location(session_id)
    if history_store.read_metadata(location.parent, session_id) is None:
        save_session(base.messages, session_id, extra_meta=base.metadata,
                     expected_history_revision=base.revision, expected_history_sha256=base.sha256)
        base = load_canonical_history(session_id)
    summary = {"text": state.last_summary, "stop": state.covered_count, "sha256": state.covered_sha256}
    try:
        history_store.save_model_context(location.parent, session_id, summary, (base.revision, base.sha256))
    except history_store.StaleHistoryWrite as exc:
        raise CanonicalHistoryConflict(str(exc)) from exc


def read_session_metadata(session_id: str, *, sessions_root: Path | None = None) -> dict:
    root = _sessions_dir() if sessions_root is None else sessions_root.resolve()
    return _read_meta_file(_session_path(root, session_id))


def save_source_delivery(session_id: str, request_id: str, history_sha256: str, reference: dict) -> None:
    location = _session_location(session_id)
    try:
        history_store.append_source_delivery(location.parent, session_id, request_id, history_sha256, reference)
    except history_store.StaleHistoryWrite as exc:
        raise CanonicalHistoryConflict(str(exc)) from exc


def session_is_deleted(session_id: str, *, sessions_root: Path | None = None) -> bool:
    location = _session_location(session_id) if sessions_root is None else _session_path(sessions_root.resolve(), session_id)
    return bool((history_store.read_metadata(location.parent, session_id) or {}).get("deleted"))


def _write_json_atomic(path: Path, value: Any) -> None:
    from data_agent.utils.atomic_files import write_text_atomic

    if os.name == "nt" and len(str(path.resolve())) > 210:
        absolute = str(path.resolve())
        path = Path("\\\\?\\UNC\\" + absolute[2:] if absolute.startswith("\\\\") else "\\\\?\\" + absolute)
    write_text_atomic(path, json.dumps(value, ensure_ascii=False, indent=2))


@_history_synchronized
def ensure_native_session_identity(session_id: str, *, project_name: str | None) -> None:
    """Bind native protocol and initial project before the first durable save.

    Only the existing native execution owner calls this. Historical sessions
    are never upgraded, and an incomplete protocol write cannot admit a turn.
    """
    from data_agent.agent.publication.runtime import (
        SCHEMA, ReadOnlySessionError, is_read_only_session,
    )
    sdir = _session_location(session_id)
    meta = _read_meta_file(sdir)
    if not isinstance(meta, dict):
        raise ValueError("Native session protocol metadata is not an object")
    if meta.get("publication_schema") == SCHEMA:
        return
    if is_read_only_session(load_session(session_id)):
        raise ReadOnlySessionError("旧会话仅供查阅，请新建会话开始分析。")
    origin = load_canonical_history(session_id)
    save_session(origin.messages, session_id, extra_meta={
        **meta, "publication_schema": SCHEMA, "project_name": meta.get("project_name", project_name),
    }, expected_history_revision=origin.revision, expected_history_sha256=origin.sha256)


# ── 会话保存与恢复 ────────────────────────────────────────

@_history_synchronized
def save_session(
    messages: list[dict],
    session_id: str,
    tag: str | None = None,
    data_file: str | None = None,
    extra_meta: Optional[dict] = None,
    expected_history_revision: int | None = None,
    expected_history_sha256: str | None = None,
    *,
    completed_run: dict | None = None,
) -> str:
    """Commit changed message rows and their revision, preserving legacy originals."""
    if any(message.get("context_kind") == "compaction_summary" and not message.get("canonical_transcript")
           for message in messages):
        raise ValueError("A model summary cannot replace canonical messages.")
    sdir = _session_location(session_id)
    current = _read_canonical_snapshot(sdir)
    previous_meta = current.metadata
    if previous_meta.get("deleted"):
        raise CanonicalHistoryConflict("The session has been deleted.")
    _session_dir(session_id)
    extra = dict(extra_meta or {})
    if "object_name" in extra:
        raise ValueError("Session metadata accepts project_name only")
    selected_project = extra.pop("project_name", previous_meta.get("project_name"))
    if previous_meta and selected_project != previous_meta.get("project_name"):
        raise ValueError("Existing session project cannot be changed")

    if expected_history_revision is not None or expected_history_sha256 is not None:
        revision_matches = (
            expected_history_revision is None
            or current.revision == expected_history_revision
        )
        hash_matches = (
            expected_history_sha256 is None
            or current.sha256 == expected_history_sha256
        )
        if not revision_matches or not hash_matches:
            raise CanonicalHistoryConflict(
                "Canonical history changed before write-back: "
                f"expected revision={expected_history_revision}, sha256={expected_history_sha256}; "
                f"actual revision={current.revision}, sha256={current.sha256}"
            )

    from data_agent.session.public_messages import assign_reply_ids, public_messages
    is_committed = history_store.read_metadata(sdir.parent, session_id) is not None
    assign_reply_ids(messages, legacy_session_id=session_id if not is_committed and current.message_count else None)
    if completed_run is not None:
        if messages[-1].get("answer_id") != completed_run["answer_id"]:
            raise ValueError("The terminal attempt does not match the committed reply.")
        completed_run = {**completed_run, "reply_id": messages[-1]["reply_id"]}
    conv = _serialize_messages(messages)
    canonical = _message_records(conv)
    current_records = _message_records(current.messages)
    if not is_committed:
        assign_reply_ids(current_records, legacy_session_id=session_id)
    change_at = next((index for index, (old, new) in enumerate(zip(current_records, canonical)) if old != new),
                     min(len(canonical), current.message_count))
    if expected_history_revision is None and expected_history_sha256 is None:
        if change_at < min(len(canonical), current.message_count):
            raise CanonicalHistoryConflict("Changing committed history requires its original revision.")
        if len(canonical) < current.message_count:
            raise CanonicalHistoryConflict("The save is based on an older canonical history.")
    archived_files = {}
    if not is_committed:
        archived, _, archived_files, failures = _archived_records(sdir)
        if failures or _serialized_history_sha256(archived) != current.sha256:
            raise CanonicalHistoryConflict("Archived history is damaged or changed before import.")
    for index, item in enumerate(canonical):
        if not (item.get("answer_ref") or item.get("inherited_answer_ref")):
            continue
        if not is_committed or index >= change_at:
            original_body = _referenced_body(sdir, item)
            if "content" in conv[index] and original_body != conv[index]["content"]:
                raise ValueError("Accepted answer body does not match its immutable reference")
    recorded_sha256 = str(previous_meta.get("history_sha256") or "")
    unchanged = is_committed and canonical == current_records
    next_sha256 = recorded_sha256 if unchanged else _history_sha256(canonical)
    next_revision = current.revision + (1 if next_sha256 != recorded_sha256 else 0)

    meta = {
        "session_id": session_id,
        "saved_at": _now_str(),
        "tag": previous_meta.get("tag", "") if tag is None else tag,
        "data_file": previous_meta.get("data_file", "") if data_file is None else data_file,
        "summary": _extract_summary(conv),
        "project_name": selected_project,
    }
    for key in ("forked_from", "branch_name", "branch_boundary", "publication_schema", "source_delivery"):
        if key in previous_meta:
            meta[key] = previous_meta[key]
    meta.update(extra)
    if archived_files:
        meta["archive_import"] = archived_files
    elif "archive_import" in previous_meta:
        meta["archive_import"] = previous_meta["archive_import"]
    if not unchanged:
        meta["history_hash_kind"] = "canonical_rows"
    elif "history_hash_kind" in previous_meta:
        meta["history_hash_kind"] = previous_meta["history_hash_kind"]
    meta["history_revision"] = next_revision
    meta["history_sha256"] = next_sha256
    meta["message_count"] = len(canonical)
    try:
        history_store.replace_history(sdir.parent, session_id, meta, canonical,
            (current.revision, current.sha256), replace_from=change_at, completed_run=completed_run)
    except history_store.StaleHistoryWrite as exc:
        raise CanonicalHistoryConflict(str(exc)) from exc
    return session_id


@_history_synchronized
def load_session(session_id: str, *, materialize_answers: bool = True) -> Optional[dict]:
    """Load one committed metadata and message snapshot."""
    sdir = _session_location(session_id)
    snapshot = _read_canonical_snapshot(sdir, materialize_answers=materialize_answers)
    meta = snapshot.metadata
    if meta.get("deleted"):
        return None
    if not meta and not any((sdir / name).exists() for name in ("conversation.json", "conversation.jsonl")):
        return None

    from data_agent.agent.publication.contracts import SCHEMA
    messages = list(snapshot.messages) if meta.get("publication_schema") == SCHEMA else _sanitize_messages(list(snapshot.messages))
    result = {
        "session_id": session_id,
        "publication_schema": meta.get("publication_schema", ""),
        "forked_from": meta.get("forked_from", ""),
        "branch_name": meta.get("branch_name", ""),
        "saved_at": meta.get("saved_at", ""),
        "tag": meta.get("tag", ""),
        "data_file": meta.get("data_file", ""),
        "message_count": len(messages),
        "history_revision": snapshot.revision,
        "history_sha256": snapshot.sha256,
        "canonical_message_count": snapshot.message_count,
        "messages": messages,
        "summary": meta.get("summary", ""),
        "project_name": meta.get("project_name"),
    }
    try:
        from data_agent.migration import read_session_migration_status
        status = read_session_migration_status(session_id)
        if status:
            result["migration_status"] = status
    except Exception:
        logger.debug("Session migration status unavailable", exc_info=True)
    return result


def list_sessions(project_name: str = "") -> list[dict]:
    """列出所有会话摘要，支持按当前项目名过滤。"""
    root = _sessions_dir()
    if not root.is_dir():
        return []
    results = []
    filter_project = project_name
    for d in root.iterdir():
        if not d.is_dir():
            continue
        try:
            meta = _read_meta_file(d)
            if not meta:
                continue
            proj_name = meta.get("project_name")
            # 按项目过滤
            if filter_project:
                if proj_name != filter_project:
                    continue
            results.append({
                "session_id": meta["session_id"],
                "saved_at": meta.get("saved_at", ""),
                "tag": meta.get("tag", ""),
                "data_file": meta.get("data_file", ""),
                "message_count": meta.get("message_count", 0),
                "summary": meta.get("summary", ""),
                "project_name": proj_name,
            })
        except (json.JSONDecodeError, KeyError):
            continue
    results.sort(key=lambda x: x.get("saved_at", ""), reverse=True)
    return results


def message_request_id(message: dict) -> str | None:
    """Return the original request identity of a user input or typed card response."""
    if message.get("role") == "user" and not message.get("inherited_from"):
        return message.get("request_id") or message.get("confirmation_request_id")
    return None


def request_message_owners(messages):
    """Associate each canonical segment with its original user request."""
    owner = None
    for message in messages:
        if message.get("role") == "user":
            owner = message_request_id(message)
        yield owner, message


def verify_canonical_transcript(session_id: str, name: str, sha256: str) -> bytes:
    """Recheck the exact archive bytes without reinterpreting the verified history."""
    root = (_sessions_dir() / session_id / "transcripts").resolve()
    path = root / name
    if Path(name).name != name or path.suffix != ".jsonl" or path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError("Canonical transcript scope is invalid")
    raw = path.read_bytes()
    if len(raw) > 8_000_000 or "sha256:" + hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError("Canonical transcript digest mismatch")
    return raw


def read_canonical_transcript(session_id: str, reference: dict) -> tuple[bytes, list[dict]]:
    """Read one host byte-bound archive for history, requirements and branches."""
    raw = verify_canonical_transcript(session_id, reference["filename"], reference["sha256"])
    records = [json.loads(line) for line in raw.decode("utf-8").split("\n") if line.strip()]
    if any(not isinstance(m, dict) for m in records):
        raise ValueError("Canonical transcript messages are invalid")
    return raw, records


def read_canonical_prefix(session_id: str, reference: dict, marker: dict, *,
                          archives: dict[str, bytes] | None = None) -> list[dict]:
    """Read only the archived early turns; the retained tail has a current owner.

    Legacy compact_history v1 stored its full input, using the fixed ten-message
    complete-turn boundary. Recognize that codec explicitly; never trust its
    unbound .meta file or infer overlap from mutable message dictionaries.
    """
    from data_agent.agent.compact import _find_safe_boundary

    raw, records = read_canonical_transcript(session_id, reference)
    span = reference.get("early_range")
    if span is not None:
        if not isinstance(span, dict) or span.get("schema") not in {"canonical_prefix.v1", "canonical_prefix.v2"}:
            raise ValueError("Unknown canonical transcript range")
        stop = span.get("stop")
        if type(stop) is not int or not 0 < stop < len(records):
            raise ValueError("Invalid canonical transcript range")
        prefix = b"".join(raw.splitlines(keepends=True)[:stop])
        if span.get("sha256") != "sha256:" + hashlib.sha256(prefix).hexdigest():
            raise ValueError("Canonical prefix digest mismatch")
        # It must still be the complete-turn boundary of this archive codec.
        if span['schema'] == 'canonical_prefix.v1':
            boundary = stop == _find_safe_boundary(records, 10)
        else:
            from data_agent.agent.compact import _compact_turn_starts, validate_tool_message_sequence
            boundary = (stop in _compact_turn_starts(records)
                        and not validate_tool_message_sequence(records[:stop])
                        and not validate_tool_message_sequence(records[stop:]))
        if not boundary:
            raise ValueError("Canonical prefix is not a complete early range")
    else:
        content = marker.get("content", "")
        trailer = ("[Instruction: This is a compressed summary of earlier conversation. "
                   "Do NOT re-acknowledge or re-summarize this context. "
                   "Continue the conversation naturally from the recent messages below.]")
        if (set(reference) != {"filename", "sha256"} or marker.get("role") != "user"
                or not isinstance(content, str)
                or not content.startswith("[Context compressed at turn boundary]\n")
                or not content.endswith(trailer) or len(records) <= 10):
            raise ValueError("Unrecognized legacy transcript codec")
        stop = _find_safe_boundary(records, 10)
        if stop <= 0:
            raise ValueError("Legacy transcript boundary is unavailable")
    if archives is not None:
        archives[reference["filename"]] = raw
    return records[:stop]


def branch_rounds(messages, session_id):
    from data_agent.session.public_messages import _expanded_public_history
    return conversation_rounds(_expanded_public_history(messages, session_id, strict=True))


def branch_session(parent_id: str, branch_name: str = "", *, through_round: int | None = None) -> dict:
    from data_agent.session.run_state import SessionBusy, session_runs

    try:
        with session_runs.hold_idle_session(parent_id):
            return _branch_session(parent_id, branch_name, through_round=through_round)
    except SessionBusy as exc:
        return {"success": False, "error_type": "session_busy", "message": str(exc)}
    except CanonicalHistoryConflict as exc:
        return {"success": False, "error_type": "branch_source_unavailable", "message": str(exc)}


@_history_synchronized
def _branch_session(parent_id: str, branch_name: str, *, through_round: int | None) -> dict:
    """Inherit chat only; analysis authority belongs to the new session.

    ``through_round`` is the number of original-question rounds inherited. The
    branch keeps that prefix and pre-fills the question the user branches *at* -
    the round right after the inherited prefix. Selecting the first question
    therefore yields an empty prefix and pre-fills that first question; selecting
    the second keeps only the first and pre-fills the second. The parent keeps
    its complete history and answers either way.
    """
    from copy import deepcopy
    from data_agent.agent.publication.contracts import SCHEMA
    try:
        parent = load_canonical_history(parent_id, materialize_answers=False)
        parent_data = parent.metadata
        current = parent_data.get("publication_schema") == SCHEMA
        if parent_data.get("deleted") or not (parent_data or parent.message_count):
            return {"success": False, "message": f"Session {parent_id} not found"}
        if history_store.read_metadata(_sessions_dir(), parent_id) is None:
            save_session(parent.messages, parent_id, extra_meta=parent_data,
                expected_history_revision=parent.revision, expected_history_sha256=parent.sha256)
            parent = load_canonical_history(parent_id, materialize_answers=False)
        conv = deepcopy(parent.messages)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return {"success": False, "error_type": "branch_source_unavailable", "message": str(exc)}
    boundary_question = ""
    if through_round is not None:
        if type(through_round) is not int or through_round < 0:
            return {"success": False, "error_type": "branch_boundary",
                    "message": "分支边界须为非负整数轮次。"}
        try:
            rounds = branch_rounds(conv, parent_id)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            return {"success": False, "error_type": "branch_source_unavailable", "message": str(exc)}
        if through_round > len(rounds):
            return {"success": False, "error_type": "branch_boundary",
                    "message": f"会话只有 {len(rounds)} 轮，无法从第 {through_round + 1} 轮分支。"}
        # The question branched at is the first original question of the round
        # just after the inherited prefix; it is pre-filled, not inherited.
        if through_round < len(rounds):
            for message in rounds[through_round]:
                if (message.get("role") == "user" and not message.get("confirmation_request_id")
                        and not isinstance(message.get("confirmation_display"), dict) and isinstance(message.get("content"), str)):
                    boundary_question = message["content"]
                    break
        conv = [message for rnd in rounds[:through_round] for message in rnd]
    archives = {}
    try:
        if current:
            from data_agent.agent.publication.accepted_answers import read_answer
            for message in conv:
                if message.get("answer_ref"):
                    answer = read_answer(parent_id, message["answer_ref"])
                    if "content" in message and answer["body"] != message["content"]:
                        raise ValueError("Parent accepted body mismatch")
                    message["inherited_answer_ref"] = dict(message["answer_ref"], session_id=parent_id)
                    for key in ("answer_ref", "answer_id", "answer_sha256"):
                        message.pop(key, None)
                message.setdefault("inherited_from", parent_id)
        if through_round is None:
            from data_agent.session.public_messages import _expanded_public_history
            _expanded_public_history(conv, parent_id, strict=True, archives=archives)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return {"success": False, "error_type": "branch_source_unavailable", "message": str(exc)}
    new_id = uuid.uuid4().hex[:12]
    sdir = _session_dir(new_id)
    if archives:
        (sdir / "transcripts").mkdir()
        for name, raw in archives.items():
            (sdir / "transcripts" / name).write_bytes(raw)
    extra = {"forked_from": parent_id, "branch_name": branch_name,
             "project_name": parent_data.get("project_name"),
             "branch_boundary": {"parent_revision": parent.revision, "parent_sha256": parent.sha256,
                 "through_round": through_round, "message_count": len(conv),
                 "prefix_sha256": _history_sha256(_message_records(conv))}}
    if current:
        extra["publication_schema"] = SCHEMA
    save_session(conv, new_id, tag=branch_name or f"branch-{new_id[:6]}",
                 data_file="", extra_meta=extra)
    if parent_data.get("project_name"):
        try:
            from data_agent.project_manager import get_project_manager
            get_project_manager().register_session(parent_data["project_name"], new_id)
        except Exception:
            logger.debug("Branch project binding unavailable", exc_info=True)
    # The question the user branched at pre-fills the new branch's input, so the
    # user edits that turn instead of retyping it. The parent keeps the complete
    # conversation either way.
    user_message = boundary_question
    return {"success": True, "session_id": new_id, "parent_id": parent_id,
            "message_count": len(conv), "user_message": user_message}


def list_branches(session_id: str) -> list[dict]:
    """列出从指定会话分叉出的所有分支。"""
    results = []
    for d in _sessions_dir().iterdir():
        if not d.is_dir():
            continue
        try:
            meta = _read_meta_file(d)
            if meta.get("forked_from") == session_id:
                results.append({
                    "session_id": meta["session_id"],
                    "branch_name": meta.get("branch_name", ""),
                    "saved_at": meta.get("saved_at", ""),
                    "message_count": meta.get("message_count", 0),
                })
        except (json.JSONDecodeError, KeyError):
            continue
    return results


# ── Artifact 清单 ─────────────────────────────────────────

def register_artifact(session_id: str, path: str, artifact_type: str, description: str = "",
                      *, _return_registered_entry: bool = False, chart_files: tuple[str, ...] = ()) -> str | dict | None:
    """将输出物注册到会话的 artifact 清单。"""
    with _artifact_manifest_lock:
        if _return_registered_entry:
            return _register_artifact_locked(session_id, path, artifact_type, description,
                                             _return_registered_entry=True, chart_files=chart_files)
        return _register_artifact_locked(session_id, path, artifact_type, description, chart_files=chart_files)


def _artifact_identity(path,sha256):
    return 'artifact_'+hashlib.sha256((path+sha256).encode()).hexdigest()[:24]


def _register_artifact_locked(session_id: str, path: str, artifact_type: str, description: str,
                              *, _return_registered_entry: bool = False, chart_files: tuple[str, ...] = ()) -> str | dict | None:
    sdir = _session_dir(session_id)
    manifest_path = sdir / "artifacts.json"

    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        manifest = []

    full=Path(path)
    if not full.is_absolute():
        parts=Path(path.replace("\\","/")).parts
        full=sdir.joinpath(*parts[2:]) if len(parts)>2 and parts[:2]==("sessions",session_id) else _sessions_dir().parent/path
    full=full.resolve()
    identity="sha256:"+hashlib.sha256(full.read_bytes()).hexdigest() if full.is_file() and full.is_relative_to(sdir.resolve()) else ""
    entry = {
        "id":_artifact_identity(path,identity),
        "sha256":identity,
        "path": path,
        "type": artifact_type,
        "description": description,
        "registered_at": _now_str(),
    }
    if chart_files:
        if (artifact_type != 'chart' or full.parent != (sdir / 'charts').resolve()
                or full.suffix != '.html' or len(set(chart_files)) != len(chart_files)
                or any(suffix not in {'.json', '.png'} for suffix in chart_files)):
            raise ValueError('Chart file identities must name this chart metadata or static image')
        identities = {}
        for suffix in chart_files:
            companion = full.with_suffix(suffix)
            if not companion.is_file() or companion.is_symlink():
                raise ValueError('Chart companion is not an owned file')
            identities[suffix] = 'sha256:' + hashlib.sha256(companion.read_bytes()).hexdigest()
        entry['chart_files'] = identities
    if any(item.get("path") == path and item.get("type") == artifact_type
           and item.get("description") == description and item.get("sha256") == identity
           and item.get('chart_files', {}) == entry.get('chart_files', {}) for item in manifest):
        if _return_registered_entry:
            return None
        return path
    manifest.append(entry)
    from data_agent.utils.atomic_files import write_text_atomic
    write_text_atomic(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2))
    if _return_registered_entry:
        return None
    return path


def list_artifacts(session_id: str) -> list[dict]:
    """列出会话的所有注册输出物。"""
    manifest_path = _session_location(session_id) / "artifacts.json"
    if not manifest_path.exists():
        return []
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def delete_artifact(session_id: str, artifact_id: str) -> bool:
    """Delete the exact registered identity, independent of public list order."""
    from data_agent.session.artifact_paths import resolve_reference
    from data_agent.utils.atomic_files import rollback_atomic_writes,unlink_with_rollback,write_text_atomic
    if not isinstance(artifact_id,str) or not artifact_id:return False
    sdir=_session_location(session_id).resolve()
    manifest_path=sdir/'artifacts.json'
    with _artifact_manifest_lock:
        if not manifest_path.exists():return False
        manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
        matches=[index for index,entry in enumerate(manifest) if entry.get('id')==artifact_id]
        if len(matches)!=1:return False
        index=matches[0];entry=manifest[index]
        if entry['id']!=_artifact_identity(entry['path'],entry['sha256']):
            raise ValueError('Artifact registration identity changed')
        cfg=get_config()
        physical=resolve_reference(entry['path'],project=cfg.project_resolved,
            sessions=cfg.sessions_resolved,session_id=session_id)
        if not physical.is_relative_to(sdir) or not physical.is_file():
            raise ValueError('Artifact identity is unavailable')
        reference=entry['path'].replace('\\','/')
        canonical=(f'sessions/{session_id}/'+physical.relative_to(sdir).as_posix()
                   if reference.startswith(f'sessions/{session_id}/') else
                   str(physical).replace('\\','/') if Path(reference).is_absolute() else physical.relative_to(sdir).as_posix())
        if reference!=canonical:
            raise ValueError('Artifact path identity changed')
        files={physical:entry['sha256']}
        for suffix,sha in entry.get('chart_files',{}).items():
            if entry.get('type')!='chart' or physical.suffix!='.html' or suffix not in {'.json','.png'}:
                raise ValueError('Chart file identity is invalid')
            files[physical.with_suffix(suffix)]=sha
        if any(path.resolve()!=path or not path.is_file() or 'sha256:'+hashlib.sha256(path.read_bytes()).hexdigest()!=sha
               for path,sha in files.items()):
            raise ValueError('Artifact identity changed')
        with rollback_atomic_writes():
            for path in files:unlink_with_rollback(path)
            write_text_atomic(manifest_path,json.dumps(manifest[:index]+manifest[index+1:],ensure_ascii=False,indent=2))
    return True


@_history_synchronized
def delete_session(session_id: str) -> bool:
    import shutil
    sdir = _session_location(session_id)
    resolved = sdir.resolve()
    if resolved.parent != sdir.parent.resolve() or resolved.name != session_id:
        raise ValueError("Invalid session directory")
    if not sdir.is_dir() or session_is_deleted(session_id):
        return False
    if not history_store.mark_deleted(sdir.parent, session_id, _read_meta_file(sdir)):
        return False
    # A deleted branch can itself be an ancestor of a live branch. Follow
    # lineage through tombstones when deciding whether its owner files remain.
    root = sdir.parent
    parents = {}
    live = set()
    for entry in root.iterdir():
        if entry.is_dir():
            meta = history_store.read_metadata(root, entry.name)
            if meta is None:
                meta = _read_meta_file(entry)
            if meta.get("forked_from"):
                parents[entry.name] = meta["forked_from"]
            if meta and not meta.get("deleted") and entry.name != session_id:
                live.add(entry.name)
    pending = list(live)
    while pending:
        parent = parents.get(pending.pop())
        if parent and parent not in live:
            live.add(parent)
            pending.append(parent)
    if session_id not in live:
        shutil.rmtree(sdir)
    return True


# ── 会话子目录路径 ─────────────────────────────────────────

def session_charts_dir(session_id: str) -> Path:
    return _session_location(session_id) / "charts"




# ── 分析记录归档 ──────────────────────────────────────────

def list_analyses(session_id: str = "") -> list[dict]:
    """Read saved replies through the same public view used by session refresh."""
    from data_agent.session.public_messages import public_messages

    results = []
    session_ids = [session_id] if session_id else [row["session_id"] for row in list_sessions()]
    for sid in session_ids:
        saved = load_session(sid)
        if not saved:
            continue
        for message in reversed(public_messages(saved["messages"], sid)):
            if message.get("role") == "assistant" and (message.get("answer_ref") or message.get("inherited_answer_ref")):
                results.append({"reply_id": message["reply_id"], "session_id": sid, "body": message["content"]})
    return results


def _extract_summary(messages: list[dict]) -> str:
    """提取第一条非命令用户消息的前 100 字符作为会话摘要。"""
    for msg in messages:
        if msg.get("role") != "user":
            continue
        content = msg.get("content", "")
        if not isinstance(content, str):
            continue
        text = content.strip()
        if not text or text.startswith("/"):
            continue
        return text[:100]
    return ""


# ── 序列化辅助 ────────────────────────────────────────────

def _message_records(messages):
    canonical = []
    for message in messages:
        item = dict(message)
        if item.get("answer_ref") or item.get("inherited_answer_ref"):
            item.pop("content", None)
        canonical.append(item)
    return canonical


def _serialize_messages(messages: list[dict]) -> list[dict]:
    # Large tool results already carry a verified reference when the loop
    # substitutes a preview. Persist the canonical message without a second cut.
    return [dict(message) for message in messages]


def _sanitize_messages(messages: list[dict]) -> list[dict]:
    """清洗消息历史：合并连续同 role 消息，删除空 assistant 消息。

    大多数 LLM API 要求 user/assistant 消息交替出现。
    此函数确保加载的会话历史格式合法。
    """
    if not messages:
        return messages

    # 第一步：删除 content 为空或 "None" 的尾部 user 消息（LLM 未响应的残留）
    while messages and messages[-1].get("role") == "user":
        last_content = messages[-1].get("content", "")
        if not last_content or last_content == "None":
            messages.pop()
        else:
            break

    # 第 1.5 步：剔除压缩合成 ACK（P1-6 子项 4）——它在合并清洗前被剔除，
    # 否则与紧随的真实回答合并成一条，回答的 reply_id 丢失、原答定位失配。
    from data_agent.session.public_messages import drop_compaction_acks

    messages = drop_compaction_acks(messages)

    # 第二步：合并连续同 role 的 user/assistant 消息
    if not messages:
        return messages
    merged: list[dict] = [messages[0]]
    for msg in messages[1:]:
        prev = merged[-1]
        if (msg["role"] == prev["role"] and msg["role"] in ("user", "assistant")
                and set(msg) <= {"role", "content"} and set(prev) <= {"role", "content"}
                and isinstance(msg.get("content"), str) and isinstance(prev.get("content"), str)):
            prev_content = prev.get("content", "") or ""
            cur_content = msg.get("content", "") or ""
            if cur_content:
                combined = f"{prev_content}\n{cur_content}" if prev_content else cur_content
                prev["content"] = combined
        else:
            merged.append(msg)

    return merged



@_history_synchronized
def commit_accepted_answer(session_id, messages, assistant_msg, state, answer, expected_history, metadata, *, interrupt_event, completed_run=None):
    """Persist original answer objects, then atomically publish the reference."""
    with _artifact_manifest_lock:
        import copy
        from data_agent.agent.publication.contracts import digest, encode, SCHEMA, ContractError
        from data_agent.utils.atomic_files import rollback_atomic_writes
        if interrupt_event.is_set():
            raise ContractError("cancelled", "本轮已停止。")
        sdir=_session_dir(session_id)
        current=_read_canonical_snapshot(sdir)
        if answer["schema"]!=SCHEMA or answer["session_id"]!=session_id or digest(answer["body"])!=answer["content_sha256"]:
            raise ValueError("Invalid accepted answer identity")
        path = sdir / "analyses" / ("answer_" + answer["answer_id"][-24:] + ".json")
        original_bytes = path.read_bytes() if path.exists() else None
        if original_bytes is not None and encode(json.loads(original_bytes)) != encode(answer):
            raise ValueError("Immutable accepted answer identity collision")
        existing = [m for m in current.messages if m.get("answer_id") == answer["answer_id"]]
        if existing:
            if len(existing) != 1 or _referenced_body(sdir, existing[0]) != answer["body"]:
                raise ValueError("Conflicting accepted answer replay")
            return copy.deepcopy(current.messages)
        if (current.revision, current.sha256) != (expected_history.revision, expected_history.sha256):
            raise CanonicalHistoryConflict("History changed before accepted answer commit")
        path_from_session = path.relative_to(sdir).as_posix()
        with rollback_atomic_writes():
            if original_bytes is None:
                _write_json_atomic(path, answer)
            raw = path.read_bytes()
            if (original_bytes is not None and raw != original_bytes
                    or encode(json.loads(raw)) != encode(answer)):
                raise OSError("Accepted answer could not be read back")
            reference = {key: answer[key] for key in ("answer_id", "snapshot_digest", "content_sha256")}
            reference.update(path=path_from_session, sha256="sha256:" + hashlib.sha256(raw).hexdigest())
            state_path = state.save()
            if encode(json.loads(state_path.read_bytes())) != encode(state.to_dict()):
                raise OSError("Analysis state could not be read back before publication.")
            message = dict(assistant_msg, content=answer["body"], answer_id=answer["answer_id"],
                           answer_ref=reference, answer_sha256=answer["content_sha256"])
            committed = copy.deepcopy(messages + [message])
            if interrupt_event.is_set():
                raise ContractError("cancelled", "本轮已停止。")
            try:
                save_session(committed, session_id, extra_meta=metadata,
                    expected_history_revision=current.revision, expected_history_sha256=current.sha256,
                    completed_run=completed_run)
            except Exception:
                if committed_answer_refs(session_id).count(reference) != 1:
                    raise
                # COMMIT may have succeeded before the caller observed an error.
                # Keep original bytes and return the committed identity.
                recovered = _read_canonical_snapshot(sdir)
                return recovered.messages
        return committed


def conversation_rounds(messages: list[dict]) -> list[list[dict]]:
    """Canonical original questions own their host confirmation controls."""
    rounds,current=[],[]
    has_original=False
    for message in messages:
        original=(message.get('role')=='user' and not (message.get('confirmation_request_id')
            or isinstance(message.get('confirmation_display'),dict)))
        if original and has_original:
            rounds.append(current)
            current=[]
        has_original=has_original or original
        current.append(message)
    if has_original:rounds.append(current)
    return rounds


