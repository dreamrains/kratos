"""Workbench projection of exact accepted answers and explicit gaps."""
from data_agent.agent.publication.runtime import read_answer, _claim_current_identities
from data_agent.agent.publication.contracts import accepted_render_rows
from data_agent.agent.publication.renderer import claim_text, STATUS_LABELS


_METADATA_BINDINGS = {
    'list_data': 'catalog_binding', 'read_file': 'file_binding', 'list_files': 'file_binding',
    'list_skills': 'skills_binding', 'list_mcp_servers': 'mcp_binding',
}


def _basis_text(claim):
    """Project the original accepted result without exposing its JSON payload."""
    value = claim["value"]
    if value is None or isinstance(value, (int, float, bool)) or claim.get("unit") == "hypothesis_status":
        return claim_text(claim)
    dataset = claim["scope"]["dataset"]
    return claim["label"] + ("（来源：" + dataset + "；完整结果见原回答）" if dataset else "（完整结果见原回答）")


def _reviewed_guidance(answer, requirement, current_claim_ids, sources_current, role_action_current=None):
    """Read typed, reviewed original spans; never infer actions from prose."""
    result = []
    if not sources_current:
        return result
    for trace in accepted_render_rows(answer, {'text'}, visible=True):
        value = trace.get("rendered_text")
        start, end = trace.get("start"), trace.get("end")
        refs = trace.get("claim_refs")
        if (trace.get("semantic_reviewed") is not True
                or trace.get("purpose") not in {"limitation", "conditional_action"}
                or requirement["id"] not in trace.get("requirement_ids", [])
                or not isinstance(value, str) or not value
                or type(start) is not int or type(end) is not int or not 0 <= start < end <= len(answer["body"])
                or answer["body"][start:end] != value
                or not isinstance(refs, list) or not set(refs).issubset(current_claim_ids)):
            continue
        if (trace.get('purpose') == 'conditional_action' and role_action_current is not None
                and not role_action_current(trace)):
            continue
        result.append({"answer_id": answer["answer_id"], "snapshot_digest": answer["snapshot_digest"],
                       "requirement_id": requirement["id"], "source_turn": requirement["source_turn"],
                       "part_id": trace["part_id"], "purpose": trace["purpose"], "claim_refs": refs,
                       "start": start, "end": end, "text": value})
    return result


def workbench_answer_scope(answer, receipt_owners):
    """The saved answer's membership, used only to avoid opening redundant originals."""
    claims = list(accepted_render_rows(answer, {'claim'}))
    outcomes = {row['requirement_id']: row['status'] for row in answer['requirement_outcomes']}
    host = answer['source_snapshot']
    completed = {req['id'] for req in host['requirements']
                 if req.get('request_root') and outcomes.get(req['id']) == 'answered'}
    return {
        'visible': [row['ref'] for row in claims if row.get('rendered_text')]
                   + [row['ref'] for row in answer['render_trace'] if row.get('kind') == 'hypothesis'],
        'claims': [row['ref'] for row in claims],
        'pending': [rid for rid, status in outcomes.items() if status not in {'answered', 'withdrawn'}],
        'closed': [rid for rid, status in outcomes.items() if status in {'answered', 'withdrawn'}],
        'receipts': sorted({proof['receipt_id'] for claim in host['claims'] for proof in claim['basis_refs']
                            if receipt_owners.get(proof['receipt_id']) in completed}),
    }


def build_workbench_view(state, *, current_request=None):
    conclusions, pending, seen, bases = [], [], set(), {}
    if state is None:
        return {"verified_conclusions": [], "verified_total": 0, "pending_findings": []}
    from data_agent.session.workspace import workspace,persisted_receipt_identity_matches
    from data_agent.agent.publication.facts import artifact_identity_matches
    from data_agent.agent.context import get_current_context
    ctx=get_current_context()
    warm = ctx is not None and ctx.session_id == state.session_id
    receipts, original_bytes, filter_scopes = {}, {}, {}
    metadata_unassessed = set()
    for receipt in state.tool_receipts:
        receipts.setdefault(receipt.get("id"), []).append(receipt)
    def original_receipt_matches(proof):
        matches = receipts.get(proof.get("receipt_id"), [])
        if len(matches) != 1:
            return False
        receipt = matches[0]
        if (receipt.get("tool_name") != proof.get("tool_name")
                or receipt.get("structured_result_sha256") != proof.get("result_sha256")
                or receipt.get("data_identities") != proof.get("data_identities")):
            return False
        rid = receipt["id"]
        binding = _METADATA_BINDINGS.get(receipt['tool_name'])
        keys = set(_METADATA_BINDINGS.values())
        if any(proof.get(key) != receipt.get(key) or key != binding and receipt.get(key) is not None for key in keys):
            return False
        if rid not in original_bytes:
            if binding is None:
                detail = receipt.get('detail_ref') or {}
                original_bytes[rid] = artifact_identity_matches(state.session_id,
                    {'session_id': state.session_id, 'path': detail.get('path', ''), 'sha256': detail.get('sha256', '')})
            else:
                try:
                    if warm:
                        from data_agent.agent.publication.facts import load_receipt_result
                        _, actual, _, _ = load_receipt_result(session_id=state.session_id, receipt_id=rid)
                        original_bytes[rid] = actual == receipt
                    else:
                        from data_agent.agent.publication.products import read_products
                        products, _ = read_products(state, receipt)
                        original_bytes[rid] = [p for c in products for p in c['basis_refs']]
                except (ValueError, OSError, KeyError, TypeError) as exc:
                    if getattr(exc, 'code', '') == 'product_currentness_unknown':
                        metadata_unassessed.add(rid)
                    original_bytes[rid] = False
        checked = original_bytes[rid]
        return checked if isinstance(checked, bool) else proof in checked
    def unknown_metadata(proofs):
        return any(p.get("receipt_id") in metadata_unassessed for p in proofs)
    def identities_current(identities):
        return all(workspace._receipt_identity_matches(n, i) if warm
                   else persisted_receipt_identity_matches(state.session_id, n, i) for n, i in identities.items())
    from data_agent.agent.publication.deliveries import catalogue, matches_withdrawn_scope
    from data_agent.agent.publication.requirements import business_receipt_current
    live = {r['id']: r for r in state.answer_requirements if r.get('lifecycle_status') == 'active'}

    def current_product_trace(claim, traces, requirements):
        """Keep the accepted ownership, subject to current source and withdrawal checks."""
        original_receipts = [receipts[p['receipt_id']][0] for p in claim['basis_refs']]
        for trace in reversed(traces):
            for rid in trace['requirement_ids']:
                if rid not in live:
                    continue
                original = requirements[rid]
                owner_id = original.get('business_context', {}).get('owner_id')
                if not original.get('request_root'):
                    owner_id = live[rid].get('business_requirement_id', owner_id)
                continuation = original.get('business_continuation', {}).get('owner_id')
                owners = [bid for bid in (owner_id, continuation) if bid]
                if not owners:
                    if all(business_receipt_current(state, receipt) for receipt in original_receipts):
                        return trace
                    continue
                for bid in owners:
                    owner = live.get(bid)
                    if (owner and all(business_receipt_current(state, receipt, business_id=bid)
                                      for receipt in original_receipts)
                            and not any(matches_withdrawn_scope(owner, row, include_request_withdrawals=True, declared=True)
                                        for row in catalogue([claim], state=state))):
                        return trace
        return None
    receipt_owners = {rid: rows[-1].get('request_requirement_id') for rid, rows in receipts.items()}
    history = [ref for ref in state.accepted_answers if ref.get('workbench_scope') != 'none']
    scopes, historical = [], {}
    for reference in history:
        sha = reference.get('sha256')
        scope = state.workbench_answers.get(sha)
        keys = ('visible', 'claims', 'pending', 'closed', 'receipts')
        if not isinstance(scope, dict) or not all(isinstance(scope.get(k), list)
                and all(isinstance(value, str) for value in scope[k]) for k in keys):
            # Old answers have no membership saved by the commit. Read exactly
            # those originals without writing to the legacy session.
            try:
                historical[sha] = read_answer(state.session_id, reference)
                scope = workbench_answer_scope(historical[sha], receipt_owners)
            except (ValueError, OSError, KeyError, TypeError):
                historical[sha], scope = None, None
        scopes.append(scope)
    relevant_gaps = {rid for scope in scopes if scope for rid in scope['pending']}
    accepted_claims, completed_receipts = set(), set()
    for reference, scope in reversed(list(zip(history, scopes))):
        if scope and (set(scope['visible'] + scope['pending']) <= seen
                and relevant_gaps.intersection(scope['closed']) <= seen
                and set(scope['claims']) <= accepted_claims and set(scope['receipts']) <= completed_receipts):
            continue
        try:
            sha = reference.get('sha256')
            answer = historical[sha] if sha in historical else read_answer(state.session_id, reference)
            if answer is None:
                raise ValueError('Current or historical answer original is unavailable')
            verified_scope = workbench_answer_scope(answer, receipt_owners)
            accepted_claims.update(verified_scope['claims'])
            completed_receipts.update(verified_scope['receipts'])
            host = answer["source_snapshot"]
            claims = {claim['id']: claim for claim in host['claims']}
            claim_order = {cid: index for index, cid in enumerate(claims)}
            accepted = {}
            for trace in accepted_render_rows(answer, {'claim'}, visible=True):
                accepted.setdefault(trace['ref'], []).append(trace)
            original_requirements = {r['id']: r for r in host['requirements']}
            from data_agent.agent.hypotheses import candidate_evidence_snapshot
            reviewed = {t['ref']: t for t in answer['render_trace'] if t.get('kind') == 'hypothesis'}
            for part in host.get('hypotheses', []):
                hid = part['hypothesis_id']
                if hid in seen or hid not in reviewed:
                    continue
                seen.add(hid)
                trace = reviewed[hid]
                business = live.get(part['business_requirement_id'], {})
                source = part['source_data_identity']
                current = bool(business and business.get('source_data_identities', {}).get(part['dataset']) == source
                    and identities_current({part['dataset']: source}) and artifact_identity_matches(state.session_id, part['source_artifact']))
                fresh_snapshot = candidate_evidence_snapshot(state, part)
                fresh = fresh_snapshot == part.get('evidence_snapshot')
                execution_issue = next((row['execution_scope'].get('reason', '')
                    for row in fresh_snapshot if row.get('execution_scope', {}).get('state') == 'unassessed'), '')
                semantic_accepted = trace.get('disposition') == 'accepted' and trace.get('semantic_reviewed') is True
                refs = claims.keys() & trace.get('evidence_refs', [])
                support = [claims[cid] for cid in sorted(refs, key=claim_order.__getitem__)]
                current = current and all(all(original_receipt_matches(p) for p in c['basis_refs']) for c in support)
                metadata_unknown = any(unknown_metadata(c['basis_refs']) for c in support)
                reviewed_current = current and fresh and semantic_accepted
                if reviewed_current and trace['relation'] in {'supported', 'refuted'}:
                    conclusions.append({'id': hid, 'claim': part['text'], 'summary': trace['rendered_text'],
                        'confidence': 'semantic_reviewed', 'relation': trace['relation'], 'dataset': part['dataset'],
                        'answer_id': answer['answer_id']})
                else:
                    pending.append({'id': hid, 'claim': part['text'],
                        'status': 'unassessed' if metadata_unknown else 'stale' if not current else 'evidence_insufficient' if reviewed_current else 'unassessed',
                        'status_label': ('元数据当前性未核实' if metadata_unknown else '失效历史候选关系' if not current else
                            ('候选关系有争议' if trace['relation']=='contested' else '证据不足') if reviewed_current else '候选关系待审核'),
                        'basis': trace.get('rendered_text', ''),
                        'gap': '缺少同会话实际元数据运行所有者；原关系仅作历史' if metadata_unknown else trace['rendered_text'] if reviewed_current else '来源/业务已变化' if not current else execution_issue or '测量快照变化或原关系未审核',
                        'relation': trace.get('relation'), 'answer_id': answer['answer_id'], 'next_step': ''})
            for cid in sorted(accepted.keys() & claims.keys(), key=claim_order.__getitem__):
                if cid in seen:
                    continue
                claim = claims[cid]
                seen.add(cid)
                sources = _claim_current_identities(claim)
                current = identities_current(sources)
                current = current and all(original_receipt_matches(p) for p in claim["basis_refs"])
                source=claim.get("derivation",{}).get("source_artifact")
                if source: current=current and artifact_identity_matches(state.session_id,source)
                filter_scope=claim.get('target',{}).get('source_scope')
                if current and filter_scope:
                    from data_agent.agent.publication.contracts import encode
                    key=encode([filter_scope,claim['target'].get('dataset'),claim['target'].get('subject_data_identities'),
                                claim['target'].get('business_product',{}).get('parameters'),claim.get('scope')])
                    if key not in filter_scopes:
                        try:
                            from data_agent.agent.publication.native import revalidate_filter_source_scope
                            revalidate_filter_source_scope(claim)
                            filter_scopes[key]=True
                        except (ValueError,OSError,KeyError,TypeError):
                            filter_scopes[key]=False
                    current=current and filter_scopes[key]
                if not current:
                    metadata_unknown = unknown_metadata(claim["basis_refs"])
                    pending.append({"id": claim["id"], "claim": claim["label"], "status": "unassessed" if metadata_unknown else "stale", "status_label": "元数据当前性未核实" if metadata_unknown else "失效历史结果（当前源身份无法核实）", "basis": "历史已接受结果：" + _basis_text(claim), "gap": "缺少同会话实际元数据运行所有者；原目录仅作历史，不授当前结论" if metadata_unknown else "数据版本、授权范围、目录快照、原回执或原假设产物身份已变化/无法核实", "next_step": "在实际会话中核对当前元数据范围" if metadata_unknown else "在当前数据范围重新计算"})
                    continue
                trace = current_product_trace(claim, accepted[cid], original_requirements)
                if trace is None:
                    pending.append({'id':claim['id'],'claim':claim['label'],'status':'stale',
                        'status_label':'历史交付（已退出当前业务范围）','basis':'原已接受结果：'+_basis_text(claim),
                        'gap':'原业务义务已换源、撤回或等待新源派生重建；原结果保留审计，不作为当前业务结论。','next_step':''})
                    continue
                bases[claim["id"]] = _basis_text(claim)
                conclusions.append({"id": claim["id"], "claim": claim["label"],
                    "summary": trace['rendered_text'], "confidence": "host_verified",
                    "dataset": claim["scope"]["dataset"], "answer_id": reference["answer_id"]})
            for outcome in answer["requirement_outcomes"]:
                rid = outcome["requirement_id"]
                if rid in seen:
                    continue
                seen.add(rid)
                if outcome["status"] not in {"answered", "withdrawn"}:
                    req = original_requirements[rid]
                    context_ids = set(req["claim_ids"] + req.get("context_claim_ids", []))
                    scoped_sources = {n: i for cid in sorted(context_ids & claims.keys(), key=claim_order.__getitem__)
                                      for n, i in _claim_current_identities(claims[cid]).items()}
                    from data_agent.agent.publication.native import hypothesis_role_action_current
                    guidance = _reviewed_guidance(answer, req, set(accepted) & set(bases),
                        identities_current(scoped_sources or host["data_identities"]),
                        role_action_current=lambda trace: hypothesis_role_action_current(state,answer,req,trace))
                    # Only this requirement's accepted deliveries and explicitly
                    # cited, reviewed evidence belong in its visible basis.
                    basis_ids = list(dict.fromkeys(req.get("claim_ids", []) + [cid for g in guidance for cid in g["claim_refs"]]))
                    basis = "；".join(bases[cid] for cid in basis_ids if cid in accepted and cid in bases)
                    if not basis:
                        basis = "该需求尚无已核且已接受的结果；具体证据缺口见下方。"
                    explanations = [g["text"] for g in guidance if g["purpose"] == "limitation"]
                    actions = [g["text"] for g in guidance if g["purpose"] == "conditional_action"]
                    pending.append({"id": rid, "claim": req["text"], "status": outcome["status"],
                        "status_label": STATUS_LABELS.get(outcome["status"],outcome["status"]), "basis": basis,
                        "gap": outcome["reason"], "gap_explanation": "\n".join(explanations),
                        "next_step": "\n".join(actions) if actions else "该原接受答案没有可核的同需求已审条件性建议。",
                        "next_step_status": "reviewed" if actions else "unassessed", "guidance_refs": guidance})
        except (ValueError, OSError, KeyError, TypeError):
            pending.append({"id": reference.get("answer_id", ""), "claim": "接受答案来源不可核实", "status": "unassessed", "status_label": "未核实", "basis": "", "gap": "原答案身份或产物不完整", "next_step": "保留历史正文，重新计算当前需求"})
    # Before publication, real registered candidates remain visible as unassessed.
    import hashlib, json
    from pathlib import Path
    from data_agent.config import get_config
    own = (get_config().sessions_resolved / state.session_id).resolve()
    for reference in state.hypothesis_sets:
        try:
            path = Path(reference['artifact_path']).resolve()
            if not path.is_relative_to(own):
                continue
            raw = path.read_bytes()
            if 'sha256:' + hashlib.sha256(raw).hexdigest() != reference['sha256']:
                continue
            candidate = json.loads(raw)
            for item in candidate.get('hypotheses', []):
                if item['id'] in seen:
                    continue
                seen.add(item['id'])
                pending.append({'id': item['id'], 'claim': item.get('claim', ''), 'status': 'unassessed',
                    'status_label': '候选关系待审核', 'basis': '实际候选登记；尚无当前接受对象中的语义裁决。',
                    'gap': '未审核不等于证据不足后的未决', 'next_step': ''})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    from data_agent.agent.publication.products import current_results
    return {"current_results": current_results(state, current_request=current_request,
                accepted_claims=accepted_claims, completed_receipts=completed_receipts),
            "verified_conclusions": conclusions, "verified_total": len(conclusions), "pending_findings": pending}
