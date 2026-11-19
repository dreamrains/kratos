from data_agent.agent.analysis_state import AnalysisSessionState
from data_agent.agent.route_capabilities import build_route_capabilities
from data_agent.agent.trust_view import build_trust_view




def test_method_confirmation_remains_in_internal_state_not_workbench_projection():
    state = AnalysisSessionState(session_id="6ed6b0a043fb_regression", data_state="data_loaded")
    state.active_scope["active_mode"] = "data_loaded"
    state.pending_confirmations = [
        {
            "id": "confirm_roi_method",
            "status": "pending",
            "confirmation_type": "method_confirmation",
            "question": "是否按未来 90 天收入与优惠成本评估省钱卡 ROI？",
            "blocking_reason": "需要先确认评估周期和 ROI 口径。",
        }
    ]

    assert state.pending_confirmations[0]["question"].strip()
    # P6/U02 契约更新：workbench 增加 verified_total/pending_findings 空态字段；
    # 保护语义保留——确认信息不得进入任何投影区，空态无已验证结论。
    workbench = build_trust_view(state)["workbench"]
    assert workbench["verified_conclusions"] == []
    assert workbench["verified_total"] == 0
    assert workbench["pending_findings"] == []
    assert "confirm" not in str(workbench).lower()


def test_unsupported_retention_route_is_exploratory_when_identity_fields_are_missing():
    state = AnalysisSessionState(session_id="retention_route_regression", data_state="data_loaded")
    state.active_scope.update({"active_dataset": "orders", "active_mode": "data_loaded"})
    state.dataset_contracts = [
        {
            "dataset": "orders",
            "field_roles": {"date": ["order_date"], "metrics": ["revenue"]},
        }
    ]
    state.route_proposals = [
        {
            "id": "route_retention",
            "dataset": "orders",
            "direction": "cohort",
            "label": "Retention",
            "evidence_requirements": ["user_id", "event_date"],
        }
    ]

    capabilities = build_route_capabilities(state)

    assert capabilities["executable"] == []
    assert len(capabilities["exploratory"]) == 1
    assert capabilities["exploratory"][0]["support_status"] == "needs_more_data"
    assert capabilities["exploratory"][0]["missing_requirements"] == [
        "user_id",
        "event_date",
    ]


def test_orphan_relationship_flag_does_not_create_an_actionable_confirmation_gate():
    state = AnalysisSessionState(session_id="orphan_relationship_regression", data_state="data_loaded")
    state.active_scope["active_mode"] = "data_loaded"
    state.file_relationships = [
        {
            "relationship_id": "rel_orders_coupon",
            "status": "possibly_linked",
            "requires_confirmation": True,
            "confirmation_type": "file_relationship_confirmation",
        }
    ]

    assert state.file_relationships[0]["relationship_id"] == "rel_orders_coupon"
    workbench = build_trust_view(state)["workbench"]
    assert workbench["verified_conclusions"] == []
    assert workbench["verified_total"] == 0
    assert workbench["pending_findings"] == []


def test_no_file_consulting_state_keeps_a_valid_unverified_workbench_context():
    state = AnalysisSessionState(session_id="no_file_consulting_regression")

    view = build_trust_view(state)

    assert view["status"] == "empty"
    assert view["workbench"]["verified_conclusions"] == []
    assert view["workbench"]["verified_total"] == 0
    assert view["workbench"]["pending_findings"] == []
