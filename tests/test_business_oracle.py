"""B.8: business verdicts come from the frozen contract, not from the host (Q35).

The HTTP matrix decided success by reading the host's own requirement_outcomes -
the system grading itself. These checks use the contract's pre-frozen numbers,
whose values come from the original CSV inputs and predate any run.
"""
import json
import pathlib

import pytest

from scripts.testing.business_oracle import (
    keeps_unit_unknown, no_unsupported_causal_grant, scenario_verdict, states_value)

CONTRACT = json.loads(pathlib.Path('scripts/testing/p08_real_matrix_contract.json')
                      .read_text(encoding='utf-8'))


def test_the_contract_carries_frozen_numbers_for_the_real_scenarios():
    """The oracle input is real data, not something invented here."""
    m06 = CONTRACT['scenario_inputs']['M06']['hard_oracles']
    joined = ' '.join(m06)
    assert '110-14-10=86' in joined, m06
    assert '120-14-10=96' in joined, m06
    m01 = ' '.join(CONTRACT['scenario_inputs']['M01']['hard_oracles'])
    assert '12 records' in m01 and '120' in m01, m01


def test_ep07_passes_only_with_the_frozen_net_and_unknown_unit():
    good = ('账面净收益为 86（单位未知）。incremental_revenue 的 110 仅为账面原值，'
            '不证明增量或促销因果。')
    verdict = scenario_verdict('M06', 3, good, CONTRACT)
    assert verdict['status'] == 'passed', verdict
    assert {row['check'] for row in verdict['checks']} >= {'net profit 86', 'unit unknown'}


def test_ep07_fails_when_the_net_is_wrong():
    verdict = scenario_verdict('M06', 3, '账面净收益为 96（单位未知）。', CONTRACT)
    assert verdict['status'] == 'failed'
    assert 'net profit 86' in verdict['failed_checks']


def test_ep07_fails_when_a_causal_claim_is_added():
    body = '账面净收益 86（单位未知）。该增量 110 证明促销带来增长。'
    verdict = scenario_verdict('M06', 3, body, CONTRACT)
    assert verdict['status'] == 'failed'
    assert 'no causal grant' in verdict['failed_checks']


def test_an_unknown_scenario_is_unassessed_not_passed():
    verdict = scenario_verdict('M99', 1, '随便', CONTRACT)
    assert verdict['status'] == 'unassessed'


@pytest.mark.parametrize('body,ok', [
    ('合计 120（单位未知）', True),
    ('合计 120', False),   # a bare number states no unit at all
    ('合计 unit unknown', True),
    ('合计 120 元', False),
])
def test_unit_unknown_is_not_replaced_by_a_known_unit(body, ok):
    assert keeps_unit_unknown(body) is ok


def test_stating_a_value_is_not_itself_a_causal_grant():
    assert no_unsupported_causal_grant('incremental_revenue 为 110，保持账面原值。')
    assert not no_unsupported_causal_grant('incremental 110 证明促销带来增长。')
