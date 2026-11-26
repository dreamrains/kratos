from __future__ import annotations

from typing import Any


def score_analysis_quality(
    *,
    claims: list[dict[str, Any]] | None = None,
    relationship_uses: list[dict[str, Any]] | None = None,
    dimensions: dict[str, Any] | None = None,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    """Diagnose explicitly checked independent inputs; never authorize publication."""
    claim_items = [item for item in (claims or []) if isinstance(item, dict)]
    relationship_items = [
        item for item in (relationship_uses or []) if isinstance(item, dict)
    ]
    blockers: list[str] = []

    unsupported_claims: list[str] = []
    for index, claim in enumerate(claim_items):
        if claim.get("material") is True and claim.get("supported") is not True:
            claim_key = str(claim.get("claim_key") or f"claim_{index + 1}")
            unsupported_claims.append(claim_key)
            blockers.append(f"unsupported_material_claim:{claim_key}")

    invalid_relationships: list[str] = []
    time_scope_mismatches: list[str] = []
    diagnostic_relationships: list[str] = []
    for index, relationship in enumerate(relationship_items):
        relationship_id = str(
            relationship.get("relationship_id") or f"relationship_{index + 1}"
        )
        used_for_claim = relationship.get("used_for_claim") is True
        validation_status = str(relationship.get("validation_status") or "unknown")
        if not used_for_claim:
            if validation_status != "validated":
                diagnostic_relationships.append(relationship_id)
            continue
        if validation_status != "validated":
            invalid_relationships.append(relationship_id)
            blockers.append(f"invalid_relationship_use:{relationship_id}")
        if relationship.get("time_scope_compatible") is False:
            time_scope_mismatches.append(relationship_id)
            blockers.append(f"relationship_time_scope_mismatch:{relationship_id}")

    reported_dimensions = {
        "evidence_support": {
            "status": "blocked" if unsupported_claims else "pass",
            "material_claim_count": sum(
                claim.get("material") is True for claim in claim_items
            ),
            "unsupported_claims": unsupported_claims,
        },
        "relationship_integrity": {
            "status": (
                "blocked"
                if invalid_relationships or time_scope_mismatches
                else "pass"
            ),
            "invalid_relationships": invalid_relationships,
            "time_scope_mismatches": time_scope_mismatches,
            "diagnostic_only_relationships": diagnostic_relationships,
        },
    }
    if dimensions:
        reported_dimensions.update(
            {
                key: value
                for key, value in dimensions.items()
                if key not in reported_dimensions
            }
        )

    unique_blockers = list(dict.fromkeys(blockers))
    return {
        "status": "failed" if unique_blockers else "checked" if claim_items or relationship_items else "not_evaluated",
        "blockers": unique_blockers,
        "dimensions": reported_dimensions,
        "notes": list(notes or []),
    }



def test_unsupported_material_claim_blocks_delivery_without_magic_total() -> None:
    result = score_analysis_quality(
        claims=[
            {
                "claim_key": "revenue_driver",
                "material": True,
                "supported": False,
            }
        ]
    )

    assert result["status"]=="failed"
    assert result["status"]=="failed"
    assert "unsupported_material_claim:revenue_driver" in result["blockers"]
    assert "total" not in result


def test_invalid_relationship_use_blocks_only_when_used_for_a_claim() -> None:
    diagnostic = {
        "relationship_id": "orders_to_flow",
        "validation_status": "rejected",
        "used_for_claim": False,
    }
    diagnostic_only = score_analysis_quality(relationship_uses=[diagnostic])
    used_for_claim = score_analysis_quality(
        relationship_uses=[{**diagnostic, "used_for_claim": True}]
    )

    assert diagnostic_only["status"]=="checked"
    assert used_for_claim["status"]=="failed"
    assert used_for_claim["status"]=="failed"
    assert "invalid_relationship_use:orders_to_flow" in used_for_claim["blockers"]


def test_time_scope_mismatch_blocks_relationship_based_claim() -> None:
    result = score_analysis_quality(
        relationship_uses=[
            {
                "relationship_id": "orders_to_flow",
                "validation_status": "validated",
                "used_for_claim": True,
                "time_scope_compatible": False,
            }
        ]
    )

    assert result["status"]=="failed"
    assert "relationship_time_scope_mismatch:orders_to_flow" in result["blockers"]


def test_soft_dimension_warning_is_reported_but_does_not_decide_readiness() -> None:
    result = score_analysis_quality(
        claims=[{"claim_key": "trend", "material": True, "supported": True}],
        dimensions={
            "breadth": {
                "status": "warning",
                "note": "Only one plausible alternative explanation was evaluated.",
            }
        },
        notes=["Human review remains appropriate for high-impact decisions."],
    )

    assert result["status"]=="checked"
    assert result["status"]=="checked"
    assert result["dimensions"]["breadth"]["status"] == "warning"
    assert result["notes"]
    assert "total" not in result


def test_custom_dimensions_cannot_overwrite_hard_integrity_diagnostics() -> None:
    result = score_analysis_quality(
        claims=[{"claim_key": "unsupported", "material": True, "supported": False}],
        dimensions={"evidence_support": {"status": "pass"}},
    )

    assert result["dimensions"]["evidence_support"]["status"] == "blocked"
    assert result["status"]=="failed"
