"""A product-supported duty with no open prose still enters the one review.

Plan 3.4.3 item 2 reverse witness: an obligation that cannot be mechanically
settled and has no corresponding open segment must reach the single semantic
review when actual products support it, and must stay a named gap (no review
call) when nothing supports it.
"""
from tests.support.publication_runtime import declare_review_original
import json
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_native_business_contracts import seed


SCALE_DELIVERIES = [
    dict(kind='measurement', scope=dict(datasets=['orders'], quantity='rows')),
    dict(kind='measurement', scope=dict(datasets=['orders'], metrics=['amount'], quantity='sum')),
]


class DutyReview:
    """Reviews only the host-enumerated duties; delegates authorization."""

    def __init__(self, original, outcome):
        from tests.support.publication_runtime import _NativeProductModel
        self._native = _NativeProductModel('', None, None, {}, [], authorization_permissions='all',
            review_original=original, review_proposals=SCALE_DELIVERIES)
        self.outcome = outcome
        self.wire = []

    def chat(self, messages, system='', **kwargs):
        from data_agent.agent.publication.live_review import INSTRUCTIONS
        from data_agent.llm.client import Response
        if system != INSTRUCTIONS:
            return self._native.chat(messages, system=system, **kwargs)
        view = json.loads(messages[-1]['content'])
        self._native.validate_review_input(view)
        self.wire.append(view)
        decisions = {}
        for slot, row in view.get('parts', {}).items():
            assert row['kind']=='request'
            if row['kind']=='request':
                decisions[slot] = {'disposition': 'accept' if row.get('purpose')=='business_obligation' or self.outcome=='satisfied' else 'gap',
                                   'reason': '固定作者核实际交付是否覆盖原义务。'}
        return Response(text=json.dumps({'command': 'submit_review', 'decisions': decisions},
                                         ensure_ascii=False))

    def chat_once(self, messages, system='', response_format=None, **kw):
        return self.chat(messages, system=system, **kw)


def _products_only_main():
    from tests.support.publication_runtime import _NativeProductModel
    return _NativeProductModel('', 'orders', 'describe_dataset',
                               {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']},
                               SCALE_DELIVERIES, [('start_analysis', {'datasets': ['orders']})], terminal_content=[], expected_result_available=True, authorization_permissions='all')


@pytest.mark.parametrize('original', ['评估当前订单规模。', '给出记录数和amount合计，保留未知单位与限制。'])
@pytest.mark.parametrize('outcome', ['satisfied', 'missing'])
def test_supported_duty_without_prose_enters_the_single_review(engine, original, outcome):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    seed(loop)
    loop.client = _products_only_main()
    reviewer = DutyReview(original, outcome)
    loop.auxiliary_llm_client = reviewer
    declare_review_original(loop,original=original,proposals=SCALE_DELIVERIES)
    result = loop.run_turn_structured(original)
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert len(reviewer.wire) == 1, result
    slot_row, = [row for row in reviewer.wire[0]['parts'].values() if row.get('kind') == 'request' and row.get('purpose')!='business_obligation']
    assert slot_row['text'] == original and slot_row['products'] and not slot_row['segments']
    assert answer['audit_status'] == 'reviewed', answer.get('issues')
    assert answer['issues'] == []
    assert all(row['status'] == 'answered' for row in answer['requirement_outcomes']) is (outcome == 'satisfied'), answer['issues']
    if outcome == 'satisfied':
        root, = [row for row in answer['render_trace'] if row['kind'] == 'request']
        support = {ref for check in root['obligation_checks'] for ref in check['support_refs']}
        assert support and root['part_id'] not in support
        assert support <= {row['id'] for row in answer['source_snapshot']['claims']}


def test_unsupported_original_is_reviewed_once_and_cannot_claim_a_result(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import _NativeProductModel
    loop, _ = engine
    seed(loop)
    loop.client = _NativeProductModel('', None, None, {}, [], terminal_content=[], authorization_permissions='all')
    reviewer = DutyReview('评估当前订单规模。', 'satisfied')
    loop.auxiliary_llm_client = reviewer
    declare_review_original(loop,original='评估当前订单规模。')
    loop.run_turn_structured('评估当前订单规模。')
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    request, = reviewer.wire
    assert request['current_candidate']['products'] == []
    assert [p['text'] for p in request['parts'].values() if p['kind']=='request'] == ['评估当前订单规模。']
    assert any(row['status'] != 'answered' for row in answer['requirement_outcomes'])
    assert answer['audit_status'] in ('incomplete', 'not_applicable')
