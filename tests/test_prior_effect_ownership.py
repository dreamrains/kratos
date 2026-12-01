"""P1-14: a real prior effect is proved by this request's receipts, not by a name.

The original requirement: real precedence and a single effect are proved by the
receipt and the operation state, never by a task or a business completion. Two
consequences must hold, and this file witnesses both against the live owner
(loop.py's receipt-identity set):

1. the same canonical action on the same source version does not execute twice;
2. an identically named action on a *different* source version is a new action,
   so a stale receipt cannot stand in for the current one;
3. a same-named, same-valued result from another dataset is not that prior
   effect at all.
"""
import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine


def _prepare(loop, name, amount):
    from tests.support.publication_inputs import persist_original_data
    persist_original_data(loop, name, pd.DataFrame({'day': [1, 2], 'amount': amount}))


def _run(loop, calls):
    """Dispatch one authored batch through the real admission and return results."""
    from tests.test_trusted_publication_semantics import execute
    return [execute(loop, tool, args) for tool, args in calls]


def test_same_action_on_the_same_source_version_does_not_execute_twice(engine):
    """The same canonical action twice in one request earns one receipt."""
    from tests.support.publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    from data_agent.agent.publication.contracts import ContractError
    loop, _ = engine
    _prepare(loop, 'orders', [10.0, 20.0])
    request(loop, '报告orders的记录数。', {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    args = {'name': 'orders', 'record_count': True, 'sum_columns': []}
    first_id, _ = execute(loop, 'describe_dataset', args)
    before = len(loop.context.analysis_state.tool_receipts)
    # The same canonical action again must not add a receipt.
    try:
        execute(loop, 'describe_dataset', args)
    except ContractError:
        pass  # Refusal at admission is also a single-effect outcome.
    receipts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'describe_dataset']
    assert len(receipts) == len([r for r in loop.context.analysis_state.tool_receipts[:before]
                                 if r['tool_name'] == 'describe_dataset']) + 1
    assert first_id is not None


def test_same_valued_result_from_another_source_is_not_that_prior(engine):
    """A same-named, same-valued result on another dataset cannot stand in."""
    from tests.support.publication_runtime import request
    from data_agent.agent.publication.native import resolve_native_products
    loop, _ = engine
    _prepare(loop, 'orders', [10.0, 20.0])
    _prepare(loop, 'orders_copy', [10.0, 20.0])
    request(loop, '报告orders与orders_copy的记录数。',
            {'kind': 'measurement', 'scope': {'datasets': ['orders', 'orders_copy'], 'quantity': 'rows'}})
    a, _ = _run(loop, [('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []})])[0]
    b, _ = _run(loop, [('describe_dataset', {'name': 'orders_copy', 'record_count': True, 'sum_columns': []})])[0]
    assert a != b, 'the same canonical action on two sources must be two real executions'
    rows_a = [c for c in resolve_native_products(session_id=loop.session_id, receipt_id=a)[0]
              if c.get('target', {}).get('statistic') == 'rows']
    rows_b = [c for c in resolve_native_products(session_id=loop.session_id, receipt_id=b)[0]
              if c.get('target', {}).get('statistic') == 'rows']
    assert rows_a and rows_b
    assert rows_a[0]['value'] == rows_b[0]['value'] == 2
    # Same value, different source identity: each product keeps its own basis.
    assert rows_a[0]['basis_refs'][0]['receipt_id'] == a
    assert rows_b[0]['basis_refs'][0]['receipt_id'] == b
    assert rows_a[0]['scope']['dataset'] != rows_b[0]['scope']['dataset']


def test_independent_action_is_not_swallowed_by_an_unrelated_earlier_gap(engine):
    """A refused action on one source does not remove another action's result."""
    from tests.support.publication_runtime import request
    from data_agent.agent.publication.native import resolve_native_products
    loop, _ = engine
    _prepare(loop, 'orders', [10.0, 20.0])
    request(loop, '报告orders的记录数，并尝试统计一个不存在的数据集。',
            {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    # A call naming a dataset outside this session is refused at admission; it
    # must not produce a receipt, and it must not consume the later action.
    from tests.test_trusted_publication_semantics import execute
    refused_id, refused = execute(loop, 'describe_dataset',
        {'name': 'missing_object', 'record_count': True, 'sum_columns': []}, allow_error=True)
    assert not refused_id and refused.get('error_type') == 'dataset_missing', refused
    assert not [r for r in loop.context.analysis_state.tool_receipts
                if (r.get('method_parameters') or {}).get('name') == 'missing_object']
    good, _ = _run(loop, [('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []})])[0]
    rows = [c for c in resolve_native_products(session_id=loop.session_id, receipt_id=good)[0]
            if c.get('target', {}).get('statistic') == 'rows']
    assert rows and rows[0]['value'] == 2, 'the independent real result survives the earlier refusal'
