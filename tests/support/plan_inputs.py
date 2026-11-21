"""Plan fixtures register a real canonical user goal before invoking the tool."""
from copy import deepcopy
import uuid
from tests.support.publication_inputs import requirement_fixture, install_requirement_fixtures
from data_agent.session.history import push_message, load_canonical_history


def component_record(loop, source_ref, *, source_start, source_end, semantic_kind,
                     business_scope, attributes=None):
    """Construct one explicit component input from canonical original bytes."""
    from data_agent.agent.request_context import _source
    from tests.support.publication_inputs import requirement_fixture
    loop._auto_save()
    history=load_canonical_history(loop.session_id)
    content=_source(history,source_ref)
    return requirement_fixture(loop.session_id,history,source_ref,content[source_start:source_end],
        semantic_kind=semantic_kind,business_scope=business_scope,source_start=source_start,
        attributes=attributes)


def declare_component_requirements(loop, records):
    """Install fixed component inputs, without interpreting request changes."""
    from data_agent.agent.request_requirements import target_datasets
    from tests.support.publication_inputs import install_requirement_fixtures
    state=loop.context.analysis_state
    ids=install_requirement_fixtures(state,records)
    for req in state.answer_requirements:
        if req['id'] not in ids:continue
        identities={name:identity for name in target_datasets(req)
            if (identity:=loop.context.workspace._publication_data_identity(name))}
        if req.get('source_binding',{}).get('status')=='pending':
            req['source_binding']['initial_data_identities']=identities
        else:req.setdefault('source_data_identities',{}).update(identities)
    loop.context.turn_requirement_ids=ids
    loop.context.requirement_revision=state.requirement_revision
    state.save()
    return ids


def bind_plan_fixture(state, plan):
    plan = deepcopy(plan)
    reference = "plan-fixture-" + uuid.uuid4().hex
    existing = next((r for r in state.answer_requirements if r.get("source_message_ref", "").startswith("plan-fixture-")), None)
    if existing is None:
        content = plan["goal"]
        push_message(state.session_id, {"role": "user", "content": content, "request_id": reference})
        history = load_canonical_history(state.session_id)
        rid=install_requirement_fixtures(state,[requirement_fixture(state.session_id,history,reference,content,
            semantic_kind='result',business_scope={})])[0]
    else:
        rid = existing["id"]
    plan["requirement_revision"] = state.requirement_revision
    for step in plan["method_plan"]:
        for delivery in step["required_deliveries"]:
            if set(delivery)=={"id"}: continue
            delivery["requirement_id"] = rid
            if "scope" not in delivery:
                from data_agent.agent.analysis_plan_contracts import OPEN_KINDS
                delivery["scope"]={} if delivery["kind"] in OPEN_KINDS else {"datasets":step["dataset_inputs"]}
                if delivery["kind"]=="measurement": delivery["scope"]["quantity"]="rows"
    return plan


def declare_goal_deliveries(loop, specs):
    """Tests declare their independent business oracle before executing tools.

    Each spec is (canonical requirement ID, typed delivery kind, business scope).
    This setup uses the actual plan validator and current host source identity;
    it does not convert an old runtime selector or infer goals from results.
    """
    from data_agent.agent.analysis_plan_contracts import validate_analysis_plan_contract
    from data_agent.agent.request_requirements import target_datasets
    state=loop.context.analysis_state
    declarations=[{"requirement_id":rid,"kind":kind,"scope":deepcopy(scope),"label":rid+" / "+", ".join(scope.get("datasets",[]))+" / "+str(i)} for i,(rid,kind,scope) in enumerate(specs)]
    existing=[d for r in state.answer_requirements if r.get("lifecycle_status")=="active" for d in r.get("necessary_deliveries",[])]
    declarations=existing+declarations
    datasets=sorted({n for d in declarations for n in d["scope"].get("datasets",[])})
    # Pure fixture planning does not create tasks; real dispatch integration
    # tests exercise the registered plan tool and authoritative task projection.
    raw={"contract_version":"stage3c0b.v2","requirement_revision":state.requirement_revision,"goal":"Explicit test business deliveries",
        "method_plan":[{"step_id":"fixture", "goal":"Measure declared test goals","expected_output":"Declared deliveries",
            "dataset_inputs":datasets,"combination_mode":"independent" if datasets else "synthesis",
            "evidence_requirements":["receipt"],"required_deliveries":declarations}],"visualization_strategy":[]}
    result=validate_analysis_plan_contract(raw,answer_requirements=state.answer_requirements,requirement_revision=state.requirement_revision)
    assert result.ok, result
    state.answer_requirements=result.requirements
    state.analysis_plan=result.plan
    for req in state.answer_requirements:
        expected=req.setdefault("source_data_identities",{})
        for name in target_datasets(req):
            identity=loop.context.workspace._publication_data_identity(name)
            if identity and name not in expected: expected[name]=identity
    # Isolated execution still needs the real immutable plan registration.
    # It grants no workflow task or normal AgentLoop admission by itself.
    from data_agent.tools.analysis_flow import _write_analysis_artifact
    _write_analysis_artifact('analysis_plan', result.plan)
    return [d for d in result.plan["method_plan"][0]["required_deliveries"] if d["id"] not in {e["id"] for e in existing}]


def comparison_goal_deliveries(dataset, metrics, period_a, period_b):
    """Freeze the original test question's windows before any tool executes.

    Inputs are the independent fixture oracle, never a returned producer scope.
    Numeric columns, original data and all arithmetic assertions stay unchanged.
    """
    return [{'kind':'measurement','scope':{
        'datasets':[dataset], 'quantity':quantity,
        'parameters':{'period_a':period_a,'period_b':period_b},
        **({'metrics':list(metrics)} if quantity in {'sum','difference','relative_change'} else {})}}
        for quantity in ['sum','difference','relative_change','rows','calendar_days']]


def annotate_then_reconcile(manager, session_id, evidence):
    """Component witness: recorded research does not substitute for tool receipts."""
    from data_agent.agent.context import get_current_context
    from data_agent.agent.analysis_state import AnalysisSessionState
    context = get_current_context()
    state = (context.analysis_state if context is not None and context.session_id == session_id and context.analysis_state is not None
             else AnalysisSessionState(session_id=session_id))
    recorded = state.add_evidence_record(evidence)
    assert all(recorded[key] == value for key, value in evidence.items())
    return manager.reconcile_deliveries(session_id)
