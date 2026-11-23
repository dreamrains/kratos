"""Original measurement and research-note witnesses; plan completion retired."""
import json
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_operation_request,native_tool_receipt,native_method_call
def _measurement(metric: str = "click_rate", value: float = 0.125, unit: str = "ratio") -> dict:
    return {
        "metric": metric,
        "definition": "Clicks divided by impressions.",
        "value": value,
        "unit": unit,
        "grain": "banner_day",
        "population_scope": "all banner impressions",
        "time_scope": "2026-06-01 to 2026-06-07",
        "method": "aggregate ratio",
        "denominator": "impressions",
        "limitations": ["descriptive only"],
    }


def _canonical_evidence(
    *,
    evidence_requirement: str = "click_rate",
    claim_key: str | None = None,
    evidence_id: str | None = None,
) -> dict:
    record = {
        "plan_id": "plan_abc",
        "step_id": "step_banner",
        "claim_key": claim_key or evidence_requirement,
        "claim": f"Banner {evidence_requirement} is supported by current data.",
        "dataset": "banner",
        "dataset_contract_id": "contract_banner",
        "method": "grouped aggregation",
        "tool_calls": [{"name": "run_python", "args": {"metric": evidence_requirement}}],
        "result_summary": f"{evidence_requirement}=0.125",
        "sample_size": 4000,
        "limitations": ["descriptive only"],
        "confidence": "high",
        "evidence_requirement": evidence_requirement,
        "measurements": [_measurement(metric=evidence_requirement)],
    }
    if evidence_id is not None:
        record["id"] = evidence_id
    return record


def test_record_evidence_record_treats_null_measurements_as_legacy_evidence(engine):

    import pandas as pd
    loop,_=engine
    persist_original_data(loop,'banner',pd.DataFrame({'clicks':[1,2,3]}))
    native_operation_request(loop,'只预览banner并保存原研究注释；null测量不补造统计详情或完成权。',['preview_data','record_evidence_record'])
    receipt,actual=native_tool_receipt(loop,'registry','preview_data',{'name':'banner'})
    assert receipt and not actual.get('error')
    legacy_evidence = {
        "claim": "Legacy evidence can carry an explicit null measurements field.",
        "dataset": "banner",
        "method": "legacy summary",
        "tool_calls": [],
        "result_summary": "legacy result",
        "limitations": ["legacy limitation"],
        "confidence": "medium",
        "measurements": None,
    }

    rejected=json.loads(native_method_call(loop,'record_evidence_record',json.dumps(legacy_evidence)))
    assert rejected['error_type']=='missing_tool_receipt' and not loop.context.analysis_state.evidence_records
    result=json.loads(native_method_call(loop,'record_evidence_record',json.dumps({**legacy_evidence,'tool_calls':['preview_data']})))
    record=loop.context.analysis_state.evidence_records[-1]
    assert record['measurements'] is None and record['tool_receipt_ids']==[receipt]
    assert record['statistical_inference'] is False and not loop.context.analysis_state.accepted_answers

    assert "error" not in result
    assert result["type"] == "evidence_record"
    assert result["statistical_detail_status"] == "missing"


def test_valid_measurement_preserves_original_unit():
    from data_agent.agent.evidence_contracts import validate_measurement
    result=validate_measurement(_measurement())
    assert result.ok and result.record['value']==0.125 and result.record['unit']=='ratio'


def test_measurement_normalizes_whitespace_without_fact_or_task_authority():
    from data_agent.agent.evidence_contracts import validate_measurement
    value=_measurement()
    for key in ('metric','unit','grain'):value[key]='  '+value[key]+'  '
    result=validate_measurement(value)
    assert result.ok and result.record['metric']=='click_rate' and result.record['unit']=='ratio'
    assert result.record['grain']=='banner_day'


def test_old_metrics_without_measurements_rejected_as_missing_measurements():
    from data_agent.agent.evidence_contracts import validate_evidence_arithmetic
    record=_canonical_evidence();record.pop('measurements');record['metrics']={'click_rate':0.125}
    result=validate_evidence_arithmetic(record)
    assert not result.ok and result.error_type=='missing_measurements'


def test_empty_measurement_compatibility_field_rejected():
    from data_agent.agent.evidence_contracts import validate_measurement
    record=_measurement();record['denominator']=''
    result=validate_measurement(record)
    assert not result.ok and result.error_type=='missing_measurement_fields'
    assert 'denominator' in result.details['missing']


def test_empty_research_claim_rejected_by_its_own_field_contract():
    from data_agent.tools.evidence_input import validate_input
    payload={key:_canonical_evidence()[key] for key in ('claim','dataset','method','tool_calls','result_summary','limitations','confidence')}
    payload['claim']='   '
    error=validate_input(payload)
    assert error and any(row['path']=='record_json.claim' for row in error['details'])


def test_concise_measurements_remain_notes_and_retired_plan_fields_are_rejected(engine):

    import pandas as pd
    loop,_=engine
    persist_original_data(loop,'sales',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'amount':[5,10,15]}))
    native_operation_request(loop,'分析sales原三条每日amount趋势，再保存slope=5的研究注释，不由测量注解自授正式事实。',['analyze_time_series','record_evidence_record'])
    receipt,actual=native_tool_receipt(loop,'registry','analyze_time_series',{'name':'sales','date_col':'day','value_col':'amount'})
    assert receipt and actual['data_points']==3 and actual['trend']['slope']==pytest.approx(5)
    payload={'claim':'The observed series increased within the loaded window.','dataset':'sales',
        'method':'descriptive trend','tool_calls':[],'result_summary':'slope=5',
        'limitations':['three observations only'],'confidence':'low',
        'measurements':[{'metric':'slope','value':5,'unit':'amount/day'}]}
    rejected=json.loads(native_method_call(loop,'record_evidence_record',payload))
    assert rejected['error_type']=='missing_tool_receipt' and not loop.context.analysis_state.evidence_records
    payload={**payload,'tool_calls':['analyze_time_series']}
    result=json.loads(native_method_call(loop,'record_evidence_record',payload))
    invalid=json.loads(native_method_call(loop,'record_evidence_record',dict(payload,plan_id='plan_current')))
    saved=loop.context.analysis_state.evidence_records[-1]
    assert saved['claim']==payload['claim'] and saved['tool_receipt_ids']==[receipt]
    assert saved['sample_size']==3 and not loop.context.analysis_state.accepted_answers
    assert 'error' not in result and result['type']=='evidence_record'
    assert invalid['error_type']=='invalid_evidence_arguments'
