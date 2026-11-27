from tests.support.publication_inputs import verified_dispatch_original
"""Explicit native ratio selection; no inferred metric or natural-model claim."""
from copy import deepcopy
import json

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine


FORMULA = {'operator':'ratio_of_sums','numerator':'campaign_cost','denominator':'orders'}
METRICS = ['amount','campaign_cost','net_contribution','orders']


def frame():
    return pd.DataFrame({'date':pd.date_range('2026-09-07', periods=14),
        'amount':[100]*7+[110]*7, 'campaign_cost':[20]*7+[25]*7,
        'net_contribution':[80]*7+[85]*7, 'orders':[10]*7+[11]*7})


def arguments(mode):
    selected = METRICS + [{'name':'cost_per_order','formula':deepcopy(FORMULA)}]
    return {'name':'ratio_sales','date_col':'date',
        'metrics':selected if mode=='inline' else ','.join(METRICS+(['cost_per_order'] if mode=='legacy' else [])),
        'period_a':'2026-09-07~2026-09-13','period_b':'2026-09-14~2026-09-20',
        **({} if mode=='inline' else {'metric_formulas':{'cost_per_order':deepcopy(FORMULA)}})}


@pytest.mark.parametrize('mode', ['inline','legacy','unselected'])
def test_native_formula_selection_and_original_four_metrics_remain_explicit(mode):
    from data_agent.tools.eda import _period_comparison_result
    source, args = frame(), arguments(mode)
    old_source, old_args = source.copy(deep=True), deepcopy(args)
    result = _period_comparison_result(source, args)
    for metric, expected in {'amount':(700,770),'campaign_cost':(140,175),
                              'net_contribution':(560,595),'orders':(70,77)}.items():
        actual = result['metrics'][metric]['exact_aggregates']
        assert (actual['period_a'],actual['period_b'])==expected
    if mode=='unselected':
        assert 'cost_per_order' not in result['metrics']
        assert result['formula_selection']=={'selected':[],'unselected':['cost_per_order']}
        assert result['parameters']['metrics']==METRICS
    else:
        actual = result['metrics']['cost_per_order']
        assert actual['exact_aggregates']['period_a']==2
        assert actual['exact_aggregates']['period_b']==175/77
        assert actual['aggregation']['operand_sums']=={
            'period_a':{'numerator':140,'denominator':70},
            'period_b':{'numerator':175,'denominator':77}}
        assert 'daily_avg_a' not in actual
        assert result['formula_selection']=={'selected':['cost_per_order'],'unselected':[]}
        assert result['parameters']['metrics']==METRICS+['cost_per_order']
    assert args==old_args
    pd.testing.assert_frame_equal(source,old_source)


@pytest.mark.parametrize('fault', ['conflict','foreign_operand','duplicate','empty'])
def test_inline_selection_cannot_override_formula_or_invent_operands(fault):
    from data_agent.tools.eda import _period_comparison_result
    args = arguments('inline')
    if fault=='conflict':
        args['metric_formulas']={'cost_per_order':dict(FORMULA,denominator='amount')}
    elif fault=='foreign_operand':args['metrics'][-1]['formula']['denominator']='foreign'
    elif fault=='duplicate':args['metrics'].append('cost_per_order')
    else:args['metrics']=[]
    before = deepcopy(args)
    with pytest.raises(ValueError): _period_comparison_result(frame(),args)
    assert args==before


def test_unselected_formula_directory_survives_canonical_original_key_order():
    from data_agent.tools.eda import _period_comparison_result
    args = arguments('unselected')
    args['metric_formulas']={'z_unused':deepcopy(FORMULA), 'a_unused':deepcopy(FORMULA)}
    result = _period_comparison_result(frame(),args)
    canonical = json.loads(json.dumps(args,sort_keys=True))
    assert _period_comparison_result(frame(),canonical)==result
    assert result['formula_selection']=={'selected':[],'unselected':['a_unused','z_unused']}
    assert set(result['metrics'])==set(METRICS)
    assert list(args['metric_formulas'])==['z_unused','a_unused']


def test_inline_ratio_normal_http_producer_publication_cold_refresh_answer(http_engine):
    from tests.test_shared_contract_normal_chains import _app, _events, _answer, _cold_refresh_answer
    from tests.test_web_upload_binding import _upload
    from tests.support.publication_runtime import _NativeProductModel
    _, cfg = http_engine
    args = arguments('inline')
    main = _NativeProductModel('', 'ratio_sales', 'compare_periods', args, [],
        product_filters=[{'kind':'claim','tool':'compare_periods','product_kind':'table',
                          'parameters':{'comparison_output':'comparison'}}], authorization_permissions='all')
    reviewer = _NativeProductModel('', 'ratio_sales', 'compare_periods', args, [],review_original='报告本附件9月7至13日与14至20日四项合计，另以campaign_cost合计除以orders合计报告cost_per_order；仅描述，不推断因果。', authorization_permissions='all')
    app, manager = _app(main,reviewer)
    sid = 'r4_inline_ratio'
    with app.test_client() as http:
        main.ticket = _upload(http,'ratio_sales.csv',frame().to_csv(index=False).encode('utf-8'))
        events = _events(http.post('/api/chat',json={'session_id':sid,'uploads':[main.ticket],
            'message':'报告本附件9月7至13日与14至20日四项合计，另以campaign_cost合计除以orders合计报告cost_per_order；仅描述，不推断因果。'}))
        loop, saved, answer = _answer(http,manager,sid,events)
        assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
        receipt, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='compare_periods']
        assert receipt['arguments']==args
        dispatch,_ = verified_dispatch_original(loop,receipt)
        assert dispatch['request_requirement_id'] in dispatch['requirement_ids']
        assert not {'plan_id','step_id','plan_sha256','task_id'}.intersection(receipt)
        result = json.loads((cfg.sessions_resolved/sid/receipt['detail_ref']['path']).read_text('utf-8'))
        assert result['metrics']['cost_per_order']['exact_aggregates']['period_b']==175/77
        assert result['parameters']['metrics']==METRICS+['cost_per_order']
        claims = {c['id']:c for c in answer['source_snapshot']['claims']}
        published = [claims[t['ref']] for t in answer['render_trace']
                     if t['kind']=='claim' and t['disposition']=='accepted']
        assert len(published)==1
        table = published[0]
        assert set(table['value'])==set(METRICS+['cost_per_order'])
        assert table['value']['cost_per_order']==result['metrics']['cost_per_order']
        assert len(reviewer.authorization_requests)==len(reviewer.audit_requests)==1
    _cold_refresh_answer(cfg,sid,saved,answer)
