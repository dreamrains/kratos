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
            or not trace.get('rendered_text') or trace.get('ref')!=original.get('hypothesis_id')
            or trace.get('relation') not in {'supported','refuted','contested','unresolved'}
            or trace.get('part_id')!=original.get('part_id')):
        return False
    if any(original.get(key)!=candidate.get(key) for key in (
            'text','hypothesis_id','hypothesis_set_id','business_requirement_id','dataset',
            'source_data_identity','source_artifact','candidate_plan_id','claim_type','decision_rule','limitations')):
        return False
    refs = set(original.get('claim_refs', ()))
    return bool(refs) and refs==set(candidate.get('claim_refs', ())) and refs==set(trace.get('claim_refs', ())) and all(
        ref in current_claims and ref in original_claims and current_claims[ref]==original_claims[ref] for ref in refs)


def reviewed_hypothesis_deliveries(state, session_id, requirements, claims, gaps, *, rows):
    """Read actual formal relation fragments for an analysis task.

    No candidates or task annotations supply a vote. Reuse requires the exact
    registered AA, identical current candidate and original measurement proofs,
    its reviewed formal delivery and the same required contract. This runs inside
    collect_products' current source fence and never writes history.
    """
    from data_agent.agent.hypotheses import candidate_execution_scope
    from .deliveries import hypothesis_delivery_members
    current = {claim['id']: claim for claim in claims}
    candidates = {gap['semantic_part']['part_id']: dict(gap['semantic_part'],
        claim_refs=[ref for ref in gap['semantic_part']['claim_refs'] if ref in current]) for gap in gaps
                  if gap.get('semantic_part') and gap.get('public_context', {}).get('source_current') is True}
    result = {}
    for requirement in requirements:
        for delivery in requirement.get('necessary_deliveries', ()):
            if delivery['kind'] != 'hypothesis':
                continue
            proof = {'requirement_id': requirement['id'], 'kind': 'hypothesis', 'label': delivery['label'],
                'catalogue_ids': [], 'claim_ids': [], 'artifact_ids': [], 'effect_ids': [],
                'has_alternatives': False, 'gap': {'status': 'not_computed',
                    'reason': '必要假设尚无同范围、同当前测量及原一次审核后的正式交付。'}}
            result[delivery['id']] = proof
            for reference in reversed(state.accepted_answers):
                try:
                    answer = read_answer(session_id, reference)
                    source = answer['source_snapshot']
                    owners = [owner for owner in source['requirements'] if owner['id']==requirement['id']]
                    declared = any(delivery in owner.get('required_delivery_contracts', ()) for owner in owners)
                    step_contract = any(context['current_plan']['id']==(state.analysis_plan or {}).get('id')
                        and delivery in step.get('required_deliveries', ())
                        for context in source.get('hypothesis_execution_contexts', {}).values()
                        for step in context['current_plan']['steps'])
                    if not owners or not (declared or step_contract):
                        continue
                    previous = {claim['id']: claim for claim in source['claims']}
                    parts = []
                    for trace in answer['render_trace']:
                        part = next((row for row in source.get('hypotheses', ()) if row['part_id'] == trace['part_id']), None)
                        now = candidates.get(trace['part_id'])
                        if (delivery['id'] not in trace.get('delivery_ids', ())
                                or requirement['id'] not in trace['requirement_ids']
                                or not hypothesis_fragment_current(trace, part, now, previous, current,
                                    execution_scope=candidate_execution_scope(state, part,
                                        source.get('hypothesis_execution_contexts', {})) if part else None)):
                            continue
                        parts.append(part)
                    members = hypothesis_delivery_members(delivery, parts, claims, requirement.get('source_data_identities', {}), rows=rows)
                    if members:
                        proof.update(gap=None, claim_ids=list(dict.fromkeys(ref for _, refs in members for ref in refs)))
                        break
                except (ValueError, OSError, KeyError, TypeError):
                    continue
    return result
