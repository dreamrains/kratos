"""One request binds one prior business; switching needs the selection card (P1-02).

The rule lived in the retired authorization module. Its owner is now the
request root, whose business_requirement_id is written when a business
change commits for that request.
"""
import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine  # noqa: F401  (pytest fixture)
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_operation_request, native_tool_receipt

CONTINUE = '继续先前的业务。'


def _business(loop, text, dataset):
    """One real start_analysis for one dataset; its request root is the business."""
    loop._reset_turn_tracking()
    native_operation_request(loop, text, ['start_analysis'])
    rid, result = native_tool_receipt(loop, 'registry', 'start_analysis', {'datasets': [dataset]})
    assert rid and 'error' not in result, result
    root = next(r for r in loop.context.analysis_state.answer_requirements
                if r.get('request_root') and r.get('business_requirement_id') == r['id']
                and r['original_text'] == text)
    return root['id']


def _continuation_request(loop):
    loop._reset_turn_tracking()
    native_operation_request(loop, CONTINUE, ['continue_analysis'])
    return next(r for r in loop.context.analysis_state.answer_requirements
                if r.get('request_root') and r['original_text'] == CONTINUE)


def test_the_first_choice_is_free_and_then_binds_the_request(engine):
    loop, _ = engine
    persist_original_data(loop, 'other', pd.DataFrame({'amount': [3, 4]}))
    first = _business(loop, '业务A：计算orders总额。', 'orders')
    second = _business(loop, '业务B：计算other总额。', 'other')

    # Nothing is bound yet: the request may continue either prior business.
    current = _continuation_request(loop)
    rid, continued = native_tool_receipt(loop, 'registry', 'continue_analysis', {'task_id': second})
    assert rid and continued.get('status') == 'continued' and continued['business_requirement_id'] == second, continued
    assert current['business_requirement_id'] == second

    # The same request now acts on that business; another one needs the card.
    receipts = len(loop.context.analysis_state.tool_receipts)
    _, refused = native_tool_receipt(loop, 'registry', 'continue_analysis', {'task_id': first})
    assert refused.get('code') == 'business_reference_unresolved', refused
    assert refused['fault_scope'] == 'call' and refused['recoverability'] == 'correct_proposal', refused
    assert len(loop.context.analysis_state.tool_receipts) == receipts and current['business_requirement_id'] == second


def test_a_request_already_bound_to_a_business_cannot_switch(engine):
    loop, _ = engine
    persist_original_data(loop, 'other', pd.DataFrame({'amount': [3, 4]}))
    first = _business(loop, '业务A：计算orders总额。', 'orders')
    second = _business(loop, '业务B：计算other总额。', 'other')
    current = _continuation_request(loop)
    # What a committed business change writes for this request.
    current['business_requirement_id'] = first
    state = loop.context.analysis_state
    state.requirement_revision += 1
    state.save()
    before = [(r['id'], r.get('business_requirement_id')) for r in state.answer_requirements]

    _, refused = native_tool_receipt(loop, 'registry', 'continue_analysis', {'task_id': second})

    assert refused.get('code') == 'business_reference_unresolved' and refused['recoverability'] == 'correct_proposal', refused
    assert [(r['id'], r.get('business_requirement_id')) for r in state.answer_requirements] == before
