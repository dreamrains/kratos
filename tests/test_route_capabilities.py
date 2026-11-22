"""Retained method boundaries after duplicate route-readiness inference retires."""
import json
import pandas as pd
import pytest
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import kernel_request_frame, native_tool_receipt
from tests.support.execution_authorization import authorize_existing_request
from tests.support.publication_inputs import persist_original_data
from data_agent.llm.client import ToolCall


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
    authorize_existing_request(loop,permitted=(method,),proposed=[ToolCall('requested_method',method,arguments)])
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
    authorize_existing_request(loop,permitted=('compare_periods',),proposed=[ToolCall('requested_comparison','compare_periods',args)])
    receipt,result=native_tool_receipt(loop,'automatic','compare_periods',args)
    assert receipt,result
    metric=result['metrics']['amount']
    assert metric['period_a']==20 and metric['period_b']==40 and metric['diff']==20
    assert result['observation']['source_rows']==4
