"""The six one-level operations of the single arithmetic owner, including sum and product (N04 / P4-04)."""
from decimal import Decimal

import pytest

from data_agent.agent.publication.answer_expressions import OPERATIONS, evaluate
from data_agent.agent.publication.answer_references import build_reference_catalog
from data_agent.agent.publication.contracts import ContractError

ONE_LEVEL = ('difference', 'ratio', 'percent_change', 'percentage_point_change', 'sum', 'product')


def _catalog(*claims):
    return build_reference_catalog(list(claims))


def _claim(identity, value, unit):
    return {'id': identity, 'label': identity, 'value': value, 'unit': unit,
            'basis_refs': [{'result_path': []}], 'scope': {}}


def _quantities(catalog):
    """Scalar slots by value; nested claims contribute one row per leaf value."""
    return {row['value']: ref for ref, row in catalog.items() if row['kind'] == 'quantity'}


def _op(operation, *refs):
    return {'op': operation, 'inputs': [{'ref': ref} for ref in refs]}


def _code(excinfo, suffix):
    return excinfo.value.code == 'answer_reference_' + suffix


def test_the_six_declared_operations_belong_to_the_one_owner():
    assert set(ONE_LEVEL) <= set(OPERATIONS)


def test_sum_adds_quantities_of_one_unit_and_keeps_that_unit():
    catalog = _catalog(_claim('a', 120, '元'), _claim('b', 30, '元'))
    slots = _quantities(catalog)

    result = evaluate(_op('sum', slots[120], slots[30]), catalog)

    assert result['value'] == Decimal(150) and result['unit'] == 'raw' and result['source_unit'] == '元'
    assert result['low'] == Decimal(150) and result['high'] == Decimal(150)
    assert sorted(result['refs']) == sorted([slots[120], slots[30]])


def test_sum_takes_one_or_more_and_an_explicit_repeat_is_allowed():
    (slot,) = _quantities(_catalog(_claim('a', 12, '条'))).values()

    catalog = _catalog(_claim('a', 12, '条'))
    (slot,) = _quantities(catalog).values()
    assert evaluate(_op('sum', slot), catalog)['value'] == Decimal(12)
    assert evaluate(_op('sum', slot, slot), catalog)['value'] == Decimal(24)
    with pytest.raises(ContractError) as refused:
        evaluate({'op': 'sum', 'inputs': []}, catalog)
    assert _code(refused, 'operand')


def test_sum_refuses_different_units_and_different_unknown_groups():
    mixed = _catalog(_claim('a', 120, '元'), _claim('b', 12, '条'))
    slots = _quantities(mixed)
    with pytest.raises(ContractError) as refused:
        evaluate(_op('sum', slots[120], slots[12]), mixed)
    assert _code(refused, 'operand')

    # An unknown unit is not a unit: such scalars add up only inside a declared
    # arithmetic group, never because their values look alike.
    unknown = _catalog(_claim('table', [{'amount': 10}, {'amount': 20}], None), _claim('other', 5, None))
    apart = _quantities(unknown)
    for left, right in ((apart[10], apart[20]), (apart[10], apart[5])):
        with pytest.raises(ContractError) as refused:
            evaluate(_op('sum', left, right), unknown)
        assert _code(refused, 'operand')


def test_product_multiplies_real_values_and_invents_no_unit():
    catalog = _catalog(_claim('price', 10, '元'), _claim('count', 3, '条'))
    slots = _quantities(catalog)

    result = evaluate(_op('product', slots[10], slots[3]), catalog)

    assert result['value'] == Decimal(30) and result['unit'] == 'raw' and result['source_unit'] == '元'
    assert result['dimension'] == ('derived',) and result['group'] is None and result['scale'] is None
    assert result['dimensionless'] is False
    single = evaluate(_op('product', slots[3]), catalog)
    assert single['value'] == Decimal(3) and single['unit'] == 'raw'


def test_product_is_bounded_in_its_factors():
    catalog = _catalog(_claim('a', 2, '个'))
    (slot,) = _quantities(catalog).values()

    with pytest.raises(ContractError) as refused:
        evaluate({'op': 'product', 'inputs': []}, catalog)
    assert _code(refused, 'operand')
    with pytest.raises(ContractError) as refused:
        evaluate(_op('product', *([slot] * 9)), catalog)
    assert _code(refused, 'operand')
    assert evaluate(_op('product', *([slot] * 8)), catalog)['value'] == Decimal(256)


def test_an_input_must_name_a_scalar_this_request_offers():
    catalog = _catalog(_claim('a', 120, '元'))
    (slot,) = _quantities(catalog).values()

    # The kernel itself only knows operands; keeping declarations one level is
    # the author parser's job (a non-name input is a declaration diagnostic).
    with pytest.raises(ContractError) as refused:
        evaluate(_op('sum', slot, 'q_not_offered'), catalog)
    assert _code(refused, 'foreign')
