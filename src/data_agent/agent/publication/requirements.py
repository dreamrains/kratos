"""Canonical request identities in the existing AnalysisSessionState ledger.

Semantic operations are intent proposals; exact origin validates identity,
not their linguistic interpretation. This module does not decide completion.
"""
from copy import deepcopy
import hashlib
import re

from data_agent.session.history import CanonicalHistorySnapshot, _history_sha256
from data_agent.file_formats import SUPPORTED_DATA_EXTENSIONS
from .contracts import ContractError, rendered_product_refs, fields, text, encode, digest

KINDS = {"result", "knowledge", "presentation", "conditional_action", "gap", "request"}
ORIGIN = "canonical_requirement.v4"
LOCAL_ANALYSIS_BINDING_VERSION = 5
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


def _history(snapshot):
    if (not isinstance(snapshot, CanonicalHistorySnapshot) or type(snapshot.revision) is not int
            or snapshot.revision < 0 or snapshot.message_count != len(snapshot.messages)
            or snapshot.sha256 != _history_sha256(snapshot.messages)):
        raise ContractError("requirement_history", "需求必须来自完整且摘要匹配的规范历史。")
    return snapshot.messages


def _source(snapshot, ref):
    from data_agent.agent.context import get_current_context
    context = get_current_context()
    return _request_source_reader(snapshot, context.session_id if context else None)(ref)


def _request_source_reader(snapshot, session_id, *, verified_history=None):
    """Read requested originals through the same verified snapshot."""
    from data_agent.session.public_messages import _expanded_public_history

    messages = _history(snapshot)
    def index(rows):
        sources = {}
        for message in rows:
            ref = message.get('request_id')
            if (isinstance(ref, str) and message.get('role') == 'user' and not message.get('inherited_from')
                    and isinstance(message.get('content'), str)):
                sources[ref] = None if ref in sources else message['content']
        return sources

    live = index(messages)
    archived = None

    def resolve(ref):
        nonlocal archived
        if ref not in live and archived is None and session_id is not None:
            try:
                archived = index(verified_history if verified_history is not None else
                                 _expanded_public_history(messages, session_id, strict=True))
            except (ValueError, OSError, KeyError, TypeError) as exc:
                raise ContractError('requirement_archive_digest', str(exc)) from exc
        sources = live if ref in live else archived or {}
        if ref not in sources:
            raise ContractError('requirement_source', '需求没有唯一的真实用户消息来源。')
        if sources[ref] is None:
            raise ContractError('requirement_source', '原用户消息身份重复。')
        return sources[ref]
    return resolve


def canonical_request_sources(snapshot, refs, session_id, *, verified_history=None):
    resolve = _request_source_reader(snapshot, session_id, verified_history=verified_history)
    return {ref: resolve(ref) for ref in refs}


def current_publication_requirement(requirement):
    return bool(requirement.get('request_root')
                or requirement.get('presentation_role') == 'style' and requirement.get('source_answer_id'))


def presentation_applies(requirement, current_request_id):
    return not (requirement.get("presentation_role") == "style"
        and requirement.get("presentation_scope") == "turn"
        and requirement.get("source_message_ref") != current_request_id)


def current_presentation_style(requirements, current_request_id):
    """Project the current registered preference; per-turn style takes priority."""
    styles = [r for r in requirements if r.get('lifecycle_status') == 'active'
              and r.get('presentation_role') == 'style' and r.get('presentation_style')
              and r.get('presentation_scope') in {'turn', 'session'}
              and presentation_applies(r, current_request_id)]
    current = [r for r in styles if r['presentation_scope'] == 'turn']
    return (current or styles)[-1]['presentation_style'] if styles else None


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


def propose_necessary_scope(loop, frame, proposal, *, effective=None):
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
    def resolve(part):
        nonlocal effective
        results=[]
        for result in part['results']:
            scope = validate_business_scope(result['scope'],required='quantity' in result['scope'],
                                            measurement='quantity' in result['scope'])
            resolved={'source':frame.source_origin(result['source_ref']), 'meaning':text(result['meaning'],limit=512),
                      'scope':deepcopy(scope)}
            if 'replaces' in result:
                if request_owned:
                    raise ContractError('necessary_scope_owner','具名更替须有同一实际业务；未选业务的原请求不能借旧业务更替范围。',
                        fault_scope='call',recoverability='correct_proposal')
                if effective is None:
                    effective = load_confirmed_scope_requirements(state, load_canonical_history(loop.session_id))
                resolved['replaces']=resolve_necessary_replacement(effective,owner_id,result['replaces'])
            results.append(resolved)
        return {'results':results,'explicit_limits':[frame.source_origin(ref) for ref in part['explicit_limit_refs']]}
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
    if effective is not None:
        result_sets = [c['results'] for c in choices]
        if payload.get('multi_select'):
            result_sets = [[result for group in result_sets for result in group]]
        for results in result_sets:
            _validate_necessary_replacement_set(effective, results)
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
    _retain_scope_metric_parameters(result)
    return result


def _retain_scope_metric_parameters(scope):
    if 'metrics' not in scope:
        return
    params = scope.get('parameters', {})
    for key in ('source_unit_columns', 'formula_unit_columns', 'comparison_formulas'):
        if key in params:
            params[key] = {k: v for k, v in params[key].items() if k in scope['metrics']}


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
            _retain_scope_metric_parameters(result['scope'])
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


def _group_necessary_replacements(results):
    grouped = {}
    for result in results:
        if before := result.get('replaces'):
            grouped.setdefault(before['need_id'], {}).setdefault(encode(before),
                {'before': before, 'results': []})['results'].append(result)
    return {need: list(groups.values()) for need, groups in grouped.items()}


def _validate_necessary_replacement_set(requirements,results):
    """Check a possible visible selection before recording any confirmation."""
    targets={r['need_id']:r for root in requirements
             for r in root.get('confirmed_necessary_scope',{}).get('results',[])
             if r['owner_requirement_id']==root['id']}
    deltas={}
    for nid,groups in _group_necessary_replacements(results).items():
        if nid not in targets:raise ContractError('necessary_scope_target','被替换原必要项已经失效。')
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
        verified_tasks, originals = {}, {}

        def original_receipt(receipt):
            rid = receipt['id']
            if rid not in originals:
                _, checked, result, binding = load_receipt_result(session_id=context.session_id,
                    receipt_id=rid, operation=receipt['tool_name'] in OPERATION_TOOLS)
                proof = {'receipt_id': checked['id'], 'detail_ref': deepcopy(checked['detail_ref']),
                         'result_sha256': binding['result_sha256']}
                originals[rid] = checked, result, binding, proof
            return originals[rid]

        non_exploratory = [receipt for receipt in state.tool_receipts if not receipt.get('exploration_only')]
        for task in tasks:
            deliveries, references = set(), []
            for receipt in non_exploratory:
                if any(receipt.get(key) != task.get(task_key) for key, task_key in
                       (('task_id', 'id'), ('task_plan_id', 'plan_id'), ('plan_id', 'analysis_plan_id'),
                        ('plan_sha256', 'plan_sha256'), ('step_id', 'step_id'))) or not business_receipt_current(state, receipt):
                    continue
                checked, result, _, proof = original_receipt(receipt)
                if isinstance(result, dict) and result.get('status') == 'partial':
                    return None
                deliveries.update(checked.get('required_delivery_ids', []))
                references.append(proof)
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
        originals.clear()
        by_id = {r['id']: r for r in state.answer_requirements}
        owned = [receipt for receipt in non_exploratory if receipt.get('plan_id') and receipt.get('step_id')
                 and any(by_id.get(rid, {}).get('business_requirement_id', rid) == owner['id']
                         for rid in receipt.get('requirement_ids', []))]
        sources = {}
        for name in names:
            identity = owner['source_data_identities'][name]
            if (not context.workspace._receipt_identity_matches(name, identity)
                    or not context.workspace._publication_persisted_identity_matches(name, identity)):
                return None
            matches = []
            for receipt in owned:
                if (receipt.get('data_identities', {}).get(name) != identity
                        or not business_receipt_current(state, receipt)):
                    continue
                _, _, binding, proof = original_receipt(receipt)
                if binding['data_identities'].get(name) == identity:
                    matches.append(proof)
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

    def keep_remainders(nid, goal, results):
        del goals[nid]
        retained = []
        for index, result in enumerate(results):
            key = nid if index == 0 else need_id(nid, 'remaining', result['scope'])
            goals[key] = dict(deepcopy(goal), result=result)
            retained.append(key)
        return retained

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
                propagate(nid, keep_remainders(nid, goal, kept))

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
            selected_values={c['value'] for c in selected};replacements=[]
            for choice in necessary_scope_choices(payload):
                if choice['value'] not in selected_values:continue
                for index,result in enumerate(choice['results']):
                    result=deepcopy(result)
                    if result.get('replaces'):
                        replacements.append(result)
                    else:
                        result.pop('replaces', None)
                        nid=need_id(rid,record.confirmation_id,choice['value'],index)
                        goals[nid]={'owner':rid,'result':result,'confirmation_id':record.confirmation_id,
                            'response_id':record.response_id,'identities':deepcopy(binding['objects'])}
                        views[rid]['ids'].append(nid)
            for nid,groups in _group_necessary_replacements(replacements).items():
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
                remaining = keep_remainders(nid, goal, kept)
                new_ids=[]
                for group in groups:
                    for index,result in enumerate(group['results']):
                        result.pop('replaces')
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


def load_confirmed_scope_requirements(state, history, *, exclude_confirmation_id=None, confirmation_records=None,
                                      amendment_ownership=None):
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
    return _project_scope_amendments(state, history, effective, records, order, ownership=amendment_ownership)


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


def register_rewrite_style(state, history, root, audience, scope):
    """Persist the style selected by the current typed rewrite transaction."""
    request_id = root['source_message_ref']
    source = _source(history, request_id)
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
            lifecycle_status='active', origin=ORIGIN, business_scope={}, source_message_ref=request_id,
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


def project_requirements(state, snapshot, bindings, *, verified_history=None):
    from data_agent.agent.context import get_current_context
    context = get_current_context()
    resolve = _request_source_reader(snapshot, context.session_id if context else None, verified_history=verified_history)
    if not isinstance(bindings, dict) or set(bindings) - {r.get("id") for r in state.answer_requirements}:
        raise ContractError("requirement_binding", "绑定包含未知需求。")
    result = []
    for req in state.answer_requirements:
        if req.get("origin") != ORIGIN:
            raise ContractError("legacy_requirements", "旧需求不转换为当前运行协议。")
        binding = deepcopy(bindings.get(req["id"], {}))
        fields(binding, set(), {"claim_ids","context_claim_ids","product_claim_ids","product_artifact_ids","product_effect_ids","direct_product_refs","display_product_refs","artifact_ids","effect_ids","open_purposes","gap","gap_context","pending_deliveries","uncovered_request_spans"})
        projected = dict(id=req["id"], text=req["original_text"], source_turn=req["source_message_ref"],
            claim_ids=[], artifact_ids=[], open_purposes=[], gap=None, withdrawn=req["lifecycle_status"] == "withdrawn")
        result.append(projected)
        try:
            source = resolve(req["source_message_ref"])
            if source[req["source_start"]:req["source_end"]] != req["original_text"]:
                raise ContractError("requirement_origin", "需求原文身份已改变。")
            for ref in req.get("continuation_refs", []):
                if resolve(ref["source_message_ref"])[ref["source_start"]:ref["source_end"]] != ref["original_text"]:
                    raise ContractError("requirement_origin", "续问复用的原文身份已改变。")
        except (ContractError,OSError,KeyError,TypeError,ValueError):
            projected['gap'] = {"status":"evidence_insufficient","reason":"无法在当前规范历史核实该需求的唯一原文来源。"}
            continue
        if req.get("scope_issue"):
            projected['gap'] = {"status":"failed","reason":"unresolved_business_scope: "+req["scope_issue"]["reason"]}
            continue
        if req.get("presentation_role") == "constraint":
            if binding: raise ContractError("constraint_binding", "全篇约束没有独立交付绑定。")
            projected.update(source_request=source, answer_constraint=True)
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
        projected.update(source_request=source, open_purposes=purposes, gap=gap,
            **{key: binding.get(key, []) for key in ('claim_ids','context_claim_ids','artifact_ids','effect_ids')})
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
                changes = business.get('business_changes', ())
                projected['business_context']={'original_request':business['original_text'],
                    'owner_id':business['id'],
                    'source_data_identities':deepcopy(business.get('source_data_identities', {})),
                    'effective_changes':list(dict.fromkeys(resolve(change['source_message_ref']) for change in changes)),
                    'current_request':source,
                    'hypothesis_sets':[{k:deepcopy(ref[k]) for k in ('id','dataset','sha256','source_data_identity')}
                        for ref in state.hypothesis_sets if ref.get('business_requirement_id')==business_id],
                    'source_changes':[deepcopy(change) for change in changes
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
        if req.get('confirmed_necessary_scope'):
            projected['necessary_scope']=deepcopy(req['confirmed_necessary_scope'])
        for key in ('product_claim_ids','product_artifact_ids','product_effect_ids','direct_product_refs',
                    'gap_context','pending_deliveries','uncovered_request_spans'):
            if binding.get(key):projected[key] = binding[key]
        if 'display_product_refs' in binding:
            projected['display_product_refs'] = binding['display_product_refs']
        if is_style:
            projected['answer_style']={'style':req.get('presentation_style','plain'),
                'scope':req.get('presentation_scope','turn'),
                'source_requirement_ids':[r['requirement_id'] for r in req.get('context_sources',[])]}
            if req.get('source_answer_id'): projected['answer_style']['source_answer_id']=req['source_answer_id']
    return result


def resolve_confirmation(current_request, *, records=None):
    """Read a durable choice against a fresh host-built request, not model text."""
    from data_agent.agent.context import get_current_context
    from data_agent.agent.confirmation.models import ConfirmationRequest, ConfirmationStatus, AnswerMode
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.confirmation.decision import DECISION_KINDS
    from data_agent.agent.confirmation.runtime import confirmation_reference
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


def business_task_binding(context, *, unfinished=False, data=None, history=None, verified_history=None):
    """Fresh original task/versions for host-produced business choice cards."""
    from data_agent.session.history import load_canonical_history
    state=context.analysis_state
    history = history if history is not None else load_canonical_history(context.session_id)
    members = [r for r in state.answer_requirements
               if r.get('request_root') and r.get('lifecycle_status') == 'active']
    outcomes = {}
    if unfinished:
        from data_agent.config import get_config
        from data_agent.session.public_messages import _expanded_public_history
        from .history_origins import CanonicalAnswerOrigins
        from .accepted_answers import read_answer

        query = CanonicalAnswerOrigins(state, lambda ref: read_answer(context.session_id, ref),
                                       sessions_root=get_config().sessions_resolved)
        if verified_history is None:
            verified_history = _expanded_public_history(history.messages, context.session_id, strict=True)
        for origin in query.scan(verified_history, request_sources={row['source_message_ref'] for row in members}):
            outcomes.update((row['requirement_id'], row['status']) for row in origin.answer['requirement_outcomes'])
    roots = [r for r in members if r.get('business_requirement_id') == r['id']
             and (not unfinished or any(outcomes.get(m['id']) not in {'answered','withdrawn'}
                 for m in members if m.get('business_requirement_id') == r['id']))
             and (data is None or any(data in target_datasets(m)
                 for m in members if m.get('business_requirement_id') == r['id']))]
    originals = canonical_request_sources(history, {r['source_message_ref'] for r in roots},
                                          context.session_id, verified_history=verified_history)
    for root in roots:
        original=originals[root['source_message_ref']]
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
        measure = _continued_measurement(owner, quote)
        if (not measure or _restricted(measure) or scope.get('parameters') or
                scope['quantity'] != measure['quantity'] or scope.get('metrics', []) != measure['metrics']):
            measure = {'quantity':scope['quantity'], 'metrics':scope.get('metrics', []),
                       'unresolved_operand':quote}
        measure.update(original_text=quote, source_start=offset)
        identities[dataset] = expected
        bindings.setdefault(dataset, {'filename':dataset, 'measurements':[]})['measurements'].append(measure)
    return {'source_data_identities': identities, 'bindings': bindings}


def business_receipt_current(state, receipt, _seen=frozenset(), *, business_id=None):
    """Current business/source membership, separate from product-byte proof."""
    if receipt.get('exploration_only') or receipt.get('id') in _seen or len(_seen)>=64:return False
    seen=_seen | {receipt.get('id')}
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
                      request_id=None, allow_original_duties=True):
    from .deliveries import (matches_withdrawn_scope, project_comparison_charts, project_original_comparisons,
                             project_deliveries,
                             project_original_measurements, OPEN_KINDS)
    if catalogue_projection is None:
        catalogue_projection=project_deliveries(state.answer_requirements,claims,artifacts,effects=effects,
                                               product_gaps=product_gaps,state=state)
    catalogue_rows, projection = catalogue_projection
    source_answers = source_answers or {}
    rendered = {aid: rendered_product_refs(answer) for aid, answer in source_answers.items()}
    bindings={}
    for req in state.answer_requirements:
        if req.get("lifecycle_status")!="active": continue
        binding={};bindings[req["id"]]=binding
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
            excluded = {row['id'] for row in catalogue_rows
                        if row['claim_ids'] and any(
                            all(matches_withdrawn_scope(owner, row, declared=True) for owner in owned[rid][1])
                            for rid in row['receipt_ids'] if rid in owned)}
            binding['context_claim_ids'] = [c['id'] for c in claims if c['id'] not in excluded
                and c['basis_refs'] and all(p['receipt_id'] in owned for p in c['basis_refs'])]
            binding['product_artifact_ids'] = [a['id'] for a in artifacts if a.get('target', {}).get('receipt_id') in owned]
            binding['product_effect_ids'] = [e['id'] for e in effects if e['receipt_id'] in owned
                and e['action'] not in {'start_analysis','continue_analysis'}]
            # A selected revision can retain the original delivery identity.
            explicit = [projection[d['id']] for d in req.get('necessary_deliveries', []) if d['kind'] not in OPEN_KINDS]
            explicit.extend(projection[need] for need in req.get('necessary_delivery_refs', []))
            resolved = [p for p in explicit if not p['gap'] and not p['has_alternatives']]
            for key in ('claim_ids', 'artifact_ids', 'effect_ids'):
                binding[key] = list(dict.fromkeys(ref for p in resolved for ref in p[key]))
            original_duties = project_original_measurements(req, owner_receipts,
                catalogue_rows, projection, product_gaps) if (
                    req['source_message_ref'] == request_id and allow_original_duties) else None
            if (not allow_original_duties and req['source_message_ref'] == request_id
                    and binding.get('gap') is None):
                # A continuation with no structured readback reads no old
                # member.  The named gap carries the legal shape for the next
                # proposal instead of letting an old product complete it.
                binding['gap'] = {'status': 'evidence_insufficient',
                    'reason': ('未提交 readback，未读取任何旧成员。请按 dataset、source_text、'
                               'quantity、metric 提交要读回的精确统计。')}
            if original_duties:
                excluded = original_duties['excluded_claims']
                binding['context_claim_ids'] = [ref for ref in binding['context_claim_ids'] if ref not in excluded]
                binding['claim_ids'] = list(dict.fromkeys([*(ref for ref in binding['claim_ids'] if ref not in excluded),
                                                          *original_duties['claim_ids']]))
                binding.update({key: original_duties[key] for key in ('pending_deliveries', 'uncovered_request_spans')})
                if original_duties['gap']:
                    binding['gap'] = original_duties['gap']
            if req['source_message_ref'] == request_id:
                comparison_refs, comparison_gaps = project_original_comparisons(req, claims, catalogue_rows, owned)
                binding['claim_ids'].extend(ref for ref in comparison_refs if ref not in binding['claim_ids'])
                if comparison_gaps:
                    binding.setdefault('pending_deliveries', []).extend(comparison_gaps)
                    binding['gap'] = binding.get('gap') or {
                        'status': 'not_computed', 'reason': '原问要求的逐源比较尚有未交付项。'}
                chart_refs, chart_gaps = project_comparison_charts(req, artifacts, owned)
                binding['artifact_ids'].extend(ref for ref in chart_refs if ref not in binding['artifact_ids'])
                if chart_gaps:
                    binding.setdefault('pending_deliveries', []).extend(chart_gaps)
                    binding.setdefault('gap', {'status': 'not_computed', 'reason': '原问要求的正式比较图未全部取得。'})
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
                                                    receipt_owners=receipt_owners, request_id=request_id)
            binding['display_product_refs'] = [ref for ref in display if ref in visible]
            binding['direct_product_refs'] = list(dict.fromkeys(ref for ref in
                [*direct, *(ref for p in resolved
                             for key in ('claim_ids', 'artifact_ids') for ref in p[key]),
                 *(original_duties['claim_ids'] if original_duties else ()),
                 *((comparison_refs + chart_refs) if req['source_message_ref'] == request_id else ())]
                if ref in visible))
            if unavailable and not (binding['context_claim_ids'] or binding['product_artifact_ids']):
                # A real attempted original product failed its current source
                # proof. Reuse the request-owned selector, never infer a need
                # from a producer or a public missing-proof descriptor. The
                # private rows come only from this collect's trust failure and
                # are never published as usable claims or durable proof grants.
                failed_rows=[g['_source_product'] for g in unavailable if '_source_product' in g]
                _,requested_failed=presentation_products(req,failed_rows,owner_receipts,business=original,
                                                         receipt_owners=receipt_owners, request_id=request_id)
                if requested_failed:
                    binding['gap']={'status':'evidence_insufficient',
                        'reason':'原请求所需实际产物的当前来源证明不可核，不能把未核原件当作可用结果。'}
            gaps = [p['gap'] for p in explicit if p['gap']]
            if gaps:
                binding['gap'] = {'status': 'evidence_insufficient', 'reason': '；'.join(g['reason'] for g in gaps)}
            alternatives = [p['label'] for p in explicit if p['has_alternatives']]
            if alternatives:
                reason = '同一必要范围存在多个有效候选，结果尚未确定：' + '、'.join(alternatives) + '。'
                if binding.get('gap'):
                    reason = binding['gap']['reason'] + reason
                binding['gap'] = {'status': 'evidence_insufficient', 'reason': reason}
            # Available products cannot create either a mandatory knowledge
            # paragraph or an unconditional requirement to compute. The
            # original request's one review judges conditional unknowns too.
            dependency = req.get('source_binding', {}).get('stale_source_dependencies')
            if dependency:
                binding['gap'] = {'status': 'evidence_insufficient', 'reason': '原业务所需派生对象仍依赖旧版来源，须在新来源重建。'}
            continue
    # A rewrite can reuse only the exact products of the staged accepted
    # answer. Its style shares the root's verified context and adds no duty.
    by_id = {r['id']: r for r in state.answer_requirements
             if r.get('request_root') and r.get('lifecycle_status') == 'active'}
    for req in state.answer_requirements:
        aid = req.get('source_answer_id')
        if req.get('lifecycle_status') != 'active' or not aid or not current_publication_requirement(req):
            continue
        binding = bindings[req['id']]
        answer = source_answers.get(aid)
        relations = req.get('context_sources', ())
        matched = [origin for relation in relations
                   if (origin := by_id.get(relation['requirement_id'])) is not None
                   and all(origin.get(k, {}) == relation.get(k, {}) for k in
                           ('source_message_ref', 'business_scope', 'source_data_identities'))]
        if not answer or not matched:
            binding['gap'] = {'status': 'evidence_insufficient', 'reason': '本次改写没有可核的准确原答及原目标。'}
            continue
        published = rendered[aid]
        selectable_claims = {cid for origin in matched for cid in bindings[origin['id']].get(
            'context_claim_ids', bindings[origin['id']].get('claim_ids', ()))}
        context = [c['id'] for c in claims if c['basis_refs']
                   and c['id'] in published['claim'] and c['id'] in selectable_claims]
        binding['context_claim_ids'] = context
        if req.get('request_root'):
            binding.update(claim_ids=context,
                artifact_ids=[a['id'] for a in artifacts if a['id'] in published['artifact']],
                effect_ids=[e['id'] for e in effects if e['id'] in published['effect']])
            if any(published[kind] - set(binding[kind + '_ids']) for kind in ('artifact', 'effect')):
                binding['gap'] = {'status': 'evidence_insufficient', 'reason': '原答案的准确图表或操作效果已不可用。'}
        source_ids = {r['id'] for r in answer['source_snapshot']['requirements'] if not r['withdrawn']}
        has_body = (answer.get('body') and not any(published.values()) and len(matched) == len(relations)
                    and all(origin['id'] in source_ids for origin in matched))
        root_context = next((bindings[origin['id']] for origin in by_id.values()
            if req.get('presentation_role') == 'style' and origin.get('source_answer_id') == aid
            and origin['source_message_ref'] == req['source_message_ref']), {})
        has_root_product = (not root_context.get('gap')
                            and (root_context.get('artifact_ids') or root_context.get('effect_ids')))
        if not (context or binding.get('artifact_ids') or binding.get('effect_ids') or has_body or has_root_product):
            binding['gap'] = {'status': 'evidence_insufficient', 'reason': '明确复用的原目标尚无当前同来源、范围和执行身份的核验上下文。'}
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


def _scope_amendment_target(requirements,original,before,*,owner):
    """Actual previous selected delta, or one currently proposed unclosed item."""
    if any(_amendment_overlap(r['scope'],before)
           for r in owner.get('confirmed_necessary_scope',{}).get('results',[])):
        raise ContractError('scope_amendment_target','真实已确认项继续原confirmation_id更替，不转成未封闭旧项。')
    business = next((r for r in requirements if r['id'] == original['business_requirement_id']), None)
    if business is None:
        raise ContractError('scope_amendment_owner','具名旧项的业务所有者不可核。')
    previous=[r for r in business.get('_scope_amendment_subjects',[])
              if r['original']==original and _amendment_overlap(r['subject'],before)]
    if not previous:return
    candidates=[part for row in previous for part in row['parts'] if part['scope']==before]
    if len(candidates)!=1:
        raise ContractError('scope_amendment_target','before不等于本原项最新真实选择，或该项已撤回/重叠。')


def verify_scope_amendment_targets(requirements, payload):
    by_id = {req['id']: req for req in requirements}
    for row in payload['amendments']:
        original = row['original']
        _scope_amendment_target(requirements, original, row['before'], owner=by_id[original['owner_requirement_id']])


def propose_scope_amendment(loop,frame,proposal,*,history=None,validate_target=True):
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
    state=loop.context.analysis_state
    history=history or load_canonical_history(loop.session_id)
    root=current_request_root(state,history.messages)
    owners=selected_business_owners(state,[root['id']] if root else [])
    if root is None or frame.request_id!=root['source_message_ref'] or len(owners)!=1:
        raise ContractError('scope_amendment_owner','先沿原业务事务选择实际同业务，不能借上一游标。')
    business=next(iter(owners))
    effective=load_confirmed_scope_requirements(state,history) if validate_target else state.answer_requirements
    amendments=[];total=0
    for row in proposal['amendments']:
        original=frame.original_span(loop,row['original_ref'],history=history)
        owner=_amendment_original_owner(effective,history,original)
        before=validate_business_scope(row['before'],required=True,measurement=True)
        after=[{'meaning':text(item['meaning'],limit=512),
                'scope':validate_business_scope(item['scope'],required=True,measurement=True)} for item in row['after']]
        if (original['business_requirement_id']!=business or not before.get('quantity')
                or any(not _amendment_subject(before,r['scope']) for r in after)):
            raise ContractError('scope_amendment_subject','具名范围变更不更换来源、度量、数量或方法。')
        if any(a['original']==original and _amendment_overlap(a['before'],before) for a in amendments):
            raise ContractError('scope_amendment_overlap','同次选择不能消费重叠旧项两次。')
        if validate_target:_scope_amendment_target(effective,original,before,owner=owner)
        amendments.append({'original':original,'change_source':frame.source_origin(row['source_ref']),
                           'before':before,'after':after})
        total+=len(after)
    if total>32:
        raise ContractError('scope_amendment_capacity','新必要项超过原32上限；不得截断。')
    return {'schema':AMENDMENT_SCHEMA,'requirement_id':root['id'],'business_requirement_id':business,
        'request_source':{k:deepcopy(root[k]) for k in ('source_message_ref','source_start','source_end','original_text')},
        'amendments':amendments,'explicit_limits':[frame.source_origin(ref) for ref in proposal['explicit_limit_refs']]}


def scope_amendment_binding(context,scope,payload,*,history=None):
    from data_agent.session.history import load_canonical_history
    from data_agent.config import get_config
    from .turns import current_request_root
    state=context.analysis_state
    history=history or load_canonical_history(context.session_id)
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


def _project_scope_amendments(state, history, requirements, records, order, *, ownership=None):
    """Pure replay of actual selected deltas; never close the whole old scope."""
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.config import get_config
    from .deliveries import validate_business_scope
    staged=deepcopy(requirements);by_id={r['id']:r for r in staged};grouped={};chosen={}
    if len(by_id) != len(staged):
        raise ContractError('scope_amendment_ownership','真实具名必要项的原所有者身份重复。')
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
                owner = _amendment_original_owner(staged,history,original)
                _amendment_source(history,amendment['change_source'])
                before=validate_business_scope(amendment['before'],required=True,measurement=True)
                after=amendment['after']
                if (original['business_requirement_id']!=business or not isinstance(after,list) or not 1<=len(after)<=32
                        or any(not _amendment_subject(before,validate_business_scope(r['scope'],required=True,measurement=True)) for r in after)):
                    raise ContractError('scope_amendment_subject','具名变更真实选择中的前后来源或度量不一致。')
                _scope_amendment_target(staged,original,before,owner=owner)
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
                delivery = {'id':nid, 'requirement_id':req['id'], 'kind':'measurement',
                            'label':part['meaning'], 'scope':deepcopy(part['scope'])}
                deliveries = req.setdefault('necessary_deliveries', [])
                if (not req.get('request_root') or req['business_requirement_id'] != business
                        or entry['owner_requirement_id'] != req['id'] or any(d['id'] == nid for d in deliveries)):
                    raise ContractError('scope_amendment_ownership', '真实具名必要项的派生身份不唯一。')
                deliveries.append(delivery)
                identities = {n: deepcopy(part['identities'][n]) for n in part['scope']['datasets']}
                req.setdefault('source_data_identities', {}).update(identities)
                if ownership is not None:
                    ownership[req['id'],nid] = dict(delivery=deepcopy(delivery),
                        business_requirement_id=business, source_data_identities=identities,
                        request_source={k: deepcopy(req[k]) for k in
                                        ('source_message_ref','source_start','source_end','original_text')},
                        confirmation_id=entry['confirmation_id'], response_id=entry['response_id'])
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


_ATTACHMENT = r'本轮(?:独立)?附件|本次附件|新附件|(?:本轮|新|当前)上传的|this attachment'
_CLAUSES = re.compile(r'[^。；;！？!\n]+(?:[。；;！？!]|$)')
_REQUEST = r'(?:另(?:外)?\s*)?(?:请\s*|帮我\s*)?(?:单独\s*)?'
_REPORT = r'(?:[仅只]\s*)?报告'
_DAY_CLAUSE = (r'(?:请\s*)?(?:仅|只)(?:统计|计算)\s*(\d{4}-\d{2}-\d{2})'
               r'\s*(?:(?:当天|当日)\s*)?(?:的记录)?')
_DAY_SCOPE = re.compile(_DAY_CLAUSE)
_MEASUREMENT_PRESENTATION = re.compile(
    r'[，,]\s*(?:并\s*)?(?:保持|保留)(?:(?:原始数值及|源)?(?:未知单位|单位未知)边界|原(?:始)?(?:数据)?来源(?:信息)?)[。！？!?]?\s*$')
_INLINE_DAY = re.compile(r'在\s*(\d{4}-\d{2}-\d{2})\s*(?:当天|当日)\s*的\s*')
_SCOPE_CLAUSE = re.compile(r'(?:^|[，,。；;\n])\s*(?P<scope>(?:请\s*)?'
                           r'(?:(?:仅|只)(?:统计|计算|取|保留|纳入|包含)|仅限(?:于)?|(?:统计|计算)范围(?:为|是)|'
                           r'(?:仅|只)\s*(?=\d)|only\s+(?:include|count|sum)\b)[\s\S]+)', re.IGNORECASE)
_ATTACHED_MEASUREMENT_LIMIT = re.compile(
    r'(?:^|(?<=[。；;，,]))\s*(?:[。；;，,]\s*)?(?P<scope>(?:(?:只|仅|继续剔除)[^。；;！？!\n]+|沿用[^，,。；;！？!\n]+口径))')
_MEASUREMENT_EXPLANATION = re.compile(
    r'(?:[，,]\s*(?:并\s*)?|\s*并\s*)(?:解释|说明)'
    r'(?:(?:当前|仍未核验|解释|限制|口径|范围|单位未知|未知单位|及其|和|与|及|的|、)\s*)+[。！？!?]?\s*$')


def _literal_measurement(text):
    # Recognize only a complete trailing explanation made of these literal
    # nouns. A comma, date, filter or another action after it cannot match;
    # those bytes must remain an unresolved measurement restriction.
    text = _MEASUREMENT_EXPLANATION.sub('', text)
    # A quoted field ends at its matching quote, before any aggregation word.
    column = r'[^\s`“”"，,。；;]+'
    operand = (rf'(?:`(?P<backtick>{column})`|“(?P<chinese>{column})”|'
               rf'"(?P<double>{column})"|(?P<bare>{column}?))')
    match = re.fullmatch(r'(?:(?:(?:当前\s*)?(?:记录数|行数)|row count|record count)|'
                         r'(?:(?:新版|新版本|当前版|原始|原)\s*)?'
                        + operand + r'(?:\s+列|(?<=[`”"])列)?'
                         r'\s*(?:的\s*)?(?:原(?:始)?)?(?:合计|总额|求和|(?P<mean>均值|平均值)))'
                         r'(?P<scope>[\s\S]*)', text, re.IGNORECASE)
    if not match:
        return None
    metric = next((match[key] for key in ('backtick', 'chinese', 'double', 'bare')
                   if match[key] is not None), None)
    quantity = 'mean' if match['mean'] else 'sum' if metric else 'rows'
    measure = {'quantity':quantity, 'metrics':[metric] if metric else []}
    suffix = match['scope'].strip()
    if not suffix:
        return measure
    # Recognition of a metric and proof of its scope are separate. A suffix
    # the host cannot translate still belongs to the original measurement.
    measure['restriction'] = suffix.lstrip(' \t\r\n，,。；;：:、') or suffix
    _record_day(measure, _DAY_SCOPE.fullmatch(measure['restriction']))
    return measure


def _record_day(measure, day):
    from datetime import date

    if day:
        try:
            measure['day'] = date.fromisoformat(day[1]).isoformat()
        except ValueError:
            pass


_IMPLICIT_ACTION = re.compile(
    _REQUEST + r'[^，,。；;\s不无仅只]{0,8}?(?:计算|统计|分析|评估|读取|查看|' + _REPORT +
    r'|对比|比较|汇总|解释|判断|给出|提出|拟合)')
_IMPLICIT_SOURCE_MENTION = re.compile(r'来源|数据集|数据表|附件|文件|'
    r'(?<![A-Za-z0-9_.-])[\w.-]+(?:' + '|'.join(map(re.escape, sorted(SUPPORTED_DATA_EXTENSIONS)))
    + r')(?![A-Za-z0-9_.-])', re.IGNORECASE)


def missing_source_clauses(root, name):
    """Locate the exact named operand of a proposed or failed source operation."""
    from ..request_language import affirmative_directive

    original = _without_upload_footer(root['original_text'], root.get('request_upload_sources', {}))
    operand = re.compile(r'(?<![A-Za-z0-9_.-])' + _source_operand(name))
    return [m[0].strip() for m in _DIRECTIVE_CLAUSES.finditer(original)
            if operand.search(m[0]) and affirmative_directive(m[0])]


def check_missing_source_proposal(loop, root, datasets, proposal):
    """Settle an attributed absence and a proposed next step without reading data."""
    fields(proposal, {'source_text'}, {'next_step_text'})
    original = _without_upload_footer(root['original_text'], root.get('request_upload_sources', {}))
    quote = text(proposal['source_text'])
    invalid = ContractError('missing_source_origin', '缺失对象须对应本轮唯一具名原问和当前可核状态。',
                            path=['missing_source'], fault_scope='call', recoverability='correct_proposal')
    if len(datasets) != 1 or _clause_span(original, quote) is None:
        raise invalid
    name, = datasets
    if (not any(quote in clause for clause in missing_source_clauses(root, name))
            or not re.search(r'(?<![A-Za-z0-9_.-])' + _source_operand(name), quote)
            or loop.context.workspace._publication_dataset_exists(name)):
        raise invalid
    gap = {'datasets': [name]}
    if 'next_step_text' in proposal:
        step = text(proposal['next_step_text'])
        # The typed proposal supplies the step's meaning. The host checks a
        # complete, positive clause from the original and the actual absence.
        if step == quote or not _affirmative_clause_span(original, step, whole=True):
            raise ContractError('missing_source_next_step', '下一步须有本轮原问的明确依据。',
                                path=['missing_source', 'next_step_text'], fault_scope='call',
                                recoverability='correct_proposal')
        gap['next_step'] = 'upload_dataset'
    missing = ContractError('business_source_missing', '当前会话缺少所请求的数据集。',
                            path=['datasets'], fault_scope='call', recoverability='correct_proposal')
    missing.source_gap = gap
    raise missing


_DIRECTIVE_CLAUSES = re.compile(r'[^，,。；;！？!?\r\n]+')
# Only a later explicit cancellation matters.  The words themselves never
# create or remove a chart duty; the structured proposal owns that decision.
_CHART_CANCELLATION = re.compile(r'(?:图(?:表)?\s*(?:先|暂时)?别|(?:先|暂时)?别\s*(?:画|做|出|展示|绘制).*(?:图|可视化))')


def preview_forbidden(root):
    """An exact original directive can forbid the bounded exploration read."""
    from ..request_language import keyword_group_state

    original = _without_upload_footer(root['original_text'], root.get('request_upload_sources', {}))
    if keyword_group_state(original, ('预览',)) == 'negated':
        return True
    # "先别预览" is an exact clause-level directive; a bare 别 inside another
    # word (特别/分别) never starts the clause.
    directive = re.compile(r'(?:^|[，,。；;！？!?\n])\s*(?:请\s*)?(?:这次\s*|本次\s*)?'
                           r'(?:先\s*)?(?:别|不用|无须)\s*(?:先\s*)?(?:分别\s*)?预览')
    return bool(directive.search(original))


def comparison_chart_prohibited(root):
    """Only the registered structured decision can decline the chart duty."""
    return any((row.get('comparison_chart') or {}).get('declined')
               for row in root.get('local_analysis_binding', {}).values())


def original_comparison_windows(shared):
    """Resolve two exact calendar dates on a shared comparison operand."""
    from datetime import date

    pairs = {}
    for clause in sorted(shared):
        operand = re.match(_REQUEST + r'(?:分别)?(?:比较|对比)\s*当前[^，,。；;\n]+?来源\s*在\s*'
                           r'(\d{4}-\d{2}-\d{2})\s*(?:与|和|及)\s*(\d{4}-\d{2}-\d{2})\s*的', clause)
        if not operand:
            continue
        days = operand.groups()
        try:
            if date.fromisoformat(days[0]) != date.fromisoformat(days[1]):
                pairs.setdefault(days, clause)
        except ValueError:
            continue
    if len(pairs) == 1:
        days, clause = next(iter(pairs.items()))
        return {'dates': list(days), 'comparison_text': clause}
    return None


def _comparison_chart_scope(comparison, request_text, proposal):
    """The typed proposal supplies per-source intent; the host verifies the quote.

    The structured field, not a chart vocabulary, decides whether the request
    carries a per-source duty: an object binds it, ``null`` declines it and an
    omitted field is refused by the caller.  Exact comparison quote, source
    spans, values and the later explicit cancellation still decide validity.
    """
    from ..request_language import affirmative_directive

    if comparison is None:
        if proposal is not None:
            raise ContractError('comparison_chart_origin', '逐源制图须绑定本轮全体原票和比较原句。',
                                path=['comparison_charts'], fault_scope='call',
                                recoverability='correct_proposal')
        return None
    if proposal is None:
        return {'declined': True}
    fields(proposal, {'comparison_text', 'chart_text'})
    card = proposal['chart_text']
    span = _clause_span(request_text, card) if isinstance(card, str) and card else None
    clauses = [clause for clause in _DIRECTIVE_CLAUSES.finditer(request_text)
               if span and clause.start() < span[1] and span[0] < clause.end()]
    later_cancel = next((clause for clause in _DIRECTIVE_CLAUSES.finditer(request_text)
                         if span and clause.start() >= span[1]
                         and _CHART_CANCELLATION.search(clause[0])), None)
    if (proposal['comparison_text'] != comparison['comparison_text']
            or _clause_span(request_text, comparison['comparison_text']) is None
            or span is None or not clauses or later_cancel is not None
            or any(not affirmative_directive(clause[0].strip()) for clause in clauses)):
        raise ContractError('comparison_chart_origin',
                            '逐源制图须绑定本轮全体原票、比较原句和有效的肯定制图原句；后来的明确取消优先。',
                            path=['comparison_charts'], fault_scope='call', recoverability='correct_proposal')
    return {**comparison, 'chart_text': card}


def bound_comparison_charts(root):
    """Read the verified obligation already established by registration."""
    return {name: tuple(chart['dates']) for name in analysis_obligation_sources(root)
            if (chart := root['local_analysis_binding'][name].get('comparison_chart')) and 'dates' in chart}


def bound_comparison_preview(root):
    """Read a literal ordered preview of the already bound comparison inputs."""
    sources = analysis_obligation_sources(root)
    intake = root.get('request_upload_sources', {})
    if not sources or len(sources) < 2 or sources.keys() != intake.keys():
        return {}
    shared = set.intersection(*(set(original_analysis_clauses(root, name)) for name in sources))
    if not original_comparison_windows(shared):
        return {}
    original = _without_upload_footer(root['original_text'], intake)
    count = len(sources)
    cardinal = f'{count}|{"零一二三四五六七八九"[count]}' if count < 10 else str(count)
    requests = list(re.finditer(r'(?:^|[。；;！？!\n])\s*' + _REQUEST
        + rf'先\s*分别\s*预览\s*(?:{cardinal})个来源的前\s*([1-9]\d?|[一二两三四五六七八九])行'
        + r'\s*[，,]\s*然后\s*再(?:执行下面的)?比较(?=[。；;！？!\n]|$)', original))
    if len(requests) != 1:
        return {}
    match, = requests
    later = original[match.end():]
    if re.search(r'(?:不要|无需|不用|先别)\s*(?:分别\s*)?预览', later):
        return {}
    value = match[1]
    rows = int(value) if value.isascii() else '零一二三四五六七八九'.index(value.replace('两', '二'))
    return {name: rows for name in sources} if rows <= 50 else {}


def implicit_operand_clauses(root, known_names=(), *, request_text=None):
    """Positive action clauses of a sole-upload request that never names it.

    The verified ticket supplies the object identity; the clause anchors the
    duty's attribution and location. A clause that names any other source
    object or a bare source reference still needs its own attribution, and
    binding stays open-method: computation needs its own permission.
    """
    intake = root.get('request_upload_sources', {})
    if len(intake) != 1:
        return []
    original = request_text if request_text is not None else _without_upload_footer(root['original_text'], intake)
    clauses = []
    for match in _CLAUSES.finditer(original):
        clause = match[0].strip()
        if (not _IMPLICIT_ACTION.match(clause) or _IMPLICIT_SOURCE_MENTION.search(clause)
                or any(re.search(_source_operand(name), clause) for name in known_names)
                # A repeated sentence is not a unique duty anchor; the binding
                # loop would rightly reject it as ambiguous.
                or original.count(clause) != 1):
            continue
        clauses.append(clause)
    return clauses


def _clause_span(request_text, clause):
    offset = request_text.find(clause)
    return None if offset < 0 or request_text.find(clause, offset + 1) >= 0 else (offset, offset + len(clause))


def _affirmative_clause_span(original, quote, *, whole=False):
    from ..request_language import affirmative_directive

    span = _clause_span(original, quote)
    if span is not None:
        for clause in _DIRECTIVE_CLAUSES.finditer(original):
            if (clause.start() <= span[0] and span[1] <= clause.end()
                    and (not whole or clause[0].strip() == quote)
                    and affirmative_directive(clause[0].strip())):
                return span
    return None


def _attributed_clause(clauses, spans, offset):
    """Use the shortest uniquely located clause containing the original quote."""
    return min(((clause, span) for clause in clauses
                if (span := spans[clause]) and span[0] <= offset < span[1]),
               key=lambda candidate: len(candidate[0]), default=None)


def _implicit_order_measurements(workspace, intake, request_text):
    """Resolve an unnamed order operand and exact literal results independently."""
    if len(intake) != 1 or not re.match(_REQUEST + r'(?:先\s*)?基于\s*当前订单(?=给出|[，,。；;\s]|$)', request_text):
        return None, None, []
    clauses = [match[0].strip() for match in _CLAUSES.finditer(request_text)]
    results = []
    for clause in clauses:
        # Resolve the measurement list, regardless of the preceding summary
        # wording. The operand clause cannot identify a numeric field.
        parts = re.split(r'[，,]\s*(?:明确\s*)?(?:计算|统计)(?:并列出)?\s*', clause)
        if len(parts) != 2:
            continue
        terms = re.split(r'\s*(?:以及|和|及|与)\s*', parts[1].rstrip('。！？!；;'))
        measures = [_literal_measurement(term.removeprefix('订单') if term == '订单记录数' else term)
                    for term in terms]
        if measures and all(measure and not _restricted(measure) for measure in measures):
            results.append((clause, measures))
    if len(results) != 1:
        return None, None, []
    (anchor, measures), = results
    uploaded_name, = intake
    uploaded_identity = intake[uploaded_name]['identity']
    candidates = [
        name for name, identity in workspace._publication_source_identities().items()
        if 'order_id' in (workspace._native_input_schema(name) or {})
        and not (identity['role'] == 'raw'
                 and identity['version_id'] in uploaded_identity['parent_version_ids']
                 and identity['source_origins'] == uploaded_identity['source_origins'])
    ]
    source = uploaded_name if candidates == [uploaded_name] else None
    return source, anchor, measures


def bind_proposed_analysis_obligations(loop, root, arguments, *, chart_field_present=None):
    """Check the actual start action against its proposed original source spans."""
    intake = root.get('request_upload_sources', {})
    datasets = arguments['datasets']
    proposals = arguments.get('obligations')
    if proposals is not None and (not isinstance(proposals, list) or not 1 <= len(proposals) <= 32):
        raise ContractError('business_obligations', '原问义务提议必须为有界清单。', recoverability='correct_proposal')
    original = root['original_text']
    request_text = _without_upload_footer(original, intake)
    export_span = None
    if (export_text := arguments.get('report_export_text')) is not None:
        export_span = _affirmative_clause_span(request_text, export_text, whole=True)
        if (export_span is None or not re.search(r'导出|下载|保存为|\bexport\b', export_text, re.IGNORECASE)
                or _SCOPE_CLAUSE.search(export_text)):
            raise ContractError('report_export_origin', '保存后导出须引用原问中独立、肯定的导出分句。',
                                path=['report_export_text'], fault_scope='call', recoverability='correct_proposal')
    # A uniquely named operand in the bounded original request still belongs
    # to that request if the proposed business drops it or adds a standby.
    # This only retains the original obligation. Actual start/read admission
    # still requires its own independently checked business and arguments.
    clauses_by_name = {name: original_analysis_clauses(root, name, request_text=request_text)
                       for name in dict.fromkeys([*datasets, *intake])}
    workspace = loop.context.workspace
    loaded_upload = None
    if len(datasets) == 1:
        alias, = datasets
        alias_identity = workspace._publication_data_identity(alias)
        loaded_upload = _verified_loaded_request_upload(loop, root, alias, alias_identity)
        if loaded_upload:
            measures = _loaded_request_measurements(loop, root, alias, alias_identity, preserve_suffix=False)
            if measures:
                return {alias: alias_identity}, {alias: {'filename': loaded_upload['filename'], 'measurements': measures}}
    order_source, order_anchor, order_measures = _implicit_order_measurements(workspace, intake, request_text)
    if order_anchor:
        if order_source is None:
            return {}, {}
        clauses_by_name[order_source] = [order_anchor]
    named = [name for name, upload in intake.items() if any(_verify_source_measurements(clause, upload['filename'], False, dataset=name)
             for clause in clauses_by_name[name])]
    original_operand = order_source or (named[0] if len(named) == 1 else None)
    implicit = implicit_operand_clauses(root, set(workspace.list_datasets()), request_text=request_text)
    shared = set.intersection(*(set(clauses_by_name[name]) for name in intake)) if len(intake) > 1 else set()
    # Verified original operands own their exact spans. Optional model quotes
    # for those same objects cannot cut out a duty or replace these spans with
    # stitched text, upload annotations, or the response to a confirmation.
    resolved = {name: [clause for clause in clauses_by_name[name] if clause in shared]
                for name in intake if shared}
    if original_operand:
        resolved[original_operand] = clauses_by_name[original_operand]
    elif len(intake) == 1:
        name, = intake
        if name in datasets and (clauses := clauses_by_name[name] or implicit):
            resolved[name] = clauses
    unresolved = []
    explicit = set()
    for proposal in proposals or ():
        fields(proposal, {'dataset', 'source_text'})
        name = text(proposal['dataset'], limit=128)
        text(proposal['source_text'], limit=128000)
        if name not in datasets:
            raise ContractError('business_obligation_origin', '义务对象不属于拟登记业务。', recoverability='correct_proposal')
        explicit.add((name, proposal['source_text']))
        if name not in resolved:
            unresolved.append(proposal)
    proposals = unresolved + [{'dataset': name, 'source_text': clause}
                              for name, clauses in resolved.items() for clause in clauses]
    if not arguments.get('obligations'):
        proposals.extend({'dataset': name, 'source_text': clause}
                         for name in datasets if name not in resolved for clause in clauses_by_name[name])
    clause_spans = {clause: _clause_span(request_text, clause)
                    for clause in {*implicit, *(c for rows in clauses_by_name.values() for c in rows)}}
    sources, bindings = {}, {}
    for proposal in proposals:
        fields(proposal, {'dataset', 'source_text'})
        name = text(proposal['dataset'], limit=128)
        quote = text(proposal['source_text'], limit=128000)
        quote_span = _clause_span(original, quote)
        if (name not in datasets and name != original_operand and not (name in intake and quote in shared)
                or quote_span is None):
            raise ContractError('business_obligation_origin', '义务未绑定该业务的唯一原问片段。', recoverability='correct_proposal')
        offset, end = quote_span
        if request_text[offset:end] != quote:
            raise ContractError('business_obligation_origin', '上传附注不能充当原问义务。', recoverability='correct_proposal')
        upload = intake.get(name, {})
        identity = upload.get('identity') or workspace._publication_data_identity(name)
        filename = upload.get('filename', name)
        sole_upload = bool(upload) and len(intake) == 1
        # A quote carried by a recognized clause binds that clause's duty even
        # when it covers only part of it; the sole-upload action clauses anchor
        # an operand the original never names. Quote length never drops an
        # established duty, and no other dataset's clause can carry it.
        anchor = _attributed_clause(clauses_by_name.get(name, ()), clause_spans, offset)
        if anchor is None and name in intake:
            anchor = _attributed_clause(implicit, clause_spans, offset)
        if anchor is None and (name, quote) in explicit:
            # An open method may use an affirmative, explicitly named source.
            # A verbatim prohibition or an unnamed other source is not a
            # source binding merely because the proposal quotes it exactly.
            named_source = re.search(r'(?<![A-Za-z0-9_./\\-])' + _source_operand(name), quote, re.IGNORECASE) or (
                upload and re.search(r'(?<![A-Za-z0-9_./\\-])' + _source_operand(filename), quote, re.IGNORECASE))
            if (named_source and _IMPLICIT_ACTION.match(quote.lstrip())
                    and _affirmative_clause_span(request_text, quote.rstrip('。！？!?；;')) is not None
                    and not any(other != name and _attributed_clause(rows, clause_spans, offset)
                                for other, rows in clauses_by_name.items())):
                anchor = (quote, quote_span)
            else:
                raise ContractError('business_obligation_origin', '义务未绑定该业务的肯定原问来源。',
                                    fault_scope='call', recoverability='correct_proposal')
        if not identity or anchor is None:
            continue
        if not workspace._receipt_identity_matches(name, identity):
            raise ContractError('business_obligation_version', '本轮附件版本已变化。', recoverability='correct_proposal')
        anchor_clause, (anchor_offset, anchor_end) = anchor
        if name == order_source and anchor_clause == order_anchor:
            measures = deepcopy(order_measures)
        else:
            measurement_clause = anchor_clause
            if export_span and anchor_offset < export_span[0] < export_span[1] <= anchor_end:
                # Only the independently verified action span is excluded.
                # Limits and later measurements remain owned by the original.
                measurement_clause = (request_text[anchor_offset:export_span[0]].rstrip('，, \t')
                    + request_text[export_span[1]:anchor_end]).strip().rstrip('。！？!?；;，,')
            measures = _verify_source_measurements(measurement_clause, filename, sole_upload, dataset=name)
        sources[name] = identity
        bound = bindings.setdefault(name, {'filename':filename, 'measurements':[]})
        if export_span:
            bound['report_export_text'] = export_text
        if not measures:
            continue  # An open method still needs an actual C14 slot.
        for measure in measures:
            measure_text = measure.pop('measurement_text', anchor_clause)
            following = request_text[anchor_end:]
            if following and (not _restricted(measure) or not measure['quantity'] and not measure.get('restriction')):
                # A directly attached limiting clause still modifies this measure.
                suffix = _ATTACHED_MEASUREMENT_LIMIT.match(following)
                if suffix:
                    measure['restriction'] = suffix[1].strip()
                    _record_day(measure, _DAY_SCOPE.fullmatch(measure['restriction']))
                    measure_text = anchor_clause + following[:suffix.end()]
            measure.update(original_text=measure_text, source_start=anchor_offset)
            if measure['quantity']:
                _bind_measurement_columns(measure, workspace._native_input_schema(name) or {})
        if all(not measure['quantity'] and not measure.get('restriction') for measure in measures):
            continue  # Open methods use C14; they do not gain a local measurement license.
        for measure in measures:
            if measure not in bound['measurements']:
                bound['measurements'].append(measure)
    comparison = original_comparison_windows(shared) if sources and sources.keys() == intake.keys() else None
    if comparison and re.search(r'的\s*(?:金额|amount)\s*变化', comparison['comparison_text'], re.IGNORECASE):
        from pandas.api.types import is_datetime64_any_dtype, is_numeric_dtype

        for name, binding in bindings.items():
            schema = workspace._native_input_schema(name) or {}
            dates = [column for column,dtype in schema.items() if is_datetime64_any_dtype(dtype)]
            amounts = [column for column,dtype in schema.items()
                       if column.casefold() in {'amount', '金额'} and is_numeric_dtype(dtype)]
            if len(dates) == len(amounts) == 1:
                binding['comparison'] = {'dates': comparison['dates'], 'date_column': dates[0], 'metric': amounts[0]}
    chart = None
    if comparison:
        present = ('comparison_charts' in arguments if chart_field_present is None
                   else chart_field_present)
        if not present:
            raise ContractError(
                'comparison_charts_pending',
                '多源比较请求须显式提交 comparison_charts：逐源制图对象，或 null 表示明确不要图。',
                path=['comparison_charts'], fault_scope='call', recoverability='correct_proposal')
        chart = _comparison_chart_scope(comparison, request_text, arguments.get('comparison_charts'))
    if chart:
        for binding in bindings.values():
            binding['comparison_chart'] = chart.copy()
    if not sources and loaded_upload:
        # Register only the proven object. An open formula or method still
        # uses its own contract and permissions.
        return {alias: alias_identity}, {alias: {'filename': loaded_upload['filename'], 'measurements': []}}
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


def _verified_loaded_request_upload(loop, root, alias, identity, *, reload_receipt_id=None):
    """Verify the named current upload against its same-request actual input effect."""
    from .native import resolve_operation_effect

    intake = root.get('request_upload_sources', {})
    if len(intake) != 1 or identity.get('role') != 'analysis':
        return None
    name, = intake
    ticket = intake[name]
    action = 'reload_data' if reload_receipt_id else 'load_data'
    if (identity.get('source_origins') != ticket['identity'].get('source_origins')
            or not upload_input_requested(root, name, action, alias)):
        return None
    receipts = [r for r in loop.context.analysis_state.tool_receipts
                if r['tool_name'] == action and r.get('request_requirement_id') == root['id']
                and r.get('data_identities', {}).get(alias) == identity
                and (reload_receipt_id is None or r['id'] == reload_receipt_id)]
    if len(receipts) != 1:
        return None
    try:
        effect = resolve_operation_effect(session_id=loop.session_id, receipt_id=receipts[0]['id'])
    except (ContractError, OSError):
        return None
    if not effect or effect['object']['name'] != alias or effect['object']['identity'] != identity:
        return None
    return ticket


def _loaded_request_measurements(loop, root, alias, identity, *, preserve_suffix, reloaded=False):
    original = _without_upload_footer(root['original_text'], root['request_upload_sources'])
    if _SCOPE_CLAUSE.search(original) or _INLINE_DAY.search(original):
        return None
    pattern = re.compile(r'(?:^|[，,。；;！？!\n])\s*(?:(?:并|并且|以及|同时)\s*)?(?P<text>' + _REQUEST
                         + rf'(?:重新\s*)?(?:计算|统计|给出|{_REPORT})\s*(?P<operand>[^，,。；;！？!\n]+))')
    matches = list(pattern.finditer(original))
    # A trailing instruction may itself start with the report verb ("报告应
    # 保留来源与复核条件"). Only clauses that actually carry a measurement
    # keyword are measurement candidates; prose clauses are ignored.
    measure_keyword = re.compile(r'合计|总额|求和|均值|平均值|记录数|行数|row count|record count',
                                 re.IGNORECASE)
    candidates = [(match, match['operand'].strip()) for match in matches
                  if measure_keyword.search(match['operand'])]
    if len(candidates) != 1:
        return None
    match, operand = candidates[0]
    source_end = match.end('text')
    following = original[source_end:].strip()
    if reloaded:
        if not re.fullmatch(r'(?:[，,]\s*保留旧答案)?[。！？!?；;]?', following):
            return None
    elif following.startswith(('，', ',')):
        full_rows = re.fullmatch(r'[，,]\s*使用全\s*([1-9][0-9]*)\s*行原值[。！？!?；;]?', following)
        if full_rows:
            metadata = loop.context.workspace.list_datasets().get(alias, {})
            if (metadata.get('data_identity') != identity
                    or metadata.get('rows') != int(full_rows[1])):
                return None
            source_end = len(original.rstrip())
        # Other trailing instructions (alias, preservation, explanation) do
        # not erase an explicit, exact measurement clause. Scope clauses and
        # negations are rejected above; a second measurement yields two
        # matches and is rejected below.
    terms = re.split(r'\s*(?:以及|和|及|与)\s*', operand)
    measures = [_literal_measurement(term) for term in terms]
    if any(measure is None or _restricted(measure) for measure in measures):
        return None
    columns = loop.context.workspace._native_input_schema(alias) or {}
    for measure in measures:
        measure.update(original_text=original[match.start('text'):source_end], source_start=match.start('text'))
        _bind_measurement_columns(measure, columns)
        if _restricted(measure):
            return None
    return measures


def bind_loaded_replacement_measurement(loop, root, owner, replacement, identity, *, reload_receipt_id):
    if (root.get('local_analysis_binding')
            or owner.get('source_data_identities') != {replacement: identity}):
        return
    upload = _verified_loaded_request_upload(loop, root, replacement, identity, reload_receipt_id=reload_receipt_id)
    if upload and (measures := _loaded_request_measurements(loop, root, replacement, identity,
                                    preserve_suffix=not reload_receipt_id, reloaded=bool(reload_receipt_id))):
        root.update(local_analysis_binding_version=LOCAL_ANALYSIS_BINDING_VERSION, local_analysis_sources={replacement: deepcopy(identity)},
                    local_analysis_binding={replacement: {'filename': upload['filename'], 'measurements': measures}})


def _upload_reference_lines(intake):
    return {'分析文件: ' + ticket['filename'] for ticket in intake.values()}


def _without_upload_footer(original, intake):
    """Blank the browser's file annotations, preserving canonical offsets."""
    footers = _upload_reference_lines(intake)
    return ''.join(re.sub(r'[^\r\n]', ' ', line) if line.rstrip('\r\n') in footers else line
                   for line in original.splitlines(keepends=True))


_WITHDRAWAL = re.compile(_REQUEST + r'(?:只\s*)?(?:(?P<deny>先?不要|不得|禁止|不能|别|先别|无需)\s*)?'
                         r'(?:撤回|撤销|不再要求|不再需要|去掉|取消|删除|停止要求)\s*(?P<operand>.*)')
_PRESERVE = re.compile(_REQUEST + r'(?:继续)?保留\s*(?P<operand>.+)')
_NAMED_MEASURE = re.compile(r'[\x60“「"]?([\w.-]+?)[\x60”」"]?\s*的\s*(.+)')


def withdrawal_directive(root, scope):
    """Resolve literal edits of a measured obligation against the proposed scope."""
    if scope is not None and not isinstance(scope, dict):
        return False
    original = _without_upload_footer(root['original_text'], root.get('request_upload_sources', {}))
    allows, blocks = set(), set()
    for match in _DIRECTIVE_CLAUSES.finditer(original):
        clause = match[0].strip()
        edit = _WITHDRAWAL.fullmatch(clause)
        edited = edit or _PRESERVE.fullmatch(clause)
        if edited is None:
            continue
        operand = edited['operand'].strip()
        denied = edit is None or edit['deny']
        if not operand or re.fullmatch(r'(?:本|当前)?(?:整个|整项)?业务(?:分析|义务)?', operand):
            if denied:
                return False
            continue  # A whole task or historical request still requires semantic permission.
        operand = re.sub(r'^(?:尚未计算的|还没计算的|全表|原)\s*', '', operand).removesuffix('义务').strip()
        source = None
        named = _NAMED_MEASURE.fullmatch(operand)
        measure = _literal_measurement(operand)
        if named and (remainder := _literal_measurement(named[2])):
            source, measure = named[1], remainder
        if measure and not _restricted(measure):
            key = source, measure['quantity'], tuple(measure['metrics'])
            (blocks if denied else allows).add(key)
        elif denied and edit is not None:
            return False  # An unresolved explicit prohibition cannot authorize an effect.
    if scope is None or 'source_request' in scope:
        return False if allows or blocks else None
    datasets = scope.get('datasets', [])
    metrics = scope.get('metrics', [])
    if (not isinstance(datasets, list) or not isinstance(metrics, list)
            or any(not isinstance(name, str) for name in datasets + metrics)
            or scope.get('quantity') is not None and not isinstance(scope['quantity'], str)):
        return False
    key = datasets[0] if len(datasets) == 1 else None, scope.get('quantity'), tuple(metrics)
    equivalent = {key, (None, *key[1:])}
    if equivalent & blocks:
        return False
    if allows:
        return bool(equivalent & allows) and len(datasets) == 1 and not scope.get('parameters')
    return False if blocks else None


def _uncovered_measurement_spans(root, measures):
    """Return exact original ranges outside the verified proposals."""
    original = _without_upload_footer(root['original_text'], root.get('request_upload_sources', {}))
    covered = sorted((m['source_start'], m['source_start'] + len(m['original_text'])) for m in measures)
    uncovered = []
    end = 0
    for start, stop in [*covered, (len(original), len(original))]:
        if end < start:
            raw = original[end:start].strip()
            gap = re.sub(r'(?:^|(?<=[。；;！？!?，,]))\s*另(?:外)?$', '', raw) if start < len(original) else raw
            gap = gap.strip(' \t\r\n，,。；;！？!?')
            if gap:
                uncovered.append(gap)
        end = max(end, stop)
    return uncovered


def _source_operand(name):
    return r'[`“「"]?' + re.escape(name) + r'[`”」"]?(?![A-Za-z0-9_.-])'


def _attachment_operand(subject, *, implicit=False):
    named = r'(?:(?:' + _ATTACHMENT + r')\s*)?' + subject
    return (r'(?:' + named + r'|(?:' + _ATTACHMENT + r')(?!\s*[`“「"]?[\w.-]+\.[A-Za-z0-9]+))' if implicit else named)


_CN_COUNT = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5,
             '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}


def _positional_alias_binding(original, uploads, *, input_only=False):
    """Map a named alias list onto this request's tickets by upload order."""
    if len(uploads) < 2:
        return None
    match = re.search(r'(?:^|[。；;！？!\n])\s*' + _REQUEST
                      + r'(?:现在\s*)?(?:把|将)?\s*(?:加载|载入|导入)\s*'
                      + r'(?P<names>[^。；;！？!\n:：]+?)\s*'
                      + r'(?P<count>[一二两三四五六七八九十]|\d+)\s*(?:个|份)附件', original)
    if match is None:
        if input_only:
            return None
        # The original ordinal form names every ticket in that same order.
        # Its aliases still bind to the actual upload positions, never names
        # inferred from equal basenames or from the proposed load arguments.
        ordinal = r'第([一二两三四五六七八九十]|[1-9]\d*)(?:份|个)(?:附件|文件)\s*(?:把|将)?其命名为\s*([A-Za-z0-9_-]+)'
        assigned = re.match(_REQUEST + ordinal + rf'(?:\s*[，,、]\s*{ordinal})*(?=\s*[。；;！？!\n]|\s*$)', original)
        if assigned is None:
            return None
        pairs = re.findall(ordinal, assigned[0])
        positions = [int(pos) if pos.isdigit() else _CN_COUNT.get(pos, 0) for pos, _ in pairs]
        names = [alias for _, alias in pairs]
        if positions != list(range(1, len(uploads) + 1)) or len(set(names)) != len(names):
            return None
        return dict(zip(names, uploads))
    names = [name.strip() for name in re.split(r'[、,，和及与]', match['names']) if name.strip()]
    raw = match['count']
    count = int(raw) if raw.isdigit() else _CN_COUNT.get(raw, 0)
    if (count != len(names) or count != len(uploads) or len(set(names)) != len(names)
            or not all(re.fullmatch(r'[A-Za-z0-9_-]+', name) for name in names)):
        return None
    binding = dict(zip(names, uploads))
    if input_only and re.match(_REQUEST + r'第', original):
        declaration = re.split(r'[；;。！？!\n]', original, maxsplit=1)[0]
        if _positional_alias_binding(declaration, uploads) != binding:
            return None
    return binding


def _positive_source_clause(clause, name, attachment):
    named = _attachment_operand(_source_operand(name), implicit=attachment)
    return bool(re.match(_REQUEST + rf'(?:计算|统计|分析|读取|查看|{_REPORT}|对比|比较|汇总|calculate|compute|analyze)\s*'
                         r'(?:(?:现有|当前|已加载的)\s*)?' + named, clause.strip(), re.IGNORECASE))


def original_analysis_clauses(root, name, *, request_text=None):
    """Positive original actions whose grammatical operand is this object."""
    intake = root.get('request_upload_sources', {})
    upload = intake.get(name)
    original = request_text if request_text is not None else _without_upload_footer(root['original_text'], intake)
    from ..request_language import literal_business_title

    def matches(clause):
        return (_positive_source_clause(clause, name, False)
                or upload and _positive_source_clause(clause, upload['filename'], len(intake) == 1))

    title = literal_business_title(original)
    if title and original[title.end():].lstrip().startswith(('，', ',')):
        remainder = original[title.end():].lstrip(' ，,')
        if matches(remainder):
            original = remainder
    clauses = [match[0].strip() for match in _CLAUSES.finditer(original) if match[0].strip()]
    named = [clause for clause in clauses if matches(clause)]
    if named or not upload:
        return named
    # A version label in the original source operand may identify a verified
    # attachment. The generated footer is only a locator for the file identity.
    if len(intake) == 1 and '分析文件: ' + upload['filename'] in root['original_text'].splitlines():
        from pathlib import PurePath
        version = re.search(r'(?:^|[-_])(v[0-9]+)$', PurePath(upload['filename']).stem, re.IGNORECASE)
        if version:
            operand = re.compile(_REQUEST + r'基于\s*当前\s*' + _source_operand(version[1])
                                 + r'\s*数据(?=\s|[^A-Za-z0-9_.-]|$)', re.IGNORECASE)
            if clauses and operand.match(clauses[0]):
                return clauses[:1]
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
    if not _upload_reference_lines(intake) <= set(root['original_text'].splitlines()):
        return []
    if any(re.search(_source_operand(upload['filename']), clause, re.IGNORECASE) for clause in clauses):
        return []  # A separate file mention must be resolved by its own clause.
    current_set = [clause for clause in clauses if (match := all_sources.match(clause))
                   and not re.search(r'\.[A-Za-z0-9]+', match['detail'])]
    return current_set


def upload_input_requested(root, name, action, target=None):
    """Verify the original attachment operand and, for a new alias, its name."""
    uploads = root.get('request_upload_sources', {})
    filename = uploads[name]['filename']
    if action == 'read_file':
        return bool(original_analysis_clauses(root, name))
    operand = _attachment_operand(_source_operand(filename), implicit=len(uploads) == 1)
    original = _without_upload_footer(root['original_text'], uploads)
    change = r'(?:(?:把|将)\s*[^，,。；;]+?\s*)?改用\s*' + operand
    load = r'(?:加载|载入|导入)(?:为|到|至|成)?\s*'
    if action == 'load_data':
        from ..request_language import affirmative_directive
        input_action = r'(?:读取|加载|载入|导入)'
        input_operand = (r'(?:' + _attachment_operand(_source_operand(filename),implicit=True)
                         + r'|(?:任何|所有|全部)?\s*(?:附件|文件)(?!\s*[`“「"]?[\w.-]+\.[A-Za-z0-9]+)|'
                         + _source_operand(target or name) + r'|(?:文件|附件)\s*' + _source_operand(filename) + ')')
        denied = re.compile(input_action + r'(?:\s*(?:或|和|及|与)\s*' + input_action + r')*\s*' + input_operand)
        if any(not affirmative_directive(clause[0][:action.start()])
               for clause in _DIRECTIVE_CLAUSES.finditer(original)
               for action in denied.finditer(clause[0])):
            return False
        # An explicit same-name list binds each current ticket independently.
        # It cannot assign a different alias or select a subset of the uploads.
        if len(uploads) > 1 and target == name:
            aliases = re.match(_REQUEST + r'(?:加载|载入|导入)附件[，,]?\s*([^。；;！？!\n]+)', original)
            if aliases:
                assignments = re.findall(r'(?:把|将)其命名为\s*([A-Za-z0-9_-]+)', aliases[1])
                syntax = r'(?:把|将)其命名为\s*[A-Za-z0-9_-]+'
                if (len(assignments) == len(uploads) and set(assignments) == uploads.keys()
                        and re.fullmatch(syntax + rf'(?:\s*(?:和|及|与|、)\s*{syntax})+', aliases[1].strip())):
                    return True
        # A named alias list binds the i-th alias to the i-th ticket of this
        # request. It cannot skip, reorder or reuse a ticket.
        binding = _positional_alias_binding(original, uploads)
        if target and binding is not None and binding.get(target) == name:
            if _positional_alias_binding(original, uploads, input_only=True) is None:
                # Ordinal assignment is metadata. This bounded input form
                # also needs the complete affirmative use of that object set.
                count = len(uploads)
                counts = '|'.join(map(re.escape, [str(count), *[key for key, value in _CN_COUNT.items() if value == count]]))
                parts = re.split(r'[；;。！？!\n]', original, maxsplit=1)
                use = parts[1].strip() if len(parts) == 2 else ''
                return bool(re.fullmatch(_REQUEST + rf'(?:报告(?:{counts})份已加载对象各自记录数|'
                    rf'仅加载这(?:{counts})份附件[，,]不做统计)[。！？!?]?\s*', use))
            return True
        named_operand = rf'(?:{operand}|附件)' if len(uploads) == 1 else operand
        requested = (operand + r'(?:\s*请先)?\s*' + load + _source_operand(target)
                     + r'|(?:加载|载入|导入)\s*' + named_operand
                     + r'\s*(?:把|将)其命名为\s*' + _source_operand(target)
                     + r'|(?:加载|载入|导入)\s*' + named_operand
                     + r'\s*(?:为|到|至|成)\s*' + _source_operand(target)
                     + r'|' + change + r'\s*[，,]\s*' + load + _source_operand(target))
    else:
        if len(uploads) == 1:
            operand = (r'(?:' + operand + r'|(?:本轮|新|当前)上传文件(?!\s*[\w.-]+\.[A-Za-z0-9]+)'
                       r'|本轮第(?:[1-9]\d*|[一二三四五六七八九十百]+)版附件(?=\s*是同一业务(?:数据)?的新版))')
        requested = (r'(?:(?:把|将)\s*)?' + operand + r'\s*(?:替换|更新|回载|恢复到|载入|加载)|'
                     + operand + r'\s*作为同一业务对象的(?:新数据版本|新版)\s*(?:载入|加载)|'
                     + change + r'|' + operand + r'\s*是[^，,。；;]*新版')
        if target and action in {'reload_data', 'replace_current_analysis_source'}:
            same_business = r'同一\s*' + _source_operand(target) + r'\s*业务\s*改用\s*' + operand
            requested = same_business if action == 'replace_current_analysis_source' else requested + '|' + same_business
    return bool(re.search(r'(?:^|[，,。；;！？!\n])\s*' + _REQUEST + r'(?:现在\s*)?(?:(?:把|将)\s*)?(?:' + requested + r')', original, re.IGNORECASE))


def _continued_measurement(owner, span):
    from ..request_language import HISTORICAL_DEMONSTRATIVE, QUOTED_HISTORY_NAME, history_operand, literal_business_title

    original = owner['original_text']
    names = {name for match in re.findall(QUOTED_HISTORY_NAME, original) for name in match if name}
    if title := literal_business_title(original):
        names.add(title[1].strip())
    prefix = ''
    if names:
        subject = history_operand('(?:' + '|'.join(map(re.escape, sorted(names))) + ')')
        prefix = (r'(?:(?:沿用|继续|计算)?' + subject + r'(?:' + HISTORICAL_DEMONSTRATIVE + r')?'
                  r'(?:的当前附件|，沿用(?:换源后的|当前)附件)?[，,]\s*)?')
    match = re.fullmatch(prefix + r'(?:补|再计算|计算|统计)\s*(?:当前附件(?:的)?)?(?P<measure>.+)',
                         span.strip().rstrip('。！？!?；;'), re.IGNORECASE)
    return _literal_measurement(match['measure'].strip()) if match else None


def _verify_source_measurements(quote, filename, sole_upload, *, dataset=None):
    # Only verify a bounded calculation on the object chosen by the action.
    # The quote cannot select an upload or manufacture another business.
    name = '|'.join(_source_operand(name) for name in dict.fromkeys((filename, dataset or filename)))
    name = '(?:' + name + ')'
    source = r'(?:(?:' + _ATTACHMENT + r')\s*)?' + name
    if sole_upload:
        source = '(?:' + source + '|' + _ATTACHMENT + ')'
    prefix = re.match(r'\s*' + _REQUEST + rf'(?:计算|统计|{_REPORT}|给出|calculate|compute)\s*(?:(?:现有|当前|已加载的)\s*)?'
                      + source + r'\s*', quote, re.IGNORECASE)
    if not prefix:
        return []
    measurement_text = _MEASUREMENT_PRESENTATION.sub('', quote)
    tail = re.sub(r'^\s*(?:表|数据集)?\s*(?:的\s*)?(?:实际\s*)?', '', measurement_text[prefix.end():])
    tail = tail.strip().rstrip('。！？!?；;，,').strip()
    tail = _MEASUREMENT_EXPLANATION.sub('', tail).strip()
    day = _INLINE_DAY.match(tail)
    shared_limit = _SCOPE_CLAUSE.search(tail) or _ATTACHED_MEASUREMENT_LIMIT.search(tail)
    members = tail[:shared_limit.start()] if shared_limit else tail
    parts = ['']
    for index, span in enumerate(re.split(r'(`[^`]*(?:`|$)|“[^”]*(?:”|$)|"[^"]*(?:"|$))', members)):
        if index % 2:
            parts[-1] += span
        else:
            terms = re.split(r'\s*(?:以及|和|及|与)\s*', span)
            parts[-1] += terms[0]
            parts.extend(terms[1:])
    if not day and len(parts) > 1:
        measures = [_literal_measurement(part) for part in parts]
        if all(measure and not _restricted(measure) for measure in measures):
            if shared_limit:
                for measure in measures:
                    measure['restriction'] = shared_limit['scope']
                    _record_day(measure, _DAY_SCOPE.fullmatch(shared_limit['scope']))
            if measurement_text != quote:
                for measure in measures:
                    measure['measurement_text'] = measurement_text
            return measures
        # An unknown member after a recognized measurement is an open list,
        # not a filter on that first measurement. A conjunction inside a
        # literal field name still belongs to the complete field expression.
        measure = None if measures[0] else _literal_measurement(tail)
    else:
        measure = _literal_measurement(tail[day.end():] if day else tail)
    if measure is None:
        measure = {'quantity':None, 'metrics':[], 'unresolved_operand':tail}
        if not day and (limit := _SCOPE_CLAUSE.search(tail) or _ATTACHED_MEASUREMENT_LIMIT.search(tail)):
            measure['restriction'] = limit['scope']
            _record_day(measure, _DAY_SCOPE.fullmatch(limit['scope']))
    if day:
        if 'restriction' in measure:
            measure['unresolved_operand'] = tail
        measure['restriction'] = tail
        _record_day(measure, day)
    if measurement_text != quote:
        measure['measurement_text'] = measurement_text
    return [measure]


def analysis_obligation_sources(root):
    if not root or root.get('local_analysis_binding_version') != LOCAL_ANALYSIS_BINDING_VERSION:
        return {}
    sources = root.get('local_analysis_sources', {})
    return sources if sources.keys() == root['local_analysis_binding'].keys() else {}


def bound_report_export(root):
    return any(root['local_analysis_binding'][name].get('report_export_text')
               for name in analysis_obligation_sources(root))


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
