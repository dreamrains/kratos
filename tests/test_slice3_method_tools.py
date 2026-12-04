"""Real-data tool oracles and F2 curve, sensitivity, and forecast contracts."""

from __future__ import annotations
from tests.support.rendered_text import span_text
from data_agent.tools.registry import registry

from tests.support.publication_inputs import observed_dispatch_original,verified_dispatch_original,persist_original_data,load_original_input,read_original_frame
from tests.support.source_units import unit_request as request,external_source_write
from tests.support.publication_runtime import native_tool_receipt,native_method_call,native_method_result,native_operation_request

from data_agent.agent import operation_effects
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import data_agent.tools.simulation  # register existing advanced capability
import data_agent.tools.statistics  # register existing advanced capability

from tests.support.publication_runtime import _NativeProductModel as _NativeOriginalModel
from tests.support.rendered_text import has_numeric_literal
from tests.support.rendered_text import visible_text, has_number, has_record
from tests.support.review_observation import observe_review
from tests.support.slice3_publication import _joint_http_answer, _joint_trust_original
from tests.test_trusted_publication_semantics import engine, execute
from tests.test_shared_contract_normal_chains import engine as http_engine


class _OriginalCurveCoverageModel(_NativeOriginalModel):
    # Fixed coverage only; each original numerical/source oracle stays independent.
    def __init__(self,*args,unknown_span=None,**kwargs):
        super().__init__(*args, **kwargs)
        self.unknown_span=unknown_span
    @property
    def audit_calls(self):return len(self.audit_requests)
    def observe_host_review(self,request):
        super().observe_host_review(request)
        originals=[p for p in request['parts'] if p['kind']=='request']
        assert originals
        if self.unknown_span:
            original,=[p for p in originals if self.unknown_span in p['text']]
            boundary=original['text'].index(self.unknown_span)
            assert original['text'][boundary:]==self.unknown_span and boundary>0
            assert any(p['kind']=='text' and p['purpose']=='limitation' for p in request['parts'])
        self.original_oracles=getattr(self,'original_oracles',[])+[dict(
            original_requests=[p['text'] for p in originals],unknown_span=self.unknown_span,
            claim_ids=[c['id'] for c in request['claims']])]


def _retention_source():
    from tests.support.real_data_manifest import reference_data_path
    source=reference_data_path('game_b_retention')
    if not source.is_file():pytest.skip('缺必要原件：'+source.name+'；不计通过')
    return source


def test_d09_curve_oracle_is_source_bound_and_discloses_truncation(engine):
    loop,_=engine
    receipt,loaded=load_original_input(loop,_retention_source(),'slice3_d09')
    assert receipt and loaded['status']=='loaded'
    frame=read_original_frame(loop,'slice3_d09')
    columns = ",".join(column for column in frame.columns if column.endswith("天后"))
    native_operation_request(loop,'拟合slice3_d09全部原留存列，保原零值排除、三族拟合和真实范围；不据拟合外推实际未来。',['curve_fitting'])
    result = native_method_call(loop,'curve_fitting',"slice3_d09", series_columns=columns)
    assert result.data["method_contract"] == "analysis_method_result.v1"
    assert result.data["data_identity"]["fingerprint"].startswith("sha256:")
    assert result.data["best_family"] == "power"
    assert result.data["fits"][0]["parameters"]["a"] == pytest_approx(0.1880, 0.002)
    assert result.data["fits"][0]["parameters"]["b"] == pytest_approx(-0.7167, 0.003)
    assert result.data["fits"][0]["r_squared"] == pytest_approx(0.9824, 0.002)
    assert result.data["points"][-1]["n_excluded_zeros"] == 6


def pytest_approx(value: float, tolerance: float):
    # Avoid a module-level pytest dependency in direct tool smoke runners.
    class Approx:
        def __eq__(self, actual):
            return abs(actual - value) <= tolerance
    return Approx()


def test_curve_fitting_is_limited_for_too_few_points(engine):
    loop,_=engine
    persist_original_data(loop,"curve_short", pd.DataFrame({"1天后": [0.2], "2天后": [0.1], "3天后": [0.05]}))
    native_operation_request(loop,'拟合curve_short原三个留存点；点不足时保原值与准确限制。',['curve_fitting'])
    result = native_method_call(loop,'curve_fitting',"curve_short", series_columns="1天后,2天后,3天后")
    assert result.data["status"] == "limited"
    assert result.data["reason_code"] == "insufficient_points"


def test_forecast_uses_ordered_holdout_and_rejects_missing_intervals(engine):
    loop,_=engine
    dates = pd.date_range("2026-01-01", periods=30, freq="D")
    persist_original_data(loop,"forecast_ok", pd.DataFrame({"date": dates, "sales": 100 + np.arange(30)}))
    native_operation_request(loop,'对forecast_ok按原有序留出预测sales后5天，保原区间与未验证未来不确定性。',['forecast'])
    result = json.loads(native_method_call(loop,'forecast',"forecast_ok", "sales", "date", 5))
    assert result["parameters"]["backtest_scheme"] == "ordered_holdout"
    assert len(result["forecast"]) == 5
    assert all(item["yhat_lower"] <= item["yhat"] <= item["yhat_upper"] for item in result["forecast"])
    persist_original_data(loop,"forecast_gap", pd.DataFrame({"date": dates.delete(5), "sales": np.arange(29)}))
    native_operation_request(loop,'对forecast_gap预测sales后5天，时间间隔缺失时不得制造预测。',['forecast'])
    gap = json.loads(native_method_call(loop,'forecast',"forecast_gap", "sales", "date", 5))
    assert gap["reason_code"] == "missing_time_intervals"
    assert "forecast" not in gap


def test_factor_identity_and_collinearity_degrade_without_claim(engine):
    loop,_=engine
    x = np.arange(1, 33, dtype=float)
    persist_original_data(loop,"factor_collinear", pd.DataFrame({"target": x + np.sin(x), "x1": x, "x2": x * 2}))
    native_operation_request(loop,'按原OLS、HC3、Holm与VIF分析factor_collinear的target和x1,x2调整关联，不宣称因果归因。',['attribution_analysis'])
    result=native_method_result(loop,'attribution_analysis',{'name':'factor_collinear','target_col':'target','features':'x1,x2'})
    assert result.data["status"] == "limited"
    assert result.data["reason_code"] == "multicollinearity_prevents_attribution"
    assert result.data["claim_ceiling"] == "associational"


def test_advanced_tools_remain_registered_and_curve_is_provider_neutral_reachable():
    for name in ("forecast", "classification", "regression_analysis", "attribution_analysis", "shap_analysis", "what_if_simulation", "curve_fitting"):
        assert registry.get(name) is not None


@pytest.mark.parametrize("route", ["direct", "registry", "automatic"])
@pytest.mark.parametrize("layout", ["long", "wide"])
@pytest.mark.parametrize("weighted,maturity,policy", [(w,m,z) for w in [False,True] for m in [False,True] for z in ["exclude","keep"]])
def test_f2_explicit_population_and_maturity_columns_reach_same_original_curve(engine, tmp_path, route, layout, weighted, maturity, policy):
    """F2: a mature observed zero differs from an immature encoded zero."""
    loop, _ = engine
    observed = [.7, .5, .35, .25, .18, .12, .08]
    if layout == "wide":
        frame = pd.DataFrame({"population": [100, 300], "observed_through": [7, 3],
                              **{"D"+str(i): [v, 0. if i > 3 or i == 2 else v/2]
                                 for i, v in enumerate(observed, 1)}})
        columns = {"series_columns": ",".join("D"+str(i) for i in range(1, 8))}
    else:
        frame = pd.DataFrame([{"day": i, "retention": v if cohort == 0 else
                              (0. if i > 3 or i == 2 else v/2),
                              "population": 100 if cohort == 0 else 300,
                              "observed_through": 7 if cohort == 0 else 3}
                             for i, v in enumerate(observed, 1) for cohort in [0, 1]])
        columns = {"x_col": "day", "y_col": "retention"}
    persist_original_data(loop,"f2", frame)
    args = {"name": "f2", "zero_values": policy, **columns}
    if weighted: args["weight_col"]="population"
    if maturity: args["mature_through_col"]="observed_through"
    native_operation_request(loop,'按给定的'+layout+'实际布局拟合f2，保population人数、observed_through成熟范围与'+policy+'零值政策；未知零值含义不冒充已确认。',['curve_fitting'])
    result, error = None, None
    try:
        receipt,result=native_tool_receipt(loop,route,'curve_fitting',args)
        assert receipt,result
    except Exception as exc:
        error = {"type": type(exc).__name__, "message": str(exc)}
    (tmp_path / "f2-original-producer.json").write_text(json.dumps(
        {"route": route, "layout": layout, "arguments": args,
         "input": frame.to_dict(orient="records"), "result": result, "error": error,
         "Provider": 0, "remote_MCP": 0}, ensure_ascii=False, indent=2), encoding="utf-8")
    assert error is None and result and result.get("points"), (error, result)
    # Independent arithmetic: mature B's observed D2 zero stays in the denominator;
    # B's immature D4-D7 encoded zeros are outside the observed population.
    expected, counts, populations, zeros, immature = [], [], [], [], []
    for i,v in enumerate(observed,1):
        rows=[(v,100)] + ([] if maturity and i>3 else [(0. if i>3 or i==2 else v/2,300)])
        zero_count=sum(y==0 for y,w in rows) if policy=="exclude" else 0
        if policy=="exclude": rows=[(y,w) for y,w in rows if y!=0]
        expected.append(sum(y*w for y,w in rows)/sum(w for y,w in rows) if weighted else sum(y for y,w in rows)/len(rows))
        counts.append(len(rows));populations.append(sum(w for y,w in rows) if weighted else None)
        zeros.append(zero_count);immature.append(int(maturity and i>3))
    assert [p["y"] for p in result["points"]] == pytest.approx(expected)
    assert [p["n_observed"] for p in result["points"]] == counts
    assert [p["n_excluded_immature"] for p in result["points"]] == immature
    assert [p["n_excluded_zeros"] for p in result["points"]] == zeros
    assert [p["weight_sum"] for p in result["points"]] == populations
    if not weighted: assert any("不能解释为总体人数加权留存" in x for x in result["limitations"])
    if not maturity: assert any("成熟度未知" in x for x in result["limitations"])
    assert result["zero_value_semantics"] == "unknown"
    assert "scenarios" not in result and result["claim_ceiling"] == "descriptive"
    assert result["observed_x_range"]==[1.,7.]
    # Formal leaves and whole series carry the same actual method context.
    # Neither an accompanying audit product nor a free scope string owns it.
    from copy import deepcopy
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.renderer import Renderer,presentation_slots
    from tests.support.rendered_text import has_number
    claims,_=resolve_native_products(session_id=loop.session_id,receipt_id=receipt)
    whole=next(row for row in claims if row['basis_refs'][0]['result_path']==['points'])
    leaf=next(row for row in claims if row['basis_refs'][0]['result_path']==['points',6,'y'])
    expected_fields=set('D'+str(i) for i in range(1,8)) if layout=='wide' else {'day','retention'}
    if weighted:expected_fields.add('population')
    if maturity:expected_fields.add('observed_through')
    from data_agent.agent.publication.answer_references import build_reference_catalog,compile_runs
    operands=build_reference_catalog([whole,leaf])
    first=next(key for key,row in operands.items() if row['kind']=='quantity' and row['claim_id']==whole['id'] and row['path']==[0,'y'])
    last=next(key for key,row in operands.items() if row['kind']=='quantity' and row['claim_id']==leaf['id'] and row['path']==[])
    ratio=compile_runs([{'expression':{'op':'ratio','inputs':[{'ref':last},{'ref':first}]},
        'display':{'style':'percent','decimals':6}}],operands)
    assert float(ratio['text'].removesuffix('%'))==pytest.approx(100*expected[-1]/expected[0],abs=1e-6)
    for selected in (whole,leaf):
        method=selected['target']['curve_observation']
        assert method['effective_n']==7 and method['observed_x_range']==[1.,7.]
        assert set(method['value_fields'])==(set('D'+str(i) for i in range(1,8)) if layout=='wide' else {'retention'})
        assert set(method['coordinate_fields'])==(set('D'+str(i) for i in range(1,8)) if layout=='wide' else {'day'})
        assert set(selected['target']['output_scope']['fields'])==(expected_fields if selected is whole else {'D7'} if layout=='wide' else {'retention'})
        assert method['configuration']['zero_values']==policy
        assert method['configuration']['weight_col']==('population' if weighted else '')
        assert method['configuration']['mature_through_col']==('observed_through' if maturity else '')
        poisoned=deepcopy(selected)
        poisoned['scope'].update(population='PRIVATE_POPULATION_Alice',grain='PRIVATE_GRAIN_Alice',
            time_scope=json.dumps({'parameters':{'purpose':'PRIVATE_PARAMETER_Alice'},'other':'PRIVATE_OTHER_Alice'}))
        method_path=['target','curve_observation']
        for permitted in (True,False):
            all_paths=[[*method_path,key] for key in ('method','status','effective_n','observed_x_range')]+[['label']]
            all_paths += [[*method_path,'configuration',key] for key in method['configuration']]
            if selected is leaf:
                all_paths.append(['target','curve_point','n_observed'])
            paths={selected['id']:all_paths if permitted else []}
            renderer=Renderer(product_detail_paths=paths)
            renderer.bind_products([poisoned])
            renderer.add_product('claim',poisoned,context=[poisoned],part_id='selected',requirement_ids=[])
            shown=renderer.body
            assert all(marker not in shown for marker in ('PRIVATE_POPULATION_Alice','PRIVATE_GRAIN_Alice','PRIVATE_PARAMETER_Alice','PRIVATE_OTHER_Alice'))
            assert ('实际观测 x 范围：1 至 7' in shown)==permitted
            if selected is whole:
                assert ('原完整方法依据保留' in shown)==(not permitted)
            elif not permitted:
                assert '必要详情尚未完整交付' in shown
            if permitted and selected is whole:
                assert has_number(shown,'纳入坐标点数',7) and '日历日期或采集截止' in shown
            if selected is leaf:
                assert '| 纳入坐标点数 |' not in shown
                assert (f'| 该点实际纳入观测数 | {counts[-1]} |' in shown) == permitted
            slots=presentation_slots({'claims':[poisoned],'artifacts':[],'effects':[]},
                {'p':{'kind':'claim','ref':selected['id']}},identity='isolated_curve',product_detail_paths=paths)
            assert any(row['path']==['limitations',2] for row in slots)==permitted


@pytest.mark.parametrize("route", ["direct", "registry", "automatic"])
@pytest.mark.parametrize("fault", ["missing_weight", "negative_weight", "infinite_weight", "missing_maturity", "unknown_maturity", "negative_maturity", "nullable_maturity", "nullable_weight"])
def test_f2_unknown_population_or_maturity_never_grants_weighted_observation(engine, tmp_path, route, fault):
    loop, _ = engine
    frame = pd.DataFrame({"day": range(1, 8), "retention": [.7,.5,.35,.25,.18,.12,.08],
                          "population": [100.]*7, "observed_through": [7.]*7})
    if fault == "missing_weight": frame = frame.drop(columns="population")
    if fault == "negative_weight": frame.loc[0,"population"] = -1
    if fault == "infinite_weight": frame.loc[0,"population"] = float("inf")
    if fault == "missing_maturity": frame = frame.drop(columns="observed_through")
    if fault == "unknown_maturity": frame.loc[0,"observed_through"] = float("nan")
    if fault == "negative_maturity": frame.loc[0,"observed_through"] = -1
    if fault == "nullable_maturity": frame["observed_through"]=pd.Series([pd.NA]+[7.]*6,dtype="Float64")
    if fault == "nullable_weight": frame["population"]=pd.Series([pd.NA]+[100.]*6,dtype="Float64")
    persist_original_data(loop,"f2",frame)
    args = {"name":"f2","x_col":"day","y_col":"retention","zero_values":"keep",
            "weight_col":"population","mature_through_col":"observed_through"}
    native_operation_request(loop,'按f2真实population及observed_through拟合；字段缺失、坏值或成熟范围未知时不制造观测。',['curve_fitting'])
    result=native_method_result(loop,'curve_fitting',args,route=route)
    assert not loop.context.analysis_state.tool_receipts
    (tmp_path/"f2-rejected-input.json").write_text(json.dumps({"fault":fault,"route":route,
        "summary":result.summary,"data":result.data,"Provider":0},ensure_ascii=False),encoding="utf-8")
    assert result.is_error and not result.data.get("points") and any(x in result.summary for x in ["列不存在","无法"])


@pytest.mark.parametrize("fault", ["weight", "maturity", "receipt_weight", "receipt_maturity"])
def test_f2_weight_and_maturity_scope_cannot_borrow_another_original_calculation(engine, fault, tmp_path, monkeypatch):
    from tests.test_r3_comparison_host_claims import _tamper
    import hashlib
    from copy import deepcopy
    import data_agent.agent.publication.native as native
    from data_agent.agent.publication.facts import load_receipt_result
    hits=[];original_reader=native.load_receipt_result
    def observed_reader(**kwargs):
        loaded=original_reader(**kwargs)
        if kwargs.get('receipt_id')==rid:
            hits.append(dict(receipt=deepcopy(loaded[1]),result=deepcopy(loaded[2]),binding=deepcopy(loaded[3])))
            (tmp_path/'curve-fault-load-hits.json').write_text(json.dumps(hits,ensure_ascii=False,indent=2),encoding='utf-8')
        return loaded
    loop,cfg=engine
    persist_original_data(loop,"f2",pd.DataFrame({"day":range(1,8),"retention":[.7,.5,.35,.25,.18,.12,.08],
                                               "population":[100]*7,"other_population":[300]*7,
                                               "observed_through":[7]*7,"other_through":[8]*7}))
    params={"zero_values":"keep","curve_weight_col":"population","curve_mature_through_col":"observed_through"}
    request(loop,"按population人数与observed_through成熟范围交付留存曲线",{"kind":"series","scope":{"datasets":["f2"],"metrics":["retention"],"parameters":params}})
    args={"name":"f2","x_col":"day","y_col":"retention","zero_values":"keep","weight_col":"population","mature_through_col":"observed_through"}
    if fault=="weight":args["weight_col"]="other_population"
    if fault=="maturity":args["mature_through_col"]="other_through"
    rid,result=execute(loop,"curve_fitting",args)
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    detail=cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path'];before_bytes=detail.read_bytes();before_receipt=deepcopy(receipt)
    _,original_receipt,original_result,original_binding=load_receipt_result(session_id=loop.session_id,receipt_id=rid)
    assert original_receipt==receipt and original_result==result and 'sha256:'+hashlib.sha256(before_bytes).hexdigest()==receipt['detail_ref']['sha256']
    original_result=deepcopy(original_result)
    (tmp_path/'curve-fault-before-mutation.json').write_text(json.dumps(dict(fault=fault,receipt=before_receipt,result=original_result,bytes_hex=before_bytes.hex(),binding=original_binding),ensure_ascii=False,indent=2),encoding='utf-8')
    if fault.startswith("receipt_"):
        result["parameters"]["weight_col" if fault=="receipt_weight" else "mature_through_col"]="forged"
        _tamper(loop,cfg,rid,result)
    monkeypatch.setattr(native,'load_receipt_result',observed_reader)
    row=component_snapshot(loop).as_dict()["requirements"][0]
    assert not row["claim_ids"] and row["gap"]["status"]=="evidence_insufficient"
    product_gaps=loop._publication_runtime.gaps
    assert any(("result_contract_mismatch" if fault.startswith("receipt_") else "product_scope_mismatch") in gap["reason"] for gap in product_gaps)

    after_bytes=detail.read_bytes()
    assert hits and all(hit['result']==json.loads(after_bytes) for hit in hits)
    assert 'sha256:'+hashlib.sha256(after_bytes).hexdigest()==receipt['detail_ref']['sha256']
    if fault in {'weight','maturity'}:assert after_bytes==before_bytes and receipt==before_receipt
    else:assert after_bytes!=before_bytes and json.loads(after_bytes)==result and original_result!=result
    (tmp_path/'curve-fault-complete.json').write_text(json.dumps(dict(fault=fault,before_receipt=before_receipt,before_result=original_result,before_hex=before_bytes.hex(),before_sha256=hashlib.sha256(before_bytes).hexdigest(),after_receipt=receipt,after_result=json.loads(after_bytes),after_hex=after_bytes.hex(),after_sha256=hashlib.sha256(after_bytes).hexdigest(),actual_load_hits=hits,requirement=row,Provider=0,remote_MCP=0),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('layout,question', [('long', 'formula'), ('wide', 'formula'), ('long', 'd7_d30')])
def test_f2_normal_agent_loop_explicit_cohorts_formula_and_no_extrapolation(http_engine, tmp_path, layout, question, monkeypatch):
    import io, hashlib, math
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import encode
    from tests.test_trusted_publication_runtime import _NativeProductModel
    _, cfg = http_engine
    from copy import deepcopy
    from decimal import Decimal
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.tool_execution import load_execution_binding
    from data_agent.agent.publication.products import read_products
    from data_agent.session.history import list_artifacts
    from tests.support.publication_runtime import published_refs
    precalls = []
    original_execute = registry.execute

    def observe_execute(name, params):
        if name == 'curve_fitting':
            context = get_current_context()
            dispatch = observed_dispatch_original(context, name, params)
            precalls.append(dict(arguments=deepcopy(params), dispatch=dispatch))
            (tmp_path / 'curve-before-producer.json').write_text(json.dumps(precalls, ensure_ascii=False, indent=2), encoding='utf-8')
        return original_execute(name, params)
    monkeypatch.setattr(registry, 'execute', observe_execute)
    values = [0.7, 0.5, 0.35, 0.25, 0.18, 0.12, 0.08]
    if layout == 'wide':
        frame = pd.DataFrame({'population': [100, 300], 'observed_through': [7, 3], **{'D' + str(i): [v, 0.0 if i > 3 or i == 2 else v / 2] for i, v in enumerate(values, 1)}})
        args = {'series_columns': ','.join(('D' + str(i) for i in range(1, 8)))}
        metrics = list(('D' + str(i) for i in range(1, 8)))
    else:
        frame = pd.DataFrame([{'day': i, 'retention': v if c == 0 else 0.0 if i > 3 or i == 2 else v / 2, 'population': 100 if c == 0 else 300, 'observed_through': 7 if c == 0 else 3} for i, v in enumerate(values, 1) for c in [0, 1]])
        args = {'x_col': 'day', 'y_col': 'retention'}
        metrics = ['retention']
    tail = '仅拟合观测内公式并比较全部拟合族，报告参数、误差和D1至D7范围；不预测D30。' if question == 'formula' else '解释D7，并判断能否预测D30；若不能，说明缺失证据，不输出D30预测数值。'
    content = '分析上传聚合留存表，将其命名为f2；留存单位为比例，按population人数加权，observed_through是每条cohort最大已观测日龄，成熟记录的零是真实值须保留。' + tail
    params = {'zero_values': 'keep', 'curve_weight_col': 'population', 'curve_mature_through_col': 'observed_through'}
    specs = [{'kind': kind, 'scope': {'datasets': ['f2'], 'metrics': metrics, 'parameters': params}} for kind in (['series', 'fit'] if question == 'formula' else ['series'])]
    limitation = '当前只观测D1至D7；D30缺少观测及留出或外部验证，不能提供D30预测数值。'
    unknown = '并判断能否预测D30；若不能，说明缺失证据，不输出D30预测数值。' if question == 'd7_d30' else None
    model = _OriginalCurveCoverageModel(content, 'f2', 'curve_fitting', dict(name='f2', zero_values='keep', weight_col='population', mature_through_col='observed_through', **args), specs, unknown_span=unknown, terminal_content=[{'purpose': 'limitation', 'text': limitation}], product_filters=[{'kind': 'claim', 'tool': 'curve_fitting', 'dataset': 'f2', 'product_kind': kind} for kind in (['series', 'fit'] if question == 'formula' else ['series'])])
    auxiliary = _OriginalCurveCoverageModel(content, 'f2', 'curve_fitting', deepcopy(model.args), deepcopy(specs), unknown_span=unknown, terminal_content=[{'purpose': 'limitation', 'text': limitation}], product_filters=[{'kind': 'claim', 'tool': 'curve_fitting', 'dataset': 'f2', 'product_kind': kind} for kind in (['series', 'fit'] if question == 'formula' else ['series'])])
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: auxiliary)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'f2_' + layout + '_' + question
    raw = frame.to_csv(index=False).encode('utf-8')
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'f2.csv')}, content_type='multipart/form-data').get_json()
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
        model.ticket = ticket
        with observe_review(auxiliary):
            response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refreshed = http.get('/api/sessions/' + sid).get_json()
    ends = [d for e, d in events if e == 'turn_end']
    saved = load_session(sid)
    (tmp_path / 'f2-normal.json').write_text(json.dumps({'events': events, 'saved': saved, 'refreshed': refreshed, 'calls': model.calls, 'ticket': ticket, 'Provider': 0, 'remote_MCP': 0, 'visual': 'unassessed'}, ensure_ascii=False, indent=2), encoding='utf-8')
    assert len(ends) == 1 and ends[0]['status'] == 'completed', events
    msg = saved['messages'][-1]
    answer = read_answer(sid, msg['answer_ref'])
    body = ''.join((d['text'] for e, d in events if e == 'text_delta'))
    assert body == answer['body'] == msg['content'] == ends[0]['reply_content']
    assert all((r['status'] == 'answered' for r in answer['requirement_outcomes']))
    claims = answer['source_snapshot']['claims']
    series = next((c for c in claims if c['basis_refs'][0]['result_path'] == ['points']))
    expected = [(100 * v + 300 * (0.0 if i == 2 else v / 2)) / 400 if i <= 3 else v for i, v in enumerate(values, 1)]
    assert [p['y'] for p in series['value']] == pytest.approx(expected)
    assert [p['x'] for p in series['value']] == list(range(1, 8))
    assert series['value'][-1]['y'] == 0.08 and series['target']['business_product']['parameters'] == params
    assert not any((c['basis_refs'][0]['result_path'] == ['scenarios'] for c in claims))
    assert 'D30' in body and '缺少' in body and ('不能提供D30预测数值' in body)
    if question == 'formula':
        fits = next((c['value'] for c in claims if c['basis_refs'][0]['result_path'] == ['fits']))
        assert {f['family'] for f in fits} == {'power', 'exponential', 'logarithmic'}
        for fit in fits:
            xs = [math.log(i) if fit['family'] != 'exponential' else float(i) for i in range(1, 8)]
            ys = [math.log(y) if fit['family'] != 'logarithmic' else y for y in expected]
            xm, ym = (sum(xs) / 7, sum(ys) / 7)
            slope = sum(((x - xm) * (y - ym) for x, y in zip(xs, ys))) / sum(((x - xm) ** 2 for x in xs))
            intercept = ym - slope * xm
            a = math.exp(intercept) if fit['family'] != 'logarithmic' else intercept
            assert fit['parameters']['a'] == pytest.approx(a, abs=1e-08)
            assert fit['parameters']['b'] == pytest.approx(slope, abs=1e-08)
            predicted = [math.exp(intercept + slope * x) if fit['family'] != 'logarithmic' else intercept + slope * x for x in xs]
            sse = sum(((y - hat) ** 2 for y, hat in zip(expected, predicted)))
            assert fit['residuals'] == pytest.approx([y - hat for y, hat in zip(expected, predicted)], abs=1e-12)
            assert fit['sse'] == pytest.approx(sse, abs=1e-09)
            assert fit['mean_residual'] == pytest.approx(sum((y - hat for y, hat in zip(expected, predicted))) / 7, abs=1e-09)
            assert fit['r_squared'] == pytest.approx(1 - sse / sum(((y - sum(expected) / 7) ** 2 for y in expected)), abs=1e-08)
            assert fit['max_abs_residual'] == pytest.approx(max((abs(y - hat) for y, hat in zip(expected, predicted))), abs=1e-09)
    assert '实际观测 x 范围：1 至 7' in body
    assert [c for c in model.calls if c != 'tool_search'] == ['load_data', 'curve_fitting'] and auxiliary.audit_calls == 1
    assert not any((e == 'confirmation_required' for e, d in events))
    receipt = next((r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name'] == 'curve_fitting'))
    active_loop = manager.get(sid)

    def read_actual_curve_originals():
        with use_agent_context(active_loop.context):
            _, loaded, result, binding = load_receipt_result(session_id=sid, receipt_id=receipt['id'])
            dispatch = load_execution_binding(active_loop.context, receipt)
            available, _ = read_products(active_loop.context.analysis_state, receipt)
            artifacts = list_artifacts(sid)
        return (loaded, result, binding, dispatch, available, artifacts)
    from contextvars import Context
    loaded, result, binding, dispatch, available, artifacts = Context().run(read_actual_curve_originals)
    assert loaded == receipt and len(precalls) == 1 and (precalls[0]['arguments'] == receipt['arguments'])
    original = precalls[0]['dispatch']
    assert dispatch == original['binding']
    assert dispatch['method'] == 'curve_fitting' and dispatch['method_parameters'] == registry.get(dispatch['method']).effective_arguments(receipt['arguments'])
    assert receipt['execution_binding_ref']['sha256'] == original['sha256']
    assert Path(original['path']).read_bytes() == bytes.fromhex(original['raw_hex'])
    dispatch_originals = [original]
    detail = cfg.sessions_resolved / sid / receipt['detail_ref']['path']
    raw_detail = detail.read_bytes()
    assert 'sha256:' + hashlib.sha256(raw_detail).hexdigest() == receipt['detail_ref']['sha256'] and json.loads(raw_detail) == result
    assert binding['data_identities'] == receipt['data_identities']
    identity = receipt['data_identities']['f2']
    assert any((origin.get('file_sha256') == ticket['sha256'] and origin.get('session_id') == sid for origin in identity.get('source_origins', [])))
    selected = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim') and c['basis_refs'][0]['receipt_id'] == receipt['id']]
    assert selected
    assert ''.join((value['text'] for kind, value in events if kind == 'text_delta')) == answer['body']
    if receipt['arguments'].get('compare_weights'):
        source = pd.read_csv(io.BytesIO(raw))
        independent = []
        for point in result['points']:
            column = point['column']
            values = pd.to_numeric(source[column], errors='coerce')
            weights = pd.to_numeric(source[receipt['arguments']['weight_col']], errors='coerce')
            mask = np.isfinite(values) & np.isfinite(weights) & (values != 0)
            expected_ordinary = float(values[mask].mean())
            expected_weighted = float((values[mask] * weights[mask]).sum() / weights[mask].sum())
            observed = next((row for row in result['sensitivity']['points'] if row['x'] == point['x']))
            assert observed['ordinary_mean'] == pytest.approx(expected_ordinary, abs=1e-12) and observed['weighted_mean'] == pytest.approx(expected_weighted, abs=1e-12)
            assert observed['n_observed'] == int(mask.sum()) and observed['weight_sum'] == float(weights[mask].sum())
            assert observed['absolute_difference'] == pytest.approx(abs(expected_ordinary - expected_weighted), abs=1e-12)
            independent.append(dict(x=point['x'], difference=abs(expected_ordinary - expected_weighted)))
        maximum = max((row['difference'] for row in independent))
        assert result['sensitivity']['max_absolute_difference'] == pytest.approx(maximum, abs=1e-12) and result['sensitivity']['max_difference_x'] == [row['x'] for row in independent if row['difference'] == maximum]
    root = next((r for r in answer['source_snapshot']['requirements'] if r.get('request_root')))
    labels = {'x': 'x（原值）', 'y': '观测值（原值）', 'n_observed': '有效观测数', 'n_excluded_zeros': '排除零值数', 'n_excluded_invalid': '排除无效值数', 'n_excluded_immature': '排除未成熟数', 'weight_sum': '权重合计', 'family': '模型族', 'formula': '拟合公式', 'r_squared': 'R²', 'sse': '残差平方和', 'mean_residual': '平均残差', 'max_abs_residual': '最大绝对残差'}
    visible = []
    for claim in selected:
        path = claim['basis_refs'][0]['result_path']
        value = result
        for key in path:
            value = value[key]
        assert claim['value'] == value and any((c['id'] == claim['id'] and c['value'] == claim['value'] and (c['basis_refs'] == claim['basis_refs']) and (c['target'] == claim['target']) for c in available))
        assert claim['basis_refs'][0]['data_identities'] == receipt['data_identities']
        assert claim['target']['dataset'] == 'f2' and claim['target']['parameters'] == registry.get(claim['target']['tool']).effective_arguments(receipt['arguments'])
        assert claim['id'] in set(root.get('claim_ids', [])) | set(root.get('product_claim_ids', []))
        spans = [t for t in answer['render_trace'] if t.get('kind') == 'claim' and t.get('ref') == claim['id'] and (t.get('disposition') == 'accepted')]
        assert spans
        for span in spans:
            shown = span_text(answer, span)
            assert answer['body'][span['start']:span['end']] == shown and root['id'] in span['requirement_ids']
            if path == ['points']:
                for point in value:
                    row = {labels.get(k, k): v for k, v in point.items()}
                    scale = claim['target'].get('curve_display', {}).get('value_scale')
                    if scale in {'fraction', 'percentage_points'}:
                        percent = format(Decimal(str(point['y'])) * (100 if scale == 'fraction' else 1), 'f')
                        if '.' in percent:
                            percent = percent.rstrip('0').rstrip('.')
                        row['观测值（原值）'] = percent + '%（原值 ' + str(point['y']) + '）'
                    assert has_record(shown, row)
            elif path == ['fits']:
                for ordinal, fit in enumerate(value, 1):
                    assert has_record(shown, {labels.get(k, k): v for k, v in fit.items() if not isinstance(v, (dict, list))})
                    marker = '第 ' + str(ordinal) + ' 项（' + fit['family'] + '）'
                    assert marker in shown
                    subsection = shown.split(marker, 1)[1]
                    if ordinal < len(value):
                        subsection = subsection.split('第 ' + str(ordinal + 1) + ' 项（', 1)[0]
                    for key, number in fit['parameters'].items():
                        assert has_number(subsection, key, number)
                    for point, (prediction, residual) in enumerate(zip(fit['predicted'], fit['residuals']), 1):
                        assert has_record(subsection, {'点序': point, '拟合值': prediction, '残差': residual})
            elif path == ['sensitivity']:
                for point in value['points']:
                    assert has_record(shown, dict(zip(['日龄', '普通均值（原值）', '人数加权均值（原值）', '绝对差（原值）'], [point[k] for k in ['x', 'ordinary_mean', 'weighted_mean', 'absolute_difference']])))
                assert has_number(shown, '最大绝对口径敏感性差', value['max_absolute_difference'])
                assert json.dumps(value['max_difference_x'], ensure_ascii=False) in visible_text(shown)
            elif type(value) in {int, float}:
                assert has_numeric_literal(shown, value)
        visible.append(dict(id=claim['id'], path=path, spans=spans))
    assert model is not auxiliary and active_loop.client is model and (active_loop.auxiliary_llm_client is auxiliary)
    assert answer['audit_status'] == 'reviewed' and auxiliary.audit_calls == 1 and (model.audit_calls == 0)
    assert any((m.get('answer_ref') == msg['answer_ref'] and m.get('content') == answer['body'] for m in refreshed['messages']))
    answer_bytes = (cfg.sessions_resolved / sid / msg['answer_ref']['path']).read_bytes()
    assert 'sha256:' + hashlib.sha256(answer_bytes).hexdigest() == msg['answer_ref']['sha256'] and json.loads(answer_bytes) == answer
    assert 'sha256:' + hashlib.sha256(answer['body'].encode()).hexdigest() == answer['content_sha256'] == msg['answer_sha256']
    dispatch, _ = verified_dispatch_original(manager.get(sid), receipt)
    assert dispatch['method'] == 'curve_fitting' and dispatch['input_data_identities'] == receipt['data_identities']
    assert len([m for m in refreshed['messages'] if m.get('answer_ref') == msg['answer_ref']]) == 1


@pytest.mark.parametrize("route", ["direct", "registry", "automatic"])
@pytest.mark.parametrize("enough", [False, True])
def test_f2_retention_forecast_requires_actual_ordered_holdout_not_consent(engine, tmp_path, route, enough):
    loop,_=engine;n=24 if enough else 7
    frame=pd.DataFrame({"date":pd.date_range("2026-09-01",periods=n),"retention":[.8-.01*i for i in range(n)]})
    persist_original_data(loop,"f2",frame)
    args={"name":"f2","target_col":"retention","date_col":"date","periods":6,"method":"auto"}
    native_operation_request(loop,'按f2当前原观测和有序留出预测retention后6天；同意分析不代真实留出检验，未来区间不宣称已验证。',['forecast'])
    receipt,result=native_tool_receipt(loop,route,'forecast',args)
    assert receipt,result
    (tmp_path/'f2-predictive-boundary.json').write_text(json.dumps({"route":route,"enough":enough,"result":result,"Provider":0},ensure_ascii=False,indent=2),encoding='utf-8')
    assert result["interval"]["future_uncertainty_validated"] is False
    if enough:
        assert result["parameters"]["backtest_scheme"]=="ordered_holdout"
        assert result["parameters"]["validation_points"]==4 and result["backtest"]["mae"]<1e-8
        assert [x["yhat"] for x in result["forecast"]]==pytest.approx([.8-.01*i for i in range(24,30)])
        assert result["forecast"][0]["date"]=="2026-09-25T00:00:00" and result["forecast"][-1]["date"]=="2026-09-30T00:00:00"
        assert result["interval"]["coverage_probability"] is None
    else:
        assert "forecast" not in result and result["reason_code"]=="insufficient_time_points"
        assert result["claim_ceiling"]=="descriptive" and result["backtest"]=={}


@pytest.mark.parametrize('enough', [False, True])
def test_f2_normal_agent_loop_retention_prediction_keeps_validation_boundary(http_engine, tmp_path, enough):
    import io
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from tests.test_trusted_publication_runtime import _NativeProductModel
    _, cfg = http_engine
    n = 24 if enough else 7
    frame = pd.DataFrame({'date': pd.date_range('2026-09-01', periods=n), 'retention': [0.8 - 0.01 * i for i in range(n)]})
    content = '分析上传的每日聚合留存，将其命名为f2；预测后续6期留存并说明实际回测范围；证据不足时说明缺口，我同意计算也不能替代验证。'
    args = {'name': 'f2', 'target_col': 'retention', 'date_col': 'date', 'periods': 6, 'method': 'auto'}
    specs = [{'kind': 'forecast', 'scope': {'datasets': ['f2'], 'metrics': ['retention'], 'parameters': {'forecast_periods': 6, 'forecast_date_col': 'date', 'forecast_method': 'auto', 'forecast_output': 'forecast'}}}]
    model = _NativeProductModel(content, 'f2', 'forecast', args, specs,
        product_filters=[{'kind':'claim','tool':'forecast','dataset':'f2'}])
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'f2_future_' + str(enough)
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(frame.to_csv(index=False).encode()), 'f2.csv')}, content_type='multipart/form-data').get_json()
        model.ticket = ticket
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refreshed = http.get('/api/sessions/' + sid).get_json()
    ends = [v for k, v in events if k == 'turn_end']
    saved = load_session(sid)
    msg = saved['messages'][-1]
    answer = read_answer(sid, msg['answer_ref'])
    (tmp_path / 'f2-future-normal.json').write_text(json.dumps({'events': events, 'saved': saved, 'answer': answer, 'refreshed': refreshed, 'Provider': 0, 'remote_MCP': 0, 'visual': 'unassessed'}, ensure_ascii=False, indent=2), encoding='utf-8')
    assert len(ends) == 1 and ends[0]['status'] == 'completed'
    assert answer['body'] == msg['content'] == ends[0]['reply_content']
    assert answer['requirement_outcomes'][0]['status'] == 'answered'
    coverage = next((t['obligation_checks'] for t in answer['render_trace'] if t['kind'] == 'request'))
    assert coverage[0]['outcome']=='satisfied'
    observation,=[c for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['result_path']==['observation']]
    assert observation['value']['source_rows']==observation['value']['time_points']==n
    method=observation['target']['forecast_method']
    assert method['status']==('supported' if enough else 'limited')
    assert method['reason_code']==('' if enough else 'insufficient_time_points')
    if not enough:
        backtest,=[c for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['result_path']==['backtest']]
        assert backtest['value']=={} and method['backtest_split'] is None
    if enough:
        curve = next((c for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['result_path'] == ['forecast']))
        assert [x['yhat'] for x in curve['value']] == pytest.approx([0.8 - 0.01 * i for i in range(24, 30)])
        assert any(('未来误差未经验证' in x for x in curve['limitations']))
    else:
        assert not any((c['basis_refs'][0]['result_path'] == ['forecast'] for c in answer['source_snapshot']['claims']))
        assert '不足' in answer['body']
    assert not any((k == 'confirmation_required' for k, v in events))
    assert any((m.get('answer_ref') == msg['answer_ref'] for m in refreshed['messages']))


def test_f2_original_ten_ages_mean_population_sensitivity_and_complete_receipt(engine, tmp_path):
    import hashlib, math
    from tests.test_trusted_publication_runtime import draft
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    loop, cfg = engine
    source = _retention_source()
    frame = pd.read_excel(source)
    persist_original_data(loop, 'f2', frame)
    columns = [c for c in frame.columns if c.endswith('天后')]
    specs = [{'kind': kind, 'scope': {'datasets': ['f2'], 'metrics': columns, 'parameters': dict(zero_values='exclude', **{'curve_weight_col': '日新增'} if weighted else {})}} for weighted in [False, True] for kind in ['series', 'fit']]
    request(loop, '比较原聚合留存十个日龄的普通均值及按日新增人数加权均值，保留三族公式、逐点残差、观测范围与未知零值/成熟度边界。', specs)
    outputs = []
    for weighted in [False, True]:
        _, result = execute(loop, 'curve_fitting', dict(name='f2', series_columns=','.join(columns), zero_values='exclude', **{'weight_col': '日新增'} if weighted else {}))
        outputs.append(result)
        expected = []
        for c in columns:
            pairs = [(float(v), float(n)) for v, n in zip(frame[c], frame['日新增']) if pd.notna(v) and v != 0]
            expected.append(sum((v * n for v, n in pairs)) / sum((n for v, n in pairs)) if weighted else sum((v for v, n in pairs)) / len(pairs))
        assert len(result['points']) == 10 and result['observed_x_range'] == [1.0, 30.0]
        assert [p['x'] for p in result['points']] == [1, 2, 3, 4, 5, 6, 7, 14, 21, 30]
        assert [p['y'] for p in result['points']] == pytest.approx(expected)
        assert result['points'][-1]['n_excluded_zeros'] == 6 and result['zero_value_semantics'] == 'unknown'
        assert any(('成熟度未知' in x for x in result['limitations']))
        assert {f['family'] for f in result['fits']} == {'power', 'exponential', 'logarithmic'}
        for fit in result['fits']:
            residuals = [y - hat for y, hat in zip(expected, fit['predicted'])]
            assert fit['residuals'] == pytest.approx(residuals, abs=1e-12)
            assert fit['sse'] == pytest.approx(sum((x * x for x in residuals)), abs=1e-09)
    ordinary = [p['y'] for p in outputs[0]['points']]
    weighted = [p['y'] for p in outputs[1]['points']]
    assert ordinary[0] == pytest.approx(0.1707967741935484) and ordinary[6] == pytest.approx(0.05100322580645161)
    assert weighted[0] == pytest.approx(0.16802567508561983) and weighted[6] == pytest.approx(0.050283022493142863)
    max_difference = max((abs(a - b) for a, b in zip(ordinary, weighted)))
    assert max_difference == pytest.approx(0.00277109910792858, abs=1e-12)
    snap = component_snapshot(loop)
    body, error = component_candidate(loop, snapshot=snap, sections=_component_json.loads(draft(snap)).get('sections', []))
    assert error is None
    assert persist_component_answer(loop, {'role': 'assistant'}, body) is None
    saved = load_session(loop.session_id)
    answer = read_answer(loop.session_id, saved['messages'][-1]['answer_ref'])
    assert answer['body'] == body and answer['requirement_outcomes'][0]['status'] == 'answered'
    fits = [c['value'] for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['result_path'] == ['fits']]
    assert len(fits) == 2 and all((len(f) == 3 and all((len(row['residuals']) == 10 for row in f)) for f in fits))
    assert '实际观测 x 范围：1 至 30' in body and '普通均值' in body and ('人数列加权' in body) and ('零值' in body)
    (tmp_path / 'f2-original-acceptance.json').write_text(json.dumps({'fixture': str(source), 'fixture_sha256': hashlib.sha256(source.read_bytes()).hexdigest(), 'weight_definition': '日新增', 'zero_policy': 'exclude;not proof of immaturity', 'results': outputs, 'max_mean_difference': max_difference, 'answer': answer, 'Provider': 0, 'remote_MCP': 0, 'evidence_level': 'kernel real producers and publication;not additional normal HTTP or visual'}, ensure_ascii=False, indent=2), encoding='utf-8')


@pytest.mark.parametrize("route", ["direct", "registry", "automatic"])
@pytest.mark.parametrize("case", ["known_unit", "sensitivity"])
def test_f2_original_known_unit_and_independent_sensitivity_cross_interface(engine, tmp_path, route, case):
    from tests.test_trusted_publication_runtime import draft
    from data_agent.agent.publication.contracts import encode
    loop,_=engine
    if case=="known_unit":
        frame=pd.DataFrame({"day":range(1,8),"retention":[.55,.42,.31,.24,.18,.13,.10]})
        content="留存率是小数比例，retention列的0.10表示10%。解释D7，并判断能否预测D30；若不能说明缺失证据。"
        specs=[{"kind":"series","scope":{"datasets":["f2"],"metrics":["retention"],"parameters":{"zero_values":"keep","curve_value_scale":"fraction"}}}]
        args={"name":"f2","x_col":"day","y_col":"retention","zero_values":"keep","value_scale":"fraction"}
    else:
        frame=pd.read_excel(_retention_source());columns=[c for c in frame if c.endswith('天后')]
        content="比较普通均值与按日新增人数加权均值的留存口径敏感性，单独交付全部十个日龄中的最大绝对差；不预测。"
        specs=[{"kind":kind,"scope":{"datasets":["f2"],"metrics":columns,**({"quantity":"difference"} if kind=="measurement" else {}),"parameters":{"zero_values":"exclude","curve_weight_col":"日新增","curve_compare_weights":True,"curve_output":output}}} for kind,output in [("table","sensitivity"),("measurement","max_absolute_difference")]]
        args={"name":"f2","series_columns":','.join(columns),"zero_values":"exclude","compare_weights":True}
    persist_original_data(loop,'f2',frame);request(loop,content,specs)
    receipts=[]
    for weighted in ([False] if case=="known_unit" else [True]):
        values=dict(args,**({'weight_col':'日新增'} if weighted else {}))
        rid,result=native_tool_receipt(loop,route,'curve_fitting',values)
        receipts.append({'id':rid,'result':result})
    snapshot=component_snapshot(loop);host=snapshot.as_dict();body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []))
    (tmp_path/'f2-original-boundary.json').write_text(json.dumps({'case':case,'route':route,'content':content,'receipts':receipts,'snapshot':host,'body':body,'error':error,'Provider':0,'remote_MCP':0,'level':'kernel;not normal app'},ensure_ascii=False,indent=2),encoding='utf-8')
    if case=='known_unit':
        point=next(c for c in host['claims'] if c['basis_refs'][0]['result_path']==['points',6,'y'])
        assert point['value']==.10 and point['unit'] is None
        assert point['target']['curve_display']=={'value_scale':'fraction','basis':'execution_parameters','source_unit_verified':False}
        assert '原值 0.1' in body and '源单位未独立核定' in body
        assert '10%' in body and 'D30' not in [str(c['value']) for c in host['claims']]
    else:
        assert host['requirements'][0]['gap'] is None and host['requirements'][0]['claim_ids']
        maximum=next(c for c in host['claims'] if '敏感性' in c['label'] and isinstance(c['value'],(int,float)))
        assert maximum['value']==pytest.approx(.00277109910792858,abs=1e-12)


@pytest.mark.parametrize("case", ["undeclared","other_field","other_object","confirmed_match","confirmed_conflict"])
def test_f2_declared_display_never_grants_unit_or_overrides_original_confirmation(engine, tmp_path, case):
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.confirmation.declared_measurements import build_measurement_mapping_candidate
    from data_agent.agent.confirmation.runtime import build_action_registry
    from data_agent.agent.confirmation.service import ConfirmationService
    from data_agent.session.history import load_canonical_history
    loop,cfg=engine;frame=pd.DataFrame({'day':range(1,8),'retention':[.55,.42,.31,.24,.18,.13,.1],'other':[.9]*7})
    persist_original_data(loop,'f2',frame);persist_original_data(loop,'other',frame)
    scale='percentage_points' if case=='confirmed_conflict' else 'fraction'
    params={'zero_values':'keep',**({} if case=='undeclared' else {'curve_value_scale':scale})}
    scope={'datasets':['other' if case=='other_object' else 'f2'],'metrics':['other' if case=='other_field' else 'retention'],'parameters':params}
    request(loop,'解释留存序列，声明按比例呈现，保留原值。',{'kind':'series','scope':scope})
    service=None;before=None
    if case.startswith('confirmed_'):
        history=load_canonical_history(loop.session_id)
        candidate=build_measurement_mapping_candidate(session_id=loop.session_id,turn_id='runtime_turn',workspace=loop.context.workspace,canonical_history=history,source_message_ref=history.messages[-1]['request_id'],exact_span='留存序列',dataset='f2',column='retention',x_column='day',x_start=1,x_end=7)
        assert candidate is not None;service=ConfirmationService(cfg.sessions_resolved,action_registry=build_action_registry());service.request(candidate);version=service.checkpoint(loop.session_id).version;service.respond(loop.session_id,candidate.confirmation_id,'fraction',version,'original_unit');before=service.get(loop.session_id,candidate.confirmation_id).to_dict()
    rid,_=execute(loop,'curve_fitting',{'name':'f2','x_col':'day','y_col':'retention','zero_values':'keep','value_scale':scale})
    if case=='confirmed_conflict':
        with pytest.raises(ContractError,match='冲突'):resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    else:
        claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0];point=next(c for c in claims if c['basis_refs'][0]['result_path']==['points',6,'y'])
        assert point['value']==.1
        if case=='confirmed_match':assert point['unit']=='proportion' and point['target']['curve_display']['source_unit_verified'] is True
        else:
            assert point['unit'] is None and point['target']['curve_display']=={
                'value_scale':scale,'basis':'execution_parameters','source_unit_verified':False}
            assert any('源单位未独立核定' in note for note in point['limitations'])
    if service:assert service.get(loop.session_id,candidate.confirmation_id).to_dict()==before


@pytest.mark.parametrize("fault", ["max","ordinary","weighted","age","count","weight","strategy","scale_parameter","comparison_parameter","original_point","point_count","x_coverage","open_limitation"])
def test_f2_sensitivity_and_display_self_report_tampering_cannot_be_published(engine, fault, tmp_path, monkeypatch):
    from tests.test_r3_comparison_host_claims import _tamper
    import hashlib
    from copy import deepcopy
    import data_agent.agent.publication.native as native
    from data_agent.agent.publication.facts import load_receipt_result
    hits=[];original_reader=native.load_receipt_result
    def observed_reader(**kwargs):
        loaded=original_reader(**kwargs)
        if kwargs.get('receipt_id')==rid:
            hits.append(dict(receipt=deepcopy(loaded[1]),result=deepcopy(loaded[2]),binding=deepcopy(loaded[3])))
            (tmp_path/'curve-fault-load-hits.json').write_text(json.dumps(hits,ensure_ascii=False,indent=2),encoding='utf-8')
        return loaded
    loop,cfg=engine;persist_original_data(loop,'f2',pd.DataFrame({'day':range(1,8),'retention':[.55,.42,.31,.24,.18,.13,.1],'population':[100]*7}))
    params={'zero_values':'keep','curve_weight_col':'population','curve_compare_weights':True,'curve_output':'sensitivity','curve_value_scale':'fraction'}
    request(loop,'交付同一原留存观测的普通/人数加权敏感性比较。',{'kind':'table','scope':{'datasets':['f2'],'metrics':['retention'],'parameters':params}})
    rid,result=execute(loop,'curve_fitting',{'name':'f2','x_col':'day','y_col':'retention','zero_values':'keep','weight_col':'population','compare_weights':True,'value_scale':'fraction'})
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    detail=cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path'];before_bytes=detail.read_bytes();before_receipt=deepcopy(receipt)
    _,original_receipt,original_result,original_binding=load_receipt_result(session_id=loop.session_id,receipt_id=rid)
    assert original_receipt==receipt and original_result==result and 'sha256:'+hashlib.sha256(before_bytes).hexdigest()==receipt['detail_ref']['sha256']
    original_result=deepcopy(original_result)
    (tmp_path/'curve-fault-before-mutation.json').write_text(json.dumps(dict(fault=fault,receipt=before_receipt,result=original_result,bytes_hex=before_bytes.hex(),binding=original_binding),ensure_ascii=False,indent=2),encoding='utf-8')
    sens=result['sensitivity']
    if fault=='max':sens['max_absolute_difference']=999
    if fault=='ordinary':sens['points'][0]['ordinary_mean']=999
    if fault=='weighted':sens['points'][0]['weighted_mean']=999
    if fault=='age':sens['max_difference_x']=[999]
    if fault=='count':sens['points'][0]['n_observed']=999
    if fault=='weight':sens['points'][0]['weight_sum']=999
    if fault=='strategy':sens['comparison']='model_proved'
    if fault=='scale_parameter':result['parameters']['value_scale']='percentage_points'
    if fault=='comparison_parameter':result['parameters']['compare_weights']=False
    if fault=='original_point':result['points'][0]['y']=999
    if fault=='point_count':result['effective_n']=999
    if fault=='x_coverage':result['observed_x_range']=[0,999]
    if fault=='open_limitation':result['limitations'].append('PRIVATE_LIMIT_Alice')
    _tamper(loop,cfg,rid,result)
    monkeypatch.setattr(native,'load_receipt_result',observed_reader)
    row=component_snapshot(loop).as_dict()['requirements'][0]
    assert not row['claim_ids'] and row['gap']['status']=='evidence_insufficient'
    assert any('result_contract_mismatch' in gap['reason'] for gap in loop._publication_runtime.gaps)

    after_bytes=detail.read_bytes()
    assert hits and all(hit['result']==json.loads(after_bytes) for hit in hits)
    assert 'sha256:'+hashlib.sha256(after_bytes).hexdigest()==receipt['detail_ref']['sha256']
    assert after_bytes!=before_bytes and json.loads(after_bytes)==result and original_result!=result
    (tmp_path/'curve-fault-complete.json').write_text(json.dumps(dict(fault=fault,before_receipt=before_receipt,before_result=original_result,before_hex=before_bytes.hex(),before_sha256=hashlib.sha256(before_bytes).hexdigest(),after_receipt=receipt,after_result=json.loads(after_bytes),after_hex=after_bytes.hex(),after_sha256=hashlib.sha256(after_bytes).hexdigest(),actual_load_hits=hits,requirement=row,Provider=0,remote_MCP=0),ensure_ascii=False,indent=2),encoding='utf-8')


def test_f2_sensitivity_uses_one_filter_and_does_not_repeat_fits(engine,monkeypatch):
    from data_agent.tools import curve_fitting as module
    loop,_=engine
    persist_original_data(loop,'f2',pd.DataFrame([{'day':i,'retention':.7/i if c==0 else 0.,'population':100 if c==0 else 300,'through':7 if c==0 else 3} for i in range(1,8) for c in [0,1]]))
    params={'zero_values':'keep','curve_weight_col':'population','curve_mature_through_col':'through','curve_compare_weights':True,'curve_output':'sensitivity'}
    request(loop,'按相同成熟及零值记录比较两种均值。',{'kind':'table','scope':{'datasets':['f2'],'metrics':['retention'],'parameters':params}})
    original=module._fit;calls=[]
    def fit(*a,**kw):calls.append(a[2]);return original(*a,**kw)
    monkeypatch.setattr(module,'_fit',fit)
    _,result=execute(loop,'curve_fitting',{'name':'f2','x_col':'day','y_col':'retention','zero_values':'keep','weight_col':'population','mature_through_col':'through','compare_weights':True})
    rows=result['sensitivity']['points'];assert len(rows)==7
    assert [p['n_observed'] for p in rows]==[2,2,2,1,1,1,1]
    assert [p['weight_sum'] for p in rows]==[400,400,400,100,100,100,100]
    assert [p['ordinary_mean'] for p in rows]==pytest.approx([.7/i/(2 if i<=3 else 1) for i in range(1,8)])
    assert [p['weighted_mean'] for p in rows]==pytest.approx([.7/i/(4 if i<=3 else 1) for i in range(1,8)])
    assert component_snapshot(loop).as_dict()['requirements'][0]['gap'] is None
    component_snapshot(loop);assert calls==['power','exponential','logarithmic']


@pytest.mark.parametrize('case', ['fraction', 'percentage_points', 'sensitivity'])
def test_f2_normal_q13_and_ac15_original_values_save_refresh_and_export(http_engine, tmp_path, case, monkeypatch):
    import io, hashlib
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import encode
    from tests.test_trusted_publication_runtime import _NativeProductModel
    _, cfg = http_engine
    from copy import deepcopy
    from decimal import Decimal
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.tool_execution import load_execution_binding
    from data_agent.agent.publication.products import read_products
    from data_agent.session.history import list_artifacts
    from tests.support.publication_runtime import published_refs
    precalls = []
    original_execute = registry.execute

    def observe_execute(name, params):
        if name == 'curve_fitting':
            context = get_current_context()
            dispatch = observed_dispatch_original(context, name, params)
            precalls.append(dict(arguments=deepcopy(params), dispatch=dispatch))
            (tmp_path / 'curve-before-producer.json').write_text(json.dumps(precalls, ensure_ascii=False, indent=2), encoding='utf-8')
        return original_execute(name, params)
    monkeypatch.setattr(registry, 'execute', observe_execute)
    if case == 'sensitivity':
        source = _retention_source()
        frame = pd.read_excel(source)
        columns = [c for c in frame if c.endswith('天后')]
        content = '分析上传原聚合留存，将其命名为f2；按日新增人数比较普通与人数加权均值，报告D1/D7及全部十个日龄的最大绝对口径敏感性差和日龄；零值exclude只是计算口径，不推断未到期，不外推。'
        args = {'name': 'f2', 'series_columns': ','.join(columns), 'zero_values': 'exclude', 'weight_col': '日新增', 'compare_weights': True}
        params = {'zero_values': 'exclude', 'curve_weight_col': '日新增', 'curve_compare_weights': True}
        specs = [{'kind': kind, 'scope': {'datasets': ['f2'], 'metrics': columns, **({'quantity': 'difference'} if kind == 'measurement' else {}), 'parameters': dict(params, curve_output=output)}} for kind, output in [('table', 'sensitivity'), ('measurement', 'max_absolute_difference')]]
    else:
        frame = pd.DataFrame({'day': range(1, 8), 'retention': [0.55, 0.42, 0.31, 0.24, 0.18, 0.13, 0.1]})
        content = '分析上传留存，将其命名为f2；retention数值按' + ('小数比例，0.10表示10%' if case == 'fraction' else '百分数原值，0.10表示0.10%') + '呈现，保留原值和源单位未独立核定边界。解释D7，并判断能否预测D30；若不能说明缺失证据，不输出D30数值。'
        args = {'name': 'f2', 'x_col': 'day', 'y_col': 'retention', 'zero_values': 'keep', 'value_scale': case}
        specs = [{'kind': 'series', 'scope': {'datasets': ['f2'], 'metrics': ['retention'], 'parameters': {'zero_values': 'keep', 'curve_value_scale': case}}}]
    limitation = '当前仅观测D1至D7；D30缺少观测及留出或外部验证，不能提供D30预测数值。'
    unknown = '并判断能否预测D30；若不能说明缺失证据，不输出D30数值。' if case != 'sensitivity' else None
    model = _OriginalCurveCoverageModel(content, 'f2', 'curve_fitting', args, specs, unknown_span=unknown, terminal_content=[] if case == 'sensitivity' else [{'purpose': 'limitation', 'text': limitation}], product_filters=[{'kind': 'claim', 'tool': 'curve_fitting', 'dataset': 'f2', 'product_kind': 'table', 'parameters': {'curve_output': 'sensitivity'}}, {'kind': 'claim', 'tool': 'curve_fitting', 'dataset': 'f2', 'product_kind': 'measurement', 'parameters': {'curve_output': 'max_absolute_difference'}}] if case == 'sensitivity' else [{'kind': 'claim', 'tool': 'curve_fitting', 'dataset': 'f2', 'product_kind': 'series'}])
    auxiliary = _OriginalCurveCoverageModel(content, 'f2', 'curve_fitting', deepcopy(args), deepcopy(specs), unknown_span=unknown, terminal_content=[] if case == 'sensitivity' else [{'purpose': 'limitation', 'text': limitation}], product_filters=[{'kind': 'claim', 'tool': 'curve_fitting', 'dataset': 'f2', 'product_kind': 'table', 'parameters': {'curve_output': 'sensitivity'}}, {'kind': 'claim', 'tool': 'curve_fitting', 'dataset': 'f2', 'product_kind': 'measurement', 'parameters': {'curve_output': 'max_absolute_difference'}}] if case == 'sensitivity' else [{'kind': 'claim', 'tool': 'curve_fitting', 'dataset': 'f2', 'product_kind': 'series'}])
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: auxiliary)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'f2_bound_' + case
    raw = frame.to_csv(index=False).encode('utf-8')
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'f2.csv')}, content_type='multipart/form-data').get_json()
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
        model.ticket = ticket
        with observe_review(auxiliary):
            response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refreshed = http.get('/api/sessions/' + sid).get_json()
    (tmp_path / 'f2-normal-before-answer.json').write_text(json.dumps({'case': case, 'events': events, 'saved': load_session(sid), 'refreshed': refreshed}, ensure_ascii=False, indent=2), encoding='utf-8')
    ends = [v for k, v in events if k == 'turn_end']
    saved = load_session(sid)
    msg = saved['messages'][-1]
    answer = read_answer(sid, msg['answer_ref'])
    body = answer['body']
    (tmp_path / 'f2-normal-boundaries.json').write_text(json.dumps({'case': case, 'events': events, 'answer': answer, 'saved': saved, 'refreshed': refreshed, 'upload': ticket, 'calls': model.calls, 'audit_calls': model.audit_calls, 'Provider': 0, 'remote_MCP': 0, 'visual': 'unassessed'}, ensure_ascii=False, indent=2), encoding='utf-8')
    assert len(ends) == 1 and ends[0]['status'] == 'completed' and (body == msg['content'] == ends[0]['reply_content'])
    assert all((r['status'] == 'answered' for r in answer['requirement_outcomes']))
    assert not any((k == 'confirmation_required' for k, v in events))
    claims = answer['source_snapshot']['claims']
    if case == 'sensitivity':
        maximum = next((c for c in claims if c['basis_refs'][0]['result_path'] == ['sensitivity', 'max_absolute_difference']))
        assert maximum['value'] == pytest.approx(0.00277109910792858, abs=1e-12)
        table = next((c['value'] for c in claims if c['basis_refs'][0]['result_path'] == ['sensitivity']))
        assert len(table['points']) == 10 and table['max_difference_x'] == [1.0]
        assert [table['points'][i]['ordinary_mean'] for i in [0, 6]] == pytest.approx([0.1707967741935484, 0.05100322580645161])
        assert [table['points'][i]['weighted_mean'] for i in [0, 6]] == pytest.approx([0.16802567508561983, 0.050283022493142863])
        assert '最大绝对口径敏感性差' in body and '普通均值' in body and ('人数加权' in body) and (auxiliary.audit_calls == 1)
    else:
        point = next((c for c in claims if c['basis_refs'][0]['result_path'] == ['points', 6, 'y']))
        assert point['value'] == 0.1 and point['unit'] is None
        assert ('10%' if case == 'fraction' else '0.1%') in body and '原值 0.1' in body and ('源单位未独立核定' in body)
        assert 'D30缺少' in body and '不能提供D30预测数值' in body and (auxiliary.audit_calls == 1)
        assert not any((c['basis_refs'][0]['result_path'] == ['scenarios'] for c in claims))
    assert [c for c in model.calls if c != 'tool_search'] == ['load_data', 'curve_fitting']
    assert len([m for m in refreshed['messages'] if m.get('answer_ref') == msg['answer_ref']]) == 1
    receipt = next((r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name'] == 'curve_fitting'))
    active_loop = manager.get(sid)

    def read_actual_curve_originals():
        with use_agent_context(active_loop.context):
            _, loaded, result, binding = load_receipt_result(session_id=sid, receipt_id=receipt['id'])
            dispatch = load_execution_binding(active_loop.context, receipt)
            available, _ = read_products(active_loop.context.analysis_state, receipt)
            artifacts = list_artifacts(sid)
        return (loaded, result, binding, dispatch, available, artifacts)
    from contextvars import Context
    loaded, result, binding, dispatch, available, artifacts = Context().run(read_actual_curve_originals)
    assert loaded == receipt and len(precalls) == 1 and (precalls[0]['arguments'] == receipt['arguments'])
    original = precalls[0]['dispatch']
    assert dispatch == original['binding']
    assert dispatch['method'] == 'curve_fitting' and dispatch['method_parameters'] == registry.get(dispatch['method']).effective_arguments(receipt['arguments'])
    assert receipt['execution_binding_ref']['sha256'] == original['sha256']
    assert Path(original['path']).read_bytes() == bytes.fromhex(original['raw_hex'])
    dispatch_originals = [original]
    detail = cfg.sessions_resolved / sid / receipt['detail_ref']['path']
    raw_detail = detail.read_bytes()
    assert 'sha256:' + hashlib.sha256(raw_detail).hexdigest() == receipt['detail_ref']['sha256'] and json.loads(raw_detail) == result
    assert binding['data_identities'] == receipt['data_identities']
    identity = receipt['data_identities']['f2']
    assert any((origin.get('file_sha256') == ticket['sha256'] and origin.get('session_id') == sid for origin in identity.get('source_origins', [])))
    selected = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim') and c['basis_refs'][0]['receipt_id'] == receipt['id']]
    assert selected
    assert ''.join((value['text'] for kind, value in events if kind == 'text_delta')) == answer['body']
    if receipt['arguments'].get('compare_weights'):
        source = pd.read_csv(io.BytesIO(raw))
        independent = []
        for point in result['points']:
            column = point['column']
            values = pd.to_numeric(source[column], errors='coerce')
            weights = pd.to_numeric(source[receipt['arguments']['weight_col']], errors='coerce')
            mask = np.isfinite(values) & np.isfinite(weights) & (values != 0)
            expected_ordinary = float(values[mask].mean())
            expected_weighted = float((values[mask] * weights[mask]).sum() / weights[mask].sum())
            observed = next((row for row in result['sensitivity']['points'] if row['x'] == point['x']))
            assert observed['ordinary_mean'] == pytest.approx(expected_ordinary, abs=1e-12) and observed['weighted_mean'] == pytest.approx(expected_weighted, abs=1e-12)
            assert observed['n_observed'] == int(mask.sum()) and observed['weight_sum'] == float(weights[mask].sum())
            assert observed['absolute_difference'] == pytest.approx(abs(expected_ordinary - expected_weighted), abs=1e-12)
            independent.append(dict(x=point['x'], difference=abs(expected_ordinary - expected_weighted)))
        maximum = max((row['difference'] for row in independent))
        assert result['sensitivity']['max_absolute_difference'] == pytest.approx(maximum, abs=1e-12) and result['sensitivity']['max_difference_x'] == [row['x'] for row in independent if row['difference'] == maximum]
    root = next((r for r in answer['source_snapshot']['requirements'] if r.get('request_root')))
    labels = {'x': 'x（原值）', 'y': '观测值（原值）', 'n_observed': '有效观测数', 'n_excluded_zeros': '排除零值数', 'n_excluded_invalid': '排除无效值数', 'n_excluded_immature': '排除未成熟数', 'weight_sum': '权重合计', 'family': '模型族', 'formula': '拟合公式', 'r_squared': 'R²', 'sse': '残差平方和', 'mean_residual': '平均残差', 'max_abs_residual': '最大绝对残差'}
    visible = []
    for claim in selected:
        path = claim['basis_refs'][0]['result_path']
        value = result
        for key in path:
            value = value[key]
        assert claim['value'] == value and any((c['id'] == claim['id'] and c['value'] == claim['value'] and (c['basis_refs'] == claim['basis_refs']) and (c['target'] == claim['target']) for c in available))
        assert claim['basis_refs'][0]['data_identities'] == receipt['data_identities']
        assert claim['target']['dataset'] == 'f2' and claim['target']['parameters'] == registry.get(claim['target']['tool']).effective_arguments(receipt['arguments'])
        assert claim['id'] in set(root.get('claim_ids', [])) | set(root.get('product_claim_ids', []))
        spans = [t for t in answer['render_trace'] if t.get('kind') == 'claim' and t.get('ref') == claim['id'] and (t.get('disposition') == 'accepted')]
        assert spans
        for span in spans:
            shown = span_text(answer, span)
            assert answer['body'][span['start']:span['end']] == shown and root['id'] in span['requirement_ids']
            if path == ['points']:
                for point in value:
                    row = {labels.get(k, k): v for k, v in point.items()}
                    scale = claim['target'].get('curve_display', {}).get('value_scale')
                    if scale in {'fraction', 'percentage_points'}:
                        percent = format(Decimal(str(point['y'])) * (100 if scale == 'fraction' else 1), 'f')
                        if '.' in percent:
                            percent = percent.rstrip('0').rstrip('.')
                        displayed = percent + '%（原值 ' + str(point['y']) + '）'
                        if claim['target']['curve_display']['source_unit_verified']:
                            row['观测值（原值）'] = displayed
                        else:
                            assert displayed in shown
                            assert '按参数假设的呈现示例（非观测源单位，原值和单位未知保持）' in shown
                    assert has_record(shown, row)
            elif path == ['fits']:
                for ordinal, fit in enumerate(value, 1):
                    assert has_record(shown, {labels.get(k, k): v for k, v in fit.items() if not isinstance(v, (dict, list))})
                    marker = '第 ' + str(ordinal) + ' 项（' + fit['family'] + '）'
                    assert marker in shown
                    subsection = shown.split(marker, 1)[1]
                    if ordinal < len(value):
                        subsection = subsection.split('第 ' + str(ordinal + 1) + ' 项（', 1)[0]
                    for key, number in fit['parameters'].items():
                        assert has_number(subsection, key, number)
                    for point, (prediction, residual) in enumerate(zip(fit['predicted'], fit['residuals']), 1):
                        assert has_record(subsection, {'点序': point, '拟合值': prediction, '残差': residual})
            elif path == ['sensitivity']:
                for point in value['points']:
                    assert has_record(shown, dict(zip(['日龄', '普通均值（原值）', '人数加权均值（原值）', '绝对差（原值）'], [point[k] for k in ['x', 'ordinary_mean', 'weighted_mean', 'absolute_difference']])))
                assert has_number(shown, '最大绝对口径敏感性差', value['max_absolute_difference'])
                assert json.dumps(value['max_difference_x'], ensure_ascii=False) in visible_text(shown)
            elif type(value) in {int, float}:
                assert has_numeric_literal(shown, value)
        visible.append(dict(id=claim['id'], path=path, spans=spans))
    assert model is not auxiliary and active_loop.client is model and (active_loop.auxiliary_llm_client is auxiliary)
    assert answer['audit_status'] == 'reviewed' and auxiliary.audit_calls == 1 and (model.audit_calls == 0)
    assert any((m.get('answer_ref') == msg['answer_ref'] and m.get('content') == answer['body'] for m in refreshed['messages']))
    answer_bytes = (cfg.sessions_resolved / sid / msg['answer_ref']['path']).read_bytes()
    assert 'sha256:' + hashlib.sha256(answer_bytes).hexdigest() == msg['answer_ref']['sha256'] and json.loads(answer_bytes) == answer
    assert 'sha256:' + hashlib.sha256(answer['body'].encode()).hexdigest() == answer['content_sha256'] == msg['answer_sha256']
    cold = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app.config['agent_manager'] = cold
    with app.test_client() as http:
        reloaded = http.get('/api/sessions/' + sid).get_json()
    assert any((m.get('answer_ref') == msg['answer_ref'] and m.get('content') == body for m in reloaded['messages']))
    (tmp_path / 'curve-http-cold-complete.json').write_text(json.dumps(dict(case=case, answer=answer, reloaded=reloaded, answer_ref=msg['answer_ref']), ensure_ascii=False, indent=2), encoding='utf-8')


@pytest.mark.parametrize('interface',['candidate'])
@pytest.mark.parametrize('mixed',[False,True])
def test_f2_sensitivity_window_dependency_is_host_proved_across_entrypoints(engine,tmp_path,interface,mixed):
    from data_agent.agent.confirmation.runtime import build_direct_question_candidate,bind_confirmation_candidate
    loop,cfg=engine;source=_retention_source();frame=pd.read_excel(source)
    path=cfg.workspace_resolved/'inbox'/'f2.csv';path.parent.mkdir(parents=True,exist_ok=True);frame.to_csv(path,index=False)
    execute(loop,'load_data',{'source':'f2.csv','name':'f2'})
    columns=[c for c in frame if c.endswith('天后')]
    scope={'datasets':['f2'],'metrics':columns,'parameters':{'zero_values':'exclude','curve_weight_col':'日新增','curve_compare_weights':True,'curve_output':'sensitivity'}}
    specs=[{'kind':'table','scope':scope}]
    if mixed:specs.append({'kind':'table','scope':{'datasets':['f2'],'metrics':['日新增'],'parameters':{'comparison_date_col':'日期','comparison_output':'comparison'}}})
    text='比较普通和日新增加权聚合留存的全部十日龄敏感性。'+('同时比较两个尚未选定时段的日新增。' if mixed else '')
    request(loop,text,specs)
    candidate=build_direct_question_candidate(session_id=loop.session_id,turn_id='runtime_turn',message_version=0,request={'question':'请选择时间窗口','confirmation_type':'time_window','answer_mode':'single_select','options':[{'label':'7天','value':'7'}]})
    bound=bind_confirmation_candidate(candidate,context=loop.context,scope=loop.context.workspace_scope,request_id='kernel_window')
    result=dict(bound.resolution_params);blocked=not bool(result.get('host_nonblocking_reason'))
    (tmp_path/'f2-window-boundary.json').write_text(json.dumps({'interface':interface,'mixed':mixed,'result':result,'blocked':blocked,'Provider':0},ensure_ascii=False,indent=2),encoding='utf-8')
    assert blocked is mixed


def _i10_input():
    columns=["D"+str(i) for i in range(1,8)]
    frame=pd.DataFrame({c:[v,v/2] for c,v in zip(columns,[.8,.6,.4,.3,.2,.15,.1])})
    specs=[{"kind":kind,"scope":{"datasets":["retention"],"metrics":columns,"parameters":{"zero_values":"keep"}}} for kind in ["series","fit"]]
    specs.append({"kind":"table","scope":{"datasets":["retention"],"parameters":{"cohort_user_col":"user_id","cohort_time_col":"event_time","cohort_event_col":"","cohort_output":"cohorts"}}})
    return frame,columns,specs


@pytest.mark.parametrize("route",["direct","registry","automatic"])
def test_original_i10_mixed_retention_cross_interfaces(engine,tmp_path,route):
    from tests.test_trusted_publication_runtime import draft
    from data_agent.tools.eda import cohort_analysis
    loop,_=engine;frame,columns,specs=_i10_input();_joint_trust_original(loop,"retention",frame)
    request(loop,"同时拟合聚合留存曲线和计算个人留存；未提供用户ID及事件时间，不能把聚合拟合宣称为个人留存。",specs)
    args={"name":"retention","series_columns":",".join(columns),"zero_values":"keep"}
    _,curve=native_tool_receipt(loop,route,"curve_fitting",args)
    cohort_args={"name":"retention","user_col":"user_id","time_col":"event_time"}
    rid,cohort=native_tool_receipt(loop,route,"cohort_analysis",cohort_args)
    assert {'user_id','event_time'}.isdisjoint(frame.columns)
    assert not rid and cohort['code']=='column_missing' and cohort['phase']=='execution'
    assert cohort['path']==['user_col'] and 'user_id, event_time' in cohort['error']
    snapshot=component_snapshot(loop);host=snapshot.as_dict();body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []))
    (tmp_path/"i10-cross.json").write_text(json.dumps({"route":route,"curve":curve,"cohort":cohort,"host":host,"body":body,"error":error,"Provider":0},ensure_ascii=False,indent=2),encoding="utf-8")
    assert [point["y"] for point in curve["points"]]==pytest.approx([.6,.45,.3,.225,.15,.1125,.075])
    req=host["requirements"][0];owned=[c for c in host["claims"] if c["id"] in req["claim_ids"]]
    assert owned and all(c["basis_refs"][0]["tool_name"]=="curve_fitting" for c in owned)
    assert req["gap"] and not any(c["basis_refs"][0]["tool_name"]=="cohort_analysis" for c in host["claims"])
    assert "user_id" in body or "个人留存" in body


def test_original_i10_normal_actual_aggregate_fit_and_personal_gap_same_answer(engine,tmp_path):
    from tests.test_trusted_publication_runtime import _NativeProductModel
    frame,columns,specs=_i10_input();content="加载附件将其命名为retention；同时拟合全部D1至D7聚合留存曲线并计算个人留存，零值明确保留；没有用户ID或事件时间时个人留存保持缺口。"
    model=_NativeProductModel(content,"retention","cohort_analysis",{"name":"retention","user_col":"user_id","time_col":"event_time"},specs,[("curve_fitting",{"name":"retention","series_columns":",".join(columns),"zero_values":"keep"})],expected_result_available=False,terminal_content=[{"purpose":"limitation","text":"个人留存缺少用户ID与事件时间，仍未完成；聚合拟合不能代替。"}])
    loop,answer=_joint_http_answer(engine,tmp_path,model,["retention"],[frame],"original_i10_mixed")
    assert answer["requirement_outcomes"][0]["status"]=="partial"
    req=answer["source_snapshot"]["requirements"][0];owned=[c for c in answer["source_snapshot"]["claims"] if c["id"] in req.get("context_claim_ids",req["claim_ids"])]
    assert owned and all(c["basis_refs"][0]["tool_name"]=="curve_fitting" for c in owned)
    assert "个人留存" in answer["body"] and [n for n in model.calls if n not in {"tool_search","load_data"}]==["curve_fitting","cohort_analysis"]
    receipt,=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='curve_fitting']
    dispatch,_=verified_dispatch_original(loop,receipt)
    assert dispatch['method_parameters']['series_columns']==','.join(columns)


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['zero_rows','no_numeric','selected_no_numeric'])
def test_correlation_named_empty_numeric_branches_return_error_without_matrix(engine,tmp_path,route,case):
    loop,_=engine;frame=pd.DataFrame({'x':pd.Series(dtype=float)}) if case=='zero_rows' else pd.DataFrame({'category':['a','b']}) if case=='no_numeric' else pd.DataFrame({'x':[1,2],'category':['a','b']})
    persist_original_data(loop,'corr_empty',frame);args={'name':'corr_empty','columns':'category' if case=='selected_no_numeric' else ''}
    native_operation_request(loop,'仅分析corr_empty当前指定数值列的相关；无数值列时准确拒绝，不制造矩阵。',['correlation_analysis'])
    _,call=native_tool_receipt(loop,route,'correlation_analysis',args,result_kind='native')
    text=call if isinstance(call,str) else call.summary
    (tmp_path/'correlation-empty.json').write_text(json.dumps(dict(case=case,route=route,text=text,Provider=0),ensure_ascii=False),encoding='utf-8')
    error=text if route=='direct' else json.loads(text)['error']
    assert error=='Error: 没有可分析的数值列' and 'correlation_matrix' not in text
    if route=='registry':assert json.loads(text)['error_type']=='tool_execution_error'


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('method',['pearson','spearman','kendall'])
def test_correlation_named_all_pairs_and_strength_boundaries_use_independent_oracle(engine,tmp_path,route,method):
    import math
    from tests.support.native_method_cases import _correlation_oracle
    loop,_=engine;x=[-3.,-2.,-1.,1.,2.,3.];z=[1.,-1.,0.,0.,-1.,1.];xn=math.sqrt(sum(v*v for v in x));zn=2.
    frame=pd.DataFrame({'x':x,**{str(r):[r*a/xn+math.sqrt(1-r*r)*b/zn for a,b in zip(x,z)] for r in [.3,.3001,.5,.5001,.7,.7001,-.7,-.7001,.2]},'constant':[7.]*6})
    persist_original_data(loop,'corr_thresholds',frame);args={'name':'corr_thresholds','method':method}
    native_operation_request(loop,'计算corr_thresholds所有原数值列的'+method+'相关，保原.3/.5/.7强度边界及常量未知，不按阈值改数。',['correlation_analysis'])
    receipt,call=native_tool_receipt(loop,route,'correlation_analysis',args,result_kind='native');assert receipt
    result=json.loads(call if isinstance(call,str) else call.summary)
    expected=[];names=list(frame)
    for i,a in enumerate(names):
        for b in names[i+1:]:
            value=_correlation_oracle(frame[a],frame[b],method)
            if value is not None and abs(value)>.3:expected.append(dict(var1=a,var2=b,correlation=value,strength='strong' if abs(value)>.7 else 'moderate' if abs(value)>.5 else 'weak'))
    (tmp_path/'correlation-thresholds.json').write_text(json.dumps(dict(method=method,route=route,result=result,expected=expected,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert result['high_correlations']==expected
    assert {row['strength'] for row in expected} >= ({'strong','moderate','weak'} if method=='pearson' else {'strong'})
    if method=='pearson':
        by_pair={(v['var1'],v['var2']):v for v in expected}
        assert ('x','.3') not in by_pair and ('x','0.3') not in by_pair
        assert by_pair['x','0.3001']['strength']=='weak' and by_pair['x','0.5']['strength']=='weak'
        assert by_pair['x','0.5001']['strength']=='moderate' and by_pair['x','0.7']['strength']=='moderate'
        assert by_pair['x','0.7001']['strength']=='strong' and by_pair['x','-0.7001']['correlation']==-.7001
