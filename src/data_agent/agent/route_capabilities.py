"""Deterministic route capability model for chat and side panel surfaces."""

from __future__ import annotations

from typing import Any

from data_agent.agent.publication.source_archives import hydrate_refs, unassessed_trust_records
from data_agent.agent.confirmation_policy import (
    empty_confirmation_gate,
    pending_confirmation_gate,
    route_confirmation_gate,
)


_ACTIVE_MODES = {"consulting", "data_loaded", "analysis", "artifact_review"}
_CONCEPTUAL_REQUIREMENTS = {
    "assumptions",
    "confidence",
    "confidence_interval",
    "contribution",
    "contribution_table",
    "correlation",
    "correlation_method",
    "cohort_definition",
    "conversion_rates",
    "coverage",
    "data grain",
    "data_grain",
    "data_needed",
    "denominator",
    "drivers",
    "distribution",
    "effect_size",
    "field semantics",
    "field_semantics",
    "hypothesis",
    "id_scope",
    "impact",
    "limitations",
    "method",
    "metric_delta",
    "missingness",
    "period coverage",
    "period_comparability",
    "period_definition",
    "period_coverage",
    "periods",
    "rate_definition",
    "retention_metric",
    "sample_size",
    "schema",
    "significance",
    "statistical_significance",
    "step_definition",
    "time_scope",
    "trend",
    "trend_statistics",
    "validation",
    "validation_metric",
    "variables",
}

_COMMON_FIELD_REQUIREMENTS = {
    "amount",
    "benefit",
    "channel",
    "cost",
    "frequency",
    "outcome",
    "price",
    "profit",
    "quantity",
    "revenue",
    "segment",
    "treatment",
}

_FIELD_REQUIREMENT_SUFFIXES = (
    "_amount",
    "_at",
    "_category",
    "_code",
    "_cost",
    "_count",
    "_date",
    "_flag",
    "_id",
    "_name",
    "_price",
    "_rate",
    "_time",
    "_timestamp",
    "_type",
    "_value",
)


def build_route_capabilities(state: Any, limit: int = 4) -> dict[str, Any]:
    """Build executable and exploratory route recommendations from session state."""
    limit = _normalize_limit(limit)
    scope = getattr(state, "active_scope", {}) if state is not None else {}
    if not isinstance(scope, dict):
        scope = {}

    active_dataset = _text(scope.get("active_dataset"))
    active_route = _text(scope.get("active_route"))
    active_mode = _active_mode(state, scope, active_dataset)

    contracts = hydrate_refs(_list_attr(state, "dataset_contracts"), trust_records=True,metadata_selection=None)
    routes = hydrate_refs(_list_attr(state, "route_proposals"), trust_records=True,metadata_selection=None)
    cleaning_logs = hydrate_refs(_list_attr(state, "cleaning_logs"), trust_records=True,metadata_selection=None)
    confirmation_gate = pending_confirmation_gate(state) or empty_confirmation_gate()

    unresolved = unassessed_trust_records(state,metadata_selection=None)
    if unresolved:
        executable = []
        exploratory = []
    elif limit <= 0:
        executable: list[dict[str, Any]] = []
        exploratory: list[dict[str, Any]] = []
    elif active_mode == "consulting":
        executable: list[dict[str, Any]] = []
        exploratory = _consulting_exploratory(_list_attr(state, "last_recommended_paths"), limit)
    elif confirmation_gate["status"] == "needs_confirmation":
        executable = []
        exploratory = _unsupported_exploratory(contracts, active_dataset, limit)
    else:
        executable, route_gate, demoted = _executable_routes(
            routes,
            contracts,
            cleaning_logs,
            active_dataset,
            limit,
        )
        if route_gate:
            confirmation_gate = route_gate
            executable = []
        exploratory = (demoted + _unsupported_exploratory(contracts, active_dataset, limit))[:limit]

    return {
        "evidence_status": "unassessed" if unresolved else "current",
        "active_dataset": active_dataset,
        "active_route": active_route,
        "active_mode": active_mode,
        "executable": executable,
        "exploratory": exploratory,
        "counts": {"executable": len(executable), "exploratory": len(exploratory)},
        "confirmation_gate": confirmation_gate,
    }


def _executable_routes(
    routes: list[dict[str, Any]],
    contracts: list[dict[str, Any]],
    cleaning_logs: list[dict[str, Any]],
    active_dataset: str,
    limit: int,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None, list[dict[str, Any]]]:
    items: list[dict[str, Any]] = []
    demoted: list[dict[str, Any]] = []
    gate_risk_fields: list[str] = []
    gate_routes: list[str] = []
    for route in routes:
        dataset = _text(route.get("dataset"))
        if active_dataset and dataset != active_dataset:
            continue
        direction = _text(route.get("direction") or route.get("route"))
        if not direction:
            continue
        support = _route_support(route, _contract_for_dataset(contracts, dataset))
        if support["support_status"] == "needs_more_data":
            demoted.append(_demoted_route_item(route, dataset, direction, support))
            continue
        risk_fields = _required_field_risks(route, cleaning_logs)
        if risk_fields:
            gate_risk_fields.extend(risk_fields)
            gate_routes.append(direction)
            continue
        item = {
            "id": _text(route.get("id")) or f"route_{len(items) + 1}",
            "dataset": dataset,
            "route": direction,
            "direction": direction,
            "label": _text(route.get("label")) or direction,
            "category": "ready",
            "reason": _text(route.get("reason")),
            "limitations": _text_list(route.get("limitations")),
            "evidence_requirements": _text_list(route.get("evidence_requirements")),
            "risk_fields": risk_fields,
            "budget_level": _text(route.get("budget_level")),
            "prompt": _route_prompt(route, risk_fields),
            "auto_submit": False,
        }
        item.update(support)
        items.append(item)
        if len(items) >= limit:
            break
    return items, route_confirmation_gate(
        risk_fields=gate_risk_fields,
        affected_routes=gate_routes,
    ), demoted


def _contract_for_dataset(contracts: list[dict[str, Any]], dataset: str) -> dict[str, Any] | None:
    for contract in contracts:
        if _text(contract.get("dataset")) == dataset:
            return contract
    return None


def _available_fields(contract: dict[str, Any] | None) -> set[str]:
    if not isinstance(contract, dict):
        return set()
    fields: list[str] = []
    field_roles = contract.get("field_roles") if isinstance(contract.get("field_roles"), dict) else {}
    for role, values in field_roles.items():
        role_values = _text_list(values)
        fields.extend(role_values)
        if role_values:
            fields.extend(_role_requirement_aliases(_text(role)))
    for key in ("columns", "key_fields", "time_fields"):
        fields.extend(_text_list(contract.get(key)))
    return set(fields)


def _role_requirement_aliases(role: str) -> list[str]:
    aliases = {
        "date": ["date", "time"],
        "time": ["date", "time"],
        "metrics": ["metric", "metrics"],
        "rate_metrics": ["rate_metric", "rate_metrics", "metric", "metrics"],
        "dimensions": ["dimension", "dimensions"],
        "ids": ["id", "ids"],
    }
    return aliases.get(role, [role] if role else [])


def _route_support(route: dict[str, Any], contract: dict[str, Any] | None) -> dict[str, Any]:
    missing = _missing_field_requirements(route, contract)
    reasons = _support_reasons(route)
    if missing:
        return {
            "support_status": "needs_more_data",
            "support_basis": "data_needed",
            "support_reasons": reasons,
            "missing_requirements": missing,
        }
    status = "supported_with_limits" if _text_list(route.get("limitations")) else "supported"
    return {
        "support_status": status,
        "support_basis": "data_supported",
        "support_reasons": reasons,
        "missing_requirements": [],
    }


def _contract_has_field_inventory(contract: dict[str, Any] | None) -> bool:
    if not isinstance(contract, dict):
        return False
    field_roles = contract.get("field_roles")
    if isinstance(field_roles, dict) and any(_text_list(value) for value in field_roles.values()):
        return True
    return any(_text_list(contract.get(key)) for key in ("columns", "key_fields", "time_fields"))


def _support_reasons(route: dict[str, Any]) -> list[str]:
    reason = _text(route.get("reason"))
    return [reason] if reason else []


def _missing_field_requirements(
    route: dict[str, Any],
    contract: dict[str, Any] | None,
) -> list[str]:
    if not _contract_has_field_inventory(contract):
        return []
    available = _available_fields(contract)
    role_requirements = set(_route_field_role_requirements(route))
    requirements = [
        requirement
        for requirement in _required_fields(route)
        if _is_field_like_requirement(requirement, role_requirements, available)
    ]
    return [
        requirement
        for requirement in _dedupe(requirements)
        if requirement not in available
    ]


def _is_field_like_requirement(
    requirement: str,
    role_requirements: set[str],
    available: set[str],
) -> bool:
    normalized = _text(requirement)
    if not normalized:
        return False
    lowered = normalized.lower()
    if normalized in role_requirements or normalized in available:
        return True
    if lowered in _CONCEPTUAL_REQUIREMENTS:
        return False
    if lowered in _COMMON_FIELD_REQUIREMENTS:
        return True
    return lowered.endswith(_FIELD_REQUIREMENT_SUFFIXES)


def _demoted_route_item(
    route: dict[str, Any],
    dataset: str,
    direction: str,
    support: dict[str, Any],
) -> dict[str, Any]:
    missing = _text_list(support.get("missing_requirements"))
    item = {
        "id": _text(route.get("id")) or f"explore_{_slug(dataset)}_{_slug(direction)}",
        "dataset": dataset,
        "analysis": direction,
        "route": direction,
        "direction": direction,
        "label": _text(route.get("label")) or direction,
        "category": "needs_more_data",
        "reason": _text(route.get("reason")),
        "data_requirements": missing,
        "value_if_available": "",
        "evidence_requirements": _text_list(route.get("evidence_requirements")),
        "limitations": _text_list(route.get("limitations")),
        "prompt": (
            f'I want to explore "{direction}". Please tell me what data is missing, '
            "why the current data cannot verify it, and what dataset would be needed."
        ),
    }
    item.update(support)
    return item


def _active_mode(state: Any, scope: dict[str, Any], active_dataset: str) -> str:
    raw_mode = _text(scope.get("active_mode"))
    if raw_mode in _ACTIVE_MODES:
        return raw_mode
    data_state = _text(getattr(state, "data_state", ""))
    if active_dataset and data_state == "data_loaded":
        return "data_loaded"
    return "consulting"


def _unsupported_exploratory(
    contracts: list[dict[str, Any]],
    active_dataset: str,
    limit: int,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for contract in contracts:
        dataset = _text(contract.get("dataset"))
        if active_dataset and dataset != active_dataset:
            continue
        for unsupported in _raw_list(contract.get("unsupported_analyses")):
            item = _unsupported_item(dataset, unsupported)
            if not item:
                continue
            items.append(item)
            if len(items) >= limit:
                return items
    return items


def _unsupported_item(dataset: str, unsupported: Any) -> dict[str, Any] | None:
    if isinstance(unsupported, dict):
        analysis = _text(unsupported.get("type") or unsupported.get("analysis"))
        reason = _text(unsupported.get("reason"))
        data_requirements = _text_list(unsupported.get("data_requirements"))
        value_if_available = _text(unsupported.get("value_if_available"))
    else:
        analysis = _text(unsupported)
        reason = ""
        data_requirements = []
        value_if_available = ""
    if not analysis:
        return None
    return {
        "id": f"explore_{_slug(dataset)}_{_slug(analysis)}",
        "dataset": dataset,
        "analysis": analysis,
        "label": analysis,
        "category": "needs_more_data",
        "reason": reason,
        "data_requirements": data_requirements,
        "value_if_available": value_if_available,
        "prompt": (
            f'I want to explore "{analysis}". Please tell me what data is missing, '
            "why the current data cannot verify it, and what dataset would be needed."
        ),
    }


def _consulting_exploratory(paths: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for path in paths:
        analysis = _text(path.get("id")) or _slug(_text(path.get("title"))) or f"method_{len(items) + 1}"
        label = _text(path.get("title")) or analysis
        items.append({
            "id": _text(path.get("id")) or f"method_{len(items) + 1}",
            "dataset": _text(path.get("dataset")),
            "analysis": analysis,
            "label": label,
            "category": "method_discussion",
            "reason": _text(path.get("reason")),
            "data_requirements": _text_list(path.get("data_requirements")),
            "value_if_available": _text(path.get("value_if_available")),
            "prompt": f'I want to discuss "{label}" as an analysis approach before running data.',
        })
        if len(items) >= limit:
            break
    return items


def _required_field_risks(route: dict[str, Any], cleaning_logs: list[dict[str, Any]]) -> list[str]:
    required = set(_risk_fields_for_route(route))
    selected = _host_required_metrics()
    roles = route.get("field_roles", {})
    if selected is not None and isinstance(roles, dict):
        required.difference_update(_text_list(roles.get("metrics")))
        required.difference_update(_text_list(roles.get("rate_metrics")))
        required.update(selected)
    if not required:
        return []
    route_dataset = _text(route.get("dataset"))
    risks: list[str] = []
    for log in cleaning_logs:
        log_dataset = _text(log.get("dataset"))
        if route_dataset and log_dataset and route_dataset != log_dataset:
            continue
        decisions = log.get("decisions")
        if not isinstance(decisions, list):
            decisions = [log] if _text(log.get("decision_type")) else []
        for decision in decisions:
            if not isinstance(decision, dict) or _text(decision.get("decision_type")) != "needs_confirmation":
                continue
            field = _text(decision.get("column") or decision.get("field"))
            if field in required:
                risks.append(field)
    return _dedupe(risks)


def _risk_fields_for_route(route: dict[str, Any]) -> list[str]:
    fields = _text_list(route.get("evidence_requirements"))
    roles = route.get("field_roles") if isinstance(route.get("field_roles"), dict) else {}
    direction = _text(route.get("direction") or route.get("route"))
    if direction in {"trend", "period_compare", "cohort"}:
        fields.extend(_text_list(roles.get("date")))
    if direction in {"trend", "period_compare", "dimension_decomposition", "funnel"}:
        fields.extend(_text_list(roles.get("metrics")))
        fields.extend(_text_list(roles.get("rate_metrics")))
    if direction == "dimension_decomposition":
        fields.extend(_text_list(roles.get("dimensions")))
    if direction == "cohort":
        fields.extend(_text_list(roles.get("ids")))
    return _dedupe(fields)


def _host_required_metrics():
    from data_agent.agent.context import get_current_context
    from data_agent.agent.confirmation.runtime import _host_confirmation_binding
    ctx = get_current_context()
    if ctx is None:
        return None
    binding = _host_confirmation_binding(ctx, ctx.workspace_scope)
    if binding is None:
        return None
    scopes = [r["business_scope"] for r in binding["requirements"]]
    if not scopes or any(not isinstance(scope.get("metrics"), list) or not scope["metrics"] for scope in scopes):
        return None
    required = {metric for scope in scopes for metric in scope["metrics"]}
    # Declared formula operands and field parameters remain dependencies even
    # when the displayed metric is a derived name. This reads structured scope.
    pending = [scope.get("parameters", {}) for scope in scopes]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            required.update(value.keys())
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, str):
            required.add(value)
    return required


def _required_fields(route: dict[str, Any]) -> list[str]:
    required = _text_list(route.get("evidence_requirements"))
    required.extend(_route_field_role_requirements(route))
    return _dedupe(required)


def _route_field_role_requirements(route: dict[str, Any]) -> list[str]:
    required: list[str] = []
    roles = route.get("field_roles") if isinstance(route.get("field_roles"), dict) else {}
    direction = _text(route.get("direction") or route.get("route"))
    if direction in {"trend", "period_compare"}:
        required.extend(_text_list(roles.get("date")))
    elif direction == "dimension_decomposition":
        required.extend(_text_list(roles.get("dimensions")))
        required.extend(_text_list(roles.get("metrics")))
        required.extend(_text_list(roles.get("rate_metrics")))
    elif direction == "cohort":
        required.extend(_text_list(roles.get("ids")))
        required.extend(_text_list(roles.get("date")))
    elif direction == "funnel":
        required.extend(_text_list(roles.get("dimensions")))
        required.extend(_text_list(roles.get("metrics")))
        required.extend(_text_list(roles.get("rate_metrics")))
    return _dedupe(required)


def _route_prompt(route: dict[str, Any], risk_fields: list[str]) -> str:
    direction = _text(route.get("direction") or route.get("route"))
    if risk_fields:
        fields = ", ".join(risk_fields)
        return f"Before running {direction}, please confirm the cleaning decisions for: {fields}."
    label = _text(route.get("label"))
    reason = _text(route.get("reason"))
    pieces = [f"Please analyze the active dataset using the {direction} route."]
    if label:
        pieces.append(f"Focus: {label}.")
    if reason:
        pieces.append(f"Rationale: {reason}.")
    return " ".join(pieces)


def _list_attr(state: Any, name: str) -> list[dict[str, Any]]:
    value = getattr(state, name, None)
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _raw_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _normalize_limit(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 4


def _text_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [_text(item) for item in value if _text(item)]


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (int, float, bool)):
        return str(value)
    return ""


def _slug(value: str) -> str:
    return "_".join(_text(value).lower().split())


def _dedupe(values: list[str]) -> list[str]:
    seen = set()
    result = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result
