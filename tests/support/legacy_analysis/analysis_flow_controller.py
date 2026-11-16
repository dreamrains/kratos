"""Historical Controller witness for original confirmation and state assertions."""

from __future__ import annotations

from data_agent.agent.analysis_state import (
    AnalysisSessionState,
    analysis_state_summary,
    load_analysis_state,
)
from data_agent.agent.intent import TurnIntent
from data_agent.agent.confirmation_policy import is_actionable_pending_confirmation
from data_agent.tools.registry import registry


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (int, float, bool)):
        return str(value)
    return ""


class AnalysisFlowController:
    """Inspect historical state without choosing methods or writing tasks."""

    def __init__(self, session_id: str, project_name: str | None = None):
        self.session_id = session_id
        self.project_name = project_name

    def load_state(self) -> AnalysisSessionState:
        return load_analysis_state(self.session_id, self.project_name)

    def prepare_turn(
        self,
        state: AnalysisSessionState,
        intent: TurnIntent,
        user_input: str = "",
        dataset_profile: str = "",
        *,
        llm_client=None,
    ) -> None:
        raise RuntimeError("Turn planning was retired. Use the current AgentLoop request.")

    def has_pending_confirmation(self, state: AnalysisSessionState) -> bool:
        return any(is_actionable_pending_confirmation(c) for c in state.pending_confirmations)

    HIGH_RISK_CAPABILITIES = frozenset({
        "analysis.causal",
        "analysis.forecast",
        "analysis.experiment",
        "analysis.classification",
    })

    # Capabilities that must never be blocked — they are the escape hatch
    NEVER_BLOCK_CAPABILITIES = frozenset({
        "interaction.confirmation",  # ask_user_question
        "interaction.information",   # informational queries
    })

    # Tool categories that are always safe regardless of spec content
    SAFE_TOOL_CATEGORIES = frozenset({
        "data_view",     # list_data, quick_profile
        "data_load",     # load_data
        "confirmation",  # ask_user_question
    })

    def is_high_risk_capability(self, capability_id: str, spec: dict | None = None) -> bool:
        if capability_id in self.HIGH_RISK_CAPABILITIES:
            return True
        return False

    def is_capability_blocked_by_confirmation(self, state: AnalysisSessionState, capability_id: str) -> bool:
        if capability_id in self.NEVER_BLOCK_CAPABILITIES:
            return False
        # P08-01: 能力/方法名称本身不再是确认理由。只有当前仍可操作、且其
        # affected_operations 明确覆盖该能力的语义确认才阻塞依赖分支；
        # 数据、权限、预算、证据与发布检查由各自路径继续执行。
        for item in state.pending_confirmations:
            if not is_actionable_pending_confirmation(item):
                continue
            if _text(item.get("confirmation_type")) == "method_confirmation":
                continue
            affected = item.get("affected_operations")
            if isinstance(affected, list) and capability_id in {str(entry) for entry in affected}:
                return True
        return False

    def is_tool_blocked_by_confirmation(self, state: AnalysisSessionState, tool_name: str) -> bool:
        cap = registry.capability_for(tool_name)
        if not cap:
            return False
        capability_id = cap.get("capability_id", "")
        category = cap.get("category", "")
        if capability_id in self.NEVER_BLOCK_CAPABILITIES or category in self.SAFE_TOOL_CATEGORIES:
            return False
        return self.is_capability_blocked_by_confirmation(state, capability_id)

    def ensure_confirmation_task(self, state: AnalysisSessionState) -> dict | None:
        raise RuntimeError("Automatic confirmation tasks were retired. Use the current confirmation owner.")

    def ensure_workflow_tasks(self, state: AnalysisSessionState) -> dict:
        return {"created": 0, "task_ids": [], "display_only": True,
                "reason": "legacy_analysis_spec_display_only"}

    def activate_tool_groups(self, registry, intent: TurnIntent, state: AnalysisSessionState, user_input: str) -> set[str]:
        """Fence the former intent and data-signal tool router."""
        raise RuntimeError("Tool routing was retired. Use the current Registry offer and admission.")

    def prompt_context(self, state: AnalysisSessionState) -> str:
        summary = analysis_state_summary(state)
        if not summary:
            return ""
        return "<analysis_state>\n" + summary + "\n</analysis_state>"
