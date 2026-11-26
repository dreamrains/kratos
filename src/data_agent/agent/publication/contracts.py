"""Strict model draft and immutable host-owned publication snapshot."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any
import hashlib
import json
import re


SCHEMA = "answer_bindings.v4"
PURPOSES = frozenset({"knowledge", "interpretation", "limitation", "conditional_action"})
GAP_STATUSES = frozenset({"not_computed", "evidence_insufficient", "needs_confirmation", "failed"})
MAX_DRAFT_BYTES = 128_000
METADATA_RECEIPT_BINDINGS = {'list_data': 'catalog_binding', 'read_file': 'file_binding',
    'list_files': 'file_binding', 'list_skills': 'skills_binding'}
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


def _require_digest(value, code, reason):
    if not isinstance(value, str) or re.fullmatch(r'sha256:[0-9a-f]{64}', value) is None:
        raise ContractError(code, reason)


def _validate_gap(gap, reason, *, code='invalid_gap'):
    fields(gap, {'status', 'reason'})
    if gap['status'] not in GAP_STATUSES:
        raise ContractError(code, reason)
    text(gap['reason'])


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
    literal_evidence: str | None = None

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
    def finite_float(value):
        import math
        number = float(value)
        if not math.isfinite(number):
            raise ValueError('nonfinite')
        return number
    try:
        return json.loads(raw, object_pairs_hook=_pairs, parse_float=finite_float,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite")))
    except (ValueError, RecursionError) as exc:
        if isinstance(exc, ContractError):
            raise
        raise ContractError("invalid_json", "无法解析结构化终局协议。") from exc


def prior_delivery_records(requirement):
    """Read the current per-origin delivery records."""
    return requirement.get('prior_deliveries', [])


def prior_delivery_products(requirement):
    result = {}
    for origin in prior_delivery_records(requirement):
        for kind, identifiers in origin['products'].items():
            result.setdefault(kind, []).extend(identifiers)
    return {kind: list(dict.fromkeys(identifiers)) for kind, identifiers in result.items()}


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


def hypothesis_execution_context(part, contexts):
    """Resolve only the current snapshot's exact host-issued context reference."""
    if 'execution_context' in part:
        raise ContractError('hypothesis_execution_context', '当前合同不接受候选内嵌执行上下文。')
    reference = part.get('execution_context_ref')
    if reference is None:
        return None
    if (not isinstance(contexts, dict) or not isinstance(reference, str)
            or re.fullmatch(r'execution_context_(?:0|[1-9][0-9]*)', reference) is None
            or reference not in contexts or not isinstance(contexts[reference], dict)):
        raise ContractError('hypothesis_execution_context', '候选引用不属于同一快照的当前执行上下文。')
    return contexts[reference]


@dataclass(frozen=True, init=False)
class HostSnapshot:
    _encoded: str

    def __init__(self, *args, **kwargs):
        raise TypeError('Current snapshots must be constructed by freeze_host_snapshot.')


    @property
    def digest(self):
        return digest(self._encoded)

    def as_dict(self):
        return json.loads(self._encoded)

    def with_history_revision(self, revision):
        """Rebind only the journal revision after validating its exact extension."""
        if type(revision) is not int or revision < 0:
            raise ContractError('invalid_revision', '宿主 revision 必须为非负整数。')
        updated = object.__new__(HostSnapshot)
        object.__setattr__(updated, '_encoded', encode(dict(self.as_dict(), history_revision=revision)))
        object.__setattr__(updated, '_method_members', self._method_members)
        return updated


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


EFFECT_VALUE_GUIDANCE = ('effects.details_claim_refs的path精确定位从details取出的重复值，'
    '其完整值为同claim_id的claims原值；仅共享已由同一原回执证明的产出，不授予新来源或业务结论。')


def public_effect(effect, claims):
    """Share a declared program output already present as a verified claim."""
    value = deepcopy(effect)
    outputs = value.get('details', {}).get('outputs')
    if value.get('action') != 'run_python' or not isinstance(outputs, dict):
        return value
    references = []
    for claim in claims:
        bases = claim.get('basis_refs', [])
        if len(bases) != 1 or not isinstance(claim.get('value'), (dict, list)):
            continue
        proof = bases[0]
        path = proof.get('result_path', [])
        if (len(path) != 2 or path[0] != 'result_data' or not isinstance(path[1], str)
                or path[1] not in outputs or proof.get('tool_name') != 'run_python'
                or proof.get('receipt_id') != value.get('receipt_id')
                or proof.get('result_sha256') != value.get('result_sha256')
                or encode(proof.get('data_identities')) != encode(value.get('data_identities'))
                or encode(outputs[path[1]]) != encode(claim['value'])):
            continue
        references.append({'path': ['outputs', path[1]], 'claim_id': claim['id']})
        del outputs[path[1]]
    if references:
        value['details_claim_refs'] = references
    return value if references and len(encode(value))+len(EFFECT_VALUE_GUIDANCE)<len(encode(effect)) else deepcopy(effect)


def continuation_requirement_identity(requirement):
    """Original duty identity, separate from offered execution candidates."""
    keys = ('id', 'text', 'source_turn', 'source_request', 'withdrawn', 'request_root',
        'answer_constraint', 'answer_style', 'necessary_scope',
        'business_request', 'business_continuation', 'required_business_effects')
    identity = {key: deepcopy(requirement[key]) for key in keys if key in requirement}
    # Necessary definitions precede execution. Candidate product IDs change
    # when another legal producer runs and cannot redefine the original duty.
    # An old AA without a nonempty definition cannot guess that new duty;
    # empty optional projections retain their historical absent equivalent.
    for key in ('required_delivery_contracts', 'required_delivery_refs'):
        if requirement.get(key):
            identity[key] = deepcopy(requirement[key])
    if requirement.get('obligation_origins'):
        identity['obligation_origins']=[{key:deepcopy(value) for key,value in row.items() if key!='products'}
                                        for row in requirement['obligation_origins']]
    business = requirement.get('business_context')
    if business is not None:
        identity['business_context'] = {key: deepcopy(business[key]) for key in (
            'owner_id', 'original_request', 'source_data_identities', 'effective_changes',
            'source_changes', 'scope_amendments', 'hypothesis_sets') if key in business}
    return identity
