"""One composition boundary for facts, consultation, open text and coverage.

This service has no tool executor, planner, storage or Provider transport. The
application owns receipt resolution, the one turn instance and durable commit.
"""
from copy import deepcopy
from .audit import review_parts, source_gap_products, AGGREGATE_KINDS, AUDIT_REQUEST_SCHEMA
from .contracts import AcceptedAnswer, ContractError, PreparedDraft, SCHEMA, PURPOSES, digest, parse_draft, text_unit_spans
from .deliveries import chart_publication_gap, formal_product_owners, product_admissions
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


def _assembly_origin(node):
    origin = node.get('text_origin')
    if origin is None:
        return None
    if 'source' in origin:
        return {'parent_part_id': origin['parent_part_id'], 'parent_sha256': origin['sha256'],
                **origin['source'],
                'unit_sha256': origin['substring_sha256'], 'text': origin['text']}
    return origin


class PublicationService:
    def __init__(self, snapshot, *, auditor=None, model_view_issue=None, rule_context=None,
                 prior_context=None, calculation_readbacks=None):
        self.snapshot = snapshot
        self.auditor = auditor
        self.prior_context = prior_context or {}
        self.calculation_readbacks = calculation_readbacks or {}
        from .review_rules import validate_rule_context
        self.rule_context = validate_rule_context(rule_context or {})
        self.model_view_issue = model_view_issue
        self._review_used = False
        self._answer_cache = None

    def _evaluate_review(self, request):
        from .live_review import scoped_request

        return review_parts(scoped_request(request), self.auditor)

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
        available_products = {'claim': claims, 'artifact': artifacts, 'effect': effects}
        admissions = prepared.product_admissions if prepared else None
        if admissions is None:
            admissions = product_admissions(requirements.values(), available_products)
        # Actual empirical context, independent of needs_analysis/input routing.
        from .review_contract import quantity_binding_context
        numeric_context=quantity_binding_context(host,requirements=list(active.values()),
            rule_context=self.rule_context)
        def inline_owners(cid, owners):
            allowed = set(owners)
            for rid in owners:
                req = active.get(rid, {})
                if req.get('answer_style') and req.get('answer_baseline'):
                    # A style citation of an already required business product
                    # keeps that original owner. It does not select a new
                    # optional product or grant the presentation a result.
                    allowed.update(source for source in req['answer_style']['source_requirement_ids']
                        if source in active and not active[source]['withdrawn'])
            return [rid for rid, roles in admissions.get(('claim', cid), {}).items()
                    if rid in allowed and 'inline' in roles
                    and (rid in owners or cid in active[rid]['claim_ids'])]

        def inline_products(bindings, owners):
            from .answer_references import selected_inline_claim_refs
            return [cid for cid in selected_inline_claim_refs(bindings) if inline_owners(cid, owners)]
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
        # Expand only authored ranges before freezing audit slots and coverage.
        expanded=sum(len(p.get('text_units',[None])) if isinstance(p,dict) else 1
                     for sec in draft['sections'] for p in sec['parts'])
        if expanded>256:
            raise ContractError('parts_size','展开原文单元后仍须遵守原256节点上限。')
        for si,section in enumerate(draft['sections']):
            parts=[]
            for pi,part in enumerate(section['parts']):
                if part.get('kind') == 'text' and 'runs' in part:
                    try:
                        from .answer_references import build_reference_catalog, compile_runs
                        compiled = compile_runs(part['runs'], build_reference_catalog(
                            [claims[ref] for ref in part.get('claim_refs', []) if ref in claims],
                            requirements=[requirements[rid] for rid in section['requirement_ids'] if rid in requirements],
                            rule_context=self.rule_context))
                        part = {key: value for key, value in part.items() if key != 'runs'}
                        part.update(text=compiled['text'], host_bindings=compiled['host_bindings'],
                                    inline_claim_refs=compiled['selected_claim_refs'])
                    except ContractError as exc:
                        parts.append({'kind': 'invalid', 'code': exc.code, 'reason': str(exc)})
                        continue
                if part.get('kind')=='text' and 'text_units' in part:
                    try:spans=text_unit_spans(part['text'],part['text_units'])
                    except ContractError as exc:
                        parts.append({'kind':'invalid','code':exc.code,'reason':str(exc)})
                        continue
                    for span in spans:
                        child={k:deepcopy(v) for k,v in part.items() if k not in {'text','text_units'}}
                        child.update(text=part['text'][span['start']:span['end']],
                            text_origin={'parent_part_id':f's{si}p{pi}','text':part['text'],
                                'sha256':digest(part['text']),'source':deepcopy(span),
                                'substring_sha256':digest(part['text'][span['start']:span['end']])})
                        if 'host_bindings' in part:
                            from .answer_references import slice_host_bindings, selected_inline_claim_refs
                            child['host_bindings'] = slice_host_bindings(part['text'], part['host_bindings'], span['start'], span['end'])
                            child['inline_claim_refs'] = selected_inline_claim_refs(child['host_bindings'])
                        parts.append(child)
                else:parts.append(part)
            section['parts']=parts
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
                    admitted = admissions.get((part['kind'], part['ref']), {})
                    owners = [rid for rid in rids if 'declared' in admitted.get(rid, ())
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
                        if 'host_bindings' in part:
                            from .answer_references import validate_host_bindings, selected_inline_claim_refs
                            try:
                                validated = validate_host_bindings({'claims':list(claims.values()),
                                    'requirements':list(active.values()), 'rule_context':self.rule_context}, node)
                                selected_inline = selected_inline_claim_refs(validated)
                                if part.get('inline_claim_refs', []) != selected_inline:
                                    raise ContractError('inline_selection', '行内结果选择与实际宿主绑定不同。')
                                node['inline_claim_refs'] = inline_products(validated, supported_rids)
                                if set(selected_inline) - set(node['inline_claim_refs']):
                                    raise ContractError('unbound_deliverable_ref', '行内结果越出本问展示范围。')
                            except ContractError as exc:
                                error = (exc.code, str(exc))
                        if error is None:
                            # Result quantities are mechanically bound before
                            # review. Isolated knowledge is only a proposal for
                            # that same mandatory review, never a proven exemption.
                            from .review_contract import quantity_atoms,unmeasured_knowledge_candidate
                            try:
                                # This input-scope check grants no acceptance.
                                # Current typed review below must judge knowledge/data
                                # obligations; unavailable review withholds this prose.
                                pending = quantity_atoms(numeric_context,node)
                                if pending and not unmeasured_knowledge_candidate(numeric_context,node):
                                    raise ContractError('unbound_text_quantity', '开放文字含未绑定数量，未进入语义审核。')
                            except ContractError as exc:
                                error = (exc.code, str(exc))
                            else:
                                open_parts.append(node)
                if error:
                    issues.append({"code":error[0],"reason":error[1],"part_id":pid,"requirement_ids":rids})
                    node["error"] = error[1]
                nodes.append(node)
        # Partial/revoked whole-answer prose has no independent current vote.
        # It enters the same once-review as new prose, with its exact original
        # identity. Facts are still carried independently through their owners.
        prior_nodes = {}
        for rid, req in active.items():
            previous = req.get('prior_delivery', {})
            for part in previous.get('text_parts', ()):
                key = (previous['answer_id'], part['part_id'])
                if key in prior_nodes:
                    prior_nodes[key]['requirement_ids'].append(rid)
                    continue
                node = {'kind':'text', 'part_id':'prior:'+key[0]+':'+key[1],
                        'requirement_ids':[rid], 'purpose':part['purpose'],
                        'text':part['rendered_text'], 'claim_refs':list(part.get('claim_refs', [])),
                        'host_bindings':deepcopy(part.get('host_bindings', [])),
                        'prior_answer_id':key[0], 'prior_part_id':key[1]}
                prior_nodes[key] = node
                nodes.append(node)
                open_parts.append(node)
        if len(open_parts) > 256:
            raise ContractError('parts_size', '当前开放文字与旧适用文字仍须遵守原256节点上限。')
        selections = {}
        for node in nodes:
            if node['kind'] in available_products and 'error' not in node:
                selections.setdefault((node['kind'], node['ref']), set()).update(node['requirement_ids'])
            elif node['kind'] == 'text' and 'error' not in node:
                # A compiled complete inline result is an explicit selection,
                # independent of the surrounding open prose's review outcome.
                for ref in node.get('inline_claim_refs', ()):
                    selections.setdefault(('claim', ref), set()).update(inline_owners(ref, node['requirement_ids']))
        product_owners = formal_product_owners(requirements.values(), available_products,
                                               selected=selections, admissions=admissions)
        products_by_owner = {rid: [] for rid in active}
        for (_, ref), owners in product_owners.items():
            for rid in owners:
                products_by_owner[rid].append(ref)

        def owners_for(kind, ref, requested):
            eligible = product_owners.get((kind, ref), ())
            return [rid for rid in requested if rid in eligible]

        def selected_node(node):
            if 'error' in node:
                return False
            return node['kind'] not in available_products or bool(
                owners_for(node['kind'], node['ref'], node['requirement_ids']))
        # Input isolation is not an exemption or a knowledge/data verdict.
        # New unresolved originals use the same once review as ordinary answers.
        # Coverage belongs to the original request, independently of the
        # model-selected deliveries. It uses the same single review dispatch.
        requests = {}
        prior_products = {rid: req.get('prior_delivery', {}).get('products', {}) for rid, req in active.items()}
        prior_refs = {rid: {ref for ids in products.values() for ref in ids}
                      for rid, products in prior_products.items()}
        historical_deliveries = [dict(deepcopy(req['prior_delivery']), requirement_id=rid)
                                 for rid, req in active.items() if req.get('prior_delivery')]
        inherited_continuations = {}
        readback_products = {}
        for rid, req in active.items():
            action = req.get('business_request', {})
            owner = action.get('owner_id')
            if (req.get('inherited_answer') or action.get('action') != 'continue_analysis'
                    or action.get('arguments', {}).get('task_id') not in (None, owner)
                    or any(req.get(key) for key in ('gap', 'gap_context', 'pending_deliveries'))):
                continue
            prior = active.get(owner, {})
            requested_claims = set()
            readbacks = self.calculation_readbacks.get(req['source_turn'], ())
            if readbacks:
                origins = {(answer_id, requirement_id) for answer_id, requirement_id, _ in readbacks}
                if len(origins) != 1:
                    continue  # Multiple original answers need an authored composition.
                answer_id, requirement_id = next(iter(origins))
                prior = active.get(requirement_id, {})
                if prior.get('inherited_answer', {}).get('answer_ref', {}).get('answer_id') != answer_id:
                    continue
                requested_claims = {ref for _, _, ref in readbacks}
            inherited = prior.get('inherited_answer')
            if (not inherited or inherited['business_requirement_id'] != owner
                    or inherited['requirement_id'] != prior['id']
                    or inherited['outcome']['status'] != 'answered'):
                continue
            retained = {(row['kind'], row['ref']) for row in inherited['support']}
            products = {kind: [] for kind in ('claim', 'artifact', 'effect')}
            for row in inherited['products']:
                kind, ref = row['kind'], row['ref']
                if (row['role'] == 'rendered' and (kind, ref) in retained
                        and (not requested_claims or (kind == 'claim' and ref in requested_claims))):
                    products[kind].append(ref)
            if requested_claims and not requested_claims.issubset(products['claim']):
                continue
            if any(products.values()):
                has_current_content = any(rid in node['requirement_ids'] for node in nodes)
                historical_deliveries.append({'answer_id': inherited['answer_ref']['answer_id'],
                    'requirement_id': prior['id'] if has_current_content else rid, 'products': products,
                    'outcome': {key: inherited['outcome'][key] for key in ('status', 'reason')}})
                # A readback-only reply can use the exact old products as its
                # delivery. An authored follow-up still needs its own support.
                if not has_current_content:
                    inherited_continuations[rid] = inherited
                    readback_products[rid] = products
        deferred = {cid for rid, req in active.items() if prior_refs[rid]
                    for cid in req.get('context_claim_ids', req['claim_ids'])}
        needed_now = {cid for part in open_parts for cid in part['claim_refs']}
        needed_now.update(ref for kind, ref in product_owners if kind == 'claim')
        deferred.difference_update(needed_now)
        for rid, req in active.items():
            if req.get('inherited_answer'):
                continue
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
                if req.get('execution_boundary'):row['execution_boundary']=deepcopy(req['execution_boundary'])
                context = req.get('context_claim_ids', req['claim_ids']) if not prior_refs[rid] else [
                    ref for ref in req['claim_ids'] if ref not in prior_refs[rid]]
                carried = readback_products.get(rid, {}).get('claim', [])
                row['claim_refs'] = list(dict.fromkeys(row['claim_refs'] + [ref for ref in context if ref not in deferred] + carried))
        request_parts = list(requests.values())
        if prepared:
            for part in request_parts:
                failed = [{key: deepcopy(issue[key]) for key in ('code', 'reason', 'path', 'part_id') if key in issue}
                    for issue in draft.get('issues', ())
                    if set(issue.get('requirement_ids', ())) & set(part['requirement_ids'])]
                if failed:
                    part['submission_issues'] = failed
        # Pure presentation may re-evaluate preservation/support, but cannot
        # invent a new operation or reclassify an already sealed old obligation.
        # These anchors come only from the actually selected, fresh baseline.
        style_baselines = [r['answer_baseline'] for r in active.values()
                           if r.get('answer_style') and r.get('answer_baseline')]
        for part in request_parts:
            anchors = []
            for baseline in style_baselines:
                originals = {r['id']:r for r in baseline['requirements']}
                for origin in baseline.get('obligation_origins', []):
                    rid = origin['requirement_id']
                    if (rid in part['requirement_ids'] and origin['source_turn'] == part.get('source_turn')
                            and originals[rid].get('source_request') == part['text']):
                        anchor = {k:deepcopy(origin[k]) for k in ('source','kind')}
                        if origin.get('products'):
                            anchor['products'] = origin['products']
                        if anchor not in anchors: anchors.append(anchor)
            if anchors: part['retained_obligations'] = anchors
        constraint_parts = [{"part_id":"constraint:"+rid,"kind":"constraint","purpose":"constraint",
            "requirement_ids":[rid],"claim_refs":[],"text":req["text"]}
            for rid,req in active.items() if req.get("answer_constraint")]
        style_parts = [{'part_id':'style:'+rid,'kind':'style','purpose':'style',
            'requirement_ids':[rid],'claim_refs':[],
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
            support = [node['part_id'] for node in open_parts if owners.intersection(node['requirement_ids'])]
            for rid in active:
                if rid in owners:
                    support.extend(products_by_owner[rid])
                    support.extend(ref for refs in readback_products.get(rid, {}).values() for ref in refs)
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
        from .presentation_scope import mechanical_settlements
        host_checks, review_requests = {}, []
        for part in request_parts:
            owners = [active[rid] for rid in part['requirement_ids']]
            settled, remainder = (mechanical_settlements(owners[0], list(claims.values()),
                set(products_by_owner[owners[0]['id']]) | prior_refs[owners[0]['id']], artifacts=artifacts.values(), effects=effects.values())
                if len(owners) == 1 and not part.get('retained_obligations')
                else ([], []))
            if len(owners) == 1 and not part.get('retained_obligations'):
                part['unsettled_ranges'] = remainder
                if remainder and (spans := owners[0].get('uncovered_request_spans')):
                    part['uncovered_request_spans'] = spans
            if settled:
                host_checks[part['part_id']] = settled
            if not settled or remainder:
                review_requests.append(part)
        audit_parts = open_parts + hypothesis_parts + review_requests + constraint_parts + style_parts
        if not audit_parts:
            decisions, audit_status = {}, 'not_applicable'
        elif not self.model_view_issue:
            if not self._review_used:
                self._review_used = True
                referenced = {cid for part in audit_parts for cid in part["claim_refs"]}
                # The host verifies receipt proofs; review consumes immutable values,
                # units, scope and limits without repeating the proof graph per cell.
                context_ids=referenced | {cid for r in active.values() for cid in r["claim_ids"] if cid not in deferred}
                context_ids.update(ref for kind, ref in product_owners if kind == 'claim')
                historical_refs = {kind: {ref for row in historical_deliveries for ref in row['products'][kind]}
                                   for kind in ('claim', 'artifact', 'effect')}
                context_ids.update(historical_refs['claim'])
                from .contracts import public_claim_target
                review_claims={cid:{k:(public_claim_target(c[k]) if k=='target' else deepcopy(c[k]))
                                   for k in ("id","label","value","unit","scope","limitations","target","derivation","basis_refs") if k in c}
                               for cid,c in claims.items() if cid in context_ids}
                from .answer_references import source_version_labels, build_reference_catalog
                # Keep complete host label provenance outside the lean model
                # evidence. Label origins must not depend on which quantities
                # this particular paragraph discusses; they grant no quantity.
                labels = {key:row for key,row in build_reference_catalog(
                    list(claims.values()), requirements=list(active.values())).items()
                    if row['kind'] in {'identifier','date','version'}}
                request = {"schema":AUDIT_REQUEST_SCHEMA,"snapshot_digest":self.snapshot.digest,
                           "draft_digest":raw_digest,"requirements":list(active.values()),
                           "claims":list(review_claims.values()),"parts":audit_parts,"rule_context":deepcopy(self.rule_context),
                           "claim_source_labels":{cid: sorted(source_version_labels(claim)) for cid,claim in claims.items()},
                           "reference_labels":labels,
                           "answer_context":{ "artifacts":[a for aid,a in artifacts.items() if ('artifact',aid) in product_owners
                                                  or aid in historical_refs['artifact']],
                               'unpublished_artifacts':[a for aid,a in artifacts.items()
                                   if chart_publication_gap(a)
                                   and any(aid in req.get('product_artifact_ids',[]) + req.get('artifact_ids',[]) for req in active.values())],
                                              "effects":[e for eid,e in effects.items() if ('effect',eid) in product_owners
                                                  or eid in historical_refs['effect']],
                                              "selected_products":[{'kind':kind,'ref':ref} for kind,ref in product_owners],
                                              "historical_delivery":historical_deliveries,
                                              "composition_claims":[c for cid,c in claims.items() if any(cid in r.get('context_claim_ids',r['claim_ids']) or cid in r['claim_ids'] for r in active.values())],
                                              "nodes":[n for n in nodes if selected_node(n)]}}
                request['prior_context'] = self.prior_context
                request['_result_context'] = numeric_context['_result_context']
                decisions, audit_status = self._evaluate_review(request)
            else:
                decisions = {p["part_id"]:{"disposition":"unassessed","reason":"本轮一次审核额度已使用，新片段未审核。"} for p in audit_parts}
                audit_status = "unavailable"
        else:
            decisions={p['part_id']:{'disposition':'unassessed','reason':self.model_view_issue['reason']} for p in audit_parts}
            audit_status='unavailable'
        # Host checks were never submitted for another semantic verdict.
        # They enter the same formal request trace and are fenced again by the
        # actual retained render trace below; there is no completion ledger.
        for part in request_parts:
            settled = host_checks.get(part['part_id'], [])
            if not settled:
                continue
            if part['part_id'] not in decisions:
                decisions[part['part_id']] = {'disposition':'accept', 'reason':'原机械义务由宿主核定。',
                    'evidence_refs':[], 'obligation_checks':[]}
            decision = decisions[part['part_id']]
            decision['obligation_checks'] = settled + decision.get('obligation_checks', [])
            decision['evidence_refs'] = list(dict.fromkeys(decision.get('evidence_refs', [])
                + [ref for check in settled for ref in check['support_refs']]))
        reviewed_parts = [node for node in nodes if node['kind'] == 'text' and node['part_id'] in decisions]
        reviewed_parts.extend(part for part in audit_parts if part['kind'] != 'text')
        for part in reviewed_parts:
            pid = part['part_id']
            decision = decisions[pid]
            for issue in ([decision['issue']] if 'issue' in decision else []) + decision.get('issues', []):
                issues.append({'part_id': pid, 'requirement_ids': part['requirement_ids'], **issue})
            if part['kind'] != 'text':
                continue
            correction = decision.get('correction')
            if correction and decision['disposition'] == 'accept':
                part['text'] = correction['text']
                part.pop('text_origin', None)
            if 'host_bindings' in decision:
                from .answer_references import validate_host_bindings
                part['host_bindings'] = deepcopy(decision['host_bindings'])
                validated = validate_host_bindings({'claims': list(claims.values()),
                    'requirements': list(active.values()), 'rule_context': self.rule_context}, part)
                part['inline_claim_refs'] = inline_products(validated, part['requirement_ids'])
        render_context_ids = {cid for r in active.values() for cid in r["claim_ids"] + r.get("context_claim_ids", [])}
        render_context = [c for cid, c in claims.items() if cid in render_context_ids]
        renderer = Renderer()
        renderer.bind_products([c for cid,c in claims.items() if ('claim',cid) in product_owners])
        published_claims, published_artifacts, published_effects = set(), set(), set()
        delivered_purposes = {rid:set() for rid in active}
        coverage_gaps = {rid:[] for rid in active}
        reviewed_missing_spans = {rid:[] for rid in active}
        reviewed_source_gaps = {rid:[] for rid in active}
        # The original business transaction fixes required state transitions.
        # Semantic decisions cannot add, remove or select these effects.
        from .requirements import require_business_effects
        for rid, requirement in active.items():
            if requirement.get('inherited_answer'):
                continue
            try: require_business_effects(requirement, effects.values())
            except ContractError as exc:
                coverage_gaps[rid].append(str(exc))
                issues.append({'code':exc.code,'reason':str(exc),'requirement_ids':[rid]})
        open_reasons = {rid:[] for rid in active}
        unreviewed_purposes = {rid:set() for rid in active}
        semantic_coverage = {rid for part in review_requests if decisions[part['part_id']]['disposition'] == 'accept'
                             for rid in part['requirement_ids']}
        for part in request_parts:
            decision = decisions[part['part_id']]
            if decision['disposition']=='reject' and not decision.get('issue'):
                for check in decision.get('obligation_checks',[]):
                    span=check['source']
                    if check['outcome']!='missing' or not 0<=span['start']<span['end']<=len(part['text']):
                        continue
                    for rid in part['requirement_ids']:
                        if active[rid].get('request_root') and not active[rid].get('pending_deliveries'):
                            reviewed_missing_spans[rid].append(part['text'][span['start']:span['end']])
                        if check['kind']=='result':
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
                reason=decision['reason'],semantic_reviewed=bool(part in review_requests and decision['disposition']=='accept'))
            if part['part_id'] in host_checks:
                renderer.trace[-1]['host_obligation_checks'] = deepcopy(host_checks[part['part_id']])
            renderer.trace[-1]['evidence_refs'] = list(decision.get('evidence_refs', []))
            if 'obligation_checks' in decision:
                renderer.trace[-1]['obligation_checks']=deepcopy(decision['obligation_checks'])
        for node in nodes:
            pid,kind,rids = node["part_id"],node["kind"],node["requirement_ids"]
            value, disposition, reason = None, "accepted", ""
            if kind in {'claim','artifact','effect'} and 'error' not in node:
                rids=owners_for(kind,node['ref'],rids)
                if rids:
                    rids=product_owners[(kind, node['ref'])]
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
                    published_claims.update(node.get('inline_claim_refs', []))
                    reason = decision['reason']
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
                        unreviewed_purposes[rid].add(node['purpose'])
            text_identity = ({"purpose": node["purpose"], "claim_refs": node["claim_refs"],
                              "semantic_reviewed": bool(disposition == "accepted"
                                  and decisions.get(pid, {}).get("disposition") == "accept"),
                              "source_turns":[active[r]["source_turn"] for r in rids]} if kind == "text" else {})
            origin = _assembly_origin(node) if kind == 'text' else None
            renderer.add(value,part_id=pid,kind=kind,ref=node.get("ref"),requirement_ids=rids,
                         disposition=disposition,reason=reason, text_origin=origin, **text_identity)
            if kind=='text':
                renderer.trace[-1]['host_bindings']=deepcopy(node.get('host_bindings', []))
                renderer.trace[-1]['inline_claim_refs']=list(node.get('inline_claim_refs', []))
                parent_trace=renderer.trace[-1]
                if 'prior_answer_id' in node:
                    parent_trace.update(prior_answer_id=node['prior_answer_id'], prior_part_id=node['prior_part_id'])
                for binding in node.get('host_bindings', []) if disposition=='accepted' else []:
                    selected_inline=inline_products([binding],rids)
                    if not selected_inline or parent_trace['start'] is None:continue
                    span=binding['source']
                    for cid in selected_inline:
                        renderer.trace.append({'part_id':pid+':inline:'+str(span['start']),
                            'kind':'claim','ref':cid,'requirement_ids':inline_owners(cid, rids),'disposition':'accepted','reason':'',
                            'start':parent_trace['start']+span['start'],'end':parent_trace['start']+span['end'],
                            'rendered_text':binding['literal'],'inline':True,'host_binding':deepcopy(binding)})
                if origin is not None:
                    parent_trace['text_origin'] = {key: value for key, value in origin.items() if key != 'text'}
                reviewed = decisions.get(pid, {})
                if disposition == 'accepted' and 'correction' in reviewed:
                    correction = reviewed['correction']
                    parent_trace['review_correction'] = {k: deepcopy(correction[k]) for k in ('source', 'original_sha256')}
                parent_trace.update(professional_proofs=deepcopy(reviewed.get('professional_proofs',[])),
                    professional_status=reviewed.get('professional_status','unassessed'),
                    semantic_sources=deepcopy(reviewed.get('semantic_sources',[])),
                    mechanical_sources=deepcopy(reviewed.get('mechanical_sources',{})))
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
        inline_delivered = {}
        for trace in renderer.trace:
            if trace.get('inline') and trace['disposition'] == 'accepted':
                inline_delivered.setdefault(trace['ref'], set()).update(trace['requirement_ids'])
        for cid,claim in claims.items():
            rids = product_owners.get(('claim',cid))
            inline = inline_delivered.get(cid)
            if rids and (cid not in published_claims or inline and not set(rids) <= inline):
                renderer.add_claim(claim, context=render_context, part_id="host:"+cid, ref=cid, requirement_ids=rids)
                published_claims.add(cid)
        for aid,artifact in artifacts.items():
            rids = product_owners.get(('artifact',aid))
            if rids and aid not in published_artifacts:
                renderer.add(artifact_text(artifact),part_id="host:"+aid,kind="artifact",ref=aid,requirement_ids=rids)
                published_artifacts.add(aid)
        for eid,effect in effects.items():
            rids = product_owners.get(('effect',eid))
            if rids and eid not in published_effects:
                renderer.add(effect_text(effect),part_id="host:"+eid,kind="effect",ref=eid,requirement_ids=rids);published_effects.add(eid)
        # Grouped facts enter the trace when Renderer materializes the body.
        # Coverage must consume that retained trace before deciding completion.
        retained_body = renderer.body
        delivered = {rid: {kind: set() for kind in available_products} for rid in active}
        for trace in renderer.trace:
            if trace['kind'] in available_products and trace['disposition'] == 'accepted' and trace.get('rendered_text'):
                for rid in trace['requirement_ids']:
                    delivered[rid][trace['kind']].add(trace['ref'])
        for part in request_parts:
            for check in decisions[part['part_id']].get('obligation_checks', []):
                if any(not any(ref in prior_refs[rid] or any(entry['ref'] == ref
                           for entry in inherited_continuations.get(rid, {}).get('products', []))
                           for rid in part['requirement_ids'])
                    and not any(trace['disposition'] == 'accepted' and trace.get('ref') == ref
                    and set(trace['requirement_ids']).intersection(part['requirement_ids'])
                    and trace.get('rendered_text') for trace in renderer.trace)
                       for ref in check['support_refs'] if ref in claims or ref in artifacts or ref in effects):
                    for rid in part['requirement_ids']:
                        coverage_gaps[rid].append('宿主已核产品未实际进入正式正文。')
        outcomes = []
        public_gaps = []
        for rid,req in requirements.items():
            if req.get('inherited_answer'):
                inherited = req['inherited_answer']
                outcomes.append(deepcopy(inherited['outcome']))
                renderer.add(None, part_id='inherited:'+rid, kind='inherited_requirement', ref=rid,
                    requirement_ids=[rid], reason='沿用同一原接受对象的未改变已完成义务。')
                renderer.trace[-1]['inherited_answer'] = deepcopy(inherited)
                continue
            if req.get('answer_style') and not req['withdrawn']:
                continue  # Whole-answer fulfilment follows the source outcomes.
            if req.get("answer_constraint") and not req["withdrawn"]:
                decision = decisions["constraint:"+rid]
                accepted = decision["disposition"] == "accept" and bool(retained_body)
                reason = decision["reason"] if not accepted else ""
                if not accepted and decision["disposition"] == "accept": reason = "完整答复尚未形成，约束未核。"
                outcomes.append({"requirement_id":rid,"source_turn":req["source_turn"],
                                 "status":"answered" if accepted else "failed","reason":reason})
                renderer.add(None,part_id="constraint:"+rid,kind="constraint",ref=rid,requirement_ids=[rid],
                    disposition="accepted" if accepted else "unassessed" if decision["disposition"] == "unassessed" else "rejected",
                    reason=reason,semantic_reviewed=bool(accepted))
                renderer.trace[-1]['evidence_refs'] = list(decision.get('evidence_refs', []))
                continue
            status,reason = "withdrawn","用户已撤回。"
            if req["withdrawn"] and not active:
                renderer.add(req["text"]+"：用户已撤回。",part_id="withdrawn:"+rid,kind="withdrawn",ref=rid,requirement_ids=[rid])
            if not req["withdrawn"]:
                previous = prior_products[rid]
                own = delivered[rid]
                missing_claims = set(req['claim_ids']) - own['claim'] - set(previous.get('claim', ()))
                missing_artifacts = set(req['artifact_ids']) - own['artifact'] - set(previous.get('artifact', ()))
                missing_effects = set(req.get('effect_ids', ())) - own['effect'] - set(previous.get('effect', ()))
                missing_purposes = (set() if rid in semantic_coverage else
                                    set(req["open_purposes"])-delivered_purposes[rid])
                optional={'claim':set(req.get('context_claim_ids',[])+req.get('product_claim_ids',[])),
                          'artifact':set(req.get('product_artifact_ids',[])),
                          'effect':set(req.get('product_effect_ids',[]))}
                own_context = any(refs & optional[kind] for kind, refs in own.items())
                own_hypothesis=any(t['kind']=='hypothesis' and t['disposition']=='accepted'
                    and t.get('semantic_reviewed') is True and rid in t['requirement_ids']
                    for t in renderer.trace)
                own_text = any(t['kind'] == 'text' and t['disposition'] == 'accepted'
                    and t.get('semantic_reviewed') is True and rid in t['requirement_ids'] for t in renderer.trace)
                fulfilled = (any(claims[cid]["value"] is not None for cid in set(req["claim_ids"]) & own['claim'])
                             or bool(set(req["artifact_ids"]) & own['artifact'])
                             or bool(set(req.get("effect_ids",[])) & own['effect'])
                             or bool(delivered_purposes[rid]) or own_text or own_context or own_hypothesis or bool(prior_refs[rid])
                             or (rid in semantic_coverage and rid in readback_products))
                gap = req["gap"]
                if gap is None and reviewed_source_gaps[rid]:
                    gap={'status':'evidence_insufficient',
                         'reason':'原请求所需结果的当前来源证明不可核，不能以未核产品代替该结果。'}
                complete = bool(fulfilled) and not (gap or missing_claims or missing_artifacts or missing_effects or missing_purposes or coverage_gaps[rid])
                if complete:
                    status,reason = "answered",""
                    if rid in inherited_continuations and not renderer.body:
                        # A verified readback still needs a visible, immutable
                        # reply to persist/export. Do not republish old detail
                        # or imply any new calculation or product was made.
                        inherited = inherited_continuations[rid]
                        from urllib.parse import urlencode
                        original_url = '/?' + urlencode({'session_id':host['session_id'],
                            'reply_id':inherited['reply_id']})
                        renderer.add('本轮没有新增结果。[查看原答的完整结果与图表]('+original_url+')。',
                            part_id='continuation:'+rid, kind='continuation', ref=rid,
                            requirement_ids=[rid], reason='准确原接受对象已通过当前继承核验。')
                        renderer.trace[-1]['answer_ref'] = deepcopy(inherited['answer_ref'])
                else:
                    reasons = [gap["reason"]] if gap else []
                    reasons.extend(coverage_gaps[rid])
                    if missing_claims: reasons.append("缺少当前可核结果："+", ".join(sorted(missing_claims))+"。")
                    if missing_effects:reasons.append("缺少当前已核操作效果。")
                    if missing_artifacts: reasons.append("缺少当前可用产物："+", ".join(sorted(missing_artifacts))+"。")
                    if missing_purposes:
                        reasons.append("未交付所需开放内容："+", ".join(sorted(missing_purposes))+"。")
                        reasons.extend(open_reasons[rid] or ([issues[0]["reason"]] if issues else ["草案未提供对应片段。 "]))
                    status = "partial" if fulfilled else gap["status"] if gap else "not_computed" if missing_claims else "failed"
                    reason = " ".join(dict.fromkeys(reasons))
                    displayed = dict(req, reviewed_missing_spans=reviewed_missing_spans[rid])
                    public_gaps.append((displayed,status,missing_purposes | unreviewed_purposes[rid],
                                        coverage_gaps[rid],reason))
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
            authored = [node for node in nodes if node['kind']=='text' and rid in node['requirement_ids']]
            content_ready = not authored or any(trace['kind']=='text' and trace['disposition']=='accepted'
                and rid in trace['requirement_ids'] and trace.get('rendered_text') for trace in renderer.trace)
            accepted=(decision['disposition']=='accept' and bool(renderer.body) and not req['gap']
                and sources_ready and content_ready)
            reason='' if accepted else req['gap']['reason'] if req['gap'] else decision['reason'] if decision['disposition']!='accept' else '原答案或完整改写尚未满足，风格要求未兑现。'
            outcomes.append({'requirement_id':rid,'source_turn':req['source_turn'],
                'status':'answered' if accepted else 'failed','reason':reason})
            renderer.add(None,part_id='style:'+rid,kind='style',ref=rid,requirement_ids=[rid],
                disposition='accepted' if accepted else 'unassessed' if decision['disposition']=='unassessed' else 'rejected',
                reason=reason,semantic_reviewed=bool(accepted))
            renderer.trace[-1]['evidence_refs'] = list(decision.get('evidence_refs', []))
            if not accepted:
                public_gaps.append((req,'failed',set(),[],reason))
        renderer.add_requirement_gaps(public_gaps, audit_status=audit_status,
                                     issue_code=(self.model_view_issue or {}).get('code'))
        payload = {"schema":SCHEMA,"session_id":host["session_id"],"turn_id":host["turn_id"],
                   "snapshot_digest":self.snapshot.digest,"draft_digest":raw_digest,"source_snapshot":host,
                   "body":renderer.body,"content_sha256":digest(renderer.body),"render_trace":renderer.trace,
                   "requirement_outcomes":outcomes,"audit_status":audit_status,"issues":issues,
                   "artifact_refs":[artifacts[aid] for aid in sorted(published_artifacts)],
                   "review_context":{"schema":AUDIT_REQUEST_SCHEMA,"rule_context":deepcopy(self.rule_context)}}
        from .live_review import PROTOCOL
        payload['review_context']['wire_protocol'] = PROTOCOL
        if prepared: payload['submission_trace'] = draft['submission_trace']
        answer = AcceptedAnswer.create(payload)
        self._answer_cache = (raw_digest,answer)
        return answer
