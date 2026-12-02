"""Targeted native cost HTTP seams; no Provider or full-suite acceptance."""
import json
import pytest
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import _NativeProductModel as _NativeOriginalModel
from tests.support.slice3_original_inputs import (
    _f1_card_case,
    _native_accounting_actions,
    _native_payment_profile_actions,
)
from tests.support.slice3_publication import _joint_http_answer

@pytest.mark.parametrize('cost', ['coupon', 'both', 'missing'])
def test_f1_normal_original_nine_metrics_first_explicit_cost_or_missing_cost_keeps_supported_payments(engine, tmp_path, cost):
    """One complete native profile; cost variants retain real HTTP supported results.

    Complete profile values for each cost/changed input move to the direct native
    matrix in test_f1_native_oracles. This short seam does not claim both/missing
    publish all nine outputs; it proves the differing accounting and partial
    publication contracts while the coupon representative owns complete profile.
    """
    _, cfg = engine
    content, names, frames, _, _ = _f1_card_case(cfg, cost)
    costs = ['coupon_cost', 'channel_cost'] if cost == 'both' else ['coupon_cost']
    accounting, summary = _native_accounting_actions(names, costs, 'native_card', missing_cost=cost == 'missing')
    if cost == 'coupon':
        profile, products = _native_payment_profile_actions(names, 'native_card')
    else:
        # The independent supporting payment result still belongs to this same
        # real request/AA. A missing net benefit never erases valid payments.
        grouped = 'native_card_payment_summary'
        payment_result = grouped + '_人均付费金额'
        profile = [
            ('derive_field', dict(name=names[3], field_name='profile_group', expression='1')),
            ('transform_data', dict(name=names[3] + '_profile_group', operation='group_aggregate',
                group_by=['profile_group'], aggregations=[dict(column='amount', functions=['sum', 'mean']),
                    dict(column='user_id', functions=['nunique'])], save_as=grouped)),
            ('derive_field', dict(name=grouped, field_name='人均付费金额', expression='amount_sum / user_id_nunique')),
            ('preview_data', dict(name=payment_result, n=50)),
        ]
        products = {'payment_summary': payment_result}
    actions = [('describe_dataset', dict(name=names[1], record_count=True, sum_columns=[]))] + accounting + profile
    text = '成本核查：本次按原请求明确的成本列核账，缺列时收益未知，未知不补零。付费ARPU的分母未核，不代填该指标。连续付费次数变化不证明省钱卡的刺激效果；对照与因果结论仍未完成。'
    model = _NativeOriginalModel(content, '', actions[-1][0], actions[-1][1], [], actions[:-1],
        expected_result_available=False, terminal_content=[{'purpose': 'limitation', 'text': text}], batch_actions=True)
    loop, answer = _joint_http_answer(engine, tmp_path, model, names, frames, 'f1_cost_' + cost)
    transport = json.loads((tmp_path / ('f1_cost_' + cost + '-http-transport.json')).read_text('utf-8'))
    assert all(kind != 'suspended' for kind, _ in transport['events'])
    assert all(event['name'] != 'ask_user_question' for kind, event in transport['events'] if kind == 'tool_call')
    tables = {c['target']['dataset']: c['value'] for c in answer['source_snapshot']['claims']
        if c['basis_refs'][0]['tool_name'] == 'preview_data' and c['basis_refs'][0]['result_path'] == ['data']}
    money = tables[summary][0]
    payment = tables[products['payment_summary']][0]
    assert money['amount_sum'] == 100. and money['card_amount_sum'] == 30.
    assert payment['amount_mean'] == 20. and payment['人均付费金额'] == pytest.approx(100 / 3)
    # Full native/App profile ownership remains explicit in one representative.
    # Every numeric assertion also runs for every cost in the new raw matrix.
    if cost == 'coupon':
        assert tables[products['day_mean']][0]['amount_mean'] == pytest.approx(100 / 3)
        assert {r['category']: r['amount_sum'] for r in tables[products['preference']]} == {'A': 50., 'B': 50.}
        assert {r['user_id']: r['order_id_size'] for r in tables[products['frequency']]} == {'u1': 2, 'u2': 1, 'u3': 2}
        repurchase = tables[products['repeat']][0]
        assert repurchase['repeat_flag_mean'] == pytest.approx(2 / 3) and (repurchase['repeat_flag_sum'], repurchase['repeat_flag_size']) == (2, 3)
        assert tables[products['bands']][0]['low_band_sum'] == 2 and tables[products['bands']][0]['high_band_sum'] == 3
    if cost == 'missing':
        assert '最终收益' not in money and 'coupon_cost' not in frames[1].columns
    else:
        assert money['最终收益'] == (114. if cost == 'both' else 124.) and money['coupon_cost_sum'] == 6.
        if cost == 'both':
            assert money['channel_cost_sum'] == 10.
    state = loop.context.analysis_state
    assert len(state.answer_requirements) == 1 and state.answer_requirements[0]['request_root']
    assert answer['requirement_outcomes'][0]['status'] == 'partial' and '成本核查' in answer['body'] and '未知不补零' in answer['body']
    assert all('付费ARPU' not in row for rows in tables.values() for row in rows)
    assert all('control_group' not in frame.columns for frame in frames)
    assert not any(r['tool_name'] in {'run_python', 'causal_analysis'} for r in state.tool_receipts)
    assert 'record_analysis_plan' not in model.calls and len(model.audit_requests) == 1
    assert not answer.get('model_view_issue'), answer.get('model_view_issue')
    (tmp_path / 'f1-cost-final.json').write_text(json.dumps({'cost': cost, 'answer': answer, 'tables': tables,
        'receipts': state.tool_receipts, 'Provider': 0, 'remote_MCP': 0,
        'replacement_layer': 'coupon complete-profile App; both/missing accounting-plus-supported-payment App'},
        ensure_ascii=False, indent=2), encoding='utf-8')
