"""Slice 1 R07: deterministic oracle and evidence-chart identity for D03."""

from __future__ import annotations
from data_agent.llm.client import ToolCall

import json
import hashlib

import pytest
from pathlib import Path

import pandas as pd

from data_agent.agent.context import use_agent_context
from data_agent.agent.loop import AgentLoop
from data_agent.agent.workbench_view import build_workbench_view
from tests.support.real_data_manifest import reference_data_path
from tests.support.publication_inputs import load_original_input, persist_original_data, read_original_frame, verified_dispatch_original
from tests.support.publication_runtime import native_operation_request, native_tool_receipt
from tests.support.execution_authorization import authorize_existing_request


ROOT = Path(__file__).resolve().parents[1]
ORACLE_PATH = ROOT / "tests" / "real_data" / "slice1_r07_oracle.json"


def _oracle() -> dict:
    return json.loads(ORACLE_PATH.read_text(encoding="utf-8"))


def _source_path():
    path = reference_data_path("savings_card_orders")
    if not path.is_file(): pytest.skip("Missing original savings_card_orders: " + str(path))
    return path.resolve()


@pytest.fixture
def engine(tmp_path, monkeypatch):
    from data_agent import config
    from data_agent.config import AgentConfig
    monkeypatch.setattr(config, "_config", AgentConfig(
        PROJECT_DIR=tmp_path/"project", WORKSPACE_DIR=tmp_path/"workspace",
        SESSIONS_DIR=tmp_path/"sessions"))
    return AgentLoop(client=object(), session_id="slice1_r07"), config.get_config()


def _daily_orders_frame() -> tuple[pd.DataFrame, pd.DataFrame]:
    source = pd.read_excel(_source_path())
    source["支付时间"] = pd.to_datetime(source["支付时间"])
    source["date"] = source["支付时间"].dt.normalize()
    calendar = pd.date_range(source["date"].min(), source["date"].max(), freq="D")
    daily = (
        source.groupby("date")["售价"]
        .agg(orders="size", revenue="sum")
        .reindex(calendar, fill_value=0)
        .rename_axis("date")
        .reset_index()
    )
    return source, daily


def test_r07_oracle_is_recomputable_from_the_canonical_d03_file():
    oracle = _oracle()
    expected = oracle["expected"]
    source, daily = _daily_orders_frame()

    assert oracle["schema_version"] == "slice1_r07_single_file_oracle.v1"
    assert len(source) == expected["row_count"]
    assert source["user_id"].nunique() == expected["unique_users"]
    assert int(source["售价"].sum()) == expected["total_revenue"]
    assert str(daily["date"].min().date()) == expected["date_start"]
    assert str(daily["date"].max().date()) == expected["date_end"]
    assert len(daily) == expected["calendar_days"]
    assert int((daily["orders"] > 0).sum()) == expected["active_days"]
    assert [str(value.date()) for value in daily.loc[daily["orders"] == 0, "date"]] == expected["zero_order_days"]
    assert int(daily.iloc[:15]["revenue"].sum()) == expected["first_15_days_revenue"]
    assert int(daily.iloc[15:]["revenue"].sum()) == expected["last_15_days_revenue"]

    peak = daily.loc[daily["revenue"].idxmax()]
    assert str(peak["date"].date()) == expected["peak_day"]
    assert int(peak["revenue"]) == expected["peak_day_revenue"]
    assert int(peak["orders"]) == expected["peak_day_orders"]
    assert source.groupby("商品名称")["售价"].sum().astype(int).to_dict() == expected["product_revenue"]


def _daily_execution(loop):
    source_path = _source_path()
    raw = source_path.read_bytes()
    # This original hash identifies the workbook, never a frame or fake receipt.
    assert hashlib.sha256(raw).hexdigest() == "9475ab522503a735a49cd82346d655d9a38040e951a52c08b6b621f98323d4d3"
    rid, loaded = load_original_input(loop, source_path, "d03_orders")
    assert rid and loaded["status"] == "loaded", loaded
    methods = ["transform_data", "clean_data", "record_evidence_record", "create_chart"]
    native_operation_request(loop,
        "按支付时间汇总原省钱卡订单，按日列订单行数和售价合计，补完整自然日。明确无订单日收入与订单数均记0，"
        "其余原缺失不补0；不去重、不改异常值。保存日收入表，制证据趋势图并记录描述性口径。", methods)
    author = authorize_existing_request(loop,proposed=[ToolCall('original_daily_resample','transform_data',{'name':'d03_orders','operation':'resample','date_col':'支付时间','freq':'D','resample_agg':{'售价':['size','sum']},'save_as':'d03_daily_unfilled'})], permitted=methods)
    receipts = []
    def perform(method, args):
        receipt, result = native_tool_receipt(loop, "registry", method, args)
        assert receipt and "error" not in result, result
        receipts.append(receipt)
        return result
    aggregate = perform("transform_data", {"name":"d03_orders", "operation":"resample",
        "date_col":"支付时间", "freq":"D", "resample_agg":{"售价":["size","sum"]},
        "save_as":"d03_daily_unfilled"})
    assert aggregate["resample_audit"] == {"source_rows":71,"effective_rows":71,"excluded_rows":0,
        "missing_date_rows":0,"invalid_date_rows":0,
        "method":{"date_column":"支付时间","frequency":"D","aggregation":{"售价":["size","sum"]}}}
    assert aggregate["rows"] == 30
    cleaned = perform("clean_data", {"name":"d03_daily_unfilled", "columns":"售价_sum",
        "missing_strategy":"fill_constant", "fill_value":"0", "outlier_strategy":"mark", "deduplicate":False})
    assert cleaned["missing_handling"]["filled"] == 4
    parent = cleaned["dataset"]
    perform("transform_data", {"name":parent,"operation":"rename","save_as":"d03_daily_revenue",
        "rename_mapping":{"支付时间":"date","售价_size":"orders","售价_sum":"revenue"}})
    _, expected = _daily_orders_frame()
    actual = read_original_frame(loop, "d03_daily_revenue")
    pd.testing.assert_frame_equal(actual, expected, check_dtype=False, check_freq=False)
    for receipt in loop.context.analysis_state.tool_receipts:
        if receipt["id"] in receipts: verified_dispatch_original(loop, receipt)
    assert source_path.read_bytes() == raw
    return author, parent, receipts


def _daily_note(loop, receipt_ids, evidence_id):
    record = {
        "id": evidence_id,
        "claim": "按支付时间汇总的 30 个自然日中，后 15 天收入低于前 15 天。",
        "dataset": "d03_daily_revenue", "method": "descriptive daily aggregation; explicit zero-order calendar",
        "tool_calls": ["transform_data","clean_data"], "tool_receipt_ids":receipt_ids,
        "result_summary": "前 15 天收入 1818，后 15 天收入 684；4 个自然日零订单。",
        "limitations": ["描述性结果不能解释收入变化原因", "观察窗口仅 30 天、71 笔订单"],
        "confidence":"medium", "sample_size":71,
        "time_scope":"2026-04-07 to 2026-05-06; complete daily calendar",
        "calculation_method":"sum price by payment date and explicitly fill zero-order days",
        "method_detail":"Revenue is price sum; source has 71 orders, output has 30 calendar rows.",
    }
    receipt, saved = native_tool_receipt(loop,"registry","record_evidence_record",{"record_json":record})
    assert receipt and saved["evidence_id"] == evidence_id, saved
    note = next(r for r in loop.context.analysis_state.evidence_records if r["id"] == evidence_id)
    assert note["tool_receipt_ids"] == receipt_ids
    return note


def _chart(loop, evidence_id, title):
    receipt, result = native_tool_receipt(loop,"registry","create_chart",{
        "chart_type":"line","data":"d03_daily_revenue","title":title,
        "x_col":"date","y_col":"revenue","purpose":"evidence","evidence_ids":evidence_id},result_kind="tool")
    assert receipt and not result.is_error and "Chart saved:" in result.summary, result
    return result


def test_r07_evidence_chart_keeps_dataset_and_parent_identity(tmp_path, engine):
    loop, cfg = engine
    author, parent, receipts = _daily_execution(loop)
    _daily_note(loop, receipts, "ev_r07_daily_revenue")
    _chart(loop,"ev_r07_daily_revenue","省钱卡日收入趋势（支付时间）")
    paths = list((cfg.sessions_resolved/loop.session_id/"charts").glob("*.json"))
    assert len(paths) == 1
    metadata = json.loads(paths[0].read_bytes())
    assert metadata["purpose"] == "evidence" and metadata["evidence_ids"] == ["ev_r07_daily_revenue"]
    actual = loop.context.workspace._publication_data_identity("d03_daily_revenue")
    parent_identity = loop.context.workspace._publication_data_identity(parent)
    assert metadata["data_identity"]["dataset"] == "d03_daily_revenue"
    assert metadata["data_identity"]["source_dataset"] == parent
    assert metadata["data_identity"]["derived_from"] == parent
    assert metadata["data_identity"]["version_id"] == actual["version_id"]
    assert metadata["data_identity"]["parent_version_ids"] == [parent_identity["version_id"]]
    assert metadata["data_identity"]["source_fingerprint"] == parent_identity["fingerprint"]
    # The immediate parent is the actual final producer input; the workbook
    # remains the immutable root origin through every intermediate version.
    origins = metadata["data_identity"]["source_origins"]
    original = loop.context.workspace._publication_data_identity("d03_orders")
    assert origins == original["source_origins"] and origins
    assert "sha256:"+hashlib.sha256(str(_source_path()).encode("utf-8")).hexdigest() in {o["source_id"] for o in origins}
    load = next(r for r in loop.context.analysis_state.tool_receipts if r["tool_name"] == "load_data")
    binding, _ = verified_dispatch_original(loop, load)
    assert binding["method_parameters"]["source"] == str(_source_path())
    assert "9475ab522503a735a49cd82346d655d9a38040e951a52c08b6b621f98323d4d3" in json.dumps(origins)
    assert original["version_id"] in actual["ancestor_version_ids"]
    assert metadata["plotted_row_count"] == 30 and len(author.requests) == 1


def test_r07_evidence_chart_rejects_unknown_evidence_id(tmp_path, engine):
    loop, cfg = engine
    persist_original_data(loop,"d03_daily_revenue",pd.DataFrame({
        "date":pd.date_range("2026-04-07",periods=2,freq="D"),"revenue":[100,200]}))
    native_operation_request(loop,"为选定日收入原表绘制证据趋势图。",["create_chart"])
    author = authorize_existing_request(loop,proposed=[ToolCall('original_unbound_chart','create_chart',{'chart_type':'line','data':'d03_daily_revenue','title':'Unbound evidence chart','x_col':'date','y_col':'revenue','purpose':'evidence','evidence_ids':'ev_not_created'})],permitted=["create_chart"])
    receipt, result = native_tool_receipt(loop,"registry","create_chart",{
        "chart_type":"line","data":"d03_daily_revenue","title":"Unbound evidence chart",
        "x_col":"date","y_col":"revenue","purpose":"evidence","evidence_ids":"ev_not_created"})
    assert not receipt and result["error_type"] == "chart_validation", result
    assert "do not resolve" in result["error"]
    assert not list((cfg.sessions_resolved/loop.session_id/"charts").glob("*"))
    assert len(author.requests) == 1


def test_r07_evidence_chart_and_confirmed_conclusion_share_one_verified_record(tmp_path, engine):
    """An annotated chart keeps provenance without granting verified facts."""
    loop, cfg = engine
    author, parent, receipts = _daily_execution(loop)
    note = _daily_note(loop, receipts, "ev_r07_daily_revenue_verified")
    _chart(loop,"ev_r07_daily_revenue_verified","D03 verified daily revenue trend")
    with use_agent_context(loop.context): view = build_workbench_view(loop.context.analysis_state)
    assert view["verified_conclusions"] == []
    assert note["tool_receipt_ids"] == receipts and len(author.requests) == 1
    assert loop.context.analysis_state.accepted_answers == []
