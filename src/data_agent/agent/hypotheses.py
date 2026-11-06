"""Deterministic hypothesis records for supported analysis routes."""

from __future__ import annotations

import json
import hashlib
import math
import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from data_agent.agent.artifact_refs import hydrate_refs
from data_agent.config import get_config


# Relation vocabulary for model-proposed, host-validated evidence relations.
_RELATION_TYPES = ("supports", "refutes")
_OBSERVED_DIRECTIONS = ("increased", "decreased", "flat")
_CAUSAL_METHODS = {"causal", "ab_test", "experiment", "did", "difference_in_differences"}
_TAG_CLAIM_TYPES = {"primary": "descriptive", "alternative": "causal", "baseline": "statistical"}
_DECIDED_STATUSES = {"supported", "refuted", "contested"}


def build_candidate_set(context, data, candidates, owner, source_message_ref):
    """The original hypothesis owner assigns exact candidate identities."""
    from data_agent.agent.publication.contracts import ContractError, digest, encode
    if not isinstance(candidates,list) or not 1<=len(candidates)<=16:
        raise ContractError('hypothesis_candidates','实际候选必须是1—16项列表。',recoverability='correct_proposal')
    identity=context.workspace._publication_data_identity(data)
    if not identity:raise ContractError('hypothesis_source','候选来源没有当前可核对象。',recoverability='correct_proposal')
    clean=[]
    columns=context.workspace._native_input_schema(data) or {}
    for candidate in candidates:
        if (not isinstance(candidate,dict) or set(candidate)-{'statement','claim_type','target_metrics','decision_rule'}
                or not {'statement','claim_type','target_metrics'}<=set(candidate)
                or not isinstance(candidate['statement'],str) or not candidate['statement'].strip()
                or len(candidate['statement'])>4000 or candidate['claim_type'] not in {'descriptive','statistical','causal','predictive'}
                or not isinstance(candidate['target_metrics'],list) or not candidate['target_metrics']
                or any(not isinstance(m,str) or not m for m in candidate['target_metrics'])
                or len(set(candidate['target_metrics']))!=len(candidate['target_metrics'])):
            raise ContractError('hypothesis_candidates','候选须保留真实陈述、类型和不重复目标指标，不接受模型身份或状态。',recoverability='correct_proposal')
        rule=candidate.get('decision_rule',{})
        if any(m not in columns for m in candidate['target_metrics']):
            raise ContractError('hypothesis_metric','候选指标不属于明确来源的当前字段。',recoverability='correct_proposal')
        if not isinstance(rule,dict) or set(rule)-{'predicate'} or rule.get('predicate','') not in {'','changed'}:
            raise ContractError('hypothesis_rule','仅使用原已支持的changed判据或明确未决规则。',recoverability='correct_proposal')
        clean.append(dict(candidate,decision_rule={'predicate':rule.get('predicate',''),'metrics':list(candidate['target_metrics'])}))
    hid='hypotheses_'+digest(encode([context.session_id,owner['id'],source_message_ref,data,identity,clean]))[-24:]
    existing=next((r for r in context.analysis_state.hypothesis_sets if r['id']==hid),None)
    if existing:
        raw=Path(existing['artifact_path']).read_bytes()
        if 'sha256:'+hashlib.sha256(raw).hexdigest()!=existing['sha256']:
            raise ContractError('hypothesis_artifact','相同候选登记的原件摘要变化。')
        return json.loads(raw)
    owned={r['id'] for r in context.analysis_state.answer_requirements if r.get('business_requirement_id')==owner['id']}
    old=[r for r in context.analysis_state.tool_receipts if owned.intersection(r.get('requirement_ids',[]))
         and data in r.get('data_identities',{}) and not r.get('error')]
    items=[dict(id=hid+'_h'+str(i),dataset=data,claim=c['statement'],claim_type=c['claim_type'],
                decision_rule=c['decision_rule'],status='proposed',limitations=[],related_evidence_ids=[],
                evidence_relations=[],supporting_evidence_ids=[],conflicting_evidence_ids=[],
                evidence_requirements=[],distinguishing_test={},tags=[]) for i,c in enumerate(clean)]
    payload={'id':hid,'dataset':data,'route':'explicit_candidates','plan_id':'',
        'business_requirement_id':owner['id'],'source_data_identity':identity,
        'source_message_ref':source_message_ref,'registration':'post_observation' if old else 'pre_analysis',
        'user_input':owner['original_text'],'hypotheses':items,'status_summary':_status_summary(items)}
    return payload


def register_hypotheses(context, data, candidates, owner):
    """Persist the same host-assigned candidate contract admitted before execution."""
    from .publication.turns import current_turn_owner
    loop,frame=current_turn_owner()
    payload=build_candidate_set(context,data,candidates,owner,frame.request_id)
    reference=persist_hypothesis_set(context.session_id,payload)
    reference['business_requirement_id']=owner['id']
    reference['source_data_identity']=payload['source_data_identity']
    context.analysis_state.add_hypothesis_set_ref(reference)
    return {'status':'registered','hypothesis_set':payload,'reference':reference}


def rebind_candidate_source(context, owner, data, replacement):
    """Carry frozen candidate statements/rules through the original source change.

    This changes their source version, never their predicate or observed status.
    Prior artifacts remain immutable; new measurements still have to run.
    """
    from .publication.contracts import ContractError
    own=(get_config().sessions_resolved/context.session_id).resolve();mapping={}
    for reference in list(context.analysis_state.hypothesis_sets):
        if reference.get('business_requirement_id')!=owner['id'] or reference.get('dataset')!=data:continue
        path=Path(reference['artifact_path']).resolve()
        if not path.is_relative_to(own):raise ContractError('hypothesis_artifact','原候选不属于当前会话。')
        raw=path.read_bytes()
        if 'sha256:'+hashlib.sha256(raw).hexdigest()!=reference['sha256']:
            raise ContractError('hypothesis_artifact','换源前的候选原件摘要不符。')
        original=json.loads(raw)
        candidates=[{'statement':h['claim'],'claim_type':h['claim_type'],
            'target_metrics':h['decision_rule']['metrics'],'decision_rule':{'predicate':h['decision_rule']['predicate']}}
            for h in original['hypotheses']]
        updated=register_hypotheses(context,replacement,candidates,owner)['hypothesis_set']
        mapping.update({old['id']:new['id'] for old,new in zip(original['hypotheses'],updated['hypotheses'])})
    return mapping


def build_hypothesis_set(user_input: str, entry_decision: Any, state: Any) -> dict[str, Any]:
    """Build a deterministic hypothesis set from entry routing and trust state."""
    decision = entry_decision if isinstance(entry_decision, dict) else {}
    contracts = hydrate_refs(_list_attr(state, "dataset_contracts"))
    dataset = _text(decision.get("dataset")) or _first_dataset(contracts)
    route = _text(decision.get("route"))
    if not route and _text(decision.get("decision")) == "request_data":
        route = "user_level_retention"
    plan_id = _current_plan_id(state)
    contract = _contract_for_dataset(contracts, dataset)
    field_roles = _field_roles(contract)
    limitations = _text_list(decision.get("limitations"))
    set_id = f"hypotheses_{_slug(dataset or 'dataset')}_{_slug(route or 'analysis')}"
    if plan_id:
        # Hypothesis identity is plan-scoped: a new analysis plan on the same
        # dataset/route must start from fresh statuses instead of inheriting
        # the previous plan's conclusions.
        set_id = f"{set_id}_{_slug(plan_id)}"

    if _text(decision.get("decision")) == "request_data" or route == "user_level_retention":
        hypotheses = [_unsupported_hypothesis(set_id, dataset, route, limitations, field_roles)]
    else:
        hypotheses = _route_templates(set_id, dataset, route, field_roles, limitations)

    payload = {
        "id": set_id,
        "user_input": _text(user_input),
        "dataset": dataset,
        "route": route,
        "plan_id": plan_id,
        "hypotheses": hypotheses,
    }
    payload["status_summary"] = _status_summary(hypotheses)
    return payload


def persist_hypothesis_set(session_id: str, hypothesis_set: dict[str, Any]) -> dict[str, Any]:
    """Persist a full hypothesis set artifact and return a compact ref."""
    hypothesis_set_id = _text(hypothesis_set.get("id")) or "hypotheses_analysis"
    body=json.dumps(hypothesis_set,ensure_ascii=False,indent=2).encode('utf-8')
    path = _artifact_path(session_id, hypothesis_set_id+'_'+hashlib.sha256(body).hexdigest()[:16])
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_bytes()!=body:raise ValueError('Immutable hypothesis original changed.')
    if not path.exists():path.write_bytes(body)
    hypotheses = _list_items(hypothesis_set.get("hypotheses"))
    return {
        "id": hypothesis_set_id,
        "dataset": _text(hypothesis_set.get("dataset")),
        "route": _text(hypothesis_set.get("route")),
        "plan_id": _text(hypothesis_set.get("plan_id")),
        "count": len(hypotheses),
        "status_summary": _status_summary(hypotheses),
        "artifact_path": str(path),
        "sha256": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def hydrate_hypothesis_refs(refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Hydrate compact hypothesis refs from their JSON artifacts."""
    return hydrate_refs(refs)


def _measurement_direction(measurement: dict[str, Any]) -> str:
    """Deterministic direction from structured measurement fields.

    Non-finite deltas (NaN/inf) carry no comparable direction and count as
    unknown, so no relation can be decided from them.
    """
    import math

    for key in ("delta", "change", "total_change", "pct_change"):
        value = measurement.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if not math.isfinite(value):
                return "unknown"
            if value > 0:
                return "increased"
            if value < 0:
                return "decreased"
            return "flat"
    direction = measurement.get("direction")
    if isinstance(direction, str) and direction.strip().lower() in _OBSERVED_DIRECTIONS:
        return direction.strip().lower()
    return "unknown"


def _relation_proposals(record: dict[str, Any]) -> list[dict[str, Any]]:
    proposals = []
    for entry in record.get("competing_hypotheses") or []:
        if (
            isinstance(entry, dict)
            and str(entry.get("hypothesis_id") or "") .strip()
            and entry.get("relation") in _RELATION_TYPES
        ):
            proposals.append(entry)
    return proposals




def _finite_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool):
        return None
    if len(str(value)) > 80:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _current_bound_hypothesis_results(state: Any, evidence_records: list[dict[str, Any]]):
    """Yield current result details only through exact EvidenceRecord bindings."""
    from data_agent.agent.context import get_current_context
    from data_agent.tools.result_reference import load_result_reference

    context = get_current_context()
    if context is None or getattr(context, "analysis_state", None) is not state:
        return
    receipts = {
        str(receipt.get("id")): receipt for receipt in getattr(state, "tool_receipts", []) or []
        if isinstance(receipt, dict) and receipt.get("id")
    }
    id_counts = Counter(str(record.get("id") or "") for record in evidence_records if isinstance(record, dict))
    for record in evidence_records:
        if not isinstance(record, dict):
            continue
        evidence_id = str(record.get("id") or "")
        ids = record.get("tool_receipt_ids")
        bindings = record.get("result_bindings")
        if (not evidence_id or id_counts[evidence_id] != 1
                or not isinstance(ids, list) or not ids
                or any(not isinstance(item, str) for item in ids) or len(ids) != len(set(ids))
                or not isinstance(bindings, list) or len(bindings) != len(ids)):
            continue
        binding_by_id = {
            str(binding.get("receipt_id")): binding for binding in bindings
            if isinstance(binding, dict) and binding.get("receipt_id")
        }
        if len(binding_by_id) != len(ids) or set(binding_by_id) != set(ids):
            continue
        for receipt_id in ids:
            receipt = receipts.get(receipt_id)
            if not receipt or receipt.get("tool_name") not in {"compare_periods", "analyze_time_series"}:
                continue
            # A newly recorded candidate cannot grant a previous plan's
            # successful result authority over this plan's hypothesis.
            if not record.get("plan_id") or receipt.get("plan_id") != record["plan_id"]:
                continue
            identity = receipt.get("structured_result_sha256")
            binding = binding_by_id[receipt_id]
            args = receipt.get("arguments")
            if (not identity or binding.get("result_sha256") != identity
                    or binding.get("data_identities") != receipt.get("data_identities")
                    or not isinstance(args, dict) or args.get("name") != record.get("dataset")):
                continue
            reference = str((receipt.get("detail_ref") or {}).get("path") or "")
            if not reference:
                continue
            try:
                result, loaded = load_result_reference(reference, expected_receipt_id=receipt_id)
            except (ValueError, OSError, KeyError, TypeError, json.JSONDecodeError):
                continue
            if (not isinstance(result, dict) or loaded.get("result_sha256") != identity
                    or loaded.get("data_identities") != receipt.get("data_identities")):
                continue
            yield evidence_id, record, receipt, result


def receipt_verified_hypothesis_measurements(
    state: Any, evidence_records: list[dict[str, Any]],
) -> dict[str, dict[str, dict[str, Any]]]:
    """Verify model-filled measurement candidates against current tool results."""
    verified: dict[str, dict[str, dict[str, Any]]] = {}
    ambiguous_by_record: dict[str, set[str]] = {}
    for evidence_id, record, receipt, result in _current_bound_hypothesis_results(state, evidence_records):
        checked = verified.setdefault(evidence_id, {})
        ambiguous = ambiguous_by_record.setdefault(evidence_id, set())
        args = receipt["arguments"]
        receipt_id = receipt["id"]
        measurements = record.get("measurements")
        if not isinstance(measurements, list):
            continue
        for measurement in measurements:
            if not isinstance(measurement, dict):
                continue
            metric = measurement.get("metric")
            if not isinstance(metric, str) or not metric or metric in ambiguous:
                continue
            value = None
            direction = None
            if receipt["tool_name"] == "compare_periods":
                metrics = result.get("metrics")
                item = metrics.get(metric) if isinstance(metrics, dict) else None
                if isinstance(item, dict):
                    a, b, diff = (_finite_decimal(item.get(key)) for key in ("period_a", "period_b", "diff"))
                    if (a is not None and b is not None and diff is not None
                            and abs(b - a - diff) <= Decimal("0.00015")):
                        value = diff
            else:
                inferred = result.get("inferred_columns")
                inferred_col = (inferred.get("value_col") if isinstance(inferred, dict) else None)
                explicit_col = args.get("target_col") or args.get("value_col")
                if explicit_col and inferred_col and explicit_col != inferred_col:
                    continue
                selected_col = inferred_col or explicit_col
                trend = result.get("trend")
                if metric == selected_col and isinstance(trend, dict):
                    value = _finite_decimal(trend.get("slope"))
                    direction = {"up": "increased", "down": "decreased", "flat": "flat"}.get(trend.get("direction"))
            if value is None:
                continue
            inferred_direction = "increased" if value > 0 else "decreased" if value < 0 else "flat"
            if direction is not None and direction != inferred_direction:
                continue
            direction = inferred_direction
            reported = _finite_decimal(measurement.get("delta") if "delta" in measurement else measurement.get("value"))
            if reported is None or abs(reported - value) > Decimal("0.00015"):
                continue
            if measurement.get("direction") not in (None, "", direction):
                continue
            if metric in checked:
                ambiguous.add(metric)
                checked.pop(metric, None)
                continue
            checked[metric] = {"value": str(value), "direction": direction, "receipt_id": receipt_id}
    return {key: value for key, value in verified.items() if value}


def receipt_verified_descriptive_directions(
    state: Any, evidence_records: list[dict[str, Any]],
) -> dict[str, dict[str, dict[str, Any]]]:
    """Read a trend's target metric directly from a bound current receipt.

    A descriptive `changed` hypothesis has a closed metric predicate. Its
    direction is determined by the tool result, regardless of the model's
    proposed measurement name or relation label. This grants no causal or
    statistical relation.
    """
    verified: dict[str, dict[str, dict[str, Any]]] = {}
    ambiguous_by_record: dict[str, set[str]] = {}
    for evidence_id, _record, receipt, result in _current_bound_hypothesis_results(state, evidence_records):
        if receipt.get("tool_name") != "analyze_time_series":
            continue
        args = receipt["arguments"]
        inferred = result.get("inferred_columns")
        inferred_metric = (inferred.get("value_col") if isinstance(inferred, dict) else None)
        explicit_metric = args.get("target_col") or args.get("value_col")
        # The tool may infer its numeric column when the caller passes only a
        # dataset name. Its bound result, rather than model prose, records the
        # column actually used. Conflicting explicit/inferred columns fail shut.
        if (explicit_metric and inferred_metric and explicit_metric != inferred_metric):
            continue
        metric = inferred_metric or explicit_metric
        trend = result.get("trend")
        if not isinstance(metric, str) or not metric or not isinstance(trend, dict):
            continue
        slope = _finite_decimal(trend.get("slope"))
        direction = {"up": "increased", "down": "decreased", "flat": "flat"}.get(trend.get("direction"))
        if (slope is None or direction is None
                or direction != ("increased" if slope > 0 else "decreased" if slope < 0 else "flat")):
            continue
        checked = verified.setdefault(evidence_id, {})
        ambiguous = ambiguous_by_record.setdefault(evidence_id, set())
        if metric in ambiguous:
            continue
        if metric in checked:
            ambiguous.add(metric)
            checked.pop(metric, None)
            continue
        checked[metric] = {"value": str(slope), "direction": direction, "receipt_id": receipt["id"]}
    return {key: value for key, value in verified.items() if value}


def _candidate_execution_scope(state, candidate):
    """Identity/currentness of already reviewed scope; never a relation oracle.

    Called only by the existing candidate_evidence_snapshot owner. Original
    accepted bytes remain readable when a real current owner cannot be proved.
    """
    from copy import deepcopy
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication.contracts import encode, ContractError
    from data_agent.agent.publication.facts import load_execution_plan
    context = get_current_context()
    if (context is None or context.session_id != state.session_id
            or getattr(context, 'analysis_state', None) is None):
        # Reuse the existing read_products cold-owner pattern, restoring only
        # actual persisted inputs. No loop, model, tools, saves or empty fake
        # namespace grants a positive result.
        try:
            from data_agent.agent.context import AgentContext, use_agent_context
            from data_agent.session.history import load_canonical_history
            from data_agent.session.workspace import persisted_receipt_identity_matches
            from data_agent.agent.artifact_refs import trust_delivery_gap
            owner_id = candidate['business_requirement_id']
            owners = [r for r in state.answer_requirements if r.get('id') == owner_id
                      and r.get('lifecycle_status') == 'active']
            if len(owners) != 1:
                raise ContractError('hypothesis_execution_context','冷读没有唯一原业务。')
            owner = owners[0]
            history = load_canonical_history(state.session_id)
            messages = [m for m in history.messages if m.get('role') == 'user'
                        and m.get('request_id') == owner.get('source_message_ref')]
            if (len(messages) != 1 or not isinstance(owner.get('source_start'),int)
                    or not isinstance(owner.get('source_end'),int)
                    or messages[0]['content'][owner['source_start']:owner['source_end']] != owner.get('original_text')):
                raise ContractError('hypothesis_execution_context','冷读原业务原文不能核定。')
            needed = {candidate['dataset']: candidate['source_data_identity']}
            if owner.get('source_data_identities',{}).get(candidate['dataset']) != needed[candidate['dataset']]:
                raise ContractError('hypothesis_execution_context','冷读候选来源不属原业务当前版本。')
            for execution in candidate['execution_context']['executions']:
                matches = [r for r in state.tool_receipts if r.get('id') == execution['receipt_id']]
                if len(matches) != 1 or matches[0].get('data_identities') != execution['data_identities']:
                    raise ContractError('hypothesis_execution_context','冷读原回执来源不符。')
                for name,identity in matches[0]['data_identities'].items():
                    if name in needed and needed[name] != identity:
                        raise ContractError('hypothesis_execution_context','冷读来源身份歧义。')
                    needed[name] = identity
            if not needed or any(not persisted_receipt_identity_matches(state.session_id,name,identity)
                                 for name,identity in needed.items()):
                raise ContractError('hypothesis_execution_context','冷读实际持久来源或权限不可核。')
            cold = AgentContext(session_id=state.session_id,project_name=state.project_name,
                                analysis_state=deepcopy(state),mcp_visible=False)
            with use_agent_context(cold):
                for name,identity in needed.items():
                    if (not cold.workspace._restore_persisted_snapshot(name)
                            or not cold.workspace._receipt_identity_matches(name,identity)):
                        raise ContractError('hypothesis_execution_context','冷读实际来源未完整恢复。')
                if trust_delivery_gap(cold.analysis_state,
                        {'kind':'hypothesis','scope':{'datasets':sorted(needed)}}):
                    raise ContractError('hypothesis_execution_context','冷读来源原件或权限尚未核定。')
                return _candidate_execution_scope(state,candidate)
        except (ValueError,OSError,KeyError,TypeError):
            return {'state':'unassessed','reason':'原会话、计划、来源原件或权限不能完成冷核。'}
    live = context.analysis_state
    meta = candidate['execution_context']
    before_plan = encode(live.analysis_plan or {})
    before_active = live.active_business_requirement_id
    owner_id = candidate['business_requirement_id']
    owners = [r for r in live.answer_requirements if r.get('id') == owner_id
              and r.get('lifecycle_status') == 'active']
    stored_owners = [r for r in state.answer_requirements if r.get('id') == owner_id
                     and r.get('lifecycle_status') == 'active']
    active = [r for r in live.answer_requirements
              if r.get('id') == live.active_business_requirement_id
              and r.get('lifecycle_status') == 'active']
    if (len(owners) != 1 or len(stored_owners) != 1 or len(active) != 1
            or encode(owners[0]) != encode(stored_owners[0])
            or state.active_business_requirement_id != live.active_business_requirement_id
            or encode(state.analysis_plan or {}) != encode(live.analysis_plan or {})):
        return {'state':'unassessed','reason':'当前业务或计划没有同一真实所有者。'}
    try:
        # Re-read the same original plan authority; old checksums are not a
        # permission grant. No fake cold workspace/context is constructed.
        receipts = {}
        for receipt in live.tool_receipts:
            rid = receipt.get('id')
            if rid in receipts:
                raise ContractError('hypothesis_execution_context','原回执身份重复。')
            receipts[rid] = receipt
        for original in meta['executions']:
            receipt = receipts.get(original['receipt_id'])
            stored = [r for r in state.tool_receipts if r.get('id') == original['receipt_id']]
            if receipt is None or len(stored) != 1 or encode(stored[0]) != encode(receipt):
                raise ContractError('hypothesis_execution_context','原回执没有同一持久及实际所有者。')
            for field, key in [('tool_name','method'),('arguments','arguments'),
                               ('structured_result_sha256','result_sha256'),
                               ('data_identities','data_identities'),('plan_id','plan_id'),
                               ('plan_sha256','plan_sha256')]:
                if encode(receipt.get(field)) != encode(original[key]):
                    raise ContractError('hypothesis_execution_context','原回执执行归属已变化。')
            plan = load_execution_plan(context,receipt)
            steps = [step for step in plan.get('method_plan', [])
                     if step.get('step_id') == receipt.get('step_id')]
            if len(steps) != 1 or encode(steps[0]) != encode(original['step']):
                raise ContractError('hypothesis_execution_context','原不可变整步骤不能复核。')
        header = meta['current_plan']
        reviewed = load_execution_plan(context,dict(plan_id=header['id'],
                                                  plan_sha256=header['plan_sha256']))
        reviewed_steps = {step['step_id']:step for step in reviewed.get('method_plan', [])}
        if not reviewed or any(encode(step) != encode(reviewed_steps.get(step['step_id']))
                               for step in header['steps']):
            raise ContractError('hypothesis_execution_context','原审核计划或步骤不能复核。')
        # An unrelated selected business cannot expire this business's reviewed
        # plan. Its own original plan/receipts were still fully revalidated above.
        if live.active_business_requirement_id == owner_id:
            current = live.analysis_plan or {}
            from data_agent.agent.analysis_plan_contracts import validate_analysis_plan_contract
            checked = validate_analysis_plan_contract(deepcopy(current),
                answer_requirements=live.answer_requirements,
                requirement_revision=current.get('requirement_revision'))
            if not checked.ok or encode(checked.plan) != encode(current):
                raise ContractError('hypothesis_execution_context','当前计划合同不能复核。')
            current_steps = {step['step_id']:step for step in current.get('method_plan', [])}
            if (current.get('id') != header['id'] or any(
                    encode(step) != encode(current_steps.get(step['step_id']))
                    for step in header['steps'])):
                return {'state':'unassessed','reason':'同业务当前计划或原整步骤已变化，关系待原一次审核。'}
        if (context.analysis_state is not live
                or encode(live.analysis_plan or {}) != before_plan
                or live.active_business_requirement_id != before_active):
            raise ContractError('hypothesis_execution_context','读取期间当前计划或业务所有者变化。')
        return {'state':'current'}
    except (ValueError,OSError,KeyError,TypeError):
        return {'state':'unassessed','reason':'原计划、步骤或执行权限不能复核。'}


def candidate_evidence_snapshot(state, candidate):
    """Identity of current measurements offered to one semantic decision."""
    from .publication.native import RESULT_FIELDS
    tools = set(RESULT_FIELDS) | {'describe_dataset', 'compare_periods'}
    business = candidate.get('business_requirement_id')
    owners = {r['id'] for r in state.answer_requirements if r.get('lifecycle_status') == 'active'
              and (r.get('business_requirement_id') == business if business else True)}
    dataset = candidate['dataset']
    source = candidate.get('source_data_identity', {})
    result = [{'receipt_id': r['id'], 'detail_ref': r.get('detail_ref'),
             'result_sha256': r.get('structured_result_sha256'), 'data_identities': r.get('data_identities', {})}
            for r in state.tool_receipts if r.get('tool_name') in tools
            and not r.get('exploration_only')
            and owners.intersection(r.get('requirement_ids', []))
            and dataset in r.get('data_identities', {})
            and (not source or all(r['data_identities'][dataset].get(k) == source.get(k) for k in ('version_id', 'fingerprint')))]
    if candidate.get('execution_context') is not None:
        result.append({'execution_scope': _candidate_execution_scope(state, candidate)})
    elif candidate.get('kind') == 'hypothesis' and candidate.get('part_id'):
        # Historical accepted semantic parts stay readable, but their absent
        # execution applicability is not reconstructed from a latest plan.
        result.append({'execution_scope': {'state':'unassessed',
            'reason':('当前执行计划尚未建立，保留历史测量而不授当前执行关系。'
                      if state.analysis_plan is None else
                      '原已审关系缺少可核执行适用元数据，保留历史正文而不授当前关系。')}})
    return result


def update_hypotheses_from_evidence(hypothesis_set, evidence_records, *,
        verified_measurements=None, verified_directions=None, native_directions=None):
    """Retain evidence annotations; complete free statements require one review.

    Receipt-verified measurements do not establish semantic equivalence between
    an arbitrary statement and a changed/trend predicate. The immutable accepted
    answer owns the reviewed relation; this candidate projection never grants it.
    """
    from copy import deepcopy
    updated = deepcopy(hypothesis_set)
    scoped = [r for r in evidence_records if isinstance(r, dict)
              and _evidence_in_scope(r, _text(hypothesis_set.get('plan_id')), _text(hypothesis_set.get('dataset')))]
    for item in updated.get('hypotheses', []):
        item['related_evidence_ids'] = [r['id'] for r in scoped if r.get('id') and any(
            p.get('hypothesis_id') == item['id'] for p in _relation_proposals(r))]
        item['relation_candidates'] = [dict(p, evidence_id=r['id']) for r in scoped if r.get('id')
            for p in _relation_proposals(r) if p.get('hypothesis_id') == item['id']]
        item['evidence_relations'] = []
        item['supporting_evidence_ids'] = []
        item['conflicting_evidence_ids'] = []
        if item.get('status') not in {'stale', 'unsupported_by_data'}:
            item['status'] = 'inconclusive' if item['related_evidence_ids'] else 'proposed'
    updated['status_summary'] = _status_summary(updated.get('hypotheses', []))
    return updated


_STATUS_LABELS = {
    "supported": "已获结构化证据支持",
    "refuted": "被结构化证据反驳",
    "contested": "支持与反证冲突未决",
    "inconclusive": "未决",
    "proposed": "候选",
    "stale": "失效（依赖证据不再存在）",
    "unsupported_by_data": "当前数据不能检验",
}


def hypotheses_prompt_brief(state: Any, hydrated: list[dict[str, Any]] | None = None) -> str:
    """Bounded competing-hypothesis brief for answer synthesis.

    Each hypothesis carries its current status, its structured evidence, and
    for undecided explanations the distinguishing evidence still required.
    No entry may claim an exclusion that the statuses do not support.
    """
    if hydrated is None:
        hydrated = hydrate_hypothesis_refs(_list_attr(state, "hypothesis_sets"))
    lines: list[str] = []
    for hypothesis_set in hydrated[:2]:
        heading = _text(hypothesis_set.get("id")) or "hypotheses"
        lines.append(f"- 假设集 {heading}（{_text(hypothesis_set.get('dataset'))}/{_text(hypothesis_set.get('route'))}）：")
        for hypothesis in _list_items(hypothesis_set.get("hypotheses"))[:4]:
            hypothesis_id = _text(hypothesis.get("id"))
            status = _text(hypothesis.get("status")) or "proposed"
            label = _STATUS_LABELS.get(status, status)
            claim = _text(hypothesis.get("claim"))[:120]
            detail = ""
            if status in {"supported", "contested"}:
                ids = ", ".join(_text_list(hypothesis.get("supporting_evidence_ids"))[:3])
                detail = f"；支持证据: {ids or '-'}"
            if status in {"refuted", "contested"}:
                ids = ", ".join(_text_list(hypothesis.get("conflicting_evidence_ids"))[:3])
                detail += f"；反证: {ids or '-'}"
            if status in {"inconclusive", "proposed", "unsupported_by_data"}:
                required_fields = [
                    _text(requirement.get("field"))
                    for requirement in _list_items(hypothesis.get("evidence_requirements"))
                    if _text(requirement.get("field"))
                ][:3]
                required = ", ".join(required_fields)
                detail = f"；未决，需区分性证据：{required or '按假设要求补齐字段/方法'}"
                for candidate in _list_items(hypothesis.get("relation_candidates"))[:2]:
                    if candidate.get("reason") != "metric_missing_in_evidence":
                        continue
                    record = next((
                        record for record in _list_attr(state, "evidence_records")
                        if isinstance(record, dict)
                        and _text(record.get("id")) == _text(candidate.get("evidence_id"))
                        and _text(record.get("plan_id")) == _text(hypothesis_set.get("plan_id"))
                        and _text(record.get("dataset")) == _text(hypothesis_set.get("dataset"))
                    ), None)
                    if record is None:
                        continue
                    measured = sorted({
                        _text(value.get("metric"))[:80]
                        for value in _list_items(record.get("measurements"))
                        if _text(value.get("metric"))
                    })[:3]
                    detail += (
                        f"；metric_missing_in_evidence: proposal={_text(candidate.get('metric'))[:80]}, "
                        f"evidence_metrics={','.join(measured) or '-'}；关系仍为未决"
                    )
            lines.append(f"  - id={hypothesis_id} [{label}|{status}] {claim}{detail}")
    if not lines:
        return ""
    lines.append(
        "  未决的解释必须如实标注并说明所需区分性证据；不得虚构排除结论。"
    )
    return "<competing_hypotheses>\n" + "\n".join(lines) + "\n</competing_hypotheses>"


def _route_templates(
    set_id: str,
    dataset: str,
    route: str,
    field_roles: dict[str, list[str]],
    limitations: list[str],
) -> list[dict[str, Any]]:
    metric = _first_role(field_roles, "metrics") or _first_role(field_roles, "rate_metrics") or "metric"
    date = _first_role(field_roles, "date") or "date"
    dimension = _first_role(field_roles, "dimensions")
    secondary_metric = _secondary_role(field_roles, "metrics", metric)
    rate_metric = _first_role(field_roles, "rate_metrics")

    if route == "period_compare":
        specs = [
            (
                f"{metric} changed between the compared periods in {dataset}.",
                [{"kind": "metric", "field": metric, "required": True}, {"kind": "date", "field": date, "required": True}],
                ["primary"],
            ),
            (
                f"{metric} changed because {secondary_metric or rate_metric or 'volume'} moved between periods.",
                _requirements([
                    ("metric", metric, True),
                    ("metric", secondary_metric or rate_metric or "", bool(secondary_metric or rate_metric)),
                    ("date", date, True),
                ]),
                ["alternative", "metric_comparison"],
            ),
            (
                f"{metric} changed because {dimension or 'a segment'} mix shifted between periods.",
                _requirements([
                    ("metric", metric, True),
                    ("dimension", dimension or "", bool(dimension)),
                    ("date", date, True),
                ]),
                ["alternative", "segment_comparison"],
            ),
            (
                f"{metric} movement is consistent with normal baseline variation between periods.",
                [{"kind": "metric", "field": metric, "required": True}, {"kind": "date", "field": date, "required": True}],
                ["baseline"],
            ),
        ]
    elif route == "trend":
        specs = [
            (
                f"{metric} has a directional trend over time in {dataset}.",
                [{"kind": "metric", "field": metric, "required": True}, {"kind": "date", "field": date, "required": True}],
                ["primary"],
            ),
            (
                f"{metric} trend is explained by {secondary_metric or rate_metric or 'another metric'} movement over time.",
                _requirements([
                    ("metric", metric, True),
                    ("metric", secondary_metric or rate_metric or "", bool(secondary_metric or rate_metric)),
                    ("date", date, True),
                ]),
                ["alternative", "metric_comparison"],
            ),
            (
                f"{metric} trend is concentrated in {dimension or 'one segment'} rather than broad-based.",
                _requirements([
                    ("metric", metric, True),
                    ("dimension", dimension or "", bool(dimension)),
                    ("date", date, True),
                ]),
                ["alternative", "segment_comparison"],
            ),
            (
                f"{metric} changes are consistent with baseline noise over time.",
                [{"kind": "metric", "field": metric, "required": True}, {"kind": "date", "field": date, "required": True}],
                ["baseline"],
            ),
        ]
    else:
        specs = [
            (
                f"{metric} can be evaluated for the requested {route or 'analysis'} route.",
                [{"kind": "metric", "field": metric, "required": True}],
                ["primary"],
            ),
            (
                f"{metric} may vary by {dimension or 'available segment'}.",
                _requirements([("metric", metric, True), ("dimension", dimension or "", bool(dimension))]),
                ["alternative"],
            ),
            (
                f"{metric} movement may reflect baseline variation.",
                [{"kind": "metric", "field": metric, "required": True}],
                ["baseline"],
            ),
        ]

    hypotheses = []
    for index, (claim, requirements, tags) in enumerate(specs[:4], 1):
        hypotheses.append(_hypothesis(
            set_id,
            index,
            dataset,
            route,
            claim,
            requirements,
            field_roles,
            "proposed",
            limitations,
            tags,
        ))
    return hypotheses


def _unsupported_hypothesis(
    set_id: str,
    dataset: str,
    route: str,
    limitations: list[str],
    field_roles: dict[str, list[str]],
) -> dict[str, Any]:
    requirements = [
        {"kind": "id", "field": "user_id", "required": True},
    ]
    return _hypothesis(
        set_id,
        1,
        dataset,
        route or "user_level_retention",
        "User-level retention is not verifiable from the current aggregate dataset.",
        requirements,
        field_roles,
        "unsupported_by_data",
        limitations,
        ["primary", "unsupported"],
    )


def _decision_rule(
    route: str,
    claim_type: str,
    tags: list[str],
    requirements: list[dict[str, Any]],
) -> dict[str, Any]:
    """Frozen, host-computable decision inputs for this hypothesis.

    ``metrics`` are the target metrics this hypothesis is about: a relation
    on any other metric can never change its state. ``predicate`` states the
    directional claim where applicable ("changed"): the relation label must
    match what the measured direction implies, so a model-proposed label
    alone cannot decide the hypothesis.
    """
    metrics = [
        _text(requirement.get("field"))
        for requirement in requirements
        if isinstance(requirement, dict)
        and requirement.get("kind") in {"metric", "rate_metric"}
        and requirement.get("required") is True
        and _text(requirement.get("field"))
    ]
    predicate = ""
    if claim_type == "descriptive" and tags and tags[0] == "primary" and route in {"period_compare","trend"}:
        predicate = "changed"
    return {"metrics": metrics, "predicate": predicate}


def _hypothesis(
    set_id: str,
    index: int,
    dataset: str,
    route: str,
    claim: str,
    requirements: list[dict[str, Any]],
    field_roles: dict[str, list[str]],
    status: str,
    limitations: list[str],
    tags: list[str],
) -> dict[str, Any]:
    claim_type = _TAG_CLAIM_TYPES.get(tags[0], "descriptive") if tags else "descriptive"
    return {
        "id": f"{set_id}_h{index}",
        "dataset": dataset,
        "route": route,
        "claim": claim,
        "status": status,
        "claim_type": claim_type,
        "decision_rule": _decision_rule(route, claim_type, tags, requirements),
        "verification_level": _verification_level(requirements, field_roles),
        "evidence_requirements": requirements,
        "distinguishing_test": {
            "kind": ("metric_comparison" if "metric_comparison" in tags else
                     "segment_comparison" if "segment_comparison" in tags else
                     "baseline_comparison" if claim_type == "statistical" and "baseline" in tags else ""),
            "metric": _first_role(field_roles, "metrics") or _first_role(field_roles, "rate_metrics"),
            "date": _first_role(field_roles, "date"),
            "comparison_metric": _secondary_role(field_roles, "metrics", _first_role(field_roles, "metrics")) or _first_role(field_roles, "rate_metrics"),
            "dimension": _first_role(field_roles, "dimensions"),
        },
        "related_evidence_ids": [],
        "evidence_relations": [],
        "supporting_evidence_ids": [],
        "conflicting_evidence_ids": [],
        "limitations": limitations,
        "tags": tags,
    }


def hypothesis_distinguishing_step(hypothesis: dict[str, Any]) -> str:
    """Present a pending action from the registered host producer's roles.

    This only describes evidence still needed; it runs no comparison and
    grants no relation. Historical records without the structured purpose
    keep their existing gap rather than being parsed from their prose.
    """
    spec = hypothesis.get("distinguishing_test")
    if not isinstance(spec, dict) or not spec.get("kind"):
        return ""
    metric, date = spec.get("metric"), spec.get("date")
    if not metric or not date:
        return "所需字段缺口：当前原件尚未核定目标指标或日期角色；无法列出具体区分检验。"
    if spec["kind"] == "metric_comparison":
        other = spec.get("comparison_metric")
        if not other or other == metric:
            return "所需字段缺口：当前原件尚未核定可对照的其他指标角色；不从列名猜测。"
        return f"待做指标对照（尚未执行）：按 {date} 对齐，在相同窗口对照 {metric} 与 {other} 的变化；描述性同变不能证明因果，仍需可比对照或随机分配等有效设计证据。"
    if spec["kind"] == "segment_comparison":
        dimension = spec.get("dimension")
        if not dimension:
            return "所需字段缺口：当前原件尚未核定分组字段角色；不从列名猜测。"
        return f"待做分组对照（尚未执行）：按 {dimension} 分组并按 {date} 对齐，在相同窗口比较各组占比与组内 {metric} 变化；描述比较不能证明因果。"
    if spec["kind"] == "baseline_comparison":
        return f"待做基线检验（尚未执行）：收集 {metric} 在 {date} 上的可比历史重复窗口，对照当前变化与基线波动；当前描述测量不能排除噪声解释，不表示已完成显著性检验。"
    return ""


def _field_roles(contract: dict[str, Any]) -> dict[str, list[str]]:
    roles = contract.get("field_roles") if isinstance(contract, dict) else {}
    if not isinstance(roles, dict):
        return {}
    return {str(key): _text_list(value) for key, value in roles.items()}


def _verification_level(requirements: list[dict[str, Any]], field_roles: dict[str, list[str]]) -> str:
    required_fields = [
        _text(requirement.get("field"))
        for requirement in requirements
        if isinstance(requirement, dict) and requirement.get("required") is True and _text(requirement.get("field"))
    ]
    if not required_fields:
        return "not_verifiable"
    available = {field for fields in field_roles.values() for field in fields}
    present = sum(1 for field in required_fields if field in available)
    if present == len(required_fields):
        return "verifiable"
    if present:
        return "partially_verifiable"
    return "not_verifiable"


def _status_summary(hypotheses: list[dict[str, Any]]) -> dict[str, int]:
    summary: dict[str, int] = {}
    for hypothesis in hypotheses:
        status = _text(hypothesis.get("status")) or "unknown"
        summary[status] = summary.get(status, 0) + 1
    return summary


def _artifact_path(session_id: str, hypothesis_set_id: str) -> Path:
    return get_config().sessions_resolved / session_id / "tool_outputs" / f"{hypothesis_set_id}.json"


def _current_plan_id(state: Any) -> str:
    for attr_name in ("analysis_plan", "analysis_spec"):
        plan = getattr(state, attr_name, None)
        if isinstance(plan, dict):
            plan_id = _text(plan.get("id"))
            if plan_id:
                return plan_id
    return ""


def _evidence_in_scope(record: dict[str, Any], set_plan: str, set_dataset: str) -> bool:
    """Evidence must belong to this hypothesis set's plan and dataset.

    Records from another plan or dataset stay untouched by this set, even when
    their text matches a hypothesis claim verbatim.
    """
    if set_plan and _text(record.get("plan_id")) != set_plan:
        return False
    evidence_dataset = _text(record.get("dataset"))
    if set_dataset and evidence_dataset and evidence_dataset != set_dataset:
        return False
    return True


def _evidence_relates_to_claim(claim: Any, evidence: dict[str, Any]) -> bool:
    """Candidate association signal only; never a support verdict."""
    claim_text = _text(claim).lower()
    evidence_text = " ".join([
        _text(evidence.get("claim")),
        _text(evidence.get("summary")),
        _text(evidence.get("result_summary")),
    ]).lower()
    if not claim_text or not evidence_text:
        return False
    if claim_text in evidence_text:
        return True
    claim_tokens = _tokens(claim_text)
    evidence_tokens = _tokens(evidence_text)
    if not claim_tokens:
        return False
    overlap = len(claim_tokens & evidence_tokens) / len(claim_tokens)
    return overlap >= 0.75


def _requirements(items: list[tuple[str, str, bool]]) -> list[dict[str, Any]]:
    return [
        {"kind": kind, "field": field, "required": required}
        for kind, field, required in items
        if field
    ]


def _contract_for_dataset(contracts: list[dict[str, Any]], dataset: str) -> dict[str, Any]:
    for contract in contracts:
        if _text(contract.get("dataset")) == dataset:
            return contract
    return contracts[0] if contracts else {}


def _first_dataset(contracts: list[dict[str, Any]]) -> str:
    return _text(contracts[0].get("dataset")) if contracts else ""


def _first_role(field_roles: dict[str, list[str]], role: str) -> str:
    values = field_roles.get(role) or []
    return values[0] if values else ""


def _secondary_role(field_roles: dict[str, list[str]], role: str, primary: str) -> str:
    for value in field_roles.get(role) or []:
        if value != primary:
            return value
    return ""


def _list_attr(state: Any, name: str) -> list[dict[str, Any]]:
    value = getattr(state, name, None)
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _list_items(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _text_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [_text(item) for item in value if _text(item)]


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (int, float, bool)):
        return str(value)
    return ""


def _tokens(value: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9_]+", value.lower()) if len(token) > 2}


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_]+", "_", value.strip().lower()).strip("_")
    return slug or "item"
