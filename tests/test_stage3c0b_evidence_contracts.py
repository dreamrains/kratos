"""Original measurement and research-note witnesses; plan completion retired."""
import json
import pytest

from data_agent.agent.context import AgentContext, use_agent_context
from data_agent.session.workspace import Workspace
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


def test_record_evidence_record_treats_null_measurements_as_legacy_evidence():
    from data_agent.tools.analysis_flow import record_evidence_record

    ctx = AgentContext(
        session_id="stage3c0b_null_measurements_legacy",
        project_name=None,
        workspace=Workspace(),
    )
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

    with use_agent_context(ctx):
        result = json.loads(record_evidence_record(json.dumps(legacy_evidence)))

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


def test_concise_measurements_remain_notes_and_retired_plan_fields_are_rejected():
    from data_agent.tools.analysis_flow import record_evidence_record

    ctx=AgentContext(session_id='concise_measurements_ordinary',workspace=Workspace())
    payload={'claim':'The observed series increased within the loaded window.','dataset':'sales',
        'method':'descriptive trend','tool_calls':[],'result_summary':'slope=5',
        'limitations':['three observations only'],'confidence':'low',
        'measurements':[{'metric':'slope','value':5,'unit':'amount/day'}]}
    with use_agent_context(ctx):
        result=json.loads(record_evidence_record(payload))
        invalid=json.loads(record_evidence_record(dict(payload,plan_id='plan_current')))
    assert 'error' not in result and result['type']=='evidence_record'
    assert invalid['error_type']=='invalid_evidence_arguments'
