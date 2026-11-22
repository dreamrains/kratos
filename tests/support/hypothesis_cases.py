"""Explicit original candidates through the current declaration producer.

This component setup supplies no execution permission or semantic verdict.
Normal entry cases register candidates through propose_hypotheses instead.
"""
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
