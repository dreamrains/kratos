"""Historical intent metadata and explicit classification replay."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

IntentType = Literal[
    "simple_response",
    "knowledge_qa",
    "analysis_consultation",
    "result_followup",
    "intent_negotiation",
    "data_requirement",
    "data_operation",
    "directed_analysis",
    "comprehensive_report",
]
Clarity = Literal["clear", "vague", "clarification_needed"]
DataState = Literal["no_data", "data_loaded", "insufficient_data", "unknown"]
ExecutionReadiness = Literal["ready", "pending_load", "missing_data", "insufficient_data"]
AnalysisStage = Literal["discover", "scope", "plan", "execute", "report", "follow_up"]
RecommendedAction = Literal[
    "answer_directly",
    "ask_question",
    "guide_analysis",
    "request_data",
    "load_then_analyze",
    "execute_operation",
    "run_analysis",
    "synthesize_analysis",
]


@dataclass
class TurnIntent:
    intent_type: IntentType
    clarity: Clarity
    data_state: DataState
    analysis_stage: AnalysisStage
    recommended_action: RecommendedAction
    execution_readiness: ExecutionReadiness = "missing_data"
    reason: str = ""
    ambiguities: list[dict] = field(default_factory=list)
    continuation_of_plan_id: str = ""
    requested_outputs: list[dict] = field(default_factory=list)
    upload_bindings: list[dict] = field(default_factory=list)
    measurement_mappings: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# Historical metadata labels.

_LEGACY_INTENT_MAP: dict[str, IntentType] = {
    "chat": "simple_response",
    "operation": "data_operation",
    "analysis_guidance": "analysis_consultation",
    "data_requirement": "data_requirement",
    "direct_analysis": "directed_analysis",
    "report": "comprehensive_report",
}

_PROMPT_LEVEL_MAP: dict[IntentType, str] = {
    "simple_response": "conversation",
    "knowledge_qa": "conversation",
    "analysis_consultation": "conversation",
    "result_followup": "conversation",
    "intent_negotiation": "guidance",
    "data_requirement": "guidance",
    "data_operation": "quick",
    "directed_analysis": "analysis",
    "comprehensive_report": "analysis",
}


def infer_data_state(session_context: str = "") -> DataState:
    if session_context and ("rows" in session_context or "columns:" in session_context):
        return "data_loaded"
    return "no_data"


def plan_turn_intent(
    user_input: str,
    session_context: str = "",
    *,
    llm_client=None,
    current_plan_id: str = "",
    enrich_requested_outputs: bool = False,
) -> TurnIntent:
    """Fence callers of the former runtime entry point."""
    raise RuntimeError("Intent classification was retired. Use the normal AgentLoop request.")


def _stage_for(intent_type: str, data_state: str, readiness: str | None = None) -> str:
    readiness = readiness or ("ready" if data_state == "data_loaded" else "missing_data")
    if intent_type in ("simple_response", "knowledge_qa", "analysis_consultation", "result_followup"):
        return "follow_up"
    if intent_type in ("intent_negotiation", "data_requirement"):
        return "scope" if data_state == "no_data" else "discover"
    if intent_type == "data_operation":
        return "execute"
    if intent_type == "directed_analysis":
        return "execute" if readiness == "ready" else "scope"
    if intent_type == "comprehensive_report":
        return "report" if readiness == "ready" else "scope"
    return "discover"


def _action_for(intent_type: str, data_state: str, readiness: str | None = None) -> str:
    readiness = readiness or ("ready" if data_state == "data_loaded" else "missing_data")
    if intent_type in ("simple_response", "knowledge_qa", "analysis_consultation", "result_followup"):
        return "answer_directly"
    if intent_type in ("intent_negotiation",):
        return "guide_analysis"
    if intent_type == "data_requirement":
        return "request_data"
    if intent_type == "data_operation":
        return "execute_operation"
    if intent_type == "directed_analysis":
        if readiness == "ready":
            return "run_analysis"
        if readiness == "pending_load":
            return "load_then_analyze"
        return "request_data"
    if intent_type == "comprehensive_report":
        if readiness == "ready":
            return "synthesize_analysis"
        if readiness == "pending_load":
            return "load_then_analyze"
        return "request_data"
    return "guide_analysis"


def _try_llm_classify(text: str, session_context: str, *, client=None) -> tuple[str, list, str] | None:
    try:
        from data_agent.agent.llm_intent import classify_intent_llm
        result = classify_intent_llm(text, session_context, client=client)
        if result is None:
            return None
        return (
            result["intent_type"], result.get("ambiguities", []),
            str(result.get("continuation_of_plan_id") or ""),
            result.get("requested_outputs", []),
            result.get("upload_bindings", []), result.get("measurement_mappings", []),
        )
    except Exception as exc:
        from data_agent.llm.client import AuxiliaryRequestError
        if isinstance(exc, AuxiliaryRequestError) or getattr(client, "manages_request_timeout", False) is True:
            raise
        return None
