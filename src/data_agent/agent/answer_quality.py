"""Deterministic answer-quality measurement primitives (no LLM).

Measurement-only. Reads exact AcceptedAnswer members and independent
scenario expectations; agent verification remains a separate observation.
"""

from __future__ import annotations

from data_agent.session.history import committed_answer_refs

from typing import Any


SOFT_DIMENSIONS: dict[str, dict[str, str]] = {
    "rigor": {
        "name": "严谨与可信",
        "what": "结论可辩护、证据充分、不夸大、主动声明局限与口径",
        "anchor_1": "结论缺证据支撑，或含未声明的强断言/因果夸大",
        "anchor_3": "主要结论有证据，但对局限/口径交代不充分",
        "anchor_5": "每个关键结论可辩护，主动声明数据局限与口径陷阱（如前后对比不能排除自然增长）",
    },
    "insight_depth": {
        "name": "洞察深度",
        "what": "超越数值描述，给出业务含义、机制假设、横向对比",
        "anchor_1": "基本是数值罗列与描述，缺少业务解读",
        "anchor_3": "对部分数值有解读，但缺乏机制或对比",
        "anchor_5": "给出业务机制/因果假设，并结合横向对比与异常点",
    },
    "guidance": {
        "name": "引导与可行动性",
        "what": "明确的建议、下一步与决策含义",
        "anchor_1": "没有可行动建议",
        "anchor_3": "有方向性建议但不够具体或可执行",
        "anchor_5": "给出具体、可执行、与决策直接挂钩的建议",
    },
    "data_explanation": {
        "name": "数据说明清晰度",
        "what": "数值/口径/图表解释清楚，讲清含义而非堆数",
        "anchor_1": "堆砌数字，不解释含义或口径",
        "anchor_3": "解释了部分数字，但口径/单位/时间范围交代不全",
        "anchor_5": "数值、口径、单位、时间范围交代清楚，并与结论对应",
    },
    "direction_expansion": {
        "name": "分析方向拓展",
        "what": "主动提出值得继续深挖的分析方向",
        "anchor_1": "没有提出后续分析方向",
        "anchor_3": "提出了方向但宽泛或不切题",
        "anchor_5": "提出具体、切题、能带来新决策价值的深挖方向",
    },
}

SCENARIO_EXTRA_DIMENSIONS: dict[str, dict[str, str]] = {
    "synthesis": {
        "name": "多文件综合性",
        "what": "把多个文件/指标的发现串成连贯的业务图景",
        "anchor_1": "各文件结论各自孤立，没有综合",
        "anchor_3": "有简单串联，但缺乏整合判断",
        "anchor_5": "跨文件口径对齐，给出整合的业务判断与边界",
    }
}

def measure_evidence(answer_text: str, state, *, answer_ref=None, oracles=(), criteria=()) -> dict[str, Any]:
    """Diagnose an exact saved answer and independently supplied expectations.

    No sentence/keyword extraction, textual entailment score, publication gate,
    or model call. An integrity check is explicitly narrower than a numerical,
    method or complete-request oracle.
    """
    from copy import deepcopy
    from types import SimpleNamespace
    import math
    from data_agent.agent.publication.contracts import digest, encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import _baseline_product_views,build_view
    from data_agent.agent.context import AgentContext, use_agent_context
    checked, failed, not_evaluated = [], [], []
    def observation(bucket, check, reason, **basis):
        bucket.append({'check':check,'reason':reason,**basis})
    for index,report in enumerate(getattr(state,'verification_reports',[]) or []):
        status=report.get('overall_status')
        bucket=failed if status=='fail' else checked if status=='pass' else not_evaluated
        observation(bucket,'agent_verification',str(status or 'unknown'),report_index=index)
    candidates=[ref for ref in committed_answer_refs(state.session_id)
                if ref.get('content_sha256')==digest(answer_text)]
    if answer_ref is not None:
        candidates=[ref for ref in candidates if ref==answer_ref]
    answer=None; formal_members=None; products={kind:{} for kind in ('claim','artifact','effect')}
    if len(candidates)!=1:
        observation(not_evaluated,'accepted_answer','missing_or_ambiguous_exact_answer')
    else:
        reference=candidates[0]
        try:
            answer=read_answer(state.session_id,reference)
            if answer['body']!=answer_text:raise ValueError('answer body differs')
            def read_formal_members():
                view,_=build_view(answer,'turn')
                members={(row['kind'],row['ref']) for row in view.get('products',())}
                members.update(('claim',row['id']) for row in view.get('claims',()))
                context=AgentContext(session_id=state.session_id,project_name=state.project_name,
                    analysis_state=state,
                    turn_requirement_ids=[row['id'] for row in answer['source_snapshot']['requirements']])
                loop=SimpleNamespace(session_id=state.session_id,context=context)
                with use_agent_context(context):
                    identities={}
                    for kind,key in (('claim','claims'),('artifact','artifacts'),('effect','effects')):
                        for product in answer['source_snapshot'].get(key,()):
                            if (kind,product['id']) not in members:continue
                            for basis in product.get('basis_refs',()):identities.update(basis['data_identities'])
                            identities.update(product.get('target',product).get('data_identities',{}))
                    for name in identities:
                        context.workspace._restore_persisted_snapshot(name)
                    context.workspace._restore_persisted_namespace_metadata()
                    products=_baseline_product_views(loop,reference,answer=answer,members=members)
                    products={kind:{ref:row for ref,row in rows.items() if (kind,ref) in members}
                              for kind,rows in products.items()}
                    return products,{key:deepcopy(value) for key,value in view.items() if key!='body'}
            # Saved-answer inspection owns an isolated read context, as in
            # public history; it cannot replace a live execution owner.
            from contextvars import Context
            products,formal_members=Context().run(read_formal_members)
            observation(checked,'accepted_answer','exact_bytes_and_current_formal_members',answer_ref=deepcopy(reference))
            for kind,members in products.items():
                for ref,member in members.items():
                    observation(checked,'formal_product','receipt_source_method_and_member_binding',
                        kind=kind,product_ref=ref,product_sha256=digest(encode(member)),
                        receipt_refs=deepcopy(member.get('basis_refs',[])))
        except (OSError,ValueError,KeyError,TypeError) as exc:
            # A registered witness that fails its actual reader is a failure;
            # an absent witness above is not an implicitly passing empty set.
            observation(failed,'accepted_answer',getattr(exc,'code','invalid_original'),answer_ref=deepcopy(reference))
            answer=None;formal_members=None
    for index,oracle in enumerate(oracles):
        identifier=str(oracle.get('id',index)) if isinstance(oracle,dict) else str(index)
        if (not isinstance(oracle,dict) or set(oracle)-{'id','kind','product_ref','target','path','expected','absolute_tolerance'}
                or 'expected' not in oracle or not isinstance(oracle.get('path'),list)
                or not all(type(key) in {str,int} for key in oracle['path'])
                or oracle.get('kind','claim') not in products
                or type(oracle.get('absolute_tolerance',0)) not in {int,float}
                or not math.isfinite(oracle.get('absolute_tolerance',0)) or oracle.get('absolute_tolerance',0)<0):
            observation(not_evaluated,'independent_oracle','invalid_independent_criterion',oracle_id=identifier)
            continue
        if answer is None:
            observation(not_evaluated,'independent_oracle','accepted_original_unavailable',oracle_id=identifier)
            continue
        rows=products[oracle.get('kind','claim')]
        target=oracle.get('target')
        matches=[(ref,row) for ref,row in rows.items()
            if (oracle.get('product_ref') is None or ref==oracle['product_ref'])
            and (target is None or isinstance(target,dict) and all(row.get('target',{}).get(key)==value for key,value in target.items()))]
        if len(matches)!=1:
            observation(failed,'independent_oracle','required_member_missing_or_ambiguous',oracle_id=identifier)
            continue
        ref,value=matches[0]
        try:
            for key in oracle['path']:value=value[key]
            expected=oracle['expected']; tolerance=oracle.get('absolute_tolerance',0)
            equal=(math.isfinite(value) and math.isfinite(expected) and abs(value-expected)<=tolerance
                   if type(value) in {int,float} and type(expected) in {int,float} else encode(value)==encode(expected))
        except (KeyError,IndexError,TypeError,ValueError,OverflowError):
            observation(failed,'independent_oracle','required_field_missing',oracle_id=identifier,product_ref=ref)
            continue
        observation(checked if equal else failed,'independent_oracle','matched' if equal else 'value_or_method_mismatch',
            oracle_id=identifier,product_ref=ref,path=deepcopy(oracle['path']),expected=deepcopy(expected),actual=deepcopy(value))
    for criterion in criteria:
        observation(not_evaluated,'independent_criterion','no_independent_verdict',criterion_id=str(criterion))
    if not oracles:
        observation(not_evaluated,'independent_oracles','no_independent_numeric_method_or_coverage_criterion')
    # Saved publication outcomes remain observations, never a replacement for
    # the scenario's independent whole-question coverage judgement.
    outcomes=deepcopy(answer.get('requirement_outcomes',[])) if answer is not None else []
    return {'status':'failed' if failed else 'not_evaluated' if not_evaluated else 'checked',
        'checked':checked,'failed':failed,'not_evaluated':not_evaluated,
        'publication_outcomes':outcomes,'formal_members':formal_members}


def build_judge_context(state, question: str, *, evidence=None) -> dict[str, Any]:
    bundles=getattr(state,'data_understanding_bundles',[]) or []
    from data_agent.agent.data_understanding import build_user_data_brief
    brief=build_user_data_brief(bundles[-1]) if bundles else {'datasets':[],'relationships':[]}
    # Carry the exact formal member values, identities and diagnostics from
    # this measurement. Missing evidence remains unmeasured; the soft judge
    # cannot turn a hash, publication outcome or unavailable original into truth.
    return {'question':question,'data_brief':{**brief,'evidence_diagnostics':evidence or {
        'status':'not_evaluated','reason':'measurement_not_supplied'}}}
