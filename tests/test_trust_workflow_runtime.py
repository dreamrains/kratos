from data_agent.agent.analysis_state import AnalysisSessionState
from tests.support.legacy_analysis import trust_workflow_runtime as runtime
from data_agent.agent.hypotheses import hydrate_hypothesis_refs
from data_agent.agent.intent import TurnIntent
from tests.support.legacy_analysis.trust_workflow_runtime import (
    refine_turn_intent_with_state,
)


def _intent(intent_type="intent_negotiation", **overrides):
    values = {
        "intent_type": intent_type,
        "clarity": "vague",
        "data_state": "data_loaded",
        "analysis_stage": "discover",
        "recommended_action": "guide_analysis",
        "execution_readiness": "ready",
        "reason": "test",
        "ambiguities": [],
    }
    values.update(overrides)
    return TurnIntent(**values)


def test_runtime_refines_vague_intent_with_state_routes():
    state = AnalysisSessionState(session_id="runtime_refine_routes")
    state.route_proposals = [
        {"id": "route_trend", "label": "Revenue trend", "direction": "trend"},
        {"id": "route_compare", "label": "Period compare", "direction": "period_compare"},
    ]

    refined = refine_turn_intent_with_state("help me explore this dataset", _intent(), state)

    assert refined.recommended_action == "guide_analysis"
    assert refined.ambiguities[-1]["field"] == "analysis_route"
    assert refined.ambiguities[-1]["routes"] == [
        {"label": "Revenue trend", "direction": "trend"},
        {"label": "Period compare", "direction": "period_compare"},
    ]


def test_runtime_marks_unsupported_retention_request_as_insufficient_data():
    state = AnalysisSessionState(session_id="runtime_refine_retention")
    state.dataset_contracts = [{
        "id": "contract_orders",
        "unsupported_analyses": [
            {"type": "user_level_retention", "reason": "missing user id"},
        ],
    }]
    base = _intent(
        "directed_analysis",
        clarity="clear",
        analysis_stage="execute",
        recommended_action="run_analysis",
    )

    refined = refine_turn_intent_with_state("analyze cohort retention", base, state)

    assert refined.clarity == "clarification_needed"
    assert refined.recommended_action == "request_data"
    assert refined.execution_readiness == "insufficient_data"
    assert refined.ambiguities[-1]["field"] == "unsupported_analysis"


def test_runtime_refinement_falls_back_when_state_refs_are_malformed():
    class MalformedState:
        dataset_contracts = {"not": "a list"}
        route_proposals = {"not": "a list"}

    base = _intent()

    refined = refine_turn_intent_with_state("help me explore", base, MalformedState())

    assert refined is base


# ── P1 (D08 / H10): plan-scoped hypothesis identity ──


# ── P5 (D09 / H11): runtime refresh of hypothesis state ──


# ── P7-L3/B04: data-version change invalidates evidence, hypotheses go stale ──


def _binding_evidence(evidence_id, hypothesis_id, fingerprint, delta=10, dataset="sales"):
    return {
        "id": evidence_id,
        "claim": "Revenue shows a rising trend over time.",
        "result_summary": "revenue rising",
        "dataset": dataset,
        "method": "trend analysis",
        "measurements": [{"metric": "revenue", "delta": delta, "value": 100 + delta}],
        "competing_hypotheses": [{
            "hypothesis_id": hypothesis_id, "relation": "supports",
            "metric": "revenue", "observed": "increased" if delta else "flat",
        }],
        "result_bindings": [{
            "receipt_id": "tr_v1", "tool_call_id": "", "result_sha256": "",
            "data_identities": {dataset: {"fingerprint": fingerprint}},
        }],
    }


def test_b04_freshness_gate_is_pure_and_conservative():
    from tests.support.legacy_analysis.trust_workflow_runtime import _split_evidence_by_data_freshness

    mismatch = _binding_evidence("ev_mismatch", "h1", "fp_v1")
    # 绑定到当前工作区不存在的数据集：无法判定 → 保守保留
    absent_dataset = _binding_evidence("ev_absent", "h1", "fp_x", dataset="archive")
    current = {
        "sales": {"fingerprint": "fp_v2"},
        "orders": {"fingerprint": "fp_o"},
    }

    fresh, exclusions = _split_evidence_by_data_freshness(
        [mismatch, absent_dataset], current,
    )

    assert [record["id"] for record in fresh] == ["ev_absent"], "仅版本确实变化的证据被排除"
    assert exclusions == [{
        "evidence_id": "ev_mismatch",
        "reason": "data_version_changed",
        "dataset": "sales",
        "bound_fingerprint": "fp_v1",
        "current_fingerprint": "fp_v2",
    }]
