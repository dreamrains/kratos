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






def _try_llm_classify(text: str, session_context: str, *, client=None):
    """Fence callers that captured the old classifier helper."""
    raise RuntimeError("Intent classification was retired. Use the normal AgentLoop request.")
