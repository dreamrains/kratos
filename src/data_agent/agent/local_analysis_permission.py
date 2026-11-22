"""Host permission for bounded analysis of this request's verified uploads."""
import data_agent.agent.request_requirements as _owned_request_requirements
import data_agent.agent.request_context as _owned_request_context
import json

from data_agent.agent.publication.contracts import ContractError, digest
from data_agent.agent.request_requirements import analysis_obligation_sources, _restricted, _confirmed_restriction_deliveries, request_analysis_delivery_bindings, upload_input_requested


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
    """Prove bounded child inputs; C14 owns the actual method/field grant."""
    if not isinstance(arguments,dict):return None
    bound=analysis_obligation_sources(root)
    restricted={dataset for dataset in bound
        if any(_restricted(m) for m in root['local_analysis_binding'][dataset]['measurements'])}
    if not restricted:return None
    from data_agent.agent.execution_scope import dataset_arguments_for_tool
    from data_agent.agent.operation_contracts import operation_sources, INPUT_OPERATIONS
    from data_agent.tools.registry import registry
    if name in INPUT_OPERATIONS:return None
    tool=registry.get(name)
    if tool is None or tool.argument_errors(arguments):return None
    actual=tool.effective_arguments(arguments)
    inputs=set(dataset_arguments_for_tool(registry,name,actual))|set(operation_sources(name,actual))
    # A valid child cannot launder an additional unbounded parent in a joint read.
    if inputs & restricted:return None
    proved=False
    from data_agent.agent.publication.source_archives import verified_filter_scope
    for child in inputs:
        identity=loop.context.workspace._publication_data_identity(child)
        ancestors=set((identity or {}).get('ancestor_version_ids',()))
        parents={dataset for dataset in restricted if bound[dataset].get('version_id') in ancestors}
        if not parents:continue
        _,proof=verified_filter_scope(loop.context,child,[root['id']],request_requirement_id=root['id'])
        if (proof is None or parents!={proof['source_dataset']}
                or bound[proof['source_dataset']]!=proof['source_data_identity']
                or not scoped_measurements(loop,root,proof['source_dataset'],proof['parameters'])):
            return False
        proved=True
    return True if proved else None


def check_scoped_analysis_proposal(loop, root, name, arguments, *, child_permission=None):
    """Check the actual inputs even when C14 grants the tool slot."""
    if not isinstance(arguments, dict):
        return
    uploads = root.get('request_upload_sources', {})
    identities = loop.context.workspace._publication_source_identities() if uploads else {}
    from data_agent.agent.execution_scope import dataset_arguments_for_tool
    from data_agent.agent.operation_contracts import INPUT_OPERATIONS, operation_sources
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
            if reads:
                selected=_effective_requirement(loop,root).get('confirmed_necessary_scope',{})
                # A real user choice can select explanation only. Its durable
                # explicit limit narrows an earlier C14 grant; an absent card
                # or absent registration imposes no prerequisite on calculation.
                if (selected.get('explicit_limits') and selected.get('results')
                        and all(not result['scope'] for result in selected['results'])):
                    deny_action()
            request_text=_without_upload_footer(root['original_text'],uploads)
            aliases=_named_upload_alias_clauses(request_text,uploads)
            # An allowed input operation proves no analysis permission. Keep
            # the original veto even when registration yielded an open binding
            # and C14 selected the tool. This precedes declarers and raw reads.
            if any(_analysis_source_excluded(request_text,dataset,uploads,aliases,
                    identity=identities.get(dataset)) for dataset in reads):
                deny_action()
    origins = _owned_request_requirements._upload_origins(uploads)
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
        if dataset:
            if not upload_input_requested(root,dataset,name,arguments.get('name'),require_positive=False):
                deny_action()
            # Exact file/source/parameter permission comes from the original
            # C14 scope. A positive-clause parser must not demand another
            # registration for a selected read or a new alias. Replacing an
            # existing object still needs its original business relation/card.
            if name=='reload_data' and not upload_input_requested(root,dataset,name,arguments.get('name','main')):
                from data_agent.session.uploads import confirmed_upload_input
                if not confirmed_upload_input(loop.context,dataset,arguments.get('name'),action=name):
                    deny_action()
        if (name == 'load_data' and dataset and isinstance(arguments.get('name'), str)
                and arguments['name'] != dataset
                and arguments['name'] in (loop.context.workspace.list_datasets() or {})):
            # A positional alias may only introduce this ticket's own name; it
            # never re-labels or overwrites an object that already exists.
            deny_action()
    # C14 owns the positive business/source/method grant. Original confirmed
    # restrictions remain guards; absence of a literal registration is not a veto.
    if name in {'start_analysis','continue_analysis','withdraw_current_analysis','replace_current_analysis_source',
                'ask_user_question'}:
        return
    _,bindings=request_analysis_delivery_bindings(root)
    restricted={dataset for dataset,binding in bindings.items()
        if any(_restricted(m) for m in binding['measurements'])}
    if not restricted:return
    tool=registry.get(name)
    if tool is None or tool.argument_errors(arguments):return
    inputs=set(dataset_arguments_for_tool(registry,name,arguments))
    inputs.update(operation_sources(name,arguments))
    if child_permission is True:return
    for dataset in inputs & restricted:
        measures = bindings[dataset]['measurements']
        if name == 'describe_dataset' and _measurement_arguments(
                arguments, [m for m in measures if not _restricted(m)]):
            continue
        if name == 'transform_data' and arguments.get('name') == dataset:
            from data_agent.tools.data_transform import literal_date_filter_scope
            actual = literal_date_filter_scope(arguments)
            if actual and scoped_measurements(loop, root, dataset, actual['parameters']):
                continue
        deny_action()


def current_analysis_sources(loop, bound):
    """Compare the original host binding without consulting model visibility."""
    workspace = loop.context.workspace
    return {name: identity for name, identity in bound.items()
            if workspace._receipt_identity_matches(name, identity)}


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




from copy import deepcopy
from data_agent.agent.publication.contracts import encode, digest
from data_agent.agent.request_requirements import _necessary_scope_owner, business_input_current, business_receipt_current, necessary_scope_choices, selected_business_owners

def necessary_scope_binding(context, scope, payload, *, history=None, current_request=True, choices=None):
    """Freeze original request or selected-business ownership and read proof."""
    from data_agent.session.history import load_canonical_history
    from data_agent.agent.request_context import current_request_root
    history = history or load_canonical_history(context.session_id)
    state = context.analysis_state
    by_id = {r['id']:r for r in state.answer_requirements}
    root = by_id.get(payload['requirement_id'])
    owner,request_owned=_necessary_scope_owner(state,root,payload['business_requirement_id'])
    current=current_request_root(state,history.messages) if current_request else root
    continuing=(not request_owned and current is not None
                and current.get('business_request',{}).get('action')=='continue_analysis'
                and current.get('business_requirement_id')==payload['business_requirement_id'])
    if (root is None or owner is None
            or (current_request and (current is None or (current!=root and not continuing)
                or (not request_owned and owner['id'] not in selected_business_owners(state,[current['id']]))))):
        return None
    if any(root.get(k) != value for k,value in payload['request_source'].items()):return None
    choices=necessary_scope_choices(payload) if choices is None else choices
    for source in [payload['request_source'],*[r['source'] for c in choices for r in c['results']],
                   *[s for c in choices for s in c['explicit_limits']]]:
        original = _owned_request_context._source(history,source['source_message_ref'])
        a,b=source['source_start'],source['source_end']
        if (source['source_message_ref'] != root['source_message_ref'] or type(a) is not int
                or type(b) is not int or not 0<=a<b<=len(original) or original[a:b]!=source['original_text']):return None
    names = sorted({n for c in choices for result in c['results'] for n in result['scope'].get('datasets',[])})
    # Request-owned cards freeze only currently permission-visible real
    # source metadata. They do not copy a previous business's identity map.
    expected=(context.workspace._publication_source_identities() if request_owned
              else owner.get('source_data_identities',{}))
    if scope is None or scope.phase == 'error' or not set(names).issubset(expected):return None
    if not set(names).issubset(scope.allowed_datasets):return None
    objects = {n:context.workspace._publication_data_identity(n) for n in names}
    if any(not i.get('version_id') or not i.get('fingerprint')
           or not context.workspace._receipt_identity_matches(n,expected[n]) for n,i in objects.items()):return None
    binding = {'session_id':context.session_id, 'project_name':context.project_name or '',
        'proposal_sha256':digest(encode(payload)), 'objects':objects,
        'business_changes':deepcopy(owner.get('business_changes',[]))}
    return binding
