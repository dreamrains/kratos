"""Render the typed author arguments the fixed models still build as the frozen Markdown.

Fixed test authors keep describing their intent the way they always did
(which products they select, which scalars they cite). This module turns that
into the syntax of the frozen author entry: ordinary blocks, a product marker
per selected product, value markers for scalar references and one leading
calculations fence. It is the only place that knows the retired typed shape.

Anything the frozen contract has no carrier for is refused with a clear error,
so a fixed author that still relies on it gets rewritten instead of being
changed silently.
"""
import json

DECLARABLE = frozenset({'difference', 'ratio', 'percent_change', 'percentage_point_change', 'sum', 'product'})
RETIRED = ('purpose', 'position', 'literal_references', 'text_units')


class UnsupportedAuthorInput(ValueError):
    """The typed input uses a carrier the frozen Markdown author entry does not have."""


def _example_text(example):
    """A hypothetical example is ordinary text: its stated constants and their arithmetic."""
    from decimal import Decimal
    from data_agent.agent.publication.numeric_literals import _format

    constants = {name: Decimal(str(value)) for name, value in example['constants'].items()}
    pieces = []
    for row in example['runs']:
        literal = row.get('text', row.get('label', row.get('denied_quote')))
        if literal is not None:
            pieces.append(literal)
            continue
        if 'constant' in row:
            value = constants[row['constant']]
        else:
            first, second = (constants[key] for key in row['calculation']['inputs'])
            operation = row['calculation']['op']
            if operation == 'ratio' and not second:
                raise UnsupportedAuthorInput('example ratio with a zero denominator')
            value = {'sum': first + second, 'difference': first - second, 'product': first * second,
                     'ratio': first / second}[operation]
        display = row.get('display', {'style': 'raw', 'decimals': None})
        if display['style'] == 'percent':
            value *= 100
        pieces.append(_format(value, display['decimals'], display['style'])[0])
    return ''.join(pieces)


def _runs_text(runs, declarations):
    parts = []
    for run in runs:
        if 'text' in run:
            parts.append(run['text'])
        elif 'ref' in run:
            parts.append('[[value:%s]]' % run['ref'])
        elif 'coordinate_label' in run:
            parts.append(run['coordinate_label'])
        elif 'example' in run:
            parts.append(_example_text(run['example']))
        elif 'program_arithmetic' in run:
            # The program already produced every operand; cite its result.
            for row in run['program_arithmetic']['runs']:
                if 'text' in row:
                    parts.append(row['text'])
                else:
                    parts.append('[[value:%s]]' % (row['ref'] if 'ref' in row else row['calculation']['result']))
        elif 'expression' in run:
            expression = run['expression']
            if expression['op'] == 'raw':
                parts.append('[[value:%s]]' % expression['inputs'][0])
            elif expression['op'] in DECLARABLE:
                identity = 'c%d' % (len(declarations) + 1)
                declarations.append({'id': identity, 'op': expression['op'], 'inputs': list(expression['inputs'])})
                parts.append('[[value:%s]]' % identity)
            else:
                raise UnsupportedAuthorInput('expression op %r has no frozen Markdown carrier' % expression['op'])
        else:
            raise UnsupportedAuthorInput('unknown run %r' % sorted(run))
    return ''.join(parts)


def markdown_from_typed(arguments: dict) -> str:
    """Frozen Markdown with the same content and order the typed entry composed.

    The typed entry showed every selected product between the text marked
    "before_products" and the remaining text; the Markdown keeps that order.
    """
    if arguments.get('presentation'):
        raise UnsupportedAuthorInput('presentation slots have no frozen Markdown carrier yet')
    declarations, before, after, selected = [], [], [], []
    for item in arguments.get('content', []):
        if 'product' in item:
            if item['product'] not in selected:
                selected.append(item['product'])
            continue
        block = _runs_text(item.get('runs') or [{'text': item['text']}], declarations)
        (before if item.get('position') == 'before_products' else after).append(block)
    selected.extend(slot for slot in arguments.get('products', ()) if slot not in selected)
    blocks = before + ['[[product:%s]]' % slot for slot in selected] + after
    text = '\n\n'.join(block for block in blocks if block != '')
    if declarations:
        text = '```calculations\n' + json.dumps(declarations, ensure_ascii=False, indent=2) + '\n```\n\n' + text
    return text
