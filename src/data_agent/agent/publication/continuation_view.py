"""Transport projections of completed answers, never completion authority.

An old answer is offered by exact identity. Its full body is loaded only after
selection; current obligations and deliberately read evidence keep their values.
Canonical history, workbench products and publication proofs are unchanged.
"""
from copy import deepcopy
import re

from .contracts import ContractError, continuation_requirement_identity, digest, encode


def bare_continuation(text):
    """Only a bare acknowledgement/continue can defer unresolved old detail."""
    return bool(re.fullmatch(r'\s*(?:(?:好(?:的)?|可以|ok(?:ay)?|yes)[，,。.!！\s]*)?'
                             r'(?:请)?(?:继续|continue)[。.!！\s]*', text, re.I))


def readback_only(host, state, request_id, completed):
    """Choose a reply-only continuation after proving the original results."""
    root = next((r for r in state.answer_requirements if r.get('source_message_ref') == request_id
                 and r.get('request_root')), None)
    if not root or not bare_continuation(root['original_text']):
        return False
    owner = root.get('business_requirement_id') or root.get('prior_business_requirement_id')
    if not owner or owner == root['id'] or state.active_business_requirement_id != owner:
        return False
    prior = [r for r in host['requirements'] if r.get('request_root') and not r['withdrawn']
             and r['source_turn'] != request_id and r.get('business_context', {}).get('owner_id') == owner]
    if not prior:
        return False
    from .presentation_scope import mechanical_settlements
    for requirement in prior:
        if requirement['id'] in completed:
            continue
        products = requirement.get('prior_delivery', {}).get('products', {})
        selected = {ref for refs in products.values() for ref in refs}
        settled, remainder = mechanical_settlements(requirement, host['claims'], selected,
                                                   artifacts=host['artifacts'], effects=host['effects'])
        if not settled or remainder:
            return False
    return True


def partial_delivery_refs(host, request_id, baselines, *, rule_context=None):
    """Find previously rendered products with the exact current proof.

    A partial disposition remains partial. Only products that actually appear
    in the immutable answer and still match the old duty are eligible to defer.
    """
    current = {r['id']: r for r in host['requirements'] if not r['withdrawn']}
    turn = next((r for r in current.values() if r.get('request_root') and r['source_turn'] == request_id), {})
    owner = turn.get('business_context', {}).get('owner_id')
    if not owner:
        return {}
    product_maps = {kind: {row['id']: row for row in host.get(key, [])} for kind, key in
                    (('claim', 'claims'), ('artifact', 'artifacts'), ('effect', 'effects'))}
    result = {}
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
            if (rid in result or outcome['status'] not in {'partial','answered'} or rid not in old or requirement is None
                    or requirement['source_turn'] == request_id or not requirement.get('request_root')
                    or requirement.get('inherited_answer')
                    or owner != requirement.get('business_context', {}).get('owner_id')
                    or duty_identity(old[rid]) != duty_identity(requirement)):
                continue
            refs = {kind: set() for kind in product_maps}
            for row in baseline['published_products']:
                kind, ref = row['kind'], row['ref']
                product = product_maps[kind].get(ref)
                if kind == 'artifact':
                    from .deliveries import chart_publication_gap
                    if product is not None and chart_publication_gap(product):continue
                if (rid in row.get('requirement_ids', []) and product is not None
                        and row.get('product_sha256') == digest(encode(product))):
                    refs[kind].add(ref)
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
                result[rid] = {'answer_id': baseline['answer_id'],
                               'products': {kind: sorted(values) for kind, values in refs.items()},
                               **({'text_parts': texts} if texts else {})}
    return result


def reject_repeated_calculation(loop, frame, tool, arguments):
    """A bare continuation does not ask to redo an exact current calculation."""
    if tool.name not in {'describe_dataset', 'compare_periods', 'curve_fitting'}:
        return
    from .turns import current_request_root
    state = loop.context.analysis_state
    root = current_request_root(state, loop.messages)
    if (root is None or not bare_continuation(root['original_text'])
            or root['source_message_ref'] != frame.request_id):
        return
    owner = root.get('business_requirement_id') or root.get('prior_business_requirement_id')
    if not owner or owner == root['id']:
        return
    from inspect import signature
    def parameters(values):
        bound = signature(tool.func).bind(**values)
        bound.apply_defaults()
        normalized = dict(bound.arguments)
        if tool.name == 'compare_periods' and normalized['metrics']:
            from data_agent.tools.eda import _comparison_metric_arguments
            normalized['metrics'], normalized['metric_formulas'] = _comparison_metric_arguments(normalized)
        return normalized

    try:
        expected = parameters(arguments)
    except (ValueError, TypeError):
        return  # The original producer owns malformed parameter diagnostics.
    receipts = set()
    for receipt in state.tool_receipts:
        if receipt['tool_name'] != tool.name or receipt.get('request_requirement_id') != owner:
            continue
        try:
            if parameters(receipt['arguments']) == expected:
                receipts.add(receipt['id'])
        except (ValueError, TypeError):
            continue
    whole_comparison = tool.name == 'compare_periods' and not expected['dimensions'] and not expected['metric_formulas']
    if not receipts and not whole_comparison:
        return
    from .runtime import answer_baselines, snapshot_for_turn
    host = snapshot_for_turn(loop).as_dict()
    baselines = answer_baselines(loop)
    owner_receipts = {r['id']: r for r in state.tool_receipts if r['tool_name'] == tool.name
                      and r.get('request_requirement_id') == owner}
    current = {}
    for claim in host['claims']:
        if claim.get('target', {}).get('completion_gap'):
            continue
        if any(proof['receipt_id'] in receipts for proof in claim['basis_refs']):
            current[claim['id']] = claim
        elif whole_comparison and _covers_whole_comparison(claim, host['claims'], owner_receipts, expected, parameters):
            current[claim['id']] = claim
    completed = completed_requirement_ids(host, frame.request_id, baselines)
    partial = {r['id']: r['prior_delivery'] for r in host['requirements'] if r.get('prior_delivery')}
    for baseline in baselines:
        for row in baseline['published_products']:
            claim = current.get(row['ref']) if row['kind'] == 'claim' else None
            if (claim is not None and owner in row.get('requirement_ids', [])
                    and row.get('product_sha256') == digest(encode(claim))
                    and (owner in completed or row['ref'] in partial.get(owner, {}).get('products', {}).get('claim', []))):
                raise ContractError('calculation_already_delivered',
                    '相同来源、版本及参数的计算已交付在本次可读取的原答。请保留旧结果，只继续真正未决的义务。',
                    fault_scope='call', recoverability='correct_proposal')


def _covers_whole_comparison(claim, claims, receipts, expected, normalize):
    from .presentation_scope import complete_comparison_metrics

    target = claim['target']
    product = target.get('business_product', {})
    scope = product.get('parameters', {})
    if (target.get('tool') != 'compare_periods' or scope.get('comparison_output') != 'comparison'
            or not scope.get('comparison_dimensions') or len(claim['basis_refs']) != 1):
        return False
    basis, = claim['basis_refs']
    receipt = receipts.get(basis['receipt_id'])
    if receipt is None:
        return False
    try:
        earlier = normalize(receipt['arguments'])
    except (ValueError, TypeError):
        return False
    if not earlier['dimensions'] or dict(earlier, dimensions=expected['dimensions']) != expected:
        return False
    metrics = complete_comparison_metrics(claim, claims)
    return bool(metrics) and all(key in metrics and not metrics[key].get('completion_gaps')
                                 for key in expected['metrics'])


def answer_summary(baseline):
    return {**{key: deepcopy(baseline[key]) for key in (
        'answer_id', 'session_id', 'turn_id', 'content_sha256',
        'source_requirement_ids', 'requirement_outcomes', 'data_identities')},
        'original_requests': list(dict.fromkeys(r.get('source_request', r['text'])
            for r in baseline['requirements'] if r.get('request_root')))}


def completed_requirement_ids(host, request_id, baselines):
    current = {r['id']: r for r in host['requirements'] if not r['withdrawn']}
    completed = set()
    for baseline in baselines:
        old = {r['id']: r for r in baseline['requirements']}
        completed.update(o['requirement_id'] for o in baseline['requirement_outcomes']
            if o['status'] == 'answered' and o['requirement_id'] in old
            and o['requirement_id'] in current
            and current[o['requirement_id']].get('inherited_answer', {}).get('answer_ref', {}).get('answer_id') == baseline['answer_id']
            and current[o['requirement_id']]['source_turn'] != request_id
            and continuation_requirement_identity(old[o['requirement_id']]) ==
                continuation_requirement_identity(current[o['requirement_id']]))
    return completed


def deferred_completed_refs(host, state, request_id, baselines, *, read_paths=()):
    """Omit completed old detail unless a current duty or actual read needs it.

    This changes no requirement/outcome. Exact old-duty identity is used only
    to avoid loading unrelated detail. Admission still validates every product.
    """
    requirements = {r['id']: r for r in host['requirements'] if not r['withdrawn']}
    completed = completed_requirement_ids(host, request_id, baselines)
    partial = {rid: req['prior_delivery'] for rid, req in requirements.items() if req.get('prior_delivery')}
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
        for kind, ids in previous['products'].items():
            refs[kind].update(ids)
    # Unfinished old requirements and explicit current products remain fully
    # available. The new root's broad context is not itself a fresh obligation.
    for r in requirements.values():
        for kind, key in (('claim', 'claim_ids'), ('artifact', 'artifact_ids'), ('effect', 'effect_ids')):
            if r['id'] not in completed:
                previous = partial.get(r['id'], {}).get('products', {}).get(kind, [])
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
