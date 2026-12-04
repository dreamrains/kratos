"""One composition boundary for facts, consultation, open text and coverage.

This service has no tool executor, planner, storage or Provider transport. The
application owns receipt resolution, the one turn instance and durable commit.
"""
from collections import deque
from copy import deepcopy
import re
from data_agent.agent.publication.audit import review_parts, source_gap_products
from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
from .contracts import (AcceptedAnswer, ContractError, PreparedDraft, SCHEMA, digest, encode,
                        strict_loads, text_unit_spans, prior_delivery_records, prior_delivery_products)
from .deliveries import chart_publication_gap
from .answer_references import selected_inline_claim_refs, slice_host_bindings
from .renderer import Renderer, accepted_render_rows, preview_has_rows, rendered_text
from data_agent.agent.publication.live_review import analyze_literals, literal_identity, quantity_binding_context


_HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t]+[^\n]*|[ \t]*)\Z")
_DELIVERY_MEMBERS = frozenset({'claim', 'artifact', 'effect', 'text', 'hypothesis', 'continuation'})


def _delivery_members(rows, text, *, retained=False):
    members = {}
    for row in rows:
        kind = row['kind']
        if kind not in _DELIVERY_MEMBERS or row['disposition'] != 'accepted' or not (value := text(row)):
            continue
        if kind == 'text' and _HEADING.fullmatch(value):
            continue
        ref = row.get('ref') or row['part_id']
        if retained and kind == 'text':
            ref = ref.removeprefix('retained:')
        for rid in row['requirement_ids']:
            members.setdefault(rid, set()).add((kind, ref))
    return members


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
    def __init__(self, snapshot, *, auditor=None, model_view_issue=None,
                 prior_context=None, retained_text=(), current_request_id=None, execution_texts=(), product_detail_paths=None,
                 quantity_refs=None, retained_presentation=(), reviewed_delivery=None):
        from .contracts import HostSnapshot
        if not isinstance(snapshot, HostSnapshot):
            raise ContractError('snapshot_origin', '当前发布须消费域构造属主已核的快照。')
        self.retained_text = retained_text
        self.retained_presentation = deepcopy(retained_presentation)
        self.reviewed_delivery = reviewed_delivery
        self.execution_texts = deepcopy(execution_texts)
        self.product_detail_paths = deepcopy(product_detail_paths)
        self.quantity_refs = quantity_refs
        self.snapshot = snapshot
        if current_request_id is not None and (not isinstance(current_request_id,str) or not current_request_id):
            raise ContractError('request_origin','规范请求身份须为实际非空字符串。')
        self.current_request_id = current_request_id
        self.auditor = auditor
        self.prior_context = deepcopy(prior_context or {})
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
            execution_texts=self.execution_texts, quantity_refs=self.quantity_refs)
        frozen = strict_loads(literal_evidence, max_bytes=len(literal_evidence.encode('utf-8'))) if literal_evidence else {}
        terminal_proofs = (frozen.get('parts', {}) if frozen.get('quantities_sha256')==digest(encode(self.quantity_refs)) else {})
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
                    # The section's own requirements own every text block; the one
                    # review checks relevance, evidence and whole-request coverage.
                    supported_rids = rids
                    if any(cid not in claims or not any(cid in active[rid].get("context_claim_ids",active[rid]["claim_ids"]) for rid in supported_rids)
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
        def add_prior_deliveries(target):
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
                target.add('查看已交付的结果与口径', part_id='prior_delivery:' + aid,
                           kind='continuation', ref=aid, requirement_ids=list(dict.fromkeys(owners)))
                target.trace[-1].update(answer_ref=deepcopy(prior['answer_ref']), reply_id=prior['reply_id'])

        def add_text(target, node, *, value, reason='', disposition='accepted', reviewed=False):
            origin = _assembly_origin(node)
            target.add(value, part_id=node['part_id'], kind='text', ref=node.get('ref'),
                       requirement_ids=node['requirement_ids'], disposition=disposition, reason=reason,
                       purpose=node['purpose'], claim_refs=node['claim_refs'], semantic_reviewed=reviewed,
                       source_turns=[active[rid]['source_turn'] for rid in node['requirement_ids']],
                       text_origin=origin)
            return origin

        from .answer_references import quantity_members
        def add_reference_context(target, node, bindings, *, detail_votes=None):
            members=quantity_members(bindings)
            for cid in dict.fromkeys(row['claim_id'] for row in members):
                if cid in claims and (('claim',cid) not in product_owners or any(
                        claims[cid].get('target',{}).get(key) is not None for key in ('curve_point','ranking_method','segmentation_method','time_series_method','attribution_method','funnel_method','ab_method'))):
                    target.add_reference_context(claims[cid],[row for row in members if row['claim_id']==cid],
                        source_part_id=node['part_id'],requirement_ids=node['requirement_ids'],
                        show_optional_details=detail_votes is None or cid in detail_votes)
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
        carried_for_request = {}
        for part in request_parts + constraint_parts + style_parts + chart_parts + scale_parts:
            owners = set(part['requirement_ids'])
            for rid in part['requirement_ids']:
                requirement = active[rid]
                transition = requirement.get('business_request', {})
                business = requirement.get('business_context', {}).get('owner_id')
                if (part['kind'] == 'request' and business and transition.get('action') == 'continue_analysis'
                        and not (prior_refs[rid] or requirement['claim_ids'])):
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
        from .renderer import presentation_key, presentation_slots
        default_presentation_issues = []
        selected_slots = {str(i):{'kind':kind,'ref':ref} for i,(kind,ref) in enumerate(product_owners)}
        reference_members=[];reference_owners={}
        reference_parts = {}
        for node in open_parts:
            for member in quantity_members(text_proofs[literal_identity(node)][0]):
                reference_parts.setdefault(member['claim_id'], set()).add(node['part_id'])
                if member not in reference_members:reference_members.append(member)
                owners=reference_owners.setdefault(member['claim_id'],[])
                owners.extend(rid for rid in node['requirement_ids'] if rid not in owners)
        positions=presentation_slots(host, selected_slots, identity=self.snapshot.digest,
            product_detail_paths=self.product_detail_paths,reference_members=reference_members,
            method_members=self.snapshot._method_members)
        by_position = {presentation_key(p['owner'], p['path'], p['role']): p for p in positions}
        proposals = []
        proposed_slots = set()
        readonly = {position['slot'] for position in positions if position.get('readonly')}
        for row in draft.get('presentation', ()):
            if row.get('readonly') or row.get('role') == 'execution_data' or row['slot'] in readonly:
                raise ContractError('readonly_execution_data','实际执行数据只由宿主提供，终稿不能改写或拼接。')
            position = by_position.get(presentation_key(row['owner'], row['path'], row['role']))
            if not position or position['slot'] in proposed_slots:
                owner = row['owner']
                owners = product_owners.get((owner.get('kind'), owner.get('ref')), ())
                default_presentation_issues.append((owners, 'presentation_position'))
                continue
            proposals.append({**row, **position})
            proposed_slots.add(position['slot'])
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
            # An author's display choice names a product and a position; it does
            # not carry a new claim reference of its own. The position's owner
            # is the evidence, so an absent list is empty rather than a key error.
            row.setdefault('claim_refs', [])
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
        reference_detail_parts = []
        for cid, owners in reference_owners.items():
            claim = claims[cid]
            if ('claim', cid) in product_owners:
                continue
            tool = claim['target'].get('tool')
            if tool == 'forecast' and claim['basis_refs'][0]['result_path'] == ['forecast']:
                purpose = 'forecast_reference_detail'
                text = '核对原问及候选中所引预测点的日期定位、训练数据与回测详情。允许披露这些详情时接受；只需预测值或要求隐藏详情时扣下。预测值、预测方法及未校准限制独立保留。'
            elif tool == 'synthesize_time_series' and claim['target'].get('synthesis_contributions'):
                purpose = 'synthesis_reference_detail'
                text = '核对原问及候选中所引日值的贡献行数、贡献时刻和其他样本详情。允许披露这些详情时接受；只需日值和聚合方法时扣下。日值与必要方法限制独立保留。'
            else:
                continue
            reference_detail_parts.append({'part_id': purpose + ':' + cid, 'kind': 'constraint',
                'purpose': purpose, 'requirement_ids': owners, 'claim_refs': [cid],
                'support_refs': sorted(reference_parts[cid]), 'text': text})
        for part in request_parts:
            part['support_refs'].extend(p['part_id'] for p in hypothesis_parts if set(p['requirement_ids']).intersection(part['requirement_ids']))
        def add_inline_products(target, parent, bindings, eligible):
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
                    target.trace.append({'part_id':parent['part_id']+':inline:'+str(span['start']),
                        'kind':'claim','ref':cid,'requirement_ids':owners,'disposition':'accepted','reason':'',
                        'start':parent['start']+span['start'],'end':parent['start']+span['end'],
                        'rendered_text':binding['literal'],'inline':True,'host_binding':deepcopy(binding)})
            parent['inline_claim_refs'] = list(inline_refs)


        # The same ordered nodes, product positions and reference contexts
        # drive the review preview and the saved body. Review can only change
        # a decision, the accepted words, or a product's disclosed details.
        def render_composition(target, *, approved=None, product_votes=None, detail_votes=None, accepted_scales=()):
            official = approved is not None
            verdicts = approved or {}
            product_votes = product_votes or {}
            entries = []
            shown = set()
            for original in nodes:
                pid, kind = original['part_id'], original['kind']
                ref = original.get('ref')
                owners = selected_nodes.get(pid, original['requirement_ids'])
                decision = {}
                node = original
                if 'error' in node:
                    disposition, reason = 'rejected', node['error']
                elif kind in available_products:
                    if not owners:
                        disposition, reason = 'not_selected', ''
                    elif (kind, ref) in shown:
                        disposition, reason = 'duplicate_reference', ''
                    else:
                        shown.add((kind, ref))
                        decision = product_votes.get(ref, {})
                        vote = decision.get('disposition', 'accept')
                        disposition = 'accepted' if vote == 'accept' else vote
                        reason = decision.get('reason', '') if vote != 'accept' else ''
                else:
                    decision = verdicts.get(pid, {})
                    vote = decision.get('disposition', 'accept')
                    disposition = 'accepted' if vote == 'accept' else vote
                    reason = decision.get('reason', '')
                    if official and disposition == 'accepted' and 'correction' in decision:
                        node = dict(original, text=decision['correction']['text'])
                        node.pop('text_origin', None)
                    if 'host_bindings' in decision:
                        node = dict(node, host_bindings=decision['host_bindings'])
                entries.append((node, owners, disposition, reason, decision))

            # A heading describes the next retained section. A withheld body
            # cannot leave a heading attached to the next unrelated section.
            nonempty_headings = set()
            content_below = False
            next_heading = None
            for node, _, disposition, _, _ in reversed(entries):
                if node['kind'] == 'text' and (heading := _HEADING.fullmatch(node['text'])):
                    depth = len(heading[1])
                    has_section = content_below or (next_heading is not None and next_heading > depth)
                    if disposition == 'accepted' and has_section:
                        nonempty_headings.add(node['part_id'])
                    next_heading = depth if disposition == 'accepted' and has_section else None
                    content_below = False
                elif disposition == 'accepted' and (node.get('text', '').strip() or node['kind'] in available_products):
                    content_below = True

            # Only visible selections take part in shared captions and notes.
            # An operand from a withheld block cannot produce a separate footer.
            displayed_claims = {node['ref'] for node, _, disposition, _, _ in entries
                                if node['kind'] == 'claim' and disposition == 'accepted'}
            displayed_claims.update(cid for node, _, disposition, _, _ in entries
                                    if node['kind'] == 'text' and disposition == 'accepted'
                                    and (not _HEADING.fullmatch(node['text']) or node['part_id'] in nonempty_headings)
                                    for cid in selected_inline_claim_refs(node.get('host_bindings', ())))
            displayed_claims.update(cid for part in self.retained_text
                                    for cid in selected_inline_claim_refs(part.get('host_bindings', ())))
            target.bind_products(claim for cid, claim in claims.items() if cid in displayed_claims)
            target.bind_reviewed_source_scales(accepted_scales)

            def add_retained(part):
                owners = part['requirement_ids']
                target.add(part['text'], part_id=(part['part_id'] if part['kind']=='hypothesis' else 'retained:' + part['part_id']), kind=part['kind'], ref=part.get('ref'),
                             requirement_ids=owners, purpose=part.get('purpose'), claim_refs=part.get('claim_refs', ()),
                             semantic_reviewed=True, reason=part['reason'],
                             source_turns=[active[rid]['source_turn'] for rid in owners])
                target.trace[-1].update({key: deepcopy(part[key]) for key in
                    ('host_bindings','semantic_sources','mechanical_sources','professional_proofs','professional_status',
                     'segment_sources_only','relation','evidence_refs','limitations')
                    if key in part})
                if part.get('stop_gap') is True:
                    target.trace[-1].update(stop_gap=True, semantic_reviewed=True)
                if part['kind'] == 'text':
                    parent_trace=target.trace[-1]
                    eligible = {cid: [rid for rid in rids if rid in product_owners.get(('claim', cid), ())]
                                for cid, rids in admit_inline(owners).items()}
                    add_inline_products(target, parent_trace, part.get('host_bindings', []), eligible)
                    if parent_trace['disposition']=='accepted' and parent_trace.get('rendered_text'):
                        for context in part.get('method_contexts',()):
                            target.add_saved_reference_context(context,source_part_id=parent_trace['part_id'],requirement_ids=owners)

            pending = deque(sorted(self.retained_text, key=lambda part: part['start']))
            positions = {}
            if pending and self.reviewed_delivery:
                for row in accepted_render_rows(self.reviewed_delivery, available_products, visible=True):
                    if not row.get('inline'):
                        positions.setdefault((row['kind'], row['ref']), row['start'])

            for node, owners, disposition, reason, decision in entries:
                pid, kind, ref = node['part_id'], node['kind'], node.get('ref')
                if (position := positions.get((kind, ref))) is not None:
                    while pending and pending[0]['start'] < position:
                        add_retained(pending.popleft())
                if kind in available_products and disposition == 'accepted':
                    target.add_product(kind, available_products[kind][ref], context=render_context,
                                       part_id=pid, requirement_ids=owners)
                elif kind != 'text':
                    target.add(None, part_id=pid, kind=kind, ref=ref, requirement_ids=owners,
                               disposition=disposition, reason=reason)
                else:
                    if disposition == 'accepted' and _HEADING.fullmatch(node['text']) and pid not in nonempty_headings:
                        disposition = 'not_retained'
                    value = node['text'] if disposition == 'accepted' else None
                    origin = add_text(target, node, value=value, reason=reason, disposition=disposition,
                                      reviewed=official and disposition == 'accepted')
                    trace = target.trace[-1]
                    if 'prior_answer_id' in node:
                        trace.update(prior_answer_id=node['prior_answer_id'], prior_part_id=node['prior_part_id'])
                    bindings = node.get('host_bindings', [])
                    add_inline_products(target, trace, bindings,
                                        part_inline_owners.get(pid, {}) if value else {})
                    if origin is not None:
                        trace['text_origin'] = {key: value for key, value in origin.items() if key != 'text'}
                    if value and 'correction' in decision:
                        correction = decision['correction']
                        trace['review_correction'] = {k: deepcopy(correction[k]) for k in
                                                      ('source', 'original_sha256', 'original_bindings')}
                    trace.update(professional_proofs=deepcopy(decision.get('professional_proofs', [])),
                                 professional_status=decision.get('professional_status', 'unassessed'),
                                 semantic_sources=deepcopy(decision.get('semantic_sources', [])),
                                 mechanical_sources=deepcopy(decision.get('mechanical_sources', {})))
                    if value and decision.get('segment_sources_only') is True:
                        trace['segment_sources_only'] = True
                    if official and value and decision.get('stop_gap') is True:
                        trace.update(stop_gap=True, semantic_reviewed=True)
                    if value:
                        add_reference_context(target, node, bindings, detail_votes=detail_votes)

            for part in hypothesis_parts:
                decision = verdicts.get(part['part_id'], {'disposition': 'accept', 'reason': ''})
                accepted = decision['disposition'] == 'accept'
                target.add_hypothesis(part, decision)
                target.trace[-1].update(semantic_reviewed=official and accepted,
                    relation=decision.get('relation', 'unassessed'),
                    evidence_refs=list(decision.get('evidence_refs', [])),
                    limitations=list(decision.get('limitations', [])),
                    claim_refs=list(part['claim_refs']), purpose='interpretation')
            for part in pending:
                add_retained(part)
            add_prior_deliveries(target)

        review_requests = list(request_parts)
        audit_parts = open_parts + reference_detail_parts + hypothesis_parts + review_requests + constraint_parts + style_parts + [part for part in chart_parts if not part.get('_retained_chart_presentation')] + scale_parts + [
            part for part in presentation_parts if not part.get('_retained_execution_data')]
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
                render_composition(candidate)
                selected = [node for node in nodes if 'error' not in node
                            and selected_nodes.get(node['part_id'], True)]
                request = {"schema":AUDIT_REQUEST_SCHEMA,"snapshot_digest":self.snapshot.digest,
                           "draft_digest":raw_digest,"requirements":list(active.values()),
                           "hypothesis_execution_contexts":{reference: deepcopy(host['hypothesis_execution_contexts'][reference])
                               for reference in {p['execution_context_ref'] for p in hypothesis_parts
                                                 if p.get('execution_context_ref') is not None}},
                           "claims":list(review_claims.values()),"parts":audit_parts,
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
        detail_votes = set()
        for part in reference_detail_parts:
            verdict = decisions[part['part_id']]
            cid, = part['claim_refs']
            if verdict['disposition'] == 'accept':
                detail_votes.add(cid)
            renderer.add(None, part_id=part['part_id'], kind='constraint', ref=cid,
                         purpose=part['purpose'], requirement_ids=part['requirement_ids'],
                         disposition='accepted' if cid in detail_votes else verdict['disposition'],
                         reason=verdict['reason'])
        reviewed_parts = [node for node in nodes if node['kind'] == 'text' and node['part_id'] in decisions]
        reviewed_parts.extend(part for part in audit_parts if part['kind'] != 'text')
        for part in reviewed_parts:
            pid = part['part_id']
            decision = decisions[pid]
            for issue in ([decision['issue']] if 'issue' in decision else []) + decision.get('issues', []):
                issues.append({'part_id': pid, 'requirement_ids': part['requirement_ids'], **issue})

        coverage_gaps = {rid:[] for rid in active}
        for owners,code in default_presentation_issues:
            for rid in owners:coverage_gaps[rid].append('必要原因文字未核，保留实际数量与状态：'+code+'。')
        product_verdicts = {part['chart_artifact']['ref']: decisions[part['part_id']] for part in chart_parts}
        accepted_presentation = []
        for row in presentation_rows:
            parts = [part for part in presentation_parts if part['presentation_position']['slot']==row['slot']]
            accepted = all(decisions[part['part_id']]['disposition']=='accept' for part in parts)
            owner = row['owner']
            if (not accepted and row.get('readonly') and owner.get('kind') == 'claim'
                    and row['path'] == ['value'] and preview_has_rows(claims[owner['ref']])):
                product_verdicts[owner['ref']] = next(decisions[part['part_id']] for part in parts
                                                       if decisions[part['part_id']]['disposition'] != 'accept')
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
        for part in chart_parts:
            decision=decisions[part['part_id']]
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
        semantic_coverage = {rid for part in request_parts if decisions[part['part_id']]['disposition'] == 'accept'
                             for rid in part['requirement_ids']}
        for part in request_parts:
            decision = decisions[part['part_id']]
            if decision['disposition'] != 'accept':
                owners=part['requirement_ids']
                if decision.get('issue',{}).get('code') in {'audit_business_effect'}:
                    # The missing business transition blocks the original
                    # request, not already verified independent calculations.
                    owners=[rid for rid in owners if active[rid].get('request_root')]
                for rid in owners:coverage_gaps[rid].append(decision['reason'])
            renderer.add(None,part_id=part['part_id'],kind='request',requirement_ids=part['requirement_ids'],
                disposition='accepted' if decision['disposition']=='accept' else decision['disposition'],
                reason=decision['reason'],semantic_reviewed=bool(not decision.get('issue') and decision['disposition'] == 'accept'))
            renderer.trace[-1]['evidence_refs'] = list(decision.get('evidence_refs', []))
        render_composition(renderer, approved=decisions, product_votes=product_verdicts,
                           detail_votes=detail_votes, accepted_scales=accepted_scales)
        # Grouped facts enter the trace when Renderer materializes the body.
        # Coverage must consume that retained trace before deciding completion.
        retained_body = renderer.body
        # Scope the request vote to content actually delivered for its owners.
        # A withheld section and presentation metadata supply no answer.
        semantic_coverage.intersection_update(
            rid for row in renderer.trace
            if row['disposition'] == 'accepted' and (row.get('rendered_text') or '').strip()
            and (row['kind'] != 'text' or not _HEADING.fullmatch(row['rendered_text']))
            for rid in row['requirement_ids']
            if row['kind'] in {'text', 'claim', 'artifact', 'effect', 'hypothesis'}
            or row['kind'] == 'continuation' and any(
                record['answer_ref'] == row.get('answer_ref') and (any(record['products'].values())
                    or any(part['kind'] == 'hypothesis' for part in record.get('text_parts', ())))
                for record in prior_delivery_records(active[rid])))
        delivered = {rid: {kind: set() for kind in available_products} for rid in active}
        for trace in renderer.trace:
            if trace['kind'] in available_products and trace['disposition'] == 'accepted' and trace.get('rendered_text'):
                for rid in trace['requirement_ids']:
                    delivered[rid][trace['kind']].add(trace['ref'])
        reviewed_complete = set()
        explanation_missing = set()
        if self.reviewed_delivery is not None:
            spans = {}
            original = _delivery_members(accepted_render_rows(self.reviewed_delivery, _DELIVERY_MEMBERS),
                lambda row: rendered_text(self.reviewed_delivery, row, spans=spans))
            final = _delivery_members(renderer.trace, lambda row: row.get('rendered_text'), retained=True)
            for outcome in self.reviewed_delivery['requirement_outcomes']:
                rid = outcome['requirement_id']
                if outcome['status'] != 'answered' or not original.get(rid):
                    continue
                missing = original[rid] - final.get(rid, set())
                if not missing:
                    reviewed_complete.add(rid)
                elif any(kind == 'text' for kind, _ in missing):
                    explanation_missing.add(rid)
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
                own = delivered[rid]
                optional={'claim':set(req.get('context_claim_ids',[])+req.get('product_claim_ids',[])),
                          'artifact':set(req.get('product_artifact_ids',[])),
                          'effect':set(req.get('product_effect_ids',[]))}
                # Retained native facts/effects remain a partial delivery of
                # this real request without a second registration handshake.
                # Whole-request acceptance and every pending duty still gate completion.
                own_context = (req.get('request_root') or rid in semantic_coverage) and (
                    any(claims[cid]['value'] is not None for cid in own['claim'] & optional['claim'])
                    or any(own[kind] & optional[kind] for kind in ('artifact','effect')))
                own_hypothesis=any(t['kind']=='hypothesis' and t['disposition']=='accepted'
                    and t.get('semantic_reviewed') is True and rid in t['requirement_ids']
                    for t in renderer.trace)
                own_text = any(t['kind'] == 'text' and t['disposition'] == 'accepted'
                    and t.get('rendered_text') and not _HEADING.fullmatch(t['rendered_text'])
                    and (t.get('semantic_reviewed') is True or t.get('purpose') is None)
                    and rid in t['requirement_ids'] for t in renderer.trace)
                fulfilled = (any(claims[cid]["value"] is not None for cid in set(req["claim_ids"]) & own['claim'])
                             or bool(set(req["artifact_ids"]) & own['artifact'])
                             or bool(set(req.get("effect_ids",[])) & own['effect'])
                             or own_text or own_context or own_hypothesis
                             or bool(prior_refs[rid]) or rid in semantic_coverage and bool(
                                 carried_for_request.get('request:' + req['source_turn'])))
                gap = req['gap']
                # The once review owns completeness: an accepted request-coverage
                # part with no remaining host gap answers the original request.
                # A delivery of products alone never reaches the review (no open
                # content), so the host's mechanical facts settle it: every
                # product the request declares is delivered and no gap remains.
                declared = set(req['claim_ids']) | set(req['artifact_ids']) | set(req.get('effect_ids', ()))
                delivered_only = declared and declared <= (own['claim'] | own['artifact'] | own['effect'] | prior_refs[rid]) \
                    and not any(claims[cid]['value'] is None or claims[cid].get('target', {}).get('completion_gap')
                                for cid in own['claim'] | prior_refs[rid] if cid in claims)
                stopped = (req.get('request_root') and self.model_view_issue
                           and self.model_view_issue['code'] == 'execution_stopped')
                complete = not gap and (rid in reviewed_complete
                    or not (stopped or coverage_gaps[rid]) and (rid in semantic_coverage or delivered_only))
                if complete:
                    status,reason = "answered",""
                else:
                    reasons = [gap["reason"]] if gap else []
                    reasons.extend(coverage_gaps[rid])
                    if not reasons:
                        reasons.append("草案未提供对应片段。" if rid not in semantic_coverage and not delivered_only else "开放交付未核。")
                    status = ("partial" if fulfilled else gap["status"] if gap else
                              "not_computed" if req['claim_ids'] and not own['claim'] and not prior_refs[rid]
                              else "failed")
                    reason = " ".join(dict.fromkeys(reasons))
                    public_gaps.append((req,status,set(),coverage_gaps[rid],reason))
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
        # A chart lost before the commit is named by its own reviewed product.
        # The whole-turn notice is for a required chart that this answer neither
        # delivers nor names.
        stopped_chart = (self.model_view_issue or {}).get('stopped_chart')
        lost_charts = (self.model_view_issue or {}).get('lost_charts') or ()
        if lost_charts or any(decisions[part['part_id']]['disposition'] == 'accept' for part in chart_parts):
            stopped_chart = None
        renderer.add_requirement_gaps(public_gaps, audit_status=audit_status,
                                     issue_code=(self.model_view_issue or {}).get('code'),
                                     stopped_chart=stopped_chart, lost_charts=lost_charts,
                                     withheld_explanation=explanation_missing,
                                     delivery_scope_unknown=((self.model_view_issue or {}).get('code') == 'execution_stopped'
                                         and not any(part.get('stop_gap') is True for part in self.retained_text)))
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
                   "review_context":{"schema":AUDIT_REQUEST_SCHEMA}}
        from data_agent.agent.publication.review_contract import PROTOCOL
        payload['review_context']['wire_protocol'] = PROTOCOL
        if 'submission_trace' in draft: payload['submission_trace'] = draft['submission_trace']
        answer = AcceptedAnswer.create(payload)
        self._answer_cache = (raw_digest,answer)
        return answer
