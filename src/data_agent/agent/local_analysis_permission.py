"""Host permission for bounded analysis of this request's verified uploads."""
from importlib.resources import files
import json

from data_agent.agent.publication.contracts import ContractError, digest
from data_agent.agent.request_requirements import analysis_obligation_sources, _restricted, _confirmed_restriction_deliveries, request_analysis_delivery_bindings, upload_input_requested, withdrawal_directive

_PREVIEW_APPROVALS = json.loads(files(__package__).joinpath('approved_preview_scope.json').read_text(encoding='utf-8'))


def approved_preview_scope(root):
    """Resolve a named grant's request identity; permission is checked on dispatch."""
    uploads = root.get('request_upload_sources', {})
    for approval in _PREVIEW_APPROVALS:
        source = approval['source']
        name, filename = source['dataset'], source['filename']
        if set(uploads) != {name} or uploads[name]['filename'] != filename:
            continue
        original = root['original_text'].strip().replace('\r\n', '\n').removesuffix('\n分析文件: ' + filename)
        if digest(original) == approval['request_sha256']:
            return approval
    return None


def approved_preview_reservation(loop, root, arguments, approval):
    """Check the approved scope against the actual request, ticket and bytes."""
    from data_agent.session.uploads import current_request_uploads, resolve_upload_source_reference

    expected = approval['source']
    name = expected['dataset']
    request_id = root['source_message_ref']
    uploads = current_request_uploads(loop, request_id).get('uploads', [])
    ticket = root.get('request_upload_sources', {}).get(name, {})
    identity = ticket.get('identity')
    rows = arguments.get('n') if isinstance(arguments, dict) else None
    if (type(rows) is not int or not 1 <= rows <= approval['max_rows'] or arguments.get('name') != name
            or not identity or identity.get('role') != 'analysis'
            or approval['requires_registration'] and analysis_obligation_sources(root).get(name) != identity
            or root.get('business_requirement_id') and root.get('source_data_identities', {}).get(name) != identity
            or len(uploads) != 1 or any(uploads[0].get(key) != value for key, value in expected.items())
            or _owned_uploads.verified_upload_sources(loop, uploads).get(name) != identity
            or set(loop.context.workspace._native_input_schema(name) or {}) != set(approval['columns'])):
        deny_action()
    resolve_upload_source_reference(loop.context, uploads[0]['upload_id'])
    if approval['requires_registration']:
        from data_agent.agent.operation_effects import resolve_operation_effect

        registered = [r for r in loop.context.analysis_state.tool_receipts
                      if r['tool_name'] == 'start_analysis' and r.get('request_requirement_id') == root['id']
                      and r.get('arguments', {}).get('datasets') == [name]]
        if len(registered) != 1:
            deny_action()
        effect = resolve_operation_effect(session_id=loop.session_id, receipt_id=registered[0]['id'])
        if (not effect or effect['object']['identity'].get('business_requirement_id') != root['id']
                or effect['details'].get('source_message_ref') != request_id
                or root.get('source_data_identities') != {name: identity}):
            deny_action()
    if any(r.get('source_message_ref') != request_id
           and r.get('request_upload_sources', {}).get(name, {}).get('identity', {}).get('source_origins')
           == identity['source_origins'] for r in loop.context.analysis_state.answer_requirements):
        deny_action()
    marker = _approved_preview_marker(loop.session_id, approval, uploads[0]['upload_id'])
    if marker.exists():
        deny_action()
    return marker, identity


def _approved_preview_marker(session_id, approval, upload_id):
    from data_agent.session.history import _session_dir

    token = digest(upload_id).removeprefix('sha256:')
    return _session_dir(session_id) / 'tool_outputs' / (approval['marker_prefix'] + token + '.json')


def approved_preview_completed(loop, root, approval):
    """Release the existing C14 only after the bounded preview actually closed."""
    from data_agent.session.uploads import current_request_uploads
    from data_agent.agent.publication.facts import load_receipt_result

    dataset = approval['source']['dataset']
    identity = analysis_obligation_sources(root).get(dataset)
    request_id = root['source_message_ref']
    uploads = current_request_uploads(loop, request_id).get('uploads', [])
    if (not identity or len(uploads) != 1
            or not loop.context.workspace._receipt_identity_matches(dataset, identity)):
        return False
    receipts = [r for r in loop.context.analysis_state.tool_receipts
                if r.get('request_requirement_id') == root['id'] and r['tool_name'] == 'preview_data'
                and r.get('exploration_only') and r.get('data_identities') == {dataset: identity}]
    if len(receipts) != 1:
        return False
    receipt, = receipts
    rows = receipt.get('arguments', {}).get('n')
    if type(rows) is not int or not 1 <= rows <= approval['max_rows']:
        return False
    try:
        marker = _approved_preview_marker(loop.session_id, approval, uploads[0]['upload_id'])
        if json.loads(marker.read_bytes()) != {'request_id': request_id, 'source': identity,
                                               'name': dataset, 'n': rows, 'columns': approval['columns']}:
            return False
        _, _, result, binding = load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])
        data = result.get('data', ())
        return (binding.get('data_identities') == {dataset: identity} and result.get('dataset') == dataset
                and result.get('columns') == approval['columns'] and result.get('rows') == len(data) <= rows
                and result.get('observation', {}).get('requested_rows') == rows
                and result.get('observation', {}).get('preview_limit') == approval['max_rows'])
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        return False


def bound_analysis_sources(root):
    """Only independently verified whole-source actions get local permission."""
    return {name: identity for name, identity in analysis_obligation_sources(root).items()
            if any(not _restricted(m) for m in root['local_analysis_binding'][name]['measurements'])}


def scoped_measurements(loop, root, dataset, parameters):
    measures = root['local_analysis_binding'][dataset]['measurements']
    accepted = [measure for measure in measures if measure.get('parameters') == parameters]
    pending = [measure for measure in measures if _restricted(measure) and 'parameters' not in measure]
    if pending:
        current = _effective_requirement(loop, root)
        confirmed = {need for measure in pending
                     for need in _confirmed_restriction_deliveries(current, dataset, measure, parameters)}
        accepted.extend(d['scope'] for d in current.get('necessary_deliveries', []) if d['id'] in confirmed)
    return accepted


def _effective_requirement(loop, root):
    from data_agent.agent.request_requirements import load_confirmed_scope_requirements
    from data_agent.session.history import load_canonical_history
    return next(req for req in load_confirmed_scope_requirements(
        loop.context.analysis_state, load_canonical_history(loop.session_id)) if req['id'] == root['id'])


def scoped_child_permission(loop, root, name, arguments):
    """An actual same-request filter may supply only the bound child measurement."""
    if name != 'describe_dataset' or not isinstance(arguments, dict) or not isinstance(arguments.get('name'), str):
        return None
    bound = analysis_obligation_sources(root)
    restricted = {dataset for dataset in bound
                  if any(_restricted(m) for m in root['local_analysis_binding'][dataset]['measurements'])}
    if not restricted:
        return None
    child = arguments['name']
    identity = loop.context.workspace._publication_data_identity(child)
    ancestors = set((identity or {}).get('ancestor_version_ids', []))
    parents = {dataset for dataset in restricted if bound[dataset].get('version_id') in ancestors}
    if not parents:
        return None
    from data_agent.agent.publication.source_archives import verified_filter_scope
    _, proof = verified_filter_scope(loop.context, child, [root['id']], request_requirement_id=root['id'])
    if (proof is None or parents != {proof['source_dataset']}
            or bound[proof['source_dataset']] != proof['source_data_identity']):
        return False
    return _measurement_arguments(arguments, scoped_measurements(loop, root, proof['source_dataset'], proof['parameters']))


def _upload_origins(uploads):
    return {origin['source_id']: name for name, ticket in uploads.items()
            for origin in ticket['identity'].get('source_origins', ()) if origin.get('source_id')}


def _source_tickets(identity, origins):
    return {origins[oid] for origin in identity.get('source_origins', ())
            if (oid := origin.get('source_id')) in origins}


def _requested_load(root, name, tickets):
    return tickets and all(upload_input_requested(root, ticket, 'load_data', name) for ticket in tickets)


def check_scoped_analysis_proposal(loop, root, name, arguments, replacement, *, child_permission=None,
                                   staged_inputs=(), authorized_sources=None, planned_sources=()):
    """Check the actual inputs even when C14 grants the tool slot."""
    if not isinstance(arguments, dict):
        return
    original = analysis_obligation_sources(root)
    uploads = root.get('request_upload_sources', {})
    identities = loop.context.workspace._publication_source_identities() if uploads else {}
    from data_agent.agent.execution_scope import dataset_arguments_for_tool
    from data_agent.agent.operation_effects import INPUT_OPERATIONS, operation_sources
    from data_agent.agent.request_context import _without_upload_footer
    from data_agent.agent.request_requirements import _analysis_source_excluded, _named_upload_alias_clauses
    from data_agent.tools.registry import registry
    if name not in INPUT_OPERATIONS:
        tool=registry.get(name)
        if tool is not None and not tool.argument_errors(arguments):
            effective=tool.effective_arguments(arguments)
            try:
                reads=set(dataset_arguments_for_tool(registry,name,effective))
                reads.update(operation_sources(name,effective))
            except (ValueError,KeyError,TypeError) as exc:
                raise ContractError('invalid_tool_arguments','实际输入来源参数不合法。',
                    fault_scope='call',recoverability='correct_proposal') from exc
            if name=='start_analysis':reads.update(effective['datasets'])
            if name=='ask_user_question':
                from data_agent.agent.publication.contracts import strict_loads,encode
                # Decode only the two declared structured inputs, into a local
                # copy. The actual action and its original wire stay unchanged.
                structured=dict(arguments)
                for key in ('measurement_mapping','necessary_scope'):
                    value=structured.get(key)
                    if isinstance(value,str) and value:
                        try:structured[key]=strict_loads(value)
                        except ContractError as exc:
                            raise ContractError(exc.code,str(exc),path=[key,*exc.path],
                                fault_scope='call',recoverability='correct_proposal') from exc
                        if not isinstance(structured[key],dict):
                            raise ContractError('invalid_tool_arguments','确认提议必须是JSON对象。',
                                path=[key],fault_scope='call',recoverability='correct_proposal')
                errors=tool.argument_errors(structured)
                if errors:
                    raise ContractError('invalid_tool_arguments',encode(errors),path=errors[0]['path'],
                        fault_scope='call',recoverability='correct_proposal')
                mapping=structured.get('measurement_mapping')
                if isinstance(mapping,dict):reads.add(mapping['dataset'])
                necessary=structured.get('necessary_scope')
                if isinstance(necessary,dict):
                    scopes=[]
                    for choice in necessary.get('choices',[necessary]):
                        for result in choice.get('results',()):
                            scopes.append(result['scope'])
                            if 'replaces' in result:scopes.append(result['replaces']['scope'])
                    for amendment in necessary.get('amendments',()):
                        scopes.append(amendment['before'])
                        scopes.extend(result['scope'] for result in amendment['after'])
                    for scope in scopes:reads.update(scope.get('datasets',()))
            request_text=_without_upload_footer(root['original_text'],uploads)
            aliases=_named_upload_alias_clauses(request_text,uploads)
            # An allowed input operation proves no analysis permission. Keep
            # the original veto even when registration yielded an open binding
            # and C14 selected the tool. This precedes declarers and raw reads.
            if any(_analysis_source_excluded(request_text,dataset,uploads,aliases,
                    identity=identities.get(dataset)) for dataset in reads):
                deny_action()
    origins = _upload_origins(uploads)
    input_tickets = {dataset: tickets for dataset, identity in identities.items()
                     if (tickets := _source_tickets(identity, origins))}
    if name in {'load_data', 'reload_data', 'read_file'} and origins:
        from data_agent.agent.context import use_agent_context
        from data_agent.tools.data_io import _resolve_source
        from data_agent.tools.file_ops import _safe_path
        argument = arguments.get('path' if name == 'read_file' else 'source')
        try:
            with use_agent_context(loop.context):
                path = (_safe_path if name == 'read_file' else _resolve_source)(argument).resolve()
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            path = None
        dataset = origins.get(digest(str(path))) if path else None
        if dataset and not upload_input_requested(root, dataset, name, arguments.get('name', 'main')):
            from data_agent.session.uploads import confirmed_upload_input
            if not confirmed_upload_input(loop.context, dataset, arguments.get('name'), action=name):
                deny_action()
        if (name == 'load_data' and dataset and isinstance(arguments.get('name'), str)
                and arguments['name'] != dataset
                and arguments['name'] in (loop.context.workspace.list_datasets() or {})):
            # A positional alias may only introduce this ticket's own name; it
            # never re-labels or overwrites an object that already exists.
            deny_action()
    unauthorized = {dataset for dataset, tickets in input_tickets.items()
                    if dataset not in original and dataset not in replacement and dataset not in staged_inputs
                    and not _requested_load(root, dataset, tickets)}
    # These identities come from the C14 owner's verified, ordered receipt
    # effects. Inventory or a proposed output name alone cannot supply them.
    produced = {n: i for n, i in (authorized_sources or {}).items()
                if loop.context.workspace._receipt_identity_matches(n, i)}
    unauthorized.difference_update(produced)
    if uploads and name in {'start_analysis', 'describe_dataset'}:
        names = (set(arguments.get('datasets', ())) if name == 'start_analysis'
                 else {arguments.get('name')})
        affected = unauthorized if name == 'start_analysis' else input_tickets.keys() - original.keys()
        if names.intersection(affected):
            effective = _effective_requirement(loop, root)
            required = effective.get('confirmed_necessary_scope', {}).get('results', [])
            confirmed = effective.get('source_data_identities', {})
            if name == 'start_analysis' and names == confirmed.keys() and required:
                unauthorized.difference_update(n for n in names if confirmed[n] == identities.get(n))
            elif name == 'describe_dataset' and (dataset := arguments.get('name')) in confirmed:
                scopes = [r['scope'] for r in required if r['scope'].get('datasets') == [dataset]
                          and r['scope'].get('quantity') in {'sum', 'rows'} and not r['scope'].get('parameters')]
                if (confirmed[dataset] == identities.get(dataset) and not arguments.get('source_unit_columns')
                        and _measurement_arguments(arguments, [dict(s, metrics=s.get('metrics', [])) for s in scopes])):
                    unauthorized.discard(dataset)
                elif scopes:
                    deny_action()
    if name == 'start_analysis' and (unauthorized.intersection(arguments.get('datasets', ()))
            or original and set(arguments.get('datasets', ())) != original.keys()):
        deny_action()
    if name == 'replace_current_analysis_source' and arguments.get('replacement') in unauthorized:
        from data_agent.session.uploads import confirmed_upload_input
        target = arguments.get('replacement')
        if not all(upload_input_requested(root, ticket, 'reload_data', target)
                   or confirmed_upload_input(loop.context, ticket, arguments.get('data'), action=name)
                   for ticket in input_tickets[target]):
            deny_action()
    if name in {'start_analysis', 'continue_analysis', 'withdraw_current_analysis',
                'replace_current_analysis_source'}:
        return
    sources, bindings = request_analysis_delivery_bindings(root)
    sources = {**sources, **produced}
    dataset = arguments.get('data' if name == 'create_chart' else 'name')
    if (name in {'describe_dataset', 'compare_periods', 'create_chart'} and isinstance(dataset, str)
            and dataset in original
            and root.get('business_requirement_id') != root['id']
            and not (name == 'describe_dataset' and original[dataset] == replacement.get(dataset)
                     and committed_replacement_effect(loop, root, dataset))):
        raise ContractError('business_binding_required', '该来源须先完成本轮登记，再派发实际计算或制图。',
                            fault_scope='call', recoverability='correct_proposal')
    historical = root.get('business_continuation', {}).get('measurement_binding', {}).get('bindings', {})
    restricted = {dataset for dataset, binding in bindings.items()
                  if dataset in historical or any(_restricted(m) for m in binding['measurements'])}
    scoped = restricted or any(binding['measurements'] for binding in bindings.values())
    if not scoped and not unauthorized:
        return
    tool = registry.get(name)
    if tool is None or tool.argument_errors(arguments):
        return
    inputs = set(dataset_arguments_for_tool(registry, name, arguments))
    # A declarer reads actual columns/products. A future dependency can be
    # proposed to C14 before those exist; dispatch runs this same guard again
    # without prospective names and requires the real producer declaration.
    declarations = (tool.declare(loop.context, arguments)
                    if tool.declare and not inputs.intersection(planned_sources) else [])
    inputs.update(dataset for declaration in declarations for dataset in declaration['scope'].get('datasets', []))
    # Prospective names only permit submitting an exact dependent action to
    # C14. Dispatch supplies no planned_sources and requires actual effects.
    if child_permission is not True and (inputs & unauthorized or scoped and inputs - sources.keys() - set(planned_sources)):
        deny_action()
    if any(not loop.context.workspace._receipt_identity_matches(dataset, sources[dataset])
           for dataset in inputs & sources.keys()):
        deny_action()
    if name == 'describe_dataset' and (dataset := arguments.get('name')) in original.keys() - restricted:
        measures = bindings[dataset]['measurements']
        if measures and not _measurement_arguments(arguments, measures):
            deny_action()
    for dataset in inputs & restricted:
        measures = bindings[dataset]['measurements']
        if name == 'describe_dataset' and _measurement_arguments(
                arguments, [m for m in measures if not _restricted(m)]):
            continue
        if dataset not in historical and name == 'transform_data' and arguments.get('name') == dataset:
            from data_agent.tools.data_transform import literal_date_filter_scope
            actual = literal_date_filter_scope(arguments)
            if actual and scoped_measurements(loop, root, dataset, actual['parameters']):
                continue
        deny_action()


def authorized_request_inputs(loop, root):
    """Ticket-verified sources this request may read without a bound
    obligation: explicit input operations and the committed replacement."""
    uploads = root.get('request_upload_sources', {})
    if not uploads:
        return {}
    replacement = replacement_analysis_sources(loop, root)
    origins = _upload_origins(uploads)
    inputs = {dataset: ticket['identity'] for dataset, ticket in uploads.items()
              if dataset in replacement or _requested_load(root, dataset, _source_tickets(ticket['identity'], origins))}
    # Registration preserves the actual alias of an explicitly requested load.
    # A ticket's filename-derived dataset is not necessarily that alias.
    for dataset, identity in root.get('source_data_identities', {}).items():
        if (any(identity == ticket['identity'] for ticket in uploads.values())
                and _requested_load(root, dataset, _source_tickets(identity, origins))):
            inputs[dataset] = identity
    return inputs


def current_analysis_sources(loop, bound):
    """Compare the original host binding without consulting model visibility."""
    workspace = loop.context.workspace
    return {name: identity for name, identity in bound.items()
            if workspace._receipt_identity_matches(name, identity)}


def awaiting_explicit_scope_selection(loop, root):
    from data_agent.agent.confirmation.runtime import necessary_scope_pending

    return necessary_scope_pending(loop, root)


def local_upload_load_allowed(loop, root, arguments):
    """Loading this request's own named ticket needs no model permission."""
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.data_io import _resolve_source
    from data_agent.tools.registry import registry

    try:
        with use_agent_context(loop.context):
            path = _resolve_source(arguments.get('source')).resolve()
        alias = registry.get('load_data').effective_arguments(arguments)['name']
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    dataset = _upload_origins(root.get('request_upload_sources', {})).get(digest(str(path)))
    if not dataset or not isinstance(alias, str):
        return False
    if not upload_input_requested(root, dataset, 'load_data', alias):
        return False
    # A positional alias may only introduce this ticket; it never re-labels an
    # object that already exists.
    return alias == dataset or alias not in (loop.context.workspace.list_datasets() or {})


def recorded_local_input_allowed(loop, root, receipt):
    """Recheck an existing local load grant at its actual pre-write boundary."""
    if receipt.get('tool_name') != 'load_data':
        return False
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.data_io import _resolve_source
    from data_agent.tools.registry import registry
    arguments = receipt.get('arguments') or {}
    try:
        with use_agent_context(loop.context):
            path = _resolve_source(arguments.get('source')).resolve()
        alias = registry.get('load_data').effective_arguments(arguments)['name']
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    dataset = _upload_origins(root.get('request_upload_sources', {})).get(digest(str(path)))
    binding = receipt.get('operation_binding') or {}
    origins = [origin for origin in root.get('request_upload_sources', {}).get(dataset, {}).get('identity', {}).get('source_origins', ())
               if origin.get('source_id') == digest(str(path))]
    return bool(dataset and isinstance(alias, str)
                and len(origins) == 1
                and binding.get('input_file') == {'source_id': origins[0]['source_id'],
                                                 'sha256': origins[0]['file_sha256']}
                and upload_input_requested(root, dataset, 'load_data', alias)
                and (alias == dataset or not binding.get('target_before')))


def current_request_local_permission(loop, root, name, arguments, sources, replaced):
    """The same named local rule for collecting proposals and dispatching them."""
    if name == 'tool_search':
        return True  # Registry discovery returns metadata without reading data.
    if name in {'ask_user_question', 'compare_periods'}:
        # Recheck the committed version after scope validation reads tool declarations.
        replaced = current_analysis_sources(loop, replaced)
    return (bool(replaced) and name == 'ask_user_question'
            and isinstance(arguments, dict) and bool(arguments.get('necessary_scope'))
        or local_registration_allowed(loop, root, name, arguments, sources)
        or name == 'load_data' and isinstance(arguments, dict)
            and local_upload_load_allowed(loop, root, arguments)
        or local_action_allowed(loop, root, name, arguments, sources, replaced))


def _text_unit_columns(loop, name):
    from pandas.api.types import is_string_dtype
    schema = loop.context.workspace._native_input_schema(name) or {}
    return {column for column, dtype in schema.items() if is_string_dtype(dtype) or dtype == 'category'}


def project_analysis_tools(loop, tools, sources):
    """Show one canonical proposal shape while preserving native tool contracts."""
    current = current_analysis_sources(loop, sources)
    unit_columns = sorted({col for name in current for col in _text_unit_columns(loop, name)})
    for tool in tools:
        parameters = tool['parameters']['properties']
        if tool['name'] not in {'describe_dataset', 'compare_periods'}:
            continue
        if tool['name'] == 'compare_periods':
            parameters['metrics'].update(type='array',
                description='实际 JSON 数组。原列用名称，窗口比率用 {name,formula} 节点。')
            parameters['metric_formulas']['description'] = '可选独立比率定义，别名仍须选入 metrics 数组。'
        if unit_columns:
            units = parameters['source_unit_columns']
            units['description'] = ('只有明确知道实际文本列承载所选指标的单位时才填写。'
                                    '不能把数值列或普通维度当单位，未声明单位就省略本项。')
            units['additionalProperties']['enum'] = unit_columns
        else:
            parameters.pop('source_unit_columns', None)


def check_unit_proposal(loop, name, arguments):
    if name not in {'describe_dataset', 'compare_periods'} or not arguments.get('source_unit_columns'):
        return
    mapping = arguments['source_unit_columns']
    choices = _text_unit_columns(loop, arguments['name'])
    if not isinstance(mapping, dict) or any(not isinstance(col, str) or col not in choices for col in mapping.values()):
        raise ContractError('source_unit_column_type',
            '源单位必须来自当前真实文本列。单位未声明时省略 source_unit_columns。',
            path=['source_unit_columns'], fault_scope='call', recoverability='correct_proposal')


def committed_replacement_effect(loop, root, dataset):
    """Require the original replacement operation and its verified receipt."""
    from data_agent.agent.operation_effects import resolve_operation_effect

    action = root.get('business_request', {})
    arguments = action.get('arguments', {})
    if (action.get('action') != 'replace_current_analysis_source'
            or arguments.get('replacement') != dataset):
        return False
    receipts = [r for r in loop.context.analysis_state.tool_receipts
                if r.get('request_requirement_id') == root['id']
                and r['tool_name'] == action['action'] and r.get('arguments') == arguments]
    if len(receipts) != 1:
        return False
    effect = resolve_operation_effect(session_id=loop.session_id, receipt_id=receipts[0]['id'])
    return bool(effect and effect['details']['source_message_ref'] == root['source_message_ref']
                and effect['object']['identity']['business_requirement_id'] == action['owner_id'])


def replacement_analysis_sources(loop, root):
    """Current attachment assigned by this request's committed source transaction."""
    from data_agent.agent.request_requirements import request_business_owners
    uploads = root.get('request_upload_sources', {})
    if not uploads:
        return {}
    owners = request_business_owners(loop.context.analysis_state, root)
    bound = {}
    for owner in owners.values():
        for change in owner.get('business_changes', ()):
            if change['operation'] != 'replace_source' or change['source_message_ref'] != root['source_message_ref']:
                continue
            name, identity = change['replacement'], change['new_identity']
            if (any(ticket['identity'].get('source_origins') == identity.get('source_origins')
                    for ticket in uploads.values())
                    and owner['source_data_identities'].get(name) == identity):
                bound[name] = identity
    return current_analysis_sources(loop, bound)


def staged_replacement_input(loop, root, history, arguments):
    """Identify a verified upload already present for C14 input binding."""
    from data_agent.agent.publication.answer_source import business_task_binding
    from data_agent.agent.request_requirements import selected_business_task

    old, new = arguments['data'], arguments['replacement']
    ticket = root.get('request_upload_sources', {}).get(new)
    if (old == new or not ticket or not upload_input_requested(root, new, 'reload_data', old)
            or not loop.context.workspace._receipt_identity_matches(new, ticket['identity'])):
        return None
    binding = business_task_binding(loop.context, data=old, history=history)
    owner, _ = selected_business_task(root, binding)
    return new if owner else None


def require_current_formula_source(loop, dataset):
    """Keep a formula card behind its requested source change."""
    from data_agent.agent.request_context import current_request_root

    if not isinstance(dataset, str):
        return
    state = loop.context.analysis_state
    root = current_request_root(state, loop.messages)
    if not root or not any(upload_input_requested(root, ticket, 'reload_data', dataset)
                           for ticket in root.get('request_upload_sources', {})):
        return
    if (any(r.get('request_root') and r.get('business_requirement_id') == r['id']
            and r['id'] != root['id'] and r.get('lifecycle_status') == 'active'
            and dataset in r.get('source_data_identities', {}) for r in state.answer_requirements)
            and dataset not in replacement_analysis_sources(loop, root)):
        raise ContractError('source_replacement_pending',
            '本轮要求先换源。确认账面公式前请完成当前对象的实际换版。',
            fault_scope='call', recoverability='correct_proposal')


def local_action_allowed(loop, root, name, args, sources, replaced):
    """Check actual arguments against the original or user-confirmed delivery."""
    if name == 'withdraw_current_analysis':
        scope = args.get('scope') if isinstance(args, dict) else None
        if withdrawal_directive(root, scope) is not True:
            return False
        from data_agent.agent.publication.answer_source import business_task_binding
        from data_agent.agent.request_requirements import selected_business_task, analysis_obligation_sources
        state = loop.context.analysis_state
        owner_id, _ = selected_business_task(root, business_task_binding(loop.context))
        if owner_id is None:
            return False
        owner = next(r for r in state.answer_requirements if r['id'] == owner_id)
        target = scope['datasets'][0]
        if target not in analysis_obligation_sources(owner):
            return False
        identity = owner.get('source_data_identities', {}).get(target)
        if not identity or not loop.context.workspace._receipt_identity_matches(target, identity):
            return False
        measures = (owner.get('local_analysis_binding') or {}).get(target, {}).get('measurements', [])
        return any(not _restricted(measure) and measure['quantity'] == scope['quantity']
                   and measure['metrics'] == scope.get('metrics', []) for measure in measures)
    dataset = args.get('name') if isinstance(args, dict) else None
    if not isinstance(dataset, str):
        return False
    if name == 'describe_dataset':
        continuation = root.get('business_continuation', {})
        binding = continuation.get('measurement_binding', {})
        identity = binding.get('source_data_identities', {}).get(dataset)
        if (identity and continuation.get('source_message_ref') == root['source_message_ref']
                and not args.get('source_unit_columns')
                and loop.context.workspace._receipt_identity_matches(dataset, identity)):
            from data_agent.agent.request_requirements import request_business_owners
            owner = request_business_owners(loop.context.analysis_state, root).get(continuation['owner_id'])
            if owner and owner['source_data_identities'].get(dataset) == identity:
                return _measurement_arguments(args, [m for m in binding['bindings'][dataset]['measurements']
                                                     if not _restricted(m)])
        if dataset in sources and _measurement_arguments(args, [m for m in
                root['local_analysis_binding'][dataset]['measurements'] if not _restricted(m)]) and not args.get('source_unit_columns'):
            return True
        if (args.get('source_unit_columns') or not root.get('business_requirement_id')
                or root.get('request_upload_sources') and dataset not in sources):
            return False
        count = args.get('record_count') is True
        columns = args.get('sum_columns') or []
        if count == bool(columns):
            return False
        identity = loop.context.workspace._publication_data_identity(dataset)
        expected = {'datasets': [dataset], 'quantity': 'rows' if count else 'sum'}
        if columns:
            expected['metrics'] = columns
    elif name == 'compare_periods' and dataset in replaced:
        expected = _confirmed_comparison_scope(loop, dataset, args)
        if not expected:
            return False
        identity = replaced[dataset]
    else:
        return False
    current = _effective_requirement(loop, root)
    return (identity and current.get('source_data_identities', {}).get(dataset) == identity
            and any(d['scope'] == expected
                    for d in current.get('confirmed_necessary_scope', {}).get('results', [])))


def _confirmed_comparison_scope(loop, dataset, args):
    from pandas.api.types import is_datetime64_any_dtype
    from data_agent.tools.eda import comparison_deliveries

    if not all(args.get(key) for key in ('metrics', 'period_a', 'period_b', 'date_col')):
        return None
    scope = comparison_deliveries(loop.context, args)[0]['scope']
    params = scope['parameters']
    date_col = params['comparison_date_col']
    schema = loop.context.workspace._native_input_schema(dataset)
    if ({name for name, dtype in schema.items() if is_datetime64_any_dtype(dtype)} != {date_col}
            or params['comparison_dimensions'] or params['comparison_formulas']
            or args.get('source_unit_columns') or args.get('formula_unit_columns')):
        return None
    return {'datasets':[dataset], 'quantity':'difference', 'metrics':scope['metrics'],
            'parameters':{key:params[key] for key in ('period_a', 'period_b')}}


def request_loaded_sources(loop, root):
    """Datasets actually loaded from this request's verified upload tickets."""
    from data_agent.agent.request_requirements import _positional_alias_binding
    from data_agent.agent.request_context import _without_upload_footer

    uploads = root.get('request_upload_sources', {})
    if not uploads:
        return set()
    origins = _upload_origins(uploads)
    binding = _positional_alias_binding(_without_upload_footer(root['original_text'], uploads), uploads)
    allowed = set(binding) if binding else set(uploads)
    return {dataset for dataset, identity in
            (loop.context.workspace._publication_source_identities() or {}).items()
            if dataset in allowed and (tickets := _source_tickets(identity, origins))
            and all(upload_input_requested(root, ticket, 'load_data', dataset) for ticket in tickets)}


def _record_only_question_arguments(arguments):
    """The approved ordinary clarification cannot carry a state/data action."""
    if (not isinstance(arguments, dict) or any(arguments.get(key) for key in
            ('necessary_scope', 'measurement_mapping', 'upload_object_binding'))):
        return False
    updates = arguments.get('state_updates')
    if isinstance(updates, str):
        try:
            updates = json.loads(updates) if updates.strip() else {}
        except ValueError:
            return False
    # The existing grouped producer copies only presentation fields from a
    # child; state/actions come exclusively from these actual parent arguments.
    return updates is None or isinstance(updates, dict) and not updates


def local_registration_allowed(loop, root, name, arguments, sources):
    """Register source metadata or invoke the existing host-owned object card."""
    if name == 'ask_user_question' and _record_only_question_arguments(arguments):
        return True
    if name == 'ask_user_question' and isinstance(arguments, dict) and arguments.get('necessary_scope'):
        if not root.get('request_upload_sources') or analysis_obligation_sources(root):
            return True
        registered = root.get('source_data_identities', {})
        return (root.get('business_requirement_id') == root['id'] and bool(registered)
                and set(registered) == request_loaded_sources(loop, root)
                and current_analysis_sources(loop, registered) == registered)
    if (name == 'ask_user_question' and root.get('request_upload_sources')
            and isinstance(arguments, dict) and arguments.keys() == {'upload_object_binding'}):
        # The card builder verifies the actual frame, all options and ticket
        # versions. Its record-only selection cannot run an action.
        return bool(arguments['upload_object_binding'])
    if name != 'start_analysis' or not isinstance(arguments, dict):
        return False
    datasets = arguments.get('datasets')
    if not isinstance(datasets, list):
        return False
    if sources:
        return set(datasets) == set(sources)
    # Before registration the only local sources are this request's tickets
    # that were already loaded; the proposal may not name anything else.
    loaded = request_loaded_sources(loop, root)
    return bool(loaded) and set(datasets) == loaded


def _measurement_arguments(args, measures):
    # describe_dataset computes both sum and mean for each explicitly selected column.
    columns = {metric for measure in measures if measure['quantity'] in {'sum', 'mean'} for metric in measure['metrics']}
    requested = args.get('sum_columns')
    count = args.get('record_count') is True
    return (isinstance(requested, list) and all(isinstance(metric, str) and metric in columns for metric in requested)
            and (not count or any(m['quantity']=='rows' for m in measures)) and bool(count or requested))


def deny_action():
    raise ContractError('execution_not_authorized',
        '该工具及其实际来源或参数没有本次独立执行许可。',
        fault_scope='call', recoverability='correct_proposal')

import data_agent.session.uploads as _owned_uploads
