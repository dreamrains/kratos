"""Evidence records must bind to successful tool receipts from the current turn."""

from __future__ import annotations
import data_agent.agent.publication.products as _owner_data_agent_agent_publication_products

import json

import pytest
import pandas as pd

from data_agent.agent.analysis_state import AnalysisSessionState
from data_agent.agent.context import use_agent_context
from data_agent.agent.execution_control import TurnExecutionState
from data_agent.agent.loop import AgentLoop
from data_agent.agent.publication.native import resolve_native_products
from data_agent.tools.analysis_flow import record_evidence_record
from data_agent.tools.result_reference import load_result_reference
from data_agent.tools.sandbox import run_python
from data_agent.session.workspace import workspace


from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import native_operation_request,native_tool_receipt,kernel_request_frame
from tests.support.publication_inputs import persist_original_data,load_original_input


def _payload(*, tool_calls):
    return {
        "claim": "Daily revenue declined in the second half of the observed window.",
        "dataset": "daily_revenue",
        "method": "descriptive daily aggregation",
        "tool_calls": tool_calls,
        "result_summary": "First half revenue was 1818 and second half revenue was 684.",
        "limitations": ["Descriptive result; it does not establish a cause."],
        "confidence": "medium",
        "sample_size": 71,
        "time_scope": "2026-04-07 to 2026-05-06",
        "calculation_method": "sum revenue by day",
        "method_detail": "complete calendar includes zero-order days",
    }



def _period_args():
    return {'name':'orders','date_col':'day','metrics':'amount',
        'period_a':'2026-09-01~2026-09-06','period_b':'2026-09-07~2026-09-12'}


def _daily_revenue_input(loop):
    # The original annotation's sample/window and two totals have actual rows.
    first=list(pd.date_range('2026-04-07','2026-04-21'))
    second=list(pd.date_range('2026-04-22','2026-05-06'))
    dates=(first*3)[:35]+(second*3)[:36]
    values=[1818]+[0]*34+[684]+[0]*35
    frame=pd.DataFrame({'date':dates,'revenue':values})
    assert len(frame)==71 and frame.iloc[:35].revenue.sum()==1818 and frame.iloc[35:].revenue.sum()==684
    persist_original_data(loop,'daily_revenue',frame)
    native_operation_request(loop,'核daily_revenue原窗口的趋势并保存研究注解；备注不能替代原测量。',[])


def test_evidence_record_binds_the_successful_receipt_from_its_current_turn(engine):
    loop,_=engine
    _daily_revenue_input(loop)
    receipt_id,result=native_tool_receipt(loop,'registry','analyze_time_series',
        {'name':'daily_revenue','date_col':'date','value_col':'revenue'},call_id='call_daily_trend')
    assert receipt_id and result['data_points']==71 and result['parameters']['value_col']=='revenue',result
    note_id,result=native_tool_receipt(loop,'registry','record_evidence_record',
        {'record_json':_payload(tool_calls=['analyze_time_series'])})
    assert note_id and result['evidence_id'],result
    record=loop.context.analysis_state.evidence_records[0]
    assert record['tool_receipt_ids']==[receipt_id]
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==receipt_id)
    assert receipt['tool_call_id']=='call_daily_trend'
    assert receipt['dataset_refs']==['daily_revenue'] and receipt['result_sha256'].startswith('sha256:')
    assert receipt['execution_binding_ref']



def test_dynamic_python_reads_bind_executed_values_to_all_six_source_versions(engine):
    loop,_=engine
    state=loop.context.analysis_state
    loop.context.turn_state = TurnExecutionState()
    names = [f"source_{index}" for index in range(1, 7)]
    with use_agent_context(loop.context):
        for index,name in enumerate(names,1):persist_original_data(loop,name,pd.DataFrame({'value':[index]}))
        code = (
            f"names = {names!r}\n"
            "result = {'table': [{'source': name, 'value': int(get_dataset(name)['value'].sum())} "
            "for name in names]}"
        )
        args={"code":code,"inputs":names,"outputs":[{"key":"table","kind":"table"}]}
        from tests.support.publication_runtime import native_operation_request,native_tool_receipt
        native_operation_request(loop,'读取六个当前来源，分别精确求和value，完整交付六行，不借单源代替。',['run_python'])
        receipt_id,data=native_tool_receipt(loop,'registry','run_python',args)


    assert receipt_id
    assert data["dataset_reads"] == names
    assert data["result_data_status"] == "available"
    assert data["result_data"]["table"] == [
        {"source": name, "value": index} for index, name in enumerate(names, 1)
    ]
    receipt = state.tool_receipts[-1]
    assert receipt["dataset_refs"] == names
    assert set(receipt["data_identities"]) == set(names)
    assert all(receipt["data_identities"][name]["version_id"] for name in names)
    with use_agent_context(loop.context):
        claims=resolve_native_products(session_id=loop.session_id,receipt_id=receipt_id)[0]
        table=next(c for c in claims if c["basis_refs"][0]["result_path"]==["result_data","table"])
        assert table["value"]==[{"source":name,"value":index} for index,name in enumerate(names,1)]
        assert set(table["basis_refs"][0]["data_identities"])==set(names)
        from tests.support.source_units import external_source_write
        external_source_write(loop,"source_6",pd.DataFrame({"value":[99]}))
        with pytest.raises(ValueError): resolve_native_products(session_id=loop.session_id,receipt_id=receipt_id)[0]


@pytest.mark.parametrize('identical',[False,True])
def test_repeated_actual_provider_id_retains_each_sealed_result_original(engine,identical):
    from tests.support.publication_inputs import persist_original_data,verified_dispatch_original
    from tests.support.publication_runtime import native_tool_receipt
    from tests.support.source_units import unit_request
    loop,cfg=engine;state=loop.context.analysis_state
    persist_original_data(loop,'hyp',pd.DataFrame({'date':pd.date_range('2026-09-01',periods=3),'amount':[10,20,15]}))
    unit_request(loop,'Compare September 1 with the independently selected second and third days; keep both original receipts.')
    receipts=[];results=[]
    for day in [2,2 if identical else 3]:
        args={'name':'hyp','date_col':'date','metrics':'amount','period_a':'2026-09-01~2026-09-01','period_b':f'2026-09-0{day}~2026-09-0{day}'}
        rid,result=native_tool_receipt(loop,'registry','compare_periods',args,call_id='provider-reused-id')
        assert rid and result['metrics']['amount']['diff']==(10 if day==2 else 5)
        receipt=next(r for r in state.tool_receipts if r['id']==rid);verified_dispatch_original(loop,receipt)
        receipts.append(receipt);results.append(result)
    assert len({r['id'] for r in receipts})==2
    paths=[cfg.sessions_resolved/loop.session_id/r['detail_ref']['path'] for r in receipts]
    originals=[p.read_bytes() for p in paths]
    assert len(set(paths))==(1 if identical else 2)
    for receipt,result in zip(receipts,results):
        loaded,binding=load_result_reference(receipt['detail_ref']['path'],expected_receipt_id=receipt['id'])
        assert loaded==result and binding['receipt_id']==receipt['id']
    if identical:
        # Both actual dispatches keep their own immutable owner. An unqualified
        # file path cannot silently select the later physical receipt.
        with pytest.raises(ValueError, match='identify one successful tool receipt'):
            load_result_reference(receipts[0]['detail_ref']['path'])
    else:
        for receipt, result in zip(receipts, results):
            loaded, binding = load_result_reference(receipt['detail_ref']['path'])
            assert loaded == result and binding['receipt_id'] == receipt['id']
    payload=_payload(tool_calls=['compare_periods']);payload['dataset']='hyp'
    _,saved=native_tool_receipt(loop,'registry','record_evidence_record',{'record_json':payload})
    assert saved.get('saved'),saved
    record=state.evidence_records[-1]
    assert record['tool_receipt_ids']==[r['id'] for r in receipts]
    assert len(record['computed_statistics_sources'])==2
    assert {source['receipt_id'] for source in record['computed_statistics_sources']}=={r['id'] for r in receipts}
    assert len({source['result_ref'] for source in record['computed_statistics_sources']})==(1 if identical else 2)
    assert all(p.read_bytes()==raw for p,raw in zip(paths,originals))


def test_evidence_uses_actual_current_recompute_without_erasing_old_receipt(engine,tmp_path):
    import hashlib
    from tests.support.source_units import unit_request
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.llm.client import ToolCall
    from data_agent.tools.data_io import load_data
    loop,cfg=engine;state=loop.context.analysis_state
    source=tmp_path/'first.csv';source.write_bytes(b'group,amount\nall,20\n')
    rid,loaded=load_original_input(loop,source,'versioned_sales')
    assert rid and loaded['status']=='loaded',loaded
    unit_request(loop,'Compute the original grouped amount total of 20.')
    args={'name':'versioned_sales','operation':'group_aggregate','group_by':['group'],'aggregations':[{'column':'amount','functions':['sum']}],'save_as':'versioned_sum_v1'}
    old_id,old=native_tool_receipt(loop,'registry','transform_data',args)
    assert old_id and old['measurement_records'][0]['amount_sum']==20
    old_receipt=next(r for r in state.tool_receipts if r['id']==old_id)
    old_raw=(cfg.sessions_resolved/loop.session_id/old_receipt['detail_ref']['path']).read_bytes()
    replacement=tmp_path/'second.csv';replacement.write_bytes(b'group,amount\nall,110\n')
    native_operation_request(loop,'Load second.csv as the new versioned_sales and independently recompute the amount total.',[])
    load={'source':str(replacement),'name':'versioned_sales'}
    authorize_existing_request(loop,permitted='all',proposed=[ToolCall('new_input','reload_data',load)],
        files=[{'path':str(replacement),'sha256':'sha256:'+hashlib.sha256(replacement.read_bytes()).hexdigest()}])
    rid,result=native_tool_receipt(loop,'registry','reload_data',load)
    assert rid and result['status']=='loaded',result
    new_id,new=native_tool_receipt(loop,'registry','transform_data',{**args,'save_as':'versioned_sum_v2'})
    assert new_id and new['measurement_records'][0]['amount_sum']==110
    payload=_payload(tool_calls=['transform_data']);payload['dataset']='versioned_sum_v2'
    _,result=native_tool_receipt(loop,'registry','record_evidence_record',{'record_json':payload})
    assert result.get('saved'),result
    assert state.evidence_records[-1]['tool_receipt_ids']==[new_id]
    assert [r['id'] for r in state.tool_receipts if r['tool_name']=='transform_data']==[old_id,new_id]
    payload['tool_receipt_ids']=[old_id]
    _,rejected=native_tool_receipt(loop,'registry','record_evidence_record',{'record_json':payload})
    assert rejected['error_type']=='unbound_tool_receipt',rejected
    with pytest.raises(ValueError,match='earlier data version'):
        load_result_reference(old_receipt['detail_ref']['path'],expected_receipt_id=old_id)
    assert (cfg.sessions_resolved/loop.session_id/old_receipt['detail_ref']['path']).read_bytes()==old_raw


def test_structured_result_reference_has_a_bounded_filename_for_long_provider_call_id(engine):
    loop,_=engine
    native_operation_request(loop,'比较orders两个原窗口的amount合计。',['compare_periods'])
    receipt_id,result=native_tool_receipt(loop,'registry','compare_periods',_period_args(),
        call_id='provider-'+('x'*500))
    assert receipt_id,result
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==receipt_id)
    assert len(receipt['detail_ref']['path'].split('/')[-1])<100
    original,_=load_result_reference(receipt['detail_ref']['path'],expected_receipt_id=receipt_id)
    assert original==result



def test_new_receipt_rejects_legacy_path_even_when_payload_digest_matches(engine):
    from data_agent.tools._utils import persist_detail
    loop,_=engine
    native_operation_request(loop,'比较orders两个原窗口的amount合计。',['compare_periods'])
    receipt_id,result=native_tool_receipt(loop,'registry','compare_periods',_period_args(),call_id='legacy-call')
    assert receipt_id,result
    unbound=persist_detail(loop.session_id,'legacy-call',result)
    with pytest.raises(ValueError,match='does not match'):
        load_result_reference('tool_outputs/'+unbound.name)



def test_evidence_record_rejects_a_tool_not_executed_in_the_current_turn(engine):
    loop,_=engine;_daily_revenue_input(loop)
    receipt_id,result=native_tool_receipt(loop,'registry','analyze_time_series',
        {'name':'daily_revenue','date_col':'date','value_col':'revenue'})
    assert receipt_id,result
    note_id,result=native_tool_receipt(loop,'registry','record_evidence_record',
        {'record_json':_payload(tool_calls=['compare_periods'])})
    assert not note_id and result['error_type']=='unbound_tool_receipt',result
    assert result['missing_tool_receipts']==['compare_periods']
    assert loop.context.analysis_state.evidence_records==[]



def test_publication_boundary_verifies_current_receipted_evidence(engine,monkeypatch):
    from data_agent.tools.registry import registry,ToolResult
    from data_agent.agent.publication.products import collect_products
    loop,_=engine;_daily_revenue_input(loop)
    # Controlled producer fault reaches the actual dispatch/result boundary;
    # an empty successful payload must not become an analytic fact.
    monkeypatch.setattr(registry.get('analyze_time_series'),'func',lambda **kwargs:ToolResult(summary='{}'))
    receipt_id,result=native_tool_receipt(loop,'registry','analyze_time_series',
        {'name':'daily_revenue','date_col':'date','value_col':'revenue'},call_id='call_publish')
    assert receipt_id and result=={},result
    receipt,=[r for r in loop.context.analysis_state.tool_receipts if r.get('tool_call_id')=='call_publish']
    receipt_id=receipt['id']
    assert not receipt.get('product_ref')
    from data_agent.agent.publication.facts import read_receipt_payload
    assert read_receipt_payload(loop.context,receipt)=={}
    claims,_,gaps,_,_=collect_products(loop.context.analysis_state,loop.session_id)
    assert not claims
    assert any(gap.get('receipt_id')==receipt_id and gap.get('code')=='receipt_unavailable'
        and 'time_series_method' in gap['reason'] for gap in gaps)
    payload=_payload(tool_calls=['analyze_time_series']);payload['id']='ev_publish'
    note_id,result=native_tool_receipt(loop,'registry','record_evidence_record',{'record_json':payload})
    state=loop.context.analysis_state
    assert note_id and result['evidence_id']=='ev_publish',result
    assert state.evidence_records[0]['tool_receipt_ids']==[receipt_id]
    assert state.evidence_records[0]['statistical_detail_status']=='missing'
    assert state.evidence_records[0]['reported_statistical_details']['sample_size']==71
    assert not collect_products(state,loop.session_id)[0]
    assert state.verification_reports==[] and state.accepted_answers==[]


def test_actual_receipt_chain_survives_turn_routing_state_reset(engine):
    from data_agent.tools.registry import registry
    loop,_=engine;_daily_revenue_input(loop)
    first_receipt,result=native_tool_receipt(loop,'registry','describe_dataset',
        {'name':'daily_revenue','record_count':True,'sum_columns':['revenue']},call_id='call_load')
    assert first_receipt and result['shape']['rows']==71
    turn=loop.context.turn_state
    registry.reset_groups()
    assert loop.context.turn_state is turn
    second_receipt,result=native_tool_receipt(loop,'registry','analyze_time_series',
        {'name':'daily_revenue','date_col':'date','value_col':'revenue'},call_id='call_trend')
    assert second_receipt,result
    note_id,result=native_tool_receipt(loop,'registry','record_evidence_record',
        {'record_json':_payload(tool_calls=['describe_dataset','analyze_time_series'])})
    assert note_id,result
    record=loop.context.analysis_state.evidence_records[0]
    assert 'plan_id' not in record and 'step_id' not in record
    assert record['tool_receipt_ids']==[first_receipt,second_receipt]
    assert loop.context.turn_state is turn



from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('route',['invoke','process'])
@pytest.mark.parametrize('next_dataset',['sales','other'])
@pytest.mark.parametrize('change_source',[False,True])
def test_actual_dispatch_keeps_its_source_method_and_upstream_receipt(engine,monkeypatch,route,next_dataset,change_source):
    from copy import deepcopy
    from data_agent.agent.publication.facts import load_execution_binding
    from data_agent.agent.publication.turns import RequestFrame
    from data_agent.agent.request_context import request_source_view
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.llm.client import ToolCall,Response,bind_request_frame
    from data_agent.tools.registry import registry
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt,kernel_request_frame
    from tests.support.source_units import external_source_write
    loop,cfg=engine
    persist_original_data(loop,'sales',pd.DataFrame({'amount':[2,3]}))
    persist_original_data(loop,'other',pd.DataFrame({'amount':[40,50]}))
    native_operation_request(loop,'先核other记录数，再核sales记录数；后续均值仍独立执行，不借状态完成。',['describe_dataset'])
    upstream,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'other','record_count':True,'sum_columns':[]})
    assert upstream and result['shape']['rows']==2
    original_upstream=deepcopy(next(r for r in loop.context.analysis_state.tool_receipts if r['id']==upstream))
    original_bytes=(cfg.sessions_resolved/loop.session_id/original_upstream['detail_ref']['path']).read_bytes()
    observed=[];execute=registry.execute
    def observe(name,arguments):
        value=execute(name,arguments)
        if name=='describe_dataset':
            observed.append((name,deepcopy(arguments),loop.context.workspace._publication_data_identity('sales')))
            if change_source:external_source_write(loop,'sales',pd.DataFrame({'amount':[200,300]}))
        return value
    monkeypatch.setattr(registry,'execute',observe)
    args={'name':'sales','record_count':True,'sum_columns':[]}
    call=ToolCall('actual-producing-call','describe_dataset',args)
    frame=kernel_request_frame(loop,['describe_dataset'])
    with use_agent_context(loop.context),bind_request_frame(frame):
        response=Response(tool_calls=[call])
        def dispatch():
            if route=='invoke':return loop._invoke_tool(call,0,frame)
            return list(loop._process_tool_calls(response,round_num=1))
        if change_source:
            with pytest.raises(ContractError):dispatch()
        else:dispatch()
    assert len(observed)==1 and observed[0][:2]==('describe_dataset',args)
    assert original_upstream==next(r for r in loop.context.analysis_state.tool_receipts if r['id']==upstream)
    assert (cfg.sessions_resolved/loop.session_id/original_upstream['detail_ref']['path']).read_bytes()==original_bytes
    measured=[r for r in loop.context.analysis_state.tool_receipts if r.get('tool_call_id')==call.id]
    if change_source:
        # A real computation ran, but changed durable source cannot attest its
        # old RAM as the current result. No early guard replaces this witness.
        assert not measured or all('sales' not in r['data_identities'] for r in measured)
        return
    receipt,=measured
    binding=load_execution_binding(loop.context,receipt)
    assert binding['method']=='describe_dataset'
    assert binding['method_parameters']=={**args,'source_unit_columns':None}
    assert binding['input_data_identities']['sales']==observed[0][2]
    assert all(key not in receipt for key in ('plan_id','step_id','task_id','plan_sha256'))
    products=resolve_native_products(session_id=loop.session_id,receipt_id=receipt['id'])[0]
    assert any(c['value']==2 and c['target']['statistic']=='rows' for c in products)
    monkeypatch.setattr(registry,'execute',execute)
    continued,result=native_tool_receipt(loop,'registry','distribution_analysis',{'name':next_dataset,'columns':'amount'})
    assert continued and result['amount']['mean']==(2.5 if next_dataset=='sales' else 45)
    assert next(r for r in loop.context.analysis_state.tool_receipts if r['id']==receipt['id'])==receipt


@pytest.mark.parametrize('route',['registry','direct'])
def test_each_comparison_keeps_its_real_sample_and_window_in_one_evidence_record(engine,route):
    from tests.support.source_units import unit_request
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.source_archives import hydrate_refs
    from contextvars import Context
    loop,cfg=engine
    persist_original_data(loop,'hyp',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'amount':[10,20,15]}))
    unit_request(loop,'Keep both actual comparisons and their distinct row counts; a single pooled sample is not requested.')
    receipts=[];results=[]
    for end,expected_b,expected_rows in (('2026-09-02',20,2),('2026-09-03',35,3)):
        args={'name':'hyp','date_col':'day','metrics':'amount','period_a':'2026-09-01~2026-09-01',
            'period_b':'2026-09-02~'+end}
        rid,result=native_tool_receipt(loop,route,'compare_periods',args)
        assert rid and result['metrics']['amount']['exact_aggregates']['period_a']==10
        assert result['metrics']['amount']['exact_aggregates']['period_b']==expected_b
        assert result['combined']['row_count']==expected_rows
        receipts.append(next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid));results.append(result)
    paths=[cfg.sessions_resolved/loop.session_id/row['detail_ref']['path'] for row in receipts]
    originals=[path.read_bytes() for path in paths]
    payload=_payload(tool_calls=['compare_periods'])
    payload.update(dataset='hyp',claim='The actual comparisons use different row counts.',
        result_summary='The first comparison reads two source rows and the second reads three.',
        tool_receipt_ids=[row['id'] for row in receipts])
    recorded,saved=native_tool_receipt(loop,route,'record_evidence_record',{'record_json':payload})
    assert recorded and saved.get('saved')
    record=loop.context.analysis_state.evidence_records[-1]
    assert 'sample_size' not in record and 'sample_size_source' not in record
    assert record['reported_statistical_details']['sample_size']==71
    details={row['receipt_id']:row for row in record['method_detail']}
    assert [details[row['id']]['sample_size'] for row in receipts]==[2,3]
    assert all(details[row['id']]['sample_size_source']=={'receipt_id':row['id'],'field':'combined.row_count'} for row in receipts)
    assert [details[row['id']]['time_scope']['period_b'] for row in receipts]==[result['period_b']['range'] for result in results]
    assert len(record['metrics'])==2 and len(record['computed_statistics_sources'])==2
    loop._auto_save()
    restored=Context().run(lambda:hydrate_refs(load_analysis_state(loop.session_id).evidence_records))
    cold=next(row for row in restored if row['id']==record['id'])
    assert cold['method_detail']==record['method_detail'] and cold['metrics']==record['metrics']
    assert all(path.read_bytes()==raw for path,raw in zip(paths,originals))


def test_fingerprinted_annotation_without_accepted_answer_cannot_grant_verified_evidence(engine) -> None:
    state = AnalysisSessionState(session_id='verified', data_state='data_loaded')
    state.evidence_records = [{'id': 'high', 'claim': 'High conclusion', 'confidence': 'high', 'result_summary': '100', 'dataset': 'orders'}, {'id': 'low', 'claim': 'Low conclusion', 'confidence': 'low', 'result_summary': 'ignore', 'dataset': 'orders'}]
    state.verification_reports = [{'passed_evidence_ids': ['high', 'low'], 'evidence_fingerprint': '2f01245929125bec'}]
    before = state.to_dict()
    assert state.to_dict() == before
    loop, _ = engine
    state.session_id = loop.session_id
    loop.context.analysis_state = state
    before = state.to_dict()
    from data_agent.agent.publication.products import collect_products
    claims, artifacts, gaps, hypotheses, effects = collect_products(state, loop.session_id, receipt_ids=set(), hypothesis_refs=[])
    assert not claims and (not artifacts) and (not effects)
    assert state.to_dict() == before


def test_stale_verification_cannot_grant_current_products(engine) -> None:
    state = AnalysisSessionState(session_id='stale')
    state.evidence_records = [{'id': 'ev', 'claim': 'Changed', 'confidence': 'medium', 'result_summary': 'new'}]
    state.verification_reports = [{'passed_evidence_ids': ['ev'], 'evidence_fingerprint': 'sha256:stale'}]
    loop, _ = engine
    state.session_id = loop.session_id
    loop.context.analysis_state = state
    before = state.to_dict()
    from data_agent.agent.publication.products import collect_products
    claims, artifacts, gaps, hypotheses, effects = collect_products(state, loop.session_id, receipt_ids=set(), hypothesis_refs=[])
    assert not claims and (not artifacts) and (not effects)
    assert state.to_dict() == before


def test_method_confirmation_remains_in_internal_state_not_public_products(engine):
    state = AnalysisSessionState(session_id='6ed6b0a043fb_regression', data_state='data_loaded')
    state.active_scope['active_mode'] = 'data_loaded'
    state.pending_confirmations = [{'id': 'confirm_roi_method', 'status': 'pending', 'confirmation_type': 'method_confirmation', 'question': '是否按未来 90 天收入与优惠成本评估省钱卡 ROI？', 'blocking_reason': '需要先确认评估周期和 ROI 口径。'}]
    assert state.pending_confirmations[0]['question'].strip()
    loop, _ = engine
    state.session_id = loop.session_id
    loop.context.analysis_state = state
    before = state.to_dict()
    from data_agent.agent.publication.products import collect_products
    claims, artifacts, gaps, hypotheses, effects = collect_products(state, loop.session_id, receipt_ids=set(), hypothesis_refs=[])
    assert not claims and (not artifacts) and (not effects)
    assert state.to_dict() == before


def test_unsupported_retention_route_is_exploratory_when_identity_fields_are_missing(engine):
    state = AnalysisSessionState(session_id='retention_route_regression', data_state='data_loaded')
    state.active_scope.update({'active_dataset': 'orders', 'active_mode': 'data_loaded'})
    state.dataset_contracts = [{'dataset': 'orders', 'field_roles': {'date': ['order_date'], 'metrics': ['revenue']}}]
    state.route_proposals = [{'id': 'route_retention', 'dataset': 'orders', 'direction': 'cohort', 'label': 'Retention', 'evidence_requirements': ['user_id', 'event_date']}]
    loop, _ = engine
    state.session_id = loop.session_id
    loop.context.analysis_state = state
    before = state.to_dict()
    from data_agent.agent.publication.products import collect_products
    claims, artifacts, gaps, hypotheses, effects = collect_products(state, loop.session_id, receipt_ids=set(), hypothesis_refs=[])
    assert not claims and (not artifacts) and (not effects)
    assert state.to_dict() == before


def test_orphan_relationship_flag_does_not_create_an_actionable_confirmation_gate(engine):
    state = AnalysisSessionState(session_id='orphan_relationship_regression', data_state='data_loaded')
    state.active_scope['active_mode'] = 'data_loaded'
    state.file_relationships = [{'relationship_id': 'rel_orders_coupon', 'status': 'possibly_linked', 'requires_confirmation': True, 'confirmation_type': 'file_relationship_confirmation'}]
    assert state.file_relationships[0]['relationship_id'] == 'rel_orders_coupon'
    loop, _ = engine
    state.session_id = loop.session_id
    loop.context.analysis_state = state
    before = state.to_dict()
    from data_agent.agent.publication.products import collect_products
    claims, artifacts, gaps, hypotheses, effects = collect_products(state, loop.session_id, receipt_ids=set(), hypothesis_refs=[])
    assert not claims and (not artifacts) and (not effects)
    assert state.to_dict() == before
