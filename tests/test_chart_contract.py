import json
from data_agent.agent.context import use_agent_context

import pandas as pd

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_method_call,native_method_result
from data_agent.tools.registry import registry


def test_time_trend_rejects_identifier_axis(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context
    persist_original_data(loop,"pay", pd.DataFrame({
        "user_id": [101, 102, 103],
        "revenue": [10, 20, 30],
    }))

    with use_agent_context(ctx):
        result = json.loads(native_method_call(loop,"create_chart","line", data="pay", x_col="user_id", y_col="revenue", title="月度收入趋势"))

    assert result["code"] == "invalid_line_axis" and result["phase"] == "admission"
    assert "identifier" in result["error"].lower()


def test_valid_chart_writes_metadata_artifact(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context
    persist_original_data(loop,"pay", pd.DataFrame({
        "month": ["2026-03", "2026-04", "2026-05"],
        "revenue": [100, 150, 180],
    }))

    with use_agent_context(ctx):
        result = native_method_call(loop,"create_chart","bar", data="pay", x_col="month", y_col="revenue", title="收入月度对比")

    assert "Chart saved:" in str(result)
    metadata_files = list((cfg.sessions_resolved / loop.session_id / "charts").glob("*.json"))
    assert metadata_files, "expected chart metadata JSON"
    metadata = json.loads(metadata_files[0].read_text(encoding="utf-8"))
    assert metadata["validation_status"] == "valid"
    assert metadata["chart_type"] == "bar"
    assert metadata["dataset"] == "pay"
    assert metadata["x_col"] == "month"
    assert metadata["y_cols"] == ["revenue"]


def test_multi_metric_chart_warns_on_missing_metric_by_group(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context
    persist_original_data(loop,"pay", pd.DataFrame({
        "month": ["2026-03", "2026-04", "2026-05"],
        "revenue": [100, 150, 180],
        "users": [10, None, 18],
    }))

    with use_agent_context(ctx):
        result = native_method_call(loop,"create_chart","bar", data="pay", x_col="month", y_col="revenue,users", title="收入与用户数")

    assert "Chart saved:" in str(result)
    metadata_files = list((cfg.sessions_resolved / loop.session_id / "charts").glob("*.json"))
    metadata = json.loads(metadata_files[0].read_text(encoding="utf-8"))
    assert metadata["validation_status"] == "warning"
    assert any("missing" in w.lower() for w in metadata["validation_warnings"])


def test_chart_metadata_records_exploratory_purpose_by_default(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context
    persist_original_data(loop,"pay", pd.DataFrame({
        "month": ["2026-03", "2026-04"],
        "revenue": [100, 150],
    }))

    with use_agent_context(ctx):
        result = native_method_call(loop,"create_chart","bar", data="pay", x_col="month", y_col="revenue", title="收入对比")

    assert "Chart saved:" in str(result)
    metadata_files = list((cfg.sessions_resolved / loop.session_id / "charts").glob("*.json"))
    metadata = json.loads(metadata_files[0].read_text(encoding="utf-8"))
    assert metadata["purpose"] == "exploratory"
    assert metadata["evidence_ids"] == []


def _chart_note(loop,dataset,record):
    from tests.support.publication_records import _evidence_record_invoke
    native_method_result(loop,'describe_dataset',{'name':dataset})
    saved=_evidence_record_invoke(loop,dict(record,dataset=dataset,method='describe_dataset',
        tool_calls=['describe_dataset'],result_summary='Original chart basis',
        limitations=['Descriptive original only'],confidence='medium'),'direct')
    assert saved.get('saved'),saved


def test_chart_metadata_can_bind_evidence_ids(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context
    persist_original_data(loop,"pay", pd.DataFrame({
        "month": ["2026-03", "2026-04"],
        "revenue": [100, 150],
    }))
    _chart_note(loop,'pay',{"id": "ev_1", "claim": "March to April revenue comparison"})
    _chart_note(loop,'pay',{"id": "ev_2", "claim": "Revenue values are from pay dataset"})

    with use_agent_context(ctx):
        result = native_method_call(loop,"create_chart",
            "bar",
            data="pay",
            x_col="month",
            y_col="revenue",
            title="收入证据图",
            purpose="evidence",
            evidence_ids="ev_1, ev_2",
        )

    assert "Chart saved:" in str(result)
    metadata_files = list((cfg.sessions_resolved / loop.session_id / "charts").glob("*.json"))
    metadata = json.loads(metadata_files[0].read_text(encoding="utf-8"))
    assert metadata["purpose"] == "evidence"
    assert metadata["evidence_ids"] == ["ev_1", "ev_2"]


def test_evidence_or_insight_chart_requires_evidence_ids(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context

    with use_agent_context(ctx):
        result = json.loads(native_method_call(loop,"create_chart",
            "bar",
            data_json='[{"segment":"A","value":1}]',
            x_col="segment",
            y_col="value",
            title="Evidence chart",
            purpose="evidence",
        ))

    assert result["error_type"] == "chart_validation"
    assert "evidence_ids" in result["error"]


def test_grouped_bar_chart_handles_interval_axis_and_color_grouping(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context
    amounts = [3, 8, 40, 3, 8, 40]
    persist_original_data(loop,"dist", pd.DataFrame({
        "bucket": pd.cut(amounts, bins=[0, 6, 18, 50]),
        "period": ["before", "before", "before", "after", "after", "after"],
        "orders": [12, 8, 0, 9, 7, 3],
    }))
    _chart_note(loop,'dist',{"id": "ev_amount_distribution", "claim": "Distribution by period"})

    with use_agent_context(ctx):
        result = native_method_call(loop,"create_chart",
            "bar",
            data="dist",
            x_col="bucket",
            y_col="orders",
            color_col="period",
            title="Amount Distribution",
            purpose="insight",
            evidence_ids="ev_amount_distribution",
        )

    assert "Chart saved:" in str(result)
    chart_dir = cfg.sessions_resolved / loop.session_id / "charts"
    html = next(chart_dir.glob("*.html")).read_text(encoding="utf-8")
    assert '"name":"before"' in html
    assert '"name":"after"' in html
    assert "(0, 6]" in html
    metadata = json.loads(next(chart_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert metadata["color_col"] == "period"
    assert metadata["validation_status"] == "valid"


def test_line_chart_color_col_creates_grouped_traces(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context
    persist_original_data(loop,"daily", pd.DataFrame({
        "date": ["2026-05-01", "2026-05-02", "2026-05-01", "2026-05-02"],
        "company": ["internal", "internal", "external", "external"],
        "revenue": [10, 12, 7, 9],
    }))

    with use_agent_context(ctx):
        result = native_method_call(loop,"create_chart",
            "line",
            data="daily",
            x_col="date",
            y_col="revenue",
            color_col="company",
            title="Daily revenue trend",
        )

    assert "Chart saved:" in str(result)
    html = next((cfg.sessions_resolved / loop.session_id / "charts").glob("*.html")).read_text(encoding="utf-8")
    assert '"name":"internal"' in html
    assert '"name":"external"' in html


def test_line_chart_preserves_hours_with_explicit_sum(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context
    persist_original_data(loop,"orders", pd.DataFrame({
        "paid_at": [
            "2026-05-01 10:00:00",
            "2026-05-01 11:00:00",
            "2026-05-02 09:00:00",
        ],
        "revenue": [10, 15, 7],
    }))

    with use_agent_context(ctx):
        result = native_method_call(loop,"create_chart",
            "line",
            data="orders",
            x_col="paid_at",
            y_col="revenue",
            aggregation="sum",
            title="Daily revenue trend",
        )

    assert "Chart saved:" in str(result)
    chart_dir = cfg.sessions_resolved / loop.session_id / "charts"
    html = next(chart_dir.glob("*.html")).read_text(encoding="utf-8")
    metadata = json.loads(next(chart_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert "2026-05-01" in html
    assert "2026-05-02" in html
    assert "2026-05-01T10:00:00" in html
    assert metadata["aggregation"] == "sum_by_timestamp"
    assert "aggregation:sum" in metadata["transformations"]
    assert metadata["row_count"] == 3


def test_bar_chart_aggregates_duplicate_x_groups_for_multi_metric_comparison(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context
    persist_original_data(loop,"active_days", pd.DataFrame({
        "period": ["before", "before", "after", "after"],
        "active_days": [20, 16, 15, 17],
        "orders": [80, 60, 50, 46],
    }))

    with use_agent_context(ctx):
        result = native_method_call(loop,"create_chart",
            "bar",
            data="active_days",
            x_col="period",
            y_col="active_days,orders",
            aggregation="mean",
            title="Before after active payment days",
        )

    assert "Chart saved:" in str(result)
    chart_dir = cfg.sessions_resolved / loop.session_id / "charts"
    html = next(chart_dir.glob("*.html")).read_text(encoding="utf-8")
    metadata = json.loads(next(chart_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert '"x":["after","before"]' in html or '"x":["before","after"]' in html
    assert metadata["aggregation"] == "mean_by_x"
    assert "aggregation:mean" in metadata["transformations"]
    assert metadata["row_count"] == 2


def test_funnel_chart_uses_stage_value_labels(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context

    with use_agent_context(ctx):
        result = native_method_call(loop,"create_chart",
            "funnel",
            title="Conversion funnel",
            data_json='[{"stage":"曝光次数","value":1000},{"stage":"有效点击次数","value":12}]',
        )

    assert "Chart saved:" in str(result)
    html = next((cfg.sessions_resolved / loop.session_id / "charts").glob("*.html")).read_text(encoding="utf-8")
    assert "曝光次数" in html
    assert "有效点击次数" in html
    assert '"y":["曝光次数","有效点击次数"]' in html


def test_funnel_chart_accepts_chinese_step_value_keys(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context

    with use_agent_context(ctx):
        result = native_method_call(loop,"create_chart",
            "funnel",
            title="Overall ad funnel",
            data_json='[{"步骤":"① 曝光次数","数值":430785712},{"步骤":"② 有效点击次数","数值":5217534}]',
        )

    assert "Chart saved:" in str(result)
    html = next((cfg.sessions_resolved / loop.session_id / "charts").glob("*.html")).read_text(encoding="utf-8")
    assert "① 曝光次数" in html
    assert "② 有效点击次数" in html
    assert '"x":[430785712.0,5217534.0]' in html


def test_funnel_chart_rejects_unreadable_step_or_value_keys(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context

    with use_agent_context(ctx):
        result = json.loads(native_method_call(loop,"create_chart",
            "funnel",
            title="Bad funnel",
            data_json='[{"foo":"曝光","bar":100}]',
        ))

    assert result["error_type"] == "chart_validation"
    assert "funnel" in result["error"].lower()
    assert not (cfg.sessions_resolved / loop.session_id / "charts").exists()


def test_funnel_chart_rejects_mixed_revenue_stage(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context

    with use_agent_context(ctx):
        result = json.loads(native_method_call(loop,"create_chart",
            "funnel",
            title="Exposure to revenue",
            data_json='[{"stage":"曝光次数","value":430785712},{"stage":"有效点击","value":5217534},{"stage":"卖量收入","value":451286.73}]',
        ))

    assert result["error_type"] == "chart_validation"
    assert "revenue" in result["error"].lower() or "amount" in result["error"].lower()
    assert not (cfg.sessions_resolved / loop.session_id / "charts").exists()


def test_multi_metric_bar_with_different_scales_uses_normalized_single_axis(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context
    persist_original_data(loop,"metrics", pd.DataFrame({
        "company": ["internal", "external"],
        "revenue": [1000, 2000],
        "exposure": [200_000_000, 400_000_000],
        "clicks": [2_000_000, 3_000_000],
    }))

    with use_agent_context(ctx):
        result = native_method_call(loop,"create_chart",
            "bar",
            data="metrics",
            x_col="company",
            y_col="revenue,exposure,clicks",
            scale_mode="normalize",
            title="Metric total comparison",
        )

    assert "Chart saved:" in str(result)
    chart_dir = cfg.sessions_resolved / loop.session_id / "charts"
    html = next(chart_dir.glob("*.html")).read_text(encoding="utf-8")
    metadata = json.loads(next(chart_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert '"yaxis2"' not in html
    assert "Normalized value" in html
    assert "Original value" in html
    assert metadata["validation_status"] == "warning"
    assert any("normalized" in w.lower() for w in metadata["validation_warnings"])
    assert "scale:normalize" in metadata["transformations"]


def test_registry_web_result_includes_chart_artifact_for_saved_chart(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context

    with use_agent_context(ctx):
        result = native_method_result(loop,"create_chart", {
            "chart_type": "bar",
            "data_json": '[{"segment":"A","value":1}]',
            "x_col": "segment",
            "y_col": "value",
            "title": "Registry Chart",
        })

    web = result.to_web()
    assert web["artifacts"][0]["type"] == "chart"
    assert web["artifacts"][0]["path"].startswith("sessions/"+loop.session_id+"/charts/")
    assert web["artifacts"][0]["description"].startswith("Registry_Chart")


def test_scatter_rejects_non_numeric_axes(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context

    with use_agent_context(ctx):
        result = json.loads(native_method_call(loop,"create_chart",
            "scatter",
            data_json='[{"segment":"A","value":1},{"segment":"B","value":2}]',
            x_col="segment",
            y_col="value",
            title="Segment relationship",
        ))

    assert result["error_type"] == "chart_validation"
    assert "scatter" in result["error"].lower()
    assert "numeric" in result["error"].lower()


def test_observed_vs_fitted_title_rejects_single_series(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context

    with use_agent_context(ctx):
        result = json.loads(native_method_call(loop,"create_chart",
            "line",
            data_json='[{"day":1,"actual":0.20},{"day":2,"actual":0.12}]',
            x_col="day",
            y_col="actual",
            title="实际留存 vs 幂律拟合",
        ))

    assert result["error_type"] == "chart_validation"
    assert result["error_code"] == "comparison_requires_multiple_series"
    assert not (cfg.sessions_resolved / loop.session_id / "charts").exists()


def test_scatter_observed_vs_fitted_supports_multiple_y_series(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context

    with use_agent_context(ctx):
        result = native_method_call(loop,"create_chart",
            "scatter",
            data_json=(
                '[{"day":1,"actual":0.20,"power_fit":0.19},'
                '{"day":2,"actual":0.12,"power_fit":0.11}]'
            ),
            x_col="day",
            y_col="actual,power_fit",
            title="Actual retention vs fitted curve",
        )

    assert "Chart saved:" in str(result)
    html_path = next((cfg.sessions_resolved / loop.session_id / "charts").glob("*.html"))
    html = html_path.read_text(encoding="utf-8")
    assert '"name":"actual"' in html
    assert '"name":"power_fit"' in html
    assert html.count('"mode":"lines+markers"') == 2


def test_histogram_rejects_non_numeric_metric(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context

    with use_agent_context(ctx):
        result = json.loads(native_method_call(loop,"create_chart",
            "histogram",
            data_json='[{"company":"internal"},{"company":"external"}]',
            x_col="company",
            title="Company distribution",
        ))

    assert result["error_type"] == "chart_validation"
    assert "histogram" in result["error"].lower()
    assert "numeric" in result["error"].lower()


def test_rate_title_warns_when_metric_is_count_column(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context

    with use_agent_context(ctx):
        result = native_method_call(loop,"create_chart",
            "bar",
            data_json='[{"day":"2026-05-01","clicks":10},{"day":"2026-05-02","clicks":20}]',
            x_col="day",
            y_col="clicks",
            title="CTR trend",
        )

    assert "Chart saved:" in str(result)
    metadata = json.loads(next((cfg.sessions_resolved / loop.session_id / "charts").glob("*.json")).read_text(encoding="utf-8"))
    assert metadata["validation_status"] == "warning"
    assert any("rate" in w.lower() for w in metadata["validation_warnings"])


def test_pie_rejects_when_category_cardinality_is_high(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context
    rows = [{"game": f"g{i}"} for i in range(12)]

    with use_agent_context(ctx):
        result = native_method_call(loop,"create_chart",
            "pie",
            data_json=json.dumps(rows),
            x_col="game",
            title="Game share",
        )

    payload = json.loads(result)
    assert payload["error_code"] == "unreadable_pie_cardinality"
    assert not (cfg.sessions_resolved / loop.session_id / "charts").exists()


def test_create_chart_recovery_hint_does_not_suggest_mermaid_for_data_charts():
    tool = registry.get("create_chart")

    assert tool is not None
    assert "Mermaid" not in tool.recovery_hint


def test_chart_session_comes_from_each_real_call_context(engine):
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import current_session_id,use_agent_context
    from data_agent.tools.visualization import _save_chart
    import data_agent.tools.visualization as charts
    import plotly.graph_objects as go
    import pytest
    loop,cfg=engine
    other=AgentLoop(client=object(),session_id='other_chart_owner')
    assert not hasattr(charts,'set_chart_session') and not hasattr(charts,'_current_session_id')
    with use_agent_context(loop.context):
        assert current_session_id()==loop.session_id
        first=native_method_result(loop,'create_chart',{'chart_type':'bar',
            'data_json':'[{"group":"A","value":1}]','x_col':'group','y_col':'value','title':'First owned chart'})
    with use_agent_context(other.context):
        assert current_session_id()==other.session_id
        second=native_method_result(other,'create_chart',{'chart_type':'bar',
            'data_json':'[{"group":"B","value":2}]','x_col':'group','y_col':'value','title':'Second owned chart'})
    assert first.data['artifact_path'].startswith('sessions/'+loop.session_id+'/charts/')
    assert second.data['artifact_path'].startswith('sessions/'+other.session_id+'/charts/')
    before={str(p):p.read_bytes() for p in cfg.sessions_resolved.rglob('*') if p.is_file()}
    with use_agent_context(None):
        assert current_session_id()==''
        with pytest.raises(ValueError,match='owned session context'):
            _save_chart(go.Figure(go.Bar(x=['C'],y=[3])),'Ownerless chart')
    assert before=={str(p):p.read_bytes() for p in cfg.sessions_resolved.rglob('*') if p.is_file()}
    assert not (cfg.workspace_resolved/'charts').exists()
