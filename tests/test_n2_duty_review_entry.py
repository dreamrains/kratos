"""A product-supported duty with no open prose still enters the one review.

Plan 3.4.3 item 2 reverse witness: an obligation that cannot be mechanically
settled and has no corresponding open segment must reach the single semantic
review when actual products support it, and must stay a named gap (no review
call) when nothing supports it.
"""
import json

from tests.test_trusted_publication_semantics import engine
from tests.test_native_business_contracts import seed


class DutyReview:
    """Reviews only the host-enumerated duties; delegates authorization."""

    def __init__(self, outcome):
        from tests.support.publication_runtime import _NativeProductModel
        self._native = _NativeProductModel('', None, None, {}, [], authorization_permissions='all')
        self.outcome = outcome
        self.wire = []

    def chat(self, messages, system='', **kwargs):
        from data_agent.agent.publication.live_review import INSTRUCTIONS
        from data_agent.llm.client import Response
        if system != INSTRUCTIONS:
            return self._native.chat(messages, system=system, **kwargs)
        view = json.loads(messages[-1]['content'])
        self.wire.append(view)
        decisions = {}
        for slot, row in view.get('parts', {}).items():
            if row.get('kind') == 'request' or row.get('duties'):
                decisions[slot] = {'disposition': 'accept' if self.outcome == 'satisfied' else 'gap',
                                   'reason': '固定作者核实际交付是否覆盖原义务。'}
        return Response(text=json.dumps({'command': 'submit_review', 'decisions': decisions},
                                         ensure_ascii=False))

    def chat_once(self, messages, system='', response_format=None, **kw):
        return self.chat(messages, system=system, **kw)


def _products_only_main():
    from tests.support.publication_runtime import _NativeProductModel
    return _NativeProductModel('', 'orders', 'describe_dataset',
                               {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']},
                               [], terminal_content=[], expected_result_available=True)


def test_supported_duty_without_prose_enters_the_single_review(engine):
    from data_agent.agent.publication.runtime import read_answer
    loop, _ = engine
    seed(loop)
    loop.client = _products_only_main()
    reviewer = DutyReview('satisfied')
    loop.auxiliary_llm_client = reviewer
    result = loop.run_turn_structured('评估当前订单规模。')
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert len(reviewer.wire) == 1, result
    slot_row, = [row for row in reviewer.wire[0]['parts'].values() if row.get('kind') == 'request']
    assert slot_row.get('duties'), reviewer.wire[0]['parts']
    assert answer['audit_status'] == 'reviewed', answer.get('issues')
    assert all(row['status'] == 'answered' for row in answer['requirement_outcomes']), answer['issues']


def test_unsupported_duty_stays_a_named_gap_without_a_review_call(engine):
    from data_agent.agent.publication.runtime import read_answer
    from tests.support.publication_runtime import _NativeProductModel
    loop, _ = engine
    seed(loop)
    loop.client = _NativeProductModel('', None, None, {}, [], terminal_content=[])
    reviewer = DutyReview('satisfied')
    loop.auxiliary_llm_client = reviewer
    loop.run_turn_structured('评估当前订单规模。')
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert reviewer.wire == []
    assert any(row['status'] != 'answered' for row in answer['requirement_outcomes'])
    assert answer['audit_status'] in ('incomplete', 'not_applicable')
