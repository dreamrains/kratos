"""The six one-level operations of the single arithmetic owner, including sum and product (N04 / P4-04)."""
from decimal import Decimal

import pytest

from data_agent.agent.publication.answer_expressions import OPERATIONS, evaluate
from data_agent.agent.publication.answer_references import build_reference_catalog
from data_agent.agent.publication.contracts import ContractError
from tests.test_bounded_answer_expressions import current, expression, reference

ONE_LEVEL = ('difference', 'ratio', 'percent_change', 'percentage_point_change', 'sum', 'product')


def _points():
    """The seven observed points of one fitted curve: one product, one arithmetic group."""
    _, catalog = current()
    return catalog, [reference(catalog, 'series', [index, 'y']) for index in range(7)]


def _code(excinfo, suffix):
    return excinfo.value.code == 'answer_reference_' + suffix


def test_the_six_declared_operations_belong_to_the_one_owner():
    assert set(ONE_LEVEL) <= set(OPERATIONS)


def test_sum_adds_the_points_of_one_curve_and_takes_one_or_more_inputs():
    catalog, points = _points()

    result = evaluate(expression('sum', points[0], points[1]), catalog)

    assert result['value'] == Decimal('0.97') and result['unit'] == 'raw'
    assert result['low'] == Decimal('0.97') and result['high'] == Decimal('0.97')
    assert sorted(result['refs']) == sorted([points[0]['ref'], points[1]['ref']])
    assert evaluate(expression('sum', points[0]), catalog)['value'] == Decimal('0.55')
    assert evaluate(expression('sum', points[0], points[0]), catalog)['value'] == Decimal('1.10')
    assert evaluate(expression('sum', *points), catalog)['value'] == Decimal('1.93')


def test_sum_refuses_unrelated_curve_operands_and_allows_a_repeated_scalar():
    catalog, points = _points()
    fit = reference(catalog, 'fit', [0, 'parameters', 'a'])

    with pytest.raises(ContractError) as refused:
        evaluate({'op': 'sum', 'inputs': []}, catalog)
    assert _code(refused, 'operand')
    # another product of the same request
    # a producer value without an arithmetic group is not an addable measurement
    with pytest.raises(ContractError) as refused:
        evaluate(expression('sum', points[0], fit), catalog)
    assert _code(refused, 'operand')
    # and another curve is another group
    other = reference(catalog, 'scenario', [0, 'value'])
    with pytest.raises(ContractError) as refused:
        evaluate(expression('sum', points[0], other), catalog)
    assert _code(refused, 'operand')
    # The same offered scalar has a known unit and source. Repeating it is
    # an explicit sum, including when it is not a fitted-curve coordinate.
    plain = build_reference_catalog([{'id': 'a', 'label': 'a', 'value': 120, 'unit': '元',
                                      'basis_refs': [{'result_path': []}], 'scope': {}}])
    (slot,) = [ref for ref, row in plain.items() if row['kind'] == 'quantity']
    repeated = evaluate(expression('sum', {'ref': slot}, {'ref': slot}), plain)
    assert repeated['value'] == repeated['low'] == repeated['high'] == Decimal(240)
    assert repeated['dimension'] == ('known', '元') and repeated['unit'] == 'raw'
    assert set(repeated['refs']) == {slot}


def test_product_multiplies_real_values_and_invents_no_unit():
    catalog, points = _points()

    result = evaluate(expression('product', points[0], points[1]), catalog)

    assert result['value'] == Decimal('0.2310') and result['unit'] == 'raw'
    assert result['dimension'] == ('derived',) and result['group'] is None and result['scale'] is None
    single = evaluate(expression('product', points[2]), catalog)
    assert single['value'] == Decimal('0.31') and single['dimension'] == ('derived',)


def test_product_is_bounded_in_its_factors():
    catalog, points = _points()

    with pytest.raises(ContractError) as refused:
        evaluate({'op': 'product', 'inputs': []}, catalog)
    assert _code(refused, 'operand')
    with pytest.raises(ContractError) as refused:
        evaluate(expression('product', *([points[0]] * 9)), catalog)
    assert _code(refused, 'operand')
    assert evaluate(expression('product', *([points[0]] * 8)), catalog)['value'] == Decimal('0.55') ** 8


def test_a_derived_value_cannot_be_an_input_and_a_foreign_name_is_refused():
    catalog, points = _points()

    # the kernel keeps its bounded depth; keeping declarations one level is the
    # author parser's rule, tested there.
    assert evaluate(expression('sum', expression('sum', points[0])), catalog)['value'] == Decimal('0.55')
    with pytest.raises(ContractError) as refused:
        evaluate(expression('sum', points[0], {'ref': 'q_not_offered'}), catalog)
    assert _code(refused, 'foreign')