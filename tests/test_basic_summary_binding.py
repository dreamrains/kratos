from tests.support.rendered_text import span_text
from tests.support.publication_inputs import persist_original_data
from tests.support.component_drafts import component_candidate, component_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""Descriptive summaries retain actual source values and reject model substitution."""
from copy import deepcopy
from tests.support.source_units import external_source_write
import json
import pandas as pd
import pytest
from tests.test_trusted_publication_semantics import engine,execute
from tests.test_trusted_publication_runtime import request,draft
from data_agent.agent.publication.contracts import encode
from data_agent.agent.publication.service import PublicationService
def _small(loop):
    persist_original_data(loop,"orders",pd.DataFrame({"day":pd.date_range("2026-09-01",periods=2),"amount":[10,20]}))


def _values(snapshot):
    return {c["label"]:c["value"] for c in snapshot.as_dict()["claims"]}


def test_basic_summary_uses_current_frame_and_keeps_prose_separate(engine):
    loop,_=engine;_small(loop)
    request(loop,"计算当前观测",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    request(loop,"解释当前观测",kind="presentation")
    execute(loop,"describe_dataset",{"name":"orders"})
    snapshot=component_snapshot(loop)
    values=_values(snapshot)
    assert values["记录数"]==2 and values["amount：sum"]==30 and values["观测日期含首尾日数"]==2
    assert next(c for c in snapshot.as_dict()["claims"] if c["label"]=="amount：sum")["unit"] is None
    prose="This is a descriptive result; the cause remains unknown."
    payload=json.loads(draft(snapshot))
    payload["sections"][0]["parts"].append({"kind":"text","purpose":"interpretation","text":prose,
        "claim_refs":[c["id"] for c in snapshot.as_dict()["claims"]]})
    calls=[]
    def audit(candidate):
        calls.append(candidate)
        from tests.support.audit_return import bind,document
        return bind(candidate,document(candidate,[{"part_id":p["part_id"],"disposition":"accept","reason":"descriptive scope",
                "evidence_refs":p["requirement_ids"]+p["claim_refs"]} for p in candidate["parts"]]))
    answer=compose_component(PublicationService(snapshot,auditor=audit), sections=_component_json.loads(encode(payload)).get('sections', [])).as_dict()
    assert len(calls)==1 and prose in answer["body"]
    for trace in answer["render_trace"]:
        if trace["kind"]=="text" and trace["disposition"]=="accepted":
            assert answer["body"][trace["start"]:trace["end"]]==prose


@pytest.mark.parametrize("fault",["wrong_model_sum","stale_version","tampered_result"])
def test_basic_summary_rejects_wrong_sum_stale_version_and_tampered_binding(engine,fault):
    loop,cfg=engine;_small(loop)
    root=request(loop,"计算当前观测",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders"})
    snapshot=component_snapshot(loop)
    if fault=="wrong_model_sum":
        claim=next(c for c in snapshot.as_dict()['claims'] if c['label']=='amount：sum')
        answer=compose_component(PublicationService(snapshot),sections=json.loads(draft(snapshot))['sections'],
            selected={('claim',claim['id']):[snapshot.as_dict()['requirements'][0]['id']]}).as_dict()
        assert _values(snapshot)['amount：sum']==30
        assert any(t['ref']==claim['id'] and '30' in span_text(answer, t) for t in answer['render_trace'] if t['kind']=='claim')
    else:
        if fault=="stale_version": external_source_write(loop,"orders",pd.DataFrame({"amount":[999]}))
        else:
            receipt=loop.context.analysis_state.tool_receipts[-1]
            (cfg.sessions_resolved/loop.session_id/receipt["detail_ref"]["path"]).write_text("tampered",encoding="utf-8")
        current=component_snapshot(loop)
        assert current.as_dict()["claims"]==[]
        # The unverifiable product leaves no delivery: the host gap is the
        # receipt-level failure that removed it from the current catalogue.
        assert current.as_dict()['requirements'][0]['claim_ids']==[]
        assert [g['code'] for g in loop._publication_runtime.gaps]==['result_file_digest' if fault=='tampered_result' else 'receipt_unavailable']


def test_described_table_renders_only_packet_bound_observations(engine):
    loop,_=engine
    request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders"})
    snapshot=component_snapshot(loop)
    values=_values(snapshot)
    assert values["记录数"]==12 and values["amount：sum"]==180 and values["观测日期含首尾日数"]==12
    answer=compose_component(PublicationService(snapshot), sections=_component_json.loads(draft(snapshot)).get('sections', [])).as_dict()
    # The accepted claims are the products the fixed draft selected (no host-mandatory claim_ids).
    from tests.support.component_drafts import selected_product_ids
    chosen=selected_product_ids(snapshot.as_dict(),loop=loop)
    assert {t["ref"] for t in answer["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"}=={c["id"] for c in snapshot.as_dict()["claims"] if c["id"] in chosen["claim"]}
    # The terminal's numeric display field retired with the typed channel. The
    # same guarantee now holds where it matters: the host binds the current
    # value, and any hand-written 181 stays an unbound number for the one review.
    claim=next(c for c in snapshot.as_dict()['claims'] if c['label']=='amount：sum')
    assert claim['value']==180
    selected=compose_component(PublicationService(snapshot),sections=json.loads(draft(snapshot))['sections'],
        selected={('claim',claim['id']):[snapshot.as_dict()['requirements'][0]['id']]}).as_dict()
    assert any(t['ref']==claim['id'] and '180' in span_text(selected, t) for t in selected['render_trace'] if t['kind']=='claim')


def test_described_table_rejects_ambiguous_observations(engine):
    loop,_=engine
    root=request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders"})
    state=loop.context.analysis_state
    state.tool_receipts.append(deepcopy(state.tool_receipts[-1]))
    snapshot=component_snapshot(loop)
    assert snapshot.as_dict()["claims"]==[]
    # Two receipts claim the same observation: the host reports the
    # uniqueness failure for the duplicated receipt and binds no product.
    assert snapshot.as_dict()['requirements'][0]['claim_ids']==[]
    assert [g['code'] for g in loop._publication_runtime.gaps]==['result_receipt']*2


def test_described_only_does_not_reuse_python_summary_when_other_host_claims_exist(engine):
    loop,_=engine;_small(loop)
    request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"run_python",{"code":"result = {'amount_sum': float(get_dataset('orders')['amount'].sum())}",'inputs':['orders'],'outputs':[{'key':'amount_sum','kind':'measurement'}]})
    current=component_snapshot(loop).as_dict()
    assert current['requirements'][0]['claim_ids']==[]
    # No declared product is discharged by another tool's result (the projection of the
    # declared delivery left with the ledger; the empty claim_ids above carry the fact).
    # A valid Python calculation is retained but cannot discharge another tool's obligation.
    assert any(c["value"]==30.0 and c["basis_refs"][0]["result_path"]==["result_data","amount_sum"] for c in current["claims"])
    execute(loop,"describe_dataset",{"name":"orders","record_count":True,"sum_columns":["amount"]})
    current=component_snapshot(loop).as_dict()
    # The requirement's declared products are its describe_dataset claims (no host-mandatory claim_ids).
    from tests.support.native_publication_cases import declared_product_ids
    bound=declared_product_ids(current)
    assert bound and all(c["target"]["tool"]=="describe_dataset" for c in current["claims"] if c["id"] in bound)


def test_described_summary_precedes_supplemental_python_and_host_recomputes_rows(engine):
    loop,_=engine;_small(loop)
    request(loop,"计算当前观测",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"run_python",{"code":"result = {'amount_sum': float(get_dataset('orders')['amount'].sum())}",'inputs':['orders'],'outputs':[{'key':'amount_sum','kind':'measurement'}]})
    before=component_snapshot(loop)
    assert "记录数" not in _values(before) and "观测日期含首尾日数" not in _values(before)
    execute(loop,"describe_dataset",{"name":"orders","record_count":True,"sum_columns":["amount"]})
    current=component_snapshot(loop)
    values=_values(current)
    assert values["记录数"]==2 and values["观测日期含首尾日数"]==2 and values["amount：sum"]==30
    body,error=component_candidate(loop,snapshot=current,sections=_component_json.loads(draft(current)).get('sections', []));assert error is None
    answer=loop._accepted_answer
    assert answer["requirement_outcomes"][0]["status"]=="answered", {"requirements":current.as_dict()["requirements"],"outcomes":answer["requirement_outcomes"]}
    assert {c["target"]["tool"] for c in current.as_dict()["claims"]}=={"run_python","describe_dataset"}
