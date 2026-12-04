"""Exact accepted answers and their current source applicability.

Owns the source-side read of one exact accepted answer (identity, bytes,
applicable version, actual members, receipt) and the current-source fences.
Snapshot composition stays in runtime; this module never imports it.
"""
from copy import deepcopy
import hashlib
import json

from data_agent.config import get_config
from .contracts import ContractError, HostSnapshot, SCHEMA, digest, encode


def revoked_answer_products(answer, revoked):
    """Find affected saved product identities from their actual source versions."""
    from data_agent.session.source_revocation import identity_revoked

    snapshot = answer["source_snapshot"]
    all_products = {}
    for kind in ("claims", "artifacts", "effects", "hypotheses"):
        for product in snapshot.get(kind, ()):
            sourced = [identity for basis in product.get("basis_refs", ())
                       for identity in basis.get("data_identities", {}).values()]
            sourced.extend(product.get("data_identities", {}).values())
            sourced.extend(product.get("target", {}).get("data_identities", {}).values())
            if identity := product.get("source_data_identity"):
                sourced.append(identity)
            all_products[product.get("id") or product["hypothesis_id"]] = sourced
    denied = {ref for ref, identities in all_products.items()
              if any(identity_revoked(identity, revoked) for identity in identities)}
    restricted = bool(denied) or any(identity_revoked(identity, revoked)
                                     for identity in snapshot["data_identities"].values())
    return all_products, denied, restricted


def public_answer_access(answer, *, evidence=False):
    """Withdraw affected material while keeping the immutable original untouched."""
    from data_agent.session.source_revocation import revoked_versions

    revoked = revoked_versions(answer["session_id"])
    if evidence:
        from .answer_source import build_view
    if not revoked:
        return build_view(answer, "turn")[0] if evidence else (answer["body"], False)
    products, denied, restricted = revoked_answer_products(answer, revoked)
    if not restricted:
        return build_view(answer, "turn")[0] if evidence else (answer["body"], False)
    from .renderer import accepted_render_rows

    def references(value):
        if isinstance(value, dict):
            for item in value.values():
                yield from references(item)
        elif isinstance(value, list):
            for item in value:
                yield from references(item)
        elif isinstance(value, str) and value in products:
            yield value

    candidates, withheld = [], []
    for trace in accepted_render_rows(answer, visible=True):
        deps = set(references(trace))
        # Free prose without a complete binding may disclose a withdrawn value.
        # Keep only spans with positive evidence of independence.
        if deps and not deps & denied and all(products[ref] for ref in deps):
            candidates.append(trace)
        else:
            withheld.append((trace["start"], trace["end"]))
    kept = [trace for trace in candidates
            if all(trace["end"] <= start or trace["start"] >= end for start, end in withheld)]
    body = "此答复涉及已删除或撤销访问的数据。受影响的内容已收回。"
    offsets = {}
    for start, end in sorted({(row["start"], row["end"]) for row in kept}):
        if offsets and start < next(reversed(offsets))[1]:
            continue
        text = answer["body"][start:end]
        offsets[start, end] = (len(body) + 2, len(body) + 2 + len(text))
        body += "\n\n" + text
    if not evidence:
        return body, True
    view, _ = build_view(dict(answer, render_trace=[
        {key: value for key, value in row.items() if key != "scope_bindings"}
        for row in kept if (row["start"], row["end"]) in offsets
    ]), "turn")
    for part in view["parts"]:
        part["start"], part["end"] = offsets[part["start"], part["end"]]
    view.update(body=body, content_sha256=digest(body), source_access="restricted")
    return view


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
                ('session_id', 'turn_id', 'history_revision', 'requirement_revision')}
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


def is_answer_original(path):
    """Locate private AA storage; never grant facts or permission from an index."""
    from pathlib import Path
    sessions=get_config().sessions_resolved.resolve()
    resolved=Path(path).resolve()
    if not resolved.is_relative_to(sessions):return False
    relative=resolved.relative_to(sessions).parts
    if len(relative)<3 or relative[1].casefold()!='analyses' or resolved.suffix.lower()!='.json':return False
    # The existing commit_accepted_answer storage codec remains private even
    # when a manifest/index was lost. This is an owned storage role, not a
    # filename classifier for user uploads or independent project sources.
    if resolved.name.casefold().startswith('answer_'):return True
    sid=relative[0];own=sessions/sid
    from data_agent.agent.context import get_current_context
    current=get_current_context()
    try:
        if current is not None and current.session_id==sid:references=current.analysis_state.accepted_answers
        else:
            from data_agent.agent.analysis_state import load_analysis_state
            references=load_analysis_state(sid).accepted_answers
        if any(isinstance(ref,dict) and isinstance(ref.get('path'),str)
               and (own/ref['path']).resolve()==resolved for ref in references):return True
    except (ValueError,OSError,KeyError,TypeError):pass
    try:
        from data_agent.session.history import list_artifacts
        from data_agent.session.artifact_paths import resolve_reference
        cfg=get_config()
        return any(isinstance(row,dict) and row.get('type')=='accepted_answer' and isinstance(row.get('path'),str)
            and resolve_reference(row['path'],project=cfg.project_resolved,sessions=sessions,session_id=sid)==resolved
            for row in list_artifacts(sid))
    except (ValueError,OSError,KeyError,TypeError):return False


def _answer_read_scope(session_id, *, loop=None, frame=None):
    """Pure original decoding belongs to one existing immutable read segment.

    No permission/currentness verdict enters this object. Every call still
    resolves its actual path and reads the current bytes before any reuse.
    """
    from data_agent.agent.tool_execution import current_turn_owner
    if loop is None or frame is None:
        try:
            loop, frame = current_turn_owner()
        except ContractError:
            # Receipt sealing and exact historical verification run outside
            # the main-response binding, under the existing context read.
            from data_agent.agent.context import get_current_context
            context = get_current_context()
            if context is None or context.session_id != session_id:
                return None
            read = getattr(context, 'publication_read', None)
            return read.answer_reads if read is not None else None
    read = getattr(loop, '_publication_runtime', None)
    if (loop.session_id == frame.session_id == session_id and read is not None
            and read.history.sha256 == frame.history_digest):
        return read.answer_reads
    return None


def read_answer(session_id,reference, *, reads=None, sessions_root=None):
    sessions = (get_config().sessions_resolved if sessions_root is None else sessions_root).resolve()
    root = (sessions / session_id).resolve()
    if root.parent != sessions or root.name != session_id:
        raise ContractError("answer_path", "接受答案所属会话越界。")
    path=(root/reference["path"]).resolve()
    if not path.is_relative_to(root/"analyses") or path.suffix!=".json":
        raise ContractError("answer_path","接受答案引用越界。")
    if reads is None:
        reads = _answer_read_scope(session_id)
    raw = path.read_bytes()
    key = (str(root), str(path), session_id, encode(reference))
    originals = reads.setdefault('originals', {}) if reads is not None else {}
    prior = originals.get(key)
    if prior is not None and prior[0] == raw:
        return prior[1]  # Byte equality after real path/read; never SHA-only.
    answer = _parse_accepted_answer(session_id, reference, raw)
    originals[key] = (raw, answer)
    return answer


def _parse_accepted_answer(session_id, reference, raw):
    if "sha256:"+hashlib.sha256(raw).hexdigest()!=reference["sha256"]:
        raise ContractError("answer_digest","接受答案产物摘要不一致。")
    answer=json.loads(raw)
    if answer["session_id"]!=session_id or answer["answer_id"]!=reference["answer_id"] or answer["schema"] != SCHEMA:
        raise ContractError("answer_identity","接受答案身份不一致。")
    if digest(answer["body"])!=answer["content_sha256"] or answer["content_sha256"]!=reference["content_sha256"]:
        raise ContractError("answer_body","接受答案正文摘要不一致。")
    return answer


def _revalidate_filter_scopes(claims, *, loop=None, snapshot=None):
    """Fresh bounded proof checks within this one original output fence."""
    from data_agent.agent.publication.source_archives import revalidate_filter_source_scope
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
    from data_agent.agent.publication.source_scope import filter_claim_current_identities
    selected = filter_claim_current_identities(claim)
    proof = claim.get('target', {}).get('source_scope')
    historical = proof['producer_receipt_id'] if selected and len(selected) == 1 else None
    # A verified child-self view excludes just its added filter basis.
    return {**{name: identity for basis in claim['basis_refs'] if basis['receipt_id'] != historical
               for name, identity in basis['data_identities'].items()}, **(selected or {})}


def _snapshot_current_claims(snapshot):
    """Read the current producer's explicit inventory of retained uses."""
    from data_agent.agent.publication.source_scope import retained_use_claims
    return [*snapshot['claims'], *retained_use_claims(snapshot['claims'], snapshot['current_use_views'])]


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


def hypothesis_fragment_current(trace, original, candidate, original_claims, current_claims, *, execution_scope):
    """Pure applicability of an exact reviewed fragment, never a new vote.

    Historical reads keep original bytes. Reuse requires the same candidate,
    source, plan and complete related measurement inventory, including newly
    arrived contrary measurements. Callers own original AA/source validation.
    """
    if (not execution_scope or execution_scope.get('state') != 'current'
            or original is None or candidate is None or trace.get('kind')!='hypothesis'
            or trace.get('disposition')!='accepted' or trace.get('semantic_reviewed') is not True
            or type(trace.get('start')) is not int or type(trace.get('end')) is not int
            or trace['start']<0 or trace['end']<=trace['start'] or trace.get('ref')!=original.get('hypothesis_id')
            or trace.get('relation') not in {'supported','refuted','contested','unresolved'}
            or trace.get('part_id')!=original.get('part_id')):
        return False
    if any(original.get(key)!=candidate.get(key) for key in (
            'text','hypothesis_id','hypothesis_set_id','business_requirement_id','dataset',
            'source_data_identity','source_artifact','claim_type','decision_rule','limitations')):
        return False
    refs = set(original.get('claim_refs', ()))
    return bool(refs) and refs==set(candidate.get('claim_refs', ())) and refs==set(trace.get('claim_refs', ())) and all(
        ref in current_claims and ref in original_claims and current_claims[ref]==original_claims[ref] for ref in refs)
