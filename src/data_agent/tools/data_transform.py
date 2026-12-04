"""数据变换工具：merge、pivot、filter、select、rename、group_aggregate、resample、sort。"""

from __future__ import annotations

from data_agent.agent.operation_effects import operation_deliveries
from data_agent.agent.publication.contracts import ContractError

import json

import pandas as pd

from data_agent.session.workspace import workspace
from data_agent.tools._utils import validate_pandas_expr
from data_agent.tools.registry import registry, field_uses


def _sum_preserving_missing(series):
    if pd.api.types.is_integer_dtype(series.dtype):
        observed = series.dropna()
        return sum(int(value) for value in observed) if not observed.empty else None
    return series.sum(min_count=1)


def _resample_input(frame, parameters):
    """The original date coercion, with actual exclusion counts."""
    from copy import deepcopy
    date_col=parameters.get('date_col','')
    ts_frame=frame.copy()
    missing=int(ts_frame[date_col].isna().sum())
    if not pd.api.types.is_datetime64_any_dtype(ts_frame[date_col]):
        ts_frame[date_col]=pd.to_datetime(ts_frame[date_col],errors="coerce")
    excluded=int(ts_frame[date_col].isna().sum())
    audit={"source_rows":len(frame),"effective_rows":len(frame)-excluded,"excluded_rows":excluded,
        "missing_date_rows":missing,"invalid_date_rows":excluded-missing}
    selected=ts_frame.dropna(subset=[date_col]).set_index(date_col)
    frequency=parameters.get('freq','W')
    frequency={'M':'ME','Y':'YE','Q':'QE'}.get(frequency,frequency)
    aggregation=deepcopy(parameters.get('agg') or {col:'sum' for col in selected.select_dtypes(include='number').columns})
    audit['method']={'date_column':date_col,'frequency':frequency,'aggregation':aggregation}
    return selected,audit


def _transform_parameters(arguments):
    """One interpretation of the tool's structured fields and parameter JSON."""
    raw=arguments.get("params") or ""
    try:p=json.loads(raw) if raw else {}
    except (TypeError,json.JSONDecodeError) as exc:
        raise ContractError('invalid_parameter','params 必须是 JSON 对象',fault_scope='call',recoverability='correct_proposal') from exc
    if not isinstance(p,dict):
        raise ContractError('invalid_parameter','params 必须是 JSON 对象',fault_scope='call',recoverability='correct_proposal')
    fields={"condition":"condition","columns":"columns","rename_mapping":"mapping","sort_by":"by",
        "ascending":"ascending","group_by":"group_by","date_col":"date_col","freq":"freq",
        "resample_agg":"agg","other_name":"other_name","merge_on":"on","merge_how":"how",
        "pivot_index":"index","pivot_columns":"columns","pivot_values":"values",
        "melt_id_vars":"id_vars","melt_value_vars":"value_vars"}
    for source,target in fields.items():
        if arguments.get(source) is not None:p[target]=arguments[source]
    aggregations=arguments.get("aggregations")
    if aggregations is not None:
        p["agg"]={item["column"]:item["functions"] for item in aggregations}
    return p


def _transform_sources(arguments):
    names=[arguments["name"]]
    if arguments.get("operation")=="merge":names.append(_transform_parameters(arguments).get("other_name",""))
    return list(dict.fromkeys(names))


def _rename_mapping(value):
    if not isinstance(value,str):return value
    result={}
    for pair in value.split(','):
        if ':' in pair:
            old,new=pair.split(':',1);result[old.strip()]=new.strip()
    return result


def _merge_keys(parameters,left_columns,right_columns):
    """Labels passed to the native merge, preserving literal comma/space names."""
    identifiers=lambda value:([value] if isinstance(value,str) else list(value) if value is not None else [])
    if parameters.get('how','inner')=='cross':return [],[]
    if parameters.get('on') is not None:
        selected=identifiers(parameters['on']);return selected,selected
    left=identifiers(parameters.get('left_on'));right=identifiers(parameters.get('right_on'))
    if not left and not right:left=right=[column for column in left_columns if column in right_columns]
    return left,right


def _transform_method(arguments,schemas):
    """The existing transform's actual configuration, without unused JSON.

    Schemas come from this execution's exact input versions. This describes
    the native operation; it neither grants fields nor interprets predicates.
    """
    from copy import deepcopy
    p=_transform_parameters(arguments);op=arguments['operation'];name=arguments['name']
    columns=lambda value:([item.strip() for item in value.split(',') if item.strip()]
        if isinstance(value,str) else list(value) if value is not None else [])
    identifiers=lambda value:([value] if isinstance(value,str) else list(value) if value is not None else [])
    source=list(schemas[name])
    if op in {'filter','resample'}:return None  # Their existing precise owners remain separate.
    if op=='select':config={'columns':columns(p.get('columns',''))}
    elif op=='sort':config={'by':columns(p.get('by','')),'ascending':str(p.get('ascending','true')).lower()=='true'}
    elif op=='rename':
        mapping=_rename_mapping(p.get('mapping','')) or {}
        config={'renames':[{'source':column,'target':mapping[column]} for column in source if column in mapping]}
    elif op=='group_aggregate':
        agg=p.get('agg')
        methods=([{'column':column,'methods':([functions] if isinstance(functions,str) else deepcopy(functions))}
            for column,functions in agg.items()] if isinstance(agg,dict) and agg else
            [{'column':None if p.get('agg_func','count')=='size' else p.get('agg_col',''),
                'methods':[p.get('agg_func','count')]}])
        config={'group_by':columns(p.get('group_by','')),'aggregations':methods}
    elif op=='merge':
        other=p['other_name'];left,right=_merge_keys(p,source,schemas[other])
        config={'other_source':other,'how':p.get('how','inner'),
            'keys':[{'left':a,'right':b} for a,b in zip(left,right)]}
    elif op=='pivot':
        if 'id_vars' in p:
            ids=identifiers(p['id_vars']);values=identifiers(p.get('value_vars')) if p.get('value_vars') is not None else [c for c in source if c not in ids]
            config={'mode':'melt','id_vars':ids,'value_vars':values,
                'var_name':p.get('var_name','variable'),'value_name':p.get('value_name','value')}
        else:
            index=identifiers(p.get('index'));pivot=identifiers(p.get('columns'))
            values=identifiers(p.get('values')) if p.get('values') is not None else [c for c in source if c not in [*index,*pivot]]
            config={'mode':'pivot','index':index,'index_mode':'existing_index' if p.get('index') is None else 'columns',
                'columns':pivot,'values':values}
    else:raise ValueError('Unknown native transformation')
    return {'operation':op,'configuration':config}


def transform_method_items(method,name):
    """Finite native configuration positions and their real input-field roles."""
    from data_agent.agent.publication.contracts import fields
    fields(method,{'operation','configuration'});op=method['operation'];c=method['configuration']
    def label(value):
        if not isinstance(value,str) or not value:raise ValueError('Invalid transform field or method identifier')
        return value
    def names(value):
        if not isinstance(value,list):raise ValueError('Transform identifiers must be a list')
        for item in value:label(item)
        return value
    rows=[]
    def add(path,title,value,roles=None):rows.append((['configuration',*path],title,value,roles if roles is not None else {name:[]}))
    def columns(key,title):
        for i,column in enumerate(names(c[key])):add([key,i],title,column,{name:[column]})
    if op=='select':
        fields(c,{'columns'});columns('columns','实际选取字段')
    elif op=='sort':
        fields(c,{'by','ascending'});columns('by','实际排序字段')
        if type(c['ascending']) is not bool:raise ValueError('Actual sort direction must be boolean')
        add(['ascending'],'实际升序配置',c['ascending'])
    elif op=='rename':
        fields(c,{'renames'})
        if not isinstance(c['renames'],list):raise ValueError('Actual renames must be a list')
        for i,row in enumerate(c['renames']):
            fields(row,{'source','target'});source=label(row['source']);label(row['target'])
            for key,title in (('source','重命名原字段'),('target','重命名后字段')):
                add(['renames',i,key],str(i+1)+'组'+title,row[key],{name:[source]})
    elif op=='group_aggregate':
        fields(c,{'group_by','aggregations'});columns('group_by','实际分组字段')
        if not isinstance(c['aggregations'],list):raise ValueError('Actual aggregations must be a list')
        for i,row in enumerate(c['aggregations']):
            fields(row,{'column','methods'});column=row['column'];methods=names(row['methods'])
            if column is not None:label(column)
            elif methods!=['size']:raise ValueError('Only size has no value column')
            roles={name:[] if column is None else [column]}
            if column is not None:add(['aggregations',i,'column'],str(i+1)+'项实际聚合字段',column,roles)
            for j,method_name in enumerate(methods):add(['aggregations',i,'methods',j],str(i+1)+'项实际聚合方法',method_name,roles)
    elif op=='merge':
        fields(c,{'other_source','how','keys'});other=label(c['other_source']);label(c['how'])
        add(['other_source'],'实际合并来源',other,{other:[]});add(['how'],'实际连接方式',c['how'],{name:[],other:[]})
        if not isinstance(c['keys'],list):raise ValueError('Actual join keys must be a list')
        for i,row in enumerate(c['keys']):
            fields(row,{'left','right'})
            for key,title,source in (('left','左侧实际连接键',name),('right','右侧实际连接键',other)):
                column=label(row[key]);add(['keys',i,key],str(i+1)+'组'+title,column,{source:[column]})
    elif op=='pivot':
        if c.get('mode')=='melt':
            fields(c,{'mode','id_vars','value_vars','var_name','value_name'})
            for key,title in (('id_vars','实际标识字段'),('value_vars','实际展开字段')):columns(key,title)
            for key,title in (('var_name','变量字段名称'),('value_name','数值字段名称')):add([key],title,label(c[key]))
        elif c.get('mode')=='pivot':
            fields(c,{'mode','index','index_mode','columns','values'})
            for key,title in (('index','实际索引字段'),('columns','实际列分组字段'),('values','实际数值字段')):columns(key,title)
            if c['index_mode'] not in {'existing_index','columns'}:raise ValueError('Unknown pivot index role')
            add(['index_mode'],'实际索引角色',c['index_mode'])
        else:raise ValueError('Unknown pivot mode')
        add(['mode'],'实际变换布局',c['mode'])
    else:raise ValueError('Unknown native transform configuration')
    return rows


def literal_date_filter_scope(arguments):
    """Recognize only the actual native inclusive literal date predicate.

    This describes executable parameters. It grants no read, field-risk or
    business permission and never reads the user's question or a child label.
    """
    import ast
    from datetime import date
    import re
    if arguments.get('operation') != 'filter':
        return None
    try:
        condition = _transform_parameters(arguments).get('condition')
        if not isinstance(condition, str):
            return None
        expression = ast.parse(condition, mode='eval').body
        if not isinstance(expression, ast.BoolOp) or not isinstance(expression.op, ast.And) or len(expression.values) != 2:
            return None
        column, bounds = None, {}
        for part in expression.values:
            if (not isinstance(part, ast.Compare) or len(part.ops) != 1 or len(part.comparators) != 1
                    or not isinstance(part.left, ast.Name) or not isinstance(part.comparators[0], ast.Constant)
                    or type(part.comparators[0].value) is not str):
                return None
            if column is None:
                column = part.left.id
            if part.left.id != column:
                return None
            value = part.comparators[0].value
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) or date.fromisoformat(value).isoformat() != value:
                return None
            key = 'start_date' if isinstance(part.ops[0], ast.GtE) else 'end_date' if isinstance(part.ops[0], ast.LtE) else None
            if key is None or key in bounds:
                return None
            bounds[key] = value
        if set(bounds) != {'start_date', 'end_date'} or bounds['start_date'] > bounds['end_date']:
            return None
        return {'condition': condition, 'date_column': column,
                'parameters': {**bounds, 'filters': {'date_column': column}}}
    except (ValueError, TypeError, SyntaxError, RecursionError):
        return None


def _group_aggregate_result(frame, parameters):
    """One producer for original grouped tables and their whole-source facts.

    Measurement identities come from actual aggregation parameters/columns,
    never from parsing flattened output names or an arbitrary single-row table.
    """
    group_by = parameters.get("group_by", "")
    if isinstance(group_by, str):
        group_by = [g.strip() for g in group_by.split(",") if g.strip()]
    grouped = frame.groupby(group_by, dropna=False)
    agg_spec = parameters.get("agg")
    if agg_spec and isinstance(agg_spec, dict):
        actual = {}
        for column, functions in agg_spec.items():
            if isinstance(functions, str):
                actual[column] = _sum_preserving_missing if functions == "sum" else functions
            elif isinstance(functions, list):
                actual[column] = [_sum_preserving_missing if f == "sum" else f for f in functions]
            else:
                actual[column] = functions
        raw = grouped.agg(actual)
        if isinstance(raw.columns, pd.MultiIndex):
            identities = [(col, "sum" if fn == "_sum_preserving_missing" else fn) for col, fn in raw.columns]
        else:
            identities = [(col, agg_spec[col]) for col in raw.columns]
    else:
        function = parameters.get("agg_func", "count")
        column = parameters.get("agg_col", "")
        if function == "size":
            raw = grouped.size().to_frame(name="count")
        elif function == "count":
            if not column:
                raise ValueError("count 需要指定 agg_col 列；计算行数请使用 size")
            raw = grouped[column].count().to_frame(name="count")
        elif function == "sum":
            raw = grouped[column].sum(min_count=1).to_frame()
        elif function in {"mean", "min", "max"}:
            # Preserve the legacy method's original missing-key behavior.
            raw = getattr(frame.groupby(group_by)[column], function)().to_frame()
        else:
            raise ValueError(f"不支持的聚合函数: {function}")
        identities = [(column, function)]
    measurements = []
    counts = grouped.size()
    if len(raw) == 1 and len(counts) == 1 and int(counts.iloc[0]) == len(frame) and len(frame):
        values = json.loads(raw.to_json(orient="values", double_precision=15))[0]
        for (column, function), value in zip(identities, values):
            if function == "sum" and not pd.api.types.is_numeric_dtype(frame[column]):
                continue  # A pandas string concatenation is not a numeric sum.
            if function in {"sum", "count", "size"}:
                measurements.append({"metric": None if function == "size" else column,
                    "quantity": "rows" if function == "size" else function,
                    "value": value, "population": "all_source_rows", "source_rows": len(frame)})
    result = raw.reset_index()
    if isinstance(result.columns, pd.MultiIndex):
        result.columns = [f"{col}_{'sum' if fn == '_sum_preserving_missing' else fn}" if fn else col for col, fn in result.columns]
    return result, measurements


def transform_deliveries(context, arguments):
    """Declare the returned results separately from the effect of saving a table."""
    declarations = operation_deliveries(context, arguments, 'transform_data')
    operation = arguments['operation']
    outputs = ['measurement_records'] if operation in {'group_aggregate','resample','pivot'} else []
    if operation == 'group_aggregate': outputs.append('source_observation')
    if operation == 'resample': outputs.append('resample_audit')
    parameters = _transform_parameters(arguments)
    if operation == 'filter':
        declarations.append({'kind': 'measurement', 'scope': {
            'datasets': _transform_sources(arguments), 'quantity': 'rows',
            'parameters': {'transform_operation': operation, 'transform_parameters': parameters,
                           'transform_output': 'derived_rows'}}})
    for output in outputs:
        declarations.append({'kind':'table','scope':{'datasets':_transform_sources(arguments),
            'parameters':{'transform_operation':operation,'transform_parameters':parameters,'transform_output':output}}})
    return declarations


def transform_input_fields(context, arguments):
    """Fields used by this operation, rather than every carried-through column."""
    name = arguments['name']
    frame = context.workspace.get(name)
    if frame is None:
        return {}
    try:
        parameters = _transform_parameters(arguments)
        operation = arguments['operation']
        def names(value):
            return [v.strip() for v in value.split(',') if v.strip()] if isinstance(value, str) else list(value or [])
        def pandas_labels(value):
            return [] if value is None else list(value) if isinstance(value, (list, tuple)) else [value]
        def value_role(column):
            return ('numeric_value' if pd.api.types.is_numeric_dtype(frame[column])
                    else 'time' if pd.api.types.is_datetime64_any_dtype(frame[column]) else 'dimension')
        def add_aggregations(uses, aggregation):
            for column, functions in aggregation.items():
                if column not in frame:
                    continue
                for function in functions if isinstance(functions, list) else [functions]:
                    if function == 'size':
                        continue  # Row cardinality does not interpret values.
                    role = 'presence' if function == 'count' else 'identifier' if function == 'nunique' else value_role(column)
                    uses.setdefault(column, set()).update((role, 'presence'))
        if operation == 'merge':
            other_name = parameters.get('other_name', '')
            other = context.workspace.get(other_name)
            if other is None:
                return {}
            left,right=_merge_keys(parameters,list(frame.columns),list(other.columns))
            uses={name:field_uses(identifier=left)}
            for column,roles in field_uses(identifier=right).items():
                uses.setdefault(other_name,{}).setdefault(column,set()).update(roles)
            return uses
        if operation == 'filter':
            from data_agent.tools.data_understand import expression_field_uses
            return {name: expression_field_uses(parameters.get('condition', ''), frame)}
        elif operation == 'select':
            columns = names(parameters.get('columns'))
            uses = field_uses(copy=columns)
        elif operation == 'rename':
            # Renaming labels carries values without interpreting them.
            uses = {}
        elif operation == 'sort':
            columns = names(parameters.get('by'))
            uses = {column: {value_role(column)} for column in columns if column in frame}
        elif operation == 'group_aggregate':
            columns = names(parameters.get('group_by'))
            uses = field_uses(dimension=columns)
            aggregation = parameters.get('agg')
            if isinstance(aggregation, dict) and aggregation:
                add_aggregations(uses, aggregation)
            elif parameters.get('agg_func', 'count') != 'size':
                add_aggregations(uses, {parameters.get('agg_col', ''): parameters.get('agg_func', 'count')})
        elif operation == 'resample':
            date_column = parameters.get('date_col', '')
            uses = field_uses(time=[date_column])
            aggregation = parameters.get('agg')
            if aggregation:
                if not isinstance(aggregation, dict):
                    return {}
                add_aggregations(uses, aggregation)
            else:
                for column in frame.select_dtypes(include='number'):
                    if column != date_column:
                        uses.setdefault(column, set()).add('numeric_value')
        elif operation == 'pivot':
            if 'id_vars' in parameters:
                identifiers = parameters['id_vars'] if isinstance(parameters['id_vars'], list) else [parameters['id_vars']]
                columns = identifiers + (pandas_labels(parameters['value_vars']) if parameters.get('value_vars') is not None
                    else [column for column in frame if column not in identifiers])
                uses = field_uses(copy=columns)
            else:
                identifiers = pandas_labels(parameters.get('index')) + pandas_labels(parameters.get('columns'))
                columns = (pandas_labels(parameters['values']) if parameters.get('values') is not None
                    else [column for column in frame if column not in identifiers])
                uses = field_uses(dimension=identifiers, copy=columns)
        else:
            return {}
        return {name: {column: roles for column, roles in uses.items() if column in frame}}
    except (ValueError, TypeError, KeyError):
        # The original producer owns explicit invalid-parameter diagnostics.
        return {}


def _transform_result(df, operation, p, other_df=None):
    """The unchanged native transformation; shared with source-owned row proof."""
    aggregate_measurements=resample_audit=None
    if operation == "merge":
        on = p.get("on")
        left_on = p.get("left_on")
        right_on = p.get("right_on")
        how = p.get("how", "inner")
        result = pd.merge(df, other_df, on=on, left_on=left_on, right_on=right_on, how=how)

    elif operation == "pivot":
        # 判断是 melt 还是 pivot
        if "id_vars" in p:
            result = df.melt(
                id_vars=p["id_vars"] if isinstance(p["id_vars"], list) else [p["id_vars"]],
                value_vars=p.get("value_vars"),
                var_name=p.get("var_name", "variable"),
                value_name=p.get("value_name", "value"),
            )
        else:
            result = df.pivot(
                index=p.get("index"),
                columns=p.get("columns"),
                values=p.get("values"),
            ).reset_index()
            # Datetime pivot values become Timestamp column labels, which
            # cannot cross the workspace/receipt JSON boundary. Column
            # names are schema identifiers here, so normalize all labels.
            result.columns = [str(column) for column in result.columns]

    elif operation == "filter":
        condition = p.get("condition", "")
        if not condition:
            raise ContractError('invalid_parameter','filter 需要 condition 参数',fault_scope='call',recoverability='correct_proposal')
        err = validate_pandas_expr(condition)
        if err:
            raise ContractError('invalid_parameter',f"条件不安全 — {err}",fault_scope='call',recoverability='correct_proposal')
        result = df.query(condition)

    elif operation == "select":
        columns = p.get("columns", "")
        if isinstance(columns, str):
            columns = [c.strip() for c in columns.split(",") if c.strip()]
        missing = [c for c in columns if c not in df.columns]
        if missing:
            raise ContractError('invalid_parameter',f"列不存在: {missing}",fault_scope='call',recoverability='correct_proposal')
        result = df[columns]

    elif operation == "rename":
        rename_map = _rename_mapping(p.get("mapping", ""))
        result = df.rename(columns=rename_map)

    elif operation == "group_aggregate":
        if not p.get("agg") and p.get("agg_func", "count") == "count" and not p.get("agg_col"):
            raise ContractError('invalid_parameter','count 需要指定 agg_col 列；计算行数请使用 size',fault_scope='call',recoverability='correct_proposal')
        if not p.get("agg") and p.get("agg_func", "count") not in {"size", "count", "sum", "mean", "min", "max"}:
            raise ContractError('invalid_parameter',f"不支持的聚合函数: {p['agg_func']}",fault_scope='call',recoverability='correct_proposal')
        result, aggregate_measurements = _group_aggregate_result(df, p)

    elif operation == "resample":
        date_col = p.get("date_col", "")

        if not date_col:
            raise ContractError('invalid_parameter','resample 需要 date_col 参数',fault_scope='call',recoverability='correct_proposal')
        if date_col not in df.columns:
            raise ContractError('invalid_parameter',f"列 '{date_col}' 不存在",fault_scope='call',recoverability='correct_proposal')

        ts_df,resample_audit = _resample_input(df,p)
        freq=resample_audit['method']['frequency']
        agg_spec=resample_audit['method']['aggregation']

        agg_spec={col:([_sum_preserving_missing if f=="sum" else f for f in funcs]
            if isinstance(funcs,list) else _sum_preserving_missing if funcs=="sum" else funcs)
            for col,funcs in agg_spec.items()}
        resampled = ts_df.resample(freq).agg(agg_spec)
        result = resampled.reset_index()

        # 扁平化多级列名
        if isinstance(result.columns, pd.MultiIndex):
            result.columns = [
                f"{col}_{'sum' if func == '_sum_preserving_missing' else func}" if func else col
                for col, func in result.columns
            ]

    elif operation == "sort":
        by = p.get("by", "")
        ascending_raw = p.get("ascending", "true")
        ascending = str(ascending_raw).lower() == "true"
        if isinstance(by, str):
            by = [b.strip() for b in by.split(",") if b.strip()]
        result = df.sort_values(by=by, ascending=ascending)

    else:
        raise ContractError('invalid_parameter',f"不支持的 operation: {operation}；宽转长请使用 operation=pivot、melt_id_vars 和 melt_value_vars，无需重新加载数据。",
            fault_scope='call',recoverability='correct_proposal')
    return result,aggregate_measurements,resample_audit


def transform_publication_row_groups(frame, arguments, child, *, other=None):
    """Actual native parent positions per child row, private to storage proof.

    This shares the original transformation owner. No persisted row ledger,
    business expression interpreter or new grant is created.
    """
    import numpy as np
    operation=arguments['operation'];p=_transform_parameters(arguments)
    expected,_,_=_transform_result(frame,operation,p,other)
    pd.testing.assert_frame_equal(expected,child,check_exact=True)
    source=arguments['name'];indices=np.arange(len(frame),dtype=int)
    if not len(child):return {name:[] for name in _transform_sources(arguments)}
    labels=lambda value:([value] if isinstance(value,str) else list(value or []))
    if operation in {'select','rename'}:return {source:[np.array([i],dtype=int) for i in indices]}
    marker='__host_original_row_position'
    while marker in frame or other is not None and marker in other:marker+='_'
    if operation in {'filter','sort'}:
        result,_,_=_transform_result(frame.assign(**{marker:indices}),operation,p)
        pd.testing.assert_frame_equal(result.drop(columns=[marker]),child,check_exact=True)
        return {source:[np.array([i],dtype=int) for i in result[marker]]}
    if operation=='merge':
        right_marker=marker+'_right'
        while right_marker in frame or right_marker in other:right_marker+='_'
        left_keys,right_keys=_merge_keys(p,list(frame.columns),list(other.columns))
        marked=dict(p)
        if p.get('how','inner')!='cross':
            marked.pop('on',None);marked['left_on']=left_keys;marked['right_on']=right_keys
        result,_,_=_transform_result(frame.assign(**{marker:indices}),operation,marked,
            other.assign(**{right_marker:np.arange(len(other),dtype=int)}))
        pd.testing.assert_frame_equal(result.drop(columns=[marker,right_marker]),child,check_exact=True)
        rows={name:[] for name in {source,p['other_name']}}
        for left,right in result[[marker,right_marker]].itertuples(index=False,name=None):
            members={name:[] for name in rows}
            if pd.notna(left):members[source].append(int(left))
            if pd.notna(right):members[p['other_name']].append(int(right))
            for name,positions in members.items():rows[name].append(np.unique(np.asarray(positions,dtype=int)))
        return rows
    if operation=='pivot' and 'id_vars' in p:
        marked=dict(p);marked['id_vars']=[*labels(p['id_vars']),marker]
        marked['value_vars']=p.get('value_vars') or [column for column in frame if column not in labels(p['id_vars'])]
        result,_,_=_transform_result(frame.assign(**{marker:indices}),operation,marked)
        pd.testing.assert_frame_equal(result.drop(columns=[marker]),child,check_exact=True)
        return {source:[np.array([i],dtype=int) for i in result[marker]]}
    if operation in {'group_aggregate','pivot'}:
        value=p.get('group_by') if operation=='group_aggregate' else p.get('index')
        columns=([c.strip() for c in value.split(',') if c.strip()] if isinstance(value,str) else labels(value)) if operation=='group_aggregate' else labels(value)
        if not columns:raise ValueError('No explicit original row group')
        grouped=frame.groupby(columns,dropna=False)
        def token(values):return tuple(None if pd.isna(value) else value for value in values)
        groups={token(key if isinstance(key,tuple) else (key,)):value for key,value in grouped.indices.items()}
        child_columns=columns
        if operation=='pivot':
            # The producer stringifies MultiIndex labels after reset_index.
            pivot=frame.pivot(index=p.get('index'),columns=p.get('columns'),values=p.get('values')).reset_index()
            child_columns=[str(column) for column in list(pivot.columns)[:len(columns)]]
        return {source:[np.asarray(groups[token(row)],dtype=int) for row in child[child_columns].itertuples(index=False,name=None)]}
    if operation=='resample':
        _,audit=_resample_input(frame,p)
        prepared,_=_resample_input(frame.assign(**{marker:indices}),dict(p,agg=audit['method']['aggregation']))
        resampler=prepared.resample(audit['method']['frequency']);groups=resampler.indices
        return {source:[resampler.obj.iloc[groups.get(pd.Timestamp(value),[])][marker].to_numpy(dtype=int)
            for value in child[audit['method']['date_column']]]}
    raise ValueError('No original native transform row proof')


@registry.register(
    name="transform_data",
    input_fields=transform_input_fields,
    declare=transform_deliveries,
    capability={"capability_id":"data.transform_data","category":"data_transform"},
    output_contract={"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","effect_adapter":"data_agent.agent.operation_effects.resolve_operation_effect","kinds":["operation","measurement","table"]},
    description=(
        "对数据集执行筛选、选择列、重命名、排序、分组聚合、重采样、透视和合并。聚合count为指定列非缺失计数，size为行数；两者不可互换。返回实际新表、来源及处理范围。"
        "使用场景：数据预处理（筛选/排序/重命名）、多维聚合、时间重采样、数据合并。"
        "不适用场景：列类型转换（用 apply_type_conversion）、数据清洗（用 clean_data）。"
        "参数说明：根据 operation 选择对应参数即可，无需所有参数都填写。"
        "也可通过 params 传入 JSON 兼容旧格式。"
        "常见错误：列名拼写错误、filter 条件语法错误（需 pandas query 语法）。"
    ),
    recovery_hint=(
        "数据变换失败。常见原因："
        "列名不存在（用 preview_data 查看列名）、"
        "数据类型不匹配（用 describe_dataset 检查类型）、"
        "聚合函数名拼写错误（支持 sum/mean/count/size/nunique/min/max/median/std）。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "数据集名称"},
            "operation": {
                "type": "string",
                "description": "操作类型；宽转长使用 operation=pivot 并填写 melt_id_vars/melt_value_vars；melt 不是独立 operation。",
                "enum": ["filter", "select", "rename", "sort", "group_aggregate", "resample", "pivot", "merge"],
            },
            "save_as": {"type": "string", "description": "保存为新数据集名称，为空则自动生成"},
            "params": {"type": "string", "description": "[兼容] JSON 格式参数，优先级低于结构化参数"},
            # filter 参数
            "condition": {"type": "string", "description": "筛选条件（pandas query 语法，如 revenue > 100）"},
            # select 参数
            "columns": {
                "type": "array",
                "items": {"type": "string"},
                "description": "要选择的列名列表",
            },
            # rename 参数
            "rename_mapping": {
                "type": "object",
                "description": "重命名映射 {旧列名: 新列名}",
                "additionalProperties": {"type": "string"},
            },
            # sort 参数
            "sort_by": {
                "type": "array",
                "items": {"type": "string"},
                "description": "排序列名",
            },
            "ascending": {"type": "boolean", "description": "升序/降序（默认 true）"},
            # group_aggregate 参数
            "group_by": {
                "type": "array",
                "items": {"type": "string"},
                "description": "分组列名",
            },
            "aggregations": {
                "type": "array",
                "description": "聚合规则列表",
                "items": {
                    "type": "object",
                    "properties": {
                        "column": {"type": "string", "description": "聚合目标列"},
                        "functions": {
                            "type": "array",
                            "items": {"type": "string", "enum": ["sum", "mean", "count", "size", "nunique", "min", "max", "median", "std"]},
                            "description": "count 是非缺失记录数；size 是总记录数；nunique 是非缺失唯一值数。sum 的全缺失分组保留缺失而非零。",
                        },
                    },
                    "required": ["column", "functions"],
                },
            },
            # resample 参数
            "date_col": {"type": "string", "description": "时间列名（resample 使用）"},
            "freq": {
                "type": "string",
                "description": "重采样频率",
                "enum": ["D", "W", "ME", "QE", "YE", "M", "Q", "Y"],
            },
            "resample_agg": {
                "type": "object",
                "description": "重采样聚合 {列名: 聚合函数}",
                "additionalProperties": {"type": "string"},
            },
            # merge 参数
            "other_name": {"type": "string", "description": "要合并的第二个数据集名称"},
            "merge_on": {"type": "string", "description": "合并键列名"},
            "merge_how": {
                "type": "string",
                "description": "合并方式",
                "enum": ["inner", "left", "right", "outer"],
            },
            # pivot 参数
            "pivot_index": {"type": "string", "description": "pivot 索引列"},
            "pivot_columns": {"type": "string", "description": "pivot 列名字段"},
            "pivot_values": {"type": "string", "description": "pivot 值字段"},
            "melt_id_vars": {
                "type": "array",
                "items": {"type": "string"},
                "description": "melt 操作的 ID 变量列",
            },
            "melt_value_vars": {
                "type": "array",
                "items": {"type": "string"},
                "description": "melt 操作的值变量列",
            },
        },
        "required": ["name", "operation"],
    },
)
def transform_data(
    name: str,
    operation: str,
    params: str = "",
    save_as: str = "",
    # 结构化参数（由 Schema 层传递，函数内合并到 params dict）
    condition: str | None = None,
    columns: list | str | None = None,
    rename_mapping: dict | str | None = None,
    sort_by: list | str | None = None,
    ascending: bool | None = None,
    group_by: list | str | None = None,
    aggregations: list | None = None,
    date_col: str | None = None,
    freq: str | None = None,
    resample_agg: dict | str | None = None,
    other_name: str | None = None,
    merge_on: str | None = None,
    merge_how: str | None = None,
    pivot_index: str | None = None,
    pivot_columns: str | None = None,
    pivot_values: str | None = None,
    melt_id_vars: list | str | None = None,
    melt_value_vars: list | str | None = None,
) -> str:
    df = workspace.get(name)
    if df is None:
        available = list(workspace.list_datasets().keys())
        raise ContractError('dataset_unavailable',f"数据集 '{name}' 不存在。可用: {available}",
            fault_scope='call',recoverability='correct_proposal')

    # 当 save_as 未指定时，自动生成名称（不覆盖源数据集）
    target_name = save_as
    if not target_name:
        _op_suffix = {
            "filter": "filtered", "select": "selected", "sort": "sorted",
            "rename": "renamed", "group_aggregate": "grouped",
            "resample": "resampled", "pivot": "pivoted", "merge": "merged",
        }
        suffix = _op_suffix.get(operation, operation)
        target_name = workspace.next_analysis_name(name, suffix)

    try:
        p=_transform_parameters(locals())
    except (ValueError,KeyError,TypeError) as exc:
        raise ContractError('invalid_parameter',str(exc),fault_scope='call',recoverability='correct_proposal') from exc

    try:
        other_df=None
        if operation=='merge':
            other_name=p.get('other_name','');other_df=workspace.get(other_name)
            if other_df is None:
                raise ContractError('dataset_unavailable',f"数据集 '{other_name}' 不存在",
                    fault_scope='call',recoverability='correct_proposal')
        result,aggregate_measurements,resample_audit=_transform_result(df,operation,p,other_df)

    except ContractError:
        raise
    except (ValueError,TypeError,KeyError,NameError,SyntaxError,ArithmeticError) as exc:
        raise ContractError('invalid_parameter',f"变换失败: {exc}",fault_scope='call',recoverability='correct_proposal') from exc

    expression = json.dumps(
        {k: v for k, v in p.items() if k in ("group_by", "freq", "date_col", "condition", "agg")},
        ensure_ascii=False,
    ) if p else ""
    sources=list(dict.fromkeys([name,other_name])) if operation=="merge" else [name]
    method=(_transform_method(locals(),{name:list(df.columns),**({other_name:list(other_df.columns)} if operation=='merge' else {})})
        if operation not in {'filter','resample'} else None)
    derive_result = (workspace.derive_multi(sources,target_name,result,expression=f"{operation}: {expression}")
        if operation=="merge" else workspace.derive(name,target_name,result,expression=f"{operation}: {expression}"))
    if derive_result.startswith("Error:"):
        raise ContractError('invalid_parameter',derive_result,fault_scope='call',recoverability='correct_proposal')
    from data_agent.tools.data_understand import _observed_date_scope
    return json.dumps({
        "dataset": target_name,
        "source_dataset": name,
        "source_datasets": sources,
        "parameters": p,
        **({'transform_method':method} if method is not None else {}),
        **({"source_observation": {"rows": len(df), "observation_window": _observed_date_scope(df)}, "aggregate_measurements": aggregate_measurements}
           if operation == "group_aggregate" else {}),
        "operation": operation,
        **({"resample_audit":resample_audit,"status":"partial" if resample_audit["excluded_rows"] else "complete"}
           if operation=="resample" else {}),
        "rows": len(result),
        "columns": list(result.columns),
        **({"measurement_records": json.loads(result.to_json(orient="records",date_format="iso",double_precision=15))}
           if operation in {"group_aggregate","resample","pivot"} else {}),
    }, ensure_ascii=False, indent=2)
