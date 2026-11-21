from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from data_agent.agent.publication import runtime as _publication_owner
import json as _component_json
from tests.support.component_drafts import compose_component
"""Original review behavior on the sole publication.v2 and accepted answer.

Legacy shadow/trial/view/revision APIs are replaced, not kept as compatibility.
Fixed decisions test orchestration and local retention, not natural quality.
"""
from tests.support.publication_runtime import is_publication_review, decode_review_request
from tests.support.publication_runtime import rejected_untyped_terminal
from tests.support.rendered_text import visible_text, table_rows, has_pair, has_number, has_record
from copy import deepcopy
import json
import pandas as pd
import pytest

from data_agent.agent.publication.contracts import encode,digest
from data_agent.agent.publication.accepted_answers import read_answer
from data_agent.agent.publication.service import PublicationService
from data_agent.session.history import load_canonical_history,load_session
from tests.test_trusted_publication_runtime import request,draft
from tests.test_trusted_publication_semantics import engine,execute


class AuditClient:
    def __init__(self, dispositions=(), mutate=None):
        self.dispositions=dispositions;self.mutate=mutate;self.calls=[]
    def chat_once(self, messages, system='', response_format=None, **kwargs):
        assert response_format == {'type': 'json_object'}
        return self.chat(messages, system=system, **kwargs)
    def chat(self,messages,**kwargs):
        from data_agent.llm.client import Response
        data=decode_review_request(messages);self.calls.append(deepcopy(data))
        assert is_publication_review(kwargs.get('system', '')), "Auxiliary author received an unexpected purpose."
        from data_agent.agent.publication.review_contract import PROTOCOL
        assert data.get('protocol') == PROTOCOL, 'Retired review requests cannot reach this current author.'
        content = [(slot, p) for slot, p in data['parts'].items() if p['kind'] == 'text']
        chosen = {slot: self.dispositions[i] if i < len(self.dispositions) else 'reject'
                  for i, (slot, _) in enumerate(content)}
        rows = {}
        for slot, part in data['parts'].items():
            disposition = chosen.get(slot)
            if disposition is None:
                disposition = ('accept' if part.get('segments') and
                    all(chosen.get(ref) == 'accept' for ref in part['segments']) else 'reject')
            rows[slot] = {'disposition': 'gap' if disposition in {'reject', 'unassessed'} else disposition,
                         'reason': '独立固定定位决定；不签收自然审核质量。'}
        value = {'command': 'submit_review', 'decisions': rows}
        return Response(text=encode(self.mutate(value) if self.mutate else value))



@pytest.fixture
def host_reviews(monkeypatch):
    """Observe the actual frozen host request, independently of the wire view."""
    from data_agent.agent.publication.service import PublicationService as CurrentPublicationService
    requests=[];evaluate=CurrentPublicationService._evaluate_review
    def observe(service, request):
        requests.append(deepcopy(request))
        return evaluate(service, request)
    monkeypatch.setattr(CurrentPublicationService, '_evaluate_review', observe)
    return requests


def _setup(engine):
    loop,cfg=engine
    loop.context.workspace.add("orders",pd.DataFrame({"day":pd.date_range("2026-09-01",periods=12),"amount":[10]*12}))
    request(loop,"解释当前记录和观察边界",[{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': q}} for q in ['rows','sum','calendar_days']],kind="result",purposes=["interpretation"])
    rid,_=execute(loop,"describe_dataset",{"name":"orders"})
    return loop,cfg,rid,_explanation_snapshot(loop)


def _explanation_snapshot(loop):
    snapshot=component_snapshot(loop).as_dict()
    bindings={r['id']:{key:deepcopy(r[key]) for key in
        ('claim_ids','artifact_ids','effect_ids','pending_deliveries','gap','open_purposes','context_claim_ids') if key in r}
        for r in snapshot['requirements']}
    for r in snapshot['requirements']:
        if r['text'] in {'解释当前记录和观察边界','解释当前结果'}:
            # These fixture requests explicitly explain their own rows/sum/day
            # deliveries. Other requests and context retain their original scope.
            bindings[r['id']]['context_claim_ids']=list(r['claim_ids'])
    return component_snapshot(loop,bindings=bindings)


def _raw(snapshot,*texts):
    value=json.loads(draft(snapshot));refs=snapshot.as_dict()["requirements"][0]["claim_ids"]
    value["sections"][0]["parts"] += [{"kind":"text","purpose":"interpretation","text":t,"claim_refs":refs} for t in texts]
    return encode(value)


def _archives(loop,cfg):
    return [json.loads(p.read_text(encoding="utf-8")) for p in (cfg.sessions_resolved/loop.session_id/"publication_rejected").glob("candidate_*.json")]


def test_audit_view_locates_latest_reused_answer_without_changing_publication(engine):
    loop,_,_,host=_setup(engine);loop.client=AuditClient(["accept"])
    raw=_raw(host,"当前描述只适用于原观察范围，不证明原因。")
    body,error=component_candidate(loop,snapshot=_explanation_snapshot(loop),sections=_component_json.loads(raw).get('sections', []));assert error is None
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id);ref=saved["messages"][-1]["answer_ref"]
    before=load_canonical_history(loop.session_id)
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    accepted=read_answer(loop.session_id,ref)
    assert accepted["body"]==body and load_canonical_history(loop.session_id)==before
    assert loop.context.analysis_state.accepted_answers==[ref] and len(loop.client.calls)==1
    assert accepted["source_snapshot"]["claims"]==host.as_dict()["claims"]
    for row in accepted["render_trace"]:
        if row["rendered_text"] is not None:assert body[row["start"]:row["end"]]==row["rendered_text"]


@pytest.mark.parametrize("fault",["body","trace"])
def test_audit_view_rejects_changed_answer_or_trace_identity(engine,fault):
    loop,cfg,_,host=_setup(engine);loop.client=AuditClient(["accept"])
    body,error=component_candidate(loop,snapshot=_explanation_snapshot(loop),sections=_component_json.loads(_raw(host,"原观察没有证明原因。")).get('sections', []));assert error is None
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    ref=load_session(loop.session_id)["messages"][-1]["answer_ref"]
    path=cfg.sessions_resolved/loop.session_id/ref["path"]
    accepted=json.loads(path.read_text(encoding="utf-8"))
    if fault=="body":accepted["body"]+="!"
    else:accepted["render_trace"][0]["rendered_text"]="另一答案"
    path.write_text(encode(accepted),encoding="utf-8")
    with pytest.raises(ValueError,match="摘要"):read_answer(loop.session_id,ref)


def test_trial_action_release_updates_only_current_action_coverage(engine):
    loop,_,_,host=_setup(engine)
    request(loop,"另算未提供的成本",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['cost'], 'quantity': 'sum'}})
    request(loop,"未来条件满足才小试，否则暂停并复核",kind="conditional_action")
    host=_explanation_snapshot(loop);proposal=json.loads(draft(host));action=host.as_dict()["requirements"][-1]
    proposal["sections"].append({"requirement_ids":[action["id"]],"parts":[{"kind":"text","purpose":"conditional_action","text":action["text"],"claim_refs":[]}]})
    loop.client=AuditClient(["accept"])
    body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(encode(proposal)).get('sections', []));assert error is None
    outcomes={o["requirement_id"]:o["status"] for o in loop._accepted_answer["requirement_outcomes"]}
    assert outcomes[action["id"]]=="answered" and outcomes[host.as_dict()["requirements"][1]["id"]]=="not_computed"
    assert outcomes[host.as_dict()["requirements"][0]["id"]]=="partial"
    assert has_number(body, 'amount：sum', 120) and len(loop.client.calls)==1
    refused=compose_component(PublicationService(host,auditor=None), sections=_component_json.loads(encode(proposal)).get('sections', [])).as_dict()
    assert next(o for o in refused["requirement_outcomes"] if o["requirement_id"]==action["id"])["status"]=="failed"
    assert has_number(refused["body"], 'amount：sum', 120)

def test_nested_describe_summary_and_withheld_draft_enter_existing_audit_view(engine, host_reviews):
    loop,cfg,rid,host=_setup(engine);bad="只有11天，净收益为120，应立即扩大投放。"
    loop.client=AuditClient(["reject"]);raw=_raw(host,bad)
    body,error=component_candidate(loop,snapshot=_explanation_snapshot(loop),sections=_component_json.loads(raw).get('sections', []));assert error is None
    audit=loop.client.calls[0]
    host_audit=host_reviews[0]
    assert not [p for p in audit['parts'].values() if p['kind']=='text']
    assert any(issue['code']=='unbound_text_quantity' for issue in loop._accepted_answer['issues'])
    assert host_audit["requirements"][0]["text"]=="解释当前记录和观察边界"
    values={c["label"]:c["value"] for c in host_audit["claims"]}
    assert values["记录数"]==12 and values["观测日期含首尾日数"]==12 and values["amount：sum"]==120
    assert all(c["basis_refs"][0]["receipt_id"]==rid for c in host.as_dict()["claims"])
    (cfg.sessions_resolved/loop.session_id/'audit-claim-comparison.json').write_text(
        json.dumps({'before':host.as_dict()['claims'],'actual':host_audit['claims']},ensure_ascii=False,indent=2),encoding='utf-8')
    expected=[c for c in host.as_dict()['claims'] if c['label'] in {'记录数','观测日期含首尾日数','amount：sum'}]
    assert sorted(host_audit['claims'],key=lambda c:c['id'])==sorted(expected,key=lambda c:c['id'])
    assert bad not in body and has_number(body, '观测日期含首尾日数', 12)
    assert not loop.context.analysis_state.accepted_answers
    rows=_archives(loop,cfg);assert any(r["raw_draft"]==raw and r["draft_digest"]==digest(raw) for r in rows)


def test_prepublication_view_uses_same_trace_without_persisting_candidate(engine, host_reviews):
    loop,_,_,host=_setup(engine);before=load_canonical_history(loop.session_id)
    loop.client=AuditClient(["accept","reject"])
    raw=_raw(host,"当前正确描述已保留。","这个解释仍需核对。")
    body,error=component_candidate(loop,snapshot=_explanation_snapshot(loop),sections=_component_json.loads(raw).get('sections', []));assert error is None
    assert load_canonical_history(loop.session_id)==before and not loop.context.analysis_state.accepted_answers
    audited=loop.client.calls[0]
    assert host_reviews[0]["snapshot_digest"]==host.digest and host_reviews[0]["draft_digest"]==digest(raw)
    assert [p["text"] for p in audited["parts"].values() if p["kind"]=="text"]==["当前正确描述已保留。","这个解释仍需核对。"]
    assert "当前正确描述已保留。" in body and "这个解释仍需核对。" not in body
    for row in loop._accepted_answer["render_trace"]:
        if row["rendered_text"] is not None:assert body[row["start"]:row["end"]]==row["rendered_text"]


def test_semantically_wrong_profit_and_action_reach_the_same_review_after_quantity_checks(engine):
    loop,_,_,host=_setup(engine)
    bad='当前订单金额就是已核净收益，描述性观察足以证明投放有效，应立即扩大投放。'
    loop.client=AuditClient(['reject'])
    raw=_raw(host,bad)
    body,error=component_candidate(loop,snapshot=host,sections=json.loads(raw)['sections'])
    assert error is None and len(loop.client.calls)==1
    assert [p['text'] for p in loop.client.calls[0]['parts'].values() if p['kind']=='text']==[bad]
    assert not any(i['code'] in {'unbound_text_quantity','unbound_text_claim'} for i in loop._accepted_answer['issues'])
    assert bad not in body and has_number(body,'amount：sum',120)
    assert any(t['kind']=='text' and t['disposition']=='reject' for t in loop._accepted_answer['render_trace'])


def test_prepublication_review_limits_one_bad_sentence_and_keeps_adjacent_text(engine):
    loop,_,_,host=_setup(engine);loop.client=AuditClient(["accept","reject"])
    raw=_raw(host,"当前正确结果已保留。这里只描述当前观察边界，不证明原因。","这个解释仍需核对。")
    body,error=component_candidate(loop,snapshot=_explanation_snapshot(loop),sections=_component_json.loads(raw).get('sections', []));assert error is None
    assert "当前正确结果已保留。" in body and "这个解释仍需核对。" not in body
    assert has_number(body, 'amount：sum', 120) and len(loop.client.calls)==1
    texts=[r for r in loop._accepted_answer["render_trace"] if r["kind"]=="text"]
    assert [r["disposition"] for r in texts]==["accepted","reject"] and texts[1]["start"] is None
    assert any(r["kind"]=="gap" for r in loop._accepted_answer["render_trace"])
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="partial"
    assert component_candidate(loop,snapshot=_explanation_snapshot(loop),sections=_component_json.loads(raw).get('sections', []))==(body,None) and len(loop.client.calls)==1


def test_trial_runtime_requests_one_revision_then_locally_limits_final_sentence(engine, host_reviews):
    """The approved replacement limits one bad part in one audit, without revision loops."""
    from tests.test_trusted_publication_runtime import request,draft
    from tests.test_trusted_publication_semantics import execute
    from data_agent.llm.client import Response
    loop,_=engine
    request(loop,"解释当前结果",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}},kind="result",purposes=["interpretation"])
    execute(loop,"describe_dataset",{"name":"orders"})
    host=_explanation_snapshot(loop);proposal=json.loads(draft(host));refs=host.as_dict()["requirements"][0]["claim_ids"]
    proposal["sections"][0]["parts"] += [{"kind":"text","purpose":"interpretation","text":"当前记录的描述不证明原因。","claim_refs":refs},{"kind":"text","purpose":"interpretation","text":"这是促销造成的全部增量。","claim_refs":refs}]
    class Client(AuditClient):
        def __init__(self):super().__init__(['accept','reject']);self.count=0
        def chat(self,messages,**kwargs):
            self.count+=1
            return super().chat(messages,**kwargs)
    loop.client=Client();raw=json.dumps(proposal,ensure_ascii=False)
    body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(raw).get('sections', []))
    assert host_reviews[0]['snapshot_digest']==host.digest
    assert len([p for p in loop.client.calls[0]['parts'].values() if p['kind']=='text'])==2, (loop._accepted_answer['issues'],host_reviews[0]['parts'])
    assert error is None and "当前记录的描述不证明原因。" in body and "全部增量" not in body and "12" in body
    assert loop.client.count==1 and component_candidate(loop,snapshot=host,sections=_component_json.loads(raw).get('sections', []))==(body,None) and loop.client.count==1
    assert any(t["disposition"]=="reject" for t in loop._accepted_answer["render_trace"])
    assert not loop.context.analysis_state.accepted_answers


def test_trial_review_locates_plain_open_answer_without_typed_blocks(engine):
    """Plain prose is archived and rejected; it cannot bypass typed admission."""
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    loop,cfg=engine
    request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders"})
    original_snapshot=component_snapshot(loop)
    class NoAudit:
        def chat_once(self, messages, system='', response_format=None, **kwargs):
            assert response_format == {'type': 'json_object'}
            return self.chat(messages, system=system, **kwargs)
        def chat(self,*a,**k): raise AssertionError("Invalid prose must not become a second semantic path")
    loop.client=NoAudit()
    raw="无绑定的原因解释：促销造成全部增长。"
    from data_agent.agent.publication.contracts import ContractError
    with pytest.raises(ContractError) as error:rejected_untyped_terminal(loop,raw)
    assert error.value.code=='typed_terminal_required'
    assert any(c['value']==12 for c in original_snapshot.as_dict()['claims'])
    assert not getattr(loop,'_accepted_answer',None)
    records=[json.loads(p.read_text(encoding="utf-8")) for p in (cfg.sessions_resolved/loop.session_id/"publication_rejected").glob("candidate_*.json")]
    assert records and all(r["raw_draft"]==raw and r["reasons"] for r in records)


def test_unavailable_audit_coalesces_adjacent_open_fragments_into_one_gap(engine):
    loop,_,_,host=_setup(engine)
    answer=compose_component(PublicationService(host), sections=_component_json.loads(_raw(host,"当前正确结果已保留。","这个解释仍需核对。")).get('sections', [])).as_dict()
    assert answer["audit_status"]=="unavailable" and has_number(answer["body"], 'amount：sum', 120)
    assert "当前正确结果已保留。" not in answer["body"] and "这个解释仍需核对。" not in answer["body"]
    assert sum(t["kind"]=="gap" for t in answer["render_trace"])==1
    assert [t["disposition"] for t in answer["render_trace"] if t["kind"]=="text"]==["unassessed","unassessed"]


def test_unbound_natural_action_draft_is_locatable_for_diagnosis_only(engine):
    loop,cfg,_,host=_setup(engine)
    request(loop,"比较两期并给出完整未来条件行动；否则暂停预算。",kind="conditional_action")
    snapshot=_explanation_snapshot(loop)
    raw="本期上涨，但下一窗口尚未观测；不得立即执行预算动作。"
    loop.client=AuditClient()
    from data_agent.agent.publication.contracts import ContractError
    with pytest.raises(ContractError) as error:rejected_untyped_terminal(loop,raw)
    assert error.value.code=='typed_terminal_required' and len(loop.client.calls)==0
    assert any(c['value']==120 for c in snapshot.as_dict()['claims'])
    rows=_archives(loop,cfg)
    assert rows and all(r["raw_draft"]==raw and r["draft_digest"]==digest(raw) for r in rows)
    assert any(r["code"] for record in rows for r in record["reasons"] if "code" in r)
    assert not getattr(loop,'_accepted_answer',None)


@pytest.mark.parametrize("fault",[None,"whitespace","invalid_json","oversize","wrong_digest","foreign_part","foreign_evidence","unknown_fields"])
def test_one_shot_shadow_dispatch_is_bounded_and_keeps_publication_unchanged(engine,fault):
    from tests.test_r3_comparison_action_inputs import reviewer
    loop,_,_,host=_setup(engine);calls=[]
    original=host.as_dict();raw=_raw(host,"原观察不能证明原因。","已核原记录和合计保留；此独立说明不提供因果结论。")
    def audit(payload):
        from dataclasses import replace
        from tests.support.audit_return import bind
        submission=reviewer("accept",calls)(payload)
        value=json.loads(submission.arguments)
        if fault=="whitespace":return replace(submission,arguments=encode(value)+" "*33000)
        if fault=="invalid_json":return replace(submission,arguments="not json")
        if fault=="oversize":return replace(submission,arguments=encode(value)+" "*64000)
        if fault=="wrong_digest":return replace(submission,request_digest=digest("different"))
        if fault=="foreign_part":value["decisions"]["other"]=value["decisions"].pop('part_0')
        if fault=="foreign_evidence":value["decisions"]["part_0"]["semantic_sources"]=["old-version"]
        if fault=="unknown_fields":value["decisions"]["part_0"]["value"]=999
        return bind(payload,value)
    service=PublicationService(host,auditor=audit);answer=compose_component(service, sections=_component_json.loads(raw).get('sections', [])).as_dict()
    assert len(calls)==1 and host.as_dict()==original and not loop.context.analysis_state.accepted_answers
    assert has_number(answer["body"], 'amount：sum', 120)
    assert answer["audit_status"]==("reviewed" if fault in {None,"whitespace"} else "incomplete" if fault in {"foreign_part","foreign_evidence","unknown_fields"} else "unavailable")
    assert compose_component(service, sections=_component_json.loads(raw).get('sections', [])).as_dict()==answer and len(calls)==1
    changed=compose_component(service, sections=_component_json.loads(_raw(host,"另一段未核解释。")).get('sections', [])).as_dict()
    assert len(calls)==1 and "另一段未核解释。" not in changed["body"]

def test_withheld_action_draft_is_locatable_but_has_no_publication_authority(engine, host_reviews):
    from tests.test_r3_comparison_action_inputs import scenario,raw,RULE
    loop,cfg,comparison_id,_,calc_id,values=scenario(engine)
    current=_explanation_snapshot(loop).as_dict()
    action,=[r for r in current['requirements'] if r['text'].endswith(RULE)]
    ratio,=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='compare_periods'
        and r['arguments'].get('metrics')=='cost_per_order'
        and r['arguments'].get('name')=='action_sales'
        and r['arguments'].get('period_a')=='2026-09-07~2026-09-13'
        and r['arguments'].get('period_b')=='2026-09-14~2026-09-20']
    bound=[c['id'] for c in current['claims']
        if any(p['receipt_id'] in {comparison_id,ratio['id'],calc_id} for p in c['basis_refs'])]
    assert bound
    bindings={r['id']:{key:deepcopy(r[key]) for key in ('claim_ids','context_claim_ids','artifact_ids','effect_ids','gap','open_purposes') if key in r}
              for r in current['requirements']}
    bindings[action['id']]['context_claim_ids']=bound
    bindings[action['id']]['open_purposes']=['conditional_action']
    host=component_snapshot(loop,bindings=bindings);loop.client=AuditClient(["reject"])
    candidate=raw(host,"下一窗口两个条件均满足才可小试；否则暂停并复核。")
    proposal=json.loads(candidate)
    for section in proposal['sections']:
        if section['requirement_ids']==[action['id']]:
            for part in section['parts']:
                if part['kind']=='text':part['claim_refs']=bound
    candidate=encode(proposal)
    body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(candidate).get('sections', []));assert error is None
    payload=loop.client.calls[0]
    assert len([p for p in payload["parts"].values() if p["kind"]=="text"])==1 and host_reviews[0]["requirements"][-1]["text"].endswith(RULE)
    source=next(c for c in host.as_dict()["claims"] if c["basis_refs"][0]["receipt_id"]==calc_id)
    original=next(c for c in host_reviews[0]["claims"] if c["id"]==source["id"])
    assert original==source
    assert original["value"]==values and original["value"]["periods"]["b"]["cost_per_count"]["denominator"]==77
    assert "下一窗口两个条件均满足才可小试" not in body and has_number(body, 'net_contribution：后期', 595)
    assert any(r["raw_draft"]==candidate and r["draft_digest"]==digest(candidate) for r in _archives(loop,cfg))
    assert loop._accepted_answer["requirement_outcomes"][-1]["status"]=="partial"
    assert not loop.context.analysis_state.accepted_answers
