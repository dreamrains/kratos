"""Explicit hypothesis candidates and their original evidence annotations."""

from __future__ import annotations
from typing import Any

import json
import hashlib
from pathlib import Path

from data_agent.agent.publication.source_archives import hydrate_refs
from data_agent.config import get_config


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
                decision_rule=c['decision_rule'],status='proposed') for i,c in enumerate(clean)]
    payload={'id':hid,'dataset':data,'route':'explicit_candidates',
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
        "business_requirement_id": _text(hypothesis_set.get("business_requirement_id")),
        "count": len(hypotheses),
        "status_summary": _status_summary(hypotheses),
        "artifact_path": str(path),
        "sha256": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def hydrate_hypothesis_refs(refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Hydrate compact hypothesis refs from their JSON artifacts."""
    return hydrate_refs(refs,metadata_selection=None)


def unreviewed_candidates_public(state,reference,candidate):
    """Registration is not a disclosure proof for open candidate statements."""
    from contextvars import Context
    def read():
        from .context import AgentContext,use_agent_context
        from .execution_authorization import receipt_output_scope
        from .publication.facts import read_receipt_payload
        from .publication.contracts import encode
        context=AgentContext(session_id=state.session_id,project_name=state.project_name,analysis_state=state)
        roots={row['id'] for row in state.answer_requirements if row.get('request_root')
               and row.get('source_message_ref')==candidate.get('source_message_ref')}
        try:
            with use_agent_context(context):
                for receipt in state.tool_receipts:
                    action=receipt.get('tool_name')
                    if (action not in {'propose_hypotheses','replace_current_analysis_source'}
                            or receipt.get('request_requirement_id') not in roots):continue
                    args=receipt.get('method_parameters',{})
                    if args.get('data' if action=='propose_hypotheses' else 'replacement')!=candidate['dataset']:continue
                    try:payload=read_receipt_payload(context,receipt)
                    except (ValueError,OSError,KeyError,TypeError):continue
                    if not isinstance(payload,dict) or payload.get('business_requirement_id')!=reference['business_requirement_id']:continue
                    if action=='propose_hypotheses':
                        origin=payload.get('reference',{})
                        if (any(origin.get(key)!=reference.get(key) for key in ('id','sha256','artifact_path'))
                                or encode(payload.get('hypothesis_set'))!=encode(candidate)):continue
                    elif (receipt['method_parameters']['replacement']!=candidate['dataset']
                            or not {row['id'] for row in candidate['hypotheses']} <= set(payload.get('hypothesis_rebindings',{}).values())):continue
                    scope,_,_=receipt_output_scope(context,receipt,with_grants=False)
                    # This is only a pending data view. The same once publication
                    # review still receives complete candidates and original facts.
                    return not scope['output_limits']
        except (ValueError,OSError,KeyError,TypeError,AttributeError):pass
        return False
    return Context().run(read)

def candidate_execution_scope(state, candidate, execution_contexts):
    """Identity/currentness of already reviewed scope; never a relation oracle.

    Candidate snapshots and exact reviewed-fragment readers share this owner.
    Original accepted bytes remain readable when current ownership is unproved.
    """
    from copy import deepcopy
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication.contracts import encode, ContractError
    from data_agent.agent.publication.facts import load_execution_binding
    from data_agent.agent.publication.contracts import hypothesis_execution_context
    meta = hypothesis_execution_context(candidate, execution_contexts)
    if meta is None:
        return {'state': 'unassessed', 'reason': '没有本快照的当前执行上下文。'}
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
            from data_agent.agent.publication.source_archives import trust_delivery_gap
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
            for execution in meta['executions']:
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
                                analysis_state=deepcopy(state),turn_requirement_ids=[owner_id])
            with use_agent_context(cold):
                for name,identity in needed.items():
                    if (not cold.workspace._restore_persisted_snapshot(name)
                            or not cold.workspace._receipt_identity_matches(name,identity)):
                        raise ContractError('hypothesis_execution_context','冷读实际来源未完整恢复。')
                # Keep the existing archived input-provenance check. It is
                # distinct from the retired role/template authority over a
                # new candidate or its reviewed next-step content.
                if trust_delivery_gap(cold.analysis_state,
                        {'kind':'hypothesis','scope':{'datasets':sorted(needed)}},metadata_selection=None):
                    raise ContractError('hypothesis_execution_context','冷读来源原件或权限尚未核定。')
                return candidate_execution_scope(state,candidate,execution_contexts)
        except (ValueError,OSError,KeyError,TypeError):
            return {'state':'unassessed','reason':'原会话、业务、来源原件或权限不能完成冷核。'}
    live = context.analysis_state
    before_receipts = encode(live.tool_receipts)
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
            or encode(state.tool_receipts) != encode(live.tool_receipts)):
        return {'state':'unassessed','reason':'当前业务没有同一真实所有者。'}
    try:
        # Re-read the same immutable dispatch and exact business ownership.
        # Historical checksums grant no new execution or raw-data permission.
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
            for field, key in [('tool_name','method'),('method_parameters','arguments'),
                               ('structured_result_sha256','result_sha256'),
                               ('data_identities','data_identities'),('execution_binding_ref','execution_binding_ref')]:
                if encode(receipt.get(field)) != encode(original[key]):
                    raise ContractError('hypothesis_execution_context','原回执执行归属已变化。')
            load_execution_binding(context,receipt)
            for name,identity in receipt.get('data_identities',{}).items():
                if not context.workspace._receipt_identity_matches(name,identity):
                    raise ContractError('hypothesis_execution_context','候选测量的实际来源版本已变化。')
        if (meta['business_requirement_id']!=owner_id
                or owners[0].get('source_data_identities',{}).get(candidate['dataset'])!=meta['source_data_identity']
                or not context.workspace._receipt_identity_matches(candidate['dataset'],meta['source_data_identity'])):
            raise ContractError('hypothesis_execution_context','候选的当前业务和来源不再适用。')
        if (context.analysis_state is not live
                or encode(live.tool_receipts) != before_receipts
                or live.active_business_requirement_id != before_active):
            raise ContractError('hypothesis_execution_context','读取期间当前业务所有者变化。')
        return {'state':'current'}
    except (ValueError,OSError,KeyError,TypeError):
        return {'state':'unassessed','reason':'原派发、来源或执行权限不能复核。'}


def candidate_evidence_snapshot(state, candidate, *, execution_contexts=None):
    """Identity of current measurements offered to one semantic decision."""
    from data_agent.agent.delivery_contracts import RESULT_FIELDS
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
    if candidate.get('execution_context_ref') is not None:
        result.append({'execution_scope': candidate_execution_scope(state, candidate, execution_contexts)})
    elif candidate.get('kind') == 'hypothesis' and candidate.get('part_id'):
        # Historical accepted semantic parts stay readable, but their absent
        # execution applicability is not reconstructed from a latest plan.
        result.append({'execution_scope': {'state':'unassessed',
            'reason':'原已审关系缺少可核执行适用元数据，保留历史正文而不授当前关系。'}})
    return result



def _status_summary(hypotheses: list[dict[str, Any]]) -> dict[str, int]:
    summary: dict[str, int] = {}
    for hypothesis in hypotheses:
        status = _text(hypothesis.get("status")) or "unknown"
        summary[status] = summary.get(status, 0) + 1
    return summary


def _artifact_path(session_id: str, hypothesis_set_id: str) -> Path:
    return get_config().sessions_resolved / session_id / "tool_outputs" / f"{hypothesis_set_id}.json"


def _list_items(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (int, float, bool)):
        return str(value)
    return ""
