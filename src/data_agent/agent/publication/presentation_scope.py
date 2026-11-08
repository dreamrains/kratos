"""Request-owned presentation from explicit proposals and confirmed scopes.

No prose classifier selects products, grants an exemption or settles meaning.
The original request remains the denominator for the one semantic review.
"""
from copy import deepcopy

from .contracts import ContractError, digest, encode


def response_projection_schema():
    from .deliveries import business_scope_schema
    from .native import MINIMAL_PRODUCT_CONTRACTS
    kinds = {'chart'} | {kind for contract in MINIMAL_PRODUCT_CONTRACTS.values() for kind in contract['kinds']}
    return {'type': 'object', 'additionalProperties': False,
        'required': ['source_ref', 'results'], 'properties': {
            'source_ref': {'type': 'string', 'minLength': 1},
            'results': {'type': 'array', 'minItems': 1, 'maxItems': 64,
                'items': {'type': 'object', 'additionalProperties': False,
                    'required': ['kind', 'scope'], 'properties': {
                        'kind': {'enum': sorted(kinds)},
                        'scope': business_scope_schema()}}}}}


def bind_response_projection(loop, frame, root, proposal):
    """Validate a display proposal; never confirm needs or authorize execution."""
    if proposal is None:
        return
    import json
    from jsonschema import Draft7Validator
    error = next(Draft7Validator(response_projection_schema()).iter_errors(proposal), None)
    if error is not None:
        raise ContractError('response_projection_schema', '响应投影不符合本次正式合同。',
            path=['response_projection', *error.absolute_path], fault_scope='call', recoverability='correct_proposal')
    if proposal['source_ref'] != json.loads(frame.request_source_json)['message_ref']:
        raise ContractError('response_projection_origin', '响应投影须归属本次完整原问。')
    identities = root.get('source_data_identities', {})
    if any(not set(row['scope'].get('datasets', ())) <= identities.keys() for row in proposal['results']):
        raise ContractError('response_projection_source', '响应投影不能授予未绑定来源。')
    root['response_projection'] = {'proposal': deepcopy(proposal),
        'source_message_ref': frame.request_id,
        'source_request_sha256': digest(root['original_text']),
        'data_identities': deepcopy(identities)}


def row_quantity(row):
    return 'rows' if row.get('quantity') == 'count' else row.get('quantity')


def presentation_products(root, rows, receipts, *, business=None):
    """One projection for live, author, final and cold readers.

    An absent proposal keeps candidates available for explicit terminal choice,
    but cannot turn any producer output into a default or completion proof.
    """
    if not root:
        return [], []
    from .deliveries import matches
    business = business or root
    expected = business.get('source_data_identities', {})
    projection = root.get('response_projection')
    if projection and (projection['source_request_sha256'] != digest(root.get('original_text', root.get('source_request', '')))
                       or projection['data_identities'] != expected
                       or projection['source_message_ref'] != root.get('source_message_ref', root.get('source_turn'))
                       or root.get('business_request', {}).get('arguments', {}).get('response_projection') != projection['proposal']):
        projection = None  # Old-version proposal grants no current defaults.
    proposed = projection['proposal']['results'] if projection else []
    confirmed = bool(root.get('confirmed_necessary_scope') or root.get('necessary_scope'))
    obligations = root.get('necessary_deliveries', []) if confirmed else []
    current = {row['id']: row for row in receipts if not row.get('exploration_only')}
    withdrawn = [change['scope'] for change in business.get('business_changes', [])
                 if change.get('operation') == 'withdraw' and change.get('scope') and not change.get('source_request')]
    amended = root.get('recorded_scope_amendments', [])
    allowed, direct = [], []
    for row in rows:
        if row['kind'] in {'hypothesis', 'operation'}:
            continue
        owners = [current.get(rid) for rid in row['receipt_ids']]
        if not owners or any(owner is None for owner in owners):
            continue
        if any(matches({'id': '', 'kind': row['kind'], 'scope': scope}, row, expected, explicit=True)
               for scope in withdrawn):
            continue
        changed = [entry for entry in amended
                   if entry['before'].get('quantity') == row_quantity(row)
                   and set(entry['before'].get('metrics', [])) == set(row['metrics'])
                   and set(entry['before'].get('datasets', [])) == set(row['data_identities'])]
        if changed and not any(matches({'id': '', 'kind': row['kind'], 'scope': scope}, row, expected, explicit=True)
                               for entry in changed for scope in entry['effective_after']):
            continue
        exact = any(matches(item, row, expected, explicit=True) for item in obligations)
        proposed_here = any(matches({'id': '', **item}, row, expected, explicit=True) for item in proposed)
        if not (exact or not confirmed and (not proposed or proposed_here)):
            continue
        refs = row['claim_ids'] + row['artifact_ids']
        allowed.extend(refs)
        context_only = any(owner.get('tool_name') in {'preview_data', 'read_file', 'list_files'} for owner in owners)
        same_request = all(owner.get('request_requirement_id') == root['id'] for owner in owners)
        if exact or (same_request and proposed_here and not context_only and not row.get('requires_execution_binding')):
            direct.extend(refs)
    return list(dict.fromkeys(allowed)), list(dict.fromkeys(direct))


def complete_comparison_metrics(claim, claims, observations=None):
    """Read an ungrouped comparison, or prove one group covers both whole windows."""
    value = claim['value']
    basis, = claim['basis_refs']
    product = claim['target']['business_product']
    parameters = product['parameters']
    dimensions = parameters.get('comparison_dimensions')
    if parameters.get('filters'):
        return {}
    if not dimensions:
        return value if basis['result_path'] == ['metrics'] and isinstance(value, dict) else {}
    if (parameters.get('comparison_formulas') or basis['result_path'] != ['comparisons']
            or not isinstance(value, list) or len(value) != 1):
        return {}
    row = value[0]
    if set(row.get('dimension_values', {})) != set(dimensions):
        return {}
    if observations is None:
        observations = comparison_observations(claims)
    total = observations.get(basis['receipt_id'])
    if total is None or total[0] != basis['data_identities']:
        return {}
    totals = total[1]
    result = {}
    for metric in product['metrics']:
        item = row.get(metric, {})
        groups = item.get('observation', {})
        if any(type(groups.get(group, {}).get('source_rows')) is not int
               or groups[group]['source_rows'] != totals.get(window + '_rows')
               for group, window in (('a', 'period_a'), ('b', 'period_b'))):
            continue
        result[metric] = {**item, 'period_a': item.get('a'), 'period_b': item.get('b'),
                          'observation': {'period_a': groups['a'], 'period_b': groups['b']}}
    return result


def comparison_observations(claims):
    observations = {}
    for claim in claims:
        target = claim['target']
        if (target.get('tool') != 'compare_periods' or target.get('completion_gap')
                or target.get('business_product', {}).get('parameters', {}).get('comparison_output') != 'observation'
                or not isinstance(claim['value'], dict) or len(claim['basis_refs']) != 1):
            continue
        basis, = claim['basis_refs']
        if basis['result_path'] == ['observation']:
            observations[basis['receipt_id']] = (basis['data_identities'], claim['value'])
    return observations



def request_effect_refs(requirement, effects):
    """Effects already bound by the original owners, never a prose pattern."""
    # Available context is not a required operation. Optional effects need an
    # explicit terminal selection; confirmed required effects remain direct.
    scoped = set(requirement.get('effect_ids', ())) | set(requirement.get('direct_product_refs', ()))
    return [effect['id'] for effect in effects if effect['id'] in scoped and not effect.get('completion_gap')]


def mechanical_settlements(requirement, claims, selected, *, artifacts=(), effects=()):
    """Only confirmed closed definitions can settle the original request.

    Natural-language coverage is never inferred from result names or tokens.
    Exact historical semantic acceptance is inherited by the AA owner instead.
    """
    original = requirement.get('source_request', '')
    spans = ([{'id': 'r0', 'source': {'start': 0, 'end': len(original)}, 'text': original}]
             if original.strip() else [])
    if (not spans or not requirement.get('necessary_scope') or requirement.get('gap')
            or requirement.get('pending_deliveries') or requirement.get('answer_style')):
        return [], spans
    required = {ref for key in ('claim_ids', 'artifact_ids', 'effect_ids') for ref in requirement.get(key, ())}
    valid = {row['id'] for row in list(claims) + list(artifacts) + list(effects)
             if not row.get('completion_gap') and not row.get('target', {}).get('completion_gap')
             and ('value' not in row or row['value'] is not None)}
    if not required or not required <= set(selected) & valid:
        return [], spans
    return [{'source': spans[0]['source'], 'kind': 'presentation', 'outcome': 'satisfied',
             'support_refs': sorted(required), 'reason': '真实已确认完整范围的实际产品均已交付。'}], []
