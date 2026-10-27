"""One composition boundary for facts, consultation, open text and coverage.

This service has no tool executor, planner, storage or Provider transport. The
application owns receipt resolution, the one turn instance and durable commit.
"""
from copy import deepcopy
from .audit import review_parts, source_gap_products, AGGREGATE_KINDS
from .contracts import AcceptedAnswer, ContractError, PreparedDraft, SCHEMA, PURPOSES, digest, parse_draft
from .renderer import Renderer, STATUS_LABELS, artifact_text, effect_text


def supported_open_goals(requirements, goal_ids, purpose, *, pure_consultation=False):
    """The sole host purpose/context admission rule."""
    selected={rid:requirements[rid] for rid in goal_ids if rid in requirements and not requirements[rid]['withdrawn']}
    contextual={'interpretation','limitation'}
    if purpose=='conditional_action' and not any(purpose in r['open_purposes'] for r in selected.values()):
        contextual.add(purpose)
    # Native prose types classify the submitted content, not four additional
    # mandatory goals. The canonical request owns them all; its original single
    # review still checks relevance, evidence and whole-request coverage.
    return [rid for rid,r in selected.items() if (r.get('request_root') and purpose in PURPOSES)
        or (pure_consultation and purpose in PURPOSES)
        or bool(r.get('answer_style')) and purpose in PURPOSES
        or purpose in r['open_purposes']
        or purpose in contextual and r.get('context_claim_ids',r['claim_ids'])
        or r['gap'] is not None and purpose in {'limitation','conditional_action'}]


class PublicationService:
    def __init__(self, snapshot, *, auditor=None, model_view_issue=None):
        self.snapshot = snapshot
        self.auditor = auditor
        self.model_view_issue = model_view_issue
        self._review_digest = None
        self._review_result = None
        self._answer_cache = None

    def publish(self, raw_draft):
        prepared = raw_draft if isinstance(raw_draft, PreparedDraft) else None
        if prepared:
            if prepared.snapshot_digest != self.snapshot.digest:
                raise ContractError('stale_terminal_products', '终稿与当前发布快照不同。')
            raw_draft = prepared.encoded
        try:
            raw_digest = digest(raw_draft if isinstance(raw_draft,str) else "")
        except UnicodeEncodeError:
            # Preserve a deterministic rejected-input identity without passing
            # invalid Unicode into the body or the audit transport.
            raw_digest = digest(ascii(raw_draft))
        if self._answer_cache is not None and self._answer_cache[0] == raw_digest:
            return self._answer_cache[1]
        host = self.snapshot.as_dict()
        requirements = {r["id"]:r for r in host["requirements"]}
        active = {rid:r for rid,r in requirements.items() if not r["withdrawn"]}
        claims = {c["id"]:c for c in host["claims"]}
        artifacts = {a["id"]:a for a in host["artifacts"]}
        effects = {e["id"]:e for e in host.get("effects",[])}
        pure_consultation = (host["mode"] == "consultation" and not host["uses_result_context"]
                             and not claims and not artifacts and not effects and not host.get('hypotheses'))
        issues, nodes, open_parts = [], [], []
        if self.model_view_issue:
            issues.append({"code":self.model_view_issue["code"],"reason":self.model_view_issue["reason"],"part_id":None})
        try:
            draft = prepared.as_dict() if prepared else parse_draft(raw_draft,self.snapshot.digest)
        except ContractError as exc:
            draft = {"sections":[]}
            issues.append({"code":exc.code,"reason":str(exc),"part_id":None})
        issues.extend(draft.get("issues", []))
        for si,section in enumerate(draft["sections"]):
            rids = section["requirement_ids"]
            if any(rid not in requirements for rid in rids):
                issues.append({"code":"unknown_requirement_ref","reason":"section 引用了未知需求。","part_id":f"s{si}"})
                continue
            rids = [rid for rid in rids if rid in active]
            if not rids:
                continue
            for pi,part in enumerate(section["parts"]):
                pid = f"s{si}p{pi}"
                node = dict(part,part_id=pid,requirement_ids=rids)
                error = None
                if part["kind"] == "invalid":
                    error = (part["code"], part["reason"])
                elif part["kind"] == "claim" and part["ref"] not in claims:
                    error = ("unknown_claim_ref","没有当前宿主 claim。")
                elif part["kind"] == "artifact" and part["ref"] not in artifacts:
                    error = ("unknown_artifact_ref","没有当前宿主产物。")
                elif part["kind"]=="effect" and part["ref"] not in effects:
                    error=("unknown_effect_ref","没有当前已核操作效果。")
                elif part["kind"] in {"claim", "artifact", "effect"}:
                    binding_key = {"claim":"claim_ids","artifact":"artifact_ids","effect":"effect_ids"}[part["kind"]]
                    owners = [rid for rid in rids if part["ref"] in active[rid].get(binding_key,[])
                        + active[rid].get('product_'+binding_key,[])
                        or (part["kind"] == "claim" and active[rid].get("request_root") and part["ref"] in active[rid].get("context_claim_ids", []))]
                    if not owners:
                        error = ("unbound_deliverable_ref", "引用未绑定当前 section 的有效需求。")
                    else:
                        node["requirement_ids"] = owners
                elif part["kind"] == "text":
                    supported_rids = supported_open_goals(active,rids,part['purpose'],pure_consultation=pure_consultation)
                    if not supported_rids:
                        error = ("unrequested_purpose","片段不属于当前需求的开放交付。")
                    elif any(cid not in claims or not any(cid in active[rid].get("context_claim_ids",active[rid]["claim_ids"]) for rid in supported_rids)
                             for cid in part["claim_refs"]):
                        error = ("unbound_text_claim","开放片段引用不属于该目标的当前同范围解释证据。")
                    else:
                        node["requirement_ids"] = supported_rids
                        open_parts.append(node)
                if error:
                    issues.append({"code":error[0],"reason":error[1],"part_id":pid,"requirement_ids":rids})
                    node["error"] = error[1]
                nodes.append(node)
        # Neither an intent/purpose label nor absent products proves that the
        # original request is only consultation. This snapshot carries no
        # independent exemption proof: review its knowledge/data obligations in
        # the existing once budget. Exact same-draft cache/read reuse is above.
        requires_review = True
        # Coverage belongs to the original request, independently of the
        # model-selected deliveries. It uses the same single review dispatch.
        requests = {}
        for rid, req in active.items():
            if req.get('source_request') and not (req.get('answer_style') or req.get('answer_constraint')):
                row = requests.setdefault(req['source_turn'], {'part_id':'request:'+req['source_turn'],
                    'kind':'request', 'purpose':'request_coverage', 'text':req['source_request'],
                    'requirement_ids':[], 'claim_refs':[]})
                if row['text'] != req['source_request']:
                    raise ContractError('requirement_origin', '同一原请求原文存在冲突。')
                row['requirement_ids'].append(rid)
                if req.get('request_root'): row.update(request_root=True, source_turn=req['source_turn'])
                if req.get('business_context'):row['business_task']=deepcopy(req['business_context'])
                if req.get('necessary_scope'):row['necessary_scope']=deepcopy(req['necessary_scope'])
                row['claim_refs'] = list(dict.fromkeys(row['claim_refs'] + req.get('context_claim_ids',req['claim_ids'])))
        request_parts = list(requests.values())
        from .audit import coverage_slots
        for slot,part in coverage_slots({'parts':request_parts}).items():part['coverage_slot']=slot
        constraint_parts = [{"part_id":"constraint:"+rid,"kind":"constraint","purpose":"constraint",
            "requirement_ids":[rid],"claim_refs":[],"text":req["text"]}
            for rid,req in active.items() if req.get("answer_constraint")]
        style_parts = [{'part_id':'style:'+rid,'kind':'style','purpose':'style',
            'requirement_ids':[rid],'claim_refs':req.get('context_claim_ids',[]),
            'text':req['text'],'style':req['answer_style']}
            for rid,req in active.items() if req.get('answer_style')]
        # Facts required by an active owner are always rendered below, even if
        # the model omits their nodes. Context-only facts are not public support.
        for part in request_parts + constraint_parts + style_parts:
            owners = set(part['requirement_ids'])
            if part['kind']=='constraint':
                source_turns={active[rid]['source_turn'] for rid in owners}
                owners.update(rid for rid,req in active.items() if req['source_turn'] in source_turns)
            for rid in part['requirement_ids']:
                owners.update(active[rid].get('answer_style', {}).get('source_requirement_ids', []))
            support = [node['part_id'] if node['kind'] == 'text' else node['ref']
                       for node in nodes if 'error' not in node and owners.intersection(node['requirement_ids'])]
            for rid in owners & active.keys():
                req = active[rid]
                support.extend(req['claim_ids'] + req['artifact_ids'] + req.get('effect_ids', []))
            part['support_refs'] = list(dict.fromkeys(support))
            if part.get('request_root'):
                # A missing proof can explain an original result failure. It
                # cannot supply a value or define a new required result.
                part['support_refs'].extend(dict.fromkeys(product['id']
                    for rid in part['requirement_ids']
                    for product in source_gap_products(active[rid])))
        hypothesis_parts = []
        for candidate in host.get('hypotheses', []):
            owners = [rid for rid, r in active.items() if r.get('business_context', {}).get('owner_id') == candidate['business_requirement_id']]
            if owners:
                hypothesis_parts.append(dict(deepcopy(candidate), requirement_ids=owners))
        for part in request_parts:
            part['support_refs'].extend(p['part_id'] for p in hypothesis_parts if set(p['requirement_ids']).intersection(part['requirement_ids']))
        audit_parts = open_parts + hypothesis_parts + request_parts + constraint_parts + style_parts
        if audit_parts and requires_review and not self.model_view_issue:
            if self._review_digest is None:
                # Reserve before dispatch so exceptions and malformed replies use
                # the same one-turn budget as a successful review.
                self._review_digest = raw_digest
                referenced = {cid for part in audit_parts for cid in part["claim_refs"]}
                # The host verifies receipt proofs; review consumes immutable values,
                # units, scope and limits without repeating the proof graph per cell.
                context_ids=referenced | {cid for r in active.values() for cid in r["claim_ids"]}
                review_claims={cid:{k:c[k] for k in ("id","label","value","unit","scope","limitations","target","derivation") if k in c}
                               for cid,c in claims.items() if cid in context_ids}
                request = {"schema":"publication_audit_request.v5","snapshot_digest":self.snapshot.digest,
                           "draft_digest":raw_digest,"requirements":list(active.values()),
                           "claims":list(review_claims.values()),"parts":audit_parts,
                           "answer_context":{ "artifacts":[a for aid,a in artifacts.items() if any(aid in r["artifact_ids"] for r in active.values()) or any(n['kind']=='artifact' and n.get('ref')==aid and 'error' not in n for n in nodes)],
                                              "effects":[e for eid,e in effects.items() if any(eid in r.get("effect_ids",[]) for r in active.values()) or any(n['kind']=='effect' and n.get('ref')==eid and 'error' not in n for n in nodes)],
                                             "nodes":[n for n in nodes if "error" not in n],
                                             "answer_baselines":list({r['answer_baseline']['answer_id']:r['answer_baseline']
                                                 for r in active.values() if r.get('answer_baseline')}.values()),
                                             "business_history":list({a['answer_id']:a for r in active.values()
                                                 for a in r.get('business_answer_baselines',[])}.values())}}
                shared = {}
                for req in active.values():
                    if "source_request" not in req:
                        continue  # Old snapshots only bind individual spans.
                    text = req["source_request"]
                    prior = shared.setdefault(req["source_turn"],text)
                    if prior != text:
                        raise ContractError("requirement_origin","同一原用户请求身份存在冲突。")
                request["shared_user_requests"]=[{"source_turn":sid,"text":text} for sid,text in shared.items()]
                self._review_result = review_parts(request,self.auditor)
            if self._review_digest == raw_digest:
                decisions, audit_status = self._review_result
            else:
                decisions = {p["part_id"]:{"disposition":"unassessed","reason":"本轮一次审核额度已使用，新片段未审核。"} for p in audit_parts}
                audit_status = "unavailable"
        elif self.model_view_issue:
            decisions={p['part_id']:{'disposition':'unassessed','reason':self.model_view_issue['reason']} for p in audit_parts}
            audit_status='unavailable'
        else:
            decisions = {p["part_id"]:{"disposition":"accept","reason":"纯咨询无数据结果语义审核依赖。",
                'evidence_refs':p.get('support_refs',p['requirement_ids']+p['claim_refs'])} for p in audit_parts}
            audit_status = "not_applicable"
        for part in audit_parts:
            decision=decisions[part['part_id']]
            for issue in ([decision['issue']] if 'issue' in decision else [])+decision.get('issues',[]):
                issues.append({'part_id':part['part_id'],'requirement_ids':part['requirement_ids'],**issue})
        selected_products = {(n['kind'],n['ref']) for n in nodes
            if n['kind'] in {'claim','artifact','effect'} and 'error' not in n}
        def publication_owners(kind, ref, owners):
            key={'claim':'claim_ids','artifact':'artifact_ids','effect':'effect_ids'}[kind]
            return [rid for rid in owners if ref in active[rid].get(key,[]) or (
                ref in active[rid].get('product_'+key,[]) and any(
                    n['kind']==kind and n.get('ref')==ref and rid in n['requirement_ids']
                    and 'error' not in n for n in nodes))]
        render_context_ids = {cid for r in active.values() for cid in r["claim_ids"] + r.get("context_claim_ids", [])}
        render_context = [c for cid, c in claims.items() if cid in render_context_ids]
        renderer = Renderer()
        renderer.bind_curve_products([c for cid,c in claims.items() if ("claim",cid) in selected_products or any(cid in r["claim_ids"] for r in active.values())])
        published_claims, published_artifacts, published_effects = set(), set(), set()
        delivered_purposes = {rid:set() for rid in active}
        coverage_gaps = {rid:[] for rid in active}
        reviewed_source_gaps = {rid:[] for rid in active}
        # The original business transaction fixes required state transitions.
        # Semantic decisions cannot add, remove or select these effects.
        from .requirements import require_business_effects
        for rid, requirement in active.items():
            try: require_business_effects(requirement, effects.values())
            except ContractError as exc:
                coverage_gaps[rid].append(str(exc))
                issues.append({'code':exc.code,'reason':str(exc),'requirement_ids':[rid]})
        open_reasons = {rid:[] for rid in active}
        for part in request_parts:
            decision = decisions[part['part_id']]
            if decision['disposition']=='reject' and not decision.get('issue'):
                for check in decision.get('obligation_checks',[]):
                    span=check['source']
                    if (check['kind']!='result' or check['outcome']!='missing'
                            or not 0<=span['start']<span['end']<=len(part['text'])):
                        continue
                    for rid in part['requirement_ids']:
                        products=source_gap_products(active[rid])
                        reviewed_source_gaps[rid].extend(p['id'] for p in products
                            if p['id'] in check['support_refs'])
            if decision['disposition'] != 'accept':
                owners=part['requirement_ids']
                if decision.get('issue',{}).get('code') in {'audit_business_effect','audit_obligation_operation'}:
                    # The missing business transition blocks the original
                    # request, not already verified independent calculations.
                    owners=[rid for rid in owners if active[rid].get('request_root')]
                for rid in owners:coverage_gaps[rid].append(decision['reason'])
            renderer.add(None,part_id=part['part_id'],kind='request',requirement_ids=part['requirement_ids'],
                disposition='accepted' if decision['disposition']=='accept' else decision['disposition'],
                reason=decision['reason'],semantic_reviewed=bool(requires_review and decision['disposition']=='accept'))
            renderer.trace[-1]['evidence_refs'] = list(decision.get('evidence_refs', []))
            if 'obligation_checks' in decision:
                renderer.trace[-1]['obligation_checks']=deepcopy(decision['obligation_checks'])
        for node in nodes:
            pid,kind,rids = node["part_id"],node["kind"],node["requirement_ids"]
            value, disposition, reason = None, "accepted", ""
            if kind in {'claim','artifact','effect'} and 'error' not in node:
                rids=publication_owners(kind,node['ref'],rids)
            if "error" in node:
                disposition,reason = "rejected",node["error"]
            elif kind in {'claim','artifact','effect'} and not rids:
                disposition='not_selected'
            elif kind == "claim":
                renderer.add_claim(claims[node["ref"]], context=render_context, part_id=pid, ref=node["ref"], requirement_ids=rids)
                published_claims.add(node["ref"])
                continue
            elif kind == "effect":
                if node["ref"] not in published_effects:
                    value=effect_text(effects[node["ref"]]);published_effects.add(node["ref"])
                else:disposition="duplicate_reference"
            elif kind == "artifact":
                if node["ref"] not in published_artifacts:
                    value = artifact_text(artifacts[node["ref"]])
                    published_artifacts.add(node["ref"])
                else:
                    disposition = "duplicate_reference"
            else:
                decision = decisions[pid]
                if decision["disposition"] == "accept":
                    value = node["text"]
                    reason = decision['reason'] if requires_review else ''
                    for rid in rids:
                        # Gap guidance explains a missing delivery; it does not
                        # supply the missing result or promote its host status.
                        if not (active[rid]["gap"] is not None and node["purpose"] in {"limitation", "conditional_action"}
                                and node["purpose"] not in active[rid]["open_purposes"]):
                            delivered_purposes[rid].add(node["purpose"])
                        if pure_consultation and active[rid]["open_purposes"] == ["knowledge"]:
                            delivered_purposes[rid].add("knowledge")
                else:
                    disposition,reason = decision["disposition"],decision["reason"]
                    for rid in rids:
                        open_reasons[rid].append(reason)
            text_identity = ({"purpose": node["purpose"], "claim_refs": node["claim_refs"],
                              "semantic_reviewed": bool(requires_review and disposition == "accepted"
                                  and decisions.get(pid, {}).get("disposition") == "accept"),
                              "source_turns":[active[r]["source_turn"] for r in rids]} if kind == "text" else {})
            renderer.add(value,part_id=pid,kind=kind,ref=node.get("ref"),requirement_ids=rids,
                         disposition=disposition,reason=reason,**text_identity)
        from .renderer import hypothesis_text
        for part in hypothesis_parts:
            decision = decisions[part['part_id']]
            accepted = decision['disposition'] == 'accept'
            renderer.add(hypothesis_text(part, decision), part_id=part['part_id'], kind='hypothesis',
                ref=part['hypothesis_id'], requirement_ids=part['requirement_ids'],
                disposition='accepted' if accepted else decision['disposition'], reason=decision['reason'])
            renderer.trace[-1].update(semantic_reviewed=accepted,
                relation=decision.get('relation') if accepted else 'unassessed',
                evidence_refs=list(decision.get('evidence_refs', [])),
                limitations=list(decision.get('limitations', [])))
        # Host facts remain deliverable even when the model omits or corrupts
        # its draft. A withdrawn-only binding is not revived by this recovery.
        withdrawn_only = set().union(*(set(r["claim_ids"]) for r in requirements.values() if r["withdrawn"])) - set().union(*(set(r["claim_ids"]) for r in active.values()))
        for cid,claim in claims.items():
            rids = [rid for rid,r in active.items() if cid in r["claim_ids"] + r.get('product_claim_ids', [])]
            rids=publication_owners('claim',cid,rids)
            if rids and cid not in published_claims and cid not in withdrawn_only:
                renderer.add_claim(claim, context=render_context, part_id="host:"+cid, ref=cid, requirement_ids=rids)
                published_claims.add(cid)
        for aid,artifact in artifacts.items():
            rids = [rid for rid,r in active.items() if aid in r["artifact_ids"]+r.get('product_artifact_ids',[])]
            rids=publication_owners('artifact',aid,rids)
            if rids and aid not in published_artifacts:
                renderer.add(artifact_text(artifact),part_id="host:"+aid,kind="artifact",ref=aid,requirement_ids=rids)
                published_artifacts.add(aid)
        for eid,effect in effects.items():
            rids=[rid for rid,r in active.items() if eid in r.get("effect_ids",[])+r.get('product_effect_ids',[])]
            rids=publication_owners('effect',eid,rids)
            if rids and eid not in published_effects:
                renderer.add(effect_text(effect),part_id="host:"+eid,kind="effect",ref=eid,requirement_ids=rids);published_effects.add(eid)
        # Grouped facts enter the trace when Renderer materializes the body.
        # Coverage must consume that retained trace before deciding completion.
        retained_body = renderer.body
        outcomes = []
        public_gaps = []
        for rid,req in requirements.items():
            if req.get('answer_style') and not req['withdrawn']:
                continue  # Whole-answer fulfilment follows the source outcomes.
            if req.get("answer_constraint") and not req["withdrawn"]:
                decision = decisions["constraint:"+rid]
                accepted = decision["disposition"] == "accept" and bool(retained_body) and not (
                    prepared and any(not i.get('requirement_ids') for i in issues))
                reason = decision["reason"] if not accepted or not requires_review else ""
                if not accepted and decision["disposition"] == "accept": reason = "完整答复尚未形成，约束未核。"
                outcomes.append({"requirement_id":rid,"source_turn":req["source_turn"],
                                 "status":"answered" if accepted else "failed","reason":reason})
                renderer.add(None,part_id="constraint:"+rid,kind="constraint",ref=rid,requirement_ids=[rid],
                    disposition="accepted" if accepted else "unassessed" if decision["disposition"] == "unassessed" else "rejected",
                    reason=reason,semantic_reviewed=bool(requires_review and accepted))
                renderer.trace[-1]['evidence_refs'] = list(decision.get('evidence_refs', []))
                continue
            status,reason = "withdrawn","用户已撤回。"
            if req["withdrawn"] and not active:
                renderer.add(req["text"]+"：用户已撤回。",part_id="withdrawn:"+rid,kind="withdrawn",ref=rid,requirement_ids=[rid])
            if not req["withdrawn"]:
                missing_claims = set(req["claim_ids"])-published_claims
                missing_artifacts = set(req["artifact_ids"])-published_artifacts
                missing_effects=set(req.get("effect_ids",[]))-published_effects
                missing_purposes = set(req["open_purposes"])-delivered_purposes[rid]
                optional={'claim':set(req.get('context_claim_ids',[])+req.get('product_claim_ids',[])),
                          'artifact':set(req.get('product_artifact_ids',[])),
                          'effect':set(req.get('product_effect_ids',[]))}
                own_context=any(t['disposition']=='accepted' and rid in t['requirement_ids']
                    and t.get('ref') in optional.get(t['kind'],()) for t in renderer.trace)
                own_hypothesis=any(t['kind']=='hypothesis' and t['disposition']=='accepted'
                    and t.get('semantic_reviewed') is True and rid in t['requirement_ids']
                    for t in renderer.trace)
                fulfilled = (any(claims[cid]["value"] is not None for cid in set(req["claim_ids"]) & published_claims)
                             or bool(set(req["artifact_ids"]) & published_artifacts)
                             or bool(set(req.get("effect_ids",[])) & published_effects)
                             or bool(delivered_purposes[rid]) or own_context or own_hypothesis)
                gap = req["gap"]
                if gap is None and reviewed_source_gaps[rid]:
                    gap={'status':'evidence_insufficient',
                         'reason':'原请求所需结果的当前来源证明不可核，不能以未核产品代替该结果。'}
                unbound_issue = bool(prepared) and any(not i.get('requirement_ids') for i in issues)
                complete = bool(fulfilled) and not (gap or missing_claims or missing_artifacts or missing_effects or missing_purposes or coverage_gaps[rid] or unbound_issue)
                if complete:
                    status,reason = "answered",""
                else:
                    reasons = [gap["reason"]] if gap else []
                    if unbound_issue: reasons.extend(i['reason'] for i in issues if not i.get('requirement_ids'))
                    reasons.extend(coverage_gaps[rid])
                    if missing_claims: reasons.append("缺少当前可核结果："+", ".join(sorted(missing_claims))+"。")
                    if missing_effects:reasons.append("缺少当前已核操作效果。")
                    if missing_artifacts: reasons.append("缺少当前可用产物："+", ".join(sorted(missing_artifacts))+"。")
                    if missing_purposes:
                        reasons.append("未交付所需开放内容："+", ".join(sorted(missing_purposes))+"。")
                        reasons.extend(open_reasons[rid] or ([issues[0]["reason"]] if issues else ["草案未提供对应片段。 "]))
                    status = "partial" if fulfilled else gap["status"] if gap else "not_computed" if missing_claims else "failed"
                    reason = " ".join(dict.fromkeys(reasons))
                    public_gaps.append((req,status,missing_purposes,coverage_gaps[rid],reason))
            outcomes.append({"requirement_id":rid,"source_turn":req["source_turn"],"status":status,"reason":reason})
        by_id={o['requirement_id']:o for o in outcomes}
        # Pure presentation reuses the exact accepted object. Its original
        # incomplete analysis cannot become complete through another prose
        # judgement; this is a projection of that object, not a new ledger.
        for req in active.values():
            baseline=req.get('answer_baseline')
            if not req.get('answer_style') or not baseline:continue
            source_ids=set(req['answer_style']['source_requirement_ids'])
            for original in baseline.get('requirement_outcomes',[]):
                current=by_id.get(original['requirement_id'])
                if current and original['requirement_id'] in source_ids and current['status']=='answered' and original['status']!='answered':
                    current.update(status=original['status'],reason=original['reason'])
        for rid,req in active.items():
            if not req.get('answer_style'):continue
            decision=decisions['style:'+rid]
            original_ids=req['answer_style']['source_requirement_ids']
            sources_ready=bool(req.get('answer_baseline')) or all(by_id[source]['status']=='answered' for source in original_ids)
            accepted=(decision['disposition']=='accept' and bool(renderer.body) and not req['gap']
                and sources_ready and not (prepared and any(not i.get('requirement_ids') for i in issues)))
            reason='' if accepted else req['gap']['reason'] if req['gap'] else decision['reason'] if decision['disposition']!='accept' else '原答案或完整改写尚未满足，风格要求未兑现。'
            outcomes.append({'requirement_id':rid,'source_turn':req['source_turn'],
                'status':'answered' if accepted else 'failed','reason':reason})
            renderer.add(None,part_id='style:'+rid,kind='style',ref=rid,requirement_ids=[rid],
                disposition='accepted' if accepted else 'unassessed' if decision['disposition']=='unassessed' else 'rejected',
                reason=reason,semantic_reviewed=bool(requires_review and accepted))
            renderer.trace[-1]['evidence_refs'] = list(decision.get('evidence_refs', []))
            if not accepted:
                public_gaps.append((req,'failed',set(),[],reason))
        renderer.add_requirement_gaps(public_gaps)
        payload = {"schema":SCHEMA,"session_id":host["session_id"],"turn_id":host["turn_id"],
                   "snapshot_digest":self.snapshot.digest,"draft_digest":raw_digest,"source_snapshot":host,
                   "body":renderer.body,"content_sha256":digest(renderer.body),"render_trace":renderer.trace,
                   "requirement_outcomes":outcomes,"audit_status":audit_status,"issues":issues,
                   "artifact_refs":[artifacts[aid] for aid in sorted(published_artifacts)]}
        if prepared: payload['submission_trace'] = draft['submission_trace']
        answer = AcceptedAnswer.create(payload)
        self._answer_cache = (raw_digest,answer)
        return answer
