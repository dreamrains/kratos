"""会话持久化管理：以 sessions/<session_id>/ 为核心组织。"""

from __future__ import annotations

import json
import os
import hashlib
import logging
import uuid
import threading
from dataclasses import dataclass
from datetime import datetime
from functools import wraps
from pathlib import Path
from typing import Any, Optional

from data_agent.config import get_config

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
    """One deterministic view of the persisted JSON + JSONL conversation."""

    messages: list[dict]
    revision: int
    sha256: str
    message_count: int


class CanonicalHistoryConflict(RuntimeError):
    """Raised when a caller tries to replace a stale history snapshot."""


def _sessions_dir() -> Path:
    return get_config().sessions_resolved


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _session_dir(session_id: str) -> Path:
    if not session_id or session_id in {".", ".."} or any(c in session_id for c in "/\\:"):
        raise ValueError("Invalid session id")
    d = _sessions_dir() / session_id
    d.mkdir(parents=True, exist_ok=True)
    for sub in ("analyses", "charts"):
        (d / sub).mkdir(exist_ok=True)
    return d






# ── JSONL 追加式持久化 ──────────────────────────────────────

_JSONL_ROTATE_BYTES = 256 * 1024  # 256 KiB


def _read_jsonl(path: Path) -> list[dict]:
    """读取 JSONL 文件为消息列表。跳过损坏行。"""
    messages = []
    if not path.exists():
        return messages
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            messages.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return messages


def _history_sha256(messages: list[dict]) -> str:
    payload = json.dumps(
        messages,
        default=str,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _read_meta_file(sdir: Path) -> dict:
    path = sdir / "meta.json"
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _read_canonical_snapshot(sdir: Path) -> CanonicalHistorySnapshot:
    messages: list[dict] = []
    conv_path = sdir / "conversation.json"
    if conv_path.exists():
        try:
            value = json.loads(conv_path.read_text(encoding="utf-8"))
            if isinstance(value, list):
                messages.extend(item for item in value if isinstance(item, dict))
        except (json.JSONDecodeError, OSError):
            pass
    messages.extend(_read_jsonl(sdir / "conversation.jsonl"))
    meta = _read_meta_file(sdir)
    try:
        revision = max(0, int(meta.get("history_revision", 0)))
    except (TypeError, ValueError):
        revision = 0
    return CanonicalHistorySnapshot(
        messages=messages,
        revision=revision,
        sha256=_history_sha256(messages),
        message_count=len(messages),
    )


@_history_synchronized
def load_canonical_history(session_id: str) -> CanonicalHistorySnapshot:
    """Read the exact persisted history identity used by compaction and CAS."""
    return _read_canonical_snapshot(_session_dir(session_id))


def _write_json_atomic(path: Path, value: Any) -> None:
    from data_agent.utils.atomic_files import write_text_atomic

    if os.name == "nt" and len(str(path.resolve())) > 210:
        absolute = str(path.resolve())
        path = Path("\\\\?\\UNC\\" + absolute[2:] if absolute.startswith("\\\\") else "\\\\?\\" + absolute)
    write_text_atomic(path, json.dumps(value, ensure_ascii=False, indent=2))


def _refresh_history_identity(sdir: Path, session_id: str) -> CanonicalHistorySnapshot:
    snapshot = _read_canonical_snapshot(sdir)
    meta = _read_meta_file(sdir)
    recorded_sha256 = str(meta.get("history_sha256") or "")
    try:
        recorded_revision = max(0, int(meta.get("history_revision", 0)))
    except (TypeError, ValueError):
        recorded_revision = 0
    revision = recorded_revision + (1 if snapshot.sha256 != recorded_sha256 else 0)
    meta.update({
        "session_id": meta.get("session_id") or session_id,
        "saved_at": meta.get("saved_at") or _now_str(),
        "message_count": snapshot.message_count,
        "history_revision": revision,
        "history_sha256": snapshot.sha256,
    })
    _write_json_atomic(sdir / "meta.json", meta)
    return CanonicalHistorySnapshot(
        messages=snapshot.messages,
        revision=revision,
        sha256=snapshot.sha256,
        message_count=snapshot.message_count,
    )


@_history_synchronized
def _rotate_jsonl(session_id: str) -> None:
    """JSONL 超过阈值时合并到 conversation.json 并清空 JSONL。"""
    sdir = _session_dir(session_id)
    jsonl_path = sdir / "conversation.jsonl"
    conv_path = sdir / "conversation.json"

    jsonl_messages = _read_jsonl(jsonl_path)
    if not jsonl_messages:
        jsonl_path.unlink(missing_ok=True)
        return

    # 合并：JSON 中的旧消息 + JSONL 中的新消息
    json_messages = []
    if conv_path.exists():
        try:
            json_messages = json.loads(conv_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass

    all_messages = json_messages + jsonl_messages
    conv = _serialize_messages(all_messages)
    conv_path.write_text(
        json.dumps(conv, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    jsonl_path.unlink(missing_ok=True)
    _refresh_history_identity(sdir, session_id)


@_history_synchronized
def push_message(session_id: str, message: dict) -> None:
    """追加一条消息到 JSONL。快速的 per-turn 持久化。"""
    sdir = _session_dir(session_id)
    jsonl_path = sdir / "conversation.jsonl"
    line = json.dumps(message, default=str, ensure_ascii=False)
    try:
        with jsonl_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        return  # 写入失败不影响内存状态

    # 超过阈值时轮转
    try:
        if jsonl_path.stat().st_size > _JSONL_ROTATE_BYTES:
            _rotate_jsonl(session_id)
    except OSError:
        pass
    _refresh_history_identity(sdir, session_id)


@_history_synchronized
def ensure_native_session_identity(session_id: str, *, project_name: str | None) -> None:
    """Bind native protocol and initial project before the first durable append.

    Only the existing native execution owner calls this. Historical sessions
    are never upgraded, and an incomplete protocol write cannot admit a turn.
    """
    from data_agent.agent.publication.runtime import (
        SCHEMA, ReadOnlySessionError, is_read_only_session,
    )
    stored = load_session(session_id)
    if is_read_only_session(stored):
        raise ReadOnlySessionError("旧会话仅供查阅，请新建会话开始分析。")
    sdir = _session_dir(session_id)
    path = sdir / "meta.json"
    meta = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(meta, dict):
        raise ValueError("Native session protocol metadata is not an object")
    if meta.get("publication_schema") == SCHEMA:
        return
    # Explicit incompatible protocols and unmarked historical messages were
    # rejected above. Preserve every existing metadata field of a fresh host.
    _write_json_atomic(path, {**meta, "publication_schema": SCHEMA,
        "project_name": meta.get("project_name", project_name)})


@_history_synchronized
def push_messages(session_id: str, messages: list[dict]) -> None:
    """批量追加多条消息到 JSONL。"""
    sdir = _session_dir(session_id)
    jsonl_path = sdir / "conversation.jsonl"
    lines = []
    for msg in messages:
        lines.append(json.dumps(msg, default=str, ensure_ascii=False))
    try:
        with jsonl_path.open("a", encoding="utf-8") as f:
            for line in lines:
                f.write(line + "\n")
    except OSError:
        return

    try:
        if jsonl_path.stat().st_size > _JSONL_ROTATE_BYTES:
            _rotate_jsonl(session_id)
    except OSError:
        pass
    _refresh_history_identity(sdir, session_id)


# ── 会话保存与恢复 ────────────────────────────────────────

@_history_synchronized
def save_session(
    messages: list[dict],
    session_id: str,
    tag: str = "",
    data_file: str = "",
    extra_meta: Optional[dict] = None,
    merge_protect: bool = True,
    expected_history_revision: int | None = None,
    expected_history_sha256: str | None = None,
) -> str:
    """保存会话到 sessions/<session_id>/。写入 conversation.json 并清空 JSONL。

    包含合并保护：如果磁盘上的 conversation.json 比内存中的消息更多，
    说明会话历史可能在内存中丢失（如 AgentLoop 重建），此时合并而非覆盖。
    """
    sdir = _session_dir(session_id)
    current = _read_canonical_snapshot(sdir)
    previous_meta = _read_meta_file(sdir)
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

    # Merge protection: prevent data loss if in-memory messages are incomplete.
    # Rewind is an intentional truncation and must bypass this guard.
    if merge_protect:
        messages = _merge_protect_messages(sdir, messages)

    from data_agent.session.public_messages import assign_reply_ids, public_messages
    assign_reply_ids(messages)
    conv = _serialize_messages(messages)
    next_sha256 = _history_sha256(conv)
    recorded_sha256 = str(_read_meta_file(sdir).get("history_sha256") or "")
    next_revision = current.revision + (1 if next_sha256 != recorded_sha256 else 0)

    # 提取会话摘要：第一条非命令用户消息的前 100 字符
    summary = _extract_summary(public_messages(messages, session_id))

    # meta.json
    meta = {
        "session_id": session_id,
        "saved_at": _now_str(),
        "tag": tag,
        "data_file": data_file,
        "message_count": len(messages),
        "history_revision": next_revision,
        "history_sha256": next_sha256,
        "summary": summary,
        "project_name": selected_project,
    }
    # History edits must retain the protocol identity established by the owner.
    # Otherwise rewind silently turns a current session into a legacy read-only one.
    for key in ("forked_from", "branch_name", "publication_schema"):
        if key in previous_meta:
            meta[key] = previous_meta[key]
    meta.update(extra)
    # Callers may carry legacy metadata, but canonical identity is server-owned.
    meta["history_revision"] = next_revision
    meta["history_sha256"] = next_sha256
    meta["message_count"] = len(conv)
    # Write the canonical body first. If the metadata write is interrupted,
    # the content hash still detects the change on the next read/CAS attempt.
    _write_json_atomic(sdir / "conversation.json", conv)
    # JSONL 已合并到 JSON，先删除再发布对应 metadata，避免写入中断后
    # 同一消息同时存在于 JSON 和 JSONL。
    from data_agent.utils.atomic_files import unlink_with_rollback
    unlink_with_rollback(sdir / "conversation.jsonl")
    _write_json_atomic(sdir / "meta.json", meta)


    return session_id


@_history_synchronized
def load_session(session_id: str) -> Optional[dict]:
    """加载指定会话。自动检测 JSON/JSONL 格式并合并。自动清洗连续同 role 消息。"""
    sdir = _session_dir(session_id)
    meta_path = sdir / "meta.json"
    conv_path = sdir / "conversation.json"
    jsonl_path = sdir / "conversation.jsonl"

    # 至少要有一个持久化历史或元数据文件才能加载。
    if not meta_path.exists() and not conv_path.exists() and not jsonl_path.exists():
        return None

    meta = {}
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass

    snapshot = load_canonical_history(session_id)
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
    results = []
    filter_project = project_name
    for d in _sessions_dir().iterdir():
        if not d.is_dir():
            continue
        meta_path = d / "meta.json"
        if not meta_path.exists():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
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


@_history_synchronized
def branch_session(parent_id: str, branch_name: str = "", *, through_round: int | None = None) -> dict:
    """Inherit chat only; analysis authority belongs to the new session.

    ``through_round`` is the number of original-question rounds inherited. The
    branch keeps that prefix and pre-fills the question the user branches *at* -
    the round right after the inherited prefix. Selecting the first question
    therefore yields an empty prefix and pre-fills that first question; selecting
    the second keeps only the first and pre-fills the second. The parent keeps
    its complete history and answers either way.
    """
    from copy import deepcopy
    parent_data = load_session(parent_id)
    if parent_data is None:
        return {"success": False, "message": f"Session {parent_id} not found"}
    conv = deepcopy(load_canonical_history(parent_id).messages)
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
    from data_agent.agent.publication.contracts import SCHEMA
    current = parent_data.get("publication_schema") == SCHEMA
    archives = {}
    try:
        if current:
            from data_agent.agent.publication.accepted_answers import read_answer
            for message in conv:
                if message.get("answer_ref"):
                    answer = read_answer(parent_id, message["answer_ref"])
                    if answer["body"] != message.get("content"):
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
             "project_name": parent_data.get("project_name")}
    if current:
        extra["publication_schema"] = SCHEMA
    save_session(conv, new_id, tag=branch_name or f"branch-{new_id[:6]}",
                 data_file="", extra_meta=extra, merge_protect=False)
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
        meta_path = d / "meta.json"
        if not meta_path.exists():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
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
    manifest_path = _session_dir(session_id) / "artifacts.json"
    if not manifest_path.exists():
        return []
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def delete_artifact(session_id: str, artifact_id: str) -> bool:
    """Delete the exact registered identity, independent of public list order."""
    from data_agent.session.artifact_paths import resolve_reference
    from data_agent.utils.atomic_files import rollback_atomic_writes,unlink_with_rollback,write_text_atomic
    if not isinstance(artifact_id,str) or not artifact_id:return False
    sdir=_session_dir(session_id).resolve()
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


def delete_session(session_id: str) -> bool:
    import shutil
    sdir = _sessions_dir() / session_id
    if sdir.exists():
        shutil.rmtree(sdir)
        return True
    return False


# ── 会话子目录路径 ─────────────────────────────────────────

def session_charts_dir(session_id: str) -> Path:
    d = _session_dir(session_id) / "charts"
    d.mkdir(exist_ok=True)
    return d




# ── 分析记录归档 ──────────────────────────────────────────

def archive_analysis(
    session_id: str,
    data_file: str,
    summary: str,
    insights: list[dict],
    tools_used: list[str],
) -> str:
    """将分析结果归档到会话的 analyses/ 目录。"""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    archive_id = f"ana_{ts}_{uuid.uuid4().hex[:4]}"
    data = {
        "archive_id": archive_id,
        "timestamp": _now_str(),
        "session_id": session_id,
        "data_file": data_file,
        "summary": summary,
        "insights": insights,
        "tools_used": tools_used,
    }
    sdir = _session_dir(session_id)
    (sdir / "analyses").mkdir(exist_ok=True)
    path = sdir / "analyses" / f"{archive_id}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return archive_id


def list_analyses(session_id: str = "") -> list[dict]:
    """列出分析记录。"""
    results = []
    sessions = [_sessions_dir() / session_id] if session_id else list(_sessions_dir().iterdir())

    for sdir in sessions:
        if not sdir.is_dir():
            continue
        analyses_dir = sdir / "analyses"
        if not analyses_dir.exists():
            continue
        for f in sorted(analyses_dir.glob("*.json"), reverse=True):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                results.append({
                    "archive_id": data.get("archive_id", ""),
                    "timestamp": data.get("timestamp", ""),
                    "session_id": data.get("session_id", ""),
                    "data_file": data.get("data_file", ""),
                    "summary": (data.get("summary", "") or "")[:100],
                    "tools_used": data.get("tools_used", []),
                })
            except (json.JSONDecodeError, OSError):
                continue

    results.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
    return results


# ── 合并保护 ─────────────────────────────────────────────

def _merge_protect_messages(sdir: Path, messages: list[dict]) -> list[dict]:
    """Keep persisted history authoritative without a message-count heuristic."""
    existing = _read_canonical_snapshot(sdir).messages
    if not existing or not messages:
        return messages

    if _history_sha256(existing) == _history_sha256(messages):
        return messages

    shared = min(len(existing), len(messages))
    disk_prefix = _history_sha256(existing[:shared])
    memory_prefix = _history_sha256(messages[:shared])
    if disk_prefix == memory_prefix:
        # An exact prefix relationship is closed-class: retain the longer tail.
        return existing if len(existing) > len(messages) else messages

    detail = {
        "disk_count": len(existing),
        "memory_count": len(messages),
        "disk_sha256": _history_sha256(existing),
        "memory_sha256": _history_sha256(messages),
    }
    if len(existing) > len(messages):
        # A shorter divergent cache cannot prove an authorized truncation.
        logger.warning(
            "Merge protection kept longer divergent canonical history",
            extra={"extra_data": detail},
        )
        return existing

    # Equal/longer complete replacements remain a supported save_session
    # contract (for example memory-candidate reindexing). The content hashes
    # make the change explicit; concurrent sensitive paths must provide CAS.
    logger.info(
        "Canonical history accepted divergent complete replacement",
        extra={"extra_data": detail},
    )
    return messages


# ── 摘要提取 ─────────────────────────────────────────────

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
def commit_accepted_answer(session_id, messages, assistant_msg, state, answer, expected_history, metadata, *, interrupt_event):
    """CAS commit through the existing history/state files, with rollback."""
    with _artifact_manifest_lock:
        import copy
        from data_agent.agent.publication.contracts import digest, encode, SCHEMA, ContractError
        from data_agent.utils.atomic_files import rollback_atomic_writes
        if interrupt_event.is_set():
            raise ContractError("cancelled", "本轮已停止。")
        sdir=_session_dir(session_id)
        current=_read_canonical_snapshot(sdir)
        if (current.revision,current.sha256)!=(expected_history.revision,expected_history.sha256):
            raise CanonicalHistoryConflict("History changed before accepted answer commit")
        if answer["schema"]!=SCHEMA or answer["session_id"]!=session_id or digest(answer["body"])!=answer["content_sha256"]:
            raise ValueError("Invalid accepted answer identity")
        old_refs, old_updated = state.accepted_answers, state.updated_at
        path=sdir/"analyses"/("answer_"+answer["answer_id"][-24:]+".json")
        original_bytes = path.read_bytes() if path.exists() else None
        if original_bytes is not None and encode(json.loads(original_bytes)) != encode(answer):
            raise ValueError("Immutable accepted answer identity collision")
        existing = [m for m in current.messages if m.get("answer_id") == answer["answer_id"]]
        if existing:
            if len(existing) != 1 or existing[0].get("content") != answer["body"]:
                raise ValueError("Conflicting accepted answer replay")
            return copy.deepcopy(current.messages)
        host = answer['source_snapshot']
        path_from_session = path.relative_to(sdir).as_posix()
        try:
            with rollback_atomic_writes():
                if original_bytes is None:
                    _write_json_atomic(path, answer)
                raw = path.read_bytes()
                if (original_bytes is not None and raw != original_bytes
                        or encode(json.loads(raw)) != encode(answer)):
                    raise OSError("Accepted answer could not be read back")
                reference = {key: answer[key] for key in ("answer_id", "snapshot_digest", "content_sha256")}
                reference.update(path=path_from_session, sha256="sha256:"+hashlib.sha256(raw).hexdigest())
                state.accepted_answers = [r for r in old_refs if r["answer_id"] != reference["answer_id"]] + [reference]
                state_path = state.save()
                if encode(json.loads(state_path.read_bytes())) != encode(state.to_dict()):
                    raise OSError("Accepted answer state could not be read back")
                message = dict(assistant_msg, content=answer["body"], answer_id=answer["answer_id"],
                               answer_ref=reference, answer_sha256=answer["content_sha256"])
                committed = copy.deepcopy(messages + [message])
                register_artifact(session_id, f"sessions/{session_id}/{path_from_session}",
                                  "accepted_answer", "当前接受答案与事实引用")
                save_session(committed,session_id,extra_meta=metadata,merge_protect=False,
                    expected_history_revision=current.revision,expected_history_sha256=current.sha256)
                saved = _read_canonical_snapshot(sdir)
                saved_meta = _read_meta_file(sdir)
                if (encode(saved.messages) != encode(committed)
                        or saved.revision != current.revision + 1
                        or saved_meta.get('history_sha256') != saved.sha256
                        or saved_meta.get('message_count') != len(committed)):
                    raise OSError('Accepted answer history could not be read back')
                if interrupt_event.is_set():
                    raise ContractError("cancelled", "本轮已停止。")
        except BaseException:
            state.accepted_answers, state.updated_at = old_refs, old_updated
            raise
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


