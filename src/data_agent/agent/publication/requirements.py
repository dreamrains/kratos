"""Canonical request identities in the existing AnalysisSessionState ledger.

Semantic operations are intent proposals; exact origin validates identity,
not their linguistic interpretation. This module does not decide completion.
"""
from copy import deepcopy
import hashlib
import re

from data_agent.session.history import CanonicalHistorySnapshot, _history_sha256
from .contracts import ContractError, fields, text, encode, digest

KINDS = {"result", "knowledge", "presentation", "conditional_action", "gap", "request"}
ORIGIN = "canonical_requirement.v4"
NECESSARY_SCOPE_SPEC = 'necessary_scope.v2'


def scope_resolution_schema():
    from .deliveries import business_scope_schema
    return {"type": "array", "minItems": 1, "maxItems": 32, "items": {
        "type": "object", "additionalProperties": False,
        "required": ["requirement_id", "requirement_revision", "proposal_sha256", "source_message_ref", "source_start", "source_end", "scope"],
        "properties": {"requirement_id": {"type": "string", "minLength": 1},
            "requirement_revision": {"type": "integer", "minimum": 0},
            "proposal_sha256": {"type": "string", "pattern": "^sha256:[0-9a-f]{64}$"},
            "source_message_ref": {"type": "string", "minLength": 1},
            "source_start": {"type": "integer", "minimum": 0}, "source_end": {"type": "integer", "minimum": 1},
            "scope": business_scope_schema(required=True)}}}


def scope_proposal_constraints(proposal):
    """Retain independently valid fields without interpreting invalid ones."""
    from jsonschema import Draft7Validator
    from .deliveries import business_scope_schema
    schema = business_scope_schema()
    if not isinstance(proposal, dict):
        return {}, False
    errors = list(Draft7Validator(schema).iter_errors(proposal))
    eligible = bool(errors) and all(e.validator in {"additionalProperties", "type", "required"} for e in errors)
    retained = {}
    for key, constraint in schema["properties"].items():
        if key == "parameters" and isinstance(proposal.get(key), dict):
            retained[key] = {k: deepcopy(v) for k, v in proposal[key].items()
                if k in constraint["properties"] and Draft7Validator(constraint["properties"][k]).is_valid(v)}
        elif key in proposal and Draft7Validator(constraint).is_valid(proposal[key]):
            retained[key] = deepcopy(proposal[key])
    return retained, eligible


def resolve_scope_proposals(staged, resolutions, snapshot, revision):
    """Resolve current malformed proposals in the existing plan transaction."""
    from jsonschema import Draft7Validator
    from .deliveries import validate_business_scope
    if list(Draft7Validator(scope_resolution_schema()).iter_errors(resolutions)):
        raise ContractError("scope_resolution", "范围修复不符合公开结构合同。")
    latest = next((m.get("request_id") for m in reversed(_history(snapshot)) if m.get("role") == "user" and m.get("request_id")), None)
    seen = set()
    for resolution in resolutions:
        rid = resolution["requirement_id"]
        matches = [r for r in staged if r["id"] == rid and r.get("lifecycle_status") == "active" and r.get("origin") == ORIGIN]
        if len(matches) != 1 or rid in seen or resolution["requirement_revision"] != revision:
            raise ContractError("scope_resolution", "范围修复必须绑定唯一当前原需求及精确revision。")
        seen.add(rid); req = matches[0]; issue = req.get("scope_issue", {})
        proposal = issue.get("proposal")
        retained, eligible = scope_proposal_constraints(proposal)
        frozen = issue.get("source_data_identities", {})
        if (not eligible or issue.get("code") != "unresolved_business_scope" or req.get("necessary_deliveries")
                or resolution["proposal_sha256"] != digest(encode(proposal))
                or issue.get("proposal_sha256") != resolution["proposal_sha256"]
                or req.get("source_message_ref") != latest
                or any(resolution[k] != req[k] for k in ("source_message_ref", "source_start", "source_end"))):
            raise ContractError("scope_resolution", "范围修复原件、当前请求或协议错误身份不可核。")
        original = _source(snapshot, latest)
        if original[req["source_start"]:req["source_end"]] != req["original_text"]:
            raise ContractError("scope_resolution", "范围修复没有原请求原文。")
        scope = validate_business_scope(resolution["scope"], required=True)
        names = retained.get("datasets", [])
        if not names or set(names) != set(frozen) or not all(frozen.values()) or scope["datasets"] != names:
            raise ContractError("scope_resolution_source", "范围修复不能扩大、替换或借用未核定的来源。")
        if any(scope.get(k) != v for k, v in retained.items() if k != "parameters") or any(
                scope.get("parameters", {}).get(k) != v for k, v in retained.get("parameters", {}).items()):
            raise ContractError("scope_resolution_change", "范围修复不能更换或缩减已合法的业务范围。")
        if "operation" in scope and scope["operation"] != retained.get("operation"):
            raise ContractError("scope_resolution_change", "格式修复不能引入新的操作权限。")
        req.setdefault("scope_resolutions", []).append({**deepcopy(resolution), "original_issue": deepcopy(issue)})
        req["business_scope"] = scope
        req["source_data_identities"] = deepcopy(frozen)
        del req["scope_issue"]


def _history(snapshot):
    if (not isinstance(snapshot, CanonicalHistorySnapshot) or type(snapshot.revision) is not int
            or snapshot.revision < 0 or snapshot.message_count != len(snapshot.messages)
            or snapshot.sha256 != _history_sha256(snapshot.messages)):
        raise ContractError("requirement_history", "需求必须来自完整且摘要匹配的规范历史。")
    return snapshot.messages


def _source(snapshot, ref):
    matches=[m["content"] for m in _history(snapshot) if isinstance(m,dict) and m.get("role")=="user"
             and isinstance(m.get("content"),str) and m.get("request_id")==ref]
    if len(matches)>1: raise ContractError("requirement_source", "原用户消息身份重复。")
    if not matches:
        # Follow only host byte-bound transcripts in canonical history, never an LLM summary.
        from data_agent.agent.context import get_current_context
        ctx=get_current_context()
        if ctx is not None and any(m.get("canonical_transcript") for m in snapshot.messages):
            from data_agent.session.public_messages import _expanded_public_history
            try:
                expanded = _expanded_public_history(snapshot.messages, ctx.session_id, strict=True)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                raise ContractError("requirement_archive_digest", str(exc)) from exc
            matches = [m["content"] for m in expanded if m.get("role") == "user"
                       and m.get("request_id") == ref and not m.get("inherited_from")
                       and isinstance(m.get("content"), str)]
    if len(matches)!=1:
        raise ContractError("requirement_source", "需求没有唯一的真实用户消息来源。")
    return matches[0]


def presentation_applies(requirement, current_request_id):
    return not (requirement.get("presentation_role") == "style"
        and requirement.get("presentation_scope") == "turn"
        and requirement.get("source_message_ref") != current_request_id)


def target_datasets(requirement):
    if requirement.get("scope_issue"): return []
    return sorted(set(requirement.get("business_scope",{}).get("datasets",[])) |
                  {n for d in requirement.get("necessary_deliveries",[]) for n in d["scope"].get("datasets",[])})


def necessary_scope_schema():
    """An intent proposal, never an execution plan or a producer declaration."""
    from .deliveries import business_scope_schema
    scope=business_scope_schema()
    scope['properties']={k:v for k,v in scope['properties'].items() if k in {'datasets','metrics','quantity','parameters'}}
    business_parameters={'period_a','period_b','start_date','end_date','filters','window_days','x_start','x_end',
                         'comparison_formulas','source_unit_columns','formula_unit_columns'}
    scope['properties']['parameters']['properties']={k:v for k,v in scope['properties']['parameters']['properties'].items()
                                                    if k in business_parameters}
    fixed={"type":"object", "additionalProperties":False,
        "required":["results", "explicit_limit_refs"], "properties":{
            "results":{"type":"array", "minItems":1, "maxItems":32, "items":{
                "type":"object", "additionalProperties":False, "required":["source_ref","meaning","scope"],
                "properties":{"source_ref":{"type":"string","minLength":1},
                    "meaning":{"type":"string","minLength":1,"maxLength":512},
                    "scope":scope,
                    "replaces":{"type":"object","additionalProperties":False,
                        "required":["confirmation_id","scope"],"properties":{
                            "confirmation_id":{"type":"string","minLength":1,"maxLength":128},
                            "scope":scope}}}}},
            "explicit_limit_refs":{"type":"array", "maxItems":32, "uniqueItems":True,
                "items":{"type":"string","minLength":1}}}}
    choice=deepcopy(fixed)
    choice['required']+=['value','label']
    choice['properties'].update(value={'type':'string','minLength':1,'maxLength':128},
                                label={'type':'string','minLength':1,'maxLength':512})
    return {'oneOf':[fixed,{'type':'object','additionalProperties':False,'required':['choices'],
        'properties':{'choices':{'type':'array','minItems':1,'maxItems':4,'items':choice},
                      'multi_select':{'type':'boolean'}}}]}


def _necessary_scope_schema_diagnostic(error, proposal):
    """Describe an existing schema error; never select or repair a proposal."""
    issue = error
    if error.validator == 'oneOf' and isinstance(proposal, dict):
        # Only use an unambiguous structural branch already named by the payload.
        # Ambiguous/missing branches retain the original oneOf error and rejection.
        matches = [index for index, branch in enumerate(error.validator_value)
                   if set(branch.get('required', ())).issubset(proposal)]
        if len(matches) == 1:
            candidates = [child for child in error.context
                          if list(child.schema_path)[:1] == matches]
            leaves = []
            while candidates:
                child = candidates.pop(0)
                if child.context:
                    candidates[0:0] = list(child.context)
                else:
                    leaves.append(child)
            if leaves:
                issue = max(leaves, key=lambda child: (len(child.absolute_path), child.validator == 'type'))
    detail = '字段约束=' + str(issue.validator)
    if issue.validator == 'type':
        detail += '；需要类型=' + str(issue.validator_value) + '；实际类型=' + type(issue.instance).__name__
    return list(issue.absolute_path), detail

def necessary_scope_choices(payload):
    return payload.get('choices') or [dict(value='confirm_scope',label='确认此完整范围',
        results=payload['results'],explicit_limits=payload['explicit_limits'])]


def selected_necessary_scope_choices(payload, record):
    """Only the durable exact response selects dependencies from the old card."""
    choices=necessary_scope_choices(payload)
    responses=(record.response if payload.get('multi_select') and isinstance(record.response,list)
               else [] if payload.get('multi_select') else [record.response])
    if (not responses or any(not isinstance(v,str) for v in responses)
            or len(set(responses))!=len(responses)
            or not set(responses).issubset({o.value for o in record.options})):
        return []
    selected=[c for c in choices if c['value'] in responses]
    return selected if len(selected)==len(responses) else []


def _necessary_scope_owner(state, root, owner_id):
    """The original request owns scope before any explicit business selection.

    The existing v2 payload's owner identity may name that same request root.
    This read-only resolution never creates a business or an execution grant.
    Once a real business is selected, only that actual owner is applicable.
    """
    if not root or not root.get('request_root') or root.get('lifecycle_status')!='active':
        return None, False
    linked=root.get('business_requirement_id')
    if linked:
        owner=next((r for r in state.answer_requirements if r['id']==linked),None)
        return (owner,False) if owner and owner['id']==owner_id and owner.get('lifecycle_status')=='active' else (None,False)
    return (root,True) if owner_id==root['id'] else (None,False)


def _preserve_explicit_comparison_windows(original, choices):
    """A complete scope choice must retain each literally requested window."""
    import re

    # This reads a closed date-pair form only. Relative windows and prose
    # aliases still belong to the existing semantic/confirmation owner.
    date = r'\d{4}-\d{2}-\d{2}'
    window = rf'({date})\s*(?:至|到|~|～|–|—|\bto\b)\s*({date})'
    compare = rf'(?:^|[。；;！？!?\n])\s*(?:请\s*)?(?:比较|对比|compare\b)\s*{window}\s*(?:与|和|and\b|versus\b)\s*{window}'
    windows = {(a, b) for pair in re.findall(compare, original, flags=re.I)
               for a, b in (pair[:2], pair[2:])}
    if not windows:
        return
    for choice in choices:
        declared = set()
        for result in choice['results']:
            parameters = result['scope'].get('parameters', {})
            for key in ('period_a', 'period_b'):
                value = parameters.get(key, '')
                match = re.fullmatch(window, value.strip(), flags=re.I)
                if match:
                    declared.add(match.groups())
            if 'start_date' in parameters and 'end_date' in parameters:
                declared.add((parameters['start_date'], parameters['end_date']))
        if not windows <= declared:
            missing = '、'.join(f'{a} 至 {b}' for a, b in sorted(windows - declared))
            raise ContractError('necessary_scope_explicit_windows',
                f'提议未保留原问明确要求比较的窗口（{missing}）。先交付独立可核的原窗口结果。'
                '若未决项只影响未来行动条件，保留原条件与未观察边界，不能把它改成现在必做的窗口计算。',
                path=['necessary_scope'], fault_scope='call', recoverability='correct_proposal')


def propose_necessary_scope(loop, frame, proposal):
    """Resolve only the offered original spans; a valid proposal grants nothing."""
    from jsonschema import Draft202012Validator
    from .deliveries import validate_business_scope
    from .turns import current_request_root
    from data_agent.session.history import load_canonical_history
    if isinstance(proposal, str):
        from .contracts import strict_loads
        proposal = strict_loads(proposal)
    errors = list(Draft202012Validator(necessary_scope_schema()).iter_errors(proposal))
    if errors:
        path, detail = _necessary_scope_schema_diagnostic(errors[0], proposal)
        raise ContractError('necessary_scope_proposal', '必要范围须给出有原文出处的完整必要结果与明确限制。 ' + detail,
            path=['necessary_scope',*path], fault_scope='call', recoverability='correct_proposal')
    state = loop.context.analysis_state
    root = current_request_root(state, loop.messages)
    owners = selected_business_owners(state, [root['id']] if root else [])
    if root is None or frame.request_id != root['source_message_ref'] or len(owners)>1:
        raise ContractError('necessary_scope_owner', '必要范围须归属本规范原请求或实际已选原业务。',
            fault_scope='call', recoverability='correct_proposal')
    owner_id=next(iter(owners)) if owners else root['id']
    owner,request_owned=_necessary_scope_owner(state,root,owner_id)
    if owner is None:
        raise ContractError('necessary_scope_owner','本原请求的实际业务归属不可核。',
            fault_scope='call',recoverability='correct_proposal')
    if request_owned:
        # Bind the actual current response, not a prior active business cursor.
        # The existing frame verifies canonical history, source versions and
        # permission before a request-only proposal can become a visible card.
        frame.validate_admission(loop)
    def source(ref):
        span = frame.source_span(ref)
        return {'source_message_ref':frame.request_id, 'source_start':span['start'],
                'source_end':span['end'], 'original_text':span['text']}
    def resolve(part):
        results=[]
        for result in part['results']:
            scope = validate_business_scope(result['scope'],required='quantity' in result['scope'],
                                            measurement='quantity' in result['scope'])
            resolved={'source':source(result['source_ref']), 'meaning':text(result['meaning'],limit=512),
                      'scope':deepcopy(scope)}
            if 'replaces' in result:
                if request_owned:
                    raise ContractError('necessary_scope_owner','具名更替须有同一实际业务；未选业务的原请求不能借旧业务更替范围。',
                        fault_scope='call',recoverability='correct_proposal')
                effective=load_confirmed_scope_requirements(state,load_canonical_history(loop.session_id))
                resolved['replaces']=resolve_necessary_replacement(effective,owner_id,result['replaces'])
            results.append(resolved)
        return {'results':results,'explicit_limits':[source(ref) for ref in part['explicit_limit_refs']]}
    payload = {'requirement_id':root['id'], 'business_requirement_id':owner_id,
        'request_source':{k:root[k] for k in ('source_message_ref','source_start','source_end','original_text')}}
    if 'choices' in proposal:
        values=[text(c['value'],limit=128) for c in proposal['choices']]
        if len(set(values))!=len(values) or 'revise_scope' in values or any(v!=v.strip() for v in values):
            raise ContractError('necessary_scope_choices','必要范围选项值须唯一，修订选项由宿主提供。')
        payload['choices']=[dict(value=c['value'],label=text(c['label'],limit=512),**resolve(c)) for c in proposal['choices']]
        if proposal.get('multi_select'):
            if (sum(len(c['results']) for c in payload['choices'])>32
                    or len({encode(s) for c in payload['choices'] for s in c['explicit_limits']})>32):
                raise ContractError('necessary_scope_choices','多选完整范围超出原必要结果或限制上限；不得截断。')
            payload['multi_select']=True
    else:payload.update(resolve(proposal))
    choices=necessary_scope_choices(payload)
    if payload.get('multi_select'):
        _preserve_explicit_comparison_windows(root['original_text'], [
            {'results': [result for choice in choices for result in choice['results']]}])
    else:
        _preserve_explicit_comparison_windows(root['original_text'], choices)
    if any(r.get('replaces') for c in choices for r in c['results']):
        effective=load_confirmed_scope_requirements(state,load_canonical_history(loop.session_id))
        selections=([r for c in choices for r in c['results']] if payload.get('multi_select') else None)
        for results in ([selections] if selections is not None else [c['results'] for c in choices]):
            _validate_necessary_replacement_set(effective,results)
    return payload


def necessary_scope_binding_version(binding):
    # The complete change prefix is replay provenance, not a grant that an
    # unrelated object change can invalidate every decision in this business.
    return digest(encode({k:v for k,v in binding.items() if k!='business_changes'}))


def _scope_subset(container, wanted):
    """Locate a typed subset; return its full existing constraints for display."""
    def contains(actual, expected):
        return (isinstance(actual,dict) and all(k in actual and contains(actual[k],v) for k,v in expected.items())
                if isinstance(expected,dict) else actual==expected)
    if any(not set(wanted.get(k,[])).issubset(container.get(k,[])) for k in ('datasets','metrics')):return None
    if any(not contains(container.get(k),v) for k,v in wanted.items() if k not in {'datasets','metrics'}):return None
    result=deepcopy(container)
    for key in ('datasets','metrics'):
        if key in wanted:result[key]=deepcopy(wanted[key])
    if 'metrics' in result:
        for key in ('source_unit_columns','formula_unit_columns','comparison_formulas'):
            params=result.get('parameters',{})
            if key in params:params[key]={k:v for k,v in params[key].items() if k in result['metrics']}
    return result


def _need_slice(result, wanted):
    subset=_scope_subset(result['scope'],wanted)
    if subset is None:return None
    return {'need_id':result['need_id'],'owner_requirement_id':result['owner_requirement_id'],
        'current_confirmation_id':result['current_confirmation_id'],
        'source':deepcopy(result['source']),'scope':subset}


def resolve_necessary_replacement(requirements, business_id, descriptor):
    """A visible original choice and typed before, never a guessed goal graph."""
    candidates=[]
    for root in requirements:
        if root.get('lifecycle_status')!='active' or root.get('business_requirement_id')!=business_id:continue
        for result in root.get('confirmed_necessary_scope',{}).get('results',[]):
            if (result.get('owner_requirement_id')!=root['id']
                    or result.get('current_confirmation_id')!=descriptor['confirmation_id']):continue
            baseline=_need_slice(result,descriptor['scope'])
            if baseline is not None:candidates.append(baseline)
    if len(candidates)!=1:
        raise ContractError('necessary_scope_target','被替换项须是同业务仍有效的唯一原确认必要子范围；不能借旧卡、交集或相似文字定位。')
    baseline=candidates[0]
    return {**baseline,'baseline_sha256':digest(encode(baseline))}


def subtract_necessary_results(results, wanted):
    """Subtract only exact typed source/metric subsets, preserving siblings.

    An arbitrary overlapping time predicate cannot be inferred or sliced here;
    the original business transaction must reject that unresolved narrowing.
    """
    kept=[];changed=False
    for original in results:
        result=deepcopy(original);scope=result['scope']
        if _scope_subset(scope,wanted) is None:
            kept.append(result);continue
        datasets=set(scope.get('datasets',[]));selected=datasets.intersection(wanted.get('datasets',datasets))
        metrics=set(scope.get('metrics',[]));remove=set(wanted.get('metrics',metrics))
        if wanted.get('metrics') and not metrics:kept.append(result);continue
        changed=True
        if datasets-selected:
            other=deepcopy(result);other['scope']['datasets']=sorted(datasets-selected);kept.append(other)
        if metrics-remove:
            remaining=metrics-remove
            result['scope']['datasets']=sorted(selected);result['scope']['metrics']=sorted(remaining)
            parameters=result['scope'].get('parameters',{})
            for key in ('source_unit_columns','formula_unit_columns','comparison_formulas'):
                if key in parameters:parameters[key]={k:v for k,v in parameters[key].items() if k in remaining}
            kept.append(result)
    return kept,changed


def _replace_scope_source(scope, change, *, conflict):
    old, new = change['data'], change['replacement']
    if old in scope.get('datasets', ()):
        names = [new if name == old else name for name in scope['datasets']]
        if len(set(names)) != len(names):
            raise ContractError(conflict, '换源不能合并原必要项的两个来源角色。')
        scope['datasets'] = names


def _replace_scope_identity(identities, change):
    if change['data'] in identities:
        identities.pop(change['data'])
        identities[change['replacement']] = deepcopy(change['new_identity'])


def _necessary_replacement_remainder(result, before_scopes):
    """Subtract disjoint typed slices together, never in a changing ID space."""
    for index,scope in enumerate(before_scopes):
        if _scope_subset(result['scope'],scope) is None:
            raise ContractError('necessary_scope_target','被替换子范围不属于当前原必要项。')
        for prior in before_scopes[:index]:
            if (set(scope['datasets']).intersection(prior['datasets'])
                    and not (scope.get('metrics') and prior.get('metrics')
                        and not set(scope['metrics']).intersection(prior['metrics']))):
                raise ContractError('necessary_scope_overlap','不同替换子范围重叠；不能消费同一原必要部分两次。')
    remaining=[deepcopy(result)]
    for before in before_scopes:
        kept=[]
        for part in remaining:
            names=[n for n in part['scope']['datasets'] if n in before['datasets']]
            metrics=[m for m in part['scope'].get('metrics',[]) if m in before.get('metrics',part['scope'].get('metrics',[]))]
            if not names or (part['scope'].get('metrics') and not metrics):
                kept.append(part);continue
            selector={'datasets':names}
            if part['scope'].get('metrics'):selector['metrics']=metrics
            narrowed=_scope_subset(part['scope'],selector)
            pieces,changed=subtract_necessary_results([part],narrowed)
            if not changed:raise ContractError('necessary_scope_target','原必要子范围无法精确更替。')
            kept.extend(pieces)
        remaining=kept
    return remaining


def _validate_necessary_replacement_set(requirements,results):
    """Check a possible visible selection before recording any confirmation."""
    targets={r['need_id']:r for root in requirements
             for r in root.get('confirmed_necessary_scope',{}).get('results',[])
             if r['owner_requirement_id']==root['id']}
    grouped={}
    for result in results:
        if result.get('replaces'):
            before=result['replaces']
            grouped.setdefault(before['need_id'],{}).setdefault(encode(before),
                {'before':before,'results':[]})['results'].append(result)
    deltas={}
    for nid,groups in grouped.items():
        if nid not in targets:raise ContractError('necessary_scope_target','被替换原必要项已经失效。')
        groups=list(groups.values())
        kept=_necessary_replacement_remainder(targets[nid],[g['before']['scope'] for g in groups])
        deltas[nid]=len(kept)+sum(len(g['results']) for g in groups)-1
    for root in requirements:
        current=root.get('confirmed_necessary_scope',{}).get('results',[])
        if len(current)+sum(deltas.get(r['need_id'],0) for r in current)>32:
            raise ContractError('necessary_scope_choices','更替后原必要范围超过32项；不得落卡后截断或丢弃兄弟项。')


METADATA_SCOPE_AUTHORITY = 'necessary_scope_metadata_authority.v1'


def build_necessary_scope_metadata_authority(context, scope, owner, names):
    """Fresh, record-only source identities; never widen WorkspaceScope.

    The actual nonempty terminal plan, current independent C14 decision and
    source receipts jointly authorize this one metadata card. An execution
    scope with an empty allowed set never gains this alternative authority.
    """
    from types import SimpleNamespace
    from data_agent.agent.execution_scope import resolve_workspace_scope
    from data_agent.session.task_manager import task_manager
    from data_agent.agent.execution_authorization import require_tool_permission
    from data_agent.session.history import load_canonical_history
    from .turns import current_request_root
    from .facts import load_receipt_result
    from .native import OPERATION_TOOLS
    try:
        actual = resolve_workspace_scope(task_manager, context.session_id, context.project_name or '')
        if scope is None or scope != actual or actual.phase != 'synthesis':
            return None
        tasks = [t for t in task_manager.list_all(include_stale=True)
                 if t.get('session_id') == context.session_id
                 and (t.get('project_name') or '') == (context.project_name or '')
                 and t.get('plan_id') == actual.plan_id
                 and (t.get('analysis_plan_id') or t.get('step_id'))
                 and t.get('status') not in {'deleted', 'archived', 'superseded'}]
        if (not tasks or any(t.get('status') != 'completed'
                or t.get('completed_by') != 'verified_deliveries' for t in tasks)):
            return None
        state = context.analysis_state
        # A changed/malformed live method plan cannot borrow terminal tasks
        # from the previous plan. Pure validation here checks the real plan
        # digest; original receipt readers independently verify sealed plans.
        from data_agent.agent.analysis_plan_contracts import validate_analysis_plan_contract
        live_plan = state.analysis_plan or {}
        # Reuse admission's current business/producer proof. Plan-declared
        # inputs are candidates only; they cannot grant their own membership.
        plan_inputs = {name for step in live_plan.get('method_plan', [])
                       for name in step.get('dataset_inputs', [])}
        business_inputs = {root['id']: {name for name in plan_inputs
            if business_input_current(state, root, name,
                context.workspace._publication_data_identity(name))}
            for root in state.answer_requirements if root.get('request_root')
            and root.get('business_requirement_id') == root['id']}
        checked_plan = validate_analysis_plan_contract(deepcopy(live_plan),
            answer_requirements=state.answer_requirements,
            requirement_revision=live_plan.get('requirement_revision'),
            business_inputs=business_inputs)
        last_task = max(tasks, key=lambda t: int(t['id']))
        if (not checked_plan.ok or checked_plan.plan.get('id') != last_task.get('analysis_plan_id')
                or checked_plan.plan.get('plan_sha256') != last_task.get('plan_sha256')):
            return None
        # Terminal status is necessary, never sufficient. Retain exact original
        # successful step receipts/current input proof for every real stage.
        verified_tasks = {}
        for task in tasks:
            deliveries, references = set(), []
            for receipt in state.tool_receipts:
                if (receipt.get('task_id') != task['id']
                        or receipt.get('task_plan_id') != task['plan_id']
                        or receipt.get('plan_id') != task.get('analysis_plan_id')
                        or receipt.get('plan_sha256') != task.get('plan_sha256')
                        or receipt.get('step_id') != task.get('step_id')
                        or receipt.get('exploration_only') or not business_receipt_current(state, receipt)):
                    continue
                _, checked, result, binding = load_receipt_result(session_id=context.session_id,
                    receipt_id=receipt['id'], operation=receipt['tool_name'] in OPERATION_TOOLS)
                if isinstance(result, dict) and result.get('status') == 'partial':
                    return None
                deliveries.update(checked.get('required_delivery_ids', []))
                references.append({'receipt_id': checked['id'], 'detail_ref': deepcopy(checked['detail_ref']),
                                   'result_sha256': binding['result_sha256']})
            if not references or not set(task.get('required_delivery_ids', [])).issubset(deliveries):
                return None
            verified_tasks[str(task['id'])] = sorted(references, key=lambda item: item['receipt_id'])
        history = load_canonical_history(context.session_id)
        root = current_request_root(state, history.messages)
        if (root is None or owner.get('lifecycle_status') != 'active'
                or owner['id'] not in selected_business_owners(state, [root['id']])
                or not set(names).issubset(owner.get('source_data_identities', {}))):
            return None
        # The original owner checks the actual canonical C14 originals and
        # unchanged tool contract. No classifier, cached success or new call.
        require_tool_permission(SimpleNamespace(session_id=context.session_id, context=context), 'ask_user_question', {})
        sources = {}
        for name in names:
            identity = owner['source_data_identities'][name]
            if (not context.workspace._receipt_identity_matches(name, identity)
                    or not context.workspace._publication_persisted_identity_matches(name, identity)):
                return None
            matches = []
            for receipt in state.tool_receipts:
                if (receipt.get('data_identities', {}).get(name) != identity
                        or not receipt.get('plan_id') or not receipt.get('step_id')
                        or receipt.get('exploration_only') or not business_receipt_current(state, receipt)):
                    continue
                by_id = {r['id']: r for r in state.answer_requirements}
                if not any(by_id.get(rid, {}).get('business_requirement_id', rid) == owner['id']
                           for rid in receipt.get('requirement_ids', [])):
                    continue
                _, checked, _, binding = load_receipt_result(session_id=context.session_id,
                    receipt_id=receipt['id'], operation=receipt['tool_name'] in OPERATION_TOOLS)
                if binding['data_identities'].get(name) != identity:
                    continue
                matches.append({'receipt_id': checked['id'], 'detail_ref': deepcopy(checked['detail_ref']),
                                'result_sha256': binding['result_sha256']})
            if not matches:
                return None
            # All original matching receipts are recorded in stable identity
            # order; a later read does not pick a newer/first arbitrary proof.
            sources[name] = sorted(matches, key=lambda item: item['receipt_id'])
        closure = [{k: deepcopy(t.get(k)) for k in ('id', 'plan_id', 'analysis_plan_id', 'plan_sha256',
            'step_id', 'requirement_ids', 'required_delivery_ids', 'dataset_inputs',
            'status', 'completed_by', 'completed_at')} for t in sorted(tasks, key=lambda t: int(t['id']))]
        return {'schema': METADATA_SCOPE_AUTHORITY, 'request_id': root['source_message_ref'],
            'business_requirement_id': owner['id'], 'plan_id': actual.plan_id,
            'task_closure_sha256': digest(encode({'tasks': closure, 'receipts': verified_tasks})), 'scope_sha256': actual.fingerprint,
            'authorization_sha256': digest(encode(root['execution_authorization'])),
            'source_receipts': sources}
    except (ValueError, OSError, KeyError, TypeError, PermissionError):
        return None


def _validate_metadata_scope_authority(authority, payload, objects):
    """Pure historical shape, not current authorization or a new need grant."""
    fields(authority, {'schema', 'request_id', 'business_requirement_id', 'plan_id',
        'task_closure_sha256', 'scope_sha256', 'authorization_sha256', 'source_receipts'})
    if (authority['schema'] != METADATA_SCOPE_AUTHORITY
            or authority['request_id'] != payload['request_source']['source_message_ref']
            or authority['business_requirement_id'] != payload['business_requirement_id']
            or set(authority['source_receipts']) != set(objects)):
        raise ContractError('necessary_scope_authority', '原元数据范围许可身份不可核。')
    for key in ('plan_id', 'task_closure_sha256', 'scope_sha256', 'authorization_sha256'):
        text(authority[key])
    for receipts in authority['source_receipts'].values():
        if not isinstance(receipts, list) or not receipts or len(receipts) > 2048:
            raise ContractError('necessary_scope_authority', '原元数据许可缺少有界真实回执。')
        for receipt in receipts:
            fields(receipt, {'receipt_id', 'detail_ref', 'result_sha256'})
            fields(receipt['detail_ref'], {'path', 'sha256'})
            for value in (receipt['receipt_id'], receipt['result_sha256'],
                          receipt['detail_ref']['path'], receipt['detail_ref']['sha256']):
                text(value)


def necessary_scope_binding(context, scope, payload, *, history=None, current_request=True, choices=None,
                            metadata_authority=None, allow_metadata=True, record_only_resume=False):
    """Freeze original request or selected-business ownership and read proof."""
    from data_agent.session.history import load_canonical_history
    from .turns import current_request_root
    history = history or load_canonical_history(context.session_id)
    state = context.analysis_state
    by_id = {r['id']:r for r in state.answer_requirements}
    root = by_id.get(payload['requirement_id'])
    owner,request_owned=_necessary_scope_owner(state,root,payload['business_requirement_id'])
    current=current_request_root(state,history.messages) if current_request else root
    continuing=(not request_owned and current is not None
                and current.get('business_request',{}).get('action')=='continue_analysis'
                and current.get('business_requirement_id')==payload['business_requirement_id'])
    if (root is None or owner is None
            or (current_request and (current is None or (current!=root and not continuing)
                or (not request_owned and owner['id'] not in selected_business_owners(state,[current['id']]))))):
        return None
    if any(root.get(k) != value for k,value in payload['request_source'].items()):return None
    choices=necessary_scope_choices(payload) if choices is None else choices
    for source in [payload['request_source'],*[r['source'] for c in choices for r in c['results']],
                   *[s for c in choices for s in c['explicit_limits']]]:
        original = _source(history,source['source_message_ref'])
        a,b=source['source_start'],source['source_end']
        if (source['source_message_ref'] != root['source_message_ref'] or type(a) is not int
                or type(b) is not int or not 0<=a<b<=len(original) or original[a:b]!=source['original_text']):return None
    names = sorted({n for c in choices for result in c['results'] for n in result['scope'].get('datasets',[])})
    # Request-owned cards freeze only currently permission-visible real
    # source metadata. They do not copy a previous business's identity map.
    expected=(context.workspace._publication_source_identities() if request_owned
              else owner.get('source_data_identities',{}))
    if scope is None or scope.phase == 'error' or not set(names).issubset(expected):return None
    authority = None
    raw_visible = scope.phase == 'legacy' or set(names).issubset(scope.allowed_datasets)
    # The typed resume validator has already proved the original record-only
    # action and persisted identities. This leaves the live read scope intact.
    if metadata_authority is not None or (not raw_visible and not record_only_resume):
        # Only a fresh marked basis may use this explicit metadata alternative.
        # Unmarked old cards must never be upgraded by a new replay/current read.
        if request_owned or not allow_metadata:return None
        authority = build_necessary_scope_metadata_authority(context, scope, owner, names)
        if authority is None or (metadata_authority is not None and authority != metadata_authority):return None
    objects = {n:context.workspace._publication_data_identity(n) for n in names}
    if any(not i.get('version_id') or not i.get('fingerprint')
           or not context.workspace._receipt_identity_matches(n,expected[n]) for n,i in objects.items()):return None
    binding = {'session_id':context.session_id, 'project_name':context.project_name or '',
        'proposal_sha256':digest(encode(payload)), 'objects':objects,
        'business_changes':deepcopy(owner.get('business_changes',[]))}
    if authority is not None:binding['metadata_authority'] = authority
    return binding


def confirmed_scope_requirements(state, history, records, *, resolution_order=None):
    """Pure view of original requirements from durable, exact user choices.

    The record-only action and this projection avoid a second state write or an
    inferred cross-store transaction. Cached fields never authorize anything.
    """
    from data_agent.agent.confirmation.models import ConfirmationStatus
    staged = deepcopy(state.answer_requirements)
    for requirement in staged:
        if requirement.pop('confirmed_necessary_scope',None) is not None:
            # A cached projection has no independent authority. Rebuild its
            # derived denominator only from the durable original user choice.
            requirement.pop('necessary_deliveries',None)
        requirement.pop('necessary_delivery_refs',None)
    by_id = {r['id']:r for r in staged}
    chosen = {};groups={}
    for record in records:
        if (record.source != 'host_necessary_scope.v1' or record.status != ConfirmationStatus.RESOLVED
                or not record.response_id
                or record.resolution_action != 'record_confirmation_answer'):continue
        if record.spec_version!=NECESSARY_SCOPE_SPEC:
            raise ContractError('necessary_scope_protocol','旧范围确认只供查阅，不能按新范围协议继续。')
        payload = record.resolution_params.get('necessary_scope',{})
        selected=selected_necessary_scope_choices(payload,record)
        if not selected:continue
        binding = record.resolution_params.get('necessary_scope_binding',{})
        if (record.session_id != state.session_id or binding.get('session_id') != state.session_id
                or necessary_scope_binding_version(binding) != record.data_version
                or digest(encode(payload)) != binding.get('proposal_sha256')):
            raise ContractError('necessary_scope_identity','原范围确认身份不可核。')
        if 'metadata_authority' in binding:
            _validate_metadata_scope_authority(binding['metadata_authority'], payload, binding['objects'])
        root=by_id.get(payload.get('requirement_id'))
        owner,request_owned=_necessary_scope_owner(state,root,payload.get('business_requirement_id'))
        if owner is None:continue
        if any(root.get(k)!=v for k,v in payload['request_source'].items()):
            raise ContractError('necessary_scope_origin','原范围确认与规范原请求不一致。')
        for source in [payload['request_source'],*[r['source'] for c in selected for r in c['results']],
                       *[s for c in selected for s in c['explicit_limits']]]:
            original=_source(history,source['source_message_ref'])
            if original[source['source_start']:source['source_end']]!=source['original_text']:
                raise ContractError('necessary_scope_origin','原范围确认的原文字节不可核。')
        if root['id'] in chosen and chosen[root['id']] != binding['proposal_sha256']:
            raise ContractError('necessary_scope_conflict','同一原请求有冲突的已确认必要范围。')
        chosen[root['id']]=binding['proposal_sha256']
        changes=owner.get('business_changes',[]);prefix=binding.get('business_changes',[])
        if changes[:len(prefix)]!=prefix:
            raise ContractError('necessary_scope_business','原业务变更历史与范围确认不一致。')
        if any(r.get('replaces') for c in selected for r in c['results']) and (
                resolution_order is None or record.confirmation_id not in resolution_order):
            raise ContractError('necessary_scope_order','范围替换需要原RESOLVED事件的确切次序。')
        position=(resolution_order or {}).get(record.confirmation_id,len(groups))
        groups.setdefault(owner['id'],[]).append((len(prefix),position,record,payload,binding,selected))

    # Local variables rebuild the existing requirements. They are not another
    # stored goal graph, completion state, or approval ledger.
    goals={};views={}
    def need_id(*seed):return 'need_'+digest(encode(seed)).removeprefix('sha256:')[:24]
    def propagate(old_id,new_ids):
        for view in views.values():
            if old_id in view['ids']:
                index=view['ids'].index(old_id)
                view['ids'][index:index+1]=list(dict.fromkeys(new_ids))
    def apply_change(change, business):
        for nid,goal in list(goals.items()):
            owner=by_id[goal['owner']]
            if owner.get('business_requirement_id',owner['id'])!=business:continue
            if change.get('operation')=='replace_source':
                _replace_scope_source(goal['result']['scope'], change, conflict='necessary_scope_source_roles')
                _replace_scope_identity(goal['identities'], change)
            elif change.get('operation')=='withdraw' and change.get('scope') and not change.get('source_request'):
                kept,changed=subtract_necessary_results([goal['result']],change['scope'])
                if not changed:continue
                del goals[nid];ids=[]
                for index,result in enumerate(kept):
                    kept_id=nid if index==0 else need_id(nid,'remaining',result['scope'])
                    goals[kept_id]={**deepcopy(goal),'result':result};ids.append(kept_id)
                propagate(nid,ids)

    for business,decisions in groups.items():
        changes=by_id[business].get('business_changes',[]);stage=0
        for prefix,_,record,payload,binding,selected in sorted(decisions,key=lambda d:(d[0],d[1])):
            for change in changes[stage:prefix]:apply_change(change,business)
            stage=prefix
            rid=payload['requirement_id']
            views[rid]={'ids':[], 'base':{**{k:deepcopy(payload[k]) for k in
                ('requirement_id','business_requirement_id','request_source')},
                'confirmation_id':record.confirmation_id,'response_id':record.response_id,
                'explicit_limits':list({encode(s):deepcopy(s) for c in selected for s in c['explicit_limits']}.values()),
                'scope_changes':[]}}
            selected_values={c['value'] for c in selected};replacements={}
            for choice in choices_for_record(payload):
                if choice['value'] not in selected_values:continue
                for index,result in enumerate(choice['results']):
                    result=deepcopy(result)
                    replacement=result.pop('replaces',None)
                    if replacement:
                        key=encode(replacement)
                        replacements.setdefault(key,{'before':replacement,'results':[]})['results'].append(result)
                    else:
                        nid=need_id(rid,record.confirmation_id,choice['value'],index)
                        goals[nid]={'owner':rid,'result':result,'confirmation_id':record.confirmation_id,
                            'response_id':record.response_id,'identities':deepcopy(binding['objects'])}
                        views[rid]['ids'].append(nid)
            by_need={}
            for group in replacements.values():
                by_need.setdefault(group['before']['need_id'],[]).append(group)
            for nid,groups in by_need.items():
                goal=goals.get(nid)
                for group in groups:
                    before=group['before']
                    if goal is None or goal['owner']!=before['owner_requirement_id']:
                        raise ContractError('necessary_scope_target','被替换原必要项已撤回或改变。')
                    current=_need_slice({**goal['result'],'need_id':nid,'owner_requirement_id':goal['owner'],
                        'current_confirmation_id':goal['confirmation_id']},before['scope'])
                    if current is None or digest(encode(current))!=before['baseline_sha256']:
                        raise ContractError('necessary_scope_target','被替换原必要子范围不再等于冻结before。')
                kept=_necessary_replacement_remainder(goal['result'],[g['before']['scope'] for g in groups])
                del goals[nid];remaining=[]
                for index,result in enumerate(kept):
                    kept_id=nid if index==0 else need_id(nid,'remaining',result['scope'])
                    goals[kept_id]={**deepcopy(goal),'result':result};remaining.append(kept_id)
                new_ids=[]
                for group in groups:
                    for index,result in enumerate(group['results']):
                        changed_id=(nid if not kept and not new_ids else
                            need_id(nid,'change',record.confirmation_id,group['before']['scope'],index))
                        goals[changed_id]={'owner':goal['owner'],'result':result,'confirmation_id':record.confirmation_id,
                            'response_id':record.response_id,'identities':deepcopy(binding['objects'])}
                        new_ids.append(changed_id)
                propagate(nid,remaining+new_ids)
                views[rid]['ids'].extend(new_ids)
                for group in groups:
                    change={'confirmation_id':record.confirmation_id,'response_id':record.response_id,
                        'request_source':deepcopy(payload['request_source']),'before':deepcopy(group['before']['scope']),
                        'after':[deepcopy(r['scope']) for r in group['results']]}
                    views[goal['owner']]['base']['scope_changes'].append(change)
        for change in changes[stage:]:apply_change(change,business)

    for rid,view in views.items():
        root=by_id[rid];ids=list(dict.fromkeys(view['ids']))
        results=[];identities={};owned=[];refs=[]
        for nid in ids:
            if nid not in goals:raise ContractError('necessary_scope_reference','必要项引用悬空。')
            goal=goals[nid]
            result={**deepcopy(goal['result']),'need_id':nid,'owner_requirement_id':goal['owner'],
                    'current_confirmation_id':goal['confirmation_id']}
            results.append(result)
            names=set(result['scope'].get('datasets',[]))
            identities.update({n:deepcopy(i) for n,i in goal['identities'].items() if n in names})
            delivery = confirmed_delivery(result)
            if delivery:
                if goal['owner']==rid:
                    owned.append(delivery)
                else:refs.append(nid)
        root['confirmed_necessary_scope']={**view['base'],'results':results}
        root['necessary_deliveries']=owned;root['necessary_delivery_refs']=refs
        root['source_data_identities']=identities
        names=sorted({n for r in results for n in r['scope'].get('datasets',[])})
        if names:root['business_scope']={**root.get('business_scope',{}),'datasets':names}
    return staged


def confirmed_delivery(result):
    """Project the result selected on the durable original card."""
    scope = result['scope']
    if 'quantity' in scope:
        kind = 'measurement'
    elif (scope.get('datasets') and scope.get('metrics')
          and {'period_a', 'period_b'} <= scope.get('parameters', {}).keys()):
        kind = 'table'
        scope = {**scope, 'parameters':{**scope['parameters'], 'comparison_output':'comparison'}}
    else:
        return None
    return {'id':result['need_id'], 'requirement_id':result['owner_requirement_id'],
            'kind':kind, 'label':result['meaning'], 'scope':scope}


def choices_for_record(payload):
    """Stable original choice/result positions, independent of later selection."""
    return necessary_scope_choices(payload)


def load_confirmed_scope_requirements(state, history, *, exclude_confirmation_id=None, confirmation_records=None):
    if confirmation_records is None:
        from data_agent.agent.confirmation.store import ConfirmationStore
        from data_agent.config import get_config
        confirmation_records = ConfirmationStore(get_config().sessions_resolved, state.session_id).read_only()
    loaded = confirmation_records
    if loaded.integrity_status!='ok':
        raise ContractError('necessary_scope_store','原确认记录完整性不可核；不能推定必要范围已确认。')
    order={event.confirmation_id:index for index,event_id in enumerate(loaded.event_ids)
        for event in [loaded.events_by_id[event_id]] if event.event_type=='resolved'}
    records=[r for r in loaded.records.values() if r.confirmation_id!=exclude_confirmation_id]
    effective=confirmed_scope_requirements(state,history,records,resolution_order=order)
    return _project_scope_amendments(state,history,effective,records,order)


def validate_confirmed_necessary_scope(value):
    from .deliveries import validate_business_scope
    fields(value,{'requirement_id','business_requirement_id','request_source','results','explicit_limits',
                  'confirmation_id','response_id','scope_changes'})
    for key in ('requirement_id','business_requirement_id','confirmation_id','response_id'):text(value[key])
    if not isinstance(value['results'],list) or len(value['results'])>32:
        raise ContractError('necessary_scope_shape','已确认必要结果必须有界。')
    if not isinstance(value['explicit_limits'],list) or len(value['explicit_limits'])>32:
        raise ContractError('necessary_scope_shape','已确认明确限制必须有界。')
    sources=[value['request_source'],*value['explicit_limits']]
    need_ids=set()
    for result in value['results']:
        fields(result,{'source','meaning','scope','need_id','owner_requirement_id','current_confirmation_id'})
        text(result['meaning'],limit=512)
        for key in ('need_id','owner_requirement_id','current_confirmation_id'):text(result[key],limit=128)
        if result['need_id'] in need_ids:
            raise ContractError('necessary_scope_shape','同一范围投影不能重复必要项身份。')
        need_ids.add(result['need_id'])
        validate_business_scope(result['scope']);sources.append(result['source'])
    if not isinstance(value['scope_changes'],list):
        raise ContractError('necessary_scope_shape','范围变更必须保留原确认的有序记录。')
    for change in value['scope_changes']:
        fields(change,{'confirmation_id','response_id','request_source','before','after'})
        for key in ('confirmation_id','response_id'):text(change[key],limit=128)
        validate_business_scope(change['before'])
        if not isinstance(change['after'],list) or not 1<=len(change['after'])<=32:
            raise ContractError('necessary_scope_shape','范围变更必须保留完整有界的新必要结果。')
        for scope in change['after']:validate_business_scope(scope)
        sources.append(change['request_source'])
    for source in sources:
        fields(source,{'source_message_ref','source_start','source_end','original_text'})
        text(source['source_message_ref']);text(source['original_text'],limit=128000)
        if (type(source['source_start']) is not int or type(source['source_end']) is not int
                or not 0<=source['source_start']<source['source_end']
                or source['source_end']-source['source_start']!=len(source['original_text'])):
            raise ContractError('necessary_scope_shape','已确认范围原文位置无效。')


def update_requirements(state, snapshot, source_message_ref, changes, *, expected_revision):
    if type(expected_revision) is not int or expected_revision != state.requirement_revision:
        raise ContractError("requirement_revision", "需求 revision 已变化。")
    content = _source(snapshot, source_message_ref)
    if not isinstance(changes, list) or len(changes) > 128:
        raise ContractError("requirement_changes", "需求变更必须为有界列表。")
    staged = deepcopy(state.answer_requirements)
    if any(not isinstance(r, dict) or r.get("origin") != ORIGIN for r in staged):
        raise ContractError("legacy_requirements", "旧需求协议不能继续运行，请新建会话。")
    original = encode(staged)
    ids, touched = [], set()
    for proposal in changes:
        fields(proposal, {"op", "start", "end", "kind"}, {"target_id","business_scope","source_answer_id","presentation_style","presentation_role","presentation_scope","purposes","change_axis"})
        op, start, end, kind = (proposal[k] for k in ("op", "start", "end", "kind"))
        if op == "replace":
            axis = proposal.get("change_axis")
            if axis not in {"goal", "source", "presentation"} or (kind == "presentation") != (axis == "presentation"):
                raise ContractError("requirement_change_axis", "替换必须明确目标、来源或表达轴，且与目标类型相容。")
        elif "change_axis" in proposal:
            raise ContractError("requirement_change_axis", "只有replace可以声明change_axis。")
        if (not isinstance(op,str) or op not in {"add", "replace", "withdraw", "reuse"}
                or not isinstance(kind,str) or kind not in KINDS
                or type(start) is not int or type(end) is not int or not 0 <= start < end <= len(content)):
            raise ContractError("requirement_change", "需求操作、类型或原文范围无效。")
        if "source_answer_id" in proposal: text(proposal["source_answer_id"],limit=128)
        scope_issue=None
        if "business_scope" in proposal:
            from .deliveries import validate_business_scope
            try: validate_business_scope(proposal["business_scope"])
            except (ContractError,TypeError) as exc:
                if op!="add" or any(p.get("op","add")!="add" for p in changes):
                    raise ContractError("unresolved_business_scope", str(exc)) from exc
                scope_issue={"code":"unresolved_business_scope","field":"business_scope","reason":str(exc),"proposal":deepcopy(proposal["business_scope"]),"proposal_sha256":digest(encode(proposal["business_scope"]))}
        if "presentation_style" in proposal and proposal["presentation_style"] not in {"business","analyst","manager","plain","technical"}:
            raise ContractError("requirement_style", "表达偏好无效。")
        if "presentation_role" in proposal and (kind!="presentation" or proposal["presentation_role"] not in {"style","delivery","explanation","constraint"}):
            raise ContractError("requirement_role", "表达需求职责无效。")
        if proposal.get("presentation_role") == "constraint" and any(k in proposal for k in (
                "business_scope", "purposes", "source_answer_id", "presentation_style", "presentation_scope")):
            raise ContractError("constraint_binding", "全篇约束不能引入事实、开放片段或原答案交付绑定。")
        if "presentation_scope" in proposal and (
                kind != "presentation" or proposal.get("presentation_role") != "style"
                or not proposal.get("presentation_style")
                or not isinstance(proposal["presentation_scope"], str)
                or proposal["presentation_scope"] not in {"turn", "session"}):
            raise ContractError("requirement_presentation_scope", "表达偏好生效范围无效。")
        if "purposes" in proposal:
            purposes=proposal["purposes"]
            if not isinstance(purposes,list) or not 1<=len(purposes)<=4 or any(not isinstance(v,str) or v not in {"knowledge","interpretation","limitation","conditional_action"} for v in purposes) or len(set(purposes))!=len(purposes):
                raise ContractError("requirement_purposes", "交付用途无效。")
        span = text(content[start:end])
        source = {"source_message_ref":source_message_ref,"source_start":start,"source_end":end}
        temporary_override = False
        if op != "add":
            target = proposal.get("target_id")
            found = [r for r in staged if r["id"] == target and r["lifecycle_status"] == "active"]
            if len(found) != 1 or target in touched:
                raise ContractError("requirement_target", "需求目标未知、已撤回或在同批重复修改。")
            touched.add(target)
            if op == "replace" and kind != found[0]["semantic_kind"]:
                raise ContractError("requirement_change_axis", "表达替换不能撤回业务目标；替换须保持目标类型。")
            if op == "reuse":
                if kind != found[0]["semantic_kind"] or set(proposal) - {"op", "start", "end", "kind", "target_id"}:
                    raise ContractError("requirement_reuse", "等价复用必须引用同类原目标，不能改变执行范围或身份。")
                reference = dict(source, original_text=span, source_history_revision=snapshot.revision, source_history_digest=snapshot.sha256)
                references = found[0].setdefault("continuation_refs", [])
                if reference not in references:
                    references.append(reference)
                ids.append(target)
                continue
            temporary_override = (op == "replace" and kind == "presentation"
                and proposal.get("presentation_role") == "style" and proposal.get("presentation_style")
                and proposal.get("presentation_scope", "turn") == "turn"
                and found[0].get("presentation_role") == "style"
                and found[0].get("presentation_scope", "session") == "session")
            if not temporary_override:
                found[0].update(lifecycle_status="withdrawn",retired_by=source)
        elif "target_id" in proposal:
            raise ContractError("requirement_target", "新增需求不能携带替换目标。")
        if op == "withdraw":
            continue
        rid = "rq_" + hashlib.sha256(encode([state.session_id,source_message_ref,start,end,kind]).encode()).hexdigest()[:20]
        existing = [r for r in staged if r["id"] == rid]
        if existing:
            if existing[0]["lifecycle_status"] != "active":
                raise ContractError("requirement_revival", "旧输入不能复活已撤回需求。")
        else:
            staged.append(dict(id=rid,original_text=span,semantic_kind=kind,lifecycle_status="active",origin=ORIGIN,
                               business_scope={},source_history_revision=snapshot.revision,source_history_digest=snapshot.sha256,**source))
        if "business_scope" in proposal:
            req=next(r for r in staged if r["id"]==rid)
            if scope_issue: req["scope_issue"]=scope_issue
            else: req["business_scope"]=deepcopy(proposal["business_scope"])
        if "source_answer_id" in proposal: next(r for r in staged if r["id"]==rid)["source_answer_id"]=proposal["source_answer_id"]
        req=next(r for r in staged if r["id"]==rid)
        if op=="replace" and proposal["change_axis"]=="source" and not temporary_override:
            req["source_binding"]={"status":"pending","replaces_requirement_id":target}
        for key in ("presentation_style","presentation_role","presentation_scope","purposes"):
            if key in proposal: req[key]=deepcopy(proposal[key])
        if req.get("presentation_role")=="style" and req.get("presentation_style"):
            # New unspecified preferences belong only to their source request.
            # Missing scope in historical records retains its original semantics.
            req.setdefault("presentation_scope", "turn")
            for prior in staged:
                same_scope = (prior.get("presentation_scope", "session") == req["presentation_scope"]
                    and (req["presentation_scope"] == "session" or prior.get("source_message_ref") == source_message_ref))
                if prior["id"]!=rid and prior.get("presentation_role")=="style" and prior.get("presentation_style") and prior["lifecycle_status"]=="active" and same_scope:
                    prior.update(lifecycle_status="withdrawn",retired_by=source)

        ids.append(rid)
    # History retains retired obligations; the current snapshot and each
    # change batch have their own bounds. History length is not a turn budget.
    if encode(staged) != original:
        state.answer_requirements = staged
        state.requirement_revision += 1
    return ids


def project_requirements(state, snapshot, bindings):
    _history(snapshot)
    if not isinstance(bindings, dict) or set(bindings) - {r.get("id") for r in state.answer_requirements}:
        raise ContractError("requirement_binding", "绑定包含未知需求。")
    result = []
    for req in state.answer_requirements:
        if req.get("origin") != ORIGIN:
            raise ContractError("legacy_requirements", "旧需求不转换为当前运行协议。")
        binding = deepcopy(bindings.get(req["id"], {}))
        fields(binding, set(), {"claim_ids","context_claim_ids","product_claim_ids","product_artifact_ids","product_effect_ids","direct_product_refs","display_product_refs","artifact_ids","effect_ids","open_purposes","gap","gap_context","pending_deliveries","uncovered_request_spans"})
        try:
            source = _source(snapshot, req["source_message_ref"])
            if source[req["source_start"]:req["source_end"]] != req["original_text"]:
                raise ContractError("requirement_origin", "需求原文身份已改变。")
            for ref in req.get("continuation_refs", []):
                if _source(snapshot, ref["source_message_ref"])[ref["source_start"]:ref["source_end"]] != ref["original_text"]:
                    raise ContractError("requirement_origin", "续问复用的原文身份已改变。")
        except (ContractError,OSError,KeyError,TypeError,ValueError):
            result.append(dict(id=req["id"],text=req["original_text"],source_turn=req["source_message_ref"],
                claim_ids=[],artifact_ids=[],open_purposes=[],withdrawn=req["lifecycle_status"] == "withdrawn",
                gap={"status":"evidence_insufficient","reason":"无法在当前规范历史核实该需求的唯一原文来源。"}))
            continue
        if req.get("scope_issue"):
            result.append(dict(id=req["id"],text=req["original_text"],source_turn=req["source_message_ref"],claim_ids=[],artifact_ids=[],open_purposes=[],withdrawn=req["lifecycle_status"]=="withdrawn",gap={"status":"failed","reason":"unresolved_business_scope: "+req["scope_issue"]["reason"]}))
            continue
        if req.get("presentation_role") == "constraint":
            if binding: raise ContractError("constraint_binding", "全篇约束没有独立交付绑定。")
            result.append(dict(id=req["id"],text=req["original_text"],source_turn=req["source_message_ref"],
                source_request=source,claim_ids=[],artifact_ids=[],open_purposes=[],gap=None,
                withdrawn=req["lifecycle_status"]=="withdrawn",answer_constraint=True))
            continue
        purposes = binding.get("open_purposes", [])
        if not binding and req["semantic_kind"] == "knowledge": purposes = ["knowledge"]
        if not binding and req["semantic_kind"] in {"presentation", "conditional_action"} and req.get('presentation_role')!='style':
            purposes = ["interpretation" if req["semantic_kind"] == "presentation" else "conditional_action"]
        gap = binding.get("gap")
        is_style = req.get('presentation_role')=='style'
        if not (req.get('request_root') or is_style or binding.get("claim_ids") or binding.get("artifact_ids") or binding.get("effect_ids") or binding.get("context_claim_ids") or purposes or gap):
            gap = ({"status":"evidence_insufficient","reason":"该判断尚无对应的当前可核证据。"} if req["semantic_kind"]=="gap"
                   else {"status":"not_computed","reason":"该需求尚无对应的成功计算或宿主交付绑定。"})
        projected=dict(id=req["id"],text=req["original_text"],source_turn=req["source_message_ref"],
            source_request=source,
            claim_ids=binding.get("claim_ids",[]),context_claim_ids=binding.get("context_claim_ids",[]),artifact_ids=binding.get("artifact_ids",[]),effect_ids=binding.get("effect_ids",[]),open_purposes=purposes,
            gap=gap,withdrawn=req["lifecycle_status"] == "withdrawn")
        # Project the original denominator, never reconstruct it from matched
        # products or a producer's current declarations/progress.
        if req.get('necessary_deliveries'):
            projected['required_delivery_contracts'] = [{key: deepcopy(delivery[key])
                for key in ('id','requirement_id','kind','label','scope')}
                for delivery in req['necessary_deliveries']]
        if req.get('necessary_delivery_refs'):
            projected['required_delivery_refs'] = deepcopy(req['necessary_delivery_refs'])
        business_id=req.get('business_requirement_id')
        transition=req.get('business_request')
        if transition:
            projected['business_request']=deepcopy(transition)
            if transition['action'] in {'replace_current_analysis_source','withdraw_current_analysis'}:
                projected['required_business_effects']=[deepcopy(transition)]
        if req.get('business_continuation'):
            projected['business_continuation'] = {key: deepcopy(value)
                for key, value in req['business_continuation'].items() if key != 'measurement_binding'}
        if req.get('request_root') and business_id:
            business=next((r for r in state.answer_requirements if r['id']==business_id),None)
            if business:
                originals=[business['original_text']]
                for change in business.get('business_changes',[]):
                    originals.append(_source(snapshot,change['source_message_ref']))
                if req['id']!=business_id:originals.append(source)
                projected['business_context']={'original_request':business['original_text'],
                    'owner_id':business['id'],
                    'source_data_identities':deepcopy(business.get('source_data_identities', {})),
                    'effective_changes':list(dict.fromkeys(originals[1:-1] if req['id']!=business_id else originals[1:])),
                    'current_request':source,
                    'hypothesis_sets':[{k:deepcopy(ref[k]) for k in ('id','dataset','sha256','source_data_identity')}
                        for ref in state.hypothesis_sets if ref.get('business_requirement_id')==business_id],
                    'source_changes':[deepcopy(change) for change in business.get('business_changes',[])
                        if change.get('operation')=='replace_source']}
                if req.get('recorded_scope_amendments'):
                    projected['business_context']['scope_amendments']=deepcopy(req['recorded_scope_amendments'])
                # This is provenance, not a semantic choice or an active-pointer
                # guess. The current first producer cannot erase prior tasks.
                projected['business_context']['prior_tasks']=[{
                    'original_request':r['original_text'],'source_message_ref':r['source_message_ref'],
                    'source_data_identities':deepcopy(r.get('source_data_identities',{}))}
                    for r in getattr(state,'business_roots',state.answer_requirements)
                    if r.get('request_root') and r.get('business_requirement_id')==r['id']
                    and r.get('lifecycle_status')=='active' and r['source_message_ref']!=req['source_message_ref']]
        if req.get('request_root'): projected['request_root'] = True
        if not req.get('request_root') and req.get('response_projection'):
            projected['response_projection'] = deepcopy(req['response_projection'])
        if req.get('confirmed_necessary_scope'):
            projected['necessary_scope']=deepcopy(req['confirmed_necessary_scope'])
        for key in ('product_claim_ids','product_artifact_ids','product_effect_ids','direct_product_refs','gap_context'):
            if binding.get(key):projected[key] = binding[key]
        if 'display_product_refs' in binding:
            projected['display_product_refs'] = binding['display_product_refs']
        for key in ('pending_deliveries', 'uncovered_request_spans'):
            if binding.get(key):
                projected[key] = binding[key]
        if is_style:
            projected['answer_style']={'style':req.get('presentation_style','plain'),
                'scope':req.get('presentation_scope','turn'),
                'source_requirement_ids':[r['requirement_id'] for r in req.get('context_sources',[])]}
            if req.get('source_answer_id'): projected['answer_style']['source_answer_id']=req['source_answer_id']
        result.append(projected)
    return result


def resolve_confirmation(current_request):
    """Read a durable choice against a fresh host-built request, not model text."""
    from data_agent.agent.context import get_current_context
    from data_agent.agent.confirmation.models import ConfirmationRequest, ConfirmationStatus, AnswerMode
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.confirmation.decision import DECISION_KINDS
    from data_agent.config import get_config
    ctx = get_current_context()
    if (not isinstance(current_request, ConfirmationRequest) or ctx is None
            or current_request.session_id != ctx.session_id or not current_request.data_version or not current_request.spec_version):
        raise ContractError("confirmation_context", "确认没有当前宿主请求和精确范围版本。")
    loaded = ConfirmationStore(get_config().sessions_resolved, ctx.session_id).read_only()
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
    return {"confirmation_id":record.confirmation_id,"response_id":record.response_id,"session_id":record.session_id,
            "decision_key":record.decision_key,"data_version":record.data_version,"spec_version":record.spec_version,
            "response":record.response,"record_version":record.version}


def business_task_binding(context, *, unfinished=False, data=None):
    """Fresh original task/versions for host-produced business choice cards."""
    from data_agent.session.history import load_canonical_history
    from .runtime import read_answer
    state=context.analysis_state
    history=load_canonical_history(context.session_id)
    outcomes={}
    if unfinished:
        for reference in state.accepted_answers:
            answer=read_answer(context.session_id,reference)
            outcomes.update({r['requirement_id']:r['status'] for r in answer['requirement_outcomes']})
    def has_unfinished_member(business):
        # The original root may remain completed while a real continuation
        # adds an unfulfilled duty. Never downgrade that original outcome or
        # mix an unbound new request into another business's choice card.
        members=[r for r in state.answer_requirements if r.get('lifecycle_status')=='active'
            and (r['id']==business['id'] or r.get('business_requirement_id')==business['id'])]
        return any(outcomes.get(r['id']) not in {'answered','withdrawn'} for r in members)
    roots=[r for r in state.answer_requirements if r.get('request_root') and r.get('lifecycle_status')=='active'
        and r.get('business_requirement_id')==r['id'] and (not unfinished or has_unfinished_member(r))]
    if data is not None:
        roots=[r for r in roots if any(m.get('lifecycle_status')=='active'
            and m.get('business_requirement_id')==r['id']
            and data in target_datasets(m) for m in state.answer_requirements)]
    for root in roots:
        original=_source(history,root['source_message_ref'])
        if original[root['source_start']:root['source_end']]!=root['original_text']:
            raise ContractError('business_origin','原业务任务的规范原文不可核。')
    return {'session_id':context.session_id,'unfinished':unfinished,**({'data':data} if data is not None else {}),'task_ids':sorted(r['id'] for r in roots),
        'tasks':[{k:deepcopy(r.get(k)) for k in ('id','original_text','source_message_ref','source_data_identities','business_changes')}
            for r in sorted(roots,key=lambda r:r['id'])],
        'sources':{n:context.workspace._publication_data_identity(n) for n in sorted({n for r in roots for n in target_datasets(r)})}}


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


def record_execution_targets(state, history, workspace, payload):
    """Bind existing delivery IDs to freshly verified host catalogue IDs."""
    from .deliveries import catalogue, matches
    from .runtime import collect_products
    fields(payload,{"requirement_revision","bindings"})
    if type(payload["requirement_revision"]) is not int or payload["requirement_revision"]!=state.requirement_revision:
        raise ContractError("requirement_revision","需求版本已变化。")
    rows=payload["bindings"]
    if not isinstance(rows,list) or not 1<=len(rows)<=128:
        raise ContractError("delivery_bindings","绑定数量无效。")
    claims,artifacts,_,_,effects=collect_products(state,state.session_id)
    products={r["id"]:r for r in catalogue(claims,artifacts,effects)}
    staged=deepcopy(state.answer_requirements); seen=set()
    for index, row in enumerate(rows):
        fields(row,{"delivery_id","catalogue_ids"})
        did=text(row["delivery_id"],limit=128)
        owners=[(req,d) for req in staged if req.get("lifecycle_status")=="active" and not req.get('request_root')
                for d in req.get("necessary_deliveries",[]) if d["id"]==did]
        if len(owners)!=1 or did in seen: raise ContractError("delivery_identity","交付未知、重复或已撤回。",path=['bindings',index,'delivery_id'],fault_scope='call',recoverability='correct_proposal')
        req,delivery=owners[0];seen.add(did)
        original=_source(history,req["source_message_ref"])
        if original[req["source_start"]:req["source_end"]]!=req["original_text"]:
            raise ContractError("requirement_origin","原需求来源已变化。")
        ids=row["catalogue_ids"]
        if not isinstance(ids,list) or not 1<=len(ids)<=128 or len(set(encode(i) for i in ids))!=len(ids):
            raise ContractError("catalogue_ids","引用必须是唯一的有界宿主目录ID。",path=['bindings',index,'catalogue_ids'],fault_scope='call',recoverability='correct_proposal')
        expected=req.get("source_data_identities",{})
        if any(not workspace._receipt_identity_matches(n,i) for n,i in expected.items()):
            raise ContractError("requirement_version","原业务来源版本已变化。")
        if any(not isinstance(i,str) or i not in products or products[i].get("source_message_ref") not in {None,req["source_message_ref"]} or not matches(delivery,products[i],expected,explicit=True) for i in ids):
            raise ContractError("delivery_mismatch","目录产品不符合原交付的来源、指标、窗口或类型。",path=['bindings',index,'catalogue_ids'],fault_scope='call',recoverability='correct_proposal')
        req.setdefault("catalogue_bindings",{})[did]=list(ids)
    before=deepcopy(vars(state))
    try:
        if staged!=state.answer_requirements:
            import json
            from data_agent.utils.atomic_files import rollback_atomic_writes
            with rollback_atomic_writes():
                state.answer_requirements=staged
                state.requirement_revision+=1
                path=state.save()
                if json.loads(path.read_text(encoding="utf-8"))!=state.to_dict():
                    raise ContractError("target_persistence", "目标绑定持久化读回不一致。")
    except BaseException:
        vars(state).clear()
        vars(state).update(before)
        raise
    return {"requirement_revision":state.requirement_revision,"bound_delivery_ids":sorted(seen),"status":"host_verified_bindings"}


def _context_claim_ids(requirement, claims, owned, prior_ids):
    scope=set(target_datasets(requirement)); allowed=[]
    for claim in claims:
        if claim["id"] in owned or prior_ids is not None and claim["id"] in prior_ids:
            allowed.append(claim["id"]);continue
        if prior_ids is not None or requirement.get('request_root'): continue
        sources={n for p in claim["basis_refs"] for n in p["data_identities"]}
        if not sources or not sources.issubset(scope): continue
        parameters=claim.get("target",{}).get("parameters",{})
        if all(parameters.get(k)==v for k,v in requirement.get("business_scope",{}).get("parameters",{}).items()):
            allowed.append(claim["id"])
    return allowed


def receipt_input_identities(receipt):
    """Read the original pre-execution input binding, not produced objects."""
    operation = receipt.get('operation_binding', {})
    if 'source_data_identities' in operation:
        return operation['source_data_identities']
    spec = operation.get('operation', {})
    from .native import INPUT_OPERATIONS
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


def independent_continuation(root, owner, *, proposed=False):
    sources = analysis_obligation_sources(root) or (root.get('request_upload_sources', {}) if proposed else {})
    historical = owner.get('source_data_identities', {})
    return (bool(sources and historical) and owner['id'] != root['id']
            and not sources.keys() & historical.keys()
            and root.get('business_request', {}).get('action') in {None, 'start_analysis'}
            and (not root.get('business_requirement_id')
                 or root.get('business_requirement_id') == root['id']
                 and root.get('source_data_identities', {}).keys() <= sources.keys()))


def qualify_continued_measurements(loop, root, owner, proposals):
    """Bind a continuation's proposed results to that business's live sources."""
    from .deliveries import validate_business_scope
    if not isinstance(proposals, list) or not 1 <= len(proposals) <= 32:
        raise ContractError('business_obligations', '续用义务提议必须为有界清单。', recoverability='correct_proposal')
    bindings = {}
    identities = {}
    for proposal in proposals:
        fields(proposal, {'dataset', 'source_text', 'scope'})
        dataset, quote = proposal['dataset'], text(proposal['source_text'], limit=128000)
        scope = validate_business_scope(proposal['scope'], required=True, measurement=True)
        original = root['original_text']
        offset = original.find(quote)
        expected = owner.get('source_data_identities', {}).get(dataset)
        if (offset < 0 or original.find(quote, offset + 1) >= 0 or scope['datasets'] != [dataset]
                or not expected or not loop.context.workspace._receipt_identity_matches(dataset, expected)):
            raise ContractError('business_obligation_origin', '续用义务没有唯一原文及同版业务来源。',
                                recoverability='correct_proposal')
        # This closed shortcut is only a verification of the exact literal
        # measurement proposed on the selected business, never selection.
        measure = _continued_measurement(root, quote)
        if (not measure or _restricted(measure) or scope.get('parameters') or
                scope['quantity'] != measure['quantity'] or scope.get('metrics', []) != measure['metrics']):
            measure = {'quantity':scope['quantity'], 'metrics':scope.get('metrics', []),
                       'unresolved_operand':quote}
        measure.update(original_text=quote, source_start=offset)
        identities[dataset] = expected
        bindings.setdefault(dataset, {'filename':dataset, 'measurements':[]})['measurements'].append(measure)
    remainder = _uncovered_measurement_spans(root, [
        m for binding in bindings.values() for m in binding['measurements'] if not _restricted(m)])
    unknown = [span for span in remainder if not any(
        (m := _verify_proposed_measurement(span, ticket['filename'], False)) and not _restricted(m)
        for ticket in root.get('request_upload_sources', {}).values())]
    if unknown:
        for binding in bindings.values():
            for measure in binding['measurements']:
                measure['unverified_scope'] = unknown
    return {'source_data_identities': identities, 'bindings': bindings}


def business_receipt_current(state, receipt, _seen=frozenset(), *, business_id=None):
    """Current business/source membership, separate from product-byte proof."""
    if receipt.get('exploration_only') or receipt.get('id') in _seen or len(_seen)>=64:return False
    seen=_seen | {receipt.get('id')}
    by_id = {r['id']: r for r in getattr(state, 'business_roots', state.answer_requirements)}
    original=receipt.get('request_requirement_id')
    if original:
        request=by_id.get(original)
        if (request is None or not request.get('request_root') or request.get('lifecycle_status')!='active'
                or original not in receipt.get('requirement_ids',[])):
            return False
    owners = [by_id[rid] for rid in receipt.get('requirement_ids', []) if rid in by_id]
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
        if not set(stale).intersection(receipt.get('data_identities', {})) and (not expected or all(
                business_input_current(state,business,n,identity,_seen=seen) for n,identity in sources.items())):
            return True
    return False


def business_input_current(state, business, name, identity, _seen=frozenset()):
    """Original sources or proved products of this same business, never a new source grant."""
    expected=business.get('source_data_identities', {}).get(name)
    if expected and identity and all(expected.get(k)==identity.get(k) for k in ('version_id','fingerprint')):
        return True
    members = {r['id'] for r in state.answer_requirements
        if r.get('business_requirement_id') == business['id']}
    return any(identity and receipt.get('data_identities', {}).get(name) == identity
        and receipt_input_identities(receipt).get(name) != identity
        and members.intersection(receipt.get('requirement_ids', []))
        and (not any(r.get('business_continuation') for r in state.answer_requirements
                     if r['id'] == receipt.get('request_requirement_id'))
             or business['id'] in {d['requirement_id'] for d in receipt.get('execution_deliveries', [])})
        and business_receipt_current(state, receipt, _seen, business_id=business['id'])
        for receipt in state.tool_receipts)


def require_business_effects(requirement, effects):
    """Validate only effects fixed by the original request transaction."""
    from data_agent.tools import analysis_flow  # register original domain contracts
    from .native import operation_spec
    for transition in requirement.get('required_business_effects', []):
        spec = operation_spec(transition['action'], transition['arguments'])
        if not any(all(effect.get(k)==v for k,v in spec.items())
                and effect.get('object',{}).get('identity',{}).get('business_requirement_id')==transition['owner_id']
                and effect.get('details',{}).get('source_message_ref')==transition['source_message_ref']
                for effect in effects):
            raise ContractError('business_effect_missing','原请求必要业务状态变更缺少本轮同业务、精确参数的已核效果。')


def project_current_uses(state, bindings, delivery_projection):
    """Only actual fulfilled necessary items select current subject uses.

    This read-only projection neither changes original matching/first
    fulfillment nor requires a need to have been present in an older answer.
    The runtime view owner alone rebuilds these selectors from native facts.
    """
    uses = []
    for req in state.answer_requirements:
        if req.get('lifecycle_status') != 'active':
            continue
        owned = set(bindings.get(req['id'], {}).get('claim_ids', []))
        for delivery in req.get('necessary_deliveries', []):
            projection = delivery_projection.get(delivery['id'])
            if (delivery['kind'] != 'measurement' or projection is None or projection['gap']):
                continue
            for ref in projection['claim_ids']:
                if ref in owned:
                    uses.append({'requirement_id': req['id'], 'delivery_id': delivery['id'],
                        'kind': 'claim', 'ref': ref, 'scope': deepcopy(delivery['scope']),
                        'data_identities': deepcopy(req.get('source_data_identities', {}))})
    return uses


def bind_requirements(state,claims,artifacts=(),*,effects=(),source_answers=None,product_gaps=(),catalogue_projection=None,
                      request_id=None):
    from .deliveries import matches_withdrawn_scope, project_deliveries, project_original_measurements, OPEN_KINDS
    if catalogue_projection is None:
        catalogue_projection=project_deliveries(state.answer_requirements,claims,artifacts,effects=effects,
                                               product_gaps=product_gaps,state=state)
    catalogue_rows, projection = catalogue_projection
    bindings={}
    for req in state.answer_requirements:
        if req.get("lifecycle_status")!="active": continue
        binding={};bindings[req["id"]]=binding;prior_ids=None
        if req.get("presentation_role") == "constraint": continue
        if req.get('request_root') and not req.get('source_answer_id'):
            business = req.get('business_requirement_id', req['id'])
            original = next((r for r in state.answer_requirements if r['id'] == business), req)
            owned = admitted_business_receipts(state, req, original)
            owner_receipts = [r for r, _ in owned.values()]
            receipt_owners = {rid: owners for rid, (_, owners) in owned.items()}
            unavailable = [g for g in product_gaps if g.get('code') == 'source_trust' and g.get('receipt_id') in owned]
            if unavailable:
                # Provenance of an attempted product is context, never a new
                # necessary delivery or a reason to reject an otherwise complete answer.
                binding['gap_context'] = {'code':'source_trust_unavailable',
                    'datasets':sorted({name for gap in unavailable for name in gap.get('datasets', [])})}
                from .contracts import source_gap_id
                products={}
                for gap in unavailable:
                    if not isinstance(gap.get('scope'),dict) or not gap['scope']:continue
                    identity=source_gap_id(gap['receipt_id'],gap['scope'])
                    products[identity]={'id':identity,'receipt_id':gap['receipt_id'],'scope':deepcopy(gap['scope'])}
                if products:binding['gap_context']['products']=list(products.values())
            binding['context_claim_ids'] = [c['id'] for c in claims if c['basis_refs']
                and all(p['receipt_id'] in owned for p in c['basis_refs'])]
            excluded = {row['id'] for row in catalogue_rows
                        if row['claim_ids'] and any(
                            all(matches_withdrawn_scope(owner, row, declared=True) for owner in owned[rid][1])
                            for rid in row['receipt_ids'] if rid in owned)}
            binding['context_claim_ids'] = [cid for cid in binding['context_claim_ids'] if cid not in excluded]
            binding['product_artifact_ids'] = [a['id'] for a in artifacts if a.get('target', {}).get('receipt_id') in owned]
            binding['product_effect_ids'] = [e['id'] for e in effects if e['receipt_id'] in owned
                and e['action'] not in {'start_analysis','continue_analysis'}]
            # A selected revision can retain the original delivery identity.
            explicit = [projection[d['id']] for d in req.get('necessary_deliveries', []) if d['kind'] not in OPEN_KINDS]
            explicit.extend(projection[need] for need in req.get('necessary_delivery_refs', []))
            binding['claim_ids'] = list(dict.fromkeys(cid for p in explicit for cid in p['claim_ids']))
            binding['artifact_ids'] = list(dict.fromkeys(aid for p in explicit for aid in p['artifact_ids']))
            binding['effect_ids'] = list(dict.fromkeys(eid for p in explicit for eid in p['effect_ids']))
            original_duties = project_original_measurements(req, {rid:r for rid, (r, _) in owned.items()},
                catalogue_rows, projection, product_gaps) if req['source_message_ref'] == request_id else None
            if original_duties:
                excluded = original_duties['excluded_claims']
                binding['context_claim_ids'] = [ref for ref in binding['context_claim_ids'] if ref not in excluded]
                binding['claim_ids'] = list(dict.fromkeys([*(ref for ref in binding['claim_ids'] if ref not in excluded),
                                                          *original_duties['claim_ids']]))
                binding.update({key: original_duties[key] for key in ('pending_deliveries', 'uncovered_request_spans')})
                if original_duties['gap']:
                    binding['gap'] = original_duties['gap']
            # Same-owner verified products may be selected for the body even
            # when a producer declared a larger compound output. Neither step
            # deliveries nor the original necessary denominator filters these
            # choices. Scope/source/withdrawal checks above remain authoritative;
            # the same one review judges what the retained body actually covers.
            allowed = set(binding['context_claim_ids'])
            binding['product_claim_ids'] = list(dict.fromkeys(cid
                for row in catalogue_rows
                for cid in row['claim_ids'] if cid in allowed))
            visible = allowed | set(binding['product_artifact_ids'])
            from .presentation_scope import presentation_products
            display, direct = presentation_products(req, catalogue_rows, owner_receipts, business=original,
                                                    receipt_owners=receipt_owners)
            binding['display_product_refs'] = [ref for ref in display if ref in visible]
            binding['direct_product_refs'] = [ref for ref in direct if ref in visible]
            if unavailable and not (binding['context_claim_ids'] or binding['product_artifact_ids']):
                # A real attempted original product failed its current source
                # proof. Reuse the request-owned selector, never infer a need
                # from a producer or a public missing-proof descriptor. The
                # private rows come only from this collect's trust failure and
                # are never published as usable claims or durable proof grants.
                failed_rows=[g['_source_product'] for g in unavailable if '_source_product' in g]
                _,requested_failed=presentation_products(req,failed_rows,owner_receipts,business=original,
                                                         receipt_owners=receipt_owners)
                if requested_failed:
                    binding['gap']={'status':'evidence_insufficient',
                        'reason':'原请求所需实际产物的当前来源证明不可核，不能把未核原件当作可用结果。'}
            gaps = [p['gap'] for p in explicit if p['gap']]
            if gaps:
                binding['gap'] = {'status': 'evidence_insufficient', 'reason': '；'.join(g['reason'] for g in gaps)}
            # Available products cannot create either a mandatory knowledge
            # paragraph or an unconditional requirement to compute. The
            # original request's one review judges conditional unknowns too.
            dependency = req.get('source_binding', {}).get('stale_source_dependencies')
            if dependency:
                binding['gap'] = {'status': 'evidence_insufficient', 'reason': '原业务所需派生对象仍依赖旧版来源，须在新来源重建。'}
            continue
        pending = req.get("source_binding", {})
        if pending.get('stale_source_dependencies'):
            binding['gap']={'status':'evidence_insufficient','reason':'当前分析已换源；旧派生对象仍依赖原版本，须在新来源上重建并显式绑定，历史结果不代替当前义务。'}
            continue
        load_failures = [v for name, v in pending.get("load_failures", {}).items() if name in target_datasets(req)]
        if load_failures:
            binding["gap"] = {"status": "failed", "reason": "；".join(dict.fromkeys(v["reason"] for v in load_failures))}
            continue
        if pending.get("status") == "pending" and any(not pending.get("verified_load_receipts", {}).get(n) for n in pending.get("required_load_datasets", [])):
            binding["gap"] = {"status": "evidence_insufficient", "reason": "新版来源尚未成功加载核验；旧版数据与已接受答案保留，不能代替新版目标。"}
            continue
        if req.get("source_answer_id"):
            prior=(source_answers or {}).get(req["source_answer_id"])
            if prior is None:
                binding["gap"]={"status":"evidence_insufficient","reason":"指定原接受答案无法核实，不能猜测最新结果。"};continue
            prior_ids={t["ref"] for t in prior["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"}
            binding["claim_ids"]=[c["id"] for c in claims if c["id"] in prior_ids]
            prior_artifacts = {t['ref'] for t in prior['render_trace'] if t['kind'] == 'artifact' and t['disposition'] == 'accepted'}
            binding['artifact_ids'] = [a['id'] for a in artifacts if a['id'] in prior_artifacts]
            if prior_artifacts - set(binding['artifact_ids']):
                binding['gap'] = {'status': 'evidence_insufficient', 'reason': '原答案的精确产物已不可用，不能以其他图表代替。'}
            prior_effects={t["ref"] for t in prior["render_trace"] if t["kind"]=="effect" and t["disposition"]=="accepted"}
            binding["effect_ids"]=[e["id"] for e in effects if e["id"] in prior_effects]
            effect_gaps=[e["completion_gap"] for e in effects if e["id"] in prior_effects and e.get("completion_gap")]
            if effect_gaps:binding["gap"]={"status":"evidence_insufficient","reason":"；".join(dict.fromkeys(g["reason"] for g in effect_gaps))}
            if prior_effects-set(binding["effect_ids"]):binding["gap"]={"status":"evidence_insufficient","reason":"原答案的操作对象或效果已变化，不能复用旧完成凭据。"}
            if prior_ids and not binding["claim_ids"]:
                binding["gap"]={"status":"evidence_insufficient","reason":"原答案没有同版本当前可核结果。"}
        deliveries=req.get("necessary_deliveries",[])
        owned=[];produced=[];operated=[];missing=[]
        for delivery in deliveries:
            if delivery["kind"] in OPEN_KINDS: continue
            result=projection[delivery["id"]]
            owned.extend(result["claim_ids"]);produced.extend(result["artifact_ids"]);operated.extend(result["effect_ids"])
            if result["gap"]: missing.append(result["gap"])
        if owned: binding["claim_ids"]=list(dict.fromkeys(owned))
        if produced: binding["artifact_ids"]=list(dict.fromkeys(produced))
        if operated: binding["effect_ids"]=list(dict.fromkeys(operated))
        if missing: binding["gap"]={"status":"failed" if any(g["status"]=="failed" for g in missing) else "evidence_insufficient" if any(g["status"]=="evidence_insufficient" for g in missing) else "not_computed","reason":"；".join(dict.fromkeys(g["reason"] for g in missing))}
        if req["semantic_kind"]=="result" and not deliveries and prior_ids is None:
            binding["gap"]={"status":"not_computed","reason":"原业务目标尚未在执行前声明必要交付；成功工具调用不自动代表目标完成。"}
        purposes=list(req.get("purposes",[]))
        purposes.extend(d["kind"] for d in deliveries if d["kind"] in OPEN_KINDS)
        if not purposes and req["semantic_kind"] in {"knowledge","presentation","conditional_action"}:
            purposes=[{"knowledge":"knowledge","presentation":"interpretation","conditional_action":"conditional_action"}[req["semantic_kind"]]]
        if purposes: binding["open_purposes"]=list(dict.fromkeys(purposes))
        contextual=_context_claim_ids(req,claims,binding.get("claim_ids",[]),prior_ids)
        if contextual: binding["context_claim_ids"]=contextual
        if req.get('presentation_role')=='style':
            # Style describes the whole answer. Explicit extra content belongs
            # to its original separate goal, never four synthetic deliveries.
            binding['open_purposes']=[]
            binding['claim_ids']=[]
            binding['artifact_ids']=[]
            binding['effect_ids']=[]
    # Presentation context follows explicit accepted reuse, not whichever
    # answer/receipt happens to be newest. Rebuild from current verified source
    # bindings and the same exact execution proofs; no old prose is inherited.
    requirements={r['id']:r for r in state.answer_requirements}
    by_id={c['id']:c for c in claims}
    for req in state.answer_requirements:
        sources=req.get('context_sources')
        if not sources or req.get('lifecycle_status')!='active': continue
        binding=bindings[req['id']]
        inherited=[]; has_context=False; matched_sources=set()
        for relation in sources:
            source=requirements.get(relation['requirement_id'])
            if (not source or source.get('lifecycle_status')!='active'
                    or not (source.get('semantic_kind')=='result' or source.get('request_root'))
                    or any(source.get(k,{})!=relation.get(k,{}) for k in ('source_message_ref','business_scope','source_data_identities'))):
                continue
            origin=bindings.get(source['id'],{})
            if origin.get('gap') and req.get('source_answer_id') not in (source_answers or {}):continue
            matched_sources.add(source['id'])
            has_context = has_context or bool(origin.get('context_claim_ids') or origin.get('claim_ids')
                or origin.get('artifact_ids') or origin.get('effect_ids')
                or origin.get('product_artifact_ids') or origin.get('product_effect_ids'))
            # result_path differs across facts, but all proof identity fields
            # (including method, result SHA and source versions) must agree.
            anchors={encode({k:v for k,v in p.items() if k!='result_path'})
                for cid in origin.get('context_claim_ids', origin.get('claim_ids', [])) for p in by_id[cid]['basis_refs']}
            inherited.extend(cid for cid in origin.get('context_claim_ids',origin.get('claim_ids',[]))
                if cid in by_id and by_id[cid]['basis_refs'] and all(
                    encode({k:v for k,v in p.items() if k!='result_path'}) in anchors for p in by_id[cid]['basis_refs']))
        if req.get('source_answer_id'):
            # Exact accepted reuse carries only products actually published by
            # that selected answer. Current business receipts may include later
            # or unselected facts; they are not a new answer context authority.
            selected_answer=(source_answers or {}).get(req['source_answer_id'])
            published={row['ref'] for row in selected_answer['render_trace']
                if row['kind']=='claim' and row['disposition']=='accepted'} if selected_answer else set()
            inherited=[cid for cid in inherited if cid in published]
            # An exact selected accepted body is also presentation context when
            # it published no products. Existing source/fresh qualification and
            # the once review still apply; this grants no computational proof.
            source_ids={r['id'] for r in selected_answer['source_snapshot']['requirements']
                if not r['withdrawn']} if selected_answer else set()
            if (selected_answer and selected_answer.get('body') and matched_sources
                    and matched_sources=={s['requirement_id'] for s in sources}
                    and matched_sources.issubset(source_ids)
                    and not any(row['kind'] in {'claim','artifact','effect'}
                        and row['disposition']=='accepted' for row in selected_answer['render_trace'])):
                has_context=True
        allowed=list(dict.fromkeys(inherited))
        binding['context_claim_ids']=allowed
        # A prior multi-goal answer cannot import unrelated mandatory facts.
        binding['claim_ids']=[cid for cid in binding.get('claim_ids',[]) if cid in allowed]
        if not (allowed or binding.get('artifact_ids') or binding.get('effect_ids') or has_context):
            binding['gap']={'status':'evidence_insufficient','reason':'明确复用的原目标尚无当前同来源、范围和执行身份的核验上下文。'}
    # Tool steps and auxiliary gaps never manufacture parent obligations.
    return bindings


AMENDMENT_SCHEMA='necessary_scope_amendment.v1'
AMENDMENT_SOURCE='host_necessary_scope_amendment.v1'


def scope_amendment_schema():
    """A named current delta, not confirmation of the old whole request."""
    original=necessary_scope_schema()['oneOf'][0]
    scope=deepcopy(original['properties']['results']['items']['properties']['scope'])
    after={'type':'object','additionalProperties':False,'required':['meaning','scope'],
        'properties':{'meaning':{'type':'string','minLength':1,'maxLength':512},'scope':scope}}
    return {'type':'object','additionalProperties':False,'required':['schema','amendments','explicit_limit_refs'],
        'properties':{'schema':{'const':AMENDMENT_SCHEMA},'amendments':{'type':'array','minItems':1,'maxItems':32,
            'items':{'type':'object','additionalProperties':False,'required':['original_ref','source_ref','before','after'],
                'properties':{'original_ref':{'type':'string','minLength':1},'source_ref':{'type':'string','minLength':1},
                    'before':scope,'after':{'type':'array','minItems':1,'maxItems':32,'items':after}}}},
            'explicit_limit_refs':deepcopy(original['properties']['explicit_limit_refs'])}}


def _amendment_source(history, source):
    fields(source,{'source_message_ref','source_start','source_end','original_text'})
    original=_source(history,source['source_message_ref'])
    a,b=source['source_start'],source['source_end']
    if (type(a) is not int or type(b) is not int or not 0<=a<b<=len(original)
            or original[a:b]!=source['original_text']):
        raise ContractError('scope_amendment_origin','具名变更原文字节或位置不可核。')


def _amendment_subject(left,right):
    """Only exact original measurement subjects; no linguistic interpretation."""
    return all(left.get(k)==right.get(k) for k in ('datasets','metrics','quantity'))


def _amendment_overlap(left,right):
    return (left.get('quantity')==right.get('quantity')
        and bool(set(left.get('datasets',[]))&set(right.get('datasets',[])))
        and (not left.get('metrics') or not right.get('metrics')
             or bool(set(left['metrics'])&set(right['metrics']))))


def _amendment_original(original):
    fields(original,{'owner_requirement_id','business_requirement_id','source_message_ref',
                     'source_start','source_end','original_text'})
    return {k:deepcopy(original[k]) for k in ('source_message_ref','source_start','source_end','original_text')}


def _amendment_original_owner(requirements,history,original):
    """A whole old request root is stronger than a legal source fragment."""
    source=_amendment_original(original)
    old=next((r for r in requirements if r['id']==original['owner_requirement_id']),None)
    if (old is None or not old.get('request_root') or old.get('lifecycle_status')!='active'
            or old.get('business_requirement_id')!=original['business_requirement_id']
            or any(old.get(k)!=source[k] for k in source)):
        raise ContractError('scope_amendment_owner','具名旧项不是同业务仍有效的规范原请求。')
    canonical=_source(history,source['source_message_ref'])
    if (type(source['source_start']) is not int or type(source['source_end']) is not int
            or source['source_start']!=0 or source['source_end']!=len(canonical)
            or source['original_text']!=canonical):
        raise ContractError('scope_amendment_origin','具名旧原请求全文身份已变化。')
    return old


def _scope_amendment_target(requirements,original,before):
    """Actual previous selected delta, or one currently proposed unclosed item."""
    old=next((r for r in requirements if r['id']==original['owner_requirement_id']),None)
    if (old is None or not old.get('request_root') or old.get('lifecycle_status')!='active'
            or old.get('business_requirement_id')!=original['business_requirement_id']
            or any(old.get(k)!=original[k] for k in ('source_message_ref','source_start','source_end','original_text'))):
        raise ContractError('scope_amendment_owner','具名旧项不是同业务仍有效的规范原请求。')
    if any(_amendment_overlap(r['scope'],before)
           for r in old.get('confirmed_necessary_scope',{}).get('results',[])):
        raise ContractError('scope_amendment_target','真实已确认项继续原confirmation_id更替，不转成未封闭旧项。')
    previous=[r for req in requirements for r in req.get('_scope_amendment_subjects',[])
              if r['original']==original and _amendment_overlap(r['subject'],before)]
    if not previous:return
    candidates=[part for row in previous for part in row['parts'] if part['scope']==before]
    if len(candidates)!=1:
        raise ContractError('scope_amendment_target','before不等于本原项最新真实选择，或该项已撤回/重叠。')


def propose_scope_amendment(loop,frame,proposal,*,validate_target=True):
    from jsonschema import Draft202012Validator
    from .deliveries import validate_business_scope
    from .turns import current_request_root
    from data_agent.session.history import load_canonical_history
    errors=list(Draft202012Validator(scope_amendment_schema()).iter_errors(proposal))
    if errors:
        path, detail = _necessary_scope_schema_diagnostic(errors[0], proposal)
        raise ContractError('scope_amendment_proposal','具名变更须给出原公开引用、typed before和完整after。 ' + detail,
            path=['necessary_scope',*path],fault_scope='call',recoverability='correct_proposal')
    frame.validate_admission(loop)
    state=loop.context.analysis_state;history=load_canonical_history(loop.session_id)
    root=current_request_root(state,history.messages)
    owners=selected_business_owners(state,[root['id']] if root else [])
    if root is None or frame.request_id!=root['source_message_ref'] or len(owners)!=1:
        raise ContractError('scope_amendment_owner','先沿原业务事务选择实际同业务，不能借上一游标。')
    business=next(iter(owners))
    effective=load_confirmed_scope_requirements(state,history)
    def source(reference):
        span=frame.source_span(reference)
        return {'source_message_ref':frame.request_id,'source_start':span['start'],
            'source_end':span['end'],'original_text':span['text']}
    amendments=[];total=0
    for row in proposal['amendments']:
        original=frame.original_span(loop,row['original_ref'])
        _amendment_original_owner(effective,history,original)
        before=validate_business_scope(row['before'],required=True,measurement=True)
        after=[{'meaning':text(item['meaning'],limit=512),
                'scope':validate_business_scope(item['scope'],required=True,measurement=True)} for item in row['after']]
        if (original['business_requirement_id']!=business or not before.get('quantity')
                or any(not _amendment_subject(before,r['scope']) for r in after)):
            raise ContractError('scope_amendment_subject','具名范围变更不更换来源、度量、数量或方法。')
        if any(a['original']==original and _amendment_overlap(a['before'],before) for a in amendments):
            raise ContractError('scope_amendment_overlap','同次选择不能消费重叠旧项两次。')
        if validate_target:_scope_amendment_target(effective,original,before)
        amendments.append({'original':original,'change_source':source(row['source_ref']),
                           'before':before,'after':after})
        total+=len(after)
    if total>32:
        raise ContractError('scope_amendment_capacity','新必要项超过原32上限；不得截断。')
    return {'schema':AMENDMENT_SCHEMA,'requirement_id':root['id'],'business_requirement_id':business,
        'request_source':{k:deepcopy(root[k]) for k in ('source_message_ref','source_start','source_end','original_text')},
        'amendments':amendments,'explicit_limits':[source(r) for r in proposal['explicit_limit_refs']]}


def scope_amendment_binding(context,scope,payload):
    from data_agent.session.history import load_canonical_history
    from data_agent.config import get_config
    from .turns import current_request_root
    state=context.analysis_state;history=load_canonical_history(context.session_id)
    root=current_request_root(state,history.messages)
    owner=next((r for r in state.answer_requirements if r['id']==payload['business_requirement_id']),None)
    if (root is None or root['id']!=payload['requirement_id'] or owner is None
            or owner.get('lifecycle_status')!='active' or root.get('business_requirement_id')!=owner['id']
            or any(root.get(k)!=v for k,v in payload['request_source'].items())):return None
    names=sorted({n for row in payload['amendments'] for part in [row['before'],*[r['scope'] for r in row['after']]]
                  for n in part['datasets']})
    if (scope is None or scope.phase=='error' or (scope.phase!='legacy' and not set(names).issubset(scope.allowed_datasets))
            or not set(names).issubset(owner.get('source_data_identities',{}))):return None
    objects={n:context.workspace._publication_data_identity(n) for n in names}
    if any(not i or i!=owner['source_data_identities'][n] or not context.workspace._receipt_identity_matches(n,i)
           for n,i in objects.items()):return None
    for row in payload['amendments']:
        _amendment_original_owner(state.answer_requirements,history,row['original'])
        _amendment_source(history,row['change_source'])
    cfg=get_config()
    return {'session_id':context.session_id,'project_name':context.project_name or '',
        'proposal_sha256':digest(encode(payload)),'objects':objects,
        'permission':{'project_root':str(cfg.project_resolved.resolve()),'sessions_root':str(cfg.sessions_resolved.resolve())},
        'business_changes':deepcopy(owner.get('business_changes',[]))}


def _scope_amendment_need_id(entry,index,original):
    return 'need_'+digest(encode([entry['confirmation_id'],entry['response_id'],index,
        original,entry['before']])).removeprefix('sha256:')[:24]


def selected_amendment_delivery_ownership(state,history):
    """Read exact selected v1 delivery ownership from the original Store."""
    from data_agent.agent.context import get_current_context
    ctx=get_current_context()
    if (not getattr(state,'session_id',None) or ctx is not None and
            (ctx.session_id!=state.session_id or ctx.analysis_state is not state)):
        raise ContractError('scope_amendment_owner','具名必要项须由实际同会话原所有者读取。')
    effective=load_confirmed_scope_requirements(state,history)
    by_id={req['id']:req for req in effective};ownership={}
    if len(by_id)!=len(effective):
        raise ContractError('scope_amendment_ownership','真实具名必要项的原所有者身份重复。')
    for business in effective:
        entries=business.get('recorded_scope_amendments',[])
        for row in business.get('_scope_amendment_subjects',[]):
            for part in row['parts']:
                entry=entries[part['entry']];owner=by_id[part['owner']]
                nid=_scope_amendment_need_id(entry,part['index'],row['original'])
                delivery={'id':nid,'requirement_id':owner['id'],'kind':'measurement',
                    'label':part['meaning'],'scope':deepcopy(part['scope'])}
                candidates=[d for d in owner.get('necessary_deliveries',[]) if d['id']==nid]
                key=(owner['id'],nid)
                if (key in ownership or candidates!=[delivery] or not owner.get('request_root')
                        or entry['owner_requirement_id']!=owner['id']
                        or owner.get('business_requirement_id')!=business['id']):
                    raise ContractError('scope_amendment_ownership','真实具名必要项的原所有者或派生身份不唯一。')
                ownership[key]={'delivery':delivery,'business_requirement_id':business['id'],
                    'request_source':{k:deepcopy(owner[k]) for k in
                        ('source_message_ref','source_start','source_end','original_text')},
                    'source_data_identities':{n:deepcopy(part['identities'][n]) for n in part['scope']['datasets']},
                    'confirmation_id':entry['confirmation_id'],'response_id':entry['response_id']}
    return ownership


def _project_scope_amendments(state,history,requirements,records,order):
    """Pure replay of actual selected deltas; never close the whole old scope."""
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.config import get_config
    from .deliveries import validate_business_scope
    staged=deepcopy(requirements);by_id={r['id']:r for r in staged};grouped={};chosen={}
    for req in staged:
        cached=req.pop('recorded_scope_amendments',None)
        had_subjects='_scope_amendment_subjects' in req
        req.pop('_scope_amendment_subjects',None)
        if cached is None:
            if had_subjects:
                raise ContractError('scope_amendment_cache','具名变更缓存缺少可核的原投影身份。')
            continue
        try:
            validate_scope_amendment_view(cached)
            if not cached or any(not entry['after'] for entry in cached):
                raise ValueError('cached amendment after identity is missing')
            derived={_scope_amendment_need_id(entry,index,entry['original'])
                     for entry in cached if entry['owner_requirement_id']==req['id']
                     for index in range(len(entry['after']))}
            deliveries=req.get('necessary_deliveries',[])
            if not isinstance(deliveries,list) or any(not isinstance(d,dict) or 'id' not in d for d in deliveries):
                raise ValueError('cached amendment deliveries have an unknown shape')
            # Recover only exact IDs this projection created for this owner.
            # Original after indexes survive source changes and withdrawal;
            # effective_after indexes cannot identify the old derived needs.
            if 'necessary_deliveries' in req:
                req['necessary_deliveries']=[d for d in deliveries if d['id'] not in derived]
        except (ValueError,KeyError,TypeError) as exc:
            raise ContractError('scope_amendment_cache','具名变更缓存不可核；未把旧派生必要项当作真实选择。') from exc
    for record in records:
        if (record.source!=AMENDMENT_SOURCE or record.status!=ConfirmationStatus.RESOLVED
                or record.resolution_action!='record_confirmation_answer' or not record.response_id):continue
        if record.spec_version!=AMENDMENT_SCHEMA:
            raise ContractError('scope_amendment_protocol','未知具名变更协议不转换为当前权威。')
        if record.response!='confirm_amendment' or record.response not in {o.value for o in record.options}:continue
        payload=record.resolution_params.get('necessary_scope_amendment',{})
        binding=record.resolution_params.get('scope_amendment_binding',{})
        fields(payload,{'schema','requirement_id','business_requirement_id','request_source','amendments','explicit_limits'})
        fields(binding,{'session_id','project_name','proposal_sha256','objects','permission','business_changes'})
        cfg=get_config()
        if (payload['schema']!=AMENDMENT_SCHEMA or record.session_id!=state.session_id or binding['session_id']!=state.session_id
                or binding['proposal_sha256']!=digest(encode(payload)) or necessary_scope_binding_version(binding)!=record.data_version
                or binding['permission']!={'project_root':str(cfg.project_resolved.resolve()),'sessions_root':str(cfg.sessions_resolved.resolve())}
                or record.confirmation_id not in order):
            raise ContractError('scope_amendment_identity','真实具名选择原件、权限根、摘要或事件次序不可核。')
        current=by_id.get(payload['requirement_id']);business=by_id.get(payload['business_requirement_id'])
        if (current is None or business is None or current.get('lifecycle_status')!='active'
                or business.get('lifecycle_status')!='active' or current.get('business_requirement_id')!=business['id']):continue
        if any(current.get(k)!=v for k,v in payload['request_source'].items()):
            raise ContractError('scope_amendment_origin','变更原请求身份已变化。')
        _amendment_source(history,payload['request_source'])
        for limit in payload['explicit_limits']:_amendment_source(history,limit)
        changes=business.get('business_changes',[]);prefix=binding['business_changes']
        if changes[:len(prefix)]!=prefix:
            raise ContractError('scope_amendment_business','具名变更的原业务事件前缀已变化。')
        if current['id'] in chosen and chosen[current['id']]!=binding['proposal_sha256']:
            raise ContractError('scope_amendment_conflict','同一原请求不能形成冲突具名选择。')
        chosen[current['id']]=binding['proposal_sha256']
        grouped.setdefault(business['id'],[]).append((len(prefix),order[record.confirmation_id],record,payload,binding))
    for business,decisions in grouped.items():
        subjects=[];entries=[];stage=0;changes=by_id[business].get('business_changes',[])
        def apply(change):
            for row in subjects:
                if change.get('operation')=='replace_source':
                    _replace_scope_source(row['subject'], change, conflict='scope_amendment_source')
                    for part in row['parts']:
                        _replace_scope_source(part['scope'], change, conflict='scope_amendment_source')
                        _replace_scope_identity(part['identities'], change)
                elif change.get('operation')=='withdraw' and change.get('scope') and not change.get('source_request'):
                    row['parts'], _ = subtract_necessary_results(row['parts'], change['scope'])
        for prefix,_,record,payload,binding in sorted(decisions,key=lambda r:(r[0],r[1])):
            for change in changes[stage:prefix]:apply(change)
            stage=prefix
            by_id[business]['_scope_amendment_subjects']=subjects
            for index,amendment in enumerate(payload['amendments']):
                fields(amendment,{'original','change_source','before','after'})
                original=amendment['original']
                _amendment_original_owner(staged,history,original)
                _amendment_source(history,amendment['change_source'])
                before=validate_business_scope(amendment['before'],required=True,measurement=True)
                after=amendment['after']
                if (original['business_requirement_id']!=business or not isinstance(after,list) or not 1<=len(after)<=32
                        or any(not _amendment_subject(before,validate_business_scope(r['scope'],required=True,measurement=True)) for r in after)):
                    raise ContractError('scope_amendment_subject','具名变更真实选择中的前后来源或度量不一致。')
                _scope_amendment_target(staged,original,before)
                target=next((r for r in subjects if r['original']==original and _amendment_overlap(r['subject'],before)),None)
                if target is None:
                    target={'original':deepcopy(original),'subject':deepcopy(before),'parts':[]};subjects.append(target)
                else:target['parts']=[p for p in target['parts'] if p['scope']!=before]
                entry={'original':deepcopy(original),'change_source':deepcopy(amendment['change_source']),
                    'before':deepcopy(before),'after':deepcopy(after),'confirmation_id':record.confirmation_id,
                    'response_id':record.response_id,'full_scope_confirmed':False,
                    'owner_requirement_id':payload['requirement_id'],'effective_after':[]}
                entries.append(entry)
                for j,result in enumerate(after):
                    fields(result,{'meaning','scope'});text(result['meaning'],limit=512)
                    target['parts'].append({'scope':deepcopy(result['scope']),'meaning':result['meaning'],
                        'identities':deepcopy(binding['objects']),'entry':len(entries)-1,'index':j,
                        'owner':payload['requirement_id']})
        for change in changes[stage:]:apply(change)
        for row in subjects:
            for part in row['parts']:
                entry=entries[part['entry']];req=by_id[part['owner']]
                entry['effective_after'].append({'meaning':part['meaning'],'scope':deepcopy(part['scope'])})
                nid=_scope_amendment_need_id(entry,part['index'],row['original'])
                req.setdefault('necessary_deliveries',[]).append({'id':nid,'requirement_id':req['id'],
                    'kind':'measurement','label':part['meaning'],'scope':deepcopy(part['scope'])})
                for n in part['scope']['datasets']:req.setdefault('source_data_identities',{})[n]=deepcopy(part['identities'][n])
        if sum(len(row['parts']) for row in subjects)>32:
            raise ContractError('scope_amendment_capacity','有效具名必要结果超过原32项上限。')
        for req in staged:
            if req.get('business_requirement_id')==business:
                req['recorded_scope_amendments']=deepcopy(entries)
                req['_scope_amendment_subjects']=deepcopy(subjects) if req['id']==business else []
    return staged


def validate_scope_amendment_view(entries):
    if not isinstance(entries,list) or len(entries)>32:
        raise ContractError('scope_amendment_shape','具名变更投影必须有界。')
    from .deliveries import validate_business_scope
    for entry in entries:
        fields(entry,{'original','change_source','before','after','confirmation_id','response_id',
                      'full_scope_confirmed','owner_requirement_id','effective_after'})
        if entry['full_scope_confirmed'] is not False:
            raise ContractError('scope_amendment_shape','局部具名变更不确认整个旧范围。')
        _amendment_original(entry['original'])
        for source in [_amendment_original(entry['original']),entry['change_source']]:
            fields(source,{'source_message_ref','source_start','source_end','original_text'})
            if (type(source['source_start']) is not int or type(source['source_end']) is not int
                    or source['source_end']-source['source_start']!=len(source['original_text'])):
                raise ContractError('scope_amendment_shape','具名变更原文位置无效。')
        validate_business_scope(entry['before'],required=True,measurement=True)
        for parts in [entry['after'],entry['effective_after']]:
            if not isinstance(parts,list) or len(parts)>32:raise ContractError('scope_amendment_shape','具名after必须完整有界。')
            for part in parts:
                fields(part,{'meaning','scope'});text(part['meaning'],limit=512)
                validate_business_scope(part['scope'],required=True,measurement=True)
        for key in ('confirmation_id','response_id','owner_requirement_id'):text(entry[key],limit=128)


_ATTACHMENT = r'本轮(?:独立)?附件|新附件|(?:本轮|新|当前)上传的|this attachment'
_CLAUSES = re.compile(r'[^。；;！？!\n]+(?:[。；;！？!]|$)')
_REQUEST = r'(?:另(?:外)?\s*)?(?:请\s*|帮我\s*)?(?:单独\s*)?'
# An implied input clause must be a positive request whose grammatical operand
# names no data object: no attachment word, no literal file mention, no other
# source, and no standby or explicitly-not-computing wording.
_IMPLIED_INPUT_EXCLUDE = re.compile(
    r'[\w.-]+\.[A-Za-z0-9]+|' + _ATTACHMENT +
    r'|旧附件|旧数据|旧表|换源|换版|新版本|历史|上一个|先前|之前|已有|那项|该来源|该业务|该数据'
    r'|其他来源|另一个来源|其他文件|备用|仅供参考'
    r'|不必计算|不计算|不要计算|无需计算|暂不计算', re.IGNORECASE)
_IMPLIED_INPUT_CLAUSE = re.compile(
    _REQUEST + r'(?:计算|统计|分析|读取|查看|报告|对比|比较|汇总|calculate|compute|analyze)', re.IGNORECASE)
_DAY_CLAUSE = (r'(?:请\s*)?(?:仅|只)(?:统计|计算)\s*(\d{4}-\d{2}-\d{2})'
               r'\s*(?:(?:当天|当日)\s*)?(?:的记录)?')
_DAY_SCOPE = re.compile(_DAY_CLAUSE)
_INLINE_DAY = re.compile(r'在\s*(\d{4}-\d{2}-\d{2})\s*(?:当天|当日)\s*的\s*')
_SCOPE_CLAUSE = re.compile(r'(?:^|[，,。；;\n])\s*(?P<scope>(?:请\s*)?'
                           r'(?:(?:仅|只)(?:统计|计算|取|保留|纳入|包含)|仅限(?:于)?|(?:统计|计算)范围(?:为|是)|'
                           r'(?:仅|只)\s*(?=\d)|only\s+(?:include|count|sum)\b)[\s\S]+)', re.IGNORECASE)


def _literal_measurement(text):
    match = re.fullmatch(r'(?:(?:记录数|行数|row count|record count)|'
                         r'[`“"]?([^\s`“”"，,。；;]+?)[`”"]?(?:\s+列|(?<=[`”"])列)?'
                         r'\s*(?:的\s*)?(?:合计|总额|求和))'
                         r'(?P<scope>[\s\S]*)', text, re.IGNORECASE)
    if not match:
        return None
    metric = match[1]
    measure = {'quantity':'sum' if metric else 'rows', 'metrics':[metric] if metric else []}
    if not match['scope'].strip():
        return measure
    # Recognition of a metric and proof of its scope are separate. A suffix
    # the host cannot translate still belongs to the original measurement.
    measure['restriction'] = match['scope'].lstrip(' \t\r\n，,。；;：:、') or match['scope'].strip()
    _record_day(measure, _DAY_SCOPE.fullmatch(measure['restriction']))
    return measure


def _record_day(measure, day):
    from datetime import date

    if day:
        try:
            measure['day'] = date.fromisoformat(day[1]).isoformat()
        except ValueError:
            pass


def bind_proposed_analysis_obligations(loop, root, arguments):
    """Check the actual start action against its proposed original source spans."""
    from .deliveries import validate_business_scope

    intake = root.get('request_upload_sources', {})
    datasets = arguments['datasets']
    proposals = arguments.get('obligations')
    if proposals is not None and (not isinstance(proposals, list) or not 1 <= len(proposals) <= 32):
        raise ContractError('business_obligations', '原问义务提议必须为有界清单。', recoverability='correct_proposal')
    original = root['original_text']
    request_text = _without_upload_footer(original, intake)
    # A uniquely named operand in the bounded original request still belongs
    # to that request if the proposed business drops it or adds a standby.
    # This only retains the original obligation. Actual start/read admission
    # still requires its own independently checked business and arguments.
    clauses_by_name = {name: original_analysis_clauses(root, name)
                       for name in dict.fromkeys([*datasets, *intake])}
    named = [name for name, upload in intake.items() if any(_verify_proposed_measurement(clause, upload['filename'], False)
             for clause in clauses_by_name[name])]
    original_operand = named[0] if len(named) == 1 else None
    if original_operand and (original_operand not in datasets or proposals and
                             not any(p.get('dataset') == original_operand for p in proposals if isinstance(p, dict))):
        proposals = [{'dataset': original_operand, 'source_text': clause}
                     for clause in clauses_by_name[original_operand]]
    proposed_names = dict.fromkeys([*datasets, *([original_operand] if original_operand else [])])
    proposals = proposals or [{'dataset': name, 'source_text': clause}
                              for name in proposed_names for clause in clauses_by_name[name]]
    sources, bindings = {}, {}
    workspace = loop.context.workspace
    for proposal in proposals:
        fields(proposal, {'dataset', 'source_text'}, {'scope'})
        name = text(proposal['dataset'], limit=128)
        quote = text(proposal['source_text'], limit=128000)
        offset = original.find(quote)
        if (name not in datasets and name != original_operand
                or offset < 0 or original.find(quote, offset + 1) >= 0):
            raise ContractError('business_obligation_origin', '义务未绑定该业务的唯一原问片段。', recoverability='correct_proposal')
        if request_text[offset:offset + len(quote)] != quote:
            raise ContractError('business_obligation_origin', '上传附注不能充当原问义务。', recoverability='correct_proposal')
        upload = intake.get(name, {})
        identity = upload.get('identity') or workspace._publication_data_identity(name)
        quoted_action = quote.strip().rstrip('。！？!?；;')
        filename = upload.get('filename', name)
        sole_upload = bool(upload) and len(intake) == 1
        if not identity or not any(
                clause.rstrip('。！？!?；;') == quoted_action or (
                    _positive_source_clause(quoted_action, filename, sole_upload)
                    and clause.removeprefix('另外').removeprefix('另').lstrip().startswith(quoted_action))
                for clause in clauses_by_name[name]):
            continue
        if not workspace._receipt_identity_matches(name, identity):
            raise ContractError('business_obligation_version', '本轮附件版本已变化。', recoverability='correct_proposal')
        measures = _verify_source_measurements(quote, filename, sole_upload)
        if not measures or not upload and all(not m['quantity'] and not m.get('restriction') for m in measures):
            sources[name] = identity
            bindings.setdefault(name, {'filename':filename, 'measurements':[]})
            continue  # An open method still needs an actual C14 slot.
        for measure in measures:
            measure.update(original_text=quote, source_start=offset)
            if measure['quantity']:
                _bind_measurement_columns(measure, workspace._native_input_schema(name) or {})
            if 'scope' in proposal:
                scope = validate_business_scope(proposal['scope'], required=True, measurement=True)
                scope.setdefault('metrics', [])
                scope.setdefault('parameters', {})
                if scope != request_measurement_scope(name, measure):
                    measure['unresolved_operand'] = quote
                    measure.pop('parameters', None)
        sources[name] = identity
        bindings.setdefault(name, {'filename':filename, 'measurements':[]})['measurements'].extend(measures)
    remainder = _uncovered_measurement_spans(root, [
        item for dataset in bindings.values() for item in dataset['measurements']
        if item['quantity'] and ('parameters' in item or not _restricted(item))])
    # A separate reference to another upload cannot change an explicitly
    # identified dataset's measurement unless it also refers to that dataset.
    for name, binding in bindings.items():
        for measure in binding['measurements']:
            if not measure['quantity'] or _restricted(measure) and 'parameters' not in measure:
                continue
            unresolved = [span for span in remainder
                          if not _independent_measurement_span(root, span, name, bindings)]
            if unresolved:
                measure['unverified_scope'] = unresolved
                measure.pop('parameters', None)
    return sources, bindings


def _bind_measurement_columns(measure, columns):
    exact = [[column for column in columns if column.casefold() == metric.casefold()]
             for metric in measure['metrics']]
    if any(len(values) != 1 for values in exact):
        measure['unresolved_operand'] = measure['original_text']
        return
    measure['metrics'] = [values[0] for values in exact]
    if measure.get('day') and 'unresolved_operand' not in measure:
        from pandas.api.types import is_datetime64_any_dtype
        dates = [column for column, dtype in columns.items() if is_datetime64_any_dtype(dtype)]
        if len(dates) == 1:
            day = measure['day']
            measure['parameters'] = {'start_date':day, 'end_date':day, 'filters':{'date_column':dates[0]}}


def _upload_reference_lines(intake):
    return {'分析文件: ' + ticket['filename'] for ticket in intake.values()}


def _without_upload_footer(original, intake):
    """Blank the browser's file annotations, preserving canonical offsets."""
    footers = _upload_reference_lines(intake)
    return ''.join(re.sub(r'[^\r\n]', ' ', line) if line.rstrip('\r\n') in footers else line
                   for line in original.splitlines(keepends=True))


def _uncovered_measurement_spans(root, measures):
    """Return exact original ranges outside the verified proposals."""
    original = _without_upload_footer(root['original_text'], root.get('request_upload_sources', {}))
    covered = sorted((m['source_start'], m['source_start'] + len(m['original_text'])) for m in measures)
    uncovered = []
    end = 0
    heading = root.get('local_history_reference', {}).get('heading_span')
    for start, stop in [*covered, (len(original), len(original))]:
        if end < start:
            raw = original[end:start].strip()
            gap = re.sub(r'(?:^|(?<=[。；;！？!?，,]))\s*另(?:外)?$', '', raw) if start < len(original) else raw
            joined = gap != raw
            gap = gap.strip(' \t\r\n，,。；;！？!?')
            contextual = heading and not end and joined and gap == original[slice(*heading)].strip()
            if gap and not contextual:
                uncovered.append(gap)
        end = max(end, stop)
    return uncovered


def _source_operand(name):
    return r'[`“「"]?' + re.escape(name) + r'[`”」"]?(?![A-Za-z0-9_.-])'


def _positive_source_clause(clause, name, attachment):
    subject = _source_operand(name)
    named = r'(?:(?:' + _ATTACHMENT + r')\s*)?' + subject
    if attachment:
        named = r'(?:' + named + r'|(?:' + _ATTACHMENT + r')(?!\s*[`“「"]?[\w.-]+\.[A-Za-z0-9]+))'
    return bool(re.match(_REQUEST + r'(?:计算|统计|分析|读取|查看|报告|对比|比较|汇总|calculate|compute|analyze)\s*'
                         r'(?:(?:现有|当前|已加载的)\s*)?' + named, clause.strip(), re.IGNORECASE))


def original_analysis_clauses(root, name):
    """Positive original actions whose grammatical operand is this object."""
    intake = root.get('request_upload_sources', {})
    upload = intake.get(name)
    original = _without_upload_footer(root['original_text'], intake)
    heading = root.get('local_history_reference', {}).get('heading_span')
    if heading and heading[0] == 0 and original[heading[1]:].lstrip().startswith(('，', ',')):
        original = original[heading[1]:].lstrip(' ，,')
    clauses = [match[0].strip() for match in _CLAUSES.finditer(original) if match[0].strip()]
    named = [clause for clause in clauses if _positive_source_clause(
             clause, upload['filename'] if upload else name, bool(upload) and len(intake) == 1)]
    if named or not upload:
        return named
    # The user's explicit attachment-set operand can bind the named input set.
    # An annotation supplies identity only. A general calculation request with
    # a ticket attached leaves its data source unbound.
    count = len(intake)
    counts = [str(count)]
    if count < 10:
        counts.append('零一二三四五六七八九'[count])
    if count == 2:
        counts.append('两')
    current_set = r'(?:当前|本轮)\s*(?:上传的|(?:' + '|'.join(counts) + r')个来源)'
    all_sources = re.compile(_REQUEST + r'(?:分别)?(?:分析|对比|比较)\s*' + current_set + r'(?P<detail>[^，,。；;\n]*)')
    references = _upload_reference_lines(intake) & set(root['original_text'].splitlines())
    if references != _upload_reference_lines(intake):
        return []
    if any(re.search(_source_operand(upload['filename']), clause, re.IGNORECASE) for clause in clauses):
        return []  # A separate file mention must be resolved by its own clause.
    current_set = [clause for clause in clauses if (match := all_sources.match(clause))
                   and not re.search(r'\.[A-Za-z0-9]+', match['detail'])]
    return current_set or _implied_fresh_upload_clauses(root)


def _implied_fresh_upload_clauses(root):
    """Positive clauses whose sole possible data object is this request's upload.

    The browser's attachment annotation supplies identity only. When the
    request carries exactly one verified upload, every literal attachment
    mention stays inside that annotation, and a positive calculation clause's
    grammatical operand names no data object at all, the clause binds the
    upload as the implied input of this request's own new business. Standby
    attachments, explicitly-not-computing requests and any named or
    attachment-set clause keep their own original boundaries.
    """
    intake = root.get('request_upload_sources', {})
    if len(intake) != 1:
        return []
    original = _without_upload_footer(root['original_text'], intake)
    clauses = [match[0].strip() for match in _CLAUSES.finditer(original) if match[0].strip()]
    if not clauses or any(re.search(_source_operand(ticket['filename']), clause, re.IGNORECASE)
                          for ticket in intake.values() for clause in clauses):
        return []  # A separate file mention must be resolved by its own clause.
    return [clause for clause in clauses
            if _IMPLIED_INPUT_CLAUSE.match(clause) and not _IMPLIED_INPUT_EXCLUDE.search(clause)]


def upload_input_requested(root, name, action, target=None):
    """Verify the original attachment operand and, for a new alias, its name."""
    uploads = root.get('request_upload_sources', {})
    filename = _source_operand(uploads[name]['filename'])
    operand = r'(?:(?:' + _ATTACHMENT + r')\s*)?' + filename
    if len(uploads) == 1:
        operand = r'(?:' + operand + r'|(?:' + _ATTACHMENT + r')(?!\s*[`“「"]?[\w.-]+\.[A-Za-z0-9]+))'
    original = _without_upload_footer(root['original_text'], uploads)
    if action == 'read_file':
        return bool(original_analysis_clauses(root, name))
    if action == 'load_data' and target == name:
        # The fresh sole-upload business binds its implied input through the
        # same clause owner; the attachment is already loaded under this name.
        return bool(_implied_fresh_upload_clauses(root))
    change = r'(?:(?:把|将)\s*[^，,。；;]+?\s*)?改用\s*' + operand
    load = r'(?:加载|载入|导入)(?:为|到|至|成)?\s*'
    if action == 'load_data':
        requested = (operand + r'(?:\s*请先)?\s*' + load + _source_operand(target)
                     + r'|' + change + r'\s*[，,]\s*' + load + _source_operand(target))
    else:
        requested = (r'(?:(?:把|将)\s*)?' + operand + r'\s*(?:替换|更新|回载|恢复到|载入|加载)|'
                     + change + r'|' + operand + r'\s*是[^，,。；;]*新版')
    return bool(re.search(r'(?:^|[，,。；;！？!\n])\s*' + _REQUEST + r'(?:(?:把|将)\s*)?(?:' + requested + r')', original, re.IGNORECASE))


def _independent_measurement_span(root, span, name, bindings):
    """Prove separation only for a closed operation on an explicit subject."""
    upload_subjects = {dataset for dataset, ticket in root.get('request_upload_sources', {}).items()
                       if re.match(r'(?:另附\s*)?' + _source_operand(ticket['filename']), span, re.IGNORECASE)}
    if upload_subjects and name not in upload_subjects and not re.search(_source_operand(name), span, re.IGNORECASE):
        return True
    sibling = re.fullmatch(r'另(?:外)?\s*(?:请\s*)?(?:给出|计算|统计)\s*同一附件的\s*(.+)', span)
    if sibling and bindings.keys() == {name}:
        measure = _literal_measurement(sibling[1])
        return bool(measure and not _restricted(measure))
    measure = _continued_measurement(root, span, require_subject=True)
    subject = _history_subject(root)
    return bool(measure and not _restricted(measure) or subject and re.fullmatch(
        r'请把' + subject + r'的(?:旧答|正式答复)改成[^，,。；;\n]+', span, re.IGNORECASE))


def _history_subject(root):
    from ..request_language import HISTORICAL_DEMONSTRATIVE, history_operand

    names = root.get('local_history_reference', {}).get('names', [])
    if not names:
        return ''
    subject = history_operand('(?:' + '|'.join(map(re.escape, names)) + ')')
    return subject + r'(?:' + HISTORICAL_DEMONSTRATIVE + r')?'


def _continued_measurement(root, span, *, require_subject=False):
    subject = _history_subject(root)
    prefix = (r'(?:沿用|继续|计算)?' + subject
              + r'(?:的当前附件|，沿用(?:换源后的|当前)附件)?[，,]\s*') if subject else ''
    if require_subject and not prefix:
        return None
    if prefix and not require_subject:
        prefix = '(?:' + prefix + ')?'
    match = re.fullmatch(prefix + r'(?:补|再计算|计算|统计)\s*(?:当前附件(?:的)?)?(?P<measure>.+)',
                         span.strip().rstrip('。！？!?；;'), re.IGNORECASE)
    return _literal_measurement(match['measure'].strip()) if match else None


def uncovered_request_measurements(root):
    """Preserve the original remainder until another verified business binds it."""
    _, bindings = request_analysis_delivery_bindings(root)
    if not analysis_obligation_sources(root):
        return []
    measures = [m for binding in bindings.values() for m in binding['measurements']]
    return _uncovered_measurement_spans(root, measures) if measures else []


def _verify_proposed_measurement(quote, filename, sole_upload):
    measures = _verify_source_measurements(quote, filename, sole_upload)
    return measures[0] if measures else None


def _verify_source_measurements(quote, filename, sole_upload):
    # Only verify a bounded calculation on the object chosen by the action.
    # The quote cannot select an upload or manufacture another business.
    name = _source_operand(filename)
    source = r'(?:(?:' + _ATTACHMENT + r')\s*)?' + name
    if sole_upload:
        source = '(?:' + source + '|' + _ATTACHMENT + ')'
    prefix = re.match(r'\s*' + _REQUEST + r'(?:计算|统计|报告|给出|calculate|compute)\s*(?:(?:现有|当前|已加载的)\s*)?'
                      + source + r'\s*', quote, re.IGNORECASE)
    if not prefix:
        return []
    tail = re.sub(r'^\s*(?:表|数据集)?\s*(?:的\s*)?(?:实际\s*)?', '', quote[prefix.end():])
    tail = tail.strip().rstrip('。！？!?；;，,').strip()
    day = _INLINE_DAY.match(tail)
    if not day and (parts := re.split(r'\s*(?:和|及|与|以及)\s*', tail)) and len(parts) > 1:
        measures = [_literal_measurement(part) for part in parts]
        if all(measure and not _restricted(measure) for measure in measures):
            return measures
    measure = _literal_measurement(tail[day.end():] if day else tail)
    if day:
        if measure is None:
            measure = {'quantity':None, 'metrics':[], 'unresolved_operand':tail}
        if 'restriction' in measure:
            measure['unresolved_operand'] = tail
        measure['restriction'] = tail
        _record_day(measure, day)
    if measure is None:
        measure = {'quantity':None, 'metrics':[], 'unresolved_operand':tail}
        if limit := _SCOPE_CLAUSE.search(tail):
            measure['restriction'] = limit['scope']
            _record_day(measure, _DAY_SCOPE.fullmatch(limit['scope']))
    return [measure]


def analysis_obligation_sources(root):
    if not root or root.get('local_analysis_binding_version') != 4:
        return {}
    sources = root.get('local_analysis_sources', {})
    return sources if sources.keys() == root['local_analysis_binding'].keys() else {}


def request_analysis_delivery_bindings(root):
    sources = analysis_obligation_sources(root)
    bindings = root.get('local_analysis_binding', {}) if sources else {}
    proof = root.get('business_continuation', {}).get('measurement_binding', {})
    return {**sources, **proof.get('source_data_identities', {})}, {**bindings, **proof.get('bindings', {})}


def _restricted(measure):
    return any(key in measure for key in ('restriction', 'day', 'unresolved_operand', 'unverified_scope'))


def scoped_analysis_deliveries(root):
    sources = analysis_obligation_sources(root)
    return [request_measurement_scope(name, measure)
            for name in sources for measure in root['local_analysis_binding'][name]['measurements']
            if 'parameters' in measure]


def request_measurement_scope(name, measure):
    return {'datasets': [name], 'quantity': measure['quantity'],
            'metrics': measure['metrics'], 'parameters': measure.get('parameters', {})}


def _confirmed_restriction_deliveries(root, name, measure, parameters=None):
    """Reuse the existing effective-scope projection after a real confirmation."""
    confirmed = root.get('confirmed_necessary_scope', {})
    original = analysis_obligation_sources(root).get(name)
    if not original or root.get('source_data_identities', {}).get(name) != original:
        return set()
    opaque = 'unresolved_operand' in measure
    restriction = measure.get('unresolved_operand', measure.get('restriction'))
    spans = measure.get('unverified_scope', []) + ([restriction] if restriction else [])
    if not spans or not all(any(
            ref['source_message_ref'] == root['source_message_ref'] and span in ref['original_text']
            for ref in confirmed.get('explicit_limits', [])) for span in spans):
        return set()
    deliveries = set()
    for result in confirmed['results']:
        scope = result['scope']
        if scope.get('datasets') != [name] or not scope.get('quantity'):
            continue
        if not opaque and (scope['quantity'] != measure['quantity'] or scope.get('metrics', []) != measure['metrics']):
            continue
        scope_parameters = scope.get('parameters', {})
        day = measure.get('day')
        if day and (scope_parameters.get('start_date') != day or scope_parameters.get('end_date') != day):
            continue
        if parameters is not None and any(scope_parameters.get(k) != v for k, v in parameters.items()):
            continue
        if any(scope_parameters.get(key) for key in ('start_date', 'end_date', 'period_a', 'period_b', 'filters')):
            deliveries.add(result['need_id'])
    return deliveries
