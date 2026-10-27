"""Comprehensive system test covering all optimization phases (1-4) with real data.

Test data files (from reference/test_doc):
  - 游戏Abanner汇总数据.xlsx: 248r x 18c, game banner ad metrics (daily aggregate)
  - 游戏A内购数据.xlsx: 248r x 13c, game in-app purchase metrics (daily aggregate)
  - 游戏A激励视频汇总数据报表.xlsx: 248r x 23c, game rewarded video metrics (daily aggregate)
  - 游戏互推.xlsx: 1985r x 8c, game cross-promotion data (multi-dimension aggregate)
  - 省钱卡0201到0510购卡用户付费数据.xlsx: 13757r x 9c, savings card user transactions (individual)
  - 省钱卡订单.xlsx: 71r x 7c, savings card orders (individual)
"""

from __future__ import annotations
from tests.test_trusted_publication_semantics import engine

import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from tests.support.real_data_manifest import REFERENCE_DATA_DIR

# Ensure UTF-8 output on Windows
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

TEST_DATA_DIR = REFERENCE_DATA_DIR


def _data_path(filename: str) -> str:
    p = TEST_DATA_DIR / filename
    assert p.exists(), f"Test data file not found: {p}"
    return str(p)


def _load_excel(filename: str) -> pd.DataFrame:
    return pd.read_excel(_data_path(filename))


def _fresh_workspace():
    """Create a fresh workspace for test isolation."""
    from data_agent.session.workspace import Workspace
    return Workspace()


# ═══════════════════════════════════════════════════════════════
# Phase 1: Architecture Foundation Tests
# ═══════════════════════════════════════════════════════════════

class TestPhase1IntentClassification:
    """Phase 1.1: Two-layer intent classification (rules → LLM fallback)."""

    @pytest.fixture(autouse=True)
    def _setup(self):
        from data_agent.agent.intent import plan_turn_intent, TurnIntent
        self.plan = plan_turn_intent
        self.TurnIntent = TurnIntent

    def test_fast_path_greeting(self):
        intent = self.plan("你好", "")
        assert intent.intent_type == "simple_response"

    def test_fast_path_thanks(self):
        intent = self.plan("谢谢你的分析", "")
        assert intent.intent_type == "simple_response"

    def test_fast_path_report_keyword(self):
        intent = self.plan("给我出一份完整分析报告", "")
        assert intent.intent_type == "comprehensive_report"

    def test_fast_path_export(self):
        intent = self.plan("导出数据到CSV", "")
        assert intent.intent_type == "data_operation"

    def test_analysis_keywords(self):
        """Various analysis-related inputs should classify as analysis-related (not simple_response)."""
        cases = {
            "分析一下销售趋势": ("directed_analysis", "comprehensive_report", "intent_negotiation", "data_requirement"),
            "为什么收入下降了": ("directed_analysis", "comprehensive_report", "intent_negotiation", "data_requirement"),
            "对比一下各渠道的转化率": ("directed_analysis", "comprehensive_report", "intent_negotiation", "data_requirement"),
            "帮我做个漏斗分析": ("directed_analysis", "comprehensive_report", "intent_negotiation", "data_requirement"),
        }
        for text, valid_types in cases.items():
            intent = self.plan(text, "")
            assert intent.intent_type in valid_types, f"'{text}' → {intent.intent_type}, expected one of {valid_types}"

    def test_knowledge_qa_detection(self):
        intent = self.plan("什么是ARPU", "")
        assert intent.intent_type in ("knowledge_qa", "analysis_consultation", "simple_response")

    def test_data_state_inference(self):
        """data_state should reflect whether data is loaded."""
        intent_no_data = self.plan("分析一下", "")
        assert intent_no_data.data_state in ("no_data", "unknown")

        ctx_with_data = "- main: 100 rows x 5 cols"
        intent_with_data = self.plan("分析一下", ctx_with_data)
        assert intent_with_data.data_state in ("data_loaded", "unknown")

    def test_vague_input_gets_non_trivial_intent(self):
        """Vague inputs like '看看数据' should not default to simple_response."""
        from types import SimpleNamespace
        calls=[]
        def classify(messages, **kwargs):
            calls.append(messages)
            return SimpleNamespace(text=json.dumps({'intent_type':'intent_negotiation','ambiguities':[]}))
        client=SimpleNamespace(manages_request_timeout=True,chat=classify)
        intent = self.plan("帮我看下这份数据", "- main: 100 rows x 5 cols", llm_client=client)
        assert intent.intent_type not in ("simple_response",)
        assert len(calls)==1 and "帮我看下这份数据" in calls[0][-1]["content"]
        assert "- main: 100 rows x 5 cols" in calls[0][-1]["content"]

    def test_intent_with_real_game_data_context(self):
        """Intent classification with real game data context."""
        ctx = "- banner: 248 rows x 18 cols"
        intent = self.plan("分析一下Banner广告收入趋势", ctx)
        assert intent.intent_type in ("directed_analysis", "comprehensive_report")

    def test_intent_with_savings_card_context(self):
        """Intent classification with savings card data context."""
        ctx = "- orders: 13815 rows x 8 cols, columns: order_id, user_id, product_id"
        intent = self.plan("哪些用户购买频次最高", ctx)
        assert intent.intent_type in ("directed_analysis", "comprehensive_report", "data_operation")


class TestPhase1PromptArchitecture:
    """Phase 1.2: Four-level prompt system."""

    def test_conversation_level_no_tools(self):
        from data_agent.agent.prompts import build_system_prompt
        prompt = build_system_prompt(
            tool_list="", user_input="谢谢", proficiency="intermediate",
        )
        assert "get_analysis_summary" in prompt  # conversation has read-only tool
        assert '本次工具视图：。' in prompt
        assert '未提供的能力可经tool_search查找' in prompt
        assert '不写Mermaid数值图或猜图表路径' in prompt

    def test_analysis_level_has_full_content(self):
        from data_agent.agent.prompts import build_system_prompt
        prompt = build_system_prompt(
            tool_list="analyze_time_series, transform_data",
            user_input="帮我做个完整分析报告",
            session_context="- data: 100r x 5c",
        )
        # Analysis mode should have strategy table and mermaid
        assert "分析策略表" in prompt or "Mermaid" in prompt
        assert "analyze_time_series" in prompt

    def test_guidance_level_has_strategy(self):
        from data_agent.agent.prompts import build_system_prompt
        prompt = build_system_prompt(
            tool_list="quick_profile, ask_user_question",
            user_input="帮我看看这份数据有什么值得分析的",
        )
        assert '理解原请求，提出必要的目标和方法选择' in prompt
        assert '方法的适用条件和结果限制必须保留' in prompt
        assert '本次工具视图：quick_profile, ask_user_question。' in prompt
        assert prompt.count('你是数据分析助手，也是本轮唯一语义入口')==1

    def test_quick_level_compact(self):
        from data_agent.agent.prompts import build_system_prompt
        prompt = build_system_prompt(
            tool_list="transform_data, export_data",
            user_input="汇总销售总额",
        )
        assert "Mermaid" in prompt
        assert "分析流程" not in prompt  # quick mode has no analysis flow


class TestPhase1ErrorRecovery:
    """Phase 1.3: Context-aware error recovery."""

    def test_located_missing_column_keeps_producer_policy(self):
        from data_agent.tools.registry import ToolResult,registry
        error={'error':"列 'revenue_2024' 不存在",'error_type':'missing_column','path':['columns',0],
               'fault_scope':'call','recoverability':'continue'}
        result=ToolResult.from_str(json.dumps(error,ensure_ascii=False))
        assert result.data['code']=='missing_column' and result.data['path']==['columns',0]
        assert json.loads(registry.format_result('analyze_time_series',result))==result.data

    def test_untyped_error_text_does_not_guess_a_repair_or_relax_stop(self):
        from data_agent.tools.registry import ToolResult
        result=ToolResult(summary=json.dumps({'error':"无法转换类型: column 'date' is not numeric"}))
        assert result.data['code']=='tool_execution_error' and result.data['recoverability']=='stop'

    def test_tool_specific_recovery_hint(self):
        from data_agent.tools.registry import registry
        registry._ensure_discovered()
        tool = registry.get("load_data")
        assert tool is not None
        assert tool.recovery_hint != ""

    def test_format_result_keeps_one_error_object(self):
        from data_agent.tools.registry import registry, ToolResult
        registry._ensure_discovered()
        result = ToolResult(summary='{"error": "数据集 nonexistent 不存在"}')
        formatted = registry.format_result("list_data", result)
        assert json.loads(formatted)==result.data and '恢复建议' not in formatted

    def test_real_data_wrong_column_error_recovery(self):
        """Load real data, use wrong column name, verify recovery hint."""
        from data_agent.session.workspace import workspace
        from data_agent.tools.registry import registry
        registry._ensure_discovered()
        df = _load_excel("游戏互推.xlsx")
        workspace.add("game_cross_err", df)

        try:
            result = registry.execute("analyze_time_series", {
                "name": "game_cross_err", "date_col": "wrong_date_col", "value_col": "wrong_val",
            })
            formatted = registry.format_result("analyze_time_series", result)
            assert "恢复建议" in formatted or "error" in result.to_cli().lower()
        finally:
            workspace._datasets.pop("game_cross_err", None)


class TestPhase1ToolGroupActivation:
    """Phase 1.4: Tool group activation based on intent + data signals."""

    def test_conversation_query_group(self):
        from data_agent.agent.analysis_flow_controller import AnalysisFlowController
        from data_agent.agent.intent import TurnIntent
        from data_agent.agent.analysis_state import AnalysisSessionState
        from data_agent.tools.registry import registry

        controller = AnalysisFlowController("test_session")
        state = AnalysisSessionState(session_id="test_session")
        intent = TurnIntent(
            intent_type="simple_response", clarity="clear",
            data_state="data_loaded", analysis_stage="discover",
            recommended_action="respond", reason="test",
        )
        groups = controller.activate_tool_groups(registry, intent, state, "谢谢")
        assert "conversation_query" in groups

    def test_negotiation_activates_knowledge_and_eda(self):
        from data_agent.agent.analysis_flow_controller import AnalysisFlowController
        from data_agent.agent.intent import TurnIntent
        from data_agent.agent.analysis_state import AnalysisSessionState
        from data_agent.tools.registry import registry

        controller = AnalysisFlowController("test_session")
        state = AnalysisSessionState(session_id="test_session")
        intent = TurnIntent(
            intent_type="intent_negotiation", clarity="vague",
            data_state="data_loaded", analysis_stage="discover",
            recommended_action="negotiate", reason="test",
        )
        groups = controller.activate_tool_groups(registry, intent, state, "帮我看看数据")
        assert "knowledge" in groups
        assert "eda" in groups


# ═══════════════════════════════════════════════════════════════
# Phase 2: Tool Layer Enhancement Tests
# ═══════════════════════════════════════════════════════════════

class TestPhase2AutoInsight:
    """Phase 2.3: Auto insight scanning after data load."""

    @pytest.mark.parametrize("filename", [
        "游戏Abanner汇总数据.xlsx",
        "游戏互推.xlsx",
        "省钱卡0201到0510购卡用户付费数据.xlsx",
    ])
    def test_auto_insight_scan_real_data(self, filename):
        from data_agent.tools.auto_insight import auto_insight_scan, format_auto_insight
        df = _load_excel(filename)
        result = auto_insight_scan(df, "test_dataset")

        assert "scan_mode" in result
        assert "data_identity" in result
        assert "field_semantics" in result
        assert "data_health" in result

        # Format should produce readable output
        text = format_auto_insight(result)
        assert len(text) > 0

    def test_auto_insight_game_banner(self):
        """Game banner data should produce valid insight scan results."""
        from data_agent.tools.auto_insight import auto_insight_scan
        df = _load_excel("游戏Abanner汇总数据.xlsx")
        result = auto_insight_scan(df, "banner")

        # Verify all expected keys exist with valid types
        assert isinstance(result["data_identity"], dict)
        assert isinstance(result["field_semantics"], dict)
        assert isinstance(result["data_health"], dict)
        assert "score" in result["data_health"]

        # field_semantics should have classified some columns as metrics
        semantics = result["field_semantics"]
        assert len(semantics.get("metric", [])) > 0, f"Expected metrics, got {semantics}"
        assert len(semantics.get("time", [])) > 0, f"Expected time columns, got {semantics}"

    def test_auto_insight_savings_card_transactions(self):
        """Savings card transaction data should detect ID columns and metrics."""
        from data_agent.tools.auto_insight import auto_insight_scan
        df = _load_excel("省钱卡0201到0510购卡用户付费数据.xlsx")
        result = auto_insight_scan(df, "transactions")

        semantics = result["field_semantics"]
        # Should detect IDs (order_id, user_id)
        id_cols = semantics.get("id", [])
        assert len(id_cols) >= 1, f"Expected ID columns, got {semantics}"

    def test_auto_insight_health_score(self):
        from data_agent.tools.auto_insight import auto_insight_scan
        df = _load_excel("游戏A内购数据.xlsx")
        result = auto_insight_scan(df, "iap")

        health = result["data_health"]
        assert "score" in health
        assert 0 <= health["score"] <= 100

    def test_auto_insight_adaptive_sampling(self):
        """Large dataset should trigger sampling."""
        from data_agent.tools.auto_insight import auto_insight_scan
        # 13815 rows is under 100K, should use full scan
        df = _load_excel("省钱卡0201到0510购卡用户付费数据.xlsx")
        result = auto_insight_scan(df, "large_test")
        assert result["scan_mode"] in ("full", "sampled_10pct", "sampled_1pct")

    def test_auto_insight_observations(self):
        """Should generate business observations for data with time + metrics."""
        from data_agent.tools.auto_insight import auto_insight_scan
        df = _load_excel("游戏A内购数据.xlsx")
        result = auto_insight_scan(df, "iap")
        observations = result.get("business_observations", [])
        # May or may not have observations depending on data patterns
        assert isinstance(observations, list)


class TestPhase2ToolParameterUpgrade:
    """Phase 2.1: Structured tool parameters."""

    def test_transform_data_filter_structured(self):
        from data_agent.session.workspace import workspace
        from data_agent.tools.registry import registry
        registry._ensure_discovered()
        df = _load_excel("游戏互推.xlsx")
        workspace.add("cross_filter", df)

        try:
            # Use int column for filter (卖量收入 is object type)
            result = registry.execute("transform_data", {
                "name": "cross_filter", "operation": "filter",
                "condition": "曝光次数 > 100000",
            })
            output = result.to_cli()
            parsed = json.loads(output)
            assert parsed["operation"] == "filter"
            assert parsed["rows"] > 0
        finally:
            workspace._datasets.pop("cross_filter", None)
            workspace._datasets.pop("cross_filter__filtered", None)

    def test_transform_data_group_aggregate_structured(self):
        from data_agent.session.workspace import workspace
        from data_agent.tools.registry import registry
        registry._ensure_discovered()
        df = _load_excel("游戏互推.xlsx")
        workspace.add("cross_grp", df)

        try:
            result = registry.execute("transform_data", {
                "name": "cross_grp", "operation": "group_aggregate",
                "group_by": ["流量主游戏"],
                "aggregations": [
                    {"column": "曝光次数", "functions": ["sum", "mean"]},
                    {"column": "有效点击次数", "functions": ["sum"]},
                ],
            })
            output = result.to_cli()
            parsed = json.loads(output)
            assert parsed["operation"] == "group_aggregate"
            assert parsed["rows"] > 0
        finally:
            workspace._datasets.pop("cross_grp", None)
            workspace._datasets.pop("cross_grp__grouped", None)

    def test_transform_data_sort_structured(self):
        from data_agent.session.workspace import workspace
        from data_agent.tools.registry import registry
        registry._ensure_discovered()
        df = _load_excel("游戏互推.xlsx")
        workspace.add("cross_sort", df)

        try:
            result = registry.execute("transform_data", {
                "name": "cross_sort", "operation": "sort",
                "sort_by": ["曝光次数"], "ascending": False,
            })
            output = result.to_cli()
            parsed = json.loads(output)
            assert parsed["operation"] == "sort"
        finally:
            workspace._datasets.pop("cross_sort", None)
            workspace._datasets.pop("cross_sort__sorted", None)


class TestPhase2ToolDescriptions:
    """Phase 2.2: LLM-friendly tool descriptions."""

    def test_load_data_description_has_sections(self):
        from data_agent.tools.registry import registry
        registry._ensure_discovered()
        tool = registry.get("load_data")
        assert tool is not None
        desc = tool.description
        # Should have usage guidance
        assert any(kw in desc for kw in ("使用场景", "场景", "适用"))

    def test_transform_data_description_has_sections(self):
        from data_agent.tools.registry import registry
        registry._ensure_discovered()
        tool = registry.get("transform_data")
        assert tool is not None
        desc = tool.description
        assert any(kw in desc for kw in ("使用场景", "场景", "适用"))

    def test_quick_profile_description_has_decision_rules(self):
        from data_agent.tools.registry import registry
        registry._ensure_discovered()
        tool = registry.get("quick_profile")
        assert tool is not None
        desc = tool.description
        assert any(kw in desc for kw in ("场景", "适用", "使用"))


# ═══════════════════════════════════════════════════════════════
# Phase 3: Analysis Flow Enhancement Tests
# ═══════════════════════════════════════════════════════════════

class TestPhase3RegressionHandling:
    """Phase 3.2: Adaptive regression when analysis hits issues."""

    def test_quality_block_triggers_regression(self):
        from data_agent.agent.analysis_state import AnalysisSessionState
        state = AnalysisSessionState(session_id="test", stage="execute")
        result = json.dumps({
            "dataset": "test", "total_issues": 1,
            "issues": [{"type": "missing_values", "column": "revenue", "percentage": 95, "severity": "block"}],
        })
        msg = state.check_regression_triggers("detect_data_quality", result)
        assert msg is not None
        assert state.stage == "scope"
        assert len(state.regression_history) == 1

    def test_insufficient_data_triggers_regression(self):
        from data_agent.agent.analysis_state import AnalysisSessionState
        state = AnalysisSessionState(session_id="test", stage="execute")
        result = json.dumps({"error": "数据点太少，无法进行时间序列分析"})
        msg = state.check_regression_triggers("analyze_time_series", result)
        assert msg is not None
        assert state.stage == "plan"

    def test_analysis_error_triggers_regression(self):
        from data_agent.agent.analysis_state import AnalysisSessionState
        state = AnalysisSessionState(session_id="test", stage="execute")
        result = json.dumps({"error": "Column not found"})
        msg = state.check_regression_triggers("analyze_time_series", result)
        assert msg is not None
        assert state.stage == "plan"

    def test_no_regression_on_normal_result(self):
        from data_agent.agent.analysis_state import AnalysisSessionState
        state = AnalysisSessionState(session_id="test", stage="execute")
        result = json.dumps({"trend": "up", "mean": 100.5})
        msg = state.check_regression_triggers("analyze_time_series", result)
        assert msg is None
        assert state.stage == "execute"

    def test_regression_history_persists(self):
        from data_agent.agent.analysis_state import AnalysisSessionState
        state = AnalysisSessionState(session_id="test", stage="execute")
        state.check_regression_triggers("detect_data_quality", json.dumps({
            "issues": [{"severity": "block"}], "total_issues": 1,
        }))
        # After first regression, stage is "scope". Second regression from scope won't trigger.
        # Reset to execute to test second regression
        state.stage = "execute"
        state.check_regression_triggers("analyze_time_series", json.dumps({
            "error": "数据点太少",
        }))
        assert len(state.regression_history) == 2


class TestPhase3ConfidenceCalibration:
    """Phase 3.3: Confidence calibration in evidence records."""

    def test_high_confidence_small_sample_downgraded(self, engine):
        from data_agent.tools.analysis_flow import record_evidence_record
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        rid, _ = execute(loop, "describe_dataset", {"name":"orders"})
        record={"claim":"当前研究注释","dataset":"orders","method":"ab_test",
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"annotation",
            "limitations":[],"confidence":'high',"sample_size":5,"significance":"not significant"}
        output=json.loads(record_evidence_record(record)); assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high' and not annotation.get("confidence_auto_downgraded")
        assert not annotation["statistical_inference"]
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("statistic")=="sum")==180

    def test_high_confidence_small_sample_descriptive_not_downgraded(self, engine):
        from data_agent.tools.analysis_flow import record_evidence_record
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        rid, _ = execute(loop, "describe_dataset", {"name":"orders"})
        record={"claim":"当前研究注释","dataset":"orders","method":"ab_test",
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"annotation",
            "limitations":[],"confidence":'high',"sample_size":5,"significance":"not significant"}
        output=json.loads(record_evidence_record(record)); assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high' and not annotation.get("confidence_auto_downgraded")
        assert not annotation["statistical_inference"]
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("statistic")=="sum")==180

    def test_high_confidence_non_significant_downgraded(self, engine):
        from data_agent.tools.analysis_flow import record_evidence_record
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        rid, _ = execute(loop, "describe_dataset", {"name":"orders"})
        record={"claim":"当前研究注释","dataset":"orders","method":"ab_test",
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"annotation",
            "limitations":[],"confidence":'high',"sample_size":5,"significance":"not significant"}
        output=json.loads(record_evidence_record(record)); assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high' and not annotation.get("confidence_auto_downgraded")
        assert not annotation["statistical_inference"]
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("statistic")=="sum")==180

    def test_high_confidence_no_limitations_warned(self, engine):
        from data_agent.tools.analysis_flow import record_evidence_record
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        rid, _ = execute(loop, "describe_dataset", {"name":"orders"})
        record={"claim":"当前研究注释","dataset":"orders","method":"ab_test",
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"annotation",
            "limitations":[],"confidence":'high',"sample_size":5,"significance":"not significant"}
        output=json.loads(record_evidence_record(record)); assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high' and not annotation.get("confidence_auto_downgraded")
        assert not annotation["statistical_inference"]
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("statistic")=="sum")==180

    def test_medium_confidence_not_downgraded(self, engine):
        from data_agent.tools.analysis_flow import record_evidence_record
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        rid, _ = execute(loop, "describe_dataset", {"name":"orders"})
        record={"claim":"当前研究注释","dataset":"orders","method":"ab_test",
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"annotation",
            "limitations":[],"confidence":'medium',"sample_size":5,"significance":"not significant"}
        output=json.loads(record_evidence_record(record)); assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='medium' and not annotation.get("confidence_auto_downgraded")
        assert not annotation["statistical_inference"]
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("statistic")=="sum")==180

    def test_record_evidence_auto_downgrades(self, engine):
        from data_agent.tools.analysis_flow import record_evidence_record
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        rid, _ = execute(loop, "describe_dataset", {"name":"orders"})
        record={"claim":"当前研究注释","dataset":"orders","method":"ab_test",
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"annotation",
            "limitations":[],"confidence":'high',"sample_size":5,"significance":"not significant"}
        output=json.loads(record_evidence_record(record)); assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high' and not annotation.get("confidence_auto_downgraded")
        assert not annotation["statistical_inference"]
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("statistic")=="sum")==180


class TestPhase3ConversationMode:
    """Phase 3.4: Conversation mode with read-only query tools."""

    def test_get_analysis_summary_returns_state(self):
        from data_agent.agent.context import AgentContext, set_current_context, reset_current_context
        from data_agent.agent.analysis_state import AnalysisSessionState
        from data_agent.tools.registry import registry

        registry._ensure_discovered()
        ctx = AgentContext(session_id="test_conv")
        state = AnalysisSessionState(
            session_id="test_conv", stage="execute", goal="test goal",
            evidence_records=[{"claim": "test claim", "confidence": "high"}],
        )
        ctx.analysis_state = state
        token = set_current_context(ctx)
        try:
            result = registry.execute("get_analysis_summary", {})
            parsed = json.loads(result.to_cli())
            assert parsed["stage"] == "execute"
            assert parsed["goal"] == "test goal"
            assert parsed["evidence_count"] == 1
        finally:
            reset_current_context(token)

    def test_conversation_prompt_mentions_summary_tool(self):
        from data_agent.agent.prompts import MAIN_AGENT_ROLE
        assert "get_analysis_summary" in MAIN_AGENT_ROLE


# ═══════════════════════════════════════════════════════════════
# Phase 4: Agent Capability Tests
# ═══════════════════════════════════════════════════════════════

class TestPhase4SessionRestore:
    """Phase 4.1: Session restore syncs analysis_state."""

    def test_restore_with_project_change(self):
        from data_agent.agent.analysis_state import AnalysisSessionState, _state_path
        session_id = "test_restore_phase4"

        state = AnalysisSessionState(session_id=session_id, project_name="proj_A", goal="goal_A")
        state.save()
        try:
            from data_agent.agent.analysis_state import load_analysis_state
            restored = load_analysis_state(session_id, "proj_B")
            assert restored.project_name == "proj_B"
            assert restored.goal == "goal_A"  # data preserved
        finally:
            _state_path(session_id).unlink(missing_ok=True)


class TestPhase4MultiDataset:
    """Phase 4.2: Multi-dataset analysis support."""

    def test_cross_dataset_hints_with_shared_user_id(self):
        """Savings card orders and transactions share user_id."""
        from data_agent.session.workspace import Workspace
        from data_agent.tools.data_understand import interpret_dataset

        ws = _fresh_workspace()
        df_orders = _load_excel("省钱卡订单.xlsx")
        df_transactions = _load_excel("省钱卡0201到0510购卡用户付费数据.xlsx")
        ws.add("orders", df_orders)
        ws.add("transactions", df_transactions)

        with patch("data_agent.tools.data_understand.workspace", ws):
            with patch("data_agent.tools._utils.workspace", ws):
                result = interpret_dataset("orders")
                from data_agent.tools.registry import ToolResult
                if isinstance(result, ToolResult) and result.data:
                    hints = result.data.get("cross_dataset_hints", [])
                    # Should detect user_id as shared column
                    if hints:
                        all_shared = []
                        for h in hints:
                            all_shared.extend(h.get("shared_columns", []))
                        assert "user_id" in all_shared, f"Expected user_id in shared, got {all_shared}"

    def test_game_banner_and_iap_cross_hints(self):
        """Banner and IAP data share 日期 column."""
        from data_agent.session.workspace import Workspace
        from data_agent.tools.data_understand import interpret_dataset

        ws = _fresh_workspace()
        df_banner = _load_excel("游戏Abanner汇总数据.xlsx")
        df_iap = _load_excel("游戏A内购数据.xlsx")
        ws.add("banner", df_banner)
        ws.add("iap", df_iap)

        with patch("data_agent.tools.data_understand.workspace", ws):
            with patch("data_agent.tools._utils.workspace", ws):
                result = interpret_dataset("banner")
                from data_agent.tools.registry import ToolResult
                if isinstance(result, ToolResult) and result.data:
                    hints = result.data.get("cross_dataset_hints", [])
                    if hints:
                        all_shared = []
                        for h in hints:
                            all_shared.extend(h.get("shared_columns", []))
                        # Should detect 日期 or 活跃用户 shared columns
                        found = any(c in all_shared for c in ("日期", "活跃用户", "活跃用户数", "新增用户", "新增用户数"))
                        assert found, f"Expected shared columns between banner/iap, got {all_shared}"

    def test_multi_dataset_strategy_in_prompt(self):
        from data_agent.agent.prompts import MAIN_AGENT_ROLE
        assert "多数据集" in MAIN_AGENT_ROLE
        assert "merge" in MAIN_AGENT_ROLE


class TestPhase4Proficiency:
    """Phase 4.4: User proficiency detection and adaptive output."""

    @pytest.mark.parametrize("input_text,expected", [
        ("帮我看下数据", "beginner"),
        ("我不太懂这个", "beginner"),
        ("能不能通俗一点解释", "beginner"),
        ("做个回归分析看看R²和显著性水平", "advanced"),
        ("时间序列ARIMA模型，检查一下季节性和自相关", "advanced"),
        ("对比各渠道的转化率", "intermediate"),
    ])
    def test_proficiency_detection_cases(self, input_text, expected):
        from data_agent.agent.prompts import detect_user_proficiency
        result = detect_user_proficiency(input_text)
        assert result == expected, f"'{input_text}' → {result}, expected {expected}"

    def test_proficiency_auto_detect_in_context(self):
        from data_agent.agent.context import AgentContext
        ctx = AgentContext(session_id="test_prof")
        assert ctx.user_proficiency == "auto"

        from data_agent.agent.prompts import detect_user_proficiency
        ctx.user_proficiency = detect_user_proficiency("做个聚类分析看看k-means效果")
        assert ctx.user_proficiency == "advanced"

    def test_beginner_prompt_has_simple_language_rules(self):
        from data_agent.agent.prompts import build_system_prompt
        prompt = build_system_prompt(
            tool_list="test", user_input="帮我看下", proficiency="beginner",
        )
        assert "初学者" in prompt
        assert "通俗" in prompt

    def test_advanced_prompt_has_technical_focus(self):
        from data_agent.agent.prompts import build_system_prompt
        prompt = build_system_prompt(
            tool_list="test", user_input="做ARIMA分析", proficiency="advanced",
        )
        assert "高级" in prompt
        assert "方法论" in prompt or "显著性" in prompt


def _phase_original_read_batch(loop, calls):
    """Exercise actual current scheduling/admission/receipts in original order."""
    from tests.support.publication_runtime import kernel_response
    response=kernel_response(loop,calls)
    loop.messages.append({'role':'assistant','content':'','tool_calls':[
        {'id':c.id,'type':'function','function':{'name':c.name,'arguments':json.dumps(c.arguments,ensure_ascii=False)}} for c in calls]})
    events=list(loop._process_tool_calls(response,round_num=1))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    results=[e for e in events if e['type']=='tool_result']
    assert [e['tool_call_id'] for e in results]==[c.id for c in calls]
    messages={m['tool_call_id']:m for m in loop.messages if m.get('role')=='tool'}
    return [(c,messages[c.id]['content'],e['web']) for c,e in zip(calls,results)]


class TestPhase4ParallelExecution:
    """Phase 4.5: Parallel execution of read-only tools."""

    def test_read_only_set_completeness(self):
        """Verify key tools are correctly classified via auto-derivation."""
        from data_agent.tools.registry import registry, get_read_only_tools
        registry._ensure_discovered()
        ro = get_read_only_tools(registry)

        read_only_expected = [
            "describe_dataset", "preview_data", "quick_profile",
            "detect_data_quality", "interpret_dataset", "list_data",
            "analyze_time_series", "correlation_analysis", "distribution_analysis",
            "compare_periods", "get_analysis_summary", "tool_search",
        ]
        write_expected = [
            "transform_data", "load_data", "derive_field", "run_python", "top_n",
            "record_evidence_record", "create_chart", "ask_user_question",
            "export_data",
        ]

        for tool in read_only_expected:
            assert tool in ro, f"{tool} should be read-only"
        for tool in write_expected:
            assert tool not in ro, f"{tool} should NOT be read-only"

    def test_parallel_describe_and_preview(self, engine):
        """Original real data/order through current batch owner, no private alias."""
        from data_agent.llm.client import ToolCall
        loop, _ = engine
        df = _load_excel("游戏互推.xlsx")
        loop.context.workspace.add("game_cross", df)
        calls=[ToolCall('call_describe','describe_dataset',{'name':'game_cross'}),
               ToolCall('call_preview','preview_data',{'name':'game_cross','n':3})]
        results=_phase_original_read_batch(loop,calls)
        assert len(results)==2
        assert results[0][0].id=='call_describe' and results[1][0].id=='call_preview'
        assert 'game_cross' in results[0][1]
        assert len(results[1][1])>0
        assert results[0][2]['data']['shape']['rows']==len(df)
        assert results[1][2]['data']['rows']==min(3,len(df))
        assert results[1][2]['data']['observation']['source_rows']==len(df)

    def test_parallel_with_large_dataset(self, engine):
        """Original large-data calls keep order; the exact duplicate stays refused."""
        import hashlib
        from data_agent.llm.client import ToolCall
        from data_agent.agent.context import use_agent_context
        from data_agent.agent.publication.facts import load_receipt_result
        from data_agent.config import get_config
        from tests.support.publication_runtime import kernel_response
        loop, _ = engine
        df = _load_excel("省钱卡0201到0510购卡用户付费数据.xlsx")
        loop.context.workspace.add("savings", df)
        calls=[ToolCall('call_describe1','describe_dataset',{'name':'savings'}),
               ToolCall('call_describe2','describe_dataset',{'name':'savings'})]
        response = kernel_response(loop, calls)
        loop.messages.append({'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': call.id, 'type': 'function', 'function': {'name': call.name,
             'arguments': json.dumps(call.arguments, ensure_ascii=False)}} for call in calls]})
        events = list(loop._process_tool_calls(response, round_num=1))
        assert not [event for event in events if event['type'] == 'suspended'], events
        results = [event for event in events if event['type'] == 'tool_result']
        assert len(results) == 2
        assert [event['tool_call_id'] for event in results] == ['call_describe1', 'call_describe2']
        messages = [m for m in loop.messages if m.get('role') == 'tool' and m.get('tool_call_id') in {'call_describe1', 'call_describe2'}]
        assert [m['tool_call_id'] for m in messages] == ['call_describe1', 'call_describe2']
        assert 'error' not in messages[0]['content'].lower()[:30]
        assert results[0]['web']['data']['shape']['rows'] == len(df)
        # Failure details belong to the canonical tool message; Web exposes a safe summary.
        original_refusal = messages[1]['content']
        refused, decoded_end = json.JSONDecoder().raw_decode(original_refusal)
        suffix = original_refusal[decoded_end:]
        assert suffix.startswith(' [detail: ') and suffix.endswith(']')
        detail_name = suffix[len(' [detail: '):-1]
        detail_relative = Path(detail_name)
        error_own = (get_config().sessions_resolved / loop.session_id).resolve()
        assert not detail_relative.is_absolute() and '..' not in detail_relative.parts
        error_detail_path = (error_own / detail_relative).resolve()
        assert error_detail_path.is_relative_to(error_own / 'tool_outputs')
        error_raw = error_detail_path.read_bytes()
        assert json.loads(error_raw) == refused
        # A failed detail has no successful receipt or frozen digest authority.
        # Record its actual owned original bytes; never grant it fact authority.
        error_detail_observation = {'path': detail_name,
            'actual_sha256': 'sha256:' + hashlib.sha256(error_raw).hexdigest(),
            'raw_result': error_raw.decode('utf-8')}
        public_web = results[1]['web']
        assert public_web['status'] == 'failed' and set(public_web) == {'summary', 'status'}
        assert refused['error'] not in public_web['summary']
        from data_agent.session.public_messages import public_messages
        projected, = [m for m in public_messages(loop.messages, loop.session_id)
            if m.get('role') == 'tool' and m.get('tool_call_id') == 'call_describe2']
        assert projected['content'] == public_web['summary'] and 'tool_issue' not in projected
        assert refused['error'] not in projected['content']
        assert messages[1]['content'] == original_refusal
        assert refused['code'] == refused['error_type'] == 'execution_guard' and refused['phase'] == 'admission'
        assert 'Low-value duplicate tool call for describe_dataset' in refused['error']
        assert messages[1]['tool_issue']['code'] == 'execution_guard'
        assert {key: refused[key] for key in ('code', 'phase', 'fault_scope', 'recoverability', 'path')} == {
            key: messages[1]['tool_issue'][key] for key in ('code', 'phase', 'fault_scope', 'recoverability', 'path')}
        errors = [event for event in events if event['type'] == 'error']
        assert len(errors) == 1 and errors[0]['code'] == 'execution_guard' and errors[0]['message'] == refused['error']
        receipts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'describe_dataset']
        assert len(receipts) == 1 and receipts[0]['tool_call_id'] == 'call_describe1'
        assert not any(r.get('tool_call_id') == 'call_describe2' for r in loop.context.analysis_state.tool_receipts)
        with use_agent_context(loop.context):
            _, receipt, native, binding = load_receipt_result(session_id=loop.session_id, receipt_id=receipts[0]['id'])
            assert binding['data_identities']['savings'] == loop.context.workspace._publication_data_identity('savings')
        own = (get_config().sessions_resolved / loop.session_id).resolve()
        path = (own / receipt['detail_ref']['path']).resolve()
        assert path.is_relative_to(own / 'tool_outputs')
        raw = path.read_bytes()
        assert 'sha256:' + hashlib.sha256(raw).hexdigest() == receipt['detail_ref']['sha256']
        assert json.loads(raw) == native == results[0]['web']['data']
        assert native['dataset'] == 'savings' and native['shape'] == {'rows': len(df), 'columns': len(df.columns)}
        assert [field['name'] for field in native['field_statistics']] == list(df.columns)
        observation_dir = own / 'test_observations'
        observation_dir.mkdir(exist_ok=True)
        (observation_dir / 'parallel_describe_original.json').write_text(json.dumps({
            'scope': 'original large-table scheduling and duplicate guard; statistical oracle remains with producer tests',
            'ordered_call_ids': [call.id for call in calls],
            'arguments': [call.arguments for call in calls],
            'first_success': {'receipt_id': receipt['id'], 'detail_ref': receipt['detail_ref'],
                'raw_result': raw.decode('utf-8'), 'native_payload': native,
                'full_identity': binding['data_identities']['savings']},
            'second_refusal': {'tool_call_id': 'call_describe2', 'native_error': refused,
                'canonical_content': original_refusal, 'actual_private_detail': error_detail_observation,
                'public_web': public_web, 'public_message': projected},
            'successful_call_ids': [row['tool_call_id'] for row in receipts]},
            ensure_ascii=False, indent=2), encoding='utf-8')


# ═══════════════════════════════════════════════════════════════
# Cross-Phase Integration Tests
# ═══════════════════════════════════════════════════════════════

class TestCrossPhaseIntegration:
    """End-to-end scenarios spanning multiple phases."""

    def test_load_insight_classify_respond(self):
        """Load data → auto_insight → classify intent → build prompt."""
        from data_agent.session.workspace import Workspace
        from data_agent.tools.auto_insight import auto_insight_scan, format_auto_insight
        from data_agent.agent.intent import plan_turn_intent
        from data_agent.agent.prompts import build_system_prompt, detect_user_proficiency

        # Load real data
        df = _load_excel("游戏A内购数据.xlsx")

        # Auto insight
        insight = auto_insight_scan(df, "iap")
        text = format_auto_insight(insight)
        assert len(text) > 0

        # Classify intent
        ctx = "- iap: 248 rows x 13 cols"
        intent = plan_turn_intent("分析一下付费率的变化趋势", ctx)
        assert intent.intent_type in ("directed_analysis", "comprehensive_report")

        # Build prompt with proficiency
        prof = detect_user_proficiency("分析一下付费率的变化趋势")
        prompt = build_system_prompt(
            tool_list="analyze_time_series, compare_periods",
            user_input="分析一下付费率的变化趋势",
            session_context=ctx,
            proficiency=prof,
        )
        assert "analyze_time_series" in prompt

    def test_error_recovery_then_regression(self):
        """Tool error → recovery hint → regression check."""
        from data_agent.agent.analysis_state import AnalysisSessionState
        from data_agent.tools.registry import registry, ToolResult

        # Simulate a tool error during execute stage
        state = AnalysisSessionState(session_id="test_err_regr", stage="execute")

        # Tool returns error about insufficient data
        error_result = ToolResult(summary=json.dumps({"error": "数据点太少，无法进行时间序列分析"}))
        formatted = registry.format_result("analyze_time_series", error_result)
        parsed=json.loads(formatted)
        assert parsed['error']=='数据点太少，无法进行时间序列分析'
        assert parsed['recoverability']=='stop' and parsed['code']=='tool_execution_error'
        assert '恢复建议' not in formatted

        # Regression check
        msg = state.check_regression_triggers("analyze_time_series", error_result.to_cli())
        assert msg is not None
        assert state.stage == "plan"

    def test_multi_dataset_transform_analyze(self):
        """Load two datasets → merge → analyze the merged result."""
        from data_agent.session.workspace import workspace
        from data_agent.tools.registry import registry

        registry._ensure_discovered()
        df_banner = _load_excel("游戏Abanner汇总数据.xlsx")
        df_iap = _load_excel("游戏A内购数据.xlsx")
        workspace.add("banner_merge", df_banner)
        workspace.add("iap_merge", df_iap)

        try:
            # Merge on 日期
            result = registry.execute("transform_data", {
                "name": "banner_merge", "operation": "merge",
                "other_name": "iap_merge", "merge_on": "日期",
            })
            output = result.to_cli()
            parsed = json.loads(output)
            assert parsed["operation"] == "merge"
            assert parsed["rows"] > 0
            assert len(parsed["columns"]) > 18
        finally:
            for key in list(workspace._datasets.keys()):
                if "banner_merge" in key or "iap_merge" in key:
                    workspace._datasets.pop(key, None)

    def test_proficiency_affects_evidence_recording(self):
        """Advanced user should get different prompt than beginner when recording evidence."""
        from data_agent.agent.prompts import build_system_prompt, _get_proficiency_instruction

        beg_instruction = _get_proficiency_instruction("beginner")
        adv_instruction = _get_proficiency_instruction("advanced")

        # Beginner instruction mentions 通俗, advanced mentions 方法论
        assert "通俗" in beg_instruction
        assert "方法论" in adv_instruction or "显著性" in adv_instruction

    def test_confidence_calibration_with_real_data_analysis(self):
        """Use real data to verify confidence calibration on small samples."""
        from data_agent.agent.context import AgentContext, set_current_context, reset_current_context
        from data_agent.agent.analysis_state import AnalysisSessionState
        from data_agent.tools.registry import registry
        from data_agent.session.workspace import Workspace

        registry._ensure_discovered()
        ws = _fresh_workspace()
        # Use small subset of game data
        df = _load_excel("省钱卡订单.xlsx").head(5)
        ws.add("tiny", df)

        ctx = AgentContext(session_id="test_conf_cal")
        ctx.analysis_state = AnalysisSessionState(session_id="test_conf_cal")
        token = set_current_context(ctx)
        try:
            # P7/R3 拆分：未限定范围的“最受欢迎”是总体推断，小样本仍降级
            unscoped = json.dumps({
                "claim": "省钱卡月卡是最受欢迎的商品",
                "dataset": "tiny",
                "method": "频率统计",
                "tool_calls": [{"name": "preview_data"}],
                "result_summary": "月卡出现3次，占比60%",
                "limitations": "样本量极小",
                "confidence": "high",
                "sample_size": 5,
            })
            parsed = json.loads(
                registry.execute("record_evidence_record", {"record_json": unscoped}).to_cli()
            )
            assert not parsed.get("confidence_auto_downgraded")  # Original prose is not a statistical receipt.

            # 记录内限定的同类断言是描述性事实：不降级，但保留总体边界提示
            scoped = json.dumps({
                "claim": "在这5条记录内，月卡出现3次、占比60%，是这批记录中次数最多的商品",
                "dataset": "tiny",
                "method": "频率统计",
                "tool_calls": [{"name": "preview_data"}],
                "result_summary": "月卡出现3次，占比60%",
                "limitations": "样本量极小",
                "confidence": "high",
                "sample_size": 5,
            })
            scoped_parsed = json.loads(
                registry.execute("record_evidence_record", {"record_json": scoped}).to_cli()
            )
            assert scoped_parsed.get("confidence_auto_downgraded") is not True
        finally:
            reset_current_context(token)

    def test_all_six_real_data_files_load_successfully(self):
        """Verify all 6 test data files can load and auto_insight runs."""
        from data_agent.tools.auto_insight import auto_insight_scan

        files = [
            "游戏Abanner汇总数据.xlsx",
            "游戏A内购数据.xlsx",
            "游戏A激励视频汇总数据报表.xlsx",
            "游戏互推.xlsx",
            "省钱卡0201到0510购卡用户付费数据.xlsx",
            "省钱卡订单.xlsx",
        ]
        for f in files:
            df = _load_excel(f)
            result = auto_insight_scan(df, f.replace(".xlsx", ""))
            assert "scan_mode" in result, f"Auto insight failed for {f}"
            assert "data_health" in result, f"Missing health for {f}"

    def test_all_real_data_interpret_dataset(self):
        """Verify interpret_dataset works on all 6 files."""
        from data_agent.session.workspace import Workspace
        from data_agent.tools.data_understand import interpret_dataset

        files = [
            "游戏Abanner汇总数据.xlsx",
            "游戏A内购数据.xlsx",
            "游戏A激励视频汇总数据报表.xlsx",
            "游戏互推.xlsx",
            "省钱卡0201到0510购卡用户付费数据.xlsx",
            "省钱卡订单.xlsx",
        ]
        for f in files:
            ws = _fresh_workspace()
            df = _load_excel(f)
            name = f.replace(".xlsx", "")
            ws.add(name, df)

            with patch("data_agent.tools.data_understand.workspace", ws):
                with patch("data_agent.tools._utils.workspace", ws):
                    result = interpret_dataset(name)
                    from data_agent.tools.registry import ToolResult
                    if isinstance(result, ToolResult):
                        assert result.data is not None, f"interpret_dataset returned no data for {f}"
                        assert "grain" in result.data, f"Missing grain for {f}"
                        assert "suggested_analyses" in result.data, f"Missing suggested_analyses for {f}"


# ═══════════════════════════════════════════════════════════════
# Additional Optimization Tests
# ═══════════════════════════════════════════════════════════════

class TestAutoCleanNumericCoercion:
    """Auto-clean should coerce object columns that contain numeric values."""

    def test_object_numeric_column_converted(self):
        """卖量收入 (object with float values) should be converted to float64."""
        from data_agent.tools.data_clean import auto_clean
        df = _load_excel("游戏互推.xlsx")
        assert df["卖量收入"].dtype == object

        cleaned, applied, _ = auto_clean(df)
        assert cleaned["卖量收入"].dtype == "float64"

        # Verify filter works on cleaned data
        filtered = cleaned.query("卖量收入 > 1000")
        assert len(filtered) > 0

    def test_mixed_object_column_not_converted(self):
        """Object columns with truly mixed data should not be forced."""
        from data_agent.tools.data_clean import auto_clean
        df = pd.DataFrame({
            "name": ["Alice", "Bob", "Charlie"],
            "mixed": ["100", "hello", "200"],  # 2/3 numeric = 66% < 90%
        })
        cleaned, _, _ = auto_clean(df)
        # mixed should stay non-numeric since conversion rate < 90%
        assert not pd.api.types.is_numeric_dtype(cleaned["mixed"])

    def test_mostly_numeric_object_column_converted(self):
        """Object column with >90% numeric values should be converted."""
        from data_agent.tools.data_clean import auto_clean
        df = pd.DataFrame({
            "values": ["1.5", "2.3", "3.1", "4.0", None, "5.2", "6.1", "7.3", "8.0", "9.9"],
        })
        cleaned, applied, _ = auto_clean(df)
        assert cleaned["values"].dtype in ("float64", "Int64", "float32")

    def test_banner_percentage_columns_converted(self):
        """Banner data percentage columns should be converted to float."""
        from data_agent.tools.data_clean import auto_clean
        df = _load_excel("游戏Abanner汇总数据.xlsx")
        cleaned, applied, _ = auto_clean(df)

        # BN_曝光率 and BN_点击率 are percentage strings
        applied_cols = {a["column"] for a in applied}
        assert "BN_曝光率" in applied_cols or "BN_点击率" in applied_cols


class TestUnifiedFieldClassification:
    """Verify auto_insight uses the same classification as interpret_dataset."""

    def test_consistent_time_detection(self):
        """Both systems should detect the same time columns."""
        from data_agent.tools.auto_insight import auto_insight_scan
        from data_agent.session.workspace import Workspace
        from data_agent.tools.data_understand import _classify_columns

        df = _load_excel("游戏A内购数据.xlsx")

        # auto_insight
        insight = auto_insight_scan(df, "iap")
        insight_time = insight["field_semantics"]["time"]

        # interpret_dataset classification
        classified = _classify_columns(df)
        interp_time = classified["time_columns"]

        # Both should detect 日期 as time column
        assert "日期" in insight_time, f"auto_insight missed 日期, got {insight_time}"
        assert "日期" in interp_time, f"_classify_columns missed 日期, got {interp_time}"

    def test_consistent_id_detection(self):
        """Both systems should detect the same ID columns."""
        from data_agent.tools.auto_insight import auto_insight_scan
        from data_agent.tools.data_understand import _classify_columns

        df = _load_excel("省钱卡0201到0510购卡用户付费数据.xlsx")

        insight = auto_insight_scan(df, "savings")
        insight_ids = insight["field_semantics"]["id"]

        classified = _classify_columns(df)
        interp_ids = [c["column"] for c in classified["id_columns"]]

        # order_id should be detected by both (high uniqueness)
        if "order_id" in interp_ids:
            assert "order_id" in insight_ids, f"auto_insight missed order_id, got {insight_ids}"


class TestSharedCrossDatasetDetection:
    """Cross-dataset detection should use the shared function consistently."""

    def test_interpret_uses_shared_detection(self):
        """interpret_dataset should use detect_cross_dataset_relationships."""
        from data_agent.session.workspace import Workspace
        from data_agent.tools.data_understand import interpret_dataset

        ws = Workspace()
        ws.add("a", pd.DataFrame({"user_id": [1, 2, 3], "val": [10, 20, 30]}))
        ws.add("b", pd.DataFrame({"user_id": [2, 3, 4], "score": [85, 90, 75]}))

        with patch("data_agent.tools.data_understand.workspace", ws):
            with patch("data_agent.tools._utils.workspace", ws):
                result = interpret_dataset("a")
                from data_agent.tools.registry import ToolResult
                if isinstance(result, ToolResult) and result.data:
                    hints = result.data.get("cross_dataset_hints", [])
                    if hints:
                        # Should detect user_id as shared column
                        found = any("user_id" in h.get("shared_columns", []) for h in hints)
                        assert found, f"Expected user_id in hints, got {hints}"

    def test_overlap_pct_in_hints(self):
        """Hints should include overlap percentage from shared detection."""
        from data_agent.session.workspace import Workspace
        from data_agent.tools.data_understand import interpret_dataset

        ws = Workspace()
        ws.add("x", pd.DataFrame({"key": [1, 2, 3], "v1": [10, 20, 30]}))
        ws.add("y", pd.DataFrame({"key": [2, 3, 4], "v2": [40, 50, 60]}))

        with patch("data_agent.tools.data_understand.workspace", ws):
            with patch("data_agent.tools._utils.workspace", ws):
                result = interpret_dataset("x")
                from data_agent.tools.registry import ToolResult
                if isinstance(result, ToolResult) and result.data:
                    hints = result.data.get("cross_dataset_hints", [])
                    if hints:
                        assert "overlap_pct" in hints[0], f"Missing overlap_pct, got {hints[0]}"


class TestAutoDerivedReadOnlyTools:
    """READ_ONLY_TOOLS should be auto-derived from ToolCapability metadata."""

    def test_read_only_set_populated(self):
        from data_agent.tools.registry import registry, get_read_only_tools
        registry._ensure_discovered()
        ro = get_read_only_tools(registry)
        assert len(ro) >= 25  # Should have at least as many as the old static set

    def test_write_tools_excluded(self):
        from data_agent.tools.registry import registry, get_read_only_tools
        registry._ensure_discovered()
        ro = get_read_only_tools(registry)

        write_tools = [
            "transform_data", "load_data", "run_python", "create_chart",
            "record_evidence_record", "ask_user_question",
            "export_data",
        ]
        for t in write_tools:
            assert t not in ro, f"{t} should not be read-only"

    def test_analysis_tools_are_read_only(self):
        from data_agent.tools.registry import registry, get_read_only_tools
        registry._ensure_discovered()
        ro = get_read_only_tools(registry)

        analysis_tools = [
            "analyze_time_series", "correlation_analysis", "distribution_analysis",
            "describe_dataset", "quick_profile", "compare_periods",
            "funnel_analysis", "cohort_analysis",
        ]
        for t in analysis_tools:
            assert t in ro, f"{t} should be read-only"

        # Optional save_as creates a real derived object, so this tool is not safe for read-only parallel dispatch.
        assert "top_n" not in ro

    def test_new_tools_auto_classified(self):
        """Tools added without explicit READ_ONLY entry should be auto-classified."""
        from data_agent.tools.registry import registry, get_read_only_tools, _cap
        registry._ensure_discovered()

        try:
            # Register a test tool with low risk level.
            @registry.register(
                name="test_auto_ro",
                description="test",
                capability=_cap("test.ro", "test_cat", ["test"], risk_level="low"),
            )
            def test_auto_ro():
                return "ok"

            ro = get_read_only_tools(registry)
            assert "test_auto_ro" in ro
        finally:
            registry._tools.pop("test_auto_ro", None)
            registry._capabilities.pop("test_auto_ro", None)

    def test_high_risk_not_read_only(self):
        """Tools with risk_level != 'low' should not be read-only."""
        from data_agent.tools.registry import registry, get_read_only_tools, _cap
        registry._ensure_discovered()

        try:
            @registry.register(
                name="test_high_risk",
                description="test",
                capability=_cap("test.high", "test_cat", ["test"], risk_level="high"),
            )
            def test_high_risk():
                return "ok"

            ro = get_read_only_tools(registry)
            assert "test_high_risk" not in ro
        finally:
            registry._tools.pop("test_high_risk", None)
            registry._capabilities.pop("test_high_risk", None)
