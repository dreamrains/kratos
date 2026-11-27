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
    original_goals=list(loop.context.turn_requirement_ids)
    _v2_request(loop,'打开 D1-D7 curve',{'kind': 'chart', 'scope': {'datasets': ['渠道 A']}})
    loop.auxiliary_llm_client.review_titles.add('D1-D7 curve')
    _,chart=_v2_execute(loop,'create_chart',{'chart_type':'line','data':'渠道 A','x_col':'x','y_col':'actual','purpose':'evidence','evidence_ids':'ev_current_curve','result_ref':receipt['detail_ref']['path'],'title':'D1-D7 curve'})
    selected=original_goals+list(loop.context.turn_requirement_ids)
    host=component_snapshot(loop,requirement_ids=selected)
    body,error=component_candidate(loop,snapshot=host,sections=json.loads(_v2_draft(host))['sections']);assert error is None
    answer=loop._accepted_answer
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
    assert component_snapshot(loop,requirement_ids=selected).as_dict()['artifacts']==[]
    assert any(c['value']==.2296 for c in component_snapshot(loop,requirement_ids=selected).as_dict()['claims'])

    changed_raw=chart.read_bytes();assert changed_raw==b'changed' and changed_raw!=html_raw
    after=component_snapshot(loop,requirement_ids=selected).as_dict()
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
    from data_agent.agent.publication.facts import load_receipt_result
    with pytest.raises(ValueError) as original_guard:load_receipt_result(session_id=loop.session_id,receipt_id=rid)
    assert original_guard.value.code=='execution_parameter_binding'
    assert loop._publication_runtime.projection and all(row['gap'] is not None for row in loop._publication_runtime.projection.values())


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
    projection={}
    changed=component_snapshot(loop,requirement_ids=selected,observed_projection=projection)
    from tests.test_trusted_publication_pipeline import accept_all
    answer=_host_answer(changed,auditor=accept_all,delivery_projection=projection)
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


from tests.support.component_drafts import model_product_slots
from tests.support.execution_authorization import business_scope as scope
from tests.test_artifact_publication_contracts import _publish_scoped_chart_fixture
from tests.test_trusted_publication_semantics import engine as core_engine

@pytest.mark.parametrize('field_scope,selection', [('y_only', 'product'), ('xy', 'product'), ('complete_points', 'product'), ('y_only', 'inline'), ('xy', 'pair'), ('y_only', 'pair')])
def test_weighted_curve_outputs_do_not_inherit_all_private_input_fields(core_engine, monkeypatch, field_scope, selection):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.contracts import encode, digest
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from data_agent.agent.publication.answer_references import expand_reference_tables
    from data_agent.agent.publication.products import read_products, tool_display_projection
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    from data_agent.tools import curve_fitting as curve_owner
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_numeric_literal
    loop, cfg = core_engine
    weight, maturity = ('PRIVATE_WEIGHT_Alice', 'PRIVATE_MATURITY_Alice')
    frame = pd.DataFrame([{'day': day, 'retention': value if cohort == 0 else value / 2, weight: 100 if cohort == 0 else 300, maturity: 7} for day, value in enumerate([0.8, 0.64, 0.48, 0.32, 0.24, 0.2, 0.16], 1) for cohort in (0, 1)])
    persist_original_data(loop, 'orders', frame)
    original = 'Compute the actual weighted mature curve. Preserve the complete point table when permitted; otherwise deliver the permitted last y value and state the missing table. Keep excluded method fields private.'
    args = {'name': 'orders', 'x_col': 'day', 'y_col': 'retention', 'zero_values': 'keep', 'weight_col': weight, 'mature_through_col': maturity}
    root = native_operation_request(loop, original, ['curve_fitting'])
    declaration = {'kind': 'series', 'scope': {'datasets': ['orders'], 'metrics': ['retention'], 'parameters': {'zero_values': 'keep', 'curve_weight_col': weight, 'curve_mature_through_col': maturity}}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('description',))
    fields = ['retention'] if field_scope == 'y_only' else ['day', 'retention']
    if field_scope == 'complete_points':
        fields += [weight, maturity]
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': fields, 'row_scope': None, 'granularities': ['aggregate', 'metadata']}]
    author = authorize_existing_request(loop, permitted=['curve_fitting'], business_scope=permission, proposed=[ToolCall('weighted_curve_original', 'curve_fitting', args)])
    fits = []
    original_fit = curve_owner._fit

    def observed_fit(x, y, family):
        fits.append(family)
        return original_fit(x, y, family)
    monkeypatch.setattr(curve_owner, '_fit', observed_fit)
    rid, result = native_tool_receipt(loop, 'registry', 'curve_fitting', args)
    assert rid and result['points'][6]['y'] == pytest.approx(0.1) and (result['points'][6]['weight_sum'] == 400)
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    leaf = next((row for row in claims if row['basis_refs'][0]['result_path'] == ['points', 6, 'y']))
    whole = next((row for row in claims if row['basis_refs'][0]['result_path'] == ['points']))
    assert leaf['target']['output_scope']['fields'] == ['retention']
    assert set(whole['target']['output_scope']['fields']) == {'day', 'retention', weight, maturity}
    public = tool_display_projection(loop.context, receipt, {'summary': encode(result), 'data': result})
    if field_scope != 'complete_points':
        assert weight not in encode(public) and maturity not in encode(public)
    runtime.publication_prompt(loop)
    offered = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = offered
    view = json.loads(offered.view_json)
    leaf_slot, = [slot for slot, row in model_product_slots(view).items() if row['ref'] == leaf['id']]
    from copy import deepcopy
    from data_agent.agent.publication.snapshots import freeze_host_snapshot
    from data_agent.agent.publication.contracts import ContractError
    original_host = loop._publication_runtime.snapshot.as_dict()
    mechanical = deepcopy(original_host)
    assert freeze_host_snapshot(**mechanical).digest == loop._publication_runtime.snapshot.digest
    method = leaf['target']['curve_observation']
    assert method['effective_n'] == 7 and method['observed_x_range'] == [1.0, 7.0]
    assert method['configuration']['weight_col'] == weight and method['configuration']['mature_through_col'] == maturity
    assert method['configuration']['series_columns'] == [] and method['configuration']['mode'] == 'long_columns'
    assert method['configuration']['x_col'] == 'day' and method['configuration']['y_col'] == 'retention'
    assert method['label_fields'] == ['day'] and leaf['target']['curve_point']['n_observed'] == 2
    if field_scope == 'y_only' and selection == 'product':
        for fault in ('missing_method', 'wrong_owner', 'bool_config', 'point_count', 'x_range', 'extra_method', 'range_note'):
            broken = deepcopy(mechanical)
            target = next((row['target'] for row in broken['claims'] if row['id'] == leaf['id']))
            if fault == 'missing_method':
                target.pop('curve_observation')
            elif fault == 'wrong_owner':
                target['tool'] = 'describe_dataset'
            elif fault == 'bool_config':
                target['curve_observation']['configuration']['compare_weights'] = 1
            elif fault == 'point_count':
                target['curve_observation']['effective_n'] = True
            elif fault == 'x_range':
                target['curve_observation']['observed_x_range'] = [7.0, 1.0]
            elif fault == 'extra_method':
                target['curve_observation']['private_note'] = 'Alice'
            else:
                target['curve_observation']['range_limitation_index'] = 999
            with pytest.raises(ContractError):
                freeze_host_snapshot(**broken)
        for fault in ('missing', 'value', 'count', 'path', 'extra', 'target'):
            broken = deepcopy(mechanical)
            row = next((row for row in broken['claims'] if row['id'] == leaf['id']))
            if fault == 'missing':
                row['target'].pop('curve_point')
            elif fault == 'value':
                row['target']['curve_point']['y'] = 999
            elif fault == 'count':
                row['target']['curve_point']['n_observed'] = True
            elif fault == 'path':
                row['basis_refs'][0]['result_path'][1] = 7
            elif fault == 'extra':
                row['target']['curve_point']['unbound_note'] = 'Alice'
            else:
                row['target']['unbound_method_projection'] = {}
            with pytest.raises(ContractError) as refused:
                freeze_host_snapshot(**broken)
            assert refused.value.code in {'curve_point', 'invalid_fields'}
    assert loop._publication_runtime.snapshot.as_dict() == original_host
    assert any((row['ref'] == whole['id'] for row in model_product_slots(view).values())) == (field_scope == 'complete_points')
    reviewer = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    loop.auxiliary_llm_client = reviewer
    terminal = {'products': [leaf_slot], 'content': []}
    if selection == 'pair':
        second = next((row for row in claims if row['basis_refs'][0]['result_path'] == ['points', 5, 'y']))
        second_slot, = [slot for slot, row in model_product_slots(view).items() if row['ref'] == second['id']]
        terminal['products'].append(second_slot)
    if selection == 'inline':
        reference, = [slot for slot, row in expand_reference_tables(view).items() if row.get('claim_id') == leaf['id'] and row.get('path') == [] and (row['kind'] == 'quantity')]
        reviewer.review_texts = {'Selected curve value: 0.1.'}
        terminal = {'products': [], 'content': [{'purpose': 'interpretation', 'runs': [{'text': 'Selected curve value: '}, {'ref': reference, 'display': {'style': 'raw', 'decimals': 1}}, {'text': '.'}]}]}
    response = Response(tool_calls=[ToolCall('weighted_terminal', 'submit_answer', terminal)])
    response.request_frame = offered
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and has_numeric_literal(body, 0.1) and ('按显式人数列加权' in body)
    assert ('观测点 7' in body) == (field_scope != 'y_only')
    if field_scope != 'complete_points':
        assert weight not in body and maturity not in body and ('400' not in body)
    assert len(author.requests) == 1 and len(reviewer.audit_requests) <= 1
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    answer = read_answer(loop.session_id, reference)
    actual = accepted_product_detail_paths(answer, 'claim', leaf['id'])
    assert ['target', 'curve_point', 'n_observed'] in actual
    if field_scope != 'complete_points':
        assert '| 该点实际纳入观测数 | 2 |' in body
        assert ['target', 'curve_observation', 'effective_n'] not in actual
        assert ['target', 'curve_point', 'weight_sum'] not in actual
        assert '| 纳入坐标点数 |' not in body
    assert (['target', 'curve_point', 'weight_sum'] in actual) == (field_scope == 'complete_points')
    if selection == 'pair':
        for product in (leaf, second):
            actual_range = accepted_product_detail_paths(answer, 'claim', product['id'])
            assert (['target', 'curve_observation', 'observed_x_range'] in actual_range) == (field_scope == 'xy')
        assert ('实际观测 x 范围' in body) == (field_scope == 'xy')
        assert whole['id'] not in {row['ref'] for row in answer['render_trace'] if row['kind'] == 'claim' and row['disposition'] == 'accepted'}
    assert any((row['status'] == 'partial' for row in answer['requirement_outcomes'])) == (field_scope != 'complete_points')
    public, _ = build_view(answer, 'turn')
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    if selection == 'inline':
        assert '| 该点实际纳入观测数 | 2 |' in public['body']
    if field_scope != 'complete_points':
        assert weight not in encode(public) and maturity not in encode(public)
    if field_scope == 'y_only':
        visible = next((row for row in public['claims'] if row['id'] == leaf['id']))
        assert visible['label'] == '观测值'
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    content = answer['body']
    assert has_numeric_literal(content, 0.1, html=False)
    if field_scope != 'complete_points':
        assert weight not in content and maturity not in content
    assert path.read_bytes() == raw and digest(raw.decode('utf-8')) == reference['sha256'] and (len(fits) == 3)


@pytest.mark.parametrize('case',['maturity','zero','invalid','included','unknown_date','relative_old','relative_parent_clock','empty_unknown'])
def test_curve_disclosure_uses_actual_member_rows_not_the_complete_source_upper_bound(core_engine,monkeypatch,case):
    import json
    import pandas as pd
    from contextvars import Context
    from plotly.graph_objects import Figure
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions,product_detail_paths
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.session.public_messages import public_artifacts
    from data_agent.tools import curve_fitting as curve_owner
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=core_engine
    values=[10,20,40,80,160]
    outside_date='2026-10-10' if case=='relative_parent_clock' else '2026-08-01' if case=='relative_old' else '2026-09-01'
    outside_mature=5 if case in {'zero','invalid','included'} else 0
    rows=[]
    for age,value in enumerate(values,1):
        rows.append({'when':None if case in {'unknown_date','empty_unknown'} else '2026-09-10',
            'age':age,'value':value,'people':1,'through':0 if case=='empty_unknown' else 5})
        rows.append({'when':outside_date,'age':age,
            'value':0 if case=='zero' else None if case=='invalid' else value*2,
            'people':1,'through':outside_mature})
    original=pd.DataFrame(rows,index=[i//2 for i in range(10)])
    persist_original_data(loop,'dated_curve',original)
    args={'name':'dated_curve','x_col':'age','y_col':'value','weight_col':'people',
        'mature_through_col':'through','zero_values':'exclude' if case=='zero' else 'keep'}
    fit_calls=[];fit=curve_owner._fit
    def observed_fit(x,y,family):fit_calls.append(family);return fit(x,y,family)
    monkeypatch.setattr(curve_owner,'_fit',observed_fit)
    native_operation_request(loop,'Compute the original curve without changing the read permission; disclose only observations within the stated date scope.',['curve_fitting','create_chart'])
    permission=scope(datasets=('dated_curve',),operations=('description','chart'))
    window={'period_a':'this_month','filters':{'date_column':'when'}} if case.startswith('relative_') else {
        'start_date':'2026-09-10','end_date':'2026-09-10','filters':{'date_column':'when'}}
    permission['output_limits']=[{'source_ref':'dated_curve','fields':['age','value','people','through'],
        'row_scope':window,'granularities':['aggregate','metadata']}]
    author=authorize_existing_request(loop,permitted=['curve_fitting','create_chart'],business_scope=permission,
        proposed=[ToolCall('source_curve','curve_fitting',args)])
    rid,result=native_tool_receipt(loop,'registry','curve_fitting',args)
    assert rid and result['effective_n']==(0 if case=='empty_unknown' else 5)
    if case!='empty_unknown':assert [p['y'] for p in result['points']]==([v*1.5 for v in values] if case=='included' else values)
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    identity=receipt['data_identities']['dated_curve']
    assert loop.context.workspace._publication_records_within('dated_curve',identity,window) is not True
    claims,artifacts,_,_,effects,catalogue,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={rid},_with_rows=True)
    authorized=receipt_output_scope(loop.context,receipt)
    row_checks={}
    if case=='maturity':
        from data_agent.session.workspace import Workspace
        from data_agent.agent.publication.presentation_scope import product_detail_paths
        fingerprint=Workspace._frame_fingerprint;scans=[]
        def observed_fingerprint(frame):
            import traceback
            scans.append(tuple((row.name,row.lineno) for row in traceback.extract_stack(limit=5)[:-1]))
            return fingerprint(frame)
        with monkeypatch.context() as scan_probe:
            scan_probe.setattr(Workspace,'_frame_fingerprint',staticmethod(observed_fingerprint))
            product_detail_paths(authorized,claims,effects)
        from collections import Counter
        assert 0<len(scans)<=6,Counter(scans)  # one source, many point/diagnostic paths
        (cfg.sessions_resolved.parent/'direct-fingerprint-counts.json').write_text(json.dumps({'full_frame_scans':len(scans),'sources':1,'point_count':len(result['points']),'stacks':str(Counter(scans))}),encoding='utf-8')
    excluded=disclosure_exclusions(*authorized,catalogue,claims,artifacts,effects,row_checks=row_checks)
    allowed=case in {'maturity','zero','invalid','relative_old'}
    if case=='empty_unknown':
        count=next(row for row in claims if row['basis_refs'][0]['result_path']==['effective_n'])
        assert count['id'] in excluded
        assert loop.context.workspace._publication_curve_records_within(args,identity,window,[['effective_n']])==[None]
        assert fit_calls==[] and len(author.requests)==1
        return
    whole=next(row for row in claims if row['basis_refs'][0]['result_path']==['points'])
    leaf=next(row for row in claims if row['basis_refs'][0]['result_path']==['points',4,'y'])
    assert whole['id'] in excluded  # its actual exclusion counts include outside rows
    assert (leaf['id'] not in excluded)==allowed
    if allowed:
        exact=loop.context.workspace._publication_curve_records_within(args,identity,window,
            [['points',4,'n_observed'],['points',4,'n_excluded_immature'],['points',4,'unknown_member']])
        assert exact==[True,False,None]
    batches=[];workspace_type=type(loop.context.workspace)
    original_batch=workspace_type._publication_curve_records_within
    def counted_batch(self,arguments,identity,row_scope,paths,*,originals=None):
        batches.append(encode(paths))
        return original_batch(self,arguments,identity,row_scope,paths,originals=originals)
    with monkeypatch.context() as patch:
        patch.setattr(workspace_type,'_publication_curve_records_within',counted_batch)
        details=product_detail_paths(authorized,claims,[])[leaf['id']]
    assert batches and len(batches)==len(set(batches)), 'A coarse bound failure must not repeat the same batch within one detail qualification.'
    assert (['target','curve_observation','observed_x_range'] in details)==allowed
    assert ['target','curve_observation','method'] in details
    def unavailable(self,**kw):raise RuntimeError('Fixed static renderer unavailable; preserve actual interactive data.')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    chart_args={'chart_type':'line','result_ref':receipt['detail_ref']['path'],'x_col':'x','y_col':'actual',
        'purpose':'exploratory','title':'Original result values'}
    if allowed:
        from data_agent.agent.publication import runtime
        runtime.publication_prompt(loop)
        chart_args.update(purpose='evidence',evidence_ids=leaf['id'])
    chart_id,chart=native_tool_receipt(loop,'registry','create_chart',chart_args,result_kind='tool')
    assert chart_id and not chart.is_error
    _,charts,_,_,_,chart_rows,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={chart_id},_with_rows=True)
    artifact,=charts
    chart_receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==chart_id)
    chart_scope=receipt_output_scope(loop.context,chart_receipt)
    hidden=disclosure_exclusions(*chart_scope,chart_rows,[],charts,[])
    assert (artifact['id'] not in hidden)==allowed
    assert artifact['target']['chart_binding']['output_scope']['row_scope'] is None
    metadata=cfg.sessions_resolved/loop.session_id/chart.data['chart_metadata_ref'];raw=metadata.read_bytes()
    if allowed:_publish_scoped_chart_fixture(loop,chart_id,'Original result values')
    for visible in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
        assert any(row['id']==artifact['id'] for row in visible)==allowed
    assert fit_calls==['power','exponential','logarithmic'] and len(author.requests)==1
    assert metadata.read_bytes()==raw
    pd.testing.assert_frame_equal(read_original_frame(loop,'dated_curve'),original)
    if case=='maturity':
        from tests.support.source_units import changed_original_data
        changed=original.copy();changed['value']=changed['value']+1
        with changed_original_data(loop,'dated_curve',changed):
            # A previous True is no authority after the actual source changes.
            stale=disclosure_exclusions(*authorized,catalogue,claims,artifacts,effects,row_checks=row_checks)
            assert leaf['id'] in stale
        assert metadata.read_bytes()==raw  # old published original is unchanged


@pytest.mark.parametrize('route,disclosure,selection,retain', [('registry', 'y_only', 'quantity', False), ('direct', 'point_details', 'quantity', False), ('automatic', 'diagnostics_outside', 'quantity', False), ('registry', 'point_details', 'coordinate', False), ('direct', 'point_details', 'both', True)])
def test_curve_leaf_method_keeps_point_sample_separate_from_curve_and_private_diagnostics(core_engine, monkeypatch, route, disclosure, selection, retain):
    from copy import deepcopy
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.answer_references import expand_reference_tables
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths, source_page
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import encode, digest, SCHEMA
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    from data_agent.tools import curve_fitting as curve_owner
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    weight = 'PRIVATE_WEIGHT_Alice'
    maturity = 'PRIVATE_MATURITY_Alice'
    rows = []
    for age, value in enumerate([0.8, 0.64, 0.48, 0.32, 0.24, 0.2, 0.16], 1):
        when = f'2026-10-{age:02d}'
        rows += [{'when': when, 'age': age, 'retention': value, weight: 100, maturity: 7}, {'when': when, 'age': age, 'retention': value / 2, weight: 300, maturity: 7}]
        diagnostic_date = '2026-09-01' if disclosure == 'diagnostics_outside' else when
        rows += [{'when': diagnostic_date, 'age': age, 'retention': value2, weight: 900, maturity: through} for value2, through in [(0, 7), (None, 7), (99, 0)]]
    persist_original_data(loop, 'orders', pd.DataFrame(rows))
    args = {'name': 'orders', 'x_col': 'age', 'y_col': 'retention', 'weight_col': weight, 'mature_through_col': maturity, 'zero_values': 'exclude'}
    original = 'Compute the original weighted mature curve privately; publish its final y value with the actual point method and only permitted sample details. Keep the complete point table private.'
    root = native_operation_request(loop, original, ['curve_fitting'])
    declaration = {'kind': 'series', 'scope': {'datasets': ['orders'], 'metrics': ['retention'], 'parameters': {'zero_values': 'exclude', 'curve_weight_col': weight, 'curve_mature_through_col': maturity}}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('description',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['retention'] if disclosure == 'y_only' else ['age', 'retention', weight, maturity], 'row_scope': {'start_date': '2026-10-07', 'end_date': '2026-10-07', 'filters': {'date_column': 'when'}}, 'granularities': ['metadata', 'aggregate']}]
    fits = []
    fit = curve_owner._fit

    def original_fit(x, y, family):
        fits.append(family)
        return fit(x, y, family)
    monkeypatch.setattr(curve_owner, '_fit', original_fit)
    author = authorize_existing_request(loop, permitted=['curve_fitting'], business_scope=permission, proposed=[ToolCall('point_original', 'curve_fitting', args)])
    rid, result = native_tool_receipt(loop, route, 'curve_fitting', args)
    assert rid and len(fits) == 3 and (result['effective_n'] == 7)
    point = result['points'][6]
    assert point['y'] == pytest.approx(0.1) and point['n_observed'] == 2 and (point['weight_sum'] == 400)
    assert [point[key] for key in ('n_excluded_zeros', 'n_excluded_invalid', 'n_excluded_immature')] == [1, 1, 1]
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    parent, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['points']]
    runtime.publication_prompt(loop)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    offered = expand_reference_tables(view)
    slot, = [slot for slot, row in offered.items() if row.get('claim_id') == parent['id'] and row.get('path') == [6, 'y'] and (row['kind'] == 'quantity')]
    coordinate = next((slot for slot, row in offered.items() if row.get('claim_id') == parent['id'] and row.get('path') == [6, 'y'] and (row['kind'] == 'coordinate')), None)
    assert not any((row['ref'] == parent['id'] for row in model_product_slots(view).values()))
    text = 'Permitted final curve coordinate: 7.' if selection == 'coordinate' else 'Permitted final curve value: 0.1 at coordinate 7.' if selection == 'both' else 'Permitted final curve value: 0.1.'

    class Review(_NativeProductModel):

        def review_live(self, request):
            assert request['current_disclosure']['output_limits'] == permission['output_limits']
            assert '| 该点实际纳入观测数 | 2 |' in request['rendered_candidate']
            assert '按显式人数列加权' in request['rendered_candidate'] and '按显式最大已观测日龄逐点筛选' in request['rendered_candidate']
            response = super().review_live(request)
            if retain:
                document = json.loads(response.text)
                for key, part in request['parts'].items():
                    if part['kind'] == 'text':
                        document['decisions'][key]['segment_sources_only'] = True
                return Response(text=encode(document))
            return response
    reviewer = Review(text, None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    reviewer.review_texts = {text}
    loop.auxiliary_llm_client = reviewer
    runs = [{'text': 'Permitted final curve coordinate: '}, {'ref': coordinate, 'display': {'style': 'raw', 'decimals': 0}}, {'text': '.'}] if selection == 'coordinate' else [{'text': 'Permitted final curve value: '}, {'ref': slot, 'display': {'style': 'raw', 'decimals': 1}}] + ([{'text': ' at coordinate '}, {'ref': coordinate, 'display': {'style': 'raw', 'decimals': 0}}] if selection == 'both' else []) + [{'text': '.'}]
    if selection != 'quantity':
        assert coordinate is not None
    required_point_ids = {claim['id'] for claim in claims if claim['basis_refs'][0]['result_path'] == ['points', 6, 'y']}
    selected = [key for key, row in model_product_slots(view).items() if row['kind'] == 'claim' and row['ref'] in required_point_ids] if selection == 'coordinate' else []
    response = Response(tool_calls=[ToolCall('curve_point_method', 'submit_answer', {'products': selected, 'content': [{'purpose': 'interpretation', 'runs': runs}]})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and text in body and (len(author.requests) == len(reviewer.audit_requests) == 1) and (len(fits) == 3)
    assert '| 纳入坐标点数 |' not in body and '| 该点实际纳入观测数 | 2 |' in body
    assert ('| 该点排除零值数 | 1 |' in body) == (disclosure != 'diagnostics_outside')
    assert ('| 该点实际权重合计 | 400.0 |' in body) == (disclosure != 'y_only')
    if disclosure == 'y_only':
        assert weight not in body and maturity not in body and ('该点实际x坐标' not in body)
    if retain:
        candidate = deepcopy(loop._accepted_answer)
        old = [span_text(candidate, row) for row in candidate['render_trace'] if row.get('scope_bindings')]
        retained = runtime._publish_fallback(loop, loop._publication_runtime.snapshot, {'code': 'repair_capacity_refusal', 'reason': 'Component recovery of exact quantity and coordinate methods.'}, {'schema': SCHEMA, 'sections': [], 'issues': []}, retain_from=candidate, require_product=True)
        body = retained['body']
        assert [span_text(retained, row) for row in retained['render_trace'] if row.get('scope_bindings')] == old
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    answer = read_answer(loop.session_id, reference)
    contexts = [row for row in answer['render_trace'] if row.get('scope_bindings')]
    assert len(contexts) == (3 if selection == 'both' else 2) and len({row['part_id'] for row in contexts}) == len(contexts)
    common, = [row for row in contexts if row['part_id'].endswith(':common')]
    assert len(common['scope_bindings']) == (2 if selection == 'both' else 1) and body.count(span_text(answer, common)) == 1
    for context in contexts:
        for binding in context['scope_bindings']:
            assert binding['path'] == [6, 'y']
            if binding['kind'] == 'coordinate':
                assert '该点实际纳入观测数' not in span_text(answer, context) and '400' not in span_text(answer, context)
            if retain:
                assert binding['part_id'].startswith('retained:')
    kind = 'coordinate' if selection == 'coordinate' else 'quantity'
    actual = accepted_product_detail_paths(answer, 'claim', parent['id'], members=[{'kind': kind, 'claim_id': parent['id'], 'path': [6, 'y']}])
    assert (['value', 6, 'n_observed'] in actual) == (selection != 'coordinate')
    assert ['target', 'curve_observation', 'effective_n'] not in actual
    assert (['value', 6, 'n_excluded_zeros'] in actual) == (disclosure != 'diagnostics_outside' and selection != 'coordinate')
    assert (['value', 6, 'weight_sum'] in actual) == (disclosure != 'y_only' and selection != 'coordinate')
    assert not any((path[:1] == ['value'] and path[1] != 6 for path in actual))
    public, _ = build_view(answer, 'turn')
    scalar_ids = {row['id'] for row in claims if row['basis_refs'][0]['result_path'] == ['points', 6, 'y']}
    assert all((row['id'] in scalar_ids and row['value'] == pytest.approx(0.1) for row in public['claims']))
    assert not any((row['id'] == parent['id'] for row in public['claims']))
    assert public['method_detail_status'] == ('complete' if disclosure == 'point_details' else 'partial')
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    assert all((span_text(answer, context) in public['body'] for context in contexts))
    if disclosure == 'y_only':
        assert weight not in encode(public) and maturity not in encode(public)
    pages = []
    offset = 0
    while True:
        page = source_page(loop.context, reference['path'], expected_sha256=reference['sha256'], source_answer=reference['answer_id'], scope='turn', offset=offset, max_chars=2000, limit=None)
        pages.append(page)
        if page['next_offset'] is None:
            break
        offset = page['next_offset']
    assert json.loads(''.join((page['content'] for page in pages))) == public
    assert all((page['view_sha256'] == digest(encode(public)) for page in pages))
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    content = answer['body']
    assert '该点实际纳入观测数' in content and '按显式人数列加权' in content
    if disclosure == 'y_only':
        assert weight not in content and maturity not in content
    assert path.read_bytes() == raw and len(fits) == 3


@pytest.mark.parametrize('operation,gap', [(o, g) for o in ('select', 'rename', 'sort', 'filter', 'group_aggregate', 'resample', 'merge', 'pivot', 'melt') for g in (False, True) if not (o in {'rename', 'resample'} or (o == 'filter' and (not g)))])
def test_derived_curve_members_bind_native_parent_positions_and_original_clock(core_engine, monkeypatch, operation, gap):
    import json
    from contextvars import Context
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products, collect_products
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.tools import curve_fitting as curve_owner
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.publication_inputs import read_original_frame
    loop, cfg = core_engine
    from tests.support.native_publication_cases import _derived_curve_original_inputs
    values, original, inputs, names, transform, curve, original_question, declaration, permission, window = _derived_curve_original_inputs(operation, gap)
    for name, data in inputs.items():
        persist_original_data(loop, name, data)
    root = native_operation_request(loop, original_question, ['transform_data', 'curve_fitting', 'create_chart'])
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    author = authorize_existing_request(loop, permitted=['transform_data', 'curve_fitting', 'create_chart'], business_scope=permission, proposed=[ToolCall('real_native_child', 'transform_data', transform)])
    transform_id, transformed = native_tool_receipt(loop, 'registry', 'transform_data', transform)
    assert transform_id and transformed['dataset'] == 'child'
    fits = []
    fit = curve_owner._fit

    def observed_fit(x, y, family):
        fits.append(family)
        return fit(x, y, family)
    monkeypatch.setattr(curve_owner, '_fit', observed_fit)
    rid, result = native_tool_receipt(loop, 'registry', 'curve_fitting', curve)
    assert rid and result['effective_n'] == 5 and ([row['y'] for row in result['points']] == values) and (len(fits) == 3)
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    identity = receipt['data_identities']['child']
    assert loop.context.workspace._publication_records_within('parent', next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == transform_id))['operation_binding']['source_data_identities']['parent'], window) is not True
    child = read_original_frame(loop, 'child')
    if operation == 'rename':
        assert 'when' not in child and 'child_clock' in child
    if operation == 'resample':
        assert all((value.hour == 0 for value in child['when']))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    middle, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['points', 2, 'y']]
    last, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['points', 4, 'y']]
    if operation == 'rename' and (not gap):
        from data_agent.session.workspace import Workspace
        from data_agent.agent.publication.presentation_scope import product_detail_paths
        fingerprint = Workspace._frame_fingerprint
        scans = []

        def observed_fingerprint(frame):
            import traceback
            scans.append(tuple(((row.name, row.lineno) for row in traceback.extract_stack(limit=5)[:-1])))
            return fingerprint(frame)
        with monkeypatch.context() as scan_probe:
            scan_probe.setattr(Workspace, '_frame_fingerprint', staticmethod(observed_fingerprint))
            product_detail_paths(receipt_output_scope(loop.context, receipt), claims, [])
        from collections import Counter
        assert 0 < len(scans) <= 12, Counter(scans)
        (cfg.sessions_resolved.parent / 'derived-fingerprint-counts.json').write_text(json.dumps({'full_frame_scans': len(scans), 'sources': 2, 'point_count': len(result['points']), 'stacks': str(Counter(scans))}), encoding='utf-8')
    if operation in {'resample', 'rename'}:
        from plotly.graph_objects import Figure

        def unavailable(self, **kwargs):
            raise RuntimeError('Fixed image renderer unavailable; preserve original interactive arrays.')
        monkeypatch.setattr(Figure, 'to_image', unavailable)
        chart_id, chart = native_tool_receipt(loop, 'registry', 'create_chart', {'chart_type': 'line', 'result_ref': receipt['detail_ref']['path'], 'x_col': 'x', 'y_col': 'actual', 'purpose': 'exploratory', 'title': 'Original native derived curve'}, result_kind='tool')
        assert chart_id and (not chart.is_error)
        _, graphs, _, _, _, descriptions, _ = collect_products(loop.context.analysis_state, loop.session_id, receipt_ids={chart_id}, _with_rows=True)
        graph, = graphs
        chart_receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == chart_id))
        excluded = disclosure_exclusions(*receipt_output_scope(loop.context, chart_receipt), descriptions, [], graphs, [])
        assert (graph['id'] not in excluded) == (not gap) and len(fits) == 3
        assert graph['target']['chart_binding']['output_scope']['row_scope'] is None
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import product_detail_paths
    current_scope = receipt_output_scope(loop.context, receipt)
    rows = catalogue(claims, state=loop.context.analysis_state)
    hidden = disclosure_exclusions(*current_scope, rows, claims, [], [])
    assert (middle['id'] not in hidden) == (not gap) and last['id'] not in hidden
    detail = product_detail_paths(current_scope, claims, [])
    selected = last if gap else middle
    assert detail[selected['id']] and len(fits) == 3 and (len(author.requests) == 1)
    state = loop.context.analysis_state
    loop._auto_save()
    before = {p: p.read_bytes() for p in (cfg.sessions_resolved / loop.session_id / 'tool_outputs').glob('*') if p.is_file()}
    cold = Context().run(lambda: read_products(state, receipt, for_display=True)[0])
    assert (middle['id'] in {c['id'] for c in cold}) == (not gap) and last['id'] in {c['id'] for c in cold}
    assert all((p.read_bytes() == raw for p, raw in before.items())) and len(fits) == 3
    assert not state.accepted_answers


@pytest.mark.parametrize('operation,route,gap', [(o, 'registry', g) for o in ('rename', 'resample') for g in (False, True)] + [('filter', 'direct', False), ('filter', 'automatic', False)])
def test_derived_curve_members_bind_native_parent_positions_and_original_clock_publication(core_engine, monkeypatch, operation, route, gap):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products, collect_products
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    from data_agent.tools import curve_fitting as curve_owner
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.publication_inputs import read_original_frame
    from tests.support.rendered_text import has_numeric_literal
    loop, cfg = core_engine
    from tests.support.native_publication_cases import _derived_curve_original_inputs
    values, original, inputs, names, transform, curve, original_question, declaration, permission, window = _derived_curve_original_inputs(operation, gap)
    for name, data in inputs.items():
        persist_original_data(loop, name, data)
    root = native_operation_request(loop, original_question, ['transform_data', 'curve_fitting', 'create_chart'])
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    author = authorize_existing_request(loop, permitted=['transform_data', 'curve_fitting', 'create_chart'], business_scope=permission, proposed=[ToolCall('real_native_child', 'transform_data', transform)])
    transform_id, transformed = native_tool_receipt(loop, route, 'transform_data', transform)
    assert transform_id and transformed['dataset'] == 'child'
    fits = []
    fit = curve_owner._fit

    def observed_fit(x, y, family):
        fits.append(family)
        return fit(x, y, family)
    monkeypatch.setattr(curve_owner, '_fit', observed_fit)
    rid, result = native_tool_receipt(loop, route, 'curve_fitting', curve)
    assert rid and result['effective_n'] == 5 and ([row['y'] for row in result['points']] == values) and (len(fits) == 3)
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    identity = receipt['data_identities']['child']
    assert loop.context.workspace._publication_records_within('parent', next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == transform_id))['operation_binding']['source_data_identities']['parent'], window) is not True
    child = read_original_frame(loop, 'child')
    if operation == 'rename':
        assert 'when' not in child and 'child_clock' in child
    if operation == 'resample':
        assert all((value.hour == 0 for value in child['when']))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    middle, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['points', 2, 'y']]
    last, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['points', 4, 'y']]
    if operation == 'rename' and (not gap):
        from data_agent.session.workspace import Workspace
        from data_agent.agent.publication.presentation_scope import product_detail_paths
        fingerprint = Workspace._frame_fingerprint
        scans = []

        def observed_fingerprint(frame):
            import traceback
            scans.append(tuple(((row.name, row.lineno) for row in traceback.extract_stack(limit=5)[:-1])))
            return fingerprint(frame)
        with monkeypatch.context() as scan_probe:
            scan_probe.setattr(Workspace, '_frame_fingerprint', staticmethod(observed_fingerprint))
            product_detail_paths(receipt_output_scope(loop.context, receipt), claims, [])
        from collections import Counter
        assert 0 < len(scans) <= 12, Counter(scans)
        (cfg.sessions_resolved.parent / 'derived-fingerprint-counts.json').write_text(json.dumps({'full_frame_scans': len(scans), 'sources': 2, 'point_count': len(result['points']), 'stacks': str(Counter(scans))}), encoding='utf-8')
    if operation in {'resample', 'rename'}:
        from plotly.graph_objects import Figure

        def unavailable(self, **kwargs):
            raise RuntimeError('Fixed image renderer unavailable; preserve original interactive arrays.')
        monkeypatch.setattr(Figure, 'to_image', unavailable)
        chart_id, chart = native_tool_receipt(loop, 'registry', 'create_chart', {'chart_type': 'line', 'result_ref': receipt['detail_ref']['path'], 'x_col': 'x', 'y_col': 'actual', 'purpose': 'exploratory', 'title': 'Original native derived curve'}, result_kind='tool')
        assert chart_id and (not chart.is_error)
        _, graphs, _, _, _, descriptions, _ = collect_products(loop.context.analysis_state, loop.session_id, receipt_ids={chart_id}, _with_rows=True)
        graph, = graphs
        chart_receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == chart_id))
        excluded = disclosure_exclusions(*receipt_output_scope(loop.context, chart_receipt), descriptions, [], graphs, [])
        assert (graph['id'] not in excluded) == (not gap) and len(fits) == 3
        assert graph['target']['chart_binding']['output_scope']['row_scope'] is None
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import product_detail_paths
    current_scope = receipt_output_scope(loop.context, receipt)
    rows = catalogue(claims, state=loop.context.analysis_state)
    hidden = disclosure_exclusions(*current_scope, rows, claims, [], [])
    assert (middle['id'] not in hidden) == (not gap) and last['id'] not in hidden
    detail = product_detail_paths(current_scope, claims, [])
    selected = last if gap else middle
    assert detail[selected['id']] and len(fits) == 3 and (len(author.requests) == 1)
    runtime.publication_prompt(loop)
    read = loop._publication_runtime
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    slots = {row['ref']: slot for slot, row in model_product_slots(view).items() if row['kind'] == 'claim'}
    assert (middle['id'] in slots) == (not gap) and last['id'] in slots
    selected = last if gap else middle
    review = _NativeProductModel('', None, None, None, [], expected_result_available=not gap, review_original=original_question, review_proposals=[declaration], authorization_permissions='all')
    loop.auxiliary_llm_client = review
    response = Response(tool_calls=[ToolCall('native_parent_member', 'submit_answer', {'products': [slots[selected['id']]], 'content': []})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and has_numeric_literal(body, 160 if gap else 40) and (len(fits) == 3)
    assert len(author.requests) == 1 and len(review.audit_requests) <= 1
    if gap:
        assert any((row['status'] != 'answered' for row in loop._accepted_answer['requirement_outcomes']))
    answer = loop._accepted_answer
    public, _ = build_view(answer, 'turn')
    assert len(fits) == 3
    assert public['body'] == body
    assert accepted_product_detail_paths(answer, 'claim', selected['id'])
    if route != 'registry':
        return
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    file = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = file.read_bytes()
    assert read_answer(loop.session_id, reference) == answer
    assert public['body'] == body and Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    assert accepted_product_detail_paths(answer, 'claim', selected['id'])
    assert selected['id'] in encode(public)
    if operation == 'rename' and (not gap):
        from tests.support.source_units import changed_original_data
        current = receipt_output_scope(loop.context, receipt)
        changed = read_original_frame(loop, 'parent').copy()
        changed.iloc[0, changed.columns.get_loc('when')] = pd.Timestamp('2020-01-01T00:00:00+08:00')
        rows = [{'id': middle['id'], 'kind': 'measurement', 'claim_ids': [middle['id']], 'artifact_ids': [], 'effect_ids': [], 'data_identities': {}, 'metrics': [], 'parameters': {}}]
        checks = {}
        assert middle['id'] not in disclosure_exclusions(*current, rows, [middle], [], [], row_checks=checks)
        with changed_original_data(loop, 'parent', changed):
            assert middle['id'] in disclosure_exclusions(*current, rows, [middle], [], [], row_checks=checks)
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    text = answer['body']
    assert has_numeric_literal(text, 160 if gap else 40, html=False)
    assert file.read_bytes() == raw and len(fits) == 3
