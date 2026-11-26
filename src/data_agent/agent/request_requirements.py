"""Original business obligations, source binding and effective user revisions."""
import data_agent.agent.request_context as _owned_request_context
import data_agent.agent.confirmation.models as _owned_models
import data_agent.agent.publication.source_scope as _owned_source_scope
from copy import deepcopy
import hashlib
import json
import re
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
    A native input may link the root to itself before any calculation. It is
    still this request's owner; a distinct selected business keeps its own
    frozen source map.
    """
    if not root or not root.get('request_root') or root.get('lifecycle_status')!='active':
        return None, False
    linked=root.get('business_requirement_id')
    if linked and linked != root['id']:
        owner=next((r for r in state.answer_requirements if r['id']==linked),None)
        return (owner,False) if owner and owner['id']==owner_id and owner.get('lifecycle_status')=='active' else (None,False)
    return (root,True) if owner_id==root['id'] else (None,False)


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
    read_source=_owned_request_context._request_source_reader(history,state.session_id)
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
            original=read_source(source['source_message_ref'])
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
    effective=_project_scope_amendments(state, history, effective, records, order, ownership=amendment_ownership)
    return _project_request_obligations(effective)


def request_revision_references(state, history, *, confirmation_records=None):
    """Navigation to original typed changes, never a stored effective verdict."""
    effective=load_confirmed_scope_requirements(state,history,confirmation_records=confirmation_records)
    roots=[r for r in effective if r.get('request_root')]
    by_source={r['source_message_ref']:r for r in roots}
    if len(by_source)!=len(roots):
        raise ContractError('requirement_source','修订索引的规范原请求身份重复。')
    read_source=_owned_request_context._request_source_reader(history,state.session_id)
    references={}

    def add(source_ref,business,operation,*,names=(),confirmation_id=None,response_id=None):
        root=by_source.get(source_ref)
        if root is None or root.get('lifecycle_status')!='active':return
        original=read_source(source_ref)
        if (root['source_start']!=0 or root['source_end']!=len(original)
                or root['original_text']!=original or type(root['source_history_revision']) is not int):
            raise ContractError('requirement_origin','修订导航缺少准确的完整原请求。')
        row=references.setdefault(source_ref,{'original_text':original,'tags':set()})
        row['tags'].update(('user','business_revision','request:'+root['id'],
            'source_ref:'+source_ref,'history_revision:'+str(root['source_history_revision']),
            'business:'+business,'operation:'+operation))
        row['tags'].update('dataset:'+name for name in names)
        if confirmation_id:row['tags'].add('confirmation:'+confirmation_id)
        if response_id:row['tags'].add('response:'+response_id)

    for owner in roots:
        if owner.get('business_requirement_id')!=owner['id']:continue
        for change in owner.get('business_changes',()):
            operation=change.get('operation')
            if operation not in {'withdraw','replace_source'}:continue
            root=by_source.get(change.get('source_message_ref'))
            expected={'action':{'withdraw':'withdraw_current_analysis','replace_source':'replace_current_analysis_source'}[operation],
                      'owner_id':owner['id'],'source_message_ref':change['source_message_ref']}
            selected=(root or {}).get('business_request',{})
            if any(selected.get(key)!=value for key,value in expected.items()):
                raise ContractError('business_origin','修订导航与原业务事务出处不一致。')
            names=change.get('scope',{}).get('datasets',()) if change.get('scope') else ()
            if operation=='replace_source':names=(change['data'],change['replacement'])
            add(change['source_message_ref'],owner['id'],operation,names=names)
    for root in roots:
        for entry in root.get('recorded_scope_amendments',()):
            if entry['owner_requirement_id']!=root['id']:continue
            add(entry['change_source']['source_message_ref'],entry['original']['business_requirement_id'],
                'scope_amendment',names=entry['before']['datasets'],
                confirmation_id=entry['confirmation_id'],response_id=entry['response_id'])
        for change in root.get('confirmed_necessary_scope',{}).get('scope_changes',()):
            add(change['request_source']['source_message_ref'],root['confirmed_necessary_scope']['business_requirement_id'],
                'confirmed_scope_change',names=change['before'].get('datasets',()),
                confirmation_id=change['confirmation_id'],response_id=change['response_id'])
    return {ref:{'original_text':row['original_text'],'tags':sorted(row['tags'])}
            for ref,row in references.items()}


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
        sources=deepcopy(root.get('source_data_identities',{}))
        # The business owner advances its current identities at commit, while
        # these original proposals keep their original scope. Reconstruct their
        # starting versions from the same committed changes before projecting.
        for change in reversed(owner.get('business_changes',())):
            changed_request=by_request.get(change['source_message_ref'])
            if changed_request is None:
                raise ContractError('business_origin','业务变更缺少准确规范原请求。')
            if (change.get('operation')=='replace_source'
                    and changed_request['source_history_revision']>=root['source_history_revision']
                    and sources.get(change['replacement'])==change['new_identity']):
                sources.pop(change['replacement'])
                sources[change['data']]=deepcopy(change['old_identity'])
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
                root['source_data_identities']=sources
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

def independent_continuation(root, owner, *, proposed=False):
    sources = root.get('source_data_identities', {}) or (root.get('request_upload_sources', {}) if proposed else {})
    historical = owner.get('source_data_identities', {})
    return (bool(sources and historical) and owner['id'] != root['id']
            and not sources.keys() & historical.keys()
            and root.get('business_request', {}).get('action') in {None, 'start_analysis'}
            and (not root.get('business_requirement_id')
                 or root.get('business_requirement_id') == root['id']
                 and root.get('source_data_identities', {}).keys() <= sources.keys()))

def qualify_continued_obligations(loop, root, owner, proposals, *, proposed_calls=()):
    """A continuation proposes scopes on the exact original business versions."""
    sources = owner.get('source_data_identities', {})
    for name, identity in sources.items():
        if not loop.context.workspace._receipt_identity_matches(name, identity):
            raise ContractError('business_obligation_version', '原业务来源版本已变化。', recoverability='correct_proposal')
    return _declared_business_obligations(loop, root,
        {'datasets':list(sources), 'obligations':proposals}, proposed_calls)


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

def _amendment_source(read_source, source):
    fields(source,{'source_message_ref','source_start','source_end','original_text'})
    original=read_source(source['source_message_ref'])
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

def _amendment_original_owner(requirements,read_source,original):
    """A whole old request root is stronger than a legal source fragment."""
    source=_amendment_original(original)
    old=next((r for r in requirements if r['id']==original['owner_requirement_id']),None)
    if (old is None or not old.get('request_root') or old.get('lifecycle_status')!='active'
            or old.get('business_requirement_id')!=original['business_requirement_id']
            or any(old.get(k)!=source[k] for k in source)):
        raise ContractError('scope_amendment_owner','具名旧项不是同业务仍有效的规范原请求。')
    canonical=read_source(source['source_message_ref'])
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
    read_source=_owned_request_context._request_source_reader(history,state.session_id)
    root=current_request_root(state,history.messages)
    owners=selected_business_owners(state,[root['id']] if root else [])
    if root is None or frame.request_id!=root['source_message_ref'] or len(owners)!=1:
        raise ContractError('scope_amendment_owner','先沿原业务事务选择实际同业务，不能借上一游标。')
    business=next(iter(owners))
    effective=load_confirmed_scope_requirements(state,history) if validate_target else state.answer_requirements
    amendments=[];total=0
    for row in proposal['amendments']:
        original=frame.original_span(loop,row['original_ref'],history=history)
        owner=_amendment_original_owner(effective,read_source,original)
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
    read_source=_owned_request_context._request_source_reader(history,state.session_id)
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
        _amendment_original_owner(state.answer_requirements,read_source,row['original'])
        _amendment_source(read_source,row['change_source'])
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
    read_source=_owned_request_context._request_source_reader(history,state.session_id)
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
        _amendment_source(read_source,payload['request_source'])
        for limit in payload['explicit_limits']:_amendment_source(read_source,limit)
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
                owner = _amendment_original_owner(staged,read_source,original)
                _amendment_source(read_source,amendment['change_source'])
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
def _declared_business_obligations(loop, root, arguments, proposed_calls):
    """Normalize typed proposals; complete original coverage stays with review."""
    from data_agent.agent.delivery_contracts import normalize_delivery, OPEN_KINDS
    from data_agent.agent.request_context import resolve_request_source
    proposed_calls = [call if isinstance(call, dict) else
        {'id':call.id, 'name':call.name, 'arguments':call.arguments} for call in proposed_calls]
    proposals = arguments.get('obligations') or []
    if not isinstance(proposals, list) or len(proposals)>32:
        raise ContractError('business_obligations', '义务提议必须为有界清单。', recoverability='correct_proposal')
    declared = []
    for proposal in proposals:
        fields(proposal, {'kind'}, {'scope','source_ref','action_index'})
        source, position = resolve_request_source(loop, proposal.get('source_ref'))
        quote = position['text']
        span = position['start'], position['end']
        kind = proposal['kind']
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
        for dataset in delivery['scope'].get('datasets', ()):
            identity = loop.context.workspace._publication_data_identity(dataset)
            if (dataset not in arguments['datasets'] or not identity
                    or not loop.context.workspace._receipt_identity_matches(dataset, identity)):
                raise ContractError('business_obligation_version', '结果提议须绑定真实当前业务来源。',
                    fault_scope='call', recoverability='correct_proposal')
        row = {'delivery':delivery, 'source':{'start':span[0], 'end':span[1]},
            'source_ref':position['ref'],
            'kind':'operation' if kind=='operation' else 'explanation' if kind in OPEN_KINDS else 'result'}
        if action is not None: row['action_call_id']=proposed_calls[proposal['action_index']]['id']
        if row not in declared: declared.append(row)
    return declared


def business_obligation_origins(root):
    """Only typed proposals and named transactions carry host-bound positions."""
    origins = deepcopy(root.get('obligation_origins', []))
    for proposal in root.get('request_obligations', ()):
        item = {key:deepcopy(proposal[key]) for key in ('source','kind')}
        if item not in origins: origins.append(item)
    transition = root.get('business_request', {})
    if transition.get('action') in {'replace_current_analysis_source','withdraw_current_analysis'}:
        item = {'source':{'start':0,'end':len(root['original_text'])},'kind':'operation'}
        if item not in origins: origins.append(item)
    return origins


def business_delivery_proposals(root):
    """Unconfirmed proposals share matching, never the necessary denominator."""
    return [row['delivery'] for row in root.get('request_obligations',())]


def bind_proposed_analysis_obligations(loop, root, arguments, *, proposed_calls=()):
    """Bind current source identities and optional typed business proposals."""
    names = arguments['datasets']
    sources = {name:loop.context.workspace._publication_data_identity(name) for name in names}
    if any(not identity or not loop.context.workspace._receipt_identity_matches(name, identity)
            for name, identity in sources.items()):
        raise ContractError('business_obligation_version', '登记来源须已由真实输入成功载入。',
            fault_scope='call', recoverability='correct_proposal')
    declared = _declared_business_obligations(loop, root, arguments, proposed_calls)
    if not names and (not declared or any(row['delivery']['kind']!='operation' for row in declared)):
        raise ContractError('business_obligations', '空来源只允许已具名的真实纯操作。',
            fault_scope='call', recoverability='correct_proposal')
    return sources, declared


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
