"""Bounded quantity choices for the existing, single semantic review.

Candidates are proposals, never proof or automatic selections. The host may
retain one offer on a freshly prepared part for this request only. The selected
intent still passes require_quantity_bindings against the current source owner.
"""
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal, DecimalException

from .contracts import ContractError, digest, encode
from .answer_expressions import verified_scale


MAX_SEARCH_STEPS_PER_ATOM = 4096
MAX_MATCHES_PER_ATOM = 64


class _SearchLimit(Exception):
    pass


class _Budget:
    def __init__(self):
        self.steps = 0
        self.matches = 0

    def step(self):
        self.steps += 1
        if self.steps > MAX_SEARCH_STEPS_PER_ATOM:
            raise _SearchLimit

    def match(self):
        self.matches += 1
        if self.matches > MAX_MATCHES_PER_ATOM:
            raise _SearchLimit


def _matching_runs(atom, entries, budget, catalog, computed):
    """Reuse the one arithmetic owner; cached values are proposals, not proofs."""
    from .answer_expressions import check_assertion, evaluate
    from .numeric_literals import literal_spec
    spec = literal_spec(atom['literal'])
    groups = defaultdict(list)
    seen = set()

    def propose(run):
        identity = encode(run)
        if identity in seen:
            return False
        seen.add(identity)
        budget.step()
        expression = run.get('expression', {'ref': run.get('ref')})
        key = encode(expression)
        if key not in computed:
            try:
                result = evaluate(expression, catalog)
                # A request-local numerical prefilter never stores proof/bindings,
                # source authority or a successful final verification.
                computed[key] = {name: value for name, value in result.items() if name in {
                    'unit', 'source_unit', 'derived', 'original_value', 'exact_value', 'stability_intervals'}}
            except (ContractError, DecimalException):
                computed[key] = None
        if computed[key] is None:
            return False
        try:
            check_assertion(computed[key], run.get('assertion'), spec)
            return True
        except (ContractError, DecimalException):
            return False

    for ref, row in entries:
        if row['kind'] not in {'quantity', 'coordinate'}:
            continue
        if row['kind'] == 'coordinate':
            budget.step()
            if spec['unit'] == 'raw' and spec['value'] == Decimal(str(row['value'])):
                yield {'ref': ref}
            continue
        run = {'ref': ref}
        direct_match = propose(run)
        if direct_match:
            yield run
        operations = ['negate']
        # When raw already matches, abs of a nonnegative value adds the same
        # source and value. An explicit abs expression remains available.
        if not direct_match or Decimal(str(row['value'])) < 0:
            operations.append('abs')
        if verified_scale(row):
            operations.append('percentage_display')
        if row.get('producer_role', {}).get('kind') == 'exponential_rate_parameter' or row.get('unit') in {'dimensionless', 'ratio', 'proportion'}:
            operations.append('exp')
        for op in operations:
            run = {'expression': {'op': op, 'inputs': [{'ref': ref}]}}
            if propose(run):
                yield run
        if row.get('arithmetic_group'):
            groups[row['arithmetic_group']].append((ref, row))
    for rows in groups.values():
        for left_ref, left in rows:
            for right_ref, right in rows:
                operations = ['difference', 'ratio', 'percent_change']
                if verified_scale(left) and verified_scale(left) == verified_scale(right):
                    operations.append('percentage_point_change')
                for operation in operations:
                    expression = {'op': operation, 'inputs': [{'ref': left_ref}, {'ref': right_ref}]}
                    variants = [{'expression': expression}]
                    if operation == 'percent_change':
                        variants.extend({'expression': {'op': unary, 'inputs': [expression]}}
                                        for unary in ('negate', 'abs'))
                    # A bare numeric token cannot identify the prose's intended
                    # inequality. Comparisons use the explicit bounded AST;
                    # proposing every true unrelated bound would bury exact
                    # source choices and would still not prove its semantics.
                    for run in variants:
                        if propose(run):
                            yield run


def _atom_candidates(part, atom, catalog, rules, entries, computed):
    from .answer_references import verify_literal
    from .review_rules import verify_rule_literal
    if atom.get('parse_error'):
        return [], False
    budget, candidates, seen = _Budget(), [], set()
    try:
        for run in _matching_runs(atom, entries, budget, catalog, computed):
            identity = encode(run)
            if identity in seen:
                continue
            seen.add(identity)
            budget.match()
            try:
                verify_literal(run, catalog, atom['literal'], context_text=part['text'])
            except (ContractError, DecimalException):
                continue
            candidates.append({'token': atom['id'], 'run': run})
        for rule_id, rule in sorted(rules.items()):
            budget.step()
            try:
                verify_rule_literal(rule, atom)
            except ContractError:
                continue
            budget.match()
            candidates.append({'token': atom['id'], 'rule': rule_id})
    except _SearchLimit:
        # Do not expose a truncated list as a complete choice set. The explicit
        # run/rule branch retains all original expressiveness for this atom.
        return [], True
    return candidates, False


def quantity_offer(request, part):
    """Offer complete per-atom searches, or explicitly defer the whole atom.

    _quantity_offer is host-owned request-local preparation, not wire input and
    not a freshness/permission cache. Final selected runs are always rechecked.
    """
    if '_quantity_offer' in part:
        return deepcopy(part['_quantity_offer'])
    from .answer_references import part_reference_catalog
    from .review_contract import quantity_atoms
    from .review_rules import rule_catalog
    atoms = quantity_atoms(request, part)
    offer = {'atoms': deepcopy(atoms), 'candidates': {}, 'deferred_tokens': []}
    if not atoms:
        return offer
    catalog, rules = part_reference_catalog(request, part), rule_catalog(request)
    entries = tuple(sorted(catalog.items()))
    text_sha = digest(part['text'])
    computed = {}
    for atom in atoms:
        rows, deferred = _atom_candidates(part, atom, catalog, rules, entries, computed)
        if deferred:
            offer['deferred_tokens'].append(atom['id'])
            continue
        for row in rows:
            identity = [part.get('part_id'), text_sha, row]
            key = 'qc_' + digest(encode(identity)).split(':', 1)[1][:24]
            if key in offer['candidates'] and offer['candidates'][key] != row:
                raise ContractError('audit_quantity_candidate', '本次数量候选身份冲突。')
            offer['candidates'][key] = row
    return offer


def quantity_choice_schema(request, part):
    """Reject/unassessed may omit choices; accepted coverage remains mandatory."""
    from .answer_references import part_reference_catalog, quantity_run_schema
    from .review_rules import rule_catalog
    offer = quantity_offer(request, part)
    run = quantity_run_schema(part_reference_catalog(request, part))
    rule_ids = list(rule_catalog(request))
    rule = {'enum': rule_ids} if rule_ids else {'not': {}}
    properties = {}
    by_token = defaultdict(list)
    for key, row in offer['candidates'].items():
        by_token[row['token']].append(key)
    for atom in offer['atoms']:
        candidates = by_token[atom['id']]
        properties[atom['id']] = {'properties': {
            'candidate': {'enum': candidates} if candidates else {'not': {}}}}
    # Keep the original typed run/ref allowlist once, rather than reproducing
    # the complete source catalogue for every numeric atom in the wire schema.
    common = {'oneOf': [
        {'type': 'object', 'additionalProperties': False, 'required': ['candidate'],
         'properties': {'candidate': {'type': 'string'}}},
        {'type': 'object', 'additionalProperties': False, 'required': ['run'], 'properties': {'run': deepcopy(run)}},
        {'type': 'object', 'additionalProperties': False, 'required': ['rule'], 'properties': {'rule': deepcopy(rule)}}]}
    return {'type': 'object', 'additionalProperties': False, 'maxProperties': 128,
            'properties': properties, 'propertyNames': {'enum': list(properties)} if properties else {'not': {}},
            'patternProperties': {'^n[0-9]+$': common}}


def normalize_quantity_choices(request, part, value):
    """Resolve choices to intent only; callers must run require_quantity_bindings.

    No proof, publication selection, or evidence reference is inferred here.
    The existing owner validates coverage, same-source arithmetic and literal
    precision/unit before any selected candidate gains a canonical host binding.
    """
    from jsonschema import Draft7Validator
    from .answer_references import part_reference_catalog, verify_literal
    from .review_rules import rule_catalog, verify_rule_literal
    offer = quantity_offer(request, part)
    prepared = dict(part, _quantity_offer=offer)
    if not Draft7Validator(quantity_choice_schema(request, prepared)).is_valid(value):
        raise ContractError('audit_quantity_choice', '数量选择不属于本次原子及明确候选。')
    if not value:
        return []
    result = []
    catalog, rules = part_reference_catalog(request, part), rule_catalog(request)
    for atom in offer['atoms']:
        token = atom['id']
        if token not in value:
            continue
        choice = value[token]
        if 'candidate' in choice:
            row = offer['candidates'][choice['candidate']]
            if row['token'] != token:
                raise ContractError('audit_quantity_choice', '数量候选不能移绑其他原文字面。')
            normalized = deepcopy(row)
        else:
            normalized = {'token': token, **deepcopy(choice)}
        span = atom['source']
        if part['text'][span['start']:span['end']] != atom['literal']:
            raise ContractError('audit_quantity_choice', '数量候选不是本次完整原文的同一字面。')
        if 'run' in normalized:
            verify_literal(normalized['run'], catalog, atom['literal'], context_text=part['text'])
        else:
            rule = rules.get(normalized['rule'])
            if rule is None:
                raise ContractError('audit_threshold_origin', '字面数量与规范/方法必要条件不一致。')
            verify_rule_literal(rule, atom)
        result.append(normalized)
    return result
