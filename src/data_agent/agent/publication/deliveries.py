"""One host projection of necessary deliveries and verified receipt products.

Business declarations precede execution. Catalogue rows are rebuilt from native
claims and byte-verified artifacts, never from model completion or prose labels.
No catalogue state or second evidence ledger is persisted.
"""
import data_agent.agent.delivery_contracts as _owned_delivery_contracts
from copy import deepcopy
from data_agent.agent.publication.contracts import ContractError, encode, prior_delivery_products


def projected_gap(products, existing=None):
    """Settle only the delivery rows admitted by the caller's actual owner."""
    products = list(products)
    gaps = ([existing] if existing else []) + [p['gap'] for p in products if p['gap']]
    gap = None
    if gaps:
        statuses = {g['status'] for g in gaps}
        status = next(label for label in ('failed', 'needs_confirmation', 'evidence_insufficient', 'not_computed')
                      if label in statuses)
        gap = {'status': status, 'reason': '；'.join(dict.fromkeys(g['reason'] for g in gaps))}
    alternatives = [p['label'] for p in products if p['has_alternatives']]
    if alternatives:
        reason = '同一必要范围存在多个有效候选，结果尚未确定：' + '、'.join(alternatives) + '。'
        gap = {'status': 'evidence_insufficient', 'reason': (gap['reason'] if gap else '') + reason}
    return gap


def _kind(claim):
    target=claim.get("target",{}); tool=target.get("tool"); path=claim["basis_refs"][0]["result_path"]
    if "business_product" in target:
        return target.get("business_product",{}).get("kind")
    key=path[0]; value=claim["value"]
    if not target.get("deliverable",True): return None
    if claim.get("derivation",{}).get("operator")=="hypothesis_relation": return "hypothesis"
    if tool=="analyze_time_series": return "series" if key in {"trend","statistics","metrics","change_points","seasonality","aligned_rows"} and len(path)==1 else "measurement" if not isinstance(value,(dict,list)) else None
    if isinstance(value,(dict,list)): return "table"
    return "measurement"


def catalogue(claims, artifacts=(), effects=(), *, state=None, reuse=(), unchanged=()):
    """Only callers that resolved native proofs may supply these objects."""
    from data_agent.agent.context import get_current_context
    ctx=get_current_context()
    owner = state if state is not None else getattr(ctx, "analysis_state", None)
    receipts={r["id"]:r for r in getattr(owner,"tool_receipts",[]) if r.get("id")}
    def producing_ids(ids):
        return sorted({d for rid in ids for d in receipts.get(rid,{}).get("required_delivery_ids",[])})
    rows = []
    reused = {row['id']: row for row in reuse if row['id'] in unchanged}
    for claim in claims:
        if claim['id'] in reused:
            rows.append(reused[claim['id']])
            continue
        kind=_kind(claim)
        if kind is None: continue
        target=claim.get("target",{}); path=claim["basis_refs"][0]["result_path"]
        from data_agent.agent.publication.source_scope import validate_filter_source_scope
        filter_scope = validate_filter_source_scope(claim)
        product=target.get("business_product")
        parameters=product["parameters"] if product and product.get("kind") else target.get("parameters",{})
        identities={n:i for proof in claim["basis_refs"] for n,i in proof["data_identities"].items()}
        metrics={target["metric"]} if target.get("metric") else set()
        value=claim["value"]
        if product: metrics=set(product.get("metrics",[]))
        if not product and isinstance(value,list) and value and all(isinstance(r,dict) for r in value):
            metrics.update(set.intersection(*(set(r) for r in value)))
        if not product and isinstance(value,dict): metrics.update(k for k,v in value.items() if not isinstance(v,(dict,list)))
        quantity=product.get("quantity") if product else target.get("statistic")
        if quantity in {"accounting_net","business_sum","hypothesis_status"}: quantity="value"
        if claim.get("derivation",{}).get("operator")=="inclusive_calendar_days": quantity="calendar_days"
        if quantity is None:
            quantity={"diff":"difference","change_pct":"relative_change","day_count":"calendar_days", "row_count":"rows", "rows":"rows"}.get(path[-1],"value")
            if "exact_aggregates" in path and path[-1] in {"period_a","period_b","a","b"}: quantity="sum"
        declared=producing_ids(p["receipt_id"] for p in claim["basis_refs"])
        derivation=claim.get("derivation",{})
        members=[claim["id"]]
        rows.append({"id":claim["id"],"kind":kind,"claim_ids":members,"artifact_ids":[],
            "catalog_binding":deepcopy(claim["basis_refs"][0].get("catalog_binding")),
            "file_binding":deepcopy(claim["basis_refs"][0].get("file_binding")),
            "skills_binding":deepcopy(claim["basis_refs"][0].get("skills_binding")),
            "data_identities":deepcopy(identities),"metrics":sorted(metrics),"quantity":quantity,
            "subject_data_identities":deepcopy(target.get("subject_data_identities")),
            "source_scope":deepcopy(filter_scope),
            "parameters":deepcopy(parameters) if product else {k:deepcopy(v) for k,v in parameters.items() if k in _owned_delivery_contracts.BUSINESS_PARAMETERS},
            "hypothesis_ids":[target["hypothesis_id"]] if target.get("hypothesis_id") else [],
            "receipt_ids":list(dict.fromkeys(p["receipt_id"] for p in claim["basis_refs"])),
            "completion_gap":deepcopy(target.get("completion_gap")), "source_message_ref":target.get("source_message_ref"), "declared_delivery_ids":declared})
    for effect in effects:
        if effect['id'] in reused:
            rows.append(reused[effect['id']])
            continue
        rows.append({"id":effect["id"],"kind":"operation","claim_ids":[],"artifact_ids":[],"effect_ids":[effect["id"]],
            "operation":{"action":effect["action"],"arguments":deepcopy(effect["arguments"])},
            "data_identities":deepcopy(effect["before"].get("source_data_identities",{})),"metrics":[],"quantity":None,"parameters":{},
            "hypothesis_ids":[],"receipt_ids":[effect["receipt_id"]],"completion_gap":deepcopy(effect.get("completion_gap")),"declared_delivery_ids":producing_ids([effect["receipt_id"]])})
    for artifact in artifacts:
        if artifact['id'] in reused:
            rows.append(reused[artifact['id']])
            continue
        target=artifact.get("target",{})
        if not target.get("data_identities") or not target.get("receipt_id"): continue
        params=target.get("parameters",{})
        metrics=[params[k] for k in ("x","y","x_col","y_col","value_col","column") if isinstance(params.get(k),str) and params[k]]
        parameters={k:deepcopy(v) for k,v in params.items() if k in _owned_delivery_contracts.BUSINESS_PARAMETERS}
        if row_scope:=target.get('chart_binding',{}).get('output_scope',{}).get('row_scope'):
            parameters.update(deepcopy(row_scope))
        rows.append({"id":artifact["id"],"kind":"chart" if target.get("tool") in {"create_chart","plot_chart"} or artifact["type"] in {"chart","plot"} else "artifact",
            "claim_ids":[],"artifact_ids":[artifact["id"]],"data_identities":deepcopy(target["data_identities"]),
            "metrics":sorted(set(metrics)),"quantity":None,"parameters":parameters,
            "hypothesis_ids":[],"receipt_ids":[target["receipt_id"]],"completion_gap":deepcopy(chart_publication_gap(artifact) or target.get("completion_gap")),"declared_delivery_ids":producing_ids([target["receipt_id"]])})
    if len({r["id"] for r in rows})!=len(rows): raise ContractError("catalogue_identity", "交付目录身份重复。")
    return rows


def product_admissions(requirements, available):
    """Project offered, explicitly selectable and default products together."""
    requirements = list(requirements)
    active = [req for req in requirements if not req['withdrawn'] and not req.get('answer_constraint')]
    withdrawn_only = {cid for req in requirements if req['withdrawn'] for cid in req['claim_ids']} - {
        cid for req in active for cid in req['claim_ids']}
    admissions = {}
    for req in active:
        carried = prior_delivery_products(req)
        request = req.get('business_request', {})
        readback = request.get('arguments', {}).get('readback') if request.get('action') == 'continue_analysis' else None
        display = req.get('display_product_refs')
        for kind, products in available.items():
            key = kind + '_ids'
            prior = carried.get(kind, ())
            declared = req.get(key, []) + req.get('product_' + key, [])
            declared_set = set(declared)
            formal = declared_set.union(prior)
            required = set(req.get(key, [])).union(req.get('direct_product_refs', ()), prior)
            if kind in {'claim', 'artifact'} and req.get('request_root') and display is not None:
                direct = set(req.get('direct_product_refs', ())).union(prior)
            else:
                direct = required
            for ref in dict.fromkeys([*declared, *prior, *sorted(required - formal)]):
                if ref not in products or ref in req.get('disclosure_excluded_refs', ()):
                    continue
                roles = admissions.setdefault((kind, ref), {}).setdefault(req['id'], set())
                if ref in declared_set:
                    roles.add('declared')
                displayed = display is None or ref in display
                if kind != 'effect' and not displayed and ref not in prior:
                    continue
                if kind == 'claim':
                    owner_req = req if ref in declared_set else None
                    if not claim_is_result_product(products[ref], owner_req):
                        continue
                    if owner_req is not None and displayed:
                        roles.add('inline')
                if kind == 'artifact' and chart_publication_gap(products[ref]):
                    continue
                offered = kind != 'claim' or ref not in withdrawn_only
                selectable = ref in formal and (kind != 'claim' or ref in declared_set)
                if offered:
                    roles.add('candidate')
                if selectable:
                    roles.add('selected')
                    if offered and ref in direct and (ref not in prior or readback and ref in readback['product_refs']):
                        roles.add('default')
    return admissions


def chart_publication_gap(artifact):
    """Exact producer grade, never a title, model verdict or file existence.

    Exploratory artifacts remain in history. Missing historical
    grade grants no new formal delivery, including through fallback/readback.
    """
    target = artifact.get('target', {})
    if target.get('tool') != 'create_chart' and artifact.get('type') not in {'chart', 'plot'}:
        return None
    if target.get('chart_binding', {}).get('publication_level') == 'result_bound':
        return target.get('completion_gap')
    return {'status':'evidence_insufficient', 'reason':'该图仅为探索级或缺少可核的正式证据绑定，不能作为正式图表交付。'}


def matches_withdrawn_scope(business, row, *, include_request_withdrawals=False, declared=False):
    expected = business.get('source_data_identities', {})
    delivery_id = next(iter(row['declared_delivery_ids']), '') if declared else ''
    return any(matches({'id': delivery_id, 'kind': row['kind'], 'scope': change['scope']},
                       row, expected, explicit=True)
               for change in business.get('business_changes', ())
               if change.get('operation') == 'withdraw' and change.get('scope')
               and (include_request_withdrawals or not change.get('source_request')))


def formal_product_owners(admissions, *, selected=None, retained=None):
    """Project products eligible for formal presentation under the current owners.

    A model can select an eligible optional product. The same projection, with
    no selections, determines what the host can publish independently.
    """
    if retained is not None:
        return {key: eligible for key, owners in retained.items() if (eligible := [
            rid for rid in admissions.get(key, {}) if rid in owners and
            ('default' in (roles := admissions[key][rid]) or {'candidate', 'selected', 'declared'} <= roles)])}
    selected = selected or {}
    return {key: eligible for key, owners in admissions.items()
            if (eligible := [rid for rid, roles in owners.items()
                             if 'default' in roles
                             or ('selected' in roles and rid in selected.get(key, ()))])}


def subject_row(delivery, row, expected):
    """One fact, either its actual child or its verified parent-window subject."""
    proof = row.get('source_scope')
    if not isinstance(proof, dict) or proof.get('schema') != 'native_filter_scope.v1':
        return row
    sources = delivery.get('scope', {}).get('datasets', [])
    parent, child = proof['source_dataset'], proof['child_dataset']
    if sources == [child] and expected.get(child) == proof['child_data_identity']:
        projected = deepcopy(row)
        projected['subject_data_identities'] = {child: deepcopy(proof['child_data_identity'])}
        projected['parameters'] = {k: deepcopy(v) for k, v in row['parameters'].items()
                                   if k not in {'start_date', 'end_date', 'filters'}}
        return projected
    if sources == [parent] and expected.get(parent) == proof['source_data_identity']:
        projected = deepcopy(row)
        projected['subject_data_identities'] = {parent: deepcopy(proof['source_data_identity'])}
        projected['parameters'].update(deepcopy(proof['parameters']))
        return projected
    return row


def matches(delivery, row, expected, *, explicit=False):
    if delivery["kind"]!=row["kind"]: return False
    if delivery["id"] not in row["declared_delivery_ids"] and not explicit:
        return False
    row = subject_row(delivery, row, expected)
    scope=delivery["scope"]
    if delivery["kind"]=="operation" and scope.get("operation")!=row.get("operation"):return False
    if not set(scope.get("metrics",[])).issubset(row["metrics"]): return False
    if "quantity" in scope and scope["quantity"]!=row["quantity"]: return False
    if not set(scope.get("hypothesis_ids",[])).issubset(row["hypothesis_ids"]): return False
    if any(row["parameters"].get(k)!=v for k,v in scope.get("parameters",{}).items()): return False
    # A bounded observation cannot complete an unbounded original quantity.
    # Producer choice may change; its real window/filter cannot disappear.
    for key in ('period_a', 'period_b', 'start_date', 'end_date', 'filters'):
        actual_range = row['parameters'].get(key)
        if actual_range not in (None, '', [], {}) and key not in scope.get('parameters', {}):
            return False
    if _owned_delivery_contracts.is_file_scope(scope):
        return delivery["kind"]=="table" and isinstance(row.get("file_binding"),dict) and not row["data_identities"] and not scope.get("datasets")
    if _owned_delivery_contracts.is_catalog_scope(scope) and scope["parameters"]["catalog_output"]=="skills":
        return delivery["kind"]=="table" and isinstance(row.get("skills_binding"),dict) and not row["data_identities"] and not scope.get("datasets")
    if _owned_delivery_contracts.is_catalog_scope(scope):
        return delivery["kind"]=="table" and isinstance(row.get("catalog_binding"),dict) and row["parameters"].get("catalog_scope")=="current_visible" and all(row["data_identities"].get(n)==expected.get(n) and n in expected for n in scope.get("datasets",[]))
    sources=scope.get("datasets",[])
    if any(n not in expected for n in sources): return False
    subject = row.get("subject_data_identities")
    if subject is not None and (set(subject) != set(sources) or any(subject[n] != expected[n] for n in sources)):
        return False
    actual=row["data_identities"]
    # Unit bindings apply to the exact observed object. Lineage can preserve
    # arithmetic provenance, but cannot turn parent or composite declarations
    # into the current child's unit authority.
    if any(scope.get('parameters',{}).get(k) for k in ('source_unit_columns','formula_unit_columns')):
        if len(sources)!=1 or set(actual)!=set(sources) or actual[sources[0]]!=expected[sources[0]]:
            return False
    authorized_roots={encode(o) for n in sources for o in expected[n].get("source_origins",[])}
    for name in sources:
        identity=expected[name]
        if not any(current==identity or (identity.get("version_id") in current.get("ancestor_version_ids",[])
                and bool(identity.get("source_origins"))
                and {encode(o) for o in identity["source_origins"]}.issubset({encode(o) for o in current.get("source_origins",[])}))
                for current in actual.values()): return False
    # An actual extra source cannot borrow one authorized anchor. Derived
    # sources need replayable host ancestry; generated file names grant nothing.
    if any(name not in sources and (not i.get("source_origins")
            or not {encode(o) for o in i["source_origins"]}.issubset(authorized_roots)
            or not any(i.get("version_id")==expected[n].get("version_id") or expected[n].get("version_id") in i.get("ancestor_version_ids",[])
                or subject is not None and i.get("version_id") in expected[n].get("ancestor_version_ids",[]) for n in sources))
           for name,i in actual.items()): return False
    return True


def delivery_receipt_signature(receipt):
    """Identify a proven execution by its effective arguments and result."""
    from data_agent.agent.publication.contracts import encode
    if not receipt.get('structured_result_sha256') or not isinstance(receipt.get('method_parameters'),dict):
        return receipt.get('id')
    arguments=receipt['method_parameters']
    return encode([receipt.get('tool_name'), arguments, receipt.get('data_identities'),
                   receipt['structured_result_sha256']])


def delivery_candidates(rows, receipts):
    """Keep one producing group for each proven result and its exact inputs."""
    from data_agent.agent.publication.contracts import encode

    groups = {}
    for row in rows:
        group = tuple(sorted(row['receipt_ids']))
        groups.setdefault(group, []).append(row)
    distinct = {}
    for group, members in groups.items():
        # Charts and operation effects retain their physical identities.
        if any(row['artifact_ids'] or row.get('effect_ids') for row in members):
            distinct[group] = members
            continue
        proofs = [delivery_receipt_signature(receipts[rid]) if rid in receipts else rid for rid in group]
        scopes = [encode({key: row.get(key) for key in
            ('kind', 'quantity', 'metrics', 'data_identities', 'parameters', 'source_scope')})
                  for row in members]
        distinct.setdefault((tuple(sorted(proofs)), tuple(sorted(scopes))), members)
    return list(distinct.values())


def hypothesis_delivery_members(delivery, parts, claims, expected, *, rows):
    """Match current candidate measurements, without granting a semantic vote.

    The same matcher is used before the one review and for its exact saved
    fragment. Pending candidates alone never close a delivery.
    """
    scope = delivery['scope']
    inventory = {row['id']: row for row in rows}
    values = {claim['id']: claim.get('value') for claim in claims}
    members = []
    for part in parts:
        if (part.get('dataset') not in scope['datasets']
                or expected.get(part['dataset']) != part.get('source_data_identity')
                or scope.get('hypothesis_ids') and part['hypothesis_id'] not in scope['hypothesis_ids']):
            continue
        measured = [inventory[ref] for ref in part.get('claim_refs', ()) if ref in inventory]
        matched = []
        for row in measured:
            metrics = set(scope.get('metrics', ())) & set(row['metrics'])
            if (row['completion_gap'] or any(values.get(ref) is None for ref in row['claim_ids'])
                    or scope.get('metrics') and not metrics):
                continue
            # Reuse the exact current subject/window/ancestry matcher. A
            # verified filtered child is not an unrelated named source.
            member_scope = dict(scope, datasets=[part['dataset']])
            # The hypothesis is a proposition, not an unbounded measurement.
            # Its actual windows remain in the same review's execution input;
            # an explicitly declared window must still match exactly.
            member_scope['parameters'] = {**{key: value for key, value in row['parameters'].items()
                if key in {'period_a','period_b','start_date','end_date','filters'}}, **scope.get('parameters', {})}
            if 'metrics' in scope: member_scope['metrics'] = sorted(metrics)
            if 'hypothesis_ids' in scope: member_scope['hypothesis_ids'] = [part['hypothesis_id']]
            member_delivery = dict(delivery, scope=member_scope)
            member_row = dict(row, kind='hypothesis', hypothesis_ids=[part['hypothesis_id']],
                              declared_delivery_ids=[delivery['id']])
            if matches(member_delivery, member_row, expected, explicit=True): matched.append(row)
        measured = matched
        if not measured or not set(scope.get('metrics', ())) <= {metric for row in measured for metric in row['metrics']}:
            continue
        members.append((part, list(dict.fromkeys(ref for row in measured for ref in row['claim_ids']))))
    if (not set(scope['datasets']) <= {part['dataset'] for part, _ in members}
            or not set(scope.get('hypothesis_ids', ())) <= {part['hypothesis_id'] for part, _ in members}):
        return []
    return members


def project_deliveries(requirements, claims, artifacts=(), *, effects=(), product_gaps=(),
                       state=None, _trust_read_proof=None, rows=None, amendment_ownership=None,metadata_selection=None):
    if rows is None:
        rows = catalogue(claims, artifacts, effects, state=state)
    result = {}
    trust_options = {"read_proof":_trust_read_proof,"metadata_selection":metadata_selection}
    from data_agent.agent.context import get_current_context
    ctx=get_current_context()
    owner=state if state is not None else getattr(ctx,'analysis_state',None)
    receipts={r['id']:r for r in getattr(owner,'tool_receipts',[])}
    amendment_ownership = amendment_ownership or {}
    business_receipts = {}
    paths = {c['id']: c['basis_refs'][0]['result_path'] for c in claims}
    explicit_ids = {c['id'] for c in claims if c.get('target', {}).get('business_product', {}).get('kind')}
    def current_receipts(business):
        if business not in business_receipts:
            from data_agent.agent.request_requirements import business_receipt_current
            business_receipts[business] = {rid for rid, receipt in receipts.items()
                if business_receipt_current(owner, receipt, business_id=business)}
        return business_receipts[business]

    for req in requirements:
        if req.get("lifecycle_status")!="active": continue
        expected=req.get("source_data_identities",{})
        scope_owned=set()
        if req.get('confirmed_necessary_scope') and req.get('business_requirement_id'):
            scope_owned = current_receipts(req['business_requirement_id'])
        from data_agent.agent.request_requirements import business_delivery_proposals
        proposals=business_delivery_proposals(req)
        for delivery in [*req.get("necessary_deliveries",[]),*proposals]:
            if delivery['kind'] in _owned_delivery_contracts.OPEN_KINDS or delivery['kind'] == 'hypothesis':
                # A new relation is a formal reviewed fragment, not a closed
                # fact. It is settled by Service or the exact saved-AA reader.
                continue
            delivery_scope_owned=scope_owned
            need = delivery['id']
            proposed_sources=req.get('source_data_identities',{})
            proposed=next((origin for origin in req.get('request_obligations',()) if origin['delivery']['id']==need),None)
            matching_rows=rows
            if proposed is not None:
                continuation=req.get('business_continuation',{})
                delivery_scope_owned=current_receipts(continuation.get('owner_id',req.get('business_requirement_id',req['id'])))
                expected={**expected,**proposed_sources}
                if delivery['kind']=='operation':
                    # Same canonical proposed action, not a tool-name permit.
                    # Keep physical receipt IDs unchanged; only this semantic
                    # proposal's matching view names its exact successful call.
                    matching_rows=[]
                    for row in rows:
                        if row['kind']=='operation' and len(row['receipt_ids'])==1:
                            receipt=receipts[row['receipt_ids'][0]]
                            operation=row.get('operation');call_id=receipt.get('tool_call_id')
                            if (receipt.get('request_requirement_id')==req['id']
                                    and call_id==proposed.get('action_call_id') and operation==delivery['scope']['operation']
                                    and receipt['id'] in delivery_scope_owned):
                                row=dict(row,operation=operation,declared_delivery_ids=[*row['declared_delivery_ids'],need])
                        matching_rows.append(row)
            if req.get('request_root') and not req.get('confirmed_necessary_scope'):
                proof=amendment_ownership.get((req['id'],need))
                if (proof is not None and proof['delivery']==delivery
                        and proof['business_requirement_id']==req['business_requirement_id']
                        and all(req.get(k)==v for k,v in proof['request_source'].items())
                        and proof['source_data_identities']=={n:expected.get(n)
                            for n in delivery['scope']['datasets']}):
                    delivery_scope_owned = current_receipts(proof['business_requirement_id'])
            candidates = [r for r in matching_rows if matches(delivery, r, expected,
                explicit=bool(r['receipt_ids']) and set(r['receipt_ids']).issubset(delivery_scope_owned))
                and (not r.get('source_message_ref') or r['source_message_ref'] == req['source_message_ref'])]
            from data_agent.agent.publication.source_archives import trust_delivery_gap
            trust_gap = trust_delivery_gap(ctx.analysis_state, delivery, **trust_options) if ctx else None
            # Whole products cover their internal cells; retain a specific
            # child only when its business type/scope excludes the parent.
            candidates=[r for r in candidates if not any(other["id"]!=r["id"] and other["receipt_ids"]==r["receipt_ids"]
                and other["id"] in paths and r["id"] in paths and len(paths[other["id"]])<len(paths[r["id"]])
                and paths[r["id"]][:len(paths[other["id"]])]==paths[other["id"]] for other in candidates)]
            if trust_gap:
                candidates = []
            successful = [row for row in candidates if not row['completion_gap']]
            gaps = [] if successful else [row['completion_gap'] for row in candidates if row['completion_gap']]
            if trust_gap:
                gaps.append(trust_gap)
            associated={r["id"] for r in receipts.values() if delivery["id"] in r.get("required_delivery_ids",[])}
            # An attempted producer can fail before its products exist. Match
            # its sealed dispatch outputs to the original duty with the same
            # scope predicate, solely to attribute that failure, never as facts.
            def failed_output_ids(rid):
                if not any(g.get('receipt_id')==rid for g in product_gaps):return set()
                from .facts import load_execution_binding
                try:binding=load_execution_binding(ctx,receipts[rid])
                except (ValueError,OSError,KeyError,TypeError):return set()
                return {d['id'] for d in binding.get('execution_deliveries',[]) if matches(delivery,{
                    'kind':d['kind'],'declared_delivery_ids':[],
                    'metrics':d['scope'].get('metrics',[]),'quantity':d['scope'].get('quantity'),
                    'hypothesis_ids':d['scope'].get('hypothesis_ids',[]),
                    'parameters':d['scope'].get('parameters',{}),'operation':d['scope'].get('operation'),
                    'data_identities':binding.get('input_data_identities',{})},expected,explicit=True)}
            aliases={rid:failed_output_ids(rid) for rid in delivery_scope_owned}
            associated.update(rid for rid, ids in aliases.items() if ids)
            def concerns_source(gap):
                receipt=receipts.get(gap.get("receipt_id"),{})
                sources=set(receipt.get("dataset_refs",[])) | set(receipt.get("data_identities",{}))
                versions={v for identity in receipt.get("data_identities",{}).values()
                          for v in [identity.get("version_id"),*identity.get("ancestor_version_ids",[])] if v}
                required=set(delivery["scope"].get("datasets",[]))
                return not required or bool(required & sources) or any(expected.get(n,{}).get("version_id") in versions for n in required)
            invalid=[g for g in product_gaps if not candidates and g.get("receipt_id") in associated
                and (not g.get("delivery_ids") or delivery["id"] in g["delivery_ids"]
                     or bool(set(g['delivery_ids']) & aliases.get(g.get('receipt_id'),set()))) and concerns_source(g)]
            gaps.extend({"status":"failed" if g.get("code")=="result_contract_mismatch" else "evidence_insufficient","reason":"产物核验 ["+g.get("code","receipt_unavailable")+"]："+g["reason"]} for g in invalid)
            incompatible=[r for r in rows if r["id"] in explicit_ids and r["kind"]==delivery["kind"]
                and (delivery["id"] in r["declared_delivery_ids"]
                     or bool(r['receipt_ids']) and set(r['receipt_ids']).issubset(delivery_scope_owned))
                and set(delivery["scope"].get("metrics",[])).issubset(r["metrics"])
                and ("quantity" not in delivery["scope"] or delivery["scope"]["quantity"]==r["quantity"])]
            if not candidates and incompatible and not gaps:
                gaps.append({"status":"failed","reason":"product_scope_mismatch：实际产物的来源、指标、统计量或业务参数与声明不一致；不能要求用户补数据。"})
            if not candidates and not incompatible and not invalid and delivery["kind"]=="forecast":
                if ctx is not None and any(r.get("tool_name")=="forecast" and delivery["id"] in r.get("required_delivery_ids",[]) for r in ctx.analysis_state.tool_receipts):
                    gaps.append({"status":"evidence_insufficient","reason":"没有实际预测序列："+delivery["label"]+"。"})
            failure=req.get("source_binding",{}).get("operation_failures",{}).get(delivery["id"])
            if (not candidates and delivery["kind"]=="operation" and isinstance(failure,dict)
                    and failure.get("operation")==delivery["scope"].get("operation")):
                gaps.append({"status":"failed","reason":"操作失败 ["+failure["code"]+"]："+failure["reason"]})
            if len(gaps)>1:gaps=[{"status":"failed" if any(g["status"]=="failed" for g in gaps) else "evidence_insufficient","reason":"；".join(dict.fromkeys(g["reason"] for g in gaps))}]
            # Distinct executions retain their identities. Their number is
            # presentation metadata, not another original completion duty.
            producer_groups = delivery_candidates(successful or candidates, receipts)
            candidates = [row for group in producer_groups for row in group]
            result[delivery["id"]]={"requirement_id":req["id"],"kind":delivery["kind"],"label":delivery["label"],
                "catalogue_ids":[r["id"] for r in candidates],
                "has_alternatives":len(producer_groups) > 1,
                "claim_ids":list(dict.fromkeys(c for r in candidates for c in r["claim_ids"])),
                "artifact_ids":list(dict.fromkeys(a for r in candidates for a in r["artifact_ids"])),
                "effect_ids":list(dict.fromkeys(e for r in candidates for e in r.get("effect_ids",[]))),
                "gap":dict(gaps[0],reason=delivery["label"]+"（"+", ".join(delivery["scope"].get("hypothesis_ids",[]))+"）："+gaps[0]["reason"]) if gaps else None if candidates else {"status":"not_computed","reason":"尚无当前同来源、指标、窗口和类型的交付："+delivery["label"]+"（"+", ".join(delivery["scope"].get("hypothesis_ids",delivery["scope"].get("datasets",[])))+"）。"}}
    return rows,result








def claim_is_result_product(claim, requirement=None):
    """Pure product qualification after the original receipt/scope validation.

    A source reference alone is not a selected result. Keep the native product
    classification and the legacy scalar/table contract; never promote preview
    metadata, a non-deliverable target, or a different requirement's candidate.
    This function does not resolve proofs or grant execution permission.
    """
    if not isinstance(claim, dict):
        return False
    target = claim.get('target', {})
    if not isinstance(target, dict) or target.get('deliverable', True) is not True:
        return False
    if requirement is not None:
        if (requirement.get('withdrawn') or claim.get('id') not in
                requirement.get('claim_ids', []) + requirement.get('product_claim_ids', [])):
            return False
    if 'business_product' in target:
        from data_agent.agent.delivery_contracts import DELIVERY_KINDS
        product = target['business_product']
        return isinstance(product, dict) and product.get('kind') in DELIVERY_KINDS
    # The legacy catalogue treats a verified scalar as a measurement, including
    # a public review view which intentionally omits its receipt proof graph.
    if not isinstance(claim.get('value'), (dict, list)):
        return True
    if target.get('tool') == 'analyze_time_series':
        proofs = claim.get('basis_refs', [])
        path = proofs[0].get('result_path', []) if proofs else []
        return len(path) == 1 and path[0] in {'trend', 'statistics', 'metrics', 'change_points', 'seasonality', 'aligned_rows'}
    return True
