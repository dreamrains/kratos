"""Dependencies of a segment already checked by the host reference compiler."""


def mechanical_source_refs(bindings):
    """Project sources from canonical host bindings after original validation."""
    claims, requests, rules, products = {}, {}, {}, {}
    for binding in bindings:
        kind, proof = binding['kind'], binding['proof']
        if kind == 'rule':
            rules[proof['rule_id']] = None
        elif kind == 'request_literal':
            requests[proof['requirement_id']] = None
        elif kind == 'execution_text':
            origin = proof['origin']
            products[(origin['product_kind'], origin['product_ref'])] = None
        elif kind == 'program_arithmetic':
            claims.update(dict.fromkeys(row['claim_id'] for row in proof['origins']))
        elif kind in {'quantity', 'coordinate', 'expression'}:
            if proof.get('authority') == 'declared_arithmetic_only':
                claims.update(dict.fromkeys(proof['source_claim_refs']))
            elif 'claim_id' in proof:
                claims[proof['claim_id']] = None
            else:
                claims.update(dict.fromkeys(row['claim_id'] for row in proof['bindings']))
    return {'claims': list(claims), 'requirements': list(requests), 'rules': list(rules),
            'products': [{'kind':kind,'ref':ref} for kind,ref in products]}


from data_agent.agent.publication.review_contract import AGGREGATE_KINDS

def review_evidence_refs(request, part):
    """The host requirement owns evidence; a prose citation is not a grant."""
    if 'review_claim_refs' in part:
        return list(dict.fromkeys(part['requirement_ids'] + part['review_claim_refs']
            + (part.get('support_refs', []) if part.get('kind') in AGGREGATE_KINDS else [])))
    visible = {claim['id'] for claim in request['claims']}
    owned = [cid for req in request['requirements'] if req['id'] in part['requirement_ids']
             for cid in req.get('context_claim_ids', req['claim_ids']) if cid in visible]
    return list(dict.fromkeys(part['requirement_ids'] + part['claim_refs'] + owned
        + (part.get('support_refs', []) if part.get('kind') in AGGREGATE_KINDS else [])))
