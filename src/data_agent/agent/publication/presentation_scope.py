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



def file_disclosure_sources(scope, grants, authorization, path, sha256):
    """Closed file aliases and actual output lineage; never infer from names/values."""
    from pathlib import Path
    from data_agent.agent.context import get_current_context
    from data_agent.tools.file_ops import _safe_path
    from data_agent.tools.data_io import _resolve_source,resolve_export_destination
    from .contracts import digest
    path=Path(path).resolve();sha256=sha256.removeprefix('sha256:') if isinstance(sha256,str) else ''
    original=authorization['request_original'];refs=set();unknown=not bool(sha256)
    for file in scope['files']:
        try:same=_safe_path(file['path']).resolve()==path
        except (ValueError,OSError):continue
        if same:
            refs.add(file['path'])
            if file['sha256'].removeprefix('sha256:')!=sha256:unknown=True
    for ticket in original['input'].get('current_uploads',{}).get('uploads',[]):
        try:same=_resolve_source('upload:'+ticket['upload_id']).resolve()==path
        except (ValueError,OSError,KeyError):continue
        if same:
            refs.add(ticket['dataset'])
            if ticket['sha256'].removeprefix('sha256:')!=sha256:unknown=True
    source_id=digest(str(path))
    identities=original['source_identities_original']
    for name,identity in identities.items():
        matched=[origin for origin in identity.get('source_origins',()) if origin.get('source_id')==source_id]
        if matched:
            refs.add(name)
            if not all(origin.get('file_sha256','').removeprefix('sha256:')==sha256 for origin in matched):unknown=True
    context=get_current_context()
    if context is not None:
        from .facts import read_receipt_payload
        for producer in context.analysis_state.tool_receipts:
            if producer.get('tool_name')!='export_data':continue
            try:destination=resolve_export_destination(context,producer['method_parameters']['path'])
            except (ValueError,OSError,KeyError,TypeError):continue
            if destination!=path:continue
            try:
                payload=read_receipt_payload(context,producer)
                if not isinstance(payload,dict) or payload.get('error_type') or payload.get('error'):continue
                if (not isinstance(payload.get('destination'),str) or Path(payload['destination']).resolve()!=destination):
                    unknown=True;continue
                if payload.get('sha256','').removeprefix('sha256:')!=sha256:continue
                for dataset,identity in producer.get('data_identities',{}).items():
                    for name,parent in identities.items():
                        if identity==parent or parent['version_id'] in identity.get('ancestor_version_ids',()):refs.add(name)
                    for grant in grants.get(dataset,()):refs.add(grant['source_ref'])
            except (ValueError,OSError,KeyError,TypeError):unknown=True
    return refs,unknown


def file_disclosure_allowed(scope, grants, authorization, entries, *, granularity):
    """A raw file has no proved tabular field/row projection; metadata is exact."""
    from pathlib import Path
    from data_agent.config import get_config
    from data_agent.session.artifact_paths import is_private_session_original
    limits={row['source_ref']:row for row in scope['output_limits']}
    if not limits:return True
    sessions=get_config().sessions_resolved.resolve()
    for path,sha in entries:
        path=Path(path).resolve()
        if is_private_session_original(path,sessions=sessions):return False
        refs,unknown=file_disclosure_sources(scope,grants,authorization,path,sha)
        if unknown:return False
        # Unbound controlled outputs are not independent sources merely because
        # no matching output receipt could be read. Explicit selected sources
        # and exact original aliases above remain separate positive proofs.
        if path.is_relative_to(sessions) and not refs:return False
        for ref in refs & limits.keys():
            limit=limits[ref]
            if (granularity not in limit['granularities'] or limit['row_scope'] is not None
                    or granularity=='records' and limit['fields'] is not None):return False
    return True


def quantity_reference_ids(output_scope, claims, rows):
    """Qualify actual typed operands; a parent product is not a leaf grant."""
    from .answer_references import build_reference_catalog
    from copy import deepcopy
    catalog=build_reference_catalog(claims)
    quantities={key:row for key,row in catalog.items() if row['kind'] in {'quantity','coordinate','window_record'}}
    if output_scope is None or not output_scope[0]['output_limits']:return tuple(sorted(quantities))
    checks={'frame_identity_checks':{}}
    excluded=disclosure_exclusions(*output_scope,rows,claims,[],[],row_checks=checks)
    originals={claim['id']:claim for claim in claims}
    accepted=[]
    for key,operand in quantities.items():
        claim=originals[operand['claim_id']]
        if claim['id'] not in excluded:
            accepted.append(key);continue  # every displayed parent member is already proved
        target=claim.get('target',{})
        basis=claim.get('basis_refs',())
        if len(basis)!=1:continue
        path=[*basis[0]['result_path'],*operand['path']]
        fields=None
        if (target.get('tool')=='synthesize_time_series' and target.get('synthesis_method')
                and len(path)==3 and path[0]=='aligned_data' and type(path[1]) is int
                and path[2] in target['synthesis_method']['source_datasets']):
            fields=[]  # per-source fields and raw contributing rows below
        elif (target.get('tool')=='forecast' and target.get('forecast_method')
                and len(path)==3 and path[0]=='forecast' and type(path[1]) is int
                and path[2] in {'yhat','yhat_lower','yhat_upper'}):
            fields=[target['forecast_method']['value_column']]
        elif (target.get('tool')=='curve_fitting' and target.get('curve_observation')
                and len(path)==3 and path[0]=='points' and type(path[1]) is int
                and path[2] in {'x','y'} and basis[0]['result_path']==['points']
                and 0<=path[1]<len(claim['value'])):
            args=target['parameters'];point=claim['value'][path[1]]
            values=[point['column']] if args.get('series_columns') else [args['y_col']]
            coordinates=values if args.get('series_columns') else [args['x_col']]
            # Quantity bindings/source_page remove their optional x locator;
            # only an explicitly rendered coordinate discloses x itself.
            fields=coordinates if operand['kind']=='coordinate' or path[2]=='x' else values
        if fields is None:continue  # no producer proof for this narrower member yet
        view=dict(claim,target=dict(target,output_scope={'fields':fields,'granularity':'aggregate','row_scope':None}))
        row={'id':claim['id'],'kind':'measurement','claim_ids':[claim['id']],
            'artifact_ids':[],'effect_ids':[],'data_identities':{},'metrics':fields,'parameters':{},
            '_source_result_path':deepcopy(path)}
        if not disclosure_exclusions(*output_scope,[row],[view],[],[],row_checks=checks):accepted.append(key)
    return tuple(sorted(accepted))


def product_detail_paths(output_scope, claims, effects):
    """Qualify actual method-detail members with the existing output guard.

    These are temporary scope views of the same receipt product, not new facts,
    grants or saved products. Open text still needs the original once review.
    """
    from copy import deepcopy
    result = {}
    row_checks = {'frame_identity_checks':{}}  # this complete qualification only
    for product in claims:
        target=product.get('target',{});tool=target.get('tool')
        from data_agent.tools.eda import top_n_method_items,segmentation_method_items,cohort_method_items,time_series_method_items,funnel_method_items
        if tool=='top_n':key,items='ranking_method',top_n_method_items
        elif tool=='segmentation_analysis':key,items='segmentation_method',segmentation_method_items
        elif tool=='cohort_analysis':key,items='cohort_method',cohort_method_items
        elif tool=='analyze_time_series':key,items='time_series_method',time_series_method_items
        elif tool=='funnel_analysis':key,items='funnel_method',funnel_method_items
        elif tool=='attribution_analysis':
            from data_agent.tools.factor_analysis import attribution_method_items
            key,items='attribution_method',attribution_method_items
        elif tool=='ab_test':
            from data_agent.tools.statistics import ab_method_items
            key,items='ab_method',ab_method_items
        else:continue
        method=target[key]
        allowed=[];identities=product['basis_refs'][0]['data_identities']
        for item in items(method):
            path,_,_,columns=item[:4];grain=item[4] if len(item)==5 else 'metadata'
            policy=(tool=='ab_test' and (path in (['method'],['design'],['unit_aggregation'])
                or path==['analysis_unit'] and method['unit_aggregation'] is None))
            if output_scope is not None and not policy:
                view=dict(product,basis_refs=[],data_identities=deepcopy(identities),target={
                    'dataset':target['dataset'],'tool':tool,'parameters':target['parameters'],
                    'output_scope':{'fields':columns,'granularity':grain,'row_scope':None}})
                row={'id':product['id'],'kind':'measurement','claim_ids':[product['id']],'artifact_ids':[],
                    'data_identities':identities,'metrics':columns,'parameters':{}}
                if disclosure_exclusions(*output_scope,[row],[view],[],[],row_checks=row_checks):continue
            allowed.append(['target',key,*path])
        result[product['id']]=allowed
    for product in [*claims,*effects]:
        effect=product.get('action')=='transform_data'
        target=product.get('target',{})
        method=(product.get('details',{}) if effect else target).get('transform_method')
        if method is None:continue
        from data_agent.tools.data_transform import transform_method_items,_transform_sources
        args=product['arguments'] if effect else target['parameters']
        inputs=(product['before']['source_data_identities'] if effect else product['basis_refs'][0]['data_identities'])
        source_names=_transform_sources(args)
        prefix=['details' if effect else 'target','transform_method']
        allowed=[[*prefix,'operation']]
        for path,_,_,roles in transform_method_items(method,args['name']):
            identities={name:inputs[name] for name in roles if name in inputs and name in source_names}
            if set(identities)!=set(roles):continue
            if output_scope is not None:
                columns=list(dict.fromkeys(column for values in roles.values() for column in values))
                view=dict(product,basis_refs=[],data_identities=identities,target={
                    'tool':'transform_data','parameters':args,
                    'output_scope':{'fields':columns,'granularity':'metadata','row_scope':None}})
                row={'id':product['id'],'kind':'operation','claim_ids':[] if effect else [product['id']],
                    'artifact_ids':[],'effect_ids':[product['id']] if effect else [],
                    'data_identities':identities,'metrics':columns,'parameters':{}}
                candidates=([row],[],[],[view]) if effect else ([row],[view],[],[])
                if disclosure_exclusions(*output_scope,*candidates,row_checks=row_checks):continue
            allowed.append([*prefix,*path])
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
                row={'id':product['id'],'kind':'operation','claim_ids':[] if effect else [product['id']],
                     'artifact_ids':[],'effect_ids':[product['id']] if effect else [],'data_identities':{},
                     'metrics':[],'parameters':{},'_python_input_detail':(name,key)}
                args=([row],[],[],[product]) if effect else ([row],[product],[],[])
                if output_scope is None or not disclosure_exclusions(*output_scope,*args,row_checks=row_checks):
                    allowed.append([*prefix,'input_views',name,key])
        allowed.append(['details','outputs'] if effect else ['value'])
        result[product['id']]=allowed
    for product in [*claims,*effects]:
        effect=product.get('action')=='synthesize_time_series'
        method=(product.get('details',{}) if effect else product.get('target',{})).get('synthesis_method')
        if method is not None:
            result[product['id']]=_synthesis_detail_paths(output_scope,product,method,effect,row_checks)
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
            if output_scope is not None:
                # Only input identities own the displayed audit; the new child
                # identity is not an extra source grant or a new result value.
                parents = effect['before'].get('source_data_identities', {})
                view = dict(effect, data_identities=deepcopy(parents), target={
                    'tool':effect['action'], 'dataset':next(iter(parents)) if len(parents)==1 else None,
                    'output_scope':{'fields':fields,'granularity':'metadata','row_scope':None}})
                row = {'id':effect['id'],'kind':'operation','claim_ids':[],'artifact_ids':[],
                       'effect_ids':[effect['id']],'data_identities':parents,'metrics':fields,'parameters':{}}
                if disclosure_exclusions(*output_scope,[row],[],[],[view],row_checks=row_checks):
                    continue
            allowed.extend(paths)
        if effect['action'] not in {'synthesize_time_series','run_python'}:
            result.setdefault(effect['id'],[]).extend(allowed)
    for claim in claims:
        proof=claim.get('target',{}).get('source_scope')
        if proof is not None:
            from .source_scope import validate_filter_source_scope
            proof=validate_filter_source_scope(claim)
            name=claim['target']['dataset']
            identity=proof['source_data_identity'] if name==proof['source_dataset'] else proof['child_data_identity']
            allowed=True
            if output_scope is not None:
                # The existing validated parent-window/child-self selector
                # owns this metadata subject; the old producer is no new read.
                view=dict(claim,basis_refs=[],data_identities={name:identity},target=dict(claim['target'],output_scope={
                    'fields':[proof['date_column']],'granularity':'metadata','row_scope':proof['parameters']}))
                row={'id':claim['id'],'kind':'measurement','claim_ids':[claim['id']],
                    'artifact_ids':[],'effect_ids':[],'data_identities':{},'metrics':[proof['date_column']],'parameters':{}}
                allowed=not disclosure_exclusions(*output_scope,[row],[view],[],[],row_checks=row_checks)
            result.setdefault(claim['id'],[]).extend([
                ['target','source_scope','parameters','start_date'],['target','source_scope','parameters','end_date'],
                ['target','source_scope','parameters','filters','date_column']] if allowed else [])
        audit=claim.get('target',{}).get('resample_audit')
        if audit is not None:
            target=claim['target'];name=target['dataset'];base=['target','resample_audit']
            members=[([[*base,key] for key in ('source_rows','effective_rows','excluded_rows','missing_date_rows','invalid_date_rows')]
                +[[*base,'method',key] for key in ('date_column','frequency')],[audit['method']['date_column']]),
                ([['target','resample_output_rows']],[])]
            members += [([[*base,'method','aggregation',column]],[column]) for column in audit['method']['aggregation']]
            allowed=[]
            for paths,fields in members:
                if output_scope is not None:
                    # These details describe the original input or method,
                    # not the derived child's date labels or a second source.
                    basis=[dict(row,data_identities={name:row['data_identities'][name]}) for row in claim['basis_refs']
                        if name in row['data_identities']]
                    if not basis:continue
                    view=dict(claim,basis_refs=basis,target=dict(target,output_scope={
                        'fields':fields,'granularity':'metadata','row_scope':None}))
                    row={'id':claim['id'],'kind':'measurement','claim_ids':[claim['id']],
                        'artifact_ids':[],'effect_ids':[],'data_identities':{},'metrics':fields,'parameters':{}}
                    if disclosure_exclusions(*output_scope,[row],[view],[],[],row_checks=row_checks):continue
                allowed.extend(paths)
            result[claim['id']]=allowed
        forecast=claim.get('target',{}).get('forecast_method')
        if forecast is not None:
            from data_agent.tools.forecasting import forecast_method_items
            base=['target','forecast_method'];date=forecast['date_column'];members=[];allowed=[]
            for path,_,_,fields,grain,source_path,_ in forecast_method_items(forecast):
                actual=[*base,*path]
                if grain is None:allowed.append(actual)
                else:members.append((actual,fields,grain,source_path))
            if claim['basis_refs'][0]['result_path']==['forecast']:
                members += [(['value',index,'date'],[date],'aggregate',['forecast',index,'date'])
                    for index in range(len(claim['value']))]
            for path,fields,grain,source_path in members:
                if output_scope is not None:
                    view=dict(claim,target=dict(claim['target'],output_scope={'fields':fields,'granularity':grain,'row_scope':None}))
                    row={'id':claim['id'],'kind':'measurement','claim_ids':[claim['id']],
                        'artifact_ids':[],'effect_ids':[],'data_identities':{},'metrics':fields,'parameters':{},'_source_result_path':source_path}
                    if disclosure_exclusions(*output_scope,[row],[view],[],[],row_checks=row_checks):continue
                allowed.append(path)
            result[claim['id']]=allowed
        contribution=claim.get('target',{}).get('contribution_method')
        if contribution is not None:
            from data_agent.tools.eda import contribution_method_items
            base=['target','contribution_method'];members=[];allowed=[]
            for path,_,_,fields,grain,scope,_ in contribution_method_items(contribution):
                actual=[*base,*path]
                if grain is None:allowed.append(actual)
                else:members.append((actual,fields,grain,scope))
            for path,fields,grain,scope in members:
                if output_scope is not None:
                    view=dict(claim,target=dict(claim['target'],output_scope=dict(scope,fields=fields,granularity=grain)))
                    row={'id':claim['id'],'kind':'measurement','claim_ids':[claim['id']],
                        'artifact_ids':[],'effect_ids':[],'data_identities':{},'metrics':fields,'parameters':{}}
                    if disclosure_exclusions(*output_scope,[row],[view],[],[],row_checks=row_checks):continue
                allowed.append(path)
            result[claim['id']]=allowed
        curve=claim.get('target',{}).get('curve_observation')
        if curve is not None:
            from data_agent.tools.curve_fitting import curve_method_items,curve_point_method_items
            base=['target','curve_observation'];allowed=[];members=[]
            for path,_,_,fields,grain,source_path,_ in curve_method_items(curve):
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
                    for path,_,_,fields in curve_point_method_items(point,claim['target']['parameters'],'quantity'):
                        key=path[0];source_path=['points',index,key]
                        members.append(([*point_base,*path],fields,'metadata' if key=='column' else 'aggregate',
                            ['parameters'] if key=='column' else source_path))
            for path,fields,grain,source_path in members:
                if output_scope is not None:
                    view=dict(claim,target=dict(claim['target'],output_scope={
                        'fields':fields,'granularity':grain,'row_scope':None}))
                    row={'id':claim['id'],'kind':'measurement','claim_ids':[claim['id']],
                        'artifact_ids':[],'effect_ids':[],'data_identities':{},'metrics':fields,'parameters':{},
                        '_source_result_path':source_path}
                    if disclosure_exclusions(*output_scope,[row],[view],[],[],row_checks=row_checks):continue
                allowed.append(path)
            result[claim['id']]=allowed
        dates = claim.get('target', {}).get('observed_date_columns')
        if dates is None:
            continue
        allowed = []
        for column in dates['columns']:
            path = ['target','observed_date_columns','columns',column]
            if output_scope is not None:
                view = dict(claim, target=dict(claim['target'], metric=column,
                    output_scope={'fields':[column],'granularity':'aggregate','row_scope':None}))
                row = {'id':claim['id'],'kind':'measurement','claim_ids':[claim['id']],
                       'artifact_ids':[],'effect_ids':[], 'data_identities':{},
                       'metrics':[column],'parameters':{}}
                if disclosure_exclusions(*output_scope,[row],[view],[],[],row_checks=row_checks):
                    continue
            allowed.append(path)
        result.setdefault(claim['id'],[]).extend(allowed)
    return result


def _checked_frame_matches(context, name, identity, checks):
    """One physical identity check per source in this guard invocation only."""
    from .contracts import encode
    key=encode(['frame_identity',context.session_id,name,identity])
    frames=checks.get('frame_identity_checks',{})
    if key not in frames:
        frames[key]=context.workspace._publication_frame_matches(name,identity)
    return frames[key]


def _native_record_dependencies(context, inputs, originals, checks):
    """Only existing named native creators used by the row inclusion reader."""
    if not originals or any(not value for value in originals.values()):return None
    dependencies={**inputs,**originals};pending=list(inputs.items());visited=set();receipts=[]
    while pending:
        dataset,expected=pending.pop()
        if dataset in visited:continue
        visited.add(dataset)
        if not expected:return None
        if originals.get(dataset)==expected or not expected.get('parent_version_ids'):continue
        creators=[receipt for receipt in context.analysis_state.tool_receipts
            if receipt['tool_name']=='transform_data' and receipt.get('data_identities',{}).get(dataset)==expected
            and receipt.get('operation_binding',{}).get('session_id')==context.session_id
            and dataset not in receipt['operation_binding'].get('source_data_identities',{})
            and dataset not in receipt['operation_binding'].get('existing_objects',())]
        if not creators:continue  # no native narrow proof; the reader stays unknown
        if len(creators)!=1:return None
        creator=creators[0];parents=creator['operation_binding']['source_data_identities']
        receipts.append([creator['id'],creator.get('detail_ref'),creator.get('execution_binding_ref'),creator['method_parameters']])
        for source,value in parents.items():
            if source in dependencies and dependencies[source]!=value:return None
            dependencies[source]=value;pending.append((source,value))
    if any(not _checked_frame_matches(context,source,value,checks) for source,value in dependencies.items()):return None
    return dependencies,receipts


def _curve_product_rows_within(context,product,target,row,identities,scope,checks,*,originals=None):
    """The original curve's exact member footprint, including chart_data.

    Only already-verified producer/graph identities arrive here. Scratch proof
    results live inside this one guard call; masks stay with Workspace.
    """
    from .contracts import encode
    name=target.get('dataset');identity=identities.get(name)
    if context is None or not identity:return None
    if target.get('tool')=='curve_fitting' and target.get('curve_observation'):
        args=target['parameters']
        path=row.get('_source_result_path',product['basis_refs'][0]['result_path'])
        count=target['curve_observation']['effective_n']
    elif row['kind']=='chart' and target.get('chart_binding'):
        from .facts import read_chart_metadata
        graph=target['chart_binding']
        metadata,_=read_chart_metadata(product['session_id'],graph['metadata_ref'],graph['metadata_sha256'])
        binding=metadata.get('result_binding',{})
        receipts=[r for r in context.analysis_state.tool_receipts if r['id']==binding.get('receipt_id')]
        if len(receipts)!=1:return None
        original=receipts[0]
        if (original['tool_name']!='curve_fitting' or original.get('structured_result_sha256')!=binding.get('result_sha256')
                or original.get('data_identities',{}).get(name)!=identity
                or binding.get('data_identities',{}).get(name)!=identity):return None
        args=original['method_parameters'];path=['chart_data'];count=0
    else:return None
    if args.get('name')!=name:return None
    originals=originals or {name:identity}
    dependencies=_native_record_dependencies(context,{name:identity},originals,checks)
    if dependencies is None:return None
    key=encode([context.session_id,args,identity,scope,originals,dependencies])
    known=checks.setdefault(key,{})
    wanted=encode(path)
    if wanted not in known:
        paths=[['points'],['fits'],['scenarios'],['sensitivity'],['effective_n'],['observed_x_range'],['parameters'],['chart_data']]
        paths += [['points',index,key] for index in range(count)
            for key in ('x','y','n_observed','n_excluded_zeros','n_excluded_immature','n_excluded_invalid','weight_sum')]
        if path not in paths:paths.append(path)
        values=context.workspace._publication_curve_records_within(args,identity,scope,paths,originals=originals)
        known.update((encode(path),value) for path,value in zip(paths,values))
    return known.get(wanted)


def _synthesis_default_path(product):
    return ['parameters'] if product.get('action')=='synthesize_time_series' else product['basis_refs'][0]['result_path']


def _synthesis_detail_paths(output_scope,product,method,effect,checks):
    base=['details' if effect else 'target','synthesis_method']
    from data_agent.tools.multifile import synthesis_method_items,synthesis_contribution_items
    allowed=[];members=[]
    for path,_,_,source,fields,source_path,_ in synthesis_method_items(method):
        actual=[*base,*path]
        if source_path is None:allowed.append(actual)
        else:members.append((actual,source,fields,source_path))
    if not effect:
        for index,group in enumerate(product.get('target',{}).get('synthesis_contributions',())):
            for source in group:
                detail=group[source]
                for path,_,_,fields in synthesis_contribution_items(detail):
                    source_path=['parameters'] if path[0] in {'date_column','metric_column'} else ['aligned_data',index,source]
                    members.append((['target','synthesis_contributions',index,source,*path],source,fields,source_path))
    for path,source,fields,source_path in members:
        if output_scope is not None:
            denied=False
            for owner in source if isinstance(source,list) else [source]:
                target=dict(product.get('target',{}),tool='synthesize_time_series',synthesis_method=method,
                    parameters=product['arguments'] if effect else product['target']['parameters'],
                    output_scope={'granularity':'metadata' if effect else 'aggregate','fields':fields or [],'row_scope':None})
                if owner and source_path==['parameters']:target['output_scope']['granularity']='metadata'
                view=dict(product,target=target)
                row={'id':product['id'],'kind':'operation' if effect else 'measurement',
                    'claim_ids':[] if effect else [product['id']],'effect_ids':[product['id']] if effect else [],
                    'artifact_ids':[],'data_identities':{},'metrics':fields or [],'parameters':{},'_source_result_path':source_path}
                if owner:row['_synthesis_source']=owner
                args=([row],[],[],[view]) if effect else ([row],[view],[],[])
                if disclosure_exclusions(*output_scope,*args,row_checks=checks):denied=True;break
            if denied:continue
        allowed.append(path)
    return allowed


def _synthesis_limit_fields(target,row,identities,grants,limit):
    from data_agent.tools.multifile import synthesis_output_fields
    method=target['synthesis_method']
    names=[name for name in method['source_datasets'] if name in identities and
        (name==limit['source_ref'] or any(grant['source_ref']==limit['source_ref'] for grant in grants.get(name,())))]
    if row.get('_synthesis_source'):
        names=[name for name in names if name==row['_synthesis_source']]
        return set(target['output_scope']['fields']),names
    path=row['_source_result_path']
    if len(path)==3 and path[0]=='aligned_data' and path[2] in method['source_datasets']:
        names=[name for name in names if name==path[2]]
        return ({method['metric_map'][path[2]]} if names else set()),names
    if not names:return None,[]
    members=[synthesis_output_fields(method,path,name) for name in names]
    if any(fields is None for fields in members):return None,names
    return {field for fields in members for field in fields},names


def _synthesis_product_rows_within(context,product,target,row,identities,names,scope,checks,*,grants=None,source_ref=None):
    from .contracts import encode
    method=target['synthesis_method'];args=target['parameters']
    inputs={name:identities.get(name) for name in method['source_datasets']}
    if context is None or not all(inputs.values()):return None
    originals={source:_source_originals(grants,source,source_ref) for source in names}
    dependencies=[]
    for source in names:
        proof=_native_record_dependencies(context,inputs,originals[source],checks)
        if proof is None:return None
        dependencies.append(proof)
    key=encode(['synthesis',context.session_id,args,inputs,scope,originals,dependencies])
    known=checks.setdefault(key,{})
    path=row.get('_source_result_path',_synthesis_default_path(product))
    for source in names:
        token=encode([source,path])
        if token not in known:
            paths=[['aligned_data'],['aligned_rows'],['coverage'],['observation'],['missing_aligned_dates'],['parameters']]
            paths += [[kind,source,key] for kind in ('coverage','observation') for key in method[kind][source]]
            if product.get('basis_refs',[{}])[0].get('result_path')==['aligned_data']:
                paths += [['aligned_data',index,source] for index,member in enumerate(product['value']) if member.get(source) is not None]
            if path not in paths:paths.append(path)
            values=context.workspace._publication_synthesis_records_within(args,inputs,source,scope,paths,originals=originals[source])
            known.update((encode([source,path]),value) for path,value in zip(paths,values))
        if known.get(token) is not True:return None
    return True


def _forecast_product_rows_within(context,product,target,row,identities,scope,checks,*,grants=None,source_ref=None):
    """Use the verified producer's actual time members, never a bounding union."""
    from .contracts import encode
    method=target.get('forecast_method')
    name=target.get('dataset');identity=identities.get(name)
    if method is None or context is None or not identity:return None
    path=row.get('_source_result_path',product['basis_refs'][0]['result_path'])
    originals=_source_originals(grants,name,source_ref)
    dependencies=_native_record_dependencies(context,{name:identity},originals,checks)
    if dependencies is None:return None
    date_column=scope.get('filters',{}).get('date_column')
    role=[grant['_field_origins'].get(method['date_column'],[]) for grant in grants.get(name,()) if grant['source_ref']==source_ref]
    output_column=date_column if role and all(set(value)=={date_column} for value in role) else None
    args=target['parameters'];key=encode(['forecast',context.session_id,args,identity,scope,originals,dependencies,output_column])
    known=checks.setdefault(key,{})
    if encode(path) not in known:
        paths=[['forecast'],['backtest'],['interval'],['observation'],['date_range'],['parameters']]
        paths += [['observation',key] for key in method['observation']]
        paths += [['backtest_split',key] for key in ('training_points','training_range','validation_points','validation_range')]
        paths += [['interval',key] for key in ('residual_count','residual_std')]
        if product['basis_refs'][0]['result_path']==['forecast']:
            paths += [['forecast',index,key] for index in range(len(product['value']))
                for key in ('date','yhat','yhat_lower','yhat_upper')]
        if path not in paths:paths.append(path)
        values=context.workspace._publication_forecast_records_within(args,identity,scope,paths,originals=originals,output_column=output_column)
        known.update((encode(path),value) for path,value in zip(paths,values))
    return known.get(encode(path))


def _source_originals(grants,name,source_ref):
    """The existing grant's exact original identities, not child coordinates."""
    origins={}
    for grant in grants.get(name,()):
        if grant['source_ref']!=source_ref:continue
        for source,original in grant['_source_data_identities'].items():
            if source in origins and origins[source]!=original:return None
            origins[source]=original
    return origins or None


def _source_records_upper_bound(context,identities,grants,limit,checks):
    """Use full original sources for the existing complete-input sufficient bound.

    A failed coarse bound leaves this member unproved. It neither changes the
    calculation nor claims that actual participating rows were outside it.
    """
    from .contracts import encode
    if context is None:return None
    matched=False
    for name,identity in identities.items():
        if not any(grant['source_ref']==limit['source_ref'] for grant in grants.get(name,())):continue
        matched=True
        if not _checked_frame_matches(context,name,identity,checks):return None
        origins=_source_originals(grants,name,limit['source_ref'])
        if not origins or any(not original or not _checked_frame_matches(context,source,original,checks)
                for source,original in origins.items()):return None
        key=encode(['source_upper_bound',context.session_id,name,identity,origins,limit['row_scope']])
        if key not in checks:
            checks[key]=all(context.workspace._publication_records_within(source,original,limit['row_scope']) is True
                for source,original in origins.items())
        if checks[key] is not True:return None
    return True if matched else None


def _python_input_within(product,target,row,identities,grants,limit,checks):
    """A sufficient records upper bound, not a Python business interpreter."""
    from data_agent.agent.context import get_current_context
    from .contracts import encode
    views=(product.get('details',{}) if product.get('action')=='run_python' else target).get('input_views')
    if not isinstance(views,dict) or set(views)!=set(identities):return False
    detail=row.get('_python_input_detail')
    names=[name for name in views if name==limit['source_ref'] or any(
        grant['source_ref']==limit['source_ref'] for grant in grants.get(name,()))]
    if detail:names=[name for name in names if name==detail[0]]
    if not names:return True
    grain='metadata' if detail else 'records'
    if grain not in limit['granularities']:return False
    context=get_current_context()
    for name in names:
        view=views[name]
        fields=([] if detail and detail[1]=='rows' else
            list(dict.fromkeys(scope['date_column'] for scope in view['row_scopes']))
                if detail and detail[1]=='row_scopes' else view['fields'])
        if limit['fields'] is not None:
            if not detail and not fields:return False
            origins=set()
            for field in fields:
                matches=[grant['_field_origins'][field] for grant in grants.get(name,())
                    if grant['source_ref']==limit['source_ref'] and field in grant['_field_origins']]
                if not matches:return False
                origins.update(origin for match in matches for origin in match)
            if not origins<=set(limit['fields']):return False
        if limit['row_scope'] is None:continue
        if context is None:return False
        identity=identities[name]
        if not _checked_frame_matches(context,name,identity,checks):return False
        scope_bounds=bool(detail and detail[1]=='row_scopes')
        origins=_source_originals(grants,name,limit['source_ref'])
        if not origins:return False
        direct=origins=={name:identity}
        dependencies=_native_record_dependencies(context,{name:identity},origins,checks)
        if dependencies is None:return False
        key=encode(['python',context.session_id,name,identity,view,origins,dependencies,limit['row_scope'],scope_bounds])
        if key not in checks:
            if not scope_bounds:
                checks[key]=context.workspace._publication_python_records_within(name,identity,view,limit['row_scope'],originals=origins)
            elif direct:
                checks[key]=context.workspace._publication_python_records_within(name,identity,view,limit['row_scope'],scope_bounds=True)
            elif not view['row_scopes']:
                # An empty endpoint list contains no child coordinate claim.
                checks[key]=context.workspace._publication_records_within(name,identity,limit['row_scope'],originals=origins)
            else:
                # Child scope endpoints are not original record timestamps.
                # Retain the existing complete-input sufficient bound; no
                # native row proof silently relabels those endpoint literals.
                checks[key]=all(context.workspace._publication_records_within(source,original,limit['row_scope']) is True
                    for source,original in origins.items())
                if checks[key]:checks[key]=context.workspace._publication_python_records_within(name,identity,view,limit['row_scope'],scope_bounds=True)
        if checks[key] is not True:return False
    return True


def disclosure_exclusions(scope, grants, authorization, rows, claims, artifacts, effects, *, row_checks=None):
    # A stand-alone guard rechecks physical identities even when a caller
    # reuses its path results. Composite qualification owns one local frame
    # map across its method members; neither map survives that invocation.
    row_checks={} if row_checks is None else row_checks
    own_frames='frame_identity_checks' not in row_checks
    if own_frames:row_checks['frame_identity_checks']={}
    try:
        return _disclosure_exclusions(scope,grants,authorization,rows,claims,artifacts,effects,row_checks=row_checks)
    finally:
        if own_frames:row_checks.pop('frame_identity_checks')


def _disclosure_exclusions(scope, grants, authorization, rows, claims, artifacts, effects, *, row_checks):
    """Mechanical output limits on proved product metadata, never read limits."""
    from .source_scope import row_scope_contains
    limits = {row['source_ref']:row for row in scope['output_limits']}
    if not limits: return set()
    products = {product['id']:product for product in [*claims,*artifacts,*effects]}
    by_product = {}
    for row in rows:
        for key in ('claim_ids','artifact_ids','effect_ids'):
            for ref in row.get(key, ()): by_product.setdefault(ref,[]).append(row)
    excluded = set()
    row_checks={} if row_checks is None else row_checks
    for ref, product in products.items():
        target = product.get('target', {})
        if not target and product.get('action')=='synthesize_time_series' and product.get('details',{}).get('synthesis_method'):
            target={'tool':'synthesize_time_series','parameters':product['arguments'],
                'synthesis_method':product['details']['synthesis_method'],
                'output_scope':{'fields':[],'granularity':'metadata','row_scope':None}}
        if target.get('tool') in {'read_file','list_files'}:
            # A file page/catalogue authenticates exact bytes/entries; it does
            # not supply a field/window/grain proof for a compound private
            # result or transcript. Keep those originals available internally.
            binding=product['basis_refs'][0]['file_binding']
            entries=([(binding['canonical_path'],binding['parameters']['file_sha256'])] if target['tool']=='read_file' else
                     [(entry['canonical_path'],entry['sha256']) for entry in product['value']])
            if not file_disclosure_allowed(scope,grants,authorization,entries,
                    granularity='records' if target['tool']=='read_file' else 'metadata'):excluded.add(ref)
            continue
        identities = {}
        for basis in product.get('basis_refs', ()):
            identities.update(basis['data_identities'])
        identities.update(target.get('data_identities',product.get('data_identities',{})))
        for row in by_product.get(ref,()): identities.update(row['data_identities'])
        selected = {grant['source_ref'] for name in identities for grant in grants.get(name, ())}
        selected.update(name for name in identities if name in limits)
        applicable = [limits[name] for name in selected if name in limits]
        if not applicable: continue
        descriptions = by_product.get(ref, ())
        if not descriptions:
            excluded.add(ref); continue
        for row in descriptions:
            tool = target.get('tool', product.get('action'))
            if tool=='run_python':
                try:
                    within=all(_python_input_within(product,target,row,identities,grants,limit,row_checks)
                        for limit in applicable)
                except (ValueError,TypeError,KeyError,OverflowError,AttributeError):within=False
                if not within:excluded.add(ref);break
                continue
            parameters = row.get('parameters', {})
            output=target.get('output_scope')
            grain = 'aggregate'
            if tool in {'preview_data','top_n','export_data','run_python'}:
                grain = 'records'
            elif row['kind']=='operation' or row.get('quantity') in {'metadata','schema'}:
                grain = 'metadata'
            elif row['kind']=='chart':
                output=target.get('chart_binding',{}).get('output_scope',{})
                grain=output.get('granularity','records')
            fields = set(row.get('metrics', ()))
            if target.get('metric'): fields.add(target['metric'])
            if output is not None:
                fields=set(output['fields'])
                grain=output['granularity']
            # Group labels are disclosed alongside the aggregate.
            fields.update(parameters.get('comparison_dimensions', ()))
            for limit in applicable:
                if (tool=='funnel_analysis' and target.get('funnel_method',{}).get('mode')=='rates'
                        and product.get('basis_refs',[{}])[0].get('result_path') in (['steps'],['dimension_funnels'])
                        and 'metadata' not in limit['granularities']):
                    # The original complete rate table also contains per-column
                    # effective/missing/source counts. Keep the complete table;
                    # do not silently crop its diagnostics or call them rates.
                    excluded.add(ref);break
                source_names=None;limit_fields=fields
                if tool=='synthesize_time_series' and target.get('synthesis_method'):
                    scoped_row=dict(row,_source_result_path=row.get('_source_result_path',_synthesis_default_path(product)))
                    limit_fields,source_names=_synthesis_limit_fields(target,scoped_row,identities,grants,limit)
                    if limit_fields is None:excluded.add(ref);break
                    if not source_names:continue  # this detail has no member from that source
                if grain not in limit['granularities']:
                    excluded.add(ref); break
                if limit['fields'] is not None:
                    if row['kind']=='chart' and not limit_fields:
                        excluded.add(ref); break
                    origins=set()
                    unresolved=False
                    for field in limit_fields:
                        found=False
                        for dataset in source_names if source_names is not None else identities:
                            for grant in grants.get(dataset,()):
                                if grant['source_ref']==limit['source_ref'] and field in grant['_field_origins']:
                                    origins.update(grant['_field_origins'][field]);found=True
                        if not found: unresolved=True
                    if grain=='records' and not limit_fields or unresolved or not origins<=set(limit['fields']):
                        excluded.add(ref); break
                if limit['row_scope'] is not None:
                    if source_names is not None:
                        from data_agent.agent.context import get_current_context
                        try:within=_synthesis_product_rows_within(get_current_context(),product,target,row,identities,source_names,limit['row_scope'],row_checks,grants=grants,source_ref=limit['source_ref'])
                        except (ValueError,TypeError,KeyError,OverflowError,AttributeError):within=None
                        if within is not True:excluded.add(ref);break
                        continue
                    if tool=='forecast' and target.get('forecast_method'):
                        from data_agent.agent.context import get_current_context
                        try:within=_forecast_product_rows_within(get_current_context(),product,target,row,identities,limit['row_scope'],row_checks,grants=grants,source_ref=limit['source_ref'])
                        except (ValueError,TypeError,KeyError,OverflowError,AttributeError):within=None
                        if within is not True:excluded.add(ref);break
                        continue
                    if (output is not None and output['row_scope'] is None
                            and (tool in {'export_data','clean_data','apply_type_conversion','transform_data','describe_dataset','curve_fitting','contribute_decomposition','top_n','segmentation_analysis','cohort_analysis','analyze_time_series','attribution_analysis','funnel_analysis','ab_test'} or row['kind']=='chart')):
                        # A verified complete source is an upper bound on the
                        # plotted rows/aggregates. Do not invent a parameter
                        # window or pick a date column when none was selected.
                        from data_agent.agent.context import get_current_context
                        context=get_current_context()
                        name=target.get('dataset')
                        try:
                            within=_source_records_upper_bound(context,identities,grants,limit,row_checks)
                        except (ValueError,TypeError,KeyError,OverflowError,AttributeError):within=None
                        # The original curve selector and each real native
                        # transform resolve parent positions. Inclusion is
                        # checked on the original source clock, not child labels.
                        originals=_source_originals(grants,name,limit['source_ref'])
                        if within is not True and originals:
                            try:within=_curve_product_rows_within(context,product,target,row,identities,limit['row_scope'],row_checks,originals=originals)
                            except (ValueError,TypeError,KeyError,OverflowError,AttributeError):within=None
                        if within is not True and row['kind']=='chart':
                            # Every actual plotted record is a subset of the
                            # verified full child frame. Its native parent
                            # rows give a sufficient bound without treating
                            # derived date labels as original instants.
                            try:
                                relevant={dataset:value for dataset,value in identities.items()
                                    if any(grant['source_ref']==limit['source_ref'] for grant in grants.get(dataset,()))}
                                origins={dataset:_source_originals(grants,dataset,limit['source_ref']) for dataset in relevant}
                                within=bool(relevant) and all(origins.values()) and all(context.workspace._publication_records_within(dataset,value,limit['row_scope'],
                                    originals=origins[dataset]) is True for dataset,value in relevant.items())
                            except (AssertionError,ValueError,TypeError,KeyError,OverflowError,AttributeError,OSError):within=None
                        if within is not True:excluded.add(ref);break
                        continue
                    actual = {key:value for key,value in parameters.items()
                        if key in {'start_date','end_date','period_a','period_b','filters'}}
                    if output is not None: actual=output['row_scope']
                    elif parameters.get('comparison_date_col'): actual['filters']={'date_column':parameters['comparison_date_col']}
                    reference=output.get('reference_date') if output is not None else None
                    if not actual or not row_scope_contains(limit['row_scope'],actual,reference_date=reference):
                        excluded.add(ref); break
            if ref in excluded: break
    return excluded
