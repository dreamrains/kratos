"""The single bounded arithmetic owner for typed and freely authored answers.

Inputs are current host catalog entries. This module grants only arithmetic
support, never source access, product selection, validation, causality or action.
"""
from copy import deepcopy
from decimal import Decimal, DecimalException, localcontext, ROUND_FLOOR, ROUND_CEILING, ROUND_HALF_EVEN

from .contracts import ContractError


MAX_NODES = 16
MAX_DEPTH = 4
MAX_REFERENCES = 16
MAX_MAGNITUDE = Decimal('1e308')
MIN_MAGNITUDE = Decimal('1e-1000')
MAX_EXP_ARGUMENT = Decimal(700)
WORK_PRECISIONS = (50, 80)
OPERATIONS = ('raw', 'difference', 'ratio', 'percent_change',
              'percentage_point_change', 'percentage_display', 'negate', 'abs', 'exp',
              'sum', 'product')
RELATIONS = ('eq', 'ge', 'gt', 'le', 'lt')
_UNARY = {'raw', 'percentage_display', 'negate', 'abs', 'exp'}
_VARIADIC = {'sum', 'product'}  # one or more real scalars; never a chain through another derived value
MAX_FACTORS = 8


def _fail(code, reason):
    raise ContractError('answer_reference_' + code, reason)


def expression_schema(catalog=None):
    refs = ({'enum': [key for key, row in catalog.items() if row['kind'] == 'quantity']}
            if catalog is not None else {'type': 'string', 'minLength': 1, 'maxLength': 128})
    if catalog is not None and not refs['enum']:
        refs = {'not': {}}

    def node(depth):
        leaf = {'type': 'object', 'additionalProperties': False, 'required': ['ref'],
                'properties': {'ref': deepcopy(refs)}}
        if depth == MAX_DEPTH:
            return leaf
        return {'oneOf': [leaf, {'type': 'object', 'additionalProperties': False,
            'required': ['op', 'inputs'], 'properties': {'op': {'enum': list(OPERATIONS)},
                'inputs': {'type': 'array', 'minItems': 1, 'maxItems': MAX_FACTORS,
                           'items': node(depth + 1)}}}]}
    result = node(1)
    result['description'] = ('二元运算的叶必须来自同一完整产品（相同claim_id），且原量、单位和口径相同；'
        '不能混算多个标量产品。已有变化率或成本每单等结果直接ref原工具产品叶；不同原量的比率须先由原工具核定。')
    return result


def assertion_schema():
    return {'type': 'object', 'additionalProperties': False, 'required': ['relation'],
            'properties': {'relation': {'enum': list(RELATIONS)}}}


def _bounded(value):
    if not value.is_finite() or value.copy_abs() > MAX_MAGNITUDE or value and value.copy_abs() < MIN_MAGNITUDE:
        _fail('arithmetic_bounds', '数量运算超出有限数值边界，不能截断为零或无穷。')
    return value


def _decimal(value):
    if type(value) not in (int, float):
        _fail('number', '运算输入不是原有限数值。')
    return _bounded(Decimal(str(value)))


def verified_scale(row):
    """The scale this row itself proves, without reading a private claim.

    The public catalogue deliberately carries no complete claim; it carries the
    row's own unit, path and producer role. A scale is therefore only what those
    fields can prove: a fit R² is a mathematical proportion, an explicit
    curve/source-unit proof on the row, or a percent/proportion unit.
    """
    claim = row.get('_claim') or {}
    target = claim.get('target', {}) if isinstance(claim, dict) else {}
    role = row.get('producer_role') or {}
    if (role.get('kind') == 'fit_statistic'
            and len(row.get('path', [])) == 2 and row['path'][1] == 'r_squared'):
        # Native R² is defined as 1-SSE/SST: a mathematical ratio, independent
        # of the observed y scale. This grants no scale to y or fit parameters.
        return 'proportion'
    scale = target.get('curve_scale_binding', {}).get('unit') if isinstance(target, dict) else None
    if not scale and row.get('curve_scale_unit') in {'proportion', 'percent'}:
        scale = row['curve_scale_unit']
    if not row.get('curve_operand') and row.get('unit') in {'percent', 'proportion'}:
        scale = row['unit']
    return scale if scale in {'proportion', 'percent'} else None


def _operand_group(operand):
    """Which product a value belongs to, for the one-layer operand rule.

    A curve axis carries its own group so two unrelated curves can never be
    combined. Every other quantity groups by the claim it came from, so repeating
    one identity is allowed while mixing two products in one derivation is not.
    """
    if operand.get('group') is not None:
        return operand['group']
    bindings = operand.get('bindings') or ()
    if bindings:
        return bindings[0].get('claim_id')
    return None


def _leaf(row, ref):
    if row.get('kind') != 'quantity':
        _fail('operand', '表达式只消费当前真实数量，不消费标签、结构记录或坐标。')
    value = _decimal(row['value'])
    role = deepcopy(row.get('producer_role', {'kind': 'producer_value'}))
    group = row.get('arithmetic_group')
    # Public unit=None is an unknown unit, not a dimensionless assertion.
    dimension = ('known', row['unit']) if row.get('unit') is not None else ('unknown', group or ref)
    claim = row.get('_claim') or {}
    return {'value': value, 'low': value, 'high': value, 'unit': 'raw',
            'dimension': dimension, 'group': group, 'scale': verified_scale(row),
            'dimensionless': row.get('unit') in {'dimensionless', 'ratio', 'proportion'},
            'hypothetical_scale_allowed': bool(row.get('curve_operand')),
            'exp_coordinate_step': role.get('kind') == 'exponential_rate_parameter',
            'refs': [ref], 'roles': [role], 'bindings': [{
                'claim_id': row['claim_id'], 'value_path': deepcopy(row['path']), 'value': row['value'],
                'coordinate': None, 'scope': deepcopy(row.get('scope', {})),
                'public_claim_sha256': row.get('claim_sha256'), 'producer_role': role,
                'method_limits': deepcopy(claim.get('limitations', []))}],
            'original_value': value, 'source_unit': row.get('unit'), 'derived': False}


def _directed(operation, precision, rounding):
    with localcontext() as context:
        context.prec, context.rounding = precision, rounding
        return _bounded(operation())


def _difference(a, b):
    return a - b


def _ratio(a, b):
    return a / b


def _hundred(value):
    return value * 100


def _interval_binary(op, a, b, precision):
    if op == 'difference':
        low = _directed(lambda: _difference(a['low'], b['high']), precision, ROUND_FLOOR)
        high = _directed(lambda: _difference(a['high'], b['low']), precision, ROUND_CEILING)
    elif op == 'ratio':
        if b['low'] <= 0 <= b['high']:
            _fail('arithmetic', '比值分母为零或无法在零的同侧定界。')
        pairs = [(x, y) for x in (a['low'], a['high']) for y in (b['low'], b['high'])]
        low = min(_directed(lambda x=x, y=y: _ratio(x,y), precision, ROUND_FLOOR) for x, y in pairs)
        high = max(_directed(lambda x=x, y=y: _ratio(x,y), precision, ROUND_CEILING) for x, y in pairs)
    else:
        raise AssertionError(op)
    with localcontext() as context:
        context.prec = precision
        context.rounding = ROUND_HALF_EVEN
        value = _difference(a['value'],b['value']) if op == 'difference' else _ratio(a['value'],b['value'])
    return _bounded(value), low, high


def _interval_variadic(op, operands, precision):
    """Directed bounds for a sum, or for a product over every sign combination."""
    if op == 'sum':
        low = _directed(lambda: sum((o['low'] for o in operands), Decimal(0)), precision, ROUND_FLOOR)
        high = _directed(lambda: sum((o['high'] for o in operands), Decimal(0)), precision, ROUND_CEILING)
        with localcontext() as context:
            context.prec, context.rounding = precision, ROUND_HALF_EVEN
            value = sum((o['value'] for o in operands), Decimal(0))
        return _bounded(value), low, high
    combinations = [Decimal(1)]
    for operand in operands:
        combinations = [previous * bound for previous in combinations for bound in (operand['low'], operand['high'])]
    low = min(_directed(lambda c=c: c, precision, ROUND_FLOOR) for c in combinations)
    high = max(_directed(lambda c=c: c, precision, ROUND_CEILING) for c in combinations)
    with localcontext() as context:
        context.prec, context.rounding = precision, ROUND_HALF_EVEN
        value = Decimal(1)
        for operand in operands:
            value *= operand['value']
    return _bounded(value), low, high


def _multiply_hundred(value, precision):
    result = dict(value)
    result['value'] = _directed(lambda: _hundred(value['value']), precision, ROUND_FLOOR)
    result['low'] = _directed(lambda: _hundred(value['low']), precision, ROUND_FLOOR)
    result['high'] = _directed(lambda: _hundred(value['high']), precision, ROUND_CEILING)
    return result


def _evaluate(expression, catalog, precision, hypothetical_scale):
    count = 0

    def visit(node, depth):
        nonlocal count
        count += 1
        if count > MAX_NODES or depth > MAX_DEPTH or not isinstance(node, dict):
            _fail('expression_bounds', '表达式超过有界节点/深度或结构无效。')
        if set(node) == {'ref'}:
            ref = node['ref']
            if not isinstance(ref, str) or ref not in catalog:
                _fail('foreign', '引用不在本次允许的宿主目录。')
            return _leaf(catalog[ref], ref)
        if set(node) != {'op', 'inputs'} or node['op'] not in OPERATIONS or not isinstance(node['inputs'], list):
            _fail('expression', '表达式只能使用已声明的有界操作和原引用叶。')
        op = node['op']
        if op in _VARIADIC:
            if not node['inputs'] or op == 'product' and len(node['inputs']) > MAX_FACTORS:
                _fail('operand', 'sum与product至少一个输入，product至多%d个。' % MAX_FACTORS)
        elif len(node['inputs']) != (1 if op in _UNARY else 2):
            _fail('operand', '表达式操作数数量不正确。')
        operands = [visit(child, depth + 1) for child in node['inputs']]
        result = deepcopy(operands[0])
        result['derived'] = True
        result.pop('original_value', None)
        result['refs'] = list(dict.fromkeys(ref for child in operands for ref in child['refs']))
        if len(result['refs']) > MAX_REFERENCES:
            _fail('expression_bounds', '表达式原引用数超过有界范围。')
        by_ref = {}
        for child in operands:
            for ref, binding, role in zip(child['refs'], child['bindings'], child['roles']):
                by_ref.setdefault(ref, (binding, role))
        result['bindings'] = [deepcopy(by_ref[ref][0]) for ref in result['refs']]
        result['roles'] = [deepcopy(by_ref[ref][1]) for ref in result['refs']]
        result['hypothetical_scale_allowed'] = all(child['hypothetical_scale_allowed'] for child in operands)
        a = operands[0]
        if op == 'raw':
            return result
        if op in _VARIADIC:
            # The frozen contract allows explicitly repeating the same identity;
            # what it forbids is inventing a second operand under the same name.
            # A curve axis keeps its own grouping so two curves never sum; an
            # ordinary scalar groups by the value it was produced from.
            if any(_operand_group(o) != _operand_group(a) or o['dimension'] != a['dimension']
                   or o['unit'] != a['unit'] for o in operands):
                _fail('operand', '一层派生须来自同一完整产品的同原量、同单位和同口径。')
            if op == 'sum':
                scales = {o['scale'] for o in operands}
                if len(scales) != 1:
                    result['scale'] = None
            else:
                if any(o['scale'] == 'percent' for o in operands):
                    _fail('unit', '乘积不能直接使用已按百分数显示的值。')
                # A product invents no unit or currency: it is a derived quantity that
                # no longer shares a unit or an arithmetic group with its factors.
                result.update(unit='raw', dimension=('derived',), group=None, scale=None,
                              dimensionless=all(o['dimensionless'] for o in operands))
            value, low, high = _interval_variadic(op, operands, precision)
            result.update(value=value, low=low, high=high, exp_coordinate_step=False)
            return result
        if op in {'negate', 'abs'}:
            if op == 'negate':
                result.update(value=a['value'].copy_negate(), low=a['high'].copy_negate(), high=a['low'].copy_negate())
            else:
                result.update(value=a['value'].copy_abs(),
                    low=Decimal(0) if a['low'] <= 0 <= a['high'] else min(a['low'].copy_abs(), a['high'].copy_abs()),
                    high=max(a['low'].copy_abs(), a['high'].copy_abs()))
            # A transformed coefficient no longer has the original exp(b) role.
            result['exp_coordinate_step'] = False
            return result
        if op == 'exp':
            if not a['dimensionless'] and not a['exp_coordinate_step']:
                _fail('unit', 'exp需要真实无量纲输入或原指数模型的每坐标步参数。')
            if max(a['low'].copy_abs(), a['high'].copy_abs()) > MAX_EXP_ARGUMENT:
                _fail('arithmetic_bounds', '指数输入超出有界范围，不能生成零或无穷。')
            with localcontext() as context:
                context.prec = precision
                context.rounding = ROUND_HALF_EVEN
                value = a['value'].exp()
                low = a['low'].exp().next_minus()
                high = a['high'].exp().next_plus()
            result.update(value=_bounded(value), low=_bounded(low), high=_bounded(high),
                          unit='ratio', dimension=('dimensionless',), dimensionless=True,
                          scale=None, exp_coordinate_step=False)
            return result
        if op == 'percentage_display':
            if hypothetical_scale and not a['hypothetical_scale_allowed']:
                _fail('unit', '假设比例尺度只能承接原曲线测量/情景数量，不能重授模型参数单位。')
            scale = hypothetical_scale or a['scale']
            if a['unit'] == 'ratio':
                result = _multiply_hundred(result, precision)
            elif a['unit'] != 'raw' or scale not in {'proportion', 'percent'}:
                _fail('unit', '百分比的实际尺度尚未核定，不能由未知单位授予。')
            elif scale == 'proportion':
                result = _multiply_hundred(result, precision)
            result.update(unit='percent', dimension=('percent',), dimensionless=True,
                          scale=None, exp_coordinate_step=False)
            return result
        b = operands[1]
        # Binary operations compare two distinct operands. The frozen contract's
        # "explicitly repeating one identity" allowance belongs to the variadic
        # operations (sum/product); a ratio or difference of a value with itself
        # carries no information and is refused rather than given as proof.
        if (_operand_group(a) is None or _operand_group(a) != _operand_group(b)
                or a['dimension'] != b['dimension'] or a['unit'] != b['unit']
                or result['refs'] and len(result['refs']) < 2):
            _fail('operand', '二元运算须来自同一完整产品的同原量、同单位和同口径。')
        if op in {'difference', 'ratio'}:
            value, low, high = _interval_binary(op, a, b, precision)
            result.update(value=value, low=low, high=high)
            if op == 'ratio':
                result.update(unit='ratio', dimension=('dimensionless',), dimensionless=True, scale=None)
        elif op == 'percent_change':
            if a['low'] <= 0:
                _fail('arithmetic', '百分比变化的原基期必须为正数。')
            value, low, high = _interval_binary('difference', b, a, precision)
            delta = dict(a, value=value, low=low, high=high)
            value, low, high = _interval_binary('ratio', delta, a, precision)
            result = _multiply_hundred(dict(result, value=value, low=low, high=high), precision)
            result.update(unit='percent', dimension=('percent',), dimensionless=True, scale=None)
        elif op == 'percentage_point_change':
            if hypothetical_scale and not result['hypothetical_scale_allowed']:
                _fail('unit', '假设百分点尺度不属于该原量。')
            scale = hypothetical_scale or a['scale']
            if a['unit'] != 'raw' or scale not in {'proportion', 'percent'} or not hypothetical_scale and a['scale'] != b['scale']:
                _fail('unit', '百分点变化须有同一已核或完整明示假设尺度。')
            value, low, high = _interval_binary('difference', b, a, precision)
            result.update(value=value, low=low, high=high)
            if scale == 'proportion':
                result = _multiply_hundred(result, precision)
            result.update(unit='percentage_points', dimension=('percentage_points',), dimensionless=True, scale=None)
        result['exp_coordinate_step'] = False
        return result

    return visit(expression, 1)


def evaluate(expression, catalog, *, asserted_as='factual', scale_binding='current', assumption=None):
    if asserted_as not in {'factual', 'hypothetical'}:
        _fail('assumption', '数量用途只能是事实或完整明示假设。')
    hypothetical_scale = None
    if asserted_as == 'hypothetical':
        hypothetical_scale = {'assume_fraction': 'proportion', 'assume_percentage_points': 'percent'}.get(scale_binding)
        if hypothetical_scale is None or not isinstance(assumption, str) or not assumption.strip():
            _fail('assumption', '假设数量必须明确尺度并绑定本段完整明示假设。')
    elif scale_binding != 'current' or assumption is not None:
        _fail('assumption', '事实数量不能借用假设尺度。')
    try:
        values = [_evaluate(expression, catalog, precision, hypothetical_scale) for precision in WORK_PRECISIONS]
    except DecimalException:
        _fail('arithmetic_bounds', '数量表达式不能在既定数值边界内稳定计算。')
    result = values[-1]
    result.update(expression=deepcopy(expression), asserted_as=asserted_as,
                  scale_binding=scale_binding, assumption=assumption,
                  stability_intervals=[(value['low'], value['high']) for value in values],
                  exact_value=result['value'],
                  actual_scale_verified=all(verified_scale(catalog[ref]) is not None for ref in result['refs']))
    return result


def declared_scalar_row(declaration_id, evaluated):
    """Register one declared result as a catalogue row the renderer reads.

    The renderer and every downstream scalar consumer read catalogue rows
    carrying ``kind``/``value``/``unit``/``claim_id``. A declared result is a
    real quantity of this draft - not a claim and not a re-measurement - so it
    keeps the same row shape in its own identity, rather than the evaluator's
    intermediate dict that has no ``kind``. No second evaluation happens here.
    """
    numeric = _bounded(evaluated['value'])
    # Catalogue rows carry a plain finite number: every consumer (renderer,
    # snapshots, cold read) reads it as one. The exact decimal stays beside it.
    if type(numeric) is not float:
        numeric = float(numeric)
    if numeric != numeric or numeric in (float('inf'), float('-inf')):
        _fail('arithmetic_bounds', '派生结果超出可渲染的确定数值范围。')
    unit = evaluated.get('unit')
    # The result is this draft's own arithmetic over real claims. Its evidence
    # is exactly the original claims it consumed; the declaration name is not a
    # new claim and must never be presented as one.
    sources = list(dict.fromkeys(
        binding['claim_id'] for binding in evaluated.get('bindings') or ()
        if isinstance(binding, dict) and binding.get('claim_id')))
    row = {
        'kind': 'quantity',
        'claim_id': declaration_id,
        'source_claim_refs': sources,
        'path': [],
        'value': numeric,
        'unit': None if unit in {None, 'raw', 'ratio'} else unit,
        'coordinate': None,
        'curve_operand': False,
        'product_slots': [],
        'producer_role': {'kind': 'declared_arithmetic_result'},
        'arithmetic_group': None,
        'declared_expression': deepcopy(evaluated.get('expression')),
        'declared_references': list(evaluated.get('refs') or ()),
        'bindings': deepcopy(evaluated['bindings']),
        'declared_scale_verified': bool(evaluated.get('actual_scale_verified')),
        'declared_exact_value': str(evaluated['exact_value']),
    }
    if evaluated.get('source_unit') is not None:
        row['source_unit'] = evaluated['source_unit']
    return row


def _display_interval(evaluated, interval, unit):
    low, high = interval
    output = evaluated['unit']
    if output == unit or output in {'raw', 'ratio'} and unit == 'raw':
        return low, high
    if output == 'ratio' and unit == 'percent':
        with localcontext() as context:
            context.prec = WORK_PRECISIONS[-1] + 8
            return low * 100, high * 100
    if output == 'raw' and unit in {'percent', 'percentage_points'} and evaluated.get('source_unit') == unit:
        return low, high
    _fail('unit', '原文字面单位不等于该表达式获准的单位。')


def check_assertion(evaluated, assertion, literal):
    """Bind a real literal to equality-at-display-precision or a true bound."""
    if assertion is None:
        assertion = {'relation': 'eq'}
    if not isinstance(assertion, dict) or set(assertion) != {'relation'} or assertion['relation'] not in RELATIONS:
        _fail('assertion', '数量断言关系必须显式属于本次有界合同。')
    relation, bound = assertion['relation'], literal['value']
    exact_original = (not evaluated['derived'] and evaluated.get('original_value') == bound)
    if relation == 'eq' and not exact_original and literal['fraction_digits'] > 8:
        _fail('precision', '非原值的显示精度不得超过原有界合同。')
    intervals = [_display_interval(evaluated, interval, literal['unit'])
                 for interval in evaluated['stability_intervals']]
    try:
        with localcontext() as context:
            context.prec = MAX_NODES * 128 + 64
            context.rounding = ROUND_HALF_EVEN
            if relation == 'eq':
                holds = all(low.quantize(literal['rounding_quantum']) == bound == high.quantize(literal['rounding_quantum'])
                            for low, high in intervals)
            else:
                holds = all({'ge': low >= bound, 'gt': low > bound,
                             'le': high <= bound, 'lt': high < bound}[relation] for low, high in intervals)
    except DecimalException:
        _fail('precision', '目标显示精度不能稳定核定。')
    if not holds:
        _fail('literal', '原文字面值或比较关系不符合当前来源的有界算术。')
    shown_value = evaluated['exact_value']
    if evaluated['unit'] == 'ratio' and literal['unit'] == 'percent':
        with localcontext() as context:
            context.prec = WORK_PRECISIONS[-1] + 8
            shown_value = _hundred(shown_value)
    return {'relation': relation, 'relation_holds': True, 'body_bound': str(bound),
            'literal_unit': literal['unit'], 'notation': literal['notation'],
            'rounding_quantum': str(literal['rounding_quantum']),
            'exact_result': str(shown_value), 'expression_value': str(evaluated['exact_value']),
            'displayed_result': str(bound), 'literal_equal': relation == 'eq',
            'stable_work_precisions': list(WORK_PRECISIONS)}
