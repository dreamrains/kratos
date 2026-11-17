"""Transport projections of completed answers, never completion authority.

An old answer is offered by exact identity. Its full body is loaded only after
selection; current obligations and deliberately read evidence keep their values.
Canonical history, workbench products and publication proofs are unchanged.
"""
from copy import deepcopy

from .contracts import (ContractError, continuation_requirement_identity, digest, encode,
                        prior_delivery_products, prior_delivery_records)


def partial_delivery_refs(host, request_id, baselines, *, rule_context=None, requested_reuse=()):
    """Find previously rendered products with the exact current proof.

    Only products that actually appear in the immutable answer and still match
    the old duty are eligible to defer.
    """
    current = {r['id']: r for r in host['requirements'] if not r['withdrawn']}
    turn = next((r for r in current.values() if r.get('request_root') and r['source_turn'] == request_id), {})
    owner = turn.get('business_context', {}).get('owner_id')
    if not owner:
        return {}
    product_maps = {kind: {row['id']: row for row in host.get(key, [])} for kind, key in
                    (('claim', 'claims'), ('artifact', 'artifacts'), ('effect', 'effects'))}
    result = {}
    carried = {}
    requested = {}
    for aid, rid, *refs in requested_reuse:
        requested.setdefault((aid, rid), set()).update(refs)
    action = turn.get('business_request', {})
    broad_readback = (not requested and action.get('action') == 'continue_analysis'
                      and not action.get('arguments', {}).get('obligations')
                      and not turn.get('claim_ids'))
    readbacks = {}
    def duty_identity(requirement):
        identity = continuation_requirement_identity(requirement)
        business = identity.get('business_context', {})
        # A replacement invalidates each dependent product below, rather than
        # discarding unchanged products from every other source in the task.
        for key in ('source_data_identities', 'source_changes'):
            business.pop(key, None)
        return identity
    for baseline in reversed(baselines):
        old = {r['id']: r for r in baseline['requirements']}
        for outcome in baseline['requirement_outcomes']:
            rid = outcome['requirement_id']
            requirement = current.get(rid)
            if (rid not in old or requirement is None
                    or requirement['source_turn'] == request_id or not requirement.get('request_root')
                    or owner != requirement.get('business_context', {}).get('owner_id')
                    or duty_identity(old[rid]) != duty_identity(requirement)):
                continue
            selected = requested.get((baseline['answer_id'], rid), ())
            inherited = requirement.get('inherited_answer')
            if inherited and not (selected or broad_readback):
                continue
            refs = {kind: set() for kind in product_maps}
            seen = carried.setdefault(turn['id'] if inherited else rid, {kind: set() for kind in product_maps})
            for row in baseline['published_products']:
                kind, ref = row['kind'], row['ref']
                product = product_maps[kind].get(ref)
                if kind == 'artifact':
                    from .deliveries import chart_publication_gap
                    if product is not None and chart_publication_gap(product):continue
                if (rid in row.get('requirement_ids', []) and product is not None and ref not in seen[kind]
                        and row.get('product_sha256') == digest(encode(product))):
                    if not inherited or broad_readback or kind == 'claim' and ref in selected:
                        refs[kind].add(ref)
            if inherited and any(refs.values()):
                aid = baseline['answer_id']
                row = readbacks.setdefault(aid, {'answer_id': aid, 'answer_ref': deepcopy(baseline['answer_ref']),
                    'reply_id': baseline['reply_id'], 'products': {kind: [] for kind in product_maps}})
                for kind, identifiers in refs.items():
                    seen[kind].update(identifiers)
                    row['products'][kind].extend(sorted(identifiers))
                continue
            if any(refs.values()):
                prior_claims = {c['id']: c for c in baseline.get('claims', [])}
                # Baseline texts come only from actual accepted render spans.
                # Supporting facts must still have the exact original proof;
                # publishing an old explanation never grants a result vote.
                texts = [deepcopy(t) for t in baseline.get('published_text', ())
                    if rid in t['requirement_ids'] and all(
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
                        validate_host_bindings({'claims':list(product_maps['claim'].values()),
                            'requirements':list(current.values()),'rule_context':rule_context or {}},
                            dict(part,text=part['rendered_text']))
                        valid_texts.append(part)
                    except ContractError:
                        pass  # A changed rule invalidates only its dependent prose.
                texts = valid_texts
                for kind, identifiers in refs.items():
                    seen[kind].update(identifiers)
                result.setdefault(rid, []).append({'answer_id': baseline['answer_id'],
                               **{key: deepcopy(baseline[key]) for key in ('answer_ref', 'reply_id') if key in baseline},
                               'products': {kind: sorted(values) for kind, values in refs.items()},
                               **({'outcome': {key: outcome[key] for key in ('status', 'reason')}}
                                  if outcome['status'] in {'partial', 'answered'} else {}),
                               **({'text_parts': texts} if texts else {})})
    if readbacks:
        result[turn['id']] = list(readbacks.values())
    return result


def reject_repeated_calculation(loop, frame, tool, arguments):
    """Reuse an exact delivered product of the explicitly selected business."""
    if tool.name not in {'describe_dataset', 'compare_periods', 'curve_fitting'}:
        return
    from .turns import current_request_root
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
    receipts, grouped = set(), set()
    for receipt in state.tool_receipts:
        if receipt['tool_name'] != tool.name or receipt.get('request_requirement_id') not in members:
            continue
        try:
            earlier = parameters(receipt['arguments'])
        except (ValueError, TypeError):
            continue
        if earlier == expected:
            receipts.add(receipt['id'])
        elif (tool.name == 'compare_periods' and not expected['dimensions'] and not expected['metric_formulas']
                and earlier['dimensions'] and dict(earlier, dimensions=expected['dimensions']) == expected):
            grouped.add(receipt['id'])
    if not (receipts or grouped):
        return
    from .runtime import snapshot_for_turn
    snapshot = snapshot_for_turn(loop)
    host = snapshot.as_dict()
    current = {claim['id'] for claim in host['claims']
               if not claim.get('target', {}).get('completion_gap')
               and (any(proof['receipt_id'] in receipts for proof in claim['basis_refs'])
                    or grouped and _covers_whole_comparison(claim, host['claims'], grouped, expected['metrics']))}
    for req in host['requirements']:
        rid = req['id']
        if rid not in members:
            continue
        inherited = req.get('inherited_answer', {})
        refs = {row['ref'] for row in inherited.get('support', ())
                if row['kind'] == 'claim' and row.get('rendered_sha256')}
        origins = [(prior['answer_id'], prior['products']['claim']) for prior in prior_delivery_records(req)]
        if inherited:
            origins.append((inherited['answer_ref']['answer_id'], refs))
        for answer_id, products in origins:
            if not (matches := current.intersection(products)):
                continue
            raise ContractError('calculation_already_delivered',
                '相同来源、版本及参数的计算已交付在本次可读取的原答。请保留旧结果，只继续真正未决的义务。',
                path=['prior_delivery', answer_id, rid, *sorted(matches)],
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


def completed_requirement_ids(host, request_id, baselines):
    original_ids = {row['answer_id'] for row in baselines}
    return {r['id'] for r in host['requirements']
            if not r['withdrawn'] and r['source_turn'] != request_id
            and r.get('inherited_answer', {}).get('answer_ref', {}).get('answer_id') in original_ids}


def deferred_completed_refs(host, state, request_id, baselines, *, read_paths=()):
    """Omit completed old detail unless a current duty or actual read needs it.

    This changes no requirement/outcome. Exact old-duty identity is used only
    to avoid loading unrelated detail. Admission still validates every product.
    """
    requirements = {r['id']: r for r in host['requirements'] if not r['withdrawn']}
    completed = completed_requirement_ids(host, request_id, baselines)
    partial = {rid: prior_delivery_products(req) for rid, req in requirements.items()
               if prior_delivery_records(req)}
    refs = {kind: set() for kind in ('claim', 'artifact', 'effect')}
    for baseline in baselines:
        # A partially completed answer cannot hide its unfinished products.
        owners = {r['id'] for r in baseline['requirements'] if not r['withdrawn'] and r.get('request_root')}
        if owners and owners.issubset(completed):
            for product in baseline['published_products']:
                refs[product['kind']].add(product['ref'])
    for rid in completed:
        r = requirements[rid]
        refs['claim'].update(r.get('context_claim_ids', r['claim_ids']))
        refs['artifact'].update(r.get('artifact_ids', []) + r.get('product_artifact_ids', []))
        refs['effect'].update(r.get('effect_ids', []) + r.get('product_effect_ids', []))
    for rid, previous in partial.items():
        for kind, ids in previous.items():
            refs[kind].update(ids)
    # Unfinished old requirements and explicit current products remain fully
    # available. The new root's broad context is not itself a fresh obligation.
    for r in requirements.values():
        for kind, key in (('claim', 'claim_ids'), ('artifact', 'artifact_ids'), ('effect', 'effect_ids')):
            if r['id'] not in completed:
                previous = partial.get(r['id'], {}).get(kind, [])
                needed = [ref for ref in r.get(key, []) if ref not in previous]
                if r['id'] not in partial:
                    needed += r.get('direct_product_refs', [])
                # Context supports explanation; it is not another delivery.
                # An old readback with no own products must not reopen every
                # completed product merely because its broad context persists.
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
    read_answers = {r['answer_id'] for r in state.accepted_answers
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
    return refs
