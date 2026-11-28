"""Receipt-owned candidates and defaults from genuinely confirmed scopes.

No prose classifier selects products, grants an exemption or settles meaning.
The original request remains the denominator for the one semantic review.
"""
import data_agent.agent.request_requirements as _owned_request_requirements


def row_quantity(row):
    return 'rows' if row.get('quantity') == 'count' else row.get('quantity')


def presentation_products(root, rows, receipts, *, business=None, receipt_owners=None, request_id=None):
    """Project verified request and confirmed scopes for every current consumer.

    Bound measurements supply required products; other actual products remain
    author-selected. Receipt identities and original scopes remain unchanged.
    """
    if not root:
        return [], []
    from data_agent.agent.publication.deliveries import delivery_candidates, matches, matches_withdrawn_scope
    from data_agent.agent.request_requirements import confirmed_delivery, business_delivery_proposals
    business = business or root
    expected = business.get('source_data_identities', {})
    confirmed = root.get('confirmed_necessary_scope') or root.get('necessary_scope')
    obligations = [item for result in (confirmed or {}).get('results', [])
                   if (item := confirmed_delivery(result)) is not None]
    if not confirmed and (request_id is None or root.get('source_message_ref') == request_id):
        obligations.extend(business_delivery_proposals(root))
    current = {row['id']: row for row in receipts}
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
    from data_agent.agent.publication.contracts import encode
    origins = {encode(origin) for identity in inputs for origin in identity.get('source_origins', ())}
    identities = row.get('data_identities', {})
    return bool(origins and identities) and all(
        name not in expected and versions.intersection(identity.get('ancestor_version_ids', ()))
        and identity.get('source_origins')
        and {encode(origin) for origin in identity['source_origins']} <= origins
        for name, identity in identities.items())


def _companion_comparison(row, obligations, owners, expected):
    """Permit an exact whole-window table alongside its confirmed measurement."""
    from data_agent.agent.publication.deliveries import matches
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
    from data_agent.agent.request_requirements import confirmed_delivery
    scope = requirement.get('necessary_scope') or {}
    if (not spans or not scope or any(confirmed_delivery(result) is None for result in scope.get('results', ()))
            or requirement.get('gap')
            or requirement.get('pending_deliveries') or requirement.get('answer_style')):
        return [], spans
    # Confirmation proves the chosen statistical scope, not unmentioned
    # siblings in a compound original. Only already bound closed source spans
    # can exempt the whole original; the once review owns every remainder.
    cursor=0
    closed=sorted((row['source'] for row in requirement.get('obligation_origins',()) if row.get('closed_source')),
                  key=lambda source:(source['start'],source['end']))
    for source in closed:
        if original[cursor:source['start']].strip():return [],spans
        cursor=max(cursor,source['end'])
    if not closed or original[cursor:].strip():return [],spans
    required = {ref for key in ('claim_ids', 'artifact_ids', 'effect_ids') for ref in requirement.get(key, ())}
    from data_agent.agent.publication.deliveries import chart_publication_gap
    valid = {row['id'] for row in list(claims) + [a for a in artifacts if not chart_publication_gap(a)] + list(effects)
             if not row.get('completion_gap') and not row.get('target', {}).get('completion_gap')
             and ('value' not in row or row['value'] is not None)}
    if not required or not required <= set(selected) & valid:
        return [], spans
    return [{'source': spans[0]['source'], 'kind': 'presentation', 'outcome': 'satisfied',
             'support_refs': sorted(required), 'reason': '真实已确认完整范围的实际产品均已交付。'}], []


def current_publication_requirement(requirement):
    return bool(requirement.get('request_root')
                or requirement.get('presentation_role') == 'style' and requirement.get('source_answer_id'))

def presentation_applies(requirement, current_request_id):
    return not (requirement.get("presentation_role") == "style"
        and requirement.get("presentation_scope") == "turn"
        and requirement.get("source_message_ref") != current_request_id)

def current_presentation_style(requirements, current_request_id):
    """Project the current registered preference; per-turn style takes priority."""
    styles = [r for r in requirements if r.get('lifecycle_status') == 'active'
              and r.get('presentation_role') == 'style' and r.get('presentation_style')
              and r.get('presentation_scope', 'session') in {'turn', 'session'}
              and presentation_applies(r, current_request_id)]
    current = [r for r in styles if r.get('presentation_scope', 'session') == 'turn']
    return (current or styles)[-1]['presentation_style'] if styles else None



def quantity_reference_ids(claims):
    """Every typed operand of the displayed products; a parent product is not a leaf."""
    from .answer_references import build_reference_catalog
    catalog=build_reference_catalog(claims)
    return tuple(sorted(key for key,row in catalog.items() if row['kind'] in {'quantity','coordinate','window_record'}))


def product_detail_paths(claims, effects, *, method_members=None):
    """Method-detail members of the same receipt products.

    These are views of the saved product, not new facts or grants. Open text
    still needs the original once review.
    """
    from copy import deepcopy
    from .native import METHOD_FIELDS, method_members as producer_members
    from .contracts import encode
    method_cache = {} if method_members is None else method_members
    result = {}
    qualified_methods = {}  # Same method/source roles within this qualification only.
    for product in claims:
        target=product.get('target',{});tool=target.get('tool')
        if tool not in {'top_n','segmentation_analysis','cohort_analysis','analyze_time_series',
                        'funnel_analysis','attribution_analysis','ab_test'}:continue
        key=METHOD_FIELDS[tool]
        method=target[key]
        allowed=[];identities=product['basis_refs'][0]['data_identities']
        qualification=encode([tool,method,target['dataset'],target['parameters'],identities])
        if qualification in qualified_methods:
            result[product['id']]=deepcopy(qualified_methods[qualification])
            continue
        for item in producer_members(tool,method,members=method_cache):
            path,_,_,columns=item[:4];grain=item[4] if len(item)==5 else 'metadata'
            allowed.append(['target',key,*path])
        qualified_methods[qualification]=deepcopy(allowed)
        result[product['id']]=allowed
    for product in [*claims,*effects]:
        effect=product.get('action')=='transform_data'
        target=product.get('target',{})
        method=(product.get('details',{}) if effect else target).get('transform_method')
        if method is None:continue
        from data_agent.tools.data_transform import _transform_sources
        args=product['arguments'] if effect else target['parameters']
        inputs=(product['before']['source_data_identities'] if effect else product['basis_refs'][0]['data_identities'])
        source_names=_transform_sources(args)
        prefix=['details' if effect else 'target','transform_method']
        qualification=encode(['transform_data',effect,method,args,inputs])
        if qualification in qualified_methods:
            result[product['id']]=deepcopy(qualified_methods[qualification])
            continue
        allowed=[[*prefix,'operation']]
        for path,_,_,roles in producer_members('transform_data',method,source=args['name'],members=method_cache):
            identities={name:inputs[name] for name in roles if name in inputs and name in source_names}
            if set(identities)!=set(roles):continue
            allowed.append([*prefix,*path])
        qualified_methods[qualification]=deepcopy(allowed)
        result[product['id']]=allowed
    for product in [*claims,*effects]:
        effect=product.get('action')=='run_python'
        target=product.get('target',{})
        if not effect and target.get('tool')!='run_python':continue
        views=(product.get('details',{}) if effect else target).get('input_views',{})
        prefix=['details'] if effect else ['target']
        allowed=[]
        for name in views:
            for key in ('fields','rows','row_scopes'):
                    allowed.append([*prefix,'input_views',name,key])
        allowed.append(['details','outputs'] if effect else ['value'])
        result[product['id']]=allowed
    for product in [*claims,*effects]:
        effect=product.get('action')=='synthesize_time_series'
        method=(product.get('details',{}) if effect else product.get('target',{})).get('synthesis_method')
        if method is not None:
            result[product['id']]=_synthesis_detail_paths(product,method,effect,method_cache)
    for effect in effects:
        details = effect.get('details', {})
        members = []
        if effect['action']=='clean_data':
            members.append(([['details','row_audit',key] for key in details['row_audit']], []))
            rows = details['missing_handling']['columns']
            members.extend(([['details','missing_handling','columns',i,key] for key in
                ('column','missing_before','filled','missing_after_strategy','missing_after')],[row['column']]) for i,row in enumerate(rows))
            members.append(([['details','missing_handling',key] for key in ('filled','remaining')],[row['column'] for row in rows]))
        elif effect['action']=='apply_type_conversion':
            members.extend(([['details','conversion_audit',i,key] for key in
                ('column','from_dtype','to','new_dtype','source_non_null','converted_values','conversion_failures',
                 'conversion_failure_rate','original_missing','remaining_missing','new_missing')],[row['column']])
                for i,row in enumerate(details['conversion_audit']))
            members.extend(([['details','skipped',i,'column']],[row['column']]) for i,row in enumerate(details.get('skipped',())))
        elif effect['action']=='transform_data' and effect['arguments']['operation']=='resample':
            from data_agent.tools.data_transform import _transform_parameters
            parameters = _transform_parameters(effect['arguments'])
            members.append(([['details','resample_audit',key] for key in
                ('source_rows','effective_rows','excluded_rows','missing_date_rows','invalid_date_rows')]
                +[['details','resample_audit','method',key] for key in ('date_column','frequency')],[parameters['date_col']]))
            members.append(([['details','output_rows']],[]))
            members.extend(([['details','resample_audit','method','aggregation',column]],[column])
                for column in details['resample_audit']['method']['aggregation'])
        allowed = ([['arguments',key] for key in ('missing_strategy','deduplicate','outlier_strategy')]
            if effect['action']=='clean_data' else [])
        for paths, fields in members:
            allowed.extend(paths)
        if effect['action'] not in {'synthesize_time_series','run_python'}:
            result.setdefault(effect['id'],[]).extend(allowed)
    for claim in claims:
        proof=claim.get('target',{}).get('source_scope')
        if proof is not None:
            from .source_scope import validate_filter_source_scope
            proof=validate_filter_source_scope(claim)
            result.setdefault(claim['id'],[]).extend([
                ['target','source_scope','parameters','start_date'],['target','source_scope','parameters','end_date'],
                ['target','source_scope','parameters','filters','date_column']])
        audit=claim.get('target',{}).get('resample_audit')
        if audit is not None:
            target=claim['target'];name=target['dataset'];base=['target','resample_audit']
            members=[([[*base,key] for key in ('source_rows','effective_rows','excluded_rows','missing_date_rows','invalid_date_rows')]
                +[[*base,'method',key] for key in ('date_column','frequency')],[audit['method']['date_column']]),
                ([['target','resample_output_rows']],[])]
            members += [([[*base,'method','aggregation',column]],[column]) for column in audit['method']['aggregation']]
            allowed=[]
            for paths,fields in members:
                allowed.extend(paths)
            result[claim['id']]=allowed
        forecast=claim.get('target',{}).get('forecast_method')
        if forecast is not None:
            base=['target','forecast_method'];date=forecast['date_column'];members=[];allowed=[]
            for path,_,_,fields,grain,source_path,_ in producer_members('forecast',forecast,members=method_cache):
                actual=[*base,*path]
                if grain is None:allowed.append(actual)
                else:members.append((actual,fields,grain,source_path))
            if claim['basis_refs'][0]['result_path']==['forecast']:
                members += [(['value',index,'date'],[date],'aggregate',['forecast',index,'date'])
                    for index in range(len(claim['value']))]
            for path,fields,grain,source_path in members:
                allowed.append(path)
            result[claim['id']]=allowed
        contribution=claim.get('target',{}).get('contribution_method')
        if contribution is not None:
            qualification=encode(['contribute_decomposition',contribution,
                claim['target']['dataset'],claim['target']['parameters'],claim['basis_refs'][0]['data_identities']])
            if qualification in qualified_methods:
                allowed=deepcopy(qualified_methods[qualification])
            else:
                base=['target','contribution_method'];members=[];allowed=[]
                for path,_,_,fields,grain,scope,_ in producer_members('contribute_decomposition',contribution,members=method_cache):
                    actual=[*base,*path]
                    if grain is None:allowed.append(actual)
                    else:members.append((actual,fields,grain,scope))
                for path,fields,grain,scope in members:
                    allowed.append(path)
                qualified_methods[qualification]=deepcopy(allowed)
            result[claim['id']]=allowed
        curve=claim.get('target',{}).get('curve_observation')
        if curve is not None:
            from data_agent.tools.curve_fitting import curve_point_method_items
            base=['target','curve_observation'];allowed=[];members=[]
            for path,_,_,fields,grain,source_path,_ in producer_members('curve_fitting',curve,members=method_cache):
                actual=[*base,*path]
                if grain is None:allowed.append(actual)
                else:members.append((actual,fields,grain,source_path))
            if curve['label_fields']:members.append((['label'],curve['label_fields'],'aggregate',claim['basis_refs'][0]['result_path']))
            else:allowed.append(['label'])
            point_path=claim['basis_refs'][0]['result_path']
            if point_path==['points'] or 'curve_point' in claim['target']:
                points=(list(enumerate(claim['value'])) if point_path==['points'] else [(point_path[1],claim['target']['curve_point'])])
                for index,point in points:
                    point_base=['value',index] if point_path==['points'] else ['target','curve_point']
                    for path,_,_,fields in curve_point_method_items(point,claim['target']['parameters'],'quantity',members=method_cache):
                        key=path[0];source_path=['points',index,key]
                        members.append(([*point_base,*path],fields,'metadata' if key=='column' else 'aggregate',
                            ['parameters'] if key=='column' else source_path))
            for path,fields,grain,source_path in members:
                allowed.append(path)
            result[claim['id']]=allowed
        dates = claim.get('target', {}).get('observed_date_columns')
        if dates is None:
            continue
        allowed = []
        for column in dates['columns']:
            path = ['target','observed_date_columns','columns',column]
            allowed.append(path)
        result.setdefault(claim['id'],[]).extend(allowed)
    return result


def _synthesis_detail_paths(product,method,effect,method_cache):
    base=['details' if effect else 'target','synthesis_method']
    from data_agent.tools.multifile import synthesis_contribution_items
    from .native import method_members
    allowed=[];members=[]
    for path,_,_,source,fields,source_path,_ in method_members('synthesize_time_series',method,members=method_cache):
        actual=[*base,*path]
        if source_path is None:allowed.append(actual)
        else:members.append((actual,source,fields,source_path))
    if not effect:
        for index,group in enumerate(product.get('target',{}).get('synthesis_contributions',())):
            for source in group:
                detail=group[source]
                for path,_,_,fields in synthesis_contribution_items(detail,members=method_cache):
                    allowed.append(['target','synthesis_contributions',index,source,*path])
    allowed.extend(path for path,_,_,_ in members)
    return allowed
