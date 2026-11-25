"""Closed adapters for original descriptive measurements; no prose parsing."""
import data_agent.agent.operation_contracts as _owner_data_agent_agent_operation_contracts
import data_agent.agent.publication.facts as _owner_data_agent_agent_publication_facts
import data_agent.agent.delivery_contracts as _owned_delivery_contracts
from copy import deepcopy
from datetime import datetime
import math

from data_agent.agent.publication.contracts import ContractError, METADATA_RECEIPT_BINDINGS, encode, digest
from data_agent.agent.publication.facts import MAX_RESULT_BYTES, load_receipt_result, resolve_artifact


# Published producer contracts point to this unique closed adapter. They do not
# authorize model-selected paths or confer method validity beyond native proofs.




def declared_input_fields(declarations):
    """Project explicit source fields from the producer's own business scopes.

    This does not interpret a request, a route, an output label or arbitrary
    parameter strings. A field not declared by its original producer cannot
    be recovered here by matching a coincidentally equal string.
    """
    result = {}
    for declaration in declarations:
        scope = declaration.get('scope', {})
        if declaration.get('kind') == 'operation' or scope.get('operation'):
            continue
        names = scope.get('datasets', [])
        columns = set(scope.get('metrics', []))
        parameters = scope.get('parameters', {})
        formulas = parameters.get('comparison_formulas', {})
        for metric in scope.get('metrics', []):
            formula = formulas.get(metric)
            if isinstance(formula, dict):
                columns.discard(metric)
                columns.update(formula[key] for key in ('numerator', 'denominator'))
        units = parameters.get('source_unit_columns', {})
        columns.update(units.values())
        for mapping in parameters.get('formula_unit_columns', {}).values():
            columns.update(mapping.values())
        source_metrics = parameters.get('synthesis_metrics', {})
        for name in names:
            fields = result.setdefault(name, set())
            fields.update(columns - set(source_metrics.values()) if source_metrics else columns)
            if name in source_metrics:
                fields.add(source_metrics[name])
    return {name: fields for name, fields in result.items() if fields}


def declared_unit_fields(declarations):
    """The existing explicit source-unit proof consumes its original columns."""
    result = {}
    for declaration in declarations:
        scope = declaration.get('scope', {})
        parameters = scope.get('parameters', {})
        columns = set(parameters.get('source_unit_columns', {}).values())
        for mapping in parameters.get('formula_unit_columns', {}).values():
            columns.update(mapping.values())
        for name in scope.get('datasets', []):
            result.setdefault(name, set()).update(columns)
    return {name: fields for name, fields in result.items() if fields}


def _number(value):
    if type(value) not in {int,float} or not math.isfinite(value):
        raise ContractError("native_number", "原测量不是有限数值。")


def _days(start,end):
    a,b=(datetime.fromisoformat(v.replace("Z","+00:00")) for v in (start,end))
    if b < a: raise ContractError("native_window", "原测量时间窗口倒置。")
    return (b.date()-a.date()).days+1


def _claim(receipt,binding,path,value,label,unit=None,scope="",limitations=(),derivation=None):
    key = METADATA_RECEIPT_BINDINGS.get(receipt['tool_name'])
    metadata = {key: deepcopy(binding[key])} if isinstance(binding.get(key), dict) else {}
    dataset = None
    if not metadata:
        dataset = receipt.get('method_parameters', {}).get('name') or next(iter(binding['data_identities']), None)
        if not isinstance(dataset, str) or dataset not in binding['data_identities']:
            raise ContractError('native_dataset', '原生测量没有绑定唯一执行数据集。')
    encode(value)
    result={"id":"c_"+digest(encode([receipt["id"],path,label]))[7:31],"label":label,"value":deepcopy(value),"unit":unit,
        "scope":{"dataset":dataset,"population":"当前回执读取范围","time_scope":scope,"grain":"原工具计算粒度"},
        "limitations":list(limitations) or ["仅描述当前观测；未授予因果、统计推断或外推验证"],
        "basis_refs":[{"receipt_id":receipt["id"],"session_id":binding["session_id"],"tool_name":receipt["tool_name"],
            "result_sha256":binding["result_sha256"],"data_identities":deepcopy(binding["data_identities"]),"result_path":list(path),
            **metadata}]}
    result["target"]={"dataset":dataset,"tool":receipt["tool_name"],"parameters":deepcopy(receipt.get("method_parameters",{}))}
    if receipt["tool_name"]=="run_python":
        # Every dependency was read by the actual execution and revalidated.
        # An input anchor does not claim that a derived field came from only it.
        result["scope"]["population"]="当前 Python 回执的全部实际读取来源"
    if len(path)>1 and path[0]=="metrics": result["target"]["metric"]=path[1]
    if derivation: result["derivation"]=derivation
    return result


def resolve_native_products(*,session_id,receipt_id):
    """Resolve the receipt's verified facts and gaps independently."""
    return _native_products(*load_receipt_result(session_id=session_id, receipt_id=receipt_id))


def native_dependencies(context, receipt, result, binding, *, check_filter=True):
    """Live inputs outside the original result, receipt and execution plan."""
    from data_agent.agent.publication.source_archives import verified_filter_scope_producer
    from data_agent.agent.publication.facts import _input_binding
    from data_agent.agent.publication.source_units import source_unit_binding

    tool, args = receipt['tool_name'], receipt['method_parameters']
    state = context.analysis_state
    return (source_unit_binding(state, receipt, live=True),
            _input_binding(context, receipt),
            _confirmed_curve_scale(context, receipt, result) if tool == 'curve_fitting' else None,
            _confirmed_aggregate_inputs(context, receipt, result, binding) if tool == 'transform_data' else (),
            verified_filter_scope_producer(context, args['name'], receipt) if check_filter and tool == 'describe_dataset' else (False, None))


_DIAGNOSTIC_REASONS = {
    'preview_data': '预览原值、顺序或请求/返回/源表范围与实际来源不一致。',
    'interpret_dataset': '解释候选、依据、日期范围或实际跨表来源与绑定数据不一致。',
    'suggest_column_types': '类型建议、置信度或样本范围与当前实际来源不一致。',
    'detect_data_quality': '质量诊断、有效/排除范围或IQR边界与实际来源不一致。',
    'quick_profile': '基础诊断、列范围或方法边界与当前实际数据不一致。',
    'assess_readiness': '基础诊断、列范围或方法边界与当前实际数据不一致。',
}
_PREVIEW_LABELS = {'data': '源表当前顺序前行预览', 'observation': '预览范围：请求、实际返回及源表总行数',
                   'rows': '预览实际返回行数', 'columns': '预览源列', 'shape': '预览源表形状'}


def _native_products(context, receipt, result, binding, *, dependencies=None, effect=None):
    session_id, tool = context.session_id, receipt['tool_name']
    if receipt["tool_name"] in _owner_data_agent_agent_operation_contracts.DATASET_OPERATIONS-{"transform_data","top_n","synthesize_time_series"}:return [], []
    binding=dict(binding,session_id=session_id)
    if not isinstance(result,dict): raise ContractError("native_shape", "原生结果不是结构化对象。")
    if dependencies is None:
        dependencies = native_dependencies(context, receipt, result, binding)
    _, _, scale_binding, aggregate_inputs, (filtered, filter_proof) = dependencies
    # Reject a mismatched execution dataset before accepting any field.
    _claim(receipt,binding,["dataset"],None,"范围")
    if tool == "transform_data" and effect is None:
        _owner_data_agent_agent_operation_contracts._validate_transform_result(receipt,result,binding)
    if receipt["tool_name"]=="what_if_simulation":
        if result.get("mode")=="optimize":_validate_allocation_result(receipt,result)
        elif result.get("mode") in {"sensitivity","sensitivity_reverse"}:_validate_sensitivity_result(receipt,result)
        elif result.get("mode")=="predict":_validate_model_scenario(receipt,result,binding)
        else:raise ContractError("result_contract_mismatch","未知模拟结果模式。")
    facts=[]
    def add(path,value,label,unit=None,scope="",derivation=None):
        facts.append(_claim(receipt,binding,path,value,label,unit,scope,derivation=derivation))
    if receipt["tool_name"] in {"read_file","list_files"}:
        if receipt['tool_name'] == 'read_file' and receipt['method_parameters'].get('view') == 'accepted_answer':
            return [], []  # source handoff never becomes an extra analysis result
        fb=binding["file_binding"]
        key="content" if receipt["tool_name"]=="read_file" else "entries"
        add([key],result[key],"文件原文片段" if key=="content" else "文件目录快照")
        facts[-1]["scope"].update(population="当前会话核验文件范围："+encode({k:fb[k] for k in ("captured_at","canonical_path","parameters")}),grain="文件原文" if key=="content" else "文件目录")
        if key=="content":
            facts[-1]["scope"]["time_scope"]=encode({k:result[k] for k in ("sha256","offset","end_offset","next_offset","total_chars","total_bytes")})
        facts[-1]["limitations"]=["仅证明该文件原文或枚举快照；文件内部数据结论未经核验。", "目录新增对象不属于此枚举时点；当前会话与路径读取权限已核。"]
        if key=="entries" and result["skipped_entries"]:
            facts[-1]["target"]["completion_gap"]={"status":"evidence_insufficient","reason":"枚举时有不可访问或瞬时消失条目；未覆盖范围不称为空。"}
    elif receipt["tool_name"] == "list_skills":
        add(["skills"],result["skills"],"静态分析方法材料目录")
        facts[-1]["scope"].update(population="受版本控制的方法材料及文件摘要",grain="Skills目录元数据")
        facts[-1]["limitations"]=["此目录仅列静态参考材料及版本，不提供安装、启停或运行加载。", "按宿主现有发现规则注册的目录元数据，不核验Skills正文所述数据结论或授予执行权限。"]
    elif receipt["tool_name"] == "list_data":
        for key, label in (("datasets", "当前授权范围完整数据集目录"), ("transform_history", "当前可见对象间完整变换历史")):
            add([key], result[key], label)
            facts[-1]["scope"].update(population="当前回执授权可见对象集合",grain="目录元数据")
            facts[-1]["limitations"] = ["仅当前回执绑定的授权可见范围；空集合不表示不可见范围为空，也不包含原始记录值。"]
    elif tool in _DIAGNOSTIC_REASONS:
        args = receipt['method_parameters']
        if tool == 'interpret_dataset':
            args = dict(args, _bound_reads=list(binding['data_identities']))
        actual = context.workspace._publication_diagnostic_result(tool, args)
        if actual is None or (actual != result if tool in {'quick_profile', 'assess_readiness'} else encode(actual) != encode(result)):
            raise ContractError('result_contract_mismatch', _DIAGNOSTIC_REASONS[tool])
        if tool == 'preview_data':
            labels = _PREVIEW_LABELS
        elif tool == 'suggest_column_types':
            labels = {'suggestions': '类型转换建议', 'observation': '类型建议的原表与样本范围'}
        elif tool == 'detect_data_quality':
            labels = {key: '基础质量诊断：' + key for key in ('issues', 'total_issues', 'column_diagnostics', 'observation', 'rows')}
        else:
            prefix = '数据解释候选与观测：' if tool == 'interpret_dataset' else '列级基础诊断：'
            labels = {key: prefix + key for key in _owned_delivery_contracts.RESULT_FIELDS[tool]}
        for key, label in labels.items():
            if tool in {'quick_profile', 'assess_readiness'} and key not in result:
                continue
            unit = {'rows': '条', 'total_issues': '项'}.get(key) if tool == 'detect_data_quality' else None
            add([key], result[key], label, unit)
            claim = facts[-1]
            if tool == 'preview_data':
                claim['target']['deliverable'] = key in {'data', 'observation'}
                claim['limitations'] = ['仅源表当前顺序前行预览；不表示全表交付、随机样本或总体推断。']
            elif tool in {'quick_profile', 'assess_readiness'}:
                claim['limitations'].extend(result['limitations'])
            else:
                claim['limitations'] = list(result['limitations'])
    elif receipt["tool_name"] == "describe_dataset":
        from data_agent.tools.data_understand import describe_selection
        selection = describe_selection(receipt['method_parameters'],
            context.workspace._native_input_schema(receipt['method_parameters']['name']))
        if result.get("dataset") != receipt["method_parameters"]["name"]:
            raise ContractError("native_dataset", "描述结果与执行数据集不一致。")
        rows=result.get("shape",{}).get("rows")
        if type(rows) is not int or rows<0: raise ContractError("native_rows", "记录数无效。")
        if selection['publish_rows']:
            add(["shape","rows"],rows,"记录数","条")
            facts[-1]["target"]["statistic"]="rows"
        observed = result.get('observation_window', {})
        expected = context.workspace._publication_observed_date_scope(result['dataset'],binding['data_identities'][result['dataset']])
        if expected is None or encode(observed)!=encode(expected):
            raise ContractError('native_observed_dates','日期观测与原来源的真实日期类型、值和数量不一致。')
        for column,window in result.get("observation_window",{}).get("columns",{}).items():
            days=_days(window["min"],window["max"])
            path=["observation_window","columns",column]
            add(path,days,"观测日期含首尾日数","天",window["min"]+"/"+window["max"],
                {"operator":"inclusive_calendar_days","operand_paths":[path+["min"],path+["max"]]})
        for index,field in enumerate(result.get("field_statistics",[])):
            column=field["name"]
            if not selection['full_profile'] and column not in selection['field_columns']:
                # Legacy incidental detail never expands this explicit call.
                # New executions use the same producer selection above.
                continue
            measured={key:field[key] for key in _owned_delivery_contracts.DESCRIBE_FIELD_STATISTICS if key in field}
            measured.update({key:value for key,value in field.get("stats",{}).items() if key in _owned_delivery_contracts.DESCRIBE_NUMERIC_STATISTICS})
            for statistic,value in measured.items():
                # Undefined statistics are local gaps, never a reason to lose row/date facts.
                if value is None or (type(value) is float and not math.isfinite(value)): continue
                path=["field_statistics",index]+(["stats"] if statistic in field.get("stats",{}) else [])+[statistic]
                add(path,value,column+"："+statistic,"percent" if statistic=="missing_pct" else None)
                facts[-1]["target"].update(metric=column,statistic=statistic)
        for fact in facts:
            fact['limitations'] = list(result.get('limitations', fact['limitations']))
            fact['scope']['time_scope'] = encode(observed) if observed else ''
            fact['target']['observed_date_columns'] = deepcopy(observed) if observed else {
                'kind':'observed_date_columns','columns':{},'collection_cutoff':'unknown'}
            path = fact['basis_refs'][0]['result_path']
            date_column = path[2] if path[:2]==['observation_window','columns'] else None
            if date_column is not None:fact['target']['metric']=date_column
            fact['target']['output_scope']={'fields':[fact['target']['metric']] if fact['target'].get('metric') else [],
                'granularity':'aggregate','row_scope':None}
    elif receipt["tool_name"] == "compare_periods":
        actual = context.workspace._publication_period_comparison_result(receipt["method_parameters"])
        if actual is None:
            raise ContractError("result_contract_mismatch", "时段比较的真实来源不可核。")
        if (actual.get('reference_date')!=result.get('reference_date')
                or encode(actual.get("combined")) != encode(result.get("combined"))
                or any(encode(actual[period][key]) != encode(result[period][key])
                       for period in ("period_a", "period_b") for key in ("rows", "day_count"))):
            raise ContractError("native_combined_scope", "合并范围日历并集或源记录数不匹配；不能重复计重叠窗口。")
        if encode(actual) != encode(result):
            raise ContractError("result_contract_mismatch", "时段比较原合计、差值、日均、完整分组或真实范围与实际来源不一致。")
        scope=encode({p:result[p]["range"] for p in ("period_a","period_b")})
        groups=[]
        if result.get("dimensions"):
            for i,row in enumerate(result.get("comparisons",[])):
                for metric,item in row.items():
                    if metric not in {"dimension","dimension_values"}: groups.append((["comparisons",i,metric],metric+" / "+row["dimension"],metric,item,("a","b","diff")))
        else:
            for metric,item in (result.get("metrics") or {}).items():
                groups.append((["metrics",metric],metric,metric,item,("period_a","period_b","diff")))
        if not groups: raise ContractError("native_metrics", "该比较结果尚无完整指标组。")
        for path,label,metric,item,keys in groups:
            exact = item["exact_aggregates"]
            aggregation = item["aggregation"]
            ratio = aggregation["operator"] == "ratio_of_sums"
            keys_to_publish = keys
            if ratio:
                formula = ("窗口比率 = SUM(" + aggregation["numerator"] + ") / SUM("
                           + aggregation["denominator"] + ")；不是逐行比率之和")
                missing = [period for period, operands in aggregation["operand_sums"].items()
                           if operands["denominator"] in (None, 0) or operands["numerator"] is None]
                if missing:
                    keys_to_publish = keys[:2]
                elif any(value is None for value in exact.values()):
                    raise ContractError("native_ratio", "窗口比率或差值超出原精度可发布范围。")
            if keys_to_publish == keys and exact[keys[0]] not in (None, 0) and exact[keys[2]] is not None and item['change_pct'] is None:
                raise ContractError("native_percent", "相对变化超出原精度可发布范围。")
            for key, title in zip(keys_to_publish, ("前期", "后期", "差值")):
                add(path+["exact_aggregates",key],exact[key],label+"："+title,None,scope)
                fact = facts[-1]
                fact["target"]["metric"] = metric
                if ratio:
                    fact["target"]["statistic"] = "ratio_of_sums"
                    if missing:
                        limitation = "窗口比率的分母为零或原列合计缺失：" + ", ".join(missing)
                        fact["target"]["completion_gap"] = {
                            "status": "evidence_insufficient", "reason": limitation + "。差值与相对变化未知。"}
                        fact["limitations"].append(limitation + "；差值与相对变化未知。")
                    fact["limitations"].append(formula)
            if keys_to_publish == keys:
                add(path+["change_pct"],item["change_pct"],label+"：相对变化","percent",scope)
                facts[-1]["target"]["metric"]=metric
        for period,label in (("period_a","前期"),("period_b","后期")):
            for key,unit in (("rows","条"),("day_count","天")):
                add([period,key],result[period][key],label+("记录数" if key=="rows" else "含首尾日数"),unit,scope)
        for key,label,unit in (("row_count","合并范围记录数","条"),("day_count","合并范围日历日数","天")):
            add(["combined",key],result["combined"][key],label,unit,scope)
        comparison_key="comparisons" if result.get("dimensions") else "metrics"
        add([comparison_key],result[comparison_key],"完整时段比较（含真实有效范围）",None,scope)
        facts[-1]["target"].update(deliverable=True)
        add(["observation"],result["observation"],"时段比较原日期范围审计",None,scope)
        for claim in facts:
            path=claim["basis_refs"][0]["result_path"];gaps=list(result["completion_gaps"]) if path[0]!="observation" and path[-1] not in {"day_count"} else []
            if path[:1]==["metrics"] and len(path)>1:item=result["metrics"][path[1]]
            elif path[:1]==["comparisons"] and len(path)>2:item=result["comparisons"][path[1]][path[2]]
            else:item=None
            if item:
                point=path[-1] if "exact_aggregates" in path and path[-1]!="diff" else None
                gaps+=item["period_gaps"].get(point,[]) if point else item["completion_gaps"]
                if path[-1]=="change_pct" and item["percentage_limitation"]:gaps.append(item["percentage_limitation"])
                if claim["value"] is None:gaps.append("该期值或派生量未知；不能把未观测/不可计算当零。")
            if path==[comparison_key]:
                for _,_,_,item,_ in groups:gaps+=item["completion_gaps"]+([item["percentage_limitation"]] if item["percentage_limitation"] else [])
            claim["limitations"].extend(result["limitations"])
            if gaps:claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":" ".join(dict.fromkeys(gaps))}
            elif item:claim["target"].pop("completion_gap",None)

    else:
        selected=_owned_delivery_contracts.RESULT_FIELDS.get(receipt["tool_name"])
        if selected is None:
            raise ContractError("native_unsupported", "该工具没有公开测量适配；原产物仍可保留，不能自动提升任意字段。")
        if result.get("method_contract"):
            dataset=receipt.get("method_parameters",{}).get("name")
            if result.get("data_identity") is not None and result.get("data_identity")!=binding["data_identities"].get(dataset):
                raise ContractError("native_method_identity", "方法产物的原数据身份不匹配。")
        limits=list(result.get("limitations") or [])+["原工具返回值；单位未声明时保持未知，不能升级为因果识别或已验证外推"]
        if receipt["tool_name"]=="run_python":
            if result.get("result_data_status")!="available" or not result.get("dataset_reads"):
                raise ContractError("native_python", "Python 没有结构化执行值与实际读取身份；stdout 不作为事实。")
            parameters=receipt.get("method_parameters",{}).get("business_parameters") or {}
            if result.get("business_parameters",{})!=parameters:
                raise ContractError("native_python_parameters","Python 执行参数与前置回执不一致。")
            limits += ["探索性 Python 计算，尚未授予推断或预测验证强度", "业务参数为执行前声明，不证明方法正确或预测有效"]
        if receipt["tool_name"] in {"classification","regression_analysis"}:
            _validate_supervised_result(receipt,result,binding)
        if receipt["tool_name"]=="shap_analysis":
            _validate_shap_result(receipt,result,binding)
        if receipt["tool_name"]=="ab_test":
            _validate_ab_result(receipt,result)
        if receipt["tool_name"]=="causal_analysis":
            _validate_did_result(receipt,result)
        if receipt["tool_name"]=="correlation_analysis":
            _validate_correlation_result(receipt,result)
        if tool=='forecast':
            _validate_forecast_result(context,receipt,result,binding)
        if tool in _owner_data_agent_agent_publication_facts._EXACT_WORKSPACE_RESULTS and (effect is None or tool not in {"top_n", "synthesize_time_series"}):
            _owner_data_agent_agent_publication_facts._validate_workspace_result(context, receipt, result)
        if receipt["tool_name"]=="distribution_analysis":
            _validate_distribution_result(context,receipt,result)
            selected=[key for key in result if key!="_suggested_next"]
        for key in selected:
            if key in result:
                value=result[key]
                encode(value)
                facts.append(_claim(receipt,binding,[key],value,receipt["tool_name"]+"："+key,
                    limitations=limits,scope=encode({k:result[k] for k in ("date_range","coverage","observation_window","parameters") if k in result})))
                if receipt["tool_name"]=="run_python": facts[-1]["target"]["parameters"].update(parameters)
                if receipt["tool_name"]=="curve_fitting" and key=="scenarios":
                    facts[-1]["label"]="未验证参数情景（未来真实值未知）"
                    facts[-1]["target"]["statistic"]="scenario"
                facts[-1]["target"]["deliverable"] = key not in {"parameters","method","status","claim_ceiling","zero_value_semantics","limitations","source_identities","validation","coverage","missing_aligned_dates","right_censoring","analysis_unit","sort_by","ascending"} and value is not None and value != [] and value != {}
                if receipt["tool_name"]=="correlation_analysis":
                    facts[-1]["target"]["deliverable"]=key=="correlation_matrix"
                    if key=="correlation_matrix":facts[-1]["unit"]="无量纲"
                if receipt["tool_name"]=="causal_analysis":
                    facts[-1]["target"]["deliverable"]=key in {"did_effect","ci_95","standard_error","p_value","group_means","cell_counts","total_observations"}
                    if value is None:
                        facts[-1]["target"]["completion_gap"]={"status":"evidence_insufficient","reason":result["inference_limitation"]}
                    if key=="did_effect": facts[-1]["label"]="DID差中差点估计（因果假设未验证）"
                    if key=="p_value":facts[-1]["unit"]="无量纲"
        if not facts: raise ContractError("native_fields", "该结果没有对应的原生公开字段。")
    if receipt["tool_name"]=="distribution_analysis":
        for column in selected:
            row=result[column];excluded=row["observation"]["excluded_nonfinite"]
            scope_gap={"status":"evidence_insufficient","reason":f"{column} 有 {excluded} 条非有限值被排除；仅 {row['count']} 条有限观测已计算，原范围未完整覆盖。"} if excluded else None
            for claim in facts:
                if claim["basis_refs"][0]["result_path"]==[column]:
                    claim["limitations"].extend(row["limitations"])
                    if scope_gap:claim["target"]["completion_gap"]=deepcopy(scope_gap)
                    elif any(row[k] is None for k in ("mean","std","skewness","kurtosis")) or any(v is None for v in row["quantiles"].values()) or row["normality_test"]["p_value"] is None:
                        claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":"部分分布统计或正态性推断未知；可计算描述量保留。"}
            for statistic in ("count","mean","std","min","25%","50%","75%","max"):
                quantile=statistic in row["quantiles"]
                value=row["quantiles"][statistic] if quantile else row[statistic]
                if value is not None:_number(value)
                add([column,"quantiles",statistic] if quantile else [column,statistic],value,column+"："+statistic)
                facts[-1]["target"].update(metric=column,statistic=statistic,deliverable=True)
                facts[-1]["limitations"].extend(row["limitations"])
                if scope_gap:facts[-1]["target"]["completion_gap"]=deepcopy(scope_gap)
                elif value is None:facts[-1]["target"]["completion_gap"]={"status":"evidence_insufficient","reason":column+" 没有可用有限观测；"+statistic+" 未知。"}
    if receipt['tool_name']=='run_python' and receipt['method_parameters'].get('outputs'):
        from data_agent.tools.sandbox import validate_python_input_views
        validate_python_input_views(receipt['operation_binding'].get('input_projections'),result.get('input_views'),result['inputs'])
        facts=[]
        if result.get('outputs')!=receipt['method_parameters']['outputs'] or result.get('inputs')!=receipt['method_parameters']['inputs']:
            raise ContractError('native_python_contract','Python原输入/输出声明与回执不符。')
        if set(result.get('dataset_reads',[]))!=set(result['inputs']):
            raise ContractError('native_python_reads','Python实际读取集合与原声明不符。')
        for item in result['outputs']:
            add(['result_data',item['key']],result['result_data'][item['key']],'探索性Python程序输出：'+item['key'])
            facts[-1]['target']['input_views']=deepcopy(result['input_views'])
            facts[-1]['scope']['population']='本轮许可内的Python输入副本'
            facts[-1]['limitations']=['该值为原代码在已冻结许可输入副本上的可重放程序输出；不证明任意业务公式、推断或预测有效。']
            facts[-1]['target']['completion_gap']={'status':'evidence_insufficient','reason':'自定义程序输出尚无该专业业务量的独立方法证明。'}
    if receipt["tool_name"]=="forecast":
        method={'method':result['method'],'status':result['status'],'reason_code':result['reason_code'],
            'requested_method':result['parameters']['requested_method'],'periods':result['periods'],
            'date_column':result['date_col'],'value_column':result['parameters']['target_col'],
            'observation':{key:deepcopy(value) for key,value in result['observation'].items() if key!='timestamp_aggregation'},
            'date_range':deepcopy(result['date_range']),
            'backtest_split':deepcopy(result['backtest_split']),'interval':deepcopy(result['interval'])}
        for claim in facts:
            key=claim["basis_refs"][0]["result_path"][0]
            claim['target']['forecast_method']=deepcopy(method)
            claim['target']['output_scope']={'granularity':'aggregate','row_scope':None,
                'fields':sorted({result['date_col'],method['value_column']} if key in {'forecast','observation'} else
                    {result['date_col']} if key=='date_range' else {method['value_column']})}
            claim["target"]["metric"]=result["parameters"]["target_col"]
            claim["label"]="原有序留出预测（启发带未校准）："+key
            gaps=[]
            if result['observation']['excluded_rows']:
                gaps.append('原范围存在无效或缺失记录；仅有效历史已计算，完整排除数量按原源整体审计交付。')
            if result['reason_code']=='insufficient_time_points':gaps.append('有效时间点不足以同时完成留出回测和预测。')
            elif result['reason_code']=='missing_time_intervals':gaps.append('时间间隔不完整或不规则；未补值，未生成预测。')
            elif result['interval']['residual_std'] is None:
                gaps.append('留出残差不足或样本标准差不可计算；保留点预测，残差启发带上下界未知。')
            if any(row[k] is None for row in result.get('forecast',[]) for k in ('yhat_lower','yhat_upper')) and result['interval']['residual_std'] is not None:
                gaps.append('部分残差启发带边界不可计算，保留点预测和未知边界。')
            if key=="observation":gaps=[]
            elif key in {"backtest","date_range"}:gaps=[g for g in gaps if "原范围" in g]
            if gaps:claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":" ".join(gaps)}
    if receipt["tool_name"]=="synthesize_time_series":
        from data_agent.tools.multifile import synthesis_method_details
        method=synthesis_method_details(result)
        for claim in facts:
            key=claim["basis_refs"][0]["result_path"][0]
            claim['target']['synthesis_method']=deepcopy(method)
            claim['target']['output_scope']={'granularity':'aggregate','row_scope':None,
                'fields':sorted({method['date_column']} if key=='aligned_rows' else
                    {method['date_column'],*method['metric_map'].values()})}
            claim["target"]["deliverable"]=key in {"aligned_data","aligned_rows","coverage","observation","missing_aligned_dates"}
            if key=="aligned_data":
                claim['target']['synthesis_contributions']=deepcopy(result['aligned_contributions'])
                claim["label"]="多来源自然日合计与外对齐原值"
                gaps=[]
                if any(row['excluded_rows'] for row in result['observation'].values()):
                    gaps.append('部分来源存在缺失或无效观测；仅有效范围已计算，完整排除数量按各源整体审计交付。')
                if any(result['missing_aligned_dates'].values()):
                    gaps.append('来源在部分对齐日期没有有效观测；对应值未知，不补零。')
                if gaps:claim['target']['completion_gap']={'status':'evidence_insufficient','reason':' '.join(gaps)}
    if receipt["tool_name"]=="analyze_time_series":
        from data_agent.tools.eda import time_series_method_items
        method=dict(deepcopy(result['parameters']),date_range=deepcopy(result['date_range']),**deepcopy(result['observation']))
        time_series_method_items(method)
        for claim in facts:
            claim['target']['time_series_method']=deepcopy(method)
            key=claim["basis_refs"][0]["result_path"][0];claim["target"].update(metric=result["parameters"]["value_col"],deliverable=True)
            claim['target']['output_scope']={'fields':([method['date_col'],method['value_col']]
                if key in {'observation','date_range','window_comparisons','change_points'} else [method['value_col']]),
                'granularity':'metadata' if key=='observation' else 'aggregate','row_scope':None}
            gaps=list(result["completion_gaps"]) if key!="observation" else []
            if key=="trend" and result["trend"]["inference_limitation"]:gaps.append(result["trend"]["inference_limitation"])
            if key in {"window_comparisons","change_points"} and (result["data_points"]<10 or any(r["change_pct"] is None for r in result["window_comparisons"])):gaps.append("滑窗未计算或存在零前均值；部分百分比/阈值判定未知，绝对差保留。")
            if key in {"autocorrelation","seasonality"} and result["seasonality"]["autocorrelation"] is None:gaps.append("有效点不足或序列退化，自相关候选未知；未验证季节性。")
            if gaps:claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":" ".join(gaps)}
    if receipt["tool_name"]=="attribution_analysis":
        from data_agent.tools.factor_analysis import attribution_method_items
        method=dict(deepcopy(result['parameters']),method=result['method'],status=result['status'],reason_code=result['reason_code'],claim_ceiling=result['claim_ceiling'],
            effective_n=result['effective_n'],source_rows=result['observation']['source_rows'],excluded_rows=result['observation']['excluded_rows'],
            excluded_features=deepcopy(result['excluded_features']),unstable_features=deepcopy(result['unstable_features']),
            filter_fields=[column for column,audit in result['observation']['columns'].items() if audit['used_for_filter']])
        attribution_method_items(method)
        for claim in facts:
            claim['target']['attribution_method']=deepcopy(method)
            key=claim["basis_refs"][0]["result_path"][0]
            public_fields=[method['target']];grain='aggregate'
            if key=='observation':public_fields=[method['target'],*method['features']];grain='metadata'
            elif key in {'unit_observation','time_observation'}:
                column=method['analysis_unit' if key=='unit_observation' else 'time_col']
                public_fields=[column] if column else [];grain='metadata'
            elif key in {'estimates','bivariate_associations'}:public_fields+=[row['feature'] for row in result[key]]
            elif key=='vif':public_fields+=list(result[key])
            elif key in {'excluded_features','unstable_features'}:
                public_fields=list(result[key]);grain='metadata'
                if key=='excluded_features' and 'mathematical_identity_with_target' in result[key].values():
                    public_fields=[method['target'],*method['features']]
            claim['target']['output_scope']={'fields':list(dict.fromkeys(public_fields)),'granularity':grain,'row_scope':None}
            claim["target"].update(metric=result["parameters"]["target"],deliverable=True)
            claim["label"]="因素调整关联（非因果）："+key
            if key in {"estimates","bivariate_associations","vif"} and result["completion_gaps"]:
                claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":"原因素方法有排除、未估计或未知推断；已核结果保留，具体数量及原因按本轮获准方法详情交付。"}
    if receipt["tool_name"]=="contribute_decomposition":
        counts=[value for period in ('period_a','period_b') for key,value in result[period].items()
            if key in {'rows','day_count','weekday_count','weekend_count'}]+list(result['observation'].values())
        if any(type(value) is not int or value<0 for value in counts):
            raise ContractError('result_contract_mismatch','贡献分解实际计数必须是原非负整数，不能用布尔状态替代。')
        method={'aggregation':result['agg_func'],'metric':result['metric'],'dimension':result['dimension'],
            'date_column':result['parameters']['date_col'],'reference_date':result['reference_date'],
            'periods':{key:{name:deepcopy(result[key][name]) for name in
                ('range','rows','day_count','weekday_count','weekend_count')} for key in ('period_a','period_b')},
            'observation':deepcopy(result['observation']),
            'percentage_denominators':deepcopy(result['percentage_denominators']),
            # These are the original pre-rounding operands used by the method,
            # not denominators reverse-engineered from rounded display values.
            'denominator_values':deepcopy(result['percentage_denominator_values'])}
        for claim in facts:
            key=claim["basis_refs"][0]["result_path"][0]
            claim['target']['contribution_method']=deepcopy(method)
            denominator={'decomposition':'contribution_pct','total_change_pct':'total_change_pct',
                         'daily_normalized':'daily_change_pct'}.get(key)
            claim['target']['contribution_method']['denominator_values']={name:value
                for name,value in method['denominator_values'].items() if name==denominator}
            claim["target"]["deliverable"]=key in {"decomposition","total_change","total_change_pct","period_a","period_b","comparability","daily_normalized","observation"}
            if key=="total_change_pct":claim["unit"]="percent"
            if key=="decomposition" and result["completion_gaps"]:
                gaps=[]
                if result['observation']['excluded_rows']:
                    gaps.append('原范围存在缺失或无效记录；仅有效范围已计算，完整排除数量按源整体审计披露资格交付。')
                if result['percentage_denominator_values']['contribution_pct']==0:
                    gaps.append('总变化为0，贡献百分比未知；绝对贡献仍保留。')
                claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":" ".join(gaps)}
            if key=="total_change_pct" and claim["value"] is None:
                claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":"前期值为0，总体变化百分比未知；原值与绝对变化保留。"}
    if receipt["tool_name"]=="top_n":
        parameters=result['parameters']
        ranking={'sort_by':parameters['sort_by'],'ascending':parameters['ascending'],'requested_n':parameters['n'],
            'columns':deepcopy(parameters['columns']),'source_rows':result['observation']['source_rows'],
            'returned_rows':result['observation']['returned_rows']}
        from data_agent.tools.eda import top_n_method_items
        top_n_method_items(ranking)
        for claim in facts:
            claim['target']['ranking_method']=deepcopy(ranking)
            key=claim["basis_refs"][0]["result_path"][0]
            if key=='observation':
                claim['target']['output_scope']={'fields':[],'granularity':'metadata','row_scope':None}
            claim["target"]["deliverable"]=key in {"records","observation","n"}
            if key=='n':claim['unit']='条'
    if receipt["tool_name"]=="segmentation_analysis":
        from data_agent.tools.eda import segmentation_method_items
        method=dict(deepcopy(result['parameters']),actual_n_clusters=result['n_clusters'],
            source_rows=result['observation']['source_rows'],effective_rows=result['observation']['effective_rows'],
            excluded_rows=result['observation']['excluded_rows'],missing_by_feature=deepcopy(result['observation']['missing_by_feature']))
        segmentation_method_items(method)
        for claim in facts:
            claim['target']['segmentation_method']=deepcopy(method)
            # Counts now occupy their qualified actual method positions;
            # the fixed policy footer must not bypass those positions.
            claim['limitations'][0]='请求簇数与实际非空簇数分别保留；簇编号只是当前模型标签，不代表业务等级。'
            key=claim["basis_refs"][0]["result_path"][0]
            if key=='observation':
                claim['target']['output_scope']={'fields':list(method['features']),'granularity':'metadata','row_scope':None}
            claim["target"]["deliverable"]=key in {"clusters","observation","requested_n_clusters","n_clusters","total_samples"}
            if key in {"requested_n_clusters","n_clusters"}:claim["unit"]="簇"
            elif key=="total_samples":claim["unit"]="条"
            if key=="clusters" and result["completion_gaps"]:
                claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":" ".join(result["completion_gaps"])}
    if receipt["tool_name"]=="cohort_analysis":
        from data_agent.tools.eda import cohort_method_items
        method=dict(deepcopy(result['parameters']),observed_dates=deepcopy(result['observation_window']),
            final_month_incomplete=result['final_month_incomplete'],**deepcopy(result['observation']))
        cohort_method_items(method)
        for claim in facts:
            claim['target']['cohort_method']=deepcopy(method)
            key=claim["basis_refs"][0]["result_path"][0]
            if key=='observation':
                claim['target']['output_scope']={'fields':[method['user_col'],method['time_col']],
                    'granularity':'metadata','row_scope':None}
            claim["target"]["deliverable"]=key in {"cohorts","observation"}
            if key=="cohorts" and result["status"]=="partial":
                claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":"原范围有 "+str(result["observation"]["excluded_rows"])+" 条缺失用户/缺失或无效时间记录被排除；已计算的有效观测留存矩阵仍保留。"}
    if receipt["tool_name"]=="funnel_analysis":
        from data_agent.tools.eda import funnel_method,funnel_method_items
        if 'overall_operands' not in result:raise ContractError('native_funnel_method','原漏斗结果缺少同次真实比率操作数。')
        method=funnel_method(result);funnel_method_items(method)
        c=method['configuration'];mode=method['mode']
        quantities=([c['user_col']] if mode=='steps' else [c['count_col']] if mode=='aggregate' else c['rate_cols'])
        labels=([c['event_col']] if mode=='steps' else [c['step_col']] if mode=='aggregate' else [])
        for claim in facts:
            claim['target']['funnel_method']=deepcopy(method)
            key=claim["basis_refs"][0]["result_path"][0]
            public_fields=(list(dict.fromkeys([quantities[0],quantities[-1]])) if key=='overall_conversion' and mode=='rates'
                else list(quantities) if key=='overall_conversion' else [*quantities,*labels])
            if key=='dimension_funnels' and c['dimension']:public_fields.append(c['dimension'])
            claim['target']['output_scope']={'fields':list(dict.fromkeys(public_fields)),'granularity':'aggregate','row_scope':None}
            claim["target"]["deliverable"]=key in {"steps","overall_conversion","dimension_funnels","biggest_drop"} and (key!="dimension_funnels" or result[key] is not None)
            if key=="overall_conversion":claim["unit"]="无量纲"
            if result["status"]=="partial" and claim["target"]["deliverable"]:
                claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":"漏斗含缺失步骤、未知量或零分母；已知步骤和完整分组仍保留。"}
    if receipt["tool_name"] in {"classification","regression_analysis","shap_analysis"}:
        for claim in facts:
            key=claim["basis_refs"][0]["result_path"][0]
            if receipt["tool_name"]=="shap_analysis":
                claim["target"].update(metric=result["target"],deliverable=key in {"shap_importance","per_class_importance","n_observations"} and (key=="shap_importance" or claim["value"] not in (None,[],{})))
                if key=="shap_importance" and claim["value"] is None:
                    claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":"模型未返回全部类别解释；完整总体重要性未知。"}
            else:
                claim["target"].update(metric=result["target_col"],deliverable=key in {"metrics","feature_importance","class_metrics","confusion_matrix","coefficients_by_class","coefficients","train_size","test_size","cv"} and claim["value"] not in (None,[],{}))
                claim["limitations"].append("实际算法："+result["method"]+"；验证：random_holdout（按行，非时间验证）")
    if receipt["tool_name"]=="ab_test":
        from data_agent.tools.statistics import ab_method,ab_method_items
        method=ab_method(result)
        ab_method_items(method)
        for claim in facts:
            claim["target"].update(metric=result["metric_col"],deliverable=claim["basis_refs"][0]["result_path"][0] in {"groups","difference","test","contingency_table","paired_sample_size"})
        products=[(["test","p_value"],result["test"]["p_value"],"A/B检验p值","无量纲"),
                  (["test","statistic"],result["test"]["statistic"],"A/B检验统计量","无量纲")]
        if "difference" in result:
            products.append((["difference","absolute"],result["difference"]["absolute"],"A/B第二组减第一组差值（因果假设未验证）",None))
            if "confidence_interval_95" in result["difference"]:
                products.append((["difference","confidence_interval_95"],result["difference"]["confidence_interval_95"],"配对均值差95%区间",None))
        for path,value,label,unit in products:
            add(path,value,label,unit)
            facts[-1]["target"].update(metric=result["metric_col"],deliverable=True)
            facts[-1]["limitations"]=list(result["limitations"])
            if value is None:facts[-1]["target"]["completion_gap"]={"status":"evidence_insufficient","reason":"A/B样本不足或检验方差退化；该产物未知。"}
        if result.get("status")=="limited":
            for claim in facts:
                if claim["basis_refs"][0]["result_path"]==["test"]:
                    claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":"A/B推断不足；统计量、p值或区间未知。"}
        for claim in facts:
            claim['target']['ab_method']=deepcopy(method)
            output_fields=[result['metric_col']]
            if claim['basis_refs'][0]['result_path'] in (['groups'],['contingency_table']):output_fields.append(result['group_col'])
            claim['target']['output_scope']={'fields':output_fields,'granularity':'aggregate','row_scope':None}
    if receipt["tool_name"]=="what_if_simulation" and result.get("mode")=="optimize":
        for claim in facts:
            claim["limitations"]=list(result["limitations"])+["实际方法：约束分配候选（份额/逐次剪裁）。"]
            if claim["basis_refs"][0]["result_path"]==["breakdown"] and result["status"]!="candidate_verified":
                claim["value"]=None
                claim["target"]["deliverable"]=True
                claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":"当前方法未找到通过全部边界与目标复核的候选；不证明数学不可行。"}
    if receipt["tool_name"]=="what_if_simulation" and result.get("mode") in {"sensitivity","sensitivity_reverse","predict"}:
        for claim in facts:
            claim["limitations"]=list(result["limitations"])
            key=claim["basis_refs"][0]["result_path"]
            if result.get("status")=="limited" and key in (["breakdown"],["required_total_pct"]):
                claim["target"]["deliverable"]=True
                claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":"总量为零且目标非零，等比例反推及比例未知；基线、目标和缺口仍可计算。"}
    if receipt["tool_name"]=="transform_data":
        transform_config=None
        if receipt['method_parameters']['operation'] not in {'filter','resample'}:
            from data_agent.tools.data_transform import transform_method,_transform_sources
            transform_config=transform_method(receipt['method_parameters'],{name:list(context.workspace._native_input_schema(name) or {})
                for name in _transform_sources(receipt['method_parameters'])})
        if transform_config is not None and result.get('transform_method')!=transform_config:
            raise ContractError('native_transform_method','原变换配置与准确参数及实际输入字段不一致。')
        if result.get("source_dataset")!=receipt["method_parameters"]["name"] or result.get("dataset") not in binding["data_identities"]:
            raise ContractError("native_transform_scope", "派生结果未绑定原执行来源和派生身份。")
        # The produced table and the read sources are different subjects.
        # Receipt ancestry proves provenance, never an equal row count.
        for claim in facts:
            if claim["basis_refs"][0]["result_path"] == ["rows"]:
                claim["label"] = "派生表 " + result["dataset"] + " 记录数"
                claim["unit"] = "条"
                claim["scope"]["dataset"] = result["dataset"]
                claim["target"]["dataset"] = result["dataset"]
                claim["target"]["subject_data_identities"] = {
                    result["dataset"]: deepcopy(binding["data_identities"][result["dataset"]])}
        observed=result.get("source_observation")
        if "aggregate_measurements" in result:
            actual = context.workspace._publication_group_aggregate_result(receipt["method_parameters"])
            if (actual is None or actual["measurements"] != result["aggregate_measurements"]
                    or actual["source_rows"] != (observed or {}).get("rows")):
                raise ContractError("native_aggregate_result", "聚合测量与原参数、实际全部来源范围或回放结果不一致。")
            for index, measurement in enumerate(result["aggregate_measurements"]):
                quantity = measurement["quantity"]
                label = "源表记录数" if quantity == "rows" else str(measurement["metric"]) + (" 合计" if quantity == "sum" else " 非缺失记录数")
                add(["aggregate_measurements", index, "value"], measurement["value"], label, "条" if quantity in {"rows", "count"} else None)
                claim = facts[-1]
                claim["target"].update(statistic=quantity, subject_data_identities={
                    result["source_dataset"]: deepcopy(binding["data_identities"][result["source_dataset"]])})
                if measurement["metric"] is not None:
                    claim["target"]["metric"] = measurement["metric"]
                claim["scope"].update(population="原分组聚合实际覆盖的全部源记录", grain="整个当前来源")
                claim["limitations"].append("原分组键覆盖全部源记录；size为行数，count为指定列非缺失数，sum全缺失为未知。")
                if measurement["value"] is None:
                    claim["target"]["completion_gap"] = {"status": "evidence_insufficient", "reason": "原聚合没有可交付的有限数值，合计保持未知。"}
        if observed is not None:
            if not isinstance(observed,dict) or result.get("operation")!="group_aggregate" or type(observed.get("rows")) is not int or type(result["rows"]) is not int or not 0<=result["rows"]<=observed["rows"]:
                raise ContractError("native_source_rows", "聚合源记录数或操作无效。")
            for claim in facts:
                if claim["basis_refs"][0]["result_path"]==["source_observation"]:
                    claim["label"]="源数据观测范围"
                if claim["basis_refs"][0]["result_path"]==["measurement_records"]:
                    claim["limitations"].append("count：非空值个数；size：组内行数；nunique：非空唯一值个数；sum：全缺失保留未知")
            for column,window in observed.get("observation_window",{}).get("columns",{}).items():
                path=["source_observation","observation_window","columns",column]
                add(path,_days(window["min"],window["max"]),"源观测日期含首尾日数","天",window["min"]+"/"+window["max"],
                    {"operator":"inclusive_calendar_days","operand_paths":[path+["min"],path+["max"]]})
        if result["operation"]=="resample":
            details = effect if effect is not None else _owner_data_agent_agent_publication_facts._resample_effect_details(context, receipt["method_parameters"], result)
            for claim in facts:
                if claim["basis_refs"][0]["result_path"] in (["measurement_records"],["resample_audit"]):
                    claim["limitations"].append("空日期桶或全缺失 sum 为未知；真实观测零保留为零。")
                    excluded=result['resample_audit']['excluded_rows']
                    if excluded:
                        claim['limitations'].append(f"{excluded} 条日期缺失或无法解析的记录已排除，原请求范围未完整覆盖。")
                    if "completion_gap" in details:claim["target"]["completion_gap"]=deepcopy(details["completion_gap"])
                if claim['basis_refs'][0]['result_path'] in (['measurement_records'],['resample_audit'],['columns']):
                    method=result['resample_audit']['method']
                    claim['target']['output_scope']={'granularity':
                        'aggregate' if claim['basis_refs'][0]['result_path']==['measurement_records'] else 'metadata',
                        'fields':list(dict.fromkeys([method['date_column'],*method['aggregation']])), 'row_scope':None}
                    claim['target']['resample_audit']=deepcopy(result['resample_audit'])
                    claim['target']['resample_output_rows']=result['rows']
        facts.extend(_confirmed_aggregate_claims(receipt,binding,result,aggregate_inputs))
        if transform_config is not None:
            for claim in facts:claim['target']['transform_method']=deepcopy(transform_config)
    if receipt["tool_name"]=="curve_fitting":
        args=receipt["method_parameters"]
        expected=context.workspace._publication_curve_observations(args)
        if (expected is None or result.get('method')!='curve_family_comparison'
                or encode(result.get('points'))!=encode(expected['points'])
                or type(result.get('effective_n')) is not int or result['effective_n']!=len(expected['points'])
                or encode(result.get('parameters'))!=encode(expected['parameters'])
                or encode(result.get('observed_x_range'))!=encode(expected['observed_x_range'])
                or result.get('limitations')!=expected['limitations']):
            raise ContractError('result_contract_mismatch','曲线实际点、配置、数量、坐标覆盖或原方法限制与真实来源不一致。')
        if args.get("compare_weights"):
            if encode(result.get("sensitivity"))!=encode(expected['sensitivity']):
                raise ContractError("result_contract_mismatch", "敏感性比较与当前原观测、人数及成熟/零值筛选不一致。")
        elif "sensitivity" in result:
            raise ContractError("result_contract_mismatch", "未请求敏感性比较，原件不能自报独立比较值。")
        if args.get("compare_weights") and result["sensitivity"]["max_absolute_difference"] is not None:
            add(["sensitivity","max_absolute_difference"],result["sensitivity"]["max_absolute_difference"],"最大绝对口径敏感性差")
        unit=scale_binding["unit"] if scale_binding else None
        declared=args.get("value_scale","unknown")
        if declared!="unknown" and unit and unit!={"fraction":"proportion","percentage_points":"percent"}.get(declared):
            raise ContractError("unit_scope_conflict", "声明呈现口径与有效原单位确认冲突。")
        from data_agent.tools.curve_fitting import _curve_series_columns, curve_output_fields
        for claim in facts:
            claim['target']['curve_observation']={'method':result['method'],'status':result['status'],
                'effective_n':len(expected['points']),'observed_x_range':deepcopy(expected['observed_x_range']),
                'configuration':dict(expected['parameters'],value_scale=args.get('value_scale','unknown'),
                    compare_weights=args.get('compare_weights',False),weight_col=args.get('weight_col',''),
                    mature_through_col=args.get('mature_through_col',''),
                    series_columns=_curve_series_columns(args.get('series_columns','')),
                    x_col=args.get('x_col',''),y_col=args.get('y_col','')),
                'value_fields':(list(dict.fromkeys(point['column'] for point in expected['points']))
                    if args.get('series_columns') else [args['y_col']]),
                'coordinate_fields':(list(dict.fromkeys(point['column'] for point in expected['points']))
                    if args.get('series_columns') else [args['x_col']]),
                'range_limitation_index':2 if expected['observed_x_range'] is not None else None}
        for index,point in enumerate(result.get("points",[])):
            _number(point["x"]);_number(point["y"])
            add(["points",index,"y"],point["y"],"观测点 "+str(point["x"]),unit)
            facts[-1]["target"]["metric"]=(receipt["method_parameters"].get("y_col") or point.get("column", ""))
    if tool=='curve_fitting':
        metadata=next(claim['target']['curve_observation'] for claim in facts if 'curve_observation' in claim['target'])
        for claim in facts:
            detail=deepcopy(metadata)
            path=claim['basis_refs'][0]['result_path']
            leaf=len(path)==3 and path[0]=='points' and path[-1]=='y'
            detail['label_fields']=([result['points'][path[1]]['column']] if args.get('series_columns') else [args['x_col']]) if leaf else []
            if leaf:claim['target']['curve_point']=deepcopy(result['points'][path[1]])
            claim['target']['curve_observation']=detail
            claim['target']['output_scope']={'fields':curve_output_fields(result,args,path),'granularity':'aggregate','row_scope':None}
            claim['limitations']=list(limits)
    for claim in facts:
        params=receipt.get("method_parameters",{})
        metric=params.get("value_col") or params.get("target_col") or params.get("y_col")
        if metric: claim["target"].setdefault("metric",metric)
    for claim in facts:
        product=_minimal_business_product(claim,receipt,result)
        if product is not None: claim["target"]["business_product"]=product
        if receipt['tool_name']=='compare_periods':
            from data_agent.tools.eda import comparison_chart_output_scope
            selected=list(product.get('metrics',[]))+list(result['parameters']['dimensions']) if product else []
            claim['target']['output_scope']=comparison_chart_output_scope(result,selected)
        elif receipt['tool_name']=='contribute_decomposition':
            from data_agent.tools.eda import contribution_output_scope
            claim['target']['output_scope']=contribution_output_scope(result,claim['basis_refs'][0]['result_path'])
        if receipt["tool_name"]=="curve_fitting":
            if scale_binding:
                claim["target"]["curve_scale_binding"]=deepcopy(scale_binding)
                if scale_binding.get('declaration') and scale_binding.get('declaration_display_allowed'):
                    claim['target']['source_scale_declaration'] = deepcopy(scale_binding['declaration'])
            path=claim["basis_refs"][0]["result_path"]
            if path==["sensitivity","max_absolute_difference"]:
                claim["label"]="最大绝对口径敏感性差"
            if path==["sensitivity"] and not result["sensitivity"]["points"]:
                claim["target"]["completion_gap"]={"status":"evidence_insufficient","reason":"没有共同成熟且有效的可比较观测，最大差未知。"}
            if (path==["points"] or len(path)==3 and path[0]=="points" and path[-1]=="y") and args.get("value_scale","unknown")!="unknown":
                claim['target']['curve_display']={'value_scale':args['value_scale'],
                    'basis':'execution_parameters','source_unit_verified':unit is not None}
                if unit is None:claim['limitations'].append('按本次实际调用参数的呈现口径显示；原值保留，源单位未独立核定。')
    # Successful native products own these closed data/method coverage limits.
    # Arbitrary requirement failures and audit rejection prose are not facts.
    for claim in facts:
        gap = claim.get("target", {}).get("completion_gap")
        if gap and gap["reason"] not in claim["limitations"]:
            claim["limitations"].append(gap["reason"])
        from data_agent.agent.publication.facts import source_limitations
        claim['limitations']=source_limitations(binding,claim['limitations'])
    from data_agent.agent.publication.source_units import apply_source_units
    facts, unit_gaps = apply_source_units(context,receipt,result,facts)
    if filtered:
        child = receipt['method_parameters']['name']
        proof = filter_proof
        # A filtered child's own full-table statistics remain valid. Its
        # ancestry alone cannot fulfill the unbounded original parent.
        identity = binding['data_identities'][child]
        producer = next((r for r in context.analysis_state.tool_receipts
                         if proof and r.get('id') == proof['producer_receipt_id']), None)
        for claim in facts:
            claim['target']['subject_data_identities'] = {child: deepcopy(identity)}
            if proof and claim.get('derivation', {}).get('operator') != 'inclusive_calendar_days':
                claim['target']['source_scope'] = deepcopy(proof)
                claim['basis_refs'].append({'receipt_id': producer['id'], 'session_id': session_id,
                    'tool_name': 'transform_data', 'result_sha256': proof['producer_result_sha256'],
                    'data_identities': deepcopy(producer['data_identities']),
                    'result_path': ['parameters', 'condition']})
    return facts, unit_gaps


def _validate_forecast_result(context,receipt,result,binding):
    """Bind the consumed original and prove source observations, never refit."""
    from data_agent.tools.result_reference import structured_result_digest
    def reject():raise ContractError('result_contract_mismatch','预测实际消费对象、原来源观测或方法范围与原执行不一致。')
    if (structured_result_digest(result)!=binding.get('result_sha256')
            or binding.get('result_sha256')!=receipt.get('structured_result_sha256')):reject()
    args=receipt['method_parameters'];identity=binding['data_identities'].get(args['name'])
    actual=context.workspace._publication_forecast_observations(args,identity)
    if actual is None:reject()
    for key in ('observation','parameters','date_range','backtest_split','reason_code'):
        if encode(result.get(key))!=encode(actual[key]):reject()
    n=actual['observation']['time_points']
    if (type(result.get('effective_n')) is not int or result['effective_n']!=n
            or result.get('date_col')!=actual['parameters']['date_col']
            or result.get('periods')!=actual['parameters']['periods']):reject()
    rows=result.get('forecast',[])
    if [row.get('date') for row in rows]!=actual['future_dates']:reject()
    expected_status='limited' if actual['reason_code'] else 'supported'
    allowed={'ordered_holdout_baselines'} if actual['reason_code'] else {'naive_last_value','linear_trend'}
    if result.get('status')!=expected_status or result.get('method') not in allowed:reject()
    interval=result.get('interval',{})
    if (interval.get('method')!='uncalibrated_residual_heuristic' or interval.get('multiplier')!=1.96
            or interval.get('coverage_probability') is not None or interval.get('future_uncertainty_validated') is not False
            or type(interval.get('residual_count')) is not int
            or interval['residual_count']!=(actual['backtest_split']['validation_points'] if actual['backtest_split'] else 0)):reject()
    scale=interval.get('residual_std')
    if scale is not None:
        _number(scale)
        if scale<0:reject()
    for row in rows:
        _number(row.get('yhat'))
        for key in ('yhat_lower','yhat_upper'):
            if row.get(key) is not None:_number(row[key])
            if scale is None and row.get(key) is not None:reject()
    # Numerical estimator/score/residual correctness belongs to the original
    # trusted producer and retained independent oracles. This consumer binds
    # that exact output; rerunning the same estimator is not independent proof.


def _validate_model_scenario(receipt,result,binding):
    import json
    from data_agent.tools.ml import _model_key
    def reject(message):raise ContractError("result_contract_mismatch",message)
    args=receipt["method_parameters"];identity=result.get("model_identity",{});changes=json.loads(args["feature_changes"])
    if args.get("mode")!="predict" or result.get("target_col")!=args["target_col"] or identity.get("target_col")!=args["target_col"] or identity.get("kind")!="regression" or identity.get("model_key")!=_model_key(args["name"],"regression",args["target_col"]) or identity.get("data_identity")!=binding["data_identities"].get(args["name"]):reject("模型情景没有绑定本会话当前来源的回归目标。")
    if result.get("claim_ceiling")!="model_scenario" or result.get("model_reused") is not True or not isinstance(changes,dict) or not changes or changes!=result.get("feature_changes") or set(changes)-set(identity.get("feature_cols",[])):reject("模型情景改变量或模型复用合同不一致。")
    for value in changes.values():_number(value)
    predictions=result.get("scenario_predictions",{});n=result.get("effective_rows")
    if type(n) is not int or n<1 or result.get("source_rows",-1)-result.get("excluded_missing_rows",-1)!=n:reject("模型情景有效观测数不一致。")
    for key in ("baseline","projected"):
        values=predictions.get(key,[])
        if not isinstance(values,list) or len(values)!=n:reject("模型情景原逐行预测不完整。")
        for value in values:_number(value)
    baseline=sum(predictions["baseline"])/n;projected=sum(predictions["projected"])/n;impact=projected-baseline
    if result.get("baseline")!=round(baseline,4) or result.get("projected")!=round(projected,4) or result.get("impact")!={"absolute":round(impact,4),"relative_pct":round(impact/abs(baseline)*100,2) if baseline!=0 else None}:reject("模型情景均值或变化不等于原逐行预测。")


def _validate_sensitivity_result(receipt,result):
    def reject(message):raise ContractError("result_contract_mismatch",message)
    args=receipt["method_parameters"];reverse=bool(args.get("target_value"));mode="sensitivity_reverse" if reverse else "sensitivity"
    params={"simulation_mode":mode,"simulation_dimension":args["dimension"]}
    if args.get("mode","sensitivity")!="sensitivity" or result.get("mode")!=mode or result.get("metric")!=args["metric"] or result.get("dimension")!=args["dimension"] or result.get("claim_ceiling")!="arithmetic_scenario":reject("算术情景方法、指标、维度或结论边界不匹配。")
    basis=result.get("basis_by_dimension",{});rows=result.get("breakdown",[])
    if not isinstance(basis,dict) or not basis or len(rows)!=len(basis) or len({r.get("dimension_value") for r in rows})!=len(basis) or {r.get("dimension_value") for r in rows}!=set(basis):reject("算术情景遗漏或重复实际分组。")
    for value in basis.values():_number(value)
    baseline=sum(basis.values())
    def same(actual,expected):
        if expected is None:return actual is None
        return type(actual) in (int,float) and math.isfinite(actual) and math.isclose(actual,expected,rel_tol=1e-10,abs_tol=1e-8)
    if reverse:
        if args.get("dim_value"):reject("反推不能静默忽略维度选择。")
        target=float(args["target_value"]);_number(target);gap=target-baseline;unknown=baseline==0 and gap!=0
        params["simulation_target"]=target
        if any(not same(result.get(k),v) for k,v in {"baseline_total":baseline,"target":target,"gap":gap,"required_total_pct":gap/baseline*100 if baseline!=0 else None}.items()):reject("反推总量、目标、缺口或比例不一致。")
        for row in rows:
            value=basis[row["dimension_value"]];required=None if unknown else (gap*value/baseline if baseline!=0 else 0.0)
            pct=required/value*100 if required is not None and value!=0 else None
            if not same(row.get("current"),value) or not same(row.get("required_change"),required) or not same(row.get("required_pct"),pct):reject("反推分组算术或未知边界错误。")
    else:
        change=args.get("change_pct",0);_number(change);selected=args.get("dim_value","");unknown=False
        params["simulation_change_pct"]=change
        if selected:
            if selected not in basis:reject("情景没有唯一实际维度选择。")
            params["simulation_dimension_value"]=selected
        projected=0.0
        for row in rows:
            key=row["dimension_value"];value=basis[key];new=value*(1+change/100) if not selected or key==selected else value;projected+=new
            if not same(row.get("baseline"),value) or not same(row.get("projected"),new) or not same(row.get("change"),new-value):reject("正向分组算术错误。")
        impact=projected-baseline;pct=impact/baseline*100 if baseline!=0 else None
        if not same(result.get("baseline",{}).get("total"),baseline) or not same(result.get("projected",{}).get("total"),projected) or not same(result.get("impact",{}).get("absolute"),impact) or not same(result.get("impact",{}).get("relative_pct"),pct):reject("正向情景总量或影响不一致。")
    if result.get("scenario_parameters")!=params or result.get("status")!=("limited" if unknown else "arithmetic_complete"):reject("情景参数或可计算状态与原派发不同。")


def _validate_allocation_result(receipt,result):
    import json
    def reject(reason):raise ContractError("result_contract_mismatch",reason)
    args=receipt["method_parameters"]
    constraints=json.loads(args.get("constraints") or "{}") if isinstance(args.get("constraints",""),str) else args["constraints"]
    if result.get("method")!="share_allocation_sequential_clipping" or result.get("goal_pct")!=args.get("goal_pct",0) or result.get("constraints")!=constraints or result.get("dimension")!=args.get("dimension") or result.get("metric")!=(args.get("target_metric") or args.get("metric")) or result.get("default_bounds")!={"min":-100,"max":100}:reject("分配的实际方法、目标或约束与原派发不同。")
    basis=result.get("basis_by_dimension",{})
    if not basis:reject("分配缺少各维原基数。")
    for value in basis.values():
        _number(value)
        if value<=0:reject("分组基数不为正。")
    baseline=sum(basis.values());target=baseline*(1+result["goal_pct"]/100)
    if not math.isclose(result["baseline"],baseline,rel_tol=1e-10,abs_tol=1e-8) or not math.isclose(result["target"],target,rel_tol=1e-10,abs_tol=1e-8):reject("分配总量与目标算术不匹配。")
    if result.get("status")=="candidate_not_found":
        if result.get("breakdown")!=[] or result.get("projected") is not None or result.get("actual_pct") is not None:reject("未核候选仍输出分配或预计总量。")
        return
    if result.get("status")!="candidate_verified" or result.get("verification")!={"all_bounds_satisfied":True,"target_satisfied":True}:reject("候选没有全部约束/目标核验。")
    rows=result.get("breakdown",[])
    if len(rows)!=len(basis) or {r.get("dimension_value") for r in rows}!=set(basis):reject("候选维度遗漏或重复。")
    for row in rows:
        dv=row["dimension_value"];current=basis[dv];c=constraints.get(dv,{})
        lower,upper=c.get("min",-100),c.get("max",100)
        for key in ("current","required_change","required_pct","min_pct","max_pct"):_number(row[key])
        if row["current"]!=current or row["min_pct"]!=lower or row["max_pct"]!=upper or not lower-1e-9<=row["required_pct"]<=upper+1e-9 or not math.isclose(row["required_change"],current*row["required_pct"]/100,rel_tol=1e-10,abs_tol=1e-8):reject("交付候选越界或每维变化算术错误。")
    projected=baseline+sum(r["required_change"] for r in rows)
    if not math.isclose(projected,target,rel_tol=1e-10,abs_tol=1e-8) or not math.isclose(result.get("projected",float("nan")),projected,rel_tol=1e-10,abs_tol=1e-8):reject("交付候选没有达到目标。")


def _validate_supervised_result(receipt,result,binding):
    """Verify declared algorithm and metrics from the original holdout predictions."""
    def reject(message):raise ContractError("result_contract_mismatch",message)
    args=receipt["method_parameters"];tool=receipt["tool_name"];requested=args.get("method","auto")
    algorithms={"classification":{"auto":"GradientBoostingClassifier","logistic":"LogisticRegression","rf":"RandomForestClassifier"},
                "regression_analysis":{"auto":"GradientBoostingRegressor","gbrt":"GradientBoostingRegressor","rf":"RandomForestRegressor","linear":"ElasticNet"}}
    if result.get("requested_method")!=requested or result.get("method")!=algorithms[tool].get(requested) or result.get("target_col")!=args["target_col"]:
        reject("模型实际算法、请求方法或目标指标与原派发不同。")
    if result.get("method_contract")!="analysis_method_result.v1" or result.get("data_identity")!=binding["data_identities"].get(args["name"]):reject("模型结果没有匹配原派发数据版本。")
    features=result.get("feature_cols",[])
    if not features or len(set(features))!=len(features) or args["target_col"] in features:reject("模型特征为空、重复或包含目标泄漏。")
    if args.get("features") and features!=list(dict.fromkeys(c.strip() for c in args["features"].split(",") if c.strip())):reject("模型特征与显式选择不同。")
    validation=result.get("validation",{});n=result.get("test_size");train=result.get("train_size")
    if type(n) is not int or type(train) is not int or min(n,train)<1 or validation.get("effective_rows")!=n+train or validation.get("scheme")!="random_holdout" or validation.get("stratified") is not False or validation.get("time_aware") is not False:
        reject("模型留出样本数或原验证设计不匹配。")
    if validation.get("random_state")!=42 or validation.get("test_fraction")!=.2 or validation.get("split_unit")!="row" or validation.get("source_rows",-1)-validation.get("excluded_missing_rows",-1)!=n+train or n!=math.ceil((n+train)*.2):reject("模型验证参数或有效样本数与原随机留出不一致。")
    truth=result.get("evaluation",{}).get("y_true",[]);pred=result.get("evaluation",{}).get("y_pred",[])
    if len(truth)!=n or len(pred)!=n:reject("模型原留出预测与样本数不同。")
    if tool=="classification":
        k=result.get("n_classes");mapping=result.get("label_mapping",[])
        if type(k) is not int or k<2 or len(mapping)!=k or [entry.get("encoded") for entry in mapping]!=list(range(k)) or any(type(v) is not int or not 0<=v<k for v in truth+pred):reject("分类原标签或编码不完整。")
        if result.get("positive_class")!=(mapping[1]["label"] if k==2 else None):reject("默认正类与公开标签映射不匹配。")
        matrix=[[sum(t==i and p==j for t,p in zip(truth,pred)) for j in range(k)] for i in range(k)]
        if result.get("confusion_matrix")!=matrix:reject("分类混淆计数不等于原留出预测。")
        precision=[];recall=[];f1=[]
        rows=result.get("class_metrics",[])
        if len(rows)!=k:reject("分类每类指标遗漏。")
        for i,row in enumerate(rows):
            tp=matrix[i][i];positive=sum(matrix[j][i] for j in range(k));support=sum(matrix[i]);p=tp/positive if positive else 0;r=tp/support if support else 0;f=2*p*r/(p+r) if p+r else 0
            precision.append(p);recall.append(r);f1.append(f)
            expected={"encoded":i,"label":mapping[i]["label"],"support":support,"precision":round(p,4),"recall":round(r,4),"f1":round(f,4)}
            if row!=expected:reject("分类每类指标与原混淆计数不同。")
        metrics={"accuracy":round(sum(t==p for t,p in zip(truth,pred))/n,4),"f1_macro":round(sum(f1)/k,4),"precision_macro":round(sum(precision)/k,4),"recall_macro":round(sum(recall)/k,4)}
        if k==2:metrics.update(f1=round(f1[1],4),precision=round(precision[1],4),recall=round(recall[1],4))
    else:
        for value in truth+pred:_number(value)
        mean=sum(truth)/n;sse=sum((a-b)**2 for a,b in zip(truth,pred));sst=sum((a-mean)**2 for a in truth)
        metrics={"r2":round(1-sse/sst if sst else 1 if not sse else 0,4),"rmse":round(math.sqrt(sse/n),4),"mae":round(sum(abs(a-b) for a,b in zip(truth,pred))/n,4)}
    if result.get("metrics")!=metrics:reject("模型评估指标不等于原留出预测的算术结果。")
    folds=args.get("cv_folds",0);cv=result.get("cv")
    if bool(folds)!=bool(cv):reject("模型CV执行与声明不一致。")
    if folds:
        if cv.get("scheme")!=("stratified_kfold_without_shuffle" if tool=="classification" else "kfold_without_shuffle") or cv.get("scoring")!=("accuracy" if tool=="classification" else "r2"):reject("模型CV设计或评分与声明不同。")
        scores=cv.get("scores",[])
        if cv.get("folds")!=folds or len(scores)!=folds:reject("模型CV折数不匹配。")
        for value in scores:_number(value)
        mean=sum(scores)/folds;std=math.sqrt(sum((v-mean)**2 for v in scores)/folds)
        if cv.get("mean")!=round(mean,4) or cv.get("std")!=round(std,4):reject("CV均值和标准差与各折分数不一致。")


def _validate_shap_result(receipt,result,binding):
    def reject(message):raise ContractError("result_contract_mismatch",message)
    from data_agent.tools.ml import _model_key
    model=result.get("model_identity",{});features=model.get("feature_cols",[]);kind=model.get("kind")
    args=receipt["method_parameters"]
    if result.get("method_contract")!="analysis_method_result.v1" or result.get("data_identity")!=binding["data_identities"].get(args["name"]) or model.get("model_key")!=_model_key(args["name"],kind,args["target_col"]):reject("SHAP模型不是本会话原派发的当前数据版本。")
    if type(result.get("n_observations")) is not int or result["n_observations"]<1:reject("SHAP实际解释观测数无效。")
    if result.get("target")!=receipt["method_parameters"]["target_col"] or model.get("target_col")!=result.get("target") or kind not in {"classification","regression"} or not features or result.get("n_features")!=len(features):reject("SHAP目标、模型或特征不匹配。")
    if receipt["method_parameters"].get("model_kind","auto") not in {"auto",kind}:reject("SHAP原模型类型与显式选择不同。")
    def vector(rows):
        if not isinstance(rows,list) or len(rows)!=len(features) or {r.get("feature") for r in rows}!=set(features):reject("SHAP重要性遗漏原特征。")
        values={}
        for row in rows:
            value=row.get("mean_abs_shap");_number(value)
            if value<0:reject("SHAP绝对重要性不能为负。")
            values[row["feature"]]=value
        return values
    overall=result.get("shap_importance");per_class=result.get("per_class_importance",[])
    if kind=="regression":
        if result.get("aggregation")!="mean_abs_across_observations" or per_class:reject("回归SHAP不应冒充分类聚合。")
        vector(overall)
    elif result.get("aggregation")=="equal_weight_mean_across_classes":
        labels=[entry["label"] for entry in model.get("label_mapping",[])]
        if [row.get("label") for row in per_class]!=labels or not labels or result.get("unexplained_classes"):reject("分类SHAP遗漏原类别。")
        vectors=[vector(row["importance"]) for row in per_class];total=vector(overall)
        # Each public class mean is rounded to 6 decimals; averaging those
        # displayed values may differ from rounding the raw mean by <=1e-6.
        if any(abs(total[f]-sum(v[f] for v in vectors)/len(vectors))>1.000001e-6 for f in features):reject("SHAP总体不是明确的各类等权平均。")
    elif result.get("aggregation")=="single_model_output":
        if result.get("status")!="limited" or overall is not None or not result.get("unexplained_classes") or len(per_class)!=1:reject("单输出SHAP不能冒充完整类别平均。")
        labels=[entry["label"] for entry in model.get("label_mapping",[])]
        if len(labels)!=2 or per_class[0].get("label")!=labels[1] or result["unexplained_classes"]!=labels[:1]:reject("SHAP单输出类别与原二分类映射不同。")
        vector(per_class[0]["importance"])
    else:reject("SHAP聚合方式不支持。")


def _validate_ab_result(receipt,result):
    """Bind the actual design and check original group arithmetic before delivery."""
    def reject(message):raise ContractError("result_contract_mismatch",message)
    from data_agent.tools.result_reference import structured_result_digest
    if structured_result_digest(result)!=receipt.get('structured_result_sha256'):reject('A/B实际消费对象与原执行结果摘要不一致。')
    args=receipt["method_parameters"];requested=args.get("method","auto")
    if result.get("requested_method")!=requested or any(result.get(k)!=args[k] for k in ("group_col","metric_col")):
        reject("A/B指标、组或请求方法与派发参数不同。")
    design=result.get("design");method=result.get("method")
    allowed={"paired_ttest"} if design=="paired" and requested in {"auto","ttest"} else {"ttest","mannwhitneyu"} if design=="independent" and requested=="auto" else {requested} if design=="independent" else set()
    if method not in allowed:reject("A/B实际方法与设计不匹配；不能静默更换显式方法。")
    if args.get("unit_col") and result.get("analysis_unit")!=args["unit_col"]:reject("A/B分析单位不匹配。")
    if result.get('unit_aggregation') is not None and result['unit_aggregation']!=args.get("unit_aggregation","sum"):reject("A/B单位聚合口径不匹配。")
    if result.get("assumptions")!={"random_assignment":"unverified","independence":"unverified"}:reject("A/B设计不能自动证明随机分配或独立性。")
    groups=result.get("groups",{});test=result.get("test",{})
    if len(groups)!=2 or any(type(v.get("n")) is not int or v["n"]<0 for v in groups.values()):reject("A/B必须完整保留两组样本数。")
    order=result.get('group_order')
    if not isinstance(order,list) or len(order)!=2 or any(not isinstance(g,str) for g in order) or set(order)!=set(groups):
        reject('A/B必须绑定原计算的准确组序数组，不能借JSON对象键顺序。')
    for key in ("statistic","p_value"):
        if test.get(key) is not None:
            _number(test[key])
            if key=="p_value" and not 0<=test[key]<=1:reject("A/B p值越界。")
    if method=="chi2":
        table=result.get("contingency_table",{})
        if set(table)!=set(groups) or len(next(iter(table.values()),{}))<2:reject("A/B列联表缺组或类别。")
        for g,row in table.items():
            if any(type(v) is not int or v<0 for v in row.values()) or sum(row.values())!=groups[g]["n"]:reject("A/B列联计数与样本数不一致。")
        return
    exact=result.get("exact_statistics",{})
    if set(exact)!=set(groups):reject("A/B原精度组统计缺失。")
    for g,v in exact.items():
        if v["n"]!=groups[g]["n"]:reject("A/B样本数不一致。")
        if v["mean"] is not None:_number(v["mean"])
        if groups[g]["mean"]!=(round(v["mean"],4) if v["mean"] is not None else None):reject("A/B显示均值不等于原精度均值。")
        if v["sample_variance"] is not None:
            _number(v["sample_variance"])
            if v["sample_variance"]<0:reject("A/B样本方差无效。")
    a,b=[exact[g] for g in order];diff=b["mean"]-a["mean"] if a["mean"] is not None and b["mean"] is not None else None
    difference=result.get("difference",{})
    if difference.get("absolute")!=(round(diff,4) if diff is not None else None):reject("A/B差值不等于原两组均值相减。")
    limited=result.get("status")=="limited"
    if design=="paired":
        proof=result.get("paired_difference_statistics",{});n=result.get("paired_sample_size")
        if n!=a["n"] or n!=b["n"] or proof.get("n")!=n or not (proof.get("mean")==diff or diff is not None and proof.get("mean") is not None and math.isclose(proof["mean"],diff,rel_tol=1e-12,abs_tol=1e-12)):
            reject("A/B配对数或配对差均值不一致。")
        variance=proof.get("sample_variance")
        insufficient=n<2 or variance in (None,0)
    else:
        insufficient=min(a["n"],b["n"])<2 or method=="ttest" and a["sample_variance"]==b["sample_variance"]==0
    if insufficient!=limited:reject("A/B样本或方差不足状态不一致。")
    if limited:
        if any(test.get(k) is not None for k in ("statistic","p_value","significant")) or difference.get("confidence_interval_95") is not None:
            reject("A/B推断不足不能生成显著性或区间。")
    elif method in {"ttest","paired_ttest"}:
        from scipy.special import stdtr
        if design=="paired":
            if variance<0:reject("配对方差无效。")
            se=math.sqrt(variance/n);degrees=n-1
        else:
            va,vb=a["sample_variance"],b["sample_variance"];na,nb=a["n"],b["n"]
            if result.get("levene_test",{}).get("equal_variance"):
                degrees=na+nb-2;se=math.sqrt(((na-1)*va+(nb-1)*vb)/degrees*(1/na+1/nb))
            else:
                se=math.sqrt(va/na+vb/nb);degrees=(va/na+vb/nb)**2/((va/na)**2/(na-1)+(vb/nb)**2/(nb-1))
        statistic=diff/se;p_value=float(2*stdtr(degrees,-abs(statistic)))
        if test.get("statistic")!=round(statistic,4) or test.get("p_value")!=round(p_value,6) or test.get("significant")!=bool(p_value<.05):reject("A/B t推断与原组方差或配对差方差不一致。")
        if design=="paired":
            from scipy.special import stdtrit
            critical=float(stdtrit(degrees,.975))
            if difference.get("confidence_interval_95")!=[round(diff-critical*se,4),round(diff+critical*se,4)]:reject("A/B配对区间与原差值方差不一致。")


def _validate_did_result(receipt,result):
    """Verify four-cell arithmetic and preserve missing inference as a local gap."""
    def reject(reason): raise ContractError("result_contract_mismatch",reason)
    args=receipt["method_parameters"];outcome=args.get("target_col") or args.get("outcome_col")
    if result.get("method")!="DID" or args.get("method","did")!="did" or any(result.get(key)!=value for key,value in {"outcome_col":outcome,"treatment_col":args["treatment_col"],"time_col":args["time_col"]}.items()):
        reject("DID原方法或指标/组/期次列与派发参数不同。")
    keys={f"treatment={t}_period={p}" for t in (0,1) for p in (0,1)}
    tables=[result.get(key) for key in ("cell_counts","exact_cell_means","group_means","cell_variances")]
    if any(not isinstance(table,dict) or set(table)!=keys for table in tables):reject("DID缺少完整四格原测量。")
    counts,means,shown,variances=tables
    for key in keys:
        n=counts[key];value=means[key];variance=variances[key]
        if type(n) is not int or n<0:reject("DID单元样本量无效。")
        if value is not None:_number(value)
        if variance is not None:_number(variance)
        if (n==0)!=(value is None) or shown[key]!=(round(value,4) if value is not None else None) or (n<2)!=(variance is None) or variance is not None and variance<0:
            reject("DID单元原均值、样本方差与观测数不一致。")
    if result.get("total_observations")!=sum(counts.values()) or result.get("assumptions")!={"parallel_trends":"unverified","independent_groups":"unverified"}:
        reject("DID样本数或未验证假设边界不一致。")
    unknown=any(n==0 for n in counts.values())
    if unknown:
        if result.get("did_effect") is not None or result.get("reason_code")!="missing_did_cell":reject("缺DID单元不能生成效应或以零替代。")
        se=None
    else:
        control=means["treatment=0_period=1"]-means["treatment=0_period=0"]
        treated=means["treatment=1_period=1"]-means["treatment=1_period=0"]
        effect=treated-control
        if any(result.get(key)!=round(value,4) for key,value in {"did_effect":effect,"control_diff":control,"treatment_diff":treated}.items()):reject("DID效应不是原四格均值之差。")
        se=None if any(v is None for v in variances.values()) else math.sqrt(sum(variances[key]/counts[key] for key in keys))
    if result.get("standard_error")!=(round(se,4) if se is not None else None):reject("DID标准误与四格方差不一致。")
    if se is None or se==0:
        if any(result.get(key) is not None for key in ("ci_95","p_value","t_statistic","significant_at_005")) or result.get("status")!="limited" or not result.get("inference_limitation"):
            reject("DID推断不足时不能授予区间、p值或显著性。")
    else:
        z=effect/se;p=math.erfc(abs(z)/math.sqrt(2))
        if result.get("ci_95")!=[round(effect-1.96*se,4),round(effect+1.96*se,4)] or result.get("p_value")!=round(p,6) or result.get("t_statistic")!=round(z,4) or result.get("significant_at_005")!=bool(p<.05) or result.get("status")!="supported":
            reject("DID独立四格近似的区间或p值与原测量不一致。")


def _validate_distribution_result(context,receipt,result):
    actual=context.workspace._publication_distribution_audit(receipt["method_parameters"]["name"],receipt["method_parameters"].get("columns",""))
    def reject():raise ContractError("result_contract_mismatch","分布列、有限观测范围或正态性边界与原派发不一致。")
    if actual is None or set(result)-{"_suggested_next"}!=set(actual):reject()
    for column,audit in actual.items():
        row=result[column];n=audit["observation"]["count"];constant=audit["constant_sample"]
        if not isinstance(row,dict) or row.get("observation")!=audit["observation"] or row.get("constant_sample") is not constant or row.get("count")!=n or row.get("status")!=("partial" if audit["observation"]["excluded_nonfinite"] else "complete"):reject()
        if row.get("quantile_interpolation")!="linear" or row.get("quantiles")!=audit["quantiles"]:reject()
        if not isinstance(row.get("limitations"),list) or any(not isinstance(v,str) for v in row["limitations"]):reject()
        for key in ("mean","std","skewness","kurtosis"):
            if key not in row:reject()
            if row[key] is not None:_number(row[key])
        if n==0 and any(row[k] is not None for k in ("mean","std","skewness","kurtosis")):reject()
        if (n<2 or constant) and any(row[k] is not None for k in ("skewness","kurtosis")):reject()
        if row["std"] is not None and row["std"]<0:reject()
        normality=row.get("normality_test",{})
        if set(normality)!={"test","p_value","reject_normality","conclusion","reason"} or normality["test"]!="shapiro":reject()
        reason="insufficient_sample" if n<3 else "sample_limit" if n>=5000 else "constant_sample" if constant else ""
        if reason or normality["reason"]=="undefined_test":
            if normality["reason"]!=(reason or "undefined_test") or normality["p_value"] is not None or normality["reject_normality"] is not None or normality["conclusion"]!="unknown":reject()
        else:
            p=normality["p_value"];_number(p)
            if not 0<=p<=1 or normality["reason"] or normality["reject_normality"] is not (p<=.05) or normality["conclusion"]!=("rejected" if p<=.05 else "not_rejected"):reject()


def _validate_correlation_result(receipt,result):
    """Validate only this producer's declared matrix, not generic object shapes."""
    def reject(reason): raise ContractError("result_contract_mismatch",reason)
    args=receipt["method_parameters"];columns=result.get("columns_analyzed")
    if result.get("method")!=args.get("method","pearson") or result.get("method") not in {"pearson","spearman","kendall"}:
        reject("相关方法与派发参数不一致。")
    if not isinstance(columns,list) or not columns or any(not isinstance(c,str) or not c for c in columns) or len(set(columns))!=len(columns):
        reject("相关矩阵必须绑定不重复的实际数值列。")
    excluded=result.get("excluded_columns")
    if not isinstance(excluded,list) or any(not isinstance(c,str) for c in excluded) or len(set(excluded))!=len(excluded) or set(columns)&set(excluded):
        reject("相关矩阵的分析列与排除列不一致。")
    requested=list(dict.fromkeys(c.strip() for c in args.get("columns","").split(",") if c.strip()))
    if requested and (set(requested)!=set(columns)|set(excluded) or columns!=[c for c in requested if c not in excluded]):
        reject("相关矩阵列不属于原执行选择。")
    matrix=result.get("correlation_matrix");counts=result.get("pairwise_counts")
    for table in (matrix,counts):
        if not isinstance(table,dict) or set(table)!=set(columns) or any(not isinstance(row,dict) or set(row)!=set(columns) for row in table.values()):
            reject("相关矩阵或成对样本量不是完整的已分析列方阵。")
    for a in columns:
        for b in columns:
            value=matrix[a][b];n=counts[a][b]
            if value is not None and (type(value) not in {int,float} or not math.isfinite(value) or not -1<=value<=1):
                reject("相关系数必须在[-1,1]内或为未知。")
            if type(n) is not int or n<0 or type(counts[a][a]) is not int or type(counts[b][b]) is not int or n>min(counts[a][a],counts[b][b]):
                reject("成对样本量无效。")
            if matrix[b][a]!=value or counts[b][a]!=n or n<2 and value is not None:
                reject("相关矩阵对称性或最小样本量不一致。")


def _minimal_business_product(claim,receipt,result):
    """Unique closed adapter for declared producers; no type inference from values."""
    tool=receipt["tool_name"]; target=claim["target"]
    if tool not in _owned_delivery_contracts.MINIMAL_PRODUCT_CONTRACTS: return None
    path=claim["basis_refs"][0]["result_path"]
    parameters={}; metrics=[target["metric"]] if target.get("metric") else []
    quantity=target.get("statistic","value");kind=None
    if not target.get("deliverable",True): return {"kind":None}
    if claim.get("derivation",{}).get("operator")=="inclusive_calendar_days": quantity="calendar_days"
    if quantity in {"business_sum","accounting_net"}: quantity="value"
    if tool=='transform_data':
        parameters={'transform_operation':result['operation'],'transform_parameters':deepcopy(result['parameters'])}
        if len(path)==1 and path[0] in {'measurement_records','source_observation','resample_audit'}:
            kind='table';quantity='value';parameters['transform_output']=path[0]
        elif len(path)==3 and path[0]=='aggregate_measurements' and path[-1]=='value':
            kind='measurement';parameters['transform_output']='aggregate_measurement'
        elif path==['source_observation','rows'] or claim.get('derivation',{}).get('operator')=='inclusive_calendar_days':
            kind='measurement';parameters['transform_output']='source_observation'
            if path==['source_observation','rows']:quantity='rows'
        elif path==['rows']:
            kind='measurement';quantity='rows';parameters['transform_output']='derived_rows'
        elif path==['columns']:
            kind='table';quantity='value';parameters['transform_output']='columns'
        elif claim.get('derivation',{}).get('operator') in {'confirmed_business_sum','confirmed_sum_difference'}:
            kind='measurement';quantity='value';parameters['transform_output']='confirmed_measurement'
    elif tool=='run_python':
        item=next((o for o in receipt['method_parameters'].get('outputs',[]) if path==['result_data',o['key']]),None)
        if item:
            kind=item['kind'];metrics=[];quantity='value'
            parameters=dict(receipt['method_parameters'].get('business_parameters') or {},python_output=item['key'])
    elif tool=="what_if_simulation":
        if result["mode"]=="optimize":
            if path==["breakdown"]:
                kind="scenario";metrics=[result["metric"]]
                parameters={"simulation_mode":"optimize","goal_pct":result["goal_pct"],"allocation_constraints":result["constraints"]}
            elif path in (["baseline"],["target"],["gap"]):
                kind="measurement";metrics=[result["metric"]];quantity="value"
                parameters={"simulation_mode":"optimize","simulation_output":path[0]}
        elif result["mode"]=="predict":
            if len(path)==1 and path[0] in {"baseline","projected","impact"}:
                kind="scenario";metrics=[result["target_col"]]
                parameters={"simulation_mode":"predict","simulation_feature_changes":result["feature_changes"],"simulation_output":path[0],"model_kind":"regression","model_algorithm":result["model_type"]}
        elif len(path)==1 and path[0] in {"baseline","baseline_total","projected","impact","breakdown","target","gap","required_total_pct"}:
            kind="scenario";metrics=[result["metric"]];parameters=dict(result["scenario_parameters"],simulation_output=path[0])
    elif tool=="compare_periods":
        args=result["parameters"]
        parameters={"comparison_date_col":args["date_col"],"comparison_dimensions":args["dimensions"],"comparison_formulas":args["metric_formulas"],"period_a":args["period_a"],"period_b":args["period_b"]}
        if path in (["metrics"],["comparisons"],["observation"]):
            kind="table";metrics=list(args["metrics"]);parameters["comparison_output"]="observation" if path==["observation"] else "comparison"
        else:
            kind="measurement";parameters["comparison_output"]="measurement"
            if target.get("statistic")=="ratio_of_sums":quantity="ratio_of_sums"
            elif "exact_aggregates" in path:quantity="difference" if path[-1]=="diff" else "sum"
            else:quantity={"change_pct":"relative_change","day_count":"calendar_days","row_count":"rows","rows":"rows"}.get(path[-1],"value")
    elif tool=="synthesize_time_series":
        if len(path)==1 and path[0] in {"aligned_data","aligned_rows","coverage","observation","missing_aligned_dates"}:
            kind="series" if path[0]=="aligned_data" else "measurement" if path[0]=="aligned_rows" else "table"
            quantity="count" if kind=="measurement" else "value";metrics=list(dict.fromkeys(result["parameters"]["metric_map"].values()))
            parameters={"synthesis_date_col":result["parameters"]["date_col"],"synthesis_metrics":deepcopy(result["parameters"]["metric_map"]),"synthesis_output":path[0]}
    elif tool in {'interpret_dataset', 'suggest_column_types'}:
        if len(path) == 1 and path[0] in _owned_delivery_contracts.RESULT_FIELDS[tool]:
            kind = 'table'
            parameters = {('interpret_output' if tool == 'interpret_dataset' else 'type_advice_output'): path[0]}
    elif tool=="detect_data_quality":
        if len(path)==1 and path[0] in {"issues","column_diagnostics","observation","rows","total_issues"}:
            kind="measurement" if path[0] in {"rows","total_issues"} else "table"
            quantity="count" if kind=="measurement" else "value"
            parameters={"quality_output":path[0]}
    elif tool in {"quick_profile","assess_readiness"}:
        kind="table";metrics=list(result["column_diagnostics"]);parameters={"diagnostic_output":path[0]}
        if tool=="quick_profile":parameters["profile_compact"]=receipt["method_parameters"].get("compact",False)
        else:parameters["readiness_intent"]=receipt["method_parameters"].get("intent","")
    elif tool in METADATA_RECEIPT_BINDINGS:
        if len(path) == 1 and path[0] in _owned_delivery_contracts.RESULT_FIELDS[tool]:
            kind = 'table'
            parameters = (deepcopy(receipt['file_binding']['parameters']) if METADATA_RECEIPT_BINDINGS[tool] == 'file_binding'
                          else {'catalog_scope': 'current_visible',
                                'catalog_output': path[0]})
    elif tool=="describe_dataset":
        kind="measurement"
        # Date derivations retain their separate original operand proof.
        if claim.get('derivation', {}).get('operator') != 'inclusive_calendar_days':
            _owned_delivery_contracts.validate_producer_scope(_owned_delivery_contracts.MINIMAL_PRODUCT_CONTRACTS[tool], kind,
                {'datasets':[receipt['method_parameters']['name']], 'metrics':metrics,
                 'quantity':quantity, 'parameters':parameters})
    elif tool in {"classification","regression_analysis"}:
        key=path[0];parameters={"classification_method" if tool=="classification" else "regression_method":result["requested_method"],"cv_folds":receipt["method_parameters"].get("cv_folds",0),"model_algorithm":result["method"]}
        if len(path)==1 and key in {"metrics","feature_importance","class_metrics","confusion_matrix","coefficients_by_class","coefficients","cv"}:
            kind="fit";parameters["model_output"]=key;metrics=[result["target_col"]]
            if key in {"feature_importance","coefficients","coefficients_by_class"}:metrics+=result["feature_cols"]
        elif path in (["train_size"],["test_size"]):kind="measurement";quantity="count";parameters["model_output"]=key;metrics=[result["target_col"]]
    elif tool=="shap_analysis":
        parameters={"model_kind":result["model_identity"]["kind"],"shap_aggregation":result["aggregation"]}
        metrics=[result["target"]]
        if path in (["shap_importance"],["per_class_importance"]):kind="table";parameters["shap_output"]="overall" if path[0]=="shap_importance" else "per_class"
        elif path==["n_observations"]:kind="measurement";quantity="count";parameters["shap_output"]="observations"
    elif tool=="ab_test":
        outputs={("groups",):("groups","table"),("difference",):("difference","table"),("test",):("test","table"),
                 ("contingency_table",):("contingency","table"),("paired_sample_size",):("paired_sample_size","measurement"),
                 ("difference","absolute"):("difference","measurement"),("difference","confidence_interval_95"):("confidence_interval","table"),
                 ("test","p_value"):("p_value","measurement"),("test","statistic"):("statistic","measurement")}
        if tuple(path) in outputs:
            output,kind=outputs[tuple(path)];metrics=[result["metric_col"]]
            quantity="difference" if tuple(path)==("difference","absolute") else "count" if output=="paired_sample_size" else "value"
            parameters={"ab_method":result["requested_method"],"ab_design":result["design"],"ab_unit":result["analysis_unit"],"ab_output":output}
            if result.get("unit_aggregation"):parameters["unit_aggregation"]=result["unit_aggregation"]
    elif tool=="causal_analysis":
        outputs={"did_effect":("effect","measurement"),"ci_95":("confidence_interval","table"),"p_value":("p_value","measurement"),
                 "standard_error":("standard_error","measurement"),"group_means":("cell_means","table"),"cell_counts":("cell_counts","table"),"total_observations":("observations","measurement")}
        if len(path)==1 and path[0] in outputs:
            output,kind=outputs[path[0]]
            metrics=[result["outcome_col"]];quantity="count" if output=="observations" else "value"
            parameters={"causal_method":"did","causal_output":output}
    elif tool=="correlation_analysis":
        parameters={"correlation_method":result["method"]}
        if path==["correlation_matrix"]:
            kind="table";metrics=list(result["columns_analyzed"]);quantity="value"
        elif len(path)==3 and path[0]=="correlation_matrix" and claim["value"] is not None:
            kind="measurement";metrics=list(dict.fromkeys(path[1:]));quantity="value"
    elif tool=="analyze_time_series":
        args=result["parameters"];metrics=[args["value_col"]]
        parameters={"time_series_date_col":args["date_col"],"time_series_value_col":args["value_col"]}
        if len(path)==1 and path[0] in _owned_delivery_contracts.RESULT_FIELDS[tool]:
            kind="measurement" if path==["data_points"] else "table";quantity="count" if path==["data_points"] else "value";parameters["time_series_output"]=path[0]
    elif tool=="attribution_analysis":
        args=result["parameters"];metrics=[args["target"]]
        parameters={"factor_features":args["features"],"factor_unit_col":args["analysis_unit"],"factor_time_col":args["time_col"]}
        if len(path)==1 and path[0] in _owned_delivery_contracts.RESULT_FIELDS[tool]:
            kind="measurement" if path==["effective_n"] else "table";quantity="count" if path==["effective_n"] else "value";parameters["factor_output"]=path[0]
    elif tool=="contribute_decomposition":
        args=result["parameters"];metrics=[args["metric"]]
        parameters={"decomposition_dimension":args["dimension"],"decomposition_aggregation":args["agg_func"],"decomposition_date_col":args["date_col"],"period_a":args["period_a"],"period_b":args["period_b"]}
        if len(path)==1 and path[0] in {"decomposition","total_change","total_change_pct","period_a","period_b","comparability","daily_normalized","observation"}:
            kind="measurement" if path[0] in {"total_change","total_change_pct"} else "table"
            quantity="difference" if path[0]=="total_change" else "relative_change" if path[0]=="total_change_pct" else "value";parameters["decomposition_output"]=path[0]
    elif tool=="preview_data":
        if path in (["data"],["observation"]):
            kind="table";metrics=[];quantity="value"
            parameters={"preview_n":result["observation"]["requested_rows"],"preview_output":path[0]}
    elif tool=="top_n":
        args=result["parameters"];metrics=list(args["columns"])
        parameters={"topn_sort_by":args["sort_by"],"topn_ascending":args["ascending"],"topn_n":args["n"],"topn_columns":args["columns"]}
        if path in (["records"],["observation"],["n"]):
            kind="measurement" if path==["n"] else "table"
            quantity="count" if path==["n"] else "value";parameters["topn_output"]=path[0]
    elif tool=="segmentation_analysis":
        args=result["parameters"];metrics=list(args["features"])
        parameters={"segmentation_features":args["features"],"segmentation_n_clusters":args["n_clusters"]}
        if len(path)==1 and path[0] in {"clusters","observation","requested_n_clusters","n_clusters","total_samples"}:
            kind="table" if path[0] in {"clusters","observation"} else "measurement"
            quantity="value" if kind=="table" else "count";parameters["segmentation_output"]=path[0]
    elif tool=="cohort_analysis":
        args=result["parameters"]
        parameters={"cohort_user_col":args["user_col"],"cohort_time_col":args["time_col"],"cohort_event_col":args["event_col"]}
        if path in (["cohorts"],["observation"]):kind="table";parameters["cohort_output"]=path[0]
    elif tool=="funnel_analysis":
        args=result["parameters"]
        parameters={"funnel_mode":result["mode"],"funnel_steps":args["steps"],"funnel_dimension":args["dimension"],"funnel_window_hours":args["window_hours"],"funnel_user_col":args["user_col"],"funnel_event_col":args["event_col"],"funnel_time_col":args["time_col"],"funnel_step_col":args["step_col"],"funnel_count_col":args["count_col"],"funnel_rate_cols":args["rate_cols"]}
        if len(path)==1 and path[0] in {"steps","dimension_funnels","biggest_drop","overall_conversion"}:
            kind="measurement" if path[0]=="overall_conversion" else "table";parameters["funnel_output"]=path[0]
    elif tool=="distribution_analysis":
        metrics=[path[0]]
        kind="table" if len(path)==1 else "measurement"
    elif tool=="forecast":
        metrics=[result["parameters"]["target_col"]]
        kind="forecast" if path==["forecast"] else "table" if path in (["backtest"],["interval"],["observation"],["date_range"]) else None
        parameters={"forecast_periods":result["periods"],"forecast_date_col":result["date_col"],"forecast_method":result["parameters"]["requested_method"]}
        if kind:parameters["forecast_output"]=path[0]
    elif tool=="curve_fitting":
        args=receipt["method_parameters"]
        from data_agent.tools.curve_fitting import curve_business_parameters
        parameters=curve_business_parameters(args)
        for argument,business,default in (("value_scale","curve_value_scale","unknown"),("compare_weights","curve_compare_weights",False)):
            if result.get("parameters",{}).get(argument,default)!=args.get(argument,default):
                raise ContractError("result_contract_mismatch", "曲线声明呈现或敏感性参数与原执行不一致。")
        for argument, business in (("weight_col", "curve_weight_col"), ("mature_through_col", "curve_mature_through_col")):
            if result.get("parameters",{}).get(argument, "") != args.get(argument, ""):
                raise ContractError("result_contract_mismatch", "曲线人数权重或成熟范围与原执行参数不一致。")
        if result.get("parameters",{}).get("zero_values") != parameters["zero_values"]:
            raise ContractError("result_contract_mismatch","曲线零值口径与原执行参数不一致。")
        metrics=[args["y_col"]] if args.get("y_col") else [c.strip() for c in args.get("series_columns","").split(",") if c.strip()]
        kind={"points":"series","fits":"fit","scenarios":"scenario"}.get(path[0]) if len(path)==1 else None
        if path==["sensitivity"]:
            kind="table";parameters["curve_output"]="sensitivity"
        if path==["sensitivity","max_absolute_difference"]:
            kind="measurement";quantity="difference";parameters["curve_output"]="max_absolute_difference"
        if kind and path!=["sensitivity","max_absolute_difference"]: quantity="value"
        if path==["effective_n"]: kind="measurement";quantity="count"
        if len(path)==3 and path[0]=="points" and path[2] in {"x","y","n_observed","n_excluded_zeros"}:
            kind="measurement";quantity="count" if path[2].startswith("n_") else "value"
            if target.get("metric"): metrics=[target["metric"]]
        if len(path)==3 and path[0]=="fits" and path[2] in {"r_squared","sse","mean_residual","max_abs_residual"}: kind="measurement"
        if len(path)==4 and path[0]=="fits" and path[2]=="parameters" and path[3] in {"a","b"}: kind="measurement"
    return {"kind":kind,"metrics":metrics,"quantity":quantity,"parameters":parameters} if kind else {"kind":None}


def _confirmed_curve_scale(context, receipt, result):
    """Keep a real card choice distinct from a proposed source declaration."""
    from data_agent.agent.confirmation.declared_measurements import receipt_declaration, confirmed_source_scale
    from data_agent.agent.request_requirements import resolve_confirmation

    args = receipt['method_parameters']
    choices, confirmed, has_card = [], [], False
    for mapping, candidate, records in _measurement_candidates(context, lambda mapping: (
            mapping.get('dataset') == args.get('name') and mapping.get('column') == args.get('y_col')
            and mapping.get('x_column', '') == args.get('x_col', ''))):
        has_card = True
        if mapping.get('x_column') and any(not mapping['x_start']<=point['x']<=mapping['x_end']
                for point in result.get('points',())):
            continue  # A narrower real mapping cannot confer a whole-series unit.
        try:
            choice=resolve_confirmation(candidate, records=records)
            proof=confirmed_source_scale(context,receipt,mapping,choice)
            choices.append(choice)
            confirmed.append(proof)
        except (ValueError, KeyError, TypeError):
            continue
    scales = {choice['response'] for choice in choices}
    declaration = receipt_declaration(context, receipt)
    # A real raw/unconfirmed choice or a skipped/pending card never acquires
    # a percentage presentation through a later declaration proposal.
    if len(scales) > 1:
        raise ContractError('unit_scope_conflict', '同一源列存在冲突的有效原卡选择。')
    chosen = next(iter(scales), None)
    if declaration and chosen in {'fraction', 'percentage_points'} and declaration['scale'] != chosen:
        raise ContractError('unit_scope_conflict', '源尺度声明提议与现有有效计量选择冲突。')
    unit = {'fraction': 'proportion', 'percentage_points': 'percent'}.get(chosen)
    if not (has_card or declaration):
        return None
    return {'unit': unit, 'receipt_id': receipt['id'], 'data_identities': deepcopy(receipt['data_identities']),
        'mapping': {k: args.get(k, '') for k in ('name', 'x_col', 'y_col', 'series_columns')},
        'confirmations': choices, 'confirmed_source_scales':confirmed, 'declaration': declaration,
        'declaration_display_allowed': not has_card,
        'origin': 'confirmation_response' if chosen else 'explicit_source_declaration' if declaration else None}


def _measurement_candidates(context, matches):
    """Resolve current candidate bindings against one read of the original records."""
    from data_agent.agent.confirmation.models import ConfirmationRequest
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.config import get_config
    from data_agent.session.history import load_canonical_history

    session_id = context.session_id
    records = ConfirmationStore(get_config().sessions_resolved, session_id).read_only()
    if records.integrity_status != 'ok':
        return
    history = None
    for record in records.records.values():
        mapping = record.resolution_params.get('measurement_mapping', {})
        if not mapping or 'source_declaration' in mapping or not matches(mapping):
            continue
        try:
            if history is None:
                history = load_canonical_history(session_id)
            candidate = context.workspace._publication_measurement_candidate(
                session_id=session_id, turn_id=record.turn_id, canonical_history=history, **mapping)
            if candidate is not None:
                yield mapping, ConfirmationRequest.from_candidate(candidate), records
        except (ValueError, OSError, KeyError, TypeError, OverflowError):
            continue


def resolve_hypothesis_claims(*,session_id,evidence_records,hypothesis_set_id=None,hypothesis_set=None,measurements=None):
    from data_agent.agent.context import get_current_context
    ctx=get_current_context()
    if ctx is None or ctx.session_id!=session_id or ctx.analysis_state is None:
        raise ContractError("hypothesis_session", "假设没有当前执行上下文。")
    state=ctx.analysis_state
    identity = hypothesis_set_id if hypothesis_set is None else hypothesis_set.get('id')
    registered=[r for r in state.hypothesis_sets if isinstance(r,dict) and r.get("id")==identity]
    if len(registered)!=1 or not registered[0].get("sha256"):
        raise ContractError("hypothesis_registration", "假设不是当前已注册的有摘要产物。")
    from pathlib import Path
    from data_agent.config import get_config
    own=(get_config().sessions_resolved/session_id).resolve()
    path=Path(registered[0]["artifact_path"]).resolve()
    if not path.is_relative_to(own):
        raise ContractError("hypothesis_artifact_scope", "假设产物不属于当前会话。")
    reference=path.relative_to(own).as_posix()
    source_artifact, raw = resolve_artifact(session_id=session_id,artifact_id=identity,path=reference,
        kind="hypothesis_set",description="当前假设集",expected_sha256=registered[0]["sha256"],with_bytes=True)
    from data_agent.agent.publication.contracts import strict_loads
    original = strict_loads(raw.decode('utf-8'), max_bytes=MAX_RESULT_BYTES)
    if (not isinstance(original, dict) or original.get('id') != identity
            or hypothesis_set is not None and encode(original) != encode(hypothesis_set)):
        raise ContractError("hypothesis_artifact", "假设候选与宿主已注册原产物不一致。")
    hypothesis_set = original
    business_id=hypothesis_set.get('business_requirement_id')
    if hypothesis_set_id is not None and (not business_id or any(
            registered[0].get(key) != hypothesis_set.get(key)
            for key in ('business_requirement_id', 'dataset', 'source_data_identity'))):
        raise ContractError('hypothesis_registration', '已登记候选的当前业务和来源身份不符。')
    business_source_current=False
    if business_id:
        owner=next((r for r in state.answer_requirements if r['id']==business_id and r.get('lifecycle_status')=='active'),None)
        business_source_current=bool(owner and owner.get('source_data_identities',{}).get(hypothesis_set['dataset'])==hypothesis_set.get('source_data_identity')
            and ctx.workspace._receipt_identity_matches(hypothesis_set['dataset'],hypothesis_set.get('source_data_identity',{})))
    hypotheses=hypothesis_set.get("hypotheses",[])
    if len({h.get("id") for h in hypotheses})!=len(hypotheses):
        raise ContractError("hypothesis_identity", "假设身份重复。")
    if not business_source_current:
        return [],[{'hypothesis_id':h['id'],'business_requirement_id':business_id,'dataset':hypothesis_set['dataset'],
            'status':'evidence_insufficient',
            'reason':'原候选的当前业务或来源已变化／无法核定：'+h['claim']+'；原候选与原答保留作历史，不作为当前关系。',
            'public_context':{'kind':'hypothesis_pending','hypothesis_id':h['id'],'dataset':hypothesis_set['dataset'],
                'claim':'','source_current':False}} for h in hypotheses]
    valid=[]
    for record in evidence_records:
        try:
            owned={r['id'] for r in state.answer_requirements if r.get('business_requirement_id')==business_id}
            receipts=[r for r in state.tool_receipts if r.get('id') in record.get('tool_receipt_ids',[])]
            if not receipts or any(not owned.intersection(r.get('requirement_ids',[])) for r in receipts):continue
            for rid in record.get("tool_receipt_ids",[]): load_receipt_result(session_id=session_id,receipt_id=rid)
            valid.append(record)
        except (ValueError,OSError,KeyError,TypeError): pass
    # Candidate semantics remain open. Actual current measurements are offered
    # to the original single review, never converted to hypothesis_status facts.
    owned = {r['id'] for r in state.answer_requirements if r.get('lifecycle_status') == 'active'
             and r.get('business_requirement_id') == business_id}
    measured = []
    for receipt in state.tool_receipts:
        # This is the host-assembled current measurement catalogue, not an
        # explicit model/user evidence list. Exploration cannot be promoted
        # into formal candidate evidence when collect_products excludes it.
        if receipt.get('exploration_only'):
            continue
        if not owned.intersection(receipt.get('requirement_ids', [])):
            continue
        try:
            current = (measurements.get(receipt['id'], ()) if measurements is not None
                       else resolve_native_products(session_id=session_id, receipt_id=receipt['id'])[0])
            for claim in current:
                source = claim.get('target', {}).get('source_scope', {})
                if (hypothesis_set['dataset'] in receipt.get('data_identities', {})
                        or source.get('schema')=='native_filter_scope.v1'
                        and source.get('source_dataset')==hypothesis_set['dataset']
                        and source.get('source_data_identity')==hypothesis_set.get('source_data_identity')):
                    # Already verified parent-window ancestry, not a raw-read
                    # permission or an unbounded parent measurement.
                    measured.append(claim)
        except (ValueError, OSError, KeyError, TypeError):
            continue
    refs = list(dict.fromkeys(c['id'] for c in measured))
    from data_agent.agent.hypotheses import candidate_evidence_snapshot
    evidence_snapshot = candidate_evidence_snapshot(state, hypothesis_set)
    gaps = []
    for item in hypotheses:
        part = {'part_id': 'hypothesis:' + item['id'], 'kind': 'hypothesis',
            'hypothesis_id': item['id'], 'hypothesis_set_id': hypothesis_set['id'],
            'business_requirement_id': business_id, 'dataset': hypothesis_set['dataset'],
            'source_data_identity': deepcopy(hypothesis_set.get('source_data_identity', {})),
            'source_artifact': source_artifact, 'text': item['claim'],
            'claim_type': item.get('claim_type', 'descriptive'), 'claim_refs': refs,
            'decision_rule': deepcopy(item.get('decision_rule', {})), 'evidence_snapshot': evidence_snapshot,
            'evidence_records': deepcopy(valid), 'limitations': list(item.get('limitations', []))}
        gaps.append({'hypothesis_id': item['id'], 'business_requirement_id': business_id,
            'dataset': hypothesis_set['dataset'],
            'status': 'evidence_insufficient', 'reason': '候选关系等待原一次语义审核。',
            'semantic_part': part,
            'public_context': {'kind': 'hypothesis_pending', 'hypothesis_id': item['id'],
                'dataset': hypothesis_set['dataset'],
                # The immutable candidate and semantic part retain the original
                # statement; unavailable source cannot grant it as public scope.
                'claim': item['claim'], 'source_current': True}})
    return [], gaps


def _preserved_column_proof(session_id, receipt, binding, dataset, columns):
    """One derive-field edge preserves original accounting inputs.

    Other transformations need their own algebra; names and expression strings
    alone cannot authorize a formula on an arbitrary derived dataset.
    """
    from data_agent.agent.context import get_current_context
    current=receipt["method_parameters"]["name"]
    if current == dataset:
        return []
    ctx=get_current_context()
    candidates=[r for r in ctx.analysis_state.tool_receipts if r.get("tool_name")=="derive_field"
                and r.get("method_parameters",{}).get("name")==dataset]
    proofs=[]
    if len(candidates)>32: raise ContractError("lineage_limit","派生列证明超过读取预算。")
    for old in candidates:
        # Other child versions remain auditable history, not candidates for
        # this exact current aggregate. Do not load stale siblings first.
        if old.get("data_identities",{}).get(current) != binding["data_identities"].get(current):
            continue
        _, parent, result, origin=load_receipt_result(session_id=session_id,receipt_id=old["id"])
        if result.get("dataset") != current: continue
        identities=origin["data_identities"]
        source=identities.get(dataset,{});child=identities.get(current,{})
        if (result.get("operation")!="derive_field" or result.get("source_dataset")!=dataset
                or result.get("field_name")!=parent["method_parameters"].get("field_name")
                or result.get("expression")!=parent["method_parameters"].get("expression")
                or result.get("rows")!=result.get("source_rows")
                or child!=binding["data_identities"].get(current)
                or child.get("parent_version_ids")!=[source.get("version_id")]
                or child.get("source_fingerprint")!=source.get("fingerprint")
                or not set(columns).issubset(result.get("preserved_columns",[]))):
            raise ContractError("lineage_preservation","派生列没有保全当前公式的原列、行范围和精确父版本。")
        proofs.append(_claim(parent,dict(origin,session_id=session_id),["preserved_columns"],result["preserved_columns"],"原列保全证据")["basis_refs"][0])
    if len(proofs)!=1: raise ContractError("lineage_origin","没有唯一当前原列保全回执。")
    return proofs


def _confirmed_aggregate_inputs(context, receipt, result, binding):
    """Read the exact applicable choices, grouped operands and original lineage."""
    import json
    from data_agent.tools.data_transform import _transform_parameters
    from data_agent.agent.request_requirements import resolve_confirmation

    args = receipt['method_parameters']
    if (args.get('operation') != 'group_aggregate' or not isinstance(result, dict)
            or result.get('operation') != 'group_aggregate' or result.get('source_dataset') != args.get('name')
            or not isinstance(result.get('measurement_records'), list) or not result['measurement_records']):
        return ()
    session_id = context.session_id
    ops = _transform_parameters(args).get('agg', {})
    choices = []
    for mapping, candidate, records in _measurement_candidates(
            context, lambda mapping: mapping.get('dataset') and not mapping.get('x_column')):
        try:
            choice = resolve_confirmation(candidate, records=records)
            formula = None
            lineage = []
            if mapping.get('cost_scopes'):
                if choice['response'] == 'unconfirmed':
                    continue
                formula = json.loads(choice['response'])
                columns = [formula['effect_column'], *formula['cost_columns']]
                lineage = _preserved_column_proof(session_id, receipt, binding, mapping['dataset'], columns)
            else:
                if mapping['dataset'] != args.get('name') or choice['response'] != 'raw':
                    continue
                columns = [mapping['column']]
            if any('sum' not in (ops[col] if isinstance(ops[col], list) else [ops[col]]) for col in columns):
                continue
            keys = [col + '_sum' if isinstance(ops[col], list) else col for col in columns]
            choices.append((mapping, choice, formula, columns, keys, lineage))
        except (ValueError, OSError, KeyError, TypeError, OverflowError):
            continue
    return tuple(choices)


def _confirmed_aggregate_claims(receipt, binding, result, inputs):
    """Project names and formulas over the exact original grouped sums."""
    from decimal import Decimal
    from data_agent.tools.data_transform import _transform_parameters

    facts = []
    for mapping, choice, formula, columns, keys, lineage in inputs:
        try:
            rows = result['measurement_records']
            if formula is None:
                column, = columns
                key, = keys
                groups = _transform_parameters(receipt['method_parameters']).get('group_by', [])
                if isinstance(groups, str):
                    groups = [groups]
                values, proofs = [], []
                for i, row in enumerate(rows):
                    _number(row[key])
                    values.append({**{group:row[group] for group in groups}, column:row[key]})
                    proofs.extend(_claim(receipt,binding,["measurement_records",i,key],row[key],"原聚合值")["basis_refs"])
                claim=_claim(receipt,binding,["measurement_records",0,key],values,mapping["exact_span"],
                    limitations=["用户仅确认该业务名称对应原列；单位未知；原分组SUM不授予因果或增量解释"],
                    derivation={"operator":"confirmed_business_sum","confirmation_id":choice["confirmation_id"],"response_id":choice["response_id"],"column":column,"operand_paths":[p["result_path"] for p in proofs]})
                claim["basis_refs"]=proofs
                claim["id"]="c_"+digest(encode([receipt["id"],mapping["source_message_ref"],choice]))[7:31]
                claim["target"].update(metric=mapping["exact_span"],statistic="business_sum",source_message_ref=mapping["source_message_ref"])
                facts.append(claim)
                continue
            totals={col:Decimal(0) for col in columns};proofs=[];paths=[]
            for i,row in enumerate(rows):
                for col,key in zip(columns,keys):
                    value=row[key];_number(value)
                    path=["measurement_records",i,key];paths.append(path)
                    totals[col]+=Decimal(str(value))
                    proofs.extend(_claim(receipt,binding,path,value,"原聚合值")["basis_refs"])
            value=totals[columns[0]]-sum((totals[col] for col in columns[1:]),Decimal(0))
            claim=_claim(receipt,binding,paths[0],format(value,"f"),mapping["exact_span"],limitations=["仅按用户所选原列合计算账面差额；单位未知；不授予增量、促销因果或外推强度"],derivation={"operator":"confirmed_sum_difference","confirmation_id":choice["confirmation_id"],"response_id":choice["response_id"],"formula":formula,"operand_paths":paths})
            claim["basis_refs"]=proofs+lineage
            claim["id"]="c_"+digest(encode([receipt["id"],paths,mapping["source_message_ref"],choice]))[7:31]
            claim["target"].update(metric=mapping["exact_span"],statistic="accounting_net",source_message_ref=mapping["source_message_ref"])
            facts.append(claim)
        except (ValueError, OSError, KeyError, TypeError, OverflowError):
            continue
    return facts
