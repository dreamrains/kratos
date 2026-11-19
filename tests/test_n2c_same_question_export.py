"""Same-question compute-and-export: the report must carry the computed total.

The original wording asks for one measurement and one export in the same
request. The export directive is a separate action, never a range limit on the
measurement, so the saved report keeps the actual total.
"""
import pytest
import re

from tests.test_native_business_contracts import seed, run
from tests.test_trusted_publication_semantics import engine  # noqa: F401

QUESTION = '报告orders的amount原合计，并导出本次已保存报告。'


def test_same_question_total_is_not_narrowed_by_the_export_clause(engine):
    loop, cfg = engine
    seed(loop)
    model, result = run(loop, QUESTION, [
        ('start_analysis', {'datasets': ['orders'], 'report_export_text': '并导出本次已保存报告'}),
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
    bindings = [row.get('local_analysis_binding') or {}
                for row in loop.context.analysis_state.answer_requirements]
    measurements = [measure for binding in bindings
                    for source in binding.values() for measure in source.get('measurements', [])]
    assert measurements, bindings
    assert all('并导出' not in str(measure.get('restriction', '')) for measure in measurements), measurements
    assert any(measure.get('quantity') == 'sum' and measure.get('metrics') == ['amount']
               and not measure.get('restriction') for measure in measurements), measurements
    assert model is not None and cfg is not None


@pytest.mark.parametrize('fmt', ['markdown', 'html'])
@pytest.mark.parametrize('position', ['before', 'after'])
def test_export_span_preserves_date_limit_and_downloads_the_saved_ten(engine, fmt, position):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.native import resolve_operation_effect
    loop, cfg = engine
    seed(loop)
    limit = '只统计 2026-09-01 当天的记录'
    export = '并导出本次已保存报告'
    question = '报告orders的amount原合计，' + ('，'.join([limit, export] if position == 'before' else [export, limit])) + '。'
    actions = [
        ('start_analysis', {'datasets': ['orders'], 'report_export_text': export}),
        ('transform_data', {'name': 'orders', 'operation': 'filter',
            'condition': "day >= '2026-09-01' and day <= '2026-09-01'", 'save_as': 'day_one'}),
        ('describe_dataset', {'name': 'day_one', 'record_count': False, 'sum_columns': ['amount']}),
        ('export_conversation', {'title': '当天合计', 'format': fmt, 'include_charts': False,
                                 'reply_target': 'current_answer'}),
    ]
    from tests.test_native_business_contracts import PublicModel
    author = PublicModel(actions, batch_actions=True)
    author.bind_new_business = False
    author.content = question
    author.coalesce_tools = {name for name, _ in actions}
    loop.client = loop.auxiliary_llm_client = author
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
    from data_agent.agent.publication.requirements import _literal_measurement
    measure = _literal_measurement('amount原合计，' + suffix)
    assert measure['restriction'] == suffix


def test_explanation_does_not_discard_later_scope_or_another_measurement():
    from data_agent.agent.publication.requirements import _verify_source_measurements
    text = '报告orders的amount原合计，说明单位未知，只统计 2026-09-01 当天的记录。'
    measure, = _verify_source_measurements(text, 'orders', False, dataset='orders')
    assert '只统计 2026-09-01' in measure['restriction'] and not measure.get('day')


def test_complete_trailing_explanation_preserves_plain_measurement():
    from data_agent.agent.publication.requirements import _literal_measurement, _verify_source_measurements
    assert _literal_measurement('记录数并说明解释和限制') == {'quantity':'rows','metrics':[]}
    assert _literal_measurement('amount原合计，并说明仍未核验的口径') == {'quantity':'sum','metrics':['amount']}
    assert _verify_source_measurements('报告orders的和平金额合计', 'orders', False, dataset='orders') == [
        {'quantity':'sum','metrics':['和平金额']}]
