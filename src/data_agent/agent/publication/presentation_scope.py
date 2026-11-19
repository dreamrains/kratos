"""Receipt-owned candidates and defaults from genuinely confirmed scopes.

No prose classifier selects products, grants an exemption or settles meaning.
The original request remains the denominator for the one semantic review.
"""
import re
from copy import deepcopy

_SOLE_DIFFERENCE = re.compile(r'(?:只|仅|只需|只要|仅需)\s*(?:报告|给出|要|需)?\s*(?:差值|差额)')


def _sole_difference_scope(root, receipts):
    """The request asks only for the difference and one compare receipt proves it."""
    from .requirements import _without_upload_footer, analysis_obligation_sources

    original = _without_upload_footer(root.get('original_text') or '', root.get('request_upload_sources', {}))
    if not original or not _SOLE_DIFFERENCE.search(original):
        return None
    sources = analysis_obligation_sources(root)
    if len(sources) != 1:
        return None
    name, identity = next(iter(sources.items()))
    matched = [row for row in receipts
               if row.get('tool_name') == 'compare_periods' and not row.get('exploration_only')
               and row.get('data_identities') == {name: identity}]
    if len(matched) != 1:
        return None
    arguments = matched[0].get('arguments') or {}
    return {'datasets': [name], 'metrics': list(arguments.get('metrics') or ()),
            'quantity': 'difference',
            'parameters': {key: arguments[key] for key in ('period_a', 'period_b') if key in arguments}}



def historical_response_projection_schema():
    """Validate stored historical bytes only; no live tool accepts this input."""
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


def row_quantity(row):
    return 'rows' if row.get('quantity') == 'count' else row.get('quantity')


def presentation_products(root, rows, receipts, *, business=None, receipt_owners=None, request_id=None):
    """One projection for live, author, final and cold readers.

    Unconfirmed descriptions, including saved historical response_projection,
    cannot filter receipt identities or select defaults. Only confirmed closed
    scope can supply defaults; the main author selects other actual products.
    """
    if not root:
        return [], []
    from .deliveries import delivery_candidates, matches, matches_withdrawn_scope
    from .requirements import analysis_obligation_sources, confirmed_delivery, request_measurement_scope
    business = business or root
    expected = business.get('source_data_identities', {})
    confirmed = root.get('confirmed_necessary_scope') or root.get('necessary_scope')
    obligations = [item for result in (confirmed or {}).get('results', [])
                   if (item := confirmed_delivery(result)) is not None]
    bound_scopes = []
    if not confirmed and (request_id is None or root.get('source_message_ref') == request_id):
        # The original request's bound measurements are the host's required
        # results.  The matching receipt row is included without a model
        # selection; unbound optional products stay author-selected.
        for name in analysis_obligation_sources(root):
            binding = root.get('local_analysis_binding', {}).get(name) or {}
            for measure in binding.get('measurements', ()):
                if measure.get('quantity'):
                    bound_scopes.append(request_measurement_scope(name, measure))
        if not bound_scopes and (scope := _sole_difference_scope(root, receipts)):
            # "只报告差值": the sole verified comparison receipt proves the
            # requested difference even before the author selects a product.
            bound_scopes.append(scope)
    current = {row['id']: row for row in receipts if not row.get('exploration_only')}
    if root.get('business_request', {}).get('action') == 'replace_current_analysis_source':
        # A restored version can reproduce an identical result. Prefer the
        # verified receipt of this replacement before deduplicating equal facts.
        rows = sorted(rows, key=lambda row: not all(
            current.get(rid, {}).get('request_requirement_id') == root['id']
            for rid in row['receipt_ids']))
    amended = root.get('recorded_scope_amendments', [])
    visible, matching = [], {item['id']: [] for item in obligations}
    for row in rows:
        if row['kind'] in {'hypothesis', 'operation'}:
            continue
        owners = [current.get(rid) for rid in row['receipt_ids']]
        if not owners or any(owner is None for owner in owners):
            continue
        scoped = [business] if receipt_owners is None else {
            owner['id']: owner for owner in receipt_owners[row['receipt_ids'][0]]
            if all(any(other['id'] == owner['id'] for other in receipt_owners[rid])
                   for rid in row['receipt_ids'][1:])}.values()
        if not any(not matches_withdrawn_scope(owner, row) for owner in scoped):
            continue
        changed = [entry for entry in amended
                   if entry['before'].get('quantity') == row_quantity(row)
                   and set(entry['before'].get('metrics', [])) == set(row['metrics'])
                   and set(entry['before'].get('datasets', [])) == set(row['data_identities'])]
        if changed and not any(matches({'id': '', 'kind': row['kind'], 'scope': scope}, row, expected, explicit=True)
                               for entry in changed for scope in entry['effective_after']):
            continue
        exact = [item for item in obligations if matches(item, row, expected, explicit=True)]
        if (confirmed and not exact and not _companion_comparison(row, obligations, owners, expected)
                and not _derived_companion(row, obligations, expected)):
            continue
        visible.append(row)
        if not row.get('completion_gap'):
            for item in exact:
                matching[item['id']].append(row)
    direct = []
    for candidates in matching.values():
        groups = delivery_candidates(candidates, current)
        if len(groups) == 1:
            direct.extend(ref for row in groups[0] for ref in row['claim_ids'] + row['artifact_ids'])
    if bound_scopes:
        # A bound request measurement names one verified result independently
        # of the synthetic obligation id; the row identity still decides.
        for refs in (_measure_refs(scope, visible, expected) for scope in bound_scopes):
            direct.extend(refs)
    allowed = [ref for group in delivery_candidates(visible, current)
               for row in group for ref in row['claim_ids'] + row['artifact_ids']]
    return list(dict.fromkeys(allowed)), list(dict.fromkeys(direct))


def _derived_companion(row, obligations, expected):
    """Keep verified descendants of confirmed whole inputs author-selectable.

    Admission has already checked the same-business receipt chain and native
    product bytes. This supplies no default, new obligation or execution right.
    A restricted input still requires its exact scope proof above.
    """
    scopes = [item['scope'] for item in obligations]
    if not scopes or any(scope.get('parameters') for scope in scopes):
        return False
    names = {name for scope in scopes for name in scope.get('datasets', ())}
    inputs = [expected.get(name) for name in names]
    if not inputs or any(not identity for identity in inputs):
        return False
    versions = {identity['version_id'] for identity in inputs}
    from .contracts import encode
    origins = {encode(origin) for identity in inputs for origin in identity.get('source_origins', ())}
    identities = row.get('data_identities', {})
    return bool(origins and identities) and all(
        name not in expected and versions.intersection(identity.get('ancestor_version_ids', ()))
        and identity.get('source_origins')
        and {encode(origin) for origin in identity['source_origins']} <= origins
        for name, identity in identities.items())


def _measure_refs(scope, rows, expected):
    """Direct refs for one host-bound measurement, only when it is unambiguous."""
    datasets = set(scope.get('datasets') or ())
    metrics = set(scope.get('metrics') or ())
    window_keys = ('period_a', 'period_b', 'start_date', 'end_date', 'filters')
    candidates = []
    for row in rows:
        if (row.get('completion_gap') or row['kind'] not in {'table', 'measurement'}
                or row.get('quantity') != scope.get('quantity')
                or set(row.get('metrics') or ()) != metrics
                or set(row.get('data_identities') or ()) != datasets
                or any(row['data_identities'].get(name) != expected.get(name) for name in datasets)):
            continue
        parameters = row.get('parameters') or {}
        if any(parameters.get(key) != value for key, value in scope.get('parameters', {}).items()):
            continue
        if any(parameters.get(key) not in (None, '', [], {}) and key not in scope.get('parameters', {})
               for key in window_keys):
            continue
        candidates.append(row)
    if len(candidates) != 1:
        return []
    row, = candidates
    return list(dict.fromkeys(row['claim_ids'] + row['artifact_ids']))


def _companion_comparison(row, obligations, owners, expected):
    """Permit an exact whole-window table alongside its confirmed measurement."""
    from .deliveries import matches
    parameters = row['parameters']
    if (row['kind'] != 'table' or len(owners) != 1 or owners[0]['tool_name'] != 'compare_periods'
            or parameters.get('comparison_output') != 'comparison'
            or parameters.get('comparison_dimensions') or parameters.get('comparison_formulas')):
        return False
    for item in obligations:
        scope = item['scope']
        window = scope.get('parameters', {})
        if (scope.get('quantity') != 'difference' or set(row['metrics']) != set(scope.get('metrics', ()))
                or set(row['data_identities']) != set(scope.get('datasets', ()))
                or not {'period_a', 'period_b'} <= window.keys()):
            continue
        table = {'id':item['id'], 'kind':'table', 'scope':{k:v for k,v in scope.items() if k != 'quantity'}}
        if matches(table, row, expected, explicit=True):
            return True
    return False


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



def mechanical_settlements(requirement, claims, selected, *, artifacts=(), effects=()):
    """Only confirmed closed definitions can settle the original request.

    Natural-language coverage is never inferred from result names or tokens.
    Exact historical semantic acceptance is inherited by the AA owner instead.
    """
    original = requirement.get('source_request', '')
    spans = ([{'id': 'r0', 'source': {'start': 0, 'end': len(original)}, 'text': original}]
             if original.strip() else [])
    from .requirements import confirmed_delivery
    scope = requirement.get('necessary_scope') or {}
    if (not spans or not scope or any(confirmed_delivery(result) is None for result in scope.get('results', ()))
            or requirement.get('gap')
            or requirement.get('pending_deliveries') or requirement.get('answer_style')):
        return [], spans
    required = {ref for key in ('claim_ids', 'artifact_ids', 'effect_ids') for ref in requirement.get(key, ())}
    from .deliveries import chart_publication_gap
    valid = {row['id'] for row in list(claims) + [a for a in artifacts if not chart_publication_gap(a)] + list(effects)
             if not row.get('completion_gap') and not row.get('target', {}).get('completion_gap')
             and ('value' not in row or row['value'] is not None)}
    if not required or not required <= set(selected) & valid:
        return [], spans
    return [{'source': spans[0]['source'], 'kind': 'presentation', 'outcome': 'satisfied',
             'support_refs': sorted(required), 'reason': '真实已确认完整范围的实际产品均已交付。'}], []
