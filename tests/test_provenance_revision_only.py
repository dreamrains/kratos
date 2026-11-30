from tests.support.component_drafts import component_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""Original provenance oracles on the approved single v2 publication path.

SHA/current identity proves which bytes were measured, not real-world origin.
Historical function names are retained. The old automatic revision exemption
and lexicon annotation are retired; a bounded audit handles open provenance.
These fixed decisions test localization/budget, not natural semantic quality.
"""
import json
from tests.test_trusted_publication_semantics import engine, execute
from tests.test_trusted_publication_runtime import request, draft
from data_agent.agent.publication.service import PublicationService
from data_agent.agent.publication.contracts import encode

ORIGIN_CLAUSE="这份文件的取值特征表明它是典型模板/占位符特征的数据。"


def _source(engine):
    loop,_=engine
    request(loop,"描述当前数据并说明来源边界",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}},kind="result",purposes=["interpretation"])
    rid,_=execute(loop,"describe_dataset",{"name":"orders"})
    snapshot=component_snapshot(loop)
    claim=next(c for c in snapshot.as_dict()["claims"] if c["basis_refs"][0]["result_path"]==["shape","rows"])
    assert claim["value"]==12 and claim["basis_refs"][0]["receipt_id"]==rid
    return snapshot,claim


def _proposal(snapshot,claim,text):
    payload=json.loads(draft(snapshot))
    payload["sections"][0]["parts"].append({"kind":"text","purpose":"interpretation","text":text,"claim_refs":[claim["id"]]})
    return payload


def _auditor(calls,disposition):
    def audit(candidate):
        calls.append(candidate)
        from tests.support.audit_return import bind,document
        return bind(candidate,document(candidate,[{"part_id":p["part_id"],"disposition":disposition,"reason":"original bytes do not establish real-world provenance",
                          "evidence_refs":p.get("support_refs") or p["requirement_ids"]+p["claim_refs"]} for p in candidate["parts"]]))
    return audit


def _assert_preserved(answer,snapshot):
    assert answer["source_snapshot"]["claims"]==snapshot.as_dict()["claims"]
    # The accepted claims are the products the fixed draft selected (no host-mandatory claim_ids).
    from tests.support.component_drafts import selected_product_ids
    chosen=selected_product_ids(snapshot.as_dict())
    assert {t["ref"] for t in answer["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"}=={
        item["id"] for item in snapshot.as_dict()["claims"] if item["id"] in chosen["claim"]}


def test_origin_finding_is_revision_only_classification(engine):
    snapshot,claim=_source(engine)
    calls=[]
    service=PublicationService(snapshot,auditor=_auditor(calls,"reject"))
    payload=_proposal(snapshot,claim,ORIGIN_CLAUSE)
    first=compose_component(service, sections=_component_json.loads(encode(payload)).get('sections', [])).as_dict()
    assert ORIGIN_CLAUSE not in first["body"] and len(calls)==1
    assert first["requirement_outcomes"][0]["status"]=="partial"
    _assert_preserved(first,snapshot)
    assert compose_component(service, sections=_component_json.loads(encode(payload)).get('sections', [])).as_dict()==first and len(calls)==1
    payload["sections"][0]["parts"][-1]["text"]="修订后仍断定是占位符数据。"
    second=compose_component(service, sections=_component_json.loads(encode(payload)).get('sections', [])).as_dict()
    assert "修订后仍断定" not in second["body"] and len(calls)==1
    assert second["audit_status"]=="unavailable"
    _assert_preserved(second,snapshot)


def test_closed_class_findings_still_block_every_pass(engine):
    snapshot,claim=_source(engine)
    calls=[]
    service=PublicationService(snapshot,auditor=_auditor(calls,"accept"))
    for wrong in (99,999):
        payload=json.loads(draft(snapshot))
        payload["sections"][0]["parts"].append({"kind":"claim","ref":claim["id"],"value":wrong})
        answer=compose_component(service, sections=_component_json.loads(encode(payload)).get('sections', [])).as_dict()
        assert any(i["code"]=="invalid_fields" for i in answer["issues"])
        _assert_preserved(answer,snapshot)
        assert next(c for c in answer["source_snapshot"]["claims"] if c["id"]==claim["id"])["value"]==12
    assert len(calls)==1
    assert [p['kind'] for p in calls[0]['parts']]==['request']
    assert all('value' not in n for n in calls[0]['answer_context']['nodes'])


def test_appendix_renders_host_provenance_annotation(engine):
    snapshot,claim=_source(engine)
    text="当前回执对应的文件字节可核；其真实业务来源未经证实。"
    calls=[]
    answer=compose_component(PublicationService(snapshot,auditor=_auditor(calls,"accept")), sections=_component_json.loads(encode(_proposal(snapshot,claim,text))).get('sections', [])).as_dict()
    assert text in answer["body"] and len(calls)==1
    assert all(c["unit"]!="provenance_status" for c in snapshot.as_dict()["claims"])
    _assert_preserved(answer,snapshot)


def test_appendix_without_flag_has_no_provenance_annotation(engine):
    snapshot,_=_source(engine)
    answer=compose_component(PublicationService(snapshot), sections=_component_json.loads(draft(snapshot)).get('sections', [])).as_dict()
    assert ORIGIN_CLAUSE not in answer["body"] and "真实业务来源" not in answer["body"]
    assert answer["audit_status"]=="unavailable"
    assert answer['requirement_outcomes'][0]['status']!='answered'
    _assert_preserved(answer,snapshot)
