from tests.support.hypothesis_cases import declared_revenue_candidates
from tests.test_trusted_publication_semantics import engine
from data_agent.agent.analysis_state import AnalysisSessionState
from data_agent.agent.hypotheses import (
    hydrate_hypothesis_refs,
    persist_hypothesis_set,
    update_hypotheses_from_evidence,
)


def _state() -> AnalysisSessionState:
    state = AnalysisSessionState(session_id="hypothesis_tests", data_state="data_loaded")
    state.dataset_contracts = [{
        "id": "contract_sales",
        "dataset": "sales",
        "quality": {"status": "ready", "score": 96},
        "field_roles": {
            "date": ["date"],
            "metrics": ["revenue", "orders"],
            "rate_metrics": ["conversion_rate"],
            "dimensions": ["channel"],
        },
        "supported_analyses": ["period_compare", "trend"],
    }]
    return state








def test_hypothesis_set_persists_as_artifact_and_hydrates(tmp_path, monkeypatch):
    from data_agent.config import get_config

    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    hypothesis_set = declared_revenue_candidates(_state())

    ref = persist_hypothesis_set("hyp_persist", hypothesis_set)
    hydrated = hydrate_hypothesis_refs([ref])

    assert ref["count"] == 4
    assert hydrated[0]["hypotheses"][0]["claim"] == hypothesis_set["hypotheses"][0]["claim"]


def test_update_hypotheses_from_evidence_marks_supported_and_inconclusive():
    hypothesis_set = declared_revenue_candidates(_state())
    first = hypothesis_set["hypotheses"][0]
    evidence = [{
        "id": "ev_1",
        "claim": first["claim"],
        "result_summary": "The observed evidence matches the first hypothesis.",
    }]

    updated = update_hypotheses_from_evidence(hypothesis_set, evidence)

    # Contract update (P1 / D08 / H04): text overlap alone is a candidate
    # association, never a support relation. Original requirement marked the
    # hypothesis "supported" from token overlap; the confirmed product
    # principle keeps it undetermined until a structured relation exists.
    assert updated["hypotheses"][0]["status"] == "proposed"
    assert updated["hypotheses"][0]["related_evidence_ids"] == []
    assert updated["hypotheses"][0]["supporting_evidence_ids"] == []
    assert updated["hypotheses"][1]["status"] == "proposed"
    assert updated["status_summary"].get("supported") is None
    assert updated["status_summary"]["proposed"] >= 1


# ── P1 (D08): prevent false hypothesis upgrades (H01–H05) ──


def _evidence(evidence_id: str, claim: str, **overrides) -> dict:
    record={"id":evidence_id,"claim":claim,"result_summary":claim,"dataset":"sales","business_requirement_id":"component_original_business"}
    record.update(overrides)
    return record


def test_h01_negated_claim_text_does_not_mark_supported():
    hypothesis_set = declared_revenue_candidates(_state())
    first = hypothesis_set["hypotheses"][0]
    negated = f"It is false that {first['claim']}"

    updated = update_hypotheses_from_evidence(
        hypothesis_set,
        [_evidence("ev_negated", negated)],
    )

    hypothesis = updated["hypotheses"][0]
    assert hypothesis["status"] != "supported"
    assert hypothesis["supporting_evidence_ids"] == []


def test_h02_identical_text_from_other_dataset_is_not_related():
    hypothesis_set = declared_revenue_candidates(_state())
    first = hypothesis_set["hypotheses"][0]

    updated = update_hypotheses_from_evidence(
        hypothesis_set,
        [_evidence("ev_other_dataset", first["claim"], dataset="orders")],
    )

    hypothesis = updated["hypotheses"][0]
    assert hypothesis["status"] != "supported"
    assert hypothesis["supporting_evidence_ids"] == []
    assert hypothesis["related_evidence_ids"] == []


def test_h03_same_dataset_evidence_from_other_plan_is_not_related():
    state = _state()
    hypothesis_set = declared_revenue_candidates(state)
    first = hypothesis_set["hypotheses"][0]

    updated = update_hypotheses_from_evidence(
        hypothesis_set,
        [_evidence("ev_other_plan", first["claim"], business_requirement_id="other_business")],
    )

    hypothesis = updated["hypotheses"][0]
    assert hypothesis["status"] != "supported"
    assert hypothesis["supporting_evidence_ids"] == []
    assert hypothesis["related_evidence_ids"] == []


def test_h04_pure_text_overlap_cannot_choose_a_hypothesis_identity():
    hypothesis_set = declared_revenue_candidates(_state())
    first = hypothesis_set["hypotheses"][0]

    updated = update_hypotheses_from_evidence(
        hypothesis_set,
        [_evidence("ev_text_only", first["claim"])],
    )

    hypothesis = updated["hypotheses"][0]
    assert hypothesis["status"] == "proposed"
    assert hypothesis["related_evidence_ids"] == []
    assert hypothesis["supporting_evidence_ids"] == []
    assert hypothesis["conflicting_evidence_ids"] == []


def test_h05_stale_supporting_ids_do_not_survive_recompute():
    hypothesis_set = declared_revenue_candidates(_state())
    stale = dict(hypothesis_set["hypotheses"][0])
    stale["status"] = "supported"
    stale["supporting_evidence_ids"] = ["ev_gone"]
    hypothesis_set["hypotheses"][0] = stale

    updated = update_hypotheses_from_evidence(hypothesis_set, [])

    hypothesis = updated["hypotheses"][0]
    assert hypothesis["status"] != "supported"
    assert hypothesis["supporting_evidence_ids"] == []


def test_supported_hypothesis_demotes_when_evidence_becomes_unrelated():
    hypothesis_set = declared_revenue_candidates(_state())
    stale = dict(hypothesis_set["hypotheses"][0])
    stale["status"] = "supported"
    stale["supporting_evidence_ids"] = ["ev_gone"]
    hypothesis_set["hypotheses"][0] = stale

    updated = update_hypotheses_from_evidence(
        hypothesis_set,
        [_evidence("ev_unrelated", "Conversion funnel improved markedly")],
    )

    hypothesis = updated["hypotheses"][0]
    assert hypothesis["status"] != "supported"
    assert hypothesis["supporting_evidence_ids"] == []
    assert "ev_gone" not in hypothesis.get("related_evidence_ids", [])


# ── P5 (D08/D09): structured hypothesis evidence relations (H06–H09, H12) ──


def _relation_evidence(
    evidence_id: str,
    hypothesis_id: str,
    relation: str,
    metric: str,
    observed: str,
    *,
    delta: float,
    claim: str = "structured measurement",
    dataset: str = "sales",
    method: str = "period compare",
):
    return {
        "id": evidence_id,
        "business_requirement_id":"component_original_business",
        "claim": claim,
        "result_summary": claim,
        "dataset": dataset,
        "method": method,
        "measurements": [{
            "metric": metric,
            "definition": f"{metric} aggregated per period",
            "value": max(abs(delta), 1),
            "unit": "currency",
            "grain": "period",
            "population_scope": "all records",
            "time_scope": "2026-08",
            "method": method,
            "denominator": "period days",
            "limitations": [],
            "delta": delta,
        }],
        "competing_hypotheses": [{
            "hypothesis_id": hypothesis_id,
            "relation": relation,
            "metric": metric,
            "observed": observed,
        }],
    }


def test_matching_model_measurement_without_tool_value_does_not_decide_hypothesis():
    hypothesis_set = declared_revenue_candidates(_state())
    primary = hypothesis_set["hypotheses"][0]
    record = _relation_evidence(
        "ev_unverified", primary["id"], "supports", "revenue", "increased", delta=112,
        claim="Revenue increased between compared periods.",
    )

    updated = update_hypotheses_from_evidence(hypothesis_set, [record])

    assert updated["hypotheses"][0]["status"] == "inconclusive"
    assert updated["hypotheses"][0]["supporting_evidence_ids"] == []
    assert updated["hypotheses"][0]["relation_candidates"][0]["evidence_id"] == "ev_unverified"
    assert updated["hypotheses"][0]["evidence_relations"] == []


def test_receipt_value_and_version_verify_measurements_without_authorizing_statement_truth(engine,tmp_path,monkeypatch):
    import hashlib,json
    from copy import deepcopy
    from decimal import Decimal
    import pandas as pd

    from tests.support.publication_inputs import persist_original_data,verified_dispatch_original
    from tests.support.source_units import unit_request,external_source_write
    from tests.support.publication_runtime import native_tool_receipt
    from tests.support.hypothesis_cases import revenue_candidates
    from tests.test_r3_comparison_host_claims import _tamper
    from data_agent.agent.hypotheses import receipt_verified_hypothesis_measurements,receipt_verified_descriptive_directions
    loop,cfg=engine;ctx=loop.context;state=ctx.analysis_state
    frame=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'revenue':[10,15,20]})
    persist_original_data(loop,'sales',frame)
    unit_request(loop,'Compare revenue between September 1 and 3 and inspect the original trend; no causal proof.')
    rid,result=native_tool_receipt(loop,'registry','compare_periods',{'name':'sales','date_col':'day','metrics':'revenue','period_a':'2026-09-01~2026-09-01','period_b':'2026-09-03~2026-09-03'})
    assert rid and result['metrics']['revenue']['diff']==10
    _,proposed=native_tool_receipt(loop,'registry','propose_hypotheses',{'data':'sales','candidates':revenue_candidates()})
    hypothesis_set=proposed['hypothesis_set'];primary=hypothesis_set['hypotheses'][0]
    receipt=next(r for r in state.tool_receipts if r['id']==rid);verified_dispatch_original(loop,receipt)
    def annotated(receipt,evidence_id,delta,metric='revenue'):
        record=_relation_evidence(evidence_id,primary['id'],'supports',metric,'increased',delta=delta)
        record['business_requirement_id']=hypothesis_set['business_requirement_id']
        record['tool_receipt_ids']=[receipt['id']]
        record['result_bindings']=[{'receipt_id':receipt['id'],'result_sha256':receipt['structured_result_sha256'],'data_identities':deepcopy(receipt['data_identities'])}]
        return record
    record=annotated(receipt,'ev_receipt',10)
    verified=receipt_verified_hypothesis_measurements(state,[record])
    assert Decimal(verified['ev_receipt']['revenue']['value'])==Decimal(10)
    other=deepcopy(record);other['business_requirement_id']='unrelated_business'
    assert receipt_verified_hypothesis_measurements(state,[other])=={}
    updated=update_hypotheses_from_evidence(hypothesis_set,[record],verified_measurements=verified)
    assert updated['hypotheses'][0]['status']=='inconclusive' and updated['hypotheses'][0]['evidence_relations']==[]
    for args in [{'name':'sales','date_col':'day','value_col':'revenue'},{'name':'sales'}]:
        tid,trend=native_tool_receipt(loop,'registry','analyze_time_series',args)
        assert tid and trend['trend']['slope']==5
        tr=next(r for r in state.tool_receipts if r['id']==tid);verified_dispatch_original(loop,tr)
        trend_record=annotated(tr,'ev_trend',5);trend_record['measurements'][0].pop('delta');trend_record['measurements'][0]['value']=5
        trend_verified=receipt_verified_hypothesis_measurements(state,[trend_record])
        assert Decimal(trend_verified['ev_trend']['revenue']['value'])==Decimal(5)
        wrong=deepcopy(trend_record);wrong['measurements']=[{'metric':'trend_slope_per_day','value':5}]
        wrong['competing_hypotheses']=[{'hypothesis_id':primary['id'],'relation':'supports','metric':'trend_slope_per_day','observed':'increased'}]
        directions=receipt_verified_descriptive_directions(state,[wrong])
        assert directions and Decimal(directions['ev_trend']['revenue']['value'])==Decimal(5)
        resolved=update_hypotheses_from_evidence(hypothesis_set,[wrong],verified_directions=directions)
        assert resolved['hypotheses'][0]['status']=='inconclusive' and not resolved['hypotheses'][0]['evidence_relations']
        assert resolved['hypotheses'][0]['relation_candidates'][0]['metric']=='trend_slope_per_day'
        before=deepcopy(tr);raw=(cfg.sessions_resolved/loop.session_id/tr['detail_ref']['path']).read_bytes()
        try:
            tr['arguments']['value_col']='other'
            assert receipt_verified_descriptive_directions(state,[wrong])=={}
            assert receipt_verified_hypothesis_measurements(state,[trend_record])=={}
            tr.clear();tr.update(deepcopy(before))
            forged=deepcopy(trend);forged['trend']['slope']=999
            _tamper(loop,cfg,tid,forged)
            forged_record=annotated(tr,'ev_forged',999)
            assert receipt_verified_hypothesis_measurements(state,[forged_record])=={}
        finally:
            tr.clear();tr.update(before);(cfg.sessions_resolved/loop.session_id/tr['detail_ref']['path']).write_bytes(raw)
        assert receipt_verified_descriptive_directions(state,[wrong])==directions
    causal=deepcopy(trend_record);causal['competing_hypotheses']=[{'hypothesis_id':hypothesis_set['hypotheses'][1]['id'],'relation':'supports','metric':'revenue','observed':'increased'}]
    causal['method']='causal'
    assert update_hypotheses_from_evidence(hypothesis_set,[causal],verified_measurements=trend_verified)['hypotheses'][1]['status']!='supported'
    record['measurements'][0]['delta']=99
    assert receipt_verified_hypothesis_measurements(state,[record])=={}
    record['measurements'][0]['delta']=10
    external_source_write(loop,'sales',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'revenue':[100,150,200]}))
    assert receipt_verified_hypothesis_measurements(state,[record])=={}
    assert receipt_verified_descriptive_directions(state,[wrong])=={}


def _verified_unit_stub(*records):
    """Supply already-verified host values to exercise the pure relation rule."""
    return {
        record["id"]: {
            measurement["metric"]: {
                "value": measurement["delta"],
                "direction": "increased" if measurement["delta"] > 0 else "decreased" if measurement["delta"] < 0 else "flat",
                "receipt_id": f"tr_{record['id']}",
            }
            for measurement in record["measurements"]
        }
        for record in records
    }


class TestHypothesisRelations:

    def test_h06_structured_support_is_retained_as_annotation_until_semantic_review(self):
        state = _state()
        hypothesis_set = declared_revenue_candidates(state)
        primary = hypothesis_set["hypotheses"][0]

        record = _relation_evidence(
            "ev_h06", primary["id"], "supports", "revenue", "increased",
            delta=112, claim="Revenue increased between the compared periods.",
        )
        updated = update_hypotheses_from_evidence(
            hypothesis_set, [record], verified_measurements=_verified_unit_stub(record),
        )

        hypothesis = updated["hypotheses"][0]
        assert hypothesis["status"] == "inconclusive"
        assert hypothesis["supporting_evidence_ids"] == []
        assert hypothesis["evidence_relations"] == []
        relation = hypothesis["relation_candidates"][0]
        assert relation["evidence_id"] == "ev_h06"
        assert relation["relation"] == "supports"
        assert relation["metric"] == "revenue"

    def test_h07_refutation_proposal_and_missing_evidence_both_leave_truth_open(self):
        hypothesis_set = declared_revenue_candidates(_state())
        primary = hypothesis_set["hypotheses"][0]

        record = _relation_evidence(
            "ev_flat", primary["id"], "refutes", "revenue", "flat",
            delta=0, claim="Revenue was flat between the compared periods.",
        )
        refuted = update_hypotheses_from_evidence(
            hypothesis_set, [record], verified_measurements=_verified_unit_stub(record),
        )
        assert refuted["hypotheses"][0]["status"] == "inconclusive"
        assert refuted["hypotheses"][0]["conflicting_evidence_ids"] == []
        assert refuted["hypotheses"][0]["relation_candidates"][0]["evidence_id"] == "ev_flat"

        # “无支持”不能充当反证：没有任何结构化关系时假设保持未决
        open_set = declared_revenue_candidates(_state())
        untouched = update_hypotheses_from_evidence(open_set, [
            _evidence("ev_none", "unrelated descriptive text"),
        ])
        assert untouched["hypotheses"][0]["status"] != "refuted"

    def test_h08_both_proposals_are_preserved_without_automatic_contested_truth(self):
        hypothesis_set = declared_revenue_candidates(_state())
        primary = hypothesis_set["hypotheses"][0]

        records = [
            _relation_evidence("ev_up", primary["id"], "supports", "revenue", "increased",
                               delta=112, claim="Revenue increased."),
            _relation_evidence("ev_flat", primary["id"], "refutes", "revenue", "flat",
                               delta=0, claim="Revenue was flat in the matched window."),
        ]
        updated = update_hypotheses_from_evidence(
            hypothesis_set, records, verified_measurements=_verified_unit_stub(*records),
        )

        hypothesis = updated["hypotheses"][0]
        assert hypothesis["status"] == "inconclusive"
        assert hypothesis["supporting_evidence_ids"] == []
        assert hypothesis["conflicting_evidence_ids"] == []
        assert {r["evidence_id"] for r in hypothesis["relation_candidates"]}=={"ev_up","ev_flat"}

    def test_h09_annotation_identity_is_independent_of_language(self):
        set_en = declared_revenue_candidates(_state())
        set_zh = declared_revenue_candidates(_state())
        primary_en = set_en["hypotheses"][0]
        primary_zh = set_zh["hypotheses"][0]

        english = _relation_evidence(
            "ev_en", primary_en["id"], "supports", "revenue", "increased",
            delta=112, claim="Revenue increased between the compared periods.",
        )
        chinese = _relation_evidence(
            "ev_zh", primary_zh["id"], "supports", "revenue", "increased",
            delta=112, claim="对比周期内收入上升。",
        )
        updated_en = update_hypotheses_from_evidence(
            set_en, [english], verified_measurements=_verified_unit_stub(english),
        )
        updated_zh = update_hypotheses_from_evidence(
            set_zh, [chinese], verified_measurements=_verified_unit_stub(chinese),
        )

        assert updated_en["hypotheses"][0]["status"] == updated_zh["hypotheses"][0]["status"] == "inconclusive"

    def test_descriptive_relation_cannot_support_causal_alternative(self):
        hypothesis_set = declared_revenue_candidates(_state())
        causal = hypothesis_set["hypotheses"][1]  # “因为订单量变化导致收入变化”

        updated = update_hypotheses_from_evidence(hypothesis_set, [
            _relation_evidence(
                "ev_orders", causal["id"], "supports", "orders", "increased",
                delta=40, claim="Orders increased between periods.",
            ),
        ])

        hypothesis = updated["hypotheses"][1]
        assert hypothesis["status"] != "supported"
        assert hypothesis["supporting_evidence_ids"] == []

    def test_h12_prompt_brief_marks_open_alternatives_without_fabricated_exclusion(self):
        from data_agent.agent.hypotheses import hypotheses_prompt_brief

        state = _state()
        hypothesis_set = declared_revenue_candidates(state)
        primary = hypothesis_set["hypotheses"][0]
        record = _relation_evidence(
            "ev_h12", primary["id"], "supports", "revenue", "increased",
            delta=112, claim="Revenue increased between the compared periods.",
        )
        updated = update_hypotheses_from_evidence(
            hypothesis_set, [record], verified_measurements=_verified_unit_stub(record),
        )
        state.hypothesis_sets = [{
            "id": updated["id"],
            "dataset": updated["dataset"],
            "route": updated["route"],
            "count": len(updated["hypotheses"]),
            "artifact_path": "",
            "_hydrated_for_test": updated,
        }]

        brief = hypotheses_prompt_brief(state, hydrated=[updated])

        assert updated["hypotheses"][0]["status"]=="inconclusive"
        assert primary["id"] in brief
        assert "未决" in brief or "inconclusive" in brief
        assert "区分" in brief
        assert "已排除" not in brief


import pytest


@pytest.mark.parametrize('case',[
    'H01_negated','H04_text_only','H05_stale_summary','H06_proposed_support',
    'H07_proposed_refutation','H08_support_then_refute','H08_refute_then_support',
    'H09_english','H09_chinese','causal_annotation','wrong_metric','wrong_measurement',
])
def test_original_annotations_leave_full_statements_for_the_one_actual_review(engine,tmp_path,case):
    """Original H annotations remain proposals along the real result/AA chain."""
    import json
    from copy import deepcopy
    import pandas as pd
    from tests.support.hypothesis_cases import revenue_candidates
    from tests.support.publication_inputs import load_original_input
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt,_NativeProductModel
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.component_drafts import component_snapshot,component_candidate,persist_component_answer
    from data_agent.agent.hypotheses import hydrate_hypothesis_refs
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.facts import load_execution_binding
    loop,cfg=engine
    source=cfg.workspace_resolved/'inbox'/'original-revenue.csv';source.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame({'date':pd.date_range('2026-09-01',periods=3),
        'revenue':[10,15,20],'orders':[1,2,3],'conversion_rate':[.1,.2,.3],
        'channel':['A','B','A']}).to_csv(source,index=False)
    rid,result=load_original_input(loop,source,'sales');assert rid and result['status']=='loaded',result
    original='比较sales在九月一日与九月三日的revenue，保留完整竞争解释及未决边界；研究备注不能替代真实检验。'
    root=native_operation_request(loop,original,[])
    declare_goal_deliveries(loop,[(root['id'],'hypothesis',{'datasets':['sales'],'metrics':['revenue']})])
    rid,result=native_tool_receipt(loop,'registry','start_analysis',{'datasets':['sales']});assert rid,result
    candidates=revenue_candidates()
    rid,result=native_tool_receipt(loop,'registry','propose_hypotheses',{'data':'sales','candidates':candidates})
    assert rid and result['status']=='registered',result
    registered=deepcopy(result['hypothesis_set']);state=loop.context.analysis_state
    primary=registered['hypotheses'][1 if case=='causal_annotation' else 0]
    if case=='H05_stale_summary':state.hypothesis_sets[-1]['status_summary']={'supported':4}
    args={'name':'sales','date_col':'date','metrics':'revenue',
        'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-03~2026-09-03'}
    measured,result=native_tool_receipt(loop,'registry','compare_periods',args)
    assert measured and result['metrics']['revenue']['diff']==10,result
    receipt=next(r for r in state.tool_receipts if r['id']==measured)
    assert load_execution_binding(loop.context,receipt)['method']=='compare_periods'
    phrase=('It is false that '+primary['claim'] if case=='H01_negated' else
            '对比周期内收入上升。' if case=='H09_chinese' else
            'Conversion funnel improved markedly' if case=='H04_text_only' else primary['claim'])
    relations=[] if case in {'H01_negated','H04_text_only','H05_stale_summary'} else [{
        'hypothesis_id':primary['id'],'relation':'refutes' if case=='H07_proposed_refutation' else 'supports',
        'metric':'orders' if case=='wrong_metric' or case=='causal_annotation' else 'revenue','observed':'increased'}]
    if case.startswith('H08_'):
        other=dict(relations[0],relation='refutes',observed='flat')
        relations=[relations[0],other] if case=='H08_support_then_refute' else [other,relations[0]]
    note={'claim':phrase,'dataset':'sales','method':'causal' if case=='causal_annotation' else 'compare_periods',
        'tool_calls':['compare_periods'],'tool_receipt_ids':[measured],'result_summary':phrase,
        'limitations':['描述性观察不能建立因果。'],'confidence':'high',
        'measurements':[{'metric':'revenue','delta':99 if case=='wrong_measurement' else 112,
                        'value':212,'direction':'increased'}], 'competing_hypotheses':relations}
    note_id,saved=native_tool_receipt(loop,'registry','record_evidence_record',{'record_json':note})
    assert note_id and saved.get('evidence_id'),saved
    actual=hydrate_hypothesis_refs(state.hypothesis_sets)[-1]
    assert all(actual[key]==value for key,value in registered.items())
    assert all(h['status']=='proposed' and not h['supporting_evidence_ids'] and not h['conflicting_evidence_ids']
               for h in actual['hypotheses'])
    assert state.evidence_records[-1]['competing_hypotheses']==relations
    declaration={'kind':'hypothesis','scope':{'datasets':['sales'],'metrics':['revenue']}}
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration],
        expected_result_available=False)
    reviewer.review_hypotheses.update(c['statement'] for c in candidates)
    reviewer.hypothesis_relations={c['statement']:'unresolved' for c in candidates}
    loop.auxiliary_llm_client=reviewer
    snapshot=component_snapshot(loop)
    body,error=component_candidate(loop,snapshot=snapshot,sections=[])
    assert error is None,error
    assert persist_component_answer(loop,{'role':'assistant'},body) is None
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    public={row['ref']:row for row in answer['render_trace'] if row['kind']=='hypothesis'}
    assert set(public)=={h['id'] for h in registered['hypotheses']}
    assert all(row['relation']=='unresolved' and row['semantic_reviewed'] for row in public.values())
    assert all(c['statement'] in answer['body'] for c in candidates)
    assert not any(c['target'].get('statistic')=='hypothesis_status' for c in answer['source_snapshot']['claims'])
    assert len(reviewer.audit_requests)==1
    assert read_answer(loop.session_id,state.accepted_answers[-1])['body']==body
