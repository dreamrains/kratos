"""Exact host ranges for the single review, without copied prose anchors.

Ranges describe original text only. They neither classify obligations nor grant
evidence, and every custom interval remains bounded by its actual owner.
"""
from copy import deepcopy

from .contracts import ContractError, digest, encode


def range_schema(original, offered):
    ids = [row['id'] for row in offered]
    return {'oneOf': [
        {'type': 'object', 'additionalProperties': False, 'required': ['first', 'last'],
         'properties': {'first': {'enum': ids} if ids else {'not': {}},
                        'last': {'enum': ids} if ids else {'not': {}}}},
        {'type': 'object', 'additionalProperties': False, 'required': ['start', 'end'],
         'properties': {'start': {'type': 'integer', 'minimum': 0, 'maximum': len(original)},
                        'end': {'type': 'integer', 'minimum': 1, 'maximum': len(original)}}}]}


def resolve_range(original, selection=None, *, offered=(), default=None, allowed=None, protected=(), atoms=None):
    """Return an exact nonempty interval; never search or repair a quote."""
    allowed = allowed or {'start': 0, 'end': len(original)}
    if selection is None:
        span = deepcopy(default if default is not None else allowed)
    elif isinstance(selection, dict) and set(selection) == {'first', 'last'}:
        rows = {row['id']: row['source'] for row in offered}
        if selection['first'] not in rows or selection['last'] not in rows:
            raise ContractError('audit_literal_anchor', '范围不属于实际宿主原文目录。')
        span = {'start': rows[selection['first']]['start'], 'end': rows[selection['last']]['end']}
    elif isinstance(selection, dict) and set(selection) == {'start', 'end'}:
        span = deepcopy(selection)
    else:
        raise ContractError('audit_literal_anchor', '范围须选择宿主区间或精确原坐标。')
    if (not isinstance(original, str) or not isinstance(span, dict)
            or set(span) != {'start', 'end'} or any(type(span[k]) is not int for k in span)
            or not 0 <= allowed['start'] <= span['start'] < span['end'] <= allowed['end'] <= len(original)
            or not original[span['start']:span['end']].strip()):
        raise ContractError('audit_literal_anchor', '原文范围为空、越界或不属于本单元。')
    from .numeric_literals import numeric_atoms
    guards = [a['source'] for a in (numeric_atoms(original) if atoms is None else atoms)] + list(protected)
    if any(guard['start'] < boundary < guard['end']
           for guard in guards for boundary in (span['start'], span['end'])):
        raise ContractError('audit_literal_anchor', '原文范围不能切断数量、完整标签、引用或明示假设。')
    return span



def request_ranges(part, *, atoms=None):
    """Offer syntactic intervals, not a host guess of the user's requirements."""
    original = part['text']
    from .numeric_literals import numeric_atoms
    atoms = numeric_atoms(original) if atoms is None else atoms
    ends = [i + 1 for i, c in enumerate(original) if c in '。；;\n'
            and not any(a['source']['start'] < i + 1 < a['source']['end'] for a in atoms)]
    ends = sorted(set(ends + [len(original)]))
    if len(ends) > 32:
        ends = [len(original)]
    rows, start = [], 0
    for end in ends:
        if original[start:end].strip():
            rows.append({'id': 'r'+str(len(rows)), 'source': {'start': start, 'end': end},
                         'text': original[start:end]})
            start = end
        elif rows:
            rows[-1]['source']['end'] = end
            rows[-1]['text'] = original[rows[-1]['source']['start']:end]
            start = end
    return rows


def obligation_catalog(part):
    result = {}
    for anchor in part.get('retained_obligations', []):
        identity = [part.get('source_turn'), part['requirement_ids'], anchor]
        key = 'o_' + digest(encode(identity)).removeprefix('sha256:')[:16]
        if key in result:
            raise ContractError('audit_obligation_origin', '原义务身份重复。')
        result[key] = deepcopy(anchor)
    return result
