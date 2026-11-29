"""Shared confirmation gate rules for analysis recommendations."""

from __future__ import annotations

from typing import Any
import json


OBSOLETE_CONFIRMATION_TYPES = frozenset({
    "file_relationship_confirmation",
    "file_exclusion_confirmation",
    "join_logic_confirmation",
    "method_confirmation",
    "method",
    "method_approval",
    "method_scope_clarification",
})


def is_actionable_pending_confirmation(item: Any) -> bool:
    """Return whether a legacy state record can still block analysis."""
    if not isinstance(item, dict):
        return False
    return (
        _text(item.get("status") or "pending") == "pending"
        and not is_obsolete_confirmation_record(item)
    )


def is_obsolete_confirmation_record(record: Any) -> bool:
    """Return whether a durable runtime record belongs to the retired workflow."""
    if isinstance(record, dict):
        value = record.get
    else:
        value = lambda key, default=None: getattr(record, key, default)

    params = value("resolution_params", {})
    if not isinstance(params, dict) and not hasattr(params, "get"):
        params = {}
    confirmation_type = _text(
        params.get("confirmation_type") or value("confirmation_type", "")
    )
    operation = _text(value("operation", ""))
    resolution_action = _text(
        value("resolution_action", "") or value("action", "")
    )
    state_updates = params.get("state_updates")
    if state_updates is None:
        state_updates = value("state_updates", {})
    state_updates = _state_updates(state_updates)
    has_legacy_state_update = (
        isinstance(state_updates, dict)
        and isinstance(state_updates.get("file_relationship_confirmation"), dict)
    )
    return (
        confirmation_type in OBSOLETE_CONFIRMATION_TYPES
        or operation in OBSOLETE_CONFIRMATION_TYPES
        or resolution_action == "resolve_file_relationship"
        or resolution_action == "confirm_method"
        or "method_confirmation" in state_updates
        # This retired upload bridge mutated data while answering its card.
        # New C19 file_scope cards use a different producer and record-only action.
        # These retired upload bridges and ledger cards mutated or registered
        # business state while answering; their records stay readable as data.
        or _text(value("source", "")) in {
            "host_upload_object.v1", "host_necessary_scope.v1", "host_necessary_scope_amendment.v1"}
        or resolution_action == "bind_uploaded_objects"
        or has_legacy_state_update
    )


def _state_updates(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        if isinstance(parsed, dict):
            return parsed
    return {}


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (int, float, bool)):
        return str(value)
    return ""
