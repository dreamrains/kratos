"""Workbench projection of exact accepted answers and explicit gaps."""
from data_agent.agent.publication.accepted_answers import read_answer, _claim_current_identities
from data_agent.agent.publication.contracts import METADATA_RECEIPT_BINDINGS
from data_agent.agent.publication.renderer import accepted_render_rows, rendered_text
from data_agent.agent.publication.renderer import STATUS_LABELS


def _basis_text(answer, traces, claim_id, *, spans=None, context_rows=None):
    """Read saved product text and its saved shared boundaries without authoring."""
    _render_spans = {} if spans is None else spans
    text = [rendered_text(answer, trace, spans=_render_spans) for trace in traces]
    from data_agent.agent.publication.answer_references import quantity_members
    from data_agent.agent.publication.answer_source import method_context_members
    members=quantity_members([binding for trace in traces for binding in
        ([trace['host_binding']] if trace.get('inline') and 'host_binding' in trace else trace.get('host_bindings',()))])
    if context_rows is None:
        context_rows={id(row):(row,None) for row in accepted_render_rows(answer,{'limitation'},visible=True,spans=_render_spans)}
    for key,(trace,scope_members) in context_rows.items():
        if 'scope_bindings' in trace:
            if scope_members is None:
                scope_members=method_context_members(answer,trace,spans=_render_spans)
                context_rows[key]=(trace,scope_members)
            if any(row['claim_id']==claim_id and row in members for row in scope_members):
                text.append(rendered_text(answer, trace, spans=_render_spans))
        elif claim_id in trace.get('limitation_scope',{}).get('claims',()) or claim_id in trace.get('scope_claims',()):
            text.append(rendered_text(answer, trace, spans=_render_spans))
    return '\n\n'.join(dict.fromkeys(text))


def _saved_status_label(answer, requirement_id, status):
    _render_spans = {}
    for trace in accepted_render_rows(answer, {'constraint'}, spans=_render_spans):
        position=trace.get('presentation_position',{})
        if (position.get('owner')=={'requirement_id':requirement_id}
                and position.get('path')==['status',status] and trace.get('owner_ranges')
                and isinstance(trace.get('presentation_text'),str)):
            return trace['presentation_text']
    return STATUS_LABELS.get(status,status)


def _reviewed_guidance(answer, requirement, current_claim_ids, requirement_current, *, execution_text_current=None, spans=None):
    """Read typed, reviewed original spans; never infer actions from prose."""
    _render_spans = {} if spans is None else spans
    result = []
    if not requirement_current:
        return result
    for trace in accepted_render_rows(answer, {'text'}, visible=True, spans=_render_spans):
        value = rendered_text(answer, trace, spans=_render_spans)
        start, end = trace.get("start"), trace.get("end")
        refs = trace.get("claim_refs")
        if (trace.get("semantic_reviewed") is not True
                or trace.get("purpose") not in {"limitation", "conditional_action"}
                or requirement["id"] not in trace.get("requirement_ids", [])
                or not isinstance(value, str) or not value
                or type(start) is not int or type(end) is not int or not 0 <= start < end <= len(answer["body"])
                or not isinstance(refs, list) or not set(refs).issubset(current_claim_ids)
                or any(execution_text_current is None or not execution_text_current(binding)
                       for binding in trace.get('host_bindings', ()) if binding['kind']=='execution_text')):
            continue
        result.append({"answer_id": answer["answer_id"], "snapshot_digest": answer["snapshot_digest"],
                       "requirement_id": requirement["id"], "source_turn": requirement["source_turn"],
                       "part_id": trace["part_id"], "purpose": trace["purpose"], "claim_refs": refs,
                       "start": start, "end": end, "text": value})
    return result


def _quantity_text_rows(answer, *, spans=None):
    """Actual accepted operand spans, without granting their parent product."""
    _render_spans = {} if spans is None else spans
    from data_agent.agent.publication.answer_references import quantity_members
    formal={row['ref'] for row in accepted_render_rows(answer,{'claim'},visible=True, spans=_render_spans)}
    result=[]
    for trace in accepted_render_rows(answer,{'text'},visible=True, spans=_render_spans):
        start,end=trace.get('start'),trace.get('end')
        if (trace.get('semantic_reviewed') is not True or type(start) is not int or type(end) is not int
                or not 0<=start<end<=len(answer['body']) or rendered_text(answer, trace, spans=_render_spans) is None):continue
        members=quantity_members(trace.get('host_bindings',()))
        for cid in dict.fromkeys(row['claim_id'] for row in members if row['claim_id'] not in formal):
            selected=[row for row in members if row['claim_id']==cid]
            identity='reference_'+digest(encode(sorted(selected,key=encode)))[7:31]
            result.append((identity,cid,trace,selected))
    return result


def workbench_answer_scope(answer, receipt_owners, *, spans=None):
    """The saved answer's membership, used only to avoid opening redundant originals."""
    _render_spans = {} if spans is None else spans
    claims = list(accepted_render_rows(answer, {'claim'}, spans=_render_spans))
    outcomes = {row['requirement_id']: row['status'] for row in answer['requirement_outcomes']}
    host = answer['source_snapshot']
    completed = {req['id'] for req in host['requirements']
                 if req.get('request_root') and outcomes.get(req['id']) == 'answered'}
    references=[row[0] for row in _quantity_text_rows(answer, spans=_render_spans)]
    return {
        'visible': [row['ref'] for row in claims if rendered_text(answer, row, spans=_render_spans)]
                   + [row['ref'] for row in accepted_render_rows(answer,{'hypothesis'},visible=True, spans=_render_spans)
                       if row.get('semantic_reviewed') is True]+references,
        'references':references,
        'claims': [row['ref'] for row in claims],
        'pending': [rid for rid, status in outcomes.items() if status not in {'answered', 'withdrawn'}],
        'closed': [rid for rid, status in outcomes.items() if status in {'answered', 'withdrawn'}],
        'guidance': list(dict.fromkeys(rid for trace in accepted_render_rows(answer,{'text'},visible=True, spans=_render_spans)
            if trace.get('purpose')=='conditional_action' and trace.get('semantic_reviewed') is True
            for rid in trace.get('requirement_ids',()))),
        'receipts': sorted({proof['receipt_id'] for claim in host['claims'] for proof in claim['basis_refs']
                            if receipt_owners.get(proof['receipt_id']) in completed}),
    }


def build_workbench_view(state, *, current_request=None):
    _render_spans = {}
    conclusions, pending, guidance_rows, seen, bases = [], [], [], set(), {}
    if state is None:
        return {"current_results":[],"verified_conclusions":[],"verified_total":0,"pending_findings":[],"reviewed_guidance":[]}
    from data_agent.agent.publication.products import _implementation
    implementation = _implementation() if any(r.get('product_ref') for r in state.tool_receipts) else None
    method_members = {}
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
        binding = METADATA_RECEIPT_BINDINGS.get(receipt['tool_name'])
        keys = set(METADATA_RECEIPT_BINDINGS.values())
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
                        products, _ = read_products(state, receipt, implementation=implementation,method_members=method_members)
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
    def claim_current(claim):
        current=identities_current(_claim_current_identities(claim))
        current=current and all(original_receipt_matches(p) for p in claim['basis_refs'])
        source=claim.get('derivation',{}).get('source_artifact')
        if source:current=current and artifact_identity_matches(state.session_id,source)
        filter_scope=claim.get('target',{}).get('source_scope')
        if current and filter_scope:
            from data_agent.agent.publication.contracts import encode
            key=encode([filter_scope,claim['target'].get('dataset'),claim['target'].get('subject_data_identities'),
                        claim['target'].get('business_product',{}).get('parameters'),claim.get('scope')])
            if key not in filter_scopes:
                try:
                    from data_agent.agent.publication.source_archives import revalidate_filter_source_scope
                    revalidate_filter_source_scope(claim)
                    filter_scopes[key]=True
                except (ValueError,OSError,KeyError,TypeError):filter_scopes[key]=False
            current=current and filter_scopes[key]
        return current
    from data_agent.agent.publication.deliveries import catalogue, matches_withdrawn_scope
    from data_agent.agent.request_requirements import business_receipt_current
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
    history = list(state.accepted_answers)
    scopes, historical = [], {}
    for reference in history:
        sha = reference.get('sha256')
        scope = state.workbench_answers.get(sha)
        keys = ('visible', 'claims', 'pending', 'closed', 'receipts','guidance','references')
        if not isinstance(scope, dict) or not all(isinstance(scope.get(k), list)
                and all(isinstance(value, str) for value in scope[k]) for k in keys):
            # Old answers have no membership saved by the commit. Read exactly
            # those originals without writing to the legacy session.
            try:
                historical[sha] = read_answer(state.session_id, reference)
                scope = workbench_answer_scope(historical[sha], receipt_owners, spans=_render_spans)
            except (ValueError, OSError, KeyError, TypeError):
                historical[sha], scope = None, None
        scopes.append(scope)
    relevant_gaps = {rid for scope in scopes if scope for rid in scope['pending']}
    accepted_claims, completed_receipts = set(), set()
    for reference, scope in reversed(list(zip(history, scopes))):
        if scope and (set(scope['visible'] + scope['pending']) <= seen
                and relevant_gaps.intersection(scope['closed']) <= seen
                and set(scope['claims']) <= accepted_claims and set(scope['receipts']) <= completed_receipts
                and set(scope['guidance'])<=seen):
            continue
        try:
            sha = reference.get('sha256')
            answer = historical[sha] if sha in historical else read_answer(state.session_id, reference)
            if answer is None:
                raise ValueError('Current or historical answer original is unavailable')
            verified_scope = workbench_answer_scope(answer, receipt_owners, spans=_render_spans)
            accepted_claims.update(verified_scope['claims'])
            completed_receipts.update(verified_scope['receipts'])
            host = answer["source_snapshot"]
            claims = {claim['id']: claim for claim in host['claims']}
            context_rows={id(row):(row,None) for row in accepted_render_rows(answer,{'limitation'},visible=True,spans=_render_spans)}
            claim_order = {cid: index for index, cid in enumerate(claims)}
            accepted = {}
            for trace in accepted_render_rows(answer, {'claim'}, visible=True, spans=_render_spans):
                accepted.setdefault(trace['ref'], []).append(trace)
            original_requirements = {r['id']: r for r in host['requirements']}
            from data_agent.agent.hypotheses import candidate_evidence_snapshot
            reviewed = {t['ref']: t for t in accepted_render_rows(answer,{'hypothesis'},visible=True, spans=_render_spans)
                        if t.get('semantic_reviewed') is True}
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
                fresh_snapshot = candidate_evidence_snapshot(state, part,
                    execution_contexts=host.get('hypothesis_execution_contexts', {}))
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
                    conclusions.append({'id': hid, 'claim': part['text'], 'summary': rendered_text(answer, trace, spans=_render_spans),
                        'confidence': 'semantic_reviewed', 'relation': trace['relation'], 'dataset': part['dataset'],
                        'answer_id': answer['answer_id']})
                else:
                    pending.append({'id': hid, 'claim': part['text'],
                        'status': 'unassessed' if metadata_unknown else 'stale' if not current else 'evidence_insufficient' if reviewed_current else 'unassessed',
                        'status_label': ('元数据当前性未核实' if metadata_unknown else '失效历史候选关系' if not current else
                            ('候选关系有争议' if trace['relation']=='contested' else '证据不足') if reviewed_current else '候选关系待审核'),
                        'basis': rendered_text(answer, trace, spans=_render_spans) or '',
                        'gap': '缺少同会话实际元数据运行所有者；原关系仅作历史' if metadata_unknown else rendered_text(answer, trace, spans=_render_spans) if reviewed_current else '来源/业务已变化' if not current else execution_issue or '测量快照变化或原关系未审核',
                        'relation': trace.get('relation'), 'answer_id': answer['answer_id'], 'next_step': ''})
            for cid in sorted(accepted.keys() & claims.keys(), key=claim_order.__getitem__):
                if cid in seen:
                    continue
                claim = claims[cid]
                from data_agent.agent.publication.renderer import product_label
                from data_agent.agent.publication.answer_source import accepted_product_detail_paths
                label=product_label(claim,allowed_paths=accepted_product_detail_paths(answer,'claim',cid, spans=_render_spans))
                seen.add(cid)
                current=claim_current(claim)
                if not current:
                    metadata_unknown = unknown_metadata(claim["basis_refs"])
                    pending.append({"id": claim["id"], "claim": label, "status": "unassessed" if metadata_unknown else "stale", "status_label": "元数据当前性未核实" if metadata_unknown else "失效历史结果（当前源身份无法核实）", "basis": "历史已接受结果：" + _basis_text(answer,accepted[cid],cid, spans=_render_spans,context_rows=context_rows), "gap": "缺少同会话实际元数据运行所有者；原目录仅作历史，不授当前结论" if metadata_unknown else "数据版本、授权范围、目录快照、原回执或原假设产物身份已变化/无法核实", "next_step": "在实际会话中核对当前元数据范围" if metadata_unknown else "在当前数据范围重新计算"})
                    continue
                trace = current_product_trace(claim, accepted[cid], original_requirements)
                if trace is None:
                    pending.append({'id':claim['id'],'claim':label,'status':'stale',
                        'status_label':'历史交付（已退出当前业务范围）','basis':'原已接受结果：'+_basis_text(answer,accepted[cid],cid, spans=_render_spans,context_rows=context_rows),
                        'gap':'原业务义务已换源、撤回或等待新源派生重建；原结果保留审计，不作为当前业务结论。','next_step':''})
                    continue
                bases[claim['id']] = _basis_text(answer,[trace],cid, spans=_render_spans,context_rows=context_rows)
                conclusions.append({"id": claim["id"], "claim": label,
                    "summary": bases[claim['id']] if trace.get('inline') else rendered_text(answer, trace, spans=_render_spans), "confidence": "host_verified",
                    "dataset": claim["scope"]["dataset"], "answer_id": reference["answer_id"]})
            for identity,cid,value_trace,members in _quantity_text_rows(answer, spans=_render_spans):
                if identity in seen or cid not in claims:continue
                seen.add(identity)
                claim=claims[cid];basis=_basis_text(answer,[value_trace],cid, spans=_render_spans,context_rows=context_rows)
                current=claim_current(claim)
                trace=current_product_trace(claim,[value_trace],original_requirements) if current else None
                if trace is None:
                    metadata_unknown=unknown_metadata(claim['basis_refs'])
                    pending.append({'id':identity,'claim':'历史准确结果引用','status':'unassessed' if metadata_unknown else 'stale',
                        'status_label':'元数据当前性未核实' if metadata_unknown else '失效历史结果引用',
                        'basis':basis,'gap':'原来源、回执或业务范围当前无法核实；原已接受字句保留。','next_step':''})
                    continue
                bases[cid]='\n\n'.join(dict.fromkeys([bases[cid],basis])) if cid in bases else basis
                conclusions.append({'id':identity,'claim':'准确结果引用','summary':basis,'confidence':'reference_bound',
                    'dataset':claim['scope']['dataset'],'answer_id':reference['answer_id']})
            guidance_claims=set()
            def execution_text_current(binding):
                origin = binding['proof']['origin']
                product = next((p for p in answer['source_snapshot'][
                    {'claim':'claims','artifact':'artifacts','effect':'effects'}[origin['product_kind']]]
                    if p['id']==origin['product_ref']), None)
                matches = receipts.get(origin['receipt_id'], ())
                if product is None or len(matches)!=1:
                    return False
                receipt = matches[0]
                if (receipt.get('execution_binding_ref') != origin['execution_binding_ref']
                        or receipt.get('structured_result_sha256') != origin['result_sha256']
                        or receipt.get('tool_name') != origin['method']
                        or not artifact_identity_matches(state.session_id, dict(
                            origin['execution_binding_ref'],session_id=state.session_id))):
                    return False
                if origin['product_kind']=='claim':
                    return claim_current(product)
                identities = product.get('data_identities', product.get('target',{}).get('data_identities',{}))
                detail = receipt.get('detail_ref', {})
                return identities_current(identities) and artifact_identity_matches(state.session_id,
                    dict(detail,session_id=state.session_id))
            texts=list(accepted_render_rows(answer,{'text'},visible=True, spans=_render_spans))
            if any(row.get('purpose')=='conditional_action' and row.get('semantic_reviewed') is True for row in texts):
                from data_agent.agent.publication.answer_source import build_view
                _,catalog=build_view(answer,'turn',spans=_render_spans,method_members=method_members)
                # Exact rendered operands can support the accepted advice
                # without publishing the rest of their private table/series.
                rendered=set(accepted) | {row['claim_id'] for row in catalog.values() if row.get('claim_id')}
                for cid in sorted(rendered & claims.keys(),key=claim_order.__getitem__):
                    if not claim_current(claims[cid]):continue
                    traces=accepted.get(cid) or [row for row in texts if cid in row.get('claim_refs',())]
                    trace=current_product_trace(claims[cid],traces,original_requirements) if traces else None
                    if trace is not None:
                        guidance_claims.add(cid)
                        if cid not in bases:
                            bases[cid]=_basis_text(answer,[trace],cid, spans=_render_spans,context_rows=context_rows)
            for outcome in answer["requirement_outcomes"]:
                rid = outcome["requirement_id"]
                if rid in seen:
                    continue
                seen.add(rid)
                req = original_requirements[rid]
                guidance = _reviewed_guidance(answer, req, guidance_claims,
                    rid in live and outcome['status']!='withdrawn', execution_text_current=execution_text_current, spans=_render_spans)
                guidance_rows.extend(row for row in guidance if row['purpose']=='conditional_action')
                if outcome["status"] not in {"answered", "withdrawn"}:
                    # Only this requirement's accepted deliveries and explicitly
                    # cited, reviewed evidence belong in its visible basis.
                    basis_ids = list(dict.fromkeys(req.get("claim_ids", []) + [cid for g in guidance for cid in g["claim_refs"]]))
                    basis = '；'.join(dict.fromkeys(bases[cid] for cid in basis_ids
                        if (cid in accepted or cid in guidance_claims) and cid in bases))
                    if not basis:
                        basis = "该需求尚无已核且已接受的结果；具体证据缺口见下方。"
                    explanations = [g["text"] for g in guidance if g["purpose"] == "limitation"]
                    actions = [g["text"] for g in guidance if g["purpose"] == "conditional_action"]
                    saved_gap='\n\n'.join(dict.fromkeys(rendered_text(answer, trace, spans=_render_spans) for trace in accepted_render_rows(answer,{'gap'},visible=True, spans=_render_spans)
                        if rid in trace['requirement_ids']))
                    pending.append({"id": rid, "claim": req["text"], "status": outcome["status"],
                        "status_label": _saved_status_label(answer,rid,outcome['status']), "basis": basis,
                        "gap": saved_gap or outcome['reason'], "gap_explanation": '\n'.join(explanations),
                        "next_step": "\n".join(actions) if actions else "该原接受答案没有可核的同需求已审分析或条件性行动建议。",
                        "next_step_status": "reviewed" if actions else "unassessed", "guidance_refs": guidance})
        except (ValueError, OSError, KeyError, TypeError):
            pending.append({"id": reference.get("answer_id", ""), "claim": "接受答案来源不可核实", "status": "unassessed", "status_label": "未核实", "basis": "", "gap": "原答案身份或产物不完整", "next_step": "保留历史正文，重新计算当前需求"})
    # Unrestricted registered originals remain pending data. Restricted open
    # statements require their existing once review, including rejected parts.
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
            if not isinstance(candidate,dict):continue
            from data_agent.agent.hypotheses import unreviewed_candidates_public
            if not unreviewed_candidates_public(state,reference,candidate):
                if any(item['id'] not in seen for item in candidate.get('hypotheses',[])):
                    pending.append({'id':reference['id'],'claim':'候选原件已保存','status':'unassessed',
                        'status_label':'候选公开内容待核','basis':'完整原件保留；登记不代替原一次发布审核。',
                        'gap':'候选原文的披露范围尚未核定','next_step':''})
                continue
            for item in candidate.get('hypotheses', []):
                if item['id'] in seen:
                    continue
                seen.add(item['id'])
                pending.append({'id': item['id'], 'claim': item.get('claim', ''), 'status': 'unassessed',
                    'status_label': '候选关系待审核', 'basis': '实际候选登记；尚无当前接受对象中的语义裁决。',
                    'gap': '未审核不等于证据不足后的未决', 'next_step': ''})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return {"current_results": current_results(state, current_request=current_request,
                accepted_claims=accepted_claims, completed_receipts=completed_receipts,implementation=implementation,
                method_members=method_members),
            "verified_conclusions": conclusions, "verified_total": len(conclusions), "pending_findings": pending,
            "reviewed_guidance":guidance_rows}


from data_agent.agent.publication.contracts import digest, encode
from data_agent.agent.publication.contracts import encode, digest
from data_agent.agent.publication.products import read_products, verify_product_receipts

def current_results(state, *, accepted_claims, completed_receipts, implementation, method_members, current_request=None):
    if state is None:
        return []
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication.renderer import artifact_text
    from data_agent.agent.publication.facts import verify_publication_artifacts
    from data_agent.agent.publication.source_archives import verify_publication_source_trust

    groups = []
    context = get_current_context()
    read = context.publication_read if current_request and context and context.session_id == state.session_id else None
    direct, fresh_receipts = {}, set()
    if (read and read.active_requirements == encode([req for req in state.answer_requirements
                                                   if req.get('lifecycle_status') == 'active'])
            and read.receipt_ids == tuple(r['id'] for r in state.tool_receipts)
            and read.receipt_digests == {r['id']: digest(encode(r)) for r in state.tool_receipts
                                        if r['id'] in read.receipt_digests}):
        host = read.snapshot.as_dict()
        refs = {ref for (kind, ref), owners in read.default_owners.items()
                if kind in ('claim', 'artifact') and current_request['id'] in owners}
        refs.difference_update(ref for req in host['requirements'] if req['id']==current_request['id']
                               for ref in req.get('disclosure_excluded_refs',()))
        direct = {p['id']: p for p in host['claims'] + host['artifacts'] if p['id'] in refs}
        if direct:
            from data_agent.agent.publication.source_scope import retained_use_claims
            from data_agent.agent.publication.facts import _filter_historical_producer_receipts
            from data_agent.agent.publication.accepted_answers import _revalidate_filter_scopes
            selected = [p for p in host['claims'] if p['id'] in refs]
            try:
                use_views = [use for use in host.get('current_use_views', ()) if use['ref'] in refs]
                uses = [*selected, *retained_use_claims(selected, use_views)]
                _revalidate_filter_scopes(uses)
                historical = _filter_historical_producer_receipts(uses)
                proof_receipts = {proof['receipt_id'] for p in selected for proof in p['basis_refs']}
                verify_product_receipts(context, read, receipt_ids=proof_receipts, historical=historical)
                fresh_receipts = {p['basis_refs'][0]['receipt_id'] for p in selected}
                from types import SimpleNamespace
                from data_agent.session.history import load_canonical_history
                from data_agent.agent.publication import snapshots
                proxy=SimpleNamespace(session_id=context.session_id,context=context)
                if not snapshots._same_metadata_scope(read.metadata_selection,
                        snapshots._metadata_scope_for_request(proxy,load_canonical_history(state.session_id))):
                    raise ValueError('Current workbench source selection changed.')
                verify_publication_source_trust(state, (row for row in read.rows if row['id'] in refs),
                                                metadata_selection=read.metadata_selection)
                if not snapshots._same_metadata_scope(read.metadata_selection,
                        snapshots._metadata_scope_for_request(proxy,load_canonical_history(state.session_id))):
                    raise ValueError('Current workbench source selection changed during verification.')
            except (ValueError, OSError, KeyError, TypeError):
                direct.clear()
                fresh_receipts.clear()
    active = {r['id'] for r in state.answer_requirements if r.get('lifecycle_status') == 'active'}
    from data_agent.agent.request_requirements import business_receipt_current
    from data_agent.agent.delivery_contracts import RESULT_FIELDS
    for receipt in state.tool_receipts:
        if receipt['id'] in completed_receipts:
            continue
        if (not active.intersection(receipt.get('requirement_ids', []))
                or not business_receipt_current(state, receipt)):
            continue
        if not receipt.get('product_ref') and receipt.get('tool_name') not in RESULT_FIELDS.keys() | {
                'compare_periods', 'describe_dataset'}:
            continue
        try:
            if receipt['id'] in fresh_receipts:
                claims = [p for p in host['claims'] if p['basis_refs'][0]['receipt_id'] == receipt['id']]
                gaps = [g for g in read.gaps if g.get('receipt_id') == receipt['id']]
                from data_agent.agent.publication.products import public_product_view
                claims,gaps,detail_paths=public_product_view(context,receipt,claims,gaps,method_members=method_members)
            else:
                previous = read.native_checks.get(receipt['id']) if read else None
                claims, gaps, detail_paths = read_products(state, receipt, previous=previous,
                    for_display=True,implementation=implementation,method_members=method_members)
            visible = [c for c in claims if c['id'] not in accepted_claims]
            if not visible and not gaps:
                continue
            selected = [direct[c['id']] for c in visible if c['id'] in direct
                        and receipt.get('request_requirement_id') == current_request['id']]
            if receipt['tool_name'] in {'read_file', 'list_files'} and not selected:
                continue
            row = {'id': receipt['id'], 'status': 'partial' if gaps else 'ready', 'receipt_id': receipt['id'],
                   'label': '已核计算与范围缺口；原请求完成另行裁决' if gaps else '已核计算产品；原请求完成另行裁决',
                   'rendered_content': _render_receipt(visible, claims, gaps, detail_paths,method_members),
                   'view_digest': digest(encode({'claims': visible, 'gaps': gaps,'detail_paths':{c['id']:detail_paths.get(c['id'],[]) for c in visible}}))}
            if selected:
                row['reply_content'] = row['rendered_content'] if selected == visible else _render_receipt(selected, claims, gaps, detail_paths,method_members)
            groups.append(row)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            code = getattr(exc, 'code', 'product_unavailable')
            groups.append({'id': receipt['id'], 'code': code,
                'status': 'stale' if code == 'product_source_stale' else 'unavailable',
                'label': '当前计算产品不可用', 'rendered_content': ''})
    from data_agent.session.public_messages import public_chart_artifacts
    charts=[artifact for artifact in direct.values() if artifact.get('type')=='chart']
    visible_charts={row['path'] for row in public_chart_artifacts(state.session_id,context=context)} if charts else set()
    for artifact in charts:
        if ('sessions/'+state.session_id+'/'+artifact['path'] not in visible_charts
                or artifact['target'].get('completion_gap')):
            continue
        try:
            verify_publication_artifacts(state.session_id, [artifact])
        except (ValueError, OSError, KeyError, TypeError):
            continue
        rid = artifact['target']['receipt_id']
        body = artifact_text(artifact)
        chart = {k: artifact[k] for k in ('id', 'type', 'description', 'sha256')}
        chart['path'] = f"sessions/{state.session_id}/{artifact['path']}"
        groups.append({'id': rid, 'status': 'ready', 'receipt_id': rid,
            'label': '已核图表', 'rendered_content': body, 'reply_content': body,
            'reply_artifacts': [chart], 'view_digest': digest(encode(artifact))})
    return groups

def _render_receipt(selected, claims, gaps, detail_paths, method_members):
    from data_agent.agent.publication.renderer import Renderer, verified_limit_text
    renderer = Renderer(product_detail_paths=detail_paths,method_members=method_members)
    renderer.bind_products(selected)
    for claim in selected:
        renderer.add_product('claim', claim, context=claims, part_id=claim['id'], requirement_ids=())
    return '\n\n'.join([renderer.body, *(verified_limit_text(g['public_context'])
        for g in gaps if g.get('public_context'))]).strip()
