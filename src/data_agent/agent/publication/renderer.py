"""Render accepted nodes in place and locate them in the single public body."""
from decimal import Decimal
from html import escape
import json
from urllib.parse import quote

from .contracts import ContractError, digest, encode

STATUS_LABELS = {"partial":"部分完成", "not_computed":"未计算", "evidence_insufficient":"证据不足",
                 "needs_confirmation":"需要业务口径确认", "failed":"未完成"}


def verified_limit_text(item):
    """One typed, host-verified limitation in products and final answers."""
    if item['kind'] == 'dataset_absence':
        return '所查询数据集 '+_cell(item['dataset'])+' 当前不存在；未产生计算结果'
    if item['kind'] == 'dataset_presence':
        return '所查询数据集 '+_cell(item['dataset'])+' 当前存在；存在性不代表已取得本次分析结果'
    if item["kind"] == "source_unit":
        label={"unit_mixed":"混合源单位，未执行换汇，金额不可相加比较","unit_missing":"有效度量观测存在缺失或非文本源单位","unit_unverified":"原源单位范围尚未核定"}[item["code"]]
        return _cell(item["dataset"])+" / "+_cell(item["metric"])+"："+label+("（"+", ".join(_cell(u) for u in item["units"])+"）" if item["units"] else "")
    return (("候选解释："+_cell(item["claim"]) if item["claim"] else "假设 "+_cell(item["hypothesis_id"]))+"；未决；缺少可核当前原测量关系。"+
            ("原字段角色原件、版本或原权限尚未核定；无法列出具体区分检验。" if not item["roles_current"] else ""))


def _public_gap_details(requirement, status, missing_purposes, coverage_gaps):
    """Project typed missing work, never turn a reject reason into public prose."""
    kinds={"measurement":"测量结果","comparison":"对照结果","table":"结果表","chart":"图表",
           "forecast":"实际预测序列","hypothesis":"假设检验","artifact":"产物","operation":"操作"}
    quantities={"sum":"合计","mean":"均值","rows":"记录数","calendar_days":"含首尾天数",
                "difference":"差值","relative_change":"相对变化","value":"值"}
    details=[]
    context=requirement.get("gap_context",{})
    if context.get("code") == "historical_reference_unresolved":
        details.append("历史业务义务尚无本轮已核交付")
    elif context:
        labels={"source_version_changed":"来源版本已变化：","dataset_missing":"当前会话缺少数据集：","source_replacement_pending":"新版来源尚未成功加载核验：","execution_failed":"本次执行未完成，诊断保留在审核记录：","source_trust_unavailable":"存在来源尚不能核验的产物："}
        details.append(labels[context["code"]]+", ".join(_cell(n) for n in context["datasets"]))
        if context.get('next_step') == 'upload_dataset':
            details.append('下一步：请上传 ' + _cell(context['datasets'][0]))
    details.extend(verified_limit_text(item) for item in requirement.get("verified_limits",[]))
    for claim in requirement.get('undelivered_claims', ()):
        target = claim.get('target', {})
        scope = target.get('business_product', {})
        quantity = quantities.get(scope.get('quantity'))
        label = ' / '.join([*scope.get('metrics', []), quantity]) if quantity else claim['label']
        details.append('尚未展示的已核结果：' + _cell(label))
    details.extend("尚未交付的原问片段「"+_cell(span)+"」"
                   for span in dict.fromkeys(requirement.get('reviewed_missing_spans', [])) if len(span) <= 512)
    for d in requirement.get("pending_deliveries",[]):
        scope=" / ".join([*d["datasets"],*d["metrics"],*d["hypothesis_ids"], *([quantities.get(d["quantity"],d["quantity"])] if d["quantity"] else [])])
        if d.get('measurement_unverified'):
            scope += ' / 测量描述待核'
        if d.get('day'):
            scope += ' / 仅 ' + d['day']
        elif d.get('restriction_unverified'):
            scope += ' / 原问限定范围待核'
            if restriction := d.get('restriction_text'):
                scope += '「' + restriction[:512] + '」'
        details.append(kinds.get(d["kind"],"必要交付")+("（"+_cell(scope)+"）" if scope else "")+"："+STATUS_LABELS[d["status"]])
    purposes={"knowledge":"知识说明未核","interpretation":"方法与结果解释未核",
              "limitation":"限制说明未核","conditional_action":"条件性建议未核"}
    details.extend(purposes[p] for p in sorted(missing_purposes))
    if coverage_gaps and not missing_purposes:details.append("原请求必要交付尚未核定")
    if not details:details.append("该需求的必要交付尚未核定")
    return details


def _cell(value):
    """Escape a canonical value for Markdown without changing its precision."""
    text = "未知" if value is None else value if isinstance(value, str) else encode(value)
    text = escape(text, quote=True).replace("\\", "\\\\")
    for char in "|`*_[]":
        text = text.replace(char, "\\" + char)
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "&#10;")


def _table(columns, rows):
    lines = ["| " + " | ".join(_cell(c) for c in columns) + " |",
             "| " + " | ".join("---" for _ in columns) + " |"]
    lines.extend("| " + " | ".join(_cell(v) for v in row) + " |" for row in rows)
    return "\n".join(lines)


def _context_value(claim, context, path):
    # Context may supply only a scalar from the very same verified receipt,
    # version and structured result. Never borrow a nearby dataset or run.
    bindings = [{k: v for k, v in b.items() if k != "result_path"}
                for b in claim["basis_refs"]]
    values = []
    for other in context:
        for basis in other.get("basis_refs", []):
            if (basis.get("result_path") == path and
                    {k: v for k, v in basis.items() if k != "result_path"} in bindings):
                values.append(other["value"])
    return values[0] if values and all(v == values[0] for v in values) else None


def _period_heading(claim, context, *, dates_only=False):
    # time_scope is host-generated structured JSON, not answer prose.
    try:
        scope = json.loads(claim["scope"]["time_scope"])
    except (ValueError, TypeError):
        scope = {}
    if dates_only and (not isinstance(scope, dict) or set(scope) != {"period_a", "period_b"}
            or any(not isinstance(v, list) or len(v) != 2
                   or any(item is not None and not isinstance(item, str) for item in v)
                   for v in scope.values())):
        return None
    parts = []
    for key, label in (("period_a", "前期"), ("period_b", "后期")):
        dates = scope.get(key) if isinstance(scope, dict) else None
        period = "—".join(_cell(v) for v in dates) if isinstance(dates, list) and len(dates) == 2 else "日期未知"
        if dates_only:
            parts.append(label + "：" + period)
            continue
        days = _context_value(claim, context, [key, "day_count"])
        rows = _context_value(claim, context, [key, "rows"])
        parts.append(label + "：" + period + "（" + _cell(days) + "天；" + _cell(rows) + "条）")
    return "；".join(parts)


def _business_table(claim, context, *, shared_comparison_scope=False):
    target = claim.get("target", {})
    product = target.get("business_product", {})
    if product.get("kind") != "table":
        return None
    params = product["parameters"]
    value = claim["value"]
    if target["tool"] == "top_n":
        output = params.get("topn_output")
        if output == "records" and isinstance(value, list):
            columns = list(params["topn_columns"])
            for row in value:
                columns.extend(k for k in row if k not in columns)
            heading = "按 " + _cell(params["topn_sort_by"]) + (" 升序" if params["topn_ascending"] else " 降序") + "；请求前 " + _cell(params["topn_n"]) + " 条记录"
            shown = heading + "\n\n" + _table(columns, [[row.get(k) for k in columns] for row in value])
            if not value:
                shown += "\n\n当前排行范围无返回记录。"
            return shown
        if output == "observation" and isinstance(value, dict):
            return _table(["源表记录数", "实际返回记录数"], [[value.get("source_rows"), value.get("returned_rows")]])
    if target["tool"] == "distribution_analysis" and isinstance(value, dict):
        # The native distribution table is a verified per-column result.
        # Keep its existing numbers, unknowns and inference boundaries intact.
        observation = value["observation"]
        quantiles = value["quantiles"]
        normality = value["normality_test"]
        conclusion = {"not_rejected": "未拒绝正态性", "rejected": "拒绝正态性"}.get(normality["conclusion"], "未知")
        parts = [_cell(claim["label"]),
                 _table(["有效观测数", "均值", "总体标准差", "偏度", "峰度"],
                        [[value[k] for k in ("count", "mean", "std", "skewness", "kurtosis")]]),
                 _table(["最小值", "25%分位数", "中位数", "75%分位数", "最大值"],
                        [[quantiles[k] for k in ("min", "25%", "50%", "75%", "max")]]),
                 "分位数：线性插值。",
                 _table(["原始记录数", "有效观测数", "缺失数", "非有限值排除数"],
                        [[observation[k] for k in ("source_rows", "count", "missing_count", "excluded_nonfinite")]]),
                 _table(["正态检验", "p值", "判断", "不可计算原因"],
                        [["Shapiro–Wilk", normality["p_value"], conclusion, normality["reason"] or "—"]])]
        return "\n\n".join(parts)
    if target["tool"] != "compare_periods":
        return None
    output = params.get("comparison_output")
    heading = _period_heading(claim, context)
    if output == "observation" and isinstance(value, dict):
        labels = {"source_rows":"原始记录数", "valid_date_rows":"有效日期记录数",
                  "date_excluded_rows":"日期排除记录数", "missing_date":"日期缺失记录数",
                  "invalid_date":"坏日期记录数", "outside_windows_rows":"两期之外记录数",
                  "period_a_rows":"前期记录数", "period_b_rows":"后期记录数"}
        return heading + "\n\n" + _table(["日期范围审计", "记录数"], [[labels.get(k, k), v] for k, v in value.items()])
    if output != "comparison":
        return None
    from .source_units import comparison_leaf_unit
    dimensions = params["comparison_dimensions"]
    grouped = isinstance(value, list)
    entries = value if grouped else [{"dimension_values":{}, **value}]
    parts = (["记录数：前期" + _cell(_context_value(claim, context, ['period_a','rows']))
              + "条；后期" + _cell(_context_value(claim, context, ['period_b','rows'])) + "条"]
             if shared_comparison_scope else
             [heading, "变化率分母为前期值的绝对值；零分母或不可计算的量显示未知。"])
    for metric in product["metrics"]:
        items = [(row.get("dimension_values", {}), row[metric]) for row in entries if metric in row]
        if not items:
            continue
        a, b = ("a", "b") if grouped else ("period_a", "period_b")
        is_sum = all(item["aggregation"]["operator"] == "sum" for _, item in items)
        columns = list(dimensions) + (["前期合计", "后期合计"] if is_sum else ["前期值", "后期值"]) + ["差值", "变化率", "前期有效数", "后期有效数"]
        daily = any("daily_avg_a" in item for _, item in items)
        if daily:
            columns += ["前期日均", "后期日均", "日均差值", "日均变化率"]
        fold_daily = daily and all(_context_value(claim, context, [key,'day_count']) == 1
                                    for key in ('period_a','period_b'))
        if fold_daily: columns = columns[:-4]
        rows, audit_rows, operand_rows, notes, daily_rows = [], [], [], [], []
        for groups, item in items:
            group = [groups.get(d) for d in dimensions]
            exact = item["exact_aggregates"]
            def percentage(field):
                value = item.get(field)
                return ("未知" if value is None else
                        str(value) + ("%" if comparison_leaf_unit(claim, [metric, field]) == "percent" else ""))
            observation = item["observation"]
            row = group + [exact.get(a), exact.get(b), exact.get("diff"), percentage("change_pct"), observation[a].get("effective_rows"), observation[b].get("effective_rows")]
            if daily:
                daily_values = [item.get("daily_avg_a"), item.get("daily_avg_b"), item.get("daily_avg_diff"), percentage("daily_avg_change_pct")]
                if fold_daily: daily_rows.append(group + daily_values)
                else: row += daily_values
            rows.append(row)
            for key, label in ((a, "前期"), (b, "后期")):
                audit = observation[key]
                audits = [("指标", audit)] if "operands" not in audit else [("共同有效范围", audit)] + [(name, sub) for name, sub in audit["operands"].items()]
                for name, sub in audits:
                    audit_rows.append(group + [label, name] + [sub.get(k) for k in ("source_rows", "effective_rows", "excluded_rows", "missing_value", "nonfinite_value")])
                sums = item["aggregation"].get("operand_sums", {}).get(key)
                if sums is not None:
                    operand_rows.append(group + [label, sums.get("numerator"), sums.get("denominator")])
            notes.extend(item.get("completion_gaps", []))
            if item.get("percentage_limitation"):
                notes.append(item["percentage_limitation"])
        parts += [_cell(metric) + ("（求和）" if is_sum else "（窗口比率）"), _table(columns, rows)]
        detail = [_table(list(dimensions) + ["时段", "观测范围", "原始数", "有效数", "排除数", "缺失数", "非有限数"], audit_rows)]
        if daily_rows:
            detail.append(_table(list(dimensions) + ["前期日均", "后期日均", "日均差值", "日均变化率"], daily_rows))
        parts.append('<details><summary>观测与日均详情</summary>\n\n' + '\n\n'.join(detail) + '\n\n</details>')
        if operand_rows:
            formula = params["comparison_formulas"][metric]
            parts += ["窗口比率：" + _cell(formula["numerator"]) + " 合计 ÷ " + _cell(formula["denominator"]) + " 合计；不累计逐行比率。",
                      _table(list(dimensions) + ["时段", "分子合计", "分母合计"], operand_rows)]
        parts.extend(_cell(note) for note in dict.fromkeys(notes))
    return "\n\n".join(parts)


def _curve_display_scale(claim):
    display=claim.get('target',{}).get('curve_display',{})
    scale=display.get('value_scale') if display.get('basis') in {'execution_parameters','plan_declaration'} else None
    source=claim.get('target',{}).get('source_unit_proof',{})
    verified=display.get('source_unit_verified') is True or (source.get('verified') is True
        and claim.get('unit')=={'fraction':'proportion','percentage_points':'percent'}.get(scale))
    return scale if verified else None


def _curve_declared_note(claim):
    display=claim.get('target',{}).get('curve_display',{})
    if (_curve_display_scale(claim) is not None or display.get('source_unit_verified') is not False
            or display.get('basis') not in {'execution_parameters','plan_declaration'}):return ''
    scale=display.get('value_scale')
    if scale not in {'fraction','percentage_points'}:return ''
    path=claim['basis_refs'][0]['result_path'];value=claim['value']
    values=[row['y'] for row in value] if path==['points'] and isinstance(value,list) else (
        [value] if len(path)==3 and path[0]=='points' and path[-1]=='y' else [])
    return ('按参数假设的呈现示例（非观测源单位，原值和单位未知保持）：'+
        '；'.join(_declared_curve_number(v,scale) for v in values)) if values else ''


def _declared_curve_number(value, scale):
    multiplier=100 if scale=="fraction" else 1
    shown=format(Decimal(str(value))*multiplier,"f")
    if "." in shown:shown=shown.rstrip("0").rstrip(".")
    return shown+"%（原值 "+str(value)+"）"


def _shown_claim_value(claim, *, for_table=False):
    source_unit = claim.get("target", {}).get("source_unit_proof", {})
    literal_unit = source_unit.get("render_as_source_label", False)
    label = (lambda value: str(value)) if for_table else _cell
    value, unit = claim["value"], claim["unit"]
    if value is None:
        shown = "未知"
    elif literal_unit:
        shown = label(value)
    elif type(value) in {int,float} and unit == "proportion":
        shown = format(Decimal(str(value))*100,"f")
        if "." in shown:
            shown = shown.rstrip("0").rstrip(".")
        shown += "%"
    elif unit == "hypothesis_status":
        shown = {"supported":"受当前结构化测量支持","refuted":"被当前结构化测量反驳","contested":"支持与反证冲突未决"}[value]
    elif unit == "percent":
        shown = str(value) + "%" if value is not None else "未知"
    elif isinstance(value,str):
        shown = value
    else:
        shown = encode(value)
    catalog=claim.get("target",{}).get("tool")=="list_data" and claim["scope"]["dataset"] is None
    if catalog and not value:
        shown="该授权可见范围内为空（0个对象）" if isinstance(value,dict) else "该授权可见范围内无变换记录（0条）"
    file=claim.get("target",{}).get("tool") in {"read_file","list_files"} and claim["scope"]["dataset"] is None
    if file and not value:shown="该页文件原文为空（0字符）" if isinstance(value,str) else "该次授权文件枚举为空（0条）；不代表不可见范围为空"
    skills=claim.get("target",{}).get("tool")=="list_skills" and claim["scope"]["dataset"] is None
    if skills and not value:shown="当前宿主Skills目录为空（0项）；加载状态仅属于本会话"
    mcp=claim.get("target",{}).get("tool")=="list_mcp_servers" and claim["scope"]["dataset"] is None
    if mcp and isinstance(value,list) and not value:shown="当前全局MCP配置为空（0项）"
    if mcp and isinstance(value,dict) and value.get("availability")=="unavailable":shown="当前进程无可用MCP管理器；连接状态未知"
    if unit is None and source_unit:
        shown += "（核定源单位：" + label(source_unit["units"][0]) + "）"
    elif unit is None and not (catalog or file or skills or mcp):
        shown += "（单位未知）"
    elif unit is not None and (literal_unit or unit not in {"proportion", "percent", "hypothesis_status"}):
        shown += " " + (label(unit) if literal_unit else unit)
    return shown


_CURVE_LABELS = {
    "x": "x（原值）", "y": "观测值（原值）", "n_observed": "有效观测数",
    "n_excluded_zeros": "排除零值数", "n_excluded_invalid": "排除无效值数",
    "n_excluded_immature": "排除未成熟数", "weight_sum": "权重合计",
    "family": "模型族", "formula": "拟合公式", "r_squared": "R²",
    "sse": "残差平方和", "mean_residual": "平均残差", "max_abs_residual": "最大绝对残差",
    "value": "情景值（原值）", "status": "状态", "validation": "验证状态",
    "observed_x_range": "观测x范围", "parameters": "参数",
}


def _structured_tables(value, *, labels=None, fit_vectors=False):
    """Render every field of an already verified curve product; no row cap."""
    labels = labels or {}
    if isinstance(value, dict):
        if value and all(isinstance(row, dict) and row for row in value.values()):
            columns = list(next(iter(value.values())))
            if all(set(row) == set(columns) and all(not isinstance(cell, (dict, list)) for cell in row.values()) for row in value.values()):
                return _table(["条目"] + columns, [[key] + [row[column] for column in columns] for key, row in value.items()])
        scalars = [(k, v) for k, v in value.items() if not isinstance(v, (dict, list))]
        parts = [_table(["字段", "原值"], [[labels.get(k, k), v] for k, v in scalars])] if scalars else []
        for key, item in value.items():
            if isinstance(item, (dict, list)):
                parts += [_cell(labels.get(key, key)), _structured_tables(item, labels=labels, fit_vectors=fit_vectors)]
        return "\n\n".join(parts) or "该结果为空。"
    if not isinstance(value, list):
        return _cell(value)
    if not value:
        return "该结果为空（0项）。"
    if all(isinstance(row, dict) for row in value):
        keys = list(dict.fromkeys(k for row in value for k in row))
        columns = [k for k in keys if all(not isinstance(row.get(k), (dict, list)) for row in value)]
        parts = [_table([labels.get(k, k) for k in columns], [[row[k] if k in row else "未提供" for k in columns] for row in value])] if columns else []
        for number, row in enumerate(value, 1):
            nested = {k: v for k, v in row.items() if k not in columns}
            if not nested:
                continue
            parts.append("第 " + str(number) + " 项" + ("（" + _cell(row["family"]) + "）" if "family" in row else ""))
            paired = {k: nested.pop(k) for k in ("predicted", "residuals") if isinstance(nested.get(k), list)} if fit_vectors else {}
            if paired:
                keys = list(paired)
                parts.append(_table(["点序"] + [{"predicted": "拟合值", "residuals": "残差"}[k] for k in keys],
                                    [[i + 1] + [paired[k][i] if i < len(paired[k]) else "未提供" for k in keys] for i in range(max(map(len, paired.values()), default=0))]))
            for key, item in nested.items():
                parts += [_cell(labels.get(key, key)), _structured_tables(item, labels=labels, fit_vectors=fit_vectors)]
        return "\n\n".join(parts)
    if all(not isinstance(item, (dict, list)) for item in value):
        return _table(["序号", "原值"], [[i, v] for i, v in enumerate(value, 1)])
    return "\n\n".join("第 " + str(i) + " 项\n\n" + _structured_tables(item, labels=labels, fit_vectors=fit_vectors) for i, item in enumerate(value, 1))


def _observed_date_caption(scope):
    """Return known scope text for the caption's single Markdown escaping pass."""
    if (not isinstance(scope, dict) or set(scope) != {"kind", "columns", "collection_cutoff"}
            or scope["kind"] != "observed_date_columns" or scope["collection_cutoff"] != "unknown"
            or not isinstance(scope["columns"], dict)):
        return None
    parts = []
    shown = lambda value: "未知" if value is None else str(value)
    for name, row in scope["columns"].items():
        if (not isinstance(name, str) or not isinstance(row, dict)
                or set(row) != {"min", "max", "non_null_rows", "distinct_values"}
                or any(row[k] is not None and not isinstance(row[k], str) for k in ("min", "max"))
                or any(row[k] is not None and (type(row[k]) is not int or row[k] < 0)
                       for k in ("non_null_rows", "distinct_values"))):
            return None
        parts.append("观测日期列 " + name + "：" + shown(row["min"]) + " 至 " + shown(row["max"])
                     + "；有效日期记录：" + shown(row["non_null_rows"])
                     + "；不重复日期数：" + shown(row["distinct_values"]))
    return "；".join((parts or ["日期列观测范围：未提供"]) + ["采集截止：未知"])


def _scope_caption(claim, context, *, include_time=True):
    scope = claim["scope"]
    details = [scope["dataset"], scope["population"], scope["grain"]]
    versions = dict.fromkeys((name, identity['version_id'])
        for basis in claim.get('basis_refs', [])
        for name, identity in basis.get('data_identities', {}).items()
        if identity.get('version_id'))
    if versions:
        details.append('来源版本 ' + '、'.join(f'{name} {version}' for name, version in versions))
    time_scope = scope["time_scope"]
    if claim.get("target", {}).get("tool") == "compare_periods":
        time_scope = _period_heading(claim, context, dates_only=True) or time_scope
    else:
        try:
            structured = json.loads(time_scope)
        except (ValueError, TypeError):
            structured = None
        observed = _observed_date_caption(structured)
        if observed is not None:
            time_scope, parameters = observed, ""
        elif isinstance(structured, dict) and structured:
            time_scope = ""
            details.append("计算范围与参数见下表")
            parameters = _structured_tables(structured["parameters"], labels={**(_CURVE_LABELS if claim.get("target", {}).get("tool") == "curve_fitting" else {}),
                "group_by": "分组字段", "agg": "聚合方法", "agg_col": "聚合字段", "agg_func": "聚合方法", "condition": "筛选条件"}) if "parameters" in structured else ""
            other = {key: value for key, value in structured.items() if key != "parameters"}
            if other:
                parameters += "\n\n" + _structured_tables(other)
        else:
            parameters = ""
    if claim.get("target", {}).get("tool") == "compare_periods":
        parameters = ""
    return "来源与口径：" + "；".join(_cell(v) for v in details + ([time_scope] if include_time else []) if v) + ("\n\n" + parameters if parameters else "")


def _curve_product_table(claim, context, *, include_context=True):
    if claim.get("target", {}).get("tool") != "curve_fitting":
        return None
    path = claim["basis_refs"][0]["result_path"]
    if path not in (["points"], ["fits"], ["scenarios"]) or not isinstance(claim["value"], list):
        return None
    value = claim["value"]
    title = {"points": "实际观测", "fits": "拟合模型与误差", "scenarios": "未验证参数情景（未来真实值未知）"}[path[0]]
    display = claim.get("target", {}).get("curve_display", {})
    scale = _curve_display_scale(claim)
    if path == ["points"] and scale in {"fraction", "percentage_points"}:
        value = [{**row, "y": _declared_curve_number(row["y"], scale)} for row in value]
    unit = "单位未知" if claim["unit"] is None else _cell(claim["unit"])
    pieces=[title, _structured_tables(value, labels=_CURVE_LABELS, fit_vectors=path == ["fits"])]
    if _curve_declared_note(claim):pieces.append(_curve_declared_note(claim))
    if include_context:pieces += [_scope_caption(claim, context),unit,"；".join(_cell(v) for v in dict.fromkeys(claim["limitations"]))]
    elif claim['unit'] is not None: pieces.append(unit)
    return "\n\n".join(pieces)


def _scalar_group_key(claim, requirement_ids):
    target = claim.get("target", {})
    tool = target.get("tool")
    if tool not in {"describe_dataset", "compare_periods", "curve_fitting"} or type(claim["value"]) not in {int, float, type(None)}:
        return None
    proofs = [{k: v for k, v in basis.items() if k != "result_path"} for basis in claim["basis_refs"]]
    if not proofs:
        return None
    return encode([tool, proofs, claim["scope"], claim["limitations"], sorted(requirement_ids),
                   {k: target.get(k) for k in ("curve_display", "source_unit_proof", "source_unit_proofs")}])


def claim_text(claim, *, context=(), include_context=True, shared_unknown_unit=False, shared_comparison_scope=False):
    curve_table = _curve_product_table(claim, context, include_context=include_context)
    if curve_table is not None:
        return curve_table
    target=claim.get("target",{})
    source_unit=target.get("source_unit_proof",{})
    literal_unit=source_unit.get("render_as_source_label",False)
    display=target.get("curve_display",{})
    scale=_curve_display_scale(claim)
    path=claim["basis_refs"][0]["result_path"]
    if target.get("tool")=="curve_fitting" and path==["sensitivity"]:
        value=claim["value"]
        return _table(["日龄","普通均值（原值）","人数加权均值（原值）","绝对差（原值）"],[[p[k] for k in ("x","ordinary_mean","weighted_mean","absolute_difference")] for p in value["points"]])+"\n\n最大绝对口径敏感性差："+_cell(value["max_absolute_difference"])+"；对应日龄："+_cell(value["max_difference_x"])+"。"+("\n\n"+"；".join(_cell(x) for x in claim["limitations"]) if include_context else "")
    if target.get("tool")=="curve_fitting" and _curve_declared_note(claim):
        return _cell(claim["label"])+"："+_shown_claim_value(claim)+"；单位未知。\n\n"+_curve_declared_note(claim)+("；"+"；".join(_cell(x) for x in claim["limitations"]) if include_context else "")
    if target.get("tool")=="curve_fitting" and len(path)==3 and path[0]=="points" and path[-1]=="y" and scale in {"fraction","percentage_points"}:
        return _cell(claim["label"])+"："+_cell(_declared_curve_number(claim["value"],scale))+("；"+"；".join(_cell(x) for x in claim["limitations"]) if include_context else "")
    table = _business_table(claim, context, shared_comparison_scope=shared_comparison_scope)
    if table is not None:
        details = [_scope_caption(claim, context, include_time=not shared_comparison_scope),
                   ("" if shared_unknown_unit else "单位未知") if claim["unit"] is None else claim["unit"]] + claim["limitations"]
        common_count = len(details)
        if source_unit:details.append("核定源单位："+source_unit["units"][0])
        multiple=target.get("source_unit_proofs")
        if multiple:
            metrics=target["business_product"]["metrics"]
            details.append("逐指标源单位："+"；".join(metric+"→"+multiple[metric]["units"][0] if metric in multiple else metric+"→未知（未声明）" for metric in metrics))
        if not include_context:
            details = ([] if claim['unit'] is None else [claim['unit']]) + details[common_count:]
        return table + ("\n\n" + "；".join(_cell(v) for v in details if v) if details else "")
    if (target.get("tool") == "list_data" and claim["scope"]["dataset"] is None
            and isinstance(claim["value"], (dict,list)) and claim["value"]):
        return "\n\n".join([_cell(claim["label"]),_structured_tables(claim["value"]),
            "；".join(_cell(v) for v in [claim["scope"]["population"],claim["scope"]["time_scope"]]+claim["limitations"])])
    if claim["scope"]["dataset"] is not None and isinstance(claim["value"], (dict, list)):
        proof = target.get("source_unit_proof", {})
        unit = ("核定源单位：" + _cell(proof["units"][0]) if proof else "单位未知" if claim["unit"] is None else _cell(claim["unit"]))
        if not include_context:
            return "\n\n".join([_cell(claim["label"]), _structured_tables(claim["value"])]
                + ([unit] if proof or claim['unit'] is not None else []))
        return "\n\n".join([_cell(claim["label"]), _structured_tables(claim["value"]),
                                _scope_caption(claim, context), unit,
                                "；".join(_cell(v) for v in dict.fromkeys(claim["limitations"]))])
    shown = _shown_claim_value(claim)
    if not include_context:
        return _cell(claim["label"]) + "：" + shown
    file = target.get("tool") in {"read_file", "list_files"} and claim["scope"]["dataset"] is None
    scope = claim["scope"]
    time_scope = scope["time_scope"]
    try:
        structured = json.loads(time_scope)
    except (ValueError, TypeError):
        structured = None
    if isinstance(structured, dict):
        return claim["label"] + "：" + shown + "\n\n" + _scope_caption(claim, context) + "\n\n" + "；".join(claim["limitations"])
    if time_scope and claim.get("target", {}).get("tool") == "compare_periods":
        # Render the existing verified host window, never parse answer prose or
        # rewrite an AcceptedAnswer that was already stored.
        time_scope = _period_heading(claim, context, dates_only=True) or time_scope
    details = ([scope["dataset"]] if scope["dataset"] is not None else ["文件范围" if file else "目录元数据"]) + [str(v) for v in (scope["population"], time_scope, scope["grain"]) if v]
    if claim["limitations"]:
        details.extend(claim["limitations"])
    return claim["label"] + "：" + shown + "；" + "；".join(details)


def artifact_text(artifact):
    label = artifact["description"].replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
    reference=artifact["path"].replace("\\", "/")
    if not reference.startswith("sessions/"): reference="sessions/"+artifact["session_id"]+"/"+reference
    path = "/api/files/" + quote(reference, safe="/")
    link = "[" + label + "](" + path + ")"
    target = artifact.get("target", {})
    target = target if isinstance(target, dict) else {}
    dataset = target.get("dataset")
    identities = target.get("data_identities")
    identity = identities.get(dataset) if isinstance(dataset, str) and isinstance(identities, dict) else None
    if (artifact.get("type") == "chart" and target.get("tool") == "create_chart"
            and isinstance(dataset, str) and dataset and isinstance(identities, dict)
            and set(identities) == {dataset} and isinstance(identity, dict)
            and isinstance(identity.get("version_id"), str) and identity["version_id"].strip()):
        return "图表数据来源：" + _cell(dataset) + "；数据版本：" + _cell(identity["version_id"]) + "。\n\n" + link
    return link


def hypothesis_text(part, decision):
    labels = {'supported': '支持', 'refuted': '反证', 'contested': '支持与反证冲突',
              'unresolved': '未决', 'unassessed': '关系待审核'}
    relation = decision.get('relation', 'unassessed') if decision['disposition'] == 'accept' else 'unassessed'
    text = '候选解释：' + _cell(part['text']) + '；' + labels[relation]
    if relation != 'unassessed':
        text += '（原一次语义审核结论）'
    limits = decision.get('limitations', []) if decision['disposition'] == 'accept' else []
    if limits: text += '；' + '；'.join(_cell(v) for v in limits)
    return text + '。'


def effect_text(effect):
    if effect['action'] in {'record_data_requirement','record_analysis_spec','record_evidence_record'}:
        label={'record_data_requirement':'数据需求记录','record_analysis_spec':'分析说明记录',
               'record_evidence_record':'研究备注记录'}[effect['action']]
        return '已保存'+label+'；'+effect['details']['boundary']
    if effect['object']['kind']=='program_output':
        return 'Python程序输出：'+encode(effect['details']['outputs'])+'；'+effect['details']['boundary']
    if effect['object']['kind']=='business_task':
        action=effect['action'];args=effect['arguments']
        if action=='start_analysis':return '已登记本次原请求的独立业务；实际完成以交付结果为准。'
        if action=='continue_analysis':return '已继续原业务分析；保留其未完成义务，实际完成以交付结果为准。'
        if action=='withdraw_current_analysis':return '已撤回所选原业务范围；历史结果及失败原件保持可查。'
        if action=='replace_current_analysis_source':return '当前分析已由 '+args['data']+' 改用 '+args['replacement']+'；原对象及其他分析保持。'
        if action=='propose_hypotheses':return '实际竞争候选已登记：'+ '；'.join(c['statement']+'（待核）' for c in effect['details']['candidates'])+'；登记不表示验证成立，未决不视为反证。'
    obj=effect["object"];identity=obj["identity"]
    if effect["action"]=="export_conversation":
        if effect["arguments"].get("reply_target")=="current_answer":
            artifact={"description":"下载"+effect["details"]["format"].upper()+"当前报告","path":obj["name"],"session_id":effect["session_id"]}
            return "当前报告已导出："+artifact_text(artifact)+"；精确原回复 "+effect["details"]["source_reply"]["reply_id"]+"；原正文及保存时交付状态未改写。"
        label="下载"+effect["details"]["format"].upper()+"会话文件"
        artifact={"description":label,"path":obj["name"],"session_id":effect["session_id"]}
        result=("会话导出部分完成：" if effect.get("completion_gap") else "会话已导出：")+artifact_text(artifact)
        if effect.get("completion_gap"):result+="；"+effect["completion_gap"]["reason"]
        return result+"；范围为调用前已保存的公开会话快照；导出不验证正文中的数据结论。"
    shown=identity.get("version_id") if obj["kind"]=="dataset" else identity.get("sha256") if obj["kind"] in {"file","memory"} else encode({k:identity[k] for k in ("exists","enabled","loaded")})
    gap=effect.get("completion_gap")
    result=("操作部分完成：" if gap else "操作完成：")+effect["action"]+"；对象 "+obj["name"]+"；已核身份 "+str(shown)+"；参数 "+encode(effect["arguments"])+"；权限范围 "+effect["permission_scope"]
    if obj["kind"]=="memory" and effect.get("details",{}).get("changed") is False:result+="；已确认，状态未改变（幂等）"
    if effect.get("details"):result+="；实际处理 "+encode(effect["details"])
    if gap:result+="；"+gap["reason"]
    return result


class Renderer:
    def __init__(self):
        self._pieces = []
        self._length = 0
        self.trace = []
        self._pending_claims = []
        self._reviewed_text_spans = {}
        self._receipt_bundles = {}
        self._receipt_spans = {}
        self._last_text_origin = None
        self._presentation_claims = {}
        self._common_limits = []
        self._limits_added = False
        self._unknown_unit_shared = False
        self._comparison_scopes = {}
        self._comparison_headers = {}
        self._shown_comparison_scopes = set()

    @staticmethod
    def _curve_identity(claim):
        target=claim.get("target",{})
        if target.get("tool")!="curve_fitting":return None
        proofs=[{k:v for k,v in p.items() if k!="result_path"} for p in claim["basis_refs"]]
        if len(proofs)!=1:return None
        scope={k:v for k,v in claim["scope"].items() if k!="time_scope"}
        return encode([proofs,scope,claim["unit"],target.get("metric"),target.get("parameters"),
                       {k:target.get(k) for k in ("curve_display","source_unit_proof","source_unit_proofs")}])

    def bind_products(self, claims):
        """Compose exact receipt/scope peers, including metadata-only views.

        This never infers equality from rendered text. A leaf shares a curve
        table only when its full proof, method, unit and exact path/value match.
        """
        from copy import deepcopy
        claims = list(claims)
        methods = {}
        for claim in claims:
            methods.setdefault(claim.get('target', {}).get('tool'), []).append(claim)
        shared = {}
        unknown = [c for c in claims if c.get('unit') is None and c['scope'].get('dataset')]
        if len({c['scope']['dataset'] for c in unknown})>1:
            self._unknown_unit_shared = True
            self._common_limits.append({'text':'未声明的单位保持未知。',
                'scopes':[c['scope'] for c in unknown],'claims':[c['id'] for c in unknown]})
        for method, members in methods.items():
            scopes = list(dict.fromkeys(encode(c['scope']) for c in members))
            if method is None or len(scopes)<2:
                continue
            common = set(members[0]['limitations']).intersection(*(set(c['limitations']) for c in members[1:]))
            shared[method] = common
            for note in members[0]['limitations']:
                if note in common:
                    self._common_limits.append({'text':note,'scopes':[json.loads(s) for s in scopes],
                        'claims':[c['id'] for c in members]})
        # Exact producer notes shared by every selected object of this method
        # become one scoped disclosure. Source-specific notes stay attached.
        self._presentation_claims = {c['id']:dict(deepcopy(c), limitations=[note for note in c['limitations']
            if note not in shared.get(c.get('target',{}).get('tool'),set())]) for c in claims}
        claims = list(self._presentation_claims.values())
        windows = {}
        for claim in claims:
            if claim.get('target', {}).get('tool') != 'compare_periods': continue
            heading = _period_heading(claim, (), dates_only=True)
            if heading is not None:
                windows.setdefault(claim['scope']['time_scope'], []).append(claim)
        for key, members in windows.items():
            sources = list(dict.fromkeys(c['scope']['dataset'] for c in members))
            if len(sources) < 2: continue
            self._comparison_headers[key] = ('共同比较窗口（适用于：' + '、'.join(_cell(n) for n in sources)
                + '）：' + _period_heading(members[0], (), dates_only=True)
                + '\n\n变化率分母为前期值的绝对值；零分母或不可计算的量显示未知。')
            self._comparison_scopes.update((c['id'], key) for c in members)
        groups = {}
        for claim in claims:
            tool = claim.get('target', {}).get('tool')
            if tool not in {'compare_periods', 'preview_data', 'curve_fitting'}:
                continue
            proofs = [{k:v for k,v in proof.items() if k != 'result_path'}
                      for proof in claim.get('basis_refs', [])]
            if len(proofs) != 1:
                continue
            identity = self._curve_identity(claim) if tool == 'curve_fitting' else None
            key = encode([tool, proofs, claim['scope'], identity,
                          claim['limitations'] if tool == 'preview_data' else []])
            groups.setdefault(key, []).append(claim)
        # A curve table's exact leaf may omit its table's time caption. This
        # exception does not merge arbitrary windows or mismatched values.
        for key, group in list(groups.items()):
            if key not in groups or not group or group[0]['target'].get('tool') != 'curve_fitting':
                continue
            matches = []
            for other_key, other in groups.items():
                if other_key == key:
                    continue
                if all(self._curve_cell_covered(c, other) for c in group):
                    matches.append(other_key)
                elif (all(c['target'].get('metric') is None and not c['scope']['time_scope']
                          and c['basis_refs'][0]['result_path'][0] not in ('points','fits','scenarios')
                          for c in group)
                      and any(_curve_product_table(c, ()) is not None for c in other)
                      and all(self._curve_identity(dict(c,target={**c['target'],
                          'metric':other[0]['target'].get('metric')})) == self._curve_identity(other[0])
                          for c in group)):
                    matches.append(other_key)
            if len(matches) == 1:
                groups[matches[0]].extend(groups.pop(key))
        for key, group in groups.items():
            if len(group) > 1:
                for claim in group:
                    self._receipt_bundles[claim['id']] = (key, group)

    @classmethod
    def _curve_cell_covered(cls, claim, group):
        if claim.get('target', {}).get('tool') != 'curve_fitting':
            return False
        for table in group:
            if _curve_product_table(table, ()) is None or cls._curve_identity(claim) != cls._curve_identity(table):
                continue
            if claim['scope']['time_scope'] not in ('', table['scope']['time_scope']):
                continue
            path, prefix = claim['basis_refs'][0]['result_path'], table['basis_refs'][0]['result_path']
            if len(path) <= len(prefix) or path[:len(prefix)] != prefix:
                continue
            try:
                value = table['value']
                for part in path[len(prefix):]: value = value[part]
            except (KeyError, IndexError, TypeError):
                continue
            if encode(value) == encode(claim['value']):
                return True
        return False

    @staticmethod
    def _comparison_cell_covered(claim, group):
        if claim.get('target', {}).get('tool') != 'compare_periods':
            return False
        path = claim['basis_refs'][0]['result_path']
        if type(claim['value']) not in (int, float, type(None)):
            return False
        # These are the original fields rendered by _business_table. Do not
        # suppress arbitrary descendant metadata merely because values match.
        if not (len(path) == 4 and path[0] == 'metrics' and path[2] == 'exact_aggregates'
                and path[3] in ('period_a','period_b','diff')
                or len(path) == 3 and path[0] == 'metrics' and path[2] in (
                    'change_pct','daily_avg_a','daily_avg_b','daily_avg_diff','daily_avg_change_pct')):
            return False
        for table in group:
            product = table.get('target', {}).get('business_product', {})
            if (table['basis_refs'][0]['result_path'] != ['metrics']
                    or product.get('parameters', {}).get('comparison_output') != 'comparison'
                    or path[1] not in product.get('metrics', [])):
                continue
            try:
                value = table['value']
                for key in path[1:]: value = value[key]
            except (KeyError, TypeError):
                continue
            if encode(value) == encode(claim['value']):
                return True
        return False

    def _add_receipt_product(self, claim, context, part_id, ref, requirement_ids):
        key, group = self._receipt_bundles[claim['id']]
        self._flush_claims()
        if key not in self._receipt_spans:
            pieces, scalars = [], []
            for item in group:
                if self._comparison_cell_covered(item, group) or self._curve_cell_covered(item, group):
                    continue
                if type(item['value']) in (int, float, type(None)):
                    scalars.append([item['label'], _shown_claim_value(item, for_table=True)])
                else:
                    pieces.append(claim_text(item, context=context, include_context=False,
                        shared_comparison_scope=item['id'] in self._comparison_scopes))
            if scalars:
                pieces.append(_table(['指标','已核值与单位'], scalars))
            first = group[0]
            limits = [note for note in dict.fromkeys(first['limitations'])
                      if all(note in item['limitations'] for item in group)]
            # Only common boundaries belong to the shared footer. Keep each
            # differing prerequisite attached to its actual product, including
            # an exact leaf whose value is already visible in a whole table.
            specific = list(dict.fromkeys(note for item in group for note in item['limitations'] if note not in limits))
            applicability = {}
            for note in specific:
                owners = []
                for item in group:
                    if note not in item['limitations']:
                        continue
                    path = item['basis_refs'][0]['result_path']
                    label = ({'points':'实际观测','fits':'拟合模型与误差',
                        'scenarios':'未验证参数情景','effective_n':'有效观测数'}.get(path[0],item['label'])
                        if item['target'].get('tool')=='curve_fitting' and len(path)==1 else item['label'])
                    if label not in owners: owners.append(label)
                applicability.setdefault(tuple(owners), []).append(note)
            for owners, notes in applicability.items():
                content = _cell(notes[0]) if len(notes)==1 else '\n'+'\n'.join('- '+_cell(note) for note in notes)
                pieces.append('、'.join(_cell(label) for label in owners) + '：' + content)
            pieces += [_scope_caption(first, context, include_time=first['id'] not in self._comparison_scopes), '' if self._unknown_unit_shared else '未声明的单位保持未知。',
                       '；'.join(_cell(note) for note in limits)]
            value = '\n\n'.join(piece for piece in pieces if piece)
            start = self._length + (2 if self._pieces else 0)
            end = start + len(value)
            self._pieces.append(value)
            self._length = end
            self._receipt_spans[key] = (start,end,value)
        start,end,value = self._receipt_spans[key]
        self.trace.append(dict(part_id=part_id,kind='claim',ref=ref,requirement_ids=list(requirement_ids),
            disposition='accepted',reason='',start=start,end=end,rendered_text=value))

    def add(self, value, *, part_id, kind, ref=None, requirement_ids=(), disposition="accepted", reason="",
            purpose=None, claim_refs=(), semantic_reviewed=False, source_turns=(), text_origin=None):
        self._flush_claims()
        start = end = None
        origin = None
        parent_text = None
        if kind == 'text' and disposition == 'accepted' and value is not None and text_origin:
            span = text_origin.get('source', text_origin)
            parent_sha = text_origin.get('parent_sha256', text_origin.get('sha256'))
            substring_sha = text_origin.get('unit_sha256', text_origin.get('substring_sha256'))
            if (type(span.get('start')) is not int or type(span.get('end')) is not int
                    or not 0 <= span['start'] < span['end'] or span['end'] - span['start'] != len(value)
                    or substring_sha != digest(value) or not parent_sha or not text_origin.get('parent_part_id')):
                raise ContractError('text_origin', '保留单元的原文位置或摘要无效。')
            parent_text = text_origin.get('text')
            if parent_text is not None and (digest(parent_text) != parent_sha
                    or parent_text[span['start']:span['end']] != value):
                raise ContractError('text_origin', '保留单元不属于准确原全文。')
            origin = (text_origin['parent_part_id'], parent_sha, tuple(source_turns), span['start'], span['end'])
        identity = (value,tuple(sorted(set(claim_refs))),tuple(sorted(set(source_turns)))) if kind=="text" and semantic_reviewed and source_turns and value is not None else None
        if identity is not None and origin is not None:
            identity += (origin,)
        shared=self._reviewed_text_spans.get(identity) if identity is not None else None
        if shared is not None:
            start,end=shared
            self._last_text_origin = None
        elif value is not None:
            gap = ''
            if origin is not None and self._last_text_origin is not None and parent_text is not None:
                gap = parent_text[self._last_text_origin[4]:origin[3]]
            contiguous = (origin is not None and self._last_text_origin is not None
                and origin[:3] == self._last_text_origin[:3] and origin[3] >= self._last_text_origin[4]
                and (origin[3] == self._last_text_origin[4] or parent_text is not None and not gap.strip())
                and self._last_text_origin[5] == len(self._pieces) - 1)
            leading = (gap if contiguous else parent_text[:origin[3]]
                if parent_text is not None and not parent_text[:origin[3]].strip() else '')
            trailing = (parent_text[origin[4]:] if parent_text is not None
                and not parent_text[origin[4]:].strip() else '')
            start = self._length + (0 if contiguous else 2 if self._pieces else 0) + len(leading)
            end = start + len(value)
            if contiguous:
                self._pieces[-1] += leading + value + trailing
            else:
                self._pieces.append(leading + value + trailing)
            self._length = end + len(trailing)
            self._last_text_origin = (*origin, len(self._pieces) - 1) if origin is not None else None
            if identity is not None:self._reviewed_text_spans[identity]=(start,end)
        else:
            self._last_text_origin = None
        self.trace.append(dict(part_id=part_id,kind=kind,ref=ref,requirement_ids=list(requirement_ids),
            disposition=disposition,reason=reason,start=start,end=end,rendered_text=value))
        if kind == 'request':
            self.trace[-1]['semantic_reviewed'] = semantic_reviewed
        if purpose is not None:
            self.trace[-1].update(purpose=purpose, claim_refs=list(claim_refs), semantic_reviewed=semantic_reviewed)

    def add_claim(self, claim, *, context=(), part_id, ref, requirement_ids=()):
        claim = self._presentation_claims.get(claim['id'], claim)
        scope = self._comparison_scopes.get(claim['id'])
        if scope is not None and scope not in self._shown_comparison_scopes:
            self._flush_claims()
            self.add(self._comparison_headers[scope],part_id='host:window:'+claim['id'],
                     kind='limitation',requirement_ids=requirement_ids)
            self._shown_comparison_scopes.add(scope)
        if claim['id'] in self._receipt_bundles:
            self._add_receipt_product(claim,context,part_id,ref,requirement_ids)
            return
        key = _scalar_group_key(claim, requirement_ids)
        if key is None:
            self.add(claim_text(claim, context=context, shared_unknown_unit=self._unknown_unit_shared,
                                shared_comparison_scope=scope is not None),
                     part_id=part_id, kind="claim", ref=ref, requirement_ids=requirement_ids)
            return
        self._pending_claims.append((claim, context, part_id, ref, list(requirement_ids)))

    def add_requirement_gaps(self, gaps, *, audit_status=None, issue_code=None):
        """One public block per canonical request; every child keeps its trace."""
        groups={}
        for req,status,missing,coverage,reason in gaps:
            key=(req['source_turn'],req['source_request']) if req.get('source_request') else ('requirement',req['id'])
            groups.setdefault(key,[]).append((req,status,missing,coverage,reason))
        for number,group in enumerate(groups.values(),1):
            first=group[0][0]
            details=list(dict.fromkeys(detail for req,status,missing,coverage,_ in group
                for detail in _public_gap_details(req,status,missing,coverage)))
            if audit_status == 'unavailable':
                details.append('提交前部分产物失效，相关结果与解释未完成'
                    if issue_code == 'publication_product_invalidated' else
                    '本轮发布前语义审核不可用，待审开放文字未发布')
            labels='、'.join(dict.fromkeys(STATUS_LABELS[status] for _,status,*_ in group))
            # Canonical input is preserved in the answer's source snapshot,
            # not copied as unaudited protocol/instruction text into its body.
            label=('原请求'+('（'+str(number)+'）' if len(groups)>1 else '')) if first.get('request_root') else first.get('source_request',first['text'])
            value=label+'：'+labels+'；'+'；'.join(details)+'。'
            span=None
            for req,_,_,_,reason in group:
                self.add(value if span is None else None,part_id='gap:'+req['id'],kind='gap',ref=req['id'],
                    requirement_ids=[req['id']],reason=reason)
                if span is None:span={k:self.trace[-1][k] for k in ('start','end','rendered_text')}
                else:self.trace[-1].update(span)

    def _flush_claims(self):
        pending = self._pending_claims
        if not pending:
            return
        self._pending_claims = []
        groups = {}
        for entry in pending:
            groups.setdefault(_scalar_group_key(entry[0], entry[4]), []).append(entry)
        for group in groups.values():
            self._flush_claim_group(group)

    def _flush_claim_group(self, pending):
        if len(pending) == 1:
            claim, context, pid, ref, rids = pending[0]
            self.add(claim_text(claim, context=context), part_id=pid, kind="claim", ref=ref, requirement_ids=rids)
            return
        first, context = pending[0][:2]
        if first.get("target",{}).get("tool")=="curve_fitting" and any(isinstance(c["value"],list) for c,*_ in pending):
            products=[c for c,*_ in pending if c["basis_refs"][0]["result_path"] in (["points"],["fits"],["scenarios"])]
            prefixes=[c["basis_refs"][0]["result_path"] for c in products]
            pieces=[_curve_product_table(c,context,include_context=False) for c in products]
            from copy import deepcopy
            for claim,*_ in pending:
                path=claim["basis_refs"][0]["result_path"]
                if any(path[:len(prefix)]==prefix for prefix in prefixes):continue
                local=deepcopy(claim);local["limitations"]=[]
                pieces.append(claim_text(local,context=context))
            pieces += [_scope_caption(first,context),"单位未知" if first["unit"] is None else _cell(first["unit"]),
                       "；".join(_cell(v) for v in dict.fromkeys(first["limitations"]))]
            self._append_claim_group("\n\n".join(p for p in pieces if p),pending)
            return
        rows = []
        for claim, _, _, _, _ in pending:
            display = claim.get("target", {}).get("curve_display", {})
            scale = _curve_display_scale(claim)
            path = claim["basis_refs"][0]["result_path"]
            shown = (_declared_curve_number(claim["value"], scale) if claim["value"] is not None and
                     claim.get("target", {}).get("tool") == "curve_fitting" and len(path) == 3 and path[0] == "points" and path[-1] == "y" and scale in {"fraction", "percentage_points"}
                     else _shown_claim_value(claim, for_table=True))
            rows.append([claim["label"], shown])
        table = _table(["指标", "已核值与单位"], rows)
        notes=list(dict.fromkeys(_curve_declared_note(c) for c,*_ in pending if _curve_declared_note(c)))
        if notes:table+="\n\n"+"\n\n".join(notes)
        limits = list(dict.fromkeys(first["limitations"]))
        pieces = ([table, _scope_caption(first, context), "\n".join("- " + _cell(v) for v in limits)]
                  if first.get("target", {}).get("tool") == "describe_dataset" else
                  [_scope_caption(first, context), table, "；".join(_cell(v) for v in limits)])
        value = "\n\n".join(pieces)
        self._append_claim_group(value,pending)

    def add_product(self, kind, product, *, context, part_id, requirement_ids):
        ref = product['id']
        if kind == 'claim':
            self.add_claim(product, context=context, part_id=part_id, ref=ref, requirement_ids=requirement_ids)
        else:
            value = artifact_text(product) if kind == 'artifact' else effect_text(product)
            self.add(value, part_id=part_id, kind=kind, ref=ref, requirement_ids=requirement_ids)

    def _append_claim_group(self,value,pending):
        start = self._length + (2 if self._pieces else 0)
        end = start + len(value)
        self._pieces.append(value)
        self._length = end
        # Every original claim keeps its own ID/owners and points to the exact
        # shared visible block, including its necessary local limitations.
        for _, _, pid, ref, rids in pending:
            self.trace.append(dict(part_id=pid, kind="claim", ref=ref, requirement_ids=rids,
                                   disposition="accepted", reason="", start=start, end=end, rendered_text=value))

    @property
    def body(self):
        self._flush_claims()
        if not self._limits_added:
            self._limits_added = True
            shown_scopes = set()
            for i, note in enumerate(self._common_limits):
                scopes = list(dict.fromkeys(scope.get('dataset') or '当前范围' for scope in note['scopes']))
                owners = list(dict.fromkeys(rid for t in self.trace if t.get('ref') in note['claims']
                    and t['disposition']=='accepted' for rid in t['requirement_ids']))
                scope_key = encode(sorted(set(encode(s) for s in note['scopes'])))
                prefix = ('共同限制（适用于：'+'、'.join(_cell(s) for s in scopes)+'）：'
                          if scope_key not in shown_scopes else '- ')
                shown_scopes.add(scope_key)
                self.add(prefix+_cell(note['text']),
                    part_id='host:limit:'+str(i),kind='limitation',requirement_ids=owners)
                self.trace[-1]['limitation_scope'] = note
        return "\n\n".join(self._pieces)


def candidate_text(context, claims):
    """Compile the review candidate with the same product/text renderer as AA."""
    renderer = Renderer()
    maps = {'claim':{c['id']:c for c in claims},
        'artifact':{p['id']:p for p in context.get('artifacts',())},
        'effect':{p['id']:p for p in context.get('effects',())}}
    selected = {(p['kind'],p['ref']) for p in context.get('selected_products',())}
    renderer.bind_products([c for c in claims if ('claim',c['id']) in selected])
    emitted=set()
    def product(kind,ref,pid,rids=()):
        if (kind,ref) in emitted or (kind,ref) not in selected:return
        emitted.add((kind, ref))
        renderer.add_product(kind, maps[kind][ref], context=claims, part_id=pid, requirement_ids=rids)
    for node in context.get('nodes',()):
        if 'error' in node:continue
        if node['kind'] in maps:product(node['kind'],node['ref'],node['part_id'],node['requirement_ids'])
        elif node['kind']=='text':renderer.add(node['text'],part_id=node['part_id'],kind='text',requirement_ids=node['requirement_ids'])
    for kind,rows in maps.items():
        for ref in rows:product(kind,ref,'host:'+ref)
    return renderer.body
