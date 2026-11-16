"""Host literal and correction validation shared by current and historical readers."""
from copy import deepcopy

from .contracts import ContractError, digest, encode, fields
from .numeric_literals import numeric_atoms


def _source_literal_roles(request, part):
    """Resolve original syntax before either authored or reviewed partitions."""
    from .answer_references import literal_roles
    origin = part.get('text_origin')
    if origin is None:
        return literal_roles(request, part)
    if not isinstance(origin, dict) or 'text' not in origin:
        raise ContractError('audit_literal_units', '原文单元须保本次唯一完整父文，缺失或父来源循环时拒绝。')
    fields(origin, {'parent_part_id', 'text', 'sha256', 'source', 'substring_sha256'})
    parent_text, span = origin['text'], origin['source']
    parent_hash, child_hash = origin['sha256'], origin['substring_sha256']
    if (not isinstance(parent_text, str) or not isinstance(span, dict)
            or set(span) != {'start', 'end'} or type(span['start']) is not int or type(span['end']) is not int
            or not 0 <= span['start'] < span['end'] <= len(parent_text)
            or parent_hash != digest(parent_text)
            or parent_text[span['start']:span['end']] != part['text']
            or child_hash != digest(part['text'])):
        raise ContractError('audit_literal_units', '原文单元身份不属于原父片段。')
    start, end = span['start'], span['end']
    parent_roles = literal_roles(request, dict(part, text=parent_text))
    if any(token['source']['start'] < boundary < token['source']['end']
           for token in numeric_atoms(parent_text, opaque_spans=[r['source'] for r in parent_roles]) for boundary in (start, end)):
        raise ContractError('audit_literal_units', '不能把一个原文字面数量拆开。')
    roles = []
    # A slice cannot turn an inline number into a list marker or a filename
    # suffix into a new label.
    for role in parent_roles:
        source = role['source']
        if source['end'] <= start or end <= source['start']:
            continue
        if not start <= source['start'] < source['end'] <= end:
            raise ContractError('audit_literal_units', '不能拆断一个完整来源标签或语法身份。')
        item = deepcopy(role)
        item['source'] = {'start': source['start']-start, 'end': source['end']-start}
        roles.append(item)
    return roles


def literal_evidence(request, part):
    """Only recompiled host references and original typed roles cover digits."""
    from .answer_references import validate_host_bindings
    return validate_host_bindings(request, part), _source_literal_roles(request, part)


def analyze_literals(request, part):
    evidence = literal_evidence(request, part)
    return (*evidence, quantity_atoms(request, part, evidence=evidence))


def literal_identity(part):
    return digest(encode([part.get(key) for key in (
        'purpose', 'text', 'requirement_ids', 'claim_refs', 'host_bindings', 'text_origin')]))


def scoped_literal_evidence(request, part):
    return request.get('_text_evidence', {}).get(literal_identity(part)) or analyze_literals(request, part)


def part_numeric_atoms(request, part):
    """Known complete identities get their role before numeric syntax checks."""
    roles = _source_literal_roles(request, part)
    return numeric_atoms(part['text'], opaque_spans=[r['source'] for r in roles])


def quantity_atoms(request, part, *, evidence=None):
    """Return quantities outside the current segment's validated literal spans."""
    bindings, roles = literal_evidence(request, part) if evidence is None else evidence
    spans = [row['source'] for row in bindings + roles]
    return [atom for atom in numeric_atoms(part['text'], opaque_spans=[r['source'] for r in roles]) if not any(
        span['start'] <= atom['source']['start'] and atom['source']['end'] <= span['end']
        for span in spans)]


def quantity_binding_context(host, *, requirements=None, rule_context=None):
    """Actual snapshot inputs; generation/intent flags grant no quantity role."""
    return {'claims':host['claims'],
            'requirements':host['requirements'] if requirements is None else requirements,
            'rule_context':rule_context or {},
            '_result_context':bool(host['data_identities'] or host.get('uses_result_context'))}


def unmeasured_knowledge_candidate(request, part):
    """Input provenance for the existing semantic review, never an exemption.

    These numbers have no empirical authority. Only the current typed review
    can retain the proposed knowledge and settle its original question; its
    gap/unavailable paths never acquire a numeric binding or a data product.
    Ordinary result-context prose keeps the strict receipt quantity contract.
    """
    return (request.get('_result_context') is False
            and part.get('kind')=='text' and part.get('purpose')=='knowledge'
            and not request['claims']
            and not request.get('answer_context',{}).get('selected_products')
            and not any(r.get('business_context') or r.get('necessary_scope')
                        or r.get('claim_ids') or r.get('artifact_ids')
                        for r in request['requirements']))


def compile_correction(request, part, runs, *, retained=None, knowledge_review=False):
    """A correction may use verified references without choosing new products."""
    from .answer_references import compile_runs, part_reference_catalog, selected_inline_claim_refs
    if not isinstance(runs, list) or any(isinstance(run, dict) and 'expression' in run for run in runs):
        raise ContractError('audit_correction', '审核纠偏只可引用现有产品，不发起新计算。')
    compiled = compile_runs(runs, part_reference_catalog(request, part), retained=retained)
    if not compiled['text'].strip() or compiled['text'] == part['text']:
        raise ContractError('audit_correction', '纠偏须给出实际变化的非空正文。')
    corrected = {**part, 'text': compiled['text'], 'host_bindings': compiled['host_bindings']}
    corrected.pop('text_origin', None)
    evidence = analyze_literals(request, corrected)
    unbound = evidence[2]
    if unbound:
        from collections import Counter
        original_literals=Counter(a['literal'] for a in scoped_literal_evidence(request, part)[2])
        retained_literals=Counter(a['literal'] for a in unbound)
        if (not knowledge_review or not unmeasured_knowledge_candidate(request,part)
                or retained_literals-original_literals):
            raise ContractError('audit_correction_quantity', '纠偏中的实际数量须用当前已核引用；知识修订不得新增无据数字。')
    original = set(selected_inline_claim_refs(part.get('host_bindings', [])))
    corrected_products = set(selected_inline_claim_refs(corrected['host_bindings']))
    published = {row['ref'] for row in request.get('answer_context', {}).get('selected_products', ())
                 if row['kind'] == 'claim' and set(part['requirement_ids']).intersection(row.get('requirement_ids', ()))}
    if not original <= corrected_products <= original | published:
        raise ContractError('audit_correction_products', '审核纠偏不得移除或新增终稿选择的产品。')
    return corrected, evidence
