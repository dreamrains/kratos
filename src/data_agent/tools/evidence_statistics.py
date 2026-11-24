"""Project statistical detail from the already-validated result receipts."""
from __future__ import annotations

DESCRIPTIVE_TOOLS = {"curve_fitting", "compare_periods", "cohort_analysis", "synthesize_time_series",
                     "analyze_time_series", "detect_data_quality", "apply_type_conversion", "transform_data", "top_n",
                     "quick_profile", "describe_dataset"}
SUPPORT_TOOLS = {"create_chart", "read_file", "list_files", "preview_data", "list_data"}


def bind_computed_statistics(payload: dict, receipts: list[dict]) -> None:
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication.facts import load_receipt_result
    context=get_current_context()
    if context is None:raise ValueError('Statistical projection requires the current session original owner')
    results = []
    for receipt in receipts:
        detail = receipt.get('detail_ref')
        if (not receipt.get('structured_result_sha256') or not isinstance(detail, dict)
                or not detail.get('path') or not detail.get('sha256')):
            raise ValueError('Selected receipt has no exact immutable statistical result')
        _, original, result, binding = load_receipt_result(session_id=context.session_id,receipt_id=receipt['id'])
        if original != receipt or binding['receipt_id'] != receipt['id']:
            raise ValueError('Statistical detail does not match selected receipt')
        results.append((receipt['tool_name'], result, binding, receipt.get('method_parameters', {})))

    _project_computed_statistics(payload, results)


def _project_computed_statistics(payload, results):
    """Project values already supplied by the exact result reader.

    This formatting boundary grants no native fact or publication authority.
    """
    payload["computed_statistics_sources"] = [binding for _, _, binding, _ in results]
    payload.pop('time_scope_source',None)
    payload.pop('sample_size_source',None)
    # Model-reported nested/top-level statistics are annotations, not an
    # alternative authority when a current result receipt is available.
    reported = dict(payload.pop("statistical_details", {}) or {})
    for key in ("metrics", "sample_size", "significance", "correlation", "confidence_interval",
                "time_scope", "calculation_method", "method_detail", "observed_date_columns"):
        if key in payload:
            reported.setdefault(key, payload.pop(key))
    if reported:
        payload["reported_statistical_details"] = reported
    required = {"metrics", "time_scope", "calculation_method", "method_detail"}
    metrics = {}
    gaps = [] if results else [{'reason':'missing_statistical_result'}]
    methods = []
    details = []
    inference = False
    windows, date_observations, resolved_details = [], [], []
    for tool, result, binding, arguments in results:
        if not isinstance(result, dict):
            gaps.append({"receipt_id": binding["receipt_id"], "reason": "unsupported_result_shape"})
            continue
        if tool in SUPPORT_TOOLS:
            continue
        methods.append(tool)
        detail={"receipt_id": binding["receipt_id"], "tool": tool, "arguments": arguments}
        details.append(detail)
        detail_required=set()
        projected = None
        window = None
        if tool == "ab_test" and isinstance(result.get("test"), dict):
            inference = True
            # Each real test keeps its own groups, valid/excluded units,
            # assumptions and inference. The common receipt-keyed projection
            # below must not overwrite an earlier test of the same method.
            projected = {key: value for key, value in result.items() if key != '_suggested_next'}
            detail["significance"] = {k: result[k] for k in ("test", "wilcoxon_signed_rank") if k in result}
            paired = result.get("paired_sample_size")
            counts = [group.get('n') for group in result.get('groups', {}).values()]
            if type(paired) is int and paired >= 0:
                detail['sample_size'] = paired
                detail['sample_size_source']={'receipt_id':binding['receipt_id'],'field':'paired_sample_size'}
            elif counts and all(type(count) is int and count >= 0 for count in counts):
                detail['sample_size'] = sum(counts)
                detail['sample_size_source']={'receipt_id':binding['receipt_id'],'field':'groups.*.n','aggregation':'sum'}
            else:
                detail.pop('sample_size', None)
            detail["confidence_interval"] = result.get("difference", {}).get("confidence_interval_95")
            detail_required.update(["sample_size", "significance"])
            if result.get("design") == "paired":
                detail_required.add("confidence_interval")
        elif tool in DESCRIPTIVE_TOOLS:
            projected = {k: result[k] for k in (
                "metrics", "fits", "cohorts", "aligned_rows", "source_identities", "missing_aligned_dates",
                "period_a", "period_b", "combined", "conversion", "rows", "summary", "records",
                "coverage", "shape", "quality", "points", "analysis_unit", "right_censoring",
                "data_points", "date_range", "statistics", "trend", "change_points", "seasonality",
                "claim_ceiling", "limitations", "fields", "field_statistics", "total_issues", "issues") if k in result}
            if result.get("observation_window"):
                observation=result['observation_window']
                if isinstance(observation,dict) and observation.get('kind')=='observed_date_columns':
                    date_observations.append({'receipt_id':binding['receipt_id'],'observation':observation})
                else:
                    window=observation
            elif tool == "compare_periods":
                window = {p: result[p].get('range') for p in ('period_a','period_b')}
            elif tool == "synthesize_time_series" and result.get("coverage"):
                window = result['coverage']
            elif tool == "curve_fitting" and result.get("points"):
                x = [p["x"] for p in result["points"] if "x" in p]
                if x:
                    window = {'observed_x_min':min(x),'observed_x_max':max(x),'extrapolation':False}
            elif tool == "analyze_time_series" and isinstance(result.get("date_range"), dict):
                window = result['date_range']
            if tool == "analyze_time_series" and isinstance(result.get("trend"), dict):
                trend = result["trend"]
                if isinstance(trend.get("p_value"), (int, float)):
                    inference = True
                    detail_required.update(["sample_size", "significance"])
                    detail["significance"] = {
                        "trend": {key: trend[key] for key in ("p_value", "significant") if key in trend}
                    }
            if result.get("effective_n") is not None:
                detail["sample_size"] = result["effective_n"]
                detail["sample_size_source"]={"receipt_id":binding["receipt_id"],"field":"effective_n"}
            elif tool == "analyze_time_series" and isinstance(result.get("data_points"), int):
                detail["sample_size"] = result["data_points"]
                detail["sample_size_source"]={"receipt_id":binding["receipt_id"],"field":"data_points"}
            elif ("sample_size" not in detail and not (
                    tool == "transform_data" and arguments.get("operation") in {"group_aggregate", "resample", "pivot"})):
                # Group/bin/pivot rows are product shape, not an effective
                # observation count. Per-result source/count originals remain
                # available through this receipt; no universal n is inferred.
                count = result.get("aligned_rows", result.get("combined", {}).get("row_count"))
                source={"receipt_id":binding["receipt_id"],"field":"aligned_rows" if result.get("aligned_rows") is not None else "combined.row_count"}
                if count is None and tool == "cohort_analysis":
                    count = sum(row["size"] for row in result.get("cohorts", []) if "size" in row)
                    source.update(field="cohorts.*.size",aggregation="sum")
                if count is None:
                    count = result.get("rows")
                    source={"receipt_id":binding["receipt_id"],"field":"rows"}
                if count is None and isinstance(result.get("shape"), dict):
                    count = result["shape"].get("rows")
                    source["field"]="shape.rows"
                if count is not None:
                    detail["sample_size"] = count
                    detail["sample_size_source"]=source
        elif tool == "run_python":
            projected = result.get('result_data') if result.get('result_data_status') == 'available' else None
            if not isinstance(projected, dict):projected = None
            if isinstance(projected, dict) and "sample_size" not in detail:
                for count_key in ("sample_size", "rows", "left_rows", "voucher_rows"):
                    count = projected.get(count_key)
                    if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
                        detail["sample_size"] = count
                        detail["sample_size_source"] = {"receipt_id": binding["receipt_id"], "field": "result_data."+count_key}
                        break
            if projected is None:
                gaps.append({"receipt_id": binding["receipt_id"], "reason": "untyped_sandbox_output",
                             "blocking": result.get("fallback_policy", {}).get("role") != "supplemental",
                             "recovery": "Use a native analysis tool or return a literal result dictionary with metrics and scope; free-form stdout is retained as exploratory output."})
        else:
            gaps.append({"receipt_id": binding["receipt_id"], "reason": "unsupported_statistical_method"})
        required.update(detail_required)
        detail['statistical_detail_required_fields']=sorted(detail_required)
        if window:
            detail['time_scope']=window
            windows.append({'receipt_id':binding['receipt_id'],'scope':window})
        if projected == {}:
            gaps.append({'receipt_id':binding['receipt_id'],'reason':'missing_statistical_result'})
        elif projected is not None:
            # Multiple calls to the same tool must not overwrite earlier facts.
            key = tool if tool not in metrics else tool + ":" + binding["receipt_id"]
            metrics[key] = projected
            resolved_details.append(detail)
    if metrics:
        payload["metrics"] = metrics
    # A common summary exists only when every computed result supplies the
    # same value and method meaning. Different samples/tests stay receipt-owned.
    from data_agent.agent.publication.contracts import encode
    for field in ('sample_size','significance','confidence_interval'):
        if not resolved_details or any(row.get(field) is None for row in resolved_details):continue
        first=resolved_details[0]
        if any(row['tool']!=first['tool'] or encode(row[field])!=encode(first[field])
               or field=='sample_size' and {k:v for k,v in row['sample_size_source'].items() if k!='receipt_id'}
                  !={k:v for k,v in first['sample_size_source'].items() if k!='receipt_id'} for row in resolved_details[1:]):continue
        payload[field]=first[field]
        if field=='sample_size':
            source=first['sample_size_source']
            payload['sample_size_source']=source if len(resolved_details)==1 else {
                **{k:v for k,v in source.items() if k!='receipt_id'},'receipt_ids':[row['receipt_id'] for row in resolved_details]}
    if methods:
        payload["calculation_method"] = list(dict.fromkeys(methods))
        payload["method_detail"] = details
    if windows:
        unique=[]
        for row in windows:
            if row['scope'] not in unique:unique.append(row['scope'])
        payload['time_scope']=unique[0] if len(unique)==1 else {'receipts':windows}
        payload['time_scope_source']={'type':'actual_result_windows','receipt_ids':[row['receipt_id'] for row in windows]}
    if date_observations:
        payload['observed_date_columns']=date_observations
    payload["statistical_projection_gaps"] = gaps
    payload["statistical_detail_required_fields"] = sorted(required)
    payload["statistical_inference"] = inference
