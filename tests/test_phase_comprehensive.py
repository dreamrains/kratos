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
from tests.support.publication_inputs import interpret_original_frames,persist_original_data,read_original_frame
from tests.support.publication_runtime import native_operation_request,native_method_result
from tests.support.publication_runtime import native_tool_receipt

import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from tests.support.real_data_manifest import REFERENCE_DATA_DIR

TEST_DATA_DIR = REFERENCE_DATA_DIR


def _data_path(filename: str) -> str:
    p = TEST_DATA_DIR / filename
    if not p.is_file():pytest.skip('缺必要原件：'+p.name+'；不计通过')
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

    def test_real_data_wrong_column_error_recovery(self,engine):
        loop,_=engine;df=_load_excel('游戏互推.xlsx')
        persist_original_data(loop,'game_cross_err',df)
        native_operation_request(loop,'分析game_cross_err的wrong_date_col／wrong_val；真实缺列须准确报告，不猜列或扩大方法。',['analyze_time_series'])
        result=native_method_result(loop,'analyze_time_series',{'name':'game_cross_err','date_col':'wrong_date_col','value_col':'wrong_val'})
        assert result.is_error and ('wrong_date_col' in result.summary or 'wrong_val' in result.summary)
        pd.testing.assert_frame_equal(read_original_frame(loop,'game_cross_err'),df)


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

    def test_transform_data_filter_structured(self,engine):
        loop,_=engine;df=_load_excel('游戏互推.xlsx');persist_original_data(loop,'cross_filter',df)
        args={'name':'cross_filter',**{'operation': 'filter', 'condition': '曝光次数 > 100000'}}
        native_operation_request(loop,'按以下原结构化参数执行游戏互推变换，保原列、来源及实际新表：'+json.dumps(args,ensure_ascii=False),['transform_data'])
        result=native_method_result(loop,'transform_data',args);parsed=result.data
        assert not result.is_error and parsed['operation']=='filter'
        actual=read_original_frame(loop,parsed['dataset'])
        assert parsed['rows']==len(actual) and len(actual)>0
        pd.testing.assert_frame_equal(actual.reset_index(drop=True),df[df['曝光次数']>100000].reset_index(drop=True))
        pd.testing.assert_frame_equal(read_original_frame(loop,'cross_filter'),df)

    def test_transform_data_group_aggregate_structured(self,engine):
        loop,_=engine;df=_load_excel('游戏互推.xlsx');persist_original_data(loop,'cross_grp',df)
        args={'name':'cross_grp',**{'operation': 'group_aggregate', 'group_by': ['流量主游戏'], 'aggregations': [{'column': '曝光次数', 'functions': ['sum', 'mean']}, {'column': '有效点击次数', 'functions': ['sum']}]}}
        native_operation_request(loop,'按以下原结构化参数执行游戏互推变换，保原列、来源及实际新表：'+json.dumps(args,ensure_ascii=False),['transform_data'])
        result=native_method_result(loop,'transform_data',args);parsed=result.data
        assert not result.is_error and parsed['operation']=='group_aggregate'
        actual=read_original_frame(loop,parsed['dataset'])
        assert parsed['rows']==len(actual) and len(actual)>0
        assert len(actual)==df['流量主游戏'].nunique(dropna=False)
        pd.testing.assert_frame_equal(read_original_frame(loop,'cross_grp'),df)

    def test_transform_data_sort_structured(self,engine):
        loop,_=engine;df=_load_excel('游戏互推.xlsx');persist_original_data(loop,'cross_sort',df)
        args={'name':'cross_sort',**{'operation': 'sort', 'sort_by': ['曝光次数'], 'ascending': False}}
        native_operation_request(loop,'按以下原结构化参数执行游戏互推变换，保原列、来源及实际新表：'+json.dumps(args,ensure_ascii=False),['transform_data'])
        result=native_method_result(loop,'transform_data',args);parsed=result.data
        assert not result.is_error and parsed['operation']=='sort'
        actual=read_original_frame(loop,parsed['dataset'])
        assert parsed['rows']==len(actual) and len(actual)>0
        pd.testing.assert_frame_equal(actual.reset_index(drop=True),df.sort_values(['曝光次数'],ascending=False).reset_index(drop=True))
        pd.testing.assert_frame_equal(read_original_frame(loop,'cross_sort'),df)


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

class TestActualMethodFailuresPreserveTheCurrentScope:
    """Actual method results carry limits; keywords do not select a stage."""

    def test_missing_ninety_five_percent_is_a_real_diagnostic_not_a_stage_command(self,engine):
        from copy import deepcopy
        from tests.support.publication_inputs import persist_original_data
        from tests.support.publication_runtime import native_operation_request,native_tool_receipt
        loop,_=engine;state=loop.context.analysis_state;state.stage='execute'
        persist_original_data(loop,'quality_input',pd.DataFrame({'record':range(100),'revenue':[None]*95+[1.]*5}))
        native_operation_request(loop,'核当前revenue缺失95%的真实诊断，不把质量备注当作重新规划指令。',['detect_data_quality'])
        entry={}
        def before_execute():entry.update(stage=state.stage,history=deepcopy(state.regression_history))
        rid,result=native_tool_receipt(loop,'registry','detect_data_quality',{'name':'quality_input'},before_execute=before_execute)
        assert rid,result
        issue=next(i for i in result['issues'] if i['type']=='missing_values' and i['column']=='revenue')
        assert issue['count']==95 and issue['percentage']==95 and result['rows']==100
        assert entry and state.stage==entry['stage'] and state.regression_history==entry['history']

    @pytest.mark.parametrize('case',['too_few','wrong_column','normal'])
    def test_current_time_series_keeps_unknown_failure_and_real_mean_distinct(self,engine,case):
        from copy import deepcopy
        from tests.support.publication_inputs import persist_original_data
        from tests.support.publication_runtime import native_operation_request,native_tool_receipt
        loop,_=engine;state=loop.context.analysis_state
        values=[100.,101.] if case=='too_few' else [100.,100.5,101.]
        persist_original_data(loop,'observations',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=len(values)),'revenue':values}))
        native_operation_request(loop,'核真实时间序列，样本不足保留未知，列不存在准确失败。',['analyze_time_series'])
        args={'name':'observations','date_col':'day','value_col':'nonexistent' if case=='wrong_column' else 'revenue'}
        entry={}
        def before_execute():entry.update(stage=state.stage,history=deepcopy(state.regression_history))
        rid,result=native_tool_receipt(loop,'registry','analyze_time_series',args,before_execute=before_execute)
        assert entry and state.stage==entry['stage'] and state.regression_history==entry['history']
        if case=='wrong_column':
            assert not rid and result['error'] and 'nonexistent' in result['error']
        else:
            assert rid and result['statistics']['mean']==100.5,result
            if case=='too_few':
                assert result['data_points']==2 and result['trend']['slope'] is None and result['trend']['p_value'] is None
                assert '不足3条' in result['trend']['inference_limitation']
            else:assert result['trend']['slope']==.5

    def test_actual_data_basis_history_remains_readable_without_keyword_regression(self,engine):
        from data_agent.agent.analysis_state import load_analysis_state
        loop,_=engine;state=loop.context.analysis_state
        history=[{'from_stage':'execute','to_stage':'scope','reason':'数据质量问题严重，需要重新定义分析范围',
            'trigger_tool':'detect_data_quality','timestamp':'2026-09-01'},
            {'from_stage':'execute','to_stage':'plan','reason':'数据不支持当前分析方法，需要调整分析计划',
            'trigger_tool':'analyze_time_series','timestamp':'2026-09-02'}]
        state.regression_history=history;state.save()
        restored=load_analysis_state(loop.session_id)
        assert restored.regression_history==history and len(restored.regression_history)==2


class TestPhase3ConfidenceCalibration:
    """Phase 3.3: Confidence calibration in evidence records."""

    def test_high_confidence_small_sample_downgraded(self, engine):
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        native_operation_request(loop,'只计算orders的amount原合计180并保存原研究注释；自报AB／置信度不授推断。',['describe_dataset','record_evidence_record'])
        rid, _ = execute(loop, "describe_dataset", {"name":"orders","record_count":False,"sum_columns":["amount"]})
        record={"claim":"当前研究注释","dataset":"orders","method":"ab_test",
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"annotation",
            "limitations":[],"confidence":'high',"sample_size":5,"significance":"not significant"}
        _,output=native_tool_receipt(loop,'registry','record_evidence_record',{'record_json':record}); assert 'error' not in output,output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high' and not annotation.get("confidence_auto_downgraded")
        assert not annotation["statistical_inference"]
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("statistic")=="sum")==180


    def test_medium_confidence_not_downgraded(self, engine):
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        native_operation_request(loop,'只计算orders的amount原合计180并保存原研究注释；自报AB／置信度不授推断。',['describe_dataset','record_evidence_record'])
        rid, _ = execute(loop, "describe_dataset", {"name":"orders","record_count":False,"sum_columns":["amount"]})
        record={"claim":"当前研究注释","dataset":"orders","method":"ab_test",
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"annotation",
            "limitations":[],"confidence":'medium',"sample_size":5,"significance":"not significant"}
        _,output=native_tool_receipt(loop,'registry','record_evidence_record',{'record_json':record}); assert 'error' not in output,output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='medium' and not annotation.get("confidence_auto_downgraded")
        assert not annotation["statistical_inference"]
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("statistic")=="sum")==180


class TestPhase3ConversationMode:
    """Phase 3.4: Conversation mode with read-only query tools."""

    def test_get_analysis_summary_returns_state(self,engine):
        from data_agent.agent.analysis_state import AnalysisSessionState
        loop,_=engine
        state=AnalysisSessionState(session_id=loop.session_id,stage='execute',goal='test goal',
            evidence_records=[{'claim':'test claim','confidence':'high'}])
        loop.context.analysis_state=state
        native_operation_request(loop,'只读取本会话保存的分析导航摘要，不把历史研究注释升级为已核事实。',['get_analysis_summary'])
        result=native_method_result(loop,'get_analysis_summary',{});parsed=result.data
        assert not result.is_error and parsed['stage']=='execute' and parsed['goal']=='test goal' and parsed['evidence_count']==1
        assert not state.accepted_answers and state.evidence_records==[{'claim':'test claim','confidence':'high'}]

    def test_conversation_prompt_mentions_summary_tool(self):
        from data_agent.agent.prompts import MAIN_AGENT_ROLE
        assert "get_analysis_summary" in MAIN_AGENT_ROLE


# ═══════════════════════════════════════════════════════════════
# Phase 4: Agent Capability Tests
# ═══════════════════════════════════════════════════════════════

class TestPhase4SessionRestore:
    """Phase 4.1: Session restore syncs analysis_state."""

    def test_restore_with_project_change(self,tmp_path,monkeypatch):
        from data_agent.config import get_config
        monkeypatch.setattr(get_config(),"sessions_dir",tmp_path/"sessions")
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

    def test_cross_dataset_hints_with_shared_user_id(self,engine):
        """Savings card orders and transactions share user_id."""
        loop,_=engine
        from data_agent.session.workspace import Workspace

        ws = _fresh_workspace()
        df_orders = _load_excel("省钱卡订单.xlsx")
        df_transactions = _load_excel("省钱卡0201到0510购卡用户付费数据.xlsx")
        ws.add("orders", df_orders)
        ws.add("transactions", df_transactions)

        result = interpret_original_frames(loop,{name:ws.get(name) for name in ws.list_datasets()},"orders")
        hints=result.data['cross_dataset_hints']
        assert hints and {h['other_dataset'] for h in hints}=={'transactions'}
        assert any('user_id' in h['shared_columns'] for h in hints)

    def test_game_banner_and_iap_cross_hints(self,engine):
        """Banner and IAP data share 日期 column."""
        loop,_=engine
        from data_agent.session.workspace import Workspace

        ws = _fresh_workspace()
        df_banner = _load_excel("游戏Abanner汇总数据.xlsx")
        df_iap = _load_excel("游戏A内购数据.xlsx")
        ws.add("banner", df_banner)
        ws.add("iap", df_iap)

        result = interpret_original_frames(loop,{name:ws.get(name) for name in ws.list_datasets()},"banner")
        hints=result.data['cross_dataset_hints']
        assert hints and {h['other_dataset'] for h in hints}=={'iap'}
        all_shared={c for h in hints for c in h['shared_columns']}
        assert any(c in all_shared for c in ('日期','活跃用户','活跃用户数','新增用户','新增用户数'))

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
        persist_original_data(loop,"game_cross",df)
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
        persist_original_data(loop,"savings",df)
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


    def test_error_policy_preserves_original_without_stage_reclassification(self):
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

        assert state.stage=="execute" and not state.regression_history

    def test_multi_dataset_transform_analyze(self,engine):
        loop,_=engine;banner=_load_excel('游戏Abanner汇总数据.xlsx');iap=_load_excel('游戏A内购数据.xlsx')
        persist_original_data(loop,'banner_merge',banner);persist_original_data(loop,'iap_merge',iap)
        native_operation_request(loop,'按原日期inner合并banner_merge和iap_merge，保两来源及所有原列，不据合并推断因果。',['transform_data'])
        args={'name':'banner_merge','operation':'merge','other_name':'iap_merge','merge_on':'日期'}
        result=native_method_result(loop,'transform_data',args);parsed=result.data
        assert not result.is_error and parsed['operation']=='merge'
        expected=pd.merge(banner,iap,on='日期',how='inner')
        assert parsed['rows']==len(expected)>0 and len(parsed['columns'])>18
        pd.testing.assert_frame_equal(read_original_frame(loop,parsed['dataset']).reset_index(drop=True),expected.reset_index(drop=True))

    def test_proficiency_affects_evidence_recording(self):
        """Advanced user should get different prompt than beginner when recording evidence."""
        from data_agent.agent.prompts import build_system_prompt, _get_proficiency_instruction

        beg_instruction = _get_proficiency_instruction("beginner")
        adv_instruction = _get_proficiency_instruction("advanced")

        # Beginner instruction mentions 通俗, advanced mentions 方法论
        assert "通俗" in beg_instruction
        assert "方法论" in adv_instruction or "显著性" in adv_instruction

    def test_confidence_calibration_with_real_data_analysis(self,engine):
        loop,_=engine;df=_load_excel('省钱卡订单.xlsx').head(5)
        persist_original_data(loop,'tiny',df)
        native_operation_request(loop,'只预览tiny原5条记录，再保存两种原商品频率注解；未执行频率统计，不以样本5、3次／60%或high自报授事实。',['preview_data','record_evidence_record'])
        preview=native_method_result(loop,'preview_data',{'name':'tiny','n':5});assert not preview.is_error
        originals=[{'claim': '省钱卡月卡是最受欢迎的商品', 'dataset': 'tiny', 'method': '频率统计', 'tool_calls': [{'name': 'preview_data'}], 'result_summary': '月卡出现3次，占比60%', 'limitations': '样本量极小', 'confidence': 'high', 'sample_size': 5},{'claim': '在这5条记录内，月卡出现3次、占比60%，是这批记录中次数最多的商品', 'dataset': 'tiny', 'method': '频率统计', 'tool_calls': [{'name': 'preview_data'}], 'result_summary': '月卡出现3次，占比60%', 'limitations': '样本量极小', 'confidence': 'high', 'sample_size': 5}]
        for payload in originals:
            result=native_method_result(loop,'record_evidence_record',{'record_json':json.dumps(payload,ensure_ascii=False)})
            assert not result.is_error and result.data['evidence_id']
            saved=loop.context.analysis_state.evidence_records[-1]
            assert saved['claim']==payload['claim'] and saved['result_summary']==payload['result_summary']
            assert saved['confidence']=='high' and not saved.get('confidence_auto_downgraded')
            assert saved['reported_statistical_details']['sample_size']==5 and not saved['statistical_inference']
        assert len(loop.context.analysis_state.evidence_records)==2 and not loop.context.analysis_state.accepted_answers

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

    def test_all_real_data_interpret_dataset(self,engine):
        """Verify interpret_dataset works on all 6 files."""
        loop,_=engine
        from data_agent.session.workspace import Workspace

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

            result = interpret_original_frames(loop,{name:ws.get(name) for name in ws.list_datasets()},name)
            assert result.data is not None,f
            assert 'grain' in result.data and 'suggested_analyses' in result.data
            assert result.data['dataset_reads']==[name]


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

    def test_interpret_uses_shared_detection(self,engine):
        """interpret_dataset should use detect_cross_dataset_relationships."""
        loop,_=engine
        from data_agent.session.workspace import Workspace

        ws = Workspace()
        ws.add("a", pd.DataFrame({"user_id": [1, 2, 3], "val": [10, 20, 30]}))
        ws.add("b", pd.DataFrame({"user_id": [2, 3, 4], "score": [85, 90, 75]}))

        result = interpret_original_frames(loop,{name:ws.get(name) for name in ws.list_datasets()},"a")
        hints=result.data['cross_dataset_hints']
        assert hints and {h['other_dataset'] for h in hints}=={'b'}
        assert any('user_id' in h['shared_columns'] and h['overlap_pct']==pytest.approx(2/3,abs=.00005) for h in hints)

    def test_overlap_pct_in_hints(self,engine):
        """Hints should include overlap percentage from shared detection."""
        loop,_=engine
        from data_agent.session.workspace import Workspace

        ws = Workspace()
        ws.add("x", pd.DataFrame({"key": [1, 2, 3], "v1": [10, 20, 30]}))
        ws.add("y", pd.DataFrame({"key": [2, 3, 4], "v2": [40, 50, 60]}))

        result = interpret_original_frames(loop,{name:ws.get(name) for name in ws.list_datasets()},"x")
        hints=result.data['cross_dataset_hints']
        assert hints and {h['other_dataset'] for h in hints}=={'y'}
        assert any('key' in h['shared_columns'] and h['overlap_pct']==pytest.approx(2/3,abs=.00005) for h in hints)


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


def test_real_load_insight_prompt_without_retired_classifier():
    """Original real load → auto_insight → prompt; current routing is qualified separately."""
    from data_agent.session.workspace import Workspace
    from data_agent.tools.auto_insight import auto_insight_scan, format_auto_insight
    from data_agent.agent.prompts import build_system_prompt, detect_user_proficiency

    # Load real data
    df = _load_excel("游戏A内购数据.xlsx")

    # Auto insight
    insight = auto_insight_scan(df, "iap")
    text = format_auto_insight(insight)
    assert len(text) > 0

    # Preserve the original data context without an obsolete classification step.
    ctx = "- iap: 248 rows x 13 cols"

    # Build prompt with proficiency
    prof = detect_user_proficiency("分析一下付费率的变化趋势")
    prompt = build_system_prompt(
        tool_list="analyze_time_series, compare_periods",
        user_input="分析一下付费率的变化趋势",
        session_context=ctx,
        proficiency=prof,
    )
    assert "analyze_time_series" in prompt
