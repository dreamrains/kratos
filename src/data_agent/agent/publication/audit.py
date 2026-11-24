"""One bounded semantic request; it cannot change the host manifest."""
import data_agent.agent.publication.review_contract as _owned_review_contract
import data_agent.agent.publication.review_sources as _owned_review_sources
from copy import deepcopy
from dataclasses import dataclass
from functools import cached_property

from data_agent.agent.publication.contracts import ContractError, digest, encode, fields, strict_loads, text

# Host-owned runtime version, never negotiated from a model response. Older
# captured tuples can be evaluated statelessly for read-only diagnosis; their
# digest cannot bind the current publisher's request.
# The strict UTF-8 response decoder already bounds the entire document. A
# display summary is not an additional validity condition on a legal verdict.
def source_gap_products(requirement):
    """Closed intent bounds missing-proof references, without creating needs."""
    context=requirement.get('gap_context',{})
    if context.get('code')!='source_trust_unavailable':return []
    products=context.get('products',[])
    confirmed=requirement.get('necessary_scope')
    if not confirmed:return products
    from data_agent.agent.publication.source_scope import _scope_subset
    return [product for product in products if any(
        _scope_subset(product['scope'],result['scope']) is not None
        for result in confirmed['results'])]


@dataclass(frozen=True)
class AuditSubmission:
    """Host-bound return value of the original single semantic request."""
    request_digest: str
    arguments: str

    @cached_property
    def decisions(self):
        value = strict_loads(self.arguments, max_bytes=_owned_review_contract.MAX_AUDIT_BYTES)
        fields(value, _owned_review_contract.RETURN_FIELDS)
        if value['command'] != _owned_review_contract.AUDIT_CHANNEL:
            raise ContractError('invalid_fields', '审核命令不符合预先声明。')
        if not isinstance(value['decisions'], dict):
            raise ContractError('audit_decisions', '审核须按本次宿主槽位分别返回裁决。')
        return value['decisions']


@dataclass(frozen=True, eq=False)
class ReviewFrame:
    request_digest: str
    purpose: str = 'publication_review'


def review_frame(request):
    if request.get('schema') != _owned_review_contract.AUDIT_REQUEST_SCHEMA:
        raise ContractError('audit_request_version', '当前审核帧不接受历史请求。')
    return ReviewFrame(digest(encode(request)))


def admit_review(request, response, *, expected_frame=None):
    from data_agent.agent.publication.review_contract import PROTOCOL
    if request.get('wire_protocol') != PROTOCOL:
        raise ContractError('audit_request_version', '正式审核仅接收当前段裁决请求。')
    frame = expected_frame
    if request.get('schema') != _owned_review_contract.AUDIT_REQUEST_SCHEMA:
        raise ContractError('audit_request_version', '当前审核入口不接受历史请求版本。')
    if (type(frame) is not ReviewFrame or frame.purpose != 'publication_review'
            or frame.request_digest != digest(encode(request))
            or getattr(response, 'request_frame', None) is not frame
            or getattr(response, 'request_purpose', None) != 'publication_review'):
        raise ContractError('audit_identity', '审核响应未绑定本次实际宿主请求帧。')
    if getattr(response, 'tool_calls', []) or getattr(response, 'finish_reason', 'stop') != 'stop':
        raise ContractError('typed_audit_required', '本次审核只接受预先声明的JSON命令对象。')
    submission = AuditSubmission(frame.request_digest, getattr(response, 'text', None))
    submission.decisions
    return submission


def review_parts(request, auditor):
    """Admit verdicts on this turn's segments, then settle the original duties."""
    from data_agent.agent.publication.review_contract import PROTOCOL
    from data_agent.agent.publication.live_review import prepare_decision, settle_reviewed_duties

    parts = {part['part_id']: part for part in request['parts']}
    fallback = {pid: {'disposition': 'unassessed', 'reason': '开放片段审核不可用。'} for pid in parts}
    if auditor is None:
        return fallback, 'unavailable'
    try:
        if request.get('schema') != _owned_review_contract.AUDIT_REQUEST_SCHEMA or request.get('wire_protocol') != PROTOCOL:
            raise ContractError('audit_request_version', '正式审核仅接收当前段裁决请求。')
        if {p['part_id'] for p in request['parts'] if p['kind'] == 'request'} != {
                row['part_id'] for row in request.get('_request_units', ())}:
            raise ContractError('audit_request_units', '原问没有本次宿主固定的响应单元。')
        response = auditor(deepcopy(request))
        if not isinstance(response, AuditSubmission):
            raise ContractError('typed_audit_required', '审核返回不是本次通道的宿主绑定。')
        if response.request_digest != digest(encode(request)):
            raise ContractError('audit_identity', '审核快照或草案身份不一致。')
        decisions = response.decisions
    except Exception as exc:
        return {pid: _owned_review_contract._failed(row, exc, getattr(exc, 'path', [])) for pid, row in fallback.items()}, 'unavailable'

    result = dict(fallback)
    slots = _owned_review_contract.decision_slots(request)
    malformed = []
    intended = {}
    for slot, row in decisions.items():
        if slot not in slots or not isinstance(row, dict):
            malformed.append({'code': 'audit_part_ref', 'reason': '审核片段槽位或归属无效。',
                'path': ['decisions', slot], 'part_id': None, 'phase': 'audit', 'submitted_decision': deepcopy(row)})
            continue
        part = slots[slot]
        pid = part['part_id']
        intended[pid] = row.get('disposition')
        submitted = row
        try:
            row, corrected, evidence = prepare_decision(request, part, row)
            submitted = row
            result[pid] = _admit_segment(request, part, row, corrected, evidence)
            if corrected is not None:
                parts[pid] = corrected
        except (ValueError, TypeError, KeyError) as exc:
            result[pid] = _owned_review_contract._failed(fallback[pid], exc, ['decisions', slot] + getattr(exc, 'path', []))
            result[pid]['issue']['submitted_decision'] = deepcopy(submitted)
    for pid, part in parts.items():
        if part['kind'] not in {'style', 'constraint'} or result[pid]['disposition'] != 'accept':
            continue
        result[pid]['evidence_refs'] = [ref for ref in result[pid]['evidence_refs']
            if ref not in parts or (result[ref]['disposition'] == 'accept' and not result[ref].get('coverage_excluded'))]
        support = set(result[pid]['evidence_refs']) & set(part.get('support_refs', []))
        if not support:
            result[pid] = _owned_review_contract._failed(fallback[pid], ContractError('audit_support', '整体约束缺少实际保留的正文或产品。'), ['decisions', pid])
    result.update(settle_reviewed_duties(request, result, parts, intended, malformed))
    if malformed and result:
        result[next(iter(result))]['issues'] = malformed
    # The typed response arrived; local proof/compilation rejection is an
    # incomplete review, not an unavailable transport. It never grants accept.
    complete = not malformed and all(row['disposition'] != 'unassessed' and 'issue' not in row
                                     for row in result.values())
    return result, 'reviewed' if complete else 'incomplete'


def _admit_segment(request, part, row, corrected, evidence):
    from data_agent.agent.publication.live_review import scoped_literal_evidence, unmeasured_knowledge_candidate

    decision = {'disposition': row['disposition'], 'reason': text(row['reason'], limit=_owned_review_contract.MAX_REASON_CHARS),
                'evidence_refs': row['evidence_refs']}
    if row.get('coverage_excluded'):
        decision['coverage_excluded'] = True
    if part['kind'] == 'text':
        retained = corrected if corrected is not None else part
        bindings, roles, pending = evidence or scoped_literal_evidence(request, retained)
        if (corrected is None and decision['disposition'] == 'accept' and not decision.get('coverage_excluded')
                and pending and not unmeasured_knowledge_candidate(request, part)):
            raise ContractError('audit_numeric_coverage', '开放段含未绑定数量，请按本段已核事实纠偏。')
        _text_trace(request, retained, decision, bindings, roles)
        if row.get('segment_sources_only') is True:
            decision['segment_sources_only'] = True
        if corrected is not None:
            decision['correction'] = {'text': corrected['text'], 'original_sha256': digest(part['text']),
                'source': deepcopy(part.get('text_origin') or {'part_id': part['part_id'], 'start': 0, 'end': len(part['text'])})}
    elif part['kind'] == 'hypothesis':
        _hypothesis_trace(part, row, decision)
    if part['kind'] != 'text' and not set(decision['evidence_refs']).issubset(_owned_review_sources.review_evidence_refs(request, part)):
        raise ContractError('audit_evidence', '审核引用了当前片段以外的证据。')
    return decision


def _text_trace(request, part, decision, bindings, roles):
    from data_agent.agent.publication.review_sources import mechanical_source_refs

    proofs = [dict(deepcopy(b), status='host_bound') for b in bindings]
    proofs.extend(dict(deepcopy(r), status='literal_bound', authority=r['proof']['authority']) for r in roles)
    evidence = decision['evidence_refs']
    mechanical = mechanical_source_refs(bindings) if decision['disposition'] == 'accept' else {
        'claims': [], 'requirements': [], 'rules': [], 'products': []}
    combined = list(dict.fromkeys(evidence + mechanical['claims'] + mechanical['requirements']))
    if not set(combined).issubset(_owned_review_sources.review_evidence_refs(request, part)):
        raise ContractError('audit_evidence', '机械来源不属于当前片段。')
    status = 'semantic_only' if not proofs else 'bound_checks' if decision['disposition'] == 'accept' else 'unassessed'
    decision.update(host_bindings=bindings, semantic_sources=evidence, mechanical_sources=mechanical,
                    professional_proofs=proofs, evidence_refs=combined, professional_status=status)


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
