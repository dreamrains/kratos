"""Original business obligations, source binding and effective user revisions."""
import data_agent.agent.request_context as _owned_request_context
import data_agent.agent.confirmation.models as _owned_models
import data_agent.agent.publication.source_scope as _owned_source_scope
from copy import deepcopy
import hashlib
import json
import re
from data_agent.file_formats import SUPPORTED_DATA_EXTENSIONS
from data_agent.agent.publication.contracts import ContractError, fields, text, encode, digest

KINDS = {"result", "knowledge", "presentation", "conditional_action", "gap", "request"}


NECESSARY_SCOPE_SPEC = 'necessary_scope.v2'


def necessary_scope_schema():
    """An intent proposal, never an execution plan or a producer declaration."""
    from data_agent.agent.delivery_contracts import business_scope_schema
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
    from data_agent.agent.delivery_contracts import validate_business_scope
    from data_agent.agent.request_context import current_request_root
    from data_agent.session.history import load_canonical_history
    if isinstance(proposal, str):
        from data_agent.agent.publication.contracts import strict_loads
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
    # Named amendments also freeze their existing storage permission roots.
    fields(binding, {'session_id','project_name','proposal_sha256','objects','business_changes'}, {'permission'})
    # The complete change prefix is replay provenance, not a grant that an
    # unrelated object change can invalidate every decision in this business.
    return digest(encode({k:v for k,v in binding.items() if k!='business_changes'}))



def _need_slice(result, wanted):
    subset=_owned_source_scope._scope_subset(result['scope'],wanted)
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
        if _owned_source_scope._scope_subset(scope,wanted) is None:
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
            _owned_source_scope._retain_scope_metric_parameters(result['scope'])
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
        if _owned_source_scope._scope_subset(result['scope'],scope) is None:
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
            narrowed=_owned_source_scope._scope_subset(part['scope'],selector)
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

def confirmed_scope_requirements(state, history, records, *, resolution_order=None):
    """Pure view of original requirements from durable, exact user choices.

    The record-only action and this projection avoid a second state write or an
    inferred cross-store transaction. Cached fields never authorize anything.
    """
    from data_agent.agent.confirmation.models import ConfirmationStatus
    staged = deepcopy(state.answer_requirements)
    for requirement in staged:
        # This normalized view is rebuilt once from the real card records;
        # no separately cached control verdict survives into a new snapshot.
        requirement.pop('obligation_origins', None)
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
        root=by_id.get(payload.get('requirement_id'))
        owner,request_owned=_necessary_scope_owner(state,root,payload.get('business_requirement_id'))
        if owner is None:continue
        if any(root.get(k)!=v for k,v in payload['request_source'].items()):
            raise ContractError('necessary_scope_origin','原范围确认与规范原请求不一致。')
        for source in [payload['request_source'],*[r['source'] for c in selected for r in c['results']],
                       *[s for c in selected for s in c['explicit_limits']]]:
            original=_owned_request_context._source(history,source['source_message_ref'])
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
            prepared = record.continuation_context
            control = _owned_request_context.scope_confirmation_control(by_id[rid])
            if (control and prepared.get('request_id') == by_id[rid]['source_message_ref']
                    and rid in prepared.get('requirement_ids', ())
                    and prepared.get('tracking', {}).get('_turn_successful_substantive_tools') == []):
                by_id[rid].setdefault('obligation_origins', []).append({
                    'source': control, 'kind': 'explanation', 'closed_source': True})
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
    effective=_project_scope_amendments(state, history, effective, records, order, ownership=amendment_ownership)
    return _project_request_obligations(effective)


def _project_request_obligations(requirements):
    """Apply the same actual source/withdrawal transactions to proposed duties.

    This is the existing normalized read view. Stored original proposals, old
    receipts and AcceptedAnswer bytes stay unchanged, just like original cards.
    """
    from data_agent.agent.delivery_contracts import normalize_delivery
    by_id={r['id']:r for r in requirements}
    by_request={r['source_message_ref']:r for r in requirements if r.get('request_root')}
    for root in requirements:
        if not root.get('request_obligations'):continue
        owner=by_id.get(root.get('business_continuation',{}).get('owner_id',root.get('business_requirement_id')))
        if owner is None:continue
        sources,_=request_analysis_delivery_bindings(root)
        sources=deepcopy(sources)
        for change in owner.get('business_changes',()):
            original=by_request.get(change['source_message_ref'])
            if original is None:
                raise ContractError('business_origin','业务变更缺少准确规范原请求。')
            if original['source_history_revision']<root['source_history_revision']:continue
            replacement=(change.get('operation')=='replace_source'
                and sources.get(change['data'])==change['old_identity'])
            withdrawal=(change.get('operation')=='withdraw' and change.get('scope')
                and change.get('source_request') in (None,root['source_message_ref']))
            if not replacement and not withdrawal:continue
            projected=[]
            for origin in root['request_obligations']:
                delivery=origin['delivery']
                if delivery['kind']=='operation':
                    projected.append(origin);continue  # A historical action is never re-authored.
                scopes=[deepcopy(delivery['scope'])]
                if replacement:
                    _replace_scope_source(scopes[0],change,conflict='business_source_roles')
                if withdrawal:
                    kept,_=subtract_necessary_results([{'scope':scopes[0]}],change['scope'])
                    scopes=[row['scope'] for row in kept]
                for scope in scopes:
                    proposal={key:deepcopy(delivery[key]) for key in ('requirement_id','kind','label')}
                    projected.append({**origin,'delivery':normalize_delivery({**proposal,'scope':scope})})
            root['request_obligations']=projected
            if replacement:
                _replace_scope_identity(sources,change)
                proof=root.get('business_continuation',{}).get('measurement_binding',{})
                for identities,bindings in [(root.get('local_analysis_sources',{}),root.get('local_analysis_binding',{})),
                        (proof.get('source_data_identities',{}),proof.get('bindings',{}))]:
                    if identities.get(change['data'])!=change['old_identity']:continue
                    _replace_scope_identity(identities,change)
                    if change['data'] in bindings:
                        bindings[change['replacement']]=bindings.pop(change['data'])
    return requirements

def validate_confirmed_necessary_scope(value):
    from data_agent.agent.delivery_contracts import validate_business_scope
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
    source = _owned_request_context._source(history, request_id)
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

def independent_continuation(root, owner, *, proposed=False):
    sources = analysis_obligation_sources(root) or (root.get('request_upload_sources', {}) if proposed else {})
    historical = owner.get('source_data_identities', {})
    return (bool(sources and historical) and owner['id'] != root['id']
            and not sources.keys() & historical.keys()
            and root.get('business_request', {}).get('action') in {None, 'start_analysis'}
            and (not root.get('business_requirement_id')
                 or root.get('business_requirement_id') == root['id']
                 and root.get('source_data_identities', {}).keys() <= sources.keys()))

def qualify_continued_measurements(loop, root, owner, proposals, *, proposed_calls=()):
    """Bind a continuation's proposed results to that business's live sources."""
    from data_agent.agent.delivery_contracts import validate_business_scope
    if not isinstance(proposals, list) or not 1 <= len(proposals) <= 32:
        raise ContractError('business_obligations', '续用义务提议必须为有界清单。', recoverability='correct_proposal')
    proposals=_obligation_anchors(root,{'datasets':list(owner.get('source_data_identities',{})),
        'obligations':proposals},proposed_calls)['obligations']
    declared=_declared_business_obligations(loop,root,{'datasets':list(owner.get('source_data_identities',{})),
        'obligations':[p for p in proposals if 'kind' in p]},proposed_calls)
    declared_sources={name for origin in declared for name in origin['delivery']['scope'].get('datasets',())}
    bindings = {name:{'filename':name,'measurements':[]} for name in declared_sources}
    identities = {name:loop.context.workspace._publication_data_identity(name) for name in declared_sources}
    if any(identity!=owner.get('source_data_identities',{}).get(name) for name,identity in identities.items()):
        raise ContractError('business_obligation_origin','续用义务必须属于准确原业务的当前来源。',fault_scope='call',recoverability='correct_proposal')
    for proposal in proposals:
        if 'kind' in proposal:continue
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
    return {'source_data_identities': identities, 'bindings': bindings}, declared

def business_receipt_current(state, receipt, _seen=frozenset(), *, business_id=None, _memo=None):
    """Current business/source membership, separate from product-byte proof."""
    if receipt.get('exploration_only') or receipt.get('id') in _seen or len(_seen)>=64:return False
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
    original=_owned_request_context._source(history,source['source_message_ref'])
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
    canonical=_owned_request_context._source(history,source['source_message_ref'])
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
    from data_agent.agent.delivery_contracts import validate_business_scope
    from data_agent.agent.request_context import current_request_root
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
    from data_agent.agent.request_context import current_request_root
    state=context.analysis_state
    history=history or load_canonical_history(context.session_id)
    root=current_request_root(state,history.messages)
    owner=next((r for r in state.answer_requirements if r['id']==payload['business_requirement_id']),None)
    if (root is None or root['id']!=payload['requirement_id'] or owner is None
            or owner.get('lifecycle_status')!='active' or root.get('business_requirement_id')!=owner['id']
            or any(root.get(k)!=v for k,v in payload['request_source'].items())):return None
    names=sorted({n for row in payload['amendments'] for part in [row['before'],*[r['scope'] for r in row['after']]]
                  for n in part['datasets']})
    if (scope is None or scope.phase=='error' or (not set(names).issubset(scope.allowed_datasets))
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
    from data_agent.agent.delivery_contracts import validate_business_scope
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
    from data_agent.agent.delivery_contracts import validate_business_scope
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

_ATTACHMENT = r'本轮(?:独立)?附件|本次附件|本附件|新附件|(?:本轮|新|当前)上传的|this attachment'
# A filename qualifier belongs to the immediate operand, not a later action.
_ATTACHMENT_PREFIX = r'(?:'+_ATTACHMENT+r'|(?:上传)?(?:文件|附件)|上传(?:的)?数据)'
_FILE_TOKEN = r'[^\s，,。；;！？!?`“”「」"]*\.[A-Za-z][A-Za-z0-9_-]*'
_QUOTED_FILE_HEAD = r'[`“「"][^`”」"\n]*\.[A-Za-z0-9]+'
_UNNAMED_ATTACHMENT_END = (r'(?!\s*(?:的\s*(?:'+_QUOTED_FILE_HEAD+'|'+_FILE_TOKEN+r')|'
    +_QUOTED_FILE_HEAD+r'|[A-Za-z0-9_./\\-]*\.[A-Za-z][A-Za-z0-9_-]*))')

_CLAUSES = re.compile(r'[^。；;！？!\n]+(?:[。；;！？!]|$)')

_REQUEST = r'(?:更正\s*[:：]\s*)?(?:另(?:外)?\s*)?(?:请\s*|帮我\s*)?(?:先\s*)?(?:单独\s*)?'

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

_WHOLE_SOURCE_PRESENTATION = re.compile(
    r'(?:只|仅)交付当前(?:原)?记录内的实际值(?:[，,]\s*不推断总体)?')

_MEASUREMENT_EXPLANATION = re.compile(
    r'(?:[，,]\s*(?:并\s*)?|\s*并\s*)(?:解释|说明)'
    r'(?:(?:当前|仍未核验|解释|限制|口径|范围|单位未知|未知单位|及其|和|与|及|的|、)\s*)+[。！？!?]?\s*$')

def _measurement_atom():
    """One grammar for a supplied literal and its mechanically located anchor."""
    # A quoted field ends at its matching quote, before any aggregation word.
    column = r'[^\s`“”"，,。；;]+'
    operand = (rf'(?:`(?P<backtick>{column})`|“(?P<chinese>{column})”|'
               rf'"(?P<double>{column})"|(?P<bare>{column}?))')
    return (r'(?:(?:(?:当前\s*)?(?:记录数|行数)|row count|record count)|'
                         r'(?:(?:新版|新版本|当前版|原始|原)\s*)?'
                        + operand + r'(?:\s+列|(?<=[`”"])列)?'
                         r'\s*(?:的\s*)?(?:原(?:始)?)?(?:合计|总额|求和|(?P<mean>均值|平均值)))')


def literal_measurement_anchor(original,quantity,metrics):
    """Locate a declared exact statistic, never choose the statistic's meaning."""
    atom=re.compile(_measurement_atom(),re.IGNORECASE)
    if metrics:
        starts=[]
        for match in re.finditer(r'(?<![A-Za-z0-9_])'+re.escape(metrics[0])+r'(?![A-Za-z0-9_])',original):
            starts.append(match.start()-1 if match.start() and original[match.start()-1] in '`“"' else match.start())
        matches=[match for start in starts if (match:=atom.match(original,start)) is not None]
    else:matches=list(atom.finditer(original))
    candidates=[]
    for match in matches:
        quote=match[0];measure=_literal_measurement(quote)
        if measure and measure['quantity']==quantity and measure['metrics']==metrics:
            candidate=(match.start(),match.end(),quote)
            if candidate not in candidates:candidates.append(candidate)
    return candidates[0][2] if len(candidates)==1 else None


def _literal_measurement(text):
    # A trailing scope stays attached to the exact literal; only the existing
    # complete explanation suffix can be removed.
    text = _MEASUREMENT_EXPLANATION.sub('', text)
    match = re.fullmatch(_measurement_atom()+r'(?P<scope>[\s\S]*)', text, re.IGNORECASE)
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
    r'|对比|比较|汇总|解释|说明|交付|判断|给出|提出|拟合|尝试依赖|calculate|compute|analyze)',re.IGNORECASE)

_IMPLICIT_SOURCE_MENTION = re.compile(r'来源|数据集|数据表|附件|文件|'
    r'(?<![A-Za-z0-9_.-])[\w.-]+(?:' + '|'.join(map(re.escape, sorted(SUPPORTED_DATA_EXTENSIONS)))
    + r')(?![A-Za-z0-9_.-])', re.IGNORECASE)

def missing_source_clauses(root, name):
    """Locate the exact named operand of a proposed or failed source operation."""
    from data_agent.agent.request_language import affirmative_directive

    original = _owned_request_context._without_upload_footer(root['original_text'], root.get('request_upload_sources', {}))
    operand = re.compile(r'(?<![A-Za-z0-9_.-])' + _source_operand(name))
    return [m[0].strip() for m in _DIRECTIVE_CLAUSES.finditer(original)
            if operand.search(m[0]) and affirmative_directive(m[0])]

def check_missing_source_proposal(loop, root, datasets, proposal):
    """Settle an attributed absence and a proposed next step without reading data."""
    fields(proposal, {'source_text'}, {'next_step_text'})
    original = _owned_request_context._without_upload_footer(root['original_text'], root.get('request_upload_sources', {}))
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

_CHART_CANCELLATION = re.compile(r'(?:图(?:表)?\s*(?:先|暂时)?别|(?:先|暂时)?别\s*(?:画|做|出|展示|绘制).*(?:图|可视化))')

def preview_forbidden(root):
    """An exact original directive can forbid the bounded exploration read."""
    from data_agent.agent.request_language import keyword_group_state

    original = _owned_request_context._without_upload_footer(root['original_text'], root.get('request_upload_sources', {}))
    if keyword_group_state(original, ('预览',)) == 'negated':
        return True
    # "先别预览" is an exact clause-level directive; a bare 别 inside another
    # word (特别/分别) never starts the clause.
    directive = re.compile(r'(?:^|[，,。；;！？!?\n])\s*(?:请\s*)?(?:这次\s*|本次\s*)?'
                           r'(?:先\s*)?(?:别|不用|无须)\s*(?:先\s*)?(?:分别\s*)?预览')
    return bool(directive.search(original))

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

    The structured proposal locates an open semantic duty. The host supplies
    the already verified comparison binding. Missing/null proposals cannot
    withdraw the full original or certify its unbound semantic remainder.
    """
    from data_agent.agent.request_language import affirmative_directive

    if comparison is None:
        if proposal is not None:
            raise ContractError('comparison_chart_origin', '逐源制图须绑定本轮全体原票和比较原句。',
                                path=['comparison_charts'], fault_scope='call',
                                recoverability='correct_proposal')
        return None
    if proposal is None:
        return None
    fields(proposal, {'chart_text'})
    card = proposal['chart_text']
    span = _clause_span(request_text, card) if isinstance(card, str) and card else None
    clauses = [clause for clause in _DIRECTIVE_CLAUSES.finditer(request_text)
               if span and clause.start() < span[1] and span[0] < clause.end()]
    later_cancel = next((clause for clause in _DIRECTIVE_CLAUSES.finditer(request_text)
                         if span and clause.start() >= span[1]
                         and _CHART_CANCELLATION.search(clause[0])), None)
    comparison_span = _clause_span(request_text, comparison['comparison_text'])
    if (comparison_span is None
            or span is None or not clauses or later_cancel is not None
            or any(not affirmative_directive(clause[0].strip()) for clause in clauses)):
        raise ContractError('comparison_chart_origin',
                            '逐源制图须绑定本轮全体原票及唯一有效原文区间；后来的明确取消优先。'
                            + ' 当前比较锚点：' + comparison['comparison_text'],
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
    original = _owned_request_context._without_upload_footer(root['original_text'], intake)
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
    original = request_text if request_text is not None else _owned_request_context._without_upload_footer(root['original_text'], intake)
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
    from data_agent.agent.request_language import affirmative_directive

    span = _clause_span(original, quote)
    if span is None:
        return None
    clauses = [clause for clause in _DIRECTIVE_CLAUSES.finditer(original)
               if clause.start() < span[1] and span[0] < clause.end()]
    if (not clauses or any(not affirmative_directive(clause[0].strip()) for clause in clauses)
            or whole and original[clauses[0].start():clauses[-1].end()].strip() != quote):
        return None
    return span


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
                 and identity['source_origins'] == uploaded_identity['source_origins'])
    ]
    source = uploaded_name if candidates == [uploaded_name] else None
    return source, anchor, measures

def _obligation_anchors(root,arguments,proposed_calls):
    """Bind mechanical anchors; never infer the proposed business meaning."""
    if arguments.get('obligations') is None:return arguments
    original=_owned_request_context._without_upload_footer(root['original_text'],root.get('request_upload_sources',{}))
    names=arguments['datasets'];resolved=[]
    for proposal in arguments['obligations']:
        fields(proposal,set(),{'dataset','source_text','kind','scope','action_index'})
        row=deepcopy(proposal)
        if 'source_text' not in row:row['source_text']=original
        if 'dataset' not in row:
            sources=row.get('scope',{}).get('datasets',[])
            if sources and set(sources).issubset(names):
                # The complete multi-source scope stays in the one delivery;
                # this optional anchor cannot narrow that scope.
                row['dataset']=sources[0]
            elif row.get('kind')=='operation':
                index=row.get('action_index')
                if type(index) is not int or not 0<=index<len(proposed_calls):
                    raise ContractError('business_obligation_action','操作义务没有本响应准确动作。',recoverability='correct_proposal')
                call=proposed_calls[index]
                action=call['name'] if isinstance(call,dict) else call.name
                args=call['arguments'] if isinstance(call,dict) else call.arguments
                from data_agent.agent.operation_contracts import operation_spec,operation_sources
                operation=operation_spec(action,args)
                sources=operation_sources(action,operation['arguments'])
                if not set(sources).issubset(names):
                    raise ContractError('business_obligation_origin','操作义务来源不属于当前准确业务。',recoverability='correct_proposal')
                if sources:row['dataset']=sources[0]
            elif len(names)==1:row['dataset']=names[0]
            else:
                raise ContractError('business_obligation_origin','多个当前来源且提议没有来源范围；请给出所指dataset或合法业务scope。',
                    fault_scope='call',recoverability='correct_proposal')
        resolved.append(row)
    return {**arguments,'obligations':resolved}


def _declared_business_obligations(loop, root, arguments, proposed_calls):
    """Bind proposed missing meaning to the original, never to chosen products."""
    from data_agent.agent.delivery_contracts import normalize_delivery, OPEN_KINDS
    proposed_calls=[call if isinstance(call,dict) else {'id':call.id,'name':call.name,'arguments':call.arguments}
                    for call in proposed_calls]
    declared = []
    for proposal in arguments.get('obligations') or ():
        if 'kind' not in proposal and 'scope' not in proposal:
            continue
        fields(proposal, {'source_text'}, {'dataset','kind','scope','action_index'})
        name, quote = proposal.get('dataset'), text(proposal['source_text'], limit=128000)
        span = _clause_span(root['original_text'], quote)
        original = _owned_request_context._without_upload_footer(root['original_text'], root.get('request_upload_sources', {}))
        if (span is None or original[span[0]:span[1]] != quote
                or name is not None and name not in arguments['datasets']):
            raise ContractError('business_obligation_origin','业务义务须绑定本请求唯一原文及准确当前来源。',
                                fault_scope='call',recoverability='correct_proposal')
        kind = proposal.get('kind','measurement')
        action = None
        if kind=='operation':
            index=proposal.get('action_index')
            if type(index) is not int or not 0 <= index < len(proposed_calls) or 'scope' in proposal:
                raise ContractError('business_obligation_action','操作义务须引用本次完整响应中准确动作位置。',
                                    fault_scope='call',recoverability='correct_proposal')
            call=proposed_calls[index]
            from data_agent.tools.registry import registry
            from data_agent.agent.execution_authorization import canonical_action_arguments
            tool=registry.get(call['name'])
            if tool is None or tool.argument_errors(call['arguments']) or call['name'] in {'start_analysis','continue_analysis'}:
                raise ContractError('business_obligation_action','所指动作没有当前真实操作合同。',fault_scope='call',recoverability='correct_proposal')
            from data_agent.agent.operation_contracts import (operation_sources, operation_spec,
                INPUT_OPERATIONS, BUSINESS_OPERATIONS, DATASET_OPERATIONS)
            action=operation_spec(call['name'],canonical_action_arguments(loop,call['name'],call['arguments']))
            if action is None:
                raise ContractError('business_obligation_action','所指动作不是可核操作效果。',fault_scope='call',recoverability='correct_proposal')
            sources=list(operation_sources(action['action'],action['arguments']))
            if not arguments['datasets'] and (sources or action['action'] in
                    INPUT_OPERATIONS | BUSINESS_OPERATIONS | DATASET_OPERATIONS):
                raise ContractError('business_obligation_origin','空来源只允许不涉及数据的真实操作。',
                                    fault_scope='call',recoverability='correct_proposal')
            scope={**({'datasets':sources} if sources else {}),'operation':action}
        else:
            if not arguments['datasets']:
                raise ContractError('business_obligation_origin','空来源不能登记结果或解释义务。',
                                    fault_scope='call',recoverability='correct_proposal')
            if 'action_index' in proposal:
                raise ContractError('business_obligation_action','结果义务不以执行步骤代替业务范围。',fault_scope='call',recoverability='correct_proposal')
            scope=proposal.get('scope',{})
        delivery=normalize_delivery({'requirement_id':root['id'],'kind':kind,'label':quote[:512],'scope':scope})
        ready=True
        for source in delivery['scope'].get('datasets',()):
            if source not in arguments['datasets']:
                raise ContractError('business_obligation_origin','业务范围含未登记来源。',recoverability='correct_proposal')
            identity=loop.context.workspace._publication_data_identity(source)
            loads=[call for call in proposed_calls if call['name'] in {'load_data','reload_data','load_sql'}
                   and isinstance(call['arguments'],dict) and call['arguments'].get('name')==source]
            if identity is None or any(not any(r.get('request_requirement_id')==root['id'] and r.get('tool_call_id')==load['id']
                    for r in loop.context.analysis_state.tool_receipts) for load in loads):
                ready=False;break
            if _analysis_source_excluded(original,source,root.get('request_upload_sources',{}),
                    _named_upload_alias_clauses(original,root.get('request_upload_sources',{})),identity=identity):
                raise ContractError('business_obligation_origin','业务范围含原问禁止的来源。',recoverability='correct_proposal')
        if not ready:continue
        if (kind not in OPEN_KINDS and name is not None and name not in delivery['scope'].get('datasets',[])
                and not (kind=='operation' and not delivery['scope'].get('datasets'))):
            raise ContractError('business_obligation_origin','义务范围不属于所提当前业务来源。',fault_scope='call',recoverability='correct_proposal')
        row={'delivery':delivery,'source':{'start':span[0],'end':span[1]},
             'kind':'operation' if kind=='operation' else 'explanation' if kind in OPEN_KINDS else 'result'}
        if action is not None:row['action_call_id']=proposed_calls[proposal['action_index']]['id']
        if row not in declared:declared.append(row)
    return declared


def business_obligation_origins(root):
    """Original roles and anchors, independent of receipts and composition."""
    _,bindings=request_analysis_delivery_bindings(root)
    origins=deepcopy(root.get('obligation_origins', []))
    transition=root.get('business_request',{})
    if transition.get('action') in {'replace_current_analysis_source','withdraw_current_analysis'}:
        origins.append({'source':{'start':0,'end':len(root['original_text'])},'kind':'operation'})
    if transition.get('arguments',{}).get('readback'):
        origins.append({'source':{'start':0,'end':len(root['original_text'])},'kind':'result'})
    elif (transition.get('action')=='continue_analysis' and not transition.get('arguments',{}).get('obligations')
            and not root.get('business_continuation',{}).get('measurement_binding')):
        # The existing empty continue contract proposes reuse of that exact
        # business, with no new result definition. Its full new wording still
        # goes to the same review; the original business keeps its denominator.
        origins.append({'source':{'start':0,'end':len(root['original_text'])},'kind':'explanation'})
    for binding in bindings.values():
        for measure in binding.get('measurements',()):
            if not measure.get('quantity') or 'source_start' not in measure:continue
            start=measure['source_start'];quote=measure['original_text']
            if root['original_text'][start:start+len(quote)]!=quote:continue
            item={'source':{'start':start,'end':start+len(quote)},'kind':'result'}
            if not _restricted(measure) and not measure.get('unverified_scope'):
                item['closed_source']=True
            if item not in origins:origins.append(item)
        if binding.get('comparison'):
            item={'source':{'start':0,'end':len(root['original_text'])},'kind':'result'}
            if item not in origins:origins.append(item)
    return origins


def business_delivery_proposals(root):
    """Unconfirmed proposals share matching, never the necessary denominator."""
    return [row['delivery'] for row in root.get('request_obligations',())]


def bind_proposed_analysis_obligations(loop, root, arguments, *, proposed_calls=()):
    """Check the actual start action against its proposed original source spans."""
    arguments=_obligation_anchors(root,arguments,proposed_calls)
    intake = root.get('request_upload_sources', {})
    datasets = arguments['datasets']
    proposals = arguments.get('obligations')
    if proposals is not None and (not isinstance(proposals, list) or not 1 <= len(proposals) <= 32):
        raise ContractError('business_obligations', '原问义务提议必须为有界清单。', recoverability='correct_proposal')
    if not datasets and (not proposals or any(p.get('kind')!='operation' for p in proposals)
            or any(arguments.get(key) is not None for key in ('comparison_charts','missing_source','report_export_text'))):
        raise ContractError('business_obligations','空来源只允许用 action_index 定位纯操作义务。',
                            fault_scope='call',recoverability='correct_proposal')
    # The existing typed measurement-mapping proposal already supplies this
    # business meaning. Carry it once, without requiring a duplicate start
    # obligation or treating a selected definition as necessary_scope.
    mapping_proposals=[]
    for call in proposed_calls:
        action=call['name'] if isinstance(call,dict) else call.name
        args=call['arguments'] if isinstance(call,dict) else call.arguments
        if action!='ask_user_question' or not isinstance(args,dict):continue
        mapping=args.get('measurement_mapping')
        if isinstance(mapping,str):
            try:mapping=json.loads(mapping)
            except (ValueError,TypeError):continue
        if not isinstance(mapping,dict):continue
        # Name/scale and field-type confirmations qualify source attributes;
        # they do not propose an aggregation or create an answer obligation.
        # The existing formula variant explicitly proposes a computed value.
        if mapping.get('cost_scopes') is None:continue
        name,quote=mapping.get('dataset'),mapping.get('exact_span')
        if (name not in datasets or not isinstance(quote,str) or not quote
                or mapping.get('source_message_ref',root['source_message_ref'])!=root['source_message_ref']
                or _clause_span(root['original_text'],quote) is None):continue
        mapping_proposals.append({'dataset':name,'source_text':quote,'kind':'measurement',
            'scope':{'datasets':[name],'metrics':[quote],'quantity':'value'}})
    declared=_declared_business_obligations(loop,root,{**arguments,
        'obligations':[*(proposals or ()),*mapping_proposals]},proposed_calls)
    if not datasets:
        return {}, {}, declared
    proposals=[p for p in proposals or () if 'kind' not in p and 'scope' not in p]
    original = root['original_text']
    request_text = _owned_request_context._without_upload_footer(original, intake)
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
    alias_rows = _named_upload_alias_clauses(request_text, intake)
    declared_aliases={alias:source for source,alias,_ in alias_rows}
    workspace = loop.context.workspace
    loaded_upload = None
    if len(datasets) == 1:
        alias, = datasets
        alias_identity = workspace._publication_data_identity(alias)
        loaded_upload = _verified_loaded_request_upload(loop, root, alias, alias_identity)
        if loaded_upload and _analysis_source_excluded(request_text, alias, intake, alias_rows, identity=alias_identity):
            loaded_upload = None  # Both the measured and open-method returns share this qualification.
        if loaded_upload:
            measures = _loaded_request_measurements(loop, root, alias, alias_identity, preserve_suffix=False)
            if measures and not declared:
                return {alias: alias_identity}, {alias: {'filename': loaded_upload['filename'], 'measurements': measures}}, declared
    order_source, order_anchor, order_measures = _implicit_order_measurements(workspace, intake, request_text)
    if order_anchor:
        if order_source is None and not declared:
            return {}, {}, declared
        if order_source is not None:clauses_by_name[order_source] = [order_anchor]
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
        identity = workspace._publication_data_identity(name)
        if _analysis_source_excluded(request_text, name, intake, alias_rows, identity=identity):
            if (name, quote) in explicit:
                raise ContractError('business_obligation_origin', '完整原问禁止读取该提议来源。',
                    fault_scope='call', recoverability='correct_proposal')
            continue  # A model quote cannot erase a current-source prohibition.
        if name in declared_aliases and name != declared_aliases[name]:
            upload=_verified_loaded_request_upload(loop,root,name,identity,
                upload_source=declared_aliases[name])
            if upload is None:
                raise ContractError('input_effect_pending','该别名尚无本请求准确附件的实际载入回执。',
                    fault_scope='call',recoverability='correct_proposal')
        if upload and (not identity or identity.get('source_origins') != upload['identity'].get('source_origins')):
            raise ContractError('input_effect_pending', '附件尚无该对象的实际加载版本。',
                                fault_scope='call', recoverability='correct_proposal')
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
            if (named_source and _positive_source_clause(quote,name,False)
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
                    restriction=suffix[1].strip()
                    if not _WHOLE_SOURCE_PRESENTATION.fullmatch(restriction):
                        measure['restriction'] = restriction
                        _record_day(measure, _DAY_SCOPE.fullmatch(restriction))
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
    chart = _comparison_chart_scope(comparison, request_text, arguments.get('comparison_charts'))
    # Omission/null never withdraws the original request. An unbound semantic
    # duty remains in the full original supplied to the existing single review.
    if chart:
        for binding in bindings.values():
            binding['comparison_chart'] = chart.copy()
    for origin in declared:
        for source in origin['delivery']['scope'].get('datasets',()):
            sources[source]=workspace._publication_data_identity(source)
            bindings.setdefault(source,{'filename':source,'measurements':[]})
    if not sources and loaded_upload:
        # Register only the proven object. An open formula or method still
        # uses its own contract and permissions.
        return {alias: alias_identity}, {alias: {'filename': loaded_upload['filename'], 'measurements': []}}, declared
    return sources, bindings, declared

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

def _verified_loaded_request_upload(loop, root, alias, identity, *, reload_receipt_id=None,upload_source=None):
    """Verify the named current upload against its same-request actual input effect."""
    from data_agent.agent.publication.facts import resolve_source_operation

    intake = root.get('request_upload_sources', {})
    if not identity or identity.get('role') != 'analysis':
        return None
    if upload_source is None:
        if len(intake)!=1:return None
        upload_source,=intake
    ticket = intake.get(upload_source)
    if ticket is None:return None
    action = 'reload_data' if reload_receipt_id else 'load_data'
    if (identity.get('source_origins') != ticket['identity'].get('source_origins')
            or not upload_input_requested(root, upload_source, action, alias)):
        return None
    receipts = [r for r in loop.context.analysis_state.tool_receipts
                if r['tool_name'] == action and r.get('request_requirement_id') == root['id']
                and r.get('data_identities', {}).get(alias) == identity
                and (reload_receipt_id is None or r['id'] == reload_receipt_id)]
    if len(receipts) != 1:
        return None
    try:
        effect = resolve_source_operation(session_id=loop.session_id, receipt_id=receipts[0]['id'])
    except (ContractError, OSError):
        return None
    if not effect or effect['object']['name'] != alias or effect['object']['identity'] != identity:
        return None
    return ticket

def _loaded_request_measurements(loop, root, alias, identity, *, preserve_suffix, reloaded=False):
    original = _owned_request_context._without_upload_footer(root['original_text'], root['request_upload_sources'])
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
        root.update(local_analysis_binding_version=_owned_request_context.LOCAL_ANALYSIS_BINDING_VERSION, local_analysis_sources={replacement: deepcopy(identity)},
                    local_analysis_binding={replacement: {'filename': upload['filename'], 'measurements': measures}})


_WITHDRAWAL = re.compile(_REQUEST + r'(?:只\s*)?(?:(?P<deny>先?不要|不得|禁止|不能|别|先别|无需)\s*)?'
                         r'(?:撤回|撤销|不再要求|不再需要|去掉|取消|删除|停止要求)\s*(?P<operand>.*)')

_PRESERVE = re.compile(_REQUEST + r'(?:继续)?保留\s*(?P<operand>.+)')

_NAMED_MEASURE = re.compile(r'[\x60“「"]?([\w.-]+?)[\x60”」"]?\s*的\s*(.+)')

def withdrawal_directive(root, scope):
    """Resolve literal edits of a measured obligation against the proposed scope."""
    if scope is not None and not isinstance(scope, dict):
        return False
    original = _owned_request_context._without_upload_footer(root['original_text'], root.get('request_upload_sources', {}))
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
    original = _owned_request_context._without_upload_footer(root['original_text'], root.get('request_upload_sources', {}))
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
    literal=re.escape(name)
    # Quotes delimit the complete name; an optional closing quote would let a
    # longer Chinese object name masquerade as this object's prefix.
    quoted=r'(?:`'+literal+r'`|“'+literal+r'”|「'+literal+r'」|"'+literal+r'")'
    boundary=(r'(?=$|[^\w.-]|的)' if any('\u4e00'<=c<='\u9fff' for c in name)
              else r'(?![A-Za-z0-9_.-])')
    return r'(?:'+quoted+r'|(?<![`“「"])'+literal+boundary+r')'

def _attachment_operand(subject, *, implicit=False):
    named = r'(?:'+_ATTACHMENT_PREFIX+r'\s*(?:的\s*)?)?' + subject
    return (r'(?:' + named + r'|(?:' + _ATTACHMENT + r')'+_UNNAMED_ATTACHMENT_END+r')' if implicit else named)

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
    head=_IMPLICIT_ACTION.match(clause.strip())
    if head is None:return False
    # Only the same affirmative directive's named operands can share a verb.
    # A later comma/prohibition cannot lend its names to this source set.
    operands=re.split(r'[，,。；;！？!?\n]',clause.strip()[head.end():],maxsplit=1)[0].lstrip()
    operands=re.sub(r'^(?:现有|当前|已加载的|(?:本|新)会话(?:内|中)?的?)\s*','',operands)
    from data_agent.agent.request_language import affirmative_directive
    if not affirmative_directive(head[0]):return False
    return bool(re.match(named,operands,re.IGNORECASE) or affirmative_directive(operands)
        and any(not re.match(r'\s*(?:仅|只)(?:作|供)?(?:为)?(?:参考|备用)',operands[match.end():])
                for match in re.finditer(r'(?:和|及|与|、)\s*'+named,operands,re.IGNORECASE)))

def _named_upload_alias_clauses(original,uploads):
    """Exact input aliases; analysis duties remain in the full original."""
    from data_agent.agent.request_language import affirmative_directive
    rows=[]
    alias_name=r'(?P<alias>[^\W\d][\w-]*)'
    for part in _CLAUSES.finditer(original):
        clause=part[0].strip()
        matches=[]
        for source,upload in uploads.items():
            match=re.fullmatch(r'(?:问题\s*[1-9]\d*\s*[:：]\s*)?'+_REQUEST+
                r'(?:把|将)\s*'+_source_operand(upload['filename'])+
                r'\s*命名为\s*'+alias_name+r'\s*[，,]\s*(?P<use>.+)',clause)
            if match is None or not affirmative_directive(clause):continue
            head=_IMPLICIT_ACTION.match(match['use'])
            measure=_literal_measurement(match['use'][head.end():].rstrip('。；;！？!?').strip()) if head else None
            if measure and not _restricted(measure):
                matches.append((source,match['alias'],clause))
        if len(matches)==1:
            source,alias,_=matches[0]
            if alias not in uploads or alias==source:rows.extend(matches)
        # Equal filenames cannot choose a ticket, even via the proposed alias.
    # An explicit data directive can name its one current attachment and
    # exact alias before further analysis constraints. The attachment is
    # implicit only for one actual ticket; names, versions and hashes stay exact.
    for source,upload in uploads.items():
        operand=_attachment_operand(_source_operand(upload['filename']),implicit=len(uploads)==1)
        if len(uploads)==1:
            operand=r'(?:'+operand+r'|(?:上传)?(?:附件|文件)'+_UNNAMED_ATTACHMENT_END+\
                r'|上传(?:的)?数据'+_UNNAMED_ATTACHMENT_END+r')'
        pattern=(r'(?:^|(?<=[。；;！？!\n]))\s*(?P<directive>'+_REQUEST+
            r'(?:分析|检测|诊断|检查|处理|解释|评估|加载|载入|导入)\s*'+operand+
            r'(?:的[^，,。；;！？!\n]*)?\s*(?:[，,]|并)\s*(?:把|将)其命名为\s*'+alias_name+
            r')(?:\s*[；;]\s*(?P<use>[^。；;！？!\n]+))?[。；;！？!]?')
        for match in re.finditer(pattern,original):
            if sum(other['filename']==upload['filename'] for other in uploads.values())!=1:continue
            alias=match['alias']
            if (affirmative_directive(match['directive'])
                    and (alias not in uploads or alias==source)):
                rows.append((source,alias,match[0].strip()))
    return [row for row in rows if sum(other[1]==row[1] for other in rows)==1]

def _declared_upload_set(original, uploads):
    """Check an explicit same-name list without granting any source read."""
    # Recognize an attempted declaration before validating it. A malformed
    # count or incomplete list must not enable the annotation-only fallback.
    declaration = re.match(_REQUEST + r'(?:加载|载入|导入)\s*'
        r'(?P<count>[^，,。；;！？!\n]*?)附件[，,]?\s*', original)
    if declaration is None:
        return None
    count_text = declaration['count'].strip()
    if count_text and not (count_text.endswith(('份', '个'))
            or re.match(r'[一二两三四五六七八九十0-9]', count_text)):
        return None
    parts = re.split(r'[；;]', re.split(r'[。！？!\n]',
        original[declaration.end():], maxsplit=1)[0])
    if '命名为' not in parts[0]:
        return None
    aliases = parts[0].strip()
    for part in parts[1:]:
        if not re.match(r'\s*(?:把|将)其', part):
            break
        aliases += '；' + part.strip()
    count_match = re.fullmatch(
        r'(?:(?P<count>[一二两三四五六七八九十]|[0-9]+)\s*(?:份|个)?)?', count_text)
    if count_match is None:
        return False
    syntax = r'(?:把|将)其命名为\s*[A-Za-z0-9_-]+'
    sequence = syntax + rf'(?:\s*(?:和|及|与|、|；|;)\s*{syntax})+'
    assignments = re.findall(r'(?:把|将)其命名为\s*([A-Za-z0-9_-]+)', aliases)
    count = count_match['count']
    return bool(len(uploads) > 1 and len(assignments) == len(uploads)
        and set(assignments) == uploads.keys()
        and (count is None or count in {str(len(uploads)),
            *[key for key, value in _CN_COUNT.items() if value == len(uploads)]})
        and re.fullmatch(sequence, aliases))


def _source_operation_forbidden(original, operand, *, input_only, set_operand=None, other_operands=()):
    """Fold literal source limits and their explicit revisions in original order."""
    from data_agent.agent.request_language import affirmative_operation, operation_segments

    action = r'(?:读取|读|使用|用|加载|载入|导入|计算|统计|分析)'
    operation = r'(?P<actions>' + action + r'(?:\s*(?:或|和|及|与)\s*' + action + r')*)\s*'
    pattern = re.compile(operation + operand, re.IGNORECASE)
    set_pattern = re.compile(r'(?P<prefix>.*?)' + operation + set_operand, re.IGNORECASE) if set_operand else None
    applicable = r'读取|读|使用|用|' + (r'加载|载入|导入' if input_only else r'计算|统计|分析')
    bare = re.compile(r'(?:不要|不得|禁止|别|不)\s*' + operand, re.IGNORECASE)
    set_bare = re.compile(_REQUEST + r'(?:不要|不得|禁止|别|不)\s*' + set_operand, re.IGNORECASE) if set_operand else None
    standby = re.compile(operand + r'\s*(?P<role>(?:仅|只)(?:作|供)?(?:为)?(?:参考|备用))', re.IGNORECASE)
    # Disclosure limits remain in the original publication request. They
    # neither revoke an allowed calculation nor grant a source read.
    only_verbs = applicable
    only_other = [re.compile(_REQUEST + r'(?:仅|只)(?:' + only_verbs + r'|采用)?\s*' + other,
                            re.IGNORECASE) for other in other_operands]
    groups = {'读取':'read','读':'read','使用':'use','用':'use',
              '加载':'load','载入':'load','导入':'load','计算':'calculate','统计':'calculate','分析':'analyze'}
    blocked = set()
    reference_only = exclusive_other = False
    # Literal identities may contain punctuation or negative-looking words.
    # Both source and other-source operands remain opaque to polarity.
    protected = r'(?:' + '|'.join([operand, *other_operands,
        _ATTACHMENT_PREFIX + r'\s*的\s*' + _FILE_TOKEN]) + r')'
    for first, last in operation_segments(original, literal_operand=protected, clause_boundaries=True):
        clause = original[first:last].strip(' ，,。；;！？!?\r\n')
        correction = bool(re.match(r'更正\s*[:：]', clause))
        # Preserve literal/quoted identities while scoping a negation to its
        # own coordinated operation. A correction cannot clear another source
        # or another explicitly prohibited operation.
        for start, end in operation_segments(clause, literal_operand=protected):
            current = clause[start:end]
            events = [(m.start(), 'bare', m) for m in bare.finditer(current)]
            events += [(m.start(), 'operation', m) for m in pattern.finditer(current)]
            events += [(m.start(), 'standby', m) for m in standby.finditer(current)]
            if set_bare and (match := set_bare.fullmatch(current)):
                events.append((match.start(), 'bare', match))
            if set_pattern and (match := set_pattern.fullmatch(current)):
                events.append((match.start('actions'), 'set', match))
            for only in only_other:
                if (match := only.match(current)) and not re.search(
                        r'(?:和|及|与|、)\s*' + operand, current, re.IGNORECASE):
                    events.append((match.start(), 'only_other', match))
            for _, kind, match in sorted(events, key=lambda event: event[0]):
                prefix = match['prefix'] if kind == 'set' else current[:match.start()]
                prefix = re.sub(protected, ' ', prefix, flags=re.IGNORECASE)
                if kind == 'bare':
                    blocked.update(groups.values())
                elif kind in {'standby', 'only_other'}:
                    positive = kind == 'only_other' or affirmative_operation(prefix, match['role'])
                    if kind == 'standby':
                        if positive or correction:
                            reference_only = positive
                    elif positive:
                        exclusive_other = True
                else:
                    actions = {groups[m[0]] for m in re.finditer(applicable, match['actions'])}
                    if not affirmative_operation(prefix, match['actions']):
                        blocked.update(actions)
                    elif correction:
                        blocked.difference_update(actions)
                        if actions and kind == 'operation':
                            # An explicit use of this exact source replaces
                            # its earlier reference-only/excluded role. A later
                            # reference qualifier or prohibition still wins.
                            reference_only = exclusive_other = False
    return bool(blocked or reference_only or exclusive_other)


def _upload_set_operand(uploads):
    counts = '|'.join(map(re.escape, [str(len(uploads)),
        *[key for key, value in _CN_COUNT.items() if value == len(uploads)]]))
    return (r'(?:各表|每表|所有表|全部表|(?:这|当前)?(?:' + counts + r')表|'
        r'(?:当前|本轮)\s*(?:上传的|(?:' + counts + r')个来源))(?:的数据)?\s*')


def _analysis_source_excluded(original, name, intake, aliases, *, identity=None, input_only=False):
    """Share source exclusions across literal names and actual bound origins."""
    sources = {source for source, alias, _ in aliases if alias == name}
    sources.update(source for source, upload in intake.items()
        if source == name or upload['filename'] == name)
    if identity:
        origins = identity.get('source_origins', ())
        actual_sources = {source for source, upload in intake.items()
            if any(origin in upload.get('identity', {}).get('source_origins', ()) for origin in origins)}
        if any(_analysis_source_excluded(original, source, intake, aliases, input_only=input_only) for source in actual_sources):
            return True
        sources.update(actual_sources)
    linked={name,*sources,*[alias for source,alias,_ in aliases if source in sources],
        *[intake[source]['filename'] for source in sources]}
    operand=_attachment_operand(r'(?:'+'|'.join(_source_operand(value) for value in
        sorted(linked))+')',implicit=False)
    if len(intake)==1 and sources:
        # A sole actual attachment's generic reference has the same exclusion
        # authority as its exact filename/alias, never a different named file.
        generic=(r'(?:(?:'+_ATTACHMENT+r')|(?:(?:本轮|本次|当前)\s*)?(?:上传)?(?:文件|附件)|上传(?:的)?数据)'
                 +_UNNAMED_ATTACHMENT_END)
        operand=r'(?:'+operand+'|'+generic+')'
    others = [_attachment_operand(_source_operand(other)) for other in
              {*intake, *[upload['filename'] for upload in intake.values()], *[alias for _, alias, _ in aliases]}
              if other not in linked]
    return _source_operation_forbidden(original, operand, input_only=input_only,
        set_operand=_upload_set_operand(intake) if sources else None, other_operands=others)


def original_analysis_clauses(root, name, *, request_text=None):
    """Positive original actions whose grammatical operand is this object."""
    intake = root.get('request_upload_sources', {})
    original = request_text if request_text is not None else _owned_request_context._without_upload_footer(root['original_text'], intake)
    aliases=_named_upload_alias_clauses(original,intake)
    source=next((source for source,alias,_ in aliases if alias==name),name)
    upload = intake.get(source)
    from data_agent.agent.request_language import literal_business_title,affirmative_directive
    if _analysis_source_excluded(original, name, intake, aliases):
        return []  # Neither a coordinated clause nor annotation erases exclusions.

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
    named += [clause for source,alias,clause in aliases if name in {source,alias} and clause not in named]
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
    collective=r'(?:各表|每表|所有表|全部表|(?P<counted>(?:这|当前)?(?:'+'|'.join(counts)+r')表))'
    all_sources = re.compile(_REQUEST + r'(?:同时)?(?:分别)?(?:(?:分析|对比|比较)\s*' + current_set
        + r'|(?:交付|给出|报告|展示|尝试)\s*'+collective+r')(?P<detail>[^，,。；;\n]*)')
    declared_set = _declared_upload_set(original, intake)
    if (declared_set is False or not declared_set
            and not _owned_request_context._upload_reference_lines(intake) <= set(root['original_text'].splitlines())):
        return []
    if any(re.search(_source_operand(upload['filename']), clause, re.IGNORECASE) for clause in clauses):
        return []  # A separate file mention must be resolved by its own clause.
    # Locate a complete affirmative directive after a comma, but retain its
    # complete original carrier for obligation and review scope.
    current_set = [clause for clause in clauses
        if any((match := all_sources.match(part[0].strip()))
            and (not match['counted'] or declared_set)
            and not re.search(r'\.[A-Za-z0-9]+', match['detail'])
            for part in _DIRECTIVE_CLAUSES.finditer(clause))]
    if declared_set:
        # These operands refer only to the exactly named, current input set.
        # A merge still needs its actual parameters approved by the one C14.
        current_set += [clause for clause in clauses if re.fullmatch(_REQUEST +
            r'(?:(?:同时)?保留各自原?行数|按\s*[A-Za-z_][A-Za-z0-9_]*\s*合并保存\s*[A-Za-z_][A-Za-z0-9_]*'
            r'(?:[，,]\s*(?:同时)?保留各自原?行数)?)[。；;！？!?]?',
            clause) and (count == 2 or '合并' not in clause)]
    return current_set

def upload_input_requested(root, name, action, target=None, *, require_positive=True):
    """Verify the original attachment operand and, for a new alias, its name."""
    uploads = root.get('request_upload_sources', {})
    filename = uploads[name]['filename']
    operand = _attachment_operand(_source_operand(filename), implicit=len(uploads) == 1)
    original = _owned_request_context._without_upload_footer(root['original_text'], uploads)
    aliases = _named_upload_alias_clauses(original, uploads)
    if (_analysis_source_excluded(original, name, uploads, aliases, input_only=True)
            or _analysis_source_excluded(original, target or name, uploads, aliases,
                identity=uploads[name].get('identity'), input_only=True)):
        return False
    change = r'(?:(?:把|将)\s*[^，,。；;]+?\s*)?改用\s*' + operand
    load = r'(?:加载|载入|导入)(?:为|到|至|成)?\s*'
    if action in {'load_data','read_file'}:
        input_operand = (r'(?:' + _attachment_operand(_source_operand(filename),implicit=True)
                         + r'|(?:任何|所有|全部)?\s*(?:附件|文件)'+_UNNAMED_ATTACHMENT_END+r'|'
                         + _source_operand(target or name) + r'|(?:文件|附件)\s*' + _source_operand(filename) + ')')
        if _source_operation_forbidden(original, input_operand, input_only=True):
            return False
        if not require_positive:
            bound=_positional_alias_binding(original,uploads)
            if bound is None and re.match(_REQUEST+r'第',original):return False
            return not (bound is not None and target and bound.get(target)!=name)
        if action=='read_file':return bool(original_analysis_clauses(root,name))
        if any(source==name and alias==target for source,alias,_ in _named_upload_alias_clauses(original,uploads)):
            return True  # Exact alias input; analysis prohibitions own only analysis.
        if (len(uploads)==1 and target and re.fullmatch(_REQUEST
                +r'(?:加载|载入|导入)(?:为|到|至|成)\s*'+_source_operand(target)+r'[。！？!?]?\s*',original)):
            return True  # The sole current ticket supplies the omitted input operand.
        # An explicit same-name list binds each current ticket independently.
        # It cannot assign a different alias or select a subset of the uploads.
        if target == name and _declared_upload_set(original, uploads):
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
            operand = (r'(?:' + operand + r'|(?:本轮|新|当前)上传文件'+_UNNAMED_ATTACHMENT_END
                       +r'|本轮第(?:[1-9]\d*|[一二三四五六七八九十百]+)版附件(?=\s*是同一业务(?:数据)?的新版))')
        requested = (r'(?:(?:把|将|用)\s*)?' + operand + r'\s*(?:替换|更新|回载|恢复到|载入|加载)|'
                     + operand + r'\s*作为同一业务对象的(?:新数据版本|新版)\s*(?:载入|加载)|'
                     + change + r'|' + operand + r'\s*是[^，,。；;]*新版')
        if target and action in {'reload_data', 'replace_current_analysis_source'}:
            same_business = r'同一\s*' + _source_operand(target) + r'\s*业务\s*改用\s*' + operand
            requested = same_business if action == 'replace_current_analysis_source' else requested + '|' + same_business
    return bool(re.search(r'(?:^|[，,。；;！？!\n])\s*' + _REQUEST + r'(?:现在\s*)?(?:(?:把|将)\s*)?(?:' + requested + r')', original, re.IGNORECASE))

def _continued_measurement(owner, span):
    from data_agent.agent.request_language import HISTORICAL_DEMONSTRATIVE, QUOTED_HISTORY_NAME, history_operand, literal_business_title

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
        source = '(?:' + source + '|(?:' + _ATTACHMENT + ')'+_UNNAMED_ATTACHMENT_END+')'
    prefix = re.match(r'\s*' + _REQUEST + rf'(?:计算|统计|{_REPORT}|给出|calculate|compute)\s*(?:(?:现有|当前|已加载的|(?:本|新)会话(?:内|中)?的?)\s*)?'
                      + source + r'\s*', quote, re.IGNORECASE)
    if not prefix:
        return []
    measurement_text = _MEASUREMENT_PRESENTATION.sub('', quote)
    tail = re.sub(r'^\s*(?:全表\s+|表|数据集)?\s*(?:的\s*)?(?:实际\s*)?', '', measurement_text[prefix.end():])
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
    if not root or root.get('local_analysis_binding_version') != _owned_request_context.LOCAL_ANALYSIS_BINDING_VERSION:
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


def target_datasets(requirement):
    if requirement.get("scope_issue"): return []
    return sorted(set(requirement.get("business_scope",{}).get("datasets",[])) |
                  {n for d in [*requirement.get("necessary_deliveries",[]),*business_delivery_proposals(requirement)]
                   for n in d["scope"].get("datasets",[])})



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

_SOLE_DIFFERENCE = re.compile(r'(?:只|仅|只需|只要|仅需)\s*(?:报告|给出|要|需)?\s*(?:差值|差额)')

def _sole_difference_scope(root, receipts):
    """The request asks only for the difference and one compare receipt proves it."""
    from data_agent.agent.request_context import _without_upload_footer
    from data_agent.agent.request_language import affirmative_directive

    original = _without_upload_footer(root.get('original_text') or '', root.get('request_upload_sources', {}))
    clauses=[clause[0] for clause in _DIRECTIVE_CLAUSES.finditer(original)]
    directives=[(index,match) for index,clause in enumerate(clauses)
                for match in _SOLE_DIFFERENCE.finditer(clause)]
    if not directives:
        return None
    index,match=directives[-1]
    if (not re.fullmatch(_REQUEST+r'(?:现在\s*)?'+_SOLE_DIFFERENCE.pattern,clauses[index].strip())
            or any(re.search(r'(?:报告|输出|展示|给出)\s*(?:差值|差额)',clause)
                   and not affirmative_directive(clause)
                   for clause in clauses[index+1:])):
        return None
    sources = analysis_obligation_sources(root)
    if len(sources) != 1:
        return None
    name, identity = next(iter(sources.items()))
    matched = [row for row in receipts
               if row.get('tool_name') == 'compare_periods' and not row.get('exploration_only')
               and row.get('data_identities') == {name: identity}]
    if len(matched) != 1:
        return None
    arguments = matched[0].get('arguments') or {}
    return {'datasets': [name], 'metrics': list(arguments.get('metrics') or ()),
            'quantity': 'difference',
            'parameters': {key: arguments[key] for key in ('period_a', 'period_b') if key in arguments}}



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
    canonical_sources = {m.get('request_id') for m in _expanded_public_history(messages, state.session_id, strict=True)
                         if m.get('role') == 'user'}
    eligible = set()
    for record in records.values():
        if record.session_id != state.session_id:
            continue
        continuation = record.continuation_context
        if continuation.get('request_id') and continuation['request_id'] not in canonical_sources:
            continue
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
            if not names and requirement.get('request_root'):
                names=tuple(sorted(analysis_obligation_sources(requirement)))
                if not names and (uploads:=requirement.get('request_upload_sources')):
                    aliases={source:alias for source,alias,_ in
                        _named_upload_alias_clauses(requirement['original_text'],uploads)}
                    names=tuple(sorted({aliases.get(source,source) for source in uploads}))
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


def record_operation_delivery_failure(context, tool_name, tool_args, structured_data, *, failed, execution_binding):
    """Update the existing source/operation obligation from its actual execution observation."""
    from data_agent.agent.operation_contracts import CONVERSATION_OPERATIONS, operation_spec
    state = context.analysis_state
    # A typed, predeclared configuration/export failure belongs to its necessary
    # delivery. It grants no successful receipt, effect or data claim.
    from data_agent.agent.operation_contracts import CONVERSATION_OPERATIONS, operation_spec
    if state is not None and execution_binding is not None and tool_name in CONVERSATION_OPERATIONS:
        before_requirements = deepcopy(state.answer_requirements)
        spec = operation_spec(tool_name, tool_args or {})
        bound = execution_binding.get("operation_binding", {})
        exact = (bound.get("session_id") == context.session_id and bound.get("operation") == spec
                 and bound.get("permission_scope") == "current_session_conversation_export")
        failure = structured_data if isinstance(structured_data, dict) else {}
        if exact:
            for req in state.answer_requirements:
                if req.get("lifecycle_status") != "active" or req["id"] not in execution_binding.get("requirement_ids", []):
                    continue
                for delivery in req.get("necessary_deliveries", []):
                    if (delivery["id"] not in execution_binding.get("required_delivery_ids", [])
                            or delivery["kind"] != "operation" or delivery["scope"].get("operation") != spec):
                        continue
                    failures = req.setdefault("source_binding", {}).setdefault("operation_failures", {})
                    if failure.get("error_type") in {"conversation_export_failed"}:
                        failures[delivery["id"]] = {"operation": spec, "code": failure["error_type"], "reason": failure["error"]}
                    elif not failed:
                        failures.pop(delivery["id"], None)
        if state.answer_requirements != before_requirements:
            try:
                state.save()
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
