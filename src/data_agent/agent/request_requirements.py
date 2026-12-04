"""Original request identity, source binding and real confirmation records."""
import data_agent.agent.request_context as _owned_request_context
import data_agent.agent.confirmation.models as _owned_models
from copy import deepcopy
import hashlib
import json
import re
from data_agent.agent.publication.contracts import ContractError, fields, text, encode, digest

KINDS = {"result", "knowledge", "presentation", "conditional_action", "gap", "request"}


def register_rewrite_style(state, history, root, audience, scope):
    """Persist the presentation style of the rewrite the host identified."""
    request_id = root['source_message_ref']
    source = _owned_request_context._request_source_reader(history,state.session_id)(request_id)
    if (source != root['original_text'] or root['source_start'] != 0
            or root['source_end'] != len(source)):
        raise ContractError('requirement_origin', '当前改写的规范原问已变化。')
    text(source)
    rid = 'rq_' + hashlib.sha256(encode(
        [state.session_id, request_id, 0, len(source), 'presentation']).encode()).hexdigest()[:20]
    requirements = state.answer_requirements
    style = next((row for row in requirements if row['id'] == rid), None)
    if style is not None and style['lifecycle_status'] != 'active':
        raise ContractError('requirement_revival', '旧输入不能复活已撤回需求。')
    if style is None:
        style = dict(id=rid, original_text=source, semantic_kind='presentation',
            lifecycle_status='active', origin=_owned_request_context.ORIGIN, business_scope={}, source_message_ref=request_id,
            source_start=0, source_end=len(source), source_history_revision=history.revision,
            source_history_digest=history.sha256)
        requirements.append(style)
    style.update(presentation_role='style', presentation_style=audience, presentation_scope=scope,
        source_answer_id=root['source_answer_id'], context_sources=deepcopy(root['context_sources']))
    for prior in requirements:
        if (prior['id'] != rid and prior.get('presentation_role') == 'style'
                and prior.get('presentation_style') and prior['lifecycle_status'] == 'active'
                and prior.get('presentation_scope', 'session') == scope
                and (scope == 'session' or prior['source_message_ref'] == request_id)):
            prior.update(lifecycle_status='withdrawn',
                retired_by={key: style[key] for key in ('source_message_ref', 'source_start', 'source_end')})
    return rid

def resolve_confirmation(current_request, *, records=None):
    """Read a durable choice against a fresh host-built request, not model text."""
    from data_agent.agent.context import get_current_context
    from data_agent.agent.confirmation.models import ConfirmationRequest, ConfirmationStatus, AnswerMode
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.confirmation.decision import DECISION_KINDS
    from data_agent.agent.confirmation.models import confirmation_reference
    from data_agent.config import get_config
    ctx = get_current_context()
    if (not isinstance(current_request, ConfirmationRequest) or ctx is None
            or current_request.session_id != ctx.session_id or not current_request.data_version or not current_request.spec_version):
        raise ContractError("confirmation_context", "确认没有当前宿主请求和精确范围版本。")
    loaded = records if records is not None else ConfirmationStore(get_config().sessions_resolved, ctx.session_id).read_only()
    record = loaded.records.get(current_request.confirmation_id)
    if (loaded.integrity_status != "ok" or record is None or record.status != ConfirmationStatus.RESOLVED
            or record.answer_mode != AnswerMode.SINGLE_SELECT or not record.response_id
            or record.resolution_action != "record_confirmation_answer"
            or record.resolution_params.get("decision_kind") not in DECISION_KINDS):
        raise ContractError("confirmation_unresolved", "确认未有效完成或不是业务口径决定。")
    if any(getattr(record,k) != getattr(current_request,k) for k in (
        "session_id","decision_key","data_version","spec_version","resolution_action","resolution_params","options")):
        raise ContractError("confirmation_scope", "确认的业务范围、选项或数据/规格版本已变化。")
    if record.response not in {o.value for o in record.options}:
        raise ContractError("confirmation_response", "确认响应不是原选项的稳定值。")
    reference = confirmation_reference(record)
    del reference['status']
    return reference


def selected_business_task(root, binding, task_id=None):
    """Resolve only the current task binding or the original card decision."""
    tasks = binding['task_ids']
    if task_id is not None:
        if task_id not in tasks:
            raise ContractError('business_task_ref','业务引用不属于本次有效原业务目录。',recoverability='correct_proposal')
        return task_id, False
    selected = root.get('business_requirement_id')
    if selected in tasks and selected != root['id']:
        return selected, False
    if len(tasks) < 2:
        return (tasks[0] if tasks else None), False
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.config import get_config
    store = ConfirmationStore(get_config().sessions_resolved,binding['session_id']).load()
    if store.integrity_status != 'ok':
        raise ContractError('confirmation_integrity','业务选择确认原件不可核。')
    choices = {r.response for r in store.records.values() if r.source=='native_business'
        and r.status==ConfirmationStatus.RESOLVED and r.response_id
        and r.resolution_action=='record_confirmation_answer'
        and r.resolution_params.get('business_task_binding')==binding and r.response in tasks}
    return (next(iter(choices)), True) if len(choices)==1 else (None, False)

def receipt_input_identities(receipt):
    """Read the original pre-execution input binding, not produced objects."""
    if 'input_data_identities' in receipt:return receipt['input_data_identities']
    operation = receipt.get('operation_binding', {})
    if 'source_data_identities' in operation:
        return operation['source_data_identities']
    spec = operation.get('operation', {})
    from data_agent.agent.operation_contracts import INPUT_OPERATIONS
    if spec.get('action') in INPUT_OPERATIONS:
        target = spec.get('arguments', {}).get('name')
        if target in receipt.get('data_identities', {}):
            return {target: receipt['data_identities'][target]}
    return receipt.get('data_identities', {})

def selected_business_owners(state, requirement_ids):
    """Current canonical request selection, not the last execution cursor."""
    selected = set(requirement_ids)
    roots = {r['id']: r for r in state.answer_requirements
             if r.get('request_root') and r.get('lifecycle_status') == 'active'}
    return {owner: roots[owner] for rid, r in roots.items() if rid in selected
            and (owner := r.get('business_requirement_id')) in roots
            and roots[owner].get('business_requirement_id') == owner}

def request_business_owners(state, root):
    """Return the businesses actually registered by this canonical request."""
    continuation = root.get('business_continuation', {})
    ids = [root['id']]
    if continuation.get('source_message_ref') == root['source_message_ref']:
        ids.append(continuation['owner_id'])
    return selected_business_owners(state, ids)

def admitted_business_receipts(state, request, original):
    """Associate candidate receipts with the exact current business of each result."""
    continuation = request.get('business_continuation', {})
    business = request.get('business_requirement_id')
    members = {r['id'] for r in state.answer_requirements if r.get('lifecycle_status') == 'active'
               and (r['id'] == request['id'] or business and r.get('business_requirement_id') == business)}
    other = next((r for r in state.answer_requirements if r['id'] == continuation.get('owner_id')
                  and continuation.get('source_message_ref') == request['source_message_ref']), None)
    admitted = {}
    for receipt in getattr(state, 'tool_receipts', []):
        ids = receipt.get('requirement_ids', [])
        if not members.intersection(ids):
            continue
        owners = [owner for owner, bid in ((original, business), (other, continuation.get('owner_id')))
                  if owner and business_receipt_current(state, receipt, business_id=bid)]
        if owners:
            admitted[receipt['id']] = (receipt, owners)
    return admitted

def independent_continuation(root, owner):
    """New work bound to the exact original business and its source versions."""
    sources = root.get('source_data_identities', {})
    return (bool(sources and historical) and owner['id'] != root['id']
            and not sources.keys() & historical.keys()
            and root.get('business_request', {}).get('action') in {None, 'start_analysis'}
            and (not root.get('business_requirement_id')
                 or root.get('business_requirement_id') == root['id']
                 and root.get('source_data_identities', {}).keys() <= sources.keys()))

def business_receipt_current(state, receipt, _seen=frozenset(), *, business_id=None, _memo=None):
    """Current business/source membership, separate from product-byte proof."""
    if receipt.get('id') in _seen or len(_seen)>=64:return False
    seen=_seen | {receipt.get('id')}
    memo={} if _memo is None else _memo
    by_id = {r['id']: r for r in getattr(state, 'business_roots', state.answer_requirements)}
    original=receipt.get('request_requirement_id')
    if business_id is not None and not original:
        return False
    if original:
        request=by_id.get(original)
        if (request is None or not request.get('request_root') or request.get('lifecycle_status')!='active'
                or original not in receipt.get('requirement_ids',[])):
            return False
    owners = [by_id[rid] for rid in receipt.get('requirement_ids', []) if rid in by_id
              and (business_id is None or by_id[rid].get('request_root'))]
    if original and request.get('business_continuation') and receipt_input_identities(receipt):
        declared = {d['requirement_id'] for d in receipt.get('execution_deliveries', [])}
        owners = [owner for owner in owners if owner['id'] in declared]
        if not owners:
            return False
    if not owners:
        return business_id is None  # Host-only isolated receipts retain their original proof boundary.
    for owner in owners:
        if owner.get('lifecycle_status') != 'active':
            continue
        business = by_id.get(owner.get('business_requirement_id', owner['id']), owner)
        if business.get('lifecycle_status') != 'active' or business_id not in (None, business['id']):
            continue
        expected = business.get('source_data_identities', {})
        sources = receipt_input_identities(receipt)
        stale = business.get('source_binding', {}).get('stale_source_dependencies', {}).get('datasets', [])
        from data_agent.agent.operation_contracts import INPUT_OPERATIONS
        if receipt.get('tool_name') in INPUT_OPERATIONS:
            # Inputs have no dataset read predecessors. Only an actual write
            # matching a currently bound business source can anchor descendants;
            # a retired input cannot rejoin through an empty predecessor set.
            current_inputs=not expected or any(receipt.get('data_identities',{}).get(name)==identity
                for name,identity in expected.items())
        else:
            current_inputs=not expected or all(business_input_current(state,business,n,identity,
                _seen=seen,_memo=memo) for n,identity in sources.items())
        if not set(stale).intersection(receipt.get('data_identities', {})) and current_inputs:
            return True
    return False

def business_input_current(state, business, name, identity, _seen=frozenset(), *, _memo=None):
    """Original sources or proved products of this same business, never a new source grant."""
    memo={} if _memo is None else _memo
    key=(business['id'],name,encode(identity))
    if key in memo:return True
    expected=business.get('source_data_identities', {}).get(name)
    if expected and identity and all(expected.get(k)==identity.get(k) for k in ('version_id','fingerprint')):
        memo[key]=True
        return True
    members = {r['id'] for r in state.answer_requirements
        if r.get('business_requirement_id') == business['id']}
    current=any(identity and receipt.get('data_identities', {}).get(name) == identity
        and receipt_input_identities(receipt).get(name) != identity
        and members.intersection(receipt.get('requirement_ids', []))
        and (not any(r.get('business_continuation') for r in state.answer_requirements
                     if r['id'] == receipt.get('request_requirement_id'))
             or business['id'] in {d['requirement_id'] for d in receipt.get('execution_deliveries', [])})
        and business_receipt_current(state, receipt, _seen, business_id=business['id'],_memo=memo)
        for receipt in state.tool_receipts)

    if current:memo[key]=True
    return current


def require_business_effects(requirement, effects):
    """Validate only effects fixed by the original request transaction."""
    from data_agent.tools import analysis_flow  # register original domain contracts
    from data_agent.agent.operation_contracts import operation_spec
    for transition in requirement.get('required_business_effects', []):
        spec = operation_spec(transition['action'], transition['arguments'])
        if not any(all(effect.get(k)==v for k,v in spec.items())
                and effect.get('object',{}).get('identity',{}).get('business_requirement_id')==transition['owner_id']
                and effect.get('details',{}).get('source_message_ref')==transition['source_message_ref']
                for effect in effects):
            raise ContractError('business_effect_missing','原请求必要业务状态变更缺少本轮同业务、精确参数的已核效果。')

def target_datasets(requirement):
    if requirement.get("scope_issue"): return []
    return sorted(set(requirement.get("business_scope",{}).get("datasets",[])))


from data_agent.agent.publication.contracts import ContractError

def _prior_request_rows(state, current, *, selected=None):
    roots={r['id']:r for r in state.answer_requirements if r.get('request_root')}
    rows=[]
    candidates = roots.values() if selected is None else [roots.get(selected)]
    for req in candidates:
        if req is None:
            continue
        business=req.get('business_requirement_id')
        if (req.get('lifecycle_status')!='active' or not business or business==req['id']
                or req.get('source_message_ref')==current or business not in roots
                or roots[business].get('lifecycle_status')!='active' or req.get('source_answer_id')):
            continue
        rows.append({'id':req['id'],'business_id':business,'source_message_ref':req['source_message_ref'],
            'source_start':req['source_start'],'source_end':req['source_end'],'text':req['original_text']})
    return rows

def _original_request_rows(state, root):
    owners=selected_business_owners(state,[root['id']] if root else [])
    if len(owners)!=1:return []
    business=next(iter(owners))
    rows=[]
    for req in state.answer_requirements:
        if (not req.get('request_root') or req.get('lifecycle_status')!='active'
                or req.get('business_requirement_id')!=business or req['id']==root['id']
                or req.get('source_answer_id')):continue
        a,b=req['source_start'],req['source_end']
        rows.append({'owner_requirement_id':req['id'],'business_requirement_id':business,
            'source_message_ref':req['source_message_ref'],'source_start':a,'source_end':b,
            'original_text':req['original_text']})
    return rows

def request_context_slots(state, history, request_id, root, *, verified_history=None):
    """Project both exact-reference namespaces from one canonical history."""
    prior = _prior_request_rows(state, request_id)
    original = _original_request_rows(state, root)
    _verify_request_spans(state.session_id, history, [*prior, *original], verified_history=verified_history)
    return ({f'request_{i}': row for i, row in enumerate(prior)},
            {f'original_{i}': row for i, row in enumerate(original)})

def _verify_request_spans(session_id, history, rows, *, verified_history=None):
    if not rows:
        return
    from data_agent.agent.request_context import canonical_request_sources
    sources = canonical_request_sources(history, {row['source_message_ref'] for row in rows},
                                        session_id, verified_history=verified_history)
    for row in rows:
        if sources[row['source_message_ref']][row['source_start']:row['source_end']] != row.get('text', row.get('original_text')):
            raise ContractError('requirement_source', '旧原请求与规范历史不一致。')


import re


def confirmation_ids_for_request(state, messages, records, *, include_retired=False):
    """Select existing cards by canonical request and committed business ownership.

    None retains the explicit low-level, non-native checkpoint contract. A native
    request with no selected business has no authority over another request's card.
    This view never changes a record or borrows an execution cursor as ownership.
    """
    from data_agent.agent.request_context import current_request_root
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
    from data_agent.session.public_messages import _expanded_public_history
    try:
        canonical_sources = {m.get('request_id') for m in _expanded_public_history(messages, state.session_id, strict=True)
                             if m.get('role') == 'user'}
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise ContractError('requirement_archive_digest', str(exc)) from exc
    eligible = set()
    for record in records.values():
        if record.session_id != state.session_id:
            continue
        continuation = record.continuation_context
        if continuation.get('request_id') and continuation['request_id'] not in canonical_sources:
            continue
        # Request-only cards end with their own original question. Include a
        # prior card in the expiry pass without offering it to the new request.
        binding = record.resolution_params.get('host_binding', {})
        if (include_retired and binding.get('status') == 'request_only'
                and binding.get('session_id') == state.session_id
                and binding.get('request_id') == continuation.get('turn_id')
                and continuation.get('request_id')
                and continuation['request_id'] != root['source_message_ref']):
            eligible.add(record.confirmation_id)
            continue
        if _owned_models.confirmation_record_belongs_to_request(record, session_id=state.session_id,
                root=root, associated=associated, sources=sources):
            eligible.add(record.confirmation_id)
    return eligible


def _upload_origins(uploads):
    return {origin['source_id']: name for name, ticket in uploads.items()
            for origin in ticket['identity'].get('source_origins', ()) if origin.get('source_id')}


def _host_confirmation_binding(context, scope, requirement_ids=None):
    """Bind current original sources and existing reads, without registration."""
    from data_agent.agent.request_context import ORIGIN
    from data_agent.agent.request_context import _source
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
        history = load_canonical_history(context.session_id, materialize_answers=False)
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
            if not names and requirement.get('request_root'):
                names=tuple(sorted(requirement.get('source_data_identities',{})))
            if names:
                groups.setdefault(names, []).append(requirement)
            elif requirement.get("semantic_kind") in {"result", "gap"}:
                return None
        if len(groups) != 1:
            return None
        names, selected = next(iter(groups.items()))
        if not set(names).issubset(scope.allowed_datasets):
            return None
        objects = {name: context.workspace._publication_data_identity(name) for name in names}
        if any(not value.get("version_id") or not value.get("fingerprint") for value in objects.values()):
            return None
        if any(not context.workspace._receipt_identity_matches(name,value) for name,value in objects.items()):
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
                "permission_scope": {"phase": scope.phase,
                    "allowed_datasets": sorted(scope.allowed_datasets)}}
    except (ValueError, OSError, KeyError, TypeError, PermissionError):
        return None


def record_input_attempt(context, tool_name, tool_args, structured_data, *, failed, execution_binding):
    """Update the existing source/operation obligation from its actual execution observation."""
    state = context.analysis_state
    if state is not None and execution_binding is not None and tool_name in {"load_data", "reload_data", "load_sql"}:
        # A load attempt makes success evidence mandatory for this pending
        # replacement even when a failure leaves the old identity intact.
        # This annotates the existing goal; it is not another receipt ledger.
        from copy import deepcopy
        before_requirements = deepcopy(state.answer_requirements)
        for req in state.answer_requirements:
            pending = req.get("source_binding", {})
            name = (tool_args or {}).get("name", "main")
            if req.get("lifecycle_status") == "active" and req["id"] in context.turn_requirement_ids and name in target_datasets(req):
                # Typed host ingestion failures belong to the existing goal,
                # not a fact receipt or a separate failure ledger.
                failure = structured_data if tool_name == "load_sql" and isinstance(structured_data, dict) else {}
                if failure.get("error_type") in {"sql_read_only_unsupported", "sql_read_only_unverified", "sql_read_only_violation"}:
                    pending = req.setdefault("source_binding", {})
                    pending.setdefault("load_failures", {})[name] = {"error_type": failure["error_type"], "reason": failure["error"]}
                elif not failed:
                    pending.get("load_failures", {}).pop(name, None)
            if req.get("lifecycle_status") == "active" and req["id"] in context.turn_requirement_ids and pending.get("status") == "pending" and name in target_datasets(req):
                pending["required_load_datasets"] = sorted(set(pending.get("required_load_datasets", [])) | {name})
                pending.get("verified_load_receipts", {}).pop(name, None)
        if state.answer_requirements != before_requirements:
            try: state.save()
            except Exception:
                state.answer_requirements = before_requirements
                raise




def bind_successful_input_receipt(context, tool_name, args, identities, receipt_id, *, execution_binding):
    """Update the existing source/operation obligation from its actual execution observation."""
    state = context.analysis_state
    if receipt_id and execution_binding is not None and tool_name in {"load_data","reload_data","load_sql"}:
        # Only a successful host load can verify a pending replacement's
        # new source. Older goals and already frozen plans are untouched.
        before_requirements=deepcopy(state.answer_requirements)
        try:
            for req in state.answer_requirements:
                pending=req.get("source_binding",{})
                if req.get("lifecycle_status")!="active" or req["id"] not in context.turn_requirement_ids or pending.get("status")!="pending": continue
                for name in target_datasets(req):
                    identity=context.workspace._publication_data_identity(name)
                    if name==args.get("name","main") and identity and context.workspace._receipt_identity_matches(name,identities.get(name,{})):
                        pending.setdefault("verified_load_receipts",{})[name]=receipt_id
            if state.answer_requirements!=before_requirements: state.save()
        except Exception:
            state.answer_requirements=before_requirements
            raise
