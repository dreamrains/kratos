"""File upload staging, session binding, and deterministic ingestion."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import threading
import uuid

from flask import Blueprint, jsonify, request

from data_agent.config import get_config
from data_agent.file_formats import SUPPORTED_DATA_EXTENSIONS

uploads_bp = Blueprint("uploads", __name__)

ALLOWED_EXTENSIONS = SUPPORTED_DATA_EXTENSIONS
_UPLOAD_ID_RE = re.compile(r"[0-9a-f]{32}")
_SESSION_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")
_UPLOAD_BIND_LOCK = threading.RLock()


class UploadBindingError(ValueError):
    """A structured upload reference is invalid or no longer claimable."""


class UploadIngestionError(ValueError):
    """A claimed upload could not be loaded into its owning session."""


@dataclass(frozen=True)
class BoundUpload:
    upload_id: str
    session_id: str
    filename: str
    path: Path
    size: int
    sha256: str
    record_path: Path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _pending_uploads_dir() -> Path:
    root = get_config().sessions_resolved / ".pending_uploads"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _normalise_filename(value: str) -> str:
    raw = str(value or "").strip()
    portable = raw.replace("\\", "/")
    name = PurePosixPath(portable).name
    if not name or name in {".", ".."} or name != portable:
        raise UploadBindingError("Invalid upload filename")
    if any(ord(char) < 32 for char in name):
        raise UploadBindingError("Invalid upload filename")
    return name


def _validate_upload_id(value: object) -> str:
    upload_id = str(value or "").strip().lower()
    if not _UPLOAD_ID_RE.fullmatch(upload_id):
        raise UploadBindingError("Invalid upload_id")
    return upload_id


def _validate_session_id(value: object) -> str:
    session_id = str(value or "").strip()
    if not _SESSION_ID_RE.fullmatch(session_id):
        raise UploadBindingError("Invalid session_id for upload binding")
    return session_id


def _write_json_atomic(path: Path, payload: dict) -> None:
    from data_agent.utils.atomic_files import write_text_atomic
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2))


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return f"sha256:{digest.hexdigest()}"


def _read_upload_record(directory: Path, upload_id: str) -> dict:
    record_path = directory / "upload.json"
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UploadBindingError(f"Upload {upload_id} is not available") from exc
    if record.get("upload_id") != upload_id:
        raise UploadBindingError(f"Upload {upload_id} has invalid metadata")
    filename = _normalise_filename(record.get("filename", ""))
    file_path = directory / filename
    if not file_path.is_file():
        raise UploadBindingError(f"Upload {upload_id} is not available")
    return record


def _bound_upload(directory: Path, session_id: str, record: dict) -> BoundUpload:
    filename = _normalise_filename(record.get("filename", ""))
    return BoundUpload(
        upload_id=str(record["upload_id"]),
        session_id=session_id,
        filename=filename,
        path=directory / filename,
        size=int(record.get("size") or 0),
        sha256=str(record.get("sha256") or ""),
        record_path=directory / "upload.json",
    )


def _verify_upload_payload(directory: Path, record: dict) -> None:
    filename = _normalise_filename(record.get("filename", ""))
    path = directory / filename
    expected_size = int(record.get("size") or -1)
    expected_hash = str(record.get("sha256") or "")
    try:
        actual_size = path.stat().st_size
        actual_hash = _sha256_file(path)
    except OSError as exc:
        raise UploadBindingError(f"Upload {record.get('upload_id')} is not available") from exc
    if actual_size != expected_size or actual_hash != expected_hash:
        raise UploadBindingError(f"Upload {record.get('upload_id')} failed integrity verification")


def bind_uploads_to_session(session_id: str, references: object) -> list[BoundUpload]:
    """Atomically claim opaque upload tickets for exactly one session."""

    if references in (None, []):
        return []
    if not isinstance(references, list) or len(references) > 20:
        raise UploadBindingError("uploads must be a list containing at most 20 items")
    safe_session_id = _validate_session_id(session_id)

    parsed: list[tuple[str, str]] = []
    seen: set[str] = set()
    for reference in references:
        if not isinstance(reference, dict):
            raise UploadBindingError("Each upload reference must be an object")
        upload_id = _validate_upload_id(reference.get("upload_id"))
        filename = _normalise_filename(reference.get("filename", ""))
        if upload_id in seen:
            raise UploadBindingError(f"Duplicate upload_id: {upload_id}")
        seen.add(upload_id)
        parsed.append((upload_id, filename))

    pending_root = _pending_uploads_dir()
    session_uploads = get_config().sessions_resolved / safe_session_id / "uploads"

    with _UPLOAD_BIND_LOCK:
        prepared: list[tuple[str, str, Path, dict, bool]] = []
        for upload_id, expected_filename in parsed:
            pending_dir = pending_root / upload_id
            bound_dir = session_uploads / upload_id
            if bound_dir.is_dir():
                record = _read_upload_record(bound_dir, upload_id)
                if record.get("session_id") != safe_session_id:
                    raise UploadBindingError(f"Upload {upload_id} is not available")
                from_pending = False
            elif pending_dir.is_dir():
                record = _read_upload_record(pending_dir, upload_id)
                from_pending = True
            else:
                raise UploadBindingError(f"Upload {upload_id} is not available")
            if record.get("filename") != expected_filename:
                raise UploadBindingError(f"Upload {upload_id} filename does not match its ticket")
            _verify_upload_payload(bound_dir if not from_pending else pending_dir, record)
            prepared.append((upload_id, expected_filename, bound_dir, record, from_pending))

        session_uploads.mkdir(parents=True, exist_ok=True)
        bound: list[BoundUpload] = []
        for upload_id, _filename, bound_dir, record, from_pending in prepared:
            if from_pending:
                (pending_root / upload_id).replace(bound_dir)
            record.update({
                "status": record.get("status") if record.get("status") == "loaded" else "claimed",
                "session_id": safe_session_id,
                "claimed_at": record.get("claimed_at") or _now(),
            })
            _write_json_atomic(bound_dir / "upload.json", record)
            bound.append(_bound_upload(bound_dir, safe_session_id, record))
        return bound


def _dataset_name_for_upload(filename: str, existing: set[str]) -> str:
    stem = Path(filename).stem.strip() or "data"
    candidate = stem
    index = 2
    while candidate in existing or f"{candidate}__raw" in existing:
        candidate = f"{stem}_{index}"
        index += 1
    return candidate


def _update_ingestion_record(upload: BoundUpload, **updates) -> dict:
    record = _read_upload_record(upload.record_path.parent, upload.upload_id)
    record.update(updates)
    record["updated_at"] = _now()
    _write_json_atomic(upload.record_path, record)
    return record


def ingest_bound_uploads(agent_loop, uploads: list[BoundUpload]) -> str:
    """Load claimed files before analysis planning and return trusted turn context."""

    if not uploads:
        return ""

    from data_agent.agent.context import use_agent_context
    from data_agent.session.history import _session_dir
    from data_agent.session.workspace import workspace
    from data_agent.tools.data_io import load_data
    from data_agent.utils.atomic_files import write_text_atomic

    loaded: list[tuple[BoundUpload, str, str]] = []
    record_snapshots: dict[str, dict] = {}
    # A retry of an upload that is already present must not retire a newer
    # plan.  Inspect only ticket metadata plus the currently readable names;
    # perform the authoritative scope transition only when bytes still need
    # to enter this workspace.
    with use_agent_context(agent_loop.context):
        inventory = workspace._bound_upload_inventory()
        readable = set(inventory)
        needs_ingestion = False
        for upload in uploads:
            record = _read_upload_record(upload.record_path.parent, upload.upload_id)
            _verify_upload_payload(upload.record_path.parent, record)
            record_snapshots[upload.upload_id] = dict(record)
            if (
                record.get("status") != "loaded"
                or str(record.get("dataset_name") or "") not in readable
            ):
                needs_ingestion = True
        baseline_datasets = set(readable)
        prior_objects = [name for name, eligible in inventory.items() if eligible]
        workspace_meta_path = _session_dir(agent_loop.session_id) / "workspace_meta.json"
        workspace_meta_before = (
            workspace_meta_path.read_text(encoding="utf-8")
            if workspace_meta_path.exists()
            else None
        )
    retirement = {"retired": False}
    if needs_ingestion:
        # A new bound upload changes the data basis for the session. Retire
        # the old execution plan so the authoritative scope can accept the
        # new immutable raw snapshot and its analysis copy.
        retirement = agent_loop.prepare_for_bound_upload()
    try:
        with use_agent_context(agent_loop.context):
            existing = set(workspace.list_datasets())
            for upload in uploads:
                record = _read_upload_record(upload.record_path.parent, upload.upload_id)
                recorded_dataset = str(record.get("dataset_name") or "")
                if record.get("status") == "loaded" and recorded_dataset in existing:
                    loaded.append((upload, recorded_dataset, "already loaded from an earlier retry"))
                    continue

                dataset_name = _dataset_name_for_upload(upload.filename, existing)
                from data_agent.tools.registry import ToolResult
                loaded_result = load_data(str(upload.path), name=dataset_name)
                loaded_result = loaded_result if isinstance(loaded_result, ToolResult) else ToolResult.from_str(str(loaded_result))
                result = loaded_result.summary
                if (loaded_result.data or {}).get("error"):
                    raise UploadIngestionError(
                        f"Uploaded file {upload.filename} could not be loaded: {result}"
                    )

                existing = set(workspace.list_datasets())
                for name, info in workspace.list_datasets().items():
                    metadata = info.get("metadata") if isinstance(info, dict) else {}
                    if str((metadata or {}).get("_source_path") or "") == str(upload.path):
                        workspace.set_metadata(name, "_upload_id", upload.upload_id)
                        workspace.set_metadata(name, "_original_filename", upload.filename)
                        workspace.set_metadata(name, "_source_sha256", upload.sha256)
                workspace.save_meta(upload.session_id)
                _update_ingestion_record(
                    upload,
                    status="loaded",
                    dataset_name=dataset_name,
                    loaded_at=_now(),
                    error="",
                )
                loaded.append((upload, dataset_name, result))
    except Exception as exc:
        # Loading and metadata publication form one transaction from the
        # caller's perspective.  Remove all datasets created by this batch,
        # restore ticket records, then reactivate the exact prior plan/scope.
        compensation_errors: list[str] = []
        try:
            with use_agent_context(agent_loop.context):
                for name in set(workspace.list_datasets()) - baseline_datasets:
                    workspace.remove(name)
            if workspace_meta_before is None:
                workspace_meta_path.unlink(missing_ok=True)
            else:
                write_text_atomic(workspace_meta_path, workspace_meta_before)
        except Exception as cleanup_exc:
            compensation_errors.append(f"workspace:{cleanup_exc}")
        for upload in uploads:
            try:
                original = dict(record_snapshots[upload.upload_id])
                if original.get("status") != "loaded":
                    original.update({
                        "status": "failed",
                        "error": str(exc)[:2000],
                        "updated_at": _now(),
                    })
                _write_json_atomic(upload.record_path, original)
            except Exception as record_exc:
                compensation_errors.append(f"ticket:{upload.upload_id}:{record_exc}")
        try:
            rollback = agent_loop.rollback_bound_upload(retirement)
            if retirement.get("retired") and not (
                rollback.get("restored") or rollback.get("reason") == "already_restored"
            ):
                compensation_errors.append(f"plan:{rollback.get('reason')}")
        except Exception as rollback_exc:
            compensation_errors.append(f"plan:{rollback_exc}")
        detail = f"Upload ingestion failed: {exc}"
        if compensation_errors:
            detail += "; compensation incomplete: " + " | ".join(compensation_errors)
        raise UploadIngestionError(detail) from exc

    invalidate = getattr(agent_loop, "invalidate_prompt_cache", None)
    if callable(invalidate):
        invalidate()

    agent_loop._current_uploads={"uploads":[{"upload_id":u.upload_id,"filename":u.filename,"sha256":u.sha256,"dataset":name}
        for u,name,_ in loaded],"prior_objects":prior_objects}
    configure_upload_confirmation(agent_loop)
    agent_loop._bind_current_uploads=lambda user,bindings,intent=None: prepare_upload_bindings(agent_loop,loaded,user,bindings,intent)

    lines = [
        "<uploaded_data_context>",
        "The server verified these attachment tickets and they are already loaded into this session before analysis planning.",
        "Use the listed dataset names directly. Do not ask the user for file paths and do not reload the same attachments.",
    ]
    for upload, dataset_name, result in loaded:
        compact_result = result[:3500]
        lines.append(
            f"- {upload.filename} -> dataset `{dataset_name}` "
            f"(upload_id={upload.upload_id}, sha256={upload.sha256})\n{compact_result}"
        )
    lines.append("</uploaded_data_context>")
    return "\n".join(lines)


def _explicit_upload_object(row, user_input):
    """Validate the semantic proposal's exact original object reference."""
    from data_agent.agent.publication.contracts import ContractError, fields, text
    fields(row, {"upload_id", "dataset", "relation", "exact_span"}, {"object_span"})
    if "object_span" not in row:
        return False
    reference = text(row["object_span"], limit=128)
    span = text(row["exact_span"], limit=4000)
    if reference != row["dataset"] or reference not in span or user_input.count(span) != 1 or user_input.count(reference) != 1:
        raise ContractError("upload_object_ref", "对象引用必须是本轮唯一原文中的精确业务别名。")
    return True


def _upload_relation_unresolved(row, loaded, prior, user_input):
    explicit = _explicit_upload_object(row, user_input)
    return row["relation"] == "replace" and not explicit and (len(loaded) != 1 or prior != [row["dataset"]])


def _project_current_upload_targets(intent, aliases):
    """Project only this turn's proposals through a verified upload transaction.

    Keys are exact loaded object names, never filenames or prose matches.
    Existing requirements and reuse/withdraw targets are not retargeted.
    """
    if intent is None:
        return
    for row in getattr(intent,"requested_outputs",[]):
        if row.get("op", "add") not in {"add", "replace"}:
            continue
        scope = row.get("business_scope")
        if not isinstance(scope, dict):
            continue
        if isinstance(scope.get("datasets"), list):
            scope["datasets"] = [aliases.get(name, name) for name in scope["datasets"]]
        operation = scope.get("operation", {})
        arguments = operation.get("arguments") if isinstance(operation, dict) else None
        if isinstance(arguments, dict):
            for key in ("name", "other_name"):
                if isinstance(arguments.get(key), str) and arguments[key] in aliases:
                    arguments[key] = aliases[arguments[key]]
    for row in getattr(intent,"measurement_mappings",[]):
        if row.get("dataset") in aliases:
            row["dataset"] = aliases[row["dataset"]]



UPLOAD_OBJECT_BINDING_SOURCE = "host_upload_object_binding.v1"
UPLOAD_OBJECT_BINDING_SPEC = "upload_object_binding.v1"


def _object_contract(code, message):
    from data_agent.agent.publication.contracts import ContractError
    return ContractError(code, message, fault_scope="call", recoverability="correct_proposal")


def _object_context(subject):
    from data_agent.agent.context import get_current_context
    context = getattr(subject, "context", subject)
    if context is None or get_current_context() is not context:
        raise _object_contract("upload_object_context", "附件对象证明没有本次真实会话上下文。")
    scope = context.workspace_scope
    if scope is None or scope.phase == "error":
        raise _object_contract("upload_object_permission", "附件对象的当前权限不可核。")
    return context


def _object_permission(context):
    cfg = get_config()
    return {"session_id": context.session_id, "project_name": context.project_name or "",
            "project_root": str(cfg.project_resolved.resolve()),
            "sessions_root": str(cfg.sessions_resolved.resolve()),
            "scope": "current_session_upload_object_metadata"}


def _object_root(context):
    from data_agent.agent.publication.turns import current_request_root
    from data_agent.session.history import load_canonical_history
    history = load_canonical_history(context.session_id)
    root = current_request_root(context.analysis_state, history.messages)
    if root is None:
        raise _object_contract("upload_object_origin", "附件对象选择没有唯一当前原请求。")
    return history, root


def _object_identity(context, name):
    identity = context.workspace._publication_data_identity(name)
    if (not identity.get("version_id") or not identity.get("fingerprint")
            or not context.workspace._receipt_identity_matches(name, identity)
            or not context.workspace._publication_persisted_identity_matches(name, identity)):
        raise _object_contract("upload_object_identity", "附件对象的真实版本或持久原件不可核。")
    return identity


def _object_ticket(context, upload_id):
    upload_id = _validate_upload_id(upload_id)
    own = (get_config().sessions_resolved / _validate_session_id(context.session_id) / "uploads").resolve()
    directory = own / upload_id
    if directory.is_symlink() or not directory.resolve().is_relative_to(own) or (directory / "upload.json").is_symlink():
        raise _object_contract("upload_object_ticket", "附件票据不是本会话的实际原件。")
    try:
        record = _read_upload_record(directory, upload_id)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise _object_contract("upload_object_ticket", "附件登记原件不可核。") from exc
    path = directory / record["filename"]
    if path.is_symlink() or not path.resolve().is_relative_to(directory.resolve()):
        raise _object_contract("upload_object_ticket", "附件原件路径不属于本票据。")
    if record.get("session_id") != context.session_id or record.get("status") != "loaded":
        raise _object_contract("upload_object_ticket", "附件没有本会话已验票的实际加载版本。")
    try:
        _verify_upload_payload(directory, record)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise _object_contract("upload_object_ticket", "附件实际字节与原登记不一致。") from exc
    from data_agent.agent.publication.contracts import digest
    dataset = record.get("dataset_name")
    if not isinstance(dataset, str) or not dataset:
        raise _object_contract("upload_object_ticket", "附件缺少真实加载对象。")
    return {"upload_id": upload_id, "filename": record["filename"], "sha256": record["sha256"],
            "size": record["size"], "source_id": digest(str(path.resolve())),
            "loaded_dataset": dataset, "loaded_identity": _object_identity(context, dataset)}


def resolve_upload_source_reference(context, upload_id):
    """Resolve one already permitted session ticket, never a filesystem fallback.

    Tool/frame/C14 admission and object-choice consumption remain with their
    original owners. This selects the exact resource of a loaded upload only.
    """
    context = _object_context(context)
    ticket = _object_ticket(context, upload_id)
    own = (get_config().sessions_resolved / _validate_session_id(context.session_id) / "uploads").resolve()
    path = own / ticket["upload_id"] / ticket["filename"]
    # _object_ticket already checked the real record, symlink boundaries,
    # payload SHA/size and the durable loaded version before returning metadata.
    return path.resolve()


def _object_options(payload):
    from itertools import product
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.confirmation.models import ConfirmationOption
    relations = payload["relations"]
    count = 1
    for relation in relations:
        count *= len(relation["candidates"])
    if count > 128:
        raise _object_contract("upload_object_limit", "附件对象映射组合超过原128项上限；请分批明确。")
    filenames = [ticket["filename"] for ticket in payload["uploads"].values()]
    def label(row):
        ticket = payload["uploads"][row["upload_id"]]
        source = ticket["filename"]
        if filenames.count(source) > 1:
            source += "（已加载对象：" + ticket["loaded_dataset"] + "）"
        return source + " → " + row["dataset"]
    result = []
    for names in product(*(r["candidates"] for r in relations)):
        if len(set(names)) != len(names):
            continue
        rows = [{"upload_id": r["upload_id"], "dataset": name, "relation": "replace"}
                for r, name in zip(relations, names)]
        result.append(ConfirmationOption(
            "；".join(label(row) for row in rows),
            encode(rows), "只选择附件对应的旧对象；不确认公式、必要结果范围或数据操作已经完成。"))
    if not result:
        raise _object_contract("upload_object_conflict", "附件与旧对象没有互不冲突的完整映射。")
    return tuple(result)


def _object_literal_targets(context, original, candidates, filenames=()):
    """Count independent literal aliases outside real filenames/longer aliases.

    These are identity spans, not an interpretation of the user's action.
    A known alias used as a prefix of another object never names both objects.
    """
    def spans(value):
        start = 0
        while value and (index := original.find(value, start)) >= 0:
            yield index, index + len(value)
            start = index + len(value)
    aliases = set(context.workspace._publication_source_identities()) | set(candidates)
    file_ranges = [span for filename in filenames if isinstance(filename, str) for span in spans(filename)]
    named = []
    for name in candidates:
        covered = file_ranges + [span for alias in aliases if len(alias) > len(name) and name in alias
                                 for span in spans(alias)]
        independent = [span for span in spans(name)
                       if not any(start <= span[0] and span[1] <= end for start, end in covered)]
        if len(independent) == 1:
            named.append(name)
    return named


def _object_single_business_source(context, frame, prior, *, own_input=None):
    """D10 uploads-only identity predicate, never a historical product resolver.

    All real directory names and choices survive. Only a complete same-name
    source chain can establish the existing single-object direct relation.
    Missing evidence returns no relation; ordinary explicit/card routes remain.
    """
    from copy import deepcopy
    import hashlib
    from data_agent.agent.publication.contracts import digest, encode
    from data_agent.agent.publication.facts import MAX_RESULT_BYTES
    from data_agent.agent.publication.native import operation_spec
    from data_agent.agent.publication.requirements import _source, target_datasets
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.session.history import read_canonical_transcript
    from data_agent.tools.file_ops import _safe_path

    try:
        context = _object_context(context)
        history, current = _object_root(context)
        if (frame is None or frame.session_id != context.session_id
                or frame.request_id != current['source_message_ref']
                or not prior or len(set(prior)) != len(prior)):
            return None
        state = context.analysis_state
        revision = state.requirement_revision
        permission = _object_permission(context)
        roots = {r['id']: deepcopy(r) for r in state.answer_requirements if r.get('request_root')}
        if len(roots) != sum(bool(r.get('request_root')) for r in state.answer_requirements):
            return None
        receipts = {r['id']: r for r in state.tool_receipts}
        if len(receipts) != len(state.tool_receipts):
            return None
        receipt_positions = {r['id']: index for index, r in enumerate(state.tool_receipts)}
        by_request, by_source = {}, {}
        for receipt in receipts.values():
            by_request.setdefault(receipt.get('request_requirement_id'), []).append(receipt)
        for root in roots.values():
            by_source.setdefault(root.get('source_message_ref'), []).append(root)
        used, owners = set(), set()
        for req in state.answer_requirements:
            names = set(target_datasets(req)) | set(req.get('source_data_identities', {}))
            request = req.get('business_request', {})
            if (req.get('request_root') and req.get('business_requirement_id') == req['id']
                    and request.get('action') != 'start_analysis'):
                return None  # Missing original ownership evidence cannot prove historical absence.
            if request.get('action') == 'start_analysis':
                original_names = request.get('arguments', {}).get('datasets')
                if not isinstance(original_names, list) or any(not isinstance(n, str) for n in original_names):
                    return None
                names.update(original_names)
            for change in req.get('business_changes', []):
                if change.get('operation') == 'replace_source':
                    if not all(isinstance(change.get(key), str) for key in ('data', 'replacement')):
                        return None
                    names.update((change['data'], change['replacement']))
            relevant = names.intersection(prior)
            if not relevant:
                continue
            owner_id = req.get('business_requirement_id')
            if not owner_id or owner_id not in roots:
                return None
            used.update(relevant)
            owners.add(owner_id)
        if len(owners) != 1:
            return None
        owner = roots[owners.pop()]
        sources = owner.get('source_data_identities', {})
        if (owner.get('lifecycle_status') != 'active' or owner.get('business_requirement_id') != owner['id']
                or len(sources) != 1 or set(target_datasets(owner)) != set(sources)):
            return None
        slot, = sources
        if slot not in prior or used != {slot}:
            return None  # A technical name used by any business is an independent candidate.
        linked = {current.get('prior_business_requirement_id'), current.get('business_requirement_id'),
                  current.get('business_request', {}).get('owner_id')}
        if owner['id'] not in linked:
            return None
        changes = owner.get('business_changes', [])
        if any(c.get('operation') != 'replace_source' or c.get('data') != slot
               or c.get('replacement') != slot or not c.get('reload_receipt_id') for c in changes):
            return None
        origin = changes[0]['old_identity'] if changes else sources[slot]
        versions = [origin]
        request_sources = [owner['source_message_ref']]
        reload_events = set()
        for change in changes:
            if (change['old_identity'] != versions[-1] or change['new_identity'] == change['old_identity']
                    or change['source_message_ref'] in request_sources
                    or change['reload_receipt_id'] in reload_events):
                return None
            versions.append(change['new_identity'])
            request_sources.append(change['source_message_ref'])
            reload_events.add(change['reload_receipt_id'])
        if versions[-1] != sources[slot]:
            return None

        own = (get_config().sessions_resolved / context.session_id).resolve()
        observed = {}
        def raw_original(reference, prefix, expected=None):
            lexical = Path(reference)
            if not lexical.is_absolute():
                lexical = own / lexical
            if (not lexical.is_relative_to(own) or '..' in lexical.parts
                    or any(p.is_symlink() for p in (lexical, *lexical.parents) if p.is_relative_to(own))):
                raise ValueError('upload lineage original is not an owned physical path')
            # Tool originals retain their existing artifact permission resolver.
            # Workspace metadata/tickets are the original host control plane,
            # not newly model-readable artifacts or filesystem fallbacks.
            path = lexical.resolve() if prefix in {'.', 'uploads'} else _safe_path(reference)
            if (not path.resolve().is_relative_to(own / prefix)
                    or not path.is_file() or path.stat().st_size > MAX_RESULT_BYTES):
                raise ValueError('upload lineage original outside bounded owned source')
            raw = path.read_bytes()
            actual = 'sha256:' + hashlib.sha256(raw).hexdigest()
            if len(raw) > MAX_RESULT_BYTES or expected and actual != expected:
                raise ValueError('upload lineage original digest changed')
            observed[path] = actual
            return raw

        metadata = json.loads(raw_original('workspace_meta.json', '.'))
        inventory = context.workspace._bound_upload_inventory()
        actual_identities = {name: _object_identity(context, name) for name in prior}
        if any(not inventory.get(name) or metadata.get(name, {}).get('data_identity') != identity
               for name, identity in actual_identities.items()):
            return None
        tickets = {}
        def physical(identity):
            origins = identity.get('source_origins', [])
            if len(origins) != 1 or origins[0].get('kind') != 'uploaded_file':
                raise ValueError('upload lineage has no unique physical upload origin')
            matches = [name for name, info in metadata.items()
                       if info.get('data_identity') == identity and info.get('upload_binding', {}).get('_upload_id')]
            found = []
            for name in matches:
                info = metadata[name]
                uid = info['upload_binding']['_upload_id']
                if uid not in tickets:
                    ticket = _object_ticket(context, uid)
                    path = (own / 'uploads' / uid / ticket['filename']).resolve()
                    raw_original(str(path), 'uploads', ticket['sha256'])
                    raw_original(str(path.parent / 'upload.json'), 'uploads')
                    tickets[uid] = ticket
                ticket = tickets[uid]
                if (ticket['loaded_dataset'] == name and ticket['loaded_identity'] == identity
                        and Path(info.get('source_path', '')).resolve() == own / 'uploads' / uid / ticket['filename']
                        and info['upload_binding'].get('_source_sha256') == ticket['sha256']
                        and info['upload_binding'].get('_original_filename') == ticket['filename']
                        and origins == [{'kind': 'uploaded_file', 'file_sha256': ticket['sha256'],
                                        'source_id': ticket['source_id'], 'session_id': context.session_id}]):
                    found.append(ticket)
            if len(found) != 1:
                raise ValueError('upload lineage physical source is not unique')
            return found[0]

        # Repeated complete states are legal (V1 -> V2 -> V1). The actual
        # input/canonical events must be distinct; a physical identity need not
        # be new. Reuse only the same full physical proof within this attempt.
        physical_versions = {}
        version_tickets = []
        for identity in versions:
            key = encode(identity)
            if key not in physical_versions:
                physical_versions[key] = physical(identity)
            version_tickets.append(physical_versions[key])
        for name in prior:
            if name == slot:
                continue
            identity = actual_identities[name]
            if identity not in versions:
                return None
            ticket = physical_versions[encode(identity)]
            if name != ticket['loaded_dataset']:
                return None
        if _object_literal_targets(context, _source(history, owner['source_message_ref']), [slot],
                                  [version_tickets[0]['filename']]) != [slot]:
            return None

        # Locate only required original request answers; do not open all answers.
        references = {r['answer_id']: r for r in state.accepted_answers}
        if len(references) != len(state.accepted_answers):
            return None
        answer_refs = {source: [] for source in request_sources}
        def locate(messages):
            source = None
            for message in messages:
                if message.get('role') == 'user' and message.get('request_id'):
                    source = message['request_id']
                ref = message.get('answer_ref')
                if source in answer_refs and ref:
                    if references.get(ref.get('answer_id')) != ref:
                        raise ValueError('upload lineage answer is not canonical registered original')
                    if ref not in answer_refs[source]:
                        answer_refs[source].append(ref)
        locate(history.messages)
        queue = [m['canonical_transcript'] for m in history.messages if m.get('canonical_transcript')]
        visited = set()
        while any(not refs for refs in answer_refs.values()) and queue:
            reference = queue.pop()
            key = (reference['filename'], reference['sha256'])
            if key in visited:
                continue
            if len(visited) >= 32:
                return None  # Same existing canonical archive bound, not a chain-length cap.
            visited.add(key)
            _, archived = read_canonical_transcript(context.session_id, reference)
            locate(archived)
            queue.extend(m['canonical_transcript'] for m in archived if m.get('canonical_transcript'))
        if any(len(refs) != 1 for refs in answer_refs.values()):
            return None
        answers = {}
        for source, refs in answer_refs.items():
            ref, = refs
            raw_original(ref['path'], 'analyses', ref['sha256'])
            answer = read_answer(context.session_id, ref)
            if (answer.get('audit_status') != 'reviewed'
                    or not any(r.get('business_context', {}).get('owner_id') == owner['id']
                               for r in answer['source_snapshot']['requirements'])):
                return None
            answers[source] = answer

        def root_for(source, action):
            matches = by_source.get(source, [])
            if len(matches) != 1:
                raise ValueError('upload lineage original root is not unique')
            root = matches[0]
            original = _source(history, source)
            auth = root.get('execution_authorization', {})
            binding = auth.get('binding', {})
            if (root.get('original_text') != original or auth.get('status') != 'decided'
                    or action not in auth.get('allowed_contracts', {})
                    or any(binding.get(key) != permission[key] for key in
                           ('session_id', 'project_root', 'sessions_root'))
                    or binding.get('project_name') not in (context.project_name, context.project_name or '')
                    or binding.get('request_id') != source or binding.get('source_sha256') != digest(original)):
                raise ValueError('upload lineage original request permission changed')
            return root

        def accepted_record(source, receipt, action):
            root = root_for(source, action)
            if (receipt.get('request_requirement_id') != root['id'] or root['id'] not in receipt.get('requirement_ids', [])
                    or receipt.get('tool_name') != action):
                raise ValueError('upload lineage receipt is not owned by original root')
            spec = operation_spec(action, receipt['arguments'])
            before = receipt.get('operation_binding', {})
            if before.get('session_id') != context.session_id or before.get('operation') != spec:
                raise ValueError('upload lineage original operation binding changed')
            answer = answers[source]
            effects = [e for e in answer['source_snapshot']['effects'] if e.get('receipt_id') == receipt['id']]
            if len(effects) != 1:
                raise ValueError('upload lineage accepted effect missing or ambiguous')
            effect, = effects
            detail = receipt['detail_ref']
            result = json.loads(raw_original(detail['path'], 'tool_outputs', detail['sha256']))
            structured = digest(json.dumps(result, sort_keys=True, ensure_ascii=False, default=str))
            if (structured != receipt.get('structured_result_sha256') or structured != effect.get('result_sha256')
                    or any(effect.get(key) != value for key, value in spec.items())
                    or effect.get('session_id') != context.session_id or effect.get('before') != before
                    or effect.get('permission_scope') != before.get('permission_scope')
                    or effect.get('data_identities') != receipt.get('data_identities')
                    or effect.get('id') != 'eff_' + digest(encode([context.session_id, receipt['id'], spec, effect['object']]))[7:31]):
                raise ValueError('upload lineage frozen structured operation no longer matches original receipt')
            return root, effect, result

        def input_record(source, receipt, action, old_identity, new_identity, ticket):
            _, effect, result = accepted_record(source, receipt, action)
            before = effect['before']
            raw_identity = result.get('raw_identity', {})
            expected_file = {'sha256': ticket['sha256'], 'source_id': ticket['source_id']}
            expected_writes = {slot: new_identity, result.get('raw_dataset'): raw_identity}
            archived = result.get('archived_dataset', '')
            if old_identity:
                expected_writes[archived] = old_identity
            if (effect['arguments'].get('name') != slot or before.get('target_before') != old_identity
                    or before.get('permission_scope') != 'current_session_data_input'
                    or before.get('input_file') != expected_file or result.get('status') != 'loaded'
                    or result.get('dataset') != slot or result.get('data_identity') != new_identity
                    or new_identity.get('parent_version_ids') != [raw_identity.get('version_id')]
                    or raw_identity.get('source_origins') != new_identity.get('source_origins')
                    or not result.get('raw_dataset') or result['raw_dataset'] == slot
                    or bool(archived) != bool(old_identity)
                    or (old_identity and archived in {slot, result['raw_dataset']})
                    or result.get('source_writes') != expected_writes or effect.get('source_writes') != expected_writes
                    or effect.get('object') != {'kind': 'dataset', 'name': slot, 'identity': new_identity}):
                raise ValueError('upload lineage physical input or full identity changed')

        initial = [r for r in by_request.get(owner['id'], []) if r.get('tool_name') == 'load_data'
                   and r.get('arguments', {}).get('name') == slot]
        if len(initial) != 1:
            return None
        input_record(owner['source_message_ref'], initial[0], 'load_data', {}, origin, version_tickets[0])
        event_ids = {initial[0]['id']}
        last_event_position = receipt_positions[initial[0]['id']]
        last_root_revision = owner.get('source_history_revision')
        if type(last_root_revision) is not int or last_root_revision < 0:
            return None
        for index, change in enumerate(changes):
            source = change['source_message_ref']
            root = root_for(source, 'replace_current_analysis_source')
            expected_request = {'action': 'replace_current_analysis_source',
                'arguments': {'data': slot, 'replacement': slot}, 'owner_id': owner['id'], 'source_message_ref': source}
            if root.get('business_request') != expected_request:
                return None
            reload_receipt = receipts.get(change['reload_receipt_id'])
            if reload_receipt is None:
                return None
            input_record(source, reload_receipt, 'reload_data', versions[index], versions[index + 1], version_tickets[index + 1])
            replacements = [r for r in by_request.get(root['id'], []) if r.get('tool_name') == 'replace_current_analysis_source'
                            and r.get('arguments') == {'data': slot, 'replacement': slot}]
            if len(replacements) != 1:
                return None
            replace_receipt = replacements[0]
            root_revision = root.get('source_history_revision')
            if (reload_receipt['id'] in event_ids or replace_receipt['id'] in event_ids
                    or reload_receipt['id'] == replace_receipt['id']
                    or not last_event_position < receipt_positions[reload_receipt['id']] < receipt_positions[replace_receipt['id']]
                    or type(root_revision) is not int or root_revision <= last_root_revision):
                return None
            event_ids.update((reload_receipt['id'], replace_receipt['id']))
            last_event_position = receipt_positions[replace_receipt['id']]
            last_root_revision = root_revision
            _, effect, result = accepted_record(source, replace_receipt, 'replace_current_analysis_source')
            expected_object = {'kind': 'business_task', 'name': owner['original_text'],
                'identity': {'business_requirement_id': owner['id'], 'change_sha256': digest(encode(change))}}
            before = effect['before']
            if (effect['object'] != expected_object or before.get('permission_scope') != 'current_session_business'
                    or before.get('source_message_ref') != source or owner['id'] not in before.get('business_ids', [])
                    or before.get('business_source_identities', {}).get(owner['id'], {}).get(slot) != versions[index]
                    or before.get('original_source_identity') != versions[index + 1]
                    or result.get('status') != 'source_replaced' or result.get('data') != slot
                    or result.get('replacement') != slot or result.get('business_requirement_id') != owner['id']
                    or result.get('source_message_ref') != source):
                return None

        terminal = versions[-1]
        # An actual input is never ignored merely because the old source is
        # unchanged. A load into a new alias cannot use this same-name shortcut.
        if own_input is not None:
            ticket, receipt, effect = own_input
            if (receipt is None or effect is None or receipt.get('tool_name') != 'reload_data'
                    or receipt.get('request_requirement_id') != current['id'] or current['id'] not in receipt.get('requirement_ids', [])
                    or receipt.get('arguments', {}).get('name') != slot
                    or receipt.get('operation_binding', {}).get('target_before') != terminal
                    or receipt.get('operation_binding', {}).get('permission_scope') != 'current_session_data_input'
                    or receipt.get('operation_binding', {}).get('input_file') != {'sha256': ticket['sha256'], 'source_id': ticket['source_id']}
                    or effect.get('receipt_id') != receipt['id'] or effect.get('action') != 'reload_data'
                    or effect.get('object') != {'kind': 'dataset', 'name': slot, 'identity': actual_identities[slot]}
                    or actual_identities[slot] == terminal
                    or receipt['id'] in event_ids or current['source_message_ref'] in request_sources
                    or receipt_positions.get(receipt['id'], -1) <= last_event_position
                    or type(current.get('source_history_revision')) is not int
                    or current['source_history_revision'] <= last_root_revision
                    or ticket != _object_ticket(context, ticket['upload_id'])):
                return None
            expected_path = own / 'uploads' / ticket['upload_id'] / ticket['filename']
        else:
            if actual_identities[slot] != terminal:
                return None
            expected_path = own / 'uploads' / version_tickets[-1]['upload_id'] / version_tickets[-1]['filename']
        if Path(metadata[slot].get('source_path', '')).resolve() != expected_path:
            return None
        if (state.requirement_revision != revision or _object_permission(context) != permission
                or {r['id']: r for r in state.answer_requirements if r.get('request_root')} != roots
                or any(_object_identity(context, name) != identity for name, identity in actual_identities.items())
                or any(path.stat().st_size > MAX_RESULT_BYTES or len(raw := path.read_bytes()) > MAX_RESULT_BYTES
                       or 'sha256:' + hashlib.sha256(raw).hexdigest() != expected for path, expected in observed.items())):
            return None
        return slot
    except (ValueError, OSError, KeyError, TypeError, AttributeError, PermissionError):
        return None



def build_upload_object_binding_candidate(loop, frame, proposal, *, turn_id):
    """Build a record-only card from this actual request and real ticket originals."""
    from copy import deepcopy
    from data_agent.agent.publication.contracts import fields, refs, strict_loads, text, digest, encode
    from data_agent.agent.confirmation.models import QuestionCandidate, AnswerMode
    context = _object_context(loop)
    frame.validate_admission(loop)
    if isinstance(proposal, str):
        proposal = strict_loads(proposal)
    fields(proposal, {"source_ref", "relations"})
    span = frame.source_span(proposal["source_ref"])
    history, root = _object_root(context)
    if frame.request_id != root["source_message_ref"]:
        raise _object_contract("upload_object_origin", "附件提议不属于当前实际原请求。")
    view = json.loads(frame.view_json)
    offered = view.get("current_uploads", {})
    uploads = offered.get("uploads", [])
    prior = offered.get("prior_objects", [])
    if (not isinstance(uploads, list) or not uploads or not isinstance(prior, list)
            or not prior or len(prior) != len(set(prior))):
        raise _object_contract("upload_object_ticket", "本次实际请求没有可核的当前票据与旧对象目录。")
    inventory = context.workspace._bound_upload_inventory()
    if any(not isinstance(n, str) or not inventory.get(n) for n in prior):
        raise _object_contract("upload_object_identity", "本次旧对象目录已变化。")
    rows = proposal["relations"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 20:
        raise _object_contract("upload_object_shape", "对象关系须是1至20项完整有界提议。")
    relations, tickets, targets = [], {}, {}
    for row in rows:
        fields(row, {"upload_id", "relation", "candidates"})
        if row["relation"] != "replace":
            raise _object_contract("upload_object_shape", "对象卡仅记录本轮附件替换旧对象的选择。")
        upload_id = text(row["upload_id"], limit=128)
        if upload_id in tickets:
            raise _object_contract("upload_object_shape", "同一附件票据不能重复选择对象。")
        matching = [u for u in uploads if isinstance(u, dict) and u.get("upload_id") == upload_id]
        candidates = refs(row["candidates"])
        if len(matching) != 1 or not candidates or set(candidates) != set(prior):
            raise _object_contract("upload_object_candidates", "对象选项须完整列出本次真实旧对象，不能由模型隐藏或另造候选。")
        ticket = _object_ticket(context, upload_id)
        if any(matching[0].get(key) != ticket[other] for key, other in
               (("filename", "filename"), ("sha256", "sha256"), ("dataset", "loaded_dataset"))):
            raise _object_contract("upload_object_ticket", "本次模型可见票据与实际原件不一致。")
        tickets[upload_id] = ticket
        relations.append({"upload_id": upload_id, "relation": "replace", "candidates": candidates})
        for name in candidates:
            targets[name] = _object_identity(context, name)
    mentioned = _object_literal_targets(context, root["original_text"], prior,
        [u.get("filename", "") for u in uploads])
    if len(rows) == 1 and (len(prior) == 1 or len(mentioned) == 1
                          or _object_single_business_source(context, frame, prior) is not None):
        raise _object_contract("upload_object_not_needed", "原对象关系已有唯一具名依据；请沿原换源事务继续，不另加对象卡。")
    payload = {"schema": UPLOAD_OBJECT_BINDING_SPEC, "request_id": frame.request_id,
               "request_requirement_id": root["id"], "permission": _object_permission(context),
               "source": {"source_message_ref": frame.request_id, "source_start": span["start"],
                          "source_end": span["end"], "original_text": span["text"],
                          "request_sha256": digest(root["original_text"])},
               "uploads": tickets, "targets": targets, "relations": relations}
    version = digest(encode(payload))
    candidate = QuestionCandidate(confirmation_id="upload_object_" + version[-24:],
        session_id=context.session_id, turn_id=turn_id, decision_key=context.session_id + ":upload_object:" + version,
        source=UPLOAD_OBJECT_BINDING_SOURCE, operation="select_uploaded_objects",
        question="请确认本轮真实附件分别替换哪个已有业务对象。原请求：" + root["original_text"],
        decision_impact="只记录附件到具名旧对象的选择；实际换源和账面公式仍须分别核验。",
        answer_mode=AnswerMode.SINGLE_SELECT, options=_object_options(payload),
        blocking_surfaces=("upload_object_binding",), skippable=False,
        resolution_action="record_confirmation_answer",
        resolution_params={"confirmation_type": "file_scope", "decision_kind": "file_scope",
            "missing_value": "attachment_object_relation", "affected_operations": ["reload_data", "replace_current_analysis_source"],
            "upload_object_binding": deepcopy(payload)}, data_version=version, spec_version=UPLOAD_OBJECT_BINDING_SPEC)
    if not validate_upload_object_binding_candidate(loop, candidate):
        raise _object_contract("upload_object_stale", "对象卡形成前原问、票据、旧对象或权限已变化。")
    return candidate


def _object_selected(record):
    from data_agent.agent.confirmation.models import ConfirmationStatus
    if (record.status != ConfirmationStatus.RESOLVED or not record.response_id
            or record.resolution_action != "record_confirmation_answer"
            or record.response not in {o.value for o in record.options}):
        return None
    return json.loads(record.response)


def _object_proof_reference(record, row):
    return {"confirmation_id": record.confirmation_id, "response_id": record.response_id,
            "binding_sha256": record.data_version, "upload_id": row["upload_id"],
            "dataset": row["dataset"],
            "old_identity": record.resolution_params["upload_object_binding"]["targets"][row["dataset"]]}


def _object_verified_reload(context, record, row):
    """Only an original selected-card reference in a real receipt advances identity."""
    from data_agent.agent.publication.native import resolve_operation_effect
    payload = record.resolution_params["upload_object_binding"]
    ticket = payload["uploads"][row["upload_id"]]
    expected = _object_proof_reference(record, row)
    found = []
    for receipt in context.analysis_state.tool_receipts:
        before = receipt.get("operation_binding", {})
        if (receipt.get("tool_name") != "reload_data" or receipt.get("arguments", {}).get("name") != row["dataset"]
                or payload["request_requirement_id"] not in receipt.get("requirement_ids", [])
                or receipt.get("request_requirement_id") != payload["request_requirement_id"]
                or before.get("upload_object_binding") != expected
                or before.get("target_before") != expected["old_identity"]
                or before.get("input_file", {}).get("sha256") != ticket["sha256"]
                or before.get("input_file", {}).get("source_id") != ticket["source_id"]):
            continue
        effect = resolve_operation_effect(session_id=context.session_id, receipt_id=receipt["id"])
        if (effect and effect["action"] == "reload_data" and effect["object"]["name"] == row["dataset"]
                and effect["object"]["identity"] == context.workspace._publication_data_identity(row["dataset"])):
            found.append((receipt, effect))
    if len(found) > 1:
        raise _object_contract("upload_object_reload", "同一卡映射存在多个不同的实际换版效果。")
    return found[0] if found else None


def _object_validate(context, candidate, *, selected=None):
    from data_agent.agent.publication.contracts import digest, encode, fields, refs
    from data_agent.agent.publication.requirements import _source
    payload = dict(candidate.resolution_params).get("upload_object_binding", {})
    fields(payload, {"schema", "request_id", "request_requirement_id", "permission", "source", "uploads", "targets", "relations"})
    fields(payload["source"], {"source_message_ref", "source_start", "source_end", "original_text", "request_sha256"})
    relations = payload["relations"]
    if not isinstance(relations, list) or not 1 <= len(relations) <= 20:
        return False
    upload_ids, target_names = [], set()
    for relation in relations:
        fields(relation, {"upload_id", "relation", "candidates"})
        if relation["relation"] != "replace" or not relation["candidates"]:
            return False
        upload_ids.append(relation["upload_id"])
        target_names.update(refs(relation["candidates"]))
    if (len(upload_ids) != len(set(upload_ids)) or set(upload_ids) != set(payload["uploads"])
            or target_names != set(payload["targets"])):
        return False
    if (candidate.source != UPLOAD_OBJECT_BINDING_SOURCE or candidate.spec_version != UPLOAD_OBJECT_BINDING_SPEC
            or candidate.session_id != context.session_id or candidate.resolution_action != "record_confirmation_answer"
            or payload.get("schema") != UPLOAD_OBJECT_BINDING_SPEC
            or digest(encode(payload)) != candidate.data_version
            or candidate.confirmation_id != "upload_object_" + candidate.data_version[-24:]
            or candidate.decision_key != context.session_id + ":upload_object:" + candidate.data_version
            or candidate.operation != "select_uploaded_objects"
            or candidate.answer_mode.value != "single_select"
            or tuple(candidate.blocking_surfaces) != ("upload_object_binding",)
            or candidate.safe_default or candidate.skippable
            or _object_permission(context) != payload.get("permission")
            or candidate.options != _object_options(payload)):
        return False
    history, root = _object_root(context)
    source = payload["source"]
    original = _source(history, source["source_message_ref"])
    if (root["id"] != payload["request_requirement_id"] or root["source_message_ref"] != payload["request_id"]
            or original != root["original_text"] or digest(original) != source["request_sha256"]
            or type(source["source_start"]) is not int or type(source["source_end"]) is not int
            or not 0 <= source["source_start"] < source["source_end"] <= len(original)
            or original[source["source_start"]:source["source_end"]] != source["original_text"]):
        return False
    for upload_id, frozen in payload["uploads"].items():
        if _object_ticket(context, upload_id) != frozen:
            return False
    selected_by_target = {r["dataset"]: r for r in selected or []}
    names = selected_by_target if selected is not None else payload["targets"]
    inventory = context.workspace._bound_upload_inventory()
    for name in names:
        current = _object_identity(context, name)
        if current == payload["targets"][name] and inventory.get(name):
            continue
        row = selected_by_target.get(name)
        if row is None or _object_verified_reload(context, candidate, row) is None:
            return False
    return True


def validate_upload_object_binding_candidate(loop, candidate):
    """Recheck a pending card or cold-resumed record; never materialize a ledger."""
    try:
        selected = _object_selected(candidate) if hasattr(candidate, "status") else None
        if getattr(getattr(candidate, "status", None), "value", None) == "resolved" and selected is None:
            return False
        return _object_validate(_object_context(loop), candidate, selected=selected)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, PermissionError):
        return False


def _object_records(context):
    from data_agent.agent.confirmation.store import ConfirmationStore
    loaded = ConfirmationStore(get_config().sessions_resolved, context.session_id).read_only()
    if loaded.integrity_status != "ok":
        raise _object_contract("upload_object_store", "原对象选择事件完整性不可核。")
    _, root = _object_root(context)
    return [r for r in loaded.records.values() if r.source == UPLOAD_OBJECT_BINDING_SOURCE
            and r.resolution_params.get("upload_object_binding", {}).get("request_requirement_id") == root["id"]]


def _object_call_frame(context, frame):
    from data_agent.agent.publication.turns import current_turn_owner
    try:
        loop, active = current_turn_owner()
    except ValueError:
        return frame
    if loop.context is not context or (frame is not None and frame is not active):
        raise _object_contract("upload_object_origin", "附件换源不属于当前真实调用。")
    active.validate_admission(loop)
    return active


def guard_upload_object_replacement(context, *, tool_name, arguments, input_file, frame=None):
    """Check selected ticket-to-target before a normal producer mutates data.

    A returned reference belongs in the existing operation_binding of that
    exact reload receipt; it is not a consumed flag or a second ledger.
    """
    if context is None or tool_name != "reload_data":
        return None
    path = input_file.get("path")
    own_uploads = (get_config().sessions_resolved / context.session_id / "uploads").resolve()
    is_upload = bool(path and Path(path).resolve().is_relative_to(own_uploads))
    if not is_upload:
        # Non-upload input producers retain their original ordinary path.
        # A selected current object still cannot be overwritten by another file.
        try:
            records = _object_records(context)
        except ValueError:
            records = []
        if not records:
            return None
    context = _object_context(context)
    from data_agent.agent.publication.turns import current_turn_owner
    try:
        loop, active = current_turn_owner()
    except ValueError:
        loop = None
    if loop is not None:
        if loop.context is not context:
            raise _object_contract("upload_object_context", "附件换源没有本调用会话。")
        from data_agent.agent.execution_authorization import require_tool_permission
        require_tool_permission(loop, tool_name)
    frame = _object_call_frame(context, frame)
    _, root = _object_root(context)
    if frame is None or frame.session_id != context.session_id or frame.request_id != root["source_message_ref"]:
        raise _object_contract("upload_object_origin", "附件换源缺少本次有效真实原问frame。")
    target = arguments.get("name", "main")
    from data_agent.agent.publication.contracts import digest
    if path and digest(str(Path(path).resolve())) != input_file.get("source_id"):
        raise _object_contract("upload_object_ticket", "实际输入路径与其原文件身份不一致。")
    records = _object_records(context)
    matches = []
    for record in records:
        selected = _object_selected(record)
        payload = record.resolution_params["upload_object_binding"]
        for upload_id, ticket in payload["uploads"].items():
            if input_file.get("source_id") != ticket["source_id"]:
                continue
            if (input_file.get("sha256") != ticket["sha256"]
                    or ("size" in input_file and input_file["size"] != ticket["size"])):
                raise _object_contract("upload_object_ticket", "实际换源文件与原卡票据摘要或大小不一致。")
            if selected is None or not _object_validate(context, record, selected=selected):
                raise _object_contract("upload_object_selection", "尚无本请求有效的真实对象选择。")
            row = next((r for r in selected if r["upload_id"] == upload_id), None)
            if row is None or row["dataset"] != target:
                raise _object_contract("upload_object_target", "实际换源目标不是用户原卡所选对象。")
            if _object_verified_reload(context, record, row) is not None:
                raise _object_contract("upload_object_reload", "本卡映射已经有真实换版回执，不能再次改写对象。")
            matches.append(_object_proof_reference(record, row))
    if matches:
        if any(m != matches[0] for m in matches):
            raise _object_contract("upload_object_selection", "本请求对象选择存在冲突。")
        return matches[0]
    # An explicit original object or one actual prior object retains the old
    # direct path. Mere file names and model-selected args never disambiguate.
    if frame is None:
        raise _object_contract("upload_object_origin", "附件换源缺少本次真实原问frame。")
    if frame.session_id != context.session_id or frame.request_id != root["source_message_ref"]:
        raise _object_contract("upload_object_origin", "附件换源frame与当前原问不一致。")
    offered = json.loads(frame.view_json).get("current_uploads", {})
    current = [u for u in offered.get("uploads", []) if _object_ticket(context, u["upload_id"])["source_id"] == input_file.get("source_id")]
    if not current:
        if records:
            raise _object_contract("upload_object_ticket", "不能用另一票据替代本次原卡选择。")
        # A historical file is not a current attachment. Retain only a proven
        # same-source reload or a newly explicit filename-to-object relation.
        if not is_upload:
            return None
        relative = Path(path).resolve().relative_to(own_uploads)
        if len(relative.parts) != 2:
            raise _object_contract("upload_object_ticket", "旧附件路径没有唯一票据归属。")
        historical = _object_ticket(context, relative.parts[0])
        if (historical["source_id"] != input_file.get("source_id")
                or historical["sha256"] != input_file.get("sha256")):
            raise _object_contract("upload_object_ticket", "旧附件实际原件与输入摘要不一致。")
        identity = _object_identity(context, target)
        same_source = any(o.get("source_id") == historical["source_id"]
                          and o.get("file_sha256") == historical["sha256"]
                          for o in identity.get("source_origins", []))
        eligible = [n for n, allowed in context.workspace._bound_upload_inventory().items() if allowed]
        named = _object_literal_targets(context, root["original_text"], eligible, [historical["filename"]])
        explicit = root["original_text"].count(historical["filename"]) == 1 and named == [target]
        if same_source or explicit:
            return None
        raise _object_contract("upload_object_origin", "本次没有该旧票据到目标的新关系；历史对象选择不能跨请求授权。")
    ticket = _object_ticket(context, current[0]["upload_id"])
    if input_file.get("sha256") != ticket["sha256"] or ("size" in input_file and input_file["size"] != ticket["size"]):
        raise _object_contract("upload_object_ticket", "实际原件与本次验票附件不一致。")
    prior = offered.get("prior_objects", [])
    if target not in prior:
        raise _object_contract("upload_object_target", "重新加载没有本轮已知旧对象。")
    mentioned = _object_literal_targets(context, root["original_text"], prior,
        [u.get("filename", "") for u in offered.get("uploads", [])])
    if (prior == [target] or mentioned == [target]
            or _object_single_business_source(context, frame, prior) == target):
        return None
    raise _object_contract("upload_object_selection", "本轮附件有多个旧对象候选，须先由真实对象卡选择。")


def _object_actual_input(context, replacement, request_id, root_id):
    """Identify only this request's actual uploaded input effect, including a new alias."""
    from data_agent.agent.publication.native import resolve_operation_effect
    from data_agent.tools.data_io import _resolve_source
    from data_agent.agent.publication.contracts import digest
    own = (get_config().sessions_resolved / context.session_id / "uploads").resolve()
    found = []
    for receipt in context.analysis_state.tool_receipts:
        if (receipt.get("tool_name") not in {"load_data", "reload_data"}
                or receipt.get("arguments", {}).get("name") != replacement
                or receipt.get("request_requirement_id") != root_id
                or root_id not in receipt.get("requirement_ids", [])):
            continue
        args = receipt["arguments"]
        path = _resolve_source(args["source"]).resolve()
        if not path.is_relative_to(own):
            continue  # Ordinary workspace input retains its original owner.
        relative = path.relative_to(own)
        if len(relative.parts) != 2:
            raise _object_contract("upload_object_ticket", "实际加载来源没有唯一上传票据路径。")
        ticket = _object_ticket(context, relative.parts[0])
        input_file = receipt.get("operation_binding", {}).get("input_file", {})
        if (ticket["source_id"] != digest(str(path)) or input_file.get("source_id") != ticket["source_id"]
                or input_file.get("sha256") != ticket["sha256"]):
            raise _object_contract("upload_object_ticket", "实际加载回执与该上传原件不一致。")
        effect = resolve_operation_effect(session_id=context.session_id, receipt_id=receipt["id"])
        if (effect and effect["action"] == receipt["tool_name"] and effect["object"]["name"] == replacement
                and effect["object"]["identity"] == context.workspace._publication_data_identity(replacement)):
            found.append((ticket, receipt, effect))
    if len(found) > 1:
        raise _object_contract("upload_object_input", "换源没有唯一当前原请求的实际上传输入效果。")
    return found[0] if found else None


def _object_explicit_relation(context, frame, root, ticket, target, *, own_input=None):
    offered = json.loads(frame.view_json).get("current_uploads", {})
    current = [u for u in offered.get("uploads", []) if u.get("upload_id") == ticket["upload_id"]]
    if current:
        row, = current
        if (row.get("filename") != ticket["filename"] or row.get("sha256") != ticket["sha256"]
                or row.get("dataset") != ticket["loaded_dataset"]):
            return False
        prior = offered.get("prior_objects", [])
        mentioned = _object_literal_targets(context, root["original_text"], prior,
            [u.get("filename", "") for u in offered.get("uploads", [])])
        return (prior == [target] or mentioned == [target]
                or _object_single_business_source(context, frame, prior, own_input=own_input) == target)
    # Historical files need a fresh, exact relation in this original request.
    eligible = [n for n, allowed in context.workspace._bound_upload_inventory().items() if allowed]
    mentioned = _object_literal_targets(context, root["original_text"], eligible, [ticket["filename"]])
    return root["original_text"].count(ticket["filename"]) == 1 and mentioned == [target]


def guard_upload_object_business_replacement(context, *, data, replacement, owner, request_id):
    """Consume a real selection/explicit relation, never infer it from a new alias."""
    context = _object_context(context)
    _, root = _object_root(context)
    if request_id != root["source_message_ref"]:
        raise _object_contract("upload_object_origin", "业务换源不属于当前原请求。")
    records = _object_records(context)
    actual = _object_actual_input(context, replacement, request_id, root["id"])
    from data_agent.agent.publication.turns import current_turn_owner
    from data_agent.agent.execution_authorization import require_tool_permission
    loop, frame = current_turn_owner()
    if actual is None and loop.context is context and frame.request_id == request_id:
        # HTTP ingestion already has a host ticket/version before the main
        # turn. Reusing that visible alias must not bypass object selection.
        offered = json.loads(frame.view_json).get("current_uploads", {})
        identity = context.workspace._publication_data_identity(replacement)
        for upload in offered.get("uploads", []):
            ticket = _object_ticket(context, upload["upload_id"])
            if (replacement == ticket["loaded_dataset"] and identity == ticket["loaded_identity"]
                    and upload.get("sha256") == ticket["sha256"]):
                actual = (ticket, None, None)
                break
            if any(o.get("source_id") == ticket["source_id"] for o in identity.get("source_origins", [])):
                raise _object_contract("upload_object_input", "新上传派生来源尚无对应对象关系的可核输入效果。")
    if not records and actual is None:
        return None  # No new uploaded input relationship; preserve ordinary replacement.
    if loop.context is not context or frame.request_id != request_id:
        raise _object_contract("upload_object_origin", "业务换源缺少本次真实调用归属。")
    frame.validate_admission(loop)
    require_tool_permission(loop, "replace_current_analysis_source")
    if not records:
        ticket, _, _ = actual
        if not _object_explicit_relation(context, frame, root, ticket, data, own_input=actual):
            raise _object_contract("upload_object_selection", "新上传来源尚未明确对应哪个旧对象；先加载新别名不能替代对象选择。")
        return None
    for record in records:
        selected = _object_selected(record)
        if selected is None:
            raise _object_contract("upload_object_selection", "对象选择尚未形成有效原卡回答。")
        if not _object_validate(context, record, selected=selected):
            raise _object_contract("upload_object_stale", "对象选择后的票据、来源或权限已变化。")
        row = next((r for r in selected if r["dataset"] == data), None)
        if row is None:
            raise _object_contract("upload_object_target", "业务换源不是用户原卡具名的旧对象。")
        payload = record.resolution_params["upload_object_binding"]
        if owner.get("source_data_identities", {}).get(data) != payload["targets"][data]:
            raise _object_contract("upload_object_owner", "原业务不拥有该对象的原版本，选择不能代签业务归属。")
        if replacement == data:
            if _object_verified_reload(context, record, row) is None:
                raise _object_contract("upload_object_reload", "同名换源缺少本请求绑定原选择的真实重新加载回执。")
        else:
            if actual is None or actual[0] != payload["uploads"][row["upload_id"]]:
                raise _object_contract("upload_object_input", "新别名不是原卡所选同一票据的实际输入效果。")
            # Loading a new alias has no old-object effect. The actual replace
            # now consumes the genuine choice under its own C14 permission.



def prepare_upload_bindings(loop,loaded,user_input,bindings,intent):
    """An uncertain object relation is one existing file-scope decision."""
    prior=loop._current_uploads["prior_objects"]
    ambiguous=any(_upload_relation_unresolved(row,loaded,prior,user_input) for row in bindings)
    if not ambiguous or intent is None:
        apply_upload_bindings(loop,loaded,user_input,bindings,intent=intent)
        return None
    from itertools import product
    from data_agent.agent.confirmation.models import AnswerMode,ConfirmationOption,QuestionCandidate
    from data_agent.session.workspace import workspace
    if not prior:
        raise UploadBindingError("没有可替换的先前业务对象，请明确附件对象。")
    choices=[]
    for row in bindings:
        if not isinstance(row,dict) or row.get("upload_id") not in {u.upload_id for u,_,_ in loaded} or user_input.count(str(row.get("exact_span") or ""))!=1:
            raise UploadBindingError("对象候选没有唯一当前票据与原文。")
        choices.append([dict(row,dataset=name) for name in prior] if _upload_relation_unresolved(row,loaded,prior,user_input) else [row])
    count=1
    for rows in choices:count*=len(rows)
    if count>128: raise UploadBindingError("对象映射组合超过128项，请分批明确对应对象。")
    options=tuple(ConfirmationOption("；".join(r["upload_id"][:8]+" → "+r["dataset"] for r in rows),
        json.dumps(rows,ensure_ascii=False,sort_keys=True,separators=(",",":")))
        for rows in product(*choices) if len({r["dataset"] for r in rows})==len(rows))
    if not options:raise UploadBindingError("没有互不冲突的对象映射，请明确附件对象。")
    identities={name:workspace.get_data_identity(name) for name in prior+[source for _,source,_ in loaded]}
    seed=json.dumps([bindings,identities],ensure_ascii=False,sort_keys=True)
    identity=hashlib.sha256(seed.encode()).hexdigest()
    return QuestionCandidate(confirmation_id="upload_object_"+identity[:24],session_id=loop.session_id,
        turn_id=loop._publication_turn_id,decision_key="upload_object:"+identity,
        source="host_upload_object.v1",operation="bind_uploaded_objects",
        question="请确认本轮附件分别替换哪个已有业务对象。",decision_impact="对象映射决定哪些旧版本退出当前计算范围。",
        answer_mode=AnswerMode.SINGLE_SELECT,options=options,blocking_surfaces=("upload_object_binding",),skippable=False,
        resolution_action="bind_uploaded_objects",data_version=identity,
        resolution_params={"confirmation_type":"file_scope","decision_kind":"file_scope",
            "missing_value":"attachment_object_relation","affected_operations":["bind_uploaded_objects"],
            "business_scope":identity,"uploads":[u.upload_id for u,_,_ in loaded],"prior_objects":prior,
            "data_identities":identities,"user_input":user_input,"proposed_bindings":bindings,"intent":vars(intent)})


def configure_upload_confirmation(loop):
    """Install the HTTP adapter action on both new and restored loops."""
    service=loop._confirmation_runtime()
    if getattr(loop,"_upload_confirmation_service",None) is service:return
    def apply(context,answer):
        from data_agent.agent.context import use_agent_context
        from data_agent.session.workspace import workspace
        params=context.parameters
        directory=get_config().sessions_resolved/_validate_session_id(context.session_id)/"uploads"
        loaded=[]
        with use_agent_context(loop.context):
            for upload_id in params["uploads"]:
                upload_id=_validate_upload_id(upload_id)
                record=_read_upload_record(directory/upload_id,upload_id)
                if record.get("session_id")!=context.session_id or record.get("status")!="loaded":
                    raise UploadBindingError("对象确认的上传票据不属于当前会话。")
                loaded.append((_bound_upload(directory/upload_id,context.session_id,record),record["dataset_name"],""))
            if any(workspace.get_data_identity(name)!=identity for name,identity in params["data_identities"].items()):
                raise UploadBindingError("对象确认期间数据版本已变化，请重新确认。")
            selected=json.loads(answer)
            loop._current_uploads={"prior_objects":list(params["prior_objects"])}
            apply_upload_bindings(loop,loaded,params["user_input"],selected,confirmed=True)
        return {"confirmation_id":context.confirmation_id,"bindings":selected}
    def after_resolution(record):
        from copy import deepcopy
        from data_agent.agent.context import use_agent_context
        from data_agent.agent.intent import TurnIntent
        if record.resolution_action!="bind_uploaded_objects":return True
        if record.status.value!="resolved":return False
        params=record.resolution_params
        selected=json.loads(record.response)
        with use_agent_context(loop.context):
            intent=TurnIntent(**deepcopy(params["intent"]))
            changes={}
            for old,new in zip(params["proposed_bindings"],selected):
                changes.setdefault(old["dataset"],set()).add(new["dataset"])
            # The same proposal projection owns direct and confirmed binding.
            # Ambiguous placeholders remain unresolved, never chosen by prose.
            _project_current_upload_targets(intent,{n:next(iter(targets)) for n,targets in changes.items() if len(targets)==1})
            mappings=[]
            for row in intent.measurement_mappings:
                targets=changes.get(row.get("dataset"))
                if targets is not None:
                    if len(targets)!=1:continue
                    row["dataset"]=next(iter(targets))
                mappings.append(row)
            intent.measurement_mappings=mappings
            intent.upload_bindings=selected
            loop._current_uploads={}
            loop._complete_analysis_turn(params["user_input"],intent)
        loop._bind_current_uploads=None
        return True
    loop._after_confirmation_resolution=after_resolution
    service.action_registry.register("bind_uploaded_objects",apply)
    loop._upload_confirmation_service=service


def apply_upload_bindings(loop, loaded, user_input, bindings, *, confirmed=False, intent=None):
    """Apply semantic object proposals to verified tickets with atomic compensation."""
    from data_agent.session.workspace import workspace
    from data_agent.agent.publication.contracts import ContractError, fields, text
    moves=[];seen=set();prior=loop._current_uploads["prior_objects"]
    for row in bindings:
        fields(row,{"upload_id","dataset","relation","exact_span"},{"object_span"})
        target=text(row["dataset"],limit=128);span=text(row["exact_span"],limit=4000)
        _explicit_upload_object(row,user_input)
        upload_id=text(row["upload_id"],limit=128)
        if target in {".",".."} or any(c in target for c in '<>:"/\\|?*'):
            raise ContractError("upload_binding","业务别名不能作为安全数据路径。")
        if user_input.count(span)!=1 or not isinstance(row["relation"],str) or row["relation"] not in {"new","replace"}:
            raise ContractError("upload_binding","对象映射缺少唯一原文或关系。")
        found=[item for item in loaded if item[0].upload_id==upload_id]
        if len(found)!=1 or upload_id in seen or target in {m[2] for m in moves}:
            raise ContractError("upload_binding","对象映射没有唯一当前票据和目标。")
        upload,source,_=found[0];seen.add(upload.upload_id)
        _verify_upload_payload(upload.record_path.parent,_read_upload_record(upload.record_path.parent,upload.upload_id))
        if workspace.get_metadata(source,"_upload_id")!=upload.upload_id or workspace.get_metadata(source,"_source_sha256")!=upload.sha256:
            raise ContractError("upload_binding","对象映射的当前加载来源已变化。")
        replace=row["relation"]=="replace"
        if (replace and ((not confirmed and _upload_relation_unresolved(row,loaded,prior,user_input)) or target not in prior)) or (not replace and target not in span):
            raise ContractError("upload_binding","新版对象不唯一或别名不来自明确命名。请明确附件对应的业务对象。")
        if source!=target and workspace.exists(target) and not replace:
            raise ContractError("upload_binding","业务别名已存在，需要明确版本替换关系。")
        moves.append((upload,source,target,replace))
    from data_agent.session.history import _session_dir
    from data_agent.utils.atomic_files import write_bytes_atomic
    meta_path = _session_dir(loop.session_id) / "workspace_meta.json"
    meta_before = meta_path.read_bytes() if meta_path.exists() else None
    ticket_bytes = {u.upload_id: u.record_path.read_bytes() for u,_,_,_ in moves}
    from copy import deepcopy
    state=loop.context.analysis_state
    projections_before=deepcopy((state.dataset_contracts,state.route_proposals,state.cleaning_logs,state.active_scope))
    state_path=_session_dir(loop.session_id)/"analysis_state.json"
    state_bytes=state_path.read_bytes() if state_path.exists() else None
    def persist():
        for upload,_,target,_ in moves:
            _update_ingestion_record(upload,dataset_name=target)
        workspace.save_meta(loop.session_id)
        # An explicit host rebind preserves the original understanding artifact.
        # The alias is usable only while this exact source identity is current.
        for _,source,target,_ in moves:
            if source==target: continue
            identity=workspace._publication_data_identity(target)
            for refs in (state.dataset_contracts,state.route_proposals,state.cleaning_logs):
                for ref in refs:
                    if ref.get("dataset")==source:
                        aliases=ref.setdefault("host_aliases",{})
                        aliases[target]=deepcopy(identity)
            if state.active_scope.get("active_dataset")==source:
                state.active_scope["active_dataset"]=target
        state.save()
    try:
        workspace.rebind_uploaded_objects([(source,target,replace) for _,source,target,replace in moves],persist)
    except Exception as exc:
        errors=[]
        state.dataset_contracts,state.route_proposals,state.cleaning_logs,state.active_scope=projections_before
        try:
            if state_bytes is None: state_path.unlink(missing_ok=True)
            else: write_bytes_atomic(state_path,state_bytes)
        except OSError as error: errors.append(str(error))
        for upload,_,_,_ in moves:
            try: write_bytes_atomic(upload.record_path,ticket_bytes[upload.upload_id])
            except OSError as error: errors.append(str(error))
        try:
            if meta_before is None: meta_path.unlink(missing_ok=True)
            else: write_bytes_atomic(meta_path,meta_before)
        except OSError as error: errors.append(str(error))
        if errors: raise UploadIngestionError("Object binding rollback incomplete: "+" | ".join(errors)) from exc
        raise
    if moves:
        loop.messages.append({"role":"system","content":"宿主已按本轮明确对象关系绑定验票附件："+json.dumps([
            {"upload_id":u.upload_id,"source_dataset":source,"dataset":target,"relation":"replace" if replace else "new"} for u,source,target,replace in moves],ensure_ascii=False)})
        loop.invalidate_prompt_cache()
    aliases={source:target for _,source,target,_ in moves}
    _project_current_upload_targets(intent,aliases)
    for upload in loop._current_uploads.get('uploads', []):
        upload['dataset'] = aliases.get(upload['dataset'], upload['dataset'])
    return bool(moves)


@uploads_bp.post("/upload")
def upload_file():
    if "file" not in request.files:
        return jsonify({"error": "No file provided"}), 400

    file_storage = request.files["file"]
    if not file_storage.filename:
        return jsonify({"error": "Empty filename"}), 400

    try:
        filename = _normalise_filename(file_storage.filename)
    except UploadBindingError as exc:
        return jsonify({"error": str(exc)}), 400

    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        return jsonify({"error": f"Unsupported file type: {ext}"}), 400

    upload_id = uuid.uuid4().hex
    root = _pending_uploads_dir()
    temporary_dir = root / f".{upload_id}.tmp"
    ticket_dir = root / upload_id
    temporary_dir.mkdir(parents=False, exist_ok=False)
    try:
        destination = temporary_dir / filename
        file_storage.save(str(destination))
        record = {
            "schema_version": 1,
            "upload_id": upload_id,
            "filename": filename,
            "size": destination.stat().st_size,
            "sha256": _sha256_file(destination),
            "status": "pending",
            "session_id": "",
            "created_at": _now(),
        }
        _write_json_atomic(temporary_dir / "upload.json", record)
        temporary_dir.replace(ticket_dir)
    except Exception:
        shutil.rmtree(temporary_dir, ignore_errors=True)
        raise

    return jsonify({
        "upload_id": upload_id,
        "filename": filename,
        "size": record["size"],
        "sha256": record["sha256"],
    })


@uploads_bp.delete("/upload/<upload_id>")
def cancel_upload(upload_id: str):
    """Discard an unclaimed upload ticket when the user removes an attachment."""

    try:
        safe_upload_id = _validate_upload_id(upload_id)
    except UploadBindingError as exc:
        return jsonify({"error": str(exc)}), 400

    with _UPLOAD_BIND_LOCK:
        pending_dir = _pending_uploads_dir() / safe_upload_id
        if pending_dir.is_dir():
            shutil.rmtree(pending_dir)

    # Cancellation is intentionally idempotent. A ticket that has already
    # been claimed is session-owned and is never removed by this endpoint.
    return jsonify({"upload_id": safe_upload_id, "status": "cancelled"})
