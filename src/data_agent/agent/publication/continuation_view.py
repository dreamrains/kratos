"""Transport projections of completed answers, never completion authority.

An old answer is offered by exact identity. Its full body is loaded only after
selection; current obligations and deliberately read evidence keep their values.
Canonical history, workbench products and publication proofs are unchanged.
"""
from copy import deepcopy
import re

from .contracts import (ContractError, continuation_requirement_identity, digest, encode, fields,
                        prior_delivery_products, prior_delivery_records)
from .deliveries import chart_publication_gap


def validate_prior_measurement(root, sources, proposal):
    """Verify the exact operand of a readback on the selected business."""
    from data_agent.agent.request_requirements import _affirmative_clause_span, _literal_measurement,literal_measurement_anchor
    from data_agent.agent.request_context import _without_upload_footer

    fields(proposal, {'quantity'}, {'dataset','source_text','metric'})
    dataset=proposal.get('dataset')
    if dataset is None and len(sources)==1:dataset=next(iter(sources))
    original = _without_upload_footer(root['original_text'], root.get('request_upload_sources', {}))
    metrics = [proposal['metric']] if proposal.get('metric') is not None else []
    quote=(proposal['source_text'] if 'source_text' in proposal else
           literal_measurement_anchor(original,proposal['quantity'],metrics))
    measure = _literal_measurement(quote) if isinstance(quote, str) and quote else None
    if (dataset not in sources or not measure or not _affirmative_clause_span(original, quote)
            or measure['quantity'] != proposal['quantity'] or measure['metrics'] != metrics
            or ('restriction' in measure and 'day' not in measure)):
        raise ContractError('prior_measurement_origin', '读回须绑定所选原业务、当前原文中的精确统计量与已核范围。',
                            path=['readback'], fault_scope='call', recoverability='correct_proposal')
    return {**measure, 'dataset': dataset}


def qualify_prior_readback(root, owner, arguments):
    if (proposal := arguments.get('readback')) is None:
        return
    from data_agent.agent.request_requirements import independent_continuation

    if arguments.get('obligations') is not None or independent_continuation(root, owner):
        raise ContractError('prior_measurement_scope', '单项读回与待办计算须分别声明。',
                            fault_scope='call', recoverability='correct_proposal')
    validate_prior_measurement(root, owner['source_data_identities'], proposal)


def prior_measurement_operand(root):
    """Read only the proposal committed by the current continuation transaction."""
    selection = root.get('business_request', {}) if root else {}
    proposal = selection.get('arguments', {}).get('readback')
    if (proposal is not None and selection.get('action') == 'continue_analysis'
            and selection.get('source_message_ref') == root['source_message_ref']
            and selection.get('owner_id') == root.get('business_requirement_id')):
        return validate_prior_measurement(root, root.get('source_data_identities', {}), proposal)
    return None


_CUMULATIVE_READBACK = re.compile(r'全部|累计|都|两轮|三轮|各自|分别|一并|连同|一起列出|一起给')
# An explicit old-measurement demand: a reported statistic plus a reference to
# an already delivered result.  A plain "好的，继续。" is not such a demand.
_OLD_MEASUREMENT_REFERENCE = re.compile(r'之前|已经|已交付|已发布|重述|再给|原来|刚才|上一轮|前两轮|前几轮')
_MEASUREMENT_TERM = re.compile(r'合计|总额|总数|求和|均值|平均值|记录数|行数|差值|差额')


def bare_continuation_without_readback(root):
    """A continuation that names neither new work nor a precise prior read."""
    selection = root.get('business_request', {}) if root else {}
    if (selection.get('action') != 'continue_analysis'
            or selection.get('source_message_ref') != root['source_message_ref']):
        return False
    arguments = selection.get('arguments') or {}
    return arguments.get('readback') is None and arguments.get('obligations') is None


def prior_measurement_demand(root):
    """The current request asks to read back a previously delivered statistic."""
    from data_agent.agent.request_context import _without_upload_footer

    original = _without_upload_footer(root.get('original_text') or '', root.get('request_upload_sources', {}))
    return bool(original and _OLD_MEASUREMENT_REFERENCE.search(original) and _MEASUREMENT_TERM.search(original))


def explicit_cumulative_readback(root):
    """Only an explicit all/cumulative request may take several old members."""
    from data_agent.agent.request_context import _without_upload_footer

    original = _without_upload_footer(root.get('original_text') or '', root.get('request_upload_sources', {}))
    return bool(original and _CUMULATIVE_READBACK.search(original))


def matches_prior_measurement(claim, measure):
    target = claim.get('target', {})
    if measure.get('dataset', target.get('dataset')) != target.get('dataset'):
        return False
    if 'restriction' in measure:
        day = measure.get('day')
        parameters = target.get('business_product', {}).get('parameters', {})
        if not day or parameters.get('start_date') != day or parameters.get('end_date') != day:
            return False
    return (claim.get('value') is not None and not target.get('completion_gap')
            and target.get('statistic') == measure['quantity']
            and ([target['metric']] if target.get('metric') else []) == measure['metrics'])


def partial_delivery_refs(host, request_id, baselines, *, rule_context=None, requested_measurement=None,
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
    checked = {}

    def duty_identity(requirement):
        identity = continuation_requirement_identity(requirement)
        business = identity.get('business_context', {})
        # A replacement invalidates each dependent product below, rather than
        # discarding unchanged products from every other source in the task.
        for key in ('source_data_identities', 'source_changes', 'scope_amendments'):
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
            readback = bool(requested_measurement)
            seen = carried.setdefault(turn['id'] if readback else rid, {kind: set() for kind in product_maps})
            for row in baseline['published_products']:
                if rid not in row.get('requirement_ids', ()):
                    continue
                kind, ref = row['kind'], row['ref']
                product = product_maps[kind].get(ref)
                if requested_measurement and (kind != 'claim' or product is None
                                              or not matches_prior_measurement(product, requested_measurement)):
                    continue
                if (product is None or row.get('product_sha256') != digest(encode(product))
                        or kind in {'claim', 'artifact'} and display is not None and ref not in display
                        or kind == 'artifact' and chart_publication_gap(product)):
                    changed_products.add(ref)
                    continue
                if ref not in seen[kind]:
                    refs[kind].add(ref)
            if readback and any(refs.values()):
                aid = baseline['answer_id']
                for kind, identifiers in refs.items():
                    seen[kind].update(identifiers)
                result.setdefault(turn['id'], []).append({
                    'answer_id': aid, 'answer_ref': deepcopy(baseline['answer_ref']),
                    'reply_id': baseline['reply_id'], 'origin_requirement_id': rid,
                    'products': {kind: sorted(values) for kind, values in refs.items()},
                })
                continue
            if any(refs.values()):
                prior_claims = {c['id']: c for c in baseline.get('claims', [])}
                # Baseline texts come only from actual accepted render spans.
                # Supporting facts must still have the exact original proof;
                # publishing an old explanation never grants a result vote.
                # Historic trace formats do not record every semantic
                # dependency of a paragraph. A changed companion product
                # therefore leaves its old prose readable at the exact reply
                # but unqualified as current review evidence.
                texts = [deepcopy(t) for t in baseline.get('published_text', ())
                    if not changed_products
                    and rid in t['requirement_ids'] and all(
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
                from .accepted_answers import hypothesis_fragment_current
                prior_hypotheses = {part['part_id']: part for part in baseline.get('hypotheses', ())}
                current_hypotheses = {part['part_id']: part for part in host.get('hypotheses', ())}
                texts = [part for part in valid_texts if part['kind']!='hypothesis'
                    or hypothesis_fragment_current(part, prior_hypotheses.get(part['part_id']),
                        current_hypotheses.get(part['part_id']), prior_claims, product_maps['claim'],
                        execution_scope=baseline.get('hypothesis_execution_scopes', {}).get(part['part_id']))]
                for kind, identifiers in refs.items():
                    seen[kind].update(identifiers)
                offered = set().union(*refs.values()) | {part['part_id'] for part in texts}
                spans = checked.setdefault(rid, [])
                checks = []
                if (continuation_requirement_identity(original) == continuation_requirement_identity(requirement)
                        and baseline.get('rule_context', {}) == (rule_context or {})):
                    for check in baseline.get('published_checks', {}).get(rid, ()):
                        source = check['source']
                        span = source['start'], source['end']
                        if (set(check['support_refs']) <= offered and not any(
                                span[0] < right and left < span[1] for left, right in spans)):
                            spans.append(span)
                            checks.append(deepcopy(check))
                result.setdefault(rid, []).append({'answer_id': baseline['answer_id'],
                               **{key: deepcopy(baseline[key]) for key in ('answer_ref', 'reply_id') if key in baseline},
                               'products': {kind: sorted(values) for kind, values in refs.items()},
                               **({'text_parts': texts} if texts else {}),
                               **({'obligation_checks': checks} if checks else {})})
    if requested_measurement and len(carried.get(turn['id'], {}).get('claim', ())) != 1:
        return {}  # More than one actual measurement is a real readback ambiguity.
    return result


def exact_rewrite_scope(requirements, root):
    """Resolve a current typed presentation to its exact retained baseline.

    No business transition, pending result or new operation can borrow this
    relation. The full current question still needs its own semantic verdict.
    """
    if (not root.get('request_root') or root.get('withdrawn')
            or any(root.get(key) for key in ('business_request', 'business_continuation',
                'necessary_scope', 'pending_deliveries', 'required_business_effects',
                'required_delivery_contracts', 'required_delivery_refs', 'gap'))):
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
    if tool.name == 'describe_dataset':
        from data_agent.agent.request_requirements import request_analysis_delivery_bindings, _restricted

        # The legacy full profile is also proposed by an omitted sum_columns.
        # On a selected continuation, an explicit count in that broad proposal
        # must still reuse the exact previously published count. New sums can
        # be proposed independently with their actual columns.
        if expected['record_count'] and expected['sum_columns'] is None and not expected['source_unit_columns']:
            wanted.add(('rows', None))
        _, bindings = request_analysis_delivery_bindings(root)
        for measure in bindings.get(source, {}).get('measurements', ()):
            if _restricted(measure):
                continue
            if measure['quantity'] == 'rows' and expected['record_count']:
                wanted.add(('rows', None))
            if measure['quantity'] in {'sum', 'mean'}:
                wanted.update((measure['quantity'], column) for column in measure['metrics']
                              if column in (expected['sum_columns'] or ()))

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


def remaining_request_ranges(original, checks):
    ranges = []
    cursor = 0
    ordered = sorted((check['source'] for check in checks), key=lambda span: span['start'])
    for span in [*ordered, {'start': len(original), 'end': len(original)}]:
        end = span['start']
        if original[cursor:end].strip():
            ranges.append({'id': f'r{len(ranges)}', 'source': {'start': cursor, 'end': end},
                           'text': original[cursor:end]})
        cursor = span['end']
    return ranges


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
    for rid, requirement in requirements.items():
        checks = [check for row in prior_delivery_records(requirement)
                  for check in row.get('obligation_checks', ())]
        if (checks and not remaining_request_ranges(requirement['source_request'], checks)
                and not requirement.get('gap') and not requirement.get('pending_deliveries')):
            refs['claim'].update(requirement.get('context_claim_ids', ()))
            refs['artifact'].update(requirement.get('product_artifact_ids', ()))
            refs['effect'].update(requirement.get('product_effect_ids', ()))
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
