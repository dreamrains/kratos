"""Stage A review correction: a mis-bound number is corrected only through explicit host handles."""
import json
import re
from pathlib import Path

import pytest

from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import expand_answer_references
from tests.support.stage_a_replays import recorded, s2_source
from tests.support import turn_script as ts
from tests.test_shared_contract_normal_chains import engine  # noqa: F401

SID = 'stage_a_s2_correction'
INDEPENDENT = '本次拟合只描述当前观测范围。'
MATURITY_CLAIM = '零值一定是未到期占位，不能按真实留存为零解释。'
MATURITY_LIMIT = '源数据未声明零值语义。拟合按排除零值的配置执行，成熟度仍需核实。'
WRONG_DAY_ONE = 0.1396348099534823  # the logarithmic family's day-1 value, written as "power law"
POWER_DAY_ONE = 0.1842327238060525


def draft_text(view):
    slot, ref = next((slot, row['ref']) for slot, row in model_product_slots(view).items()
                     if row.get('target', {}).get('business_product', {}).get('kind') == 'fit')
    refs = expand_answer_references(view)
    logarithmic = {key: row for key, row in refs.items()
                   if row.get('claim_id') == ref and row['kind'] == 'quantity'
                   and row.get('producer_role', {}).get('family') == 'logarithmic'}
    value, = [key for key, row in logarithmic.items() if row.get('value') == pytest.approx(WRONG_DAY_ONE, abs=1e-14, rel=0)]
    coefficient, = [key for key, row in logarithmic.items() if row['producer_role'].get('parameter') == 'a']
    # The archived author's mistake: three different facts all cite one day-1 value.
    return ('幂律在第 1 天的拟合值为 [[value:' + value + ']]。最大绝对残差为 [[value:' + value
            + ']]。指数族参数 a 为 [[value:' + coefficient + ']]。\n\n' + INDEPENDENT
            + '\n\n' + MATURITY_CLAIM + '\n\n[[product:' + slot + ']]')


def decide(correction):
    def verdict(part, view):
        text = part.get('text', '')
        if part['kind'] == 'request':
            return {'disposition': 'accept', 'reason': '保留原范围。'}
        if text == MATURITY_CLAIM:
            return {'disposition': 'fix', 'fixed_text': MATURITY_LIMIT}
        if not text.startswith('幂律在第 1 天'):
            return {'disposition': 'accept'}
        offered = part['correction_bindings']
        fitted, = [key for key, row in offered.items()
                   if row['role'].get('family') == 'power' and row['role']['kind'] == 'fit_prediction'
                   and float(row['literal']) == pytest.approx(POWER_DAY_ONE, abs=1e-14, rel=0)]
        maximum, = [key for key, row in offered.items()
                    if row['role'].get('family') == 'power' and row['role'].get('statistic') == 'max_abs_residual']
        exponent, = [key for key, row in offered.items()
                     if row['role'].get('family') == 'exponential' and row['role'].get('parameter') == 'a']
        if correction == 'equal_wrong_role':
            # The power family's parameter a shares the first 8 digits with its day-1 prediction.
            parameter, = [key for key, row in offered.items()
                          if row['role'].get('family') == 'power' and row['role'].get('parameter') == 'a']
            assert round(float(offered[parameter]['literal']), 8) == round(float(offered[fitted]['literal']), 8)
            fitted = parameter
        if correction == 'negative_residual':
            # The family's mean residual is negative and is a handle of its own, not "the residual, signed".
            mean, = [key for key, row in offered.items()
                     if row['role'].get('family') == 'power' and row['role'].get('statistic') == 'mean_residual']
            assert float(offered[mean]['literal']) < 0 < float(offered[maximum]['literal'])
            maximum = mean
        suffix = {'unknown_handle': '{{b99999}}', 'bare_number': str(POWER_DAY_ONE)}.get(correction, '{{' + fitted + '}}')
        return {'disposition': 'fix', 'fixed_text': (
            '幂律在第 1 天的拟合值为 ' + suffix + '。最大绝对残差为 {{' + maximum
            + '}}。指数族参数 a 为 {{' + exponent + '}}。')}
    return verdict


def relocated(script, request, answer):
    """The corrected sentence is submitted under a slot that is not part of this review."""
    view = ts.review_view(request)
    target, = [slot for slot, part in view['parts'].items() if part.get('text', '').startswith('幂律在第 1 天')]
    payload = json.loads(answer.choices[0].message.content)
    payload['decisions']['outside_current_review'] = payload['decisions'].pop(target)
    return ts._wire(False, body=json.dumps(payload, ensure_ascii=False))


def malformed(body, finish=None):
    return lambda script, request, answer: ts._wire(False, body=body, finish=finish)


CASES = {
    'explicit': lambda: ts.Review(decide('explicit')),
    'unknown_handle': lambda: ts.Review(decide('unknown_handle')),
    'bare_number': lambda: ts.Review(decide('bare_number')),
    'wrong_slot': lambda: ts.Review(decide('wrong_slot'), response=relocated),
    'equal_wrong_role': lambda: ts.Review(decide('equal_wrong_role')),
    'negative_residual': lambda: ts.Review(decide('negative_residual')),
    'not_json': lambda: ts.Review(decide('explicit'), response=malformed('[]')),
    'truncated': lambda: ts.Review(decide('explicit'),
                                   response=malformed('{"command":"submit_review","decisions":', finish='length')),
    'timeout': lambda: ts.Fail(TimeoutError('controlled timeout during the one review')),
}


@pytest.mark.parametrize('correction', list(CASES))
def test_a_mis_bound_number_is_corrected_only_through_explicit_host_handles(engine, monkeypatch, correction):
    source, attachment = s2_source()
    script = ts.Script([*recorded(source, upto=9), ts.Draft(draft_text), CASES[correction]()])
    turn = ts.run(script, SID, source['question'], Path(attachment['path']),
                  monkeypatch=monkeypatch, expected_sha=attachment['sha256'])
    assert script.requests == ['main'] * 10 + ['review'] and len(script.reviews) == 1
    part, = [part for part in script.reviews[0]['parts'].values() if part['text'].startswith('幂律在第 1 天')]
    # The candidate carries the wrong number, and the host offered the right one beside it.
    assert re.search(r'0\.13963480995\d*', part['text'])
    assert any(row['role'].get('family') == 'power'
               and float(row['literal']) == pytest.approx(POWER_DAY_ONE, abs=1e-14, rel=0)
               for row in part['correction_bindings'].values())
    assert turn.status == 'completed'
    body = turn.body
    assert turn.saved[0]['content'] == body
    # The uncorrected wrong sentence and the unreviewed claim never appear.
    assert '幂律在第 1 天的拟合值为 0.1396348099534823' not in body and MATURITY_CLAIM not in body
    match = re.search(r'幂律在第 1 天的拟合值为 ([0-9.]+)。', body)
    reviewed = correction in {'explicit', 'unknown_handle', 'bare_number', 'wrong_slot', 'equal_wrong_role',
                              'negative_residual'}
    # Every other part keeps its own verdict: an unusable review withholds all open text.
    assert (INDEPENDENT in body) is reviewed and (MATURITY_LIMIT in body) is reviewed
    if correction == 'explicit':
        assert match and float(match[1]) == pytest.approx(POWER_DAY_ONE, abs=1e-14, rel=0)
        assert '最大绝对残差为 0.0162070487。' in body and '指数族参数 a 为 0.10520436。' in body
    elif correction == 'equal_wrong_role':
        # An equal value under another role is a different handle, and is bound as that role.
        formal = turn.formal()
        corrected, = [row for row in formal['render_trace'] if row.get('host_bindings')]
        assert match and round(float(match[1]), 8) == .18423272
        prediction, = [row['path'] for row in part['correction_bindings'].values()
                       if row['role'].get('family') == 'power' and row['role'].get('kind') == 'fit_prediction'
                       and float(row['literal']) == pytest.approx(POWER_DAY_ONE, abs=1e-14, rel=0)]
        assert corrected['host_bindings'][0]['proof']['path'] != prediction
    elif correction == 'negative_residual':
        # A legal handle cited under a wrong label is bound as that handle: the host renders the
        # negative mean residual under "最大绝对残差". The host cannot tell the statement is wrong;
        # only the independent criterion can (the receipt's maximum is 0.0162070487, positive).
        assert match and float(match[1]) == pytest.approx(POWER_DAY_ONE, abs=1e-14, rel=0)
        assert '最大绝对残差为 -0.0008394568。' in body
        corrected, = [row for row in turn.formal()['render_trace'] if row.get('host_bindings')]
        bound, = [row for row in corrected['host_bindings']
                  if row['proof']['producer_role'].get('statistic') == 'mean_residual']
        assert bound['literal'] == '-0.0008394568' and bound['proof']['path'] == [0, 'mean_residual']
    else:
        assert match is None
