"""One production review of authored segments, with host-owned result proofs."""
from copy import deepcopy

from .contracts import ContractError, encode, fields


PROTOCOL = 'open_content_review.v5'
INSTRUCTIONS = (
    '只审核新增开放段与原问未决义务。claims 是供判断语义所需的已核证据。'
    '不复算、复述或重新证明已核事实。判断段落有无错值、错源、错单位、越界、失实推论或缺必要前提。'
    '完整保留 AND、否定、触发和停止条件。拟合情景不是已验证预测，未知尺度不转换成百分比。'
    '观测值不能自行充当行动规则；硬门槛须有原用户规则或明确适用的规范。'
    '只返回一次 JSON，形如 {"command":"submit_review","decisions":{"part_0":{"disposition":"accept"}},'
    '"coverage":{"request":{"obligation_checks":[{"kind":"explanation","outcome":"satisfied","support_refs":{"e1":true}}]}}}。'
    '例中键须替换为本次实际槽位。开放文字用 accept、reject、unassessed 或 correct。'
    'correct 附 text 给整段修订文字；若保留段内已绑定数量，用原段列出的 {{b0}} 等标记原样引用。'
    '只保留与解释相关的已核数字，不写新的无绑定数字。未绑定数字需要改写为有据的解释，不能直接接受。'
    'reject 或 unassessed 用 reason 说明具体缺口。所有段型只用 semantic_sources 数组指定语义来源。'
    '只选择对应段提供的 sources。额外裁决字段只在相应段的 decision_fields 中给出。'
    'coverage 只核未结算原文；kind 为 result、operation、explanation、presentation。'
    'outcome 为 satisfied、legitimate_unknown、missing；缺口写 reason。只用实际保留的段、已交付产品或实际效果。'
    '对每个 origin_ranges 区间逐一说明满足或缺失；多段时每项用 source 选择该区间，如 {"first":"r0","last":"r0"}。'
    '保留义务用 obligation_id。'
    '表格是正式正文。只判断 origin_ranges 中的原义务。已核交付不用重报。'
    'origin_roles 是宿主已区分的原义务。解释用实际保留的对应正文支持。'
    '建议、触发、停止、方法和限制属于解释；只有原问要求实际执行的动作才是 operation。'
    '未知判断不能代替必要操作；解释不能代替实际计算。'
)



def _retained_bindings(request, part):
    from .answer_references import validate_host_bindings
    return {f'b{i}': row for i, row in enumerate(validate_host_bindings(request, part))}


def scoped_request(request):
    """The frame and validator receive exactly the same evidence allowance."""
    from .literal_binding import bind_free_literals
    from .review_sources import mechanical_source_refs

    active = deepcopy(request)
    selected = {ref for req in active['requirements'] if not req.get('inherited_answer')
                for key in ('claim_ids', 'direct_product_refs') for ref in req.get(key, [])}
    selected.update(n['ref'] for n in active['answer_context']['nodes'] if n['kind'] == 'claim')
    # A referenced candidate or an actual open duty can need evidence that
    # was not itself published. Never expose a completed turn's catalogue.
    for part in active['parts']:
        if part['kind'] == 'hypothesis':
            selected.update(part['claim_refs'])
        if part['kind'] == 'text' and part.get('host_bindings'):
            selected.update(mechanical_source_refs(active, part, [], part['host_bindings'])['claims'])
    for part in active['parts']:
        part['claim_refs'] = [ref for ref in part['claim_refs'] if ref in selected]
    for req in active['requirements']:
        if 'context_claim_ids' in req:
            req['context_claim_ids'] = [ref for ref in req['context_claim_ids'] if ref in selected]
    active['claims'] = [c for c in active['claims'] if c['id'] in selected]
    active['answer_context'].pop('business_history', None)
    active['parts'] = [bind_free_literals(active, part) if part['kind'] == 'text' else part
                       for part in active['parts']]
    active['wire_protocol'] = PROTOCOL
    return active


def _origin_ranges(request, part):
    if 'unsettled_ranges' in part:
        return part['unsettled_ranges']
    from .review_contract import part_numeric_atoms
    from .review_ranges import request_ranges
    return request_ranges(part, atoms=part_numeric_atoms(request, part))


def review_view(request):
    from .audit import coverage_slots, decision_slots, reference_slots
    from .review_ranges import obligation_catalog
    from .review_sources import semantic_source_catalog

    references = reference_slots(request)
    slots = {ref: slot for slot, ref in references.items()}
    parts = {}
    for slot, part in decision_slots(request).items():
        row = {key: part[key] for key in ('kind', 'text', 'purpose', 'statement', 'style',
                                         'limitations', 'measurement_scope') if key in part}
        if part['part_id'] in slots:
            row['support_ref'] = slots[part['part_id']]
        if part['kind'] == 'text':
            row['sources'] = list(semantic_source_catalog(request, part))
            retained = _retained_bindings(request, part)
            if retained:
                row['retained_bindings'] = {key: item['literal'] for key, item in retained.items()}
        else:
            row['sources'] = [slots[ref] for ref in dict.fromkeys(
                part['requirement_ids'] + part['claim_refs'] + part.get('support_refs', []))]
            if part['kind'] == 'hypothesis':
                row['decision_fields'] = ['relation', 'limitations']
        parts[slot] = row

    coverage = {}
    for slot, part in coverage_slots(request).items():
        ranges = _origin_ranges(request, part)
        coverage[slot] = {
            'source_turn': part.get('source_turn'),
            'root': bool(part.get('request_root')),
            'requirement_refs': [slots[ref] for ref in part['requirement_ids']],
            'supports': [slots[ref] for ref in part.get('support_refs', [])],
            'retained_obligations': obligation_catalog(part),
            'origin_ranges': {row['id']: row['text'] for row in ranges},
        }
        roles = {row['id']: {'kind': row['kind'], 'purposes': row.get('purposes', [])}
                 for row in ranges if 'kind' in row}
        if roles:
            coverage[slot]['origin_roles'] = roles
        for key, value in (('scope', part.get('necessary_scope')),
                           ('execution_boundary', part.get('execution_boundary')),
                           ('amendments', part.get('business_task', {}).get('scope_amendments'))):
            if value:
                coverage[slot][key] = value


    claims = []
    for claim in request['claims']:
        row = {key: claim[key] for key in ('id', 'label', 'value', 'unit', 'scope', 'limitations') if key in claim}
        target = claim.get('target', {})
        versions = request.get('claim_source_labels', {}).get(claim['id'])
        if versions:
            row['source_versions'] = versions
        row['target'] = {key: target[key] for key in (
            'tool', 'dataset', 'metric', 'statistic', 'parameters', 'completion_gap'
        ) if key in target}
        claims.append(row)
    context = request['answer_context']
    rules = request.get('rule_context', {}).get('layers', [])
    return {'protocol': PROTOCOL, 'parts': parts, 'coverage': coverage,
            'reference_slots': references, 'claims': claims,
            **({'project_rules': [layer['text'] for layer in rules]} if rules else {}),
            **{key: context[key] for key in ('effects', 'artifacts', 'answer_baselines') if context.get(key)}}


def _rewrite(request, part, replacement):
    import re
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
    """Bind the small semantic return to the existing host verdict and trace."""
    from .audit import coverage_slots, decision_slots, reference_slots
    from .answer_references import literal_roles
    from .literal_binding import bind_free_literals
    from .review_contract import part_numeric_atoms, quantity_atoms
    from .review_ranges import obligation_catalog, resolve_range

    request, document = deepcopy(request), deepcopy(document)
    request['parts'] = [bind_free_literals(request, part) if part['kind'] == 'text' else part
                        for part in request['parts']]
    decisions, coverage = document['decisions'], document['coverage']
    if not isinstance(decisions, dict) or not isinstance(coverage, dict):
        raise ContractError('audit_decisions', '审核须按本次宿主槽位分别返回裁决。')
    errors, corrections = {}, {}
    for slot, part in decision_slots(request).items():
        row = decisions.get(slot)
        if not isinstance(row, dict):
            continue
        try:
            if part['kind'] != 'text':
                extra = {'relation', 'limitations'} if part['kind'] == 'hypothesis' else set()
                fields(row, {'disposition', 'semantic_sources'} | extra, {'reason'})
                sources = row.pop('semantic_sources')
                if not isinstance(sources, list) or any(not isinstance(ref, str) for ref in sources):
                    raise ContractError('audit_evidence', '语义来源须为当前段的槽位数组。')
                row['evidence_refs'] = dict.fromkeys(sources, True)
            elif row.get('disposition') == 'correct':
                fields(row, {'disposition', 'text'}, {'reason', 'semantic_sources'})
                corrected = _rewrite(request, part, row.pop('text'))
                corrections[part['part_id']] = corrected
                row['disposition'] = 'accept'
            else:
                fields(row, {'disposition'}, {'reason', 'semantic_sources'})
                if row['disposition'] == 'accept' and quantity_atoms(request, part):
                    raise ContractError('audit_numeric_coverage', '开放段含未绑定数量，请按本段已核事实纠偏。')
            if part['kind'] == 'text':
                row.setdefault('semantic_sources', [])
            row.setdefault('reason', '本段通过语义审核。' if row['disposition'] == 'accept' else '本段语义未核定。')
        except (ValueError, TypeError, KeyError) as exc:
            errors[part['part_id']] = {'code': getattr(exc, 'code', 'audit_return_schema'), 'reason': str(exc)}
    for slot, part in coverage_slots(request).items():
        row = coverage.get(slot)
        if not part.get('request_root') or not isinstance(row, dict):
            continue
        try:
            fields(row, {'obligation_checks'}, {'disposition', 'reason'})
            checks = row['obligation_checks']
            if not isinstance(checks, list) or len(checks) > 128:
                raise ContractError('audit_obligations', '原义务核对须为有界清单。')
            anchors = obligation_catalog(part)
            offered = _origin_ranges(request, part)
            supports = {}
            for check in checks:
                if anchors:
                    fields(check, {'obligation_id', 'outcome', 'support_refs'}, {'reason'})
                    anchor = anchors.get(check.pop('obligation_id'))
                    if anchor is None:
                        raise ContractError('audit_obligation_origin', '保留义务必须选择已有原身份。')
                    check.update(deepcopy(anchor))
                else:
                    fields(check, {'kind', 'outcome', 'support_refs'}, {'source', 'reason'})
                    if len(checks) != 1 and 'source' not in check:
                        raise ContractError('audit_obligation_origin', '多项义务须定位各自原文。')
                    origin = check.get('source')
                    if origin is None and len(offered) == 1:
                        origin = offered[0]['source']
                    check['source'] = resolve_range(part['text'], origin, offered=offered,
                        protected=[a['source'] for a in literal_roles(request, part)], atoms=part_numeric_atoms(request, part))
                if not isinstance(check['support_refs'], dict):
                    raise ContractError('audit_support', '义务支持须使用实际引用槽。')
                check.setdefault('reason', '原义务缺少实际交付。' if check['outcome'] == 'missing' else '本次语义核对。')
                supports.update(check['support_refs'])
            row.setdefault('disposition', 'reject' if not checks or any(
                check['outcome'] == 'missing' for check in checks) else 'accept')
            row.setdefault('reason', '本次未决原义务已核。' if row['disposition'] == 'accept'
                           else '本次仍有未交付的原义务。')
            if not supports and row['disposition'] != 'accept':
                supports = {ref: True for ref, identity in reference_slots(request).items()
                            if identity in part['requirement_ids']}
            row['evidence_refs'] = supports
        except (ValueError, TypeError, KeyError) as exc:
            errors[part['part_id']] = {'code': getattr(exc, 'code', 'audit_return_schema'), 'reason': str(exc)}
    if errors:
        request = dict(request, _review_preparation_errors=errors)
    if corrections:
        request = dict(request, _review_corrections=corrections)
    return request, document
