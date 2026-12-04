"""Deterministic descriptive curve fitting for existing analysis sessions."""

from __future__ import annotations

import json
import math
import re

import numpy as np
import pandas as pd

from data_agent.agent.delivery_contracts import CURVE_FAMILIES, MINIMAL_PRODUCT_CONTRACTS
from data_agent.agent.request_context import request_source_reference_schema
from data_agent.tools._utils import get_df
from data_agent.tools.method_contract import method_receipt
from data_agent.tools.registry import ToolResult, registry


_DAY = re.compile(r"(\d+)")
_DEFAULT_FAMILIES = CURVE_FAMILIES[:3]


def curve_business_parameters(arguments):
    parameters={'zero_values':arguments.get('zero_values','exclude')}
    for argument,business,default in (('value_scale','curve_value_scale','unknown'),
            ('compare_weights','curve_compare_weights',False),('weight_col','curve_weight_col',''),
            ('mature_through_col','curve_mature_through_col',''),('scenario_points','scenario_points',None),
            ('families','curve_families',None)):
        if arguments.get(argument,default)!=default and arguments.get(argument):parameters[business]=arguments[argument]
    return parameters


def _curve_parameters(mode, arguments):
    """The original applied curve configuration."""
    parameters={'mode':mode,'zero_values':arguments.get('zero_values','exclude')}
    for key,default in (('weight_col',''),('mature_through_col',''),('value_scale','unknown'),('compare_weights',False),
                        ('families',None)):
        value=arguments.get(key,default)
        if value!=default:parameters[key]=value
    return parameters


def _curve_limitations(parameters, observed_x_range, *, scenario_points=None):
    """Fixed producer statements; x coverage is a coordinate, never a date."""
    limits=['拟合只描述当前观测范围，不支持外推或因果解释。',
        '零值处理是计算口径；排除零值不证明其为未观测。无法据此确定个体行为、优化ROI或选择偏差大小。']
    if observed_x_range is not None:
        limits.append(f'实际观测 x 范围：{observed_x_range[0]:g} 至 {observed_x_range[1]:g}；拟合参数和误差仅针对这些已纳入点。')
    limits.append('聚合口径：'+('按显式人数列加权。' if parameters.get('weight_col') else '普通均值；未提供人数权重，不能解释为总体人数加权留存。'))
    limits.append('成熟范围：'+('按显式最大已观测日龄逐点筛选。' if parameters.get('mature_through_col') else '未提供最大已观测日龄列，成熟度未知；不从零值推断未到期。'))
    if scenario_points:
        limits.append('未验证参数情景只比较原拟合公式在指定 x 的数值；未来真实值未知，没有留出、回测或外部验证，不裁剪负值，不证明预测可用。')
    return limits


def _curve_series_columns(series_columns):
    return [item.strip() for item in series_columns.split(',') if item.strip()]


def _curve_method(result, arguments):
    """The original producer's same method metadata for every actual member."""
    from copy import deepcopy
    wide=bool(arguments.get('series_columns'))
    values=list(dict.fromkeys(point['column'] for point in result['points'])) if wide else [arguments['y_col']]
    method = {'method':result['method'],'status':result['status'],'effective_n':len(result['points']),
        'observed_x_range':deepcopy(result['observed_x_range']),
        'configuration':dict(result['parameters'],value_scale=arguments.get('value_scale','unknown'),
            compare_weights=arguments.get('compare_weights',False),weight_col=arguments.get('weight_col',''),
            mature_through_col=arguments.get('mature_through_col',''),
            series_columns=_curve_series_columns(arguments.get('series_columns','')),
            x_col=arguments.get('x_col',''),y_col=arguments.get('y_col','')),
        'value_fields':values,'coordinate_fields':list(values) if wide else [arguments['x_col']],
        'label_fields':[],'range_limitation_index':2 if result['observed_x_range'] is not None else None}
    if 'families' in result['parameters']:
        method['excluded_families'] = deepcopy(result.get('excluded_families', {}))
    return method


def curve_method_items(method):
    """Path/label/value/fields/grain/result path/point context of original methods."""
    import math
    from data_agent.agent.publication.contracts import fields,refs
    fields(method,{'method','status','effective_n','observed_x_range','configuration','value_fields',
        'coordinate_fields','label_fields','range_limitation_index'}, {'excluded_families'})
    config=method['configuration']
    fields(config,{'mode','zero_values','value_scale','compare_weights','weight_col','mature_through_col',
        'series_columns','x_col','y_col'}, {'families'})
    if (method['method']!='curve_family_comparison' or method['status'] not in {'supported','limited'}
            or type(method['effective_n']) is not int or method['effective_n']<0
            or config['mode'] not in {'wide_series','long_columns'} or config['zero_values'] not in {'keep','exclude'}
            or config['value_scale'] not in {'unknown','fraction','percentage_points'} or type(config['compare_weights']) is not bool):
        raise ValueError('Invalid original curve method or configuration')
    for key in ('value_fields','coordinate_fields','label_fields'):refs(method[key],limit=2048)
    refs(config['series_columns'],limit=2048)
    for key in ('weight_col','mature_through_col','x_col','y_col'):
        if not isinstance(config[key],str):raise ValueError('Invalid curve field identity')
    families = config.get('families')
    if families is not None:
        refs(families, limit=len(CURVE_FAMILIES))
        if not families or not set(families).issubset(CURVE_FAMILIES):
            raise ValueError('Invalid curve candidates')
    observed=method['observed_x_range']
    if observed is not None and (not isinstance(observed,list) or len(observed)!=2
            or any(type(v) not in {int,float} or not math.isfinite(v) for v in observed) or observed[0]>observed[1]):
        raise ValueError('Invalid actual x coordinate coverage')
    rows=[(['method'],'实际方法',method['method'],[],None,None,True),
        (['status'],'实际状态',method['status'],[],None,None,True),
        (['effective_n'],'纳入坐标点数',method['effective_n'],list(dict.fromkeys([*method['value_fields'],*method['coordinate_fields']])),
            'aggregate',['effective_n'],False),
        (['observed_x_range'],'实际观测 x 范围',observed,method['coordinate_fields'],'aggregate',['observed_x_range'],False)]
    if families is not None:
        rows.append((['configuration','families'],'明确选择的候选族',families,[],None,None,False))
        if method.get('excluded_families'):
            rows.append((['excluded_families'],'未纳入拟合的候选与原因',method['excluded_families'],[],None,None,False))
    for key,label,point in (('mode','输入布局',True),('zero_values','零值处理',True),('value_scale','呈现尺度声明',True),
            ('compare_weights','比较普通与人数加权',False),('series_columns','实际序列列',False),('x_col','x 字段',False),
            ('y_col','观测值字段',False),('weight_col','人数权重字段',True),('mature_through_col','最大已观测日龄字段',True)):
        policy=key in {'mode','zero_values','value_scale','compare_weights'};value=config[key]
        if policy or value:
            rows.append((['configuration',key],label,value,[] if policy else value if isinstance(value,list) else [value],
                None if policy else 'metadata',None if policy else ['parameters'],point))
    return rows


def curve_point_method_items(point, arguments, kind, *, members=None):
    """Only actual x for a coordinate; y diagnostics keep their real source roles."""
    from data_agent.agent.publication.contracts import encode
    key=('curve_point',kind,encode([point,arguments]))
    if members is not None and key in members:return members[key]
    keys=[('x','该点实际x坐标')]
    if kind=='quantity':
        keys += [('column','该点实际序列字段'),('n_observed','该点实际纳入观测数'),('n_excluded_zeros','该点排除零值数'),
            ('n_excluded_immature','该点未成熟排除数'),('n_excluded_invalid','该点无效值排除数'),('weight_sum','该点实际权重合计')]
    rows = [([key],label,point[key],curve_output_fields({'points':[point]},arguments,['points',0,key]))
        for key,label in keys if key in point and point[key] is not None]
    if members is not None:members[key]=rows
    return rows


def curve_input_fields(context, arguments):
    uses = {}
    def add(column, role):
        if column:
            uses.setdefault(column, set()).add(role)
    if arguments.get('series_columns'):
        for column in _curve_series_columns(arguments['series_columns']):
            add(column, 'numeric_value')
    else:
        add(arguments.get('x_col', ''), 'numeric_x')
        add(arguments.get('y_col', ''), 'numeric_value')
    add(arguments.get('weight_col', ''), 'weight')
    add(arguments.get('mature_through_col', ''), 'maturity')
    for roles in uses.values():
        roles.add('presence')
    return {arguments['name']: uses}


def curve_deliveries(context, arguments):
    from data_agent.agent.publication.contracts import ContractError
    schema=context.workspace._native_input_schema(arguments['name'])
    if schema is None:raise ContractError('dataset_missing','所选数据对象不存在。')
    wide=arguments.get('series_columns','')
    x,y=arguments.get('x_col',''),arguments.get('y_col','')
    if bool(wide)==bool(x or y) or not wide and not (x and y):
        raise ContractError('invalid_parameter','Specify series_columns, or both x_col and y_col',fault_scope='call',recoverability='correct_proposal')
    metrics=[c.strip() for c in wide.split(',')] if wide else [y]
    columns=metrics+([x] if x else [])+[arguments[k] for k in ('weight_col','mature_through_col') if arguments.get(k)]
    if any(not c or c not in schema for c in columns):
        raise ContractError('column_missing','指定曲线输入列不存在。',fault_scope='call',recoverability='correct_proposal')
    parameters=curve_business_parameters(arguments)
    scope={'datasets':[arguments['name']],'metrics':metrics,'parameters':parameters}
    kinds=['series','fit']+(['scenario'] if arguments.get('scenario_points') else [])
    result=[{'kind':kind,'scope':dict(scope,quantity='value')} for kind in kinds]
    result.append({'kind':'measurement','scope':dict(scope,quantity='count')})
    if arguments.get('compare_weights'):
        result.append({'kind':'table','scope':dict(scope,parameters=dict(parameters,curve_output='sensitivity'))})
    return result


def curve_chart_data(result):
    """The original point/fit projection, shared by producer and result reader."""
    rows=[{'x':point['x'],'actual':point['y'],
           **{fit['family']+'_fit':fit['predicted'][index] for fit in result['fits']}}
          for index,point in enumerate(result['points'])]
    return rows,{'x':'x','actual':'actual','fitted':result['best_family']+'_fit'}


def curve_output_fields(result, arguments, path):
    """Actual displayed curve members, distinct from private input dependencies."""
    series=bool(arguments.get('series_columns'))
    values=(list(dict.fromkeys(p['column'] for p in result['points'])) if series else [arguments['y_col']])
    coordinates=values if series else [arguments['x_col']]
    if len(path)==3 and path[0]=='points':
        point=result['points'][path[1]]
        value=[point['column']] if series else [arguments['y_col']]
        member=path[-1]
        if member in {'y','ordinary_mean','n_observed','n_excluded_zeros','n_excluded_invalid','column'}:return value
        if member=='x':return value if series else [arguments['x_col']]
        if member=='weight_sum':return [arguments['weight_col']] if arguments.get('weight_col') else []
        if member=='n_excluded_immature':return [arguments['mature_through_col']] if arguments.get('mature_through_col') else []
        return None
    if path==['sensitivity','max_absolute_difference']:
        return values
    fields=list(dict.fromkeys([*values,*coordinates]))
    if path==['points']:
        # The complete point table really displays weight aggregates and
        # maturity/validity counts. A numeric leaf does not display that row.
        fields.extend(arguments[key] for key in ('weight_col','mature_through_col') if arguments.get(key))
    elif path==['sensitivity'] and arguments.get('weight_col'):
        fields.append(arguments['weight_col'])  # actual displayed weight_sum
    return list(dict.fromkeys(fields))


def curve_chart_output_scope(result, arguments, selected_fields):
    """Each retained point/fit uses the actual method's selected source columns."""
    known={'x','actual',*(fit['family']+'_fit' for fit in result['fits'])}
    if not selected_fields or not set(selected_fields)<=known:raise ValueError('Unknown curve chart field')
    values=(list(dict.fromkeys(point['column'] for point in result['points'])) if arguments.get('series_columns')
            else [arguments['y_col']])
    coordinates=values if arguments.get('series_columns') else [arguments['x_col']]
    fields=([*values] if any(field!='x' for field in selected_fields) else [])
    if 'x' in selected_fields:fields.extend(coordinates)
    return {'granularity':'aggregate','fields':sorted(set(fields)),'row_scope':None}


def _fit(x: np.ndarray, y: np.ndarray, family: str):
    if np.any(x <= 0) or (family != "logarithmic" and np.any(y <= 0)):
        return None
    design = np.log(x)
    if family == "power":
        slope, intercept = np.polyfit(design, np.log(y), 1)
        predicted = np.exp(intercept + slope * design)
        formula, params = "y = a*x^b", {"a": math.exp(intercept), "b": slope}
    elif family == "exponential":
        slope, intercept = np.polyfit(x, np.log(y), 1)
        predicted = np.exp(intercept + slope * x)
        formula, params = "y = a*exp(b*x)", {"a": math.exp(intercept), "b": slope}
    elif family == 'power_exponential':
        factors = np.column_stack((np.ones(len(x)), design, x))
        coefficients, _, rank, _ = np.linalg.lstsq(factors, np.log(y), rcond=None)
        if rank != factors.shape[1] or not np.isfinite(coefficients).all():
            return None
        intercept, power, exponent = coefficients
        with np.errstate(over='ignore'):
            predicted = np.exp(factors @ coefficients)
            scale = np.exp(intercept)
        if not np.isfinite(predicted).all() or not np.isfinite(scale) or scale == 0:
            return None
        formula = 'y = a*x^b*exp(c*x)'
        params = {'a': scale, 'b': power, 'c': exponent}
    else:
        slope, intercept = np.polyfit(design, y, 1)
        predicted = intercept + slope * design
        formula, params = "y = a + b*ln(x)", {"a": intercept, "b": slope}
    residual = y - predicted
    sse = float(np.sum(residual**2))
    total = float(np.sum((y - y.mean()) ** 2))
    return {
        "family": family,
        "formula": formula,
        "parameters": {key: round(float(value), 8) for key, value in params.items()},
        "sse": round(sse, 10),
        "r_squared": round(1 - sse / total, 8) if total else 0.0,
        "mean_residual": round(float(residual.mean()), 10),
        "max_abs_residual": round(float(np.abs(residual).max()), 10),
        "predicted": [float(value) for value in predicted],
        "residuals": [float(value) for value in residual],
    }


def _curve_selection(df, raw_values, x, *, zero_values, mature_through_col):
    values = pd.to_numeric(raw_values, errors="coerce")
    mature = pd.Series(True, index=df.index)
    if mature_through_col:
        through = pd.to_numeric(df[mature_through_col], errors="coerce")
        if not (through.notna() & np.isfinite(through) & (through >= 0)).all():
            raise ValueError("最大已观测日龄列含未知、非有限或负值，无法核定成熟范围")
        mature = through >= x
    valid = np.isfinite(values).fillna(False)
    excluded_zeros = int((mature & valid & (values == 0)).sum()) if zero_values == "exclude" else 0
    selected = mature & valid
    if zero_values == "exclude":
        selected &= values != 0
    return values,mature,valid,selected,excluded_zeros


def _aggregate_point(df, raw_values, x, *, zero_values, weight_col, mature_through_col, compare_weights=False):
    values,mature,valid,selected,excluded_zeros=_curve_selection(df,raw_values,x,
        zero_values=zero_values,mature_through_col=mature_through_col)
    observed = values[selected]
    if observed.empty:
        return None
    weight_sum = None
    if weight_col:
        weights = pd.to_numeric(df.loc[selected, weight_col], errors="coerce")
        if not (weights.notna() & np.isfinite(weights) & (weights > 0)).all():
            raise ValueError("有效观测的人数权重含未知、非有限或非正值，无法计算人数加权均值")
        weight_sum = float(weights.sum())
        if not math.isfinite(weight_sum):
            raise ValueError("有效观测的人数权重合计非有限，无法计算人数加权均值")
        y = float(np.sum(observed * (weights / weight_sum)))
    else:
        y = float(observed.mean())
    point = {"x": float(x), "y": y, "n_observed": int(selected.sum()),
            "n_excluded_zeros": excluded_zeros, "n_excluded_immature": int((~mature).sum()),
            "n_excluded_invalid": int((mature & ~valid).sum()), "weight_sum": weight_sum}
    if compare_weights:
        point["ordinary_mean"] = float(observed.mean())
    return point


def _curve_point_groups(df, *, series_columns='', x_col='', y_col=''):
    """Original groups plus physical row positions; duplicate labels are intact."""
    if series_columns:
        columns=_curve_series_columns(series_columns)
        missing=sorted(set(columns)-set(df.columns))
        if missing:raise ValueError(f'列不存在: {missing}')
        for position,column in enumerate(columns,1):
            match=_DAY.search(column)
            x=float(match.group(1)) if match else float(position)
            yield x,column,df,np.arange(len(df))
    else:
        if x_col not in df.columns or y_col not in df.columns:
            raise ValueError(f'列不存在。可用: {list(df.columns)}')
        x_values=pd.to_numeric(df[x_col],errors='coerce')
        finite=np.isfinite(x_values)
        positions=np.flatnonzero(finite.fillna(False).to_numpy(dtype=bool))
        grouped=df.loc[finite].groupby(x_values)
        for x,group in grouped:
            yield float(x),y_col,group,positions[grouped.indices[x]]


def _curve_points(df, *, series_columns="", x_col="", y_col="", zero_values="exclude", weight_col="", mature_through_col="", compare_weights=False):
    points=[]
    for x,column,group,_ in _curve_point_groups(df,series_columns=series_columns,x_col=x_col,y_col=y_col):
        point=_aggregate_point(group,group[column],x,zero_values=zero_values,weight_col=weight_col,
            mature_through_col=mature_through_col,compare_weights=compare_weights)
        if point is not None:points.append(dict(point,column=column) if series_columns else point)
    return points,'wide_series' if series_columns else 'long_columns'


def _curve_publication_row_groups(frame,arguments):
    """Existing method's actual public-member rows; no fitting or new date DSL.

    A full point table includes exclusions. Values/fits/plots use only the
    retained observations. Positions, not source index labels, bind the rows.
    """
    rows=[]
    for x,column,group,positions in _curve_point_groups(frame,
            **{key:arguments.get(key,'') for key in ('series_columns','x_col','y_col')}):
        _,_,_,selected,_=_curve_selection(group,group[column],x,
            zero_values=arguments.get('zero_values','exclude'),mature_through_col=arguments.get('mature_through_col',''))
        if selected.any():rows.append((positions[selected.to_numpy(dtype=bool)],positions))
    return rows


def curve_publication_positions(frame,arguments,result_path,*,groups=None):
    from data_agent.agent.delivery_contracts import RESULT_FIELDS
    if (not isinstance(result_path,list) or not result_path
            or result_path[0] not in {*RESULT_FIELDS['curve_fitting'],'observed_x_range','chart_data'}):return None
    if result_path==['parameters']:return np.array([],dtype=int)
    rows=_curve_publication_row_groups(frame,arguments) if groups is None else groups
    if len(result_path)>1 and result_path[0]=='points':
        if len(result_path)!=3 or type(result_path[1]) is not int:return None
        index,member=result_path[1:]
        if not 0<=index<len(rows):return None
        if member in {'x','y','ordinary_mean','weight_sum','n_observed'}:positions=rows[index][0]
        elif member in {'n_excluded_zeros','n_excluded_immature','n_excluded_invalid'}:positions=rows[index][1]
        else:return None
    else:
        column=1 if result_path==['points'] else 0
        positions=np.unique(np.concatenate([row[column] for row in rows])) if rows else np.array([],dtype=int)
    return np.asarray(positions,dtype=int)


def _weight_sensitivity(points):
    rows = [{"x": p["x"], "ordinary_mean": p["ordinary_mean"], "weighted_mean": p["y"],
             "absolute_difference": abs(p["ordinary_mean"]-p["y"]),
             "n_observed": p["n_observed"], "weight_sum": p["weight_sum"]} for p in points]
    maximum = max((p["absolute_difference"] for p in rows), default=None)
    return {"points": rows, "max_absolute_difference": maximum,
            "max_difference_x": [p["x"] for p in rows if p["absolute_difference"] == maximum],
            "comparison": "ordinary_vs_population_weighted_same_observations"}


@registry.register(
    name="curve_fitting",
    input_fields=curve_input_fields,
    description="默认比较幂律、指数和对数。用 families 明确选择候选范围，可选幂律×指数混合曲线。拟合仅描述观测区间；显式 scenario_points 可计算未验证参数情景。返回实际/拟合序列，可用详情引用实绘。",
    output_contract=MINIMAL_PRODUCT_CONTRACTS["curve_fitting"],
    declare=curve_deliveries,
    schema_overrides={
        "source_declaration": {"type": "object", "additionalProperties": False,
            "required": ["source_ref", "scale"], "properties": {
                "source_ref": request_source_reference_schema(),
                "scale": {"type": "string", "enum": ["fraction", "percentage_points", "raw", "unconfirmed"]}},
            "description": "可选的原问源尺度声明。引用当前request_source的准确位置；含义由原一次发布审核核，不冒充真实卡回复，不改拟合数值或授权。长表name/y_col绑定实际对象与列。"},
        "name": {"description": "数据集名称"},
        "series_columns": {"description": "宽表序列列，逗号分隔；列名中的数字作为 x"},
        "x_col": {"description": "长表 x 列（与 y_col 同时使用）"},
        "y_col": {"description": "长表 y 列（与 x_col 同时使用）"},
        "zero_values": {"description": "先按记录处理零值，再聚合；零值业务含义仍未知", "enum": ["exclude", "keep"]},
        "value_scale": {"enum":["unknown","fraction","percentage_points"],"description":"本次实际计算的声明呈现口径；原值及源单位证据不改，不代表原表单位已验证。"},
        "compare_weights": {"type":"boolean","description":"显式比较同一成熟/零值筛选后的普通与人数加权均值、逐点绝对差和最大差；需要weight_col，不重复拟合。"},
        "weight_col": {"description": "显式 cohort 人数列；仅对成熟且按零值口径保留的有效观测加权。省略使用普通均值，不推断人数。"},
        "mature_through_col": {"description": "显式每条 cohort 最大已观测日龄列；仅纳入 x 不大于该值的记录。省略不推断成熟度，零值业务含义仍未知。"},
        "scenario_points": {"type":"array","items":{"type":"number","exclusiveMinimum":0},"maxItems":16,"uniqueItems":True,"description":"明确请求的未验证参数情景 x 点；省略不计算。不代表未来真实值，不升级为已验证预测。"},
        'families': {'type': 'array', 'minItems': 1, 'uniqueItems': True, 'items': {'enum': list(CURVE_FAMILIES)},
                     'description': '候选族范围，power_exponential 为幂律×指数，只有明确选用才纳入。'},
    },
)
def curve_fitting(name: str, series_columns: str = "", x_col: str = "", y_col: str = "", zero_values: str = "exclude", scenario_points: list[float] | None = None, weight_col: str = "", mature_through_col: str = "", value_scale: str = "unknown", compare_weights: bool = False, source_declaration: dict | None = None, families: list[str] | None = None) -> ToolResult:
    df, error = get_df(name)
    if error:
        return ToolResult(summary=error, data={"error":error,"error_type":"curve_validation","fault_scope":"call","recoverability":"correct_proposal"})
    if zero_values not in {"exclude", "keep"}:
        return ToolResult(summary="zero_values must be exclude or keep", data={"error":"zero_values must be exclude or keep","error_type":"curve_validation","fault_scope":"call","recoverability":"correct_proposal"})
    if families is not None and (not isinstance(families, list) or not families
            or any(name not in CURVE_FAMILIES for name in families) or len(set(families)) != len(families)):
        return ToolResult.from_str(json.dumps({'error': '候选族须为明确、有效且不重复的曲线族。',
            'error_type': 'curve_validation', 'fault_scope': 'call', 'recoverability': 'correct_proposal'}, ensure_ascii=False))
    if bool(series_columns) == bool(x_col or y_col):
        return ToolResult(summary="Specify series_columns, or both x_col and y_col", data={"error":"Specify series_columns, or both x_col and y_col","error_type":"curve_validation","fault_scope":"call","recoverability":"correct_proposal"})
    if scenario_points is not None and (not isinstance(scenario_points,list) or len(scenario_points)>16 or any(type(v) not in {int,float} or not math.isfinite(v) or v<=0 for v in scenario_points) or len(set(scenario_points))!=len(scenario_points)):
        return ToolResult(summary="scenario_points must contain at most 16 unique finite positive x values", data={"error":"scenario_points must contain at most 16 unique finite positive x values","error_type":"curve_validation","fault_scope":"call","recoverability":"correct_proposal"})
    if value_scale not in ("unknown", "fraction", "percentage_points"):
        return ToolResult(summary="value_scale must be unknown, fraction or percentage_points", data={"error":"value_scale must be unknown, fraction or percentage_points","error_type":"curve_validation","fault_scope":"call","recoverability":"correct_proposal"})
    if type(compare_weights) is not bool or (compare_weights and not weight_col):
        return ToolResult(summary="compare_weights须为布尔值；显式比较需要人数权重列", data={"error":"compare_weights须为布尔值；显式比较需要人数权重列","error_type":"curve_validation","fault_scope":"call","recoverability":"correct_proposal"})
    for column in (weight_col, mature_through_col):
        if not isinstance(column, str):
            return ToolResult(summary="人数权重列与最大已观测日龄列必须为列名字符串，无法核定所指定列", data={"error":"人数权重列与最大已观测日龄列必须为列名字符串，无法核定所指定列","error_type":"curve_validation","fault_scope":"call","recoverability":"correct_proposal"})
        if column and column not in df.columns:
            return ToolResult(summary=f"列不存在: {column}", data={"error":f"列不存在: {column}","error_type":"curve_validation","fault_scope":"call","recoverability":"correct_proposal"})
    try:
        points, mode = _curve_points(df, series_columns=series_columns, x_col=x_col, y_col=y_col,
                                    zero_values=zero_values, weight_col=weight_col,
                                    mature_through_col=mature_through_col, compare_weights=compare_weights)
    except ValueError as exc:
        return ToolResult(summary=str(exc), data={"error":str(exc),"error_type":"curve_validation","fault_scope":"call","recoverability":"correct_proposal"})
    parameters = _curve_parameters(mode,dict(zero_values=zero_values,weight_col=weight_col,
        mature_through_col=mature_through_col,value_scale=value_scale,compare_weights=compare_weights,families=families))
    observed_range=[min(p['x'] for p in points),max(p['x'] for p in points)] if points else None
    receipt = method_receipt(name, method="curve_family_comparison", status="limited", effective_n=len(points),
        parameters=parameters, limitations=_curve_limitations(parameters,observed_range,scenario_points=scenario_points if len(points)>=5 else None), claim_ceiling="descriptive")
    receipt["zero_value_semantics"] = "unknown"
    if compare_weights:
        receipt["sensitivity"] = _weight_sensitivity(points)
    receipt['observed_x_range']=observed_range
    def finish(summary):
        receipt['curve_observation']=_curve_method(receipt,dict(series_columns=series_columns,
            x_col=x_col,y_col=y_col,value_scale=value_scale,compare_weights=compare_weights,
            weight_col=weight_col,mature_through_col=mature_through_col))
        from data_agent.tools.data_understand import _observed_date_scope
        observations = {
            'dataset': name, 'source_rows': len(df), 'observation_window': _observed_date_scope(df),
            'aggregation': 'weighted_mean' if weight_col else 'mean', 'weight_column': weight_col,
            'zero_values': zero_values, 'mature_through_column': mature_through_col,
            'points': [{key: point[key] for key in ('x', 'y', 'n_observed', 'weight_sum')} for point in points],
        }
        return ToolResult(summary=summary + '\n' + json.dumps(observations, ensure_ascii=False, separators=(',', ':')),
                          data=receipt)
    if len(points) < 5:
        receipt.update(reason_code="insufficient_points", points=points, fits=[])
        if families:
            receipt['excluded_families'] = dict.fromkeys(families, '至少需要 5 个不同 x')
        return finish("可用拟合点不足（至少需要 5 个不同 x）")
    x = np.asarray([point["x"] for point in points], dtype=float)
    y = np.asarray([point["y"] for point in points], dtype=float)
    fits, excluded = [], {}
    for family in families or _DEFAULT_FAMILIES:
        result = _fit(x, y, family)
        if result is None:
            excluded[family] = ('需要 x、y 为正且混合拟合可识别并产生有限值' if family == 'power_exponential'
                                else 'requires x > 0 and, for power/exponential, y > 0')
        else:
            fits.append(result)
    fits.sort(key=lambda item: item["r_squared"], reverse=True)
    status = "supported" if fits and fits[0]["r_squared"] >= 0.5 else "limited"
    receipt.update(status=status, reason_code="curve_described" if status == "supported" else "no_family_describes_series", points=points, fits=fits, excluded_families=excluded, best_family=fits[0]["family"] if fits else "")
    if scenario_points:
        scenarios=[]
        for point in scenario_points:
            for fit in fits:
                a,b=(fit["parameters"][key] for key in ("a","b"))
                row={"x":point,"family":fit["family"],"parameters":fit["parameters"],
                     "r_squared":fit["r_squared"],"observed_x_range":[float(x.min()),float(x.max())],
                     "validation":"none","status":"unvalidated"}
                try:
                    if fit['family'] == 'power_exponential':
                        value = a * point**b * math.exp(fit['parameters']['c'] * point)
                    else:
                        value=a*math.exp(b*point) if fit["family"]=="exponential" else a*point**b if fit["family"]=="power" else a+b*math.log(point)
                    if not math.isfinite(value): raise ValueError("nonfinite scenario")
                    row["value"]=value
                except (ValueError,OverflowError):
                    row.update(value=None,status="unavailable",reason="原参数在所请求点无法产生有限值")
                scenarios.append(row)
        receipt["scenarios"]=scenarios
    receipt['chart_data'],receipt['chart_columns']=curve_chart_data(receipt)
    summary = f"最佳描述曲线: {receipt['best_family'] or '无'}；有效点 {len(points)}。"
    return finish(summary)
