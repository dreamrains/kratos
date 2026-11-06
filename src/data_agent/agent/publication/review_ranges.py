"""Exact host ranges for the single review, without copied prose anchors.

Ranges describe original text only. They neither classify obligations nor grant
evidence, and every custom interval remains bounded by its actual owner.
"""
from copy import deepcopy

from .contracts import ContractError, digest, encode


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
