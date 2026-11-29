from tests.support.publication_inputs import persist_original_data
from tests.support.component_drafts import component_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""Actual business choices scale only matching current original curve points."""
import json
from copy import deepcopy
import pandas as pd
import pytest
from tests.test_trusted_publication_semantics import engine,execute
from tests.test_trusted_publication_runtime import request,draft
from data_agent.agent.confirmation.runtime import build_action_registry
from data_agent.agent.confirmation.declared_measurements import build_measurement_mapping_candidate
from data_agent.agent.confirmation.service import ConfirmationService
from data_agent.session.history import load_canonical_history
from data_agent.agent.publication.native import resolve_native_products
from data_agent.agent.publication.renderer import claim_text
from data_agent.agent.publication.service import PublicationService
from data_agent.agent.publication.contracts import encode

VALUES=[.55,.42,.31,.24,.18,.13,.10]


def setup_actual(engine,response="fraction",*,scenarios=False):
    loop,cfg=engine
    persist_original_data(loop,"ret_a",pd.DataFrame({"day":range(1,8),"retention":VALUES}))
    specs=[{'kind':k,'scope':{'datasets':['ret_a'],'metrics':['retention']}} for k in ['series','fit']+(['scenario'] if scenarios else [])]
    root=request(loop,"请解释留存序列并判断 D30 证据边界")
    from tests.support.publication_runtime import declare_review_original
    declare_review_original(loop,original=root['original_text'],proposals=specs)
    from tests.support.plan_inputs import declare_goal_deliveries
    declare_goal_deliveries(loop,[(root['id'],spec['kind'],spec['scope']) for spec in specs])
    execute(loop,'start_analysis',{'datasets':['ret_a']})
    current=load_canonical_history(loop.session_id)
    candidate=build_measurement_mapping_candidate(session_id=loop.session_id,turn_id="runtime_turn",workspace=loop.context.workspace,canonical_history=current,
        source_message_ref=root['source_message_ref'],exact_span="留存序列",dataset="ret_a",column="retention",x_column="day",x_start=1,x_end=7)
    assert candidate is not None
    service=ConfirmationService(cfg.sessions_resolved,action_registry=build_action_registry())
    service.request(candidate);version=service.checkpoint(loop.session_id).version
    if response=="skipped": service.skip(loop.session_id,candidate.confirmation_id,version,"scale_skip")
    else: service.respond(loop.session_id,candidate.confirmation_id,response,version,"scale_answer")
    args={"name":"ret_a","x_col":"day","y_col":"retention"}
    if scenarios: args["scenario_points"]=[30]
    rid,result=execute(loop,"curve_fitting",args)
    return loop,cfg,rid,result,candidate


@pytest.mark.parametrize("response,unit,expected",[("fraction","proportion","10%"),("percentage_points","percent","0.1%"),("skipped",None,"单位未知")])
def test_real_confirmation_choice_controls_scale(engine,response,unit,expected):
    loop,_,rid,result,_=setup_actual(engine,response)
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    point=next(c for c in claims if c["basis_refs"][0]["result_path"]==["points",6,"y"])
    assert point["value"]==result["points"][6]["y"]==.1 and point["unit"]==unit
    assert expected in claim_text(point)
    snapshot=component_snapshot(loop)
    from tests.test_trusted_publication_pipeline import accept_all
    reviews=[]
    def review(candidate):reviews.append(candidate);return accept_all(candidate)
    answer=compose_component(PublicationService(snapshot,auditor=review), sections=_component_json.loads(draft(snapshot)).get('sections', [])).as_dict()
    assert len(reviews)==1 and answer["audit_status"]=="reviewed"
    assert ("未声明的单位保持未知。" if unit is None else expected) in answer["body"]
    assert answer["requirement_outcomes"][0]["status"]=="answered"
    assert all(c["value"]==VALUES[c["basis_refs"][0]["result_path"][1]] for c in claims if len(c["basis_refs"][0]["result_path"])==3)


@pytest.mark.parametrize("mutation",["version","column","point"])
def test_stale_or_mismatched_receipt_cannot_inherit_confirmation(engine,mutation):
    loop,_,rid,_,_=setup_actual(engine)
    if mutation=="version":
        from tests.support.source_units import external_source_write
        external_source_write(loop,"ret_a",pd.DataFrame({"day":range(1,8),"retention":VALUES[:-1]+[.2]}),restore=True)
        with pytest.raises(ValueError): resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        return
    if mutation=="column":
        # A new actual result for another column cannot borrow the first choice.
        from tests.support.source_units import changed_original_data
        with changed_original_data(loop,"ret_a",pd.DataFrame({"day":range(1,8),"retention":VALUES,"different":VALUES})) as current:
            request(current,"解释同表另一列different的原留存观测，不沿用retention的单位选择。",[
                {'kind':kind,'scope':{'datasets':['ret_a'],'metrics':['different']}} for kind in ['series','fit']])
            rid,_=execute(current,"curve_fitting",{"name":"ret_a","x_col":"day","y_col":"different"})
            assert all(c["unit"] is None for c in resolve_native_products(session_id=current.session_id,receipt_id=rid)[0])
    else:
        from data_agent.agent.publication.facts import _safe_path
        receipt=loop.context.analysis_state.tool_receipts[-1]
        original=_safe_path(receipt["detail_ref"]["path"])
        payload=json.loads(original.read_text("utf8"));payload["points"]=payload["points"][:-1]
        original.write_text(json.dumps(payload),encoding="utf8")
        with pytest.raises(ValueError): resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]


def test_forged_binding_or_confirmation_context_cannot_gain_coverage(engine):
    loop,cfg,rid,_,candidate=setup_actual(engine)
    snapshot=component_snapshot(loop)
    original=json.loads(draft(snapshot)); forged=deepcopy(original)
    forged["sections"][0]["parts"][0]["unit"]="percent"
    # Unknown model unit fields are rejected by the actual public schema.
    # This component draft is host input: its extra field has no authority to
    # change the confirmed products, body or completion outcome.
    from jsonschema import Draft7Validator
    from data_agent.agent.publication.turns import terminal_tool_definition
    errors=list(Draft7Validator(terminal_tool_definition()['parameters']).iter_errors(
        {'content':[{'product':'an_actual_slot','unit':'percent'}]}))
    assert any(e.validator=='additionalProperties' and 'unit' in e.message for e in errors)
    baseline=compose_component(PublicationService(snapshot),sections=original['sections']).as_dict()
    answer=compose_component(PublicationService(snapshot), sections=_component_json.loads(encode(forged)).get('sections', [])).as_dict()
    assert answer['body']==baseline['body'] and answer['requirement_outcomes']==baseline['requirement_outcomes']
    assert any(o['status']!='answered' for o in answer['requirement_outcomes'])
    assert answer["source_snapshot"]["claims"]==snapshot.as_dict()["claims"]
    from data_agent.agent.confirmation.store import ConfirmationStore
    store=ConfirmationStore(cfg.sessions_resolved,loop.session_id)
    loaded=store.load(); record=loaded.records[candidate.confirmation_id]
    from dataclasses import replace
    from data_agent.agent.confirmation.models import ConfirmationEvent
    changed=replace(record,version=record.version+1,data_version="dv_stale")
    store.append(ConfirmationEvent(event_id="changed_scope",confirmation_id=record.confirmation_id,session_id=loop.session_id,event_type="changed",version=changed.version,occurred_at=record.updated_at,record=changed))
    point=next(c for c in resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0] if c["basis_refs"][0]["result_path"]==["points",6,"y"])
    assert point["unit"] is None and point["value"]==.1
