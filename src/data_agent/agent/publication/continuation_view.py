"""Transport projections of completed answers, never completion authority.

An old answer is offered by exact identity. Its full body is loaded only after
selection; current obligations and deliberately read evidence keep their values.
Canonical history, current products and publication proofs are unchanged.
"""
from copy import deepcopy
import re

from data_agent.session.history import committed_answer_refs

from .contracts import (ContractError, continuation_requirement_identity, digest, encode, fields,
                        prior_delivery_products, prior_delivery_records)
from .deliveries import chart_publication_gap


def qualify_prior_readback(loop, frame, root, owner, arguments):
    """Qualify an exact AcceptedAnswer and its actual published members."""
    _render_spans = {}
    proposal = arguments.get('readback')
    if proposal is None: return
    frame.validate_admission(loop)
    if root.get('source_message_ref')!=frame.request_id:
        raise ContractError('prior_readback_origin','读回不属于本次规范请求。',recoverability='correct_proposal')
    from data_agent.agent.request_context import resolve_request_source
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.renderer import accepted_render_rows
    from data_agent.agent.publication.answer_source import _baseline_product_views
    fields(proposal, {'answer_ref','product_refs'}, {'source_ref'})
    resolve_request_source(loop, proposal.get('source_ref'))
    refs = proposal['product_refs']
    if (not isinstance(refs,list) or not 1 <= len(refs) <= 256
            or any(not isinstance(ref,str) or not ref for ref in refs) or len(set(refs))!=len(refs)):
        raise ContractError('prior_readback_scope', '读回须指明准确正式成员。', recoverability='correct_proposal')
    offered = [ref for ref in committed_answer_refs(loop.session_id)
        if ref.get('answer_id') == proposal['answer_ref']]
    if len(offered)!=1:
        raise ContractError('prior_readback_origin', '原答没有唯一登记身份。', recoverability='correct_proposal')
    reference = offered[0]
    answer = read_answer(loop.session_id, reference)
    owners = answer['source_snapshot']['requirements']
    if not any(req['id']==owner['id'] or req.get('business_context',{}).get('owner_id')==owner['id'] for req in owners):
        raise ContractError('prior_readback_origin', '所选原答不属于所选准确业务。', recoverability='correct_proposal')
    visible = {trace['ref'] for trace in accepted_render_rows(answer, {'claim','artifact','effect'}, visible=True, spans=_render_spans)}
    if not set(refs) <= visible:
        raise ContractError('prior_readback_unpublished', '未正式发表的成员不能读回为事实。', recoverability='correct_proposal')
    kinds = {trace['ref']:trace['kind'] for trace in accepted_render_rows(answer, {'claim','artifact','effect'}, visible=True, spans=_render_spans)}
    try:
        current = _baseline_product_views(loop, reference, answer=answer, members={(kinds[ref],ref) for ref in refs})
    except ContractError as exc:
        if exc.code != 'stale_answer_baseline':
            raise
        raise ContractError(exc.code, str(exc), path=exc.path,
                            fault_scope='call', recoverability='correct_proposal') from exc
    members = {ref for products in current.values() for ref in products}
    if not set(refs) <= members:
        raise ContractError('prior_readback_current', '所选原答成员已失效或缺少可核原件。',
                            fault_scope='call', recoverability='correct_proposal')


def selected_prior_readback(root):
    """Read the typed selection committed by this exact request transaction."""
    selection = root.get('business_request', {}) if root else {}
    proposal = selection.get('arguments', {}).get('readback')
    if (proposal is not None and selection.get('action')=='continue_analysis'
            and selection.get('source_message_ref')==root['source_message_ref']
            and selection.get('owner_id')==root.get('business_requirement_id')):
        return deepcopy(proposal)
    return None


def readback_product_choices(loop, root, baselines, headers, canonical_products, read, *, detail_paths=None):
    """Offer only current, published members of the explicitly read-back answer.

    The single readback names its default members. Other offered answers of that
    same business offer optional products, never default results.
    """
    from .answer_source import _baseline_product_views
    selection = selected_prior_readback(root)
    values = {kind: {} for kind in ('claim', 'artifact', 'effect')}
    records, unavailable = [], []
    if not selection:
        return values, records, unavailable
    owner = root.get('business_requirement_id')
    # The explicitly read-back answer comes first; other offered answers of
    # the same business remain optional products, never default results.
    ordered = [selection['answer_ref'], *[aid for aid in baselines if aid != selection['answer_ref']]]
    seen = set()
    for aid in ordered:
        baseline, header = baselines.get(aid), headers.get(aid)
        if not baseline or not header:
            unavailable.append({'answer_id': aid, 'reason': 'canonical_answer_unavailable'})
            continue
        reference, reply = header[2]['answer_ref'], header[2]['reply_id']
        origins = {req['id'] for req in baseline['requirements']
                   if req.get('request_root') and not req['withdrawn']
                   and req.get('business_context', {}).get('owner_id') == owner}
        if not origins:
            continue  # This action continues one exact business, never another task.
        answer = read(reference)
        if answer is None:
            unavailable.append({'answer_id': aid, 'reason': 'canonical_answer_unavailable'})
            continue
        members = [row for row in baseline['published_products']
                   if row.get('product_sha256') and origins.intersection(row.get('requirement_ids', ()))]
        by_origin = {}
        for row in members:
            kind, ref = row['kind'], row['ref']
            try:
                current = _baseline_product_views(loop, reference, answer=answer,
                    canonical_products=canonical_products, members={(kind, ref)},detail_paths=detail_paths)[kind][ref]
                if kind == 'artifact' and chart_publication_gap(current):
                    raise ContractError('prior_readback_current', 'The original chart is not a current formal product.')
            except (ValueError, OSError, KeyError, TypeError) as exc:
                unavailable.append({'answer_id': aid, 'kind': kind, 'ref': ref,
                                    'reason': getattr(exc, 'code', 'original_member_unavailable')})
                continue
            if ref in values[kind] and values[kind][ref] != current:
                raise ContractError('prior_readback_conflict', '同一正式成员具有冲突的原答视图。')
            if (kind, ref) in seen:
                continue
            values[kind][ref] = current
            seen.add((kind, ref))
            origin = next(rid for rid in row['requirement_ids'] if rid in origins)
            by_origin.setdefault(origin, {key: [] for key in values})[kind].append(ref)
        for origin, products in by_origin.items():
            records.append({'answer_id': aid, 'answer_ref': deepcopy(reference), 'reply_id': reply,
                            'origin_requirement_id': origin, 'products': products})
    return values, records, unavailable


def partial_delivery_refs(host, request_id, baselines, *,
                          rewrite_origins=None):
    """Find previously rendered products with the exact current proof.

    Only products that actually appear in the immutable answer and still match
    the old duty are eligible to defer.
    """
    current = {r['id']: r for r in host['requirements'] if not r['withdrawn']}
    turn = next((r for r in current.values() if r.get('request_root') and r['source_turn'] == request_id), {})
    owner = turn.get('business_context', {}).get('owner_id')
    if not (owner or rewrite_origins):
        return {}
    product_maps = {kind: {row['id']: row for row in host.get(key, [])} for kind, key in
                    (('claim', 'claims'), ('artifact', 'artifacts'), ('effect', 'effects'))}
    result = {}
    carried = {}

    def duty_identity(requirement):
        identity = continuation_requirement_identity(requirement)
        business = identity.get('business_context', {})
        # A replacement invalidates each dependent product below, rather than
        # discarding unchanged products from every other source in the task.
        for key in ('source_data_identities', 'source_changes'):
            business.pop(key, None)
        return identity
    for baseline in reversed(baselines):
        for original in baseline['requirements']:
            rid = original['id']
            requirement = current.get(rid)
            if (requirement is None or requirement['source_turn'] == request_id
                    or not requirement.get('request_root') or duty_identity(original) != duty_identity(requirement)):
                continue
            if rewrite_origins:
                if baseline['answer_id'] not in rewrite_origins.get(rid, ()):
                    continue
            elif owner != requirement.get('business_context', {}).get('owner_id'):
                continue
            display = requirement.get('display_product_refs')
            refs = {kind: set() for kind in product_maps}
            changed_products = set()
            seen = carried.setdefault(rid, {kind: set() for kind in product_maps})
            for row in baseline['published_products']:
                if rid not in row.get('requirement_ids', ()):
                    continue
                kind, ref = row['kind'], row['ref']
                product = product_maps[kind].get(ref)
                if (product is None or row.get('product_sha256') != digest(encode(product))
                        or kind in {'claim', 'artifact'} and display is not None and ref not in display
                        or kind == 'artifact' and chart_publication_gap(product)):
                    changed_products.add(ref)
                    continue
                if ref not in seen[kind]:
                    refs[kind].add(ref)
            has_products = any(refs.values())
            # A reviewed hypothesis may have been the entire published answer. Its
            # supporting measurements were evidence and need not have been printed.
            own_texts = [t for t in baseline.get('published_text', ()) if rid in t['requirement_ids']]
            hypothesis_only = (own_texts and all(t['kind'] == 'hypothesis' for t in own_texts)
                               and not any(rid in p.get('requirement_ids', ()) for p in baseline['published_products']))
            if has_products or hypothesis_only:
                prior_claims = {c['id']: c for c in baseline.get('claims', [])}
                # Baseline texts come only from actual accepted render spans.
                # Supporting facts must still have the exact original proof;
                # publishing an old explanation never grants a result vote.
                # Historic trace formats do not record every semantic
                # dependency of a paragraph. A changed companion product
                # therefore leaves its old prose readable at the exact reply
                # but unqualified as current review evidence.
                texts = [deepcopy(t) for t in own_texts
                    if not changed_products and all(
                        ref in product_maps['claim'] and prior_claims.get(ref) == product_maps['claim'][ref]
                        for ref in t.get('claim_refs', ()))]
                # Contextual claim_refs prove the quoted facts, not the
                # paragraph's complete semantic dependencies (charts, effects,
                # missing work or completion). Retain exact old text as a
                # candidate for the existing current review, never as a vote.
                from .answer_references import validate_host_bindings
                valid_texts = []
                for part in texts:
                    try:
                        execution_texts = []
                        for binding in part.get('host_bindings', ()):
                            if binding['kind'] != 'execution_text':
                                continue
                            proof = binding['proof']
                            origin = proof['origin']
                            product = product_maps[origin['product_kind']].get(origin['product_ref'])
                            if product is None or digest(encode(product)) != origin['product_sha256']:
                                raise ContractError('execution_text_current', '执行文本的原产品已变化。')
                            execution_texts.append({key:deepcopy(proof[key]) for key in ('text','origin')})
                        validate_host_bindings({'claims':list(product_maps['claim'].values()),
                            'requirements':list(current.values()),
                            'execution_texts':execution_texts},
                            part)
                        valid_texts.append(part)
                    except ContractError:
                        pass  # A changed rule invalidates only its dependent prose.
                from .accepted_answers import hypothesis_fragment_current
                prior_hypotheses = {part['part_id']: part for part in baseline.get('hypotheses', ())}
                current_hypotheses = {part['part_id']: part for part in host.get('hypotheses', ())}
                texts = [part for part in valid_texts if part['kind']!='hypothesis'
                    or hypothesis_fragment_current(part, prior_hypotheses.get(part['part_id']),
                        current_hypotheses.get(part['part_id']), prior_claims, product_maps['claim'],
                        execution_scope=baseline.get('hypothesis_execution_scopes', {}).get(part['part_id']))]
                if not has_products:
                    carried_parts = {p['part_id'] for record in result.get(rid, ()) for p in record.get('text_parts', ())}
                    texts = [t for t in texts if t['part_id'] not in carried_parts]
                    if not texts:
                        continue
                for kind, identifiers in refs.items():
                    seen[kind].update(identifiers)
                result.setdefault(rid, []).append({'answer_id': baseline['answer_id'],
                               **{key: deepcopy(baseline[key]) for key in ('answer_ref', 'reply_id') if key in baseline},
                               'products': {kind: sorted(values) for kind, values in refs.items()},
                               **({'text_parts': texts} if texts else {})})
    return result


def exact_rewrite_scope(requirements, root):
    """Resolve a current typed presentation to its exact retained baseline.

    No business transition, pending result or new operation can borrow this
    relation. The full current question still needs its own semantic verdict.
    """
    if (not root.get('request_root') or root.get('withdrawn')
            or any(root.get(key) for key in ('business_request', 'business_continuation',
                'required_business_effects', 'gap'))):
        return None
    current={r['id']:r for r in requirements if not r['withdrawn']}
    matches=[]
    for style in current.values():
        baseline=style.get('answer_baseline')
        shape=style.get('answer_style')
        if (not baseline or not shape or style['source_turn']!=root['source_turn']
                or style.get('gap') or shape['source_answer_id']!=baseline['answer_id']
                or baseline['answer_ref']['answer_id']!=baseline['answer_id']):
            continue
        sources=shape['source_requirement_ids']
        outcomes={o['requirement_id']:o for o in baseline['requirement_outcomes']
            if o['requirement_id'] in sources and o['requirement_id'] in current
            and current[o['requirement_id']]['source_turn']==o['source_turn']
            and o['source_turn']!=root['source_turn']}
        if set(outcomes)!=set(sources):continue
        products={kind:set() for kind in ('claim','artifact','effect')}
        for rid in sources:
            for prior in current[rid].get('prior_deliveries', ()):
                if prior['answer_ref']==baseline['answer_ref']:
                    for kind in products:products[kind].update(prior['products'].get(kind,()))
        if (not set(root['claim_ids'])<=products['claim']
                or not set(root['artifact_ids'])<=products['artifact']
                or not set(root.get('effect_ids',()))<=products['effect']):
            continue
        matches.append((style,baseline,outcomes,products))
    return matches[0] if len(matches)==1 else None


def repeated_calculation_scope(loop, frame, tool, arguments):
    """Reuse an exact delivered product of the explicitly selected business."""
    if tool.name not in {'describe_dataset', 'compare_periods', 'curve_fitting'}:
        return
    from data_agent.agent.request_context import current_request_root
    state = loop.context.analysis_state
    root = current_request_root(state, loop.messages)
    if (root is None or root.get('business_request', {}).get('action') != 'continue_analysis'
            or root['source_message_ref'] != frame.request_id):
        return
    owner = root.get('business_requirement_id')
    if not owner or owner == root['id']:
        return
    # Reuse is a publication operation on the selected business's current
    # source. It cannot turn a denied execution into access to another source.
    source = arguments.get('name')
    identity = root.get('source_data_identities', {}).get(source)
    if not identity or not loop.context.workspace._receipt_identity_matches(source, identity):
        return
    members = {r['id'] for r in state.answer_requirements if r.get('request_root')
               and r.get('lifecycle_status') == 'active' and r['id'] != root['id']
               and r.get('business_requirement_id') == owner}
    def parameters(values):
        normalized = tool.effective_arguments(values)
        if tool.name == 'compare_periods' and normalized['metrics']:
            from data_agent.tools.eda import _comparison_metric_arguments
            normalized['metrics'], normalized['metric_formulas'] = _comparison_metric_arguments(normalized)
        return normalized

    try:
        expected = parameters(arguments)
    except (ValueError, TypeError):
        return  # The original producer owns malformed parameter diagnostics.
    wanted = set()

    receipts, grouped = set(), set()
    for receipt in state.tool_receipts:
        if receipt['tool_name'] != tool.name or receipt.get('request_requirement_id') not in members:
            continue
        try:
            earlier = parameters(receipt['method_parameters'])
        except (ValueError, TypeError):
            continue
        if earlier == expected or (wanted and earlier['name'] == expected['name']
                and earlier['source_unit_columns'] == expected['source_unit_columns']
                and receipt.get('data_identities') == {source: identity}):
            receipts.add(receipt['id'])
        elif (tool.name == 'compare_periods' and not expected['dimensions'] and not expected['metric_formulas']
                and earlier['dimensions'] and dict(earlier, dimensions=expected['dimensions']) == expected):
            grouped.add(receipt['id'])
    if not (receipts or grouped):
        return
    return {'receipts': receipts, 'grouped': grouped, 'wanted': wanted,
            'expected': expected, 'members': members}


def reject_repeated_calculation(scope, host):
    """Settle against the caller's one current snapshot, without assembling it."""
    receipts, grouped, wanted = scope['receipts'], scope['grouped'], scope['wanted']
    expected, members = scope['expected'], scope['members']
    current = {claim['id'] for claim in host['claims']
               if not claim.get('target', {}).get('completion_gap')
               and (any(proof['receipt_id'] in receipts for proof in claim['basis_refs'])
                    or grouped and _covers_whole_comparison(claim, host['claims'], grouped, expected['metrics']))}
    if wanted:
        quantities = {claim['id']: (claim['target'].get('statistic'), claim['target'].get('metric'))
                      for claim in host['claims'] if claim['id'] in current}
        current.intersection_update(ref for ref, quantity in quantities.items() if quantity in wanted)
    for req in host['requirements']:
        rid = req['id']
        origins = [(prior.get('origin_requirement_id', rid), prior['answer_id'], prior['products']['claim'])
                   for prior in prior_delivery_records(req)]
        for origin_id, answer_id, products in origins:
            if origin_id not in members:
                continue
            if not (matches := current.intersection(products)):
                continue
            if wanted and {quantities[ref] for ref in matches} != wanted:
                continue
            raise ContractError('calculation_already_delivered',
                '相同来源、版本及统计量的结果已交付在本次可读取的原答。请保留旧结果，明确提议尚未交付的计算及范围。',
                path=['prior_delivery', answer_id, origin_id, *sorted(matches)],
                fault_scope='call', recoverability='correct_proposal')


def _covers_whole_comparison(claim, claims, receipts, wanted_metrics):
    from .presentation_scope import complete_comparison_metrics

    target = claim['target']
    product = target.get('business_product', {})
    scope = product.get('parameters', {})
    if (target.get('tool') != 'compare_periods' or scope.get('comparison_output') != 'comparison'
            or not scope.get('comparison_dimensions') or len(claim['basis_refs']) != 1
            or claim['basis_refs'][0]['receipt_id'] not in receipts):
        return False
    metrics = complete_comparison_metrics(claim, claims)
    return bool(metrics) and all(key in metrics and not metrics[key].get('completion_gaps')
                                 for key in wanted_metrics)


def answer_summary(baseline):
    return {**{key: deepcopy(baseline[key]) for key in (
        'answer_id', 'session_id', 'turn_id', 'content_sha256',
        'source_requirement_ids', 'requirement_outcomes', 'data_identities')},
        'original_requests': list(dict.fromkeys(r.get('source_request', r['text'])
            for r in baseline['requirements'] if r.get('request_root')))}


def deferred_completed_refs(host, state, request_id, baselines, *, read_paths=()):
    """Omit completed old detail unless a current duty or actual read needs it.

    This changes no requirement/outcome. Exact old-duty identity is used only
    to avoid loading unrelated detail. Admission still validates every product.
    """
    requirements = {r['id']: r for r in host['requirements'] if not r['withdrawn']}
    partial = {rid: prior_delivery_products(req) for rid, req in requirements.items()
               if prior_delivery_records(req)}
    refs = {kind: set() for kind in ('claim', 'artifact', 'effect')}
    for previous in partial.values():
        for kind, ids in previous.items():
            refs[kind].update(ids)
    # Other values computed by a previously delivered receipt are old detail
    # too. Their presence in the private result is not a current model read.
    delivered_receipts = {basis["receipt_id"] for claim in host["claims"] if claim["id"] in refs["claim"]
                          for basis in claim["basis_refs"]}
    refs["claim"].update(claim["id"] for claim in host["claims"] if claim["basis_refs"]
                         and all(b["receipt_id"] in delivered_receipts for b in claim["basis_refs"]))
    completed = {(b["answer_id"], row["requirement_id"]) for b in baselines
                 for row in b["requirement_outcomes"] if row["status"] == "answered"}
    old_requests = {rid for rid, req in requirements.items() if req["source_turn"] != request_id
                    and any((p["answer_id"], rid) in completed for p in prior_delivery_records(req))}
    old_receipts = {r["id"] for r in state.tool_receipts if r.get("request_requirement_id") in old_requests}
    refs["effect"].update(e["id"] for e in host["effects"] if e["receipt_id"] in old_receipts)
    for rid, requirement in requirements.items():
        for kind, key in (('claim', 'claim_ids'), ('artifact', 'artifact_ids'), ('effect', 'effect_ids')):
            needed = set(requirement.get(key, ())) - set(partial.get(rid, {}).get(kind, ()))
            refs[kind].difference_update(needed)
    roots = {r['id'] for r in state.answer_requirements if r.get('source_message_ref') == request_id}
    current = [r for r in state.tool_receipts if r.get('request_requirement_id') in roots]
    receipt_ids = {r['id'] for r in current}
    # Only the normal request owner can supply actual outgoing/closed-page
    # coverage. Physical tool execution alone never opens old products.
    read_paths = set(read_paths)
    read_receipts = {r['id'] for r in state.tool_receipts if
        (r.get('detail_ref', {}).get('path'), str(r.get('detail_ref', {}).get('sha256', '')).removeprefix('sha256:'))
        in read_paths}
    read_answers = {r['answer_id'] for r in committed_answer_refs(state.session_id)
                    if (r['path'], r['sha256'].removeprefix('sha256:')) in read_paths}
    for baseline in baselines:
        if baseline['answer_id'] in read_answers:
            for product in baseline['published_products']:
                refs[product['kind']].discard(product['ref'])
    for claim in host['claims']:
        if any(p['receipt_id'] in receipt_ids | read_receipts for p in claim['basis_refs']):
            refs['claim'].discard(claim['id'])
    for key, kind in (('artifacts', 'artifact'), ('effects', 'effect')):
        for product in host.get(key, []):
            if product.get('receipt_id', product.get('target', {}).get('receipt_id')) in receipt_ids | read_receipts:
                refs[kind].discard(product['id'])
    for requirement in requirements.values():
        selection = requirement.get('business_request', {})
        if (selection.get('action') == 'continue_analysis' and selection.get('arguments', {}).get('readback')
                and selection.get('source_message_ref') == requirement['source_turn']):
            for kind in refs:
                refs[kind].difference_update(requirement.get(kind + '_ids', ()))
                refs[kind].difference_update(requirement.get('product_' + kind + '_ids', ()))
    return refs
