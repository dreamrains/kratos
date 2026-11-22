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
from data_agent.agent.workbench_view import build_workbench_view
from data_agent.tools.analysis_flow import record_evidence_record
from data_agent.tools.result_reference import load_result_reference
from data_agent.tools.sandbox import run_python
from data_agent.session.workspace import workspace


from tests.test_trusted_publication_semantics import engine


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


def test_evidence_record_binds_the_successful_receipt_from_its_current_turn():
    loop = AgentLoop(client=object(), session_id="evidence-receipt")
    state = AnalysisSessionState(session_id="evidence-receipt")
    loop.context.analysis_state = state
    loop.context.turn_state = TurnExecutionState()

    with use_agent_context(loop.context):
        receipt_id = loop._record_turn_tool_result(
            "analyze_time_series",
            '{"trend": {"direction": "down"}}',
            {"name": "daily_revenue", "date_col": "date", "value_col": "revenue"},
            "call_daily_trend",
        )
        result = json.loads(record_evidence_record(json.dumps(_payload(tool_calls=["analyze_time_series"]))))

    assert receipt_id
    assert result["evidence_id"]
    record = state.evidence_records[0]
    assert record["tool_receipt_ids"] == [receipt_id]
    receipt = state.tool_receipts[0]
    assert receipt["tool_call_id"] == "call_daily_trend"
    assert receipt["dataset_refs"] == ["daily_revenue"]
    assert receipt["result_sha256"].startswith("sha256:")


def test_dynamic_python_reads_bind_executed_values_to_all_six_source_versions(engine):
    loop,_=engine
    state=loop.context.analysis_state
    loop.context.turn_state = TurnExecutionState()
    names = [f"source_{index}" for index in range(1, 7)]
    with use_agent_context(loop.context):
        for index, name in enumerate(names, 1):
            loop.context.workspace.add(name, pd.DataFrame({"value": [index]}))
        code = (
            f"names = {names!r}\n"
            "result = {'table': [{'source': name, 'value': int(get_dataset(name)['value'].sum())} "
            "for name in names]}"
        )
        args={"code":code,"inputs":names,"outputs":[{"key":"table","kind":"table"}]}
        from tests.support.publication_inputs import persist_original_data,read_original_frame
        from tests.support.publication_runtime import native_operation_request,native_tool_receipt
        for name in names:persist_original_data(loop,name,loop.context.workspace.get(name).copy())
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
    assert json.loads(load_data(str(source),'versioned_sales'))['status']=='loaded'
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


def test_structured_result_reference_has_a_bounded_filename_for_long_provider_call_id():
    loop = AgentLoop(client=object(), session_id="bounded-result-reference")
    state = AnalysisSessionState(session_id="bounded-result-reference")
    loop.context.analysis_state = state
    loop.context.turn_state = TurnExecutionState()
    structured_result = {"metrics": {"amount": {"value": 10}}}

    with use_agent_context(loop.context):
        receipt_id = loop._record_turn_tool_result(
            "compare_periods",
            json.dumps(structured_result),
            {"name": "hyp", "metrics": "amount"},
            "provider-" + ("x" * 500),
            structured_data=structured_result,
        )

    assert receipt_id
    detail_name = state.tool_receipts[0]["detail_ref"]["path"].split("/")[-1]
    assert len(detail_name) < 100


def test_new_receipt_rejects_legacy_path_even_when_payload_digest_matches(tmp_path, monkeypatch):
    from data_agent.config import get_config
    from data_agent.tools._utils import persist_detail

    monkeypatch.setattr(get_config(), "sessions_dir", tmp_path / "sessions")
    loop = AgentLoop(client=object(), session_id="strict-result-reference")
    state = AnalysisSessionState(session_id="strict-result-reference")
    loop.context.analysis_state = state
    loop.context.turn_state = TurnExecutionState()
    structured_result = {"metrics": {"amount": {"value": 10}}}

    with use_agent_context(loop.context):
        receipt_id = loop._record_turn_tool_result(
            "compare_periods",
            json.dumps(structured_result),
            {"name": "hyp", "metrics": "amount"},
            "legacy-call",
            structured_data=structured_result,
        )
        persist_detail(loop.session_id, "legacy-call", structured_result)
        with pytest.raises(ValueError, match="does not match"):
            load_result_reference("tool_outputs/legacy-call_detail.json")

    assert receipt_id


def test_evidence_record_rejects_a_tool_not_executed_in_the_current_turn():
    loop = AgentLoop(client=object(), session_id="evidence-receipt-reject")
    state = AnalysisSessionState(session_id="evidence-receipt-reject")
    loop.context.analysis_state = state
    loop.context.turn_state = TurnExecutionState()

    with use_agent_context(loop.context):
        loop._record_turn_tool_result("analyze_time_series", "{}", {"name": "daily_revenue"}, "call_1")
        result = json.loads(record_evidence_record(json.dumps(_payload(tool_calls=["compare_periods"]))))

    assert result["error_type"] == "unbound_tool_receipt"
    assert result["missing_tool_receipts"] == ["compare_periods"]
    assert state.evidence_records == []


def test_publication_boundary_verifies_current_receipted_evidence():
    loop = AgentLoop(client=object(), session_id="publication-verifies-evidence")
    state = AnalysisSessionState(session_id="publication-verifies-evidence")
    loop.context.analysis_state = state
    loop.context.turn_state = TurnExecutionState()

    with use_agent_context(loop.context):
        receipt_id = loop._record_turn_tool_result(
            "analyze_time_series", "{}", {"name": "daily_revenue"}, "call_publish"
        )
        payload = _payload(tool_calls=["analyze_time_series"])
        payload["id"] = "ev_publish"
        result = json.loads(record_evidence_record(json.dumps(payload)))
        assert result["evidence_id"] == "ev_publish"
        assert state.evidence_records[0]["tool_receipt_ids"] == [receipt_id]
        from data_agent.agent.publication.products import collect_products
        claims,_,_,_,_=collect_products(state,loop.session_id)
        assert not claims

    # A model annotation linked to an empty result cannot grant Workbench fact authority.
    assert state.verification_reports == []
    assert build_workbench_view(state)["verified_total"] == 0

def test_actual_receipt_chain_survives_turn_routing_state_reset():
    loop = AgentLoop(client=object(), session_id="receipt-survives-replan")
    state = AnalysisSessionState(session_id="receipt-survives-replan")
    loop.context.analysis_state = state
    loop.context.turn_state = TurnExecutionState()

    with use_agent_context(loop.context):
        first_receipt = loop._record_turn_tool_result("load_data", "{}", {"name": "d03_orders"}, "call_load")
        # Replanning after load resets tool routing and replaces the execution
        # budget state, but it must not erase the current turn's auditable
        # receipt chain.
        loop.context.reset_turn_state()
        loop.context.turn_state = TurnExecutionState()
        second_receipt = loop._record_turn_tool_result(
            "analyze_time_series", "{}", {"name": "d03_orders"}, "call_trend"
        )
        result = json.loads(record_evidence_record(json.dumps(_payload(
            tool_calls=["load_data", "analyze_time_series"]
        ))))

    record = state.evidence_records[0]
    assert result["evidence_id"] == record["id"]
    assert "plan_id" not in record and "step_id" not in record
    assert record["tool_receipt_ids"] == [first_receipt, second_receipt]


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
    assert binding['method']=='describe_dataset' and binding['method_parameters']==args
    assert binding['input_data_identities']['sales']==observed[0][2]
    assert all(key not in receipt for key in ('plan_id','step_id','task_id','plan_sha256'))
    products=resolve_native_products(session_id=loop.session_id,receipt_id=receipt['id'])[0]
    assert any(c['value']==2 and c['target']['statistic']=='rows' for c in products)
    monkeypatch.setattr(registry,'execute',execute)
    continued,result=native_tool_receipt(loop,'registry','distribution_analysis',{'name':next_dataset,'columns':'amount'})
    assert continued and result['amount']['mean']==(2.5 if next_dataset=='sales' else 45)
    assert next(r for r in loop.context.analysis_state.tool_receipts if r['id']==receipt['id'])==receipt
