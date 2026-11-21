from tests.support.plan_inputs import annotate_then_reconcile
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from tests.support.review_observation import observe_review
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from data_agent.tools.analysis_flow import commit_analysis_plan
import json
from copy import deepcopy
from tests.test_trusted_publication_semantics import engine
from data_agent.agent.analysis_plan_contracts import (
    STAGE3C0B_CONTRACT_VERSION,
    validate_analysis_plan_contract,
)
from data_agent.agent.workflow_projection import project_plan_to_workflow_tasks
from data_agent.session.task_manager import TaskManager


def _validated_plan():
    result = validate_analysis_plan_contract(
        {
            "requirement_revision": 0,
        "contract_version": STAGE3C0B_CONTRACT_VERSION,
            "goal": "Analyze independent game files.",
            "method_plan": [
                {
                    "step_id": "step_banner",
                    "goal": "Analyze banner metrics.",
                    "dataset_inputs": ["banner"],
                    "combination_mode": "independent",
                    "expected_output": "Banner evidence",
                    "required_deliveries": [{
                        'requirement_id': 'rq_plan_fixture',
                        'kind': 'measurement',
                        'label': 'Analyze banner metrics.: Banner evidence'
                    , "scope": {"datasets": ['banner'], "quantity": "rows"}}],
                "evidence_requirements": ["click_rate"],
                },
                {
                    "step_id": "step_synthesis",
                    "goal": "Synthesize verified evidence.",
                    "dataset_inputs": [],
                    "combination_mode": "synthesis",
                    "expected_output": "Synthesis",
                    "required_deliveries": [{
                        'requirement_id': 'rq_plan_fixture',
                        'kind': 'interpretation',
                        'label': 'Synthesize verified evidence.: Synthesis'
                    , "scope": {}}],
                "evidence_requirements": ["summary"],
                    "required_evidence_step_ids": ["step_banner"],
                },
            ],
        },
        dataset_contracts=[{"dataset": "banner", "id": "contract_banner"}],
    )
    assert result.ok
    return result.plan


def test_projector_carries_stage3c0b_bindings(tmp_path):
    manager = TaskManager(tasks_dir=tmp_path)
    plan = _validated_plan()

    result = project_plan_to_workflow_tasks(
        manager,
        plan,
        session_id="s1",
        project_name="p1",
        source="analysis_plan",
    )

    assert result["created"] == 1
    tasks = manager.list_active_for_scope(session_id="s1", project_name="p1")
    banner = next(task for task in tasks if task["step_id"] == "step_banner")
    assert banner["analysis_plan_id"] == plan["id"]
    assert banner["dataset_inputs"] == ["banner"]
    assert banner["dataset_contract_ids"] == ["contract_banner"]
    assert banner["combination_mode"] == "independent"
    assert banner["evidence_requirements"] == ["click_rate"]
    assert len(tasks) == 1
    assert plan["method_plan"][1]["required_deliveries"][0]["kind"] == "interpretation"
    assert result["started_task_id"] == banner["id"]
    assert result["current_step"] == {
        "step_id": "step_banner", "dataset_inputs": ["banner"],
        "combination_mode": "independent",
    }
    assert banner["status"] == "in_progress"



def test_projector_starts_exactly_one_of_multiple_ready_steps(tmp_path):
    manager = TaskManager(tasks_dir=tmp_path)
    result = validate_analysis_plan_contract(
        {
            "requirement_revision": 0,
        "contract_version": STAGE3C0B_CONTRACT_VERSION,
            "goal": "Analyze two independent files.",
            "method_plan": [
                {
                    "step_id": "step_a",
                    "goal": "Analyze A.",
                    "dataset_inputs": ["a"],
                    "combination_mode": "independent",
                    "expected_output": "A evidence",
                    "required_deliveries": [{
                        'requirement_id': 'rq_plan_fixture',
                        'kind': 'measurement',
                        'label': 'Analyze A.: A evidence'
                    , "scope": {"datasets": ['a'], "quantity": "rows"}}],
                "evidence_requirements": ["a_metric"],
                },
                {
                    "step_id": "step_b",
                    "goal": "Analyze B.",
                    "dataset_inputs": ["b"],
                    "combination_mode": "independent",
                    "expected_output": "B evidence",
                    "required_deliveries": [{
                        'requirement_id': 'rq_plan_fixture',
                        'kind': 'measurement',
                        'label': 'Analyze B.: B evidence'
                    , "scope": {"datasets": ['b'], "quantity": "rows"}}],
                "evidence_requirements": ["b_metric"],
                },
            ],
        },
        dataset_contracts=[
            {"dataset": "a", "id": "contract_a"},
            {"dataset": "b", "id": "contract_b"},
        ],
    )
    assert result.ok

    projected = project_plan_to_workflow_tasks(
        manager, result.plan, session_id="s1", project_name="p1",
    )
    tasks = manager.list_active_for_scope(session_id="s1", project_name="p1")

    assert projected["started_task_id"] == tasks[0]["id"]
    assert len([task for task in tasks if task["status"] == "in_progress"]) == 1


def test_evidence_completion_atomically_advances_to_next_ready_step(engine, monkeypatch):
    from data_agent.agent.publication.turns import RequestFrame
    from data_agent.agent.request_context import ensure_request_root, request_source_view
    from data_agent.llm.client import ToolCall
    from data_agent.tools.data_io import _record_trust_workflow
    from data_agent.tools.registry import registry
    from data_agent.session.task_manager import task_manager as manager
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import encode
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.rendered_text import has_numeric_literal
    loop,_=engine
    state=loop.context.analysis_state
    original_data=loop.context.workspace.get('orders').copy(deep=True)
    original_request='计算记录数和均值'
    # C17: one canonical question/root. Its independent rows12/mean15 oracle
    # is checked in the existing review, never a second legacy goal owner.
    loop._reset_turn_tracking()
    loop.messages.append({'role':'user','request_id':'workflow-original','content':original_request})
    loop._auto_save()
    root=ensure_request_root(loop)
    original_requirement_id=root['id']
    assert len(state.answer_requirements)==1 and root['original_text']==original_request
    assert not root.get('necessary_deliveries') and not root.get('confirmed_necessary_scope')

    def dispatch(current,name,arguments,call_id):
        current._publication_request_source=request_source_view(current)
        frame=RequestFrame.capture(current,tools=current._tools_for_current_round())
        current._active_request_frame=frame
        before={r['id'] for r in current.context.analysis_state.tool_receipts}
        events=current._invoke_tool(ToolCall(call_id,name,arguments),0,frame)
        assert not [e for e in events if e.get('type') in {'error','tool_issue','suspended'}],events
        new=[r for r in current.context.analysis_state.tool_receipts if r['id'] not in before]
        return new[-1] if new else None

    _record_trust_workflow(session_id=loop.session_id,state=state,dataset='orders',df=original_data,
        applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    ensure_request_root(loop)
    permission=authorize_existing_request(loop,permitted=('start_analysis','describe_dataset'))
    assert permission.requests[0]['current_request']['text']==original_request
    dispatch(loop,'start_analysis',{'datasets':['orders']},'workflow-business')
    root=ensure_request_root(loop)
    assert root['original_text']==original_request and root['business_requirement_id']==root['id']
    assert root['source_data_identities']['orders']==loop.context.workspace._publication_data_identity('orders')
    # These are the producer's execution declarations, not additional user
    # obligations. The amount description also produces the independently
    # checked mean; its declared sum must not become a new necessary goal.
    raw_plan={'contract_version':STAGE3C0B_CONTRACT_VERSION,
        'requirement_revision':state.requirement_revision,'goal':original_request,
        'visualization_strategy':[],
        'method_plan':[{
            'step_id':step_id,'goal':goal,'dataset_inputs':['orders'],
            'combination_mode':'independent','expected_output':goal,
            'evidence_requirements':['原来源和真实回执'],
            'required_evidence_step_ids':dependencies,
            'required_deliveries':[{'requirement_id':root['id'],'kind':'measurement',
                'label':'describe_dataset:0','scope':scope}],
        } for step_id,goal,dependencies,scope in (
            ('rows','记录数',[],{'datasets':['orders'],'quantity':'rows'}),
            ('mean','amount均值',['rows'],{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}),
        )]}
    output=commit_analysis_plan(raw_plan)
    assert 'error' not in output,output
    assert len(state.answer_requirements)==1 and ensure_request_root(loop)['id']==original_requirement_id
    assert not ensure_request_root(loop).get('necessary_deliveries')
    initial=manager.list_active_for_scope(session_id=loop.session_id)
    assert len(initial)==2
    first=next(t for t in initial if t['step_id']=='rows')
    second=next(t for t in initial if t['step_id']=='mean')
    assert annotate_then_reconcile(manager, loop.session_id, {'claim':'completed','confidence':'high'})==[]
    assert manager.update(first['id'],status='completed') is None
    assert manager.update(second['id'],status='in_progress') is None
    actual_execute=registry.execute
    producers=[]
    def observe_producer(name,arguments):
        if name=='describe_dataset':
            task=deepcopy(manager.get(loop.context.workspace_scope.task_id))
            producers.append(task)
            assert task['status']=='in_progress'
        return actual_execute(name,arguments)
    monkeypatch.setattr(registry,'execute',observe_producer)
    rows=dispatch(loop,'describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]},'workflow-rows')
    assert rows['task_id']==producers[0]['id'] and rows['step_id']==producers[0]['step_id']
    assert manager.get(producers[0]['id'])['status']=='completed'
    assert manager.get(first['id'])['status']=='superseded'
    current_second=manager.get(second['id'])
    assert current_second['status']=='in_progress' and current_second['required_evidence_step_ids']==[rows['step_id']]
    first_snapshot=component_snapshot(loop).as_dict()
    assert [r['id'] for r in first_snapshot['requirements']]==[original_requirement_id]
    assert not state.accepted_answers and not getattr(loop,'_publication_audit_used',False)
    assert any(c['value']==12 and c['target'].get('statistic')=='rows' for c in first_snapshot['claims'])
    assert not any(c['target'].get('statistic')=='mean' for c in first_snapshot['claims'])
    mean=dispatch(loop,'describe_dataset',{'name':'orders','sum_columns':['amount']},'workflow-mean')
    assert mean['task_id']==producers[1]['id'] and mean['step_id']==producers[1]['step_id']
    assert producers[1]['required_evidence_step_ids']==[rows['step_id']]
    assert manager.get(producers[1]['id'])['status']=='completed'
    assert manager.get(second['id'])['status']=='superseded'
    active=manager.list_active_for_scope(session_id=loop.session_id)
    assert len(active)==2 and all(t['status']=='completed' for t in active)
    final=component_snapshot(loop).as_dict()
    assert [r['id'] for r in final['requirements']]==[original_requirement_id]
    assert {c['target']['statistic']:c['value'] for c in final['claims']
        if c['target'].get('statistic') in {'rows','mean'}}=={'rows':12,'mean':15.0}
    selected={statistic:next(c for c in final['claims'] if c['target'].get('statistic')==statistic
        and (statistic=='rows' or c['target'].get('metric')=='amount')) for statistic in ('rows','mean')}
    class CompleteWorkflowReview(_NativeProductModel):
        def observe_host_review(self,request):
            super().observe_host_review(request)
            part,=[p for p in request['parts'] if p.get('request_root')]
            # This fixed author checks wiring against the original test oracle;
            # it does not establish natural semantic quality or new method truth.
            assert part['text']==original_request
            assert [row['source_request'] for row in request['requirements'] if row['id']==original_requirement_id]==[original_request]
            assert part['requirement_ids']==[original_requirement_id]
            checks=[]
            for phrase,statistic,value in (('记录数','rows',12),('均值','mean',15.0)):
                start=original_request.index(phrase)
                claim=next(c for c in request['claims'] if c['id']==selected[statistic]['id'])
                assert claim['value']==value and claim['target']['statistic']==statistic
                assert claim['id'] in part['support_refs']
                checks.append({'source':{'start':start,'end':start+len(phrase)},
                    'kind':'result','outcome':'satisfied','support_refs':[claim['id']],
                    'reason':'Frozen original question oracle; actual same-source native measurement is retained.'})
            self.coverage_checks=deepcopy(checks)


    reviewer=CompleteWorkflowReview('',None,None,{},[],expected_root_kind='result',
        expected_result_available=True,authorization_permissions='none')
    loop.auxiliary_llm_client=reviewer
    raw=encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[original_requirement_id],
        'parts':[{'kind':'claim','ref':selected[statistic]['id']} for statistic in ('rows','mean')]}]})
    with observe_review(reviewer):
        body,error=component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(raw).get('sections', []))
    assert len(reviewer.host_review_requests)==1
    assert error is None and len(reviewer.audit_requests)==1
    assert not reviewer.authorization_requests
    assert has_numeric_literal(body,12) and has_numeric_literal(body,15.0)
    assert persist_component_answer(loop,{'role':'assistant'},body) is None
    assert len(state.accepted_answers)==1
    answer=read_answer(loop.session_id,state.accepted_answers[0])
    assert answer['body']==body and answer['audit_status']=='reviewed'
    assert len(answer['requirement_outcomes'])==1
    assert answer['requirement_outcomes'][0]['requirement_id']==original_requirement_id
    assert answer['requirement_outcomes'][0]['status']=='answered'
    retained_checks=[check for trace in answer['render_trace'] for check in trace.get('obligation_checks',[])]
    assert len(reviewer.coverage_checks)==2  # Two independent original numerical witnesses remain.
    assert retained_checks and all(c['outcome']=='satisfied' for c in retained_checks)
    for expected in reviewer.coverage_checks:
        assert any(actual['source']['start']<=expected['source']['start']<expected['source']['end']<=actual['source']['end']
            and set(expected['support_refs'])<=set(actual['support_refs']) for actual in retained_checks)
    assert {ref for check in retained_checks for ref in check['support_refs']}=={c['id'] for c in selected.values()}
    assert {trace['ref'] for trace in answer['render_trace']
        if trace['kind']=='claim' and trace['disposition']=='accepted'}=={c['id'] for c in selected.values()}
    assert len(state.answer_requirements)==1 and state.answer_requirements[0]['id']==original_requirement_id
    assert not state.answer_requirements[0].get('necessary_deliveries')
    assert not state.answer_requirements[0].get('confirmed_necessary_scope')


def test_python_workflow_outputs_remain_replayable_without_professional_completion(engine):
    """The original Python branch gets its own fresh, authoritative context."""
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.publication.turns import RequestFrame
    from data_agent.agent.request_context import ensure_request_root, request_source_view
    from data_agent.agent.publication.products import collect_products
    from data_agent.llm.client import ToolCall
    from data_agent.tools.data_io import _record_trust_workflow
    from data_agent.session.task_manager import task_manager as manager
    from tests.support.execution_authorization import authorize_existing_request
    loop,_=engine
    state=loop.context.analysis_state
    original_request='计算记录数和均值'
    original_data=loop.context.workspace.get('orders').copy(deep=True)
    # The two original programs remain real, replayable outputs, without
    # replacing a completed positive case's active synthesis context.
    first_arguments={"inputs":["orders"],"outputs":[{"key":"record_count","kind":"table"}],"code":"result={'record_count':{'rows':int(len(get_dataset('orders')))}}"}
    second_arguments={"inputs":["orders"],"outputs":[{"key":"mean_amount","kind":"table"}],"code":"result={'mean_amount':{'mean':float(get_dataset('orders')['amount'].mean())}}"}
    _record_trust_workflow(session_id=loop.session_id,state=state,dataset='orders',df=original_data,
        applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    loop._reset_turn_tracking()
    loop.messages.append({'role':'user','request_id':'workflow-python-original','content':original_request})
    loop._auto_save()
    loop._prepare_analysis_turn(original_request)  # Actual per-turn discovery and physical budget owner.
    ensure_request_root(loop)
    permission=authorize_existing_request(loop,permitted=('start_analysis','tool_search','run_python'))
    assert permission.requests[0]['current_request']['text']==original_request
    def dispatch(name,arguments,call_id):
        loop._publication_request_source=request_source_view(loop)
        frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round())
        loop._active_request_frame=frame
        before={r['id'] for r in state.tool_receipts}
        events=loop._invoke_tool(ToolCall(call_id,name,arguments),0,frame)
        assert not [e for e in events if e.get('type') in {'error','tool_issue','suspended'}],events
        new=[r for r in state.tool_receipts if r['id'] not in before]
        return new[-1] if new else None
    dispatch('start_analysis',{'datasets':['orders']},'python-business')
    dispatch('tool_search',{'keyword':'run_python'},'python-discovery')
    for arguments,expected,key in ((first_arguments,{'rows':12},'record_count'),
                                   (second_arguments,{'mean':15.0},'mean_amount')):
        receipt=dispatch('run_python',arguments,'python-'+key)
        assert receipt and receipt['arguments']==arguments
        _,_,raw,_=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])
        assert raw['result_data']=={key:expected}
        assert raw['dataset_reads']==raw['inputs']==['orders'] and raw['outputs']==arguments['outputs']
        assert raw['replay']['contract_version']=='sandbox_replay.v1' and raw['replay']['code']==arguments['code']
        assert manager.get(receipt['task_id'])['status']!='completed'
    claims,_,_,_,effects=collect_products(state,loop.session_id)
    assert {c['basis_refs'][0]['result_path'][-1]:c['value'] for c in claims}=={
        'record_count':{'rows':12},'mean_amount':{'mean':15.0}}
    assert all(c['target']['completion_gap']['status']=='evidence_insufficient' for c in claims)
    assert len([e for e in effects if e['action']=='run_python'])==2
    assert not state.accepted_answers


def test_projector_distinguishes_same_subject_steps_by_step_id(tmp_path):
    manager = TaskManager(tasks_dir=tmp_path)
    result = validate_analysis_plan_contract(
        {
            "requirement_revision": 0,
        "contract_version": STAGE3C0B_CONTRACT_VERSION,
            "goal": "Analyze two independent files.",
            "method_plan": [
                {
                    "step_id": "step_banner",
                    "goal": "Analyze conversion metrics.",
                    "dataset_inputs": ["banner"],
                    "combination_mode": "independent",
                    "expected_output": "Banner conversion evidence",
                    "required_deliveries": [{
                        'requirement_id': 'rq_plan_fixture',
                        'kind': 'measurement',
                        'label': 'Analyze conversion metrics.: Banner conversion evidence'
                    , "scope": {"datasets": ['banner'], "quantity": "rows"}}],
                "evidence_requirements": ["conversion_rate"],
                },
                {
                    "step_id": "step_shop",
                    "goal": "Analyze conversion metrics.",
                    "dataset_inputs": ["shop"],
                    "combination_mode": "independent",
                    "expected_output": "Shop conversion evidence",
                    "required_deliveries": [{
                        'requirement_id': 'rq_plan_fixture',
                        'kind': 'measurement',
                        'label': 'Analyze conversion metrics.: Shop conversion evidence'
                    , "scope": {"datasets": ['shop'], "quantity": "rows"}}],
                "evidence_requirements": ["conversion_rate"],
                },
            ],
        },
        dataset_contracts=[
            {"dataset": "banner", "id": "contract_banner"},
            {"dataset": "shop", "id": "contract_shop"},
        ],
    )
    assert result.ok

    projected = project_plan_to_workflow_tasks(
        manager,
        result.plan,
        session_id="s1",
        project_name="p1",
    )

    assert projected["created"] == 2
    tasks = manager.list_active_for_scope(session_id="s1", project_name="p1")
    banner = next(task for task in tasks if task["step_id"] == "step_banner")
    shop = next(task for task in tasks if task["step_id"] == "step_shop")
    assert banner["id"] != shop["id"]
    assert banner["dataset_inputs"] == ["banner"]
    assert banner["dataset_contract_ids"] == ["contract_banner"]
    assert shop["dataset_inputs"] == ["shop"]
    assert shop["dataset_contract_ids"] == ["contract_shop"]


def test_projector_translates_required_evidence_to_task_dependencies(tmp_path):
    manager = TaskManager(tasks_dir=tmp_path)
    plan = _validated_plan()
    delivery = plan["method_plan"][1]["required_deliveries"][0]
    delivery.update(kind="hypothesis", scope={"datasets":["banner"]})
    delivery.pop("id")
    checked=validate_analysis_plan_contract(plan,dataset_contracts=[{"dataset":"banner","id":"contract_banner"}])
    assert checked.ok, checked
    plan=checked.plan

    project_plan_to_workflow_tasks(manager, plan, session_id="s1", project_name="p1")
    tasks = manager.list_active_for_scope(session_id="s1", project_name="p1")
    banner = next(task for task in tasks if task["step_id"] == "step_banner")
    synthesis = next(task for task in tasks if task["step_id"] == "step_synthesis")

    assert synthesis["blockedBy"] == [banner["id"]]
    assert banner["blocks"] == [synthesis["id"]]


def test_projector_reuses_existing_tasks_for_same_stage3c0b_plan(tmp_path, monkeypatch):
    manager = TaskManager(tasks_dir=tmp_path)
    plan = _validated_plan()

    first = project_plan_to_workflow_tasks(
        manager,
        plan,
        session_id="s1",
        project_name="p1",
    )
    assert first["created"] == 1

    second = project_plan_to_workflow_tasks(
        manager,
        plan,
        session_id="s1",
        project_name="p1",
    )

    assert second["created"] == 0
    assert second["reused"] == 1
    assert second["task_ids"] == first["task_ids"]
    tasks = manager.list_active_for_scope(session_id="s1", project_name="p1")
    assert len(tasks) == 1
    assert len([task for task in tasks if task["task_kind"] == "plan_task"]) == 1

    # A projection failure must preserve the prior graph, the allocation
    # cursor, ordinary reminders and another session's independent tasks.
    manager.create("ordinary reminder", session_id="s1", project_name="p1")
    manager.create("foreign task", session_id="other", project_name="p1")
    before = {path.name: path.read_bytes() for path in tmp_path.glob("*.json")}
    next_id = manager._next_id_val
    changed = deepcopy(plan)
    changed["method_plan"][0]["expected_output"] = "Same banner evidence, clarified presentation"
    actual_save = manager._save
    writes = []
    def fail_after_first_write(task):
        writes.append(task["id"])
        if len(writes) == 2:
            raise OSError("controlled graph persistence failure")
        return actual_save(task)
    import pytest
    with monkeypatch.context() as patch:
        patch.setattr(manager, "_save", fail_after_first_write)
        with pytest.raises(OSError, match="controlled graph persistence failure"):
            project_plan_to_workflow_tasks(manager, changed, session_id="s1", project_name="p1")
    assert len(writes) == 2
    assert {path.name: path.read_bytes() for path in tmp_path.glob("*.json")} == before
    assert manager._next_id_val == next_id


def test_projector_rejects_malformed_stage3c0b_without_superseding_active_plan(tmp_path):
    manager = TaskManager(tasks_dir=tmp_path)
    plan = _validated_plan()
    first = project_plan_to_workflow_tasks(
        manager,
        plan,
        session_id="s1",
        project_name="p1",
    )
    active_plan_id = manager.get_active_plan_id("s1", "p1")

    malformed = project_plan_to_workflow_tasks(
        manager,
        {
            "contract_version": STAGE3C0B_CONTRACT_VERSION,
            "goal": "Malformed plan",
        },
        session_id="s1",
        project_name="p1",
    )

    assert malformed["created"] == 0
    assert malformed["error"] == "missing_method_plan"
    assert manager.get_active_plan_id("s1", "p1") == active_plan_id
    tasks = manager.list_active_for_scope(session_id="s1", project_name="p1")
    assert [task["id"] for task in tasks] == first["task_ids"]


def test_projector_rejects_non_object_steps_without_superseding_active_plan(tmp_path):
    manager = TaskManager(tasks_dir=tmp_path)
    plan = _validated_plan()
    first = project_plan_to_workflow_tasks(
        manager,
        plan,
        session_id="s1",
        project_name="p1",
    )
    active_plan_id = manager.get_active_plan_id("s1", "p1")

    malformed = project_plan_to_workflow_tasks(
        manager,
        {
            "requirement_revision": 0,
        "contract_version": STAGE3C0B_CONTRACT_VERSION,
            "goal": "Malformed plan",
            "method_plan": ["not an object"],
        },
        session_id="s1",
        project_name="p1",
    )

    assert malformed == {
        "created": 0,
        "reused": 0,
        "task_ids": [],
        "error": "invalid_method_plan_step",
    }
    assert manager.get_active_plan_id("s1", "p1") == active_plan_id
    tasks = manager.list_active_for_scope(session_id="s1", project_name="p1")
    assert [task["id"] for task in tasks] == first["task_ids"]


def test_task_manager_accepts_failed_terminal_status(tmp_path):
    manager = TaskManager(tasks_dir=tmp_path)
    task = manager.create("analysis", session_id="s1", step_id="step_a")

    updated = manager.update(
        task["id"],
        status="failed",
        result_summary="Dataset contract is stale",
    )

    assert updated["status"] == "failed"
    assert updated["completed_at"] == ""
