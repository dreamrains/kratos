from tests.support.publication_runtime import _NativeProductModel
import json
import pytest
from data_agent.agent.context import use_agent_context

import pandas as pd

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_method_call,native_method_result
from data_agent.tools.registry import registry


def test_numeric_named_axis_preserves_values_and_does_not_get_a_time_window_from_title(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context
    persist_original_data(loop,"pay", pd.DataFrame({
        "user_id": [101, 102, 103],
        "revenue": [10, 20, 30],
    }))

    with use_agent_context(ctx):
        result = native_method_call(loop,'create_chart','line',data='pay',x_col='user_id',y_col='revenue',title='月度收入趋势')

    assert 'Chart saved:' in str(result)
    metadata=json.loads(next((cfg.sessions_resolved/loop.session_id/'charts').glob('*.json')).read_text(encoding='utf-8'))
    from tests.support.chart_publication import _chart_aggregation_values
    trace=metadata['figure']['data'][0]
    assert _chart_aggregation_values(trace['x'])==[101,102,103]
    assert _chart_aggregation_values(trace['y'])==[10,20,30]
    assert metadata['title']=='月度收入趋势' and not metadata.get('time_scope')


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
    from html.parser import HTMLParser
    class ScriptSources(HTMLParser):
        def __init__(self):super().__init__();self.sources=[]
        def handle_starttag(self,tag,attrs):
            if tag=='script' and (source:=dict(attrs).get('src')):self.sources.append(source)
    # The actual retained HTML must also open after download, without the
    # running service's /static tree or a network library dependency.
    html=(cfg.sessions_resolved/loop.session_id/'charts'/metadata['filename']).read_text('utf-8')
    parsed=ScriptSources();parsed.feed(html)
    assert parsed.sources==[] and 'Plotly.newPlot' in html and 'plotly.js v' in html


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
    assert not list((cfg.sessions_resolved / loop.session_id / "charts").rglob("*"))


def test_funnel_chart_rejects_original_fractional_stage_count(tmp_path,engine):
    loop,cfg=engine;ctx=loop.context

    with use_agent_context(ctx):
        result = json.loads(native_method_call(loop,"create_chart",
            "funnel",
            title="Exposure to revenue",
            data_json='[{"stage":"曝光次数","value":430785712},{"stage":"有效点击","value":5217534},{"stage":"卖量收入","value":451286.73}]',
        ))

    assert result["error_type"] == "chart_validation"
    assert "finite nonnegative integer" in result["error"]
    assert not list((cfg.sessions_resolved / loop.session_id / "charts").rglob("*"))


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


def test_observed_vs_fitted_title_rejects_single_series_at_publication(tmp_path,engine,monkeypatch):
    from plotly.graph_objects import Figure
    from tests.support.component_drafts import component_snapshot, compose_component
    from tests.support.audit_return import bind, document
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.request_context import current_request_root
    loop,cfg=engine;ctx=loop.context
    def unavailable(*args, **kwargs): raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(Figure, 'to_image', unavailable)
    persist_original_data(loop, 'series', pd.DataFrame({'day':[1,2], 'actual':[0.20,0.12]}))
    native_operation_request(loop, '绘制实际留存 vs 幂律拟合，实际和拟合必须分别真实存在。',
        ['describe_dataset','create_chart'])
    measured,_=native_tool_receipt(loop,'registry','describe_dataset',{'name':'series'})
    receipt=next(row for row in ctx.analysis_state.tool_receipts if row['id']==measured)
    claims,_=read_products(ctx.analysis_state,receipt)
    evidence=claims[0]['id']
    from data_agent.agent.publication.runtime import publication_prompt
    publication_prompt(loop)
    with use_agent_context(ctx):
        result=native_method_result(loop,'create_chart',{'chart_type':'line','data':'series',
            'x_col':'day','y_col':'actual','title':'实际留存 vs 幂律拟合',
            'purpose':'evidence','evidence_ids':evidence})
    assert not result.is_error and result.artifacts
    snapshot=component_snapshot(loop)
    artifact=next(row for row in snapshot.as_dict()['artifacts'] if row['target']['tool']=='create_chart')
    presentation=artifact['target']['chart_binding']['presentation']
    assert [row['name'] for row in presentation['series']]==['actual']
    assert presentation['scale_series'][0]['raw']==[0.20,0.12]
    observed=[]
    def review(request):
        observed.append(request)
        chart=next(part for part in request['parts'] if part.get('purpose')=='chart_presentation')
        actual=chart['chart_presentation']
        assert {key:value for key,value in actual.items() if key not in {'series','axes'}}=={
            key:value for key,value in presentation.items() if key not in {'series','axes'}}
        assert actual['series'][0]['x']==[1,2] and actual['series'][0]['y']==[0.20,0.12]
        assert chart['chart_artifact']['metadata_sha256']==artifact['target']['chart_binding']['metadata_sha256']
        return bind(request,document(request,[{'part_id':part['part_id'],
            'disposition':'gap' if part.get('purpose')=='chart_presentation' else 'accept',
            'reason':'缺少独立真实拟合系列' if part.get('purpose')=='chart_presentation' else '保独立结果'}
            for part in request['parts']]))
    rid=current_request_root(ctx.analysis_state,loop.messages)['id']; aid=artifact['id']
    answer=compose_component(PublicationService(snapshot,auditor=review),
        sections=[{'requirement_ids':[rid],'parts':[{'kind':'artifact','ref':aid},{'kind':'claim','ref':evidence}]}],
        selected={('artifact',aid):[rid],('claim',evidence):[rid]}).as_dict()
    assert len(observed)==1
    assert not any(row['kind']=='artifact' and row.get('ref')==aid and row['disposition']=='accepted' for row in answer['render_trace'])
    assert any(row['kind']=='claim' and row.get('ref')==evidence and row['disposition']=='accepted' for row in answer['render_trace'])
    assert next(row for row in answer['requirement_outcomes'] if row['requirement_id']==rid)['status']!='answered'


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
            scatter_mode="lines+markers",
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
    """The original count/rate oracle now belongs to the once semantic audit."""
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.request_context import current_request_root
    from data_agent.tools.chart_contract import _plot_array_values
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.support.component_drafts import component_snapshot,compose_component
    from tests.support.audit_return import bind,document
    loop,cfg=engine
    rows=json.loads('[{"day":"2026-05-01","clicks":10},{"day":"2026-05-02","clicks":20}]')
    persist_original_data(loop,'count_source',pd.DataFrame(rows))
    native_operation_request(loop,'clicks contains counts 10 and 20, not a click-through rate. Draw the original observations; do not publish a misleading rate title.',
        ['describe_dataset','create_chart'])
    producer_id,description=native_tool_receipt(loop,'registry','describe_dataset',{'name':'count_source','record_count':True})
    assert producer_id and description['shape']['rows']==2
    producer=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==producer_id)
    proof=read_products(loop.context.analysis_state,producer)[0][0]
    runtime.publication_prompt(loop)
    rid,result=native_tool_receipt(loop,'registry','create_chart',{'chart_type':'bar','data':'count_source',
        'x_col':'day','y_col':'clicks','title':'CTR trend','purpose':'evidence','evidence_ids':proof['id']},result_kind='tool')
    assert rid and not result.is_error
    metadata_path=cfg.sessions_resolved/loop.session_id/result.data['chart_metadata_ref']
    raw=metadata_path.read_bytes();metadata=json.loads(raw)
    assert metadata['title']=='CTR trend'
    assert _plot_array_values(metadata['figure']['data'][0]['y'])==[10,20]
    assert not any('rate' in w.lower() for w in metadata['validation_warnings'])
    snapshot=component_snapshot(loop)
    artifact,=[row for row in snapshot.as_dict()['artifacts'] if row['target']['receipt_id']==rid]
    owner=current_request_root(loop.context.analysis_state,loop.messages)['id'];audits=[]
    def review(view):
        audits.append(view)
        chart,=[part for part in view['parts'] if part.get('purpose')=='chart_presentation']
        assert chart['chart_presentation']['title']=='CTR trend'
        return bind(view,document(view,[{'part_id':part['part_id'],
            'disposition':'gap' if part is chart else 'accept',
            'reason':'Original clicks values are counts 10 and 20, not CTR; this title is misleading.'
                if part is chart else 'The original independent input and request remain valid.'}
            for part in view['parts']]))
    answer=compose_component(PublicationService(snapshot,auditor=review),sections=[{'requirement_ids':[owner],
        'parts':[{'kind':'artifact','ref':artifact['id']}]}],selected={('artifact',artifact['id']):[owner]}).as_dict()
    assert len(audits)==1 and not answer['artifact_refs'] and 'CTR trend' not in answer['body']
    assert not any(row.get('ref')==artifact['id'] and row.get('disposition')=='accepted' for row in answer['render_trace'])
    assert metadata_path.read_bytes()==raw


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
    assert not list((cfg.sessions_resolved / loop.session_id / "charts").rglob("*"))


def test_create_chart_recovery_hint_does_not_suggest_mermaid_for_data_charts():
    tool = registry.get("create_chart")

    assert tool is not None
    assert "Mermaid" not in tool.recovery_hint


def test_chart_session_comes_from_each_real_call_context(detached_engine):
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import current_session_id,use_agent_context
    from data_agent.tools.visualization import _save_chart
    import data_agent.tools.visualization as charts
    import plotly.graph_objects as go
    import pytest
    loop,cfg=detached_engine
    other=AgentLoop(client=object(), auxiliary_llm_client=_NativeProductModel('',None,None,{},[],authorization_permissions=('create_chart',)),session_id='other_chart_owner')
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


@pytest.mark.parametrize('mode',[None,'markers','lines+markers'])
@pytest.mark.parametrize('title',['实际拟合关系','Actual profit'])
@pytest.mark.parametrize('axes',['default','multi','grouped'])
def test_scatter_mode_is_explicit_and_keeps_original_order(engine,monkeypatch,mode,title,axes):
    from plotly.graph_objects import Figure
    import data_agent.tools.visualization as charts
    from data_agent.tools.chart_contract import validate_chart_metadata
    from data_agent.agent.publication.contracts import ContractError
    from copy import deepcopy
    loop,cfg=engine; figures=[]
    original_save=charts._save_chart
    def save(fig,*args,**kwargs):
        figures.append(fig)
        return original_save(fig,*args,**kwargs)
    def unavailable(*args,**kwargs): raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(charts,'_save_chart',save)
    monkeypatch.setattr(Figure,'to_image',unavailable)
    rows=[{'x':2,'y':20,'other':4,'group':'A'},
          {'x':1,'y':10,'other':2,'group':'A'},
          {'x':3,'y':30,'other':6,'group':None}]
    arguments={'chart_type':'scatter','title':title,'data_json':json.dumps(rows)}
    if mode is not None: arguments['scatter_mode']=mode
    if axes=='multi': arguments.update(x_col='x',y_col='y,other')
    if axes=='grouped': arguments['color_col']='group'
    result=native_method_result(loop,'create_chart',arguments)
    assert not result.is_error and len(figures)==1
    traces=figures[0].data
    expected_mode=mode or 'markers'
    assert [trace.mode for trace in traces]==[expected_mode]*len(traces)
    if axes=='grouped':
        assert [(list(t.x),list(t.y)) for t in traces]==[([2,1],[20,10]),([3],[30])]
    else:
        assert list(traces[0].x)==[2,1,3] and list(traces[0].y)==[20,10,30]
        assert len(traces)==(2 if axes=='multi' else 1)
        if axes=='multi': assert list(traces[1].y)==[4,2,6]
    meta=json.loads((cfg.sessions_resolved/loop.session_id/result.data['chart_metadata_ref']).read_text(encoding='utf-8'))
    assert meta['scatter_mode']==expected_mode
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='create_chart')
    assert receipt['method_parameters']['scatter_mode']==expected_mode
    changed=deepcopy(meta); changed['figure']['data'][0]['mode']='lines+markers' if expected_mode=='markers' else 'markers'
    with pytest.raises(ContractError,match='实际散点图模式'):
        validate_chart_metadata(changed,receipt['method_parameters'])


@pytest.mark.parametrize('chart_type,extra,code',[
    ('scatter',{'scatter_mode':''},'invalid_scatter_mode'),
    ('scatter',{'scatter_mode':'lines'},'invalid_scatter_mode'),
    ('line',{'scatter_mode':'lines+markers'},'invalid_scatter_mode'),
    ('bar',{'chart_text':{'unknown':'Wrong slot'}},'invalid_chart_text'),
    ('bar',{'chart_text':{'finite_label':''}},'invalid_chart_text'),
    ('bar',{'chart_text':{'finite_label':None}},'invalid_chart_text'),
    ('bar',{'chart_text':{'finite_label':'%{y}'}},'invalid_chart_text'),
])
def test_chart_presentation_parameters_reject_before_source_access(engine,monkeypatch,chart_type,extra,code):
    import data_agent.tools.visualization as charts
    loop,cfg=engine
    def forbidden(*args,**kwargs): raise AssertionError('Invalid parameters must not read a source or save a chart')
    monkeypatch.setattr(charts.workspace,'get',forbidden)
    monkeypatch.setattr(charts,'_save_chart',forbidden)
    # The parameter owner's exact fault remains independent of the native
    # entry's required current dispatch. The real SDK route below stays guarded.
    error=charts.chart_parameter_error(chart_type,'',[],'','',
        extra.get('scatter_mode','markers'),extra.get('chart_text'))
    assert error and error[1]==code
    # The normal SDK may reject schema errors even earlier, with their public path.
    actual=native_method_result(loop,'create_chart',{'chart_type':chart_type,'data':'unread',**extra})
    assert actual.is_error
    assert actual.data['code'] in {code,'invalid_tool_arguments'}
    assert not list((cfg.sessions_resolved/loop.session_id/'charts').rglob('*'))


@pytest.mark.parametrize('chart_type',['bar','heatmap'])
def test_chart_text_changes_real_annotations_and_hover_without_changing_audits(engine,monkeypatch,chart_type):
    from plotly.graph_objects import Figure
    loop,cfg=engine
    def unavailable(*args,**kwargs): raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    words={'valid_observations_label':'Valid n','pairwise_count_label':'Pair n',
        'finite_label':'Finite','source_rows_label':'Source rows','missing_label':'Missing',
        'conversion_failure_label':'Conversion failures','nonfinite_label':'Nonfinite',
        'aggregation_label':'Method','observed_scope_label':'Observed scope',
        'pairwise_scope_note':'Shared finite pairs only.','missing_policy_note':'Original missing-value policy.',
        'noncausal_note':'No causal or predictive proof.','unknown_coefficient_note':'Unknown coefficient',
        'unknown_not_zero_note':'Unknown is not zero.','unknown_groups_label':'Unknown groups',
        'known_group_counts_note':'Known counts are in hover.','exploratory_note':'Exploratory; no formal evidence.'}
    arguments={'chart_type':chart_type,'title':'Actual profit','chart_text':words}
    if chart_type=='bar':
        arguments.update(data_json='[{"group":"A","value":10},{"group":"A","value":20},{"group":"A","value":null},{"group":"B","value":null}]',
            x_col='group',y_col='value',aggregation='sum')
    else:
        arguments.update(data_json='[{"a":1,"b":2},{"a":2,"b":null},{"a":3,"b":6}]',x_col='a',y_col='b')
    result=native_method_result(loop,'create_chart',arguments)
    assert not result.is_error and result.artifacts
    meta=json.loads((cfg.sessions_resolved/loop.session_id/result.data['chart_metadata_ref']).read_text(encoding='utf-8'))
    html=(cfg.sessions_resolved/loop.session_id/'charts'/meta['filename']).read_text(encoding='utf-8')
    notes=' '.join(row['text'] for row in meta['figure']['layout']['annotations']).replace('<br>','')
    assert 'Exploratory; no formal evidence.' in notes and 'Observed scope' in notes
    assert 'Exploratory; no formal evidence.' in html
    assert meta['chart_text']==words and meta['publication_level']=='exploratory'
    if chart_type=='bar':
        groups=meta['aggregation_audit']['groups']
        assert [g['values']['value'] for g in groups]==[30,None]
        assert [g['valid_counts']['value'] for g in groups]==[2,0]
        assert list(meta['figure']['data'][0]['text'])==['Valid n=2；Method=sum','Valid n=0；Method=sum']
        assert 'Unknown is not zero.' in notes and 'Unknown groups' in notes
    else:
        assert meta['correlation_audit']['pairwise_counts']=={'a':{'a':3,'b':2},'b':{'a':2,'b':2}}
        assert 'Pair n=%{customdata}' in meta['figure']['data'][0]['hovertemplate']
        assert 'Pearson' in notes and 'No causal or predictive proof.' in notes


@pytest.mark.parametrize('route',['registry','direct'])
@pytest.mark.parametrize('source',['inline','dataset_explicit','dataset_default'])
@pytest.mark.parametrize('count,valid',[
    (200000000000000000,True),(200000000000000001,False),
    ('2e17',True),('2.00000000000000001e17',False)])
def test_funnel_preserves_original_count_precision_before_float_normalization(engine,monkeypatch,route,source,count,valid):
    from plotly.graph_objects import Figure
    from data_agent.tools.chart_contract import _plot_array_values
    from tests.support.publication_runtime import native_method_result
    loop,cfg=engine
    def unavailable(*args,**kwargs):raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    rows=[{'stage':'曝光次数','count':count},{'stage':'有效点击','count':2}]
    args={'chart_type':'funnel','title':'Actual counts'}
    if source=='inline':args['data_json']=json.dumps(rows,ensure_ascii=False)
    else:
        persist_original_data(loop,'exact_counts',pd.DataFrame(rows))
        args['data']='exact_counts'
    if source!='dataset_default':args.update(x_col='stage',y_col='count')
    result=native_method_result(loop,'create_chart',args,route=route)
    files=list((cfg.sessions_resolved/loop.session_id/'charts').glob('*.json'))
    if valid:
        assert not result.is_error and result.artifacts and len(files)==1
        metadata=json.loads(files[0].read_text(encoding='utf-8'))
        assert _plot_array_values(metadata['figure']['data'][0]['x'])==[200000000000000000,2]
    else:
        assert result.is_error and not result.artifacts and not files
        assert 'integer precision' in result.summary
from tests.test_shared_contract_normal_chains import engine as detached_engine
