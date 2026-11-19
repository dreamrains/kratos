from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from tests.test_trusted_publication_pipeline import accept_all
from tests.test_trusted_publication_semantics import engine,execute
from tests.test_trusted_publication_runtime import request,draft
from tests.support.publication_runtime import snapshot_for_turn
from tests.support.publication_runtime import publish, commit
from tests.support.publication_runtime import PublicationService
from data_agent.agent.publication.contracts import encode
from data_agent.session.history import save_session,load_canonical_history
import json
import pytest







def test_ac16_two_explicit_requirements_cannot_be_satisfied_by_one_metric(engine):
    loop,_=engine
    request(loop,"回答收入",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}})
    request(loop,"回答复购率",{'kind': 'table', 'scope': {'datasets': ['orders'], 'metrics': ['repurchase_rate']}})
    execute(loop,"describe_dataset",{"name":"orders","record_count":True,"sum_columns":["amount"]})
    answer=_publish(loop)
    assert [r["status"] for r in answer["requirement_outcomes"]]==["answered","not_computed"]
    assert any(c["value"]==180 for c in answer["source_snapshot"]["claims"])


def test_ac17_nine_items_allow_eight_answers_and_one_specific_gap(engine):
    import pandas as pd
    loop,_=engine
    for number in range(1,9):
        name="metric_"+str(number)
        loop.context.workspace.add(name,pd.DataFrame({"amount":[number]}))
        request(loop,"指标"+str(number),{'kind': 'measurement', 'scope': {'datasets': [name], 'metrics': ['amount'], 'quantity': 'sum'}})
        execute(loop,"describe_dataset",{"name":name})
    request(loop,"指标9复购率缺少分母，请说明证据缺口",kind="gap")
    answer=_publish(loop)
    assert len(answer["requirement_outcomes"])==9
    assert [r["status"] for r in answer["requirement_outcomes"]]==["answered"]*8+["evidence_insufficient"]
    values=[c["value"] for c in answer["source_snapshot"]["claims"] if c["target"].get("statistic")=="sum"]
    assert sorted(values)==list(range(1,9))
    assert "指标9复购率缺少分母" in answer["body"]


def test_ac18_not_computed_and_evidence_insufficient_stay_distinct(engine):
    loop,_=engine
    request(loop,"渠道拆分尚未计算",{'kind': 'table', 'scope': {'datasets': ['orders']}})
    request(loop,"复购率缺少订单分母，请说明缺口",kind="gap")
    answer=_publish(loop)
    assert [r["status"] for r in answer["requirement_outcomes"]]==["not_computed","evidence_insufficient"]
    assert not answer["source_snapshot"]["claims"]


@pytest.mark.parametrize('route',['service','runtime'])
def test_ac19_host_rejects_model_binding_to_unknown_fact(engine,route):
    loop,_=engine
    request(loop,"计算收入",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}})
    request(loop,"计算复购率",{'kind': 'table', 'scope': {'datasets': ['orders'], 'metrics': ['repurchase_rate']}})
    execute(loop,"describe_dataset",{"name":"orders","record_count":True,"sum_columns":["amount"]})
    snapshot=snapshot_for_turn(loop);rid=snapshot.as_dict()["requirements"][1]["id"]
    from tests.support.audit_return import bind,document
    calls=[]
    def expected_rows(q):
        calls.append(q)
        return [{'part_id':p['part_id'],'disposition':'reject' if p.get('kind')=='request' and not p.get('support_refs') else 'accept',
            'reason':'The original income exists; the requested repurchase rate has no measured result.',
            'evidence_refs':p.get('support_refs') or p['requirement_ids']+p.get('claim_refs',[])} for p in q['parts']]
    raw=encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[rid],'parts':[{'kind':'claim','ref':'fact_from_old_version'}]}]})
    if route=='service':
        answer=PublicationService(snapshot,auditor=lambda q:bind(q,document(q,expected_rows(q)))).publish(raw).as_dict()
    else:
        from types import SimpleNamespace
        from data_agent.llm.client import Response
        def review(messages,**kwargs):
            q=json.loads(messages[-1]['content']);calls.append(q)
            assert {p['text'] for p in q['parts'].values()} == {'计算收入'}
            assert any(c['value'] == 180 for c in q['claims'])
            return Response(text=encode({'command':'submit_review','decisions':{
                slot:{'disposition':'accept','reason':'收入已交付；复购率没有结果，不能由收入代签。'}
                for slot in q['parts']}}))
        loop.auxiliary_llm_client=SimpleNamespace(chat_once=review)
        from tests.support.publication_runtime import publish
        body,error=publish(loop,raw);assert error is None
        answer=loop._accepted_answer
    assert len(calls)==1
    assert {i["code"] for i in answer["issues"]}=={"unknown_claim_ref"}
    assert [r["status"] for r in answer["requirement_outcomes"]]==["answered","not_computed"]
    missing=snapshot.as_dict()['requirements'][1]
    assert not missing['claim_ids']
    assert not any(t['kind']=='claim' and t['disposition']=='accepted' and rid in t['requirement_ids'] for t in answer['render_trace'])







def test_ac21_binding_is_removed_and_stale_or_malformed_protocol_is_not_trusted(engine):
    loop,_=engine
    request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders","record_count":True,"sum_columns":["amount"]})
    snapshot=snapshot_for_turn(loop);raw=draft(snapshot)
    good=PublicationService(snapshot).publish(raw).as_dict()
    assert good["issues"]==[] and "answer_bindings.v2" not in good["body"]
    from data_agent.agent.publication.contracts import PreparedDraft,ContractError
    with pytest.raises(ContractError,match='终稿'):
        PublicationService(snapshot).publish(PreparedDraft(raw,'sha256:old'))
    answer=PublicationService(snapshot).publish('{bad}').as_dict()
    assert answer['issues'] and any(c['label']=='记录数' and c['value']==12 for c in answer['source_snapshot']['claims'])


def _publish(loop):
    snapshot=snapshot_for_turn(loop)
    return PublicationService(snapshot,auditor=accept_all).publish(draft(snapshot)).as_dict()
