"""Runtime dataset boundary for the current request business scope."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from typing import Any


@dataclass(frozen=True)
class ExecutionScope:
    active: bool
    allowed_datasets: set[str] = field(default_factory=set)
    error_type: str = ""
    message: str = ""


@dataclass(frozen=True)
class WorkspaceScopeSnapshot:
    """Immutable identity of the raw-data visibility boundary for one context."""

    phase: str = "idle"
    session_id: str = ""
    project_name: str = ""
    allowed_datasets: frozenset[str] = field(default_factory=frozenset)
    error_type: str = ""
    message: str = ""
    def __post_init__(self) -> None:
        if self.phase not in {"idle", "execution", "error"}:
            raise ValueError(f"Unsupported workspace scope phase: {self.phase}")
        object.__setattr__(self, "session_id", _identity(self.session_id))
        object.__setattr__(self, "project_name", _identity(self.project_name))
        object.__setattr__(self, "allowed_datasets", frozenset(_text_set(self.allowed_datasets)))
        object.__setattr__(self, "error_type", _text(self.error_type))
        object.__setattr__(self, "message", _text(self.message))
    @property
    def fingerprint(self) -> str:
        payload = {
            "phase": self.phase,
            "session_id": self.session_id,
            "project_name": self.project_name,
            "allowed_datasets": sorted(self.allowed_datasets),
            "error_type": self.error_type,
            "message": self.message,
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    @property
    def active(self) -> bool:
        return self.phase == "execution"


@dataclass(frozen=True)
class ScopeGuardResult:
    allowed: bool
    error_type: str = ""
    message: str = ""


_DATASET_ARGUMENT_NAMES = frozenset({
    "name",
    "dataset",
    "dataset_name",
    "left",
    "right",
    "left_name",
    "right_name",
    "left_dataset",
    "right_dataset",
    "datasets",
})

# Older native tools predate ToolCapability metadata. Keep their actual dataset
# inputs explicit so output names and unrelated ``name`` arguments are never
# mistaken for dataset reads.
_CONTROL_ONLY_TOOLS = frozenset({"tool_search", "get_analysis_summary"})

_LEGACY_DATASET_ARGUMENTS: dict[str, frozenset[str]] = {
    "apply_type_conversion": frozenset({"name"}),
    "assess_readiness": frozenset({"name"}),
    "clean_data": frozenset({"name"}),
    "create_chart": frozenset({"data"}),
    "derive_features": frozenset({"name"}),
    "derive_field": frozenset({"name"}),
    "distribution_analysis": frozenset({"name"}),
    "export_data": frozenset({"name"}),
    "interpret_dataset": frozenset({"name"}),
    "segmentation_analysis": frozenset({"name"}),
    "shap_analysis": frozenset({"name"}),
    "suggest_column_types": frozenset({"name"}),
    "transform_data": frozenset({"name", "other_name"}),
    "what_if_simulation": frozenset({"name"}),
}


def tools_for_scope(tools, scope, registry):
    """Expose only contracts usable at the existing raw-data boundary.

    This is a projection of declared tool inputs, not a new execution grant.
    Dispatch and Workspace still enforce the original scope independently.
    Business control tools remain available to resume execution explicitly.
    """
    if scope is None or scope.phase != 'error':
        return tools
    from copy import deepcopy
    projected = []
    for definition in tools:
        name = definition['name']
        tool = registry.get(name)
        capability = getattr(tool, 'capability', None)
        capability_id = getattr(capability, 'capability_id', '')
        if name in {'load_data', 'reload_data', 'load_sql', 'list_data'}:
            continue
        if name == 'run_python':
            # Pure program arithmetic is still valid; no raw input can be read.
            definition = deepcopy(definition)
            definition['parameters']['properties']['inputs'] = {'type': 'array', 'maxItems': 0}
        elif name == 'create_chart':
            # The existing scope guard permits independent JSON exploration.
            # Keep that declared input mode; neither default raw-data lookup
            # nor a result_ref can reopen a dataset at this boundary.
            definition = deepcopy(definition)
            parameters = definition['parameters']
            properties = parameters['properties']
            properties['data']['enum'] = ['']
            properties['result_ref']['enum'] = ['']
            properties['data_json']['minLength'] = 1
            properties['purpose']['enum'] = ['exploratory']
            parameters['required'] = list(dict.fromkeys(parameters.get('required', []) + ['data_json']))
        elif name in _LEGACY_DATASET_ARGUMENTS or capability_id.startswith(('data.', 'analysis.')):
            properties = definition['parameters'].get('properties', {})
            raw = _LEGACY_DATASET_ARGUMENTS.get(name, _DATASET_ARGUMENT_NAMES)
            if set(properties).intersection(raw):
                continue
        projected.append(definition)
    return projected


def _text(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())


def _identity(value: Any) -> str:
    """Preserve exact identity strings; only ``None`` denotes missing identity."""
    return "" if value is None else str(value)


def _text_set(value: Any) -> set[str]:
    if not isinstance(value, (list, tuple, set, frozenset)):
        return set()
    return {text for item in value if (text := _text(item))}


def current_context_execution_scope() -> ExecutionScope:
    from data_agent.agent.context import get_current_context

    context = get_current_context()
    snapshot = context.workspace_scope if context is not None else None
    if snapshot is None:return ExecutionScope(active=False)
    return ExecutionScope(active=snapshot.active, allowed_datasets=set(snapshot.allowed_datasets),
        error_type=snapshot.error_type,message=snapshot.message)


def ensure_dataset_allowed_in_current_context(dataset: str) -> ScopeGuardResult:
    from data_agent.agent.context import get_current_context

    context = get_current_context()
    if context is None:return ScopeGuardResult(False, "request_frame", "A current request scope is required.")
    scope=context.workspace_scope or context.refresh_workspace_scope()
    return ensure_dataset_for_snapshot(scope,dataset)













def _create_scope_guards(_text):
    # The existing scope owner captures its real readers; public aliases grant no authority.
    def undeclared_workspace_access(registry, tool_name):
        """Refuse workspace access to a tool that declares no reviewable data surface.

        A capability domain (``data.*`` / ``analysis.*``) or the explicit legacy argument table
        states which arguments name datasets; a producer that declares deliveries states its
        outputs instead. A tool with none of these gives the guard nothing to validate, and the
        PRDs forbid reading workspace objects merely because the catalogue is visible.

        Declaring a data capability is necessary but not sufficient on its own: the guard can only
        check datasets a tool actually names in its arguments. Every production tool that declares
        a data capability also names a dataset argument, except the two catalogue readers
        (``list_data`` enumerates the visible names itself and is special-cased in
        ``dataset_arguments_for_tool``; ``list_skills`` enumerates skills, not workspace objects).
        A fixture tool that declares ``data.read`` with no dataset argument would still be
        admitted, so capability-domain witnesses must also pass the dataset they want — see
        ``tests/test_capability_domain_guard.py``.
        """
        tool = registry.get(tool_name)
        capability = getattr(tool, "capability", None)
        capability_id = _text(getattr(capability, "capability_id", ""))
        if capability_id.startswith(("data.", "analysis.")):
            return None
        if tool_name in _LEGACY_DATASET_ARGUMENTS:
            return None
        if getattr(tool, "declare", None) is not None:
            return None
        if tool_name in _CONTROL_ONLY_TOOLS:
            # Navigation and the session summary read the catalogue, never a workspace object
            # (product PRD L195: tool_search returns names, summaries and scores; CTX-04 keeps the
            # catalogue navigable). They declare no data surface by design.
            return None
        if capability_id:
            # A declared non-data capability (interaction, artifact, visual, system, fallback)
            # names its own surface; it reads no dataset argument by this guard.
            return None
        return ScopeGuardResult(
            False,
            "tool_capability_undeclared",
            f"Tool '{tool_name}' declares neither a data capability nor dataset arguments; it may not read workspace objects.",
        )

    def dataset_arguments_for_tool(registry, tool_name: str, arguments: dict[str, Any]):
        if tool_name=='interpret_dataset' and isinstance(arguments.get('name'),str):
            from data_agent.tools.data_understand import _interpret_source_names
            return _interpret_source_names(arguments['name'])
        if tool_name=='list_data':
            from data_agent.agent.context import get_current_context
            context=get_current_context()
            return list(context.workspace.list_datasets()) if context is not None else []
        if tool_name=='create_chart' and arguments.get('result_ref'):
            from data_agent.tools.visualization import chart_redraw_reference
            if chart_redraw_reference(arguments):
                return [arguments['data']] if arguments.get('data') else []
            from data_agent.tools.result_reference import load_chart_result_reference
            try:
                _,_,name=load_chart_result_reference(arguments['result_ref'],dataset=arguments.get('data',''))
            except (ValueError,KeyError,OSError) as exc:
                from data_agent.agent.publication.contracts import ContractError
                raise ContractError('chart_result_source_invalid',str(exc),fault_scope='call',recoverability='correct_proposal') from exc
            return [name]
        tool = registry.get(tool_name)
        capability = getattr(tool, "capability", None) if tool is not None else None
        capability_id = _text(getattr(capability, "capability_id", ""))
        if tool_name=='ask_user_question':
            from data_agent.agent.publication.contracts import strict_loads,ContractError,encode
            structured=dict(arguments)
            mapping=structured.get('measurement_mapping')
            if isinstance(mapping,str) and mapping:
                structured['measurement_mapping']=strict_loads(mapping)
            if mapping and not isinstance(structured['measurement_mapping'],dict):
                raise ContractError('invalid_tool_arguments','确认提议必须是JSON对象。',path=['measurement_mapping'],
                    fault_scope='call',recoverability='correct_proposal')
            errors=tool.argument_errors({'measurement_mapping':structured['measurement_mapping']}
                if structured.get('measurement_mapping') else {},partial=True)
            if errors:
                raise ContractError('invalid_tool_arguments',encode(errors),path=errors[0]['path'],
                    fault_scope='call',recoverability='correct_proposal')
            mapping=structured.get('measurement_mapping') or {}
            return [mapping['dataset']] if isinstance(mapping.get('dataset'),str) else []

        if tool_name=="transform_data":
            from data_agent.tools.data_transform import _transform_sources
            try:return _transform_sources(arguments)
            except (ValueError,KeyError,TypeError):return []
        explicit_arguments = _LEGACY_DATASET_ARGUMENTS.get(tool_name)
        if not explicit_arguments and not capability_id.startswith(("data.", "analysis.")):
            return []
        parameters = getattr(tool, "parameters", {}) or {}
        properties = parameters.get("properties") if isinstance(parameters, dict) else {}
        if not isinstance(properties, dict):
            return []
        datasets = []
        argument_names = explicit_arguments or _DATASET_ARGUMENT_NAMES
        for argument_name in properties:
            if argument_name not in argument_names or argument_name not in arguments:
                continue
            value = arguments.get(argument_name)
            separator = (getattr(capability, "input_contract", {}) or {}).get("dataset_argument_separators", {}).get(argument_name)
            # A declared native wire format is not inferred from prose.
            values = (value.split(separator) if isinstance(value, str) and separator
                      else value if isinstance(value, (list, tuple, set, frozenset)) else [value])
            datasets.extend(
                text for item in values if (text := _text(item))
            )
        return datasets

    def bind_chart_source(arguments):
        if arguments.get("data_json") and (arguments.get("data") or arguments.get("result_ref")):
            return ScopeGuardResult(False, "chart_source_conflict", "data_json cannot be combined with data or result_ref")
        from data_agent.tools.visualization import chart_redraw_reference
        if arguments.get("result_ref") and not chart_redraw_reference(arguments):
            from data_agent.tools.result_reference import load_chart_result_reference
            try:
                _, _, name = load_chart_result_reference(arguments["result_ref"], dataset=arguments.get("data", ""))
            except (ValueError, KeyError, OSError) as exc:
                return ScopeGuardResult(False, "chart_result_source_invalid", str(exc))
            arguments["data"] = name
        return None

    def prepare_chart_for_snapshot(scope, arguments):
        source_error = bind_chart_source(arguments)
        if source_error is not None:
            return source_error
        dataset = _text(arguments.get("data"))
        if not dataset and _text(arguments.get("data_json")):
            return None
        if scope.error_type:
            return ScopeGuardResult(False, scope.error_type, scope.message)
        if not scope.active:
            return None
        if not dataset:
            if len(scope.allowed_datasets) != 1:
                return ScopeGuardResult(
                    False,
                    "dataset_scope_requires_unique_dataset",
                    "create_chart requires one explicit dataset when the current request does not bind exactly one dataset.",
                )
            arguments["data"] = next(iter(scope.allowed_datasets))
        return None

    def ensure_tool_allowed_for_scope(
        registry,
        scope,
        tool_name,
        arguments,
        available_datasets=None,
    ):
        """Validate the actual source without rewriting the admitted arguments."""
        arguments=dict(arguments)
        if tool_name == "create_chart":
            preparation_error = prepare_chart_for_snapshot(scope, arguments)
            if preparation_error is not None:
                return preparation_error
        undeclared = undeclared_workspace_access(registry, tool_name)
        if undeclared is not None:
            return undeclared
        first_error = None
        for dataset in dataset_arguments_for_tool(registry, tool_name, arguments):
            result = ensure_dataset_for_snapshot(scope, dataset)
            if not result.allowed and first_error is None:
                first_error = result
        if first_error is not None:
            return first_error
        if tool_name == "create_chart":
            dataset = _text(arguments.get("data"))
            tool = registry.get(tool_name)
            parameters = getattr(tool, "parameters", {}) or {}
            properties = parameters.get("properties") if isinstance(parameters, dict) else {}
            if (
                dataset
                and scope.active
                and (
                    (available_datasets is not None and dataset not in available_datasets)
                    or not isinstance(properties, dict)
                    or "data" not in properties
                )
            ):
                return ScopeGuardResult(
                    False,
                    "current_request_dataset_unavailable",
                    f"Dataset '{dataset}' is bound to the current request but is not loaded.",
                )
        return ScopeGuardResult(True)


    def ensure_dataset_for_snapshot(scope, dataset: str):
        if scope.error_type:
            return ScopeGuardResult(False, scope.error_type, scope.message)
        if not scope.active:
            return ScopeGuardResult(False, "request_scope_missing", "No current action grants dataset access.")
        normalized_dataset = _text(dataset)
        if normalized_dataset not in scope.allowed_datasets:
            return ScopeGuardResult(
                False,
                "dataset_outside_request_scope",
                f"Dataset '{normalized_dataset}' is outside the current request scope.",
            )
        return ScopeGuardResult(True)
    return dataset_arguments_for_tool,bind_chart_source,prepare_chart_for_snapshot,ensure_tool_allowed_for_scope,ensure_dataset_for_snapshot

(dataset_arguments_for_tool,bind_chart_source,prepare_chart_for_snapshot,ensure_tool_allowed_for_scope,ensure_dataset_for_snapshot)=_create_scope_guards(_text)
del _create_scope_guards

import data_agent.agent.context as _context_module

_installer=getattr(_context_module,'_install_context_scope_guard',None)
if _installer is not None:
    _installer(WorkspaceScopeSnapshot,ensure_tool_allowed_for_scope)
    delattr(_context_module,'_install_context_scope_guard')
del _installer,_context_module
