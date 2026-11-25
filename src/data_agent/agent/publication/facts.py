"""Exact receipt-field binding using the existing session result authority.

A returned field proves what a tool returned; it does not prove causality,
statistical inference or an externally validated forecast. Native adapters
must supply those method contracts before application cutover.
"""
import data_agent.agent.operation_contracts as _owner_data_agent_agent_operation_contracts
from copy import deepcopy
from pathlib import Path
import hashlib

from data_agent.agent.context import get_current_context
from data_agent.config import get_config
from data_agent.tools.file_ops import _safe_path
from data_agent.tools.result_reference import structured_result_digest, verify_result_binding

from data_agent.agent.publication.contracts import ContractError, METADATA_RECEIPT_BINDINGS, encode, text, fields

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


def load_execution_binding(context, receipt):
    """Verify the immutable original of this receipt's actual dispatch."""
    import json
    ref=receipt.get('execution_binding_ref')
    if not isinstance(ref,dict) or set(ref)!={'path','sha256'}:
        raise ContractError('execution_dispatch_binding','原回执缺少实际派发原件。')
    root = (get_config().sessions_resolved / context.session_id).resolve()
    path = (root / ref['path']).resolve()
    if (path.parent != root / 'tool_outputs' or not ref['path'].startswith('tool_outputs/')
            or path.stat().st_size > MAX_RESULT_BYTES):
        raise ContractError('execution_dispatch_binding','实际派发原件位置或大小无效。')
    raw=path.read_bytes()
    if 'sha256:'+hashlib.sha256(raw).hexdigest()!=ref['sha256']:
        raise ContractError('execution_dispatch_binding','实际派发原件已变化。')
    original=json.loads(raw)
    from data_agent.tools.registry import registry
    definition=registry.get(receipt.get('tool_name'))
    try:actual=definition.effective_arguments(receipt.get('arguments')) if definition is not None else None
    except (ValueError,TypeError):actual=None
    if (not isinstance(original,dict) or original.get('session_id')!=context.session_id
            or original.get('method')!=receipt.get('tool_name')
            or actual is None or encode(original.get('method_parameters'))!=encode(actual)
            or any(encode(receipt.get(key))!=encode(value) for key,value in original.items())):
        raise ContractError('execution_parameter_binding','原回执与实际派发方法、参数、来源或权限不一致。')
    return original


def execution_parameter_texts(context, host):
    """Optional literal sources from admitted products' exact dispatches.

    Admission/currentness belongs to the product owner. This reads only those
    calls' actual parameters, never arbitrary strings in the host snapshot.
    A string records an execution input, not a result or executed branch.
    """
    from .contracts import digest
    receipts = {row['id']: row for row in context.analysis_state.tool_receipts}
    originals, result = {}, []

    def strings(value, path):
        if len(path) > 16:
            return
        if isinstance(value, str) and value:
            yield path, value
        elif isinstance(value, dict):
            for key, child in sorted(value.items()):
                yield from strings(child, path + [key])
        elif isinstance(value, list):
            for index, child in enumerate(value):
                yield from strings(child, path + [index])

    for kind, key in (('claim', 'claims'), ('artifact', 'artifacts'), ('effect', 'effects')):
        for product in host.get(key, ()):
            product_sha256 = digest(encode(product))
            bases = product.get('basis_refs', ()) if kind == 'claim' else [
                product.get('target', {}) if kind == 'artifact' else product]
            for basis in bases:
                rid = basis.get('receipt_id')
                receipt = receipts.get(rid)
                if (not receipt or receipt.get('session_id') != context.session_id
                        or basis.get('result_sha256') != receipt.get('structured_result_sha256')):
                    continue
                if rid not in originals:
                    try:
                        originals[rid] = load_execution_binding(context, receipt)
                    except (OSError, ValueError, KeyError, TypeError):
                        originals[rid] = None
                original = originals[rid]
                if original is None:
                    continue
                for path, value in strings(original['method_parameters'], []):
                    result.append({'text': value, 'origin': {
                        'product_kind': kind, 'product_ref': product['id'],
                        'product_sha256': product_sha256, 'session_id': context.session_id,
                        'receipt_id': rid, 'method': original['method'], 'parameter_path': path,
                        'execution_binding_ref': deepcopy(receipt['execution_binding_ref']),
                        'result_sha256': receipt['structured_result_sha256']}})
    return result




def _load_receipt_result_originals(*, session_id, receipt_id, operation=False, context=None):
    """Original receipt/dispatch/path/byte integrity; no currentness waiver."""
    context = get_current_context() if context is None else context
    state = getattr(context,"analysis_state",None)
    if context is None or context.session_id != session_id or state is None:
        raise ContractError("result_session", "结果没有当前会话执行上下文。")
    matches = [r for r in state.tool_receipts if isinstance(r,dict) and r.get("id")==receipt_id]
    if len(matches)!=1:
        raise ContractError("result_receipt", "必须定位唯一成功工具回执。")
    receipt = matches[0]
    dispatch=load_execution_binding(context,receipt)
    # The caller requests an operation original, not data authority. Its exact
    # pre-dispatch binding proves this receipt's operation/session; the effect
    # owner validates the closed operation contract after the bytes are read.
    before = receipt.get('operation_binding')
    nondata = (operation and isinstance(before, dict)
        and before.get('session_id') == session_id
        and isinstance(before.get('operation'), dict)
        and before['operation'].get('action') == receipt.get('tool_name')
        and not receipt.get('data_identities') and not receipt.get('dataset_refs'))
    nondata = nondata or isinstance(receipt.get(METADATA_RECEIPT_BINDINGS.get(receipt.get('tool_name'), '')), dict)
    identities = receipt.get("data_identities")
    if not isinstance(identities,dict) or not identities and not nondata or any(
        not isinstance(v,dict) or not v.get("version_id") or not v.get("fingerprint") for v in identities.values()
    ):
        raise ContractError("result_identity", "结果缺少精确数据身份。")
    declared = receipt.get("dataset_refs")
    if not isinstance(declared,list) or not declared and not nondata or not set(declared).issubset(identities):
        raise ContractError("result_read_scope", "结果未绑定完整数据读取范围。")
    path,raw=_read_receipt_detail(session_id,receipt)
    return context, receipt, path, raw, dispatch


def _read_receipt_detail(session_id,receipt):
    """Read original result bytes; this alone provides no data/fact authority."""
    detail=receipt.get('detail_ref')
    if not isinstance(detail,dict) or not detail.get('path') or not detail.get('sha256'):
        raise ContractError('result_detail','回执缺少精确结果文件及内容摘要。')
    own = (get_config().sessions_resolved / session_id).resolve()
    path = (own / detail["path"]).resolve()
    if (path.parent != own / "tool_outputs" or not detail["path"].startswith("tool_outputs/")
            or path.stat().st_size > MAX_RESULT_BYTES):
        raise ContractError("result_size", "结果文件位置无效或超过读取上限。")
    raw = path.read_bytes()
    byte_digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    if byte_digest != detail["sha256"]:
        raise ContractError("result_file_digest", "结果文件内容与回执摘要不一致。")
    return path,raw


def read_receipt_payload(context,receipt):
    """Read an original dispatch/result pair; this alone grants no facts."""
    import json
    load_execution_binding(context,receipt)
    _,raw=_read_receipt_detail(context.session_id,receipt)
    payload=json.loads(raw)
    if structured_result_digest(payload)!=receipt.get('structured_result_sha256'):
        raise ContractError('result_file_digest','产物索引与原结果内容摘要不一致。')
    return payload


def receipt_artifact_path(context,receipt):
    """Locate an original output file without reclassifying it as a fact."""
    payload=read_receipt_payload(context,receipt)
    if not isinstance(payload,dict):return None
    from data_agent.agent.operation_contracts import RECORD_OPERATIONS
    return payload.get('saved') if receipt['tool_name'] in RECORD_OPERATIONS else payload.get('artifact_path')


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


def verify_record_request_origin(context, receipt, before):
    """Verify a record's exact pre-dispatch original; never select a request."""
    from data_agent.session.history import load_canonical_history
    from data_agent.agent.request_context import canonical_request_sources
    from data_agent.agent.publication.contracts import digest
    reference = before['source_message_ref']
    origin = canonical_request_sources(load_canonical_history(context.session_id), [reference], context.session_id)[reference]
    if digest(origin) != before.get('source_request_sha256') or not any(
            row['id'] in receipt.get('requirement_ids', []) and row.get('source_message_ref') == reference
            for row in context.analysis_state.answer_requirements):
        raise ContractError('operation_record_origin', '记录保存不属于原规范请求。')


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
    name = receipt['method_parameters']['name']
    return context.workspace._publication_comparison_input_binding(
        name, receipt['data_identities'][name])


from pathlib import Path
from data_agent.agent.publication.contracts import ContractError

def _chart_completion_binding(session_id, receipt, result, binding, *, producer_products=None):
    ref = result.get('chart_metadata_ref')
    if receipt.get('tool_name') != 'create_chart' or not ref:
        return {}
    sha = result.get('chart_metadata_sha256')
    metadata, full = read_chart_metadata(session_id, ref, sha)
    from data_agent.tools.chart_contract import validate_chart_metadata
    validate_chart_metadata(metadata,receipt.get('method_parameters',{}))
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
    args=receipt.get('method_parameters',{})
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
    aggregate_plot=bool(metadata.get('aggregation_audit') or metadata.get('correlation_audit')
        or metadata.get('chart_type')=='pie' and not metadata.get('y_cols'))
    output_scope = {'granularity':'aggregate' if aggregate_plot else 'records',
        'fields':deepcopy(metadata.get('plotted_source_fields',[])), 'row_scope':None}
    if result_source := metadata.get('result_binding'):
        _, producer, payload, _ = load_receipt_result(session_id=session_id,receipt_id=result_source['receipt_id'])
        from data_agent.tools.result_reference import chart_result_output_scope
        output_scope=chart_result_output_scope(payload,producer,metadata['plotted_result_fields'])
        if output_scope['fields']!=metadata['plotted_source_fields']:
            raise ContractError('chart_output_scope','图内实际结果字段与原方法来源映射不一致。')
    return {"completion_gap": deepcopy(metadata.get("completion_gap")),
            "chart_binding": {"metadata_ref": ref, "metadata_sha256": sha, "result_sha256": binding["result_sha256"],
                              "publication_level": level, "output_scope":output_scope,
                              "presentation":{'title':metadata.get('title',receipt.get('method_parameters',{}).get('title','Chart')),
                                  'scatter_mode':metadata.get('scatter_mode', 'markers'),
                                  'chart_text':deepcopy(metadata.get('chart_text', {})),
                                  'series':[{key:deepcopy(trace[key]) for key in ('type','name','mode','meta','text','hovertemplate') if key in trace}
                                      for trace in metadata.get('figure', {}).get('data', [])],
                                  'axes':{key:deepcopy(value.get('title', {})) for key,value in metadata.get('figure', {}).get('layout', {}).items()
                                      if key.startswith(('xaxis', 'yaxis')) and isinstance(value, dict)},
                                  'annotations':deepcopy(metadata.get('figure', {}).get('layout', {}).get('annotations', [])),
                                  'audits':{key:deepcopy(metadata[key]) for key in ('correlation_audit','observation_audit','aggregation_audit','completion_gap') if key in metadata},
                                  'scale_mode':metadata.get('scale_mode') or 'raw',
                                  'scale_series':deepcopy(metadata.get('scale_series',[]))}}}

def chart_review_presentation(artifact):
    """Supply actual plot operands from the sealed figure to the one review.

    This projection is not written into an older AcceptedAnswer or chart. Its
    stored product identity stays unchanged when extra review material is needed.
    """
    import math
    from data_agent.tools.chart_contract import _plot_array_values
    binding=artifact['target']['chart_binding']
    metadata,_=read_chart_metadata(artifact['session_id'],binding['metadata_ref'],binding['metadata_sha256'])

    def value(item):
        if isinstance(item,dict):
            if 'bdata' in item:return value(_plot_array_values(item))
            return {key:value(part) for key,part in item.items()}
        if isinstance(item,(list,tuple)):return [value(part) for part in item]
        if type(item) is float and not math.isfinite(item):return None
        return deepcopy(item)

    presentation=deepcopy(binding['presentation'])
    presentation['series']=[{key:value(trace[key]) for key in (
        'type','name','mode','meta','text','texttemplate','textposition','hovertext','hovertemplate',
        'x','y','z','values','labels','customdata','xaxis','yaxis','orientation',
        'histfunc','histnorm','nbinsx','xbins') if key in trace}
        for trace in metadata['figure']['data']]
    presentation['axes']={key:{field:value(axis[field]) for field in
        ('title','type','tickmode','tickvals','ticktext','range') if field in axis}
        for key,axis in metadata['figure']['layout'].items()
        if key.startswith(('xaxis','yaxis')) and isinstance(axis,dict)}
    return presentation


def _artifact_target(session_id, receipt, result, binding, *, producer_products=None):
    args = receipt.get('method_parameters', {})
    extra=_chart_completion_binding(session_id, receipt, result, binding, producer_products=producer_products)
    if receipt['tool_name']=='export_data':
        context=get_current_context();name=args['name']
        from data_agent.tools.data_io import resolve_export_destination
        if (not isinstance(result.get('destination'),str)
                or Path(result['destination']).resolve()!=resolve_export_destination(context,args['path'])):
            raise ContractError('export_destination','导出工作副本与原实际目标不一致。')
        output=context.workspace._publication_export_scope(name,binding['data_identities'].get(name))
        if output is None or result.get('output_scope')!=output:
            raise ContractError('export_output_scope','导出实际字段与原来源及范围不一致。')
        read_artifact_bytes(session_id,result['artifact_path'],result['sha256'])
        extra['output_scope']=output
    return {'dataset': args.get('name') or next(iter(binding['data_identities'])),
            'tool': receipt['tool_name'], 'parameters': deepcopy(args),
            'data_identities': deepcopy(binding['data_identities']), 'receipt_id': receipt['id'], **extra}

def registered_artifact_description(reference):
    # Preserve the existing producer's untitled-file label for every reader.
    return reference.get('description') or Path(reference['path'].replace('\\','/')).name


def _registered_artifact(session_id, reference):
    root = (get_config().sessions_resolved / session_id).resolve()
    path = reference['path']
    parts = Path(path.replace("\\", "/")).parts
    full = root.joinpath(*parts[2:]) if parts[:2] == ('sessions', session_id) else get_config().sessions_resolved.parent / path
    relative = full.resolve().relative_to(root).as_posix()
    return resolve_artifact(session_id=session_id, artifact_id=reference['id'], path=relative,
        kind=reference.get('type', 'artifact'), description=registered_artifact_description(reference),
        expected_sha256=reference['sha256'])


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


def _create_authorization_original_reader():
    from contextlib import contextmanager
    from contextvars import ContextVar
    from copy import deepcopy
    from types import SimpleNamespace
    from data_agent.agent.authorization_contracts import validate_record_header, validate_record_originals, validate_contract_owner
    from data_agent.agent.publication.contracts import strict_loads

    _dispatch_originals = ContextVar('dispatch_authorization_originals', default=None)

    @contextmanager
    def execution_originals():
        """Share immutable proof checks while each admission verifies live bindings and bytes."""
        token = _dispatch_originals.set(({}, {}))
        try:
            yield
        finally:
            _dispatch_originals.reset(token)

    def authorization_session_root(loop):
        from data_agent.config import get_config
        base = get_config().sessions_resolved.resolve()
        root = (base / loop.session_id).resolve()
        if not root.is_relative_to(base):
            raise ContractError('execution_authorization_path', '授权原件会话路径越界。')
        return root

    def read_authorization_original(loop, reference):
        validate_reader_owner()
        if (not isinstance(reference, dict) or set(reference) != {'path', 'sha256'}
                or not all(isinstance(reference[k], str) for k in reference)):
            raise ContractError('execution_authorization_original', '授权原件引用无效。')
        phase = 'execution_authorization_original_resolve'
        try:
            root = authorization_session_root(loop)
            path = (root / reference['path']).resolve()
            if not path.is_relative_to(root / 'request_execution_authorization') or path.suffix != '.json':
                raise ContractError('execution_authorization_path', '授权原件引用越界。')
            phase = 'execution_authorization_original_read'
            raw = path.read_bytes()
        except OSError as exc:
            raise ContractError('execution_authorization_storage', '授权原件读取未完成。',
                                path=[reference['path']], phase=phase) from exc
        if 'sha256:' + hashlib.sha256(raw).hexdigest() != reference['sha256']:
            raise ContractError('execution_authorization_original', '授权原件SHA不一致。')
        # Request originals are already bounded by the real request-capacity owner;
        # do not silently add a smaller context cap to this read-only copy.
        dispatch = _dispatch_originals.get()
        if dispatch is None:
            return strict_loads(raw.decode('utf-8'), max_bytes=max(1, len(raw)))
        decoded = dispatch[0]
        key = (path, reference['sha256'])
        if key not in decoded:
            decoded[key] = strict_loads(raw.decode('utf-8'), max_bytes=max(1, len(raw)))
        return decoded[key]

    def read_authorization_record(session_id, root, binding):
        validate_reader_owner()
        record = root.get('execution_authorization')
        if record is None:
            return None
        validate_record_header(record, binding)
        loop = SimpleNamespace(session_id=session_id)
        original = read_authorization_original(loop, record.get('request_ref'))
        dispatch = _dispatch_originals.get()
        verified = dispatch[1] if dispatch is not None else {}
        previous = verified.get(id(original))
        if previous is not None and previous[0] == record:
            read_authorization_original(loop, record['response_ref'])
            return previous[1]
        response = (read_authorization_original(loop, record.get('response_ref'))
                    if record['status'] in {'decided', 'rejected'} else None)
        failure = (read_authorization_original(loop, record.get('failure_ref'))
                   if record['status'] == 'unavailable' else None)
        checked = validate_record_originals(record, binding, original, response=response, failure=failure)
        if record['status'] == 'decided':
            verified[id(original)] = (deepcopy(record), checked)
        return checked

    def validate_reader_owner():
        if any(fn.__code__ is not code for fn, code in reader_codes):
            raise ContractError('execution_authorization_owner', '原执行许可原件读取代码身份已变化。')

    reader_codes = tuple((fn, fn.__code__) for fn in (execution_originals, authorization_session_root, read_authorization_original, read_authorization_record, validate_reader_owner, validate_record_header, validate_record_originals, validate_contract_owner))
    return execution_originals, authorization_session_root, read_authorization_original, read_authorization_record

(execution_originals, authorization_session_root, read_authorization_original, read_authorization_record) = _create_authorization_original_reader()
del _create_authorization_original_reader


from copy import deepcopy
from data_agent.agent.publication.contracts import ContractError

def _operation_origin(context, receipt, spec):
    session_id = context.session_id
    action=receipt["tool_name"]
    before=receipt.get("operation_binding")
    domain_only=_owner_data_agent_agent_operation_contracts.direct_operation(action,receipt['method_parameters'])
    dispatch=load_execution_binding(context,receipt)
    from data_agent.agent.delivery_contracts import normalize_delivery
    outputs=dispatch['execution_deliveries']
    declared=[d for d in outputs if d['kind']=='operation' and d['scope'].get('operation')==spec]
    if (not isinstance(before,dict) or before.get('session_id')!=session_id or before.get('operation')!=spec
            or not declared or [d['id'] for d in outputs]!=receipt.get('required_delivery_ids')
            or any(normalize_delivery(d)!=d or d['requirement_id'] not in receipt.get('requirement_ids',[]) for d in outputs)):
        raise ContractError('operation_predispatch','操作效果缺少实际派发的对象、参数和权限绑定。')
    return before


def deferred_report_titles(context, requirement_id):
    """Exact pending tool titles for the existing once-only content review."""
    from .contracts import digest
    rows=[]
    for registered in context.analysis_state.tool_receipts:
        if registered.get('tool_name')!='export_conversation' or registered.get('request_requirement_id')!=requirement_id:continue
        try:
            payload=read_receipt_payload(context,registered)
            if not isinstance(payload,dict) or payload.get('status')!='deferred':continue
            _,receipt,result,binding=load_receipt_result(session_id=context.session_id,receipt_id=registered['id'],operation=True)
            spec=_owner_data_agent_agent_operation_contracts.operation_spec('export_conversation',receipt['method_parameters'])
            from data_agent.agent.operation_effects import _operation_effect
            _operation_effect(context,receipt,result,binding)
            target=spec['arguments'].get('reply_target','conversation')
            if target=='conversation':
                from data_agent.tools.report import _conversation_source
                messages,source=_conversation_source(context.session_id,spec['arguments']['include_charts'],
                    receipt['operation_binding']['source_snapshot'])
                material={'target':target,'source_binding':source,'public_messages':messages}
            else:
                material={'target':target,'content_ref':'rendered_candidate'}
        except (ValueError,OSError,KeyError,TypeError):
            # Product collection owns the named original-file/binding gap.
            # It cannot become a title candidate or discard unrelated facts.
            continue
        rows.append({'binding':{'receipt_id':receipt['id'],'requirement_id':requirement_id,
            'parameters_sha256':digest(encode(spec['arguments'])),'result_sha256':binding['result_sha256'],
            'title':spec['arguments']['title'],'reply_target':target,'source_sha256':digest(encode(material))},
            'source':material})
    return rows

def historical_source_operation(context, receipt, raw):
    """Validate original structured result bytes and pre-dispatch identity."""
    import json
    from data_agent.tools.result_reference import structured_result_digest

    result = json.loads(raw)
    if (not isinstance(result, dict) or result.get('error') or result.get('error_type')
            or structured_result_digest(result) != receipt.get('structured_result_sha256')):
        raise ContractError('archive_receipt', '原换版工具结果不可核。')
    spec = _owner_data_agent_agent_operation_contracts.operation_spec(receipt['tool_name'], receipt['method_parameters'])
    return result, _operation_origin(context, receipt, spec), spec

def _resample_effect_details(context,args,result):
    from data_agent.tools.data_transform import _transform_parameters
    actual=context.workspace._publication_resample_audit(args["name"],_transform_parameters(args))
    if actual is None or result.get("resample_audit")!=actual or result.get("status")!=("partial" if actual["excluded_rows"] else "complete"):
        raise ContractError("native_resample_scope","重采样有效/排除范围与实际来源或完成状态不一致。")
    child=context.workspace._publication_cleaning_state(result['dataset'])
    if (child is None or type(result.get('rows')) is not int or result['rows']!=child['original_rows']
            or result.get('columns')!=[row['column'] for row in child['columns']]):
        raise ContractError('native_resample_scope','重采样输出桶数或字段与实际新对象不一致。')
    extra={"details":{"resample_audit":deepcopy(actual),'output_rows':child['original_rows']}}
    if actual["excluded_rows"]:
        extra["completion_gap"]={"status":"evidence_insufficient","reason":"新表已创建；部分日期记录缺失或无法解析，已从重采样排除；原请求范围未完整覆盖。"}
    return extra

def _conversion_effect_details(context,args,result,target):
    rows=result.get("conversion_audit")
    def reject():raise ContractError("operation_conversion","类型转换审计与实际新表、参数或完成状态不一致。")
    if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):reject()
    if len({r.get("column") for r in rows})!=len(rows):reject()
    if not args["auto"] and (len(rows)!=1 or rows[0].get("column")!=args["column"] or rows[0].get("to")!=args["target_type"]):reject()
    applied={r["column"]:r for r in result.get("auto_applied",[])} if args["auto"] else {}
    if args["auto"] and set(applied)!={r.get("column") for r in rows}:reject()
    from data_agent.tools.registry import registry
    allowed=registry.get("apply_type_conversion").parameters["properties"]["target_type"]["enum"]
    requests=[]
    for row in rows:
        if not row.get("to") or row["to"] not in allowed:reject()
        item=applied.get(row.get("column"),{})
        if args["auto"] and "error" not in item and item.get("converted_to")!=row.get("to"):reject()
        requests.append((row.get("column"),row.get("to"),item.get("error","")))
    actual=context.workspace._publication_conversion_audit(args["name"],target,requests)
    if actual is None or actual!=rows:reject()
    partial=any(r["conversion_failures"] or r["reason"] for r in actual)
    if result.get("status")!=("partial" if partial else "complete"):reject()
    extra={"details":{"conversion_audit":deepcopy(actual), 'conversion_errors':[bool(error) for _,_,error in requests]}}
    if args["auto"]:
        source=context.workspace._publication_cleaning_state(args['name'])
        known={row['column'] for row in source['columns']} if source else set()
        skipped=result.get('skipped',[])
        if (not isinstance(skipped,list) or any(not isinstance(row,dict) or row.get('column') not in known
                or row['column'] in applied for row in skipped)
                or len({row['column'] for row in skipped})!=len(skipped)):reject()
        extra['details']['skipped']=deepcopy(skipped)
    if partial:
        extra["completion_gap"]={"status":"evidence_insufficient","reason":"新表已创建；部分类型转换未完成，实际失败数量及必要原因按允许范围呈现。"}
    return extra

def _cleaning_effect_details(context,args,result,target):
    columns=[c.strip() for c in args["columns"].split(",") if c.strip()] if args["columns"] else ()
    source=context.workspace._publication_cleaning_state(args["name"],columns,args["deduplicate"])
    child=context.workspace._publication_cleaning_state(target,columns)
    report=result.get("missing_handling",{});rows=report.get("columns",[])
    def reject():raise ContractError("operation_cleaning","清洗回执计数、范围或完成状态与实际对象不一致。")
    if not source or not child or report.get("strategy")!=args["missing_strategy"] or not isinstance(rows,list):reject()
    if [r.get("column") for r in rows]!=[r["column"] for r in source["columns"]]:reject()
    if (any(type(result.get(key)) is not int for key in ('original_rows','final_rows','rows_removed'))
            or result['original_rows']!=source['original_rows'] or result['final_rows']!=child['rows']
            or result['rows_removed']!=source['original_rows']-child['rows']):reject()
    stage_rows=report.get("rows_after_strategy")
    if type(stage_rows) is not int or not child["rows"]<=stage_rows<=source["rows"]:reject()
    expected_stage = source['rows_without_selected_missing'] if args['missing_strategy']=='drop' else source['rows']
    if stage_rows!=expected_stage or args['outlier_strategy']!='drop' and child['rows']!=stage_rows:reject()
    actions=result.get('actions')
    if not isinstance(actions,list) or any(not isinstance(action,dict) for action in actions):reject()
    duplicates=source['original_rows']-source['rows']
    missing_removed=source['rows']-stage_rows
    outlier_removed=stage_rows-child['rows']
    dedup_actions=[row for row in actions if row.get('action')=='deduplicate']
    missing_actions=[row for row in actions if row.get('action')=='missing_drop']
    if any(type(row.get('removed')) is not int for row in dedup_actions):reject()
    if any(type(row.get('removed_rows')) is not int for row in missing_actions):reject()
    if dedup_actions!=([{'action':'deduplicate','removed':duplicates}] if args['deduplicate'] else []):reject()
    if missing_actions!=([{'action':'missing_drop','removed_rows':missing_removed}] if args['missing_strategy']=='drop' else []):reject()
    outlier_actions=[row for row in actions if row.get('action')=='outlier_drop']
    if args['outlier_strategy']=='drop':
        entries=[entry for action in outlier_actions for entry in action.get('details',())]
        if (any(not isinstance(entry,dict) or type(entry.get('removed')) is not int or entry['removed']<0 for entry in entries)
                or sum(entry['removed'] for entry in entries)!=outlier_removed):reject()
    elif outlier_actions:reject()
    for row,before,after in zip(rows,source["columns"],child["columns"]):
        if any(type(row.get(k)) is not int or row[k]<0 for k in ("missing_before","filled","missing_after_strategy","missing_after")):reject()
        if row["missing_before"]!=before["missing"] or row["missing_after"]!=after["missing"] or not isinstance(row.get("reason"),str):reject()
        stage=row["missing_after_strategy"]
        if not row["missing_after"]<=stage<=row["missing_before"]:reject()
        expected=row["missing_before"]-stage if args["missing_strategy"].startswith("fill_") else 0
        if row["filled"]!=expected:reject()
        if args["missing_strategy"]=="drop" and stage:reject()
        if args["missing_strategy"]=="keep" and stage!=row["missing_before"]:reject()
        if args["outlier_strategy"]!="drop" and row["missing_after"]!=stage:reject()
    if (any(type(report.get(key)) is not int for key in ('filled','remaining'))
            or report['filled']!=sum(r['filled'] for r in rows) or report['remaining']!=sum(r['missing_after'] for r in rows)):reject()
    partial=args["missing_strategy"]!="keep" and bool(report["remaining"])
    if result.get("status")!=("partial" if partial else "complete"):reject()
    extra={"details":{"missing_handling":deepcopy(report), 'row_audit':{
        'original_rows':source['original_rows'],'rows_after_deduplicate':source['rows'],
        'duplicate_rows_removed':duplicates,'rows_after_missing_strategy':stage_rows,
        'missing_rows_removed':missing_removed,'outlier_rows_removed':outlier_removed,
        'final_rows':child['rows'],'rows_removed':source['original_rows']-child['rows']}}}
    for row,before in zip(extra['details']['missing_handling']['columns'],source['columns']):
        state = None
        if row['reason']:
            strategy=args['missing_strategy']
            if strategy=='keep':state='retained_missing'
            elif strategy in {'fill_mean','fill_median'} and not before['numeric_fill']:state='unsupported_original_dtype'
            elif strategy in {'fill_mean','fill_median','fill_mode'} and before['missing']==source['rows']:state='no_observed_value'
            elif strategy=='fill_constant' and args['fill_value'] is None:state='missing_fill_value'
            else:state='open_reason'
        row['reason_state']=state
    if partial:
        extra["completion_gap"]={"status":"evidence_insufficient","reason":"新表已创建；所选范围仍有未解决缺失，实际数量与方法详情按允许范围呈现。"}
    return extra

_EXACT_WORKSPACE_RESULTS = {
    "analyze_time_series": ("_publication_time_series_result", "时间序列原统计、逐记录趋势、完整窗口、自相关候选或有效范围与实际来源不一致。"),
    "synthesize_time_series": ("_publication_time_synthesis_result", "多来源日聚合原值、有限范围、参数、来源身份或实际派生对象与原回执不一致。"),
    "attribution_analysis": ("_publication_factor_result", "因素系数、HC3/Holm 推断、VIF、真实筛样或单位/时间范围与原来源不一致。"),
    "contribute_decomposition": ("_publication_contribution_result", "贡献分解的原算法、均值/条数、窗口、百分比分母或排除范围与真实来源不一致。"),
    "top_n": ("_publication_top_n_result", "TopN 原值、排序范围、参数或真实派生对象与来源不一致。"),
    "segmentation_analysis": ("_publication_segmentation_result", "分群实际簇数、原特征/算法参数、样本描述或缺失排除范围与真实来源不一致。"),
    "cohort_analysis": ("_publication_cohort_result", "留存月份轴、原参数、去重人数/比例或观测排除范围与真实来源不一致。"),
    "funnel_analysis": ("_publication_funnel_result", "漏斗路径、总体/分组、计数/比例与原派发和实际范围不一致。"),
}

def _validate_workspace_result(context, receipt, result):
    tool = receipt["tool_name"]
    owner, reason = _EXACT_WORKSPACE_RESULTS[tool]
    actual = getattr(context.workspace, owner)(receipt["method_parameters"])
    if tool == "funnel_analysis":
        result = {key: value for key, value in result.items() if key != "_suggested_next"}
    same=(encode(result)==encode(actual) if tool=='synthesize_time_series' else result==actual)
    if actual is None or not same or (tool == "cohort_analysis" and "error" in actual):
        raise ContractError("result_contract_mismatch", reason)


def _source_operation_effect(context, receipt, result, binding):
    from data_agent.agent import operation_contracts as source_contracts
    session_id, receipt_id = context.session_id, receipt['id']
    action = receipt['tool_name']
    if action not in source_contracts.INPUT_OPERATIONS | source_contracts.DATASET_OPERATIONS:
        return None
    if not source_contracts.operation_requested(action, receipt['method_parameters']):
        return None
    spec = source_contracts.operation_spec(action, receipt['method_parameters'])
    before = _operation_origin(context, receipt, spec)
    if not isinstance(result, dict):
        raise ContractError('operation_result', '操作结果不是结构对象。')
    args = spec['arguments']; extra = {}
    if action in source_contracts.INPUT_OPERATIONS:
        obj, extra = source_contracts._input_effect(action, args, before, result, context.workspace._receipt_identity_matches)
    else:
        target=result.get("dataset");identity=binding["data_identities"].get(target)
        sources=before.get("source_data_identities",{});names=source_contracts.operation_sources(action,args)
        if action=="transform_data":source_contracts._validate_transform_result(receipt,result,binding)
        if action in {"top_n", "synthesize_time_series"}:
            _validate_workspace_result(context, receipt, result)
        source_matches=(result.get("source_datasets")==names if action=="synthesize_time_series" else result.get("source_dataset")==args["name"])
        if not identity or target in before.get("existing_objects",[]) or not source_matches or not sources or set(sources)!=set(names) or identity.get("parent_version_ids")!=[sources.get(n,{}).get("version_id") for n in names] or any(binding["data_identities"].get(n)!=i for n,i in sources.items()):
            raise ContractError("operation_parent","实际新对象与执行前来源/父版本不一致。")
        if args.get("save_as") and args["save_as"]!=target:raise ContractError("operation_target","新对象不是指定目标。")
        obj={"kind":"dataset","name":target,"identity":deepcopy(identity)}
        if action=="synthesize_time_series":
            from data_agent.tools.multifile import synthesis_method_details
            extra={'details':{'synthesis_method':synthesis_method_details(result)}}
            if result['completion_gaps']:
                extra['completion_gap']={'status':'evidence_insufficient',
                    'reason':'新对齐表已创建；部分来源有排除或缺测，仅有效日值已对齐，原范围未完整覆盖；未知不补零。'}
        elif action=="clean_data":extra=_cleaning_effect_details(context,args,result,target)
        elif action=="apply_type_conversion":extra=_conversion_effect_details(context,args,result,target)
        elif action=="transform_data" and args["operation"]=="resample":extra=_resample_effect_details(context,args,result)
        elif action=='transform_data' and args['operation']!='filter':
            from data_agent.tools.data_transform import transform_method,_transform_sources
            actual_args=receipt['method_parameters']
            method=transform_method(actual_args,{name:list(context.workspace._native_input_schema(name) or {}) for name in _transform_sources(actual_args)})
            if result.get('transform_method')!=method:
                raise ContractError('native_transform_method','原变换配置与实际输入字段不一致。')
            extra={'details':{'transform_method':deepcopy(method)}}
    return source_contracts._effect_record(session_id, receipt_id, spec, obj, before, binding, extra)

def resolve_source_operation(*, session_id, receipt_id):
    """Read the one actual input/derived-source effect from its original receipt."""
    return _source_operation_effect(*load_receipt_result(session_id=session_id, receipt_id=receipt_id, operation=True))
