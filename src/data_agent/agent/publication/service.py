"""One composition boundary for facts, consultation, open text and coverage.

This service has no tool executor, planner, storage or Provider transport. The
application owns receipt resolution, the one turn instance and durable commit.
"""
from copy import deepcopy
from data_agent.agent.delivery_contracts import OPEN_KINDS
from data_agent.agent.publication.audit import review_parts, source_gap_products
from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
from .contracts import (AcceptedAnswer, ContractError, PreparedDraft, SCHEMA, PURPOSES, digest, encode,
                        strict_loads, text_unit_spans, prior_delivery_records, prior_delivery_products)
from .deliveries import chart_publication_gap
from .answer_references import selected_inline_claim_refs, slice_host_bindings
from .renderer import Renderer
from data_agent.agent.publication.live_review import analyze_literals, literal_identity, quantity_binding_context, unmeasured_knowledge_candidate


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
                 prior_context=None, retained_text=(), current_request_id=None, execution_texts=(), product_detail_paths=None,
                 quantity_refs=None, retained_presentation=(), retained_report_titles=()):
        from .contracts import HostSnapshot
        if not isinstance(snapshot, HostSnapshot):
            raise ContractError('snapshot_origin', '当前发布须消费域构造属主已核的快照。')
        self.retained_text = retained_text
        self.retained_presentation = deepcopy(retained_presentation)
        self.execution_texts = deepcopy(execution_texts)
        self.product_detail_paths = deepcopy(product_detail_paths)
        self.quantity_refs = quantity_refs
        self.snapshot = snapshot
        if current_request_id is not None and (not isinstance(current_request_id,str) or not current_request_id):
            raise ContractError('request_origin','规范请求身份须为实际非空字符串。')
        self.current_request_id = current_request_id
        self.auditor = auditor
        self.prior_context = deepcopy(prior_context or {})
        self.current_disclosure = self.prior_context.pop('current_disclosure', None)
        self.report_titles = self.prior_context.pop('deferred_report_titles', [])
        self._accepted_report_titles = {encode(row['binding']):row['context_sha256']
            for row in retained_report_titles if row.get('binding') in [item['binding'] for item in self.report_titles]
                and row.get('context_sha256')}
        from .review_rules import validate_rule_context
        self.rule_context = validate_rule_context(rule_context or {})
        self.model_view_issue = model_view_issue
        self._review_used = False
        self._answer_cache = None

    def _evaluate_review(self, request):
        from .live_review import scoped_request

        return review_parts(scoped_request(request), self.auditor)

    def publish(self, draft):
        if not isinstance(draft, PreparedDraft) or draft.snapshot_digest != self.snapshot.digest:
            raise ContractError('stale_terminal_products', '终稿与当前发布快照不同。')
        if draft.product_admissions is None or draft.product_owners is None:
            raise ContractError('request_product_owner', '终稿须有同一次准入的产品归属。')
        return self._compose(draft.as_dict(), digest(draft.encoded), draft.product_admissions,
                             draft.product_owners, draft.literal_evidence)

    def _compose(self, draft, raw_digest, admissions, pinned, literal_evidence=None):
        if self._answer_cache is not None and self._answer_cache[0] == raw_digest:
            return self._answer_cache[1]
        host = self.snapshot.as_dict()
        requirements = {r["id"]:r for r in host["requirements"]}
        active = {rid:r for rid,r in requirements.items() if not r["withdrawn"]}
        claims = {c["id"]:c for c in host["claims"]}
        artifacts = {a["id"]:a for a in host["artifacts"]}
        effects = {e["id"]:e for e in host.get("effects",[])}
        available_products = {'claim': claims, 'artifact': artifacts, 'effect': effects}
        # Actual empirical context, independent of needs_analysis/input routing.
        numeric_context=quantity_binding_context(host,requirements=list(active.values()),
            rule_context=self.rule_context, execution_texts=self.execution_texts, quantity_refs=self.quantity_refs)
        frozen = strict_loads(literal_evidence, max_bytes=len(literal_evidence.encode('utf-8'))) if literal_evidence else {}
        terminal_proofs = (frozen.get('parts', {}) if frozen.get('rules') == self.rule_context
            and frozen.get('quantities_sha256')==digest(encode(self.quantity_refs)) else {})
        text_proofs = {}
        inline_admissions = {}

        def admit_inline(owners):
            key = tuple(owners)
            if key in inline_admissions:
                return inline_admissions[key]
            allowed = set(owners)
            for rid in owners:
                req = active[rid]
                if req.get('answer_style') and req.get('answer_baseline'):
                    allowed.update(source for source in req['answer_style']['source_requirement_ids']
                        if source in active)
            inline_admissions[key] = {cid: eligible for (kind, cid), by_owner in admissions.items()
                if kind == 'claim' and (eligible := [rid for rid, roles in by_owner.items()
                    if rid in allowed and 'inline' in roles
                    and (rid in owners or cid in active[rid]['claim_ids'])])}
            return inline_admissions[key]

        product_owners = dict(pinned)
        pure_consultation = (host["mode"] == "consultation" and not host["uses_result_context"]
                             and not claims and not artifacts and not effects and not host.get('hypotheses'))
        issues, nodes, open_parts = [], [], []
        if self.model_view_issue:
            issues.append({"code":self.model_view_issue["code"],"reason":self.model_view_issue["reason"],"part_id":None})
        issues.extend(draft.get("issues", []))
        # Expand only authored ranges before freezing audit slots and coverage.
        expanded=sum(len(p.get('text_units',[None]))
                     for sec in draft['sections'] for p in sec['parts']
                     if isinstance(p,dict) and p.get('kind')=='text')
        expanded += sum(len(row.get('text_units',[None])) for row in draft.get('presentation', ()))
        if expanded>256:
            raise ContractError('parts_size','展开原文单元后仍须遵守原256节点上限。')
        for si,section in enumerate(draft['sections']):
            parts=[]
            for pi,part in enumerate(section['parts']):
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
                            child['host_bindings'] = slice_host_bindings(part['text'], part['host_bindings'], span['start'], span['end'])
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
                    if part['purpose'] == 'conditional_action' and all(
                            active[rid].get('gap_context', {}).get('next_step') == 'upload_dataset'
                            and not active[rid].get('claim_ids') for rid in rids):
                        continue  # The gap renderer owns the requested single action.
                    supported_rids = supported_open_goals(active,rids,part['purpose'],pure_consultation=pure_consultation)
                    if not supported_rids:
                        error = ("unrequested_purpose","片段不属于当前需求的开放交付。")
                    elif any(cid not in claims or not any(cid in active[rid].get("context_claim_ids",active[rid]["claim_ids"]) for rid in supported_rids)
                             for cid in part["claim_refs"]):
                        error = ("unbound_text_claim","开放片段引用不属于该目标的当前同范围解释证据。")
                    else:
                        node["requirement_ids"] = supported_rids
                        try:
                            identity = literal_identity(node)
                            evidence = terminal_proofs.get(identity) or analyze_literals(numeric_context, node)
                            inline = selected_inline_claim_refs(evidence[0])
                            eligible = admit_inline(supported_rids) if inline else {}
                            if not set(inline) <= eligible.keys():
                                raise ContractError('unbound_deliverable_ref', '行内结果越出本问展示范围。')
                            if evidence[2] and not unmeasured_knowledge_candidate(numeric_context, node):
                                raise ContractError('unbound_text_quantity', '开放文字含未绑定数量，未进入语义审核。')
                        except ContractError as exc:
                            error = (exc.code, str(exc))
                        else:
                            text_proofs[identity] = evidence
                            for ref in inline:
                                key = ('claim', ref)
                                owners = set(eligible[ref]).union(product_owners.get(key, ()))
                                product_owners[key] = [rid for rid in admissions[key] if rid in owners]
                            open_parts.append(node)
                if error:
                    issues.append({"code":error[0],"reason":error[1],"part_id":pid,"requirement_ids":rids})
                    node["error"] = error[1]
                nodes.append(node)
        # Retained historical text remains on its exact accepted answer and in
        # review context. A current semantic decision covers the current composition.
        if len(open_parts) > 256:
            raise ContractError('parts_size', '当前开放文字与旧适用文字仍须遵守原256节点上限。')
        # A correction can cite an independently selected claim. Its inline
        # trace keeps only the owners already admitted for this part and claim.
        part_inline_owners = {}
        for node in open_parts:
            original_inline = set(selected_inline_claim_refs(node.get('host_bindings', ())))
            part_inline_owners[node['part_id']] = {
                cid: owners if cid in original_inline else
                    [rid for rid in owners if rid in product_owners.get(('claim', cid), ())]
                for cid, owners in admit_inline(node['requirement_ids']).items()}
        products_by_owner = {rid: [] for rid in active}
        for (_, ref), owners in product_owners.items():
            for rid in owners:
                products_by_owner[rid].append(ref)

        selected_nodes = {}
        for node in nodes:
            if node['kind'] in available_products and 'error' not in node:
                owners = product_owners.get((node['kind'], node['ref']), ())
                selected_nodes[node['part_id']] = owners if set(node['requirement_ids']).intersection(owners) else ()
        render_ids = {cid for req in active.values() for cid in req['claim_ids'] + req.get('context_claim_ids', [])}
        render_context = [claim for cid, claim in claims.items() if cid in render_ids]
        renderer = Renderer(product_detail_paths=self.product_detail_paths,method_members=self.snapshot._method_members)
        renderer.bind_products(claim for cid, claim in claims.items() if ('claim', cid) in product_owners)

        chart_verdicts = None
        def add_product(target, kind, ref, pid, owners):
            if kind=='artifact' and chart_verdicts is not None and ref in chart_verdicts:
                decision=chart_verdicts[ref]
                if decision['disposition']!='accept':
                    target.add(None,part_id=pid,kind=kind,ref=ref,requirement_ids=owners,
                        disposition='unassessed' if decision['disposition']=='unassessed' else 'rejected',
                        reason=decision['reason'])
                    return
            target.add_product(kind, available_products[kind][ref], context=render_context,
                               part_id=pid, requirement_ids=owners)

        def add_remaining(target, displayed, inline):
            for kind, products in available_products.items():
                for ref in products:
                    owners = product_owners.get((kind, ref))
                    partial = kind == 'claim' and ref in inline and not set(owners or ()) <= inline[ref]
                    if owners and (ref not in displayed[kind] or partial):
                        add_product(target, kind, ref, 'host:'+ref, owners)
                        displayed[kind].add(ref)

        def add_prior_links(target):
            from urllib.parse import urlencode
            carried_answers = {}
            for rid, req in active.items():
                for prior in prior_delivery_records(req):
                    readback = req.get('business_request', {}).get('arguments', {}).get('readback')
                    if readback and not any(rid in product_owners.get((kind, ref), ())
                            for kind, refs in prior['products'].items() for ref in refs):
                        continue
                    if prior.get('reply_id'):
                        carried_answers.setdefault(prior['answer_id'], (prior, []))[1].append(rid)
            for aid, (prior, owners) in carried_answers.items():
                original_url = '/?' + urlencode({'session_id': host['session_id'], 'reply_id': prior['reply_id']})
                target.add('[查看已交付的结果与口径](' + original_url + ')。',
                           part_id='prior_delivery:' + aid, kind='continuation', ref=aid,
                           requirement_ids=list(dict.fromkeys(owners)))
                target.trace[-1]['answer_ref'] = deepcopy(prior['answer_ref'])

        def add_text(target, node, *, value, reason='', disposition='accepted', reviewed=False):
            origin = _assembly_origin(node)
            target.add(value, part_id=node['part_id'], kind='text', ref=node.get('ref'),
                       requirement_ids=node['requirement_ids'], disposition=disposition, reason=reason,
                       purpose=node['purpose'], claim_refs=node['claim_refs'], semantic_reviewed=reviewed,
                       source_turns=[active[rid]['source_turn'] for rid in node['requirement_ids']],
                       text_origin=origin)
            return origin

        from .answer_references import quantity_members
        def add_reference_context(target, node, bindings):
            members=quantity_members(bindings)
            for cid in dict.fromkeys(row['claim_id'] for row in members):
                if cid in claims and (('claim',cid) not in product_owners or any(
                        claims[cid].get('target',{}).get(key) is not None for key in ('curve_point','transform_method','ranking_method','segmentation_method','time_series_method','attribution_method','funnel_method','ab_method'))):
                    target.add_reference_context(claims[cid],[row for row in members if row['claim_id']==cid],
                        source_part_id=node['part_id'],requirement_ids=node['requirement_ids'])
        # Input isolation is not an exemption or a knowledge/data verdict.
        # New unresolved originals use the same once review as ordinary answers.
        # Coverage belongs to the original request, independently of the
        # model-selected deliveries. It uses the same single review dispatch.
        requests = {}
        prior_products = {rid: prior_delivery_products(req) for rid, req in active.items()}
        prior_refs = {rid: {ref for ids in products.values() for ref in ids}
                      for rid, products in prior_products.items()}
        historical_deliveries = [dict(deepcopy(prior), requirement_id=rid)
                                 for rid, req in active.items() for prior in prior_delivery_records(req)]
        deferred = {cid for rid, req in active.items() if prior_refs[rid]
                    for cid in req.get('context_claim_ids', req['claim_ids'])}
        needed_now = {cid for part in open_parts for cid in part['claim_refs']}
        needed_now.update(ref for kind, ref in product_owners if kind == 'claim')
        deferred.difference_update(needed_now)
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
                if req.get('execution_boundary'):row['execution_boundary']=deepcopy(req['execution_boundary'])
                if req.get('obligation_origins'):
                    row.setdefault('bound_obligations',[]).extend(deepcopy(req['obligation_origins']))
                context = req.get('context_claim_ids', req['claim_ids']) if not prior_refs[rid] else [
                    ref for ref in req['claim_ids'] if ref not in prior_refs[rid]]
                carried = prior_products[rid].get('claim', [])
                row['claim_refs'] = list(dict.fromkeys(row['claim_refs'] + [ref for ref in context if ref not in deferred] + carried))
        request_parts = list(requests.values())
        if 'submission_trace' in draft:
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
                for origin in baseline.get('obligation_origins', []):
                    rid = origin['requirement_id']
                    if (rid in part['requirement_ids'] and origin['source_turn'] == part.get('source_turn')
                            and origin['source_request'] == part['text']):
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
        prior_charts={ref for members in prior_products.values() for ref in members.get('artifact',())}
        from data_agent.agent.publication.facts import chart_review_presentation
        chart_parts=[{'part_id':'chart:'+ref,'kind':'constraint','purpose':'chart_presentation',
            'requirement_ids':list(owners),'claim_refs':[],
            'text':artifacts[ref]['target']['chart_binding']['presentation']['title'] or '图内文字与数据（未设置标题）',
            'chart_presentation':chart_review_presentation(artifacts[ref]),
            'chart_artifact':{'ref':ref,**{key:deepcopy(artifacts[ref]['target'][key]) for key in
                ('dataset','parameters','data_identities')},
                **{key:artifacts[ref]['target']['chart_binding'][key] for key in ('metadata_ref','metadata_sha256')}}}
            for (kind,ref),owners in product_owners.items() if kind=='artifact' and ref not in prior_charts
            and artifacts[ref].get('type')=='chart']
        retained_charts={row['artifact']['id']:row for row in self.retained_presentation
            if row.get('purpose')=='chart_presentation'}
        for part in chart_parts:
            ref=part['chart_artifact']['ref']
            prior=retained_charts.get(ref)
            if (prior is not None and prior['artifact']==artifacts[ref]
                    and set(prior['requirement_ids'])==set(part['requirement_ids'])):
                part['_retained_chart_presentation']=True
        scale_groups = {}
        for (kind, ref), owners in product_owners.items():
            if kind != 'claim':
                continue
            declaration = claims[ref].get('target', {}).get('source_scale_declaration')
            path = claims[ref]['basis_refs'][0]['result_path']
            if declaration is None or not (path == ['points'] or len(path)==3 and path[0]=='points' and path[-1]=='y'):
                continue
            key = digest(encode(declaration))
            group = scale_groups.setdefault(key, {'declaration': declaration, 'claims': [], 'owners': set()})
            group['claims'].append(ref)
            group['owners'].update(owners)
        carried_scales = {encode(declaration): row['answer_id']
            for row in self.prior_context.get('accepted_answers', ())
            for declaration in row.get('accepted_source_scales', ())}
        scale_parts, carried_scale_parts = [], []
        for key, group in scale_groups.items():
            declaration = group['declaration']
            source = declaration['source_ref']
            if encode(declaration) in carried_scales:
                carried_scale_parts.append({'part_id': 'source_scale:'+key,
                    'requirement_ids': sorted(group['owners']), 'claim_refs': group['claims'],
                    'declaration': declaration, 'answer_id': carried_scales[encode(declaration)]})
                continue
            originals = {req.get('source_request', req['text']) for req in active.values()
                if req['source_turn'] == source['message_ref']}
            if len(originals) != 1:
                raise ContractError('source_scale_origin', '尺度声明的完整规范原文未供本次审核。')
            original = originals.pop()
            if digest(original) != source['sha256']:
                raise ContractError('source_scale_origin', '尺度声明原文摘要不一致。')
            scale_parts.append({'part_id': 'source_scale:'+key, 'kind': 'constraint',
                'purpose': 'source_scale_declaration', 'requirement_ids': sorted(group['owners']),
                'claim_refs': group['claims'], 'source_scale_declaration': deepcopy(declaration),
                'text': original[source['start']:source['end']]})
        # Facts required by an active owner are always rendered below, even if
        # the model omits their nodes. Context-only facts are not public support.
        carried_for_request = {}
        for part in request_parts + constraint_parts + style_parts + chart_parts + scale_parts:
            owners = set(part['requirement_ids'])
            for rid in part['requirement_ids']:
                requirement = active[rid]
                transition = requirement.get('business_request', {})
                business = requirement.get('business_context', {}).get('owner_id')
                if (part['kind'] == 'request' and business and transition.get('action') == 'continue_analysis'
                        and not transition.get('arguments', {}).get('obligations')
                        and not (prior_refs[rid] or requirement['claim_ids'] or requirement.get('pending_deliveries'))):
                    carried_for_request[part['part_id']] = {
                        ref for other, old in active.items()
                        if old['source_turn'] != requirement['source_turn']
                        and old.get('business_context', {}).get('owner_id') == business
                        for ref in prior_refs[other]}
            if part['kind']=='constraint':
                source_turns={active[rid]['source_turn'] for rid in owners}
                owners.update(rid for rid,req in active.items() if req['source_turn'] in source_turns)
            for rid in part['requirement_ids']:
                owners.update(active[rid].get('answer_style', {}).get('source_requirement_ids', []))
            support = [node['part_id'] for node in open_parts if owners.intersection(node['requirement_ids'])]
            for rid in active:
                if rid in owners:
                    support.extend(products_by_owner[rid])
                    support.extend(sorted(prior_refs[rid]))
            support.extend(sorted(carried_for_request.get(part['part_id'], ())))
            part['support_refs'] = list(dict.fromkeys(support))
            if part.get('request_root'):
                # A missing proof can explain an original result failure. It
                # cannot supply a value or define a new required result.
                part['support_refs'].extend(dict.fromkeys(product['id']
                    for rid in part['requirement_ids']
                    for product in source_gap_products(active[rid])))
        hypothesis_parts = []
        retained_hypotheses = {p['part_id'] for p in self.retained_text if p['kind']=='hypothesis'}
        retained_hypotheses.update(part['part_id'] for requirement in active.values()
            for prior in prior_delivery_records(requirement) for part in prior.get('text_parts', ())
            if part['kind']=='hypothesis')
        for candidate in host.get('hypotheses', []):
            if candidate['part_id'] in retained_hypotheses:
                continue
            owners = [rid for rid, r in active.items() if r.get('business_context', {}).get('owner_id') == candidate['business_requirement_id']]
            if owners:
                hypothesis_parts.append(dict(deepcopy(candidate), requirement_ids=owners))
        presentation_rows, presentation_parts = [], []
        from .renderer import presentation_slots
        proposals = list(draft.get('presentation', ()))
        proposed_slots = {row['slot'] for row in proposals}
        default_presentation_issues = []
        selected_slots = {str(i):{'kind':kind,'ref':ref} for i,(kind,ref) in enumerate(product_owners)}
        reference_members=[];reference_owners={}
        for node in open_parts:
            for member in quantity_members(text_proofs[literal_identity(node)][0]):
                if member not in reference_members:reference_members.append(member)
                owners=reference_owners.setdefault(member['claim_id'],[])
                owners.extend(rid for rid in node['requirement_ids'] if rid not in owners)
        positions=presentation_slots(host, selected_slots, identity=self.snapshot.digest,
            product_detail_paths=self.product_detail_paths,reference_members=reference_members,
            method_members=self.snapshot._method_members)
        readonly={position['slot'] for position in positions if position.get('readonly')}
        if any(row.get('readonly') or row['slot'] in readonly or row.get('role')=='execution_data' for row in proposals):
            raise ContractError('readonly_execution_data','实际执行数据只由宿主提供，终稿不能改写或拼接。')
        retained_positions={encode(row['source_binding']):row for row in self.retained_presentation if 'source_binding' in row}
        for position in positions:
            if not position.get('open_default') or position['slot'] in proposed_slots:
                continue
            owner = position['owner']
            owners = list(product_owners.get((owner['kind'],owner['ref']),
                reference_owners.get(owner['ref'],()) if owner['kind']=='claim' else ()))
            text = position['original_text']
            if not text:
                continue
            try:
                if not position.get('readonly') and len(text)>12000:
                    raise ContractError('presentation_size','开放默认文字超过原单项容量。')
                refs = [owner['ref']] if owner['kind']=='claim' else []
                part = {'part_id':'default:'+position['slot'],'kind':'text','purpose':'limitation',
                        'text':text,'requirement_ids':owners,'claim_refs':refs,'host_bindings':[]}
                if not position.get('readonly') and analyze_literals(numeric_context,part)[2]:
                    raise ContractError('unbound_text_quantity','开放默认文字含未绑定数量。')
                row=dict(deepcopy(position),text=text,requirement_ids=owners,claim_refs=refs,host_bindings=[])
                if position.get('readonly'):
                    prior=retained_positions.get(encode(position['source_binding']))
                    if prior is not None and prior.get('text')==text:row['_retained_execution_data']=True
                proposals.append(row)
            except ContractError as exc:
                default_presentation_issues.append((owners,exc.code))
        hypothesis_owners = {part['part_id']:part['requirement_ids'] for part in hypothesis_parts}
        for row in proposals:
            owner = row['owner']
            if 'requirement_id' in owner:
                owners = [owner['requirement_id']] if owner['requirement_id'] in active else []
            elif owner.get('kind')=='hypothesis':
                owners = hypothesis_owners.get(owner['ref'], ())
            else:
                owners = product_owners.get((owner['kind'],owner['ref']),
                    reference_owners.get(owner['ref'],()) if owner['kind']=='claim' else ())
            if not owners:
                continue
            row = dict(deepcopy(row), requirement_ids=list(owners))
            presentation_rows.append(row)
            spans = (text_unit_spans(row['text'],row['text_units']) if 'text_units' in row else
                     [{'start':0,'end':len(row['text'])}])
            for number,span in enumerate(spans):
                presentation_parts.append({'part_id':'presentation:'+row['slot']+':'+str(number),
                    'kind':'constraint','purpose':'product_presentation',
                    'text':row['text'][span['start']:span['end']], 'requirement_ids':list(owners),
                    'claim_refs':list(row['claim_refs']),
                    'support_refs':[owner['ref']] if 'ref' in owner else list(owners),
                    'presentation_position':{key:deepcopy(row[key]) for key in
                        ('slot','owner','path','role','original_text','readonly','source_binding') if key in row},
                    'presentation_source':dict(span,sha256=digest(row['text']))})
                if row.get('_retained_execution_data'):
                    presentation_parts[-1]['_retained_execution_data']=True
        for part in request_parts:
            part['support_refs'].extend(p['part_id'] for p in hypothesis_parts if set(p['requirement_ids']).intersection(part['requirement_ids']))
        from .continuation_view import remaining_request_ranges
        from .presentation_scope import mechanical_settlements
        host_checks, carried_checks, review_requests = {}, {}, []
        for part in request_parts:
            owners = [active[rid] for rid in part['requirement_ids']]
            settled, remainder = (mechanical_settlements(owners[0], list(claims.values()),
                set(products_by_owner[owners[0]['id']]) | prior_refs[owners[0]['id']], artifacts=artifacts.values(), effects=effects.values())
                if len(owners) == 1 and not part.get('retained_obligations')
                else ([], []))
            pid = part['part_id']
            if settled:
                host_checks[pid] = settled
            if len(owners) == 1:
                previous = []
                for prior in prior_delivery_records(owners[0]):
                    text_ids = {part.get('part_id') for part in prior.get('text_parts', ())}
                    for check in prior.get('obligation_checks', ()):
                        # A prior missing result is not a settlement of new
                        # actual evidence produced while continuing the work.
                        if check['outcome']=='missing' or not check['support_refs']:
                            continue
                        # Stored segment IDs belong to the old answer. The
                        # current trace names its exact retained reply link.
                        support = list(dict.fromkeys('prior_delivery:' + prior['answer_id'] if ref in text_ids else ref
                                                     for ref in check['support_refs']))
                        previous.append(dict(check, support_refs=support))
                if previous and not settled:
                    carried_checks[pid] = previous
                    remainder = remaining_request_ranges(part['text'], previous)
                    part.pop('retained_obligations', None)
                if not part.get('retained_obligations'):
                    part['unsettled_ranges'] = remainder
                    if remainder and (spans := owners[0].get('uncovered_request_spans')):
                        part['uncovered_request_spans'] = spans
            if not (settled or pid in carried_checks) or remainder:
                review_requests.append(part)
        proposal_parts=[]
        for original in review_requests:
            for duty in original.get('bound_obligations',()):
                delivery=duty.get('proposed_delivery')
                if delivery is None:continue
                pid='business_obligation:'+delivery['id']
                duty['proposal_part_id']=pid
                scope=deepcopy(delivery['scope'])
                if delivery['kind']=='operation':
                    # Full arguments already belong to the canonical action;
                    # actual products carry them once. This is semantic intent.
                    action=scope.pop('operation')
                    scope['operation_action']=action['action']
                proposal_parts.append({'part_id':pid,'kind':'request','purpose':'business_obligation',
                    'text':original['text'][duty['source']['start']:duty['source']['end']],
                    'requirement_ids':list(original['requirement_ids']),
                    'claim_refs':[ref for ref in duty.get('products',()) if ref in claims],
                    'support_refs':list(duty.get('products',())),
                    'business_obligation':{'kind':delivery['kind'],'scope':scope}})
        title_context=digest(encode([self.snapshot.digest,
            [node for node in nodes if 'error' not in node and selected_nodes.get(node['part_id'],True)],
            open_parts,presentation_rows]))
        report_parts=[{'part_id':'report-title:'+row['binding']['receipt_id'],'kind':'constraint','purpose':'report_title',
            'text':row['binding']['title'],'requirement_ids':[row['binding']['requirement_id']],'claim_refs':[],
            'support_refs':[row['binding']['requirement_id']],
            'report_title_binding':deepcopy(row['binding']),'report_source':deepcopy(row['source'])}
            for row in self.report_titles if row['binding']['requirement_id'] in active]
        audit_parts = open_parts + hypothesis_parts + review_requests + proposal_parts + constraint_parts + style_parts + [part for part in chart_parts if not part.get('_retained_chart_presentation')] + scale_parts + [
            part for part in presentation_parts if not part.get('_retained_execution_data')]
        audit_parts += [part for part in report_parts
            if self._accepted_report_titles.get(encode(part['report_title_binding']))!=title_context]
        from .deliveries import catalogue
        hypothesis_catalogue = catalogue(list(claims.values())) if hypothesis_parts and not self.model_view_issue else []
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
                candidate = deepcopy(renderer)
                candidate.bind_presentation(presentation_rows)
                candidate.bind_products(claim for cid,claim in claims.items() if ('claim',cid) in product_owners)
                candidate_products = {kind: set() for kind in available_products}
                selected = [node for node in nodes if 'error' not in node and selected_nodes.get(node['part_id'], True)]
                for node in selected:
                    kind, pid = node['kind'], node['part_id']
                    if kind == 'text':
                        add_text(candidate, node, value=node['text'])
                        if candidate.trace[-1]['disposition']=='accepted' and candidate.trace[-1].get('rendered_text'):
                            add_reference_context(candidate,node,node.get('host_bindings',[]))
                    elif node['ref'] not in candidate_products[kind]:
                        add_product(candidate, kind, node['ref'], pid, selected_nodes[pid])
                        candidate_products[kind].add(node['ref'])
                add_remaining(candidate, candidate_products, {})
                add_prior_links(candidate)
                request = {"schema":AUDIT_REQUEST_SCHEMA,"snapshot_digest":self.snapshot.digest,
                           "_hypothesis_catalogue":hypothesis_catalogue,
                           "draft_digest":raw_digest,"requirements":list(active.values()),
                           "hypothesis_execution_contexts":{reference: deepcopy(host['hypothesis_execution_contexts'][reference])
                               for reference in {p['execution_context_ref'] for p in hypothesis_parts
                                                 if p.get('execution_context_ref') is not None}},
                           "claims":list(review_claims.values()),"parts":audit_parts,"rule_context":deepcopy(self.rule_context),
                            "execution_texts":deepcopy(self.execution_texts),
                           "_presentation_proposals":{row['slot']:row['text'] for row in presentation_rows},
                           "claim_source_labels":{cid: sorted(source_version_labels(claim)) for cid,claim in claims.items()},
                           "reference_labels":labels,
                           "answer_context":{ "artifacts":[a for aid,a in artifacts.items() if ('artifact',aid) in product_owners
                                                  or aid in historical_refs['artifact']],
                               'unpublished_artifacts':[a for aid,a in artifacts.items()
                                   if chart_publication_gap(a)
                                   and any(aid in req.get('product_artifact_ids',[]) + req.get('artifact_ids',[]) for req in active.values())],
                                              "effects":[e for eid,e in effects.items() if ('effect',eid) in product_owners
                                                  or eid in historical_refs['effect']],
                                              "selected_products":[{'kind':kind,'ref':ref,'requirement_ids':owners}
                                                                   for (kind, ref), owners in product_owners.items()],
                                              "historical_delivery":historical_deliveries,
                                              "rendered_candidate":candidate.body,
                                              "nodes":selected}}
                request['prior_context'] = self.prior_context
                if self.current_disclosure is not None:
                    request['current_disclosure'] = deepcopy(self.current_disclosure)
                request['_result_context'] = numeric_context['_result_context']
                request['_quantity_refs'] = self.quantity_refs
                request['_request_id'] = self.current_request_id
                request['_text_evidence'] = text_proofs
                decisions, audit_status = self._evaluate_review(request)
            else:
                decisions = {p["part_id"]:{"disposition":"unassessed","reason":"本轮一次审核额度已使用，新片段未审核。"} for p in audit_parts}
                audit_status = "unavailable"
        else:
            decisions={p['part_id']:{'disposition':'unassessed','reason':self.model_view_issue['reason']} for p in audit_parts}
            audit_status='unavailable'
        for part in chart_parts:
            if part.get('_retained_chart_presentation'):
                decisions[part['part_id']]={'disposition':'accept',
                    'reason':'同一规则、披露范围及准确图原件的原审核决定保留。'}
        for part in presentation_parts:
            if part.get('_retained_execution_data'):
                decisions[part['part_id']]={'disposition':'accept','reason':'同份披露范围与准确执行原件的原接受内容保留。',
                    'evidence_refs':list(part['support_refs'])}
        for part in report_parts:
            if self._accepted_report_titles.get(encode(part['report_title_binding']))==title_context:
                decisions[part['part_id']]={'disposition':'accept','reason':'同份规则、披露材料与准确导出原件的原标题决定保留。',
                    'evidence_refs':list(part['support_refs'])}
            elif decisions[part['part_id']]['disposition']=='accept' and not decisions[part['part_id']].get('issue'):
                self._accepted_report_titles[encode(part['report_title_binding'])]=title_context
        # Host checks were never submitted for another semantic verdict.
        # They enter the same formal request trace and are fenced again by the
        # actual retained render trace below; there is no completion ledger.
        for part in request_parts:
            pid = part['part_id']
            settled = host_checks.get(pid, []) + carried_checks.get(pid, [])
            if not settled:
                continue
            if part['part_id'] not in decisions:
                decisions[part['part_id']] = {'disposition':'accept', 'reason':'原机械义务由宿主核定。',
                    'evidence_refs':[], 'obligation_checks':[]}
            decision = decisions[part['part_id']]
            decision['obligation_checks'] = sorted(settled + decision.get('obligation_checks', []),
                                                   key=lambda check: check['source']['start'])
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
                part['host_bindings'] = deepcopy(decision['host_bindings'])
        published = {kind: set() for kind in available_products}
        delivered_purposes = {rid:set() for rid in active}
        coverage_gaps = {rid:[] for rid in active}
        for part in report_parts:
            decision=decisions[part['part_id']]
            accepted=decision['disposition']=='accept' and not decision.get('issue')
            renderer.add(None,part_id=part['part_id'],kind='constraint',purpose='report_title',
                requirement_ids=part['requirement_ids'],claim_refs=[],
                disposition='accepted' if accepted else decision['disposition'],reason=decision['reason'],
                semantic_reviewed=not bool(decision.get('issue')))
            renderer.trace[-1].update(report_title_binding=deepcopy(part['report_title_binding']),
                report_context_sha256=title_context,proposed_text=part['text'])
            if not accepted:
                coverage_gaps[part['requirement_ids'][0]].append('报告标题尚未核准；原导出未交付，原分析与完整依据保留。')
        for owners,code in default_presentation_issues:
            for rid in owners:coverage_gaps[rid].append('必要原因文字未核，保留实际数量与状态：'+code+'。')
        chart_verdicts={part['part_id'][len('chart:'):]:decisions[part['part_id']] for part in chart_parts}
        accepted_presentation = []
        for row in presentation_rows:
            parts = [part for part in presentation_parts if part['presentation_position']['slot']==row['slot']]
            accepted = all(decisions[part['part_id']]['disposition']=='accept' for part in parts)
            if accepted:
                accepted_presentation.append(row)
            for part in parts:
                decision = decisions[part['part_id']]
                renderer.add(None, part_id=part['part_id'], kind='constraint',
                    requirement_ids=part['requirement_ids'], purpose='product_presentation',
                    claim_refs=part['claim_refs'],
                    disposition='accepted' if accepted else decision['disposition'] if decision['disposition']!='accept' else 'not_retained',
                    reason=decision['reason'], semantic_reviewed=not bool(decision.get('issue')))
                renderer.trace[-1].update(presentation_position=deepcopy(part['presentation_position']),
                    presentation_source=deepcopy(part['presentation_source']), proposed_text=part['text'])
                if part is parts[0]:
                    renderer.trace[-1]['presentation_text'] = row['text']
            if not accepted:
                for rid in row['requirement_ids']:
                    # Execution data is an actual proposed member. The once
                    # original-request vote decides whether its omission is a
                    # missing duty; optional metadata adds no new obligation.
                    if row.get('readonly'):continue
                    coverage_gaps[rid].append('本次开放默认文字未核定，保留实际数量、状态与必要限制。' if row.get('open_default') else
                        '本次呈现文字未核定，保留宿主原文字及全部事实和限制。')
        renderer.bind_presentation(accepted_presentation)
        renderer.bind_products(claim for cid,claim in claims.items() if ('claim',cid) in product_owners)
        for part in chart_parts:
            decision=decisions[part['part_id']]
            if decision['disposition']!='accept':
                for rid in part['requirement_ids']:coverage_gaps[rid].append(decision['reason'])
            renderer.add(None,part_id=part['part_id'],kind='constraint',purpose='chart_presentation',requirement_ids=part['requirement_ids'],
                disposition='accepted' if decision['disposition']=='accept' else decision['disposition'],
                reason=decision['reason'],semantic_reviewed=not bool(decision.get('issue')))
        accepted_scales = [part['declaration'] for part in carried_scale_parts]
        for part in carried_scale_parts:
            renderer.add(None, part_id=part['part_id'], kind='constraint',
                requirement_ids=part['requirement_ids'], purpose='source_scale_declaration',
                claim_refs=part['claim_refs'], semantic_reviewed=True)
            renderer.trace[-1].update(source_scale_declaration=deepcopy(part['declaration']),
                source_answer_id=part['answer_id'])
        for part in scale_parts:
            decision = decisions[part['part_id']]
            if decision['disposition'] == 'accept':
                accepted_scales.append(part['source_scale_declaration'])
            else:
                for rid in part['requirement_ids']: coverage_gaps[rid].append(decision['reason'])
            renderer.add(None, part_id=part['part_id'], kind='constraint',
                requirement_ids=part['requirement_ids'], purpose='source_scale_declaration',
                claim_refs=part['claim_refs'], disposition='accepted' if decision['disposition']=='accept' else decision['disposition'],
                reason=decision['reason'], semantic_reviewed=not bool(decision.get('issue')))
            renderer.trace[-1]['source_scale_declaration'] = deepcopy(part['source_scale_declaration'])
        renderer.bind_reviewed_source_scales(accepted_scales)
        reviewed_missing_spans = {rid:[] for rid in active}
        reviewed_source_gaps = {rid:[] for rid in active}
        # The original business transaction fixes required state transitions.
        # Semantic decisions cannot add, remove or select these effects.
        from data_agent.agent.request_requirements import require_business_effects
        for rid, requirement in active.items():
            try: require_business_effects(requirement, effects.values())
            except ContractError as exc:
                coverage_gaps[rid].append(str(exc))
                issues.append({'code':exc.code,'reason':str(exc),'requirement_ids':[rid]})
        open_reasons = {rid:[] for rid in active}
        unreviewed_purposes = {rid:set() for rid in active}
        semantic_coverage = {rid for part in request_parts if decisions[part['part_id']]['disposition'] == 'accept'
                             and (part in review_requests or part['part_id'] in carried_checks)
                             for rid in part['requirement_ids']}
        reviewed_products={rid:set() for rid in active}
        for part in request_parts:
            # One accepted meaning binds only the host-matched products of
            # that original duty. A missing sibling keeps its gap; an actual
            # delivered member still counts toward partial fulfilment.
            for duty in part.get('bound_obligations',()):
                proposal=duty.get('proposal_part_id')
                if proposal and decisions[proposal]['disposition']=='accept':
                    for rid in part['requirement_ids']:
                        reviewed_products[rid].update(duty.get('products',()))
            for check in decisions[part['part_id']].get('obligation_checks',()):
                if check['outcome']=='satisfied':
                    for rid in part['requirement_ids']:
                        reviewed_products[rid].update(check['support_refs'])
        for part in request_parts:
            decision = decisions[part['part_id']]
            if decision['disposition']=='reject' and not decision.get('issue'):
                # Quote the host-owned uncovered original, never the model's
                # rejection prose. A reviewed gap must remain visible.
                for rid in part['requirement_ids']:
                    if active[rid].get('request_root'):
                        reviewed_missing_spans[rid].extend(part.get('uncovered_request_spans', ()))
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
                reason=decision['reason'],semantic_reviewed=bool(part in review_requests and not decision.get('issue')
                    and (decision['disposition'] == 'accept' or decision.get('obligation_checks'))))
            if part['part_id'] in host_checks:
                renderer.trace[-1]['host_obligation_checks'] = deepcopy(host_checks[part['part_id']])
            renderer.trace[-1]['evidence_refs'] = list(decision.get('evidence_refs', []))
            if 'obligation_checks' in decision:
                renderer.trace[-1]['obligation_checks']=deepcopy(decision['obligation_checks'])
        inline_delivered = {}

        def add_inline_products(parent, bindings, eligible):
            """Locate the same bound quantities in new or retained exact text."""
            parent['host_bindings'] = deepcopy(bindings)
            inline_refs = {}
            for binding in bindings:
                if parent['start'] is None:
                    continue
                span = binding['source']
                for cid in selected_inline_claim_refs([binding]):
                    owners = eligible.get(cid)
                    if not owners:
                        continue
                    inline_refs[cid] = None
                    inline_delivered.setdefault(cid, set()).update(owners)
                    renderer.trace.append({'part_id':parent['part_id']+':inline:'+str(span['start']),
                        'kind':'claim','ref':cid,'requirement_ids':owners,'disposition':'accepted','reason':'',
                        'start':parent['start']+span['start'],'end':parent['start']+span['end'],
                        'rendered_text':binding['literal'],'inline':True,'host_binding':deepcopy(binding)})
            parent['inline_claim_refs'] = list(inline_refs)
            published['claim'].update(inline_refs)

        for node in nodes:
            pid,kind,rids = node["part_id"],node["kind"],node["requirement_ids"]
            rids = selected_nodes.get(pid, rids)
            value, disposition, reason = None, "accepted", ""
            if "error" in node:
                disposition,reason = "rejected",node["error"]
            elif kind in {'claim','artifact','effect'} and not rids:
                disposition='not_selected'
            elif kind in available_products:
                ref = node['ref']
                if kind == 'claim' or ref not in published[kind]:
                    add_product(renderer, kind, ref, pid, rids)
                    published[kind].add(ref)
                    continue
                disposition = "duplicate_reference"
            else:
                decision = decisions[pid]
                if decision["disposition"] == "accept":
                    value = node["text"]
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
            if kind != 'text':
                renderer.add(value, part_id=pid, kind=kind, ref=node.get('ref'), requirement_ids=rids,
                             disposition=disposition, reason=reason)
            if kind=='text':
                reviewed = decisions.get(pid, {})
                origin = add_text(renderer, node, value=value, reason=reason, disposition=disposition,
                                  reviewed=disposition == 'accepted' and reviewed.get('disposition') == 'accept')
                parent_trace=renderer.trace[-1]
                if 'prior_answer_id' in node:
                    parent_trace.update(prior_answer_id=node['prior_answer_id'], prior_part_id=node['prior_part_id'])
                add_inline_products(parent_trace, node.get('host_bindings', []),
                                    part_inline_owners[pid] if disposition=='accepted' else {})
                if origin is not None:
                    parent_trace['text_origin'] = {key: value for key, value in origin.items() if key != 'text'}
                if disposition == 'accepted' and 'correction' in reviewed:
                    correction = reviewed['correction']
                    parent_trace['review_correction'] = {k: deepcopy(correction[k]) for k in ('source', 'original_sha256')}
                parent_trace.update(professional_proofs=deepcopy(reviewed.get('professional_proofs',[])),
                    professional_status=reviewed.get('professional_status','unassessed'),
                    semantic_sources=deepcopy(reviewed.get('semantic_sources',[])),
                    mechanical_sources=deepcopy(reviewed.get('mechanical_sources',{})))
                if disposition == 'accepted' and reviewed.get('segment_sources_only') is True:
                    parent_trace['segment_sources_only'] = True
                if parent_trace['disposition']=='accepted' and parent_trace.get('rendered_text'):
                    add_reference_context(renderer,node,node.get('host_bindings',[]))
        from .deliveries import hypothesis_delivery_members
        formal_parts = [part for part in hypothesis_parts
                        if decisions[part['part_id']]['disposition']=='accept']
        formal_rows = hypothesis_catalogue
        formal_deliveries = {}
        for rid, requirement in active.items():
            contracts = list(requirement.get('required_delivery_contracts', ()))
            contracts.extend(origin['proposed_delivery'] for origin in requirement.get('obligation_origins', ())
                if origin.get('proposed_delivery') and decisions.get('business_obligation:'+origin['proposed_delivery']['id'], {}).get('disposition')=='accept')
            expected = requirement.get('business_context', {}).get('source_data_identities', {})
            for delivery in contracts:
                if delivery['kind']!='hypothesis': continue
                members = hypothesis_delivery_members(delivery, formal_parts, list(claims.values()), expected, rows=formal_rows)
                if members and all(set(refs) <= published['claim'] | {ref for kind, ref in product_owners if kind=='claim'} for _, refs in members):
                    for member, _ in members:
                        formal_deliveries.setdefault(member['part_id'], []).append(delivery['id'])
        for part in hypothesis_parts:
            decision = decisions[part['part_id']]
            accepted = decision['disposition'] == 'accept'
            renderer.add_hypothesis(part,decision)
            renderer.trace[-1].update(semantic_reviewed=accepted,
                relation=decision.get('relation') if accepted else 'unassessed',
                evidence_refs=list(decision.get('evidence_refs', [])),
                limitations=list(decision.get('limitations', [])),
                claim_refs=list(part['claim_refs']), purpose='interpretation',
                delivery_ids=list(dict.fromkeys(formal_deliveries.get(part['part_id'], ()))))
        for part in self.retained_text:
            owners = part['requirement_ids']
            renderer.add(part['text'], part_id=(part['part_id'] if part['kind']=='hypothesis' else 'retained:' + part['part_id']), kind=part['kind'], ref=part.get('ref'),
                         requirement_ids=owners, purpose=part['purpose'], claim_refs=part.get('claim_refs', ()),
                         semantic_reviewed=True, reason=part['reason'],
                         source_turns=[active[rid]['source_turn'] for rid in owners])
            renderer.trace[-1].update({key: deepcopy(part[key]) for key in
                ('host_bindings','semantic_sources','mechanical_sources','professional_proofs','professional_status',
                 'segment_sources_only','relation','evidence_refs','limitations','delivery_ids')
                if key in part})
            if part['kind'] == 'text':
                parent_trace=renderer.trace[-1]
                eligible = {cid: [rid for rid in rids if rid in product_owners.get(('claim', cid), ())]
                            for cid, rids in admit_inline(owners).items()}
                add_inline_products(parent_trace, part.get('host_bindings', []), eligible)
                if parent_trace['disposition']=='accepted' and parent_trace.get('rendered_text'):
                    for context in part.get('method_contexts',()):
                        renderer.add_saved_reference_context(context,source_part_id=parent_trace['part_id'],requirement_ids=owners)
            for rid in owners:
                delivered_purposes[rid].add(part['purpose'])
        # Host facts remain deliverable even when the model omits or corrupts
        # its draft. A withdrawn-only binding is not revived by this recovery.
        add_remaining(renderer, published, inline_delivered)
        add_prior_links(renderer)
        for rid,req in active.items():
            pending=set([*req.get('effect_ids',()),*req.get('product_effect_ids',())]).intersection(req.get('disclosure_excluded_refs',()))
            if any(ref in effects and effects[ref]['action']=='run_python' for ref in pending):
                # The original verified effect proves execution. Failure of
                # the sufficient output bound proves no blanket compute ban.
                renderer.add('程序已实际执行，完整结果与原回执保留；输出尚缺符合本轮披露范围的证明，未公开。',
                    part_id='host:execution_disclosure:'+rid,kind='limitation',requirement_ids=[rid])
        # Grouped facts enter the trace when Renderer materializes the body.
        # Coverage must consume that retained trace before deciding completion.
        retained_body = renderer.body
        delivered = {rid: {kind: set() for kind in available_products} for rid in active}
        for trace in renderer.trace:
            if trace['kind'] in available_products and trace['disposition'] == 'accepted' and trace.get('rendered_text'):
                for rid in trace['requirement_ids']:
                    delivered[rid][trace['kind']].add(trace['ref'])
        product_refs = claims.keys() | artifacts.keys() | effects.keys()
        for part in request_parts:
            retained_refs = {ref for rid in part['requirement_ids'] for refs in delivered[rid].values() for ref in refs}
            retained_refs.update(carried_for_request.get(part['part_id'], ()))
            for rid in part['requirement_ids']:
                retained_refs.update(prior_refs[rid])
            for check in decisions[part['part_id']].get('obligation_checks', []):
                if (product_refs & set(check['support_refs'])) - retained_refs:
                    for rid in part['requirement_ids']:
                        coverage_gaps[rid].append('宿主已核产品未实际进入正式正文。')
        outcomes = []
        public_gaps = []
        from .continuation_view import exact_rewrite_scope
        rewrite_scopes=[scope for req in active.values()
            if req.get('request_root') and req['source_turn']==self.current_request_id
            and (scope:=exact_rewrite_scope(list(active.values()),req))]
        preserved_outcomes={rid:outcome for scope in rewrite_scopes for rid,outcome in scope[2].items()}
        for rid,req in requirements.items():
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
                # Retained native facts/effects remain a partial delivery of
                # this real request without a second registration handshake.
                # Whole-request acceptance and every pending duty still gate completion.
                own_context = (req.get('request_root') or rid in semantic_coverage or any(
                    own[kind] & reviewed_products[rid] for kind in ('claim','artifact','effect'))) and (
                    any(claims[cid]['value'] is not None for cid in own['claim'] & optional['claim'])
                    or any(own[kind] & optional[kind] for kind in ('artifact','effect')))
                own_hypothesis=any(t['kind']=='hypothesis' and t['disposition']=='accepted'
                    and t.get('semantic_reviewed') is True and rid in t['requirement_ids']
                    for t in renderer.trace)
                own_text = any(t['kind'] == 'text' and t['disposition'] == 'accepted'
                    and t.get('semantic_reviewed') is True and rid in t['requirement_ids'] for t in renderer.trace)
                fulfilled = (any(claims[cid]["value"] is not None for cid in set(req["claim_ids"]) & own['claim'])
                             or bool(set(req["artifact_ids"]) & own['artifact'])
                             or bool(set(req.get("effect_ids",[])) & own['effect'])
                             or bool(delivered_purposes[rid]) or own_text or own_context or own_hypothesis
                             or bool(prior_refs[rid]) or rid in semantic_coverage and bool(
                                 carried_for_request.get('request:' + req['source_turn'])))
                gap = req["gap"]
                if gap is None and req.get('pending_deliveries'):
                    gap = {'status': 'not_computed', 'reason': '仍有未完成的必要交付。'}
                if gap is None and reviewed_source_gaps[rid]:
                    gap={'status':'evidence_insufficient',
                         'reason':'原请求所需结果的当前来源证明不可核，不能以未核产品代替该结果。'}
                complete = bool(fulfilled) and not (gap or missing_claims or missing_artifacts or missing_effects or missing_purposes or coverage_gaps[rid])
                if complete:
                    status,reason = "answered",""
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
                    displayed = dict(req, reviewed_missing_spans=reviewed_missing_spans[rid],
                                     undelivered_claims=[claims[ref] for ref in sorted(missing_claims)])
                    pending=list(displayed.get('pending_deliveries',()))
                    for origin in req.get('obligation_origins',()):
                        delivery=origin.get('proposed_delivery')
                        if delivery is None or origin.get('products'):continue
                        if delivery['kind'] in OPEN_KINDS:continue
                        if any(delivery['id'] in values for values in formal_deliveries.values()):continue
                        reviewed=decisions.get('business_obligation:'+delivery['id'],{})
                        if reviewed.get('disposition')!='accept' or reviewed.get('issue'):continue
                        if any(row['id']==delivery['id'] for row in pending):continue
                        scope=delivery['scope']
                        pending.append({'id':delivery['id'],'kind':delivery['kind'],
                            'datasets':list(scope.get('datasets',())), 'metrics':list(scope.get('metrics',())),
                            'hypothesis_ids':list(scope.get('hypothesis_ids',())), 'quantity':scope.get('quantity',''),
                            'status':gap['status'] if gap else 'not_computed'})
                    displayed['pending_deliveries']=pending
                    public_gaps.append((displayed,status,missing_purposes | unreviewed_purposes[rid],
                                        coverage_gaps[rid],reason))
            if rid in preserved_outcomes:
                status,reason=(preserved_outcomes[rid][key] for key in ('status','reason'))
                public_gaps=[(shown,status,missing,unreviewed,reason) if shown['id']==rid
                    else (shown,old_status,missing,unreviewed,old_reason)
                    for shown,old_status,missing,unreviewed,old_reason in public_gaps
                    if shown['id']!=rid or status!='answered']
            outcomes.append({"requirement_id":rid,"source_turn":req["source_turn"],"status":status,"reason":reason})
        by_id={o['requirement_id']:o for o in outcomes}
        for rid,req in active.items():
            if not req.get('answer_style'):continue
            decision=decisions['style:'+rid]
            original_ids=req['answer_style']['source_requirement_ids']
            sources_ready=bool(req.get('answer_baseline')) or all(by_id[source]['status']=='answered' for source in original_ids)
            authored = [node for node in nodes if node['kind']=='text' and rid in node['requirement_ids']]
            content_ready = not authored or any(trace['kind']=='text' and trace['disposition']=='accepted'
                and rid in trace['requirement_ids'] and trace.get('rendered_text') for trace in renderer.trace)
            accepted=(decision['disposition']=='accept' and bool(renderer.body) and not req['gap']
                and sources_ready and content_ready and not coverage_gaps[rid])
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
        final_body = renderer.body
        for trace in renderer.trace:
            if (trace['disposition']=='accepted' and trace.get('rendered_text')
                    and trace['kind'] in {'claim','effect'} and self.product_detail_paths is not None
                    and not trace.get('inline')
                    and trace.get('ref') in self.product_detail_paths):
                product=claims[trace['ref']] if trace['kind']=='claim' else effects[trace['ref']]
                trace['product_detail_paths']=renderer.displayed_detail_paths(product)
            if trace.get('purpose') != 'product_presentation' or trace['disposition'] != 'accepted':
                continue
            owner = trace['presentation_position']['owner']
            trace['owner_ranges'] = [{key:part[key] for key in ('part_id','start','end')}
                for part in renderer.trace if part.get('rendered_text') and not part.get('inline')
                and part['disposition']=='accepted' and (
                    part['kind']==owner.get('kind') and (part.get('ref')==owner.get('ref')
                        or part['kind']=='hypothesis' and part['part_id']==owner.get('ref'))
                    or owner.get('kind')=='claim' and part['kind']=='limitation' and part.get('scope_bindings')
                        and owner['ref'] in part.get('scope_claims',())
                    or 'requirement_id' in owner and part['kind']=='gap' and part.get('ref')==owner['requirement_id'])]
        delivered_artifacts={aid for member in delivered.values() for aid in member['artifact']}
        saved_trace=[]
        span_digests={}
        for row in renderer.trace:
            span=(row['start'],row['end'])
            value=row['rendered_text']
            if span not in span_digests:
                if value is not None and final_body[span[0]:span[1]]!=value:
                    raise ContractError('answer_detail_binding','正式成员的原正文区间不一致。')
                span_digests[span]=(value,digest(value) if isinstance(value,str) else None)
            original,checksum=span_digests[span]
            if value!=original:
                raise ContractError('answer_detail_binding','同一原正文区间的成员文字不一致。')
            saved_trace.append(dict({key:value for key,value in row.items() if key!='rendered_text'},
                                    content_sha256=checksum))
        payload = {"schema":SCHEMA,"session_id":host["session_id"],"turn_id":host["turn_id"],
                   "snapshot_digest":self.snapshot.digest,"draft_digest":raw_digest,"source_snapshot":host,
                   "body":final_body,"content_sha256":digest(final_body),
                   "render_trace":saved_trace,
                   "requirement_outcomes":outcomes,"audit_status":audit_status,"issues":issues,
                   "artifact_refs":[artifacts[aid] for aid in sorted(delivered_artifacts)],
                   "review_context":{"schema":AUDIT_REQUEST_SCHEMA,"rule_context":deepcopy(self.rule_context)}}
        from data_agent.agent.publication.review_contract import PROTOCOL
        payload['review_context']['wire_protocol'] = PROTOCOL
        if self.current_disclosure is not None:
            payload['review_context']['current_disclosure'] = deepcopy(self.current_disclosure)
        if 'submission_trace' in draft: payload['submission_trace'] = draft['submission_trace']
        answer = AcceptedAnswer.create(payload)
        self._answer_cache = (raw_digest,answer)
        return answer
