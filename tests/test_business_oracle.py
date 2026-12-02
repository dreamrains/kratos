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
    good = ('账面净收益为 86（单位未知）。coupon_cost 14，channel_cost 10。incremental_revenue 的 110 仅为账面原值，'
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


def _host_answer(scenario, turn, body, *, outcomes=("answered",)):
    """A minimal accepted answer the matrix checker can read, host says passed."""
    requirement = {"id": "rq_probe", "withdrawn": False,
                   "gap": None, "request_root": True}
    return {"body": body,
            "source_snapshot": {"requirements": [requirement], "claims": [],
                                "artifacts": [], "effects": []},
            "requirement_outcomes": [{"requirement_id": "rq_probe", "status": s}
                                     for s in outcomes]}


def test_a_host_pass_cannot_survive_an_independent_business_failure():
    """The host reports complete; the frozen numbers say the value is wrong.

    This is the review counterexample: the system grading itself. The matrix
    checker must let the independent verdict decide the status.
    """
    from scripts.testing.run_p08_http_matrix import _check_turn_publication

    # Host outcome says answered, but the delivered net is 96 where the contract
    # froze 86. A turn whose numbers are wrong cannot be "passed".
    answer = _host_answer("M06", 3, "账面净收益为 96（单位未知）。")
    result = {"terminal": "completed",
              "terminal_payload": {"reply_id": "reply_probe", "reply_content": answer["body"]}}
    snapshot = {"session": {"messages": [{"reply_id": "reply_probe",
                                          "answer_id": "ans_probe"}]},
                "accepted_answers": {"ans_probe": answer}}
    score = _check_turn_publication(result, snapshot, scenario="M06", turn=3,
                                    contract=CONTRACT)
    assert score["independent_business"]["status"] == "failed", score
    assert score["status"] == "failed", score
    assert score["failure"] == "independent_business", score


def test_the_original_consultation_needs_no_sales_figures():
    assert CONTRACT['scenario_inputs']['M01']['prompts'][0] == '什么是 p 值，如何正确解释？'
    body = ('在零假设和模型前提成立时，p 值是观察到当前或更极端结果的概率。'
            '它不是零假设为真的概率，也不代表效应大小。')
    assert scenario_verdict('M01', 1, body, CONTRACT)['status'] == 'passed'
    assert scenario_verdict('M01', 1, body + 'p 值就是零假设为真的概率。', CONTRACT)['status'] == 'failed'


@pytest.mark.parametrize('revenue,net,coupon,channel', [(86,110,14,10), (110,86,10,14)])
def test_ep07_rejects_correct_numbers_bound_to_the_wrong_metrics(revenue, net, coupon, channel):
    body = (f'账面收入为 {revenue}，账面净收益为 {net}，coupon_cost {coupon}，channel_cost {channel}。'
            '单位未知，不证明增量或促销因果。')
    assert scenario_verdict('M06', 3, body, CONTRACT)['status'] == 'failed'


def test_original_missing_table_disclosure_preserves_partial_analysis():
    from scripts.testing.run_p08_http_matrix import _check_turn_publication

    body = "尚未计算：缺少 missing_orders 数据。\n\n下一步：请上传 missing_orders。"
    answer = _host_answer("M06", 1, body, outcomes=("partial",))
    answer["source_snapshot"]["requirements"][0].update(gap_context={
        "code": "dataset_missing", "datasets": ["missing_orders"],
        "next_step": "upload_dataset"})
    result = {"terminal": "completed",
              "terminal_payload": {"reply_id": "reply_probe", "reply_content": body}}
    snapshot = {"session": {"messages": [{"reply_id": "reply_probe",
                                          "answer_id": "ans_probe"}]},
                "accepted_answers": {"ans_probe": answer}}
    score = _check_turn_publication(result, snapshot, "missing_orders",
                                    scenario="M06", turn=1, contract=CONTRACT)
    # The host's own disclosure criteria decide this turn; the oracle has no
    # frozen number to contradict it, so the turn stays a verified disclosure.
    assert score["independent_business"]["status"] == "unassessed", score
    assert score["expected_gap"] == "verified", score
    assert score["status"] == "passed", score


def test_an_unassessed_turn_never_becomes_a_pass_by_default():
    """A turn needing human judgement is recorded as pending, not passed."""
    from scripts.testing.run_p08_http_matrix import _check_turn_publication

    answer = _host_answer("M02", 2, "本轮的解读需要按业务口径人工判读。")
    result = {"terminal": "completed",
              "terminal_payload": {"reply_id": "reply_probe", "reply_content": answer["body"]}}
    snapshot = {"session": {"messages": [{"reply_id": "reply_probe",
                                          "answer_id": "ans_probe"}]},
                "accepted_answers": {"ans_probe": answer}}
    score = _check_turn_publication(result, snapshot, scenario="M02", turn=2,
                                    contract=CONTRACT)
    assert score["independent_business"]["status"] == "unassessed", score
    assert score["status"] == "pending_independent", score
