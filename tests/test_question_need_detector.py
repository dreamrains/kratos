import json

from data_agent.agent.analysis_state import AnalysisSessionState
from data_agent.agent.intent import TurnIntent
from data_agent.agent.multi_file_scope import (
    build_analysis_scope_plan,
    build_material_ambiguity_groups,
)
from tests.support.legacy_analysis.question_need_detector import detect_question_need
import pytest


def _intent(intent_type="directed_analysis", **overrides):
    values = {
        "intent_type": intent_type,
        "clarity": "clear",
        "data_state": "data_loaded",
        "analysis_stage": "execute",
        "recommended_action": "run_analysis",
        "execution_readiness": "ready",
        "reason": "test",
        "ambiguities": [],
    }
    values.update(overrides)
    return TurnIntent(**values)


def _state():
    state = AnalysisSessionState(session_id="question_need", data_state="data_loaded")
    state.active_scope["active_dataset"] = "orders"
    state.active_scope["active_mode"] = "data_loaded"
    state.dataset_contracts = [{
        "dataset": "orders",
        "quality": {"status": "ready"},
        "field_roles": {
            "date": ["order_date"],
            "metrics": ["revenue", "orders"],
            "rate_metrics": ["conversion_rate"],
            "dimensions": ["channel"],
        },
    }]
    state.route_proposals = [
        {
            "id": "route_trend",
            "dataset": "orders",
            "direction": "trend",
            "label": "Revenue trend",
            "evidence_requirements": ["order_date", "revenue"],
        },
        {
            "id": "route_compare",
            "dataset": "orders",
            "direction": "period_compare",
            "label": "Period comparison",
            "evidence_requirements": ["order_date", "revenue", "period coverage"],
        },
    ]
    return state


def _duplicate_file_state():
    state = AnalysisSessionState(session_id="duplicate_file_scope", data_state="data_loaded")
    state.data_pool = [
        {
            "file_id": "sales_a",
            "filename": "sales.csv",
            "dataset": "sales_a",
            "status": "loaded",
        },
        {
            "file_id": "sales_b",
            "filename": "sales.csv",
            "dataset": "sales_b",
            "status": "loaded",
        },
    ]
    state.dataset_contracts = [
        {"id": "duc_sales_a", "dataset": "sales_a", "quality_status": "ready"},
        {"id": "duc_sales_b", "dataset": "sales_b", "quality_status": "ready"},
    ]
    return state


def _multiple_duplicate_file_state():
    state = _duplicate_file_state()
    state.data_pool.extend([
        {
            "file_id": "cost_a",
            "filename": "cost.csv",
            "dataset": "cost_a",
            "status": "loaded",
        },
        {
            "file_id": "cost_b",
            "filename": "cost.csv",
            "dataset": "cost_b",
            "status": "loaded",
        },
    ])
    state.dataset_contracts.extend([
        {"id": "duc_cost_a", "dataset": "cost_a", "quality_status": "ready"},
        {"id": "duc_cost_b", "dataset": "cost_b", "quality_status": "ready"},
    ])
    return state


def _ordered_same_filename_state(count):
    state = AnalysisSessionState(session_id="ordered_scope_candidates", data_state="data_loaded")
    state.data_pool = [
        {
            "file_id": f"sales_{index}",
            "filename": "sales.csv",
            "dataset": f"sales_{index}",
            "status": "loaded",
        }
        for index in range(1, count + 1)
    ]
    state.dataset_contracts = [
        {"id": f"duc_sales_{index}", "dataset": f"sales_{index}", "quality_status": "ready"}
        for index in range(1, count + 1)
    ]
    return state


def _positioned_sales_state(total_count, sales_positions):
    state = AnalysisSessionState(session_id="positioned_scope_candidates", data_state="data_loaded")
    state.data_pool = []
    state.dataset_contracts = []
    for position in range(1, total_count + 1):
        is_sales = position in sales_positions
        file_id = f"sales_{position}" if is_sales else f"other_{position}"
        dataset = file_id
        state.data_pool.append({
            "file_id": file_id,
            "filename": "sales.csv" if is_sales else f"other_{position}.csv",
            "dataset": dataset,
            "status": "loaded",
        })
        state.dataset_contracts.append({
            "id": f"duc_{dataset}",
            "dataset": dataset,
            "quality_status": "ready",
        })
    return state


def test_vague_goal_with_multiple_routes_requires_route_question():
    gate = detect_question_need(
        "please analyze this dataset",
        _intent("intent_negotiation", clarity="vague", analysis_stage="discover", recommended_action="guide_analysis"),
        _state(),
    )

    assert gate["status"] == "hard_question"
    assert gate["question_type"] == "route_selection"
    assert gate["blocking_surfaces"] == ["direct_recommendation", "analysis_execution", "report_generation"]
    assert [option["value"] for option in gate["options"]] == ["trend", "period_compare"]


def test_source_bound_result_does_not_become_a_technical_route_question():
    request = "请评估实验的净贡献及成本，并说明还缺什么证据。"
    vague = _intent(
        "intent_negotiation", clarity="vague", analysis_stage="discover",
        recommended_action="guide_analysis",
        requested_outputs=[{"exact_span": "评估实验的净贡献及成本", "kind": "result"}],
    )
    assert detect_question_need(request, vague, _state())["question_type"] != "route_selection"

    vague.requested_outputs = [{"exact_span": "别的请求", "kind": "result"}]
    assert detect_question_need(request, vague, _state())["question_type"] == "route_selection"
    vague.requested_outputs = [{"exact_span": "说明还缺什么证据", "kind": "presentation"}]
    assert detect_question_need(request, vague, _state())["question_type"] == "route_selection"


def test_duplicate_material_file_reference_requires_scope_selection_first():
    gate = detect_question_need("analyze sales.csv", _intent(), _duplicate_file_state())

    assert gate["status"] == "hard_question"
    assert gate["question_type"] == "file_scope_selection"
    assert "multiple" in gate["reason"].lower()
    assert "file" in gate["question"].lower()
    assert gate["blocking_surfaces"] == [
        "direct_recommendation",
        "analysis_execution",
        "report_generation",
    ]
    assert [option["value"] for option in gate["options"]] == ["sales_a", "sales_b"]
    assert [option["label"] for option in gate["options"]] == [
        "sales.csv [sales_a]",
        "sales.csv [sales_b]",
    ]
    assert all(option["description"] for option in gate["options"])
    assert gate["state_updates"] == {"stage": "scope"}
    assert gate["metadata"] == {"file_ids": ["sales_a", "sales_b"]}


def test_same_source_loaded_alias_does_not_create_file_scope_ambiguity():
    state = _duplicate_file_state()
    for profile in state.data_pool:
        profile["source_fingerprint"] = "sha256:same-physical-upload"
        profile["source_path"] = r"D:\sessions\uploads\one\sales.csv"
    state.route_proposals = [{
        "id": "route_trend",
        "dataset": "sales_b",
        "direction": "trend",
        "label": "Sales trend",
    }]
    state.active_scope["active_dataset"] = "sales_b"
    state.dataset_contracts[1]["field_roles"] = {
        "date": ["sale_date"],
        "metrics": ["revenue"],
    }

    gate = detect_question_need(
        "analyze sales.csv using competing hypotheses",
        _intent(),
        state,
    )

    assert gate["question_type"] != "file_scope_selection"


def test_explicit_unique_file_id_skips_scope_gate_and_continues_detection():
    state = _duplicate_file_state()
    state.route_proposals = [
        {
            "id": "route_trend",
            "dataset": "sales_b",
            "direction": "trend",
            "label": "Sales trend",
        }
    ]
    state.active_scope["active_dataset"] = "sales_b"
    state.dataset_contracts[1]["field_roles"] = {
        "date": ["sale_date"],
        "metrics": ["revenue", "orders"],
    }

    gate = detect_question_need(
        "analyze sales.csv using sales_b trend",
        _intent(),
        state,
    )

    assert gate["question_type"] == "metric_scope"
    assert gate["question_type"] != "file_scope_selection"


def test_multiple_ambiguous_alias_groups_are_confirmed_one_at_a_time():
    state = _multiple_duplicate_file_state()

    first = detect_question_need(
        "compare sales.csv with cost.csv",
        _intent(),
        state,
    )
    second = detect_question_need(
        "compare sales.csv using sales_b with cost.csv",
        _intent(),
        state,
    )

    assert first["question_type"] == "file_scope_selection"
    assert [option["value"] for option in first["options"]] == ["sales_a", "sales_b"]
    assert first["metadata"] == {"file_ids": ["sales_a", "sales_b"]}
    assert "sales.csv" in first["question"]
    assert second["question_type"] == "file_scope_selection"
    assert [option["value"] for option in second["options"]] == ["cost_a", "cost_b"]
    assert second["metadata"] == {"file_ids": ["cost_a", "cost_b"]}
    assert "cost.csv" in second["question"]


def test_scope_group_deduplicates_aliases_from_the_same_file():
    state = AnalysisSessionState(session_id="normalized_alias_group", data_state="data_loaded")
    state.data_pool = [
        {
            "file_id": "sales_a",
            "filename": "sales.csv",
            "dataset": "Sales",
            "status": "loaded",
        },
        {
            "file_id": "sales_b",
            "filename": "cost.csv",
            "dataset": "Sales",
            "status": "loaded",
        },
    ]
    state.dataset_contracts = [
        {"id": "duc_sales", "dataset": "Sales", "quality_status": "ready"},
    ]

    gate = detect_question_need("analyze sales", _intent(), state)

    assert [option["value"] for option in gate["options"]] == ["sales_a", "sales_b"]
    assert gate["metadata"] == {"file_ids": ["sales_a", "sales_b"]}


def test_scope_group_falls_back_to_shared_dataset_when_filenames_are_empty():
    state = AnalysisSessionState(session_id="dataset_alias_group", data_state="data_loaded")
    state.data_pool = [
        {
            "file_id": "shared_a",
            "filename": "",
            "dataset": "shared",
            "status": "loaded",
        },
        {
            "file_id": "shared_b",
            "filename": "",
            "dataset": "shared",
            "status": "loaded",
        },
    ]
    state.dataset_contracts = [
        {"id": "duc_shared", "dataset": "shared", "quality_status": "ready"},
    ]

    gate = detect_question_need("analyze shared", _intent(), state)

    assert [option["value"] for option in gate["options"]] == ["shared_a", "shared_b"]
    assert [option["label"] for option in gate["options"]] == [
        "shared [shared_a]",
        "shared [shared_b]",
    ]
    assert "shared" in gate["question"]


def test_chinese_dataset_substring_does_not_create_scope_gate():
    state = AnalysisSessionState(session_id="chinese_detector_boundary", data_state="data_loaded")
    state.data_pool = [
        {"file_id": "sales_a", "filename": "a.csv", "dataset": "销售", "status": "loaded"},
        {"file_id": "sales_b", "filename": "b.csv", "dataset": "销售", "status": "loaded"},
    ]
    state.dataset_contracts = [
        {"id": "duc_sales", "dataset": "销售", "quality_status": "ready"},
    ]

    false_match = detect_question_need("分析销售额趋势", _intent(), state)
    quoted_match = detect_question_need("分析“销售”趋势", _intent(), state)

    assert false_match["status"] == "clear"
    assert quoted_match["question_type"] == "file_scope_selection"


def test_six_material_candidates_are_all_present_in_scope_question():
    state = AnalysisSessionState(session_id="six_scope_candidates", data_state="data_loaded")
    state.data_pool = [
        {
            "file_id": f"sales_{index}",
            "filename": "sales.csv",
            "dataset": f"sales_{index}",
            "status": "loaded",
        }
        for index in range(6)
    ]
    state.dataset_contracts = [
        {"id": f"duc_sales_{index}", "dataset": f"sales_{index}", "quality_status": "ready"}
        for index in range(6)
    ]

    gate = detect_question_need("analyze sales.csv", _intent(), state)

    assert [option["value"] for option in gate["options"]] == [
        f"sales_{index}" for index in range(6)
    ]


def test_excessive_material_candidates_use_bounded_free_text_question():
    state = AnalysisSessionState(session_id="many_scope_candidates", data_state="data_loaded")
    state.data_pool = [
        {
            "file_id": f"sales_{index}",
            "filename": "sales.csv",
            "dataset": f"sales_{index}",
            "status": "loaded",
        }
        for index in range(21)
    ]
    state.dataset_contracts = [
        {"id": f"duc_sales_{index}", "dataset": f"sales_{index}", "quality_status": "ready"}
        for index in range(21)
    ]

    gate = detect_question_need("analyze sales.csv", _intent(), state)

    assert gate["question_type"] == "file_scope_selection"
    assert gate["options"] == []
    assert "21" in gate["question"]
    assert "第 N 个文件" in gate["question"]
    assert gate["metadata"]["candidate_count"] == 21
    assert len(gate["metadata"]["candidate_sample"]) == 5
    assert "file_ids" not in gate["metadata"]


def test_large_scope_question_uses_global_upload_ordinals_not_group_positions():
    state = _positioned_sales_state(22, set(range(2, 23)))

    gate = detect_question_need("analyze sales.csv", _intent(), state)
    resolved = detect_question_need(
        "analyze sales.csv using 第 22 个文件",
        _intent(),
        state,
    )

    assert "全局上传顺序" in gate["question"]
    assert "2-22" in gate["question"]
    assert "1-21" not in gate["question"]
    assert gate["metadata"]["sample_ordinals"] == [2, 3, 4, 5, 6]
    assert resolved["status"] == "clear"


def test_large_scope_question_compresses_non_contiguous_global_ordinals():
    sales_positions = set(range(1, 26)) - {1, 3, 9}
    state = _positioned_sales_state(25, sales_positions)

    gate = detect_question_need("analyze sales.csv", _intent(), state)
    selected = detect_question_need(
        "analyze sales.csv using 第 25 个文件",
        _intent(),
        state,
    )
    unrelated = detect_question_need(
        "analyze sales.csv using 第 3 个文件",
        _intent(),
        state,
    )
    out_of_range = detect_question_need(
        "analyze sales.csv using 第 26 个文件",
        _intent(),
        state,
    )

    assert "2、4-8、10-25" in gate["question"]
    assert selected["status"] == "clear"
    assert unrelated["question_type"] == "file_scope_selection"
    assert out_of_range["question_type"] == "file_scope_selection"


def test_sparse_global_ordinals_use_honest_bounded_fallback_text():
    sales_positions = set(range(2, 101, 2))
    state = _positioned_sales_state(100, sales_positions)

    gate = detect_question_need("analyze sales.csv", _intent(), state)

    assert "2-100" in gate["question"]
    assert "并非区间内每个序号都属于本组" in gate["question"]
    assert "2、4、6、8、10" in gate["question"]
    assert len(gate["question"]) < 300


@pytest.mark.parametrize("reference", ["第 1 个文件", "第21个文件", "file 21"])
def test_upload_order_reference_resolves_large_ambiguity_group(reference):
    state = _ordered_same_filename_state(21)
    goal = f"analyze sales.csv using {reference}"

    gate = detect_question_need(goal, _intent(), state)

    assert gate["status"] == "clear"
    plan = build_analysis_scope_plan(state, goal)
    assert plan["decision_files"] == []
    assert build_material_ambiguity_groups(state, goal) == []


@pytest.mark.parametrize("reference", ["第 22 个文件", "21", "第1个文件和第2个文件"])
def test_invalid_or_ambiguous_upload_order_reference_does_not_resolve_group(reference):
    state = _ordered_same_filename_state(21)

    gate = detect_question_need(
        f"analyze sales.csv using {reference}",
        _intent(),
        state,
    )

    assert gate["question_type"] == "file_scope_selection"
    assert gate["metadata"]["candidate_count"] == 21


def test_upload_order_reference_only_resolves_its_own_ambiguity_group():
    state = _ordered_same_filename_state(21)
    state.data_pool.extend([
        {"file_id": "cost_a", "filename": "cost.csv", "dataset": "cost_a", "status": "loaded"},
        {"file_id": "cost_b", "filename": "cost.csv", "dataset": "cost_b", "status": "loaded"},
    ])
    state.dataset_contracts.extend([
        {"id": "duc_cost_a", "dataset": "cost_a", "quality_status": "ready"},
        {"id": "duc_cost_b", "dataset": "cost_b", "quality_status": "ready"},
    ])

    gate = detect_question_need(
        "compare sales.csv using 第 21 个文件 with cost.csv",
        _intent(),
        state,
    )

    assert [option["value"] for option in gate["options"]] == ["cost_a", "cost_b"]


def test_conflicting_scope_options_include_stable_file_identity():
    state = AnalysisSessionState(session_id="scope_display_identity", data_state="data_loaded")
    state.data_pool = [
        {"file_id": "sales_a", "filename": "sales.csv", "dataset": "sales", "status": "loaded"},
        {"file_id": "sales_b", "filename": "sales.csv", "dataset": "sales", "status": "loaded"},
    ]
    state.dataset_contracts = [
        {"id": "duc_sales", "dataset": "sales", "quality_status": "ready"},
    ]

    gate = detect_question_need("analyze sales.csv", _intent(), state)

    assert [option["value"] for option in gate["options"]] == ["sales_a", "sales_b"]
    assert len({option["label"] for option in gate["options"]}) == 2
    assert len({option["description"] for option in gate["options"]}) == 2
    assert all(option["value"] in option["label"] for option in gate["options"])
    assert all(option["value"] in option["description"] for option in gate["options"])


def test_metric_ambiguity_requires_metric_scope_question():
    state = _state()

    gate = detect_question_need("analyze performance trend", _intent(), state)

    assert gate["status"] == "hard_question"
    assert gate["question_type"] == "metric_scope"
    assert [option["value"] for option in gate["options"]] == ["revenue", "orders", "conversion_rate"]


def test_period_comparison_requires_time_window_question_when_missing_window():
    state = _state()

    gate = detect_question_need("compare revenue", _intent(), state)

    assert gate["status"] == "hard_question"
    assert gate["question_type"] == "time_window"
    assert "period" in gate["reason"].lower()


def test_p08_high_risk_keywords_alone_do_not_gate():
    """P08-01/Q07 契约更新：原断言预测类关键词触发 method_confirmation 硬门；
    新原则下方法/预测关键词本身不构成确认理由。"""
    gate = detect_question_need("predict next month revenue", _intent(), _state())

    assert gate["status"] == "clear"
    assert gate.get("question_type") != "method_confirmation"


def test_p08_removed_method_gate_applies_to_changed_requests_too():
    state = _state()
    state.analysis_spec = {
        "id": "spec_forecast_revenue",
        "goal": "predict next month revenue",
        "playbook_id": "forecast_decision_simulation",
        "confirmation_policy": {"requires_confirmation": True},
    }

    matching = detect_question_need("predict next month revenue", _intent(), state)
    changed = detect_question_need("predict next quarter profit", _intent(), state)

    # 方法审批门已移除：匹配与变更请求都不再因方法类别被拦
    assert matching["status"] == "clear"
    assert changed.get("question_type") != "method_confirmation"


def test_consulting_and_knowledge_questions_do_not_block():
    state = _state()

    gate = detect_question_need("what is cohort analysis", _intent("knowledge_qa", recommended_action="answer_directly"), state)

    assert gate["status"] == "clear"
    assert gate["blocking_surfaces"] == []


def test_clear_metric_and_route_do_not_ask_unnecessarily():
    gate = detect_question_need("show revenue trend by date", _intent(), _state())

    assert gate["status"] == "clear"
    assert gate["question_type"] == ""


def test_cleaning_risk_on_required_field_requires_data_quality_question():
    state = _state()
    state.cleaning_logs = [{
        "dataset": "orders",
        "decisions": [
            {"column": "order_date", "decision_type": "needs_confirmation"},
        ],
    }]

    gate = detect_question_need("show revenue trend", _intent(), state)

    assert gate["status"] == "hard_question"
    assert gate["question_type"] == "data_quality_confirmation"
    assert gate["risk_fields"] == ["order_date"]


@pytest.mark.parametrize("confirmation_type", [
    "file_relationship_confirmation",
    "file_exclusion_confirmation",
    "join_logic_confirmation",
])
def test_relationship_diagnostics_do_not_trigger_questions(confirmation_type):
    state = _state()
    state.file_relationships = [{
        "relationship_id": "rel_orders_history",
        "status": "possibly_linked",
        "requires_confirmation": True,
        "confirmation_type": confirmation_type,
        "new_files": ["orders_latest.csv"],
        "existing_files": ["orders_history.csv"],
        "uncertainties": ["Shared IDs exist but business theme evidence is unclear."],
    }]

    gate = detect_question_need("show revenue trend by date", _intent(), state)

    assert gate["status"] == "clear"


# Decision 96: actual compact producer records must cross every host entry.
from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize("interface", ["detector", "analysis_entry", "route_capabilities"])
@pytest.mark.parametrize("fault", ["current", "changed_source", "other_session", "missing_original", "tampered_original", "no_original_binding", "revoked_permission", "inline_self_report", "dataset_self_report"])
def test_actual_cleaning_producer_current_original_boundary(engine, monkeypatch, interface, fault):
    from pathlib import Path
    from copy import deepcopy
    from contextlib import nullcontext
    import json
    from data_agent.tools.data_io import _record_trust_workflow
    from tests.support.legacy_analysis.analysis_entry import decide_analysis_entry
    from data_agent.agent.route_capabilities import build_route_capabilities
    loop, cfg = engine
    state = loop.context.analysis_state
    ws = loop.context.workspace
    state.set_active_dataset("orders")
    state.active_scope["active_mode"] = "data_loaded"
    _record_trust_workflow(session_id=loop.session_id, state=state, dataset="orders", df=ws.get("orders"),
        applied=[], needs_confirm=[{"column":"amount", "action":"ambiguous_numeric", "requires_confirmation":True,
        "reason":"The amount scale needs a business choice."}], quality={"quality_score":90},
        interpretation_data={"columns_classified":{"time_columns":["day"], "key_metrics":["amount"]}}, detail_path="")
    log = state.cleaning_logs[0]
    denied = None
    if fault == "changed_source":
        ws.add("orders", ws.get("orders").assign(amount=999))
    elif fault == "other_session":
        original = Path(log["artifact_path"])
        denied = cfg.sessions_resolved / "foreign_owner" / "tool_outputs" / "cleaning.json"
        denied.parent.mkdir(parents=True)
        denied.write_bytes(original.read_bytes())
        log["artifact_path"] = str(denied)
    elif fault == "missing_original":
        log["artifact_path"] = str(cfg.sessions_resolved / loop.session_id / "tool_outputs" / "missing.json")
    elif fault == "tampered_original":
        original = Path(log["artifact_path"])
        payload = json.loads(original.read_text(encoding="utf-8"))
        payload["decisions"] = []
        original.write_text(json.dumps(payload), encoding="utf-8")
    elif fault == "no_original_binding":
        for refs in [state.dataset_contracts, state.route_proposals, state.cleaning_logs]:
            for ref in refs: ref.pop("source_binding", None)
    if fault == "inline_self_report":
        for name in ["dataset_contracts", "route_proposals", "cleaning_logs"]:
            setattr(state, name, [json.loads(Path(ref["artifact_path"]).read_text(encoding="utf-8"))
                                 for ref in getattr(state, name)])
    if fault == "dataset_self_report":
        log["dataset"] = "another_object"
    before = deepcopy(state.to_dict())
    originals = {Path(ref["artifact_path"]):Path(ref["artifact_path"]).read_bytes()
        for refs in [state.dataset_contracts, state.route_proposals, state.cleaning_logs]
        for ref in refs if ref.get("artifact_path") and Path(ref["artifact_path"]).is_file()}
    reads = []
    old_text, old_bytes = Path.read_text, Path.read_bytes
    def observed_text(p, *args, **kwargs):
        if denied is not None and p.resolve() == denied.resolve(): reads.append(str(p))
        return old_text(p, *args, **kwargs)
    def observed_bytes(p, *args, **kwargs):
        if denied is not None and p.resolve() == denied.resolve(): reads.append(str(p))
        return old_bytes(p, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", observed_text)
    monkeypatch.setattr(Path, "read_bytes", observed_bytes)
    boundary = loop.context.planning_workspace_scope(["other"]) if fault == "revoked_permission" else nullcontext()
    with boundary:
        if interface == "detector":
            result = detect_question_need("Analyze the amount trend.", _intent(), state)
            risks = result.get("risk_fields", [])
        elif interface == "analysis_entry":
            result = decide_analysis_entry("Analyze the amount trend.", _intent(), state)
            risks = result.get("risk_fields", [])
        else:
            result = build_route_capabilities(state)
            risks = result.get("confirmation_gate", {}).get("risk_fields", [])
    assert not reads, "Foreign-session original was read before authorization."
    assert state.to_dict() == before
    assert all(old_bytes(path) == raw for path, raw in originals.items())
    if fault == "current":
        assert risks == ["amount"], "The real compact producer's material decision was omitted."
    else:
        assert risks == [], "Old, unowned or unverified fields cannot become a current business question."
        if interface == "detector": assert result["status"] == "unassessed", result
        elif interface == "analysis_entry": assert result["decision"] == "blocked", result
        else: assert result["executable"] == [] and result.get("evidence_status") == "unassessed", result
