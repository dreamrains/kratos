"""Recorded real sessions replayed through the normal entry: S1b, S2 and Flash.

Each replay feeds the sealed SDK responses of a real session back through the
real upload/chat route. Upload tickets and receipt detail paths are rebound to
this run and kept as an identity map; expectations are stated as "must appear /
must not appear" plus independent numeric oracles.
"""
import json
import re
from pathlib import Path

import pytest

from data_agent.agent.execution_control import BudgetExceeded
from tests.support.stage_a_replays import (FLASH_FILE, FLASH_SHA, archived_author, flash_chunks, flash_question,
                                          flash_rebind, recorded, recorded_flash, s2_source, s2_verdict)
from tests.test_shared_contract_normal_chains import engine  # noqa: F401
from tests.support import turn_script as ts

S2_SID = 'stage_a_s2_full'


def test_s2_archived_draft_publishes_with_the_recorded_corrections(engine, monkeypatch):
    source, attachment = s2_source()
    archive = json.loads(ts.original('answer_d7357a8719c73dc4975221c6.json'))
    candidate = json.loads(ts.original('candidate_31c68b08d3eee2359cb482fc.json'))
    script = ts.Script([*recorded(source, upto=9)])
    script.steps += [ts.Draft(archived_author(script, S2_SID, archive, candidate)), ts.Review(s2_verdict)]
    turn = ts.run(script, S2_SID, source['question'], Path(attachment['path']),
                  monkeypatch=monkeypatch, expected_sha=attachment['sha256'])
    assert script.requests == ['main'] * 10 + ['review'] and turn.status == 'completed'
    assert not any(row.get('reference_issue') for row in script.reviews[0]['parts'].values())
    body = turn.body
    # The corrected conclusion, the three exact fitted numbers and the method notes.
    assert all(text in body for text in ('在所比三族中幂律拟合最好', '0.0162070487', '0.10520436',
                                        '源数据未声明零值语义', '按日新增人数加权', '使用限制',
                                        '拟合口径', '延伸建议', '不能外推'))
    assert re.search(r'幂律第 1 天拟合值为 0\.184232723806052[45]', body)
    assert '最大绝对残差为 62' not in body and turn.saved[0]['content'] == body
    formal = turn.formal()
    assert [row['status'] for row in formal['requirement_outcomes']] == ['answered']
    assert sum(row['kind'] == 'text' and row['disposition'] == 'accepted' for row in formal['render_trace']) == 13


def assert_weighted_retention(body, oracle):
    """Independent oracle: each day's weighted retention with its cohort count and weight."""
    expected = {name[1:] + '天后': float(value) for name, value in oracle['weighted'].items()}
    rows = {row[0].strip(): row[1:] for row in
            (line.strip('|').split('|') for line in body.splitlines() if line.startswith('| '))
            if row[0].strip() in expected}
    assert rows.keys() == expected.keys()
    for name, value in expected.items():
        measures = rows[name]
        assert int(measures[3]) == oracle['cohorts'] and float(measures[4]) == oracle['weight']
        assert float(measures[-1]) == pytest.approx(value, rel=1e-10)


def test_s2_mixed_curve_is_opt_in_and_uses_the_same_actual_weighted_points(engine, monkeypatch):
    source, attachment = s2_source()
    arguments = {'name': '游戏B留存', 'series_columns': '1天后,2天后,3天后,4天后,5天后,6天后,7天后,14天后,21天后,30天后',
                 'weight_col': '日新增', 'zero_values': 'exclude', 'value_scale': 'fraction', 'compare_weights': True,
                 'families': ['exponential', 'power_exponential'], 'scenario_points': [45]}

    def draft(view):
        from tests.support.component_drafts import model_product_slots
        return '\n\n'.join(f'[[product:{slot}]]' for slot, row in model_product_slots(view).items()
            if row.get('target', {}).get('tool') == 'curve_fitting'
            and row['target'].get('business_product', {}).get('parameters', {}).get('curve_families') == arguments['families']
            and row['target']['business_product']['kind'] in {'series', 'scenario'})

    script = ts.Script([*recorded(source, upto=9), ts.Tool('curve_fitting', arguments), ts.Draft(draft), ts.Review(ts.accept_all)])
    question = source['question'] + '\n比较部分只用指数与幂律×指数，另给 x=45 的未验证情景。'
    turn = ts.run(script, 's2_explicit_family', question, Path(attachment['path']), monkeypatch=monkeypatch,
                  expected_sha=attachment['sha256'])
    assert turn.status == 'completed', turn.body
    rows = [row for row in turn.formal()['source_snapshot']['claims'] if row['target'].get('tool') == 'curve_fitting']
    def outputs(path):
        return {bool(row['target']['parameters'].get('families')): row['value'] for row in rows
                if row['basis_refs'][0]['result_path'] == [path]}

    curves = outputs('fits')
    assert {row['family'] for row in curves[False]} == {'power', 'exponential', 'logarithmic'}
    assert {row['family'] for row in curves[True]} == set(arguments['families'])
    assert outputs('points')[False] == outputs('points')[True]
    mixed, = [row for row in curves[True] if row['family'] == 'power_exponential']
    assert mixed['r_squared'] == pytest.approx(0.9997, abs=0.001)
    assert mixed['formula'] == 'y = a*x^b*exp(c*x)'
    assert all(row['validation'] == 'none' and row['status'] == 'unvalidated' for row in outputs('scenarios')[True])
    assert 'power\\_exponential' in turn.body and '未验证参数情景' in turn.body
    assert turn.saved[0]['content'] == turn.body


WINDOW_FIT = {'name': '游戏B留存_0701_0801', 'series_columns': '1天后,7天后,14天后,21天后,30天后',
              'weight_col': '日新增', 'zero_values': 'keep', 'value_scale': 'fraction'}
GAP = '各阶段降幅对比和趋势解读尚未完成，推广渠道判断和能区分解释的下一步也尚未交付。'
PRIVATE = '某个渠道造成全部下降。'
UNMARKED = '后续可以单独调查渠道的投放结构。'
DATASET = '游戏B留存_0701_0801'


def fit_steps():
    return [ts.Tool('tool_search', {'keyword': 'curve_fitting'}),
            ts.Tool('curve_fitting', dict(WINDOW_FIT)),
            ts.Tool('describe_dataset', {'name': DATASET, 'record_count': True, 'sum_columns': ['日新增']})]


def fit_draft(paragraphs):
    def draft(view):
        from tests.support.component_drafts import model_product_slots as slots
        fields = view['claim_fields']
        scopes = view['catalog_context']['scopes']
        datasets = {row[fields.index('id')]: scopes[row[fields.index('scope_ref')]].get('dataset') for row in view['claims']}
        products = []
        for slot, row in slots(view).items():
            target, kind = row.get('target', {}), row.get('target', {}).get('business_product', {}).get('kind')
            if datasets.get(row['ref']) != DATASET:
                continue
            if (target.get('tool') == 'curve_fitting' and kind == 'series'
                    or target.get('tool') == 'transform_data' and kind == 'measurement'
                    or target.get('tool') == 'describe_dataset'
                    and (target.get('statistic') == 'rows' or target.get('statistic') == 'sum' and target.get('metric') == '日新增')):
                products.append('[[product:' + slot + ']]')
        assert products
        return '\n\n'.join([*products, *paragraphs])
    return ts.Draft(draft)


@pytest.mark.parametrize('reviewed', [False, True], ids=['before_review', 'reviewed'])
def test_flash_native_fit_stop_keeps_declared_results_and_reviewed_named_gap(
        engine, monkeypatch, reviewed):
    from data_agent.tools import curve_fitting
    _, cfg = engine
    oracle = json.loads(ts.original('flash/oracle.json'))
    fitted, fit = [], curve_fitting._fit
    monkeypatch.setattr(curve_fitting, '_fit', lambda x, y, family: fitted.append(family) or fit(x, y, family))
    steps = [*recorded_flash(4), *fit_steps()]
    stop = None
    if reviewed:
        def decide(part, view):
            if part['kind'] == 'request':
                return {'disposition': 'gap', 'reason': '内部审核诊断：' + GAP + '下降是渠道造成的。'}
            if part.get('text') == PRIVATE:
                return {'disposition': 'gap', 'reason': '这段归因没有证据。'}
            if GAP in part.get('text', ''):
                return {'disposition': 'accept', 'segment_sources_only': True, 'stop_gap': True}
            return {'disposition': 'accept'}
        steps += [fit_draft([PRIVATE, UNMARKED, GAP]), ts.Review(decide)]
        stop = ts.Stop('review')
    else:
        steps += [ts.Fail(BudgetExceeded('受控派发窗口结束', code='elapsed_time'))]
    script = ts.Script(steps, stop=stop)
    turn = ts.run(script, 'stage_a_native_stop', flash_question(), FLASH_FILE, monkeypatch=monkeypatch,
                  expected_sha=oracle['input_sha256'])
    assert turn.status == 'completed' and turn.end['run_state']['execution_stopped'] is True
    assert sorted(fitted) == ['exponential', 'logarithmic', 'power']
    assert all('catalogue' not in view and 'catalogue_fields' not in view for view in script.views)
    first_curve = next(message for messages in script.tool_messages for message in messages if '"aggregation":"weighted_mean"' in message)
    observations, _ = json.JSONDecoder().raw_decode(first_curve.split('\n', 1)[1])
    assert observations['source_rows'] == oracle['cohorts'] and observations['weight_column'] == '日新增'
    assert observations['zero_values'] == 'keep'
    dates = observations['observation_window']['columns']['日期']
    assert dates['min'].startswith('2020-07-01') and dates['max'].startswith('2020-08-01')
    assert {int(point['x']) for point in observations['points']} == {1, 7, 14, 21, 30}
    for point in observations['points']:
        assert point['n_observed'] == oracle['cohorts'] and point['weight_sum'] == oracle['weight']
        assert point['y'] == pytest.approx(float(oracle['weighted'][f"D{int(point['x'])}"]), rel=1e-10)
    count = [index for index, (kind, row) in enumerate(turn.events)
             if kind == 'tool_call' and row['name'] == 'describe_dataset'][-1]
    # Nothing is dispatched after the window count, whichever way the turn ends.
    assert not any(kind == 'tool_call' for kind, _ in turn.events[count + 1:])
    body = turn.body
    assert '部分完成' in body and '730657' in body and re.search(r'\|\s*32\s*\|', body)
    assert '2020-07-01' in body and '2020-08-01' in body
    assert '日活跃' not in body and 'missing\\_count' not in body
    assert body.count('实际方法') == 1 and '人数权重字段' in body
    assert_weighted_retention(body, oracle)
    # Swapping two rows must break the oracle: the check is not vacuous.
    swapped = body.replace('| 7天后 |', '| misplaced |').replace('| 30天后 |', '| 7天后 |')
    with pytest.raises(AssertionError):
        assert_weighted_retention(swapped.replace('| misplaced |', '| 30天后 |'), oracle)
    assert turn.saved[0]['content'] == body
    visible = turn.public_text()
    assert (GAP in visible) is reviewed
    for text in (PRIVATE, UNMARKED, '下降是渠道造成的', 'stop_gap'):
        assert text not in visible
    formal = turn.formal()
    assert [item['status'] for item in formal['requirement_outcomes']] == ['partial'] and formal['body'] == body
    gaps = [row for row in formal['render_trace'] if row.get('stop_gap') is True]
    assert len(gaps) == int(reviewed)
    if reviewed:
        assert script.requests[-2:] == ['main', 'review'] and len(script.reviews) == 1
        assert body[gaps[0]['start']:gaps[0]['end']] == GAP and gaps[0]['semantic_reviewed'] is True
        assert '原问其余交付范围尚未核定' not in body
    else:
        assert not script.reviews and '原问其余交付范围尚未核定' in body
    assert turn.repeat_stop() == body and len(turn.saved) == 1


def test_s1b_bad_reference_reaches_the_review_with_its_context_and_is_corrected(engine, monkeypatch):
    source = json.loads(ts.original('samples/project-S1b.json'))
    attachment, = source['files']
    independent = '原表有 71 笔订单。售价的币种和实收金额未知。不能证明任何活动或渠道的因果效果。'
    gap = '每日订单趋势图未生成，已保留按创建日期汇总的同口径表。'

    def daily(row):
        target = row.get('target', {})
        return (target.get('tool') == 'transform_data'
                and target.get('parameters', {}).get('save_as') == '每日订单趋势'
                and target.get('business_product', {}).get('parameters', {}).get('transform_output') == 'measurement_records')

    def chart_evidence(script, request, call_id, arguments):
        if 'evidence_ids' not in arguments:
            return None
        # tr_bc125ab9f5ea / measurement_records is the original resample's output;
        # the chart must cite the same product at its current reference.
        assert arguments['evidence_ids'] == 'c_2989d90a48aca0e2df4543c0'
        return {**arguments, 'evidence_ids': ts.product_ref(ts.publication_view(request), where=daily)}

    def draft(view):
        slot, = ts.product_slots(view, where=daily)
        return (independent + '\n仅在确认 [[value:unavailable]] 原币种后才可换算，否则不得下结论。'
                + '\n\n## 每日订单\n\n[[product:' + slot + ']]\n\n' + gap)

    def decide(part, view):
        if part.get('reference_issue'):
            return {'disposition': 'fix', 'fixed_text': independent}
        if part['kind'] == 'request':
            return {'disposition': 'gap', 'reason': gap}
        return {'disposition': 'accept'}

    last = source['llm_outputs'][-1]
    script = ts.Script([*recorded(source, upto=len(source['llm_outputs']) - 1),
                        ts.Calls(last['tool_calls'], last['content'] or '', rebind=chart_evidence),
                        ts.Draft(draft), ts.Review(decide)])
    turn = ts.run(script, 'stage_a_s1b', source['question'], Path(attachment['path']),
                  monkeypatch=monkeypatch, expected_sha=attachment['sha256'])
    assert script.requests == ['main'] * (len(source['llm_outputs']) + 1) + ['review'], script.requests
    # The wrong chart binding is a correctable call failure; the turn goes on.
    failure, = [row for kind, row in turn.events if kind == 'tool_issue' and row['name'] == 'create_chart']
    assert failure['code'] == 'chart_evidence_binding_mismatch'
    assert turn.status == 'completed'
    affected, = [part for part in script.reviews[0]['parts'].values() if part.get('reference_issue')]
    # The reviewer sees the whole paragraph around the unresolved reference.
    assert all(text in affected['text'] for text in ('仅在确认', '不得下结论', '【未解析引用】'))
    body = turn.body
    assert turn.saved[0]['content'] == body
    assert independent in body and gap in body
    assert '不得下结论' not in body and 'unavailable' not in body
    assert '2026-04-07' in body and '2026-05-06' in body
    assert any(row.get('field') is None and row['original'].get('evidence_ids') for row in script.rebindings)


@pytest.mark.parametrize('stop_after', [4, 8])
def test_flash_prefix_stops_with_host_verified_results_only(engine, monkeypatch, stop_after):
    _, cfg = engine
    script = ts.Script([*[ts.Chunks(chunks, rebind=flash_rebind) for chunks in flash_chunks(stop_after)],
                        ts.Fail(BudgetExceeded('受控派发窗口结束', code='elapsed_time'))])
    turn = ts.run(script, 'stage_a_flash', flash_question(), FLASH_FILE, monkeypatch=monkeypatch, expected_sha=FLASH_SHA)
    assert script.requests == ['main'] * (stop_after + 1) and turn.status == 'completed'
    program, = [index for index, (kind, row) in enumerate(turn.events) if kind == 'tool_call' and row['name'] == 'run_python']
    later = [row['name'] for kind, row in turn.events[program + 1:] if kind == 'tool_call']
    assert later == (['read_file'] * 3 + ['preview_data', 'record_evidence_record'] if stop_after == 8 else [])
    assert not any(kind == 'tool_issue' and row['name'] == 'read_file' for kind, row in turn.events)
    # The program's own output is verified against the sealed oracle ...
    state = json.loads((cfg.sessions_resolved / 'stage_a_flash' / 'analysis_state.json').read_bytes())
    receipt, = [row for row in state['tool_receipts'] if row['tool_name'] == 'run_python']
    actual = json.loads((cfg.sessions_resolved / 'stage_a_flash' / receipt['detail_ref']['path']).read_bytes())['result_data']
    assert actual['cohort_count'] == 32 and actual['weight_sum'] == 730657
    assert {key: actual[key] for key in ('w_d1', 'w_d7', 'w_d14', 'w_d21', 'w_d30')} == pytest.approx(
        {'w_d1': .157488, 'w_d7': .049069, 'w_d14': .029545, 'w_d21': .021554, 'w_d30': .015095}, abs=.0000005)
    # ... but none of it, nor the profiling statistics, enter the stopped answer.
    body = turn.body
    assert '部分完成' in body and '32 条' in body
    for text in ('730657', '15.7488%', '日活跃', 'missing\\_count', 'preview\\_limit'):
        assert text not in body
