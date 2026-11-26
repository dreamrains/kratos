"""Risk applicability through real cleaning originals and native consumers.

The original F2 HTTP/value/export assertions remain unchanged. These shared
counterexamples distinguish a categorical-use suggestion from a genuine
unresolved numeric decision across the same native admission interfaces.
"""
from data_agent.agent.confirmation import runtime as confirmation_runtime
import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import kernel_request_frame, native_tool_receipt


def _cohorts(loop, layout='long', *, numeric_risk=None):
    from data_agent.tools.data_clean import auto_clean
    from data_agent.tools.data_io import _record_trust_workflow

    values = [.7, .5, .35, .25, .18, .12, .08]
    if layout == 'wide':
        frame = pd.DataFrame({'population': [100, 300], 'observed_through': [7, 3],
            **{'D'+str(day): [value, 0. if day > 3 or day == 2 else value/2]
               for day, value in enumerate(values, 1)}})
    else:
        frame = pd.DataFrame([{'day': day, 'retention': value if cohort == 0
            else (0. if day > 3 or day == 2 else value/2),
            'population': 100 if cohort == 0 else 300, 'observed_through': 7 if cohort == 0 else 3}
            for day, value in enumerate(values, 1) for cohort in [0, 1]])
    cleaned, applied, pending = auto_clean(frame.copy())
    pd.testing.assert_frame_equal(cleaned, frame)
    if numeric_risk is not None:
        pending = [{'column': 'day', 'suggested_type': numeric_risk,
                    'reason': 'Authored unresolved interpretation; the prose is not a policy input.'}]
    persist_original_data(loop,'f2',cleaned)
    from dataclasses import replace
    prior=loop.context.workspace_scope
    loop._AgentLoop__context_operation('bind_dispatch',replace(prior,
        phase='execution',allowed_datasets=frozenset({'f2'})))
    try:
        _record_trust_workflow(session_id=loop.session_id, state=loop.context.analysis_state,
            dataset='f2', df=cleaned, applied=applied, needs_confirm=pending,
            quality={}, interpretation_data={}, detail_path='')
    finally:
        loop._AgentLoop__context_operation('bind_dispatch',prior)
    original = next(record for record in loop.context.analysis_state.cleaning_logs
                    if record['dataset'] == 'f2')
    path = Path(original['artifact_path'])
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == original['source_binding']['artifact_sha256']
    return values, path, raw


def _begin(loop, route, tool, arguments, content=None):
    from data_agent.llm.client import ToolCall
    kernel_request_frame(loop, ['start_analysis', tool], content or
        '分析上传聚合留存f2；按population人数加权，observed_through为最大已观测日龄，'
        '成熟零真实保留；交付D1至D7原值与观测内拟合，不预测D30。', proposed=[
            ToolCall('f2-start', 'start_analysis', {'datasets': ['f2']}),
            ToolCall('f2-method', tool, arguments)])
    receipt, result = native_tool_receipt(loop, route, 'start_analysis', {'datasets': ['f2']})
    assert receipt and result['status'] == 'started', result


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
@pytest.mark.parametrize('layout', ['long', 'wide'])
def test_f2_numeric_ages_weights_and_maturity_do_not_become_categorical_questions(engine, route, layout):
    loop, _ = engine
    values, path, raw = _cohorts(loop, layout)
    original = json.loads(raw)
    expected_risks = {'population', 'observed_through'} | ({'day'} if layout == 'long' else set())
    assert {d['column'] for d in original['decisions']} == expected_risks
    assert all(d['suggested_type'] == 'category_maybe' for d in original['decisions'])
    columns = ({'x_col': 'day', 'y_col': 'retention'} if layout == 'long'
               else {'series_columns': ','.join('D'+str(day) for day in range(1, 8))})
    _begin(loop, route, 'curve_fitting', dict(name='f2', weight_col='population',
        mature_through_col='observed_through', zero_values='keep', **columns))
    receipt, result = native_tool_receipt(loop, route, 'curve_fitting', dict(name='f2',
        weight_col='population', mature_through_col='observed_through', zero_values='keep', **columns))
    assert receipt and result.get('status') != 'suspended', result
    expected = [(100*value + 300*(0. if day == 2 else value/2))/400 if day <= 3 else value
                for day, value in enumerate(values, 1)]
    assert [point['x'] for point in result['points']] == list(range(1, 8))
    assert [point['y'] for point in result['points']] == pytest.approx(expected)
    assert result['points'][1]['n_excluded_zeros'] == 0
    assert result['points'][-1]['n_observed'] == 1
    assert not result.get('scenarios')
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()
    assert path.read_bytes() == raw  # Applicability never rewrites a pending original.


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
def test_same_low_cardinality_population_still_requires_confirmation_as_actual_group(engine, route):
    loop, _ = engine
    _, path, raw = _cohorts(loop)
    _begin(loop, route, 'ab_test', {'name': 'f2', 'group_col': 'population', 'metric_col': 'retention'})
    before = json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True)
    receipt, result = native_tool_receipt(loop, route, 'ab_test',
        {'name': 'f2', 'group_col': 'population', 'metric_col': 'retention'})
    assert not receipt and result['status'] == 'suspended', result
    assert json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True) == before
    records = confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()
    assert len(records) == 1
    record = next(iter(records.values()))
    assert record.resolution_params['host_risk_fields'] == ['population']
    assert record.response is None
    assert path.read_bytes() == raw


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
@pytest.mark.parametrize('suggested_type', ['ambiguous_numeric', 'unknown_future_decision'])
def test_real_numeric_or_unknown_decision_is_not_cleared_by_numeric_role(engine, route, suggested_type):
    loop, _ = engine
    _, path, raw = _cohorts(loop, numeric_risk=suggested_type)
    _begin(loop, route, 'curve_fitting',
        {'name': 'f2', 'x_col': 'day', 'y_col': 'retention', 'zero_values': 'keep'})
    before = json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True)
    receipt, result = native_tool_receipt(loop, route, 'curve_fitting',
        {'name': 'f2', 'x_col': 'day', 'y_col': 'retention', 'zero_values': 'keep'})
    assert not receipt and result['status'] == 'suspended', result
    assert json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True) == before
    records = confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()
    assert next(iter(records.values())).resolution_params['host_risk_fields'] == ['day']
    assert path.read_bytes() == raw


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
@pytest.mark.parametrize('case', ['presence_only', 'same_column_dimension', 'unresolved_numeric'])
def test_nonnull_count_preserves_presence_and_every_actual_grouping_use(engine, route, case):
    from data_agent.tools.data_clean import auto_clean
    from data_agent.tools.data_io import _record_trust_workflow

    loop, _ = engine
    frame = pd.DataFrame({'group': ['alpha', 'alpha', 'beta', 'beta'],
                          'population': [100., None, 300., 300.]})
    frame, applied, pending = auto_clean(frame)
    if case == 'unresolved_numeric':
        pending = [{'column': 'population', 'suggested_type': 'ambiguous_numeric',
                    'reason': 'Unresolved original numeric interpretation.'}]
    persist_original_data(loop,'f2',frame)
    from dataclasses import replace
    prior=loop.context.workspace_scope
    loop._AgentLoop__context_operation('bind_dispatch',replace(prior,
        phase='execution',allowed_datasets=frozenset({'f2'})))
    try:
        _record_trust_workflow(session_id=loop.session_id, state=loop.context.analysis_state,
            dataset='f2', df=frame, applied=applied, needs_confirm=pending,
            quality={}, interpretation_data={}, detail_path='')
    finally:
        loop._AgentLoop__context_operation('bind_dispatch',prior)
    original = next(record for record in loop.context.analysis_state.cleaning_logs if record['dataset'] == 'f2')
    path = Path(original['artifact_path'])
    raw = path.read_bytes()
    assert [row['column'] for row in json.loads(raw)['decisions']] == ['population']
    arguments = {'name': 'f2', 'operation': 'group_aggregate',
        'group_by': ['population' if case == 'same_column_dimension' else 'group'],
        'aggregations': [{'column': 'population', 'functions': ['count']}],
        'save_as': 'f2_count'}
    _begin(loop, route, 'transform_data', arguments,
        '按'+('population' if case == 'same_column_dimension' else 'group')+
        '分组，统计population列的非缺失记录数；不把缺失补零，保留分组范围。')
    before = json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True)
    receipt, result = native_tool_receipt(loop, route, 'transform_data', {
        'name': 'f2', 'operation': 'group_aggregate',
        'group_by': ['population' if case == 'same_column_dimension' else 'group'],
        'aggregations': [{'column': 'population', 'functions': ['count']}],
        'save_as': 'f2_count'})
    if case == 'presence_only':
        assert (receipt and 'error' not in result and result.get('dataset') == 'f2_count'
                and result.get('operation') == 'group_aggregate' and result.get('rows') == 2), result
        assert result['parameters'] == {'group_by': ['group'], 'agg': {'population': ['count']}}
        # Read the original receipted table; the current input scope grants f2,
        # not a new raw read of the derived f2_count object.
        assert result['measurement_records'] == [
            {'group': 'alpha', 'population_count': 1}, {'group': 'beta', 'population_count': 2}]
        assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()
    else:
        assert not receipt and result['status'] == 'suspended', result
        assert json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True) == before
        record = next(iter(confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records().values()))
        assert record.resolution_params['host_risk_fields'] == ['population']
    assert path.read_bytes() == raw
