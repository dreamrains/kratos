"""Application ownership of one current publication snapshot and answer."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from data_agent.config import get_config
from data_agent.agent.execution_authorization import require_tool_permission as _require_execution_permission
from data_agent.session.history import load_canonical_history
from .contracts import ContractError, HostSnapshot, encode, digest, SCHEMA, READABLE_SCHEMAS, PURPOSES, parse_draft, strict_loads
from .facts import load_receipt_result, resolve_artifact
from .native import resolve_native_products, resolve_hypothesis_claims
from .requirements import update_requirements, bind_requirements, project_requirements, target_datasets, presentation_applies
from .service import PublicationService



CONSULTATION_INTENTS = {"simple_response","knowledge_qa","analysis_consultation","intent_negotiation","data_requirement"}


def current_request_uses_data(loop):
    latest=next((m.get("request_id") for m in reversed(loop.messages) if m.get("role")=="user" and m.get("request_id")),None)
    current=set(loop.context.turn_requirement_ids)
    return any(r.get("lifecycle_status")=="active" and r.get("presentation_role") != "constraint" and ((r.get("uses_data",False) if r.get("request_root") else r["semantic_kind"]!="knowledge") or r.get("necessary_deliveries")) and (r["id"] in current or r.get("source_message_ref")==latest) for r in loop.context.analysis_state.answer_requirements)




def _chart_completion_binding(session_id, receipt, result, binding):
    if receipt.get("tool_name") != "create_chart" or (receipt.get("arguments", {}).get("chart_type") != "heatmap" and not result.get("chart_metadata_ref")):
        return {}
    root = (get_config().sessions_resolved / session_id).resolve()
    ref = result.get("chart_metadata_ref", "")
    full = (root / ref).resolve()
    if not ref.startswith("charts/") or full.parent != root / "charts" or full.suffix != ".json":
        raise ContractError("chart_metadata", "图表元数据引用越界。")
    raw = full.read_bytes()
    sha = "sha256:" + hashlib.sha256(raw).hexdigest()
    if sha != result.get("chart_metadata_sha256"):
        raise ContractError("chart_metadata", "图表元数据字节已变化。")
    metadata = json.loads(raw.decode("utf-8"))
    if any(metadata.get(key) != result.get(key) for key in ("correlation_audit", "observation_audit", "aggregation_audit", "completion_gap")):
        raise ContractError("chart_metadata", "图表范围与原回执不一致。")
    if result.get("artifact_path") != f"sessions/{session_id}/charts/{full.stem}.html":
        raise ContractError("chart_metadata", "图表回执与元数据文件不一致。")
    if metadata.get("filename") != full.with_suffix(".html").name:
        raise ContractError("chart_metadata", "图表元数据与图文件不一致。")
    identity = binding.get("data_identities", {}).get(metadata.get("dataset"), {})
    if identity and any(metadata.get("data_identity", {}).get(k) != identity.get(k) for k in ("version_id", "fingerprint")):
        raise ContractError("chart_metadata", "图表来源版本与回执不一致。")
    args=receipt.get('arguments',{})
    # Preserve the existing raw nonmissing-column count proof in the original
    # chart verifier. A generic quality flag must not decide whether it runs.
    if (metadata.get('aggregation_audit',{}).get('method')=='count'
            and args.get('aggregation')=='count' and args.get('chart_type') in {'bar','line','stacked_bar','pie'}
            and args.get('scale_mode','') in {'','raw'}
            and not any(args.get(key) for key in ('result_ref','data_json','label_columns'))):
        from data_agent.agent.context import get_current_context
        context=get_current_context();name=args.get('data') or metadata.get('dataset')
        source=binding['data_identities'].get(name)
        if (context is None or context.session_id!=session_id or not source
                or not context.workspace._publication_chart_count_matches(name,source,args,metadata)):
            raise ContractError('chart_count_contract','原计数图的分组、有效计数或实际图值与原输入不一致。')
    return {"completion_gap": deepcopy(metadata.get("completion_gap")),
            "chart_binding": {"metadata_ref": ref, "metadata_sha256": sha, "result_sha256": binding["result_sha256"]}}


def collect_products(state, session_id, *, receipt_ids=None, _read_attempt=0):
    """Rebuild current products from the existing immutable receipt ledger."""
    claims,identities,gaps,artifacts,artifact_targets,effects=[],{},[],[],{},[]
    for receipt in state.tool_receipts:
        if receipt.get('exploration_only'): continue
        # Business selection is execution provenance, not an extra public
        # delivery or completion obligation for the original question.
        if receipt.get('tool_name') in {'start_analysis','continue_analysis'}: continue
        rid=receipt.get("id")
        if not rid or receipt_ids is not None and rid not in receipt_ids: continue
        try:
            from .native import OPERATION_TOOLS,operation_requested,resolve_operation_effect
            if operation_requested(receipt.get("tool_name"),receipt.get("arguments",{})):
                effect=resolve_operation_effect(session_id=session_id,receipt_id=rid)
                if effect is not None:
                    effects.append(effect);identities.update(effect["data_identities"])
                if receipt["tool_name"] not in {"transform_data","top_n","synthesize_time_series","run_python"} or not receipt['arguments'].get('inputs',True):continue
            _,_,result,binding=load_receipt_result(session_id=session_id,receipt_id=rid)
            if isinstance(result, dict) and result.get("artifact_path"):
                target = {"dataset": receipt.get("arguments", {}).get("name") or next(iter(binding["data_identities"])), "tool": receipt["tool_name"], "parameters": deepcopy(receipt.get("arguments", {})), "data_identities":deepcopy(binding["data_identities"]), "receipt_id":rid}
                target.update(_chart_completion_binding(session_id, receipt, result, binding))
                artifact_targets[result["artifact_path"]] = target
                identities.update(binding["data_identities"])
            from .products import read_products
            resolved, missing = read_products(state, receipt)
            claims.extend(resolved)
            gaps.extend(missing)
            identities.update(binding["data_identities"])
            for claim in resolved:
                for proof in claim["basis_refs"]: identities.update(proof["data_identities"])
        except (ValueError,OSError,KeyError,TypeError,OverflowError) as exc:
            from .native import RESULT_FIELDS
            if receipt.get("tool_name") in set(RESULT_FIELDS) | OPERATION_TOOLS | {"describe_dataset","compare_periods","create_chart"}:
                gaps.append({"receipt_id":rid,"reason":str(exc),"code":getattr(exc,"code","receipt_unavailable")})
    for reference in state.hypothesis_sets:
        try:
            path=Path(reference["artifact_path"])
            candidate=json.loads(path.read_text(encoding="utf-8"))
            resolved,missing=resolve_hypothesis_claims(session_id=session_id,hypothesis_set=candidate,evidence_records=state.evidence_records)
            claims.extend(resolved); gaps.extend(missing)
            for claim in resolved:
                for basis in claim["basis_refs"]: identities.update(basis["data_identities"])
        except (ValueError,OSError,KeyError,TypeError) as exc:
            gaps.append({"hypothesis_id":reference.get("id"),"reason":str(exc)})
    # Actual existing artifact manifest; no model-created path or synthetic chart.
    from data_agent.session.history import list_artifacts
    for reference in list_artifacts(session_id):
        try:
            path=reference.get("path","")
            if reference.get("source")=="publication": continue
            root=(get_config().sessions_resolved/session_id).resolve()
            full=Path(path)
            if not full.is_absolute():
                parts=Path(path.replace("\\", "/")).parts
                full=root.joinpath(*parts[2:]) if len(parts)>2 and parts[:2]==("sessions",session_id) else (get_config().sessions_resolved.parent/path).resolve()
            if not full.is_relative_to(root): continue
            sha=reference["sha256"]
            artifact=resolve_artifact(session_id=session_id,artifact_id=reference["id"],path=full.relative_to(root).as_posix(),
                kind=reference.get("type","artifact"),description=reference.get("description") or full.name,expected_sha256=sha)
            if path not in artifact_targets:
                continue
            artifact["target"] = artifact_targets[path]
            artifacts.append(artifact)
        except (ValueError,OSError,KeyError,TypeError): continue
    # Technical source trust applies to each actual product, independently of
    # whether a producer's output was an original necessary delivery. Keep the
    # execution receipt/effect; unavailable or blocked source proof cannot be
    # offered as a business fact through the native request-root path.
    from .deliveries import catalogue
    from data_agent.agent.artifact_refs import trust_delivery_gap, begin_collect_read_proof
    excluded_claims,excluded_artifacts=set(),set()
    read_proof = begin_collect_read_proof(state, session_id, reuse=_read_attempt == 0)
    try:
        for row in catalogue(claims,artifacts,state=state):
            if not row['data_identities']:continue
            scope={'datasets':sorted(row['data_identities'])}
            if row['parameters']:scope['parameters']=deepcopy(row['parameters'])
            if row['metrics']:scope['metrics']=row['metrics']
            if row['quantity'] is not None:scope['quantity']=row['quantity']
            gap=trust_delivery_gap(state,{'kind':row['kind'],'scope':scope}, read_proof=read_proof)
            if gap:
                excluded_claims.update(row['claim_ids'])
                excluded_artifacts.update(row['artifact_ids'])
                for rid in row['receipt_ids']:
                    missing={'receipt_id':rid,'code':'source_trust','reason':gap['reason'],
                             'datasets':sorted(row['data_identities']),'scope':deepcopy(scope)}
                    if missing not in gaps:gaps.append(missing)
        stable = read_proof.finish()
    finally:
        read_proof.close()
    if not stable:
        # Discard ALL first-pass products and gaps. Rebuild the same original
        # interface once with ordinary reads, still followed by a fresh fence.
        # This repeats no tool, Provider call or persistence transaction.
        if _read_attempt == 0:
            return collect_products(state, session_id, receipt_ids=receipt_ids, _read_attempt=1)
        raise ContractError('source_trust_changed', '来源证明在只读快照构造期间持续变化，未交付复用结果。')
    claims=[c for c in claims if c['id'] not in excluded_claims]
    artifacts=[a for a in artifacts if a['id'] not in excluded_artifacts]
    return claims,artifacts,gaps,identities,effects


def answer_sources_current(loop, snapshot):
    """Current source versions and source-existence predicates for exact reuse."""
    if any(not loop.context.workspace._receipt_identity_matches(name, identity)
           for name, identity in snapshot['data_identities'].items()):return False
    for requirement in snapshot['requirements']:
        for item in requirement.get('verified_limits', []):
            if item['kind'] in {'dataset_absence','dataset_presence'}:
                if loop.context.workspace._publication_dataset_exists(item['dataset']) != (item['kind']=='dataset_presence'):
                    return False
    return True


def answer_baselines(loop, history=None):
    """Verified canonical accepted objects offered as comparison, never facts."""
    history = history or load_canonical_history(loop.session_id)
    registered = {r['answer_id']: r for r in loop.context.analysis_state.accepted_answers}
    goals = {r['id']: r for r in loop.context.analysis_state.answer_requirements
             if r.get('lifecycle_status') == 'active' and (r['semantic_kind'] == 'result' or r.get('request_root'))}
    result = []
    from data_agent.session.public_messages import public_messages
    for message in public_messages(list(history.messages),loop.session_id):
        ref = message.get('answer_ref')
        if not ref or registered.get(ref['answer_id']) != ref:
            continue
        try:
            answer = read_answer(loop.session_id, ref)
            if message.get('content')!=answer['body']:continue
            source = answer['source_snapshot']
            ids = [r['id'] for r in source['requirements'] if r['id'] in goals and not r['withdrawn']]
            if not ids or not answer_sources_current(loop, source):
                continue
            result.append({'answer_id': answer['answer_id'], 'session_id': loop.session_id,
                'turn_id': answer['turn_id'], 'content_sha256': answer['content_sha256'], 'body': answer['body'],
                 'source_requirement_ids': ids, 'requirement_outcomes':deepcopy(answer['requirement_outcomes']),
                'published_products':[{'kind':p['kind'],'ref':p['ref']} for p in answer['render_trace']
                    if p['kind'] in {'claim','artifact','effect'} and p['disposition']=='accepted'],
                'requirements': [{k:v for k,v in r.items() if k not in {'answer_baseline','business_answer_baselines'}} for r in source['requirements']],
                'data_identities': source['data_identities']})
        except (ValueError, OSError, KeyError, TypeError):
            continue
    return result


def business_answer_baselines(loop,history,answers,business_id,request_id):
    """All exact earlier answers of this business, read-only across versions.

    Unlike rewrite baselines, retired obligations remain historical evidence.
    Canonical answer refs and business membership select them, never latest or
    matching prose. They grant no current facts or execution authority.
    """
    state=loop.context.analysis_state
    sources={r['source_message_ref'] for r in state.answer_requirements
        if r.get('business_requirement_id')==business_id or r['id']==business_id}
    registered={r['answer_id']:r for r in state.accepted_answers}
    result=[];source=None
    from data_agent.session.public_messages import public_messages
    for message in public_messages(list(history.messages),loop.session_id):
        if message.get('role')=='user' and message.get('request_id'):source=message['request_id']
        if source==request_id:break
        ref=message.get('answer_ref')
        if source not in sources or not ref:continue
        if registered.get(ref['answer_id'])!=ref or ref['answer_id'] not in answers:
            raise ContractError('business_answer_baseline','原业务历史接受答案的规范归属或原件不可核。')
        answer=answers[ref['answer_id']];snap=answer['source_snapshot']
        if message.get('content')!=answer['body']:raise ContractError('business_answer_baseline','原业务接受正文与规范归属不一致。')
        result.append({'answer_id':answer['answer_id'],'session_id':loop.session_id,'turn_id':answer['turn_id'],
            'content_sha256':answer['content_sha256'],'body':answer['body'],
            'source_requirement_ids':[r['id'] for r in snap['requirements'] if not r['withdrawn']],
            'requirements':[{k:v for k,v in r.items() if k not in {'answer_baseline','business_answer_baselines'}} for r in snap['requirements']],
            'data_identities':deepcopy(snap['data_identities'])})
    return result


def source_lookups(loop, history, request_id):
    """Project current source existence from original call messages, never prose.

    This is available context for the one review, not another original duty or
    a failure ledger. Publication rechecks storage rather than trusting a reason.
    """
    from data_agent.agent.execution_scope import dataset_arguments_for_tool
    from data_agent.tools.registry import registry
    start = next((i for i in range(len(history.messages)-1, -1, -1)
                  if history.messages[i].get('role') == 'user'
                  and history.messages[i].get('request_id') == request_id), None)
    if start is None:return []
    roots = {r['id'] for r in loop.context.analysis_state.answer_requirements
             if r.get('request_root') and r.get('source_message_ref') == request_id
             and r.get('lifecycle_status') == 'active'}
    from .requirements import selected_business_owners
    owners = roots | selected_business_owners(loop.context.analysis_state, roots).keys()
    calls, result = {}, []
    for index, message in enumerate(history.messages[start+1:], start+1):
        if message.get('role') == 'assistant':
            for call in message.get('tool_calls', []):
                if call['id'] in calls:
                    raise ContractError('call_gap_identity', '当前原请求的工具调用身份重复，不能投影缺口。')
                calls[call['id']] = (call.get('function', {}), index)
        issue = message.get('tool_issue', {})
        if message.get('role') != 'tool':continue
        call_id = message.get('tool_call_id')
        original = calls.pop(call_id, None)
        if (issue.get('fault_scope') != 'call' or issue.get('recoverability') != 'correct_proposal'
                or not owners.intersection(issue.get('requirement_ids', []))):continue
        call, call_index = original if original is not None else ({}, None)
        if not call or call.get('name') != issue.get('tool_name'):
            raise ContractError('call_gap_identity', '缺口没有本次原工具调用归属。')
        arguments = call.get('arguments', {})
        if isinstance(arguments, str):arguments = strict_loads(arguments)
        for name in dataset_arguments_for_tool(registry, call['name'], arguments):
            exists = loop.context.workspace._publication_dataset_exists(name)
            item = {'kind':'dataset_presence' if exists else 'dataset_absence','dataset':name,'source_request_id':request_id,
                    'tool_call_id':call_id,'tool_name':call['name'],'call_message_index':call_index}
            if item not in result:result.append(item)
    return result


def snapshot_for_turn(loop):
    state=loop.context.analysis_state
    loop._auto_save()
    history=load_canonical_history(loop.session_id)
    from .requirements import load_confirmed_scope_requirements
    effective_requirements=load_confirmed_scope_requirements(state,history)
    from data_agent.session.history import list_artifacts
    confirmations=current_confirmation_refs(loop)
    # Prior completion is a projection of the same accepted objects, not a second ledger.
    answers={}
    prior_outcomes={}
    for reference in state.accepted_answers:
        try:
            answer=read_answer(loop.session_id,reference)
            answers[answer["answer_id"]]=answer
            prior_outcomes.update({r["requirement_id"]:r["status"] for r in answer["requirement_outcomes"]})
        except (ValueError,OSError,KeyError,TypeError):
            continue
    kind=getattr(loop.context.turn_intent,"intent_type","")
    mode="result_followup" if kind=="result_followup" else "consultation" if kind in CONSULTATION_INTENTS else "analysis"
    current=set(loop.context.turn_requirement_ids)
    last_request=next((m.get("request_id") for m in reversed(history.messages) if m.get("role")=="user" and m.get("request_id")),None)
    lookups = source_lookups(loop, history, last_request)
    current.update(r["id"] for r in state.answer_requirements if r.get("source_message_ref")==last_request or r.get("retired_by",{}).get("source_message_ref")==last_request or any(ref["source_message_ref"]==last_request for ref in r.get("continuation_refs",[])))
    business_ids={r.get('business_requirement_id') for r in state.answer_requirements if r['id'] in current and r.get('business_requirement_id')}
    from types import SimpleNamespace
    scoped=SimpleNamespace(answer_requirements=[r for r in effective_requirements if presentation_applies(r,last_request) and
        (r["id"] in current or (mode!="consultation" and r.get("lifecycle_status")=="active" and
            (r.get('business_requirement_id') in business_ids if business_ids else not r.get('request_root') and prior_outcomes.get(r["id"])!="answered")))],
        hypothesis_sets=deepcopy(state.hypothesis_sets),business_roots=state.answer_requirements,
        tool_receipts=state.tool_receipts, analysis_plan=state.analysis_plan)
    # A consultation label does not erase explicit same-turn data obligations.
    # Pure knowledge still scopes out old unfinished analysis requirements above.
    if mode=="consultation" and current_request_uses_data(loop):
        mode="analysis"
    source_answers={r["source_answer_id"]:answers[r["source_answer_id"]] for r in scoped.answer_requirements if r.get("source_answer_id") in answers}
    current_deliveries={d["id"] for req in scoped.answer_requirements for d in req.get("necessary_deliveries",[])}
    relevant=set(loop.context.turn_receipt_ids) | {p["receipt_id"] for answer in source_answers.values() for c in answer["source_snapshot"]["claims"] for p in c["basis_refs"]}
    relevant.update(e["receipt_id"] for answer in source_answers.values() for e in answer["source_snapshot"].get("effects",[]))
    relevant.update(r["id"] for r in state.tool_receipts if current_deliveries.intersection(r.get("required_delivery_ids",[])))
    owners = {r['id'] for r in scoped.answer_requirements if r.get('lifecycle_status') == 'active'}
    relevant.update(r['id'] for r in state.tool_receipts if owners.intersection(r.get('requirement_ids', [])))
    # Explicit adoption must be possible for a prior native product. Rebuild
    # verified products from the same ledger; matching here exposes candidates,
    # never grants delivery ownership or writes an old execution binding.
    from .deliveries import catalogue, matches
    all_claims, all_artifacts, all_gaps, _, all_effects = collect_products(state,loop.session_id)
    for row in catalogue(all_claims, all_artifacts, all_effects):
        if any(matches(d,row,req.get("source_data_identities",{}),explicit=True)
               and row.get("source_message_ref") in {None,req["source_message_ref"]}
               for req in scoped.answer_requirements if req.get("lifecycle_status")=="active"
               for d in req.get("necessary_deliveries",[])):
            relevant.update(row["receipt_ids"])
    claims=[c for c in all_claims if all(p["receipt_id"] in relevant for p in c["basis_refs"])]
    artifacts=[a for a in all_artifacts if a.get("target",{}).get("receipt_id") in relevant]
    effects=[e for e in all_effects if e["receipt_id"] in relevant]
    gaps=[g for g in all_gaps if g.get("receipt_id") in relevant or g.get("hypothesis_id")]
    identities={n:i for c in claims for p in c["basis_refs"] for n,i in p["data_identities"].items()}
    for product in artifacts+effects:
        identities.update(product.get("target",product).get("data_identities",{}))
    # Data existence alone cannot turn pure knowledge into an analysis.
    if mode=="consultation" or not any(r.get("lifecycle_status")=="active" for r in scoped.answer_requirements): claims,identities,artifacts,effects=[],{},[],[]
    bindings=bind_requirements(scoped,claims,artifacts,effects=effects,source_answers=source_answers,product_gaps=gaps)
    for req in scoped.answer_requirements:
        if (mode == "result_followup" and req.get("lifecycle_status") == "active"
                and req["id"] in current and req["semantic_kind"] == "presentation" and req.get("presentation_role") != "constraint" and not req.get("source_answer_id") and not req.get('context_sources')):
            binding = bindings.setdefault(req["id"], {})
            binding.update(claim_ids=[], artifact_ids=[], open_purposes=[], gap={"status":"evidence_insufficient",
                "reason":"当前请求没有可定位的原接受答案。下一步：请指定需要解释的原答案。"})
        if req.get("lifecycle_status")=="active":
            # A concrete host execution failure is the reason no dataset was
            # installed; a generic missing-input diagnosis must not overwrite it.
            if bindings.get(req["id"], {}).get("gap", {}).get("status") == "failed":
                continue
            if any(not loop.context.workspace._receipt_identity_matches(name,identity) for name,identity in req.get("source_data_identities",{}).items()):
                bindings.setdefault(req["id"],{})["gap"]={"status":"evidence_insufficient","reason":"原业务目标的来源版本已变化："+", ".join(name for name,identity in req.get("source_data_identities",{}).items() if not loop.context.workspace._receipt_identity_matches(name,identity))+"；保留其他同版独立交付，变化来源须显式换版。"}
                continue
            missing=[name for name in target_datasets(req) if not loop.context.workspace._publication_dataset_exists(name)]
            if missing:
                binding=bindings.setdefault(req["id"],{})
                binding["gap"]={"status":"evidence_insufficient","reason":"当前会话没有数据集："+", ".join(missing)+"。下一步：请上传对应文件。"}
    if mode=="result_followup":
        owned={cid for value in bindings.values() for key in ("claim_ids","context_claim_ids") for cid in value.get(key,[])}
        claims=[c for c in claims if c["id"] in owned]
    projected=project_requirements(scoped,history,bindings)
    baselines = {b['answer_id']: b for b in answer_baselines(loop, history)}
    for req in projected:
        original=next(r for r in scoped.answer_requirements if r['id']==req['id'])
        aid = original.get('source_answer_id')
        if aid and aid in baselines:
            req['answer_baseline'] = baselines[aid]
        elif aid:
            req['gap'] = {'status':'evidence_insufficient', 'reason':'原接受答案正文、归属或来源版本不可核；不能以当前产品替代改写基线。'}
        if req.get('request_root') and req['source_turn']==last_request:
            bound=original.get('business_requirement_id')
            owner=(bound if bound and bound!=original['id'] else original.get('prior_business_requirement_id'))
            if owner:
                req['business_answer_baselines']=business_answer_baselines(loop,history,answers,owner,last_request)
    from .deliveries import project_deliveries
    _,delivery_projection=project_deliveries(scoped.answer_requirements,claims,artifacts,effects=effects,product_gaps=gaps)
    canonical={r["id"]:r for r in scoped.answer_requirements}
    for req in projected:
        original=canonical[req["id"]]
        changed=[n for n,i in original.get("source_data_identities",{}).items() if not loop.context.workspace._receipt_identity_matches(n,i)]
        missing=[n for n in target_datasets(original) if not loop.context.workspace._publication_dataset_exists(n)]
        if (req.get("gap") or {}).get("status")=="failed":req["gap_context"]={"code":"execution_failed","datasets":target_datasets(original)}
        elif original.get("source_binding",{}).get("status")=="pending":req["gap_context"]={"code":"source_replacement_pending","datasets":target_datasets(original)}
        elif changed:req["gap_context"]={"code":"source_version_changed","datasets":changed}
        elif missing:req["gap_context"]={"code":"dataset_missing","datasets":missing}
        req["pending_deliveries"]=[]
        req["verified_limits"]=(deepcopy(lookups) if original.get('request_root')
                                and original.get('source_message_ref') == last_request else [])
        business = original.get('business_requirement_id', original['id'])
        owners = {r['id'] for r in scoped.answer_requirements
                  if r.get('lifecycle_status') == 'active'
                  and (r['id'] == original['id'] or r.get('business_requirement_id', r['id']) == business)}
        for gap in gaps:
            item = gap.get('public_context')
            if (item and item['kind'] == 'source_unit'
                    and owners.intersection(gap.get('requirement_ids', []))
                    and item not in req['verified_limits']):
                req['verified_limits'].append(deepcopy(item))
        for d in canonical[req["id"]].get("necessary_deliveries",[]):
            p=delivery_projection.get(d["id"])
            if p is not None and p["gap"]:
                scope=d["scope"]
                req["pending_deliveries"].append({"id":d["id"],"kind":d["kind"],"datasets":scope.get("datasets",[]),
                    "metrics":scope.get("metrics",[]),"quantity":scope.get("quantity"),"status":p["gap"]["status"],"hypothesis_ids":scope.get("hypothesis_ids",[])})
            for gap in gaps:
                item=gap.get("public_context")
                if not item:continue
                unit=item["kind"]=="source_unit" and d["id"] in gap.get("delivery_ids",[])
                hypothesis=(item["kind"]=="hypothesis_pending" and d["kind"]=="hypothesis"
                    and gap.get("plan_id")== (state.analysis_plan or {}).get("id")
                    and item["dataset"] in d["scope"].get("datasets",[])
                    and (not d["scope"].get("hypothesis_ids") or item["hypothesis_id"] in d["scope"]["hypothesis_ids"]))
                if (unit or hypothesis) and item not in req["verified_limits"]:req["verified_limits"].append(deepcopy(item))
    snapshot=HostSnapshot.freeze(session_id=loop.session_id,turn_id=getattr(loop,"_publication_turn_id","turn"),
        history_revision=history.revision,requirement_revision=state.requirement_revision,mode=mode,
        requirements=projected,claims=claims,artifacts=artifacts,effects=effects,data_identities=identities,
        plan_id=(state.analysis_plan or {}).get("id", ""),uses_result_context=mode=="result_followup",confirmation_refs=confirmations,
        hypotheses=[deepcopy(g['semantic_part']) for g in gaps if g.get('semantic_part')
            and any(r.get('business_requirement_id', r['id']) == g.get('business_requirement_id')
                    for r in scoped.answer_requirements if r.get('lifecycle_status') == 'active')])
    loop._publication_runtime=(None,snapshot,history,gaps)
    return snapshot


def publication_prompt(loop, *, base_prompt=""):
    snapshot=snapshot_for_turn(loop)
    instruction = """<accepted_answer_contract>
选择实际提供的业务工具并给出其真实参数；宿主在执行前登记正式步骤，返回真实结果、来源与限制。工具发现不授予执行权限。
submit_answer提交实质开放内容；rewrite_answer选择本次answer_slots提供的source_answer、audience和scope。同一响应只提交一个终稿，不与执行工具混批。
submit_answer的products选择本次product_slots中的正文产品，省略只保留原显式必要产品；完整产品保留工作台。rewrite_answer保留所选原答案实际交付的产品。
展示选择不改变原请求义务、必要效果或完成标准。解释和条件建议沿原一次审核；保持单位、范围和证据强度，建议不表示已经执行。无需生成内部ID、SHA或revision。
</accepted_answer_contract>
"""
    from data_agent.llm.request_policy import resolve_request_budget
    from data_agent.llm.client import _convert_tools
    cfg = get_config()
    model = getattr(loop.client, "model_id", None)
    if not isinstance(model, str): model = cfg.model_id
    output = getattr(loop.client, "max_tokens", None)
    if type(output) is not int: output = cfg.max_tokens
    policy = resolve_request_budget(model, cfg, output)
    messages = loop._provider_messages() or []
    messages = [{k:v for k,v in m.items() if k not in {"reply_id", "publication_rejected"}} for m in messages]
    tools = loop._tools_for_current_round()
    tools = _convert_tools(tools) if tools else None
    def measure(value):
        system = base_prompt + "\n\n" + instruction + encode(value)
        return policy.estimate([{"role":"system","content":system}] + messages, tools)["tokens"]
    from .turns import request_source_view
    source = request_source_view(loop)
    context = model_publication_context(snapshot, loop.context.analysis_state, request_id=source['request_id'],
                                        budget=policy.input_allowance, measure=measure,
                                        soft_budget=cfg.publication_soft_tokens, product_gaps=loop._publication_runtime[3])
    loop._publication_model_view_issue = context.get("model_view_issue")
    context.pop("snapshot_digest", None)
    original_snapshot = snapshot.as_dict()
    loop._publication_terminal_requirements = original_snapshot['requirements']
    available = {kind: {p['id']: p for p in original_snapshot[key]} for kind, key in
                 (('claim', 'claims'), ('artifact', 'artifacts'), ('effect', 'effects'))}
    uploads = getattr(loop, '_current_uploads', {})
    context['current_uploads'] = {k:deepcopy(v) for k,v in uploads.items() if k != 'request_id'} if uploads.get('request_id') in {None,source['request_id']} else {}
    loop._publication_request_source = source
    context['request_source'] = {'message_ref': source['message_ref'], 'spans': [
        {'ref': span['ref'], 'text': span['text']} for span in source['spans']]}
    from .products import public_product_contracts
    context["selected_method_contracts"] = public_product_contracts({d['name'] for d in loop._tools_for_current_round()})
    context["reusable_products"] = []
    context['reusable_answers'] = answer_baselines(loop)
    context['answer_slots'] = {'answer_'+str(i):b['answer_id'] for i,b in enumerate(context['reusable_answers'])}
    from .requirements import business_task_binding
    context['business_tasks'] = business_task_binding(loop.context)
    from .turns import prior_request_slots
    context['request_slots'] = prior_request_slots(loop)
    # The current canonical request is independent of the persistent business.
    from data_agent.session.history import load_canonical_history
    current_message = next((m for m in reversed(load_canonical_history(loop.session_id).messages)
        if m.get('role') == 'user' and m.get('request_id')), {})
    current_request = next((r for r in loop.context.analysis_state.answer_requirements
        if r.get('request_root') and r.get('source_message_ref') == current_message.get('request_id')), None)
    context['business_binding'] = deepcopy(current_request.get('business_request')) if current_request else None
    context['reusable_artifacts'] = []
    context['reusable_effects'] = []
    if context['reusable_answers']:
        # Offer the same byte-verified chart/effect objects that an exact
        # accepted baseline rendered. Prior prose grants no current authority.
        baseline_ids = {b['answer_id'] for b in context['reusable_answers']}
        traces = [t for ref in loop.context.analysis_state.accepted_answers if ref['answer_id'] in baseline_ids
                  for t in read_answer(loop.session_id, ref)['render_trace'] if t['disposition'] == 'accepted']
        current_claims, current_artifacts, _, _, current_effects = collect_products(loop.context.analysis_state, loop.session_id)
        claim_ids = {cid for baseline in context['reusable_answers'] for req in baseline['requirements']
                     if req['id'] in baseline['source_requirement_ids']
                     for cid in req['claim_ids'] + req.get('context_claim_ids', [])}
        for product in current_claims:
            if product['id'] not in claim_ids:
                continue
            existing = available['claim'].get(product['id'])
            if existing is not None and existing != product:
                raise ContractError('product_identity', '当前可用产品身份重复且原件不一致。')
            available['claim'][product['id']] = product
            context['reusable_products'].append({k:deepcopy(product[k]) for k in (
                'id','label','value','unit','scope','limitations','target') if k in product})
        for kind, products in (('artifact', current_artifacts), ('effect', current_effects)):
            selected = {t['ref'] for t in traces if t['kind'] == kind}
            for product in products:
                if product['id'] not in selected:
                    continue
                available[kind][product['id']] = product
                context['reusable_' + ('artifacts' if kind == 'artifact' else 'effects')].append(deepcopy(product))
    # Presentation choices are offered by the same immutable request frame.
    # They are not answer targets, requirements, or another product store.
    eligible = {kind:set() for kind in available}
    for req in original_snapshot['requirements']:
        if req['withdrawn']:continue
        for kind,key in (('claim','claim_ids'),('artifact','artifact_ids'),('effect','effect_ids')):
            eligible[kind].update(req.get(key, []) + req.get('product_'+key, []))
    context['product_slots'] = {}
    for kind in eligible:
        for ref in sorted(eligible[kind]):
            p = available[kind][ref]
            context['product_slots']['product_'+str(len(context['product_slots']))] = {
                'kind':kind, 'ref':ref,
                **{k:deepcopy(p[k]) for k in ('label','scope','unit','target','limitations') if k in p}}
    # Read handles project the same receipt originals; they grant no new
    # filesystem authority and never replace the immutable publication proof.
    receipts={r['id']:r for r in loop.context.analysis_state.tool_receipts}
    detail_handles={}
    for row in context['product_slots'].values():
        p=available[row['kind']][row['ref']]
        for proof in p.get('basis_refs', []):
            receipt=receipts.get(proof['receipt_id'])
            if receipt and receipt.get('detail_ref'):
                ref=receipt['detail_ref']
                detail_handles[receipt['id']]={'receipt_id':receipt['id'],'result_ref':ref['path'],
                    'file_sha256':ref['sha256'].removeprefix('sha256:')}
    context['product_details']=list(detail_handles.values())
    # Check the final actual view, including uploads, exact baselines and slots.
    # A capacity gap cannot erase verified products or approve unread prose.
    if not context.get('model_view_issue') and measure(context)>policy.input_allowance:
        context['model_view_issue']={'code':'publication_context_size',
            'reason':'必要交付及上下文超过当前模型完整请求的token容量预算；原件与产品保留，开放解释未核。'}
    if context.get('model_view_issue'):
        from .turns import answer_owner
        owner=answer_owner(original_snapshot['requirements'],source['request_id'])
        context['answer_request']={'text':owner['source_request'],
            'claim_refs':owner.get('context_claim_ids',owner['claim_ids'])}
        context['claims']=[]
        context.pop('catalog_context',None)
        context['reusable_products']=[]
        context['model_view_instruction']='容量不足；可用product_slots选择原已核产品，开放解释本轮未核。原必要义务不变，不得宣称全部完成。'
    loop._publication_model_view_issue=context.get('model_view_issue')
    loop._publication_request_view = context
    loop._publication_terminal_products = available
    return instruction+encode(context)


def model_publication_context(snapshot, state, *, budget,product_gaps=(),measure=None,soft_budget=None,request_id=None):
    """Project the same immutable authority; proofs never occupy model slots.

    Necessary products and explanation context keep complete values and limits.
    Unrequested details remain in original receipts. Shared metadata is interned
    without changing it; a soft token target never removes a required item.
    """
    host = snapshot.as_dict()
    if measure is None:
        from data_agent.llm.request_policy import count_request_tokens
        cfg = get_config()
        measure = lambda value: count_request_tokens(cfg.model_id, [{"role":"system","content":encode(value)}], tokenizer_path=cfg.model_tokenizer)["tokens"]
    # A model view has no completion authority. The complete host snapshot and
    # original receipts remain unchanged, including unrequested audit tables.
    visible = {cid for req in host["requirements"] if not req["withdrawn"] for cid in req["claim_ids"]}
    for req in host["requirements"]:
        if not req["withdrawn"]:
            visible.update(req.get("context_claim_ids", req["claim_ids"]))
    from .deliveries import catalogue, matches
    reusable = {}
    for row in catalogue(host["claims"],host["artifacts"],host.get("effects",[])):
        ids=[d["id"] for req in state.answer_requirements if req.get("lifecycle_status")=="active"
             and req["id"] in {r["id"] for r in host["requirements"]}
             for d in req.get("necessary_deliveries",[])
             if matches(d,row,req.get("source_data_identities",{}),explicit=True)
             and row.get("source_message_ref") in {None,req["source_message_ref"]}]
        if ids:
            reusable[row["id"]]=ids
            visible.update(row["claim_ids"])
    deferred = [c for c in host["claims"] if c["id"] not in visible]
    view_host = deepcopy(host)
    view_host["claims"] = [c for c in view_host["claims"] if c["id"] in visible]
    # Internal parent/child obligations stay in the frozen host snapshot. The
    # model authors content for the canonical request, never a goal assignment.
    context = {"snapshot_digest":snapshot.digest, **{k:v for k,v in view_host.items() if k!='requirements'}}
    if request_id is not None:
        from .turns import answer_owner
        owner = answer_owner(host['requirements'], request_id)
        context['answer_request'] = {'text':owner['source_request'],
                                    'claim_refs':owner.get('context_claim_ids',owner['claim_ids'])}
        if owner.get('business_context'):context['business_task']=deepcopy(owner['business_context'])
        if owner.get('business_answer_baselines'):context['business_history']=deepcopy(owner['business_answer_baselines'])
    from .deliveries import project_deliveries
    rows, projection=project_deliveries(state.answer_requirements,host["claims"],host["artifacts"],effects=host.get("effects",[]),product_gaps=product_gaps)
    context["catalogue_fields"]=["id","kind","metrics","quantity","parameters","declared_delivery_ids"]
    context["reusable_products"]=[{"id":cid,"delivery_ids":ids} for cid,ids in reusable.items()]
    context["execution_steps"]=[{"step_id":step["step_id"],"dataset_inputs":step.get("dataset_inputs",[]),
        "delivery_ids":[d["id"] for d in step.get("required_deliveries",[])]}
        for step in (state.analysis_plan or {}).get("method_plan",[])
        if step.get("step_id") and step.get("required_deliveries")]
    from data_agent.agent.context import get_current_context
    active_context=get_current_context()
    active_scope=getattr(active_context,"workspace_scope",None)
    context["current_step_id"]=active_scope.step_id if active_scope is not None and active_scope.active else None
    context["delivery_projection"]={did:{"catalogue_ids":r["catalogue_ids"],"gap":r["gap"],"has_alternatives":r['has_alternatives']} for did,r in projection.items()}
    # Show only business-matched ownership. The complete predispatch step
    # membership stays in immutable receipts and need not repeat on every row.
    matched_ids = {}
    for did, produced in projection.items():
        for cid in produced["catalogue_ids"]:
            matched_ids.setdefault(cid, []).append(did)
    for row in rows:
        row["declared_delivery_ids"] = matched_ids.get(row["id"], [])
    context["catalogue"]=[[row[k] for k in context["catalogue_fields"]] for row in rows if row["artifact_ids"] or row.get("effect_ids")]
    catalogue_by_claim={r["id"]:r for r in rows if r["claim_ids"]}
    tables = {"scopes":[],"limitations":[],"targets":[],"parameters":[]}
    indexes = {key:{} for key in tables}
    def intern(key, value):
        encoded = encode(value)
        if encoded not in indexes[key]:
            indexes[key][encoded] = len(tables[key])
            tables[key].append(deepcopy(value))
        return indexes[key][encoded]
    def target_view(target):
        value=deepcopy(target)
        if "parameters" in value:value["parameters_ref"]=intern("parameters",value.pop("parameters"))
        product=value.get("business_product")
        if isinstance(product,dict) and "parameters" in product:
            product["parameters_ref"]=intern("parameters",product.pop("parameters"))
        return value
    # A fixed column schema removes repeated field names without losing IDs.
    context["claim_fields"] = ["id","label","value","unit","scope_ref","limitations_ref","target_ref","delivery_kind","quantity","declared_delivery_ids"]
    context["claims"] = [[c["id"],c["label"],deepcopy(c["value"]),c["unit"],
                          intern("scopes",c["scope"]),intern("limitations",c["limitations"]),
                          intern("targets",target_view(c["target"])) if "target" in c else None,
                          catalogue_by_claim.get(c["id"],{}).get("kind"),catalogue_by_claim.get(c["id"],{}).get("quantity"),
                          catalogue_by_claim.get(c["id"],{}).get("declared_delivery_ids",[])]
                         for c in view_host["claims"]]
    context["catalog_context"] = tables
    context["model_view_schema"] = "publication_model_view.v1"
    context["model_view_instruction"] = "claims每行按claim_fields命名；delivery_kind非空的claim ID同时是宿主目录ID；scope_ref/limitations_ref/target_ref为catalog_context数组精确索引；target及其business_product的parameters_ref精确引用catalog_context.parameters，参数没有省略或改变。完整证明只在宿主，引用原ID，不补值或猜路径。"
    receipts = {r["id"]:r for r in state.tool_receipts}
    deferred_details = {}
    for claim in deferred:
        for proof in claim["basis_refs"]:
            receipt = receipts.get(proof["receipt_id"])
            if receipt is None: continue
            key = (receipt["id"], proof["result_sha256"])
            item = deferred_details.setdefault(key, {"receipt_id":receipt["id"], "result_ref":receipt["detail_ref"]["path"],
                         "result_sha256":proof["result_sha256"], "file_sha256":receipt["detail_ref"]["sha256"].removeprefix("sha256:"), "claim_ids":[]})
            if claim["id"] not in item["claim_ids"]: item["claim_ids"].append(claim["id"])
    context["deferred_details"] = list(deferred_details.values())
    # The soft target never truncates a required value or excludes a source.
    # Expand to the actual whole-request allowance; split only at its hard bound.
    context["model_view_instruction"] += " Python仍须执行前声明业务参数并符合current_step_id范围，不可事后补写。execution_steps列出原步骤及允许交付参数；compare_periods可原生完成窗口合计和ratio_of_sums，不必绕行Python。未请求且非解释所需的结果仅列于deferred_details；原件可用read_file及expected_sha256=file_sha256读取，不得把未读详情编成结论。预算按完整请求token核算，软目标不改变必答分母。"
    if soft_budget is not None:
        from data_agent.llm.request_policy import count_request_tokens
        cfg = get_config()
        view_tokens = count_request_tokens(cfg.model_id, [{"role":"system","content":encode(context)}], tokenizer_path=cfg.model_tokenizer)["tokens"]
        context["model_view_budget"] = {"soft_target_tokens":soft_budget, "expanded_past_soft_target":view_tokens > soft_budget}
    if measure(context) <= budget:
        return context
    # Metadata alone can exceed the budget. Retain every goal identity, expose
    # the boundary, and let the same service deliver all verified host facts.
    # The model cannot approve open prose when it did not consume this view.
    return {"snapshot_digest":snapshot.digest,"model_view_schema":"publication_model_view.v1",
            "model_view_issue":{"code":"publication_context_size","reason":"必要交付及上下文超过当前模型完整请求的token容量预算；宿主保留全部已核事实，开放解释本轮未核，需分批完成。"},
            "requirements":[{"id":r["id"],"source_turn":r["source_turn"],"withdrawn":r["withdrawn"]} for r in host["requirements"]],
            "claims":[],"artifacts":[],"model_view_instruction":"必要目录超预算；仅用实际submit_answer通道提交content=[]，宿主保留事实及容量缺口。不得补值、生成未核解释或宣称全部完成。"}


def _archive_candidate(loop, snapshot, raw, reasons):
    from data_agent.session.history import _write_json_atomic
    from .contracts import PreparedDraft
    issued = raw.snapshot_digest if isinstance(raw,PreparedDraft) else None
    raw = raw.encoded if isinstance(raw,PreparedDraft) else raw
    raw_digest = digest(raw)
    identity = digest(encode([snapshot.digest, raw_digest, issued]))[7:]
    path = get_config().sessions_resolved / loop.session_id / "publication_rejected" / ("candidate_" + identity[:24] + ".json")
    path.parent.mkdir(parents=True,exist_ok=True)
    _write_json_atomic(path, {"schema":"publication_candidate.v2", "session_id":loop.session_id,
        "turn_id":snapshot.as_dict()["turn_id"], "snapshot_digest":snapshot.digest,
        "draft_digest":raw_digest, "prepared_snapshot_digest":issued, "raw_draft":raw, "reasons":reasons})


def publish(loop,raw):
    snapshot=snapshot_for_turn(loop)
    from .contracts import PreparedDraft
    try:
        if isinstance(raw, PreparedDraft):
            if raw.snapshot_digest != snapshot.digest:
                raise ContractError('stale_terminal_products', '终稿快照已经变化。')
        else: parse_draft(raw,snapshot.digest)
    except ContractError as exc:
        _archive_candidate(loop,snapshot,raw,[{"code":exc.code,"reason":str(exc)}])
        # The typed admission already built this draft. An invalid internal
        # document is a host contract fault, never a second model JSON task.
        raise ContractError('request_terminal_draft', '宿主终稿合同错误：'+exc.code, path=exc.path) from exc
    def auditor(request):
        client=loop.auxiliary_llm_client or loop.client
        from data_agent.llm.client import LLMClient
        if isinstance(client,LLMClient): client=client.for_purpose()
        from .audit import AUDIT_INSTRUCTIONS, audit_tool_definition, admit_review, review_view
        system = AUDIT_INSTRUCTIONS
        from data_agent.llm.client import bind_request_purpose
        with bind_request_purpose("publication_review"):
            response=client.chat([{ "role":"user","content":encode(review_view(request))}],system=system,tools=[audit_tool_definition(request)])
        return admit_review(request,response)
    cache=getattr(loop,"_publication_service",None)
    if cache is None or cache.snapshot.digest!=snapshot.digest:
        # One audit budget belongs to this turn even if a late snapshot changed.
        used=getattr(loop,"_publication_audit_used",False)
        def once(request):
            if getattr(loop,"_publication_audit_used",False): raise ContractError("audit_budget","本轮审核额度已使用。")
            loop._publication_audit_used=True
            return auditor(request)
        cache=PublicationService(snapshot,auditor=None if used else once,model_view_issue=getattr(loop,"_publication_model_view_issue",None))
        loop._publication_service=cache
    answer=cache.publish(raw)
    loop._accepted_answer=answer.as_dict()
    rejected=[t for t in loop._accepted_answer["render_trace"] if t["disposition"] in {"reject","rejected","unassessed"}]
    if rejected or loop._accepted_answer["issues"]:
        _archive_candidate(loop,snapshot,raw.encoded if isinstance(raw,PreparedDraft) else raw,loop._accepted_answer["issues"]+rejected)
    return loop._accepted_answer["body"],None


def read_answer(session_id,reference):
    root=(get_config().sessions_resolved/session_id).resolve()
    path=(root/reference["path"]).resolve()
    if not path.is_relative_to(root/"analyses") or path.suffix!=".json":
        raise ContractError("answer_path","接受答案引用越界。")
    raw=path.read_bytes()
    if "sha256:"+hashlib.sha256(raw).hexdigest()!=reference["sha256"]:
        raise ContractError("answer_digest","接受答案产物摘要不一致。")
    answer=json.loads(raw)
    if answer["session_id"]!=session_id or answer["answer_id"]!=reference["answer_id"] or answer["schema"] not in READABLE_SCHEMAS:
        raise ContractError("answer_identity","接受答案身份不一致。")
    if digest(answer["body"])!=answer["content_sha256"] or answer["content_sha256"]!=reference["content_sha256"]:
        raise ContractError("answer_body","接受答案正文摘要不一致。")
    return answer


def commit(loop,assistant_msg,final_text):
    from data_agent.session.history import commit_accepted_answer
    answer=getattr(loop,"_accepted_answer",None)
    if not answer or answer["body"]!=final_text:
        return "终局没有同一接受答案身份，未发布。"
    try:
        previous=[m for m in loop.messages if m.get("answer_id")==answer["answer_id"]]
        if previous:
            if len(previous)!=1 or read_answer(loop.session_id,previous[0]["answer_ref"])["body"]!=final_text:
                raise ContractError("answer_replay", "答案重复提交身份冲突。")
            return None
        snapshot=loop._publication_service.snapshot
        current=load_canonical_history(loop.session_id)
        if current.revision!=snapshot.as_dict()["history_revision"] or loop.context.analysis_state.requirement_revision!=snapshot.as_dict()["requirement_revision"]:
            raise ContractError("publication_revision","终局生成后规范历史或需求已变化。")
        if (loop.context.analysis_state.analysis_plan or {}).get("id", "")!=snapshot.as_dict()["plan_id"]:
            raise ContractError("publication_plan","终局生成后原计划身份已变化。")
        for claim in snapshot.as_dict()["claims"]:
            source=claim.get("derivation",{}).get("source_artifact")
            if source:
                refs=[r for r in loop.context.analysis_state.hypothesis_sets if r.get("id")==source["id"] and r.get("sha256")==source["sha256"]]
                if len(refs)!=1: raise ContractError("publication_hypothesis","终局生成后注册假设来源已变化。")
                resolve_artifact(session_id=loop.session_id,artifact_id=source["id"],path=source["path"],kind=source["type"],description=source["description"],expected_sha256=source["sha256"])
        from data_agent.session.workspace import workspace
        for dataset,identity in snapshot.as_dict()["data_identities"].items():
            if not workspace._receipt_identity_matches(dataset,identity):
                raise ContractError("publication_data_version","终局生成后相关数据版本已变化。")
        if current_confirmation_refs(loop)!=snapshot.as_dict()["confirmation_refs"]:
            raise ContractError("publication_confirmation", "终局生成后确认身份已变化。")
        proofs={p["receipt_id"]:p for c in snapshot.as_dict()["claims"] for p in c["basis_refs"]}
        for rid,proof in proofs.items():
            _,_,_,binding=load_receipt_result(session_id=loop.session_id,receipt_id=rid)
            if binding["result_sha256"]!=proof["result_sha256"] or binding.get("catalog_binding")!=proof.get("catalog_binding") or binding.get("file_binding")!=proof.get("file_binding") or binding.get("skills_binding")!=proof.get("skills_binding") or binding.get("mcp_binding")!=proof.get("mcp_binding"):
                raise ContractError("publication_receipt", "终局生成后原结果已变化。")
        from .native import resolve_operation_effect
        for effect in snapshot.as_dict().get("effects",[]):
            if resolve_operation_effect(session_id=loop.session_id,receipt_id=effect["receipt_id"])!=effect:
                raise ContractError("publication_effect","终局生成后操作对象、参数或权限已变化。")
        for artifact in answer["artifact_refs"]:
            resolve_artifact(session_id=loop.session_id,artifact_id=artifact["id"],path=artifact["path"],kind=artifact["type"],description=artifact["description"],expected_sha256=artifact["sha256"])
            if artifact.get("target", {}).get("chart_binding"):
                _, receipt, result, binding = load_receipt_result(session_id=loop.session_id, receipt_id=artifact["target"]["receipt_id"])
                checked = _chart_completion_binding(loop.session_id, receipt, result, binding)
                if any(artifact["target"].get(k) != checked[k] for k in checked):
                    raise ContractError("chart_metadata", "热图范围证明在终局生成后已变化。")
        # A new relevant receipt can change the final answer without changing
        # any proof already present in the earlier publication snapshot.
        if snapshot_for_turn(loop).digest != snapshot.digest:
            raise ContractError("publication_snapshot", "终局生成后当前交付快照已变化。")
        if snapshot.as_dict()["mode"]=="consultation" and not snapshot.as_dict()["uses_result_context"]:
            assistant_msg["context_kind"]="knowledge"
        committed=commit_accepted_answer(loop.session_id,loop.messages,assistant_msg,loop.context.analysis_state,answer,current,loop._build_session_meta())
        loop.messages[:]=committed
        loop._last_jsonl_idx=len(loop.messages)
        return None
    except Exception as exc:
        return "最终回答未能可靠保存，未发布成功结果："+type(exc).__name__+"。"


def export_current_answer_deliveries(loop, _require_permission=_require_execution_permission):
    """Approved post-commit operation: preserve the sole AcceptedAnswer bytes."""
    from data_agent.tools.report import export_assistant_reply,_conversation_outputs
    from .native import operation_spec,resolve_operation_effect
    from .renderer import effect_text
    from data_agent.utils.atomic_files import rollback_atomic_writes
    answer=getattr(loop,"_accepted_answer",None)
    if not answer:return
    owners=[m for m in loop.messages if m.get("answer_id")==answer["answer_id"]]
    if len(owners)!=1 or not owners[0].get("reply_id"):raise ContractError("operation_reply","Saved answer has no unique reply owner.")
    owner=owners[0];source={"reply_id":owner["reply_id"],"answer_ref":deepcopy(owner["answer_ref"])}
    if read_answer(loop.session_id,source["answer_ref"])!=answer:raise ContractError("operation_reply","Saved answer changed before export.")
    state=loop.context.analysis_state;plan=state.analysis_plan or {}
    current={r["id"] for r in answer["source_snapshot"]["requirements"] if not r["withdrawn"]}
    request_id=next((m['request_id'] for m in reversed(loop.messages) if m.get('role')=='user' and m.get('request_id')),None)
    for req in state.answer_requirements:
        if req["id"] not in current or req.get("lifecycle_status")!="active":continue
        pending={d['id']:(d,None) for d in req.get('necessary_deliveries',[])}
        # Native deferred calls are execution proposals of this exact original
        # request. They schedule an actual effect after persistence, without
        # manufacturing a new necessary delivery or accepting a producer flag
        # as proof that an export already happened.
        from .facts import load_receipt_result
        for registered in list(state.tool_receipts):
            if (registered.get('tool_name')!='export_conversation'
                    or req.get('source_message_ref')!=request_id
                    or registered.get('request_requirement_id')!=req['id']
                    or registered.get('arguments',{}).get('reply_target')!='current_answer'):
                continue
            try:
                _,receipt,result,_=load_receipt_result(session_id=loop.session_id,receipt_id=registered['id'],operation=True)
            except (ValueError,OSError,KeyError,TypeError):
                loop._post_commit_export_failed=True
                loop._post_commit_export_notice='报告导出失败；原分析答案已保存，延后导出请求原件不可核。'
                continue
            if result.get('status')!='deferred' or result.get('reply_target')!='current_answer':continue
            spec=operation_spec('export_conversation',receipt['arguments'])
            for d in receipt.get('execution_deliveries',[]):
                if (d.get('kind')=='operation' and d.get('scope',{}).get('operation')==spec
                        and d['id'] in receipt.get('required_delivery_ids',[])
                        and d.get('requirement_id')==req['id']):
                    pending[d['id']]=(d,receipt)
        for delivery,accepted in pending.values():
            op=delivery.get("scope",{}).get("operation",{})
            if delivery["kind"]!="operation" or op.get("action")!="export_conversation" or op.get("arguments",{}).get("reply_target")!="current_answer":continue
            steps=[step for step in plan.get("method_plan",[]) if req["id"] in step.get("requirement_ids",[]) and any(d.get("id")==delivery["id"] for d in step.get("required_deliveries",[]))]
            if accepted is None and len(steps)!=1:continue
            args=operation_spec("export_conversation",op["arguments"])["arguments"]
            prior=[r for r in state.tool_receipts if r.get("tool_name")=="export_conversation" and delivery["id"] in r.get("required_delivery_ids",[])]
            done=False
            for receipt in prior:
                try:
                    effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=receipt["id"])
                    if effect and effect.get("details",{}).get("source_reply")==source:done=True;break
                except (ValueError,OSError,KeyError,TypeError):pass
            if done:continue
            failure=req.get("source_binding",{}).get("operation_failures",{}).get(delivery["id"],{})
            if failure.get("source_reply")==source:
                loop._post_commit_export_failed=True
                loop._post_commit_export_notice=failure["reason"]
                continue
            before_receipts=deepcopy(state.tool_receipts)
            before_requirements=deepcopy(state.answer_requirements)
            before_turn_receipts=list(loop.context.turn_receipt_ids)
            binding=loop._capture_tool_execution_binding("export_conversation",args)
            if accepted is not None:
                for key in ('plan_id','plan_sha256','step_id','task_id','task_plan_id','execution_deliveries','method','method_parameters','input_data_identities'):
                    if key in accepted:binding[key]=deepcopy(accepted[key])
            else:
                binding.update(plan_id=plan["id"],plan_sha256=plan["plan_sha256"],step_id=steps[0]["step_id"])
            binding.update(request_requirement_id=req['id'],requirement_ids=[req["id"]],required_delivery_ids=[delivery["id"]])
            binding["operation_binding"]["source_reply"]=deepcopy(source)
            turn_state=getattr(loop.context,"turn_state",None)
            try:
                _require_permission(loop,"export_conversation")
                if turn_state is not None:
                    turn_state.ensure_can_call("export_conversation",args,source_version=source["answer_ref"]["sha256"])
                    turn_state.record_tool_call("export_conversation",args,source_version=source["answer_ref"]["sha256"])
                with rollback_atomic_writes():
                    result=export_assistant_reply(loop.session_id,format=args["format"],reply_id=source["reply_id"],title=args["title"],include_charts=args["include_charts"],_in_transaction=True)
                    if result.get("error"):raise ValueError(result["error"])
                    result.update(parameters=args,source_reply=deepcopy(source))
                    result["outputs"]=_conversation_outputs(loop.session_id,result)
                    if read_answer(loop.session_id,source["answer_ref"])!=answer:raise ValueError("Original accepted answer changed during export")
                    rid=loop._record_turn_tool_result("export_conversation",encode(result),args,"post_commit_"+delivery["id"],result,execution_binding=binding)
                    if not rid:raise ValueError("Original export receipt could not be saved")
                    effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
                    notice=effect_text(effect);state.save()
                    if turn_state is not None:turn_state.record_tool_success()
            except Exception as exc:
                state.tool_receipts=before_receipts
                state.answer_requirements=before_requirements
                loop.context.turn_receipt_ids=before_turn_receipts
                result={"error":"Current accepted report export failed: "+str(exc),"error_type":"conversation_export_failed","source_reply":source}
                loop._record_turn_tool_result("export_conversation",encode(result),args,"post_commit_failed_"+delivery["id"],result,execution_binding=binding)
                notice="报告导出失败；原分析答案已保存。"
                failed_req=next(r for r in state.answer_requirements if r["id"]==req["id"])
                failed_req.setdefault("source_binding",{}).setdefault("operation_failures",{}).setdefault(delivery["id"],{"code":"conversation_export_failed","reason":notice}).update(source_reply=deepcopy(source),details=deepcopy(result))
                state.save()
                loop._post_commit_export_failed=True
                if turn_state is not None:turn_state.record_tool_error("export_conversation",args,result["error"])
            loop._post_commit_export_events.append({"type":"tool_call","name":"export_conversation","tool_call_id":"post_commit_"+delivery["id"],"arguments":args,"round":0})
            loop._post_commit_export_notice="；".join(filter(None,[getattr(loop,"_post_commit_export_notice",""),notice]))
            from data_agent.tools.registry import ToolResult
            web=ToolResult.from_str(encode(result)).to_web()
            web['summary']=notice
            loop._post_commit_export_events.append({"type":"tool_result","name":"export_conversation","tool_call_id":"post_commit_"+delivery["id"],"web":web,"duration_ms":0})


class ReadOnlySessionError(ValueError):
    """Stored sessions from a different runtime protocol remain read only."""


def is_read_only_session(stored):
    """Explicit incompatible protocols stay read only even without messages."""
    return bool(stored and stored.get("publication_schema") != SCHEMA
                and (stored.get("messages") or stored.get("publication_schema") not in (None, "")))


def require_writable(session_id):
    from data_agent.session.history import load_session
    if is_read_only_session(load_session(session_id)):
        raise ReadOnlySessionError("旧会话仅供查阅和导出，请新建会话开始分析。")


def current_confirmation_refs(loop):
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.confirmation.models import ConfirmationStatus
    loaded=ConfirmationStore(get_config().sessions_resolved,loop.session_id).read_only()
    if loaded.integrity_status!="ok": return []
    return [dict({k:getattr(r,k) for k in ("confirmation_id","response_id","session_id","decision_key","data_version","spec_version","response","status")},record_version=r.version)
        for r in loaded.records.values() if r.status in {ConfirmationStatus.RESOLVED,ConfirmationStatus.SKIPPED,ConfirmationStatus.CANCELLED} and r.response_id]


def resumed_answer(loop,confirmation_id):
    """Resolved replay cannot execute another continuation or reinterpret a choice."""
    current={r["confirmation_id"]:r for r in current_confirmation_refs(loop)}
    for ref in reversed(loop.context.analysis_state.accepted_answers):
        answer=read_answer(loop.session_id,ref)
        saved=[r for r in answer["source_snapshot"].get("confirmation_refs",[]) if r["confirmation_id"]==confirmation_id]
        if not saved: continue
        if len(saved)!=1 or current.get(confirmation_id)!=saved[0]:
            raise ContractError("confirmation_replay", "恢复确认身份已经改变。")
        from data_agent.session.workspace import workspace
        if not all(workspace._receipt_identity_matches(n,i) for n,i in answer["source_snapshot"]["data_identities"].items()):
            raise ContractError("confirmation_replay", "恢复后原答案的数据范围已经改变。")
        # Replay the original publication identity; a later failed execution
        # is another reply and must not become this answer's SSE/export owner.
        from data_agent.session.public_messages import public_messages
        messages=public_messages(list(load_canonical_history(loop.session_id).messages),loop.session_id)
        owners = [m for m in messages if m.get("answer_ref") == ref]
        if (len(owners) != 1 or owners[0].get("content") != answer["body"]
                or not owners[0].get("reply_id")):
            raise ContractError("confirmation_replay", "原接受答案的回复身份不可唯一核定。")
        return {"body": answer["body"], "reply_id": owners[0]["reply_id"]}
    return None

# The post-commit effect uses the original captured permission owner.
del _require_execution_permission
