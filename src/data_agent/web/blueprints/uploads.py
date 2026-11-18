"""HTTP upload routes; every ticket and source check lives in session.uploads.

This module only translates HTTP: it saves the pending ticket, validates the
route parameters and returns the route response.  All production consumers and
this module's compatibility re-exports read the same core implementation.
"""
from pathlib import Path
import shutil
import uuid

from flask import Blueprint, jsonify, request

from data_agent.session.uploads import (
    ALLOWED_EXTENSIONS,
    BoundUpload,
    UPLOAD_OBJECT_BINDING_SOURCE,
    UPLOAD_OBJECT_BINDING_SPEC,
    UploadBindingError,
    UploadIngestionError,
    bind_uploads_to_session,
    build_upload_object_binding_candidate,
    confirmed_upload_input,
    current_request_uploads,
    guard_upload_object_business_replacement,
    guard_upload_object_replacement,
    historical_reload_offer,
    ingest_bound_uploads,
    require_historical_reload_offer,
    resolve_upload_source_reference,
    validate_upload_object_binding_candidate,
    _SESSION_ID_RE,
    _UPLOAD_BIND_LOCK,
    _UPLOAD_ID_RE,
    _bound_upload,
    _dataset_name_for_upload,
    _exact_upload_reference,
    _named_historical_upload,
    _normalise_filename,
    _now,
    _object_actual_input,
    _object_call_frame,
    _object_context,
    _object_contract,
    _object_explicit_relation,
    _object_identity,
    _object_literal_targets,
    _object_options,
    _object_permission,
    _object_proof_reference,
    _object_records,
    _object_root,
    _object_selected,
    _object_single_business_source,
    _object_ticket,
    _object_validate,
    _object_verified_reload,
    _pending_uploads_dir,
    _read_upload_record,
    _sha256_file,
    _update_ingestion_record,
    _validate_session_id,
    _validate_upload_id,
    _verify_upload_payload,
    _write_json_atomic,
)

uploads_bp = Blueprint("uploads", __name__)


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
