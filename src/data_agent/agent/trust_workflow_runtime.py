"""Runtime glue for trustworthy analysis workflow integration."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from data_agent.agent.intent import TurnIntent
from data_agent.agent.intent_refinement import refine_intent_with_data
from data_agent.utils.logging import get_logger


logger = get_logger("trust_workflow_runtime")


def refine_turn_intent_with_state(user_input: str, intent: TurnIntent, state: Any) -> TurnIntent:
    """Refine a turn intent using trustworthy state refs without breaking the loop."""

    try:
        scope = getattr(state, "active_scope", None)
        active_dataset = str(scope.get("active_dataset") or "") if isinstance(scope, dict) else ""
        return refine_intent_with_data(
            user_input=user_input,
            intent=intent,
            dataset_contracts=_list_attr(state, "dataset_contracts"),
            route_proposals=_list_attr(state, "route_proposals"),
            active_dataset=active_dataset,
        )
    except Exception as exc:
        logger.warning(
            "Trust workflow intent refinement skipped",
            extra={"extra_data": {"error": str(exc)}},
        )
        return intent




def _workspace_data_identities() -> dict[str, dict]:
    """Current dataset identities from the active workspace, or {} offline."""
    try:
        from data_agent.session.workspace import workspace as workspace_obj

        identities: dict[str, dict] = {}
        for name in (workspace_obj.list_datasets() or {}):
            identity = workspace_obj.get_data_identity(name)
            if isinstance(identity, dict) and identity.get("fingerprint"):
                identities[str(name)] = identity
        return identities
    except Exception:
        return {}


def _split_evidence_by_data_freshness(
    records: list[dict[str, Any]],
    current_identities: dict[str, dict],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split evidence into (fresh, exclusions) by dataset version.

    Only a positive fingerprint mismatch on a dataset that currently exists
    excludes a record; absent datasets, missing bindings, or identity-free
    records stay fresh (cannot judge → stay conservative). Excluded records
    are not deleted — they stop backing hypotheses and the exclusion is
    recorded with both fingerprints for audit (P7-L3/B04).
    """
    fresh: list[dict[str, Any]] = []
    exclusions: list[dict[str, Any]] = []
    for record in records:
        stale: dict[str, Any] | None = None
        bindings = record.get("result_bindings") if isinstance(record, dict) else None
        if isinstance(bindings, list):
            for binding in bindings:
                if not isinstance(binding, dict) or stale:
                    break
                for name, bound in (binding.get("data_identities") or {}).items():
                    current = current_identities.get(str(name))
                    if current is None:
                        continue
                    bound_fingerprint = str((bound or {}).get("fingerprint") or "")
                    current_fingerprint = str(current.get("fingerprint") or "")
                    if bound_fingerprint and bound_fingerprint != current_fingerprint:
                        stale = {
                            "dataset": str(name),
                            "bound_fingerprint": bound_fingerprint,
                            "current_fingerprint": current_fingerprint,
                        }
                        break
        if stale is not None:
            exclusions.append({
                "evidence_id": str(record.get("id") or ""),
                "reason": "data_version_changed",
                **stale,
            })
        else:
            fresh.append(record)
    return fresh, exclusions




def _find_hypothesis_set_ref(
    state: Any,
    dataset: str,
    route: str,
    plan_id: str = "",
) -> dict[str, Any] | None:
    """Reuse only a set bound to the same plan; other plans stay as history."""
    for ref in _list_attr(state, "hypothesis_sets"):
        if str(ref.get("dataset") or "") != dataset:
            continue
        if str(ref.get("route") or "") != route:
            continue
        if str(ref.get("plan_id") or "") != plan_id:
            continue
        return ref
    return None


def _list_attr(state: Any, name: str) -> list[dict[str, Any]]:
    value = getattr(state, name, None)
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]
