"""Explicit, copy-on-write time alignment across existing workspace datasets."""
from __future__ import annotations

import math
import pandas as pd

from data_agent.session.workspace import workspace
from data_agent.tools.registry import ToolResult, registry, field_uses
from data_agent.agent.publication.contracts import ContractError


def _synthesis_parameters(arguments):
    names = [item.strip() for item in arguments['datasets'].split(',') if item.strip()]
    pairs = [item.strip() for item in arguments['metrics'].split(',') if item.strip()]
    if len(names) < 2 or len(set(names)) != len(names) or 'date' in names:
        raise ContractError('invalid_parameter','至少指定两个不重复的数据集；来源名称不能与输出日期列 date 冲突。',fault_scope='call',recoverability='correct_proposal')
    metric_map = {}
    for pair in pairs:
        if ':' not in pair:
            raise ContractError('invalid_parameter','metrics 必须使用 dataset:metric 格式。',fault_scope='call',recoverability='correct_proposal')
        dataset, metric = (part.strip() for part in pair.split(':', 1))
        if not dataset or not metric or dataset in metric_map:
            raise ContractError('invalid_parameter','每个来源必须且只能声明一个非空指标，不能重复或覆盖。',fault_scope='call',recoverability='correct_proposal')
        metric_map[dataset] = metric
    if set(names) != set(metric_map):
        raise ContractError('invalid_parameter','每个数据集必须指定一个 metric，不能遗漏或包含其他来源。',fault_scope='call',recoverability='correct_proposal')
    date_col = arguments['date_col']
    if not isinstance(date_col, str) or not date_col.strip():
        raise ContractError('invalid_parameter','date_col 必须为明确的日期列。',fault_scope='call',recoverability='correct_proposal')
    if arguments.get('save_as'):
        from data_agent.session.workspace import validate_dataset_alias
        try:validate_dataset_alias(arguments['save_as'])
        except ValueError as exc:raise ContractError('invalid_parameter',str(exc),fault_scope='call',recoverability='correct_proposal') from exc
    return names, metric_map


def synthesis_input_fields(context, arguments):
    names, metrics = _synthesis_parameters({'date_col':'日期', **arguments})
    date = arguments.get('date_col', '日期')
    return {name: field_uses(time=[date], numeric_value=[metrics[name]], presence=[date, metrics[name]]) for name in names}


def _synthesis_dates(name, frame, date_col, metric):
    if frame is None:
        raise ValueError(f"数据集 '{name}' 不存在或不在当前任务范围。")
    if list(frame.columns).count(date_col) != 1 or list(frame.columns).count(metric) != 1:
        raise ValueError(f"数据集 '{name}' 的日期或指标列缺失或重复。")
    dates = pd.to_datetime(frame[date_col], errors='coerce')
    try:
        timezone = str(dates.dt.tz) if dates.dt.tz is not None else None
    except AttributeError:
        raise ValueError('日期包含混合或无法确定的时区；请先明确同一业务时区。') from None
    return dates,timezone


def _synthesis_valid(frame, dates, date_col, metric):
    """The original finite selection, preserving raw timestamps for proof."""
    numbers = pd.to_numeric(frame[metric], errors='coerce')
    finite = numbers.map(lambda value: not pd.isna(value) and math.isfinite(value))
    valid = dates.notna() & finite
    observation = {
        'rows': int(len(frame)), 'effective_rows': int(valid.sum()), 'excluded_rows': int((~valid).sum()),
        'missing_dates': int(frame[date_col].isna().sum()),
        'invalid_dates': int((frame[date_col].notna() & dates.isna()).sum()),
        'missing_values': int(frame[metric].isna().sum()),
        'nonnumeric_values': int((frame[metric].notna() & numbers.isna()).sum()),
        'nonfinite_values': int((numbers.notna() & ~finite).sum()),
        'reason_counts_may_overlap': True,
    }
    return numbers,valid,observation


def _time_synthesis_result(frames, identities, arguments):
    """One original sum/outer-alignment owner, shared with host revalidation."""
    from pandas.api.types import is_integer_dtype
    names, metric_map = _synthesis_parameters(arguments)
    series, coverage, observation, timezones, contributions = [], {}, {}, set(), {}
    for name in names:
        frame = frames.get(name)
        date_col, metric = arguments['date_col'], metric_map[name]
        dates,timezone = _synthesis_dates(name,frame,date_col,metric)
        timezones.add(timezone)
        if len(timezones) > 1:
            raise ValueError('各来源必须使用同一时区，不能混合有/无时区或不同业务时区。')
        numbers,valid,observation[name] = _synthesis_valid(frame,dates,date_col,metric)
        count = observation[name]['effective_rows']
        if not count:
            raise ValueError(f"数据集 '{name}' 没有可用的有限日期/数值观测。")
        # These observations belong to the same finite contributors as the
        # original sum. Bounds describe observed instants, never a filled span.
        contributions[name] = {day.isoformat(): {
            'day':day.isoformat(),'date_column':date_col,'metric_column':metric,'effective_rows':int(len(times)),
            'time_range':{'start':times.min().isoformat(),'end':times.max().isoformat()},
        } for day,times in dates.loc[valid].groupby(dates.loc[valid].dt.normalize())}
        working = pd.DataFrame({'date': dates.loc[valid].dt.normalize(), name: numbers.loc[valid]})
        # Integer addition must not wrap at int64; floating sums retain pandas' algorithm.
        if is_integer_dtype(working[name].dtype):
            working[name] = working[name].astype(object)
        daily = working.groupby('date', as_index=False)[name].sum(min_count=1).sort_values('date')
        if any(not math.isfinite(value) for value in daily[name]):
            raise ValueError(f"数据集 '{name}' 的日合计不可有限表达。")
        daily[name] = daily[name].astype(object)
        coverage[name] = {
            'metric': metric, 'rows': int(len(frame)), 'effective_rows': count,
            'start': daily['date'].min().isoformat(), 'end': daily['date'].max().isoformat(),
            'distinct_dates': int(len(daily)), 'timezone': timezone,
        }
        series.append(daily)
    aligned = series[0]
    for item in series[1:]:
        aligned = aligned.merge(item, on='date', how='outer', validate='one_to_one')
    aligned = aligned.sort_values('date').reset_index(drop=True)
    missing = {name: int(aligned[name].isna().sum()) for name in names}
    records = []
    for values in aligned.itertuples(index=False, name=None):
        row = {'date': values[0].isoformat()}
        for name, value in zip(names, values[1:]):
            row[name] = None if pd.isna(value) else value.item() if hasattr(value, 'item') else value
        records.append(row)
    # Keep the actual derived frame numeric as well as preserving exact values.
    # Object dtype is only needed for integer totals beyond pandas integer ranges.
    from numbers import Integral
    for name in names:
        observed = aligned[name].dropna().tolist()
        if all(isinstance(value, Integral) for value in observed):
            low, high = min(observed), max(observed)
            dtype = 'Int64' if -(2**63) <= low and high < 2**63 else 'UInt64' if low >= 0 and high < 2**64 else None
        else:
            dtype = 'Float64'
        if dtype is not None:
            aligned[name] = pd.array(aligned[name], dtype=dtype)
    gaps = [f"{name} 排除 {row['excluded_rows']} 条记录，原范围未完整覆盖。" for name, row in observation.items() if row['excluded_rows']]
    if any(missing.values()):
        gaps.append('来源在部分对齐日期没有有效观测；对应值未知，不补零。')
    result = {
        'method_contract': 'multi_file_time_synthesis.v1', 'status': 'partial' if gaps else 'supported',
        'date_col': arguments['date_col'], 'source_datasets': names,
        'source_identities': {name: identities[name] for name in names},
        'parameters': {'date_col': arguments['date_col'], 'metric_map': metric_map, 'grain': 'calendar_day', 'timezone': next(iter(timezones))},
        'coverage': coverage, 'observation': observation, 'aligned_rows': int(len(aligned)),
        'aligned_data': records,
        'aligned_contributions': [{name:contributions[name][row['date']] for name in names if row[name] is not None} for row in records],
        'missing_aligned_dates': missing, 'completion_gaps': gaps,
        'limitations': ['按各来源同一明确时区的自然日求和并外对齐；无时区输入按其自然日。',
                        '仅对有限有效观测求和；排除原因可能重叠，联合排除数独立披露。',
                        '未观测值保持未知；真实观测零保留零；不推断业务 join、跨来源可加性或因果。'],
        'claim_ceiling': 'descriptive',
    }
    result['synthesis_method']=_synthesis_method_details(result)
    return aligned, result


def synthesis_deliveries(context, arguments):
    names,metrics=_synthesis_parameters(arguments)
    deliveries=[{'kind':'series' if output=='aligned_data' else 'measurement' if output=='aligned_rows' else 'table',
        'scope':{'datasets':names,'metrics':list(dict.fromkeys(metrics.values())),
            **({'quantity':'count'} if output=='aligned_rows' else {}),
            'parameters':{'synthesis_date_col':arguments['date_col'],'synthesis_metrics':metrics,'synthesis_output':output}}}
        for output in ('aligned_data','aligned_rows','coverage','observation','missing_aligned_dates')]
    if arguments.get('save_as'):
        from data_agent.agent.operation_effects import operation_deliveries
        deliveries+=operation_deliveries(context,arguments,'synthesize_time_series')
    return deliveries


def _synthesis_method_details(result):
    """The same verified method summary for results and the saved-object effect."""
    from copy import deepcopy
    method={'method':'calendar_day_sum_outer_alignment','status':result['status'],
        'date_column':result['date_col'],'source_datasets':list(result['source_datasets']),
        'metric_map':deepcopy(result['parameters']['metric_map']),'grain':result['parameters']['grain'],
        'timezone':result['parameters']['timezone'],'coverage':deepcopy(result['coverage']),
        'observation':deepcopy(result['observation']),'aligned_rows':result['aligned_rows'],
        'missing_aligned_dates':deepcopy(result['missing_aligned_dates'])}

    synthesis_method_items(method)
    return method

_SYNTHESIS_COVERAGE_ITEMS=(('start','有效日覆盖起点','date'),('end','有效日覆盖终点','date'),
    ('distinct_dates','有效自然日数','both'))
_SYNTHESIS_OBSERVATION_ITEMS=(('rows','原始源行数','none'),('effective_rows','有效输入行数','both'),
    ('excluded_rows','联合排除行数','both'),('missing_dates','日期缺失行数','date'),
    ('invalid_dates','无效日期行数','date'),('missing_values','数值缺失行数','metric'),
    ('nonnumeric_values','非数值排除行数','metric'),('nonfinite_values','非有限数值排除行数','metric'))


def synthesis_method_items(method):
    """One source-owned shape and members: path/label/value/source/fields/result path/brief."""
    from data_agent.agent.publication.contracts import fields,text
    fields(method,{'method','status','date_column','source_datasets','metric_map','grain','timezone',
        'coverage','observation','aligned_rows','missing_aligned_dates'})
    names=method['source_datasets']
    if (method['method']!='calendar_day_sum_outer_alignment' or method['status'] not in {'supported','partial'}
            or method['grain']!='calendar_day' or not isinstance(names,list) or len(names)<2
            or len(set(names))!=len(names) or type(method['aligned_rows']) is not int or method['aligned_rows']<1):
        raise ValueError('Invalid original calendar-day outer alignment method')
    text(method['date_column'],limit=2048)
    if method['timezone'] is not None:text(method['timezone'],limit=2048)
    for key in ('metric_map','coverage','observation','missing_aligned_dates'):fields(method[key],set(names))
    for name in names:
        text(name,limit=2048);text(method['metric_map'][name],limit=2048)
        coverage=method['coverage'][name];audit=method['observation'][name]
        fields(coverage,{'metric','rows','effective_rows','start','end','distinct_dates','timezone'})
        if coverage['metric']!=method['metric_map'][name] or coverage['timezone']!=method['timezone']:
            raise ValueError('Original per-source metric or timezone mismatch')
        for key in ('start','end'):text(coverage[key],limit=128)
        fields(audit,{key for key,_,_ in _SYNTHESIS_OBSERVATION_ITEMS}|{'reason_counts_may_overlap'})
        counts=[coverage[key] for key in ('rows','effective_rows','distinct_dates')]
        counts += [value for key,value in audit.items() if key!='reason_counts_may_overlap']
        counts.append(method['missing_aligned_dates'][name])
        if audit['reason_counts_may_overlap'] is not True or any(type(value) is not int or value<0 for value in counts):
            raise ValueError('Invalid original stage count or overlapping exclusion role')
    date=method['date_column']
    rows=[([key],label,method[key],None,None,None,True) for key,label in
        (('method','实际对齐方法'),('status','实际方法状态'),('grain','实际聚合粒度'),('timezone','实际共同数据时区'))]
    rows += [(['date_column'],'实际输入日期字段',date,names,[date],['parameters'],True),
        (['aligned_rows'],'对齐行数',method['aligned_rows'],None,None,['aligned_rows'],True)]
    for name in names:
        metric=method['metric_map'][name];roles={'date':[date],'metric':[metric],'none':[],'both':[date,metric]}
        rows.append((['metric_map',name],'实际指标字段',metric,name,[metric],['parameters'],True))
        for kind,items in (('coverage',_SYNTHESIS_COVERAGE_ITEMS),('observation',_SYNTHESIS_OBSERVATION_ITEMS)):
            for key,label,role in items:
                path=[kind,name,key]
                rows.append((path,label,method[kind][name][key],name,roles[role],path,
                    kind=='coverage' or key=='effective_rows'))
        path=['missing_aligned_dates',name]
        rows.append((path,'对齐并集中无有效观测的日数',method['missing_aligned_dates'][name],None,None,path,False))
    return rows


def synthesis_contribution_items(detail, *, members=None):
    """The same real daily member roles used for display and qualification."""
    from copy import deepcopy
    from data_agent.agent.publication.contracts import encode
    key=('synthesis_contribution',encode(detail))
    if members is not None and key in members:return members[key]
    date=detail['date_column'];metric=detail['metric_column']
    rows = [(['day'],'所引值的自然日坐标',detail['day'],[date]),
        (['date_column'],'本源实际时间字段',date,[date]),(['metric_column'],'本源实际指标字段',metric,[metric]),
        (['effective_rows'],'本源该日有效贡献行数',detail['effective_rows'],[date,metric]),
        (['time_range'],'本源该日实际贡献时刻边界',deepcopy(detail['time_range']),[date])]
    if members is not None:members[key]=rows
    return rows


def synthesis_output_fields(method, path, source):
    """Real source fields of an original output, never a cross-source union."""
    if source not in method['metric_map'] or not path:return None
    if path==['parameters']:return []
    if path[0]=='aligned_rows':return [method['date_column']]
    if path[0]=='missing_aligned_dates' and len(path)==2 and source!=path[1]:
        return [method['date_column']]  # the other source supplies alignment coordinates
    if path[0] in {'aligned_data','coverage','observation','missing_aligned_dates'}:
        return list(dict.fromkeys([method['date_column'],method['metric_map'][source]]))
    return None


@registry.register(
    name="synthesize_time_series",
    input_fields=synthesis_input_fields,
    declare=synthesis_deliveries,
    description="按共同明确时区的自然日求和并外对齐，完整返回各来源数值、有限有效范围和未知值；混合时区拒绝，save_as 可创建多父派生表，不推断业务 join。",
    schema_overrides={
        "datasets": {"description": "数据集名称，逗号分隔"},
        "date_col": {"description": "各数据集共有的日期列"},
        "metrics": {"description": "dataset:metric 逗号分隔，例如 banner:广告收入,iap:内购收入"},
        "save_as": {"description": "可选派生数据集名称；为空只返回对齐结果"},
    },
)
def synthesize_time_series(datasets: str, date_col: str = "日期", metrics: str = "", save_as: str = "") -> ToolResult:
    arguments = dict(datasets=datasets, date_col=date_col, metrics=metrics, save_as=save_as)
    try:
        names, metric_map = _synthesis_parameters(arguments)
        frames = {name: workspace.get(name) for name in names}
        identities = {name: workspace.get_data_identity(name) for name in names}
        aligned, result = _time_synthesis_result(frames, identities, arguments)
    except ContractError:
        raise
    except (ValueError, TypeError, OverflowError) as exc:
        raise ContractError('invalid_synthesis_input', str(exc),
                            fault_scope='call', recoverability='correct_proposal') from exc
    if save_as:
        message = workspace.derive_multi(names, save_as, aligned, expression=f'date-aligned daily sums: {metric_map}')
        if message.startswith('Error:'):
            return ToolResult(summary=message, data={'error': message, 'error_type': 'synthesis_save_failed'})
        result.update(dataset=save_as, derived_dataset=save_as, derived_identity=workspace._publication_data_identity(save_as))
    return ToolResult(summary='已按自然日汇总并外对齐；完整数值、有效范围和未知值已披露。', data=result)
