from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import threading
import uuid
import weakref
from dataclasses import dataclass
from contextlib import contextmanager
from typing import Any, Optional

import pandas as pd

from data_agent.config import get_config
from data_agent.llm.client import LLMClient
from data_agent.agent.execution_authorization import (
    authorization_needed as _authorization_needed,
    authorize_once as _authorize_once,
    allowed_tool_names as _authorized_tool_names,
    require_tool_permission as _require_execution_permission,
    prompt_hint as _execution_permission_hint,
    validate_execution_budget as _validate_execution_budget,
)
from data_agent.agent.publication.turns import dispatch_guard_identity as _frame_guard_identity

from data_agent.skills.loader import SkillLoader
from data_agent.tools.registry import registry
from data_agent.utils.logging import get_logger
from data_agent.agent.compact import (
    CompactState,
    persist_large_output,
    micro_compact,
    compact_history,
    estimate_tokens,
)

from data_agent.tools._utils import persist_detail

TOOL_SUMMARY_THRESHOLD = 3000  # chars: auto-persist tool output exceeding this


def _structured_detail_identity(tool_call_id: str, data: Any) -> tuple[str, str]:
    """Return a bounded content address and the canonical payload digest."""
    payload_digest = hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()
    call_digest = hashlib.sha256(str(tool_call_id).encode("utf-8")).hexdigest()
    return f"result-{call_digest[:12]}-{payload_digest[:12]}", f"sha256:{payload_digest}"


from data_agent.agent.context import (
    AgentContext,
    _claim_authoritative_scope_controller,
    get_current_context,
    set_current_context,
    reset_current_context,
    use_agent_context,
)
from data_agent.agent.execution_control import (
    BudgetExceeded,
    ToolExecutionBudget,
    TurnExecutionState,
)
from data_agent.session.workspace import Workspace, workspace

logger = get_logger("loop")

_PROFILING_TOOLS = {
    "load_data",
    "list_data",
    "preview_data",
    "describe_dataset",
    "quick_profile",
    "detect_data_quality",
    "interpret_dataset",
}

_SUBSTANTIVE_TOOLS = {
    "record_analysis_spec",
        "record_evidence_record",
    "compare_periods",
    "analyze_time_series",
    "funnel_analysis",
    "correlation_analysis",
    "ab_test",
    "run_python",
    "curve_fitting",
    "contribute_decomposition",
    "distribution_analysis",
    "segmentation_analysis",
    "cohort_analysis",
    "causal_analysis",
    "shap_analysis",
    "forecast",
    "classification",
    "regression_analysis",
    "attribution_analysis",
    "what_if_simulation",
}

# Profiling receipts are sufficient evidence for a bounded factual summary,
# even though they do not satisfy the analysis-quality requirement for a new
# substantive analysis. Keeping these concepts separate prevents presentation
# follow-ups from losing their source/unit/version guardrails.
_PUBLICATION_EVIDENCE_TOOLS = _SUBSTANTIVE_TOOLS | {
    "list_data",
    "preview_data",
    "describe_dataset",
    "quick_profile",
    "detect_data_quality",
    "interpret_dataset",
}

_WRAP_UP_GUARD_MESSAGE = (
    "<analysis_wrap_up_guard>\n"
    "The analysis has already run for many rounds. Conclude now with the evidence "
    "already computed: state the verified findings with their numbers, the boundaries "
    "and limitations, and the next action. Start new exploratory tool calls only if "
    "strictly required to close the answer.\n"
    "</analysis_wrap_up_guard>"
)

_FINALIZATION_GUARD_MESSAGE = (
    "<analysis_finalization_mode>\n"
    "The turn has already completed substantive analysis. Tool use is now closed for "
    "this turn. Continue reasoning over the verified results already in the conversation, "
    "then provide the final answer with numbers, boundaries, limitations, and next action. "
    "Do not emit tool tags, tool_calls, or requests for more tools, and do not claim facts "
    "that the available evidence does not support.\n"
    "</analysis_finalization_mode>"
)

_FINALIZATION_RECOVERY_MESSAGE = (
    "<analysis_finalization_recovery>\n"
    "Your previous response attempted tool-invocation markup after tools were intentionally "
    "closed. That markup was not executed and will not be shown to the user. Do not emit "
    "tool tags, tool_calls, or requests for more tools. Continue reasoning from the verified "
    "results already available, then answer directly with numbers, boundaries, limitations, "
    "and next action.\n"
    "</analysis_finalization_recovery>"
)

_PUBLICATION_RECOVERY_MESSAGE = (
    "<publication_narrative_recovery>\n"
    "Your previous final answer was rejected by the deterministic publication contract and will not be shown to the user. "
    "Rewrite the answer once using only the already computed evidence. Preserve supported numeric findings, explicitly state unknowns and limitations, "
    "and remove the unsupported interpretation described below. Do not call tools.\n"
    "Rejection: {error}\n"
    "</publication_narrative_recovery>"
)

_MISSING_CONFIRMED_RESULT_RECOVERY_MESSAGE = (
    "<confirmed_result_execution_recovery>\n"
    "The user confirmed a business scope, but the requested result has no current computation receipt. "
    "The scope choice alone does not complete the original analysis. Continue the normal task with available tools "
    "for the original result; do not invent values or treat the confirmation as a measurement. "
    "If the required input is absent, identify the exact missing input and leave the result uncomputed.\n"
    "Rejection: {error}\n"
    "</confirmed_result_execution_recovery>"
)

# === LoopResult: Agent loop return types ===

@dataclass
class FinalResponse:
    """Agent completed its answer."""
    content: str
    execution_notice: str = ""


@dataclass
class SuspendedForConfirmation:
    """Agent paused at ask_user_question; awaiting user response."""
    suspension_id: str
    question: str
    options: list[dict]
    context: str
    snapshot: dict  # serialized messages
    confirmation_id: str = ""
    version: int = 1
    multi_select: bool = False
    allow_free_text: bool = True
    confirmation_type: str = ""
    blocking_reason: str = ""
    state_updates: str = ""
    related_task_id: int = 0
    related_spec_id: str = ""


LoopResult = FinalResponse | SuspendedForConfirmation


class SuspensionManager:
    """Persist and restore agent loop suspensions for Web API support."""

    def __init__(self, sessions_dir):
        self._dir = sessions_dir
        self._dir.mkdir(parents=True, exist_ok=True)

    def save(self, suspension: SuspendedForConfirmation) -> str:
        path = self._dir / f"suspension_{suspension.suspension_id}.json"
        path.write_text(json.dumps({
            "suspension_id": suspension.suspension_id,
            "confirmation_id": suspension.confirmation_id or suspension.suspension_id,
            "version": suspension.version,
            "question": suspension.question,
            "options": suspension.options,
            "context": suspension.context,
            "snapshot": suspension.snapshot,
            "multi_select": suspension.multi_select,
            "allow_free_text": suspension.allow_free_text,
            "confirmation_type": suspension.confirmation_type,
            "blocking_reason": suspension.blocking_reason,
            "state_updates": suspension.state_updates,
            "related_task_id": suspension.related_task_id,
            "related_spec_id": suspension.related_spec_id,
        }, default=str, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def load(self, suspension_id: str) -> SuspendedForConfirmation | None:
        path = self._dir / f"suspension_{suspension_id}.json"
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return SuspendedForConfirmation(
            suspension_id=data["suspension_id"],
            question=data["question"],
            options=data["options"],
            context=data["context"],
            snapshot=data["snapshot"],
            confirmation_id=data.get("confirmation_id", data["suspension_id"]),
            version=int(data.get("version") or 1),
            multi_select=bool(data.get("multi_select", False)),
            allow_free_text=bool(data.get("allow_free_text", True)),
            confirmation_type=data.get("confirmation_type", ""),
            blocking_reason=data.get("blocking_reason", ""),
            state_updates=data.get("state_updates", ""),
            related_task_id=int(data.get("related_task_id") or 0),
            related_spec_id=data.get("related_spec_id", ""),
        )

    def remove(self, suspension_id: str):
        path = self._dir / f"suspension_{suspension_id}.json"
        path.unlink(missing_ok=True)


class UserConfirmationRequired(Exception):
    """Raised by ask_user_question in non-CLI mode to trigger suspension."""
    def __init__(
        self,
        question: str,
        options: list[dict],
        context: str = "",
        multi_select: bool = False,
        confirmation_type: str = "",
        blocking_reason: str = "",
        state_updates: str = "",
        related_task_id: int = 0,
        related_spec_id: str = "",
        decision_context: dict | None = None,
        measurement_mapping: dict | str = "",
        reuse_decision_id: str = "",
        necessary_scope: dict | str = "",
        upload_object_binding: str = "",
    ):
        self.reuse_decision_id = reuse_decision_id
        self.question = question
        self.options = options
        self.context = context
        self.multi_select = multi_select
        self.confirmation_type = confirmation_type
        self.blocking_reason = blocking_reason
        self.state_updates = state_updates
        self.related_task_id = related_task_id
        self.related_spec_id = related_spec_id
        # IC1：直接询问携带结构化决策上下文（decision_kind/missing_value/
        # affected_operations/scope_data_version），模型自报字段仍经宿主校验。
        self.decision_context = dict(decision_context or {})
        from copy import deepcopy
        self.measurement_mapping = deepcopy(measurement_mapping) if isinstance(measurement_mapping,dict) else str(measurement_mapping or "")
        self.necessary_scope = deepcopy(necessary_scope)
        self.upload_object_binding = upload_object_binding
        super().__init__(question)


# Module-level interaction mode: "cli" (blocking) or "web" (suspension)
_interaction_mode: str = "cli"


def set_interaction_mode(mode: str):
    """Set interaction mode: 'cli' or 'web'."""
    global _interaction_mode
    _interaction_mode = mode


def get_interaction_mode() -> str:
    return _interaction_mode


def _estimate_tokens(messages: list[dict]) -> int:
    return estimate_tokens(messages)


def _microcompact(session_id: str, messages: list[dict], *, provided=()) -> None:
    """Module-level wrapper for micro_compact."""
    micro_compact(session_id, messages, provided=provided)


def _intent_to_budget_profile(intent_type: str) -> str:
    if intent_type in ("simple_response", "knowledge_qa", "analysis_consultation", "result_followup", "data_operation"):
        return "interactive"
    if intent_type in ("intent_negotiation", "data_requirement"):
        return "interactive"
    if intent_type == "comprehensive_report":
        return "deep"
    return "analysis"


# 模块级 SkillLoader 实例（参考 s_full.py line 546: SKILLS = SkillLoader(SKILLS_DIR)）
_skill_loader: Optional[SkillLoader] = None

# 模块级 MCP 管理器实例
_mcp_manager = None
_mcp_bridge = None


def get_skill_loader() -> SkillLoader:
    """Resolve loading/injection against the current session."""
    loader = get_global_skill_loader()
    context = get_current_context()
    return loader.for_session(context.session_id) if context is not None else loader


def get_global_skill_loader() -> SkillLoader:
    """One catalogue for global administration and all session views."""
    global _skill_loader
    from data_agent.config_resolver import resolve_skills_dirs
    directories = resolve_skills_dirs()
    if _skill_loader is None or _skill_loader._dirs != directories:
        _skill_loader = SkillLoader(directories)
        if get_config().skill_auto_discover:
            _skill_loader.discover()
    return _skill_loader


def get_mcp_manager():
    """供 mcp_tools 等模块访问 MCP 管理器。"""
    return _mcp_manager


def get_mcp_bridge():
    """供 repl 等模块访问 MCP 工具桥。"""
    return _mcp_bridge


def _create_loop_context_registry(
    current_context_getter,
    current_context_setter,
    context_binder,
    scope_controller_claimant,
):
    bindings = weakref.WeakKeyDictionary()

    def operate(loop, operation, *args):
        binding = bindings.get(loop)
        if operation == "get":
            if binding is None:
                raise RuntimeError("Agent loop context is not initialized")
            return binding[0]
        if operation == "refresh":
            if binding is None:
                raise RuntimeError("Agent loop context is not initialized")
            return binding[1]()
        if operation == "guard":
            if binding is None:
                raise RuntimeError("Agent loop context is not initialized")
            return binding[2](*args)
        if operation == "record_worker_refresh_error":
            if binding is None:
                raise RuntimeError("Agent loop context is not initialized")
            return binding[3](*args)
        if operation == "reset_for_new_data":
            if binding is None:
                raise RuntimeError("Agent loop context is not initialized")
            return binding[4]()
        if operation == "set":
            if binding is None:
                raise RuntimeError("Agent loop context is not initialized")
            return current_context_setter(binding[0])
        if operation == "use":
            if binding is None:
                raise RuntimeError("Agent loop context is not initialized")
            return context_binder(binding[0])
        if operation == "replace":
            replacement = args[0]
            if binding is not None:
                current = binding[0]
                if replacement is current:
                    return None
                if current_context_getter() is current:
                    scope = current.workspace_scope
                    if scope is None:
                        scope = current.refresh_workspace_scope()
                    if scope.phase != "legacy":
                        raise PermissionError(
                            "workspace_context_mutation: cannot replace the active "
                            f"agent context while scope phase is {scope.phase}"
                        )
            refresh, guard, record_worker_refresh_error, reset_for_new_data = scope_controller_claimant(replacement)
            bindings[loop] = (
                replacement,
                refresh,
                guard,
                record_worker_refresh_error,
                reset_for_new_data,
            )
            return None
        raise ValueError(f"Unsupported agent loop context operation: {operation}")

    return operate


_loop_context_operation = _create_loop_context_registry(
    get_current_context,
    set_current_context,
    use_agent_context,
    _claim_authoritative_scope_controller,
)
del _create_loop_context_registry


def _create_loop_context_dispatch_descriptor(loop_context_operation):
    class LoopContextDispatch:
        __slots__ = ()

        def __get__(self, instance, owner=None):
            if instance is None:
                return loop_context_operation

            def dispatch(operation, *args):
                return loop_context_operation(instance, operation, *args)

            return dispatch

        def __set__(self, instance, value):
            raise AttributeError("Loop context dispatch is read-only")

    return LoopContextDispatch()


def _create_scope_guard_descriptor(loop_context_operation, tool_registry, json_dumps):
    def scope_guard(loop, tool_name, arguments):
        from data_agent.agent.publication.runtime import CONSULTATION_INTENTS, current_request_uses_data
        from data_agent.tools.registry import CONSULTATION_TOOLS
        kind = getattr(getattr(loop.context, "turn_intent", None), "intent_type", "")
        source_read = tool_name == 'read_file' and arguments.get('view') == 'accepted_answer'
        if source_read:
            # D permits exact presentation-source access, not data execution.
            # C14/offered-contract checks precede this original scope guard.
            from data_agent.agent.publication.answer_source import qualify_read
            try:
                qualify_read(loop, loop._active_request_frame, arguments)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                return json_dumps({'error': str(exc), 'error_type': getattr(exc, 'code', 'answer_source_identity')}, ensure_ascii=False)
        if kind in CONSULTATION_INTENTS and not current_request_uses_data(loop) and tool_name not in CONSULTATION_TOOLS and not source_read:
            return json_dumps({"error": "当前只交付咨询，未授权执行数据分析；请直接回答当前知识或方案需求。",
                               "error_type": "consultation_execution_not_requested"}, ensure_ascii=False)
        if kind=="result_followup" and tool_name not in CONSULTATION_TOOLS and not source_read:
            from data_agent.agent.publication.requirements import target_datasets
            from data_agent.agent.publication.runtime import collect_products
            from data_agent.agent.publication.deliveries import project_deliveries
            state=loop.context.analysis_state
            facts,artifacts,_,_,effects=collect_products(state,loop.session_id)
            _,projection=project_deliveries(state.answer_requirements,facts,artifacts,effects=effects)
            pending=[r for r in state.answer_requirements if r.get("lifecycle_status")=="active"
                and (r["semantic_kind"]=="result" or r.get("presentation_role")=="delivery")
                and any(d["id"] in projection and projection[d["id"]]["gap"] is not None for d in r.get("necessary_deliveries",[]))]
            allowed={n for r in pending for n in target_datasets(r)}
            if not pending or tool_name!="run_python" and arguments.get("name",arguments.get("data")) not in allowed:
                return json_dumps({"error":"续问只完成原业务目标的缺失交付；请先声明原需求的必要交付。",
                    "error_type":"followup_execution_not_requested"},ensure_ascii=False)
        try:
            # Direct-input preparation is owned by admission before its final
            # checkpoint. This original guard still verifies actual permission.
            from data_agent.agent.execution_scope import EXPLORATION_TOOLS, dataset_arguments_for_tool
            result = loop_context_operation(
                loop,
                "guard",
                tool_registry,
                tool_name,
                arguments,
            )
        except Exception:
            return json_dumps(
                {
                    "error": "Workspace scope guard failed.",
                    "error_type": "workspace_scope_guard_error",
                },
                ensure_ascii=False,
            )
        if result.allowed:
            # Use the existing authoritative guard checkpoint. A second refresh
            # can erase its failure or observe a different task than the guard.
            scope = loop.context.workspace_scope
            from data_agent.agent.publication.native import DATASET_OPERATIONS,direct_operation,operation_spec,operation_requested
            if (scope is not None and tool_name not in EXPLORATION_TOOLS and scope.phase in {"legacy","planning"}
                    and not direct_operation(tool_name,arguments)
                    and (tool_name=="run_python" or dataset_arguments_for_tool(tool_registry,tool_name,arguments))):
                return json_dumps({"error":"Formal computation requires a current pre-dispatch analysis plan; bounded structure/preview/quality exploration may precede it.",
                    "error_type":"formal_plan_required","details":{"stage":"dispatch","tool":tool_name,"recoverable":True,"next_action":"select_native_business_tool"}},ensure_ascii=False)
            if operation_requested(tool_name,arguments):
                state=loop.context.analysis_state;plan=state.analysis_plan or {}
                step=next((s for s in plan.get("method_plan",[]) if scope is not None and scope.active and s["step_id"]==scope.step_id),{})
                try:spec=operation_spec(tool_name,arguments)
                except ValueError as exc:return json_dumps({"error":str(exc),"error_type":"operation_arguments"},ensure_ascii=False)
                if direct_operation(tool_name,arguments):
                    admission = getattr(loop, '_native_admission_state', None)
                    offered = admission[2] if admission and len(admission) == 3 and admission[0] is getattr(loop, '_active_request_frame', None) else {}
                    declared=[d for d in offered.get('execution_deliveries', [])
                        if offered.get('method') == tool_name and offered.get('method_parameters') == arguments
                        and d['kind']=='operation' and d['scope'].get('operation')==spec
                        and d['requirement_id'] in loop.context.turn_requirement_ids]
                    if not declared:return json_dumps({'error':'操作效果缺少本次原请求的执行前参数绑定。','error_type':'operation_plan_required'},ensure_ascii=False)
                    return ''
                declared=[d for d in step.get("required_deliveries",[]) if d["kind"]=="operation" and d["scope"].get("operation",{}).get("action")==tool_name]
                if not step or (declared and not any(d["scope"]["operation"]==spec for d in declared)) or (tool_name not in DATASET_OPERATIONS and not declared):
                    return json_dumps({"error":"操作须在派发前声明匹配的对象和完整参数。","error_type":"operation_plan_required"},ensure_ascii=False)
            return ""
        return json_dumps(
            {"error": result.message, "error_type": result.error_type},
            ensure_ascii=False,
        )

    class ScopeGuardDispatch:
        __slots__ = ()

        def __get__(self, instance, owner=None):
            if instance is None:
                return scope_guard

            def dispatch(tool_name, arguments):
                return scope_guard(instance, tool_name, arguments)

            return dispatch

        def __set__(self, instance, value):
            raise AttributeError("Scope guard dispatch is read-only")

    return scope_guard, ScopeGuardDispatch()


_protected_scope_guard, _scope_guard_dispatch = _create_scope_guard_descriptor(
    _loop_context_operation,
    registry,
    json.dumps,
)


def record_is_none(request_result) -> bool:
    """True when a confirmation request produced no record to suspend on."""
    return request_result.record is None


def _provider_failure_detail(exc: BaseException, limit: int = 300) -> str:
    """将异常压缩成单行摘要，供日志与用户可见错误使用。

    litellm 异常常内嵌完整 provider 响应（多行、超长），不能原样进入
    UI 或 notice；只保留类名 + 首段消息并截断。
    """
    text = " ".join(str(exc).split())
    try:
        configured_key = str(get_config().api_key or "")
    except Exception:
        configured_key = ""
    if configured_key:
        text = text.replace(configured_key, "[REDACTED]")
    text = re.sub(
        r"(?i)((?:authorization|api[_-]?key|access[_-]?token|secret|password)"
        r"\s*[:=]\s*[\"']?(?:bearer\s+)?)[^\s,;\"'}]+",
        r"\1[REDACTED]",
        text,
    )
    text = re.sub(r"\b(?:sk|rk|pk)-[A-Za-z0-9_-]{8,}\b", "[REDACTED]", text)
    text = text[:limit]
    name = type(exc).__name__
    return f"{name}: {text}" if text else name


class AgentLoop:
    """Agent 主循环，管理对话、工具调度和上下文。"""

    __context_operation = _create_loop_context_dispatch_descriptor(_loop_context_operation)
    _current_task_scope_guard = _scope_guard_dispatch

    @property
    def context(self) -> AgentContext:
        return self.__context_operation("get")

    @context.setter
    def context(self, context: AgentContext) -> None:
        self.__context_operation("replace", context)

    def __init__(
        self,
        client: Optional[LLMClient] = None,
        session_id: Optional[str] = None,
        object_name: Optional[str] = None,
        project_name: Optional[str] = None,
        auxiliary_llm_client=None,
    ):
        global _skill_loader, _mcp_manager, _mcp_bridge

        cfg = get_config()
        self.client = client or LLMClient()
        self.auxiliary_llm_client = auxiliary_llm_client
        if self.auxiliary_llm_client is None and isinstance(self.client, LLMClient):
            # Requested-output classification can return several exact spans.
            # Keep its output ceiling aligned with the configured client;
            # a 300-token override can drop those spans even when the answer
            # client has a larger cap (the real batch retained no spans).
            # Inherit the configured transport deadline too: 8 seconds can
            # discard a valid 64K reasoning response before its JSON arrives.
            # for_purpose still applies the one-shot physical call policy.
            self.auxiliary_llm_client = self.client.for_purpose(
                max_tokens=self.client.max_tokens, timeout=self.client.timeout,
            )
        self.session_id = session_id or uuid.uuid4().hex[:12]
        active_project = project_name if project_name is not None else object_name
        self.context = AgentContext(
            session_id=self.session_id,
            project_name=active_project,
            workspace=Workspace(),
        )
        from data_agent.agent.analysis_state import load_analysis_state
        self.context.analysis_state = load_analysis_state(self.session_id, active_project)
        from data_agent.session.history import load_session
        stored=load_session(self.session_id) or {}
        from data_agent.agent.publication.runtime import is_read_only_session
        self._legacy_readonly = is_read_only_session(stored)
        self._forked_from = str(stored.get("forked_from") or "")
        self.messages: list[dict] = []
        self.token_threshold = cfg.token_threshold
        self._last_data_file = ""
        self._prompt_cache: str = ""
        self._prompt_cache_dirty: bool = True
        self._prompt_cache_key: tuple[str, str] | None = None
        self._knowledge_retrieval_service = None
        self._interrupt_event = threading.Event()
        self._tool_lock = threading.RLock()
        self._compact_state = CompactState()
        self._last_jsonl_idx: int = 0  # 上次 JSONL 推送的消息索引
        # Host ingestion can capture an input before the first request starts.
        # Absence of a turn must carry no request or action authority.
        self._active_request_frame = None
        self._publication_rule_context = {}
        self._native_admission_state = None

        # 对象绑定
        if active_project:
            with self.__context_operation("use"):
                workspace.set_project(active_project)
                from data_agent.tools.knowledge_tools import set_active_object, set_active_session
                set_active_object(active_project)
                set_active_session(self.session_id)

        # 初始化 SkillLoader（支持全局 + 项目级目录）
        self._skill_loader = get_global_skill_loader().for_session(self.session_id)

        # MCP 初始化延迟到首次 _loop() 调用时执行（_ensure_mcp_initialized）
        self._mcp_initialized = False

        # 注入 session_id 到 visualization/report/task_tools
        from data_agent.tools.visualization import set_chart_session
        set_chart_session(self.session_id)
        from data_agent.tools.task_tools import set_task_session
        set_task_session(self.session_id)

        # CLI pauser: set by repl.py to pause Live rendering during user input
        self.cli_pauser = None

    def invalidate_prompt_cache(self) -> None:
        """标记提示词缓存失效（数据集、技能等上下文变化时调用）。"""
        self._prompt_cache_dirty = True

    def prepare_for_bound_upload(self) -> dict:
        """Retire an obsolete plan and reopen the exact session for new data."""

        from data_agent.session.task_manager import task_manager

        retired = task_manager.retire_active_plan_for_new_data(
            session_id=self.session_id,
            project_name=self.context.project_name or "",
        )
        state = self.context.analysis_state
        retired["analysis_projection"] = {
            "analysis_plan": getattr(state,"analysis_plan",None),
            "analysis_spec": getattr(state,"analysis_spec",None),
            "history_length": len(getattr(state,"regression_history",[])),
        }
        try:
            scope = self.__context_operation("reset_for_new_data")
            if scope.phase != "legacy":
                raise RuntimeError("bound upload did not obtain a legacy workspace scope")
            if state is not None:
                prior = retired["analysis_projection"]
                if prior["analysis_plan"] or prior["analysis_spec"]:
                    state.regression_history.append({"type":"data_basis_transition",
                        "reason":"bound_upload","analysis_plan":prior["analysis_plan"],
                        "analysis_spec":prior["analysis_spec"]})
                    state.analysis_plan = state.analysis_spec = None
                    state.save()
        except Exception:
            self.rollback_bound_upload(retired)
            raise
        self.invalidate_prompt_cache()
        return retired

    def _finish_business_scope_change(self, requirement_id, action):
        """Release authority only after the original recorded domain change."""
        from data_agent.session.task_manager import task_manager
        root=next(r for r in self.context.analysis_state.answer_requirements if r['id']==requirement_id)
        owner=next((r for r in self.context.analysis_state.answer_requirements if r['id']==root.get('business_requirement_id')),None)
        recorded=(bool(root.get('business_withdrawal')) if action=='withdraw_current_analysis' else bool(owner and any(
            c.get('operation')=='replace_source' and c.get('source_message_ref')==root.get('source_message_ref') for c in owner.get('business_changes',[]))))
        if not recorded or task_manager.get_active_plan_id(self.session_id,self.context.project_name or ''):
            raise ValueError('Business change did not release its exact execution cursor.')
        # Reuse the same protected authority transition as explicit ingestion;
        # no unscoped setter or workspace token is exposed to a tool/model.
        return self.__context_operation('reset_for_new_data')

    def rollback_bound_upload(self, retirement: dict) -> dict:
        """Restore the prior execution scope after ingestion fails."""

        from data_agent.session.task_manager import task_manager

        prior = retirement.get("analysis_projection")
        state = self.context.analysis_state
        if prior is not None and state is not None:
            before_projection = (prior['analysis_plan'], prior['analysis_spec'])
            current_projection = (state.analysis_plan, state.analysis_spec)
            length = prior['history_length']
            before = current_projection == before_projection and len(state.regression_history) == length
            expected_tail = {'type':'data_basis_transition', 'reason':'bound_upload',
                             'analysis_plan':prior['analysis_plan'], 'analysis_spec':prior['analysis_spec']}
            prepared = (current_projection == (None, None)
                        and len(state.regression_history) == length + 1
                        and state.regression_history[-1] == expected_tail)
            if not (before or prepared):
                from data_agent.agent.publication.contracts import ContractError
                raise ContractError('input_rollback_conflict', 'Input rollback cannot replace a changed analysis projection.')
        restored = task_manager.restore_retired_plan(retirement)
        if not (restored.get('restored') or restored.get('reason') in {'nothing_retired','already_restored'}):
            from data_agent.agent.publication.contracts import ContractError
            raise ContractError('input_rollback_conflict', 'The original task retirement cannot be restored without replacing a successor.')
        if prior is not None and state is not None:
            state.analysis_plan = prior["analysis_plan"]
            state.analysis_spec = prior["analysis_spec"]
            del state.regression_history[prior["history_length"]:]
            state.save()
        if restored.get("restored") or restored.get("reason") in {
            "nothing_retired",
            "already_restored",
        }:
            self.__context_operation("refresh")
        self.invalidate_prompt_cache()
        return restored

    def restore_object_context(self) -> None:
        """恢复会话的对象绑定和知识上下文。

        从 meta.json 读取 object_name → 设置 workspace 和知识系统活跃对象。
        用于 /resume 恢复会话时重建完整上下文。
        """
        from data_agent.session.history import load_session
        from data_agent.session.workspace import workspace
        from data_agent.tools.knowledge_tools import set_active_object, set_active_session

        # 始终设置会话 ID
        set_active_session(self.session_id)

        data = load_session(self.session_id)
        if data is None:
            return

        has_project_name = "project_name" in data
        has_legacy_object_name = "object_name" in data
        obj_name = data["project_name"] if has_project_name else data.get("object_name")
        if has_project_name or has_legacy_object_name:
            with self.__context_operation("use"):
                if obj_name in (None, ""):
                    workspace.clear_project()
                else:
                    workspace.set_project(obj_name)
            self.context.project_name = obj_name
            set_active_object(obj_name)

            # Reload analysis_state to match restored project
            from data_agent.agent.analysis_state import load_analysis_state
            self.context.analysis_state = load_analysis_state(self.session_id, obj_name)
            self.context.analysis_state.project_name = obj_name

            logger.info("Object context restored", extra={"extra_data": {"object": obj_name}})

        self._prompt_cache_dirty = True

    def _restore_workspace(self) -> None:
        with self.__context_operation("use"):
            self._restore_workspace_scoped()

    def _restore_workspace_scoped(self) -> None:
        """Restore workspace datasets from persisted metadata.

        Identity-bearing metadata requires the exact persisted snapshot.
        Legacy metadata may reload its original file or use a backup.
        """
        from data_agent.session.history import _session_dir
        from data_agent.session.workspace import workspace

        sdir = _session_dir(self.session_id)
        meta_path = sdir / "workspace_meta.json"
        if not meta_path.exists():
            workspace._restore_persisted_namespace_metadata()
            return

        try:
            from data_agent.session.workspace_metadata import workspace_metadata_datasets
            meta = workspace_metadata_datasets(json.loads(meta_path.read_text(encoding="utf-8")))
        except (ValueError, TypeError, OSError):
            workspace._restore_persisted_namespace_metadata()
            return

        if not meta:
            workspace._restore_persisted_namespace_metadata()
            return

        restored = 0
        from data_agent.migration import read_session_migration_status
        migration_status = read_session_migration_status(self.session_id)
        is_read_only_missing_original = migration_status.get("mode") == "read_only_missing_original"
        for name, info in meta.items():
            df = None
            identity = info.get("data_identity") or {}

            # Host rehydration is distinct from a task tool writing raw data.
            # Preserve the execution scope while restoring only an exact owned
            # snapshot; never re-query SQL or widen tool-visible datasets.
            if identity:
                if workspace._restore_persisted_snapshot(name):
                    restored += 1
                else:
                    logger.warning("Stored dataset snapshot invalid or already loaded; restore refused", extra={"extra_data": {"dataset": name}})
                continue

            # Legacy metadata without a version identity keeps its original recovery path.
            source_path = info.get("source_path", "")
            if source_path and not identity:
                from pathlib import Path as _Path
                sp = _Path(source_path)
                if sp.exists():
                    try:
                        fmt = info.get("source_fmt", "")
                        if fmt == "csv":
                            try:
                                df = pd.read_csv(sp, encoding="utf-8-sig")
                            except UnicodeDecodeError:
                                df = pd.read_csv(sp, encoding="gbk")
                        elif fmt == "excel":
                            df = pd.read_excel(sp)
                        elif fmt == "json":
                            df = pd.read_json(sp)
                        if df is not None:
                            from data_agent.tools.data_clean import auto_clean
                            df, _, _ = auto_clean(df)
                    except Exception:
                        df = None

            # A migrated session whose original input is gone is intentionally
            # read-only. Do not present its backup as a re-uploaded source.
            if df is None and not is_read_only_missing_original:
                parquet_path = sdir / "data" / f"{name}.parquet"
                if parquet_path.exists():
                    try:
                        df = pd.read_parquet(parquet_path)
                    except Exception:
                        pass
                if df is None:
                    pickle_path = sdir / "data" / f"{name}.pkl"
                    if pickle_path.exists():
                        try:
                            df = pd.read_pickle(pickle_path)
                        except Exception:
                            pass

            if df is not None:
                added = workspace.add(name, df)
                if added.startswith("Error:"):
                    logger.warning("Dataset restore denied by current scope", extra={"extra_data": {"dataset": name}})
                    continue
                if info.get("context"):
                    workspace.set_metadata(name, "context", info["context"])
                workspace.set_metadata(name, "_source_path", source_path)
                workspace.set_metadata(name, "_source_fmt", info.get("source_fmt", ""))
                for group,keys in (("upload_binding",("_upload_id","_original_filename","_source_sha256")),
                                   ("version_archive",("archived_from","archived_version_id"))):
                    for key in keys:
                        if (info.get(group) or {}).get(key):
                            workspace.set_metadata(name,key,info[group][key])
                restored += 1

        # Original snapshots/identities were checked before this same-owner metadata restore.
        workspace._restore_persisted_namespace_metadata()
        if restored:
            logger.info("Workspace restored", extra={"extra_data": {
                "session_id": self.session_id, "datasets_restored": restored
            }})
            self._prompt_cache_dirty = True

    def _ensure_mcp_initialized(self) -> None:
        """惰性初始化 MCP 连接。延迟到首次 _loop() 调用。"""
        global _mcp_manager, _mcp_bridge
        if self._mcp_initialized:
            return
        self._mcp_initialized = True

        cfg = get_config()
        if not cfg.mcp_enabled:
            return

        try:
            from data_agent.config_resolver import resolve_mcp_config
            from data_agent.mcp.client import MCPClientManager
            from data_agent.mcp.bridge import MCPToolBridge

            mcp_config = resolve_mcp_config()
            if mcp_config.servers:
                _mcp_manager = MCPClientManager(mcp_config)
                _mcp_bridge = MCPToolBridge(_mcp_manager, registry)
                _mcp_manager.start()
                registered = _mcp_bridge.register_all()
                logger.info("MCP tools registered", extra={"extra_data": {"tools": registered}})
        except Exception as e:
            logger.warning("MCP initialization failed", extra={"extra_data": {"error": str(e)}})
            _mcp_manager = None
            _mcp_bridge = None

    def request_interrupt(self) -> None:
        """请求中断当前正在执行的 turn。"""
        self._interrupt_event.set()
        for client in (self.client, self.auxiliary_llm_client, getattr(self, '_execution_authorization_client', None),
                       getattr(self, '_publication_review_client', None)):
            if isinstance(client, LLMClient):
                client.cancel()

    def clear_interrupt(self) -> None:
        """清除中断信号（新 turn 开始时调用）。"""
        self._interrupt_event.clear()
        for client in (self.client, self.auxiliary_llm_client):
            if isinstance(client, LLMClient):
                client.reset_cancellation()

    def _build_retrieval_query(self, messages: list[dict]) -> str:
        canonical = any(m.get('role') == 'user' and m.get('request_id') for m in messages)
        for message in reversed(messages):
            if message.get("role") == "user" and (not canonical or message.get('request_id')):
                content = message.get("content", "")
                if isinstance(content, str):
                    return content[:500]
        return ""

    def _get_knowledge_retrieval_service(self):
        if self._knowledge_retrieval_service is None:
            from data_agent.knowledge.retrieval import KnowledgeRetrievalService

            self._knowledge_retrieval_service = KnowledgeRetrievalService()
        return self._knowledge_retrieval_service

    def _infer_retrieval_domain(self, user_input: str) -> str:
        text = f"{self.context.project_name or ''} {user_input}".lower()
        mappings = {
            "ecommerce": ("电商", "gmv", "订单", "退款", "转化"),
            "game": ("游戏", "留存", "付费率", "arpu", "dau"),
            "finance": ("金融", "授信", "逾期", "资产", "风控"),
        }
        for domain, markers in mappings.items():
            if any(marker in text for marker in markers):
                return domain
        return ""

    def _build_system_prompt(self) -> str:
        from data_agent.agent.prompts import (
            build_system_prompt,
            resolve_proficiency,
        )
        from data_agent.session.workspace import workspace
        from data_agent.tools.knowledge_tools import get_knowledge_instances

        tool_list = ", ".join(d['name'] for d in self._tools_for_current_round())
        sid = self.session_id

        # 提取最近用户输入用于任务级别推断
        user_input = ""
        for msg in reversed(self.messages):
            if msg.get("role") == "user" and msg.get('request_id'):
                content = msg.get("content", "")
                user_input = content if isinstance(content, str) else str(content)
                break

        # Proficiency: "auto" re-detects every turn without being written
        # back, so a later plain-language request is honored (P6/D07).
        proficiency = resolve_proficiency(
            self.context.user_proficiency, user_input, self.messages,
        )
        if self.context.user_proficiency == "auto":
            self.context.detected_proficiency = proficiency
        # Audience and synthesis consume the same original preference owner.
        from data_agent.agent.synthesis_policy import derive_synthesis_policy
        request_id=next((m.get("request_id") for m in reversed(self.messages) if m.get("role")=="user" and m.get("request_id")),None)
        style=derive_synthesis_policy(intent=self.context.turn_intent,state=self.context.analysis_state,
            proficiency=self.context.user_proficiency,current_request_id=request_id).wording_style
        audience=style if style in {"business","analyst","manager"} else "general"
        self.context.audience = audience

        # 判断任务级别
        datasets = workspace.list_datasets()
        from data_agent.agent.publication.turns import current_request_root
        root = current_request_root(self.context.analysis_state, self.messages)
        if root and root.get('local_analysis_sources'):
            from data_agent.agent.local_analysis_permission import current_analysis_sources
            sources = current_analysis_sources(self, root['local_analysis_sources'])
            datasets = {name: info for name, info in datasets.items() if name in sources}
        context_parts = []
        if self._forked_from:
            context_parts.append("这是仅继承聊天记录的会话分支。父会话内容只作历史语境；本分支未继承其数据、证据、确认或接受答案权威。结果需要本分支重新加载和计算。")
        if datasets:
            for name, info in datasets.items():
                context_parts.append(
                    f"- {name}: {info['rows']} rows x {info['columns']} cols, "
                    f"columns: {', '.join(str(c) for c in info['column_names'][:10])}"
                )
        from data_agent.agent.publication.runtime import CONSULTATION_INTENTS, current_request_uses_data
        pure_consultation = (getattr(self.context.turn_intent,"intent_type",None) in CONSULTATION_INTENTS
                             and not current_request_uses_data(self))
        if pure_consultation:
            datasets = {}
            context_parts = []
        session_ctx = "\n".join(context_parts) if context_parts else ""

        # Structured data features: programmatic field classification for prompt
        if datasets:
            feature_lines = ["<data_features>"]
            for ds_name, ds_info in datasets.items():
                df = workspace.get(ds_name)
                if df is not None:
                    try:
                        from data_agent.tools.data_understand import _classify_columns
                        classified = _classify_columns(df)
                        has_time = bool(classified.get("time_columns"))
                        has_dims = bool(classified.get("dimensions"))
                        metrics = [m["column"] for m in classified.get("key_metrics", [])]
                        dims = [d["column"] for d in classified.get("dimensions", [])]
                        rates = [r["column"] for r in classified.get("rate_metrics", [])]

                        feature_lines.append(f"  {ds_name}:")
                        feature_lines.append(f"    has_time_columns: {has_time}")
                        feature_lines.append(f"    has_dimensions: {has_dims}")
                        feature_lines.append(f"    available_metrics: {metrics + rates}")
                        if dims:
                            feature_lines.append(f"    available_dimensions: {dims}")
                        else:
                            feature_lines.append(f"    available_dimensions: [] (无分组维度)")
                    except Exception:
                        pass
            feature_lines.append("</data_features>")
            session_ctx = (session_ctx + "\n" if session_ctx else "") + "\n".join(feature_lines)

        try:
            from data_agent.agent.analysis_state import analysis_state_summary
            scope = self.context.workspace_scope or self.__context_operation("refresh")
            if scope.phase in {"synthesis", "error"}:
                state = self.context.analysis_state
                analysis_ctx = "\n".join([
                    f"- session_id: {getattr(state, 'session_id', self.session_id)}",
                    f"- evidence_records: {len(getattr(state, 'evidence_records', []) or [])}",
                    f"- verification_reports: {len(getattr(state, 'verification_reports', []) or [])}",
                    f"- pending_confirmations: {len(getattr(state, 'pending_confirmations', []) or [])}",
                ])
            else:
                analysis_ctx = analysis_state_summary(self.context.analysis_state)
            if analysis_ctx and not pure_consultation:
                session_ctx = (session_ctx + "\n\n" if session_ctx else "") + "<analysis_state>\n" + analysis_ctx + "\n</analysis_state>"
        except Exception:
            pass

        from data_agent.agent.intent import _PROMPT_LEVEL_MAP
        level = _PROMPT_LEVEL_MAP.get(getattr(self.context.turn_intent, "intent_type", ""), "analysis")

        # P08-05：无数据时的最短可行动恢复——说明缺少数据＋一个明确入口，
        # 不列未来路线菜单、不追问无关业务背景。
        no_data_recovery = ""
        from data_agent.agent.publication.runtime import CONSULTATION_INTENTS,current_request_uses_data
        needs_data = getattr(self.context.turn_intent,"intent_type",None) not in CONSULTATION_INTENTS or current_request_uses_data(self)
        scope = self.context.workspace_scope or self.__context_operation("refresh")
        # Synthesis/error deliberately hide raw datasets. That empty scoped
        # view says nothing about source absence or already computed products.
        if (not datasets and scope.phase not in {"synthesis", "error"}
                and needs_data and bool(self.context.turn_requirement_ids)):
            no_data_recovery = (
                "<no_data_recovery>\n"
                "当前没有可分析的数据。回复保持最短：说明缺少数据，并给出一个明确的上传或选择数据集入口；"
                "收到数据后可直接执行用户已描述的任务。"
                "不要列举未来分析路线菜单，不要追问与当前请求无关的业务背景，也不要推测业务答案。\n"
                "</no_data_recovery>"
            )

        # Chat 模式：不传工具列表
        if level == "chat":
            tool_list = ""

        project_rules, _, _ = get_knowledge_instances()
        self._effective_rule_context = project_rules.prompt_snapshot(session_id=sid)
        rules_prompt = self._effective_rule_context['prompt']
        retrieved_context = ""
        retrieval_query = self._build_retrieval_query(self.messages)
        if retrieval_query:
            try:
                service = self._get_knowledge_retrieval_service()
                context = service.retrieve(
                    retrieval_query,
                    domain=self._infer_retrieval_domain(user_input),
                    project_id=self.context.project_name or "",
                    include_evidence=False,
                )
                retrieved_context = service.compose_prompt_context(context)
            except Exception as exc:
                logger.warning(
                    "Knowledge retrieval failed",
                    extra={"extra_data": {"session_id": sid, "error": str(exc)}},
                )

        # Chat 模式：跳过技能信息
        skill_descriptions = ""
        skill_instructions = ""
        if level != "chat" and self._skill_loader and self._skill_loader.list_loaded():
            loaded = self._skill_loader.list_loaded()
            skill_descriptions = "\n已加载技能:\n" + "\n".join(
                f"  - {s.name}: {s.description}" for s in loaded
            )
            skill_instructions = self._skill_loader.get_prompt_injections()

        # Chat 模式：只注入 rules（业务约束），跳过 domain/experience
        if level == "chat":
            return build_system_prompt(
                    turn_intent=self.context.turn_intent,
                tool_list=tool_list,
                project_rules=(no_data_recovery + "\n\n" + rules_prompt).strip(),
                domain_knowledge="",
                experience_log="",
                session_context=session_ctx,
                skill_instructions="",
                skill_descriptions="",
                user_input=user_input,
                proficiency=proficiency,
                user_requirements=self.context.user_quality_requirements,
                audience=audience,
            )

        return build_system_prompt(
            turn_intent=self.context.turn_intent,
            tool_list=tool_list,
            project_rules=(no_data_recovery + "\n\n" + rules_prompt).strip(),
            domain_knowledge=retrieved_context,
            experience_log="",
            session_context=session_ctx,
            skill_instructions=skill_instructions,
            skill_descriptions=skill_descriptions,
            user_input=user_input,
            proficiency=proficiency,
            user_requirements=self.context.user_quality_requirements,
            audience=audience,
        )

    def _get_system_prompt(self, _permission_hint=_execution_permission_hint) -> str:
        """获取系统提示词（带缓存）。"""
        with self.__context_operation("use"):
            scope = self.__context_operation("refresh")
            source_input = next((m.get("content","") for m in reversed(self.messages)
                                 if m.get("role")=="user" and m.get("request_id")),"")
            bundle_fingerprint = ""
            state = getattr(self.context, "analysis_state", None)
            from data_agent.agent.data_understanding import validate_data_understanding_bundle

            for bundle in reversed(getattr(state, "data_understanding_bundles", []) or []):
                validation = validate_data_understanding_bundle(bundle)
                if validation.ok:
                    bundle_fingerprint = str(validation.thaw_bundle().get("data_fingerprint") or "")
                    break
            from data_agent.agent.publication.turns import current_request_root
            root = current_request_root(state, self.messages) if state is not None else None
            local_sources = (root or {}).get('local_analysis_sources', {})
            cache_key = (scope.fingerprint, bundle_fingerprint, tuple(sorted(local_sources)))
            if self._prompt_cache_dirty or not self._prompt_cache or cache_key != self._prompt_cache_key:
                self._prompt_cache = self._build_system_prompt()
                self._prompt_cache_dirty = False
                self._prompt_cache_key = cache_key
            from data_agent.agent.publication.runtime import publication_prompt
            prompt = self._prompt_cache
            hint = self._execution_prompt_hint()
            if hint:
                prompt += f"\n\n<execution_control>\n{hint}\n</execution_control>"
            prompt += "\n\n<execution_permission>\n" + _permission_hint(self) + "\n</execution_permission>"
            prompt += '\n\n<tool_catalogue>\n' + json.dumps(registry.catalogue(self._discoverable_tool_names()), ensure_ascii=False) + (
                '\n仅为当前权限域的能力目录，不授执行权。搜索零命中时按目录中的精确名称调用tool_search取详情；'
                '实际SDK合同以当前阶段工具面为准，继续执行仍走原许可/来源/方法/预算。\n</tool_catalogue>')
            return prompt + "\n\n" + publication_prompt(self, base_prompt=prompt)

    def _begin_turn_input(self, question, *, turn_context="", include_interrupt_context=True):
        from data_agent.agent.dialogue import consultation_scope
        scope = consultation_scope(self, question, has_uploads=bool(turn_context))
        self._turn_consultation_isolated = scope is not None
        if scope is None and include_interrupt_context and self._was_last_turn_interrupted():
            self.messages.append({"role": "user", "content": self._build_interrupt_context(question)})
        self.messages.append({"role": "user", "content": question, "request_id": "msg_" + uuid.uuid4().hex})
        if turn_context:
            self.messages.append({"role": "system", "content": turn_context})
        self._prompt_cache_dirty = True
        return scope

    def _prepare_analysis_turn(self, user_input: str):
        """Prepare only host state; semantics arrive in the first main response."""
        from data_agent.agent.intent import TurnIntent
        self.context.turn_intent = TurnIntent("intent_negotiation", "clear", "unknown", "scope", "guide_analysis")
        self._last_turn_intent = self.context.turn_intent
        self.context.turn_state = TurnExecutionState(ToolExecutionBudget(profile="analysis"))
        self._turn_existing_pending_ids = {str(c.get("id") or c.get("suspension_id") or "")
            for c in self.context.analysis_state.pending_confirmations if self._is_actionable_pending_confirmation(c)}
        self._turn_question_need = None
        self._auto_save()
        from data_agent.agent.publication.turns import ensure_request_root
        root = ensure_request_root(self)
        self.context.turn_state._budget_policy_origin = (self.session_id, root['source_message_ref'])
        return set()





    def _auto_measurement_question(self):
        """Schedule all proposed material mappings through the existing decision store."""
        for mapping in getattr(self.context.turn_intent,"measurement_mappings",[]):
            result=self._suspend_for_confirmation_request(UserConfirmationRequired(
                question="请确认当前数据版本的实质计算口径。", options=[],
                measurement_mapping=json.dumps(mapping,ensure_ascii=False)),
                turn_id=self._publication_turn_id)
            if isinstance(result,SuspendedForConfirmation):
                return result
        return None

    def _maybe_auto_suspend_for_required_question(self) -> SuspendedForConfirmation | None:
        object_question = getattr(self,"_turn_object_question",None)
        if object_question is not None:
            self._turn_object_question = None
            return self._request_confirmation_candidate(object_question)
        mapped = self._auto_measurement_question()
        if mapped is not None:
            return mapped
        state = getattr(self.context, "analysis_state", None)
        pending = self._pending_confirmation_for_auto_suspend(state)
        if pending is False:
            return None
        question_need = getattr(self, "_turn_question_need", None)
        has_new_question = (
            isinstance(question_need, dict)
            and question_need.get("status") == "hard_question"
        )
        if not isinstance(pending, dict) and not has_new_question:
            return None

        pending_data = pending if isinstance(pending, dict) else {}
        question_data = question_need if isinstance(question_need, dict) else {}
        state_updates = pending_data.get("state_updates", question_data.get("state_updates"))
        if isinstance(state_updates, dict):
            state_updates_text = json.dumps(state_updates, ensure_ascii=False)
        elif isinstance(state_updates, str) and state_updates.strip():
            state_updates_text = state_updates
        else:
            state_updates_text = json.dumps({"stage": "scope"}, ensure_ascii=False)
        payload = {
            "question": str(pending_data.get("question") or question_data.get("question") or "Please confirm the key information before continuing."),
            "options": list(pending_data.get("options") or question_data.get("options") or []),
            "context": str(pending_data.get("context") or ""),
            "multi_select": False,
            "confirmation_type": str(pending_data.get("confirmation_type") or question_data.get("question_type") or "scope_confirmation"),
            "blocking_reason": str(pending_data.get("blocking_reason") or question_data.get("reason") or ""),
            "risk_fields": list(question_data.get("risk_fields") or []) if not isinstance(pending, dict) else [],
            "affected_routes": list(question_data.get("affected_routes") or []) if not isinstance(pending, dict) else [],
            "state_updates": state_updates_text,
            "related_task_id": int(pending_data.get("related_task_id") or 0),
            "related_spec_id": str(pending_data.get("related_spec_id") or ""),
            "pending_state_id": str(pending_data.get("id") or ""),
        }
        susp = self._suspend_for_required_question_payload(
            payload,
            source="pending_confirmation" if isinstance(pending, dict) else "question_need_detector",
            operation=str(payload["confirmation_type"] or "auto_required_question"),
        )
        if susp is None and isinstance(pending, dict) and has_new_question:
            # IC2：旧 pending 被策略降级（如通用方法审批）时，让位给本轮
            # 新检测到的真实语义问题，而不是吞掉整个悬挂路径。
            pending = False
            pending_data = {}
            question_data = self._turn_question_need if isinstance(self._turn_question_need, dict) else {}
            state_updates = pending_data.get("state_updates", question_data.get("state_updates"))
            if isinstance(state_updates, dict):
                state_updates_text = json.dumps(state_updates, ensure_ascii=False)
            elif isinstance(state_updates, str) and state_updates.strip():
                state_updates_text = state_updates
            else:
                state_updates_text = json.dumps({"stage": "scope"}, ensure_ascii=False)
            payload = {
                "question": str(pending_data.get("question") or question_data.get("question") or "Please confirm the key information before continuing."),
                "options": list(pending_data.get("options") or question_data.get("options") or []),
                "context": str(pending_data.get("context") or ""),
                "multi_select": False,
                "confirmation_type": str(pending_data.get("confirmation_type") or question_data.get("question_type") or "scope_confirmation"),
                "blocking_reason": str(pending_data.get("blocking_reason") or question_data.get("reason") or ""),
                "risk_fields": list(question_data.get("risk_fields") or []),
                "affected_routes": list(question_data.get("affected_routes") or []),
                "state_updates": state_updates_text,
                "related_task_id": int(pending_data.get("related_task_id") or 0),
                "related_spec_id": str(pending_data.get("related_spec_id") or ""),
            }
            susp = self._suspend_for_required_question_payload(
                payload,
                source="question_need_detector",
                operation=str(payload["confirmation_type"] or "auto_required_question"),
            )
        if susp is None:
            return None
        if isinstance(pending, dict):
            pending.setdefault("question", susp.question)
            pending.setdefault("options", susp.options)
            pending.setdefault("context", susp.context)
            pending.setdefault("confirmation_type", susp.confirmation_type)
            pending.setdefault("blocking_reason", susp.blocking_reason)
            if not pending.get("state_updates"):
                pending["state_updates"] = susp.state_updates
            if state is not None:
                state.save()
        return susp

    def _pending_confirmation_for_auto_suspend(self, state: Any) -> dict[str, Any] | bool | None:
        if state is None:
            return None
        pending_items = [
            c for c in getattr(state, "pending_confirmations", []) or []
            if self._is_actionable_pending_confirmation(c)
        ]
        if not pending_items:
            return None
        eligible_items = [
            item for item in pending_items
            if not item.get("suspension_id")
            and self._is_answerable_pending_confirmation(item)
        ]
        if not eligible_items:
            return False
        existing_ids = getattr(self, "_turn_existing_pending_ids", set()) or set()
        current_turn_items = [
            item
            for item in eligible_items
            if str(item.get("id") or "") not in existing_ids
        ]
        if current_turn_items:
            return current_turn_items[-1]
        return eligible_items[-1]

    @staticmethod
    def _is_answerable_pending_confirmation(item: dict[str, Any]) -> bool:
        return bool(
            item.get("question")
            and isinstance(item.get("options"), list)
            and item.get("options")
            and item.get("state_updates")
        )

    @staticmethod
    def _is_actionable_pending_confirmation(item: Any) -> bool:
        from data_agent.agent.confirmation_policy import is_actionable_pending_confirmation

        return is_actionable_pending_confirmation(item)


    def _maybe_inject_quality_reminder(self) -> None:
        """Inject user quality requirements as a reminder when execution budget is converging."""
        if getattr(self, '_quality_reminder_injected', False):
            return
        if not self.context.user_quality_requirements:
            return
        turn_state = getattr(self.context, "turn_state", None)
        if turn_state is None:
            return
        if not turn_state.should_converge:
            return
        self._quality_reminder_injected = True
        self.messages.append({"role": "system", "context_kind": "runtime_reminder", "content": (
            "<quality_reminder>\n"
            "输出前请确保满足以下用户要求：\n"
            f"{self.context.user_quality_requirements}\n"
            "</quality_reminder>"
        )})
        logger.info("Quality reminder injected", extra={"extra_data": {"session_id": self.session_id}})

    def _execution_prompt_hint(self) -> str:
        scope = self.context.workspace_scope or self.__context_operation("refresh")
        if scope.phase == "error":
            return f"{scope.error_type}: {scope.message}"
        turn_state = getattr(self.context, "turn_state", None)
        if turn_state is None:
            return ""
        return turn_state.prompt_hint()

    def _is_tool_blocked_by_confirmation(self, tool_name: str) -> bool:
        from data_agent.agent.analysis_flow_controller import AnalysisFlowController

        state = getattr(self.context, "analysis_state", None)
        if state is None:
            return False
        from data_agent.agent.publication.turns import current_request_root
        if current_request_root(state, self.messages) is not None:
            # Native turns use the durable, request-owned runtime checkpoint.
            return False
        controller = AnalysisFlowController(self.session_id, self.context.project_name)
        return controller.is_tool_blocked_by_confirmation(state, tool_name)

    def _blocked_tool_message(self, tool_name: str) -> str:
        return (
            f"Tool '{tool_name}' requires structured confirmation before execution. "
            "I will keep the analysis at the planning stage until the user confirms the method, scope, or metric assumptions."
        )

    def _fill_remaining_tool_responses(self, tool_calls: list, start_index: int, reason: str) -> None:
        """Add error tool responses for unprocessed tool_call_ids to keep message history valid."""
        for tc in tool_calls[start_index:]:
            self.messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "name": tc.name,
                "content": json.dumps({"error": reason, "error_type": "early_termination"}, ensure_ascii=False),
            })

    def _compact_tool_output(self, tool_result, tc) -> str:
        """Compact tool output for LLM context. Persist data/details to disk, return concise summary."""
        from data_agent.tools.registry import ToolResult

        summary = tool_result.to_cli()

        # If ToolResult has structured data, persist it
        if tool_result.data is not None:
            try:
                detail_key, _ = _structured_detail_identity(tc.id, tool_result.data)
                detail_path = persist_detail(self.session_id, detail_key, tool_result.data)
                detail_ref = f" [detail: tool_outputs/{detail_path.name}]"
            except Exception:
                detail_ref = ""
        else:
            detail_ref = ""

        # Persist the receipt, but deliver the bounded page itself unchanged.
        # A summary of this page would recursively replace the requested bytes.
        if getattr(tc, "name", "") == "read_file" and isinstance(tool_result.data, dict) and tool_result.data.get("schema_version") in {"file_page.v1", "accepted_answer_source_page.v1"}:
            return summary
        if getattr(tc, 'name', '') == 'tool_search' and isinstance(tool_result.data, dict):
            # Preserve all ranked summaries for this round; execution owns discovery.
            return summary

        # If summary is short enough, keep as-is
        if len(summary) <= TOOL_SUMMARY_THRESHOLD:
            return persist_large_output(self.session_id, tc.id, summary + detail_ref)

        # Long summary: persist full version, return truncated + reference
        try:
            from data_agent.agent.compact import _persist_tool_output
            summary_path = _persist_tool_output(self.session_id, tc.id, summary)
            if summary_path is None:
                return summary
            truncated = summary[:TOOL_SUMMARY_THRESHOLD]
            # Try to break at a natural boundary
            last_newline = truncated.rfind("\n")
            if last_newline > TOOL_SUMMARY_THRESHOLD * 0.7:
                truncated = truncated[:last_newline]
            compact = (
                f"{truncated}\n\n"
                f"[Output truncated. Full summary: tool_outputs/{summary_path.name}]{detail_ref}"
            )
            return persist_large_output(self.session_id, tc.id, compact)
        except Exception:
            return persist_large_output(self.session_id, tc.id, summary)

    def _auto_track_task_progress(self, tool_name: str, success: bool) -> None:
        """Auto-update in_progress tasks when tools execute successfully.

        If there are in_progress tasks for this session, mark the first one
        as completed when a tool succeeds. This provides basic progress tracking
        even when the LLM forgets to call task_update.
        """
        try:
            from data_agent.session.task_manager import task_manager
            tasks = task_manager.list_for_scope(
                session_id=self.session_id,
                project_name=self.context.project_name,
            )
            in_progress = [t for t in tasks if t["status"] == "in_progress"]
            legacy_in_progress = [
                task for task in in_progress
                if not (task.get("analysis_plan_id") or task.get("step_id"))
            ]
            if legacy_in_progress and success:
                # Task/evidence completion is not implied by one successful tool.
                return
        except Exception:
            pass

    def _repair_broken_tool_sequence(self) -> None:
        """Scan messages for assistant tool_calls missing corresponding tool responses and fill them in."""
        i = 0
        while i < len(self.messages):
            msg = self.messages[i]
            if msg.get("role") != "assistant" or "tool_calls" not in msg:
                i += 1
                continue
            # Collect expected tool_call_ids
            expected_ids = {tc["id"] for tc in msg["tool_calls"]}
            # Scan subsequent messages for tool responses
            j = i + 1
            while j < len(self.messages):
                following = self.messages[j]
                if following.get('role') in {'user', 'assistant'}:
                    break
                if following.get('role') == 'tool':
                    expected_ids.discard(following.get("tool_call_id"))
                j += 1
            # Fill in any missing responses
            for missing_id in expected_ids:
                self.messages.insert(j, {
                    "role": "tool",
                    "tool_call_id": missing_id,
                    "content": json.dumps({"error": "Previous turn ended early", "error_type": "repaired"}, ensure_ascii=False),
                })
                j += 1
            i = j

    def _build_interrupt_context(self, user_input: str) -> str:
        """Build context hint when the previous turn was interrupted."""
        from data_agent.session.task_manager import task_manager
        # Find in-progress or pending tasks from the interrupted session
        active_tasks = [t for t in task_manager.list_all()
                        if t["status"] in ("in_progress", "pending")
                        and t.get("session_id") == self.session_id]
        task_hint = ""
        if active_tasks:
            task_lines = [f"  - #{t['id']}: {t['subject']} ({t['status']})" for t in active_tasks]
            task_hint = "\n之前未完成的任务：\n" + "\n".join(task_lines)

        return (
            "<system_context>\n"
            "⚠️ 之前的分析任务被用户中断。用户已提供新的指令，请根据最新指令重新评估任务计划：\n"
            "1. 如果新指令与之前任务完全不同，应删除之前的待处理任务并创建新任务\n"
            "2. 如果新指令是对之前任务的调整，应更新相关任务状态并据此调整计划\n"
            "3. 不要自动继续执行之前被中断的任务\n"
            f"{task_hint}\n"
            f"用户新指令：{user_input}\n"
            "</system_context>"
        )

    def _was_last_turn_interrupted(self) -> bool:
        """Check if the last assistant message indicates an interrupted turn."""
        for msg in reversed(self.messages):
            if msg.get("role") == "assistant":
                content = msg.get("content", "")
                return "[已中断]" in content
        return False

    def _reset_turn_tracking(self) -> None:
        self._turn_goal_refs = {}
        self._turn_delivery_declarations = {}
        self._active_request_frame = None
        self._publication_rule_context = {}
        self._native_admission_state = None
        self._turn_tools_used = []
        self._turn_successful_substantive_tools = set()
        self._turn_successful_publication_tools = set()
        self._turn_loaded_data = False
        self._turn_verification_injected = False
        self._turn_wrap_up_injected = False
        self._turn_action_preview_binding_digest = ""
        self._turn_action_preview_receipt_ids = ()
        self._turn_finalization_mode = False
        self._turn_budget_exhaustion = None
        self._turn_finalization_recovery_used = False
        self._terminal_repair = None
        self._turn_publication_recovery_used = False
        self._turn_semantic_review_calls = 0
        self._turn_origin_revision_issued = False
        self._turn_presentation_source_packet_id = ""
        self._resumed_result_requirement_ids = []
        self._resumed_analysis_goal_id = ""
        self._resumed_business_confirmation_id = ""
        self._publication_turn_id="turn_"+uuid.uuid4().hex
        self._publication_runtime=None
        self._publication_service=None
        self._publication_audit_used=False
        self._publication_review_metrics=None
        self._turn_consultation_isolated = False
        self._consultation_gap = None
        self._accepted_answer=None
        self._post_commit_export_notice=""
        self._post_commit_export_failed=False
        self._post_commit_export_events=[]
        self.context.turn_receipt_ids = []
        self.context.turn_requirement_ids = []

    _continuation_tracking_fields=('_turn_tools_used','_turn_successful_substantive_tools',
        '_turn_successful_publication_tools','_turn_loaded_data','_turn_finalization_mode',
        '_turn_budget_exhaustion','_turn_finalization_recovery_used','_terminal_repair','_turn_publication_recovery_used',
        '_turn_semantic_review_calls','_publication_audit_used')

    def _continuation_tracking(self):
        return {name:sorted(value) if isinstance(value,set) else copy.deepcopy(value)
            for name in self._continuation_tracking_fields if (value:=getattr(self,name,None)) is not None}

    def _has_substantive_turn_evidence(self) -> bool:
        """Whether this turn has executed a computation suitable for synthesis."""
        return bool(getattr(self, "_turn_successful_substantive_tools", set()))

    def _has_publishable_turn_evidence(self) -> bool:
        """Whether this turn produced a receipt suitable for factual publication."""
        return bool(getattr(self, "_turn_successful_publication_tools", set()))


    def _close_tools_on_budget_exhaustion(self, exc):
        # A policy duplicate/error guard still refuses execution. The normal
        # loop must finalize existing evidence instead of turning that refusal
        # into a transport-like terminal error. No retry or quota reset.
        if not exc.closes_tools and exc.code != 'execution_guard':
            return False
        if getattr(self, "_turn_budget_exhaustion", None) is None:
            self._turn_budget_exhaustion = {"code": exc.code, "reason": str(exc)}
            self._turn_finalization_mode = True
            self.messages.append({"role": "system", "content": (
                ("工具执行预算已耗尽，后续工具全部关闭。" if exc.closes_tools else
                 "本次工具提议被执行守卫拒绝，后续工具关闭，拒绝与缺口必须保留。")
                + "沿当前收尾额度，仅交付已有已核事实和逐项具体缺口；"
                "不得补算、请求更多工具或宣称未完成目标已完成。"
            )})
        return True

    def _current_method_binding(self):
        # Native arguments are supplied once, on the actual business call.
        return {}

    def compact_context(self, messages, state, *, auxiliary=False, **kwargs):
        """Keep all compaction calls under this real session's context owner."""
        from data_agent.agent.compact import compact_history
        client = (self.auxiliary_llm_client or self.client) if auxiliary else self.client
        with use_agent_context(self.context):
            return compact_history(self.session_id, client, messages, state, **kwargs)

    def _tools_for_current_round(self, _allowed_tools=_authorized_tool_names):
        from data_agent.agent.publication.turns import current_request_root, terminal_tool_definitions
        terminal = terminal_tool_definitions(self)
        if getattr(self, '_turn_finalization_mode', False):
            return terminal
        # Native task operations are part of the initial public contract.
        # Discovery extends analytical methods; it does not gate the ability
        # to register evidence or change the current business analysis.
        names = {'tool_search', 'ask_user_question', 'describe_dataset', 'preview_data',
                 'start_analysis', 'continue_analysis', 'withdraw_current_analysis',
                 'replace_current_analysis_source', 'propose_hypotheses', 'record_evidence_record'}
        root = current_request_root(self.context.analysis_state, self.messages)
        if root and root.get('local_analysis_sources'):
            names.discard('ask_user_question')
        turn_state = self.context.turn_state
        if turn_state is not None:
            names.update(turn_state.discovered_tools)
        if root and root['source_message_ref'] == getattr(self, '_publication_readback_request', None):
            names.intersection_update({'continue_analysis', 'ask_user_question'})
        # Evidence handles are already in the current publication view. Offer
        # their existing paged reader without requiring another discovery
        # call. This is only a tool contract: current-request permission,
        # source/path guards and the original budget still gate every read.
        state = self.context.analysis_state
        if state.accepted_answers or any(r.get('detail_ref') for r in state.tool_receipts):
            names.add('read_file')
        permitted = _allowed_tools(self)
        return self._project_tool_definitions(names & set(permitted)) + terminal

    def _discoverable_tool_names(self):
        from data_agent.agent.execution_authorization import discoverable_tool_names
        return discoverable_tool_names(self)

    def _project_tool_definitions(self, names):
        """One Registry/phase view shared by detail discovery and actual SDK."""
        from data_agent.agent.publication.turns import current_request_root
        root = current_request_root(self.context.analysis_state, self.messages)
        tools = [registry.get(name).to_llm_schema() for name in registry.tool_names if name in names]
        if root and root.get('local_analysis_sources'):
            from data_agent.agent.local_analysis_permission import project_analysis_tools
            project_analysis_tools(self, tools, root['local_analysis_sources'])
        from data_agent.agent.execution_scope import tools_for_scope
        # Native admission starts an execution step for each current-business
        # call. A completed step can leave Workspace in synthesis between
        # calls of that same authorized request, including one frozen batch.
        # A new followup has no such relation until explicit start/continue.
        current_execution = bool(root and root.get('business_requirement_id')
            and root.get('business_request', {}).get('source_message_ref') == root['source_message_ref']
            and root['source_message_ref'] != getattr(self, '_publication_readback_request', None))
        tools = tools_for_scope(tools, None if current_execution else self.context.workspace_scope, registry)
        return tools

    def _tool_source_version(self, tool_name: str, args: dict) -> str:
        """Duplicate identity includes source versions and predeclared products.

        A structure exploration cannot substitute for a later formal receipt.
        Merely changing a plan name or prose still grants no new duplicate budget.
        """
        if not isinstance(args,dict): return ""
        definition = registry.get(tool_name)
        binding = ({} if definition is not None and definition.declare is None else
                   self._capture_tool_execution_binding(tool_name,args,capture_operation=False))
        from data_agent.agent.execution_scope import dataset_arguments_for_tool
        # This guard precedes native admission. The previous execution cursor
        # cannot describe a new call's inputs or grant its read permission.
        inputs=dataset_arguments_for_tool(registry,tool_name,args)
        sources={n:i.get('version_id') for n in inputs
                 if (i:=self.context.workspace._publication_data_identity(n))}
        if not sources: return ""
        tool=registry.get(tool_name)
        # Native products are declared after this guard under the actual
        # business owner. A cursor left by a different call is not new work.
        identity={"sources":sources,"deliveries":[] if tool is not None and tool.declare is not None
                  else sorted(binding.get("required_delivery_ids", []))}
        frame=getattr(self,'_active_request_frame',None)
        request_id=(frame.request_id if frame else next((m.get('request_id') for m in reversed(self.messages)
            if m.get('role')=='user' and m.get('request_id')),None))
        state=self.context.analysis_state
        current=next((r for r in state.answer_requirements if r.get('request_root') and r.get('source_message_ref')==request_id),None)
        if current:
            owner_id=current.get('business_requirement_id') or current['id']
            owner=next((r for r in state.answer_requirements if r['id']==owner_id),None)
            if owner:
                from data_agent.agent.publication.contracts import digest,encode
                # Native admission follows this guard. Its empty step cannot
                # collapse a read before and after an actual business change.
                # Only the original owner/changes count, never plan prose or
                # a fresh call ID; identical work in the same scope stays shut.
                identity['business']={'owner_id':current.get('business_requirement_id'),'changes':digest(encode(owner.get('business_changes',[])))}
        return json.dumps(identity,sort_keys=True,separators=(",",":"))

    def _maybe_inject_wrap_up(self,round_num,user_input=""):
        threshold=get_config().wrap_up_round
        if not self._turn_wrap_up_injected and threshold and round_num>=threshold:
            self._turn_wrap_up_injected=True
            self.messages.append({"role":"system","content":_WRAP_UP_GUARD_MESSAGE})


    def _capture_tool_execution_binding(self, tool_name: str = "", arguments: dict | None = None, *, capture_operation: bool = True) -> dict:
        """Capture the host plan and scope before a tool can advance the DAG."""
        from copy import deepcopy
        scope = self.context.workspace_scope
        state = self.context.analysis_state
        plan = (getattr(state, "analysis_plan", None) or {})
        step = next((s for s in plan.get("method_plan", [])
                     if scope is not None and scope.active and s.get("step_id") == scope.step_id), {})
        from data_agent.agent.execution_scope import dataset_arguments_for_tool
        names = (() if tool_name in {"load_data","reload_data","load_sql","read_file","list_files","list_skills","list_mcp_servers"} else self.context.workspace.list_datasets() if tool_name == "list_data" else scope.allowed_datasets if scope is not None and scope.active
                 else self.context.workspace.list_datasets() if tool_name in {"run_python","interpret_dataset"}
                 else dataset_arguments_for_tool(registry, tool_name, arguments or {}))
        catalog = self.context.workspace._publication_catalog_result() if tool_name == "list_data" else None
        from data_agent.tools.file_ops import _capture_file_binding
        file_binding=_capture_file_binding(self.context,tool_name,arguments or {}) if tool_name in {"read_file","list_files"} else None
        from data_agent.tools.skill_tools import _capture_skills_binding
        skills_binding=_capture_skills_binding(self.context) if tool_name=="list_skills" else None
        from data_agent.tools.mcp_tools import _capture_mcp_catalog_binding
        mcp_binding=_capture_mcp_catalog_binding(self.context) if tool_name=="list_mcp_servers" else None
        inputs = {name: identity for name in names
                  if (identity := self.context.workspace.get_data_identity(name))}
        from data_agent.agent.publication.native import capture_operation_binding
        capture_options = {'frame': self._active_request_frame} if tool_name in {'load_data', 'reload_data'} else {}
        operation=capture_operation_binding(self.context,tool_name,arguments or {},**capture_options) if capture_operation else None
        if operation is not None and tool_name=='withdraw_current_analysis':
            from data_agent.tools.analysis_flow import _withdrawal
            frame=self._active_request_frame
            request=next(r for r in state.answer_requirements if r.get('request_root') and r.get('source_message_ref')==frame.request_id)
            owner=next(r for r in state.answer_requirements if r['id']==request['business_request']['owner_id'])
            operation['withdrawal']=_withdrawal(self,frame,owner,(arguments or {}).get('scope'))[1]
        plan_locator = None
        try:
            admission = getattr(self, "_native_admission_state", None)
            if (type(admission) is tuple and len(admission) == 3
                    and admission[0] is self._active_request_frame
                    and self._active_request_frame is not None and type(admission[2]) is dict):
                metadata = admission[2].get("_formal_plan_artifact")
                if (type(metadata) is dict and step
                        and metadata.get("plan_id") == plan.get("id")
                        and metadata.get("plan_sha256") == plan.get("plan_sha256")
                        and metadata.get("step_id") == step.get("step_id")
                        and metadata.get("method") == tool_name
                        and metadata.get("method_parameters") == (arguments or {})):
                    locator = metadata.get("locator")
                    prefix = "sessions/" + self.session_id + "/analysis_flow/af_"
                    if (type(locator) is dict and set(locator) == {"id", "path", "type", "sha256"}
                            and all(type(locator[key]) is str for key in locator)
                            and locator["type"] == "analysis_plan"
                            and locator["id"].startswith("artifact_") and len(locator["id"]) == 33
                            and all(c in "0123456789abcdef" for c in locator["id"][9:])
                            and locator["path"].startswith(prefix) and locator["path"].endswith(".json")
                            and len(locator["path"][len(prefix):-5]) == 40
                            and all(c in "0123456789abcdef" for c in locator["path"][len(prefix):-5])
                            and locator["sha256"].startswith("sha256:") and len(locator["sha256"]) == 71
                            and all(c in "0123456789abcdef" for c in locator["sha256"][7:])):
                        plan_locator = {key: locator[key] for key in ("id", "path", "type", "sha256")}
        except Exception:
            # Only optional new in-memory locator metadata; original binding
            # construction and all original guards above remain outside.
            plan_locator = None
        return deepcopy({
            **({"plan_artifact_locator": plan_locator} if plan_locator is not None else {}),
            **({"producer_binding":{"session_id":self.session_id,"tool_name":tool_name,"arguments":deepcopy(arguments or {})}} if tool_name=="create_chart" else {}),
            **({"operation_binding":operation} if operation is not None else {}),
            **({"catalog_binding":catalog["binding"]} if catalog is not None else {}),
            **({"file_binding":file_binding} if file_binding is not None else {}),
            **({"skills_binding":skills_binding} if skills_binding is not None else {}),
            **({"mcp_binding":mcp_binding} if mcp_binding is not None else {}),
            "input_data_identities": catalog["data_identities"] if catalog is not None else inputs,
            "plan_id": plan.get("id", ""),
            "plan_sha256": plan.get("plan_sha256", ""),
            "step_id": step.get("step_id", ""),
            "task_id": scope.task_id if step else 0,
            "task_plan_id": scope.plan_id if step else "",
            "scope_fingerprint": catalog["binding"]["scope_fingerprint"] if catalog is not None else scope.fingerprint if scope is not None else "",
            "requirement_ids": step.get("requirement_ids", []),
            "required_delivery_ids": [d["id"] for d in step.get("required_deliveries", [])],
            "execution_deliveries": step.get("required_deliveries", []),
        })

    def _record_turn_tool_result(
        self,
        tool_name: str,
        tool_msg_content: str,
        tool_args: dict | None = None,
        tool_call_id: str = "",
        structured_data: dict | None = None,
        *,
        execution_binding: dict | None = None,
    ) -> str:
        from data_agent.tools.registry import ToolResult
        failed = ToolResult(summary=tool_msg_content, data=structured_data).is_error
        if not hasattr(self, "_turn_tools_used"):
            self._reset_turn_tracking()
        self._turn_tools_used.append(tool_name)
        if tool_name in _SUBSTANTIVE_TOOLS and not failed:
            self._turn_successful_substantive_tools.add(tool_name)
        if tool_name in _PUBLICATION_EVIDENCE_TOOLS and not failed:
            self._turn_successful_publication_tools.add(tool_name)
        if tool_name == "load_data" and not failed:
            self._turn_loaded_data = True
        state = getattr(self.context, "analysis_state", None)
        if state is not None and execution_binding is not None and tool_name in {"load_data", "reload_data", "load_sql"}:
            # A load attempt makes success evidence mandatory for this pending
            # replacement even when a failure leaves the old identity intact.
            # This annotates the existing goal; it is not another receipt ledger.
            from copy import deepcopy
            from data_agent.agent.publication.requirements import target_datasets
            before_requirements = deepcopy(state.answer_requirements)
            for req in state.answer_requirements:
                pending = req.get("source_binding", {})
                name = (tool_args or {}).get("name", "main")
                if req.get("lifecycle_status") == "active" and req["id"] in self.context.turn_requirement_ids and name in target_datasets(req):
                    # Typed host ingestion failures belong to the existing goal,
                    # not a fact receipt or a separate failure ledger.
                    failure = structured_data if tool_name == "load_sql" and isinstance(structured_data, dict) else {}
                    if failure.get("error_type") in {"sql_read_only_unsupported", "sql_read_only_unverified", "sql_read_only_violation"}:
                        pending = req.setdefault("source_binding", {})
                        pending.setdefault("load_failures", {})[name] = {"error_type": failure["error_type"], "reason": failure["error"]}
                    elif not failed:
                        pending.get("load_failures", {}).pop(name, None)
                if req.get("lifecycle_status") == "active" and req["id"] in self.context.turn_requirement_ids and pending.get("status") == "pending" and name in target_datasets(req):
                    pending["required_load_datasets"] = sorted(set(pending.get("required_load_datasets", [])) | {name})
                    pending.get("verified_load_receipts", {}).pop(name, None)
            if state.answer_requirements != before_requirements:
                try: state.save()
                except Exception:
                    state.answer_requirements = before_requirements
                    raise
        # A typed, predeclared configuration/export failure belongs to its necessary
        # delivery. It grants no successful receipt, effect or data claim.
        from data_agent.agent.publication.native import MCP_CONFIG_OPERATIONS, CONVERSATION_OPERATIONS, operation_spec
        if state is not None and execution_binding is not None and tool_name in MCP_CONFIG_OPERATIONS | CONVERSATION_OPERATIONS:
            before_requirements = copy.deepcopy(state.answer_requirements)
            spec = operation_spec(tool_name, tool_args or {})
            bound = execution_binding.get("operation_binding", {})
            exact = (bound.get("session_id") == self.session_id and bound.get("operation") == spec
                     and bound.get("permission_scope") == ("configured_global_mcp" if tool_name in MCP_CONFIG_OPERATIONS else "current_session_conversation_export"))
            failure = structured_data if isinstance(structured_data, dict) else {}
            if exact:
                for req in state.answer_requirements:
                    if req.get("lifecycle_status") != "active" or req["id"] not in execution_binding.get("requirement_ids", []):
                        continue
                    for delivery in req.get("necessary_deliveries", []):
                        if (delivery["id"] not in execution_binding.get("required_delivery_ids", [])
                                or delivery["kind"] != "operation" or delivery["scope"].get("operation") != spec):
                            continue
                        failures = req.setdefault("source_binding", {}).setdefault("operation_failures", {})
                        if failure.get("error_type") in ({"mcp_server_not_found", "mcp_config_write_failed"} if tool_name in MCP_CONFIG_OPERATIONS else {"conversation_export_failed"}):
                            failures[delivery["id"]] = {"operation": spec, "code": failure["error_type"], "reason": failure["error"]}
                        elif not failed:
                            failures.pop(delivery["id"], None)
            if state.answer_requirements != before_requirements:
                try:
                    state.save()
                except Exception:
                    state.answer_requirements = before_requirements
                    raise
        if state is not None and tool_name=="create_chart" and execution_binding is not None:
            from data_agent.agent.publication.deliveries import record_chart_delivery_failure
            record_chart_delivery_failure(self.context,execution_binding,tool_args or {},structured_data,
                                          is_error=failed)
        if failed:
            return ""

        add_receipt = getattr(state, "add_tool_receipt", None)
        if not callable(add_receipt):
            return ""
        try:
            from copy import deepcopy
            binding = deepcopy(execution_binding) if execution_binding is not None else {}
            # Post-dispatch observation can retain diagnostic data provenance,
            # but cannot acquire a formal plan or delivery identity retroactively.
            if execution_binding is None:
                binding.update(plan_id="", plan_sha256="", step_id="",
                               requirement_ids=[], required_delivery_ids=[])
            input_identities = binding.pop("input_data_identities", {})
            args = dict(tool_args or {})
            from data_agent.agent.publication.native import OPERATION_TOOLS,DATASET_OPERATIONS
            nondata_operation=tool_name in OPERATION_TOOLS-DATASET_OPERATIONS
            dataset_refs = [
                str(args[key])
                for key in ("name", "data", "source", "other_name", "save_as")
                if not nondata_operation and isinstance(args.get(key), str) and args[key].strip()
            ]
            if tool_name == "list_data":
                dataset_refs.extend(input_identities)
            if tool_name=="transform_data":
                from data_agent.tools.data_transform import _transform_sources
                dataset_refs.extend(_transform_sources(args))
            if tool_name in {"load_data","reload_data","load_sql"}:
                dataset_refs.append(args.get("name","main"))
            if isinstance(args.get("datasets"), str):
                dataset_refs.extend(name.strip() for name in args["datasets"].split(",") if name.strip())
            actual_reads = (structured_data or {}).get("dataset_reads") if tool_name in {"run_python","interpret_dataset"} else None
            if isinstance(actual_reads, list):
                dataset_refs.extend(name for name in actual_reads if isinstance(name, str) and name)
            if isinstance(structured_data, dict):
                for key in ("dataset", "derived_dataset"):
                    if isinstance(structured_data.get(key), str):
                        dataset_refs.append(structured_data[key])
            dataset_refs = list(dict.fromkeys(dataset_refs))
            detail_ref: dict[str, str] = {}
            structured_result_sha256 = ""
            if structured_data is not None:
                try:
                    from data_agent.tools._utils import persist_detail

                    # Provider call IDs are unbounded and may be reused across
                    # rounds. A fixed-length call hash plus the payload digest
                    # keeps the path stable, bounded, and immutable. The same
                    # helper is used for the reference shown to the model.
                    detail_key, structured_result_sha256 = _structured_detail_identity(
                        str(tool_call_id or tool_name), structured_data
                    )
                    detail_path = persist_detail(self.session_id, detail_key, structured_data)
                    detail_ref = {
                        "path": f"tool_outputs/{detail_path.name}",
                        "sha256": "sha256:" + hashlib.sha256(detail_path.read_bytes()).hexdigest(),
                    }
                except Exception as exc:
                    logger.warning(
                        "Structured result detail persistence failed",
                        extra={"extra_data": {"tool": tool_name, "error": str(exc)}},
                    )
            identities = {
                name: self.context.workspace.get_data_identity(name) for name in dataset_refs
                if self.context.workspace.get_data_identity(name)
            }
            for name in dataset_refs:
                expected = input_identities.get(name)
                if expected:
                    if self.context.workspace._receipt_identity_matches(name, expected):
                        identities[name] = expected
                    else:
                        identities.pop(name, None)
            if isinstance(actual_reads, list):
                captured = input_identities if tool_name=="interpret_dataset" else structured_data.get("dataset_read_identities") or {}
                identities = {name: captured[name] for name in actual_reads
                              if isinstance(name, str) and isinstance(captured.get(name), dict)
                              and self.context.workspace._receipt_identity_matches(name, captured[name])}
            receipt = add_receipt({
                "tool_name": tool_name,
                **binding,
                "tool_call_id": str(tool_call_id or ""),
                "arguments": args,
                "dataset_refs": dataset_refs,
                "data_identities": identities,
                "structured_result_sha256": structured_result_sha256,
                "result_sha256": "sha256:" + hashlib.sha256(
                    (tool_msg_content or "").encode("utf-8")
                ).hexdigest(),
                "result_preview": (tool_msg_content or "")[:2000],
                "detail_ref": detail_ref,
            })
            receipt_id = str(receipt.get("id") or "")
            if receipt_id and (tool_name in {'transform_data','derive_field','synthesize_time_series'} or tool_name=="top_n" and args.get("save_as")):
                try:self.context.workspace._register_child_contract(receipt_id)
                except Exception as exc:
                    logger.warning("Derived contract unavailable; original operation receipt retained",
                        extra={"extra_data":{"receipt_id":receipt_id,"error":str(exc)}})
            if receipt_id and execution_binding is not None and tool_name in {"load_data","reload_data","load_sql"}:
                # Only a successful host load can verify a pending replacement's
                # new source. Older goals and already frozen plans are untouched.
                before_requirements=deepcopy(state.answer_requirements)
                try:
                    for req in state.answer_requirements:
                        pending=req.get("source_binding",{})
                        if req.get("lifecycle_status")!="active" or req["id"] not in self.context.turn_requirement_ids or pending.get("status")!="pending": continue
                        from data_agent.agent.publication.requirements import target_datasets
                        for name in target_datasets(req):
                            identity=self.context.workspace._publication_data_identity(name)
                            if name==args.get("name","main") and identity and self.context.workspace._receipt_identity_matches(name,identities.get(name,{})):
                                pending.setdefault("verified_load_receipts",{})[name]=receipt_id
                    if state.answer_requirements!=before_requirements: state.save()
                except Exception:
                    state.answer_requirements=before_requirements
                    raise
            if receipt_id:
                self.context.turn_receipt_ids.append(receipt_id)
            turn_state = getattr(self.context, "turn_state", None)
            receipt_ids = getattr(turn_state, "tool_receipt_ids", None)
            if receipt_id and isinstance(receipt_ids, list):
                receipt_ids.append(receipt_id)
            if receipt_id and tool_name == 'curve_fitting':
                from data_agent.agent.confirmation.declared_measurements import bind_receipt_declaration
                bind_receipt_declaration(self, receipt)
            if receipt_id and binding.get("required_delivery_ids"):
                from data_agent.agent.publication.products import seal_products
                seal_products(self, receipt)
                state.save()
                from data_agent.session.task_manager import task_manager
                try:
                    task_manager.reconcile_deliveries(self.session_id)
                    self.__context_operation("refresh")
                except Exception as exc:
                    logger.warning("Delivery projection failed after receipt persistence", extra={"extra_data": {"receipt_id": receipt_id, "error": str(exc)}})
            return receipt_id
        except Exception as exc:
            logger.warning(
                "Tool receipt recording skipped",
                extra={"extra_data": {"tool": tool_name, "error": str(exc)}},
            )
            if execution_binding and execution_binding.get("required_delivery_ids"):
                from data_agent.agent.publication.contracts import ContractError
                raise ContractError("receipt_persistence", "正式执行的结果/回执未能持久核验，不能交付或继续本轮。") from exc
            return ""





    def _close_ledger_for_published_turn(self) -> None:
        """Host-owned bookkeeping at successful publication.

        The task ledger must not outlive the answer it served: open tasks of
        the active plan are closed with an explicit reason so the audit trail
        stays honest (R21: both M04 runs left eternally-pending tasks and the
        deterministic auditor rightly flags that residue).
        """
        try:
            from data_agent.session.task_manager import task_manager

            task_manager.close_open_tasks_for_publication(
                session_id=self.session_id,
                project_name=self.context.project_name or "",
                reason="superseded_by_publication",
            )
        except Exception:
            # Bookkeeping must never block the published answer; residue (if
            # any) is surfaced by the deterministic scenario auditor instead.
            return

    def _persist_accepted_answer(self,assistant_msg,final_text):
        from data_agent.agent.publication.runtime import commit,export_current_answer_deliveries
        error=commit(self,assistant_msg,final_text)
        if error is None:
            export_current_answer_deliveries(self)
        return error





    def _maybe_replan_after_data_load(self, user_input: str) -> None:
        # A load changes the host request view, never a second semantic decision.
        if getattr(self, "_turn_loaded_data", False):
            self._turn_loaded_data = False
            self._prompt_cache_dirty = True


    def _turn_tool_error_count(self) -> int:
        turn_state = getattr(self.context, "turn_state", None)
        if turn_state is None:
            return 0
        return len(getattr(turn_state, "tool_errors", []) or [])

    def _current_dataset_profile(self) -> str:
        from data_agent.session.workspace import workspace as workspace_obj

        try:
            datasets = workspace_obj.list_datasets()
        except Exception:
            return ""
        profile_lines = []
        for name, info in (datasets or {}).items():
            if isinstance(info, dict):
                rows = info.get("rows", "?")
                cols = info.get("columns", "?")
                columns = info.get("column_names") or []
                column_text = ", ".join(str(col) for col in columns[:10])
                profile_lines.append(f"- {name}: {rows} rows x {cols} cols; columns: {column_text}")
            else:
                profile_lines.append(f"- {name}: {info}")
        return "\n".join(profile_lines)


    @staticmethod
    def _budget_truncation_message(response) -> str | None:
        """Explicit guidance when reasoning exhausted the output budget.

        The client already attempted its bounded budget escalations before the
        response surfaced here; remaining truncation needs user action, not a
        silent empty answer.
        """
        if response is None or getattr(response, "finish_reason", None) != "length":
            return None
        if (getattr(response, "text", "") or "").strip():
            return None
        return (
            "模型推理耗尽了输出预算（已自动提升预算重试仍被截断）。"
            "请在设置中提高 MAX_TOKENS 或更换模型后重试。"
        )







    def _last_external_user_message(self) -> str:
        for msg in reversed(self.messages):
            if msg.get("role") != "user":
                continue
            content = str(msg.get("content") or "")
            stripped = content.lstrip()
            if stripped.startswith("<confirmation_response") or stripped.startswith("<analysis_quality_guard"):
                continue
            return content
        return ""

    def _build_resume_user_input(self, susp: SuspendedForConfirmation, answer: str) -> str:
        original = self._last_external_user_message()
        confirmation = (
            f"Question: {susp.question}\n"
            f"User answered: {answer}"
        )
        if original:
            return f"{original}\n\n{confirmation}"
        return confirmation

    def _confirmation_runtime(self):
        from data_agent.agent.confirmation.runtime import build_action_registry
        from data_agent.agent.confirmation.service import ConfirmationService

        sessions_root = get_config().sessions_resolved
        cached = getattr(self, "_confirmation_service", None)
        cached_root = getattr(self, "_confirmation_service_root", None)
        if cached is None or cached_root != sessions_root:
            cached = ConfirmationService(
                sessions_root,
                action_registry=build_action_registry(),
            )
            self._confirmation_service = cached
            self._confirmation_service_root = sessions_root
        return cached

    def _suspend_for_confirmation_request(
        self,
        request: UserConfirmationRequired,
        *,
        turn_id: str,
        frame=None,
    ) -> SuspendedForConfirmation:
        from data_agent.agent.confirmation.models import ConfirmationStatus
        from data_agent.agent.confirmation.policy import RequestDisposition
        from data_agent.agent.confirmation.runtime import (
            build_direct_question_candidate,
            build_measurement_mapping_candidate,
            confirmation_record_to_loop_result,
        )

        from data_agent.agent.publication.runtime import current_request_uses_data
        business_candidate=getattr(request,'business_candidate',None)
        if business_candidate is not None:
            from data_agent.agent.confirmation.models import QuestionCandidate
            from data_agent.agent.publication.requirements import business_task_binding
            if (not isinstance(business_candidate,QuestionCandidate) or business_candidate.source!='native_business'
                    or business_candidate.session_id!=self.session_id
                    or business_candidate.resolution_params.get('business_task_binding')!=business_task_binding(self.context,
                        unfinished=business_candidate.resolution_params['business_task_binding']['unfinished'])):
                raise ValueError('Business confirmation does not match current original tasks.')
            return self._request_confirmation_candidate(business_candidate)
        if (getattr(self.context.turn_intent,"intent_type",None) in {"analysis_consultation","knowledge_qa"}
                and not current_request_uses_data(self)):
            return "本轮是知识或方案咨询，没有需要阻塞的计算目标。请先交付所需字段、步骤和限制；口径不同可分别说明，不要求先选择或上传。"
        service = self._confirmation_runtime()
        if request.upload_object_binding:
            from data_agent.agent.publication.contracts import ContractError
            if any((request.question, request.options, request.context, request.multi_select,
                    request.confirmation_type, request.blocking_reason, request.state_updates,
                    request.related_task_id, request.related_spec_id, request.measurement_mapping,
                    request.reuse_decision_id, request.necessary_scope)):
                raise ContractError('upload_object_binding', '附件对象提议不能混用其他确认或状态动作。')
            from data_agent.web.blueprints.uploads import build_upload_object_binding_candidate
            from data_agent.agent.publication.turns import RequestFrame
            candidate = build_upload_object_binding_candidate(self, frame or RequestFrame.capture(self),
                request.upload_object_binding, turn_id=turn_id)
            return self._request_confirmation_candidate(candidate)
        if request.necessary_scope:
            from data_agent.agent.confirmation.runtime import build_necessary_scope_candidate
            from data_agent.agent.publication.turns import RequestFrame
            candidate=build_necessary_scope_candidate(self,frame or RequestFrame.capture(self),
                request.necessary_scope,turn_id=turn_id)
            return self._request_confirmation_candidate(candidate)
        # A top-level model mapping cannot cancel unresolved batch members.
        # Batch mappings stay unassessed; the existing per-question gate owns them.
        if request.measurement_mapping and not request.context:
            from data_agent.session.history import CanonicalHistorySnapshot, _history_sha256
            try:
                from data_agent.agent.publication.contracts import strict_loads
                target = (strict_loads(request.measurement_mapping) if isinstance(request.measurement_mapping,str)
                          else request.measurement_mapping)
            except (TypeError, ValueError):
                target = None
            if not isinstance(target, dict) or (set(target) - {"source_message_ref"}) not in (
                {"exact_span", "dataset", "column"},
                {"exact_span", "dataset", "column", "cost_scopes"},
                {"exact_span", "dataset", "column", "x_column", "x_start", "x_end"},
            ):
                return "该指标映射未通过宿主校验；保持单位未评估。"
            span = target["exact_span"]
            if not isinstance(span, str):
                return "该指标映射未通过宿主校验；保持单位未评估。"
            messages = [dict(message) for message in self.messages if isinstance(message, dict)]
            # A confirmation response is not a new canonical request. Keep the
            # exact original frame across serial questions and cold resumes.
            source_ref = target.get("source_message_ref") or (
                frame.request_id if frame is not None else next(
                    (message["request_id"] for message in reversed(messages)
                     if message.get("role") == "user" and message.get("request_id")), None,
                )
            )
            if not isinstance(source_ref, str):
                return "该指标映射未通过宿主校验；保持单位未评估。"
            history = CanonicalHistorySnapshot(
                messages, len(messages), _history_sha256(messages), len(messages),
            )
            # Refresh the real task permission before the producer reads a frame.
            self.__context_operation("refresh")
            candidate = build_measurement_mapping_candidate(
                session_id=self.session_id, turn_id=turn_id,
                workspace=self.context.workspace, canonical_history=history,
                source_message_ref=source_ref, exact_span=span,
                dataset=target["dataset"], column=target["column"],
                x_column=target.get("x_column", ""),
                x_start=target.get("x_start"), x_end=target.get("x_end"),
                cost_scopes=target.get("cost_scopes"),
            )
            if candidate is None:
                return "该指标映射未通过宿主校验；保持单位未评估。"
        else:
            candidate = build_direct_question_candidate(
                session_id=self.session_id,
                turn_id=turn_id,
                message_version=len(self.messages),
                request=request,
            )
        return self._request_confirmation_candidate(candidate)

    def _request_confirmation_candidate(self, candidate):
        from dataclasses import replace
        from data_agent.agent.confirmation.models import ConfirmationStatus
        from data_agent.agent.confirmation.policy import RequestDisposition
        from data_agent.agent.confirmation.runtime import confirmation_record_to_loop_result
        from data_agent.agent.confirmation.runtime import bind_confirmation_candidate
        if (candidate.source == 'host_upload_object_binding.v1'
                or candidate.spec_version == 'upload_object_binding.v1'):
            from data_agent.web.blueprints.uploads import validate_upload_object_binding_candidate
            from data_agent.agent.publication.contracts import ContractError
            if (candidate.source != 'host_upload_object_binding.v1'
                    or candidate.spec_version != 'upload_object_binding.v1'
                    or not validate_upload_object_binding_candidate(self, candidate)):
                raise ContractError('upload_object_binding', '附件对象原问、票据或目标绑定已失效。')
        scope = self.__context_operation("refresh")
        request_id = getattr(self,"_publication_turn_id",candidate.turn_id)
        candidate = bind_confirmation_candidate(candidate, context=self.context,
            scope=scope, request_id=request_id)
        service = self._confirmation_runtime()
        self._expire_stale_confirmation_bindings(service, scope, request_id=request_id)
        from data_agent.agent.confirmation.runtime import bind_referenced_decision
        candidate = bind_referenced_decision(candidate, service=service, context=self.context,
            scope=scope, request_id=request_id)
        if candidate.source=='ask_user_question':
            from data_agent.agent.publication.turns import current_request_root
            from data_agent.agent.publication.contracts import ContractError
            root=current_request_root(self.context.analysis_state,self.messages)
            if root and root.get('uses_data'):
                existing=service._store(self.session_id).load_records()
                decision=service.policy.evaluate(candidate,existing=existing.values())
                if decision.disposition==RequestDisposition.CONFIRMATION:
                    raise ContractError('necessary_scope_required',
                        '当前问题没有可核的必要依赖证明；已有范围不自动授权追加必要问题。确需范围判断时可提议原文锚定的necessary_scope；真实字段/指标风险须沿原宿主证据与确认入口。',
                        path=['necessary_scope'],fault_scope='call',recoverability='correct_proposal')
        intent = self.context.turn_intent
        candidate = replace(candidate,continuation_context={
            "turn_id":getattr(self,"_publication_turn_id",candidate.turn_id),
            "intent":dict(vars(intent)) if intent is not None else {},
            "requirement_ids":list(self.context.turn_requirement_ids),
            "receipt_ids":list(self.context.turn_receipt_ids),
            "tracking":self._continuation_tracking(),
            "execution":self.context.turn_state.checkpoint() if self.context.turn_state is not None else None})
        request_result = service.request(candidate)

        def log_decision(suspended):
            binding = candidate.resolution_params.get("host_binding", {})
            # A grouped policy reason can embed original questions and answers.
            reason = ("Member decisions: " + request_result.disposition.value
                      if candidate.resolution_params.get("question_bindings")
                      else request_result.reason)
            logger.info("Confirmation decision", extra={"extra_data": {
                "event": "confirmation_decision", "producer": candidate.source,
                "disposition": request_result.disposition.value,
                "reason": reason, "suspended": suspended,
                "scope_summary": {
                    "requirement_count": len(self.context.turn_requirement_ids),
                    "object_count": len(binding.get("objects", [])),
                    "bound": binding.get("status") == "host_bound",
                    "data_version": candidate.data_version,
                    "spec_version": candidate.spec_version}}})

        # IC2/设计§5：REUSED 恢复既有答案，不对旧 resolved record 再悬挂；
        # advisory/rejected 同样以一次正常工具响应继续本轮。
        if (
            request_result.disposition == RequestDisposition.REUSED
            or record_is_none(request_result)
        ):
            from data_agent.agent.confirmation.decision import is_method_approval_shaped
            turn_state = getattr(self.context, "turn_state", None)
            if (request_result.disposition != RequestDisposition.REUSED
                    and is_method_approval_shaped(candidate) and turn_state is not None):
                # Wording cannot buy another allowance for the same irrelevant
                # permission under the current host-owned goal/plan/scope.
                host_scope = {"kind": "nonblocking_method_permission",
                    "operation": candidate.operation,
                    "requirement_ids": sorted(self.context.turn_requirement_ids),
                    "requirement_revision": self.context.analysis_state.requirement_revision,
                    "plan_id": (self.context.analysis_state.analysis_plan or {}).get("id", ""),
                    "data_version": candidate.data_version, "spec_version": candidate.spec_version}
                if turn_state.record_nonblocking_permission(host_scope):
                    from data_agent.agent.execution_control import BudgetExceeded
                    self._close_tools_on_budget_exhaustion(BudgetExceeded(
                        "通用方法许可重复询问已耗尽现有无效调用额度；保留已核结果与未决缺口。",
                        code="repeated_nonblocking_permission"))
            log_decision(False)
            return self._nonblocking_confirmation_response(request_result)

        record = request_result.record
        checkpoint = service.checkpoint(self.session_id, eligible_ids={record.confirmation_id})
        if checkpoint is not None and checkpoint.confirmation_id == record.confirmation_id:
            record = checkpoint
        elif record.status == ConfirmationStatus.PENDING:
            record = service.get(self.session_id, record.confirmation_id)
            if record.status == ConfirmationStatus.PENDING:
                raise RuntimeError(
                    f"confirmation {record.confirmation_id} was not suspended"
                )

        result = confirmation_record_to_loop_result(
            record,
            {"messages": self._serialize_messages()},
        )
        log_decision(isinstance(result, SuspendedForConfirmation))
        return result

    def _nonblocking_confirmation_response(self, request_result) -> str:
        """Tool-response text for advisory/reused/rejected confirmation results."""
        from data_agent.agent.confirmation.policy import RequestDisposition

        if (
            request_result.disposition == RequestDisposition.REUSED
            and request_result.reused_confirmation_id
        ):
            try:
                service = self._confirmation_runtime()
                reused = service.get(self.session_id, request_result.reused_confirmation_id)
                answer = reused.response if reused is not None else None
                original_question = reused.question if reused is not None else ""
                question_id = getattr(request_result, "reused_question_id", "")
                if question_id and reused is not None:
                    from data_agent.agent.confirmation.decision import resolved_question_records
                    member = next((r for r in resolved_question_records(reused)
                                   if r.resolution_params.get("_question_id") == question_id), None)
                    answer = member.response if member is not None else None
                    original_question = member.question if member is not None else ""
            except Exception:
                answer = None
            if answer not in (None, "", [], {}):
                return (
                    f"此前的回答仍然适用（原问题：{original_question}）：{json.dumps(answer, ensure_ascii=False, default=str)}。"
                    "如业务口径已变化，请说明新的具体口径。"
                )
        return (
            f"该问题无需用户确认：{request_result.reason}。"
            "请直接继续当前任务；只有当具体业务口径（分母/时间窗/人群/成本范围等）"
            "确实缺失且会改变结论时才询问用户。"
        )

    def _suspend_for_required_question_payload(
        self,
        payload: dict[str, Any],
        *,
        source: str,
        operation: str,
        producer_spec_version: str = "",
    ) -> SuspendedForConfirmation | None:
        from data_agent.agent.confirmation.runtime import build_required_question_candidate

        candidate = build_required_question_candidate(
            session_id=self.session_id,
            turn_id=str(payload.get("confirmation_type") or operation or "auto_required_question"),
            message_version=len(self.messages),
            request=payload,
            source=source,
            operation=operation or "auto_required_question",
        )
        if producer_spec_version:
            from dataclasses import replace
            candidate = replace(candidate, spec_version=producer_spec_version)
        result = self._request_confirmation_candidate(candidate)
        return result if isinstance(result, SuspendedForConfirmation) else None

    def _expire_stale_confirmation_bindings(self, service, scope, request_id=None):
        from data_agent.agent.confirmation.runtime import confirmation_binding_is_current, confirmation_ids_for_request
        from data_agent.agent.confirmation.models import ConfirmationStatus
        if request_id is None:
            request_id = getattr(self,"_publication_turn_id",None)
        records = service._store(self.session_id).load_records()
        eligible = confirmation_ids_for_request(self.context.analysis_state, self.messages, records, include_retired=True)
        for record in records.values():
            request_only = record.resolution_params.get('host_binding', {}).get('status') == 'request_only'
            if ((eligible is None or record.confirmation_id in eligible or request_only)
                    and record.status in {ConfirmationStatus.PENDING, ConfirmationStatus.SUSPENDED}
                    and not confirmation_binding_is_current(record, context=self.context, scope=scope, request_id=request_id)):
                service.expire(self.session_id, record.confirmation_id, record.version,
                    "confirmation_host_binding_changed: 本次请求、原需求、相关对象版本或原权限已变化，未应用用户回答。")

    def _runtime_confirmation_checkpoint(self, *, scope=None) -> SuspendedForConfirmation | None:
        from data_agent.agent.confirmation.runtime import confirmation_record_to_loop_result, confirmation_ids_for_request

        service = self._confirmation_runtime()
        records = service._store(self.session_id).load_records()
        if not records:
            return None
        # Tool admission already owns a fresh pre-execution snapshot. A
        # second refresh here must not consume the guard checkpoint or turn
        # a transient authoritative error into permission to execute.
        scope = self.__context_operation('refresh') if scope is None else scope
        if scope.phase == 'error':
            return None  # Preserve both the error and the durable card.
        self._expire_stale_confirmation_bindings(service, scope)
        records = service._store(self.session_id).load_records()
        eligible = confirmation_ids_for_request(self.context.analysis_state, self.messages, records)
        record = service.checkpoint(self.session_id, eligible_ids=eligible)
        if record is None:
            return None
        return confirmation_record_to_loop_result(
            record,
            {"messages": self._serialize_messages()},
        )

    def _suspended_event(self, susp: SuspendedForConfirmation) -> dict[str, Any]:
        confirmation_id = susp.confirmation_id or susp.suspension_id
        return {
            "type": "suspended",
            "confirmation_id": confirmation_id,
            "suspension_id": confirmation_id,
            "version": susp.version,
            "question": susp.question,
            "options": susp.options,
            "context": susp.context,
            "multi_select": susp.multi_select,
            "allow_free_text": susp.allow_free_text,
            "confirmation_type": susp.confirmation_type,
            "blocking_reason": susp.blocking_reason,
            "related_task_id": susp.related_task_id,
            "related_spec_id": susp.related_spec_id,
        }

    def _runtime_suspension_for_resume(
        self,
        confirmation_id: str,
    ) -> SuspendedForConfirmation | None:
        from data_agent.agent.confirmation.runtime import confirmation_record_to_loop_result
        from data_agent.agent.confirmation_policy import is_obsolete_confirmation_record

        try:
            record = self._confirmation_runtime().get(self.session_id, confirmation_id)
        except KeyError:
            return None
        if is_obsolete_confirmation_record(record):
            return None
        return confirmation_record_to_loop_result(
            record,
            {"messages": self._serialize_messages()},
        )

    def _load_confirmation_for_resume(
        self,
        confirmation_id: str,
    ) -> SuspendedForConfirmation | None:
        return self._runtime_suspension_for_resume(confirmation_id)

    def _rootless_control_checkpoint(self, record):
        """Recognize an original durable control capture, never a new budget grant.

        Called only with the record just read by the real confirmation service.
        Current source/ACL/version/answer checks remain at their original owners.
        """
        from collections.abc import Mapping
        from data_agent.agent.publication.contracts import digest, encode
        from data_agent.agent.publication.requirements import ORIGIN

        prepared = record.continuation_context
        # ConfirmationRecord owns an outer MappingProxyType, not the JSON
        # snapshot's dict. Keep that actual typed-record protocol intact.
        if (record.session_id != self.session_id or not isinstance(prepared, Mapping)
                or not isinstance(prepared.get('turn_id'), str) or not prepared['turn_id']):
            return False
        state = self.context.analysis_state
        requirements = getattr(state, 'answer_requirements', None)
        if (not isinstance(requirements, list) or any(not isinstance(r, dict)
                or not isinstance(r.get('id'), str) or not r['id'] for r in requirements)):
            return False
        # A native root with its flag removed is still a native request. Its
        # frozen deterministic ID cannot become a component result identity.
        native = {'request_root', 'execution_authorization', 'budget_selection',
                  'business_request', 'business_requirement_id', 'confirmed_necessary_scope'}
        if (getattr(state, 'active_business_requirement_id', None)
                or any(r.get('semantic_kind') == 'request' or native.intersection(r) for r in requirements)):
            return False
        live = self.context.turn_state
        if live is not None and any(hasattr(live, key) for key in
                ('_budget_policy_origin', '_authorization_pending_binding')):
            return False
        execution = prepared.get('execution')
        checkpoint_state = execution.get('state') if isinstance(execution, Mapping) else None
        if (not isinstance(execution, Mapping) or execution.get('schema') != 'turn_execution_checkpoint.v1'
                or not isinstance(checkpoint_state, Mapping)
                or not isinstance(checkpoint_state.get('budget'), Mapping)):
            return False  # Existing from_checkpoint still owns typed corruption.
        params = record.resolution_params
        if not isinstance(params, Mapping) or any(key in params for key in ('necessary_scope', 'measurement_mapping', 'business_task_binding')):
            return False
        captured = prepared.get('requirement_ids')
        if (not isinstance(captured, list) or any(not isinstance(rid, str) or not rid for rid in captured)
                or len(captured) != len(set(captured))):
            return False
        binding = params.get('host_binding')
        if not isinstance(binding, dict) or binding.get('session_id') != self.session_id:
            return False
        if not captured:
            # Original unbound control question: later version/current-request
            # checks still expire stale occurrences before any state action.
            return (set(binding) == {'status', 'session_id', 'request_id'}
                and binding['status'] == 'request_only' and binding['request_id'] == prepared['turn_id']
                and record.resolution_action == 'record_confirmation_answer'
                and not params.get('state_updates'))
        if binding.get('status') != 'host_bound':
            return False
        originals = binding.get('requirements')
        sources = binding.get('requirement_sources')
        if (not isinstance(originals, list) or not isinstance(sources, list)
                or any(not isinstance(r, dict) or not isinstance(r.get('id'), str)
                    or not r['id'] for r in [*originals, *sources])
                or len(originals) != len(captured) or len(sources) != len(captured)
                or {r.get('id') for r in originals} != set(captured)
                or {r.get('id') for r in sources} != set(captured)):
            return False
        current = {r.get('id'): r for r in requirements}
        if len(current) != len(requirements):
            return False
        for rid in captured:
            requirement = current.get(rid)
            source = next(r for r in sources if r['id'] == rid)
            original = next(r for r in originals if r['id'] == rid)
            if (requirement is None or requirement.get('origin') != ORIGIN
                    or requirement.get('semantic_kind') != 'result'
                    or set(original) != {'id', 'business_scope'} or not isinstance(original['business_scope'], dict)
                    or set(source) != {'id', 'source_message_ref', 'source_start', 'source_end', 'original_text'}
                    or not isinstance(source['source_message_ref'], str) or not source['source_message_ref']
                    or type(source['source_start']) is not int or type(source['source_end']) is not int
                    or not isinstance(source['original_text'], str)
                    or not 0 <= source['source_start'] < source['source_end']
                    or source['source_end'] - source['source_start'] != len(source['original_text'])):
                return False
            native_id = 'rq_' + digest(encode([self.session_id, source['source_message_ref'], 'request'])).removeprefix('sha256:')[:20]
            if rid == native_id:
                return False
        # This establishes original capture provenance only. Do not compare
        # current source text/scope/ACL here and steal the old binding refusal.
        return True

    def _resolve_runtime_confirmation(
        self,
        susp: SuspendedForConfirmation,
        user_response: str,
        *,
        expected_version: int | None = None,
        idempotency_key: str = "",
    ) -> SuspendedForConfirmation:
        from data_agent.agent.confirmation.runtime import confirmation_record_to_loop_result

        confirmation_id = susp.confirmation_id or susp.suspension_id
        service = self._confirmation_runtime()
        record = service.get(self.session_id, confirmation_id)
        rootless_control = self._rootless_control_checkpoint(record)
        if any(r.get('request_root') for r in self.context.analysis_state.answer_requirements):
            from data_agent.agent.confirmation.runtime import confirmation_ids_for_request
            from data_agent.agent.confirmation.service import ConfirmationVersionConflict
            eligible = confirmation_ids_for_request(self.context.analysis_state, self.messages,
                {record.confirmation_id: record})
            if eligible is None or record.confirmation_id not in eligible:
                # Check before restoring tracking/budget or applying any answer.
                # Another business's temporary scope cannot expire this record.
                raise ConfirmationVersionConflict('确认不属于当前原请求或其实际选定业务；未恢复旧续接或应用回答。')
        prepared = record.continuation_context
        if prepared:
            from data_agent.agent.confirmation.models import ConfirmationStatus
            from data_agent.agent.confirmation.service import ConfirmationVersionConflict
            # The original typed terminal failure closes this continuation.
            # Replaying a completed answer is safe; re-entering failed work is not.
            if record.status!=ConfirmationStatus.SUSPENDED:
                start=next((i for i in range(len(self.messages)-1,-1,-1)
                    if self.messages[i].get('role')=='user' and self.messages[i].get('request_id')),None)
                source=self.messages[start]['request_id'] if start is not None else None
                same_request=any(r['id'] in prepared['requirement_ids'] and r.get('request_root')
                    and r.get('source_message_ref')==source for r in self.context.analysis_state.answer_requirements)
                failed=same_request and any(m.get('execution_error') or
                    (m.get('tool_issue',{}).get('fault_scope')=='turn' and m['tool_issue'].get('recoverability')=='stop')
                    for m in self.messages[start+1:])
                if failed:
                    from data_agent.agent.publication.runtime import resumed_answer
                    if resumed_answer(self,confirmation_id) is None:
                        raise ConfirmationVersionConflict('原确认续接已失败并关闭；未继续调用或重置原执行额度。')
            from types import SimpleNamespace
            from data_agent.agent.confirmation.service import ConfirmationVersionConflict
            cold=not hasattr(self,'_turn_tools_used')
            if cold:
                # Initialize before any request frame exists. A first receipt
                # must never reset the restored canonical request identity.
                self._reset_turn_tracking()
            restore_execution=cold or getattr(self,'_publication_turn_id',None)!=prepared['turn_id'] or self.context.turn_state is None
            if prepared.get('execution') is not None and restore_execution:
                restored_execution=TurnExecutionState.from_checkpoint(prepared['execution'])
                if not rootless_control:
                    _validate_execution_budget(self, state=restored_execution)
                self.context.turn_state=restored_execution
                tracking=prepared.get('tracking',{})
                if set(tracking)-set(self._continuation_tracking_fields):
                    raise ConfirmationVersionConflict('原确认执行记录字段不可核，未恢复执行。')
                for name,value in tracking.items():
                    expected=getattr(self,name,None)
                    if isinstance(expected,set):value=set(value)
                    elif expected is not None and type(value) is not type(expected):
                        raise ConfirmationVersionConflict('原确认执行记录类型不可核，未恢复执行。')
                    setattr(self,name,copy.deepcopy(value))
            elif self.context.turn_state is None:
                from data_agent.agent.publication.runtime import resumed_answer
                if resumed_answer(self,confirmation_id) is None:
                    raise ConfirmationVersionConflict('原确认缺少可核执行预算，未重置额度或继续调用。')
            self._publication_turn_id = prepared["turn_id"]
            self.context.turn_intent = SimpleNamespace(**prepared["intent"])
            self._last_turn_intent = self.context.turn_intent
            self.context.turn_requirement_ids = list(prepared["requirement_ids"])
            self.context.turn_receipt_ids = list(prepared["receipt_ids"])
            if not rootless_control:
                _validate_execution_budget(self)
        version = int(record.version if expected_version is None else expected_version)
        idempotency_key = str(idempotency_key or "").strip()
        response_text = str(user_response or "").strip()
        lowered = response_text.lower()

        from data_agent.agent.confirmation.models import ConfirmationStatus
        from data_agent.agent.confirmation.service import ConfirmationVersionConflict
        from data_agent.agent.confirmation.runtime import confirmation_binding_is_current
        if (lowered not in {"skipped", "cancelled"} and record.status == ConfirmationStatus.SUSPENDED
                and version == record.version):
            # CLI resumes after _loop has restored the caller's context. Replay
            # the original owner before checking its exact metadata/permissions.
            with self.__context_operation("use"):
                binding_current = confirmation_binding_is_current(
                    record, context=self.context, scope=self.__context_operation("refresh"),
                    request_id=getattr(self,"_publication_turn_id",None))
            if not binding_current:
                service.expire(self.session_id, confirmation_id, record.version,
                    "confirmation_host_binding_changed: 原需求、相关对象版本或原权限已变化，未应用用户回答。")
                raise ConfirmationVersionConflict("确认绑定的需求、相关对象版本或原权限已变化；原回答未应用，请按当前范围重新提问。")

        if lowered == "skipped":
            operation = "skip"
            answer: Any = "skipped"
            resolved = service.skip(
                self.session_id,
                confirmation_id,
                version,
                idempotency_key,
            )
        elif lowered == "cancelled":
            operation = "cancel"
            answer = "cancelled"
            resolved = service.cancel(
                self.session_id,
                confirmation_id,
                version,
                idempotency_key,
            )
        else:
            operation = "answer"
            answer = self._normalise_runtime_answer(record, user_response)
            resolved = service.respond(
                self.session_id,
                confirmation_id,
                answer,
                version,
                idempotency_key,
            )

        return confirmation_record_to_loop_result(
            resolved,
            {"messages": self._serialize_messages()},
        )

    @staticmethod
    def _normalise_runtime_answer(record: Any, user_response: Any) -> Any:
        from data_agent.agent.confirmation.models import AnswerMode

        if record.answer_mode == AnswerMode.MULTI_SELECT:
            if isinstance(user_response, (list, tuple)):
                return [str(value).strip() for value in user_response if str(value).strip()]
            return [
                part.strip()
                for part in str(user_response or "").split(",")
                if part.strip()
            ]
        return str(user_response or "").strip()

    @staticmethod
    def _confirmation_response_key(
        confirmation_id: str,
        operation: str,
        answer: Any,
    ) -> str:
        import hashlib

        payload = json.dumps(
            {
                "confirmation_id": confirmation_id,
                "operation": operation,
                "answer": answer,
            },
            default=str,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return f"loop_resume:{hashlib.sha256(payload).hexdigest()}"

    def run_turn(self, user_input: str) -> str:
        """处理一轮用户输入，返回回复文本。CLI 模式使用。"""
        from data_agent.agent.publication.runtime import require_writable
        require_writable(self.session_id)
        logger.info("Turn started", extra={"extra_data": {"session": self.session_id}})
        self.clear_interrupt()
        self._quality_reminder_injected = False
        self._reset_turn_tracking()
        try:
            result = self._run_sync_turn(user_input)
        except Exception as e:
            self._finish_execution('cancelled' if self._interrupt_event.is_set() else 'failed')
            # 原子性保证：即使失败也写入 assistant 消息，避免连续 user 消息
            import traceback
            tb = traceback.format_exc()
            from data_agent.session.public_messages import PUBLIC_EXECUTION_FAILURE
            self.messages.append({'role':'system','content':'本轮执行失败，内部诊断已记录。',
                'execution_internal':True,'execution_error':{'messages':[str(e)],'type':type(e).__name__}})
            error_msg = "⚠ 分析中断：" + PUBLIC_EXECUTION_FAILURE
            self.messages.append({"role": "assistant", "content": error_msg})
            self._auto_save(persist_workspace=not self._turn_consultation_isolated)
            logger.error("Turn failed", extra={"extra_data": {"error": str(e), "traceback": tb}})
            return error_msg
        if result is None:
            # _loop 耗尽最大轮次返回 None
            fallback = "达到最大轮次限制。"
            self.messages.append({"role": "assistant", "content": fallback})
            self._auto_save(persist_workspace=not self._turn_consultation_isolated)
            return fallback
        if isinstance(result, SuspendedForConfirmation):
            # CLI mode: handle suspension inline by prompting user
            reply = self._handle_cli_suspension(result)
            self._maybe_archive(user_input, reply)
            self._auto_save()
            logger.info("Turn completed (with confirmation)", extra={"extra_data": {"session": self.session_id}})
            return reply
        reply = result.content
        if self._turn_consultation_isolated:
            return reply
        self._maybe_archive(user_input, reply)
        self._auto_save()
        logger.info("Turn completed", extra={"extra_data": {"session": self.session_id}})
        return reply+("\n\n"+result.execution_notice if result.execution_notice else "")

    def run_turn_structured(self, user_input: str) -> LoopResult:
        """处理一轮用户输入，返回 LoopResult。Web 模式使用。"""
        from data_agent.agent.publication.runtime import require_writable
        require_writable(self.session_id)
        logger.info("Turn started (structured)", extra={"extra_data": {"session": self.session_id}})
        self.clear_interrupt()
        self._quality_reminder_injected = False
        self._reset_turn_tracking()
        try:
            result = self._run_sync_turn(user_input, include_interrupt_context=False)
        except Exception as e:
            self._finish_execution('cancelled' if self._interrupt_event.is_set() else 'failed')
            error_msg = f"⚠ 分析中断：{type(e).__name__}: {e}"
            self.messages.append({"role": "assistant", "content": error_msg})
            self._auto_save(persist_workspace=not self._turn_consultation_isolated)
            return FinalResponse(content=error_msg)
        if result is None:
            fallback = "达到最大轮次限制。"
            self.messages.append({"role": "assistant", "content": fallback})
            self._auto_save(persist_workspace=not self._turn_consultation_isolated)
            return FinalResponse(content=fallback)
        if isinstance(result, FinalResponse) and not self._turn_consultation_isolated:
            self._maybe_archive(user_input, result.content)
            self._auto_save()
            logger.info("Turn completed (structured)", extra={"extra_data": {"session": self.session_id}})
        return result

    def _run_sync_turn(self, user_input, *, include_interrupt_context=True):
        with self.__context_operation("use"):
            scope = self._begin_turn_input(user_input, include_interrupt_context=include_interrupt_context)
            if scope is not None:
                result = self._answer_consultation(user_input, scope)
                if result is not None or self._interrupt_event.is_set():
                    return result
            self._prepare_analysis_turn(user_input)
            question = self._maybe_auto_suspend_for_required_question()
        return question if question is not None else self._loop(user_input)

    def _auto_save(self, *, persist_workspace=True) -> None:
        """自动保存会话状态。增量推送新消息到 JSONL + 全量保存。"""
        with self.__context_operation("use"):
            from data_agent.agent.publication.turns import terminal_recovery_checkpoint
            terminal_recovery_checkpoint(self)
            # Persist the datasets readable in this execution scope before
            # publishing the terminal. No broader storage access is granted.
            from data_agent.session.workspace import workspace
            scope = self.context.workspace_scope
            if persist_workspace and scope is not None and scope.phase in {"legacy", "execution"}:
                names = list(workspace.list_datasets())
                for name in names:
                    workspace.persist_dataset(self.session_id, name)
                if names:
                    workspace.save_meta(self.session_id)
                else:
                    # Persist a truly known empty namespace at the original save
                    # boundary; legacy/corrupt unavailable state must stay unknown.
                    try:workspace.get_transform_log()
                    except ValueError:pass
                    else:workspace.save_meta(self.session_id)
            if self.context.analysis_state is not None:
                self.context.analysis_state.save()
            from data_agent.session.history import save_session, push_messages, ensure_native_session_identity
            # Protocol identity precedes the first durable JSONL message. The
            # existing append and full save keep their original persistence.
            if self._last_jsonl_idx == 0:
                ensure_native_session_identity(self.session_id)
            # 增量推送上次保存后新增的消息
            new_msgs = self.messages[self._last_jsonl_idx:]
            if new_msgs:
                push_messages(self.session_id, new_msgs)
                self._last_jsonl_idx = len(self.messages)
            # 全量保存（会合并 JSONL 并清空）
            save_session(
                self.messages,
                self.session_id,
                data_file=self._last_data_file,
                extra_meta=self._build_session_meta() if persist_workspace else self._consultation_session_meta(),
            )

    def _consultation_session_meta(self) -> dict:
        from data_agent.agent.publication.contracts import SCHEMA
        from data_agent.session.history import _read_meta_file, _session_dir

        saved = _read_meta_file(_session_dir(self.session_id))
        from data_agent.agent.publication.answer_source import source_delivery_checkpoint
        return {"publication_schema": SCHEMA, "project_name": self.context.project_name,
                'source_delivery': source_delivery_checkpoint(self),
                **{key:saved[key] for key in ("datasets", "loaded_skills", "data_file", "tag") if key in saved}}

    def _build_session_meta(self) -> dict:
        """构建丰富的 session 元数据。"""
        from data_agent.agent.publication.contracts import SCHEMA
        from data_agent.agent.publication.turns import terminal_recovery_checkpoint
        from data_agent.agent.publication.answer_source import source_delivery_checkpoint
        from data_agent.session.workspace import workspace

        datasets = workspace.list_datasets()
        loaded_skills = []
        if self._skill_loader and self._skill_loader.list_loaded():
            loaded_skills = [s.name for s in self._skill_loader.list_loaded()]

        return {
            "publication_schema":SCHEMA,
            "terminal_recovery": terminal_recovery_checkpoint(self),
            'source_delivery': source_delivery_checkpoint(self),
            "project_name": self.context.project_name,
            "datasets": {
                name: {"rows": info["rows"], "columns": info["columns"]}
                for name, info in datasets.items()
            },
            "loaded_skills": loaded_skills,
            "message_count": len(self.messages),
        }

    def resume_turn(
        self,
        suspension_id: str,
        user_response: str,
        *,
        expected_version: int | None = None,
        idempotency_key: str = "",
    ) -> LoopResult:
        """Resume after user answers a suspended question. Web mode."""
        from data_agent.agent.publication.runtime import require_writable
        require_writable(self.session_id)
        from data_agent.agent.publication.runtime import resumed_answer
        susp = self._load_confirmation_for_resume(suspension_id)
        if not susp:
            return FinalResponse(content=f"Error: runtime confirmation {suspension_id} not found")
        try:
            susp = self._resolve_runtime_confirmation(
                susp,
                user_response,
                expected_version=expected_version,
                idempotency_key=idempotency_key,
            )
        except Exception as exc:
            return FinalResponse(content=f"Error: {exc}")
        replay=resumed_answer(self,suspension_id)
        if replay is not None:
            return FinalResponse(content=replay["body"])
        record = self._confirmation_runtime().get(self.session_id, suspension_id)
        if record.resolution_params.get("question_bindings"):
            user_response = record.response
        self._resolve_confirmation(susp, user_response)
        self._track_confirmed_result_for_publication(susp)
        resumed_input = self._build_resume_user_input(susp, user_response)
        confirmation_id = susp.confirmation_id or susp.suspension_id

        self._append_confirmation_response(susp, user_response, record)
        pending_mapping = self._auto_measurement_question()
        if pending_mapping is not None:
            self._auto_save()
            return pending_mapping
        result = self._loop(resumed_input)
        if isinstance(result, FinalResponse):
            if getattr(self,'_accepted_answer',None) is not None:
                self._maybe_archive("", result.content)
            # Sync/CLI continuation owns the same durable call/result closure
            # as the streaming Web adapter, including a terminal tool failure.
            self._auto_save()
        return result

    def _append_confirmation_response(self, susp, user_response, record) -> None:
        """Keep the protocol value for execution and the exact selected label for display."""
        confirmation_id = susp.confirmation_id or susp.suspension_id
        options = {option.value: option for option in record.options}
        values = record.response if isinstance(record.response, (list, tuple)) else [record.response]
        selected = [options[value] for value in values if isinstance(value, str) and value in options]
        display = "\n".join(
            option.label + ("：" + option.description if option.description else "")
            for option in selected
        ) if selected and len(selected) == len(values) else str(user_response)
        self.messages.append({"role": "user", "content": (
            f"<confirmation_response confirmation_id=\"{confirmation_id}\" suspension_id=\"{confirmation_id}\" version=\"{susp.version}\">\n"
            f"Question: {susp.question}\n"
            f"User answered: {user_response}\n"
            f"</confirmation_response>"
        ), "confirmation_display": {"question": record.question, "answer": display}})

    def _track_confirmed_result_for_publication(self, susp: SuspendedForConfirmation) -> None:
        """Carry original result identity through a business-scope resume."""
        self._resumed_result_requirement_ids = []
        self._resumed_analysis_goal_id = ""
        self._resumed_business_confirmation_id = ""
        record=self._confirmation_runtime().get(self.session_id,susp.confirmation_id or susp.suspension_id)
        if record is not None and record.source=='native_business':
            self._resumed_business_confirmation_id=record.confirmation_id
            return
        if susp.confirmation_type not in {"metric_scope", "metric_definition"}:
            return
        self._resumed_business_confirmation_id = str(
            getattr(susp, "confirmation_id", "") or getattr(susp, "suspension_id", "") or ""
        )
        state = getattr(self.context, "analysis_state", None)
        spec = getattr(state, "analysis_spec", None)
        if isinstance(spec, dict) and spec.get("id") and spec.get("goal"):
            self._resumed_analysis_goal_id = str(spec["id"])
        self._resumed_result_requirement_ids = [
            str(item["id"])
            for item in (getattr(state, "answer_requirements", []) or [])
            if isinstance(item, dict) and item.get("id")
            and item.get("origin") == "canonical_requirement.v3"
            and item.get("semantic_kind") == "result"
            and item.get("lifecycle_status", "active") == "active"
        ]

    @staticmethod
    def _cli_confirmation_answer(result):
        """Carry actual selected values and explicit text to the original service."""
        if "answer_values" in result:
            return result["answer_values"]
        if not result.get("is_free_input"):
            if result.get("selected_options"):
                return [option.get("value", option.get("label")) for option in result["selected_options"]]
            if result.get("selected_option"):
                option = result["selected_option"]
                return option.get("value", option.get("label"))
        return result.get("answer", "cancelled")

    def _handle_cli_suspension(self, susp: SuspendedForConfirmation) -> str:
        """Handle a suspension in CLI mode by prompting the user directly.

        Pauses CLI output before displaying the question so it's not overwritten.
        Loops to handle multiple consecutive suspensions.
        """
        from data_agent.tools.interaction import _ask_multiple, _ask_single

        while True:
            if self.cli_pauser:
                self.cli_pauser.pause()

            parsed_questions = []
            if susp.context:
                try:
                    parsed = json.loads(susp.context)
                    if isinstance(parsed, list) and parsed and all(isinstance(q, dict) for q in parsed):
                        parsed_questions = parsed
                except json.JSONDecodeError:
                    parsed_questions = []

            if parsed_questions:
                result = _ask_multiple(parsed_questions)
            else:
                result = _ask_single(
                    question_text=susp.question,
                    options=susp.options,
                    multi_select=susp.multi_select,
                )

            if self.cli_pauser:
                self.cli_pauser.resume()

            if parsed_questions:
                answers = result.get("answers", [])
                normalized = []
                for item in answers:
                    value = self._cli_confirmation_answer(item)
                    normalized.append({"question_id": item["question_id"], "question": item["question"],
                                       "answer": value, "is_free_input": bool(item.get("is_free_input"))})
                answer = json.dumps(normalized, ensure_ascii=False)
            else:
                answer = self._cli_confirmation_answer(result)
            susp = self._resolve_runtime_confirmation(susp, answer, expected_version=susp.version,
                idempotency_key=self._confirmation_response_key(susp.confirmation_id, "cli", answer))
            record = self._confirmation_runtime().get(self.session_id, susp.confirmation_id)
            if record.resolution_params.get("question_bindings"):
                answer = record.response
            self._resolve_confirmation(susp, answer)
            resumed_input = self._build_resume_user_input(susp, answer)

            self.messages.append({"role": "user", "content": (
                f"<confirmation_response suspension_id=\"{susp.suspension_id}\">\n"
                f"Question: {susp.question}\n"
                f"User answered: {answer}\n"
                f"</confirmation_response>"
            )})

            loop_result = self._loop(resumed_input)

            if isinstance(loop_result, FinalResponse):
                return loop_result.content
            elif isinstance(loop_result, SuspendedForConfirmation):
                # Another suspension — loop again
                susp = loop_result
                continue
            else:
                # None (max rounds) or unexpected
                return loop_result.content if hasattr(loop_result, "content") else "达到最大轮次限制。"

    def _resolve_confirmation(self, susp: SuspendedForConfirmation, answer: str) -> None:
        """Refresh the live projection of the one service-owned resolution."""
        from data_agent.agent.analysis_state import load_analysis_state
        from data_agent.agent.confirmation.models import ConfirmationStatus
        record = self._confirmation_runtime().get(self.session_id, susp.confirmation_id or susp.suspension_id)
        if record.status not in {ConfirmationStatus.RESOLVED, ConfirmationStatus.SKIPPED, ConfirmationStatus.CANCELLED}:
            raise RuntimeError("confirmation has no durable user resolution")
        live = self.context.analysis_state
        # Recording a business answer has no state action. Keep the active turn's
        # requirements; only a resolved state action changes the durable state.
        stored = live
        if stored is None or (record.status == ConfirmationStatus.RESOLVED
                              and record.resolution_action != "record_confirmation_answer"):
            stored = load_analysis_state(self.session_id)
        pending_id = record.resolution_params.get("pending_state_id")
        pending = [item for item in stored.pending_confirmations if item.get("id") == pending_id] if pending_id else []
        if len(pending) == 1:
            pending[0]["status"] = record.status.value
            pending[0]["answer"] = record.response
            stored.save()
            from data_agent.session.task_manager import task_manager
            task_id = record.resolution_params.get("related_task_id")
            task = task_manager.get(task_id) if task_id else None
            if (task and task.get("session_id") == self.session_id and task.get("node_type") == "confirmation"
                    and pending_id in (task.get("confirmation_ids") or [])):
                task_manager.update(task_id, status="completed" if record.status == ConfirmationStatus.RESOLVED else "superseded",
                    confirmation_ids=list(dict.fromkeys(list(task.get("confirmation_ids") or []) + [record.confirmation_id])),
                    result_summary="用户确认: " + str(record.response), completed_by="confirmation")
        if live is None:
            self.context.analysis_state = stored
        elif live is not stored:
            live.__dict__.clear()
            live.__dict__.update(stored.__dict__)

    def _prepare_provider_request(self):
        """Assemble and budget the same complete request for sync and streaming."""
        from data_agent.llm.request_policy import resolve_request_budget
        from data_agent.llm.client import _convert_tools
        self._repair_broken_tool_sequence()
        system = self._get_system_prompt()
        messages = self._provider_messages()
        if messages is None: return None
        tools = copy.deepcopy(self._tools_for_current_round())
        cfg = get_config()
        model = getattr(self.client, "model_id", None)
        if not isinstance(model, str): model = cfg.model_id
        output = getattr(self.client, "max_tokens", None)
        if type(output) is not int: output = cfg.max_tokens
        policy = resolve_request_budget(model, cfg, output)
        def estimate():
            clean = [{k:v for k,v in m.items() if k not in {"reply_id", "publication_rejected"}} for m in messages]
            return policy.estimate([{"role":"system","content":system}] + clean, _convert_tools(tools) if tools else None)
        projected = estimate()
        if (projected["tokens"] > policy.input_allowance
                or projected.get("soft_tokens") is not None and projected["soft_tokens"] > self.token_threshold
                or getattr(self, "_publication_model_view_issue", None)):
            # One existing compaction attempt, at a safe user-turn boundary.
            # No paid retry or alternate output policy is introduced here.
            self.messages[:] = self.compact_context(self.messages, self._compact_state, auxiliary=True,
                        token_threshold=min(self.token_threshold, policy.input_allowance))
            self._repair_broken_tool_sequence()
            system = self._get_system_prompt()
            messages = self._provider_messages()
            if messages is None: return None
            tools = copy.deepcopy(self._tools_for_current_round())
            projected = estimate()
        if projected["tokens"] > policy.input_allowance:
            from data_agent.llm.request_policy import RequestCapacityError
            raise RequestCapacityError("request_context_capacity", "安全压缩后完整请求仍超过当前模型容量；请分批完成，原证据保留。")
        self._request_budget_estimate = projected
        return {"messages":messages, "tools":tools, "system":system}

    def _model_round(self, round_num: int, *, streaming: bool,
                     _authorization_needed=_authorization_needed, _authorize_once=_authorize_once):
        """The transport adapter ends at one complete, locally bound response."""
        from data_agent.llm.client import StreamComplete, StreamTextDelta, bind_request_frame, bind_request_purpose
        from data_agent.llm.request_policy import close_stream
        from data_agent.agent.publication.turns import RequestFrame
        stream = None
        try:
            needs_authorization = _authorization_needed(self)
            if self.context.turn_state is None:
                from data_agent.agent.publication.contracts import ContractError
                raise ContractError('execution_authorization_budget_state', '正常模型调用缺少原请求执行预算。')
            if needs_authorization:
                yield {"type": "llm_call_start", "round": 0, "purpose": "execution_authorization"}
                _authorize_once(self)
            yield {"type": "llm_call_start", "round": round_num, "purpose": "main"}
            request = self._prepare_provider_request()
            if request is None:
                raise ValueError("invalid_tool_message_sequence")
            frame = RequestFrame.capture(self, tools=request["tools"])
            self._active_request_frame = frame
            response = None
            with bind_request_purpose("main"), bind_request_frame(frame):
                if streaming:
                    stream = self.client.stream_chat_structured(**request)
                    for event in stream:
                        if self._interrupt_event.is_set():
                            return
                        if isinstance(event, StreamComplete):
                            response = event.response
                        # Raw text/thinking never becomes a published answer.
                else:
                    response = self.client.chat(**request)
            if response is None or response.request_frame is not frame:
                raise ValueError("missing_or_wrong_request_frame")
            frame.validate(self)
            from data_agent.agent.publication.answer_source import record_provided
            record_provided(self, frame, request)
            yield {"type": "_response", "response": response, "streamed_text": ""}
        except Exception as exc:
            code = ("acceptance_stopped" if getattr(exc, "error_domain", "") == "acceptance"
                    else getattr(exc, "code", None) or "provider_request_failed")
            failure = {"type": "_round_failure", "code": code, "detail": _provider_failure_detail(exc)}
            from data_agent.llm.request_policy import RequestCapacityError
            if isinstance(exc, RequestCapacityError):
                failure['pre_dispatch_capacity'] = True
            if code == "execution_authorization_storage":
                failure["phase"] = getattr(exc, "phase", None)
            yield failure
        finally:
            close_stream(stream)


    def _confirm_native_input_fields(self, tool, arguments, declarations, _scope_guard=_protected_scope_guard, *, guarded_scope=None):
        """Apply the original confirmation lifecycle to actual producer fields.

        Native admission has established the real task's read boundary. The
        producer may now resolve its own explicit/default column selection,
        before a physical tool call, its budget debit, or a result receipt.
        """
        from data_agent.agent.artifact_refs import declared_field_question, current_field_decisions, normalize_declared_field_uses
        from data_agent.agent.publication.native import declared_input_fields, declared_unit_fields
        if not getattr(self.context.analysis_state, 'cleaning_logs', None):
            return None
        # This path follows the new native plan commit. It needs that plan's
        # real read boundary before producer selection or original hydration;
        # the pre-admission cursor cannot grant this new call's source reads.
        from data_agent.agent.publication.contracts import ContractError
        if guarded_scope is None:
            # A newly committed formal plan must establish its new actual
            # boundary through the original nonreplaceable guard, as before.
            guard_error = _scope_guard(self, tool.name, dict(arguments))
            if guard_error:
                payload = json.loads(guard_error)
                raise ContractError(payload.get('error_type', 'tool_scope'), payload.get('error', guard_error))
            scope = self.context.workspace_scope
        else:
            # Only the same invocation's successful original guard may pass
            # this exact current immutable host object. No wire/dict/bool,
            # copied snapshot, self cache, or second authority refresh.
            from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
            if (not isinstance(guarded_scope, WorkspaceScopeSnapshot)
                    or guarded_scope is not self.context.workspace_scope):
                raise ContractError('producer_field_scope_checkpoint', '字段准入须使用本次原权限核验后的当前读取域。')
            scope = guarded_scope
            if scope.phase == 'error':
                raise ContractError(scope.error_type or 'tool_scope', scope.message)
        sources = {name for declaration in declarations for name in declaration.get('scope', {}).get('datasets', [])}
        if not declarations:
            from data_agent.agent.execution_scope import dataset_arguments_for_tool
            sources = set(dataset_arguments_for_tool(registry, tool.name, arguments))
        if scope.phase != 'legacy' and not sources.issubset(scope.allowed_datasets):
            raise ContractError('dataset_outside_current_task_scope', '生产者声明来源不属于当前真实读取域。')
        decisions = current_field_decisions(self.context.analysis_state, sources)
        if not decisions:
            return None
        resolved = tool.input_fields(self.context, arguments) if tool.input_fields is not None else declared_input_fields(declarations)
        if resolved is None:
            # Dynamic program reads remain unknown, never proof that fields
            # are unrelated or that an analysis method is ready. The existing
            # I/O/effect and professional-result verifiers retain their roles.
            return None
        if not isinstance(resolved, dict) or any(not isinstance(name, str) or name not in sources
                or (scope.phase != 'legacy' and name not in scope.allowed_datasets)
                for name, columns in resolved.items()):
            raise ContractError('producer_field_contract', '生产者输入字段合同与实际读取域不一致。')
        fields = normalize_declared_field_uses(resolved)
        for name, columns in declared_unit_fields(declarations).items():
            uses = fields.setdefault(name, {})
            for column in columns:
                uses[column] = uses.get(column, frozenset()) | {'unknown'}
        question = declared_field_question(self.context.analysis_state, fields,
            tool_name=tool.name, decisions=decisions, declared_uses=resolved,
            context=self.context, arguments=arguments, guarded_scope=scope,
            producer=tool.input_fields)
        if question is None:
            return None
        from data_agent.agent.publication.contracts import digest
        return self._suspend_for_required_question_payload(question,
            source='question_need_detector', operation='data_quality_confirmation',
            producer_spec_version='cleaning_fields.v1:' + digest(question['business_scope']))

    @contextmanager
    def _input_preparation_transaction(self, frame, call):
        """Own the existing retirement token until this actual input closes."""
        from data_agent.agent.publication.contracts import ContractError, encode
        prepared = []
        closed = False
        def retain(retirement, sources):
            if prepared:
                raise ContractError('input_transaction_owner', 'One input call cannot prepare two scope transitions.')
            prepared.append((copy.deepcopy(retirement), sources,
                {r['id'] for r in self.context.analysis_state.tool_receipts}, copy.deepcopy(call.arguments)))
        def finish(receipt_id=None):
            nonlocal closed
            if not prepared:
                return
            with self._tool_lock:
                _, _, previous_receipts, arguments = prepared[0]
                current = next((r for r in self.context.analysis_state.answer_requirements
                    if r.get('request_root') and r.get('lifecycle_status') == 'active'
                    and r.get('source_message_ref') == frame.request_id), None)
                receipts = [r for r in self.context.analysis_state.tool_receipts
                    if r['id'] not in previous_receipts and r.get('tool_name') == call.name
                    and r.get('tool_call_id') == call.id and r.get('arguments') == arguments
                    and current and r.get('request_requirement_id') == current['id']]
                if len(receipts) != 1 or receipt_id is not None and receipts[0]['id'] != receipt_id:
                    raise ContractError('input_effect_missing', 'Input preparation has no unique current successful receipt.')
                # Use the original physical effect/SHA/fresh-source fence. This
                # returns immediately only if this same loop call already closed it.
                with self.__context_operation('use'):
                    frame.accept_source_effect(self, receipts[0]['id'])
                closed = True
        try:
            yield retain, finish
        finally:
            if prepared and not closed:
                with self._tool_lock:
                    retirement, sources, _, _ = prepared[0]
                    # commit_ingestion owns data/file/trust rollback. Surviving
                    # writes without closure must not regain old plan authority.
                    if encode(self.context.workspace._publication_source_identities()) != sources:
                        raise ContractError('input_rollback_unknown_effect', 'Input outcome changed sources without a closed current effect; old plan was not restored.')
                    self.rollback_bound_upload(retirement)
                    self._native_admission_state = None

    def _invoke_tool(self, tc, round_num, frame, _scope_guard=_protected_scope_guard,
                     _require_permission=_require_execution_permission, *, _admission_error=None):
        """The normal owner and kernel routes share one input cleanup scope."""
        with self._input_preparation_transaction(frame, tc) as (retain, finish):
            events = self._invoke_tool_prepared(tc, round_num, frame, _scope_guard,
                _require_permission, on_input_preparation=retain, _admission_error=_admission_error)
            if not any(e['type'] in {'error','tool_issue','suspended'} for e in events):
                finish()
            return events

    def _invoke_tool_prepared(self, tc, round_num, frame, _scope_guard=_protected_scope_guard,
                     _require_permission=_require_execution_permission, *, on_input_preparation=None, _admission_error=None,
                     _scope_code=_protected_scope_guard.__code__, _permission_code=_require_execution_permission.__code__,
                     _frame_guards=_frame_guard_identity, _frame_guards_code=_frame_guard_identity.__code__):
        """One admission/execution/receipt owner, independent of scheduling."""
        from copy import deepcopy
        from data_agent.agent.publication.contracts import ContractError
        from data_agent.agent.publication.turns import bind_turn_owner
        from data_agent.tools.registry import ToolResult
        import time
        args = deepcopy(tc.arguments)
        events = [{"type": "tool_call", "tool_call_id": tc.id, "name": tc.name,
                   "arguments": args, "round": round_num}]
        started = time.monotonic()
        binding = {}
        denial_proof = None
        turn_state = getattr(self.context, "turn_state", None)
        try:
            with self._tool_lock:
                if (_scope_guard.__code__ is not _scope_code or _require_permission.__code__ is not _permission_code
                        or _frame_guards.__code__ is not _frame_guards_code
                        or _frame_guards(type(frame)) != frame.guards_json):
                    raise ContractError('execution_authorization_owner', '真实派发守卫或许可所有者已变化。')
                if _admission_error is not None:
                    raise _admission_error
                pre_scope = self.__context_operation("refresh")
                if pre_scope.phase == 'error':
                    raise ContractError(pre_scope.error_type or 'tool_scope', pre_scope.message)
                if self._interrupt_event.is_set():
                    raise ContractError("cancelled", "本轮已取消。")
                frame.validate_admission(self)
                try:
                    accepted = frame.require_offered_tool(self, registry, tc.name)
                except ContractError as exc:
                    if getattr(exc, 'closed_denial_proof', None) and turn_state is not None:
                        # Refused proposals still obey existing time/error limits;
                        # they never record physical tool execution.
                        turn_state.ensure_can_call(tc.name, args)
                        if turn_state.consecutive_errors >= turn_state.budget.max_consecutive_errors:
                            raise BudgetExceeded('Consecutive proposal errors reached the original limit.', code='consecutive_tool_errors')
                    raise
                from data_agent.agent.publication.contracts import encode
                if any(k in args and encode(args[k]) != encode(v) for k, v in accepted.items()):
                    raise ContractError("method_parameters", "实际调用显式改变已接受参数；须先沿原计划明确变更。")
                args.update(deepcopy(accepted))
                _require_permission(self, tc.name, args)
                if tc.name not in {'start_analysis', 'continue_analysis', 'withdraw_current_analysis', 'replace_current_analysis_source'}:
                    suspension = self._runtime_confirmation_checkpoint(scope=pre_scope)
                    if suspension is not None:
                        self.messages.append({'role': 'tool', 'tool_call_id': tc.id,
                            'content': 'Suspended for user confirmation. confirmation_id=' + (suspension.confirmation_id or suspension.suspension_id)})
                        return events + [self._suspended_event(suspension)]
                if self._is_tool_blocked_by_confirmation(tc.name):
                    raise ContractError("confirmation_required", self._blocked_tool_message(tc.name))
                if tc.name=='create_chart':
                    from data_agent.tools.visualization import chart_input_arguments
                    args=chart_input_arguments(self.context,args)
                source_version = self._tool_source_version(tc.name, args)
                if turn_state is not None:
                    turn_state.ensure_can_call(tc.name, args, source_version=source_version)
                from data_agent.agent.publication.turns import admit_native_call
                errors = registry.get(tc.name).argument_errors(args)
                if errors:
                    raise ContractError('invalid_tool_arguments', encode(errors), path=errors[0]['path'], fault_scope='call', recoverability='correct_proposal')
                admission=admit_native_call(self, frame, tc, registry.get(tc.name), args,
                    on_input_preparation=on_input_preparation)
                if isinstance(admission, SuspendedForConfirmation):
                    self.messages.append({'role': 'tool', 'tool_call_id': tc.id,
                        'content': 'Suspended for user confirmation. confirmation_id=' +
                                   (admission.confirmation_id or admission.suspension_id)})
                    return events + [self._suspended_event(admission)]
                if admission:
                    self.__context_operation('refresh')
                scope_error = _scope_guard(self, tc.name, args)
                if scope_error:
                    payload = json.loads(scope_error)
                    raise ContractError(payload.get("error_type", "tool_scope"), payload.get("error", scope_error))
                definition = registry.get(tc.name)
                if admission is not True and definition.input_fields is not None:
                    # Empty/native-metadata declarations create no new formal
                    # plan. Reuse this invocation's already successful original
                    # guard checkpoint before any field callback or execution.
                    declarations = admission.get('execution_deliveries', []) if isinstance(admission, dict) else []
                    suspension = self._confirm_native_input_fields(definition, args, declarations,
                        guarded_scope=self.context.workspace_scope)
                    if suspension is not None:
                        self.messages.append({'role': 'tool', 'tool_call_id': tc.id,
                            'content': 'Suspended for user confirmation. confirmation_id=' +
                                       (suspension.confirmation_id or suspension.suspension_id)})
                        return events + [self._suspended_event(suspension)]
                if not admission and registry.get(tc.name).declare is None:
                    # Metadata and optional annotations belong to this request.
                    # They do not execute the previous producer's active step.
                    root = next(r for r in self.context.analysis_state.answer_requirements
                        if r.get('request_root') and r.get('source_message_ref') == frame.request_id
                        and r.get('lifecycle_status') == 'active')
                    binding = {'plan_id':'','plan_sha256':'','step_id':'','task_id':0,'task_plan_id':'',
                        'requirement_ids':[root['id']], 'required_delivery_ids':[],
                        'execution_deliveries':[], 'input_data_identities':{}}
                else:
                    binding = self._capture_tool_execution_binding(tc.name, args)
                if isinstance(admission, dict):
                    binding.update(plan_id='', plan_sha256='', step_id='', task_id=0, task_plan_id='', **admission)
                request=next(r for r in self.context.analysis_state.answer_requirements
                    if r.get('request_root') and r.get('source_message_ref')==frame.request_id)
                binding['request_requirement_id']=request['id']
                binding['requirement_ids']=list(dict.fromkeys([request['id']]+binding.get('requirement_ids',[])))
                if turn_state is not None:
                    turn_state.record_tool_call(tc.name, args, source_version=source_version)
            with self.__context_operation("use"), bind_turn_owner(self, frame):
                result = registry.execute(tc.name, args)
            with self._tool_lock:
                if (tc.name in {'withdraw_current_analysis','replace_current_analysis_source'} and not result.is_error
                        and isinstance(result.data,dict) and result.data.get('status') in {'withdrawn','source_replaced'}):
                    from data_agent.session.task_manager import task_manager
                    if not task_manager.get_active_plan_id(self.session_id,self.context.project_name or ''):
                        current=next(r for r in self.context.analysis_state.answer_requirements
                            if r.get('request_root') and r.get('source_message_ref')==frame.request_id)
                        self._finish_business_scope_change(current['id'],tc.name)
                post_scope = self.__context_operation("refresh")
                if post_scope.phase == "error":
                    raise ContractError(post_scope.error_type or "tool_scope", post_scope.message)
        except UserConfirmationRequired as exc:
            with self._tool_lock:
                try:
                    suspension = self._suspend_for_confirmation_request(exc, turn_id=tc.id,frame=frame)
                except ContractError as error:
                    data=error.as_tool_error(phase='admission')
                    if turn_state is not None:turn_state.record_tool_error(tc.name,args,data)
                    self.messages.append({'role':'tool','tool_call_id':tc.id,'name':tc.name,
                        'content':json.dumps(data,ensure_ascii=False),'tool_issue':{
                            **{k:data[k] for k in ('code','phase','fault_scope','recoverability','path')},
                            'requirement_ids':list(self.context.turn_requirement_ids),'sources':{},'tool_name':tc.name}})
                    return events+[{'type':'tool_result','tool_call_id':tc.id,'name':tc.name,'web':None,'duration_ms':0}]
                if isinstance(suspension, str):
                    self.messages.append({"role": "tool", "tool_call_id": tc.id, "content": suspension})
                    return events + [{"type": "tool_result", "tool_call_id": tc.id, "name": tc.name,
                                      "web": None, "duration_ms": 0}]
                self.messages.append({"role": "tool", "tool_call_id": tc.id,
                    "content": "Suspended for user confirmation. confirmation_id=" + (suspension.confirmation_id or suspension.suspension_id)})
                return events + [self._suspended_event(suspension)]
        except BudgetExceeded as exc:
            self._close_tools_on_budget_exhaustion(exc)
            result = ToolResult.from_str(json.dumps({"error": str(exc), "error_type": exc.code,
                "code": exc.code, "phase": "admission", "fault_scope": "call", "recoverability": "finalize"}))
        except ContractError as exc:
            denial_proof = getattr(exc, 'closed_denial_proof', None)
            result = ToolResult.from_str(json.dumps(exc.as_tool_error(phase="admission"), ensure_ascii=False))
        except Exception as exc:
            # Metadata lookup and admission use the same fail-closed owner as
            # the original scope guard. No scheduling lookup may escape it.
            from dataclasses import replace
            from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
            current=self.context.workspace_scope
            failed_scope=(replace(current,phase="error",allowed_datasets=frozenset(),
                error_type="workspace_scope_guard_error",message="Workspace scope guard failed.")
                if current is not None else WorkspaceScopeSnapshot(phase="error",session_id=self.session_id,
                    project_name=self.context.project_name or "",error_type="workspace_scope_guard_error",
                    message="Workspace scope guard failed."))
            self.__context_operation("record_worker_refresh_error",failed_scope)
            logger.error("Tool admission failed",extra={"extra_data":{"tool":tc.name,"detail":_provider_failure_detail(exc)}})
            result=ToolResult.from_str(json.dumps(ContractError("workspace_scope_guard_error",
                "Workspace scope guard failed.").as_tool_error(phase="admission")))
        with self._tool_lock:
            content = self._compact_tool_output(result, tc)
            data = result.data if isinstance(result.data, dict) else {}
            failed = result.is_error
            if failed:
                if turn_state is not None:
                    turn_state.record_tool_error(tc.name, args, data)
            receipt = self._record_turn_tool_result(tc.name, content, args, tc.id, result.data, execution_binding=binding)
            if not failed:
                try:
                    with self.__context_operation('use'):
                        frame.accept_source_effect(self, receipt)
                except ContractError as exc:
                    result = ToolResult.from_str(json.dumps(exc.as_tool_error(phase='execution'), ensure_ascii=False))
                    content = self._compact_tool_output(result, tc)
                    data = result.data
                    failed = True
                    if turn_state is not None:
                        turn_state.record_tool_error(tc.name, args, data)
                else:
                    if turn_state is not None:
                        turn_state.record_tool_success()
                        if tc.name == 'tool_search':
                            turn_state.discovered_tools = list(dict.fromkeys([
                                *turn_state.discovered_tools, *(tool['name'] for tool in data.get('tools', [])),
                            ]))
            message = {"role": "tool", "tool_call_id": tc.id, "name": tc.name, "content": content}
            public_result = result.to_web()
            if denial_proof:
                message['permission_refusal'] = denial_proof
                public_result['summary'] = '本次动作未获许可，未执行；继续处理原获准内容。'
            if failed:
                message["public_summary"] = public_result["summary"]
                message["tool_issue"] = {"code": data.get("code") or data.get("error_type") or "execution_failed",
                    "phase": data.get("phase", "execution"), "fault_scope": data.get("fault_scope", "call"),
                    "recoverability": data.get("recoverability", "stop"),
                    "path": data.get('path', []),
                    "requirement_ids": binding.get("requirement_ids") or list(self.context.turn_requirement_ids),
                    "sources": binding.get("input_data_identities", {}), "tool_name": tc.name}
            elif receipt:
                # Resolve only known proposal errors on the very same obligation
                # and source identity. Original failed messages remain untouched.
                message["resolves"] = [m["tool_call_id"] for m in self.messages if m.get("tool_issue", {}).get("recoverability") == "correct_proposal"
                    and m["tool_issue"]["tool_name"] == tc.name
                    and set(m["tool_issue"]["requirement_ids"]) == set(binding.get("requirement_ids", []))
                    and m["tool_issue"]["sources"] == binding.get("input_data_identities", {})]
            self.messages.append(message)
            self._prompt_cache_dirty = True
            if failed:
                events.append({"type": "tool_issue", "tool_call_id": tc.id, "name": tc.name,
                               "issue": message["tool_issue"]})
            events.append({"type": "tool_result", "tool_call_id": tc.id, "name": tc.name,
                "web": public_result, "duration_ms": int((time.monotonic() - started) * 1000)})
            if failed and data.get("recoverability", "stop") == "stop":
                events.append({"type": "error", "code": data.get("code") or data.get("error_type"), "message": data.get("error", "工具执行未完成。")})
            if failed and data.get("recoverability") == "finalize" and not getattr(self, "_turn_budget_exhaustion", None):
                events.append({"type": "error", "code": data.get("code"), "message": data.get("error", "工具执行已停止。")})
            if receipt:
                self.context.analysis_state.save()
                events.append({"type": "products_changed", "session_id": self.session_id,
                               "turn_id": self._publication_turn_id})
            return events

    def _tool_progress_event(self, call, round_num):
        from copy import deepcopy
        definition=registry.get(call.name)
        label=(definition.description.split('。',1)[0].split('\n',1)[0] if definition else call.name)
        return {'type':'tool_call','tool_call_id':call.id,'name':call.name,
            'arguments':deepcopy(call.arguments),'round':round_num,'progress_label':label}

    def _process_tool_calls(self, response, round_num, *, _frame_guards=_frame_guard_identity,
                            _frame_guards_code=_frame_guard_identity.__code__):
        """Scheduling only; every call passes through _invoke_tool."""
        from contextvars import copy_context
        from concurrent.futures import ThreadPoolExecutor
        from data_agent.tools.registry import get_read_only_tools
        calls = response.tool_calls
        from data_agent.agent.publication.contracts import ContractError
        # Inspect the whole batch before any proposal can write. Each dispatch
        # below still repeats admission; no preflight result grants trust.
        hard = None
        denied_calls = {}
        with self._tool_lock:
            for index, tc in enumerate(calls):
                try:
                    if (_frame_guards.__code__ is not _frame_guards_code
                            or _frame_guards(type(response.request_frame)) != response.request_frame.guards_json):
                        raise ContractError('execution_authorization_owner', '本帧真实派发守卫已变化。')
                    response.request_frame.require_offered_tool(self, registry, tc.name)
                except ContractError as exc:
                    if exc.fault_scope == 'turn' or exc.recoverability == 'stop':
                        hard = (index, exc)
                        break
                    if getattr(exc, 'closed_denial_proof', None):
                        denied_calls[tc.id] = tc.name
                except Exception:
                    hard = (index, ContractError('tool_admission_preflight', '本批提议的准入状态不能核定。'))
                    break
        if hard:
            index, refusal = hard
            self._fill_remaining_tool_responses(calls[:index], 0, 'Not dispatched: batch admission stopped.')
            events = self._invoke_tool(calls[index], round_num, response.request_frame, _admission_error=refusal)
            self._fill_remaining_tool_responses(calls[index + 1:], 0, 'Not dispatched: batch admission stopped.')
            retained = None
            if refusal.code == 'tool_contract_changed' and not self._interrupt_event.is_set():
                from data_agent.agent.publication.runtime import retain_verified_results
                retained = retain_verified_results(self, str(refusal), frame=response.request_frame)
            yield from (e for e in events if retained is None or e['type'] != 'error')
            if retained is not None:
                yield {'type': 'text_delta', 'text': retained, 'turn_id': None}
                yield {'type': 'finalized'}
            return
        from data_agent.agent.execution_authorization import pending_action_proposals, authorize_proposed_actions
        proposed = pending_action_proposals(self, calls)
        if proposed:
            yield {"type": "llm_call_start", "round": round_num, "purpose": "execution_authorization"}
            try:
                authorize_proposed_actions(self, response.request_frame, proposed)
            except Exception as exc:
                self._fill_remaining_tool_responses(calls, 0, 'Independent action authorization did not close.')
                if not self._interrupt_event.is_set():
                    from data_agent.agent.publication.runtime import retain_verified_results
                    body = retain_verified_results(self, '受控动作的独立许可未完成，该动作没有执行。')
                    if body is not None:
                        yield {"type": "text_delta", "text": body, "turn_id": None}
                        yield {"type": "finalized"}
                        return
                yield {"type": "error", "code": getattr(exc, 'code', None) or 'execution_authorization_failed',
                       "message": _provider_failure_detail(exc)}
                return
        # Admission mutates the original domain state even for read-only data tools.
        parallel = not denied_calls and len(calls) > 1 and all(tc.name in get_read_only_tools(registry,for_parallel=True) for tc in calls)
        if parallel:
            for tc in calls:
                yield self._tool_progress_event(tc, round_num)
            with ThreadPoolExecutor(max_workers=min(3, len(calls))) as pool:
                futures = [pool.submit(copy_context().run, self._invoke_tool, tc, round_num, response.request_frame) for tc in calls]
                # Executor exit joins all workers before any run can terminate.
                for future in futures:
                    yield from (event for event in future.result() if event['type']!='tool_call')
        else:
            for index, tc in enumerate(calls):
                definition = registry.get(tc.name)
                blocked = [call_id for call_id, name in denied_calls.items()
                           if definition is not None and name in (definition.requires or [])
                           and name not in self.context.executed_tools]
                dependency = (ContractError('tool_dependency_unavailable', '本提案依赖的本批动作未执行，本提案未派发。',
                    phase='dependency', fault_scope='call', recoverability='correct_proposal') if blocked else None)
                yield self._tool_progress_event(tc, round_num)
                events = self._invoke_tool(tc, round_num, response.request_frame, _admission_error=dependency)
                exhausted = bool(getattr(self, '_turn_budget_exhaustion', None))
                stopped = any(e['type'] in {'suspended', 'error'} for e in events) or self._interrupt_event.is_set()
                # Consumers may close this generator immediately on error.
                # Pair unissued calls before exposing that terminal event.
                if exhausted or stopped:
                    self._fill_remaining_tool_responses(calls, index + 1,
                        'Tool execution budget exhausted' if exhausted else 'Turn suspended or cancelled')
                yield from (event for event in events if event['type']!='tool_call')
                if exhausted or stopped:
                    return
        self._auto_save()


    def _answer_consultation(self, question, scope):
        from data_agent.agent.publication.contracts import ContractError, SCHEMA, encode, fields, strict_loads, text
        from data_agent.agent.publication.runtime import commit, snapshot_for_turn
        from data_agent.agent.publication.service import PublicationService
        from data_agent.agent.publication.turns import ensure_request_root, finish_consultation_probe
        from data_agent.llm.client import bind_request_purpose
        from data_agent.session.history import load_canonical_history

        self._request_budget_estimate = None
        if self._interrupt_event.is_set():
            return None
        self._auto_save(persist_workspace=False)
        root = ensure_request_root(self)
        history = load_canonical_history(self.session_id)
        revision = self.context.analysis_state.requirement_revision
        messages = []
        if scope.previous_answer:
            messages.extend([{"role":"user", "content":scope.previous_question},
                             {"role":"assistant", "content":scope.previous_answer}])
        messages.append({"role":"user", "content":question})
        with bind_request_purpose("consultation"):
            response = self.client.chat_once(messages,
                system=("回答通用数据分析咨询或普通寒暄。只使用当前问题、通用知识和输入中明确提供的上一条咨询。"
                        "项目、其他历史、文件、数据及工具均不可用。先理解完整请求及其隐含指代。"
                        "只有能完整独立回答时才给出答复。混合请求、实际计算、结果解释、改写、执行及范围不明均需进入普通流程，"
                        "标记 needs_analysis 为 true。若有可独立回答的部分，可写入 answer。"
                        "只返回 JSON 对象，含 answer（字符串）与 needs_analysis（布尔）。"
                        "解释方法时写清前提、条件、度量口径和边界。"),
                response_format={"type":"json_object"})
        if self._interrupt_event.is_set():
            return None
        if response.finish_reason != "stop" or response.tool_calls:
            raise ContractError("consultation_response", "本轮未收到完整的仅咨询答复。")
        result = strict_loads(response.text)
        fields(result, {"answer", "needs_analysis"})
        if type(result["needs_analysis"]) is not bool or not isinstance(result["answer"], str):
            raise ContractError("consultation_response", "仅咨询答复的范围或正文无效。")
        isolated = not result["needs_analysis"]
        if isolated:
            text(result["answer"])
        finish_consultation_probe(self, root, history_digest=history.sha256,
                                  requirement_revision=revision, isolated=isolated)
        if not isolated:
            self._turn_consultation_isolated = False
            return None
        snapshot = snapshot_for_turn(self, consultation_only=True)
        service = PublicationService(snapshot, consultation_only=True)
        draft = encode({"schema":SCHEMA, "sections":[{"requirement_ids":[root["id"]], "parts":[
            {"kind":"text", "purpose":"knowledge", "text":result["answer"]}]}]})
        self._publication_service = service
        self._accepted_answer = service.publish(draft).as_dict()
        body = self._accepted_answer["body"]
        if self._interrupt_event.is_set():
            return None
        error = commit(self, {"role":"assistant", "content":body}, body)
        if error:
            raise ContractError("consultation_commit", error)
        return FinalResponse(content=body)

    def _stream_turn_impl(self, user_input: str, turn_context: str = "", *, prepare_execution=None):
        """Generator variant of run_turn for SSE streaming. Yields event dicts."""
        from data_agent.agent.publication.runtime import require_writable
        require_writable(self.session_id)
        logger.info("Stream turn started", extra={"extra_data": {"session": self.session_id}})
        if not getattr(self, "_web_interrupt_prepared", False):
            self.clear_interrupt()
        self._web_interrupt_prepared = False
        self._quality_reminder_injected = False
        self._reset_turn_tracking()
        scope = self._begin_turn_input(user_input, turn_context=turn_context)
        if scope is not None:
            yield {"type":"llm_call_start", "round":1, "purpose":"main"}
            try:
                result = self._answer_consultation(user_input, scope)
            except Exception as exc:
                yield {"type":"error", "message":_provider_failure_detail(exc),
                       "code":getattr(exc, "code", None) or "consultation_failed"}
                return
            if self._interrupt_event.is_set():
                return
            if result is not None:
                yield {"type":"text_delta", "text":result.content, "turn_id":None}
                return
        if prepare_execution is not None:
            prepare_execution()
        self._prepare_analysis_turn(user_input)
        required_question = self._maybe_auto_suspend_for_required_question()
        if required_question is not None:
            yield {
                "type": "suspended",
                "suspension_id": required_question.suspension_id,
                "confirmation_id": required_question.confirmation_id or required_question.suspension_id,
                "version": required_question.version,
                "question": required_question.question,
                "options": required_question.options,
                "context": required_question.context,
                "multi_select": required_question.multi_select,
                "allow_free_text": required_question.allow_free_text,
                "confirmation_type": required_question.confirmation_type,
                "blocking_reason": required_question.blocking_reason,
                "related_task_id": required_question.related_task_id,
                "related_spec_id": required_question.related_spec_id,
            }
            return

        yield from self._run_events(user_input, streaming=True)

    def _run_events(self, user_input: str, *, streaming: bool):
        """Shared normal/resumed execution and durable publication lifecycle."""
        final_text = ""
        round_num = 0
        self._ensure_mcp_initialized()

        while True:
            round_num += 1

            if self._interrupt_event.is_set():
                yield {"type": "error", "message": "Turn interrupted by user"}
                return

            # Safety valve: force summary at high round count
            if round_num == 300:
                self.messages.append({"role": "system", "context_kind": "runtime_reminder", "content": (
                    "分析已进行超过 300 轮工具调用。请立即停止调用工具，"
                    "基于已获得的所有数据和分析结果输出总结报告。"
                )})

            from data_agent.agent.publication.answer_source import provided_outputs
            _microcompact(self.session_id, self.messages, provided=provided_outputs(self))

            blocked_confirmation = self._runtime_confirmation_checkpoint()
            if blocked_confirmation is not None:
                yield self._suspended_event(blocked_confirmation)
                return

            # A completed final answer must be persisted before any of its
            # text reaches the browser.  Buffering one LLM round also lets us
            # discard a premature final response when the quality guard needs
            # another substantive-tool round.
            buffer_text_events = True
            pending_text_events = []
            separator_event = None

            # Inject paragraph separator between streaming rounds
            if round_num > 1:
                separator_event = {"type": "text_delta", "text": "\n\n"}
                if buffer_text_events:
                    pending_text_events.append(separator_event)
                else:
                    yield separator_event

            response = None
            streamed_text = ""
            round_failure = ""
            round_failure_detail = ""
            round_failure_phase = None
            pre_dispatch_capacity = False
            for ev in self._model_round(round_num, streaming=streaming):
                if ev["type"] == "_response":
                    response = ev["response"]
                    streamed_text = ev["streamed_text"]
                elif ev["type"] == "_round_failure":
                    round_failure = str(ev.get("code") or "")
                    round_failure_detail = str(ev.get("detail") or "")
                    round_failure_phase = ev.get("phase")
                    pre_dispatch_capacity = ev.get('pre_dispatch_capacity', False)
                elif ev["type"] == "text_delta":
                    if buffer_text_events:
                        pending_text_events.append(ev)
                    else:
                        yield ev
                else:
                    yield ev

            # Check interrupt after streaming round
            if self._interrupt_event.is_set():
                yield {"type": "error", "message": "Turn interrupted by user"}
                return

            if round_failure:
                if pre_dispatch_capacity and getattr(self, '_terminal_repair', None) is not None:
                    from data_agent.agent.publication.runtime import retain_repair_draft
                    from data_agent.agent.publication.contracts import ContractError
                    try:
                        retained = retain_repair_draft(self, round_failure)
                    except ContractError as exc:
                        yield {'type': 'error', 'code': exc.code, 'message': str(exc)}
                        return
                    if retained is not None:
                        if self._interrupt_event.is_set():
                            yield {'type': 'error', 'message': '本轮已停止。', 'code': 'cancelled'}
                            return
                        error = self._persist_accepted_answer({'role': 'assistant', 'content': retained}, retained)
                        if error:
                            yield {'type': 'error', 'message': error}
                            return
                        self._close_ledger_for_published_turn()
                        for event in self._post_commit_export_events:
                            yield event
                        yield {'type': 'text_delta', 'text': retained, 'turn_id': None}
                        return
                if round_failure == "execution_authorization_storage":
                    message = f"执行授权证据保存失败（{round_failure}）"
                    if round_failure_detail:
                        message += f"：{round_failure_detail}"
                    yield {"type": "error", "message": message,
                           "code": round_failure, "phase": round_failure_phase}
                    return
                if round_failure == "round_cap_exceeded":
                    message = f"LLM 轮次已达到上限（{round_failure}）"
                else:
                    message = f"LLM 请求失败（{round_failure}）"
                    if round_failure_detail:
                        message += f"：{round_failure_detail}"
                yield {"type": "error", "message": message}
                return

            if response is None:
                yield {"type": "error", "message": "LLM 返回为空"}
                return

            budget_truncation = self._budget_truncation_message(response)
            if budget_truncation:
                yield {"type": "error", "message": budget_truncation}
                return

            from data_agent.agent.publication.turns import is_terminal_response
            terminal_response = is_terminal_response(response)
            assistant_msg: dict = {"role": "assistant", "content": response.text or ""}
            if response.reasoning_content:
                assistant_msg["reasoning_content"] = response.reasoning_content
            if response.text or not response.has_tool_calls:
                # A terminal empty candidate has its own identity; never reuse
                # the preceding tool prose or rejected candidate as its draft.
                final_text = response.text or ""

            if response.has_tool_calls and not terminal_response:
                assistant_msg["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                        },
                    }
                    for tc in response.tool_calls
                ]

            if terminal_response:
                from data_agent.agent.publication.turns import prepare_terminal_draft
                from data_agent.agent.publication.contracts import ContractError
                try:
                    final_text = prepare_terminal_draft(self, response)
                except ContractError as exc:
                    shell_errors = {'typed_terminal_required', 'typed_terminal_envelope', 'invalid_json', 'duplicate_json_key',
                                    'invalid_unicode', 'typed_terminal_schema', 'terminal_parts_repair'}
                    if (exc.code not in shell_errors or self._turn_finalization_recovery_used):
                        yield {"type": "error", "message": str(exc), "code": exc.code, "path": exc.path}
                        return
                    self._turn_finalization_recovery_used = True
                    self._turn_finalization_mode = True
                    self._prompt_cache_dirty = True
                    from data_agent.agent.publication.turns import terminal_submission_record
                    self.messages.append({"role": "system", "context_kind": "terminal_feedback",
                        "terminal_submission": terminal_submission_record(response),
                        "content": json.dumps({
                        "error_type": exc.code, "code": exc.code, "phase": "terminal",
                        "path": exc.path, "reason": str(exc), "recoverability": "correct_proposal",
                        "recovery_remaining": 0,
                        **({'repair': exc.feedback} if hasattr(exc, 'feedback') else {})}, ensure_ascii=False)})
                    self._auto_save()
                    continue
                from data_agent.agent.publication.runtime import publish
                try:
                    final_text, _ = publish(self, final_text)
                except ContractError as exc:
                    yield {"type": "error", "message": str(exc), "code": exc.code, "path": exc.path}
                    return
                if self._interrupt_event.is_set():
                    yield {"type": "error", "message": "本轮已停止。", "code": "cancelled"}
                    return
                assistant_msg["content"] = final_text
                blocked_confirmation = self._runtime_confirmation_checkpoint()
                if blocked_confirmation is not None:
                    rejected = dict(assistant_msg)
                    rejected["publication_rejected"] = True
                    rejected["publication_pending_confirmation"] = True
                    self.messages.append(rejected)
                    yield self._suspended_event(blocked_confirmation)
                    return
                persistence_error = self._persist_accepted_answer(assistant_msg, final_text)
                if persistence_error:
                    yield {"type": "error", "message": persistence_error}
                    return
                self._close_ledger_for_published_turn()
                for ev in self._post_commit_export_events:yield ev
                yield {"type": "text_delta", "text": self._accepted_answer["body"], "turn_id": None}
                return

            self.messages.append(assistant_msg)

            # Tool-round prose is execution context, not a second published answer.
            # Only the committed accepted body is emitted as text_delta.
            # Save after the admitted response transaction, before the next request.

            # Budget-based quality reminder injection
            self._maybe_inject_quality_reminder()

            # Process tool calls
            suspended = False
            for ev in self._process_tool_calls(response, round_num):
                if ev["type"] != "finalized":
                    yield ev
                if ev["type"] in {"suspended", "error", "finalized"}:
                    suspended = True
            if suspended:
                return

            self._maybe_replan_after_data_load(user_input)
            self._maybe_inject_wrap_up(round_num, user_input)

            # Check interrupt after tool calls
            if self._interrupt_event.is_set():
                yield {"type": "error", "message": "Turn interrupted by user"}
                return

            # Safety valve: hard stop at 310 rounds
            if round_num >= 310:
                logger.warning("Safety valve triggered", extra={"extra_data": {
                    "session": self.session_id, "rounds": round_num,
                }})
                yield {"type": "error", "message": "分析未完成：已达到安全轮次上限。"}
                self._auto_save()
                return


    def _resume_turn_streaming_impl(
        self,
        suspension_id: str,
        user_response: str,
        *,
        expected_version: int | None = None,
        idempotency_key: str = "",
    ):
        """Generator variant of resume_turn for SSE streaming."""
        from data_agent.agent.publication.runtime import require_writable
        require_writable(self.session_id)
        from data_agent.agent.publication.runtime import resumed_answer
        susp = self._load_confirmation_for_resume(suspension_id)
        if not susp:
            yield {"type": "error", "message": f"runtime confirmation {suspension_id} not found"}
            return
        try:
            susp = self._resolve_runtime_confirmation(
                susp,
                user_response,
                expected_version=expected_version,
                idempotency_key=idempotency_key,
            )
        except Exception as exc:
            yield {"type": "error", "message": str(exc)}
            return
        replay=resumed_answer(self,suspension_id)
        if replay is not None:
            yield {"type":"text_delta","text":replay["body"],"turn_id":None,"reply_id":replay["reply_id"]}
            return
        record = self._confirmation_runtime().get(self.session_id, suspension_id)
        if record.resolution_params.get("question_bindings"):
            user_response = record.response
        self._resolve_confirmation(susp, user_response)
        self._track_confirmed_result_for_publication(susp)
        resumed_input = self._build_resume_user_input(susp, user_response)
        confirmation_id = susp.confirmation_id or susp.suspension_id

        self._append_confirmation_response(susp, user_response, record)

        pending_mapping = self._auto_measurement_question()
        if pending_mapping is not None:
            self._auto_save()
            yield self._suspended_event(pending_mapping)
            return
        yield from self._run_events(resumed_input, streaming=True)

    def _loop(self, user_input: str = "") -> LoopResult:
        """Synchronous adapter consuming the same persisted internal events."""
        from dataclasses import fields
        with self.__context_operation("use"):
            text = ""
            for event in self._run_events(user_input, streaming=False):
                if event["type"] == "text_delta":
                    text += event["text"]
                elif event["type"] == "suspended":
                    names = {f.name for f in fields(SuspendedForConfirmation)}
                    values = {k: v for k, v in event.items() if k in names}
                    values.setdefault("snapshot", {"messages": self._serialize_messages()})
                    return SuspendedForConfirmation(**values)
                elif event["type"] == "error":
                    self._finish_execution('cancelled' if self._interrupt_event.is_set() else 'failed')
                    self.messages.append({'role':'system','content':'本轮执行失败，内部诊断已记录。',
                        'execution_internal':True,'execution_error':{'turn_id':self._publication_turn_id,
                            'messages':[event['message']]}})
                    return FinalResponse(content=event["message"])
            if self._interrupt_event.is_set():
                self._finish_execution('cancelled')
            return FinalResponse(content=text, execution_notice=getattr(self, "_post_commit_export_notice", ""))

    def _finish_execution(self, status):
        if not getattr(self, '_turn_consultation_isolated', False):
            from data_agent.session.task_manager import task_manager
            task_manager.finish_execution(self.session_id, self.context.project_name or '', status=status)














    def _maybe_archive(self, user_input: str, reply: str) -> None:
        """当有实质性分析结果时自动归档。"""
        with self.__context_operation("use"):
            return self._maybe_archive_impl(user_input, reply)

    def _maybe_archive_impl(self, user_input: str, reply: str) -> None:
        from data_agent.session.workspace import workspace
        from data_agent.session.history import archive_analysis

        datasets = workspace.list_datasets()
        if not datasets or not reply:
            return

        tools_used = []
        for msg in self.messages[-20:]:
            if msg.get("role") == "assistant" and msg.get("tool_calls"):
                for tc in msg["tool_calls"]:
                    name = tc.get("function", {}).get("name", "")
                    if name and name not in ("load_data", "list_data", "preview_data"):
                        tools_used.append(name)

        if not tools_used:
            return

        data_file = self._last_data_file or list(datasets.keys())[0]
        summary = reply[:500] if reply else ""

        archive_analysis(
            session_id=self.session_id,
            data_file=data_file,
            summary=summary,
            insights=[],
            tools_used=tools_used,
        )

    def _serialize_messages(self) -> list:
        """Serialize messages for suspension storage.

        P08-04: assistant.tool_calls 与 tool.tool_call_id 的配对字段必须
        保留——只写 role/content 会在恢复后制造孤立的 tool 消息，触发
        Provider 400。原用户文本与工具参数原样保留，不能改变规范需求来源。
        """
        serialized = []
        for msg in self.messages:
            m = {"role": msg["role"]}
            content = msg.get("content")
            if isinstance(content, str):
                m["content"] = content
            elif isinstance(content, list):
                parts = []
                for part in content:
                    if isinstance(part, dict):
                        parts.append(str(part)[:500])
                    else:
                        parts.append(str(part)[:500])
                m["content"] = parts
            else:
                m["content"] = str(content)[:5000]
            tool_calls = msg.get("tool_calls")
            if isinstance(tool_calls, list) and tool_calls:
                preserved_calls = []
                for call in tool_calls:
                    if not isinstance(call, dict):
                        continue
                    function = call.get("function") if isinstance(call.get("function"), dict) else {}
                    preserved_calls.append({
                        "id": str(call.get("id") or ""),
                        "type": str(call.get("type") or "function"),
                        "function": {
                            "name": str(function.get("name") or ""),
                            "arguments": str(function.get("arguments") or ""),
                        },
                    })
                if preserved_calls:
                    m["tool_calls"] = preserved_calls
            tool_call_id = msg.get("tool_call_id")
            if isinstance(tool_call_id, str) and tool_call_id:
                m["tool_call_id"] = tool_call_id
            for key in ("request_id","canonical_transcript","answer_id","answer_ref","answer_sha256","inherited_from","inherited_answer_ref","context_kind"):
                if key in msg: m[key]=copy.deepcopy(msg[key])
            serialized.append(m)
        return serialized

    def _provider_messages(self) -> list[dict] | None:
        """P08-04: 构造投递前副本——剔除孤立 tool 消息并校验成对完整性。

        原始历史不被修改（审计保留）。剔除记录警告；校验仍有违规时返回
        None，调用方走可恢复的本地诊断而不是把非法序列发给 Provider。
        """
        from data_agent.agent.compact import (
            drop_orphan_tool_messages,
            validate_tool_message_sequence,
        )

        provider_copy, dropped = drop_orphan_tool_messages(self.messages)
        if dropped:
            logger.warning(
                "Dropped orphan tool messages from provider copy",
                extra={"extra_data": {"dropped": dropped[:10], "session_id": self.session_id}},
            )
        violations = validate_tool_message_sequence(provider_copy)
        if violations:
            logger.warning(
                "Tool message sequence invalid before provider delivery",
                extra={"extra_data": {"violations": violations[:10], "session_id": self.session_id}},
            )
            return None
        from data_agent.agent.publication.runtime import CONSULTATION_INTENTS, current_request_uses_data
        if (getattr(self.context.turn_intent,"intent_type",None) in CONSULTATION_INTENTS
                and not current_request_uses_data(self)):
            # Preserve canonical history; project only the current consultation
            # round for transport. Previous analysis and summaries are not facts.
            current = next((i for i in range(len(provider_copy)-1,-1,-1)
                            if provider_copy[i].get("role")=="user" and provider_copy[i].get("request_id")),0)
            from data_agent.session.history import read_canonical_transcript
            def knowledge(messages,depth=0):
                if depth>16:return []
                result=[]
                for m in messages:
                    if m.get("canonical_transcript"):
                        try:
                            _,archived=read_canonical_transcript(self.session_id,m["canonical_transcript"])
                            result.extend(knowledge(archived,depth+1))
                        except (ValueError,OSError,KeyError,TypeError):continue
                    elif m.get("context_kind")=="knowledge" and m.get("role") in {"user","assistant"} and not m.get("tool_calls"):
                        result.append(m)
                return result
            prior=knowledge(provider_copy[:current]);size=0;bounded=[]
            for m in reversed(prior):
                size+=len(m.get("content") or "")
                if size>20000:break
                bounded.append(m)
            provider_copy=list(reversed(bounded))+provider_copy[current:]
            if len(bounded)<len(prior):provider_copy.insert(0,{"role":"system","content":"较早咨询历史超出本轮上下文预算，仍保留在原历史中；当前未携带内容不能猜测为事实或已完成。"})

        boundary = getattr(self, '_publication_completed_history_request', None)
        if boundary:
            current = next((i for i in range(len(provider_copy)-1, -1, -1)
                            if provider_copy[i].get('role') == 'user'
                            and provider_copy[i].get('request_id') == boundary), None)
            if current is not None:
                # Canonical messages remain intact. Exact accepted identities,
                # unresolved duties and read handles are in the current frame.
                provider_copy = provider_copy[current:]
        return [{k:v for k,v in message.items() if k in {"role","content","tool_calls","tool_call_id","name","reasoning_content"}} for message in provider_copy]


def _create_streaming_context_methods(loop_context_operation, stream_impl, resume_impl):
    """Bind a loop context for exactly the lifetime of each streaming generator."""

    def stream_turn(self, user_input: str, turn_context: str = "", *, prepare_execution=None):
        with loop_context_operation(self, "use"):
            yield from stream_impl(self, user_input, turn_context, prepare_execution=prepare_execution)

    def resume_turn_streaming(
        self,
        suspension_id: str,
        user_response: str,
        *,
        expected_version: int | None = None,
        idempotency_key: str = "",
    ):
        with loop_context_operation(self, "use"):
            yield from resume_impl(
                self,
                suspension_id,
                user_response,
                expected_version=expected_version,
                idempotency_key=idempotency_key,
            )

    return stream_turn, resume_turn_streaming


AgentLoop.stream_turn, AgentLoop.resume_turn_streaming = _create_streaming_context_methods(
    _loop_context_operation,
    AgentLoop._stream_turn_impl,
    AgentLoop._resume_turn_streaming_impl,
)
del _create_scope_guard_descriptor
del _protected_scope_guard, _scope_guard_dispatch
del _create_loop_context_dispatch_descriptor, _create_streaming_context_methods

# Captured entries keep metadata aliases from becoming dispatch authority.
del _authorization_needed, _authorize_once, _authorized_tool_names
del _require_execution_permission, _execution_permission_hint
del _frame_guard_identity
