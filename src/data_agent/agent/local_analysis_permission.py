"""Mechanical consumers of the current C14 source and actual producer scopes."""
from copy import deepcopy
import data_agent.agent.request_context as _owned_request_context
from data_agent.agent.publication.contracts import ContractError, encode, digest
from data_agent.agent.request_requirements import _necessary_scope_owner, necessary_scope_choices, selected_business_owners


def source_scope_grants(context, root, record, sources, *, input_effect=None):
    """Resolve exact original sources and verified descendant versions.

    ``sources`` is the execution owner's receipt-verified inventory, not the
    workspace's unfiltered current catalogue. Equal values confer no ancestry.
    """
    original=record['request_original']
    scope=record['business_scope']
    if scope['decision']!='allow':return {}
    grants={row['source_ref']:row for row in scope['sources']}
    input_writes=input_effect.get('source_writes',{}) if input_effect is not None else {}
    input_object=(input_effect['object']['name'] if input_effect is not None
                  and input_effect['object']['kind']=='dataset' else None)
    resolved={name:[grants[name]] for name,identity in original['source_identities_original'].items()
              if name in grants and sources.get(name)==identity}
    from pathlib import Path
    from data_agent.config import get_config
    for ticket in original['input'].get('current_uploads',{}).get('uploads',[]):
        grant=grants.get(ticket['dataset'])
        if grant is None:continue
        path=(get_config().sessions_resolved/context.session_id/'uploads'/ticket['upload_id']/ticket['filename']).resolve()
        source_id=digest(str(path))
        sha=ticket['sha256'].removeprefix('sha256:')
        for name,identity in sources.items():
            origins=identity.get('source_origins',[])
            if (name==input_object and name in input_writes and origins and all(o.get('kind')=='uploaded_file' and o.get('session_id')==context.session_id
                    and o.get('source_id')==source_id and o.get('file_sha256','').removeprefix('sha256:')==sha for o in origins)
                    and identity!=original['source_identities_original'].get(name)):
                if grant not in resolved.setdefault(name,[]):resolved[name].append(grant)
    for ref,source in original['input'].get('sql_sources',{}).items():
        grant=grants.get(ref)
        if grant is None:continue
        for name,identity in sources.items():
            origins=identity.get('source_origins',[])
            if (name==input_object and name in input_writes and identity!=original['source_identities_original'].get(name) and origins
                    and all(o.get('kind')=='sql_query' and o.get('source_id')==source['source_id']
                            and o.get('read_only_mode')=='sqlite_query_only_verified' for o in origins)):
                if grant not in resolved.setdefault(name,[]):resolved[name].append(grant)
    from data_agent.tools.data_io import _resolve_source
    for file in scope['files']:
        grant=grants.get(file['path'])
        if grant is None:continue
        try:path=_resolve_source(file['path']).resolve()
        except (ValueError,OSError):continue
        for name,identity in sources.items():
            origins=identity.get('source_origins',[])
            if (name in input_writes and identity!=original['source_identities_original'].get(name) and origins
                    and all(o.get('source_id')==digest(str(path))
                            and o.get('file_sha256','').removeprefix('sha256:')==file['sha256'].removeprefix('sha256:')
                            for o in origins)):
                if grant not in resolved.setdefault(name,[]):resolved[name].append(grant)
    # Original grants keep exact field provenance for later actual derivations.
    for name, rows in resolved.items():
        columns=context.workspace._native_input_schema(name) or {}
        resolved[name]=[{**deepcopy(grant),'_original_fields':deepcopy(grant['fields']),
            '_source_data_identities':{name:deepcopy(sources[name])},
            '_field_origins':{column:[column] for column in columns}} for grant in rows]
    return resolved


def derived_source_grants(context, receipt, effect, grants):
    """Project field rights through this already verified actual dataset effect."""
    from data_agent.tools.registry import registry
    args=receipt['method_parameters']
    parents=receipt['operation_binding']['source_data_identities']
    schemas={name:context.workspace._native_input_schema(name) or {} for name in parents}
    child=effect['object']['name']
    columns=context.workspace._native_input_schema(child) or {}
    lineage={column:[] for column in columns}
    tool=registry.get(receipt['tool_name'])
    uses=tool.input_fields(context,args) if tool.input_fields is not None else None
    dependencies=[(name,column) for name in parents for column in
        (uses[name] if isinstance(uses,dict) and name in uses else schemas[name])]
    if receipt['tool_name']=='transform_data':
        from data_agent.tools.data_transform import _transform_parameters
        parameters=_transform_parameters(args)
        operation=args['operation']
    else:parameters={};operation=None
    if operation=='rename':
        from data_agent.tools.data_transform import _rename_mapping
        mapping=_rename_mapping(parameters.get('mapping',{})) or {}
        for name,schema in schemas.items():
            for column in schema:
                target=mapping.get(column,column)
                if target in lineage:lineage[target].append((name,column))
    elif operation=='merge':
        from data_agent.tools.data_transform import _merge_keys
        left=args['name'];right=parameters['other_name']
        common=set(schemas[left])&set(schemas[right])
        left_keys,right_keys=_merge_keys(parameters,list(schemas[left]),list(schemas[right]))
        on={key for key,other in zip(left_keys,right_keys) if key==other}
        for name,suffix in ((left,'_x'),(right,'_y')):
            for column in schemas[name]:
                target=column+suffix if column in common and column not in on else column
                if target in lineage:lineage[target].append((name,column))
    else:
        for column in columns:
            lineage[column]=[(name,column) for name in parents if column in schemas[name]]
            if not lineage[column]:lineage[column]=dependencies
    for column in lineage:
        if not lineage[column] and operation in {'rename','merge'}:
            lineage[column]=[(name,field) for name in parents for field in schemas[name]]
    projected={}
    for name,rows in ((name,grants[name]) for name in parents):
        for grant in rows:
            key=grant['source_ref']
            selected=projected.setdefault(key,{**deepcopy(grant),'_field_origins':{},
                '_source_data_identities':{},'row_scope':None})
            for source,identity in grant['_source_data_identities'].items():
                originals=selected['_source_data_identities']
                # A reused name with different bytes cannot become a single
                # original-row proof. Retain the unresolved identity instead.
                originals[source]=(deepcopy(identity) if source not in originals or originals[source]==identity else None)
            for column,origins in lineage.items():
                original=set(selected['_field_origins'].get(column,()))
                for parent,field in origins:
                    for source in grants[parent]:
                        if source['source_ref']==key:original.update(source['_field_origins'].get(field,()))
                selected['_field_origins'][column]=sorted(original)
    for grant in projected.values():
        original=grant['_original_fields']
        grant['fields']=(None if original is None else [column for column,origins in grant['_field_origins'].items()
            if set(origins)<=set(original)])
    return list(projected.values())


def check_scoped_analysis_proposal(loop, root, name, arguments, *, record, grants):
    """Check finite field/range limits against this producer's actual inputs."""
    from data_agent.tools.registry import registry
    from data_agent.agent.execution_scope import dataset_arguments_for_tool
    from data_agent.agent.operation_contracts import INPUT_OPERATIONS, operation_sources
    from data_agent.agent.publication.native import declared_input_fields
    from data_agent.agent.publication.source_scope import row_scope_contains
    tool=registry.get(name)
    actual=tool.effective_arguments(arguments)
    if name in INPUT_OPERATIONS:return
    names=set(dataset_arguments_for_tool(registry,name,actual))|set(operation_sources(name,actual))
    if name=='start_analysis':names.update(actual['datasets'])
    if not names:return
    from data_agent.agent.request_requirements import load_confirmed_scope_requirements
    from data_agent.session.history import load_canonical_history
    current=next(req for req in load_confirmed_scope_requirements(loop.context.analysis_state,
        load_canonical_history(loop.session_id)) if req['id']==root['id'])
    selected=current.get('confirmed_necessary_scope',{})
    if (selected.get('explicit_limits') and selected.get('results')
            and all(not result['scope'] for result in selected['results'])):deny_action()
    if name in {'start_analysis','continue_analysis','withdraw_current_analysis','replace_current_analysis_source','ask_user_question','propose_hypotheses'}:
        return
    declarations=tool.declare(loop.context,actual) if tool.declare is not None else []
    from data_agent.tools._utils import PERIOD_PARAMETERS, period_parameter_bounds, method_period_reference_date
    period_limits=[limit for limit in record['business_scope']['parameter_limits']
                   if limit['tool']==name and limit['parameter'] in PERIOD_PARAMETERS.get(name, ())]
    limited=bool(period_limits) or any(grant['fields'] is not None or grant['row_scope'] is not None
                for source in names for grant in grants.get(source,[]))
    if not limited:return
    if name=='run_python':
        from data_agent.tools.sandbox import python_input_projections
        python_input_projections(loop.context,actual['inputs'],grants)
        return
    uses=(tool.input_fields(loop.context,actual) if tool.input_fields is not None
          else declared_input_fields(declarations))
    chart_source=None
    if name=='create_chart' and actual.get('result_ref'):
        from data_agent.tools.result_reference import load_chart_result_reference
        chart_source=load_chart_result_reference(actual['result_ref'],dataset=actual.get('data',''))
        producer=next((receipt for receipt in loop.context.analysis_state.tool_receipts
            if receipt['id']==chart_source[1]['receipt_id']),None)
        if producer is None:deny_action()
        definition=registry.get(producer['tool_name'])
        uses=(definition.input_fields(loop.context,producer['method_parameters'])
            if definition.input_fields is not None else declared_input_fields(
                definition.declare(loop.context,producer['method_parameters']) if definition.declare is not None else []))
    for source in names:
        for grant in grants.get(source,[]):
            if grant['fields'] is not None:
                # Unknown dynamic reads cannot be certified by a model's list.
                columns=(set(uses[source]) if isinstance(uses,dict) and source in uses
                         else set(loop.context.workspace._native_input_schema(source) or {}))
                if uses is None or not columns.issubset(grant['fields']):deny_action()
            period_reference=None
            if period_limits:
                from data_agent.tools._utils import resolve_date_col
                frame=loop.context.workspace.get(source)
                date_column,error=resolve_date_col(frame,actual.get('date_col',''))
                if error:deny_action()
                required=tuple(actual[key] for key in ('metric','dimension')) if name=='contribute_decomposition' else ()
                try:
                    period_reference=method_period_reference_date(frame,date_column,required_columns=required)
                    for limit in period_limits:
                        bounds=period_parameter_bounds(actual[limit['parameter']],period_reference)
                        if not any(bounds==period_parameter_bounds(value,period_reference) for value in limit['values']):deny_action()
                except (ValueError,TypeError,KeyError,OverflowError):deny_action()
            if grant['row_scope'] is None:continue
            rows=[]
            reference_date=None
            if name=='create_chart' and actual.get('result_ref'):
                from data_agent.tools.result_reference import load_chart_result_reference
                payload,binding,_=chart_source
                if {'period_a','period_b','parameters'}<=payload.keys():
                    ranges={key:'~'.join(payload[key]['range']) for key in ('period_a','period_b')}
                    ranges['filters']={'date_column':payload['parameters']['date_col']}
                    rows.append(ranges)
            if name=='transform_data':
                from data_agent.tools.data_transform import literal_date_filter_scope
                filtered=literal_date_filter_scope(actual)
                if filtered:rows.append(filtered['parameters'])
            if name in {'compare_periods','contribute_decomposition'}:
                import pandas as pd
                from data_agent.tools._utils import resolve_date_col
                frame=loop.context.workspace.get(source)
                date_column,error=resolve_date_col(frame,actual.get('date_col',''))
                if error: deny_action()
                required=tuple(actual[key] for key in ('metric','dimension')) if name=='contribute_decomposition' else ()
                try:
                    reference_date=period_reference if period_reference is not None else method_period_reference_date(frame,date_column,required_columns=required)
                    from data_agent.tools._utils import calendar_period_bounds
                    row={}
                    for key in ('period_a','period_b'):
                        lower,next_day=calendar_period_bounds(*period_parameter_bounds(actual[key],reference_date))
                        row[key]=lower.isoformat()+'~'+(next_day-pd.Timedelta(nanoseconds=1)).isoformat()
                except (ValueError,TypeError,KeyError,OverflowError):deny_action()
                row['filters']={'date_column':date_column}
                rows.append(row)
            if source!=grant['source_ref']:
                from data_agent.agent.publication.source_archives import verified_filter_scope
                _,proof=verified_filter_scope(loop.context,source,[root['id']],request_requirement_id=root['id'])
                if proof and proof['source_dataset']==grant['source_ref']:
                    rows.append(proof['parameters'])
            if not rows and grant['row_scope'].get('filters',{}).get('date_column'):
                from data_agent.agent.publication.source_scope import frame_row_scope_contains
                frame=loop.context.workspace.get(source)
                actual_rows=frame.head(actual.get('n',5)) if frame is not None and name=='preview_data' else frame
                if frame_row_scope_contains(actual_rows,grant['row_scope'],reference_date=reference_date):continue
                deny_action()
            if not rows or not all(row_scope_contains(grant['row_scope'],row,reference_date=reference_date) for row in rows):deny_action()


def deny_action():
    raise ContractError('execution_not_authorized',
        '该工具及其实际来源、字段或行范围没有本次独立执行许可。',
        fault_scope='call', recoverability='correct_proposal')


def require_current_formula_source(loop, dataset):
    """A formula cannot bind the old object of a proposed, unfinished reload."""
    from data_agent.agent.publication.turns import current_turn_owner
    from data_agent.agent.request_context import current_request_root
    owner,frame=current_turn_owner()
    if owner is not loop:deny_action()
    root=current_request_root(loop.context.analysis_state,loop.messages)
    for call in frame.proposed_actions:
        name=call['name'] if isinstance(call,dict) else call.name
        args=call['arguments'] if isinstance(call,dict) else call.arguments
        call_id=call['id'] if isinstance(call,dict) else call.id
        if name!='reload_data' or args.get('name','main')!=dataset:continue
        if not any(receipt.get('tool_name')==name and receipt.get('tool_call_id')==call_id
                and receipt.get('request_requirement_id')==root['id']
                and loop.context.workspace._receipt_identity_matches(dataset,receipt.get('data_identities',{}).get(dataset))
                for receipt in loop.context.analysis_state.tool_receipts):
            raise ContractError('source_replacement_pending','本次实际换源尚未成功，不能确认旧对象上的公式。',
                fault_scope='call',recoverability='correct_proposal')


def current_analysis_sources(loop, bound):
    """Compare the original host binding without consulting model visibility."""
    workspace = loop.context.workspace
    current = {}
    for name, original in bound.items():
        identity = workspace._publication_data_identity(name)
        # An upload's pre-ingestion binding contains its exact physical origin;
        # the successful loader supplies the complete current dataset identity.
        if (identity and (original == identity or set(original) == {'source_origins'}
                and original['source_origins'] == identity.get('source_origins'))
                and workspace._receipt_identity_matches(name, identity)):
            current[name] = identity
    return current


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
            if 'anyOf' in units:
                units = next(branch for branch in units['anyOf'] if branch.get('type')=='object')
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
    continuing=(current is not None and current!=root
                and current.get('business_request',{}).get('action')=='continue_analysis'
                and owner is not None
                and owner['id'] in selected_business_owners(state,[current['id']]))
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
    # The same request can ask before its first calculation. Continuing its
    # self-owned root later must still use the original business's source map;
    # a new request's visible sources cannot refresh an old card's identity.
    expected=(context.workspace._publication_source_identities() if request_owned and not continuing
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
