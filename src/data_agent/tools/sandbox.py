"""沙盒代码执行：受限环境中运行自定义 Python 分析代码。"""

from __future__ import annotations

import io
import json
import re
import sys
import calendar as calendar_module
import datetime as datetime_module
import math
import statistics
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from contextlib import redirect_stdout
import multiprocessing
from time import monotonic

import numpy as np
import pandas as pd

from data_agent.session.workspace import workspace
from data_agent.tools.registry import registry
from data_agent.agent.delivery_contracts import business_scope_schema, validate_business_scope
from data_agent.agent.publication.contracts import ContractError, encode


def _get_dataset(name: str) -> pd.DataFrame | None:
    """沙盒内获取数据集的安全接口。"""
    from data_agent.agent.execution_scope import ensure_dataset_allowed_in_current_context

    guard = ensure_dataset_allowed_in_current_context(name)
    if not guard.allowed:
        raise PermissionError(f"{guard.error_type}: {guard.message}")
    return workspace.get(name)


def python_input_projections(context, inputs, grants):
    """Freeze the exact host-limited views sent to the existing child process."""
    from data_agent.tools._utils import parse_period_range
    projections={}
    for name in inputs:
        permitted=grants.get(name,())
        if not permitted:
            raise ContractError('execution_not_authorized','Python输入没有本轮逐源许可。')
        frame=context.workspace.get(name)
        if frame is None:raise ContractError('execution_not_authorized','Python输入源不可用。')
        fields=list(frame.columns)
        ranges=[]
        for grant in permitted:
            if grant['fields'] is not None:
                fields=[column for column in fields if column in grant['fields']]
            scope=grant['row_scope']
            if scope is None:continue
            column=scope.get('filters',{}).get('date_column')
            if column not in frame:
                raise ContractError('execution_not_authorized','Python行范围缺少准确日期列。')
            dates=pd.to_datetime(frame[column],errors='coerce').dropna()
            if dates.empty:
                # Absolute windows are resolvable on an empty source; relative
                # windows without a real reference date confer no rows.
                reference=pd.Timestamp('1970-01-01')
                if any(scope.get(key) in {'last_week','this_week','last_month','this_month'} for key in ('period_a','period_b')):
                    raise ContractError('execution_not_authorized','Python相对行范围缺少真实参考日期。')
            else:reference=dates.max().normalize()
            try:
                periods=([parse_period_range(scope[key],reference) for key in ('period_a','period_b') if key in scope]
                    if 'period_a' in scope or 'period_b' in scope else
                    [(pd.Timestamp(scope['start_date']),pd.Timestamp(scope['end_date']))])
                if not periods or any(pair is None or pair[0]>pair[1] for pair in periods):raise ValueError('range')
                ranges.append({'date_column':column,'ranges':[[str(a.date()),str(b.date())] for a,b in periods]})
            except (KeyError,ValueError,TypeError,OverflowError) as exc:
                raise ContractError('execution_not_authorized','Python行范围不能正规化。') from exc
        projections[name]={'fields':fields,'row_scopes':ranges}
    return projections


def project_python_input(frame, projection):
    """Apply the frozen field intersection and each granted range union."""
    from data_agent.tools._utils import inclusive_date_period_mask
    if set(projection)!={'fields','row_scopes'} or not set(projection['fields'])<=set(frame.columns):
        raise ContractError('sandbox_input_projection','Python字段投影与实际来源不一致。')
    selected=pd.Series(True,index=frame.index)
    for scope in projection['row_scopes']:
        column=scope['date_column']
        if column not in frame:raise ContractError('sandbox_input_projection','Python日期列已变化。')
        values=pd.to_datetime(frame[column],errors='coerce')
        allowed=pd.Series(False,index=frame.index)
        for start,end in scope['ranges']:
            allowed|=inclusive_date_period_mask(values,pd.Timestamp(start),pd.Timestamp(end))
        selected&=allowed
    result=frame.loc[selected,projection['fields']].copy(deep=True).reset_index(drop=True)
    result.attrs={}
    for column in result.select_dtypes(include='category'):
        result[column]=result[column].cat.remove_unused_categories()
    return result


def validate_python_input_views(projections, views, inputs):
    """Compare captured actual views with their immutable pre-dispatch scopes."""
    if not isinstance(projections,dict) or not isinstance(views,dict) or set(projections)!=set(inputs) or set(views)!=set(inputs):
        raise ContractError('sandbox_input_projection','Python输入副本没有完整原派发范围。')
    for name in inputs:
        supplied=views[name];original=projections[name]
        if (not isinstance(supplied,dict) or set(supplied)!={'fields','row_scopes','rows'}
                or supplied.get('fields')!=original.get('fields') or supplied.get('row_scopes')!=original.get('row_scopes')
                or type(supplied.get('rows')) is not int or supplied['rows']<0):
            raise ContractError('sandbox_input_projection','Python实际副本字段、行范围或行数无效。')


def _build_safe_globals(dataset_snapshot=None, dataset_reads=None) -> dict:
    """构建受限的全局命名空间。"""
    safe_modules = {
        "pandas": pd,
        "numpy": np,
        "datetime": datetime_module,
        "calendar": calendar_module,
        "math": math,
        "statistics": statistics,
        "decimal": sys.modules[Decimal.__module__],
        "fractions": sys.modules[Fraction.__module__],
    }

    def safe_import(name, globals=None, locals=None, fromlist=(), level=0):
        module_name = str(name or "").split(".", 1)[0]
        if level or name != module_name or module_name not in safe_modules:
            available = ", ".join(sorted(safe_modules))
            raise ImportError(
                f"Sandbox import denied for '{name}'; allowed modules: {available}; "
                "use a native analysis tool for other modules"
            )
        module = safe_modules[module_name]
        for item in fromlist or ():
            if item != "*" and not hasattr(module, item):
                raise ImportError(f"cannot import name '{item}' from '{module_name}'")
        return module

    safe_builtins = {
        "__import__": safe_import,
        "abs": abs, "all": all, "any": any, "bool": bool, "dict": dict,
        "enumerate": enumerate, "filter": filter, "float": float, "int": int,
        "isinstance": isinstance, "len": len, "list": list, "map": map,
        "max": max, "min": min, "print": print, "range": range, "round": round,
        "set": set, "sorted": sorted, "str": str, "sum": sum, "tuple": tuple,
        "type": type, "zip": zip, "True": True, "False": False, "None": None,
    }

    def snapshot_dataset(name):
        if name not in dataset_snapshot:
            raise PermissionError("dataset_outside_current_task_scope")
        if isinstance(dataset_snapshot[name], PermissionError):
            raise dataset_snapshot[name]
        if dataset_reads is not None and name not in dataset_reads:
            dataset_reads.append(name)
        return dataset_snapshot[name].copy(deep=True)

    return {
        "__builtins__": safe_builtins,
        "pd": pd,
        "np": np,
        "datetime": datetime_module.datetime,
        "date": datetime_module.date,
        "time": datetime_module.time,
        "timedelta": datetime_module.timedelta,
        "timezone": datetime_module.timezone,
        "calendar": calendar_module,
        "math": math,
        "statistics": statistics,
        "Decimal": Decimal,
        "Fraction": Fraction,
        "get_dataset": _get_dataset if dataset_snapshot is None else snapshot_dataset,
    }


def _json_result(value):
    """Keep only bounded JSON values; never turn an arbitrary object into prose."""
    def scalar(item):
        if isinstance(item, np.generic):
            return item.item()
        if isinstance(item, Decimal):
            return str(item)
        if isinstance(item, (datetime_module.datetime, datetime_module.date)):
            return item.isoformat()
        raise TypeError(type(item).__name__)

    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, default=scalar)
    except (TypeError, ValueError, OverflowError, RecursionError):
        return None, "unsupported_type"
    if len(encoded.encode("utf-8")) > 64_000:
        return None, "too_large"
    return json.loads(encoded), "available"


def _run_code(code: str, timeout: int, dataset_snapshot=None) -> tuple[str, str, object, str, list[str]]:
    """Execute once and return legacy text plus typed output and actual reads."""
    stdout_buf = io.StringIO()
    result_repr = ""
    result_data = None
    result_data_status = "empty"
    dataset_reads: list[str] = []

    with redirect_stdout(stdout_buf):
        try:
            globs = _build_safe_globals(dataset_snapshot, dataset_reads)

            # 尝试编译为表达式（返回最后一个值）
            try:
                compiled = compile(code, "<sandbox>", "eval")
                result = eval(compiled, globs)
                if result is not None:
                    result_repr = str(result)[:10000]
                    result_data, result_data_status = _json_result(result)
            except SyntaxError:
                # 不是纯表达式，作为语句执行
                compiled = compile(code, "<sandbox>", "exec")
                exec(compiled, globs)
                # exec 模式下，尝试读取 result 变量
                if "result" in globs and globs["result"] is not None:
                    result_repr = str(globs["result"])[:10000]
                    result_data, result_data_status = _json_result(globs["result"])

        except Exception as e:
            return stdout_buf.getvalue(), f"Error: {type(e).__name__}: {e}", None, "error", dataset_reads

    return stdout_buf.getvalue(), result_repr, result_data, result_data_status, dataset_reads


def _sandbox_worker(connection, code, timeout, datasets):
    try:
        connection.send(_run_code(code, timeout, datasets))
    finally:
        connection.close()


def _execute_isolated(code, timeout, datasets, stop_requested=None):
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=_sandbox_worker, args=(sender, code, timeout, datasets), daemon=True)
    try:
        process.start()
        sender.close()
        deadline = monotonic() + timeout
        while True:
            if stop_requested is not None and stop_requested():
                raise ContractError('cancelled', '本轮已停止。')
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError(f"sandbox exceeded {timeout}s")
            if receiver.poll(remaining if stop_requested is None else min(0.1, remaining)):
                return receiver.recv()
    finally:
        if process.pid is not None:
            if process.is_alive():
                process.terminate()
            process.join(5)
            if process.is_alive():
                process.kill()
                process.join()
            process.close()
        sender.close()
        receiver.close()


# 风险分级：基于代码内容检测
_HIGH_RISK_PATTERNS = [
    re.compile(r'\.to_csv\(|\.to_excel\(|\.to_json\(', re.IGNORECASE),
    re.compile(r'\.to_sql\(|\.to_parquet\(', re.IGNORECASE),
    re.compile(r'remove|delete|drop|unlink|rmdir|shutil', re.IGNORECASE),
    re.compile(r'\.reset_index\(.*drop.*True', re.IGNORECASE),
    re.compile(r'del\s+\w+', re.IGNORECASE),
]


def _assess_risk(code: str) -> str:
    """评估代码风险等级。返回 'low' | 'high'。"""
    for pattern in _HIGH_RISK_PATTERNS:
        if pattern.search(code):
            return "high"
    return "low"


def _python_parameter_schema():
    schema = business_scope_schema()['properties']['parameters']
    # The output key comes from outputs. Null means no additional scope.
    schema['properties'].pop('python_output')
    return dict(schema, type=['object', 'null'])


def _python_parameters(value):
    try:
        if value is not None and not isinstance(value, dict):
            raise ValueError('business_parameters must be an object or null')
        if value is not None and 'python_output' in value:
            raise ValueError('输出键由 outputs 单独拥有。')
        params = validate_business_scope({'parameters': value or {}})['parameters']
        if len(encode(params).encode('utf-8')) > 4096:
            raise ValueError('business_parameters exceeds 4096 bytes')
        return params
    except (ValueError, TypeError, KeyError) as exc:
        raise ContractError('sandbox_business_parameters', str(exc), path=['business_parameters'],
                            fault_scope='call', recoverability='correct_proposal') from exc


def python_deliveries(context, arguments):
    inputs,outputs=arguments.get('inputs'),arguments.get('outputs')
    if (not isinstance(inputs,list) or not 0<=len(inputs)<=16 or any(not isinstance(n,str) or not n for n in inputs)
            or len(set(inputs))!=len(inputs) or not isinstance(outputs,list) or not 1<=len(outputs)<=32):
        raise ContractError('python_contract','Python需要0—16个明确输入和1—32个明确结果键；无数据程序显式使用空输入。',recoverability='correct_proposal')
    keys=[]
    for item in outputs:
        if (not isinstance(item,dict) or set(item)!={'key','kind'} or not isinstance(item['key'],str)
                or not 1<=len(item['key'])<=128 or item['kind'] not in {'measurement','table','series','fit','forecast','scenario'}):
            raise ContractError('python_outputs','Python输出须明确原结果字典键与原产品类型。',recoverability='correct_proposal')
        keys.append(item['key'])
    if len(set(keys))!=len(keys):raise ContractError('python_outputs','Python结果键不能重复。',recoverability='correct_proposal')
    parameters = _python_parameters(arguments.get('business_parameters'))
    from data_agent.agent.operation_effects import operation_deliveries
    effects=operation_deliveries(context,arguments,'run_python')
    if not inputs:return effects
    return effects+[{'kind':item['kind'],'scope':validate_business_scope({'datasets':list(inputs),'quantity':'value',
        'parameters':dict(parameters,python_output=item['key'])},required=True)} for item in outputs]


@registry.register(
    name="run_python",
    input_fields=lambda context,arguments:None,
    declare=python_deliveries,
    description=(
        "在受限沙盒中执行自定义 Python 分析代码。"
        "可用: pd (pandas), np (numpy), get_dataset(name) 获取本轮许可字段与行范围的输入副本；行索引重新编号，不可读范围外数据。"
        "也可直接使用 datetime/date/time/timedelta/timezone、calendar、math、statistics、Decimal、Fraction。"
        "允许显式导入 pandas、numpy、datetime、calendar、math、statistics、decimal、fractions；其他 import 以及 open、os、subprocess、exec、eval 不可用。"
        "timeout 仅接受 1—30 的整数秒，默认 30 秒；非法值在执行前拒绝。返回 stdout 和最后一个表达式的值。"
        "多语句请将结果赋给 result 字典（转换 np 标量为 int/float）；只有 print 的混合正文不会自动成为统计证据。"
        "result须为不超过64,000 UTF-8字节的有限JSON；DataFrame请显式to_dict(orient='records')，未知对象不自动转换。"
        "outputs的measurement仅有限int/float，排除bool；逻辑核验可保持布尔值放在table中，"
        "例如result={'checks':[{'formula_row_consistent':True}]}，outputs=[{'key':'checks','kind':'table'}]。"
        "table为JSON对象或记录数组，series为数组，fit为对象，forecast/scenario为对象或数组；"
        "逻辑结果只证明这段代码的实际输出，不自动成为业务方法正确性或权限证明。"
        "配对用户前后比较优先用 ab_test(unit_col='user_id',unit_aggregation='sum'或'mean')，原生提供配对t及Wilcoxon；不要在沙盒手算p值。"
        "窗口、过滤或跨度使用本次 business_parameters 明确声明并随原调用冻结；参数声明不证明方法正确。"
        "适用于现有工具无法覆盖的自定义分析需求。"
    ),
    schema_overrides={"timeout": {"minimum": 1, "maximum": 30},
        'business_parameters': _python_parameter_schema(),
        'inputs':{'type':'array','maxItems':16,'uniqueItems':True,'items':{'type':'string','minLength':1}},
        'outputs':{'type':'array','minItems':1,'maxItems':32,'items':{'type':'object','additionalProperties':False,
            'required':['key','kind'],'properties':{'key':{'type':'string','minLength':1,'maxLength':128},
                'kind':{'type':'string','enum':['measurement','table','series','fit','forecast','scenario']}}}}},
    recovery_hint="按实际错误路径修正代码或输出声明；遵守原读取权限和预算，不能用发布B重试执行。",
)
def run_python(code: str, inputs: list[str], outputs: list[dict], timeout: int = 30, purpose: str = "", business_parameters: dict | None = None) -> str:
    from data_agent.agent.context import get_current_context
    if not code.strip():
        return json.dumps({"error": "代码不能为空"}, ensure_ascii=False)

    if type(timeout) is not int or not 1 <= timeout <= 30:
        return json.dumps({"error": "timeout 必须是 1 到 30 的整数秒",
                           "error_type": "sandbox_timeout_parameter"}, ensure_ascii=False)
    try:
        parameters = _python_parameters(business_parameters)
        python_deliveries(get_current_context(), {'code': code, 'inputs': inputs, 'outputs': outputs,
            'timeout': timeout, 'purpose': purpose, 'business_parameters': parameters})
    except ContractError as exc:
        return json.dumps(exc.as_tool_error(phase='admission'), ensure_ascii=False)

    # AST 级别安全检查（替代字符串匹配，防绕过）
    from data_agent.tools._utils import validate_python_code
    ast_err = validate_python_code(code)
    if ast_err:
        return json.dumps({
            "error": f"安全检查: {ast_err}",
            "error_type": "sandbox_violation",
            "phase": "admission", "fault_scope": "call", "recoverability": "correct_proposal",
            "path": ["code"],
            "alternatives": ["describe_dataset", "preview_data", "list_data", "transform_data"],
        }, ensure_ascii=False)
    # 风险评估
    risk = _assess_risk(code)

    try:
        # Copy only data already allowed by this task's workspace facade and
        # permission guard. The child never inherits an unrestricted workspace.
        datasets = {}
        identities = {}
        from data_agent.agent.publication.turns import current_turn_owner
        loop,frame=current_turn_owner()
        admission=getattr(loop,'_native_admission_state',None)
        binding=admission[2] if admission and len(admission)==3 and admission[0] is frame else {}
        projections=binding.get('operation_binding',{}).get('input_projections')
        if binding.get('method')!='run_python' or not isinstance(projections,dict) or set(projections)!=set(inputs):
            raise ContractError('sandbox_input_projection','Python须消费本次派发已冻结的实际输入范围。')
        input_views={}
        for name in inputs:
            try:
                before = workspace.get_data_identity(name)
                datasets[name] = project_python_input(_get_dataset(name),projections[name])
                input_views[name]={**projections[name],'rows':len(datasets[name])}
                after = workspace.get_data_identity(name)
                if before != after:
                    return json.dumps({"error": "sandbox_source_version_changed",
                                       "error_type": "sandbox_source_version_changed"}, ensure_ascii=False)
                identities[name] = after
            except PermissionError as exc:
                # Preserve the scoped denial code, without sending its frame
                # to the child or blocking an unrelated permitted read.
                datasets[name] = PermissionError(str(exc))
        stdout, result, result_data, result_data_status, dataset_reads = _execute_isolated(
            code, timeout, datasets, loop._interrupt_event.is_set)
        # Correctable output errors require the same post-execution source
        # freshness fence as a successful return, before any repair decision.
        if any(name in identities and workspace.get_data_identity(name) != identities[name]
               for name in dataset_reads):
            return json.dumps({'error':'sandbox_source_version_changed',
                'error_type':'sandbox_source_version_changed','phase':'result','fault_scope':'turn',
                'recoverability':'stop','path':['inputs'],'local_execution_stopped':True},ensure_ascii=False)
        if not result.startswith('Error:'):
            issue = None
            if set(dataset_reads)!=set(inputs):
                issue = ('sandbox_read_set', 'Python实际读取集合与inputs不符，不能授予未声明读取。', ['inputs'], 'stop')
            elif result_data_status!='available' or not isinstance(result_data,dict):
                issue = ('sandbox_result_json',
                    'result须为有界有限JSON字典；DataFrame显式to_dict(orient="records")，不自动转换未知类型。',
                    ['result_data'], 'correct_proposal')
            else:
                for index,item in enumerate(outputs):
                    if item['key'] not in result_data or not _output_type_matches(result_data[item['key']],item['kind']):
                        issue = ('sandbox_output_type',
                            '声明结果键缺失或类型不符；measurement仅有限int/float且排除bool。逻辑结果可保留为table内布尔值。',
                            ['outputs', index], 'correct_proposal')
                        break
            if issue:
                code,message,path,recoverability=issue
                return json.dumps(dict(error=message,error_type='sandbox_io_contract',code=code,
                    phase='result',fault_scope='call',recoverability=recoverability,path=path,
                    local_execution_stopped=True,result_data_status=result_data_status,
                    dataset_reads=dataset_reads,output=stdout,result=result),ensure_ascii=False)
        if any(name not in identities for name in dataset_reads):
            return json.dumps({"error": "sandbox_source_version_changed",
                               "error_type": "sandbox_source_version_changed"}, ensure_ascii=False)
    except TimeoutError:
        return json.dumps({
            "error": f"代码执行超时（{timeout}s）",
            "error_type": "sandbox_timeout",
            "timeout_seconds": timeout,
            "local_execution_stopped": True,
        }, ensure_ascii=False)
    except ContractError as exc:
        return json.dumps(dict(exc.as_tool_error(), local_execution_stopped=True), ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": f"执行失败: {e}"}, ensure_ascii=False)

    if result.startswith("Error:"):
        return json.dumps({
            "error": result,
            "error_type": "sandbox_execution_error",
            "result": result,
            "local_execution_stopped": True,
            "recovery_hint": "修正代码后可重试；pd/np 与常用时间、数学模块已预置，也支持白名单 import。",
            "available_modules": [
                "pandas", "numpy", "datetime", "calendar", "math",
                "statistics", "decimal", "fractions",
            ],
        }, ensure_ascii=False)

    response = {
        "inputs": list(inputs),
        "outputs": outputs,
        "output": stdout if stdout else "",
        "dataset_reads": dataset_reads,
        "business_parameters": parameters,
        "dataset_read_identities": {name: identities[name] for name in dataset_reads},
        "input_views": {name: input_views[name] for name in dataset_reads},
        "result_data_status": result_data_status,
        "risk_level": risk,
        "execution_label": "exploratory_sandbox",
        "replay": {
            "contract_version": "sandbox_replay.v1",
            "code_sha256": sha256(code.encode("utf-8")).hexdigest(),
            "code": code,
            "timeout_seconds": timeout,
        },
        "fallback_policy": {
            "role": "supplemental",
            "purpose": purpose,
            "purpose_missing": not bool((purpose or "").strip()),
        },
    }
    if result:
        response["result"] = result
    if result_data_status == "available":
        response["result_data"] = result_data

    return json.dumps(response, ensure_ascii=False, indent=2)


def _output_type_matches(value,kind):
    if kind=='measurement':return type(value) in {int,float} and math.isfinite(value)
    if kind=='series':return isinstance(value,list)
    if kind=='fit':return isinstance(value,dict)
    return isinstance(value,(dict,list))
