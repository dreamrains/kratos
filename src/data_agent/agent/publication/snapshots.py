"""Construct and recheck one current snapshot from explicit verified domain inputs."""
from pathlib import PurePosixPath
from data_agent.session.artifact_paths import ARTIFACT_DIRS
from data_agent.agent.publication.contracts import ContractError, GAP_STATUSES, HostSnapshot, PURPOSES, _require_digest, _unique, _validate_gap, encode, fields, prior_delivery_records, refs, source_gap_id, text
from data_agent.agent.publication.source_scope import retained_use_claims, validate_catalog_binding, validate_file_binding, validate_skills_binding

def validate_hypothesis_execution_context(part, claims, contexts):
    """Check the host projection shape and its exact same-snapshot claim bases.

    Actual dispatch authenticity remains the existing receipt loader's duty.
    """
    from .contracts import hypothesis_execution_context
    value = hypothesis_execution_context(part, contexts)
    if value is None:
        if part['claim_refs']:
            raise ContractError('hypothesis_execution_context', '当前候选测量缺少同一快照的执行上下文。')
        return
    fields(value,{'business_requirement_id','source_data_identity','executions','claim_bases'})
    if (value['business_requirement_id']!=part['business_requirement_id']
            or value['source_data_identity']!=part['source_data_identity']):
        raise ContractError('hypothesis_execution_context','执行上下文不属于同一当前业务和来源。')
    if not isinstance(value['executions'], list) or not isinstance(value['claim_bases'], list):
        raise ContractError('hypothesis_execution_context', '原执行及事实依据必须为实际清单。')
    # The basis rows are bounded by the existing candidate refs and original
    # host manifest. No new allowed references or invocation allowance is added.
    if len(value['claim_bases']) != len(part['claim_refs']):
        raise ContractError('hypothesis_execution_context', '执行投影没有逐项绑定当前候选测量。')
    _unique([{'id': row.get('claim_id')} for row in value['claim_bases'] if isinstance(row,dict)])
    executions = {}
    for row in value['executions']:
        fields(row,{'receipt_id','execution_binding_ref','method','arguments','result_sha256','data_identities'})
        for key in ('receipt_id','method','result_sha256'):text(row[key])
        _require_digest(row['result_sha256'],'hypothesis_execution_context','原结果摘要无效。')
        fields(row['execution_binding_ref'],{'path','sha256'})
        _require_digest(row['execution_binding_ref']['sha256'],'hypothesis_execution_context','实际派发摘要无效。')
        if row['receipt_id'] in executions or not isinstance(row['arguments'],dict) or not isinstance(row['data_identities'],dict):
            raise ContractError('hypothesis_execution_context','原执行身份重复或实际方法、来源结构无效。')
        executions[row['receipt_id']] = row
    host = {claim['id']: claim for claim in claims}
    used = set()
    for row in value['claim_bases']:
        fields(row, {'claim_id','bases'})
        if row['claim_id'] not in part['claim_refs'] or row['claim_id'] not in host or not isinstance(row['bases'],list):
            raise ContractError('hypothesis_execution_context', '执行投影引用越出当前候选测量。')
        claim = host[row['claim_id']]
        expected = []
        for proof in claim['basis_refs']:
            original = executions.get(proof['receipt_id'])
            if (original is None or original['method'] != proof['tool_name']
                    or original['result_sha256'] != proof['result_sha256']
                    or original['data_identities'] != proof['data_identities']):
                raise ContractError('hypothesis_execution_context', '执行投影与同一原事实依据不一致。')
            used.add(proof['receipt_id'])
            expected.append(dict(receipt_id=proof['receipt_id'],result_path=proof['result_path']))
        if encode(row['bases']) != encode(expected):
            raise ContractError('hypothesis_execution_context', '执行投影改变了原事实读取路径。')
    if set(executions) != used:
        raise ContractError('hypothesis_execution_context', '执行投影不能夹带未引用的其他回执。')

def _validate_point_method_members(claim):
    """Strict shapes/ownership of the original producer's point observations."""
    import math
    target=claim['target'];basis=claim['basis_refs']
    path=basis[0].get('result_path') if isinstance(basis,list) and len(basis)==1 else None
    scalar=(target.get('tool')=='curve_fitting' and isinstance(path,list) and len(path)==3
        and path[0]=='points' and path[-1]=='y' and 'curve_observation' in target)
    if 'curve_point' in target or scalar:
        if not scalar or 'curve_point' not in target:
            raise ContractError('curve_point','单点方法必须属于原曲线的准确y标量。')
        point=target['curve_point'];curve=target['curve_observation'];config=curve['configuration']
        required={'x','y','n_observed','n_excluded_zeros','n_excluded_immature','n_excluded_invalid','weight_sum'}
        if config['compare_weights']:required.add('ordinary_mean')
        if config['mode']=='wide_series':required.add('column')
        fields(point,required)
        if (type(path[1]) is not int or not 0<=path[1]<curve['effective_n']
                or any(type(point[key]) not in {int,float} or not math.isfinite(point[key]) for key in ('x','y'))
                or encode(claim['value'])!=encode(point['y'])
                or any(type(point[key]) is not int or point[key]<0 for key in
                    ('n_observed','n_excluded_zeros','n_excluded_immature','n_excluded_invalid'))
                or point['n_observed']<1):
            raise ContractError('curve_point','单点原值、位置或实际计数无效。')
        if (config['weight_col'] and (type(point['weight_sum']) not in {int,float}
                or not math.isfinite(point['weight_sum']) or point['weight_sum']<=0)
                or not config['weight_col'] and point['weight_sum'] is not None
                or config['compare_weights'] and (type(point['ordinary_mean']) not in {int,float} or not math.isfinite(point['ordinary_mean']))
                or config['mode']=='wide_series' and point['column'] not in config['series_columns']):
            raise ContractError('curve_point','单点权重、普通均值或原序列字段不属于本次方法。')
    daily=target.get('tool')=='synthesize_time_series' and path==['aligned_data'] and 'synthesis_method' in target
    if 'synthesis_contributions' in target or daily:
        groups=target.get('synthesis_contributions');method=target.get('synthesis_method')
        if (not daily or not isinstance(groups,list) or not isinstance(claim['value'],list)
                or len(groups)!=len(claim['value']) or len(groups)!=method['aligned_rows']):
            raise ContractError('synthesis_contributions','逐日贡献必须属于完整原对齐数组。')
        from datetime import datetime
        names=method['source_datasets'];counts={name:0 for name in names};days={name:0 for name in names}
        for row,group in zip(claim['value'],groups):
            fields(row,{'date',*names});text(row['date'],limit=128)
            fields(group,{name for name in names if row[name] is not None})
            for name,detail in group.items():
                fields(detail,{'day','date_column','metric_column','effective_rows','time_range'})
                fields(detail['time_range'],{'start','end'})
                if (detail['day']!=row['date'] or detail['date_column']!=method['date_column']
                        or detail['metric_column']!=method['metric_map'][name]
                        or type(detail['effective_rows']) is not int or detail['effective_rows']<1):
                    raise ContractError('synthesis_contributions','贡献的日期、字段或实际n不属于本源本日。')
                try:
                    # Format only: the original producer/result binding owns
                    # the exact instants, timezone and contributing selection.
                    # Never truncate/rebuild timestamps or re-prove scope here.
                    for value in detail['time_range'].values():
                        text(value,limit=128);datetime.fromisoformat(value)
                except (ValueError,TypeError,OverflowError,KeyError):
                    raise ContractError('synthesis_contributions','原贡献时刻必须为准确ISO时间文本。') from None
                counts[name]+=detail['effective_rows'];days[name]+=1
        if any(counts[name]!=method['observation'][name]['effective_rows'] or days[name]!=method['coverage'][name]['distinct_dates'] for name in names):
            raise ContractError('synthesis_contributions','逐日贡献数量未覆盖本源原有效观测。')


def freeze_host_snapshot(*, session_id, turn_id, history_revision, requirement_revision,
           mode, requirements, claims, artifacts, data_identities,
           uses_result_context=False, confirmation_refs=(), effects=None, hypotheses=(), current_use_views=(),
           current_use_requirements=None, hypothesis_execution_contexts=None):
    if effects is None:effects=[]
    contexts = {} if hypothesis_execution_contexts is None else hypothesis_execution_contexts
    if (not isinstance(contexts, dict) or len(contexts) > 128
            or any(not isinstance(key, str) or not isinstance(value, dict) for key, value in contexts.items())):
        raise ContractError('hypothesis_execution_context', '共享执行上下文必须为当前有界映射。')
    if not isinstance(current_use_views, (list, tuple)) or len(current_use_views) > 2048:
        raise ContractError('current_use_view', '必要用途视图须为有界清单。')
    text(session_id, limit=128)
    text(turn_id, limit=128)
    if mode not in {"consultation", "analysis", "result_followup"}:
        raise ContractError("invalid_mode", "未知宿主路由。")
    if any(type(n) is not int or n < 0 for n in (history_revision, requirement_revision)):
        raise ContractError("invalid_revision", "宿主 revision 必须为非负整数。")
    if type(uses_result_context) is not bool or not isinstance(data_identities, dict):
        raise ContractError("invalid_context", "宿主结果上下文或数据身份无效。")
    for items, limit in ((requirements,128),(claims,2048),(artifacts,128),(effects,128)):
        _unique(items)
        if len(items) > limit:
            raise ContractError("manifest_size", "宿主清单超过上限。")
    for req in requirements:
        fields(req, {"id","text","source_turn","claim_ids","open_purposes","artifact_ids","gap","withdrawn"}, {"context_claim_ids","product_claim_ids","product_artifact_ids","product_effect_ids","direct_product_refs","display_product_refs","disclosure_excluded_refs","effect_ids","source_request","pending_deliveries","gap_context","verified_limits","answer_constraint","answer_style","answer_baseline","request_root","business_context","business_request","business_continuation","required_business_effects","necessary_scope","execution_boundary","required_delivery_contracts","required_delivery_refs","prior_deliveries","uncovered_request_spans","obligation_origins"})
        origins=req.get('obligation_origins',[])
        if not isinstance(origins,list) or len(origins)>128:
            raise ContractError('business_obligations','原业务义务出处须有界。')
        for origin in origins:
            fields(origin,{'source','kind'},{'products','proposed_delivery','closed_source'});fields(origin['source'],{'start','end'})
            if 'closed_source' in origin and (origin['closed_source'] is not True or 'proposed_delivery' in origin):
                raise ContractError('business_obligations','仅宿主已绑定封闭原量可持机械原文覆盖证明。')
            refs(origin.get('products',[]),limit=128)
            if 'proposed_delivery' in origin:
                from data_agent.agent.delivery_contracts import normalize_delivery
                delivery=origin['proposed_delivery']
                fields(delivery,{'id','kind','requirement_id','label','scope'})
                if delivery.get('requirement_id')!=req['id'] or normalize_delivery(delivery)!=delivery:
                    raise ContractError('business_obligations','业务提议须保原属主及规范交付身份。')
            start,end=origin['source']['start'],origin['source']['end']
            if (origin['kind'] not in {'result','operation','explanation'} or type(start) is not int or type(end) is not int
                    or not 0<=start<end<=len(req.get('source_request',''))):
                raise ContractError('business_obligations','原业务义务须绑定真实原文区间及当前交付职责。')
        if 'uncovered_request_spans' in req:
            spans = req['uncovered_request_spans']
            if (not req.get('request_root') or not isinstance(spans, list)
                    or not 1 <= len(spans) <= 65 or any(
                        not isinstance(span, str) or not span.strip() or span not in req.get('source_request', '')
                        for span in spans)):
                raise ContractError('public_gap', '未覆盖片段须属于完整原请求。')
        priors = prior_delivery_records(req)
        if not isinstance(priors, list) or len(priors) > 128:
            raise ContractError('prior_delivery', '历史交付须按准确原答逐项绑定。')
        origins = set()
        for prior in priors:
            fields(prior, {'answer_id', 'products'}, {'text_parts', 'outcome', 'answer_ref', 'reply_id',
                                                       'origin_requirement_id', 'obligation_checks'})
            answer_id = text(prior['answer_id'], limit=128)
            origin_id = text(prior.get('origin_requirement_id', req['id']), limit=128)
            identity = (answer_id, origin_id)
            if identity in origins:
                raise ContractError('prior_delivery', '同一历史交付原答重复。')
            origins.add(identity)
            if origin_id != req['id'] and (req.get('business_request', {}).get('action') != 'continue_analysis'
                                           or any(k in prior for k in ('outcome', 'text_parts', 'obligation_checks'))):
                raise ContractError('prior_delivery', '当前续问仅可引用旧义务的实际产品。')
            reference = prior.get('answer_ref')
            fields(reference, {'answer_id','path','sha256','snapshot_digest','content_sha256'},
                   {'workbench_scope'})
            if reference['answer_id'] != answer_id:
                raise ContractError('prior_delivery', '原答引用与已交付成员不一致。')
            text(prior.get('reply_id'), limit=128)
            if 'outcome' in prior:
                outcome = prior['outcome']
                fields(outcome, {'status', 'reason'})
                if outcome['status'] not in {'partial', 'answered'} or not isinstance(outcome['reason'], str):
                    raise ContractError('prior_delivery', '历史交付的原义务终态无效。')
            fields(prior['products'], {'claim', 'artifact', 'effect'})
            carried = set()
            for kind, rows in (('claim', claims), ('artifact', artifacts), ('effect', effects)):
                items = set(refs(prior['products'][kind], limit=2048 if kind == 'claim' else 128))
                if not items <= {item['id'] for item in rows}:
                    raise ContractError('prior_delivery', '已交付引用没有当前同一产品。')
                carried.update(items)
            if (not req.get('request_root') or req['withdrawn']
                    or not carried):
                raise ContractError('prior_delivery', '已交付产品不属于同一有效原请求。')
            checks = prior.get('obligation_checks', [])
            original = req.get('source_request', '')
            parts = prior.get('text_parts', [])
            if not isinstance(parts, list) or len(parts) > 256:
                raise ContractError('prior_delivery', '旧实际文字须有界并绑定准确原答。')
            support = carried | {part['part_id'] for part in parts
                                 if isinstance(part, dict) and isinstance(part.get('part_id'), str)}
            if not isinstance(checks, list) or len(checks) > 128:
                raise ContractError('prior_delivery', '旧原问证明须为有界逐段清单。')
            for check in checks:
                fields(check, {'source', 'kind', 'outcome', 'support_refs', 'reason'})
                span = check['source']
                fields(span, {'start', 'end'})
                if (type(span['start']) is not int or type(span['end']) is not int
                        or not 0 <= span['start'] < span['end'] <= len(original)
                        or check['outcome'] != 'satisfied' or not check['support_refs']
                        or not set(refs(check['support_refs'], limit=2048)) <= support):
                    raise ContractError('prior_delivery', '旧原问证明须绑定实际交付的原段和成员。')
                text(check['kind'], limit=128)
                text(check['reason'], limit=2048)
            for part in parts:
                if (not isinstance(part, dict) or part.get('kind') not in {'text','hypothesis'} or part.get('disposition') != 'accepted'
                        or part.get('semantic_reviewed') is not True or req['id'] not in part.get('requirement_ids', ())):
                    raise ContractError('prior_delivery', '旧文字不是同一原问的实际已审核交付。')
                text(part.get('rendered_text'), limit=16000)
                if part['kind']=='hypothesis':
                    if (part.get('relation') not in {'supported','refuted','contested','unresolved'}
                            or not set(refs(part.get('claim_refs', ()))) <= {claim['id'] for claim in claims}
                            or not part.get('claim_refs') or not isinstance(part.get('limitations'), list)):
                        raise ContractError('prior_delivery', '旧正式假设须保原关系和当前真实测量。')
                    text(part.get('ref'), limit=128)
                if checks:
                    text(part.get('part_id'), limit=128)
        required = req.get('required_delivery_contracts', [])
        if not isinstance(required, list) or len(required) > 32:
            raise ContractError('required_delivery_contracts', '原必要交付定义须为有界清单。')
        _unique(required)
        for delivery in required:
            fields(delivery, {'id','requirement_id','kind','label','scope'})
            from data_agent.agent.delivery_contracts import DELIVERY_KINDS
            from data_agent.agent.delivery_contracts import OPEN_KINDS, validate_business_scope
            if delivery['requirement_id'] != req['id'] or delivery['kind'] not in DELIVERY_KINDS:
                raise ContractError('required_delivery_contracts', '原必要交付定义不属于该原义务。')
            text(delivery['label'], limit=512)
            validate_business_scope(delivery['scope'], required=delivery['kind'] not in OPEN_KINDS,
                measurement=delivery['kind']=='measurement', operation=delivery['kind']=='operation',
                metadata=delivery['kind']=='table')
        required_refs = refs(req.get('required_delivery_refs', []), limit=32)
        if set(required_refs).intersection(delivery['id'] for delivery in required):
            raise ContractError('required_delivery_contracts', '原必要交付定义与跨义务引用不能重复。')
        if 'execution_boundary' in req:
            boundary = req['execution_boundary']
            fields(boundary, {'source_message_ref','status','error_code'})
            text(boundary['error_code'], limit=128)
            if (not req.get('request_root') or boundary['status'] != 'rejected'
                    or boundary['source_message_ref'] != req['source_turn']):
                raise ContractError('execution_authorization_origin','执行边界不属于本规范原请求。')
        if 'necessary_scope' in req:
            from data_agent.agent.request_requirements import validate_confirmed_necessary_scope
            validate_confirmed_necessary_scope(req['necessary_scope'])
            if not req.get('request_root') or req['necessary_scope']['requirement_id']!=req['id']:
                raise ContractError('necessary_scope_owner','已确认必要范围不属于本规范原请求。')
        for key in ('business_request', 'business_continuation'):
            if key not in req:
                continue
            transition=req[key]
            fields(transition,{'action','arguments','owner_id','source_message_ref'})
            if not isinstance(transition['arguments'],dict):
                raise ContractError('business_request','业务事务参数无效。')
            for name in ('action','owner_id','source_message_ref'):text(transition[name],limit=128)
            if key == 'business_continuation' and (not req.get('request_root')
                    or transition['action'] != 'continue_analysis'
                    or transition['source_message_ref'] != req['source_turn']
                    or transition['owner_id'] == req['id']):
                raise ContractError('business_request', '续用事务与规范原问不一致。')
        required_effects=req.get('required_business_effects',[])
        if not isinstance(required_effects,list) or len(required_effects)>16:
            raise ContractError('business_request','必要业务效果须为有界原事务清单。')
        for transition in required_effects:
            fields(transition,{'action','arguments','owner_id','source_message_ref'})
            if transition['action'] not in {'replace_current_analysis_source','withdraw_current_analysis'}:
                raise ContractError('business_request','内部绑定不能变成用户必要操作。')
            if transition['source_message_ref']!=req['source_turn']:
                raise ContractError('business_request','业务效果不属于该原请求。')
        if 'answer_baseline' in req:
            baseline = req['answer_baseline']
            fields(baseline, {'answer_id','answer_ref','requirement_outcomes','obligation_origins'})
            reference = baseline['answer_ref']
            fields(reference, {'answer_id','path','sha256','snapshot_digest','content_sha256'}, {'workbench_scope'})
            if (baseline['answer_id'] != reference['answer_id']
                    or req.get('answer_style', {}).get('source_answer_id') != reference['answer_id']):
                raise ContractError('answer_baseline', '改写和原接受答案身份不一致。')
            origins = baseline['obligation_origins']
            if not isinstance(origins, list) or len(origins) > 128 * 128:
                raise ContractError('answer_baseline','原义务出处必须为有界同一接受对象清单。')
            origin_counts, seen_origins = {}, set()
            for origin in origins:
                fields(origin, {'requirement_id','source_turn','source_request','source','kind'}, {'products'})
                refs(origin.get('products', []), limit=128)
                span = origin['source']
                fields(span, {'start','end'})
                if (origin['kind'] not in {'result','operation','explanation','presentation'}
                        or type(span['start']) is not int or type(span['end']) is not int
                        or not 0 <= span['start'] < span['end'] <= len(origin['source_request'])):
                    raise ContractError('answer_baseline','原义务出处不属于该原请求或其原文范围。')
                key = encode({k: origin[k] for k in ('requirement_id','source_turn','source','kind')})
                rid = origin['requirement_id']
                origin_counts[rid] = origin_counts.get(rid, 0) + 1
                if key in seen_origins or origin_counts[rid] > 128:
                    raise ContractError('answer_baseline','同一原请求义务出处重复或超过原审核上限。')
                seen_origins.add(key)
            outcomes = baseline['requirement_outcomes']
            if not isinstance(outcomes, list) or len(outcomes) > 128:
                raise ContractError('answer_baseline','原完成状态须来自同一接受对象。')
            for outcome in outcomes:
                fields(outcome, {'requirement_id','source_turn','status','reason'})
                if outcome['status'] not in GAP_STATUSES | {'answered','partial','withdrawn'}:
                    raise ContractError('answer_baseline','原完成状态无效。')
        if 'answer_style' in req:
            style=req['answer_style']
            fields(style,{'style','scope','source_requirement_ids'},{'source_answer_id'})
            if (style['style'] not in {'business','analyst','manager','plain','technical'}
                    or style['scope'] not in {'turn','session'} or not req.get('source_request')
                    or any(req.get(k) for k in ('claim_ids','open_purposes','artifact_ids','effect_ids','answer_constraint'))):
                raise ContractError('style_binding','风格需求须由整篇兑现，不能兼作独立事实或内容义务。')
            if not set(refs(style['source_requirement_ids'])).issubset({r['id'] for r in requirements}):
                raise ContractError('style_binding','风格的原目标关系不在当前需求范围内。')
            if 'source_answer_id' in style:text(style['source_answer_id'],limit=128)
        if "answer_constraint" in req and (req["answer_constraint"] is not True or not req.get("source_request")
                or any(req.get(k) for k in ("claim_ids","open_purposes","artifact_ids","effect_ids","context_claim_ids","gap"))):
            raise ContractError("constraint_binding", "全篇约束须绑定完整原请求，不能兼作独立交付。")
        if "verified_limits" in req:
            if not isinstance(req["verified_limits"],list) or len(req["verified_limits"])>128:raise ContractError("public_gap","已核范围清单无效。")
            for item in req["verified_limits"]:
                if item.get("kind")=="source_unit":
                    fields(item,{"kind","code","dataset","metric","units"})
                    if item["code"] not in {"unit_unverified","unit_missing","unit_mixed"}:raise ContractError("public_gap","源单位状态未知。")
                    text(item["dataset"]);text(item["metric"]);refs(item["units"])
                elif item.get('kind') in {'dataset_absence','dataset_presence'}:
                    fields(item,{'kind','dataset','source_request_id','tool_call_id','tool_name','call_message_index'})
                    for key in ('dataset','source_request_id','tool_call_id','tool_name'):text(item[key])
                    if not req.get('request_root') or item['source_request_id'] != req['source_turn']:
                        raise ContractError('public_gap','来源缺失未绑定本次原请求。')
                    if type(item['call_message_index']) is not int or item['call_message_index'] < 0:
                        raise ContractError('public_gap','来源缺失没有原调用消息位置。')
                elif item.get("kind")=="hypothesis_pending":
                    fields(item,{"kind","hypothesis_id","dataset","claim","source_current"})
                    text(item["hypothesis_id"]);text(item["dataset"])
                    if type(item['source_current']) is not bool or not isinstance(item['claim'],str):
                        raise ContractError('public_gap','假设范围无效。')
                    if not item['source_current'] and item['claim']:
                        raise ContractError('public_gap','失效来源不作为当前候选范围。')
                else:raise ContractError("public_gap","已核范围类型未知。")
        if "gap_context" in req:
            fields(req["gap_context"],{"code","datasets"},{"products","next_step"})
            if req["gap_context"]["code"] not in {"source_version_changed","dataset_missing","source_replacement_pending","execution_failed","source_trust_unavailable","historical_reference_unresolved"}:raise ContractError("public_gap","缺口上下文类型未知。")
            refs(req["gap_context"]["datasets"])
            gap_context = req['gap_context']
            if 'next_step' in gap_context and (gap_context['next_step'] != 'upload_dataset'
                    or gap_context['code'] != 'dataset_missing' or len(gap_context['datasets']) != 1):
                raise ContractError('public_gap', '下一步须绑定单个已核缺失数据集。')
            if 'products' in req['gap_context']:
                from data_agent.agent.delivery_contracts import validate_business_scope
                products=req['gap_context']['products']
                if (req['gap_context']['code']!='source_trust_unavailable' or not req.get('request_root')
                        or not isinstance(products,list) or len(products)>2048):
                    raise ContractError('public_gap','不可核产品上下文不属于原请求的来源证明。')
                identities=[]
                for product in products:
                    fields(product,{'id','receipt_id','scope'})
                    text(product['receipt_id'],limit=128)
                    scope=validate_business_scope(product['scope'],required=True)
                    if (product['id']!=source_gap_id(product['receipt_id'],scope)
                            or not set(scope['datasets']).issubset(req['gap_context']['datasets'])):
                        raise ContractError('public_gap','不可核产品与原回执或来源范围不一致。')
                    identities.append(product['id'])
                if len(set(identities))!=len(identities):
                    raise ContractError('public_gap','不可核产品证明身份重复。')
        if "source_request" in req: text(req["source_request"],limit=128_000)
        if 'business_context' in req:
            business=req['business_context']
            fields(business,{'original_request','effective_changes','current_request'},{'hypothesis_sets','source_changes','prior_tasks','owner_id','source_data_identities','scope_amendments'})
            if 'owner_id' in business:text(business['owner_id'])
            if 'scope_amendments' in business:
                from data_agent.agent.request_requirements import validate_scope_amendment_view
                validate_scope_amendment_view(business['scope_amendments'])
                for change in business['scope_amendments']:
                    if (change['original']['business_requirement_id']!=business.get('owner_id')
                            or not any(ref['confirmation_id']==change['confirmation_id'] and ref['response_id']==change['response_id']
                                and ref['response']=='confirm_amendment' for ref in confirmation_refs)):
                        raise ContractError('scope_amendment_identity','具名变更没有本业务真实选择的原确认引用。')
            if 'source_data_identities' in business and not isinstance(business['source_data_identities'], dict):
                raise ContractError('business_context', '原业务输入来源身份必须是宿主映射。')
            if 'prior_tasks' in business:
                if not isinstance(business['prior_tasks'],list) or len(business['prior_tasks'])>128:
                    raise ContractError('business_context','原业务任务投影必须有界。')
                for task in business['prior_tasks']:
                    fields(task,{'original_request','source_message_ref','source_data_identities'})
                    text(task['original_request'],limit=128_000);text(task['source_message_ref'])
                    if not isinstance(task['source_data_identities'],dict):
                        raise ContractError('business_context','原业务来源身份不可核。')
            text(business['original_request'],limit=128_000);text(business['current_request'],limit=128_000)
            if not isinstance(business['effective_changes'],list):raise ContractError('business_context','业务变更必须保留原消息列表。')
            for change in business['effective_changes']:text(change,limit=128_000)
            for key in ('hypothesis_sets','source_changes'):
                if key in business and (not isinstance(business[key],list) or len(business[key])>128):
                    raise ContractError('business_context','业务原件投影必须是有界清单。')
            for ref in business.get('hypothesis_sets',[]):
                fields(ref,{'id','dataset','sha256','source_data_identity'})
                text(ref['id']);text(ref['dataset']);text(ref['sha256'])
                if not isinstance(ref['source_data_identity'],dict):raise ContractError('business_context','假设来源身份不可核。')
            for change in business.get('source_changes',[]):
                if not isinstance(change,dict) or change.get('operation')!='replace_source':
                    raise ContractError('business_context','当前业务来源变更原件无效。')
        if "pending_deliveries" in req:
            pending=req["pending_deliveries"]
            if not isinstance(pending,list) or len(pending)>128: raise ContractError("public_gap","缺口清单无效。")
            for delivery in pending:
                fields(delivery,{"id","kind","datasets","metrics","quantity","status","hypothesis_ids"},
                       {"day", "restriction_unverified", "restriction_text", "measurement_unverified"})
                from data_agent.agent.delivery_contracts import DELIVERY_KINDS
                if delivery["kind"] not in DELIVERY_KINDS or delivery["status"] not in GAP_STATUSES: raise ContractError("public_gap","缺口类型未知。")
                text(delivery["id"],limit=128);refs(delivery["datasets"]);refs(delivery["metrics"])
                refs(delivery["hypothesis_ids"])
                if delivery["quantity"] is not None:text(delivery["quantity"],limit=128)
                if 'measurement_unverified' in delivery and (
                        delivery['measurement_unverified'] is not True or delivery['kind'] != 'measurement'
                        or delivery['quantity'] is not None or delivery['metrics']):
                    raise ContractError('public_gap', '未交付测量的待核描述无效。')
                if 'restriction_unverified' in delivery and (
                        delivery['restriction_unverified'] is not True or delivery['kind'] != 'measurement' or 'day' in delivery):
                    raise ContractError('public_gap', '未交付测量的待核范围无效。')
                if 'restriction_text' in delivery:
                    restriction = delivery['restriction_text']
                    if (not delivery.get('restriction_unverified') or not isinstance(restriction, str)
                            or not restriction.strip() or restriction not in req.get('source_request', '')):
                        raise ContractError('public_gap', '待核范围须属于完整原请求。')
                if 'day' in delivery:
                    from datetime import date
                    try:
                        day = delivery['day']
                        if date.fromisoformat(day).isoformat() != day:
                            raise ValueError
                    except (TypeError, ValueError) as exc:
                        raise ContractError('public_gap', '未交付测量的日期范围无效。') from exc
        if "effect_ids" in req:
            refs(req["effect_ids"])
            if not set(req["effect_ids"]).issubset({e["id"] for e in effects}):raise ContractError("effect_ref","操作效果引用不属于当前宿主清单。")
        if "context_claim_ids" in req:
            refs(req["context_claim_ids"],limit=2048)
            if not set(req["context_claim_ids"]).issubset({c["id"] for c in claims}):
                raise ContractError("context_claim_ref", "解释证据不属于当前宿主事实清单。")
        if 'product_claim_ids' in req:
            refs(req['product_claim_ids'], limit=2048)
            if not req.get('request_root') or not set(req['product_claim_ids']).issubset(req.get('context_claim_ids', [])):
                raise ContractError('display_product_ref', '展示产品越出原请求的当前已核事实。')
        if 'disclosure_excluded_refs' in req:
            excluded = refs(req['disclosure_excluded_refs'],limit=2048)
            available={p['id'] for p in [*claims,*artifacts,*effects]}
            if not set(excluded)<=available: raise ContractError('disclosure_product_ref','披露限制引用越出真实产品。')
        if 'display_product_refs' in req:
            display = refs(req['display_product_refs'], limit=2048)
            available = set(req.get('product_claim_ids', [])) | set(req.get('product_artifact_ids', [])) | set(req.get('product_effect_ids', []))
            if not req.get('request_root') or not set(display).issubset(available):
                raise ContractError('display_product_ref', '展示范围越出当前已核产品。')
            if not set(req.get('direct_product_refs', [])).issubset(display):
                raise ContractError('display_product_ref', '直达产品不属于本问展示范围。')
        if 'direct_product_refs' in req:
            direct = refs(req['direct_product_refs'], limit=2048)
            available = set(req.get('product_claim_ids', [])) | set(req.get('product_artifact_ids', [])) | set(req.get('product_effect_ids', []))
            if not req.get('request_root') or not set(direct).issubset(available):
                raise ContractError('display_product_ref', '直达交付越出本次已核产品范围。')
        for kind, products in (('artifact',artifacts),('effect',effects)):
            key='product_'+kind+'_ids'
            if key in req:
                refs(req[key],limit=2048)
                if not req.get('request_root') or not set(req[key]).issubset({p['id'] for p in products}):
                    raise ContractError('display_product_ref', '可用产品越出当前宿主原件清单。')
        text(req["text"])
        text(req["source_turn"], limit=128)
        for key in ("claim_ids","open_purposes","artifact_ids"):
            refs(req[key],limit=2048 if key=="claim_ids" else 128)
        if not set(req["open_purposes"]).issubset(PURPOSES) or type(req["withdrawn"]) is not bool:
            raise ContractError("invalid_requirement", "需求类型或生命周期无效。")
        if req["gap"] is not None:
            _validate_gap(req['gap'], '未知缺口状态。')
        if not req["withdrawn"] and not (req.get('request_root') or req.get("answer_constraint") or req.get('answer_style') or req["claim_ids"] or req["open_purposes"] or req["artifact_ids"] or req.get("effect_ids") or req["gap"]):
            raise ContractError("unbound_requirement", "需求必须有具体交付绑定或缺口。")
    proofs = {}
    for claim in claims:
        fields(claim, {"id","label","value","unit","scope","limitations","basis_refs"}, {"derivation","target"})
        if "target" in claim:
            fields(claim["target"], {"dataset","tool","parameters"}, {"metric","statistic","hypothesis_id","deliverable","source_message_ref","completion_gap","business_product","curve_display","curve_scale_binding","source_scale_declaration","output_scope","source_unit_proof","source_unit_proofs","source_unit_gaps","subject_data_identities","source_scope","input_views","observed_date_columns","resample_audit","resample_output_rows","curve_observation","curve_point","contribution_method","forecast_method","synthesis_method","synthesis_contributions","transform_method","ranking_method","segmentation_method","cohort_method","time_series_method","attribution_method","funnel_method"})
            if claim["target"]["dataset"] != claim["scope"]["dataset"] or not isinstance(claim["target"]["parameters"],dict):
                raise ContractError("invalid_target", "原生事实目标与范围不一致。")
            if (claim['target']['tool']=='transform_data'
                    and claim['target']['parameters'].get('operation') not in {'filter','resample'}
                    and 'transform_method' not in claim['target']):
                raise ContractError('transform_method','原生变换缺少原生产者配置。')
            if 'transform_method' in claim['target']:
                target=claim['target'];method=target['transform_method']
                if (target['tool']!='transform_data' or not isinstance(method,dict)
                        or method.get('operation')!=target['parameters'].get('operation')):
                    raise ContractError('transform_method','变换方法不属于原工具或操作。')
                from data_agent.tools.data_transform import transform_method_items
                try:transform_method_items(method,target['parameters']['name'])
                except ContractError:raise
                except (ValueError,TypeError,KeyError) as exc:
                    raise ContractError('transform_method','原生变换配置结构无效。') from exc
            if claim['target']['tool']=='top_n' or 'ranking_method' in claim['target']:
                if claim['target']['tool']!='top_n' or 'ranking_method' not in claim['target']:
                    raise ContractError('ranking_method','原排序方法缺失或不属于Top N产品。')
                from data_agent.tools.eda import top_n_method_items
                try:top_n_method_items(claim['target']['ranking_method'])
                except ContractError:raise
                except (ValueError,TypeError,KeyError) as exc:
                    raise ContractError('ranking_method','原排序配置或计数结构无效。') from exc
            for method_tool,method_key in (('segmentation_analysis','segmentation_method'),('cohort_analysis','cohort_method')):
                if claim['target']['tool']!=method_tool and method_key not in claim['target']:continue
                if claim['target']['tool']!=method_tool or method_key not in claim['target']:
                    raise ContractError(method_key,'原方法详情缺失或不属于本生产者。')
                from data_agent.tools.eda import segmentation_method_items,cohort_method_items
                items=segmentation_method_items if method_tool=='segmentation_analysis' else cohort_method_items
                try:items(claim['target'][method_key])
                except ContractError:raise
                except (ValueError,TypeError,KeyError) as exc:
                    raise ContractError(method_key,'原方法配置或观察数量结构无效。') from exc
            for method_tool,method_key in (('analyze_time_series','time_series_method'),('attribution_analysis','attribution_method')):
                if claim['target']['tool']!=method_tool and method_key not in claim['target']:continue
                if claim['target']['tool']!=method_tool or method_key not in claim['target']:
                    raise ContractError(method_key,'原方法详情缺失或不属于本生产者。')
                from data_agent.tools.eda import time_series_method_items
                from data_agent.tools.factor_analysis import attribution_method_items
                items=time_series_method_items if method_tool=='analyze_time_series' else attribution_method_items
                try:items(claim['target'][method_key])
                except ContractError:raise
                except (ValueError,TypeError,KeyError) as exc:
                    raise ContractError(method_key,'原方法配置或观察数量结构无效。') from exc
            if claim['target']['tool']=='funnel_analysis' or 'funnel_method' in claim['target']:
                if claim['target']['tool']!='funnel_analysis' or 'funnel_method' not in claim['target']:
                    raise ContractError('funnel_method','原漏斗方法缺失或不属于本工具。')
                from data_agent.tools.eda import funnel_method_items
                try:funnel_method_items(claim['target']['funnel_method'])
                except ContractError:raise
                except (ValueError,TypeError,KeyError) as exc:
                    raise ContractError('funnel_method','原漏斗配置或准确操作数结构无效。') from exc
            if 'source_scope' in claim['target']:
                from data_agent.agent.publication.source_scope import validate_filter_source_scope
                validate_filter_source_scope(claim)
            from data_agent.agent.publication.source_units import validate_source_unit_target
            validate_source_unit_target(claim)
            if "subject_data_identities" in claim["target"]:
                subject = claim["target"]["subject_data_identities"]
                if (not isinstance(subject, dict) or set(subject) != {claim["scope"]["dataset"]}
                        or any(not any(proof["data_identities"].get(name) == identity for proof in claim["basis_refs"])
                               for name, identity in subject.items())):
                    raise ContractError("invalid_target", "测量对象必须精确绑定同一原回执中的对象身份。")
            if "business_product" in claim["target"]:
                product=claim["target"]["business_product"]
                if product.get("kind") is None: fields(product,{"kind"})
                else:
                    from data_agent.agent.delivery_contracts import DELIVERY_KINDS
                    from data_agent.agent.delivery_contracts import validate_business_scope
                    fields(product,{"kind","metrics","quantity","parameters"})
                    if product["kind"] not in DELIVERY_KINDS: raise ContractError("invalid_product","Unknown product type.")
                    validate_business_scope({k:v for k,v in product.items() if k in {"quantity","parameters"} or k=="metrics" and v})
            text(claim["target"]["tool"],limit=128)
            for key in ("metric","statistic","hypothesis_id","source_message_ref"):
                if key in claim["target"]: text(claim["target"][key],limit=128)
            if "completion_gap" in claim["target"]:
                _validate_gap(claim['target']['completion_gap'], '未知交付缺口。')
            if "deliverable" in claim["target"] and type(claim["target"]["deliverable"]) is not bool:
                raise ContractError("invalid_target", "交付标识必须为布尔值。")
            if 'curve_scale_binding' in claim['target']:
                proof=claim['target']['curve_scale_binding']
                fields(proof,{'unit','receipt_id','data_identities','mapping','confirmations'},
                    {'declaration','declaration_display_allowed','origin','confirmed_source_scales'})
                if (claim['target']['tool']!='curve_fitting' or proof['unit'] not in {None,'proportion','percent'}
                        or not isinstance(proof['confirmations'],list) or proof['unit'] is not None and not proof['confirmations']
                        or not isinstance(proof['data_identities'],dict) or not isinstance(proof['mapping'],dict)
                        or proof['receipt_id'] not in {b['receipt_id'] for b in claim['basis_refs']}):
                    raise ContractError('curve_scale_binding','尺度证明未绑定真实曲线回执。')
            if 'input_views' in claim['target']:
                views=claim['target']['input_views']
                if claim['target']['tool']!='run_python' or not isinstance(views,dict):
                    raise ContractError('sandbox_input_projection','输入副本只能属于真实Python输出。')
                for name,view in views.items():
                    fields(view,{'fields','row_scopes','rows'})
                    if (name not in claim['basis_refs'][0]['data_identities'] or type(view['rows']) is not int or view['rows']<0
                            or not isinstance(view['fields'],list) or not all(isinstance(c,str) for c in view['fields'])
                            or not isinstance(view['row_scopes'],list)):
                        raise ContractError('sandbox_input_projection','Python输入副本身份或形状无效。')
            target=claim['target']
            if 'synthesis_method' in target:
                method=target['synthesis_method']
                fields(method,{'method','status','date_column','source_datasets','metric_map','grain','timezone',
                    'coverage','observation','aligned_rows','missing_aligned_dates'})
                names=method['source_datasets']
                if (target['tool']!='synthesize_time_series' or method['method']!='calendar_day_sum_outer_alignment'
                        or method['status'] not in {'supported','partial'} or method['grain']!='calendar_day'
                        or not isinstance(names,list) or len(names)<2 or len(set(names))!=len(names)
                        or type(method['aligned_rows']) is not int or method['aligned_rows']<1):
                    raise ContractError('synthesis_method','多源方法详情必须绑定真实自然日外对齐。')
                text(method['date_column'],limit=2048)
                if method['timezone'] is not None:text(method['timezone'],limit=2048)
                for key in ('metric_map','coverage','observation','missing_aligned_dates'):fields(method[key],set(names))
                for name in names:
                    text(name,limit=2048);text(method['metric_map'][name],limit=2048)
                    row=method['coverage'][name]
                    fields(row,{'metric','rows','effective_rows','start','end','distinct_dates','timezone'})
                    if row['metric']!=method['metric_map'][name] or row['timezone']!=method['timezone']:
                        raise ContractError('synthesis_method','每源指标或真实时区不一致。')
                    for key in ('start','end'):text(row[key],limit=128)
                    audit=method['observation'][name]
                    fields(audit,{'rows','effective_rows','excluded_rows','missing_dates','invalid_dates',
                        'missing_values','nonnumeric_values','nonfinite_values','reason_counts_may_overlap'})
                    counts=[row[key] for key in ('rows','effective_rows','distinct_dates')]
                    counts += [value for key,value in audit.items() if key!='reason_counts_may_overlap']
                    counts.append(method['missing_aligned_dates'][name])
                    if audit['reason_counts_may_overlap'] is not True or any(type(value) is not int or value<0 for value in counts):
                        raise ContractError('synthesis_method','多源数量必须保真实阶段及重叠原因角色。')
            if 'forecast_method' in target:
                method=target['forecast_method']
                fields(method,{'method','status','reason_code','requested_method','periods','date_column','value_column',
                    'observation','date_range','backtest_split','interval'})
                if (target['tool']!='forecast' or method['method'] not in {'ordered_holdout_baselines','naive_last_value','linear_trend'}
                        or method['status'] not in {'supported','limited'} or method['requested_method'] not in {'auto','backtest'}
                        or method['reason_code'] not in {'','insufficient_time_points','missing_time_intervals'}
                        or type(method['periods']) is not int or method['periods']<1):
                    raise ContractError('forecast_method','预测方法详情未绑定原受支持方法。')
                for key in ('date_column','value_column'):text(method[key],limit=2048)
                fields(method['observation'],{'source_rows','effective_rows','excluded_rows','missing_date','invalid_date',
                    'missing_value','non_numeric_value','nonfinite_value','time_points','collapsed_duplicate_rows',
                    'duplicate_timestamp_groups','duplicate_aggregation','equal_intervals','interval'})
                for key,value in method['observation'].items():
                    if key not in {'duplicate_aggregation','equal_intervals','interval'} and (type(value) is not int or value<0):
                        raise ContractError('forecast_method','预测观测计数无效。')
                spans=[method['date_range']]
                if method['backtest_split'] is not None:
                    fields(method['backtest_split'],{'training_points','validation_points','training_range','validation_range'})
                    if any(type(method['backtest_split'][key]) is not int or method['backtest_split'][key]<1 for key in ('training_points','validation_points')):
                        raise ContractError('forecast_method','训练与留出点数无效。')
                    spans += [method['backtest_split'][key] for key in ('training_range','validation_range')]
                for span in spans:
                    if span is not None:
                        fields(span,{'start','end'})
                        for value in span.values():text(value,limit=128)
                fields(method['interval'],{'method','multiplier','residual_count','residual_std','coverage_probability','future_uncertainty_validated'})
                if (method['interval']['method']!='uncalibrated_residual_heuristic' or method['interval']['multiplier']!=1.96
                        or method['interval']['coverage_probability'] is not None or method['interval']['future_uncertainty_validated'] is not False):
                    raise ContractError('forecast_method','残差启发带不得升级为校准覆盖。')
            if 'contribution_method' in target:
                method=target['contribution_method']
                fields(method,{'aggregation','metric','dimension','date_column','reference_date','periods','observation','percentage_denominators','denominator_values'})
                if target['tool']!='contribute_decomposition' or method['aggregation'] not in {'sum','mean'}:
                    raise ContractError('contribution_method','贡献分解必须绑定原方法。')
                for key in ('metric','dimension','date_column','reference_date'):text(method[key],limit=2048)
                fields(method['periods'],{'period_a','period_b'})
                for period in method['periods'].values():
                    fields(period,{'range','rows','day_count','weekday_count','weekend_count'})
                    if (not isinstance(period['range'],list) or len(period['range'])!=2
                            or any(not isinstance(value,str) for value in period['range'])
                            or any(type(period[key]) is not int or period[key]<0 for key in ('rows','day_count','weekday_count','weekend_count'))):
                        raise ContractError('contribution_method','实际窗口和记录数形状无效。')
                fields(method['observation'],{'source_rows','effective_rows','excluded_rows','missing_time','invalid_time',
                    'missing_metric','missing_dimension','outside_period_rows','overlap_rows'})
                if any(type(value) is not int or value<0 for value in method['observation'].values()):
                    raise ContractError('contribution_method','贡献分解审计必须保真实计数。')
                if method['percentage_denominators']!={'contribution_pct':'abs(total_change)','total_change_pct':'abs(period_a.value)'}:
                    raise ContractError('contribution_method','百分比分母角色无效。')
                fields(method['denominator_values'],set(),{'contribution_pct','total_change_pct','daily_change_pct'})
                import math
                if any(type(value) not in {int,float} or not math.isfinite(value) or value<0 for value in method['denominator_values'].values()):
                    raise ContractError('contribution_method','实际百分比分母无效。')
            if 'curve_observation' in target:
                curve=target['curve_observation']
                fields(curve,{'method','status','effective_n','observed_x_range','configuration','value_fields','coordinate_fields','label_fields','range_limitation_index'})
                config=curve['configuration']
                fields(config,{'mode','zero_values','value_scale','compare_weights','weight_col','mature_through_col','series_columns','x_col','y_col'})
                if (target['tool']!='curve_fitting' or curve['method']!='curve_family_comparison'
                        or curve['status'] not in {'supported','limited'}
                        or type(curve['effective_n']) is not int or curve['effective_n']<0
                        or config['mode'] not in {'wide_series','long_columns'} or config['zero_values'] not in {'keep','exclude'}
                        or config['value_scale'] not in {'unknown','fraction','percentage_points'}
                        or type(config['compare_weights']) is not bool):
                    raise ContractError('curve_observation','曲线实际方法与观测配置无效。')
                for key in ('value_fields','coordinate_fields','label_fields'):refs(curve[key],limit=2048)
                refs(config['series_columns'],limit=2048)
                for key in ('weight_col','mature_through_col','x_col','y_col'):
                    if not isinstance(config[key],str):raise ContractError('curve_observation','曲线字段身份无效。')
                observed=curve['observed_x_range']
                if observed is not None:
                    import math
                    if (not isinstance(observed,list) or len(observed)!=2
                            or any(type(v) not in {int,float} or not math.isfinite(v) for v in observed) or observed[0]>observed[1]):
                        raise ContractError('curve_observation','曲线坐标覆盖无效。')
                position=curve['range_limitation_index']
                if (position is not None and (type(position) is not int or not 0<=position<len(claim['limitations']))):
                    raise ContractError('curve_observation','坐标限制必须绑定原文字位置。')
            _validate_point_method_members(claim)
            if 'observed_date_columns' in target:
                observed=target['observed_date_columns']
                fields(observed,{'kind','columns','collection_cutoff'})
                if (target['tool']!='describe_dataset' or observed['kind']!='observed_date_columns'
                        or observed['collection_cutoff']!='unknown' or not isinstance(observed['columns'],dict)):
                    raise ContractError('native_observed_dates','日期观测角色无效。')
                for column,row in observed['columns'].items():
                    text(column)
                    fields(row,{'min','max','non_null_rows','distinct_values'})
                    if (any(not isinstance(row[k],str) for k in ('min','max'))
                            or any(type(row[k]) is not int or row[k]<0 for k in ('non_null_rows','distinct_values'))):
                        raise ContractError('native_observed_dates','日期观测必须保准确端点与数量。')
            if 'resample_audit' in target or 'resample_output_rows' in target:
                if (target['tool']!='transform_data' or target['parameters'].get('operation')!='resample'
                        or 'resample_audit' not in target or type(target.get('resample_output_rows')) is not int
                        or target['resample_output_rows']<0):
                    raise ContractError('resample_method','重采样方法必须绑定同次实际操作与输出数量。')
                audit=target['resample_audit']
                counts={'source_rows','effective_rows','excluded_rows','missing_date_rows','invalid_date_rows'}
                fields(audit,counts|{'method'})
                fields(audit['method'],{'date_column','frequency','aggregation'})
                if any(type(audit[k]) is not int or audit[k]<0 for k in counts):
                    raise ContractError('resample_method','重采样实际输入计数无效。')
                text(audit['method']['date_column']);text(audit['method']['frequency'])
                if not isinstance(audit['method']['aggregation'],dict):
                    raise ContractError('resample_method','实际聚合映射无效。')
                for column,methods in audit['method']['aggregation'].items():
                    text(column)
                    for method in methods if isinstance(methods,list) else [methods]:text(method)
            if 'output_scope' in claim['target']:
                output=claim['target']['output_scope']
                fields(output,{'granularity','fields','row_scope'},{'reference_date'})
                if output.get('reference_date') is not None:text(output['reference_date'],limit=128)
                if output['granularity'] not in {'aggregate','records','metadata'} or not isinstance(output['fields'],list):
                    raise ContractError('product_output_scope','实际产品披露元信息无效。')
            if 'source_scale_declaration' in claim['target']:
                declaration = claim['target']['source_scale_declaration']
                proof = claim['target'].get('curve_scale_binding', {})
                if (declaration != proof.get('declaration') or proof.get('declaration_display_allowed') is not True
                        or declaration.get('schema') != 'canonical_source_scale.v2'
                        or declaration.get('origin') != 'explicit_source_declaration'
                        or declaration.get('scale') not in {'fraction','percentage_points','raw','unconfirmed'}
                        or declaration.get('dataset') != claim['target']['parameters'].get('name')
                        or declaration.get('column') != claim['target']['parameters'].get('y_col')):
                    raise ContractError('source_scale_binding', '尺度提议须绑定实际原回执并保留声明性质。')
            if "curve_display" in claim["target"]:
                display=claim["target"]["curve_display"]
                fields(display,{"value_scale","basis","source_unit_verified"})
                if (claim["target"]["tool"]!="curve_fitting" or display["value_scale"] not in {"fraction","percentage_points"}
                        or display["basis"] not in {"execution_parameters","plan_declaration"} or type(display["source_unit_verified"]) is not bool
                        or display["basis"]=="execution_parameters" and claim["target"]["parameters"].get("value_scale")!=display["value_scale"]
                        or claim["target"].get("business_product",{}).get("parameters",{}).get("curve_value_scale")!=display["value_scale"]):
                    raise ContractError("curve_display", "声明呈现必须来自同一原曲线执行参数，不授予源单位事实。")
        if "derivation" in claim:
            derivation = claim["derivation"]
            if not isinstance(derivation, dict):
                raise ContractError("invalid_derivation", "派生来源必须为对象。")
            if derivation.get("operator") == "inclusive_calendar_days":
                fields(derivation, {"operator","operand_paths"})
                if not isinstance(derivation["operand_paths"], list) or len(derivation["operand_paths"]) != 2:
                    raise ContractError("invalid_derivation", "含首尾日期需要两个原端点。")
            elif derivation.get("operator") == "confirmed_sum_difference":
                fields(derivation,{"operator","confirmation_id","response_id","formula","operand_paths"})
                if not any(ref["confirmation_id"]==derivation["confirmation_id"] and ref["response_id"]==derivation["response_id"] and ref["response"]==encode(derivation["formula"]) for ref in confirmation_refs):
                    raise ContractError("invalid_derivation","账面公式没有当前原用户确认身份。")
                if not isinstance(derivation["operand_paths"],list) or not derivation["operand_paths"]:
                    raise ContractError("invalid_derivation","账面公式没有原聚合输入。")
            elif derivation.get("operator") == "confirmed_business_sum":
                fields(derivation,{"operator","confirmation_id","response_id","column","operand_paths"})
                text(derivation["column"],limit=128)
                if not any(ref["confirmation_id"]==derivation["confirmation_id"] and ref["response_id"]==derivation["response_id"] and ref["response"]=="raw" for ref in confirmation_refs):
                    raise ContractError("invalid_derivation","业务名称没有当前原用户确认。")
                if not derivation["operand_paths"] or derivation["operand_paths"] != [p["result_path"] for p in claim["basis_refs"]] or claim["unit"] is not None:
                    raise ContractError("invalid_derivation","业务名称缺少完整原聚合输入或擅自授予单位。")
            else:
                raise ContractError("invalid_derivation", "未知派生运算。")
        text(claim["label"])
        if claim["unit"] is not None:
            text(claim["unit"],limit=128)
        refs(claim["limitations"])
        fields(claim["scope"], {"dataset","population","time_scope","grain"})
        target=claim.get("target",{})
        product=target.get("business_product",{})
        catalog=target.get("tool")=="list_data" and product.get("kind")=="table" and product.get("parameters",{}).get("catalog_scope")=="current_visible"
        file=target.get("tool") in {"read_file","list_files"} and product.get("kind")=="table" and product.get("parameters",{}).get("file_scope")=="current_readable"
        skills=target.get("tool")=="list_skills" and product.get("kind")=="table" and product.get("parameters",{})=={"catalog_scope":"current_visible","catalog_output":"skills"}
        dataset = claim["scope"]["dataset"] if catalog or file or skills else text(claim["scope"]["dataset"],limit=128)
        if (catalog or file or skills) and (dataset is not None or claim.get("derivation") or claim["unit"] is not None):
            raise ContractError("catalog_scope","目录元数据不能冒充数据测量。")
        if not isinstance(claim["basis_refs"],list) or not claim["basis_refs"]:
            raise ContractError("missing_basis", "数据事实没有成功回执来源。")
        for proof in claim["basis_refs"]:
            fields(proof, {"receipt_id","session_id","tool_name","result_sha256","data_identities","result_path"}, {"catalog_binding"} if catalog else {"file_binding"} if file else {"skills_binding"} if skills else set())
            if catalog:
                validate_catalog_binding(proof.get("catalog_binding"),session_id)
                if proof["tool_name"]!="list_data" or proof["result_path"] not in (["datasets"],["transform_history"]) or product["parameters"].get("catalog_output")!=proof["result_path"][0]:
                    raise ContractError("catalog_scope","目录元数据必须引用对应的原目录字段。")
            if file:
                validate_file_binding(proof.get("file_binding"),session_id)
                expected_key="content" if target["tool"]=="read_file" else "entries"
                if proof["tool_name"]!=target["tool"] or proof["result_path"]!=[expected_key] or product["parameters"]!=proof["file_binding"]["parameters"] or proof["data_identities"]:
                    raise ContractError("file_scope","文件原文/目录不能冒充数据测量或改变实际读取范围。")
            if skills:
                validate_skills_binding(proof.get("skills_binding"),session_id)
                if proof["tool_name"]!="list_skills" or proof["result_path"]!=["skills"] or proof["data_identities"]:
                    raise ContractError("skills_scope","Skills目录不能冒充数据测量或其他结果。")
            rid = text(proof["receipt_id"],limit=128)
            _require_digest(proof['result_sha256'], 'invalid_basis_digest', '原结果摘要无效。')
            identities = proof["data_identities"]
            execution_dataset=dataset
            filtered=claim.get('target',{}).get('source_scope')
            if filtered and dataset==filtered['source_dataset']:
                from data_agent.agent.publication.source_scope import filter_claim_current_identities
                filter_claim_current_identities(claim)
                if (proof['receipt_id']==claim['basis_refs'][0]['receipt_id']
                        and proof['tool_name']=='describe_dataset'
                        and identities=={filtered['child_dataset']:filtered['child_data_identity']}):
                    # Business subject is the parent window; the actual
                    # native read remains this exact child, not a fake parent read.
                    execution_dataset=filtered['child_dataset']
            if proof["session_id"] != session_id or not isinstance(identities,dict) or not (catalog or file or skills) and execution_dataset not in identities:
                raise ContractError("basis_scope", "事实不属于当前会话或数据范围。")
            if any(not isinstance(v,dict) or not v.get("version_id") or not v.get("fingerprint") or data_identities.get(k)!=v
                   for k,v in identities.items()):
                raise ContractError("stale_basis", "事实来源缺少精确当前数据身份。")
            signature = encode({key:value for key,value in proof.items() if key != "result_path"})
            if rid in proofs and proofs[rid] != signature:
                raise ContractError("ambiguous_basis", "同一回执绑定了不同的原结果。")
            proofs[rid] = signature
    for effect in effects:
        fields(effect,{"id","session_id","action","arguments","object","before","permission_scope","receipt_id","result_sha256","data_identities"},{"details","completion_gap","source_writes"})
        if not isinstance(effect['arguments'],dict):raise ContractError('effect_object','操作对象结构无效。')
        if 'source_writes' in effect:
            from data_agent.agent.operation_contracts import INPUT_OPERATIONS
            writes=effect['source_writes']
            if (effect['action'] not in INPUT_OPERATIONS or not isinstance(writes,dict) or not 2<=len(writes)<=3
                    or any(not isinstance(n,str) or not n or not isinstance(proof,dict)
                           or not proof.get('version_id') or not proof.get('fingerprint') for n,proof in writes.items())
                    or writes.get(effect['object']['name'])!=effect['object']['identity']):
                raise ContractError('effect_source_writes','载入效果必须绑定原始、分析及可选归档的实际身份。')
        if "details" in effect and not isinstance(effect["details"],dict):raise ContractError("effect_details","操作详情必须为对象。")
        if (effect['action']=='transform_data' and effect['arguments'].get('operation') not in {'filter','resample'}
                and 'transform_method' not in effect.get('details',{})):
            raise ContractError('transform_method','原生变换效果缺少原生产者配置。')
        if 'transform_method' in effect.get('details',{}):
            method=effect['details']['transform_method']
            if (effect['action']!='transform_data' or not isinstance(method,dict)
                    or method.get('operation')!=effect['arguments'].get('operation')):
                raise ContractError('transform_method','变换效果的方法不属于原操作。')
            from data_agent.tools.data_transform import transform_method_items
            try:transform_method_items(method,effect['arguments']['name'])
            except ContractError:raise
            except (ValueError,TypeError,KeyError) as exc:
                raise ContractError('transform_method','原生变换效果配置结构无效。') from exc
        if "completion_gap" in effect:
            _validate_gap(effect['completion_gap'], '操作缺口状态未知。', code='effect_gap')
        from data_agent.agent.operation_contracts import OPERATION_TOOLS
        if effect["session_id"]!=session_id or effect["action"] not in OPERATION_TOOLS or not effect["receipt_id"] or effect["before"].get("session_id")!=session_id:
            raise ContractError("effect_scope","操作效果不属于当前会话和已知操作。")
        if any(data_identities.get(n)!=i for n,i in effect["data_identities"].items()):raise ContractError("effect_identity","操作对象来源身份变化。")
        if effect["object"].get("kind") not in {"dataset","file","business_task","program_output"} or not effect["object"].get("name"):raise ContractError("effect_object","操作对象结构无效。")
        text(effect["permission_scope"]);text(effect["result_sha256"])
    for artifact in artifacts:
        fields(artifact,{"id","session_id","path","type","description","sha256"},{"target"})
        if "target" in artifact:
            fields(artifact["target"], {"dataset","tool","parameters"}, {"data_identities","receipt_id","completion_gap","chart_binding"})
            if artifact["target"].get("completion_gap"):
                _validate_gap(artifact['target']['completion_gap'], '未知图表范围缺口。')
            if "chart_binding" in artifact["target"]:
                proof=artifact["target"]["chart_binding"];fields(proof,{"metadata_ref","metadata_sha256","result_sha256"},{"publication_level","presentation","output_scope"})
                for key,value in proof.items():
                    if key not in {'presentation','output_scope'}:text(value)
                if 'output_scope' in proof:
                    output = proof['output_scope']
                    fields(output,{'granularity','fields','row_scope'})
                    if output['granularity'] not in {'aggregate','records','metadata'} or not isinstance(output['fields'],list):
                        raise ContractError('chart_output_scope','图表披露元信息无效。')
                if 'presentation' in proof:
                    presentation=proof['presentation']
                    fields(presentation,{'title','scale_mode','scale_series'},
                        {'scatter_mode','chart_text','series','axes','annotations','audits'})
                    if (not isinstance(presentation['title'],str) or presentation['scale_mode'] not in {'raw','normalize','index100'}
                            or not isinstance(presentation['scale_series'],list)):
                        raise ContractError('artifact_target','图标题必须关联真实尺度及数组元信息。')
                    if presentation.get('scatter_mode', 'markers') not in ('markers', 'lines+markers'):
                        raise ContractError('artifact_target', '图样式无效。')
                    from data_agent.tools.chart_contract import normalize_chart_text
                    try:
                        normalize_chart_text(presentation.get('chart_text'))
                    except ValueError as exc:
                        raise ContractError('artifact_target', str(exc)) from exc
                    if any(key in presentation and not isinstance(presentation[key], typ)
                           for key,typ in (('series',list),('axes',dict),('annotations',list),('audits',dict))):
                        raise ContractError('artifact_target', '图内文字与真实系列／范围审计元信息无效。')
                if proof.get('publication_level', 'exploratory') not in {'exploratory', 'result_bound'}:
                    raise ContractError('artifact_target', '未知图表证据等级。')
            if not isinstance(artifact["target"]["parameters"], dict):
                raise ContractError("artifact_target", "产物目标参数无效。")
        if artifact["session_id"] != session_id:
            raise ContractError("artifact_scope", "产物不属于当前会话。")
        path = text(artifact["path"]).replace("\\", "/")
        parts = PurePosixPath(path).parts
        if not parts or PurePosixPath(path).is_absolute() or ".." in parts or ":" in path or "\x00" in path:
            raise ContractError("artifact_path", "产物路径不是当前会话内的相对引用。")
        if parts[0] == "sessions":
            if len(parts) < 4 or parts[1] != session_id:
                raise ContractError("artifact_scope", "产物路径不属于当前会话。")
            parts = parts[2:]
        if len(parts) < 2 or parts[0] not in ARTIFACT_DIRS:
            raise ContractError("artifact_path", "产物路径不是允许的会话产物。")
        text(artifact["type"], limit=128)
        text(artifact["description"])
        _require_digest(artifact['sha256'], 'artifact_digest', '产物字节摘要无效。')
    if not isinstance(confirmation_refs,(list,tuple)) or len(confirmation_refs)>128:
        raise ContractError("confirmation_refs", "确认引用超限。")
    for reference in confirmation_refs:
        fields(reference,{"confirmation_id","response_id","session_id","decision_key","data_version","spec_version","response","status","record_version"})
        if type(reference["record_version"]) is not int or reference["record_version"]<1:
            raise ContractError("confirmation_version","确认缺少原记录版本。")
        if reference["status"] not in {"resolved","skipped","cancelled"}:
            raise ContractError("confirmation_terminal", "确认引用必须是原终态。")
        if reference["session_id"]!=session_id or not reference["response_id"] or not isinstance(reference["data_version"],str):
            raise ContractError("confirmation_scope", "确认引用缺少当前身份。")
    payload = dict(session_id=session_id,turn_id=turn_id,history_revision=history_revision,
        requirement_revision=requirement_revision,mode=mode,requirements=requirements,claims=claims,
        artifacts=artifacts,effects=list(effects),data_identities=data_identities,uses_result_context=uses_result_context,confirmation_refs=list(confirmation_refs),
        current_use_views=list(current_use_views), hypothesis_execution_contexts=contexts)
    if current_use_views:
        use_claims = retained_use_claims(claims, current_use_views)
        requirements_by_id = {r['id']: r for r in requirements}
        if not isinstance(current_use_requirements, list):
            raise ContractError('current_use_view', '必要用途缺少本快照原所有者清单。')
        owners = {r['id']: r for r in current_use_requirements}
        if len(owners) != len(current_use_requirements):
            raise ContractError('current_use_view', '必要用途原所有者身份重复。')
        from data_agent.agent.publication.source_scope import project_filter_claim_subject
        for use, product in zip(current_use_views, use_claims):
            req = requirements_by_id.get(use['requirement_id'])
            owner = owners.get(use['requirement_id'], {})
            deliveries = [d for d in owner.get('necessary_deliveries', []) if d['id'] == use['delivery_id']]
            if (req is None or req['withdrawn'] or use['ref'] not in req['claim_ids']
                    or owner.get('lifecycle_status') != 'active' or len(deliveries) != 1
                    or deliveries[0]['kind'] != 'measurement'
                    or any(data_identities.get(n) != i for n, i in use['subject_data_identities'].items())
                    or project_filter_claim_subject(product, deliveries[0]['scope'], owner.get('source_data_identities', {})) != product):
                raise ContractError('current_use_view', '必要用途不属于该原请求的实际已核产品。')
    if hypotheses:
        _unique([{'id': h['hypothesis_id']} for h in hypotheses])
        if len(hypotheses) > 128:
            raise ContractError('hypothesis_size', '当前候选超过快照上限。')
        for part in hypotheses:
            text(part['text'], limit=4000)
            if part.get('kind') != 'hypothesis' or not set(refs(part['claim_refs'])).issubset({c['id'] for c in claims}):
                raise ContractError('hypothesis_binding', '候选必须引用同一快照的当前测量。')
            if part.get('source_artifact', {}).get('session_id') != session_id:
                raise ContractError('hypothesis_binding', '候选原件不属于当前会话。')
            validate_hypothesis_execution_context(part, claims, contexts)
        payload['hypotheses'] = list(hypotheses)
    if set(contexts) != {p['execution_context_ref'] for p in hypotheses if p.get('execution_context_ref') is not None}:
        raise ContractError('hypothesis_execution_context', '共享映射不能夹带无当前候选引用的其他执行。')
    encoded = encode(payload)
    if len(encoded.encode("utf-8")) > 2_000_000:
        raise ContractError("snapshot_size", "宿主快照超过大小上限。")
    # This is the single domain construction boundary. The representation
    # deliberately has no public encoded-bytes constructor.
    snapshot = object.__new__(HostSnapshot)
    object.__setattr__(snapshot, '_encoded', encoded)
    return snapshot


from copy import deepcopy
from data_agent.agent.publication.contracts import ContractError, encode

def _hypothesis_execution_context(context, hypothesis_set, measured):
    """Project existing execution provenance for the same semantic review.

    This grants no relation and changes no candidate or receipt. Only actual
    current candidate claim bases and their owned, visible original steps enter.
    """
    from data_agent.agent.publication.facts import load_execution_binding
    state = context.analysis_state
    before=encode(state.tool_receipts)
    owner = hypothesis_set.get('business_requirement_id')
    owned = {r['id'] for r in state.answer_requirements
             if r.get('lifecycle_status') == 'active'
             and r.get('business_requirement_id') == owner}
    # No actual measurements means no closed relation can be granted by the
    # existing audit_hypothesis_evidence guard; do not invent a plan for pending work.
    if not measured:
        return None
    # This is host execution metadata for already retained current claims,
    # not a model raw-read operation. Completed tasks intentionally make the
    # public dataset list empty in synthesis. The real business/source proof
    # still survives; it must not be replaced by that narrower raw-read view.
    owners = [r for r in state.answer_requirements if r.get('id') == owner
              and r.get('lifecycle_status') == 'active'
              and r.get('business_requirement_id') == owner]
    business = owners[0] if len(owners) == 1 else {}
    sources = business.get('source_data_identities', {})
    if not isinstance(sources, dict):sources = {}
    from data_agent.agent.request_requirements import business_input_current
    # Candidate aliases come only from actual retained claim bases and current
    # business inputs, never from all workspace names or model labels.
    needed = set(sources)
    for claim in measured:
        for basis in claim.get('basis_refs', []):
            needed.update(basis.get('data_identities', {}))
    source_names = set()
    if getattr(context.workspace_scope, 'phase', None) != 'error':
        for name in needed:
            identity = context.workspace._publication_data_identity(name)
            if (not identity or not business or not business_input_current(state,business,name,identity)
                    or not context.workspace._receipt_identity_matches(name,identity)
                    or not context.workspace._publication_persisted_identity_matches(name,identity)):
                continue
            source_names.add(name)
    if (not owner or not owned or hypothesis_set['dataset'] not in source_names
            or sources.get(hypothesis_set['dataset']) != hypothesis_set.get('source_data_identity')):
        raise ContractError('hypothesis_execution_context', '候选执行适用范围没有当前真实业务或可见来源。')
    receipts = {}
    for receipt in state.tool_receipts:
        rid = receipt.get('id')
        if rid in receipts:
            raise ContractError('hypothesis_execution_context', '执行回执身份重复。')
        receipts[rid] = receipt
    execution, claim_bases = {}, []
    for claim in measured:
        bindings = []
        for basis in claim.get('basis_refs', []):
            rid = basis['receipt_id']
            receipt = receipts.get(rid)
            if (receipt is None or basis.get('session_id') != context.session_id
                    or not owned.intersection(receipt.get('requirement_ids', []))
                    or not set(receipt.get('data_identities', {})).issubset(source_names)
                    or receipt.get('exploration_only')
                    or receipt.get('tool_name') != basis.get('tool_name')
                    or receipt.get('structured_result_sha256') != basis.get('result_sha256')
                    or receipt.get('data_identities') != basis.get('data_identities')):
                raise ContractError('hypothesis_execution_context', '测量原回执的业务、来源或结果身份不符。')
            if rid not in execution:
                load_execution_binding(context,receipt)
                execution[rid]=dict(receipt_id=rid,execution_binding_ref=deepcopy(receipt['execution_binding_ref']),
                    method=receipt['tool_name'],arguments=deepcopy(receipt['method_parameters']),
                    result_sha256=receipt['structured_result_sha256'],data_identities=deepcopy(receipt['data_identities']))
            bindings.append(dict(receipt_id=rid, result_path=deepcopy(basis['result_path'])))
        if not bindings:
            raise ContractError('hypothesis_execution_context', '候选测量没有原回执依据。')
        claim_bases.append(dict(claim_id=claim['id'], bases=bindings))
    if context.analysis_state is not state or encode(state.tool_receipts)!=before:
        raise ContractError('hypothesis_execution_context','投影期间实际回执所有者发生变化。')
    return dict(business_requirement_id=owner,source_data_identity=deepcopy(hypothesis_set['source_data_identity']),
                executions=list(execution.values()),claim_bases=claim_bases)


from contextlib import contextmanager
import logging
from time import monotonic
from typing import NamedTuple
from data_agent.config import get_config
from data_agent.session.history import CanonicalHistorySnapshot, load_canonical_history
from data_agent.session.public_messages import _expanded_public_history
from data_agent.agent.publication.contracts import ContractError, HostSnapshot, encode, digest, prior_delivery_records
from data_agent.agent.publication.renderer import accepted_render_rows
from data_agent.agent.publication.facts import load_receipt_result, resolve_artifact
from data_agent.agent.publication import accepted_answers
from data_agent.agent.publication.requirements import bind_requirements, project_requirements
from data_agent.agent.publication.presentation_scope import current_publication_requirement, presentation_applies
from data_agent.agent.request_requirements import target_datasets
from data_agent.agent.publication.facts import verify_publication_artifacts
from data_agent.agent.publication.source_archives import verify_publication_source_trust
from data_agent.agent.publication import products as product_owner
from data_agent.agent.publication.products import _product_identities, _product_maps, _product_subject, _restrict_catalogue
from data_agent.agent.publication import answer_source
from data_agent.agent.publication.answer_source import _answer_origins, _baseline_expected_views, _baseline_product_views, _completed_source_change_requests, _host_settlement_current, _review_context, _rewrite_candidates, _verify_carried_checks, source_lookups
from data_agent.agent.execution_authorization import _selected_rewrite_basis

class _PublicationRead(NamedTuple):
    projection: dict
    snapshot: HostSnapshot
    history: CanonicalHistorySnapshot
    gaps: list
    review_context: dict
    messages: list
    receipt_digests: dict
    rows: list
    read_sources: list
    source_catalog: dict
    read_paths: set
    rewrite_material: dict | None
    turn_receipt_ids: tuple
    receipt_ids: tuple
    admissions: dict
    default_owners: dict
    rewrite_products: dict | None
    native_checks: dict
    active_requirements: str
    archive_digests: tuple | None
    metadata_selection: dict | None
    history_coverage: dict
    execution_texts: list
    product_detail_paths: dict
    quantity_refs: tuple

@contextmanager
def _publication_phase(loop, phase, *, draft_digest='', inclusive=False):
    """Diagnostic wall-clock intervals, never a proof or execution ledger."""
    started = monotonic()
    try:
        yield
    finally:
        logging.getLogger(__name__).info('publication_review_timing %s', encode({
            'session_id': loop.session_id, 'turn_id': getattr(loop, '_publication_turn_id', ''),
            'draft_digest': draft_digest, 'phase': phase,
            'elapsed_ms': round((monotonic() - started) * 1000, 3), 'inclusive': inclusive}))

def current_request_uses_data(loop):
    from data_agent.agent.request_context import current_request_message
    latest = current_request_message(loop.session_id, loop.messages).get('request_id')
    current = set(loop.context.turn_requirement_ids)
    return any(r.get('request_root') and r['lifecycle_status'] == 'active'
               and (r['id'] in current or r['source_message_ref'] == latest)
               and (r.get('uses_data') or r.get('necessary_deliveries'))
               for r in loop.context.analysis_state.answer_requirements)


def _metadata_scope_for_request(loop, history, *, selection=None):
    """Qualify the current request's exact source before passing plain inputs down."""
    from data_agent.agent.request_context import current_request_root
    from data_agent.agent.execution_authorization import verified_rewrite_selection
    from .answer_source import _answer_origins, rewrite_original_targets
    state = loop.context.analysis_state
    root = current_request_root(state, history.messages)
    if root is None:
        return None
    selection = selection or _selected_rewrite_basis(loop, history, state.answer_requirements)
    kind = 'registered'
    if selection is None:
        allowed = verified_rewrite_selection(loop, root)
        if not allowed:
            return None
        ref = allowed['answer_ref']
        query = _answer_origins(loop)
        expanded = _expanded_public_history(history.messages, loop.session_id)
        headers = [header for header in query.headers(expanded, before_request=root['source_message_ref'])
                   if header[2]['answer_ref'] == ref]
        if len(headers) != 1:
            return None
        answer = query.open(headers[0], strict=True).answer
        active = {r['id'] for r in state.answer_requirements
                  if r.get('request_root') and r.get('lifecycle_status') == 'active'}
        roots = rewrite_original_targets(loop, history, [r['id'] for r in answer['source_snapshot']['requirements']
            if r['id'] in active and not r['withdrawn']])
        selection = ref, answer, roots
        kind = 'authorized'
    ref, answer, roots = selection
    return {'selection_kind':kind,'session_id':loop.session_id,'request_id':root['source_message_ref'],
            'answer_ref':deepcopy(ref),'root_ids':[r['id'] for r in roots],
            'data_identities':deepcopy(answer['source_snapshot']['data_identities']),
            'history_digest':history.sha256,'requirement_revision':state.requirement_revision}


def _same_metadata_scope(left, right):
    keys = ('session_id','request_id','answer_ref','root_ids','data_identities')
    return (left is None and right is None or left is not None and right is not None
            and all(left[key] == right[key] for key in keys))


def snapshot_for_turn(loop, *, _save=True, with_baselines=False, offer_rewrites=False,
                      verify_read_sources=(), previous_read=None, rewrite_source=None, issued_receipts=None,
                      excluded_artifacts=(),metadata_selection=None):
    from data_agent.agent.request_context import current_request_root

    state = loop.context.analysis_state
    if current_request_root(state, loop.messages) is None:
        raise ContractError('request_origin', '当前请求没有唯一规范原问。')
    if _save:
        loop._auto_save()
    history = load_canonical_history(loop.session_id)
    root = current_request_root(state, history.messages)
    if root is None:
        raise ContractError('request_origin', '当前请求没有唯一规范原问。')
    return _snapshot_for_request(loop, history, root, root['source_message_ref'],
        with_baselines=with_baselines, offer_rewrites=offer_rewrites, verify_read_sources=verify_read_sources,
        previous_read=previous_read, rewrite_source=rewrite_source, issued_receipts=issued_receipts,
        excluded_artifacts=excluded_artifacts,metadata_selection=metadata_selection)

def _snapshot_for_request(loop, history, root, last_request, *, with_baselines=False,
                          offer_rewrites=False, verify_read_sources=(), previous_read=None,
                          rewrite_source=None, issued_receipts=None, issued_products=None, excluded_artifacts=(),metadata_selection=None):
    from data_agent.agent.request_context import prior_request_context
    from data_agent.agent.request_requirements import load_confirmed_scope_requirements, request_business_owners, selected_business_owners
    from data_agent.agent.publication.source_scope import project_filter_claim_subject

    state = loop.context.analysis_state
    confirmation_records = _read_confirmation_records(loop)
    amendment_ownership = {}
    effective_requirements = load_confirmed_scope_requirements(state, history,
        confirmation_records=confirmation_records, amendment_ownership=amendment_ownership)
    current = set(loop.context.turn_requirement_ids)
    current.update(r['id'] for r in state.answer_requirements
                   if r.get('source_message_ref') == last_request
                   or r.get('retired_by', {}).get('source_message_ref') == last_request
                   or any(ref['source_message_ref'] == last_request for ref in r.get('continuation_refs', [])))
    owners = request_business_owners(state, root) if root else {}
    rewrite = bool(root and root.get('source_answer_id'))
    mode = ('result_followup' if rewrite else 'analysis' if current_request_uses_data(loop) or owners
            else 'consultation')
    from data_agent.agent.publication.answer_source import complete_reads, source_context

    archive_errors, archive_digests = [], []
    expanded = _expanded_public_history(history.messages, loop.session_id, errors=archive_errors,
                                        archive_digests=archive_digests)
    failure = {}
    lookups = source_lookups(loop, history, last_request, failure=failure, messages=expanded)
    complete = complete_reads(loop, last_request)
    read_paths = {(path, sha) for path, sha, _, _ in complete}
    from data_agent.agent.execution_authorization import verified_rewrite_selection
    rewrite_selection = verified_rewrite_selection(loop, root) if root else None
    if rewrite_selection:
        ref = rewrite_selection['answer_ref']
        read_paths.add((ref['path'], ref['sha256'].removeprefix('sha256:')))
    offered = {ref['answer_id']: ref for ref in state.accepted_answers}
    pinned = rewrite_source[:2] if rewrite_source is not None else None

    def read_original(ref):
        if pinned is not None and ref == pinned[0]:
            return pinned[1]
        return accepted_answers.read_answer(loop.session_id, ref)

    query = _answer_origins(loop, read_original, confirmations=confirmation_records)
    headers = {header[2]['answer_ref']['answer_id']: header
               for header in query.headers(expanded, before_request=last_request)}
    origins = {}

    def open_origin(aid):
        if aid not in origins:
            origins[aid] = query.open(headers[aid])
        return origins[aid]

    def read_relevant(ref):
        aid = ref['answer_id']
        if aid in headers and headers[aid][2]['answer_ref'] == ref and (origin := open_origin(aid)):
            return origin.answer
        return None

    selection = _selected_rewrite_basis(loop, history, effective_requirements, read_relevant)
    selected_metadata = _metadata_scope_for_request(loop, history,selection=selection)
    if metadata_selection is not None and not _same_metadata_scope(selected_metadata,metadata_selection):
        raise ContractError('stale_answer_baseline','明确传入的原答元数据范围与当前请求选择不一致。')
    metadata_selection = selected_metadata
    shared_rewrite_needs = set()
    exact_rewrite_origins = set()
    rewrite_origins_by_requirement = {}
    if selection:
        _, original, selected_roots = selection
        selected_ids = {req['id'] for req in selected_roots}
        businesses = selected_business_owners(state, selected_ids)
        for row in original['source_snapshot']['requirements']:
            if row['id'] not in selected_ids:
                continue
            allowed_origins = rewrite_origins_by_requirement.setdefault(row['id'], {original['answer_id']})
            # Older sealed answers can point to the exact original work. Open
            # the marked original as an identity locator, then qualify members.
            for anchor in prior_delivery_records(row):
                ref = anchor.get('answer_ref', {})
                header = headers.get(ref.get('answer_id'))
                if header and header[2]['answer_ref'] == ref and header[2]['reply_id'] == anchor['reply_id']:
                    exact_rewrite_origins.add(ref['answer_id'])
                    allowed_origins.add(ref['answer_id'])
        visible = {row['ref'] for row in accepted_render_rows(original, {'claim'}, visible=True)}
        claims = [c for c in original['source_snapshot']['claims']
                  if c['id'] in visible and c.get('target', {}).get('source_scope')]
        # A displayed fact can still fulfill a separately confirmed use of
        # that same proof. This adds no source selection or execution grant.
        shared_rewrite_needs = {req['id'] for req in effective_requirements
            if req.get('request_root') and req.get('lifecycle_status') == 'active'
            and req.get('business_requirement_id') in businesses
            and any(project_filter_claim_subject(claim, need['scope'], req.get('source_data_identities', {}))
                    for need in req.get('necessary_deliveries', ()) if need['kind'] == 'measurement'
                    for claim in claims)}
    from types import SimpleNamespace
    scoped = SimpleNamespace(
        answer_requirements=[r for r in effective_requirements
            if current_publication_requirement(r) and presentation_applies(r, last_request)
            and (r['id'] in current or r['id'] in shared_rewrite_needs or
                 r.get('lifecycle_status') == 'active' and r.get('business_requirement_id') in owners)],
        hypothesis_sets=deepcopy(state.hypothesis_sets), business_roots=state.answer_requirements,
        tool_receipts=state.tool_receipts,
    )
    answer_ids = {r['source_answer_id'] for r in scoped.answer_requirements if r.get('source_answer_id')}
    members = {r['source_message_ref'] for r in scoped.answer_requirements}
    history_members = ({r['source_message_ref'] for r in scoped.answer_requirements
                        if r['id'] in shared_rewrite_needs} if selection else members)

    prior_requests = prior_request_context(loop.session_id, history, last_request, expanded=expanded)
    for aid, (original, _, message, _) in headers.items():
        ref = message['answer_ref']
        if (aid in answer_ids or aid in exact_rewrite_origins or original['source_message_ref'] in history_members
                or (ref['path'], ref['sha256'].removeprefix('sha256:')) in read_paths):
            open_origin(aid)
    related = [origin.answer for origin in origins.values() if origin is not None]
    source_answers = {a['answer_id']: a for a in related if a['answer_id'] in answer_ids}

    inherited_origins = [origin for origin in origins.values()
                         if origin is not None and origin.request_id in members]

    receipt_requirements = [req for req in scoped.answer_requirements
        if not selection or req.get('source_message_ref') == last_request or req['id'] in shared_rewrite_needs]
    current_deliveries = {d['id'] for req in receipt_requirements for d in req.get('necessary_deliveries', [])}
    relevant = set(issued_receipts or ())
    if issued_receipts is None:
        relevant.update(loop.context.turn_receipt_ids)
        for answer in related:
            relevant.update(_snapshot_receipt_ids(answer['source_snapshot']))
        active_ids = {r['id'] for r in receipt_requirements if r.get('lifecycle_status') == 'active'}
        relevant.update(r['id'] for r in state.tool_receipts if active_ids.intersection(r.get('requirement_ids', []))
                        or current_deliveries.intersection(r.get('required_delivery_ids', [])))
    from data_agent.agent.publication.deliveries import catalogue, formal_product_owners, product_admissions, project_deliveries
    hypotheses = [ref for ref in state.hypothesis_sets if ref.get('business_requirement_id') in owners]
    if issued_products is None:
        issued_products = product_owner.collect_products(state, loop.session_id, receipt_ids=relevant,
            hypothesis_refs=hypotheses, _with_rows=True,
            previous_checks=previous_read.native_checks if previous_read else None,metadata_selection=metadata_selection)
    all_claims, all_artifacts, all_gaps, _, all_effects, collected_rows, native_checks = issued_products
    if excluded_artifacts:
        all_artifacts = [artifact for artifact in all_artifacts if artifact['id'] not in excluded_artifacts]
        collected_rows = _restrict_catalogue(collected_rows, all_claims, all_artifacts, all_effects)
    claims=[c for c in all_claims if all(p["receipt_id"] in relevant for p in c["basis_refs"])]
    canonical_products = _product_maps(all_claims, all_artifacts, all_effects)
    qualified = {}
    inherited_detail_paths = {}

    def qualify(ref):
        key = encode(ref)
        if key not in qualified:
            answer = read_relevant(ref)
            if answer is None:
                raise ContractError('stale_answer_baseline', '原接受答案当前不可读。')
            qualified[key] = _baseline_product_views(loop, ref, canonical_products=canonical_products, answer=answer,
                detail_paths=inherited_detail_paths)
        return qualified[key]

    selected_products = qualify(selection[0]) if selection else None
    # Select one actual subject view from the same proved claim. An original
    # parent window is chosen only by a real necessary delivery, never by a
    # model-selected alias or by dropping the target's range parameters.
    from data_agent.agent.request_requirements import business_delivery_proposals
    scopes = [(d['scope'], req.get('source_data_identities', {}), True)
              for req in scoped.answer_requirements for d in req.get('necessary_deliveries', [])
              if d['kind'] == 'measurement']
    scopes.extend((delivery['scope'], root.get('source_data_identities',{}), False)
        for delivery in business_delivery_proposals(root) if delivery['kind']=='measurement')
    subject_views = []
    for index, claim in enumerate(claims):
        proof = claim.get('target', {}).get('source_scope')
        if not proof:
            continue
        views = {}
        for scope, sources, parent_only in scopes:
            view = project_filter_claim_subject(claim, scope, sources)
            if view is not None and (not parent_only or view['target']['dataset'] == proof['source_dataset']):
                views.setdefault(encode(view), view)
        if len(views) > 1:
            raise ContractError('filter_scope_subject', '同一实际统计不能被绑定为冲突的原来源范围。')
        if views:
            claims[index] = next(iter(views.values()))
            if claims[index] != claim:
                subject_views.append(claims[index])
    artifacts=[a for a in all_artifacts if a.get("target",{}).get("receipt_id") in relevant]
    effects=[e for e in all_effects if e["receipt_id"] in relevant]
    gaps=[g for g in all_gaps if g.get("receipt_id") in relevant or g.get("hypothesis_id")]
    if not any(r.get("lifecycle_status") == "active" for r in scoped.answer_requirements):
        claims, artifacts, effects = [], [], []
    rows = _restrict_catalogue(collected_rows, claims, artifacts, effects)
    if subject_views:
        replacements = {row['id']: row for row in catalogue(subject_views, state=state)}
        rows = [replacements.get(row['id'], row) for row in rows]
    rows, delivery_projection = project_deliveries(scoped.answer_requirements, claims, artifacts,
        effects=effects, product_gaps=gaps, rows=rows, amendment_ownership=amendment_ownership,metadata_selection=metadata_selection)
    from data_agent.agent.publication.continuation_view import partial_delivery_refs, selected_prior_readback, readback_product_choices
    selected_readback = selected_prior_readback(root)
    bindings = bind_requirements(scoped, claims, artifacts, effects=effects, source_answers=source_answers,
        product_gaps=gaps,catalogue_projection=(rows,delivery_projection),request_id=last_request,
        metadata_selection=metadata_selection)
    source_status = {}
    identities = loop.context.workspace._publication_source_identities()
    for req in scoped.answer_requirements:
        if req.get("lifecycle_status") != "active":
            continue
        targets = target_datasets(req)
        changed = [name for name, identity in req.get("source_data_identities", {}).items()
                   if not isinstance(identity, dict) or identities.get(name) != identity
                   or not identity.get('version_id') or not identity.get('fingerprint')]
        missing = [name for name in targets if name not in identities]
        if failure and not missing and req['id'] == root['id']:
            missing = [name for name in failure.get('datasets', ()) if name not in identities]
        source_status[req['id']] = (targets, changed, missing)
        # A concrete execution failure takes precedence over source diagnostics.
        binding = bindings.setdefault(req['id'], {})
        if (binding.get('gap') or {}).get('status') == 'failed':
            continue
        if changed:
            binding['gap'] = {'status':'evidence_insufficient', 'reason':'原业务目标的来源版本已变化：'
                + ', '.join(changed) + '；保留其他同版独立交付，变化来源须显式换版。'}
        elif missing:
            binding['gap'] = {'status':'evidence_insufficient', 'reason':'当前会话没有数据集：'
                + ', '.join(missing) + '。'}
    if rewrite:
        owned = {cid for value in bindings.values() for key in ('claim_ids', 'context_claim_ids')
                 for cid in value.get(key, ())}
        claims = [claim for claim in claims if claim['id'] in owned]
    projected = project_requirements(scoped, history, bindings, verified_history=None if archive_errors else expanded)
    settlements = {}

    def settled(requirement, answer, trace):
        key = (answer['answer_id'], requirement['id'], trace['part_id'])
        if key not in settlements:
            settlements[key] = _host_settlement_current(requirement, answer, trace)
        return settlements[key]

    exact_answers = {root.get('source_answer_id')} if root else set()
    if selected_readback:
        exact_answers.add(selected_readback['answer_ref'])
    if rewrite_selection:
        exact_answers.add(rewrite_selection['answer_ref']['answer_id'])
    candidates, history_coverage = (_rewrite_candidates(loop.session_id, headers.values(), root['original_text'],
                                      {row['request_id'] for row in prior_requests}, exact_answers=exact_answers)
                                  if offer_rewrites and root else ({}, {}))
    reused = {rewrite_source[2]['answer_id']: rewrite_source[2]} if rewrite_source is not None else {}
    baselines = {b['answer_id']: b for b in answer_source.answer_baselines(loop, answers=related, settlement=settled, reused=reused)}

    completed_changes = _completed_source_change_requests(root, owners, scoped.answer_requirements,
                                                           projected, inherited_origins)
    if completed_changes:
        projected = [r for r in projected if r['id'] not in completed_changes]
        scoped.answer_requirements = [r for r in scoped.answer_requirements if r['id'] not in completed_changes]
        delivery_projection = {need: item for need, item in delivery_projection.items()
                               if item['requirement_id'] not in completed_changes}

    canonical={r['id']:r for r in scoped.answer_requirements}
    for req in projected:
        original=canonical[req['id']]
        aid = original.get('source_answer_id')
        if not aid:
            continue
        if aid not in baselines:
            req['gap'] = {'status':'evidence_insufficient', 'reason':'原接受答案正文、归属或来源版本不可核；不能以当前产品替代改写基线。'}
        elif req.get('answer_style'):
            baseline = baselines[aid]
            req['answer_baseline'] = {'answer_id': aid, 'answer_ref': headers[aid][2]['answer_ref'],
                'requirement_outcomes': baseline['requirement_outcomes'], 'obligation_origins': baseline['obligation_origins']}
    from data_agent.agent.publication.requirements import project_current_uses
    current_use_views = []
    for use in project_current_uses(scoped, bindings, delivery_projection):
        base = canonical_products['claim'].get(use['ref'])
        if base is None or not base.get('target', {}).get('source_scope'):
            continue
        product = project_filter_claim_subject(base, use['scope'], use['data_identities'])
        if product is None:
            raise ContractError('current_use_view', '实际已匹配必要用途无法重建同一原产品对象。')
        current_use_views.append({k: use[k] for k in ('requirement_id', 'delivery_id', 'kind', 'ref')})
        current_use_views[-1].update(subject=_product_subject(product), scope=deepcopy(product['scope']),
            subject_data_identities=deepcopy(product['target']['subject_data_identities']),
            view_sha256=digest(encode(product)))
    matched_products = _product_maps(claims, artifacts, effects)
    if selected_products is not None:
        # Display follows the exact selected AA. Necessary matching above keeps
        # its own real subject/current obligations instead of retargeting A.
        claims, artifacts, effects = (
            [selected_products[kind].get(p['id'], p) for p in products]
            + [p for ref, p in selected_products[kind].items() if ref not in matched_products[kind]]
            for kind, products in (('claim', claims), ('artifact', artifacts), ('effect', effects)))
    current_use_views.sort(key=lambda u: (u['requirement_id'], u['delivery_id'], u['kind'], u['ref']))
    deliveries_by_id = {d['id']:d for r in canonical.values() for d in r.get('necessary_deliveries', [])}
    for req in projected:
        original=canonical[req["id"]]
        req.setdefault("pending_deliveries", [])
        if original.get('request_root') and original.get('source_message_ref') == last_request:
            authorization = original.get('execution_authorization', {})
            if authorization.get('status') == 'rejected':
                from data_agent.agent.execution_authorization import rejected_publication_boundary
                req['execution_boundary'] = rejected_publication_boundary(loop)
        targets, changed, missing = source_status.get(original['id'], ([], [], []))
        if (req.get("gap") or {}).get("status")=="failed":req["gap_context"]={"code":"execution_failed","datasets":targets}
        elif original.get("source_binding",{}).get("status")=="pending":req["gap_context"]={"code":"source_replacement_pending","datasets":targets}
        elif changed:req["gap_context"]={"code":"source_version_changed","datasets":changed}
        elif missing:
            req['gap_context'] = {'code': 'dataset_missing', 'datasets': missing}
            if failure and req['id'] == root['id'] and missing == failure.get('datasets') and failure.get('next_step'):
                req['gap_context']['next_step'] = failure['next_step']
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
        necessary = [*original.get('necessary_deliveries', []),
                     *(deliveries_by_id[need] for need in original.get('necessary_delivery_refs', [])
                       if need in deliveries_by_id)]
        for d in necessary:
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
                    and gap.get("business_requirement_id")==req.get("business_requirement_id",req["id"])
                    and item["dataset"] in d["scope"].get("datasets",[])
                    and (not d["scope"].get("hypothesis_ids") or item["hypothesis_id"] in d["scope"]["hypothesis_ids"]))
                if (unit or hypothesis) and item not in req["verified_limits"]:req["verified_limits"].append(deepcopy(item))
    # Only final retained, currently authorized host claims can enter the
    # candidate's execution projection. Technical source-trust filtering has
    # completed; numerical products remain independently unchanged.
    hypothesis_parts = [deepcopy(g['semantic_part']) for g in gaps if g.get('semantic_part')
        and any(r.get('business_requirement_id', r['id']) == g.get('business_requirement_id')
                for r in scoped.answer_requirements if r.get('lifecycle_status') == 'active')]
    from data_agent.agent.context import get_current_context
    from data_agent.agent.hypotheses import candidate_evidence_snapshot
    host_claims = {claim['id']: claim for claim in claims}
    execution_receipts=encode(state.tool_receipts) if hypothesis_parts else None
    execution_contexts, context_refs = {}, {}
    for part in hypothesis_parts:
        part['claim_refs'] = [cid for cid in part['claim_refs'] if cid in host_claims]
        execution = None
        if part['claim_refs']:
            context = get_current_context()
            if context is None or context.session_id != loop.session_id or context.analysis_state is not state:
                raise ContractError('hypothesis_execution_context', '冻结前没有同一真实执行所有者。')
            candidate = part
            execution = _hypothesis_execution_context(context, candidate,
                [host_claims[cid] for cid in part['claim_refs']])
            if execution is not None:
                key = encode(execution)
                if key not in context_refs:
                    reference = 'execution_context_' + str(len(context_refs))
                    context_refs[key] = reference
                    execution_contexts[reference] = execution
                part['execution_context_ref'] = context_refs[key]
        if execution is not None and encode(state.tool_receipts) != execution_receipts:
            raise ContractError('hypothesis_execution_context', '冻结前实际执行回执已变化。')
        part['evidence_snapshot'] = candidate_evidence_snapshot(state, part, execution_contexts=execution_contexts)
        if part['claim_refs']:
            if execution is None:
                # Preserve the candidate, evidence records and historical facts,
                # but offer no current measurement binding for a closed relation.
                # The existing audit_hypothesis_evidence guard still owns refusal.
                part['claim_refs'] = []
            elif part['evidence_snapshot'][-1].get('execution_scope', {}).get('state') != 'current':
                raise ContractError('hypothesis_execution_context', '冻结前原执行适用性未核。')
    if execution_contexts and encode(state.tool_receipts) != execution_receipts:
        raise ContractError('hypothesis_execution_context', '冻结前实际执行回执已变化。')
    delivery_baselines = [dict(baseline, answer_ref=headers[aid][2]['answer_ref'],
                               reply_id=headers[aid][2]['reply_id']) for aid, baseline in baselines.items()]
    prior_deliveries = {} if selected_readback else partial_delivery_refs(
        {'requirements': projected, 'claims': claims,
        'artifacts': artifacts, 'effects': effects, 'hypotheses': hypothesis_parts}, last_request,
        delivery_baselines,
        rule_context=getattr(loop,'_effective_rule_context',{}),
        rewrite_origins=rewrite_origins_by_requirement)
    readback_unavailable = []
    if selected_readback:
        choices, provenance, readback_unavailable = readback_product_choices(
            loop, root, baselines, headers, canonical_products, read_relevant, detail_paths=inherited_detail_paths)
        projected = [req for req in projected if req['source_turn'] == last_request]
        current_ids = {req['id'] for req in projected}
        default = set(selected_readback['product_refs'])
        anchor_members = {ref for record in provenance if record['answer_id'] == selected_readback['answer_ref']
                          for refs in record['products'].values() for ref in refs}
        claims, artifacts, effects = (list(choices[kind].values()) for kind in ('claim', 'artifact', 'effect'))
        for req in projected:
            for kind in choices:
                req[kind + '_ids'] = [ref for ref in choices[kind] if ref in default] if req['id'] == root['id'] else []
                req['product_' + kind + '_ids'] = list(choices[kind]) if req['id'] == root['id'] else []
            if req['id'] == root['id']:
                req['context_claim_ids'] = list(choices['claim'])
                req['direct_product_refs'] = sorted(default & set().union(*(set(rows) for rows in choices.values())))
                req['display_product_refs'] = [ref for products in choices.values() for ref in products]
                if not default <= anchor_members and req['gap'] is None:
                    req['gap'] = {'status': 'evidence_insufficient', 'reason': '所选原答的具名正式成员不完整、已失效或未发表。'}
        prior_deliveries = {root['id']: provenance} if provenance else {}
        current_use_views = [row for row in current_use_views if row['requirement_id'] in current_ids
                             and row['ref'] in choices['claim']]
        delivery_projection = {need: row for need, row in delivery_projection.items()
                               if row['requirement_id'] in current_ids}
        rows = catalogue(claims, artifacts, effects, state=state)
    for req in projected:
        if req['id'] in prior_deliveries:
            req['prior_deliveries'] = prior_deliveries[req['id']]
    # Explicit old-answer reads provide expression context, never new business
    # products, required scope or a completion vote.
    read_sources, source_claims, source_catalog, read_paths, rewrite_material = source_context(
        loop, complete, canonical_products['claim'], read_relevant, rewrite=rewrite_selection,
        baseline_views=(_baseline_expected_views, _baseline_product_views),metadata_selection=metadata_selection,
        detail_paths=inherited_detail_paths)
    if any(row not in read_sources for row in verify_read_sources):
        raise ContractError('stale_answer_baseline', '准确原答的完整读取或原数量已经变化。')
    for row in verify_read_sources:
        qualify(row['answer_ref'])
    known_claims = {c['id']: c for c in claims}
    if rewrite_material is not None and selection is None:
        # In the authoring frame, the exact selected subject owns these
        # quantities. The same receipt may have a different native subject.
        known_claims.update(source_claims)
        claims = list(known_claims.values())
    if any(known_claims[cid] != source_claims[cid] for cid in known_claims.keys() & source_claims.keys()):
        raise ContractError('answer_source_conflict', '当前与原答数量视图冲突。')
    claims.extend(claim for cid, claim in source_claims.items() if cid not in known_claims)
    source_fact_ids = {row['claim_id'] for row in source_catalog.values() if row.get('claim_id')}
    for req in projected:
        if req.get('request_root') and req['source_turn'] == last_request and source_claims:
            # An accepted parameter quote keeps its private product identity
            # for revalidation; it never offers the product's unselected values
            # as new measurement context merely because the text was read.
            req['context_claim_ids'] = list(dict.fromkeys(req.get('context_claim_ids', req['claim_ids'])
                                                        + [cid for cid in source_claims if cid in source_fact_ids]))
    available = _product_maps(claims, artifacts, effects)
    if selected_products is not None or source_claims:
        unchanged = {ref for kind, products in available.items() for ref, product in products.items()
                     if matched_products[kind].get(ref) == product
                     and (kind != 'claim' or product.get('target', {}).get('tool') != 'curve_fitting')}
        rows = catalogue(claims, artifacts, effects, state=state, reuse=rows, unchanged=unchanged)
    from data_agent.agent.execution_authorization import publication_output_scope
    from .presentation_scope import disclosure_exclusions
    output_scope, current_disclosure = publication_output_scope(loop, with_review_context=True)
    if output_scope is not None:
        excluded = disclosure_exclusions(*output_scope, rows, claims, artifacts, effects)
        if excluded:
            for req in projected: req['disclosure_excluded_refs'] = sorted(excluded)
    confirmations = current_confirmation_refs(loop, records=confirmation_records, current_request=True,
                                              requirements=projected)
    snapshot=freeze_host_snapshot(session_id=loop.session_id,turn_id=getattr(loop,"_publication_turn_id","turn"),
        history_revision=history.revision,requirement_revision=state.requirement_revision,mode=mode,
        requirements=projected, claims=claims, artifacts=artifacts, effects=effects,
        data_identities=_product_identities(claims, artifacts, effects),
        uses_result_context=mode=="result_followup",confirmation_refs=confirmations,
        current_use_views=current_use_views, current_use_requirements=scoped.answer_requirements,
        hypotheses=hypothesis_parts, hypothesis_execution_contexts=execution_contexts)
    receipt_ids = _snapshot_receipt_ids({'claims': claims, 'artifacts': artifacts, 'effects': effects})
    receipt_ids.update(g['receipt_id'] for g in gaps if g.get('receipt_id') in native_checks)
    receipt_digests = {r['id']: digest(encode(r)) for r in state.tool_receipts if r.get('id') in receipt_ids}
    admissions = product_admissions(projected, available)
    # Default actual primary products when the model supplies no product
    # selection. These are presentation choices, never new original duties.
    from .deliveries import matches
    from data_agent.agent.operation_contracts import DATASET_OPERATIONS, PROGRAM_OPERATIONS
    business_effects={'withdraw_current_analysis','replace_current_analysis_source'}
    primary_rows = {}
    for row in rows:
        if len(row['receipt_ids'])==1:
            primary_rows.setdefault(row['receipt_ids'][0],[]).append(row)
    for req in projected:
        if (not req.get('request_root') or (req['source_turn']!=root['source_message_ref']
                and req['id']!=root.get('business_requirement_id'))
                or req.get('required_delivery_contracts') or req.get('necessary_scope')
                or req.get('required_delivery_refs')):
            continue
        original = next(r for r in scoped.answer_requirements if r['id']==req['id'])
        expected = req.get('business_context',{}).get('source_data_identities',
            original.get('source_data_identities',{}))
        authored=[delivery for origin in req.get('obligation_origins',())
            if (delivery:=origin.get('proposed_delivery'))]
        for receipt in state.tool_receipts:
            if receipt.get('request_requirement_id')!=root['id']:
                continue
            # Native product collection above has verified these same dispatch
            # and result identities. Legal derived inputs belong to the real
            # calculation too; original named-source limits still take priority.
            actual_sources={**receipt.get('input_data_identities',{}),
                **receipt.get('data_identities',{}),**expected}
            if (not receipt.get('execution_deliveries') and receipt['tool_name']=='describe_dataset'
                    and receipt['method_parameters'].get('sum_columns') is None):
                # A real full profile has no mandatory output declaration.
                # Preserve its proved original products without registration or
                # a second model selection. Existing narrow originals still bind.
                name=receipt['method_parameters']['name']
                direct=set(req.get('direct_product_refs',()))
                for row in primary_rows.get(receipt['id'],()):
                    if row['data_identities']!={name:actual_sources.get(name)}:continue
                    if authored and not any(matches(d,row,expected,explicit=True) for d in authored):continue
                    for ref in row.get('claim_ids',()):
                        if direct and ref not in direct:continue
                        roles=admissions.get(('claim',ref),{}).get(req['id'],set())
                        if {'candidate','selected','declared'}<=roles:
                            roles.add('default')
            for declaration in receipt.get('execution_deliveries',()):
                action=declaration['scope'].get('operation',{}).get('action')
                from data_agent.agent.delivery_contracts import is_catalog_scope,is_file_scope
                metadata=is_catalog_scope(declaration['scope']) or is_file_scope(declaration['scope'])
                if ((not declaration['scope'].get('datasets') and not metadata and action not in PROGRAM_OPERATIONS|business_effects)
                        or declaration['kind']=='operation' and action not in DATASET_OPERATIONS|PROGRAM_OPERATIONS|business_effects):
                    continue
                for row in primary_rows.get(receipt['id'],()):
                    if not matches(declaration,row,actual_sources,explicit=True):
                        continue
                    if (authored and (receipt['tool_name']=='preview_data' or all(
                            delivery['kind'] not in {'knowledge','interpretation','limitation','conditional_action'}
                            for delivery in authored))
                            and not any(matches(delivery,row,expected,explicit=True) for delivery in authored)):
                        continue
                    for kind in ('claim','artifact','effect'):
                        for ref in row.get(kind+'_ids',()):
                            roles=admissions.get((kind,ref),{}).get(req['id'],set())
                            if {'candidate','selected','declared'}<=roles and 'default' not in roles:
                                roles.add('default')
    if not _same_metadata_scope(metadata_selection,_metadata_scope_for_request(loop,load_canonical_history(loop.session_id))):
        raise ContractError('stale_answer_baseline','构造期间原答元数据选择已变化。')
    from .facts import execution_parameter_texts, deferred_report_titles
    from .presentation_scope import product_detail_paths, quantity_reference_ids
    execution_texts = execution_parameter_texts(loop.context, snapshot.as_dict())
    detail_paths = product_detail_paths(output_scope, claims, effects)
    quantity_refs = quantity_reference_ids(output_scope, claims, rows)
    for ref,paths in inherited_detail_paths.items():
        if ref in detail_paths:
            detail_paths[ref] = [path for path in detail_paths[ref] if path in paths]
    loop._publication_runtime = _PublicationRead(
        delivery_projection, snapshot, history, gaps,
        dict(_review_context(root, headers, prior_requests, read_relevant, read_sources,
             readback_origins=prior_deliveries.get(root['id'], ()) if selected_readback else ()),
             current_disclosure=current_disclosure,
             deferred_report_titles=deferred_report_titles(loop.context,root['id']),
             **({'history_coverage': history_coverage} if history_coverage else {}),
             **({'readback_unavailable_members': readback_unavailable} if readback_unavailable else {})), expanded,
        receipt_digests, rows, read_sources, source_catalog, read_paths, rewrite_material,
        tuple(loop.context.turn_receipt_ids), tuple(r['id'] for r in state.tool_receipts),
        admissions, formal_product_owners(admissions), selected_products, native_checks,
        encode([req for req in state.answer_requirements if req.get('lifecycle_status') == 'active']),
        None if archive_errors else tuple(archive_digests),metadata_selection,history_coverage,execution_texts,detail_paths,quantity_refs)
    return (snapshot, [baselines.get(aid) or candidates[aid] for aid in offered
                       if aid in baselines or aid in candidates]) if with_baselines else snapshot

def _publication_root(loop, host):
    from data_agent.agent.request_context import current_request_root
    root = current_request_root(loop.context.analysis_state, loop.messages)
    if root and any(req.get('request_root') and not req['withdrawn']
                    and req['id'] == root['id'] and req['source_turn'] == root['source_message_ref']
                    for req in host['requirements']):
        return root
    return None

def recheck_publication(loop, read, history, *, expanded=None, retain_gaps=False):
    """Return the frozen normal view when its originals can still prove it."""
    host = read.snapshot.as_dict()
    state = loop.context.analysis_state
    if host['turn_id'] != loop._publication_turn_id:
        raise ContractError('publication_origin', '当前轮次已变化。')
    if (tuple(r['id'] for r in state.tool_receipts) != read.receipt_ids
            or tuple(loop.context.turn_receipt_ids) != read.turn_receipt_ids
            or not retain_gaps and any(g.get('receipt_id') and g['receipt_id'] not in read.native_checks for g in read.gaps)):
        return None
    _verify_publication_state(loop, host, read)
    if expanded is None:
        expanded = _expanded_public_history(history.messages, loop.session_id, strict=True)
    _verify_publication_origins(loop, host, expanded, read.read_sources)
    if read.read_sources:
        from data_agent.agent.publication.answer_source import complete_reads
        from data_agent.agent.execution_authorization import verified_rewrite_selection
        root = _publication_root(loop, host)
        if root is None:
            raise ContractError('request_origin', '准确原答没有当前规范请求。')
        chosen, pages = [], []
        for row in read.read_sources:
            (chosen if row.get('authorization') == 'rewrite_selection' else pages).append(row)
        if chosen:
            selected = verified_rewrite_selection(loop, root) or {}
            if any(any(selected.get(k) != row[k] for k in ('answer_ref', 'scope', 'audience')) for row in chosen):
                raise ContractError('stale_answer_baseline', '准确原答的改写许可或范围已经变化。')
        if pages:
            complete = complete_reads(loop, root['source_message_ref'])
            for row in pages:
                ref = row['answer_ref']
                key = (ref['path'], ref['sha256'].removeprefix('sha256:'), row['scope'],
                       '' if row['scope'] == 'raw' else row['view_sha256'])
                if key not in complete:
                    raise ContractError('stale_answer_baseline', '准确原答的完整读取或原数量已经变化。')
    _verify_publication_products(loop, host, read)
    return read.snapshot

def _verify_publication_state(loop, host, read):
    state = loop.context.analysis_state
    if (state.requirement_revision != host['requirement_revision']
            or read.active_requirements != encode([req for req in state.answer_requirements
                                                   if req.get('lifecycle_status') == 'active'])):
        raise ContractError('publication_revision', '终局生成后原需求内容已变化。')
    from data_agent.agent.execution_authorization import publication_output_scope
    _, current_disclosure = publication_output_scope(loop, with_review_context=True)
    if current_disclosure != read.review_context.get('current_disclosure'):
        raise ContractError('publication_disclosure', '终局生成后原C14披露范围或来源映射已变化。')
    from .facts import deferred_report_titles
    root=_publication_root(loop,host)
    if (deferred_report_titles(loop.context,root['id']) if root else [])!=read.review_context.get('deferred_report_titles',[]):
        raise ContractError('publication_report_title','终局生成后原报告标题或导出原件已变化。')
    if current_confirmation_refs(loop, current_request=True,
                                 requirements=host['requirements']) != host['confirmation_refs']:
        raise ContractError('publication_confirmation', '终局生成后确认身份已变化。')

def _verify_publication_origins(loop, host, messages, read_sources):
    from data_agent.agent.hypotheses import candidate_evidence_snapshot

    state = loop.context.analysis_state
    references = {row['answer_id']: row['answer_ref'] for row in read_sources}
    replies = {}
    prior_checks = {}
    for req in host['requirements']:
        if ref := req.get('answer_baseline', {}).get('answer_ref'):
            if references.get(ref['answer_id']) not in (None, ref):
                raise ContractError('publication_origin', '终局的原接受答案身份冲突。')
            references[ref['answer_id']] = ref
        for prior in prior_delivery_records(req):
            aid = prior['answer_id']
            ref = prior.get('answer_ref')
            if prior.get('obligation_checks'):
                prior_checks.setdefault(aid, []).append((prior.get('origin_requirement_id', req['id']), prior))
            if ref:
                if references.get(aid) not in (None, ref) or replies.get(aid) not in (None, prior['reply_id']):
                    raise ContractError('publication_origin', '已交付成员引用了冲突的原答。')
                references[aid], replies[aid] = ref, prior['reply_id']
            else:
                references.setdefault(aid, None)
    if references:
        query = _answer_origins(loop)
        root = _publication_root(loop, host)
        before = root['source_message_ref'] if root else None
        for header in query.headers(messages, before_request=before):
            ref = header[2]['answer_ref']
            aid = ref['answer_id']
            if (aid in references and references[aid] in (None, ref)
                    and replies.get(aid, header[2]['reply_id']) == header[2]['reply_id']):
                origin = query.open(header, strict=True)
                for requirement_id, prior in prior_checks.get(aid, ()):
                    _verify_carried_checks(origin.answer, requirement_id, prior)
                del references[aid]
        if references:
            raise ContractError('publication_origin', '终局生成后原接受答案登记或规范回复已变化。')

    for part in host.get('hypotheses', []):
        source = part['source_artifact']
        refs = [ref for ref in state.hypothesis_sets if ref.get('id') == source['id'] and ref.get('sha256') == source['sha256']]
        if len(refs) != 1 or candidate_evidence_snapshot(state, part,
                execution_contexts=host.get('hypothesis_execution_contexts', {})) != part.get('evidence_snapshot'):
            raise ContractError('publication_hypothesis', '终局生成后假设原件或当前证据已变化。')
        resolve_artifact(session_id=loop.session_id, artifact_id=source['id'], path=source['path'],
                         kind=source['type'], description=source['description'], expected_sha256=source['sha256'])

class _PublicationArtifactsChanged(ContractError):
    def __init__(self, invalid):
        super().__init__('publication_artifact', '提交前部分产物失效。')
        self.invalid = invalid

def _verify_publication_products(loop, host, read):
    if not _same_metadata_scope(read.metadata_selection,_metadata_scope_for_request(loop,load_canonical_history(loop.session_id))):
        raise ContractError('stale_answer_baseline','提交前原答元数据选择已变化。')
    from data_agent.agent.publication.source_archives import load_filter_historical_basis
    from data_agent.agent.operation_effects import _operation_effect
    from data_agent.agent.publication.products import verify_product_receipts

    state = loop.context.analysis_state
    claims = accepted_answers._snapshot_current_claims(host)
    from data_agent.agent.publication import facts as source_facts
    historical = source_facts._filter_historical_producer_receipts(claims)
    accepted_answers._verify_answer_sources(loop, host, claims=claims)
    current_receipts = _snapshot_receipt_ids(dict(host, claims=()))
    historical = {rid: claim for rid, claim in historical.items() if rid not in current_receipts}
    originals = {}

    def original(rid, *, operation=False):
        if rid not in originals:
            originals[rid] = (load_filter_historical_basis(historical[rid], rid) if rid in historical
                              else load_receipt_result(session_id=loop.session_id, receipt_id=rid, operation=operation))
        return originals[rid]

    for claim in host['claims']:
        for proof in claim['basis_refs']:
            _, receipt, _, binding = original(proof['receipt_id'])
            if receipt['tool_name'] != proof['tool_name'] or any(binding.get(key) != proof.get(key) for key in (
                    'result_sha256', 'data_identities', 'catalog_binding', 'file_binding', 'skills_binding')):
                raise ContractError('publication_receipt', '终局生成后原结果已变化。')
        if source := claim.get('derivation', {}).get('source_artifact'):
            if sum(r.get('id') == source['id'] and r.get('sha256') == source['sha256']
                   for r in state.hypothesis_sets) != 1:
                raise ContractError('publication_hypothesis', '终局生成后注册假设来源已变化。')
            resolve_artifact(session_id=loop.session_id, artifact_id=source['id'], path=source['path'],
                             kind=source['type'], description=source['description'], expected_sha256=source['sha256'])
    for effect in host.get('effects', []):
        if _operation_effect(*original(effect['receipt_id'], operation=True)) != effect:
            raise ContractError('publication_effect', '终局生成后操作对象、参数或权限已变化。')
    verify_product_receipts(loop.context, read, originals=originals, historical=historical)
    invalid = {}
    verify_publication_artifacts(loop.session_id, host['artifacts'], receipt_original=original,
        producer_products={rid: read.native_checks[rid].claims for rid in read.receipt_digests
                           if rid in read.native_checks and rid not in historical}, invalid=invalid)
    verify_publication_source_trust(state, read.rows,metadata_selection=read.metadata_selection)
    if not _same_metadata_scope(read.metadata_selection,_metadata_scope_for_request(loop,load_canonical_history(loop.session_id))):
        raise ContractError('stale_answer_baseline','来源复核期间原答元数据选择已变化。')
    if invalid:
        raise _PublicationArtifactsChanged(invalid)

def _read_confirmation_records(loop):
    from data_agent.agent.confirmation.store import ConfirmationStore
    return ConfirmationStore(get_config().sessions_resolved, loop.session_id).read_only()

def current_confirmation_refs(loop, *, records=None, current_request=False, requirements=()):
    from data_agent.agent.confirmation.models import confirmation_reference
    from data_agent.agent.request_requirements import confirmation_ids_for_request
    loaded = _read_confirmation_records(loop) if records is None else records
    if loaded.integrity_status!="ok": return []
    eligible = confirmation_ids_for_request(loop.context.analysis_state, loop.messages,
                                            loaded.records) if current_request else None
    amendment_refs = {(change['confirmation_id'], change['response_id'])
                      for requirement in requirements
                      for change in requirement.get('business_context', {}).get('scope_amendments', ())}
    return [ref for r in loaded.records.values() if (eligible is None or r.confirmation_id in eligible
            or (r.confirmation_id, r.response_id) in amendment_refs and r.response == 'confirm_amendment')
            and (ref := confirmation_reference(r)) is not None]

from data_agent.agent.publication.facts import _snapshot_receipt_ids
