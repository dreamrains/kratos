import json

import pandas as pd
import pytest

from data_agent.tools.chart_contract import ChartContractResult, infer_chart_value_role
from tests.test_trusted_publication_semantics import engine


def _chart_files(directory):
    return {p.relative_to(directory).as_posix():p.read_bytes()
            for p in directory.rglob('*') if p.is_file()}


@pytest.fixture
def chart_originals(engine):
    loop,cfg=engine
    return _chart_files(cfg.sessions_resolved/loop.session_id/'charts')


def _create_chart_in_session(engine, **kwargs):
    from tests.support.publication_runtime import native_method_result
    loop,cfg=engine
    result=native_method_result(loop,'create_chart',kwargs).summary
    return result,cfg.sessions_resolved/loop.session_id/'charts'


def test_numeric_values_remain_numeric_without_inferring_their_business_role():
    series = pd.Series([200000000000000001, 200000000000000002])

    assert infer_chart_value_role(series)=='measure'


def test_numeric_amount_is_a_measure():
    assert infer_chart_value_role(pd.Series([10.5, 12.0])) == "measure"


def test_explicit_identifier_count_applies_even_to_unique_chart_groups(tmp_path,engine):
    rows = [{"group":"a", "user_id":1001}, {"group":"b", "user_id":1002}]
    result, chart_dir = _create_chart_in_session(
        engine, chart_type="bar", data_json=json.dumps(rows),
        x_col="group", y_col="user_id", aggregation="count", title="Users per group",
    )
    assert "Chart saved:" in str(result)
    metadata = json.loads(next(chart_dir.glob("*.json")).read_text(encoding="utf8"))
    values = metadata["figure"]["data"][0]["y"]
    if isinstance(values, dict):
        import base64
        import numpy as np
        values = np.frombuffer(base64.b64decode(values["bdata"]), dtype=values["dtype"]).tolist()
    assert values == [1, 1]
    assert "aggregation:count" in metadata["transformations"]


def test_parseable_dates_are_time():
    assert infer_chart_value_role(
        pd.Series(["2026-05-01", "2026-05-02"]),
    ) == "time"


def test_low_cardinality_text_is_category():
    assert infer_chart_value_role(pd.Series(["A", "B", "A"])) == "category"


def test_line_axis_numeric_strings_use_the_same_finite_coordinate_boundary():
    from data_agent.tools.chart_contract import validate_chart_request
    for values in ([1, 2, float('inf')], ['1', '2', 'inf']):
        source = pd.DataFrame({'user_id': values, 'value': [10, 20, 30]})
        original = source.copy(deep=True)
        result = validate_chart_request(source, 'line', 'user_id', ['value'])
        assert result.error_code == 'invalid_numeric_line_axis'
        pd.testing.assert_frame_equal(source, original)
    result = validate_chart_request(pd.DataFrame({'x': ['2', '1', '3'], 'value': [20, 10, 30]}),
                                    'line', 'x', ['value'])
    assert result.valid and result.dataframe.x.tolist() == [2, 1, 3]


def test_contract_result_is_valid_only_without_error():
    valid = ChartContractResult(dataframe=pd.DataFrame({"value": [1]}))
    invalid = ChartContractResult(
        dataframe=pd.DataFrame({"value": [1]}),
        error="invalid measure",
    )

    assert valid.valid is True
    assert invalid.valid is False


def test_high_cardinality_numeric_identifier_bar_is_rejected_without_artifacts(tmp_path,engine,chart_originals):
    rows = [
        {"user_id": 200000000000000000 + i, "before": i + 1, "after": i + 2}
        for i in range(62)
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="bar",
        data_json=json.dumps(rows),
        x_col="user_id",
        y_col="before,after",
        title="Before and after by user",
    )

    payload = json.loads(result)
    assert payload["error_type"] == "chart_validation"
    assert payload['error_code']=='invalid_bar_axis'
    assert {item["chart_type"] for item in payload["recovery_options"]} >= {
        "scatter",
        'histogram',
    }
    assert _chart_files(chart_dir)==chart_originals


def test_high_cardinality_text_bar_is_rejected_without_artifacts(tmp_path,engine,chart_originals):
    rows = [{"segment": f"segment-{i}", "value": i + 1} for i in range(41)]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="bar",
        data_json=json.dumps(rows),
        x_col="segment",
        y_col="value",
        title="Value by segment",
    )

    assert json.loads(result)["error_code"] == "unreadable_category_axis"
    assert _chart_files(chart_dir)==chart_originals


def test_low_cardinality_numeric_identifier_bar_uses_category_axis(tmp_path,engine):
    rows = [
        {"user_id": 200000000000000001, "revenue": 10},
        {"user_id": 200000000000000002, "revenue": 20},
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="bar",
        data_json=json.dumps(rows),
        x_col="user_id",
        y_col="revenue",
        title="Revenue by selected user",
    )

    assert "Chart saved:" in str(result)
    html = next(chart_dir.glob("*.html")).read_text(encoding="utf-8")
    metadata = json.loads(
        next(chart_dir.glob("*.json")).read_text(encoding="utf-8")
    )
    assert '"x":["200000000000000001","200000000000000002"]' in html
    assert '"type":"category"' in html
    assert metadata['semantic_roles']['user_id']=='category'
    assert 'low_cardinality_numeric_to_category' in metadata['transformations']


def test_measure_vs_measure_bar_is_rejected_without_artifacts(tmp_path,engine,chart_originals):
    rows = [
        {"bounce_count": value, "confirm_per_person": 0.5 + value / 10_000}
        for value in range(172, 4271, 137)
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="bar",
        data_json=json.dumps(rows),
        x_col="bounce_count",
        y_col="confirm_per_person",
        title="Bounce count vs confirmation",
    )

    payload = json.loads(result)
    assert payload["error_code"] == "invalid_bar_axis"
    assert {item["chart_type"] for item in payload["recovery_options"]} >= {
        "scatter",
        "histogram",
    }
    assert _chart_files(chart_dir)==chart_originals


def test_scatter_drops_incomplete_pairs_and_records_plot_counts(tmp_path,engine):
    rows = [
        {"bounce_count": value, "confirm_per_person": 0.5 + value / 10_000}
        for value in range(172, 4271, 137)
    ] + [{"bounce_count": None, "confirm_per_person": None}]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="scatter",
        data_json=json.dumps(rows),
        x_col="bounce_count",
        y_col="confirm_per_person",
        title="Bounce count vs confirmation",
    )

    assert "Chart saved:" in str(result)
    metadata = json.loads(
        next(chart_dir.glob("*.json")).read_text(encoding="utf-8")
    )
    assert metadata["source_row_count"] == len(rows)
    assert metadata["plotted_row_count"] == len(rows) - 1
    assert metadata["dropped_row_count"] == 1
    assert metadata["dropped_missing_fields"] == [
        "bounce_count",
        "confirm_per_person",
    ]
    assert "drop_missing_required_fields" in metadata["transformations"]


def test_mostly_non_numeric_measure_is_rejected(tmp_path,engine,chart_originals):
    rows = [
        {"segment": "A", "value": "bad"},
        {"segment": "B", "value": 2},
        {"segment": "C", "value": "also bad"},
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="bar",
        data_json=json.dumps(rows),
        x_col="segment",
        y_col="value",
        title="Bad measure",
    )

    payload = json.loads(result)
    assert payload["error_code"] == "invalid_measure"
    assert _chart_files(chart_dir)==chart_originals


def test_duplicate_bar_categories_require_explicit_aggregation(tmp_path,engine,chart_originals):
    rows = [
        {"period": "before", "value": 10},
        {"period": "before", "value": 20},
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="bar",
        data_json=json.dumps(rows),
        x_col="period",
        y_col="value",
        title="Period value",
    )

    payload = json.loads(result)
    assert payload["error_code"] == "aggregation_required"
    assert {item["aggregation"] for item in payload["recovery_options"]} == {
        "sum",
        "mean",
        "median",
        "count",
    }
    assert _chart_files(chart_dir)==chart_originals


def test_duplicate_date_line_requires_explicit_aggregation(tmp_path,engine,chart_originals):
    rows = [
        {"paid_at": "2026-05-01 10:00:00", "revenue": 10},
        {"paid_at": "2026-05-01 10:00:00", "revenue": 20},
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="line",
        data_json=json.dumps(rows),
        x_col="paid_at",
        y_col="revenue",
        title="Timestamp revenue",
    )

    assert json.loads(result)["error_code"] == "aggregation_required"
    assert _chart_files(chart_dir)==chart_originals


def test_divergent_multi_metric_bar_requires_explicit_scale_mode(tmp_path,engine,chart_originals):
    rows = [
        {"segment": "A", "revenue": 100, "exposure": 200_000_000},
        {"segment": "B", "revenue": 200, "exposure": 400_000_000},
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="bar",
        data_json=json.dumps(rows),
        x_col="segment",
        y_col="revenue,exposure",
        title="Revenue and exposure",
    )

    assert json.loads(result)["error_code"] == "scale_mode_required"
    assert _chart_files(chart_dir)==chart_originals


def test_stacked_bar_duplicate_groups_require_explicit_aggregation(tmp_path,engine,chart_originals):
    rows = [
        {"segment": "A", "period": "before", "value": 10},
        {"segment": "A", "period": "before", "value": 20},
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="stacked_bar",
        data_json=json.dumps(rows),
        x_col="segment",
        y_col="value",
        color_col="period",
        title="Stacked period value",
    )

    assert json.loads(result)["error_code"] == "aggregation_required"
    assert _chart_files(chart_dir)==chart_originals


def test_line_explicit_numeric_axis_preserves_source_values_regardless_of_name(tmp_path,engine):
    rows = [{"user_id": i, "value": i * 2} for i in range(1, 8)]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="line",
        data_json=json.dumps(rows),
        x_col="user_id",
        y_col="value",
        title="User values",
    )

    assert 'Chart saved:' in str(result)
    metadata=json.loads(next(chart_dir.glob('*.json')).read_text(encoding='utf-8'))
    from tests.support.chart_publication import _chart_aggregation_values as array_values
    trace=metadata['figure']['data'][0]
    assert array_values(trace['x'])==list(range(1,8)) and array_values(trace['y'])==list(range(2,15,2))


def test_line_rejects_high_cardinality_unordered_category_axis(tmp_path,engine,chart_originals):
    rows = [{"label": f"label-{i}", "value": i + 1} for i in range(41)]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="line",
        data_json=json.dumps(rows),
        x_col="label",
        y_col="value",
        title="Values",
    )

    assert json.loads(result)["error_code"] == "invalid_line_axis"
    assert _chart_files(chart_dir)==chart_originals


def test_scatter_accepts_explicit_numeric_axis_without_business_role_guess(tmp_path,engine):
    rows = [
        {"user_id": 1001, "revenue": 10},
        {"user_id": 1002, "revenue": 20},
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="scatter",
        data_json=json.dumps(rows),
        x_col="user_id",
        y_col="revenue",
        title="User revenue relationship",
    )

    assert 'Chart saved:' in str(result)
    metadata=json.loads(next(chart_dir.glob('*.json')).read_text(encoding='utf-8'))
    from tests.support.chart_publication import _chart_aggregation_values as array_values
    trace=metadata['figure']['data'][0]
    assert array_values(trace['x'])==[1001,1002] and array_values(trace['y'])==[10,20]


def test_scatter_rejects_mostly_non_numeric_axis(tmp_path,engine,chart_originals):
    rows = [
        {"input": "bad", "output": 10},
        {"input": 2, "output": 20},
        {"input": "also bad", "output": 30},
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="scatter",
        data_json=json.dumps(rows),
        x_col="input",
        y_col="output",
        title="Input output relationship",
    )

    assert json.loads(result)["error_code"] == "invalid_scatter_measure"
    assert _chart_files(chart_dir)==chart_originals


def test_histogram_numeric_identifier_name_does_not_ban_the_original_values(tmp_path,engine):
    rows = [{"order_id": 10001}, {"order_id": 10002}]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="histogram",
        data_json=json.dumps(rows),
        x_col="order_id",
        title="Order distribution",
    )

    assert "Chart saved:" in result and "exploratory" in result
    metadata=json.loads(next(chart_dir.glob('*.json')).read_text('utf-8'))
    from tests.support.chart_publication import _chart_aggregation_values
    assert metadata['semantic_roles']['order_id']=='measure'
    assert _chart_aggregation_values(metadata['figure']['data'][0]['x'])==[10001,10002]


def test_histogram_rejects_mostly_non_numeric_values(tmp_path,engine,chart_originals):
    rows = [{"value": "bad"}, {"value": 2}, {"value": "also bad"}]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="histogram",
        data_json=json.dumps(rows),
        x_col="value",
        title="Value distribution",
    )

    assert json.loads(result)["error_code"] == "invalid_histogram_measure"
    assert _chart_files(chart_dir)==chart_originals


def test_histogram_without_numeric_columns_is_rejected_before_save(tmp_path,engine,chart_originals):
    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="histogram",
        data_json=json.dumps([{"label": "A"}, {"label": "B"}]),
        title="Distribution",
    )

    assert json.loads(result)["error_code"] == "non_renderable_figure"
    assert _chart_files(chart_dir)==chart_originals


def test_box_uses_x_as_category_and_y_as_measure(tmp_path,engine):
    rows = [
        {"period": "before", "value": 10},
        {"period": "before", "value": 20},
        {"period": "after", "value": 12},
        {"period": "after", "value": 18},
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="box",
        data_json=json.dumps(rows),
        x_col="period",
        y_col="value",
        title="Value distribution",
    )

    assert "Chart saved:" in str(result)
    html = next(chart_dir.glob("*.html")).read_text(encoding="utf-8")
    assert '"x":["before","before","after","after"]' in html
    assert '"y":[10,20,12,18]' in html


def test_pie_uses_category_labels_and_supplied_measure(tmp_path,engine):
    rows = [
        {"segment": "A", "revenue": 100},
        {"segment": "B", "revenue": 20},
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="pie",
        data_json=json.dumps(rows),
        x_col="segment",
        y_col="revenue",
        title="Revenue share",
    )

    assert "Chart saved:" in str(result)
    html = next(chart_dir.glob("*.html")).read_text(encoding="utf-8")
    assert '"labels":["A","B"]' in html
    assert '"values":[100,20]' in html


def test_pie_rejects_negative_measure(tmp_path,engine,chart_originals):
    rows = [
        {"segment": "A", "profit": 10},
        {"segment": "B", "profit": -5},
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="pie",
        data_json=json.dumps(rows),
        x_col="segment",
        y_col="profit",
        title="Profit share",
    )

    assert json.loads(result)["error_code"] == "invalid_pie_measure"
    assert _chart_files(chart_dir)==chart_originals


def test_pie_rejects_high_cardinality_instead_of_silent_top_ten(tmp_path,engine,chart_originals):
    rows = [{"segment": f"S{i}"} for i in range(12)]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="pie",
        data_json=json.dumps(rows),
        x_col="segment",
        title="Segment share",
    )

    assert json.loads(result)["error_code"] == "unreadable_pie_cardinality"
    assert _chart_files(chart_dir)==chart_originals


def test_heatmap_uses_only_explicit_numeric_columns(tmp_path,engine):
    rows = [
        {"a": 1, "b": 2, "unrelated": 99},
        {"a": 2, "b": 4, "unrelated": 98},
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="heatmap",
        data_json=json.dumps(rows),
        x_col="a",
        y_col="b",
        title="A and B correlation",
    )

    assert "Chart saved:" in str(result)
    html = next(chart_dir.glob("*.html")).read_text(encoding="utf-8")
    assert "unrelated" not in html


def test_empty_chart_spec_is_rejected_before_save(tmp_path,engine,chart_originals):
    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="bar",
        data_json='[{"label":"A"}]',
        title="Empty bar",
    )

    payload = json.loads(result)
    assert payload["error_code"] == "non_renderable_figure"
    assert _chart_files(chart_dir)==chart_originals


def test_constant_heatmap_is_rejected_before_save(tmp_path,engine,chart_originals):
    rows = [
        {"a": 1, "b": 2},
        {"a": 1, "b": 2},
    ]

    result, chart_dir = _create_chart_in_session(
        engine,
        chart_type="heatmap",
        data_json=json.dumps(rows),
        x_col="a",
        y_col="b",
        title="Constant correlation",
    )

    assert json.loads(result)["error_code"] == "non_renderable_figure"
    assert _chart_files(chart_dir)==chart_originals
