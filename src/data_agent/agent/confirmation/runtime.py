"""Runtime adapters that connect direct questions to the confirmation kernel."""

from __future__ import annotations
import data_agent.agent.confirmation.decision as _owned_decision
import data_agent.agent.request_requirements as _owned_request_requirements
from typing import Any

import hashlib
import json
import re

from data_agent.agent.confirmation.models import (
    AnswerMode,
    ConfirmationContractError,
    ConfirmationOption,
    ConfirmationRecord,
    ConfirmationRequest,
    ConfirmationStatus,
    record_only_accepts_free_text,
    QuestionCandidate,
)
from data_agent.agent.confirmation.decision import (
    decision_context_from_payload,
    stable_decision_key,
)
from dataclasses import fields as dataclass_fields
from data_agent.agent.confirmation_policy import (
    OBSOLETE_CONFIRMATION_TYPES,
    is_obsolete_confirmation_record,
)
from data_agent.agent.confirmation.actions import ResolutionActionRegistry


def necessary_scope_pending(loop, root):
    """Only an applicable necessary-scope selection releases its own dependency."""
    from data_agent.agent.request_requirements import load_confirmed_scope_requirements
    from data_agent.session.history import load_canonical_history

    if not root.get('confirmation_order'):
        return False
    history = load_canonical_history(loop.session_id)
    effective = load_confirmed_scope_requirements(loop.context.analysis_state, history)
    scope = next((req.get('confirmed_necessary_scope') for req in effective if req['id'] == root['id']), None)
    if not scope:
        return True
    record = confirmation_service(loop).get(loop.session_id, scope['confirmation_id'])
    return not confirmation_binding_is_current(record, context=loop.context, scope=loop.context.workspace_scope)


def _cost_option_operands(original, options):
    """Validate the literal alternative operands, independent of label wording/order."""
    from data_agent.agent.request_language import affirmative_directive

    first = re.search(r'(?:仅|只)\s*扣(?:除)?(?P<operand>[\w]{1,32}?)成本', original)
    second = re.search(r'(?:也|或)[^，,。；;]*?扣(?:除)?(?P<operand>[\w]{1,32}?)成本', original)
    if not first or not second or first['operand'] == second['operand']:
        return ()
    names = (first['operand'], second['operand'])
    matched = {}
    for option in options:
        label = re.sub(r'^(?:[A-Za-z][.、]\s*)', '', option.label)
        if not affirmative_directive(label) or not re.search(r'扣(?:除)?', label):
            return ()
        # Only the two exact accounting operands from the positive original
        # are in scope. Strip each at its actual location before validating
        # the remaining connectors and expression of the same operation.
        indexes = [i for i, name in enumerate(names) if name in label]
        for i in indexes:
            label = re.sub(re.escape(names[i]) + r'(?:成本)?', '', label, count=1)
        if not re.fullmatch(r'(?:仅|只|同时|都|均|\s|扣除?|和|及|与|、)*', label):
            return ()
        key = tuple(indexes)
        if key in matched:
            return ()
        matched[key] = option
    return (matched[(0,)], matched[(0, 1)]) if matched.keys() == {(0,), (0, 1)} else ()


def canonical_scope_question(loop, arguments):
    """Bind a natural accounting choice expressed as the original two cost operands."""
    if (not isinstance(arguments, dict) or arguments.get('confirmation_type') != 'scope_confirmation'
            or any(arguments.get(key) for key in ('necessary_scope', 'questions', 'multi_select',
                'state_updates', 'measurement_mapping', 'reuse_decision_id', 'upload_object_binding',
                'related_task_id', 'related_spec_id'))):
        return arguments
    from pandas.api.types import is_numeric_dtype
    from data_agent.agent.request_context import _without_upload_footer
    from data_agent.agent.request_context import current_request_root

    root = current_request_root(loop.context.analysis_state, loop.messages)
    uploads = root.get('request_upload_sources', {}) if root else {}
    options = arguments.get('options')
    if len(uploads) != 1 or not isinstance(options, list) or len(options) != 2:
        return arguments
    original = _without_upload_footer(root['original_text'], uploads)
    if not root.get('confirmation_order'):
        return arguments
    options = _normalise_options(options)
    scopes = _cost_option_operands(original, options)
    if not scopes:
        return arguments
    dataset, = uploads
    identity = uploads[dataset]['identity']
    workspace = loop.context.workspace
    if identity['role'] != 'analysis' or not workspace._receipt_identity_matches(dataset, identity):
        return arguments
    columns = workspace._native_input_schema(dataset) or {}
    if [column for column, dtype in columns.items() if is_numeric_dtype(dtype)] != ['amount']:
        return arguments

    choices = []
    source = getattr(loop, '_publication_request_source', {})
    if source.get('request_id') != root['source_message_ref']:
        return arguments
    source_ref = source['message_ref']
    total = {'datasets': [dataset], 'quantity': 'sum', 'metrics': ['amount']}
    for choice in scopes:
        choices.append({'label': choice.label, 'value': choice.value,
                        'results': [{'source_ref': source_ref, 'scope': total,
                                     'meaning': '保留当前销售金额合计，净收益采用此选项的成本口径'}],
                        'explicit_limit_refs': [source_ref]})
    return {'necessary_scope': {'choices': choices}}


def build_direct_question_candidate(
    *,
    session_id: str,
    turn_id: str,
    message_version: int,
    request: Any,
) -> QuestionCandidate:
    """Convert a direct ask_user_question signal into a policy candidate."""

    candidate = _build_question_candidate(
        session_id=session_id, turn_id=turn_id, message_version=message_version,
        request=request, source="ask_user_question", operation="direct_user_question", id_prefix="direct",
    )
    context = str(_request_value(request, "context", "") or "")
    if not context.lstrip().startswith("["):
        return candidate
    try:
        questions = json.loads(context)
    except ValueError as exc:
        raise ConfirmationContractError("multi-question context must be a JSON array") from exc
    if (not isinstance(questions, list) or not 1 <= len(questions) <= 4
            or any(not isinstance(q, dict) or not isinstance(q.get("question"), str) or not q["question"].strip() for q in questions)):
        raise ConfirmationContractError("multi-question context must contain 1 to 4 complete questions")
    bindings = []
    for index, question in enumerate(questions):
        payload = {key: candidate.resolution_params[key] for key in (
            "confirmation_type", "blocking_reason", "state_updates", "related_task_id", "related_spec_id", "scope_data_version"
        ) if key in candidate.resolution_params}
        # Display metadata is preserved in input, but a model cannot mint host
        # provenance, data versions, defaults, or state actions in a child.
        payload.update({key: question[key] for key in
                        ("question", "options", "multi_select", "confirmation_type", "reuse_decision_id") if key in question})
        payload["context"] = ""
        member = _build_question_candidate(
            session_id=session_id, turn_id=turn_id + ":question:" + str(index),
            message_version=message_version, request=payload, source="ask_user_question",
            operation="direct_user_question", id_prefix="question",
        )
        bindings.append({"question_id": member.confirmation_id, "request": ConfirmationRequest.from_candidate(member).to_dict(), "input": dict(question)})
    from dataclasses import replace
    params = dict(candidate.resolution_params, question_bindings=bindings)
    identity = json.dumps([[b["request"][key] for key in ("decision_key", "data_version", "spec_version")] for b in bindings], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return replace(candidate, resolution_params=params, decision_key=session_id + ":questions:" + hashlib.sha256(identity.encode("utf-8")).hexdigest())


def build_necessary_scope_candidate(loop, frame, proposal, *, turn_id):
    from data_agent.agent.publication.contracts import strict_loads, ContractError
    try:
        parsed=strict_loads(proposal) if isinstance(proposal,str) else proposal
    except ContractError as error:
        # Only proposal decoding belongs to this call-level correction path.
        # Binding, source, store and dispatch failures keep their own contracts.
        raise ContractError(error.code,str(error),path=['necessary_scope',*error.path],
                            fault_scope='call',recoverability='correct_proposal') from error
    if isinstance(parsed,dict) and parsed.get('schema')=='necessary_scope_amendment.v1':
        return build_scope_amendment_candidate(loop,frame,parsed,turn_id=turn_id)
    from data_agent.agent.request_requirements import NECESSARY_SCOPE_SPEC, load_confirmed_scope_requirements, necessary_scope_binding_version, necessary_scope_choices, propose_necessary_scope
    from data_agent.agent.local_analysis_permission import necessary_scope_binding
    from data_agent.agent.publication.contracts import ContractError, digest, encode
    from data_agent.agent.request_context import current_request_root
    from data_agent.session.history import load_canonical_history
    history=load_canonical_history(loop.session_id)
    effective=load_confirmed_scope_requirements(loop.context.analysis_state,history)
    root=current_request_root(loop.context.analysis_state,history.messages)
    current=next((r for r in effective if root is not None and r['id']==root['id']),None)
    approved=current.get('confirmed_necessary_scope') if current and frame.request_id==root['source_message_ref'] else None
    if approved:
        original=confirmation_service(loop).get(loop.session_id,approved['confirmation_id'])
        if confirmation_binding_is_current(original,context=loop.context,scope=loop.context.workspace_scope):
            # A restatement cannot reopen or redefine this same request's
            # durable choice, including a previously applied named change.
            return QuestionCandidate(**{f.name:getattr(original,f.name) for f in dataclass_fields(QuestionCandidate)})
    try:payload=propose_necessary_scope(loop,frame,proposal,effective=effective)
    except ContractError as error:
        path = list(error.path)
        if path[:1] != ['necessary_scope']:
            path.insert(0, 'necessary_scope')
        raise ContractError(error.code,str(error),path=path,
                            fault_scope='call',recoverability='correct_proposal') from error
    binding=necessary_scope_binding(loop.context,loop.context.workspace_scope,payload,history=history)
    if binding is None:
        raise ContractError('necessary_scope_binding','必要范围的原业务、来源版本或读取权限不可核。',
            fault_scope='call',recoverability='correct_proposal')
    identity=digest(encode(payload));version=necessary_scope_binding_version(binding)
    confirmation_id='scope_'+digest(encode([identity,version])).removeprefix('sha256:')[:24]
    from data_agent.agent.confirmation.models import ConfirmationStatus
    existing=confirmation_service(loop)._store(loop.session_id).load_records().get(confirmation_id)
    if (existing is not None and existing.source=='host_necessary_scope.v1'
            and existing.status in {ConfirmationStatus.PENDING,ConfirmationStatus.SUSPENDED}
            and existing.spec_version==NECESSARY_SCOPE_SPEC and existing.data_version==version
            and encode(existing.resolution_params.get('necessary_scope'))==encode(payload)
            and confirmation_binding_is_current(existing,context=loop.context,scope=loop.context.workspace_scope)):
        # This same original request/payload/source proof already has one
        # pending card. Retain its actual first producer identity, including
        # valid v2 originals, rather than treating a new tool-call ID as a new
        # request. The service still compares all immutable fields and budget.
        return QuestionCandidate(**{f.name:getattr(existing,f.name) for f in dataclass_fields(QuestionCandidate)})
    def description(choice):
        lines=['必要结果：']
        for result in choice['results']:
            business=result['scope']
            if result.get('replaces'):
                lines.append('替换旧必要范围：'+json.dumps(result['replaces']['scope'],ensure_ascii=False,sort_keys=True)
                             +' → 新必要范围：'+json.dumps(business,ensure_ascii=False,sort_keys=True))
            meaning=('当前来源全部记录的行数，不按时间筛选' if set(business)=={'datasets','quantity'}
                     and business['quantity']=='rows' else json.dumps(business,ensure_ascii=False,sort_keys=True))
            lines.append('• '+result['meaning']+'；口径：'+meaning+'；来源：'+', '.join(business.get('datasets',[]))
                         +'；原文：'+result['source']['original_text'])
        lines.append('明确限制：'+('；'.join(s['original_text'] for s in choice['explicit_limits']) or '提议未列出额外明确限制'))
        return '\n'.join(lines)
    choices=necessary_scope_choices(payload)
    lines=['请确认本次原请求的完整必要范围。确认范围不表示数据、计算或结论已经完成。',
           '原请求：'+payload['request_source']['original_text']]
    if 'choices' not in payload:lines.append(description(choices[0]))
    else:lines.append('请选择并确认完整必要范围；'+('多选项合起来构成完整范围；' if payload.get('multi_select') else '')+'各项必要结果及限制见选项。')
    options=tuple(ConfirmationOption(c['label'],c['value'],description(c)) for c in choices)+(
        ConfirmationOption('需要修订范围','revise_scope','当前提议不完整或不准确；保持未确认。'),)
    return QuestionCandidate(confirmation_id=confirmation_id,
        session_id=loop.session_id,turn_id=turn_id,decision_key=loop.session_id+':necessary_scope:'+identity,
        source='host_necessary_scope.v1',operation='confirm_original_scope',question='\n'.join(lines),
        decision_impact='只有确认此完整范围，才能据此判断提前问题是否涉及原请求的必要结果。',
        answer_mode=AnswerMode.MULTI_SELECT if payload.get('multi_select') else AnswerMode.SINGLE_SELECT,options=options,
        blocking_surfaces=('agent_turn',),skippable=True,resolution_action='record_confirmation_answer',
        resolution_params={'confirmation_type':'scope_confirmation','decision_kind':'goal_choice',
            'missing_value':'原请求完整必要结果与明确限制','affected_operations':['confirm_original_scope'],
            'necessary_scope':payload,'necessary_scope_binding':binding},
        data_version=version,spec_version=NECESSARY_SCOPE_SPEC)


def build_required_question_candidate(
    *,
    session_id: str,
    turn_id: str,
    message_version: int,
    request: Any,
    source: str,
    operation: str,
) -> QuestionCandidate:
    """Convert an automatic hard-question signal into a policy candidate."""

    return _build_question_candidate(
        session_id=session_id,
        turn_id=turn_id,
        message_version=message_version,
        request=request,
        source=source,
        operation=operation,
        id_prefix="auto",
    )






def _build_question_candidate(
    *,
    session_id: str,
    turn_id: str,
    message_version: int,
    request: Any,
    source: str,
    operation: str,
    id_prefix: str,
) -> QuestionCandidate:
    confirmation_type = str(_request_value(request, "confirmation_type", "") or "").strip()
    raw_state_updates = _state_updates(_request_value(request, "state_updates", ""))
    obsolete_request = {
        "operation": operation,
        "resolution_params": {
            "confirmation_type": confirmation_type,
            "state_updates": raw_state_updates,
        },
    }
    if is_obsolete_confirmation_record(obsolete_request):
        if confirmation_type in OBSOLETE_CONFIRMATION_TYPES:
            detail = f"type is not actionable: {confirmation_type}"
        else:
            detail = "request is not actionable"
        raise ConfirmationContractError(
            f"obsolete confirmation {detail}"
        )
    identity = _question_identity(
        session_id,
        turn_id,
        message_version,
        request,
        source=source,
        operation=operation,
    )
    options = _normalise_options(_request_value(request, "options", ()))
    answer_mode = _answer_mode(options, bool(_request_value(request, "multi_select", False)))
    resolution_params = _resolution_params_for(request)
    resolution_params = _with_decision_context(resolution_params, request, source=source)
    if source == "pending_confirmation" and _request_value(request, "pending_state_id", ""):
        resolution_params["pending_state_id"] = str(_request_value(request, "pending_state_id"))
    candidate = QuestionCandidate(
        confirmation_id=f"{id_prefix}_{identity[:24]}",
        session_id=session_id,
        turn_id=turn_id,
        decision_key=f"{session_id}:{operation}:{identity}",
        source=source,
        operation=operation,
        question=str(_request_value(request, "question", "") or "").strip(),
        decision_impact=(
            str(_request_value(request, "blocking_reason", "") or "").strip()
            or "The current agent turn cannot continue without this answer."
        ),
        answer_mode=answer_mode,
        options=options,
        blocking_surfaces=("agent_turn",),
        skippable=True,
        resolution_action=_resolution_action_for(request),
        resolution_params=resolution_params,
        # IC1/R02/R05: data_version carries the *relevant* data identity (or
        # empty = unversioned), never the message count - unrelated file
        # changes and continued conversation must not invalidate a decision.
        data_version=str(resolution_params.get("scope_data_version") or "").strip(),
        spec_version=str(_request_value(request, "related_spec_id", "") or "").strip(),
        safe_default=str(_request_value(request, "safe_default", "") or "").strip(),
    )
    return _owned_decision._apply_stable_decision_key(candidate)


_FALLBACK_OPERATIONS = ("agent_turn",)


def _with_decision_context(params: dict[str, Any], request: Any, *, source: str) -> dict[str, Any]:
    """Attach the IC1 decision context from the request payload.

    Internal deterministic gates already carry concrete gaps (question type,
    risk fields, affected routes); the context makes that explicit so the
    policy contract can verify it without trusting free-form question text.
    For internal sources the gate's blocked surfaces - at minimum the agent
    turn the suspension blocks - count as the affected operations. Direct
    model asks must name their affected operations explicitly.
    """
    decision_context = _request_value(request, "decision_context", {}) or {}
    if not isinstance(decision_context, dict):
        decision_context = {}
    payload = {
        **params,
        **decision_context,
        "risk_fields": _request_value(request, "risk_fields", ()),
        "affected_routes": _request_value(request, "affected_routes", ()),
        "affected_operations": decision_context.get("affected_operations")
        or _request_value(request, "affected_operations", ()),
        "missing_value": decision_context.get("missing_value")
        or _request_value(request, "missing_value", ""),
    }
    context = decision_context_from_payload(payload)
    if source == "native_input_fields":
        # Only this deterministic producer derives field risk from cleaning
        # receipts and route dependencies. Model-supplied risk_fields in a
        # direct ask must never certify its own blocking impact.
        risk_fields = _text_items(_request_value(request, "risk_fields", ()))
        affected_routes = _text_items(_request_value(request, "affected_routes", ()))
        if risk_fields and affected_routes:
            params["host_risk_fields"] = risk_fields
            params["host_affected_routes"] = affected_routes
    if not context["affected_operations"]:
        blocked = _request_value(request, "blocked_surfaces", ())
        surfaces = [str(item).strip() for item in (blocked or ()) if str(item).strip()]
        if surfaces:
            context["affected_operations"] = surfaces
        else:
            # 当前确认暂停当前轮。保留原 Q12 的具名默认操作范围。
            context["affected_operations"] = list(_FALLBACK_OPERATIONS)
    for key in ("decision_kind", "missing_value", "affected_operations", "business_scope"):
        if context.get(key):
            params.setdefault(key, context[key])
    return params


def _text_items(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]




def confirmation_record_to_suspended_event(record: ConfirmationRecord) -> dict[str, Any]:
    params = dict(record.resolution_params)
    return {
        "type": "suspended",
        "confirmation_id": record.confirmation_id,
        "suspension_id": record.confirmation_id,
        "version": record.version,
        "question": record.question,
        "options": [option.to_dict() for option in record.options],
        "context": str(params.get("context") or ""),
        "multi_select": record.answer_mode == AnswerMode.MULTI_SELECT,
        "allow_free_text": _allows_free_text(record),
        "confirmation_type": str(params.get("confirmation_type") or ""),
        "blocking_reason": record.decision_impact,
        "related_task_id": int(params.get("related_task_id") or 0),
        "related_spec_id": str(params.get("related_spec_id") or ""),
    }


def _allows_free_text(record: ConfirmationRecord) -> bool:
    """Whether the UI may offer a free-text answer for this confirmation.

    True for FREE_TEXT questions and for SINGLE_SELECT / MULTI_SELECT questions
    whose answer is only recorded (e.g. ask_user_question). False for
    state-driving selects (set_analysis_stage), whose
    action needs specific option values. Kept consistent with
    models.normalize_confirmation_answer via record_only_accepts_free_text. Object-binding
    protocol records require the actual offered mapping option.
    """
    if record.answer_mode == AnswerMode.FREE_TEXT:
        return True
    if record_only_accepts_free_text(record):
        return record.answer_mode in (AnswerMode.SINGLE_SELECT, AnswerMode.MULTI_SELECT)
    return False


def confirmation_record_to_session_payload(record: ConfirmationRecord) -> dict[str, Any]:
    payload = confirmation_record_to_suspended_event(record)
    payload["status"] = record.status.value
    payload["skippable"] = bool(record.skippable)
    return payload




def original_confirmation_request(state, messages, record):
    """Find the exact active original that owns this durable continuation."""
    from data_agent.agent.request_context import canonical_request_message, current_request_root

    prepared = record.continuation_context
    request_id = prepared.get('request_id')
    if not request_id or record.session_id != state.session_id:
        return None
    original = canonical_request_message(state.session_id, messages, request_id)
    root = current_request_root(state, [original])
    if (root is None or root['id'] not in prepared.get('requirement_ids', ())
            or record.confirmation_id not in (_owned_request_requirements.confirmation_ids_for_request(
                state, [original], {record.confirmation_id: record}) or set())):
        return None
    return request_id


def historical_confirmation_payloads(state, messages, records, *, active_id, context=None, project_name=None):
    """Read still-current original cards without selecting a request or opening a run."""
    from data_agent.agent.context import AgentContext, use_agent_context
    from data_agent.agent.request_context import bind_confirmation_request, current_request_root
    from data_agent.session.workspace import Workspace

    current = current_request_root(state, messages)
    current_id = current['source_message_ref'] if current else None
    cold = context is None
    restored = set()
    payloads = []
    for record in records.values():
        if (record.confirmation_id == active_id or record.status != ConfirmationStatus.SUSPENDED
                or is_obsolete_confirmation_record(record)):
            continue
        try:
            request_id = original_confirmation_request(state, messages, record)
            if request_id is None or request_id == current_id:
                continue
            if context is None:
                context = AgentContext(state.session_id, project_name=project_name,
                                       workspace=Workspace(), analysis_state=state)
            with use_agent_context(context), bind_confirmation_request(state.session_id, request_id):
                scope = context.refresh_workspace_scope()
                if cold:
                    params = record.resolution_params
                    # Restore only the owned objects named by the original card.
                    names = set()
                    for binding, field in (
                            ('host_binding', 'objects'), ('necessary_scope_binding', 'objects'),
                            ('scope_amendment_binding', 'objects'), ('business_task_binding', 'sources'),
                            ('upload_object_binding', 'targets')):
                        names.update(params.get(binding, {}).get(field, {}))
                    if dataset := params.get('measurement_mapping', {}).get('dataset'):
                        names.add(dataset)
                    # Ticket validation also checks the snapshot of the newly
                    # loaded attachment, which is separate from the old targets.
                    uploads = params.get('upload_object_binding', {}).get('uploads', {})
                    names.update(ticket['loaded_dataset'] for ticket in uploads.values())
                    for name in sorted(names - restored):
                        context.workspace._restore_persisted_snapshot(name)
                    restored.update(names)
                if not confirmation_binding_is_current(record, context=context, scope=scope,
                        request_id=record.continuation_context.get('turn_id'), explicit_resume=True):
                    continue
            payloads.append({**confirmation_record_to_session_payload(record), 'request_id': request_id})
        except (ValueError, OSError, KeyError, TypeError, PermissionError):
            continue
    return payloads


def confirmation_session_state(service: Any, session_id: str, *, eligible_ids=None, records=None) -> dict[str, Any]:
    from data_agent.agent.confirmation.models import ConfirmationStatus

    if records is None:
        records = service._store(session_id).load_records()
    active = None
    queued = 0
    failed = 0
    for record in records.values():
        if eligible_ids is not None and record.confirmation_id not in eligible_ids:
            continue
        if is_obsolete_confirmation_record(record):
            continue
        if record.status == ConfirmationStatus.SUSPENDED and active is None:
            active = confirmation_record_to_session_payload(record)
        elif record.status == ConfirmationStatus.PENDING:
            queued += 1
        elif record.status == ConfirmationStatus.FAILED:
            failed += 1
            if active is None:
                active = confirmation_record_to_session_payload(record)
    return {
        "active_confirmation": active,
        "queued_confirmation_count": queued,
        "failed_confirmation_count": failed,
    }


def confirmation_record_to_loop_result(
    record: ConfirmationRecord,
    snapshot: dict[str, Any],
) -> Any:
    from data_agent.agent.confirmation.models import SuspendedForConfirmation

    event = confirmation_record_to_suspended_event(record)
    return SuspendedForConfirmation(
        suspension_id=record.confirmation_id,
        confirmation_id=record.confirmation_id,
        version=record.version,
        question=record.question,
        options=event["options"],
        context=event["context"],
        snapshot=snapshot,
        state_updates=json.dumps(
            dict(record.resolution_params.get("state_updates") or {}),
            ensure_ascii=False,
        ),
        multi_select=event["multi_select"],
        allow_free_text=event["allow_free_text"],
        confirmation_type=event["confirmation_type"],
        blocking_reason=event["blocking_reason"],
        related_task_id=event["related_task_id"],
        related_spec_id=event["related_spec_id"],
    )


def build_action_registry() -> ResolutionActionRegistry:
    registry = ResolutionActionRegistry()
    registry.register("record_confirmation_answer", _record_confirmation_answer)
    registry.register(
        "set_analysis_stage",
        _apply_state_update_action,
        validator=_validate_stage_action,
    )
    return registry


def _answer_mode(
    options: tuple[ConfirmationOption, ...],
    multi_select: bool,
) -> AnswerMode:
    if not options:
        return AnswerMode.FREE_TEXT
    if multi_select:
        return AnswerMode.MULTI_SELECT
    return AnswerMode.SINGLE_SELECT


def _record_confirmation_answer(
    context: ResolutionContext,
    answer: Any,
) -> dict[str, Any]:
    return {
        "confirmation_id": context.confirmation_id,
        "question": str(context.parameters.get("question") or ""),
        "answer": answer,
    }


def _apply_state_update_action(
    context: ResolutionContext,
    answer: Any,
) -> dict[str, Any]:
    updates = context.parameters.get("state_updates")
    if not isinstance(updates, dict):
        updates = {}
    from data_agent.agent.analysis_state import load_analysis_state

    state = load_analysis_state(context.session_id)
    if context.parameters.get("question_bindings"):
        resolved = {item["question_id"]: item for item in json.loads(answer)}
        if any(resolved[b["question_id"]]["status"] != "resolved"
               for b in context.parameters["question_bindings"] if b["disposition"] == "confirmation"):
            return {"confirmation_id": context.confirmation_id, "applied": [], "answer": answer}
    state.apply_state_updates(updates, answer=answer)
    state.save()
    return {
        "confirmation_id": context.confirmation_id,
        "applied": sorted(updates),
        "answer": answer,
    }


def _validate_stage_action(context: ResolutionContext, answer: Any) -> bool:
    updates = context.parameters.get("state_updates")
    if not isinstance(updates, dict) or not updates:
        return False
    allowed_keys = {"stage", "data_state"}
    if any(key not in allowed_keys for key in updates):
        return False
    from data_agent.agent.analysis_state import DATA_STATES, STAGES

    stage = updates.get("stage")
    data_state = updates.get("data_state")
    if stage is not None and stage not in STAGES:
        return False
    if data_state is not None and data_state not in DATA_STATES:
        return False
    return True


def _question_identity(
    session_id: str,
    turn_id: str,
    message_version: int,
    request: Any,
    *,
    source: str,
    operation: str,
) -> str:
    payload = {
        "session_id": session_id,
        "turn_id": turn_id,
        "message_version": int(message_version),
        "source": str(source or "").strip(),
        "operation": str(operation or "").strip(),
        "question": str(_request_value(request, "question", "") or "").strip(),
        "options": [option.to_dict() for option in _normalise_options(_request_value(request, "options", ()))],
        "multi_select": bool(_request_value(request, "multi_select", False)),
        "confirmation_type": str(_request_value(request, "confirmation_type", "") or "").strip(),
        "related_task_id": int(_request_value(request, "related_task_id", 0) or 0),
        "related_spec_id": str(_request_value(request, "related_spec_id", "") or "").strip(),
        "state_update_shape": _state_update_shape(_request_value(request, "state_updates", "")),
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _normalise_options(raw_options: Any) -> tuple[ConfirmationOption, ...]:
    if isinstance(raw_options, str):
        raw_options = json.loads(raw_options) if raw_options.strip().startswith("[") else []
    options: list[ConfirmationOption] = []
    for index, raw in enumerate(raw_options or (), start=1):
        if isinstance(raw, dict):
            label = str(raw.get("label") or raw.get("value") or "").strip()
            value = str(raw.get("value") or raw.get("label") or "").strip()
            description = str(raw.get("description") or "").strip()
        else:
            label = str(raw or "").strip()
            value = label
            description = ""
        if not label:
            label = f"Option {index}"
        if not value:
            value = label
        options.append(ConfirmationOption(label=label, value=value, description=description))
    return tuple(options)


def _resolution_action_for(request: Any) -> str:
    updates = _state_updates(_request_value(request, "state_updates", ""))
    if set(updates).issubset({"stage", "data_state"}) and updates:
        return "set_analysis_stage"
    return "record_confirmation_answer"


def _resolution_params_for(request: Any) -> dict[str, Any]:
    params = {
        "confirmation_type": str(_request_value(request, "confirmation_type", "") or "").strip(),
        "blocking_reason": str(_request_value(request, "blocking_reason", "") or "").strip(),
        "context": str(_request_value(request, "context") or ""),
        "related_task_id": int(_request_value(request, "related_task_id", 0) or 0),
        "related_spec_id": str(_request_value(request, "related_spec_id", "") or "").strip(),
        "question": str(_request_value(request, "question", "") or "").strip(),
        "state_updates": _safe_state_updates(_request_value(request, "state_updates", "")),
    }
    reference = _request_value(request, "reuse_decision_id", "")
    if isinstance(reference, str) and reference.strip():
        params["reuse_decision_id"] = reference.strip()
    # IC1 决策上下文与版本绑定字段从请求透传（宿主生产者显式提供时优先）。
    decision_context = _request_value(request, "decision_context", {}) or {}
    if not isinstance(decision_context, dict):
        decision_context = {}
    for key in (
        "decision_kind",
        "missing_value",
        "affected_operations",
        "business_scope",
        "default_origin",
        "scope_data_version",
    ):
        value = _request_value(request, key, None)
        if value in (None, "", [], ()) and isinstance(decision_context, dict):
            value = decision_context.get(key)
        if value not in (None, "", [], ()):
            params[key] = value
    return params


def _request_value(request: Any, key: str, default: Any = None) -> Any:
    if isinstance(request, dict):
        return request.get(key, default)
    return getattr(request, key, default)


def _safe_state_updates(value: Any) -> dict[str, Any]:
    updates = _state_updates(value)
    allowed: dict[str, Any] = {}
    for key in ("stage", "data_state"):
        if isinstance(updates.get(key), str):
            allowed[key] = updates[key]
    return allowed


def _state_update_shape(value: Any) -> list[str]:
    return sorted(_safe_state_updates(value))


def _state_updates(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        if isinstance(parsed, dict):
            return parsed
    return {}






def host_curve_sensitivity_without_window(context=None, scope=None):
    """Prove the current bound native deliveries, not a model dependency label."""
    from data_agent.agent.context import get_current_context
    from data_agent.tools.registry import registry
    from data_agent.agent.analysis_plan_contracts import MINIMAL_PRODUCT_CONTRACTS
    from pandas.api.types import is_numeric_dtype
    context=context or get_current_context()
    if context is None:return False
    scope=scope or context.workspace_scope
    binding=_owned_request_requirements._host_confirmation_binding(context,scope)
    if binding is None:return False
    if (registry.capability_for("curve_fitting") or {}).get("output_contract")!=MINIMAL_PRODUCT_CONTRACTS["curve_fitting"]:return False
    ids={r["id"] for r in binding["requirements"]}
    required=[r for r in context.analysis_state.answer_requirements if r.get("id") in ids]
    if not required:return False
    allowed={"zero_values","curve_weight_col","curve_mature_through_col","curve_compare_weights","curve_output","curve_value_scale"}
    try:
        for req in required:
            if req.get("semantic_kind")!="result":return False
            declarations=req.get("necessary_deliveries") or [{"scope":req.get("business_scope",{})}]
            for declaration in declarations:
                business=declaration.get("scope",{});params=business.get("parameters",{})
                if (params.get("curve_compare_weights") is not True
                        or params.get("curve_output") not in {"sensitivity","max_absolute_difference"}
                        or set(params)-allowed or not params.get("curve_weight_col")
                        or not business.get("datasets") or not business.get("metrics")):return False
                for name in business["datasets"]:
                    if name not in binding["objects"]:return False
                    frame=context.workspace.get(name)
                    columns=set(business["metrics"])|{params["curve_weight_col"]}
                    if params.get("curve_mature_through_col"):columns.add(params["curve_mature_through_col"])
                    if frame is None or any(list(frame.columns).count(c)!=1 or not is_numeric_dtype(frame[c]) for c in columns):return False
        return True
    except (ValueError,KeyError,TypeError,PermissionError,AttributeError):return False


def bind_confirmation_candidate(candidate, *, context, scope, request_id):
    errors = {
        'host_upload_object_binding.v1': 'Original upload object binding changed before confirmation.',
        'host_necessary_scope_amendment.v1': 'Original named scope amendment changed before confirmation.',
        'host_necessary_scope.v1': 'Original necessary scope changed before confirmation.',
        'native_business': 'Business task selection changed before confirmation.',
        'rewrite_answer_choice.v1': 'Original rewrite choices changed before confirmation.',
    }
    if candidate.source in errors:
        if not confirmation_binding_is_current(candidate, context=context, scope=scope, request_id=request_id):
            raise ConfirmationContractError(errors[candidate.source])
        return candidate
    from dataclasses import replace
    if candidate.source == "host_measurement_mapping.v1":
        return candidate  # This producer already validates exact source/version/permission.
    binding = _owned_request_requirements._host_confirmation_binding(context, scope)
    params = dict(candidate.resolution_params)
    related_task = params.get("related_task_id")
    related_spec = params.get("related_spec_id")
    actual_spec = (getattr(context.analysis_state, "analysis_plan", None) or {}).get("id")
    if (candidate.session_id != context.session_id
            or (related_task and int(related_task) != scope.task_id)
            or (related_spec and related_spec != actual_spec)):
        binding = None
    if binding is None:
        binding = {"status": "request_only", "session_id": context.session_id,
                   "request_id": request_id}
    version = _confirmation_binding_version(binding)
    params["host_binding"] = binding
    params.pop("host_nonblocking_reason", None)
    from data_agent.agent.confirmation.decision import decision_context_from_candidate
    time_window = (candidate.resolution_action == 'record_confirmation_answer'
        and not params.get('question_bindings')
        and decision_context_from_candidate(candidate)['decision_kind'] == 'time_window')
    if time_window:
        if binding['status'] == 'host_bound':
            # Decision 94 uses the original bound requirements and declared deliveries.
            ids = {r['id'] for r in binding['requirements']}
            required = [r for r in context.analysis_state.answer_requirements if r.get('id') in ids]
            if candidate.source == 'ask_user_question' and _full_table_count_requirements(required):
                params['host_nonblocking_reason'] = (
                    '当前原需求与交付只计算已核定数据的全表记录数，不依赖时间窗口；'
                    '请继续原任务，不据模型自报依赖暂停。')
            if host_curve_sensitivity_without_window(context, scope):
                params['host_nonblocking_reason'] = '当前已核原需求的全部原生曲线敏感性交付不依赖日期窗口；保留真实混合时段缺口。'
        if candidate.source == 'ask_user_question' and scope is not None and scope.phase != 'error':
            from data_agent.agent.request_requirements import load_confirmed_scope_requirements
            from data_agent.agent.request_context import current_request_root
            from data_agent.session.history import load_canonical_history

            state = context.analysis_state
            if state is not None and any(r.get('request_root') for r in state.answer_requirements):
                history = load_canonical_history(context.session_id)
                root = current_request_root(state, history.messages)
                if root is not None:
                    confirmed = next(r for r in load_confirmed_scope_requirements(state, history) if r['id'] == root['id'])
                    if (confirmed.get('confirmed_necessary_scope') and _full_table_count_requirements([confirmed], confirmed=True)
                            and (scope.phase == 'legacy' or confirmed['source_data_identities'].keys() <= scope.allowed_datasets)
                            and all(context.workspace._receipt_identity_matches(n, i)
                                    for n, i in confirmed['source_data_identities'].items())):
                        params['host_nonblocking_reason'] = '用户已确认的完整必要范围仅为当前来源全表记录数，不依赖时间窗口；继续原请求。'
    if params.get("question_bindings"):
        members = []
        for original in params["question_bindings"]:
            request = ConfirmationRequest.from_dict(original["request"])
            member = QuestionCandidate(**{field.name:getattr(request,field.name) for field in dataclass_fields(QuestionCandidate)})
            bound = bind_confirmation_candidate(member, context=context, scope=scope, request_id=request_id)
            members.append(dict(original, question_id=bound.confirmation_id,
                request=ConfirmationRequest.from_candidate(bound).to_dict()))
        params["question_bindings"] = members
        group = [[b["request"][key] for key in ("decision_key", "data_version", "spec_version")] for b in members]
        candidate = replace(candidate, decision_key=context.session_id+":questions:"+hashlib.sha256(
            json.dumps(group,ensure_ascii=False,sort_keys=True,separators=(",", ":")).encode()).hexdigest())
    confirmation_id = candidate.confirmation_id.rsplit("_",1)[0]+"_"+hashlib.sha256(
        json.dumps([candidate.confirmation_id,version],separators=(",", ":")).encode()).hexdigest()[:24]
    return replace(candidate, confirmation_id=confirmation_id, data_version=version, resolution_params=params)


def bind_referenced_decision(candidate, *, service, context, scope, request_id):
    """Resolve an explicit ID to its original business decision, never to new prose."""
    from dataclasses import replace
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.agent.confirmation.decision import decision_context_from_candidate, resolved_question_records
    params = dict(candidate.resolution_params)
    params.pop("host_reuse_decision_id", None)
    if params.get("question_bindings"):
        members = []
        for original in params["question_bindings"]:
            request = ConfirmationRequest.from_dict(original["request"])
            member = QuestionCandidate(**{field.name: getattr(request, field.name) for field in dataclass_fields(QuestionCandidate)})
            bound = bind_referenced_decision(member, service=service, context=context, scope=scope, request_id=request_id)
            members.append(dict(original, request=ConfirmationRequest.from_candidate(bound).to_dict()))
        return replace(candidate, resolution_params=dict(params, question_bindings=members))
    reference = params.get("reuse_decision_id")
    if not reference:
        return replace(candidate, resolution_params=params)
    matches = [item for record in service._store(context.session_id).load_records().values()
               for item in resolved_question_records(record)
               if (item.resolution_params.get("_question_id") or item.confirmation_id) == reference]
    if len(matches) != 1:
        return replace(candidate, resolution_params=params)
    original = matches[0]
    if (original.status != ConfirmationStatus.RESOLVED or original.session_id != candidate.session_id
            or original.resolution_params.get("host_binding", {}).get("status") != "host_bound"
            or params.get("host_binding", {}).get("status") != "host_bound"
            or original.data_version != candidate.data_version or original.spec_version != candidate.spec_version
            or not confirmation_binding_is_current(original, context=context, scope=scope, request_id=request_id)
            or original.resolution_action != "record_confirmation_answer" or candidate.resolution_action != original.resolution_action
            or original.answer_mode != candidate.answer_mode
            or sorted(o.value for o in original.options) != sorted(o.value for o in candidate.options)
            or decision_context_from_candidate(original)["decision_kind"] != decision_context_from_candidate(candidate)["decision_kind"]):
        return replace(candidate, resolution_params=params)
    for key in ("decision_kind", "missing_value", "affected_operations", "business_scope", "confirmation_type", "question"):
        if key in original.resolution_params:
            params[key] = original.resolution_params[key]
        else:
            params.pop(key, None)
    params["host_reuse_decision_id"] = reference
    return replace(candidate, decision_key=original.decision_key, question=original.question,
                   options=original.options, resolution_params=params)


def _confirmation_binding_version(binding):
    # Original requirement bytes, objects, and versions define applicability.
    # A task cursor or an unrelated visible object does not add authority.
    identity = ({key:binding[key] for key in
                ("session_id", "project_name", "objects", "requirements", "requirement_sources")}
                if binding["status"] == "host_bound" else binding)
    return "sha256:" + hashlib.sha256(json.dumps(identity, ensure_ascii=False,
                       sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _can_record_suspended_scope(record, context, request_id, payload, frozen):
    """Recheck the original typed question and owned snapshot for a record-only resume."""
    from types import SimpleNamespace
    from data_agent.agent.execution_authorization import require_tool_permission
    from data_agent.agent.publication.contracts import strict_loads
    from data_agent.agent.request_context import current_request_root
    from data_agent.session.history import load_canonical_history, request_message_owners
    from data_agent.session.public_messages import _expanded_public_history

    prepared = record.continuation_context
    original_id = payload['request_source']['source_message_ref']
    if (record.resolution_action != 'record_confirmation_answer'
            or request_id != prepared.get('turn_id') or original_id != prepared.get('request_id')
            or frozen.get('session_id') != context.session_id
            or frozen.get('project_name') != (context.project_name or '')):
        return False
    history = load_canonical_history(context.session_id)
    root = current_request_root(context.analysis_state, history.messages)
    if (root is None or root['source_message_ref'] != original_id
            or root['id'] not in prepared.get('requirement_ids', ())
            or root.get('execution_authorization', {}).get('status') not in {None, 'decided'}):
        return False
    expanded = _expanded_public_history(history.messages, context.session_id, strict=True)
    calls = [call['function'] for owner, message in request_message_owners(expanded)
             if owner == original_id and message.get('role') == 'assistant'
             for call in message.get('tool_calls', []) if call.get('id') == record.turn_id]
    if len(calls) != 1 or calls[0].get('name') != 'ask_user_question':
        return False
    arguments = strict_loads(calls[0]['arguments'])
    if not isinstance(arguments, dict) or not arguments.get('necessary_scope'):
        return False
    require_tool_permission(SimpleNamespace(session_id=context.session_id, context=context),
                            'ask_user_question', arguments)
    return all(context.workspace._publication_persisted_identity_matches(name, identity)
               for name, identity in frozen['objects'].items())


def confirmation_binding_is_current(record, *, context, scope, request_id=None, explicit_resume=False):
    if record.source == 'rewrite_answer_choice.v1':
        from data_agent.agent.publication.answer_source import rewrite_choice_is_current
        return rewrite_choice_is_current(context, record)
    if record.source=='host_necessary_scope_amendment.v1':
        return scope_amendment_is_current(record,context=context,scope=scope)
    if record.source == 'host_upload_object_binding.v1':
        from data_agent.session.uploads import validate_upload_object_binding_candidate
        return validate_upload_object_binding_candidate(context, record)
    if record.source=='host_necessary_scope.v1':
        from data_agent.agent.request_requirements import NECESSARY_SCOPE_SPEC, load_confirmed_scope_requirements, necessary_scope_binding_version, necessary_scope_choices, resolve_necessary_replacement, selected_necessary_scope_choices
        from data_agent.agent.local_analysis_permission import necessary_scope_binding
        from data_agent.agent.publication.contracts import encode
        from data_agent.agent.confirmation.models import ConfirmationStatus
        from data_agent.agent.confirmation.store import ConfirmationStore
        from data_agent.config import get_config
        from data_agent.session.history import load_canonical_history
        try:
            loaded=ConfirmationStore(get_config().sessions_resolved,context.session_id).read_only()
            if loaded.integrity_status!='ok':return False
            durable=loaded.records.get(record.confirmation_id)
            if durable is not None:
                for key in ('session_id','source','operation','resolution_action','data_version','spec_version','answer_mode','options'):
                    if getattr(record,key)!=getattr(durable,key):return False
                if isinstance(record,ConfirmationRecord) and any(getattr(record,key)!=getattr(durable,key)
                        for key in ('status','version','response_id','response')):
                    return False
                if (encode(record.resolution_params['necessary_scope'])!=encode(durable.resolution_params['necessary_scope'])
                        or necessary_scope_binding_version(record.resolution_params['necessary_scope_binding'])!=durable.data_version):
                    return False
                record=durable
            elif isinstance(record,ConfirmationRecord):
                return False
            status=getattr(record,'status',None)
            if status in {ConfirmationStatus.SKIPPED,ConfirmationStatus.CANCELLED,ConfirmationStatus.EXPIRED,ConfirmationStatus.FAILED}:
                return False
            payload=record.resolution_params['necessary_scope']
            frozen=record.resolution_params['necessary_scope_binding']
            choices=necessary_scope_choices(payload)
            if status==ConfirmationStatus.RESOLVED:
                choices=selected_necessary_scope_choices(payload,record)
                if not choices:return False
            names={n for c in choices for r in c['results'] for n in r['scope'].get('datasets',[])}
            relevant_frozen={**frozen,'objects':{n:i for n,i in frozen['objects'].items() if n in names}}
            authority=frozen.get('metadata_authority')
            if authority is not None:
                from data_agent.agent.request_requirements import _validate_metadata_scope_authority
                _validate_metadata_scope_authority(authority,payload,frozen['objects'])
                authority={**authority,'source_receipts':{n:v for n,v in authority['source_receipts'].items() if n in names}}
                relevant_frozen['metadata_authority']=authority
            record_only_resume = (explicit_resume and durable is not None
                and status == ConfirmationStatus.SUSPENDED and authority is None
                and scope is not None and scope.phase == 'synthesis'
                and not names.issubset(scope.allowed_datasets)
                and _can_record_suspended_scope(record, context, request_id, payload, relevant_frozen))
            history=load_canonical_history(context.session_id)
            binding=necessary_scope_binding(context,scope,payload,history=history,choices=choices,
                metadata_authority=authority,allow_metadata=authority is not None,
                record_only_resume=record_only_resume)
            if (record.session_id!=context.session_id or record.spec_version!=NECESSARY_SCOPE_SPEC
                    or binding is None or necessary_scope_binding_version(binding)!=necessary_scope_binding_version(relevant_frozen)
                    or necessary_scope_binding_version(frozen)!=record.data_version
                    or binding['business_changes'][:len(frozen['business_changes'])]!=frozen['business_changes']):
                return False
            replacements=[r['replaces'] for c in choices
                          for r in c['results'] if r.get('replaces')]
            if replacements:
                # The original before must still be the live named target.
                # Exclude this record so an idempotent read can validate the
                # very transition it already applied, rather than a new grant.
                effective=load_confirmed_scope_requirements(context.analysis_state,history,
                    exclude_confirmation_id=record.confirmation_id,confirmation_records=loaded)
                for before in replacements:
                    actual=resolve_necessary_replacement(effective,payload['business_requirement_id'],
                        {'confirmation_id':before['current_confirmation_id'],'scope':before['scope']})
                    if encode(actual)!=encode(before):return False
            return True
        except (OSError,ValueError,KeyError,TypeError,PermissionError):return False
    if record.source == 'host_measurement_mapping.v1':
        from data_agent.session.history import load_canonical_history
        mapping = record.resolution_params.get('measurement_mapping', {})
        dataset = mapping.get('dataset')
        if (record.session_id != context.session_id or scope is None or scope.phase == 'error'
                or (scope.phase != 'legacy' and dataset not in scope.allowed_datasets)):
            return False
        try:
            current = context.workspace._publication_measurement_candidate(
                session_id=context.session_id, turn_id=record.turn_id,
                canonical_history=load_canonical_history(context.session_id), **mapping)
            return (current is not None and current.data_version == record.data_version
                    and current.spec_version == record.spec_version)
        except (OSError, ValueError, KeyError, TypeError, PermissionError):
            return False
    if record.source=='native_business':
        from data_agent.agent.publication.answer_source import business_task_binding
        binding=record.resolution_params.get('business_task_binding',{})
        return binding==business_task_binding(context,unfinished=binding.get('unfinished',False),data=binding.get('data'))
    binding = record.resolution_params.get("host_binding")
    if binding and binding.get("status") == "request_only":
        # A low-level checkpoint without a new external request keeps its
        # occurrence. Production turns supply their original request identity.
        if request_id is None:
            return True
        return (binding.get("session_id") == context.session_id
                and binding.get("request_id") == request_id
                and _confirmation_binding_version(binding) == record.data_version)
    if not binding or binding.get("status") != "host_bound":
        return True  # Existing explicitly versioned producers retain their own checks.
    current = _owned_request_requirements._host_confirmation_binding(context, scope,
        requirement_ids=[r["id"] for r in binding["requirements"]])
    return current is not None and _confirmation_binding_version(current) == record.data_version


def _full_table_count_requirements(required, *, confirmed=False):
    if confirmed and len(required)==1 and required[0].get('confirmed_necessary_scope'):
        results=required[0]['confirmed_necessary_scope']['results']
        return bool(results) and all(set(r['scope'])=={'datasets','quantity'} and r['scope']['quantity']=='rows'
            for r in results)
    return bool(required) and all(
        r.get("semantic_kind") == "result"
        and set(r.get("business_scope", {})) == {"datasets", "quantity"}
        and r["business_scope"]["quantity"] == "rows" and r.get("necessary_deliveries")
        and all(d.get("kind") == "measurement" and d.get("scope") == r["business_scope"]
                for d in r["necessary_deliveries"]) for r in required)


def build_scope_amendment_candidate(loop,frame,proposal,*,turn_id):
    """One visible present choice for a named delta to an unclosed original."""
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.agent.request_requirements import AMENDMENT_SCHEMA, AMENDMENT_SOURCE, propose_scope_amendment, scope_amendment_binding, necessary_scope_binding_version, verify_scope_amendment_targets, load_confirmed_scope_requirements
    from data_agent.agent.publication.contracts import ContractError,digest,encode
    from data_agent.session.history import load_canonical_history
    history=load_canonical_history(loop.session_id)
    payload=propose_scope_amendment(loop,frame,proposal,history=history,validate_target=False)
    binding=scope_amendment_binding(loop.context,loop.context.workspace_scope,payload,history=history)
    if binding is None:
        raise ContractError('scope_amendment_binding','具名变更的当前业务、真实来源或读取权限不可核。',
            fault_scope='call',recoverability='correct_proposal')
    identity=digest(encode(payload));version=necessary_scope_binding_version(binding)
    confirmation_id='amend_'+digest(encode([identity,version])).removeprefix('sha256:')[:24]
    loaded=confirmation_service(loop)._store(loop.session_id).read_only()
    if loaded.integrity_status!='ok':raise ContractError('scope_amendment_store','原确认记录完整性不可核。')
    existing=loaded.records.get(confirmation_id)
    if (existing is not None and existing.source==AMENDMENT_SOURCE
            and existing.spec_version==AMENDMENT_SCHEMA and existing.data_version==version
            and encode(existing.resolution_params.get('necessary_scope_amendment'))==encode(payload)
            and scope_amendment_is_current(existing,context=loop.context,scope=loop.context.workspace_scope)):
        return QuestionCandidate(**{f.name:getattr(existing,f.name) for f in dataclass_fields(QuestionCandidate)})
    effective=load_confirmed_scope_requirements(loop.context.analysis_state,history,confirmation_records=loaded)
    verify_scope_amendment_targets(effective,payload)
    if any(r.source==AMENDMENT_SOURCE and r.resolution_params.get('necessary_scope_amendment',{}).get('requirement_id')==payload['requirement_id']
           and r.status==ConfirmationStatus.RESOLVED for r in loaded.records.values()):
        raise ContractError('scope_amendment_conflict','本原请求已有真实具名选择，不再重开或改写。')
    lines=['本次只确认具名范围变更；旧原请求历史上没有因此成为完整已确认范围。',
        '确认范围不表示计算、权限或任务已完成；未选原义务与历史答案保持。',
        '当前原请求：'+payload['request_source']['original_text']]
    for row in payload['amendments']:
        lines.extend(['旧原问原文：'+row['original']['original_text'],
            '旧项（本次提议定位，非历史完整确认）：'+encode(row['before']),
            '本次改为：'+encode(row['after'])])
    root=next(r for r in loop.context.analysis_state.answer_requirements if r['id']==payload['requirement_id'])
    if root.get('business_withdrawal'):
        lines.append('本次另已按原事务登记的撤回：'+encode(root['business_withdrawal']['scope']))
    return QuestionCandidate(confirmation_id=confirmation_id,session_id=loop.session_id,turn_id=turn_id,
        decision_key=loop.session_id+':scope_amendment:'+identity,source=AMENDMENT_SOURCE,
        operation='confirm_named_scope_amendment',question='\n'.join(lines),
        decision_impact='只变更具名旧项，不确认整个旧原问，不撤回其他义务。',answer_mode=AnswerMode.SINGLE_SELECT,
        options=(ConfirmationOption('确认此次具名变更','confirm_amendment'),ConfirmationOption('需要修订','revise_scope')),
        blocking_surfaces=('agent_turn',),skippable=True,resolution_action='record_confirmation_answer',
        resolution_params={'confirmation_type':'scope_confirmation','decision_kind':'goal_choice',
            'missing_value':'具名旧项的本次范围变更','affected_operations':['confirm_named_scope_amendment'],
            'necessary_scope_amendment':payload,'scope_amendment_binding':binding},data_version=version,spec_version=AMENDMENT_SCHEMA)


def scope_amendment_is_current(record,*,context,scope):
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.agent.request_requirements import AMENDMENT_SCHEMA, AMENDMENT_SOURCE, load_confirmed_scope_requirements, scope_amendment_binding, necessary_scope_binding_version, verify_scope_amendment_targets
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.config import get_config
    from data_agent.session.history import load_canonical_history
    try:
        if record.source!=AMENDMENT_SOURCE or record.spec_version!=AMENDMENT_SCHEMA:return False
        loaded=ConfirmationStore(get_config().sessions_resolved,context.session_id).read_only()
        if loaded.integrity_status!='ok':return False
        durable=loaded.records.get(record.confirmation_id)
        if durable is not None:
            for key in ('session_id','source','operation','resolution_action','data_version','spec_version','answer_mode','options'):
                if getattr(record,key)!=getattr(durable,key):return False
            if (encode(dict(record.resolution_params))!=encode(dict(durable.resolution_params))
                    or isinstance(record,ConfirmationRecord) and any(getattr(record,k)!=getattr(durable,k)
                        for k in ('status','version','response_id','response'))):return False
            record=durable
        elif isinstance(record,ConfirmationRecord):return False
        status=getattr(record,'status',None)
        if status in {ConfirmationStatus.SKIPPED,ConfirmationStatus.CANCELLED,ConfirmationStatus.EXPIRED,ConfirmationStatus.FAILED}:return False
        payload=record.resolution_params['necessary_scope_amendment'];frozen=record.resolution_params['scope_amendment_binding']
        if (record.session_id!=context.session_id or necessary_scope_binding_version(frozen)!=record.data_version
                or scope is None or scope.phase=='error'):return False
        history=load_canonical_history(context.session_id)
        if status==ConfirmationStatus.RESOLVED:
            if record.response!='confirm_amendment':return False
            # Historical validity is pure original-store replay, not a current
            # main frame or a copied projection. Fresh product/read guards stay
            # independent; a closed record alone grants no execution authority.
            effective=load_confirmed_scope_requirements(context.analysis_state,history,confirmation_records=loaded)
            entries=[e for r in effective for e in r.get('recorded_scope_amendments',[])
                     if e['confirmation_id']==record.confirmation_id and e['response_id']==record.response_id]
            return bool(entries)
        binding=scope_amendment_binding(context,scope,payload,history=history)
        if binding is None or necessary_scope_binding_version(binding)!=record.data_version:return False
        if binding['business_changes']!=frozen['business_changes']:return False
        effective=load_confirmed_scope_requirements(context.analysis_state,history,confirmation_records=loaded)
        verify_scope_amendment_targets(effective,payload)
        return True
    except (OSError,ValueError,KeyError,TypeError,PermissionError):return False


# Confirmation candidate, card and continuation ownership migrated from AgentLoop.
import copy
import data_agent.agent.confirmation.models as _owned_models
from data_agent.config import get_config
from data_agent.agent.request_context import current_request_message
from data_agent.agent.execution_control import TurnExecutionState
from data_agent.utils.logging import get_logger
logger = get_logger("confirmation.runtime")

def confirmation_service(loop):
    from data_agent.agent.confirmation.service import ConfirmationService

    sessions_root = get_config().sessions_resolved
    cached = getattr(loop, "_confirmation_service", None)
    cached_root = getattr(loop, "_confirmation_service_root", None)
    if cached is None or cached_root != sessions_root:
        cached = ConfirmationService(
            sessions_root,
            action_registry=build_action_registry(),
        )
        loop._confirmation_service = cached
        loop._confirmation_service_root = sessions_root
    return cached


def suspend_confirmation(
    loop,
    request: _owned_models.UserConfirmationRequired,
    *,
    turn_id: str,
    frame=None,
) -> _owned_models.SuspendedForConfirmation:
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.agent.confirmation.policy import RequestDisposition
    from data_agent.agent.confirmation.declared_measurements import build_measurement_mapping_candidate

    business_candidate=getattr(request,'business_candidate',None)
    if business_candidate is not None:
        from data_agent.agent.confirmation.models import QuestionCandidate
        from data_agent.agent.publication.answer_source import business_task_binding
        if (not isinstance(business_candidate,QuestionCandidate) or business_candidate.source!='native_business'
                or business_candidate.session_id!=loop.session_id):
            raise ValueError('Business confirmation does not match current original tasks.')
        binding = business_candidate.resolution_params.get('business_task_binding', {})
        if binding != business_task_binding(loop.context, unfinished=binding.get('unfinished', False),
                                            data=binding.get('data')):
            raise ValueError('Business confirmation does not match current original tasks.')
        return request_confirmation(loop, business_candidate)
    service = confirmation_service(loop)
    if request.upload_object_binding:
        from data_agent.agent.publication.contracts import ContractError
        if any((request.question, request.options, request.context, request.multi_select,
                request.confirmation_type, request.blocking_reason, request.state_updates,
                request.related_task_id, request.related_spec_id, request.measurement_mapping,
                request.reuse_decision_id, request.necessary_scope)):
            raise ContractError('upload_object_binding', '附件对象提议不能混用其他确认或状态动作。')
        from data_agent.session.uploads import build_upload_object_binding_candidate
        from data_agent.agent.publication.turns import RequestFrame
        candidate = build_upload_object_binding_candidate(loop, frame or RequestFrame.capture(loop),
            request.upload_object_binding, turn_id=turn_id)
        return request_confirmation(loop, candidate)
    if request.necessary_scope:
        from data_agent.agent.publication.turns import RequestFrame
        candidate=build_necessary_scope_candidate(loop,frame or RequestFrame.capture(loop),
            request.necessary_scope,turn_id=turn_id)
        return request_confirmation(loop, candidate)
    # A top-level model mapping cannot cancel unresolved batch members.
    # Batch mappings stay unassessed; the existing per-question gate owns them.
    if request.measurement_mapping and not request.context:
        from data_agent.session.history import CanonicalHistorySnapshot, _history_sha256
        try:
            from data_agent.agent.publication.contracts import strict_loads
            target = (strict_loads(request.measurement_mapping) if isinstance(request.measurement_mapping,str)
                      else request.measurement_mapping)
        except (TypeError, ValueError):
            target = None
        if not isinstance(target, dict) or (set(target) - {"source_message_ref"}) not in (
            {"exact_span", "dataset", "column"},
            {"exact_span", "dataset", "column", "cost_scopes"},
            {"exact_span", "dataset", "column", "x_column", "x_start", "x_end"},
        ):
            return "该指标映射未通过宿主校验；保持单位未评估。"
        span = target["exact_span"]
        if not isinstance(span, str):
            return "该指标映射未通过宿主校验；保持单位未评估。"
        messages = [dict(message) for message in loop.messages if isinstance(message, dict)]
        # A confirmation response is not a new canonical request. Keep the
        # exact original frame across serial questions and cold resumes.
        source_ref = target.get("source_message_ref") or (
            frame.request_id if frame is not None else current_request_message(
                loop.session_id, messages).get("request_id")
        )
        if not isinstance(source_ref, str):
            return "该指标映射未通过宿主校验；保持单位未评估。"
        history = CanonicalHistorySnapshot(
            messages, len(messages), _history_sha256(messages), len(messages),
        )
        if target.get("cost_scopes"):
            from data_agent.agent.local_analysis_permission import require_current_formula_source
            require_current_formula_source(loop, target["dataset"])
        # Refresh the real task permission before the producer reads a frame.
        loop._AgentLoop__context_operation("refresh")
        candidate = build_measurement_mapping_candidate(
            session_id=loop.session_id, turn_id=turn_id,
            workspace=loop.context.workspace, canonical_history=history,
            source_message_ref=source_ref, exact_span=span,
            dataset=target["dataset"], column=target["column"],
            x_column=target.get("x_column", ""),
            x_start=target.get("x_start"), x_end=target.get("x_end"),
            cost_scopes=target.get("cost_scopes"),
        )
        if candidate is None:
            return "该指标映射未通过宿主校验；保持单位未评估。"
    else:
        candidate = build_direct_question_candidate(
            session_id=loop.session_id,
            turn_id=turn_id,
            message_version=len(loop.messages),
            request=request,
        )
    return request_confirmation(loop, candidate)


def request_confirmation(loop, candidate):
    from dataclasses import replace
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.agent.confirmation.policy import RequestDisposition
    if (candidate.source == 'host_upload_object_binding.v1'
            or candidate.spec_version == 'upload_object_binding.v1'):
        from data_agent.session.uploads import validate_upload_object_binding_candidate
        from data_agent.agent.publication.contracts import ContractError
        if (candidate.source != 'host_upload_object_binding.v1'
                or candidate.spec_version != 'upload_object_binding.v1'
                or not validate_upload_object_binding_candidate(loop, candidate)):
            raise ContractError('upload_object_binding', '附件对象原问、票据或目标绑定已失效。')
    scope = loop._AgentLoop__context_operation("refresh")
    request_id = getattr(loop,"_publication_turn_id",candidate.turn_id)
    candidate = bind_confirmation_candidate(candidate, context=loop.context,
        scope=scope, request_id=request_id)
    service = confirmation_service(loop)
    expire_stale_bindings(loop, service, scope, request_id=request_id)
    candidate = bind_referenced_decision(candidate, service=service, context=loop.context,
        scope=scope, request_id=request_id)
    candidate = replace(candidate,continuation_context={
        "turn_id":getattr(loop,"_publication_turn_id",candidate.turn_id),
        "request_id":current_request_message(loop.session_id, loop.messages).get("request_id"),
        "requirement_ids":list(loop.context.turn_requirement_ids),
        "receipt_ids":list(loop.context.turn_receipt_ids),
        "tracking":loop._continuation_tracking(),
        "execution":loop.context.turn_state.checkpoint() if loop.context.turn_state is not None else None})
    request_result = service.request(candidate)

    def log_decision(suspended):
        binding = candidate.resolution_params.get("host_binding", {})
        # A grouped policy reason can embed original questions and answers.
        reason = ("Member decisions: " + request_result.disposition.value
                  if candidate.resolution_params.get("question_bindings")
                  else request_result.reason)
        logger.info("Confirmation decision", extra={"extra_data": {
            "event": "confirmation_decision", "producer": candidate.source,
            "disposition": request_result.disposition.value,
            "reason": reason, "suspended": suspended,
            "scope_summary": {
                "requirement_count": len(loop.context.turn_requirement_ids),
                "object_count": len(binding.get("objects", [])),
                "bound": binding.get("status") == "host_bound",
                "data_version": candidate.data_version,
                "spec_version": candidate.spec_version}}})

    # IC2/设计§5：REUSED 恢复既有答案，不对旧 resolved record 再悬挂；
    # advisory/rejected 同样以一次正常工具响应继续本轮。
    if (
        request_result.disposition == RequestDisposition.REUSED
        or request_result.record is None
    ):
        from data_agent.agent.confirmation.decision import is_method_approval_shaped
        turn_state = getattr(loop.context, "turn_state", None)
        if (request_result.disposition != RequestDisposition.REUSED
                and is_method_approval_shaped(candidate) and turn_state is not None):
            # Wording cannot buy another allowance for the same irrelevant
            # permission under the current host-owned goal/plan/scope.
            host_scope = {"kind": "nonblocking_method_permission",
                "operation": candidate.operation,
                "requirement_ids": sorted(loop.context.turn_requirement_ids),
                "requirement_revision": loop.context.analysis_state.requirement_revision,
                "plan_id": (loop.context.analysis_state.analysis_plan or {}).get("id", ""),
                "data_version": candidate.data_version, "spec_version": candidate.spec_version}
            if turn_state.record_nonblocking_permission(host_scope):
                from data_agent.agent.execution_control import BudgetExceeded
                loop._close_tools_on_budget_exhaustion(BudgetExceeded(
                    "通用方法许可重复询问已耗尽现有无效调用额度；保留已核结果与未决缺口。",
                    code="repeated_nonblocking_permission"))
        log_decision(False)
        return nonblocking_response(loop, request_result)

    record = request_result.record
    checkpoint = service.checkpoint(loop.session_id, eligible_ids={record.confirmation_id})
    if checkpoint is not None and checkpoint.confirmation_id == record.confirmation_id:
        record = checkpoint
    elif record.status == ConfirmationStatus.PENDING:
        record = service.get(loop.session_id, record.confirmation_id)
        if record.status == ConfirmationStatus.PENDING:
            raise RuntimeError(
                f"confirmation {record.confirmation_id} was not suspended"
            )

    result = confirmation_record_to_loop_result(
        record,
        {"messages": loop._serialize_messages()},
    )
    log_decision(isinstance(result, _owned_models.SuspendedForConfirmation))
    return result


def nonblocking_response(loop, request_result) -> str:
    """Tool-response text for advisory/reused/rejected confirmation results."""
    from data_agent.agent.confirmation.policy import RequestDisposition

    if (
        request_result.disposition == RequestDisposition.REUSED
        and request_result.reused_confirmation_id
    ):
        try:
            service = confirmation_service(loop)
            reused = service.get(loop.session_id, request_result.reused_confirmation_id)
            answer = reused.response if reused is not None else None
            original_question = reused.question if reused is not None else ""
            question_id = getattr(request_result, "reused_question_id", "")
            if question_id and reused is not None:
                from data_agent.agent.confirmation.decision import resolved_question_records
                member = next((r for r in resolved_question_records(reused)
                               if r.resolution_params.get("_question_id") == question_id), None)
                answer = member.response if member is not None else None
                original_question = member.question if member is not None else ""
        except Exception:
            answer = None
        if answer not in (None, "", [], {}):
            return (
                f"此前的回答仍然适用（原问题：{original_question}）：{json.dumps(answer, ensure_ascii=False, default=str)}。"
                "如业务口径已变化，请说明新的具体口径。"
            )
    return (
        f"该问题无需用户确认：{request_result.reason}。"
        "请直接继续当前任务；只有当具体业务口径（分母/时间窗/人群/成本范围等）"
        "确实缺失且会改变结论时才询问用户。"
    )


def suspend_required_question(
    loop,
    payload: dict[str, Any],
    *,
    source: str,
    operation: str,
    producer_spec_version: str = "",
) -> _owned_models.SuspendedForConfirmation | None:

    candidate = build_required_question_candidate(
        session_id=loop.session_id,
        turn_id=str(payload.get("confirmation_type") or operation or "auto_required_question"),
        message_version=len(loop.messages),
        request=payload,
        source=source,
        operation=operation or "auto_required_question",
    )
    if producer_spec_version:
        from dataclasses import replace
        candidate = replace(candidate, spec_version=producer_spec_version)
    result = request_confirmation(loop, candidate)
    return result if isinstance(result, _owned_models.SuspendedForConfirmation) else None


def expire_stale_bindings(loop, service, scope, request_id=None):
    from data_agent.agent.request_requirements import confirmation_ids_for_request
    from data_agent.agent.confirmation.models import ConfirmationStatus
    if request_id is None:
        request_id = getattr(loop,"_publication_turn_id",None)
    records = service._store(loop.session_id).load_records()
    eligible = confirmation_ids_for_request(loop.context.analysis_state, loop.messages, records, include_retired=True)
    for record in records.values():
        if ((eligible is None or record.confirmation_id in eligible)
                and record.status in {ConfirmationStatus.PENDING, ConfirmationStatus.SUSPENDED}
                and not confirmation_binding_is_current(record, context=loop.context, scope=scope, request_id=request_id)):
            service.expire(loop.session_id, record.confirmation_id, record.version,
                "confirmation_host_binding_changed: 本次请求、原需求、相关对象版本或原权限已变化，未应用用户回答。")


def confirmation_checkpoint(loop, *, scope=None) -> _owned_models.SuspendedForConfirmation | None:
    from data_agent.agent.request_requirements import confirmation_ids_for_request

    service = confirmation_service(loop)
    records = service._store(loop.session_id).load_records()
    if not records:
        return None
    # Tool admission already owns a fresh pre-execution snapshot. A
    # second refresh here must not consume the guard checkpoint or turn
    # a transient authoritative error into permission to execute.
    scope = loop._AgentLoop__context_operation('refresh') if scope is None else scope
    if scope.phase == 'error':
        return None  # Preserve both the error and the durable card.
    expire_stale_bindings(loop, service, scope)
    records = service._store(loop.session_id).load_records()
    eligible = confirmation_ids_for_request(loop.context.analysis_state, loop.messages, records)
    record = service.checkpoint(loop.session_id, eligible_ids=eligible)
    if record is None:
        return None
    return confirmation_record_to_loop_result(
        record,
        {"messages": loop._serialize_messages()},
    )


def load_suspension(
    loop,
    confirmation_id: str,
) -> _owned_models.SuspendedForConfirmation | None:
    from data_agent.agent.confirmation_policy import is_obsolete_confirmation_record

    try:
        record = confirmation_service(loop).get(loop.session_id, confirmation_id)
    except KeyError:
        return None
    if is_obsolete_confirmation_record(record):
        return None
    return confirmation_record_to_loop_result(
        record,
        {"messages": loop._serialize_messages()},
    )


def resolve_confirmation(
    loop,
    susp: _owned_models.SuspendedForConfirmation,
    user_response: str,
    *,
    expected_version: int | None = None,
    idempotency_key: str = "",
) -> _owned_models.SuspendedForConfirmation:
    from data_agent.agent.execution_authorization import validate_execution_budget

    confirmation_id = susp.confirmation_id or susp.suspension_id
    service = confirmation_service(loop)
    record = service.get(loop.session_id, confirmation_id)
    if any(r.get('request_root') for r in loop.context.analysis_state.answer_requirements):
        from data_agent.agent.request_requirements import confirmation_ids_for_request
        from data_agent.agent.confirmation.service import ConfirmationVersionConflict
        eligible = confirmation_ids_for_request(loop.context.analysis_state, loop.messages,
            {record.confirmation_id: record})
        if eligible is None or record.confirmation_id not in eligible:
            # Check before restoring tracking/budget or applying any answer.
            # Another business's temporary scope cannot expire this record.
            raise ConfirmationVersionConflict('确认不属于当前原请求或其实际选定业务；未恢复旧续接或应用回答。')
    prepared = record.continuation_context
    if prepared:
        from data_agent.agent.confirmation.models import ConfirmationStatus
        from data_agent.agent.confirmation.service import ConfirmationVersionConflict
        # The original typed terminal failure closes this continuation.
        # Replaying a completed answer is safe; re-entering failed work is not.
        if record.status!=ConfirmationStatus.SUSPENDED:
            from data_agent.session.history import request_message_owners
            from data_agent.session.public_messages import _expanded_public_history
            history = _expanded_public_history(loop.messages, loop.session_id, strict=True)
            source = current_request_message(loop.session_id, loop.messages).get('request_id')
            same_request = any(r['id'] in prepared['requirement_ids'] and r.get('request_root')
                and r.get('source_message_ref') == source for r in loop.context.analysis_state.answer_requirements)
            failed = same_request and any(m.get('execution_error') or
                (m.get('tool_issue', {}).get('fault_scope') == 'turn' and m['tool_issue'].get('recoverability') == 'stop')
                for owner, m in request_message_owners(history) if owner == source)
            if failed:
                from data_agent.agent.publication.runtime import resumed_answer
                if resumed_answer(loop,confirmation_id) is None:
                    raise ConfirmationVersionConflict('原确认续接已失败并关闭；未继续调用或重置原执行额度。')
        from data_agent.agent.confirmation.service import ConfirmationVersionConflict
        cold=not hasattr(loop,'_turn_tools_used')
        if cold:
            # Initialize before any request frame exists. A first receipt
            # must never reset the restored canonical request identity.
            loop._reset_turn_tracking()
        restore_execution=cold or getattr(loop,'_publication_turn_id',None)!=prepared['turn_id'] or loop.context.turn_state is None
        if prepared.get('execution') is not None and restore_execution:
            restored_execution=TurnExecutionState.from_checkpoint(prepared['execution'])
            validate_execution_budget(loop, state=restored_execution)
            loop.context.turn_state=restored_execution
            tracking=prepared.get('tracking',{})
            if set(tracking)-set(loop._continuation_tracking_fields):
                raise ConfirmationVersionConflict('原确认执行记录字段不可核，未恢复执行。')
            for name,value in tracking.items():
                expected=getattr(loop,name,None)
                if isinstance(expected,set):value=set(value)
                elif expected is not None and type(value) is not type(expected):
                    raise ConfirmationVersionConflict('原确认执行记录类型不可核，未恢复执行。')
                setattr(loop,name,copy.deepcopy(value))
        elif loop.context.turn_state is None:
            from data_agent.agent.publication.runtime import resumed_answer
            if resumed_answer(loop,confirmation_id) is None:
                raise ConfirmationVersionConflict('原确认缺少可核执行预算，未重置额度或继续调用。')
        loop._publication_turn_id = prepared["turn_id"]
        loop.context.turn_requirement_ids = list(prepared["requirement_ids"])
        loop.context.turn_receipt_ids = list(prepared["receipt_ids"])
        validate_execution_budget(loop)
    version = int(record.version if expected_version is None else expected_version)
    idempotency_key = str(idempotency_key or "").strip()
    response_text = str(user_response or "").strip()
    lowered = response_text.lower()

    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.agent.confirmation.service import ConfirmationVersionConflict
    if (lowered not in {"skipped", "cancelled"} and record.status == ConfirmationStatus.SUSPENDED
            and version == record.version):
        # CLI resumes after _loop has restored the caller's context. Replay
        # the original owner before checking its exact metadata/permissions.
        with loop._AgentLoop__context_operation("use"):
            binding_current = confirmation_binding_is_current(
                record, context=loop.context, scope=loop._AgentLoop__context_operation("refresh"),
                request_id=getattr(loop,"_publication_turn_id",None), explicit_resume=True)
            from data_agent.agent.publication.answer_source import REWRITE_CHOICE, selected_rewrite_is_current
            if binding_current and record.source == REWRITE_CHOICE:
                selected = _owned_models.normalize_confirmation_answer(record, response_text)
                binding_current = selected_rewrite_is_current(loop, record, selected)
        if not binding_current:
            service.expire(loop.session_id, confirmation_id, record.version,
                "confirmation_host_binding_changed: 原需求、相关对象版本或原权限已变化，未应用用户回答。")
            raise ConfirmationVersionConflict("确认绑定的需求、相关对象版本或原权限已变化；原回答未应用，请按当前范围重新提问。")

    if lowered == "skipped":
        operation = "skip"
        answer: Any = "skipped"
        resolved = service.skip(
            loop.session_id,
            confirmation_id,
            version,
            idempotency_key,
        )
    elif lowered == "cancelled":
        operation = "cancel"
        answer = "cancelled"
        resolved = service.cancel(
            loop.session_id,
            confirmation_id,
            version,
            idempotency_key,
        )
    else:
        operation = "answer"
        answer = normalize_runtime_answer(record, user_response)
        resolved = service.respond(
            loop.session_id,
            confirmation_id,
            answer,
            version,
            idempotency_key,
        )

    return confirmation_record_to_loop_result(
        resolved,
        {"messages": loop._serialize_messages()},
    )


def normalize_runtime_answer(record: Any, user_response: Any) -> Any:
    from data_agent.agent.confirmation.models import AnswerMode

    if record.answer_mode == AnswerMode.MULTI_SELECT:
        if isinstance(user_response, (list, tuple)):
            return [str(value).strip() for value in user_response if str(value).strip()]
        return [
            part.strip()
            for part in str(user_response or "").split(",")
            if part.strip()
        ]
    return str(user_response or "").strip()
