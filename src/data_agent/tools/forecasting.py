"""One original ordered-holdout forecast owner, shared with storage verification."""
from __future__ import annotations
import numpy as np
import pandas as pd
from data_agent.tools.method_contract import method_receipt


def _forecast_selection(frame, target_col, date_col):
    """The producer's original finite row selection, before timestamp sums."""
    dates=pd.to_datetime(frame[date_col],errors="coerce");values=pd.to_numeric(frame[target_col],errors="coerce")
    numeric=values.to_numpy(dtype=float,na_value=np.nan);finite=np.isfinite(numeric)
    valid=dates.notna() & values.notna() & finite
    return dates,numeric,valid


def _forecast_input(frame, target_col, date_col):
    """The original finite selection and same-timestamp sum; never fit models."""
    if frame.columns.duplicated().any():raise ValueError("重名列不能确定预测输入。")
    if target_col not in frame.columns or date_col not in frame.columns:raise ValueError(f"列不存在。可用: {list(frame.columns)}")
    if date_col==target_col:raise ValueError("预测时间列与数值列必须不同。")
    dates,numeric,valid=_forecast_selection(frame,target_col,date_col)
    values=pd.to_numeric(frame[target_col],errors="coerce");finite=np.isfinite(numeric)
    data=pd.DataFrame({"date":dates[valid],"value":numeric[valid]}).sort_values("date")
    effective=len(data);group_counts=data.groupby("date").size()
    data=data.groupby("date",as_index=False)["value"].sum()
    if not np.isfinite(data["value"].to_numpy(dtype=float)).all():raise ValueError("同时间求和产生非有限值，未生成预测。")
    deltas=data["date"].diff().dropna();equal=bool(len(deltas) and deltas.nunique()==1)
    observation={"source_rows":len(frame),"effective_rows":effective,"excluded_rows":len(frame)-effective,
        "missing_date":int(frame[date_col].isna().sum()),"invalid_date":int((frame[date_col].notna() & dates.isna()).sum()),
        "missing_value":int(frame[target_col].isna().sum()),"non_numeric_value":int((frame[target_col].notna() & values.isna()).sum()),
        "nonfinite_value":int((values.notna() & ~finite).sum()),"time_points":len(data),
        "collapsed_duplicate_rows":effective-len(data),"duplicate_timestamp_groups":int((group_counts>1).sum()),
        "duplicate_aggregation":"sum","timestamp_aggregation":[{"date":date.isoformat(),"input_rows":int(count)} for date,count in group_counts.items()],
        "equal_intervals":equal if len(data)>=2 else None,"interval":str(deltas.iloc[0]) if equal else None}
    return data,observation,deltas,equal


def _forecast_split(data, horizon):
    train,validation=data.iloc[:-horizon],data.iloc[-horizon:]
    split={'training_points':len(train),'validation_points':len(validation),
        'training_range':{'start':train.date.iloc[0].isoformat(),'end':train.date.iloc[-1].isoformat()},
        'validation_range':{'start':validation.date.iloc[0].isoformat(),'end':validation.date.iloc[-1].isoformat()}}
    return train,validation,split


def _backtested_forecast_result(frame, name, target_col, date_col, periods, identity):
    data,observation,deltas,equal=_forecast_input(frame,target_col,date_col)
    limits=["预测为短期统计外推，不构成保证或因果结论。","候选模型仅在当前时间范围内以有序留出误差比较，未来误差未经验证。",
        "区间为未校准的残差启发带：1.96乘留出残差样本标准差，不表示95%预测覆盖；未来不确定性未经验证。",
        "缺失、坏日期、非数值和非有限记录排除；重复时间的有限观测按原算法求和，不补值，不解释缺失的业务含义。"]
    gaps=[f"原范围{observation['source_rows']}条中排除{observation['excluded_rows']}条；仅有效范围已计算，原范围未完整覆盖。"] if observation["excluded_rows"] else []
    params={"date_col":date_col,"target_col":target_col,"periods":periods}
    date_range={"start":data.date.iloc[0].isoformat(),"end":data.date.iloc[-1].isoformat()} if len(data) else None
    interval={"method":"uncalibrated_residual_heuristic","multiplier":1.96,"residual_count":0,"residual_std":None,"coverage_probability":None,"future_uncertainty_validated":False}
    split=None
    def receipt(method,status,reason="",extra_limits=()):
        r=method_receipt(name,method=method,status=status,effective_n=len(data),parameters=dict(params),limitations=limits+list(extra_limits),reason_code=reason,claim_ceiling="predictive" if status=="supported" else "descriptive",data_identity=identity)
        r.update(observation=observation,date_range=date_range,interval=interval,completion_gaps=list(gaps),backtest={},backtest_split=split)
        return r
    if len(data)<max(20,periods*3):return receipt("ordered_holdout_baselines","limited","insufficient_time_points",["有效时间点不足以同时完成留出回测和预测。"])
    if not equal:return receipt("ordered_holdout_baselines","limited","missing_time_intervals",["时间间隔不完整或不规则；系统不会静默补值。"])
    horizon=min(periods,max(3,len(data)//5));train,validation,split=_forecast_split(data,horizon)
    naive=np.repeat(float(train.value.iloc[-1]),horizon)
    slope,intercept=np.polyfit(np.arange(len(train)),train.value.to_numpy(),1)
    trend=intercept+slope*np.arange(len(train),len(train)+horizon)
    actual=validation.value.to_numpy(dtype=float);candidates={"naive_last_value":naive,"linear_trend":trend}
    scores={key:float(np.mean(np.abs(actual-predicted))) for key,predicted in candidates.items()}
    if not all(np.isfinite(v) for v in scores.values()):raise ValueError("留出误差产生非有限值，未交付预测。")
    selected=min(scores,key=scores.get)
    scale=float(np.std(actual-candidates[selected],ddof=1)) if horizon>1 else None
    if scale is not None and not np.isfinite(scale):scale=None
    interval.update(residual_count=horizon,residual_std=scale)
    if scale is None:gaps.append("不足两条留出残差或样本标准差不可计算；点预测保留，残差启发带上下界未知。")
    full_values=data.value.to_numpy(dtype=float)
    if selected=="naive_last_value":predicted=np.repeat(float(full_values[-1]),periods)
    else:
        full_slope,full_intercept=np.polyfit(np.arange(len(full_values)),full_values,1)
        predicted=full_intercept+full_slope*np.arange(len(full_values),len(full_values)+periods)
    if not np.isfinite(predicted).all():raise ValueError("点预测产生非有限值，未交付预测。")
    future_dates=pd.date_range(data.date.iloc[-1]+deltas.iloc[0],periods=periods,freq=deltas.iloc[0])
    params.update(validation_points=horizon,backtest_scheme="ordered_holdout")
    r=receipt(selected,"supported")
    def bound(value):return round(float(value),8) if np.isfinite(value) else None
    r.update(backtest={"mae":round(scores[selected],8),"candidates_mae":{key:round(value,8) for key,value in scores.items()}},
        forecast=[{"date":date.isoformat(),"yhat":round(float(value),8),"yhat_lower":None if scale is None else bound(value-1.96*scale),"yhat_upper":None if scale is None else bound(value+1.96*scale)} for date,value in zip(future_dates,predicted)])
    if scale is not None and any(row[k] is None for row in r["forecast"] for k in ("yhat_lower","yhat_upper")):
        r["completion_gaps"].append("部分残差启发带边界不可计算，保留点预测和未知边界。")
    return r


def _forecast_arguments(frame, arguments):
    from data_agent.tools.ml import _coerce_forecast_periods, _infer_forecast_date_col
    periods,error=_coerce_forecast_periods(arguments.get("periods",7))
    if error:raise ValueError(error)
    method=arguments.get("method","auto")
    if method not in {"auto","backtest"}:raise ValueError("method must be auto or backtest")
    date_col=arguments.get("date_col","") or _infer_forecast_date_col(frame)
    if not date_col:raise ValueError("date_col is required for a time-series forecast")
    return periods,date_col,method


def _forecast_observations(frame, arguments):
    """Source-owned observation/configuration proof, with no model fitting."""
    periods,column,requested=_forecast_arguments(frame,arguments)
    data,observation,deltas,equal=_forecast_input(frame,arguments['target_col'],column)
    parameters={'date_col':column,'target_col':arguments['target_col'],'periods':periods,'requested_method':requested}
    reason='insufficient_time_points' if len(data)<max(20,periods*3) else 'missing_time_intervals' if not equal else ''
    split=None;future=[]
    if not reason:
        horizon=min(periods,max(3,len(data)//5));_,_,split=_forecast_split(data,horizon)
        parameters.update(validation_points=horizon,backtest_scheme='ordered_holdout')
        future=[value.isoformat() for value in pd.date_range(data.date.iloc[-1]+deltas.iloc[0],periods=periods,freq=deltas.iloc[0])]
    return {'observation':observation,'parameters':parameters,'reason_code':reason,'backtest_split':split,
        'date_range':{'start':data.date.iloc[0].isoformat(),'end':data.date.iloc[-1].isoformat()} if len(data) else None,
        'future_dates':future}


def _forecast_result(frame, arguments, identity):
    periods,date_col,method=_forecast_arguments(frame,arguments)
    r=_backtested_forecast_result(frame,arguments["name"],arguments["target_col"],date_col,periods,identity)
    r["parameters"]["requested_method"]=method
    r.update(periods=periods,date_col=date_col,fallback_used=False,diagnostics={"mae":r["backtest"].get("mae"),"backtest_scheme":r["parameters"].get("backtest_scheme")})
    return r


_FORECAST_OBSERVATION_ITEMS=(
    ('source_rows','原始源行数',()),('effective_rows','有效历史输入行数',('date','value')),
    ('excluded_rows','联合排除源行数',('date','value')),('missing_date','时间缺失行数',('date',)),
    ('invalid_date','无效时间行数',('date',)),('missing_value','数值缺失行数',('value',)),
    ('non_numeric_value','非数值排除行数',('value',)),('nonfinite_value','非有限数值排除行数',('value',)),
    ('time_points','同时间求和后时间点数',('date','value')),('collapsed_duplicate_rows','合并的重复时间行数',('date','value')),
    ('duplicate_timestamp_groups','重复时间组数',('date','value')),('duplicate_aggregation','同时间聚合方法',None),
    ('equal_intervals','有效序列等间隔',('date','value')),('interval','实际历史时间步长',('date','value')))


def forecast_method(result):
    """The original execution's compact method, not its full timestamp ledger."""
    from copy import deepcopy
    return {'method':result['method'],'status':result['status'],'reason_code':result['reason_code'],
        'requested_method':result['parameters']['requested_method'],'periods':result['periods'],
        'date_column':result['date_col'],'value_column':result['parameters']['target_col'],
        'observation':{key:deepcopy(value) for key,value in result['observation'].items() if key!='timestamp_aggregation'},
        'date_range':deepcopy(result['date_range']),'backtest_split':deepcopy(result['backtest_split']),
        'interval':deepcopy(result['interval'])}


def forecast_method_items(method):
    """One definition for shape, actual field/time roles and presentation.

    Rows are path, label, value, source fields, grain (None for fixed policy),
    original result path, and whether they belong in the concise explanation.
    """
    from data_agent.agent.publication.contracts import fields,text
    fields(method,{'method','status','reason_code','requested_method','periods','date_column','value_column',
        'observation','date_range','backtest_split','interval'})
    if (method['method'] not in {'ordered_holdout_baselines','naive_last_value','linear_trend'}
            or method['status'] not in {'supported','limited'} or method['requested_method'] not in {'auto','backtest'}
            or method['reason_code'] not in {'','insufficient_time_points','missing_time_intervals'}
            or type(method['periods']) is not int or method['periods']<1):
        raise ValueError('Forecast method does not belong to the original supported producer')
    for key in ('date_column','value_column'):text(method[key],limit=2048)
    observation=method['observation'];fields(observation,{key for key,_,_ in _FORECAST_OBSERVATION_ITEMS})
    for key,value in observation.items():
        if key not in {'duplicate_aggregation','equal_intervals','interval'} and (type(value) is not int or value<0):
            raise ValueError('Invalid original forecast observation count')
    spans=[method['date_range']];split=method['backtest_split']
    if split is not None:
        fields(split,{'training_points','validation_points','training_range','validation_range'})
        if any(type(split[key]) is not int or split[key]<1 for key in ('training_points','validation_points')):
            raise ValueError('Invalid original forecast split count')
        spans += [split[key] for key in ('training_range','validation_range')]
    for span in spans:
        if span is not None:
            fields(span,{'start','end'})
            for value in span.values():text(value,limit=128)
    interval=method['interval']
    fields(interval,{'method','multiplier','residual_count','residual_std','coverage_probability','future_uncertainty_validated'})
    if (interval['method']!='uncalibrated_residual_heuristic' or interval['multiplier']!=1.96
            or interval['coverage_probability'] is not None or interval['future_uncertainty_validated'] is not False):
        raise ValueError('Residual heuristic does not prove calibrated coverage')
    date=method['date_column'];value=method['value_column'];roles={'date':date,'value':value};rows=[]
    def add(path,label,actual,columns,grain,result_path,brief=False):
        rows.append((path,label,actual,columns,grain,result_path,brief))
    for key,label in (('method','实际预测方法'),('status','实际方法状态'),('reason_code','方法前提状态'),
            ('requested_method','本次方法选择'),('periods','请求未来期数')):
        if key=='reason_code' and not method[key]:continue
        add([key],label,method[key],[],None,None,key!='periods')
    for key,label,column in (('date_column','实际时间字段',date),('value_column','实际数值字段',value)):
        add([key],label,method[key],[column],'metadata',['parameters'],True)
    add(['date_range'],'完整有效历史覆盖',method['date_range'],[date],'aggregate',['date_range'],True)
    for key,label,columns in _FORECAST_OBSERVATION_ITEMS:
        add(['observation',key],label,observation[key],[roles[k] for k in columns] if columns is not None else [],
            'aggregate' if columns is not None else None,['observation',key],key=='time_points')
    if split:
        for key,label in (('training_points','回测拟合训练点数'),('training_range','回测拟合训练覆盖'),
                ('validation_points','留出验证点数'),('validation_range','留出验证覆盖')):
            add(['backtest_split',key],label,split[key],[date,value],'aggregate',['backtest_split',key])
    for key,label in (('method','区间方法'),('multiplier','残差乘数'),('residual_count','实际留出残差数'),
            ('residual_std','留出残差样本标准差'),('coverage_probability','校准覆盖概率'),('future_uncertainty_validated','未来不确定性已验证')):
        policy=key not in {'residual_count','residual_std'}
        add(['interval',key],label,interval[key],[] if policy else [value],None if policy else 'aggregate',
            ['interval',key],policy)
    return rows


def forecast_publication_times(method, path):
    """Exact time members of this result, never an input permission."""
    if path==['parameters']:return []  # method/field configuration has no cell rows
    if path[:1]==['forecast']:
        if len(path)==1:return method['forecast_dates']
        if len(path)>1 and type(path[1]) is int and 0<=path[1]<len(method['forecast_dates']):return [method['forecast_dates'][path[1]]]
        return None
    history=[row['date'] for row in method['observation']['timestamp_aggregation']]
    split=method['backtest_split']
    if path[:1] in (['backtest'],['interval']):
        return history[-split['validation_points']:] if split else None
    if path[:1]==['backtest_split'] and len(path)==2 and split:
        if path[1] in {'training_points','training_range'}:return history[:split['training_points']]
        if path[1] in {'validation_points','validation_range'}:return history[-split['validation_points']:]
    if path==['date_range']:return history or None
    if path[:1]==['observation'] and len(path)>1:
        if path[1] in {'effective_rows','time_points','collapsed_duplicate_rows','duplicate_timestamp_groups','equal_intervals','interval'}:
            return history or None
        if path[1]=='timestamp_aggregation' and len(path)==3 and type(path[2]) is int and 0<=path[2]<len(history):return [history[path[2]]]
    return None
