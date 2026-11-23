"""验证时间对比可比性功能的测试。

覆盖：
1. analyze_period_structure — 时段结构分析
2. compare_period_structures — 时段结构可比性评估
3. compare_periods — 日均值输出和可比性警告
4. contribute_decomposition — 日均值归一化

运行: pytest tests/test_comparability.py
"""

import json

import numpy as np
import pandas as pd
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_method_call, native_operation_request
from data_agent.tools._utils import analyze_period_structure, compare_period_structures


def _reset_test_data(loop):
    """创建并注册测试数据集。"""
    np.random.seed(42)
    n = 30
    df = pd.DataFrame({
        "date": pd.date_range("2025-09-28", periods=n, freq="D"),
        "revenue": np.random.uniform(1000, 5000, n).round(2),
        "dau": np.random.randint(5000, 20000, n),
        "channel": np.random.choice(["organic", "paid"], n),
    })
    persist_original_data(loop, "test", df)


# ── analyze_period_structure 测试 ─────────────────────────
def test_7day_period():
    """7天时段：应包含5个工作日和2个周末日。"""
    # 2025-10-06 (Mon) ~ 2025-10-12 (Sun)
    struct = analyze_period_structure(
        pd.Timestamp("2025-10-06"), pd.Timestamp("2025-10-12")
    )
    assert struct["day_count"] == 7, f"day_count should be 7, got {struct['day_count']}"
    assert struct["weekday_count"] == 5, f"weekday_count should be 5, got {struct['weekday_count']}"
    assert struct["weekend_count"] == 2, f"weekend_count should be 2, got {struct['weekend_count']}"
    assert len(struct["dates"]) == 7, f"dates should have 7 entries"
    assert struct["dates"][0]["dow"] == "Monday"
    assert struct["dates"][6]["dow"] == "Sunday"
    assert struct["dates"][5]["is_weekend"] is True  # Saturday


def test_3day_period():
    """3天时段：应正确计算天数和日期列表。"""
    # 2025-09-28 (Sun) ~ 2025-09-30 (Tue)
    struct = analyze_period_structure(
        pd.Timestamp("2025-09-28"), pd.Timestamp("2025-09-30")
    )
    assert struct["day_count"] == 3, f"day_count should be 3, got {struct['day_count']}"
    assert struct["weekend_count"] == 1, f"weekend_count should be 1, got {struct['weekend_count']}"
    assert struct["dates"][0]["dow"] == "Sunday"
    assert struct["dates"][2]["dow"] == "Tuesday"


def test_single_day():
    """单天时段。"""
    struct = analyze_period_structure(
        pd.Timestamp("2025-10-01"), pd.Timestamp("2025-10-01")
    )
    assert struct["day_count"] == 1, f"day_count should be 1, got {struct['day_count']}"
    assert "dates" in struct


def test_long_period_omits_dates():
    """超过31天的时段应省略逐日列表。"""
    struct = analyze_period_structure(
        pd.Timestamp("2025-01-01"), pd.Timestamp("2025-12-31")
    )
    assert struct["day_count"] == 365
    assert "dates" not in struct, "dates should be omitted for periods > 31 days"
    assert "dates_note" in struct


# ── compare_period_structures 测试 ────────────────────────
def test_equal_lengths():
    """等长时段应标记 lengths_equal=True，无警告。"""
    sa = analyze_period_structure(pd.Timestamp("2025-10-06"), pd.Timestamp("2025-10-12"))
    sb = analyze_period_structure(pd.Timestamp("2025-10-13"), pd.Timestamp("2025-10-19"))
    comp = compare_period_structures(sa, sb)
    assert comp["lengths_equal"] is True, "lengths should be equal"
    assert comp["daily_avg_recommended"] is False, "daily_avg should not be recommended"
    assert len(comp["warnings"]) == 0, f"should have no warnings, got {comp['warnings']}"


def test_different_lengths():
    """不等长时段应有警告并推荐日均值。"""
    sa = analyze_period_structure(pd.Timestamp("2025-09-28"), pd.Timestamp("2025-09-30"))
    sb = analyze_period_structure(pd.Timestamp("2025-10-01"), pd.Timestamp("2025-10-07"))
    comp = compare_period_structures(sa, sb)
    assert comp["lengths_equal"] is False, "lengths should not be equal"
    assert comp["daily_avg_recommended"] is True, "daily_avg should be recommended"
    assert len(comp["warnings"]) >= 1, "should have at least 1 warning"
    assert "3 days" in comp["warnings"][0] and "7 days" in comp["warnings"][0]


def test_same_length_diff_composition():
    """等长但星期构成不同的时段应有结构偏差警告。"""
    # Mon-Wed (3 weekday, 0 weekend)
    sa = analyze_period_structure(pd.Timestamp("2025-10-06"), pd.Timestamp("2025-10-08"))
    # Fri-Sun (1 weekday, 2 weekend)
    sb = analyze_period_structure(pd.Timestamp("2025-10-10"), pd.Timestamp("2025-10-12"))
    comp = compare_period_structures(sa, sb)
    assert comp["lengths_equal"] is True, "lengths should be equal"
    assert comp["weekday_ratio_diff"] > 0.1, f"should detect composition diff, got {comp['weekday_ratio_diff']}"
    assert any("ratio" in w for w in comp["warnings"]), "should warn about composition"


# ── compare_periods 工具测试 ──────────────────────────────
def test_compare_periods_daily_avg(engine):
    """3天 vs 7天对比应输出日均值和可比性警告。"""
    loop, _ = engine
    _reset_test_data(loop)
    native_operation_request(loop, '比较test的revenue/dau，窗口为2025-09-28~2025-09-30与2025-10-01~2025-10-07，保日均、全部期间值及可比性局限。', ['compare_periods'])

    result_str = native_method_call(loop, 'compare_periods',
        "test",
        date_col="date",
        metrics="revenue,dau",
        period_a="2025-09-28~2025-09-30",
        period_b="2025-10-01~2025-10-07",
    )
    result = json.loads(result_str)

    # 基本结构检查
    assert "comparability" in result, "should have comparability block"
    assert result["period_a"]["day_count"] == 3, f"period_a day_count should be 3"
    assert result["period_b"]["day_count"] == 7, f"period_b day_count should be 7"
    assert "dates" in result["period_a"], "period_a should have dates"
    assert "dates" in result["period_b"], "period_b should have dates"

    # 可比性警告
    assert len(result["comparability"]["warnings"]) >= 1, "should have comparability warnings"
    assert result["comparability"]["daily_avg_recommended"] is True

    # 日均值字段
    for col in ["revenue", "dau"]:
        m = result["metrics"][col]
        assert "daily_avg_a" in m, f"{col} should have daily_avg_a"
        assert "daily_avg_b" in m, f"{col} should have daily_avg_b"
        assert "daily_avg_diff" in m, f"{col} should have daily_avg_diff"
        assert "daily_avg_change_pct" in m, f"{col} should have daily_avg_change_pct"

        # 日均值计算正确性
        expected_da = m["period_a"] / 3
        expected_db = m["period_b"] / 7
        assert abs(m["daily_avg_a"] - expected_da) < 0.01, f"{col} daily_avg_a mismatch"
        assert abs(m["daily_avg_b"] - expected_db) < 0.01, f"{col} daily_avg_b mismatch"



def test_compare_periods_equal_lengths(engine):
    """等长时段对比应有日均值但标记不需要特别关注。"""
    loop, _ = engine
    _reset_test_data(loop)
    native_operation_request(loop, '比较test的revenue，窗口为2025-09-28~2025-10-04与2025-10-05~2025-10-11，保日均和期间总值。', ['compare_periods'])

    result_str = native_method_call(loop, 'compare_periods',
        "test",
        date_col="date",
        metrics="revenue",
        period_a="2025-09-28~2025-10-04",
        period_b="2025-10-05~2025-10-11",
    )
    result = json.loads(result_str)

    assert result["comparability"]["lengths_equal"] is True
    assert result["comparability"]["daily_avg_recommended"] is False
    # 等长时日均值仍然输出
    assert "daily_avg_a" in result["metrics"]["revenue"]


def test_compare_periods_dimension_path(engine):
    """dimension 分组路径也应有日均值。"""
    loop, _ = engine
    _reset_test_data(loop)
    native_operation_request(loop, '按test.channel比较revenue，窗口为2025-09-28~2025-09-30与2025-10-01~2025-10-07，逐组保日均及原值。', ['compare_periods'])

    result_str = native_method_call(loop, 'compare_periods',
        "test",
        date_col="date",
        metrics="revenue",
        period_a="2025-09-28~2025-09-30",
        period_b="2025-10-01~2025-10-07",
        dimensions="channel",
    )
    result = json.loads(result_str)

    assert "comparability" in result
    assert result["period_a"]["day_count"] == 3
    assert result["period_b"]["day_count"] == 7

    for comp_row in result["comparisons"]:
        assert "daily_avg_a" in comp_row["revenue"], "dimension path should have daily_avg_a"
        assert "daily_avg_b" in comp_row["revenue"], "dimension path should have daily_avg_b"



# ── contribute_decomposition 测试 ─────────────────────────
def test_contribute_daily_normalized(engine):
    """不等时段的贡献度分解应包含 daily_normalized 块。"""
    loop, _ = engine
    _reset_test_data(loop)
    native_operation_request(loop, '按test.channel以sum分解revenue变化，窗口为2025-09-28~2025-09-30与2025-10-01~2025-10-07，保日均归一化与可比性局限。', ['contribute_decomposition'])

    result = native_method_call(loop, 'contribute_decomposition',
        "test",
        metric="revenue",
        dimension="channel",
        date_col="date",
        period_a="2025-09-28~2025-09-30",
        period_b="2025-10-01~2025-10-07",
        agg_func="sum",
    )

    data = result.data

    assert "comparability" in data, "should have comparability"
    assert data["comparability"]["daily_avg_recommended"] is True
    assert "daily_normalized" in data, "should have daily_normalized block"
    assert "daily_avg_a" in data["daily_normalized"]
    assert "daily_avg_b" in data["daily_normalized"]

    # 时段结构
    assert data["period_a"]["day_count"] == 3
    assert data["period_b"]["day_count"] == 7

    # CLI summary 应包含可比性警告
    assert "可比性" in result.summary, "summary should mention comparability"



def test_contribute_equal_lengths(engine):
    """等时段贡献度分解不应有 daily_normalized。"""
    loop, _ = engine
    _reset_test_data(loop)
    native_operation_request(loop, '按test.channel以sum分解revenue变化，窗口为2025-09-28~2025-10-04与2025-10-05~2025-10-11，保原期间值。', ['contribute_decomposition'])

    result = native_method_call(loop, 'contribute_decomposition',
        "test",
        metric="revenue",
        dimension="channel",
        date_col="date",
        period_a="2025-09-28~2025-10-04",
        period_b="2025-10-05~2025-10-11",
        agg_func="sum",
    )

    data = result.data

    assert "comparability" in data
    assert data["comparability"]["lengths_equal"] is True
    assert "daily_normalized" not in data, "equal lengths should not have daily_normalized"



# ── 当前完整结果字段 ──────────────────────────────────────
def test_retained_period_result_fields(engine):
    """当前真实结果保完整期间字段及原数值定义。"""
    loop, _ = engine
    _reset_test_data(loop)
    native_operation_request(loop, '比较test.revenue在2025-09-28~2025-09-30和2025-10-01~2025-10-07的期间值、差值及变化率，保原范围、天数和行数。', ['compare_periods'])

    result_str = native_method_call(loop, 'compare_periods',
        "test",
        date_col="date",
        metrics="revenue",
        period_a="2025-09-28~2025-09-30",
        period_b="2025-10-01~2025-10-07",
    )
    result = json.loads(result_str)

    # 当前方法完整结果字段
    assert "period_a" in result
    assert "period_b" in result
    assert "label" in result["period_a"]
    assert "range" in result["period_a"]
    assert "rows" in result["period_a"]
    assert "metrics" in result
    assert "period_a" in result["metrics"]["revenue"]
    assert "period_b" in result["metrics"]["revenue"]
    assert "diff" in result["metrics"]["revenue"]
    assert "change_pct" in result["metrics"]["revenue"]
