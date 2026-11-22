from __future__ import annotations
from typing import Any
from data_agent.session.history import CanonicalHistorySnapshot

import hashlib
import json
from copy import deepcopy
from functools import lru_cache


DELIVERY_KINDS = frozenset({
    "measurement", "table", "series", "fit", "forecast", "scenario", "hypothesis",
    "chart", "artifact", "operation", "knowledge", "interpretation", "limitation", "conditional_action",
})


def _structure_schema_key():
    """Only structure inputs; no source, request, permission or verdict cache."""
    from data_agent.agent.operation_contracts import OPERATION_TOOLS
    return (frozenset(DELIVERY_KINDS),frozenset(OPERATION_TOOLS),frozenset(OPEN_KINDS),frozenset(QUANTITIES),
            json.dumps(CV_FOLDS_SCHEMA,sort_keys=True),_build_delivery_schema,business_spec_schema,
            business_scope_schema,_bounded_text,scope_resolution_schema,validate_producer_scope)



@lru_cache(maxsize=4)
def _structure_schemas(key):
    # Private templates are never returned by public schema APIs or factored
    # in place. Validators remain invocation-local and check every input.
    declaration = _build_delivery_schema()
    return declaration


def delivery_schema():
    # Public callers own a fresh tree. Copying a large cached tree was more
    # expensive than construction; only the private host path reuses templates.
    return _build_delivery_schema()


def _build_delivery_schema():
    declarations=[]
    for kind in sorted(DELIVERY_KINDS):
        declarations.append({"type":"object","additionalProperties":False,
            "required":["requirement_id","kind","label"],
            "properties":{"id":_bounded_text(),"requirement_id":_bounded_text(),
                "kind":{"const":kind},"label":_bounded_text(512),
                "scope":business_spec_schema(kind)},
            **({"required":["requirement_id","kind","label","scope"]} if kind not in OPEN_KINDS else {})})
    return {"oneOf":[{"type":"object","additionalProperties":False,"required":["id"],"properties":{"id":_bounded_text()}}]+declarations}


def normalize_delivery(delivery):
    """One identity/scope owner for requested deliveries and actual output declarations."""
    return _normalize_delivery(delivery, None)


def _normalize_delivery(delivery, declaration_schema, *, declaration_validator=None):
    from jsonschema import Draft7Validator
    from data_agent.agent.publication.contracts import ContractError
    if declaration_schema is None:
        declaration_schema = _structure_schemas(_structure_schema_key())
    if declaration_validator is None:
        declaration_validator = Draft7Validator(declaration_schema)
    errors=list(declaration_validator.iter_errors(delivery))
    if errors:raise ContractError('invalid_required_delivery','Delivery does not satisfy the published typed declaration contract.',path=list(errors[0].path))
    return _normalize_declared_delivery(delivery)


def _normalize_declared_delivery(delivery):
    # Only the adjacent schema-check owners call this private semantic tail.
    # No verdict is retained or accepted from a public/model argument.
    from data_agent.agent.publication.contracts import ContractError
    item={k:delivery[k] for k in ('requirement_id','kind','label')}
    try:
        item['scope']=validate_business_scope(delivery.get('scope',{}),required=item['kind'] not in OPEN_KINDS,
            measurement=item['kind']=='measurement',operation=item['kind']=='operation',metadata=item['kind']=='table')
    except (ValueError,TypeError) as exc:raise ContractError('invalid_delivery_scope',str(exc)) from exc
    if item['kind']=='operation':
        from data_agent.agent.operation_contracts import operation_sources
        op=item['scope']['operation']
        if set(item['scope'].get('datasets',[]))!=set(operation_sources(op['action'],op['arguments'])):
            raise ContractError('operation_scope','Operation must bind its exact dataset input, or no datasets for file/skill operations.')
    did='dl_'+hashlib.sha256(json.dumps(item,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()[:24]
    if delivery.get('id',did)!=did:
        raise ContractError('duplicate_or_invalid_delivery_id','Delivery identity must be host-derived and match the original producing dispatch.')
    return dict(item,id=did)










def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (int, float, bool)):
        return str(value)
    return ""


def _text_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [_text(item) for item in value if _text(item)]








def business_spec_schema(kind=None):
    """The plan's business record is also the public declaration and product scope.

    Windows, formulas and multi-source inputs use the existing typed parameters;
    no second single-dataset/all-observations grammar is maintained at admission.
    """
    if kind is None:
        return business_scope_schema(required=False)
    return business_scope_schema(required=kind not in OPEN_KINDS, measurement=kind == 'measurement',
                                 operation=True if kind == 'operation' else False,
                                 metadata=kind == 'table')


def business_spec_kind_constraints(kind):
    """Share parameter field declarations once in the public tagged record.

    This is schema factoring only. The original plan field declarations above
    still decide both SDK admission and runtime validation for every kind.
    """
    schema = business_spec_schema(kind)
    shared = business_spec_schema()
    params = schema['properties']['parameters']
    all_fields = business_spec_schema()['properties']['parameters']['properties']
    allowed = params.pop('properties')
    params.pop('additionalProperties')
    params['properties'] = {k: False for k in all_fields if k not in allowed}
    # The enclosing public business_spec already declares these identical
    # fields/rules. Keep only kind-specific constraints, never a second copy.
    schema.pop('additionalProperties')
    for key in set(shared['properties']) - set(schema['properties']):
        schema['properties'][key] = False
    for key in list(schema['properties']):
        if schema['properties'][key] == shared['properties'].get(key):
            del schema['properties'][key]
    if 'allOf' in schema:
        remaining = [rule for rule in schema['allOf'] if rule not in shared.get('allOf', [])]
        if remaining:
            schema['allOf'] = remaining
        else:
            schema.pop('allOf')
    return schema


from copy import deepcopy
from data_agent.agent.publication.contracts import ContractError, encode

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
    from data_agent.agent.operation_contracts import OPERATION_TOOLS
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
    parameters["catalog_output"]={"enum":["datasets","transform_history","skills"]}
    parameters["catalog_scope"]={"const":"current_visible"}
    from data_agent.agent.publication.source_scope import file_parameter_schema
    parameters.update(file_parameter_schema())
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
        schema["allOf"].append({"if":{"required":["parameters"],"properties":{"parameters":{"required":["catalog_output"],"properties":{"catalog_output":{"enum":["skills"]}}}}},
            "then":{"properties":{"datasets":{"maxItems":0},"quantity":{"const":"value"}},"not":{"required":["metrics"]}}})
    schema.setdefault("allOf",[]).append({
        "if":{"required":["parameters"],"properties":{"parameters":{"required":["source_unit_columns"]}}},
        "then":{"required":["metrics"],"properties":{"quantity":{"not":{"enum":["rows","count","calendar_days"]}}}}})
    schema["allOf"].append({"if":{"required":["parameters"],"properties":{"parameters":{"required":["formula_unit_columns"]}}},
        "then":{"required":["metrics"],"properties":{"parameters":{"required":["comparison_formulas"]},"quantity":{"not":{"enum":["rows","count","calendar_days"]}}}}})
    return schema

def is_catalog_scope(value):
    parameters=value.get("parameters",{}) if isinstance(value,dict) else {}
    return parameters.get("catalog_scope")=="current_visible" and parameters.get("catalog_output") in {"datasets","transform_history","skills"}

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
        from data_agent.agent.operation_contracts import operation_spec
        value["operation"]=operation_spec(value["operation"]["action"],value["operation"]["arguments"])
    encode(value)
    return value


def scope_resolution_schema():
    return {"type": "array", "minItems": 1, "maxItems": 32, "items": {
        "type": "object", "additionalProperties": False,
        "required": ["requirement_id", "requirement_revision", "proposal_sha256", "source_message_ref", "source_start", "source_end", "scope"],
        "properties": {"requirement_id": {"type": "string", "minLength": 1},
            "requirement_revision": {"type": "integer", "minimum": 0},
            "proposal_sha256": {"type": "string", "pattern": "^sha256:[0-9a-f]{64}$"},
            "source_message_ref": {"type": "string", "minLength": 1},
            "source_start": {"type": "integer", "minimum": 0}, "source_end": {"type": "integer", "minimum": 1},
            "scope": business_scope_schema(required=True)}}}


from data_agent.agent.publication.contracts import ContractError

def validate_producer_scope(contract, kind, scope):
    """Producer meaning used before execution and on its statistical products.

    No data read, normalization, aliases or inferred tool semantics. Unmigrated
    families retain their existing verifier and explicit migration status.
    """
    def reject(code, reason, field):
        raise ContractError(code, reason, path=['scope', field],
                            fault_scope='call', recoverability='correct_proposal')
    if kind in OPEN_KINDS or not contract:
        return
    if contract.get('kinds') and kind not in contract['kinds']:
        reject('business_kind', '所选生产者没有声明此类交付。', 'kind')
    statistics = contract.get('statistics')
    if statistics and kind == 'measurement':
        quantity = scope.get('quantity')
        if quantity not in statistics['dataset'] + statistics['column']:
            reject('business_quantity', '所选生产者没有声明此统计量。', 'quantity')
        expected = 0 if quantity in statistics['dataset'] else 1
        if len(scope.get('metrics', [])) != expected:
            reject('business_metric', '数据集统计量不绑定列；列统计量须逐项绑定一个真实列。', 'metrics')
        if len(scope.get('datasets', [])) != contract['dataset_count']:
            reject('business_source', '此生产者的单项产品只对应一个数据集。', 'datasets')
        if set(scope.get('parameters', {})) - set(contract['business_parameters']):
            reject('business_parameters', '交付声明含此生产者不支持的业务参数；不能静默忽略。', 'parameters')
    if kind == 'measurement' and contract.get('quantities') and scope.get('quantity') not in contract['quantities']:
        reject('business_quantity', '所选生产者没有声明此测量含义。', 'quantity')


DESCRIBE_FIELD_STATISTICS = ("missing_count", "missing_pct", "unique_values", "top_values")

DESCRIBE_NUMERIC_STATISTICS = ("sum", "mean", "std", "min", "25%", "50%", "75%", "max")

RESULT_FIELDS = {
    "list_skills": ("skills",),
    "read_file": ("content",),
    "list_files": ("entries",),
    "interpret_dataset": ("columns_classified","column_role_basis","grain_basis","theme_basis","date_observation","time_range","analysis_signals","data_shape","suggested_analyses","cross_dataset_hints"),
    "suggest_column_types": ("suggestions","observation"),
    "list_data": ("datasets", "transform_history"),
    "curve_fitting": ("points","fits","scenarios","sensitivity","effective_n","parameters","zero_value_semantics","claim_ceiling","status"),
    "derive_field": ("rows","preserved_columns"),
    "transform_data": ("rows","columns","measurement_records","operation","source_observation","resample_audit"),
    "run_python": ("result_data",),
    "analyze_time_series": ("data_points","statistics","trend","window_comparisons","change_points","autocorrelation","seasonality","date_range","observation"),
    "synthesize_time_series": ("aligned_data","aligned_rows","coverage","observation","missing_aligned_dates","source_identities"),
    "top_n": ("records","n","sort_by","ascending","parameters","observation"),
    "preview_data": ("data","rows","columns","shape"),
    "quick_profile": ("shape","columns","quality","grain","grain_hint","readiness","warnings","summary","column_diagnostics","suggested_next","suggested_analyses"),
    "assess_readiness": ("overall","findings","recommendations","rows","cols","column_diagnostics"),
    "detect_data_quality": ("issues","total_issues","summary"),
    "correlation_analysis": ("columns_analyzed","correlation_matrix","pairwise_counts","excluded_columns","high_correlations","method"),
    "distribution_analysis": ("columns",),
    "segmentation_analysis": ("clusters","requested_n_clusters","n_clusters","total_samples","observation","parameters","analysis_unit","status"),
    "cohort_analysis": ("cohorts","observation","age_axis","observation_window","analysis_unit","cohort_definition","right_censoring","final_month_incomplete","parameters","status"),
    "contribute_decomposition": ("decomposition","total_change","total_change_pct","period_a","period_b","comparability","daily_normalized","observation","parameters","status"),
    "funnel_analysis": ("steps","overall_conversion","biggest_drop","dimension_funnels","analysis_unit","temporal_order_verified","step_order","parameters","status"),
    "ab_test": ("groups","difference","test","method","design","analysis_unit","unit_aggregation","paired_sample_size","excluded_unpaired_units","contingency_table","wilcoxon_signed_rank","limitations"),
    "forecast": ("forecast","backtest","interval","observation","date_range"),
    "classification": ("metrics","feature_importance","method","n_classes","train_size","test_size","cv","validation","class_metrics","label_mapping","positive_class","confusion_matrix","coefficients_by_class"),
    "regression_analysis": ("metrics","coefficients","feature_importance","method","train_size","test_size","cv","validation"),
    "causal_analysis": ("did_effect","ci_95","standard_error","p_value","group_means","cell_counts","total_observations","assumptions","status","reason_code","method"),
    "shap_analysis": ("shap_importance","per_class_importance","aggregation","unexplained_classes","model_identity","model_type","target","n_observations","status","claim_ceiling"),
    "attribution_analysis": ("estimates","bivariate_associations","observation","excluded_features","unstable_features","vif","unit_observation","time_observation","effective_n"),
    "what_if_simulation": ("baseline","projected","impact","breakdown","optimal_changes","achieved_target","constraints","mode","target","goal_pct","status","baseline_total","gap","required_total_pct"),
}

MINIMAL_PRODUCT_CONTRACTS={
    "list_skills":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table"],"parameters":{}},
    "read_file":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table"],"parameters":{}},
    "list_files":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table"],"parameters":{}},
    "interpret_dataset":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table"],"parameters":{}},
    "suggest_column_types":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table"],"parameters":{}},
    "detect_data_quality":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table","measurement"],"parameters":{}},
    "preview_data":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table"],"parameters":{"n":"preview_n"}},
    "list_data":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table"],"parameters":{}},
    "analyze_time_series":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table","measurement"],"parameters":{"date_col":"time_series_date_col","value_col":"time_series_value_col"}},
    "attribution_analysis":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table","measurement"],"parameters":{"features":"factor_features","unit_col":"factor_unit_col","time_col":"factor_time_col"}},
    "contribute_decomposition":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table","measurement"],"parameters":{"dimension":"decomposition_dimension","agg_func":"decomposition_aggregation","date_col":"decomposition_date_col","period_a":"period_a","period_b":"period_b"}},
    "top_n":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table","measurement","operation"],"parameters":{"sort_by":"topn_sort_by","ascending":"topn_ascending","n":"topn_n","columns":"topn_columns"}},
    "segmentation_analysis":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table","measurement"],"parameters":{"features":"segmentation_features","n_clusters":"segmentation_n_clusters"}},
    "cohort_analysis":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table"],"parameters":{"user_col":"cohort_user_col","time_col":"cohort_time_col","event_col":"cohort_event_col"}},
    "funnel_analysis":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table","measurement"],"parameters":{"mode":"funnel_mode","steps":"funnel_steps","dimension":"funnel_dimension","window_hours":"funnel_window_hours"}},
    "what_if_simulation":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["scenario","measurement"],"parameters":{"mode":"simulation_mode","goal_pct":"goal_pct","constraints":"allocation_constraints"}},
    "classification":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["fit","measurement"],"parameters":{"requested_method":"classification_method","cv_folds":"cv_folds"}},
    "regression_analysis":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["fit","measurement"],"parameters":{"requested_method":"regression_method","cv_folds":"cv_folds"}},
    "shap_analysis":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table","measurement"],"parameters":{"model_identity.kind":"model_kind","aggregation":"shap_aggregation"}},
    "ab_test":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["measurement","table"],"parameters":{"requested_method":"ab_method","design":"ab_design","analysis_unit":"ab_unit","unit_aggregation":"unit_aggregation"}},
    "causal_analysis":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["measurement","table"],"parameters":{"method":"causal_method"}},
    "correlation_analysis":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table","measurement"],"parameters":{"method":"correlation_method"},"quantities":["value"]},
    "compare_periods":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["measurement","table"],"parameters":{"date_col":"comparison_date_col","dimensions":"comparison_dimensions","metric_formulas":"comparison_formulas","period_a":"period_a","period_b":"period_b"}},
    "quick_profile":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table"],"parameters":{"compact":"profile_compact"}},
    "assess_readiness":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table"],"parameters":{"intent":"readiness_intent"}},
    "describe_dataset":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["measurement"],"parameters":{},
        "statistics":{"dataset":["rows","calendar_days"],"column":list(DESCRIBE_FIELD_STATISTICS + DESCRIBE_NUMERIC_STATISTICS)},
        "business_parameters":["source_unit_columns"],"dataset_count":1},
    "distribution_analysis":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["measurement","table"],"parameters":{}},
    "forecast":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["forecast","table"],"parameters":{"periods":"forecast_periods","date_col":"forecast_date_col","method":"forecast_method"}},
    "synthesize_time_series":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["series","table","measurement"],"parameters":{"date_col":"synthesis_date_col","metrics":"synthesis_metrics"}},
    "curve_fitting":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["series","fit","scenario","measurement","table"],"parameters":{"zero_values":"zero_values","scenario_points":"scenario_points","weight_col":"curve_weight_col","mature_through_col":"curve_mature_through_col","value_scale":"curve_value_scale","compare_weights":"curve_compare_weights"}},
    "derive_field":{"version":"native_business_product.v1","adapter":"data_agent.agent.operation_effects.resolve_operation_effect","kinds":["operation"],"effect":"derived_dataset_with_verified_parent"},
}


MINIMAL_PRODUCT_CONTRACTS['run_python']={'version':'native_business_product.v1',
    'adapter':'data_agent.agent.publication.native.resolve_native_products',
    'kinds':['table','measurement','series','fit','forecast','scenario'],'parameters':{}}

MINIMAL_PRODUCT_CONTRACTS['transform_data']={'version':'native_business_product.v1',
    'adapter':'data_agent.agent.publication.native.resolve_native_products',
    'kinds':['operation','table','measurement'], 'parameters':{'operation':'transform_operation','parameters':'transform_parameters'}}
