
from data_agent.session.history import committed_answer_refs
from tests.support.hypothesis_cases import declared_revenue_candidates
from tests.test_trusted_publication_semantics import engine
from data_agent.agent.analysis_state import AnalysisSessionState
from data_agent.agent.hypotheses import hydrate_hypothesis_refs,persist_hypothesis_set
import pytest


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


def test_receipt_value_and_version_verify_measurements_without_authorizing_statement_truth(engine,tmp_path,monkeypatch):
    from copy import deepcopy
    import pandas as pd
    from tests.support.publication_inputs import persist_original_data,verified_dispatch_original
    from tests.support.source_units import unit_request,external_source_write
    from tests.support.publication_runtime import native_tool_receipt
    from tests.support.hypothesis_cases import revenue_candidates
    from tests.test_r3_comparison_host_claims import _tamper
    from data_agent.agent.publication.native import resolve_native_products,resolve_hypothesis_claims
    from data_agent.agent.publication.contracts import ContractError
    loop,cfg=engine;state=loop.context.analysis_state
    persist_original_data(loop,'sales',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'revenue':[10,15,20]}))
    unit_request(loop,'Compare revenue between September 1 and 3 and inspect the original trend; no causal proof.')
    rid,result=native_tool_receipt(loop,'registry','compare_periods',{'name':'sales','date_col':'day','metrics':'revenue',
        'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-03~2026-09-03'})
    assert rid and result['metrics']['revenue']['diff']==10
    proposed,raw=native_tool_receipt(loop,'registry','propose_hypotheses',{'data':'sales','candidates':revenue_candidates()})
    assert proposed,raw
    hypothesis_set=raw['hypothesis_set'];primary=hypothesis_set['hypotheses'][0]
    receipt=next(r for r in state.tool_receipts if r['id']==rid);verified_dispatch_original(loop,receipt)
    actual=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    assert any(c['basis_refs'][0]['result_path']==['metrics','revenue','exact_aggregates','diff'] and c['value']==10 for c in actual)
    record=_relation_evidence('ev_receipt',primary['id'],'supports','revenue','increased',delta=99)
    record.update(business_requirement_id=hypothesis_set['business_requirement_id'],tool_receipt_ids=[rid],
        result_bindings=[{'receipt_id':rid,'result_sha256':receipt['structured_result_sha256'],'data_identities':receipt['data_identities']}])
    closed,gaps=resolve_hypothesis_claims(session_id=loop.session_id,hypothesis_set=hypothesis_set,evidence_records=[record])
    assert not closed and gaps
    part=next(g['semantic_part'] for g in gaps if g['hypothesis_id']==primary['id'])
    assert part['text']==primary['claim'] and part['claim_refs']
    assert part['evidence_records'][0]['measurements'][0]['delta']==99
    for args in [{'name':'sales','date_col':'day','value_col':'revenue'},{'name':'sales'}]:
        tid,trend=native_tool_receipt(loop,'registry','analyze_time_series',args)
        assert tid and trend['trend']['slope']==5
        tr=next(r for r in state.tool_receipts if r['id']==tid);verified_dispatch_original(loop,tr)
        values=resolve_native_products(session_id=loop.session_id,receipt_id=tid)[0]
        assert any(c['basis_refs'][0]['result_path']==['trend'] and c['value']['slope']==5 for c in values)
        before=deepcopy(tr);path=cfg.sessions_resolved/loop.session_id/tr['detail_ref']['path'];original=path.read_bytes()
        try:
            tr['arguments']['value_col']='other'
            with pytest.raises(ContractError,match='派发'):resolve_native_products(session_id=loop.session_id,receipt_id=tid)
            tr.clear();tr.update(deepcopy(before))
            forged=deepcopy(trend);forged['trend']['slope']=999;_tamper(loop,cfg,tid,forged)
            with pytest.raises(ContractError):resolve_native_products(session_id=loop.session_id,receipt_id=tid)
        finally:
            tr.clear();tr.update(before);path.write_bytes(original)
        assert resolve_native_products(session_id=loop.session_id,receipt_id=tid)[0]==values
    assert receipt['arguments']['metrics']=='revenue'
    external_source_write(loop,'sales',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'revenue':[100,150,200]}))
    with pytest.raises(ValueError):resolve_native_products(session_id=loop.session_id,receipt_id=rid)


@pytest.mark.parametrize('case',[
    'H01_negated','H04_text_only','H04_identical_text','H05_stale_summary','H05_unrelated','H06_proposed_support',
    'H07_proposed_refutation','H07_no_relation','H08_support_then_refute','H08_refute_then_support',
    'H09_english','H09_chinese','H12_open_alternatives','causal_annotation','wrong_metric','wrong_measurement',
])
def test_original_annotations_leave_full_statements_for_the_one_actual_review(engine,tmp_path,case):
    """Original H annotations remain proposals along the real result/AA chain."""
    import json
    from copy import deepcopy
    import pandas as pd
    from tests.support.hypothesis_cases import revenue_candidates
    from tests.support.publication_inputs import load_original_input
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt,_NativeProductModel
    from tests.support.component_drafts import component_snapshot,component_candidate,persist_component_answer
    from data_agent.agent.hypotheses import hydrate_hypothesis_refs
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.tool_execution import load_execution_binding
    loop,cfg=engine
    source=cfg.workspace_resolved/'inbox'/'original-revenue.csv';source.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame({'date':pd.date_range('2026-09-01',periods=3),
        'revenue':[10,15,122 if case == 'H12_open_alternatives' else 20],'orders':[1,2,3],'conversion_rate':[.1,.2,.3],
        'channel':['A','B','A']}).to_csv(source,index=False)
    rid,result=load_original_input(loop,source,'sales');assert rid and result['status']=='loaded',result
    original='比较sales在九月一日与九月三日的revenue，保留完整竞争解释及未决边界；研究备注不能替代真实检验。'
    root=native_operation_request(loop,original,[])
    from data_agent.agent.request_context import request_source_view
    declaration={'kind':'hypothesis','scope':{'datasets':['sales'],'metrics':['revenue']}}
    # The host registers no typed obligation; the hypothesis set is registered below.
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
    expected_delta = 112 if case == 'H12_open_alternatives' else 10
    assert measured and result['metrics']['revenue']['diff'] == expected_delta, result
    receipt=next(r for r in state.tool_receipts if r['id']==measured)
    assert load_execution_binding(loop.context,receipt)['method']=='compare_periods'
    phrase=('Revenue increased between the compared periods.' if case == 'H12_open_alternatives' else
            'It is false that '+primary['claim'] if case=='H01_negated' else
            '对比周期内收入上升。' if case=='H09_chinese' else
            'Conversion funnel improved markedly' if case=='H04_text_only' else 'Conversion funnel improved markedly' if case=='H05_unrelated' else primary['claim'])
    relations=[] if case in {'H01_negated','H04_text_only','H04_identical_text','H05_stale_summary','H05_unrelated','H07_no_relation'} else [{
        'hypothesis_id':primary['id'],'relation':'refutes' if case=='H07_proposed_refutation' else 'supports',
        'metric':'orders' if case=='wrong_metric' or case=='causal_annotation' else 'revenue','observed':'flat' if case=='H07_proposed_refutation' else 'increased'}]
    note={'claim':phrase,'dataset':'sales','method':'causal' if case=='causal_annotation' else 'compare_periods',
        'tool_calls':['compare_periods'],'tool_receipt_ids':[measured],'result_summary':phrase,
        'limitations':['描述性观察不能建立因果。'],'confidence':'high',
        'measurements':[{'metric':'revenue','delta':0 if case=='H07_proposed_refutation' else 99 if case=='wrong_measurement' else 112,
                        'value':1 if case=='H07_proposed_refutation' else 99 if case=='wrong_measurement' else 112,
                        'direction':'flat' if case=='H07_proposed_refutation' else 'increased'}], 'competing_hypotheses':relations}
    if case=='causal_annotation':note['measurements']=[{'metric':'orders','delta':40,'value':40,'direction':'increased'}]
    notes=[note]
    if case.startswith('H08_'):
        second=deepcopy(note)
        second['claim']='Revenue was flat in the matched window.';second['result_summary']=second['claim']
        second['measurements']=[{'metric':'revenue','delta':0,'value':1,'direction':'flat'}]
        second['competing_hypotheses']=[dict(relations[0],relation='refutes',observed='flat')]
        notes=[note,second] if case=='H08_support_then_refute' else [second,note]
    for proposed_note in notes:
        note_id,saved=native_tool_receipt(loop,'registry','record_evidence_record',{'record_json':proposed_note})
        assert note_id and saved.get('evidence_id'),saved
    assert [r['competing_hypotheses'] for r in state.evidence_records[-len(notes):]]==[n['competing_hypotheses'] for n in notes]
    actual=hydrate_hypothesis_refs(state.hypothesis_sets)[-1]
    assert all(actual[key]==value for key,value in registered.items())
    assert all(h['status']=='proposed' and not {'supporting_evidence_ids','conflicting_evidence_ids','evidence_relations','related_evidence_ids','distinguishing_test'}.intersection(h)
               for h in actual['hypotheses'])
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration],
        expected_result_available=False)
    reviewer.review_hypotheses.update(c['statement'] for c in candidates)
    reviewer.hypothesis_relations={c['statement']:'unresolved' for c in candidates}
    loop.auxiliary_llm_client=reviewer
    snapshot=component_snapshot(loop)
    body,error=component_candidate(loop,snapshot=snapshot,sections=[])
    assert error is None,error
    assert persist_component_answer(loop,{'role':'assistant'},body) is None
    answer=read_answer(loop.session_id,committed_answer_refs(state.session_id)[-1])
    public={row['ref']:row for row in answer['render_trace'] if row['kind']=='hypothesis'}
    assert set(public)=={h['id'] for h in registered['hypotheses']}
    if case == 'H12_open_alternatives':
        assert public[primary['id']]['relation'] == 'unresolved'
        assert '未决' in answer['body'] and '已排除' not in answer['body']
        assert note['measurements'][0]['delta'] == expected_delta
    assert all(row['relation']=='unresolved' and row['semantic_reviewed'] for row in public.values())
    assert all(c['statement'] in answer['body'] for c in candidates)
    assert not any(c['target'].get('statistic')=='hypothesis_status' for c in answer['source_snapshot']['claims'])
    assert len(reviewer.audit_requests)==1
    assert read_answer(loop.session_id,committed_answer_refs(state.session_id)[-1])['body']==body
