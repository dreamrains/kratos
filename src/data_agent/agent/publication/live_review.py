"""One production review of authored segments, with host-owned result proofs.

v6 target shape (plan §3.4.4 裁决协议目标形态): the message ships only
per-part host-bound evidence (≤20 claims), and the model returns only a
verdict per part plus an outcome lookup per host-enumerated obligation.
Source selection, original-text range matching and coverage bookkeeping are
host responsibilities; retired model-side proof fields are rejected.
"""
from copy import deepcopy

from .contracts import ContractError, encode, fields


PROTOCOL = 'open_content_review.v6'
MAX_REVIEW_CLAIMS = 20
OUTCOMES = ('satisfied', 'legitimate_unknown', 'missing')
INSTRUCTIONS = (
    '只审核新增开放段与原问未决义务。claims 是宿主按段预筛的已核证据。'
    '不复算、复述或重新证明已核事实。判断段落有无错值、错源、错单位、越界、失实推论或缺必要前提。'
    '完整保留 AND、否定、触发和停止条件。拟合情景不是已验证预测，未知尺度不转换成百分比。'
    '观测值不能自行充当行动规则；硬门槛须有原用户规则或明确适用的规范。'
    '只返回一次 JSON，形如 {"command":"submit_review","decisions":{"part_0":{"disposition":"accept"}},'
    '"coverage":{"request":{"outcomes":{"<义务id>":{"kind":"explanation","outcome":"satisfied"}}}}}。'
    '例中键须替换为本次实际槽位与义务。开放文字用 accept、reject、unassessed 或 correct。'
    'correct 附 text 给整段修订文字；若保留段内已绑定数量，用原段列出的 {{b0}} 等标记原样引用。'
    '只保留与解释相关的已核数字，不写新的无绑定数字。未绑定数字需要改写为有据的解释，不能直接接受。'
    'reject 或 unassessed 用 reason 说明具体缺口。证据选择、原文定位与覆盖归档由宿主完成，不要返回。'
    'coverage.outcomes 对 obligations 列出的每个义务返回 {"kind":…,"outcome":…}：kind 为 result、'
    'operation、explanation 或 presentation（义务已声明 kind 时须一致）；outcome 为 satisfied、'
    'legitimate_unknown 或 missing；缺口可用 reason 说明。表格是正式正文。'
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


def _part_evidence_union(request):
    """Only claims some open part may actually use are review evidence."""
    from .audit import decision_slots, review_evidence_refs
    union = set()
    for part in decision_slots(request).values():
        union.update(review_evidence_refs(request, part))
    return union


def _obligations(request, part):
    """Host-enumerated unsettled duties: retained anchors or open ranges."""
    from .review_ranges import obligation_catalog
    anchors = obligation_catalog(part)
    if anchors:
        return {key: deepcopy(anchor) for key, anchor in anchors.items()}
    return {row['id']: deepcopy(row) for row in _origin_ranges(request, part)}


def _lean_claim(claim, source_labels):
    row = {key: deepcopy(claim[key]) for key in ('id', 'label', 'value', 'unit') if key in claim}
    target = claim.get('target', {})
    identity = {key: target[key] for key in ('tool', 'dataset', 'metric', 'statistic')
                if isinstance(target.get(key), str) and target[key]}
    if identity:
        row['target'] = identity
    labels = source_labels.get(claim['id'])
    if labels:
        row['source_versions'] = labels
    return row


def review_view(request):
    from .audit import coverage_slots, decision_slots, reference_slots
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
        obligations = []
        for key, duty in _obligations(request, part).items():
            row = {'id': key, 'text': duty.get('text', '')}
            for name in ('kind', 'purposes'):
                if duty.get(name):
                    row[name] = deepcopy(duty[name])
            obligations.append(row)
        coverage[slot] = {
            'source_turn': part.get('source_turn'),
            'root': bool(part.get('request_root')),
            'obligations': obligations,
        }
        for key, value in (('scope', part.get('necessary_scope')),
                           ('execution_boundary', part.get('execution_boundary'))):
            if value:
                coverage[slot][key] = value

    allowed = _part_evidence_union(request)
    source_labels = request.get('claim_source_labels', {})
    claims = [_lean_claim(claim, source_labels) for claim in request['claims'] if claim['id'] in allowed]
    if len(claims) > MAX_REVIEW_CLAIMS:
        raise ContractError('review_evidence_bound',
                            '单次审核证据须按段预筛且保持有界（≤%d 条）。' % MAX_REVIEW_CLAIMS)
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
    from .literal_binding import bind_free_literals
    from .review_contract import quantity_atoms
    from .review_sources import semantic_source_catalog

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
            if part['kind'] == 'hypothesis':
                fields(row, {'disposition', 'relation', 'limitations'}, {'reason'})
            elif row.get('disposition') == 'correct':
                fields(row, {'disposition', 'text'}, {'reason'})
                corrected = _rewrite(request, part, row.pop('text'))
                corrections[part['part_id']] = corrected
                row['disposition'] = 'accept'
            else:
                fields(row, {'disposition'}, {'reason'})
                if row['disposition'] == 'accept' and quantity_atoms(request, part):
                    raise ContractError('audit_numeric_coverage', '开放段含未绑定数量，请按本段已核事实纠偏。')
            row['evidence_refs'] = dict.fromkeys(semantic_source_catalog(request, part), True)
            row.setdefault('reason', '本段通过语义审核。' if row['disposition'] == 'accept' else '本段语义未核定。')
        except (ValueError, TypeError, KeyError) as exc:
            errors[part['part_id']] = {'code': getattr(exc, 'code', 'audit_return_schema'), 'reason': str(exc)}
    for slot, part in coverage_slots(request).items():
        row = coverage.get(slot)
        if not part.get('request_root') or not isinstance(row, dict):
            continue
        try:
            fields(row, {'outcomes'}, {'reason'})
            outcomes = row['outcomes']
            duties = _obligations(request, part)
            if not isinstance(outcomes, dict) or not outcomes:
                raise ContractError('audit_obligations', '原义务核对须为非空的义务结果表。')
            unknown = set(outcomes) - set(duties)
            if unknown:
                raise ContractError('audit_obligation_origin', '义务结果必须使用宿主列出的原义务身份。')
            owned = set(part.get('support_refs', []))
            supports = {slot_id: True for slot_id, identity in reference_slots(request).items()
                        if identity in owned}
            checks = []
            for key, answer in outcomes.items():
                if not isinstance(answer, dict):
                    raise ContractError('audit_obligations', '义务结果须为 kind 与 outcome 的对象。')
                fields(answer, {'kind', 'outcome'}, {'reason'})
                duty = duties[key]
                kind = answer['kind']
                if kind not in ('result', 'operation', 'explanation', 'presentation'):
                    raise ContractError('audit_obligations', '义务类别须为 result、operation、explanation 或 presentation。')
                if duty.get('kind') and duty['kind'] != kind:
                    raise ContractError('audit_obligation_origin', '义务类别与宿主原义务不一致。')
                if answer['outcome'] not in OUTCOMES:
                    raise ContractError('audit_obligations',
                                        '义务结果须为 satisfied、legitimate_unknown 或 missing。')
                checks.append({'source': deepcopy(duty['source']), 'kind': kind,
                               'outcome': answer['outcome'], 'support_refs': dict(supports),
                               'reason': answer.get('reason') or '本次语义核对。'})
            row['obligation_checks'] = checks
            row['disposition'] = 'reject' if any(c['outcome'] == 'missing' for c in checks) else 'accept'
            row.setdefault('reason', '本次未决原义务已核。' if row['disposition'] == 'accept'
                           else '本次仍有未交付的原义务。')
            row['evidence_refs'] = dict(supports)
            del row['outcomes']
        except (ValueError, TypeError, KeyError) as exc:
            errors[part['part_id']] = {'code': getattr(exc, 'code', 'audit_return_schema'), 'reason': str(exc)}
    if errors:
        request = dict(request, _review_preparation_errors=errors)
    if corrections:
        request = dict(request, _review_corrections=corrections)
    return request, document
