"""Tools for persisting structured analysis planning artifacts."""

from __future__ import annotations
from data_agent.agent.operation_effects import operation_deliveries

from data_agent.tools.evidence_input import EVIDENCE_INPUT_SCHEMA

import json

from data_agent.tools.registry import registry


_STAT_DETAIL_FIELDS = [
    "metrics",
    "sample_size",
    "time_scope",
    "calculation_method",
    "method_detail",
    "significance",
    "correlation",
    "confidence_interval",
]


def _mark_statistical_detail_status(payload: dict) -> dict:
    fields = payload.get("statistical_detail_required_fields", _STAT_DETAIL_FIELDS)
    gaps = [field for field in fields if payload.get(field) in (None, "", [], {})]
    projection_gaps = payload.get("statistical_projection_gaps") or []
    if any(not isinstance(item, dict) or item.get("blocking", True) for item in projection_gaps):
        gaps.append("statistical_projection")
    payload["statistical_detail_gaps"] = gaps
    payload["statistical_detail_status"] = "complete" if not gaps else "missing"
    return payload

def _session_id() -> str:
    try:
        from data_agent.agent.context import get_current_context
        ctx = get_current_context()
        if ctx is not None:
            return ctx.session_id
    except Exception:
        pass
    try:
        from data_agent.tools.visualization import current_session_id
        return current_session_id()
    except Exception:
        return ""


def _current_state():
    try:
        from data_agent.agent.analysis_state import current_analysis_state
        return current_analysis_state()
    except Exception:
        return None


def _business_owner(*, unfinished=False, data=None, task_id=None):
    """Resolve a host-owned business task; never select a model goal graph."""
    from data_agent.agent.publication.turns import current_turn_owner
    from data_agent.agent.request_context import ensure_request_root
    from data_agent.agent.publication.contracts import ContractError, digest, encode
    from data_agent.agent.publication.answer_source import business_task_binding
    from data_agent.agent.request_requirements import selected_business_task
    loop, frame = current_turn_owner()
    frame.validate_admission(loop)
    state=loop.context.analysis_state
    current=ensure_request_root(loop)
    binding=business_task_binding(loop.context,unfinished=unfinished,data=data)
    roots=[r for r in state.answer_requirements if r['id'] in binding['task_ids']]
    selected_id, confirmed = selected_business_task(current, binding, task_id)
    if not roots:
        raise ContractError('business_task_missing','没有当前可继续或变更的原业务任务。',recoverability='finalize')
    if selected_id is None:
        from data_agent.agent.confirmation.models import QuestionCandidate, ConfirmationOption, AnswerMode
        fingerprint=digest(encode(binding))
        candidate=QuestionCandidate(confirmation_id='business_'+fingerprint[-24:],session_id=loop.session_id,
            turn_id=frame.turn_id,decision_key=loop.session_id+':business:'+fingerprint,
            source='native_business',operation='select_business_task',question='请选择要继续或变更的原业务分析。',
            decision_impact='选择只绑定原业务任务，不扩大数据权限或改变其方法。',answer_mode=AnswerMode.SINGLE_SELECT,
            options=tuple(ConfirmationOption(value=r['id'],label=r['original_text'],description='原请求及其有效业务范围') for r in roots),
            blocking_surfaces=('execution','publication'),skippable=True,resolution_action='record_confirmation_answer',
            resolution_params={'decision_kind':'goal_choice','missing_value':'业务分析对象','affected_operations':['select_business_task'],
                'business_scope':fingerprint,'business_task_binding':binding},
            data_version=fingerprint,spec_version=fingerprint)
        from data_agent.agent.confirmation.models import UserConfirmationRequired
        request=UserConfirmationRequired(candidate.question,[o.to_dict() for o in candidate.options])
        request.business_candidate=candidate
        raise request
    selected=next(r for r in roots if r['id']==selected_id)
    from data_agent.agent.execution_authorization import require_historical_business
    require_historical_business(loop, selected['id'], confirmed=confirmed)
    return loop,frame,selected


def _commit_business_change(loop,frame,mutate, *, action=None, arguments=None, continuation=False,
                            measurement_binding=None):
    from copy import deepcopy
    from data_agent.session.task_manager import task_manager
    from data_agent.agent.request_context import ensure_request_root
    state=loop.context.analysis_state
    frame.validate_admission(loop)
    before=deepcopy(state.__dict__)
    context_before=(list(loop.context.turn_requirement_ids),loop.context.requirement_revision)
    try:
        with task_manager.plan_transaction():
            current=ensure_request_root(loop)
            result=mutate(current)
            result['source_message_ref']=frame.request_id
            if action:
                selected={'action':action,'arguments':deepcopy(arguments or {}),
                    'owner_id':result['business_requirement_id'],'source_message_ref':frame.request_id}
                admission = getattr(loop, '_native_admission_state', None)
                key = 'business_continuation' if continuation else 'business_request'
                expected = (admission[2].get('_business_continuation') if continuation
                            and admission and admission[0] is frame and len(admission) == 3
                            else current.get('business_request') if not continuation else None)
                if continuation and measurement_binding is not None:
                    selected = dict(selected, measurement_binding=measurement_binding)
                    expected = dict(expected, measurement_binding=measurement_binding) if expected else None
                if (continuation and expected != selected) or current.get(key) not in (None, selected):
                    from data_agent.agent.publication.contracts import ContractError
                    raise ContractError('business_request_changed','实际业务变更不属于执行前固定的原请求事务。')
                current[key]=selected
            state.requirement_revision+=1
            loop.context.requirement_revision=state.requirement_revision
            frame._validate_owner(loop)
            state.save()
    except Exception:
        state.__dict__.clear();state.__dict__.update(before)
        loop.context.turn_requirement_ids,loop.context.requirement_revision=context_before
        raise
    frame.accept_admission(loop)
    loop._prompt_cache_dirty=True
    return json.dumps(result,ensure_ascii=False)


def _bind_business_request(loop,current,owner, *, continuation=False):
    from copy import deepcopy
    current['uses_data'] = bool(owner.get('source_data_identities'))
    if not continuation:
        current['business_requirement_id'] = owner['id']
    reference={k:deepcopy(current[k]) for k in ('source_message_ref','source_start','source_end','original_text','source_history_revision','source_history_digest')}
    if current['id']!=owner['id'] and reference not in owner.setdefault('continuation_refs',[]):owner['continuation_refs'].append(reference)
    loop.context.analysis_state.active_business_requirement_id=owner['id']
    prior = loop.context.turn_requirement_ids if continuation or current.get('business_continuation') else []
    loop.context.turn_requirement_ids=list(dict.fromkeys([current['id'],owner['id'],*prior]+[
        r['id'] for r in loop.context.analysis_state.answer_requirements if r.get('lifecycle_status')=='active'
        and r.get('request_root') and r.get('business_requirement_id')==owner['id']]))


def _business_obligations_schema(*, scope_required=False):
    from data_agent.agent.analysis_plan_contracts import DELIVERY_KINDS, business_scope_schema
    properties = {'dataset': {'type':'string', 'minLength':1, 'maxLength':128},
                  'source_text': {'type':'string', 'minLength':1, 'maxLength':128000},
                  'kind': {'enum':sorted(DELIVERY_KINDS)},
                  'scope': business_scope_schema(operation=False),
                  'action_index': {'type':'integer','minimum':0,'maximum':199}}
    return {'type':'array', 'minItems':1, 'maxItems':32, 'items':{
        'type':'object', 'additionalProperties':False, 'properties':properties,
        'allOf':[
            {'anyOf':[{'required':['source_text']},{'required':['kind']},{'required':['scope']}]},
            {'if':{'required':['kind'],'properties':{'kind':{'const':'operation'}}},
             'then':{'required':['action_index'],'not':{'required':['scope']}},
             'else':{'not':{'required':['action_index']}}},
            {'if':{'required':['kind'],'properties':{'kind':{'not':{'const':'operation'}}}},
             'then':{'required':['scope']}},
            *([{'anyOf':[{'required':['kind']},{'required':['scope']}]}] if scope_required else [])]}}


_REQUEST_QUOTE = {'type': 'string', 'minLength': 1, 'maxLength': 12000}


def _start_analysis_parameters():
    """Expose the same pure-operation exception to discovery, C14 and dispatch."""
    properties = {'datasets':{'type':'array','minItems':0,'maxItems':16,'uniqueItems':True,'items':{'type':'string','minLength':1}},
                      'obligations':_business_obligations_schema(),
                      'comparison_charts': {'type': ['object', 'null'], 'additionalProperties': False,
                          'required': ['chart_text'],
                          'properties': {'chart_text': _REQUEST_QUOTE}},
                      'report_export_text': {**_REQUEST_QUOTE, 'type': ['string', 'null']},
                      'missing_source': {'type': ['object', 'null'], 'additionalProperties': False,
                          'required': ['source_text'], 'properties': {'source_text': _REQUEST_QUOTE,
                              'next_step_text': _REQUEST_QUOTE}}}
    return {'type':'object','required':['datasets'],'additionalProperties':False,
        'properties':properties,'allOf':[{
            'if':{'required':['datasets'],'properties':{'datasets':{'maxItems':0}}},
            'then':{'required':['obligations'],'properties':{
                'obligations':{'items':{'required':['kind','action_index'],
                    'properties':{'kind':{'const':'operation'}},'not':{'required':['dataset']}}},
                'comparison_charts':{'type':'null'},'missing_source':{'type':'null'},
                'report_export_text':{'type':'null'}}}}]}


@registry.register(name='start_analysis',description='登记本次原问的独立新业务。仅不涉及数据的纯操作可用 datasets=[]，此时 obligations 每项须以 kind=operation/action_index 引用本次完整响应中的真实操作，不建数据分析计划。用 obligations 定位原问片段，comparison_charts 只在需要定位制图语义时提交真实 chart_text；比较范围由宿主绑定，不重复抄写比较原句，missing_source 提交具名缺表及所需下一步的引文。原问同时请求计算和导出本次正式结果时，report_export_text 引用独立导出分句，实际导出仍须提议 export_conversation。引文须逐字来自原问。登记不授权执行、不缩小完整原问。',
    declare=lambda context,args:operation_deliveries(context,args,'start_analysis'),
    parameters=_start_analysis_parameters(),
    capability={'capability_id':'business.start','category':'analysis_control'})
def start_analysis(datasets: list[str], obligations: list[dict] | None = None,
                   comparison_charts: dict | None = None, missing_source: dict | None = None,
                   report_export_text: str | None = None) -> str:
    from copy import deepcopy
    from data_agent.agent.publication.turns import current_turn_owner
    from data_agent.agent.request_context import ensure_request_root
    from data_agent.agent.publication.contracts import ContractError
    loop,frame=current_turn_owner();frame.validate_admission(loop)
    root=ensure_request_root(loop)
    if missing_source is not None:
        from data_agent.agent.request_requirements import check_missing_source_proposal
        check_missing_source_proposal(loop, root, datasets, missing_source)
    if root.get('business_requirement_id') or root.get('business_request',{}).get('action') not in {None,'start_analysis'}:
        raise ContractError('business_already_bound','本原请求已登记业务关系，不能再次新建。')
    identities={n:loop.context.workspace._publication_data_identity(n) for n in datasets}
    if any(not v for v in identities.values()):
        raise ContractError('business_source_missing','新业务须绑定明确、真实加载的当前来源。')
    if not datasets:
        from data_agent.agent.request_requirements import bind_proposed_analysis_obligations
        _, _, proposed = bind_proposed_analysis_obligations(loop, root, {
            'datasets':datasets,'obligations':obligations,'comparison_charts':comparison_charts,
            'missing_source':missing_source,'report_export_text':report_export_text},proposed_calls=frame.proposed_actions)
        if not proposed or proposed != root.get('request_obligations'):
            raise ContractError('business_obligations','纯操作须先绑定本请求准确的原问义务。')
    def mutate(current):
        current['business_scope']={'datasets':sorted(identities)}
        current['source_data_identities']=deepcopy(identities)
        _bind_business_request(loop,current,current)
        return {'status':'started','business_requirement_id':current['id'],'original_request':current['original_text']}
    arguments = {'datasets': datasets}
    if obligations is not None:
        arguments['obligations'] = obligations
    if comparison_charts is not None:
        arguments['comparison_charts'] = comparison_charts
    if report_export_text is not None:
        arguments['report_export_text'] = report_export_text
    return _commit_business_change(loop,frame,mutate,action='start_analysis',arguments=arguments)


@registry.register(name='continue_analysis',description='本原请求复用明确原业务及其原义务；多个任务真歧义时由原确认选择。只读回单项已交付统计时，用readback给quantity及sum/mean的metric；唯一当前业务来源及原文锚点由宿主绑定，可省dataset/source_text；rows无metric时省略。显式锚点仍严格核真；多源或原文多解时须给所指来源/原统计片段。补充工作用obligations表达尚缺的kind/scope，机械身份不重复抄写。',
    declare=lambda context,args:operation_deliveries(context,args,'continue_analysis'),
    schema_overrides={'obligations':_business_obligations_schema(scope_required=True),
                      'readback': {'type': ['object', 'null'], 'additionalProperties': False,
                          'required': ['quantity'],
                          'allOf':[{'if':{'required':['quantity'],'properties':{'quantity':{'enum':['sum','mean']}}},
                              'then':{'required':['metric'],'properties':{'metric':{'type':'string','minLength':1,'maxLength':256}}}}],
                          'properties': {'dataset': {'type': 'string', 'minLength': 1, 'maxLength': 128},
                              'source_text': _REQUEST_QUOTE, 'quantity': {'enum': ['rows', 'sum', 'mean']},
                              'metric': {'type': ['string', 'null'], 'minLength': 1, 'maxLength': 256}}}},
    capability={'capability_id':'business.continue','category':'analysis_control'})
def continue_analysis(task_id: str | None = None, obligations: list[dict] | None = None,
                      readback: dict | None = None) -> str:
    from copy import deepcopy
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.request_context import ensure_request_root
    from data_agent.agent.request_requirements import independent_continuation, qualify_continued_measurements
    loop,frame,owner=_business_owner(task_id=task_id)
    root = ensure_request_root(loop)
    continuation = independent_continuation(root, owner, proposed=obligations is not None)
    if readback is not None:
        from data_agent.agent.publication.continuation_view import qualify_prior_readback
        qualify_prior_readback(root, owner, {'readback': readback, 'obligations': obligations})
    if continuation and obligations is None:
        raise ContractError('business_obligations', '续用业务须提交属于它的原问片段、指标和范围。',
                            fault_scope='call', recoverability='correct_proposal')
    binding, proposed = (qualify_continued_measurements(loop, root, owner, obligations,proposed_calls=frame.proposed_actions)
                         if obligations is not None else (None, None))
    def mutate(current):
        _bind_business_request(loop,current,owner,continuation=continuation)
        if proposed is not None:
            current['request_obligations'] = deepcopy(proposed)
        if not continuation:
            current['source_data_identities'] = deepcopy(owner.get('source_data_identities', {}))
            if binding:
                from data_agent.agent.request_context import LOCAL_ANALYSIS_BINDING_VERSION
                current.update(local_analysis_sources=deepcopy(binding['source_data_identities']),
                    local_analysis_binding=deepcopy(binding['bindings']),local_analysis_binding_version=LOCAL_ANALYSIS_BINDING_VERSION)
        return {'status':'continued','original_request':owner['original_text'],'business_requirement_id':owner['id']}
    arguments = {'task_id': task_id}
    if obligations is not None:
        arguments['obligations'] = obligations
    if readback is not None:
        arguments['readback'] = readback
    return _commit_business_change(loop,frame,mutate,action='continue_analysis',arguments=arguments,
                                   continuation=continuation,measurement_binding=binding)


def _withdrawal(loop,frame,owner,scope):
    """Resolve only original obligations or an offered whole continuation."""
    from copy import deepcopy
    from data_agent.agent.analysis_plan_contracts import validate_business_scope
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.request_requirements import withdrawal_directive
    roots=loop.context.analysis_state.answer_requirements
    current=next(r for r in roots if r.get('request_root') and r.get('source_message_ref')==frame.request_id)
    if current.get('business_withdrawal') or withdrawal_directive(current, scope) is False:
        raise ContractError('business_withdrawal_scope', '本次原问的有效修订不允许撤回该范围。',
                            fault_scope='call', recoverability='correct_proposal')
    selected=[r for r in roots if r.get('business_requirement_id')==owner['id'] and r.get('lifecycle_status')=='active'
        and r.get('request_root') and r['id']!=current['id']]
    source_request=None
    if scope is not None:
        if isinstance(scope,dict) and set(scope)=={'source_request'}:
            source_request=frame.prior_request(loop,scope['source_request'],business_id=owner['id'])
            selected=[r for r in selected if r.get('source_message_ref')==source_request['source_message_ref']]
        else:
            wanted=validate_business_scope(scope,required=True)
            from data_agent.agent.request_requirements import load_confirmed_scope_requirements, subtract_necessary_results
            from data_agent.session.history import load_canonical_history
            effective=load_confirmed_scope_requirements(loop.context.analysis_state,load_canonical_history(loop.session_id))
            approved={r['id']:r['confirmed_necessary_scope'] for r in effective
                if r.get('confirmed_necessary_scope') and r.get('business_requirement_id')==owner['id']}
            selected = [r for r in selected if r['id'] in approved
                        and subtract_necessary_results(approved[r['id']]['results'], wanted)[1]]
            if not selected and owner.get('request_root') and not approved:
                from data_agent.agent.request_requirements import target_datasets
                names=set(wanted.get('datasets',[]))
                if names and names.issubset(target_datasets(owner)):
                    # The original business owns this requested narrowing even
                    # before a producer runs. This declares no new obligation.
                    selected=[owner]
            if not selected or (len(selected)!=1 and not all(r['id'] in approved for r in selected)):
                raise ContractError('business_scope_ambiguous','撤回子范围没有唯一对应的原业务义务，需沿原业务确认明确范围。',recoverability='correct_proposal')
    if not selected:
        raise ContractError('business_scope_missing','原业务没有该有效原请求或义务。',recoverability='correct_proposal')
    full=scope is None or source_request is not None
    fully = {r['id'] for r in selected} if full else set()
    change={'scope':deepcopy(scope),'requirement_ids':sorted(fully),
        'withdrawn_deliveries':{r['id']:[deepcopy(d) for d in r.get('necessary_deliveries',[])
            if full or d['scope']==scope] for r in selected}}
    if source_request is not None:change['source_request']=source_request
    return selected,change


@registry.register(name='withdraw_current_analysis',description='撤回当前业务；scope省略撤回整业务，source_request选择本次request_slots中的同业务原追问，或给原BusinessSpec明确子范围。不接受内部目标图。',
    declare=lambda context,args:operation_deliveries(context,args,'withdraw_current_analysis'),
    capability={'capability_id':'business.withdraw','category':'analysis_control'})
def withdraw_current_analysis(scope: dict | None = None) -> str:
    from data_agent.session.task_manager import task_manager
    loop,frame,owner=_business_owner()
    selected,change=_withdrawal(loop,frame,owner,scope)
    ids={r['id'] for r in selected};fully=set(change['requirement_ids'])
    def mutate(current):
        change.update(source_message_ref=current['source_message_ref'],operation='withdraw')
        owner.setdefault('business_changes',[]).append(change)
        for req in selected:
            if req['id'] in fully:req.update(lifecycle_status='withdrawn',retired_by={'source_message_ref':current['source_message_ref']})
        for task in task_manager.list_active_for_scope(session_id=loop.session_id,project_name=loop.context.project_name or ''):
            if ids.intersection(task.get('requirement_ids',[])):task_manager.update(task['id'],status='superseded')
        task_manager.release_idle_execution_cursor(loop.session_id,loop.context.project_name or '')
        if owner['id'] in fully:loop.context.analysis_state.active_business_requirement_id=''
        if scope is not None:_bind_business_request(loop,current,owner)
        current.update(uses_data=False,business_withdrawal=change)
        if owner['id'] in fully:current.pop('business_requirement_id',None)
        loop.context.turn_requirement_ids=list(dict.fromkeys(loop.context.turn_requirement_ids+[current['id']]+sorted(ids)))
        return {'status':'withdrawn','scope':scope,'original_request':owner['original_text'],'business_requirement_id':owner['id']}
    return _commit_business_change(loop,frame,mutate,action='withdraw_current_analysis',arguments={'scope':scope})


@registry.register(name='replace_current_analysis_source',description='当前业务改用已真实加载的来源；两个对象名不同则保留原对象；同名须先有本请求的真实重新加载和新版本。仅更新所选业务绑定，保留旧答案及其他业务原绑定。',
    declare=lambda context,args:operation_deliveries(context,args,'replace_current_analysis_source'),
    capability={'capability_id':'business.replace_source','category':'analysis_control'})
def replace_current_analysis_source(data: str, replacement: str) -> str:
    from copy import deepcopy
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.request_requirements import target_datasets
    from data_agent.session.task_manager import task_manager
    loop,frame,owner=_business_owner(data=data)
    from data_agent.session.uploads import guard_upload_object_business_replacement
    guard_upload_object_business_replacement(loop.context,data=data,replacement=replacement,
        owner=owner,request_id=frame.request_id)
    state=loop.context.analysis_state
    current_identity=deepcopy(owner.get('source_data_identities', {}).get(data)) or loop.context.workspace._publication_data_identity(data)
    replacement_identity=loop.context.workspace._publication_data_identity(replacement)
    if not current_identity or not replacement_identity:
        raise ContractError('business_source_missing','分析换源需要两个明确、已真实加载且可核的对象。',recoverability='correct_proposal')
    reload_receipt_id = None
    if data == replacement:
        from data_agent.agent.operation_contracts import INPUT_OPERATIONS
        from data_agent.agent.operation_effects import resolve_operation_effect
        if current_identity == replacement_identity:
            raise ContractError('business_source_unchanged', '同名业务换版须有与原业务绑定不同的实际新版本。', recoverability='correct_proposal')
        current_ids = {r['id'] for r in state.answer_requirements if r.get('source_message_ref')==frame.request_id}
        for receipt in state.tool_receipts:
            if (receipt['id'] not in loop.context.turn_receipt_ids or receipt['tool_name'] not in INPUT_OPERATIONS
                    or not current_ids.intersection(receipt.get('requirement_ids', []))
                    or receipt.get('data_identities', {}).get(replacement) != replacement_identity):
                continue
            effect = resolve_operation_effect(session_id=loop.session_id, receipt_id=receipt['id'])
            if effect and effect['object']['name'] == replacement and effect['object']['identity'] == replacement_identity:
                reload_receipt_id = receipt['id']
                break
        if reload_receipt_id is None:
            raise ContractError('business_source_unverified', '同名换版须先有本请求真实加载新版本的原回执；不能由对象名或当前值代签。', recoverability='correct_proposal')
    if data not in target_datasets(owner):
        raise ContractError('business_source_scope','原分析没有该来源的有效义务。',recoverability='correct_proposal')
    identities={n:loop.context.workspace._publication_data_identity(n) for n in loop.context.workspace._bound_upload_inventory()}
    replaced_versions={current_identity['version_id']};descendants=set()
    while True:
        found={n for n,i in identities.items() if n!=data and set(i.get('parent_version_ids',[]))&replaced_versions}
        if found<=descendants:break
        descendants.update(found);replaced_versions.update(identities[n]['version_id'] for n in found)
    affected = sorted(descendants.intersection(target_datasets(owner)))
    def mutate(current):
        from data_agent.agent.hypotheses import rebind_candidate_source
        hypothesis_ids=rebind_candidate_source(loop.context,owner,data,replacement)
        if affected:
            owner.setdefault('source_binding', {}).update(status='pending', stale_source_dependencies={
                'source':data,'old_identity':deepcopy(current_identity),'replacement':replacement,
                'new_identity':deepcopy(replacement_identity),'datasets':affected})
        owner.setdefault('source_data_identities',{}).pop(data,None)
        owner['source_data_identities'][replacement]=deepcopy(replacement_identity)
        owner['business_scope']['datasets']=[replacement if n==data else n for n in owner['business_scope'].get('datasets',[])]
        if (current['id']!=owner['id'] and current.get('business_requirement_id')==owner['id']
                and not current.get('business_continuation')
                and current.get('source_data_identities',{}).get(data)==current_identity):
            # A whole-business continue copied this exact pre-change source.
            # Advance only this request with the actual source transaction;
            # independent questions and historical version requests keep theirs.
            current['source_data_identities'].pop(data)
            current['source_data_identities'][replacement]=deepcopy(replacement_identity)
            current['business_scope']['datasets']=[replacement if n==data else n
                for n in current['business_scope'].get('datasets',[])]
        owner.setdefault('business_changes',[]).append({'source_message_ref':current['source_message_ref'],
            'operation':'replace_source','data':data,'replacement':replacement,'old_identity':current_identity,'new_identity':replacement_identity,
            **({'reload_receipt_id':reload_receipt_id} if reload_receipt_id else {}),
            'hypothesis_rebindings':hypothesis_ids,
            'invalidated_products':sorted({n for receipt in state.tool_receipts
                if any(r.get('request_root') and r['id'] in receipt.get('requirement_ids',[])
                       and r.get('business_requirement_id')==owner['id']
                    for r in state.answer_requirements) for n in receipt.get('data_identities',{}) if n in descendants}),
            'invalidated_requirement_ids':[owner['id']] if affected else []})
        for task in task_manager.list_active_for_scope(session_id=loop.session_id,project_name=loop.context.project_name or ''):
            if affected and owner['id'] in task.get('requirement_ids', []):
                task_manager.update(task['id'], status='superseded')
        task_manager.release_idle_execution_cursor(loop.session_id,loop.context.project_name or '')
        _bind_business_request(loop,current,owner)
        if not affected:
            from data_agent.agent.request_requirements import bind_loaded_replacement_measurement
            bind_loaded_replacement_measurement(loop, current, owner, replacement, replacement_identity,
                                                reload_receipt_id=reload_receipt_id)
        return {'status':'source_replaced','data':data,'replacement':replacement,'original_request':owner['original_text'],'business_requirement_id':owner['id']}
    return _commit_business_change(loop,frame,mutate,action='replace_current_analysis_source',arguments={'data':data,'replacement':replacement})


def hypothesis_deliveries(context, args):
    from data_agent.agent.operation_effects import operation_deliveries
    return operation_deliveries(context, args, 'propose_hypotheses')


@registry.register(name='propose_hypotheses',description='登记当前业务任务的实际竞争候选和原支持判据；登记不表示验证成立。',
    declare=hypothesis_deliveries,
    schema_overrides={'candidates':{'type':'array','minItems':1,'maxItems':16,'items':{
        'type':'object','additionalProperties':False,'required':['statement','claim_type','target_metrics'],
        'properties':{'statement':{'type':'string','minLength':1,'maxLength':4000},
            'claim_type':{'type':'string','enum':['descriptive','statistical','causal','predictive']},
            'target_metrics':{'type':'array','minItems':1,'uniqueItems':True,'items':{'type':'string','minLength':1}},
            'decision_rule':{'type':'object','additionalProperties':False,'properties':{'predicate':{'type':'string','enum':['','changed']}}}}}}},
    capability={'capability_id':'business.hypotheses','category':'analysis_control'})
def propose_hypotheses(data: str, candidates: list[dict]) -> str:
    from data_agent.agent.publication.turns import current_turn_owner
    from data_agent.agent.request_context import ensure_request_root
    from data_agent.agent.hypotheses import register_hypotheses
    loop,frame=current_turn_owner()
    frame.validate_admission(loop)
    from data_agent.agent.publication.contracts import ContractError
    current=ensure_request_root(loop)
    owner=next((r for r in loop.context.analysis_state.answer_requirements if r['id']==current.get('business_requirement_id')),None)
    identity=loop.context.workspace._publication_data_identity(data)
    if owner is None or owner.get('source_data_identities',{}).get(data)!=identity:
        raise ContractError('business_binding_required','登记候选前须沿原业务事务绑定该来源及当前版本。',recoverability='correct_proposal')
    def mutate(current):
        result=register_hypotheses(loop.context,data,candidates,owner)
        result['business_requirement_id']=owner['id']
        _bind_business_request(loop,current,owner)
        return result
    return _commit_business_change(loop,frame,mutate)


def _current_turn_receipts() -> list[dict]:
    try:
        from data_agent.agent.context import get_current_context

        context = get_current_context()
        state = getattr(context, "analysis_state", None) if context is not None else None
        receipt_ids = getattr(context, "turn_receipt_ids", None) if context is not None else None
        # Older callers may populate the execution-state receipts directly;
        # an empty context list is not evidence that this turn has no
        # receipts.  Prefer the context chain when present, then use that
        # equivalent current-turn source as a fallback.
        if not isinstance(receipt_ids, list) or not receipt_ids:
            turn_state = getattr(context, "turn_state", None) if context is not None else None
            receipt_ids = getattr(turn_state, "tool_receipt_ids", None)
        receipts = getattr(state, "tool_receipts", None)
        if not isinstance(receipt_ids, list) or not isinstance(receipts, list):
            return []
        by_id = {
            str(item.get("id")): item
            for item in receipts
            if isinstance(item, dict) and item.get("id")
        }
        return [by_id[receipt_id] for receipt_id in receipt_ids if receipt_id in by_id]
    except Exception:
        return []


def _tool_names(tool_calls) -> set[str]:
    if not isinstance(tool_calls, list):
        return set()
    names: set[str] = set()
    for call in tool_calls:
        if isinstance(call, str) and call.strip():
            names.add(call.strip())
        elif isinstance(call, dict):
            name = call.get("name")
            if not name and isinstance(call.get("function"), dict):
                name = call["function"].get("name")
            if isinstance(name, str) and name.strip():
                names.add(name.strip())
    return names


def _write_analysis_artifact(kind: str, payload: dict, *, _include_plan_locator: bool = False) -> dict:
    from data_agent.config import get_config
    from data_agent.session.history import register_artifact

    sid = _session_id()
    if not sid:
        return {"error": "无当前会话，无法保存分析产物"}

    out_dir = get_config().sessions_resolved / sid / "analysis_flow"
    out_dir.mkdir(parents=True, exist_ok=True)
    import hashlib
    from data_agent.utils.atomic_files import write_text_atomic
    content = json.dumps({k: v for k, v in payload.items() if k != "artifact_path"}, ensure_ascii=False, sort_keys=True, indent=2)
    digest = hashlib.sha256((kind + "\0" + content).encode("utf-8")).hexdigest()
    # The payload includes the evidence identity; bound the filename for
    # Windows paths instead of repeating arbitrarily long plan/step IDs.
    path = out_dir / f"af_{digest[:40]}.json"
    # Content-addressed revisions preserve prior bodies, including same-ID
    # evidence updates. Repeating exactly the same write is idempotent.
    if path.exists():
        if path.read_text(encoding="utf-8") != content:
            raise ValueError("Immutable analysis artifact content mismatch")
    else:
        write_text_atomic(path, content)

    artifact_path = f"sessions/{sid}/analysis_flow/{path.name}"
    description = payload.get("goal") or payload.get("claim") or kind
    registered = None
    if _include_plan_locator and kind == "analysis_plan":
        registered = register_artifact(sid, artifact_path, kind, description,
                                       _return_registered_entry=True)
    else:
        register_artifact(sid, artifact_path, kind, description)
    result = {"saved": artifact_path, "type": kind, "payload": payload}
    if type(registered) is dict:
        result["_plan_artifact_locator"] = registered
    return result


def _persist_analysis_record(kind: str, payload: dict) -> dict:
    """Commit an analysis record with its existing state, artifact and manifest."""
    from copy import deepcopy
    import hashlib
    from data_agent.config import get_config
    from data_agent.session.history import list_artifacts
    from data_agent.utils.atomic_files import rollback_atomic_writes

    sid = _session_id()
    if not sid:
        return {"error": "无当前会话，无法保存分析产物"}
    state = _current_state()
    before = deepcopy(vars(state)) if state is not None else None
    try:
        with rollback_atomic_writes():
            if state is not None:
                if kind == "data_requirement":
                    payload = state.add_data_requirement(payload)
                elif kind == "analysis_spec":
                    payload = state.set_analysis_spec(payload)
                elif kind == "evidence_record":
                    payload = (state.upsert_evidence_record(payload)
                               if payload.get("plan_id") and "measurements" in payload
                               else state.add_evidence_record(payload))
                else:
                    raise ValueError("Unsupported analysis record kind")
            result = _write_analysis_artifact(kind, payload)
            if state is not None:
                if kind == "evidence_record":
                    payload["artifact_path"] = result.get("saved", "")
                state_path = state.save()
                if json.loads(state_path.read_text(encoding="utf-8")) != state.to_dict():
                    raise ValueError("Analysis state readback mismatch")
            content = json.dumps({k: v for k, v in payload.items() if k != "artifact_path"},
                                 ensure_ascii=False, sort_keys=True, indent=2)
            digest = hashlib.sha256((kind + "\0" + content).encode("utf-8")).hexdigest()
            expected = f"sessions/{sid}/analysis_flow/af_{digest[:40]}.json"
            path = get_config().sessions_resolved / sid / "analysis_flow" / f"af_{digest[:40]}.json"
            if result.get("saved") != expected or result.get("type") != kind:
                raise ValueError("Analysis artifact identity mismatch")
            if path.read_text(encoding="utf-8") != content:
                raise ValueError("Analysis artifact readback mismatch")
            identity = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
            description = payload.get("goal") or payload.get("claim") or kind
            if not any(item.get("path") == expected and item.get("type") == kind
                       and item.get("sha256") == identity and item.get("description") == description
                       for item in list_artifacts(sid)):
                raise ValueError("Analysis artifact manifest mismatch")
            if state is not None:
                result["state_stage"] = state.stage
            return result
    except BaseException:
        if state is not None:
            vars(state).clear()
            vars(state).update(before)
        raise


def _record_save_outputs(context,arguments,action):
    from data_agent.agent.operation_effects import operation_deliveries
    return operation_deliveries(context,arguments,action)


def _record_input_error(message, field, *, error_type='invalid_record_arguments', **details):
    return json.dumps({'error':message,'error_type':error_type,'phase':'admission',
        'fault_scope':'call','recoverability':'correct_proposal','path':[field],**details},ensure_ascii=False)


@registry.register(
    name="record_data_requirement",
    declare=lambda context,args:_record_save_outputs(context,args,'record_data_requirement'),
    description=(
        "Save a DataRequirement JSON with goal, must_have_data, recommended_data, "
        "optional_data, missing_limitations, and minimum_viable_analysis."
    ),
)
def record_data_requirement(requirement_json: str) -> str:
    try:
        payload = json.loads(requirement_json)
    except (json.JSONDecodeError,TypeError):
        return _record_input_error('requirement_json 必须是有效 JSON','requirement_json')
    if not isinstance(payload, dict):
        return _record_input_error('requirement_json 必须是 JSON 对象','requirement_json')
    required = [
        "goal",
        "must_have_data",
        "recommended_data",
        "optional_data",
        "missing_limitations",
        "minimum_viable_analysis",
    ]
    missing = [k for k in required if k not in payload]
    if missing:
        return _record_input_error(f'DataRequirement 缺少字段: {missing}','requirement_json',missing=missing)

    result = _persist_analysis_record("data_requirement", payload)
    saved_payload = result.pop("payload", None)
    if "state_stage" in result:
        result["requirement_id"] = saved_payload.get("id")
    return json.dumps(result, ensure_ascii=False)


@registry.register(
    name="record_analysis_spec",
    declare=lambda context,args:_record_save_outputs(context,args,'record_analysis_spec'),
    description=(
        "Save an AnalysisSpec JSON with goal, question_type, metrics, "
        "dimensions, required_data, method_plan, and limitations."
    ),
)
def record_analysis_spec(spec_json: str) -> str:
    try:
        payload = json.loads(spec_json)
    except (json.JSONDecodeError,TypeError):
        return _record_input_error('spec_json 必须是有效 JSON','spec_json')
    if not isinstance(payload, dict):
        return _record_input_error('spec_json 必须是 JSON 对象','spec_json')
    required = ["goal", "question_type", "metrics", "dimensions", "required_data", "method_plan", "limitations"]
    missing = [k for k in required if k not in payload]
    if missing:
        return _record_input_error(f'AnalysisSpec 缺少字段: {missing}','spec_json',missing=missing)

    if payload.get("contract_version"):
        return _record_input_error('Executable steps are registered by actual native business calls.','spec_json',error_type='analysis_spec_display_only')
    result = _persist_analysis_record("analysis_spec", payload)
    saved_payload = result.pop("payload", None)
    if "state_stage" in result:
        result["analysis_spec_id"] = saved_payload.get("id")

    return json.dumps(result, ensure_ascii=False)


def commit_analysis_plan(payload: dict, *, dispatch_step_id: str | None = None,
                         _return_plan_locator: bool = False) -> dict:
    """Commit original domain plan, requirements and workflow in one transaction."""
    state = _current_state()
    if state is None: raise ValueError("Analysis admission requires its current session.")
    if "scope_resolutions" in payload:
        from data_agent.agent.publication.contracts import ContractError
        raise ContractError("scope_resolution", "新计划只采用原问或已生效的原范围确认。")
    if payload.get("contract_version"):
        from data_agent.agent.analysis_plan_contracts import validate_analysis_plan_contract

        dataset_contracts = None
        if state is not None:
            from data_agent.agent.publication.source_archives import hydrate_refs
            dataset_contracts = hydrate_refs(list(getattr(state, "dataset_contracts", []) or []),metadata_selection=None)
        from data_agent.session.history import load_canonical_history
        from data_agent.agent.context import get_current_context
        from data_agent.agent.request_requirements import business_input_current
        ctx=get_current_context()
        names={n for step in payload.get('method_plan',[]) for n in step.get('dataset_inputs',[])}
        # Business membership includes its original current sources even
        # when synthesis consumes only receipt metadata. Raw read scope still
        # comes exclusively from each step's dataset_inputs.
        business_inputs={r['id']:{n for n in names | set(r.get('source_data_identities', {}))
            if business_input_current(state,r,n,ctx.workspace._publication_data_identity(n))}
            for r in state.answer_requirements if r.get('request_root') and r.get('business_requirement_id')==r['id']}
        validation = validate_analysis_plan_contract(
            payload, dataset_contracts=dataset_contracts,
            answer_requirements=state.answer_requirements if state is not None else None,
            requirement_revision=state.requirement_revision if state is not None else None,
            canonical_history=load_canonical_history(state.session_id) if state is not None else None,
            business_inputs=business_inputs,
        )
        if not validation.ok:
            from data_agent.agent.publication.contracts import ContractError
            raise ContractError(validation.error_type, validation.message,
                path=validation.details.get('path',[]), fault_scope=validation.fault_scope, recoverability=validation.recoverability)
        payload = validation.plan
    else:
        raise ValueError('Formal plan must carry the original executable domain version.')

    if state is not None:
        from copy import deepcopy
        before = deepcopy((state.answer_requirements, state.requirement_revision, state.analysis_plan, state.analysis_spec, state.goal, state.stage))
        try:
            from data_agent.session.workspace import workspace
            from data_agent.agent.request_requirements import target_datasets
            planned_requirements={d["requirement_id"] for step in payload["method_plan"] for d in step["required_deliveries"]}
            for req in validation.requirements:
                if req.get("lifecycle_status") != "active" or req["id"] not in planned_requirements: continue
                expected=req.setdefault("source_data_identities",{})
                for name in target_datasets(req):
                    identity=workspace._publication_data_identity(name)
                    pending=req.get("source_binding",{})
                    if pending.get("status")=="pending" and (name in pending.get("required_load_datasets", []) or identity!=pending.get("initial_data_identities",{}).get(name)):
                        receipt_id=pending.get("verified_load_receipts",{}).get(name)
                        loaded=next((r for r in state.tool_receipts if r.get("id")==receipt_id),None)
                        if not loaded or not workspace._receipt_identity_matches(name,loaded.get("data_identities",{}).get(name,{})):
                            from data_agent.agent.publication.contracts import ContractError
                            raise ContractError("replacement_source_unverified","替换目标的新来源尚无成功加载核验。")
                    if name in expected and identity!=expected[name]:
                        from data_agent.agent.publication.contracts import ContractError
                        raise ContractError("requirement_version","Original business source version changed; replace the original requirement first.")
                    if identity: expected[name]=identity
                if req.get("source_binding",{}).get("status")=="pending":
                    if not target_datasets(req) or any(n not in expected for n in target_datasets(req)):
                        from data_agent.agent.publication.contracts import ContractError
                        raise ContractError("replacement_source_unverified","替换目标的来源尚未加载。")
                    req["source_binding"]["status"]="frozen"
            if state.answer_requirements != validation.requirements:
                state.answer_requirements = validation.requirements
                state.requirement_revision += 1
            from data_agent.session.task_manager import task_manager
            from data_agent.agent.workflow_projection import project_plan_to_workflow_tasks
            with task_manager.plan_transaction():
                payload = state.set_analysis_plan(payload)
                workflow = project_plan_to_workflow_tasks(
                    task_manager, payload, session_id=state.session_id,
                    project_name=ctx.project_name or "", source="analysis_plan",
                )
                if workflow.get("error"):raise ValueError(workflow["error"])
                if dispatch_step_id is not None:
                    task_manager.activate_registered_step(state,dispatch_step_id)
                if _return_plan_locator:
                    result = _write_analysis_artifact("analysis_plan", payload,
                                                       _include_plan_locator=True)
                else:
                    result = _write_analysis_artifact("analysis_plan", payload)
                state.save()
        except Exception as exc:
            (state.answer_requirements, state.requirement_revision, state.analysis_plan, state.analysis_spec, state.goal, state.stage) = before
            from data_agent.agent.publication.contracts import ContractError
            raise

    committed = {"plan": payload, "workflow": workflow}
    if (_return_plan_locator and type(result) is dict
            and type(result.get("_plan_artifact_locator")) is dict):
        committed["_plan_artifact_locator"] = result["_plan_artifact_locator"]
    return committed


@registry.register(
    name="record_evidence_record",
    declare=lambda context,args:_record_save_outputs(context,args,'record_evidence_record'),
    description=(
        "Save an EvidenceRecord JSON with claim, dataset, method, tool_calls, "
        "result_summary, limitations, confidence, and statistical details such as "
        "metrics, sample_size, calculation_method, significance, correlation, "
        "effect size, or confidence_interval when available. "
        "tool_calls MUST be an array, e.g. [\"curve_fitting\"], never a comma-separated string. "
        "confidence MUST be high, medium, low or speculative (not translated). "
        "Use the exact tool result and data version; parameter errors require correcting the record, not recomputing."
    ),
    schema_overrides={"record_json": {
        **EVIDENCE_INPUT_SCHEMA,
        "type": ["object", "string"],
        "description": "Evidence object, or a JSON-encoded object for compatibility. Ordinary evidence uses the base required fields. Candidate derived_measurements require complete canonical operands and the declared arithmetic. Explicit legacy plan_id/step_id select the existing executable contract. Saved annotations never grant fact or obligation authority.",
        "properties": EVIDENCE_INPUT_SCHEMA["properties"],
    }},
)
def record_evidence_record(record_json: str | dict) -> str:
    try:
        payload = json.loads(record_json) if isinstance(record_json, str) else record_json
    except (json.JSONDecodeError, TypeError):
        return _record_input_error('record_json 必须是有效 JSON','record_json')
    if not isinstance(payload, dict):
        return _record_input_error('EvidenceRecord must be a JSON object.','record_json',error_type='invalid_evidence')

    payload = dict(payload)
    for derived_key in ("statistical_detail_required_fields", "statistical_inference", "computed_statistics_sources",
                        "statistical_projection_gaps", "reported_statistical_details", "sample_size_source",
                        "time_scope_source", "auto_generated_limitations", "calibration_warnings",
                        "confidence_auto_downgraded", "original_confidence"):
        payload.pop(derived_key, None)
    payload["statistical_inference"] = False  # Updated only by actual bound statistics below.

    from data_agent.tools.evidence_input import validate_input, EVIDENCE_INPUT_SCHEMA
    if all(key in payload for key in EVIDENCE_INPUT_SCHEMA["required"]):
        input_error = validate_input(payload)
        if input_error:
            return json.dumps(input_error, ensure_ascii=False)

    state = _current_state()
    current_plan_id = ""
    if state is not None and isinstance(getattr(state, "analysis_plan", None), dict):
        current_plan_id = str(state.analysis_plan.get("id") or "")

    # Plan identity belongs to the host. Candidate arithmetic shares the
    # original operand/scope validator without requiring a retired public plan.
    is_stage3c0b_evidence = (
        "plan_id" in payload
        or "step_id" in payload
    )
    if is_stage3c0b_evidence:
        from data_agent.agent.evidence_contracts import validate_stage3c0b_evidence

        validation = validate_stage3c0b_evidence(
            payload,
            current_plan_id=current_plan_id,
        )
        if not validation.ok:
            return json.dumps({
                "error": validation.message,
                "error_type": validation.error_type,
                "phase": "admission", "fault_scope": "call", "recoverability": "correct_proposal",
                "details": validation.details,
            }, ensure_ascii=False)
        payload = validation.record
    elif payload.get("derived_measurements") is not None:
        from data_agent.agent.evidence_contracts import validate_evidence_arithmetic
        validation = validate_evidence_arithmetic(payload)
        if not validation.ok:
            return json.dumps({"error": validation.message, "error_type": validation.error_type,
                               "phase": "admission", "fault_scope": "call", "recoverability": "correct_proposal",
                               "details": validation.details}, ensure_ascii=False)
        payload = validation.record

    required = ["claim", "dataset", "method", "tool_calls", "result_summary", "limitations", "confidence"]
    missing = [k for k in required if k not in payload]
    if missing:
        return _record_input_error(f'EvidenceRecord 缺少字段: {missing}','record_json',missing=missing)

    from data_agent.tools.evidence_input import validate_input
    input_error = validate_input(payload)
    if input_error:
        return json.dumps(input_error, ensure_ascii=False)

    # This is host ownership metadata, added only after validating the original
    # proposal. It must not opt ordinary evidence into the executable contract.
    if not is_stage3c0b_evidence and current_plan_id and not payload.get("plan_id"):
        payload["plan_id"] = current_plan_id

    # Bind model-selected tool names to receipts made by this exact execution
    # turn.  The model cannot promote a tool it did not run into evidence.
    current_turn_receipts = _current_turn_receipts()
    from data_agent.agent.context import get_current_context
    context = get_current_context()
    if context is not None and getattr(context, "turn_state", None) is not None and not current_turn_receipts:
        return json.dumps({"error": "EvidenceRecord requires a successful tool receipt in this turn",
                           "error_type": "missing_tool_receipt"}, ensure_ascii=False)
    if current_turn_receipts:
        called_names = _tool_names(payload.get("tool_calls"))
        receipt_names = {
            str(receipt.get("tool_name"))
            for receipt in current_turn_receipts
            if receipt.get("tool_name")
        }
        missing_receipts = sorted(called_names - receipt_names)
        if missing_receipts:
            return json.dumps({
                "error": "EvidenceRecord references tools not executed in this turn",
                "error_type": "unbound_tool_receipt",
                "missing_tool_receipts": missing_receipts,
            }, ensure_ascii=False)
        bound_receipts = [
            receipt for receipt in current_turn_receipts
            if str(receipt.get("tool_name")) in called_names
        ]
        requested_receipts = payload.get("tool_receipt_ids")
        if requested_receipts is not None:
            if not isinstance(requested_receipts, list) or any(not isinstance(i, str) for i in requested_receipts):
                return json.dumps({"error": "tool_receipt_ids must be an array of receipt IDs", "error_type": "invalid_evidence_arguments"})
            if set(requested_receipts) - {str(r["id"]) for r in bound_receipts}:
                return json.dumps({"error": "Receipt IDs do not belong to the named tools in this turn", "error_type": "unbound_tool_receipt"})
            bound_receipts = [r for r in bound_receipts if str(r["id"]) in requested_receipts]
        if not bound_receipts:
            return json.dumps({
                "error": "EvidenceRecord requires at least one successful tool receipt in this turn",
                "error_type": "missing_tool_receipt",
            }, ensure_ascii=False)
        from data_agent.session.workspace import workspace
        if requested_receipts is None:
            current_receipts = [
                receipt for receipt in bound_receipts
                if all(workspace._receipt_identity_matches(name, identity)
                       for name, identity in receipt.get("data_identities", {}).items())
            ]
            # A source may be reloaded and the same tool run again in one turn.
            # Keep every current independent result, but do not bind an older
            # source version to a new EvidenceRecord by tool name alone.
            if (current_receipts and len(current_receipts) != len(bound_receipts)
                    and any(payload["dataset"] in receipt.get("data_identities", {})
                            for receipt in current_receipts)):
                bound_receipts = current_receipts
        for receipt in bound_receipts:
            for name, identity in receipt.get("data_identities", {}).items():
                if not workspace._receipt_identity_matches(name, identity):
                    return json.dumps({"error": "Tool result belongs to an earlier data version", "error_type": "stale_data_binding", "dataset": name})
        payload["tool_receipt_ids"] = [str(receipt["id"]) for receipt in bound_receipts]
        payload["result_bindings"] = [
            {"receipt_id": receipt["id"], "tool_call_id": receipt.get("tool_call_id", ""),
             "result_sha256": receipt.get("structured_result_sha256") or receipt.get("result_sha256", ""),
             "data_identities": receipt.get("data_identities", {})}
            for receipt in bound_receipts
        ]
        from data_agent.tools.evidence_statistics import bind_computed_statistics
        try:
            bind_computed_statistics(payload, bound_receipts)
        except (ValueError, OSError, KeyError) as exc:
            return json.dumps({"error": f"Bound result cannot be verified: {exc}", "error_type": "invalid_result_binding"}, ensure_ascii=False)

    allowed_confidence = {"high", "medium", "low", "speculative"}
    confidence = str(payload.get("confidence", "")).strip().lower()
    if confidence not in allowed_confidence:
        return json.dumps({
            "error": f"Invalid confidence level: {payload.get('confidence')}",
            "error_type": "invalid_confidence",
            "allowed": sorted(allowed_confidence),
        }, ensure_ascii=False)
    payload["confidence"] = confidence

    # Optional fields - pass through if present
    if payload.get("competing_hypotheses") is not None:
        hypotheses = payload["competing_hypotheses"]
        if not isinstance(hypotheses, list):
            return json.dumps({
                "error": "competing_hypotheses must be a list of dicts",
                "error_type": "invalid_competing_hypotheses",
            }, ensure_ascii=False)
        # Structured relation entries are validated on submission (P5):
        # hypothesis_id + relation(supports/refutes) + metric + observed
        # direction. Legacy free-form dicts stay accepted as unvalidated
        # annotations that can never change hypothesis state.
        for entry in hypotheses:
            if isinstance(entry, dict) and ("relation" in entry or "hypothesis_id" in entry):
                valid = (
                    isinstance(entry.get("hypothesis_id"), str) and entry["hypothesis_id"].strip()
                    and entry.get("relation") in {"supports", "refutes"}
                    and isinstance(entry.get("metric"), str) and entry["metric"].strip()
                    and entry.get("observed") in {"increased", "decreased", "flat"}
                )
                if not valid:
                    return json.dumps({
                        "error": (
                            "competing_hypotheses 结构化关系必须包含 hypothesis_id、"
                            "relation(supports/refutes)、metric、observed(increased/decreased/flat)"
                        ),
                        "error_type": "invalid_competing_hypotheses",
                    }, ensure_ascii=False)
        payload["competing_hypotheses"] = hypotheses

    _valid_insight_types = {"trend", "anomaly", "contribution", "driver", "evaluation"}
    if payload.get("insight_type") is not None:
        insight_type = str(payload["insight_type"]).strip().lower()
        if insight_type not in _valid_insight_types:
            return json.dumps({
                "error": f"Invalid insight_type: {payload.get('insight_type')}",
                "error_type": "invalid_insight_type",
                "allowed": sorted(_valid_insight_types),
            }, ensure_ascii=False)
        payload["insight_type"] = insight_type

    if not is_stage3c0b_evidence:
        _mark_statistical_detail_status(payload)

    result = _persist_analysis_record("evidence_record", payload)
    payload = result.pop("payload", payload)
    if state is not None:
        result["state_stage"] = state.stage
        result["evidence_id"] = payload.get("id")
    if not is_stage3c0b_evidence:
        result["statistical_detail_status"] = payload.get("statistical_detail_status")
        result["statistical_detail_gaps"] = payload.get("statistical_detail_gaps", [])
        result["statistical_projection_gaps"] = payload.get("statistical_projection_gaps", [])
    return json.dumps(result, ensure_ascii=False)


@registry.register(
    name="get_analysis_summary",
    description="Read-only query: get a structured summary of the current analysis state including evidence records, insights, and stage. Use in conversation mode to answer questions about previous analysis results. Navigation only: recorded claims and confidence are research annotations, not current verified data facts.",
)
def get_analysis_summary() -> str:
    """Return a structured summary of current analysis state for conversation mode."""
    state = _current_state()
    if state is None:
        return json.dumps({"info": "No active analysis state found"}, ensure_ascii=False)

    summary_parts: dict[str, object] = {
        "stage": state.stage,
        "goal": state.goal or "-",
        "data_state": state.data_state,
    }

    # Evidence records summary
    evidence = state.evidence_records or []
    if evidence:
        evidence_summary = []
        for rec in evidence:
            entry = {
                "claim": rec.get("claim", ""),
                "confidence": rec.get("confidence", ""),
                "method": rec.get("method", ""),
            }
            if rec.get("sample_size") is not None:
                entry["sample_size"] = rec.get("sample_size")
            evidence_summary.append(entry)
        summary_parts["evidence_records"] = evidence_summary
        summary_parts["evidence_count"] = len(evidence)
    else:
        summary_parts["evidence_count"] = 0

    # Insight records summary
    insights = state.insight_records or []
    if insights:
        summary_parts["insight_records"] = [
            {"output": ins.get("output", ""), "type": ins.get("output_type", "")}
            for ins in insights
        ]
        summary_parts["insight_count"] = len(insights)
    else:
        summary_parts["insight_count"] = 0

    # Regression history
    if state.regression_history:
        summary_parts["last_regression"] = state.regression_history[-1]

    # Plan info
    if state.analysis_plan:
        summary_parts["has_plan"] = True
        summary_parts["plan_goal"] = state.analysis_plan.get("goal", "")

    return json.dumps(summary_parts, ensure_ascii=False)
