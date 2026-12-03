"""One host projection of the verified receipt products a request may show.

Catalogue rows are rebuilt from native claims and byte-verified artifacts,
never from model completion or prose labels. Which products answer the
original request is judged by the one semantic review.
"""

import data_agent.agent.delivery_contracts as _owned_delivery_contracts
from copy import deepcopy
import re
from data_agent.agent.publication.contracts import ContractError, encode, prior_delivery_products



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
    """Project offered and explicitly selectable products."""
    requirements = list(requirements)
    active = [req for req in requirements if not req['withdrawn'] and not req.get('answer_constraint')]
    withdrawn_only = {cid for req in requirements if req['withdrawn'] for cid in req['claim_ids']} - {
        cid for req in active for cid in req['claim_ids']}
    admissions = {}
    for req in active:
        carried = prior_delivery_products(req)
        request = req.get('business_request', {})
        display = req.get('display_product_refs')
        for kind, products in available.items():
            key = kind + '_ids'
            prior = carried.get(kind, ())
            declared = req.get(key, []) + req.get('product_' + key, [])
            declared_set = set(declared)
            formal = declared_set.union(prior)
            for ref in dict.fromkeys([*declared, *prior]):
                if ref not in products:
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
    return admissions


def explicitly_requests_chart(text):
    """Read direct chart instructions for the stopped-turn notice only."""
    english_action = r'(?:give|show|include|add|make|create|draw|generate|produce|provide|display)'
    chinese_action = r'(?:生成|绘制|制作|画|做|给我|提供|附上|加上|输出)'
    chinese_type = r'(?:趋势|柱状|折线|散点|饼|对比|可视化)'
    chinese_subject = r'(?:(?!(?:并|只要|不要|不用|别|取消))[\u3400-\u9fff]){0,18}?'
    directive = re.compile(
        rf"\b(?:(?P<en_cancel>do not|don't|skip|omit|cancel|no|without)\s+(?:{english_action}\s+(?:(?:me|us)\s+)?)?"
        rf"|{english_action}\s+(?:(?:me|us)\s+)?(?:[\w \t-]+?\band\s+(?=(?:a|an|the|one)\s+))?)"
        r"(?:(?:a|an|the|any|one)\s+)?"
        r"(?:(?:bar|line|pie|scatter|trend|comparison)\s+)?(?:charts?|plots?|graphs?|visualizations?)\b"
        rf"|(?:(?P<zh_cancel>不用|不要|无须|无需|不必|取消|别)\s*(?:再\s*)?(?:{chinese_action})?|{chinese_action})"
        rf"\s*(?:一[张幅个份]\s*{chinese_subject}|{chinese_subject}(?={chinese_type}))?"
        rf"(?:{chinese_type}?图(?:表)?|可视化)",
        re.IGNORECASE,
    )
    requested = False
    for match in directive.finditer(text):
        requested = not (match['en_cancel'] or match['zh_cancel'])
    return requested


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
    """Products the author selected, or that an accepted answer retained, under the current owners.

    Nothing enters a formal answer without a selection: the host offers products
    and never publishes one on its own.
    """
    if retained is not None:
        return {key: eligible for key, owners in retained.items() if (eligible := [
            rid for rid in admissions.get(key, {}) if rid in owners and
            {'candidate', 'selected', 'declared'} <= admissions[key][rid]])}
    selected = selected or {}
    return {key: eligible for key, owners in admissions.items()
            if (eligible := [rid for rid, roles in owners.items()
                             if 'selected' in roles and rid in selected.get(key, ())])}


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
