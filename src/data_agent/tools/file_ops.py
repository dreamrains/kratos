from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Optional, Literal

from data_agent.config import get_config
from data_agent.tools.registry import registry
from data_agent.agent.publication.contracts import ContractError


def _safe_path(p: str) -> Path:
    """确保路径在工作空间内，防止路径穿越。"""
    if p.replace("\\", "/").startswith("methods/"):
        from data_agent.skills.catalogue import method_path
        return method_path(p)
    if p.startswith("upload:"):
        from data_agent.tools.data_io import _resolve_source
        return _resolve_source(p)
    cfg = get_config()
    from data_agent.session.artifact_paths import resolve_reference
    from data_agent.agent.context import current_session_id
    return resolve_reference(p, project=cfg.project_resolved,
                             sessions=cfg.sessions_resolved, session_id=current_session_id() or "")




def _request_local_sources(context, path):
    """A path this session's own request named is one of its sources.

    Object identity is decided by the recorded path before any byte is read: an
    unrelated candidate never opens. Only the request's own file is verified
    against the digest the host staged, and a changed file is not that version.
    """
    import hashlib
    from data_agent.agent.request_context import current_request_root
    from data_agent.session.history import load_canonical_history
    state = getattr(context, 'analysis_state', None)
    if state is None:
        return None
    try:
        history = load_canonical_history(context.session_id)
        root = current_request_root(state, history.messages)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    recorded = (root or {}).get('request_local_sources')
    if not isinstance(recorded, dict):
        return None
    for reference, expected in recorded.items():
        if not isinstance(reference, str) or not isinstance(expected, str):
            continue
        try:
            if Path(reference).resolve() != path:
                continue
        except (OSError, ValueError):
            continue
        try:
            actual = 'sha256:' + hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            return False
        return actual == expected
    return None


def _registered_session_artifact(context, path):
    """A file this session registered as its own artifact carries its bytes."""
    import hashlib
    from data_agent.session.history import list_artifacts
    try:
        rows = list_artifacts(context.session_id)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    from data_agent.session.source_revocation import revoked_versions
    withdrawn = revoked_versions(context.session_id)
    recorded = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('path'), str):
            continue
        try:
            if _safe_path(row['path']).resolve() != path:
                continue
        except (ValueError, OSError):
            continue
        if withdrawn and row.get('type') in {'chart', 'file'}:
            from data_agent.session.public_messages import public_artifacts
            if not any(item.get('id') == row.get('id')
                       for item in public_artifacts(context.session_id, context=context)):
                raise ContractError('source_revoked', '该产物的来源已删除或撤销访问。')
        digest = str(row.get('sha256') or '')
        if digest:
            recorded.add(digest)
    if not recorded:
        return None
    try:
        actual = 'sha256:' + hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return False
    return True if actual in recorded else False


def _session_loaded_source(context, path):
    """A path this session already loaded stays a source of that session.

    Every loaded version records its own file digest; a file at the same path
    whose bytes match no recorded version is a new version, not one this session
    read.
    """
    workspace = getattr(context, 'workspace', None)
    if workspace is None:
        return None
    digests = set()
    matched = False
    for name in workspace.list_datasets():
        recorded = workspace.get_metadata(name, '_source_path')
        if not isinstance(recorded, str) or not recorded:
            continue
        try:
            if Path(recorded).resolve() != path:
                continue
        except (OSError, ValueError):
            continue
        matched = True
        identity = workspace.get_data_identity(name) or {}
        for origin in identity.get('source_origins') or ():
            if isinstance(origin, dict) and isinstance(origin.get('file_sha256'), str) and origin['file_sha256']:
                digests.add(origin['file_sha256'])
    if not matched:
        return None
    if not digests:
        return False
    try:
        actual = 'sha256:' + hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return False
    return True if actual in digests else False


def _session_recorded_input_path(context, path):
    """A file an earlier real input receipt of this session bound is a source.

    Later requests of the same session continue their own loaded sources; a path
    the session never bound stays unreadable even inside the workspace. The
    receipt also records the exact bytes it read, so a file since replaced at
    that path is not the version this session bound.
    """
    state = getattr(context, 'analysis_state', None)
    if state is None:
        return None
    from data_agent.agent.publication.contracts import digest
    try:
        identity = digest(str(path))
    except (TypeError, ValueError):
        return None
    recorded = set()
    matched = False
    for receipt in getattr(state, 'tool_receipts', None) or ():
        if not isinstance(receipt, dict):
            continue
        binding = receipt.get('operation_binding') or {}
        row = binding.get('input_file') if isinstance(binding, dict) else None
        if not isinstance(row, dict) or row.get('source_id') != identity:
            continue
        matched = True
        expected = row.get('sha256')
        if isinstance(expected, str) and expected:
            recorded.add(expected)
    if not matched:
        return None
    if not recorded:
        return False
    try:
        actual = 'sha256:' + hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return False
    return True if actual in recorded else False


def _configured_data_root(context, path):
    """A file inside this host's configured data roots is a recognized source.

    ``inbox`` and ``data`` are where the product itself tells users to place
    local data; the object data directory is the configured project's. They are
    host configuration, not a location the model can pick: a workspace-root file
    or an arbitrary absolute path outside them is still not a source.
    """
    from data_agent.config import get_config
    cfg = get_config()
    roots = [cfg.inbox_dir, cfg.data_dir]
    project_name = getattr(context, 'project_name', None)
    if project_name:
        try:
            from data_agent.project_manager import get_project_manager
            data_dir = get_project_manager().get_data_dir(project_name)
        except (ImportError, OSError, ValueError):
            data_dir = None
        if data_dir:
            roots.append(Path(data_dir))
    for root in roots:
        try:
            if path.is_relative_to(Path(root).resolve()):
                return True
        except (OSError, ValueError):
            continue
    return None


def _owned_raw_source(context, path, reference):
    """The owners of one raw read inside this session's host grant."""
    import re
    from data_agent.config import get_config
    receipts = list(getattr(context.analysis_state, 'tool_receipts', None) or [])
    if reference.replace('\\', '/').startswith('methods/'):
        # Static material is read by its allowed path once a list_skills receipt named it.
        changed = False
        for receipt in receipts:
            files = (receipt.get('skills_binding') or {}).get('files') if receipt.get('tool_name') == 'list_skills' else None
            for item in files if isinstance(files, list) else ():
                if not isinstance(item, dict) or not isinstance(item.get('path'), str):
                    continue
                try:
                    if Path(item['path']).resolve() != path:
                        continue
                except (OSError, ValueError):
                    continue
                expected = item.get('sha256')
                if not isinstance(expected, str) or not expected:
                    return True
                try:
                    actual = 'sha256:' + hashlib.sha256(path.read_bytes()).hexdigest()
                except OSError:
                    return False
                if actual == expected:
                    return True
                changed = True
        return False if changed else None
    from data_agent.agent.operation_contracts import operation_requested
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.publication.products import verify_product_seal
    from data_agent.agent.compact import _content_addressed_path
    from data_agent.session.source_revocation import identity_revoked, revoked_versions
    from data_agent.session.uploads import session_upload_tickets
    from data_agent.tools.data_io import _resolve_source
    own = (get_config().sessions_resolved / context.session_id / 'tool_outputs').resolve()
    revoked = revoked_versions(context.session_id)
    changed = False
    for receipt in receipts:
        for key in ('detail_ref', 'product_ref', 'summary_ref'):
            ref = receipt.get(key) or {}
            if not isinstance(ref, dict) or not isinstance(ref.get('path'), str) or not ref['path']:
                continue
            try:
                if _safe_path(ref['path']).resolve() != path:
                    continue
            except (ValueError, OSError):
                continue
            if any(identity_revoked(identity, revoked) for identity in receipt.get('data_identities', {}).values()):
                raise ContractError('source_revoked', '该原件包含已删除或撤销访问的数据。')
            if key == 'summary_ref':
                prefix = _content_addressed_path(own, receipt.get('tool_call_id') or '', '').name.rsplit('__', 1)[0]
                if (path.parent != own or not re.fullmatch(re.escape(prefix) + r'__[0-9a-f]{10}\.txt', path.name)
                        or ref.get('sha256') != receipt.get('result_sha256')):
                    continue
            try:
                load_receipt_result(session_id=context.session_id, receipt_id=receipt['id'],
                                    operation=operation_requested(receipt['tool_name'], receipt['method_parameters']))
            except ContractError:
                continue
            if key == 'product_ref' and not verify_product_seal(context, receipt):
                continue
            try:
                raw = path.read_bytes()
            except OSError:
                return False
            if 'sha256:' + hashlib.sha256(raw).hexdigest() != ref.get('sha256'):
                changed = True
                continue
            if key == 'summary_ref' and _content_addressed_path(path.parent, receipt['tool_call_id'], raw.decode('utf-8')).resolve() != path:
                continue
            return True
    # A claimed ticket stays readable in later requests of this session while
    # its bytes still match the ticket; an unselected path is never opened.
    own_uploads = (get_config().sessions_resolved / context.session_id / 'uploads').resolve()
    for ticket in session_upload_tickets(context.session_id):
        if (own_uploads / ticket['upload_id'] / ticket['filename']).resolve() != path:
            continue
        # The ticket resolver verifies the stored bytes against the ticket record
        # and reports a changed file through the ticket owner's own code.
        _resolve_source('upload:' + ticket['upload_id'])
        return True
    return False if changed else None


def require_readable_source(fp: Path, reference: str, *, message: str | None = None,
                            code: str = 'file_not_granted', require_version: bool = True) -> None:
    """A raw read needs an owner in this session's grant, not only a location.

    The file must be a ticket this session claimed, a real tool original that
    one of its receipts recorded, static method material a list_skills receipt
    named, a path this session's own request named, or an artifact/output this
    session registered or already loaded. Other workspace files exist but are
    not readable sources.

    ``require_version`` keeps the recorded version of a granted object: a raw
    read that would return bytes other than the version its owner recorded is
    refused as a changed source, so an old receipt/answer identity is never
    reused for new content. Input producers pass ``False``: an explicit load or
    reload of the named object is a new version and records its own identity.
    Both refusals happen before the tool's own read.
    """
    from data_agent.agent.context import get_current_context
    context = get_current_context()
    if context is None or not context.session_id:
        # Admission reads before the tool's context scope is entered. The
        # current turn owner is then the authoritative context: the same loop
        # whose frame is admitting this call.
        try:
            from data_agent.agent.publication.turns import current_turn_owner
            loop, _frame = current_turn_owner()
        except ContractError:
            loop = None
        except (TypeError, ValueError):
            loop = None
        context = getattr(loop, 'context', None)
    if context is not None and context.session_id:
        resolved = fp.resolve()
        from data_agent.session.source_revocation import path_matches_revoked_source
        if path_matches_revoked_source(context.session_id, resolved):
            raise ContractError('source_revoked', '该文件版本已删除或撤销访问。')
        versioned = (_owned_raw_source(context, resolved, reference),
                     _request_local_sources(context, resolved),
                     _registered_session_artifact(context, resolved),
                     _session_loaded_source(context, resolved),
                     _session_recorded_input_path(context, resolved))
        if any(verdict is True for verdict in versioned):
            return
        if any(verdict is False for verdict in versioned):
            if not require_version:
                return
            raise ContractError('file_source_changed',
                                '文件内容与该来源登记的原版本不一致；请使用原版本或由宿主重新登记。',
                                fault_scope='call', recoverability='correct_proposal')
        # Host configuration data roots are a location owner, not a version
        # record: they grant the file that is there now. A versioned owner above
        # still decides first, so drift under a recorded path is not a new file.
        if _configured_data_root(context, resolved) is True:
            return
    raise ContractError(code, message or '文件不属于本会话已直授的票据、工具原件或方法材料。',
                        fault_scope='call', recoverability='correct_proposal')


def _read_file_page(fp: Path, path: str, *, limit=None, offset=0, max_chars=2000, expected_sha256="") -> dict:
    """One UTF-8 text view and one bounded page, bound to original bytes."""
    require_readable_source(fp, path)
    from data_agent.agent.publication.accepted_answers import is_answer_original
    if is_answer_original(fp):
        raise ValueError('Private answer originals require view=accepted_answer with the exact source slot and SHA.')
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a non-negative integer character offset")
    if type(max_chars) is not int or not 1 <= max_chars <= 2000:
        raise ValueError("max_chars must be an integer from 1 to 2000")
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError("limit must be a positive integer or null")
    if not fp.exists(): raise FileNotFoundError(f"File not found: {path}")
    if fp.is_dir(): raise ValueError(f"{path} is a directory")
    raw = fp.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if expected_sha256 and expected_sha256 != digest:
        raise ContractError('file_changed', 'File changed: restart reading from offset 0.',
                            fault_scope='call', recoverability='correct_proposal')
    content = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    if offset > len(content): raise ValueError("offset exceeds total_chars")
    page = content[offset:offset + max_chars]
    if limit is not None: page = "".join(page.splitlines(keepends=True)[:limit])
    end = offset + len(page)
    return {"schema_version":"file_page.v1", "path":path, "offset":offset, "end_offset":end,
            "content":page, "next_offset":end if end < len(content) else None,
            "returned_chars":len(page), "returned_lines":len(page.splitlines()),
            "total_chars":len(content), "total_bytes":len(raw), "sha256":digest,
            "limit":limit, "max_chars":max_chars,
            "text_view":"UTF-8；CRLF/CR规范化为LF；offset按Unicode字符计算，SHA绑定原始字节",
            "line_limit_basis":"从offset开始的行片段计为一行，保留行结束符；行数与字符上限先到者为准"}




def file_deliveries(context, tool, arguments):
    args=_file_arguments(tool,arguments)
    if tool == 'read_file' and args.get('view') == 'accepted_answer':
        # An exact source handoff is not a newly computed file table.
        return []
    parameters=_file_parameters(tool,args)
    return [{'kind':'table','scope':{'datasets':[],'parameters':parameters}}]


@registry.register(
    name="read_file",
    declare=lambda context, arguments:file_deliveries(context,'read_file',arguments),
    capability={"capability_id":"system.read_file","category":"data_read"},
    output_contract={"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table"]},
    description="读取本轮获准选定文件、准确本会话工具原件或静态方法材料。文件存在和目录位置本身不授读取权。默认view=raw返回file_page.v1，保UTF-8及换行规范化文本，SHA绑定原始字节。明确查阅旧答详情时用view=accepted_answer，按本次answer_slots及answer_details提交source_answer、path、expected_sha256和scope，返回accepted_answer_source_page.v1。分页须完整才可用作原量值引用依据。普通改写直接在终稿引用本轮准确原答材料，无需分页握手。视图有独立view_sha256。offset按字符，max_chars为1—2000，limit可选正行数；同path/SHA及next_offset续读。禁止跨会话和路径穿越。",
    schema_overrides={"limit":{"minimum":1},"offset":{"minimum":0},"max_chars":{"minimum":1,"maximum":2000}},
)
def read_file(path: str, limit: Optional[int] = None, offset: int = 0, max_chars: int = 2000,
              expected_sha256: str = "", view: Literal['raw', 'accepted_answer'] = 'raw',
              source_answer: str = '', scope: Literal['turn', 'session'] = 'turn') -> str:
    fp = _safe_path(path)
    try:
        if view == 'accepted_answer':
            from data_agent.agent.publication.turns import current_turn_owner
            from data_agent.agent.publication.turns import qualify_read
            loop, frame = current_turn_owner()
            args = dict(path=path, limit=limit, offset=offset, max_chars=max_chars,
                        expected_sha256=expected_sha256, view=view, source_answer=source_answer, scope=scope)
            qualify_read(loop, frame, args)
            return json.dumps(_file_result('read_file', args), ensure_ascii=False)
        if view != 'raw' or source_answer or scope != 'turn':
            raise ValueError('raw读取不能夹带旧答选择或其他scope')
        return json.dumps(_read_file_page(fp,path,limit=limit,offset=offset,max_chars=max_chars,expected_sha256=expected_sha256),ensure_ascii=False)
    except ContractError as error:
        return json.dumps(error.as_tool_error(phase='execution'),ensure_ascii=False)
    except Exception as e:
        return f"Error: {e}"






def _file_arguments(tool, arguments):
    if tool not in {'read_file','list_files'}:
        raise ValueError('Unknown file invocation')
    definition=registry.get(tool)
    if definition is None:
        raise ValueError('Unknown file invocation')
    try:
        args=definition.effective_arguments(arguments)
    except (TypeError,ValueError) as exc:
        raise ValueError('Invalid file invocation') from exc
    # The raw file-binding codec omits answer-selection fields. Defaults still
    # come from the actual producer signature, as in dispatch and the receipt.
    if tool=='read_file' and args['view']=='raw':
        if args['source_answer'] or args['scope']!='turn':
            raise ValueError('Invalid raw source selection')
        return {key:value for key,value in args.items()
                if key not in {'view','source_answer','scope'}}
    return args


def _file_parameters(tool,args):
    base={"file_scope":"current_readable","file_output":"content" if tool=="read_file" else "entries"}
    if tool=="read_file":base.update(file_path=args["path"],file_offset=args["offset"],file_limit=args["limit"],file_max_chars=args["max_chars"])
    else:base["file_pattern"]=args["pattern"]
    return base


def _file_entry(reference):
    path=_safe_path(reference)
    path.stat()  # Observe inaccessible/disappeared entries before reading or hashing.
    if path.is_dir():return {"path":reference,"canonical_path":str(path.resolve()),"kind":"directory","bytes":None,"sha256":None}
    if not path.is_file():raise FileNotFoundError(reference)
    raw=path.read_bytes()
    return {"path":reference,"canonical_path":str(path.resolve()),"kind":"file","bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest()}


def _catalog_entry(reference):
    from data_agent.agent.publication.accepted_answers import is_answer_original
    if is_answer_original(_safe_path(reference)):return None
    return _file_entry(reference)


def _file_catalog(pattern):
    from pathlib import PurePosixPath
    from data_agent.agent.context import current_session_id
    from data_agent.session.artifact_paths import ARTIFACT_DIRS
    from data_agent.agent.context import get_current_context
    from data_agent.skills.catalogue import method_catalogue
    if not isinstance(pattern,str) or not pattern.strip() or PurePosixPath(pattern.replace("\\","/")).is_absolute() or ".." in PurePosixPath(pattern.replace("\\","/")).parts:
        raise ValueError("pattern must be a relative controlled-source glob without traversal")
    cfg=get_config();sid=current_session_id() or "";context=get_current_context()
    references={row['path']:row['sha256'].removeprefix('sha256:') for row in method_catalogue()[0]}
    if sid:
        own=cfg.sessions_resolved/sid
        for directory in sorted(ARTIFACT_DIRS):
            if directory=='tool_outputs':
                # Only completed receipt originals are visible products. A
                # dispatch file being sealed for this very catalogue must not
                # change the enumeration between capture and execution.
                for receipt in (context.analysis_state.tool_receipts if context is not None else []):
                    for key in ('detail_ref','product_ref','execution_binding_ref','summary_ref'):
                        ref=receipt.get(key) or {}
                        if isinstance(ref.get('path'),str) and ref['path'].startswith('tool_outputs/'):
                            references['sessions/'+sid+'/'+ref['path']]=ref.get('sha256','').removeprefix('sha256:') or None
                continue
            target=own/directory
            if target.is_dir():
                for item in target.rglob('*'):
                    if item.is_file():references[f"sessions/{sid}/{item.relative_to(own).as_posix()}"]=None
    entries=[];skipped=0
    for reference,expected in sorted(references.items()):
        label=PurePosixPath(reference.replace("\\","/"))
        if not (label.match(pattern) or pattern.startswith('**/') and label.match(pattern[3:])):continue
        try:
            entry=_catalog_entry(reference)
            if entry is None:continue
            if expected is not None and entry['sha256']!=expected:raise ValueError('Selected source version changed')
            entries.append(entry)
        except (OSError,ValueError):skipped+=1
    return {"schema_version":"file_catalog.v1","pattern":pattern,"entries":entries,
        "returned_entries":len(entries),"skipped_entries":skipped,
        "scope":"本会话受控产物及静态方法材料；目录不授内容读取或计算权",
        "status":"partial" if skipped else "complete"}


def _file_result(tool,args, *, answer_reads=None):
    if tool != 'read_file':
        return _file_catalog(args['pattern'])
    if args.get('view', 'raw') == 'accepted_answer':
        from data_agent.agent.context import get_current_context
        from data_agent.agent.publication.answer_source import source_page
        _safe_path(args['path'])  # same current-session/path boundary as raw
        return source_page(get_current_context(), **{k: v for k, v in args.items() if k != 'view'}, reads=answer_reads)
    if args.get('view', 'raw') != 'raw' or args.get('source_answer') or args.get('scope', 'turn') != 'turn':
        raise ValueError('Invalid raw source selection')
    return _read_file_page(_safe_path(args['path']), **{k: v for k, v in args.items()
                                                    if k not in {'view', 'source_answer', 'scope'}})


def _file_permissions(session_id):
    from data_agent.session.artifact_paths import ARTIFACT_DIRS
    cfg=get_config()
    return {"session_id":session_id,"project_root":str(cfg.project_resolved.resolve()),"sessions_root":str(cfg.sessions_resolved.resolve()),"artifact_dirs":sorted(ARTIFACT_DIRS)}


def _capture_file_binding(context,tool,arguments, *, answer_reads=None):
    """Capture the actual file range before dispatch in the existing receipt."""
    from datetime import datetime,timezone
    from data_agent.agent.publication.contracts import digest,encode
    try:
        args=_file_arguments(tool,arguments);result=_file_result(tool,args,answer_reads=answer_reads);params=_file_parameters(tool,args)
        if tool=="read_file":params["file_sha256"]=result["sha256"]
        return {"schema_version":"file_binding.v1","session_id":context.session_id,"tool":tool,"arguments":args,"parameters":params,
            "permission_scope":_file_permissions(context.session_id),"canonical_path":str(_safe_path(args["path"]).resolve()) if tool=="read_file" else str(get_config().project_resolved.resolve()),
            "captured_at":datetime.now(timezone.utc).isoformat(),"snapshot_sha256":digest(encode(result))}
    except (OSError,ValueError,TypeError):return None


def _verify_file_binding(context,receipt,result, *, answer_reads=None):
    """Recheck the captured scope; never infer a file proof from result shape."""
    from data_agent.agent.publication.source_scope import validate_file_binding
    from data_agent.agent.publication.contracts import digest, encode
    binding=receipt.get("file_binding");validate_file_binding(binding,context.session_id)
    tool=receipt["tool_name"];args=_file_arguments(tool,receipt["method_parameters"])
    if binding["tool"]!=tool or binding["arguments"]!=args or binding["permission_scope"]!=_file_permissions(context.session_id) or receipt.get("data_identities") or receipt.get("dataset_refs"):
        raise ValueError("File session, permission or exact invocation changed")
    params=_file_parameters(tool,args)
    if tool=="read_file":params["file_sha256"]=result.get("sha256")
    if params!=binding["parameters"] or digest(encode(result))!=binding["snapshot_sha256"]:raise ValueError("File result or actual range differs from pre-dispatch snapshot")
    if tool=="read_file":
        path=_safe_path(args["path"])
        if str(path.resolve())!=binding["canonical_path"] or encode(_file_result(tool,args,answer_reads=answer_reads))!=encode(result):raise ValueError("File source SHA, canonical path or page changed")
    else:
        if binding["canonical_path"]!=str(get_config().project_resolved.resolve()):raise ValueError("File directory permission changed")
        for entry in result["entries"]:
            if _catalog_entry(entry["path"])!=entry:raise ValueError("Captured file catalogue entry or current readable role changed")
    return binding


def file_delivery_bytes(context,receipt,result,path):
    """Deliver one exact file of this session, not an unscoped project directory."""
    from data_agent.agent.publication.contracts import digest
    from data_agent.agent.publication.accepted_answers import is_answer_original
    from data_agent.session.artifact_paths import is_private_session_original
    path=path.resolve();action=receipt['tool_name']
    from data_agent.session.source_revocation import path_matches_revoked_source
    if path_matches_revoked_source(context.session_id, path):
        raise ValueError('The selected source version has been revoked')
    if is_answer_original(path) or is_private_session_original(path,sessions=get_config().sessions_resolved):
        raise ValueError('Use the exact accepted reply or evidence view')
    if action=='read_file':
        binding=receipt['file_binding']
        if (receipt['method_parameters'].get('view','raw')!='raw'
                or Path(binding['canonical_path']).resolve()!=path
                or result['offset']!=0 or result['next_offset'] is not None
                or result['end_offset']!=result['total_chars']):
            raise ValueError('The receipt is not a complete original file read')
        expected=result['sha256']
    elif action=='list_files':
        entries=[row for row in result['entries'] if row['kind']=='file'
                 and Path(row['canonical_path']).resolve()==path]
        if len(entries)!=1:raise ValueError('The file has no exact catalogue identity')
        expected=entries[0]['sha256']
    elif action in {'load_data','reload_data'}:
        from data_agent.tools.data_io import _resolve_source
        before=receipt['operation_binding'];original=before['input_file']
        if (_resolve_source(receipt['method_parameters']['source']).resolve()!=path
                or original['source_id']!=digest(str(path))):
            raise ValueError('The original input source differs')
        expected=original['sha256']
    else:raise ValueError('The receipt is not an original file source')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=expected.removeprefix('sha256:'):
        raise ValueError('The selected source bytes have changed')
    return raw


def file_delivery_links(context,receipt,result):
    """Links locate the existing exact receipt; the route rechecks its owner."""
    from urllib.parse import quote,urlencode
    action=receipt['tool_name'];cfg=get_config()
    if action=='read_file':
        if receipt['method_parameters'].get('view','raw')!='raw':return []
        candidates=[Path(receipt['file_binding']['canonical_path'])]
    elif action=='list_files':
        candidates=[Path(row['canonical_path']) for row in result['entries'] if row['kind']=='file']
    elif action in {'load_data','reload_data'}:
        from data_agent.tools.data_io import _resolve_source
        candidates=[_resolve_source(receipt['method_parameters']['source'])]
    else:return []
    links=[]
    for path in candidates:
        try:
            path=path.resolve()
            if path.is_relative_to(cfg.sessions_resolved.resolve()):
                reference='sessions/'+path.relative_to(cfg.sessions_resolved.resolve()).as_posix()
            else:reference=path.relative_to(cfg.project_resolved.resolve()).as_posix()
            file_delivery_bytes(context,receipt,result,path)
        except (ValueError,OSError,KeyError,TypeError):continue
        url='/api/files/'+quote(reference,safe='/')+'?'+urlencode({'session_id':context.session_id,'receipt_id':receipt['id']})
        label=path.name.replace('\\','\\\\').replace('[','\\[').replace(']','\\]')
        links.append('['+label+']('+url+')')
    return links


@registry.register(
    name="list_files",
    declare=lambda context, arguments:file_deliveries(context,'list_files',arguments),
    capability={"capability_id":"system.list_files","category":"data_read"},
    output_contract={"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table"]},
    description="按glob筛选本会话受控产物及静态方法材料，返回file_catalog.v1文件目录快照：规范路径、类型、字节数及文件原SHA。真实空目录返回空entries；瞬时消失/不可访问条目明确计数并标部分完成，不将不可见范围称为空。只交付枚举时点的文件元数据，不核验文件内数据结论。",
)
def list_files(pattern: str = "**/*") -> str:
    try:return json.dumps(_file_catalog(pattern),ensure_ascii=False)
    except (OSError,ValueError,TypeError) as exc:return f"Error: Unable to enumerate workspace files: {exc}"

