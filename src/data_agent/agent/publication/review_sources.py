"""Dependencies of a segment already checked by the host reference compiler."""


def mechanical_source_refs(bindings):
    """Project sources from canonical host bindings after original validation."""
    claims, requests, rules = {}, {}, {}
    for binding in bindings:
        kind, proof = binding['kind'], binding['proof']
        if kind == 'rule':
            rules[proof['rule_id']] = None
        elif kind == 'request_literal':
            requests[proof['requirement_id']] = None
        elif kind == 'program_arithmetic':
            claims.update(dict.fromkeys(row['claim_id'] for row in proof['origins']))
        elif kind in {'quantity', 'coordinate', 'expression'}:
            if 'claim_id' in proof:
                claims[proof['claim_id']] = None
            else:
                claims.update(dict.fromkeys(row['claim_id'] for row in proof['bindings']))
    return {'claims': list(claims), 'requirements': list(requests), 'rules': list(rules)}
