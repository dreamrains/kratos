"""Bounded numeric lexemes shared by review, partitions and answer rendering.

Only spelling and syntax are recognized here. A token never proves its source,
unit, role, truth, or eligibility for publication.
"""
from decimal import Decimal, InvalidOperation
import re

from .contracts import ContractError


MAX_LITERAL_CHARS = 256
MAX_EXPONENT = 1000
MAX_MANTISSA_DIGITS = 128
_MANTISSA = r'(?:(?:[1-9]\d{0,2}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)'
_SUFFIX = r'(?:[%％]|[ \t]*(?:个?百分点|percentage[ \t]+points?(?![A-Za-z_-])|percent(?![A-Za-z_-])))'
# Scan ambiguous numeric separators as one candidate too. Strict parsing below
# records them as unassessed instead of proving a valid-looking prefix.
_TOKEN = re.compile(r'(?<![\d.,])(?:\d(?:[\d.,]*\d)?|\.\d(?:[\d.,]*\d)?)'
    r'(?:[eE][+\-−]?\d+)?' + '(?:' + _SUFFIX + r'|[ \t]*percent[A-Za-z_-]*(?:[ \t]+points?[A-Za-z_-]*)?)?', re.I)
_FULL = re.compile(r'(?P<sign>[+\-−]?)(?P<mantissa>' + _MANTISSA + ')'
                   r'(?P<exponent>[eE][+\-−]?\d+)?(?P<suffix>' + _SUFFIX + r')?\Z', re.I)


def _fail(reason):
    raise ContractError('answer_reference_literal', reason)


def literal_spec(literal):
    """Parse one complete original token without expanding scientific notation."""
    if not isinstance(literal, str) or not 0 < len(literal) <= MAX_LITERAL_CHARS:
        _fail('数量字面超过有界长度或不是文本。')
    match = _FULL.fullmatch(literal)
    if match is None:
        _fail('数量须为完整有限数字及原单位后缀。')
    mantissa = match['mantissa'].replace(',', '')
    digits = mantissa.replace('.', '')
    if len(digits) > MAX_MANTISSA_DIGITS:
        _fail('数量有效数字超过有界范围。')
    exponent_text = match['exponent']
    if exponent_text and len(exponent_text) > 8:
        _fail('科学记数指数超过有界范围。')
    exponent = int(exponent_text[1:].replace('−', '-')) if exponent_text else 0
    if abs(exponent) > MAX_EXPONENT:
        _fail('科学记数指数超过有界范围。')
    fraction_digits = len(mantissa.split('.', 1)[1]) if '.' in mantissa else 0
    number = (match['sign'] + mantissa + (exponent_text or '')).replace('−', '-')
    try:
        value = Decimal(number)
    except InvalidOperation:
        _fail('数量字面不是有限数字。')
    if not value.is_finite():
        _fail('数量字面不是有限数字。')
    suffix = ' '.join((match['suffix'] or '').split()).casefold()
    unit = ('percentage_points' if suffix.endswith('百分点') or suffix in {'percentage point','percentage points'} else
            'percent' if suffix in {'%', '％','percent'} else 'raw')
    return {'literal': literal, 'number': number, 'value': value, 'unit': unit,
            'notation': 'scientific' if exponent_text else 'fixed',
            'fraction_digits': fraction_digits, 'exponent': exponent,
            'rounding_quantum': Decimal((0, (1,), exponent - fraction_digits))}


def literal_value_for_unit(atom, source_unit):
    """Normalize spelling against the given source's own explicitly known unit.

    This never infers a source unit, authorizes a data rule or replaces the
    expression owner's scale, hypothetical-use and producer-role checks.
    """
    if not isinstance(atom, dict) or not {'literal', 'number', 'unit'}.issubset(atom):
        _fail('单位归一须使用宿主扫描的完整原数量。')
    spec = literal_spec(atom['literal'])
    if (not isinstance(atom['number'], str) or len(atom['number']) > MAX_LITERAL_CHARS
            or atom['unit'] != spec['unit']):
        _fail('数量解析元数据与原文字面不一致。')
    try:
        if Decimal(atom['number']) != spec['value']:
            _fail('数量解析值与原文字面不一致。')
    except InvalidOperation:
        _fail('数量解析值与原文字面不一致。')
    value = spec['value']
    if spec['unit'] == 'raw':
        return value
    if not isinstance(source_unit, str):
        _fail('原来源单位未知，不能授予百分比或百分点表示。')
    if spec['unit'] == 'percent':
        if source_unit in {'alpha', 'probability', 'proportion', 'fraction', 'ratio'}:
            sign, digits, exponent = value.as_tuple()
            return Decimal((sign, digits, exponent - 2))
        if source_unit in {'percent', '%', '百分比'}:
            return value
    elif spec['unit'] == 'percentage_points' and source_unit in {'percentage_points', '百分点'}:
        return value
    _fail('原来源单位不支持该百分比或百分点表示，未知单位不能推断。')


def _unary_sign(text, start):
    """A sign after an expression operand is binary, not part of its RHS token."""
    if not start or text[start - 1] not in '+-−':
        return start
    sign = start - 1
    before = sign - 1
    if before < 0:
        return sign
    previous = text[before]
    # Only an adjacent operand can supply a binary operator boundary. Do not
    # cross prose whitespace and reinterpret the preceding English word.
    if previous.isascii() and (previous.isalnum() or previous in '_.') or previous in ')]}）':
        return start
    return sign


def numeric_atoms(original, *, opaque_spans=()):
    """Retain whole exponent/sign spelling and exact original source offsets."""
    if not isinstance(original, str):
        _fail('原数量来源必须为文本。')
    result = []
    for match in _TOKEN.finditer(original):
        start, end = _unary_sign(original, match.start()), match.end()
        opaque = any(span['start'] <= start < end <= span['end'] for span in opaque_spans)
        incomplete = (not opaque and end < len(original) and original[end] in 'eE'
                and (end + 1 == len(original) or original[end + 1] in '+-−' or original[end + 1].isdigit()))
        if incomplete:
            end += 1
            if end < len(original) and original[end] in '+-−':
                end += 1
        literal = original[start:end]
        try:
            spec = literal_spec(literal)
        except ContractError as exc:
            # Enumerating a bad token is not accepting it. A single malformed
            # numeric claim must not prevent review of independent neighboring
            # text or an ordinary identifier. Proof consumers still call the
            # same strict literal parser; no valid-looking prefix is offered.
            result.append({'id': 'n'+str(len(result)), 'source': {'start': start, 'end': end},
                'literal': literal, 'number': None, 'unit': 'raw', 'parse_error': exc.code})
            continue
        result.append({'id': 'n' + str(len(result)), 'source': {'start': start, 'end': end},
                       'literal': literal, 'number': spec['number'], 'unit': spec['unit']})
    return result


from decimal import Decimal, InvalidOperation, localcontext, ROUND_HALF_EVEN

def _number(value):
    if type(value) not in (int, float):
        raise ContractError('answer_reference_number', '引用值不是有限原始数量。')
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise ContractError('answer_reference_number', '引用值不是有限原始数量。')
    if not result.is_finite():
        raise ContractError('answer_reference_number', '引用值不是有限原始数量。')
    return result

def literal_source_available(claim):
    """Read an executed program value without proving its business method.

    Runtime validates receipt/input/result identities before this projection.
    The native method gap still blocks completion of the requested result.
    """
    target=claim.get('target', {})
    if (target.get('tool')=='synthesize_time_series'
            and any(proof.get('result_path',[])[:1]==['source_identities'] for proof in claim.get('basis_refs',()))):
        return False  # archived identity metadata is readable data, not a measurement source
    for tool,member,metadata in [('forecast','forecast','forecast_method'),
                               ('synthesize_time_series','aligned_data','synthesis_method')]:
        if (target.get('tool')==tool and target.get(metadata,{}).get('status') in {'supported','partial'}
                and any(proof.get('result_path')==[member] for proof in claim.get('basis_refs',()))):
            # The original finite cells remain operands; completion gaps,
            # unknown cells and method strength retain their separate owners.
            return claim.get('value') is not None
    return claim.get('value') is not None and (not target.get('completion_gap') or (
        target.get('tool')=='run_python' and
        target['completion_gap'].get('status')=='evidence_insufficient' and
        target.get('business_product', {}).get('kind') in {'measurement','table','series','fit','forecast','scenario'}))

def _format(value, decimals, style):
    with localcontext() as ctx:
        ctx.prec = max(50, len(value.as_tuple().digits) + abs(value.as_tuple().exponent) + 12)
        ctx.rounding = ROUND_HALF_EVEN
        rounded = value if decimals is None else value.quantize(Decimal(1).scaleb(-decimals))
    shown = str(rounded) if decimals is None else format(rounded, 'f')
    return shown + ('%' if style == 'percent' else '个百分点' if style == 'percentage_points' else ''), rounded
