"""Exact receipt-field binding using the existing session result authority.

A returned field proves what a tool returned; it does not prove causality,
statistical inference or an externally validated forecast. Native adapters
must supply those method contracts before application cutover.
"""
from copy import deepcopy
import hashlib

from data_agent.agent.context import get_current_context
from data_agent.config import get_config
from data_agent.tools.file_ops import _safe_path
from data_agent.tools.result_reference import structured_result_digest, verify_result_binding

from .contracts import ContractError, encode, text

MAX_RESULT_BYTES = 8_000_000


def load_execution_plan(context,receipt):
    """Read the original plan through its existing registered immutable artifact."""
    from data_agent.agent.analysis_plan_contracts import validate_analysis_plan_contract
    from data_agent.session.history import list_artifacts
    from data_agent.config import get_config
    import json
    def validate(plan,requirements=None):
        if not isinstance(plan,dict):return None
        check=validate_analysis_plan_contract(deepcopy(plan),answer_requirements=requirements,requirement_revision=plan.get('requirement_revision'))
        return check.plan if check.ok and check.plan.get('id')==receipt.get('plan_id') and check.plan.get('plan_sha256')==receipt.get('plan_sha256') else None
    current=context.analysis_state.analysis_plan or {}
    if current.get('id')==receipt.get('plan_id') and current.get('plan_sha256')==receipt.get('plan_sha256'):
        checked = validate(current, context.analysis_state.answer_requirements)
        if checked:
            return checked
        # A real business operation can retire its owner. The registered exact
        # pre-operation artifact remains the execution authority, not live goals.
    own=get_config().sessions_resolved/context.session_id;prefix='sessions/'+context.session_id+'/'
    def registered_candidate(artifact):
        if not isinstance(artifact,dict):return None
        reference=str(artifact.get('path','')).replace('\\','/')
        if artifact.get('type')!='analysis_plan' or not reference.startswith(prefix+'analysis_flow/') or not artifact.get('sha256'):return None
        reference=reference[len(prefix):]
        resolve_artifact(session_id=context.session_id,artifact_id=artifact['id'],path=reference,kind='analysis_plan',description=artifact.get('description','Original execution plan'),expected_sha256=artifact['sha256'])
        raw=(own/reference).read_bytes()
        if len(raw)>MAX_RESULT_BYTES:
            raise ContractError('artifact_size','产物超过本次有界读取上限。')
        if 'sha256:'+hashlib.sha256(raw).hexdigest()!=artifact['sha256']:
            raise ContractError('artifact_digest','解析的原计划字节与登记摘要不一致。')
        return json.loads(raw)
    def hinted_artifact(artifacts):
        # Locator metadata only; never catches target I/O/validator exceptions.
        try:
            locator = receipt.get("plan_artifact_locator")
            if (type(artifacts) is not list or type(locator) is not dict
                    or set(locator) != {"id", "path", "type", "sha256"}
                    or any(type(locator[key]) is not str for key in locator)
                    or locator["type"] != "analysis_plan"
                    or not locator["id"].startswith("artifact_") or len(locator["id"]) != 33
                    or any(c not in "0123456789abcdef" for c in locator["id"][9:])):
                return None
            start = prefix + "analysis_flow/af_"
            if (not locator["path"].startswith(start) or not locator["path"].endswith(".json")
                    or len(locator["path"][len(start):-5]) != 40
                    or any(c not in "0123456789abcdef" for c in locator["path"][len(start):-5])
                    or not locator["sha256"].startswith("sha256:") or len(locator["sha256"]) != 71
                    or any(c not in "0123456789abcdef" for c in locator["sha256"][7:])
                    or any(type(row) is not dict or type(row.get("id")) is not str
                           or type(row.get("path")) is not str for row in artifacts)):
                return None
            matches = [row for row in artifacts
                       if all(row.get(key) == value for key, value in locator.items())]
            if (len(matches) != 1
                    or sum(row["id"] == locator["id"] for row in artifacts) != 1
                    or sum(row["path"].replace("\\", "/") == locator["path"] for row in artifacts) != 1):
                return None
            return matches[0]
        except Exception:
            # Failure of this optional metadata observation means legacy search.
            # Never swallow original manifest/target errors or BaseException.
            return None
    artifacts = list_artifacts(context.session_id)
    hinted = hinted_artifact(artifacts)
    if hinted is not None:
        try:
            plan = validate(registered_candidate(hinted))
            if plan:
                return plan
        except (ValueError, OSError, KeyError, TypeError):
            pass
    deferred=[]
    for artifact in artifacts:
        try:
            candidate=registered_candidate(artifact)
            if candidate is None:continue
            # Stored identities order the search only. The original complete
            # validator must independently reconstruct the receipt identity.
            if isinstance(candidate,dict) and candidate.get('id')==receipt.get('plan_id') and candidate.get('plan_sha256')==receipt.get('plan_sha256'):
                plan=validate(candidate)
                if plan:return plan
            else:
                deferred.append(artifact)
        except (ValueError,OSError,KeyError,TypeError):continue
    # Missing, stale or noncanonical headers retain the original complete
    # fallback. Recheck the listed entry, actual bytes and permissions; no positive
    # proof survives into another attempt, call, snapshot, publish or commit.
    for artifact in deferred:
        try:
            candidate=registered_candidate(artifact)
            if candidate is None:continue
            plan=validate(candidate)
            if plan:return plan
        except (ValueError,OSError,KeyError,TypeError):continue
    return {}


def _load_receipt_result_originals(*, session_id, receipt_id, operation=False):
    """Original common receipt/plan/path/byte integrity; no currentness waiver."""
    context = get_current_context()
    state = getattr(context,"analysis_state",None)
    if context is None or context.session_id != session_id or state is None:
        raise ContractError("result_session", "结果没有当前会话执行上下文。")
    matches = [r for r in state.tool_receipts if isinstance(r,dict) and r.get("id")==receipt_id]
    if len(matches)!=1:
        raise ContractError("result_receipt", "必须定位唯一成功工具回执。")
    receipt = matches[0]
    plan=load_execution_plan(context,receipt) if receipt.get('plan_id') and receipt.get('plan_sha256') else state.analysis_plan or {}
    if receipt.get('plan_id') and receipt.get('plan_sha256') and not plan:
        raise ContractError('execution_plan_binding','原执行计划及回执归属不能核定。')
    step=next((s for s in plan.get('method_plan',[])
               if s.get('step_id')==receipt.get('step_id')),None)
    if step is not None and 'method_parameters' in step:
        # The actual selected function parameters are owned by the original
        # pre-dispatch step. Rehashing a result cannot change that operation.
        if step.get('method')!=receipt.get('tool_name') or any(
                key not in receipt.get('arguments',{}) or encode(receipt['arguments'][key])!=encode(value)
                for key,value in step['method_parameters'].items()):
            raise ContractError('execution_parameter_binding','原回执参数与执行前所选原生方法不一致。')
    detail = receipt.get("detail_ref")
    if not isinstance(detail,dict) or not detail.get("path") or not detail.get("sha256"):
        raise ContractError("result_detail", "回执缺少精确结果文件及内容摘要。")
    from .native import OPERATION_TOOLS
    nondata=operation and receipt.get("tool_name") in OPERATION_TOOLS and not receipt.get("data_identities") and not receipt.get("dataset_refs")
    nondata = nondata or receipt.get("tool_name")=="list_data" and isinstance(receipt.get("catalog_binding"),dict)
    nondata = nondata or receipt.get("tool_name") in {"read_file","list_files"} and isinstance(receipt.get("file_binding"),dict)
    nondata = nondata or receipt.get("tool_name")=="list_skills" and isinstance(receipt.get("skills_binding"),dict)
    nondata = nondata or receipt.get("tool_name")=="list_mcp_servers" and isinstance(receipt.get("mcp_binding"),dict)
    identities = receipt.get("data_identities")
    if not isinstance(identities,dict) or not identities and not nondata or any(
        not isinstance(v,dict) or not v.get("version_id") or not v.get("fingerprint") for v in identities.values()
    ):
        raise ContractError("result_identity", "结果缺少精确数据身份。")
    declared = receipt.get("dataset_refs")
    if not isinstance(declared,list) or not declared and not nondata or not set(declared).issubset(identities):
        raise ContractError("result_read_scope", "结果未绑定完整数据读取范围。")
    path = _safe_path(detail["path"])
    if path.parent.name != "tool_outputs" or path.stat().st_size > MAX_RESULT_BYTES:
        raise ContractError("result_size", "结果文件位置无效或超过读取上限。")
    raw = path.read_bytes()
    byte_digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    if byte_digest != detail["sha256"]:
        raise ContractError("result_file_digest", "结果文件内容与回执摘要不一致。")
    return context, receipt, path, raw, step


def load_receipt_result(*, session_id, receipt_id, operation=False):
    """Default original fresh reader, including all original current checks."""
    context, receipt, _, raw, _ = _load_receipt_result_originals(
        session_id=session_id, receipt_id=receipt_id, operation=operation)
    detail = receipt['detail_ref']
    import json
    payload = json.loads(raw)
    binding = verify_result_binding(context, receipt, payload, detail["path"], structured_result_digest(payload))
    if isinstance(payload,dict) and (payload.get("error_type") or isinstance(payload.get("error"),str) and payload["error"]):
        raise ContractError("failed_result", "失败工具结果不能形成已核事实。")
    return context, receipt, payload, binding


def load_filter_historical_basis(claim, receipt_id):
    """Only a child-self claim's exact added filter provenance is historical.

    This returns original receipt metadata, never parent-current authority.
    Default fresh result loading and all other proof kinds remain unchanged.
    """
    import json
    from .native import validate_filter_source_scope, filter_claim_current_identities, _validate_transform_result, operation_spec
    from data_agent.session.history import load_canonical_history
    from .requirements import _source
    proof = validate_filter_source_scope(claim)
    child = proof['child_dataset'] if proof else None
    if (proof is None or receipt_id != proof['producer_receipt_id']
            or filter_claim_current_identities(claim) != {child: proof['child_data_identity']}):
        raise ContractError('filter_historical_basis', '仅真实子表全表请求可读取这一个历史筛选来源。')
    context, receipt, path, raw, step = _load_receipt_result_originals(
        session_id=proof['session_id'], receipt_id=receipt_id, operation=True)
    if (not path.resolve().is_relative_to((get_config().sessions_resolved / proof['session_id'] / 'tool_outputs').resolve())
            or receipt['detail_ref'] != proof['producer_detail_ref']
            or receipt.get('tool_name') != 'transform_data' or receipt.get('arguments', {}).get('operation') != 'filter'
            or not receipt.get('plan_id') or not receipt.get('plan_sha256') or not receipt.get('step_id')
            or not isinstance(step, dict) or step.get('method') != 'transform_data'):
        raise ContractError('filter_historical_basis', '历史筛选来源没有精确原计划、回执或本会话原件。')
    payload = json.loads(raw)
    if isinstance(payload,dict) and (payload.get("error_type") or isinstance(payload.get("error"),str) and payload["error"]):
        raise ContractError("failed_result", "失败工具结果不能形成已核事实。")
    result_sha = structured_result_digest(payload)
    if result_sha != receipt.get('structured_result_sha256') or result_sha != proof['producer_result_sha256']:
        raise ContractError('filter_historical_basis', '历史筛选结构化原件摘要与原回执不一致。')
    identities = receipt['data_identities']
    source = proof['source_dataset']
    before = receipt.get('operation_binding', {})
    spec = operation_spec('transform_data', receipt['arguments'])
    declared = [d for d in step.get('required_deliveries', [])
                if d.get('id') in receipt.get('required_delivery_ids', []) and d.get('kind') == 'operation'
                and d.get('scope', {}).get('operation') == spec]
    if (not declared or before.get('session_id') != context.session_id or before.get('permission_scope') != 'current_task_dataset'
            or before.get('operation') != spec
            or before.get('source_data_identities') != {source: proof['source_data_identity']}
            or identities.get(source) != proof['source_data_identity'] or identities.get(child) != proof['child_data_identity']
            or payload.get('dataset') != child or payload.get('parameters', {}).get('condition') != proof['condition']
            or child in before.get('existing_objects', [])):
        raise ContractError('filter_historical_basis', '历史筛选原参数、原权限或真实直接父子身份失配。')
    state = context.analysis_state
    describes = [r for r in state.tool_receipts if r.get('id') == claim['basis_refs'][0]['receipt_id']]
    if len(describes) != 1 or describes[0].get('tool_name') != 'describe_dataset':
        raise ContractError('filter_historical_basis', '历史来源没有唯一原描述消费者。')
    roots = []
    history = load_canonical_history(context.session_id)
    for bound in (receipt, describes[0]):
        found = [r for r in state.answer_requirements if r.get('id') == bound.get('request_requirement_id')
                 and r.get('request_root') and r['id'] in bound.get('requirement_ids', [])]
        if len(found) != 1 or _source(history, found[0]['source_message_ref']) != found[0]['original_text']:
            raise ContractError('filter_historical_basis', '原生产者/消费者的规范请求归属不可核。')
        roots.append(found[0])
    business = roots[0].get('business_requirement_id')
    if not business or roots[1].get('business_requirement_id') != business:
        raise ContractError('filter_historical_basis', '历史筛选不能跨原业务借用。')
    if (not context.workspace._receipt_identity_matches(child, proof['child_data_identity'])
            or not context.workspace._publication_persisted_identity_matches(child, proof['child_data_identity'])):
        raise ContractError('filter_historical_basis', '当前子表自身版本或持久原件不可核。')
    binding = {'receipt_id': receipt_id, 'result_ref': receipt['detail_ref']['path'],
               'result_sha256': result_sha, 'data_identities': deepcopy(identities)}
    _validate_transform_result(receipt, payload, binding)
    return context, receipt, payload, binding


def source_limitations(binding, limitations):
    """Keep verified source provenance on every closed factual product."""
    result=list(limitations)
    if any(origin.get('kind')=='session_generated'
           for identity in binding['data_identities'].values()
           for origin in identity.get('source_origins',[])):
        result.append('包含会话生成文件来源；仅描述该探索输入，未证明其代表原上传源或完整保留原记录')
    return list(dict.fromkeys(result))


def resolve_result_claim(*, session_id, receipt_id, claim_id, label, result_path,
                         unit=None, scope=None, limitations=()):
    original = load_receipt_result(session_id=session_id, receipt_id=receipt_id)
    return _result_claim(*original, claim_id=claim_id, label=label, result_path=result_path,
                         unit=unit, scope=scope, limitations=limitations)


def _result_claim(context, receipt, payload, binding, *, claim_id, label, result_path,
                  unit=None, scope=None, limitations=()):
    identities = binding["data_identities"]
    if not isinstance(result_path,(list,tuple)) or not result_path or len(result_path)>16:
        raise ContractError("result_field_path", "需要具体的有界结果字段路径。")
    value = payload
    for key in result_path:
        if isinstance(value,dict) and isinstance(key,str) and key in value:
            value = value[key]
        elif isinstance(value,list) and type(key) is int and 0<=key<len(value):
            value = value[key]
        else:
            raise ContractError("result_field", "指定结果字段不存在或类型不匹配。")
    # Reject NaN/Infinity and keep a detached, lossless JSON value.
    encode(value)
    scope = dict(scope or {})
    dataset = scope.get("dataset")
    if dataset is None and len(identities)==1:
        dataset = next(iter(identities))
    if dataset not in identities:
        raise ContractError("result_dataset", "结果字段必须绑定具体来源数据。")
    return {"id":text(claim_id,limit=128),"label":text(label),"value":deepcopy(value),"unit":unit,
            "scope":{"dataset":dataset,"population":scope.get("population", "当前工具读取范围"),
                     "time_scope":scope.get("time_scope", ""),"grain":scope.get("grain", "")},
            "limitations":source_limitations(binding,list(limitations) or ["仅描述已执行工具输出，未授予因果或外部验证强度"]),
            "basis_refs":[{"receipt_id":receipt["id"],"session_id":context.session_id,"tool_name":receipt["tool_name"],
                           "result_sha256":binding["result_sha256"],"data_identities":deepcopy(identities),
                           "result_path":list(result_path)}]}


def read_artifact_bytes(session_id, path, expected_sha256):
    """Read the exact bounded bytes of a registered same-session artifact."""
    from data_agent.session.artifact_paths import resolve_reference
    cfg = get_config()
    resolved = resolve_reference(path, project=cfg.project_resolved, sessions=cfg.sessions_resolved, session_id=session_id)
    own = (cfg.sessions_resolved / session_id).resolve()
    if not resolved.is_relative_to(own) or not resolved.is_file():
        raise ContractError("artifact_scope", "产物不是当前会话中的真实文件。")
    with resolved.open('rb') as file:
        raw = file.read(MAX_RESULT_BYTES + 1)
    if len(raw) > MAX_RESULT_BYTES:
        raise ContractError("artifact_size", "产物超过本次有界读取上限。")
    if "sha256:" + hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ContractError("artifact_digest", "产物文件与登记的字节摘要不一致。")
    return raw


def resolve_artifact(*, session_id, artifact_id, path, kind, description, expected_sha256, with_bytes=False):
    """Verify a host-registered artifact, never a model-created path or digest."""
    context = get_current_context()
    if context is None or context.session_id != session_id:
        raise ContractError("artifact_session", "产物没有当前会话执行上下文。")
    reference = text(path).replace("\\", "/")
    raw = read_artifact_bytes(session_id, reference, expected_sha256)
    artifact = {"id":text(artifact_id,limit=128),"session_id":session_id,"path":reference,
            "type":text(kind,limit=128),"description":text(description),"sha256":expected_sha256}
    return (artifact, raw) if with_bytes else artifact


def artifact_identity_matches(session_id,reference):
    """Boolean equality for an accepted source artifact, including after restart."""
    try:
        if reference['session_id'] != session_id:
            return False
        read_artifact_bytes(session_id, reference['path'], reference['sha256'])
        return True
    except (OSError,ValueError,KeyError,TypeError): return False
