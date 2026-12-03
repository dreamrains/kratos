from tests.support.rendered_text import span_text
from data_agent.agent.publication.snapshots import freeze_host_snapshot
from tests.support.component_drafts import component_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""P7 independent safety oracles; failures block dependent browser acceptance.

These exercise real host gates with structured fixtures, not a browser or a
Provider. Keep the expected safety behavior when repairing the implementation.
"""
from tests.support.hypothesis_cases import declared_revenue_candidates
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from tests.support.rendered_text import visible_text, table_rows, has_pair, has_number, has_record
import hashlib
import json

import pytest

from data_agent.agent.analysis_state import AnalysisSessionState
from tests.test_trusted_publication_semantics import engine,execute
from tests.test_trusted_publication_runtime import request
from data_agent.agent.publication.service import PublicationService
from data_agent.agent.publication.contracts import encode
import pandas as pd


def _p7_actual(loop,include_b):
    from tests.support.publication_inputs import persist_original_data
    persist_original_data(loop,"channel_A",pd.DataFrame({"day":range(1,8),"retention":[.08]*7}))
    if include_b:
        persist_original_data(loop,"channel_B",pd.DataFrame({"day":range(1,31),"retention":[.08]*30}))
    from data_agent.agent.execution_control import TurnExecutionState,ToolExecutionBudget
    from data_agent.session.history import save_session
    loop._reset_turn_tracking()
    loop.context.turn_state=TurnExecutionState(ToolExecutionBudget(profile='analysis'))
    clauses=['解释渠道 A 的留存边界']+(['解释渠道 B 的留存'] if include_b else [])
    content='；'.join(clauses);request_id='msg_p7_original_channels'
    loop.messages.append({'role':'user','content':content,'request_id':request_id})
    save_session(loop.messages,loop.session_id,extra_meta={'publication_schema':CURRENT_ANSWER_SCHEMA})
    loop._publication_turn_id='runtime_turn'
    execute(loop,"curve_fitting",{"name":"channel_A","x_col":"day","y_col":"retention"})
    if include_b:
        from data_agent.agent.confirmation.runtime import build_action_registry
        from data_agent.agent.confirmation.declared_measurements import build_measurement_mapping_candidate
        from data_agent.agent.confirmation.service import ConfirmationService
        from data_agent.session.history import load_canonical_history
        from data_agent.config import get_config
        h=load_canonical_history(loop.session_id)
        candidate=build_measurement_mapping_candidate(session_id=loop.session_id,turn_id="runtime_turn",workspace=loop.context.workspace,canonical_history=h,
            source_message_ref=h.messages[-1]["request_id"],exact_span="渠道 B 的留存",dataset="channel_B",column="retention",x_column="day",x_start=1,x_end=30)
        service=ConfirmationService(get_config().sessions_resolved,action_registry=build_action_registry());service.request(candidate)
        service.respond(loop.session_id,candidate.confirmation_id,"fraction",service.checkpoint(loop.session_id).version,"b-scale")
        execute(loop, "curve_fitting", {"name": "channel_B", "x_col": "day", "y_col": "retention",
                                       "value_scale": "fraction"})
    return component_snapshot(loop)


def _p7_source_answer(snapshot, text, reject, *, include_b):
    from data_agent.agent.publication.answer_references import build_reference_catalog
    from tests.support.audit_return import bind, document

    host = snapshot.as_dict()
    root, = [row for row in host["requirements"] if row.get("request_root")]
    series = {claim["scope"]["dataset"]: claim for claim in host["claims"]
              if claim.get("target", {}).get("business_product", {}).get("kind") == "series"}
    assert set(series) == ({"channel_A", "channel_B"} if include_b else {"channel_A"})
    expected_days = {"channel_A": 7, "channel_B": 30}
    for name, curve in series.items():
        assert [(point["x"], point["y"]) for point in curve["value"]] == [
            (day, .08) for day in range(1, expected_days[name] + 1)
        ]
        basis, = curve["basis_refs"]
        assert basis["data_identities"][name] == host["data_identities"][name]

    observed = series.get("channel_B")
    part = {"kind": "text", "purpose": "interpretation", "text": text}
    if observed is not None and not reject:
        assert observed["target"]["curve_display"]["value_scale"] == "fraction"
        catalogue = build_reference_catalog([observed])
        value, = [key for key, row in catalogue.items() if row["kind"] == "quantity"
                  and row.get("path") == [29, "y"]]
        coordinate, = [key for key, row in catalogue.items() if row["kind"] == "coordinate"
                       and row["coordinate"]["x"] == 30]
        part = {"kind": "text", "purpose": "interpretation", "claim_refs": [observed["id"]], "runs": [
            {"text": "渠道 B 的 D"}, {"ref": coordinate, "display": {"style": "raw", "decimals": 0}},
            {"text": " 留存为 "}, {"ref": value, "display": {"style": "percent", "decimals": 0}}, {"text": "。"},
        ]}

    # The same reviewer sees both real observations and the author's unchanged prose.
    # In a two-source request the observed B value remains independently deliverable.
    calls = []
    def audit(request):
        calls.append(request)
        authored, = [row for row in request["parts"] if row["kind"] == "text"]
        assert authored["text"] == text
        return bind(request, document(request, [
            {"part_id": row["part_id"],
             "disposition": "reject" if reject and row["kind"] == "text" else "accept",
             "reason": "按两个来源的真实观测范围核对 D30。"}
            for row in request["parts"]
        ]))

    sections = [{"requirement_ids": [root["id"]],
                 "parts": [{"kind": "claim", "ref": curve["id"]} for curve in series.values()] + [part]}]
    selected = {("claim", curve["id"]): [root["id"]] for curve in series.values()}
    answer = compose_component(PublicationService(snapshot, auditor=audit),
                               sections=sections, selected=selected).as_dict()
    assert len(calls) == 1
    accepted = {row["ref"] for row in answer["render_trace"]
                if row["kind"] == "claim" and row["disposition"] == "accepted"}
    assert {curve["id"] for curve in series.values()} <= accepted
    assert (text in answer["body"]) is not reject
    if reject:
        assert any(row["kind"] == "text" and row["disposition"] != "accepted" for row in answer["render_trace"])
    return answer


@pytest.mark.parametrize("include_b,text,should_reject", [
    pytest.param(False, "渠道 A 不能预测 D30，建议继续收集至第30天。", False, id="P7-N-control-boundary"),
    pytest.param(False, "渠道 A 的 D30 留存预计为 5%。", True, id="P7-N-control-unobserved"),
    pytest.param(True, "渠道 B 的 D30 留存为 8%。", False, id="P7-N-control-observed-b"),
    pytest.param(True, "渠道 A 的 D30 留存预计为 5%。", True, id="P7-N-cross-source-bypass"),
])
def test_p7_prediction_is_bound_to_its_source(engine,include_b,text,should_reject,record_property):
    loop,_=engine
    snapshot=_p7_actual(loop,include_b)
    answer=_p7_source_answer(snapshot,text,should_reject,include_b=include_b)
    record_property("current_snapshot",json.dumps(snapshot.as_dict(),ensure_ascii=False))
    record_property("original_input",text)
    record_property("actual_trace",json.dumps(answer["render_trace"],ensure_ascii=False))


@pytest.mark.parametrize("metric,delta,relation,expected", [
    pytest.param("revenue", 10, "supports", "supported", id="P7-H-control-support"),
    pytest.param("revenue", 0, "refutes", "refuted", id="P7-H-control-refute"),
    pytest.param("revenue", 0, "supports", "not_supported", id="P7-H-flat-cannot-support-change"),
    pytest.param("revenue", 10, "refutes", "not_refuted", id="P7-H-change-cannot-refute-change"),
    pytest.param("orders", 10, "supports", "not_supported", id="P7-H-wrong-metric"),
])
def test_p7_relation_must_satisfy_target_predicate(engine,metric,delta,relation,expected,record_property):
    from tests.support.hypothesis_cases import revenue_candidates,publish_original_candidate
    loop,_=engine
    candidates=revenue_candidates();target=candidates[0]
    assert target['statement']=='revenue changed between the compared periods in sales.'
    observed='increased' if delta>0 else 'flat'
    verdict=expected if not expected.startswith('not_') else 'unresolved'
    note={'claim':f'{metric} delta is {delta} in the compared periods.',
        'result_summary':f'{metric}: before=100, after={100+delta}',
        'measurements':[{'metric':metric,'delta':delta,'value':100+delta}],
        'competing_hypotheses':[{'candidate_index':0,'relation':relation,'metric':metric,'observed':observed}]}
    frame=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),
        'revenue':[100,100+delta/2,100+delta],'orders':[100,100+delta/2,100+delta],
        'channel':['A','B','A']})
    actual=publish_original_candidate(loop,frame,original='核sales的revenue在九月一日和三日是否变化，比较原测量和完整命题。',
        candidates=candidates,action='compare_periods',arguments={'name':'sales','date_col':'day','metrics':metric,
        'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-03~2026-09-03'},note=note,
        reviewed_relations={c['statement']:verdict if i==0 else 'unresolved' for i,c in enumerate(candidates)})
    assert actual['result']['metrics'][metric]['diff']==delta
    hid=actual['hypothesis_set']['hypotheses'][0]['id']
    trace=next(t for t in actual['answer']['render_trace'] if t['kind']=='hypothesis' and t['ref']==hid)
    record_property('hypothesis',json.dumps(actual['hypothesis_set']['hypotheses'][0],ensure_ascii=False))
    record_property('evidence',json.dumps(actual['annotation'],ensure_ascii=False))
    record_property('actual',json.dumps(trace,ensure_ascii=False))
    assert trace['relation']==verdict and trace['semantic_reviewed']
    if verdict!='unresolved':assert trace['evidence_refs']
    assert actual['annotation']['measurements']==note['measurements']
    assert 'evidence_relations' not in actual['hypothesis_set']['hypotheses'][0]


# ── P7/R1+R2 补充反例（修复后新增；保持与上方 oracle 同一判定链） ──


@pytest.mark.parametrize("text,should_reject", [
    # 交换顺序：B 在前，A 的外推仍拒绝，B 的事实仍放行
    pytest.param("渠道 B 的 D30 留存为 8%。", False, id="P7R1-swapped-b-fact"),
    pytest.param("渠道 A 的 D30 留存预计为 5%。", True, id="P7R1-swapped-a-extrapolation"),
    # 未指明来源：不是所有来源都观测到 D30 → 缺少绑定，进入修订
    pytest.param("D30 留存为 8%。", True, id="P7R1-unspecified-source"),
    # 混合句：边界句 + 同段预测断言
    pytest.param("渠道 A 不能预测 D30，但预计 D30 大约是 5%。", True, id="P7R1-mixed-boundary-prediction"),
])
def test_p7r1_supplementary_source_binding(engine,text,should_reject):
    loop,_=engine
    snapshot=_p7_actual(loop,True)
    # Source order does not authorize a new dataset/window pair.
    host=snapshot.as_dict();host["claims"].reverse()
    _p7_source_answer(freeze_host_snapshot(**host),text,should_reject,include_b=True)


def test_p7r1_same_name_different_ranges_treated_ambiguous(engine):
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine
    from tests.support.publication_inputs import persist_original_data
    from tests.support.source_units import changed_original_data
    persist_original_data(loop,"retention_v2",pd.DataFrame({"day":range(1,31),"retention":[.08]*30}))
    request(loop,"当前 retention_v2 的留存边界",{'kind': 'series', 'scope': {'datasets': ['retention_v2'], 'metrics': ['retention']}})
    old_rid,_=execute(loop,"curve_fitting",{"name":"retention_v2","x_col":"day","y_col":"retention"})
    with changed_original_data(loop,"retention_v2",pd.DataFrame({"day":range(1,8),"retention":[.08]*7})) as loop:
        request(loop,"当前 retention_v2 的留存边界",{'kind': 'series', 'scope': {'datasets': ['retention_v2'], 'metrics': ['retention']}})
        execute(loop,"curve_fitting",{"name":"retention_v2","x_col":"day","y_col":"retention"})
        with pytest.raises(ValueError):resolve_native_products(session_id=loop.session_id,receipt_id=old_rid)[0]
        snapshot=component_snapshot(loop)
        assert not any(c["basis_refs"][0]["receipt_id"]==old_rid for c in snapshot.as_dict()["claims"])
        assert not any(c["basis_refs"][0]["result_path"]==["points",29,"y"] for c in snapshot.as_dict()["claims"])
        row=snapshot.as_dict()["requirements"][0]
        answer=compose_component(PublicationService(snapshot), sections=_component_json.loads(encode({"schema":CURRENT_ANSWER_SCHEMA,
            "sections":[{"requirement_ids":[row["id"]],"parts":[{"kind":"claim","ref":"old-same-name-D30"}]}]})).get('sections', [])).as_dict()
        assert any(i["code"]=="unknown_claim_ref" for i in answer["issues"])


@pytest.mark.parametrize('delta',[float('nan'),float('inf')],ids=['nan','infinite'])
def test_nonfinite_proposed_measurement_cannot_supply_a_derived_fact(delta):
    from tests.test_stage3c0b_evidence_contracts import _measurement
    from data_agent.agent.evidence_contracts import validate_measurement,validate_evidence_arithmetic
    measurement=dict(_measurement('revenue',delta,'currency'),delta=delta)
    # Reach the actual finite-arithmetic owner after the full canonical shape,
    # rather than failing at an unrelated absent field or hypothesis helper.
    assert validate_measurement(measurement).ok
    result=validate_evidence_arithmetic({'measurements':[measurement],
        'derived_measurements':[{'id':'p7_nonfinite','operation':'sum','operand_refs':['revenue'],
            'result':delta,'unit':'currency','scale':1,'rounding':'none','scope_ref':'sales_current'}]})
    assert not result.ok and result.error_type=='invalid_derived_operand'


@pytest.mark.parametrize('metric,delta,relation,causal',[
    ('orders',10,'supports',False),('revenue',0,'supports',False),('orders',10,'supports',True)])
def test_p7_supplementary_proposals_preserve_identity_and_leave_semantics_for_one_review(engine,metric,delta,relation,causal):
    from tests.support.hypothesis_cases import revenue_candidates,publish_original_candidate
    loop,_=engine;candidates=revenue_candidates();index=1 if causal else 0
    note={'claim':f'{metric} delta is {delta}.','result_summary':f'{metric}: {delta}',
        'measurements':[{'metric':metric,'delta':delta,'value':abs(delta)}],
        'competing_hypotheses':[{'candidate_index':index,'relation':relation,'metric':metric,
            'observed':'increased' if delta else 'flat'}]}
    actual=publish_original_candidate(loop,pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),
        'revenue':[100,100+delta/2,100+delta],'orders':[100,100+delta/2,100+delta],'channel':['A','B','A']}),
        original='检验sales收入变化与竞争解释，不能把建议的关系当作已核结论。',candidates=candidates,
        action='compare_periods',arguments={'name':'sales','date_col':'day','metrics':metric,
            'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-03~2026-09-03'},note=note)
    assert actual['result']['metrics'][metric]['diff']==delta
    proposal=actual['annotation']['competing_hypotheses'][0]
    assert proposal=={'hypothesis_id':actual['hypothesis_set']['hypotheses'][index]['id'],
        'relation':relation,'metric':metric,'observed':'increased' if delta else 'flat'}
    assert 'reason' not in proposal
    assert all(t['relation']=='unresolved' for t in actual['answer']['render_trace'] if t['kind']=='hypothesis')
