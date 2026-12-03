from __future__ import annotations
from typing import Callable, Optional

import inspect
import json
import re
import time
from collections import OrderedDict
from contextvars import copy_context
from threading import Lock
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, get_type_hints, get_origin, get_args, Union
from types import UnionType


@lru_cache(maxsize=1)
def _executable_argument_validator_class():
    """Reuse only the schema-independent validator type, never tool validity."""
    from jsonschema import Draft7Validator, validators

    import math
    checker = Draft7Validator.TYPE_CHECKER
    checker = checker.redefine('integer', lambda checker, value: type(value) is int)
    checker = checker.redefine('number', lambda checker, value:
        Draft7Validator.TYPE_CHECKER.is_type(value, 'number')
        and (not isinstance(value, float) or math.isfinite(value)))
    return validators.extend(Draft7Validator, type_checker=checker)


# === ToolResult: structured return value ===

@dataclass
class ArtifactRef:
    """Reference to a file artifact produced by a tool."""
    path: str
    type: str  # "chart" | "file" | "analysis"
    description: str = ""


@dataclass
class ToolResult:
    """Structured return value for all tools.

    The provider and receipt retain the complete native structure. Public
    CLI/Web progress uses the host product projection, not this raw context.
    Plain string results are wrapped via ``ToolResult.from_str()``.
    """
    summary: str
    data: dict[str, Any] | None = None
    artifacts: list[ArtifactRef] | None = None
    suggested_next: str | None = None

    def __post_init__(self):
        # Normalize once: consumers never classify display prose separately.
        if self.data is None:
            try:
                value = json.loads(self.summary)
            except (TypeError, ValueError):
                value = None
            if isinstance(value, dict):
                self.data = value
        if self.is_error:
            self.data = dict(self.data)
            self.data.setdefault("code", self.data.get("error_type") or "tool_execution_error")
            self.data.setdefault("error_type", self.data["code"])
            self.data.setdefault("phase", "execution")
            self.data.setdefault("fault_scope", "turn")
            self.data.setdefault("recoverability", "stop")
            self.data.setdefault("path", [])
            self.summary = json.dumps(self.data, ensure_ascii=False)

    @classmethod
    def from_execution_error(cls, error: Exception) -> "ToolResult":
        from data_agent.agent.publication.contracts import ContractError
        if isinstance(error, ContractError):
            data = error.as_tool_error(phase="execution")
        else:
            data = {"error": str(error), "error_type": getattr(error, "code", None) or "execution_failed",
                    "phase": "execution", "fault_scope": "turn", "recoverability": "stop"}
        return cls.from_str(json.dumps(data, ensure_ascii=False))

    @property
    def is_error(self) -> bool:
        return isinstance(self.data, dict) and bool(self.data.get("error") or self.data.get("error_type"))

    @staticmethod
    def from_str(s: str) -> "ToolResult":
        # Preserve native JSON for the provider, original receipt and product
        # verification. Public progress is projected by its existing owner.
        try:
            parsed = json.loads(s)
        except (TypeError, ValueError, json.JSONDecodeError):
            parsed = None
        if parsed is None and re.match(r"^Error(?:\b|:)", s.lstrip(), re.I):
            parsed = {"error": s, "error_type": "tool_execution_error"}
            s = json.dumps(parsed, ensure_ascii=False)
        return ToolResult(summary=s, data=parsed if isinstance(parsed, dict) else None)

    def to_cli(self) -> str:
        return self.summary

    def to_web(self) -> dict[str, Any]:
        if self.is_error:
            correction = self.data["recoverability"] == "correct_proposal"
            return {"summary": "本次工具参数需要校正，尚未完成相关执行。" if correction else "本次工具调用未完成；已核结果仍保留，未完成项不代表有效结论。",
                    "status": "failed"}
        result: dict[str, Any] = {"summary": self.summary}
        if self.data is not None:
            result["data"] = self.data
        if self.artifacts:
            result["artifacts"] = [
                {"path": a.path, "type": a.type, "description": a.description}
                for a in self.artifacts
            ]
        if self.suggested_next:
            result["suggested_next"] = self.suggested_next
        return result

    def __str__(self) -> str:
        return self.to_cli()


def _artifact_from_chart_saved(summary: str) -> ArtifactRef | None:
    match = re.search(r"Chart saved:\s*(sessions\/\S+?\.html|charts\/\S+?\.html)", summary or "")
    if not match:
        return None
    path = match.group(1)
    name = path.rsplit("/", 1)[-1].replace(".html", "")
    name = re.sub(r"_[a-f0-9]{6}$", "", name)
    return ArtifactRef(path=path, type="chart", description=name)


@dataclass
class ToolCapability:
    """Metadata that lets analysis workflows reason about tool abilities."""

    capability_id: str
    category: str = ""
    problem_types: list[str] = field(default_factory=list)
    input_contract: dict[str, Any] = field(default_factory=dict)
    output_contract: dict[str, Any] = field(default_factory=dict)
    evidence_fields: list[str] = field(default_factory=list)
    risk_level: str = "low"
    requires_confirmation: bool = False
    dependencies: list[str] = field(default_factory=list)
    fallback_tools: list[str] = field(default_factory=list)

    @staticmethod
    def from_dict(data: dict[str, Any] | None) -> "ToolCapability | None":
        if not data:
            return None
        return ToolCapability(
            capability_id=str(data.get("capability_id") or ""),
            category=str(data.get("category") or ""),
            problem_types=list(data.get("problem_types") or []),
            input_contract=dict(data.get("input_contract") or {}),
            output_contract=dict(data.get("output_contract") or {}),
            evidence_fields=list(data.get("evidence_fields") or []),
            risk_level=str(data.get("risk_level") or "low"),
            requires_confirmation=bool(data.get("requires_confirmation", False)),
            dependencies=list(data.get("dependencies") or []),
            fallback_tools=list(data.get("fallback_tools") or []),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability_id": self.capability_id,
            "category": self.category,
            "problem_types": self.problem_types,
            "input_contract": self.input_contract,
            "output_contract": self.output_contract,
            "evidence_fields": self.evidence_fields,
            "risk_level": self.risk_level,
            "requires_confirmation": self.requires_confirmation,
            "dependencies": self.dependencies,
            "fallback_tools": self.fallback_tools,
        }


def _to_tool_result(result: Any) -> ToolResult:
    """Normalize any tool return to ToolResult."""
    if isinstance(result, ToolResult):
        return result
    summary = str(result)
    if isinstance(result, dict):
        # Preserve native mappings on the same result contract; keep the CLI summary.
        return ToolResult(summary=summary, data=result)
    artifact = _artifact_from_chart_saved(summary)
    if artifact:
        return ToolResult(summary=summary, data={"artifact_path": artifact.path}, artifacts=[artifact])
    return ToolResult.from_str(summary)


class ToolTimeoutError(Exception):
    pass


# === Default error recovery hint ===


# === Tool groups and phases ===

# Write-capability categories that mutate shared state (workspace, state, filesystem).
_WRITE_CATEGORIES: frozenset[str] = frozenset({
    "data_transform", "data_write", "artifact", "evidence",
    "visualization", "fallback", "confirmation",
    "workflow", "interaction.confirmation", "analysis_artifact", "analysis_control",
})


def _is_read_only(tool_def) -> bool:
    """Determine if a tool is safe for parallel execution based on its capability metadata.

    A tool is read-only if:
    - Its ToolCapability has risk_level == "low" AND category not in _WRITE_CATEGORIES
    - OR it has no capability defined AND it's not in the known write-tools list
    """
    cap = tool_def.capability
    if cap is not None:
        # A producer that may return a real operation effect mutates shared
        # state even when its descriptive category also supports reads.
        if 'operation' in (cap.output_contract or {}).get('kinds', []):
            return False
        if cap.risk_level != "low":
            return False
        if cap.category in _WRITE_CATEGORIES:
            return False
        # Tools that require confirmation are never read-only
        if cap.requires_confirmation:
            return False
        return True

    # Fallback: no capability metadata — check against known write-tools
    known_write = {
        "load_data", "reload_data", "load_sql", "export_data",
        "transform_data", "derive_field", "run_python",
        "ask_user_question", "create_chart",
        "record_data_requirement", "record_analysis_spec",
        "record_evidence_record",
        "start_analysis", "continue_analysis", "withdraw_current_analysis", "replace_current_analysis_source", "propose_hypotheses",
        "clean_data", "apply_type_conversion",
    }
    return tool_def.name not in known_write


def get_read_only_tools(registry_instance: ToolRegistry, *, for_parallel: bool = False) -> frozenset[str]:
    """Compute the set of read-only tool names from registry metadata."""
    registry_instance._ensure_discovered()
    return frozenset(
        name for name, tool in registry_instance._tools.items()
        if _is_read_only(tool) and (not for_parallel or tool.capability is not None and tool.declare is None)
    )


# Lazy-evaluated module-level accessor for read-only tools.
# Use get_read_only_tools(registry) for fresh computation, or READ_ONLY_TOOLS for cached.
READ_ONLY_TOOLS: frozenset[str] = frozenset()  # Populated lazily

TOOL_GROUPS: dict[str, set[str]] = {
    "core": {
        "load_data", "load_sql", "list_data", "export_data",
        "transform_data", "derive_field",
        "run_python", "ask_user_question", "create_chart",
        "start_analysis", "continue_analysis", "withdraw_current_analysis", "replace_current_analysis_source", "propose_hypotheses",
        "tool_search",
        "record_data_requirement", "record_analysis_spec",
        "record_evidence_record",
    },
    "eda": {
        "analyze_time_series", "correlation_analysis",
        "distribution_analysis", "segmentation_analysis", "cohort_analysis",
        "quick_profile",
        "describe_dataset", "preview_data",
        "compare_periods", "top_n",
        "contribute_decomposition", "funnel_analysis",
        "synthesize_time_series",
        "interpret_dataset",
    },
    "ml": {
        "regression_analysis", "classification", "forecast",
        "shap_analysis",
        "derive_features",
        "what_if_simulation",
    },
    "stats": {
        "ab_test", "causal_analysis", "attribution_analysis",
        "contribute_decomposition",
    },
    "clean": {
        "suggest_column_types", "apply_type_conversion", "clean_data",
    },
    "materials": {
        "list_skills",
    },
    "conversation_query": {
        "get_analysis_summary",
    },
}


def _cap(
    capability_id: str,
    category: str,
    problem_types: list[str],
    *,
    evidence_fields: list[str] | None = None,
    input_contract: dict[str, Any] | None = None,
    risk_level: str = "low",
    requires_confirmation: bool = False,
    dependencies: list[str] | None = None,
    fallback_tools: list[str] | None = None,
) -> ToolCapability:
    return ToolCapability(
        capability_id=capability_id,
        category=category,
        problem_types=problem_types,
        evidence_fields=evidence_fields or [],
        input_contract=input_contract or {},
        risk_level=risk_level,
        requires_confirmation=requires_confirmation,
        dependencies=dependencies or [],
        fallback_tools=fallback_tools or [],
    )


DEFAULT_TOOL_CAPABILITIES: dict[str, ToolCapability] = {
    "list_data": _cap("data.list", "data_view", ["data_understanding"]),
    "preview_data": _cap("data.preview", "data_view", ["data_understanding"]),
    "describe_dataset": _cap("data.describe", "profile", ["data_understanding"], evidence_fields=["schema", "rows", "columns"]),
    "quick_profile": _cap("data.profile", "profile", ["data_understanding", "quality"], evidence_fields=["shape", "columns", "quality", "column_diagnostics"]),
    "detect_data_quality": _cap("data.quality", "quality", ["quality"], evidence_fields=["missingness", "duplicates", "outliers"]),
    "compare_periods": _cap("analysis.period_compare", "trend", ["trend", "attribution"], evidence_fields=["period_a", "period_b", "observation"]),
    "analyze_time_series": _cap("analysis.time_series", "trend", ["trend", "monitoring"], evidence_fields=["trend", "window_comparisons", "autocorrelation", "seasonality", "observation"]),
    "contribute_decomposition": _cap("analysis.dimension_decomposition", "decomposition", ["attribution", "diagnosis"], evidence_fields=["drivers", "contribution"]),
    "top_n": _cap("analysis.top_n", "data_transform", ["ranking", "diagnosis"], evidence_fields=["dimension", "metric"]),
    "funnel_analysis": _cap("analysis.funnel", "funnel", ["funnel", "conversion"], evidence_fields=["steps", "conversion_rate", "dropoff"]),
    "cohort_analysis": _cap("analysis.cohort", "retention", ["retention", "lifecycle"], evidence_fields=["cohort", "retention_rate"]),
    "correlation_analysis": _cap("analysis.correlation", "relationship", ["drivers", "relationship"], evidence_fields=["correlation_matrix", "pairwise_counts", "method"]),
    "synthesize_time_series": _cap("analysis.multi_file_time_synthesis", "data_transform", ["trend", "relationship", "multi_file"], evidence_fields=["source_identities", "coverage", "missing_aligned_dates"], input_contract={"dataset_argument_separators": {"datasets": ","}}),
    "ab_test": _cap("analysis.experiment", "experiment", ["evaluation", "causal"], evidence_fields=["groups", "test", "method"], risk_level="medium"),
    "causal_analysis": _cap("analysis.causal", "causal", ["causal", "evaluation"], evidence_fields=["did_effect", "assumptions", "cell_counts"], risk_level="high"),
    "attribution_analysis": _cap("analysis.attribution", "attribution", ["attribution", "diagnosis"], evidence_fields=["estimates", "bivariate_associations", "observation", "limitations"]),
    "forecast": _cap("analysis.forecast", "prediction", ["prediction", "monitoring"], evidence_fields=["forecast", "backtest", "interval", "observation"], risk_level="medium"),
    "regression_analysis": _cap("analysis.regression", "modeling", ["drivers", "prediction"], evidence_fields=["metrics", "feature_importance", "method", "validation"]),
    "classification": _cap("analysis.classification", "modeling", ["prediction", "segmentation"], evidence_fields=["metrics", "class_metrics", "label_mapping", "method", "validation"], risk_level="medium"),
    "run_python": _cap("fallback.python", "fallback", ["custom"], risk_level="medium"),
    "ask_user_question": _cap("interaction.confirmation", "confirmation", ["confirmation"], risk_level="low"),
    "record_data_requirement": _cap("artifact.data_requirement", "analysis_artifact", ["planning"], evidence_fields=["required_data", "limitations"]),
    "record_analysis_spec": _cap("artifact.analysis_spec", "analysis_artifact", ["planning"], evidence_fields=["method_plan", "limitations"]),
    "record_evidence_record": _cap("artifact.evidence_record", "evidence", ["evidence"], evidence_fields=["claim", "method", "confidence"]),
    "create_chart": _cap("visual.chart", "visualization", ["report", "exploration"], evidence_fields=["chart"]),
}

# Tool name → group mapping (reverse lookup, built lazily)
_TOOL_TO_GROUP: dict[str, str] = {}


def _build_tool_to_group() -> dict[str, str]:
    if not _TOOL_TO_GROUP:
        for group, tools in TOOL_GROUPS.items():
            for t in tools:
                _TOOL_TO_GROUP[t] = group
    return _TOOL_TO_GROUP


def field_uses(**roles):
    """Combine fields already selected by a producer, without inferring roles."""
    result = {}
    for role, columns in roles.items():
        for column in columns:
            if column:
                result.setdefault(column, set()).add(role)
    return result


# Execution domains are part of the native tool contract, never inferred from
# the user's wording or from the first batch of model proposals.
EXECUTION_DOMAINS = {
    **dict.fromkeys(('load_data', 'reload_data', 'load_sql'), 'data_input'),
    **dict.fromkeys(('describe_dataset', 'preview_data', 'quick_profile', 'detect_data_quality',
                     'assess_readiness', 'interpret_dataset', 'suggest_column_types'), 'inspection'),
    **dict.fromkeys(('analyze_time_series', 'compare_periods', 'correlation_analysis',
                     'distribution_analysis', 'segmentation_analysis', 'cohort_analysis',
                     'contribute_decomposition', 'funnel_analysis', 'top_n', 'curve_fitting'), 'description'),
    **dict.fromkeys(('ab_test', 'causal_analysis', 'attribution_analysis'), 'inference'),
    **dict.fromkeys(('regression_analysis', 'classification', 'forecast', 'shap_analysis'), 'modeling'),
    **dict.fromkeys(('transform_data', 'derive_field', 'derive_features', 'clean_data',
                     'apply_type_conversion', 'synthesize_time_series'), 'transformation'),
    'what_if_simulation': 'simulation', 'create_chart': 'chart', 'export_data': 'data_export',
    'run_python': 'python',
    'propose_hypotheses': 'hypotheses', 'record_evidence_record': 'research',
    **dict.fromkeys(('record_data_requirement', 'record_analysis_spec'), 'research'),
    **dict.fromkeys(('list_data', 'list_files', 'list_skills', 'get_analysis_summary'), 'reference'),
    'read_file': 'file_read', 'ask_user_question': 'confirmation',
    **dict.fromkeys(('start_analysis', 'continue_analysis', 'withdraw_current_analysis',
                     'replace_current_analysis_source'), 'business_change'),
}


class ToolDefinition:
    __slots__ = ("name", "description", "func", "parameters", "origin", "recovery_hint", "capability", "declare", "input_fields")

    def __init__(
        self,
        name: str,
        description: str,
        func: Callable,
        parameters: dict,
        origin: str = "native",
        recovery_hint: str = "",
        capability: ToolCapability | dict[str, Any] | None = None,
    ):
        self.name = name
        self.description = description
        self.func = func
        self.parameters = parameters
        self.origin = origin
        self.recovery_hint = recovery_hint
        self.capability = ToolCapability.from_dict(capability) if isinstance(capability, dict) else capability
        self.declare = None
        self.input_fields = None

    def argument_schema(self) -> dict:
        """One executable schema, constrained by the actual callable signature."""
        from copy import deepcopy
        import inspect
        schema = deepcopy(self.parameters)
        signature = inspect.signature(self.func)
        # A callable's None default is an actual supported omission value.
        # Keep the SDK and re-read of effective dispatch arguments consistent,
        # including semantic overrides with an enum that omits None.
        for name, parameter in signature.parameters.items():
            prop = schema.get('properties', {}).get(name)
            if parameter.default is not None or not isinstance(prop, dict):
                continue
            declared_type = prop.get('type')
            types = declared_type if isinstance(declared_type, list) else [declared_type]
            if (declared_type is not None and 'null' not in types
                    or 'enum' in prop and None not in prop['enum']):
                schema['properties'][name] = {'anyOf': [prop, {'type':'null'}]}
        if not any(p.kind == inspect.Parameter.VAR_KEYWORD for p in signature.parameters.values()):
            schema["additionalProperties"] = False
        return schema

    @property
    def execution_domain(self) -> str | None:
        return EXECUTION_DOMAINS.get(self.name) if self.origin == 'native' else None

    def effective_arguments(self, arguments):
        signature = inspect.signature(self.func)
        bound = signature.bind(**arguments)
        bound.apply_defaults()
        return {**{name: value for name, value in bound.arguments.items()
                   if signature.parameters[name].kind is not inspect.Parameter.VAR_KEYWORD},
                **next((value for name, value in bound.arguments.items()
                        if signature.parameters[name].kind is inspect.Parameter.VAR_KEYWORD), {})}

    def argument_errors(self, params, *, partial=False) -> list[dict]:
        import inspect
        schema = self.argument_schema()
        if partial:
            schema.pop("required", None)
        errors = []
        # Executable integer arguments must match the Python callable contract.
        # JSON Schema otherwise accepts 1.0, which reaches tools as a float.
        validator = _executable_argument_validator_class()
        for error in validator(schema).iter_errors(params):
            if error.validator == 'additionalProperties' and isinstance(error.instance, dict):
                unknown = sorted(k for k in error.instance if k not in error.schema.get('properties', {})
                    and not any(re.search(pattern,k) for pattern in error.schema.get('patternProperties', {})))
                if unknown:
                    errors.extend({'path':list(error.absolute_path)+[key], 'message':'Undeclared argument field.'} for key in unknown)
                    continue
            errors.append({'path':list(error.absolute_path), 'message':error.message})
        if isinstance(params, dict):
            signature = inspect.signature(self.func)
            try:
                (signature.bind_partial if partial else signature.bind)(**params)
            except TypeError as exc:
                errors.append({"path": [], "message": str(exc)})
        return errors

    def to_llm_schema(self, *, bound_parameters=None) -> dict:
        from copy import deepcopy
        desc = self.explanation()
        if self.origin != "native":
            desc = f"[{self.origin}] {desc}"
        schema = self.argument_schema()
        if bound_parameters:
            errors = self.argument_errors(bound_parameters, partial=True)
            if errors:
                raise ValueError("Invalid accepted method parameters: " + json.dumps(errors, ensure_ascii=False))
            # Accepted parameters are host-owned. Omission is legal; an explicit
            # conflicting value cannot silently replace the accepted choice.
            schema["required"] = [k for k in schema.get("required", []) if k not in bound_parameters]
            for key, value in bound_parameters.items():
                schema.setdefault("properties", {}).setdefault(key, {})["const"] = deepcopy(value)
        return {
            "name": self.name,
            "description": desc,
            "parameters": schema,
        }

    def explanation(self) -> str:
        """One description source for SDK and discovery, with existing metadata."""
        desc = self.description
        cap = self.capability
        if cap:
            meaning = {k: v for k, v in {
                'problem_types': cap.problem_types, 'input_contract': cap.input_contract,
                'output_contract': cap.output_contract, 'evidence_fields': cap.evidence_fields,
                'dependencies': cap.dependencies}.items() if v}
            if 'output_contract' in meaning:
                # Dispatch pointers belong to the host Registry. The model
                # still sees every output kind, parameter, proof and boundary.
                meaning['output_contract'] = {key: value for key, value in cap.output_contract.items()
                                              if key not in {'adapter', 'effect_adapter'}}
            meaning.update(requires_confirmation=cap.requires_confirmation, risk_level=cap.risk_level)
            desc += '\n能力与前提：' + json.dumps(meaning,ensure_ascii=False,separators=(',',':'))
        return desc


def _python_type_to_json(py_type: type) -> str:
    mapping = {
        str: "string",
        int: "integer",
        float: "number",
        bool: "boolean",
        list: "array",
        dict: "object",
    }
    return mapping.get(py_type, "string")


def _build_schema(func: Callable) -> dict:
    """从函数签名自动构建 JSON Schema parameters。"""
    sig = inspect.signature(func)
    properties: dict[str, Any] = {}
    required: list[str] = []
    try:
        hints = get_type_hints(func)
    except (NameError, TypeError):
        hints = {}

    for pname, param in sig.parameters.items():
        if pname in ("self", "cls"):
            continue

        annotation = hints.get(pname, param.annotation)
        if annotation is inspect.Parameter.empty:
            json_type = "string"
        else:
            origin = get_origin(annotation)
            if origin in {Union, UnionType}:
                json_type = list(dict.fromkeys("null" if part is type(None) else _python_type_to_json(get_origin(part) or part)
                                                for part in get_args(annotation)))
            else:
                json_type = _python_type_to_json(origin or annotation)

        prop: dict[str, Any] = {"type": json_type}
        if annotation is Any:
            prop = {}
        properties[pname] = prop

        if param.default is inspect.Parameter.empty:
            required.append(pname)

    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
    }
    if required:
        schema["required"] = required
    return schema


# === Tool contract identity ===

def _code_identity(value: Any) -> list:
    """Complete code data, independent of object sharing/reference counts."""
    from types import CodeType
    import struct
    from data_agent.agent.publication.contracts import encode
    if isinstance(value, CodeType):
        names = ('co_argcount', 'co_posonlyargcount', 'co_kwonlyargcount',
            'co_nlocals', 'co_stacksize', 'co_flags', 'co_code', 'co_consts',
            'co_names', 'co_varnames', 'co_filename', 'co_name', 'co_qualname',
            'co_firstlineno', 'co_linetable', 'co_exceptiontable',
            'co_freevars', 'co_cellvars')
        return ['python_code_contract.v1',
            {name: _code_identity(getattr(value, name)) for name in names}]
    if value is None:
        return ['none']
    if value is Ellipsis:
        return ['ellipsis']
    if type(value) is bool:
        return ['bool', value]
    if type(value) is int:
        return ['int', hex(value)]
    if type(value) is float:
        return ['float64', struct.pack('>d', value).hex()]
    if type(value) is complex:
        return ['complex128', struct.pack('>dd', value.real, value.imag).hex()]
    if type(value) is str:
        return ['str_utf8_surrogatepass', value.encode('utf-8', 'surrogatepass').hex()]
    if type(value) is bytes:
        return ['bytes', value.hex()]
    if type(value) is tuple:
        return ['tuple', [_code_identity(item) for item in value]]
    if type(value) is frozenset:
        return ['frozenset', sorted((_code_identity(item) for item in value), key=encode)]
    if type(value) is slice:
        return ['slice', [_code_identity(value.start), _code_identity(value.stop), _code_identity(value.step)]]
    # A future unsupported constant cannot silently lose identity fields.
    raise TypeError('Unsupported executable code constant: ' + type(value).__name__)


# This private bounded cache holds only fingerprints of exact immutable
# CodeType objects. Live schemas, owners, capabilities, request state, source
# versions and budgets are never cached here.
_code_digests: "OrderedDict[int, tuple[object, str]]" = OrderedDict()
_code_digest_lock = Lock()


def _code_digest(code) -> str | None:
    from types import CodeType
    import hashlib
    from data_agent.agent.publication.contracts import encode
    if type(code) is not CodeType:
        return hashlib.sha256(encode(_code_identity(code)).encode('utf-8')).hexdigest()
    with _code_digest_lock:
        key = id(code)
        cached = _code_digests.get(key)
        if cached is not None and cached[0] is code:
            _code_digests.move_to_end(key)
            return cached[1]
        fingerprint = hashlib.sha256(encode(_code_identity(code)).encode('utf-8')).hexdigest()
        _code_digests[key] = (code, fingerprint)
        if len(_code_digests) > 256:
            _code_digests.popitem(last=False)
        return fingerprint


def _code_owner(callable_value):
    """Module, qualified name and executable fingerprint of one tool owner."""
    if callable_value is None:
        return None
    value = getattr(callable_value, '__func__', callable_value)
    code = getattr(value, '__code__', None)
    if code is None:
        code = getattr(getattr(type(value), '__call__', None), '__code__', None)
    implementation = inspect.unwrap(value)
    implementation_code = getattr(implementation, '__code__', code)
    if code is not None and implementation_code is not code:
        from data_agent.agent.publication.contracts import encode
        identity = [_code_digest(code), _code_digest(implementation_code)]
        import hashlib
        fingerprint = hashlib.sha256(encode(identity).encode('utf-8')).hexdigest()
    else:
        fingerprint = _code_digest(code) if code is not None else None
    return {'module': getattr(value, '__module__', type(value).__module__),
            'qualname': getattr(value, '__qualname__', type(value).__qualname__),
            'code_sha256': fingerprint}


def tool_contract(definition: ToolDefinition) -> dict:
    """The complete real contract: schema, origin, capability, owners, defaults."""
    capability = definition.capability
    contract = {'definition': definition.to_llm_schema(), 'origin': definition.origin,
            'capability': capability.to_dict() if capability is not None else None,
            'execution_domain': definition.execution_domain,
            'owners': {name: _code_owner(getattr(definition, name)) for name in ('func', 'declare', 'input_fields')}}
    contract['defaults'] = {name: param.default for name, param in inspect.signature(definition.func).parameters.items()
                            if param.default is not inspect.Parameter.empty}
    return contract


def tool_contract_fingerprints(names) -> dict[str, str]:
    """Digest of each offered tool's real owner contract at one request frame."""
    from data_agent.agent.publication.contracts import digest, encode
    return {name: digest(encode(tool_contract(registry.get(name))))
            for name in names if registry.get(name) is not None}


def canonical_action_arguments(context, name: str, arguments: dict) -> dict:
    """The producer's own effective action, fixed before admission identity.

    A chart without an explicit source takes the original producer's default
    selection here, so admission and the receipt name the same source.
    """
    if name == 'create_chart':
        from data_agent.tools.visualization import chart_input_arguments
        return chart_input_arguments(context, arguments)
    return arguments


class ToolRegistry:
    """工具注册中心，管理所有可用工具。支持按需加载和中间件钩子。"""

    def __init__(self):
        self._tools: dict[str, ToolDefinition] = {}
        self._timeouts: dict[str, int] = {}
        self._default_timeout: int = 60
        self._discovered: bool = False
        # 按需加载状态
        self._active_groups: set[str] = {"core"}
        # Middleware hooks
        self._before_hooks: list[Callable] = []
        self._after_hooks: list[Callable] = []
        self._capabilities: dict[str, ToolCapability] = {}

    def _ensure_discovered(self) -> None:
        """惰性发现：首次访问工具列表时自动扫描 tools 包。"""
        if self._discovered:
            return
        self._discovered = True
        try:
            from data_agent.tools import discover_tools
            discover_tools()
        except Exception:
            pass

    # === Middleware ===

    def add_before_hook(self, hook: Callable) -> None:
        """注册工具执行前钩子。hook(name: str, params: dict) -> None"""
        self._before_hooks.append(hook)

    def add_after_hook(self, hook: Callable) -> None:
        """注册工具执行后钩子。hook(name: str, params: dict, result: ToolResult, duration_ms: float) -> None"""
        self._after_hooks.append(hook)

    # === Group activation ===

    def activate_groups(self, groups: set[str]) -> None:
        """激活指定的工具分组。"""
        self._get_active_groups().update(groups - {"core"})


    def reset_groups(self) -> None:
        """重置活跃工具分组为默认状态（仅 core）。应在每轮 turn 开始时调用。

        只重置分组路由，不清 turn_state：重置发生在预算状态已装配的
        turn 准备阶段，连带清空会让预算守卫整轮失效（P7-L3/B06）。
        """
        ctx = self._current_context()
        if ctx is not None:
            ctx.reset_tool_groups()
            return
        self._active_groups = {"core"}

    def _current_context(self):
        try:
            from data_agent.agent.context import get_current_context
            return get_current_context()
        except Exception:
            return None

    def _get_active_groups(self) -> set[str]:
        ctx = self._current_context()
        if ctx is not None:
            return ctx.active_tool_groups
        return self._active_groups


    def _active_tool_names(self) -> set[str]:
        """获取当前活跃的所有工具名称。"""
        self._ensure_discovered()
        lookup = _build_tool_to_group()
        active_groups = self._get_active_groups()
        names: set[str] = set()
        for tool_name in self._tools:
            group = lookup.get(tool_name, "core")
            if group in active_groups:
                names.add(tool_name)
        # 未在分组中定义的本地工具默认包含
        for tool_name in self._tools:
            if tool_name not in lookup:
                names.add(tool_name)
        return names

    def active_definitions(self) -> list[dict]:
        """返回当前活跃工具的 LLM schema 定义列表。"""
        active_names = self._active_tool_names()
        return [
            t.to_llm_schema()
            for t in self._tools.values()
            if t.name in active_names
        ]

    def expand_from_tool_call(self, tool_name: str) -> None:
        """根据 LLM 调用的工具名称，自动扩展相关工具分组。"""
        lookup = _build_tool_to_group()
        group = lookup.get(tool_name)
        active = self._get_active_groups()
        if group and group not in active:
            active.add(group)

    # === Registration ===

    def register(
        self,
        name: Optional[str] = None,
        description: Optional[str] = None,
        parameters: Optional[dict] = None,
        schema_overrides: Optional[dict[str, dict]] = None,
        recovery_hint: Optional[str] = None,
        capability: ToolCapability | dict[str, Any] | None = None,
        output_contract: dict[str, Any] | None = None,
        declare: Callable | None = None,
        input_fields: Callable | None = None,
    ) -> Callable:
        """装饰器，注册一个工具函数。

        schema_overrides: 可选的参数增强，格式 {"param_name": {"description": "...", "enum": [...]}}
        仅在未手动提供 parameters 时生效，会 merge 到自动生成的 schema 中。
        recovery_hint: 可选的工具自定义错误恢复提示。
        """

        def decorator(func: Callable) -> Callable:
            tool_name = name or func.__name__
            tool_desc = description or func.__doc__ or "No description"
            tool_params = parameters or _build_schema(func)
            # 将 schema_overrides merge 到自动生成的 properties 中
            if schema_overrides and not parameters:
                props = tool_params.get("properties", {})
                for pname, override in schema_overrides.items():
                    if pname in props:
                        props[pname].update(override)
            from functools import wraps
            signature = inspect.signature(func)
            require_call = self._require_current_call

            @wraps(func)
            def native_entry(*args, **kwargs):
                # The exported callable is the same registered producer. Direct
                # calls recheck the original request before any source read or
                # effect, including the actual timeout worker's entry.
                if tool_name != 'tool_search':
                    bound = signature.bind(*args, **kwargs)
                    bound.apply_defaults()
                    require_call(tool_name, dict(bound.arguments))
                from data_agent.agent.operation_contracts import INPUT_OPERATIONS
                if tool_name in INPUT_OPERATIONS:
                    from data_agent.tools.data_io import _commit_input_result
                    return _commit_input_result(lambda: func(*args, **kwargs))
                return func(*args, **kwargs)

            self._tools[tool_name] = ToolDefinition(
                name=tool_name,
                description=tool_desc,
                func=native_entry,
                parameters=tool_params,
                origin="native",
                recovery_hint=recovery_hint or "",
                capability=capability or DEFAULT_TOOL_CAPABILITIES.get(tool_name),
            )
            self._tools[tool_name].declare = declare
            self._tools[tool_name].input_fields = input_fields
            if output_contract is not None:
                from copy import deepcopy
                cap=deepcopy(self._tools[tool_name].capability) or ToolCapability(capability_id="analysis."+tool_name)
                cap.output_contract=deepcopy(output_contract)
                self._tools[tool_name].capability=cap
            if self._tools[tool_name].capability is not None:
                self._capabilities[tool_name] = self._tools[tool_name].capability
            return native_entry

        return decorator


    def set_capability(self, tool_name: str, capability: ToolCapability | dict[str, Any]) -> None:
        cap = ToolCapability.from_dict(capability) if isinstance(capability, dict) else capability
        if cap is None:
            return
        self._capabilities[tool_name] = cap
        if tool_name in self._tools:
            self._tools[tool_name].capability = cap

    def capability_for(self, tool_name: str) -> dict[str, Any] | None:
        cap = self._capabilities.get(tool_name)
        if cap is None and tool_name in DEFAULT_TOOL_CAPABILITIES:
            cap = DEFAULT_TOOL_CAPABILITIES[tool_name]
        return cap.to_dict() if cap else None

    def capability_definitions(self, active_only: bool = False) -> list[dict[str, Any]]:
        self._ensure_discovered()
        names = self._active_tool_names() if active_only else set(self._tools)
        results = []
        for name in sorted(names):
            cap = self.capability_for(name)
            if cap:
                cap = dict(cap)
                cap["tool_name"] = name
                results.append(cap)
        return results

    def tools_for_capability(self, capability_id: str) -> list[str]:
        matches = []
        for cap in self.capability_definitions(active_only=False):
            if cap.get("capability_id") == capability_id:
                matches.append(cap["tool_name"])
        return matches

    # === Execution ===

    def set_timeout(self, name: str, seconds: int) -> None:
        """设置指定工具的超时时间（秒）。"""
        self._timeouts[name] = seconds

    def get(self, name: str) -> Optional[ToolDefinition]:
        return self._tools.get(name)

    def _require_current_call(self, name: str, params: dict[str, Any]) -> None:
        from data_agent.agent.publication.contracts import ContractError,encode
        from data_agent.agent.publication.turns import current_turn_owner
        loop, frame = current_turn_owner()
        frame.require_offered_tool(loop, self, name)
        if name != 'tool_search':
            admission = getattr(loop, '_native_admission_state', None)
            dispatch = admission[2] if admission and len(admission) == 3 and admission[0] is frame else None
            definition = self.get(name)
            try:
                matched=(isinstance(dispatch,dict) and dispatch.get('method')==name
                    and dispatch.get('execution_binding_ref')
                    and encode(definition.effective_arguments(dispatch.get('method_parameters',{})))==encode(definition.effective_arguments(params)))
            except (TypeError,ValueError,KeyError):
                matched=False
            if not matched:
                raise ContractError('execution_dispatch_binding', '实际执行须消费本次请求已保存的准确派发原件。')
            # Reuse the receipt owner's exact original reader before producer
            # effects too; a mutable in-memory ref alone is not a dispatch.
            from data_agent.agent.publication.facts import load_execution_binding
            try:
                load_execution_binding(loop.context,{**dispatch,'tool_name':name,
                    'arguments':dispatch['method_parameters']})
            except (OSError,ValueError,KeyError,TypeError) as exc:
                if isinstance(exc,ContractError):raise
                raise ContractError('execution_dispatch_binding','实际派发原件不能读取或核定。') from exc
        # Dataset reach is the host grant already bound to this live context;
        # the admitted scope guard and each producer check their real inputs.

    def execute(self, name: str, params: dict[str, Any]) -> ToolResult:
        """执行指定工具，返回 ToolResult。带前置条件检查、超时保护和中间件钩子。"""
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult.from_str(json.dumps({"error": f"Unknown tool: {name}", "error_type": "unknown_tool",
                "phase": "admission", "fault_scope": "call", "recoverability": "correct_proposal"}, ensure_ascii=False))

        # Validate the same contract sent to the model before invoking a tool.
        # In particular, JSON strings "false"/"20" must not silently become
        # truthy booleans or fail inside pandas after execution has begun.
        errors = tool.argument_errors(params)
        if errors:
            if name == "record_evidence_record" and isinstance(params.get("record_json"), dict):
                from data_agent.tools.evidence_input import validate_input
                evidence_error = validate_input(params["record_json"])
                if evidence_error:
                    return ToolResult.from_str(json.dumps(evidence_error, ensure_ascii=False))
            return ToolResult.from_str(json.dumps({"error": "Invalid tool arguments; correct the listed fields without recomputing prior results.",
                "error_type": "invalid_tool_arguments", "code": "invalid_tool_arguments", "phase": "proposal",
                "fault_scope": "call", "recoverability": "correct_proposal",
                "details": errors}, ensure_ascii=False))

        self._require_current_call(name, params)

        # Before hooks
        for hook in self._before_hooks:
            try:
                from copy import deepcopy
                hook(name, deepcopy(params))
            except Exception:
                pass

        timeout = self._timeouts.get(name, self._default_timeout)
        t0 = time.monotonic()

        try:
            if timeout > 0:
                result = self._run_with_timeout(tool.func, params, timeout)
            else:
                result = tool.func(**params)

            tool_result = _to_tool_result(result)

        except ToolTimeoutError:
            tool_result = ToolResult(
                summary=json.dumps(
                    {"error": f"Tool '{name}' timed out after {timeout}s", "error_type": "tool_timeout",
                     "phase": "execution", "fault_scope": "turn", "recoverability": "stop"},
                    ensure_ascii=False,
                )
            )
        except Exception as e:
            # UserConfirmationRequired 必须透传给 AgentLoop 的 suspension 机制
            from data_agent.agent.confirmation.models import UserConfirmationRequired as _UCC
            if isinstance(e, _UCC):
                raise
            tool_result = ToolResult.from_execution_error(e)

        duration_ms = (time.monotonic() - t0) * 1000

        # After hooks
        for hook in self._after_hooks:
            try:
                from copy import deepcopy
                hook(name, deepcopy(params), deepcopy(tool_result), duration_ms)
            except Exception:
                pass

        return tool_result

    def format_result(self, name: str, result: ToolResult) -> str:
        """The original result owns meaning and policy; no prose repair hints."""
        return result.to_cli()

    def _run_with_timeout(self, func: Callable, params: dict, timeout: int) -> Any:
        """在线程池中运行工具函数，超时则取消。Windows 兼容。"""
        ctx = copy_context()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(lambda: ctx.run(func, **params))
            try:
                return future.result(timeout=timeout)
            except FuturesTimeout:
                raise ToolTimeoutError(f"Execution exceeded {timeout}s")

    # === Introspection ===

    def all_definitions(self) -> list[dict]:
        """返回所有工具的 LLM schema 定义列表。"""
        self._ensure_discovered()
        return [t.to_llm_schema() for t in self._tools.values()]

    def catalogue(self, names=None) -> list[dict]:
        """Discovery metadata from the executable definitions, never a grant."""
        self._ensure_discovered()
        return [dict(name=t.name, description=t.description[:200],
                     description_truncated=len(t.description)>200, origin=t.origin)
                for t in self._tools.values() if names is None or t.name in names]

    def tool_names_by_origin(self, origin: str) -> list[str]:
        """按来源筛选工具名称。"""
        return [t.name for t in self._tools.values() if t.origin == origin]

    @property
    def tool_names(self) -> list[str]:
        self._ensure_discovered()
        return list(self._tools.keys())


# 全局注册中心
registry = ToolRegistry()


def _tool_search_haystack(tool) -> str:
    """Normalized searchable text: name, description and parameter identifiers.

    Underscores collapse to spaces so multi-word English keywords match snake_case
    tool and parameter names; parameter names are included because contract
    fields (e.g. ``competing_hypotheses``) are the only English anchor for tools
    whose descriptions are Chinese.
    """
    parts: list[str] = [tool.name, tool.explanation()]
    parts.append(json.dumps(tool.argument_schema(),ensure_ascii=False))
    return " ".join(parts).lower().replace("_", " ")


@registry.register(
    name="tool_search",
    description=(
        "搜索可用工具。当当前工具列表中没有需要的工具时，"
        "用关键词搜索所有已注册工具的名称和描述，返回匹配结果。"
        "返回全部匹配工具、总数、返回数、至多200字符的说明及截短标记。"
        "零匹配不表示能力不存在：先读能力目录，再以精确工具名称查询详情与当前阶段合同。"
        "下次请求可提供获准工具及其正式参数合同；搜索本身不授予执行权限。"
    ),
    schema_overrides={
        "keyword": {"description": "搜索关键词（中文或英文）"},
    },
)
def tool_search(keyword: str) -> str:
    """搜索工具注册中心，返回名称或描述匹配的工具。"""
    if not keyword.strip():
        return json.dumps({"error": "请提供搜索关键词"}, ensure_ascii=False)

    # `tool_search` is the escape hatch for capabilities that were not part of
    # the initial prompt. Searching a partially discovered registry silently
    # amputates those capabilities, so discovery belongs to the search contract.
    registry._ensure_discovered()

    # Metadata comes from the same Registry as the SDK. Exact details use
    # its phase projection; neither discovery route grants execution.
    from data_agent.agent.publication.turns import current_turn_owner
    from data_agent.agent.publication.contracts import ContractError
    try:
        loop, _ = current_turn_owner()
    except ContractError as exc:
        if exc.code != 'request_frame':
            raise
        loop = None
    kw = keyword.lower().strip()
    # A query contains independent search terms, not conjunctive execution
    # requirements. Rank exact names and token coverage; one missing synonym
    # must not hide an otherwise matching real capability.
    # A compound identifier remains one search term. English words may match
    # snake_case names, but x_col/y_col must not become unrelated x/y substrings.
    tokens = [token.replace('_',' ') for token in re.split(r"[\s,;/]+", kw) if token]
    matches = []
    for tool in registry._tools.values():
        haystack = _tool_search_haystack(tool)
        if not haystack:
            continue
        score = 0
        if kw and kw in tool.name.lower():
            score += 4  # exact whole-keyword hit on the name ranks first
        hit_tokens = sum(1 for token in tokens if token in haystack)
        if hit_tokens:
            score += 2 * hit_tokens
            score += 1 if kw in (tool.description or "").lower() else 0
        if score > 0:
            description = tool.description or ""
            matches.append({
                "name": tool.name,
                "description": description[:200],
                "description_truncated": len(description) > 200,
                "relevance": score,
            })

    matches.sort(key=lambda x: -x["relevance"])

    # 自动激活匹配工具所在分组
    for m in matches:
        registry.expand_from_tool_call(m["name"])

    result = {
        "keyword": keyword,
        "matches": len(matches),
        "returned": len(matches),
        "tools": matches,
    }
    # An exact stable identity is a detail request, not another keyword game.
    if registry.get(keyword.strip()) is not None:
        name = keyword.strip()
        definitions = (loop._project_tool_definitions({name}, detail_names={name}) if loop is not None
                       else [registry.get(name).to_llm_schema()])
        result['details'] = definitions
        result['boundary'] = '当前阶段可提议合同；实际来源、参数、许可和预算仍须执行前核验。'
    return json.dumps(result, ensure_ascii=False, indent=2)
