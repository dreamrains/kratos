"""One production review of authored segments, with host-owned result proofs.

Each authored segment carries only its assigned evidence and unresolved duties.
The return contains one verdict per segment. The host settles original duties.
"""
from copy import deepcopy
import json
import re

from .contracts import ContractError, encode, fields


PROTOCOL = 'open_content_review.verdict.v2'
INSTRUCTIONS = (
    '审核新增开放正文及完整原问；已核事实由宿主证明，不复算或重新选源。'
    '只返回一次JSON：{"command":"submit_review","decisions":{"实际槽":{"disposition":"accept","reason":"依据与完整性说明"}}}。'
    'text段可accept/fix/gap；fix用fixed_text和本段{{b0}}等原数量标记，不新增裸数字或其它段标记。'
    'request槽必须分别给accept/gap和reason，不能fix原问。segments与products由宿主固定，不能重选或回填。'
    'request的accept表示：本回包预期保留的正文和实际产品完整回应原问，包括全部AND、否定、触发、停止及展示限制。'
    'text的gap表示不依靠该段完成原问；可选坏段被gap时，其他内容确实完整仍可接受request。'
    '缺原结果、方法、操作或必要条件时对request给gap并具名缺项；解释不能代替真实执行。'
    'purpose只是表达元数据，词语和D标签出现不证明完整性。未知尺度不变百分比，拟合情景不是验证预测。'
    '观测不产生行动规则，硬门槛须有原用户规则或明确适用的规范。'
    'host_issues是确定的准入缺口，accept不能抹除；unbound数量须用fix删除或保留已有标记，不能补造证明。'
    'hypothesis沿原relation/limitations合同裁决。constraint只判真实既定约束，不选择或删除产品。'
    'products是宿主已固定的实际拟发布产品；其rendered_text及segments才是交付组成。'
    'claims只是必要辅助证据；unselected_evidence中的事实未发表，不能据目录值给原问完成。'
    '原问accept覆盖未被显式排除的全部既定产品与保留正文；审核不可用不抹除事实，也不能授予原问完成。'
)


def _retained_bindings(request, part):
    from .answer_references import validate_host_bindings
    return {f'b{i}': row for i, row in enumerate(validate_host_bindings(request, part))}


def scoped_request(request):
    """Freeze actual request membership; no words or labels classify duties."""
    from .review_sources import mechanical_source_refs
    from .contracts import digest
    active = deepcopy(request)
    active['wire_protocol'] = PROTOCOL
    claims = {claim['id']: claim for claim in active['claims']}
    fixed_products = {p['ref'] for p in active.get('answer_context', {}).get('selected_products', ())
                      if p['kind'] == 'claim'}
    for part in active['parts']:
        part['review_claim_refs'] = [ref for ref in part['claim_refs'] if ref in claims]
        if part['kind'] == 'text':
            bound = mechanical_source_refs(active, part, [], part.get('host_bindings', []))
            if bound['rules']:
                part['review_rule_ids'] = bound['rules']
        part['_model_claim_refs'] = _group_evidence(claims, part['review_claim_refs'], fixed_products)
    by_id = {part['part_id']: part for part in active['parts']}
    active['_request_units'] = []
    for part in active['parts']:
        if part['kind'] != 'request':
            continue
        members = [ref for ref in part.get('support_refs', ()) if ref in by_id
                   and by_id[ref]['kind'] in {'text', 'hypothesis'}]
        presentations = [p['part_id'] for p in active['parts'] if p.get('projection_request') == part['part_id']]
        active['_request_units'].append({'part_id': part['part_id'], 'members': members,
            'presentations': presentations,
            'presentations_sha256': digest(encode([by_id[ref] for ref in presentations])),
            'root_sha256': digest(encode(part)),
            'members_sha256': digest(encode([by_id[ref] for ref in members]))})
    return active


def _group_evidence(claims, refs, fixed):
    """Fold exact receipt children into an already offered complete parent.

    Matching uses receipt identity and result paths, never equal-value source
    guessing. The host retains the full graph for binding/admission. Unique
    units, limits and all independent counterevidence remain in the model view.
    """
    def origin(claim):
        basis = claim.get('basis_refs', ())
        if len(basis) != 1:
            return None
        return {k:v for k,v in basis[0].items() if k != 'result_path'}, basis[0]['result_path']
    retained = []
    for ref in refs:
        child = claims[ref]
        source = origin(child)
        covered = False
        if ref not in fixed and source:
            for other in refs:
                parent = claims[other]
                ancestor = origin(parent)
                if (not ancestor or source[0] != ancestor[0] or len(ancestor[1]) >= len(source[1])
                        or source[1][:len(ancestor[1])] != ancestor[1]
                        or child.get('unit') != parent.get('unit')
                        or not set(child.get('limitations', ())) <= set(parent.get('limitations', ()))):
                    continue
                value = parent.get('value')
                try:
                    for key in source[1][len(ancestor[1]):]: value = value[key]
                except (KeyError, IndexError, TypeError):
                    continue
                if type(value) is type(child.get('value')) and value == child['value']:
                    covered = True
                    break
        if not covered: retained.append(ref)
    return retained


def _obligations(request, part):
    if part.get('retained_obligations'):
        return part['retained_obligations']
    if 'unsettled_ranges' in part:
        return part['unsettled_ranges']
    return [{'source': {'start': 0, 'end': len(part['text'])}, 'kind': 'explanation'}]


_PROVENANCE_KEYS = frozenset({'observation', 'completion_gaps', 'percentage_limitation'})


def _compact_value(value, depth=0):
    """Keep judgement inputs; drop provenance bookkeeping the host verifies."""
    if isinstance(value, dict):
        return {key: _compact_value(child, depth + 1)
                for key, child in value.items() if key not in _PROVENANCE_KEYS}
    if isinstance(value, list) and depth < 4:
        return [_compact_value(item, depth + 1) for item in value]
    return deepcopy(value)


def _lean_claim(claim, slot, source_versions):
    row = {'id': slot, 'label': claim['label'], 'unit': claim.get('unit')}
    if claim.get('limitations'):
        row['limitations'] = deepcopy(claim['limitations'])
    value = claim.get('value')
    if (claim.get('target', {}).get('business_product', {}).get('kind') == 'scenario'
            and isinstance(value,list) and value):
        shared = {name: value[0][name] for name in ('x', 'status', 'validation', 'observed_x_range')
                  if value and name in value[0] and all(item.get(name) == value[0][name] for item in value)}
        value = {**shared, 'families': [{name: item[name]
                  for name in ('family', 'value', 'x', 'status', 'validation', 'observed_x_range')
                  if name in item and name not in shared} for item in value]}
    row['value'] = _compact_value(value)
    scope = claim.get('scope', {})
    if scope.get('dataset'):
        row['dataset'] = scope['dataset']
    # A compact window descriptor is judgement-relevant; a serialized dataset
    # statistics dump is not per-claim evidence and once dominated the
    # dispatch message (r6 #09: claims 59.3% of the body).
    time_scope = scope.get('time_scope')
    if isinstance(time_scope, str):
        try:
            time_scope = json.loads(time_scope)
        except ValueError:
            pass  # A bounded original date range is still relevant context.
    if isinstance(time_scope, (dict, list, str)) and time_scope and len(encode(time_scope)) <= 128:
        row['range'] = deepcopy(time_scope)
    if source_versions:
        row['source_versions'] = source_versions
    return row


def review_view(request):
    from .audit import decision_slots

    parts = {}
    for slot, part in decision_slots(request).items():
        row = {key: part[key] for key in ('kind', 'text', 'purpose', 'statement', 'style',
                                         'limitations', 'measurement_scope', 'submission_issues') if key in part}
        row['sources'] = part.get('_model_claim_refs', part.get('review_claim_refs', part['claim_refs']))
        if part['kind'] == 'text':
            from .review_contract import quantity_atoms
            pending = quantity_atoms(request, part)
            if pending:
                row['host_issues'] = {'code':'unbound_quantities',
                    'literals':list(dict.fromkeys(atom['literal'] for atom in pending))}
            retained = _retained_bindings(request, part)
            if retained:
                row['retained_bindings'] = {key: item['literal'] for key, item in retained.items()}
                row['binding_roles'] = {key: {'kind': item['kind'],
                    'authority': item['proof'].get('authority'),
                    **({'requirement_id':item['proof']['requirement_id'],
                        'source_turn':item['proof']['source_turn'], 'source':item['proof']['source']}
                       if item['kind']=='request_literal' else {}),
                    **({'roles': item['proof']['roles'], 'label': item['proof']['label']}
                       if item['kind'] == 'example' else {}),
                    **({'operations':[row['op'] for row in item['proof']['calculations']]}
                       if item['kind']=='program_arithmetic' else {})} for key, item in retained.items()}
        elif part['kind'] == 'hypothesis':
            row['decision_fields'] = ['relation', 'limitations']
        parts[slot] = row

    by_id = {part['part_id']: slot for slot, part in decision_slots(request).items()}
    for unit in request.get('_request_units', ()):
        part = next(part for part in request['parts'] if part['part_id'] == unit['part_id'])
        row = parts[by_id[unit['part_id']]]
        row['segments'] = [by_id[ref] for ref in unit['members']]
        row['presentations'] = [by_id[ref] for ref in unit['presentations']]
        row['membership_sha256'] = unit['members_sha256']
        row['scope'] = {key: deepcopy(part[key]) for key in ('necessary_scope', 'execution_boundary') if key in part}
    for slot, part in decision_slots(request).items():
        if part['kind'] in {'style', 'constraint'}:
            parts[slot]['segments'] = [other for other, row in decision_slots(request).items()
                                       if row['part_id'] in part.get('support_refs', [])]
        if part.get('projection_request'):
            parts[slot].pop('text', None)
            parts[slot]['request'] = by_id[part['projection_request']]
    allowed = {ref for part in parts.values() for ref in part['sources']}
    selected = [claim for claim in request['claims'] if claim['id'] in allowed]
    slots = {claim['id']: f'c{index}' for index, claim in enumerate(selected)}
    for part in parts.values():
        part['sources'] = [slots[ref] for ref in part['sources'] if ref in slots]
    labels = request.get('claim_source_labels', {})
    claims = [_lean_claim(claim, slots[claim['id']], labels.get(claim['id'])) for claim in selected]
    result = {'protocol': PROTOCOL, 'parts': parts, 'claims': claims}
    actual = {ref for unit in request.get('_request_units', ())
              for ref in next(p for p in request['parts'] if p['part_id'] == unit['part_id']).get('support_refs', ())
              if ref not in by_id}
    products = {ref: {'kind': 'claim', 'source': slots[ref]} for ref in actual if ref in slots}
    for kind, key in (('artifact', 'artifacts'), ('effect', 'effects')):
        for product in request.get('answer_context', {}).get(key, ()):
            if product['id'] in actual:
                target = product.get('target', {})
                products[product['id']] = {'kind': kind, **{k: deepcopy(product[k]) for k in
                    ('type', 'description', 'action', 'arguments', 'object') if k in product},
                    **{k: deepcopy(target[k]) for k in ('dataset', 'parameters') if k in target}}
    product_slots = {ref: 'p' + str(i) for i, ref in enumerate(products)}
    result['products'] = {product_slots[ref]: product for ref, product in products.items()}
    # Render exactly the selected receipt identities, separately from evidence.
    from .renderer import claim_text
    canonical = {claim['id']:claim for claim in request['claims']}
    for ref, product in products.items():
        if product['kind'] == 'claim' and canonical[ref].get('basis_refs'):
            result['products'][product_slots[ref]]['rendered_text'] = claim_text(canonical[ref], context=request['claims'])
    selected_sources = {product['source'] for product in products.values() if product['kind'] == 'claim'}
    result['unselected_evidence'] = [claim['id'] for claim in claims if claim['id'] not in selected_sources]
    for slot, part in decision_slots(request).items():
        if part['kind'] == 'request':
            parts[slot]['products'] = [product_slots[ref] for ref in part.get('support_refs', ()) if ref in product_slots]
        if part.get('projection_product'):
            parts[slot]['products'] = [product_slots[part['projection_product']['ref']]]
    if any(part.get('review_rule_ids') for part in request['parts']):
        from .review_rules import rule_catalog
        rules = rule_catalog(request)
        for slot, part in decision_slots(request).items():
            if part.get('review_rule_ids'):
                parts[slot]['rules'] = [{name: rules[key][name] for name in ('kind', 'value', 'unit', 'authority')
                                         if name in rules[key]} for key in part['review_rule_ids']]
    return result


def _rewrite(request, part, replacement):
    from .contracts import text
    from .review_contract import compile_correction

    replacement = text(replacement, limit=16000)
    runs = []
    for i, piece in enumerate(re.split(r'\{\{(b[0-9]+)\}\}', replacement)):
        if i % 2:
            runs.append({'keep': piece})
        elif piece:
            if '{{' in piece or '}}' in piece:
                raise ContractError('audit_correction', '修订文字引用了不存在的宿主绑定。')
            runs.append({'text': piece})
    return compile_correction(request, part, runs, retained=_retained_bindings(request, part))



def prepare_decisions(request, document):
    """Translate segment verdicts into host-bound assembly decisions."""
    from .audit import decision_slots, MAX_REASON_CHARS
    from .contracts import text
    from .review_contract import quantity_atoms

    request, decisions = deepcopy(request), deepcopy(document['decisions'])
    if not isinstance(decisions, dict):
        raise ContractError('audit_decisions', '审核须按本次宿主槽位分别返回裁决。')
    errors, corrections = {}, {}
    request['_expected_dispositions'] = {slot: row.get('disposition') for slot, row in decisions.items() if isinstance(row, dict)}
    for slot, part in decision_slots(request).items():
        row = decisions.get(slot)
        if not isinstance(row, dict):
            continue
        part_id = part['part_id']
        try:
            disposition = row.get('disposition')
            required = {'disposition'} | ({'reason'} if part['kind'] == 'request' else set())
            if part['kind'] == 'hypothesis':
                required |= {'relation', 'limitations'}
            if disposition == 'fix' and part['kind'] == 'text':
                required.add('fixed_text')
            optional = set() if part['kind'] == 'request' else {'reason'}
            if disposition == 'gap' and part['kind'] == 'text':
                optional.add('fixed_text')
            fields(row, required, optional)
            if 'reason' in row:
                text(row['reason'], limit=MAX_REASON_CHARS)
            if disposition not in {'accept', 'fix', 'gap'}:
                raise ContractError('audit_disposition', '开放段须返回保留、纠偏或缺口。')
            if disposition == 'fix' and part['kind'] != 'text':
                raise ContractError('audit_disposition', '只有正文段可以纠偏，不能改写原问或选择产品。')
            if disposition == 'fix':
                corrected = _rewrite(request, part, row.pop('fixed_text'))
                corrections[part_id] = corrected
                row['disposition'] = 'accept'
            elif disposition == 'gap':
                replacement = row.pop('fixed_text', None)
                if replacement is None:
                    row['disposition'] = 'reject'
                else:
                    if replacement == part['text']:
                        if quantity_atoms(request, part):
                            raise ContractError('audit_numeric_coverage', '缺口说明含未绑定数量。')
                    else:
                        corrections[part_id] = _rewrite(request, part, replacement)
                    row.update(disposition='accept', coverage_excluded=True)
            elif part['kind'] == 'text' and quantity_atoms(request, part):
                raise ContractError('audit_numeric_coverage', '开放段含未绑定数量，请按本段已核事实纠偏。')
            owned = set(part.get('review_claim_refs', part['claim_refs']))
            if part['kind'] != 'hypothesis':
                owned.update(part['requirement_ids'])
            if part['kind'] in {'style', 'constraint'}:
                owned.update(part.get('support_refs', []))
            row['evidence_refs'] = sorted(owned)
            row.setdefault('reason', '本段通过语义审核。' if row['disposition'] == 'accept' else '本段语义未核定。')
        except (ValueError, TypeError, KeyError) as exc:
            errors[part_id] = {'code': getattr(exc, 'code', 'audit_return_schema'), 'reason': str(exc)}
    if errors:
        request['_review_preparation_errors'] = errors
    if corrections:
        request['_review_corrections'] = corrections
    return request, decisions


def settle_reviewed_duties(request, verdicts, parts):
    """Settle one semantic vote on the host-fixed retained composition."""
    from .audit import _failed, require_obligation_checks, decision_slots
    from .contracts import digest
    original = {part['part_id']: part for part in request['parts']}
    slots = {part['part_id']: slot for slot, part in decision_slots(request).items()}
    expected = request.get('_expected_dispositions', {})
    actual = {p['ref'] for p in request.get('answer_context', {}).get('selected_products', ())}
    if 'selected_products' not in request.get('answer_context', {}):
        actual = {ref for unit in request.get('_request_units', ())
                  for ref in original[unit['part_id']].get('support_refs', ()) if ref not in original}
    products = {claim['id'] for claim in request['claims'] if claim['id'] in actual and claim.get('value') is not None
                and not claim.get('target', {}).get('completion_gap')}
    products.update(row['id'] for key in ('artifacts', 'effects')
        for row in request.get('answer_context', {}).get(key, ())
        if not row.get('completion_gap') and not row.get('target', {}).get('completion_gap'))
    rows = {}
    for unit in request.get('_request_units', ()):
        pid = unit['part_id']
        part, row = original[pid], deepcopy(verdicts[pid])
        rows[pid] = row
        if row['disposition'] == 'unassessed' or row.get('issue'):
            if row['disposition'] == 'unassessed' and not row.get('issue'):
                rows[pid] = _failed(row, ContractError('audit_missing_decision', '本次完整原问缺少合法裁决。'), ['request', pid])
            continue  # Preserve missing/invalid vote as the first deviation.
        try:
            if (digest(encode(part)) != unit['root_sha256']
                    or digest(encode([original[ref] for ref in unit['members']])) != unit['members_sha256']
                    or digest(encode([original[ref] for ref in unit['presentations']])) != unit['presentations_sha256']):
                raise ContractError('audit_unit_identity', '原问或宿主固定段归属在审核后发生变化。')
            changed = request.get('_review_malformed') or any(expected.get(slots[ref]) not in {'accept', 'fix', 'gap'}
                or expected[slots[ref]] in {'accept', 'fix'}
                and (verdicts[ref]['disposition'] != 'accept' or verdicts[ref].get('coverage_excluded'))
                for ref in unit['members'])
            changed = changed or any(expected[slots[ref]] not in {'accept', 'gap'}
                or verdicts[ref].get('issue')
                or expected[slots[ref]] == 'accept' and verdicts[ref]['disposition'] != 'accept'
                for ref in unit['presentations'] if slots[ref] in expected)
            if row['disposition'] == 'accept' and changed:
                raise ContractError('audit_unit_composition', '宿主准入改变了审核预期保留的正文，原问尚未闭合。')
            if row['disposition'] == 'accept' and part.get('submission_issues'):
                raise ContractError('audit_unadmitted_submission', '终稿局部部件仍未准入，保留有效内容并部分交付。')
            supports = [ref for ref in unit['members'] if verdicts[ref]['disposition'] == 'accept'
                        and not verdicts[ref].get('coverage_excluded')]
            excluded = {original[ref]['projection_product']['ref'] for ref in unit['presentations']
                        if verdicts[ref]['disposition'] == 'reject'}
            supports += [ref for ref in part.get('support_refs', ()) if ref in products and ref not in excluded]
            supports = list(dict.fromkeys(supports))
            accepted = row['disposition'] == 'accept'
            row['obligation_checks'] = [{'source': duty['source'], 'kind': duty.get('kind', 'explanation'),
                'outcome': 'satisfied' if accepted else 'missing', 'support_refs': supports,
                'reason': row['reason']} for duty in _obligations(request, part)]
            row['evidence_refs'] = list(dict.fromkeys(row.get('evidence_refs', []) + supports))
            if part.get('request_root'):
                require_obligation_checks(request, part, row, parts, verdicts)
        except (ValueError, TypeError, KeyError) as exc:
            rows[pid] = _failed(dict(row, disposition='unassessed'), exc, ['request', pid] + getattr(exc, 'path', []))
    return rows
