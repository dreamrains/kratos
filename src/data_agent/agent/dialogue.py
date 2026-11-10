"""Scope selection for a first request and for an existing conversation."""
from dataclasses import dataclass

from .intent import (
    _ANALYSIS_CONSULT_KEYWORDS,
    _CONSULT_QUESTION_PREFIXES,
    _DATA_REQUIREMENT_KEYWORDS,
    _EXECUTION_REQUEST_MARKERS,
    _KNOWLEDGE_QA_PREFIXES,
    _is_pure_chat,
    has_loadable_data_reference,
)
from .request_language import keyword_group_state


_DATA_CONTEXT = (
    "这份数据", "这张表", "这批数据", "当前", "同一数据", "已上传", "项目里",
    "this dataset", "this file", "current", "uploaded", "our data",
)
_CONSULTATION_SIGNALS = ("咨询", "方案", "概念", "原理", "consult", "concept")
_CONSULTATION_FOLLOWUP = ("刚才", "你说的", "上一轮", "上面", "前面", "上次", "previous", "above")
_CONTINUATION = _CONSULTATION_FOLLOWUP + ("继续", "continue", "这个结果", "这个结论", "this result")


@dataclass(frozen=True)
class ConsultationScope:
    previous_question: str = ""
    previous_answer: str = ""
    previous_answer_ref: dict | None = None


def _asks_for_explanation(text):
    return (_is_pure_chat(text)
            or text.startswith(_KNOWLEDGE_QA_PREFIXES + _CONSULT_QUESTION_PREFIXES)
            or text.endswith(("?", "？"))
            or keyword_group_state(text, _CONSULTATION_SIGNALS + _ANALYSIS_CONSULT_KEYWORDS
                                   + _DATA_REQUIREMENT_KEYWORDS) == "affirmative")


def opening_scope(text):
    """Consider an isolated response for a new conversation."""
    if _asks_for_explanation(text) and keyword_group_state(text, _CONTINUATION) == "absent":
        return ConsultationScope()
    return None


def conversation_scope(loop, text):
    """A later message can start a separate question or refer to a saved reply."""
    context = keyword_group_state(text, _CONTINUATION)
    if not _asks_for_explanation(text):
        return None
    if context == "absent":
        return ConsultationScope()
    if context != "affirmative" or keyword_group_state(text, _CONSULTATION_FOLLOWUP) != "affirmative":
        return None

    # Only the exact immediately preceding, accepted consultation may be
    # supplied here. Current analysis, ambiguous targets and missing originals
    # go through the ordinary conversation owner.
    from .publication.runtime import read_answer
    from .publication.turns import current_request_root
    from data_agent.session.history import load_canonical_history

    try:
        history = load_canonical_history(loop.session_id)
        root = current_request_root(loop.context.analysis_state, history.messages)
        if root is None or root.get("consultation_only") is not True:
            return None
        current = []
        for message in reversed(history.messages):
            if message.get("role") == "user" and message.get("request_id"):
                break
            if message.get("role") == "assistant" and message.get("answer_ref"):
                current.append(message)
        if len(current) != 1:
            return None
        accepted = read_answer(loop.session_id, current[0]["answer_ref"])
        snapshot = accepted["source_snapshot"]
        if (accepted["audit_status"] != "reviewed"
                or snapshot["mode"] != "consultation" or snapshot["uses_result_context"]
                or snapshot["data_identities"] or snapshot["claims"] or snapshot["artifacts"]
                or accepted["body"] != current[0].get("content")
                or not any(row["requirement_id"] == root["id"] and row["status"] == "answered"
                           for row in accepted["requirement_outcomes"])):
            return None
    except (ValueError, OSError, KeyError, TypeError):
        return None
    return ConsultationScope(root["original_text"], accepted["body"],dict(current[0]["answer_ref"]))


def consultation_scope(loop, question, *, has_uploads):
    """Select an input scope for the model, without granting execution."""
    text = question.casefold().strip()
    if (not text or has_uploads or loop._was_last_turn_interrupted() or has_loadable_data_reference(text)
            or keyword_group_state(text, _DATA_CONTEXT) != "absent"
            or keyword_group_state(text, _EXECUTION_REQUEST_MARKERS) in {"affirmative", "ambiguous"}
            or any(loop._is_actionable_pending_confirmation(card)
                   for card in loop.context.analysis_state.pending_confirmations)):
        return None
    if loop.messages:
        return conversation_scope(loop, text)
    return opening_scope(text)
