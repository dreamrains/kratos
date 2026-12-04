from __future__ import annotations

from data_agent.session.history import committed_answer_refs

from data_agent.agent import operation_effects

from data_agent.agent.confirmation import runtime as confirmation_runtime
import data_agent.agent.confirmation.models as _owned_models
from typing import Any, Optional

import copy
import hashlib
import json
import re
import threading
import uuid
import weakref
from dataclasses import dataclass
from contextlib import contextmanager


from data_agent.config import get_config
from data_agent.llm.client import LLMClient
from data_agent.agent.request_context import current_request_message

from data_agent.tools.registry import registry
from data_agent.utils.logging import get_logger
from data_agent.agent.compact import CompactState, persist_large_output, micro_compact

from data_agent.tools.result_reference import structured_result_identity
from data_agent.tools._utils import persist_detail

TOOL_SUMMARY_THRESHOLD = 3000  # chars: auto-persist tool output exceeding this




from data_agent.agent.context import AgentContext, _claim_authoritative_scope_controller, get_current_context, set_current_context, use_agent_context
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

_SOURCE_GRANT_HINT = (
    '本会话已上传的票据和已加载的数据集由宿主直接授予，可用于本请求的实际计算，无需另行申请许可。'
    '目录中未加载的历史票据同样可用，按其 upload 来源加载；跨会话或任意工作区路径的读取会被拒绝。'
    '目录和方案本身不授予其他访问，工具每次执行仍核真实来源版本、参数、方法前提、确认与预算。'
)


# === LoopResult: Agent loop return types ===

@dataclass
class FinalResponse:
    """Agent completed its answer."""
    content: str
    execution_notice: str = ""
    reply_id: str | None = None
    answer_id: str | None = None


LoopResult = FinalResponse | _owned_models.SuspendedForConfirmation


class SuspensionManager:
    """Persist and restore agent loop suspensions for Web API support."""

    def __init__(self, sessions_dir):
        self._dir = sessions_dir
        self._dir.mkdir(parents=True, exist_ok=True)

    def save(self, suspension: _owned_models.SuspendedForConfirmation) -> str:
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
            "related_spec_id": suspension.related_spec_id,
        }, default=str, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def load(self, suspension_id: str) -> _owned_models.SuspendedForConfirmation | None:
        path = self._dir / f"suspension_{suspension_id}.json"
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return _owned_models.SuspendedForConfirmation(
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
            related_spec_id=data.get("related_spec_id", ""),
        )

    def remove(self, suspension_id: str):
        path = self._dir / f"suspension_{suspension_id}.json"
        path.unlink(missing_ok=True)


# Module-level interaction mode: "cli" (blocking) or "web" (suspension)
_interaction_mode: str = "cli"


def set_interaction_mode(mode: str):
    """Set interaction mode: 'cli' or 'web'."""
    global _interaction_mode
    _interaction_mode = mode


def get_interaction_mode() -> str:
    return _interaction_mode


def _microcompact(session_id: str, messages: list[dict], *, provided=()) -> None:
    """Module-level wrapper for micro_compact."""
    micro_compact(session_id, messages, provided=provided)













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
        if operation == "bind_dispatch":
            if binding is None:
                raise RuntimeError("Agent loop context is not initialized")
            return binding[4](*args)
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
                    if scope.phase != "idle":
                        raise PermissionError(
                            "workspace_context_mutation: cannot replace the active "
                            f"agent context while scope phase is {scope.phase}"
                        )
            refresh, guard, record_worker_refresh_error, bind_dispatch_scope = scope_controller_claimant(replacement)
            bindings[loop] = (
                replacement,
                refresh,
                guard,
                record_worker_refresh_error,
                bind_dispatch_scope,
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
        source_read = tool_name == 'read_file' and arguments.get('view') == 'accepted_answer'
        if source_read:
            # D permits exact presentation-source access, not data execution.
            # Offered-contract checks precede this original scope guard.
            from data_agent.agent.publication.turns import qualify_read
            try:
                qualify_read(loop, loop._active_request_frame, arguments,fresh=True)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                return json_dumps({'error': str(exc), 'error_type': getattr(exc, 'code', 'answer_source_identity')}, ensure_ascii=False)
        try:
            # Direct-input preparation is owned by admission before its final
            # checkpoint. This original guard still verifies actual permission.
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
            from data_agent.agent.operation_contracts import operation_requested, operation_spec
            if operation_requested(tool_name,arguments):
                spec=operation_spec(tool_name,arguments)
                admission=getattr(loop,'_native_admission_state',None)
                offered=admission[2] if admission and len(admission)==3 and admission[0] is loop._active_request_frame else {}
                declared=[d for d in offered.get('execution_deliveries',[])
                    if offered.get('method')==tool_name and tool_registry.get(tool_name).effective_arguments(offered.get('method_parameters',{}))==tool_registry.get(tool_name).effective_arguments(arguments)
                    and d['kind']=='operation' and d['scope'].get('operation')==spec]
                if not declared:
                    return json_dumps({'error':'操作缺少本次派发的真实对象、参数和效果声明。','error_type':'operation_dispatch_binding'},ensure_ascii=False)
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


def catalogue_text(registry) -> str:
    """One line per capability: name, origin, description and truncation only.

    The same facts the JSON form carried, without repeating four keys eighty
    times on every request. A description cannot break the line format, so its
    newlines become single spaces. Discovery, names and first availability are
    unchanged.
    """
    rows = []
    for row in registry.catalogue():
        description = ' '.join(str(row['description']).split())
        rows.append(f"- {row['name']} [{row['origin']}]: {description}"
                    + ('…' if row['description_truncated'] else ''))
    return chr(10).join(rows)


class AgentLoop:
    """Agent 主循环，管理对话、工具调度和上下文。"""

    __context_operation = _create_loop_context_dispatch_descriptor(_loop_context_operation)
    _current_execution_scope_guard = _scope_guard_dispatch

    @property
    def context(self) -> AgentContext:
        return self.__context_operation("get")

    @context.setter
    def context(self, context: AgentContext) -> None:
        self.__context_operation("replace", context)

    @property
    def _publication_runtime(self):
        return self.context.publication_read

    @_publication_runtime.setter
    def _publication_runtime(self, read):
        self.context.publication_read = read

    def __init__(
        self,
        client: Optional[LLMClient] = None,
        session_id: Optional[str] = None,
        project_name: Optional[str] = None,
        auxiliary_llm_client=None,
    ):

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
        from data_agent.session.history import read_session_metadata

        stored = read_session_metadata(self.session_id)
        active_project = project_name if project_name is not None else stored.get("project_name")
        self.context = AgentContext(
            session_id=self.session_id,
            project_name=active_project,
            workspace=Workspace(),
        )
        from data_agent.agent.analysis_state import load_analysis_state
        self.context.analysis_state = load_analysis_state(self.session_id, active_project)
        self._forked_from = str(stored.get("forked_from") or "")
        self.messages: list[dict] = []
        self.token_threshold = cfg.token_threshold
        self._last_data_file = ""
        self._prompt_cache: str = ""
        self._prompt_cache_dirty: bool = True
        self._prompt_cache_key: tuple[str, str] | None = None
        self._interrupt_event = threading.Event()
        self._tool_lock = threading.RLock()
        self._compact_state = CompactState()
        # Host ingestion can capture an input before the first request starts.
        # Absence of a turn must carry no request or action authority.
        self._active_request_frame = None
        self._native_admission_state = None
        self._accepted_answer = None

        # 对象绑定
        if active_project:
            with self.__context_operation("use"):
                workspace.set_project(active_project)

        # CLI pauser: set by repl.py to pause Live rendering during user input
        self.cli_pauser = None

    def invalidate_prompt_cache(self) -> None:
        """标记提示词缓存失效（数据集、技能等上下文变化时调用）。"""
        self._prompt_cache_dirty = True

    def prepare_for_bound_upload(self) -> dict:
        """Retain optional research context when the actual input basis changes."""
        from copy import deepcopy
        state=self.context.analysis_state
        before={'analysis_spec':deepcopy(state.analysis_spec),'history_length':len(state.regression_history)}
        if state.analysis_spec:
            state.regression_history.append({'type':'data_basis_transition','reason':'bound_upload',
                'analysis_spec':deepcopy(state.analysis_spec)})
            state.analysis_spec=None
            state.save()
        self.invalidate_prompt_cache()
        return {'analysis_projection':before}

    def rollback_bound_upload(self, retirement: dict) -> dict:
        """Restore only this invocation's optional research projection."""
        from data_agent.agent.publication.contracts import ContractError
        state=self.context.analysis_state
        prior=retirement['analysis_projection'];length=prior['history_length']
        unchanged=state.analysis_spec==prior['analysis_spec'] and len(state.regression_history)==length
        expected={'type':'data_basis_transition','reason':'bound_upload','analysis_spec':prior['analysis_spec']}
        prepared=(state.analysis_spec is None and len(state.regression_history)==length+1
                  and state.regression_history[-1]==expected)
        if not (unchanged or prepared):
            raise ContractError('input_rollback_conflict','Input rollback cannot replace a successor projection.')
        state.analysis_spec=prior['analysis_spec']
        del state.regression_history[length:]
        state.save();self.invalidate_prompt_cache()
        return {'restored':True}

    def restore_project_context(self) -> None:
        """恢复会话的对象绑定和知识上下文。

        从 meta.json 恢复 project_name 及同一会话来源空间。
        用于 /resume 恢复会话时重建完整上下文。
        """
        from data_agent.session.history import load_session
        from data_agent.session.workspace import workspace
        # 始终设置会话 ID
        data = load_session(self.session_id)
        if data is None:
            return

        has_project_name = "project_name" in data
        obj_name = data.get("project_name")
        if has_project_name:
            with self.__context_operation("use"):
                if obj_name in (None, ""):
                    workspace.clear_project()
                else:
                    workspace.set_project(obj_name)
            self.context.project_name = obj_name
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
        """Restore exact owned snapshots without executing another input.

        Old metadata remains history. Without a version/SHA it cannot trigger
        parsing, cleaning, SQL, backup promotion or a new source identity.
        """
        from data_agent.session.history import _session_location
        from data_agent.session.workspace import workspace

        sdir = _session_location(self.session_id)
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
        for name, info in meta.items():
            if not info.get("data_identity"):
                logger.warning("Historical input identity unavailable; a new authorized load is required",
                    extra={"extra_data":{"dataset":name,"session_id":self.session_id}})
                continue
            # Materialize only this session's exact persisted snapshot. The
            # storage owner verifies bytes/identity and grants no tool scope.
            if workspace._restore_persisted_snapshot(name):
                restored += 1
            else:
                logger.warning("Stored dataset snapshot invalid or already loaded; restore refused",
                    extra={"extra_data":{"dataset":name}})

        # Original snapshots/identities were checked before this same-owner metadata restore.
        workspace._restore_persisted_namespace_metadata()
        if restored:
            logger.info("Workspace restored", extra={"extra_data": {
                "session_id": self.session_id, "datasets_restored": restored
            }})
            self._prompt_cache_dirty = True


    def request_interrupt(self) -> None:
        """请求中断当前正在执行的 turn。"""
        self._interrupt_event.set()
        for client in (self.client, self.auxiliary_llm_client,
                       getattr(self, '_publication_review_client', None)):
            if isinstance(client, LLMClient):
                client.cancel()

    def clear_interrupt(self) -> None:
        """清除中断信号（新 turn 开始时调用）。"""
        self._interrupt_event.clear()
        for client in (self.client, self.auxiliary_llm_client):
            if isinstance(client, LLMClient):
                client.reset_cancellation()



    def _build_system_prompt(self) -> str:
        from data_agent.agent.prompts import (
            build_system_prompt,
            resolve_proficiency,
        )
        from data_agent.session.workspace import workspace

        tool_list = ", ".join(d['name'] for d in self._tools_for_current_round())
        sid = self.session_id

        source_message = current_request_message(sid, self.messages)
        user_input = source_message.get('content', '')

        # Explicit settings remain effective. Current wording and valid history
        # reach the model without a terminology-based proficiency verdict.
        proficiency = resolve_proficiency(self.context.user_proficiency)
        # Audience reads the actual registered presentation preference.
        from data_agent.agent.publication.presentation_scope import current_presentation_style
        request_id=source_message.get("request_id")
        style=current_presentation_style(self.context.analysis_state.answer_requirements, request_id)
        audience=style if style in {"business","analyst","manager"} else "general"
        self.context.audience = audience

        # 当前会话来源：已加载数据集与全部上传票据由宿主直接授予。
        datasets = workspace.list_datasets()
        tickets = self._session_tickets()
        from data_agent.agent.request_context import current_request_root
        root = current_request_root(self.context.analysis_state, self.messages)
        context_parts = []
        if self._forked_from:
            context_parts.append("这是仅继承聊天记录的会话分支。父会话内容只作历史语境；本分支未继承其数据、证据、确认或接受答案权威。结果需要本分支重新加载和计算。")
        if datasets:
            context_parts.append("Datasets of this session (directly usable):")
            for name, info in datasets.items():
                context_parts.append(
                    f"- {name}: {info['rows']} rows x {info['columns']} cols, "
                    f"columns: {', '.join(str(c) for c in info['column_names'][:10])}"
                )
        if tickets:
            context_parts.append(
                "Upload tickets of this session (directly usable; loading verifies the original bytes):")
            context_parts.extend(self._ticket_lines(tickets))
        session_ctx = "\n".join(context_parts)
        try:
            from data_agent.agent.analysis_state import analysis_state_summary
            scope = self.context.workspace_scope or self.__context_operation("refresh")
            if scope.phase == "error":
                state = self.context.analysis_state
                analysis_ctx = "\n".join([
                    f"- session_id: {getattr(state, 'session_id', self.session_id)}",
                    f"- evidence_records: {len(getattr(state, 'evidence_records', []) or [])}",
                    f"- verification_reports: {len(getattr(state, 'verification_reports', []) or [])}",
                    f"- pending_confirmations: {len(getattr(state, 'pending_confirmations', []) or [])}",
                ])
            else:
                analysis_ctx = analysis_state_summary(self.context.analysis_state)
            if analysis_ctx:
                session_ctx = (session_ctx + "\n\n" if session_ctx else "") + "<analysis_state>\n" + analysis_ctx + "\n</analysis_state>"
        except Exception:
            pass

        from data_agent.agent.publication.snapshots import current_request_uses_data
        scope = self.context.workspace_scope or self.__context_operation("refresh")
        no_data_recovery = ""
        uploads=getattr(self,'_current_uploads',{})
        current_uploads=bool(root and uploads.get('request_id')==root.get('source_message_ref') and uploads.get('uploads'))
        if (not datasets and scope.phase != "error" and current_request_uses_data(self)
                and not current_uploads and not tickets
                and not workspace._publication_source_identities()):
            no_data_recovery = ("<no_data_recovery>\n"
                "当前没有可分析的数据。说明缺少数据并给一个具体上传或选择数据集入口。"
                "避免推测业务答案或列举未来分析路线。\n</no_data_recovery>\n\n")

        return build_system_prompt(
            tool_list=tool_list,
            request_context=no_data_recovery,
            session_context=session_ctx,
            user_input=user_input,
            proficiency=proficiency,
            user_requirements=self.context.user_quality_requirements,
            audience=audience,
        )

    def _session_tickets(self) -> list[dict]:
        """Every claimed upload ticket of this session, loaded or not."""
        from data_agent.session.uploads import session_upload_tickets
        return session_upload_tickets(self.session_id)

    def _ticket_lines(self, tickets) -> list[str]:
        """One catalogue line per ticket; unloaded tickets stay navigable."""
        from data_agent.agent.publication.contracts import digest
        own = (get_config().sessions_resolved / self.session_id / "uploads").resolve()
        loaded: dict[str, list[str]] = {}
        for name, identity in self.context.workspace._publication_source_identities().items():
            for origin in identity.get("source_origins", ()):
                if origin.get("kind") == "uploaded_file" and origin.get("session_id") == self.session_id:
                    loaded.setdefault(str(origin.get("source_id")), []).append(name)
        lines = []
        for ticket in tickets:
            names = loaded.get(digest(str((own / ticket["upload_id"] / ticket["filename"]).resolve())), [])
            state = "loaded_as=" + ",".join(sorted(names)) if names else "not loaded"
            lines.append(f"- {ticket['filename']} (upload_id={ticket['upload_id']}, "
                         f"source=upload:{ticket['upload_id']}, sha256={ticket['sha256']}, {state})")
        return lines

    def _get_system_prompt(self) -> str:
        """获取系统提示词（带缓存）。"""
        with self.__context_operation("use"):
            scope = self.__context_operation("refresh")
            bundle_fingerprint = ""
            state = getattr(self.context, "analysis_state", None)
            from data_agent.agent.data_understanding import validate_data_understanding_bundle

            for bundle in reversed(getattr(state, "data_understanding_bundles", []) or []):
                validation = validate_data_understanding_bundle(bundle)
                if validation.ok:
                    bundle_fingerprint = str(validation.thaw_bundle().get("data_fingerprint") or "")
                    break
            from data_agent.agent.request_context import current_request_root
            root = current_request_root(state, self.messages) if state is not None else None
            cache_key = (scope.fingerprint, bundle_fingerprint)
            if self._prompt_cache_dirty or not self._prompt_cache or cache_key != self._prompt_cache_key:
                self._prompt_cache = self._build_system_prompt()
                self._prompt_cache_dirty = False
                self._prompt_cache_key = cache_key
            from data_agent.agent.publication.runtime import publication_prompt
            prompt = self._prompt_cache
            hint = self._execution_prompt_hint()
            if hint:
                prompt += f"\n\n<execution_control>\n{hint}\n</execution_control>"
            prompt += "\n\n<source_grant>\n" + _SOURCE_GRANT_HINT + "\n</source_grant>"
            prompt += '\n\n<tool_catalogue>\n' + catalogue_text(registry) + (
                '\n仅为当前权限域的能力目录，不授执行权。搜索零命中时按目录中的精确名称调用tool_search取详情；'
                '实际SDK合同以当前阶段工具面为准，继续执行仍走原许可/来源/方法/预算。\n</tool_catalogue>')
            return prompt + "\n\n" + publication_prompt(self, base_prompt=prompt)

    def _begin_turn_input(self, question, *, turn_context="", include_interrupt_context=True):
        if include_interrupt_context and self._was_last_turn_interrupted():
            self.messages.append({"role": "system", "context_kind": "interrupt",
                                  "content": self._build_interrupt_context()})
        execution = getattr(self, "_execution_attempt", None)
        request_id = execution.request_id if execution else "msg_" + uuid.uuid4().hex
        self.messages.append({"role": "user", "content": question, "request_id": request_id})
        if turn_context:
            self.messages.append({"role": "system", "content": turn_context})
        self._prompt_cache_dirty = True

    def _prepare_analysis_turn(self, user_input: str):
        """Prepare only host state; semantics arrive in the first main response."""
        current = next((m.get('request_id') for m in reversed(self.messages)
                        if m.get('role')=='user' and m.get('request_id')),None)
        if getattr(self, '_turn_budget_request', None) != (self.session_id, current):
            self.context.turn_state = TurnExecutionState(ToolExecutionBudget(profile='analysis'))
            self._turn_budget_request = (self.session_id, current)
        self._auto_save()
        from data_agent.agent.request_context import ensure_request_root
        ensure_request_root(self)
        return set()


    def _session_has_sources(self) -> bool:
        """Whether this session offered a dataset or ticket when this round began.

        A call in the current round may commit a new dataset. The offered tool
        contract for that round is already fixed, so availability is sampled at
        the round boundary instead of shifting mid-response.
        """
        sampled = getattr(self, '_round_sources_available', None)
        if sampled is not None:
            return sampled
        return bool(self.context.workspace._publication_source_identities() or self._session_tickets())


    def _grant_session_sources(self, *, write_targets=()) -> None:
        """Bind the host grant for real dataset reads and writes.

        The grant is this session's datasets, this request's ticket names and
        the outputs of the call being admitted. Cross-session, arbitrary
        workspace paths and datasets outside this session stay unreadable.
        """
        from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
        from data_agent.agent.request_context import current_request_root
        names = set(self.context.workspace._publication_source_identities())
        names.update(write_targets)
        root = current_request_root(self.context.analysis_state, self.messages)
        if root:
            names.update(root.get('request_upload_sources') or {})
        current = self.context.workspace_scope
        if (current is not None and current.phase == 'execution'
                and current.session_id == self.session_id and current.allowed_datasets == frozenset(names)):
            return
        self.__context_operation('bind_dispatch', WorkspaceScopeSnapshot(
            phase='execution', session_id=self.session_id,
            project_name=self.context.project_name or '', allowed_datasets=frozenset(names)))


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

    def _fill_remaining_tool_responses(self, tool_calls: list, start_index: int, reason: str) -> None:
        """Add error tool responses for unprocessed tool_call_ids to keep message history valid."""
        for tc in tool_calls[start_index:]:
            self.messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "name": tc.name,
                "content": json.dumps({"error": reason, "error_type": "early_termination"}, ensure_ascii=False),
            })

    def _compact_tool_output(self, tool_result, tc, *, receipt=None) -> str:
        """Compact tool output for LLM context. Persist data/details to disk, return concise summary."""
        from data_agent.tools.registry import ToolResult

        summary = tool_result.to_cli()

        detail_ref = ""
        if receipt is not None:
            # Normal dispatch has already preserved the complete original in
            # this receipt; context formatting must not write it a second time.
            reference = receipt.get('detail_ref') or {}
            if reference.get('path') and reference.get('sha256'):
                detail_ref = f" [detail: {reference['path']}]"
        elif tool_result.data is not None:
            try:
                detail_key, _ = structured_result_identity(tc.id, tool_result.data)
                detail_path = persist_detail(self.session_id, detail_key, tool_result.data)
                detail_ref = f" [detail: tool_outputs/{detail_path.name}]"
            except Exception:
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
            from data_agent.agent.compact import _persist_tool_output, _content_addressed_path
            if receipt is None:
                # Pure compaction callers preserve originals too, but a file
                # created here alone is not a model execution permission.
                summary_path = _persist_tool_output(self.session_id, tc.id, summary)
            else:
                reference = receipt.get('summary_ref') or {}
                summary_path = _content_addressed_path(
                    get_config().sessions_resolved / self.session_id / 'tool_outputs', tc.id, summary)
                if (reference.get('path') != 'tool_outputs/' + summary_path.name
                        or reference.get('sha256') != 'sha256:' + hashlib.sha256(summary.encode('utf-8')).hexdigest()):
                    return summary  # Never replace an unarchived original with an unreadable link.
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

    def _repair_broken_tool_sequence(self, messages: list[dict]) -> None:
        """Pair missing results in the model projection after an interrupted turn."""
        i = 0
        while i < len(messages):
            msg = messages[i]
            if msg.get("role") != "assistant" or "tool_calls" not in msg:
                i += 1
                continue
            # Collect expected tool_call_ids
            expected_ids = {tc["id"] for tc in msg["tool_calls"]}
            # Scan subsequent messages for tool responses
            j = i + 1
            while j < len(messages):
                following = messages[j]
                if following.get('role') in {'user', 'assistant'}:
                    break
                if following.get('role') == 'tool':
                    expected_ids.discard(following.get("tool_call_id"))
                j += 1
            # Fill in any missing responses
            for missing_id in expected_ids:
                messages.insert(j, {
                    "role": "tool",
                    "tool_call_id": missing_id,
                    "content": json.dumps({"error": "Previous turn ended early", "error_type": "repaired"}, ensure_ascii=False),
                })
                j += 1
            i = j

    def _build_interrupt_context(self) -> str:
        return ('<system_context>上轮已中断。按本轮原问核当前来源、已保存回执和未交付义务，'
                '继续当前获准的工作。</system_context>')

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
        self._native_admission_state = None
        self._turn_tools_used = []
        self._turn_successful_substantive_tools = set()
        self._turn_successful_publication_tools = set()
        self._turn_loaded_data = False
        self._turn_verification_injected = False
        self._round_sources_available = None
        self._round_tools_cache = None
        self._turn_action_preview_binding_digest = ""
        self._turn_action_preview_receipt_ids = ()
        self._turn_budget_exhaustion = None
        self._turn_semantic_review_calls = 0
        self._turn_origin_revision_issued = False
        self._turn_presentation_source_packet_id = ""
        self._resumed_result_requirement_ids = []
        self._resumed_analysis_goal_id = ""
        self._resumed_business_confirmation_id = ""
        self._publication_turn_id="turn_"+uuid.uuid4().hex
        self._publication_runtime = None
        self._publication_service=None
        self._publication_audit_used=False
        self._publication_review_metrics=None
        self._terminal_rewrite_staged = False
        self._terminal_origin_state = None
        self._terminal_origin_context = None
        self._accepted_answer=None
        self._reviewed_delivery = None
        self.context.turn_receipt_ids = []
        self.context.turn_requirement_ids = []
        from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
        self.__context_operation('bind_dispatch', WorkspaceScopeSnapshot(
            session_id=self.session_id, project_name=self.context.project_name or ''))

    _continuation_tracking_fields=('_turn_tools_used','_turn_successful_substantive_tools',
        '_turn_successful_publication_tools','_turn_loaded_data',
        '_turn_budget_exhaustion',
        '_turn_semantic_review_calls','_publication_audit_used')

    def _continuation_tracking(self):
        return {name:sorted(value) if isinstance(value,set) else copy.deepcopy(value)
            for name in self._continuation_tracking_fields if (value:=getattr(self,name,None)) is not None}

    def _has_publishable_turn_evidence(self) -> bool:
        """Whether this turn produced a receipt suitable for factual publication."""
        return bool(getattr(self, "_turn_successful_publication_tools", set()))


    def _close_tools_on_budget_exhaustion(self, exc):
        # Finalization can retain an already qualified result after the stop.
        if not exc.closes_tools and exc.code != 'execution_guard':
            return False
        if getattr(self, "_turn_budget_exhaustion", None) is None:
            self._turn_budget_exhaustion = {"code": exc.code, "reason": str(exc)}
            self.messages.append({"role": "system", "content": (
                ("工具执行预算已耗尽，后续工具全部关闭。" if exc.closes_tools else
                 "本次工具提议被执行守卫拒绝，后续工具关闭，拒绝与缺口必须保留。")
                + "停止新增模型调用和工具派发，由宿主处理本轮已有的可核结果。"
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

    def compact_model_context(self, original, *, focus=None, auxiliary=False, token_threshold=None):
        from data_agent.agent.compact import model_context_messages
        from data_agent.session.history import load_model_context, save_model_context
        from data_agent.session.public_messages import model_history_inputs

        prior = load_model_context(self.session_id)
        model_inputs = model_history_inputs(original.messages, self.session_id)
        active_view = model_context_messages(model_inputs, prior)
        state = CompactState(covered_count=prior['stop'] if active_view is not model_inputs else 0)
        candidate = self.compact_context(model_inputs, state, focus=focus, auxiliary=auxiliary,
            token_threshold=self.token_threshold if token_threshold is None else token_threshold)
        if candidate is model_inputs or state.covered_count <= 0 or self._interrupt_event.is_set():
            return active_view, active_view
        save_model_context(self.session_id, state, original)
        self._compact_state = state
        self.invalidate_prompt_cache()
        return active_view, candidate

    def _tools_for_current_round(self):
        """The offered contract for the current round, fixed when the round began."""
        cached = getattr(self, '_round_tools_cache', None)
        if cached is not None:
            return cached
        return self._project_tools_for_round()

    def _project_tools_for_round(self):
        # Native business operations are part of the initial public contract.
        # Discovery extends analytical methods; it does not gate the ability
        # to register evidence or change the current business analysis.
        names = {'tool_search', 'ask_user_question', 'describe_dataset', 'preview_data',
                 'start_analysis', 'continue_analysis', 'withdraw_current_analysis',
                 'replace_current_analysis_source', 'propose_hypotheses', 'record_evidence_record'}
        # Loading follows actual source availability: any dataset of this
        # session, or a ticket uploaded in this or an earlier turn.
        if self._session_has_sources():
            names.update(('load_data', 'reload_data', 'curve_fitting', 'compare_periods', 'transform_data'))
        turn_state = self.context.turn_state
        if turn_state is not None:
            names.update(turn_state.discovered_tools)
        # Evidence handles are already in the current publication view. Offer
        # their existing paged reader without requiring another discovery
        # call. This is only a tool contract: current-request permission,
        # source/path guards and the original budget still gate every read.
        state = self.context.analysis_state
        if committed_answer_refs(self.session_id) or any(r.get('detail_ref') for r in state.tool_receipts):
            names.add('read_file')
        return self._project_tool_definitions(names)

    def _project_tool_definitions(self, names, *, detail_names=()):
        """One Registry/phase view shared by detail discovery and actual SDK."""
        from data_agent.agent.request_context import current_request_root
        root = current_request_root(self.context.analysis_state, self.messages)
        # A fresh request with no registered business carries no continuation
        # contract: it expands on demand from the same Registry source when
        # its context actually exists.
        if root is not None:
            has_business = any(r.get('business_requirement_id')
                               for r in self.context.analysis_state.answer_requirements
                               if r.get('lifecycle_status') == 'active')
            if not has_business:
                names = names - {'continue_analysis', 'withdraw_current_analysis'}
        tools = [registry.get(name).to_llm_schema() for name in registry.tool_names if name in names]
        from data_agent.agent.local_analysis_permission import project_analysis_tools
        turn = self.context.turn_state
        expanded = set(detail_names).union(turn.detailed_tools if turn is not None else ())
        if self._session_has_sources():
            project_analysis_tools(self, tools, self.context.workspace._publication_source_identities())
        from data_agent.agent.execution_scope import tools_for_scope
        # A canonical request can propose a new business action. Admission still
        # enforces the actual tool, object and scope at dispatch.
        scope = self.context.workspace_scope if root is None else None
        return tools_for_scope(tools, scope, registry)

    def _tool_source_version(self, tool_name: str, args: dict) -> str:
        """Duplicate identity includes source versions and predeclared products.

        A structure exploration cannot substitute for a later formal receipt.
        Merely changing a plan name or prose still grants no new duplicate budget.
        """
        if not isinstance(args,dict): return ""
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
                  else []}
        frame=getattr(self,'_active_request_frame',None)
        request_id = frame.request_id if frame else current_request_message(
            self.session_id, self.messages).get('request_id')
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
        from data_agent.agent import request_requirements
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
        request_requirements.record_input_attempt(self.context, tool_name, tool_args, structured_data, failed=failed, execution_binding=execution_binding)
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
                binding.update(requirement_ids=[], required_delivery_ids=[])
            input_identities = binding.get("input_data_identities", {})
            args = dict(tool_args or {})
            dataset_refs, identities = operation_effects.receipt_data_provenance(
                self.context, tool_name, binding.get('method_parameters',args), structured_data, input_identities)
            detail_ref: dict[str, str] = {}
            structured_result_sha256 = ""
            if structured_data is not None:
                try:
                    from data_agent.tools._utils import persist_detail

                    # Provider call IDs are unbounded and may be reused across
                    # rounds. A fixed-length call hash plus the payload digest
                    # keeps the path stable, bounded, and immutable. The same
                    # helper is used for the reference shown to the model.
                    detail_key, structured_result_sha256 = structured_result_identity(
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
            summary_ref = {}
            if len(tool_msg_content or '') > TOOL_SUMMARY_THRESHOLD:
                from data_agent.agent.compact import _persist_tool_output
                summary_path = _persist_tool_output(self.session_id, str(tool_call_id or tool_name), tool_msg_content)
                if summary_path is not None:
                    summary_ref = {'path': 'tool_outputs/' + summary_path.name,
                        'sha256': 'sha256:' + hashlib.sha256(tool_msg_content.encode('utf-8')).hexdigest()}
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
                "detail_ref": detail_ref,
                **({'summary_ref': summary_ref} if summary_ref else {}),
            })
            receipt_id = str(receipt.get("id") or "")
            if receipt_id and (tool_name in {'transform_data','derive_field','synthesize_time_series','interpret_dataset'} or tool_name=="top_n" and args.get("save_as")):
                try:self.context.workspace._register_dataset_contract(receipt_id)
                except Exception as exc:
                    logger.warning("Source metadata unavailable; original tool receipt retained",
                        extra={"extra_data":{"receipt_id":receipt_id,"error":str(exc)}})
            request_requirements.bind_successful_input_receipt(self.context, tool_name, args, identities, receipt_id, execution_binding=execution_binding)
            if receipt_id:
                self.context.turn_receipt_ids.append(receipt_id)
            turn_state = getattr(self.context, "turn_state", None)
            receipt_ids = getattr(turn_state, "tool_receipt_ids", None)
            if receipt_id and isinstance(receipt_ids, list):
                receipt_ids.append(receipt_id)
            if receipt_id and binding.get("required_delivery_ids"):
                from data_agent.agent.publication.products import seal_products
                seal_products(self, receipt)
                state.save()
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


    def _persist_accepted_answer(self,assistant_msg,final_text):
        from data_agent.agent.publication.runtime import commit
        return commit(self,assistant_msg,final_text)


    @staticmethod
    def _budget_truncation_message(response) -> str | None:
        """Explicit guidance when reasoning exhausted the output budget.

        The client already attempted its bounded budget escalations before the
        response surfaced here; remaining truncation needs user action, not a
        silent empty answer.
        """
        if response is None or getattr(response, "finish_reason", None) != "length":
            return None
        return "模型生成达到输出上限，答复未完整生成。"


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

    def _build_resume_user_input(self, susp: _owned_models.SuspendedForConfirmation, answer: str) -> str:
        original = (current_request_message(self.session_id, self.messages).get('content')
                    or self._last_external_user_message())
        confirmation = (
            f"Question: {susp.question}\n"
            f"User answered: {answer}"
        )
        if original:
            return f"{original}\n\n{confirmation}"
        return confirmation








    def _suspended_event(self, susp: _owned_models.SuspendedForConfirmation) -> dict[str, Any]:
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
            "related_spec_id": susp.related_spec_id,
        }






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

    def run_turn(self, user_input: str, *, request_key=None) -> str:
        """Run a CLI turn, accepting blocking confirmations on the same request."""
        result = self._run_sync_entry(user_input, cli=True, request_key=request_key)
        return result.content + ("\n\n" + result.execution_notice if result.execution_notice else "")

    def run_turn_structured(self, user_input: str, *, request_key=None) -> LoopResult:
        """Run one synchronous turn, returning an explicit blocking confirmation."""
        return self._run_sync_entry(user_input, cli=False, request_key=request_key)

    def _run_sync_entry(self, user_input, *, cli, request_key):
        from data_agent.agent.publication.runtime import require_writable

        require_writable(self.session_id)
        execution = self.begin_execution(request_key=request_key, inputs={"message": user_input})
        if execution.replay:
            return FinalResponse(execution.replay_body(), execution.replay.get("notice", ""),
                                 execution.replay["reply_id"], execution.replay["answer_id"])
        with execution:
            self._quality_reminder_injected = False
            self._reset_turn_tracking()
            try:
                result = self._run_sync_turn(user_input, include_interrupt_context=cli)
                if cli and isinstance(result, _owned_models.SuspendedForConfirmation):
                    execution.status = "completed"
                    result = FinalResponse(content=self._handle_cli_suspension(result))
            except Exception as exc:
                execution.observe({"type": "error", "message": str(exc)})
                result = FinalResponse(content=execution.error_message())
                logger.exception("Turn failed")
            return self._settle_sync(execution, result)

    def begin_execution(self, *, runs=None, confirmation_id=None, request_id=None, request_key=None, inputs=None):
        from data_agent.agent.execution import TurnExecution
        from data_agent.agent.publication.runtime import require_writable
        from data_agent.session.run_state import bind_client_request, session_runs

        require_writable(self.session_id)
        if request_key is not None:
            _, request_id = bind_client_request(request_key, session_id=self.session_id, inputs=inputs)
        if confirmation_id:
            with self.__context_operation("use"):
                try:
                    record = confirmation_runtime.confirmation_service(self).get(self.session_id, confirmation_id)
                except KeyError:
                    pass
                else:
                    request_id = record.continuation_context.get("request_id")
        execution = TurnExecution.begin(self, runs=runs or session_runs, request_id=request_id,
                                        retry=request_id is not None and confirmation_id is None)
        if runs is None and not execution.replay and not self.messages:
            from data_agent.session.history import load_session

            try:
                saved = load_session(self.session_id, materialize_answers=False)
                if saved is not None:
                    self.messages = saved["messages"]
                    self._last_data_file = saved.get("data_file") or ""
                    self.restore_project_context()
                    self._restore_workspace()
            except Exception:
                execution.status = "failed"
                execution.finish(reason="workspace_restore_failed")
                raise
        return execution

    @staticmethod
    def _settle_sync(execution, result):
        if result is None:
            execution.observe({"type": "error", "message": "达到最大轮次限制。"})
            result = FinalResponse(content=execution.error_message())
        state = execution.finish()
        if isinstance(result, FinalResponse):
            result.execution_notice = state.get("notice", "")
            result.reply_id = state.get("reply_id")
            result.answer_id = state.get("answer_id")
        return result

    def _run_sync_turn(self, user_input, *, include_interrupt_context=True):
        with self.__context_operation("use"):
            self._begin_turn_input(user_input, include_interrupt_context=include_interrupt_context)
            self._prepare_analysis_turn(user_input)
        return self._loop(user_input)

    def _auto_save(self) -> None:
        """保存会话消息和状态。数据内容与血缘由输入和派生事务保存。"""
        with self.__context_operation("use"):
            from data_agent.session.history import _session_location, ensure_native_session_identity, save_session
            from data_agent.session.workspace import workspace
            from data_agent.utils.atomic_files import rollback_atomic_writes

            ensure_native_session_identity(self.session_id, project_name=self.context.project_name)
            meta = self._build_session_meta()
            scope = self.context.workspace_scope
            with rollback_atomic_writes():
                if self.context.analysis_state is not None:
                    self.context.analysis_state.save()
                if (scope is not None and scope.phase == "execution" and not meta["datasets"]
                        and not (_session_location(self.session_id) / "workspace_meta.json").exists()):
                    # Persist a known-empty namespace once for restart.
                    try:
                        workspace.get_transform_log()
                    except ValueError:
                        pass
                    else:
                        workspace.save_meta(self.session_id)
                save_session(self.messages, self.session_id, data_file=self._last_data_file, extra_meta=meta)

    def _build_session_meta(self) -> dict:
        """构建丰富的 session 元数据。"""
        from data_agent.agent.publication.contracts import SCHEMA
        from data_agent.session.workspace import workspace

        datasets = workspace.list_datasets()

        return {
            "publication_schema":SCHEMA,
            "project_name": self.context.project_name,
            "datasets": {
                name: {"rows": info["rows"], "columns": info["columns"]}
                for name, info in datasets.items()
            },
            "message_count": len(self.messages),
        }

    @contextmanager
    def _resume_request_owner(self, confirmation_id):
        from data_agent.agent.publication.runtime import require_writable

        require_writable(self.session_id)

        from data_agent.agent.request_context import bind_confirmation_request, current_request_root
        from data_agent.agent.confirmation.runtime import original_confirmation_request

        record = confirmation_runtime.load_suspension(self, confirmation_id)
        if record is None:
            yield
            return
        stored = confirmation_runtime.confirmation_service(self).get(self.session_id, confirmation_id)
        state = self.context.analysis_state
        active = current_request_root(state, self.messages)
        prepared = stored.continuation_context
        original_id = prepared.get('request_id')
        if not original_id or active and active['source_message_ref'] == original_id:
            yield
            return
        if original_confirmation_request(state, self.messages, stored) is None:
            yield
            return
        with bind_confirmation_request(self.session_id, original_id):
            self._prompt_cache_dirty = True
            yield

    def resume_turn(self, suspension_id, user_response, *, expected_version=None, idempotency_key=""):
        with self.begin_execution(confirmation_id=suspension_id) as execution:
            with self.__context_operation("use"), self._resume_request_owner(suspension_id):
                result = self._resume_turn_impl(suspension_id, user_response,
                    expected_version=expected_version, idempotency_key=idempotency_key)
            return self._settle_sync(execution, result)

    def _resume_turn_impl(
        self,
        suspension_id: str,
        user_response: str,
        *,
        expected_version: int | None = None,
        idempotency_key: str = "",
    ) -> LoopResult:
        """Resume after user answers a suspended question. Web mode."""
        try:
            resumed_input, replay = self._prepare_confirmation_resume(
                suspension_id, user_response, expected_version=expected_version, idempotency_key=idempotency_key)
        except Exception as exc:
            self._execution_attempt.observe({"type": "error", "message": str(exc), "code": "confirmation_rejected"})
            return FinalResponse(content="Error: " + self._execution_attempt.error_message())
        if replay is not None:
            self._execution_attempt.replay_reply_id = replay["reply_id"]
            return FinalResponse(content=replay["body"])
        return self._loop(resumed_input)

    def _prepare_confirmation_resume(self, confirmation_id, answer, *, expected_version, idempotency_key):
        from data_agent.agent.publication.runtime import resumed_answer

        susp = confirmation_runtime.load_suspension(self, confirmation_id)
        if susp is None:
            raise ValueError(f"runtime confirmation {confirmation_id} not found")
        susp = confirmation_runtime.resolve_confirmation(self, susp, answer,
            expected_version=expected_version, idempotency_key=idempotency_key)
        replay = resumed_answer(self, confirmation_id)
        if replay is not None:
            return None, replay
        record = confirmation_runtime.confirmation_service(self).get(self.session_id, confirmation_id)
        if record.resolution_params.get("question_bindings"):
            answer = record.response
        self._resolve_confirmation(susp, answer)
        self._track_confirmed_result_for_publication(susp)
        resumed_input = self._build_resume_user_input(susp, answer)
        self._append_confirmation_response(susp, answer, record)
        return resumed_input, None

    def _append_confirmation_response(self, susp, user_response, record) -> None:
        """Keep the protocol value for execution and the exact selected label for display."""
        confirmation_id = susp.confirmation_id or susp.suspension_id
        options = {option.value: option for option in record.options}
        values = record.response if isinstance(record.response, (list, tuple)) else [record.response]
        selected = [options[value] for value in values if isinstance(value, str) and value in options]
        only_declared_choices = bool(selected) and len(selected) == len(values)
        display = "\n".join(
            option.label + ("：" + option.description if option.description else "")
            for option in selected
        ) if only_declared_choices else str(user_response)
        owner_id = current_request_message(self.session_id, self.messages).get('request_id')
        self.messages.append({"role": "user", "content": (
            f"<confirmation_response confirmation_id=\"{confirmation_id}\" suspension_id=\"{confirmation_id}\" version=\"{susp.version}\">\n"
            f"Question: {susp.question}\n"
            f"User answered: {user_response}\n"
            f"</confirmation_response>"
        ), "confirmation_display": {"question": record.question, "answer": display},
            **({'confirmation_free_input': True} if not only_declared_choices else {}),
            **({'confirmation_request_id': owner_id} if owner_id else {})})

    def _track_confirmed_result_for_publication(self, susp: _owned_models.SuspendedForConfirmation) -> None:
        """Carry original result identity through a business-scope resume."""
        self._resumed_result_requirement_ids = []
        self._resumed_analysis_goal_id = ""
        self._resumed_business_confirmation_id = ""
        record=confirmation_runtime.confirmation_service(self).get(self.session_id,susp.confirmation_id or susp.suspension_id)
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

    def _handle_cli_suspension(self, susp: _owned_models.SuspendedForConfirmation) -> str:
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
            confirmation_id = susp.confirmation_id or susp.suspension_id
            with self.__context_operation("use"), self._resume_request_owner(confirmation_id):
                resumed_input, replay = self._prepare_confirmation_resume(
                    confirmation_id, answer, expected_version=susp.version,
                    idempotency_key=self._confirmation_response_key(confirmation_id, "cli", answer))
                if replay is not None:
                    return replay["body"]
                loop_result = self._loop(resumed_input)

            if isinstance(loop_result, FinalResponse):
                return loop_result.content
            elif isinstance(loop_result, _owned_models.SuspendedForConfirmation):
                # Another suspension — loop again
                susp = loop_result
                continue
            else:
                # None (max rounds) or unexpected
                return loop_result.content if hasattr(loop_result, "content") else "达到最大轮次限制。"

    def _resolve_confirmation(self, susp: _owned_models.SuspendedForConfirmation, answer: str) -> None:
        """Refresh the live projection of the one service-owned resolution."""
        from data_agent.agent.analysis_state import load_analysis_state
        from data_agent.agent.confirmation.models import ConfirmationStatus
        record = confirmation_runtime.confirmation_service(self).get(self.session_id, susp.confirmation_id or susp.suspension_id)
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
        if live is None:
            self.context.analysis_state = stored
        elif live is not stored:
            live.__dict__.clear()
            live.__dict__.update(stored.__dict__)

    def _prepare_provider_request(self):
        """Assemble and budget the same complete request for sync and streaming."""
        from data_agent.llm.request_policy import resolve_request_budget
        from data_agent.llm.client import _tool_payload

        def assemble():
            messages = self._provider_messages()
            if messages is None:
                return None
            self._preparing_provider_messages = messages
            try:
                return self._get_system_prompt(), messages, copy.deepcopy(self._tools_for_current_round())
            finally:
                del self._preparing_provider_messages

        assembled = assemble()
        if assembled is None:
            return None
        system, messages, tools = assembled
        cfg = get_config()
        model = getattr(self.client, "model_id", None)
        if not isinstance(model, str): model = cfg.model_id
        output = getattr(self.client, "max_tokens", None)
        if type(output) is not int: output = cfg.max_tokens
        policy = resolve_request_budget(model, cfg, output)
        def estimate():
            clean = [{k:v for k,v in m.items() if k not in {"reply_id", "publication_rejected"}} for m in messages]
            return policy.estimate([{"role":"system","content":system}] + clean, _tool_payload(tools) if tools else None)
        projected = estimate()
        if (projected["tokens"] > policy.input_allowance
                or projected.get("soft_tokens") is not None and projected["soft_tokens"] > self.token_threshold
                or getattr(self, "_publication_model_view_issue", None)):
            # One existing compaction attempt, at a safe user-turn boundary.
            # No paid retry or alternate output policy is introduced here.
            from data_agent.session.history import load_canonical_history
            original = load_canonical_history(self.session_id)
            self.compact_model_context(original, auxiliary=True,
                token_threshold=min(self.token_threshold, policy.input_allowance))
            if self._interrupt_event.is_set():
                return None
            assembled = assemble()
            if assembled is None:
                return None
            system, messages, tools = assembled
            projected = estimate()
        if projected["tokens"] > policy.input_allowance:
            from data_agent.llm.request_policy import RequestCapacityError
            raise RequestCapacityError("request_context_capacity", "安全压缩后完整请求仍超过当前模型容量；请分批完成，原证据保留。")
        self._request_budget_estimate = projected
        return {"messages":messages, "tools":tools, "system":system}

    def _model_round(self, round_num: int, *, streaming: bool, products_changed=None):
        """The transport adapter ends at one complete, locally bound response."""
        from data_agent.llm.client import StreamComplete, bind_request_frame, bind_request_guard, bind_request_purpose
        from data_agent.llm.request_policy import close_stream
        from data_agent.agent.publication.turns import RequestFrame
        stream = None
        try:
            turn = self.context.turn_state
            if turn is None:
                from data_agent.agent.publication.contracts import ContractError
                raise ContractError('execution_budget_state', '正常模型调用缺少原请求执行预算。')
            turn.ensure_time_remaining()
            self._round_sources_available = bool(
                self.context.workspace._publication_source_identities() or self._session_tickets())
            self._round_tools_cache = self._project_tools_for_round()
            yield {"type": "llm_call_start", "round": round_num, "purpose": "main"}
            with bind_request_guard(turn.ensure_time_remaining):
                request = self._prepare_provider_request()
            if products_changed is not None:
                yield products_changed
                products_changed = None
            if request is None:
                raise ValueError("invalid_tool_message_sequence")
            frame = RequestFrame.capture(self, tools=request["tools"])
            self._active_request_frame = frame
            response = None
            turn.ensure_time_remaining()
            with bind_request_purpose("main"), bind_request_frame(frame), bind_request_guard(turn.ensure_time_remaining):
                if streaming:
                    stream = self.client.stream_chat_structured(**request)
                    for event in stream:
                        if self._interrupt_event.is_set():
                            return
                        if isinstance(event, StreamComplete):
                            response = event.response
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
            if products_changed is not None:
                yield products_changed
            yield failure
        finally:
            close_stream(stream)


    def _confirm_native_input_fields(self, tool, arguments, declarations, _scope_guard=_protected_scope_guard, *, guarded_scope=None):
        """Apply the original confirmation lifecycle to actual producer fields.

        Native admission has established this actual call's read boundary. The
        producer may now resolve its own explicit/default column selection,
        before a physical tool call, its budget debit, or a result receipt.
        """
        from data_agent.agent.artifact_refs import declared_field_question, current_field_decisions, normalize_declared_field_uses
        from data_agent.agent.publication.native import declared_input_fields, declared_unit_fields
        if not getattr(self.context.analysis_state, 'cleaning_logs', None):
            return None
        # Producer field selection follows this call's actual admission,
        # before any raw source selection or original hydration.
        from data_agent.agent.publication.contracts import ContractError
        if guarded_scope is None:
            # Establish the actual boundary through the captured original guard.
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
        if not sources.issubset(scope.allowed_datasets):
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
                or (name not in scope.allowed_datasets)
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
        return confirmation_runtime.suspend_required_question(self, question,
            source='native_input_fields', operation='data_quality_confirmation',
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
            from data_agent.session.history import _session_location
            metadata=_session_location(self.session_id)/'workspace_meta.json'
            prepared.append((retirement, sources,
                {r['id'] for r in self.context.analysis_state.tool_receipts}, copy.deepcopy(call.arguments),
                (metadata,metadata.read_bytes() if metadata.exists() else None)))
        def finish(receipt_id=None):
            nonlocal closed
            if not prepared:
                return
            with self._tool_lock:
                _, _, previous_receipts, arguments, _ = prepared[0]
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
                    retirement, sources, _, _, (metadata,original_meta) = prepared[0]
                    # commit_ingestion owns data/file/trust rollback. Surviving
                    # writes without closure must not regain old plan authority.
                    if ((metadata.read_bytes() if metadata.exists() else None)!=original_meta
                            or encode(self.context.workspace._publication_source_identities()) != sources):
                        raise ContractError('input_rollback_unknown_effect', 'Input outcome changed sources without a closed current effect; old plan was not restored.')
                    self.rollback_bound_upload(retirement)
                    self._native_admission_state = None

    def _invoke_tool(self, tc, round_num, frame, *, _admission_error=None,
                     _carried=False, on_dispatch=None, executor=None):
        """The normal owner and kernel routes share one input cleanup scope."""
        before = len(self.messages)
        with self._input_preparation_transaction(frame, tc) as (retain, finish):
            events = self._invoke_tool_prepared(tc, round_num, frame, on_input_preparation=retain,
                                                on_dispatch=on_dispatch, _admission_error=_admission_error,
                                                executor=executor)
            if not any(e['type'] in {'error','tool_issue','suspended'} for e in events):
                finish()
        if _carried:
            # The proposal was authored in an earlier round; its canonical
            # action is re-executed under the current frame.  No second
            # assistant tool_call exists, so this result stays an internal
            # receipt/event rather than an unpaired provider tool message.
            self.messages[before:] = [message for message in self.messages[before:]
                                      if message.get('tool_call_id') != tc.id]
        return events

    def _invoke_tool_prepared(self, tc, round_num, frame, *, on_input_preparation=None,
                              on_dispatch=None, _admission_error=None, executor=None):
        """One admission/execution/receipt owner, independent of scheduling."""
        from copy import deepcopy
        from data_agent.agent.publication.contracts import ContractError, encode
        from data_agent.agent.confirmation.models import ConfirmationContractError
        from data_agent.agent.tool_execution import bind_turn_owner
        from data_agent.tools.registry import ToolResult
        import time
        args = deepcopy(tc.arguments)
        events = [self._tool_progress_event(tc, round_num)]
        started = time.monotonic()
        binding = {}
        denial_proof = None
        source_gap = None
        budget_checked = False
        turn_state = getattr(self.context, "turn_state", None)
        try:
            with self._tool_lock:
                if _admission_error is not None:
                    raise _admission_error
                definition=registry.get(tc.name)
                from data_agent.agent.tool_execution import admit_native_call
                # Admission decides a source read, so it runs in the same
                # context/turn owner as the call it admits: the source owners
                # reach this session's grant instead of a process default.
                with self.__context_operation("use"), bind_turn_owner(self, frame):
                    admission=admit_native_call(self, frame, tc, definition, args,
                        on_input_preparation=on_input_preparation)
                if isinstance(admission, _owned_models.SuspendedForConfirmation):
                    self.messages.append({'role': 'tool', 'tool_call_id': tc.id,
                        'content': 'Suspended for user confirmation. confirmation_id=' +
                                   (admission.confirmation_id or admission.suspension_id)})
                    return events + [self._suspended_event(admission)]
                binding=admission
                budget_checked=True
                source_version=self._tool_source_version(tc.name,args)
                if turn_state is not None:
                    turn_state.record_tool_call(tc.name, args, source_version=source_version)
            with self.__context_operation("use"), bind_turn_owner(self, frame):
                if on_dispatch is not None:
                    on_dispatch()
                # Admission, transaction, receipt and post-scope stay this
                # owner's; only the physical invocation differs, so a caller can
                # observe the producer's own function instead of the registry's
                # adapted result.
                try:
                    result = (executor or registry.execute)(tc.name, args)
                except (_owned_models.UserConfirmationRequired, BudgetExceeded):
                    raise
                except Exception as exc:
                    # A direct producer can raise the same contract error the
                    # registry adapter returns. Both have already dispatched.
                    denial_proof = getattr(exc, 'closed_denial_proof', None)
                    source_gap = getattr(exc, 'source_gap', None)
                    result = ToolResult.from_execution_error(exc)
            with self._tool_lock:
                post_scope = self.__context_operation("refresh")
                if post_scope.phase == "error":
                    raise ContractError(post_scope.error_type or "tool_scope", post_scope.message)
        except _owned_models.UserConfirmationRequired as exc:
            with self._tool_lock:
                try:
                    suspension = confirmation_runtime.suspend_confirmation(self, exc, turn_id=tc.id,frame=frame)
                except (ContractError, ConfirmationContractError) as error:
                    if isinstance(error,ConfirmationContractError):
                        error=ContractError('confirmation_contract',str(error),fault_scope='call',recoverability='correct_proposal')
                    result=ToolResult.from_str(json.dumps(error.as_tool_error(phase='admission'),ensure_ascii=False))
                else:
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
            source_gap = getattr(exc, 'source_gap', None)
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
            data = result.data if isinstance(result.data, dict) else {}
            failed = result.is_error
            # Early correctable refusals use the original allowance under the
            # same lock as error accounting, including parallel proposals.
            if (failed and not budget_checked and turn_state is not None
                    and data.get('fault_scope')=='call' and data.get('recoverability')=='correct_proposal'):
                try:
                    turn_state.ensure_can_call(tc.name,args)
                except BudgetExceeded as exc:
                    self._close_tools_on_budget_exhaustion(exc)
                    result=ToolResult.from_str(json.dumps({'error':str(exc),'error_type':exc.code,
                        'code':exc.code,'phase':'admission','fault_scope':'call','recoverability':'finalize'}))
                    data=result.data
            if failed:
                if turn_state is not None:
                    turn_state.record_tool_error(tc.name, args, data)
            # The existing receipt owns the complete original before the
            # active view is shortened. It also owns any readable summary ref.
            receipt = self._record_turn_tool_result(tc.name, result.to_cli(), args, tc.id, result.data, execution_binding=binding)
            recorded = next((r for r in getattr(self.context.analysis_state,'tool_receipts',()) if r['id'] == receipt), {})
            content = self._compact_tool_output(result, tc, receipt=recorded)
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
                    # A verified source effect may have added or replaced a
                    # dataset; the host grant follows the real workspace state.
                    self._grant_session_sources()
                    if turn_state is not None:
                        turn_state.record_tool_success()
                        if tc.name == 'tool_search':
                            turn_state.discovered_tools = list(dict.fromkeys([
                                *turn_state.discovered_tools, *(tool['name'] for tool in data.get('tools', [])),
                            ]))
                            turn_state.detailed_tools = list(dict.fromkeys([
                                *turn_state.detailed_tools, *(tool['name'] for tool in data.get('details', [])),
                            ]))
            message = {"role": "tool", "tool_call_id": tc.id, "name": tc.name, "content": content}
            if receipt:
                message['tool_receipt_ref'] = {'receipt_id':receipt,
                    **({'detail_ref':recorded['detail_ref']} if recorded.get('detail_ref') else {})}
            public_result = result.to_web()
            if receipt and not failed:
                from data_agent.agent.publication.products import tool_display_projection
                try:
                    public_result=tool_display_projection(self.context,recorded,public_result)
                except (ValueError,OSError,KeyError,TypeError,OverflowError):
                    public_result={'summary':'工具原件已保存；当前披露范围未核，结果未公开。'}
                message['public_summary']=public_result['summary']
                if public_result.get('files'):
                    message['public_file_refs'] = public_result['files']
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
                    "sources": binding.get("input_data_identities", {}), "tool_name": tc.name, "request_id": frame.request_id}
                if tc.name == 'create_chart':
                    message["tool_issue"]["target"] = {
                        key: binding.get('method_parameters', args).get(key)
                        for key in ('title', 'chart_type', 'x_col', 'y_col', 'result_ref')
                    }
                if source_gap and tc.name == 'start_analysis':
                    message['tool_issue']['source_gap'] = dict(source_gap, request_id=frame.request_id)
            elif receipt:
                # Resolve only known proposal errors on the very same obligation
                # and source identity. Original failed messages remain untouched.
                message["resolves"] = [m["tool_call_id"] for m in self.messages if m.get("tool_issue", {}).get("recoverability") in {"correct_proposal", "continue"}
                    and m["tool_issue"]["tool_name"] == tc.name
                    and m["tool_issue"]["request_id"] == frame.request_id
                    and set(m["tool_issue"]["requirement_ids"]) == set(binding.get("requirement_ids", []))
                    and m["tool_issue"]["sources"] == binding.get("input_data_identities", {})
                    and all(value == binding.get('method_parameters', args).get(key)
                            for key, value in m["tool_issue"].get("target", {}).items())]
            self.messages.append(message)
            self._prompt_cache_dirty = True
            if failed:
                events.append({"type": "tool_issue", "tool_call_id": tc.id, "name": tc.name,
                               "issue": message["tool_issue"]})
            events.append({"type": "tool_result", "tool_call_id": tc.id, "name": tc.name,
                "web": public_result, "duration_ms": int((time.monotonic() - started) * 1000)})
            if failed and data.get("recoverability", "stop") == "stop":
                events.append({"type": "error", "code": data.get("code") or data.get("error_type"),
                               "message": data.get("error", "工具执行未完成。"), "tool_name": tc.name})
            if failed and data.get("recoverability") == "finalize" and not getattr(self, "_turn_budget_exhaustion", None):
                events.append({"type": "error", "code": data.get("code"), "message": data.get("error", "工具执行已停止。")})
            if receipt:
                self.context.analysis_state.save()
                events.append({"type": "products_changed", "session_id": self.session_id,
                               "turn_id": self._publication_turn_id})
            return events

    def _tool_progress_event(self, call, round_num):
        from data_agent.session.public_messages import tool_progress_label
        label = tool_progress_label(call.name)
        return {'type':'tool_call','tool_call_id':call.id,'name':call.name,
            'round':round_num,'progress_label':label}

    def _process_tool_calls(self, response, round_num):
        """Scheduling only; every call passes through _invoke_tool."""
        from contextvars import copy_context
        from concurrent.futures import ThreadPoolExecutor
        from data_agent.tools.registry import get_read_only_tools
        response.request_frame.bind_proposed_actions(response.tool_calls)
        calls = response.tool_calls
        from data_agent.agent.publication.contracts import ContractError
        # Inspect the whole batch before any proposal can write. Each dispatch
        # below still repeats admission; no preflight result grants trust.
        hard = None
        proposal_errors = {}
        with self._tool_lock:
            for index, tc in enumerate(calls):
                try:
                    response.request_frame.require_offered_tool(self, registry, tc.name)
                except ContractError as exc:
                    if exc.fault_scope == 'turn' or exc.recoverability == 'stop':
                        hard = (index, exc)
                        break
                    proposal_errors[tc.id] = exc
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
        # One canonical action identity executes at most once per request.  A
        # restated proposal gets a result without a second receipt.
        from data_agent.tools.registry import canonical_action_arguments as _canonical_args
        from data_agent.agent.publication.contracts import encode as _encode

        def _action_identity(name, arguments):
            proposed = arguments
            try:
                arguments = _canonical_args(self.context, name, arguments)
                definition = registry.get(name)
                if definition is not None:
                    arguments = definition.effective_arguments(arguments)
            except Exception:
                arguments = proposed  # Invalid proposals reach ordinary admission.
            return name, _encode(arguments)

        def _call_identity(call):
            return _action_identity(call.name, call.arguments)

        executed = set()
        # Earlier receipts of this same request are the real executed identity.
        # A later round cannot earn a second receipt for the same action on the
        # same source version.
        state = self.context.analysis_state
        request_root = next((row for row in state.answer_requirements if row.get('request_root')
                             and row.get('source_message_ref') == response.request_frame.request_id), None)
        summary_requested = any(call.name == 'get_analysis_summary' for call in calls)
        def receipt_identities():
            result = set()
            if request_root is None:
                return result
            sources = self.context.workspace._publication_source_identities()
            for receipt in state.tool_receipts:
                if receipt.get('request_requirement_id') != request_root['id']:
                    continue
                identities = receipt.get('data_identities') or {}
                if any(sources.get(name) != identity for name, identity in identities.items()):
                    continue  # A changed source version is a new action.
                parameters = receipt.get('method_parameters')
                if not isinstance(parameters, dict):
                    continue  # Historical wire arguments are not a current dispatch.
                if receipt['tool_name'] == 'get_analysis_summary':
                    if not summary_requested:
                        continue
                    from data_agent.tools.analysis_flow import _analysis_summary
                    from data_agent.agent.publication.facts import read_receipt_payload
                    try:
                        previous = read_receipt_payload(self.context, receipt)
                    except (ValueError, OSError, KeyError, TypeError):
                        continue  # An unreadable original cannot prove a duplicate.
                    if previous != _analysis_summary(state):
                        continue  # Research metadata changed after this actual read.
                result.add(_action_identity(receipt['tool_name'], parameters))
            return result
        executed.update(receipt_identities())
        from data_agent.agent.operation_contracts import INPUT_OPERATIONS, DATASET_OPERATIONS
        changing_sources = any(call.name in INPUT_OPERATIONS | DATASET_OPERATIONS for call in calls)
        duplicates = {}
        for call in (() if changing_sources else calls):
            if call.name == 'get_analysis_summary':
                continue  # Compare its current projection after preceding effects.
            identity = _call_identity(call)
            if identity in executed:
                duplicates[call.id] = identity
            else:
                executed.add(identity)

        def duplicate_event(call):
            content = json.dumps({'status': 'already_executed',
                'message': '同一规范动作已在本请求执行；重复提议不重复执行。'}, ensure_ascii=False)
            self.messages.append({'role': 'tool', 'tool_call_id': call.id, 'name': call.name,
                                  'content': content})
            return {'type': 'tool_result', 'tool_call_id': call.id, 'name': call.name,
                    'web': {'summary': content, 'status': 'already_executed'}, 'duration_ms': 0}
        # Admission mutates the original domain state even for read-only data tools.
        parallel = (not proposal_errors and not duplicates and not summary_requested and len(calls) > 1
                    and all(tc.name in get_read_only_tools(registry, for_parallel=True) for tc in calls))
        if parallel:
            with ThreadPoolExecutor(max_workers=min(3, len(calls))) as pool:
                for offset in range(0, len(calls), 3):
                    batch = calls[offset:offset + 3]
                    for tc in batch:
                        yield self._tool_progress_event(tc, round_num)
                    futures = [pool.submit(copy_context().run, self._invoke_tool, tc, round_num,
                                           response.request_frame) for tc in batch]
                    events = [event for future in futures for event in future.result()
                              if event['type'] != 'tool_call']
                    stopped = (self._turn_budget_exhaustion or self._interrupt_event.is_set()
                               or any(event['type'] in {'error', 'suspended'} for event in events))
                    if stopped:
                        self._fill_remaining_tool_responses(calls, offset + len(batch),
                                                             'Not dispatched: turn stopped.')
                    yield from events
                    if stopped:
                        return
        else:
            for index, tc in enumerate(calls):
                if tc.id in duplicates or (changing_sources or tc.name == 'get_analysis_summary') and _call_identity(tc) in receipt_identities():
                    yield duplicate_event(tc)
                    continue
                yield self._tool_progress_event(tc, round_num)
                events = self._invoke_tool(tc, round_num, response.request_frame,
                                           _admission_error=proposal_errors.get(tc.id))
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


    def _stream_turn_impl(self, user_input: str, turn_context: str = "", *, prepare_execution=None):
        """Generator variant of run_turn for SSE streaming. Yields event dicts."""
        from data_agent.agent.publication.runtime import require_writable
        require_writable(self.session_id)
        logger.info("Stream turn started", extra={"extra_data": {"session": self.session_id}})
        self._quality_reminder_injected = False
        self._reset_turn_tracking()
        self._begin_turn_input(user_input, turn_context=turn_context)
        if prepare_execution is not None:
            prepare_execution()
        self._prepare_analysis_turn(user_input)
        yield from self._run_events(user_input, streaming=True)

    def _stop_events(self, code, message, *, tool_name=None):
        from data_agent.agent.publication.contracts import ContractError
        from data_agent.agent.publication.runtime import publish_stopped_turn

        if self._interrupt_event.is_set():
            yield {"type": "error", "code": "cancelled", "message": "本轮已停止。"}
            return
        self.messages.append({'role': 'system', 'content': '本轮执行停止，内部诊断已记录。',
                              'execution_internal': True,
                              'execution_error': {'turn_id': self._publication_turn_id, 'messages': [message],
                                                  'code': code}})
        yield {"type": "_execution_stopped", "code": code, "tool_name": tool_name}
        try:
            body = publish_stopped_turn(self, code, tool_name=tool_name)
        except ContractError as exc:
            # Nothing was delivered because the stop's own publication failed.
            # The stop record above is already saved, so the reason is a new record.
            self.messages.append({'role': 'system', 'content': '止损答复未能发布，内部诊断已记录。',
                                  'execution_internal': True,
                                  'execution_error': {'turn_id': self._publication_turn_id, 'messages': [str(exc)],
                                                      'code': exc.code, 'stop_code': code}})
            body = None
        if body is None:
            yield {"type": "error", "code": code, "message": message}
        else:
            yield {"type": "text_delta", "text": body, "turn_id": None}

    def _run_events(self, user_input: str, *, streaming: bool):
        """Shared normal/resumed execution and durable publication lifecycle."""
        # The host grants this session's sources before the first main request,
        # so every usable dataset and ticket is visible from the first round.
        self._grant_session_sources()
        final_text = ""
        round_num = 0
        products_changed = None

        while True:
            round_num += 1

            if self._interrupt_event.is_set():
                yield {"type": "error", "message": "Turn interrupted by user"}
                return

            # The former 300-round forced-summary reminder exited with the fixed-round protocol
            # (plan 7.2.2): only the existing budget hints and the generic 310-round stop remain.
            blocked_confirmation = confirmation_runtime.confirmation_checkpoint(self)
            if blocked_confirmation is not None:
                yield self._suspended_event(blocked_confirmation)
                return

            # Only the committed AcceptedAnswer is public. Model-round prose
            # is private input to publication, including repair attempts.
            response = None
            streamed_text = ""
            round_failure = ""
            round_failure_detail = ""
            pre_dispatch_capacity = False
            for ev in self._model_round(round_num, streaming=streaming, products_changed=products_changed):
                if ev["type"] == "_response":
                    response = ev["response"]
                    streamed_text = ev["streamed_text"]
                elif ev["type"] == "_round_failure":
                    round_failure = str(ev.get("code") or "")
                    round_failure_detail = str(ev.get("detail") or "")
                    pre_dispatch_capacity = ev.get('pre_dispatch_capacity', False)
                elif ev["type"] == "text_delta":
                    continue
                else:
                    yield ev

            products_changed = None
            # Check interrupt after streaming round
            if self._interrupt_event.is_set():
                yield {"type": "error", "message": "Turn interrupted by user"}
                return

            if round_failure:
                if round_failure == "round_cap_exceeded":
                    message = f"LLM 轮次已达到上限（{round_failure}）"
                elif round_failure == 'elapsed_time':
                    message = '本轮执行时间额度已用完。'
                else:
                    message = f"LLM 请求失败（{round_failure}）"
                    if round_failure_detail:
                        message += f"：{round_failure_detail}"
                yield from self._stop_events(round_failure, message)
                return

            if response is None:
                yield from self._stop_events("empty_model_response", "LLM 返回为空")
                return

            if self.context.turn_state.deadline_reached:
                self.messages.append({'role': 'assistant', 'content': response.text or '',
                                      'publication_rejected': True})
                yield from self._stop_events('elapsed_time', '本轮执行时间额度已用完。')
                return

            budget_truncation = self._budget_truncation_message(response)
            if budget_truncation:
                self.messages.append({'role': 'assistant', 'content': response.text or '',
                                      'publication_rejected': True})
                yield from self._stop_events('output_budget', budget_truncation)
                return

            from data_agent.agent.publication.turns import is_terminal_response
            terminal_response = is_terminal_response(response)
            assistant_msg: dict = {"role": "assistant", "content": response.text or ""}
            if response.reasoning_content:
                assistant_msg["reasoning_content"] = response.reasoning_content
                model = getattr(self.client, 'model_id', None)
                if isinstance(model, str):
                    assistant_msg['reasoning_model'] = model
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
                            "arguments": tc.raw_arguments if tc.raw_arguments is not None else json.dumps(tc.arguments, ensure_ascii=False),
                        },
                    }
                    for tc in response.tool_calls
                ]

            if terminal_response:
                from data_agent.agent.publication.turns import discard_staged_rewrite, prepare_terminal_draft
                from data_agent.agent.publication.contracts import ContractError
                try:
                    final_text = prepare_terminal_draft(self, response)
                    if isinstance(final_text, _owned_models.SuspendedForConfirmation):
                        yield self._suspended_event(final_text)
                        return
                    if final_text is None:
                        continue
                except ContractError as exc:
                    yield {"type": "error", "message": str(exc), "code": exc.code, "path": exc.path}
                    return
                from data_agent.agent.publication.runtime import publish
                try:
                    final_text, _ = publish(self, final_text)
                except ContractError as exc:
                    discard_staged_rewrite(self)
                    yield {"type": "error", "message": str(exc), "code": exc.code, "path": exc.path}
                    return
                if self._interrupt_event.is_set():
                    discard_staged_rewrite(self)
                    yield {"type": "error", "message": "本轮已停止。", "code": "cancelled"}
                    return
                if self.context.turn_state.deadline_reached:
                    discard_staged_rewrite(self)
                    yield from self._stop_events('elapsed_time', '本轮执行时间额度已用完。')
                    return
                assistant_msg["content"] = final_text
                blocked_confirmation = confirmation_runtime.confirmation_checkpoint(self)
                if blocked_confirmation is not None:
                    rejected = dict(assistant_msg)
                    rejected["publication_rejected"] = True
                    rejected["publication_pending_confirmation"] = True
                    self.messages.append(rejected)
                    yield self._suspended_event(blocked_confirmation)
                    return
                persistence_error = self._persist_accepted_answer(assistant_msg, final_text)
                if persistence_error:
                    discard_staged_rewrite(self)
                    yield {"type": "error", "message": persistence_error}
                    return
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
            hard_stop = None
            for ev in self._process_tool_calls(response, round_num):
                if ev["type"] == "products_changed":
                    products_changed = ev
                elif ev["type"] == "error":
                    if hard_stop is None:
                        hard_stop = ev
                elif ev["type"] != "finalized":
                    yield ev
                if ev["type"] in {"suspended", "finalized"}:
                    suspended = True
            if suspended:
                return
            if hard_stop:
                yield from self._stop_events(hard_stop.get("code") or "tool_execution_stopped",
                                             hard_stop["message"], tool_name=hard_stop.get("tool_name"))
                return
            if self._turn_budget_exhaustion:
                stop = self._turn_budget_exhaustion
                yield from self._stop_events(stop["code"], stop["reason"])
                return


            if self._turn_loaded_data:
                self._turn_loaded_data = False
                self._prompt_cache_dirty = True

            # Check interrupt after tool calls
            if self._interrupt_event.is_set():
                yield {"type": "error", "message": "Turn interrupted by user"}
                return

            # Safety valve: hard stop at 310 rounds
            if round_num >= 310:
                logger.warning("Safety valve triggered", extra={"extra_data": {
                    "session": self.session_id, "rounds": round_num,
                }})
                yield from self._stop_events("round_cap_exceeded", "分析未完成：已达到安全轮次上限。")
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
        try:
            resumed_input, replay = self._prepare_confirmation_resume(
                suspension_id, user_response, expected_version=expected_version, idempotency_key=idempotency_key)
        except Exception as exc:
            yield {"type": "error", "message": str(exc), "code": "confirmation_rejected"}
            return
        if replay is not None:
            yield {"type":"text_delta","text":replay["body"],"turn_id":None,"reply_id":replay["reply_id"]}
            return
        yield from self._run_events(resumed_input, streaming=True)

    def _loop(self, user_input: str = "") -> LoopResult:
        """Synchronous adapter consuming the same persisted internal events."""
        from dataclasses import fields
        with self.__context_operation("use"):
            text = ""
            execution = getattr(self, "_execution_attempt", None)
            for event in self._run_events(user_input, streaming=False):
                if execution is not None:
                    event = execution.observe(event)
                if event["type"] == "text_delta":
                    text += event["text"]
                elif event["type"] == "suspended":
                    names = {f.name for f in fields(_owned_models.SuspendedForConfirmation)}
                    values = {k: v for k, v in event.items() if k in names}
                    values.setdefault("snapshot", {"messages": self._serialize_messages()})
                    return _owned_models.SuspendedForConfirmation(**values)
                elif event["type"] == "error":
                    return FinalResponse(content=event.get("public_message", event["message"]))
            return FinalResponse(content=text)

    def _serialize_messages(self) -> list:
        """Preserve canonical messages and transport fields during suspension."""
        return copy.deepcopy(self.messages)

    def _provider_messages(self) -> list[dict] | None:
        """P08-04: 构造投递前副本——剔除孤立 tool 消息并校验成对完整性。

        原始历史不被修改（审计保留）。剔除记录警告；校验仍有违规时返回
        None，调用方走可恢复的本地诊断而不是把非法序列发给 Provider。
        """
        from data_agent.agent.compact import (
            drop_orphan_tool_messages,
            model_context_messages,
            validate_tool_message_sequence,
        )

        from data_agent.agent.publication.answer_source import provided_outputs
        from data_agent.session.history import load_model_context, message_request_id, request_message_owners
        from data_agent.session.public_messages import (
            _expanded_public_history, drop_compaction_acks, history_revocations, model_history_inputs,
        )
        from data_agent.llm.client import provider_history

        summary = load_model_context(self.session_id)
        revoked = history_revocations(self.messages, self.session_id)
        if any(revoked.values()):
            inputs = model_history_inputs(self.messages, self.session_id, revoked=revoked)
            messages = model_context_messages(inputs, summary)
        else:
            inputs = model_context_messages(self.messages, summary)
            messages = model_history_inputs(inputs, self.session_id, revoked=revoked)
        current = next((m for m in reversed(self.messages) if message_request_id(m)), {})
        if owner := current.get('confirmation_request_id'):
            if not any(m.get('request_id') == owner for m in messages):
                archived = _expanded_public_history(inputs, self.session_id, strict=True)
                restored = [m for identity, m in request_message_owners(archived) if identity == owner]
                if restored:
                    insert = next((i + 1 for i, m in enumerate(messages)
                                   if m.get('context_kind') == 'compaction_summary' or m.get('canonical_transcript')), 0)
                    messages = [*messages[:insert], *restored, *messages[insert:]]
        provider_copy, dropped = drop_orphan_tool_messages(messages)
        provider_copy = [dict(m) if m.get('role') == 'tool' else m for m in provider_copy]
        self._repair_broken_tool_sequence(provider_copy)
        _microcompact(self.session_id, provider_copy, provided=provided_outputs(self))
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
        return provider_history(drop_compaction_acks(provider_copy), self.client)


def _create_streaming_context_methods(loop_context_operation, stream_impl, resume_impl):
    """Bind a loop context for exactly the lifetime of each streaming generator."""

    def stream_turn(self, user_input: str, turn_context: str = "", *, prepare_execution=None,
                    execution=None, request_key=None):
        execution = execution or self.begin_execution(request_key=request_key,
            inputs={"message": user_input, **({"turn_context": turn_context} if turn_context else {})})
        def turn_events():
            with loop_context_operation(self, "use"):
                yield from stream_impl(self, user_input, turn_context, prepare_execution=prepare_execution)

        yield from execution.stream(turn_events())

    def resume_turn_streaming(
        self,
        suspension_id: str,
        user_response: str,
        *,
        expected_version: int | None = None,
        idempotency_key: str = "",
        execution=None,
    ):
        execution = execution or self.begin_execution(confirmation_id=suspension_id)

        def resume():
            with loop_context_operation(self, "use"), self._resume_request_owner(suspension_id):
                yield from resume_impl(self, suspension_id, user_response,
                    expected_version=expected_version, idempotency_key=idempotency_key)

        yield from execution.stream(resume())

    return stream_turn, resume_turn_streaming


AgentLoop.stream_turn, AgentLoop.resume_turn_streaming = _create_streaming_context_methods(
    _loop_context_operation,
    AgentLoop._stream_turn_impl,
    AgentLoop._resume_turn_streaming_impl,
)
del _create_scope_guard_descriptor
del _protected_scope_guard, _scope_guard_dispatch
del _create_loop_context_dispatch_descriptor, _create_streaming_context_methods


