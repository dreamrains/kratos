"""Application ownership of one current publication snapshot and answer."""
from copy import deepcopy
from contextlib import contextmanager
import hashlib
import json
import logging
from pathlib import Path
from time import monotonic
from typing import NamedTuple

from data_agent.config import get_config
from data_agent.agent.execution_authorization import require_tool_permission as _require_execution_permission
from data_agent.session.history import CanonicalHistorySnapshot, load_canonical_history
from data_agent.session.public_messages import _expanded_public_history
from .contracts import (ContractError, HostSnapshot, PreparedDraft, accepted_render_rows,
                        continuation_requirement_identity, encode, digest, SCHEMA, READABLE_SCHEMAS,
                        strict_loads, prior_delivery_records, prior_delivery_products)
from .facts import load_receipt_result, resolve_artifact
from .history_origins import CanonicalAnswerOrigins
from .native import resolve_hypothesis_claims
from .requirements import (bind_requirements, current_publication_requirement, project_requirements,
                           presentation_applies, target_datasets)
from .service import PublicationService

class _PublicationRead(NamedTuple):
    projection: dict
    snapshot: HostSnapshot
    history: CanonicalHistorySnapshot
    gaps: list
    review_context: dict
    messages: list
    plan_sha: str | None
    receipt_digests: dict
    rows: list
    read_sources: list
    source_catalog: dict
    read_paths: set
    rewrite_material: dict | None
    turn_receipt_ids: tuple
    receipt_ids: tuple
    admissions: dict
    default_owners: dict
    rewrite_products: dict | None
    native_checks: dict
    active_requirements: str
    archive_digests: tuple | None

@contextmanager
def _publication_phase(loop, phase, *, draft_digest='', inclusive=False):
    """Diagnostic wall-clock intervals, never a proof or execution ledger."""
    started = monotonic()
    try:
        yield
    finally:
        logging.getLogger(__name__).info('publication_review_timing %s', encode({
            'session_id': loop.session_id, 'turn_id': getattr(loop, '_publication_turn_id', ''),
            'draft_digest': draft_digest, 'phase': phase,
            'elapsed_ms': round((monotonic() - started) * 1000, 3), 'inclusive': inclusive}))


def current_request_uses_data(loop):
    from .turns import current_request_message
    latest = current_request_message(loop.session_id, loop.messages).get('request_id')
    current = set(loop.context.turn_requirement_ids)
    return any(r.get('request_root') and r['lifecycle_status'] == 'active'
               and (r['id'] in current or r['source_message_ref'] == latest)
               and (r.get('uses_data') or r.get('necessary_deliveries'))
               for r in loop.context.analysis_state.answer_requirements)


def read_chart_metadata(session_id, ref, expected_sha256):
    root = (get_config().sessions_resolved / session_id).resolve()
    full = (root / ref).resolve()
    if not ref.startswith("charts/") or full.parent != root / "charts" or full.suffix != ".json":
        raise ContractError("chart_metadata", "图表元数据引用越界。")
    raw = full.read_bytes()
    sha = "sha256:" + hashlib.sha256(raw).hexdigest()
    if sha != expected_sha256:
        raise ContractError("chart_metadata", "图表元数据字节已变化。")
    return json.loads(raw.decode("utf-8")), full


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


def collect_products(state, session_id, *, receipt_ids=None, hypothesis_refs=(),
                     receipt_originals=None, _read_attempt=0, _task_requirements=None,
                     _with_rows=False, previous_checks=None):
    """Rebuild current products, or finish one task projection within the same read proof."""
    claims, gaps, artifacts, effects, artifact_receipts, artifact_targets = [], [], [], [], [], {}
    measurements, native_checks, checked_frames = {}, {}, set()
    previous_checks = previous_checks or {}
    from .native import OPERATION_TOOLS, RESULT_FIELDS, operation_requested, _operation_effect
    from .products import _read_current_products
    receipts = (state.tool_receipts if receipt_originals is None else
                (original[1] for original in receipt_originals.values()))
    for receipt in receipts:
        if receipt.get('exploration_only'): continue
        # Business selection is execution provenance, not an extra public
        # delivery or completion obligation for the original question.
        if receipt.get('tool_name') in {'start_analysis','continue_analysis'}: continue
        rid=receipt.get("id")
        if not rid or receipt_ids is not None and rid not in receipt_ids: continue
        try:
            action = receipt["tool_name"]
            operation = operation_requested(action, receipt.get("arguments", {}))
            original = (receipt_originals[rid] if receipt_originals is not None else
                        load_receipt_result(session_id=session_id, receipt_id=rid, operation=operation))
            effect = None
            if operation:
                effect = _operation_effect(*original)
                if effect is not None:
                    effects.append(effect)
                if action not in {"transform_data", "top_n", "synthesize_time_series", "run_python"} or not receipt['arguments'].get('inputs', True):
                    continue
            _, _, result, binding = original
            if isinstance(result, dict) and result.get('artifact_path'):
                if action == 'create_chart':
                    artifact_receipts.append(original)
                else:
                    artifact_targets[result['artifact_path']] = _artifact_target(session_id, receipt, result, binding)
            if action == 'create_chart':
                continue
            resolved, missing = _read_current_products(receipt, original, native_checks if _with_rows else None,
                                                        checked_frames, previous_checks.get(rid), effect=effect)
            measurements[rid] = resolved
            claims.extend(resolved)
            gaps.extend(missing)
        except (ValueError,OSError,KeyError,TypeError,OverflowError) as exc:
            if receipt.get("tool_name") in RESULT_FIELDS.keys() | OPERATION_TOOLS | {"describe_dataset","compare_periods","create_chart"}:
                gaps.append({"receipt_id":rid,"reason":str(exc),"code":getattr(exc,"code","receipt_unavailable")})
    for reference in hypothesis_refs:
        try:
            resolved, missing = resolve_hypothesis_claims(session_id=session_id, hypothesis_set_id=reference['id'],
                evidence_records=state.evidence_records, measurements=measurements)
            claims.extend(resolved)
            gaps.extend(missing)
        except (ValueError,OSError,KeyError,TypeError) as exc:
            gaps.append({"hypothesis_id":reference.get("id"),"reason":str(exc)})
    # Actual existing artifact manifest; no model-created path or synthetic chart.
    for _, receipt, result, binding in artifact_receipts:
        try:
            artifact_targets[result['artifact_path']] = _artifact_target(
                session_id, receipt, result, binding, producer_products=measurements)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            gaps.append({'receipt_id': receipt['id'], 'reason': str(exc), 'code': getattr(exc, 'code', 'receipt_unavailable')})
    from data_agent.session.history import list_artifacts
    for reference in list_artifacts(session_id) if artifact_targets else ():
        try:
            path=reference.get("path","")
            if reference.get("source")=="publication": continue
            if path not in artifact_targets:
                continue
            artifact = _registered_artifact(session_id, reference)
            artifact["target"] = artifact_targets[path]
            artifacts.append(artifact)
        except (ValueError,OSError,KeyError,TypeError): continue
    # Technical source trust applies to each actual product, independently of
    # whether a producer's output was an original necessary delivery. Keep the
    # execution receipt/effect; unavailable or blocked source proof cannot be
    # offered as a business fact through the native request-root path.
    from data_agent.agent.artifact_refs import begin_collect_read_proof
    excluded_claims,excluded_artifacts=set(),set()
    read_proof = begin_collect_read_proof(state, session_id, reuse=_read_attempt == 0)
    from .deliveries import catalogue, project_deliveries
    rows = catalogue(claims, artifacts, effects, state=state)
    try:
        for row, gap, scope in _product_trust_gaps(state, rows, read_proof=read_proof):
            excluded_claims.update(row['claim_ids'])
            excluded_artifacts.update(row['artifact_ids'])
            for rid in row['receipt_ids']:
                missing = {'receipt_id': rid, 'code': 'source_trust', 'reason': gap['reason'],
                           'datasets': sorted(row['data_identities']), 'scope': scope, '_source_product': deepcopy(row)}
                if missing not in gaps:
                    gaps.append(missing)
        claims = [c for c in claims if c['id'] not in excluded_claims]
        artifacts = [a for a in artifacts if a['id'] not in excluded_artifacts]
        rows = _restrict_catalogue(rows, claims, artifacts, effects)
        if _task_requirements is not None:
            _, task_projection = project_deliveries(
                _task_requirements, claims, artifacts, effects=effects,
                product_gaps=gaps, _trust_read_proof=read_proof, rows=rows,
            )
        # The final fence covers all groups used by both read-only stages.
        stable = read_proof.finish()
    finally:
        read_proof.close()
    if not stable:
        # Discard ALL first-pass products and gaps. Rebuild the same original
        # interface once with ordinary reads, still followed by a fresh fence.
        # This repeats no tool, Provider call or persistence transaction.
        if _read_attempt == 0 and _task_requirements is None:
            return collect_products(state, session_id, receipt_ids=receipt_ids,
                                    hypothesis_refs=hypothesis_refs, _read_attempt=1, _with_rows=_with_rows, previous_checks=previous_checks)
        raise ContractError('source_trust_changed', '来源证明在只读快照构造期间持续变化，未交付复用结果。')
    if _task_requirements is not None:
        return task_projection
    products = claims, artifacts, gaps, _product_identities(claims, artifacts, effects), effects
    return (*products, rows, native_checks) if _with_rows else products


def _restrict_catalogue(rows, claims, artifacts, effects):
    claim_ids = {claim['id'] for claim in claims}
    present = claim_ids | {product['id'] for product in (*artifacts, *effects)}
    return [row if claim_ids.issuperset(row['claim_ids']) else
            dict(row, claim_ids=[cid for cid in row['claim_ids'] if cid in claim_ids])
            for row in rows if row['id'] in present]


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


def answer_sources_current(loop, snapshot):
    """Current source versions and source-existence predicates for exact reuse."""
    try:
        _verify_answer_sources(loop, snapshot)
    except (ValueError, OSError, KeyError, TypeError):
        return False
    return True


def _verify_answer_sources(loop, snapshot, *, claims=None, filter_diagnostics=False):
    from data_agent.agent.context import use_agent_context

    workspace = loop.context.workspace
    if claims is None:
        claims = _snapshot_current_claims(snapshot)
    if any(not workspace._receipt_identity_matches(name, identity)
           for name, identity in _snapshot_current_identities(snapshot, claims=claims).items()):
        raise ContractError('publication_data_version', '答复的相关数据版本已变化。')
    with use_agent_context(loop.context):
        _revalidate_filter_scopes(claims, loop=loop if filter_diagnostics else None, snapshot=snapshot)
    if any(workspace._publication_dataset_exists(item['dataset']) != (item['kind'] == 'dataset_presence')
           for req in snapshot['requirements'] for item in req.get('verified_limits', [])
           if item['kind'] in {'dataset_absence', 'dataset_presence'}):
        raise ContractError('publication_source_presence', '答复相关数据集的存在性已变化。')


def _product_identities(claims, artifacts, effects):
    identities = {name: identity for claim in claims for proof in claim['basis_refs']
                  for name, identity in proof['data_identities'].items()}
    for product in (*artifacts, *effects):
        identities.update(product.get('target', product).get('data_identities', {}))
    return identities


def _product_maps(claims, artifacts=(), effects=()):
    return {kind: {p['id']: p for p in products} for kind, products in
            (('claim', claims), ('artifact', artifacts), ('effect', effects))}


def _product_subject(claim):
    """Describe a proved subject, without exposing its private proof graph."""
    from .native import validate_filter_source_scope, filter_claim_current_identities
    from .contracts import validate_product_subject
    proof = validate_filter_source_scope(claim)
    if proof is None:
        return None
    filter_claim_current_identities(claim)
    product = claim['target']['business_product']
    return validate_product_subject({
        'kind': 'child_self' if claim['target']['dataset'] == proof['child_dataset'] else 'parent_window',
        'dataset': claim['target']['dataset'], 'parent': proof['source_dataset'], 'child': proof['child_dataset'],
        'metrics': deepcopy(product.get('metrics', [])), 'quantity': product.get('quantity'),
        'parameters': deepcopy(product['parameters'])})


def _rebuild_product_view(base, subject):
    """The one subject constructor: a fresh native base, one proved selection."""
    from .contracts import validate_product_subject
    from .native import project_filter_claim_subject, validate_filter_source_scope
    if subject is None:
        return base
    validate_product_subject(subject)
    proof = validate_filter_source_scope(base)
    if (proof is None or subject['parent'] != proof['source_dataset']
            or subject['child'] != proof['child_dataset']):
        raise ContractError('product_subject', '准确原产品的筛选对象已不可核。')
    dataset = subject['dataset']
    identity = proof['child_data_identity'] if subject['kind'] == 'child_self' else proof['source_data_identity']
    rebuilt = project_filter_claim_subject(base, {'datasets': [dataset], 'metrics': subject['metrics'],
        'quantity': subject['quantity'], 'parameters': subject['parameters']}, {dataset: identity})
    if rebuilt is None or _product_subject(rebuilt) != subject:
        raise ContractError('product_subject', '准确原产品的对象、指标或范围不被实际原件支持。')
    return rebuilt


def _product_manifest_entry(kind, product, *, digest_key='view_sha256'):
    row = {'kind': kind, 'ref': product['id'], digest_key: digest(encode(product))}
    if kind == 'claim' and (subject := _product_subject(product)) is not None:
        row['subject'] = subject
    return row


def _baseline_expected_views(loop, registered_answer_ref, *, answer=None):
    """Read immutable history expectations, never grant current product trust."""
    registered_answers = loop.context.analysis_state.accepted_answers
    registered = [ref for ref in registered_answers
                  if ref.get('answer_id') == registered_answer_ref.get('answer_id')]
    if registered != [registered_answer_ref]:
        raise ContractError('answer_baseline', '原接受答案没有唯一登记身份。')
    cache = getattr(loop, '_baseline_manifest_cache', None)
    if cache is None:
        cache = loop._baseline_manifest_cache = {}
    key = (registered_answer_ref.get('path'), registered_answer_ref.get('sha256'))
    if key in cache:
        return deepcopy(cache[key])
    if answer is None:
        answer = read_answer(loop.session_id, registered_answer_ref)
    source = answer['source_snapshot']
    expected = _product_maps(source['claims'], source['artifacts'], source.get('effects', []))
    supported = {('claim', ref) for req in source['requirements'] if not req['withdrawn']
                 for ref in req.get('context_claim_ids', [])}
    for trace in accepted_render_rows(answer):
        if trace['kind'] in expected:
            supported.add((trace['kind'], trace['ref']))
        supported.update(('claim', ref) for ref in trace.get('claim_refs', ()))
    previous_deliveries = [(req, prior) for req in source['requirements']
                           for prior in prior_delivery_records(req)]
    earlier = registered_answers[:registered_answers.index(registered_answer_ref)]
    opened = {}
    for req, previous in previous_deliveries:
        aid = previous['answer_id']
        refs = [ref for ref in earlier if ref['answer_id'] == aid]
        if len(refs) != 1 or previous.get('answer_ref', refs[0]) != refs[0]:
            raise ContractError('prior_delivery', '已交付产品没有准确的较早原答。')
        if aid not in opened:
            opened[aid] = read_answer(loop.session_id, refs[0])
        origin = opened[aid]
        origin_source = origin['source_snapshot']
        origin_id = previous.get('origin_requirement_id', req['id'])
        visible = list(accepted_render_rows(origin, expected, visible=True))
        declared = {(kind, ref) for kind, ids in previous['products'].items() for ref in ids}
        actual = {(row['kind'], row['ref']) for row in visible if origin_id in row['requirement_ids']}
        owner = req.get('business_context', {}).get('owner_id')
        origin_requirements = {row['id'] for row in origin_source['requirements']
                               if row.get('request_root') and not row['withdrawn'] and owner
                               and row.get('business_context', {}).get('owner_id') == owner}
        if origin_id != req['id'] and origin_id not in origin_requirements:
            raise ContractError('prior_delivery', '续问沿用产品的原义务不属于选中的业务。')
        if (not declared <= actual and 'origin_requirement_id' not in previous
                and req.get('business_request', {}).get('action') == 'continue_analysis'
                and 'outcome' not in previous and 'text_parts' not in previous):
            # Earlier saved readbacks carried only the answer identity.
            actual = {(row['kind'], row['ref']) for row in visible
                      if origin_requirements.intersection(row['requirement_ids'])}
        original_products = _product_maps(origin_source['claims'], origin_source['artifacts'],
                                          origin_source.get('effects', []))
        if not declared <= actual or any(expected[kind][ref] != original_products[kind].get(ref)
                                        for kind, ref in declared):
            raise ContractError('prior_delivery', '较早原答未实际交付本轮沿用的产品。')
        if 'outcome' in previous and not any(
                outcome['requirement_id'] == req['id'] and outcome['source_turn'] == req['source_turn']
                and previous['outcome'] == {key: outcome[key] for key in ('status', 'reason')}
                for outcome in origin['requirement_outcomes']):
            raise ContractError('prior_delivery', '沿用的原义务终态与准确较早原答不符。')
        if any(part not in origin['render_trace'] for part in previous.get('text_parts', ())):
            raise ContractError('prior_delivery', '沿用文字不属于准确较早原答的实际组成。')
        if previous.get('obligation_checks'):
            _verify_carried_checks(origin, origin_id, previous)
        supported.update(declared)
    products = {kind: {ref: product for ref, product in rows.items() if (kind, ref) in supported}
                for kind, rows in expected.items()}
    if not previous_deliveries:
        cache[key] = deepcopy(products)
    return products

def _baseline_product_views(loop, registered_answer_ref, *, canonical_products=None, answer=None, members=None):
    """Fresh qualify one exact sealed expectation after explicit selection."""
    if answer is None:
        answer = read_answer(loop.session_id, registered_answer_ref)
    expected = _baseline_expected_views(loop, registered_answer_ref, answer=answer)
    if not answer_sources_current(loop, answer['source_snapshot']):
        raise ContractError('stale_answer_baseline', '原接受答案当前来源或完整必要用途不可核。')
    snapshot = answer['source_snapshot']
    if members is not None:
        if any(ref not in expected[kind] for kind, ref in members):
            raise ContractError('stale_answer_baseline', '所选成员未在准确原答中发布。')
        expected = {kind: {ref: value for ref, value in rows.items() if (kind, ref) in members}
                    for kind, rows in expected.items()}
        snapshot = {kind + 's': list(rows.values()) for kind, rows in expected.items()}
    gaps = None
    if canonical_products is None:
        receipt_ids = _snapshot_receipt_ids(snapshot)
        claims, artifacts, gaps, _, effects = collect_products(
            loop.context.analysis_state, loop.session_id, receipt_ids=receipt_ids)
        canonical_products = _product_maps(claims, artifacts, effects)
    products = {kind: {} for kind in expected}
    for kind, rows in expected.items():
        for ref, prior in rows.items():
            subject = _product_subject(prior) if kind == 'claim' else None
            base = canonical_products[kind].get(ref)
            rebuilt = _rebuild_product_view(base, subject) if base is not None and kind == 'claim' else base
            if rebuilt != prior:
                exc = ContractError('stale_answer_baseline', '准确原产品的完整原件、范围或资格不能重新核定。', path=[kind, ref])
                try:
                    scope = loop.context.workspace_scope
                    _archive_product_failure(loop, getattr(loop, '_active_request_frame', None), None, '', exc,
                        kind, ref, prior, rebuilt, selection={'answer_ref': registered_answer_ref,
                        'subject': subject, 'collect_gaps': gaps, 'workspace_scope': vars(scope)}, stage='baseline_rebuild')
                except Exception:
                    pass  # Preserve the first refusal if observation fails.
                raise exc
            products[kind][ref] = rebuilt
    return products


def rewrite_original_targets(loop, history, ids):
    """Use active canonical original requests for the exact selected answer."""
    from .requirements import canonical_request_sources

    roots = [r for r in loop.context.analysis_state.answer_requirements if r['id'] in ids
             and r.get('lifecycle_status') == 'active' and r.get('request_root')]
    if not roots or len(roots) != len(ids) or {r['id'] for r in roots} != set(ids):
        raise ContractError('answer_baseline', '准确原接受对象没有唯一可核的活动原目标。')
    originals = canonical_request_sources(history, {r['source_message_ref'] for r in roots}, loop.session_id)
    if any(originals[r['source_message_ref']] != r['original_text'] or r['source_start'] != 0
           or r['source_end'] != len(r['original_text']) for r in roots):
        raise ContractError('answer_baseline', '原答案关联的规范原目标不可核。')
    return roots


def _answer_origins(loop, read=None, *, confirmations=None):
    return CanonicalAnswerOrigins(loop.context.analysis_state, read or (lambda ref: read_answer(loop.session_id, ref)),
                                  sessions_root=get_config().sessions_resolved, confirmations=confirmations)


def _selected_rewrite_basis(loop, history, effective_requirements, read=None):
    """Only the current canonical root/style can select an exact baseline."""
    from .turns import current_request_root

    state = loop.context.analysis_state
    root = current_request_root(state, history.messages)
    if not root or not (answer_id := root.get('source_answer_id')):
        return None
    relations = root.get('context_sources', ())
    styles = [r for r in effective_requirements if r.get('lifecycle_status') == 'active'
              and r.get('presentation_role') == 'style' and r['source_message_ref'] == root['source_message_ref']]
    if not styles or any(r.get('source_answer_id') != answer_id or r.get('context_sources') != relations for r in styles):
        raise ContractError('answer_baseline', '当前改写原答案与规范范围登记不一致。')
    roots = rewrite_original_targets(loop, history, [rel['requirement_id'] for rel in relations])
    by_id = {r['id']: r for r in roots}
    if any(any(by_id[rel['requirement_id']].get(k, {}) != rel[k]
               for k in ('source_message_ref','business_scope','source_data_identities')) for rel in relations):
        raise ContractError('answer_baseline', '本次已选原目标来源或范围变化。')
    refs = [ref for ref in state.accepted_answers if ref['answer_id'] == answer_id]
    if len(refs) != 1:
        raise ContractError('answer_baseline', '当前改写没有唯一原接受对象。')
    ref, = refs
    from data_agent.agent.execution_authorization import require_resolved_reference
    require_resolved_reference(loop, ref)
    if read is None:
        query = _answer_origins(loop)
        expanded = _expanded_public_history(history.messages, loop.session_id, strict=True)
        headers = [h for h in query.headers(expanded, before_request=root['source_message_ref'])
                   if h[2]['answer_ref'] == ref]
        answer = query.open(headers[0], strict=True).answer if len(headers) == 1 else None
    else:
        answer = read(ref)
    if (answer is None or root.get('source_data_identities') != answer['source_snapshot']['data_identities']
            or not by_id.keys() <= {r['id'] for r in answer['source_snapshot']['requirements'] if not r['withdrawn']}):
        raise ContractError('answer_baseline', '本次所选原接受对象、原目标或来源身份不可核。')
    return ref, answer, roots


def answer_baselines(loop, history=None, *, read=None, answer_id=None, answers=None, settlement=None, reused=None):
    """Project only canonically associated accepted replies as comparison."""
    state = loop.context.analysis_state
    if answers is None:
        history = history or load_canonical_history(loop.session_id)
        query = _answer_origins(loop, read)
        messages = _expanded_public_history(history.messages, loop.session_id)
        answers = (origin.answer for header in query.headers(messages)
                   if (answer_id is None or header[2]['answer_ref']['answer_id'] == answer_id)
                   and (origin := query.open(header)) is not None)
    goals = {r['id'] for r in state.answer_requirements
             if r.get('lifecycle_status') == 'active' and (r['semantic_kind'] == 'result' or r.get('request_root'))}
    result = []
    settlement = settlement or _host_settlement_current
    for answer in answers:
        if reused and answer['answer_id'] in reused:
            result.append(reused[answer['answer_id']])
            continue
        try:
            source = answer['source_snapshot']
            ids = [r['id'] for r in source['requirements'] if r['id'] in goals and not r['withdrawn']]
            if not ids:
                continue
            baseline = {'answer_id': answer['answer_id'], 'session_id': loop.session_id,
                        'turn_id': answer['turn_id'], 'content_sha256': answer['content_sha256'],
                        'source_requirement_ids': ids, 'requirement_outcomes': deepcopy(answer['requirement_outcomes']),
                        'data_identities': source['data_identities']}
            baseline['requirements'] = [{k: v for k, v in r.items() if k not in {'answer_baseline', 'business_answer_baselines'}}
                                        for r in source['requirements']]
            products = _product_maps(source['claims'], source['artifacts'], source.get('effects', []))
            accepted = list(accepted_render_rows(answer))
            published = []
            published_refs = {rid: set() for rid in ids}
            for trace in accepted:
                kind, ref = trace['kind'], trace['ref']
                if kind not in products:
                    continue
                row = _product_manifest_entry(kind, products[kind][ref], digest_key='product_sha256')
                if trace.get('rendered_text'):
                    row['requirement_ids'] = trace['requirement_ids']
                    for rid in trace['requirement_ids']:
                        if rid in published_refs:
                            published_refs[rid].add(ref)
                else:
                    del row['product_sha256']
                published.append(row)
            origins = []
            source_requirements = {r['id']:r for r in source['requirements']}
            for trace in answer['render_trace']:
                if trace['kind'] != 'request' or trace.get('semantic_reviewed') is not True and not any(
                        settlement(source_requirements[rid], answer, trace) for rid in trace['requirement_ids']
                        if rid in source_requirements):
                    continue
                for rid in trace['requirement_ids']:
                    original = source_requirements.get(rid, {})
                    if rid not in ids or not original.get('request_root'):
                        continue
                    for check in trace.get('obligation_checks', []):
                        row = {'requirement_id':rid, 'source_turn':original['source_turn'],
                               'source_request': original.get('source_request', original['text']),
                               'source':deepcopy(check['source']), 'kind':check['kind']}
                        refs = [ref for ref in check['support_refs'] if ref in published_refs[rid]]
                        if refs:
                            row['products'] = refs
                        if row not in origins and trace['disposition'] == 'accepted':
                            origins.append(row)
            published_text = [deepcopy(t) for t in accepted
                              if t['kind'] == 'text' and t.get('rendered_text') and t.get('semantic_reviewed') is True]
            published_checks = {
                rid: _published_obligation_checks(answer, source_requirements[rid], refs | {
                    part['part_id'] for part in published_text if rid in part['requirement_ids']},
                    settlement=settlement)
                for rid, refs in published_refs.items() if refs}
            result.append(dict(baseline, body=answer['body'], published_products=published,
                obligation_origins=origins, published_checks=published_checks,
                rule_context=answer.get('review_context', {}).get('rule_context', {}),
                claims=deepcopy(source['claims']),
                published_text=published_text))
        except (ValueError, OSError, KeyError, TypeError):
            continue
    return result


def _published_obligation_checks(answer, requirement, visible, *, settlement=None):
    """Historical span checks need original review and actual visible support."""
    settlement = settlement or _host_settlement_current
    checks = []
    for trace in answer['render_trace']:
        if (trace['kind'] == 'request' and requirement['id'] in trace['requirement_ids']
                and (trace.get('semantic_reviewed') is True or settlement(requirement, answer, trace))):
            for check in trace.get('obligation_checks', ()):
                if (check['outcome'] == 'satisfied' and check['support_refs']
                        and set(check['support_refs']) <= visible and check not in checks):
                    checks.append(deepcopy(check))
    return checks


def _verify_carried_checks(answer, requirement_id, prior):
    requirement = next((row for row in answer['source_snapshot']['requirements']
                        if row['id'] == requirement_id), None)
    visible = {row['ref'] for row in accepted_render_rows(answer, {'claim', 'artifact', 'effect'}, visible=True)
               if requirement_id in row['requirement_ids']}
    text_parts = prior.get('text_parts', ())
    if any(part not in answer['render_trace'] for part in text_parts):
        raise ContractError('prior_delivery', '沿用的原文字不属于准确原答。')
    carried = {ref for ids in prior['products'].values() for ref in ids}
    support = (visible & carried) | {part['part_id'] for part in text_parts}
    checks = _published_obligation_checks(answer, requirement, support) if requirement else []
    if any(check not in checks for check in prior['obligation_checks']):
        raise ContractError('prior_delivery', '沿用的结算段在原答中没有相同审核和可见成员。')


def _host_settlement_current(requirement, answer, trace):
    """Read-only validation of the exact stored AA's mechanical proof.

    Never reclassify an old original request with the current prose policy.
    Callers still fresh-check canonical AA identity, sources, methods and
    products. Changed duties cannot inherit this historical-only authority.
    """
    checks = trace.get('host_obligation_checks')
    if not checks or trace.get('disposition') != 'accepted' or trace.get('kind') != 'request':
        return False
    original = requirement.get('source_request', '')
    selected = {row['ref'] for row in accepted_render_rows(answer, {'claim', 'artifact', 'effect'}, visible=True)
                if requirement['id'] in row['requirement_ids']}
    selected.update(ref for refs in prior_delivery_products(requirement).values() for ref in refs)
    cursor = 0
    for check in sorted(checks, key=lambda row: row['source']['start']):
        start, end = check['source']['start'], check['source']['end']
        if (type(start) is not int or type(end) is not int or not cursor <= start < end <= len(original)
                or original[cursor:start].strip() or check.get('outcome') != 'satisfied'
                or not check.get('support_refs') or not set(check['support_refs']) <= selected):
            return False
        cursor = end
    return not original[cursor:].strip() and checks == trace.get('obligation_checks')


def source_lookups(loop, history, request_id, *, failure=None, messages=None):
    """Project current source existence from original call messages, never prose.

    This is available context for the one review, not another original duty or
    a failure ledger. Publication rechecks storage rather than trusting a reason.
    """
    from data_agent.agent.execution_scope import dataset_arguments_for_tool
    from data_agent.session.history import request_message_owners
    from data_agent.tools.registry import registry
    roots = {r['id']: r for r in loop.context.analysis_state.answer_requirements
             if r.get('request_root') and r.get('source_message_ref') == request_id
             and r.get('lifecycle_status') == 'active'}
    from .requirements import missing_source_clauses, selected_business_owners
    owners = roots.keys() | selected_business_owners(loop.context.analysis_state, roots).keys()
    calls, result = {}, []
    for index, (owner, message) in enumerate(request_message_owners(history.messages if messages is None else messages)):
        if message.get('role') == 'user':
            calls.clear()
        if owner != request_id:
            continue
        if message.get('role') == 'assistant':
            for call in message.get('tool_calls', []):
                if call['id'] in calls:
                    raise ContractError('call_gap_identity', '当前原请求的工具调用身份重复，不能投影缺口。')
                calls[call['id']] = (call.get('function', {}), index)
        issue = message.get('tool_issue', {})
        if message.get('role') != 'tool':continue
        call_id = message.get('tool_call_id')
        original = calls.pop(call_id, None)
        if (issue.get('request_id', request_id) != request_id
                or issue.get('fault_scope') != 'call' or issue.get('recoverability') != 'correct_proposal'
                or issue.get('code') in {'missing_source_origin', 'missing_source_next_step'}
                or not owners.intersection(issue.get('requirement_ids', []))):continue
        call, call_index = original if original is not None else ({}, None)
        if not call or call.get('name') != issue.get('tool_name'):
            raise ContractError('call_gap_identity', '缺口没有本次原工具调用归属。')
        arguments = call.get('arguments', {})
        if isinstance(arguments, str):arguments = strict_loads(arguments)
        gap = issue.get('source_gap')
        matching_roots = roots.keys() & set(issue['requirement_ids'])
        if gap and gap['request_id'] == request_id and matching_roots:
            datasets = gap['datasets']
        else:
            gap = None
            datasets = dataset_arguments_for_tool(registry, call['name'], arguments)
        presence = {name: loop.context.workspace._publication_dataset_exists(name) for name in datasets}
        if gap is None and issue.get('code') == 'dataset_missing' and len(matching_roots) == 1:
            current_root = roots[next(iter(matching_roots))]
            missing = [name for name, exists in presence.items()
                       if not exists and isinstance(name, str)
                       and missing_source_clauses(current_root, name)]
            if missing:
                gap = {'datasets': missing}
        if gap and failure is not None and not any(presence.values()):
            if gap.get('next_step'):
                failure['next_step'] = gap['next_step']
            failure['datasets'] = list(dict.fromkeys([*failure.get('datasets', ()), *gap['datasets']]))
        for name, exists in presence.items():
            item = {'kind':'dataset_presence' if exists else 'dataset_absence','dataset':name,'source_request_id':request_id,
                    'tool_call_id':call_id,'tool_name':call['name'],'call_message_index':call_index}
            if item not in result:result.append(item)
    return result


def _completed_source_change_requests(root, owners, scoped, projected, origins):
    """Keep completed, version-bound work in the accepted answer for that version."""
    owner_id = root.get('business_requirement_id') if root else None
    if owner_id not in owners:
        return set()
    replacements = [c for c in owners[owner_id].get('business_changes', []) if c.get('operation') == 'replace_source']
    consumed = set()
    superseded, active_requests = {}, set()
    for change in reversed(replacements):
        # A later operation must consume the exact object this transition
        # produced. An alias can be reused for a different object.
        request_id = change['source_message_ref']
        output = (change['replacement'], encode(change['new_identity']))
        if output in consumed:
            superseded.setdefault(request_id, []).append(change)
        else:
            active_requests.add(request_id)
        consumed.add((change['data'], encode(change['old_identity'])))
    changes = {rid: rows for rid, rows in superseded.items() if rid not in active_requests}
    current_id = root['source_message_ref']
    continuations = {
        req['id']: sources for req in scoped
        if req.get('business_requirement_id') == owner_id
        and req.get('business_request', {}).get('action') == 'continue_analysis'
        and (sources := req.get('source_data_identities'))
        and all((name, encode(identity)) in consumed for name, identity in sources.items())
    }
    from .requirements import analysis_obligation_sources
    alias_measurement = (root.get('business_request', {}).get('action') == 'replace_current_analysis_source'
                         and bool(analysis_obligation_sources(root)))
    changed_starts = {req['id'] for req in scoped if alias_measurement
                      and req.get('business_request', {}).get('action') == 'start_analysis'
                      and req.get('business_requirement_id') == owner_id}
    older = {r['source_turn']: r for r in projected if r.get('request_root') and not r['withdrawn']
             and r['source_turn'] != current_id
             and (r['source_turn'] in changes or r['id'] in continuations or r['id'] in changed_starts)}
    if not older:
        return set()
    closed = set()
    duty_fields = ('text', 'source_request', 'business_request', 'business_continuation', 'required_business_effects',
                   'necessary_scope', 'required_delivery_contracts', 'required_delivery_refs')
    for origin in origins:
        original = older.get(origin.request_id)
        if original is None or origin.business_id != owner_id:
            continue
        answer = origin.answer
        snapshot = answer['source_snapshot']
        prior = next((r for r in snapshot['requirements']
                      if r['id'] == original['id'] and r['source_turn'] == origin.request_id), None)
        if prior is None or any(prior.get(key) != original.get(key) for key in duty_fields):
            continue
        produced = {row['ref'] for row in accepted_render_rows(answer, {'claim', 'artifact', 'effect'}, visible=True)
                    if prior['id'] in row['requirement_ids']}
        closed_parts = [row for row in accepted_render_rows(answer, {'request'})
                        if prior['id'] in row['requirement_ids']
                        and (row.get('semantic_reviewed') is True or _host_settlement_current(prior, answer, row))]
        checks = [check for row in closed_parts for check in row.get('obligation_checks', ())]
        if (prior.get('gap') or prior.get('pending_deliveries') or not checks
                or any(check['outcome'] != 'satisfied' for check in checks)
                or not any(row['requirement_id'] == prior['id'] and row['status'] == 'answered'
                           for row in answer['requirement_outcomes'])
                or not produced.intersection(ref for check in checks for ref in check['support_refs'])):
            continue
        if original['id'] in changed_starts:
            original_sources = prior.get('business_context', {}).get('source_data_identities', {})
            if original_sources and all((name, encode(identity)) in consumed for name, identity in original_sources.items()):
                closed.add(original['id'])
            continue
        if original['id'] in continuations:
            if prior.get('business_context', {}).get('source_data_identities') == continuations[original['id']]:
                closed.add(original['id'])
            continue
        # The original commit checked that required effects executed even when
        # the answer rendered the measured result without an operation block.
        proved = {e['object']['identity'].get('change_sha256') for e in snapshot['effects']
                  if e.get('action') == 'replace_current_analysis_source'
                  and e.get('object', {}).get('identity', {}).get('business_requirement_id') == owner_id
                  and e.get('details', {}).get('source_message_ref') == origin.request_id}
        if all(digest(encode(change)) in proved for change in changes[origin.request_id]):
            closed.add(original['id'])
    return closed


def _snapshot_receipt_ids(host):
    return ({basis['receipt_id'] for claim in host['claims'] for basis in claim['basis_refs']}
            | {a['target']['receipt_id'] for a in host['artifacts'] if a.get('target', {}).get('receipt_id')}
            | {e['receipt_id'] for e in host.get('effects', [])})


def _rewrite_candidates(session_id, headers, request, recent_requests):
    """Locate canonical replies without opening unselected accepted objects."""
    from data_agent.agent.request_language import QUOTED_HISTORY_NAME, literal_business_title
    from .turns import AUXILIARY_HISTORY_BYTES

    import re
    current = request.casefold()
    labels = {label.casefold() for match in re.findall(QUOTED_HISTORY_NAME, request)
              for label in match if label}
    terms = set(re.findall(r'[a-z0-9_]+|[\u4e00-\u9fff]', current))
    ranked = []
    for index, (root, _, message, _) in enumerate(headers):
        if root.get('lifecycle_status') != 'active':
            continue
        ref = message['answer_ref']
        aid, source, original = ref['answer_id'], root['source_message_ref'], root['original_text']
        sha = ref.get('content_sha256')
        if not sha or message.get('answer_sha256', sha) != sha:
            continue
        title = literal_business_title(original)
        names = {label.casefold() for match in re.findall(QUOTED_HISTORY_NAME, original)
                 for label in match if label}
        named = bool(labels & names or title and title[1].strip().casefold() in current)
        candidate_terms = set(re.findall(r'[a-z0-9_]+|[\u4e00-\u9fff]', original.casefold()))
        priority = (aid in request, named, len(terms & candidate_terms), source in recent_requests, index)
        row = {'answer_id': aid, 'session_id': session_id, 'content_sha256': sha,
               'source_requirement_ids': [root['id']],
               'original_requests': [original] if aid in request or named or source in recent_requests else []}
        ranked.append((priority, row))
    candidates = {}
    remaining = AUXILIARY_HISTORY_BYTES
    for _, row in sorted(ranked, key=lambda item: item[0], reverse=True):
        size = len(encode(row).encode('utf-8'))
        if size <= remaining:
            candidates[row['answer_id']] = row
            remaining -= size
    return candidates


def snapshot_for_turn(loop, *, _save=True, with_baselines=False, offer_rewrites=False,
                      verify_read_sources=(), previous_read=None, rewrite_source=None, issued_receipts=None,
                      excluded_artifacts=()):
    from .turns import current_request_root

    state = loop.context.analysis_state
    if current_request_root(state, loop.messages) is None:
        raise ContractError('request_origin', '当前请求没有唯一规范原问。')
    if _save:
        loop._auto_save()
    history = load_canonical_history(loop.session_id)
    root = current_request_root(state, history.messages)
    if root is None:
        raise ContractError('request_origin', '当前请求没有唯一规范原问。')
    return _snapshot_for_request(loop, history, root, root['source_message_ref'],
        with_baselines=with_baselines, offer_rewrites=offer_rewrites, verify_read_sources=verify_read_sources,
        previous_read=previous_read, rewrite_source=rewrite_source, issued_receipts=issued_receipts,
        excluded_artifacts=excluded_artifacts)


def _snapshot_for_request(loop, history, root, last_request, *, with_baselines=False,
                          offer_rewrites=False, verify_read_sources=(), previous_read=None,
                          rewrite_source=None, issued_receipts=None, issued_products=None, excluded_artifacts=()):
    from .turns import prior_request_context
    from .requirements import load_confirmed_scope_requirements, request_business_owners, selected_business_owners
    from .native import project_filter_claim_subject

    state = loop.context.analysis_state
    confirmation_records = _read_confirmation_records(loop)
    amendment_ownership = {}
    effective_requirements = load_confirmed_scope_requirements(state, history,
        confirmation_records=confirmation_records, amendment_ownership=amendment_ownership)
    current = set(loop.context.turn_requirement_ids)
    current.update(r['id'] for r in state.answer_requirements
                   if r.get('source_message_ref') == last_request
                   or r.get('retired_by', {}).get('source_message_ref') == last_request
                   or any(ref['source_message_ref'] == last_request for ref in r.get('continuation_refs', [])))
    owners = request_business_owners(state, root) if root else {}
    rewrite = bool(root and root.get('source_answer_id'))
    mode = ('result_followup' if rewrite else 'analysis' if current_request_uses_data(loop) or owners
            else 'consultation')
    from .answer_source import complete_reads, source_context

    archive_errors, archive_digests = [], []
    expanded = _expanded_public_history(history.messages, loop.session_id, errors=archive_errors,
                                        archive_digests=archive_digests)
    failure = {}
    lookups = source_lookups(loop, history, last_request, failure=failure, messages=expanded)
    complete = complete_reads(loop, last_request)
    read_paths = {(path, sha) for path, sha, _, _ in complete}
    from data_agent.agent.execution_authorization import verified_rewrite_selection
    rewrite_selection = verified_rewrite_selection(loop, root) if root else None
    if rewrite_selection:
        ref = rewrite_selection['answer_ref']
        read_paths.add((ref['path'], ref['sha256'].removeprefix('sha256:')))
    offered = {ref['answer_id']: ref for ref in state.accepted_answers}
    pinned = rewrite_source[:2] if rewrite_source is not None else None

    def read_original(ref):
        if pinned is not None and ref == pinned[0]:
            return pinned[1]
        return read_answer(loop.session_id, ref)

    query = _answer_origins(loop, read_original, confirmations=confirmation_records)
    headers = {header[2]['answer_ref']['answer_id']: header
               for header in query.headers(expanded, before_request=last_request)}
    origins = {}

    def open_origin(aid):
        if aid not in origins:
            origins[aid] = query.open(headers[aid])
        return origins[aid]

    def read_relevant(ref):
        aid = ref['answer_id']
        if aid in headers and headers[aid][2]['answer_ref'] == ref and (origin := open_origin(aid)):
            return origin.answer
        return None

    selection = _selected_rewrite_basis(loop, history, effective_requirements, read_relevant)
    shared_rewrite_needs = set()
    exact_rewrite_origins = set()
    rewrite_origins_by_requirement = {}
    if selection:
        _, original, selected_roots = selection
        selected_ids = {req['id'] for req in selected_roots}
        businesses = selected_business_owners(state, selected_ids)
        for row in original['source_snapshot']['requirements']:
            if row['id'] not in selected_ids:
                continue
            allowed_origins = rewrite_origins_by_requirement.setdefault(row['id'], {original['answer_id']})
            # Older sealed answers can point to the exact original work. Open
            # the marked original as an identity locator, then qualify members.
            legacy_anchor = row.get('inherited_answer')
            for anchor in [*prior_delivery_records(row), *([legacy_anchor] if legacy_anchor else [])]:
                ref = anchor.get('answer_ref', {})
                header = headers.get(ref.get('answer_id'))
                if header and header[2]['answer_ref'] == ref and header[2]['reply_id'] == anchor['reply_id']:
                    exact_rewrite_origins.add(ref['answer_id'])
                    allowed_origins.add(ref['answer_id'])
        visible = {row['ref'] for row in accepted_render_rows(original, {'claim'}, visible=True)}
        claims = [c for c in original['source_snapshot']['claims']
                  if c['id'] in visible and c.get('target', {}).get('source_scope')]
        # A displayed fact can still fulfill a separately confirmed use of
        # that same proof. This adds no source selection or execution grant.
        shared_rewrite_needs = {req['id'] for req in effective_requirements
            if req.get('request_root') and req.get('lifecycle_status') == 'active'
            and req.get('business_requirement_id') in businesses
            and any(project_filter_claim_subject(claim, need['scope'], req.get('source_data_identities', {}))
                    for need in req.get('necessary_deliveries', ()) if need['kind'] == 'measurement'
                    for claim in claims)}
    from types import SimpleNamespace
    scoped = SimpleNamespace(
        answer_requirements=[r for r in effective_requirements
            if current_publication_requirement(r) and presentation_applies(r, last_request)
            and (r['id'] in current or r['id'] in shared_rewrite_needs or
                 r.get('lifecycle_status') == 'active' and r.get('business_requirement_id') in owners)],
        hypothesis_sets=deepcopy(state.hypothesis_sets), business_roots=state.answer_requirements,
        tool_receipts=state.tool_receipts, analysis_plan=state.analysis_plan,
    )
    answer_ids = {r['source_answer_id'] for r in scoped.answer_requirements if r.get('source_answer_id')}
    members = {r['source_message_ref'] for r in scoped.answer_requirements}
    history_members = ({r['source_message_ref'] for r in scoped.answer_requirements
                        if r['id'] in shared_rewrite_needs} if selection else members)

    prior_requests = prior_request_context(loop.session_id, history, last_request, expanded=expanded)
    for aid, (original, _, message, _) in headers.items():
        ref = message['answer_ref']
        if (aid in answer_ids or aid in exact_rewrite_origins or original['source_message_ref'] in history_members
                or (ref['path'], ref['sha256'].removeprefix('sha256:')) in read_paths):
            open_origin(aid)
    related = [origin.answer for origin in origins.values() if origin is not None]
    source_answers = {a['answer_id']: a for a in related if a['answer_id'] in answer_ids}

    inherited_origins = [origin for origin in origins.values()
                         if origin is not None and origin.request_id in members]

    current_deliveries = {d['id'] for req in scoped.answer_requirements for d in req.get('necessary_deliveries', [])}
    relevant = set(issued_receipts or ())
    if issued_receipts is None:
        relevant.update(loop.context.turn_receipt_ids)
        for answer in related:
            relevant.update(_snapshot_receipt_ids(answer['source_snapshot']))
        active_ids = {r['id'] for r in scoped.answer_requirements if r.get('lifecycle_status') == 'active'}
        relevant.update(r['id'] for r in state.tool_receipts if active_ids.intersection(r.get('requirement_ids', []))
                        or current_deliveries.intersection(r.get('required_delivery_ids', [])))
    from .deliveries import catalogue, formal_product_owners, product_admissions, project_deliveries
    hypotheses = [ref for ref in state.hypothesis_sets if ref.get('business_requirement_id') in owners]
    if issued_products is None:
        issued_products = collect_products(state, loop.session_id, receipt_ids=relevant,
            hypothesis_refs=hypotheses, _with_rows=True,
            previous_checks=previous_read.native_checks if previous_read else None)
    all_claims, all_artifacts, all_gaps, _, all_effects, collected_rows, native_checks = issued_products
    if excluded_artifacts:
        all_artifacts = [artifact for artifact in all_artifacts if artifact['id'] not in excluded_artifacts]
        collected_rows = _restrict_catalogue(collected_rows, all_claims, all_artifacts, all_effects)
    claims=[c for c in all_claims if all(p["receipt_id"] in relevant for p in c["basis_refs"])]
    canonical_products = _product_maps(all_claims, all_artifacts, all_effects)
    qualified = {}

    def qualify(ref):
        key = encode(ref)
        if key not in qualified:
            answer = read_relevant(ref)
            if answer is None:
                raise ContractError('stale_answer_baseline', '原接受答案当前不可读。')
            qualified[key] = _baseline_product_views(loop, ref, canonical_products=canonical_products, answer=answer)
        return qualified[key]

    selected_products = qualify(selection[0]) if selection else None
    # Select one actual subject view from the same proved claim. An original
    # parent window is chosen only by a real necessary delivery, never by a
    # model-selected alias or by dropping the target's range parameters.
    from .requirements import analysis_obligation_sources, scoped_analysis_deliveries
    scopes = [(d['scope'], req.get('source_data_identities', {}), True)
              for req in scoped.answer_requirements for d in req.get('necessary_deliveries', [])
              if d['kind'] == 'measurement']
    if local_scopes := scoped_analysis_deliveries(root):
        local_sources = analysis_obligation_sources(root)
        scopes.extend((scope, local_sources, False) for scope in local_scopes)
    subject_views = []
    for index, claim in enumerate(claims):
        proof = claim.get('target', {}).get('source_scope')
        if not proof:
            continue
        views = {}
        for scope, sources, parent_only in scopes:
            view = project_filter_claim_subject(claim, scope, sources)
            if view is not None and (not parent_only or view['target']['dataset'] == proof['source_dataset']):
                views.setdefault(encode(view), view)
        if len(views) > 1:
            raise ContractError('filter_scope_subject', '同一实际统计不能被绑定为冲突的原来源范围。')
        if views:
            claims[index] = next(iter(views.values()))
            if claims[index] != claim:
                subject_views.append(claims[index])
    artifacts=[a for a in all_artifacts if a.get("target",{}).get("receipt_id") in relevant]
    effects=[e for e in all_effects if e["receipt_id"] in relevant]
    gaps=[g for g in all_gaps if g.get("receipt_id") in relevant or g.get("hypothesis_id")]
    if not any(r.get("lifecycle_status") == "active" for r in scoped.answer_requirements):
        claims, artifacts, effects = [], [], []
    rows = _restrict_catalogue(collected_rows, claims, artifacts, effects)
    if subject_views:
        replacements = {row['id']: row for row in catalogue(subject_views, state=state)}
        rows = [replacements.get(row['id'], row) for row in rows]
    rows, delivery_projection = project_deliveries(scoped.answer_requirements, claims, artifacts,
        effects=effects, product_gaps=gaps, rows=rows, amendment_ownership=amendment_ownership)
    from .continuation_view import (bare_continuation_without_readback, explicit_cumulative_readback,
                                    partial_delivery_refs, prior_measurement_demand,
                                    prior_measurement_operand)
    requested_measurement = prior_measurement_operand(root)
    missing_readback = (requested_measurement is None
                        and bare_continuation_without_readback(root)
                        and prior_measurement_demand(root)
                        and not explicit_cumulative_readback(root))
    bindings = bind_requirements(scoped, claims, artifacts, effects=effects, source_answers=source_answers,
        product_gaps=gaps, catalogue_projection=(rows, delivery_projection), request_id=last_request,
        allow_original_duties=not missing_readback)
    source_status = {}
    identities = loop.context.workspace._publication_source_identities()
    for req in scoped.answer_requirements:
        if req.get("lifecycle_status") != "active":
            continue
        targets = target_datasets(req)
        changed = [name for name, identity in req.get("source_data_identities", {}).items()
                   if not isinstance(identity, dict) or identities.get(name) != identity
                   or not identity.get('version_id') or not identity.get('fingerprint')]
        missing = [name for name in targets if name not in identities]
        if failure and not missing and req['id'] == root['id']:
            missing = [name for name in failure.get('datasets', ()) if name not in identities]
        source_status[req['id']] = (targets, changed, missing)
        # A concrete execution failure takes precedence over source diagnostics.
        binding = bindings.setdefault(req['id'], {})
        if (binding.get('gap') or {}).get('status') == 'failed':
            continue
        if changed:
            binding['gap'] = {'status':'evidence_insufficient', 'reason':'原业务目标的来源版本已变化：'
                + ', '.join(changed) + '；保留其他同版独立交付，变化来源须显式换版。'}
        elif missing:
            binding['gap'] = {'status':'evidence_insufficient', 'reason':'当前会话没有数据集：'
                + ', '.join(missing) + '。'}
    if rewrite:
        owned = {cid for value in bindings.values() for key in ('claim_ids', 'context_claim_ids')
                 for cid in value.get(key, ())}
        claims = [claim for claim in claims if claim['id'] in owned]
    projected = project_requirements(scoped, history, bindings, verified_history=None if archive_errors else expanded)
    settlements = {}

    def settled(requirement, answer, trace):
        key = (answer['answer_id'], requirement['id'], trace['part_id'])
        if key not in settlements:
            settlements[key] = _host_settlement_current(requirement, answer, trace)
        return settlements[key]

    candidates = (_rewrite_candidates(loop.session_id, headers.values(), root['original_text'],
                                      {row['request_id'] for row in prior_requests})
                  if offer_rewrites and root else {})
    reused = {rewrite_source[2]['answer_id']: rewrite_source[2]} if rewrite_source is not None else {}
    baselines = {b['answer_id']: b for b in answer_baselines(loop, answers=related, settlement=settled, reused=reused)}

    completed_changes = _completed_source_change_requests(root, owners, scoped.answer_requirements,
                                                           projected, inherited_origins)
    if completed_changes:
        projected = [r for r in projected if r['id'] not in completed_changes]
        scoped.answer_requirements = [r for r in scoped.answer_requirements if r['id'] not in completed_changes]
        delivery_projection = {need: item for need, item in delivery_projection.items()
                               if item['requirement_id'] not in completed_changes}

    canonical={r['id']:r for r in scoped.answer_requirements}
    for req in projected:
        original=canonical[req['id']]
        aid = original.get('source_answer_id')
        if not aid:
            continue
        if aid not in baselines:
            req['gap'] = {'status':'evidence_insufficient', 'reason':'原接受答案正文、归属或来源版本不可核；不能以当前产品替代改写基线。'}
        elif req.get('answer_style'):
            baseline = baselines[aid]
            req['answer_baseline'] = {'answer_id': aid, 'answer_ref': headers[aid][2]['answer_ref'],
                'requirement_outcomes': baseline['requirement_outcomes'], 'obligation_origins': baseline['obligation_origins']}
    from .requirements import project_current_uses
    current_use_views = []
    for use in project_current_uses(scoped, bindings, delivery_projection):
        base = canonical_products['claim'].get(use['ref'])
        if base is None or not base.get('target', {}).get('source_scope'):
            continue
        product = project_filter_claim_subject(base, use['scope'], use['data_identities'])
        if product is None:
            raise ContractError('current_use_view', '实际已匹配必要用途无法重建同一原产品对象。')
        current_use_views.append({k: use[k] for k in ('requirement_id', 'delivery_id', 'kind', 'ref')})
        current_use_views[-1].update(subject=_product_subject(product), scope=deepcopy(product['scope']),
            subject_data_identities=deepcopy(product['target']['subject_data_identities']),
            view_sha256=digest(encode(product)))
    matched_products = _product_maps(claims, artifacts, effects)
    if selected_products is not None:
        # Display follows the exact selected AA. Necessary matching above keeps
        # its own real subject/current obligations instead of retargeting A.
        claims, artifacts, effects = (
            [selected_products[kind].get(p['id'], p) for p in products]
            + [p for ref, p in selected_products[kind].items() if ref not in matched_products[kind]]
            for kind, products in (('claim', claims), ('artifact', artifacts), ('effect', effects)))
    current_use_views.sort(key=lambda u: (u['requirement_id'], u['delivery_id'], u['kind'], u['ref']))
    deliveries_by_id = {d['id']:d for r in canonical.values() for d in r.get('necessary_deliveries', [])}
    for req in projected:
        original=canonical[req["id"]]
        req.setdefault("pending_deliveries", [])
        if original.get('request_root') and original.get('source_message_ref') == last_request:
            authorization = original.get('execution_authorization', {})
            if authorization.get('status') == 'rejected':
                from data_agent.agent.execution_authorization import rejected_publication_boundary
                req['execution_boundary'] = rejected_publication_boundary(loop)
        targets, changed, missing = source_status.get(original['id'], ([], [], []))
        if (req.get("gap") or {}).get("status")=="failed":req["gap_context"]={"code":"execution_failed","datasets":targets}
        elif original.get("source_binding",{}).get("status")=="pending":req["gap_context"]={"code":"source_replacement_pending","datasets":targets}
        elif changed:req["gap_context"]={"code":"source_version_changed","datasets":changed}
        elif missing:
            req['gap_context'] = {'code': 'dataset_missing', 'datasets': missing}
            if failure and req['id'] == root['id'] and missing == failure.get('datasets') and failure.get('next_step'):
                req['gap_context']['next_step'] = failure['next_step']
        req["verified_limits"]=(deepcopy(lookups) if original.get('request_root')
                                and original.get('source_message_ref') == last_request else [])
        business = original.get('business_requirement_id', original['id'])
        owners = {r['id'] for r in scoped.answer_requirements
                  if r.get('lifecycle_status') == 'active'
                  and (r['id'] == original['id'] or r.get('business_requirement_id', r['id']) == business)}
        for gap in gaps:
            item = gap.get('public_context')
            if (item and item['kind'] == 'source_unit'
                    and owners.intersection(gap.get('requirement_ids', []))
                    and item not in req['verified_limits']):
                req['verified_limits'].append(deepcopy(item))
        necessary = [*original.get('necessary_deliveries', []),
                     *(deliveries_by_id[need] for need in original.get('necessary_delivery_refs', [])
                       if need in deliveries_by_id)]
        for d in necessary:
            p=delivery_projection.get(d["id"])
            if p is not None and p["gap"]:
                scope=d["scope"]
                req["pending_deliveries"].append({"id":d["id"],"kind":d["kind"],"datasets":scope.get("datasets",[]),
                    "metrics":scope.get("metrics",[]),"quantity":scope.get("quantity"),"status":p["gap"]["status"],"hypothesis_ids":scope.get("hypothesis_ids",[])})
            for gap in gaps:
                item=gap.get("public_context")
                if not item:continue
                unit=item["kind"]=="source_unit" and d["id"] in gap.get("delivery_ids",[])
                hypothesis=(item["kind"]=="hypothesis_pending" and d["kind"]=="hypothesis"
                    and gap.get("plan_id")== (state.analysis_plan or {}).get("id")
                    and item["dataset"] in d["scope"].get("datasets",[])
                    and (not d["scope"].get("hypothesis_ids") or item["hypothesis_id"] in d["scope"]["hypothesis_ids"]))
                if (unit or hypothesis) and item not in req["verified_limits"]:req["verified_limits"].append(deepcopy(item))
    # Only final retained, currently authorized host claims can enter the
    # candidate's execution projection. Technical source-trust filtering has
    # completed; numerical products remain independently unchanged.
    hypothesis_parts = [deepcopy(g['semantic_part']) for g in gaps if g.get('semantic_part')
        and any(r.get('business_requirement_id', r['id']) == g.get('business_requirement_id')
                for r in scoped.answer_requirements if r.get('lifecycle_status') == 'active')]
    from data_agent.agent.context import get_current_context
    from data_agent.agent.hypotheses import candidate_evidence_snapshot
    from .native import _hypothesis_execution_context
    host_claims = {claim['id']: claim for claim in claims}
    execution_plan = encode(state.analysis_plan) if hypothesis_parts else None
    for part in hypothesis_parts:
        part['claim_refs'] = [cid for cid in part['claim_refs'] if cid in host_claims]
        if part['claim_refs']:
            context = get_current_context()
            if context is None or context.session_id != loop.session_id or context.analysis_state is not state:
                raise ContractError('hypothesis_execution_context', '冻结前没有同一真实执行所有者。')
            candidate = dict(part, plan_id=part.get('candidate_plan_id', ''))
            part['execution_context'] = _hypothesis_execution_context(context, candidate,
                [host_claims[cid] for cid in part['claim_refs']])
        if part.get('execution_context') is not None and encode(state.analysis_plan) != execution_plan:
            raise ContractError('hypothesis_execution_context', '冻结前当前计划或整步骤已变化。')
        part['evidence_snapshot'] = candidate_evidence_snapshot(state, part)
        if part['claim_refs']:
            if part['execution_context'] is None:
                # Preserve the candidate, evidence records and historical facts,
                # but offer no current measurement binding for a closed relation.
                # The existing audit_hypothesis_evidence guard still owns refusal.
                part['claim_refs'] = []
            elif part['evidence_snapshot'][-1].get('execution_scope', {}).get('state') != 'current':
                raise ContractError('hypothesis_execution_context', '冻结前原计划执行适用性未核。')
    if any(part.get('execution_context') is not None for part in hypothesis_parts) and encode(state.analysis_plan) != execution_plan:
        raise ContractError('hypothesis_execution_context', '冻结前当前计划或整步骤已变化。')
    from .continuation_view import (bare_continuation_without_readback, explicit_cumulative_readback,
                                    partial_delivery_refs, prior_measurement_operand)
    delivery_baselines = [dict(baseline, answer_ref=headers[aid][2]['answer_ref'],
                               reply_id=headers[aid][2]['reply_id']) for aid, baseline in baselines.items()]
    prior_deliveries = {} if missing_readback else partial_delivery_refs(
        {'requirements': projected, 'claims': claims,
        'artifacts': artifacts, 'effects': effects}, last_request,
        delivery_baselines,
        rule_context=getattr(loop,'_effective_rule_context',{}), requested_measurement=requested_measurement,
        rewrite_origins=rewrite_origins_by_requirement)
    if missing_readback:
        # No structured readback means no old member is read.  Keep a named
        # gap with the legal shape instead of expanding the full prior
        # projection and letting the review vote on unrelated deliveries.
        current_turn = next((req for req in projected if req['id'] == root['id']), None)
        if current_turn is not None and current_turn.get('gap') is None and not claims:
            current_turn['gap'] = {'status': 'evidence_insufficient',
                'reason': ('未提交 readback，未读取任何旧成员。请按 dataset、source_text、'
                           'quantity、metric 提交要读回的精确统计。')}
    if requested_measurement:
        projected = [req for req in projected if req['source_turn'] == last_request]
        current_ids = {req['id'] for req in projected}
        carried = {ref for prior in prior_deliveries.get(root['id'], ()) for ref in prior['products']['claim']}
        claims = [claim for claim in claims if claim['id'] in carried]
        artifacts = []
        for req in projected:
            for key in ('claim_ids', 'product_claim_ids', 'context_claim_ids', 'display_product_refs',
                        'direct_product_refs', 'artifact_ids', 'product_artifact_ids'):
                if key in req:
                    req[key] = [ref for ref in req[key] if ref in carried]
            if req['id'] == root['id'] and not carried and req['gap'] is None:
                req['gap'] = {'status': 'evidence_insufficient', 'reason': '没有唯一适用的已发布统计结果。'}
        current_use_views = [row for row in current_use_views if row['requirement_id'] in current_ids
                             and row['ref'] in carried]
        delivery_projection = {need: row for need, row in delivery_projection.items()
                               if row['requirement_id'] in current_ids}
        rows = _restrict_catalogue(rows, claims, artifacts, effects)
    for req in projected:
        if req['id'] in prior_deliveries:
            req['prior_deliveries'] = prior_deliveries[req['id']]
    # Explicit old-answer reads provide expression context, never new business
    # products, required scope or a completion vote.
    read_sources, source_claims, source_catalog, read_paths, rewrite_material = source_context(
        loop, complete, canonical_products['claim'], read_relevant, rewrite=rewrite_selection)
    if any(row not in read_sources for row in verify_read_sources):
        raise ContractError('stale_answer_baseline', '准确原答的完整读取或原数量已经变化。')
    for row in verify_read_sources:
        qualify(row['answer_ref'])
    known_claims = {c['id']: c for c in claims}
    if rewrite_material is not None and selection is None:
        # In the authoring frame, the exact selected subject owns these
        # quantities. The same receipt may have a different native subject.
        known_claims.update(source_claims)
        claims = list(known_claims.values())
    if any(known_claims[cid] != source_claims[cid] for cid in known_claims.keys() & source_claims.keys()):
        raise ContractError('answer_source_conflict', '当前与原答数量视图冲突。')
    claims.extend(claim for cid, claim in source_claims.items() if cid not in known_claims)
    for req in projected:
        if req.get('request_root') and req['source_turn'] == last_request and source_claims:
            req['context_claim_ids'] = list(dict.fromkeys(req.get('context_claim_ids', req['claim_ids'])
                                                       + list(source_claims)))
    available = _product_maps(claims, artifacts, effects)
    if selected_products is not None or source_claims:
        unchanged = {ref for kind, products in available.items() for ref, product in products.items()
                     if matched_products[kind].get(ref) == product
                     and (kind != 'claim' or product.get('target', {}).get('tool') != 'curve_fitting')}
        rows = catalogue(claims, artifacts, effects, state=state, reuse=rows, unchanged=unchanged)
    confirmations = current_confirmation_refs(loop, records=confirmation_records, current_request=True,
                                              requirements=projected)
    snapshot=HostSnapshot.freeze(session_id=loop.session_id,turn_id=getattr(loop,"_publication_turn_id","turn"),
        history_revision=history.revision,requirement_revision=state.requirement_revision,mode=mode,
        requirements=projected, claims=claims, artifacts=artifacts, effects=effects,
        data_identities=_product_identities(claims, artifacts, effects),
        plan_id=(state.analysis_plan or {}).get("id", ""),uses_result_context=mode=="result_followup",confirmation_refs=confirmations,
        current_use_views=current_use_views, current_use_requirements=scoped.answer_requirements,
        hypotheses=hypothesis_parts)
    receipt_ids = _snapshot_receipt_ids({'claims': claims, 'artifacts': artifacts, 'effects': effects})
    receipt_ids.update(g['receipt_id'] for g in gaps if g.get('receipt_id') in native_checks)
    receipt_digests = {r['id']: digest(encode(r)) for r in state.tool_receipts if r.get('id') in receipt_ids}
    admissions = product_admissions(projected, available)
    loop._publication_runtime = _PublicationRead(
        delivery_projection, snapshot, history, gaps,
        _review_context(root, headers, prior_requests, read_relevant, read_sources), expanded,
        (state.analysis_plan or {}).get('plan_sha256'), receipt_digests, rows, read_sources, source_catalog, read_paths, rewrite_material,
        tuple(loop.context.turn_receipt_ids), tuple(r['id'] for r in state.tool_receipts),
        admissions, formal_product_owners(admissions), selected_products, native_checks,
        encode([req for req in state.answer_requirements if req.get('lifecycle_status') == 'active']),
        None if archive_errors else tuple(archive_digests))
    return (snapshot, [baselines.get(aid) or candidates[aid] for aid in offered
                       if aid in baselines or aid in candidates]) if with_baselines else snapshot


def publication_prompt(loop, *, base_prompt=""):
    snapshot, baselines = snapshot_for_turn(loop, with_baselines=True, offer_rewrites=True)
    return _publication_prompt(loop, snapshot, baselines, base_prompt)


def _publication_prompt(loop, snapshot, baselines, base_prompt):
    instruction = """<accepted_answer_contract>
登记提供实际对象及必要原文，方法和参数由对应工具表达。工具发现不授予许可；依赖可核后再提议。正式展示按原问、有效修订和实际回执；同一结果无需重复登记。
完成计算后调用submit_answer提交终稿，解释、限制和条件建议放入content的原purpose/text项；直接散文不会进入审核、保存或正式答案。改写用rewrite_answer选择本次answer_slots中的准确原答、受众和范围。选择或终稿各自独立提交。
product_slots中included_by_default=true的产品已按有效原问、范围及实际回执纳入草案。submit_answer.products可选额外展示产品。类型、指标、窗口、单位与来源由宿主从回执绑定。必需结果未取得仍保留缺口。已核改写沿同一终稿通道保留原答案实际交付的适用产品。
展示选择不改变原请求义务、必要效果或完成标准。解释和条件建议沿原一次审核；保持单位、范围和证据强度，建议不表示已经执行。无需生成内部ID、SHA或revision。
</accepted_answer_contract>
"""
    from data_agent.llm.request_policy import count_request_tokens, resolve_request_budget
    from data_agent.llm.client import _convert_tools
    cfg = get_config()
    model = getattr(loop.client, "model_id", None)
    if not isinstance(model, str): model = cfg.model_id
    output = getattr(loop.client, "max_tokens", None)
    if type(output) is not int: output = cfg.max_tokens
    policy = resolve_request_budget(model, cfg, output)
    from .turns import current_request_root, request_context_slots, request_source_view
    read = loop._publication_runtime
    source = request_source_view(loop, read.history)
    host = snapshot.as_dict()
    carried = {r['id']: prior_delivery_records(r) for r in host['requirements'] if prior_delivery_records(r)}
    provider_messages = getattr(loop, '_preparing_provider_messages', None)
    if provider_messages is None:
        provider_messages = loop._provider_messages() or []
    messages = [{k:v for k,v in m.items() if k not in {"reply_id", "publication_rejected"}} for m in provider_messages]
    offered_tools = loop._tools_for_current_round()
    tools = _convert_tools(offered_tools) if offered_tools else None
    def measure(value):
        system = base_prompt + "\n\n" + instruction + encode(value)
        return policy.estimate([{"role":"system","content":system}] + messages, tools)["tokens"]
    from .continuation_view import answer_summary, deferred_completed_refs
    deferred = deferred_completed_refs(host, loop.context.analysis_state, source['request_id'],
        [b for b in baselines if 'published_products' in b], read_paths=read.read_paths)
    from .turns import answer_owner
    owner = answer_owner(host['requirements'], source['request_id'])
    context = model_publication_context(host, loop.context.analysis_state, owner,
                                        projection=read.projection, rows=read.rows,
                                        completed_detail=deferred,
                                        source_claim_ids={row['claim_id'] for row in read.source_catalog.values()
                                                          if row.get('claim_id')})
    if cfg.publication_soft_tokens is not None:
        tokens = count_request_tokens(cfg.model_id, [{"role": "system", "content": encode(context)}],
                                      tokenizer_path=cfg.model_tokenizer)["tokens"]
        context["model_view_budget"] = {"soft_target_tokens": cfg.publication_soft_tokens,
                                        "expanded_past_soft_target": tokens > cfg.publication_soft_tokens}
    context['reusable_answers'] = [answer_summary(b) if 'requirements' in b else b for b in baselines]
    context['answer_slots'] = {'answer_'+str(i):b['answer_id'] for i,b in enumerate(baselines)}
    loop._publication_terminal_requirements = host['requirements']
    available = _product_maps(host['claims'], host['artifacts'], host['effects'])
    from data_agent.session.uploads import current_request_uploads
    uploads = current_request_uploads(loop, source['request_id'])
    context['current_uploads'] = {k:v for k,v in uploads.items() if k != 'request_id'}
    context['upload_alias_sources'] = [
        {'source':'upload:'+row['upload_id'], 'intake_dataset':row['dataset'],
         'name_origin':'host_intake', 'alias_operation':'load_data', 'alias_parameter':'name'}
        for row in uploads.get('uploads', [])]
    loop._publication_request_source = source
    from .products import public_product_contracts
    context["selected_method_contracts"] = public_product_contracts({d['name'] for d in offered_tools})
    context['reusable_answer_policy'] = ('改写用 rewrite_answer 选择一次与本轮请求明确对应的准确原答槽、范围和受众。'
        '同名且确有多份时提供本轮所有对应槽供原卡选择，等待用户选定。'
        'original_requests 为空的远距条目仅提供身份，须从本轮请求核实实际所指。'
        '获准后从 rewrite_material 和本轮 answer_references 撰写，用 submit_answer 提交正文。'
        '用户明确查阅详情时使用 read_file，沿 answer_details 的路径、SHA 和范围分页。已完成义务无需重算。')
    if read.rewrite_material is not None:
        context['rewrite_material'] = read.rewrite_material
    if carried:
        context['prior_deliveries'] = {
            rid: [{'answer_id': row['answer_id'],
                   'counts': {kind: len(refs) for kind, refs in row['products'].items()}}
                  for row in rows]
            for rid, rows in carried.items()}
        context['reusable_answer_policy'] += ('prior_deliveries 是仍有效且已实际写入旧答的产品。'
            '原问可仍有未完成的表达或解释，按真实缺口继续；这些已交付产品无需搜索工具或再计算。')
    from .requirements import business_task_binding
    verified_history = read.messages if read.archive_digests is not None else None
    context['business_tasks'] = business_task_binding(loop.context, history=read.history,
                                                      verified_history=verified_history)
    # The current canonical request is independent of the persistent business.
    current_request = current_request_root(loop.context.analysis_state, loop.messages)
    context['request_slots'], context['original_request_slots'] = request_context_slots(
        loop.context.analysis_state, read.history, source['request_id'], current_request,
        verified_history=verified_history)
    context['business_binding'] = deepcopy(current_request.get('business_request')) if current_request else None
    if current_request and current_request.get('business_continuation'):
        context['business_continuation'] = {key:deepcopy(value)
            for key,value in current_request['business_continuation'].items() if key != 'measurement_binding'}
    registered = {ref['answer_id']: ref for ref in loop.context.analysis_state.accepted_answers}
    baseline_views = {aid: {'answer_ref': registered[aid]} for aid in context['answer_slots'].values()}
    admissions = read.admissions
    from .presentation_scope import mechanical_settlements
    selected = {ref for (_, ref), owners in admissions.items() if 'default' in owners.get(owner['id'], ())}
    settled, pending = mechanical_settlements(owner, host['claims'], selected,
                                             artifacts=host['artifacts'], effects=host['effects'])
    if settled:
        context['remaining_answer_obligations'] = [span['text'] for span in pending]
    eligible = {kind: set() for kind in available}
    for (kind, ref), owners in admissions.items():
        if ref not in deferred[kind] and any({'candidate', 'selected'} <= roles for roles in owners.values()):
            eligible[kind].add(ref)
    context['answer_details'] = {slot: {'path':registered[aid]['path'],
        'expected_sha256':registered[aid]['sha256'].removeprefix('sha256:'),
        'source_view': {'view': 'accepted_answer', 'source_answer': slot, 'scopes': ['turn', 'session']}}
        for slot, aid in context['answer_slots'].items()}
    context['read_answer_sources'] = deepcopy(read.read_sources)
    context['product_slots'] = {}
    from .products import complete_product_groups
    complete_groups = complete_product_groups(available['claim'].values())
    from .contracts import public_claim_target
    for kind in eligible:
        for ref in sorted(eligible[kind]):
            p = available[kind][ref]
            metadata = {k:deepcopy(p[k]) for k in ('label','scope','unit','target','limitations') if k in p}
            if kind == 'claim' and 'target' in metadata:
                metadata['target'] = public_claim_target(metadata['target'])
            context['product_slots']['product_'+str(len(context['product_slots']))] = {
                'kind':kind, 'ref':ref,
                'included_by_default': any('default' in roles for roles in admissions[kind, ref].values()),
                **metadata}
            members = complete_groups.get(ref) if kind == 'claim' else None
            if members and set(members) <= eligible['claim']:
                context['product_slots']['product_'+str(len(context['product_slots'])-1)]['members'] = members
    context['model_view_instruction'] += ('带members的产品槽是原生产者的完整组，选择该槽即选择组内真实产品；'
        '完整比较或拟合分析优先选择完整组，再用行内引用解释重点，无需逐叶拼表或复述全部数值。'
        '范围明确只要求部分时仍只选相应产品；不得全选无关候选。')
    # Read handles project the same receipt originals; they grant no new
    # filesystem authority and never replace the immutable publication proof.
    receipts={r['id']:r for r in loop.context.analysis_state.tool_receipts}
    detail_handles={}
    for row in context['product_slots'].values():
        p=available[row['kind']][row['ref']]
        for proof in p.get('basis_refs', []):
            receipt=receipts.get(proof['receipt_id'])
            if receipt and receipt.get('detail_ref'):
                ref=receipt['detail_ref']
                detail_handles[receipt['id']]={'receipt_id':receipt['id'],'result_ref':ref['path'],
                    'file_sha256':ref['sha256'].removeprefix('sha256:')}
    context['product_details']=list(detail_handles.values())
    from .answer_references import build_reference_catalog, compact_reference_roles, reference_slots, terminal_reference_catalog
    reference_claim_ids = set(context['answer_request']['claim_refs'])
    reference_claim_ids.intersection_update(row[0] for row in context['claims'])
    reference_catalog = build_reference_catalog([p for cid,p in available['claim'].items() if cid in reference_claim_ids],
        product_slots=context['product_slots'], requirements=[owner],
        rule_context=getattr(loop, '_effective_rule_context', {}))
    # Source-specific operands are restricted to saved rendered products/paths;
    # a supporting claim does not expose every unrendered leaf in its receipt.
    source_catalog = read.source_catalog
    source_ids = {r['claim_id'] for r in source_catalog.values() if r.get('claim_id')}
    reference_catalog = {ref: row for ref, row in reference_catalog.items()
                         if row.get('claim_id') not in source_ids or ref in source_catalog}
    reference_catalog.update(source_catalog)
    operands = terminal_reference_catalog(reference_catalog)
    operand_slots = reference_slots(operands)
    context['answer_references'] = {slot: operands[ref] for slot, ref in operand_slots.items()}
    context['model_view_instruction'] += (
        ' 正文引用数量时按本轮工具 schema 用实际 answer_references 槽，按业务含义、路径和单位核原值。'
        '显示省略时用 raw，运算省略时限 raw、negate、abs。列名、观测范围和值尺度参数不能证成实际比例尺度。'
        '规则引用不产生数据事实；坐标、示例、假设及程序算术保其证据边界，不能替代实际交付。'
        '建议分段保完整 AND、触发和停止条件。未来条件仍待观察，先交付不依赖该条件的当前结果。'
        'remaining_answer_obligations 是所有尚未闭合的原文义务。保完整结果、方法、操作和开放内容；正文连接本轮用途，避免重复已交付事实和共同限制。'
        'answer_request.source_gap 有 next_step 时宿主会给出这一个动作，正文只补必要说明。')
    from .contracts import METHOD_SCOPE_GUIDANCE
    context['model_view_instruction'] += METHOD_SCOPE_GUIDANCE + (
        '正式图使用现有create_chart的purpose=evidence/insight及原证据合同；'
        'exploratory只供探索查看，不是正式答案产品，不补足正式图义务。'
        '只有无新要求且原任务确已完整完成的回读才可仅给精确回链。')
    quantity_example = next((key for key,row in context['answer_references'].items()
        if row['kind'] == 'quantity' and row.get('path') == []), None)
    if quantity_example is not None:
        context['content_example'] = {'content':[{'purpose':'interpretation','runs':[
            {'text':'结合已核结果 '},{'ref':quantity_example,'decimals':2},
            {'text':' 解读其适用范围，实际业务含义仍须结合原口径。'}]}]}
        context['model_view_instruction'] += 'content_example演示本轮真实槽的合法结构，只作格式参考，不是新增结果或建议。'
    full_product_slots = context['product_slots']
    context['product_slots'] = _share_slot_claim_metadata(context)
    if context['product_slots'] != full_product_slots:
        context['model_view_instruction'] += (
            ' product_slots带claim_metadata=true时，scope/limitations由同ref的claims行和catalog_context提供；target仍供直接识别方法和指标。')
    from .turns import compact_request_context
    compact_reference_roles(context)
    compact_request_context(context, source)
    context['model_view_instruction'] += (
        ' request_source仅完整message_ref的span有text，其余span按start/end从完整原问精确取原文；全部ref仍可用。'
        'answer_request.source_ref及原问字段中的{source_ref:...}均指该完整原问，不缩小回答分母。'
        'answer_references的role_ref为reference_roles零基索引，精确代替producer_role；路径、原值、单位和方法能力未删。')
    # Check the final actual view, including uploads, exact baselines and slots.
    # A capacity gap cannot erase verified products or approve unread prose.
    if measure(context) > policy.input_allowance:
        context['model_view_issue']={'code':'publication_context_size',
            'reason':'必要交付及上下文超过当前模型完整请求的token容量预算；原件与产品保留，开放解释未核。'}
    if context.get('model_view_issue'):
        context['answer_request']={'text':owner['source_request'],
            'claim_refs':[ref for ref in owner.get('context_claim_ids',owner['claim_ids'])
                          if ref in {p['ref'] for p in full_product_slots.values() if p['kind'] == 'claim'}]}
        context['claims']=[]
        context['product_slots']=full_product_slots
        context['answer_references']={}
        context.pop('reference_roles', None)
        context.pop('catalog_context',None)
        context.pop('rewrite_material', None)
        context['model_view_instruction']='容量不足；可用product_slots选择原已核产品，开放解释本轮未核。原必要义务不变，不得宣称全部完成。request_source完整message_ref的span保text，其余span按start/end取同一完整原问；answer_request.source_ref指该完整原问。'
        compact_request_context(context, source)
    loop._publication_model_view_issue=context.get('model_view_issue')
    loop._publication_request_view = context
    loop._publication_terminal_products = {**available, 'baseline_views': baseline_views,
        'read_sources': deepcopy(read.read_sources),
        'terminal_references': {slot: {'ref': ref, 'operand': reference_catalog[ref]}
                                for slot, ref in operand_slots.items()
                                if slot in context['answer_references']}}
    return instruction+encode(context)


def _share_slot_claim_metadata(context):
    """A presentation slot points to the same offered claim and its metadata."""
    claims = {row[0] for row in context['claims']}
    return {
        key: (dict({k: v for k, v in slot.items() if k not in {'scope','limitations'}},
                   claim_metadata=True) if slot['kind'] == 'claim' and slot['ref'] in claims else slot)
        for key, slot in context['product_slots'].items()
    }


def model_publication_context(host, state, owner, *, rows, projection, completed_detail,
                              source_claim_ids=()):
    """Project the issued catalogue; proofs never occupy model slots."""
    visible = {cid for req in host["requirements"] if not req["withdrawn"]
               for cid in req.get("context_claim_ids", req["claim_ids"]) + req["claim_ids"]}
    visible.difference_update(completed_detail['claim'] - set(source_claim_ids))
    context = {k: v for k, v in host.items() if k not in {'requirements', 'current_use_views', 'claims'}}
    for kind, key in (('artifact', 'artifacts'), ('effect', 'effects')):
        context[key] = [p for p in host.get(key, []) if p['id'] not in completed_detail[kind]]
    context['answer_request'] = {'text':owner['source_request'],
                                'claim_refs':[ref for ref in owner.get('context_claim_ids',owner['claim_ids']) if ref in visible]}
    if owner.get('gap_context', {}).get('next_step'):
        context['answer_request']['source_gap'] = deepcopy(owner['gap_context'])
    business = owner.get('business_context', {})
    if business:
        context['business_task'] = deepcopy(business)
    context["catalogue_fields"]=["id","kind","metrics","quantity","parameters","declared_delivery_ids"]
    context["execution_steps"]=[{"step_id":step["step_id"],"dataset_inputs":step.get("dataset_inputs",[]),
        "delivery_ids":[d["id"] for d in step.get("required_deliveries",[])]}
        for step in (state.analysis_plan or {}).get("method_plan",[])
        if step.get("step_id") and step.get("required_deliveries")]
    from data_agent.agent.context import get_current_context
    active_context=get_current_context()
    active_scope=getattr(active_context,"workspace_scope",None)
    context["current_step_id"]=active_scope.step_id if active_scope is not None and active_scope.active else None
    catalogue_ids = {row['id'] for row in rows}
    context["delivery_projection"]={did:{"catalogue_ids":[ref for ref in r["catalogue_ids"] if ref in catalogue_ids],
        "gap":r["gap"],"has_alternatives":r['has_alternatives']} for did,r in projection.items() if 'catalogue_ids' in r}
    # Show only business-matched ownership. The complete predispatch step
    # membership stays in immutable receipts and need not repeat on every row.
    matched_ids = {}
    for did, produced in context['delivery_projection'].items():
        for cid in produced["catalogue_ids"]:
            matched_ids.setdefault(cid, []).append(did)
    rows = [dict(row, declared_delivery_ids=matched_ids.get(row['id'], [])) for row in rows]
    context["catalogue"]=[[row[k] for k in context["catalogue_fields"]] for row in rows if (set(row["artifact_ids"]) - completed_detail["artifact"]) or (set(row.get("effect_ids", [])) - completed_detail["effect"])]
    catalogue_by_claim={r["id"]:r for r in rows if r["claim_ids"]}
    tables = {"scopes":[],"limitations":[],"targets":[],"parameters":[]}
    indexes = {key:{} for key in tables}
    def intern(key, value):
        encoded = encode(value)
        if encoded not in indexes[key]:
            indexes[key][encoded] = len(tables[key])
            tables[key].append(deepcopy(value))
        return indexes[key][encoded]
    def target_view(target):
        from .contracts import public_claim_target
        value=public_claim_target(target)
        if "parameters" in value:value["parameters_ref"]=intern("parameters",value.pop("parameters"))
        product=value.get("business_product")
        if isinstance(product,dict) and "parameters" in product:
            product["parameters_ref"]=intern("parameters",product.pop("parameters"))
        return value
    # A fixed column schema removes repeated field names without losing IDs.
    context["claim_fields"] = ["id","label","value","unit","scope_ref","limitations_ref","target_ref","delivery_kind","quantity","declared_delivery_ids"]
    context["claims"] = [[c["id"],c["label"],deepcopy(c["value"]),c["unit"],
                          intern("scopes",c["scope"]),intern("limitations",c["limitations"]),
                          intern("targets",target_view(c["target"])) if "target" in c else None,
                          catalogue_by_claim.get(c["id"],{}).get("kind"),catalogue_by_claim.get(c["id"],{}).get("quantity"),
                          catalogue_by_claim.get(c["id"],{}).get("declared_delivery_ids",[])]
                         for c in host["claims"] if c["id"] in visible]
    context["catalog_context"] = tables
    context["model_view_schema"] = "publication_model_view.v2"
    context["model_view_instruction"] = "claims每行按claim_fields命名；delivery_kind非空的claim ID同时是宿主目录ID；scope_ref/limitations_ref/target_ref为catalog_context数组精确索引；target及其business_product的parameters_ref精确引用catalog_context.parameters，参数没有省略或改变。完整证明只在宿主，引用原ID，不补值或猜路径。"
    receipts = {r["id"]:r for r in state.tool_receipts}
    deferred_details = {}
    for claim in host["claims"]:
        if claim["id"] in visible:
            continue
        for proof in claim["basis_refs"]:
            receipt = receipts.get(proof["receipt_id"])
            if receipt is None: continue
            key = (receipt["id"], proof["result_sha256"])
            item = deferred_details.setdefault(key, {"receipt_id":receipt["id"], "result_ref":receipt["detail_ref"]["path"],
                         "result_sha256":proof["result_sha256"], "file_sha256":receipt["detail_ref"]["sha256"].removeprefix("sha256:"), "claim_ids":[]})
            if claim["id"] not in item["claim_ids"]: item["claim_ids"].append(claim["id"])
    context["deferred_details"] = list(deferred_details.values())
    # The soft target never truncates a required value or excludes a source.
    # Expand to the actual whole-request allowance; split only at its hard bound.
    context["model_view_instruction"] += " 开放计算须执行前声明业务参数并符合current_step_id范围，不可事后补写。execution_steps列出原步骤及允许交付参数；仅在当前工具无法完成原请求所需计算时搜索其他工具。工具参数使用当前实际提供的合同，selected_method_contracts描述产出。未请求且非解释所需的结果仅列于deferred_details；原件可用read_file及expected_sha256=file_sha256读取，不得把未读详情编成结论。预算按完整请求token核算，软目标不改变必答分母。"
    return context


def _archive_candidate(loop, snapshot, raw, reasons, *, diagnostic=None):
    from data_agent.session.history import _write_json_atomic
    from .contracts import PreparedDraft
    issued = raw.snapshot_digest if isinstance(raw,PreparedDraft) else None
    raw = raw.encoded if isinstance(raw,PreparedDraft) else raw
    raw_digest = digest(raw)
    host = snapshot.as_dict() if isinstance(snapshot, HostSnapshot) else snapshot
    snapshot_digest = snapshot.digest if isinstance(snapshot, HostSnapshot) else digest(encode(host)) if host is not None else None
    identity_fields = [snapshot_digest, raw_digest, issued]
    if diagnostic is not None: identity_fields.append(digest(encode(diagnostic)))
    identity = digest(encode(identity_fields))[7:]
    path = get_config().sessions_resolved / loop.session_id / "publication_rejected" / ("candidate_" + identity[:24] + ".json")
    path.parent.mkdir(parents=True,exist_ok=True)
    payload = {"schema":"publication_candidate.v2", "session_id":loop.session_id,
        "turn_id":host["turn_id"] if host is not None else loop._publication_turn_id,
        "snapshot_digest":snapshot_digest, "draft_digest":raw_digest,
        "prepared_snapshot_digest":issued, "raw_draft":raw, "reasons":reasons}
    if diagnostic is not None:
        payload['product_view_diagnostic'] = diagnostic
        if path.exists():
            if json.loads(path.read_text(encoding='utf-8')) != payload:
                raise ContractError('candidate_identity', '失败比较原件不能覆盖另一份诊断。')
            return
    _write_json_atomic(path, payload)


def _archive_product_failure(loop, frame, snapshot, raw, error, kind, ref, expected, fresh,
                             *, selection=None, stage, first_error=None):
    """Fault-only observation of ACTUAL operands. Never rerun a reader here."""
    try:
        error._product_view_diagnostic_attempted = True
        def operand(value):
            return {'status': 'built' if value is not None else 'not_built_or_missing',
                    'object': deepcopy(value), 'sha256': digest(encode(value)) if value is not None else None}
        frame_identity = None
        if frame is not None:
            frame_identity = {key: getattr(frame, key) for key in
                ('session_id', 'turn_id', 'request_id', 'history_digest', 'requirement_revision')}
            frame_identity.update({key + '_sha256': digest(getattr(frame, key)) for key in
                ('sources_json', 'request_source_json', 'tools_json', 'products_json', 'bindings_json', 'method_json')})
        snapshot_identity = None
        if snapshot is not None:
            host = snapshot.as_dict() if isinstance(snapshot, HostSnapshot) else snapshot
            snapshot_identity = {key: host[key] for key in
                ('session_id', 'turn_id', 'history_revision', 'requirement_revision', 'plan_id')}
            snapshot_identity['digest'] = snapshot.digest if isinstance(snapshot, HostSnapshot) else digest(encode(snapshot))
        candidate = getattr(loop, '_accepted_answer', None)
        candidate_linkage = ({key: candidate[key] for key in ('answer_id', 'draft_digest', 'content_sha256')}
            if candidate and snapshot_identity and candidate.get('snapshot_digest') == snapshot_identity['digest'] else None)
        diagnostic = {'stage': stage, 'kind': kind, 'ref': ref,
            'comparison_kind': ('frozen_manifest' if stage == 'selected_baseline' else
                'current_filter_source_fence' if stage == 'filter_scope_current' else 'complete_product'),
            'failure': {'code': error.code, 'reason': str(error), 'path': error.path},
            'first_error': {'code': getattr(first_error, 'code', type(first_error).__name__),
                            'reason': str(first_error)} if first_error is not None else None,
            'selection': deepcopy(selection), 'expected_operand': operand(expected), 'fresh_operand': operand(fresh),
            'candidate_linkage': candidate_linkage,
            'frame_identity': frame_identity, 'snapshot_identity': snapshot_identity,
            'frame_status': 'captured' if frame is not None else 'not_built_or_not_supplied',
            'snapshot_status': 'built' if snapshot is not None else 'not_built_or_not_supplied'}
        _archive_candidate(loop, snapshot, raw,
                           [{'code': error.code, 'reason': str(error), 'path': error.path}],
                           diagnostic=diagnostic)
    except Exception as secondary:
        # Observation cannot mask the first refusal or become acceptance.
        import logging
        logging.getLogger(__name__).warning('Product-view rejection archive failed: %s', type(secondary).__name__)


def _review_once(loop, request):
    if getattr(loop,"_publication_audit_used",False):
        raise ContractError("audit_budget","本轮审核额度已使用。")
    loop._publication_audit_used=True
    client=loop.auxiliary_llm_client or loop.client
    from data_agent.llm.client import LLMClient
    if isinstance(client, LLMClient):
        turn = getattr(loop.context, 'turn_state', None)
        limit = getattr(getattr(turn, 'budget', None), 'max_elapsed_seconds', None)
        timeout = min(client.timeout,600)
        if limit is not None:
            timeout = min(timeout, limit - turn.elapsed_seconds)
            if timeout <= 0:
                raise ContractError('publication_review_deadline', '本轮运行时间额度已用完，开放内容待交付。')
    from .audit import admit_review, review_frame
    from .live_review import INSTRUCTIONS, review_view, output_reserve, fix_scope
    from data_agent.llm.client import bind_request_purpose, bind_request_frame
    frame = review_frame(request)
    with _publication_phase(loop, 'review_view', draft_digest=request['draft_digest']):
        view = review_view(request)
    with _publication_phase(loop, 'wire_encode', draft_digest=request['draft_digest']):
        encoded = encode(view)
    if isinstance(client, LLMClient):
        client = client.for_purpose(max_tokens=output_reserve(view,client),timeout=timeout)
    started = monotonic()
    # SDK/network/queue/service waiting is inclusive wall time, not model CPU.
    with _publication_phase(loop, 'sdk_wait', draft_digest=request['draft_digest'], inclusive=True):
        loop._publication_review_client = client
        response = None
        try:
            interrupted = getattr(loop, '_interrupt_event', None)
            if interrupted is not None and interrupted.is_set():
                raise ContractError('cancelled', '本轮已停止。')
            with bind_request_purpose("publication_review"), bind_request_frame(frame):
                response=client.chat_once([{ "role":"user","content":encoded}],system=INSTRUCTIONS,response_format={"type":"json_object"})
        finally:
            loop._publication_review_client = None
            if response is None:
                loop._publication_review_metrics={'status':'no_response','purpose':'publication_review',
                    'draft_digest':request['draft_digest'],'sdk_wall_seconds':monotonic()-started,
                    'prompt_tokens':None,'completion_tokens':None,'reasoning_tokens':None,
                    'fix_scope':None,'independent_quality':'unassessed'}
                logging.getLogger(__name__).info('publication_review_baseline %s',encode(loop._publication_review_metrics))
    with _publication_phase(loop, 'frame_admission', draft_digest=request['draft_digest']):
        metrics={'request_digest':digest(encoded),'draft_digest':request['draft_digest'],
            'sdk_wall_seconds':monotonic()-started,'request_bytes':len(encoded.encode('utf-8')),
            'response_bytes':len(response.text.encode('utf-8')),
            'purpose':'publication_review','model':getattr(client,'model_id',None),
            'max_tokens':getattr(client,'max_tokens',None),'timeout':getattr(client,'timeout',None),
            'prompt_tokens':getattr(response,'prompt_tokens',None),'completion_tokens':getattr(response,'completion_tokens',None),
            'reasoning_tokens':getattr(response,'reasoning_tokens',None),'fix_scope':fix_scope(view,response),
            'independent_quality':'unassessed','false_rejections':None,'missed_detections':None}
        loop._publication_review_metrics=metrics
        logging.getLogger(__name__).info('publication_review_baseline %s',encode(metrics))
        return admit_review(request,response,expected_frame=frame)


def publish(loop, draft):
    if not isinstance(draft, PreparedDraft) or draft.snapshot is None:
        raise ContractError('request_terminal_draft', '新请求须经规范终稿准入。')
    if _publication_root(loop, draft.snapshot.as_dict()) is None:
        raise ContractError('request_origin', '当前请求没有唯一规范原问，不能发布。')
    with _publication_phase(loop, 'publish_total', inclusive=True):
        service = _publication_service_for(loop, draft)
        with _publication_phase(loop, 'service_publish', inclusive=True):
            answer = service.publish(draft)
        return _record_candidate(loop, draft, answer)


def _publication_root(loop, host):
    from .turns import current_request_root
    root = current_request_root(loop.context.analysis_state, loop.messages)
    if root and any(req.get('request_root') and not req['withdrawn']
                    and req['id'] == root['id'] and req['source_turn'] == root['source_message_ref']
                    for req in host['requirements']):
        return root
    return None


def _review_context(root, headers, prior, read, read_sources):
    """Use original request context and only exact accepted historical material."""
    if not root:
        return {}
    request_ids = {row['request_id'] for row in prior}
    explicit = {row['answer_id'] for row in read_sources}
    if root.get('source_answer_id'):
        explicit.add(root['source_answer_id'])
    historical = []
    remaining = 12_000
    for aid, (original, _, message, _) in reversed(headers.items()):
        source, ref = original['source_message_ref'], message['answer_ref']
        selected = aid in explicit
        content = message.get('content')
        if not selected and (source not in request_ids or message.get('context_kind') != 'knowledge'
                             or isinstance(content, str) and len(content.encode('utf-8')) > remaining):
            continue
        answer = read(ref)
        if answer is None:
            if selected:
                raise ContractError('stale_answer_baseline', '原审核所用的准确答复当前不可读。')
            continue
        if not selected and (answer['audit_status'] != 'reviewed'
                or any(answer['source_snapshot'].get(key) for key in ('claims','artifacts','effects','data_identities'))
                or not any(row['requirement_id'] == original['id'] and row['status'] == 'answered'
                           for row in answer['requirement_outcomes'])):
            continue
        body = answer['body']
        row = {'answer_id': answer['answer_id'], 'answer_ref': ref,
               'request_id': source}
        size = len(body.encode('utf-8'))
        if size <= remaining:
            row['accepted_body'] = body
            remaining -= size
        else:
            row['body_omitted'] = True
        historical.append(row)
    return {'prior_requests': prior, 'accepted_answers': list(reversed(historical))} if prior or historical else {}


def _publication_service_for(loop, raw):
    snapshot = raw.snapshot
    if raw.snapshot_digest != snapshot.digest:
        exc = ContractError('stale_terminal_products', '终稿快照已经变化。')
        _archive_candidate(loop, snapshot, raw, [{'code': exc.code, 'reason': str(exc)}])
        raise ContractError('request_terminal_draft', '宿主终稿合同错误：'+exc.code, path=exc.path)
    cache=getattr(loop,"_publication_service",None)
    if cache is None or cache.snapshot.digest!=snapshot.digest:
        # One audit budget belongs to this turn even if a late snapshot changed.
        used=getattr(loop,"_publication_audit_used",False)
        read = loop._publication_runtime
        cache=PublicationService(snapshot,auditor=None if used else lambda request: _review_once(loop,request),model_view_issue=getattr(loop,"_publication_model_view_issue",None),
            rule_context=getattr(loop,"_publication_rule_context",{}),
            prior_context=read.review_context)
        loop._publication_service=cache
    return cache


def _record_candidate(loop, raw, answer):
    loop._accepted_answer=answer.as_dict()
    rejected=[t for t in loop._accepted_answer["render_trace"] if t["disposition"] in {"reject","rejected","unassessed"}]
    if rejected or loop._accepted_answer["issues"]:
        _archive_candidate(loop,raw.snapshot,raw.encoded,loop._accepted_answer["issues"]+rejected)
    return loop._accepted_answer["body"],None


def recheck_publication(loop, read, history, *, expanded=None, retain_gaps=False):
    """Return the frozen normal view when its originals can still prove it."""
    host = read.snapshot.as_dict()
    state = loop.context.analysis_state
    if host['turn_id'] != loop._publication_turn_id:
        raise ContractError('publication_origin', '当前轮次已变化。')
    if (tuple(r['id'] for r in state.tool_receipts) != read.receipt_ids
            or tuple(loop.context.turn_receipt_ids) != read.turn_receipt_ids
            or not retain_gaps and any(g.get('receipt_id') and g['receipt_id'] not in read.native_checks for g in read.gaps)):
        return None
    _verify_publication_state(loop, host, read)
    if expanded is None:
        expanded = _expanded_public_history(history.messages, loop.session_id, strict=True)
    _verify_publication_origins(loop, host, expanded, read.read_sources)
    if read.read_sources:
        from .answer_source import complete_reads
        from data_agent.agent.execution_authorization import verified_rewrite_selection
        root = _publication_root(loop, host)
        if root is None:
            raise ContractError('request_origin', '准确原答没有当前规范请求。')
        chosen, pages = [], []
        for row in read.read_sources:
            (chosen if row.get('authorization') == 'rewrite_selection' else pages).append(row)
        if chosen:
            selected = verified_rewrite_selection(loop, root) or {}
            if any(any(selected.get(k) != row[k] for k in ('answer_ref', 'scope', 'audience')) for row in chosen):
                raise ContractError('stale_answer_baseline', '准确原答的改写许可或范围已经变化。')
        if pages:
            complete = complete_reads(loop, root['source_message_ref'])
            for row in pages:
                ref = row['answer_ref']
                key = (ref['path'], ref['sha256'].removeprefix('sha256:'), row['scope'],
                       '' if row['scope'] == 'raw' else row['view_sha256'])
                if key not in complete:
                    raise ContractError('stale_answer_baseline', '准确原答的完整读取或原数量已经变化。')
    _verify_publication_products(loop, host, read)
    return read.snapshot


def retain_repair_draft(loop, code):
    """Retain and save the same admitted composition after a local capacity refusal."""
    from .turns import terminal_state_transaction

    pending = getattr(loop, '_terminal_repair', None)
    if pending is None or loop._interrupt_event.is_set():
        return None
    with loop._tool_lock, terminal_state_transaction(loop):
        return _commit_retained_repair(loop, code, pending)


def _commit_retained_repair(loop, code, pending):
    from .turns import current_request_message
    history = load_canonical_history(loop.session_id)
    source = current_request_message(loop.session_id, history.messages)
    frozen = pending['frame']
    goals = [r for r in loop.context.analysis_state.answer_requirements if r.get('lifecycle_status') == 'active']
    if (loop.session_id != frozen['session_id'] or source.get('request_id') != frozen['request_id']
            or loop._publication_turn_id != frozen['turn_id']
            or encode(loop.context.analysis_state.analysis_plan or {}) != frozen['plan_state_json']
            or encode(loop.context.workspace._publication_source_identities()) != frozen['sources_json']
            or encode(goals) != frozen['goals_json']
            or encode(getattr(loop, '_effective_rule_context', {})) != frozen['rules_json']):
        raise ContractError('stale_terminal_repair', '预算阻断后原问、来源、权限或范围已变化，不能复用旧草案。')
    saved = pending['prepared']
    read = pending['runtime']
    try:
        current = _expanded_public_history(history.messages, loop.session_id, strict=True)
        feedback = current[-1] if current else {}
        if ((history.messages[:-1] != read.history.messages
                and current[:-1] != _expanded_public_history(read.history.messages, loop.session_id, strict=True))
                or feedback.get('role') != 'system'
                or feedback.get('context_kind') != 'terminal_feedback'
                or strict_loads(feedback['content']).get('repair', {}).get('repair_of') != pending['token']):
            raise ContractError('publication_origin', '预算阻断后规范历史已变化。')
        if scope := pending.get('staged_scope'):
            state = loop.context.analysis_state
            state.answer_requirements, state.requirement_revision, loop.context.turn_requirement_ids = scope
            loop.context.requirement_revision = state.requirement_revision
        issued = recheck_publication(loop, read, history, expanded=current, retain_gaps=True)
        if issued is None:
            raise ContractError('publication_receipt', '预算阻断后原回执范围已变化。')
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise ContractError('stale_terminal_repair', '预算阻断后产品或提交围栏已变化。') from exc
    fresh = issued.with_history_revision(history.revision)
    loop._publication_runtime = read._replace(snapshot=fresh, history=history, messages=current)
    issue = {'code': code, 'reason': '修复请求在派发前因容量额度拒绝；已核结果保留，开放内容和原问完成未核。'}
    document = saved.as_dict()
    document['submission_trace']['repair_capacity_refusal'] = issue
    body = _publish_fallback(loop, fresh, issue, document, prepared=saved)['body']
    if error := loop._persist_accepted_answer({'role': 'assistant', 'content': body}, body):
        raise ContractError('publication_commit', error)
    return loop._accepted_answer['body']


def read_answer(session_id,reference):
    root=(get_config().sessions_resolved/session_id).resolve()
    path=(root/reference["path"]).resolve()
    if not path.is_relative_to(root/"analyses") or path.suffix!=".json":
        raise ContractError("answer_path","接受答案引用越界。")
    return _parse_accepted_answer(session_id, reference, path.read_bytes())


def _parse_accepted_answer(session_id, reference, raw):
    if "sha256:"+hashlib.sha256(raw).hexdigest()!=reference["sha256"]:
        raise ContractError("answer_digest","接受答案产物摘要不一致。")
    answer=json.loads(raw)
    if answer["session_id"]!=session_id or answer["answer_id"]!=reference["answer_id"] or answer["schema"] not in READABLE_SCHEMAS:
        raise ContractError("answer_identity","接受答案身份不一致。")
    if digest(answer["body"])!=answer["content_sha256"] or answer["content_sha256"]!=reference["content_sha256"]:
        raise ContractError("answer_body","接受答案正文摘要不一致。")
    return answer


def commit(loop,assistant_msg,final_text):
    service = getattr(loop, '_publication_service', None)
    if service is not None and _publication_root(loop, service.snapshot.as_dict()) is None:
        return '最终回答未能可靠保存，未发布成功结果：request_origin。'
    with _publication_phase(loop, 'commit_total',
            draft_digest=(getattr(loop, '_accepted_answer', None) or {}).get('draft_digest', ''), inclusive=True):
        return _commit(loop, assistant_msg, final_text)


def _retain_unchanged_deliveries(loop, previous, fresh, answer):
    """On product invalidation, keep only independently verified old products."""
    old, current = previous.as_dict(), fresh.as_dict()
    fence = ('session_id', 'turn_id', 'history_revision', 'requirement_revision', 'plan_id', 'confirmation_refs')
    if any(old[key] != current[key] for key in fence) or [
            continuation_requirement_identity(req) for req in old['requirements']] != [
            continuation_requirement_identity(req) for req in current['requirements']]:
        raise ContractError('publication_snapshot', '答复的原请求、确认或执行计划已变化。')
    lost = False
    for kind in ('claims', 'artifacts', 'effects'):
        originals = {row['id']: row for row in old.get(kind, [])}
        remaining = {row['id']: row for row in current.get(kind, [])}
        if any(originals.get(ref) != row for ref, row in remaining.items()):
            raise ContractError('publication_snapshot', '当前快照含本次交付未核定的新产品。')
        lost = lost or originals.keys() != remaining.keys()
    if not lost:
        raise ContractError('publication_snapshot', '终局生成后当前交付快照已变化。')
    issue = {'code': 'publication_product_invalidated', 'reason': '部分来源或产物在提交前失效，相关结果和解释未完成。'}
    return _publish_fallback(loop, fresh, issue,
        {'schema': SCHEMA, 'sections': [], 'submission_trace': answer.get('submission_trace', {})},
        retain_from=answer)


def _independent_reviewed_text(answer, current, owners, rule_context):
    """Keep exact reviewed spans whose full original support remains available."""
    if answer.get('review_context', {}).get('rule_context', {}) != rule_context:
        return []
    old = answer['source_snapshot']
    projected = {r['id']:r for r in current['requirements'] if not r['withdrawn']}
    required = ('gap', 'gap_context', 'pending_deliveries', 'claim_ids', 'artifact_ids', 'effect_ids', 'prior_deliveries')
    unchanged = {r['id'] for r in old['requirements'] if r['id'] in projected and all(
        r.get(key) == projected[r['id']].get(key) for key in required)}
    lost_owners = {}
    for product in accepted_render_rows(answer, {'claim','artifact','effect'}, visible=True):
        still_owned = owners.get((product['kind'],product['ref']), ())
        lost = set(product['requirement_ids']) - set(still_owned)
        unchanged.difference_update(lost)
        lost_owners.setdefault(product['ref'], set()).update(lost)
    evidence = {row['id'] for key in ('claims','artifacts','effects') for row in current.get(key, ())}
    retained = []
    for part in accepted_render_rows(answer, {'text'}, visible=True):
        if part.get('semantic_reviewed') is not True or part.get('inline_claim_refs'):
            continue
        requirements = set(part['requirement_ids'])
        mechanical = part.get('mechanical_sources', {})
        refs = (set(part.get('claim_refs', ())) | set(part.get('semantic_sources', ()))
                | set(mechanical.get('claims', ())) | set(mechanical.get('requirements', ())))
        scope = projected.keys() if part.get('segment_sources_only') is True else unchanged
        if (not requirements <= scope or not refs <= evidence | scope
                or any(requirements & lost_owners.get(ref, set()) for ref in refs)):
            continue
        retained.append(part)
    return retained


def _publish_fallback(loop, snapshot, issue, document, *, prepared=None, retain_from=None, require_product=False):
    """Retain a prepared composition or previously admitted independent products."""
    from .deliveries import formal_product_owners

    read = loop._publication_runtime
    owners = prepared.product_owners if prepared else read.default_owners
    if retain_from is not None:
        accepted = {}
        for trace in accepted_render_rows(retain_from, {'claim', 'artifact', 'effect'}, visible=True):
            accepted.setdefault((trace['kind'], trace['ref']), set()).update(trace['requirement_ids'])
        owners = formal_product_owners(read.admissions, retained=accepted)
    draft = PreparedDraft(encode(document), snapshot.digest, snapshot=snapshot,
        product_admissions=prepared.product_admissions if prepared else read.admissions, product_owners=owners,
        literal_evidence=prepared.literal_evidence if prepared else None)
    rule_context = getattr(loop, '_publication_rule_context', {}) if prepared or retain_from else {}
    retained_text = _independent_reviewed_text(retain_from, snapshot.as_dict(), owners, rule_context) if retain_from else []
    service = PublicationService(snapshot, model_view_issue=issue, rule_context=rule_context,
                                 retained_text=retained_text)
    composed = service.publish(draft)
    retained = composed.as_dict()
    actual = _published_product_refs(retained) if require_product or retain_from is not None else {}
    if require_product and not any(actual.values()):
        raise ContractError('publication_snapshot', '本轮没有独立有效产品可保留。')
    if retain_from is not None and not any(actual[k] & refs for k, refs in _published_product_refs(retain_from).items()):
        raise ContractError('publication_snapshot', '提交前原交付已失效，没有独立有效产品可保留。')
    loop._publication_service, loop._accepted_answer = service, retained
    if 'repair_capacity_refusal' in document.get('submission_trace', {}):
        _record_candidate(loop, draft, composed)
    return retained


def _published_product_refs(answer):
    from .contracts import rendered_product_refs

    published = rendered_product_refs(answer)
    published['artifact'].update(row['id'] for row in answer.get('artifact_refs', ()) if row.get('id'))
    return published


def retain_verified_results(loop, reason, *, frame=None):
    """Close with verified local products after a failed controlled action."""
    try:
        if frame is not None:
            frame.validate(loop)
            pinned = strict_loads(frame.products_json)
            pinned_receipts = _snapshot_receipt_ids({
                'claims': pinned['claim'].values(), 'artifacts': pinned['artifact'].values(),
                'effects': pinned['effect'].values()})
        read = getattr(loop, '_publication_runtime', None)
        history = None
        if frame is not None and read is not None and read.history.sha256 == frame.history_digest:
            loop._auto_save()
            history = load_canonical_history(loop.session_id)
        # An unchanged canonical journal can retain the issued product owners.
        # Tool errors or an authorization transition use the new request facts.
        snapshot = (recheck_publication(loop, read, history) if history is not None
                    and history.sha256 == read.history.sha256 else None)
        if snapshot is None:
            snapshot = snapshot_for_turn(loop, previous_read=read,
                issued_receipts=pinned_receipts if frame is not None else None)
        if frame is not None:
            for kind, key in [('claim', 'claims'), ('artifact', 'artifacts'), ('effect', 'effects')]:
                if any(pinned.get(kind, {}).get(row['id']) != row for row in snapshot.as_dict().get(key, [])):
                    return None
        if not any(r.get('direct_product_refs') or r.get('effect_ids') or r.get('product_effect_ids')
                   or frame is not None and r.get('claim_ids')
                   for r in snapshot.as_dict()['requirements']
                   if not r['withdrawn']):
            return None
        issue = {'code': 'tool_contract_changed' if frame is not None else 'execution_authorization_unclosed', 'reason': reason}
        retained = _publish_fallback(loop, snapshot, issue, {'schema': SCHEMA, 'sections': []},
                                     require_product=frame is not None)
        message = {'role': 'assistant', 'content': retained['body']}
        if commit(loop, message, retained['body']) is not None:
            return None
        loop._close_ledger_for_published_turn()
        return loop._accepted_answer['body']
    except (ValueError, OSError, TypeError, KeyError):
        return None


def _verify_publication_state(loop, host, read):
    state = loop.context.analysis_state
    if (state.requirement_revision != host['requirement_revision']
            or read.active_requirements != encode([req for req in state.answer_requirements
                                                   if req.get('lifecycle_status') == 'active'])):
        raise ContractError('publication_revision', '终局生成后原需求内容已变化。')
    plan = state.analysis_plan or {}
    if plan.get('id', '') != host['plan_id'] or plan.get('plan_sha256') != read.plan_sha:
        raise ContractError('publication_plan', '终局生成后原计划身份已变化。')
    if current_confirmation_refs(loop, current_request=True,
                                 requirements=host['requirements']) != host['confirmation_refs']:
        raise ContractError('publication_confirmation', '终局生成后确认身份已变化。')


def _verify_publication_origins(loop, host, messages, read_sources):
    from data_agent.agent.hypotheses import candidate_evidence_snapshot

    state = loop.context.analysis_state
    references = {row['answer_id']: row['answer_ref'] for row in read_sources}
    replies = {}
    prior_checks = {}
    for req in host['requirements']:
        if ref := req.get('answer_baseline', {}).get('answer_ref'):
            if references.get(ref['answer_id']) not in (None, ref):
                raise ContractError('publication_origin', '终局的原接受答案身份冲突。')
            references[ref['answer_id']] = ref
        for prior in prior_delivery_records(req):
            aid = prior['answer_id']
            ref = prior.get('answer_ref')
            if prior.get('obligation_checks'):
                prior_checks.setdefault(aid, []).append((prior.get('origin_requirement_id', req['id']), prior))
            if ref:
                if references.get(aid) not in (None, ref) or replies.get(aid) not in (None, prior['reply_id']):
                    raise ContractError('publication_origin', '已交付成员引用了冲突的原答。')
                references[aid], replies[aid] = ref, prior['reply_id']
            else:
                references.setdefault(aid, None)
    if references:
        query = _answer_origins(loop)
        root = _publication_root(loop, host)
        before = root['source_message_ref'] if root else None
        for header in query.headers(messages, before_request=before):
            ref = header[2]['answer_ref']
            aid = ref['answer_id']
            if (aid in references and references[aid] in (None, ref)
                    and replies.get(aid, header[2]['reply_id']) == header[2]['reply_id']):
                origin = query.open(header, strict=True)
                for requirement_id, prior in prior_checks.get(aid, ()):
                    _verify_carried_checks(origin.answer, requirement_id, prior)
                del references[aid]
        if references:
            raise ContractError('publication_origin', '终局生成后原接受答案登记或规范回复已变化。')

    for part in host.get('hypotheses', []):
        source = part['source_artifact']
        refs = [ref for ref in state.hypothesis_sets if ref.get('id') == source['id'] and ref.get('sha256') == source['sha256']]
        if len(refs) != 1 or candidate_evidence_snapshot(state, part) != part.get('evidence_snapshot'):
            raise ContractError('publication_hypothesis', '终局生成后假设原件或当前证据已变化。')
        resolve_artifact(session_id=loop.session_id, artifact_id=source['id'], path=source['path'],
                         kind=source['type'], description=source['description'], expected_sha256=source['sha256'])


def verify_publication_artifacts(session_id, artifacts, *, receipt_original=None, producer_products=None,
                                 invalid=None):
    from data_agent.session.history import list_artifacts

    manifest = {}
    for row in list_artifacts(session_id) if artifacts else ():
        if row.get('source') != 'publication':
            manifest.setdefault(row['id'], []).append(row)
    for artifact in artifacts:
        try:
            records = manifest.get(artifact['id'], ())
            if len(records) != 1 or _registered_artifact(session_id, records[0]) != {
                    k: v for k, v in artifact.items() if k != 'target'}:
                raise ContractError('publication_artifact', '原产物登记已变化。')
            if target := artifact.get('target'):
                rid = target['receipt_id']
                _, receipt, result, binding = (receipt_original(rid) if receipt_original else
                                               load_receipt_result(session_id=session_id, receipt_id=rid))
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


class _PublicationArtifactsChanged(ContractError):
    def __init__(self, invalid):
        super().__init__('publication_artifact', '提交前部分产物失效。')
        self.invalid = invalid


def _verify_publication_products(loop, host, read):
    from .facts import load_filter_historical_basis
    from .native import _operation_effect
    from .products import verify_product_receipts

    state = loop.context.analysis_state
    claims = _snapshot_current_claims(host)
    historical = _filter_historical_producer_receipts(claims)
    _verify_answer_sources(loop, host, claims=claims)
    current_receipts = _snapshot_receipt_ids(dict(host, claims=()))
    historical = {rid: claim for rid, claim in historical.items() if rid not in current_receipts}
    originals = {}

    def original(rid, *, operation=False):
        if rid not in originals:
            originals[rid] = (load_filter_historical_basis(historical[rid], rid) if rid in historical
                              else load_receipt_result(session_id=loop.session_id, receipt_id=rid, operation=operation))
        return originals[rid]

    for claim in host['claims']:
        for proof in claim['basis_refs']:
            _, receipt, _, binding = original(proof['receipt_id'])
            if receipt['tool_name'] != proof['tool_name'] or any(binding.get(key) != proof.get(key) for key in (
                    'result_sha256', 'data_identities', 'catalog_binding', 'file_binding', 'skills_binding', 'mcp_binding')):
                raise ContractError('publication_receipt', '终局生成后原结果已变化。')
        if source := claim.get('derivation', {}).get('source_artifact'):
            if sum(r.get('id') == source['id'] and r.get('sha256') == source['sha256']
                   for r in state.hypothesis_sets) != 1:
                raise ContractError('publication_hypothesis', '终局生成后注册假设来源已变化。')
            resolve_artifact(session_id=loop.session_id, artifact_id=source['id'], path=source['path'],
                             kind=source['type'], description=source['description'], expected_sha256=source['sha256'])
    for effect in host.get('effects', []):
        if _operation_effect(*original(effect['receipt_id'], operation=True)) != effect:
            raise ContractError('publication_effect', '终局生成后操作对象、参数或权限已变化。')
    verify_product_receipts(loop.context, read, originals=originals, historical=historical)
    invalid = {}
    verify_publication_artifacts(loop.session_id, host['artifacts'], receipt_original=original,
        producer_products={rid: read.native_checks[rid].claims for rid in read.receipt_digests
                           if rid in read.native_checks and rid not in historical}, invalid=invalid)
    verify_publication_source_trust(state, read.rows)
    if invalid:
        raise _PublicationArtifactsChanged(invalid)


def _commit(loop,assistant_msg,final_text):
    from data_agent.session.history import commit_accepted_answer
    answer=getattr(loop,"_accepted_answer",None)
    if not answer or answer["body"]!=final_text:
        return "终局没有同一接受答案身份，未发布。"
    service = loop._publication_service
    candidate = answer
    original_message = deepcopy(assistant_msg)
    try:
        snapshot = service.snapshot
        host = snapshot.as_dict()
        previous=[m for m in loop.messages if m.get("answer_id")==answer["answer_id"]]
        if previous:
            if len(previous)!=1 or read_answer(loop.session_id,previous[0]["answer_ref"])["body"]!=final_text:
                raise ContractError("answer_replay", "答案重复提交身份冲突。")
            return None
        current=load_canonical_history(loop.session_id)
        read = loop._publication_runtime
        if read.snapshot.digest != snapshot.digest:
            raise ContractError('publication_snapshot', '终局没有同一原发布快照。')
        if read.history.sha256 != current.sha256 or current.revision != host['history_revision']:
            raise ContractError("publication_revision","终局生成后规范历史或需求已变化。")
        _verify_publication_state(loop, host, read)
        _verify_publication_origins(loop, host, read.messages, read.read_sources)
        try:
            _verify_publication_products(loop, host, read)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            invalid_artifacts = exc.invalid if isinstance(exc, _PublicationArtifactsChanged) else {}
            if invalid_artifacts:
                try:
                    _archive_candidate(loop, snapshot, encode(answer),
                        [dict(reason, artifact_id=ref) for ref, reason in invalid_artifacts.items()],
                        diagnostic={'stage': 'commit'})
                except (ValueError, OSError, KeyError, TypeError):
                    pass
            fresh = snapshot_for_turn(loop, _save=False, previous_read=read,
                verify_read_sources=read.read_sources, issued_receipts=read.receipt_digests,
                excluded_artifacts=set(invalid_artifacts))
            narrowed = loop._publication_runtime
            host = fresh.as_dict()
            _verify_publication_state(loop, host, narrowed)
            _verify_publication_origins(loop, host, narrowed.messages, narrowed.read_sources)
            # Recheck the narrowed composition before replacing the candidate;
            # failure leaves the original service and pending answer in place.
            _verify_publication_products(loop, host, narrowed)
            answer = _retain_unchanged_deliveries(loop, snapshot, fresh, answer)
            assistant_msg['content'] = answer['body']
        if host["mode"]=="consultation" and not host["uses_result_context"]:
            assistant_msg["context_kind"]="knowledge"
        metadata = loop._build_session_meta()
        interrupted = getattr(loop, '_interrupt_event', None)
        if interrupted is not None and interrupted.is_set():
            raise ContractError('cancelled', '本轮已停止。')
        committed=commit_accepted_answer(loop.session_id,loop.messages,assistant_msg,loop.context.analysis_state,answer,current,metadata)
        loop.messages[:]=committed
        loop._last_jsonl_idx=len(loop.messages)
        return None
    except Exception as exc:
        if 'read' in locals():
            loop._publication_runtime = read
        loop._publication_service, loop._accepted_answer = service, candidate
        assistant_msg.clear()
        assistant_msg.update(original_message)
        if getattr(exc, 'code', None) == 'cancelled':
            return '本轮已停止。'
        # Preserve the first real fence failure, without embedding a traceback
        # into public prose or replacing it with the generic exception class.
        code = getattr(exc, 'code', type(exc).__name__)
        try:
            _archive_candidate(loop, locals().get('snapshot'), encode(answer),
                [{'code': code, 'reason': str(exc)}], diagnostic={'stage': 'commit'})
        except (ValueError, OSError, TypeError, KeyError):
            pass
        return "最终回答未能可靠保存，未发布成功结果："+code+"。"


def export_current_answer_deliveries(loop, _require_permission=_require_execution_permission):
    """Approved post-commit operation: preserve the sole AcceptedAnswer bytes."""
    from data_agent.tools.report import export_assistant_reply,_conversation_outputs
    from .native import operation_spec,resolve_operation_effect
    from .renderer import effect_text
    from data_agent.utils.atomic_files import rollback_atomic_writes
    answer=getattr(loop,"_accepted_answer",None)
    if not answer:return
    owners=[m for m in loop.messages if m.get("answer_id")==answer["answer_id"]]
    if len(owners)!=1 or not owners[0].get("reply_id"):raise ContractError("operation_reply","Saved answer has no unique reply owner.")
    owner=owners[0];source={"reply_id":owner["reply_id"],"answer_ref":deepcopy(owner["answer_ref"])}
    if read_answer(loop.session_id,source["answer_ref"])!=answer:raise ContractError("operation_reply","Saved answer changed before export.")
    _revalidate_filter_scopes(_snapshot_current_claims(answer['source_snapshot']),
                              loop=loop, snapshot=answer['source_snapshot'])
    state = loop.context.analysis_state
    current={r["id"] for r in answer["source_snapshot"]["requirements"] if not r["withdrawn"]}
    from .turns import current_request_root
    req = current_request_root(state, loop.messages)
    if req is None or req['id'] not in current:
        return
    pending = {}
    # Native deferred calls are execution proposals of this exact original
    # request. They schedule an actual effect after persistence, without
    # manufacturing a new necessary delivery or accepting a producer flag
    # as proof that an export already happened.
    for registered in list(state.tool_receipts):
        if (registered.get('tool_name')!='export_conversation'
                or registered.get('request_requirement_id')!=req['id']
                or registered.get('arguments',{}).get('reply_target')!='current_answer'):
            continue
        try:
            _,receipt,result,_=load_receipt_result(session_id=loop.session_id,receipt_id=registered['id'],operation=True)
        except (ValueError,OSError,KeyError,TypeError):
            loop._post_commit_export_failed=True
            loop._post_commit_export_notice='报告导出失败；原分析答案已保存，延后导出请求原件不可核。'
            continue
        if result.get('status')!='deferred' or result.get('reply_target')!='current_answer':continue
        spec=operation_spec('export_conversation',receipt['arguments'])
        for d in receipt.get('execution_deliveries',[]):
            if (d.get('kind')=='operation' and d.get('scope',{}).get('operation')==spec
                    and d['id'] in receipt.get('required_delivery_ids',[])
                    and d.get('requirement_id')==req['id']):
                pending[d['id']] = d, receipt, spec['arguments']
    if (not pending and req.get('business_request', {}).get('arguments', {}).get('report_export_text')
            and not getattr(loop, '_post_commit_export_failed', False)):
        loop._post_commit_export_failed = True
        loop._post_commit_export_notice = '原分析答案已保存，未登记本次正式答复的导出。'
    for delivery, accepted, args in pending.values():
        prior=[r for r in state.tool_receipts if r.get("tool_name")=="export_conversation" and delivery["id"] in r.get("required_delivery_ids",[])]
        done=False
        for receipt in prior:
            try:
                effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=receipt["id"])
                if effect and effect.get("details",{}).get("source_reply")==source:done=True;break
            except (ValueError,OSError,KeyError,TypeError):pass
        if done:continue
        failure=req.get("source_binding",{}).get("operation_failures",{}).get(delivery["id"],{})
        if failure.get("source_reply")==source:
            loop._post_commit_export_failed=True
            loop._post_commit_export_notice=failure["reason"]
            continue
        before_receipts=deepcopy(state.tool_receipts)
        before_requirements=deepcopy(state.answer_requirements)
        before_turn_receipts=list(loop.context.turn_receipt_ids)
        binding=loop._capture_tool_execution_binding("export_conversation",args)
        binding.pop("plan_artifact_locator", None)
        for key in ('plan_id','plan_sha256','step_id','task_id','task_plan_id','execution_deliveries','method','method_parameters','input_data_identities'):
            if key in accepted:binding[key]=deepcopy(accepted[key])
        binding.update(request_requirement_id=req['id'],requirement_ids=[req["id"]],required_delivery_ids=[delivery["id"]])
        binding["operation_binding"]["source_reply"]=deepcopy(source)
        turn_state=getattr(loop.context,"turn_state",None)
        try:
            _require_permission(loop, "export_conversation", args)
            if turn_state is not None:
                turn_state.ensure_can_call("export_conversation",args,source_version=source["answer_ref"]["sha256"])
                turn_state.record_tool_call("export_conversation",args,source_version=source["answer_ref"]["sha256"])
            with rollback_atomic_writes():
                result=export_assistant_reply(loop.session_id,format=args["format"],reply_id=source["reply_id"],title=args["title"],include_charts=args["include_charts"],_in_transaction=True)
                if result.get("error"):raise ValueError(result["error"])
                result.update(parameters=args,source_reply=deepcopy(source))
                result["outputs"]=_conversation_outputs(loop.session_id,result)
                if read_answer(loop.session_id,source["answer_ref"])!=answer:raise ValueError("Original accepted answer changed during export")
                rid=loop._record_turn_tool_result("export_conversation",encode(result),args,"post_commit_"+delivery["id"],result,execution_binding=binding)
                if not rid:raise ValueError("Original export receipt could not be saved")
                effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
                notice=effect_text(effect);state.save()
                if turn_state is not None:turn_state.record_tool_success()
        except Exception as exc:
            state.tool_receipts=before_receipts
            state.answer_requirements=before_requirements
            loop.context.turn_receipt_ids=before_turn_receipts
            result={"error":"Current accepted report export failed: "+str(exc),"error_type":"conversation_export_failed","source_reply":source}
            loop._record_turn_tool_result("export_conversation",encode(result),args,"post_commit_failed_"+delivery["id"],result,execution_binding=binding)
            notice="报告导出失败；原分析答案已保存。"
            failed_req=next(r for r in state.answer_requirements if r["id"]==req["id"])
            failed_req.setdefault("source_binding",{}).setdefault("operation_failures",{}).setdefault(delivery["id"],{"code":"conversation_export_failed","reason":notice}).update(source_reply=deepcopy(source),details=deepcopy(result))
            state.save()
            loop._post_commit_export_failed=True
            if turn_state is not None:turn_state.record_tool_error("export_conversation",args,result["error"])
        loop._post_commit_export_events.append({"type":"tool_call","name":"export_conversation","tool_call_id":"post_commit_"+delivery["id"],"arguments":args,"round":0})
        loop._post_commit_export_notice="；".join(filter(None,[getattr(loop,"_post_commit_export_notice",""),notice]))
        from data_agent.tools.registry import ToolResult
        web=ToolResult.from_str(encode(result)).to_web()
        web['summary']=notice
        loop._post_commit_export_events.append({"type":"tool_result","name":"export_conversation","tool_call_id":"post_commit_"+delivery["id"],"web":web,"duration_ms":0})


class ReadOnlySessionError(ValueError):
    """Stored sessions from a different runtime protocol remain read only."""


def is_read_only_session(stored):
    """Explicit incompatible protocols stay read only even without messages."""
    return bool(stored and stored.get("publication_schema") != SCHEMA
                and (stored.get("messages") or stored.get("publication_schema") not in (None, "")))


def require_writable(session_id):
    from data_agent.session.history import load_session
    if is_read_only_session(load_session(session_id)):
        raise ReadOnlySessionError("旧会话仅供查阅和导出，请新建会话开始分析。")


def _read_confirmation_records(loop):
    from data_agent.agent.confirmation.store import ConfirmationStore
    return ConfirmationStore(get_config().sessions_resolved, loop.session_id).read_only()


def current_confirmation_refs(loop, *, records=None, current_request=False, requirements=()):
    from data_agent.agent.confirmation.runtime import confirmation_reference, confirmation_ids_for_request
    loaded = _read_confirmation_records(loop) if records is None else records
    if loaded.integrity_status!="ok": return []
    eligible = confirmation_ids_for_request(loop.context.analysis_state, loop.messages,
                                            loaded.records) if current_request else None
    amendment_refs = {(change['confirmation_id'], change['response_id'])
                      for requirement in requirements
                      for change in requirement.get('business_context', {}).get('scope_amendments', ())}
    return [ref for r in loaded.records.values() if (eligible is None or r.confirmation_id in eligible
            or (r.confirmation_id, r.response_id) in amendment_refs and r.response == 'confirm_amendment')
            and (ref := confirmation_reference(r)) is not None]


def resumed_answer(loop,confirmation_id):
    """Resolved replay cannot execute another continuation or reinterpret a choice."""
    from data_agent.agent.confirmation.runtime import confirmation_reference

    records = _read_confirmation_records(loop)
    record = records.records.get(confirmation_id)
    if record is None:
        return None
    current = confirmation_reference(record) if records.integrity_status == 'ok' else None
    messages = _expanded_public_history(load_canonical_history(loop.session_id).messages, loop.session_id)
    query = _answer_origins(loop, confirmations=records)
    turn_id = record.continuation_context.get('turn_id')
    request_id = (record.continuation_context.get('request_id')
        or record.resolution_params.get('measurement_mapping', {}).get('source_message_ref'))
    headers = list(query.headers(messages, request_sources={request_id} if request_id else None))
    for header in reversed(headers):
        origin = query.open(header, strict=True)
        answer, owner = origin.answer, origin.message
        if turn_id and answer['turn_id'] != turn_id:
            continue
        saved = [r for r in answer['source_snapshot'].get('confirmation_refs', ()) if r['confirmation_id'] == confirmation_id]
        if not saved:
            continue
        if saved != [current]:
            raise ContractError('confirmation_replay', '恢复确认或原接受答案的回复身份不可唯一核定。')
        try:
            _verify_answer_sources(loop, answer['source_snapshot'], filter_diagnostics=True)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            raise ContractError('confirmation_replay', '恢复后原答案的实际来源证明无法重新核定。') from exc
        return {'body': answer['body'], 'reply_id': owner['reply_id']}
    return None

# The post-commit effect uses the original captured permission owner.
del _require_execution_permission



def _revalidate_filter_scopes(claims, *, loop=None, snapshot=None):
    """Fresh bounded proof checks within this one original output fence."""
    from .native import revalidate_filter_source_scope
    seen=set()
    for claim in claims:
        proof=claim.get('target',{}).get('source_scope')
        if not proof:continue
        key=encode([proof,claim['target'].get('dataset'),claim['target'].get('subject_data_identities'),
                    claim['target'].get('business_product',{}).get('parameters'),claim.get('scope')])
        if key not in seen:
            try:
                revalidate_filter_source_scope(claim)
            except ContractError as exc:
                if loop is not None:
                    _archive_product_failure(loop, getattr(loop, '_active_request_frame', None), snapshot,
                        '', exc, 'claim', claim['id'], claim, None,
                        selection={'dataset': claim['target']['dataset']}, stage='filter_scope_current')
                raise
            seen.add(key)


def _claim_current_identities(claim):
    """Current applicability, distinct from the intact original proof graph."""
    from .native import filter_claim_current_identities
    selected = filter_claim_current_identities(claim)
    proof = claim.get('target', {}).get('source_scope')
    historical = proof['producer_receipt_id'] if selected and len(selected) == 1 else None
    # A verified child-self view excludes just its added filter basis.
    return {**{name: identity for basis in claim['basis_refs'] if basis['receipt_id'] != historical
               for name, identity in basis['data_identities'].items()}, **(selected or {})}


def _snapshot_current_claims(snapshot):
    """Distinguish proved empty current uses from missing historical coverage.

    A legacy child view cannot prove that no separate parent obligation was
    fulfilled. An already retained, structurally valid parent-window claim
    with the EXACT SAME full source proof does supply every related current
    source dependency through the original identity/producer/raw fences.
    This proves dependency coverage only, not an old need inventory or any
    completion credit. It never creates a new parent-current gate.
    """
    from .contracts import retained_use_claims
    if 'current_use_views' in snapshot:
        return [*snapshot['claims'], *retained_use_claims(snapshot['claims'], snapshot['current_use_views'])]
    from .native import filter_claim_current_identities
    parent_proofs, child_proofs = set(), set()
    for claim in snapshot['claims']:
        if current := filter_claim_current_identities(claim):
            (child_proofs if len(current) == 1 else parent_proofs).add(encode(claim['target']['source_scope']))
    if child_proofs - parent_proofs:
        raise ContractError('legacy_current_use_unproved',
            '旧接受答案缺少必要用途证明，且现有完整父窗口门不能覆盖其子表来源；不能授予当前复用。')
    return snapshot['claims']


def _snapshot_current_identities(snapshot, *, claims=None):
    """Keep full saved source identities; project only this current-use gate."""
    if claims is None:
        claims = _snapshot_current_claims(snapshot)
    current, historical = {}, set()
    for claim in claims:
        for name, identity in _claim_current_identities(claim).items():
            if name in current and current[name] != identity:
                raise ContractError('current_use_identity', '同名必要当前来源身份冲突。')
            current[name] = identity
        target = claim.get('target', {})
        if (proof := target.get('source_scope')) and target['dataset'] == proof['child_dataset']:
            historical.add(proof['source_dataset'])
    for product in [*snapshot.get('artifacts',[]),*snapshot.get('effects',[])]:
        current.update(product.get('target',product).get('data_identities',{}))
    # Unknown and all old non-filter identities retain their original guard.
    return {name:identity for name,identity in snapshot['data_identities'].items()
            if name not in historical or name in current}


def _filter_historical_producer_receipts(claims):
    """Only the added producer basis with no other current consumer qualifies."""
    from .native import filter_claim_current_identities
    historical={};current=set()
    for claim in claims:
        selected = filter_claim_current_identities(claim)
        producer = claim['target']['source_scope']['producer_receipt_id'] if selected and len(selected) == 1 else None
        for basis in claim['basis_refs']:
            if basis['receipt_id']==producer:historical.setdefault(producer,claim)
            else:current.add(basis['receipt_id'])
    return {rid:claim for rid,claim in historical.items() if rid not in current}
