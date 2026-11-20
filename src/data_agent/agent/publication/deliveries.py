"""One host projection of necessary deliveries and verified receipt products.

Business declarations precede execution. Catalogue rows are rebuilt from native
claims and byte-verified artifacts, never from model completion or prose labels.
No catalogue state or second evidence ledger is persisted.
"""
from copy import deepcopy
from .contracts import ContractError, encode, prior_delivery_products

CV_FOLDS_SCHEMA = {"type":"integer","anyOf":[{"const":0},{"minimum":2}]}

OPEN_KINDS = frozenset({"knowledge", "interpretation", "limitation", "conditional_action"})
QUANTITIES = frozenset({"value", "rows", "count", "sum", "mean", "std", "min", "max", "25%", "50%", "75%",
    "missing_count", "missing_pct", "unique_values", "top_values", "difference", "relative_change", "ratio_of_sums", "calendar_days"})
BUSINESS_PARAMETERS = frozenset({"formula_unit_columns","source_unit_columns","period_a", "period_b", "start_date", "end_date", "filters", "horizon", "forecast_periods", "forecast_date_col", "forecast_method", "forecast_output", "profile_compact", "readiness_intent", "diagnostic_output", "quality_output", "type_advice_output", "interpret_output", "comparison_date_col", "comparison_dimensions", "comparison_output", "comparison_formulas", "x_start", "x_end", "window_days", "chart_type", "scenario_points", "zero_values", "curve_weight_col", "curve_mature_through_col", "curve_value_scale", "curve_compare_weights", "curve_output", "correlation_method", "causal_method", "causal_output", "ab_method", "ab_design", "ab_unit", "ab_output", "unit_aggregation", "classification_method", "regression_method", "cv_folds", "model_algorithm", "model_output", "model_kind", "shap_aggregation", "shap_output", "simulation_mode", "goal_pct", "allocation_constraints", "simulation_dimension", "simulation_change_pct", "simulation_target", "simulation_dimension_value", "simulation_output", "simulation_feature_changes","funnel_mode","funnel_steps","funnel_dimension","funnel_window_hours","funnel_user_col","funnel_event_col","funnel_time_col","funnel_step_col","funnel_count_col","funnel_rate_cols","funnel_output","cohort_user_col","cohort_time_col","cohort_event_col","cohort_output","segmentation_features","segmentation_n_clusters","segmentation_output","topn_sort_by","topn_ascending","topn_n","preview_n","preview_output","topn_columns","topn_output","decomposition_dimension","decomposition_aggregation","decomposition_date_col","decomposition_output","factor_features","factor_unit_col","factor_time_col","factor_output","time_series_date_col","time_series_value_col","time_series_output","catalog_output","catalog_scope","file_scope","file_output","file_path","file_offset","file_limit","file_max_chars","file_pattern","file_sha256"})


BUSINESS_PARAMETERS = BUSINESS_PARAMETERS | {'python_output'}
BUSINESS_PARAMETERS = BUSINESS_PARAMETERS | {'transform_operation','transform_parameters','transform_output'}


def _bounded_text(limit=128):
    return {"type":"string", "minLength":1, "maxLength":limit, "pattern":r"\S"}


def business_scope_schema(*, required=False, measurement=False, operation=None, metadata=None):
    from data_agent.agent.operation_effects import OPERATION_TOOLS
    names={"type":"array","minItems":1,"maxItems":16,"uniqueItems":True,"items":_bounded_text()}
    parameters={k:_bounded_text(512) for k in ("period_a","period_b","start_date","end_date","chart_type")}
    parameters.update({key: _bounded_text() for key in (
        'python_output', 'comparison_date_col', 'forecast_date_col', 'curve_weight_col', 'curve_mature_through_col',
        'ab_unit', 'model_algorithm', 'simulation_dimension', 'simulation_dimension_value', 'cohort_user_col',
        'cohort_time_col', 'synthesis_date_col', 'time_series_date_col', 'time_series_value_col',
        'decomposition_dimension', 'decomposition_date_col', 'topn_sort_by')})
    parameters.update({key: {'type': 'boolean'} for key in ('profile_compact', 'curve_compare_weights', 'topn_ascending')})
    parameters.update({key: {'type': 'string', 'maxLength': 128} for key in ('cohort_event_col', 'factor_unit_col', 'factor_time_col')})
    for minimum, keys in ((0, ('comparison_dimensions', 'factor_features')), (1, ('topn_columns', 'segmentation_features'))):
        parameters.update({key: dict(type='array', uniqueItems=True, items=_bounded_text(),
            **({'minItems': minimum} if minimum else {})) for key in keys})
    parameters['transform_operation']={'enum':['filter','select','rename','sort','group_aggregate','resample','pivot','merge']}
    parameters['transform_parameters']={'type':'object','maxProperties':32}
    parameters['transform_output']={'enum':['measurement_records','source_observation','resample_audit','confirmed_measurement','aggregate_measurement','derived_rows','columns']}
    parameters.update({key: {'type': 'integer', 'minimum': 1} for key in
                       ('horizon', 'forecast_periods', 'window_days', 'topn_n', 'segmentation_n_clusters')})
    parameters.update({key: {'type': 'number'} for key in
                       ('x_start', 'x_end', 'simulation_change_pct', 'simulation_target', 'goal_pct')})
    parameters["forecast_periods"]["maximum"]=365
    parameters["comparison_formulas"]={"type":"object","maxProperties":32,"additionalProperties":{"type":"object","required":["operator","numerator","denominator"],"additionalProperties":False,"properties":{"operator":{"enum":["ratio_of_sums"]},"numerator":_bounded_text(),"denominator":_bounded_text()}}}
    parameters["catalog_output"]={"enum":["datasets","transform_history","skills","mcp_servers","mcp_health"]}
    parameters["catalog_scope"]={"const":"current_visible"}
    parameters.update({"file_scope":{"const":"current_readable"},"file_output":{"enum":["content","entries"]},
        "file_path":_bounded_text(2048),"file_pattern":_bounded_text(2048),"file_offset":{"type":"integer","minimum":0},
        "file_limit":{"type":["integer","null"],"minimum":1},"file_max_chars":{"type":"integer","minimum":1,"maximum":2000},
        "file_sha256":{"type":"string","pattern":"^[0-9a-f]{64}$"}})
    parameters["readiness_intent"]={"type":"string","maxLength":512}
    parameters["interpret_output"]={"enum":["columns_classified","column_role_basis","grain_basis","theme_basis","date_observation","time_range","analysis_signals","data_shape","suggested_analyses","cross_dataset_hints"]}
    parameters["type_advice_output"]={"enum":["suggestions","observation"]}
    parameters["quality_output"]={"enum":["issues","column_diagnostics","observation","rows","total_issues"]}
    parameters["diagnostic_output"]={"enum":["shape","columns","quality","grain","grain_hint","readiness","warnings","summary","column_diagnostics","suggested_next","suggested_analyses","overall","findings","recommendations","rows","cols"]}
    parameters["comparison_output"]={"enum":["measurement","comparison","observation"]}
    parameters["forecast_method"]={"enum":["auto","backtest"]}
    parameters["forecast_output"]={"enum":["forecast","backtest","interval","observation","date_range"]}
    parameters["curve_value_scale"]={"enum":["unknown","fraction","percentage_points"]}
    parameters["curve_output"]={"enum":["sensitivity","max_absolute_difference"]}
    parameters["zero_values"]={"type":"string","enum":["exclude","keep"]}
    parameters["correlation_method"]={"type":"string","enum":["pearson","spearman","kendall"]}
    parameters["causal_method"]={"type":"string","enum":["did"]}
    parameters["causal_output"]={"type":"string","enum":["effect","confidence_interval","p_value","standard_error","cell_means","cell_counts","observations"]}
    parameters["ab_method"]={"type":"string","enum":["auto","ttest","mannwhitneyu","chi2"]}
    parameters["ab_design"]={"type":"string","enum":["paired","independent"]}
    parameters["unit_aggregation"]={"type":"string","enum":["sum","mean"]}
    parameters["ab_output"]={"type":"string","enum":["groups","difference","test","p_value","statistic","confidence_interval","paired_sample_size","contingency"]}
    parameters["classification_method"]={"type":"string","enum":["auto","logistic","rf"]}
    parameters["regression_method"]={"type":"string","enum":["auto","linear","rf","gbrt"]}
    parameters["cv_folds"]=deepcopy(CV_FOLDS_SCHEMA)
    parameters["model_output"]={"type":"string","enum":["metrics","feature_importance","class_metrics","confusion_matrix","coefficients_by_class","coefficients","cv","train_size","test_size"]}
    parameters["model_kind"]={"type":"string","enum":["regression","classification"]}
    parameters["shap_aggregation"]={"type":"string","enum":["equal_weight_mean_across_classes","mean_abs_across_observations","single_model_output"]}
    parameters["shap_output"]={"type":"string","enum":["overall","per_class","observations"]}
    parameters["simulation_mode"]={"type":"string","enum":["sensitivity","sensitivity_reverse","predict","optimize"]}
    parameters["simulation_output"]={"enum":["baseline","baseline_total","projected","impact","breakdown","target","gap","required_total_pct","feature_importance"]}
    parameters["simulation_feature_changes"]={"type":"object","minProperties":1,"additionalProperties":{"type":"number"}}
    parameters["allocation_constraints"]={"type":"object"}
    parameters["funnel_mode"]={"enum":["steps","aggregate","rates"]}
    parameters["funnel_output"]={"enum":["steps","overall_conversion","dimension_funnels","biggest_drop"]}
    parameters["funnel_window_hours"]={"type":"integer","minimum":0}
    for key in ['funnel_steps', 'funnel_dimension', 'funnel_user_col', 'funnel_event_col', 'funnel_time_col', 'funnel_step_col', 'funnel_count_col', 'funnel_rate_cols']:parameters[key]={"type":"string","maxLength":1024}
    parameters["cohort_output"]={"enum":["cohorts","observation"]}
    parameters["synthesis_metrics"]={"type":"object","minProperties":2,"additionalProperties":_bounded_text()}
    parameters["synthesis_output"]={"enum":["aligned_data","aligned_rows","coverage","observation","missing_aligned_dates"]}
    parameters["time_series_output"]={"enum":["statistics","trend","window_comparisons","change_points","autocorrelation","seasonality","observation","data_points","date_range"]}
    parameters["factor_output"]={"enum":["estimates","bivariate_associations","observation","excluded_features","unstable_features","vif","unit_observation","time_observation","effective_n"]}
    parameters["decomposition_aggregation"]={"enum":["sum","mean"]}
    parameters["decomposition_output"]={"enum":["decomposition","total_change","total_change_pct","period_a","period_b","comparability","daily_normalized","observation"]}
    parameters["preview_n"]={"type":"integer","minimum":1,"maximum":50}
    parameters["preview_output"]={"enum":["data","observation"]}
    parameters["topn_output"]={"enum":["records","observation","n"]}
    parameters["segmentation_output"]={"enum":["clusters","observation","requested_n_clusters","n_clusters","total_samples"]}
    parameters["source_unit_columns"]={"type":"object","minProperties":1,"maxProperties":32,
        "description":"Explicit original metric-to-unit-column declaration, e.g. amount:currency. Host checks current source cells; no inferred currency or conversion.",
        "propertyNames":_bounded_text(),"additionalProperties":_bounded_text()}
    parameters["formula_unit_columns"]={"type":"object","minProperties":1,"maxProperties":32,"propertyNames":_bounded_text(),
        "description":"Explicit numerator/denominator original unit columns for the same ratio_of_sums formula;equal complete current labels cancel only,without conversion.",
        "additionalProperties":{"type":"object","required":["numerator","denominator"],"additionalProperties":False,
            "properties":{"numerator":_bounded_text(),"denominator":_bounded_text()}}}
    parameters["filters"]={"type":"object"}
    parameters["scenario_points"]={"type":"array","maxItems":16,"uniqueItems":True,"items":{"type":"number","exclusiveMinimum":0}}
    schema={"type":"object","additionalProperties":False,
        "required":(["datasets"] if required and not operation else [])+(["quantity"] if measurement else [])+(["operation"] if operation else []),
        "properties":{"operation":{"type":"object","additionalProperties":False,"required":["action","arguments"],"properties":{"action":{"type":"string","enum":sorted(OPERATION_TOOLS)},"arguments":{"type":"object","maxProperties":32}}},"datasets":deepcopy(names),"metrics":deepcopy(names),"hypothesis_ids":deepcopy(names),
            "quantity":{"type":"string","enum":sorted(QUANTITIES)},
            "parameters":{"type":"object","additionalProperties":False,"properties":parameters}}}
    if operation is False:schema["properties"].pop("operation")
    catalog={"required":["parameters"],"properties":{"parameters":{"required":["catalog_scope"]+(["catalog_output"] if required else [])}}}
    if metadata is False or measurement or operation:
        schema["properties"]["parameters"]["properties"].pop("catalog_scope")
        schema["properties"]["parameters"]["properties"].pop("file_scope")
    else:
        file_condition={"required":["parameters"],"properties":{"parameters":{"required":["file_scope"]}}}
        file_declaration={"required":["parameters"],"properties":{"parameters":{"required":["file_scope","file_output"],"oneOf":[
            {"required":["file_path","file_offset"],"properties":{"file_output":{"const":"content"}},"not":{"required":["file_pattern"]}},
            {"required":["file_pattern"],"properties":{"file_output":{"const":"entries"}},"not":{"anyOf":[{"required":[k]} for k in ("file_path","file_offset","file_limit","file_max_chars","file_sha256")]}}
        ]}},"not":{"anyOf":[{"required":["metrics"]},{"required":["parameters"],"properties":{"parameters":{"required":["catalog_scope"]}}}]}}
        file_declaration["properties"].update(datasets={"maxItems":0},quantity={"const":"value"})
        ordinary_condition={"anyOf":[catalog,file_condition]}
        schema["properties"]["datasets"]["minItems"]=0
        schema["allOf"]=[{"if":ordinary_condition,"then":{},"else":{"properties":{"datasets":{"minItems":1}}}}]
        if required:
            schema["required"]=[k for k in schema["required"] if k!="datasets"]
            schema["allOf"].append({"if":ordinary_condition,"then":{},"else":{"required":["datasets"]}})
        schema["allOf"].append({"if":{"required":["parameters"],"properties":{"parameters":{"required":["catalog_scope"]}}},"then":catalog})
        schema["allOf"].append({"if":file_condition,"then":file_declaration})
        schema["allOf"].append({"if":{"required":["parameters"],"properties":{"parameters":{"required":["catalog_output"],"properties":{"catalog_output":{"enum":["skills","mcp_servers","mcp_health"]}}}}},
            "then":{"properties":{"datasets":{"maxItems":0},"quantity":{"const":"value"}},"not":{"required":["metrics"]}}})
    schema.setdefault("allOf",[]).append({
        "if":{"required":["parameters"],"properties":{"parameters":{"required":["source_unit_columns"]}}},
        "then":{"required":["metrics"],"properties":{"quantity":{"not":{"enum":["rows","count","calendar_days"]}}}}})
    schema["allOf"].append({"if":{"required":["parameters"],"properties":{"parameters":{"required":["formula_unit_columns"]}}},
        "then":{"required":["metrics"],"properties":{"parameters":{"required":["comparison_formulas"]},"quantity":{"not":{"enum":["rows","count","calendar_days"]}}}}})
    return schema


def is_catalog_scope(value):
    parameters=value.get("parameters",{}) if isinstance(value,dict) else {}
    return parameters.get("catalog_scope")=="current_visible" and parameters.get("catalog_output") in {"datasets","transform_history","skills","mcp_servers","mcp_health"}


def is_file_scope(value):
    p=value.get("parameters",{}) if isinstance(value,dict) else {}
    return p.get("file_scope")=="current_readable" and p.get("file_output") in {"content","entries"}


def validate_business_scope(value, *, required=False, measurement=False, operation=None, metadata=None):
    from jsonschema import Draft7Validator
    errors=list(Draft7Validator(business_scope_schema(required=required,measurement=measurement,operation=operation,metadata=metadata)).iter_errors(value))
    if errors:
        error=errors[0]
        code="business_quantity" if list(error.path)==["quantity"] else "business_parameters" if list(error.path)[:1]==["parameters"] else "business_scope"
        raise ContractError(code, "/".join(map(str,error.path))+": "+error.message, path=list(error.path))
    units=value.get("parameters",{}).get("source_unit_columns")
    if units and (not set(units).issubset(value.get("metrics",[])) or value.get("quantity") in {"rows","count","calendar_days"}):
        raise ContractError("source_unit_scope", "源单位映射必须属于当前明确度量，不能授予行数/记录数/日数币种。")
    params=value.get("parameters",{});formula_units=params.get("formula_unit_columns",{})
    if formula_units and (not set(formula_units).issubset(value.get("metrics",[]))
            or value.get("quantity") in {"rows","count","calendar_days"} or set(formula_units)&set(units or {})
            or any(params.get("comparison_formulas",{}).get(m,{}).get("operator")!="ratio_of_sums" for m in formula_units)):
        raise ContractError("source_unit_scope", "公式单位必须显式绑定同一ratio_of_sums的两端，不能与输出单列单位重叠。")
    value=deepcopy(value)
    if "operation" in value:
        from data_agent.agent.operation_effects import operation_spec
        value["operation"]=operation_spec(value["operation"]["action"],value["operation"]["arguments"])
    encode(value)
    return value


def _kind(claim):
    target=claim.get("target",{}); tool=target.get("tool"); path=claim["basis_refs"][0]["result_path"]
    if "business_product" in target:
        return target.get("business_product",{}).get("kind")
    key=path[0]; value=claim["value"]
    if not target.get("deliverable",True): return None
    if claim.get("derivation",{}).get("operator")=="hypothesis_relation": return "hypothesis"
    if tool=="analyze_time_series": return "series" if key in {"trend","statistics","metrics","change_points","seasonality","aligned_rows"} and len(path)==1 else "measurement" if not isinstance(value,(dict,list)) else None
    if isinstance(value,(dict,list)): return "table"
    return "measurement"


def catalogue(claims, artifacts=(), effects=(), *, state=None, reuse=(), unchanged=()):
    """Only callers that resolved native proofs may supply these objects."""
    from data_agent.agent.context import get_current_context
    ctx=get_current_context()
    owner = state if state is not None else getattr(ctx, "analysis_state", None)
    receipts={r["id"]:r for r in getattr(owner,"tool_receipts",[]) if r.get("id")}
    def producing_ids(ids):
        return sorted({d for rid in ids for d in receipts.get(rid,{}).get("required_delivery_ids",[])})
    rows = []
    reused = {row['id']: row for row in reuse if row['id'] in unchanged}
    for claim in claims:
        if claim['id'] in reused:
            rows.append(reused[claim['id']])
            continue
        kind=_kind(claim)
        if kind is None: continue
        target=claim.get("target",{}); path=claim["basis_refs"][0]["result_path"]
        from data_agent.agent.publication.source_scope import validate_filter_source_scope
        filter_scope = validate_filter_source_scope(claim)
        product=target.get("business_product")
        parameters=product["parameters"] if product and product.get("kind") else target.get("parameters",{})
        identities={n:i for proof in claim["basis_refs"] for n,i in proof["data_identities"].items()}
        metrics={target["metric"]} if target.get("metric") else set()
        value=claim["value"]
        if product: metrics=set(product.get("metrics",[]))
        if not product and isinstance(value,list) and value and all(isinstance(r,dict) for r in value):
            metrics.update(set.intersection(*(set(r) for r in value)))
        if not product and isinstance(value,dict): metrics.update(k for k,v in value.items() if not isinstance(v,(dict,list)))
        quantity=product.get("quantity") if product else target.get("statistic")
        if quantity in {"accounting_net","business_sum","hypothesis_status"}: quantity="value"
        if claim.get("derivation",{}).get("operator")=="inclusive_calendar_days": quantity="calendar_days"
        if quantity is None:
            quantity={"diff":"difference","change_pct":"relative_change","day_count":"calendar_days", "row_count":"rows", "rows":"rows"}.get(path[-1],"value")
            if "exact_aggregates" in path and path[-1] in {"period_a","period_b","a","b"}: quantity="sum"
        declared=producing_ids(p["receipt_id"] for p in claim["basis_refs"])
        derivation=claim.get("derivation",{})
        if kind=="hypothesis" and ctx is not None and derivation.get("plan_id")== (ctx.analysis_state.analysis_plan or {}).get("id"):
            declared=sorted(set(declared) | {d["id"] for r in ctx.analysis_state.answer_requirements if r.get("lifecycle_status")=="active"
                and (not derivation.get('business_requirement_id') or r.get('business_requirement_id')==derivation['business_requirement_id'])
                for d in r.get("necessary_deliveries",[]) if d["kind"]=="hypothesis"})
        members=[claim["id"]]
        if target.get("tool")=="curve_fitting" and path==["points"]:
            members.extend(c["id"] for c in claims if c["id"]!=claim["id"] and c["basis_refs"][0]["receipt_id"]==claim["basis_refs"][0]["receipt_id"] and c["basis_refs"][0]["result_path"][:1]==["points"])
        rows.append({"id":claim["id"],"kind":kind,"claim_ids":members,"artifact_ids":[],
            "catalog_binding":deepcopy(claim["basis_refs"][0].get("catalog_binding")),
            "file_binding":deepcopy(claim["basis_refs"][0].get("file_binding")),
            "skills_binding":deepcopy(claim["basis_refs"][0].get("skills_binding")),
            "mcp_binding":deepcopy(claim["basis_refs"][0].get("mcp_binding")),
            "data_identities":deepcopy(identities),"metrics":sorted(metrics),"quantity":quantity,
            "subject_data_identities":deepcopy(target.get("subject_data_identities")),
            "source_scope":deepcopy(filter_scope),
            "parameters":deepcopy(parameters) if product else {k:deepcopy(v) for k,v in parameters.items() if k in BUSINESS_PARAMETERS},
            "hypothesis_ids":[target["hypothesis_id"]] if target.get("hypothesis_id") else [],
            "receipt_ids":list(dict.fromkeys(p["receipt_id"] for p in claim["basis_refs"])),
            "completion_gap":deepcopy(target.get("completion_gap")), "source_message_ref":target.get("source_message_ref"), "declared_delivery_ids":declared,
            "requires_execution_binding":any(p["tool_name"]=="run_python" for p in claim["basis_refs"])})
    for effect in effects:
        if effect['id'] in reused:
            rows.append(reused[effect['id']])
            continue
        rows.append({"id":effect["id"],"kind":"operation","claim_ids":[],"artifact_ids":[],"effect_ids":[effect["id"]],
            "operation":{"action":effect["action"],"arguments":deepcopy(effect["arguments"])},
            "data_identities":deepcopy(effect["before"].get("source_data_identities",{})),"metrics":[],"quantity":None,"parameters":{},
            "hypothesis_ids":[],"receipt_ids":[effect["receipt_id"]],"completion_gap":deepcopy(effect.get("completion_gap")),"declared_delivery_ids":producing_ids([effect["receipt_id"]])})
    for artifact in artifacts:
        if artifact['id'] in reused:
            rows.append(reused[artifact['id']])
            continue
        target=artifact.get("target",{})
        if not target.get("data_identities") or not target.get("receipt_id"): continue
        params=target.get("parameters",{})
        metrics=[params[k] for k in ("x","y","x_col","y_col","value_col","column") if isinstance(params.get(k),str) and params[k]]
        rows.append({"id":artifact["id"],"kind":"chart" if target.get("tool") in {"create_chart","plot_chart"} or artifact["type"] in {"chart","plot"} else "artifact",
            "claim_ids":[],"artifact_ids":[artifact["id"]],"data_identities":deepcopy(target["data_identities"]),
            "metrics":sorted(set(metrics)),"quantity":None,"parameters":{k:deepcopy(v) for k,v in params.items() if k in BUSINESS_PARAMETERS},
            "hypothesis_ids":[],"receipt_ids":[target["receipt_id"]],"completion_gap":deepcopy(chart_publication_gap(artifact) or target.get("completion_gap")),"declared_delivery_ids":producing_ids([target["receipt_id"]])})
    if len({r["id"] for r in rows})!=len(rows): raise ContractError("catalogue_identity", "交付目录身份重复。")
    return rows


def product_admissions(requirements, available):
    """Project offered, explicitly selectable and default products together."""
    requirements = list(requirements)
    active = [req for req in requirements if not req['withdrawn'] and not req.get('answer_constraint')]
    withdrawn_only = {cid for req in requirements if req['withdrawn'] for cid in req['claim_ids']} - {
        cid for req in active for cid in req['claim_ids']}
    admissions = {}
    for req in active:
        carried = prior_delivery_products(req)
        display = req.get('display_product_refs')
        for kind, products in available.items():
            key = kind + '_ids'
            prior = carried.get(kind, ())
            declared = req.get(key, []) + req.get('product_' + key, [])
            declared_set = set(declared)
            formal = declared_set.union(prior)
            required = set(req.get(key, [])).union(req.get('direct_product_refs', ()), prior)
            if kind in {'claim', 'artifact'} and req.get('request_root') and display is not None:
                direct = set(req.get('direct_product_refs', ())).union(prior)
            else:
                direct = required
            for ref in dict.fromkeys([*declared, *prior, *sorted(required - formal)]):
                if ref not in products:
                    continue
                roles = admissions.setdefault((kind, ref), {}).setdefault(req['id'], set())
                if ref in declared_set:
                    roles.add('declared')
                displayed = display is None or ref in display
                if kind != 'effect' and not displayed and ref not in prior:
                    continue
                if kind == 'claim':
                    owner_req = req if ref in declared_set else None
                    if not claim_is_result_product(products[ref], owner_req):
                        continue
                    if owner_req is not None and displayed:
                        roles.add('inline')
                if kind == 'artifact' and chart_publication_gap(products[ref]):
                    continue
                offered = kind != 'claim' or ref not in withdrawn_only
                selectable = ref in formal and (kind != 'claim' or ref in declared_set)
                if offered:
                    roles.add('candidate')
                if selectable:
                    roles.add('selected')
                    if offered and ref in direct and ref not in prior:
                        roles.add('default')
    return admissions


def chart_publication_gap(artifact):
    """Exact producer grade, never a title, model verdict or file existence.

    Exploratory artifacts remain in the workbench/history. Missing historical
    grade grants no new formal delivery, including through fallback/readback.
    """
    target = artifact.get('target', {})
    if target.get('tool') != 'create_chart' and artifact.get('type') not in {'chart', 'plot'}:
        return None
    if target.get('chart_binding', {}).get('publication_level') == 'result_bound':
        return target.get('completion_gap')
    return {'status':'evidence_insufficient', 'reason':'该图仅为探索级或缺少可核的正式证据绑定，不能作为正式图表交付。'}


def matches_withdrawn_scope(business, row, *, include_request_withdrawals=False, declared=False):
    expected = business.get('source_data_identities', {})
    delivery_id = next(iter(row['declared_delivery_ids']), '') if declared else ''
    return any(matches({'id': delivery_id, 'kind': row['kind'], 'scope': change['scope']},
                       row, expected, explicit=True)
               for change in business.get('business_changes', ())
               if change.get('operation') == 'withdraw' and change.get('scope')
               and (include_request_withdrawals or not change.get('source_request')))


def formal_product_owners(admissions, *, selected=None, retained=None):
    """Project products eligible for formal presentation under the current owners.

    A model can select an eligible optional product. The same projection, with
    no selections, determines what the host can publish independently.
    """
    if retained is not None:
        return {key: eligible for key, owners in retained.items() if (eligible := [
            rid for rid in admissions.get(key, {}) if rid in owners and
            ('default' in (roles := admissions[key][rid]) or {'candidate', 'selected', 'declared'} <= roles)])}
    selected = selected or {}
    return {key: eligible for key, owners in admissions.items()
            if (eligible := [rid for rid, roles in owners.items()
                             if 'default' in roles
                             or ('selected' in roles and rid in selected.get(key, ()))])}


def subject_row(delivery, row, expected):
    """One fact, either its actual child or its verified parent-window subject."""
    proof = row.get('source_scope')
    if not isinstance(proof, dict) or proof.get('schema') != 'native_filter_scope.v1':
        return row
    sources = delivery.get('scope', {}).get('datasets', [])
    parent, child = proof['source_dataset'], proof['child_dataset']
    if sources == [child] and expected.get(child) == proof['child_data_identity']:
        projected = deepcopy(row)
        projected['subject_data_identities'] = {child: deepcopy(proof['child_data_identity'])}
        projected['parameters'] = {k: deepcopy(v) for k, v in row['parameters'].items()
                                   if k not in {'start_date', 'end_date', 'filters'}}
        return projected
    if sources == [parent] and expected.get(parent) == proof['source_data_identity']:
        projected = deepcopy(row)
        projected['subject_data_identities'] = {parent: deepcopy(proof['source_data_identity'])}
        projected['parameters'].update(deepcopy(proof['parameters']))
        return projected
    return row


def matches(delivery, row, expected, *, explicit=False):
    if delivery["kind"]!=row["kind"]: return False
    if delivery["id"] not in row["declared_delivery_ids"] and (not explicit or row.get("requires_execution_binding") or delivery["kind"] == "operation"):
        return False
    row = subject_row(delivery, row, expected)
    scope=delivery["scope"]
    if delivery["kind"]=="operation" and scope.get("operation")!=row.get("operation"):return False
    if not set(scope.get("metrics",[])).issubset(row["metrics"]): return False
    if "quantity" in scope and scope["quantity"]!=row["quantity"]: return False
    if not set(scope.get("hypothesis_ids",[])).issubset(row["hypothesis_ids"]): return False
    if any(row["parameters"].get(k)!=v for k,v in scope.get("parameters",{}).items()): return False
    # A bounded observation cannot complete an unbounded original quantity.
    # Producer choice may change; its real window/filter cannot disappear.
    for key in ('period_a', 'period_b', 'start_date', 'end_date', 'filters'):
        actual_range = row['parameters'].get(key)
        if actual_range not in (None, '', [], {}) and key not in scope.get('parameters', {}):
            return False
    if is_file_scope(scope):
        return delivery["kind"]=="table" and isinstance(row.get("file_binding"),dict) and not row["data_identities"] and not scope.get("datasets")
    if is_catalog_scope(scope) and scope["parameters"]["catalog_output"] in {"mcp_servers","mcp_health"}:
        return delivery["kind"]=="table" and isinstance(row.get("mcp_binding"),dict) and not row["data_identities"] and not scope.get("datasets")
    if is_catalog_scope(scope) and scope["parameters"]["catalog_output"]=="skills":
        return delivery["kind"]=="table" and isinstance(row.get("skills_binding"),dict) and not row["data_identities"] and not scope.get("datasets")
    if is_catalog_scope(scope):
        return delivery["kind"]=="table" and isinstance(row.get("catalog_binding"),dict) and row["parameters"].get("catalog_scope")=="current_visible" and all(row["data_identities"].get(n)==expected.get(n) and n in expected for n in scope.get("datasets",[]))
    sources=scope.get("datasets",[])
    if any(n not in expected for n in sources): return False
    subject = row.get("subject_data_identities")
    if subject is not None and (set(subject) != set(sources) or any(subject[n] != expected[n] for n in sources)):
        return False
    actual=row["data_identities"]
    authorized_roots={encode(o) for n in sources for o in expected[n].get("source_origins",[])}
    for name in sources:
        identity=expected[name]
        if not any(current==identity or (identity.get("version_id") in current.get("ancestor_version_ids",[])
                and bool(identity.get("source_origins"))
                and {encode(o) for o in identity["source_origins"]}.issubset({encode(o) for o in current.get("source_origins",[])}))
                for current in actual.values()): return False
    # An actual extra source cannot borrow one authorized anchor. Derived
    # sources need replayable host ancestry; generated file names grant nothing.
    if any(name not in sources and (not i.get("source_origins")
            or not {encode(o) for o in i["source_origins"]}.issubset(authorized_roots)
            or not any(i.get("version_id")==expected[n].get("version_id") or expected[n].get("version_id") in i.get("ancestor_version_ids",[])
                or subject is not None and i.get("version_id") in expected[n].get("ancestor_version_ids",[]) for n in sources))
           for name,i in actual.items()): return False
    return True


def _bound_chart_failure_targets(context, binding, arguments):
    """Resolve a failed attempt only to its current predeclared chart deliveries."""
    if context is None or not isinstance(binding, dict): return []
    producer = binding.get("producer_binding", {})
    if producer != {"session_id":context.session_id,"tool_name":"create_chart","arguments":arguments}: return []
    state=context.analysis_state; plan=state.analysis_plan or {}
    if not binding.get("plan_id") or binding["plan_id"]!=plan.get("id") or binding.get("plan_sha256")!=plan.get("plan_sha256"): return []
    step=next((s for s in plan.get("method_plan",[]) if s["step_id"]==binding.get("step_id")),None)
    if step is None or set(binding.get("requirement_ids",[]))!=set(step.get("requirement_ids",[])) or set(binding.get("required_delivery_ids",[]))!={d["id"] for d in step.get("required_deliveries",[])}: return []
    identities=binding.get("input_data_identities",{})
    if not identities or any(context.workspace.get_data_identity(n)!=i for n,i in identities.items()): return []
    targets=[]
    for req in state.answer_requirements:
        if req.get("lifecycle_status")!="active" or req["id"] not in binding["requirement_ids"]: continue
        for delivery in req.get("necessary_deliveries",[]):
            scope=delivery["scope"];names=scope.get("datasets",[])
            if (delivery["id"] not in binding["required_delivery_ids"] or delivery["kind"]!="chart"
                    or set(names)!={arguments.get("data")} or any(req.get("source_data_identities",{}).get(n)!=identities.get(n) for n in names)
                    or any(arguments.get(k)!=v for k,v in scope.get("parameters",{}).items())): continue
            targets.append((req,delivery))
    return targets


def record_chart_delivery_failure(context, binding, arguments, structured_data, *, is_error):
    """Annotate the existing goal, without a positive receipt or another ledger."""
    targets=_bound_chart_failure_targets(context,binding,arguments)
    if not targets:return
    state=context.analysis_state;before=deepcopy(state.answer_requirements)
    failure=structured_data if isinstance(structured_data,dict) else {}
    typed=(is_error and failure.get("error_type")=="chart_validation" and isinstance(failure.get("error_code"),str)
           and bool(failure["error_code"]) and isinstance(failure.get("error"),str) and bool(failure["error"]))
    for req,delivery in targets:
        if typed:
            req.setdefault("source_binding",{}).setdefault("delivery_failures",{})[delivery["id"]]={
                "tool_name":"create_chart","code":failure["error_code"],"reason":failure["error"],
                "execution_binding":deepcopy(binding),"arguments":deepcopy(arguments)}
        elif not is_error:
            req.get("source_binding",{}).get("delivery_failures",{}).pop(delivery["id"],None)
    if state.answer_requirements!=before:
        try:state.save()
        except BaseException:
            state.answer_requirements=before
            raise


def delivery_receipt_signature(receipt):
    """Identify a proven execution by its effective arguments and result."""
    from .contracts import encode
    from data_agent.tools.registry import registry

    if not receipt.get('structured_result_sha256'):
        return receipt.get('id')
    tool = registry.get(receipt.get('tool_name'))
    arguments = receipt.get('arguments')
    if tool is not None and isinstance(arguments, dict) and not tool.argument_errors(arguments):
        arguments = tool.effective_arguments(arguments)
    return encode([receipt.get('tool_name'), arguments, receipt.get('data_identities'),
                   receipt['structured_result_sha256']])


def delivery_candidates(rows, receipts):
    """Keep one producing group for each proven result and its exact inputs."""
    from .contracts import encode

    groups = {}
    for row in rows:
        group = tuple(sorted(row['receipt_ids']))
        groups.setdefault(group, []).append(row)
    distinct = {}
    for group, members in groups.items():
        # Charts and operation effects retain their physical identities.
        if any(row['artifact_ids'] or row.get('effect_ids') for row in members):
            distinct[group] = members
            continue
        proofs = [delivery_receipt_signature(receipts[rid]) if rid in receipts else rid for rid in group]
        scopes = [encode({key: row.get(key) for key in
            ('kind', 'quantity', 'metrics', 'data_identities', 'parameters', 'source_scope')})
                  for row in members]
        distinct.setdefault((tuple(sorted(proofs)), tuple(sorted(scopes))), members)
    return list(distinct.values())


def project_deliveries(requirements, claims, artifacts=(), *, effects=(), product_gaps=(),
                       state=None, _trust_read_proof=None, rows=None, amendment_ownership=None):
    if rows is None:
        rows = catalogue(claims, artifacts, effects, state=state)
    result = {}
    trust_options = {"read_proof": _trust_read_proof} if _trust_read_proof is not None else {}
    from data_agent.agent.context import get_current_context
    ctx=get_current_context()
    owner=state if state is not None else getattr(ctx,'analysis_state',None)
    receipts={r['id']:r for r in getattr(owner,'tool_receipts',[])}
    amendment_ownership = amendment_ownership or {}
    business_receipts = {}
    paths = {c['id']: c['basis_refs'][0]['result_path'] for c in claims}
    explicit_ids = {c['id'] for c in claims if c.get('target', {}).get('business_product', {}).get('kind')}
    def current_receipts(business):
        if business not in business_receipts:
            from data_agent.agent.request_requirements import business_receipt_current
            business_receipts[business] = {rid for rid, receipt in receipts.items()
                if business_receipt_current(owner, receipt, business_id=business)}
        return business_receipts[business]

    for req in requirements:
        if req.get("lifecycle_status")!="active": continue
        expected=req.get("source_data_identities",{})
        scope_owned=set()
        if req.get('confirmed_necessary_scope') and req.get('business_requirement_id'):
            scope_owned = current_receipts(req['business_requirement_id'])
        for delivery in req.get("necessary_deliveries",[]):
            if delivery['kind'] in OPEN_KINDS:
                continue
            delivery_scope_owned=scope_owned
            need = delivery['id']
            if req.get('request_root') and not req.get('confirmed_necessary_scope'):
                proof=amendment_ownership.get((req['id'],need))
                if (proof is not None and proof['delivery']==delivery
                        and proof['business_requirement_id']==req['business_requirement_id']
                        and all(req.get(k)==v for k,v in proof['request_source'].items())
                        and proof['source_data_identities']=={n:expected.get(n)
                            for n in delivery['scope']['datasets']}):
                    delivery_scope_owned = current_receipts(proof['business_requirement_id'])
            candidates = [r for r in rows if matches(delivery, r, expected,
                explicit=bool(r['receipt_ids']) and set(r['receipt_ids']).issubset(delivery_scope_owned))
                and (not r.get('source_message_ref') or r['source_message_ref'] == req['source_message_ref'])]
            from data_agent.agent.artifact_refs import trust_delivery_gap
            trust_gap = trust_delivery_gap(ctx.analysis_state, delivery, **trust_options) if ctx else None
            # Whole products cover their internal cells; retain a specific
            # child only when its business type/scope excludes the parent.
            candidates=[r for r in candidates if not any(other["id"]!=r["id"] and other["receipt_ids"]==r["receipt_ids"]
                and other["id"] in paths and r["id"] in paths and len(paths[other["id"]])<len(paths[r["id"]])
                and paths[r["id"]][:len(paths[other["id"]])]==paths[other["id"]] for other in candidates)]
            if trust_gap:
                candidates = []
            successful = [row for row in candidates if not row['completion_gap']]
            gaps = [] if successful else [row['completion_gap'] for row in candidates if row['completion_gap']]
            if trust_gap:
                gaps.append(trust_gap)
            if delivery["kind"]=="hypothesis":
                scope=delivery["scope"]
                missing=[g for g in product_gaps if g.get("hypothesis_id") and g.get("dataset") in scope["datasets"] and (not scope.get("hypothesis_ids") or g["hypothesis_id"] in scope["hypothesis_ids"])]
                gaps.extend({"status":"evidence_insufficient","reason":g["hypothesis_id"]+"："+g["reason"]} for g in missing)
            associated={r["id"] for r in receipts.values() if delivery["id"] in r.get("required_delivery_ids",[])}
            aliases={rid:{d['id'] for d in receipts[rid].get('execution_deliveries',[])
                if d.get('kind')==delivery['kind'] and d.get('scope')==delivery['scope']}
                for rid in delivery_scope_owned}
            associated.update(rid for rid, ids in aliases.items() if ids)
            def concerns_source(gap):
                receipt=receipts.get(gap.get("receipt_id"),{})
                sources=set(receipt.get("dataset_refs",[])) | set(receipt.get("data_identities",{}))
                versions={v for identity in receipt.get("data_identities",{}).values()
                          for v in [identity.get("version_id"),*identity.get("ancestor_version_ids",[])] if v}
                required=set(delivery["scope"].get("datasets",[]))
                return not required or bool(required & sources) or any(expected.get(n,{}).get("version_id") in versions for n in required)
            invalid=[g for g in product_gaps if not candidates and g.get("receipt_id") in associated
                and (not g.get("delivery_ids") or delivery["id"] in g["delivery_ids"]
                     or bool(set(g['delivery_ids']) & aliases.get(g.get('receipt_id'),set()))) and concerns_source(g)]
            gaps.extend({"status":"failed" if g.get("code")=="result_contract_mismatch" else "evidence_insufficient","reason":"产物核验 ["+g.get("code","receipt_unavailable")+"]："+g["reason"]} for g in invalid)
            incompatible=[r for r in rows if r["id"] in explicit_ids and r["kind"]==delivery["kind"]
                and delivery["id"] in r["declared_delivery_ids"]
                and set(delivery["scope"].get("metrics",[])).issubset(r["metrics"])
                and ("quantity" not in delivery["scope"] or delivery["scope"]["quantity"]==r["quantity"])]
            if not candidates and incompatible and not gaps:
                gaps.append({"status":"failed","reason":"product_scope_mismatch：实际产物的来源、指标、统计量或业务参数与声明不一致；不能要求用户补数据。"})
            if not candidates and not incompatible and not invalid and delivery["kind"]=="forecast":
                if ctx is not None and any(r.get("tool_name")=="forecast" and delivery["id"] in r.get("required_delivery_ids",[]) for r in ctx.analysis_state.tool_receipts):
                    gaps.append({"status":"evidence_insufficient","reason":"没有实际预测序列："+delivery["label"]+"。"})
            chart_failure=req.get("source_binding",{}).get("delivery_failures",{}).get(delivery["id"])
            if not candidates and isinstance(chart_failure,dict) and chart_failure.get("tool_name")=="create_chart":
                valid=_bound_chart_failure_targets(ctx,chart_failure.get("execution_binding"),chart_failure.get("arguments"))
                if any(r["id"]==req["id"] and d["id"]==delivery["id"] for r,d in valid):
                    gaps.append({"status":"failed","reason":"图表失败 ["+chart_failure["code"]+"]："+chart_failure["reason"]})
            failure=req.get("source_binding",{}).get("operation_failures",{}).get(delivery["id"])
            if (not candidates and delivery["kind"]=="operation" and isinstance(failure,dict)
                    and failure.get("operation")==delivery["scope"].get("operation")):
                gaps.append({"status":"failed","reason":"操作失败 ["+failure["code"]+"]："+failure["reason"]})
            if len(gaps)>1:gaps=[{"status":"failed" if any(g["status"]=="failed" for g in gaps) else "evidence_insufficient","reason":"；".join(dict.fromkeys(g["reason"] for g in gaps))}]
            # Distinct executions retain their identities. Their number is
            # presentation metadata, not another original completion duty.
            producer_groups = delivery_candidates(successful or candidates, receipts)
            candidates = [row for group in producer_groups for row in group]
            result[delivery["id"]]={"requirement_id":req["id"],"kind":delivery["kind"],"label":delivery["label"],
                "catalogue_ids":[r["id"] for r in candidates],
                "has_alternatives":len(producer_groups) > 1,
                "claim_ids":list(dict.fromkeys(c for r in candidates for c in r["claim_ids"])),
                "artifact_ids":list(dict.fromkeys(a for r in candidates for a in r["artifact_ids"])),
                "effect_ids":list(dict.fromkeys(e for r in candidates for e in r.get("effect_ids",[]))),
                "gap":dict(gaps[0],reason=delivery["label"]+"（"+", ".join(delivery["scope"].get("hypothesis_ids",[]))+"）："+gaps[0]["reason"]) if gaps else None if candidates else {"status":"not_computed","reason":"尚无当前同来源、指标、窗口和类型的交付："+delivery["label"]+"（"+", ".join(delivery["scope"].get("hypothesis_ids",delivery["scope"].get("datasets",[])))+"）。"}}
    return rows,result


def project_original_measurements(root, receipts, products, deliveries, gaps):
    """Match original unconfirmed measurements against the same receipt catalogue."""
    from data_agent.agent.request_requirements import analysis_obligation_sources, request_analysis_delivery_bindings, _confirmed_restriction_deliveries, _restricted, request_measurement_scope, _uncovered_measurement_spans

    bound, bindings = request_analysis_delivery_bindings(root)
    if not bound:
        return
    current = {r['id']:r for r in receipts if r.get('request_requirement_id') == root['id']
               and not r.get('exploration_only')}
    by_source = {name:[] for name in bound}
    for row in products:
        if (not row['receipt_ids'] or not all(rid in current for rid in row['receipt_ids'])
                or row['kind'] in {'hypothesis', 'operation'}):
            continue
        scope = row.get('source_scope')
        if scope and scope['producer_receipt_id'] not in current:
            continue
        subjects = row.get('subject_data_identities') or row['data_identities']
        if scope:
            subjects = {**subjects, scope['source_dataset']:scope['source_data_identity']}
        for name, identity in subjects.items():
            if name in bound and bound[name] == identity and (scope or any(
                    current[rid].get('data_identities', {}).get(name) == identity for rid in row['receipt_ids'])):
                by_source[name].append(row)
    pending, required, settled_scope_spans = [], [], set()
    incompatible, compatible = set(), set()
    for name, candidates in by_source.items():
        binding = bindings[name]
        for measure in binding['measurements'] or ([None] if not candidates else []):
            if measure is None:
                pending.append((name, None, False))
                continue
            scoped = _restricted(measure)
            opaque = 'unresolved_operand' in measure
            parameters = measure.get('parameters') if scoped else {}
            confirmed = {claim for need in _confirmed_restriction_deliveries(root, name, measure)
                         if need in deliveries and deliveries[need]['gap'] is None
                         for claim in deliveries[need]['claim_ids']} if parameters is None else set()
            delivery = None if parameters is None else {
                'id': '', 'kind': 'measurement', 'scope': request_measurement_scope(name, measure)}
            matched_rows = []
            for row in candidates:
                if row.get('completion_gap') or row['kind']!='measurement':
                    continue
                if not opaque and (row['quantity']!=measure['quantity'] or row['metrics']!=measure['metrics']):
                    continue
                refs = row['claim_ids']
                if (delivery is not None and (scoped or not row['source_scope'])
                        and matches(delivery, row, {name: bound[name]}, explicit=True)
                        or refs and set(refs) <= confirmed):
                    matched_rows.append(row)
                    compatible.update(refs)
                elif scoped:
                    incompatible.update(refs)
            groups = delivery_candidates(matched_rows, current)
            if len(groups) == 1:
                required.extend(sorted({ref for row in groups[0] for ref in row['claim_ids']}))
                settled_scope_spans.update(measure.get('unverified_scope', ()))
            else:
                pending.append((name, measure, len(groups) > 1))
    failed = {name for gap in gaps if gap.get('code') == 'source_trust' and gap.get('receipt_id') in current
              for name in gap.get('datasets', ())}
    missing, labels, ambiguous = [], [], []
    for index, (name, measure, alternatives) in enumerate(pending):
        day = measure.get('day') if measure else None
        if measure is None:
            labels.append(bindings[name]['filename'])
        else:
            metric = '测量描述待核' if 'unresolved_operand' in measure else (
                '记录数' if measure['quantity'] == 'rows' else
                '、'.join(measure['metrics']) + (' 均值' if measure['quantity'] == 'mean' else ' 合计'))
            (ambiguous if alternatives else labels).append(
                bindings[name]['filename'] + ' 的 ' + metric + (f'（仅 {day}）' if day else ''))
        missing.append({'id': root['id']+'-local-'+str(index), 'kind':'measurement', 'datasets':[name],
            'metrics':measure['metrics'] if measure else [], 'quantity':measure['quantity'] if measure else None,
            'status':'evidence_insufficient' if alternatives or measure is None and name in failed else 'not_computed',
            'hypothesis_ids':[], **({'day':day} if day else {}),
            **({'measurement_unverified':True} if measure and 'unresolved_operand' in measure and not measure['quantity'] else {}),
            **({'restriction_unverified':True} if measure and not day and
               (measure.get('restriction') or measure.get('unverified_scope') or measure.get('unresolved_operand')) else {}),
            **({'restriction_text': measure['restriction']} if measure and not day and measure.get('restriction')
               and measure['restriction'] in root['original_text'] else {})})
    # Only original local measurements contribute unresolved qualifiers to audit.
    measures = [m for binding in bindings.values() for m in binding['measurements']] if analysis_obligation_sources(root) else []
    uncovered = [span for span in _uncovered_measurement_spans(root, measures)
                 if span not in settled_scope_spans] if measures else []
    reason = ('尚无可核的同版计算结果：' + '、'.join(labels) + '。' if labels else '')
    if ambiguous:
        reason += '同一必要范围尚有多个有效候选：' + '、'.join(ambiguous) + '。'
    return {'claim_ids':list(dict.fromkeys(required)),
        'excluded_claims':incompatible - compatible, 'pending_deliveries':missing, 'uncovered_request_spans':uncovered,
        'gap': {'status': 'evidence_insufficient' if any(d['status'] == 'evidence_insufficient' for d in missing)
                else 'not_computed', 'reason':reason} if reason else None}


def project_original_comparisons(root, claims, rows, owned):
    """Select each verified comparison and its original two window counts."""
    from .contracts import digest
    from data_agent.agent.request_requirements import analysis_obligation_sources, request_analysis_delivery_bindings

    sources = analysis_obligation_sources(root)
    if not sources:
        return [], []
    _, bindings = request_analysis_delivery_bindings(root)
    duties = {name: binding['comparison'] for name,binding in bindings.items()
              if name in sources and 'comparison' in binding}
    if not duties:
        return [], []
    receipts = {rid: receipt for rid, (receipt, _) in owned.items()
                if receipt.get('request_requirement_id') == root['id'] and receipt['tool_name'] == 'compare_periods'}
    by_receipt = {}
    for claim in claims:
        basis = claim.get('basis_refs', ())
        if len(basis) == 1 and basis[0]['receipt_id'] in receipts and basis[0]['result_path'] in (
                ['period_a','rows'], ['period_b','rows']):
            by_receipt.setdefault(basis[0]['receipt_id'], {}).setdefault(basis[0]['result_path'][0], []).append(claim)
    supplied, missing = [], []
    for name, duty in duties.items():
        windows = [day + '~' + day for day in duty['dates']]
        candidates = []
        for row in rows:
            if (row['kind'] != 'table' or row.get('completion_gap') or len(row['receipt_ids']) != 1
                    or row['metrics'] != [duty['metric']] or row['data_identities'] != {name: sources[name]}):
                continue
            rid, = row['receipt_ids']
            params = row['parameters']
            counts = by_receipt.get(rid, {})
            if (rid in receipts and params.get('comparison_output') == 'comparison'
                    and params.get('comparison_date_col') == duty['date_column']
                    and [params.get('period_a'),params.get('period_b')] == windows
                    and not any(params.get(field) for field in ('comparison_dimensions','comparison_formulas','filters'))
                    and set(counts) == {'period_a','period_b'} and all(
                        len(group) == 1 and type(group[0]['value']) is int and not group[0]['target'].get('completion_gap')
                        for group in counts.values())):
                candidates.append(row)
        groups = delivery_candidates(candidates, receipts)
        if len(groups) == 1:
            # The formal comparison table renders the verified window counts
            # from the same receipt alongside its metrics.
            supplied.extend(ref for row in groups[0] for ref in row['claim_ids'])
        else:
            missing.append({'id': root['id'] + '-comparison-' + digest(name)[7:19],
                'kind': 'table', 'datasets': [name], 'metrics': [duty['metric']], 'quantity': None,
                'status': 'evidence_insufficient' if groups else 'not_computed', 'hypothesis_ids': []})
    return list(dict.fromkeys(supplied)), missing


def project_comparison_charts(root, artifacts, receipts):
    from data_agent.agent.context import get_current_context
    from data_agent.tools.visualization import comparison_chart_input
    from data_agent.agent.request_requirements import bound_comparison_charts, analysis_obligation_sources
    from .facts import read_chart_metadata

    duties = bound_comparison_charts(root)
    sources = analysis_obligation_sources(root)
    context = get_current_context()
    qualified = {}
    for artifact in artifacts:
        target = artifact.get('target', {})
        name = target.get('dataset')
        if (name not in duties or target.get('receipt_id') not in receipts
                or target.get('tool') != 'create_chart' or chart_publication_gap(artifact)
                or target.get('data_identities') != {name: sources[name]}):
            continue
        receipt, _ = receipts[target['receipt_id']]
        chart = target['chart_binding']
        try:
            if context is None:
                continue
            metadata, _ = read_chart_metadata(context.session_id, chart['metadata_ref'], chart['metadata_sha256'])
            producer = metadata.get('result_binding', {}).get('receipt_id')
        except (ValueError, TypeError, KeyError, OSError):
            continue
        if producer not in receipts:
            continue
        if comparison_chart_input(context, root, receipt['arguments'], producer_id=producer) is None:
            continue
        qualified.setdefault(name, []).append(artifact['id'])
    missing = [comparison_chart_gap(root['id'], name, 'evidence_insufficient' if name in qualified else 'not_computed')
               for name in duties if len(qualified.get(name, ())) != 1]
    if not duties and sources and any(row.get('comparison_chart', {}).get('scope_pending')
                                      for row in root['local_analysis_binding'].values()):
        gap = comparison_chart_gap(root['id'], '', 'evidence_insufficient')
        missing.append({**gap, 'datasets': sorted(sources)})
    return [refs[0] for refs in qualified.values() if len(refs) == 1], missing


def comparison_chart_gap(requirement_id, dataset, status):
    from .contracts import digest

    return {'id': requirement_id + '-chart-' + digest(dataset)[7:19], 'kind': 'chart', 'datasets': [dataset],
            'metrics': [], 'quantity': None, 'status': status, 'hypothesis_ids': []}


def claim_is_result_product(claim, requirement=None):
    """Pure product qualification after the original receipt/scope validation.

    A source reference alone is not a selected result. Keep the native product
    classification and the legacy scalar/table contract; never promote preview
    metadata, a non-deliverable target, or a different requirement's candidate.
    This function does not resolve proofs or grant execution permission.
    """
    if not isinstance(claim, dict):
        return False
    target = claim.get('target', {})
    if not isinstance(target, dict) or target.get('deliverable', True) is not True:
        return False
    if requirement is not None:
        if (requirement.get('withdrawn') or claim.get('id') not in
                requirement.get('claim_ids', []) + requirement.get('product_claim_ids', [])):
            return False
    if 'business_product' in target:
        from data_agent.agent.analysis_plan_contracts import DELIVERY_KINDS
        product = target['business_product']
        return isinstance(product, dict) and product.get('kind') in DELIVERY_KINDS
    # The legacy catalogue treats a verified scalar as a measurement, including
    # a public review view which intentionally omits its receipt proof graph.
    if not isinstance(claim.get('value'), (dict, list)):
        return True
    if target.get('tool') == 'analyze_time_series':
        proofs = claim.get('basis_refs', [])
        path = proofs[0].get('result_path', []) if proofs else []
        return len(path) == 1 and path[0] in {'trend', 'statistics', 'metrics', 'change_points', 'seasonality', 'aligned_rows'}
    return True
