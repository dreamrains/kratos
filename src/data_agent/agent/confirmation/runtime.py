"""Runtime adapters that connect direct questions to the confirmation kernel."""

from __future__ import annotations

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
    METHOD_DECISION_KINDS,
    decision_context_from_payload,
    stable_decision_key,
)
from dataclasses import fields as dataclass_fields
from data_agent.agent.confirmation_policy import (
    OBSOLETE_CONFIRMATION_TYPES,
    is_obsolete_confirmation_record,
)
from data_agent.agent.confirmation.actions import (
    ResolutionActionRegistry,
    ResolutionContext,
)


def necessary_scope_pending(loop, root):
    """Only an applicable necessary-scope selection releases its own dependency."""
    from data_agent.agent.publication.requirements import load_confirmed_scope_requirements
    from data_agent.session.history import load_canonical_history

    if not root.get('confirmation_order'):
        return False
    history = load_canonical_history(loop.session_id)
    effective = load_confirmed_scope_requirements(loop.context.analysis_state, history)
    scope = next((req.get('confirmed_necessary_scope') for req in effective if req['id'] == root['id']), None)
    if not scope:
        return True
    record = loop._confirmation_runtime().get(loop.session_id, scope['confirmation_id'])
    return not confirmation_binding_is_current(record, context=loop.context, scope=loop.context.workspace_scope)


def confirmation_order(root):
    """Anchor an explicit user-choice prerequisite in this canonical message."""
    from data_agent.agent.publication.requirements import _without_upload_footer

    original = _without_upload_footer(root['original_text'], root.get('request_upload_sources', {}))
    match = re.search(r'(?:^|[。；;！？!，,\n])\s*(?:请\s*)?先(?P<choice>[^。；;！？!]+)'
                      r'[。；;！？!，,\n]+\s*(?:用户)?(?:选择|确认)后[，,\s]*再', original)
    if match and re.search(r'(?:提出|确认|选择|询问)', match['choice']):
        return {'start': match.start('choice'), 'end': match.end()}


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
    from data_agent.agent.publication.requirements import _without_upload_footer
    from data_agent.agent.publication.turns import current_request_root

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
    from data_agent.agent.publication.requirements import (
        NECESSARY_SCOPE_SPEC, load_confirmed_scope_requirements,
        necessary_scope_binding, necessary_scope_binding_version,
        necessary_scope_choices, propose_necessary_scope,
    )
    from data_agent.agent.publication.contracts import ContractError, digest, encode
    from data_agent.agent.publication.turns import current_request_root
    from data_agent.session.history import load_canonical_history
    history=load_canonical_history(loop.session_id)
    effective=load_confirmed_scope_requirements(loop.context.analysis_state,history)
    root=current_request_root(loop.context.analysis_state,history.messages)
    current=next((r for r in effective if root is not None and r['id']==root['id']),None)
    approved=current.get('confirmed_necessary_scope') if current and frame.request_id==root['source_message_ref'] else None
    if approved:
        original=loop._confirmation_runtime().get(loop.session_id,approved['confirmation_id'])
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
    existing=loop._confirmation_runtime()._store(loop.session_id).load_records().get(confirmation_id)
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


def measurement_mapping_schema():
    """The same bounded proposal fields consumed by the original mapping owner."""
    text = {'type':'string','minLength':1,'maxLength':120}
    properties = {key:dict(text) for key in ('exact_span','dataset','column','x_column')}
    properties.update(source_message_ref={**text,'pattern':r'^msg_'},
        x_start={'type':'integer'}, x_end={'type':'integer'},
        cost_scopes={'type':'array','minItems':1,'maxItems':4,'items':{
            'type':'array','minItems':1,'maxItems':2,'uniqueItems':True,'items':dict(text)}})
    return {'type':'object','additionalProperties':False,'properties':properties,
        'oneOf':[{'required':list(keys),'not':{'anyOf':[{'required':[key]} for key in excluded]}}
            for keys,excluded in [
                (('exact_span','dataset','column'), ('cost_scopes','x_column','x_start','x_end')),
                (('exact_span','dataset','column','cost_scopes'), ('x_column','x_start','x_end')),
                (('exact_span','dataset','column','x_column','x_start','x_end'), ('cost_scopes',))]]}


def build_measurement_mapping_candidate(
    *, session_id: str, turn_id: str, workspace: Any,
    canonical_history: Any, source_message_ref: str,
    exact_span: str, dataset: str, column: str, x_column: str = "",
    x_start: int | None = None, x_end: int | None = None, cost_scopes: list[list[str]] | None = None,
    source_declaration: bool = False,
) -> QuestionCandidate | None:
    """Offer one version-scoped business mapping decision from a real user span.

    The caller proposes the source span and column. This host check proves
    their identity, not their semantic equivalence. Ordinary mappings need the
    user's selected answer. An explicit canonical scale declaration has its
    separately rebuilt host proof; neither path schedules a question here.
    """
    from data_agent.session.history import CanonicalHistorySnapshot, _history_sha256
    from data_agent.session.workspace import Workspace, WorkspaceProxy
    from pandas.api.types import is_numeric_dtype

    if (not isinstance(canonical_history, CanonicalHistorySnapshot)
            or not isinstance(canonical_history.messages, list)
            or canonical_history.message_count != len(canonical_history.messages)
            or canonical_history.sha256 != _history_sha256(canonical_history.messages)
            or not isinstance(canonical_history.revision, int)
            or canonical_history.revision < 0
            or not all(isinstance(value, str) and value and len(value) <= 120
                       and not any(ord(char) < 32 for char in value)
                       for value in (session_id, turn_id, source_message_ref,
                                     exact_span, dataset, column))
            or not isinstance(x_column, str)
            or len(x_column) > 120
            or any(ord(char) < 32 for char in x_column)
            or (bool(x_column) != (x_start is not None and x_end is not None))
            or (x_column and (isinstance(x_start, bool) or not isinstance(x_start, int)
                              or isinstance(x_end, bool) or not isinstance(x_end, int)
                              or x_start > x_end or x_end - x_start >= 128))
            or not source_message_ref.startswith("msg_")
            or not isinstance(workspace, (Workspace, WorkspaceProxy))):
        return None
    # The same byte-bound canonical source resolver is used before and after compaction.
    from data_agent.agent.publication.requirements import _source
    try:
        content = _source(canonical_history, source_message_ref)
    except (ValueError, OSError, KeyError, TypeError):
        return None
    if content.count(exact_span) != 1:
        return None
    try:
        frame = workspace.get(dataset)
        identity = workspace.get_data_identity(dataset)
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    if (frame is None or not isinstance(identity, dict)
            or list(frame.columns).count(column) != 1
            or not is_numeric_dtype(frame[column])
            or (x_column and (x_column == column
                              or list(frame.columns).count(x_column) != 1
                              or not is_numeric_dtype(frame[x_column])))
            or not isinstance(identity.get("version_id"), str)
            or not identity["version_id"]
            or not identity.get("source_fingerprint")
            or identity.get("fingerprint") != Workspace._frame_fingerprint(frame)):
        return None
    if cost_scopes is not None:
        if (x_column or not isinstance(cost_scopes,list) or not 1<=len(cost_scopes)<=4
                or any(not isinstance(costs,list) or not 1<=len(costs)<=2
                    or any(not isinstance(c,str) or not c or len(c)>96 or any(ord(ch)<32 for ch in c)
                        or c==column or list(frame.columns).count(c)!=1 or not is_numeric_dtype(frame[c]) for c in costs)
                    or len(set(costs))!=len(costs) for costs in cost_scopes)
                or len({tuple(costs) for costs in cost_scopes})!=len(cost_scopes)):
            return None
    if x_column:
        try:
            in_range = frame[frame[x_column].between(x_start, x_end, inclusive="both")]
            values = list(in_range[x_column])
            integer_values = [int(value) for value in values]
        except (TypeError, ValueError):
            return None
        if (len(values) != x_end - x_start + 1
                or set(integer_values) != set(range(x_start, x_end + 1))
                or any(value != integer for value, integer in zip(values, integer_values))):
            return None
    if type(source_declaration) is not bool:return None
    declaration = None
    if source_declaration:
        from .declared_measurements import declaration_proof
        declaration = declaration_proof(session_id=session_id, canonical_history=canonical_history,
            source_message_ref=source_message_ref, dataset=dataset, column=column)
        if declaration is None or declaration['text'] != exact_span or cost_scopes is not None:
            return None
    version_id = identity["version_id"]
    seed = json.dumps([session_id, source_message_ref, exact_span, dataset,
                       column, x_column, x_start, x_end, version_id] + ([cost_scopes] if cost_scopes is not None else []),
                      ensure_ascii=False, separators=(",", ":"))
    if declaration is not None:
        seed += json.dumps(declaration,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    decision_id = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]
    occurrence_id = hashlib.sha256(f"{decision_id}|{turn_id}".encode("utf-8")).hexdigest()[:24]
    options = (
        ConfirmationOption("对应，小数比例（例如 0.10 表示 10%）", "fraction"),
        ConfirmationOption("对应，百分数原值（例如 0.10 表示 0.10%）", "percentage_points"),
        ConfirmationOption("对应，但单位或尺度尚未确认", "raw"),
        ConfirmationOption("不对应或无法确认", "unconfirmed"),
    )
    if cost_scopes is not None:
        formulas=[{"schema_version":"metric_scope_formula.v1","dataset":dataset,"effect_column":column,"cost_columns":costs} for costs in cost_scopes]
        options=tuple(ConfirmationOption("口径 "+str(i+1)+"（成本："+"、".join(formula["cost_columns"])+"）",json.dumps(formula,ensure_ascii=False,sort_keys=True,separators=(",",":")),metric_scope_formula_description(formula)) for i,formula in enumerate(formulas))+(ConfirmationOption("不对应或无法确认","unconfirmed"),)
    candidate = QuestionCandidate(
        confirmation_id=f"measurement_{occurrence_id}",
        session_id=session_id, turn_id=turn_id,
        decision_key=f"measurement:{decision_id}",
        source="host_measurement_mapping.v1", operation="confirm_measurement",
        question=(f"请确认「{exact_span}」在当前数据「{dataset}」中的账面计算公式；每项公式与成本列见选项。" if cost_scopes is not None else (f"你提到的「{exact_span}」是否对应数据「{dataset}」中的"
                  + (f"「{x_column}」列从 {x_start} 到 {x_end} 的每个整数点，"
                     f"及「{column}」数值列？"
                     if x_column else f"「{column}」列？")
                  + "如果对应，请选择数值列的尺度。")),
        decision_impact="该映射会改变回答的指标身份和数值呈现。",
        answer_mode=AnswerMode.SINGLE_SELECT, options=options,
        blocking_surfaces=("measurement_mapping",), skippable=True,
        resolution_action="record_confirmation_answer",
        resolution_params={
            "confirmation_type": "metric_definition",
            "decision_kind": "metric_definition",
            "missing_value": exact_span,
            "affected_operations": ["answer_claim"],
            "business_scope": f"{source_message_ref}|{exact_span}|{dataset}|{column}",
            "measurement_mapping": {
                "dataset": dataset, "column": column,
                "source_message_ref": source_message_ref,
                "exact_span": exact_span,
                **({"cost_scopes":cost_scopes} if cost_scopes is not None else {}),
                **({"x_column": x_column, "x_start": x_start, "x_end": x_end}
                   if x_column else {}),
            },
        },
        data_version=version_id,
        spec_version="measurement_spec:" + hashlib.sha256(seed.encode("utf-8")).hexdigest(),
    )
    if declaration is not None:
        from copy import deepcopy
        from dataclasses import replace
        parameters=deepcopy(dict(candidate.resolution_params))
        parameters['measurement_mapping']['source_declaration']=True
        parameters['source_declaration']=declaration
        candidate=replace(candidate,question=f"沿用规范原问已声明的源尺度：「{exact_span}」。",
                          resolution_params=parameters)
    return _apply_stable_decision_key(candidate)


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
    return _apply_stable_decision_key(candidate)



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
    if source == "question_need_detector":
        # Only this deterministic producer derives field risk from cleaning
        # receipts and route dependencies. Model-supplied risk_fields in a
        # direct ask must never certify its own blocking impact.
        risk_fields = _text_items(_request_value(request, "risk_fields", ()))
        affected_routes = _text_items(_request_value(request, "affected_routes", ()))
        if risk_fields and affected_routes:
            params["host_risk_fields"] = risk_fields
            params["host_affected_routes"] = affected_routes
    if (
        str(params.get("confirmation_type") or "").strip() in METHOD_DECISION_KINDS
        and context["decision_kind"]
    ):
        # Persist the host-recovered business type, not the model's retired
        # method tag.  This keeps the UI, ledger and reuse identity aligned
        # with the operation that genuinely blocks.
        params["confirmation_type"] = context["decision_kind"]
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


def _apply_stable_decision_key(candidate: QuestionCandidate) -> QuestionCandidate:
    """Swap the per-occurrence key for the semantic reuse key when available.

    Same decision + same business scope across turns then maps to one key, so
    a resolved answer is reused (R01) and message counts never re-ask (R02).
    Candidates without a semantic scope keep the per-occurrence key - nothing
    unverifiable gets reused (design §6).
    """
    logical_key = stable_decision_key(candidate, session_id=candidate.session_id)
    if not logical_key:
        return candidate
    values = {
        field.name: getattr(candidate, field.name)
        for field in dataclass_fields(QuestionCandidate)
    }
    values["decision_key"] = logical_key
    return QuestionCandidate(**values)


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
    state-driving selects (set_analysis_stage / confirm_method / ...), whose
    action needs specific option values. Kept consistent with
    service._validate_answer via record_only_accepts_free_text. Object-binding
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


def confirmation_record_belongs_to_request(record, *, session_id, root, associated, sources):
    """Read original card membership independently of the current task cursor."""
    if record.session_id != session_id:
        return False
    continuation = record.continuation_context
    if record.source == 'rewrite_answer_choice.v1':
        choice = record.resolution_params.get('rewrite_choice', {})
        return (root['id'] in continuation.get('requirement_ids', ())
                and root['source_message_ref'] == continuation.get('request_id') == choice.get('request_id'))
    binding = record.resolution_params.get('host_binding', {})
    original_ids = set(continuation.get('requirement_ids', []))
    if binding.get('status') == 'request_only':
        return (root['id'] in original_ids and binding.get('session_id') == session_id
                and binding.get('request_id') == continuation.get('turn_id'))
    original_ids.update(r['id'] for r in binding.get('requirements', []))
    mapping = record.resolution_params.get('measurement_mapping', {})
    return bool(associated.intersection(original_ids)
                or (record.source == 'host_measurement_mapping.v1'
                    and mapping.get('source_message_ref') in sources))


def confirmation_reference(record):
    """Exact durable response identity shared by publication and replay."""
    from .models import ConfirmationStatus

    if record is None or not record.response_id or record.status not in {
            ConfirmationStatus.RESOLVED, ConfirmationStatus.SKIPPED, ConfirmationStatus.CANCELLED}:
        return None
    return dict({key: getattr(record, key) for key in ('confirmation_id', 'response_id',
        'session_id', 'decision_key', 'data_version', 'spec_version', 'response', 'status')},
        record_version=record.version)


def confirmation_response_origin(raw, loaded, *, root, associated, sources, answer):
    """Recognize a stored resume message through the card and the actual AA."""
    import ast
    import re
    from .models import ConfirmationStatus
    from .service import ConfirmationService, ConfirmationAnswerError

    if loaded.integrity_status != 'ok' or not isinstance(raw, str):
        return None
    header = re.match(r'<confirmation_response confirmation_id="([^"\r\n]+)" '
                      r'suspension_id="\1" version="([1-9][0-9]{0,17})">\n', raw)
    if header is not None:
        version = int(header.group(2))
    else:
        # The native CLI writer stores the same durable card without an inline
        # version. The exact version then comes from the AA's Store reference.
        header = re.match(r'<confirmation_response suspension_id="([^"\r\n]+)">\n', raw)
        if header is None:
            return None
        version = None
    card_id = header.group(1)
    record = loaded.records.get(card_id)
    ref = confirmation_reference(record)
    if (ref is None
            or not confirmation_record_belongs_to_request(record, session_id=answer['session_id'],
                root=root, associated=associated, sources=sources)
            or record.continuation_context.get('turn_id', record.turn_id) != answer['turn_id']):
        return None
    refs = [ref for ref in answer['source_snapshot'].get('confirmation_refs', [])
            if ref.get('confirmation_id') == card_id]
    if refs != [ref]:
        return None
    if version is not None and version != record.version:
        # Earlier wrappers can name the persisted open checkpoint. Require the
        # last actual open event preceding this exact terminal record.
        open_versions = [event.version for event in (loaded.events_by_id or {}).values()
            if event.confirmation_id == card_id and event.version < record.version
            and event.record.status in {ConfirmationStatus.PENDING, ConfirmationStatus.SUSPENDED}]
        if not open_versions or version != max(open_versions):
            return None
    prefix = f'Question: {record.question}\nUser answered: '
    suffix = '\n</confirmation_response>'
    payload = raw[header.end():]
    if not payload.startswith(prefix) or not payload.endswith(suffix):
        return None
    response = payload[len(prefix):-len(suffix)]
    if record.status in {ConfirmationStatus.SKIPPED, ConfirmationStatus.CANCELLED}:
        return card_id if response.strip().lower() == record.response else None
    if record.resolution_params.get('question_bindings'):
        return card_id if response == record.response else None
    if record.answer_mode == AnswerMode.MULTI_SELECT:
        values = [part.strip() for part in response.split(',') if part.strip()]
        if response.lstrip().startswith(('[', '(')):
            try:
                sequence = ast.literal_eval(response)
            except (ValueError, SyntaxError, RecursionError):
                sequence = None
            if isinstance(sequence, (list, tuple)):
                try:
                    if ConfirmationService._validate_answer(record, sequence) == record.response:
                        return card_id
                except ConfirmationAnswerError:
                    pass
        response = values
    else:
        response = response.strip()
    try:
        return card_id if ConfirmationService._validate_answer(record, response) == record.response else None
    except ConfirmationAnswerError:
        return None


def confirmation_ids_for_request(state, messages, records, *, include_retired=False):
    """Select existing cards by canonical request and committed business ownership.

    None retains the explicit low-level, non-native checkpoint contract. A native
    request with no selected business has no authority over another request's card.
    This view never changes a record or borrows an execution cursor as ownership.
    """
    from data_agent.agent.publication.turns import current_request_root
    from data_agent.agent.publication.requirements import selected_business_owners
    if not any(m.get('role') == 'user' and m.get('request_id') for m in messages):
        return set() if any(r.get('request_root') for r in state.answer_requirements) else None
    root = current_request_root(state, messages)
    if root is None:
        return set()
    selected = selected_business_owners(state, [root['id']])
    associated = {root['id']}
    associated.update(r['id'] for r in state.answer_requirements
                      if r.get('business_requirement_id') in selected or r['id'] in selected)
    if include_retired:
        # This field is written inside the successful withdrawal transaction.
        # Proposed business_request parameters cannot invalidate a prior card.
        associated.update(root.get('business_withdrawal', {}).get('requirement_ids', []))
    sources = {r.get('source_message_ref') for r in state.answer_requirements if r['id'] in associated}
    eligible = set()
    for record in records.values():
        if record.session_id != state.session_id:
            continue
        continuation = record.continuation_context
        original_ids = set(continuation.get('requirement_ids', []))
        if include_retired and record.source=='host_necessary_scope.v1':
            payload=record.resolution_params.get('necessary_scope',{})
            owner=next((r for r in state.answer_requirements if r['id']==payload.get('requirement_id')),None)
            if (owner is not None and owner.get('request_root')
                    and not owner.get('business_requirement_id')
                    and payload.get('business_requirement_id')==owner['id']
                    and owner['id'] in original_ids
                    and payload.get('request_source',{}).get('source_message_ref')==owner.get('source_message_ref')):
                # Expiry maintenance must also recheck an unbound original
                # request's pending scope card when the current root changes.
                # It is not eligible for this new root's checkpoint or resume;
                # linked business cards still use only actual selected owners.
                eligible.add(record.confirmation_id)
        if confirmation_record_belongs_to_request(record, session_id=state.session_id,
                root=root, associated=associated, sources=sources):
            eligible.add(record.confirmation_id)
    return eligible


def original_confirmation_request(state, messages, record):
    """Find the exact active original that owns this durable continuation."""
    from data_agent.agent.publication.turns import canonical_request_message, current_request_root

    prepared = record.continuation_context
    request_id = prepared.get('request_id')
    if not request_id or record.session_id != state.session_id:
        return None
    original = canonical_request_message(state.session_id, messages, request_id)
    root = current_request_root(state, [original])
    if (root is None or root['id'] not in prepared.get('requirement_ids', ())
            or record.confirmation_id not in (confirmation_ids_for_request(
                state, [original], {record.confirmation_id: record}) or set())):
        return None
    return request_id


def historical_confirmation_payloads(state, messages, records, *, active_id, context=None, project_name=None):
    """Read still-current original cards without selecting a request or opening a run."""
    from data_agent.agent.context import AgentContext, use_agent_context
    from data_agent.agent.publication.turns import bind_confirmation_request, current_request_root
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
    from data_agent.agent.loop import SuspendedForConfirmation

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
    registry.register(
        "confirm_method",
        _apply_state_update_action,
        validator=_validate_method_action,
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


def _validate_method_action(context: ResolutionContext, answer: Any) -> bool:
    updates = context.parameters.get("state_updates")
    confirmation = updates.get("method_confirmation") if isinstance(updates, dict) else None
    return isinstance(confirmation, dict) and bool(confirmation.get("analysis_spec_id"))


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
    if isinstance(updates.get("method_confirmation"), dict):
        return "confirm_method"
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
    for key in ("method_confirmation",):
        if isinstance(updates.get(key), dict):
            allowed[key] = dict(updates[key])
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


def metric_scope_formula_description(formula: dict[str, Any]) -> str:
    """One user-visible arithmetic choice; it claims no causal attribution."""
    quoted = lambda value: json.dumps(value, ensure_ascii=False)
    expression = " - ".join(
        f"SUM({quoted(column)})" for column in
        [formula["effect_column"], *formula["cost_columns"]]
    )
    return (f"按数据集 {quoted(formula['dataset'])}：账面净收益 = {expression}。"
            "所选列的业务对应关系由本次选择确认；文件列名不证明促销因果。")



def _host_confirmation_binding(context, scope, requirement_ids=None):
    """Bind only uniquely declared current needs and existing read permissions."""
    from data_agent.agent.publication.requirements import ORIGIN, _source, target_datasets
    from data_agent.session.history import load_canonical_history
    state = context.analysis_state
    if state is None or scope is None or scope.phase == "error":
        return None
    records = getattr(state, "answer_requirements", None)
    if not isinstance(records, list) or any(not isinstance(r, dict) for r in records):
        return None
    current = set(context.turn_requirement_ids if requirement_ids is None else requirement_ids)
    requirements = [r for r in records
                    if r.get("id") in current and r.get("lifecycle_status") == "active"]
    if not requirements or len(requirements) != len(current) or {r["id"] for r in requirements} != current:
        return None
    try:
        history = load_canonical_history(context.session_id)
        groups = {}
        for requirement in requirements:
            if requirement.get("origin") != ORIGIN or requirement.get("scope_issue"):
                return None
            source = _source(history, requirement["source_message_ref"])
            start, end = requirement["source_start"], requirement["source_end"]
            if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(source)
                    or source[start:end] != requirement["original_text"]):
                return None
            for ref in requirement.get("continuation_refs", []):
                original = _source(history, ref["source_message_ref"])
                start, end = ref["source_start"], ref["source_end"]
                if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(original)
                        or original[start:end] != ref["original_text"]):
                    return None
            names = tuple(target_datasets(requirement))
            if names:
                groups.setdefault(names, []).append(requirement)
            elif requirement.get("semantic_kind") in {"result", "gap"}:
                return None
        if len(groups) != 1:
            return None
        names, selected = next(iter(groups.items()))
        if scope.phase != "legacy" and not set(names).issubset(scope.allowed_datasets):
            return None
        objects = {name: context.workspace._publication_data_identity(name) for name in names}
        if any(not value.get("version_id") or not value.get("fingerprint") for value in objects.values()):
            return None
        if any(not context.workspace._receipt_identity_matches(name, expected)
               for r in selected for name, expected in r.get("source_data_identities", {}).items()):
            return None
        return {"status": "host_bound", "session_id": context.session_id,
                "project_name": context.project_name or "", "objects": objects,
                "requirements": [{"id": r["id"], "business_scope": r.get("business_scope", {})}
                                 for r in sorted(selected, key=lambda r:r["id"])],
                "requirement_sources": [{key:r[key] for key in
                    ("id", "source_message_ref", "source_start", "source_end", "original_text")}
                    for r in sorted(selected, key=lambda r:r["id"])],
                "permission_scope": {"phase": scope.phase, "plan_id": scope.plan_id,
                    "task_id": scope.task_id, "step_id": scope.step_id,
                    "allowed_datasets": sorted(scope.allowed_datasets)}}
    except (ValueError, OSError, KeyError, TypeError, PermissionError):
        return None


def host_curve_sensitivity_without_window(context=None, scope=None):
    """Prove the current bound native deliveries, not a model dependency label."""
    from data_agent.agent.context import get_current_context
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.native import MINIMAL_PRODUCT_CONTRACTS
    from pandas.api.types import is_numeric_dtype
    context=context or get_current_context()
    if context is None:return False
    scope=scope or context.workspace_scope
    binding=_host_confirmation_binding(context,scope)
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
    binding = _host_confirmation_binding(context, scope)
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
            from data_agent.agent.publication.requirements import load_confirmed_scope_requirements
            from data_agent.agent.publication.turns import current_request_root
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
    from data_agent.agent.publication.turns import current_request_root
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
        from data_agent.agent.publication.requirements import (
            NECESSARY_SCOPE_SPEC, load_confirmed_scope_requirements,
            necessary_scope_binding, necessary_scope_binding_version,
            necessary_scope_choices, resolve_necessary_replacement, selected_necessary_scope_choices,
        )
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
                from data_agent.agent.publication.requirements import _validate_metadata_scope_authority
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
        from data_agent.agent.publication.requirements import business_task_binding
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
    current = _host_confirmation_binding(context, scope,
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
    from data_agent.agent.publication.requirements import (AMENDMENT_SCHEMA,AMENDMENT_SOURCE,
        propose_scope_amendment,scope_amendment_binding,necessary_scope_binding_version,
        verify_scope_amendment_targets,load_confirmed_scope_requirements)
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
    loaded=loop._confirmation_runtime()._store(loop.session_id).read_only()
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
    from data_agent.agent.publication.requirements import (AMENDMENT_SCHEMA,AMENDMENT_SOURCE,
        load_confirmed_scope_requirements,scope_amendment_binding,necessary_scope_binding_version,
        verify_scope_amendment_targets)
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
