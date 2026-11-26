"""System audit tests for real-data analysis quality and knowledge memory flow."""

from __future__ import annotations
from tests.support.publication_runtime import _NativeProductModel

import json
from pathlib import Path

import pandas as pd
import pytest

from tests.support.real_data_manifest import (
    reference_data_path,
)

import data_agent.config as config_module
from data_agent.agent.context import use_agent_context
from data_agent.agent.loop import AgentLoop
from tests.support.publication_inputs import load_original_input,read_original_frame
from tests.support.publication_runtime import native_operation_request,native_method_call,native_tool_receipt
from data_agent.config import AgentConfig
from data_agent.session.workspace import Workspace




@pytest.fixture
def audit_env(tmp_path: Path, monkeypatch):
    cfg = AgentConfig(WORKSPACE_DIR=tmp_path / "workspace", SESSIONS_DIR=tmp_path / "sessions")
    monkeypatch.setattr(config_module, "_config", cfg)
    from data_agent.tools import discover_tools
    discover_tools()
    loop=AgentLoop(client=object(), auxiliary_llm_client=_NativeProductModel('',None,None,{},[],authorization_permissions=('analyze_time_series', 'assess_readiness', 'correlation_analysis', 'describe_dataset', 'load_data', 'record_evidence_record')),session_id='system_audit',project_name='system-audit')
    loop.context.workspace=Workspace()
    with use_agent_context(loop.context):yield cfg,loop


def _skip_if_missing(path: Path) -> None:
    if not path.is_file():pytest.skip(f'缺必要原件：{path.name}；不计通过')


def _load_json_tool_result(raw: str) -> dict:
    from data_agent.tools.registry import ToolResult
    if isinstance(raw,ToolResult):
        assert not raw.is_error,raw.summary
        if raw.data is not None:return raw.data
        raw=raw.summary
    assert not raw.startswith('Error:'),raw
    return json.loads(raw)


def test_game_purchase_analysis_outputs_reproducible_metric_quality(audit_env):
    """Real game revenue analysis should expose reproducible metric relationships."""
    _,loop=audit_env
    data_file = reference_data_path("game_a_in_app_purchase")
    _skip_if_missing(data_file)


    receipt,loaded=load_original_input(loop,data_file,'game_purchase')
    assert receipt and loaded['status']=='loaded'
    df = read_original_frame(loop,'game_purchase')
    assert df is not None
    required = {"日期", "活跃用户", "新增用户", "付费人数", "内购收入", "内购arpu", "内购arppu"}
    assert required <= set(df.columns)

    valid = df[(df["活跃用户"] > 0) & df["内购收入"].notna() & df["内购arpu"].notna()].copy()
    recomputed_arpu = valid["内购收入"] / valid["活跃用户"]
    max_arpu_delta = (recomputed_arpu - valid["内购arpu"]).abs().max()
    assert max_arpu_delta < 0.002

    native_operation_request(loop,'描述game_purchase实际字段与记录数，分析日期／内购收入趋势及活跃、新增、付费人数、收入、ARPU／ARPPU相关，保真实范围和方法限制。',['describe_dataset','analyze_time_series','correlation_analysis'])
    described = _load_json_tool_result(native_method_call(loop,'describe_dataset',"game_purchase"))
    assert described["shape"]["rows"] >= 200
    assert any(field["name"] == "内购收入" for field in described["fields"])

    trend = _load_json_tool_result(native_method_call(loop,'analyze_time_series',"game_purchase", date_col="日期", value_col="内购收入"))
    assert trend["data_points"] >= 200
    assert {"direction", "slope", "r_squared", "p_value", "significant"} <= set(trend["trend"])
    assert trend["suggested_next"]

    corr = _load_json_tool_result(
        native_method_call(loop,'correlation_analysis',
            "game_purchase",
            columns="活跃用户,新增用户,付费人数,内购收入,内购arpu,内购arppu",
        )
    )
    assert {"活跃用户", "新增用户", "付费人数", "内购收入"} <= set(corr["columns_analyzed"])
    assert "high_correlations" in corr


def test_retention_analysis_records_quality_limits_for_descriptive_claims(audit_env):
    """Retention findings should be traceable and avoid unqualified high confidence."""
    _,loop=audit_env
    data_file = reference_data_path("game_b_retention")
    _skip_if_missing(data_file)


    receipt,loaded=load_original_input(loop,data_file,'game_retention')
    assert receipt and loaded['status']=='loaded'
    df=read_original_frame(loop,'game_retention')
    assert df is not None
    assert {"日新增", "1天后", "7天后"} <= set(df.columns)

    weighted_day1 = float((df["日新增"] * df["1天后"]).sum() / df["日新增"].sum())
    weighted_day7 = float((df["日新增"] * df["7天后"]).sum() / df["日新增"].sum())
    simple_day1 = float(df["1天后"].mean())

    assert 0 < weighted_day7 < weighted_day1 < 1
    assert abs(weighted_day1 - simple_day1) > 0.001

    payload = {
        "claim": "游戏B 1日留存显著高于7日留存",
        "dataset": "game_retention",
        "method": "descriptive retention analysis",
        "tool_calls": ["load_data"],
        "result_summary": f"weighted D1={weighted_day1:.2%}, weighted D7={weighted_day7:.2%}",
        "limitations": [],
        "confidence": "high",
        "metrics": ["日新增", "1天后", "7天后"],
        "sample_size": str(len(df)),
        "time_scope": "63 days",
        "calculation_method": "weighted retention by 日新增",
        "significance": "unknown",
    }
    native_operation_request(loop,'核game_retention实际记录数，再保存按日新增加权D1／D7的原研究注解；未执行检验，不把high或显著措辞当统计事实。',['describe_dataset','record_evidence_record'])
    rid,actual=native_tool_receipt(loop,'registry','describe_dataset',{'name':'game_retention'})
    assert rid and actual['shape']['rows']==len(df)
    rejected=_load_json_tool_result(native_method_call(loop,'record_evidence_record',json.dumps(payload,ensure_ascii=False)))
    assert rejected['error_type']=='unbound_tool_receipt' and rejected['missing_tool_receipts']==['load_data']
    evidence=_load_json_tool_result(native_method_call(loop,'record_evidence_record',json.dumps({**payload,'tool_calls':['describe_dataset']},ensure_ascii=False)))
    saved=loop.context.analysis_state.evidence_records[-1]
    assert saved['result_summary']==payload['result_summary'] and saved['confidence']=='high'
    assert saved['tool_receipt_ids']==[rid] and saved['statistical_inference'] is False
    assert not loop.context.analysis_state.accepted_answers

    assert not evidence.get("confidence_auto_downgraded")
    assert not evidence.get("calibration_warnings") and not evidence.get("auto_generated_limitations")
    # The actual original weighted measurements remain exact. A self-reported
    # confidence label cannot publish these or invent a statistical test.
    assert weighted_day7 < weighted_day1 and "saved" in evidence



def test_savings_card_order_flow_analysis_has_joinable_user_level_evidence(audit_env):
    """Savings-card analysis should support user-level order/flow joins and repeat metrics."""
    _,loop=audit_env
    order_file = reference_data_path("savings_card_orders")
    flow_file = reference_data_path("savings_card_user_payments")
    _skip_if_missing(order_file)
    _skip_if_missing(flow_file)


    for path,name in ((order_file,'card_orders'),(flow_file,'recent_flow')):
        receipt,loaded=load_original_input(loop,path,name)
        assert receipt and loaded['status']=='loaded'
    orders=read_original_frame(loop,'card_orders')
    flow=read_original_frame(loop,'recent_flow')
    assert orders is not None and flow is not None
    assert {"user_id", "商品名称", "售价", "支付时间", "创建时间"} <= set(orders.columns)
    assert {"user_id", "下单金额", "实收金额", "支付时间", "创角时间"} <= set(flow.columns)

    card_users = set(orders["user_id"].astype(str))
    flow_users = set(flow["user_id"].astype(str))
    matched_users = card_users & flow_users
    assert len(matched_users) / len(card_users) >= 0.9

    user_order_counts = orders.groupby("user_id").size()
    repeat_rate = float((user_order_counts >= 2).sum() / user_order_counts.size)
    assert 0 <= repeat_rate <= 1

    total_paid = float(orders["售价"].sum())
    assert total_paid > 0

    native_operation_request(loop,'核card_orders对省钱卡订单收入与复购分析的实际数据前提；用户交集及复购率的独立计算保原范围，不把候选提示当已执行关联。',['assess_readiness'])
    readiness=_load_json_tool_result(native_method_call(loop,'assess_readiness','card_orders',intent='分析省钱卡订单收入和复购'))
    assert readiness["dataset"] == "card_orders"
    assert readiness["rows"] == len(orders)
    assert readiness["cols"] == len(orders.columns)
    assert readiness["overall"] in {"ready", "ready_with_warnings", "blocked"}
    assert readiness["findings"] is not None
    assert readiness["recommendations"]


def test_memory_and_retrieval_do_not_pollute_analysis_context_from_ordinary_real_data_session(audit_env):
    """Ordinary analysis sessions should index evidence but not create memory noise."""
    cfg, _ctx = audit_env

    from data_agent.knowledge.evidence import EvidenceStore
    from data_agent.knowledge.retrieval import KnowledgeRetrievalService
    from data_agent.session.history import save_session

    save_session(
        [
            {
                "role": "user",
                "content": "请分析游戏A内购数据.xlsx，重点看付费人数、内购收入、ARPU 和 ARPPU 的趋势。",
            },
            {
                "role": "assistant",
                "content": "已读取字段：日期、活跃用户、付费人数、内购收入、内购arpu、内购arppu。",
            },
        ],
        "ordinary_real_data_analysis",
        extra_meta={"project_name": "game"},
    )

    evidence = EvidenceStore(cfg.knowledge_dir, sessions_dir=cfg.sessions_resolved)
    indexed = evidence.search("内购收入 ARPU ARPPU", project_id="game", limit=5)
    assert indexed

    assert not hasattr(evidence, "memory_store")
    assert {item.kind.value for item in indexed} <= {"message", "tool_call", "analysis_result", "user_correction", "report"}

    service = KnowledgeRetrievalService(root=cfg.knowledge_dir, sessions_dir=cfg.sessions_resolved)
    without_budget = service.retrieve(
        "游戏A 内购收入 ARPU ARPPU",
        project_id="game",
        include_evidence=True,
        max_total_retrieval_chars=1200,
    )
    with_budget = service.retrieve(
        "游戏A 内购收入 ARPU ARPPU",
        project_id="game",
        include_evidence=True,
        max_evidence_chars=800,
        max_total_retrieval_chars=1200,
    )

    assert without_budget.evidence_items == []
    assert with_budget.evidence_items
    assert with_budget.metadata["total_retrieval_chars"] <= 1200
