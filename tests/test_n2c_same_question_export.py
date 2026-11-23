"""Same-question compute-and-export: the report must carry the computed total.

The original wording asks for one measurement and one export in the same
request. The export directive is a separate action, never a range limit on the
measurement, so the saved report keeps the actual total.
"""
from tests.support.publication_runtime import declare_review_original
import pytest
import re

from tests.test_native_business_contracts import seed, run
from tests.test_trusted_publication_semantics import engine  # noqa: F401

QUESTION = '报告orders的amount原合计，并导出本次已保存报告。'


def test_same_question_total_is_not_narrowed_by_the_export_clause(engine):
    loop, cfg = engine
    seed(loop)
    model, result = run(loop, QUESTION, [
        ('start_analysis', {'datasets':['orders'],'obligations':[{'kind':'measurement',
            'scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}]}),
        ('describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']}),
        ('export_conversation', {'title': 'orders 原合计', 'format': 'markdown',
                                 'include_charts': False, 'reply_target': 'current_answer'}),
    ], partial=True)
    assert '180' in str(getattr(result, 'content', '')), getattr(result, 'content', '')
    from data_agent.agent.publication.accepted_answers import read_answer
    reference = loop.context.analysis_state.accepted_answers[-1]
    answer = read_answer(loop.session_id, reference)
    assert '180' in answer['body'], answer['body']
    # The export directive never becomes a measurement range limit.
    obligations=[origin['delivery'] for root in loop.context.analysis_state.answer_requirements
        for origin in root.get('request_obligations',())]
    assert any(delivery['scope']=={'datasets':['orders'],'metrics':['amount'],'quantity':'sum'} for delivery in obligations)
    assert all(not delivery['scope'].get('parameters') for delivery in obligations)
    assert model is not None and cfg is not None


@pytest.mark.parametrize('fmt', ['markdown', 'html'])
@pytest.mark.parametrize('position', ['before', 'after'])
def test_export_span_preserves_date_limit_and_downloads_the_saved_ten(engine, fmt, position):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.operation_effects import resolve_operation_effect
    loop, cfg = engine
    seed(loop)
    limit = '只统计 2026-09-01 当天的记录'
    export = '并导出本次已保存报告'
    question = '报告orders的amount原合计，' + ('，'.join([limit, export] if position == 'before' else [export, limit])) + '。'
    actions = [
        ('start_analysis', {'datasets':['orders'],'obligations':[{'kind':'measurement','scope':{
            'datasets':['orders'],'metrics':['amount'],'quantity':'sum','parameters':{
                'start_date':'2026-09-01','end_date':'2026-09-01','filters':{'date_column':'day'}}}}]}),
        ('transform_data', {'name': 'orders', 'operation': 'filter',
            'condition': "day >= '2026-09-01' and day <= '2026-09-01'", 'save_as': 'day_one'}),
        ('describe_dataset', {'name': 'day_one', 'record_count': False, 'sum_columns': ['amount']}),
        ('export_conversation', {'title': '当天合计', 'format': fmt, 'include_charts': False,
                                 'reply_target': 'current_answer'}),
    ]
    from tests.test_native_business_contracts import PublicModel
    author = PublicModel(actions, batch_actions=True)
    author.content = question
    author.coalesce_tools = {name for name, _ in actions}
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop,original=question)
    result = loop.run_turn_structured(question)
    state = loop.context.analysis_state
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    from tests.support.publication_runtime import published_refs
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    sums = [c for c in shown if c.get('target', {}).get('statistic') == 'sum']
    assert sums and {c['value'] for c in sums} == {10}, (result, answer)
    assert not any(c['value'] == 180 for c in sums)
    effects = [effect for r in state.tool_receipts if r['tool_name'] == 'export_conversation'
               if (effect := resolve_operation_effect(session_id=loop.session_id, receipt_id=r['id']))]
    effect, = effects
    assert effect['details']['source_reply']['answer_ref'] == state.accepted_answers[-1]
    raw = (cfg.sessions_resolved.parent / effect['object']['name']).read_text('utf-8')
    assert re.search(r'(?<!\w)10(?!\w)', raw)
    assert not re.search(r'(?<!\w)180(?:\.0)?(?!\w)', raw)


@pytest.mark.parametrize('suffix', [
    '并导出本次已保存报告，只统计 2026-09-01 当天的记录',
    '不要导出，只统计 2026-09-01 当天的记录',
    '并导出本次已保存报告，只统计 2026-09-01 当天的记录，只保留已支付记录',
    '并导出本次已保存报告，另计算cost合计',
])
def test_unbound_action_or_additional_limits_never_erase_the_suffix(suffix):
    from data_agent.agent.request_requirements import _literal_measurement
    measure = _literal_measurement('amount原合计，' + suffix)
    assert measure['restriction'] == suffix


def test_explanation_does_not_discard_later_scope_or_another_measurement():
    from data_agent.agent.request_requirements import _verify_source_measurements
    text = '报告orders的amount原合计，说明单位未知，只统计 2026-09-01 当天的记录。'
    measure, = _verify_source_measurements(text, 'orders', False, dataset='orders')
    assert '只统计 2026-09-01' in measure['restriction'] and not measure.get('day')


def test_complete_trailing_explanation_preserves_plain_measurement():
    from data_agent.agent.request_requirements import _literal_measurement, _verify_source_measurements
    assert _literal_measurement('记录数并说明解释和限制') == {'quantity':'rows','metrics':[]}
    assert _literal_measurement('amount原合计，并说明仍未核验的口径') == {'quantity':'sum','metrics':['amount']}
    assert _verify_source_measurements('报告orders的和平金额合计', 'orders', False, dataset='orders') == [
        {'quantity':'sum','metrics':['和平金额']}]


@pytest.mark.parametrize('operand,quantities', [
    ('记录数', ['rows']),
    ('amount合计和记录数', ['sum', 'rows']),
    ('amount合计及记录数', ['sum', 'rows']),
])
def test_explanation_conjunction_is_not_a_new_calculation(operand, quantities):
    from data_agent.agent.request_requirements import _verify_source_measurements
    measures = _verify_source_measurements(
        '报告orders的' + operand + '并说明解释和限制', 'orders.csv', False, dataset='orders')
    assert [m['quantity'] for m in measures] == quantities
    assert all(not m.get('restriction') and not m.get('unresolved_operand') for m in measures)


def test_joint_measurement_with_explanation_keeps_the_real_local_first_answer(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import published_refs
    loop, _ = engine
    seed(loop)
    model, _ = run(loop, '报告orders的amount合计和记录数并说明解释和限制', [
        ('start_analysis', {'datasets': ['orders']}),
        ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']}),
    ])
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    assert {c['value'] for c in shown if c['target'].get('statistic') == 'sum'} == {180}
    assert {c['value'] for c in shown if c['target'].get('statistic') == 'rows'} == {12}
    assert not model.authorization_requests and len(model.audit_requests) == 1
    assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])


@pytest.mark.parametrize('quotes', [('`', '`'), ('“', '”'), ('"', '"')])
def test_quoted_measurement_field_cannot_authorize_its_parts(engine, quotes):
    import pandas as pd
    from data_agent.agent.request_requirements import _verify_source_measurements
    loop, _ = engine
    frame = pd.DataFrame({'A': [1., 2.], 'B': [3., 4.], 'A合计和B': [5., 6.]})
    from tests.support.publication_inputs import persist_original_data
    persist_original_data(loop,'orders',frame)
    quote = '报告orders的' + quotes[0] + 'A合计和B' + quotes[1] + '合计'
    measures = _verify_source_measurements(quote, 'orders.csv', False, dataset='orders')
    assert measures == [{'quantity': 'sum', 'metrics': ['A合计和B']}]
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.tools.registry import registry
    domain=registry.get('describe_dataset').execution_domain
    scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':[domain],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in ['orders']],
        'operations':[domain],
        'parameter_limits':[{'tool':'describe_dataset','parameter':'sum_columns','values':[['A合计和B']]}],
        'method_limits':[{'operation':domain,'methods':['describe_dataset']}],
        'files':[],
        'answer_refs':[],
        'output_limits':[]}
    native_operation_request(loop,quote,['describe_dataset'])
    authorize_existing_request(loop,permitted=('describe_dataset',),business_scope=scope)
    for column in frame.columns:
        rid,result=native_tool_receipt(loop,'registry','describe_dataset',
            {'name':'orders','record_count':False,'sum_columns':[column]})
        assert bool(rid)==(column=='A合计和B'),result
        if column=='A合计和B':assert next(r for r in result['field_statistics'] if r['name']==column)['stats']['sum']==11
        else:assert result['error_type']=='execution_not_authorized'
    both = _verify_source_measurements(
        quote + '和' + quotes[0] + 'A' + quotes[1] + '合计', 'orders.csv', False, dataset='orders')
    assert [m['metrics'] for m in both] == [['A合计和B'], ['A']]
    expanded=quote+'和'+quotes[0]+'A'+quotes[1]+'合计'
    native_operation_request(loop,expanded,['describe_dataset'])
    scope['parameter_limits'][0]['values']=[['A合计和B'],['A']]
    authorize_existing_request(loop,permitted=('describe_dataset',),business_scope=scope)
    for column in ['A','B']:
        rid,result=native_tool_receipt(loop,'registry','describe_dataset',
            {'name':'orders','record_count':False,'sum_columns':[column]})
        assert bool(rid)==(column=='A'),result
    unclosed, = _verify_source_measurements(
        '报告orders的' + quotes[0] + 'A合计和B合计', 'orders.csv', False, dataset='orders')
    assert unclosed['quantity'] is None and unclosed['unresolved_operand'].startswith(quotes[0])


@pytest.mark.parametrize('quotes', [('`', '`'), ('“', '”'), ('"', '"')])
def test_quoted_measurement_keeps_the_real_column_in_the_saved_answer(engine, tmp_path, quotes):
    import pandas as pd
    from tests.support.publication_runtime import _NativeProductModel, published_refs
    from tests.support.slice3_publication import _joint_http_answer
    question = '加载附件将其命名为orders；报告orders的' + quotes[0] + 'A合计和B' + quotes[1] + '合计。'
    model = _NativeProductModel(question, 'orders', 'describe_dataset',
        {'name': 'orders', 'record_count': False, 'sum_columns': ['A合计和B']}, [])
    loop, answer = _joint_http_answer(engine, tmp_path, model, ['orders'],
        [pd.DataFrame({'A': [1., 2.], 'B': [3., 4.], 'A合计和B': [5., 6.]})], 'literal_column')
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    sums = [c for c in shown if c['target'].get('statistic') == 'sum']
    assert [(c['target']['metric'], c['value']) for c in sums] == [('A合计和B', 11)]
    assert len(model.audit_requests) == 1 and not model.authorization_requests


@pytest.mark.parametrize('suffix', [
    '，只统计2026-09-01',
    '，只统计2026-09-01，只保留已支付记录',
    '只统计2026-09-01',
])
def test_joint_measurement_limit_never_grants_an_unbounded_sibling(engine, suffix):
    from data_agent.agent.request_requirements import _verify_source_measurements, _restricted, analysis_obligation_sources
    loop, _ = engine
    seed(loop)
    identity = loop.context.workspace._publication_data_identity('orders')
    measures = _verify_source_measurements(
        '报告orders的amount合计和记录数' + suffix, 'orders.csv', False, dataset='orders')
    assert measures and all(_restricted(m) for m in measures)
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    original='报告orders的amount合计和记录数'+suffix
    root=native_operation_request(loop,original,['describe_dataset'])
    assert analysis_obligation_sources(root)=={'orders':identity}
    before=list(loop.context.analysis_state.tool_receipts)
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',
        {'name':'orders','record_count':False,'sum_columns':['amount']})
    assert not rid and result['error_type']=='execution_not_authorized',result
    assert loop.context.analysis_state.tool_receipts==before
    if suffix == '，只统计2026-09-01':
        assert [m['quantity'] for m in measures] == ['sum', 'rows']
        assert all(m['day'] == '2026-09-01' for m in measures)
    elif '已支付' in suffix:
        assert all(not m.get('day') for m in measures)
    else:
        assert measures[0]['unresolved_operand'].endswith(suffix)


@pytest.mark.parametrize('filtered', [False, True])
@pytest.mark.parametrize('fmt', ['markdown', 'html'])
def test_joint_day_measurements_use_one_real_scope_for_save_and_export(engine, tmp_path, filtered, fmt):
    import json
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.operation_effects import resolve_operation_effect
    from tests.support.publication_runtime import published_refs
    from tests.test_native_business_contracts import PublicModel
    loop, cfg = engine
    seed(loop)
    export = '并导出本次已保存报告'
    question = '报告orders的amount合计和记录数，只统计2026-09-01，' + export + '。'
    actions = [('start_analysis', {'datasets': ['orders'], 'report_export_text': export})]
    if filtered:
        actions.append(('transform_data', {'name': 'orders', 'operation': 'filter',
            'condition': "day >= '2026-09-01' and day <= '2026-09-01'", 'save_as': 'day_one'}))
    actions.extend([
        ('describe_dataset', {'name': 'day_one' if filtered else 'orders',
                              'record_count': True, 'sum_columns': ['amount']}),
        ('export_conversation', {'title': '当天合计与记录数', 'format': fmt,
                                 'include_charts': False, 'reply_target': 'current_answer'}),
    ])
    model = PublicModel(actions, batch_actions=True)
    model.content = question
    model.coalesce_tools = {name for name, _ in actions}
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop,original=question)
    result = loop.run_turn_structured(question)
    state = loop.context.analysis_state
    answers = [read_answer(loop.session_id, ref) for ref in state.accepted_answers]
    (tmp_path/'joint-day-scope.json').write_text(json.dumps(dict(
        question=question,filtered=filtered,answers=answers,calls=model.calls,
        receipts=state.tool_receipts,result=result.content,Provider=0),ensure_ascii=False),encoding='utf-8')
    if not filtered:
        assert not any(r['tool_name'] == 'describe_dataset' for r in state.tool_receipts)
        assert not any(c['value'] == 180 for aa in answers for c in aa['source_snapshot']['claims'])
        return
    answer, = answers
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    assert {c['value'] for c in shown if c['target'].get('statistic') == 'sum'} == {10}
    assert {c['value'] for c in shown if c['target'].get('statistic') == 'rows'} == {1}
    assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])
    effect, = [effect for r in state.tool_receipts if r['tool_name'] == 'export_conversation'
        if (effect := resolve_operation_effect(session_id=loop.session_id, receipt_id=r['id']))]
    assert effect['details']['source_reply']['answer_ref'] == state.accepted_answers[-1]
    raw = (cfg.sessions_resolved.parent/effect['object']['name']).read_text(encoding='utf-8')
    assert re.search(r'(?<!\w)10(?!\w)', raw) and not re.search(r'(?<!\w)180(?:\.0)?(?!\w)', raw)
