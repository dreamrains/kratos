"""Artifact listing and file serving."""

from pathlib import Path
import hashlib
from io import BytesIO

from flask import Blueprint, current_app, jsonify, request, send_file

from data_agent.config import get_config
from data_agent.session.history import list_artifacts, session_is_deleted

artifacts_bp = Blueprint("artifacts", __name__)


def _receipt_file_bytes(session_id,receipt_id,path):
    """Use one persisted request/receipt, without searching other sessions."""
    from copy import deepcopy
    from contextvars import Context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.context import AgentContext,use_agent_context
    from data_agent.agent.operation_contracts import operation_requested
    from data_agent.agent.publication.facts import load_receipt_result,read_artifact_bytes
    from data_agent.agent.publication.products import collect_products
    from data_agent.tools.file_ops import file_delivery_bytes
    from data_agent.tools.data_io import resolve_export_destination
    cfg=get_config();root=cfg.sessions_resolved.resolve();own=(root/session_id).resolve()
    if own.parent!=root or own.name!=session_id or session_is_deleted(session_id):
        raise ValueError('Invalid session identity')
    if path.is_relative_to(root) and not path.is_relative_to(own):raise ValueError('Foreign session file')
    manager=current_app.config.get('agent_manager')
    loop=manager.get(session_id) if manager is not None else None
    state=deepcopy(loop.context.analysis_state) if loop is not None else load_analysis_state(session_id)
    matches=[row for row in state.tool_receipts if row.get('id')==receipt_id]
    if len(matches)!=1:raise ValueError('The file has no exact receipt')
    receipt=matches[0];action=receipt['tool_name']
    if action not in {'export_data','read_file','list_files','load_data','reload_data'}:
        raise ValueError('The receipt does not own a file delivery')
    context=AgentContext(session_id=session_id,project_name=state.project_name,analysis_state=state)
    def read_original_receipt():
        with use_agent_context(context):
            for name,identity in receipt.get('data_identities',{}).items():
                if (not context.workspace._restore_persisted_snapshot(name)
                        or not context.workspace._receipt_identity_matches(name,identity)):
                    raise ValueError('The original file source is unavailable')
            original=load_receipt_result(session_id=session_id,receipt_id=receipt_id,
                operation=operation_requested(action,receipt['method_parameters']))
            result=original[2]
            context.turn_requirement_ids=[receipt['request_requirement_id']]
            if action!='export_data':
                if action in {'load_data','reload_data'}:
                    from data_agent.agent.operation_effects import _operation_effect
                    # The closed input effect also verifies the raw parent and
                    # any archived object, beyond the receipt's read targets.
                    writes = result.get('source_writes') or {result['raw_dataset']: result['raw_identity']}
                    for name, identity in writes.items():
                        if name not in receipt.get('data_identities', {}):
                            context.workspace._restore_persisted_snapshot(name)
                        if not context.workspace._receipt_identity_matches(name, identity):
                            raise ValueError('The original load effect source is unavailable')
                    if _operation_effect(*original) is None:raise ValueError('No original input effect')
                return file_delivery_bytes(context,receipt,result,path)
            if (resolve_export_destination(context,receipt['method_parameters']['path'])!=path
                    or Path(result['destination']).resolve()!=path):
                raise ValueError('The file is not this receipt working copy')
            claims,artifacts,_,_,effects,rows,_=collect_products(state,session_id,
                receipt_ids={receipt_id},receipt_originals={receipt_id:original},_with_rows=True)
            if not any(artifact['target']['receipt_id']==receipt_id
                       for artifact in artifacts):raise ValueError('The file is not a product of this receipt')
            raw=path.read_bytes()
            if 'sha256:'+hashlib.sha256(raw).hexdigest()!=result['sha256']:
                raise ValueError('The original working copy bytes have changed')
            if raw!=read_artifact_bytes(session_id,result['artifact_path'],result['sha256']):
                raise ValueError('The original immutable copy differs')
            return raw
    return Context().run(read_original_receipt)


def _inherited_file_bytes(session_id, reply_id, path):
    from data_agent.session.history import load_session
    from data_agent.session.public_messages import accepted_artifacts, accepted_reply_message, reply_original

    session = load_session(session_id)
    if not session:
        raise LookupError(session_id)
    message = accepted_reply_message(session["messages"], session_id, reply_id)
    if not message.get("inherited_answer_ref"):
        raise LookupError(reply_id)
    root = get_config().sessions_resolved.resolve()
    relative = path.relative_to(root)
    owner, _ = reply_original(message, session_id)
    if relative.parts[0] != owner:
        raise LookupError(owner)
    public_path = "sessions/" + relative.as_posix()
    artifact_refs = {row["path"]: row for row in accepted_artifacts(message, session_id)}
    selected = artifact_refs.get(public_path)
    if selected is not None:
        expected = selected["sha256"]
    elif path.suffix in {".json", ".png"}:
        html = artifact_refs.get(Path(public_path).with_suffix(".html").as_posix())
        if not html or html["type"] != "chart":
            raise LookupError(public_path)
        manifest = [row for row in list_artifacts(owner) if row.get("id") == html["id"]]
        expected = manifest[0].get("chart_files", {}).get(path.suffix) if len(manifest) == 1 else None
    else:
        raise LookupError(public_path)
    raw = path.read_bytes()
    if not expected or "sha256:" + hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Saved file bytes do not match the accepted reply.")
    return raw


@artifacts_bp.get("/artifacts/<session_id>")
def get_artifacts(session_id: str):
    if session_is_deleted(session_id):
        return jsonify([]), 404
    from data_agent.session.public_messages import public_artifacts
    manager=current_app.config.get('agent_manager')
    loop=manager.get(session_id) if manager is not None else None
    return jsonify(public_artifacts(session_id,context=loop.context if loop else None))


@artifacts_bp.get("/files/<path:filepath>")
def serve_file(filepath: str):
    cfg = get_config()
    parts = Path(filepath).parts
    if parts and Path(parts[0]) == Path("sessions"):
        base_dir = cfg.sessions_resolved
        inner = str(Path(*parts[1:])) if len(parts) > 1 else ""
        resolved = (base_dir / inner).resolve()
    else:
        base_dir = cfg.project_resolved
        resolved = (base_dir / filepath).resolve()

    if not resolved.is_relative_to(base_dir.resolve()):
        return jsonify({"error": "Access denied"}), 403

    if not resolved.exists():
        return jsonify({"error": "File not found"}), 404

    from data_agent.agent.publication.accepted_answers import is_answer_original
    from data_agent.session.artifact_paths import is_private_session_original
    if is_answer_original(resolved) or is_private_session_original(resolved,sessions=cfg.sessions_resolved):
        return jsonify({'error':'Use the accepted reply or its exact evidence detail.'}),403

    if request.args:
        if (set(request.args) == {"session_id", "reply_id"}
                and all(len(request.args.getlist(key)) == 1 and request.args[key]
                        for key in ("session_id", "reply_id"))):
            try:
                raw = _inherited_file_bytes(request.args["session_id"], request.args["reply_id"], resolved)
            except (LookupError, ValueError, OSError, TypeError, IndexError):
                return jsonify({"error": "The file is unavailable for the inherited reply."}), 404
            return send_file(BytesIO(raw), download_name=resolved.name, etag=hashlib.sha256(raw).hexdigest())
        if (set(request.args)!={'session_id','receipt_id'}
                or any(len(request.args.getlist(key))!=1 or not request.args[key]
                       for key in ('session_id','receipt_id'))):
            return jsonify({'error':'Use an exact source or output receipt.'}),403
        try:raw=_receipt_file_bytes(request.args['session_id'],request.args['receipt_id'],resolved)
        except (ValueError,OSError,KeyError,TypeError,AttributeError,OverflowError):
            return jsonify({'error':'The exact file identity or disclosure scope could not be verified.'}),403
        return send_file(BytesIO(raw),download_name=resolved.name,
                         etag=hashlib.sha256(raw).hexdigest())

    sessions = cfg.sessions_resolved.resolve()
    raw=None
    if resolved.is_relative_to(sessions):
        relative = resolved.relative_to(sessions).parts
        if session_is_deleted(relative[0]):
            return jsonify({"error": "Session not found"}), 404
        from data_agent.session.artifact_paths import ARTIFACT_DIRS
        if len(relative)<3 or relative[1] not in ARTIFACT_DIRS:
            return jsonify({'error':'Use the public session or accepted reply.'}),403
        if len(relative) == 3 and relative[1] == 'charts' and resolved.suffix in {'.html','.json','.png'}:
            session_id = relative[0]
            html_ref = f'sessions/{session_id}/charts/{resolved.stem}.html'
            records = [row for row in list_artifacts(session_id) if row.get('path') == html_ref and row.get('type') == 'chart']
            if len(records) > 1:
                return jsonify({'error':'Chart identity is ambiguous'}), 409
            if records:
                record = records[0]
                from data_agent.session.public_messages import public_chart_artifacts
                manager=current_app.config.get('agent_manager')
                loop=manager.get(session_id) if manager is not None else None
                expected = record.get('sha256') if resolved.suffix == '.html' else record.get('chart_files', {}).get(resolved.suffix)
                if resolved.suffix != '.html' and record.get('chart_files') and not expected:
                    return jsonify({'error':'Chart format was not produced'}), 404
                raw=resolved.read_bytes()
                if expected and 'sha256:' + hashlib.sha256(raw).hexdigest() != expected:
                    return jsonify({'error':'Chart file no longer matches its generated bytes'}), 409
                if not any(row['path']==html_ref for row in public_chart_artifacts(
                        session_id,context=loop.context if loop else None)):
                    return jsonify({'error':'Chart disclosure is not permitted'}),403
            else:
                from data_agent.session.history import load_session
                from data_agent.agent.publication.runtime import is_read_only_session
                if not is_read_only_session(load_session(session_id)):
                    return jsonify({'error':'Chart has no original registered output'}),403
        elif len(relative)>=3:
            session_id=relative[0]
            reference='sessions/'+resolved.relative_to(sessions).as_posix()
            records=[row for row in list_artifacts(session_id) if isinstance(row,dict)
                     and row.get('path')==reference]
            if len(records)>1:return jsonify({'error':'File identity is ambiguous'}),409
            from data_agent.session.artifact_paths import is_data_download_original
            if not records and is_data_download_original(resolved,sessions=sessions):
                return jsonify({'error':'Data download has no original registered disclosure proof'}),403
            if relative[1].casefold()=='analysis_flow' and resolved.suffix.casefold()=='.json' and not records:
                return jsonify({'error':'Research original has no registered disclosure proof'}),403
            if records:
                from data_agent.session.public_messages import public_artifacts
                manager=current_app.config.get('agent_manager')
                loop=manager.get(session_id) if manager is not None else None
                if not any(row.get('path')==reference and row.get('id')==records[0].get('id') for row in public_artifacts(
                        session_id,context=loop.context if loop else None)):
                    return jsonify({'error':'File disclosure is not permitted'}),403
                expected=records[0].get('sha256')
                if not expected:
                    from data_agent.session.history import load_session
                    from data_agent.agent.publication.runtime import is_read_only_session
                    if not is_read_only_session(load_session(session_id)):
                        return jsonify({'error':'File has no original byte identity'}),409
                else:
                    raw=resolved.read_bytes()
                    if 'sha256:'+hashlib.sha256(raw).hexdigest()!=expected:
                        return jsonify({'error':'File no longer matches its generated bytes'}),409
            else:
                return jsonify({'error':'Use an exact source or output receipt.'}),403
    else:
        return jsonify({'error':'Use an exact source or output receipt.'}),403

    raw=resolved.read_bytes() if raw is None else raw
    return send_file(BytesIO(raw),download_name=resolved.name,etag=hashlib.sha256(raw).hexdigest())
