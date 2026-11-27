"""Real describe computations and native admission boundaries.

Authored values below come from the retained field_source fixture. These tests
never call the proposed selection helper to manufacture an expected result.
"""
from data_agent.agent.confirmation import runtime as confirmation_runtime
import json
import math

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_native_input_fields import _source, _producer_risk, _begin_business
from tests.support.publication_runtime import kernel_request_frame, native_tool_receipt


NUMERIC_COLUMNS = {'amount', 'Amount', 'profit', 'user_id'}


def _original_source(loop, *, risk=False, request):
    frame = _source(loop)
    kernel_request_frame(loop, ['start_analysis', 'describe_dataset'],
        request)
    if risk:
        _producer_risk(loop, frame, 'amount')
    else:
        from data_agent.tools.data_io import _record_trust_workflow
        _record_trust_workflow(session_id=loop.session_id, state=loop.context.analysis_state,
            dataset='field_source', df=frame, applied=[], needs_confirm=[],
            quality={}, interpretation_data={}, detail_path='')
    return frame


def _reject_unselected_numeric_work(monkeypatch, forbidden):
    """Observe real pandas calls; never substitute statistics or producer data."""
    calls = []
    for operation in ('describe', 'sum', 'mean', 'std', 'min', 'max', 'quantile'):
        original = getattr(pd.Series, operation)
        def observe(series, *args, _operation=operation, _original=original, **kwargs):
            if series.name in NUMERIC_COLUMNS:
                calls.append((series.name, _operation))
                assert series.name not in forbidden, (
                    'Unselected numeric calculation physically entered', series.name, _operation)
            return _original(series, *args, **kwargs)
        monkeypatch.setattr(pd.Series, operation, observe)
    return calls


def _observed_date_only(result):
    observation = result['observation_window']
    assert observation['kind'] == 'observed_date_columns'
    assert observation['collection_cutoff'] == 'unknown'
    assert observation['columns']['day'] == {
        'min': '2026-09-01 00:00:00', 'max': '2026-09-12 00:00:00',
        'non_null_rows': 12, 'distinct_values': 12}


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
@pytest.mark.parametrize('selection',['rows','Amount'])
def test_explicit_row_and_one_column_selection_control_real_computation(engine, monkeypatch, route, selection):
    from data_agent.agent.publication.native import resolve_native_products
    loop, _ = engine
    # These are independent kernel method choices, each with its own actual
    # request and sole authorization. A completed row step grants no later read.
    _original_source(loop, risk=True, request=(
        '只交付 field_source 的记录数；不计算字段数值。' if selection=='rows' else
        '只计算 field_source 原大写 Amount 的合计和完整描述性统计。'))
    arguments = {'name':'field_source','record_count':selection=='rows',
        'sum_columns':[] if selection=='rows' else ['Amount']}
    _begin_business(loop,route,[('describe_dataset',arguments)])
    with monkeypatch.context() as observed:
        calls=_reject_unselected_numeric_work(observed, NUMERIC_COLUMNS if selection=='rows' else NUMERIC_COLUMNS-{'Amount'})
        receipt, selected = native_tool_receipt(loop, route, 'describe_dataset', arguments)
    assert receipt, selected
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()
    assert selected['shape']=={'rows':12,'columns':6}
    _observed_date_only(selected)
    claims,_=resolve_native_products(session_id=loop.session_id,receipt_id=receipt)
    if selection=='rows':
        assert calls==[]
        assert not any(field.get('stats') for field in selected['field_statistics'])
        assert any(c['target'].get('statistic')=='rows' and c['value']==12 for c in claims)
        assert not any(c['target'].get('metric') in NUMERIC_COLUMNS for c in claims)
        return
    # The original uppercase field differs from the unresolved lowercase field.
    computed = [field for field in selected['field_statistics'] if field.get('stats')]
    assert [field['name'] for field in computed] == ['Amount']
    assert computed[0]['stats'] == pytest.approx({
        'sum': 1278, 'mean': 106.5, 'std': math.sqrt(13), 'min': 101,
        '25%': 103.75, '50%': 106.5, '75%': 109.25, 'max': 112})
    assert not any(c['target'].get('statistic') == 'rows' for c in claims)
    numeric_claims=[c for c in claims if c['basis_refs'][0]['result_path'][0]=='field_statistics']
    assert {c['target']['metric'] for c in numeric_claims} == {'Amount'}
    observed,=[c for c in claims if c['basis_refs'][0]['result_path'][:2]==['observation_window','columns']]
    assert observed['target']['metric']=='day' and observed['value']==12
    assert observed['derivation']['operator']=='inclusive_calendar_days'
    assert any(c['target'].get('statistic') == 'mean' and c['value'] == 106.5 for c in claims)
    actual = next(r for r in loop.context.analysis_state.tool_receipts if r['id'] == receipt)
    assert actual['arguments'] == arguments
    assert [d['scope'] for d in actual['execution_deliveries']] == [
        {'datasets': ['field_source'], 'metrics': ['Amount'], 'quantity': 'sum'}]


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
@pytest.mark.parametrize('count', [True, False, None], ids=['formal_rows_plus_profile', 'bounded_profile','name_only_before_business'])
def test_omitted_none_profile_keeps_original_fields_statistics_and_arguments(engine, monkeypatch, route, count):
    from data_agent.tools.registry import registry
    loop, _ = engine
    _original_source(loop,request='交付 field_source 默认完整概况，保留所有字段及其默认统计；日期只代表已观测范围。')
    assert not registry.get('describe_dataset').argument_errors({'name': 'field_source'})
    assert not registry.get('describe_dataset').argument_errors({'name': 'field_source', 'sum_columns': None})
    from data_agent.tools.data_understand import describe_selection
    schema=loop.context.workspace._native_input_schema('field_source')
    assert describe_selection({'name':'field_source','sum_columns':None},schema)==describe_selection({'name':'field_source'},schema)
    arguments={'name':'field_source',**({'record_count':count} if count is not None else {})}
    if count is not None:
        actions=[('describe_dataset',arguments)]
        if count:actions.append(('describe_dataset',{'name':'field_source','record_count':False}))
        _begin_business(loop,route,actions)
    # The name-only mode really runs before business registration. Other modes
    # have separate fresh requests, never a second grant from its old receipt.
    receipt, result = native_tool_receipt(loop, route, 'describe_dataset', arguments)
    assert receipt, result
    actual = next(r for r in loop.context.analysis_state.tool_receipts if r['id'] == receipt)
    assert actual['arguments'] == arguments and 'sum_columns' not in actual['arguments']
    if not count:
        assert 'exploration_only' not in actual and actual.get('request_requirement_id')
        assert not actual.get('required_delivery_ids') and not actual.get('product_ref')
        assert not actual.get('plan_id') and not actual.get('step_id')
    for result in [result]:
        assert [field['name'] for field in result['fields']] == [
            'day', 'amount', 'Amount', 'profit', 'group', 'user_id']
        assert [field['name'] for field in result['field_statistics']] == [
            'day', 'amount', 'Amount', 'profit', 'group', 'user_id']
        numeric = {field['name']: field['stats'] for field in result['field_statistics'] if 'stats' in field}
        assert {name: stats['sum'] for name, stats in numeric.items()} == {
            'amount': 180, 'Amount': 1278, 'profit': 78, 'user_id': 66}
        assert numeric['amount'] == pytest.approx({
            'sum': 180, 'mean': 15, 'std': math.sqrt(300 / 11), 'min': 10,
            '25%': 10, '50%': 15, '75%': 20, 'max': 20})
        assert numeric['profit'] == pytest.approx({
            'sum': 78, 'mean': 6.5, 'std': math.sqrt(13), 'min': 1,
            '25%': 3.75, '50%': 6.5, '75%': 9.25, 'max': 12})
        assert next(field for field in result['field_statistics'] if field['name'] == 'group')['top_values'] == {'A': 6, 'B': 6}
        _observed_date_only(result)
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()
    if count:
        state=loop.context.analysis_state
        before=json.dumps(state.tool_receipts,sort_keys=True,default=str)
        # Full profile in a later legal round remains an actual computation;
        # completion of the earlier count creates no phase-level read denial.
        following,again=native_tool_receipt(loop,route,'describe_dataset',{'name':'field_source','record_count':False})
        assert following and again['shape']['rows']==12
        assert next(field for field in again['field_statistics'] if field['name']=='Amount')['stats']['sum']==1278
        assert not hasattr(state,'analysis_plan') and len(state.tool_receipts)>=2


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
@pytest.mark.parametrize('profile_arguments', [{}, {'record_count': True}], ids=['name_only', 'formal_rows_plus_full_profile'])
def test_default_profile_risk_precedes_physical_statistics_but_explicit_rows_is_independent(engine, monkeypatch, route, profile_arguments):
    loop, _ = engine
    _original_source(loop,risk=True,request='请求 field_source 默认完整概况，保留所有字段及其统计；先解决影响统计的字段解释。')
    arguments={'name':'field_source',**profile_arguments}
    _begin_business(loop, route, [('describe_dataset',arguments)])
    # The existing explicit-row/Amount test above now carries this exact
    # real-risk row-only positive. Here the requested default profile starts
    # before any completed step; synthesis never grants a new raw read.
    prior_receipts = json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True, default=str)
    with monkeypatch.context() as observed:
        calls = _reject_unselected_numeric_work(observed, NUMERIC_COLUMNS)
        receipt, pending = native_tool_receipt(loop, route, 'describe_dataset',
            arguments)
    assert not receipt and pending['status'] == 'suspended', pending
    assert 'amount' in pending['question']
    assert calls == []
    assert json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True, default=str) == prior_receipts
    records = confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()
    assert len(records) == 1
