"""Bind an explicit canonical source-scale declaration to the existing owner.

This is not a value_scale inference. Reads only rebuild the original proof;
the successful producer receipt is the sole entry that may persist a choice.
"""
from copy import deepcopy
import re


def declaration_proof(*, session_id, canonical_history, source_message_ref,
                      dataset, column):
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication.contracts import digest, encode
    from data_agent.agent.publication.requirements import _source

    ctx = get_current_context()
    if ctx is None or ctx.session_id != session_id or not isinstance(column,str) or not column:
        return None
    try:
        original = _source(canonical_history, source_message_ref)
        roots = [r for r in ctx.analysis_state.answer_requirements if r.get('request_root')
                 and r.get('source_message_ref') == source_message_ref
                 and r.get('original_text') == original]
        if len(roots) != 1:
            return None
        root = roots[0]
        owner = next(r for r in ctx.analysis_state.answer_requirements
                     if r['id'] == root.get('business_requirement_id', root['id']))
        identities = owner.get('source_data_identities', {})
        identity = identities.get(dataset)
        # Rebuilds also run behind the host-only storage facade. Use the
        # receipt equality operation: no raw-data permission or proxy method
        # is assumed on the storage object used by the existing owner.
        if (not isinstance(identity,dict)
                or not ctx.workspace._receipt_identity_matches(dataset, identity)):
            return None
        # An unqualified same-name column may cover only the sources actually
        # named and bound by this original. It never locates another dataset.
        if len(identities) > 1 and any(not re.search(
                r'(?<![A-Za-z0-9_])' + re.escape(name) + r'(?![A-Za-z0-9_])', original)
                for name in identities):
            return None
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        return None
    scales = {'小数比例': 'fraction', '百分数原值': 'percentage_points'}
    names='|'.join(re.escape(name) for name in sorted(identities,key=len,reverse=True))
    pattern = re.compile(r'\s*(?:(?P<dataset>'+names+r')[.．的])?'
                         + re.escape(column) + r'\s*(?:是|为)\s*(?P<scale>小数比例|百分数原值)\s*')
    matches = []
    protected = [m.span() for m in re.finditer(r'```[\s\S]*?```|~~~[\s\S]*?~~~|'
                 r'“[^”]*”|‘[^’]*’|"[^"\n]*"|\x27[^\x27\n]*\x27', original)]
    for sentence in re.finditer(r'[^。；;\n!?！？]+', original):
        text = sentence.group()
        prefix=original[:sentence.start()]
        if column in text and any(scale in text for scale in scales) and (prefix.count('```')%2 or prefix.count('~~~')%2):
            return None
        if column not in text or not any(scale in text for scale in scales):
            continue
        # A condition, negation or quoted declaration is not an assertion of
        # the current source unit, including a declaration inside a code block.
        if (re.search(r'如果|若|假设|示例|例如|原文|引用|不要|并非|不是|不确定|未确认', text)
                or any(a < sentence.end() and sentence.start() < b for a, b in protected)):
            return None
        for clause in re.finditer(r'[^，,]+', text):
            words = clause.group()
            if column not in words or not any(scale in words for scale in scales):
                continue
            match = pattern.fullmatch(words)
            if match is None:
                return None
            named = match['dataset']
            if named and named != dataset:
                continue
            exact = words.strip()
            start = sentence.start() + clause.start() + len(words) - len(words.lstrip())
            matches.append((start, exact, scales[match['scale']]))
    if len(matches) != 1:
        return None
    start, exact, response = matches[0]
    if original.count(exact) != 1:
        return None
    return {'schema': 'canonical_source_scale.v1', 'request_id': root['id'],
            'source_message_ref': source_message_ref, 'source_sha256': digest(original),
            'source': {'start': start, 'end': start + len(exact)}, 'text': exact,
            'dataset': dataset, 'column': column, 'data_identity': deepcopy(identity),
            'response': response, 'identity_sha256': digest(encode(identity))}


def receipt_declaration(context, receipt):
    from data_agent.session.history import load_canonical_history
    args = receipt.get('arguments', {})
    roots = [r for r in context.analysis_state.answer_requirements
             if r['id'] == receipt.get('request_requirement_id') and r.get('request_root')]
    if len(roots) != 1 or receipt.get('tool_name') != 'curve_fitting':
        return None
    proof = declaration_proof(session_id=context.session_id,
        canonical_history=load_canonical_history(context.session_id),
        source_message_ref=roots[0]['source_message_ref'],
        dataset=args.get('name'), column=args.get('y_col', ''))
    if proof and receipt.get('data_identities', {}).get(proof['dataset']) == proof['data_identity']:
        return proof
    return None


def bind_receipt_declaration(loop, receipt):
    from data_agent.agent.confirmation.runtime import build_measurement_mapping_candidate
    from data_agent.session.history import load_canonical_history

    proof = receipt_declaration(loop.context, receipt)
    if proof is None:
        return
    service = loop._confirmation_runtime()
    loaded = service._store(loop.session_id).read_only()
    if loaded.integrity_status != 'ok':
        return
    # An existing material choice (including raw/unconfirmed or a skip) is
    # never overridden by this automatic bridge. Native read guards remain.
    if any(r.source == 'host_measurement_mapping.v1'
           and r.data_version == proof['data_identity']['version_id']
           and r.resolution_params.get('measurement_mapping', {}).get('dataset') == proof['dataset']
           and r.resolution_params.get('measurement_mapping', {}).get('column') == proof['column']
           for r in loaded.records.values()):
        return
    args = receipt['arguments']
    frame = loop.context.workspace.get(proof['dataset'])
    x = args.get('x_col', '')
    if not x or x not in frame:
        return
    try:
        values = list(frame[x])
        if not values or any(type(v) is bool or int(v) != v for v in values):
            return
        start, end = min(int(v) for v in values), max(int(v) for v in values)
    except (TypeError, ValueError, OverflowError):
        return
    candidate = build_measurement_mapping_candidate(session_id=loop.session_id,
        turn_id='source_declaration_' + proof['source_message_ref'], workspace=loop.context.workspace,
        canonical_history=load_canonical_history(loop.session_id),
        source_message_ref=proof['source_message_ref'], exact_span=proof['text'],
        dataset=proof['dataset'], column=proof['column'], x_column=x,
        x_start=start, x_end=end, source_declaration=True)
    if candidate is None:
        return
    # The owner validates the exact canonical proof again. It records the
    # already-provided declaration without creating a user suspension/reply.
    service.bind_source_declaration(candidate)
