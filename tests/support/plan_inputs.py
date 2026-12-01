"""Independent canonical user obligations for component and native tests."""
from copy import deepcopy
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


def declare_goal_deliveries(loop, specs):
    """Tests declare their independent business oracle before executing tools.

    Each spec is (canonical requirement ID, typed delivery kind, business scope).
    This setup uses the public kind/scope normalizer and current source identity;
    it does not convert an old runtime selector or infer goals from results.
    """
    from data_agent.agent.delivery_contracts import normalize_delivery
    declarations=[normalize_delivery({'requirement_id':rid,'kind':kind,'scope':deepcopy(scope),
        'label':rid+' / '+', '.join(scope.get('datasets',[]))+' / '+str(i)}) for i,(rid,kind,scope) in enumerate(specs)]
    install_declared_deliveries(loop,declarations)
    return declarations


def install_declared_deliveries(loop,declarations):
    """Register this test's own declared deliveries; write no retired product field.

    The obligation ledger that once carried ``request_obligations`` and
    ``necessary_deliveries`` left production with P1-01 (0 references remain),
    and the live carrier is the receipt's ``execution_deliveries``, written by
    each producer's own ``declare`` callable when the tool actually runs.
    A test that declares an independent business oracle therefore needs its own
    register, kept on the fixture's loop, with the same accumulation the
    product used to have: a declaration is appended once and never replaces an
    earlier one, and re-declaring an existing id keeps that delivery unchanged.
    Readers take the accumulated list from :func:`declared_unit_deliveries`.
    """
    from data_agent.agent.request_requirements import target_datasets
    state=loop.context.analysis_state
    register=declared_deliveries(loop)
    for req in state.answer_requirements:
        owned=[d for d in declarations if d['requirement_id']==req['id']]
        if owned:
            current=register.setdefault(req['id'],[])
            for delivery in owned:
                if delivery['id'] not in {d['id'] for d in current}:
                    current.append(deepcopy(delivery))
        expected=req.setdefault('source_data_identities',{})
        for name in sorted(set(target_datasets(req))|{n for d in owned for n in d['scope'].get('datasets',())}):
            identity=loop.context.workspace._publication_data_identity(name)
            if identity and name not in expected:expected[name]=identity
    state.save()


def declared_deliveries(loop):
    """The fixture's accumulated declared deliveries, one list per requirement.

    Kept on the loop and mirrored by session id so support helpers that only
    receive a snapshot can read the same register. Nothing here enters product
    state or a saved file.
    """
    register=getattr(loop,'_declared_deliveries',None)
    if register is None:
        register={}
        loop._declared_deliveries=register
    session_id=getattr(loop,'session_id',None)
    if session_id:
        _SESSION_REGISTERS[session_id]=register
    return register


_SESSION_REGISTERS={}


def declared_unit_deliveries(loop,requirement_id):
    """Every delivery this fixture declared for one requirement, in order."""
    return list(declared_deliveries(loop).get(requirement_id, ()))


def declared_unit_deliveries_for_session(session_id,requirement_id):
    """The same accumulation, read by session for snapshot-only support helpers."""
    return list((_SESSION_REGISTERS.get(session_id) or {}).get(requirement_id, ()))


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
