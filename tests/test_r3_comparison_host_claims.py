from tests.support.source_units import external_source_write
from tests.support.publication_inputs import persist_original_data
from tests.support.component_drafts import component_candidate, component_snapshot
from data_agent.agent.publication import runtime as _publication_owner
import json as _component_json
from tests.support.component_drafts import compose_component
from tests.support.plan_inputs import comparison_goal_deliveries
"""Comparison rows keep independent receipt values and actual row counts."""
from tests.support.rendered_text import visible_text, table_rows, has_pair, has_number, has_record

from copy import deepcopy

import pytest

import json
_WHOLE_COMPARISON_GOALS={name:[{'kind':'table','scope':{'datasets':[name],'metrics':['amount'],
    'parameters':{'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02',
                  'comparison_output':'comparison'}}}] for name in ('src_1','src_2')}


def _values(snapshot, dataset):
    return {c["label"]:c["value"] for c in snapshot.as_dict()["claims"] if c["scope"]["dataset"]==dataset}


def _tamper(loop,cfg,rid,result):
    import hashlib
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    path=cfg.sessions_resolved/loop.session_id/receipt["detail_ref"]["path"]
    path.write_text(json.dumps(result,ensure_ascii=False),encoding="utf-8")
    receipt["detail_ref"]["sha256"]="sha256:"+hashlib.sha256(path.read_bytes()).hexdigest()
    receipt["structured_result_sha256"]="sha256:"+hashlib.sha256(json.dumps(result,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()


def _action(loop,span="有条件行动建议"):
    _v2_request(loop,span,kind="conditional_action")
    return loop.context.analysis_state.answer_requirements[-1]["id"]


def _dimensional(loop):
    import pandas as pd
    persist_original_data(loop,"paid",pd.DataFrame({"date":pd.to_datetime(["2026-09-01"]*3+["2026-09-02"]*4),
        "channel":["paid"]*7,"revenue":[500,500,750,300,300,300,420]}))
    _v2_request(loop,"比较paid收入",comparison_goal_deliveries('paid',['revenue'],'2026-09-01~2026-09-01','2026-09-02~2026-09-02'))
    return _v2_execute(loop,"compare_periods",{"name":"paid","date_col":"date","metrics":"revenue","dimensions":"channel",
        "period_a":"2026-09-01~2026-09-01","period_b":"2026-09-02~2026-09-02"})


def test_dimensional_comparison_uses_current_fact_refs_and_rejects_wrong_delta(engine):
    from data_agent.agent.publication.native import resolve_native_products
    loop,cfg=engine;rid,result=_dimensional(loop)
    host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);values=_values(host,"paid")
    assert values["revenue / paid：前期"]==1750 and values["revenue / paid：后期"]==1320
    assert values["revenue / paid：差值"]==-430 and values["revenue / paid：相对变化"]==-24.57
    assert values["前期记录数"]==3 and values["后期记录数"]==4
    body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(_v2_draft(host)).get('sections', []));assert error is None and "-430" in body
    wrong=deepcopy(result);wrong["comparisons"][0]["revenue"]["exact_aggregates"]["diff"]=-420
    _tamper(loop,cfg,rid,wrong)
    with pytest.raises(ValueError) as changed_result:resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    assert changed_result.value.code=='result_contract_mismatch'
    _tamper(loop,cfg,rid,result)
    external_source_write(loop,"paid",loop.context.workspace.get("paid").assign(revenue=0),restore=True)
    with pytest.raises(ValueError):resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]



def test_dimensional_result_does_not_steal_simple_action_gap(engine):
    loop,_=_actual_comparisons(engine);_dimensional(loop);action=_action(loop)
    host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(_v2_draft(host)).get('sections', []));assert error is None
    answer=loop._accepted_answer
    assert has_number(body, 'revenue / paid：差值', -430) and has_number(body, 'amount：后期', 11)
    assert sum(t["kind"]=="gap" and t["ref"]==action for t in answer["render_trace"])==1
    assert next(o for o in answer["requirement_outcomes"] if o["requirement_id"]==action)["status"]=="failed"



def test_two_independent_comparisons_keep_values_and_more_than_two_rows(engine):
    loop,_=_actual_comparisons(engine);host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements])
    for i in (1,2):
        values=_values(host,"src_"+str(i))
        assert [values["amount："+k] for k in ("前期","后期","差值","相对变化")]==[10*i,11*i,i,10]
        assert values["前期记录数"]==3 and values["后期记录数"]==4
    body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(_v2_draft(host)).get('sections', []));assert error is None
    assert "src_1" in visible_text(body) and "src_2" in visible_text(body) and "单位未知" in body
    assert {c["scope"]["dataset"] for c in host.as_dict()["claims"]}=={"src_1","src_2"}
    assert all(c["scope"]["dataset"]!="合计" for c in host.as_dict()["claims"])



def test_action_request_keeps_independent_comparisons_and_binds_one_gap(engine):
    loop,_=_actual_comparisons(engine);action=_action(loop)
    host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(_v2_draft(host)).get('sections', []));assert error is None
    assert has_number(body, 'amount：后期', 11) and has_number(body, 'amount：后期', 22)
    assert sum(t["kind"]=="gap" and t["ref"]==action for t in loop._accepted_answer["render_trace"])==1
    malformed=json.loads(_v2_draft(host));malformed["sections"].append({"requirement_ids":["old-action"],"parts":[{"kind":"text","purpose":"conditional_action","text":"立即执行。","claim_refs":[]}]})
    body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(json.dumps(malformed)).get('sections', []));assert error is None and "立即执行。" not in body
    assert any(i["code"]=="unknown_requirement_ref" for i in loop._accepted_answer["issues"])



def test_multiple_user_action_clauses_are_quoted_without_choosing_a_branch(engine):
    from data_agent.agent.publication.service import PublicationService
    from tests.test_r3_comparison_action_inputs import reviewer
    loop,_=_actual_comparisons(engine)
    condition="只有下一同口径窗口达到目标且成本不高于本期时才小试"
    otherwise="否则暂停增加预算并复核"
    current=[_action(loop,condition),_action(loop,otherwise)]
    host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);calls=[]
    proposal=json.loads(_v2_draft(host));proposal["sections"].append({"requirement_ids":current,
        "parts":[{"kind":"text","purpose":"conditional_action","text":condition+"；"+otherwise,"claim_refs":[]}]})
    answer=compose_component(PublicationService(host,auditor=reviewer("accept",calls)), sections=_component_json.loads(json.dumps(proposal)).get('sections', [])).as_dict()
    assert len(calls)==1 and condition in answer["body"] and otherwise in answer["body"]
    assert all(o["status"]=="answered" for o in answer["requirement_outcomes"])
    bad=deepcopy(proposal);bad["sections"][-1]["parts"][0]["text"]="立即增加预算。"
    refused=compose_component(PublicationService(host,auditor=reviewer("reject",[])), sections=_component_json.loads(json.dumps(bad)).get('sections', [])).as_dict()
    assert "立即增加预算。" not in refused["body"] and has_number(refused["body"], 'amount：后期', 22)
    assert all(o["status"]=="failed" for o in refused["requirement_outcomes"] if o["requirement_id"] in current)



def test_terminal_host_comparison_does_not_depend_on_prose_gate(engine,monkeypatch):
    import sys
    loop,_=_actual_comparisons(engine)
    monkeypatch.setitem(sys.modules,"data_agent.agent.publication_synthesis",None)
    unsafe="立即加预算。"
    from data_agent.agent.publication.contracts import ContractError
    with pytest.raises(ContractError) as refused:
        _publication_owner.publish(loop,unsafe)
    assert refused.value.code=='request_terminal_draft'
    body,error=component_candidate(loop,snapshot=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]),sections=_component_json.loads(_v2_draft(component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]))).get('sections', []));assert error is None
    assert unsafe not in body and has_number(body, 'amount：前期', 10) and has_number(body, 'amount：后期', 11) and has_number(body, 'amount：差值', 1)
    claims=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]).as_dict()["claims"]
    assert {c["scope"]["dataset"] for c in claims}=={"src_1","src_2"}
    assert any(c["value"]==10 and c["unit"]=="percent" for c in claims)


def test_terminal_composes_current_described_table_with_comparison(engine):
    loop,_=_actual_comparisons(engine)
    _v2_request(loop,"描述 F-SALES 当前记录",[{'kind':'measurement','scope':{'datasets':['F-SALES'],'quantity':q}} for q in ['rows','sum','calendar_days']])
    _v2_execute(loop,"describe_dataset",{"name":"F-SALES"})
    host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(_v2_draft(host)).get('sections', []));assert error is None
    values={(c["scope"]["dataset"],c["label"]):c["value"] for c in host.as_dict()["claims"]}
    assert values[("F-SALES","记录数")]==12 and values[("F-SALES","amount：sum")]==120
    assert values[("F-SALES","观测日期含首尾日数")]==12
    assert values[("src_1","amount：前期")]==10 and values[("src_1","amount：后期")]==11
    assert has_number(body, 'amount：sum', 120) and has_number(body, 'amount：后期', 11)


def test_result_links_require_current_requirement_receipt_fields_and_version(engine):
    import pandas as pd
    loop,_=_actual_comparisons(engine)
    _v2_request(loop,"F-SALES 原值合计",{'kind': 'measurement', 'scope': {'datasets': ['F-SALES'], 'metrics': ['amount'], 'quantity': 'sum'}})
    _v2_execute(loop,"describe_dataset",{"name":"F-SALES","sum_columns":["amount"]})
    first=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);body,error=component_candidate(loop,snapshot=first,sections=_component_json.loads(_v2_draft(first)).get('sections', []));assert error is None
    assert all(o["status"]=="answered" for o in loop._accepted_answer["requirement_outcomes"])
    accepted_first = loop._accepted_answer; first_before = deepcopy(accepted_first)
    assert accepted_first["audit_status"] == "reviewed" and len(loop.auxiliary_llm_client.audit_requests) == 1
    assert has_number(body, 'amount：sum', 120)
    retained = [c for c in first.as_dict()["claims"] if c["scope"]["dataset"] in {"src_1", "src_2"}]
    external_source_write(loop,"F-SALES",pd.DataFrame({"amount":[999]}),restore=True)
    projection={}
    current=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements],observed_projection=projection);body,error=component_candidate(loop,snapshot=current,delivery_projection=projection,sections=_component_json.loads(_v2_draft(current)).get('sections', []));assert error is None
    assert not has_number(body, 'amount：sum', 120) and has_number(body, 'amount：后期', 11)
    reqs={r["text"]:r["id"] for r in current.as_dict()["requirements"]}
    outcomes={o["requirement_id"]:o["status"] for o in loop._accepted_answer["requirement_outcomes"]}
    original=next(r for r in loop.context.analysis_state.answer_requirements if r['id']==reqs['F-SALES 原值合计'])
    duty,=original['request_obligations']
    assert projection[duty['delivery']['id']]['gap']['status']=='evidence_insufficient'
    assert outcomes[reqs['F-SALES 原值合计']]=='failed'
    # The same request already used its one audit. Its source facts survive;
    # the changed draft cannot borrow a second semantic-coverage decision.
    assert outcomes[reqs["比较 src_1"]] == "partial"
    assert loop._accepted_answer["audit_status"] == "unavailable" and len(loop.auxiliary_llm_client.audit_requests) == 1
    assert [c for c in current.as_dict()["claims"] if c["scope"]["dataset"] in {"src_1", "src_2"}] == retained
    assert accepted_first == first_before
    malformed=json.loads(_v2_draft(current));malformed["sections"].append({"requirement_ids":["rq_foreign"],"parts":[{"kind":"claim","ref":"claim_foreign"}]})
    safe,error=component_candidate(loop,snapshot=current,sections=_component_json.loads(json.dumps(malformed)).get('sections', []));assert error is None and has_number(safe, 'amount：后期', 11)
    assert any(i["code"]=="unknown_requirement_ref" for i in loop._accepted_answer["issues"])

    assert len(loop.auxiliary_llm_client.audit_requests) == 1


def test_missing_intent_outputs_do_not_publish_unsafe_comparison_prose(engine):
    loop,_=_actual_comparisons(engine)
    prose="本期已经满足下一窗口条件，请立即加预算。"
    from data_agent.agent.publication.contracts import ContractError
    with pytest.raises(ContractError) as refused:
        _publication_owner.publish(loop,prose)
    assert refused.value.code=='request_terminal_draft'
    body,error=component_candidate(loop,snapshot=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]),sections=_component_json.loads(_v2_draft(component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]))).get('sections', []));assert error is None
    assert has_number(body, 'amount：前期', 10) and has_number(body, 'amount：后期', 11) and prose not in body
    assert not any(t["kind"]=="text" and t["disposition"]=="accepted" for t in loop._accepted_answer["render_trace"])


def test_evidence_records_do_not_hide_distinct_comparison_windows_or_duplicate_result(engine):
    from data_agent.tools.registry import registry
    loop,_=_actual_comparisons(engine,order=(2,1))
    args={"name":"src_1","date_col":"date","metrics":"amount","period_a":"2026-09-01~2026-09-01","period_b":"2026-09-02~2026-09-02"}
    original_receipt=loop.context.analysis_state.tool_receipts[-1]["id"]
    repeat,result=_v2_execute(loop,"compare_periods",args)
    assert repeat and len([r for r in loop.context.analysis_state.tool_receipts if r["tool_name"]=="compare_periods"])==3
    # Advisory evidence never replaces or repeats a closed measurement.
    loop.context.analysis_state.evidence_records.append({"id":"advisory","claim":"amount is 999","confidence":"high"})
    host=component_snapshot(loop)
    # The actual terminal, rather than a synthetic component, binds the
    # selected original producer to this one current request's five duties.
    from tests.support.publication_runtime import native_terminal_draft
    selected=[('claim',c['id']) for c in host.as_dict()['claims']
        if any(proof['receipt_id']==original_receipt for proof in c['basis_refs'])
        and c['target']['business_product']['kind']=='measurement']
    assert len(selected)==10
    prepared=native_terminal_draft(loop,product_refs=selected)
    body,error=_publication_owner.publish(loop,prepared);assert error is None
    assert len([c for c in host.as_dict()["claims"] if c["scope"]["dataset"]=="src_1" and c["target"]["business_product"]["kind"]=="measurement"])==20  # both immutable receipts remain auditable; only declared production renders
    assert sum(row==['amount：前期','10.0（单位未知）'] for table in table_rows(body) for row in table)==1
    assert "amount is 999" not in body
    # A different exact window remains a distinct result even if totals match.
    _v2_request(loop,"比较src_1的扩展窗口",comparison_goal_deliveries('src_1',['amount'],'2026-08-31~2026-09-01','2026-09-02~2026-09-02'))
    _v2_execute(loop,"compare_periods",{**args,"period_a":"2026-08-31~2026-09-01"})
    changed=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements])
    assert len([c for c in changed.as_dict()["claims"] if c["scope"]["dataset"]=="src_1" and c["target"]["business_product"]["kind"]=="measurement"])==30
    assert len([c for c in changed.as_dict()["claims"] if c["scope"]["dataset"]=="src_1" and c["target"]["business_product"]["kind"]=="table"])==6
    assert {c["value"] for c in changed.as_dict()["claims"] if c["label"]=="前期含首尾日数"}=={1,2}



def test_python_calculation_does_not_hide_six_native_comparison_receipts(engine):
    import pandas as pd
    loop,_=_actual_comparisons(engine)
    for i in range(3,7):
        name="src_"+str(i)
        persist_original_data(loop,name,pd.DataFrame({"date":pd.to_datetime(["2026-09-01"]*3+["2026-09-02"]*4),"amount":[2*i,3*i,5*i,2*i,3*i,5*i,i]}))
        _v2_request(loop,"比较 "+name,comparison_goal_deliveries(name,['amount'],'2026-09-01~2026-09-01','2026-09-02~2026-09-02'))
        _v2_execute(loop,"compare_periods",{"name":name,"date_col":"date","metrics":"amount","period_a":"2026-09-01~2026-09-01","period_b":"2026-09-02~2026-09-02"})
    from tests.support.native_publication_cases import _operation_spec
    arguments = {"code": "df=get_dataset('src_1'); result={'rows':len(df)}", "purpose": "original rows",
        "inputs": ["src_1"], "outputs": [{"key": "rows", "kind": "measurement"}]}
    # This original goal retains an executed program result, not a professional row-count proof.
    _v2_request(loop,"保留独立Python结果",_operation_spec("run_python", arguments, ["src_1"]))
    python,result=_v2_execute(loop,"run_python",arguments)
    from data_agent.agent.publication.contracts import encode
    from tests.support.publication_runtime import _NativeProductModel
    for author in (loop.client,loop.auxiliary_llm_client):
        if isinstance(author,_NativeProductModel):author.review_execution_data.add(encode({'rows':7}))
    assert result["result_data"] == {"rows": 7} and result["inputs"] == result["dataset_reads"] == ["src_1"]
    assert result["outputs"] == arguments["outputs"] and result["replay"]["code"] == arguments["code"]
    host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(_v2_draft(host)).get('sections', []));assert error is None
    for i in range(1,7):assert _values(host,"src_"+str(i))["amount：后期"]==11*i
    assert len([c for c in host.as_dict()["claims"] if c["target"]["tool"]=="compare_periods" and c["target"]["business_product"]["kind"]=="measurement"])==60
    programs = [c for c in host.as_dict()["claims"] if c["basis_refs"][0]["receipt_id"] == python]
    assert len(programs) == 1 and programs[0]["value"] == 7
    assert programs[0]["target"]["completion_gap"]["status"] == "evidence_insufficient"
    effect = next(e for e in host.as_dict()["effects"] if e["receipt_id"] == python)
    assert effect["action"] == "run_python" and effect["details"]["outputs"] == {"rows": 7}
    assert "不证明数据统计或任意专业方法" in effect["details"]["boundary"]
    assert 'Python程序输出：{"rows":7}' in visible_text(body) and "不证明数据统计或任意专业方法" in visible_text(body)
    requirement = next(r for r in host.as_dict()["requirements"] if r["text"] == "保留独立Python结果")
    assert requirement["effect_ids"] == [effect["id"]] and not requirement["claim_ids"]
    assert any(t["kind"] == "effect" and t["ref"] == effect["id"] and t["disposition"] == "accepted" for t in loop._accepted_answer["render_trace"])
    assert all(o["status"]=="answered" for o in loop._accepted_answer["requirement_outcomes"])



def test_one_broken_source_only_loses_its_own_rows(engine):
    loop,cfg=_actual_comparisons(engine,deliveries=_WHOLE_COMPARISON_GOALS)
    receipt=loop.context.analysis_state.tool_receipts[-1]
    (cfg.sessions_resolved/loop.session_id/receipt["detail_ref"]["path"]).write_text("broken",encoding="utf-8")
    projection={}
    host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements],observed_projection=projection);body,error=component_candidate(loop,snapshot=host,delivery_projection=projection,sections=_component_json.loads(_v2_draft(host)).get('sections', []));assert error is None
    assert set(c["scope"]["dataset"] for c in host.as_dict()["claims"])=={"src_1"}
    assert has_record(body,{'前期合计':10,'后期合计':11,'差值':1,'前期有效数':3,'后期有效数':4})
    assert next(o for o in loop._accepted_answer['requirement_outcomes'] if o['requirement_id']==next(r['id'] for r in host.as_dict()['requirements'] if r['text']=='比较 src_2'))['status']=='evidence_insufficient'
    assert [o["status"] for o in loop._accepted_answer["requirement_outcomes"]]==["answered","evidence_insufficient"]



def test_forged_difference_or_binding_does_not_publish(engine):
    from data_agent.agent.publication.native import resolve_native_products
    loop,cfg=_actual_comparisons(engine,deliveries=_WHOLE_COMPARISON_GOALS);receipt=loop.context.analysis_state.tool_receipts[0]
    path=cfg.sessions_resolved/loop.session_id/receipt["detail_ref"]["path"]
    result=json.loads(path.read_text(encoding="utf-8"));result["metrics"]["amount"]["diff"]=99
    _tamper(loop,cfg,receipt["id"],result)
    with pytest.raises(ValueError) as changed_result:resolve_native_products(session_id=loop.session_id,receipt_id=receipt["id"])[0]
    assert changed_result.value.code=='result_contract_mismatch'
    projection={}
    host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements],observed_projection=projection);body,error=component_candidate(loop,snapshot=host,delivery_projection=projection,sections=_component_json.loads(_v2_draft(host)).get('sections', []));assert error is None
    assert has_record(body,{'前期合计':20,'后期合计':22,'差值':2})
    assert next(o for o in loop._accepted_answer['requirement_outcomes'] if o['requirement_id']==next(r['id'] for r in host.as_dict()['requirements'] if r['text']=='比较 src_1'))['status']=='failed'
    wrong=json.loads(_v2_draft(host));wrong["sections"][0]={"requirement_ids":[host.as_dict()["requirements"][0]["id"]],"parts":[{"kind":"claim","ref":host.as_dict()["requirements"][1]["claim_ids"][0]}]}
    body,error=component_candidate(loop,snapshot=host,delivery_projection=projection,sections=_component_json.loads(json.dumps(wrong)).get('sections', []));assert error is None
    assert any(i["code"]=="unbound_deliverable_ref" for i in loop._accepted_answer["issues"])



def test_zero_denominator_keeps_absolute_result_and_other_source(engine):
    import pandas as pd
    loop,_=_actual_comparisons(engine,frames={1:pd.DataFrame({"date":pd.to_datetime(["2026-09-01"]*2+["2026-09-02"]*3),"amount":[0,0,1,1,3]})})
    host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);values=_values(host,"src_1")
    assert [values["amount："+k] for k in ("前期","后期","差值","相对变化")]==[0,5,5,None]
    assert values["前期记录数"]==2 and values["后期记录数"]==3
    body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(_v2_draft(host)).get('sections', []));assert error is None
    assert has_pair(body,'amount：相对变化','未知') or 'amount：相对变化：未知' in visible_text(body)
    assert has_number(body, 'amount：后期', 22)



def test_two_decimal_relative_value_and_negative_base_keep_independent_rows(engine):
    import pandas as pd
    from data_agent.agent.publication.native import resolve_native_products
    frames={i:pd.DataFrame({"date":pd.to_datetime(["2026-09-01","2026-09-02"]),"amount":[a,b]}) for i,(a,b) in enumerate(((21,25),(-21,-17)),1)}
    loop,cfg=_actual_comparisons(engine,frames=frames,deliveries=_WHOLE_COMPARISON_GOALS)
    host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements])
    assert _values(host,"src_1")["amount：相对变化"]==19.05
    assert _values(host,"src_2")["amount：相对变化"]==19.05
    receipt=loop.context.analysis_state.tool_receipts[-1]
    result=json.loads((cfg.sessions_resolved/loop.session_id/receipt["detail_ref"]["path"]).read_text(encoding="utf-8"))
    result["metrics"]["amount"]["change_pct"]=19.04;_tamper(loop,cfg,receipt["id"],result)
    with pytest.raises(ValueError) as changed_result:resolve_native_products(session_id=loop.session_id,receipt_id=receipt["id"])[0]
    assert changed_result.value.code=='result_contract_mismatch'
    projection={}
    changed=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements],observed_projection=projection);body,error=component_candidate(loop,snapshot=changed,delivery_projection=projection,sections=_component_json.loads(_v2_draft(changed)).get('sections', []));assert error is None
    assert has_record(body,{'前期合计':21,'后期合计':25,'差值':4})
    assert next(o for o in loop._accepted_answer['requirement_outcomes'] if o['requirement_id']==next(r['id'] for r in changed.as_dict()['requirements'] if r['text']=='比较 src_2'))['status']=='failed'



def test_current_registered_chart_is_linked_only_to_matching_comparison(engine,monkeypatch):
    import plotly.graph_objects as go
    import pandas as pd
    monkeypatch.setattr(go.Figure,"to_image",lambda *a,**k:(_ for _ in ()).throw(RuntimeError("no static renderer")))
    loop,_=_actual_comparisons(engine,order=(2,1))
    from tests.test_evidence_receipts import _payload
    from tests.support.publication_runtime import native_tool_receipt
    source=next(r for r in loop.context.analysis_state.tool_receipts if r['method_parameters']['name']=='src_1')
    evidence=_payload(tool_calls=['compare_periods'])
    evidence.update(id='ev_registered_comparison',dataset='src_1',claim='当前两日窗口的描述性比较',
        result_summary='原前期10，后期11，差值1；不证明因果',sample_size=7,time_scope='2026-09-01~2026-09-02')
    rid,recorded=native_tool_receipt(loop,'registry','record_evidence_record',{'record_json':evidence})
    assert rid and recorded['evidence_id']=='ev_registered_comparison'
    _v2_request(loop,"src_1当前探索图",{'kind': 'chart', 'scope': {'datasets': ['src_1'],
        'parameters':{'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02',
                      'filters':{'date_column':'date'}}}})
    loop.auxiliary_llm_client.review_titles.add('Current src_1 comparison')
    _v2_execute(loop,'create_chart',{'title':'Current src_1 comparison','data':'src_1','chart_type':'line',
        'x_col':'period','y_col':'amount','purpose':'evidence','result_ref':source['detail_ref']['path'],
        'evidence_ids':'ev_registered_comparison'})
    host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);artifact=host.as_dict()["artifacts"][0]
    assert artifact["target"]["dataset"]=="src_1" and artifact["target"]["tool"]=="create_chart"
    body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(_v2_draft(host)).get('sections', []));assert error is None and "charts/" in body
    assert sum(t["kind"]=="artifact" and t["disposition"]=="accepted" for t in loop._accepted_answer["render_trace"])==1
    wrong=json.loads(_v2_draft(host));wrong["sections"].append({"requirement_ids":[next(r['id'] for r in host.as_dict()['requirements'] if r['text']=='比较 src_2')],"parts":[{"kind":"artifact","ref":artifact["id"]}]})
    body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(json.dumps(wrong)).get('sections', []));assert error is None
    assert any(i["code"]=="unbound_deliverable_ref" for i in loop._accepted_answer["issues"])
    external_source_write(loop,"src_1",pd.DataFrame({"date":pd.to_datetime(["2026-09-01","2026-09-02"]),"amount":[999,999]}),restore=True)
    current=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements])
    assert current.as_dict()["artifacts"]==[] and _values(current,"src_2")["amount：后期"]==22


from tests.test_trusted_publication_semantics import engine,execute as _v2_execute
from tests.test_trusted_publication_runtime import request as _v2_request,draft as _v2_draft


def _actual_comparisons(engine,frames=None,*,order=(1,2),deliveries=None):
    import pandas as pd
    loop,cfg=engine
    persist_original_data(loop,"F-SALES",pd.DataFrame({"date":pd.date_range("2026-09-01",periods=12),"amount":[10]*12}))
    for n in order:
        name="src_"+str(n)
        source=frames[n] if frames and n in frames else pd.DataFrame({"date":pd.to_datetime(["2026-09-01"]*3+["2026-09-02"]*4),"amount":[2*n,3*n,5*n,2*n,3*n,5*n,n]})
        persist_original_data(loop,name,source)
        _v2_request(loop,"比较 "+name,deliveries[name] if deliveries is not None else comparison_goal_deliveries(name,['amount'],'2026-09-01~2026-09-01','2026-09-02~2026-09-02'))
        _,result=_v2_execute(loop,"compare_periods",{"name":name,"date_col":"date","metrics":"amount","period_a":"2026-09-01~2026-09-01","period_b":"2026-09-02~2026-09-02"})
        if not frames or n not in frames: assert result["period_a"]["rows"]==3 and result["period_b"]["rows"]==4
        else: assert result["period_a"]["rows"]+result["period_b"]["rows"]==len(frames[n])
    return loop,cfg
