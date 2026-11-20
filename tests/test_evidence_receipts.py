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


def test_dynamic_python_reads_bind_executed_values_to_all_six_source_versions():
    loop = AgentLoop(client=object(), session_id="dynamic-python-read-set")
    state = AnalysisSessionState(session_id="dynamic-python-read-set")
    loop.context.analysis_state = state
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
        args={"code":code,"inputs":names,"outputs":[{"key":"table","kind":"table"}],"purpose":"six-source comparison"}
        raw = run_python(**args)
        data = json.loads(raw)
        receipt_id = loop._record_turn_tool_result(
            "run_python", raw, args, "dynamic-read-call", structured_data=data,
        )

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
        loop.context.workspace.add("source_6",pd.DataFrame({"value":[99]}))
        with pytest.raises(ValueError): resolve_native_products(session_id=loop.session_id,receipt_id=receipt_id)[0]


def test_repeated_tool_call_id_keeps_each_structured_result_bound_to_its_receipt():
    """A provider may reuse an ID in a later round; result files must not collide."""
    loop = AgentLoop(client=object(), session_id="repeated-tool-call-id")
    state = AnalysisSessionState(session_id="repeated-tool-call-id")
    loop.context.analysis_state = state
    loop.context.turn_state = TurnExecutionState()

    first_result = {
        "period_a": {"range": ["2026-09-01", "2026-09-01"]},
        "period_b": {"range": ["2026-09-02", "2026-09-02"]},
        "combined": {"row_count": 2},
        "metrics": {"amount": {"period_a": 10, "period_b": 20, "diff": 10}},
    }
    # A later round can reuse the provider call ID for a different result.
    # Both immutable payloads must remain available to their receipts.
    second_result = json.loads(json.dumps(first_result))
    second_result["metrics"]["amount"] = {"period_a": 10, "period_b": 15, "diff": 5}

    with use_agent_context(loop.context):
        first_receipt = loop._record_turn_tool_result(
            "compare_periods",
            json.dumps(first_result),
            {"name": "hyp", "date_col": "date", "metrics": "amount"},
            "provider-reused-id",
            structured_data=first_result,
        )
        second_receipt = loop._record_turn_tool_result(
            "compare_periods",
            json.dumps(second_result),
            {"name": "hyp", "date_col": "date", "metrics": "amount"},
            "provider-reused-id",
            structured_data=second_result,
        )
        result = json.loads(record_evidence_record(json.dumps(_payload(tool_calls=["compare_periods"]))))

    assert "error" not in result
    record = state.evidence_records[0]
    assert record["tool_receipt_ids"] == [first_receipt, second_receipt]
    assert len({source["result_ref"] for source in record["computed_statistics_sources"]}) == 2


def test_repeated_identical_result_can_bind_each_receipt_sharing_one_detail_file():
    """Identical immutable results may share storage without merging receipts."""
    loop = AgentLoop(client=object(), session_id="repeated-identical-result")
    state = AnalysisSessionState(session_id="repeated-identical-result")
    loop.context.analysis_state = state
    loop.context.turn_state = TurnExecutionState()
    structured_result = {
        "period_a": {"range": ["2026-09-01", "2026-09-01"]},
        "period_b": {"range": ["2026-09-02", "2026-09-02"]},
        "combined": {"row_count": 2},
        "metrics": {"amount": {"period_a": 10, "period_b": 20, "diff": 10}},
    }

    with use_agent_context(loop.context):
        first_receipt = loop._record_turn_tool_result(
            "compare_periods",
            json.dumps(structured_result),
            {"name": "hyp", "date_col": "date", "metrics": "amount"},
            "provider-reused-id",
            structured_data=structured_result,
        )
        second_receipt = loop._record_turn_tool_result(
            "compare_periods",
            json.dumps(structured_result),
            {"name": "hyp", "date_col": "date", "metrics": "amount"},
            "provider-reused-id",
            structured_data=structured_result,
        )
        result = json.loads(record_evidence_record(json.dumps(_payload(tool_calls=["compare_periods"]))))

    assert "error" not in result
    record = state.evidence_records[0]
    assert record["tool_receipt_ids"] == [first_receipt, second_receipt]
    assert len(record["computed_statistics_sources"]) == 2
    assert {source["receipt_id"] for source in record["computed_statistics_sources"]} == {
        first_receipt,
        second_receipt,
    }
    assert len({source["result_ref"] for source in record["computed_statistics_sources"]}) == 1


def test_evidence_uses_current_recompute_without_erasing_old_receipt():
    loop = AgentLoop(client=object(), session_id="evidence-recompute-version")
    state = AnalysisSessionState(session_id=loop.session_id)
    loop.context.analysis_state = state
    loop.context.turn_state = TurnExecutionState()
    args = {"name": "versioned_sales", "operation": "group_aggregate"}

    with use_agent_context(loop.context):
        workspace.add("versioned_sales", pd.DataFrame({"amount": [20]}))
        workspace.derive("versioned_sales", "versioned_sum_v1", pd.DataFrame({"amount_sum": [20]}))
        old_id = loop._record_turn_tool_result(
            "transform_data", '{"dataset":"versioned_sum_v1"}', args, "first",
            structured_data={"dataset": "versioned_sum_v1", "amount_sum": 20},
        )
        workspace.archive_version("versioned_sales")
        workspace.add("versioned_sales", pd.DataFrame({"amount": [110]}))
        workspace.derive("versioned_sales", "versioned_sum_v2", pd.DataFrame({"amount_sum": [110]}))
        new_id = loop._record_turn_tool_result(
            "transform_data", '{"dataset":"versioned_sum_v2"}', args, "second",
            structured_data={"dataset": "versioned_sum_v2", "amount_sum": 110},
        )
        payload = _payload(tool_calls=["transform_data"])
        payload["dataset"] = "versioned_sum_v2"
        result = json.loads(record_evidence_record(payload))
        assert "error" not in result
        assert state.evidence_records[-1]["tool_receipt_ids"] == [new_id]
        assert [item["id"] for item in state.tool_receipts] == [old_id, new_id]

        payload["tool_receipt_ids"] = [old_id]
        rejected = json.loads(record_evidence_record(payload))
        assert rejected["error_type"] == "stale_data_binding"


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

def test_receipt_binding_and_plan_binding_survive_a_turn_state_replan():
    loop = AgentLoop(client=object(), session_id="receipt-survives-replan")
    state = AnalysisSessionState(session_id="receipt-survives-replan")
    state.set_analysis_plan({"id": "plan_r07", "goal": "trend"})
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
    assert record["plan_id"] == "plan_r07"
    assert record["tool_receipt_ids"] == [first_receipt, second_receipt]


@pytest.mark.parametrize("route", ["invoke", "process"])
@pytest.mark.parametrize("next_dataset", ["sales", "other"])
@pytest.mark.parametrize("change_source", [False, True])
def test_normal_dispatch_receipt_keeps_the_producing_step_when_tool_advances_tasks(tmp_path, monkeypatch, route, next_dataset, change_source, _upstream=False):
    from copy import deepcopy
    from data_agent.config import get_config
    from data_agent.session.task_manager import task_manager as manager
    from data_agent.agent.analysis_plan_contracts import STAGE3C0B_CONTRACT_VERSION
    from data_agent.tools.analysis_flow import commit_analysis_plan
    from data_agent.tools.registry import registry
    from data_agent.llm.client import ToolCall, Response
    from data_agent.tools import discover_tools
    discover_tools()
    monkeypatch.setattr(get_config(), "sessions_dir", tmp_path / "sessions")
    monkeypatch.setattr(manager,'_dir',tmp_path/'tasks')
    monkeypatch.setattr(manager,'_next_id_val',0)
    loop = AgentLoop(client=object(), session_id="dispatch-step-" + route)
    loop.context.workspace.add("sales", pd.DataFrame({"amount": [2, 3]}))
    loop.context.workspace.add("other", pd.DataFrame({"amount": [40, 50]}))
    loop.context.workspace.save_meta(loop.session_id)
    for dataset in ('sales','other'):
        loop.context.workspace.persist_dataset(loop.session_id,dataset)
    state = loop.context.analysis_state
    state.dataset_contracts = [{"dataset": "sales", "id": "c_sales"}, {"dataset": "other", "id": "c_other"}]
    raw_plan = {"contract_version": STAGE3C0B_CONTRACT_VERSION, "requirement_revision": 0,
        "goal": "Inspect current sales and explain limitations", "visualization_strategy": [],
        "method_plan": [{"step_id": name, "goal": name, "dataset_inputs": ["sales" if name == "measure" else next_dataset],
            "combination_mode": "independent", "expected_output": name,
            "evidence_requirements": [name], "required_evidence_step_ids": [] if name == "measure" else ["measure"],
            "required_deliveries": [{"requirement_id": "rq_fixture", "kind": "measurement", "label": "describe_dataset:0" if name == "measure" else name, "scope": {"datasets": ['sales' if name == 'measure' else next_dataset], "quantity": "rows" if name == "measure" else "mean", **({"metrics":["amount"]} if name != "measure" else {})}}]}
            for name in ["measure", "explain"]]}
    with use_agent_context(loop.context):
        loop._reset_turn_tracking()
        loop.messages.append({'role':'user','request_id':'receipt-original-'+route,'content':raw_plan['goal']})
        loop._auto_save()
        from data_agent.agent.request_context import ensure_request_root, request_source_view
        from data_agent.agent.publication.turns import RequestFrame
        from tests.support.execution_authorization import authorize_existing_request
        root=ensure_request_root(loop)
        permission=authorize_existing_request(loop,permitted=('start_analysis','describe_dataset'))
        assert permission.requests[0]['current_request']['text']==raw_plan['goal']
        loop._publication_request_source=request_source_view(loop)
        frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
        business=loop._invoke_tool(ToolCall('receipt-business','start_analysis',
            {'datasets':sorted({'sales',next_dataset})}),0,frame)
        assert not any(event.get('type') in {'error','tool_issue','suspended'} for event in business),business
        root=ensure_request_root(loop)
        assert root['business_requirement_id']==root['id']
        bound_plan=deepcopy(raw_plan)
        upstream_steps=[]
        if _upstream:
            # A real, independently checked other-source count is the prior producer. No
            # completed task, dependency or receipt is fabricated by setup.
            loop._publication_request_source=request_source_view(loop)
            frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
            prior=loop._invoke_tool(ToolCall('prior-count','describe_dataset',
                {'name':'other','record_count':True,'sum_columns':[]}),0,frame)
            assert not any(event.get('type') in {'error','tool_issue','suspended'} for event in prior),prior
            prior_receipt=state.tool_receipts[-1]
            prior_task=manager.get(prior_receipt['task_id'])
            assert prior_task['status']=='completed'
            assert prior_task['analysis_plan_id']==state.analysis_plan['id']
            prior_products=resolve_native_products(session_id=loop.session_id,receipt_id=prior_receipt['id'])[0]
            assert any(product['value']==2 and product['target']['statistic']=='rows'
                and product['target']['dataset']=='other' for product in prior_products)
            upstream_steps=deepcopy(state.analysis_plan['method_plan'])
            assert len(upstream_steps)==1
            # Continue the original host plan. A new plan ID creates new tasks
            # and cannot inherit completion merely from the same step name.
            bound_plan['id']=state.analysis_plan['id']
            bound_plan['method_plan'][0]['required_evidence_step_ids']=[upstream_steps[0]['step_id']]
        for step in bound_plan['method_plan']:
            for delivery in step['required_deliveries']:
                delivery['requirement_id']=root['id']
        bound_plan['method_plan']=upstream_steps+bound_plan['method_plan']
        bound_plan['requirement_revision']=state.requirement_revision
        if _upstream:
            import hashlib
            from pathlib import Path
            from data_agent.agent.publication.contracts import ContractError
            from data_agent.session.history import list_artifacts
            original_receipt_sha=prior_receipt['plan_sha256']
            session_dir=get_config().sessions_resolved/loop.session_id
            manifest_file=session_dir/'artifacts.json'
            manifest_original=manifest_file.read_bytes()
            registered=next(a for a in list_artifacts(loop.session_id) if a['type']=='analysis_plan')
            plan_file=session_dir.joinpath(*Path(registered['path']).parts[2:])
            plan_original=plan_file.read_bytes()
            assert registered['sha256']=='sha256:'+hashlib.sha256(plan_original).hexdigest()
            assert json.loads(plan_original)['plan_sha256']==original_receipt_sha
            task_originals={p.name:p.read_bytes() for p in manager.dir.glob('*.json')}
            before_projection=deepcopy((state.analysis_plan,state.answer_requirements,state.requirement_revision))
            upstream_rejections=[]
            # All failures challenge the real original owner/file and current
            # step. No old-plan loader, projection or completion is fabricated.
            for fault in ('unregistered_original_plan','tampered_original_plan','changed_upstream_step'):
                candidate=deepcopy(bound_plan)
                if fault=='unregistered_original_plan':
                    manifest_file.write_text(json.dumps([a for a in list_artifacts(loop.session_id)
                        if a['id']!=registered['id']]),encoding='utf-8')
                elif fault=='tampered_original_plan':
                    plan_file.write_bytes(b'{}')
                else:
                    candidate['method_plan'][0]['expected_output']+=' changed execution step'
                try:
                    with pytest.raises(ContractError) as rejected:
                        commit_analysis_plan(candidate)
                    assert rejected.value.code=='workflow_completion_binding'
                    upstream_rejections.append({'fault':fault,'code':rejected.value.code})
                finally:
                    plan_file.write_bytes(plan_original)
                    manifest_file.write_bytes(manifest_original)
                assert (state.analysis_plan,state.answer_requirements,state.requirement_revision)==before_projection
                assert {p.name:p.read_bytes() for p in manager.dir.glob('*.json')}==task_originals
                assert prior_receipt['plan_sha256']==original_receipt_sha
            matching_guard_rejections=_qualify_original_task_method_matching_guards(
                loop,manager,prior_task,prior_receipt,bound_plan,monkeypatch)
            upstream_projections=[]
            actual_projection=manager._task_delivery_projection
            def observe_upstream_projection(task):
                projection=actual_projection(task)
                if (task.get('id')==prior_task['id'] and task.get('status')=='completed'
                        and task.get('plan_sha256')!=original_receipt_sha):
                    assert projection and all(p['gap'] is None for p in projection.values())
                    pending=deepcopy(task);pending['status']='pending'
                    assert actual_projection(pending)=={}
                    assert prior_receipt['plan_sha256']==original_receipt_sha
                    upstream_projections.append({'current_task_plan_sha256':task['plan_sha256'],
                        'original_receipt_plan_sha256':original_receipt_sha,
                        'projection':deepcopy(projection),'pending_projection':{}})
                return projection
            monkeypatch.setattr(manager,'_task_delivery_projection',observe_upstream_projection)
        plan_result = commit_analysis_plan(bound_plan)['plan']
    assert "error" not in plan_result, plan_result
    observed=[]
    original_execute = registry.execute
    def execute_and_advance(name, arguments):
        if name == "describe_dataset":
            # Observe the real host producer after admission, before execution;
            # the normal native path may replace an old mechanical step ID.
            producing=deepcopy(manager.get(loop.context.workspace_scope.task_id))
            following=next(step for step in state.analysis_plan['method_plan'] if step['step_id']=='explain')
            current_step=next(step for step in state.analysis_plan['method_plan'] if step['step_id']==producing['step_id'])
            observed.append({'task':producing,'plan_sha256':state.analysis_plan['plan_sha256'],
                             'dependencies':list(following['required_evidence_step_ids']),
                             'upstream':list(current_step['required_evidence_step_ids'])})
        result = original_execute(name, arguments)
        if name == "describe_dataset":
            if change_source:
                loop.context.workspace.add("sales", pd.DataFrame({"amount": [200, 300]}))
            assert manager.update(producing["id"], status="completed") is None
            assert loop.context.workspace_scope.step_id == producing['step_id']
        return result
    monkeypatch.setattr(registry, "execute", execute_and_advance)
    # The independent original first-step oracle is rows, not a full profile
    # that could also compute the later mean before its dependency is ready.
    call = ToolCall(id="step-call", name="describe_dataset", arguments={"name": "sales",'record_count':True,'sum_columns':[]})
    with use_agent_context(loop.context):
        from data_agent.agent.publication.contracts import ContractError
        from data_agent.agent.publication.turns import RequestFrame
        from data_agent.agent.request_context import request_source_view
        from data_agent.llm.client import bind_request_frame
        # Dispatch owns the authoritative refresh after the real plan commit.
        # A fixture must not expand its previous producer's immutable scope.
        loop._publication_request_source=request_source_view(loop)
        frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round())
        loop._active_request_frame=frame
        with bind_request_frame(frame):response=Response(tool_calls=[call])
        def dispatch():
            if route=='invoke':return loop._invoke_tool(call,0,response.request_frame)
            return list(loop._process_tool_calls(response,round_num=1))
        if change_source:
            with pytest.raises(ContractError,match='持久核验'):dispatch()
        else:dispatch()
        assert len(observed)==1,loop.messages
        producing=observed[0]['task']
        # A moved delivery must preserve the original producer→dependent edge;
        # merely ending on explain would conceal a dropped prerequisite.
        assert observed[0]['dependencies']==[producing['step_id']]
        assert observed[0]['upstream']==[step['step_id'] for step in upstream_steps]
        from data_agent.agent.publication.products import collect_products
        dispatch_projection=manager._task_delivery_projection(producing)
        dispatch_gaps=collect_products(state,loop.session_id)[2]
    assert state.tool_receipts, loop.messages
    receipt = state.tool_receipts[-1]
    assert receipt["tool_name"] == "describe_dataset", loop.messages
    assert loop.context.workspace_scope.step_id == (producing['step_id'] if change_source else "explain"), (dispatch_projection,dispatch_gaps)
    assert receipt["step_id"] == producing['step_id']
    assert receipt["task_id"] == producing["id"]
    assert receipt["plan_sha256"] == observed[0]['plan_sha256']
    assert receipt["required_delivery_ids"] == producing["required_delivery_ids"]
    root=next(r for r in state.answer_requirements if r.get('request_root') and r.get('source_message_ref')==frame.request_id)
    assert receipt['requirement_ids']==list(dict.fromkeys([root['id'],*producing['requirement_ids']]))
    assert set(producing['requirement_ids']).issubset(receipt['requirement_ids'])
    assert (receipt["scope_fingerprint"] != loop.context.workspace_scope.fingerprint) == (not change_source)
    if next_dataset == "other" and not change_source:
        assert loop.context.workspace.get_data_identity("sales") == {}
    with use_agent_context(loop.context):
        if change_source:
            assert "sales" not in receipt["data_identities"]
            with pytest.raises(ValueError):
                resolve_native_products(session_id=loop.session_id, receipt_id=receipt["id"])[0]
        else:
            assert receipt["data_identities"]["sales"]["version_id"]
            products=resolve_native_products(session_id=loop.session_id, receipt_id=receipt["id"])[0]
            assert any(product['value']==2 and product['target']['statistic']=='rows' for product in products)
    if _upstream:
        assert upstream_projections and len(upstream_rejections)==3
        assert prior_receipt['plan_sha256']==original_receipt_sha
        assert plan_file.read_bytes()==plan_original and manifest_file.read_bytes().startswith(b'[')
        current_registered=next(a for a in list_artifacts(loop.session_id) if a['id']==registered['id'])
        assert current_registered==registered
        assert manager.get(prior_task['id'])['status']=='completed'
        (tmp_path/'upstream-proof-regressions.json').write_text(json.dumps({
            'actual_other_rows':2,'original_receipt':prior_receipt,'original_plan_raw_sha256':hashlib.sha256(plan_original).hexdigest(),
            'rejections':upstream_rejections,'matching_guard_rejections':matching_guard_rejections,
            'current_completed_projections':upstream_projections},ensure_ascii=False,indent=2),encoding='utf-8')


def test_native_producer_transfer_keeps_a_real_completed_upstream_requirement(tmp_path,monkeypatch):
    test_normal_dispatch_receipt_keeps_the_producing_step_when_tool_advances_tasks(
        tmp_path,monkeypatch,route='invoke',next_dataset='other',change_source=False,_upstream=True)


def _qualify_original_task_method_matching_guards(loop, manager, prior_task, prior_receipt, bound_plan, monkeypatch):
    """Actual matching-filter witness; no source/receipt/task success fabrication."""
    from copy import deepcopy
    from data_agent.tools.analysis_flow import commit_analysis_plan
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.request_requirements import business_receipt_current, receipt_input_identities
    from data_agent.agent.publication import runtime as publication_runtime
    from data_agent.tools.registry import registry
    import json
    state=loop.context.analysis_state
    original_receipt=json.dumps(prior_receipt,sort_keys=True)
    original_state=deepcopy((state.analysis_plan,state.answer_requirements,state.requirement_revision))
    original_tasks={p.name:p.read_bytes() for p in manager.dir.glob('*.json')}
    witnessed=[]
    for fault in ('explicit_method_mismatch','explicit_parameter_mismatch'):
        candidate=deepcopy(bound_plan)
        original_step=candidate['method_plan'][0]
        assert original_step['step_id']==prior_receipt['step_id']
        if fault=='explicit_method_mismatch':
            original_step['method']='detect_data_quality'
            original_step['method_parameters']={'name':'other'}
        else:
            original_step['method']='describe_dataset'
            original_step['method_parameters']={'name':'other','record_count':True,'sum_columns':['amount']}
        definition=registry.get(original_step['method'])
        assert definition is not None and not definition.argument_errors(original_step['method_parameters'])
        actual_projection=manager._task_delivery_projection
        actual_collect=_owner_data_agent_agent_publication_products.collect_products
        offered_products=[];target_calls=[]
        def observe_products(*args,**kwargs):
            result=actual_collect(*args,**kwargs)
            offered_products.append(deepcopy(result[0]))
            return result
        def observe_projector(task):
            if task.get('id')!=prior_task['id']:
                return actual_projection(task)
            current=state.analysis_plan
            step=next(s for s in current['method_plan'] if s['step_id']==task['step_id'])
            assert task['session_id']==loop.session_id
            assert task['analysis_plan_id']==current['id']==prior_receipt['plan_id']
            assert task['plan_sha256']==current['plan_sha256']
            assert task['step_id']==prior_receipt['step_id'] and task['id']==prior_receipt['task_id']
            assert sorted(task['required_delivery_ids'])==sorted(d['id'] for d in step['required_deliveries'])
            assert sorted(task['requirement_ids'])==step['requirement_ids']
            assert set(task['requirement_ids'])<=set(prior_receipt['requirement_ids'])
            assert not prior_receipt.get('exploration_only') and task['status']=='completed'
            assert business_receipt_current(state,prior_receipt)
            for name,identity in receipt_input_identities(prior_receipt).items():
                assert loop.context.workspace._receipt_identity_matches(name,identity)
                assert loop.context.workspace._publication_persisted_identity_matches(name,identity)
            parameters=step['method_parameters']
            params_match=all(prior_receipt['arguments'].get(k)==v for k,v in parameters.items())
            if fault=='explicit_method_mismatch':
                assert step['method']=='detect_data_quality' and prior_receipt['tool_name']=='describe_dataset'
                assert params_match
            else:
                assert step['method']==prior_receipt['tool_name']=='describe_dataset'
                assert not params_match and prior_receipt['arguments']['sum_columns']==[]
                assert parameters['sum_columns']==['amount']
            before_collect=len(offered_products)
            result=actual_projection(task)
            offered=[c for group in offered_products[before_collect:] for c in group]
            assert any(c['value']==2 and c['target'].get('statistic')=='rows'
                and any(b['receipt_id']==prior_receipt['id'] for b in c['basis_refs']) for c in offered)
            assert result=={}
            target_calls.append(dict(fault=fault,current_plan_sha256=current['plan_sha256'],
                step=deepcopy(step),actual_receipt_id=prior_receipt['id'],projection=result))
            return result
        with monkeypatch.context() as observers:
            observers.setattr(_owner_data_agent_agent_publication_products,'collect_products',observe_products)
            observers.setattr(manager,'_task_delivery_projection',observe_projector)
            with pytest.raises(ContractError) as caught:
                commit_analysis_plan(candidate)
        assert caught.value.code=='workflow_completion_binding'
        assert target_calls,'Earlier refusal is not a matching producer/parameter guard witness'
        assert (state.analysis_plan,state.answer_requirements,state.requirement_revision)==original_state
        assert {p.name:p.read_bytes() for p in manager.dir.glob('*.json')}==original_tasks
        assert json.dumps(prior_receipt,sort_keys=True)==original_receipt
        witnessed.extend(target_calls)
    assert {row['fault'] for row in witnessed}=={'explicit_method_mismatch','explicit_parameter_mismatch'}
    return witnessed
