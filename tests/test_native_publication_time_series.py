
from data_agent.session.history import committed_answer_refs
from copy import deepcopy
from tests.support.rendered_text import span_text
from tests.support.publication_inputs import verified_dispatch_original
from data_agent.tools.registry import registry
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_method_call, native_method_result
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from data_agent.agent.publication import runtime as _publication_owner
import json as _component_json
from tests.support.component_drafts import compose_component
"""Native temporal analysis, forecasts, and exact period comparisons."""

import json

import pandas as pd
import pytest

from tests.support.native_method_cases import (
    _forecast_args,
    _forecast_frame,
    _periods_args,
    _periods_frame,
    _time_series_args,
    _time_series_frame,
)
from tests.support.native_publication_cases import _s1_register, _save_native_case_observation, declared_product_ids
from tests.support.rendered_text import has_number, visible_text
from tests.test_trusted_publication_semantics import engine, execute
from tests.support.markdown_emitter import markdown_from_typed


def test_original_year_window_keeps_all_current_curve_observations(engine):
    # VP-C05 / CP-AC11. The receipt and its exact leaf identities retain all
    # 365 observations. The companion normal request selects one series product.
    import hashlib
    import os
    from pathlib import Path
    from tests.support.synthesis_publication import _curve_actual
    from data_agent.config import get_config

    loop, _, rid, result = _curve_actual(engine, days=365, scenarios=False)
    snapshot = component_snapshot(loop)
    points = [claim for claim in snapshot.as_dict()['claims']
              if claim['basis_refs'][0]['receipt_id'] == rid
              and len(claim['basis_refs'][0]['result_path']) == 3
              and claim['basis_refs'][0]['result_path'][0] == 'points']
    receipt = next(row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid)
    raw = (get_config().sessions_resolved / loop.session_id / receipt['detail_ref']['path']).read_bytes()
    expected = [round(.5 * day ** (-.4), 4) for day in range(1, 366)]
    assert json.loads(raw) == result
    assert 'sha256:' + hashlib.sha256(raw).hexdigest() == receipt['detail_ref']['sha256']
    assert result['effective_n'] == 365
    assert [row['x'] for row in result['points']] == list(range(1, 366))
    assert [row['y'] for row in result['points']] == expected
    assert len(points) == len({point['id'] for point in points}) == 365
    for index, point in enumerate(points):
        proof, = point['basis_refs']
        assert proof['result_path'] == ['points', index, 'y']
        assert proof['session_id'] == loop.session_id and proof['receipt_id'] == rid
        assert proof['result_sha256'] == receipt['structured_result_sha256']
        assert proof['data_identities'] == receipt['data_identities']
        assert point['value'] == expected[index]
        assert point['target']['tool'] == 'curve_fitting'
        assert point['target']['parameters'] == registry.get('curve_fitting').effective_arguments(receipt['arguments'])
    evidence = Path(os.environ['DATA_AGENT_S3_ASK_EVIDENCE'])
    (evidence / 'curve_year365_complete.json').write_text(json.dumps({
        'session_id': loop.session_id, 'receipt': receipt, 'result': result,
        'snapshot': snapshot.as_dict(), 'raw_sha256': hashlib.sha256(raw).hexdigest(),
        'scope': 'actual producer, original bytes and all 365 leaf identities',
    }, ensure_ascii=False, indent=2), encoding='utf8')


def test_original_year_window_normal_request_preserves_every_current_quantity(engine, tmp_path, monkeypatch):
    from copy import deepcopy
    import hashlib
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_references import expand_reference_tables
    from data_agent.session.history import load_session
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from tests.support.publication_runtime import _NativeProductModel, published_refs
    from tests.support.review_observation import observed_turn
    from tests.support.slice3_publication import _joint_trust_original
    loop, cfg = engine
    name = '渠道 A'
    original = '解释 ' + name + ' D1 至 D365 的原观测及 D30 边界'
    frame = pd.DataFrame({'day': range(1, 366), 'retention': [round(0.5 * day ** (-0.4), 4) for day in range(1, 366)]})
    _joint_trust_original(loop, name, frame)
    loop.context.workspace.persist_dataset(loop.session_id, name)
    loop.context.workspace.save_meta(loop.session_id)
    args = {'name': name, 'x_col': 'day', 'y_col': 'retention'}
    specs = [{'kind': k, 'scope': {'datasets': [name], **({'quantity': 'value'} if k == 'measurement' else {})}} for k in ('series', 'fit', 'measurement')]

    class OriginalYear(_NativeProductModel):

        def chat(self, messages, system='', **kwargs):
            response = super().chat(messages, system=system, **kwargs)
            if '</accepted_answer_contract>\n' in system and response.text and not response.tool_calls:
                self.terminal_view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            return response
    model = OriginalYear(original, name, 'curve_fitting', deepcopy(args), specs, preparatory_calls=[('start_analysis', {'datasets': [name]})], product_filters=[{'kind': 'claim', 'tool': 'curve_fitting', 'dataset': name, 'product_kind': 'series'}], terminal_content=[{'purpose': 'interpretation', 'text': '完整保留当前观测；拟合仅描述这些观测，样本外预测尚未验证。'}])
    loop.client = loop.auxiliary_llm_client = model
    from data_agent.agent.publication import runtime
    original_share = runtime._share_slot_claim_metadata

    def observe_context(context):
        shared = original_share(context)
        (tmp_path / 'year365-precompact-model-context.json').write_text(json.dumps(context, ensure_ascii=False), encoding='utf8')
        (tmp_path / 'year365-model-context-sizes.json').write_text(json.dumps({key: {'bytes': len(json.dumps(value, ensure_ascii=False).encode('utf8')), 'members': len(value) if isinstance(value, (list, dict)) else None} for key, value in context.items()}, ensure_ascii=False, indent=2), encoding='utf8')
        return shared
    monkeypatch.setattr(runtime, '_share_slot_claim_metadata', observe_context)
    response = observed_turn(loop, original)
    assert [n for n in model.calls if n != 'tool_search'] == ['start_analysis', 'curve_fitting']
    saved = load_session(loop.session_id)
    message = next((m for m in reversed(saved['messages']) if m.get('answer_ref')))
    answer = read_answer(loop.session_id, message['answer_ref'])
    assert answer['body'] == message['content'] == response.content and answer['audit_status'] == 'reviewed'
    root, = [r for r in answer['source_snapshot']['requirements'] if r.get('request_root')]
    assert root['source_request'] == original
    assert not answer['issues'] and answer['requirement_outcomes'] == [{'requirement_id': root['id'], 'source_turn': root['source_turn'], 'status': 'answered', 'reason': ''}]
    receipt, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'curve_fitting']
    assert receipt['arguments'] == args and receipt['required_delivery_ids']
    raw = (cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']).read_bytes()
    result = json.loads(raw)
    assert 'sha256:' + hashlib.sha256(raw).hexdigest() == receipt['detail_ref']['sha256']
    expected = [round(0.5 * day ** (-0.4), 4) for day in range(1, 366)]
    assert result['effective_n'] == 365 and [p['x'] for p in result['points']] == list(range(1, 366))
    assert [p['y'] for p in result['points']] == expected and 'scenarios' not in result
    public = published_refs(answer, 'claim')
    series, = [c for c in answer['source_snapshot']['claims'] if c['id'] in public and c['basis_refs'][0]['receipt_id'] == receipt['id'] and (c['basis_refs'][0]['result_path'] == ['points'])]
    assert series['value'] == result['points'] and series['unit'] is None
    method = series['target']['curve_observation']
    assert method['observed_x_range'] == [1.0, 365.0] and method['effective_n'] == 365
    assert method['configuration']['mode'] == 'long_columns' and method['value_fields'] == ['retention'] and (method['coordinate_fields'] == ['day'])
    scalars = {c['basis_refs'][0]['result_path'][1]: c for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['receipt_id'] == receipt['id'] and len(c['basis_refs'][0]['result_path']) == 3 and (c['basis_refs'][0]['result_path'][0] == 'points')}
    refs = expand_reference_tables(model.terminal_view)
    before = json.loads((tmp_path / 'year365-precompact-model-context.json').read_text('utf8'))
    assert 'presentation_slots' not in before and 'presentation_slots' not in model.terminal_view
    for slot, original_ref in before['answer_references'].items():
        restored = deepcopy(refs[slot])
        if 'role_ref' in restored:
            restored['producer_role'] = model.terminal_view['reference_roles'][restored.pop('role_ref')]
        assert restored == original_ref
    offered = {r['path'][0]: r for r in refs.values() if r['kind'] == 'quantity' and r.get('claim_id') == series['id'] and (len(r.get('path', ())) == 2) and (r['path'][1] == 'y')}
    assert set(offered) == set(scalars) == set(range(365))
    for index in range(365):
        point = scalars[index]
        proof, = point['basis_refs']
        row = offered[index]
        assert proof['result_path'] == ['points', index, 'y']
        assert proof['session_id'] == loop.session_id and proof['receipt_id'] == receipt['id']
        assert proof['result_sha256'] == receipt['structured_result_sha256'] and proof['data_identities'] == receipt['data_identities']
        assert point['value'] == row['value'] == expected[index] and row.get('unit') == point['unit'] is None
        assert row['coordinate']['x'] == result['points'][index]['x'] == index + 1
        assert point['target']['parameters'] == registry.get(point['target']['tool']).effective_arguments(args)
    traces = [t for t in answer['render_trace'] if t['kind'] == 'claim' and t['ref'] == series['id'] and (t['disposition'] == 'accepted')]
    assert traces and all((answer['body'][t['start']:t['end']] == span_text(answer, t) for t in traces))
    assert all((['target', 'curve_observation', 'observed_x_range'] in t['product_detail_paths'] and ['target', 'curve_observation', 'effective_n'] in t['product_detail_paths'] for t in traces))
    from tests.support.rendered_text import has_record
    assert all((any((has_record(span_text(answer, t), {'x（原值）': i + 1, '观测值（原值）': expected[i]}) for t in traces)) for i in range(365)))
    aa_path = cfg.sessions_resolved / loop.session_id / message['answer_ref']['path']
    aa_raw = aa_path.read_bytes()
    assert answer['body'].replace('\r\n', '\n') in answer['body'].replace('\r\n', '\n')
    app = create_app()
    app.config['agent_manager'] = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    with app.test_client() as http:
        cold = http.get('/api/sessions/' + loop.session_id).get_json()
    assert any((m.get('answer_ref') == message['answer_ref'] and m['content'] == answer['body'] for m in cold['messages']))
    with use_agent_context(loop.context):
        assert read_answer(loop.session_id, message['answer_ref']) == answer
    assert aa_path.read_bytes() == aa_raw and 'sha256:' + hashlib.sha256(aa_raw).hexdigest() == message['answer_ref']['sha256']


@pytest.mark.parametrize("method",["simple","prophet"])
def test_s1_forecast_rejects_retired_algorithm_aliases(engine,method):
    loop,_=engine
    result=native_method_result(loop, "forecast",{"name":"orders","target_col":"amount","date_col":"day","periods":3,"method":method})
    assert result.data and result.data['error_type']=='invalid_tool_arguments',result
    assert result.data['phase']=='admission' and result.data['path']==['method']
    assert not [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='forecast']


@pytest.mark.parametrize(("overrides", "expected_error"), [
    ({"date_col": "missing"}, "列不存在: missing"),
    ({"value_col": "missing"}, "列不存在: missing"),
    ({"value_col": "amount", "target_col": "other"}, "value_col 与 target_col 冲突"),
], ids=["args0", "args1", "args2"])
def test_time_series_explicit_column_identity_and_alias_conflict_refuse(engine, overrides, expected_error):
    loop, _ = engine
    frame = _time_series_frame()
    frame["other"] = 2.0
    persist_original_data(loop, "orders", frame)

    result = native_method_result(loop, "analyze_time_series", {**_time_series_args(), **overrides})

    assert result.data["phase"] == "execution"
    assert result.data["code"] == "tool_execution_error"
    assert expected_error in result.data["error"]
    assert not [row for row in loop.context.analysis_state.tool_receipts if row["tool_name"] == "analyze_time_series"]


def test_time_series_bad_numeric_is_explicit_error_without_silent_filter(engine):
    loop, _ = engine
    frame = _time_series_frame()
    frame["amount"] = frame.amount.astype(object)
    frame.loc[0, "amount"] = "bad"
    persist_original_data(loop, "orders", frame)

    result = native_method_result(loop, "analyze_time_series", _time_series_args())

    assert result.data["phase"] == "execution"
    assert result.data["code"] == "tool_execution_error"
    assert "未静默排除或换列" in result.data["error"]
    assert not [row for row in loop.context.analysis_state.tool_receipts if row["tool_name"] == "analyze_time_series"]


def test_time_series_original_linear_index_slope_and_acf_are_not_seasonal_validation(engine):
    from data_agent.tools.eda import analyze_time_series
    loop,_=engine;persist_original_data(loop, "orders",_time_series_frame())
    r=json.loads(native_method_call(loop, 'analyze_time_series', **_time_series_args()))
    assert r["statistics"]=={"mean":15.5,"std":8.6554,"min":1.,"max":30.}
    assert r["trend"]["slope"]==1. and r["trend"]["axis"]=="sorted_observation_index"
    assert r["seasonality"]["threshold_exceeded"] is True and r["seasonality"]["seasonality_validated"] is False
    assert len(r["autocorrelation"])==15 and all(v["autocorrelation"]==1. for v in r["autocorrelation"])
    assert any("不证明季节性" in v for v in r["limitations"])


@pytest.mark.parametrize("case",["zero","many"])
def test_time_series_complete_windows_zero_percentage_unknown_and_original_absolute_change(engine,case):
    from data_agent.tools.eda import analyze_time_series
    loop,_=engine;frame=_time_series_frame(case);persist_original_data(loop, "orders",frame)
    r=json.loads(native_method_call(loop, 'analyze_time_series', **_time_series_args()));window=max(3,len(frame)//5)
    assert len(r["window_comparisons"])==len(frame)-2*window
    for row in r["window_comparisons"]:
        i=row["index"];before=sum(frame.amount.iloc[i-window:i])/window;after=sum(frame.amount.iloc[i:i+window])/window
        assert row["before_mean"]==pytest.approx(before) and row["after_mean"]==pytest.approx(after) and row["absolute_change"]==pytest.approx(after-before)
        if before:assert row["change_pct"]==round((after-before)/abs(before)*100,2)
    if case=="zero":
        mid=next(v for v in r["window_comparisons"] if v["index"]==15)
        assert mid["absolute_change"]==10. and mid["change_pct"] is None and mid["threshold_exceeded"] is None
    else:assert len(r["change_points"])==24 and {v["index"] for v in r["change_points"]}==set(range(8,32))


@pytest.mark.parametrize("case",["constant","short"])
def test_time_series_undefined_inference_and_acf_are_json_unknown(engine,case):
    from data_agent.tools.eda import analyze_time_series
    loop,_=engine;persist_original_data(loop, "orders",_time_series_frame(case))
    r=json.loads(native_method_call(loop, 'analyze_time_series', **_time_series_args()),parse_constant=lambda v:(_ for _ in ()).throw(ValueError(v)))
    assert r["trend"]["p_value"] is None and r["trend"]["significant"] is None
    assert r["seasonality"]["autocorrelation"] is None and r["seasonality"]["threshold_exceeded"] is None
    if case=="short":assert r["trend"]["slope"] is None


def test_time_series_joint_scope_excludes_only_invalid_dates_missing_or_nonfinite(engine):
    from data_agent.tools.eda import analyze_time_series
    loop,_=engine;persist_original_data(loop, "orders",_time_series_frame("missing"))
    r=json.loads(native_method_call(loop, 'analyze_time_series', **_time_series_args()))
    a=r["observation"];assert a["source_rows"]==30 and a["effective_rows"]==26 and a["excluded_rows"]==4
    assert [a[k] for k in ["missing_date","invalid_date","missing_value","nonfinite_value"]]==[1,1,1,1]
    assert r["status"]=="partial" and r["statistics"]["mean"]==17.5


def test_time_series_duplicate_dates_irregular_spacing_keep_per_record_axis(engine):
    from data_agent.tools.eda import analyze_time_series
    loop,_=engine;persist_original_data(loop, "orders",_time_series_frame("irregular"))
    r=json.loads(native_method_call(loop, 'analyze_time_series', **_time_series_args()))
    assert r["data_points"]==4 and r["trend"]["slope"]==1. and r["trend"]["axis"]=="sorted_observation_index"
    assert r["observation"]["duplicate_date_rows"]==1 and r["observation"]["unique_dates"]==3 and r["observation"]["equal_intervals"] is False


def test_time_series_auto_and_target_alias_disclose_actual_columns(engine):
    from data_agent.tools.eda import analyze_time_series
    loop,_=engine;frame=_time_series_frame();frame["day"]=frame.day.astype(str);persist_original_data(loop, "orders",frame)
    r=json.loads(native_method_call(loop, 'analyze_time_series', "orders"));alias=json.loads(native_method_call(loop, 'analyze_time_series', "orders",date_col="day",target_col="amount"))
    assert r["parameters"]==alias["parameters"]=={"date_col":"day","value_col":"amount"}
    assert r["inferred_columns"]=={"date_col":"day","value_col":"amount"}


@pytest.mark.parametrize("fault",["statistics","slope","window","acf","observation","parameters"])
def test_time_series_closed_adapter_rejects_real_source_or_method_tampering(engine,monkeypatch,tmp_path,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine;persist_original_data(loop, "orders",_time_series_frame())
    rid,_=execute(loop,"analyze_time_series",_time_series_args());original=native.load_receipt_result
    mutations=[]
    def changed(**kw):
        context,receipt,r,binding=original(**kw)
        assert receipt["id"]==rid
        original_result=deepcopy(r);r=deepcopy(r)
        if fault=="statistics":r["statistics"]["mean"]=999.
        elif fault=="slope":r["trend"]["slope"]=999.
        elif fault=="window":r["window_comparisons"][0]["absolute_change"]=999.
        elif fault=="acf":r["seasonality"]["seasonality_validated"]=True
        elif fault=="observation":r["observation"]["effective_rows"]=999
        else:r["parameters"]["value_col"]="other"
        assert r!=original_result
        mutations.append({"receipt_id":receipt["id"],"detail_ref":dict(receipt["detail_ref"]),
            "result_sha256":binding["result_sha256"],"original_result":original_result,"mutated_result":r})
        return context,receipt,r,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    with pytest.raises(ValueError) as rejected:native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    _save_native_case_observation(tmp_path,loop,"time-series-adapter-rejection",fault=fault,
        mutations=mutations,rejected_type=type(rejected.value).__name__,rejected_code=getattr(rejected.value,"code",None))
    assert mutations, "The real original receipt must be loaded and changed before the adapter rejects."
    assert isinstance(rejected.value,ContractError) and rejected.value.code=="result_contract_mismatch"


@pytest.mark.parametrize("fault",[None,"date","value","metric","kind"])
def test_time_series_exact_formal_business_parameters_and_product_kind(engine,tmp_path,fault):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    from tests.support.publication_runtime import _NativeProductModel
    loop,_=engine;persist_original_data(loop, "orders",_time_series_frame())
    params={"time_series_date_col":"day","time_series_value_col":"amount","time_series_output":"statistics"}
    if fault=="date":params["time_series_date_col"]="missing"
    if fault=="value":params["time_series_value_col"]="other"
    spec={"kind":"fit" if fault=="kind" else "table","scope":{"datasets":["orders"],"metrics":["other" if fault=="metric" else "amount"],"parameters":params}}
    declaration=_s1_register(loop,"交付原时间序列统计和边界",[spec]);rid,result=execute(loop,"analyze_time_series",_time_series_args())
    snapshot=component_snapshot(loop);host=snapshot.as_dict();row=host["requirements"][0]
    _save_native_case_observation(tmp_path,loop,"time-series-formal-scope",fault=fault,declaration=declaration,
        receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid),result=result,host=host)
    if fault is not None:
        assert not declared_product_ids(snapshot.as_dict()), "A wrong formal method scope cannot gain delivery credit."
        return
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    assert set(declaration['requirement_ids'])<=set(verified_dispatch_original(loop,receipt)[0]['requirement_ids'])
    assert receipt["arguments"]==_time_series_args()
    expected={"mean":15.5,"std":8.6554,"min":1.,"max":30.}
    assert result["statistics"]==expected and result["parameters"]=={"date_col":"day","value_col":"amount"}
    assert result["seasonality"]["seasonality_validated"] is False
    claims=[c for c in host["claims"] if c["id"] in declared_product_ids(host)]
    assert len(claims)==1 and claims[0]["value"]==expected
    assert claims[0]["target"]["business_product"]["metrics"]==["amount"]
    assert claims[0]["target"]["business_product"]["parameters"]==params
    loop.auxiliary_llm_client=_NativeProductModel('explicit time-series fact mechanism review',None,None,{},[],review_original=declaration['original_text'],review_proposals=declaration['deliveries'])
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    assert all(has_number(body,k,v) for k,v in expected.items())
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1];accepted=read_answer(loop.session_id,saved["answer_ref"])
    assert accepted["body"]==body==saved["content"]
    assert accepted["source_snapshot"]["claims"]==host["claims"]
    assert accepted["requirement_outcomes"][0]["status"]=="answered"
    _save_native_case_observation(tmp_path,loop,"time-series-published-saved",answer=accepted,message=saved)


@pytest.mark.parametrize("value",[None,float("inf")])
def test_time_series_no_finite_observations_keeps_scope_and_unknown_descriptions(engine,value):
    from data_agent.tools.eda import analyze_time_series
    loop,_=engine;frame=pd.DataFrame({"day":pd.date_range("2026-09-01",periods=5),"amount":[value]*5});persist_original_data(loop, "orders",frame)
    r=json.loads(native_method_call(loop, 'analyze_time_series', **_time_series_args()),parse_constant=lambda v:(_ for _ in ()).throw(ValueError(v)))
    assert r["observation"]["source_rows"]==r["observation"]["excluded_rows"]==5 and r["data_points"]==0
    assert all(v is None for v in r["statistics"].values()) and r["date_range"]=={"start":None,"end":None}
    assert r["trend"]["slope"] is None and r["status"]=="partial"


@pytest.mark.parametrize("method",["auto","backtest"])
def test_forecast_full_hourly_timestamps_and_original_candidate_predictions(engine,method):
    from data_agent.tools.ml import forecast
    loop,_=engine;persist_original_data(loop, "orders",_forecast_frame())
    r=json.loads(native_method_call(loop, 'forecast', **_forecast_args(method=method)),parse_constant=lambda v:(_ for _ in ()).throw(ValueError(v)))
    assert [pd.Timestamp(x["date"]) for x in r["forecast"]]==list(pd.date_range("2026-09-02 06:00:00",periods=3,freq="h"))
    assert [x["yhat"] for x in r["forecast"]]==[31.,32.,33.]
    assert r["parameters"]["backtest_scheme"]=="ordered_holdout" and r["parameters"]["validation_points"]==3
    assert r['backtest_split']=={'training_points':27,'validation_points':3,
        'training_range':{'start':'2026-09-01T00:00:00','end':'2026-09-02T02:00:00'},
        'validation_range':{'start':'2026-09-02T03:00:00','end':'2026-09-02T05:00:00'}}
    assert r["backtest"]["candidates_mae"]=={"naive_last_value":2.,"linear_trend":0.}
    assert r["interval"]["coverage_probability"] is None and r["interval"]["future_uncertainty_validated"] is False
    assert "未校准" in " ".join(r["limitations"])


def test_forecast_single_residual_keeps_point_but_never_zero_fills_band(engine):
    import numpy as np
    from data_agent.tools.ml import forecast
    loop,_=engine;f=_forecast_frame("single");persist_original_data(loop, "orders",f)
    r=json.loads(native_method_call(loop, 'forecast', **_forecast_args(case="single")))
    assert r["forecast"][0]["yhat"]==round(float(f.amount.iloc[-1]),8)
    assert r["backtest"]["mae"]==round(abs(float(f.amount.iloc[-1]-f.amount.iloc[-2])),8)
    assert r["forecast"][0]["yhat_lower"] is r["forecast"][0]["yhat_upper"] is None
    assert r["interval"]["residual_count"]==1 and r["interval"]["residual_std"] is None
    assert r["completion_gaps"]


def test_forecast_original_residual_sample_sd_formula_without_coverage_grant(engine):
    import math,numpy as np
    from data_agent.tools.ml import forecast
    loop,_=engine;f=_forecast_frame("single");persist_original_data(loop, "orders",f)
    r=json.loads(native_method_call(loop, 'forecast', **_forecast_args()));y=f.amount.to_numpy();train=y[:-3];actual=y[-3:]
    # Independent least squares arithmetic, no call to producer/polyfit.
    x=np.arange(len(train));slope=sum((x-x.mean())*(train-train.mean()))/sum((x-x.mean())**2);intercept=train.mean()-slope*x.mean()
    pred={"naive_last_value":np.repeat(train[-1],3),"linear_trend":intercept+slope*np.arange(27,30)}
    scores={k:sum(abs(actual-v))/3 for k,v in pred.items()};selected=min(scores,key=scores.get);res=actual-pred[selected];scale=math.sqrt(sum((res-res.mean())**2)/2)
    assert r["method"]==selected and r["interval"]["residual_std"]==pytest.approx(scale)
    for row in r["forecast"]:assert row["yhat_upper"]-row["yhat_lower"]==pytest.approx(2*1.96*scale,abs=2e-8)
    assert r["interval"]["method"]=="uncalibrated_residual_heuristic"


@pytest.mark.parametrize("case",["missing","duplicates","all_bad"])
def test_forecast_finite_scope_and_duplicate_sum_are_audited(engine,case):
    from data_agent.tools.ml import forecast
    loop,_=engine;persist_original_data(loop, "orders",_forecast_frame(case))
    r=json.loads(native_method_call(loop, 'forecast', **_forecast_args()),parse_constant=lambda v:(_ for _ in ()).throw(ValueError(v)));o=r["observation"]
    assert o["source_rows"]=={"missing":35,"duplicates":60,"all_bad":30}[case]
    assert o["effective_rows"]=={"missing":30,"duplicates":60,"all_bad":0}[case]
    assert o["excluded_rows"]=={"missing":5,"duplicates":0,"all_bad":30}[case]
    assert o["time_points"]==(0 if case=="all_bad" else 30)
    if case=="missing":
        assert [o[k] for k in ["missing_date","invalid_date","missing_value","non_numeric_value","nonfinite_value"]]==[1,1,1,1,1]
        assert [x["yhat"] for x in r["forecast"]]==[31.,32.,33.] and r["completion_gaps"]
    if case=="duplicates":
        assert o["collapsed_duplicate_rows"]==o["duplicate_timestamp_groups"]==30
        assert all(x["input_rows"]==2 for x in o["timestamp_aggregation"])
        assert [x["yhat"] for x in r["forecast"]]==[62.,64.,66.]
    if case=="all_bad":assert r["status"]=="limited" and not r.get("forecast")


def test_original_three_period_amount_forecast_discloses_the_missing_series(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.facts import load_receipt_result
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.review_observation import observed_turn

    loop, _ = engine
    question = "预测未来三期金额"
    parameters = {"name": "orders", "target_col": "amount", "date_col": "day", "periods": 3}
    limitation = "有效时间点不足以同时完成留出回测和预测，本次没有实际预测序列。"
    author = _NativeProductModel(question, "orders", "forecast", parameters, [],
        expected_result_available=False, product_filters=[],
        terminal_content=[{"purpose": "limitation", "text": limitation}])
    loop.client = loop.auxiliary_llm_client = author
    assert loop.context.workspace.get("orders")["amount"].tolist() == [10] * 6 + [20] * 6
    observed_turn(loop, question)
    state = loop.context.analysis_state
    receipt, = [r for r in state.tool_receipts if r["tool_name"] == "forecast"]
    assert receipt["arguments"] == parameters
    result = load_receipt_result(session_id=loop.session_id, receipt_id=receipt["id"])[2]
    assert result["status"] == "limited" and result["reason_code"] == "insufficient_time_points"
    assert result["observation"]["time_points"] == 12 and result["backtest"] == {}
    assert "forecast" not in result
    reference, = committed_answer_refs(state.session_id)
    saved = read_answer(loop.session_id, reference)
    assert len(author.audit_requests) == 1 and saved["audit_status"] == "reviewed"
    root, = [r for r in saved["source_snapshot"]["requirements"] if r["text"] == question]
    outcome, = [o for o in saved["requirement_outcomes"] if o["requirement_id"] == root["id"]]
    assert outcome["status"] == "partial" and limitation in saved["body"]
    assert all(c["target"].get("business_product", {}).get("kind") != "forecast"
               for c in saved["source_snapshot"]["claims"])
    assert not any(t["kind"] == "claim" and t["disposition"] == "accepted" for t in saved["render_trace"])
    assert saved["body"] == loop.messages[-1]["content"]


@pytest.mark.parametrize("case,reason",[("short","insufficient_time_points"),("irregular","missing_time_intervals")])
def test_forecast_rechecks_original_point_and_interval_preconditions_after_filter(engine,case,reason):
    from data_agent.tools.ml import forecast
    loop,_=engine;persist_original_data(loop, "orders",_forecast_frame(case));r=json.loads(native_method_call(loop, 'forecast', **_forecast_args()))
    assert r["reason_code"]==reason and not r.get("forecast") and r["observation"]["time_points"]==len(_forecast_frame(case))


@pytest.mark.parametrize("fault",["date","value","score","band","scope","parameters","split"])
def test_forecast_closed_adapter_rejects_actual_source_and_method_tampering(engine,monkeypatch,tmp_path,fault):
    import copy
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine;persist_original_data(loop, "orders",_forecast_frame());rid,_=execute(loop,"forecast",_forecast_args());original=native.load_receipt_result
    mutations=[]
    def altered(*a,**kw):
        context,receipt,r,binding=original(*a,**kw)
        assert receipt["id"]==rid
        original_result=copy.deepcopy(r);r=copy.deepcopy(r)
        if fault=="date":r["forecast"][0]["date"]="2026-09-02"
        if fault=="value":r["forecast"][0]["yhat"]=999
        if fault=="score":r["backtest"]["mae"]=999
        if fault=="band":r["forecast"][0]["yhat_upper"]=999
        if fault=="scope":r["observation"]["source_rows"]=999
        if fault=="parameters":r["parameters"]["date_col"]="other"
        if fault=='split':r['backtest_split']['training_range']['end']='2026-09-02T05:00:00'
        assert r!=original_result
        mutations.append({"receipt_id":receipt["id"],"detail_ref":dict(receipt["detail_ref"]),
            "result_sha256":binding["result_sha256"],"original_result":original_result,"mutated_result":r})
        return context,receipt,r,binding
    monkeypatch.setattr(native,"load_receipt_result",altered)
    with pytest.raises(ContractError) as rejected:native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    _save_native_case_observation(tmp_path,loop,"forecast-adapter-rejection",fault=fault,
        mutations=mutations,rejected_type=type(rejected.value).__name__,rejected_code=rejected.value.code)
    assert mutations, "The real original receipt must be loaded and changed before the adapter rejects."
    assert rejected.value.code=="result_contract_mismatch"


@pytest.mark.parametrize("fault",[None,"date","method","metric","kind"])
def test_forecast_exact_formal_parameters_and_selected_product(engine,tmp_path,monkeypatch,fault):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.rendered_text import has_record
    import numpy as np
    from contextvars import Context
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.answer_source import build_view
    fits=[];original_fit=np.polyfit
    def observed_fit(*args,**kwargs):
        fits.append(1);return original_fit(*args,**kwargs)
    monkeypatch.setattr(np,'polyfit',observed_fit)
    loop,_=engine;persist_original_data(loop, "orders",_forecast_frame());params={"forecast_periods":3,"forecast_date_col":"day","forecast_method":"auto","forecast_output":"forecast"}
    if fault=="date":params["forecast_date_col"]="other"
    if fault=="method":params["forecast_method"]="backtest"
    spec={"kind":"table" if fault=="kind" else "forecast","scope":{"datasets":["orders"],"metrics":["other" if fault=="metric" else "amount"],"parameters":params}}
    declaration=_s1_register(loop,"交付未来三小时点预测及未校准启发带",[spec]);rid,result=execute(loop,"forecast",_forecast_args());snapshot=component_snapshot(loop);snap=snapshot.as_dict();row=snap["requirements"][0]
    assert len(fits)==2  # one original candidate fit and one final-history fit
    _save_native_case_observation(tmp_path,loop,"forecast-formal-scope",fault=fault,declaration=declaration,
        receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid),result=result,host=snap)
    if fault is not None:
        assert not declared_product_ids(snapshot.as_dict()), "A wrong formal method scope cannot gain delivery credit."
        return
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    assert set(declaration['requirement_ids'])<=set(verified_dispatch_original(loop,receipt)[0]['requirement_ids'])
    assert receipt["arguments"]==_forecast_args()
    assert [pd.Timestamp(v["date"]) for v in result["forecast"]]==list(pd.date_range("2026-09-02 06:00:00",periods=3,freq="h"))
    assert [v["yhat"] for v in result["forecast"]]==[31.,32.,33.]
    assert result["parameters"]["backtest_scheme"]=="ordered_holdout" and result["parameters"]["validation_points"]==3
    assert result["interval"]["coverage_probability"] is None and result["interval"]["future_uncertainty_validated"] is False
    assert result["interval"]["method"]=="uncalibrated_residual_heuristic"
    claims=[c for c in snap["claims"] if c["id"] in declared_product_ids(snap)]
    assert len(claims)==1 and claims[0]["value"]==result["forecast"]
    assert claims[0]["target"]["business_product"]["metrics"]==["amount"]
    assert claims[0]["target"]["business_product"]["parameters"]==params
    assert claims[0]['target']['forecast_method']['backtest_split']==result['backtest_split']
    loop.auxiliary_llm_client=_NativeProductModel('explicit forecast fact mechanism review',None,None,{},[],review_original=declaration['original_text'],review_proposals=declaration['deliveries'])
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    assert "未校准" in visible_text(body)
    assert all(has_record(body,v) for v in result["forecast"])
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1];accepted=read_answer(loop.session_id,saved["answer_ref"])
    assert accepted["body"]==body==saved["content"]
    assert accepted["source_snapshot"]["claims"]==snap["claims"]
    assert accepted["requirement_outcomes"][0]["status"]=="answered"
    assert '回测拟合训练覆盖' in visible_text(body) and '留出验证覆盖' in visible_text(body)
    assert Context().run(lambda:build_view(read_answer(loop.session_id,saved['answer_ref']),'turn'))[0]['body']==body
    assert Context().run(lambda:read_products(loop.context.analysis_state,receipt))==read_products(loop.context.analysis_state,receipt)
    assert len(fits)==2, 'Warm/cold products and exact AA reads must not fit again.'
    _save_native_case_observation(tmp_path,loop,"forecast-published-saved",answer=accepted,message=saved)


@pytest.mark.parametrize("column",["date_col","target_col"])
def test_forecast_explicit_missing_columns_do_not_infer_replacement(engine,column):
    from data_agent.tools.ml import forecast
    loop,_=engine;persist_original_data(loop, "orders",_forecast_frame());args=_forecast_args();args[column]="missing"
    r=json.loads(native_method_call(loop, 'forecast', **args));assert r["error_type"]=="forecast_failed" and not r.get("forecast")


def test_forecast_inferred_date_identity_and_zero_width_calculable_band(engine):
    from data_agent.tools.ml import forecast
    loop,_=engine;f=_forecast_frame();f["amount"]=4.;persist_original_data(loop, "orders",f)
    r=json.loads(native_method_call(loop, 'forecast', "orders","amount",periods=3))
    assert r["date_col"]==r["parameters"]["date_col"]=="day" and r["method"]=="naive_last_value"
    assert r["interval"]["residual_std"]==0. and r["interval"]["future_uncertainty_validated"] is False
    assert all(row["yhat"]==row["yhat_lower"]==row["yhat_upper"]==4. for row in r["forecast"])


@pytest.mark.parametrize("n,expected",[(20,"insufficient_time_points"),(30,"missing_time_intervals")])
def test_forecast_exclusion_rechecks_points_and_spacing_without_fill(engine,n,expected):
    from data_agent.tools.ml import forecast
    loop,_=engine;f=_forecast_frame().iloc[:n].copy();f.loc[8,"amount"]=float("inf");persist_original_data(loop, "orders",f)
    r=json.loads(native_method_call(loop, 'forecast', **_forecast_args()));assert r["reason_code"]==expected and not r.get("forecast")
    assert r["observation"]["excluded_rows"]==1 and r["observation"]["time_points"]==n-1


@pytest.mark.parametrize("fault",["text","missing_metric","duplicate_metric","missing_dimension","duplicate_dimension","missing_date"])
def test_periods_explicit_input_identity_refuses_silent_replacement_or_string_sum(engine,fault):
    from data_agent.tools.eda import compare_periods
    loop,_=engine;persist_original_data(loop, "orders",_periods_frame("text" if fault=="text" else "regular"));args=_periods_args()
    if fault=="missing_metric":args["metrics"]="amount,missing"
    if fault=="duplicate_metric":args["metrics"]="amount,amount"
    if fault=="missing_dimension":args["dimensions"]="missing"
    if fault=="duplicate_dimension":args["dimensions"]="group,group"
    if fault=="missing_date":args["date_col"]="missing"
    r=native_method_call(loop, 'compare_periods', **args);assert r.startswith("Error:") or json.loads(r).get("error"),r


@pytest.mark.parametrize("case,a,b,d",[("regular",30.,70.,40.),("missing",20.,70.,50.),("nonfinite",20.,70.,50.),("unknown",None,70.,None),("zero",0.,70.,70.)])
def test_periods_original_sum_unknown_zero_and_per_period_finite_scope(engine,case,a,b,d):
    from data_agent.tools.eda import compare_periods
    loop,_=engine;persist_original_data(loop, "orders",_periods_frame(case));r=json.loads(native_method_call(loop, 'compare_periods', **_periods_args()),parse_constant=lambda v:(_ for _ in ()).throw(ValueError(v)))
    item=r["metrics"]["amount"];assert item["exact_aggregates"]=={"period_a":a,"period_b":b,"diff":d}
    assert item["daily_avg_a"]==(None if a is None else a/2) and item["daily_avg_b"]==35.
    o=item["observation"];assert o["period_a"]["source_rows"]==2 and o["period_b"]["effective_rows"]==2
    assert o["period_a"]["effective_rows"]=={"regular":2,"missing":1,"nonfinite":1,"unknown":0,"zero":2}[case]
    if case in {"unknown","zero"}:assert item["change_pct"] is None
    if case in {"missing","nonfinite","unknown"}:assert item["completion_gaps"]


def test_periods_invalid_date_range_audit_is_not_silently_complete(engine):
    from data_agent.tools.eda import compare_periods
    loop,_=engine;persist_original_data(loop, "orders",_periods_frame("invalid_date"));r=json.loads(native_method_call(loop, 'compare_periods', **_periods_args()))
    assert r["observation"]["source_rows"]==6 and r["observation"]["invalid_date"]==r["observation"]["missing_date"]==1
    assert r["observation"]["date_excluded_rows"]==2 and r["completion_gaps"]
    assert r["metrics"]["amount"]["exact_aggregates"]["diff"]==40.


def test_periods_new_group_has_unknown_absent_sum_and_real_counts(engine):
    from data_agent.tools.eda import compare_periods
    loop,_=engine;persist_original_data(loop, "orders",_periods_frame("new_group"));r=json.loads(native_method_call(loop, 'compare_periods', **_periods_args(dimensions="group")))
    b=next(row for row in r["comparisons"] if row["dimension"]=="B")["amount"]
    assert b["exact_aggregates"]=={"a":None,"b":40.,"diff":None} and b["observation"]["a"]["effective_rows"]==0
    assert b["daily_avg_a"] is None and b["daily_avg_b"]==20.


@pytest.mark.parametrize("fault",["coherent_values","daily","scope","parameters"])
def test_periods_closed_adapter_rejects_coherent_but_false_actual_values(engine,monkeypatch,tmp_path,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine;persist_original_data(loop, "orders",_periods_frame());rid,_=execute(loop,"compare_periods",_periods_args());original=native.load_receipt_result
    mutations=[]
    def changed(**kw):
        ctx,receipt,r,binding=original(**kw)
        assert receipt["id"]==rid
        original_result=deepcopy(r);r=deepcopy(r)
        if fault=="coherent_values":
            item=r["metrics"]["amount"];item["exact_aggregates"].update(period_a=40.,diff=30.);item.update(period_a=40.,diff=30.,change_pct=75.,daily_avg_a=20.,daily_avg_diff=15.,daily_avg_change_pct=75.)
        if fault=="daily":r["metrics"]["amount"]["daily_avg_a"]=999
        if fault=="scope":r["period_a"]["rows"]=99
        if fault=="parameters":r.setdefault("parameters",{})["date_col"]="other"
        assert r!=original_result
        mutations.append({"receipt_id":receipt["id"],"detail_ref":dict(receipt["detail_ref"]),
            "result_sha256":binding["result_sha256"],"original_result":original_result,"mutated_result":r})
        return ctx,receipt,r,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    with pytest.raises(ValueError) as rejected:native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    _save_native_case_observation(tmp_path,loop,"period-adapter-rejection",fault=fault,mutations=mutations,
        rejected_type=type(rejected.value).__name__,rejected_code=getattr(rejected.value,"code",None))
    assert mutations, "The real original receipt must be loaded and changed before rejection."
    # The retired publication counter replay no longer re-counts this source.
    # Its actual original rows and this exact injected change remain observed;
    # the unique adapter rejects the changed member against its sealed digest.
    if fault=='scope':
        assert mutations[0]['original_result']['period_a']['rows']==2
        assert mutations[0]['mutated_result']['period_a']['rows']==99
    assert isinstance(rejected.value,ContractError) and rejected.value.code=='result_contract_mismatch'


@pytest.mark.parametrize("fault",[None,"date","dimensions","formula","metric","kind"])
def test_periods_closed_plan_preserves_exact_scope_and_real_audit_product(engine,tmp_path,fault):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.rendered_text import has_record
    loop,_=engine;persist_original_data(loop, "orders",_periods_frame());params={"comparison_date_col":"day","comparison_dimensions":[],"comparison_output":"comparison", "period_a":"2026-09-01~2026-09-02","period_b":"2026-09-03~2026-09-04"}
    if fault=="date":params["comparison_date_col"]="other"
    if fault=="dimensions":params["comparison_dimensions"]=["group"]
    if fault=="formula":params["comparison_formulas"]={"amount":{"operator":"ratio_of_sums","numerator":"amount","denominator":"other"}}
    spec={"kind":"fit" if fault=="kind" else "table","scope":{"datasets":["orders"],"metrics":["other" if fault=="metric" else "amount"],"parameters":params}}
    declaration=_s1_register(loop,"交付原两期比较和有效范围",[spec]);rid,result=execute(loop,"compare_periods",_periods_args());snapshot=component_snapshot(loop);host=snapshot.as_dict();row=host["requirements"][0]
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    _save_native_case_observation(tmp_path,loop,"period-formal-scope",fault=fault,declaration=declaration,receipt=receipt,result=result,host=host)
    if fault is not None:
        assert not declared_product_ids(snapshot.as_dict()), "A wrong formal scope cannot gain delivery credit."
        return
    assert set(declaration['requirement_ids'])<=set(verified_dispatch_original(loop,receipt)[0]['requirement_ids'])
    assert receipt["arguments"]==_periods_args()
    item=result["metrics"]["amount"]
    assert item["exact_aggregates"]=={"period_a":30.,"period_b":70.,"diff":40.}
    assert {k:item[k] for k in ("daily_avg_a","daily_avg_b","daily_avg_diff","change_pct","daily_avg_change_pct")}=={
        "daily_avg_a":15.,"daily_avg_b":35.,"daily_avg_diff":20.,"change_pct":133.33,"daily_avg_change_pct":133.33}
    claims=[c for c in host["claims"] if c["id"] in declared_product_ids(host)]
    assert len(claims)==1 and claims[0]["value"]==result["metrics"]
    assert claims[0]["target"]["business_product"]["metrics"]==["amount"]
    assert claims[0]["target"]["business_product"]["parameters"]==dict(params,comparison_formulas={})
    loop.auxiliary_llm_client=_NativeProductModel('explicit period fact mechanism review',None,None,{},[],review_original=declaration['original_text'],review_proposals=declaration['deliveries'])
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    assert has_record(body,{"前期合计":30.,"后期合计":70.,"差值":40.,"变化率":"133.33%","前期日均":15.,"后期日均":35.,"日均差值":20.,"日均变化率":"133.33%"})
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1];accepted=read_answer(loop.session_id,saved["answer_ref"])
    assert accepted["body"]==body==saved["content"]
    assert accepted["source_snapshot"]["claims"]==host["claims"]
    assert accepted["requirement_outcomes"][0]["status"]=="answered"
    _save_native_case_observation(tmp_path,loop,"period-published-saved",answer=accepted,message=saved)


@pytest.mark.parametrize("case",["unknown","nonfinite","missing"])
def test_periods_unknown_first_period_does_not_erase_or_downgrade_independent_known_second_period(engine,case):
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine;persist_original_data(loop, "orders",_periods_frame(case));rid,_=execute(loop,"compare_periods",_periods_args());claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    a=next(c for c in claims if c["basis_refs"][0]["result_path"]==["metrics","amount","exact_aggregates","period_a"])
    b=next(c for c in claims if c["basis_refs"][0]["result_path"]==["metrics","amount","exact_aggregates","period_b"])
    assert b["value"]==70. and not b["target"].get("completion_gap")
    assert a["target"].get("completion_gap")


@pytest.mark.parametrize("output",["comparison","observation"])
def test_explicitly_requested_period_audit_table_is_not_deferred_by_model_projection(engine,tmp_path,output):
    from data_agent.agent.publication.runtime import model_publication_context
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.rendered_text import has_record
    loop,_=engine;persist_original_data(loop, "orders",_periods_frame("invalid_date"))
    params={"comparison_date_col":"day","comparison_dimensions":[],"comparison_output":output,"period_a":"2026-09-01~2026-09-02","period_b":"2026-09-03~2026-09-04"}
    declaration=_s1_register(loop,"交付完整审计表和真实范围",[{"kind":"table","scope":{"datasets":["orders"],"metrics":["amount"],"parameters":params}}])
    rid,result=execute(loop,"compare_periods",_periods_args())
    from data_agent.agent.publication.products import collect_products
    products=collect_products(loop.context.analysis_state,loop.session_id)
    snapshot=component_snapshot(loop);host=snapshot.as_dict()
    # The declared delivery admits exactly the products the host declares for it.
    assert declared_product_ids(host)
    rows=catalogue(host['claims'],host['artifacts'],host['effects'],state=loop.context.analysis_state)
    view=model_publication_context(host,loop.context.analysis_state,host['requirements'][0],rows=rows,
        completed_detail={'claim':set(),'artifact':set(),'effect':set()})
    required=declared_product_ids(host)
    assert required and required.issubset({row[0] for row in view["claims"]})
    original={c["id"]:c for c in host["claims"]}
    for row in view["claims"]:
        item=dict(zip(view["claim_fields"],row));assert item["value"]==original[item["id"]]["value"]
        assert view["catalog_context"]["limitations"][item["limitations_ref"]]==original[item["id"]]["limitations"]
    assert not required.intersection(cid for d in view["deferred_details"] for cid in d["claim_ids"])
    assert snapshot.as_dict()==host
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    assert set(declaration['requirement_ids'])<=set(verified_dispatch_original(loop,receipt)[0]['requirement_ids']) and receipt["arguments"]==_periods_args()
    assert result["observation"]["source_rows"]==6 and result["observation"]["valid_date_rows"]==4
    assert result["observation"]["date_excluded_rows"]==2 and result["observation"]["invalid_date"]==result["observation"]["missing_date"]==1
    assert result["completion_gaps"] and result["metrics"]["amount"]["exact_aggregates"]["diff"]==40.
    claims=[original[cid] for cid in required]
    assert len(claims)==1 and claims[0]["value"]==result["observation" if output=="observation" else "metrics"]
    # Since the settlement flip the once review owns coverage: it accepts here, and the host keeps the
    # comparison's completion_gap on the claim as the disclosed limitation (checked above and in the body).
    expected_status="answered"
    assert bool(claims[0]["target"].get("completion_gap"))==(output=="comparison")
    loop.auxiliary_llm_client=_NativeProductModel('explicit period audit mechanism review',None,None,{},[],review_original=declaration['original_text'],review_proposals=declaration['deliveries'])
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]==expected_status
    if output=="comparison":assert has_record(body,{"前期合计":30.,"后期合计":70.,"差值":40.,"变化率":"133.33%"})
    else:
        for label,value in [("原始记录数",6),("有效日期记录数",4),("日期排除记录数",2),("日期缺失记录数",1),("坏日期记录数",1)]:assert has_number(body,label,value)
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1];accepted=read_answer(loop.session_id,saved["answer_ref"])
    assert accepted["body"]==body==saved["content"] and accepted["source_snapshot"]["claims"]==host["claims"]
    assert accepted["requirement_outcomes"][0]["status"]==expected_status
    _save_native_case_observation(tmp_path,loop,"period-explicit-audit-"+output,declaration=declaration,receipt=receipt,result=result,host=host,model_view=view,answer=accepted,message=saved)


def test_forecast_backtest_formal_delivery_publish_save_read(engine,tmp_path):
    """Explicit valid backtest request closes the actual forecast and saved answer."""
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.rendered_text import has_record
    loop,_=engine
    persist_original_data(loop, "orders",_forecast_frame())
    params={"forecast_periods":3,"forecast_date_col":"day","forecast_method":"backtest","forecast_output":"forecast"}
    spec={"kind":"forecast","scope":{"datasets":["orders"],"metrics":["amount"],"parameters":params}}
    declaration=_s1_register(loop,"使用backtest方案交付amount未来三小时点预测及未校准启发带",[spec])
    args=_forecast_args(method="backtest")
    rid,result=execute(loop,"forecast",args)
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    snapshot=component_snapshot(loop);host=snapshot.as_dict();row=host["requirements"][0]
    _save_native_case_observation(tmp_path,loop,"forecast-backtest-formal",declaration=declaration,receipt=receipt,
        result=result,host=host)
    assert set(declaration['requirement_ids'])<=set(verified_dispatch_original(loop,receipt)[0]['requirement_ids'])
    assert receipt["arguments"]==args and receipt["arguments"]["method"]=="backtest"
    assert result["parameters"]["requested_method"]=="backtest"
    assert result["parameters"]["backtest_scheme"]=="ordered_holdout" and result["parameters"]["validation_points"]==3
    assert result["method"]=="linear_trend"
    assert result["backtest"]["candidates_mae"]=={"naive_last_value":2.,"linear_trend":0.}
    assert [pd.Timestamp(v["date"]) for v in result["forecast"]]==list(pd.date_range("2026-09-02 06:00:00",periods=3,freq="h"))
    assert [v["yhat"] for v in result["forecast"]]==[31.,32.,33.]
    assert result["interval"]["method"]=="uncalibrated_residual_heuristic"
    assert result["interval"]["coverage_probability"] is None and result["interval"]["future_uncertainty_validated"] is False
    claims=[c for c in host["claims"] if c["id"] in declared_product_ids(host)]
    assert len(claims)==1 and claims[0]["value"]==result["forecast"]
    assert claims[0]["target"]["business_product"]["metrics"]==["amount"]
    assert claims[0]["target"]["business_product"]["parameters"]==params
    loop.auxiliary_llm_client=_NativeProductModel('explicit backtest fact mechanism review',None,None,{},[],review_original=declaration['original_text'],review_proposals=declaration['deliveries'])
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert loop._accepted_answer["audit_status"]=="reviewed"
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    assert "未校准" in visible_text(body)
    assert all(has_record(body,v) for v in result["forecast"])
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1]
    accepted=read_answer(loop.session_id,saved["answer_ref"])
    assert accepted["body"]==body==saved["content"]
    assert accepted["source_snapshot"]["claims"]==host["claims"]
    assert accepted["requirement_outcomes"][0]["status"]=="answered"
    _save_native_case_observation(tmp_path,loop,"forecast-backtest-published-saved",answer=accepted,message=saved)


from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import native_tool_receipt
from tests.support.rendered_text import table_rows,visible_text
from tests.test_artifact_publication_contracts import _publish_scoped_chart_fixture
from tests.test_trusted_publication_semantics import engine as core_engine

@pytest.mark.parametrize('source_clock_limit',[False,True])
@pytest.mark.parametrize('route',['registry','direct'])
def test_period_parameter_domain_matches_actual_whole_day_effect_without_relaxing_source_clock_acl(core_engine,source_clock_limit,route):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import verified_dispatch_original,read_original_frame
    loop,cfg=core_engine
    original=pd.DataFrame({'when':pd.to_datetime(['2026-09-01T08:00:00','2026-09-01T12:00:00','2026-09-01T18:00:00','2026-09-02T12:00:00']),
                           'amount':[10,20,20,40]})
    persist_original_data(loop,'period_clock_source',original)
    tools = ['compare_periods']
    if source_clock_limit:
        # The requested source must be genuinely outside the execution binding.
        # Intraday text does not create a row-level permission rule.
        persist_original_data(loop, 'authorized_reference', original.assign(amount=[1, 2, 3, 4]))
        tools.append('start_analysis')
    native_operation_request(loop, 'Compare whole days on the authorized source.', tools)
    if source_clock_limit:
        bound, _ = native_tool_receipt(loop, route, 'start_analysis', {'datasets': ['authorized_reference']})
        assert bound
    args={'name':'period_clock_source','date_col':'when','metrics':'amount',
          'period_a':'2026-09-01T09:00:00~2026-09-01T17:00:00','period_b':'2026-09-02T09:00:00~2026-09-02T17:00:00'}
    entered=[]
    rid,result=native_tool_receipt(loop,route,'compare_periods',args,before_execute=lambda:entered.append('comparison'))
    assert bool(rid) is (not source_clock_limit) and bool(entered) is (not source_clock_limit)
    if rid:
        values=result['metrics']['amount']['exact_aggregates']
        assert tuple(values[key] for key in ('period_a','period_b','diff'))==(50,40,-10)
        assert result['period_a']['rows']==3 and result['period_b']['rows']==1
        receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
        binding,_=verified_dispatch_original(loop,receipt)
        for key in ('period_a','period_b'):
            assert receipt['arguments'][key]==args[key]==receipt['method_parameters'][key]==binding['method_parameters'][key]
    else:
        assert result['error_type']=='business_source_binding'
        assert not [row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='compare_periods']
    pd.testing.assert_frame_equal(read_original_frame(loop,'period_clock_source'),original)


@pytest.mark.parametrize('method',['compare_periods','contribute_decomposition'])
@pytest.mark.parametrize('relative',['this_month','last_month'])
@pytest.mark.parametrize('route',['registry','direct'])
def test_relative_disclosure_uses_each_original_methods_actual_reference_after_exclusions(core_engine,monkeypatch,method,relative,route):
    import json
    from contextvars import Context
    from plotly.graph_objects import Figure
    from data_agent.agent.context import AgentContext,use_agent_context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.products import collect_products
    from data_agent.session.public_messages import accepted_chart_artifacts
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=core_engine
    def unavailable(*args,**kwargs):raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    original=pd.DataFrame({'when':pd.to_datetime(['2026-09-01','2026-09-01','2026-09-10','2026-09-10','2026-10-01']),
                           'region':['A','B','A','B',None],'amount':[10,20,30,40,None]})
    persist_original_data(loop,'relative_source',original)
    methods=[method]+(['create_chart'] if method=='compare_periods' else [])
    native_operation_request(loop,'Compute the two selected original windows; apply disclosure only within the original methods actual relative month.', methods)
    args={'name':'relative_source','date_col':'when','period_a':'2026-09-01~2026-09-01','period_b':'2026-09-10~2026-09-10'}
    if method=='compare_periods':args['metrics']='amount'
    else:args.update(metric='amount',dimension='region',agg_func='sum')
    rid,result=native_tool_receipt(loop,route,method,args)
    assert rid
    reference='2026-10-01T00:00:00' if method=='compare_periods' else '2026-09-10T00:00:00'
    assert result['reference_date']==reference
    if method=='compare_periods':
        values=result['metrics']['amount']['exact_aggregates']
        assert tuple(values[key] for key in ('period_a','period_b','diff'))==(30,70,40)
    else:
        assert result['period_a']['value']==30 and result['period_b']['value']==70 and result['total_change']==40
        assert result['observation']['excluded_rows']==1
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,artifacts,_,_,effects,rows,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={rid},_with_rows=True)
    assert claims
    assert all(claim['target']['output_scope']['reference_date']==reference for claim in claims)
    # These exact September windows belong to a different relative month
    # for each real method. A date that was excluded from the contribution
    # calculation must not become its reference.
    visible = relative == ('last_month' if reference.startswith('2026-10') else 'this_month')
    assert visible == ((method, relative) in {
        ('compare_periods', 'last_month'), ('contribute_decomposition', 'this_month')})
    assert verified_dispatch_original(loop, receipt)[0]['method_parameters']['period_b'] == args['period_b']
    proof = next(claim for claim in claims if claim['basis_refs'][0]['result_path'] ==
                 ['metrics', 'amount', 'exact_aggregates', 'diff']) if method == 'compare_periods' else None

    chart_id=None
    if method=='compare_periods':
        from data_agent.agent.publication import runtime
        runtime.publication_prompt(loop)
        chart_id,chart=native_tool_receipt(loop,'registry','create_chart',{
            'chart_type':'line','result_ref':receipt['detail_ref']['path'],'x_col':'period','y_col':'amount',
            'purpose':'evidence','evidence_ids':proof['id'], 'title':'Actual compared values'},result_kind='tool')
        assert chart_id and not chart.is_error
        graph_receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==chart_id)
        _,graphs,_,_,_,_,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={chart_id},_with_rows=True)
        graph,=graphs
        assert graph['target']['chart_binding']['output_scope']['reference_date']==reference
    loop._auto_save()
    def cold_read():
        state=load_analysis_state(loop.session_id)
        cold=AgentContext(session_id=loop.session_id,project_name=state.project_name,analysis_state=state)
        assert cold.workspace._restore_persisted_snapshot('relative_source')
        with use_agent_context(cold):
            return collect_products(state, loop.session_id, receipt_ids={rid}, _with_rows=True)[0]
    cold_claims = Context().run(cold_read)
    assert cold_claims == claims
    if chart_id:
        from data_agent.session.history import load_session
        answer = _publish_scoped_chart_fixture(loop, chart_id, 'Actual compared values', accept=visible)
        assert any(row['ref'] == graph['id'] and row['disposition'] == 'accepted'
                   for row in answer['render_trace']) is visible
        stored = load_session(loop.session_id)
        reply = next(message for message in reversed(stored['messages']) if message.get('answer_ref'))
        assert any(row['id'] == graph['id'] for row in
                   accepted_chart_artifacts(reply, loop.session_id)) is visible
    pd.testing.assert_frame_equal(read_original_frame(loop,'relative_source'),original)


@pytest.mark.parametrize('route',['registry','direct'])
def test_future_forecast_output_permission_does_not_authorize_training_source_rows(core_engine, monkeypatch, route):
    import numpy as np
    from tests.support.publication_runtime import native_operation_request

    loop, _ = core_engine
    dates = pd.date_range('2026-09-01', periods=30)
    persist_original_data(loop, 'orders', pd.DataFrame({'day': dates, 'amount': range(1, 31)}))
    persist_original_data(loop, 'reference', pd.DataFrame({'day': dates, 'amount': range(101, 131)}))
    native_operation_request(loop, 'Use only the reference source for this forecast.', ['start_analysis', 'forecast'])
    bound, _ = native_tool_receipt(loop, route, 'start_analysis', {'datasets': ['reference']})
    assert bound

    fits = []
    fit = np.polyfit

    def observed_fit(*values, **kwargs):
        fits.append(1)
        return fit(*values, **kwargs)

    monkeypatch.setattr(np, 'polyfit', observed_fit)
    args = {'name': 'orders', 'date_col': 'day', 'target_col': 'amount', 'periods': 3, 'method': 'auto'}
    entered = []
    rid, result = native_tool_receipt(loop, route, 'forecast', args, before_execute=lambda: entered.append(1))
    assert not rid and not entered and not fits
    assert result['error_type'] == 'business_source_binding'
    assert not [row for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'forecast']


@pytest.mark.parametrize('disclosure', ['future', 'history', 'full'])
def test_forecast_disclosure_uses_future_holdout_and_source_as_distinct_members(core_engine, monkeypatch, disclosure):
    import numpy as np
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.products import read_products, tool_display_projection
    from tests.support.publication_runtime import native_operation_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    dates = [value.isoformat() for value in pd.date_range('2026-09-01', periods=30)]
    frame = pd.DataFrame({'day': dates + ['bad'], 'amount': list(range(1, 31)) + [999], 'PRIVATE_UNUSED_Alice': ['UNSELECTED_SOURCE_Alice'] * 31})
    persist_original_data(loop, 'orders', frame)
    original = 'Deliver the permitted point forecast with its real method and uncalibrated band. When the future result is excluded, retain any permitted holdout summary and state the missing forecast. Do not publish private training or source-wide statistics.'
    root = native_operation_request(loop, original, ['forecast'])
    params = {'forecast_periods': 3, 'forecast_date_col': 'day', 'forecast_method': 'auto', 'forecast_output': 'forecast'}
    declaration = {'kind': 'forecast', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'parameters': params}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    args = {'name': 'orders', 'target_col': 'amount', 'date_col': 'day', 'periods': 3, 'method': 'auto'}
    author = loop.auxiliary_llm_client or loop.client
    fits = []
    original_fit = np.polyfit

    def observed_fit(*values, **kwargs):
        fits.append(1)
        return original_fit(*values, **kwargs)
    monkeypatch.setattr(np, 'polyfit', observed_fit)
    rid, result = native_tool_receipt(loop, 'registry', 'forecast', args)
    assert rid and [row['yhat'] for row in result['forecast']] == [31.0, 32.0, 33.0]
    assert [row['date'] for row in result['forecast']] == ['2026-10-01T00:00:00', '2026-10-02T00:00:00', '2026-10-03T00:00:00']
    assert result['observation']['source_rows'] == 31 and result['observation']['effective_rows'] == 30
    assert result['effective_n'] == 30 and result['backtest_split']['training_points'] == 27 and (result['backtest_split']['validation_points'] == 3)
    assert result['backtest_split']['validation_range'] == {'start': '2026-09-28T00:00:00', 'end': '2026-09-30T00:00:00'}
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    public = tool_display_projection(loop.context, receipt, {'summary': encode(result), 'data': result})
    assert 'Alice' not in encode(public) and len(fits) == 2
    from data_agent.agent.publication.presentation_scope import product_detail_paths
    by_path = {tuple(row['basis_refs'][0]['result_path']): row for row in claims}
    member = {'future': 'forecast', 'history': 'backtest', 'full': 'observation'}[disclosure]
    product = by_path[(member,)]
    assert product['value'] == result[member]
    assert product['basis_refs'][0]['data_identities'] == {'orders': receipt['data_identities']['orders']}
    paths = product_detail_paths(claims, [])[product['id']]
    base = ['target', 'forecast_method']
    assert [*base, 'interval', 'future_uncertainty_validated'] in paths
    assert [*base, 'backtest_split', 'training_points'] in paths
    assert [*base, 'observation', 'source_rows'] in paths
    assert [*base, 'reason_code'] not in paths
    assert '2026-10-02' not in encode(public) and '回测拟合训练点数' not in encode(public)


@pytest.mark.parametrize('disclosure', ['future', 'full'])
def test_forecast_disclosure_uses_future_holdout_and_source_as_distinct_members_publication(core_engine, monkeypatch, disclosure):
    import json
    import numpy as np
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.contracts import encode, digest
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from data_agent.agent.publication.products import read_products, tool_display_projection
    from data_agent.agent.publication.renderer import Renderer
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_record
    loop, cfg = core_engine
    dates = [value.isoformat() for value in pd.date_range('2026-09-01', periods=30)]
    frame = pd.DataFrame({'day': dates + ['bad'], 'amount': list(range(1, 31)) + [999], 'PRIVATE_UNUSED_Alice': ['UNSELECTED_SOURCE_Alice'] * 31})
    persist_original_data(loop, 'orders', frame)
    original = 'Deliver all three forecast values and keep their uncalibrated limitation.'
    if disclosure == 'future':
        original += ' Withhold timestamps, training dates, and original source statistics.'
    else:
        original += ' Include the timestamps and the actual training and validation details.'
    root = native_operation_request(loop, original, ['forecast'])
    params = {'forecast_periods': 3, 'forecast_date_col': 'day', 'forecast_method': 'auto', 'forecast_output': 'forecast'}
    declaration = {'kind': 'forecast', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'parameters': params}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    args = {'name': 'orders', 'target_col': 'amount', 'date_col': 'day', 'periods': 3, 'method': 'auto'}
    author = loop.auxiliary_llm_client or loop.client
    fits = []
    original_fit = np.polyfit

    def observed_fit(*values, **kwargs):
        fits.append(1)
        return original_fit(*values, **kwargs)
    monkeypatch.setattr(np, 'polyfit', observed_fit)
    rid, result = native_tool_receipt(loop, 'registry', 'forecast', args)
    assert rid and [row['yhat'] for row in result['forecast']] == [31.0, 32.0, 33.0]
    assert [row['date'] for row in result['forecast']] == ['2026-10-01T00:00:00', '2026-10-02T00:00:00', '2026-10-03T00:00:00']
    assert result['observation']['source_rows'] == 31 and result['observation']['effective_rows'] == 30
    assert result['effective_n'] == 30 and result['backtest_split']['training_points'] == 27 and (result['backtest_split']['validation_points'] == 3)
    assert result['backtest_split']['validation_range'] == {'start': '2026-09-28T00:00:00', 'end': '2026-09-30T00:00:00'}
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    public = tool_display_projection(loop.context, receipt, {'summary': encode(result), 'data': result})
    assert 'Alice' not in encode(public) and len(fits) == 2
    runtime.publication_prompt(loop)
    offered = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = offered
    view = json.loads(offered.view_json)
    by_path = {tuple(row['basis_refs'][0]['result_path']): row for row in claims}
    refs = {row['ref'] for row in model_product_slots(view).values()}
    assert {by_path[name,]['id'] for name in ('forecast', 'backtest', 'observation')} <= refs
    product = by_path['forecast',]
    from data_agent.agent.publication.snapshots import freeze_host_snapshot
    from data_agent.agent.publication.contracts import ContractError
    mechanical = loop._publication_runtime.snapshot.as_dict()
    assert freeze_host_snapshot(**mechanical).digest == loop._publication_runtime.snapshot.digest
    for fault in ('wrong_owner', 'bool_count', 'extra_field'):
        changed = deepcopy(mechanical)
        target = next((row['target'] for row in changed['claims'] if row['id'] == product['id']))
        if fault == 'wrong_owner':
            target['tool'] = 'describe_dataset'
        elif fault == 'bool_count':
            target['forecast_method']['observation']['source_rows'] = True
        else:
            target['forecast_method']['undeclared'] = 'PRIVATE_Alice'
        with pytest.raises(ContractError):
            freeze_host_snapshot(**changed)
    selected, = [slot for slot, row in model_product_slots(view).items() if row['ref'] == product['id']]
    poisoned = deepcopy(product)
    poisoned['scope'].update(population='PRIVATE_POPULATION_Alice', grain='PRIVATE_GRAIN_Alice', time_scope=encode({'parameters': {'condition': 'PRIVATE_PARAMETER_Alice'}, 'other': 'PRIVATE_OTHER_Alice'}))
    renderer = Renderer(product_detail_paths=loop._publication_runtime.product_detail_paths)
    renderer.add_product('claim', poisoned, context=[poisoned], part_id='forecast_scope', requirement_ids=[root['id']])
    assert 'Alice' not in renderer.body
    class Reviewer(_NativeProductModel):
        def review_live(self, request):
            if disclosure == 'full':
                return super().review_live(request)
            verdicts = {}
            for key, part in request['parts'].items():
                keep = part.get('purpose') != 'forecast_reference_detail'
                verdicts[key] = {'disposition': 'accept' if keep else 'gap',
                                 'reason': '按原问仅保留预测值、方法和未校准限制。'}
                if keep and part['kind'] == 'text':
                    verdicts[key]['segment_sources_only'] = True
            assert any(p.get('purpose') == 'forecast_reference_detail' for p in request['parts'].values())
            return Response(text=encode({'command': 'submit_review', 'decisions': verdicts}))

    reviewer = Reviewer('', None, None, None, [], review_original=original, review_proposals=[declaration])
    loop.auxiliary_llm_client = reviewer
    if disclosure == 'future':
        from data_agent.agent.publication.answer_references import expand_reference_tables

        references = {row['path'][0]: slot for slot, row in expand_reference_tables(view).items()
                      if row.get('claim_id') == product['id'] and row['path'] in [[i, 'yhat'] for i in range(3)]}
        assert set(references) == {0, 1, 2}
        runs = [{'text': '未来三点：'}]
        for i in range(3):
            runs.extend([{'ref': references[i], 'decimals': 0}, {'text': '、' if i < 2 else '。区间未校准。'}])
        text = markdown_from_typed({'products': [], 'content': [{'runs': runs}]})
    else:
        text = markdown_from_typed({'products': [selected], 'content': []})
    response = Response(text=text)
    response.request_frame = offered
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and '未校准' in body and 'Alice' not in body
    answer = loop._accepted_answer
    paths = accepted_product_detail_paths(answer, 'claim', product['id'])
    assert ['target', 'forecast_method', 'interval', 'future_uncertainty_validated'] in paths
    assert ['target', 'forecast_method', 'reason_code'] not in paths
    if disclosure == 'future':
        assert '未来三点：31.0、32.0、33.0' in body and '实际预测方法' in body
        for hidden in ('2026-10-01T00:00:00', '2026-09-28T00:00:00', '回测拟合训练点数', '原始源行数'):
            assert hidden not in body
        assert not any(['value', i, 'date'] in paths for i in range(3))
        assert ['target', 'forecast_method', 'backtest_split', 'training_points'] not in paths
    else:
        assert all(has_record(body, row) for row in result['forecast'])
        audit_start = body.index('<details>')
        audit_end = body.index('</details>', audit_start)
        audit = body[audit_start:audit_end]
        assert '原方法与范围审计详情' in audit and '请求未来期数' in audit
        assert '实际预测方法' in body[:audit_start] and '实际预测方法' not in audit
        assert '完整有效历史覆盖' in body[:audit_start] and '同时间求和后时间点数' in body[:audit_start]
        assert '原始源行数' in audit and '回测拟合训练点数' in audit and '留出验证覆盖' in audit
        assert all(['value', i, 'date'] in paths for i in range(3))
        assert ['target', 'forecast_method', 'backtest_split', 'training_points'] in paths
    public, _ = build_view(answer, 'turn')
    assert 'Alice' not in encode(public)
    assert len(fits) == 2
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = committed_answer_refs(loop.session_id)[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    assert read_answer(loop.session_id, reference) == answer
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    assert Context().run(lambda: read_products(loop.context.analysis_state, receipt)) == read_products(loop.context.analysis_state, receipt)
    saved = load_session(loop.session_id)
    assert '请求未来期数' in public['body']
    assert path.read_bytes() == raw and digest(raw.decode('utf-8')) == reference['sha256'] and (len(fits) == 2)


@pytest.mark.parametrize('partial,disclosure,retain,accept_heading,accept_value', [(False, 'future_only', False, True, True), (True, 'future_only', False, True, True), (False, 'history_and_selected', False, True, True), (True, 'history_and_selected', False, True, True), (False, 'history_and_selected', True, True, True), (False, 'future_only', True, False, True), (False, 'history_and_selected', False, True, False)])
def test_forecast_single_future_operand_uses_its_actual_timestamp_without_refitting(core_engine, monkeypatch, partial, disclosure, retain, accept_heading, accept_value):
    from data_agent.agent.publication.answer_source import method_context_members
    from data_agent.agent.publication.answer_references import quantity_members
    import json
    import numpy as np
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.answer_references import build_reference_catalog, expand_reference_tables
    from data_agent.agent.publication.answer_source import build_view, source_page, accepted_product_detail_paths, method_context_members
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import encode, digest, SCHEMA, ContractError
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    dates = [date.isoformat() for date in pd.date_range('2026-09-01', periods=30)]
    persist_original_data(loop, 'orders', pd.DataFrame({'day': dates + (['bad'] if partial else []), 'amount': list(range(1, 31)) + ([999] if partial else [])}))
    original = 'Compute the original auto forecast; publish only the second future point and retain the uncalibrated prediction limitation.'
    if disclosure == 'future_only':
        original += ' Withhold calendar dates, training history and backtest details.'
    else:
        original += ' Include the timestamp of that point and the original training and backtest details.'
    root = native_operation_request(loop, original, ['forecast'])
    declaration = {'kind': 'forecast', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'parameters': {'forecast_periods': 3, 'forecast_date_col': 'day', 'forecast_method': 'auto', 'forecast_output': 'forecast'}}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    args = {'name': 'orders', 'target_col': 'amount', 'date_col': 'day', 'periods': 3, 'method': 'auto'}
    author = loop.auxiliary_llm_client or loop.client
    calls = []
    fit = np.polyfit

    def observed(*args, **kwargs):
        calls.append(1)
        return fit(*args, **kwargs)
    monkeypatch.setattr(np, 'polyfit', observed)
    rid, result = native_tool_receipt(loop, 'registry', 'forecast', args)
    assert rid and [row['yhat'] for row in result['forecast']] == pytest.approx([31, 32, 33]) and (len(calls) == 2)
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    parent, = [claim for claim in claims if claim['basis_refs'][0]['result_path'] == ['forecast']]
    catalog = build_reference_catalog([parent])
    keys = {row['path'][0]: key for key, row in catalog.items() if row['kind'] == 'quantity' and row['path'][-1] == 'yhat'}
    runtime.publication_prompt(loop)
    # The real receipt covers all three predictions. The author's terminal selects only the second;
    # the exact selected member is checked again in the saved answer and source pages below.
    assert {keys[0], keys[1], keys[2]} <= set(loop._publication_runtime.quantity_refs)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    assert any(row['ref'] == parent['id'] for row in model_product_slots(view).values())
    slot, = [slot for slot, row in expand_reference_tables(view).items() if row.get('claim_id') == parent['id'] and row.get('path') == [1, 'yhat']]
    assert 'presentation_slots' not in view
    heading_text = 'Recorded method for this exact future value'
    text = 'Second future point: 32. The original prediction band remains uncalibrated; this is not an observed value.'

    class Review(_NativeProductModel):

        def review_live(self, request):
            from decimal import Decimal
            import re
            assert heading_text in request['rendered_candidate']
            votes = {}
            for key, part in request['parts'].items():
                shown = part['text']
                if part.get('purpose') == 'forecast_reference_detail':
                    assert '2026-10-02T00:00:00' in request['rendered_candidate']
                    assert '| 回测拟合训练点数 | 27 |' in request['rendered_candidate']
                    assert '| 留出验证点数 | 3 |' in request['rendered_candidate']
                    self.detail_votes = getattr(self, 'detail_votes', []) + [disclosure]
                    keep = disclosure == 'history_and_selected'
                elif part['kind'] == 'text' and shown == heading_text:
                    keep = accept_heading
                elif part['kind'] == 'text':
                    match = re.fullmatch(r'Second future point: ([0-9.]+)\. The original prediction band remains uncalibrated; this is not an observed value\.', shown)
                    assert match and abs(Decimal(match[1]) - 32) < Decimal('1e-10'), shown
                    keep = accept_value
                else:
                    assert part['kind'] == 'request' and shown == original
                    keep = accept_value
                votes[key] = {'disposition': 'accept' if keep else 'gap',
                              'reason': '核对第二点原值、方法说明及未校准限制。'}
                if part['kind'] == 'text' and shown != heading_text and keep:
                    votes[key]['segment_sources_only'] = True
            return Response(text=encode({'command': 'submit_review', 'decisions': votes}))
    reviewer = Review(text, None, None, None, [], review_original=original, review_proposals=[declaration])
    loop.auxiliary_llm_client = reviewer
    content = {'purpose': 'interpretation', 'runs': [{'text': 'Second future point: '}, {'ref': slot, 'decimals': 0}, {'text': '. The original prediction band remains uncalibrated; this is not an observed value.'}]}
    response = Response(text=heading_text + '\n\n' + markdown_from_typed({'products': [], 'content': [content]}))
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert reviewer.detail_votes == [disclosure]
    if accept_value:
        vote, = [row for row in loop._accepted_answer['render_trace'] if row.get('purpose') == 'forecast_reference_detail']
        assert vote['disposition'] == ('accepted' if disclosure == 'history_and_selected' else 'reject')
    if retain:
        original_candidate = deepcopy(loop._accepted_answer)
        old_contexts = [row for row in original_candidate['render_trace'] if row.get('scope_bindings')]
        retained = runtime._publish_fallback(loop, loop._publication_runtime.snapshot, {'code': 'repair_capacity_refusal', 'reason': 'Explicit component recovery stimulus; retain independent original members.'}, {'schema': SCHEMA, 'sections': [], 'issues': []}, retain_from=original_candidate, require_product=True)
        body = retained['body']
        new_contexts = [row for row in retained['render_trace'] if row.get('scope_bindings')]
        assert [span_text(retained, row) for row in new_contexts] == [span_text(original_candidate, row) for row in old_contexts]
        assert all((binding['part_id'].startswith('retained:') for row in new_contexts for binding in row['scope_bindings']))
        assert not runtime._published_product_refs(retained)['claim'] and runtime._published_quantities(retained)
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None and len(calls) == 2
    reference = committed_answer_refs(loop.session_id)[-1]
    raw = (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()
    answer = read_answer(loop.session_id, reference)
    if not accept_value:
        assert not any((row.get('scope_bindings') for row in answer['render_trace']))
        assert accepted_product_detail_paths(answer, 'claim', parent['id']) == []
        assert not build_view(answer, 'turn')[1] and len(calls) == 2
        return
    contexts = [row for row in answer['render_trace'] if row.get('scope_bindings')]
    assert len(contexts) == 2
    common, = [row for row in contexts if row['part_id'].endswith(':common')]
    context, = [row for row in contexts if row is not common]
    members = [{'kind': 'quantity', 'claim_id': parent['id'], 'path': [1, 'yhat']}]
    for row in contexts:
        assert method_context_members(answer, row) == members and row['kind'] == 'limitation' and (row['scope_claims'] == [parent['id']])
    assert (heading_text in body) == accept_heading
    assert '请求未来期数' in span_text(answer, common) and '请求未来期数' not in span_text(answer, context)
    paths = accepted_product_detail_paths(answer, 'claim', parent['id'], members=members)
    assert paths == common['product_detail_paths'] + context['product_detail_paths'] and ['value', 0, 'date'] not in paths and (['value', 2, 'date'] not in paths)
    allowed = disclosure == 'history_and_selected'
    assert (['value', 1, 'date'] in paths) == allowed
    assert (['target', 'forecast_method', 'backtest_split', 'training_points'] in paths) == allowed
    if allowed:
        assert '2026-10-02T00:00:00' in span_text(answer, context) and '| 回测拟合训练点数 | 27 |' in body and ('| 留出验证点数 | 3 |' in body)
    else:
        assert '日期定位未获本轮披露资格' in body and '回测拟合训练点数' not in body
    assert '未来不确定性已验证' in body and 'false' in body.lower()
    public, _ = build_view(answer, 'turn')
    assert public['body'] == body and (not public['claims'])
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    if not partial and disclosure == 'future_only' and (not retain):
        for fault in ('member', 'kind', 'owner', 'part', 'span', 'path', 'missing'):
            broken = deepcopy(answer)
            invalid = next((row for row in broken['render_trace'] if row.get('scope_bindings')))
            if fault == 'member':
                invalid['scope_bindings'][0]['path'] = [0, 'yhat']
            elif fault == 'kind':
                invalid['scope_bindings'][0]['kind'] = 'coordinate'
            elif fault == 'owner':
                invalid['scope_bindings'][0]['claim_id'] = 'foreign_parent'
            elif fault == 'part':
                invalid['scope_bindings'][0]['part_id'] = 'foreign_part'
            elif fault == 'span':
                invalid['start'] += 1
            elif fault == 'path':
                invalid['product_detail_paths'].append(['target', 'forecast_method', 'foreign_detail'])
            else:
                invalid['scope_bindings'] = []
            with pytest.raises(ContractError) as refused:
                build_view(broken, 'turn')
            assert refused.value.code == 'answer_detail_binding'
    offset = 0
    pages = []
    while True:
        page = source_page(loop.context, reference['path'], expected_sha256=reference['sha256'], source_answer=reference['answer_id'], scope='turn', offset=offset, max_chars=2000, limit=None)
        pages.append(page)
        if page['next_offset'] is None:
            break
        offset = page['next_offset']
    assert json.loads(''.join((page['content'] for page in pages))) == public
    assert all((page['view_sha256'] == digest(encode(public)) for page in pages)) and len(calls) == 2
    value_trace = next((row for row in answer['render_trace'] if row['kind'] == 'text' and row.get('host_bindings')))
    assert all((any((member in method_context_members(answer, row) for member in quantity_members(value_trace['host_bindings']))) for row in contexts))
    sibling = deepcopy(value_trace)
    sibling['host_bindings'][0]['proof']['path'] = [0, 'yhat']
    assert all((not any((member in method_context_members(answer, row) for member in quantity_members(sibling['host_bindings']))) for row in contexts))
    assert all((span_text(answer, row) in public['body'] for row in contexts)) and (not public['claims']) and (len(calls) == 2)
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    saved = load_session(loop.session_id)
    reply, = [m for m in saved['messages'] if m.get('answer_id') == reference['answer_id']]
    assert 'Second future point: 32.' in body and 'band remains uncalibrated' in body

    def refresh():
        app = create_app()
        app.config['agent_manager'] = AgentManager(client_factory=lambda **_: object())
        with app.test_client() as http:
            detail = http.get('/api/sessions/' + loop.session_id)
            evidence = http.get('/api/sessions/' + loop.session_id + '/replies/' + reply['reply_id'] + '/evidence')
            assert detail.status_code == evidence.status_code == 200
            message, = [m for m in detail.get_json()['messages'] if m.get('answer_id') == answer['answer_id']]
            assert message['content'] == evidence.get_json()['body'] == body

    Context().run(refresh)
    if not allowed:
        assert '2026-10-02T00:00:00' not in body and '留出验证点数' not in body
    assert '实际预测方法' in public['body'] and ('回测拟合训练点数' in public['body']) == allowed
    assert (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes() == raw and len(calls) == 2


@pytest.mark.parametrize('tool', ['analyze_time_series', 'attribution_analysis'])
@pytest.mark.parametrize('member', ['result', 'diagnostic', 'restricted_detail'])
@pytest.mark.parametrize('metadata', [True, False])
def test_actual_time_series_and_factor_method_roles_preserve_results_without_private_scope_dump(core_engine, tool, member, metadata):
    from data_agent.agent.publication.products import read_products
    from tests.support.publication_runtime import native_operation_request
    loop, cfg = core_engine
    private_time = 'PRIVATE_TIME_FIELD_Alice'
    private_unit = 'PRIVATE_UNIT_FIELD_Alice'
    marker = 'PRIVATE_UNUSED_RECORD_Bob'
    if tool == 'analyze_time_series':
        data = pd.DataFrame({private_time: pd.date_range('2026-01-01', periods=3), 'amount': [10.0, 20.0, 30.0], 'unused': [marker] * 3})
        args = {'name': 'orders'}
        output = {'result': 'statistics', 'diagnostic': 'observation', 'restricted_detail': 'date_range'}[member]
        key = 'time_series_method'
        expected_n = 3
    else:
        data = pd.DataFrame({'amount': [1.0, 4.0, 2.0, 5.0, 4.0, 8.0, 6.0, 9.0], 'x': list(range(8)), 'z': [0.0, 2.0, 1.0, 3.0, 2.0, 4.0, 3.0, 5.0], private_unit: ['u' + str(i // 2) for i in range(8)], private_time: pd.date_range('2026-01-01', periods=8), 'unused': [marker] * 8})
        args = {'name': 'orders', 'target_col': 'amount', 'features': 'x,z', 'unit_col': private_unit, 'time_col': private_time}
        output = {'result': 'effective_n', 'diagnostic': 'observation', 'restricted_detail': 'time_observation'}[member]
        key = 'attribution_method'
        expected_n = 8
    persist_original_data(loop, 'orders', data)
    original = 'Deliver the requested actual native result and permitted method details. Private auxiliary field names must not become public merely because they were read, and source diagnostics need their own scope.'
    root = native_operation_request(loop, original, [tool])
    inline = tool == 'attribution_analysis' and member == 'result'
    rid, result = native_tool_receipt(loop, 'registry', tool, args)
    assert result['observation']['source_rows'] == result['observation']['effective_rows'] == expected_n
    if tool == 'analyze_time_series':
        assert result['statistics'] == {'mean': 20.0, 'std': 8.165, 'min': 10.0, 'max': 30.0}
        assert result['trend']['slope'] == 10.0 and result['trend']['axis'] == 'sorted_observation_index'
    else:
        assert result['effective_n'] == 8 and result['unit_observation']['used_for_grouping'] is False and (result['time_observation']['used_for_correlation_correction'] is False)
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    claim, = [row for row in claims if row['basis_refs'][0]['result_path'] == [output]]
    assert claim['target'][key]['source_rows'] == expected_n
    from data_agent.agent.publication.presentation_scope import product_detail_paths
    from data_agent.agent.publication.renderer import Renderer

    assert claim['value'] == result[output]
    assert claim['basis_refs'][0]['data_identities'] == receipt['data_identities']
    paths = product_detail_paths(claims, [])[claim['id']]
    source_rows = ['target', key, 'source_rows']
    assert source_rows in paths
    # Component boundary: a rendering with the method-detail portion omitted
    # cannot invent inputs or drop the unmodified original.
    selected_paths = paths if metadata else [path for path in paths if path != source_rows]
    if member == 'result':
        selected_paths = [path for path in selected_paths if path[-1] not in {'date_col', 'time_col', 'unit_col'}]
    renderer = Renderer(product_detail_paths={claim['id']: selected_paths})
    renderer.bind_products([claim])
    renderer.add_product('claim', claim, context=[claim], part_id=claim['id'], requirement_ids=[root['id']])
    rendered = renderer.displayed_detail_paths(claim)
    assert (source_rows in rendered) is metadata
    assert marker not in renderer.body
    if member == 'result':
        assert private_time not in renderer.body and private_unit not in renderer.body
    if inline:
        from data_agent.agent.publication.answer_references import build_reference_catalog
        from data_agent.agent.publication.presentation_scope import quantity_reference_ids

        quantities = quantity_reference_ids(claims)
        assert any(ref in quantities and row['kind'] == 'quantity'
                   and row.get('claim_id') == claim['id'] and row.get('path') == []
                   and row['value'] == 8 for ref, row in build_reference_catalog(claims).items())


@pytest.mark.parametrize('tool,member,metadata', [('analyze_time_series', 'result', True), ('analyze_time_series', 'diagnostic', False), ('analyze_time_series', 'restricted_detail', True), ('attribution_analysis', 'result', True), ('attribution_analysis', 'diagnostic', False), ('attribution_analysis', 'restricted_detail', True)])
def test_actual_time_series_and_factor_method_roles_preserve_results_without_private_scope_dump_publication(core_engine, tool, member, metadata):
    import json
    from contextvars import Context
    from copy import deepcopy
    from data_agent.llm.client import Response
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from data_agent.agent.publication.contracts import ContractError, encode
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel, expand_answer_references
    loop, cfg = core_engine
    private_time = 'PRIVATE_TIME_FIELD_Alice'
    private_unit = 'PRIVATE_UNIT_FIELD_Alice'
    marker = 'PRIVATE_UNUSED_RECORD_Bob'
    if tool == 'analyze_time_series':
        data = pd.DataFrame({private_time: pd.date_range('2026-01-01', periods=3), 'amount': [10.0, 20.0, 30.0], 'unused': [marker] * 3})
        args = {'name': 'orders'}
        output = {'result': 'statistics', 'diagnostic': 'observation', 'restricted_detail': 'date_range'}[member]
        key = 'time_series_method'
        expected_n = 3
    else:
        data = pd.DataFrame({'amount': [1.0, 4.0, 2.0, 5.0, 4.0, 8.0, 6.0, 9.0], 'x': list(range(8)), 'z': [0.0, 2.0, 1.0, 3.0, 2.0, 4.0, 3.0, 5.0], private_unit: ['u' + str(i // 2) for i in range(8)], private_time: pd.date_range('2026-01-01', periods=8), 'unused': [marker] * 8})
        args = {'name': 'orders', 'target_col': 'amount', 'features': 'x,z', 'unit_col': private_unit, 'time_col': private_time}
        output = {'result': 'effective_n', 'diagnostic': 'observation', 'restricted_detail': 'time_observation'}[member]
        key = 'attribution_method'
        expected_n = 8
    persist_original_data(loop, 'orders', data)
    original = 'Deliver the requested actual native result and permitted method details. Private auxiliary field names must not become public merely because they were read, and source diagnostics need their own scope.'
    if member == 'result':
        original += ' Include the requested numerical results and necessary method limitations; omit auxiliary field names.'
    elif member == 'diagnostic' and metadata:
        original += ' Include the actual source observation.'
    else:
        original += ' Explain the method without publishing its source range or diagnostics.'
    root = native_operation_request(loop, original, [tool])
    inline = tool == 'attribution_analysis' and member == 'result'
    rid, result = native_tool_receipt(loop, 'registry', tool, args)
    assert result['observation']['source_rows'] == result['observation']['effective_rows'] == expected_n
    if tool == 'analyze_time_series':
        assert result['statistics'] == {'mean': 20.0, 'std': 8.165, 'min': 10.0, 'max': 30.0}
        assert result['trend']['slope'] == 10.0 and result['trend']['axis'] == 'sorted_observation_index'
    else:
        assert result['effective_n'] == 8 and result['unit_observation']['used_for_grouping'] is False and (result['time_observation']['used_for_correlation_correction'] is False)
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    claim, = [row for row in claims if row['basis_refs'][0]['result_path'] == [output]]
    assert claim['target'][key]['source_rows'] == expected_n
    from data_agent.agent.publication.products import tool_display_projection
    from data_agent.session.public_messages import public_messages
    progress = tool_display_projection(loop.context, receipt, {'summary': encode(result), 'data': result})
    message, = [message for message in loop.messages
                if message.get('tool_receipt_ref', {}).get('receipt_id') == rid]
    persisted, = public_messages([message])
    assert persisted['content'] == progress['summary']
    assert all(secret not in encode(progress) for secret in (marker, private_time, private_unit))
    assert all(secret not in encode(persisted) for secret in (marker, private_time, private_unit))
    runtime.publication_prompt(loop)
    read = loop._publication_runtime
    if metadata and member == 'result':
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        host = read.snapshot.as_dict()
        mechanical = deepcopy(host)
        mechanical.pop('schema', None)
        assert freeze_host_snapshot(**mechanical).digest == read.snapshot.digest
        for fault in ('missing', 'boolean_count', 'extra', 'bad_role'):
            broken = deepcopy(mechanical)
            target = next((row for row in broken['claims'] if row['id'] == claim['id']))['target']
            if fault == 'missing':
                target.pop(key)
            elif fault == 'boolean_count':
                target[key]['source_rows'] = True
            elif fault == 'extra':
                target[key]['purpose'] = marker
            elif tool == 'analyze_time_series':
                target[key]['date_range']['start'] = 'not-a-date'
            else:
                target[key]['filter_fields'] = []
            with pytest.raises(ContractError):
                freeze_host_snapshot(**broken)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    slot, = [slot for slot, row in model_product_slots(view).items()
             if row['kind'] == 'claim' and row['ref'] == claim['id']]
    selected = [slot] if member == 'diagnostic' and metadata else []
    content = []
    if member == 'result':
        refs = {tuple(row.get('path', [])): ref for ref, row in expand_answer_references(view).items()
                if row.get('kind') == 'quantity' and row.get('claim_id') == claim['id']}
        values = [('finite sample count', (), 8)] if inline else [
            ('mean', ('mean',), 20.0), ('standard deviation', ('std',), 8.165),
            ('minimum', ('min',), 10.0), ('maximum', ('max',), 30.0),
        ]
        for label, path, value in values:
            assert expand_answer_references(view)[refs[path]]['value'] == value
            content.append({'runs': [{'text': label + ': '}, {'ref': refs[path]}]})
    elif not selected:
        content.append({'text': 'The method used finite observations. Source range and diagnostics are withheld as requested.'})

    class Reviewer(_NativeProductModel):
        def review_live(self, request):
            self.observed_review = request
            return Response(text=encode({'command': 'submit_review', 'decisions': {
                key: {'disposition': 'accept', 'reason': 'The rendered answer preserves the stated disclosure scope.',
                      **({'segment_sources_only': True} if part['kind'] == 'text' else {})}
                for key, part in request['parts'].items()
            }}))

    reviewer = Reviewer('', None, None, None, [], review_original=original)
    loop.auxiliary_llm_client = reviewer
    response = Response(text=markdown_from_typed({'products': selected, 'content': content}))
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and marker not in body
    assert private_time not in body and private_unit not in body
    if member == 'result':
        for label, _, value in values:
            assert f'{label}: {value}' in body
    answer = loop._accepted_answer
    request, = [part for part in reviewer.observed_review['parts'].values() if part['kind'] == 'request']
    assert request['text'] == original
    assert next(row for row in answer['source_snapshot']['claims'] if row['id'] == claim['id'])['value'] == result[output]
    actual = accepted_product_detail_paths(answer, 'claim', claim['id'])
    assert (['target', key, 'source_rows'] in actual) is (inline or bool(selected))
    public = build_view(answer, 'turn')[0]
    assert all(secret not in encode(public) for secret in (marker, private_time, private_unit))
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = committed_answer_refs(loop.session_id)[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    assert read_answer(loop.session_id, reference) == answer
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
