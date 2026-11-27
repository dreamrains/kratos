"""S4: the host includes the required result proven by the sole receipt.

The fixed author selects no product at all.  The original request asks only for
the two-window difference, so the early body projection and the formal
draft must both include that one verified comparison product and nothing else.
Optional statistics stay unselected unless the author asks for them.
"""
from tests.support.publication_runtime import declare_review_original
import json
from pathlib import Path

import pandas as pd
import pytest

from data_agent.agent.publication.accepted_answers import read_answer
from tests.support.publication_inputs import load_original_input
from data_agent.agent.publication.deliveries import catalogue
from tests.support.publication_runtime import published_refs
from tests.test_n2_request_delivery import DirectMain, RemainingReview
from tests.test_trusted_publication_semantics import engine


WINDOWS = {'period_a': '2026-09-07~2026-09-13', 'period_b': '2026-09-14~2026-09-20'}
PROMPT = '比较M01-action两个原窗口的amount，只报告差值，不展示其他统计。'
QUOTE = '比较M01-action两个原窗口的amount，只报告差值'


def seed_m01(loop):
    data = pd.read_csv('tests/fixtures/s5rf02-m01/M01-action.csv', parse_dates=['date'])
    receipt,loaded=load_original_input(loop,'tests/fixtures/s5rf02-m01/M01-action.csv','M01-action')
    assert receipt and loaded['status']=='loaded',loaded
    return data


def run_difference(loop, *, authorization_permissions='none'):
    start = ('start_analysis', {
        'datasets': ['M01-action'],
        'obligations': [{'kind': 'measurement', 'scope': {'datasets': ['M01-action'], 'metrics': ['amount'], 'quantity': 'difference', 'parameters': {**WINDOWS, 'comparison_date_col': 'date'}}}]})
    compare = ('compare_periods', {
        'name': 'M01-action', 'date_col': 'date',
        'metrics': ['amount'],
        'period_a': WINDOWS['period_a'], 'period_b': WINDOWS['period_b']})
    main = DirectMain(compare[0], compare[1],
                      content=[{'purpose': 'limitation', 'text': '两窗口比较为描述性观察，不证明因果。'}],
                      dataset='M01-action', authorization_permissions=authorization_permissions)
    main.actions.insert(0, start)
    main.batch_actions = True
    main.coalesce_tools = {'start_analysis', 'compare_periods'}
    reviewer = RemainingReview(authorization_permissions=authorization_permissions)
    reviewer.authorization_permissions = authorization_permissions
    loop.client, loop.auxiliary_llm_client = main, reviewer
    reviewer.review_originals.add(PROMPT)
    reviewer.review_texts.update(['两窗口比较为描述性观察，不证明因果。'])
    declare_review_original(loop,original=PROMPT,proposals=start[1]['obligations'])
    loop.run_turn_structured(PROMPT)
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    return main, reviewer, answer


def test_required_difference_is_included_without_model_selection(engine):
    loop, _ = engine
    seed_m01(loop)
    main, reviewer, answer = run_difference(loop, authorization_permissions='all')

    claims = answer['source_snapshot']['claims']
    selected = set(published_refs(answer, 'claim'))
    quantities = {row['id']: row['quantity'] for row in catalogue(claims)}
    assert selected, (answer['issues'], claims)
    # Only the original request's bound difference, never an optional statistic.
    assert {quantities[ref] for ref in selected} == {'difference'}, selected
    value, = {claim['value'] for claim in claims
              if claim['id'] in selected and claim['target'].get('metric') == 'amount'}
    assert value == 70
    assert '70' in answer['body']
    # The current body carries the same one required product.
    live = '\n'.join(row['reply_content'] for row in main.live)
    assert '70' in live
    early_reply = '\n'.join(row.get('reply_content') or '' for row in main.live)
    assert '70' in early_reply, (early_reply, main.live)
    defaults = {slot['ref'] for slot in main.offered.values() if slot.get('included_by_default')}
    assert defaults == selected, (defaults, selected, main.offered)
    # The one narrow review sees the original request and its actual product.
    view, = reviewer.wire
    assert [part['text'] for part in view['parts'].values() if part['kind'] == 'request' and part.get('purpose')!='business_obligation'] == [PROMPT]
    declared, = [part for part in view['parts'].values() if part.get('purpose')=='business_obligation']
    assert declared['text']==PROMPT and declared['products']
    assert all(outcome['status'] == 'answered' for outcome in answer['requirement_outcomes']), \
        answer['requirement_outcomes']


@pytest.mark.parametrize('directive,required',[
    ('不要只报告差值，还要两期金额。',False),
    ('不要只报告差值，也不要输出差额。',False),
    ('只报告差值。不要输出差额。',False),
    ('不要输出差额；现在只报告差值，不展示其他统计。',True),
    ('只报告差值，不要将差额解释为因果结论。',True),
    ('只报告差值，差值不能证明因果。',True),
    ('旧要求是“只报告差值”，本次只报告两期金额。',False),
    ('只报告差值。不要报告差值和差额。',False),
    ('只报告差值。不要输出差额及其他统计。',False)])
def test_sole_difference_defaults_follow_the_effective_affirmative_directive(engine,directive,required):
    loop,_=engine;seed_m01(loop)
    main=DirectMain('compare_periods',{'name':'M01-action','date_col':'date','metrics':['amount'],**WINDOWS},dataset='M01-action', authorization_permissions='all')
    quote='比较M01-action两个原窗口的amount'
    main.actions.insert(0,('start_analysis',{'datasets':['M01-action'],
        'obligations':[{'kind':'measurement','scope':{'datasets':['M01-action'],'metrics':['amount'],'quantity':'difference','parameters':{**WINDOWS,'comparison_date_col':'date'}}}] if required else []}))
    loop.client,loop.auxiliary_llm_client=main,RemainingReview(authorization_permissions='all')
    loop.auxiliary_llm_client.review_originals.add(quote+'，'+directive)
    declare_review_original(loop,original=quote+'，'+directive,proposals=main.actions[0][1]['obligations'])
    loop.run_turn_structured(quote+'，'+directive)
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    defaults=[p for p in main.offered.values() if p['included_by_default']]
    assert bool(defaults) is required
    accepted=published_refs(answer,'claim')
    if required:
        assert len(defaults)==1 and defaults[0]['target']['business_product']['quantity']=='difference'
        assert {defaults[0]['ref']}==set(accepted)
        assert next(c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in accepted)==70
    else:
        assert not accepted
