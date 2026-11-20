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

from .contracts import ContractError, METADATA_RECEIPT_BINDINGS, encode, text

MAX_RESULT_BYTES = 8_000_000


def read_chart_metadata(session_id, ref, expected_sha256):
    import json
    root = (get_config().sessions_resolved / session_id).resolve()
    full = (root / ref).resolve()
    if not ref.startswith("charts/") or full.parent != root / "charts" or full.suffix != ".json":
        raise ContractError("chart_metadata", "图表元数据引用越界。")
    raw = full.read_bytes()
    sha = "sha256:" + hashlib.sha256(raw).hexdigest()
    if sha != expected_sha256:
        raise ContractError("chart_metadata", "图表元数据字节已变化。")
    return json.loads(raw.decode("utf-8")), full


def load_execution_plan(context,receipt):
    """Read the original plan through its existing registered immutable artifact."""
    from data_agent.agent.analysis_plan_contracts import validate_analysis_plan_contract
    from data_agent.session.history import list_artifacts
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
    import re
    prefix = f'sessions/{context.session_id}/'
    seen_plan = (receipt.get('plan_id'), receipt.get('plan_sha256'))

    def registered_candidate(entry):
        reference = str(entry.get('path', '')).replace('\\', '/')
        if entry.get('type') != 'analysis_plan' or not reference.startswith(prefix+'analysis_flow/') or not entry.get('sha256'):
            return None
        path = reference[len(prefix):]
        resolve_artifact(session_id=context.session_id, artifact_id=entry['id'], path=path,
            kind='analysis_plan', description=entry.get('description', 'Original execution plan'),
            expected_sha256=entry['sha256'])
        return json.loads(read_artifact_bytes(context.session_id, path, entry['sha256']))

    artifacts = list_artifacts(context.session_id)
    locator = receipt.get('plan_artifact_locator')
    if (type(artifacts) is list and type(locator) is dict and set(locator) == {'id','path','type','sha256'}
            and all(type(value) is str for value in locator.values()) and locator['type'] == 'analysis_plan'
            and re.fullmatch(r'artifact_[0-9a-f]{24}', locator['id'])
            and re.fullmatch(re.escape(prefix) + r'analysis_flow/af_[0-9a-f]{40}\.json', locator['path'])
            and re.fullmatch(r'sha256:[0-9a-f]{64}', locator['sha256'])
            and all(type(row) is dict and type(row.get('id')) is str and type(row.get('path')) is str
                    for row in artifacts)):
        matching = [row for row in artifacts
                    if row['id'] == locator['id'] or row['path'].replace('\\','/') == locator['path']]
        if len(matching) == 1 and all(matching[0].get(k) == v for k, v in locator.items()):
            try:
                if plan := validate(registered_candidate(matching[0])):
                    return plan
            except (ValueError, OSError, KeyError, TypeError):
                pass

    deferred = []
    for entry in artifacts:
        if not isinstance(entry, dict):
            continue
        try:
            candidate = registered_candidate(entry)
            if not isinstance(candidate, dict):
                continue
            if (candidate.get('id'), candidate.get('plan_sha256')) == seen_plan:
                if plan := validate(candidate):
                    return plan
            else:
                deferred.append(entry)
        except (ValueError, OSError, KeyError, TypeError):
            continue
    for entry in deferred:
        try:
            if plan := validate(registered_candidate(entry)):
                return plan
        except (ValueError, OSError, KeyError, TypeError):
            continue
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
    from data_agent.agent.operation_effects import OPERATION_TOOLS
    nondata=operation and receipt.get("tool_name") in OPERATION_TOOLS and not receipt.get("data_identities") and not receipt.get("dataset_refs")
    nondata = nondata or isinstance(receipt.get(METADATA_RECEIPT_BINDINGS.get(receipt.get('tool_name'), '')), dict)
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
    from data_agent.agent.publication.source_scope import validate_filter_source_scope, filter_claim_current_identities
    from data_agent.agent.operation_effects import _validate_transform_result, operation_spec
    from data_agent.session.history import load_canonical_history
    from data_agent.agent.request_context import _source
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


def _input_binding(context, receipt):
    if receipt['tool_name'] != 'compare_periods':
        return None
    name = receipt['arguments']['name']
    return context.workspace._publication_comparison_input_binding(
        name, receipt['data_identities'][name])


from copy import deepcopy
from pathlib import Path
from data_agent.config import get_config
from data_agent.agent.publication.contracts import ContractError

def _chart_completion_binding(session_id, receipt, result, binding, *, producer_products=None):
    ref = result.get('chart_metadata_ref')
    if receipt.get('tool_name') != 'create_chart' or not ref:
        return {}
    sha = result.get('chart_metadata_sha256')
    metadata, full = read_chart_metadata(session_id, ref, sha)
    if any(metadata.get(key) != result.get(key) for key in ("correlation_audit", "observation_audit", "aggregation_audit", "completion_gap")):
        raise ContractError("chart_metadata", "图表范围与原回执不一致。")
    if result.get("artifact_path") != f"sessions/{session_id}/charts/{full.stem}.html":
        raise ContractError("chart_metadata", "图表回执与元数据文件不一致。")
    if metadata.get("filename") != full.with_suffix(".html").name:
        raise ContractError("chart_metadata", "图表元数据与图文件不一致。")
    identity = binding.get("data_identities", {}).get(metadata.get("dataset"), {})
    if identity and any(metadata.get("data_identity", {}).get(k) != identity.get(k) for k in ("version_id", "fingerprint")):
        raise ContractError("chart_metadata", "图表来源版本与回执不一致。")
    from data_agent.agent.context import get_current_context
    from data_agent.tools.visualization import verify_chart_product_evidence, _chart_source_matches
    context = get_current_context()
    level = metadata.get('publication_level')
    purpose = metadata.get('purpose')
    if (level not in {'exploratory', 'result_bound'}
            or 'publication_level' in result and result['publication_level'] != level
            or level != ('exploratory' if purpose == 'exploratory' else 'result_bound')
            or purpose not in {'exploratory', 'evidence', 'insight'}):
        raise ContractError('chart_evidence_binding_mismatch', '图表证据等级与原用途失配。')
    if level == 'result_bound':
        ids = metadata.get('evidence_ids', [])
        if not ids or context is None:
            raise ContractError('chart_evidence_binding_mismatch', '正式图缺少原证据绑定。')
        verify_chart_product_evidence(context, metadata, producer_products=producer_products)
        native = metadata.get('evidence_products', {})
        records = {r['id']: r for r in context.analysis_state.evidence_records}
        receipts = {r['id']: r for r in context.analysis_state.tool_receipts}
        if any(ref not in native and not any(_chart_source_matches(p, receipts.get(p.get('receipt_id'), {}),
                metadata.get('dataset'), identity, metadata.get('result_binding'))
                for p in records.get(ref, {}).get('result_bindings', [])) for ref in ids):
            raise ContractError('chart_evidence_binding_mismatch', '正式图的原证据与当前来源或结果失配。')
    args=receipt.get('arguments',{})
    # Preserve the existing raw nonmissing-column count proof in the original
    # chart verifier. A generic quality flag must not decide whether it runs.
    if (metadata.get('aggregation_audit',{}).get('method')=='count'
            and args.get('aggregation')=='count' and args.get('chart_type') in {'bar','line','stacked_bar','pie'}
            and args.get('scale_mode','') in {'','raw'}
            and not any(args.get(key) for key in ('result_ref','data_json','label_columns'))):
        name=args.get('data') or metadata.get('dataset')
        source=binding['data_identities'].get(name)
        if (context is None or context.session_id!=session_id or not source
                or not context.workspace._publication_chart_count_matches(name,source,args,metadata)):
            raise ContractError('chart_count_contract','原计数图的分组、有效计数或实际图值与原输入不一致。')
    return {"completion_gap": deepcopy(metadata.get("completion_gap")),
            "chart_binding": {"metadata_ref": ref, "metadata_sha256": sha, "result_sha256": binding["result_sha256"],
                              "publication_level": level}}

def _artifact_target(session_id, receipt, result, binding, *, producer_products=None):
    args = receipt.get('arguments', {})
    return {'dataset': args.get('name') or next(iter(binding['data_identities'])),
            'tool': receipt['tool_name'], 'parameters': deepcopy(args),
            'data_identities': deepcopy(binding['data_identities']), 'receipt_id': receipt['id'],
            **_chart_completion_binding(session_id, receipt, result, binding, producer_products=producer_products)}

def _registered_artifact(session_id, reference):
    root = (get_config().sessions_resolved / session_id).resolve()
    path = reference['path']
    parts = Path(path.replace("\\", "/")).parts
    full = root.joinpath(*parts[2:]) if parts[:2] == ('sessions', session_id) else get_config().sessions_resolved.parent / path
    relative = full.resolve().relative_to(root).as_posix()
    return resolve_artifact(session_id=session_id, artifact_id=reference['id'], path=relative,
        kind=reference.get('type', 'artifact'), description=reference.get('description') or full.name,
        expected_sha256=reference['sha256'])

def _product_trust_gaps(state, rows, *, read_proof):
    from data_agent.agent.artifact_refs import trust_delivery_gap

    for row in rows:
        if not row['data_identities'] or row.get('effect_ids'):
            continue
        scope = {'datasets': sorted(row['data_identities'])}
        for key in ('parameters', 'metrics'):
            if row[key]:
                scope[key] = row[key]
        if row['quantity'] is not None:
            scope['quantity'] = row['quantity']
        if gap := trust_delivery_gap(state, {'kind': row['kind'], 'scope': scope}, read_proof=read_proof):
            yield row, gap, scope

def verify_publication_artifacts(session_id, artifacts, *, receipt_original=None, producer_products=None,
                                 invalid=None):
    from data_agent.session.history import list_artifacts

    manifest = {}
    for row in list_artifacts(session_id) if artifacts else ():
        if row.get('source') != 'publication':
            manifest.setdefault(row['id'], []).append(row)
    checked_sources=set()
    for artifact in artifacts:
        try:
            records = manifest.get(artifact['id'], ())
            if len(records) != 1 or _registered_artifact(session_id, records[0]) != {
                    k: v for k, v in artifact.items() if k != 'target'}:
                raise ContractError('publication_artifact', '原产物登记已变化。')
            if target := artifact.get('target'):
                rid = target['receipt_id']
                context, receipt, result, binding = (receipt_original(rid) if receipt_original else
                                               load_receipt_result(session_id=session_id, receipt_id=rid))
                if rid not in (producer_products or {}):
                    for name,identity in binding['data_identities'].items():
                        key=(name,identity['version_id'],identity['fingerprint'])
                        if key not in checked_sources:
                            if not context.workspace._publication_persisted_identity_matches(name,identity):
                                raise ContractError('publication_artifact','产物的原数据内容或持久版本已变化。')
                            checked_sources.add(key)
                if result.get('artifact_path') != records[0]['path'] or target != _artifact_target(
                        session_id, receipt, result, binding, producer_products=producer_products):
                    raise ContractError('publication_artifact', '原产物的工具、参数、范围或路径已变化。')
        except (ValueError, OSError, KeyError, TypeError) as exc:
            if invalid is None:
                raise
            invalid[artifact['id']] = {'code': getattr(exc, 'code', 'publication_artifact'), 'reason': str(exc)}

def verify_publication_source_trust(state, rows):
    from data_agent.agent.artifact_refs import begin_collect_read_proof

    proof = begin_collect_read_proof(state, state.session_id)
    try:
        if next(_product_trust_gaps(state, rows, read_proof=proof), None) or not proof.finish():
            raise ContractError('source_trust_changed', '当前来源证明无法复核。')
    finally:
        proof.close()

def _filter_historical_producer_receipts(claims):
    """Only the added producer basis with no other current consumer qualifies."""
    from data_agent.agent.publication.source_scope import filter_claim_current_identities
    historical={};current=set()
    for claim in claims:
        selected = filter_claim_current_identities(claim)
        producer = claim['target']['source_scope']['producer_receipt_id'] if selected and len(selected) == 1 else None
        for basis in claim['basis_refs']:
            if basis['receipt_id']==producer:historical.setdefault(producer,claim)
            else:current.add(basis['receipt_id'])
    return {rid:claim for rid,claim in historical.items() if rid not in current}


def _snapshot_receipt_ids(host):
    return ({basis['receipt_id'] for claim in host['claims'] for basis in claim['basis_refs']}
            | {a['target']['receipt_id'] for a in host['artifacts'] if a.get('target', {}).get('receipt_id')}
            | {e['receipt_id'] for e in host.get('effects', [])})
