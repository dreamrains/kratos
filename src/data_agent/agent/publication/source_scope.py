"""Exact source/version/range proofs shared by facts and current domain validation."""
from copy import deepcopy
from data_agent.agent.publication.contracts import ContractError, encode, digest, fields, text

def row_scope_contains(container, actual, *, reference_date=None):
    """Containment of producer-owned date ranges, without request-language parsing."""
    if container is None:
        return True
    if not isinstance(container, dict) or not isinstance(actual, dict):
        return False
    import pandas as pd
    import re
    from data_agent.tools._utils import calendar_period_bounds,parse_period_range
    def interval(start,end):
        lower,upper=pd.Timestamp(start),pd.Timestamp(end)
        if pd.isna(lower) or pd.isna(upper) or lower>upper:return None
        # Date-only boundaries use the existing whole-calendar-day contract.
        # An explicit clock boundary remains an instant, including midnight.
        if re.fullmatch(r'(?:[0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2}|[0-9]{8})',str(end).strip()):
            upper=calendar_period_bounds(upper,upper)[1]-pd.Timedelta(nanoseconds=1)
        return lower,upper
    def period(value):
        if not isinstance(value,str):return None
        if value.count('~')!=1:
            if reference_date is None:return None
            parsed=parse_period_range(value,pd.Timestamp(reference_date))
            if not parsed:return None
            lower,next_day=calendar_period_bounds(*parsed)
            return lower,next_day-pd.Timedelta(nanoseconds=1)
        return interval(*value.split('~'))
    def intervals(scope):
        if 'period_a' in scope or 'period_b' in scope:
            parsed=[period(scope[key]) for key in ('period_a','period_b') if key in scope]
            return parsed if all(parsed) else None
        if {'start_date','end_date'}.issubset(scope):
            parsed=interval(scope['start_date'],scope['end_date'])
            return [parsed] if parsed else None
        return None
    try:
        allowed, wanted = intervals(container), intervals(actual)
        if not allowed or not wanted or any(a is None or b is None or a > b for a,b in [*allowed,*wanted]):
            return False
        expected_column = container.get('filters', {}).get('date_column')
        if expected_column and actual.get('filters', {}).get('date_column') != expected_column:
            return False
        # A union remains a union; a gap cannot be authorized by its endpoints.
        merged=[]
        for start,end in sorted(allowed):
            if merged and start <= merged[-1][1] + pd.Timedelta(nanoseconds=1):
                merged[-1]=(merged[-1][0],max(merged[-1][1],end))
            else:
                merged.append((start,end))
        return all(any(lo <= start <= end <= hi for lo,hi in merged) for start,end in wanted)
    except (ValueError, TypeError, KeyError, OverflowError):
        return False

def frame_row_scope_contains(frame, scope, *, reference_date=None):
    """Check every actual dated row, preserving holes in a permitted union."""
    import pandas as pd
    column=scope.get('filters',{}).get('date_column')
    if frame is None or column not in frame:return False
    if frame.empty:return row_scope_contains(scope,scope,reference_date=reference_date)
    dates=pd.to_datetime(frame[column],errors='coerce')
    if not dates.notna().all():return False
    if reference_date is None:reference_date=dates.max().normalize()
    if not row_scope_contains(scope,scope,reference_date=reference_date):return False
    return all(row_scope_contains(scope,{'start_date':value.isoformat(),'end_date':value.isoformat(),
        'filters':{'date_column':column}},reference_date=reference_date) for value in dates.drop_duplicates())


def file_parameter_schema():
    """The same pure file-range parameter types for declarations and receipts."""
    bounded = {'type': 'string', 'minLength': 1, 'maxLength': 2048, 'pattern': r'\S'}
    return {'file_scope': {'const': 'current_readable'}, 'file_output': {'enum': ['content', 'entries']},
        'file_path': dict(bounded), 'file_pattern': dict(bounded), 'file_offset': {'type': 'integer', 'minimum': 0},
        'file_limit': {'type': ['integer', 'null'], 'minimum': 1},
        'file_max_chars': {'type': 'integer', 'minimum': 1, 'maximum': 2000},
        'file_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'}}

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
    if any(not isinstance(raw[k],list) or any(not isinstance(n,str) or not n for n in raw[k]) or sorted(set(raw[k]))!=raw[k] for k in ("allowed_datasets",)):
        raise ContractError("catalog_scope","目录授权范围无效。")
    if any(not isinstance(v,str) for k,v in raw.items() if k not in {"allowed_datasets"}):
        raise ContractError("catalog_scope","目录授权范围类型无效。")
    scope=WorkspaceScopeSnapshot(**raw)
    if value["session_id"]!=session_id or raw["session_id"]!=session_id or scope.phase not in {"idle","execution"} or scope.fingerprint!=value["scope_fingerprint"]:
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
    from jsonschema import Draft7Validator
    errors = list(Draft7Validator({'type': 'object', 'additionalProperties': False,
                                  'properties': file_parameter_schema()}).iter_errors(params))
    if errors:
        error = errors[0]
        raise ContractError('business_parameters', '/'.join(map(str, error.path)) + ': ' + error.message,
                            path=['parameters', *error.path])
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
    if value["schema_version"]!="skills_catalog_binding.v2" or value["session_id"]!=session_id or value["permission_scope"]!="static_method_materials":
        raise ContractError("skills_scope","方法材料目录缺少当前会话及受控静态来源绑定。")
    if not isinstance(value["directories"],list) or not isinstance(value["files"],list):raise ContractError("skills_scope","Skills目录范围格式无效。")
    for row in value["directories"]:
        fields(row,{"path","exists"});text(row["path"],limit=4096)
        if type(row["exists"]) is not bool:raise ContractError("skills_scope","Skills目录存在状态无效。")
    for row in value["files"]:
        fields(row,{"path","sha256"});text(row["path"],limit=4096)
    for sha in [value["snapshot_sha256"],*[r["sha256"] for r in value["files"]]]:
        _require_digest(sha, 'skills_digest', 'Skills目录/文件摘要无效。')
    return value



from copy import deepcopy

def _scope_subset(container, wanted):
    """Locate a typed subset; return its full existing constraints for display."""
    def contains(actual, expected):
        return (isinstance(actual,dict) and all(k in actual and contains(actual[k],v) for k,v in expected.items())
                if isinstance(expected,dict) else actual==expected)
    if any(not set(wanted.get(k,[])).issubset(container.get(k,[])) for k in ('datasets','metrics')):return None
    if any(not contains(container.get(k),v) for k,v in wanted.items() if k not in {'datasets','metrics'}):return None
    result=deepcopy(container)
    for key in ('datasets','metrics'):
        if key in wanted:result[key]=deepcopy(wanted[key])
    _retain_scope_metric_parameters(result)
    return result



def _retain_scope_metric_parameters(scope):
    if 'metrics' not in scope:
        return
    params = scope.get('parameters', {})
    for key in ('source_unit_columns', 'formula_unit_columns', 'comparison_formulas'):
        if key in params:
            params[key] = {k: v for k, v in params[key].items() if k in scope['metrics']}
