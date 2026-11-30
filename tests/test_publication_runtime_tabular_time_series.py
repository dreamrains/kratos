from tests.support.publication_inputs import verified_dispatch_original
"""Publication of time windows, forecasts, and exact period comparisons."""

import pytest

from tests.support.publication_runtime import (
    _NativeProductModel,
    app_with_manager,
    published_refs,
    read_sse_events,
    upload_csv,
)
from tests.test_shared_contract_normal_chains import engine as http_engine


@pytest.mark.parametrize('case', ['linear', 'zero', 'constant', 'missing', 'irregular', 'many', 'short'])
def test_normal_app_time_series_original_windows_heuristics_scope_sse_save_refresh_export(http_engine, case):
    import hashlib
    from tests.support.native_method_cases import _time_series_frame, _time_series_args
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    _, cfg = http_engine
    frame = _time_series_frame(case)
    args = _time_series_args('experiment')
    params = {'time_series_date_col': 'day', 'time_series_value_col': 'amount'}
    outputs = ['statistics', 'trend', 'observation', 'date_range']
    if len(frame) >= 10:
        outputs.extend(['window_comparisons', 'change_points'])
    if len(frame) >= 14:
        outputs.extend(['autocorrelation', 'seasonality'])
    specs = [{'kind': 'table', 'scope': {'datasets': ['experiment'], 'metrics': ['amount'], 'parameters': dict(params, time_series_output=output)}} for output in outputs]
    content = '分析上传数据，将其命名为experiment；按原逐记录算法交付amount的时间统计、趋势和完整滑窗、自相关候选，公开有效范围与未知值，不作季节性或预测验证。'
    model = _NativeProductModel(content, 'experiment', 'analyze_time_series', args, specs, expected_result_available=case not in {'zero', 'constant', 'missing', 'short'})
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = app_with_manager(manager)
    sid = 's3_timeseries_' + case
    data = frame.to_csv(index=False).encode('utf-8')
    with app.test_client() as http:
        ticket = upload_csv(http, data, 'experiment.csv')
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(data).hexdigest()
        model.ticket = ticket
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = read_sse_events(response)
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)['messages'][-1]
    answer = read_answer(sid, saved['answer_ref'])
    assert answer['body'] == saved['content'] == ends[0]['reply_content']
    assert answer['requirement_outcomes'][0]['status'] == ('partial' if case in {'zero', 'constant', 'missing', 'short'} else 'answered'), answer
    req = answer['source_snapshot']['requirements'][0]
    claims = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    values = {c['basis_refs'][0]['result_path'][0]: c['value'] for c in claims}
    audit = values['observation']
    assert audit['source_rows'] == len(frame) and audit['excluded_rows'] == (4 if case == 'missing' else 0)
    if case == 'linear':
        assert values['statistics']['mean'] == 15.5 and values['trend']['slope'] == 1.0 and (len(values['autocorrelation']) == 15)
    if case == 'zero':
        mid = next((r for r in values['window_comparisons'] if r['index'] == 15))
        assert mid['absolute_change'] == 10.0 and mid['change_pct'] is None and (mid['threshold_exceeded'] is None)
    if case == 'many':
        assert len(values['window_comparisons']) == len(values['change_points']) == 24 and {r['index'] for r in values['change_points']} == set(range(8, 32))
    if case == 'constant':
        assert values['seasonality']['autocorrelation'] is None and values['trend']['p_value'] is None
    if case == 'short':
        assert values['trend']['slope'] is None and values['statistics']['mean'] == 1.5
    if case == 'irregular':
        assert values['trend']['slope'] == 1.0 and audit['duplicate_date_rows'] == 1 and (audit['unique_dates'] == 3)
    if 'seasonality' in values:
        assert values['seasonality']['seasonality_validated'] is False
    assert '不证明季节性' in answer['body'] and '每条排序观测' in answer['body'] and ('未校正时间相关' in answer['body'])
    assert 'NaN' not in answer['body'] and 'Infinity' not in answer['body']
    assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))
    receipt = next((r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name'] == 'analyze_time_series'))
    dispatch, _ = verified_dispatch_original(manager.get(sid), receipt)
    # The sealed dispatch reference lives on the receipt; the binding itself is its content.
    assert receipt['execution_binding_ref']
    assert all((k not in receipt for k in ('plan_id', 'plan_sha256', 'step_id', 'task_id')))
    assert receipt['required_delivery_ids'] == [d['id'] for d in receipt['execution_deliveries']]


@pytest.mark.parametrize('case', ['hourly', 'single', 'missing', 'duplicates', 'short', 'irregular'])
def test_normal_app_forecast_original_points_unknown_bands_scope_sse_save_refresh_export(http_engine, case):
    import hashlib
    import pandas as pd
    from tests.support.native_method_cases import _forecast_frame, _forecast_args
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    _, cfg = http_engine
    frame = _forecast_frame(case)
    args = _forecast_args('experiment', case=case)
    params = {'forecast_periods': args['periods'], 'forecast_date_col': 'day', 'forecast_method': 'auto'}
    outputs = ['forecast', 'observation'] if case in {'short', 'irregular'} else ['forecast', 'backtest', 'interval', 'observation', 'date_range']
    specs = [{'kind': 'forecast' if output == 'forecast' else 'table', 'scope': {'datasets': ['experiment'], 'metrics': ['amount'], 'parameters': dict(params, forecast_output=output)}} for output in outputs]
    content = '分析上传数据，将其命名为experiment；按原auto有序留出末值/线性候选交付amount未来点预测、真实有效范围及残差启发带，保留完整时间戳和未知边界，不声称95%预测覆盖。'
    model = _NativeProductModel(content, 'experiment', 'forecast', args, specs, expected_result_available=case not in {'single', 'missing', 'short', 'irregular'})
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = app_with_manager(manager)
    sid = 's3_forecast46_' + case
    data = frame.to_csv(index=False).encode('utf-8')
    with app.test_client() as http:
        ticket = upload_csv(http, data, 'experiment.csv')
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(data).hexdigest()
        model.ticket = ticket
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = read_sse_events(response)
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)['messages'][-1]
    answer = read_answer(sid, saved['answer_ref'])
    assert answer['body'] == saved['content'] == ends[0]['reply_content']
    assert answer['requirement_outcomes'][0]['status'] == ('partial' if case in {'single', 'missing', 'short', 'irregular'} else 'answered'), answer
    req = answer['source_snapshot']['requirements'][0]
    claims = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    values = {c['basis_refs'][0]['result_path'][0]: c['value'] for c in claims}
    audit = values['observation']
    assert audit['source_rows'] == len(frame) and audit['excluded_rows'] == (5 if case == 'missing' else 0)
    if case == 'hourly':
        assert [r['yhat'] for r in values['forecast']] == [31.0, 32.0, 33.0]
        assert [pd.Timestamp(r['date']) for r in values['forecast']] == list(pd.date_range('2026-09-02 06:00:00', periods=3, freq='h'))
    if case == 'duplicates':
        assert [r['yhat'] for r in values['forecast']] == [62.0, 64.0, 66.0] and audit['collapsed_duplicate_rows'] == 30
    if case == 'single':
        assert values['forecast'][0]['yhat'] == round(float(frame.amount.iloc[-1]), 8)
        assert values['forecast'][0]['yhat_lower'] is values['forecast'][0]['yhat_upper'] is None
    if case in {'short', 'irregular'}:
        assert 'forecast' not in values
    else:
        assert values['interval']['coverage_probability'] is None and values['interval']['future_uncertainty_validated'] is False
        assert '未校准' in answer['body'] and '不表示95%预测覆盖' in answer['body']
    assert 'NaN' not in answer['body'] and 'Infinity' not in answer['body']
    assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))
    receipt = next((r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name'] == 'forecast'))
    dispatch, _ = verified_dispatch_original(manager.get(sid), receipt)
    # The sealed dispatch reference lives on the receipt; the binding itself is its content.
    assert receipt['execution_binding_ref']
    assert all((k not in receipt for k in ('plan_id', 'plan_sha256', 'step_id', 'task_id')))
    assert receipt['required_delivery_ids'] == [d['id'] for d in receipt['execution_deliveries']]


@pytest.mark.parametrize('case', ['regular', 'missing', 'nonfinite', 'unknown', 'zero', 'invalid_date', 'new_group', 'ratio', 'ratio_missing'])
def test_normal_app_period_comparison_real_sums_unknown_scope_sse_save_refresh_export(http_engine, case):
    import hashlib
    from tests.support.native_method_cases import _periods_frame, _periods_args
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    _, cfg = http_engine
    frame = _periods_frame('regular' if case.startswith('ratio') else case)
    args = _periods_args('experiment')
    if case == 'new_group':
        args['dimensions'] = 'group'
    if case.startswith('ratio'):
        frame['orders'] = 1.0
        if case == 'ratio_missing':
            frame.loc[0, 'orders'] = None
        args.update(metrics='cost_per_order', metric_formulas={'cost_per_order': {'operator': 'ratio_of_sums', 'numerator': 'amount', 'denominator': 'orders'}})
    metric = args['metrics']
    params = {'comparison_date_col': 'day', 'comparison_dimensions': ['group'] if case == 'new_group' else [], 'comparison_formulas': args.get('metric_formulas', {}), 'period_a': args['period_a'], 'period_b': args['period_b']}
    specs = [{'kind': 'table', 'scope': {'datasets': ['experiment'], 'metrics': [metric], 'parameters': dict(params, comparison_output=output)}} for output in ['comparison', 'observation']]
    content = '分析上传数据，将其命名为experiment；比较2026-09-01至2026-09-02与2026-09-03至2026-09-04两个含首尾日期窗口的原数值合计、差值、日均或显式窗口比率，交付真实各期各组范围和未知值，不把未观测补零，不声称显著或因果。'
    model = _NativeProductModel(content, 'experiment', 'compare_periods', args, specs, expected_result_available=case in {'regular', 'ratio'})
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = app_with_manager(manager)
    sid = 's3_periods48_' + case
    data = frame.to_csv(index=False).encode('utf-8')
    with app.test_client() as http:
        ticket = upload_csv(http, data, 'experiment.csv')
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(data).hexdigest()
        model.ticket = ticket
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = read_sse_events(response)
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)['messages'][-1]
    answer = read_answer(sid, saved['answer_ref'])
    assert answer['body'] == saved['content'] == ends[0]['reply_content']
    assert answer['requirement_outcomes'][0]['status'] == ('answered' if case in {'regular', 'ratio'} else 'partial'), answer
    req = answer['source_snapshot']['requirements'][0]
    claims = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    values = {c['basis_refs'][0]['result_path'][0]: c['value'] for c in claims}
    audit = values['observation']
    assert audit['source_rows'] == len(frame) and audit['date_excluded_rows'] == (2 if case == 'invalid_date' else 0)
    if case == 'new_group':
        item = next((r for r in values['comparisons'] if r['dimension'] == 'B'))[metric]
        assert item['exact_aggregates'] == {'a': None, 'b': 40.0, 'diff': None} and item['observation']['a']['source_rows'] == 0
    else:
        item = values['metrics'][metric]
        expected = {'regular': 30.0, 'missing': 20.0, 'nonfinite': 20.0, 'unknown': None, 'zero': 0.0, 'invalid_date': 30.0, 'ratio': 15.0, 'ratio_missing': None}[case]
        assert item['exact_aggregates']['period_a'] == expected and item['exact_aggregates']['period_b'] == (35.0 if case.startswith('ratio') else 70.0)
        if not case.startswith('ratio'):
            assert item['daily_avg_b'] == 35.0 and item['observation']['period_b']['effective_rows'] == 2
        else:
            assert item['aggregation']['operand_sums']['period_b'] == {'numerator': 70.0, 'denominator': 2.0}
    assert '描述性算术' in answer['body'] and '不授予因果或预测验证' in answer['body']
    assert 'NaN' not in answer['body'] and 'Infinity' not in answer['body']
    assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))
    receipt = next((r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name'] == 'compare_periods'))
    dispatch, _ = verified_dispatch_original(manager.get(sid), receipt)
    # The sealed dispatch reference lives on the receipt; the binding itself is its content.
    assert receipt['execution_binding_ref']
    assert all((k not in receipt for k in ('plan_id', 'plan_sha256', 'step_id', 'task_id')))
    assert receipt['required_delivery_ids'] == [d['id'] for d in receipt['execution_deliveries']]
    if case=='operation_only':assert '操作完成' in answer['body']
    else:
        assert '\n| ' in answer['body'] and '\n| ---' in answer['body']
        assert 'exact_aggregates' not in answer['body'] and 'effective_rows' not in answer['body']
    if case in {'unknown','new_group','zero','ratio_missing'}:assert '未知' in answer['body']
    if case.startswith('ratio'):assert '合计 ÷' in answer['body']
