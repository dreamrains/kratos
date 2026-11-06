"""Pure projections for the existing single review; no I/O, model or ledger."""
from copy import deepcopy
from decimal import Decimal
import re

from .contracts import ContractError, digest, encode, fields

RETURN_SCHEMA = 'publication_review_return.v5'
LEGACY_RETURN_SCHEMA = 'publication_review_return.v1'
# One scanner is shared by authored runs, review units and professional sources.
from .numeric_literals import numeric_atoms, literal_spec


def curve_text(request, part):
    from .audit import review_evidence_refs
    allowed = set(review_evidence_refs(request, part))
    return any(c['id'] in allowed and c.get('target', {}).get('tool') == 'curve_fitting'
               for c in request['claims'])


def return_schema(request):
    """Historical requests are explicit diagnosis, never a current fallback."""
    from .audit import AUDIT_REQUEST_SCHEMA
    return RETURN_SCHEMA if request.get('schema') == AUDIT_REQUEST_SCHEMA else LEGACY_RETURN_SCHEMA


def _source_literal_roles(request, part, *, _lineage=()):
    """Resolve original syntax before either authored or reviewed partitions."""
    from .answer_references import literal_roles
    origin = part.get('text_origin')
    if origin is None:
        return literal_roles(request, part)
    if not isinstance(origin, dict):
        raise ContractError('audit_literal_units', '原文单元缺少合法父来源。')
    if part['part_id'] in _lineage or len(_lineage) >= 32:
        raise ContractError('audit_literal_units', '原文父来源循环或超过有界深度。')
    lineage = (*_lineage, part['part_id'])
    if 'text' in origin:
        # Existing author-unit origin; the host created it from the full draft.
        fields(origin, {'parent_part_id', 'text', 'sha256', 'source', 'substring_sha256'})
        parent_text, span = origin['text'], origin['source']
        parent_hash, child_hash = origin['sha256'], origin['substring_sha256']
        parent = dict(part, text=parent_text)
        parent.pop('text_origin', None)
    else:
        # Review-unit origin; preserve an authored parent's earlier lineage.
        fields(origin, {'parent_part_id', 'parent_sha256', 'start', 'end', 'unit_sha256'})
        parent = request.get('_review_parent_parts', {}).get(origin['parent_part_id'])
        if parent is None:
            # During unit normalization the actual parents still occupy parts;
            # after normalization they occupy the host-only parent map. Both
            # phases resolve the same original object before checking its bytes.
            parents = [p for p in request['parts']
                       if p['part_id'] == origin['parent_part_id']]
            if len(parents) != 1:
                raise ContractError('audit_literal_units', '原文单元没有本次唯一实际父片段。')
            parent = parents[0]
        parent_text, span = parent['text'], {'start': origin['start'], 'end': origin['end']}
        parent_hash, child_hash = origin['parent_sha256'], origin['unit_sha256']
    if (not isinstance(parent_text, str) or not isinstance(span, dict)
            or set(span) != {'start', 'end'} or type(span['start']) is not int or type(span['end']) is not int
            or not 0 <= span['start'] < span['end'] <= len(parent_text)
            or parent_hash != digest(parent_text)
            or parent_text[span['start']:span['end']] != part['text']
            or child_hash != digest(part['text'])):
        raise ContractError('audit_literal_units', '原文单元身份不属于原父片段。')
    start, end = span['start'], span['end']
    parent_roles = _source_literal_roles(request, parent, _lineage=lineage)
    if any(token['source']['start'] < boundary < token['source']['end']
           for token in numeric_atoms(parent_text, opaque_spans=[r['source'] for r in parent_roles]) for boundary in (start, end)):
        raise ContractError('audit_literal_units', '不能把一个原文字面数量拆开。')
    roles = []
    # A slice cannot turn an inline number into a list marker or a filename
    # suffix into a new label. Nested review units retain the original roles.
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


def part_numeric_atoms(request, part):
    """Known complete identities get their role before numeric syntax checks."""
    roles = _source_literal_roles(request, part)
    return numeric_atoms(part['text'], opaque_spans=[r['source'] for r in roles])


def request_source_part(requirement):
    return {'part_id': 'origin:'+requirement['id'], 'kind': 'text',
            'requirement_ids': [requirement['id']], 'claim_refs': [],
            'text': requirement.get('source_request', '')}


def quantity_atoms(request, part):
    """All prose can select quantities; mandatory coverage is still curve-only."""
    bindings, roles = literal_evidence(request, part)
    spans = [row['source'] for row in bindings + roles]
    return [atom for atom in part_numeric_atoms(request, part) if not any(
        span['start'] <= atom['source']['start'] and atom['source']['end'] <= span['end']
        for span in spans)]


def continuation_coverage_source(request, part):
    """One native continuation keeps current-message and business origins distinct.

    This only describes the original host-bound coverage rows. It never grants
    source access or moves a quote from an old request into a new message.
    """
    if not part.get('request_root') or part.get('retained_obligations'):
        return None
    current = [r for r in request['requirements'] if r['id'] in part['requirement_ids']
               and r.get('request_root') and not r.get('withdrawn')
               and r.get('source_request') == part['text']
               and r.get('source_turn') == part.get('source_turn')]
    if len(current) != 1:
        return None
    row = current[0]
    transition, business = row.get('business_request', {}), row.get('business_context', {})
    owner_id = business.get('owner_id')
    if (transition.get('action') != 'continue_analysis' or not owner_id or owner_id == row['id']
            or transition.get('owner_id') != owner_id
            or transition.get('source_message_ref') != part.get('source_turn')
            or transition.get('arguments') != {'task_id': owner_id}
            or business.get('current_request') != part['text']
            or business != part.get('business_task')):
        return None
    owners = [r for r in request['requirements'] if r['id'] == owner_id
              and r.get('request_root') and not r.get('withdrawn')
              and r.get('source_request') == business.get('original_request')]
    if len(owners) != 1:
        return None
    from .audit import coverage_slots
    owner_slots = [slot for slot, p in coverage_slots(request).items()
                   if owner_id in p['requirement_ids'] and p['text'] == owners[0]['source_request']
                   and p.get('source_turn') == owners[0].get('source_turn')]
    if len(owner_slots) != 1:
        return None
    return {'source_turn': part['source_turn'], 'text_sha256': digest(part['text']),
            'quote': part['text'], 'business_owner_id': owner_id,
            'business_coverage_slot': owner_slots[0]}


def quantity_binding_schema(request, part):
    """The same typed reference language, only for still-unbound quantities."""
    from .answer_references import quantity_run_schema, part_reference_catalog
    from .review_rules import rule_catalog
    atoms = quantity_atoms(request, part)
    token = {'type': 'string', 'enum': [a['id'] for a in atoms]} if atoms else {'not': {}}
    catalog = part_reference_catalog(request, part)
    run = quantity_run_schema(catalog)
    rules = rule_catalog(request)
    return {'type': 'array', 'maxItems': 128, 'items': {
        'oneOf': [
            {'type': 'object', 'additionalProperties': False, 'required': ['token', 'run'],
             'properties': {'token': token, 'run': run}},
            {'type': 'object', 'additionalProperties': False, 'required': ['token', 'rule'],
             'properties': {'token': token, 'rule': {'enum': list(rules)} if rules else {'not': {}}}}]}}


def require_quantity_bindings(request, part, bindings):
    """Validate remaining prose quantities through the original compiler owner."""
    from .answer_references import verify_literal, part_reference_catalog
    from .review_rules import rule_catalog
    from jsonschema import Draft7Validator
    errors = list(Draft7Validator(quantity_binding_schema(request, part)).iter_errors(bindings))
    if errors:
        raise ContractError('audit_numeric_binding', '数量声明不符合本次实际有类型目录。')
    atoms = {a['id']: a for a in quantity_atoms(request, part)}
    selected = [b['token'] for b in bindings]
    if len(set(selected)) != len(selected) or not set(selected).issubset(atoms):
        raise ContractError('audit_numeric_coverage', '数量选择重复或不属于该原文单元。')
    if curve_text(request, part) and set(selected) != set(atoms):
        raise ContractError('audit_numeric_coverage', '曲线关联文字的剩余数量未被唯一完整核对。')
    catalog = part_reference_catalog(request, part)
    proofs = []
    for binding in bindings:
        atom = atoms[binding['token']]
        proof = {'kind': 'numeric_literal', 'source': deepcopy(atom['source']),
                 'literal': atom['literal'], 'status': 'literal_bound',
                 'source_text_sha256': digest(atom['literal'])}
        if 'rule' in binding:
            rule = rule_catalog(request).get(binding['rule'])
            if rule is None:
                raise ContractError('audit_threshold_origin', '字面数量与规范/方法必要条件不一致。')
            from .review_rules import verify_rule_literal
            verify_rule_literal(rule, atom)
            proof.update(role='rule', rule_id=binding['rule'], binding=deepcopy(rule))
        else:
            run = binding['run']
            verified = verify_literal(run, catalog, atom['literal'], context_text=part['text'])
            verified.update(source=deepcopy(atom['source']), literal=atom['literal'], text_sha256=digest(part['text']))
            proof.update(role=verified['kind'], binding=deepcopy(verified),
                         authority='same_typed_reference_compiler')
        proofs.append(proof)
    return proofs


def exact_span(original, quote):
    if not isinstance(quote, str) or not quote.strip() or original.count(quote) != 1:
        raise ContractError('audit_literal_anchor', '原文锚点须精确且唯一，不做模糊匹配或修补。')
    start = original.index(quote)
    return {'start': start, 'end': start+len(quote)}


def normalize_checks(request, part, checks):
    from .review_professional import normalize_checks as normalize_professional_checks
    return normalize_professional_checks(request, part, checks)


def unit_support_schema(request, part):
    allowed = set(part.get('support_refs', []))
    from .audit import decision_slots
    slots = [slot for slot, p in decision_slots(request).items() if p['kind'] == 'text' and p['part_id'] in allowed]
    return {'type': 'array', 'maxItems': 128, 'uniqueItems': True, 'items': {
        'type': 'object', 'additionalProperties': False, 'required': ['part', 'unit'],
        'properties': {'part': {'enum': slots} if slots else {'not': {}},
                       'unit': {'type': 'integer', 'minimum': 0, 'maximum': 31}}}}


def proposed_units(request, part):
    """Offer positions, not semantic independence or a permission to drop text."""
    text = part['text']
    bindings, roles = literal_evidence(request, part)
    protected = [r['source'] for r in bindings + roles] + [a['source'] for a in part_numeric_atoms(request, part)]
    for binding in bindings:
        assumption = binding['run'].get('assumption')
        if assumption:
            start = text.index(assumption)
            protected.append({'start': start, 'end': start+len(assumption)})
    ends, stack, fenced = [], [], False
    brackets = {')': '(', '）': '（', ']': '[', '】': '【', '}': '{'}
    for i, char in enumerate(text):
        if text.startswith('```', i):
            fenced = not fenced
        if fenced:
            continue
        if char in brackets.values():
            stack.append(char)
        elif stack and brackets.get(char) == stack[-1]:
            stack.pop()
        end = i+1
        if (char in '。；;，\n' and not stack and text[:end].strip()
                and not any(s['start'] < end < s['end'] for s in protected)):
            ends.append(end)
    ends = sorted(set(ends + [len(text)]))
    # Keep the whole original if the offer itself would exceed the existing
    # unit bound. Custom exact spans retain the original local editing ability.
    if len(ends) > 32:
        ends = [len(text)]
    units, start = [], 0
    for end in ends:
        if not text[start:end].strip():
            if units:
                units[-1]['source']['end'] = end
                units[-1]['text'] = text[units[-1]['source']['start']:end]
                start = end
            continue
        units.append({'id': 'u'+str(len(units)), 'source': {'start': start, 'end': end},
                      'text': text[start:end]})
        start = end
    return units


def unit_source_schema(request, part):
    ids = [u['id'] for u in proposed_units(request, part)]
    return {'oneOf': [
        {'type': 'object', 'additionalProperties': False, 'required': ['first', 'last'],
         'properties': {'first': {'enum': ids}, 'last': {'enum': ids}}},
        {'type': 'object', 'additionalProperties': False, 'required': ['start', 'end'],
         'properties': {'start': {'type': 'integer', 'minimum': 0, 'maximum': len(part['text'])},
                        'end': {'type': 'integer', 'minimum': 1, 'maximum': len(part['text'])}}}]}


def compile_correction(request, part, runs, *, retained=None, bind_literals=None):
    """A correction may use verified references without choosing new products."""
    from .answer_references import (compile_runs, part_reference_catalog, selected_inline_claim_refs,
                                    validate_host_bindings)
    if not isinstance(runs, list) or any(isinstance(run, dict) and 'expression' in run for run in runs):
        raise ContractError('audit_correction', '审核纠偏只可引用现有产品，不发起新计算。')
    compiled = compile_runs(runs, part_reference_catalog(request, part), retained=retained)
    if not compiled['text'].strip() or compiled['text'] == part['text']:
        raise ContractError('audit_correction', '纠偏须给出实际变化的非空正文。')
    corrected = {**part, 'text': compiled['text'], 'host_bindings': compiled['host_bindings']}
    corrected.pop('text_origin', None)
    if bind_literals is not None:
        corrected = bind_literals(request, corrected)
    validate_host_bindings(request, corrected)
    if quantity_atoms(request, corrected):
        raise ContractError('audit_correction_quantity', '纠偏中的实际数量须用当前已核引用。')
    original = set(selected_inline_claim_refs(part.get('host_bindings', [])))
    corrected_products = set(selected_inline_claim_refs(corrected['host_bindings']))
    published = {node['ref'] for node in request.get('answer_context', {}).get('nodes', [])
                 if node['kind'] == 'claim' and 'error' not in node
                 and set(node['requirement_ids']).intersection(part['requirement_ids'])}
    for requirement in request['requirements']:
        if requirement['id'] in part['requirement_ids'] and not requirement.get('inherited_answer'):
            published.update(requirement.get('claim_ids', []))
            published.update(requirement.get('direct_product_refs', []))
    if not original <= corrected_products <= original | published:
        raise ContractError('audit_correction_products', '审核纠偏不得移除或新增终稿选择的产品。')
    return corrected


def prepare_units(request, document):
    """Resolve one returned partition before evaluating it, without another call."""
    from .audit import decision_slots, reference_slots
    from jsonschema import Draft7Validator
    original = request
    request, document = deepcopy(request), deepcopy(document)
    slots, aliases = decision_slots(original), reference_slots(original)
    split, child_parts, rows, parent_map = {}, [], {}, {}
    from .audit import audit_tool_definition
    from .review_quantities import quantity_offer
    # Reuse intent proposals only within this normalization. Selected proofs
    # are still checked by the original compiler and final freshness owner.
    prepared_parts = {p['part_id']: dict(p,_quantity_offer=quantity_offer(original,p))
        if p.get('kind')=='text' else p for p in original['parts']}
    shape_request = dict(original,parts=list(prepared_parts.values()))
    wire_properties = audit_tool_definition(shape_request)['parameters']['properties']
    wire_fragments = wire_properties['decisions']['properties']
    from .audit import coverage_slots
    wire_coverage = {part['part_id']: wire_properties['coverage']['properties'][slot]
                     for slot, part in coverage_slots(original).items()}
    wire_decisions = {part['part_id']: wire_fragments[slot] for slot, part in slots.items()}
    for slot, part in slots.items():
        row = document['decisions'].get(slot)
        if part['kind'] != 'text' or not isinstance(row, dict):
            continue
        prior_children=len(child_parts)
        prior_aliases=set(aliases)
        prior_rows=set(rows)
        try:
            from jsonschema import Draft7Validator
            whole_wire, partition_wire = wire_fragments[slot]['oneOf']
            verified_bindings, roles = literal_evidence(original, part)
            whole = 'units' not in row
            if whole:
                units = [dict(row, source={'start': 0, 'end': len(part['text'])}, group=0)]
            else:
                fields(row, {'units'})
                units = row['units']
            if not isinstance(units, list) or not 1 <= len(units) <= 32:
                raise ContractError('audit_literal_units', '原文单元超过原有界容量。')
            cursor, children = 0, []
            offered = {u['id']: u['source'] for u in proposed_units(original, part)}
            for index, item in enumerate(units):
                if not isinstance(item,dict) or 'source' not in item or not Draft7Validator(unit_source_schema(original,part)).is_valid(item['source']):
                    raise ContractError('audit_literal_units','原文单元缺少可核定的精确来源。')
                source = item['source']
                if set(source) == {'first', 'last'}:
                    start, end = offered[source['first']]['start'], offered[source['last']]['end']
                else:
                    start, end = source['start'], source['end']
                if start != cursor or not cursor < end <= len(part['text']):
                    raise ContractError('audit_literal_units', '原文单元顺序、边界或尾段不完整。')
                child = deepcopy(part)
                if type(item.get('group')) is not int or not 0<=item['group']<32:
                    raise ContractError('audit_literal_units','原文逻辑组必须有界。')
                child.update(part_id=part['part_id']+'/u'+str(index), text=part['text'][cursor:end],
                    _coherence_group=[part['part_id'],item['group']],
                    text_origin={'parent_part_id': part['part_id'], 'parent_sha256': digest(part['text']),
                                 'start': cursor, 'end': end, 'unit_sha256': digest(part['text'][cursor:end])})
                from .answer_references import slice_host_bindings
                child['host_bindings'] = slice_host_bindings(part['text'], verified_bindings, cursor, end)
                if any(role['source']['start'] < end < role['source']['end'] for role in roles):
                    raise ContractError('audit_literal_units', '不能拆断一个完整来源标签或语法身份。')
                if not child['text'].strip():
                    raise ContractError('audit_literal_units', '原文单元不能为空白。')
                key = slot+'_u'+str(index)
                aliases[key] = child['part_id']
                raw = {k: deepcopy(v) for k, v in item.items() if k not in {'source','group','quantity_choices'}}
                from .review_quantities import normalize_quantity_choices
                wire_error = next(Draft7Validator(whole_wire if whole else partition_wire['properties']['units']['items'])
                                  .iter_errors(row if whole else item), None)
                wire_valid = wire_error is None
                if not wire_valid:
                    request.setdefault('_review_preparation_errors',{})[child['part_id']]={
                        'code':'audit_return_schema','reason':'返回单元不符合本次实际提供的结构。',
                        'path':list(wire_error.absolute_path)}
                try:
                    raw['quantity_bindings'] = (normalize_quantity_choices(shape_request,
                        prepared_parts[part['part_id']],item.get('quantity_choices', {})) if wire_valid else [])
                except ContractError as exc:
                    request.setdefault('_review_preparation_errors',{}).setdefault(child['part_id'],{'code':exc.code,'reason':str(exc)})
                    raw['quantity_bindings'] = []
                try:
                    if wire_valid:
                        raw['professional_checks'] = normalize_checks(original, child, raw.get('professional_checks', []))
                except ContractError as exc:
                    request.setdefault('_review_preparation_errors',{}).setdefault(child['part_id'],{'code':exc.code,'reason':str(exc)})
                raw.setdefault('professional_checks', [])
                raw.setdefault('semantic_sources', [])
                # Token identities remain those actually offered on the parent.
                tokens = part_numeric_atoms(original, part)
                translated = {}
                for token in tokens:
                    if cursor <= token['source']['start'] and token['source']['end'] <= end:
                        translated[token['id']] = 'n'+str(len(translated))
                    elif token['source']['start'] < end < token['source']['end']:
                        raise ContractError('audit_literal_units', '不能把一个字面数量拆开。')
                try:
                    for binding in raw.get('quantity_bindings', []):
                        if binding.get('token') not in translated:
                            raise ContractError('audit_numeric_coverage', '数量不属于该原文单元。')
                        binding['token'] = translated[binding['token']]
                except ContractError as exc:
                    request.setdefault('_review_preparation_errors', {}).setdefault(
                        child['part_id'], {'code': exc.code, 'reason': str(exc)})
                    raw['quantity_bindings'] = []
                rows[key] = raw
                child_parts.append(child)
                children.append((key, child))
                cursor = end
            if cursor != len(part['text']):
                raise ContractError('audit_literal_units', '原片段尾段不得遗漏。')
            split[part['part_id']] = children
            parent_map[part['part_id']] = deepcopy(part)
            document['decisions'].pop(slot)
        except ContractError as exc:
            del child_parts[prior_children:]
            for key in set(aliases)-prior_aliases:aliases.pop(key)
            for key in set(rows)-prior_rows:rows.pop(key)
            split.pop(part['part_id'],None)
            parent_map.pop(part['part_id'],None)
            request.setdefault('_review_preparation_errors',{})[part['part_id']]={'code':exc.code,'reason':str(exc)}
    node_count=len(request.get('answer_context',{}).get('nodes',[p for p in request['parts'] if p['kind']=='text']))
    if split and node_count + len(child_parts) - len(split) > 256:
        raise ContractError('parts_size', '原文单元不能扩大原256容量。')
    request['parts'] = [c for p in request['parts'] for c in
                        ([child for _, child in split[p['part_id']]] if p['part_id'] in split else [p])]
    request['_review_parent_parts'] = parent_map

    def expand_ids(ids):
        return list(dict.fromkeys(c['part_id'] for ref in ids for _, c in split[ref])) if ids and all(x in split for x in ids) else list(dict.fromkeys(
            child['part_id'] for ref in ids for child in ([c for _, c in split[ref]] if ref in split else [{'part_id': ref}])))

    for part in request['parts']:
        if 'support_refs' in part:
            part['support_refs'] = expand_ids(part['support_refs'])
    request['_review_references'] = aliases
    request['_review_decisions'] = {**{slot: part for slot, part in slots.items() if part['part_id'] not in split},
                                    **{key: c for key, c in [(key, c) for children in split.values() for key, c in children]}}
    document['decisions'].update(rows)

    def expand_selected(selected):
        result = {}
        for alias, flag in selected.items():
            ref = aliases.get(alias)
            if ref in split:
                result.update({key: flag for key, _ in split[ref]})
            else:
                result[alias] = flag
        return result

    def selected_units(values):
        result = {}
        for value in values:
            parent = slots.get(value.get('part'), {})
            index = value.get('unit')
            children = split.get(parent.get('part_id'), [])
            if type(index) is not int or not 0 <= index < len(children):
                raise ContractError('audit_unit_ref', '引用的原文单元未真实返回。')
            result[children[index][0]] = True
        return result

    all_rows = [(p, row) for slot, row in document['decisions'].items()
                if (p := request['_review_decisions'].get(slot)) is not None]
    from .audit import coverage_slots
    all_rows += [(p, row) for slot, row in document['coverage'].items() if (p := coverage_slots(request).get(slot)) is not None]
    for part, row in all_rows:
        if not isinstance(row, dict):
            continue
        if part.get('kind') != 'text':
            # The root slot is known even when a submitted check is null or a
            # non-list. Keep the original bad field for diagnostics and reject
            # this owner, rather than letting projection hide valid neighbors.
            schema = wire_coverage[part['part_id']] if part['kind'] == 'request' else wire_decisions[part['part_id']]
            wire_error = next(Draft7Validator(schema).iter_errors(row), None)
            if wire_error is not None:
                request.setdefault('_review_preparation_errors', {})[part['part_id']] = {
                    'code': 'audit_return_schema', 'reason': '原请求覆盖不符合本次实际返回合同。',
                    'path': list(wire_error.absolute_path)}
                if part.get('request_root'):
                    row.setdefault('evidence_refs', {})
                continue
        from .review_ranges import resolve_range, request_ranges, obligation_catalog
        checks = row.get('obligation_checks', [])
        anchors = obligation_catalog(part)
        for check in checks:
            try:
                if anchors:
                    selected_anchor = check.pop('obligation_id', None)
                    if selected_anchor not in anchors or 'source' in check or 'kind' in check:
                        raise ContractError('audit_obligation_origin', '保留原义务须选择实际宿主身份，不能重分类。')
                    check.update(deepcopy(anchors[selected_anchor]))
                else:
                    if 'source' not in check and len(checks) != 1:
                        raise ContractError('audit_obligation_source', '多个义务须分别选择原请求范围。')
                    atoms = part_numeric_atoms(original, part)
                    from .answer_references import literal_roles
                    labels = [r['source'] for r in literal_roles(original, part)]
                    check['source'] = resolve_range(part['text'], check.get('source'),
                        offered=request_ranges(part, atoms=atoms), protected=labels, atoms=atoms)
            except (ContractError, TypeError) as exc:
                request.setdefault('_review_preparation_errors', {})[part['part_id']] = {
                    'code': getattr(exc, 'code', 'audit_obligation_source'), 'reason': str(exc)}
            try:
                selected = expand_selected(check.get('support_refs', {}))
                selected.update(selected_units(check.pop('support_units', [])))
                check['support_refs'] = selected
            except (ContractError, TypeError, AttributeError) as exc:
                request.setdefault('_review_preparation_errors', {})[part['part_id']] = {
                    'code': getattr(exc, 'code', 'audit_unit_ref'), 'reason': str(exc)}
        if part.get('request_root'):
            # The source has already been resolved above; the ordinary owner
            # validates all identities and supports after this pure projection.
            if 'evidence_refs' in row:
                raise ContractError('audit_coverage', '根覆盖的支持由逐项义务推导，不能另报冗余集合。')
            row['evidence_refs'] = {alias: flag for check in row.get('obligation_checks', [])
                                    for alias, flag in check.get('support_refs', {}).items()}
            if not row['evidence_refs'] and row.get('disposition') != 'accept':
                row['evidence_refs'] = {alias: True for alias, ref in aliases.items() if ref in part['requirement_ids']}
        elif part.get('kind') != 'text':
            row['evidence_refs'] = expand_selected(row.get('evidence_refs', {}))
        # Bare parent references must require every returned child.
    return request, document, split, parent_map


def aggregate_units(result, split):
    for parent_id, children in split.items():
        units = []
        for _, child in children:
            decision = result[child['part_id']]
            unit = {**deepcopy(child), 'decision': deepcopy(decision)}
            if 'host_bindings' in decision:
                unit['host_bindings'] = deepcopy(decision['host_bindings'])
            units.append(unit)
        bad = next((u['decision'] for u in units if u['decision']['disposition'] != 'accept'), None)
        result[parent_id] = (deepcopy(units[0]['decision']) if len(units) == 1 else
            {'disposition': 'accept', 'reason': '原文各单元已分别审核。'} if bad is None else deepcopy(bad))
        result[parent_id]['units'] = units
    return result
