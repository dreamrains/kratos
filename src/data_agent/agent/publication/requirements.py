"""Canonical request identities in the existing AnalysisSessionState ledger.

Semantic operations are intent proposals; exact origin validates identity,
not their linguistic interpretation. This module does not decide completion.
"""
import data_agent.agent.request_context as _owned_request_context
import data_agent.agent.request_requirements as _owned_request_requirements
import data_agent.agent.publication.presentation_scope as _owned_presentation_scope
from copy import deepcopy

from data_agent.agent.publication.contracts import ContractError, fields
from data_agent.agent.publication.renderer import rendered_product_refs


def project_requirements(state, snapshot, bindings, *, verified_history=None):
    from data_agent.agent.context import get_current_context
    context = get_current_context()
    resolve = _owned_request_context._request_source_reader(snapshot, context.session_id if context else None, verified_history=verified_history)
    if not isinstance(bindings, dict) or set(bindings) - {r.get("id") for r in state.answer_requirements}:
        raise ContractError("requirement_binding", "绑定包含未知需求。")
    result = []
    for req in state.answer_requirements:
        if req.get("origin") != _owned_request_context.ORIGIN:
            raise ContractError("legacy_requirements", "旧需求不转换为当前运行协议。")
        binding = deepcopy(bindings.get(req["id"], {}))
        fields(binding, set(), {"claim_ids","context_claim_ids","product_claim_ids","product_artifact_ids","product_effect_ids","direct_product_refs","display_product_refs","artifact_ids","effect_ids","open_purposes","gap","gap_context","pending_deliveries","uncovered_request_spans","obligation_origins"})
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
        if req.get('request_root') and (req.get('business_request') or req.get('business_continuation')) and not req.get('source_answer_id'):
            origins=binding.get('obligation_origins',_owned_request_requirements.business_obligation_origins(req))
            if origins:projected['obligation_origins']=origins
            elif not (req.get('confirmed_necessary_scope') or req.get('necessary_deliveries')
                      or req.get('business_request',{}).get('arguments',{}).get('readback')):
                projected['unresolved_business_obligations']=True
                projected['gap']=projected['gap'] or {'status':'evidence_insufficient',
                    'reason':('business_obligations_unresolved：原问的业务交付语义未绑定。请在start/continue的obligations中'
                              '表达尚缺的kind/scope；唯一dataset及原文由宿主绑定，多解时才补准确来源／source_text。操作只引用本响应action_index，'
                              '不重填工具参数。实际执行或选择产品不能代替原问义务。')}
        if req.get('confirmed_necessary_scope'):
            projected['necessary_scope']=deepcopy(req['confirmed_necessary_scope'])
        for key in ('product_claim_ids','product_artifact_ids','product_effect_ids','direct_product_refs',
                    'gap_context','pending_deliveries','uncovered_request_spans'):
            if binding.get(key):projected[key] = binding[key]
        if 'display_product_refs' in binding:
            projected['display_product_refs'] = binding['display_product_refs']
        if is_style:
            projected['answer_style']={'style':req.get('presentation_style','plain'),
                'scope':req.get('presentation_scope','session'),
                'source_requirement_ids':[r['requirement_id'] for r in req.get('context_sources',[])]}
            if req.get('source_answer_id'): projected['answer_style']['source_answer_id']=req['source_answer_id']
    return result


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
                      request_id=None, allow_original_duties=True,metadata_selection=None):
    from data_agent.agent.publication.deliveries import matches_withdrawn_scope, project_comparison_charts, project_original_comparisons, project_deliveries, project_original_measurements
    from data_agent.agent.analysis_plan_contracts import OPEN_KINDS
    if catalogue_projection is None:
        catalogue_projection=project_deliveries(state.answer_requirements,claims,artifacts,effects=effects,
                                               product_gaps=product_gaps,state=state,metadata_selection=metadata_selection)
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
            owned = _owned_request_requirements.admitted_business_receipts(state, req, original)
            owner_receipts = [r for r, _ in owned.values()]
            receipt_owners = {rid: owners for rid, (_, owners) in owned.items()}
            unavailable = [g for g in product_gaps if g.get('code') == 'source_trust' and g.get('receipt_id') in owned]
            if unavailable:
                # Provenance of an attempted product is context, never a new
                # necessary delivery or a reason to reject an otherwise complete answer.
                binding['gap_context'] = {'code':'source_trust_unavailable',
                    'datasets':sorted({name for gap in unavailable for name in gap.get('datasets', [])})}
                from data_agent.agent.publication.contracts import source_gap_id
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
            explicit = [projection[d['id']] for d in req.get('necessary_deliveries', []) if d['kind'] not in OPEN_KINDS and d['kind'] != 'hypothesis']
            explicit.extend(projection[need] for need in req.get('necessary_delivery_refs', []) if need in projection)
            resolved = [p for p in explicit if not p['gap'] and not p['has_alternatives']]
            declared=[]
            for origin in req.get('request_obligations',()):
                item={key:deepcopy(origin[key]) for key in ('source','kind')}
                if origin['delivery']['kind'] not in OPEN_KINDS and origin['delivery']['kind'] != 'hypothesis':
                    product=projection[origin['delivery']['id']]
                    refs=([ref for key in ('claim_ids','artifact_ids','effect_ids') for ref in product[key]]
                          if not product['gap'] and not product['has_alternatives'] else [])
                    item['products']=list(dict.fromkeys(refs))
                item['proposed_delivery']=deepcopy(origin['delivery'])
                if item not in declared:declared.append(item)
            origins = declared + _owned_request_requirements.business_obligation_origins(req)
            necessary = [*req.get('necessary_deliveries', ())]
            necessary.extend(d for owner in state.answer_requirements for d in owner.get('necessary_deliveries', ())
                             if d['id'] in req.get('necessary_delivery_refs', ()))
            for delivery in necessary:
                if delivery['kind'] == 'hypothesis':
                    origins.append({'source': {'start': 0, 'end': len(req['original_text'])},
                                    'kind': 'result', 'required_delivery': deepcopy(delivery)})
            if origins: binding['obligation_origins'] = origins
            for key in ('claim_ids', 'artifact_ids', 'effect_ids'):
                binding[key] = list(dict.fromkeys(ref for p in resolved for ref in p[key]))
            from .deliveries import hypothesis_delivery_members
            hypothesis_parts = [g['semantic_part'] for g in product_gaps if g.get('semantic_part')
                and g.get('business_requirement_id') == business
                and g.get('public_context', {}).get('source_current') is True]
            expected = {**original.get('source_data_identities', {}), **req.get('source_data_identities', {})}
            for origin in origins:
                delivery = origin.get('proposed_delivery', origin.get('required_delivery'))
                if delivery and delivery['kind'] == 'hypothesis':
                    for _, refs in hypothesis_delivery_members(delivery, hypothesis_parts, claims, expected, rows=catalogue_rows):
                        binding['claim_ids'].extend(ref for ref in refs if ref not in binding['claim_ids'])
            original_duties = project_original_measurements(req, owner_receipts,
                catalogue_rows, projection, product_gaps) if (
                    req['source_message_ref'] == request_id and allow_original_duties) else None
            if (not allow_original_duties and req['source_message_ref'] == request_id
                    and binding.get('gap') is None):
                # A continuation with no structured readback reads no old
                # member.  The named gap carries the legal shape for the next
                # proposal instead of letting an old product complete it.
                binding['gap'] = {'status': 'evidence_insufficient',
                    'reason': ('未提交 readback，未读取任何旧成员。请用 quantity 及 sum/mean 所需的 metric '
                               '指定精确统计；唯一来源和原文可省略，rows 无须 metric:null。')}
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
                chart_refs = project_comparison_charts(req, artifacts, owned)
                binding['artifact_ids'].extend(ref for ref in chart_refs if ref not in binding['artifact_ids'])
            # Same-owner verified products may be selected for the body even
            # when a producer declared a larger compound output. Neither step
            # deliveries nor the original necessary denominator filters these
            # choices. Scope/source/withdrawal checks above remain authoritative;
            # the same one review judges what the retained body actually covers.
            allowed = set(binding['context_claim_ids'])
            binding['product_claim_ids'] = list(dict.fromkeys(cid
                for row in catalogue_rows
                for cid in row['claim_ids'] if cid in allowed))
            visible = allowed | set(binding['product_artifact_ids']) | set(binding['product_effect_ids'])
            from data_agent.agent.publication.presentation_scope import presentation_products
            display, direct = presentation_products(req, catalogue_rows, owner_receipts, business=original,
                                                    receipt_owners=receipt_owners, request_id=request_id)
            binding['direct_product_refs'] = list(dict.fromkeys(ref for ref in
                [*direct, *binding['claim_ids'], *(ref for p in resolved
                             for key in ('claim_ids', 'artifact_ids', 'effect_ids') for ref in p[key]),
                  *(ref for origin in declared for ref in origin.get('products',())),
                 *(original_duties['claim_ids'] if original_duties else ()),
                 *((comparison_refs + chart_refs) if req['source_message_ref'] == request_id else ())]
                if ref in visible))
            binding['display_product_refs'] = list(dict.fromkeys(ref for ref in
                [*display, *binding['direct_product_refs']] if ref in visible))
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
        if req.get('lifecycle_status') != 'active' or not aid or not _owned_presentation_scope.current_publication_requirement(req):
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


def continued_original_bindings(state, root, projected, baselines, rows, projection, gaps, canonical):
    """Rebind the latest unfinished literal duty through the same proof matcher."""
    from .contracts import continuation_requirement_identity
    from .deliveries import project_original_measurements
    transition = root.get('business_request', root.get('business_continuation', {}))
    if (transition.get('action') != 'continue_analysis'
            or transition.get('source_message_ref') != root['source_message_ref']):
        return {}
    current = {r['id']:r for r in projected}
    order = {ref['answer_id']:i for i,ref in enumerate(state.accepted_answers)}
    latest = {}
    for baseline in sorted(baselines,key=lambda b:order[b['answer_id']]):
        outcomes = {o['requirement_id']:o for o in baseline['requirement_outcomes']}
        for previous in baseline['requirements']:
            if previous['id'] in outcomes:
                latest[previous['id']] = previous,outcomes[previous['id']]
    result = {}
    for rid,(previous,outcome) in latest.items():
        pending = [need for need in previous.get('pending_deliveries', ())
                   if need['kind'] == 'measurement' and need['id'] not in projection]
        original,requirement = canonical.get(rid),current.get(rid)
        if (outcome['status'] != 'partial' or not pending or original is None or requirement is None
                or requirement['withdrawn'] or continuation_requirement_identity(previous) != continuation_requirement_identity(requirement)):
            continue
        business = original.get('business_requirement_id')
        if transition.get('owner_id') != business:
            continue
        owned = _owned_request_requirements.admitted_business_receipts(state, original, canonical.get(business, original))
        proof = project_original_measurements(original, [r for r,_ in owned.values()], rows,
            projection, gaps, receipt_ids=set(owned))
        if proof and not proof['gap'] and not proof['pending_deliveries'] and not proof['uncovered_request_spans']:
            result[rid] = {'claim_ids':list(dict.fromkeys([*requirement['claim_ids'], *proof['claim_ids']]))}
        else:
            result[rid] = {'pending_deliveries':list({need['id']:need for need in [
                *requirement.get('pending_deliveries', ()), *((proof or {}).get('pending_deliveries') or pending)]}.values())}
            if requirement['gap'] is None:
                result[rid]['gap'] = (proof or {}).get('gap') or {
                    'status':'not_computed','reason':'原问仍缺少同一必要测量的完整交付。'}
    return result


# Only a later explicit cancellation matters.  The words themselves never
# create or remove a chart duty; the structured proposal owns that decision.
