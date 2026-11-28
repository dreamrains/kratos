from tests.support.publication_inputs import persist_original_data
"""Authored field-risk oracles, using actual producer originals and admission.

The expected dependencies below are fixed from public method semantics before
execution. They are never generated from the callback under test. These kernel
routes supplement the original Q12 HTTP producer/resume/export scenario; they
do not sign natural-model semantic or browser acceptance.
"""
from data_agent.agent.confirmation import runtime as confirmation_runtime
from copy import deepcopy
import json

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import kernel_request_frame, native_tool_receipt


PERIODS = {'period_a': '2026-09-01~2026-09-06', 'period_b': '2026-09-07~2026-09-12'}
RISK_CASES = [
    ('compare_periods', {'date_col': 'day', 'metrics': 'profit', **PERIODS}, 'day'),
    ('regression_analysis', {'target_col': 'profit', 'features': 'amount'}, 'amount'),
    ('ab_test', {'group_col': 'group', 'metric_col': 'profit', 'unit_col': 'user_id'}, 'user_id'),
    ('curve_fitting', {'x_col': 'amount', 'y_col': 'profit'}, 'amount'),
    ('transform_data', {'operation': 'filter', 'condition': 'amount > 0'}, 'amount'),
    ('derive_field', {'field_name': 'ratio', 'expression': 'profit / amount'}, 'amount'),
    ('derive_features', {'feature_type': 'ratio_features', 'params': '{"numerator":"profit","denominator":"amount"}'}, 'amount'),
    ('create_chart', {'chart_type': 'bar', 'data': 'field_source', 'x_col': 'group', 'y_col': 'profit', 'aggregation': 'sum'}, 'group'),
    ('create_chart', {'chart_type':'line','data':'field_source','x_col':'user_id','y_col':'profit'},'user_id'),
    ('create_chart', {'chart_type':'scatter','data':'field_source','x_col':'user_id','y_col':'profit'},'user_id'),
]
INVALID_INPUT_CASES = [
    ('curve_fitting', {'name': 'field_source', 'x_col': 'absent', 'y_col': 'profit'}, 'column_missing'),
    ('regression_analysis', {'name': 'field_source', 'target_col': 'profit', 'features': 'amount,absent'}, 'invalid_features'),
    ('classification', {'name': 'field_source', 'target_col': 'group', 'features': 'amount,absent'}, 'invalid_features'),
    ('create_chart', {'data': 'field_source', 'chart_type': 'bar', 'x_col': 'absent', 'y_col': 'amount'}, 'chart_validation'),
]


def _source(loop):
    frame = pd.DataFrame({'day': pd.date_range('2026-09-01', periods=12),
        'amount': [10] * 6 + [20] * 6, 'Amount': list(range(101, 113)),
        'profit': list(range(1, 13)), 'group': ['A', 'B'] * 6,
        'user_id': list(range(12))})
    persist_original_data(loop,'field_source',frame)
    return frame


def _producer_risk(loop, frame, column, suggestion='ambiguous_numeric'):
    # Invoke the retained production writer: no handcrafted compact state,
    # fake artifact path, bypassed SHA, or fixture-generated confirmation.
    from data_agent.tools.data_io import _record_trust_workflow
    from dataclasses import replace
    prior=loop.context.workspace_scope
    loop._AgentLoop__context_operation('bind_dispatch',replace(prior,
        phase='execution',allowed_datasets=frozenset({'field_source'})))
    try:
        _record_trust_workflow(session_id=loop.session_id,
            state=loop.context.analysis_state, dataset='field_source', df=frame,
            applied=[], needs_confirm=[{'column': column, 'action': suggestion, 'suggested_type': suggestion,
                'requires_confirmation': True, 'reason': 'Authored unresolved field interpretation.'}],
            quality={}, interpretation_data={}, detail_path='')
    finally:
        loop._AgentLoop__context_operation('bind_dispatch',prior)


def _begin_business(loop, route, actions):
    from data_agent.llm.client import ToolCall
    # Author the actual methods before the one C14, rather than requesting
    # permission by tool name after start_analysis already consumed it.
    proposed = [('start_analysis', {'datasets': ['field_source']}), *actions]
    kernel_request_frame(loop, [name for name, _ in proposed], proposed=[
        ToolCall('field-proposal-' + str(index), name, arguments)
        for index, (name, arguments) in enumerate(proposed)])
    receipt, result = native_tool_receipt(loop, route, 'start_analysis', {'datasets': ['field_source']})
    assert receipt and result['status'] == 'started', result
    # A local start can defer the original proposal set until registration
    # really commits. Reconsider those same actions after the real receipt,
    # as normal _process_tool_calls does, before any one method consumes C14.
    kernel_request_frame(loop,[name for name,_ in proposed],proposed=[
        ToolCall('field-proposal-'+str(index),name,arguments)
        for index,(name,arguments) in enumerate(proposed)])


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
@pytest.mark.parametrize('tool,arguments,risk_field', RISK_CASES)
def test_real_producer_field_risk_suspends_before_execution(engine, route, tool, arguments, risk_field):
    loop, _ = engine
    frame = _source(loop)
    kernel_request_frame(loop, ['start_analysis', tool], '执行明确字段方法，保留当前原来源及确认义务。')
    _producer_risk(loop, frame, risk_field)
    args = dict(arguments)
    if tool != 'create_chart':
        args['name'] = 'field_source'
    _begin_business(loop, route, [(tool, args)])
    before = json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True, default=str)
    receipt, result = native_tool_receipt(loop, route, tool, args)
    assert receipt == '' and result['status'] == 'suspended', result
    assert json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True, default=str) == before
    assert risk_field in result['question']


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
@pytest.mark.parametrize('control', ['unrelated_profit', 'exact_case', 'rows'])
def test_unrelated_field_and_exact_rows_keep_their_original_execution(engine, route, control):
    loop, _ = engine
    frame = _source(loop)
    tool = 'compare_periods' if control == 'unrelated_profit' else 'describe_dataset'
    kernel_request_frame(loop, ['start_analysis', tool], '仅交付明确选择的独立原结果。')
    _producer_risk(loop, frame, 'amount')
    args = ({'name': 'field_source', 'date_col': 'day', 'metrics': 'profit', **PERIODS}
        if control == 'unrelated_profit' else {'name': 'field_source', 'sum_columns': ['Amount']}
        if control == 'exact_case' else {'name': 'field_source', 'record_count': True, 'sum_columns': []})
    _begin_business(loop, route, [(tool, args)])
    receipt, result = native_tool_receipt(loop, route, tool, args)
    assert receipt and result.get('status') != 'suspended', result
    if control == 'unrelated_profit':
        assert result['metrics']['profit']['exact_aggregates'] == {'period_a': 21.0, 'period_b': 57.0, 'diff': 36.0}
    elif control == 'exact_case':
        assert next(field for field in result['field_statistics'] if field['name'] == 'Amount')['stats']['sum'] == 1278
    else:
        assert result['shape']['rows'] == 12


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
@pytest.mark.parametrize('tool,arguments,error_code', INVALID_INPUT_CASES)
def test_invalid_explicit_input_does_not_execute_or_poison_next_call(engine, route, tool, arguments, error_code):
    loop, _ = engine
    frame = _source(loop)
    kernel_request_frame(loop, ['start_analysis', tool, 'compare_periods'])
    _producer_risk(loop, frame, 'amount')
    corrected = {'name': 'field_source', 'date_col': 'day', 'metrics': 'profit', **PERIODS}
    _begin_business(loop, route, [(tool, arguments), ('compare_periods', corrected)])
    before = json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True, default=str)
    receipt, error = native_tool_receipt(loop, route, tool, arguments)
    assert not receipt and error['code'] == error_code, error
    assert error['fault_scope'] == 'call' and error['recoverability'] == 'correct_proposal', error
    assert json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True, default=str) == before
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()
    receipt, result = native_tool_receipt(loop, route, 'compare_periods',
        {'name': 'field_source', 'date_col': 'day', 'metrics': 'profit', **PERIODS})
    assert receipt and result['metrics']['profit']['exact_aggregates']['diff'] == 36.0, result


@pytest.mark.parametrize('route',['direct','registry','automatic'])
@pytest.mark.parametrize('tool,target',[('regression_analysis','profit'),('classification','group')])
def test_clean_source_ml_selection_error_keeps_same_request_correction_available(engine,route,tool,target):
    from tests.test_native_business_contracts import seed
    loop,_=engine
    original=_source(loop)
    seed(loop,datasets=['field_source'])
    arguments={'name':'field_source','target_col':target,'features':'amount,absent'}
    corrected={'name':'field_source','date_col':'day','metrics':'profit',**PERIODS}
    kernel_request_frame(loop,['start_analysis',tool,'compare_periods'])
    _begin_business(loop,route,[(tool,arguments),('compare_periods',corrected)])
    # The retired permission-record identity showed that a failed selection left
    # the request's permission untouched; the same fact is now the correction
    # below being admitted and succeeding in this request.
    _,error=native_tool_receipt(loop,route,tool,arguments)
    assert (error.get('code') or error['error_type'])=='invalid_features',error
    assert error['phase']=='execution' and error['fault_scope']=='call' and error['recoverability']=='correct_proposal'
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()
    receipt,result=native_tool_receipt(loop,route,'compare_periods',corrected)
    assert receipt and result['metrics']['profit']['exact_aggregates']['diff']==36

    from tests.support.publication_inputs import read_original_frame
    pd.testing.assert_frame_equal(read_original_frame(loop,'field_source'),original)


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
def test_cohort_optional_event_label_is_not_a_value_dependency(engine, route):
    loop, _ = engine
    frame = _source(loop)
    kernel_request_frame(loop, ['start_analysis', 'cohort_analysis'],
        '按user_id与day交付原逐月留存；group只作事件列声明，不筛事件值。')
    _producer_risk(loop, frame, 'group')
    _begin_business(loop, route, [('cohort_analysis',
        {'name': 'field_source', 'user_col': 'user_id', 'time_col': 'day', 'event_col': 'group'})])
    receipt, result = native_tool_receipt(loop, route, 'cohort_analysis',
        {'name': 'field_source', 'user_col': 'user_id', 'time_col': 'day', 'event_col': 'group'})
    assert receipt and result.get('status') != 'suspended', result
    assert result['parameters']['event_col'] == 'group'
    assert result['cohorts'] == [{'cohort': '2026-09', 'size': 12,
        'retention': {'month_0': 100.0}, 'user_counts': {'month_0': 12}}]
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
def test_confirmed_original_field_decision_is_reused_by_a_different_method(engine, route):
    loop, _ = engine
    frame = _source(loop)
    kernel_request_frame(loop, ['start_analysis', 'compare_periods', 'describe_dataset'],
        '比较amount两期合计，再交付同一amount全表合计；沿同一原业务。')
    _producer_risk(loop, frame, 'amount')
    _begin_business(loop, route, [
        ('compare_periods', {'name': 'field_source', 'date_col': 'day', 'metrics': 'amount', **PERIODS}),
        ('describe_dataset', {'name': 'field_source', 'sum_columns': ['amount']})])
    receipt, active = native_tool_receipt(loop, route, 'compare_periods',
        {'name': 'field_source', 'date_col': 'day', 'metrics': 'amount', **PERIODS})
    assert not receipt and active['status'] == 'suspended', active
    service = confirmation_runtime.confirmation_service(loop)
    resolved = service.respond(session_id=loop.session_id, confirmation_id=active['confirmation_id'],
        expected_version=active['version'], idempotency_key='original_amount_once', answer='amount按元，保持当前数值')
    receipt, result = native_tool_receipt(loop, route, 'describe_dataset',
        {'name': 'field_source', 'sum_columns': ['amount']})
    assert receipt and next(field for field in result['field_statistics'] if field['name'] == 'amount')['stats']['sum'] == 180
    records = service._store(loop.session_id).load_records()
    assert list(records) == [resolved.confirmation_id]


def test_python_unknown_dependencies_are_not_a_closed_empty_field_proof(engine):
    loop, _ = engine
    from data_agent.tools.registry import registry
    assert registry.get('run_python').input_fields(loop.context,
        {'name': 'orders', 'code': 'result_data = df.copy()'}) is None


def test_pending_card_does_not_refresh_away_a_pre_admission_scope_error(engine, monkeypatch):
    loop, _ = engine
    frame = _source(loop)
    kernel_request_frame(loop, ['start_analysis', 'compare_periods'], '比较amount两期合计，沿原字段确认。')
    _producer_risk(loop, frame, 'amount')
    arguments = {'name': 'field_source', 'date_col': 'day', 'metrics': 'amount', **PERIODS}
    _begin_business(loop, 'automatic', [('compare_periods', arguments)])
    receipt, active = native_tool_receipt(loop, 'automatic', 'compare_periods', arguments)
    assert not receipt and active['status'] == 'suspended', active
    service = confirmation_runtime.confirmation_service(loop)
    original_card = service.get(loop.session_id, active['confirmation_id']).to_dict()
    from data_agent.tools.registry import registry
    original=registry.get
    refreshes=[]
    def failed_lookup(name):
        refreshes.append(name)
        raise RuntimeError('sensitive registry I/O detail must not escape 9876')
    monkeypatch.setattr(registry,'get',failed_lookup)
    error=json.loads(loop._current_execution_scope_guard('compare_periods',arguments))
    assert error['error_type']=='workspace_scope_guard_error'
    assert refreshes and loop.context.workspace_scope.allowed_datasets==frozenset({'orders','field_source'})
    assert '9876' not in json.dumps(error)
    assert service.get(loop.session_id,active['confirmation_id']).to_dict()==original_card
    assert not any(r['tool_name']=='compare_periods' for r in loop.context.analysis_state.tool_receipts)
    monkeypatch.setattr(registry,'get',original)
    receipt, still_pending = native_tool_receipt(loop, 'automatic', 'compare_periods', arguments)
    assert not receipt and still_pending['confirmation_id'] == active['confirmation_id'], still_pending


def test_field_selection_uses_protected_guard_before_callback_under_class_shadow(engine, monkeypatch):
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.tools.registry import registry
    loop, _ = engine
    frame = _source(loop)
    kernel_request_frame(loop, ['start_analysis', 'compare_periods'], '先比较profit，再选择amount原指标；不扩大读取域。')
    _producer_risk(loop, frame, 'amount')
    _begin_business(loop, 'automatic', [('compare_periods',
        {'name': 'field_source', 'date_col': 'day', 'metrics': 'profit', **PERIODS})])
    receipt, result = native_tool_receipt(loop, 'automatic', 'compare_periods',
        {'name': 'field_source', 'date_col': 'day', 'metrics': 'profit', **PERIODS})
    assert receipt, result
    definition = registry.get('compare_periods')
    arguments = {'name': 'field_source', 'date_col': 'day', 'metrics': 'amount', **PERIODS}
    declarations = definition.declare(loop.context, arguments)
    def failed_lookup(name):
        raise RuntimeError('original registry unavailable')
    monkeypatch.setattr(registry,'get',failed_lookup)
    callbacks, shadows = [], []
    original_fields = definition.input_fields
    def field_reader(context, args):
        callbacks.append('field_source')
        return original_fields(context, args)
    monkeypatch.setattr(definition, 'input_fields', field_reader)
    monkeypatch.setattr(AgentLoop, '_current_execution_scope_guard', lambda *args: shadows.append('public_shadow') or '')
    before = json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True, default=str)
    with pytest.raises(ContractError) as rejected:
        loop._confirm_native_input_fields(definition, arguments, declarations)
    assert rejected.value.code == 'workspace_scope_guard_error'
    assert callbacks == [] and shadows == []
    assert json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True, default=str) == before


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
@pytest.mark.parametrize('use', ['numeric_value', 'dimension'])
def test_original_category_suggestion_applies_to_actual_use_not_every_read(engine, route, use):
    loop, _ = engine
    frame = _source(loop)
    tool = 'compare_periods' if use == 'numeric_value' else 'ab_test'
    kernel_request_frame(loop, ['start_analysis', tool], '执行明确所选原指标或分组，不替换字段业务用途。')
    _producer_risk(loop, frame, 'amount' if use == 'numeric_value' else 'group', 'category_maybe')
    arguments = ({'name': 'field_source', 'date_col': 'day', 'metrics': 'amount', **PERIODS}
        if use == 'numeric_value' else {'name': 'field_source', 'group_col': 'group', 'metric_col': 'profit'})
    _begin_business(loop, route, [(tool, arguments)])
    receipt, result = native_tool_receipt(loop, route, tool, arguments)
    if use == 'dimension':
        assert not receipt and result['status'] == 'suspended' and 'group' in result['question'], result
    else:
        assert receipt and result['metrics']['amount']['exact_aggregates'] == {'period_a': 60.0, 'period_b': 120.0, 'diff': 60.0}
        assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()


from tests.test_trusted_publication_semantics import engine as core_engine

@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('explicit',[False,True])
def test_actual_dispatch_defaults_and_explicit_parameters_share_the_real_registry_owner(core_engine,route,explicit):
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.support.publication_inputs import verified_dispatch_original
    loop,_=core_engine
    native_operation_request(loop,'预览orders最前十条真实记录。',['preview_data'])
    args={'name':'orders',**({'n':10} if explicit else {})}
    receipt_id,result=native_tool_receipt(loop,route,'preview_data',args)
    assert receipt_id,result
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==receipt_id)
    binding,_=verified_dispatch_original(loop,receipt)
    assert receipt['arguments']==args
    assert binding['method_parameters']=={'name':'orders','n':10}
    assert len(result['data'])==10

    from data_agent.agent.publication.native import resolve_native_products
    claims,_=resolve_native_products(session_id=loop.session_id,receipt_id=receipt_id)
    data=next(c for c in claims if c['basis_refs'][0]['result_path']==['data'])
    assert data['target']['parameters']=={'name':'orders','n':10}
    assert data['value']==result['data']
