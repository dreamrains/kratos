"""Bind explicit prose quantities through the existing typed compiler.

Choose the producer role before inspecting its value. An ambiguous phrase
or an unrecognized calculation remains open, even if a number happens to
match some other current product.
"""
import re

from .contracts import ContractError, digest


_DAY = r'[Dd]\s*(\d+)'
_RATIO = re.compile(r'(?:' + _DAY + r'\s*[/／]\s*' + _DAY +
                    r'|' + _DAY + r'\s*(?:与|和)\s*' + _DAY + r'\s*(?:的)?比值'
                    r'|' + _DAY + r'\s*(?:约)?为\s*' + _DAY + r'\s*的)\s*(?:约|为|是|≈|=|：|:)*\s*')
_AT_DAY = re.compile(_DAY + r'\s*(?:的留存)?\s*(?:约为|为|是|=|：|:|[（(])\s*$')
_OPERATOR = re.compile(r'\s*(?:约|为|是|达|=|≈|:|：|[（(])*\s*$')
_LABELS = {
    'rows': ('记录数', '记录条数', '行数'),
    'sum': ('合计', '总和', '总额'),
    'mean': ('均值', '平均值'),
    'std': ('标准差',),
    'min': ('最小值',),
    'max': ('最大值',),
}


def _published(request):
    result = {ref for req in request['requirements'] if not req.get('inherited_answer')
              for key in ('claim_ids', 'direct_product_refs') for ref in req.get(key, [])}
    result.update(node['ref'] for node in request.get('answer_context', {}).get('nodes', [])
                  if node['kind'] == 'claim' and 'error' not in node)
    return result


def _role_candidates(catalog, text, span, published):
    left = re.split(r'[。；;！？!?\n]', text[:span['start']])[-1][-150:]
    after = text[span['end']:span['end'] + 18]
    numbers = [(ref, row) for ref, row in catalog.items() if row['kind'] == 'quantity'
               and row['claim_id'] in published and not row['_claim'].get('target', {}).get('completion_gap')]
    points = [(ref, row) for ref, row in numbers if row['producer_role']['kind'] == 'observed_curve_value'
              and row.get('coordinate') and row['path'][-1:] == ['y']]
    # An explicit ratio selects two coordinates from one actual series.
    matches = list(_RATIO.finditer(left))
    if matches:
        ratio = matches[-1]
        a, b = [int(g) for g in ratio.groups() if g is not None]
        rest = left[ratio.end():].strip()
        if not rest and re.match(r'\s*[/／]\s*\d', after):
            return [{'ref': ref} for ref, row in points if row['coordinate']['x'] == a]
        if not rest or re.fullmatch(r'[+\-−.\d]+\s*[/／]\s*[+\-−.\d]+\s*[≈=]\s*', rest):
            return [{'expression': {'op': 'ratio', 'inputs': [{'ref': nref}, {'ref': dref}]}}
                    for nref, n in points for dref, d in points
                    if n['claim_id'] == d['claim_id'] and n['coordinate']['x'] == a
                    and d['coordinate']['x'] == b]
        # When the author printed both operands before the result, preserve
        # their left/right coordinate roles as well as the computed ratio.
        if re.fullmatch(r'[+\-−.\d]+\s*[/／]\s*', rest):
            return [{'ref': ref} for ref, row in points if row['coordinate']['x'] == b]
    if day := _AT_DAY.search(left):
        return [{'ref': ref} for ref, row in points if row['coordinate']['x'] == int(day[1])]
    result = []
    for ref, row in numbers:
        if row['path']:
            continue
        target = row['_claim'].get('target', {})
        statistic, metric = target.get('statistic'), target.get('metric')
        labels = _LABELS.get(statistic, ())
        label_end = any(re.search(re.escape(label) + _OPERATOR.pattern, left) for label in labels)
        if statistic == 'rows' and (label_end or re.match(r'\s*(?:条记录|行记录|行数据)', after)):
            result.append({'ref': ref})
        elif metric and labels and any(re.search(
                r'(?<![A-Za-z0-9_])' + re.escape(metric) + r'(?![A-Za-z0-9_])\s*(?:的|：|:)?\s*'
                + re.escape(label) + _OPERATOR.pattern, left) for label in labels):
            result.append({'ref': ref})
    return result


def bind_free_literals(request, part):
    """Return the same text and original proof format, without guessing ties."""
    from .answer_references import part_reference_catalog, verify_literal
    from .review_contract import quantity_atoms

    pending = quantity_atoms(request, part)
    if not pending:
        return part
    catalog, published = part_reference_catalog(request, part), _published(request)
    text = part['text']
    proof = list(part.get('host_bindings', []))
    for atom in pending:
        if atom.get('parse_error'):
            continue
        span = atom['source']
        candidates = _role_candidates(catalog, text, span, published)
        if len(candidates) != 1:
            continue
        try:
            binding = verify_literal(candidates[0], catalog, atom['literal'], context_text=text)
        except ContractError:
            continue
        binding.update(source=span, text_sha256=digest(text))
        proof.append(binding)
    return {**part, 'host_bindings': sorted(proof, key=lambda binding: binding['source']['start'])}
