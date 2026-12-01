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



def component_draft(snapshot, *, sections=(), selected=None, issues=(), execution_texts=()):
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
                        execution_texts=execution_texts))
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
        issues=issues,execution_texts=service.execution_texts))


def component_snapshot(loop, *, bindings=None, mode='analysis', confirmation_refs=(), hypotheses=(), verified_limits=None, data_identities=None, requirement_ids=None, _save=True):
    from data_agent.agent.publication.contracts import HostSnapshot
    from data_agent.agent.publication.requirements import project_requirements
    from data_agent.agent.publication.requirements import project_requirements
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.request_context import current_request_root
    from data_agent.session.history import load_canonical_history

    state=loop.context.analysis_state
    if requirement_ids is None and current_request_root(state,loop.messages):
        from data_agent.agent.publication.snapshots import snapshot_for_turn
        assert bindings is None and not confirmation_refs and not hypotheses and not verified_limits and data_identities is None
        snapshot=snapshot_for_turn(loop,_save=_save)
        return snapshot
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
    prior_selection=loop.context.turn_requirement_ids
    if requirement_ids is not None:loop.context.turn_requirement_ids=list(requirement_ids)
    try:
        claims,artifacts,gaps,_,effects=collect_products(state,loop.session_id,
            receipt_ids=receipt_ids,hypothesis_refs=state.hypothesis_sets)
        from data_agent.agent.publication.deliveries import catalogue
        rows=catalogue(claims,artifacts,effects,state=state)
        if bindings is None:
            from data_agent.agent.publication.requirements import bind_requirements
            bindings=bind_requirements(state,claims,artifacts,effects=effects,
                product_gaps=gaps,catalogue_rows=rows)
            # The fixed author names the products its authored specs describe. The
            # choice enters through the public binding input; the host registers no duty.
            for rid,chosen in authored_products(state,rows,loop).items():
                binding=bindings.setdefault(rid,{})
                for kind,key in (('claim','claim_ids'),('artifact','artifact_ids'),('effect','effect_ids')):
                    binding[key]=list(dict.fromkeys([*binding.get(key,()),*chosen[kind]]))
    finally:
        loop.context.turn_requirement_ids=prior_selection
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


def authored_products(state, rows, loop=None):
    """Products matching the specs the fixed author wrote (test-side only).

    The authored deliveries live in the fixture's own register, not in product
    state (the obligation ledger that once carried them left production with
    P1-01). Without a loop the same register is read by session id.
    """
    from data_agent.agent.delivery_contracts import OPEN_KINDS
    from data_agent.agent.publication.deliveries import matches
    from data_agent.agent.request_requirements import admitted_business_receipts
    from tests.support.plan_inputs import declared_unit_deliveries, declared_unit_deliveries_for_session
    result = {}
    session_id=getattr(state,'session_id',None)
    for req in state.answer_requirements:
        if req.get('lifecycle_status') != 'active':
            continue
        proposals=(declared_unit_deliveries(loop, req['id']) if loop is not None
                   else declared_unit_deliveries_for_session(session_id, req['id']))
        if not proposals:
            continue
        business = req.get('business_requirement_id', req['id'])
        original = next((r for r in state.answer_requirements if r['id'] == business), req)
        owned = set(admitted_business_receipts(state, req, original))  # keyed by receipt id
        expected = req.get('source_data_identities', {})
        chosen = {'claim': [], 'artifact': [], 'effect': []}
        for row in rows:
            if not set(row['receipt_ids']) <= owned:
                continue
            if any(delivery['kind'] not in OPEN_KINDS | {'hypothesis'}
                   and matches(delivery, row, expected, explicit=True) for delivery in proposals):
                for kind, key in (('claim', 'claim_ids'), ('artifact', 'artifact_ids'), ('effect', 'effect_ids')):
                    if row.get(key):
                        chosen[kind].extend(row[key])
        result[req['id']] = chosen
    return result


def _live_state(session_id):
    from data_agent.agent.context import get_current_context
    context = get_current_context()
    state = getattr(context, 'analysis_state', None) if context is not None else None
    if state is not None and getattr(state, 'session_id', None) == session_id:
        return state
    from data_agent.agent.analysis_state import load_analysis_state
    try:
        return load_analysis_state(session_id)
    except Exception:
        return None


def authored_selection(host, state=None, loop=None):
    """The fixed author's choice for one snapshot: its specs matched on the snapshot.

    The specs stay in the analysis state as inert fixture data; the host reads no
    duty from them. Matching on the snapshot's own products also serves the
    production snapshot path, where nothing can be injected.
    """
    from data_agent.agent.publication.deliveries import catalogue
    state = state if state is not None else _live_state(host['session_id'])
    if state is None:
        return {}
    rows = catalogue(host['claims'], host['artifacts'], host.get('effects', []), state=state)
    return authored_products(state, rows, loop)


def selected_product_ids(host, state=None, loop=None):
    """{kind: refs} the fixed author names for a snapshot: bound ids plus its own matches."""
    selection = authored_selection(host, state, loop)
    chosen = {'claim': set(), 'artifact': set(), 'effect': set()}
    for requirement in host['requirements']:
        for kind in chosen:
            chosen[kind].update(requirement.get(kind + '_ids', ()))
            chosen[kind].update(selection.get(requirement['id'], {}).get(kind, ()))
    return chosen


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
    # The service keeps the review context it was built from. A separate
    # ``current_disclosure`` field never existed on it; comparing the context the
    # producer actually passes is the same freshness check, with one owner.
    prior_context=current_read.review_context if current_read is not None else None
    quantities=current_read.quantity_refs if current_read is not None else None
    if (service is None or service.snapshot.digest!=snapshot.digest or service.prior_context!=prior_context
            or service.quantity_refs!=quantities):
        service=PublicationService(snapshot,auditor=lambda request:_review_once(loop,request),
            prior_context=current_read.review_context if current_read is not None else None,
            quantity_refs=quantities,
            execution_texts=execution_parameter_texts(loop.context,snapshot.as_dict()),
            product_detail_paths=current_read.product_detail_paths if current_read is not None else None,
            model_view_issue=getattr(loop,'_publication_model_view_issue',None))
    prepared=component_draft(snapshot,sections=sections,selected=selected,issues=issues,
        execution_texts=service.execution_texts)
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
