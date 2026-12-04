"""Explicit original candidates through the current declaration producer.

This component setup supplies no execution permission or semantic verdict.
Normal entry cases register candidates through propose_hypotheses instead.
"""

from data_agent.session.history import committed_answer_refs
import pandas as pd


def revenue_candidates():
    return [
        {'statement':'revenue changed between the compared periods in sales.',
         'claim_type':'descriptive','target_metrics':['revenue'],'decision_rule':{'predicate':'changed'}},
        {'statement':'The revenue difference in sales is caused by channel mix.',
         'claim_type':'causal','target_metrics':['revenue']},
        {'statement':'The revenue difference in sales is caused by another business condition.',
         'claim_type':'causal','target_metrics':['revenue']},
        {'statement':'The revenue difference in sales is consistent with random variation.',
         'claim_type':'statistical','target_metrics':['revenue']},
    ]


def declared_revenue_candidates(state):
    from data_agent.agent.context import AgentContext, use_agent_context
    from data_agent.agent.hypotheses import build_candidate_set
    from data_agent.session.workspace import Workspace

    storage=Workspace()
    storage.add('sales',pd.DataFrame({'date':pd.date_range('2026-09-01',periods=3),
            'revenue':[10,15,20], 'orders':[1,2,3], 'conversion_rate':[.1,.2,.3],
            'channel':['A','B','A']}))
    context=AgentContext(session_id=state.session_id,workspace=storage,analysis_state=state)
    from tests.support.scoped_context import scoped_context
    with scoped_context(context,datasets=('sales',)):
        return build_candidate_set(context,'sales',revenue_candidates(),
            {'id':'component_original_business','original_text':'compare revenue by period'},
            'component_original_request')


def amount_candidates(dataset='sales',statement=None):
    return [
        {'statement':statement or f'amount changed between the compared periods in {dataset}.','claim_type':'descriptive',
         'target_metrics':['amount'],'decision_rule':{'predicate':'changed'}},
        {'statement':f'渠道构成导致{dataset}的amount变化。','claim_type':'causal','target_metrics':['amount']},
        {'statement':f'随机噪声导致{dataset}的amount变化。','claim_type':'statistical','target_metrics':['amount']},
    ]
def register_amount_candidates(loop, route, dataset='sales',statement=None):
    """Register explicit alternatives after the test's exact action approval."""
    from tests.support.publication_runtime import native_tool_receipt
    candidates=amount_candidates(dataset,statement)
    receipt, result = native_tool_receipt(loop,route,'propose_hypotheses',{'data':dataset,'candidates':candidates})
    assert receipt and result['status']=='registered', result
    actual = result['hypothesis_set']
    assert [(h['claim'],h['claim_type']) for h in actual['hypotheses']] == [
        (c['statement'],c['claim_type']) for c in candidates]
    return actual


def publish_original_candidate(loop,frame,*,original,candidates,action,arguments,
                               note=None,reviewed_relations=None):
    """Finite H fixture on current input, dispatch, single review and saved AA.

    Inputs, proposed annotations and semantic verdicts are test-authored. This
    fixture never derives expected statements or votes from an SDK response.
    """
    from copy import deepcopy
    from tests.support.publication_inputs import persist_original_data,verified_dispatch_original
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt,_NativeProductModel
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.component_drafts import component_snapshot,component_candidate,persist_component_answer
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.source_archives import hydrate_refs
    if frame is not None:
        persist_original_data(loop,'sales',frame)
    root=native_operation_request(loop,original,[])
    metrics=list(dict.fromkeys(m for c in candidates for m in c['target_metrics']))
    declaration={'kind':'hypothesis','scope':{'datasets':['sales'],'metrics':metrics}}
    declare_goal_deliveries(loop,[(root['id'],'hypothesis',declaration['scope'])])
    registered,proposed=native_tool_receipt(loop,'registry','propose_hypotheses',{'data':'sales','candidates':candidates})
    assert registered,proposed
    hypothesis_set=deepcopy(proposed['hypothesis_set']);state=loop.context.analysis_state
    rid,result=native_tool_receipt(loop,'registry',action,arguments)
    assert rid,result
    receipt=next(r for r in state.tool_receipts if r['id']==rid)
    verified_dispatch_original(loop,receipt)
    annotation=None
    if note is not None:
        value=deepcopy(note)
        value.setdefault('claim',candidates[0]['statement']);value.setdefault('dataset','sales')
        value.setdefault('method',action);value.setdefault('tool_calls',[action])
        value.setdefault('result_summary',value['claim']);value.setdefault('limitations',[])
        value.setdefault('confidence','high');value['tool_receipt_ids']=[rid]
        for item in value.get('competing_hypotheses',[]):
            target=item.pop('candidate_index',0)
            item['hypothesis_id']=hypothesis_set['hypotheses'][target]['id']
        eid,saved=native_tool_receipt(loop,'registry','record_evidence_record',{'record_json':value})
        assert eid and saved.get('saved'),saved
        annotation=next(r for r in hydrate_refs(state.evidence_records) if r['id']==saved['evidence_id'])
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,
        review_proposals=[declaration],expected_result_available=False)
    reviewer.review_hypotheses.update(c['statement'] for c in candidates)
    reviewer.hypothesis_relations=reviewed_relations or {c['statement']:'unresolved' for c in candidates}
    loop.auxiliary_llm_client=reviewer
    snapshot=component_snapshot(loop)
    body,error=component_candidate(loop,snapshot=snapshot,sections=[])
    assert error is None,error
    assert persist_component_answer(loop,{'role':'assistant'},body) is None
    answer=read_answer(loop.session_id,committed_answer_refs(state.session_id)[-1])
    assert answer['body']==body and len(reviewer.audit_requests)==1
    assert all(c['statement'] in body for c in candidates)
    assert not any(c['target'].get('statistic')=='hypothesis_status' for c in answer['source_snapshot']['claims'])
    return dict(hypothesis_set=hypothesis_set,receipt=receipt,result=result,annotation=annotation,
                answer=answer,snapshot=snapshot,reviewer=reviewer)
