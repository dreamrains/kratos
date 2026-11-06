"""Current professional-source checks for the original single semantic review.

The model selects a proposition and its source. Values, units, paths and source
identities come from the host catalog; disposition is the sole semantic verdict.
Historical professional protocols are diagnosed separately in audit.py.
"""
from copy import deepcopy
from decimal import Decimal

from .contracts import ContractError, digest, encode, strict_loads
from .historical_review_contract import range_schema, resolve_range
from .review_ranges import request_ranges


def _catalog(request, part):
    from .answer_references import part_reference_catalog
    return part_reference_catalog(request, part)


def _quantity_schema(part, request):
    from .review_contract import part_numeric_atoms
    ids = [a['id'] for a in part_numeric_atoms(request, part)]
    token = {'enum': ids} if ids else {'not': {}}
    return {'oneOf': [
        {'type': 'object', 'additionalProperties': False, 'required': ['token'],
         'properties': {'token': token}},
        {'type': 'object', 'additionalProperties': False, 'required': ['tokens'],
         'properties': {'tokens': {'type': 'array', 'minItems': 2, 'maxItems': 2,
                                   'uniqueItems': True, 'items': token}}},
        {'type': 'object', 'additionalProperties': False, 'required': ['not_stated'],
         'properties': {'not_stated': {'const': True}}}]}


def check_schema(request, part):
    from .audit import reference_slots
    from .historical_review_contract import proposed_units
    from .review_contract import literal_evidence
    from .review_rules import rule_catalog
    from data_agent.tools.eda import constant_window_relation_schema
    catalog = _catalog(request, part)
    slots = reference_slots(request)
    requirements = {r['id']: r for r in request['requirements'] if r['id'] in part['requirement_ids']}
    def handles(kind):
        keys = [k for k, v in catalog.items() if v['kind'] == kind]
        return {'enum': keys} if keys else {'not': {}}
    source = range_schema(part['text'], proposed_units(request, part))
    from .review_contract import request_source_part, part_numeric_atoms
    rule_parts = [request_source_part(r) for r in requirements.values()]
    rule_ranges = [range_schema(p['text'], request_ranges(p, atoms=part_numeric_atoms(request,p))) for p in rule_parts]
    origins = rule_catalog(request)
    rule = {'type': 'object', 'additionalProperties': False, 'required': ['kind', 'requirement_ref'],
        'properties': {'kind': {'const': 'user_rule'},
            'requirement_ref': {'enum': [slot for slot, ref in slots.items() if ref in requirements]},
            'source': {'anyOf': deepcopy(rule_ranges)} if requirements else {'not': {}},
            'quantity': {'anyOf': [_quantity_schema(p, request) for p in rule_parts]} if requirements else {'not': {}},
            'unit_source': {'anyOf': deepcopy(rule_ranges)} if requirements else {'not': {}}}}
    scope = {'type': 'object', 'additionalProperties': False, 'required': ['kind', 'scope_ref'],
             'properties': {'kind': {'const': 'confirmed_scope'}, 'scope_ref': handles('confirmed_scope')}}
    project = [{'type': 'object', 'additionalProperties': False, 'required': ['kind', 'ref'],
                'properties': {'kind': {'const': kind},
                               'ref': {'enum': [k for k, r in origins.items() if r['kind'] == kind]}}}
               for kind in ('project_rule', 'method_condition') if any(r['kind'] == kind for r in origins.values())]
    product = {'type': 'object', 'additionalProperties': False, 'required': ['kind', 'quantity_ref'],
               'properties': {'kind': {'const': 'current_product'}, 'quantity_ref': handles('quantity')}}
    example = {'type': 'object', 'additionalProperties': False, 'required': ['kind'],
               'properties': {'kind': {'const': 'explicit_example'}, 'label': source}}
    unsupported = {'type': 'object', 'additionalProperties': False, 'required': ['kind'],
                   'properties': {'kind': {'const': 'unsupported'}}}
    threshold = {'type': 'object', 'additionalProperties': False,
        'required': ['kind', 'quantity', 'basis', 'asserted_as'],
        'properties': {'kind': {'const': 'action_threshold'}, 'source': source,
            'quantity': _quantity_schema(part, request), 'basis': {'oneOf': [product, rule, scope, *project, example, unsupported]},
            'rule_origin': {'oneOf': [rule, scope, *project]},
            'asserted_as': {'enum': ['applicable_rule', 'illustration']}}}
    arithmetic = {'type': 'object', 'additionalProperties': False,
        'required': ['kind', 'basis', 'premises'],
        'properties': {'kind': {'const': 'window_arithmetic'}, 'source': source,
            'basis': {'type': 'object', 'additionalProperties': False, 'required': ['kind', 'ref'],
                      'properties': {'kind': {'const': 'window_record'}, 'ref': handles('window_record')}},
            'premises': constant_window_relation_schema()}}
    return {'type': 'array', 'minItems': 0, 'maxItems': 32, 'items': {'oneOf': [threshold, arithmetic]}}


def normalize_checks(request, part, checks):
    """Translate public parent positions once, never ask for child offsets."""
    from .audit import reference_slots
    from .historical_review_contract import proposed_units
    from .numeric_literals import numeric_atoms
    result = deepcopy(checks)
    if not isinstance(result, list):
        return result
    origin = part.get('text_origin', {})
    parent = next((p for p in request['parts'] if p['part_id'] == origin.get('parent_part_id')), part)
    if parent is part:
        allowed = {'start': 0, 'end': len(part['text'])}
    else:
        allowed = {'start': origin['start'], 'end': origin['end']}
    offered = proposed_units(request, parent)
    from .review_contract import literal_evidence
    bindings, roles = literal_evidence(request, parent)
    protected = [row['source'] for row in bindings + roles]
    for binding in bindings:
        assumption = binding.get('run', {}).get('assumption')
        if assumption:
            start = parent['text'].index(assumption)
            protected.append({'start': start, 'end': start+len(assumption)})
    from .review_contract import part_numeric_atoms
    parent_tokens = part_numeric_atoms(request, parent)
    local_tokens = part_numeric_atoms(request, part)
    translated = {a['id']: b['id'] for a in parent_tokens for b in local_tokens
                  if a['source']['start'] == b['source']['start']+allowed['start']
                  and a['source']['end'] == b['source']['end']+allowed['start']}
    aliases = reference_slots(request)
    for check in result:
        if not isinstance(check, dict):
            continue
        span = resolve_range(parent['text'], check.get('source'), offered=offered, allowed=allowed, protected=protected, atoms=parent_tokens)
        check['source'] = {k: v-allowed['start'] for k, v in span.items()}
        quantity = check.get('quantity')
        if isinstance(quantity, dict):
            for key in ('token', 'tokens'):
                if key not in quantity:
                    continue
                tokens = [quantity[key]] if key == 'token' else quantity[key]
                if not isinstance(tokens, list) or any(t not in translated for t in tokens):
                    raise ContractError('audit_professional_source', '门槛数量不属于该原文单元。')
                quantity[key] = translated[tokens[0]] if key == 'token' else [translated[t] for t in tokens]
        basis = check.get('basis', {})
        if isinstance(basis, dict) and basis.get('kind') == 'explicit_example':
            label = resolve_range(parent['text'], basis.get('label'), offered=offered, allowed=allowed, protected=protected, atoms=parent_tokens)
            basis['label'] = {k: v-allowed['start'] for k, v in label.items()}
        for ref in [basis, check.get('rule_origin', {})]:
            if not isinstance(ref, dict) or ref.get('kind') != 'user_rule':
                continue
            rid = aliases.get(ref.get('requirement_ref'), ref.get('requirement_ref'))
            req = next((r for r in request['requirements'] if r['id'] == rid and rid in part['requirement_ids']), None)
            if req is None:
                raise ContractError('audit_threshold_origin', '原规则不属于该单元允许的原请求。')
            original = req.get('source_request', '')
            from .answer_references import literal_roles
            from .review_contract import request_source_part
            source_part = request_source_part(req)
            source_atoms = part_numeric_atoms(request, source_part)
            labels = [row['source'] for row in literal_roles(request, source_part)]
            ranges = request_ranges(source_part, atoms=source_atoms)
            ref['source'] = resolve_range(original, ref.get('source'), offered=ranges, protected=labels, atoms=source_atoms)
            if 'unit_source' in ref:
                ref['unit_source'] = resolve_range(original, ref['unit_source'], offered=ranges, protected=labels, atoms=source_atoms)
    return result


def _body_atoms(request, part, check):
    from .review_contract import part_numeric_atoms
    selection = check['quantity']
    if selection == {'not_stated': True}:
        return []
    ids = [selection['token']] if 'token' in selection else selection['tokens']
    atoms = {a['id']: a for a in part_numeric_atoms(request, part)}
    chosen = []
    for key in ids:
        atom = atoms[key]
        if not check['source']['start'] <= atom['source']['start'] < atom['source']['end'] <= check['source']['end']:
            raise ContractError('audit_professional_source', '门槛字面数量不在所选命题内。')
        from .numeric_literals import literal_spec
        literal_spec(atom['literal'])
        chosen.append(atom)
    return chosen


def _body_values(request, part, check, unit):
    from .numeric_literals import literal_value_for_unit
    values = [literal_value_for_unit(atom, unit) for atom in _body_atoms(request, part, check)]
    if len(values) == 2 and values[0] > values[1]:
        raise ContractError('audit_threshold_value', '门槛区间须保原有序两端。')
    return values


def _threshold_matches(values, expected):
    """Bind occurrences to a scalar, or ordered endpoints to an actual interval."""
    if expected is None or not values:
        return True  # This check only validates quantities the text states.
    if isinstance(expected, list):
        return values == [Decimal(str(endpoint)) for endpoint in expected]
    scalar = Decimal(str(expected))
    return all(value == scalar for value in values)


def _origin(request, part, basis, catalog):
    from .audit import reference_slots
    from .answer_references import resolve_reference
    from .review_rules import rule_catalog
    if basis['kind'] in {'project_rule', 'method_condition'}:
        rule = rule_catalog(request).get(basis['ref'])
        if rule is None or rule['kind'] != basis['kind']:
            raise ContractError('audit_threshold_origin', '来源不是本次真实规则。')
        return {'rule_id': basis['ref'], 'rule': deepcopy(rule), 'authority': rule['authority'],
                'rule_sha256': digest(encode(rule))}, rule['value'], rule['unit']
    if basis['kind'] == 'confirmed_scope':
        row = resolve_reference(catalog, basis['scope_ref'], kind='confirmed_scope')
        return {'requirement_id': row['requirement_id'], 'source_turn': row['source_turn'],
                'confirmed_scope_path': row['path'], 'confirmed_scope_sha256': row['scope_sha256'],
                'value': deepcopy(row['value'])}, row['value'], None
    if basis['kind'] != 'user_rule':
        raise ContractError('audit_threshold_origin', '阈值缺少真实规则或已确认参数来源。')
    rid = reference_slots(request).get(basis['requirement_ref'], basis['requirement_ref'])
    req = next((r for r in request['requirements'] if r['id'] == rid and rid in part['requirement_ids']), None)
    if req is None:
        raise ContractError('audit_threshold_origin', '阈值原规则不属于实际原请求。')
    original = req.get('source_request', '')
    from .review_contract import request_source_part, part_numeric_atoms
    from .answer_references import literal_roles
    source_part = request_source_part(req)
    source_atoms = part_numeric_atoms(request, source_part)
    source_labels = [r['source'] for r in literal_roles(request, source_part)]
    span = resolve_range(original, basis.get('source'), offered=request_ranges(source_part, atoms=source_atoms),
                         protected=source_labels, atoms=source_atoms)
    binding = {'requirement_id': rid, 'source_turn': req['source_turn'], 'source': span,
               'source_sha256': digest(original), 'original_text_sha256': digest(original[span['start']:span['end']])}
    selection = basis.get('quantity', {'not_stated': True})
    if selection == {'not_stated': True}:
        return binding, None, None
    atoms = {a['id']: a for a in source_atoms}
    keys = [selection['token']] if 'token' in selection else selection['tokens']
    if len(set(keys)) != len(keys) or any(key not in atoms for key in keys):
        raise ContractError('audit_threshold_origin', '原规则数量不在该真实请求目录。')
    chosen = [atoms[key] for key in keys]
    from .numeric_literals import literal_spec
    for atom in chosen:
        literal_spec(atom['literal'])
    if any(not span['start'] <= a['source']['start'] < a['source']['end'] <= span['end'] for a in chosen):
        raise ContractError('audit_threshold_origin', '原规则数量不在所选原规则区间。')
    units = {a['unit'] for a in chosen}
    if len(units) != 1:
        raise ContractError('audit_threshold_origin', '区间原数量单位不一致。')
    value = [a['number'] for a in chosen]
    unit = {'raw': None, 'percent': 'percent', 'percentage_points': 'percentage_points'}[units.pop()]
    binding['source_quantities'] = deepcopy(chosen)
    if 'unit_source' in basis:
        # This selection names an explicit unit in the original user rule, not
        # a data-source scale. Its applicability, negation and example status
        # still belong to the same semantic decision. Unknown phrases stay
        # unknown; numbers/parameter names alone never supply a scale.
        unit_span = resolve_range(original, basis['unit_source'], protected=source_labels, atoms=source_atoms)
        binding['unit_source'] = unit_span
        label = original[unit_span['start']:unit_span['end']]
        binding['unit_source_sha256'] = digest(label)
        explicit_units = {'比例': 'proportion', '小数比例': 'proportion', '概率': 'probability',
                          '百分比': 'percent', '百分数': 'percent', '%': 'percent', '％': 'percent',
                          '百分点': 'percentage_points', 'proportion': 'proportion',
                          'probability': 'probability', 'percent': 'percent'}
        if unit is None:
            unit = explicit_units.get(label.strip())
        binding['source_unit'] = unit
    return binding, value[0] if len(value) == 1 else value, unit


def _binding(request, row):
    claim = next((c for c in request['claims'] if c['id'] == row['claim_id']), None)
    if claim is None or claim.get('target', {}).get('completion_gap') or claim.get('value') is None:
        raise ContractError('audit_professional_basis', '专业来源不是当前完整产品。')
    return claim, {'claim_id': claim['id'], 'value_path': deepcopy(row['path']),
                   'value': deepcopy(row['value']), 'unit': row.get('unit', claim.get('unit')),
                   'scope': deepcopy(claim['scope']), 'public_claim_sha256': digest(encode(claim))}


def require_checks(request, part, checks, disposition):
    from jsonschema import Draft7Validator
    from .answer_references import resolve_reference
    errors = list(Draft7Validator(check_schema(request, part)).iter_errors(checks))
    if errors:
        raise ContractError('audit_professional_contract', '专业来源或原文数量选择不符合当前合同。',
                            path=['professional_checks']+list(errors[0].absolute_path))
    catalog, proofs = _catalog(request, part), []
    for check in checks:
        from .review_contract import part_numeric_atoms, literal_evidence
        atoms = part_numeric_atoms(request, part)
        host_bindings, roles = literal_evidence(request, part)
        protected = [r['source'] for r in host_bindings + roles]
        span = resolve_range(part['text'], check.get('source'), protected=protected, atoms=atoms)
        check = dict(check, source=span)
        proof = {'source': deepcopy(span), 'kind': check['kind'],
                 'source_text_sha256': digest(part['text'][span['start']:span['end']])}
        basis = check['basis']
        if check['kind'] == 'window_arithmetic':
            row = resolve_reference(catalog, basis['ref'], kind='window_record')
            claim, binding = _binding(request, row)
            from data_agent.tools.eda import check_constant_window_relation
            periods = strict_loads(claim['scope']['time_scope'], max_bytes=4096)
            result = check_constant_window_relation(row['value'], periods, check['premises'])
            proof.update(status='arithmetic_supported' if result['status'] == 'supported' else result['status'],
                         binding=binding, conditional_arithmetic=result)
        else:
            proof['asserted_as'] = check['asserted_as']
            _body_atoms(request, part, check)  # Location is required even for an illustration.
            if basis['kind'] == 'unsupported':
                proof.update(status='unassessed', authority='none')
            elif basis['kind'] == 'explicit_example':
                label = resolve_range(part['text'], basis.get('label'), protected=protected, atoms=atoms)
                proof.update(status='illustrative' if check['asserted_as'] == 'illustration' else 'invalid',
                             binding={'label': label, 'label_sha256': digest(part['text'][label['start']:label['end']])},
                             authority='example_only')
            elif basis['kind'] == 'current_product':
                row = resolve_reference(catalog, basis['quantity_ref'], kind='quantity')
                claim, binding = _binding(request, row)
                values = _body_values(request, part, check, row['unit'])
                if not _threshold_matches(values, row['value']):
                    raise ContractError('audit_threshold_value', '硬门槛不等于所选原产品精确值；显示舍入不授边界相等。')
                proof.update(status='checked_value', binding=binding,
                             threshold={'value': row['value'], 'unit': row['unit']})
                if check['asserted_as'] == 'applicable_rule':
                    if 'rule_origin' not in check:
                        proof.update(status='unassessed', authority='value_without_rule')
                    else:
                        origin, value, unit = _origin(request, part, check['rule_origin'], catalog)
                        if value is not None and (isinstance(value, (list, dict, bool))
                                or Decimal(str(value)) != Decimal(str(row['value']))):
                            raise ContractError('audit_threshold_origin', '数值与原规则门槛不一致。')
                        proof['rule_origin'] = origin
            else:
                origin, value, unit = _origin(request, part, basis, catalog)
                values = _body_values(request, part, check, unit)
                if not _threshold_matches(values, value):
                    raise ContractError('audit_threshold_value', '正文门槛不等于所选原规则或确认参数。')
                proof.update(status='source_bound_semantic', binding=origin,
                             authority='original_rule_binding; meaning remains single semantic review')
                if value is not None:
                    proof['threshold'] = {'value': deepcopy(value), 'unit': unit}
        proofs.append(proof)
    bad = next((p for p in proofs if p['status'] in {'invalid', 'unassessed'}), None)
    if disposition == 'accept' and bad is not None:
        exc = ContractError('audit_window_arithmetic' if bad['kind'] == 'window_arithmetic'
                            else 'audit_threshold_basis', '片段仍含无依据门槛或不成立的窗口关系。')
        exc.professional_proofs = proofs
        raise exc
    return proofs
