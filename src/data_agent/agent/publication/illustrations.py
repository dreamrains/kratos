"""Bounded, local examples. Their constants never identify real products."""
from datetime import date
from decimal import Decimal, localcontext
import re

from .contracts import ContractError, digest, encode


def schema():
    number = {'type': 'number', 'minimum': -1e100, 'maximum': 1e100}
    display = {'type': 'object', 'additionalProperties': False,
               'required': ['style', 'decimals'], 'properties': {
                   'style': {'enum': ['raw', 'percent']},
                   'decimals': {'type': 'integer', 'minimum': 0, 'maximum': 8}}}
    name = {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,31}$'}
    return {'type': 'object', 'additionalProperties': False,
        'required': ['label', 'constants', 'runs'], 'properties': {
            'label': {'type': 'string', 'minLength': 1, 'maxLength': 100},
            'constants': {'type': 'object', 'minProperties': 1, 'maxProperties': 32,
                          'propertyNames': name, 'additionalProperties': number},
            'runs': {'type': 'array', 'minItems': 1, 'maxItems': 128, 'items': {'oneOf': [
                {'type': 'object', 'additionalProperties': False, 'required': ['text'],
                 'properties': {'text': {'type': 'string', 'minLength': 1, 'maxLength': 12000}}},
                {'type': 'object', 'additionalProperties': False, 'required': ['constant'],
                 'properties': {'constant': name, 'display': display}},
                {'type': 'object', 'additionalProperties': False, 'required': ['calculation', 'display'],
                 'properties': {'calculation': {'type': 'object', 'additionalProperties': False,
                     'required': ['op', 'inputs'], 'properties': {
                         'op': {'enum': ['sum', 'difference', 'product', 'ratio']},
                         'inputs': {'type': 'array', 'minItems': 2, 'maxItems': 2, 'items': name}}},
                     'display': display}},
                {'type': 'object', 'additionalProperties': False, 'required': ['label', 'kind'],
                 'properties': {'label': {'type': 'string', 'maxLength': 100},
                                'kind': {'enum': ['date', 'version']}}},
                {'type': 'object', 'additionalProperties': False, 'required': ['denied_quote', 'denial'],
                 'properties': {'denied_quote': {'type': 'string', 'minLength': 1, 'maxLength': 2000},
                                'denial': {'type': 'string', 'minLength': 1, 'maxLength': 100}}}
            ]}}}}


def compile_example(example):
    """Return exact text and reproducible proof; no I/O or real-data namespace."""
    from jsonschema import Draft7Validator
    from data_agent.agent.publication.numeric_literals import _format
    from .numeric_literals import numeric_atoms
    from .answer_expressions import _difference,_ratio,_hundred

    def fail(reason):
        raise ContractError('answer_reference_example', reason)

    if not Draft7Validator(schema()).is_valid(example):
        fail('示例声明不符合有界局部合同。')
    constants = {key: Decimal(str(value)) for key, value in example['constants'].items()}
    if any(not value.is_finite() for value in constants.values()):
        fail('示例常量必须有限。')
    pieces, roles = [], []
    offset = 0
    denials = []
    for run in example['runs']:
        if 'text' in run:
            literal = run['text']
            if numeric_atoms(literal):
                fail('示例自然文字中的数量须独立声明，不能整体豁免。')
            kind = 'text'
        elif 'label' in run:
            literal, kind = run['label'], run['kind']
            if kind == 'date':
                try:
                    valid = date.fromisoformat(literal).isoformat() == literal
                except ValueError:
                    valid = False
            else:
                valid = re.fullmatch(r'v\d+(?:\.\d+){0,3}', literal) is not None
            if not valid:
                fail('说明标签须为完整日期或版本，不能冒充实际来源。')
        elif 'denied_quote' in run:
            literal, kind = run['denied_quote'], 'denied_quote'
            denials.append(run['denial'])
        else:
            try:
                if 'constant' in run:
                    value = constants[run['constant']]
                else:
                    calculation = run['calculation']
                    a, b = [constants[key] for key in calculation['inputs']]
                    with localcontext() as context:
                        context.prec = 90
                        if calculation['op'] == 'sum': value = a + b
                        elif calculation['op'] == 'difference': value = _difference(a,b)
                        elif calculation['op'] == 'product': value = a * b
                        elif b: value = _ratio(a,b)
                        else: fail('示例分母不能为零。')
            except KeyError:
                fail('示例运算只能引用本地声明的常量。')
            display = run.get('display', {'style': 'raw', 'decimals': None})
            with localcontext() as context:
                context.prec = 120
                if display['style'] == 'percent': value = _hundred(value)
                literal, _ = _format(value, display['decimals'], display['style'])
            kind = 'example_arithmetic' if 'calculation' in run else 'example_constant'
        pieces.append(literal)
        if kind != 'text':
            roles.append({'source': {'start': offset, 'end': offset + len(literal)},
                          'literal': literal, 'kind': kind})
        offset += len(literal)
    text = ''.join(pieces)
    if len(text) > 12000 or text.count(example['label']) != 1:
        fail('示例标签须明确且唯一地出现在同段原文。')
    if any(text.count(denial) != 1 for denial in denials):
        fail('被否定的示例引文须保留同段明确否定说明。')
    return text, {'authority': 'illustration_only_not_result_or_rule',
                  'declaration_sha256': digest(encode(example)), 'roles': roles,
                  'label': example['label'], 'text_sha256': digest(text)}
