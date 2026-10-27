"""One bounded semantic request; it cannot change the host manifest."""
from copy import deepcopy
from dataclasses import dataclass

from .contracts import ContractError, digest, encode, fields, refs, strict_loads, text

AUDIT_SCHEMA = "publication_audit.v5"
MAX_AUDIT_BYTES = 64_000  # Response parser bound; request capacity is enforced by LLMClient.
MAX_REASON_CHARS = 500
AUDIT_CHANNEL = 'submit_review'
AGGREGATE_KINDS = frozenset({'request', 'style', 'constraint'})
AUDIT_INSTRUCTIONS = (
    '审核数据相关开放片段与同一冻结答案，只通过唯一submit_review返回逐项accept/reject/unassessed，不改写事实或正文。'
    '先核完整原问题的知识、数据或混合义务及完成条件；意图、knowledge标签和当前没有产品均不证明原请求仅咨询。'
    '原问题只要求概念或方法说明时，核保留说明是否实际回答问题，不要求数据回执或强建业务；原要求的数据结果未取得仍missing。'
    'shared_user_requests是完整原请求；requirements保存原文与宿主已绑定必要交付，工具产品不能扩大原义务。'
    'request_root逐项给obligation_checks：定位原文source、result/operation/explanation/presentation、satisfied/legitimate_unknown/missing及实际support_refs；检查完整原问题，不能仅列已完成子集。'
    'legitimate_unknown只用于原要求报告边界或明确允许未知；要求取得的检验结果未取得仍missing，准确限制说明不代替结果。'
    'hypothesis核完整原statement及测量/证据/来源/方法局限，返回supported/refuted/contested/unresolved；弱changed或拟合方向不等价于任意命题，未审核用unassessed，不以登记或证据条数代替关系。'
    'claims及target/derivation给出实际值、单位、范围、方法和已做验证；answer_baselines是精确原接受答案。'
    '数值、来源、方法含义、真实执行及重要条件的明确错误应reject；合法观察、条件建议和待核假设允许。'
    '区分未执行某项验证与禁止普通使用：有限范围核对或同口径基线不表示业务核验已经通过。'
    '按全文判断开放语义和共享限制，不因措辞偏强、其他合理解释或可改进表达自动reject，可在accept的reason记录质量意见。'
    '建议标签不使错误事实或方法前提成立，也不表示动作已执行；观察、推断、因果和预测按实际方法支持判断。'
    '先决定content片段的保留；kind=request/style/constraint核的是按这些决定保留的正文与宿主实际交付对象，不能按含被拒段的草稿签完整。'
    '剔除可选内容后必需义务仍完整可以accept，唯一必要解释、行动或重要限制消失则不能accept。'
    '整体accept的evidence_refs须包含本项support_refs中的保留content或实际发表对象，不能只引用需求自身、背景目录或被拒/未核片段。'
    'style只核原绑定范围的受众改写与事实/限制/原文，不要求每段重复style；constraint核相应原约束，两者不是可发表段落。'
    'reason为1至500字符；evidence_refs只引用当前项提供的身份。宿主绑定快照，不回填摘要，不从散文返回裁决。'
)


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
    return {'part_'+str(i):p for i,p in enumerate(request['parts']) if p.get('kind')!='request'}


def reference_slots(request):
    """A request-local dictionary; persisted proofs retain their exact identities."""
    identities = list(dict.fromkeys(ref for p in request['parts']
        for ref in review_evidence_refs(request, p)))
    return {'e'+str(i):ref for i,ref in enumerate(identities)}


def review_view(request):
    view=deepcopy(request)
    view['reference_slots']=reference_slots(request)
    slots={p['part_id']:slot for slot,p in decision_slots(request).items()}
    for part in view['parts']:
        if part['part_id'] in slots:part['decision_slot']=slots[part['part_id']]
    return view


def reference_set_schema(request, allowed, *, required=False):
    return {'type':'object','additionalProperties':False,'maxProperties':128,
        'minProperties':1 if required else 0,
        'properties':{slot:{'const':True} for slot,ref in reference_slots(request).items() if ref in allowed}}


def audit_tool_definition(request):
    fragments, coverage = {}, {}
    slots={p['part_id']:slot for slot,p in coverage_slots(request).items()}
    fragments_by_id={p['part_id']:slot for slot,p in decision_slots(request).items()}
    for part in request['parts']:
        allowed = review_evidence_refs(request, part)
        variant={'type':'object', 'additionalProperties':False,
            'required':['disposition','reason','evidence_refs'], 'properties':{
                'disposition':{'enum':['accept','reject','unassessed']},
                'reason':{'type':'string','minLength':1,'maxLength':MAX_REASON_CHARS,'pattern':r'\S'},
                'evidence_refs':reference_set_schema(request, allowed, required=True)}}
        if part.get('kind') == 'request' and part.get('request_root'):
            variant['required'].append('obligation_checks')
            variant['properties']['obligation_checks'] = obligation_check_schema(part, request=request)
        if part.get('kind') == 'hypothesis':
            variant['required'] += ['relation', 'limitations']
            variant['properties'].update(relation={'enum': ['supported', 'refuted', 'contested', 'unresolved']},
                limitations={'type': 'array', 'maxItems': 32, 'items': {'type': 'string', 'minLength': 1, 'maxLength': 2000}})
        if part.get('kind') == 'request':
            variant['description']='对应输入parts中coverage_slot='+slots[part['part_id']]+'的原请求覆盖。'
            coverage[slots[part['part_id']]] = variant
        else:
            fragments[fragments_by_id[part['part_id']]] = variant
    return {'name':AUDIT_CHANNEL,
        'description':'提交原一次逐片段及保留正文覆盖裁决。整体accept须引用support_refs内保留的正文或实际发表事实；reason为1至500字符，不修改正文或事实。',
        'parameters':{'type':'object','additionalProperties':False,'required':['decisions','coverage'],
            'properties':{'coverage':{'type':'object','additionalProperties':False,
                'required':list(coverage),'properties':coverage},
                'decisions':{'type':'object','additionalProperties':False,
                    'required':list(fragments),'properties':fragments}}}}


def obligation_check_schema(part, *, request=None):
    return {'type': 'array', 'maxItems': 128, 'items': {
        'type': 'object', 'additionalProperties': False,
        'required': ['source', 'kind', 'outcome', 'support_refs', 'reason'],
        'properties': {
            'source': {'type': 'object', 'additionalProperties': False,
                'required': ['start', 'end'], 'properties': {
                    'start': {'type': 'integer', 'minimum': 0, 'maximum': len(part['text'])},
                    'end': {'type': 'integer', 'minimum': 1, 'maximum': len(part['text'])}}},
            'kind': {'enum': ['result', 'operation', 'explanation', 'presentation']},
            'outcome': {'enum': ['satisfied', 'legitimate_unknown', 'missing']},
            'support_refs': (reference_set_schema(request, part.get('support_refs', [])) if request is not None
                else {'type': 'array', 'maxItems': 128, 'uniqueItems': True,
                    'items': {'type': 'string', 'enum': part.get('support_refs', [])}}),
            'reason': {'type': 'string', 'minLength': 1, 'maxLength': MAX_REASON_CHARS}}}}


def require_obligation_checks(request, part, decision, parts, decisions):
    from jsonschema import Draft7Validator
    checks = decision['obligation_checks']
    errors = list(Draft7Validator(obligation_check_schema(part)).iter_errors(checks))
    if errors:
        raise ContractError('audit_obligations', '原义务核对的原文、范围或引用不符合本次合同。')
    if decision['disposition'] != 'accept':
        return
    if not checks:
        raise ContractError('audit_obligations', '原请求覆盖缺少原义务核对。')
    for check in checks:
        if check['source']['start'] >= check['source']['end']:
            raise ContractError('audit_obligation_source', '原义务必须定位非空原文区间。')
        support = check['support_refs']
        if check['outcome'] == 'missing' or not support:
            raise ContractError('audit_obligation_missing', '原必要义务仍有缺失或没有保留交付支持。')
        if any(ref in parts and (parts[ref]['kind'] not in {'text', 'hypothesis'}
                or decisions[ref]['disposition'] != 'accept') for ref in support):
            raise ContractError('audit_obligation_support', '原义务引用了被拒或未核内容。')
        products = [c for c in request['claims'] if c['id'] in support]
        unavailable = {product['id'] for requirement in request.get('requirements', [])
            if requirement['id'] in part['requirement_ids']
            for product in requirement.get('gap_context',{}).get('products',[])}
        if check['kind']=='result' and check['outcome']=='satisfied' and unavailable.intersection(support):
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
                c.get('target', {}).get('completion_gap') or c.get('value') is None for c in products)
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


def admit_review(request, response):
    """Bind only this request's one typed return; no text extraction or repair."""
    calls = getattr(response, 'tool_calls', [])
    if len(calls) != 1 or calls[0].name != AUDIT_CHANNEL:
        raise ContractError('typed_audit_required', '审核须由唯一submit_review通道返回。')
    call = calls[0]
    raw = call.raw_arguments if call.raw_arguments is not None else encode(call.arguments)
    value = strict_loads(raw, max_bytes=MAX_AUDIT_BYTES)
    if value != call.arguments:
        raise ContractError('audit_arguments', '审核原始参数与实际返回不一致。')
    fields(value, {'decisions','coverage'})
    return AuditSubmission(digest(encode(request)), raw)


def _resolve_references(value, slots):
    if not isinstance(value,dict) or len(value)>128 or any(k not in slots or v is not True for k,v in value.items()):
        raise ContractError('audit_evidence', '审核证据须选择本次宿主字典中的集合槽位。')
    return [slots[k] for k in value]


def _audit_document(response):
    """Read historical envelopes only; the executable path never calls this."""
    if not isinstance(response, str):
        return strict_loads(encode(response), max_bytes=MAX_AUDIT_BYTES)
    if len(response.encode("utf-8")) > MAX_AUDIT_BYTES:
        raise ContractError("protocol_size", "审核响应超过大小上限。")
    # Only the complete, single JSON fence is a transport envelope. Never
    # extract a JSON-looking substring from prose or repair its contents.
    raw = response.strip()
    opener = "```json\r\n" if raw.startswith("```json\r\n") else "```json\n"
    if raw.startswith(opener) and raw.endswith("\n```"):
        raw = raw[len(opener):-len("\n```")]
    return strict_loads(raw, max_bytes=MAX_AUDIT_BYTES)


def review_parts(request, auditor):
    fallback = {part["part_id"]:{"disposition":"unassessed","reason":"开放片段审核不可用。"}
                for part in request["parts"]}
    if auditor is None:
        return fallback, "unavailable"
    try:
        response = auditor(deepcopy(request))
        if not isinstance(response, AuditSubmission):
            raise ContractError('typed_audit_required', '审核返回不是本次typed通道的宿主绑定。')
        if response.request_digest != digest(encode(request)):
            raise ContractError("audit_identity", "审核快照或草案身份不一致。")
        response = strict_loads(response.arguments, max_bytes=MAX_AUDIT_BYTES)
        fields(response, {'decisions','coverage'})
        parts = {part["part_id"]:part for part in request["parts"]}
        decisions = response["decisions"]
        coverage = response['coverage']
        if not isinstance(coverage,dict):
            raise ContractError('audit_coverage','请求覆盖须按宿主目录固定槽位返回。')
        if not isinstance(decisions,dict) or len(decisions)>len(parts):
            raise ContractError("audit_decisions", "审核 decision 数量无效。")
        result, seen, invalid = dict(fallback), set(), set()
        malformed = False
        unlocated = []
        rows = []
        fragments=decision_slots(request)
        for slot,row in decisions.items():
            if slot not in fragments or not isinstance(row,dict) or 'part_id' in row:
                malformed=True
                unlocated.append({'code':'audit_part_ref','reason':'审核片段槽位或归属无效。',
                    'path':['decisions',slot],'part_id':None,'phase':'audit','submitted_decision':deepcopy(row)})
                continue
            rows.append((dict(row,part_id=fragments[slot]['part_id']),False))
        references=reference_slots(request)
        slots=coverage_slots(request)
        for slot, row in coverage.items():
            if slot not in slots or not isinstance(row,dict) or 'part_id' in row:
                malformed = True
                unlocated.append({'code':'audit_coverage_ref','reason':'请求覆盖槽位或归属无效。',
                    'path':['coverage',slot],'part_id':None,'phase':'audit','submitted_decision':deepcopy(row)})
                continue
            rows.append((dict(row,part_id=slots[slot]['part_id']), True))
        for index,(row,coverage_row) in enumerate(rows):
            pid = row.get("part_id") if isinstance(row,dict) else None
            if not isinstance(pid,str) or pid not in parts or (parts[pid].get('kind')=='request') != coverage_row:
                malformed = True
                unlocated.append({'code':'audit_part_ref','reason':'审核引用未知片段。',
                    'path':['decisions',index,'part_id'],'part_id':None,'phase':'audit','submitted_decision':deepcopy(row)})
                continue
            if pid in seen:
                invalid.add(pid)
                result[pid] = _failed(fallback[pid],ContractError('duplicate_audit_part','审核片段裁决重复。'),['decisions',index,'part_id'])
                continue
            seen.add(pid)
            try:
                part = parts[pid]
                fields(row,{"part_id","disposition","reason","evidence_refs"}
                    | ({'obligation_checks'} if part.get('request_root') else set())
                    | ({'relation', 'limitations'} if part.get('kind') == 'hypothesis' else set()))
                evidence_refs = _resolve_references(row["evidence_refs"], references)
                if not set(evidence_refs).issubset(set(review_evidence_refs(request, part))):
                    raise ContractError("audit_evidence", "审核引用了当前片段以外的证据。")
                if not isinstance(row["disposition"],str) or row["disposition"] not in {"accept","reject","unassessed"} or not evidence_refs:
                    raise ContractError("audit_disposition", "审核裁决缺少定位依据。")
                try:
                    reason = text(row["reason"],limit=MAX_REASON_CHARS)
                except ContractError as exc:
                    exc.path = ['reason']
                    raise
                if pid not in invalid:
                    result[pid] = {"disposition":row["disposition"],"reason":reason,
                                   "evidence_refs":evidence_refs}
                    if part.get('request_root'):
                        result[pid]['obligation_checks'] = deepcopy(row['obligation_checks'])
                        for check in result[pid]['obligation_checks']:
                            check['support_refs']=_resolve_references(check['support_refs'],references)
                    if part.get('kind') == 'hypothesis':
                        if row['relation'] not in {'supported', 'refuted', 'contested', 'unresolved'}:
                            raise ContractError('audit_hypothesis_relation', '未知候选关系。')
                        if not isinstance(row['limitations'], list) or len(row['limitations']) > 32:
                            raise ContractError('audit_hypothesis_limits', '候选方法限制必须有界。')
                        for limit in row['limitations']: text(limit, limit=2000)
                        if row['disposition'] == 'accept' and row['relation'] != 'unresolved' and not set(evidence_refs).intersection(part['claim_refs']):
                            raise ContractError('audit_hypothesis_evidence', '候选关系缺少该候选的实际当前测量。')
                        result[pid].update(relation=row['relation'], limitations=deepcopy(row['limitations']))
            except (ValueError,TypeError,KeyError) as exc:
                invalid.add(pid)
                result[pid] = _failed(fallback[pid],exc,['decisions',index]+getattr(exc,'path',[]))
                result[pid]['issue']['submitted_decision']=deepcopy(row)
        # Resolve after all content rows, so transport order does not affect
        # support. Aggregate rows cannot support one another or themselves.
        for pid, part in parts.items():
            decision = result[pid]
            if part.get('request_root') and 'obligation_checks' in decision:
                try:
                    require_obligation_checks(request, part, decision, parts, result)
                except (ValueError, TypeError, KeyError) as exc:
                    invalid.add(pid)
                    result[pid] = _failed(fallback[pid], exc, ['decisions', pid, 'obligation_checks'])
                    result[pid]['obligation_checks'] = deepcopy(decision['obligation_checks'])
                    continue
            if part.get('kind') not in AGGREGATE_KINDS or decision['disposition'] != 'accept':
                continue
            support = set(decision['evidence_refs']) & set(part.get('support_refs', []))
            if not support or any(ref in parts and
                    (parts[ref]['kind'] not in {'text', 'hypothesis'} or result[ref]['disposition'] != 'accept') for ref in support):
                invalid.add(pid)
                result[pid] = _failed(fallback[pid], ContractError('audit_support',
                    '整体覆盖没有有效的保留正文或实际发表对象支持。'), ['decisions', pid, 'evidence_refs'])
        valid = seen-invalid
        if unlocated and result:
            result[next(iter(result))]['issues']=unlocated
        return result, ("reviewed" if len(valid)==len(parts) and not malformed else "incomplete" if valid else "unavailable")
    except Exception as exc:
        return {pid:_failed(value,exc,getattr(exc,'path',[])) for pid,value in fallback.items()}, "unavailable"


def _failed(fallback, exc, path):
    code = getattr(exc, 'code', 'audit_transport')
    reason = str(exc) if isinstance(exc,ContractError) else '审核传输失败：'+type(exc).__name__
    return {**fallback, 'issue':{'code':code,'reason':reason,'path':path,'phase':'audit'}}
