from tests.support.publication_inputs import persist_original_data
"""Current compositor coverage with explicit requirements and real products."""
from data_agent.agent.publication.snapshots import freeze_host_snapshot
import pandas as pd
import pytest

from data_agent.agent.publication.contracts import ContractError, HostSnapshot, PreparedDraft, encode
from data_agent.agent.publication.native import resolve_native_products
from data_agent.agent.publication.service import PublicationService
from tests.support.component_drafts import compose_component, component_draft
from tests.test_trusted_publication_pipeline import accept_all, requirement
from tests.test_trusted_publication_semantics import engine, execute


def _facts(loop, name='orders'):
    receipt,_=execute(loop,'describe_dataset',{'name':name,'record_count':True,'sum_columns':['amount']})
    return resolve_native_products(session_id=loop.session_id,receipt_id=receipt)[0]


def _snapshot(loop, requirements, claims=()):
    return freeze_host_snapshot(session_id=loop.session_id,turn_id='coverage_component',
        history_revision=0,requirement_revision=0,mode='analysis',requirements=requirements,
        claims=list(claims),artifacts=[],data_identities=loop.context.workspace._publication_source_identities())


def _sum(claims):
    value,=[c for c in claims if c.get('target',{}).get('statistic')=='sum'
            and c['target'].get('metric')=='amount']
    return value


def test_ac16_two_explicit_requirements_cannot_be_satisfied_by_one_metric(engine):
    loop,_=engine
    facts=_facts(loop);total=_sum(facts)
    host=_snapshot(loop,[requirement('income',claims=[total['id']]),
        requirement('repurchase',gap={'status':'not_computed','reason':'复购率尚无计算结果。'})],facts)
    # The author delivers the total the income requirement describes; nothing enters by a default role.
    answer=compose_component(PublicationService(host),selected={('claim',total['id']):['income']}).as_dict()
    assert [r['status'] for r in answer['requirement_outcomes']]==['answered','not_computed']
    assert total['value']==180 and total in answer['source_snapshot']['claims']


def test_ac17_nine_items_allow_eight_answers_and_one_specific_gap(engine):
    loop,_=engine
    facts=[];requirements=[]
    for number in range(1,9):
        persist_original_data(loop,'metric_'+str(number),pd.DataFrame({'amount':[number]}))
    for number in range(1,9):
        name='metric_'+str(number)
        actual=_facts(loop,name);total=_sum(actual)
        facts.extend(actual)
        requirements.append(requirement('指标'+str(number),claims=[total['id']]))
    requirements.append(requirement('指标9复购率缺少分母，请说明证据缺口',
        gap={'status':'evidence_insufficient','reason':'当前缺少独立分母。'}))
    host=_snapshot(loop,requirements,facts)
    answer=compose_component(PublicationService(host),selected={
        ('claim',r['claim_ids'][0]):[r['id']] for r in requirements if r['claim_ids']}).as_dict()
    assert len(answer['requirement_outcomes'])==9
    assert [r['status'] for r in answer['requirement_outcomes']]==['answered']*8+['evidence_insufficient']
    values=[c['value'] for c in answer['source_snapshot']['claims'] if c['target'].get('statistic')=='sum']
    assert sorted(values)==list(range(1,9))
    assert '指标9复购率缺少分母' in answer['body']


def test_ac18_not_computed_and_evidence_insufficient_stay_distinct(engine):
    loop,_=engine
    host=_snapshot(loop,[
        requirement('渠道拆分尚未计算',gap={'status':'not_computed','reason':'渠道拆分尚无计算结果。'}),
        requirement('复购率缺少订单分母，请说明缺口',gap={'status':'evidence_insufficient','reason':'缺少独立订单分母。'})])
    answer=compose_component(PublicationService(host)).as_dict()
    assert [r['status'] for r in answer['requirement_outcomes']]==['not_computed','evidence_insufficient']
    assert not answer['source_snapshot']['claims']


def test_ac19_host_rejects_model_binding_to_unknown_fact(engine):
    loop,_=engine
    facts=_facts(loop);total=_sum(facts)
    host=_snapshot(loop,[requirement('income',claims=[total['id']],purposes=['interpretation']),
        requirement('repurchase',gap={'status':'not_computed','reason':'复购率尚无计算结果。'})],facts)
    calls=[]
    def review(request):
        calls.append(request)
        assert any(c['value']==180 for c in request['claims'])
        return accept_all(request)
    answer=compose_component(PublicationService(host,auditor=review),selected={('claim',total['id']):['income']},sections=[
        {'requirement_ids':['income'],'parts':[{'kind':'text','purpose':'interpretation',
            'text':'收入只描述当前样本，不能推断因果。','claim_refs':[total['id']]}]},
        {'requirement_ids':['repurchase'],'parts':[{'kind':'claim','ref':'fact_from_old_version'}]}]).as_dict()
    assert len(calls)==1
    assert {i['code'] for i in answer['issues']}=={'unknown_claim_ref'}
    assert [r['status'] for r in answer['requirement_outcomes']]==['answered','not_computed']
    assert not host.as_dict()['requirements'][1]['claim_ids']
    assert not any(t['kind']=='claim' and t['disposition']=='accepted' and 'repurchase' in t['requirement_ids']
                   for t in answer['render_trace'])


def test_ac21_binding_is_removed_and_stale_or_malformed_protocol_is_not_trusted(engine):
    loop,_=engine
    facts=_facts(loop)
    rows,=[c for c in facts if c['target'].get('statistic')=='rows']
    host=_snapshot(loop,[requirement(claims=[rows['id']])],facts)
    service=PublicationService(host)
    good=service.publish(component_draft(host)).as_dict()
    assert good['issues']==[] and 'answer_bindings.v2' not in good['body']
    with pytest.raises(ContractError,match='终稿'):
        service.publish(PreparedDraft(encode({'sections':[]}), 'sha256:old'))
    with pytest.raises(ContractError,match='终稿'):
        service.publish('{bad}')
    assert rows['value']==12 and rows in good['source_snapshot']['claims']
