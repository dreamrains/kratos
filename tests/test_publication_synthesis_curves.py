"""Verified retention curve claims, original unit evidence, and bound chart rendering."""
from tests.support.rendered_text import span_text
from data_agent.tools.registry import registry
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_tool_receipt
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot
from data_agent.agent.publication import runtime as _publication_owner

import json

import pytest

from data_agent.agent.publication.service import PublicationService
from tests.support.synthesis_publication import _claim_override, _curve_actual, _host_answer
from tests.test_trusted_publication_runtime import draft as _v2_draft, request as _v2_request
from tests.test_trusted_publication_semantics import engine, execute as _v2_execute


def test_three_point_limited_curve_does_not_require_m02_fit_binding(engine):
    import pandas as pd
    loop,cfg=engine
    persist_original_data(loop,"three",pd.DataFrame({"x":[1,2,3],"value":[10,20,20]}))
    _v2_request(loop,"观察当前三点",{'kind': 'series', 'scope': {'datasets': ['three']}})
    rid,result=_v2_execute(loop,"curve_fitting",{"name":"three","x_col":"x","y_col":"value"})
    assert result["fits"]==[] and result["reason_code"]=="insufficient_points" and result["effective_n"]==3
    host=component_snapshot(loop);body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(_v2_draft(host)).get('sections', []));assert error is None
    assert all(str(v) in body for v in (10,20)) and "不支持外推或因果" in body
    assert not any(c["value"] for c in host.as_dict()["claims"] if c["basis_refs"][0]["result_path"]==["fits"])

    import hashlib
    from tests.support.rendered_text import table_rows
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    raw=(cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']).read_bytes()
    assert json.loads(raw)==result and 'sha256:'+hashlib.sha256(raw).hexdigest()==receipt['detail_ref']['sha256']
    points=next(c for c in host.as_dict()['claims'] if c['basis_refs'][0]['receipt_id']==rid and c['basis_refs'][0]['result_path']==['points'])
    assert points['value']==result['points'] and [p['x'] for p in points['value']]==[1.,2.,3.]
    assert [p['y'] for p in points['value']]==[10.,20.,20.]
    assert points['target']['tool']=='curve_fitting' and points['target']['parameters']==registry.get(points['target']['tool']).effective_arguments(receipt['arguments'])
    proof,=points['basis_refs']
    assert proof['session_id']==loop.session_id and proof['result_sha256']==receipt['structured_result_sha256']
    assert proof['data_identities']==receipt['data_identities']
    answer=loop._accepted_answer
    traces=[t for t in answer['render_trace'] if t['kind']=='claim' and t['ref']==points['id'] and t['disposition']=='accepted']
    assert traces
    for trace in traces:
        shown=body[trace['start']:trace['end']]
        assert shown==span_text(answer, trace) and shown
        cells=[cell for table in table_rows(shown) for row in table for cell in row]
        assert all(('未知' if value is None else str(value)) in cells for point in points['value'] for value in point.values())

    from pathlib import Path
    import os
    evidence=Path(os.environ.get('DATA_AGENT_S3_ASK_EVIDENCE',str(cfg.sessions_resolved.parent/'curve_evidence')))
    evidence.mkdir(parents=True,exist_ok=True)
    (evidence/'curve_three_points_complete.json').write_text(json.dumps(dict(session_id=loop.session_id,receipt=receipt,result=result,host=host.as_dict(),answer=answer,body=body,raw_sha256=hashlib.sha256(raw).hexdigest(),scope='original snapshot/publish component only; no added commit/read or HTTP'),ensure_ascii=False,indent=2),encoding='utf-8')


def test_m02_host_claims_preserve_raw_observation_and_unknown_d30(engine):
    loop,_,rid,result=_curve_actual(engine)
    host=component_snapshot(loop);answer=_host_answer(host)
    point=next(c for c in host.as_dict()['claims'] if c['basis_refs'][0]['result_path']==['points',6,'y'])
    assert point['value']==result['points'][6]['y']==.2296 and point['unit'] is None
    assert '0.2296%' not in answer['body'] and '未来真实值未知' in answer['body']
    assert all(r['status']=='unvalidated' and r['validation']=='none' for r in result['scenarios'])
    assert {f['family'] for f in result['fits']}=={'power','exponential','logarithmic'}


def test_m02_registered_result_bound_chart_survives_host_rendering(engine,monkeypatch,tmp_path):
    import hashlib,re
    import plotly.graph_objects as go
    def no_png(*args,**kwargs):raise RuntimeError('controlled static renderer unavailable; actual HTML retained')
    monkeypatch.setattr(go.Figure,'to_image',no_png)
    loop,cfg,rid,result=_curve_actual(engine)
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    from tests.test_evidence_receipts import _payload
    evidence=_payload(tool_calls=['curve_fitting'])
    evidence.update(id='ev_current_curve',dataset='渠道 A',claim='当前七个观测点的描述性拟合',result_summary='D7原值.2296，未来真实值未知',sample_size=7,time_scope='D1-D7')
    note_receipt,recorded=native_tool_receipt(loop,"registry","record_evidence_record",{"record_json":evidence})
    assert note_receipt,recorded
    assert recorded.get('evidence_id')=='ev_current_curve',recorded
    _v2_request(loop,'打开 D1-D7 curve',{'kind': 'chart', 'scope': {'datasets': ['渠道 A']}})
    _,chart=_v2_execute(loop,'create_chart',{'chart_type':'line','data':'渠道 A','x_col':'x','y_col':'actual','purpose':'evidence','evidence_ids':'ev_current_curve','result_ref':receipt['detail_ref']['path'],'title':'D1-D7 curve'})
    host=component_snapshot(loop);answer=_host_answer(host)
    assert host.as_dict()['artifacts'] and answer['artifact_refs']
    artifact=answer['artifact_refs'][0]
    assert artifact['path'] in answer['body'] and 'D1-D7 curve' in answer['body']
    original_chart_result=chart
    chart=cfg.sessions_resolved/loop.session_id/artifact['path'];html_raw=chart.read_bytes();metadata_raw=chart.with_suffix('.json').read_bytes();metadata=json.loads(metadata_raw)
    source_raw=(cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']).read_bytes()
    assert 'sha256:'+hashlib.sha256(source_raw).hexdigest()==receipt['detail_ref']['sha256'] and json.loads(source_raw)==result
    assert receipt['arguments']=={'name':'渠道 A','x_col':'day','y_col':'retention','scenario_points':[30]}
    assert result['parameters']['zero_values']=='exclude' and result['zero_value_semantics']=='unknown'
    assert [p['x'] for p in result['points']]==list(range(1,8)) and [p['y'] for p in result['points']]==[round(.5*day**(-.4),4) for day in range(1,8)]
    assert result['points'][-1]['y']==.2296 and len(result['chart_data'])==7
    for index,row in enumerate(result['chart_data']):
        assert row['x']==result['points'][index]['x'] and row['actual']==result['points'][index]['y']
        assert all(row[fit['family']+'_fit']==fit['predicted'][index] for fit in result['fits'])
    assert metadata['source_kind']=='result_ref' and metadata['dataset']=='渠道 A'
    assert metadata['result_binding']['receipt_id']==rid and metadata['result_binding']['result_ref']==receipt['detail_ref']['path']
    assert metadata['result_binding']['result_sha256']==receipt['structured_result_sha256'] and metadata['result_binding']['data_identities']==receipt['data_identities']
    assert artifact['sha256']=='sha256:'+hashlib.sha256(html_raw).hexdigest()
    assert len(metadata['figure']['data'])==1 and metadata['figure']['data'][0]['name']=='actual'
    from tests.support.chart_publication import _chart_aggregation_values
    assert metadata['figure']['data'][0]['x']==[p['x'] for p in result['chart_data']]
    assert _chart_aggregation_values(metadata['figure']['data'][0]['y'])==[p['actual'] for p in result['chart_data']]
    match=re.search(r'Plotly\.newPlot\s*\(\s*"[^"]+"\s*,\s*',html_raw.decode('utf-8'));assert match
    html_data,_=json.JSONDecoder().raw_decode(html_raw.decode('utf-8')[match.end():]);assert html_data==metadata['figure']['data']
    spans=[t for t in answer['render_trace'] if t['kind']=='artifact' and t['ref']==artifact['id'] and t['disposition']=='accepted']
    assert spans and all(answer['body'][t['start']:t['end']]==span_text(answer, t) and chart.name in span_text(answer, t) for t in spans)
    assert metadata['static_image']['status']=='failed' and metadata['static_image']['attempts']==1 and metadata['static_image']['exception_type']=='RuntimeError'
    before={'source_receipt':receipt,'source_result':result,'source_raw_sha256':hashlib.sha256(source_raw).hexdigest(),'chart_result':original_chart_result,'metadata':metadata,'metadata_sha256':hashlib.sha256(metadata_raw).hexdigest(),'html_sha256':hashlib.sha256(html_raw).hexdigest(),'html_hex':html_raw.hex(),'answer':answer,'host':host.as_dict(),'published_spans':spans,'scope':'component actual HTML and host publication before real HTML tamper; no HTTP/commit/browser/PNG'}
    (tmp_path/'curve-chart-host-before-tamper.json').write_text(json.dumps(before,ensure_ascii=False,indent=2),encoding='utf-8')
    (cfg.sessions_resolved/loop.session_id/artifact['path']).write_text('changed',encoding='utf-8')
    assert component_snapshot(loop).as_dict()['artifacts']==[]
    assert any(c['value']==.2296 for c in component_snapshot(loop).as_dict()['claims'])

    changed_raw=chart.read_bytes();assert changed_raw==b'changed' and changed_raw!=html_raw
    after=component_snapshot(loop).as_dict()
    source_after=(cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']).read_bytes()
    assert source_after==source_raw and not after['artifacts']
    retained=next(c for c in after['claims'] if c['basis_refs'][0]['receipt_id']==rid and c['basis_refs'][0]['result_path']==['points',6,'y'])
    assert retained['value']==.2296 and retained['basis_refs'][0]['result_sha256']==receipt['structured_result_sha256']
    (tmp_path/'curve-chart-host-complete.json').write_text(json.dumps(dict(before=before,changed_html_hex=changed_raw.hex(),changed_html_sha256=hashlib.sha256(changed_raw).hexdigest(),after=after,retained=retained,provider_calls=0,browser_visual='unassessed',static_png='controlled first failure'),ensure_ascii=False,indent=2),encoding='utf-8')


def test_host_keeps_current_curve_facts_when_other_receipts_fill_prompt_budget(engine):
    loop,_,rid,result=_curve_actual(engine)
    for index in range(7):
        _v2_execute(loop,'run_python',{'code':"df=get_dataset('渠道 A'); result={'context':"+repr([f'source {index} detail {item}' for item in range(20)])+"}",'purpose':f'background {index}','inputs':['渠道 A'],'outputs':[{'key':'context','kind':'table'}]})
    from tests.support.publication_runtime import kernel_request_frame
    kernel_request_frame(loop,[])
    host=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop);answer=_host_answer(host)
    assert any(c['basis_refs'][0]['receipt_id']==rid and c['value']==.2296 for c in host.as_dict()['claims'])
    assert answer['source_snapshot']['claims']==host.as_dict()['claims']
    prompt=_publication_owner.publication_prompt(loop)
    assert host.digest not in prompt and 'product_slots' in prompt
    from data_agent.llm.request_policy import resolve_request_budget
    from data_agent.config import get_config
    policy=resolve_request_budget(get_config().model_id,get_config(),get_config().max_tokens)
    assert policy.estimate([{'role':'system','content':prompt}])['tokens']<=policy.input_allowance
    assert len({p['receipt_id'] for c in host.as_dict()['claims'] for p in c['basis_refs']})==8


def test_m02_host_claims_require_real_unit_confirmation_and_current_binding(engine):
    loop,_,rid,result=_curve_actual(engine)
    host=component_snapshot(loop)
    for fields in ({'unit':'proportion'},{'unit_status':'confirmed'},{'value':22.96}):
        rejected=_claim_override(loop,host,**fields)
        assert rejected.code=='typed_terminal_schema'
    assert _claim_override(loop,host,snapshot_digest='sha256:stale').code=='typed_terminal_schema'
    from data_agent.agent.publication.contracts import PreparedDraft,ContractError
    with pytest.raises(ContractError) as refused:
        PublicationService(host).publish(PreparedDraft(_v2_draft(host),'sha256:stale'))
    assert refused.value.code=='stale_terminal_products'
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    receipt['arguments']['analysis_unit']='ratio'  # a self-reported argument is no durable confirmation
    changed=component_snapshot(loop).as_dict()
    assert all(c['unit'] is None for c in host.as_dict()['claims'])
    assert not any(p['receipt_id']==rid for c in changed['claims'] for p in c['basis_refs'])
    assert any(r.get('gap') is not None for r in changed['requirements'])


def test_m02_host_claims_keep_independent_curve_when_other_source_is_incomplete(engine):
    loop,cfg,a,ra=_curve_actual(engine,name='curve_a')
    first=list(loop.context.turn_requirement_ids)
    _,_,b,rb=_curve_actual(engine,name='curve_b')
    selected=first+list(loop.context.turn_requirement_ids)
    assert {c['scope']['dataset'] for c in component_snapshot(loop).as_dict()['claims']}=={'curve_b'}
    host=component_snapshot(loop,requirement_ids=selected)
    assert {c['scope']['dataset'] for c in host.as_dict()['claims']}=={'curve_a','curve_b'}
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==b)
    (cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']).write_text('corrupt',encoding='utf-8')
    changed=component_snapshot(loop,requirement_ids=selected);answer=_host_answer(changed)
    assert {c['scope']['dataset'] for c in changed.as_dict()['claims']}=={'curve_a'}
    assert answer['requirement_outcomes'][-1]['status']=='evidence_insufficient'
    assert changed.as_dict()['requirements'][-1]['claim_ids']==[]
    assert '0.2296' in answer['body']


def test_native_fit_ratio_does_not_grant_observation_or_parameter_scale(engine):
    import math
    from data_agent.agent.publication.answer_references import build_reference_catalog,compile_runs
    from data_agent.agent.publication.contracts import ContractError
    from tests.support.primary_text import exact_ref
    loop,_,_,raw=_curve_actual(engine)
    host=component_snapshot(loop);claims=host.as_dict()['claims']
    fit,=[c for c in claims if c['target'].get('business_product',{}).get('kind')=='fit']
    series,=[c for c in claims if c['target'].get('business_product',{}).get('kind')=='series']
    catalog=build_reference_catalog(claims);row=fit['value'][0]
    ys=[p['y'] for p in series['value']];average=math.fsum(ys)/len(ys)
    expected=round(1-math.fsum((y-p)**2 for y,p in zip(ys,row['predicted']))/math.fsum((y-average)**2 for y in ys),8)
    assert row['r_squared']==pytest.approx(expected,abs=1e-8)
    r2=exact_ref(catalog,fit['id'],[0,'r_squared'])
    assert compile_runs([{'ref':r2,'display':{'style':'percent','decimals':2}}],catalog)['text']==f'{expected*100:.2f}%'
    for cid,path in [(series['id'],[0,'y']),(fit['id'],[0,'parameters','a'])]:
        ref=exact_ref(catalog,cid,path)
        with pytest.raises(ContractError) as failure:
            compile_runs([{'ref':ref,'display':{'style':'percent','decimals':2}}],catalog)
        assert failure.value.code=='answer_reference_unit'
    assert series['unit'] is None and fit['unit'] is None
