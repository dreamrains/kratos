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
from .contracts import ContractError, HostSnapshot, PreparedDraft, accepted_render_rows, continuation_requirement_identity, encode, digest, SCHEMA, READABLE_SCHEMAS, parse_draft, strict_loads
from .facts import load_receipt_result, resolve_artifact
from .native import resolve_hypothesis_claims
from .requirements import bind_requirements, project_requirements, target_datasets, presentation_applies
from .service import PublicationService



class _PublicationRead(NamedTuple):
    projection: dict
    snapshot: HostSnapshot
    history: CanonicalHistorySnapshot
    gaps: list
    prior_requests: list
    answers: dict
    messages: list
    plan_sha: str | None
    receipt_digests: dict
    rows: list
    read_sources: list
    turn_receipt_ids: tuple
    receipt_ids: tuple
    admissions: dict
    rewrite_products: dict | None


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
    current=set(loop.context.turn_requirement_ids)
    return any(r.get("lifecycle_status")=="active" and r.get("presentation_role") != "constraint" and ((r.get("uses_data",False) if r.get("request_root") else r["semantic_kind"]!="knowledge") or r.get("necessary_deliveries")) and (r["id"] in current or r.get("source_message_ref")==latest) for r in loop.context.analysis_state.answer_requirements)




def _chart_completion_binding(session_id, receipt, result, binding):
    if receipt.get("tool_name") != "create_chart":
        return {}
    if not result.get('chart_metadata_ref'):
        # Historical string-only receipts remain readable, with no formal
        # chart authority. The shared delivery owner treats absent grade as
        # unverified; neither normal publication nor recovery can promote it.
        return {}
    root = (get_config().sessions_resolved / session_id).resolve()
    ref = result.get("chart_metadata_ref", "")
    full = (root / ref).resolve()
    if not ref.startswith("charts/") or full.parent != root / "charts" or full.suffix != ".json":
        raise ContractError("chart_metadata", "图表元数据引用越界。")
    raw = full.read_bytes()
    sha = "sha256:" + hashlib.sha256(raw).hexdigest()
    if sha != result.get("chart_metadata_sha256"):
        raise ContractError("chart_metadata", "图表元数据字节已变化。")
    metadata = json.loads(raw.decode("utf-8"))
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
        verify_chart_product_evidence(context, metadata)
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
        from data_agent.agent.context import get_current_context
        context=get_current_context();name=args.get('data') or metadata.get('dataset')
        source=binding['data_identities'].get(name)
        if (context is None or context.session_id!=session_id or not source
                or not context.workspace._publication_chart_count_matches(name,source,args,metadata)):
            raise ContractError('chart_count_contract','原计数图的分组、有效计数或实际图值与原输入不一致。')
    return {"completion_gap": deepcopy(metadata.get("completion_gap")),
            "chart_binding": {"metadata_ref": ref, "metadata_sha256": sha, "result_sha256": binding["result_sha256"],
                              "publication_level": level}}


def collect_products(state, session_id, *, receipt_ids=None, hypothesis_refs=None,
                     _read_attempt=0, _task_requirements=None, _with_rows=False):
    """Rebuild current products, or finish one task projection within the same read proof."""
    claims,identities,gaps,artifacts,artifact_targets,effects=[],{},[],[],{},[]
    measurements = {}
    for receipt in state.tool_receipts:
        if receipt.get('exploration_only'): continue
        # Business selection is execution provenance, not an extra public
        # delivery or completion obligation for the original question.
        if receipt.get('tool_name') in {'start_analysis','continue_analysis'}: continue
        rid=receipt.get("id")
        if not rid or receipt_ids is not None and rid not in receipt_ids: continue
        try:
            from .native import OPERATION_TOOLS,operation_requested,resolve_operation_effect
            if operation_requested(receipt.get("tool_name"),receipt.get("arguments",{})):
                effect=resolve_operation_effect(session_id=session_id,receipt_id=rid)
                if effect is not None:
                    effects.append(effect);identities.update(effect["data_identities"])
                if receipt["tool_name"] not in {"transform_data","top_n","synthesize_time_series","run_python"} or not receipt['arguments'].get('inputs',True):continue
            original = load_receipt_result(session_id=session_id, receipt_id=rid)
            _, _, result, binding = original
            if isinstance(result, dict) and result.get("artifact_path"):
                target = {"dataset": receipt.get("arguments", {}).get("name") or next(iter(binding["data_identities"])), "tool": receipt["tool_name"], "parameters": deepcopy(receipt.get("arguments", {})), "data_identities":deepcopy(binding["data_identities"]), "receipt_id":rid}
                target.update(_chart_completion_binding(session_id, receipt, result, binding))
                artifact_targets[result["artifact_path"]] = target
                identities.update(binding["data_identities"])
            if receipt.get('tool_name') == 'create_chart':
                continue  # Its artifact owner, not a scalar adapter, proves chart delivery.
            from .products import _read_current_products
            resolved, missing = _read_current_products(receipt, original)
            measurements[rid] = resolved
            claims.extend(resolved)
            gaps.extend(missing)
            identities.update(binding["data_identities"])
            for claim in resolved:
                for proof in claim["basis_refs"]: identities.update(proof["data_identities"])
        except (ValueError,OSError,KeyError,TypeError,OverflowError) as exc:
            from .native import RESULT_FIELDS
            if receipt.get("tool_name") in set(RESULT_FIELDS) | OPERATION_TOOLS | {"describe_dataset","compare_periods","create_chart"}:
                gaps.append({"receipt_id":rid,"reason":str(exc),"code":getattr(exc,"code","receipt_unavailable")})
    for reference in state.hypothesis_sets if hypothesis_refs is None else hypothesis_refs:
        try:
            path=Path(reference["artifact_path"])
            candidate=json.loads(path.read_text(encoding="utf-8"))
            resolved, missing = resolve_hypothesis_claims(session_id=session_id, hypothesis_set=candidate,
                evidence_records=state.evidence_records, measurements=measurements)
            claims.extend(resolved); gaps.extend(missing)
            for claim in resolved:
                for basis in claim["basis_refs"]: identities.update(basis["data_identities"])
        except (ValueError,OSError,KeyError,TypeError) as exc:
            gaps.append({"hypothesis_id":reference.get("id"),"reason":str(exc)})
    # Actual existing artifact manifest; no model-created path or synthetic chart.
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
                _task_requirements(), claims, artifacts, effects=effects,
                product_gaps=gaps, _trust_read_proof=read_proof, rows=rows,
                historical_bindings=not any(r.get('request_root') for r in state.answer_requirements),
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
                                    hypothesis_refs=hypothesis_refs, _read_attempt=1, _with_rows=_with_rows)
        raise ContractError('source_trust_changed', '来源证明在只读快照构造期间持续变化，未交付复用结果。')
    if _task_requirements is not None:
        return task_projection
    products = claims, artifacts, gaps, identities, effects
    return (*products, rows) if _with_rows else products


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


def _verify_answer_sources(loop, snapshot, *, filter_diagnostics=False):
    from data_agent.agent.context import use_agent_context

    workspace = loop.context.workspace
    if any(not workspace._receipt_identity_matches(name, identity)
           for name, identity in _snapshot_current_identities(snapshot).items()):
        raise ContractError('publication_data_version', '答复的相关数据版本已变化。')
    with use_agent_context(loop.context):
        _revalidate_filter_scopes(snapshot['claims'], _snapshot_use_views(snapshot),
                                  loop=loop if filter_diagnostics else None, snapshot=snapshot)
    if any(workspace._publication_dataset_exists(item['dataset']) != (item['kind'] == 'dataset_presence')
           for req in snapshot['requirements'] for item in req.get('verified_limits', [])
           if item['kind'] in {'dataset_absence', 'dataset_presence'}):
        raise ContractError('publication_source_presence', '答复相关数据集的存在性已变化。')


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


def _baseline_expected_views(loop, registered_answer_ref, *, answer=None):
    """Read immutable history expectations, never grant current product trust."""
    registered = [ref for ref in loop.context.analysis_state.accepted_answers
                  if ref.get('answer_id') == registered_answer_ref.get('answer_id')]
    if registered != [registered_answer_ref]:
        raise ContractError('answer_baseline', '原接受答案没有唯一登记身份。')
    # The sealed file is immutable; identical bytes return the identical
    # manifest, so frame-pinned candidates no longer re-read full answers.
    cache = getattr(loop, '_baseline_manifest_cache', None)
    if cache is None:
        cache = loop._baseline_manifest_cache = {}
    key = (registered_answer_ref.get('path'), registered_answer_ref.get('sha256'))
    if key in cache:
        return deepcopy(cache[key])
    if answer is None:
        answer = read_answer(loop.session_id, registered_answer_ref)
    expected = _product_maps(answer['source_snapshot']['claims'], answer['source_snapshot']['artifacts'],
                             answer['source_snapshot'].get('effects', []))
    rendered = {(t['kind'], t['ref']) for t in accepted_render_rows(answer, expected)}
    supported = {('claim', ref) for t in accepted_render_rows(answer) for ref in t.get('claim_refs', [])}
    # Existing accepted snapshot context references are retained support; this
    # is not the union of every unrendered product in its native receipt.
    supported.update(('claim', ref) for req in answer['source_snapshot']['requirements'] if not req['withdrawn']
                     for ref in req.get('context_claim_ids', []))
    for req in answer['source_snapshot']['requirements']:
        previous = req.get('prior_delivery')
        if not previous:
            continue
        refs = [ref for ref in loop.context.analysis_state.accepted_answers
                if ref['answer_id'] == previous['answer_id']]
        if len(refs) != 1 or refs[0] == registered_answer_ref:
            raise ContractError('prior_delivery', '已交付产品没有准确的较早原答。')
        origin = read_answer(loop.session_id, refs[0])
        actual = {(t['kind'], t['ref']) for t in accepted_render_rows(origin, visible=True) if req['id'] in t['requirement_ids']}
        declared = {(kind, ref) for kind, ids in previous['products'].items() for ref in ids}
        if not declared <= actual:
            raise ContractError('prior_delivery', '较早原答未实际交付本轮沿用的产品。')
        if 'outcome' in previous and not any(
                outcome['requirement_id'] == req['id'] and outcome['source_turn'] == req['source_turn']
                and previous['outcome'] == {key: outcome[key] for key in ('status', 'reason')}
                for outcome in origin['requirement_outcomes']):
            raise ContractError('prior_delivery', '沿用的原义务终态与准确较早原答不符。')
        if any(part not in origin['render_trace'] for part in previous.get('text_parts', ())):
            raise ContractError('prior_delivery', '沿用文字不属于准确较早原答的实际组成。')
        supported.update(declared)
    products = {kind: {} for kind in expected}
    manifest = {'answer_ref': deepcopy(registered_answer_ref), 'content_sha256': answer['content_sha256'], 'products': []}
    for kind in expected:
        for ref, prior in expected[kind].items():
            if (kind, ref) not in rendered | supported:
                continue
            subject = _product_subject(prior) if kind == 'claim' else None
            rebuilt = prior
            products[kind][ref] = rebuilt
            row = {'kind': kind, 'ref': ref, 'role': 'rendered' if (kind, ref) in rendered else 'support',
                   'view_sha256': digest(encode(rebuilt))}
            if subject is not None:
                row['subject'] = subject
            manifest['products'].append(row)
    if not rendered.issubset({(kind, ref) for kind, rows in products.items() for ref in rows}):
        raise ContractError('stale_answer_baseline', '准确原答案存在缺失的真实交付产品。')
    cache[key] = (manifest, products)
    return manifest, products



def _baseline_product_views(loop, registered_answer_ref, *, canonical_products=None, read=None):
    """Fresh qualify one exact sealed expectation after explicit selection."""
    answer = (read or (lambda ref: read_answer(loop.session_id, ref)))(registered_answer_ref)
    if answer is None:
        raise ContractError('stale_answer_baseline', '原接受答案当前不可读。')
    manifest, expected = _baseline_expected_views(loop, registered_answer_ref, answer=answer)
    if not answer_sources_current(loop, answer['source_snapshot']):
        raise ContractError('stale_answer_baseline', '原接受答案当前来源或完整必要用途不可核。')
    gaps = None
    if canonical_products is None:
        receipt_ids = _snapshot_receipt_ids(answer['source_snapshot'])
        hypothesis_ids = {part['hypothesis_set_id'] for part in answer['source_snapshot'].get('hypotheses', [])
                          if part.get('hypothesis_set_id')}
        state = loop.context.analysis_state
        hypotheses = [ref for ref in state.hypothesis_sets if ref.get('id') in hypothesis_ids]
        claims, artifacts, gaps, _, effects = collect_products(
            state, loop.session_id, receipt_ids=receipt_ids, hypothesis_refs=hypotheses)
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
    return manifest, products


def _selected_rewrite_basis(loop, history, effective_requirements, read=None):
    """Only the current canonical root/style can select an exact baseline."""
    from .turns import current_request_message
    request_id = current_request_message(loop.session_id, history.messages).get('request_id')
    roots = [r for r in effective_requirements if r.get('request_root') and r.get('lifecycle_status') == 'active'
             and r.get('source_message_ref') == request_id]
    if len(roots) > 1:
        raise ContractError('answer_baseline', '当前规范原请求身份重复。')
    root = roots[0] if roots else {}
    answer_id = root.get('source_answer_id')
    if not answer_id:
        return None
    styles = [r for r in effective_requirements if r.get('lifecycle_status') == 'active'
              and r.get('presentation_role') == 'style' and r.get('source_message_ref') == request_id
              and r.get('source_answer_id')]
    if (not styles or any(r['source_answer_id'] != answer_id or r.get('context_sources') != root.get('context_sources')
                          for r in styles) or not root.get('context_sources')):
        raise ContractError('answer_baseline', '当前改写原答案与规范范围登记不一致。')
    refs = [ref for ref in loop.context.analysis_state.accepted_answers if ref['answer_id'] == answer_id]
    if len(refs) != 1:
        raise ContractError('answer_baseline', '当前改写没有唯一原接受对象。')
    from data_agent.agent.execution_authorization import require_resolved_reference
    require_resolved_reference(loop, refs[0])
    answer = read_answer(loop.session_id, refs[0]) if read is None else read(refs[0])
    if answer is None:
        raise ContractError('answer_baseline', '当前改写的原接受对象不可核。')
    source_ids = {r['id'] for r in answer['source_snapshot']['requirements'] if not r['withdrawn']}
    if not {r['requirement_id'] for r in root['context_sources']}.issubset(source_ids):
        raise ContractError('answer_baseline', '当前改写的原目标不属于准确接受对象。')
    return refs[0], answer


def answer_baselines(loop, history=None, *, read=None, answer_id=None, answer_ids=None, detailed_ids=None, expanded=None, settlement=None):
    """Verified canonical accepted objects offered as comparison, never facts."""
    history = history or load_canonical_history(loop.session_id)
    registered = {r['answer_id']: r for r in loop.context.analysis_state.accepted_answers}
    goals = {r['id']: r for r in loop.context.analysis_state.answer_requirements
             if r.get('lifecycle_status') == 'active' and (r['semantic_kind'] == 'result' or r.get('request_root'))}
    result = []
    if settlement is None:
        settlement = _host_settlement_current
    from data_agent.session.public_messages import _expanded_public_history
    messages = _expanded_public_history(list(history.messages), loop.session_id) if expanded is None else expanded
    if answer_id is not None:
        answer_ids = {answer_id}
    for message in messages:
        if message.get('publication_rejected') or message.get('execution_internal') or message.get('inherited_from'):
            continue
        ref = message.get('answer_ref')
        if not ref or registered.get(ref['answer_id']) != ref or (answer_ids is not None and ref['answer_id'] not in answer_ids):
            continue
        try:
            answer = read_answer(loop.session_id, ref) if read is None else read(ref)
            if answer is None:
                continue
            if message.get('content')!=answer['body']:continue
            source = answer['source_snapshot']
            ids = [r['id'] for r in source['requirements'] if r['id'] in goals and not r['withdrawn']]
            if not ids:
                continue
            baseline = {'answer_id': answer['answer_id'], 'session_id': loop.session_id,
                        'turn_id': answer['turn_id'], 'content_sha256': answer['content_sha256'],
                        'source_requirement_ids': ids, 'requirement_outcomes': deepcopy(answer['requirement_outcomes']),
                        'data_identities': source['data_identities']}
            if detailed_ids is not None and ref['answer_id'] not in detailed_ids:
                result.append(dict(baseline, requirements=[r for r in source['requirements'] if r.get('request_root')]))
                continue
            baseline['requirements'] = [{k: v for k, v in r.items() if k not in {'answer_baseline', 'business_answer_baselines'}}
                                        for r in source['requirements']]
            products = _product_maps(source['claims'], source['artifacts'], source.get('effects', []))
            published = []
            for trace in accepted_render_rows(answer, products):
                product = products[trace['kind']][trace['ref']]
                row = {'kind': trace['kind'], 'ref': trace['ref']}
                if trace.get('rendered_text'):
                    row.update(requirement_ids=trace['requirement_ids'], product_sha256=digest(encode(product)))
                if trace['kind'] == 'claim':
                    subject = _product_subject(products['claim'][trace['ref']])
                    if subject is not None: row['subject'] = subject
                published.append(row)
            origins = []
            published_refs = {rid: {row['ref'] for row in published if rid in row.get('requirement_ids', ())}
                              for rid in ids}
            source_requirements = {r['id']:r for r in source['requirements']}
            for trace in accepted_render_rows(answer, {'request'}):
                if trace.get('semantic_reviewed') is not True and not any(
                        settlement(source_requirements[rid], answer, trace) for rid in trace['requirement_ids']
                        if rid in source_requirements):
                    continue
                for rid in trace['requirement_ids']:
                    original = source_requirements.get(rid, {})
                    if rid not in ids or not original.get('request_root'):
                        continue
                    for check in trace.get('obligation_checks', []):
                        row = {'requirement_id':rid, 'source_turn':original['source_turn'],
                               'source':deepcopy(check['source']), 'kind':check['kind']}
                        refs = [ref for ref in check['support_refs'] if ref in published_refs[rid]]
                        if refs:
                            row['products'] = refs
                        if row not in origins:
                            origins.append(row)
            result.append(dict(baseline, body=answer['body'], published_products=published,
                obligation_origins=origins, claims=deepcopy(source['claims']),
                published_text=[deepcopy(t) for t in accepted_render_rows(answer, {'text'}, visible=True)
                                if t.get('semantic_reviewed') is True]))
        except (ValueError, OSError, KeyError, TypeError):
            continue
    return result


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
    selected.update(ref for refs in requirement.get('prior_delivery', {}).get('products', {}).values() for ref in refs)
    cursor = 0
    for check in sorted(checks, key=lambda row: row['source']['start']):
        start, end = check['source']['start'], check['source']['end']
        if (type(start) is not int or type(end) is not int or not cursor <= start < end <= len(original)
                or original[cursor:start].strip() or check.get('outcome') != 'satisfied'
                or not check.get('support_refs') or not set(check['support_refs']) <= selected):
            return False
        cursor = end
    return not original[cursor:].strip() and checks == trace.get('obligation_checks')


def _inherit_completed_requirements(loop, get_origins, projected, *, request_id, canonical_products, read, settlement):
    """Carry unchanged completed obligations from exact fresh accepted objects.

    Business membership remains active; it does not make a historical duty a
    new delivery on every continuation. This is an ephemeral projection of the
    registered original answer, never a completion ledger or a product choice.
    """
    state = loop.context.analysis_state
    current = [r for r in projected if r.get('source_turn') == request_id and r.get('request_root')]
    continuations = {transition['owner_id'] for r in current
        for transition in (r.get('business_request', {}), r.get('business_continuation', {}))
        if transition.get('action') == 'continue_analysis' and transition.get('source_message_ref') == request_id}
    # An explicitly selected rewrite may itself contain an inherited duty.
    # Follow its exact original anchor, never wrap the latest continuation AA
    # in another inherited proof or select a different historical object.
    rewrite_anchors = {}
    for style in projected:
        if style.get('source_turn') != request_id or not style.get('answer_style'):
            continue
        baseline = style.get('answer_baseline', {})
        source_ids = set(style['answer_style']['source_requirement_ids'])
        for row in baseline.get('requirements', []):
            anchor = row.get('inherited_answer')
            if row['id'] in source_ids and anchor is not None:
                if row['id'] in rewrite_anchors and rewrite_anchors[row['id']] != anchor:
                    raise ContractError('inherited_answer', '改写选择的原完成对象冲突。')
                rewrite_anchors[row['id']] = anchor
    if not continuations and not rewrite_anchors:
        return
    origins = get_origins()
    canonical = {r['id']: r for r in state.answer_requirements}
    checked = {}
    for requirement in projected:
        original = canonical[requirement['id']]
        business_id = original.get('business_requirement_id', original['id'])
        selected_anchor = rewrite_anchors.get(requirement['id'])
        if (business_id not in continuations and selected_anchor is None or requirement.get('source_turn') == request_id
                or requirement['withdrawn']
                or original.get('source_binding', {}).get('status') == 'pending'
                or original.get('source_binding', {}).get('stale_source_dependencies')
                or requirement.get('gap_context', {}).get('code') in {
                    'source_replacement_pending', 'source_version_changed', 'dataset_missing'}
                or requirement.get('answer_style') or requirement.get('answer_constraint')):
            continue
        for origin in reversed(origins):
            if business_id != origin.business_id:
                continue
            message, answer = origin.message, origin.answer
            reference = message['answer_ref']
            if selected_anchor is not None and (reference != selected_anchor['answer_ref']
                    or message['reply_id'] != selected_anchor['reply_id']):
                continue
            try:
                prior = next((r for r in answer['source_snapshot']['requirements']
                    if r['id'] == requirement['id']), None)
                if (prior is None or prior.get('inherited_answer')
                        or continuation_requirement_identity(prior) != continuation_requirement_identity(requirement)):
                    continue
                outcomes = [o for o in answer['requirement_outcomes'] if o['requirement_id'] == requirement['id']]
                if (len(outcomes) != 1 or outcomes[0]['status'] != 'answered'
                        or outcomes[0]['source_turn'] != requirement['source_turn']):
                    continue
                from .deliveries import chart_publication_gap
                if any(t.get('kind') == 'artifact' and t.get('disposition') == 'accepted'
                        and requirement['id'] in t.get('requirement_ids', ())
                        and chart_publication_gap(canonical_products['artifact'].get(t['ref'], {}))
                        for t in answer['render_trace']):
                    continue  # Historical answered grants no current grade or exemption.
                retained = [t for t in answer['render_trace'] if requirement['id'] in t.get('requirement_ids', [])
                    and t.get('disposition') == 'accepted' and t.get('kind') in {
                        'request','text','claim','artifact','effect','hypothesis','constraint','style'}]
                if (not retained or requirement.get('request_root') and not any(
                        t['kind'] == 'request' and (t.get('semantic_reviewed') is True
                            or settlement(prior, answer, t))
                        and t.get('obligation_checks') for t in retained)):
                    continue
                # Current source/method/permission/product proof owners remain
                # authoritative. A same-number or historical-body match is not
                # enough, and no across-wait proof is reused here.
                aid = reference['answer_id']
                if aid not in checked:
                    checked[aid] = _baseline_product_views(loop, reference, canonical_products=canonical_products,
                                                           read=read)[0]
                support = []
                for trace in retained:
                    row = {key: deepcopy(trace.get(key)) for key in ('part_id', 'kind', 'ref', 'start', 'end')}
                    row['rendered_sha256'] = digest(trace['rendered_text']) if trace.get('rendered_text') is not None else None
                    if trace.get('obligation_checks'):
                        row['obligation_checks'] = deepcopy(trace['obligation_checks'])
                    support.append(row)
                requirement['inherited_answer'] = {
                    'answer_ref': deepcopy(reference), 'reply_id': message['reply_id'],
                    'business_requirement_id': business_id, 'requirement_id': requirement['id'],
                    'source_turn': requirement['source_turn'], 'source_snapshot_digest': answer['snapshot_digest'],
                    'requirement_identity_sha256': digest(encode(continuation_requirement_identity(requirement))),
                    'outcome': deepcopy(outcomes[0]), 'support': support,
                    'products': deepcopy(checked[aid]['products'])}
                # Current matching progress may include an additional optional
                # producer's gap. It cannot cancel the exact original duty
                # once its unchanged definition and full original AA/product
                # proof have both passed the current source/method owners.
                # Keep attempted-producer context; it is not an old-duty gap.
                requirement['gap'] = None
                requirement['pending_deliveries'] = []
                break
            except (ValueError, OSError, KeyError, TypeError):
                # Preserve the refusal as a current missing proof, never turn
                # a failed fresh read into inherited completion.
                requirement['gap'] = {'status': 'evidence_insufficient',
                    'reason': '原已完成答案的准确身份、来源、方法或当前产品证明不可核，不能继承为当前完成。'}
                break


def source_lookups(loop, history, request_id):
    """Project current source existence from original call messages, never prose.

    This is available context for the one review, not another original duty or
    a failure ledger. Publication rechecks storage rather than trusting a reason.
    """
    from data_agent.agent.execution_scope import dataset_arguments_for_tool
    from data_agent.tools.registry import registry
    start = next((i for i in range(len(history.messages)-1, -1, -1)
                  if history.messages[i].get('role') == 'user'
                  and history.messages[i].get('request_id') == request_id), None)
    if start is None:return []
    roots = {r['id'] for r in loop.context.analysis_state.answer_requirements
             if r.get('request_root') and r.get('source_message_ref') == request_id
             and r.get('lifecycle_status') == 'active'}
    from .requirements import selected_business_owners
    owners = roots | selected_business_owners(loop.context.analysis_state, roots).keys()
    calls, result = {}, []
    for index, message in enumerate(history.messages[start+1:], start+1):
        if message.get('role') == 'assistant':
            for call in message.get('tool_calls', []):
                if call['id'] in calls:
                    raise ContractError('call_gap_identity', '当前原请求的工具调用身份重复，不能投影缺口。')
                calls[call['id']] = (call.get('function', {}), index)
        issue = message.get('tool_issue', {})
        if message.get('role') != 'tool':continue
        call_id = message.get('tool_call_id')
        original = calls.pop(call_id, None)
        if (issue.get('fault_scope') != 'call' or issue.get('recoverability') != 'correct_proposal'
                or not owners.intersection(issue.get('requirement_ids', []))):continue
        call, call_index = original if original is not None else ({}, None)
        if not call or call.get('name') != issue.get('tool_name'):
            raise ContractError('call_gap_identity', '缺口没有本次原工具调用归属。')
        arguments = call.get('arguments', {})
        if isinstance(arguments, str):arguments = strict_loads(arguments)
        for name in dataset_arguments_for_tool(registry, call['name'], arguments):
            exists = loop.context.workspace._publication_dataset_exists(name)
            item = {'kind':'dataset_presence' if exists else 'dataset_absence','dataset':name,'source_request_id':request_id,
                    'tool_call_id':call_id,'tool_name':call['name'],'call_message_index':call_index}
            if item not in result:result.append(item)
    return result


def _legacy_hypothesis_plan_owner(context, candidate, *, requirement_ids=None, history=None):
    """Prove the existing legacy plan's one pending-only business owner.

    Read original candidate bytes and the complete current plan. This returns
    no candidate identity, relation or completion grant and never fills the
    legacy artifact's absent business field. Ambiguous evidence stays unknown.
    """
    from data_agent.agent.context import get_current_context
    from data_agent.agent.analysis_plan_contracts import validate_analysis_plan_contract
    from .requirements import _source
    state = context.analysis_state
    if get_current_context() is not context:
        return None
    try:
        if (not isinstance(candidate,dict) or candidate.get('business_requirement_id')
                or state is None or state.session_id != context.session_id):
            return None
        plan = deepcopy(state.analysis_plan or {})
        if not candidate.get('plan_id') or candidate['plan_id'] != plan.get('id'):
            return None
        checked = validate_analysis_plan_contract(deepcopy(plan),
            answer_requirements=state.answer_requirements,
            requirement_revision=plan.get('requirement_revision'))
        if not checked.ok or encode(checked.plan) != encode(plan):
            return None
        dataset = candidate['dataset']
        registered = [ref for ref in state.hypothesis_sets
                      if ref.get('id') == candidate.get('id')
                      and ref.get('dataset') == dataset
                      and ref.get('plan_id') == plan['id']
                      and not ref.get('business_requirement_id')]
        if len(registered) != 1 or not context.workspace._publication_dataset_exists(dataset):
            return None
        ref = registered[0]
        own = (get_config().sessions_resolved/context.session_id).resolve()
        path = Path(ref['artifact_path']).resolve()
        if not path.is_relative_to(own):
            return None
        resolve_artifact(session_id=context.session_id,artifact_id=ref['id'],
            path=path.relative_to(own).as_posix(),kind='hypothesis_set',
            description='Original pending role candidate',expected_sha256=ref['sha256'])
        raw = path.read_bytes()
        if ('sha256:' + hashlib.sha256(raw).hexdigest() != ref['sha256']
                or encode(json.loads(raw)) != encode(candidate)):
            return None
        rows = candidate['hypotheses']
        hids = {row['id'] for row in rows}
        if (not rows or len(hids) != len(rows)
                or any(row.get('dataset') != dataset for row in rows)):
            return None
        owners = {row['id']:row for row in state.answer_requirements
                  if row.get('lifecycle_status') == 'active'
                  and row.get('request_root')
                  and row.get('business_requirement_id') == row['id']
                  and (requirement_ids is None or row['id'] in requirement_ids)}
        history = history if history is not None else load_canonical_history(context.session_id)
        matches = []
        for step in plan.get('method_plan',[]):
            if dataset not in step.get('dataset_inputs',[]):
                continue
            for delivery in step.get('required_deliveries',[]):
                scope = delivery.get('scope',{})
                owner = owners.get(delivery.get('requirement_id'))
                if (delivery.get('kind') != 'hypothesis' or owner is None
                        or owner['id'] not in step.get('requirement_ids',[])
                        or dataset not in scope.get('datasets',[])
                        or dataset not in owner.get('source_data_identities',{})
                        or scope.get('hypothesis_ids') and not hids.issubset(scope['hypothesis_ids'])):
                    continue
                # Original host registration supplies historical source identity,
                # not current role evidence. Its detail file may be missing:
                # the existing source/role reader must then keep action=False.
                contracts = [ref for ref in state.dataset_contracts
                             if isinstance(ref,dict) and ref.get('id') in step.get('dataset_contract_ids',[])
                             and ref.get('dataset') == dataset]
                if len(contracts) != 1:
                    continue
                binding = contracts[0].get('source_binding')
                if not isinstance(binding,dict):
                    continue
                captured = owner['source_data_identities'][dataset]
                permission = binding.get('permission_scope')
                if not isinstance(permission,dict):
                    continue
                cfg = get_config()
                if (not isinstance(captured,dict) or not captured.get('version_id')
                        or not captured.get('fingerprint')
                        or binding.get('session_id') != context.session_id
                        or binding.get('dataset') != dataset
                        or binding.get('data_identity') != captured
                        or not binding.get('artifact_sha256')
                        or permission.get('project_root') != str(cfg.project_resolved.resolve())
                        or permission.get('sessions_root') != str(cfg.sessions_resolved.resolve())):
                    continue
                original = _source(history,owner['source_message_ref'])
                if original[owner['source_start']:owner['source_end']] != owner['original_text']:
                    continue
                matches.append((step['step_id'],delivery['id'],owner['id']))
        if len(matches) != 1 or encode(state.analysis_plan or {}) != encode(plan):
            return None
        return matches[0][2]
    except (ValueError,OSError,KeyError,TypeError):
        return None


def _legacy_hypothesis_pending(loop, requirements, gaps, history):
    """Project resolved legacy role limitations, never semantic relations."""
    if not gaps:
        return {}
    from data_agent.agent.context import get_current_context
    state = loop.context.analysis_state
    context = get_current_context()
    if (context is None or context.session_id != loop.session_id
            or context.analysis_state is not state):
        return {}
    from .facts import MAX_RESULT_BYTES
    selected = {row['id'] for row in requirements}
    result = {}
    for gap in gaps:
        item, part = gap.get('public_context'), gap.get('semantic_part')
        if (gap.get('business_requirement_id') is not None
                or not isinstance(item,dict) or item.get('kind') != 'hypothesis_pending'
                or not isinstance(part,dict) or part.get('business_requirement_id')):
            continue
        try:
            refs = [ref for ref in state.hypothesis_sets
                    if ref.get('id') == part.get('hypothesis_set_id')]
            if len(refs) != 1:
                continue
            path = Path(refs[0]['artifact_path']).resolve()
            own = (get_config().sessions_resolved/loop.session_id).resolve()
            if not path.is_relative_to(own) or path.stat().st_size > MAX_RESULT_BYTES:
                continue
            candidate = json.loads(path.read_text(encoding='utf-8'))
            owner = _legacy_hypothesis_plan_owner(context,candidate,
                requirement_ids=selected,history=history)
            if (owner is None or part.get('candidate_plan_id') != candidate['plan_id']
                    or gap.get('plan_id') != candidate['plan_id']
                    or part.get('source_artifact',{}).get('sha256') != refs[0].get('sha256')
                    or item.get('dataset') != candidate['dataset']
                    or part.get('hypothesis_id') != item.get('hypothesis_id')
                    or not any(row['id'] == item['hypothesis_id'] for row in candidate['hypotheses'])):
                continue
            pending = result.setdefault(owner,[])
            if item not in pending:
                pending.append(deepcopy(item))
        except (ValueError,OSError,KeyError,TypeError):
            continue
    return result


def _completed_source_change_requests(root, state, projected, get_origins):
    """Keep proved, superseded transitions in their own accepted answers."""
    from .requirements import selected_business_owners
    owners = selected_business_owners(state, [root['id']]) if root else {}
    if not owners:
        return set()
    owner_id, owner = next(iter(owners.items()))
    replacements = [c for c in owner.get('business_changes', []) if c.get('operation') == 'replace_source']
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
    older = {r['source_turn']: r for r in projected if r.get('request_root') and not r['withdrawn']
             and r['source_turn'] != current_id and r['source_turn'] in changes}
    if not older:
        return set()
    closed = set()
    duty_fields = ('text', 'source_request', 'business_request', 'business_continuation', 'required_business_effects',
                   'necessary_scope', 'required_delivery_contracts', 'required_delivery_refs')
    for origin in get_origins():
        original = older.get(origin.request_id)
        if original is None or origin.business_id != owner_id:
            continue
        answer = origin.answer
        snapshot = answer['source_snapshot']
        if not any(r['id'] == original['id'] and r['source_turn'] == origin.request_id
                   and all(r.get(key) == original.get(key) for key in duty_fields)
                   for r in snapshot['requirements']):
            continue
        if not any(o['requirement_id'] == original['id'] and o['status'] == 'answered'
                   and o['source_turn'] == origin.request_id for o in answer['requirement_outcomes']):
            continue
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


def _rewrite_candidates(messages, roots, request, registered, recent_requests):
    """Locate applicable full comparisons from canonical messages before opening any answer."""
    from data_agent.agent.request_language import reference_terms

    originals = {row['source_message_ref']: row['original_text'] for row in roots
                 if row.get('lifecycle_status') == 'active' and row.get('request_root')}
    current = reference_terms(request)
    latest_result, referenced = None, set()
    for source, message in messages:
        ref = message.get('answer_ref')
        if (source not in originals or not ref or registered.get(ref['answer_id']) != ref
                or message.get('publication_rejected') or message.get('execution_internal') or message.get('inherited_from')):
            continue
        aid = ref['answer_id']
        if message.get('context_kind') != 'knowledge':
            latest_result = aid
        if source in recent_requests or aid in request or current.intersection(reference_terms(originals[source])):
            referenced.add(aid)
    if latest_result:
        referenced.add(latest_result)
    return referenced


def snapshot_for_turn(loop, *, _save=True, with_baselines=False, offer_rewrites=False, verify_read_sources=()):
    state=loop.context.analysis_state
    if _save:
        loop._auto_save()
    history=load_canonical_history(loop.session_id)
    from .requirements import load_confirmed_scope_requirements
    confirmation_records = _read_confirmation_records(loop)
    effective_requirements = load_confirmed_scope_requirements(state, history, confirmation_records=confirmation_records)
    confirmations=current_confirmation_refs(loop, records=confirmation_records, current_request=True)
    current=set(loop.context.turn_requirement_ids)
    from .turns import current_request_message
    last_request = current_request_message(loop.session_id, history.messages).get('request_id')
    lookups = source_lookups(loop, history, last_request)
    current.update(r["id"] for r in state.answer_requirements if r.get("source_message_ref")==last_request or r.get("retired_by",{}).get("source_message_ref")==last_request or any(ref["source_message_ref"]==last_request for ref in r.get("continuation_refs",[])))
    from .turns import current_request_root, prior_request_context
    from .requirements import request_business_owners
    root = current_request_root(state, history.messages)
    owners = request_business_owners(state, root) if root else {}
    from types import SimpleNamespace
    scoped = SimpleNamespace(
        answer_requirements=[r for r in effective_requirements if presentation_applies(r, last_request)
            and (r['id'] in current or (r.get('lifecycle_status') == 'active'
                 and r.get('business_requirement_id') in owners))],
        hypothesis_sets=deepcopy(state.hypothesis_sets), business_roots=state.answer_requirements,
        tool_receipts=state.tool_receipts, analysis_plan=state.analysis_plan,
    )
    rewrite = bool(root and root.get('source_answer_id'))
    mode = ('result_followup' if rewrite else 'analysis' if current_request_uses_data(loop) or owners
            else 'consultation')
    answer_ids = {r.get('source_answer_id') for r in scoped.answer_requirements if r.get('source_answer_id')}
    from data_agent.session.history import request_message_owners
    from data_agent.session.public_messages import _expanded_public_history
    from .answer_source import complete_reads, source_context

    expanded = _expanded_public_history(list(history.messages), loop.session_id)
    members = {r['source_message_ref'] for r in scoped.answer_requirements}
    complete = complete_reads(loop, last_request)
    read_paths = {(path, sha) for path, sha, _, _ in complete}
    offered = {ref['answer_id']: ref for ref in state.accepted_answers}
    answers = {}

    def read_relevant(ref):
        key = encode(ref)
        if key not in answers:
            try:
                answers[key] = read_answer(loop.session_id, ref)
            except (ValueError, OSError, KeyError, TypeError):
                answers[key] = None
        return answers[key]

    prior_messages = list(request_message_owners(expanded))
    prior_requests = prior_request_context(loop.session_id, history, last_request, expanded=expanded)
    recent_requests = {row['request_id'] for row in prior_requests}
    for request_id, message in prior_messages:
        ref = message.get('answer_ref')
        if (not ref or offered.get(ref['answer_id']) != ref or message.get('inherited_from')
                or message.get('publication_rejected') or message.get('execution_internal')):
            continue
        if ref['answer_id'] in answer_ids or request_id in members or (
                ref['path'], ref['sha256'].removeprefix('sha256:')) in read_paths:
            read_relevant(ref)
    source_answers = {a['answer_id']: a for a in answers.values()
                      if a is not None and a['answer_id'] in answer_ids}
    current_deliveries = {d['id'] for req in scoped.answer_requirements for d in req.get('necessary_deliveries', [])}
    relevant = set(loop.context.turn_receipt_ids)
    for answer in answers.values():
        if answer is not None:
            relevant.update(_snapshot_receipt_ids(answer['source_snapshot']))
    active_ids = {r['id'] for r in scoped.answer_requirements if r.get('lifecycle_status') == 'active'}
    relevant.update(r['id'] for r in state.tool_receipts if active_ids.intersection(r.get('requirement_ids', []))
                    or current_deliveries.intersection(r.get('required_delivery_ids', [])))
    # Historical pre-root delivery adoption keeps its original inputs.
    legacy_adoption = root is None and any(r.get('lifecycle_status') == 'active' and not r.get('request_root')
                          and r.get('necessary_deliveries') for r in scoped.answer_requirements)
    hypotheses = [ref for ref in state.hypothesis_sets
                  if ref.get('business_requirement_id') in owners
                  or not ref.get('business_requirement_id') and legacy_adoption]
    from .deliveries import catalogue, matches, product_admissions, project_deliveries
    all_claims, all_artifacts, all_gaps, _, all_effects, collected_rows = collect_products(
        state, loop.session_id, receipt_ids=None if legacy_adoption else relevant,
        hypothesis_refs=hypotheses, _with_rows=True)
    if legacy_adoption:
        for row in collected_rows:
            if any(matches(d, row, req.get('source_data_identities', {}), explicit=True)
                   and row.get('source_message_ref') in {None, req['source_message_ref']}
                   for req in scoped.answer_requirements
                   if req.get('lifecycle_status') == 'active' and not req.get('request_root')
                   for d in req.get('necessary_deliveries', [])):
                relevant.update(row['receipt_ids'])
    claims=[c for c in all_claims if all(p["receipt_id"] in relevant for p in c["basis_refs"])]
    canonical_products = _product_maps(all_claims, all_artifacts, all_effects)
    selection = _selected_rewrite_basis(loop, history, effective_requirements, read_relevant)
    selected_products = None
    if selection is not None:
        _, selected_products = _baseline_product_views(loop, selection[0], canonical_products=canonical_products,
                                                       read=read_relevant)
    # Select one actual subject view from the same proved claim. An original
    # parent window is chosen only by a real necessary delivery, never by a
    # model-selected alias or by dropping the target's range parameters.
    from .native import project_filter_claim_subject
    from .requirements import analysis_obligation_sources, scoped_analysis_deliveries
    scopes = [(d['scope'], req.get('source_data_identities', {}), True)
              for req in scoped.answer_requirements for d in req.get('necessary_deliveries', [])
              if d['kind'] == 'measurement']
    local_scopes = scoped_analysis_deliveries(root)
    if local_scopes:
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
    identities={n:i for c in claims for p in c["basis_refs"] for n,i in p["data_identities"].items()}
    for product in artifacts+effects:
        identities.update(product.get("target",product).get("data_identities",{}))
    # Data existence alone cannot turn pure knowledge into an analysis.
    if not any(r.get("lifecycle_status")=="active" for r in scoped.answer_requirements): claims,identities,artifacts,effects=[],{},[],[]
    rows = _restrict_catalogue(collected_rows, claims, artifacts, effects)
    if subject_views:
        replacements = {row['id']: row for row in catalogue(subject_views, state=state)}
        rows = [replacements.get(row['id'], row) for row in rows]
    rows, delivery_projection = project_deliveries(scoped.answer_requirements, claims, artifacts,
        effects=effects, product_gaps=gaps, historical_bindings=legacy_adoption, rows=rows)
    bindings=bind_requirements(scoped,claims,artifacts,effects=effects,source_answers=source_answers,
                              product_gaps=gaps, catalogue_projection=(rows, delivery_projection), request_id=last_request)
    source_status = {}
    for req in scoped.answer_requirements:
        if req.get("lifecycle_status") != "active":
            continue
        targets = target_datasets(req)
        changed = [name for name, identity in req.get("source_data_identities", {}).items()
                   if not loop.context.workspace._receipt_identity_matches(name, identity)]
        missing = [name for name in targets if not loop.context.workspace._publication_dataset_exists(name)]
        source_status[req['id']] = (targets, changed, missing)
        if (req.get("lifecycle_status") == "active"
                and req["id"] in current and req["semantic_kind"] == "presentation" and req.get("presentation_role") != "constraint" and not req.get("source_answer_id") and not req.get('context_sources')):
            binding = bindings.setdefault(req["id"], {})
            binding.update(claim_ids=[], artifact_ids=[], open_purposes=[], gap={"status":"evidence_insufficient",
                "reason":"当前请求没有可定位的原接受答案。下一步：请指定需要解释的原答案。"})
        # A concrete execution failure takes precedence over source diagnostics.
        binding = bindings.setdefault(req['id'], {})
        if (binding.get('gap') or {}).get('status') == 'failed':
            continue
        if changed:
            binding['gap'] = {'status':'evidence_insufficient', 'reason':'原业务目标的来源版本已变化：'
                + ', '.join(changed) + '；保留其他同版独立交付，变化来源须显式换版。'}
        elif missing:
            binding['gap'] = {'status':'evidence_insufficient', 'reason':'当前会话没有数据集：'
                + ', '.join(missing) + '。下一步：请上传对应文件。'}
    if mode=="result_followup":
        owned={cid for value in bindings.values() for key in ("claim_ids","context_claim_ids") for cid in value.get(key,[])}
        claims=[c for c in claims if c["id"] in owned]
    projected = project_requirements(scoped, history, bindings, historical_bindings=legacy_adoption)
    settlements = {}

    def settled(requirement, answer, trace):
        key = (answer['answer_id'], requirement['id'], trace['part_id'])
        if key not in settlements:
            settlements[key] = _host_settlement_current(requirement, answer, trace)
        return settlements[key]

    related = {answer['answer_id'] for answer in answers.values() if answer is not None}
    for source, message in prior_messages:
        ref = message.get('answer_ref')
        if (source in recent_requests and message.get('context_kind') == 'knowledge' and ref
                and offered.get(ref['answer_id']) == ref and not message.get('inherited_from')):
            read_relevant(ref)
    offered_ids = (_rewrite_candidates(prior_messages, state.answer_requirements, root['original_text'], offered,
                                      recent_requests)
                   if offer_rewrites and root else set())
    baselines = {b['answer_id']: b for b in answer_baselines(loop, history,
        read=read_relevant, answer_ids=offered_ids | related, detailed_ids=related, expanded=expanded, settlement=settled)}
    origins = None
    def get_origins():
        nonlocal origins
        if origins is None:
            from .history_origins import CanonicalAnswerOrigins
            query = CanonicalAnswerOrigins(state, read_relevant,
                sessions_root=get_config().sessions_resolved, confirmations=confirmation_records)
            origins = list(query.scan(expanded, before_request=last_request, request_sources=members))
        return origins

    completed_changes = _completed_source_change_requests(root, state, projected, get_origins)
    if completed_changes:
        projected = [r for r in projected if r['id'] not in completed_changes]
        scoped.answer_requirements = [r for r in scoped.answer_requirements if r['id'] not in completed_changes]
        delivery_projection = {need: item for need, item in delivery_projection.items()
                               if item['requirement_id'] not in completed_changes}

    for req in projected:
        original=next(r for r in scoped.answer_requirements if r['id']==req['id'])
        aid = original.get('source_answer_id')
        if aid and aid in baselines:
            req['answer_baseline'] = {k:v for k,v in baselines[aid].items() if k not in {'claims','published_text'}}
        elif aid:
            req['gap'] = {'status':'evidence_insufficient', 'reason':'原接受答案正文、归属或来源版本不可核；不能以当前产品替代改写基线。'}
    if mode == 'result_followup':
        scoped_rows = _restrict_catalogue(rows, claims, artifacts, effects)
        retained = {row['id']: row for row in scoped_rows}
        affected_kinds = {row['kind'] for row in rows if retained.get(row['id']) != row}
        if affected_kinds:
            # Excluding a whole product can expose an eligible child.
            _, affected = project_deliveries(scoped.answer_requirements, claims, artifacts, effects=effects,
                product_gaps=gaps, historical_bindings=legacy_adoption, rows=scoped_rows, kinds=affected_kinds)
            delivery_projection.update(affected)
        rows = scoped_rows
    from .requirements import project_current_uses
    current_use_views = []
    for use in project_current_uses(scoped, bindings, delivery_projection):
        base = canonical_products['claim'].get(use['ref'])
        if base is None or not base.get('target', {}).get('source_scope'):
            continue
        from .native import project_filter_claim_subject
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
        for kind, key in (('claim', 'claims'), ('artifact', 'artifacts'), ('effect', 'effects')):
            products = {'claims': claims, 'artifacts': artifacts, 'effects': effects}[key]
            replacements = selected_products[kind]
            combined = [replacements.get(p['id'], p) for p in products]
            present = {p['id'] for p in combined}
            combined.extend(p for ref, p in replacements.items() if ref not in present)
            if kind == 'claim': claims = combined
            elif kind == 'artifact': artifacts = combined
            else: effects = combined
        identities={n:i for c in claims for p in c['basis_refs'] for n,i in p['data_identities'].items()}
        for product in artifacts+effects:
            identities.update(product.get('target',product).get('data_identities',{}))
    current_use_views.sort(key=lambda u: (u['requirement_id'], u['delivery_id'], u['kind'], u['ref']))
    legacy_pending_plan = encode(state.analysis_plan or {})
    legacy_pending = _legacy_hypothesis_pending(loop, scoped.answer_requirements, gaps, history)
    canonical={r["id"]:r for r in scoped.answer_requirements}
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
        elif missing:req["gap_context"]={"code":"dataset_missing","datasets":missing}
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
        for item in legacy_pending.get(original["id"],[]):
            if item not in req["verified_limits"]:
                req["verified_limits"].append(deepcopy(item))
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
    for part in hypothesis_parts:
        part['claim_refs'] = [cid for cid in part['claim_refs'] if cid in host_claims]
        if part['claim_refs']:
            context = get_current_context()
            if context is None or context.session_id != loop.session_id or context.analysis_state is not state:
                raise ContractError('hypothesis_execution_context', '冻结前没有同一真实执行所有者。')
            candidate = dict(part, plan_id=part.get('candidate_plan_id', ''))
            view = _hypothesis_execution_context(context, candidate,
                [host_claims[cid] for cid in part['claim_refs']])
            part['execution_context'] = view
            part['evidence_snapshot'] = candidate_evidence_snapshot(state, part)
            if view is None:
                # Preserve the candidate, evidence records and historical facts,
                # but offer no current measurement binding for a closed relation.
                # The existing audit_hypothesis_evidence guard still owns refusal.
                part['claim_refs'] = []
            elif part['evidence_snapshot'][-1].get('execution_scope', {}).get('state') != 'current':
                raise ContractError('hypothesis_execution_context', '冻结前原计划执行适用性未核。')
    execution_views = [part['execution_context'] for part in hypothesis_parts
                       if part.get('execution_context') is not None]
    if execution_views:
        from data_agent.agent.analysis_plan_contracts import validate_analysis_plan_contract
        current_plan = state.analysis_plan or {}
        checked = validate_analysis_plan_contract(deepcopy(current_plan),
            answer_requirements=state.answer_requirements,
            requirement_revision=current_plan.get('requirement_revision'))
        if not checked.ok or encode(checked.plan) != encode(current_plan):
            raise ContractError('hypothesis_execution_context', '冻结前当前执行计划不可核。')
        actual_steps = {step['step_id']: step for step in current_plan['method_plan']}
        for view in execution_views:
            header = view['current_plan']
            if (header['id'] != current_plan.get('id')
                    or header['plan_sha256'] != current_plan.get('plan_sha256')
                    or any(step != actual_steps.get(step['step_id']) for step in header['steps'])):
                raise ContractError('hypothesis_execution_context', '冻结前当前计划或整步骤已变化。')
    if legacy_pending and encode(state.analysis_plan or {}) != legacy_pending_plan:
        raise ContractError('hypothesis_pending_context', 'Original pending-role plan changed before snapshot freeze.')
    _inherit_completed_requirements(loop, get_origins, projected, request_id=last_request,
        canonical_products=_product_maps(claims, artifacts, effects), read=read_relevant, settlement=settled)
    from .continuation_view import partial_delivery_refs
    prior_deliveries = partial_delivery_refs({'requirements': projected, 'claims': claims,
        'artifacts': artifacts, 'effects': effects}, last_request,
        [baseline for aid, baseline in baselines.items() if aid in related],
        rule_context=getattr(loop,'_effective_rule_context',{}))
    for req in projected:
        if req['id'] in prior_deliveries:
            req['prior_delivery'] = prior_deliveries[req['id']]
    # Explicit old-answer reads provide expression context, never new business
    # products, required scope or a completion vote.
    read_sources, source_products, source_catalog, read_paths = source_context(
        loop, last_request, canonical_products, complete=complete, read=read_relevant)
    if any(row not in read_sources for row in verify_read_sources):
        raise ContractError('stale_answer_baseline', '准确原答的完整读取或原数量已经变化。')
    for row in verify_read_sources:
        ref = row['answer_ref']
        if selection is None or ref != selection[0]:
            _baseline_product_views(loop, ref, canonical_products=canonical_products, read=read_relevant)
    loop._publication_read_sources = read_sources
    loop._publication_source_catalog = source_catalog
    loop._publication_complete_read_paths = read_paths
    known_claims = {c['id']: c for c in claims}
    for cid, claim in source_products['claim'].items():
        if cid in known_claims and known_claims[cid] != claim:
            raise ContractError('answer_source_conflict', '当前与原答数量视图冲突。')
        if cid not in known_claims:
            claims.append(claim)
        identities.update({n: i for p in claim['basis_refs'] for n, i in p['data_identities'].items()})
    for req in projected:
        if req.get('request_root') and req['source_turn'] == last_request and source_products['claim']:
            req['context_claim_ids'] = list(dict.fromkeys(req.get('context_claim_ids', req['claim_ids'])
                                                       + list(source_products['claim'])))
    available = _product_maps(claims, artifacts, effects)
    if selected_products is not None or source_products['claim']:
        unchanged = {ref for kind, products in available.items() for ref, product in products.items()
                     if matched_products[kind].get(ref) == product
                     and (kind != 'claim' or product.get('target', {}).get('tool') != 'curve_fitting')}
        rows = catalogue(claims, artifacts, effects, state=state, reuse=rows, unchanged=unchanged)
    snapshot=HostSnapshot.freeze(session_id=loop.session_id,turn_id=getattr(loop,"_publication_turn_id","turn"),
        history_revision=history.revision,requirement_revision=state.requirement_revision,mode=mode,
        requirements=projected,claims=claims,artifacts=artifacts,effects=effects,data_identities=identities,
        plan_id=(state.analysis_plan or {}).get("id", ""),uses_result_context=mode=="result_followup",confirmation_refs=confirmations,
        current_use_views=current_use_views, current_use_requirements=scoped.answer_requirements,
        hypotheses=hypothesis_parts)
    receipt_ids = _snapshot_receipt_ids({'claims': claims, 'artifacts': artifacts, 'effects': effects})
    receipt_digests = {r['id']: digest(encode(r)) for r in state.tool_receipts if r.get('id') in receipt_ids}
    loop._publication_runtime = _PublicationRead(
        delivery_projection, snapshot, history, gaps, prior_requests, answers, prior_messages,
        (state.analysis_plan or {}).get('plan_sha256'), receipt_digests, rows, read_sources,
        tuple(loop.context.turn_receipt_ids), tuple(r['id'] for r in state.tool_receipts),
        product_admissions(projected, available), selected_products)
    return (snapshot, list(baselines.values())) if with_baselines else snapshot


_REUSABLE_REQUIREMENT_REF = 'same_payload_requirement_v1'
_REUSABLE_BASELINE_FIELDS = frozenset({'answer_id','session_id','turn_id','content_sha256',
    'body','source_requirement_ids','requirement_outcomes','published_products','requirements','data_identities'})
_REUSABLE_BASELINE_OPTIONAL = frozenset({'obligation_origins', 'published_text', 'claims'})
# Compression eligibility only: existing HostSnapshot.freeze requirement fields,
# with the two nested baseline fields removed by answer_baselines' original projection.
_REUSABLE_REQUIREMENT_REQUIRED = frozenset({'id','text','source_turn','claim_ids',
    'open_purposes','artifact_ids','gap','withdrawn'})
_REUSABLE_REQUIREMENT_OPTIONAL = frozenset({'context_claim_ids','product_claim_ids',
    'product_artifact_ids','product_effect_ids','effect_ids','source_request','pending_deliveries','uncovered_request_spans',
    'gap_context','verified_limits','answer_constraint','answer_style','request_root',
    'business_context','business_request','business_continuation','required_business_effects','necessary_scope','execution_boundary','inherited_answer',
    'required_delivery_contracts','required_delivery_refs','direct_product_refs','prior_delivery'})
def _reusable_requirement_reference_present(view):
    if not isinstance(view,dict) or not isinstance(view.get('reusable_answers'),list):return False
    return any(isinstance(item,dict) and _REUSABLE_REQUIREMENT_REF in item
        and not _complete_reusable_requirement_literal(item)
        for row in view['reusable_answers'] if isinstance(row,dict)
        for item in (row.get('requirements') if isinstance(row.get('requirements'),list) else []))


def _reusable_requirement_container(view, session_id=None):
    if not isinstance(view,dict):return None
    rows,slots=view.get('reusable_answers'),view.get('answer_slots')
    if not isinstance(rows,list) or not rows or not isinstance(slots,dict):return None
    if session_id is not None and (not isinstance(session_id,str) or not session_id.strip()):return None
    seen=set();expected={};owner=session_id
    for index,row in enumerate(rows):
        if (not isinstance(row,dict) or not _REUSABLE_BASELINE_FIELDS.issubset(row)
                or set(row)-_REUSABLE_BASELINE_FIELDS-_REUSABLE_BASELINE_OPTIONAL):return None
        if 'obligation_origins' in row and not isinstance(row['obligation_origins'],list):return None
        if any(not isinstance(row.get(k),str) or not row[k].strip()
               for k in ('answer_id','session_id','turn_id','content_sha256')):return None
        if row['answer_id'] in seen:return None
        seen.add(row['answer_id']);expected['answer_'+str(index)]=row['answer_id']
        if owner is None:owner=row['session_id']
        if row['session_id']!=owner:return None
        if (not isinstance(row['body'],str) or not isinstance(row['requirements'],list)
                or not isinstance(row['source_requirement_ids'],list)
                or not isinstance(row['requirement_outcomes'],list)
                or not isinstance(row['published_products'],list)
                or not isinstance(row['data_identities'],dict)):return None
    if set(slots)!=set(expected) or any(type(slots[k]) is not str or slots[k]!=v for k,v in expected.items()):return None
    return rows,slots,owner


def _complete_reusable_requirement_literal(value):
    return (isinstance(value,dict) and _REUSABLE_REQUIREMENT_REQUIRED.issubset(value)
        and isinstance(value.get('id'),str) and bool(value['id'].strip()))


def _known_reusable_requirement(value):
    return (_complete_reusable_requirement_literal(value)
        and set(value).issubset(_REUSABLE_REQUIREMENT_REQUIRED|_REUSABLE_REQUIREMENT_OPTIONAL))


def expand_reusable_answer_requirements(view, *, session_id=None):
    """Expand only this issued view's earlier literal values; never read a source.

    Frame supplies its real session. A fixed public author can only infer one
    uniform session from the same supplied catalogue. Existing canonical frame
    admission binds the request; this helper cannot accept another mutable view.
    """
    if not _reusable_requirement_reference_present(view):return view
    def reject(reason,path=()):
        raise ContractError('stale_answer_baseline',reason,path=path)
    container=_reusable_requirement_container(view,session_id)
    if container is None:reject('原答案引用的同次目录身份、字段或槽不可核。',['reusable_answers'])
    rows,slots,session=container
    positions={'answer_'+str(i):i for i in range(len(rows))}
    expanded=deepcopy(rows)
    for index,row in enumerate(rows):
        for position,item in enumerate(row['requirements']):
            if (not isinstance(item,dict) or _REUSABLE_REQUIREMENT_REF not in item
                    or _complete_reusable_requirement_literal(item)):continue
            path=['reusable_answers',index,'requirements',position]
            ref=item[_REUSABLE_REQUIREMENT_REF]
            if (set(item)!={_REUSABLE_REQUIREMENT_REF} or not isinstance(ref,dict)
                    or set(ref)!={'source_answer','requirement_index'}):
                reject('原答案必要范围引用形状不合法。',path)
            slot,offset=ref['source_answer'],ref['requirement_index']
            if type(slot) is not str or slot not in positions or type(offset) is not int or offset<0:
                reject('原答案必要范围引用必须使用本次槽和非负整数索引。',path)
            owner=positions[slot]
            if owner>=index:reject('原答案必要范围只能引用严格更早的原完整行。',path)
            target=rows[owner]
            try:same_source=encode(target['data_identities'])==encode(row['data_identities'])
            except (ValueError,TypeError):reject('原答案必要范围的原来源身份不可核。',path)
            if target['session_id']!=session or not same_source or offset>=len(target['requirements']):
                reject('原答案必要范围引用超出本次同源完整对象。',path)
            value=target['requirements'][offset]
            if not _known_reusable_requirement(value) or _REUSABLE_REQUIREMENT_REF in value:
                reject('原答案必要范围引用不能形成链、循环或未知对象。',path)
            expanded[index]['requirements'][position]=deepcopy(value)
    return {**view,'reusable_answers':expanded}


def publication_prompt(loop, *, base_prompt=""):
    snapshot, baselines = snapshot_for_turn(loop, with_baselines=True, offer_rewrites=True)
    instruction = """<accepted_answer_contract>
选择实际提供的业务工具并给出其真实参数；宿主在执行前登记正式步骤，返回真实结果、来源与限制。工具发现不授予执行权限。
来源未通过明确原文绑定时，如需在本轮附件上拟合，先给出所选附件的 start_analysis 和同批实际 curve_fitting 参数，让本轮一次独立许可逐项核定。
描述、比较、拟合和制图的正式结果由原问及有效修订确定展示范围，再用真实回执证明产出。研究备注只用于用户需要的记录或实际竞争假设；同一个计算结果无需另登记一次才能交付。
完成计算后调用submit_answer提交终稿，解释、限制和条件建议放入content的原purpose/text项；直接散文不会进入审核、保存或正式答案。rewrite_answer选择本次answer_slots提供的source_answer、audience和scope。同一响应只提交一个终稿，不与执行工具混批。
只有product_slots中included_by_default=true的产品由宿主按真实确认及实际回执直接交付；其他需要展示的合法产品须在submit_answer.products显式选择真实身份。类型、指标、窗口、单位与来源由宿主从该回执绑定，不重复描述以取得发表资格。原问词语不自动产生默认选择。槽位可见不等于已发表，content复述结果不能替代产品交付。额外完整产品保留工作台。纯咨询、合法未知或无合格产品仍可省略并给有用说明，原必需结果未取得仍保留缺口。不得造槽、自动全选或放宽来源/版本/方法/范围。rewrite_answer保留所选原答案实际交付的产品。
展示选择不改变原请求义务、必要效果或完成标准。解释和条件建议沿原一次审核；保持单位、范围和证据强度，建议不表示已经执行。无需生成内部ID、SHA或revision。
</accepted_answer_contract>
"""
    from data_agent.llm.request_policy import resolve_request_budget
    from data_agent.llm.client import _convert_tools
    cfg = get_config()
    model = getattr(loop.client, "model_id", None)
    if not isinstance(model, str): model = cfg.model_id
    output = getattr(loop.client, "max_tokens", None)
    if type(output) is not int: output = cfg.max_tokens
    policy = resolve_request_budget(model, cfg, output)
    from .turns import current_request_root, request_source_view
    source = request_source_view(loop)
    host = snapshot.as_dict()
    carried = {r['id']: r['prior_delivery'] for r in host['requirements'] if r.get('prior_delivery')}
    messages = [{k:v for k,v in m.items() if k not in {"reply_id", "publication_rejected"}}
                for m in loop._provider_messages() or []]
    offered_tools = loop._tools_for_current_round()
    tools = _convert_tools(offered_tools) if offered_tools else None
    def measure(value):
        system = base_prompt + "\n\n" + instruction + encode(value)
        return policy.estimate([{"role":"system","content":system}] + messages, tools)["tokens"]
    from .continuation_view import answer_summary, deferred_completed_refs
    read_paths = getattr(loop, '_publication_complete_read_paths', ())
    deferred = deferred_completed_refs(host, loop.context.analysis_state, source['request_id'],
        [b for b in baselines if 'published_products' in b], read_paths=read_paths)
    context = model_publication_context(snapshot, loop.context.analysis_state, request_id=source['request_id'],
                                        soft_budget=cfg.publication_soft_tokens,
                                        projection=loop._publication_runtime.projection, rows=loop._publication_runtime.rows,
                                        completed_detail=deferred,
                                        source_claim_ids={row['claim_id'] for row in getattr(loop, '_publication_source_catalog', {}).values()
                                                          if row.get('claim_id')})
    context.pop("snapshot_digest")
    context['reusable_answers'] = [answer_summary(b) for b in baselines]
    context['answer_slots'] = {'answer_'+str(i):b['answer_id'] for i,b in enumerate(baselines)}
    loop._publication_terminal_requirements = host['requirements']
    available = _product_maps(host['claims'], host['artifacts'], host['effects'])
    from data_agent.web.blueprints.uploads import current_request_uploads
    uploads = current_request_uploads(loop, source['request_id'])
    context['current_uploads'] = {k:v for k,v in uploads.items() if k != 'request_id'}
    context['upload_alias_sources'] = [
        {'source':'upload:'+row['upload_id'], 'intake_dataset':row['dataset'],
         'name_origin':'host_intake', 'alias_operation':'load_data', 'alias_parameter':'name'}
        for row in uploads.get('uploads', [])]
    loop._publication_request_source = source
    context['request_source'] = {'message_ref': source['message_ref'], 'spans': [
        {'ref': span['ref'], 'text': span['text']} for span in source['spans']]}
    from .products import public_product_contracts
    context["selected_method_contracts"] = public_product_contracts({d['name'] for d in offered_tools})
    context['reusable_answer_policy'] = '旧答先提供准确身份、原问和完成状态。改写新增正文前用read_file显式view=accepted_answer、source_answer本次槽、scope及answer_details准确路径/SHA，完整读取公开来源视图；宿主核完整私有原件与证明，再在本轮answer_references提供原量值。部分页不授完整读取权，旧槽不能跨轮使用。content为空且仅重排宿主原产品时，仍由宿主完整核原件，不要求模型读取私有证明。默认raw仍可精确读原文件。未读值不可猜测，已完成义务无需重算。'
    if carried:
        context['prior_deliveries'] = {
            rid: {'answer_id': row['answer_id'],
                  'counts': {kind: len(refs) for kind, refs in row['products'].items()}}
            for rid, row in carried.items()}
        context['reusable_answer_policy'] += ('prior_deliveries 是仍有效且已实际写入旧答的产品。'
            '原问可仍有未完成的表达或解释，按真实缺口继续；这些已交付产品无需搜索工具或再计算。')
    from .requirements import business_task_binding
    context['business_tasks'] = business_task_binding(loop.context)
    from .turns import prior_request_slots, original_request_slots
    context['request_slots'] = prior_request_slots(loop)
    context['original_request_slots'] = original_request_slots(loop)
    # The current canonical request is independent of the persistent business.
    current_request = current_request_root(loop.context.analysis_state, loop.messages)
    context['business_binding'] = deepcopy(current_request.get('business_request')) if current_request else None
    if current_request and current_request.get('business_continuation'):
        context['business_continuation'] = {key:deepcopy(value)
            for key,value in current_request['business_continuation'].items() if key != 'measurement_binding'}
    registered = {ref['answer_id']: ref for ref in loop.context.analysis_state.accepted_answers}
    baseline_views = {b['answer_id']: {'answer_ref': registered[b['answer_id']]}
                      for b in context['reusable_answers']}
    # Presentation choices are offered by the same immutable request frame.
    # They are not answer targets, requirements, or another product store.
    from .deliveries import formal_product_owners
    admissions = loop._publication_runtime.admissions
    default_products = formal_product_owners(admissions)
    from .presentation_scope import mechanical_settlements
    from .turns import answer_owner
    owner = answer_owner(host['requirements'], source['request_id'])
    selected = {ref for (_, ref), owners in default_products.items() if owner['id'] in owners}
    settled, pending = mechanical_settlements(owner, host['claims'], selected,
                                             artifacts=host['artifacts'], effects=host['effects'])
    if settled:
        context['remaining_answer_obligations'] = [span['text'] for span in pending]
    eligible = {kind:set() for kind in available}
    for (kind, ref), owners in admissions.items():
        if any({'candidate', 'selected'} <= roles for roles in owners.values()):
            eligible[kind].add(ref)
    # A deliberate old-answer read opens expression evidence below, not fresh
    # product choices. Explicit current result duties still reopen their own
    # products through deferred_completed_refs.
    for kind in eligible:
        eligible[kind].difference_update(deferred[kind])
    context['answer_details'] = {'answer_'+str(i): {'path':baseline_views[b['answer_id']]['answer_ref']['path'],
        'expected_sha256':baseline_views[b['answer_id']]['answer_ref']['sha256'].removeprefix('sha256:'),
        'source_view': {'view': 'accepted_answer', 'source_answer': 'answer_'+str(i), 'scopes': ['turn', 'session']}}
        for i,b in enumerate(baselines)}
    context['read_answer_sources'] = deepcopy(getattr(loop, '_publication_read_sources', []))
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
                'included_by_default': (kind, ref) in default_products,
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
    from .answer_references import build_reference_catalog, reference_slots, terminal_reference_catalog
    reference_claim_ids = set(context['answer_request']['claim_refs'])
    reference_claim_ids.intersection_update(row[0] for row in context['claims'])
    reference_catalog = build_reference_catalog([p for cid,p in available['claim'].items() if cid in reference_claim_ids],
        product_slots=context['product_slots'], requirements=[owner],
        rule_context=getattr(loop, '_effective_rule_context', {}))
    # Source-specific operands are restricted to saved rendered products/paths;
    # a supporting claim does not expose every unrendered leaf in its receipt.
    source_catalog = getattr(loop, '_publication_source_catalog', {})
    source_ids = {r['claim_id'] for r in source_catalog.values() if r.get('claim_id')}
    reference_catalog = {ref: row for ref, row in reference_catalog.items()
                         if row.get('claim_id') not in source_ids or ref in source_catalog}
    reference_catalog.update(source_catalog)
    operands = terminal_reference_catalog(reference_catalog)
    operand_slots = reference_slots(operands)
    context['answer_references'] = {slot: operands[ref] for slot, ref in operand_slots.items()}
    context['model_view_instruction'] += (
        ' content优先用runs把自然文字与answer_references中的ref或有界expression交错；'
        'content[].runs必须是数组，普通解释不要用program_arithmetic包装。'
        'product_N只用于选择产品，runs.ref只用answer_references的实际槽键，两种目录不可互换。'
        'text中避免重抄数值、日期和编号；需要准确数量时拆成ref节点，普通列举可用无序Markdown列表。'
        '用本次实际提供的短槽键作为ref，宿主负责显示。不要使用claim_id或其他轮次的槽。日期或标识用默认显示；只有确需转换且目录允许时才填写display。'
        '普通数值ref也可用decimals指定raw精度；不与display同时填写，不授予尺度转换。'
        'rule引用仅表示有效规范，不授予数据事实或单位。明确局部示例可用example声明label、constants和runs；'
        '仅解释坐标名称时可用coordinate_label声明D7等D加六位以内数字的标签；标签不证明观测、尺度或实际结果。'
        '原程序的算术说明可用program_arithmetic.runs引用同一程序的输入叶及结果叶；'
        '计算节点含calculation(op为difference/percentage_points/relative_percent、inputs为两个ref节点、result为原结果ref节点)和decimals，'
        '值节点含ref和decimals。宿主会生成程序算术说明及源尺度/业务方法未核提示；此引用不授数据单位或结果完成权。'
        '示例内数量用constant或calculation(op为sum/difference/product/ratio、inputs为两个本地常量键)、display；'
        '日期/版本用label及kind=date/version，错误引文用denied_quote及同段denial。示例不能满足实际结果或操作。'
        '不回填值/SHA/路径。完整标量引用实际接受后才算该结果的显式选择；'
        '按同一claim的业务含义、path和单位选择已提供的引用。开放段中引用确有必要的已核数值时用本轮 runs 绑定；审核判断文字含义，不会替作者补造数字证明。'
        '可独立交付的背景解释与建议分段，建议保留完整AND、触发和停止条件。'
        '用户给出的未来行动规则按原条件交付，说明实际观察边界；尚未观察的条件不能当作已满足，也不登记为现在必做的新窗口计算。'
        '如果歧义只影响后续行动是否触发，先交付可独立核定的结果并保留原条件，不把它升级成整问确认。'
        'included_by_default=true的整表/图按原绑定交付；其他需展示产品用products或product节点明确选择，不从原问词语补选或自动全选。'
        '数量省略display_styles表示仅raw；省略expression_operations表示raw、negate、abs。目录只说明编译器允许的显示和运算；'
        '无percent时保原始值或合法无量纲比率，不能仅凭列名、0到1的范围或value_scale推断实际比例尺度。'
        '假设显示必须用hypothetical及本段完整assumption，不得当实际单位或已验证预测。'
        '自然text用于解释、限制和完整条件，不重复抄录已交付事实。审核只判断新增解释、建议和原问剩余义务。'
        '若给出remaining_answer_obligations，它们是尚未闭合的原文；不能假定全是解释，按完整原问保留必要结果、操作及开放内容，'
        '同一义务只交付一次。保留完整条件和反例边界，无需另写事实摘要。')
    from .contracts import METHOD_SCOPE_GUIDANCE
    context['model_view_instruction'] += (
        '连续对话须分别处理原任务已交付内容、本轮明确的新解释或未完工作；'
        '旧任务完成不等于本轮新问题已回答。解释旧结果需要当前证据时，'
        '先按answer_details准确读取accepted_answer公共来源视图，不猜来源、不重算。'
        '只有没有新要求且原任务确已完整完成的回读才可仅给精确回链。'
        '宿主已呈现完整产品和共同限制；文字应连接结果与本轮问题，'
        '不要机械重述每个单元格、重复共同限制或用自称已完成代替解释。'
    )
    context['model_view_instruction'] += METHOD_SCOPE_GUIDANCE + (
        '正式图使用现有create_chart的purpose=evidence/insight及原证据合同；'
        'exploratory只供探索查看，不是正式答案产品，不补足正式图义务。'
        '宿主仅在既有唯一来源/版本/结果绑定成立时承接证明，不从标题、同值或相近身份猜绑。')
    context['model_view_instruction'] += (
        ' start_analysis/continue_analysis只登记真实业务和来源；计算后显式选择本次实际需要的products。'
        '需要保原句时可用text配literal_references，每项含Unicode的start/end和value引用；不提交host_bindings。')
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
    from .answer_references import compact_reference_roles
    from .turns import compact_request_context
    compact_reference_roles(context)
    compact_request_context(context, source)
    context['model_view_schema'] = 'publication_model_view.v2'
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
        context['model_view_instruction']='容量不足；可用product_slots选择原已核产品，开放解释本轮未核。原必要义务不变，不得宣称全部完成。request_source完整message_ref的span保text，其余span按start/end取同一完整原问；answer_request.source_ref指该完整原问。'
        compact_request_context(context, source)
    loop._publication_model_view_issue=context.get('model_view_issue')
    loop._publication_request_view = context
    loop._publication_terminal_products = {**available, 'baseline_views': baseline_views,
        'read_sources': deepcopy(getattr(loop, '_publication_read_sources', [])),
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


def model_publication_context(snapshot, state, *, budget=None, product_gaps=(), measure=None, soft_budget=None,
                              request_id=None, source_claim_ids=(), projection=None, rows=None, completed_detail=None):
    """Project the same immutable authority; proofs never occupy model slots.

    Necessary products and explanation context keep complete values and limits.
    Unrequested details remain in original receipts. Shared metadata is interned
    without changing it; a soft token target never removes a required item.
    """
    host = snapshot.as_dict()
    # A model view has no completion authority. The complete host snapshot and
    # original receipts remain unchanged, including unrequested audit tables.
    visible = {cid for req in host["requirements"] if not req["withdrawn"] for cid in req["claim_ids"]}
    for req in host["requirements"]:
        if not req["withdrawn"]:
            visible.update(req.get("context_claim_ids", req["claim_ids"]))
    from .deliveries import catalogue
    reusable = {}
    if projection is None and request_id is None:
        # Rootless offline callers can inspect the old recorded obligations.
        from .deliveries import matches, project_deliveries
        host_ids = {r['id'] for r in host['requirements']}
        original = [r for r in state.answer_requirements
                    if r['id'] in host_ids and r.get('lifecycle_status') == 'active' and not r.get('request_root')]
        rows, projection = project_deliveries(original, host['claims'], host['artifacts'],
                                             effects=host.get('effects', []), product_gaps=product_gaps)
        for row in rows:
            ids = [d['id'] for req in original for d in req.get('necessary_deliveries', [])
                   if matches(d, row, req.get('source_data_identities', {}), explicit=True)
                   and row.get('source_message_ref') in {None, req['source_message_ref']}]
            if ids:
                reusable[row['id']] = ids
                visible.update(row['claim_ids'])
    elif rows is None:
        rows = catalogue(host['claims'], host['artifacts'], host.get('effects', []), state=state)
    projection = projection or {}
    from .continuation_view import deferred_completed_refs
    if completed_detail is None:
        completed_detail = deferred_completed_refs(host, state, request_id, [])
    visible.difference_update(completed_detail['claim'] - set(source_claim_ids))
    context = {"snapshot_digest": snapshot.digest,
               **{k: v for k, v in host.items() if k not in {'requirements', 'current_use_views', 'claims'}}}
    for kind, key in (('artifact', 'artifacts'), ('effect', 'effects')):
        context[key] = [p for p in host.get(key, []) if p['id'] not in completed_detail[kind]]
    if request_id is not None:
        from .turns import answer_owner
        owner = answer_owner(host['requirements'], request_id)
        context['answer_request'] = {'text':owner['source_request'],
                                    'claim_refs':[ref for ref in owner.get('context_claim_ids',owner['claim_ids']) if ref in visible]}
        if owner.get('business_context'):context['business_task']=deepcopy(owner['business_context'])
        business_id = owner.get('business_context', {}).get('owner_id')
        if business_id:
            business_members = {r['id'] for r in state.answer_requirements
                if r['id'] == business_id or r.get('business_requirement_id') == business_id}
            prior = [r for r in host['requirements'] if not r['withdrawn'] and r['source_turn'] != request_id
                and r['id'] in business_members]
            inherited = [r for r in prior if r.get('inherited_answer')]
            unresolved = [r for r in prior if not r.get('inherited_answer')]
            context['business_completion'] = {
                'business_requirement_id': business_id,
                'prior_requirements_complete': bool(prior) and not unresolved,
                'inherited_prior': [{'requirement_id':r['id'], 'source_turn':r['source_turn'],
                    'answer_id':r['inherited_answer']['answer_ref']['answer_id'],
                    'status':r['inherited_answer']['outcome']['status']} for r in inherited],
                'requires_current_review': [{'requirement_id':r['id'], 'source_turn':r['source_turn'],
                    'original_request':r.get('source_request',r['text']), 'gap':deepcopy(r['gap'])} for r in unresolved],
                'current_request': owner['source_request'],
                'instruction': 'inherited_prior仅是精确原接受对象中未改变且当前证明有效的已完成义务，不需重新计算或为旧已完成项虚构业务澄清。requires_current_review为空表示当前没有待重核的旧义务；仍须独立回答current_request，真实新增要求、未完成余项和来源或方法变化不能借旧完成跳过。此视图不增加执行权限。'}
    context["catalogue_fields"]=["id","kind","metrics","quantity","parameters","declared_delivery_ids"]
    context["reusable_products"]=[{"id":cid,"delivery_ids":ids} for cid,ids in reusable.items()]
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
    context["model_view_schema"] = "publication_model_view.v1"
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
    if budget is None and soft_budget is None:
        return context
    from data_agent.llm.request_policy import count_request_tokens
    cfg = get_config()
    if soft_budget is not None or measure is None:
        view_tokens = count_request_tokens(cfg.model_id, [{"role":"system","content":encode(context)}],
                                           tokenizer_path=cfg.model_tokenizer)["tokens"]
    if soft_budget is not None:
        context["model_view_budget"] = {"soft_target_tokens":soft_budget, "expanded_past_soft_target":view_tokens > soft_budget}
    if budget is None or (measure(context) if measure is not None else view_tokens) <= budget:
        return context
    # Metadata alone can exceed the budget. Retain every goal identity, expose
    # the boundary, and let the same service deliver all verified host facts.
    # The model cannot approve open prose when it did not consume this view.
    return {"snapshot_digest":snapshot.digest,"model_view_schema":"publication_model_view.v1",
            "model_view_issue":{"code":"publication_context_size","reason":"必要交付及上下文超过当前模型完整请求的token容量预算；宿主保留全部已核事实，开放解释本轮未核，需分批完成。"},
            "requirements":[{"id":r["id"],"source_turn":r["source_turn"],"withdrawn":r["withdrawn"]} for r in host["requirements"]],
            "claims":[],"artifacts":[],"model_view_instruction":"必要目录超预算；仅用实际submit_answer通道提交content=[]，宿主保留事实及容量缺口。不得补值、生成未核解释或宣称全部完成。"}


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


def publish(loop,raw):
    with _publication_phase(loop, 'publish_total', inclusive=True):
        return _publish(loop, raw)


def _review_context(loop, history, prior, answers, prior_messages):
    """Use original request context and only exact accepted historical material."""
    from .turns import current_request_root

    state = loop.context.analysis_state
    root = current_request_root(state, history.messages)
    if not root:
        return {}
    request_ids = {row['request_id'] for row in prior}
    explicit = {row['answer_id'] for row in getattr(loop, '_publication_read_sources', ())}
    if root.get('source_answer_id'):
        explicit.add(root['source_answer_id'])
    historical = []
    remaining = 12_000
    registered = {ref['answer_id']: ref for ref in state.accepted_answers}
    for source, message in reversed(prior_messages):
        ref = message.get('answer_ref')
        if not ref or registered.get(ref['answer_id']) != ref or (
                ref['answer_id'] not in explicit
                and (source not in request_ids or message.get('context_kind') != 'knowledge')):
            continue
        answer = answers.get(encode(ref))
        if answer is None:
            if ref['answer_id'] in explicit:
                raise ContractError('stale_answer_baseline', '原审核所用的准确答复当前不可读。')
            continue
        host = answer['source_snapshot']
        prior_root = next((r for r in host['requirements'] if r.get('request_root')), None)
        selected = answer['answer_id'] in explicit
        knowledge = (prior_root and prior_root['source_turn'] in request_ids and answer['audit_status'] == 'reviewed'
                     and not any(host.get(key) for key in ('claims', 'artifacts', 'effects', 'data_identities'))
                     and any(row['requirement_id'] == prior_root['id'] and row['status'] == 'answered'
                             for row in answer['requirement_outcomes']))
        if not selected and not knowledge:
            continue
        body = answer['body']
        row = {'answer_id': answer['answer_id'], 'answer_ref': ref,
               'request_id': prior_root['source_turn'] if prior_root else None}
        size = len(body.encode('utf-8'))
        if size <= remaining:
            row['accepted_body'] = body
            remaining -= size
        else:
            row['body_omitted'] = True
        historical.append(row)
    return {'prior_requests': prior, 'accepted_answers': list(reversed(historical))} if prior or historical else {}


def _publish(loop,raw):
    snapshot = (raw.snapshot if isinstance(raw, PreparedDraft) else None) or snapshot_for_turn(loop)
    try:
        if isinstance(raw, PreparedDraft):
            if raw.snapshot_digest != snapshot.digest:
                raise ContractError('stale_terminal_products', '终稿快照已经变化。')
        else: parse_draft(raw,snapshot.digest)
    except ContractError as exc:
        _archive_candidate(loop,snapshot,raw,[{"code":exc.code,"reason":str(exc)}])
        # The typed admission already built this draft. An invalid internal
        # document is a host contract fault, never a second model JSON task.
        raise ContractError('request_terminal_draft', '宿主终稿合同错误：'+exc.code, path=exc.path) from exc
    cache=getattr(loop,"_publication_service",None)
    if cache is None or cache.snapshot.digest!=snapshot.digest:
        # One audit budget belongs to this turn even if a late snapshot changed.
        from .continuation_view import repeated_calculation_readback
        used=getattr(loop,"_publication_audit_used",False)
        read = loop._publication_runtime
        cache=PublicationService(snapshot,auditor=None if used else lambda request: _review_once(loop,request),model_view_issue=getattr(loop,"_publication_model_view_issue",None),
            rule_context=getattr(loop,"_publication_rule_context",{}),
            prior_context=_review_context(loop, read.history, read.prior_requests, read.answers, read.messages),
            calculation_readbacks=repeated_calculation_readback(loop.messages))
        loop._publication_service=cache
    with _publication_phase(loop, 'service_publish', inclusive=True):
        answer=cache.publish(raw)
    loop._accepted_answer=answer.as_dict()
    rejected=[t for t in loop._accepted_answer["render_trace"] if t["disposition"] in {"reject","rejected","unassessed"}]
    if rejected or loop._accepted_answer["issues"]:
        _archive_candidate(loop,snapshot,raw.encoded if isinstance(raw,PreparedDraft) else raw,loop._accepted_answer["issues"]+rejected)
    return loop._accepted_answer["body"],None


def recheck_publication(loop, read, history, *, expanded=None):
    """Return the frozen normal view when its originals can still prove it."""
    host = read.snapshot.as_dict()
    state = loop.context.analysis_state
    if (tuple(r['id'] for r in state.tool_receipts) != read.receipt_ids
            or tuple(loop.context.turn_receipt_ids) != read.turn_receipt_ids):
        return None
    plan = state.analysis_plan or {}
    if (host['turn_id'] != loop._publication_turn_id or state.requirement_revision != host['requirement_revision']
            or plan.get('id', '') != host['plan_id'] or plan.get('plan_sha256') != read.plan_sha
            or current_confirmation_refs(loop, current_request=True) != host['confirmation_refs']):
        raise ContractError('publication_origin', '原需求、计划或确认已变化。')
    from data_agent.session.history import request_message_owners
    from data_agent.session.public_messages import _expanded_public_history
    if expanded is None:
        expanded = _expanded_public_history(history.messages, loop.session_id, strict=True)
    messages = list(request_message_owners(expanded))
    _verify_publication_origins(loop, host, messages, read.read_sources)
    if _verify_publication_products(loop, host, read, require_seals=True):
        return read.snapshot


def retain_repair_draft(loop, code):
    """Known pre-dispatch capacity refusal: revalidate and retain, never retry.

    This is the original submitted draft, not a manufactured model response.
    No across-request proof survives and no semantic call is attempted.
    """
    pending = getattr(loop, '_terminal_repair', None)
    if pending is None or loop._interrupt_event.is_set():
        return None
    from .turns import current_request_message
    history = load_canonical_history(loop.session_id)
    source = current_request_message(loop.session_id, history.messages)
    frozen = pending['frame']
    goals = [r for r in loop.context.analysis_state.answer_requirements if r.get('lifecycle_status') == 'active']
    if (source.get('request_id') != frozen['request_id'] or loop._publication_turn_id != frozen['turn_id']
            or encode(loop.context.analysis_state.analysis_plan or {}) != frozen['plan_state_json']
            or encode(loop.context.workspace._publication_source_identities()) != frozen['sources_json']
            or encode(goals) != frozen['goals_json']
            or encode(getattr(loop, '_effective_rule_context', {})) != frozen['rules_json']):
        raise ContractError('stale_terminal_repair', '预算阻断后原问、来源、权限或范围已变化，不能复用旧草案。')
    saved = pending.get('prepared')
    fresh = None
    if saved:
        from data_agent.session.public_messages import _expanded_public_history
        read = pending['runtime']
        try:
            original = _expanded_public_history(read.history.messages, loop.session_id, strict=True)
            current = _expanded_public_history(history.messages, loop.session_id, strict=True)
            feedback = current[-1] if current else {}
            if (current[:-1] != original or feedback.get('role') != 'system'
                    or feedback.get('context_kind') != 'terminal_feedback'
                    or strict_loads(feedback['content']).get('repair', {}).get('repair_of') != pending['token']):
                raise ContractError('publication_origin', '预算阻断后规范历史已变化。')
            issued = recheck_publication(loop, read, history, expanded=current)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            raise ContractError('stale_terminal_repair', '预算阻断后产品或提交围栏已变化。') from exc
        if issued:
            fresh = issued.with_history_revision(history.revision)
            loop._publication_runtime = read._replace(snapshot=fresh, history=history)
    if fresh is None:
        fresh = snapshot_for_turn(loop)
        if saved and saved.snapshot.with_history_revision(fresh.as_dict()['history_revision']) != fresh:
            raise ContractError('stale_terminal_repair', '预算阻断后产品或提交围栏已变化。')
    if saved:
        document = saved.as_dict()
    else:
        document = {'schema': SCHEMA, 'sections': [], 'issues': [],
            'submission_trace': {'raw_arguments': pending['raw_arguments'], 'initial_issues': pending['issues']}}
    issue = {'code': code, 'reason': '修复请求在派发前因容量额度拒绝；已核结果保留，开放内容和原问完成未核。'}
    document['submission_trace']['repair_capacity_refusal'] = issue
    loop._publication_service = PublicationService(fresh, auditor=None, model_view_issue=issue,
        rule_context=getattr(loop, '_publication_rule_context', {}))
    body, _ = publish(loop, PreparedDraft(encode(document), fresh.digest, snapshot=fresh,
        product_admissions=saved.product_admissions if saved else loop._publication_runtime.admissions,
        product_owners=saved.product_owners if saved else None))
    return body


def read_answer(session_id,reference):
    root=(get_config().sessions_resolved/session_id).resolve()
    path=(root/reference["path"]).resolve()
    if not path.is_relative_to(root/"analyses") or path.suffix!=".json":
        raise ContractError("answer_path","接受答案引用越界。")
    raw=path.read_bytes()
    if "sha256:"+hashlib.sha256(raw).hexdigest()!=reference["sha256"]:
        raise ContractError("answer_digest","接受答案产物摘要不一致。")
    answer=json.loads(raw)
    if answer["session_id"]!=session_id or answer["answer_id"]!=reference["answer_id"] or answer["schema"] not in READABLE_SCHEMAS:
        raise ContractError("answer_identity","接受答案身份不一致。")
    if digest(answer["body"])!=answer["content_sha256"] or answer["content_sha256"]!=reference["content_sha256"]:
        raise ContractError("answer_body","接受答案正文摘要不一致。")
    return answer


def commit(loop,assistant_msg,final_text):
    with _publication_phase(loop, 'commit_total',
            draft_digest=(getattr(loop, '_accepted_answer', None) or {}).get('draft_digest', ''), inclusive=True):
        return _commit(loop, assistant_msg, final_text)


def _retain_unchanged_deliveries(loop, previous, fresh, answer):
    """On product invalidation, keep only independently verified old products."""
    old, current = previous.as_dict(), fresh.as_dict()
    fence = ('session_id', 'turn_id', 'history_revision', 'requirement_revision', 'plan_id', 'confirmation_refs')
    if any(old[key] != current[key] for key in fence):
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
    return _publish_verified_results(loop, fresh,
        {'code': 'publication_product_invalidated', 'reason': '部分来源或产物在提交前失效，相关结果和解释未完成。'},
        answer.get('submission_trace', {}), retain_from=answer)


def _published_product_refs(answer):
    """The accepted rows of a prior answer, by product kind."""
    published = {'claim': [], 'artifact': [], 'effect': []}
    for row in accepted_render_rows(answer, published):
        if row.get('ref'):
            published[row['kind']].append(row['ref'])
    for artifact in answer.get('artifact_refs', ()):
        if isinstance(artifact, dict) and artifact.get('id'):
            published['artifact'].append(artifact['id'])
    return {kind: list(dict.fromkeys(refs)) for kind, refs in published.items()}


def seed_prior_delivery(requirements, answer, fresh_ids):
    """Historical read-only reconstruction of the former direct-product seed.

    New commit recovery uses the original retained composition below instead
    of turning a not-yet-committed object into an alleged prior delivery.
    """
    published = _published_product_refs(answer)
    seeded = []
    for req in requirements:
        if (req.get('withdrawn') or req.get('inherited_answer') or req.get('gap')
                or not req.get('request_root')):
            seeded.append(req)
            continue
        carried = {kind: [ref for ref in published[kind] if ref in fresh_ids[kind]]
                   for kind in ('claim', 'artifact', 'effect')}
        direct = set(req.get('direct_product_refs', ()))
        if not direct or not direct <= set(carried['claim']):
            seeded.append(req)
            continue
        seeded.append(dict(req, prior_delivery={'answer_id': answer['answer_id'], 'products': carried}))
    return seeded


def _publish_verified_results(loop, snapshot, issue, submission_trace, *, retain_from=None, require_product=False):
    from .deliveries import formal_product_owners
    service = PublicationService(snapshot, model_view_issue=issue)
    sections = []
    admissions = loop._publication_runtime.admissions
    selected = {}
    if retain_from is not None:
        host = snapshot.as_dict()
        available = _product_maps(host['claims'], host['artifacts'], host['effects'])
        admissions = deepcopy(admissions)
        retained_refs = {}
        for trace in accepted_render_rows(retain_from, available, visible=True):
            retained_refs.setdefault((trace['kind'], trace['ref']), set()).update(trace['requirement_ids'])
        for key, candidates in admissions.items():
            for rid, roles in candidates.items():
                if rid not in retained_refs.get(key, ()):
                    roles.discard('default')
        selected = {key: [rid for rid, roles in admissions.get(key, {}).items()
                          if rid in previous and {'candidate', 'selected', 'declared'} <= roles]
                    for key, previous in retained_refs.items()}
        sections = [{'requirement_ids': rids, 'parts': [{'kind': kind, 'ref': ref}]}
                    for (kind, ref), rids in selected.items() if rids]
    owners = formal_product_owners(admissions, selected=selected)
    draft = PreparedDraft(encode({'schema': SCHEMA, 'sections': sections,
        'submission_trace': submission_trace}), snapshot.digest, snapshot=snapshot,
        product_admissions=admissions, product_owners=owners)
    retained = service.publish(draft).as_dict()
    if require_product and not any(_published_product_refs(retained).values()):
        raise ContractError('publication_snapshot', '本轮没有独立有效产品可保留。')
    if retain_from is not None:
        previous = _published_product_refs(retain_from)
        current = _published_product_refs(retained)
        if not any(set(previous[kind]) & set(current[kind]) for kind in previous):
            raise ContractError('publication_snapshot', '提交前原交付已失效，没有独立有效产品可保留。')
    loop._publication_service = service
    loop._accepted_answer = retained
    return retained


def retain_verified_results(loop, reason, *, frame=None):
    """Close with verified local products after a failed controlled action."""
    try:
        if frame is not None:
            frame.validate(loop)
        snapshot = snapshot_for_turn(loop)
        if frame is not None:
            pinned = strict_loads(frame.products_json)
            for kind, key in [('claim', 'claims'), ('artifact', 'artifacts'), ('effect', 'effects')]:
                if any(pinned.get(kind, {}).get(row['id']) != row for row in snapshot.as_dict().get(key, [])):
                    return None
        if not any(r.get('direct_product_refs') or r.get('effect_ids') or r.get('product_effect_ids')
                   or frame is not None and r.get('claim_ids')
                   for r in snapshot.as_dict()['requirements']
                   if not r['withdrawn'] and not r.get('inherited_answer')):
            return None
        retained = _publish_verified_results(loop, snapshot,
            {'code': 'tool_contract_changed' if frame is not None else 'execution_authorization_unclosed', 'reason': reason}, {},
            require_product=frame is not None)
        message = {'role': 'assistant', 'content': retained['body']}
        if commit(loop, message, retained['body']) is not None:
            return None
        loop._close_ledger_for_published_turn()
        return loop._accepted_answer['body']
    except (ValueError, OSError, TypeError, KeyError):
        return None


def _verify_publication_origins(loop, host, messages, read_sources):
    from data_agent.agent.hypotheses import candidate_evidence_snapshot
    from data_agent.session.public_messages import read_accepted_reply

    state = loop.context.analysis_state
    references = {row['answer_id']: row['answer_ref'] for row in read_sources}
    for req in host['requirements']:
        inherited = req.get('inherited_answer', {}).get('answer_ref')
        if inherited:
            if references.setdefault(inherited['answer_id'], inherited) not in (None, inherited):
                raise ContractError('publication_origin', '终局的原接受答案身份冲突。')
            references[inherited['answer_id']] = inherited
        for key in ('prior_delivery', 'answer_baseline'):
            if aid := req.get(key, {}).get('answer_id'):
                references.setdefault(aid, None)
    for aid, expected in references.items():
        refs = [ref for ref in state.accepted_answers if ref['answer_id'] == aid]
        owners = [message for _, message in messages if message.get('answer_ref', {}).get('answer_id') == aid
                  and not (message.get('inherited_from') or message.get('publication_rejected')
                           or message.get('execution_internal'))]
        if len(refs) != 1 or len(owners) != 1 or owners[0]['answer_ref'] != refs[0] or expected not in (None, refs[0]):
            raise ContractError('publication_origin', '终局生成后原接受答案登记或规范回复已变化。')
        read_accepted_reply(owners[0], loop.session_id)

    for part in host.get('hypotheses', []):
        source = part['source_artifact']
        refs = [ref for ref in state.hypothesis_sets if ref.get('id') == source['id'] and ref.get('sha256') == source['sha256']]
        if len(refs) != 1 or candidate_evidence_snapshot(state, part) != part.get('evidence_snapshot'):
            raise ContractError('publication_hypothesis', '终局生成后假设原件或当前证据已变化。')
        resolve_artifact(session_id=loop.session_id, artifact_id=source['id'], path=source['path'],
                         kind=source['type'], description=source['description'], expected_sha256=source['sha256'])


def _verify_publication_products(loop, host, read, *, require_seals=False):
    from data_agent.agent.artifact_refs import begin_collect_read_proof
    from data_agent.session.history import list_artifacts
    from .facts import load_filter_historical_basis
    from .native import resolve_operation_effect
    from .products import verify_product_seal

    state = loop.context.analysis_state
    current = [r for r in state.tool_receipts if r.get('id') in read.receipt_digests]
    if (len(current) != len(read.receipt_digests)
            or {r['id']: digest(encode(r)) for r in current} != read.receipt_digests):
        raise ContractError('publication_receipt', '终局生成后原回执的参数、来源或归属已变化。')
    sealed = {r['id'] for r in current if r.get('product_ref') and verify_product_seal(loop.context, r)}
    if require_seals and any(proof['receipt_id'] not in sealed
            for claim in host['claims'] for proof in claim['basis_refs']
            if proof['receipt_id'] != claim.get('target', {}).get('source_scope', {}).get('producer_receipt_id')):
        return False
    _verify_answer_sources(loop, host)
    claims = host['claims']
    historical = _filter_historical_producer_receipts(claims, _snapshot_use_views(host))
    bindings, tools = {}, {}
    for claim in claims:
        for proof in claim['basis_refs']:
            rid = proof['receipt_id']
            if rid not in bindings:
                _, receipt, _, bindings[rid] = (load_filter_historical_basis(historical[rid], rid) if rid in historical
                                                else load_receipt_result(session_id=loop.session_id, receipt_id=rid))
                tools[rid] = receipt['tool_name']
            if tools[rid] != proof['tool_name'] or any(bindings[rid].get(key) != proof.get(key) for key in (
                    'result_sha256', 'data_identities', 'catalog_binding', 'file_binding', 'skills_binding', 'mcp_binding')):
                raise ContractError('publication_receipt', '终局生成后原结果已变化。')
        if source := claim.get('derivation', {}).get('source_artifact'):
            if sum(r.get('id') == source['id'] and r.get('sha256') == source['sha256']
                   for r in state.hypothesis_sets) != 1:
                raise ContractError('publication_hypothesis', '终局生成后注册假设来源已变化。')
            resolve_artifact(session_id=loop.session_id, artifact_id=source['id'], path=source['path'],
                             kind=source['type'], description=source['description'], expected_sha256=source['sha256'])
    for effect in host.get('effects', []):
        if resolve_operation_effect(session_id=loop.session_id, receipt_id=effect['receipt_id']) != effect:
            raise ContractError('publication_effect', '终局生成后操作对象、参数或权限已变化。')
    manifest = {}
    if host['artifacts']:
        for row in list_artifacts(loop.session_id):
            if row.get('source') != 'publication':
                manifest.setdefault(row['id'], []).append(row)
    for artifact in host['artifacts']:
        frozen = {k: v for k, v in artifact.items() if k != 'target'}
        records = manifest.get(artifact['id'], ())
        if len(records) != 1 or _registered_artifact(loop.session_id, records[0]) != frozen:
            raise ContractError('publication_artifact', '终局生成后原产物登记已变化。')
        if target := artifact.get('target'):
            _, receipt, result, binding = load_receipt_result(session_id=loop.session_id, receipt_id=target['receipt_id'])
            if (receipt['tool_name'] != target['tool'] or receipt.get('arguments', {}) != target['parameters']
                    or binding['data_identities'] != target['data_identities']
                    or result.get('artifact_path') != records[0]['path']
                    or any(target.get(k) != v for k, v in _chart_completion_binding(loop.session_id, receipt, result, binding).items())):
                raise ContractError('publication_artifact', '终局生成后原产物的工具、参数、范围或路径已变化。')
    proof = begin_collect_read_proof(state, loop.session_id)
    try:
        if next(_product_trust_gaps(state, read.rows, read_proof=proof), None) or not proof.finish():
            raise ContractError('source_trust_changed', '终局生成后当前来源证明无法复核。')
    finally:
        proof.close()
    return True


def _commit(loop,assistant_msg,final_text):
    from data_agent.session.history import commit_accepted_answer
    answer=getattr(loop,"_accepted_answer",None)
    if not answer or answer["body"]!=final_text:
        return "终局没有同一接受答案身份，未发布。"
    try:
        previous=[m for m in loop.messages if m.get("answer_id")==answer["answer_id"]]
        if previous:
            if len(previous)!=1 or read_answer(loop.session_id,previous[0]["answer_ref"])["body"]!=final_text:
                raise ContractError("answer_replay", "答案重复提交身份冲突。")
            return None
        snapshot=loop._publication_service.snapshot
        host = snapshot.as_dict()
        current=load_canonical_history(loop.session_id)
        read = loop._publication_runtime
        if read.snapshot.digest != snapshot.digest:
            raise ContractError('publication_snapshot', '终局没有同一原发布快照。')
        if (read.history.sha256 != current.sha256 or current.revision != host["history_revision"]
                or loop.context.analysis_state.requirement_revision != host["requirement_revision"]):
            raise ContractError("publication_revision","终局生成后规范历史或需求已变化。")
        plan = loop.context.analysis_state.analysis_plan or {}
        if plan.get('id', '') != host['plan_id'] or plan.get('plan_sha256') != read.plan_sha:
            raise ContractError('publication_plan', '终局生成后原计划身份已变化。')
        if current_confirmation_refs(loop, current_request=True) != host['confirmation_refs']:
            raise ContractError('publication_confirmation', '终局生成后确认身份已变化。')
        _verify_publication_origins(loop, host, read.messages, read.read_sources)
        try:
            _verify_publication_products(loop, host, read)
        except (ValueError, OSError, KeyError, TypeError):
            fresh = snapshot_for_turn(loop, _save=False)
            answer = _retain_unchanged_deliveries(loop, snapshot, fresh, answer)
            snapshot, host = fresh, fresh.as_dict()
            read = loop._publication_runtime
            _verify_publication_origins(loop, host, read.messages, read.read_sources)
            _verify_publication_products(loop, host, read)
            assistant_msg['content'] = answer['body']
        if host["mode"]=="consultation" and not host["uses_result_context"]:
            assistant_msg["context_kind"]="knowledge"
        metadata = loop._build_session_meta()
        interrupted = getattr(loop, '_interrupt_event', None)
        if interrupted is not None and interrupted.is_set():
            return '本轮已停止。'
        committed=commit_accepted_answer(loop.session_id,loop.messages,assistant_msg,loop.context.analysis_state,answer,current,metadata)
        loop.messages[:]=committed
        loop._last_jsonl_idx=len(loop.messages)
        return None
    except Exception as exc:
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
    _revalidate_filter_scopes(answer['source_snapshot']['claims'], _snapshot_use_views(answer['source_snapshot']),
                              loop=loop, snapshot=answer['source_snapshot'])
    state=loop.context.analysis_state;plan=state.analysis_plan or {}
    current={r["id"] for r in answer["source_snapshot"]["requirements"] if not r["withdrawn"]}
    from .turns import current_request_message
    request_id = current_request_message(loop.session_id, loop.messages).get('request_id')
    for req in state.answer_requirements:
        if req["id"] not in current or req.get("lifecycle_status")!="active":continue
        pending={d['id']:(d,None) for d in req.get('necessary_deliveries',[])}
        # Native deferred calls are execution proposals of this exact original
        # request. They schedule an actual effect after persistence, without
        # manufacturing a new necessary delivery or accepting a producer flag
        # as proof that an export already happened.
        from .facts import load_receipt_result
        for registered in list(state.tool_receipts):
            if (registered.get('tool_name')!='export_conversation'
                    or req.get('source_message_ref')!=request_id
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
                    pending[d['id']]=(d,receipt)
        for delivery,accepted in pending.values():
            op=delivery.get("scope",{}).get("operation",{})
            if delivery["kind"]!="operation" or op.get("action")!="export_conversation" or op.get("arguments",{}).get("reply_target")!="current_answer":continue
            steps=[step for step in plan.get("method_plan",[]) if req["id"] in step.get("requirement_ids",[]) and any(d.get("id")==delivery["id"] for d in step.get("required_deliveries",[]))]
            if accepted is None and len(steps)!=1:continue
            args=operation_spec("export_conversation",op["arguments"])["arguments"]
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
            # Both branches below overwrite plan/step identity. This rare path
            # keeps the original reader fallback, never a captured active hint.
            binding.pop("plan_artifact_locator", None)
            if accepted is not None:
                for key in ('plan_id','plan_sha256','step_id','task_id','task_plan_id','execution_deliveries','method','method_parameters','input_data_identities'):
                    if key in accepted:binding[key]=deepcopy(accepted[key])
            else:
                binding.update(plan_id=plan["id"],plan_sha256=plan["plan_sha256"],step_id=steps[0]["step_id"])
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


def current_confirmation_refs(loop, *, records=None, current_request=False):
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.agent.confirmation.runtime import confirmation_reference, confirmation_ids_for_request
    loaded = _read_confirmation_records(loop) if records is None else records
    if loaded.integrity_status!="ok": return []
    eligible = confirmation_ids_for_request(loop.context.analysis_state, loop.messages,
                                            loaded.records) if current_request else None
    return [confirmation_reference(r)
        for r in loaded.records.values() if (eligible is None or r.confirmation_id in eligible) and r.status in {ConfirmationStatus.RESOLVED,ConfirmationStatus.SKIPPED,ConfirmationStatus.CANCELLED} and r.response_id]


def resumed_answer(loop,confirmation_id):
    """Resolved replay cannot execute another continuation or reinterpret a choice."""
    from data_agent.session.history import load_canonical_history, request_message_owners
    from data_agent.session.public_messages import _expanded_public_history, read_accepted_reply

    records = _read_confirmation_records(loop)
    record = records.records.get(confirmation_id)
    if record is None:
        return None
    current = {r['confirmation_id']: r for r in current_confirmation_refs(loop, records=records)}
    messages = _expanded_public_history(list(load_canonical_history(loop.session_id).messages), loop.session_id)
    registered = {ref['answer_id']: ref for ref in loop.context.analysis_state.accepted_answers}
    turn_id = record.continuation_context.get('turn_id')
    request_id = record.continuation_context.get('request_id')
    for source, owner in reversed(list(request_message_owners(messages))):
        ref = owner.get('answer_ref')
        if (request_id and source != request_id or not ref or registered.get(ref['answer_id']) != ref
                or owner.get('publication_rejected') or owner.get('inherited_from')):
            continue
        answer = read_accepted_reply(owner, loop.session_id)
        if turn_id and answer['turn_id'] != turn_id:
            continue
        saved = [r for r in answer['source_snapshot'].get('confirmation_refs', ()) if r['confirmation_id'] == confirmation_id]
        if not saved:
            continue
        if saved != [current.get(confirmation_id)] or not owner.get('reply_id') or sum(
                message.get('answer_ref') == ref for message in messages) != 1:
            raise ContractError('confirmation_replay', '恢复确认或原接受答案的回复身份不可唯一核定。')
        try:
            _verify_answer_sources(loop, answer['source_snapshot'], filter_diagnostics=True)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            raise ContractError('confirmation_replay', '恢复后原答案的实际来源证明无法重新核定。') from exc
        return {'body': answer['body'], 'reply_id': owner['reply_id']}
    return None

# The post-commit effect uses the original captured permission owner.
del _require_execution_permission



def _revalidate_filter_scopes(claims, current_use_views=(), *, loop=None, snapshot=None):
    """Fresh bounded proof checks within this one original output fence."""
    from .native import revalidate_filter_source_scope
    seen=set()
    from .contracts import retained_use_claims
    for claim in [*claims, *retained_use_claims(claims, current_use_views)]:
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
    identities={n:i for basis in claim['basis_refs'] for n,i in basis['data_identities'].items()}
    selected=filter_claim_current_identities(claim)
    if selected is None:return identities
    proof=claim['target']['source_scope']
    if selected=={proof['child_dataset']:proof['child_data_identity']}:
        # Only the newly attached filter-condition basis is historical for a
        # genuine child-self fact. All earlier/current basis dependencies stay.
        identities={n:i for basis in claim['basis_refs'] if basis['receipt_id']!=proof['producer_receipt_id']
                    for n,i in basis['data_identities'].items()}
    identities.update(selected)
    return identities


def _snapshot_use_views(snapshot):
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
        views = snapshot['current_use_views']
        retained_use_claims(snapshot['claims'], views)
        return views
    from .native import validate_filter_source_scope, filter_claim_current_identities
    parent_proofs, child_proofs = set(), []
    for claim in snapshot['claims']:
        proof = validate_filter_source_scope(claim)
        if proof is None:
            continue
        current = filter_claim_current_identities(claim)
        key = encode(proof)
        if current == {proof['source_dataset']: proof['source_data_identity'],
                       proof['child_dataset']: proof['child_data_identity']}:
            parent_proofs.add(key)
        else:
            child_proofs.append(key)
    if any(key not in parent_proofs for key in child_proofs):
        raise ContractError('legacy_current_use_unproved',
            '旧接受答案缺少必要用途证明，且现有完整父窗口门不能覆盖其子表来源；不能授予当前复用。')
    return ()


def _snapshot_current_identities(snapshot):
    """Keep full saved source identities; project only this current-use gate."""
    from .contracts import retained_use_claims
    claims = [*snapshot['claims'], *retained_use_claims(snapshot['claims'], _snapshot_use_views(snapshot))]
    current = {}
    for claim in claims:
        for name, identity in _claim_current_identities(claim).items():
            if name in current and current[name] != identity:
                raise ContractError('current_use_identity', '同名必要当前来源身份冲突。')
            current[name] = identity
    for product in [*snapshot.get('artifacts',[]),*snapshot.get('effects',[])]:
        current.update(product.get('target',product).get('data_identities',{}))
    historical=set()
    from .native import filter_claim_current_identities
    for claim in claims:
        proof=claim.get('target',{}).get('source_scope')
        if proof and filter_claim_current_identities(claim)=={proof['child_dataset']:proof['child_data_identity']}:
            historical.add(proof['source_dataset'])
    # Unknown and all old non-filter identities retain their original guard.
    return {name:identity for name,identity in snapshot['data_identities'].items()
            if name not in historical or name in current}


def _filter_historical_producer_receipts(claims, current_use_views=()):
    """Only the added producer basis with no other current consumer qualifies."""
    from .native import filter_claim_current_identities
    historical={};current=set()
    from .contracts import retained_use_claims
    for claim in [*claims, *retained_use_claims(claims, current_use_views)]:
        proof=claim.get('target',{}).get('source_scope')
        selected=filter_claim_current_identities(claim)
        producer=(proof['producer_receipt_id'] if proof and selected=={
            proof['child_dataset']:proof['child_data_identity']} else None)
        for basis in claim['basis_refs']:
            if basis['receipt_id']==producer:historical.setdefault(producer,claim)
            else:current.add(basis['receipt_id'])
    return {rid:claim for rid,claim in historical.items() if rid not in current}
