from __future__ import annotations
from typing import Any
from data_agent.session.history import CanonicalHistorySnapshot

import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache


STAGE3C0B_CONTRACT_VERSION = "stage3c0b.v2"
DELIVERY_KINDS = frozenset({
    "measurement", "table", "series", "fit", "forecast", "scenario", "hypothesis",
    "chart", "artifact", "operation", "knowledge", "interpretation", "limitation", "conditional_action",
})
SUPPORTED_STAGE3C0B_MODES = {"independent", "synthesis"}
MAX_EXECUTABLE_STEPS_PER_BATCH = 12
MAX_DATASET_INPUTS_PER_STEP = 16
MAX_SYNTHESIS_REQUIRED_EVIDENCE = 8


def _structure_schema_key():
    """Only structure inputs; no source, request, permission or verdict cache."""
    from data_agent.agent.operation_contracts import OPERATION_TOOLS
    return (STAGE3C0B_CONTRACT_VERSION, frozenset(DELIVERY_KINDS), frozenset(SUPPORTED_STAGE3C0B_MODES),
            MAX_EXECUTABLE_STEPS_PER_BATCH, MAX_DATASET_INPUTS_PER_STEP,
            MAX_SYNTHESIS_REQUIRED_EVIDENCE, frozenset(OPERATION_TOOLS),
            frozenset(OPEN_KINDS), frozenset(QUANTITIES),
            json.dumps(CV_FOLDS_SCHEMA, sort_keys=True),
            _build_delivery_schema, _analysis_plan_schema, business_spec_schema,
            business_scope_schema, _bounded_text,
            scope_resolution_schema)


@lru_cache(maxsize=4)
def _structure_schemas(key):
    # Private templates are never returned by public schema APIs or factored
    # in place. Validators remain invocation-local and check every input.
    declaration = _build_delivery_schema()
    return declaration, _analysis_plan_schema(declaration)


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
    """One delivery identity/scope owner for plans and ordinary metadata."""
    return _normalize_delivery(delivery, None)


def _normalize_delivery(delivery, declaration_schema, *, declaration_validator=None):
    from jsonschema import Draft7Validator
    from data_agent.agent.publication.contracts import ContractError
    if declaration_schema is None:
        declaration_schema = _structure_schemas(_structure_schema_key())[0]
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
        raise ContractError('duplicate_or_invalid_delivery_id','Delivery identity must be host-derived and occur in exactly one producing step.')
    return dict(item,id=did)


def analysis_plan_schema():
    return _analysis_plan_schema(_build_delivery_schema())


def _analysis_plan_schema(declaration_schema):
    names={"type":"array","items":_bounded_text(),"uniqueItems":True}
    step={"type":"object","additionalProperties":False,
        "required":["goal","expected_output","evidence_requirements","dataset_inputs","required_deliveries"],
        "properties":{k:_bounded_text(12000) for k in ("goal","expected_output","task","subject","title","name","step","description","detail","method","node_type","required_capability")}}
    step["properties"].update({"step_id":_bounded_text(),"plan_id":_bounded_text(),
        "method_parameters":{"type":"object"},
        "dataset_inputs":dict(names,maxItems=16),"dataset_contract_ids":deepcopy(names),"requirement_ids":deepcopy(names),
        "combination_mode":{"enum":sorted(SUPPORTED_STAGE3C0B_MODES)},"required_evidence_step_ids":deepcopy(names),
        "evidence_requirements":{"type":"array","minItems":1,"items":_bounded_text(12000)},
        "confirmation_policy":{"type":"object"},
        "required_deliveries":{"type":"array","minItems":1,"maxItems":64,"items":delivery_schema() if declaration_schema is None else declaration_schema}})
    step["allOf"]=[{"if":{"properties":{"combination_mode":{"const":"synthesis"}},"required":["combination_mode"]},
        "then":{"properties":{"dataset_inputs":{"maxItems":0},"required_evidence_step_ids":{"maxItems":8}}},
        "else":{"if":{"properties":{"required_deliveries":{"items":{"anyOf":[{"required":["kind","scope"],"properties":{"kind":{"const":"table"},"scope":{"required":["parameters"],"properties":{"parameters":{"required":["file_scope","file_output"],"properties":{"file_scope":{"const":"current_readable"},"file_output":{"enum":["content","entries"]}}}}}}},{"properties":{"kind":{"const":"operation"}},"required":["kind"]},{"required":["kind","scope"],"properties":{"kind":{"const":"table"},"scope":{"required":["parameters"],"properties":{"parameters":{"required":["catalog_scope","catalog_output"],"properties":{"catalog_scope":{"const":"current_visible"},"catalog_output":{"enum":["datasets","transform_history","skills","mcp_servers","mcp_health"]}}}}}}},{"type":"object","required":["id"],"properties":{"id":_bounded_text()},"additionalProperties":False}]}}}},
            "then":{},"else":{"properties":{"dataset_inputs":{"minItems":1}}}}}]
    properties={k:_bounded_text(12000) for k in ("goal","question_type")}
    properties.update({k:_bounded_text() for k in ("id","workflow_id","created_at","review_status","plan_sha256")})
    properties.update({k:{"type":"array"} for k in ("visualization_strategy","expected_dimensions","statistical_validation_plan","limitations","assumptions","metrics","dimensions","required_data")})
    properties.update({"contract_version":{"const":STAGE3C0B_CONTRACT_VERSION},"requirement_revision":{"type":"integer","minimum":0},
        "scope_resolutions":scope_resolution_schema(),
        "depth":{"enum":["lightweight","standard","comprehensive"]},"method_plan":{"type":"array","minItems":1,"maxItems":12,"items":step}})
    return {"type":"object","additionalProperties":False,
        "required":["contract_version","requirement_revision","goal","method_plan"],"properties":properties}


def analysis_plan_tool_schema():
    """Factor repeated parameter validators without changing accepted plans.

    The host keeps the original full validator. The model receives the same
    constraints with shared parameter properties applied once, without $ref
    dialect requirements or a second independently maintained contract.
    """
    schema = analysis_plan_schema()
    delivery = schema["properties"]["method_plan"]["items"]["properties"]["required_deliveries"]["items"]
    variants = delivery["oneOf"][1:]
    shared = {}
    for variant in variants:
        parameters = variant["properties"]["scope"]["properties"]["parameters"]
        for name, constraint in parameters["properties"].items():
            if name in shared and shared[name] != constraint:
                raise ValueError("Plan parameter constraints diverged: " + name)
            shared[name] = deepcopy(constraint)
    for variant in variants:
        parameters = variant["properties"]["scope"]["properties"]["parameters"]
        missing = sorted(set(shared) - set(parameters["properties"]))
        parameters.pop("additionalProperties")
        parameters["properties"] = {}
        if missing:
            parameters["not"] = {"anyOf": [{"required": [name]} for name in missing]}
    scopes = [variant["properties"]["scope"] for variant in variants]
    common_rules = [rule for rule in scopes[0].get("allOf", [])
                    if all(rule in scope.get("allOf", []) for scope in scopes)]
    for scope in scopes:
        rules = [rule for rule in scope.get("allOf", []) if rule not in common_rules]
        if rules:
            scope["allOf"] = rules
        else:
            scope.pop("allOf", None)
    names = set().union(*(s["properties"] for s in scopes))
    common = {}
    for name in names - {"parameters"}:
        constraints = [s["properties"][name] for s in scopes if name in s["properties"]]
        if all(c == constraints[0] for c in constraints):
            common[name] = deepcopy(constraints[0])
    for scope in scopes:
        missing = sorted(names - set(scope["properties"]))
        scope.pop("additionalProperties")
        scope["properties"] = {k: v for k, v in scope["properties"].items() if k not in common}
        if missing:
            scope.setdefault("allOf", []).append({"not": {"anyOf": [{"required": [name]} for name in missing]}})
    shared_scope = {name: common.get(name, {}) for name in sorted(names)}
    shared_scope["parameters"] = {"type": "object", "additionalProperties": False, "properties": shared}
    delivery["allOf"] = [{"properties": {"scope": {
        "type": "object", "additionalProperties": False, "properties": shared_scope,
        **({"allOf": common_rules} if common_rules else {}),
    }}}]
    return schema


@dataclass
class ContractValidationResult:
    ok: bool
    plan: dict[str, Any] = field(default_factory=dict)
    error_type: str = ""
    message: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    fault_scope: str = "call"
    recoverability: str = "correct_proposal"
    requirements: list[dict[str, Any]] | None = None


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


def _contract_indexes(dataset_contracts: list[dict[str, Any]]) -> tuple[dict[str, str], dict[str, str]]:
    by_dataset: dict[str, str] = {}
    by_id: dict[str, str] = {}
    for contract in dataset_contracts:
        dataset = _text(contract.get("dataset"))
        contract_id = _text(contract.get("id") or contract.get("contract_id"))
        if dataset and contract_id:
            by_dataset[dataset] = contract_id
        if contract_id:
            by_id[contract_id] = contract_id
    return by_dataset, by_id


def _error(error_type: str, message: str, *, fault_scope="call", recoverability="correct_proposal", **details: Any) -> ContractValidationResult:
    return ContractValidationResult(False, error_type=error_type, message=message, details=details,
                                    fault_scope=fault_scope, recoverability=recoverability)


def _resolve_contract_ids(dataset_inputs: list[str], by_dataset: dict[str, str], by_id: dict[str, str]) -> list[str]:
    resolved: list[str] = []
    for dataset in dataset_inputs:
        contract_id = by_dataset.get(dataset) or by_id.get(dataset)
        if contract_id:
            resolved.append(contract_id)
    return resolved


def validate_analysis_plan_contract(
    plan: dict[str, Any],
    *,
    dataset_contracts: list[dict[str, Any]] | None = None,
    answer_requirements: list[dict[str, Any]] | None = None,
    requirement_revision: int | None = None,
    canonical_history: CanonicalHistorySnapshot | None = None,
    business_inputs: dict[str, set[str]] | None = None,
) -> ContractValidationResult:
    if not isinstance(plan, dict):
        return _error("invalid_plan", "AnalysisPlan must be a JSON object.")
    if plan.get("contract_version") != STAGE3C0B_CONTRACT_VERSION:
        return _error(
            "legacy_plan_display_only",
            f"AnalysisPlan missing executable contract_version={STAGE3C0B_CONTRACT_VERSION}; legacy plans are display-only.",
        )
    method_plan = plan.get("method_plan")
    if not isinstance(method_plan, list) or not method_plan:
        return _error("missing_method_plan", "Stage 3C0B AnalysisPlan requires a non-empty method_plan.")
    if len(method_plan) > MAX_EXECUTABLE_STEPS_PER_BATCH:
        return _error(
            "execution_batch_too_large",
            "Stage 3C0B execution batch exceeds the maximum executable step budget.",
            max_executable_steps_per_batch=MAX_EXECUTABLE_STEPS_PER_BATCH,
            actual=len(method_plan),
        )

    revision = plan.get("requirement_revision")
    if type(revision) is not int or revision < 0 or (requirement_revision is not None and revision != requirement_revision):
        return _error("requirement_revision", "The plan must bind the exact current requirement revision.", fault_scope='turn', recoverability='stop')
    normalized = deepcopy(plan)
    normalized.setdefault("created_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    normalized["review_status"] = "reviewed"

    # ``dataset_contracts=None`` keeps the validator usable for pure plan-shape
    # checks; any provided contract list, including an empty one, is enforced.
    enforce_dataset_contracts = dataset_contracts is not None
    by_dataset, by_id = _contract_indexes(dataset_contracts or [])
    normalized_steps: list[dict[str, Any]] = []
    seen_step_ids: set[str] = set()
    declarations: dict[str, dict[str, Any]] = {}
    known_deliveries = {d["id"]: d for req in (answer_requirements or [])
                        if req.get("lifecycle_status") == "active"
                        for d in req.get("necessary_deliveries", [])}
    # Reuse only private structure, never validation outcomes. Every semantic
    # and identity check below still runs with fresh invocation-local validators.
    structure_schemas = None
    declaration_schema = None
    declaration_validator = None
    for index, raw_step in enumerate(method_plan, 1):
        if not isinstance(raw_step, dict):
            return _error("invalid_step", f"method_plan step {index} must be an object.")
        step = dict(raw_step)
        if "method_parameters" in step:
            from data_agent.tools.registry import registry
            tool = registry.get(step.get("method", ""))
            errors = tool.argument_errors(step["method_parameters"], partial=True) if tool else [{"path": [], "message": "Method has no executable tool contract."}]
            if errors:
                return _error("invalid_method_parameters", "Plan parameters do not match the actual tool contract.",
                              method=step.get("method"), fields=errors)
        if step.get('method'):
            from data_agent.tools.registry import registry
            from data_agent.agent.publication.contracts import ContractError
            producer=registry.get(step['method'])
            output=producer.capability.output_contract if producer and producer.capability else {}
            for delivery_index, declaration in enumerate(step.get('required_deliveries', [])):
                if not isinstance(declaration,dict): continue
                declaration=known_deliveries.get(declaration.get('id'),declaration)
                scope=declaration.get('scope', {})
                if not isinstance(scope,dict): continue
                try:
                    validate_producer_scope(output, declaration.get('kind'), scope)
                except ContractError as exc:
                    return _error(exc.code, str(exc),
                        path=['method_plan',index-1,'required_deliveries',delivery_index]+exc.path)
        step_id = _text(step.get("step_id")) or f"step_{index}"
        if step_id in seen_step_ids:
            return _error("duplicate_step_id", f"Duplicate step_id: {step_id}", step_id=step_id)
        seen_step_ids.add(step_id)
        mode = _text(step.get("combination_mode")) or "independent"
        if mode not in SUPPORTED_STAGE3C0B_MODES:
            return _error(
                "unsupported_combination_mode",
                f"Stage 3C0B supports only independent and synthesis, not {mode}.",
                step_id=step_id,
                combination_mode=mode,
            )
        dataset_inputs = _text_list(step.get("dataset_inputs"))
        metadata_only=bool(step.get("required_deliveries")) and all(item.get("kind")=="table" and (is_catalog_scope(item.get("scope")) or is_file_scope(item.get("scope"))) for d in step.get("required_deliveries",[]) if isinstance(d,dict) for item in [known_deliveries.get(d.get("id"),d)])
        operation_only=bool(step.get("required_deliveries")) and all((known_deliveries.get(d.get("id"),d)).get("kind")=="operation" for d in step.get("required_deliveries",[]) if isinstance(d,dict))
        if mode == "independent" and (not (0 if operation_only or metadata_only else 1) <= len(dataset_inputs) <= MAX_DATASET_INPUTS_PER_STEP or len(set(dataset_inputs)) != len(dataset_inputs)):
            return _error(
                "invalid_independent_binding",
                "Independent steps must bind 1 to 16 unique explicit datasets.",
                step_id=step_id,
                dataset_inputs=dataset_inputs,
            )
        if mode == "synthesis" and dataset_inputs:
            return _error(
                "invalid_synthesis_binding",
                "Stage 3C0B synthesis steps consume evidence, not raw datasets.",
                step_id=step_id,
            )
        resolved_contract_ids = (_resolve_contract_ids(dataset_inputs, by_dataset, by_id)
                                 if enforce_dataset_contracts else _text_list(step.get("dataset_contract_ids", [])))
        if mode == "independent" and enforce_dataset_contracts and len(resolved_contract_ids) != len(dataset_inputs):
            return _error(
                "missing_dataset_contract",
                "Independent steps require a current contract for every declared dataset.",
                step_id=step_id,
                dataset_inputs=dataset_inputs,
                dataset_contract_ids=resolved_contract_ids,
            )
        dependency_input = step.get("required_evidence_step_ids", [])
        if not isinstance(dependency_input, list) or any(
            not isinstance(item, str) or not item.strip() for item in dependency_input
        ):
            return _error(
                "invalid_evidence_dependencies",
                "Evidence dependencies must be a list of non-empty step IDs.",
                step_id=step_id,
            )
        required_evidence = _text_list(dependency_input)
        if mode == "synthesis" and len(required_evidence) > MAX_SYNTHESIS_REQUIRED_EVIDENCE:
            return _error(
                "too_many_required_evidence_dependencies",
                "Synthesis declares too many hard required evidence dependencies.",
                step_id=step_id,
                max_required_evidence_step_ids=MAX_SYNTHESIS_REQUIRED_EVIDENCE,
                actual=len(required_evidence),
            )
        if not _text(step.get("goal")):
            return _error("missing_step_goal", "Every Stage 3C0B step needs a goal.", step_id=step_id)
        if not _text(step.get("expected_output")):
            return _error("missing_expected_output", "Every Stage 3C0B step needs expected_output.", step_id=step_id)
        if not _text_list(step.get("evidence_requirements")):
            return _error(
                "missing_evidence_requirements",
                "Every Stage 3C0B step needs evidence_requirements.",
                step_id=step_id,
            )

        deliveries = step.get("required_deliveries")
        if not isinstance(deliveries, list) or not 1 <= len(deliveries) <= 64:
            return _error("missing_required_deliveries", "Every step must declare 1 to 64 typed deliveries for original requirement IDs.", step_id=step_id)
        normalized_deliveries = []
        for delivery_index, delivery in enumerate(deliveries):
            if isinstance(delivery, dict) and set(delivery) == {"id"}:
                did = delivery["id"]
                if not isinstance(did, str) or did not in known_deliveries:
                    return _error("unknown_required_delivery", "Reuse must reference a current host delivery ID.", step_id=step_id)
                delivery = known_deliveries[did]
            from jsonschema import Draft7Validator
            if declaration_schema is None:
                structure_schemas = _structure_schemas(_structure_schema_key())
                declaration_schema = structure_schemas[0]
                declaration_validator = Draft7Validator(declaration_schema)
            declaration_errors=list(declaration_validator.iter_errors(delivery))
            if declaration_errors:
                errors=declaration_errors[0].context or declaration_errors
                return _error("invalid_required_delivery", "Delivery does not satisfy the published typed declaration contract.", step_id=step_id,
                    fields=[{"path":["method_plan",index-1,"required_deliveries",delivery_index]+list(e.path),"reason":e.message} for e in errors])
            try:
                item=_normalize_declared_delivery(delivery)
            except ValueError as exc:
                return _error(getattr(exc,'code','invalid_delivery_scope'),str(exc),step_id=step_id)
            did=item['id']
            if did in declarations:
                return _error("duplicate_or_invalid_delivery_id", "Delivery identity must be host-derived and occur in exactly one producing step.", step_id=step_id)
            declarations[did] = item
            normalized_deliveries.append(item)
        declared_sources={n for d in normalized_deliveries for n in d["scope"].get("datasets",[])}
        if operation_only and set(dataset_inputs)!=declared_sources:
            return _error("operation_inputs", "Operation step must bind every exact declared source.",step_id=step_id)
        if mode=="independent" and not set(dataset_inputs).issubset(declared_sources):
            return _error("undeclared_step_input", "Every raw step input must belong to a declared business delivery.", step_id=step_id)
        step["required_deliveries"] = normalized_deliveries
        step["requirement_ids"] = sorted({d["requirement_id"] for d in normalized_deliveries})
        step["step_id"] = step_id
        step["combination_mode"] = mode
        step["dataset_inputs"] = dataset_inputs
        step["dataset_contract_ids"] = resolved_contract_ids
        step["required_evidence_step_ids"] = required_evidence
        normalized_steps.append(step)

    # Validate the complete graph before publishing an executable plan. Forward
    # references are valid; missing edges must not disappear in task projection.
    dependencies = {
        step["step_id"]: set(step["required_evidence_step_ids"])
        for step in normalized_steps
    }
    for step_id, required in dependencies.items():
        missing = required - dependencies.keys()
        if missing:
            return _error(
                "unknown_evidence_dependency",
                "Evidence dependencies must reference steps in this plan.",
                step_id=step_id,
                missing_step_ids=sorted(missing),
            )
    producers={step["step_id"]:any(d["kind"] not in OPEN_KINDS for d in step["required_deliveries"]) for step in normalized_steps}
    while dependencies:
        ready = {step_id for step_id, required in dependencies.items() if not required}
        if not ready:
            return _error(
                "cyclic_evidence_dependencies",
                "Evidence dependencies must form an acyclic graph.",
                blocked_step_ids=sorted(dependencies),
            )
        dependencies = {
            step_id: required - ready for step_id, required in dependencies.items()
            if step_id not in ready
        }

    for step in normalized_steps:
        if producers[step["step_id"]] and any(not producers[dep] for dep in step["required_evidence_step_ids"]):
            return _error("open_only_evidence_dependency", "A successful computation dependency requires a factual product.", step_id=step["step_id"])

    staged = None
    if answer_requirements is not None:
        from data_agent.agent.request_context import ORIGIN
        from data_agent.agent.request_context import _source
        from data_agent.agent.publication.contracts import ContractError
        staged = deepcopy(answer_requirements)
        active = {r.get("id"): r for r in staged if r.get("lifecycle_status") == "active" and r.get("origin") == ORIGIN}
        grouped: dict[str, list[dict[str, Any]]] = {}
        for delivery in declarations.values():
            rid = delivery["requirement_id"]
            if rid not in active:
                return _error("unknown_plan_requirement", "Plan deliveries must refer to active canonical user requirements.", requirement_id=rid)
            if active[rid].get("presentation_role") == "constraint":
                return _error("constraint_delivery_change", "A whole-answer constraint cannot introduce a separate execution delivery.", requirement_id=rid)
            if active[rid]["semantic_kind"] == "presentation" and delivery["kind"] not in {"interpretation", "limitation", "artifact", "chart"}:
                return _error("presentation_delivery_change", "A presentation preference cannot introduce a new computation goal.", requirement_id=rid)
            if active[rid]["semantic_kind"] == "knowledge" and delivery["kind"] != "knowledge":
                return _error("consultation_delivery_change", "A knowledge goal cannot become a data execution goal.", requirement_id=rid)
            if active[rid].get("scope_issue"):
                return _error("unresolved_business_scope", "The original business scope is unresolved.", requirement_id=rid, issue=active[rid]["scope_issue"])
            business = active[rid].get("business_scope", {})
            try:
                validate_business_scope(business)
            except (ValueError, TypeError) as exc:
                return _error("invalid_business_scope", str(exc), requirement_id=rid)
            scope = delivery["scope"]
            allowed_inputs = ((business_inputs or {}).get(rid, set(business.get('datasets', [])))
                if active[rid].get('request_root') else set(business.get('datasets', [])))
            if (business.get("datasets") and not set(scope.get("datasets", [])).issubset(allowed_inputs)
                    or business.get("metrics") and not set(scope.get("metrics", [])).issubset(business["metrics"])
                    or any(scope.get("parameters", {}).get(k) != v for k,v in business.get("parameters", {}).items())
                    or "quantity" in business and delivery["kind"]=="measurement" and scope.get("quantity") != business["quantity"]
                    or "operation" in business and scope.get("operation") != validate_business_scope(business).get("operation")):
                return _error("delivery_business_change", "Delivery cannot change the original sources, metrics, quantity or window.", requirement_id=rid)
            grouped.setdefault(rid, []).append(delivery)
        for rid, deliveries in grouped.items():
            if len(deliveries) > 32:
                return _error("too_many_goal_deliveries", "A goal may declare at most 32 necessary deliveries; no truncation is allowed.", requirement_id=rid)
            if canonical_history is not None:
                req = active[rid]
                try:
                    original = _source(canonical_history, req["source_message_ref"])
                    if original[req["source_start"]:req["source_end"]] != req["original_text"]:
                        raise ValueError("Original requirement text changed")
                except (ContractError, KeyError, TypeError, ValueError, OSError):
                    return _error("invalid_plan_requirement_origin", "The original user requirement cannot be verified in canonical history.", requirement_id=rid, fault_scope='turn', recoverability='stop')
            if active[rid].get("request_root"):
                continue  # Canonical execution steps declare outputs; they do not redefine user obligations.
            # A historical goal declaration cannot narrow its original source/metric set.
            factual = [d for d in deliveries if d["kind"] not in OPEN_KINDS | {"operation"}]
            business = active[rid].get("business_scope", {})
            if factual:
                declared = [d for d in deliveries if d["kind"] not in OPEN_KINDS]
                missing_sources = set(business.get("datasets", [])) - {n for d in declared for n in d["scope"].get("datasets", [])}
                missing_metrics = (set(business.get("metrics", [])) - {m for d in factual for m in d["scope"].get("metrics", [])}
                    if business.get("quantity") not in {"rows", "calendar_days"} else set())
                if missing_sources or missing_metrics:
                    return _error("incomplete_business_scope", "Declared products omit part of the explicit original business scope.",
                        requirement_id=rid, missing_datasets=sorted(missing_sources), missing_metrics=sorted(missing_metrics))
            deliveries.sort(key=lambda d: d["id"])
            signatures=[json.dumps({"kind":d["kind"],"scope":d["scope"]},sort_keys=True,ensure_ascii=False) for d in deliveries]
            if len(signatures)!=len(set(signatures)):
                return _error("duplicate_business_delivery", "Distinct required products need distinct business scopes or types, not different prose labels.", requirement_id=rid)
            existing = active[rid].get("necessary_deliveries")
            if existing is not None and existing != deliveries:
                old={d["id"]:d for d in existing}; new={d["id"]:d for d in deliveries}
                if any(new.get(did)!=d for did,d in old.items()):
                    return _error("necessary_delivery_change", "A replan cannot shrink or replace the declared delivery set. Change the original goal explicitly first.", requirement_id=rid)
                original_sources={n for d in existing for n in d["scope"].get("datasets",[])}
                windows=[{k:v for k,v in d["scope"].get("parameters",{}).items() if k!="chart_type"} for d in existing]
                additions=[d for d in deliveries if d["id"] not in old]
                if any(not set(d["scope"].get("datasets",[])).issubset(original_sources)
                       or {k:v for k,v in d["scope"].get("parameters",{}).items() if k!="chart_type"} not in windows for d in additions):
                    return _error("delivery_business_change", "An append must retain the original sources and business window.", requirement_id=rid)
                active[rid].setdefault("delivery_additions",[]).append({"requirement_revision":revision,"retained_ids":sorted(old),"added_ids":sorted(set(new)-set(old))})
            active[rid]["necessary_deliveries"] = deepcopy(deliveries)

    from jsonschema import Draft7Validator
    if structure_schemas is None:
        structure_schemas = _structure_schemas(_structure_schema_key())
    shape_errors=list(Draft7Validator(structure_schemas[1]).iter_errors(plan))
    if shape_errors:
        return _error("invalid_plan_shape", "Plan does not satisfy its published structure contract.",
                      fields=[{"path":list(e.path),"reason":e.message} for e in shape_errors])
    normalized["method_plan"] = normalized_steps
    # The content digest distinguishes re-used external plan/step names. It is
    # captured before dispatch, never inferred from a model completion label.
    identity = {k: v for k, v in normalized.items() if k not in {"id", "created_at", "review_status", "plan_sha256", "requirement_revision"}}
    for step in identity["method_plan"]:
        step.pop("plan_id", None)
    digest = "sha256:" + hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    normalized.setdefault("id", "plan_" + digest[7:31])
    if not isinstance(normalized["id"], str) or not normalized["id"].strip() or len(normalized["id"]) > 128:
        return _error("invalid_plan_id", "Plan identity must be a bounded non-empty string.")
    normalized["plan_sha256"] = digest
    for step in normalized_steps:
        step["plan_id"] = normalized["id"]
    normalized["review_status"] = "executable"
    return ContractValidationResult(True, plan=normalized, requirements=staged)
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
    parameters["catalog_output"]={"enum":["datasets","transform_history","skills","mcp_servers","mcp_health"]}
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
    "list_mcp_servers": ("servers","health"),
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
    "list_mcp_servers":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["table"],"parameters":{}},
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
    "what_if_simulation":{"version":"native_business_product.v1","adapter":"data_agent.agent.publication.native.resolve_native_products","kinds":["scenario"],"parameters":{"mode":"simulation_mode","goal_pct":"goal_pct","constraints":"allocation_constraints"}},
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
