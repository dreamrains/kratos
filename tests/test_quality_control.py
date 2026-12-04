"""Original quality notes use current receipts; annotations confer no fact strength."""

from data_agent.session.history import committed_answer_refs
import json
import pandas as pd
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import native_operation_request,native_tool_receipt,native_method_call
from tests.support.publication_inputs import persist_original_data


def test_evidence_record_accepts_speculative_confidence(engine):
    loop,_=engine
    persist_original_data(loop,'pay',pd.DataFrame({'amount':[10]*6+[20]*6}))
    native_operation_request(loop,'仅预览pay样本并保存收入可能下降的研究注解，不声称完成趋势拆解。',['preview_data','record_evidence_record'])
    receipt,actual=native_tool_receipt(loop,'registry','preview_data',{'name':'pay'})
    assert receipt and not actual.get('error')
    payload={'claim': '收入下降可能与付费用户数减少有关', 'dataset': 'pay', 'method': 'limited descriptive check', 'tool_calls': ['preview_data'], 'result_summary': '只看到样例数据，尚未完成完整拆解。', 'limitations': '缺少完整时间范围和维度拆解。', 'confidence': 'speculative'}
    result=json.loads(native_method_call(loop,'record_evidence_record',json.dumps(payload,ensure_ascii=False)))
    assert result['evidence_id']
    record=loop.context.analysis_state.evidence_records[-1]
    assert record['confidence']=='speculative' and record['claim']==payload['claim']
    assert record['tool_receipt_ids']==[receipt] and record['statistical_inference'] is False
    assert not committed_answer_refs(loop.session_id)


def test_evidence_record_rejects_unknown_confidence_level(engine):
    loop,_=engine
    native_operation_request(loop,'保存研究注解；未知置信度certain须在原字段边界拒绝，不写任何证据。',['record_evidence_record'])
    payload={'claim': '收入一定下降', 'dataset': 'pay', 'method': 'guess', 'tool_calls': [], 'result_summary': '没有证据。', 'limitations': '证据不足。', 'confidence': 'certain'}
    result=json.loads(native_method_call(loop,'record_evidence_record',json.dumps(payload,ensure_ascii=False)))
    assert result['error_type']=='invalid_confidence' and 'speculative' in result['allowed']
    assert not loop.context.analysis_state.evidence_records and not committed_answer_refs(loop.session_id)


def test_core_evidence_record_marks_missing_statistical_details(engine):
    loop,_=engine
    native_operation_request(loop,'仅预览orders并保存原购卡前后31.8%注解；没有执行比较，不授该变化事实或统计样本量。',['preview_data','record_evidence_record'])
    receipt,actual=native_tool_receipt(loop,'registry','preview_data',{'name':'orders'})
    assert receipt and not actual.get('error')
    payload={'claim': '购卡后付费金额下降', 'dataset': 'orders', 'method': 'before-after comparison', 'tool_calls': ['compare_periods'], 'result_summary': '购卡后人均实收下降 31.8%。', 'limitations': '缺少未购卡对照组。', 'confidence': 'medium', 'is_core': True}
    rejected=json.loads(native_method_call(loop,'record_evidence_record',json.dumps(payload,ensure_ascii=False)))
    assert rejected['error_type']=='unbound_tool_receipt' and rejected['missing_tool_receipts']==['compare_periods']
    assert not loop.context.analysis_state.evidence_records
    result=json.loads(native_method_call(loop,'record_evidence_record',json.dumps({**payload,'tool_calls':['preview_data']},ensure_ascii=False)))
    assert result['statistical_detail_status']=='missing'
    record=loop.context.analysis_state.evidence_records[-1]
    assert record['statistical_detail_status']=='missing'
    assert {'metrics','calculation_method','method_detail'}<=set(record['statistical_detail_gaps'])
    assert 'sample_size' not in record and 'significance' not in record
    assert record['result_summary']==payload['result_summary'] and record['tool_receipt_ids']==[receipt]
    assert record['statistical_inference'] is False and not committed_answer_refs(loop.session_id)
