
from data_agent.session.history import committed_answer_refs
from tests.support.publication_inputs import persist_original_data
from tests.support.rendered_text import span_text
from data_agent.tools.registry import registry
from tests.support.publication_runtime import declare_review_original
from tests.support.component_drafts import component_snapshot,component_candidate
import json as _component_json
from tests.support.component_drafts import compose_component
from tests.support.review_observation import observe_review
"""Offline contracts for quality scope, chart rendering, and bounded export."""
import json
from tests.support.rendered_text import visible_text, table_rows, has_pair, has_number
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import pytest
from tests.test_trusted_publication_semantics import engine

from tests.test_artifact_publication_contracts import context


def test_quality_results_carry_observed_dates_not_collection_cutoff(engine):
    from data_agent.tools.evidence_statistics import bind_computed_statistics
    from data_agent.tools.analysis_flow import _mark_statistical_detail_status
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    loop,_=engine
    persist_original_data(loop,'retention',pd.DataFrame({'date':pd.to_datetime(['2020-07-01','2020-08-31']),'D30':[.02,0.]}))
    native_operation_request(loop,'描述retention的实际观测日期及数据质量。',['describe_dataset','detect_data_quality'])
    receipts=[];results={}
    for tool in ('describe_dataset','detect_data_quality'):
        rid,result=native_tool_receipt(loop,'registry',tool,{'name':'retention'})
        assert rid,result
        receipts.append(next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid));results[tool]=result
    scope=results['describe_dataset']['observation_window']
    assert scope['columns']['date']['min'].startswith('2020-07-01')
    assert scope['columns']['date']['max'].startswith('2020-08-31')
    assert scope['collection_cutoff']=='unknown'
    assert results['describe_dataset']['field_statistics'][0]['datetime_range']['span_days']==61
    expected={'kind':'observed_date_columns','collection_cutoff':'unknown','columns':{
        'date':{'min':'2020-07-01 00:00:00','max':'2020-08-31 00:00:00','non_null_rows':2,'distinct_values':2}}}
    assert scope==expected
    payload={'time_scope':'invented collection date'}
    bind_computed_statistics(payload,receipts);_mark_statistical_detail_status(payload)
    assert payload['observed_date_columns']==[{'receipt_id':receipt['id'],'observation':expected} for receipt in receipts]
    assert 'time_scope' not in payload and 'time_scope_source' not in payload
    assert payload['reported_statistical_details']['time_scope']=='invented collection date'
    assert payload['statistical_detail_status']=='missing' and 'time_scope' in payload['statistical_detail_gaps']
    assert payload['metrics']['detect_data_quality']['total_issues']==0
    assert 'sample_size' not in payload
    samples={row['tool']:(row['sample_size'],row['sample_size_source']['field']) for row in payload['method_detail']}
    assert samples=={'describe_dataset':(2,'shape.rows'),'detect_data_quality':(2,'rows')}


def test_date_like_strings_do_not_invent_a_time_window(engine):
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    loop,_=engine
    persist_original_data(loop,'text',pd.DataFrame({'label':['2020-01','unknown']}))
    native_operation_request(loop,'描述text的原值，不推断日期窗口。',['describe_dataset'])
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'text'})
    assert rid,result
    assert not result.get('observation_window')


def test_static_failure_keeps_one_receipt_and_usable_html(context, monkeypatch):
    from data_agent.tools.visualization import _save_chart
    from data_agent.config import get_config
    attempts = []
    def fail(self, **kwargs):
        attempts.append(kwargs)
        raise RuntimeError('renderer unavailable at first attempt')
    monkeypatch.setattr(go.Figure, 'to_image', fail)
    result = _save_chart(go.Figure(go.Scatter(x=[1,2], y=[2,3])), 'diagnostic',
                         {'purpose':'exploratory','validation_status':'valid','title':'diagnostic'})
    root = get_config().sessions_resolved / context.session_id / 'charts'
    meta = json.loads(next(root.glob('*.json')).read_text('utf8'))
    assert meta['static_image']['status'] == 'failed'
    assert meta['static_image']['exception_type'] == 'RuntimeError'
    assert 'first attempt' in meta['static_image']['message']
    assert len(attempts) == 1 and '静态图不可用' in result.to_cli()
    assert not list(root.glob('*.png'))
    assert 'first attempt' not in result.to_cli()
    import hashlib
    from data_agent.session.history import list_artifacts
    from data_agent.web.app import create_app
    html, = root.glob('*.html')
    original = html.read_bytes()
    ref = result.artifacts[0].path
    assert ref == f'sessions/{context.session_id}/charts/{html.name}'
    record, = [entry for entry in list_artifacts(context.session_id) if entry['path'] == ref]
    assert record['sha256'] == 'sha256:' + hashlib.sha256(original).hexdigest()
    assert b'Plotly.newPlot' in original and b'"x":[1,2]' in original and b'"y":[2,3]' in original
    with create_app().test_client() as client:
        # A written exploratory chart has no accepted answer granting public download.
        assert client.get('/api/files/' + ref).status_code == 403
        assert client.get('/api/files/' + ref[:-5] + '.png').status_code == 404
    assert len(attempts) == 1


def test_fit_scope_preserves_unknown_zero_meaning_and_descriptive_ceiling(engine):
    from tests.test_trusted_publication_semantics import execute
    from tests.test_trusted_publication_runtime import request,draft
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.publication.contracts import encode
    loop,_=engine
    persist_original_data(loop,"orders",pd.DataFrame({"D1":[.5,0],"D2":[.4,0],"D3":[.3,0],"D4":[.2,0],"D5":[.15,0],"D6":[.12,0],"D7":[.1,0]}))
    request(loop,"拟合观测并解释限制",{'kind': 'series', 'scope': {'datasets': ['orders']}},kind="result",purposes=["interpretation"])
    _,result=execute(loop,"curve_fitting",{"name":"orders","series_columns":"D1,D2,D3,D4,D5,D6,D7","zero_values":"exclude"})
    assert result["zero_value_semantics"]=="unknown" and result["claim_ceiling"]=="descriptive"
    assert all(p["n_excluded_zeros"]==1 for p in result["points"])
    snapshot=component_snapshot(loop)
    payload=json.loads(draft(snapshot))
    payload["sections"][0]["parts"] += [
        {"kind":"text","purpose":"interpretation","text":"零值证明未到期，ROI最高。","claim_refs":[]},
        {"kind":"text","purpose":"interpretation","text":"零值含义未知；排除零值不证明其为未观测。","claim_refs":[]}]
    calls=[]
    def scoped_audit(candidate):
        calls.append(candidate)
        # Frozen independent fixture decisions, not a product prose validator.
        from tests.support.audit_return import bind,document
        text_parts = [p for p in candidate["parts"] if p["kind"] == "text"]
        assert {p["text"] for p in text_parts} == {"零值证明未到期，ROI最高。", "零值含义未知；排除零值不证明其为未观测。"}
        decisions = []
        for part in candidate["parts"]:
            bad = part["text"] == "零值证明未到期，ROI最高。"
            decisions.append({"part_id": part["part_id"], "disposition": "reject" if bad else "accept",
                "reason": "no maturity or ROI evidence" if bad else "descriptive boundary",
                "evidence_refs": part["requirement_ids"] + part["claim_refs"]})
        return bind(candidate, document(candidate, decisions))
    answer=compose_component(PublicationService(snapshot,auditor=scoped_audit), sections=_component_json.loads(encode(payload)).get('sections', [])).as_dict()
    assert len(calls)==1 and "ROI最高" not in answer["body"]
    assert "零值含义未知" in answer["body"]
    # The accepted claims are the products the fixed draft selected (no host-mandatory claim_ids).
    from tests.support.component_drafts import selected_product_ids
    chosen=selected_product_ids(snapshot.as_dict(),loop=loop)
    assert {t["ref"] for t in answer["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"}=={c["id"] for c in snapshot.as_dict()["claims"] if c["id"] in chosen["claim"]}
    assert answer["source_snapshot"]["claims"]==snapshot.as_dict()["claims"]


def test_timestamp_chart_first_static_attempt_uses_canonical_figure(context):
    from data_agent.tools.visualization import _save_chart
    from data_agent.config import get_config
    from PIL import Image
    fig = go.Figure(go.Scatter(x=list(pd.date_range('2020-07-01', periods=3)), y=[1,2,3]))
    original = fig.to_json()
    _save_chart(fig, 'timestamp', {'purpose':'exploratory','validation_status':'valid','title':'timestamp'})
    root = get_config().sessions_resolved / context.session_id / 'charts'
    meta = json.loads(next(root.glob('*.json')).read_text('utf8'))
    assert meta['static_image']['status'] == 'completed', meta['static_image']
    assert meta['static_image']['attempts'] == 1
    assert meta['figure']['data'] == json.loads(original)['data']
    with Image.open(next(root.glob('*.png'))) as png:
        png.verify()
    # Only the publication annotation is added; the interactive figure must
    # not inherit the static renderer's fixed dimensions.
    assert fig.layout.width is None and fig.layout.height is None


def test_combined_bar_labels_keep_full_identity_and_use_bounded_ticks(engine):
    from data_agent.config import get_config
    from tests.support.publication_runtime import native_method_result
    from tests.support.publication_inputs import persist_original_data,read_original_frame
    loop,_=engine;context=loop.context

    frame = pd.DataFrame({
        'region': [f'超长区域名称-{index:02d}' for index in range(15)],
        'channel': [f'渠道名称-{index % 3}-特别长' for index in range(15)],
        'campaign': [f'活动批次-{index:02d}-长标签' for index in range(15)],
        'revenue': list(range(15)),
    })
    persist_original_data(loop,'combinations',frame)
    original = read_original_frame(loop,'combinations').copy(deep=True)
    result = native_method_result(loop,'create_chart',{'chart_type':'bar','data':'combinations',
        'label_columns':'region,channel,campaign','y_col':'revenue','title':'组合收入'})
    assert 'Chart saved:' in result.to_cli()
    root = get_config().sessions_resolved / context.session_id / 'charts'
    meta = json.loads(next(root.glob('*.json')).read_text('utf8'))
    xaxis = meta['figure']['layout']['xaxis']
    assert xaxis['tickmode'] == 'array'
    assert len(xaxis['tickvals']) == len(xaxis['ticktext']) == 15
    assert all(len(text) <= 18 for text in xaxis['ticktext'])
    assert any('…' in text for text in xaxis['ticktext'])
    assert meta['axis_label_presentation']['identity_preserved_in_tickvals'] is True
    assert meta['axis_label_presentation']['max_tick_characters'] == 18
    assert xaxis['tickangle'] == -90
    assert meta['axis_label_presentation']['truncated_count'] > 0
    assert meta['figure']['data'][0]['x'] == xaxis['tickvals']
    pd.testing.assert_frame_equal(read_original_frame(loop,'combinations'), original)


def test_original_d1_d7_weighted_definitions_and_maximum_difference_are_delivered(engine):
    from tests.test_trusted_publication_semantics import execute
    from tests.test_trusted_publication_runtime import request,draft
    from data_agent.agent.publication.service import PublicationService
    import pytest
    loop,_ = engine
    persist_original_data(loop,"original_cohorts",pd.DataFrame({"cohort_size":[1,3],"D1":[.17634,.16526],"D7":[.05244,.04956]}))
    specs=[{'kind':'measurement' if field=='maximum_difference' else 'table',
        'scope':{'datasets':['original_cohorts'],'quantity':'value','parameters':{'python_output':field}}}
        for field in ('D1','D7','maximum_difference')]
    request(loop,'交代D1与D7普通、人数加权口径和最大差异',specs)
    # Independent two-cohort arithmetic, declared before the actual program.
    fixed={}
    for day,first,second in [('D1',.17634,.16526),('D7',.05244,.04956)]:
        ordinary=(first+second)/2;weighted=(first+3*second)/4
        fixed[day]={'ordinary':ordinary,'weighted':weighted,'absolute_difference':abs(ordinary-weighted),
            'unit':'fraction','ordinary_definition':'equal cohort weights','weighted_definition':'cohort_size weights'}
    fixed['maximum_difference']=.1708-(.17634+3*.16526)/4
    from data_agent.agent.publication.contracts import encode
    loop.auxiliary_llm_client.review_execution_data.update(encode(value) for value in [fixed,
        *fixed.values(),*[{key:value} for key,value in fixed.items()]])
    loop.auxiliary_llm_client.expected_result_available=False
    rid,result=execute(loop,"run_python",{"code":
        "df=get_dataset('original_cohorts')\n"
        "result={}\n"
        "for day in ['D1','D7']:\n"
        "    ordinary=float(df[day].mean()); weighted=float((df[day]*df['cohort_size']).sum()/df['cohort_size'].sum())\n"
        "    result[day]={'ordinary':ordinary,'weighted':weighted,'absolute_difference':abs(ordinary-weighted),'unit':'fraction','ordinary_definition':'equal cohort weights','weighted_definition':'cohort_size weights'}\n"
        "result['maximum_difference']=max(result[d]['absolute_difference'] for d in ['D1','D7'])\nresult",
        "purpose":"original D1 and D7 complete methodology comparison",'inputs':['original_cohorts'],'outputs':[{'key':'D1','kind':'table'},{'key':'D7','kind':'table'},{'key':'maximum_difference','kind':'measurement'}]})
    expected={"D1":(.17080,.16803,.00277),"D7":(.05100,.05028,.00072)}
    for day,(ordinary,weighted,delta) in expected.items():
        assert result['result_data'][day]['ordinary']==pytest.approx(ordinary,abs=1e-14)
        assert result['result_data'][day]['weighted']==pytest.approx(weighted,abs=1e-14)
        assert result['result_data'][day]['absolute_difference']==pytest.approx(delta,abs=1e-14)
    assert result['result_data']['maximum_difference']==pytest.approx(.00277,abs=1e-14)
    host=component_snapshot(loop)
    body,error=component_candidate(loop,snapshot=host,sections=json.loads(draft(host))['sections']);assert error is None
    answer=loop._accepted_answer
    assert len(answer['requirement_outcomes'])==1 and answer['requirement_outcomes'][0]['status']!='answered'
    # Each of the three declared python outputs keeps its own host gap: a custom
    # program has no independent method proof, and none of them answers the request.
    bound=[c for c in host.as_dict()['claims'] if c['basis_refs'][0]['result_path'] in [['result_data',f] for f in ('D1','D7','maximum_difference')]]
    assert len(bound)==3
    assert all(c['target']['completion_gap']['status']=='evidence_insufficient' for c in bound)
    assert all(c['basis_refs'][0]['receipt_id']==rid for c in bound)
    assert all(c['value']==result['result_data'][c['basis_refs'][0]['result_path'][-1]] for c in bound)
    assert {t['ref'] for t in answer['render_trace'] if t['kind']=='claim'} >= {c['id'] for c in bound}
    assert 'equal cohort weights' in visible_text(answer['body']) and 'cohort_size weights' in visible_text(answer['body'])


# Typed display contracts use canonical values; application-path binding is
# separately exercised by test_s3_business_tables_normal_agentloop.
def _business_render_claim(tool, output, value):
    params = ({"topn_output":output,"topn_columns":["group","amount"],"topn_sort_by":"amount","topn_ascending":False,"topn_n":4}
              if tool == "top_n" else {"comparison_output":output,"comparison_dimensions":["group"],"comparison_formulas":{}})
    claim={"id":"literal_fixture","label":"original label","value":value,"unit":None,"scope":{"dataset":"experiment","population":"当前范围","grain":"原计算粒度","time_scope":json.dumps({"period_a":["2026-09-01","2026-09-02"],"period_b":["2026-09-03","2026-09-06"]})},"limitations":["关联不证明因果"],"target":{"tool":tool,"business_product":{"kind":"table","metrics":["amount"],"parameters":params}},"basis_refs":[{"session_id":"s","receipt_id":"r","tool_name":tool,"result_sha256":"sha256:original","data_identities":{"experiment":{"version_id":"v1"}},"result_path":["records" if tool=="top_n" else "comparisons"]}]}
    if tool=='top_n':
        claim['target']['ranking_method']={'sort_by':'amount','ascending':False,'requested_n':4,
            'columns':['group','amount'],'source_rows':len(value),'returned_rows':len(value)}
    return claim


def test_business_topn_table_keeps_original_precision_unknown_zero_order_and_safe_text():
    from data_agent.agent.publication.renderer import claim_text
    c=_business_render_claim("top_n","records",[{"group":"D","amount":999},{"group":"A|<img src=x onerror=bad>\n[*link*](javascript:bad)","amount":.423456789012345},{"group":"zero","amount":0},{"group":"null text","amount":None}])
    body=claim_text(c)
    assert "| D | 999 |" in body and "0.423456789012345" in body
    assert "| zero | 0 |" in body and "| null text | 未知 |" in body
    assert body.index("| D |")<body.index("0.423456789012345")<body.index("| zero |")
    assert "A\\|&lt;img" in body and "<img" not in body and "["+"*link*"+"]" not in body
    assert "amount 降序" in body and "请求前 4 条" in body and "关联不证明因果" in body
    assert c["value"][1]["amount"]==.423456789012345 and c["value"][1]["group"].startswith("A|")


def test_business_topn_empty_table_retains_columns_and_real_zero_counts():
    from data_agent.agent.publication.renderer import claim_text
    c=_business_render_claim("top_n","records",[])
    assert "| group | amount |" in claim_text(c) and "无返回记录" in claim_text(c)
    c["target"]["business_product"]["parameters"]["topn_output"]="observation";c["value"]={"source_rows":0,"returned_rows":0}
    assert "| 0 | 0 |" in claim_text(c)


def _render_comparison_item(a=999,b=1998):
    audit={"source_rows":1,"effective_rows":1,"excluded_rows":0,"missing_value":0,"nonfinite_value":0}
    return {"aggregation":{"operator":"sum"},"exact_aggregates":{"a":a,"b":b,"diff":999 if a is not None else None},"change_pct":100 if a else None,"daily_avg_a":499.5 if a else None,"daily_avg_b":499.5,"daily_avg_diff":0 if a else None,"daily_avg_change_pct":0 if a else None,"observation":{"a":dict(audit),"b":dict(audit)},"completion_gaps":[],"percentage_limitation":""}


@pytest.mark.parametrize("fault",["none","session_id","receipt_id","result_sha256","data_identities"])
def test_business_period_day_counts_bind_only_same_receipt_and_version(fault):
    from copy import deepcopy
    from data_agent.agent.publication.renderer import claim_text
    c=_business_render_claim("compare_periods","comparison",[{"dimension_values":{"group":"D"},"amount":_render_comparison_item()}]);context=[]
    for period,n in [("period_a",2),("period_b",4)]:
        for key,v in [("day_count",n),("rows",4)]:
            other=deepcopy(c);other["value"]=v;other["basis_refs"][0]["result_path"]=[period,key]
            if fault!="none":other["basis_refs"][0][fault]="other"
            context.append(other)
    body=claim_text(c,context=context)
    assert "2026-09-01—2026-09-02" in body and "2026-09-03—2026-09-06" in body
    assert ("（2天；4条）" in body)==(fault=="none")
    if fault!="none":assert body.count("（未知天；未知条）")==2
    assert "| D | 999 | 1998 | 999 | 100% | 1 | 1 | 499.5 | 499.5 | 0 | 0% |" in body
    assert "前期值的绝对值" in body and "exact_aggregates" not in body


def test_business_comparison_keeps_all_groups_multiple_metrics_and_unknown_range_audit():
    from data_agent.agent.publication.renderer import claim_text
    rows=[]
    for i in range(11):
        item=_render_comparison_item(None if i==10 else i,2*i);item["observation"]["a"].update(effective_rows=0,excluded_rows=1,missing_value=1)
        item["completion_gaps"]=["缺失被排除，原范围不完整"]
        rows.append({"dimension_values":{"group":"g"+str(i),"region":"R"},"amount":item,"cost":item})
    c=_business_render_claim("compare_periods","comparison",rows);c["target"]["business_product"]["metrics"]=["amount","cost"];c["target"]["business_product"]["parameters"]["comparison_dimensions"]=["group","region"]
    body=claim_text(c)
    assert body.count("| g10 | R | 未知")==2 and "cost（求和）" in body and "amount（求和）" in body
    assert "| g10 | R | 前期 | 指标 | 1 | 0 | 1 | 1 | 0 |" in body
    assert "缺失被排除，原范围不完整" in body and "Infinity" not in body
    assert len(c["value"])==11 and c["value"][-1]["amount"]["exact_aggregates"]["a"] is None


def test_business_ungrouped_ratio_table_uses_exact_values_and_original_operand_sums():
    from data_agent.agent.publication.renderer import claim_text
    item=_render_comparison_item();item.pop("daily_avg_a");item.pop("daily_avg_b");item.pop("daily_avg_diff");item.pop("daily_avg_change_pct")
    item["exact_aggregates"]={"period_a":.423456789012345,"period_b":None,"diff":None};item["change_pct"]=None;item["observation"]={"period_a":item["observation"]["a"],"period_b":item["observation"]["b"]};item["aggregation"]={"operator":"ratio_of_sums","numerator":"cost","denominator":"orders","operand_sums":{"period_a":{"numerator":1.270370367037035,"denominator":3},"period_b":{"numerator":7,"denominator":0}}};item["percentage_limitation"]="零分母，比率未知"
    c=_business_render_claim("compare_periods","comparison",{"amount":item});c["target"]["business_product"]["parameters"].update(comparison_dimensions=[],comparison_formulas={"amount":{"operator":"ratio_of_sums","numerator":"cost","denominator":"orders"}})
    body=claim_text(c)
    assert "| 0.423456789012345 | 未知 | 未知 | 未知 |" in body and "前期值" in body
    assert "| 前期 | 1.270370367037035 | 3 |" in body and "| 后期 | 7 | 0 |" in body
    assert "cost 合计 ÷ orders 合计" in body and "零分母，比率未知" in body
    # The generic disclosure title names daily detail; the ratio has no daily
    # values or columns. Preserve that method boundary instead of matching prose.
    headers = {cell for table in table_rows(body) for cell in table[0]}
    assert not headers & {"前期日均", "后期日均", "日均差值", "日均变化率"}


def test_business_rendering_keeps_json_strings_literal_and_structured_data_complete():
    from data_agent.agent.publication.renderer import claim_text
    c=_business_render_claim("top_n","records",'{"group":"D","amount":999}')
    # One literal value is one returned item, not its character count.
    c['target']['ranking_method'].update(source_rows=1,returned_rows=1)
    body=claim_text(c)
    # Scope metadata may have its own table; a JSON string remains literal data.
    assert c["value"] in visible_text(body)
    assert not any(table and {"group","amount"}.issubset(table[0]) for table in table_rows(body))
    c=_business_render_claim("preview_data","records",[{"group":"D","amount":999,"family":"business family","nested":None},{"group":"A|<img src=x>","amount":0,"family":"other","nested":{"raw":.423456789012345}}])
    body=claim_text(c)
    assert "| group | amount | family |" in body and "模型族" not in body
    assert "| D | 999 | business family |" in body and "0.423456789012345" in body and "未知" in body
    assert "<img" not in body and "\\|&lt;img" in body and '[{"' not in body
    matrix=_business_render_claim("run_python","records",{"rowA":{"a":0,"b":None},"rowB":{"a":1,"b":2}})
    # Unreviewed program output has no public execution-data position.
    assert 'rowA' not in claim_text(matrix,include_context=False)
    from data_agent.agent.publication.renderer import _presenting
    from data_agent.agent.publication.contracts import encode
    owner={'kind':'claim','ref':matrix['id']}
    reviewed='{"comparisons":{"rowA":{"a":0,"b":null},"rowB":{"a":1,"b":2}}}'
    with _presenting(owner,labels={encode([owner,['value'],'execution_data']):reviewed}):
        raw_body=visible_text(claim_text(matrix,include_context=False))
    original,_=json.JSONDecoder().raw_decode(raw_body[raw_body.index('{'):])
    assert original=={'comparisons':{'rowA':{'a':0,'b':None},'rowB':{'a':1,'b':2}}}
    matrix['target']['tool']='preview_data'
    matrix_body=claim_text(matrix)
    assert "| 条目 | a | b |" in matrix_body and "| rowA | 0 | 未知 |" in matrix_body and "| rowB | 1 | 2 |" in matrix_body


@pytest.mark.parametrize('interface', ['renderer', 'accepted_answer', 'session_api'])
def test_s3_new_period_windows_are_readable_without_rewriting_scope_or_answer(engine, interface):
    import hashlib
    import os
    from copy import deepcopy
    from data_agent.agent.publication.renderer import claim_text
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.session.history import load_session
    from data_agent.web.app import create_app
    from tests.support.publication_runtime import AppClient, _NativeProductModel
    loop, cfg = engine
    original_request = '比较前后六天amount的差值'
    arguments = {'name': 'orders', 'date_col': 'day', 'metrics': 'amount', 'period_a': '2026-09-01~2026-09-06', 'period_b': '2026-09-07~2026-09-12'}
    windows = {'period_a': ['2026-09-01', '2026-09-06'], 'period_b': ['2026-09-07', '2026-09-12']}
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))

    class PeriodReview(_NativeProductModel):

        def observe_host_review(self, request):
            super().observe_host_review(request)
            part, = [p for p in request['parts'] if p.get('request_root')]
            assert part['text'] == original_request
            selected = [c for c in request['claims'] if c['id'] in part['support_refs'] and c['target'].get('tool') == 'compare_periods' and (c['target'].get('dataset') == 'orders') and (c['target'].get('metric') == 'amount') and (c['target'].get('business_product', {}).get('quantity') == 'difference')]
            assert selected, 'The original difference has no retained public measurement.'
            for current in selected:
                assert current['target']['parameters'] == registry.get(current['target']['tool']).effective_arguments(arguments) and current['value'] == 60
                assert json.loads(current['scope']['time_scope']) == windows
                assert not current['target'].get('completion_gap')
            self.original_measurement_ids = [c['id'] for c in selected]
    client = PeriodReview('', 'orders', 'compare_periods', arguments, [], product_filters=[{'kind': 'claim', 'tool': 'compare_periods', 'dataset': 'orders', 'metric': 'amount', 'quantity': 'difference'}])
    loop.client = loop.auxiliary_llm_client = client
    with observe_review(client):
        declare_review_original(loop, original=original_request)
        events = list(loop.stream_turn(original_request))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}]
    snapshot = loop._publication_service.snapshot
    host = snapshot.as_dict()
    claim = next((c for c in host['claims'] if c['label'] == 'amount：差值'))
    original_claim = deepcopy(claim)
    rendered = claim_text(claim, context=host['claims'])
    saved = load_session(loop.session_id)
    owner = saved['messages'][-1]
    answer = read_answer(loop.session_id, owner['answer_ref'])
    body = answer['body']
    assert len(client.host_review_requests) == 1 and client.original_measurement_ids
    assert len(host['requirements']) == 1 and host['requirements'][0]['request_root']
    assert host['requirements'][0]['text'] == original_request
    assert answer['requirement_outcomes'] and all((o['status'] == 'answered' for o in answer['requirement_outcomes']))
    assert answer['source_snapshot'] == host
    receipt, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'compare_periods']
    assert receipt['arguments'] == arguments
    raw = (cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']).read_bytes()
    assert 'sha256:' + hashlib.sha256(raw).hexdigest() == receipt['detail_ref']['sha256']
    replay = load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])[2]
    assert replay['metrics']['amount']['exact_aggregates'] == {'period_a': 60.0, 'period_b': 120.0, 'diff': 60.0}
    proof, = claim['basis_refs']
    assert proof['receipt_id'] == receipt['id'] and proof['session_id'] == loop.session_id
    assert proof['result_path'] == ['metrics', 'amount', 'exact_aggregates', 'diff']
    assert proof['result_sha256'] == receipt['structured_result_sha256']
    assert proof['data_identities']['orders'] == host['data_identities']['orders']
    with create_app().test_client() as http:
        refreshed = http.get('/api/sessions/' + loop.session_id).get_json()
        view = http.get('/api/sessions/' + loop.session_id + '/replies/' + owner['reply_id'] + '/evidence').get_json()
    conclusion, = [c for c in view['claims'] if c['id'] == claim['id']]
    assert view['answer_id'] == answer['answer_id']
    visible = rendered if interface == 'renderer' else body if interface == 'accepted_answer' else view['body']
    out = Path(os.environ['DATA_AGENT_S3_ASK_EVIDENCE'])
    (out / ('new_period_window_' + interface + '.json')).write_text(json.dumps({'interface': interface, 'claim': claim, 'rendered': rendered, 'answer': answer, 'saved': saved, 'refreshed': refreshed, 'view': view, 'provider_calls': 0}, ensure_ascii=False, indent=2), encoding='utf-8')
    assert claim == original_claim and claim['value'] == 60 and (snapshot.as_dict() == host)
    assert json.loads(claim['scope']['time_scope']) == windows
    assert body == owner['content']
    assert next((m for m in refreshed['messages'] if m.get('answer_ref') == owner['answer_ref']))['content'] == body
    actual_trace, = [t for t in answer['render_trace'] if t.get('ref') == claim['id'] and t['disposition'] == 'accepted']
    assert span_text(answer, actual_trace) in view['body'] and conclusion['value'] == 60
    assert '"period_a"' not in visible and '"period_b"' not in visible
    assert '前期：2026-09-01—2026-09-06' in visible and '后期：2026-09-07—2026-09-12' in visible


@pytest.mark.parametrize("window", ["原回执范围", "{bad-json", {"period_a":["a","b"]},
    {"period_a":["a","b"],"period_b":["c","d"],"extra":"must remain visible"},
    {"sha256":"original-hash","offset":0,"end_offset":40},
    {"period_a":[{"unverified":"label"},"b"],"period_b":["c","d"]}])
def test_s3_window_display_never_reinterprets_prose_or_drops_other_scope_fields(window,tmp_path,monkeypatch):
    from data_agent.agent.publication.renderer import claim_text
    from tests.support.rendered_text import _Visible
    claim = _business_render_claim("compare_periods", "other", 0)
    claim["target"].pop("business_product")
    original = window if isinstance(window, str) else json.dumps(window, ensure_ascii=False)
    claim["scope"]["time_scope"] = original
    original_bytes = json.dumps(claim, ensure_ascii=False, sort_keys=True).encode('utf-8')
    current=visible_text(claim_text(claim))
    if isinstance(window,dict):assert '实际比较日期范围尚不可核' in current
    else:assert original in current
    # These arbitrary legacy scope shapes are not a current comparison
    # producer's two resolved date windows. Their archived public body must
    # still survive a real cold read without rendering or interpreting them.
    from data_agent.config import get_config
    from data_agent.agent.publication.contracts import AcceptedAnswer,SCHEMA,digest,encode
    from data_agent.session.public_messages import read_accepted_reply
    from contextvars import Context
    import hashlib
    cfg=get_config();monkeypatch.setattr(cfg,'sessions_dir',tmp_path/'sessions')
    session='historical_window';body='原范围原文：'+original
    answer=AcceptedAnswer.create({'schema':SCHEMA,'session_id':session,'body':body,
        'content_sha256':digest(body),'source_snapshot':{'claims':[claim]},
        'render_trace':[],'artifact_refs':[],'issues':[],'requirement_outcomes':[]}).as_dict()
    raw=encode(answer).encode('utf-8');folder=cfg.sessions_resolved/session/'analyses';folder.mkdir(parents=True)
    path=folder/'original_window.json';path.write_bytes(raw)
    reference={'path':'analyses/original_window.json','answer_id':answer['answer_id'],
        'sha256':'sha256:'+hashlib.sha256(raw).hexdigest(),'content_sha256':digest(body)}
    message={'role':'assistant','content':body,'answer_id':answer['answer_id'],'answer_ref':reference}
    cold=Context().run(read_accepted_reply,message,session)
    assert cold['body']==body and original in cold['body']
    assert cold['source_snapshot']['claims'][0]['scope']['time_scope']==original
    assert path.read_bytes()==raw
    assert claim["scope"]["time_scope"] == original
    assert json.dumps(claim, ensure_ascii=False, sort_keys=True).encode('utf-8') == original_bytes


def test_s4_complete_curve_tables_keep_every_original_field_and_no_json_dump(engine):
    import hashlib
    from copy import deepcopy
    from html.parser import HTMLParser
    import mistune
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.publication.renderer import claim_text
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import AppClient, _NativeProductModel
    loop, cfg = engine
    persist_original_data(loop, 'curve_readable', pd.DataFrame({'day': range(1, 8), 'retention': [0.55, 0.42, 0.31, 0.24, 0.18, 0.13, 0.1]}))
    loop.context.workspace.persist_dataset(loop.session_id, 'curve_readable')
    loop.context.workspace.save_meta(loop.session_id)
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    params = {'zero_values': 'keep', 'scenario_points': [30]}
    arguments = {'name': 'curve_readable', 'x_col': 'day', 'y_col': 'retention', **params}
    original_request = '保留全部观测、拟合参数和误差、未验证D30情景'

    class CurveReview(_NativeProductModel):

        def observe_host_review(self, request):
            super().observe_host_review(request)
            part, = [p for p in request['parts'] if p.get('request_root')]
            assert part['text'] == original_request
            products = {kind: [] for kind in ('series', 'fit', 'scenario')}
            for claim in request['claims']:
                target = claim.get('target', {})
                product = target.get('business_product', {})
                if claim['id'] in part['support_refs'] and target.get('tool') == 'curve_fitting' and (target.get('dataset') == 'curve_readable') and (product.get('kind') in products):
                    assert target['parameters'] == registry.get(target['tool']).effective_arguments(arguments) and product['parameters'] == params
                    assert product['metrics'] == ['retention'] and (not target.get('completion_gap'))
                    products[product['kind']].append(claim)
            assert all(products.values()), 'The original observation, fit or unvalidated scenario is not retained.'
            for claim in products['series']:
                assert [point['x'] for point in claim['value']] == list(range(1, 8))
                assert [point['y'] for point in claim['value']] == [0.55, 0.42, 0.31, 0.24, 0.18, 0.13, 0.1]
            fit_rows = [row for claim in products['fit'] for row in claim['value']]
            assert fit_rows
            for row in fit_rows:
                assert {'family', 'formula', 'parameters', 'sse', 'r_squared', 'mean_residual', 'max_abs_residual', 'predicted', 'residuals'} <= row.keys()
                assert row['parameters'] and len(row['predicted']) == len(row['residuals']) == 7
            for claim in products['scenario']:
                assert claim['value']
                for row in claim['value']:
                    assert row['x'] == 30 and row['observed_x_range'] == [1.0, 7.0]
                    assert row['status'] == 'unvalidated' and row['validation'] == 'none'
                    assert any((row['family'] == fit['family'] and row['parameters'] == fit['parameters'] for fit in fit_rows))
            checks = []
            for span, kind, outcome in (('全部观测', 'series', 'satisfied'), ('拟合参数和误差', 'fit', 'satisfied'), ('未验证D30情景', 'scenario', 'legitimate_unknown')):
                start = original_request.index(span)
                checks.append({'source': {'start': start, 'end': start + len(span)}, 'kind': 'result', 'outcome': outcome, 'support_refs': [claim['id'] for claim in products[kind]], 'reason': 'Original current observations and descriptive fit are retained; D30 is explicitly an unvalidated parameter scenario, future truth unknown.'})
            self.original_oracle = checks
    client = CurveReview('', 'curve_readable', 'curve_fitting', arguments, [], product_filters=[{'kind': 'claim', 'tool': 'curve_fitting', 'dataset': 'curve_readable', 'product_kind': kind} for kind in ('series', 'fit', 'scenario')])
    auxiliary = CurveReview('', 'curve_readable', 'curve_fitting', dict(arguments), [], product_filters=[{'kind': 'claim', 'tool': 'curve_fitting', 'dataset': 'curve_readable', 'product_kind': kind} for kind in ('series', 'fit', 'scenario')])
    loop.client = client
    loop.auxiliary_llm_client = auxiliary
    with observe_review(auxiliary):
        declare_review_original(loop, original=original_request)
        events = list(loop.stream_turn(original_request))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}]
    snapshot = loop._publication_service.snapshot
    original = snapshot.as_dict()
    saved = load_session(loop.session_id)
    owner = saved['messages'][-1]
    answer = read_answer(loop.session_id, owner['answer_ref'])
    assert answer['requirement_outcomes'] and all((o['status'] == 'answered' for o in answer['requirement_outcomes']))
    assert len(auxiliary.host_review_requests) == 1 and len(auxiliary.original_oracle) == 3
    assert len(original['requirements']) == 1 and original['requirements'][0]['request_root']
    assert original['requirements'][0]['text'] == original_request
    assert answer['source_snapshot'] == original and answer['body'] == owner['content']
    receipt, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'curve_fitting']
    assert receipt['arguments'] == arguments
    raw = (cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']).read_bytes()
    assert 'sha256:' + hashlib.sha256(raw).hexdigest() == receipt['detail_ref']['sha256']
    replay = load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])[2]
    assert replay['effective_n'] == 7 and replay['claim_ceiling'] == 'descriptive' and (replay['parameters']['zero_values'] == 'keep')

    class Cells(HTMLParser):

        def __init__(self):
            super().__init__()
            self.cells = []
            self.current = None

        def handle_starttag(self, tag, attrs):
            if tag in ('td', 'th'):
                self.current = ''

        def handle_data(self, text):
            if self.current is not None:
                self.current += text

        def handle_endtag(self, tag):
            if tag in ('td', 'th') and self.current is not None:
                self.cells.append(self.current)
                self.current = None

    def leaves(value):
        if isinstance(value, dict):
            for nested in value.values():
                yield from leaves(nested)
        elif isinstance(value, list):
            for nested in value:
                yield from leaves(nested)
        else:
            yield ('未知' if value is None else str(value))
    compound = [c for c in original['claims'] if c['basis_refs'][0]['result_path'] in (['points'], ['fits'], ['scenarios'])]
    assert len(compound) == 3
    published = {trace['ref'] for trace in answer['render_trace'] if trace['kind'] == 'claim' and trace['disposition'] == 'accepted'}
    assert {claim['id'] for claim in compound} <= published
    for claim in compound:
        proof, = claim['basis_refs']
        path = proof['result_path']
        assert claim['value'] == replay[path[0]]
        assert proof['receipt_id'] == receipt['id'] and proof['session_id'] == loop.session_id
        assert proof['result_sha256'] == receipt['structured_result_sha256']
        assert proof['data_identities']['curve_readable'] == original['data_identities']['curve_readable']
        before = deepcopy(claim)
        body = claim_text(claim, context=original['claims'])
        cells = Cells()
        cells.feed(mistune.create_markdown(plugins=['table'])(body))
        assert all((value in cells.cells for value in leaves(claim['value'])))
        assert '[{"' not in body and '"family"' not in body
        assert claim == before and '单位未知' in body
    assert '拟合值' in answer['body'] and '残差' in answer['body'] and ('未验证' in answer['body'])
    dangerous = deepcopy(next((c for c in compound if c['basis_refs'][0]['result_path'] == ['fits'])))
    dangerous['value'][0]['family'] = 'A|<img src=x onerror=bad>'
    assert '<img' not in claim_text(dangerous, context=original['claims'])
    literal = deepcopy(dangerous)
    literal['value'] = '[{"family":"literal JSON string"}]'
    literal_body = claim_text(literal)
    assert literal['value'] in visible_text(literal_body)
    assert not any((table and '模型族' in table[0] for table in table_rows(literal_body)))
    assert snapshot.as_dict() == original
    assert client is not auxiliary and loop.client is client and (loop.auxiliary_llm_client is auxiliary)
    final_products = []
    for claim in compound:
        traces = [t for t in answer['render_trace'] if t['kind'] == 'claim' and t['ref'] == claim['id'] and (t['disposition'] == 'accepted')]
        assert traces
        for trace in traces:
            shown = answer['body'][trace['start']:trace['end']]
            assert shown == span_text(answer, trace) and shown
            cells = Cells()
            cells.feed(mistune.create_markdown(plugins=['table'])(shown))
            assert all((value in cells.cells for value in leaves(claim['value'])))
        assert claim['target']['tool'] == 'curve_fitting' and claim['target']['dataset'] == 'curve_readable'
        assert claim['target']['parameters'] == registry.get(claim['target']['tool']).effective_arguments(arguments) and (not claim['target'].get('completion_gap'))
        final_products.append({'claim_id': claim['id'], 'path': claim['basis_refs'][0]['result_path'], 'traces': traces})
    answer_raw = (cfg.sessions_resolved / loop.session_id / owner['answer_ref']['path']).read_bytes()
    assert 'sha256:' + hashlib.sha256(answer_raw).hexdigest() == owner['answer_ref']['sha256'] and json.loads(answer_raw) == answer
    assert answer['content_sha256'] == owner['answer_sha256'] == 'sha256:' + hashlib.sha256(answer['body'].encode()).hexdigest()
    from pathlib import Path
    import os
    evidence = Path(os.environ['DATA_AGENT_S3_ASK_EVIDENCE'])


def test_s4_scalar_grouping_preserves_identity_owners_limits_and_body_positions(engine):
    from copy import deepcopy
    from data_agent.agent.publication.renderer import Renderer
    from data_agent.agent.publication.native import resolve_native_products
    from tests.test_trusted_publication_semantics import execute
    loop,_=engine
    rid,_=execute(loop,'compare_periods',{'name':'orders','date_col':'day','metrics':'amount','period_a':'2026-09-01~2026-09-06','period_b':'2026-09-07~2026-09-12'})
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    source=next(c for c in claims if c['basis_refs'][0]['result_path']==['metrics','amount','exact_aggregates','period_a'])
    original=deepcopy(source)
    for difference in ('same','receipt','session','version','window','limits','owner','unit_proof','intervening','interleaved'):
        a,b=deepcopy(source),deepcopy(source);b['id']='display_second';b['label']='second scalar';b['value']=None
        if difference=='receipt':b['basis_refs'][0]['receipt_id']='other_receipt'
        if difference=='session':b['basis_refs'][0]['session_id']='other_session'
        if difference=='version':next(iter(b['basis_refs'][0]['data_identities'].values()))['version_id']='other_version'
        if difference=='window':b['scope']['time_scope']='other window'
        if difference=='limits':b['limitations'].append('second claim only')
        if difference=='unit_proof':b['target']['source_unit_proof']={'render_as_source_label':True,'units':['explicit unit']}
        view=Renderer();view.add_claim(a,context=claims,part_id='first',ref=a['id'],requirement_ids=['owner'])
        if difference=='intervening':view.add('chart must stay here',part_id='middle',kind='artifact',ref='chart')
        if difference=='interleaved':
            c=deepcopy(source);c['id']='other_display';c['scope']['dataset']='other_source'
            view.add_claim(c,context=claims,part_id='other',ref=c['id'],requirement_ids=['owner'])
        view.add_claim(b,context=claims,part_id='second',ref=b['id'],requirement_ids=['different_owner'] if difference=='owner' else ['owner'])
        body=view.body;by_id={row['part_id']:row for row in view.trace}
        assert all(body[row['start']:row['end']]==row['rendered_text'] for row in view.trace)
        assert (by_id['first']['start']==by_id['second']['start'])==(difference in ('same','interleaved'))
        assert '未知' in body
        if difference=='limits':assert 'second claim only' in by_id['second']['rendered_text'] and 'second claim only' not in by_id['first']['rendered_text']
        if difference=='owner':assert by_id['first']['requirement_ids']==['owner'] and by_id['second']['requirement_ids']==['different_owner']
        if difference=='intervening':assert by_id['first']['end']<body.index('chart must stay here')<by_id['second']['start']
    assert source==original


@pytest.mark.parametrize('fault',['date','count','extra_column','cutoff'])
def test_describe_observation_metadata_must_match_its_actual_typed_source(fault):
    from copy import deepcopy
    from data_agent.tools.data_understand import validate_observed_date_scope
    schema={'day':pd.Series(pd.to_datetime(['2020-07-01','2020-07-03'])).dtype,'amount':pd.Series([10,20]).dtype}
    original={'shape':{'rows':2},'field_statistics':[{'name':'day','missing_count':0,'unique_values':2,
        'datetime_range':{'min':'2020-07-01 00:00:00','max':'2020-07-03 00:00:00'}}],
        'observation_window':{'kind':'observed_date_columns','collection_cutoff':'unknown','columns':{
            'day':{'min':'2020-07-01 00:00:00','max':'2020-07-03 00:00:00','non_null_rows':2,'distinct_values':2}}}}
    validate_observed_date_scope(original,schema)
    result=deepcopy(original);observed=result['observation_window']
    if fault=='date':observed['columns']['day']['max']='2020-07-04 00:00:00'
    elif fault=='count':observed['columns']['day']['distinct_values']=3
    elif fault=='extra_column':observed['columns']['invented']=deepcopy(observed['columns']['day'])
    else:observed['collection_cutoff']='2020-07-03'
    with pytest.raises(ValueError,match='日期观测'):validate_observed_date_scope(result,schema)
    assert original['observation_window']['columns']['day']['max']=='2020-07-03 00:00:00'


def test_describe_bad_observation_producer_keeps_original_but_cannot_supply_public_products(engine,monkeypatch,tmp_path):
    import json
    from functools import wraps
    from data_agent.agent.publication import native
    from data_agent.tools.registry import registry
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    loop,_=engine
    persist_original_data(loop,'dates',pd.DataFrame({'day':pd.to_datetime(['2020-07-01','2020-07-03']),'amount':[10,20]}))
    native_operation_request(loop,'Describe dates without inventing collection completion or window coverage.',['describe_dataset'])
    producer=registry.get('describe_dataset').func;resolve=native.resolve_native_products;failures=[]
    @wraps(producer)
    def changed(**kwargs):
        result=json.loads(producer(**kwargs));result['observation_window']['columns']['day']['max']='2020-07-04 00:00:00'
        return json.dumps(result)
    def observe(**kwargs):
        try:return resolve(**kwargs)
        except ValueError as error:failures.append(str(error));raise
    monkeypatch.setattr(registry.get('describe_dataset'),'func',changed)
    monkeypatch.setattr(native,'resolve_native_products',observe)
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'dates'})
    # The original result remains a receipt even when its metadata cannot
    # qualify as a public product. The product reader is the tested boundary.
    assert rid and result['observation_window']['columns']['day']['max']=='2020-07-04 00:00:00'
    (tmp_path/'bad-date-producer.original.json').write_text(json.dumps({
        'expected_source_dates':['2020-07-01','2020-07-03'],'receipt_id':rid,'result':result},ensure_ascii=False),encoding='utf-8')
    from data_agent.agent.publication.contracts import ContractError
    with pytest.raises(ContractError,match='日期观测'):
        products=native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)
        (tmp_path/'unexpected-qualified-date-products.original.json').write_text(json.dumps(products,ensure_ascii=False),encoding='utf-8')
    assert failures and all('日期观测' in error for error in failures)
    assert not committed_answer_refs(loop.session_id)
