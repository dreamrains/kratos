"""Current publication component inputs; no request or protocol interpreter."""
from data_agent.agent.publication.snapshots import freeze_host_snapshot
from copy import deepcopy

from data_agent.agent.publication.contracts import ContractError, PreparedDraft, SCHEMA, encode


def model_product_slots(view):
    """Resolve exact public target indices; this grants no product selection."""
    slots=deepcopy(view.get('product_slots',{}))
    targets=view.get('catalog_context',{}).get('targets',[])
    for row in slots.values():
        if 'target_ref' in row:row['target']=deepcopy(targets[row['target_ref']])
        target=row.get('target',{})
        for metadata in (target,target.get('business_product',{})):
            if 'parameters_ref' in metadata:
                metadata['parameters']=deepcopy(view['catalog_context']['parameters'][metadata['parameters_ref']])
    return slots



def component_draft(snapshot, *, sections=(), selected=None, issues=(), rule_context=None, execution_texts=()):
    from data_agent.agent.publication.answer_references import build_reference_catalog, compile_runs
    from data_agent.agent.publication.deliveries import formal_product_owners, product_admissions
    from data_agent.agent.publication.products import _product_maps

    host=snapshot.as_dict()
    requirements={r['id']:r for r in host['requirements']}
    claims={c['id']:c for c in host['claims']}
    sections=deepcopy(list(sections))
    issues=deepcopy(list(issues))
    for section_index,section in enumerate(sections):
        kept=[]
        for part_index,part in enumerate(section['parts']):
            if part.get('kind')=='text':
                part.setdefault('claim_refs',[])
            if part.get('kind')=='text' and 'runs' in part:
                original=deepcopy(part)
                try:
                    compiled=compile_runs(part.pop('runs'),build_reference_catalog(
                        [claims[ref] for ref in part.get('claim_refs',()) if ref in claims],
                        requirements=[requirements[rid] for rid in section['requirement_ids'] if rid in requirements],
                        rule_context=rule_context or {}, execution_texts=execution_texts))
                except ContractError as exc:
                    issues.append({'code':exc.code,'reason':str(exc),'path':exc.path,
                        'part_id':f'component:{section_index}:{part_index}',
                        'requirement_ids':list(section['requirement_ids']),'submitted_part':original})
                    continue
                part.update(text=compiled['text'],host_bindings=compiled['host_bindings'])
            kept.append(part)
        section['parts']=kept
    admissions=product_admissions(host['requirements'],_product_maps(host['claims'],host['artifacts'],host['effects']))
    if selected is None:
        selected={}
        for section in sections:
            for part in section['parts']:
                if part.get('kind') in {'claim','artifact','effect'} and isinstance(part.get('ref'),str):
                    owners=selected.setdefault((part['kind'],part['ref']),[])
                    owners.extend(rid for rid in section['requirement_ids'] if rid not in owners)
    return PreparedDraft(encode({'schema':SCHEMA,'sections':sections,'issues':list(issues)}),
        snapshot.digest,snapshot=snapshot,product_admissions=admissions,
        product_owners=formal_product_owners(admissions,selected=selected))


def compose_component(service, *, sections=(), selected=None, issues=()):
    return service.publish(component_draft(service.snapshot,sections=sections,selected=selected,
        issues=issues,rule_context=service.rule_context,execution_texts=service.execution_texts))


def component_snapshot(loop, *, bindings=None, mode='analysis', confirmation_refs=(), hypotheses=(), verified_limits=None, data_identities=None, requirement_ids=None, _save=True):
    from data_agent.agent.publication.contracts import HostSnapshot
    from data_agent.agent.publication.deliveries import project_deliveries
    from data_agent.agent.publication.requirements import project_requirements
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.request_context import current_request_root
    from data_agent.session.history import load_canonical_history

    state=loop.context.analysis_state
    if requirement_ids is None and current_request_root(state,loop.messages):
        from data_agent.agent.publication.snapshots import snapshot_for_turn
        assert bindings is None and not confirmation_refs and not hypotheses and not verified_limits and data_identities is None
        return snapshot_for_turn(loop,_save=_save)
    if _save:loop._auto_save()
    history=load_canonical_history(loop.session_id)
    receipt_ids={r['id'] for r in state.tool_receipts}
    if requirement_ids is not None:
        # A component author can select exact original requirement records.
        # This projects no live request/permission and is never a terminal path.
        from copy import copy
        selected=set(requirement_ids)
        state=copy(state)
        state.answer_requirements=[r for r in state.answer_requirements if r['id'] in selected]
        assert {r['id'] for r in state.answer_requirements}==selected
        receipt_ids={r['id'] for r in state.tool_receipts if selected.intersection(r.get('requirement_ids',[]))}
    claims,artifacts,gaps,_,effects=collect_products(state,loop.session_id,
        receipt_ids=receipt_ids,hypothesis_refs=state.hypothesis_sets)
    _,projection=project_deliveries(state.answer_requirements,claims,artifacts,
        effects=effects,product_gaps=gaps,state=state)
    if bindings is None:
        bindings={}
        for record in state.answer_requirements:
            data={key:list(dict.fromkeys(ref for delivery in record.get('necessary_deliveries',())
                    for ref in projection.get(delivery['id'],{}).get(key,())))
                  for key in ('claim_ids','artifact_ids','effect_ids')}
            data={key:ids for key,ids in data.items() if ids}
            pending=[]
            for delivery in record.get('necessary_deliveries',()):
                result=projection.get(delivery['id'])
                if result and result['gap']:
                    scope=delivery['scope']
                    pending.append({'id':delivery['id'],'kind':delivery['kind'],
                        'datasets':scope.get('datasets',[]),'metrics':scope.get('metrics',[]),
                        'quantity':scope.get('quantity'),'status':result['gap']['status'],
                        'hypothesis_ids':scope.get('hypothesis_ids',[])})
            if pending:data['pending_deliveries']=pending
            projected_gaps=[projection[d['id']]['gap'] for d in record.get('necessary_deliveries',())
                            if d['id'] in projection and projection[d['id']]['gap'] is not None]
            if projected_gaps and len({gap['status'] for gap in projected_gaps})==1:
                # Transfer the actual delivery result; this fixture does not
                # invent a priority between different missing obligations.
                # Mixed statuses stay explicit in pending_deliveries; callers
                # owning a root verdict supply bindings themselves.
                data['gap']={'status':projected_gaps[0]['status'],
                             'reason':'；'.join(dict.fromkeys(gap['reason'] for gap in projected_gaps))}
            if record.get('purposes'):data['open_purposes']=list(record['purposes'])
            bindings[record['id']]=data
    requirements=project_requirements(state,history,bindings)
    for requirement in requirements:
        requirement['verified_limits']=deepcopy((verified_limits or {}).get(requirement['id'],[]))
    return freeze_host_snapshot(session_id=loop.session_id,turn_id=loop._publication_turn_id,
        history_revision=history.revision,requirement_revision=state.requirement_revision,
        mode=mode,requirements=requirements,claims=claims,artifacts=artifacts,effects=effects,
        hypotheses=hypotheses,data_identities=(loop.context.workspace._publication_source_identities()
            if data_identities is None else data_identities),
        uses_result_context=bool(claims or artifacts or effects),
        confirmation_refs=list(confirmation_refs))


def confirmed_component_snapshot(loop, *, requirement_ids=None):
    from data_agent.agent.request_context import current_request_root
    if requirement_ids is None and current_request_root(loop.context.analysis_state,loop.messages):
        return component_snapshot(loop)
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.snapshots import current_confirmation_refs
    claims=collect_products(loop.context.analysis_state,loop.session_id)[0]
    used={(c['derivation']['confirmation_id'],c['derivation']['response_id']) for c in claims
          if c.get('derivation',{}).get('operator')=='confirmed_sum_difference'}
    refs=[ref for ref in current_confirmation_refs(loop,current_request=False)
          if (ref['confirmation_id'],ref['response_id']) in used]
    return component_snapshot(loop,confirmation_refs=refs,requirement_ids=requirement_ids)


def component_candidate(loop, *, snapshot, sections=(), selected=None, issues=()):
    from data_agent.agent.publication.runtime import _review_once, _record_candidate
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.publication.facts import execution_parameter_texts
    from data_agent.session.history import load_canonical_history

    history=load_canonical_history(loop.session_id)
    service=getattr(loop,'_publication_service',None)
    read=getattr(loop,'_publication_runtime',None)
    current_read=read if read is not None and read.snapshot.digest==snapshot.digest else None
    disclosure=current_read.review_context.get('current_disclosure') if current_read is not None else None
    quantities=current_read.quantity_refs if current_read is not None else None
    if (service is None or service.snapshot.digest!=snapshot.digest or service.current_disclosure!=disclosure
            or service.quantity_refs!=quantities):
        service=PublicationService(snapshot,auditor=lambda request:_review_once(loop,request),
            rule_context=getattr(loop,'_publication_rule_context',{}),
            prior_context=current_read.review_context if current_read is not None else None,
            quantity_refs=quantities,
            execution_texts=execution_parameter_texts(loop.context,snapshot.as_dict()),
            product_detail_paths=current_read.product_detail_paths if current_read is not None else None,
            model_view_issue=getattr(loop,'_publication_model_view_issue',None))
    prepared=component_draft(snapshot,sections=sections,selected=selected,issues=issues,
        rule_context=service.rule_context,execution_texts=service.execution_texts)
    answer=service.publish(prepared)
    loop._publication_service=service
    loop._component_history=history
    return _record_candidate(loop,prepared,answer)


def persist_component_answer(loop, assistant_message, body):
    from data_agent.session.history import commit_accepted_answer,load_canonical_history

    answer=loop._accepted_answer
    assert answer['body']==body
    messages=commit_accepted_answer(loop.session_id,loop.messages,assistant_message,
        loop.context.analysis_state,answer,loop._component_history,loop._build_session_meta(),
        interrupt_event=loop._interrupt_event)
    loop.messages[:]=messages
    loop._last_jsonl_idx=len(messages)
    loop._component_history=load_canonical_history(loop.session_id)
