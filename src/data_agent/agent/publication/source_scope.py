"""Exact source/version/range proofs shared by facts and current domain validation."""
from copy import deepcopy
from data_agent.agent.publication.contracts import ContractError, encode, digest, fields, text
from data_agent.agent.publication.facts import load_receipt_result

def validate_filter_source_scope(claim):
    """Pure structural validation; actual originals are re-read at fresh fences."""
    target = claim.get('target', {})
    proof = target.get('source_scope')
    if proof is None:
        return None
    from data_agent.tools.data_transform import literal_date_filter_scope
    fields(proof, {'schema', 'session_id', 'source_dataset', 'source_data_identity', 'child_dataset',
        'child_data_identity', 'producer_receipt_id', 'producer_result_sha256', 'producer_detail_ref',
        'condition', 'condition_sha256', 'date_column', 'lower', 'upper', 'inclusive_lower', 'inclusive_upper', 'parameters'})
    if proof['schema'] != 'native_filter_scope.v1' or target.get('tool') != 'describe_dataset':
        raise ContractError('filter_scope', '日期范围证明必须来自原描述及原单源筛选。')
    parsed = literal_date_filter_scope({'name': proof['source_dataset'], 'operation': 'filter', 'condition': proof['condition']})
    if (parsed is None or proof['condition_sha256'] != digest(proof['condition'])
            or parsed['date_column'] != proof['date_column'] or parsed['parameters'] != proof['parameters']
            or proof['lower'] != proof['parameters']['start_date'] or proof['upper'] != proof['parameters']['end_date']
            or proof['inclusive_lower'] is not True or proof['inclusive_upper'] is not True):
        raise ContractError('filter_scope', '日期范围证明与真实字面条件不一致。')
    source, child = proof['source_dataset'], proof['child_dataset']
    si, ci = proof['source_data_identity'], proof['child_data_identity']
    if (source == child or not isinstance(si, dict) or not isinstance(ci, dict)
            or not si.get('version_id') or not ci.get('version_id')
            or ci.get('parent_version_ids') != [si['version_id']]
            or ci.get('source_fingerprint') != si.get('fingerprint') or ci.get('source_origins') != si.get('source_origins')):
        raise ContractError('filter_scope', '筛选来源和实际直接子版本不一致。')
    refs = claim.get('basis_refs', [])
    if (not refs or refs[0].get('tool_name') != 'describe_dataset'
            or refs[0].get('session_id') != proof['session_id'] or refs[0].get('data_identities') != {child: ci}
            or target.get('parameters', {}).get('name') != child):
        raise ContractError('filter_scope', '描述原回执没有读取该真实子表。')
    producers = [ref for ref in refs if ref.get('receipt_id') == proof['producer_receipt_id']]
    if (len(producers) != 1 or producers[0].get('session_id') != proof['session_id']
            or producers[0].get('tool_name') != 'transform_data'
            or producers[0].get('result_sha256') != proof['producer_result_sha256']
            or producers[0].get('result_path') != ['parameters', 'condition']
            or producers[0].get('data_identities', {}).get(source) != si
            or producers[0].get('data_identities', {}).get(child) != ci):
        raise ContractError('filter_scope', '筛选证明没有真实原生产者的完整来源。')
    fields(proof['producer_detail_ref'], {'path', 'sha256'})
    for value in (proof['session_id'], source, child, proof['producer_receipt_id'], proof['producer_result_sha256'],
                  proof['producer_detail_ref']['path'], proof['producer_detail_ref']['sha256']):
        text(value)
    return proof

def project_filter_claim_subject(claim, scope, expected):
    """Select one existing claim's parent-window view from an actual host need."""
    proof = validate_filter_source_scope(claim)
    if proof is None or claim.get('derivation', {}).get('operator') == 'inclusive_calendar_days':
        return None
    parent, child = proof['source_dataset'], proof['child_dataset']
    product = claim['target'].get('business_product', {})
    if (not set(scope.get('metrics', [])).issubset(product.get('metrics', []))
            or scope.get('quantity', product.get('quantity')) != product.get('quantity')):
        return None
    child_parameters = {k: deepcopy(v) for k, v in product['parameters'].items()
                        if k not in {'start_date', 'end_date', 'filters'}}
    if scope.get('datasets') == [child] and expected.get(child) == proof['child_data_identity']:
        if any(child_parameters.get(key) != value for key, value in scope.get('parameters', {}).items()):
            return None
        selected = deepcopy(claim)
        selected['target'].update(dataset=child, subject_data_identities={child: deepcopy(proof['child_data_identity'])})
        selected['target']['business_product']['parameters'] = child_parameters
        if claim['scope']['dataset'] != child:
            selected['scope'].update(dataset=child, population='实际筛选子表全部记录（原来源 ' + parent + '）')
        return selected
    if scope.get('datasets') != [parent] or expected.get(parent) != proof['source_data_identity']:
        return None
    required = scope.get('parameters', {})
    if any(required.get(key) != value for key, value in proof['parameters'].items()):
        return None
    # Unit/method selectors already present on this true child remain exact.
    parameters = child_parameters
    parameters.update(deepcopy(proof['parameters']))
    if any(parameters.get(key) != value for key, value in required.items()):
        return None
    projected = deepcopy(claim)
    projected['target'].update(dataset=parent, subject_data_identities={parent: deepcopy(proof['source_data_identity'])})
    projected['target']['business_product']['parameters'] = parameters
    projected['scope'].update(dataset=parent, population='原来源经实际筛选子表 ' + child + ' 覆盖的闭区间全部记录',
                              time_scope=encode({'parameters': deepcopy(proof['parameters'])}))
    return projected

def revalidate_filter_source_scope(claim):
    """Fresh original receipt, permission, full source/child and predicate fence."""
    proof = validate_filter_source_scope(claim)
    if proof is None:
        return None
    from data_agent.agent.context import get_current_context
    from data_agent.agent.artifact_refs import verified_filter_scope_producer
    context = get_current_context()
    if context is None or context.session_id != proof['session_id']:
        raise ContractError('filter_scope_current', '筛选证明没有本次真实会话上下文。')
    receipts = [r for r in context.analysis_state.tool_receipts if r.get('id') == claim['basis_refs'][0]['receipt_id']]
    if (len(receipts) != 1 or receipts[0].get('tool_name') != 'describe_dataset'
            or receipts[0].get('arguments') != claim['target']['parameters']):
        raise ContractError('filter_scope_current', '描述原回执不再唯一可核。')
    _, _, _, binding = load_receipt_result(session_id=context.session_id, receipt_id=receipts[0]['id'])
    if (binding['data_identities'].get(proof['child_dataset']) != proof['child_data_identity']
            or binding['result_sha256'] != claim['basis_refs'][0]['result_sha256']):
        raise ContractError('filter_scope_current', '描述来源版本或实际原件已经变化。')
    child = proof['child_dataset']
    current_identities = filter_claim_current_identities(claim)
    if current_identities == {child: proof['child_data_identity']}:
        # A genuine child whole-table request does not assert that its parent
        # is still the current source/window. Retain its original own-source
        # fresh guarantees; this branch returns no parent range authority.
        if (not context.workspace._receipt_identity_matches(child, proof['child_data_identity'])
                or not context.workspace._publication_persisted_identity_matches(child, proof['child_data_identity'])):
            raise ContractError('filter_scope_current', '子表自身版本或持久原件无法重新核定。')
        from data_agent.agent.publication.facts import load_filter_historical_basis
        load_filter_historical_basis(claim, proof['producer_receipt_id'])
        return None
    filtered, actual = verified_filter_scope_producer(context, proof['child_dataset'], receipts[0])
    if not filtered or actual != proof:
        raise ContractError('filter_scope_current', '原筛选条件、完整来源/子表、原件或权限无法重新核定。')
    return actual

def filter_claim_current_identities(claim):
    """Actual host-selected subject, never a caller-supplied freshness flag."""
    proof = validate_filter_source_scope(claim)
    if proof is None:
        return None
    target, scope = claim['target'], claim['scope']
    parent, child = proof['source_dataset'], proof['child_dataset']
    parameters = target['business_product']['parameters']
    if (target['dataset'] == scope['dataset'] == child
            and target.get('subject_data_identities') == {child: proof['child_data_identity']}
            and not any(key in parameters for key in ('start_date', 'end_date', 'filters'))):
        return {child: deepcopy(proof['child_data_identity'])}
    if (target['dataset'] == scope['dataset'] == parent
            and target.get('subject_data_identities') == {parent: proof['source_data_identity']}
            and all(parameters.get(key) == value for key, value in proof['parameters'].items())
            and scope['time_scope'] == encode({'parameters': proof['parameters']})):
        return {parent: deepcopy(proof['source_data_identity']), child: deepcopy(proof['child_data_identity'])}
    raise ContractError('filter_scope_subject', '筛选事实没有精确的实际子表或原来源闭区间对象。')


from copy import deepcopy
from data_agent.agent.publication.contracts import ContractError, _require_digest, digest, encode, fields, text, validate_product_subject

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
    _require_digest(value['snapshot_sha256'], 'catalog_digest', '目录快照摘要无效。')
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
    from data_agent.agent.publication.deliveries import validate_business_scope
    validate_business_scope({"datasets":[],"parameters":params},required=True,metadata=True)
    permission=value["permission_scope"];fields(permission,{"session_id","project_root","sessions_root","artifact_dirs"})
    if permission["session_id"]!=session_id or not isinstance(permission["artifact_dirs"],list) or any(not isinstance(v,str) for v in permission["artifact_dirs"]):raise ContractError("file_scope","文件权限不属于当前会话。")
    for k in ("project_root","sessions_root"):text(permission[k],limit=4096)
    text(value["canonical_path"],limit=4096)
    try:datetime.fromisoformat(value["captured_at"])
    except (ValueError,TypeError):raise ContractError("file_scope","文件枚举时点无效。")
    _require_digest(value['snapshot_sha256'], 'file_scope', '文件快照摘要无效。')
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
        _require_digest(sha, 'skills_digest', 'Skills目录/文件摘要无效。')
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
        _require_digest(sha, 'mcp_digest', 'MCP目录/配置/进程快照摘要无效。')
    return value
