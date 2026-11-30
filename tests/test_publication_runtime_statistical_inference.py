from tests.support.publication_inputs import verified_dispatch_original
"""Publication of statistical effects, distributions, and inference limits through the app."""

import json
import pytest

from tests.support.publication_runtime import (
    _NativeProductModel,
    app_with_manager,
    published_refs,
    upload_csv,
)
from tests.test_trusted_publication_runtime import _s3_distribution_id_save
from tests.test_shared_contract_normal_chains import engine as http_engine


@pytest.mark.parametrize("case",["complete","singletons","missing_cell"])
def test_normal_app_did_actual_upload_plan_and_persisted_inference_boundary(http_engine,case):
    import hashlib
    from tests.support.native_method_cases import _did_frame
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    _,cfg=http_engine
    content="分析上传数据，将其命名为experiment，按treat和period的0/1四组报告outcome的DID点估计及95%区间；平行趋势未验证。"
    scope={"datasets":["experiment"],"metrics":["outcome"],"parameters":{"causal_method":"did"}}
    specs=[{"kind":"measurement","scope":dict(scope,quantity="value",parameters={"causal_method":"did","causal_output":"effect"})},
           {"kind":"table","scope":dict(scope,parameters={"causal_method":"did","causal_output":"confidence_interval"})}]
    script=_NativeProductModel(content,"experiment","causal_analysis",{"name":"experiment","treatment_col":"treat","outcome_col":"outcome","time_col":"period"},specs,expected_result_available=case=='complete')
    manager=AgentManager(client_factory=lambda **kw:script,auxiliary_client_factory=lambda:script)
    app = app_with_manager(manager)
    data=_did_frame(missing=(1,1) if case=="missing_cell" else None,singleton=case=="singletons").to_csv(index=False).encode('utf-8')
    sid="s3_did_"+case
    with app.test_client() as http:
        ticket=upload_csv(http, data, 'experiment.csv')
        assert ticket['sha256']=='sha256:'+hashlib.sha256(data).hexdigest();script.ticket=ticket
        response=http.post('/api/chat',json={'session_id':sid,'message':content,'uploads':[ticket]})
        assert response.status_code==200
        events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        ends=[d for e,d in events if e=='turn_end'];assert len(ends)==1 and ends[0]['status']=='completed',events
        refreshed=http.get('/api/sessions/'+sid).get_json()
    saved=load_session(sid)['messages'][-1];answer=read_answer(sid,saved['answer_ref'])
    assert answer['body']==saved['content']==ends[0]['reply_content']
    assert answer['requirement_outcomes'][0]['status']=={'complete':'answered','singletons':'partial','missing_cell':'partial'}[case]
    req=answer['source_snapshot']['requirements'][0]
    facts={c['basis_refs'][0]['result_path'][0]:c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim')}
    assert facts['did_effect']['value']==(None if case=='missing_cell' else 4)
    assert facts['ci_95']['value']==([.08,7.92] if case=='complete' else None)
    assert [name for name in script.calls if name!="tool_search"]==["start_analysis",'causal_analysis']
    assert any(m.get('answer_ref')==saved['answer_ref'] for m in refreshed['messages'])
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name']=='causal_analysis')
    dispatch, _ = verified_dispatch_original(manager.get(sid), receipt)
    # The sealed dispatch reference lives on the receipt; the binding itself is its content.
    assert receipt['execution_binding_ref']
    assert all(k not in receipt for k in ('plan_id','plan_sha256','step_id','task_id'))
    assert receipt['required_delivery_ids']==[d['id'] for d in receipt['execution_deliveries']]


@pytest.mark.parametrize('case', ['auto', 'ttest', 'mannwhitneyu', 'chi2', 'paired', 'one_pair', 'degenerate'])
def test_normal_app_ab_actual_upload_formal_method_plan_and_persisted_inference(http_engine, case):
    import hashlib
    import pandas as pd
    from tests.support.native_method_cases import _ab_frame
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    _, cfg = http_engine
    method = case if case in {'auto', 'ttest', 'mannwhitneyu', 'chi2'} else 'ttest'
    frame = _ab_frame(case)
    if case in {'auto', 'ttest', 'mannwhitneyu'}:
        frame = _ab_frame()
    if case == 'chi2':
        frame = pd.DataFrame({'group': ['A'] * 10 + ['B'] * 10, 'amount': [0] * 8 + [1] * 2 + [0] * 2 + [1] * 8})
    content = f'分析上传数据，将其命名为experiment；用{method}报告amount两组差值及p值，按实际配对设计保留未知。'
    scope = {'datasets': ['experiment'], 'metrics': ['amount']}
    params = {'ab_method': method}
    specs = [{'kind': 'measurement', 'scope': dict(scope, quantity='value', parameters=dict(params, ab_output='p_value'))}]
    specs.append({'kind': 'table', 'scope': dict(scope, parameters=dict(params, ab_output='contingency'))} if case == 'chi2' else {'kind': 'measurement', 'scope': dict(scope, quantity='difference', parameters=dict(params, ab_output='difference'))})
    args = {'name': 'experiment', 'group_col': 'group', 'metric_col': 'amount', 'method': method}
    if case in {'paired', 'one_pair'}:
        args['unit_col'] = 'unit'
    script = _NativeProductModel(content, 'experiment', 'ab_test', args, specs, expected_result_available=case not in {'one_pair', 'degenerate'})
    manager = AgentManager(client_factory=lambda **kw: script, auxiliary_client_factory=lambda: script)
    app = app_with_manager(manager)
    data = frame.to_csv(index=False).encode('utf-8')
    sid = 's3_ab_' + case
    with app.test_client() as http:
        ticket = upload_csv(http, data, 'experiment.csv')
        assert ticket['filename'] == 'experiment.csv' and ticket['sha256'] == 'sha256:' + hashlib.sha256(data).hexdigest()
        script.ticket = ticket
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        assert response.status_code == 200
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)['messages'][-1]
    answer = read_answer(sid, saved['answer_ref'])
    assert answer['body'] == saved['content'] == ends[0]['reply_content']
    status = 'partial' if case in {'one_pair', 'degenerate'} else 'answered'
    assert answer['requirement_outcomes'][0]['status'] == status
    req = answer['source_snapshot']['requirements'][0]
    claims = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    pvalue = next((c for c in claims if c['basis_refs'][0]['result_path'] == ['test', 'p_value']))
    assert pvalue['unit'] == '无量纲'
    if status == 'partial':
        assert pvalue['value'] is None and '未知' in answer['body']
    elif case == 'chi2':
        assert pvalue['value'] == 0.025347
    elif case == 'mannwhitneyu':
        assert pvalue['value'] == 0.1
    elif case == 'paired':
        assert pvalue['value'] == 0.12169
    else:
        assert pvalue['value'] == 0.021312
    if case != 'chi2':
        effect = next((c for c in claims if c['basis_refs'][0]['result_path'] == ['difference', 'absolute']))
        assert effect['value'] == (1 if status == 'partial' else 3)
    assert [name for name in script.calls if name != 'tool_search'] == ['start_analysis', 'ab_test']
    receipt = next((r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name'] == 'ab_test'))
    dispatch, _ = verified_dispatch_original(manager.get(sid), receipt)
    # The sealed dispatch reference lives on the receipt; the binding itself is its content.
    assert receipt['execution_binding_ref']
    assert all((k not in receipt for k in ('plan_id', 'plan_sha256', 'step_id', 'task_id')))
    assert receipt['required_delivery_ids'] == [d['id'] for d in receipt['execution_deliveries']]
    assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))


@pytest.mark.parametrize('case', ['regular', 'constant', 'two', 'single', 'missing', 'nonfinite'])
def test_normal_app_distribution_actual_values_unknown_inference_sse_save_refresh_export(http_engine, case):
    import hashlib
    from copy import deepcopy
    from tests.support.rendered_text import has_record, visible_text
    from data_agent.agent.context import use_agent_context
    import pandas as pd
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    _, cfg = http_engine
    args = {'name': 'experiment', 'columns': 'amount'}
    content = '处理上传数据，将其命名为experiment；交付amount均值和完整分布统计，保留未知推断与排除范围。'
    scope = {'datasets': ['experiment'], 'metrics': ['amount']}
    specs = [{'kind': 'measurement', 'scope': dict(scope, quantity='mean')}, {'kind': 'table', 'scope': scope}]
    model = _NativeProductModel(content, 'experiment', 'distribution_analysis', deepcopy(args), deepcopy(specs), expected_result_available=case == 'regular', product_filters=[{'kind': 'claim', 'tool': 'distribution_analysis', 'dataset': 'experiment', 'product_kind': 'table'}, {'kind': 'claim', 'tool': 'distribution_analysis', 'dataset': 'experiment', 'statistic': 'mean', 'metric': 'amount'}])
    auxiliary = _NativeProductModel(content, 'experiment', 'distribution_analysis', deepcopy(args), deepcopy(specs), expected_result_available=case == 'regular', product_filters=[{'kind': 'claim', 'tool': 'distribution_analysis', 'dataset': 'experiment', 'product_kind': 'table'}, {'kind': 'claim', 'tool': 'distribution_analysis', 'dataset': 'experiment', 'statistic': 'mean', 'metric': 'amount'}])
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: auxiliary)
    app = app_with_manager(manager)
    sid = 's3_distribution_' + case
    values = {'regular': [1.0, 2.0, 3.0, 4.0], 'constant': [5.0, 5.0, 5.0], 'two': [1.0, 3.0], 'single': [7.0], 'missing': [None, None], 'nonfinite': [1.0, float('inf'), 3.0]}[case]
    frame = pd.DataFrame({'amount': pd.Series(values, dtype=float)})
    data = frame.to_csv(index=False).encode('utf-8')
    with app.test_client() as http:
        ticket = upload_csv(http, data, 'experiment.csv')
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(data).hexdigest()
        model.ticket = ticket
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        refreshed = http.get('/api/sessions/' + sid).get_json()
        exact_reply = next((m for m in reversed(refreshed['messages']) if m.get('answer_ref')))
        evidence_response = http.get('/api/sessions/' + sid + '/replies/' + exact_reply['reply_id'] + '/evidence')
        assert evidence_response.status_code == 200
        exact_evidence = evidence_response.get_json()
    saved = load_session(sid)['messages'][-1]
    answer = read_answer(sid, saved['answer_ref'])
    loop = manager.get(sid)
    assert model is not auxiliary and loop.client is model and (loop.auxiliary_llm_client is auxiliary)
    assert response.status_code == 200 and (not any((kind == 'error' for kind, value in events)))
    assert answer['audit_status'] == 'reviewed' and saved['answer_ref']['answer_id'] == answer['answer_id']
    assert auxiliary.audit_requests and (not model.audit_requests)
    assert answer['body'] == saved['content'] == ends[0]['reply_content']
    assert answer['requirement_outcomes'][0]['status'] == ('answered' if case == 'regular' else 'partial'), answer
    req = answer['source_snapshot']['requirements'][0]
    claims = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    table = next((c for c in claims if c['basis_refs'][0]['result_path'] == ['amount']))
    mean = next((c for c in claims if c['basis_refs'][0]['result_path'] == ['amount', 'mean']))
    expected = {'regular': 2.5, 'constant': 5.0, 'two': 2.0, 'single': 7.0, 'missing': None, 'nonfinite': 2.0}[case]
    assert table['value']['mean'] == mean['value'] == expected
    assert table['value']['quantile_interpolation'] == 'linear'
    assert [table['value']['quantiles'][k] for k in ['min', '25%', '50%', '75%', 'max']] == {'regular': [1.0, 1.75, 2.5, 3.25, 4.0], 'constant': [5.0] * 5, 'two': [1.0, 1.5, 2.0, 2.5, 3.0], 'single': [7.0] * 5, 'missing': [None] * 5, 'nonfinite': [1.0, 1.5, 2.0, 2.5, 3.0]}[case]
    assert table['value']['observation']['excluded_nonfinite'] == (1 if case == 'nonfinite' else 0)
    assert bool(mean['target'].get('completion_gap')) == (case in {'missing', 'nonfinite'})
    assert bool(table['target'].get('completion_gap')) == (case != 'regular')
    quantile_keys = ['min', '25%', '50%', '75%', 'max']
    all_claims = answer['source_snapshot']['claims']
    scalar_quantiles = []
    for key in quantile_keys:
        scalar = next((c for c in all_claims if c['basis_refs'][0]['result_path'] == ['amount', 'quantiles', key]))
        assert scalar['value'] == table['value']['quantiles'][key]
        assert scalar['target']['statistic'] == key and scalar['target']['deliverable']
        assert bool(scalar['target'].get('completion_gap')) == (case in {'missing', 'nonfinite'})
        scalar_quantiles.append(scalar)
    five_expected = {'regular': [1.0, 1.75, 2.5, 3.25, 4.0], 'constant': [5.0] * 5, 'two': [1.0, 1.5, 2.0, 2.5, 3.0], 'single': [7.0] * 5, 'missing': [None] * 5, 'nonfinite': [1.0, 1.5, 2.0, 2.5, 3.0]}[case]
    assert [c['value'] for c in scalar_quantiles] == five_expected
    assert has_record(answer['body'], dict(zip(['最小值', '25%分位数', '中位数', '75%分位数', '最大值'], five_expected)))
    statistics = {'regular': (4, 1.118, 0.0, -1.36), 'constant': (3, 0.0, None, None), 'two': (2, 1.0, 0.0, -2.0), 'single': (1, 0.0, None, None), 'missing': (0, None, None, None), 'nonfinite': (2, 1.0, 0.0, -2.0)}[case]
    assert has_record(answer['body'], {'有效观测数': statistics[0], '均值': expected, '总体标准差': statistics[1], '偏度': statistics[2], '峰度': statistics[3]})
    if case != 'regular':
        assert table['value']['normality_test']['p_value'] is None and '未知' in answer['body']
    else:
        assert table['value']['normality_test']['conclusion'] == 'not_rejected'
    assert '不能证明正态' in answer['body']
    assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))
    assert any((m.get('answer_ref') == saved['answer_ref'] and m['content'] == answer['body'] for m in refreshed['messages']))
    assert exact_evidence['body'] == answer['body'] and exact_evidence['answer_id'] == answer['answer_id']
    assert evidence_response.headers['X-Accepted-Answer-SHA256'] == saved['answer_ref']['sha256']
    receipt = next((r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name'] == 'distribution_analysis'))
    dispatch, _ = verified_dispatch_original(manager.get(sid), receipt)
    # The sealed dispatch reference lives on the receipt; the binding itself is its content.
    assert receipt['execution_binding_ref']
    assert all((k not in receipt for k in ('plan_id', 'plan_sha256', 'step_id', 'task_id')))
    assert receipt['required_delivery_ids'] == [d['id'] for d in receipt['execution_deliveries']]
    assert 'quantile_interpolation' not in answer['body'] and '"normality_test"' not in answer['body']
    assert '总体标准差' in answer['body'] and '75%分位数' in answer['body'] and ('非有限值排除数' in answer['body'])
    from tests.support.rendered_text import table_rows
    assert table_rows(exact_evidence['body']) and 'Shapiro–Wilk' in visible_text(exact_evidence['body'])
    assert ('未拒绝正态性' if case == 'regular' else '未知') in answer['body']
    if case == 'regular':
        assert '0.9718770585603881' in answer['body']
    if case == 'nonfinite':
        assert '原范围' in answer['body']
