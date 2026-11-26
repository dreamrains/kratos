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
from tests.support.native_publication_cases import _s1_register, _save_native_case_observation, declared_product_ids, declared_delivery_gaps
from tests.support.rendered_text import has_number, visible_text
from tests.test_trusted_publication_semantics import engine, execute


def test_original_year_window_keeps_all_current_curve_observations(engine):
    # VP-C05 / CP-AC11: a valid long window cannot fail because a host
    # requirement accidentally inherits the model's 128-reference limit.
    from tests.support.synthesis_publication import _curve_actual
    from data_agent.agent.publication.service import PublicationService
    loop,_,rid,result=_curve_actual(engine,days=365,scenarios=False)
    initial=component_snapshot(loop)
    scalar_ids=[c['id'] for c in initial.as_dict()['claims']
                if len(c['basis_refs'][0]['result_path'])==3 and c['basis_refs'][0]['result_path'][0]=='points']
    # Explicit rootless component capacity: 365 host-owned required references.
    # The model's authored-part limit does not limit this host binding.
    from data_agent.agent.publication.snapshots import freeze_host_snapshot
    mechanical = initial.as_dict()
    mechanical.pop('schema', None)
    original_requirement = mechanical['requirements'][0]
    requirement = {key:original_requirement[key] for key in ('id','text','source_turn','source_request','withdrawn')}
    requirement.update(request_root=False,claim_ids=scalar_ids,artifact_ids=[],open_purposes=[],gap=None)
    mechanical['requirements']=[requirement]
    host=freeze_host_snapshot(**mechanical)
    points=[c for c in host.as_dict()['claims'] if len(c['basis_refs'][0]['result_path'])==3 and c['basis_refs'][0]['result_path'][0]=='points']
    assert len(points)==365 and [c['value'] for c in points]==[p['y'] for p in result['points']]
    assert points[-1]['value']==round(.5*365**(-.4),4)
    assert len(host.as_dict()['requirements'][0]['claim_ids'])==365>128
    answer=compose_component(PublicationService(host),sections=[]).as_dict()
    assert answer['source_snapshot']['claims']==host.as_dict()['claims']
    assert {t['ref'] for t in answer['render_trace'] if t['kind']=='claim'}==set(host.as_dict()['requirements'][0]['claim_ids'])
    assert answer['source_snapshot']['claims']==host.as_dict()['claims']
    from data_agent.config import get_config
    cfg=get_config()

    import hashlib
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    raw=(cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']).read_bytes()
    assert json.loads(raw)==result and 'sha256:'+hashlib.sha256(raw).hexdigest()==receipt['detail_ref']['sha256']
    assert result['effective_n']==365 and len(result['points'])==365
    assert [p['x'] for p in result['points']]==list(range(1,366))
    assert [p['y'] for p in result['points']]==[round(.5*day**(-.4),4) for day in range(1,366)]
    for point in points:
        proof,=point['basis_refs']
        assert proof['session_id']==loop.session_id and proof['receipt_id']==rid
        assert proof['result_sha256']==receipt['structured_result_sha256'] and proof['data_identities']==receipt['data_identities']
        assert point['target']['tool']=='curve_fitting' and point['target']['parameters']==registry.get(point['target']['tool']).effective_arguments(receipt['arguments'])
        traces=[t for t in answer['render_trace'] if t['kind']=='claim' and t['ref']==point['id'] and t['disposition']=='accepted']
        assert traces
        assert all(answer['body'][t['start']:t['end']]==span_text(answer, t) and span_text(answer, t) for t in traces)
    from pathlib import Path
    import os
    evidence=Path(os.environ['DATA_AGENT_S3_ASK_EVIDENCE'])
    (evidence/'curve_year365_complete.json').write_text(json.dumps(dict(session_id=loop.session_id,receipt=receipt,result=result,host=host.as_dict(),answer=answer,raw_sha256=hashlib.sha256(raw).hexdigest(),scope='original rootless 365 required scalar capacity/proofs/PublicationService component only; no canonical prompt/commit/HTTP'),ensure_ascii=False,indent=2),encoding='utf-8')


def test_original_year_window_normal_request_preserves_every_current_quantity(engine,tmp_path,monkeypatch):
    from copy import deepcopy
    import hashlib
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_references import expand_reference_tables
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from tests.support.publication_runtime import _NativeProductModel, published_refs
    from tests.support.review_observation import observed_turn
    from tests.support.slice3_publication import _joint_trust_original

    loop,cfg=engine;name='渠道 A'
    original='解释 '+name+' D1 至 D365 的原观测及 D30 边界'
    frame=pd.DataFrame({'day':range(1,366),'retention':[round(.5*day**(-.4),4) for day in range(1,366)]})
    _joint_trust_original(loop,name,frame)
    loop.context.workspace.persist_dataset(loop.session_id,name)
    loop.context.workspace.save_meta(loop.session_id)
    args={'name':name,'x_col':'day','y_col':'retention'}
    specs=[{'kind':k,'scope':{'datasets':[name],**({'quantity':'value'} if k=='measurement' else {})}}
           for k in ('series','fit','measurement')]
    class OriginalYear(_NativeProductModel):
        def chat(self,messages,system='',**kwargs):
            response=super().chat(messages,system=system,**kwargs)
            if any(c.name=='submit_answer' for c in response.tool_calls):
                self.terminal_view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
            return response
    model=OriginalYear(original,name,'curve_fitting',deepcopy(args),specs,
        preparatory_calls=[('start_analysis',{'datasets':[name]})],
        product_filters=[{'kind':'claim','tool':'curve_fitting','dataset':name,'product_kind':'series'}],
        terminal_content=[{'purpose':'interpretation','text':'完整保留当前观测；拟合仅描述这些观测，样本外预测尚未验证。'}])
    loop.client=loop.auxiliary_llm_client=model
    from data_agent.agent.publication import runtime
    original_share=runtime._share_slot_claim_metadata
    def observe_context(context):
        shared=original_share(context)
        (tmp_path/'year365-precompact-model-context.json').write_text(json.dumps(context,ensure_ascii=False),encoding='utf8')
        (tmp_path/'year365-model-context-sizes.json').write_text(json.dumps({
            key:{'bytes':len(json.dumps(value,ensure_ascii=False).encode('utf8')),
                 'members':len(value) if isinstance(value,(list,dict)) else None}
            for key,value in context.items()},ensure_ascii=False,indent=2),encoding='utf8')
        return shared
    monkeypatch.setattr(runtime,'_share_slot_claim_metadata',observe_context)
    response=observed_turn(loop,original)
    assert [n for n in model.calls if n!='tool_search']==['start_analysis','curve_fitting']
    assert len(model.authorization_requests)==len(model.audit_requests)==1
    saved=load_session(loop.session_id)
    message=next(m for m in reversed(saved['messages']) if m.get('answer_ref'))
    answer=read_answer(loop.session_id,message['answer_ref'])
    assert answer['body']==message['content']==response.content and answer['audit_status']=='reviewed'
    root,=[r for r in answer['source_snapshot']['requirements'] if r.get('request_root')]
    assert root['source_request']==original
    assert not answer['issues'] and answer['requirement_outcomes']==[
        {'requirement_id':root['id'],'source_turn':root['source_turn'],'status':'answered','reason':''}]
    receipt,=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='curve_fitting']
    assert receipt['arguments']==args and receipt['required_delivery_ids']
    raw=(cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']).read_bytes()
    result=json.loads(raw)
    assert 'sha256:'+hashlib.sha256(raw).hexdigest()==receipt['detail_ref']['sha256']
    expected=[round(.5*day**(-.4),4) for day in range(1,366)]
    assert result['effective_n']==365 and [p['x'] for p in result['points']]==list(range(1,366))
    assert [p['y'] for p in result['points']]==expected and 'scenarios' not in result
    public=published_refs(answer,'claim')
    series,=[c for c in answer['source_snapshot']['claims'] if c['id'] in public
             and c['basis_refs'][0]['receipt_id']==receipt['id'] and c['basis_refs'][0]['result_path']==['points']]
    assert series['value']==result['points'] and series['unit'] is None
    method=series['target']['curve_observation']
    assert method['observed_x_range']==[1.,365.] and method['effective_n']==365
    assert method['configuration']['mode']=='long_columns' and method['value_fields']==['retention'] and method['coordinate_fields']==['day']
    scalars={c['basis_refs'][0]['result_path'][1]:c for c in answer['source_snapshot']['claims']
             if c['basis_refs'][0]['receipt_id']==receipt['id'] and len(c['basis_refs'][0]['result_path'])==3
             and c['basis_refs'][0]['result_path'][0]=='points'}
    refs=expand_reference_tables(model.terminal_view)
    from data_agent.agent.publication.renderer import expand_presentation_slots
    before=json.loads((tmp_path/'year365-precompact-model-context.json').read_text('utf8'))
    assert expand_presentation_slots(model.terminal_view)==before['presentation_slots']
    assert len({row['slot'] for row in before['presentation_slots']})==len(before['presentation_slots'])
    for slot,original_ref in before['answer_references'].items():
        restored=deepcopy(refs[slot])
        if 'role_ref' in restored:restored['producer_role']=model.terminal_view['reference_roles'][restored.pop('role_ref')]
        assert restored==original_ref
    offered={r['path'][0]:r for r in refs.values() if r['kind']=='quantity'
             and r.get('claim_id')==series['id'] and len(r.get('path',()))==2 and r['path'][1]=='y'}
    assert set(offered)==set(scalars)==set(range(365))
    for index in range(365):
        point=scalars[index];proof,=point['basis_refs'];row=offered[index]
        assert proof['result_path']==['points',index,'y']
        assert proof['session_id']==loop.session_id and proof['receipt_id']==receipt['id']
        assert proof['result_sha256']==receipt['structured_result_sha256'] and proof['data_identities']==receipt['data_identities']
        assert point['value']==row['value']==expected[index] and row.get('unit')==point['unit'] is None
        assert row['coordinate']['x']==result['points'][index]['x']==index+1
        assert point['target']['parameters']==registry.get(point['target']['tool']).effective_arguments(args)
    traces=[t for t in answer['render_trace'] if t['kind']=='claim' and t['ref']==series['id'] and t['disposition']=='accepted']
    assert traces and all(answer['body'][t['start']:t['end']]==span_text(answer, t) for t in traces)
    assert all(['target','curve_observation','observed_x_range'] in t['product_detail_paths']
        and ['target','curve_observation','effective_n'] in t['product_detail_paths'] for t in traces)
    from tests.support.rendered_text import has_record
    assert all(any(has_record(span_text(answer, t),{'x（原值）':i+1,'观测值（原值）':expected[i]}) for t in traces) for i in range(365))
    aa_path=cfg.sessions_resolved/loop.session_id/message['answer_ref']['path'];aa_raw=aa_path.read_bytes()
    exported=export_assistant_reply(loop.session_id,answer['body'],'md',reply_id=message['reply_id'])
    assert exported['status']=='exported'
    markdown=cfg.sessions_resolved/loop.session_id/'reports'/exported['artifact_path'].split('/')[-1]
    assert answer['body'].replace('\r\n','\n') in markdown.read_text('utf-8').replace('\r\n','\n')
    app=create_app();app.config['agent_manager']=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    with app.test_client() as http:cold=http.get('/api/sessions/'+loop.session_id).get_json()
    assert any(m.get('answer_ref')==message['answer_ref'] and m['content']==answer['body'] for m in cold['messages'])
    with use_agent_context(loop.context):assert read_answer(loop.session_id,message['answer_ref'])==answer
    assert aa_path.read_bytes()==aa_raw and 'sha256:'+hashlib.sha256(aa_raw).hexdigest()==message['answer_ref']['sha256']
    (tmp_path/'original-year365-normal.json').write_text(json.dumps(dict(original=original,receipt=receipt,result=result,
        answer=answer,terminal_view=model.terminal_view,quantity_refs=offered,cold=cold,export=exported,
        authorization_requests=model.authorization_requests,review_requests=model.audit_requests,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize("method",["simple","prophet"])
def test_s1_forecast_rejects_retired_algorithm_aliases(engine,method):
    loop,_=engine
    result=native_method_result(loop, "forecast",{"name":"orders","target_col":"amount","date_col":"day","periods":3,"method":method})
    assert result.data and result.data['error_type']=='invalid_tool_arguments',result
    assert result.data['phase']=='admission' and result.data['path']==['method']
    assert not [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='forecast']


@pytest.mark.parametrize("args",[{"date_col":"missing"},{"value_col":"missing"},{"value_col":"amount","target_col":"other"}])
def test_time_series_explicit_column_identity_and_alias_conflict_refuse(engine,args):
    from data_agent.tools.eda import analyze_time_series
    loop,_=engine;frame=_time_series_frame();frame["other"]=2.;persist_original_data(loop, "orders",frame)
    kw=_time_series_args();kw.update(args);r=native_method_call(loop, 'analyze_time_series', **kw)
    assert isinstance(r,str) and r.startswith("Error:"),r


def test_time_series_bad_numeric_is_explicit_error_without_silent_filter(engine):
    from data_agent.tools.eda import analyze_time_series
    loop,_=engine;frame=_time_series_frame();frame["amount"]=frame.amount.astype(object);frame.loc[0,"amount"]="bad";persist_original_data(loop, "orders",frame)
    r=native_method_call(loop, 'analyze_time_series', **_time_series_args());assert r.startswith("Error:"),r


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
    assert bool(declared_delivery_gaps(loop))==bool(fault),row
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
    assert bool(declared_delivery_gaps(loop))==bool(fault),snap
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
    assert bool(declared_delivery_gaps(loop))==bool(fault),row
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
    from data_agent.agent.publication.deliveries import project_deliveries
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
    _,projected=project_deliveries(loop.context.analysis_state.answer_requirements,products[0],products[1],effects=products[4],product_gaps=products[2])
    need=declaration['deliveries'][0]
    actual=projected[need['id']]
    snapshot=component_snapshot(loop);host=snapshot.as_dict()
    assert set(actual['claim_ids']) == declared_product_ids(host)
    rows,projection=project_deliveries(loop.context.analysis_state.answer_requirements,host['claims'],host['artifacts'],effects=host['effects'])
    view=model_publication_context(host,loop.context.analysis_state,host['requirements'][0],rows=rows,projection=projection,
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
    expected_status="partial" if output=="comparison" else "answered"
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
    assert not declared_delivery_gaps(loop),row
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
