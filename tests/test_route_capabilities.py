"""Retained method boundaries after duplicate route-readiness inference retires."""
import json
import pandas as pd
import pytest
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import kernel_request_frame, native_tool_receipt
from tests.support.publication_inputs import persist_original_data


@pytest.mark.parametrize('method,args,missing', [
    ('cohort_analysis', {'user_col':'user_id','time_col':'day'}, 'user_id'),
    ('compare_periods', {'date_col':'day','metrics':['revenue'],
       'period_a':'2026-09-01~2026-09-02','period_b':'2026-09-03~2026-09-04'}, 'revenue'),
    ('contribute_decomposition', {'metric':'amount','dimension':'channel','date_col':'day',
       'period_a':'2026-09-01~2026-09-02','period_b':'2026-09-03~2026-09-04'}, 'channel'),
])
def test_actual_method_refuses_missing_identity_metric_and_dimension(engine, method, args, missing):
    loop,_=engine
    persist_original_data(loop,'orders',pd.DataFrame({'order_id':[1,2,3,4],
        'day':pd.date_range('2026-09-01',periods=4),'amount':[10,10,20,20]}))
    arguments={'name':'orders',**args}
    original='使用 orders 按明确指定的字段执行 '+method+'；缺失字段不能用另一个ID或指标代替。'
    kernel_request_frame(loop,[method],original)
    receipt,result=native_tool_receipt(loop,'automatic',method,arguments)
    assert not receipt,result
    if method == 'compare_periods':
        assert result['error_type']=='invalid_parameter' and result['error']=='显式指标列不存在。',result
        assert arguments['metrics']==['revenue']
    else:
        assert missing in json.dumps(result,ensure_ascii=False),result
    assert not any(r['tool_name']==method for r in loop.context.analysis_state.tool_receipts)


def test_conceptual_evidence_requirements_do_not_become_input_columns(engine):
    loop,_=engine
    persist_original_data(loop,'orders',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=4),
        'amount':[10,10,20,20]}))
    args={'name':'orders','date_col':'day','metrics':['amount'],
        'period_a':'2026-09-01~2026-09-02','period_b':'2026-09-03~2026-09-04'}
    original='比较 orders 两个明确窗口的 amount 合计，并保留period coverage、sample_size与limitations等证据。'
    kernel_request_frame(loop,['compare_periods'],original)
    receipt,result=native_tool_receipt(loop,'automatic','compare_periods',args)
    assert receipt,result
    metric=result['metrics']['amount']
    assert metric['period_a']==20 and metric['period_b']==40 and metric['diff']==20
    assert result['observation']['source_rows']==4


def test_original_retention_needs_user_and_event_columns_then_uses_the_supplied_source(engine):
    from tests.support.publication_inputs import load_original_input
    from tests.support.publication_runtime import native_operation_request

    loop, cfg = engine
    original = '根据 orders 的 user_id 和 event_date 分析用户留存。'
    args = {'name': 'orders', 'user_col': 'user_id', 'time_col': 'event_date'}
    inbox = cfg.workspace_resolved / 'inbox'
    inbox.mkdir(parents=True, exist_ok=True)
    first = inbox / 'orders-original.csv'
    first.write_text('order_id,order_date,revenue\n1,2026-09-01,10\n2,2026-09-02,20\n', encoding='utf-8')
    loaded, result = load_original_input(loop, first, 'orders', action='reload_data')
    assert loaded and result['status'] == 'loaded', result
    native_operation_request(loop, original, ['cohort_analysis'])
    receipt, failure = native_tool_receipt(loop, 'automatic', 'cohort_analysis', args)
    assert not receipt and failure['code'] == 'invalid_parameter', failure
    assert failure['error'] == '列不存在：user_id, event_date'
    assert failure['fault_scope'] == 'call' and failure['recoverability'] == 'correct_proposal'
    assert not any(r['tool_name'] == 'cohort_analysis' for r in loop.context.analysis_state.tool_receipts)
    corrected = inbox / 'orders-with-events.csv'
    corrected.write_text('order_id,user_id,event_date,revenue\n1,A,2026-09-01,10\n'
                         '2,B,2026-09-02,20\n3,A,2026-10-01,15\n', encoding='utf-8')
    new, result = load_original_input(loop, corrected, 'orders', action='reload_data')
    assert new and new != loaded and result['status'] == 'loaded', result
    native_operation_request(loop, original, ['cohort_analysis'])
    receipt, result = native_tool_receipt(loop, 'automatic', 'cohort_analysis', args)
    assert receipt and result['status'] == 'complete', result
    assert result['analysis_unit'] == 'distinct_user'
    assert result['cohorts'] == [{'cohort': '2026-09', 'size': 2,
        'user_counts': {'month_0': 2, 'month_1': 1}, 'retention': {'month_0': 100, 'month_1': 50}}]
    assert result['observation_window'] == ['2026-09-01', '2026-10-01']
    assert result['final_month_incomplete'] is True
