"""N2 verdict-protocol target shape (plan §3.4.4 裁决协议目标形态).

Gate 1: the review message ships only per-part host-bound evidence (claims
≤20 and <20% of the message). Gate 2 lever: the model returns only
{disposition, fixed_text, reason} per part plus outcome lookups per
host-enumerated obligation — no semantic_sources selection, no original-text
range matching, no coverage support backfill.
"""
from copy import deepcopy

import pytest

from data_agent.agent.publication import live_review
from data_agent.agent.publication.audit import (
    coverage_slots, decision_slots, reference_slots, review_parts,
)
from data_agent.agent.publication.contracts import ContractError, encode
from tests.support.audit_return import bind
from tests.test_single_review_v8 import request


def _extra_claims(count):
    return [{'id': f'c{i}', 'label': f'观测{i}', 'value': float(i),
             'unit': None, 'scope': {'dataset': 'sales'},
             'target': {'tool': 'describe_dataset',
                        'parameters': {'columns': ['amount'] * 40},
                        'completion_gap': 'none'}} for i in range(count)]


def _scoped(q):
    q = deepcopy(q)
    q.setdefault('answer_context', {})['nodes'] = []
    q['wire_protocol'] = live_review.PROTOCOL
    return live_review.scoped_request(q)


def test_protocol_bumps_to_v6_and_instructions_drop_source_selection():
    assert live_review.PROTOCOL == 'open_content_review.v6'
    instructions = live_review.INSTRUCTIONS
    assert 'semantic_sources' not in instructions
    assert 'origin_ranges' not in instructions
    assert 'outcomes' in instructions and 'disposition' in instructions


def test_view_limits_claims_to_part_evidence_and_fails_closed_above_twenty():
    q = request('完整解释原问题并保留限制。', curve=True, root=True)
    q['requirements'][0]['claim_ids'] = ['curve'] + [c['id'] for c in _extra_claims(25)]
    q['claims'].extend(_extra_claims(25))
    scoped = _scoped(q)
    with pytest.raises(ContractError) as exc:
        live_review.review_view(scoped)
    assert exc.value.code == 'review_evidence_bound'

    small = request('完整解释原问题并保留限制。', curve=True, root=True)
    extras = _extra_claims(5)
    small['requirements'][0]['claim_ids'] = ['curve'] + [c['id'] for c in extras]
    small['claims'].extend(extras)
    view = live_review.review_view(_scoped(small))
    assert len(view['claims']) <= 20
    assert {row['id'] for row in view['claims']} <= {'curve'} | {c['id'] for c in extras}


def test_view_claims_stay_under_fifth_of_the_review_message():
    segment = ('本段按原问保留七点解释与方法边界：D1 至 D7 的观测值逐点列出，说明拟合仅描述当前观测区间，'
               '不构成对 D30 或任何未来区间的已验证预测；未知尺度不转换为百分比，观测值不自行充当行动规则。'
               '行动建议保持完整 AND 条件：下一窗口净贡献不低于基准期且单均成本不高于本期时，才建议受控试验；'
               '任一条件不满足即暂停增加预算并复核口径。触发与停止条件与建议同段保留，不拆分、不省略。'
               '方法限制随结果呈现：未做留出验证、回测或外部验证，三族情景仅在跨族敏感性上比较，'
               '不选单一最优族外推；聚合口径为普通均值，未提供人数权重时不解释为总体加权留存。')
    q = request(segment, curve=True, root=True)
    view = live_review.review_view(_scoped(q))
    message = encode(view).encode('utf-8')
    claims_part = encode({'claims': view['claims']}).encode('utf-8')
    assert len(view['claims']) >= 1
    assert len(claims_part) / len(message) < 0.2


def test_view_enumerates_obligations_with_host_ids_not_range_matching():
    q = request('完整解释原问题并保留限制。', curve=True, root=True)
    view = live_review.review_view(_scoped(q))
    row = view['coverage']['request']
    assert 'obligations' in row and row['obligations']
    for obligation in row['obligations']:
        assert obligation['id'] and obligation.get('text')
    for retired in ('origin_ranges', 'retained_obligations', 'origin_roles', 'supports'):
        assert retired not in row


def _submit(q, decisions, coverage):
    raw = {'command': 'submit_review', 'decisions': decisions, 'coverage': coverage}
    return review_parts(deepcopy(q), lambda actual: bind(actual, raw))


def _live(q):
    q = deepcopy(q)
    q['wire_protocol'] = live_review.PROTOCOL
    return q


def test_verdict_returns_without_model_source_selection_and_review_passes():
    q = _live(request('比较之前应先核对分组和观察口径。', curve=False, root=False))
    slot = next(iter(decision_slots(q)))
    pid = decision_slots(q)[slot]['part_id']
    decisions, status = _submit(q, {slot: {'disposition': 'accept', 'reason': '边界完整。'}}, {})
    assert status == 'reviewed'
    assert decisions[pid]['disposition'] == 'accept'
    assert decisions[pid]['evidence_refs']


def test_model_source_selection_is_rejected_as_retired_field():
    q = _live(request('比较之前应先核对分组和观察口径。', curve=False, root=True))
    slot = next(iter(decision_slots(q)))
    refs = {identity: slot_id for slot_id, identity in reference_slots(q).items()}
    obligation = _obligation_id(_scoped(q))
    pid = decision_slots(q)[slot]['part_id']
    decisions, status = _submit(q, {slot: {'disposition': 'accept',
                                           'semantic_sources': [refs['r']]}},
                                {'request': {'outcomes': {obligation: _answer('satisfied')}}})
    assert status != 'reviewed'
    assert decisions[pid]['disposition'] != 'accept'


def _answer(outcome, kind='explanation'):
    return {'kind': kind, 'outcome': outcome}


def _obligation_id(scoped):
    row = live_review.review_view(scoped)['coverage']['request']
    return row['obligations'][0]['id']


def test_coverage_outcomes_by_enumerated_id_decide_root_verdict():
    base = _live(request('完整解释原问题并保留限制。', curve=True, root=True))
    slot = next(iter(decision_slots(base)))
    obligation = _obligation_id(_scoped(base))
    decisions, status = _submit(base, {slot: {'disposition': 'accept'}},
                                {'request': {'outcomes': {obligation: _answer('satisfied')}}})
    assert status == 'reviewed'
    assert decisions['root']['disposition'] == 'accept'

    unknown = _live(request('完整解释原问题并保留限制。', curve=True, root=True))
    unknown_slot = next(iter(decision_slots(unknown)))
    decisions, status = _submit(unknown, {unknown_slot: {'disposition': 'accept'}},
                                {'request': {'outcomes': {obligation: _answer('missing')}}})
    assert status == 'reviewed'
    assert decisions['root']['disposition'] == 'reject'


def test_unknown_obligation_id_is_rejected():
    base = _live(request('完整解释原问题并保留限制。', curve=True, root=True))
    slot = next(iter(decision_slots(base)))
    decisions, status = _submit(base, {slot: {'disposition': 'accept'}},
                                {'request': {'outcomes': {'o_nonexistent': _answer('satisfied')}}})
    assert status != 'reviewed'
    assert decisions['root']['disposition'] != 'accept'
