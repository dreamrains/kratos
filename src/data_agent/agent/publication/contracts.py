"""Strict model draft and immutable host-owned publication snapshot."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
from typing import Any
from pathlib import PurePosixPath

from data_agent.session.artifact_paths import ARTIFACT_DIRS

SCHEMA = "answer_bindings.v4"
READABLE_SCHEMAS = frozenset({SCHEMA, "answer_bindings.v3", "answer_bindings.v2"})
PURPOSES = frozenset({"knowledge", "interpretation", "limitation", "conditional_action"})
GAP_STATUSES = frozenset({"not_computed", "evidence_insufficient", "needs_confirmation", "failed"})
MAX_DRAFT_BYTES = 128_000
METHOD_SCOPE_GUIDANCE = (
    '方法可计算性、统计推断前提和业务行动条件分别判断；'
    '一种方法或一个推断量退化/未知，不代表其他描述性计算不成立，也不能扩成全部方法禁用。'
    '未执行与不可计算不同；可计算不等于推断、因果或外推有效。'
    '建议的前提和停止条件须对应具体方法及用途，不能凭空取消合法计算。'
)


class ContractError(ValueError):
    def __init__(self, code: str, reason: str, *, path=(), recoverability="stop", fault_scope="turn", phase=None):
        super().__init__(reason)
        self.code = code
        self.path = list(path)
        self.recoverability = recoverability
        self.fault_scope = fault_scope
        self.phase = phase

    def as_tool_error(self, *, phase="execution"):
        return {"error": str(self), "error_type": self.code, "code": self.code,
                "path": self.path, "phase": self.phase or phase, "fault_scope": self.fault_scope,
                "recoverability": self.recoverability}


@dataclass(frozen=True)
class PreparedDraft:
    """Host admission result for the original local publisher; never model JSON.

    Contains the real submitted parts and their local issues. Snapshot ownership
    is checked again by the publisher, with no mutable side store or retry.
    """
    encoded: str
    snapshot_digest: str
    snapshot: 'HostSnapshot | None' = None
    product_admissions: dict | None = None
    product_owners: dict | None = None

    def as_dict(self):
        return strict_loads(self.encoded)


def encode(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    try:
        encoded.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ContractError("invalid_unicode", "协议包含无效 Unicode 文本。") from exc
    return encoded


def digest(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()


def source_gap_id(receipt_id, scope):
    """Identify an unavailable product proof, never a fact or an obligation."""
    return 'gap_' + digest(encode([receipt_id, scope])).removeprefix('sha256:')[:20]


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ContractError("duplicate_json_key", "协议包含重复字段。")
        obj[key] = value
    return obj


def strict_loads(raw: str, *, max_bytes: int = MAX_DRAFT_BYTES):
    if not isinstance(raw, str):
        raise ContractError("protocol_size", "协议必须为文本。")
    try:
        size = len(raw.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise ContractError("invalid_unicode", "协议包含无效 Unicode 文本。") from exc
    if size > max_bytes:
        raise ContractError("protocol_size", "协议不是文本或超过大小上限。")
    try:
        return json.loads(raw, object_pairs_hook=_pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite")))
    except (ValueError, RecursionError) as exc:
        if isinstance(exc, ContractError):
            raise
        raise ContractError("invalid_json", "无法解析结构化终局协议。") from exc


def fields(obj, required, optional=()):
    if not isinstance(obj, dict) or not set(required).issubset(obj) or set(obj) - set(required) - set(optional):
        raise ContractError("invalid_fields", "协议字段缺失或包含未经允许的字段。")


def text(value, *, limit=12_000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ContractError("invalid_text", "协议文本缺失或超过大小上限。")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ContractError("invalid_unicode", "协议包含无效 Unicode 文本。") from exc
    return value


def refs(value, *, limit=128):
    if not isinstance(value, list) or len(value) > limit:
        raise ContractError("invalid_refs", "引用必须是有界列表。")
    result = [text(item, limit=128) for item in value]
    if len(result) != len(set(result)):
        raise ContractError("duplicate_refs", "同一引用列表包含重复身份。")
    return result


def _unique(items):
    if not isinstance(items, list):
        raise ContractError("invalid_manifest", "宿主清单必须是列表。")
    ids = [text(item.get("id"), limit=128) for item in items if isinstance(item, dict)]
    if len(ids) != len(items) or len(ids) != len(set(ids)):
        raise ContractError("ambiguous_manifest", "宿主清单身份缺失或重复。")


def validate_product_subject(subject):
    """Bounded public selector; it grants neither source nor completion rights."""
    fields(subject, {'kind', 'dataset', 'parent', 'child', 'metrics', 'quantity', 'parameters'})
    if subject['kind'] not in {'child_self', 'parent_window'}:
        raise ContractError('product_subject', '产品对象视图类型未知。')
    for key in ('dataset', 'parent', 'child'):
        text(subject[key], limit=128)
    expected = subject['child'] if subject['kind'] == 'child_self' else subject['parent']
    if subject['parent'] == subject['child'] or subject['dataset'] != expected:
        raise ContractError('product_subject', '产品对象视图没有精确父子归属。')
    refs(subject['metrics'])
    if subject['quantity'] is not None:
        text(subject['quantity'], limit=128)
    parameters = subject['parameters']
    if not isinstance(parameters, dict) or len(encode(subject).encode('utf-8')) > 16_000:
        raise ContractError('product_subject', '产品对象视图参数超出有界合同。')
    units = {'source_unit_columns', 'formula_unit_columns'}
    ranges = {'start_date', 'end_date', 'filters'}
    allowed = units | (ranges if subject['kind'] == 'parent_window' else set())
    if set(parameters) - allowed or subject['kind'] == 'parent_window' and not ranges.issubset(parameters):
        raise ContractError('product_subject', '产品对象视图含未知或缺失的原参数。')
    if subject['kind'] == 'parent_window':
        from datetime import date
        for key in ('start_date', 'end_date'):
            value = text(parameters[key], limit=10)
            try:
                valid = len(value) == 10 and date.fromisoformat(value).isoformat() == value
            except ValueError:
                valid = False
            if not valid:
                raise ContractError('product_subject', '父窗口须保原闭区间日期字面值。')
        fields(parameters['filters'], {'date_column'})
        text(parameters['filters']['date_column'], limit=128)
        if parameters['start_date'] > parameters['end_date']:
            raise ContractError('product_subject', '父窗口起止日期顺序无效。')
    for key in units.intersection(parameters):
        mapping = parameters[key]
        if not isinstance(mapping, dict) or not 1 <= len(mapping) <= 32:
            raise ContractError('product_subject', '产品单位列映射超出原有界合同。')
        for metric, column in mapping.items():
            text(metric, limit=128)
            if key == 'formula_unit_columns':
                fields(column, {'numerator', 'denominator'})
                for item in column.values(): text(item, limit=128)
            else:
                text(column, limit=128)
    return subject


def retained_use_claims(claims, current_use_views):
    """Decode immutable host use selectors, never fresh facts or permissions.

    Values and proofs come from the one snapshot claim. Only its independently
    matched use's subject fields differ. Original native fresh fences still
    reread real sources/receipts after this pure decoding step.
    """
    if not isinstance(current_use_views, (list, tuple)) or len(current_use_views) > 2048:
        raise ContractError('current_use_view', '必要用途视图须为有界清单。')
    by_id = {claim['id']: claim for claim in claims}
    result, seen = [], set()
    from .native import validate_filter_source_scope, filter_claim_current_identities
    for use in current_use_views:
        fields(use, {'requirement_id', 'delivery_id', 'kind', 'ref', 'subject', 'scope',
                     'subject_data_identities', 'view_sha256'})
        for key in ('requirement_id', 'delivery_id', 'ref'):
            text(use[key], limit=128)
        identity = (use['requirement_id'], use['delivery_id'], use['kind'], use['ref'])
        if use['kind'] != 'claim' or identity in seen or use['ref'] not in by_id:
            raise ContractError('current_use_view', '必要用途产品引用缺失或重复。')
        seen.add(identity)
        subject = validate_product_subject(use['subject'])
        claim = deepcopy(by_id[use['ref']])
        proof = validate_filter_source_scope(claim)
        if (proof is None or subject['parent'] != proof['source_dataset']
                or subject['child'] != proof['child_dataset'] or not isinstance(use['scope'], dict)
                or not isinstance(use['subject_data_identities'], dict)):
            raise ContractError('current_use_view', '必要用途没有同一事实的原筛选证明。')
        fields(use['scope'], {'dataset', 'population', 'time_scope', 'grain'})
        claim['scope'] = deepcopy(use['scope'])
        claim['target'].update(dataset=subject['dataset'],
            subject_data_identities=deepcopy(use['subject_data_identities']))
        product = claim['target']['business_product']
        if product.get('metrics', []) != subject['metrics'] or product.get('quantity') != subject['quantity']:
            raise ContractError('current_use_view', '必要用途改变原产品指标或统计量。')
        product['parameters'] = deepcopy(subject['parameters'])
        # Structural identity validation is pure; accepting this selector never
        # substitutes for the full native source/raw-byte fence.
        filter_claim_current_identities(claim)
        if digest(encode(claim)) != use['view_sha256']:
            raise ContractError('current_use_view', '必要用途完整产品与冻结绑定不一致。')
        result.append(claim)
    return result


def validate_hypothesis_execution_context(part, claims, plan_id):
    """Check the host projection shape and its exact same-snapshot claim bases.

    Original plan authenticity remains the existing native plan loader's duty.
    """
    value = part.get('execution_context')
    if value is None:
        return
    from data_agent.agent.analysis_plan_contracts import MAX_EXECUTABLE_STEPS_PER_BATCH
    fields(value, {'current_plan', 'candidate_plan_id', 'executions', 'claim_bases'})
    if not isinstance(value['candidate_plan_id'], str):
        raise ContractError('hypothesis_execution_context', '原候选计划身份类型无效。')
    if value['candidate_plan_id']:
        text(value['candidate_plan_id'])
    current = value['current_plan']
    fields(current, {'id', 'plan_sha256', 'steps'})
    if current['id'] != plan_id:
        raise ContractError('hypothesis_execution_context', '当前计划投影不属于同一冻结快照。')
    text(current['id']);text(current['plan_sha256'])
    if (not isinstance(current['steps'], list)
            or len(current['steps']) > MAX_EXECUTABLE_STEPS_PER_BATCH):
        raise ContractError('hypothesis_execution_context', '当前步骤投影必须沿原计划上限。')
    _unique([{'id': step.get('step_id')} for step in current['steps'] if isinstance(step,dict)])
    for step in current['steps']:
        if not isinstance(step,dict) or not isinstance(step.get('step_id'),str):
            raise ContractError('hypothesis_execution_context', '当前整步骤投影结构无效。')
        text(step['step_id'])
    if not isinstance(value['executions'], list) or not isinstance(value['claim_bases'], list):
        raise ContractError('hypothesis_execution_context', '原执行及事实依据必须为实际清单。')
    # The basis rows are bounded by the existing candidate refs and original
    # host manifest. No new allowed references or invocation allowance is added.
    if len(value['claim_bases']) != len(part['claim_refs']):
        raise ContractError('hypothesis_execution_context', '执行投影没有逐项绑定当前候选测量。')
    _unique([{'id': row.get('claim_id')} for row in value['claim_bases'] if isinstance(row,dict)])
    executions = {}
    for row in value['executions']:
        fields(row, {'receipt_id','plan_id','plan_sha256','step','method','arguments','result_sha256','data_identities'})
        for key in ('receipt_id','plan_id','plan_sha256','method','result_sha256'):text(row[key])
        if row['receipt_id'] in executions or not isinstance(row['step'],dict):
            raise ContractError('hypothesis_execution_context', '原执行身份重复或缺整步骤。')
        if not isinstance(row['step'].get('step_id'),str) or not isinstance(row['arguments'],dict) or not isinstance(row['data_identities'],dict):
            raise ContractError('hypothesis_execution_context', '原执行方法或来源结构无效。')
        executions[row['receipt_id']] = row
    host = {claim['id']: claim for claim in claims}
    used = set()
    for row in value['claim_bases']:
        fields(row, {'claim_id','bases'})
        if row['claim_id'] not in part['claim_refs'] or row['claim_id'] not in host or not isinstance(row['bases'],list):
            raise ContractError('hypothesis_execution_context', '执行投影引用越出当前候选测量。')
        claim = host[row['claim_id']]
        expected = []
        for proof in claim['basis_refs']:
            original = executions.get(proof['receipt_id'])
            if (original is None or original['method'] != proof['tool_name']
                    or original['result_sha256'] != proof['result_sha256']
                    or original['data_identities'] != proof['data_identities']):
                raise ContractError('hypothesis_execution_context', '执行投影与同一原事实依据不一致。')
            used.add(proof['receipt_id'])
            expected.append(dict(receipt_id=proof['receipt_id'],result_path=proof['result_path']))
        if encode(row['bases']) != encode(expected):
            raise ContractError('hypothesis_execution_context', '执行投影改变了原事实读取路径。')
    if set(executions) != used:
        raise ContractError('hypothesis_execution_context', '执行投影不能夹带未引用的其他回执。')


@dataclass(frozen=True)
class HostSnapshot:
    _encoded: str

    @classmethod
    def freeze(cls, *, session_id, turn_id, history_revision, requirement_revision,
               mode, requirements, claims, artifacts, data_identities, plan_id="",
               uses_result_context=False, confirmation_refs=(), effects=None, hypotheses=(), current_use_views=(),
               current_use_requirements=None):
        if effects is None:effects=[]
        if not isinstance(current_use_views, (list, tuple)) or len(current_use_views) > 2048:
            raise ContractError('current_use_view', '必要用途视图须为有界清单。')
        text(session_id, limit=128)
        text(turn_id, limit=128)
        if mode not in {"consultation", "analysis", "result_followup"}:
            raise ContractError("invalid_mode", "未知宿主路由。")
        if any(type(n) is not int or n < 0 for n in (history_revision, requirement_revision)):
            raise ContractError("invalid_revision", "宿主 revision 必须为非负整数。")
        if type(uses_result_context) is not bool or not isinstance(data_identities, dict):
            raise ContractError("invalid_context", "宿主结果上下文或数据身份无效。")
        for items, limit in ((requirements,128),(claims,2048),(artifacts,128),(effects,128)):
            _unique(items)
            if len(items) > limit:
                raise ContractError("manifest_size", "宿主清单超过上限。")
        for req in requirements:
            fields(req, {"id","text","source_turn","claim_ids","open_purposes","artifact_ids","gap","withdrawn"}, {"context_claim_ids","product_claim_ids","product_artifact_ids","product_effect_ids","direct_product_refs","display_product_refs","effect_ids","source_request","pending_deliveries","gap_context","verified_limits","answer_constraint","answer_style","answer_baseline","business_answer_baselines","request_root","business_context","business_request","business_continuation","required_business_effects","necessary_scope","execution_boundary","inherited_answer","required_delivery_contracts","required_delivery_refs","prior_delivery","response_projection","uncovered_request_spans"})
            if 'uncovered_request_spans' in req:
                spans = req['uncovered_request_spans']
                if (not req.get('request_root') or not isinstance(spans, list)
                        or not 1 <= len(spans) <= 65 or any(
                            not isinstance(span, str) or not span.strip() or span not in req.get('source_request', '')
                            for span in spans)):
                    raise ContractError('public_gap', '未覆盖片段须属于完整原请求。')
            if 'prior_delivery' in req:
                prior = req['prior_delivery']
                fields(prior, {'answer_id', 'products'}, {'text_parts', 'outcome'})
                text(prior['answer_id'], limit=128)
                if 'outcome' in prior:
                    outcome = prior['outcome']
                    fields(outcome, {'status', 'reason'})
                    if outcome['status'] not in {'partial', 'answered'} or not isinstance(outcome['reason'], str):
                        raise ContractError('prior_delivery', '历史交付的原义务终态无效。')
                fields(prior['products'], {'claim', 'artifact', 'effect'})
                carried = set()
                for kind, rows in (('claim', claims), ('artifact', artifacts), ('effect', effects)):
                    items = set(refs(prior['products'][kind], limit=2048 if kind == 'claim' else 128))
                    if not items <= {item['id'] for item in rows}:
                        raise ContractError('prior_delivery', '已交付引用没有当前同一产品。')
                    carried.update(items)
                if (not req.get('request_root') or req['withdrawn'] or req.get('inherited_answer')
                        or not carried):
                    raise ContractError('prior_delivery', '已交付产品不属于同一有效原请求。')
                parts = prior.get('text_parts', [])
                if not isinstance(parts, list) or len(parts) > 256:
                    raise ContractError('prior_delivery', '旧实际文字须有界并绑定准确原答。')
                for part in parts:
                    if (part.get('kind') != 'text' or part.get('disposition') != 'accepted'
                            or part.get('semantic_reviewed') is not True or req['id'] not in part.get('requirement_ids', ())):
                        raise ContractError('prior_delivery', '旧文字不是同一原问的实际已审核交付。')
                    text(part.get('rendered_text'), limit=16000)
            required = req.get('required_delivery_contracts', [])
            if not isinstance(required, list) or len(required) > 32:
                raise ContractError('required_delivery_contracts', '原必要交付定义须为有界清单。')
            _unique(required)
            for delivery in required:
                fields(delivery, {'id','requirement_id','kind','label','scope'})
                from data_agent.agent.analysis_plan_contracts import DELIVERY_KINDS
                from .deliveries import OPEN_KINDS, validate_business_scope
                if delivery['requirement_id'] != req['id'] or delivery['kind'] not in DELIVERY_KINDS:
                    raise ContractError('required_delivery_contracts', '原必要交付定义不属于该原义务。')
                text(delivery['label'], limit=512)
                validate_business_scope(delivery['scope'], required=delivery['kind'] not in OPEN_KINDS,
                    measurement=delivery['kind']=='measurement', operation=delivery['kind']=='operation',
                    metadata=delivery['kind']=='table')
            required_refs = refs(req.get('required_delivery_refs', []), limit=32)
            if set(required_refs).intersection(delivery['id'] for delivery in required):
                raise ContractError('required_delivery_contracts', '原必要交付定义与跨义务引用不能重复。')
            if 'inherited_answer' in req:
                inherited = req['inherited_answer']
                fields(inherited, {'answer_ref','reply_id','business_requirement_id','requirement_id',
                    'source_turn','source_snapshot_digest','requirement_identity_sha256','outcome','support','products'})
                reference = inherited['answer_ref']
                fields(reference, {'answer_id','path','sha256','snapshot_digest','content_sha256'})
                for key in reference:
                    text(reference[key], limit=512)
                for key in ('reply_id','business_requirement_id','requirement_id','source_turn','source_snapshot_digest','requirement_identity_sha256'):
                    text(inherited[key], limit=128)
                outcome = inherited['outcome']
                fields(outcome, {'requirement_id','source_turn','status','reason'})
                if (req['withdrawn'] or req['gap'] or req.get('pending_deliveries')
                        or inherited['requirement_id'] != req['id'] or inherited['source_turn'] != req['source_turn']
                        or reference['snapshot_digest'] != inherited['source_snapshot_digest']
                        or inherited['requirement_identity_sha256'] != digest(encode(continuation_requirement_identity(req)))
                        or outcome != {'requirement_id':req['id'],'source_turn':req['source_turn'],'status':'answered','reason':''}
                        or req.get('business_context', {}).get('owner_id', inherited['business_requirement_id']) != inherited['business_requirement_id']):
                    raise ContractError('inherited_answer', '继承完成不属于该原义务或其原已完成对象。')
                support = inherited['support']
                if not isinstance(support, list) or not support or len(support) > 4096:
                    raise ContractError('inherited_answer', '继承须保留原接受对象的有界实际支持。')
                for row in support:
                    fields(row, {'part_id','kind','ref','start','end','rendered_sha256'}, {'obligation_checks'})
                    text(row['part_id'], limit=512)
                    if row['kind'] not in {'request','text','claim','artifact','effect','hypothesis','constraint','style'}:
                        raise ContractError('inherited_answer', '继承支持类型无效。')
                    if row['start'] is None:
                        if row['end'] is not None or row['rendered_sha256'] is not None:
                            raise ContractError('inherited_answer', '原未渲染支持不能伪造正文区间。')
                    elif (type(row['start']) is not int or type(row['end']) is not int
                            or not 0 <= row['start'] < row['end'] or not isinstance(row['rendered_sha256'], str)):
                        raise ContractError('inherited_answer', '原保留支持区间无效。')
                if req.get('request_root') and not any(row['kind']=='request' and row.get('obligation_checks') for row in support):
                    raise ContractError('inherited_answer', '原整问完成须有原一次审核的义务支持。')
                if not isinstance(inherited['products'], list) or len(inherited['products']) > 2304:
                    raise ContractError('inherited_answer', '继承产品证明须为有界原清单。')
                for product in inherited['products']:
                    fields(product, {'kind','ref','role','view_sha256'}, {'subject'})
                    if product['kind'] not in {'claim','artifact','effect'} or product['role'] not in {'rendered','support'}:
                        raise ContractError('inherited_answer', '继承产品角色无效。')
                    refs([product['ref']]); text(product['view_sha256'], limit=128)
                    if 'subject' in product:
                        if product['kind'] != 'claim':
                            raise ContractError('inherited_answer', '该继承产品类型没有筛选对象。')
                        validate_product_subject(product['subject'])
            if 'execution_boundary' in req:
                boundary = req['execution_boundary']
                fields(boundary, {'source_message_ref','status','error_code'})
                text(boundary['error_code'], limit=128)
                if (not req.get('request_root') or boundary['status'] != 'rejected'
                        or boundary['source_message_ref'] != req['source_turn']):
                    raise ContractError('execution_authorization_origin','执行边界不属于本规范原请求。')
            if 'response_projection' in req:
                from jsonschema import Draft7Validator
                from .presentation_scope import historical_response_projection_schema
                projection = req['response_projection']
                fields(projection, {'proposal', 'source_request_sha256', 'source_message_ref', 'data_identities'})
                if (not Draft7Validator(historical_response_projection_schema()).is_valid(projection['proposal'])
                        or projection['source_request_sha256'] != digest(req.get('source_request', ''))
                        or projection['source_message_ref'] != req['source_turn']
                        or req.get('business_request', {}).get('arguments', {}).get('response_projection') != projection['proposal']
                        or not isinstance(projection['data_identities'], dict)):
                    raise ContractError('response_projection_origin', '响应投影不属于该完整原问。')
            if 'necessary_scope' in req:
                from .requirements import validate_confirmed_necessary_scope
                validate_confirmed_necessary_scope(req['necessary_scope'])
                if not req.get('request_root') or req['necessary_scope']['requirement_id']!=req['id']:
                    raise ContractError('necessary_scope_owner','已确认必要范围不属于本规范原请求。')
            for key in ('business_request', 'business_continuation'):
                if key not in req:
                    continue
                transition=req[key]
                fields(transition,{'action','arguments','owner_id','source_message_ref'})
                if not isinstance(transition['arguments'],dict):
                    raise ContractError('business_request','业务事务参数无效。')
                for name in ('action','owner_id','source_message_ref'):text(transition[name],limit=128)
                if key == 'business_continuation' and (not req.get('request_root')
                        or transition['action'] != 'continue_analysis'
                        or transition['source_message_ref'] != req['source_turn']
                        or transition['owner_id'] == req['id']):
                    raise ContractError('business_request', '续用事务与规范原问不一致。')
            required_effects=req.get('required_business_effects',[])
            if not isinstance(required_effects,list) or len(required_effects)>16:
                raise ContractError('business_request','必要业务效果须为有界原事务清单。')
            for transition in required_effects:
                fields(transition,{'action','arguments','owner_id','source_message_ref'})
                if transition['action'] not in {'replace_current_analysis_source','withdraw_current_analysis'}:
                    raise ContractError('business_request','内部绑定不能变成用户必要操作。')
                if transition['source_message_ref']!=req['source_turn']:
                    raise ContractError('business_request','业务效果不属于该原请求。')
            historical=req.get('business_answer_baselines',[])
            if not isinstance(historical,list) or len(historical)>128:
                raise ContractError('answer_baseline','原业务历史答案必须是有界原件清单。')
            for baseline in ([req['answer_baseline']] if 'answer_baseline' in req else [])+historical:
                fields(baseline, {'answer_id','session_id','turn_id','content_sha256','body','source_requirement_ids','requirements','data_identities'}, {'requirement_outcomes','published_products','obligation_origins'})
                origins = baseline.get('obligation_origins', [])
                if not isinstance(origins,list) or len(origins)>128 * 128:
                    raise ContractError('answer_baseline','原义务出处必须为有界同一接受对象清单。')
                originals = {r['id']:r for r in baseline['requirements']}
                origin_counts, seen_origins = {}, set()
                for origin in origins:
                    fields(origin, {'requirement_id','source_turn','source','kind'}, {'products'})
                    retained = {p['ref'] for p in baseline.get('published_products', ())
                                if origin['requirement_id'] in p.get('requirement_ids', ())}
                    if not set(refs(origin.get('products', []), limit=128)) <= retained:
                        raise ContractError('answer_baseline','原义务引用未实际交付的原产品。')
                    original = originals.get(origin['requirement_id'], {})
                    span = origin['source']
                    fields(span, {'start','end'})
                    if (origin['requirement_id'] not in baseline['source_requirement_ids']
                            or not original.get('request_root')
                            or origin['source_turn'] != original.get('source_turn')
                            or origin['kind'] not in {'result','operation','explanation','presentation'}
                            or type(span['start']) is not int or type(span['end']) is not int
                            or not 0 <= span['start'] < span['end'] <= len(original.get('source_request',''))):
                        raise ContractError('answer_baseline','原义务出处不属于该原请求或其原文范围。')
                    key = encode({k: origin[k] for k in ('requirement_id','source_turn','source','kind')})
                    rid = origin['requirement_id']
                    origin_counts[rid] = origin_counts.get(rid, 0) + 1
                    if key in seen_origins or origin_counts[rid] > 128:
                        raise ContractError('answer_baseline','同一原请求义务出处重复或超过原审核上限。')
                    seen_origins.add(key)
                if 'published_products' in baseline:
                    products=baseline['published_products']
                    if not isinstance(products,list):
                        raise ContractError('answer_baseline','原已交付产品须来自同一接受对象。')
                    for product in products:
                        fields(product,{'kind','ref'},{'subject','requirement_ids','product_sha256'})
                        if product['kind'] not in {'claim','artifact','effect'}:
                            raise ContractError('answer_baseline','原已交付产品类型无效。')
                        refs([product['ref']])
                        if 'requirement_ids' in product or 'product_sha256' in product:
                            refs(product.get('requirement_ids'))
                            sha = product.get('product_sha256')
                            if (not product['requirement_ids'] or not isinstance(sha, str)
                                    or not sha.startswith('sha256:') or len(sha) != 71
                                    or any(char not in '0123456789abcdef' for char in sha[7:])):
                                raise ContractError('answer_baseline','原交付产品缺少准确义务和对象摘要。')
                        if 'subject' in product:
                            if product['kind'] != 'claim':
                                raise ContractError('product_subject', '该产品类型没有筛选对象视图。')
                            validate_product_subject(product['subject'])
                if 'requirement_outcomes' in baseline:
                    if not isinstance(baseline['requirement_outcomes'],list):raise ContractError('answer_baseline','原完成状态须来自同一接受对象。')
                    for outcome in baseline['requirement_outcomes']:
                        fields(outcome,{'requirement_id','source_turn','status','reason'})
                        if outcome['status'] not in {'answered','partial','failed','not_computed','evidence_insufficient','needs_confirmation','withdrawn'}:
                            raise ContractError('answer_baseline','原完成状态无效。')
                if baseline['session_id'] != session_id or digest(baseline['body']) != baseline['content_sha256']:
                    raise ContractError('answer_baseline', '原接受答案的归属或正文摘要不一致。')
                if baseline is req.get('answer_baseline') and req.get('answer_style') and req['answer_style'].get('source_answer_id') != baseline['answer_id']:
                    raise ContractError('answer_baseline', '改写和原接受答案身份不一致。')
            if 'answer_style' in req:
                style=req['answer_style']
                fields(style,{'style','scope','source_requirement_ids'},{'source_answer_id'})
                if (style['style'] not in {'business','analyst','manager','plain','technical'}
                        or style['scope'] not in {'turn','session'} or not req.get('source_request')
                        or any(req.get(k) for k in ('claim_ids','open_purposes','artifact_ids','effect_ids','answer_constraint'))):
                    raise ContractError('style_binding','风格需求须由整篇兑现，不能兼作独立事实或内容义务。')
                if not set(refs(style['source_requirement_ids'])).issubset({r['id'] for r in requirements}):
                    raise ContractError('style_binding','风格的原目标关系不在当前需求范围内。')
                if 'source_answer_id' in style:text(style['source_answer_id'],limit=128)
            if "answer_constraint" in req and (req["answer_constraint"] is not True or not req.get("source_request")
                    or any(req.get(k) for k in ("claim_ids","open_purposes","artifact_ids","effect_ids","context_claim_ids","gap"))):
                raise ContractError("constraint_binding", "全篇约束须绑定完整原请求，不能兼作独立交付。")
            if "verified_limits" in req:
                if not isinstance(req["verified_limits"],list) or len(req["verified_limits"])>128:raise ContractError("public_gap","已核范围清单无效。")
                for item in req["verified_limits"]:
                    if item.get("kind")=="source_unit":
                        fields(item,{"kind","code","dataset","metric","units"})
                        if item["code"] not in {"unit_unverified","unit_missing","unit_mixed"}:raise ContractError("public_gap","源单位状态未知。")
                        text(item["dataset"]);text(item["metric"]);refs(item["units"])
                    elif item.get('kind') in {'dataset_absence','dataset_presence'}:
                        fields(item,{'kind','dataset','source_request_id','tool_call_id','tool_name','call_message_index'})
                        for key in ('dataset','source_request_id','tool_call_id','tool_name'):text(item[key])
                        if not req.get('request_root') or item['source_request_id'] != req['source_turn']:
                            raise ContractError('public_gap','来源缺失未绑定本次原请求。')
                        if type(item['call_message_index']) is not int or item['call_message_index'] < 0:
                            raise ContractError('public_gap','来源缺失没有原调用消息位置。')
                    elif item.get("kind")=="hypothesis_pending":
                        fields(item,{"kind","hypothesis_id","dataset","claim","source_current","roles_current","candidate_action"})
                        text(item["hypothesis_id"]);text(item["dataset"])
                        if any(type(item[k]) is not bool for k in ("source_current","roles_current")) or not isinstance(item["claim"],str) or not isinstance(item["candidate_action"],str):raise ContractError("public_gap","假设范围无效。")
                        if not item["source_current"] and item["claim"] or not item["roles_current"] and item["candidate_action"]:raise ContractError("public_gap","未核来源不能公开候选内容或建议。")
                    else:raise ContractError("public_gap","已核范围类型未知。")
            if "gap_context" in req:
                fields(req["gap_context"],{"code","datasets"},{"products"})
                if req["gap_context"]["code"] not in {"source_version_changed","dataset_missing","source_replacement_pending","execution_failed","source_trust_unavailable","historical_reference_unresolved"}:raise ContractError("public_gap","缺口上下文类型未知。")
                refs(req["gap_context"]["datasets"])
                if 'products' in req['gap_context']:
                    from .deliveries import validate_business_scope
                    products=req['gap_context']['products']
                    if (req['gap_context']['code']!='source_trust_unavailable' or not req.get('request_root')
                            or not isinstance(products,list) or len(products)>2048):
                        raise ContractError('public_gap','不可核产品上下文不属于原请求的来源证明。')
                    identities=[]
                    for product in products:
                        fields(product,{'id','receipt_id','scope'})
                        text(product['receipt_id'],limit=128)
                        scope=validate_business_scope(product['scope'],required=True)
                        if (product['id']!=source_gap_id(product['receipt_id'],scope)
                                or not set(scope['datasets']).issubset(req['gap_context']['datasets'])):
                            raise ContractError('public_gap','不可核产品与原回执或来源范围不一致。')
                        identities.append(product['id'])
                    if len(set(identities))!=len(identities):
                        raise ContractError('public_gap','不可核产品证明身份重复。')
            if "source_request" in req: text(req["source_request"],limit=128_000)
            if 'business_context' in req:
                business=req['business_context']
                fields(business,{'original_request','effective_changes','current_request'},{'hypothesis_sets','source_changes','prior_tasks','owner_id','source_data_identities','scope_amendments'})
                if 'owner_id' in business:text(business['owner_id'])
                if 'scope_amendments' in business:
                    from .requirements import validate_scope_amendment_view
                    validate_scope_amendment_view(business['scope_amendments'])
                    for change in business['scope_amendments']:
                        if (change['original']['business_requirement_id']!=business.get('owner_id')
                                or not any(ref['confirmation_id']==change['confirmation_id'] and ref['response_id']==change['response_id']
                                    and ref['response']=='confirm_amendment' for ref in confirmation_refs)):
                            raise ContractError('scope_amendment_identity','具名变更没有本业务真实选择的原确认引用。')
                if 'source_data_identities' in business and not isinstance(business['source_data_identities'], dict):
                    raise ContractError('business_context', '原业务输入来源身份必须是宿主映射。')
                if 'prior_tasks' in business:
                    if not isinstance(business['prior_tasks'],list) or len(business['prior_tasks'])>128:
                        raise ContractError('business_context','原业务任务投影必须有界。')
                    for task in business['prior_tasks']:
                        fields(task,{'original_request','source_message_ref','source_data_identities'})
                        text(task['original_request'],limit=128_000);text(task['source_message_ref'])
                        if not isinstance(task['source_data_identities'],dict):
                            raise ContractError('business_context','原业务来源身份不可核。')
                text(business['original_request'],limit=128_000);text(business['current_request'],limit=128_000)
                if not isinstance(business['effective_changes'],list):raise ContractError('business_context','业务变更必须保留原消息列表。')
                for change in business['effective_changes']:text(change,limit=128_000)
                for key in ('hypothesis_sets','source_changes'):
                    if key in business and (not isinstance(business[key],list) or len(business[key])>128):
                        raise ContractError('business_context','业务原件投影必须是有界清单。')
                for ref in business.get('hypothesis_sets',[]):
                    fields(ref,{'id','dataset','sha256','source_data_identity'})
                    text(ref['id']);text(ref['dataset']);text(ref['sha256'])
                    if not isinstance(ref['source_data_identity'],dict):raise ContractError('business_context','假设来源身份不可核。')
                for change in business.get('source_changes',[]):
                    if not isinstance(change,dict) or change.get('operation')!='replace_source':
                        raise ContractError('business_context','当前业务来源变更原件无效。')
            if "pending_deliveries" in req:
                pending=req["pending_deliveries"]
                if not isinstance(pending,list) or len(pending)>128: raise ContractError("public_gap","缺口清单无效。")
                for delivery in pending:
                    fields(delivery,{"id","kind","datasets","metrics","quantity","status","hypothesis_ids"},
                           {"day", "restriction_unverified", "restriction_text", "measurement_unverified"})
                    from data_agent.agent.analysis_plan_contracts import DELIVERY_KINDS
                    if delivery["kind"] not in DELIVERY_KINDS or delivery["status"] not in GAP_STATUSES: raise ContractError("public_gap","缺口类型未知。")
                    text(delivery["id"],limit=128);refs(delivery["datasets"]);refs(delivery["metrics"])
                    refs(delivery["hypothesis_ids"])
                    if delivery["quantity"] is not None:text(delivery["quantity"],limit=128)
                    if 'measurement_unverified' in delivery and (
                            delivery['measurement_unverified'] is not True or delivery['kind'] != 'measurement'
                            or delivery['quantity'] is not None or delivery['metrics']):
                        raise ContractError('public_gap', '未交付测量的待核描述无效。')
                    if 'restriction_unverified' in delivery and (
                            delivery['restriction_unverified'] is not True or delivery['kind'] != 'measurement' or 'day' in delivery):
                        raise ContractError('public_gap', '未交付测量的待核范围无效。')
                    if 'restriction_text' in delivery:
                        restriction = delivery['restriction_text']
                        if (not delivery.get('restriction_unverified') or not isinstance(restriction, str)
                                or not restriction.strip() or restriction not in req.get('source_request', '')):
                            raise ContractError('public_gap', '待核范围须属于完整原请求。')
                    if 'day' in delivery:
                        from datetime import date
                        try:
                            day = delivery['day']
                            if date.fromisoformat(day).isoformat() != day:
                                raise ValueError
                        except (TypeError, ValueError) as exc:
                            raise ContractError('public_gap', '未交付测量的日期范围无效。') from exc
            if "effect_ids" in req:
                refs(req["effect_ids"])
                if not set(req["effect_ids"]).issubset({e["id"] for e in effects}):raise ContractError("effect_ref","操作效果引用不属于当前宿主清单。")
            if "context_claim_ids" in req:
                refs(req["context_claim_ids"],limit=2048)
                if not set(req["context_claim_ids"]).issubset({c["id"] for c in claims}):
                    raise ContractError("context_claim_ref", "解释证据不属于当前宿主事实清单。")
            if 'product_claim_ids' in req:
                refs(req['product_claim_ids'], limit=2048)
                if not req.get('request_root') or not set(req['product_claim_ids']).issubset(req.get('context_claim_ids', [])):
                    raise ContractError('display_product_ref', '展示产品越出原请求的当前已核事实。')
            if 'display_product_refs' in req:
                display = refs(req['display_product_refs'], limit=2048)
                available = set(req.get('product_claim_ids', [])) | set(req.get('product_artifact_ids', []))
                if not req.get('request_root') or not set(display).issubset(available):
                    raise ContractError('display_product_ref', '展示范围越出当前已核产品。')
                if not set(req.get('direct_product_refs', [])).issubset(display):
                    raise ContractError('display_product_ref', '直达产品不属于本问展示范围。')
            if 'direct_product_refs' in req:
                direct = refs(req['direct_product_refs'], limit=2048)
                available = set(req.get('product_claim_ids', [])) | set(req.get('product_artifact_ids', []))
                if not req.get('request_root') or not set(direct).issubset(available):
                    raise ContractError('display_product_ref', '直达交付越出本次已核产品范围。')
            for kind, products in (('artifact',artifacts),('effect',effects)):
                key='product_'+kind+'_ids'
                if key in req:
                    refs(req[key],limit=2048)
                    if not req.get('request_root') or not set(req[key]).issubset({p['id'] for p in products}):
                        raise ContractError('display_product_ref', '可用产品越出当前宿主原件清单。')
            text(req["text"])
            text(req["source_turn"], limit=128)
            for key in ("claim_ids","open_purposes","artifact_ids"):
                refs(req[key],limit=2048 if key=="claim_ids" else 128)
            if not set(req["open_purposes"]).issubset(PURPOSES) or type(req["withdrawn"]) is not bool:
                raise ContractError("invalid_requirement", "需求类型或生命周期无效。")
            if req["gap"] is not None:
                fields(req["gap"], {"status","reason"})
                if req["gap"]["status"] not in GAP_STATUSES:
                    raise ContractError("invalid_gap", "未知缺口状态。")
                text(req["gap"]["reason"])
            if not req["withdrawn"] and not (req.get('request_root') or req.get("answer_constraint") or req.get('answer_style') or req["claim_ids"] or req["open_purposes"] or req["artifact_ids"] or req.get("effect_ids") or req["gap"]):
                raise ContractError("unbound_requirement", "需求必须有具体交付绑定或缺口。")
        proofs = {}
        for claim in claims:
            fields(claim, {"id","label","value","unit","scope","limitations","basis_refs"}, {"derivation","target"})
            if "target" in claim:
                fields(claim["target"], {"dataset","tool","parameters"}, {"metric","statistic","hypothesis_id","deliverable","source_message_ref","completion_gap","business_product","curve_display","curve_scale_binding","source_unit_proof","source_unit_proofs","source_unit_gaps","subject_data_identities","source_scope"})
                if 'source_scope' in claim['target']:
                    from .native import validate_filter_source_scope
                    validate_filter_source_scope(claim)
                from .source_units import validate_source_unit_target
                validate_source_unit_target(claim)
                if claim["target"]["dataset"] != claim["scope"]["dataset"] or not isinstance(claim["target"]["parameters"],dict):
                    raise ContractError("invalid_target", "原生事实目标与范围不一致。")
                if "subject_data_identities" in claim["target"]:
                    subject = claim["target"]["subject_data_identities"]
                    if (not isinstance(subject, dict) or set(subject) != {claim["scope"]["dataset"]}
                            or any(not any(proof["data_identities"].get(name) == identity for proof in claim["basis_refs"])
                                   for name, identity in subject.items())):
                        raise ContractError("invalid_target", "测量对象必须精确绑定同一原回执中的对象身份。")
                if "business_product" in claim["target"]:
                    product=claim["target"]["business_product"]
                    if product.get("kind") is None: fields(product,{"kind"})
                    else:
                        from data_agent.agent.analysis_plan_contracts import DELIVERY_KINDS
                        from .deliveries import validate_business_scope
                        fields(product,{"kind","metrics","quantity","parameters"})
                        if product["kind"] not in DELIVERY_KINDS: raise ContractError("invalid_product","Unknown product type.")
                        validate_business_scope({k:v for k,v in product.items() if k in {"quantity","parameters"} or k=="metrics" and v})
                text(claim["target"]["tool"],limit=128)
                for key in ("metric","statistic","hypothesis_id","source_message_ref"):
                    if key in claim["target"]: text(claim["target"][key],limit=128)
                if "completion_gap" in claim["target"]:
                    gap=claim["target"]["completion_gap"]
                    fields(gap,{"status","reason"})
                    if gap["status"] not in GAP_STATUSES: raise ContractError("invalid_gap","未知交付缺口。")
                    text(gap["reason"])
                if "deliverable" in claim["target"] and type(claim["target"]["deliverable"]) is not bool:
                    raise ContractError("invalid_target", "交付标识必须为布尔值。")
                if 'curve_scale_binding' in claim['target']:
                    proof=claim['target']['curve_scale_binding']
                    fields(proof,{'unit','receipt_id','data_identities','mapping','confirmations'})
                    if (claim['target']['tool']!='curve_fitting' or proof['unit'] not in {'proportion','percent'}
                            or not isinstance(proof['confirmations'],list) or not proof['confirmations']
                            or not isinstance(proof['data_identities'],dict) or not isinstance(proof['mapping'],dict)
                            or proof['receipt_id'] not in {b['receipt_id'] for b in claim['basis_refs']}):
                        raise ContractError('curve_scale_binding','尺度证明未绑定真实曲线回执。')
                if "curve_display" in claim["target"]:
                    display=claim["target"]["curve_display"]
                    fields(display,{"value_scale","basis","source_unit_verified"})
                    if (claim["target"]["tool"]!="curve_fitting" or display["value_scale"] not in {"fraction","percentage_points"}
                            or display["basis"] not in {"execution_parameters","plan_declaration"} or type(display["source_unit_verified"]) is not bool
                            or display["basis"]=="execution_parameters" and claim["target"]["parameters"].get("value_scale")!=display["value_scale"]
                            or claim["target"].get("business_product",{}).get("parameters",{}).get("curve_value_scale")!=display["value_scale"]):
                        raise ContractError("curve_display", "声明呈现必须来自同一原曲线执行参数，不授予源单位事实。")
            if "derivation" in claim:
                derivation = claim["derivation"]
                if not isinstance(derivation, dict):
                    raise ContractError("invalid_derivation", "派生来源必须为对象。")
                if derivation.get("operator") == "inclusive_calendar_days":
                    fields(derivation, {"operator","operand_paths"})
                    if not isinstance(derivation["operand_paths"], list) or len(derivation["operand_paths"]) != 2:
                        raise ContractError("invalid_derivation", "含首尾日期需要两个原端点。")
                elif derivation.get("operator") == "confirmed_sum_difference":
                    fields(derivation,{"operator","confirmation_id","response_id","formula","operand_paths"})
                    if not any(ref["confirmation_id"]==derivation["confirmation_id"] and ref["response_id"]==derivation["response_id"] and ref["response"]==encode(derivation["formula"]) for ref in confirmation_refs):
                        raise ContractError("invalid_derivation","账面公式没有当前原用户确认身份。")
                    if not isinstance(derivation["operand_paths"],list) or not derivation["operand_paths"]:
                        raise ContractError("invalid_derivation","账面公式没有原聚合输入。")
                elif derivation.get("operator") == "confirmed_business_sum":
                    fields(derivation,{"operator","confirmation_id","response_id","column","operand_paths"})
                    text(derivation["column"],limit=128)
                    if not any(ref["confirmation_id"]==derivation["confirmation_id"] and ref["response_id"]==derivation["response_id"] and ref["response"]=="raw" for ref in confirmation_refs):
                        raise ContractError("invalid_derivation","业务名称没有当前原用户确认。")
                    if not derivation["operand_paths"] or derivation["operand_paths"] != [p["result_path"] for p in claim["basis_refs"]] or claim["unit"] is not None:
                        raise ContractError("invalid_derivation","业务名称缺少完整原聚合输入或擅自授予单位。")
                elif derivation.get("operator") == "hypothesis_relation":
                    fields(derivation, {"operator","hypothesis_id","plan_id","evidence_ids","predicate","source_artifact"},{'business_requirement_id'})
                    source=derivation["source_artifact"]
                    fields(source,{"id","session_id","path","type","description","sha256"})
                    if source["session_id"]!=session_id or source["type"]!="hypothesis_set":
                        raise ContractError("invalid_derivation","假设原产物没有同会话身份。")
                    for key in ("id","path","description","sha256"): text(source[key])
                    if derivation["plan_id"] != plan_id or not refs(derivation["evidence_ids"]):
                        raise ContractError("invalid_derivation", "假设派生没有当前计划及证据身份。")
                else:
                    raise ContractError("invalid_derivation", "未知派生运算。")
            text(claim["label"])
            if claim["unit"] is not None:
                text(claim["unit"],limit=128)
            refs(claim["limitations"])
            fields(claim["scope"], {"dataset","population","time_scope","grain"})
            target=claim.get("target",{})
            product=target.get("business_product",{})
            catalog=target.get("tool")=="list_data" and product.get("kind")=="table" and product.get("parameters",{}).get("catalog_scope")=="current_visible"
            file=target.get("tool") in {"read_file","list_files"} and product.get("kind")=="table" and product.get("parameters",{}).get("file_scope")=="current_readable"
            skills=target.get("tool")=="list_skills" and product.get("kind")=="table" and product.get("parameters",{})=={"catalog_scope":"current_visible","catalog_output":"skills"}
            mcp=target.get("tool")=="list_mcp_servers" and product.get("kind")=="table" and product.get("parameters",{}) in ({"catalog_scope":"current_visible","catalog_output":"mcp_servers"},{"catalog_scope":"current_visible","catalog_output":"mcp_health"})
            dataset = claim["scope"]["dataset"] if catalog or file or skills or mcp else text(claim["scope"]["dataset"],limit=128)
            if (catalog or file or skills or mcp) and (dataset is not None or claim.get("derivation") or claim["unit"] is not None):
                raise ContractError("catalog_scope","目录元数据不能冒充数据测量。")
            if not isinstance(claim["basis_refs"],list) or not claim["basis_refs"]:
                raise ContractError("missing_basis", "数据事实没有成功回执来源。")
            for proof in claim["basis_refs"]:
                fields(proof, {"receipt_id","session_id","tool_name","result_sha256","data_identities","result_path"}, {"catalog_binding"} if catalog else {"file_binding"} if file else {"skills_binding"} if skills else {"mcp_binding"} if mcp else set())
                if catalog:
                    validate_catalog_binding(proof.get("catalog_binding"),session_id)
                    if proof["tool_name"]!="list_data" or proof["result_path"] not in (["datasets"],["transform_history"]) or product["parameters"].get("catalog_output")!=proof["result_path"][0]:
                        raise ContractError("catalog_scope","目录元数据必须引用对应的原目录字段。")
                if file:
                    validate_file_binding(proof.get("file_binding"),session_id)
                    expected_key="content" if target["tool"]=="read_file" else "entries"
                    if proof["tool_name"]!=target["tool"] or proof["result_path"]!=[expected_key] or product["parameters"]!=proof["file_binding"]["parameters"] or proof["data_identities"]:
                        raise ContractError("file_scope","文件原文/目录不能冒充数据测量或改变实际读取范围。")
                if skills:
                    validate_skills_binding(proof.get("skills_binding"),session_id)
                    if proof["tool_name"]!="list_skills" or proof["result_path"]!=["skills"] or proof["data_identities"]:
                        raise ContractError("skills_scope","Skills目录不能冒充数据测量或其他结果。")
                if mcp:
                    validate_mcp_catalog_binding(proof.get("mcp_binding"),session_id)
                    expected_key="servers" if product["parameters"]["catalog_output"]=="mcp_servers" else "health"
                    if proof["tool_name"]!="list_mcp_servers" or proof["result_path"]!=[expected_key] or proof["data_identities"]:
                        raise ContractError("mcp_scope","MCP目录不能冒充数据测量或其他结果。")
                rid = text(proof["receipt_id"],limit=128)
                sha = proof["result_sha256"]
                if not isinstance(sha,str) or not sha.startswith("sha256:") or len(sha)!=71 or any(c not in "0123456789abcdef" for c in sha[7:]):
                    raise ContractError("invalid_basis_digest", "原结果摘要无效。")
                identities = proof["data_identities"]
                execution_dataset=dataset
                filtered=claim.get('target',{}).get('source_scope')
                if filtered and dataset==filtered['source_dataset']:
                    from .native import filter_claim_current_identities
                    filter_claim_current_identities(claim)
                    if (proof['receipt_id']==claim['basis_refs'][0]['receipt_id']
                            and proof['tool_name']=='describe_dataset'
                            and identities=={filtered['child_dataset']:filtered['child_data_identity']}):
                        # Business subject is the parent window; the actual
                        # native read remains this exact child, not a fake parent read.
                        execution_dataset=filtered['child_dataset']
                if proof["session_id"] != session_id or not isinstance(identities,dict) or not (catalog or file or skills or mcp) and execution_dataset not in identities:
                    raise ContractError("basis_scope", "事实不属于当前会话或数据范围。")
                if any(not isinstance(v,dict) or not v.get("version_id") or not v.get("fingerprint") or data_identities.get(k)!=v
                       for k,v in identities.items()):
                    raise ContractError("stale_basis", "事实来源缺少精确当前数据身份。")
                signature = encode({key:value for key,value in proof.items() if key != "result_path"})
                if rid in proofs and proofs[rid] != signature:
                    raise ContractError("ambiguous_basis", "同一回执绑定了不同的原结果。")
                proofs[rid] = signature
        for effect in effects:
            fields(effect,{"id","session_id","action","arguments","object","before","permission_scope","receipt_id","result_sha256","data_identities"},{"details","completion_gap","source_writes"})
            if 'source_writes' in effect:
                from .native import INPUT_OPERATIONS
                writes=effect['source_writes']
                if (effect['action'] not in INPUT_OPERATIONS or not isinstance(writes,dict) or not 2<=len(writes)<=3
                        or any(not isinstance(n,str) or not n or not isinstance(proof,dict)
                               or not proof.get('version_id') or not proof.get('fingerprint') for n,proof in writes.items())
                        or writes.get(effect['object']['name'])!=effect['object']['identity']):
                    raise ContractError('effect_source_writes','载入效果必须绑定原始、分析及可选归档的实际身份。')
            if "details" in effect and not isinstance(effect["details"],dict):raise ContractError("effect_details","操作详情必须为对象。")
            if "completion_gap" in effect:
                gap=effect["completion_gap"];fields(gap,{"status","reason"})
                if gap["status"] not in GAP_STATUSES:raise ContractError("effect_gap","操作缺口状态未知。")
                text(gap["reason"])
            from .native import OPERATION_TOOLS
            if effect["session_id"]!=session_id or effect["action"] not in OPERATION_TOOLS or not effect["receipt_id"] or effect["before"].get("session_id")!=session_id:
                raise ContractError("effect_scope","操作效果不属于当前会话和已知操作。")
            if any(data_identities.get(n)!=i for n,i in effect["data_identities"].items()):raise ContractError("effect_identity","操作对象来源身份变化。")
            if effect["object"].get("kind") not in {"dataset","file","skill","memory","business_task","program_output"} or not effect["object"].get("name") or not isinstance(effect["arguments"],dict):raise ContractError("effect_object","操作对象结构无效。")
            if effect["object"]["kind"]=="memory":
                identity=effect["object"].get("identity",{});fields(identity,{"sha256","status"})
                text(identity["sha256"])
                if identity["status"] not in {"candidate","confirmed"}:raise ContractError("effect_memory","记忆效果状态不支持。")
            text(effect["permission_scope"]);text(effect["result_sha256"])
        for artifact in artifacts:
            fields(artifact,{"id","session_id","path","type","description","sha256"},{"target"})
            if "target" in artifact:
                fields(artifact["target"], {"dataset","tool","parameters"}, {"data_identities","receipt_id","completion_gap","chart_binding"})
                if artifact["target"].get("completion_gap"):
                    gap=artifact["target"]["completion_gap"];fields(gap,{"status","reason"})
                    if gap["status"] not in GAP_STATUSES:raise ContractError("invalid_gap","未知图表范围缺口。")
                    text(gap["reason"])
                if "chart_binding" in artifact["target"]:
                    proof=artifact["target"]["chart_binding"];fields(proof,{"metadata_ref","metadata_sha256","result_sha256"},{"publication_level"})
                    for value in proof.values():text(value)
                    if proof.get('publication_level', 'exploratory') not in {'exploratory', 'result_bound'}:
                        raise ContractError('artifact_target', '未知图表证据等级。')
                if not isinstance(artifact["target"]["parameters"], dict):
                    raise ContractError("artifact_target", "产物目标参数无效。")
            if artifact["session_id"] != session_id:
                raise ContractError("artifact_scope", "产物不属于当前会话。")
            path = text(artifact["path"]).replace("\\", "/")
            parts = PurePosixPath(path).parts
            if not parts or PurePosixPath(path).is_absolute() or ".." in parts or ":" in path or "\x00" in path:
                raise ContractError("artifact_path", "产物路径不是当前会话内的相对引用。")
            if parts[0] == "sessions":
                if len(parts) < 4 or parts[1] != session_id:
                    raise ContractError("artifact_scope", "产物路径不属于当前会话。")
                parts = parts[2:]
            if len(parts) < 2 or parts[0] not in ARTIFACT_DIRS:
                raise ContractError("artifact_path", "产物路径不是允许的会话产物。")
            text(artifact["type"], limit=128)
            text(artifact["description"])
            sha = artifact["sha256"]
            if not isinstance(sha, str) or not sha.startswith("sha256:") or len(sha) != 71 or any(c not in "0123456789abcdef" for c in sha[7:]):
                raise ContractError("artifact_digest", "产物字节摘要无效。")
        if not isinstance(confirmation_refs,(list,tuple)) or len(confirmation_refs)>128:
            raise ContractError("confirmation_refs", "确认引用超限。")
        for reference in confirmation_refs:
            fields(reference,{"confirmation_id","response_id","session_id","decision_key","data_version","spec_version","response","status","record_version"})
            if type(reference["record_version"]) is not int or reference["record_version"]<1:
                raise ContractError("confirmation_version","确认缺少原记录版本。")
            if reference["status"] not in {"resolved","skipped","cancelled"}:
                raise ContractError("confirmation_terminal", "确认引用必须是原终态。")
            if reference["session_id"]!=session_id or not reference["response_id"] or not isinstance(reference["data_version"],str):
                raise ContractError("confirmation_scope", "确认引用缺少当前身份。")
        payload = dict(session_id=session_id,turn_id=turn_id,history_revision=history_revision,
            requirement_revision=requirement_revision,mode=mode,requirements=requirements,claims=claims,
            artifacts=artifacts,effects=list(effects),data_identities=data_identities,plan_id=plan_id,uses_result_context=uses_result_context,confirmation_refs=list(confirmation_refs),
            current_use_views=list(current_use_views))
        if current_use_views:
            use_claims = retained_use_claims(claims, current_use_views)
            requirements_by_id = {r['id']: r for r in requirements}
            if not isinstance(current_use_requirements, list):
                raise ContractError('current_use_view', '必要用途缺少本快照原所有者清单。')
            owners = {r['id']: r for r in current_use_requirements}
            if len(owners) != len(current_use_requirements):
                raise ContractError('current_use_view', '必要用途原所有者身份重复。')
            from .native import project_filter_claim_subject
            for use, product in zip(current_use_views, use_claims):
                req = requirements_by_id.get(use['requirement_id'])
                owner = owners.get(use['requirement_id'], {})
                deliveries = [d for d in owner.get('necessary_deliveries', []) if d['id'] == use['delivery_id']]
                if (req is None or req['withdrawn'] or use['ref'] not in req['claim_ids']
                        or owner.get('lifecycle_status') != 'active' or len(deliveries) != 1
                        or deliveries[0]['kind'] != 'measurement'
                        or any(data_identities.get(n) != i for n, i in use['subject_data_identities'].items())
                        or project_filter_claim_subject(product, deliveries[0]['scope'], owner.get('source_data_identities', {})) != product):
                    raise ContractError('current_use_view', '必要用途不属于该原请求的实际已核产品。')
        if hypotheses:
            _unique([{'id': h['hypothesis_id']} for h in hypotheses])
            if len(hypotheses) > 128:
                raise ContractError('hypothesis_size', '当前候选超过快照上限。')
            for part in hypotheses:
                text(part['text'], limit=4000)
                if part.get('kind') != 'hypothesis' or not set(refs(part['claim_refs'])).issubset({c['id'] for c in claims}):
                    raise ContractError('hypothesis_binding', '候选必须引用同一快照的当前测量。')
                if part.get('source_artifact', {}).get('session_id') != session_id:
                    raise ContractError('hypothesis_binding', '候选原件不属于当前会话。')
                validate_hypothesis_execution_context(part, claims, plan_id)
            payload['hypotheses'] = list(hypotheses)
        encoded = encode(payload)
        if len(encoded.encode("utf-8")) > 2_000_000:
            raise ContractError("snapshot_size", "宿主快照超过大小上限。")
        return cls(encoded)

    @property
    def digest(self):
        return digest(self._encoded)

    def as_dict(self):
        return json.loads(self._encoded)

    def with_history_revision(self, revision):
        """Rebind only the journal revision after validating its exact extension."""
        return HostSnapshot(encode(dict(self.as_dict(), history_revision=revision)))

    def with_requirements(self, requirements):
        """Re-freeze with replaced requirements; full freeze validation applies."""
        payload = self.as_dict()
        payload['requirements'] = requirements
        keys = ('session_id', 'turn_id', 'history_revision', 'requirement_revision', 'mode',
                'requirements', 'claims', 'artifacts', 'data_identities', 'plan_id',
                'uses_result_context', 'confirmation_refs', 'effects', 'hypotheses',
                'current_use_views', 'current_use_requirements')
        return HostSnapshot.freeze(**{key: payload[key] for key in keys if key in payload})


def text_unit_spans(original, units):
    """Validate explicit original ranges; never infer sentences or repair gaps."""
    if not isinstance(units,list) or not 1<=len(units)<=32:
        raise ContractError('text_units','原文单元须为1至32个明确区间。')
    cursor=0
    for span in units:
        fields(span,{'start','end'})
        a,b=span['start'],span['end']
        if (type(a) is not int or type(b) is not int or not cursor<=a<b<=len(original)
                or original[cursor:a].strip() or not original[a:b].strip()):
            raise ContractError('text_units','原文单元重叠、越界、空白或遗漏正文。')
        cursor=b
    if original[cursor:].strip():
        raise ContractError('text_units','原文单元遗漏尾段。')
    return units


def parse_draft(raw, snapshot_digest):
    draft = strict_loads(raw)
    fields(draft,{"schema","sections"})
    if draft["schema"] != SCHEMA:
        raise ContractError("unsupported_schema", "新会话只接受当前 answer_bindings 合同；历史协议仅供只读。")
    sections = draft["sections"]
    if not isinstance(sections,list) or len(sections)>64:
        raise ContractError("invalid_sections", "终局 section 超过上限或格式无效。")
    total = sum(len(s.get("parts", [])) for s in sections if isinstance(s, dict) and isinstance(s.get("parts"), list))
    if total > 256:
        raise ContractError("parts_size", "终局节点超过上限。")
    issues = []
    for si,section in enumerate(sections):
        try:
            fields(section,{"requirement_ids","parts"})
            if not refs(section["requirement_ids"]):
                raise ContractError("unbound_section", "终局 section 没有需求来源。")
            if not isinstance(section["parts"],list):
                raise ContractError("invalid_parts", "终局 parts 必须为列表。")
        except ContractError as exc:
            issues.append({"code":exc.code,"reason":str(exc),"part_id":f"s{si}"})
            sections[si] = {"requirement_ids":[],"parts":[]}
            continue
        for pi,part in enumerate(section["parts"]):
            try:
                if not isinstance(part,dict):
                    raise ContractError("invalid_part", "终局节点必须为对象。")
                kind = part.get("kind")
                if not isinstance(kind, str):
                    raise ContractError("invalid_kind", "未知终局节点类型。")
                if kind in {"claim","artifact","effect"}:
                    fields(part,{"kind","ref"})
                    text(part["ref"],limit=128)
                elif kind == "text":
                    fields(part,{"kind","purpose"},{"text","runs","claim_refs","text_units"})
                    if ('text' in part) == ('runs' in part):
                        raise ContractError('invalid_fields', '开放段须择一提交原文或有类型片段。')
                    if not isinstance(part["purpose"], str) or part["purpose"] not in PURPOSES:
                        raise ContractError("invalid_purpose", "未知开放片段用途。")
                    if 'text' in part:
                        text(part["text"])
                        if "text_units" in part:text_unit_spans(part["text"],part["text_units"])
                    part["claim_refs"] = refs(part.get("claim_refs",[]))
                else:
                    raise ContractError("invalid_kind", "未知终局节点类型。")
            except ContractError as exc:
                # Keep original positions. Model input cannot create this internal node.
                section["parts"][pi] = {"kind":"invalid","code":exc.code,"reason":str(exc)}
    draft["issues"] = issues
    return draft



@dataclass(frozen=True)
class AcceptedAnswer:
    _encoded: str

    @classmethod
    def create(cls, payload):
        payload = dict(payload)
        payload["answer_id"] = "ans_" + digest(encode(payload))[7:]
        return cls(encode(payload))

    def as_dict(self):
        return json.loads(self._encoded)


def validate_catalog_binding(value, session_id):
    """Validate metadata authority without inventing a dataset identity."""
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    from dataclasses import fields as dataclass_fields
    fields(value,{"session_id","scope","scope_fingerprint","snapshot_sha256"})
    fields(value["scope"],{f.name for f in dataclass_fields(WorkspaceScopeSnapshot)})
    raw=value["scope"]
    if any(not isinstance(raw[k],list) or any(not isinstance(n,str) or not n for n in raw[k]) or sorted(set(raw[k]))!=raw[k] for k in ("allowed_datasets","dataset_contract_ids")):
        raise ContractError("catalog_scope","目录授权范围无效。")
    if type(raw["task_id"]) is not int or any(not isinstance(v,str) for k,v in raw.items() if k not in {"task_id","allowed_datasets","dataset_contract_ids"}):
        raise ContractError("catalog_scope","目录授权范围类型无效。")
    scope=WorkspaceScopeSnapshot(**raw)
    if value["session_id"]!=session_id or raw["session_id"]!=session_id or scope.phase not in {"legacy","execution"} or scope.fingerprint!=value["scope_fingerprint"]:
        raise ContractError("catalog_scope","目录会话或授权范围摘要不一致。")
    sha=value["snapshot_sha256"]
    if not isinstance(sha,str) or len(sha)!=71 or not sha.startswith("sha256:") or any(c not in "0123456789abcdef" for c in sha[7:]):
        raise ContractError("catalog_digest","目录快照摘要无效。")
    return scope


def validate_file_binding(value,session_id):
    """Only original text excerpts and enumerated file metadata can omit datasets."""
    from datetime import datetime
    fields(value,{"schema_version","session_id","tool","arguments","parameters","permission_scope","canonical_path","captured_at","snapshot_sha256"})
    if value["schema_version"]!="file_binding.v1" or value["session_id"]!=session_id or value["tool"] not in {"read_file","list_files"}:raise ContractError("file_scope","文件范围没有当前会话及原工具身份。")
    from data_agent.tools.file_ops import _file_arguments,_file_parameters
    args=_file_arguments(value["tool"],value["arguments"])
    if args!=value["arguments"]:raise ContractError("file_scope","文件调用缺少明确默认参数。")
    params=_file_parameters(value["tool"],args)
    if value["tool"]=="read_file":params["file_sha256"]=value["parameters"].get("file_sha256")
    if params!=value["parameters"]:raise ContractError("file_scope","文件交付范围与调用不一致。")
    from .deliveries import validate_business_scope
    validate_business_scope({"datasets":[],"parameters":params},required=True,metadata=True)
    permission=value["permission_scope"];fields(permission,{"session_id","project_root","sessions_root","artifact_dirs"})
    if permission["session_id"]!=session_id or not isinstance(permission["artifact_dirs"],list) or any(not isinstance(v,str) for v in permission["artifact_dirs"]):raise ContractError("file_scope","文件权限不属于当前会话。")
    for k in ("project_root","sessions_root"):text(permission[k],limit=4096)
    text(value["canonical_path"],limit=4096)
    try:datetime.fromisoformat(value["captured_at"])
    except (ValueError,TypeError):raise ContractError("file_scope","文件枚举时点无效。")
    sha=value["snapshot_sha256"]
    if not isinstance(sha,str) or len(sha)!=71 or not sha.startswith("sha256:") or any(c not in "0123456789abcdef" for c in sha[7:]):raise ContractError("file_scope","文件快照摘要无效。")
    return value


def validate_skills_binding(value,session_id):
    """Shape check for the existing receipt's system catalogue authority."""
    fields(value,{"schema_version","session_id","permission_scope","directories","files","snapshot_sha256"})
    if value["schema_version"]!="skills_catalog_binding.v1" or value["session_id"]!=session_id or value["permission_scope"]!="global_catalog_current_session_loading":
        raise ContractError("skills_scope","Skills目录没有当前会话及全局目录权限绑定。")
    if not isinstance(value["directories"],list) or not isinstance(value["files"],list):raise ContractError("skills_scope","Skills目录范围格式无效。")
    for row in value["directories"]:
        fields(row,{"path","exists"});text(row["path"],limit=4096)
        if type(row["exists"]) is not bool:raise ContractError("skills_scope","Skills目录存在状态无效。")
    for row in value["files"]:
        fields(row,{"path","sha256"});text(row["path"],limit=4096)
    for sha in [value["snapshot_sha256"],*[r["sha256"] for r in value["files"]]]:
        if not isinstance(sha,str) or not sha.startswith("sha256:") or len(sha)!=71 or any(c not in "0123456789abcdef" for c in sha[7:]):raise ContractError("skills_digest","Skills目录/文件摘要无效。")
    return value


def validate_mcp_catalog_binding(value,session_id):
    fields(value,{"schema_version","session_id","permission_scope","configuration","runtime","snapshot_sha256"})
    if value["schema_version"]!="mcp_catalog_binding.v1" or value["session_id"]!=session_id or value["permission_scope"]!="configured_global_mcp_catalog":
        raise ContractError("mcp_scope","MCP目录缺少当前会话及配置读取权限。")
    config=value["configuration"];fields(config,{"path","exists","sha256","configuration"});text(config["path"],limit=4096)
    if type(config["exists"]) is not bool or not isinstance(config["configuration"],dict):raise ContractError("mcp_scope","MCP配置来源格式无效。")
    if not config["exists"] and config["sha256"] is not None:raise ContractError("mcp_scope","不存在的配置文件不能有文件摘要。")
    runtime=value["runtime"];fields(runtime,{"process_id","manager_available","snapshot_sha256"})
    if type(runtime["process_id"]) is not int or runtime["process_id"]<=0 or type(runtime["manager_available"]) is not bool:raise ContractError("mcp_scope","MCP进程快照格式无效。")
    for sha in [value["snapshot_sha256"],runtime["snapshot_sha256"]]+([config["sha256"]] if config["exists"] else []):
        if not isinstance(sha,str) or not sha.startswith("sha256:") or len(sha)!=71 or any(c not in "0123456789abcdef" for c in sha[7:]):raise ContractError("mcp_digest","MCP目录/配置/进程快照摘要无效。")
    return value


def public_claim_target(target):
    """Publish range meaning while retaining original proof only in the host."""
    value=deepcopy(target)
    proof=value.get('source_scope')
    if proof is not None:
        # HostSnapshot has already checked the complete proof. This pure view
        # neither re-reads originals nor grants a different subject or range.
        value['source_scope']={'schema':proof['schema'],'source_dataset':proof['source_dataset'],
            'child_dataset':proof['child_dataset'],'parameters':deepcopy(proof['parameters']),
            'subject_view':'parent_window' if value['dataset']==proof['source_dataset'] else 'child_self',
            'date_column':proof['date_column'],'lower':proof['lower'],'upper':proof['upper'],
            'inclusive_lower':proof['inclusive_lower'],'inclusive_upper':proof['inclusive_upper']}
    return value


def claim_is_result_product(claim, requirement=None):
    """Pure product qualification after the original receipt/scope validation.

    A source reference alone is not a selected result. Keep the native product
    classification and the legacy scalar/table contract; never promote preview
    metadata, a non-deliverable target, or a different requirement's candidate.
    This function does not resolve proofs or grant execution permission.
    """
    if not isinstance(claim, dict):
        return False
    target = claim.get('target', {})
    if not isinstance(target, dict) or target.get('deliverable', True) is not True:
        return False
    if requirement is not None:
        if (requirement.get('withdrawn') or claim.get('id') not in
                requirement.get('claim_ids', []) + requirement.get('product_claim_ids', [])):
            return False
    if 'business_product' in target:
        from data_agent.agent.analysis_plan_contracts import DELIVERY_KINDS
        product = target['business_product']
        return isinstance(product, dict) and product.get('kind') in DELIVERY_KINDS
    # The legacy catalogue treats a verified scalar as a measurement, including
    # a public review view which intentionally omits its receipt proof graph.
    if not isinstance(claim.get('value'), (dict, list)):
        return True
    if target.get('tool') == 'analyze_time_series':
        proofs = claim.get('basis_refs', [])
        path = proofs[0].get('result_path', []) if proofs else []
        return len(path) == 1 and path[0] in {'trend', 'statistics', 'metrics', 'change_points', 'seasonality', 'aligned_rows'}
    return True


def accepted_render_rows(answer, kinds=None, *, visible=False):
    """Read the producer's accepted trace in saved order."""
    return (row for row in answer.get('render_trace', ())
            if row.get('disposition') == 'accepted'
            and (kinds is None or row.get('kind') in kinds)
            and (not visible or row.get('rendered_text')))


def continuation_requirement_identity(requirement):
    """Original duty identity, separate from offered execution candidates."""
    keys = ('id', 'text', 'source_turn', 'source_request', 'withdrawn', 'request_root',
        'answer_constraint', 'answer_style', 'necessary_scope',
        'business_request', 'business_continuation', 'required_business_effects', 'response_projection')
    identity = {key: deepcopy(requirement[key]) for key in keys if key in requirement}
    # Necessary definitions precede execution. Candidate product IDs change
    # when another legal producer runs and cannot redefine the original duty.
    # An old AA without a nonempty definition cannot guess that new duty;
    # empty optional projections retain their historical absent equivalent.
    for key in ('required_delivery_contracts', 'required_delivery_refs'):
        if requirement.get(key):
            identity[key] = deepcopy(requirement[key])
    business = requirement.get('business_context')
    if business is not None:
        identity['business_context'] = {key: deepcopy(business[key]) for key in (
            'owner_id', 'original_request', 'source_data_identities', 'effective_changes',
            'source_changes', 'scope_amendments', 'hypothesis_sets') if key in business}
    return identity


def public_inherited_answer(inherited):
    """Semantic view of host-verified inheritance, not reversible proof data.

    The full original reference, support spans/hashes and product manifest stay
    in HostSnapshot and the ReviewFrame-bound request. This view conveys which
    original duty was completed without asking a model to re-prove receipts.
    """
    reference = inherited['answer_ref']
    obligations = []
    for support in inherited['support']:
        for check in support.get('obligation_checks', []):
            row = {key: deepcopy(check[key]) for key in ('source','kind','outcome','reason') if key in check}
            if row not in obligations:
                obligations.append(row)
    return {'answer_id': reference['answer_id'], 'reply_id': inherited['reply_id'],
        'content_sha256': reference['content_sha256'], 'source_snapshot_digest': inherited['source_snapshot_digest'],
        'business_requirement_id': inherited['business_requirement_id'],
        'requirement_id': inherited['requirement_id'], 'source_turn': inherited['source_turn'],
        'outcome': deepcopy(inherited['outcome']), 'obligations': obligations}
