"""One production review of authored segments, with host-owned result proofs.

Each authored segment carries only its assigned evidence and unresolved duties.
The return contains one verdict per segment. The host settles original duties.
"""
from copy import deepcopy
import json
import re

from .contracts import ContractError, encode, fields


PROTOCOL = 'open_content_review.verdict.v1'
INSTRUCTIONS = (
    '只审核新增开放段与原问未决义务。claims 是宿主按段预筛的已核证据。'
    '不复算、复述或重新证明已核事实。判断段落有无错值、错源、错单位、越界、失实推论或缺必要前提。'
    '完整保留 AND、否定、触发和停止条件。拟合情景不是已验证预测，未知尺度不转换成百分比。'
    '观测值不能自行充当行动规则；硬门槛须有原用户规则或明确适用的规范。'
    '只返回一次 JSON，形如 {"command":"submit_review","decisions":{"part_0":{"disposition":"accept","reason":"依据与边界完整。"}}}。'
    '用实际段槽。duties 是宿主交给该段的原义务。accept 表示文字有依据且满足这些要求；无法满足则用 gap 说明缺口。'
    'fix 附 fixed_text 给可交付的修订文字；保留已绑定数值时用本段 {{b0}} 等原标记。'
    'host_issues是宿主已确定的准入缺口，accept不能消除它。unbound_quantities中的数字没有本段数量证明；'
    '用fix删除不必要的编号、重复数值或无据门槛，保留有用解释及完整条件；需要保留的已绑定数量只用{{b0}}等本段标记。'
    '纠偏不要新增裸数字、其它段标记或来源选择；本次没有某项证据不等于该项从未产出。'
    'gap 可附一段可独立保留的真实缺口说明 fixed_text，该说明不满足所缺义务。'
    '无需返回来源、原文坐标、数量证明或覆盖结果。没有实际结果或操作时不能用解释冒充交付。'
    '假设关系段按其所列语义字段说明关系和限制。'

)


def _retained_bindings(request, part):
    from .answer_references import validate_host_bindings
    return {f'b{i}': row for i, row in enumerate(validate_host_bindings(request, part))}


def scoped_request(request):
    """Bind the evidence each segment can actually use, before serialization."""
    from .literal_binding import bind_free_literals
    from .review_sources import mechanical_source_refs

    active = deepcopy(request)
    active['wire_protocol'] = PROTOCOL
    active['parts'] = [bind_free_literals(active, part) if part['kind'] == 'text' else part
                       for part in active['parts']]
    claims = {claim['id']: claim for claim in active['claims']}
    for part in active['parts']:
        if part['kind'] == 'request':
            continue
        refs = [ref for ref in part['claim_refs'] if ref in claims]
        if part['kind'] == 'text':
            from .answer_references import literal_roles
            # A complete source-date label may require its original scope
            # context even when the prose does not quote that claim's scalar
            # day count. Keep only explicitly cited current origins;
            # labels still grant no quantity, result or coverage authority.
            bound = mechanical_source_refs(active, part, [], part.get('host_bindings', []))
            label_context = []
            for role in literal_roles(active, part):
                origins = set(role['proof'].get('source_claim_refs', ())) & set(refs)
                groups = {}
                for cid in sorted(origins):
                    claim = claims[cid]
                    parameters = claim.get('target', {}).get('business_product', {}).get('parameters', {})
                    key = encode([claim.get('scope'), active.get('claim_source_labels', {}).get(cid, []),
                        claim.get('target', {}).get('tool'),
                        {k:v for k,v in parameters.items() if k != 'comparison_output'}])
                    groups.setdefault(key, []).append(cid)
                # Source/date proof stays complete in the host catalogue. A
                # repeated scalar is not extra semantic context for that same
                # source, range and method. Keep each distinct scope, prefer a
                # value already discussed, and never grant a new quantity.
                for group in groups.values():
                    label_context.append(next((cid for cid in group if cid in bound['claims']), group[0]))
            context = part['text'].casefold()
            refs = list(dict.fromkeys(bound['claims'] + label_context + [
                ref for ref in refs if _describes_claim(context, claims[ref])
            ]))
            if bound['rules']:
                part['review_rule_ids'] = bound['rules']
        part['review_claim_refs'] = refs
    # Bindings are frozen once at the dispatch boundary; the post-return
    # settlement consumes these exact rows instead of re-deriving them.
    active['_duty_bindings'] = [
        {'part_id': part['part_id'], 'duty': deepcopy(duty),
         'groups': {key: list(ids) for key, ids in groups.items()}}
        for part, duty, groups in _duty_bindings(active)]
    return active


def _request_duty_bindings(request):
    """Dispatch-frozen rows first; derive only for unscoped direct callers."""
    parts = {part['part_id']: part for part in request['parts']}
    stored = request.get('_duty_bindings')
    if stored is None:
        return list(_duty_bindings(request))
    return [(parts[row['part_id']], row['duty'], row['groups'])
            for row in stored if row['part_id'] in parts]


def _describes_claim(context, claim):
    """Use a named measure or an explicitly discussed structured result."""
    from .presentation_scope import QUANTITY_WORDS

    target = claim.get('target', {})
    product = target.get('business_product', {})
    value = claim.get('value')
    if (target.get('tool')=='curve_fitting' and product.get('kind')=='series'
            and (_COORDINATE.search(context) or any(word in context for word in ('原观测','观测区间','观测窗口')))):
        # A boundary claim needs its explicitly cited observed series, even
        # when it quotes no y value. Scope context is not a new observation or
        # a source-unit grant, and never selects another part's products.
        return True
    if product.get('kind') == 'scenario' and isinstance(value, list):
        return any(isinstance(row, dict) and type(row.get('x')) in (int, float)
                   and (re.search(rf'(?<![a-z0-9])d\s*{row["x"]:g}(?!\d)', context)
                        or row.get('family') and row['family'].casefold() in context)
                   for row in value)
    if (product.get('parameters', {}).get('comparison_output') == 'comparison'
            and re.search(r'两(?:期|个窗口)|(?:both|two) (?:periods|windows)', context)):
        return any(term in context for kind in ('sum', 'mean') for term in QUANTITY_WORDS[kind]) or '日均' in context
    label = claim.get('label', '')
    if label and len(label) > 1 and label.casefold() in context:
        return True
    metric = target.get('metric')
    terms = QUANTITY_WORDS.get(target.get('statistic'), ())
    if not metric:
        return any(term.casefold() in context for term in terms)
    metric_name = re.escape(metric.casefold())
    return any(re.search(rf'(?<![a-z0-9_]){metric_name}(?![a-z0-9_])\s*(?:的|[：:])?\s*{re.escape(term.casefold())}', context)
               for term in terms)


def _obligations(request, part):
    if part.get('retained_obligations'):
        return part['retained_obligations']
    if 'unsettled_ranges' in part:
        return part['unsettled_ranges']
    from .review_contract import part_numeric_atoms
    from .review_ranges import request_ranges
    return request_ranges(part, atoms=part_numeric_atoms(request, part))


_ACTION_DUTY = re.compile(
    r'(?:我的(?:行动)?规则(?:是)?[：:]|否则|行动门槛|行动建议|触发条件|停止条件|触发、停止)')
_COORDINATE = re.compile(r'(?<![a-z0-9])d\s*(\d+)', re.I)
_LIMIT_DUTY = re.compile(r'(?:限制|边界|不得|不要|保持未知|不可验证|未做.*验证)')


def _duty_bindings(request):
    """Bind textual duties to candidate segments before any verdict exists."""
    from .audit import decision_slots

    candidates = [p for p in decision_slots(request).values() if p['kind'] in {'text', 'hypothesis'}]
    for part in request['parts']:
        if part['kind'] != 'request':
            continue
        owned = set(part.get('support_refs', []))
        for duty in _obligations(request, part):
            source = duty['source']
            words = part['text'][source['start']:source['end']]
            mechanical = duty.get('kind') in {'result', 'operation', 'presentation'}
            purposes = duty.get('purposes', ())
            # An explicitly selected rewrite is judged against the whole
            # original obligation on its retained body. The accepted-answer
            # owner supplies that scope; lexical purpose inference must not
            # prevent its single semantic review from assessing preservation.
            rewrite = not mechanical and any(r.get('answer_baseline') and r.get('request_root')
                and r['id'] in part['requirement_ids'] for r in request['requirements'])
            if not purposes and not mechanical and not rewrite:
                purposes = [purpose for test, purpose in
                            ((_ACTION_DUTY, 'conditional_action'), (_LIMIT_DUTY, 'limitation'))
                            if test.search(words)]
            duty = dict(duty, purposes=purposes)
            coordinates = set(_COORDINATE.findall(words.casefold()))
            groups = {}
            for candidate in candidates:
                if part.get('_duty_review') and candidate['kind']=='hypothesis':
                    # A relation verdict certifies that candidate's current
                    # status; the supported original task has its own slot in
                    # this same review. It must not self-complete that task.
                    continue
                prose = candidate.get('text', '')
                roles = {candidate.get('purpose', 'interpretation')}
                if re.search(r'仅|只.*描述|未声明|未验证|不(?:证明|代表|支持|推断|确证)|不足以', prose):
                    roles.add('limitation')
                if not mechanical and candidate['part_id'] in owned:
                    for purpose in sorted(roles & set(purposes) if purposes else roles, key=str):
                        groups.setdefault(purpose, []).append(candidate['part_id'])
            # A single original duty can be fulfilled by several retained
            # segments. Coordinate coverage belongs to their union; requiring
            # every segment to repeat every coordinate loses bounded advice.
            covered = {coordinate for ids in groups.values() for candidate in candidates
                       if candidate['part_id'] in ids
                       for coordinate in _COORDINATE.findall(candidate.get('text', '').casefold())}
            if not coordinates <= covered:
                groups = {}
            if not groups and part.get('_duty_review'):
                # No authored segment exists; the supported duty is judged on
                # the original request itself within the same single review.
                groups = {purpose: [part['part_id']] for purpose in purposes or ('duty',)}
            yield part, duty, groups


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
                                         'limitations', 'measurement_scope') if key in part}
        row['sources'] = part.get('review_claim_refs', part['claim_refs'])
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

    by_id = {part['part_id']: parts[slot] for slot, part in decision_slots(request).items()}
    duties = {}
    for part, duty, groups in _request_duty_bindings(request):
        if not groups:
            continue
        start, end = (duty['source'][name] for name in ('start', 'end'))
        identity = (part['part_id'], start, end)
        if identity not in duties:
            duties[identity] = (f'd{len(duties)}', part['text'][start:end])
        key, _ = duties[identity]
        for ids in groups.values():
            for part_id in ids:
                by_id[part_id].setdefault('duties', []).append(key)
    for slot, part in decision_slots(request).items():
        if part['kind'] in {'style', 'constraint'}:
            parts[slot]['segments'] = [other for other, row in decision_slots(request).items()
                                       if row['part_id'] in part.get('support_refs', [])]
    allowed = {ref for part in parts.values() for ref in part['sources']}
    selected = [claim for claim in request['claims'] if claim['id'] in allowed]
    slots = {claim['id']: f'c{index}' for index, claim in enumerate(selected)}
    for part in parts.values():
        part['sources'] = [slots[ref] for ref in part['sources'] if ref in slots]
    labels = request.get('claim_source_labels', {})
    claims = [_lean_claim(claim, slots[claim['id']], labels.get(claim['id'])) for claim in selected]
    result = {'protocol': PROTOCOL, 'parts': parts, 'claims': claims,
              'duties': dict(duties.values())}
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
    from .literal_binding import bind_free_literals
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
    return compile_correction(request, part, runs, retained=_retained_bindings(request, part),
                              bind_literals=bind_free_literals)



def prepare_decisions(request, document):
    """Translate segment verdicts into host-bound assembly decisions."""
    from .audit import decision_slots, MAX_REASON_CHARS
    from .contracts import text
    from .review_contract import quantity_atoms

    request, decisions = deepcopy(request), deepcopy(document['decisions'])
    if not isinstance(decisions, dict):
        raise ContractError('audit_decisions', '审核须按本次宿主槽位分别返回裁决。')
    errors, corrections = {}, {}
    for slot, part in decision_slots(request).items():
        row = decisions.get(slot)
        if not isinstance(row, dict):
            continue
        part_id = part['part_id']
        try:
            disposition = row.get('disposition')
            required = {'disposition'}
            if part['kind'] == 'hypothesis':
                required |= {'relation', 'limitations'}
            if disposition == 'fix' and part['kind'] == 'text':
                required.add('fixed_text')
            optional = {'reason'}
            if disposition == 'gap' and part['kind'] == 'text':
                optional.add('fixed_text')
            fields(row, required, optional)
            if 'reason' in row:
                text(row['reason'], limit=MAX_REASON_CHARS)
            if disposition not in {'accept', 'fix', 'gap'}:
                raise ContractError('audit_disposition', '开放段须返回保留、纠偏或缺口。')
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
    """Build each coverage trace from actual admitted text and host products."""
    from .audit import _failed, require_obligation_checks
    actual_products = {row['id'] for row in request['claims']
                if row.get('value') is not None and not row.get('target', {}).get('completion_gap')}
    actual_products.update(row['id'] for key in ('artifacts', 'effects')
                    for row in request.get('answer_context', {}).get(key, [])
                    if not row.get('completion_gap') and not row.get('target', {}).get('completion_gap'))
    rows = {}
    for part, duty, groups in _request_duty_bindings(request):
        part_id = part['part_id']
        if part.get('_duty_review') and verdicts[part_id]['disposition'] == 'unassessed':
            # The original request occupies a real verdict slot. Settlement
            # cannot erase its failed admission and mark the review complete.
            rows[part_id] = deepcopy(verdicts[part_id])
            if 'issue' not in rows[part_id]:
                rows[part_id] = _failed(rows[part_id], ContractError('audit_missing_decision',
                    '本次原义务没有实际通过准入的审核裁决。'), ['decisions', part_id])
            continue
        row = rows.setdefault(part_id, {'disposition': 'accept', 'reason': '原义务由已保留正文及实际交付结算。',
                                        'obligation_checks': [], 'evidence_refs': []})
        source = duty['source']
        coordinates = set(_COORDINATE.findall(part['text'][source['start']:source['end']].casefold()))
        retained = {purpose: [ref for ref in ids if verdicts[ref]['disposition'] == 'accept'
                              and not verdicts[ref].get('coverage_excluded')]
                    for purpose, ids in groups.items()}
        supports = [ref for ids in retained.values() for ref in ids]
        if part.get('_duty_review'):
            # A request's accepted semantic vote is not its own evidence.
            # Bind it to actual retained products, including the exact fresh
            # baseline already admitted by the publication owner.
            supports = [ref for ref in supports if ref != part_id] + (
                [ref for ref in part.get('support_refs', []) if ref in actual_products]
                if part_id in supports else [])
        kind = duty.get('kind') or 'explanation'
        products = duty.get('products', [])
        supports.extend(ref for ref in products if ref in part.get('support_refs', ()))
        covered = {coordinate for ids in retained.values() for ref in ids if ref in parts
                   for coordinate in _COORDINATE.findall(parts[ref].get('text', '').casefold())}
        satisfied = (bool(supports) and coordinates <= covered and set(products) <= set(supports)
                     and all(retained.get(purpose) for purpose in duty.get('purposes', ())))
        row['obligation_checks'].append({'source': duty['source'], 'kind': kind,
            'outcome': 'satisfied' if satisfied else 'missing', 'support_refs': list(dict.fromkeys(supports)),
            'reason': '实际交付已保留。' if satisfied else '未保留与此项原义务对应的完整交付。'})
        row['evidence_refs'].extend(ref for ref in supports if ref not in row['evidence_refs'])
        if not satisfied:
            row['disposition'] = 'reject'
            gaps = [verdicts[ref]['reason'] for ids in groups.values() for ref in ids
                    if verdicts[ref]['disposition'] == 'reject']
            if gaps:
                row['reason'] = gaps[0]
            elif row['reason'] == '原义务由已保留正文及实际交付结算。':
                row['reason'] = '本次仍有未交付的原义务。'
    for part_id, row in rows.items():
        part = parts[part_id]
        if part.get('request_root') and 'issue' not in row:
            if part.get('_duty_review') and row['disposition']=='reject':
                unresolved=[candidate['hypothesis_id'] for candidate in parts.values()
                    if candidate['kind']=='hypothesis'
                    and set(candidate['requirement_ids']) & set(part['requirement_ids'])
                    and verdicts[candidate['part_id']]['disposition']=='accept'
                    and verdicts[candidate['part_id']].get('relation')=='unresolved']
                if unresolved:row['reason']+='；仍未决的原假设：'+', '.join(unresolved)
            try:
                require_obligation_checks(request, part, row, parts, verdicts)
            except (ValueError, TypeError, KeyError) as exc:
                rows[part_id] = _failed(dict(row, disposition='unassessed'), exc,
                                       ['obligation_checks'] + getattr(exc, 'path', []))
    return rows
