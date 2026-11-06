"""One bounded semantic request; it cannot change the host manifest."""
from copy import deepcopy
from dataclasses import dataclass

from .contracts import ContractError, digest, encode, fields, strict_loads, text

AUDIT_SCHEMA = "publication_audit.v12"
# Host-owned runtime version, never negotiated from a model response. Older
# captured tuples can be evaluated statelessly for read-only diagnosis; their
# digest cannot bind the current publisher's request.
AUDIT_REQUEST_SCHEMA = "publication_audit_request.v12"
MAX_AUDIT_BYTES = 64_000  # Response parser bound; request capacity is enforced by LLMClient.
MAX_REASON_CHARS = 500
AUDIT_CHANNEL = 'submit_review'
AGGREGATE_KINDS = frozenset({'request', 'style', 'constraint'})
def source_gap_products(requirement):
    """Closed intent bounds missing-proof references, without creating needs."""
    context=requirement.get('gap_context',{})
    if context.get('code')!='source_trust_unavailable':return []
    products=context.get('products',[])
    confirmed=requirement.get('necessary_scope')
    if not confirmed:return products
    from .requirements import _scope_subset
    return [product for product in products if any(
        _scope_subset(product['scope'],result['scope']) is not None
        for result in confirmed['results'])]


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


@dataclass(frozen=True)
class AuditSubmission:
    """Host-bound return value of the original single semantic request."""
    request_digest: str
    arguments: str


def coverage_slots(request):
    """Fixed structural slots bound before dispatch, never guessed from a return."""
    requests=[p for p in request['parts'] if p.get('kind')=='request']
    return {('request' if len(requests)==1 else 'request_'+str(i)):p
        for i,p in enumerate(requests)}


def decision_slots(request):
    if '_review_decisions' in request:return request['_review_decisions']
    return {'part_'+str(i):p for i,p in enumerate(request['parts']) if p.get('kind')!='request'}


def reference_slots(request):
    """A request-local dictionary; persisted proofs retain their exact identities."""
    if '_review_references' in request:return request['_review_references']
    identities = list(dict.fromkeys(ref for p in request['parts']
        for ref in review_evidence_refs(request, p)))
    return {'e'+str(i):ref for i,ref in enumerate(identities)}


def obligation_check_schema(part):
    schema = {'type': 'array', 'maxItems': 128, 'items': {
        'type': 'object', 'additionalProperties': False,
        'required': ['source', 'kind', 'outcome', 'support_refs', 'reason'],
        'properties': {
            'source': {'type': 'object', 'additionalProperties': False,
                'required': ['start', 'end'], 'properties': {
                    'start': {'type': 'integer', 'minimum': 0, 'maximum': len(part['text'])},
                    'end': {'type': 'integer', 'minimum': 1, 'maximum': len(part['text'])}}},
            'kind': {'enum': ['result', 'operation', 'explanation', 'presentation'],
                'description': '按原义务与既有动作/效果合同选类，不按动词、工具名或现有effects有无分类。result=数据计算/比较/检验结果，须实际发表已核产品；operation=原本要求的实际动作/效果，可含只读动作，缺当前同义务effect仍不满足，不得改类绕过；explanation=定义/方法/解释/条件建议/边界；presentation=呈现要求。内部读源/可选保存不增原义务，模型手算不自授checked。'},
            'outcome': {'enum': ['satisfied', 'legitimate_unknown', 'missing']},
            'support_refs': {'type': 'array', 'maxItems': 128, 'uniqueItems': True,
                             'items': {'type': 'string', 'enum': part.get('support_refs', [])}},
            'reason': {'type': 'string', 'minLength': 1, 'maxLength': MAX_REASON_CHARS}}}}
    anchors = part.get('retained_obligations', [])
    if anchors:
        schema['minItems'] = schema['maxItems'] = len(anchors)
        schema['items']['allOf'] = [{'oneOf': [
            {'properties':{'source':{'const':anchor['source']},'kind':{'const':anchor['kind']}}}
            for anchor in anchors]}]
    return schema


def require_obligation_checks(request, part, decision, parts, decisions):
    from jsonschema import Draft7Validator
    checks = decision['obligation_checks']
    anchors = part.get('retained_obligations', [])
    if anchors:
        # A style audit checks the retained old task, not a new denominator.
        # Outcome and current support still pass all original checks below.
        expected = [encode(anchor) for anchor in anchors]
        actual = [encode({k:check[k] for k in ('source','kind')}) for check in checks]
        if len(actual) != len(expected) or sorted(actual) != sorted(expected):
            raise ContractError('audit_obligation_origin','纯改写不能重分类、遗漏或增添原接受对象的必要义务。')
    errors = list(Draft7Validator(obligation_check_schema(part)).iter_errors(checks))
    if errors:
        raise ContractError('audit_obligations', '原义务核对的原文、范围或引用不符合本次合同。')
    if decision['disposition'] != 'accept':
        return
    if not checks:
        raise ContractError('audit_obligations', '原请求覆盖缺少原义务核对。')
    remaining = part.get('unsettled_ranges', [])
    if remaining:
        # A successful check for one span cannot hide an untouched duty.
        intervals = sorted((row['source']['start'], row['source']['end']) for row in checks)
        for span in remaining:
            start, end = span['source']['start'], span['source']['end']
            cursor = start
            for a, b in intervals:
                if start <= a <= cursor and cursor < b <= end:
                    cursor = b
            if cursor != end:
                raise ContractError('audit_obligation_missing', '原请求仍有未核定的剩余原文区间。')
            if span.get('kind') == 'explanation':
                scoped = [row for row in checks if start <= row['source']['start']
                          < row['source']['end'] <= end]
                if any(row['kind'] != 'explanation' for row in scoped):
                    raise ContractError('audit_obligation_origin', '原解释或建议不能重分类为计算或执行。')
                accepted_purposes = {parts[ref].get('purpose') for row in scoped
                                     for ref in row['support_refs'] if ref in parts
                                     and decisions[ref]['disposition'] == 'accept'}
                if not set(span.get('purposes', ())) <= accepted_purposes:
                    raise ContractError('audit_obligation_support', '原解释或建议缺少实际保留的对应正文。')
    for check in checks:
        if check['source']['start'] >= check['source']['end']:
            raise ContractError('audit_obligation_source', '原义务必须定位非空原文区间。')
        if 'unsettled_ranges' in part and not any(
                span['source']['start'] <= check['source']['start'] < check['source']['end'] <= span['source']['end']
                for span in part['unsettled_ranges']):
            raise ContractError('audit_obligation_source', '语义审核只能核本次未决原文，不重判宿主已核交付。')
        support = check['support_refs']
        if check['outcome'] == 'missing' or not support:
            raise ContractError('audit_obligation_missing', '原必要义务仍有缺失或没有保留交付支持。')
        if any(ref in parts and (parts[ref]['kind'] not in {'text', 'hypothesis'}
                or decisions[ref]['disposition'] != 'accept') for ref in support):
            raise ContractError('audit_obligation_support', '原义务引用了被拒或未核内容。')
        inline_products = set()
        if request.get('schema') == AUDIT_REQUEST_SCHEMA:
            from .answer_references import validate_host_bindings, selected_inline_claim_refs
            for ref in support:
                if ref in parts and parts[ref]['kind'] == 'text' and decisions[ref]['disposition'] == 'accept':
                    retained = dict(parts[ref], host_bindings=decisions[ref].get('host_bindings', []))
                    inline_products.update(selected_inline_claim_refs(validate_host_bindings(request, retained)))
            if not inline_products.issubset(set(review_evidence_refs(request, part))):
                raise ContractError('audit_obligation_support', '正文引用的完整产品不属于该原义务允许范围。')
        supported_products = [c for c in request['claims'] if c['id'] in set(support) | inline_products]
        from .contracts import claim_is_result_product
        owners = [r for r in request['requirements'] if r['id'] in part['requirement_ids']]
        products = [c for c in supported_products if any(claim_is_result_product(c, r) for r in owners)]
        unavailable = {product['id'] for requirement in request.get('requirements', [])
            if requirement['id'] in part['requirement_ids']
            for product in requirement.get('gap_context',{}).get('products',[])}
        if check['kind']=='result' and check['outcome']=='satisfied' and unavailable.intersection(set(support) | inline_products):
            raise ContractError('audit_obligation_result', '必要结果引用了不可核来源产品；辅助成功不能代替缺失证明。')
        hypothesis_results = [parts[ref] for ref in support if ref in parts and parts[ref]['kind']=='hypothesis']
        if check['kind']=='result' and check['outcome']=='satisfied':
            for hypothesis in hypothesis_results:
                relation = decisions[hypothesis['part_id']]
                evidence = set(relation['evidence_refs']) & set(hypothesis['claim_refs'])
                measurements = [c for c in request['claims'] if c['id'] in evidence]
                if (relation.get('relation') not in {'supported','refuted'} or not measurements
                        or any(c.get('target',{}).get('completion_gap') or c.get('value') is None for c in measurements)):
                    raise ContractError('audit_obligation_result', '必要关系结果仍未决、无当前测量或引用了未完成方法；辅助事实不能提升其证明等级。')
        if check['kind'] == 'result' and check['outcome'] == 'satisfied' and not (
                products or hypothesis_results or any(artifact['id'] in support
                    for artifact in request.get('answer_context', {}).get('artifacts', []))):
            raise ContractError('audit_obligation_result', '必要结果须有实际发表的已核产品；解释或业务登记不代替计算结果。')
        if check['kind'] == 'result' and check['outcome'] == 'satisfied' and (any(
                c.get('target', {}).get('completion_gap') or c.get('value') is None for c in supported_products)
                or any(a['id'] in support and a.get('target',{}).get('completion_gap')
                    for a in request.get('answer_context',{}).get('artifacts',[]))):
            raise ContractError('audit_obligation_result', '必要结果支持引用含未完成产品，其他辅助事实不能提升其证明等级。')
        effects = [effect for effect in request.get('answer_context',{}).get('effects',[])
                   if effect['id'] in support]
        if check['kind']=='operation' and check['outcome']=='satisfied' and (
                not effects or any(effect.get('completion_gap') for effect in effects)):
            raise ContractError('audit_obligation_operation', '必要操作须有当前已核完整效果；辅助成功不能提升同集合中的未完成效果，说明或建议不代替执行。')
        if check['outcome'] == 'legitimate_unknown' and check['kind'] == 'operation':
            raise ContractError('audit_obligation_missing', '未知说明不能代替必要操作效果。')


@dataclass(frozen=True, eq=False)
class ReviewFrame:
    request_digest: str
    purpose: str = 'publication_review'


def review_frame(request):
    if request.get('schema') != AUDIT_REQUEST_SCHEMA:
        raise ContractError('audit_request_version', '当前审核帧不接受历史请求。')
    return ReviewFrame(digest(encode(request)))


request_frame = review_frame


def admit_review(request, response, *, expected_frame=None):
    from .live_review import PROTOCOL
    if request.get('wire_protocol') != PROTOCOL:
        raise ContractError('audit_request_version', '正式审核仅接收当前段裁决请求。')
    return _bind_review_return(request, response, expected_frame, {'command', 'decisions'})


def _bind_review_return(request, response, frame, envelope_fields):
    if request.get('schema') != AUDIT_REQUEST_SCHEMA:
        raise ContractError('audit_request_version', '当前审核入口不接受历史请求版本。')
    if (type(frame) is not ReviewFrame or frame.purpose != 'publication_review'
            or frame.request_digest != digest(encode(request))
            or getattr(response, 'request_frame', None) is not frame
            or getattr(response, 'request_purpose', None) != 'publication_review'):
        raise ContractError('audit_identity', '审核响应未绑定本次实际宿主请求帧。')
    if getattr(response, 'tool_calls', []) or getattr(response, 'finish_reason', 'stop') != 'stop':
        raise ContractError('typed_audit_required', '本次审核只接受预先声明的JSON命令对象。')
    raw = getattr(response, 'text', None)
    value = strict_loads(raw, max_bytes=MAX_AUDIT_BYTES)
    fields(value, envelope_fields)
    if value['command'] != AUDIT_CHANNEL:
        raise ContractError('invalid_fields', '审核命令不符合预先声明。')
    return AuditSubmission(frame.request_digest, raw)


def _resolve_references(value, slots):
    if not isinstance(value,dict) or len(value)>128 or any(k not in slots or v is not True for k,v in value.items()):
        raise ContractError('audit_evidence', '审核证据须选择本次宿主字典中的集合槽位。')
    return [slots[k] for k in value]


def review_parts(request, auditor):
    """Admit verdicts on this turn's segments, then settle the original duties."""
    from .live_review import PROTOCOL, prepare_decisions, settle_reviewed_duties

    parts = {part['part_id']: part for part in request['parts']}
    fallback = {pid: {'disposition': 'unassessed', 'reason': '开放片段审核不可用。'} for pid in parts}
    if auditor is None:
        return fallback, 'unavailable'
    try:
        if request.get('schema') != AUDIT_REQUEST_SCHEMA or request.get('wire_protocol') != PROTOCOL:
            raise ContractError('audit_request_version', '正式审核仅接收当前段裁决请求。')
        response = auditor(deepcopy(request))
        if not isinstance(response, AuditSubmission):
            raise ContractError('typed_audit_required', '审核返回不是本次通道的宿主绑定。')
        if response.request_digest != digest(encode(request)):
            raise ContractError('audit_identity', '审核快照或草案身份不一致。')
        document = strict_loads(response.arguments, max_bytes=MAX_AUDIT_BYTES)
        fields(document, {'command', 'decisions'})
        if document['command'] != AUDIT_CHANNEL:
            raise ContractError('audit_identity', '返回的命令不是本次审核。')
        request, decisions = prepare_decisions(request, document)
    except Exception as exc:
        return {pid: _failed(row, exc, getattr(exc, 'path', [])) for pid, row in fallback.items()}, 'unavailable'

    parts = {part['part_id']: part for part in request['parts']}
    result, seen = dict(fallback), set()
    slots = decision_slots(request)
    malformed = []
    for slot, row in decisions.items():
        if slot not in slots or not isinstance(row, dict):
            malformed.append({'code': 'audit_part_ref', 'reason': '审核片段槽位或归属无效。',
                'path': ['decisions', slot], 'part_id': None, 'phase': 'audit', 'submitted_decision': deepcopy(row)})
            continue
        part = slots[slot]
        pid = part['part_id']
        try:
            if pid in request.get('_review_preparation_errors', {}):
                error = request['_review_preparation_errors'][pid]
                raise ContractError(error['code'], error['reason'])
            result[pid] = _admit_segment(request, part, row)
            corrected = request.get('_review_corrections', {}).get(pid)
            if corrected is not None:
                parts[pid] = corrected
            seen.add(pid)
        except (ValueError, TypeError, KeyError) as exc:
            result[pid] = _failed(fallback[pid], exc, ['decisions', slot] + getattr(exc, 'path', []))
            result[pid]['issue']['submitted_decision'] = deepcopy(row)
    for pid, part in parts.items():
        if part['kind'] not in {'style', 'constraint'} or result[pid]['disposition'] != 'accept':
            continue
        support = set(result[pid]['evidence_refs']) & set(part.get('support_refs', []))
        if not support or any(ref in parts and result[ref]['disposition'] != 'accept' for ref in support):
            result[pid] = _failed(fallback[pid], ContractError('audit_support', '整体约束缺少实际保留的正文或产品。'), ['decisions', pid])
            seen.discard(pid)
    settled = settle_reviewed_duties(request, result, parts)
    result.update(settled)
    seen.update(pid for pid, row in settled.items() if 'issue' not in row)
    if malformed and result:
        result[next(iter(result))]['issues'] = malformed
    return result, ('reviewed' if len(seen) == len(parts) and not malformed else 'incomplete' if seen else 'unavailable')


def _admit_segment(request, part, row):
    from .review_contract import literal_evidence

    decision = {'disposition': row['disposition'], 'reason': text(row['reason'], limit=MAX_REASON_CHARS),
                'evidence_refs': row['evidence_refs']}
    if row.get('coverage_excluded'):
        decision['coverage_excluded'] = True
    if part['kind'] == 'text':
        corrected = request.get('_review_corrections', {}).get(part['part_id'])
        retained = corrected if corrected is not None else part
        bindings, roles = literal_evidence(request, retained)
        _text_trace(request, retained, decision, bindings, roles, [])
        if corrected is not None:
            decision['correction'] = {'text': corrected['text'], 'original_sha256': digest(part['text']),
                'source': deepcopy(part.get('text_origin') or {'part_id': part['part_id'], 'start': 0, 'end': len(part['text'])})}
    elif part['kind'] == 'hypothesis':
        _hypothesis_trace(part, row, decision)
    if not set(decision['evidence_refs']).issubset(review_evidence_refs(request, part)):
        raise ContractError('audit_evidence', '审核引用了当前片段以外的证据。')
    return decision


def _text_trace(request, part, decision, bindings, roles, proofs, quantities=()):
    from .answer_references import validate_host_bindings
    from .review_sources import mechanical_source_refs

    proofs.extend(dict(deepcopy(b), status='host_bound') for b in bindings)
    proofs.extend(dict(deepcopy(r), status='literal_bound', authority=r['proof']['authority']) for r in roles)
    proofs.extend(quantities)
    if quantities:
        bindings.extend(deepcopy(p['binding']) for p in quantities if p['role'] != 'rule')
        bindings.sort(key=lambda b: b['source']['start'])
        bindings = validate_host_bindings(request, dict(part, host_bindings=bindings))
    evidence = decision['evidence_refs']
    mechanical = mechanical_source_refs(request, part, proofs, bindings) if decision['disposition'] == 'accept' else {
        'claims': [], 'requirements': [], 'rules': []}
    combined = list(dict.fromkeys(evidence + mechanical['claims'] + mechanical['requirements']))
    if not set(combined).issubset(review_evidence_refs(request, part)):
        raise ContractError('audit_evidence', '机械来源不属于当前片段。')
    decision.update(host_bindings=bindings, semantic_sources=evidence, mechanical_sources=mechanical,
                    professional_proofs=proofs, evidence_refs=combined,
                    professional_status=_proof_status(proofs, decision['disposition']))


def _proof_status(proofs, disposition):
    if all(p['status'] == 'semantic_only' for p in proofs):
        return 'semantic_only'
    return 'bound_checks' if disposition == 'accept' else 'unassessed'


def _hypothesis_trace(part, row, decision):
    relation, limits = row['relation'], row['limitations']
    if relation not in {'supported', 'refuted', 'contested', 'unresolved'}:
        raise ContractError('audit_hypothesis_relation', '未知候选关系。')
    if not isinstance(limits, list) or len(limits) > 32:
        raise ContractError('audit_hypothesis_limits', '候选方法限制必须有界。')
    for limit in limits:
        text(limit, limit=2000)
    if row['disposition'] == 'accept' and relation != 'unresolved' and not set(decision['evidence_refs']).intersection(part['claim_refs']):
        raise ContractError('audit_hypothesis_evidence', '候选关系缺少实际当前测量。')
    decision.update(relation=relation, limitations=deepcopy(limits))


def _failed(fallback, exc, path):
    code = getattr(exc, 'code', 'audit_transport')
    reason = str(exc) if isinstance(exc,ContractError) else '审核传输失败：'+type(exc).__name__
    return {**fallback, 'issue':{'code':code,'reason':reason,'path':path,'phase':'audit'}}
