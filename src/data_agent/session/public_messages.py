"""Public conversation projection; the provider history remains unchanged."""
from __future__ import annotations

import re
import hashlib
import json
import uuid


_ACK_CONTENT = "好的，继续。"
PUBLIC_EXECUTION_FAILURE = "本轮执行未完成。已保存的结论仍保留；内部诊断已记录，未完成项不代表有效结论。"
PREVIEW_PROGRESS = "已读取数据预览；本轮展示的行和字段以正式答复为准。"
FORECAST_PROGRESS = "预测结果已计算；公开的预测点和方法详情以正式答复为准。"
REVIEWED_RESULT_PROGRESS = {
    'preview_data': PREVIEW_PROGRESS,
    'forecast': FORECAST_PROGRESS,
    'synthesize_time_series': '时间序列已对齐；公开的日期、来源和结果以正式答复为准。',
}
_COMPACTED_MARKER = "[Context compressed at turn boundary"

# One public clause per stop cause. Provider text and tool diagnostics stay in
# the internal record; an unlisted cause is classified only by its origin.
_STOP_CAUSES = {
    "elapsed_time": "本轮执行时间额度已用完",
    "output_budget": "模型输出达到长度上限",
    "round_cap_exceeded": "本轮模型轮次已达到上限",
    "tool_calls": "本轮工具调用额度已用完",
    "fallback_calls": "本轮程序执行额度已用完",
    "consecutive_tool_errors": "本轮工具连续执行失败",
    "repeated_tool_errors": "同一工具调用重复失败",
    "repeated_run_python_failure": "程序执行重复失败",
    "repeated_nonblocking_permission": "同一方法许可重复请求",
    "execution_guard": "执行守卫终止了后续调用",
    "request_context_capacity": "完整请求超过当前模型容量",
    "empty_model_response": "模型返回为空",
}


def stop_notice(code, *, tool_name=None):
    """The public clause for why a turn stopped, without a trailing mark."""
    if code in _STOP_CAUSES:
        return _STOP_CAUSES[code]
    return "工具执行中止了本轮" if tool_name else "模型请求失败"


def stopped_delivery_notice(code, *, tool_name=None, complete=False):
    """The notice of a stopped turn that still delivered verifiable results.

    It is saved with the committed answer, so the live stream and a cold read show the same text.
    """
    delivery = "本轮所求结果已交付。" if complete else "已保留本轮可核的结果，未完成项见答复。"
    return "**执行停止：** " + stop_notice(code, tool_name=tool_name) + "。" + delivery


def _is_compaction_ack(messages: list[dict], index: int) -> bool:
    """The synthetic compaction ACK adjacent to the compressed-context marker.

    compact_history inserts this assistant message right after the compressed
    user message.  It is machinery, not an assistant statement: left in the
    grouping it steals the reply-group identity (a fresh uuid propagated over
    the surviving messages' persisted ids) and prepends itself to the grouped
    content, so a client holding the pre-compaction turn identity can no
    longer match its reply (P1-6 item 4, real M03 export failures).
    """
    message = messages[index]
    if message.get("role") != "assistant":
        return False
    if str(message.get("content") or "").strip() != _ACK_CONTENT:
        return False
    if index == 0:
        return False
    previous = messages[index - 1]
    return (
        previous.get("role") == "user"
        and str(previous.get("content") or "").lstrip().startswith(_COMPACTED_MARKER)
    )


def drop_compaction_acks(messages: list[dict]) -> list[dict]:
    """Return the message list without the synthetic compaction ACK entries."""
    return [
        message for index, message in enumerate(messages)
        if not _is_compaction_ack(messages, index)
    ]


def assign_reply_ids(messages: list[dict], *, legacy_session_id=None) -> None:
    """Persist one server-owned identity per assistant reply across tool steps."""
    current = None
    originals = [dict(message) for message in messages] if legacy_session_id else ()
    for index, message in enumerate(messages):
        if _is_compaction_ack(messages, index):
            continue
        if message.get("role") == "user":
            current = None
        elif message.get("role") == "assistant":
            current = current or message.get("reply_id")
            if not current and legacy_session_id:
                anchor = json.dumps([legacy_session_id, index, originals[:index + 1]], sort_keys=True,
                                    ensure_ascii=False, default=str)
                current = "legacy_" + hashlib.sha256(anchor.encode()).hexdigest()
            current = current or "reply_" + uuid.uuid4().hex
            message["reply_id"] = current
            if message.get("answer_ref"):
                current = None


def _expanded_public_history(messages: list[dict], session_id: str, *, strict=False,
                             archives: dict[str, bytes] | None = None, errors=None,
                             archive_digests=None) -> list[dict]:
    """Read the canonical prefix chain in order, validating each archive once."""
    from data_agent.session.history import read_canonical_prefix

    expanded = []
    visited = set()
    stack = [(iter(enumerate(messages)), messages, None)]
    while stack:
        entries, segment, inherited = stack[-1]
        entry = next(entries, None)
        if entry is None:
            stack.pop()
            continue
        index, message = entry
        if _is_compaction_ack(segment, index):
            continue
        inherited_from = message.get("inherited_from", inherited)
        reference = message.get("canonical_transcript")
        if not reference:
            if inherited_from and inherited:
                message = dict(message, inherited_from=inherited_from)
                if message.get("answer_ref"):
                    message["inherited_answer_ref"] = dict(message.pop("answer_ref"), session_id=inherited_from)
                    message.pop("answer_id", None)
                    message.pop("answer_sha256", None)
            expanded.append(message)
            continue
        try:
            name = reference["filename"]
            if name in visited:
                raise ValueError("Repeated canonical transcript identity")
            visited.add(name)
            archived = read_canonical_prefix(session_id, reference, message, archives=archives)
        except (ValueError, OSError, KeyError, TypeError, UnicodeError) as exc:
            if strict:
                raise
            if errors is not None:
                errors.append(exc)
            expanded.append({"role": "assistant", "content": "历史归档不可核，原答案暂不可展示。"})
        else:
            if archive_digests is not None:
                archive_digests.append((name, reference["sha256"]))
            stack.append((iter(enumerate(archived)), archived, inherited_from))
    return expanded


def reply_original(message: dict, session_id: str) -> tuple[str, dict]:
    if reference := message.get('answer_ref'):
        return session_id, reference
    reference = dict(message['inherited_answer_ref'])
    return reference.pop('session_id'), reference


def _validate_reply_reference(message: dict, reference=None) -> None:
    """Match canonical prose to its saved AA identity without loading all AAs."""
    from data_agent.agent.publication.contracts import digest
    if reference is None:
        reference = message.get('answer_ref')
    body = message.get('content')
    if (not isinstance(reference, dict) or ("content" in message and not isinstance(body, str))
            or not isinstance(reference.get('answer_id'), str) or not reference['answer_id']
            or ('content' in message and digest(body) != reference.get('content_sha256'))
            or message.get('answer_id', reference['answer_id']) != reference['answer_id']
            or message.get('answer_sha256', reference['content_sha256']) != reference['content_sha256']):
        raise ValueError('Accepted answer body or identity mismatch')


def read_accepted_reply(message: dict, session_id: str, *, answer=None) -> dict:
    """Verify the canonical reply and its exact persisted accepted answer."""
    from data_agent.agent.publication.accepted_answers import read_answer

    owner, reference = reply_original(message, session_id)
    _validate_reply_reference(message, reference)
    if answer is None:
        answer = read_answer(owner, reference)
    if (("content" in message and answer["body"] != message["content"])
            or message.get("answer_id", answer["answer_id"]) != answer["answer_id"]
            or message.get("answer_sha256", answer["content_sha256"]) != answer["content_sha256"]):
        raise ValueError("Accepted answer body or identity mismatch")
    return answer



def accepted_reply_message(messages: list[dict], session_id: str, reply_id: str) -> dict:
    candidates=[message for message in _expanded_public_history(messages,session_id,strict=True)
        if message.get('role')=='assistant' and message.get('reply_id')==reply_id
        and (message.get('answer_ref') or message.get('inherited_answer_ref'))
        and message.get('publication_rejected') is not True and message.get('execution_internal') is not True]
    if not candidates:raise LookupError('No accepted reply has this identity')
    if len(candidates)!=1:raise ValueError('Accepted reply identity is ambiguous')
    return candidates[0]


def accepted_reply_evidence(messages: list[dict], session_id: str, reply_id: str) -> tuple[dict, str]:
    """Read exact published membership as history, without granting current use."""
    from data_agent.agent.publication.accepted_answers import public_answer_access
    message=accepted_reply_message(messages,session_id,reply_id)
    answer=read_accepted_reply(message,session_id)
    view=public_answer_access(answer, evidence=True)
    return view,reply_original(message, session_id)[1]['sha256']


def accepted_artifacts(message: dict, session_id: str, *, answer=None) -> list[dict]:
    """Read the accepted reply's exact selected artifact bytes and identities."""
    _render_spans = {}
    from data_agent.agent.publication.facts import artifact_identity_matches,registered_artifact_description
    from data_agent.session.artifact_paths import resolve_reference
    from data_agent.session.history import list_artifacts
    from data_agent.config import get_config
    try:
        session_id, _ = reply_original(message, session_id)
        cfg = get_config()
        sessions = cfg.sessions_resolved.resolve()
        own = (sessions / session_id).resolve()
        charts = (own / "charts").resolve()
        if own.parent != sessions or own.name != session_id or charts != own / "charts":
            return []
        accepted = read_accepted_reply(message, session_id) if answer is None else answer
        from data_agent.agent.publication.accepted_answers import revoked_answer_products
        from data_agent.session.source_revocation import revoked_versions
        revoked = revoked_versions(session_id)
        _, denied, _ = revoked_answer_products(accepted, revoked) if revoked else ({}, set(), False)
        from data_agent.agent.publication.renderer import accepted_render_rows
        visible={row['ref'] for row in accepted_render_rows(accepted,{'artifact'},visible=True, spans=_render_spans)}
        # Old originals can retain rejected selections. Their bytes remain
        # history; only actual accepted members authorize a public download.
        selected = [row for row in accepted["artifact_refs"] if row.get('id') in visible - denied]
        manifest = list_artifacts(session_id)
        if not isinstance(selected, list) or not isinstance(manifest, list):
            return []
    except (OSError, ValueError, KeyError, TypeError):
        return []
    candidates = {}
    for artifact in selected:
        try:
            if (not isinstance(artifact, dict) or artifact.get("session_id") != session_id
                    or not all(isinstance(artifact.get(key), str) and artifact[key]
                               for key in ("id", "path", "description", "sha256"))):
                continue
            path = resolve_reference(artifact["path"], project=cfg.project_resolved,
                                     sessions=cfg.sessions_resolved, session_id=session_id)
            if (not path.is_relative_to(own) or artifact.get('type')=='chart'
                    and (not path.is_relative_to(charts) or path.suffix.lower()!='.html')):
                continue
            relative = path.relative_to(own).as_posix()
            public_path = "sessions/" + session_id + "/" + relative
            records = [record for record in manifest if isinstance(record, dict)
                       and record.get("path") == public_path
                       and all(record.get(key) == artifact[key]
                               for key in ("id", "type", "sha256"))
                       and registered_artifact_description(record)==artifact["description"]]
            if len(records) != 1 or not artifact_identity_matches(session_id, dict(artifact, path=relative)):
                continue
            # The manifest verifies a selected identity; it never supplies extra
            # charts, grants current-data access, or substitutes a title match.
            projected = {key: artifact[key] for key in ("id", "type", "description", "sha256")}
            projected["path"] = public_path
            candidates.setdefault(public_path, []).append(projected)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return [items[0] for items in candidates.values() if len(items) == 1]


def accepted_chart_artifacts(message: dict, session_id: str, *, answer=None) -> list[dict]:
    """Display only the accepted reply's exact selected chart members."""
    return [row for row in accepted_artifacts(message,session_id,answer=answer) if row['type']=='chart']


def history_revocations(messages, session_id):
    from data_agent.session.source_revocation import revoked_versions

    return {sid: revoked_versions(sid) for sid in {
        session_id, *(m["inherited_from"] for m in messages if m.get("inherited_from")),
        *(m["inherited_answer_ref"]["session_id"] for m in messages if m.get("inherited_answer_ref")),
    }}


def model_history_inputs(messages: list[dict], session_id: str, *, revoked=None) -> list[dict]:
    """Remove withdrawn material before sending any model history or summary input."""
    from data_agent.agent.publication.accepted_answers import public_answer_access

    revoked = history_revocations(messages, session_id) if revoked is None else revoked
    if not any(revoked.values()) and all("content" in message or not (message.get("answer_ref") or
           message.get("inherited_answer_ref")) for message in messages):
        return messages
    projected = []
    for message in messages:
        own = message.get("inherited_from", session_id)
        if message.get("answer_ref") or message.get("inherited_answer_ref"):
            own, _ = reply_original(message, session_id)
            try:
                answer = read_accepted_reply(message, session_id)
                body, restricted = public_answer_access(answer) if revoked.get(own) else (answer["body"], False)
            except (ValueError, OSError, KeyError, TypeError):
                body, restricted = "此条正式答复的原件不可核。", True
            projected.append({"role": "assistant", "content": body} if restricted else {**message, "content": body})
        elif revoked.get(own) and message.get("role") != "user":
            row = {"role": message["role"], "content": "原过程涉及已撤销访问的数据。"}
            if "tool_call_id" in message:
                row["tool_call_id"] = message["tool_call_id"]
            if "tool_calls" in message:
                row["tool_calls"] = [dict(call, function={"name": call["function"]["name"], "arguments": "{}"})
                                     for call in message["tool_calls"]]
            projected.append(row)
        else:
            projected.append(message)
    return projected


def _public_receipt_artifacts(session_id: str, *, manifest=None, context=None) -> list[dict]:
    """Project chart, data-export and research files through their original owner.

    Accepted reply members remain exact historical data. Other current outputs
    use their original receipt; this reader creates no execution permission.
    """
    from copy import deepcopy
    from contextvars import Context
    from data_agent.session.history import list_artifacts,load_session
    from data_agent.agent.publication.runtime import is_read_only_session
    from data_agent.agent.operation_contracts import RECORD_OPERATIONS
    record_types={kind for kind,_ in RECORD_OPERATIONS.values()}
    records=list_artifacts(session_id) if manifest is None else manifest
    if not isinstance(records,list):return []
    outputs=[row for row in records if isinstance(row,dict) and row.get('type') in {'chart','file'} | record_types
            and isinstance(row.get('path'),str)]
    stored=load_session(session_id)
    if is_read_only_session(stored):return outputs  # Historical bytes, never an execution reader.
    outputs=[row for row in outputs if all(isinstance(row.get(key),str) and row[key] for key in ('id','sha256'))]
    paths={row['path'] for row in outputs if sum(other['path']==row['path'] for other in outputs)==1}
    allowed=set()
    if stored:
        try:
            for message in _expanded_public_history(stored['messages'],session_id,strict=True):
                if message.get('answer_ref') and message.get('reply_id'):
                    allowed.update(row['path'] for row in accepted_artifacts(message,session_id))
        except (ValueError,OSError,KeyError,TypeError):
            pass  # Unreadable history supplies no additional published members.
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.context import AgentContext,get_current_context,use_agent_context
    from data_agent.agent.publication.facts import receipt_artifact_path, read_receipt_payload, read_chart_metadata
    from data_agent.agent.publication.products import collect_products
    from data_agent.session.source_revocation import identity_revoked, revoked_versions
    revoked = revoked_versions(session_id)
    current=context if context is not None else get_current_context()
    def read_original_receipts(state):
        isolated=AgentContext(session_id=session_id,project_name=state.project_name,analysis_state=state)
        with use_agent_context(isolated):
            for receipt in state.tool_receipts:
                if receipt.get('tool_name') not in {'create_chart','export_data'} | RECORD_OPERATIONS.keys():continue
                if any(identity_revoked(identity, revoked) for identity in receipt.get('data_identities', {}).values()):
                    continue
                path=None
                try:
                    if receipt['tool_name']=='create_chart':
                        original=read_receipt_payload(isolated,receipt)
                        path=original.get('artifact_path')
                        read_chart_metadata(session_id,original['chart_metadata_ref'],original['chart_metadata_sha256'])
                    else:path=receipt_artifact_path(isolated,receipt)
                    if path not in paths or path in allowed:continue
                    if receipt['tool_name'] in RECORD_OPERATIONS:
                        # A free research original's saved effect and accepted
                        # prose remain visible; it is not a data product.
                        from data_agent.agent.operation_effects import resolve_operation_effect
                        effect=resolve_operation_effect(session_id=session_id,receipt_id=receipt['id'])
                        if (effect and effect['object']['kind']=='file'
                                and 'sessions/'+session_id+'/'+effect['object']['name']==path):allowed.add(path)
                        continue
                    if receipt['tool_name']=='create_chart':
                        # This session's real chart files are deliverable; the once
                        # review still decides what the formal answer selects.
                        allowed.add(path)
                        continue
                    for name,identity in receipt.get('data_identities',{}).items():
                        if (not isolated.workspace._restore_persisted_snapshot(name)
                                or not isolated.workspace._receipt_identity_matches(name,identity)):
                            raise ValueError('Original output source is unavailable')
                    isolated.turn_requirement_ids=[receipt['request_requirement_id']]
                    claims,artifacts,_,_,effects,rows,_=collect_products(state,session_id,
                        receipt_ids={receipt['id']},_with_rows=True)
                    if any('sessions/'+session_id+'/'+artifact['path']==path
                           for artifact in artifacts):allowed.add(path)
                except (ValueError,OSError,KeyError,TypeError,OverflowError):
                    if path is not None:allowed.discard(path)
                    continue
    try:
        state=deepcopy(current.analysis_state) if current is not None and current.session_id==session_id else load_analysis_state(session_id)
        # A public reader must not replace the caller's live execution context.
        # Its copy still verifies original receipts and scope in a fresh context.
        Context().run(read_original_receipts,state)
    except (ValueError,OSError,KeyError,TypeError,AttributeError):
        pass
    return [row for row in outputs if row['path'] in paths and row['path'] in allowed]


def public_chart_artifacts(session_id: str, *, manifest=None, context=None) -> list[dict]:
    """The chart subset for exact family downloads."""
    return [row for row in _public_receipt_artifacts(session_id,manifest=manifest,context=context)
            if row['type']=='chart']


def public_artifacts(session_id: str, *, context=None) -> list[dict]:
    """Project receipted chart/data files once for every existing public list."""
    from data_agent.session.history import list_artifacts, session_is_deleted
    from data_agent.session.artifact_paths import resolve_reference,is_private_session_original
    from data_agent.agent.publication.accepted_answers import is_answer_original
    from data_agent.config import get_config
    if session_is_deleted(session_id):
        return []
    records=list_artifacts(session_id)
    if not isinstance(records,list):return []
    visible={row['path'] for row in _public_receipt_artifacts(session_id,manifest=records,context=context)}
    cfg=get_config();projected=[]
    for row in records:
        if (not isinstance(row,dict) or not isinstance(row.get('type'),str)
                or not isinstance(row.get('path'),str) or row['type']=='accepted_answer'):continue
        try:
            path=resolve_reference(row['path'],project=cfg.project_resolved,sessions=cfg.sessions_resolved,session_id=session_id)
            if is_answer_original(path) or is_private_session_original(path,sessions=cfg.sessions_resolved):continue
        except (ValueError,OSError,KeyError,TypeError):continue
        # Previously registered static documents remain files. No active tool
        # produces these formats; this grants no current data/export authority.
        historical_file=(path.parent==(cfg.sessions_resolved/session_id/'reports').resolve()
            and path.suffix.lower() in {'.md','.txt','.html','.pdf'} and path.is_file()
            and row.get('sha256')=='sha256:'+hashlib.sha256(path.read_bytes()).hexdigest())
        if row.get('path') in visible or historical_file:projected.append(row)
    return projected


def tool_progress_label(name: str) -> str:
    from data_agent.tools.registry import registry

    definition = registry.get(name) if isinstance(name, str) else None
    return definition.description.split('。', 1)[0].split('\n', 1)[0] if definition else '处理本轮请求'


def public_messages(messages: list[dict], session_id: str = "", *, include_accepted_artifacts: bool = False) -> list[dict]:
    from data_agent.session.source_revocation import revoked_versions

    messages = _expanded_public_history(messages, session_id) if session_id else messages
    projected = []
    current_reply = None
    accepted_replies = set()
    access = {}

    def withdrawn(owner):
        if owner not in access:
            access[owner] = revoked_versions(owner)
        return access[owner]

    for index, message in enumerate(messages):
        item = dict(message)
        item.pop("accepted_artifacts", None)
        item.pop("confirmation_free_input", None)
        if item.get("publication_rejected") is True or item.get("execution_internal") is True:
            continue
        formal = item.get('role') == 'assistant' and (item.get('answer_ref') or item.get('inherited_answer_ref'))
        if formal:
            try:
                owner, reference = reply_original(item, session_id)
                if "content" not in item or owner and withdrawn(owner):
                    answer = read_accepted_reply(item, session_id)
                    if owner and withdrawn(owner):
                        from data_agent.agent.publication.accepted_answers import public_answer_access
                        item["content"], restricted = public_answer_access(answer)
                        if restricted:
                            item["source_access"] = "restricted"
                    else:
                        item["content"] = answer["body"]
                else:
                    _validate_reply_reference(item, reference)
                item["answer_id"] = reference["answer_id"]
                item["answer_sha256"] = reference["content_sha256"]
            except (ValueError, OSError, KeyError, TypeError):
                for key in ("answer_ref", "inherited_answer_ref", "answer_id", "answer_sha256"):
                    item.pop(key, None)
                item["content"] = "此条正式答复的原件暂不可核。"
                formal = False
        item.pop("execution_error", None)
        if item.get('role') == 'tool':
            item['progress_label'] = tool_progress_label(item.get('name', ''))
            item['progress_status'] = 'failed' if item.get('tool_issue') else (
                'done' if isinstance(item.get('tool_receipt_ref'), dict) else 'recorded')
        if (item.get('role') == 'tool' and item.get('name') in REVIEWED_RESULT_PROGRESS
                and isinstance(item.get('tool_receipt_ref'), dict) and not item.get('tool_issue')):
            item['public_summary'] = REVIEWED_RESULT_PROGRESS[item['name']]
        if item.get('role') == 'tool' and isinstance(item.get('public_summary'),str):
            item['content']=item['public_summary']
        elif item.get('role') == 'tool' and isinstance(item.get('tool_receipt_ref'),dict):
            # A historical receipted call may predate the public projection.
            # Missing public material never makes its complete private context
            # the fallback. The canonical message and receipt remain intact.
            item['content']='该调用没有独立公开摘要；结果以原正式答复为准。'
        if item.get('role') == 'tool' and isinstance(item.get('tool_receipt_ref'),dict):
            item['tool_receipt_ref']={key:value for key,value in item['tool_receipt_ref'].items() if key=='receipt_id'}
        if item.get('role') == 'tool' and item.get('tool_issue'):
            item['content'] = item.get('public_summary') or '本次工具调用未完成；相关未完成项不代表有效结论。'
            item.pop('tool_issue', None)
            item.pop('resolves', None)
        if item.get('role') == 'tool' and session_id and withdrawn(item.get('inherited_from') or session_id):
            item['content'] = '部分数据已删除或撤权。保留的结果可在正式答复中查看。'
            item.pop('public_summary', None)
            item.pop('public_file_refs', None)
        if _is_compaction_ack(messages, index):
            continue
        # Provider history retains actual calls for execution and reproduction.
        # Public history keeps only their progress identity, never the complete
        # program, query or arbitrary constants carried in execution arguments.
        if item.get("role") == "assistant" and item.get("tool_calls"):
            item["content"] = ""
            item['tool_calls']=[dict({k:call[k] for k in ('id','type') if k in call},
                function={'name':call.get('function',{}).get('name','')})
                for call in item['tool_calls'] if isinstance(call,dict)
                and isinstance(call.get('function',{}),dict)]
        if item.get("role") == "user":
            current_reply = None
        elif item.get("role") == "assistant":
            # Read-only compatibility for old sessions; no migration writes.
            stored_reply = item.get("reply_id")
            if formal and stored_reply:
                current_reply = stored_reply
            elif not current_reply:
                current_reply = stored_reply if stored_reply not in accepted_replies else None
                if not current_reply:
                    anchor = json.dumps([session_id, index, messages[:index + 1]], sort_keys=True, ensure_ascii=False, default=str)
                    current_reply = "legacy_" + hashlib.sha256(anchor.encode()).hexdigest()
            item["reply_id"] = current_reply
        if include_accepted_artifacts and formal:
            if item.get("inherited_answer_ref"):
                from urllib.parse import urlencode
                query = urlencode({"session_id": session_id, "reply_id": item["reply_id"]})
                item["accepted_artifacts"] = [
                    dict(artifact, reply_query=query) for artifact in accepted_artifacts(message, session_id)
                ]
            else:
                item["accepted_artifacts"] = accepted_chart_artifacts(message, session_id)
        content = item.get("content")
        if item.get("role") == "user" and isinstance(content, str):
            value = content.strip()
            if value.startswith("<confirmation_response ") and value.endswith("</confirmation_response>"):
                marker = "\nUser answered:"
                start, end = value.rfind(marker), value.rfind("\n</confirmation_response>")
                if start >= 0 and end > start:
                    item["content"] = value[start + len(marker):end].strip() or "已确认"
                    display = item.get("confirmation_display")
                    if isinstance(display, dict) and isinstance(display.get("answer"), str):
                        item["content"] = "\n".join(filter(None, [display.get("question"), display["answer"]]))
                    item["is_confirmation_response"] = True
        projected.append(item)
        if formal:
            accepted_replies.add(item["reply_id"])
            current_reply = None
    return projected


def assistant_replies(messages: list[dict], session_id: str = "") -> list[dict]:
    """Match the UI's assistant grouping across tool messages in each user turn."""
    replies = []
    current = None
    for message in public_messages(messages, session_id):
        role, content = message.get("role"), message.get("content", "")
        if role == "user":
            current = None
        elif role == "assistant":
            if current is None or current["reply_id"] != message["reply_id"]:
                current = {"content": "", "chart_paths": [], "reply_id": message["reply_id"]}
                replies.append(current)
            if isinstance(content, str) and content.strip():
                current["content"] = "\n\n".join(filter(None, [current["content"], content.strip()]))
            # A reply may contain intermediate assistant messages followed by
            # one accepted terminal message.  Keep the server-owned terminal
            # publication binding with the grouped reply; public readers must never
            # guess it from the latest packet in the session.
            if message.get("answer_ref"):
                current["answer_id"] = message["answer_id"]
                current["answer_ref"] = dict(message["answer_ref"])
                current["answer_sha256"] = message["answer_sha256"]
                if message.get("source_access"):
                    current["source_access"] = message["source_access"]
                # One accepted terminal body owns the public reply, never pre-tool prose.
                current["content"] = message["content"]
                current["chart_paths"] = []
        elif role == "tool" and current is not None and not current.get("answer_ref") and isinstance(content, str):
            current["chart_paths"].extend(re.findall(r"Chart saved:\s*(sessions/\S+\.html)", content))
    return [reply for reply in replies if reply["content"].strip() or reply["chart_paths"]]


def public_reply(session_id: str, reply_id: str) -> dict:
    from data_agent.session.history import load_reply_records

    records = load_reply_records(session_id, reply_id)
    matches = [reply for reply in assistant_replies(records, session_id) if reply["reply_id"] == reply_id]
    return matches[0] if len(matches) == 1 else {}
