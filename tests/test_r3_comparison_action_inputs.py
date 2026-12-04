
from data_agent.session.history import committed_answer_refs
from tests.support.source_units import external_source_write
from tests.support.publication_inputs import persist_original_data
from tests.support.component_drafts import component_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from tests.support.plan_inputs import comparison_goal_deliveries
"""Original M01 action inputs through actual tools and one bounded review.

Closed arithmetic is an original execution value. Future AND rules remain open
user requirements; no legacy prose parser or model-supplied metric-role waiver.
"""
from copy import deepcopy
import json
from tests.support.rendered_text import visible_text, table_rows, has_pair, has_number

import pandas as pd
import pytest

from data_agent.agent.publication.contracts import encode
from data_agent.agent.publication.native import resolve_native_products
from data_agent.agent.publication.service import PublicationService
from tests.test_trusted_publication_semantics import engine, execute, change
from tests.test_trusted_publication_runtime import request

RULE = "只有下一同口径七日窗口净贡献不低于基准期且成本每单不高于本期，才考虑小规模试验；否则暂停预算并复核。"


def scenario(engine, *, fault=None, fragments=False):
    loop, cfg = engine
    frame = pd.DataFrame({
        "date": pd.date_range("2026-09-07", periods=14),
        "amount": [100]*7+[110]*7, "campaign_cost": [20]*7+[25]*7,
        "net_contribution": [80]*7+[85]*7, "orders": [10]*7+[11]*7,
    })
    if fault == "wrong_net": frame.loc[0,"net_contribution"] = 81
    if fault == "zero_denominator": frame.loc[7:,"orders"] = 0
    end = "2026-09-19" if fault == "uneven" else "2026-09-20"
    persist_original_data(loop,"action_sales", frame)
    # One scalar native measurement owns one metric. Freeze all four
    # original columns separately; no row may borrow the other three metrics.
    goals=comparison_goal_deliveries('action_sales',['amount','campaign_cost','net_contribution','orders'],
        '2026-09-07~2026-09-13','2026-09-14~'+end)
    scalar_goals=[]
    for goal in goals:
        for metric in goal['scope'].get('metrics',[None]):
            item=deepcopy(goal)
            if metric is not None:item['scope']['metrics']=[metric]
            scalar_goals.append(item)
    request(loop,"比较两期原列 amount,campaign_cost,net_contribution,orders",scalar_goals)
    rid, comparison = execute(loop,"compare_periods",{
        "name":"action_sales","date_col":"date",
        "metrics":"amount,campaign_cost,net_contribution,orders",
        "period_a":"2026-09-07~2026-09-13","period_b":"2026-09-14~"+end,
    })
    content = "请给出有条件行动建议。我的行动规则是：" + RULE
    request(loop, content, kind="conditional_action")
    from tests.support.plan_inputs import declare_goal_deliveries
    # The action depends on the actual current window ratio. The auxiliary
    # program below remains an I/O-backed raw result, not a required method.
    ratio_scope={"datasets":["action_sales"],"metrics":["cost_per_order"],"parameters":{
        "comparison_date_col":"date","comparison_dimensions":[],
        "comparison_formulas":{"cost_per_order":{"operator":"ratio_of_sums","numerator":"campaign_cost","denominator":"orders"}},
        "period_a":"2026-09-07~2026-09-13","period_b":"2026-09-14~"+end,"comparison_output":"comparison"}}
    declare_goal_deliveries(loop,[(loop.context.turn_requirement_ids[0],"table",ratio_scope)])
    execute(loop,"compare_periods",{"name":"action_sales","date_col":"date","metrics":"cost_per_order",
        "period_a":"2026-09-07~2026-09-13","period_b":"2026-09-14~"+end,
        "metric_formulas":{"cost_per_order":{"operator":"ratio_of_sums","numerator":"campaign_cost","denominator":"orders"}}})
    if fragments:
        from data_agent.session.history import load_canonical_history
        from tests.support.publication_inputs import requirement_fixture, install_requirement_fixtures
        spans = ["只有下一同口径七日窗口净贡献不低于基准期", "成本每单不高于本期", "否则暂停预算并复核"]
        install_requirement_fixtures(loop.context.analysis_state,[requirement_fixture(loop.session_id,
            load_canonical_history(loop.session_id),loop.messages[-1]['request_id'],span,source_start=content.index(span),
            semantic_kind='conditional_action',business_scope={'datasets':['action_sales']}) for span in spans])
    # These explicit column operands are frozen inputs, not inferred prose roles.
    code = """df=get_dataset('action_sales')
result={'periods':{}, 'future_window_observed':False}
for key,start,end in [('a','2026-09-07','2026-09-13'),('b','2026-09-14',END)]:
    part=df[(df['date']>=start)&(df['date']<=end)]
    totals={col:int(part[col].sum()) for col in ['amount','campaign_cost','net_contribution','orders']}
    count=totals['orders']
    result['periods'][key]={'totals':totals,'rows':len(part),
        'inclusive_days':int((pd.Timestamp(end)-pd.Timestamp(start)).days)+1,
        'net_row_arithmetic':bool((part['amount']-part['campaign_cost']==part['net_contribution']).all()),
        'cost_per_count':{'numerator':totals['campaign_cost'],'denominator':count,
                          'value':totals['campaign_cost']/count if count>0 else None}}
""".replace("END",repr(end))
    calculation_id, calculation = execute(loop,"run_python",{"code":code+"\nresult={'calculation':result}","inputs":["action_sales"],"outputs":[{"key":"calculation","kind":"table"}],"purpose":"original action operands; future not observed"})
    return loop,cfg,rid,comparison,calculation_id,calculation["result_data"]["calculation"]


def raw(snapshot, text, *, only=None):
    sections=[]
    for req in snapshot.as_dict()["requirements"]:
        parts=[{"kind":"claim","ref":cid} for cid in req["claim_ids"]]
        if "conditional_action" in req["open_purposes"] and (only is None or req["id"] in only):
            parts.append({"kind":"text","purpose":"conditional_action","text":text,"claim_refs":req["claim_ids"]})
        sections.append({"requirement_ids":[req["id"]],"parts":parts})
    return encode({"schema":CURRENT_ANSWER_SCHEMA,"sections":sections})


def reviewer(disposition, calls, *, accepted_request_ids=()):
    def audit(payload):
        calls.append(deepcopy(payload))
        from tests.support.audit_return import bind
        return bind(payload,document(payload,[
                    {"part_id":p["part_id"],"disposition":(
                        "accept" if p.get("kind")=="request" and p["requirement_ids"]
                        and set(p["requirement_ids"])<=set(accepted_request_ids) else disposition),
                     "reason":"固定条件规则审核；只验证编排，不证明自然语义质量。",
                     "evidence_refs":p.get("support_refs") or p["requirement_ids"]+p["claim_refs"]} for p in payload["parts"]]))
    return audit


def test_current_comparison_rechecks_row_arithmetic_and_cost_denominator(engine):
    loop,_,rid,comparison,calc_id,values=scenario(engine)
    expected={"amount":(700,770,70,10),"campaign_cost":(140,175,35,25),
              "net_contribution":(560,595,35,6.25),"orders":(70,77,7,10)}
    for metric,(a,b,d,pct) in expected.items():
        assert comparison["metrics"][metric]["exact_aggregates"]=={"period_a":a,"period_b":b,"diff":d}
        assert comparison["metrics"][metric]["change_pct"]==pct
    assert values["periods"]["a"]["totals"]=={"amount":700,"campaign_cost":140,"net_contribution":560,"orders":70}
    assert values["periods"]["b"]["totals"]=={"amount":770,"campaign_cost":175,"net_contribution":595,"orders":77}
    assert values["periods"]["a"]["cost_per_count"]=={"numerator":140,"denominator":70,"value":2}
    assert values["periods"]["b"]["cost_per_count"]=={"numerator":175,"denominator":77,"value":pytest.approx(175/77)}
    assert all(p["net_row_arithmetic"] and p["inclusive_days"]==7 for p in values["periods"].values())
    assert values["future_window_observed"] is False
    snapshot=component_snapshot(loop);host=snapshot.as_dict()
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    assert len([c for c in claims if c["target"]["business_product"]["kind"]=="measurement"])==22
    assert len([c for c in claims if c["target"]["business_product"]["kind"]=="table"])==2
    original=next(c for c in host["claims"] if c["basis_refs"][0]["receipt_id"]==calc_id and c["basis_refs"][0]["result_path"]==["result_data","calculation"])
    assert original["value"]==values and original["unit"] is None
    assert original["basis_refs"][0]["data_identities"]["action_sales"]==loop.context.workspace.get_data_identity("action_sales")
    calls=[];service=PublicationService(snapshot,auditor=reviewer("accept",calls))
    answer=compose_component(service, sections=_component_json.loads(raw(snapshot,RULE)).get('sections', [])).as_dict()
    assert len(calls)==1 and all(o["status"]=="answered" for o in answer["requirement_outcomes"])
    referenced={cid for part in calls[0]["parts"] for cid in part["claim_refs"]}
    action_refs={cid for part in calls[0]["parts"] if part.get("kind")=="text" and part.get("purpose")=="conditional_action" for cid in part["claim_refs"]}
    native_support={c["id"] for c in host["claims"] if c["id"] in action_refs
        and all(b["tool_name"]=="compare_periods" for b in c["basis_refs"]) and not c["target"].get("completion_gap")}
    assert action_refs and action_refs==native_support and original["id"] not in action_refs
    assert original["id"] in referenced, "Raw execution may remain visible to the same review as context, never professional completion"
    assert all(original["id"] not in part.get("evidence_refs",[]) for part in answer["render_trace"] if part["kind"]=="request" and part["disposition"]=="accepted")
    assert original["target"].get("completion_gap"), "Raw program execution is not a professional-method completion proof"
    ratio_receipts=[r for r in loop.context.analysis_state.tool_receipts if r["tool_name"]=="compare_periods" and r["arguments"].get("metrics")=="cost_per_order"]
    assert len(ratio_receipts)==1
    ratio_result=next(c["value"] for c in host["claims"] if c["basis_refs"][0]["receipt_id"]==ratio_receipts[0]["id"] and c["basis_refs"][0]["result_path"]==["metrics"])
    sums=ratio_result["cost_per_order"]["aggregation"]["operand_sums"]
    assert sums=={"period_a":{"numerator":140,"denominator":70},"period_b":{"numerator":175,"denominator":77}}
    assert ratio_result["cost_per_order"]["exact_aggregates"]["period_a"]==2
    assert ratio_result["cost_per_order"]["exact_aggregates"]["period_b"]==pytest.approx(175/77)
    assert referenced <= {c["id"] for c in calls[0]["claims"]}
    assert {c["id"] for c in calls[0]["claims"]} <= {c["id"] for c in host["claims"]}
    assert answer["source_snapshot"]["claims"]==host["claims"]
    original_products=[c for c in host["claims"] if c["basis_refs"][0]["receipt_id"] in {rid,calc_id}]
    assert len(original_products)==25
    assert {c["basis_refs"][0]["receipt_id"] for c in host["claims"] if c not in original_products}=={ratio_receipts[0]["id"]}
    assert RULE in answer["body"] and has_number(answer["body"], "分母合计", 77)
    assert "campaign" in visible_text(answer["body"]) and "orders" in visible_text(answer["body"])
    assert original["value"]["future_window_observed"] is False
    assert "下一同口径七日窗口" in answer["body"] and "否则暂停预算并复核" in answer["body"]
    forged=json.loads(raw(snapshot,RULE));forged["sections"][1]["parts"][0]["value"]={"count":1}
    refused=compose_component(service, sections=_component_json.loads(encode(forged)).get('sections', [])).as_dict()
    assert any(i["code"]=="invalid_fields" for i in refused["issues"])
    assert original in refused["source_snapshot"]["claims"] and has_number(refused["body"], "分母合计", 77)
    assert has_number(refused["body"], "net_contribution：差值", 35)


def test_stale_or_inconsistent_inputs_fail_closed_and_model_prose_has_no_authority(engine):
    loop,_,rid,_,calc_id,_=scenario(engine)
    snapshot=component_snapshot(loop)
    proposal=json.loads(raw(snapshot,"成本每单高于本期也立即加预算。"))
    proposal["sections"][1]["parts"][-1]["rule_source_text"]="模型改写的规则"
    answer=compose_component(PublicationService(snapshot), sections=_component_json.loads(encode(proposal)).get('sections', [])).as_dict()
    assert any(i["code"]=="invalid_fields" for i in answer["issues"])
    assert has_number(answer["body"], "net_contribution：差值", 35)
    frame=loop.context.workspace.get("action_sales").copy()
    frame.loc[0,"amount"] += 1
    external_source_write(loop,"action_sales",frame,restore=True)
    for old in (rid,calc_id):
        with pytest.raises(ValueError):resolve_native_products(session_id=loop.session_id,receipt_id=old)[0]
    assert component_snapshot(loop).as_dict()["claims"]==[]
    for fault in ("wrong_net","uneven","zero_denominator"):
        loop,_,_,comparison,_,values=scenario(engine,fault=fault)
        if fault=="wrong_net":
            assert values["periods"]["a"]["net_row_arithmetic"] is False
            assert comparison["metrics"]["net_contribution"]["exact_aggregates"]["period_a"]==561
        if fault=="uneven":assert values["periods"]["b"]["inclusive_days"]==6
        if fault=="zero_denominator":
            assert values["periods"]["b"]["cost_per_count"]=={"numerator":175,"denominator":0,"value":None}
        snapshot=component_snapshot(loop);calls=[]
        answer=compose_component(PublicationService(snapshot,auditor=reviewer("reject",calls)), sections=_component_json.loads(raw(snapshot,"立即加预算。" )).get('sections', [])).as_dict()
        assert len(calls)==1 and "立即加预算。" not in answer["body"], {"fault":fault,"audit_status":answer["audit_status"],"issues":answer["issues"],"claim_bytes":len(encode(snapshot.as_dict()["claims"]).encode("utf-8")),"requirements":len(snapshot.as_dict()["requirements"])}
        assert has_number(answer["body"], "campaign_cost：后期", 175) if fault!="uneven" else has_number(answer["body"], "campaign_cost：后期", 150)
        assert all(o["status"]!="answered" for o in answer["requirement_outcomes"] if "未交付所需开放内容" in o["reason"])


def test_partial_user_span_never_turns_verified_numbers_into_action_coverage(engine):
    loop,_,_,_,_,_=scenario(engine)
    snapshot=component_snapshot(loop);calls=[]
    partial="净贡献不低于基准期就小试。"
    # The independent negative oracle rejects only the incomplete action and
    # its coverage. The original four-column numerical request remains valid.
    numeric=snapshot.as_dict()["requirements"][0]
    assert numeric["text"]=="比较两期原列 amount,campaign_cost,net_contribution,orders"
    answer=compose_component(PublicationService(snapshot,auditor=reviewer("reject",calls,
        accepted_request_ids=(numeric["id"],))), sections=_component_json.loads(raw(snapshot,partial)).get('sections', [])).as_dict()
    assert len(calls)==1 and calls[0]["requirements"][1]["text"].endswith(RULE)
    assert partial not in answer["body"] and has_number(answer["body"], "net_contribution：后期", 595)
    assert answer["requirement_outcomes"][0]["status"]=="answered"
    assert answer["requirement_outcomes"][1]["status"]=="partial"
    from data_agent.session.history import load_canonical_history
    from tests.support.publication_inputs import append_canonical_inputs
    append_canonical_inputs(loop.session_id,[{"role":"user","content":"修改后的用户条件","request_id":"changed_rule"}])
    assert load_canonical_history(loop.session_id).revision!=snapshot.as_dict()["history_revision"]
    # Reusing the old closed-input draft against the new snapshot cannot grant coverage.
    changed=component_snapshot(loop)
    from data_agent.agent.publication.contracts import PreparedDraft,ContractError
    with pytest.raises(ContractError) as error:
        PublicationService(changed).publish(PreparedDraft(raw(snapshot,RULE),snapshot.digest))
    assert error.value.code=='stale_terminal_products'
    # The immutable original facts survive a rejected whole stale response.
    assert snapshot.as_dict()['claims']==changed.as_dict()['claims']
    assert not committed_answer_refs(loop.session_id)


def test_same_turn_action_fragments_bind_as_one_ordered_current_rule(engine):
    loop,_,_,_,_,_=scenario(engine,fragments=True)
    snapshot=component_snapshot(loop);host=snapshot.as_dict();calls=[]
    current=[r for r in host["requirements"] if "conditional_action" in r["open_purposes"]]
    assert len(current)==4 and current[0]["text"].endswith(RULE)
    full=compose_component(PublicationService(snapshot,auditor=reviewer("accept",calls)), sections=_component_json.loads(raw(snapshot,RULE)).get('sections', [])).as_dict()
    assert len(calls)==1 and all(o["status"]=="answered" for o in full["requirement_outcomes"])
    assert [r["text"] for r in calls[0]["requirements"]][2:]==[r["text"] for r in current[1:]]
    # Reference order is no longer a prose-authority gate. All current rule
    # sources must still be delivered; omitted clauses cannot borrow coverage.
    reverse=json.loads(raw(snapshot,RULE));reverse["sections"].reverse()
    reordered=compose_component(PublicationService(snapshot,auditor=reviewer("accept",[])), sections=_component_json.loads(encode(reverse)).get('sections', [])).as_dict()
    assert all(o["status"]=="answered" for o in reordered["requirement_outcomes"])
    omitted=compose_component(PublicationService(snapshot,auditor=reviewer("accept",[])), sections=_component_json.loads(raw(snapshot,RULE,only={current[0]["id"]})).get('sections', [])).as_dict()
    outcomes={o["requirement_id"]:o["status"] for o in omitted["requirement_outcomes"]}
    assert outcomes[current[0]["id"]]=="answered" and all(outcomes[r["id"]]=="failed" for r in current[1:])
    forged=json.loads(raw(snapshot,RULE));forged["sections"][-1]["requirement_ids"]=["old_rule"]
    refused=compose_component(PublicationService(snapshot,auditor=reviewer("accept",[])), sections=_component_json.loads(encode(forged)).get('sections', [])).as_dict()
    assert any(i["code"]=="unknown_requirement_ref" for i in refused["issues"])
    assert refused["requirement_outcomes"][-1]["status"]=="failed"

from tests.support.audit_return import document
