from __future__ import annotations
from tests.support.publication_runtime import declare_review_original
from tests.support.publication_runtime import is_publication_review

from data_agent.agent.loop import AgentLoop
from tests.test_trusted_publication_semantics import engine


def test_current_hypothesis_view_excludes_prior_business_ids(engine):
    import pandas as pd
    from tests.support.hypothesis_cases import amount_candidates,publish_original_candidate
    loop,_=engine
    frame=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'amount':[100.,105.,110.]})
    previous=publish_original_candidate(loop,frame,original='旧业务：检验旧版本解释。',
        candidates=amount_candidates(statement='旧版本解释'),action='analyze_time_series',
        arguments={'name':'sales','date_col':'day','value_col':'amount'})
    original_source=loop.context.workspace._publication_data_identity('sales')
    current=publish_original_candidate(loop,None,original='独立新业务：检验销售额发生变化，不承接旧版本解释。',
        candidates=amount_candidates(statement='销售额发生变化'),action='analyze_time_series',
        arguments={'name':'sales','date_col':'day','value_col':'amount'})
    assert loop.context.workspace._publication_data_identity('sales')==original_source
    pd.testing.assert_frame_equal(loop.context.workspace.get('sales'),frame)
    old={h['id'] for h in previous['hypothesis_set']['hypotheses']}
    now={h['id'] for h in current['hypothesis_set']['hypotheses']}
    supplied={h['hypothesis_id'] for h in current['snapshot'].as_dict()['hypotheses']}
    assert now<=supplied and not old.intersection(supplied)
    assert '销售额发生变化' in current['answer']['body']
    assert previous['answer']['body']!=current['answer']['body']


def test_current_measurement_identity_and_proposed_mismatch_remain_separate(engine):
    import pandas as pd
    from tests.support.hypothesis_cases import amount_candidates,publish_original_candidate
    loop,_=engine
    note={'measurements':[{'metric':'trend_slope','delta':0}],
        'competing_hypotheses':[{'candidate_index':0,'metric':'amount','observed':'flat','relation':'refutes'}]}
    actual=publish_original_candidate(loop,pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'amount':[100.,105.,110.]}),
        original='核销售额发生变化；趋势斜率注解不能替代amount的实际测量身份。',
        candidates=amount_candidates(statement='销售额发生变化'),action='analyze_time_series',
        arguments={'name':'sales','date_col':'day','value_col':'amount'},note=note)
    assert actual['result']['trend']['slope']==5
    assert actual['annotation']['measurements']==[{'metric':'trend_slope','delta':0}]
    candidate=actual['snapshot'].as_dict()['hypotheses'][0]
    assert candidate['text']=='销售额发生变化' and candidate['decision_rule']['metrics']==['amount']
    assert any(r['measurements']==note['measurements'] for r in candidate['evidence_records'])
    assert candidate['claim_refs']
    trace=next(t for t in actual['answer']['render_trace'] if t['kind']=='hypothesis' and t['ref']==candidate['hypothesis_id'])
    assert trace['relation']=='unresolved' and trace['semantic_reviewed']

# Retired with plan 7.2.2, not recorded as passing: the fixed-round wrap-up nudge,
# the finalization-mode tool surface and its recovery message left with the typed
# terminal channel (584e87e2). The eight witnesses here observed config.wrap_up_round
# and <analysis_finalization_mode>, neither of which exists any more.
# NOT CLOSED: the generic 310-round stop (loop.py:2453) and its budget hints stay in
# production but have no in-place witness after this retirement; adding one is
# outstanding, and no pass is claimed for it.
