"""One production review of authored segments, with host-owned result proofs.

Each authored segment carries only its assigned evidence and unresolved duties.
The return contains one verdict per segment. The host settles original duties.
"""
from copy import deepcopy
import json
import re

from data_agent.agent.publication.contracts import ContractError, encode, fields, METHOD_SCOPE_GUIDANCE


INSTRUCTIONS = (
    '审核新增开放文字、命题关系与剩余原问义务。宿主证明事实并固定实际产品。'
    '按 response_contract 返回一个 JSON 对象，每个 decision_slots 键恰有一次裁决，字段限该槽 return_contract。'
    'fix只纠正本段的关系、证据强度或必要条件。用 fixed_text 与本段原数量标记，保正确分析、顺序和语气。'
    '超出本段证据给 gap；可选坏段不参与原问结算。重复产品已交付的限制时保留该段独有分析。'
    'request 只核实际保留正文、固定产品和 uncovered_request_spans。缺必要结果、方法、操作或条件时具名给 gap。'
    'purpose=business_obligation 的request仅核所提业务含义是否属于原问；符合给accept，额外或错误提议给gap。'
    '该裁决不证明结果已计算或操作已执行；完整原问另按实际保留交付核覆盖，拒绝额外提议不扩大原问分母。'
    'conditional_action含下一步分析和条件性业务行动。分析建议核依据/缺口、价值、字段/窗口、方法、能区分的解释及就绪性；业务行动核对象、未来窗、完整触发AND、动作、验证和停止。推荐不等于已执行，不授执行权。'
    '保完整 AND、否定、触发、停止及展示限制。未知尺度保持原值，拟合情景保持未验证，行动阈值须有原规则。'
    + METHOD_SCOPE_GUIDANCE +
    'rendered_candidate 是实际拟发布全文，segments 定位本轮文字。historical_delivery 仅按当前有效正式成员与本轮补交共同结算，保旧缺口。'
    'unselected_evidence 仅作反证或解释依据；prior_context 仅供消歧。区分未交付和未计算，旧审核结论不证明当前语义。'
    '合法叶值仍须核整句关系及产品依赖。通用知识可表达已有数字，数据或混合义务须有实际依据。'
    '仅当保留的段落可独立成立，只依赖本段 sources、原问和已列规则时，可返回 segment_sources_only:true。'
    '若这段还依赖其他产品、历史材料、缺口或全文结构，省略此字段。'
    'hypothesis 核关系和限制。kind=hypothesis 的原义务由本次正式关系及当前测量交付；候选本身不是事实。'
    '原问要求证明时，仅有据的supported/refuted可完成；原问允许未决或争议时，可交付unresolved/contested及证据，不能宣称命题成立。'
    'hypothesis的accept还须符合原问允许的证明强度：要求证明而关系未决时给gap，不能借其他未完工作掩盖该缺口。'
    '允许未决的原问可accept准确的未决片段；完整原问另按全部实际交付裁覆盖。无审核或无当前测量不能完成该义务。'
    'constraint核既定完整答复约束。purpose=chart_presentation时，结合chart_artifact的准确对象／参数及chart_presentation的真实系列、样式、尺度、原值、基准和audits核标题、轴、图内annotations／hover及图注含义；文字不得把未知写成0、换方法或范围、隐去必要限制、把探索／未核升级为已验证。已核数值和实际参数由宿主提供，不由文字重证或改写；'
    'purpose=product_presentation只核presentation_position准确属主／原事实位置的表头、scope、方法、限制或状态文字；'
    '其中readonly且role=execution_data是宿主绑定原回执与内容摘要的实际执行数据；核真实key、嵌套文字及值的披露，只回accept或gap，不抄写、改值或新增输出。'
    '其数字仅是原程序实际输出或输入元信息，不因此成为业务量、单位、专业方法证明或执行授权。'
    '保原字段名、用户标签、路径、ID、分母及未验证性质，不借文字选择产品、改变事实或状态。拒绝后宿主保机械成立的事实和固定必要限制，未经核准的开放默认原文不得回退显示；'
    '同一slot分原文单元审核时，须结合该位置原完整含义，不能漏条件或停止条件。'
    'purpose=source_scale_declaration时，核所引原文是否对实际dataset/column明确声明对应scale；引用、假设、否定、别列或仅呈现参数不能代源尺度声明。'
    '声明仅授权按原文说明呈现，原值和源单位未独立核定的性质保持，不能替代真实卡回复。'
    '标题不证明或改变尺度，首日=100等真实声明与实际raw/normalize矛盾应给gap，第一季度100元等普通金额标题不能因此拒绝。输入不授予权威。'
)


def _retained_bindings(request, part):
    return {f'b{i}': row for i, row in enumerate(scoped_literal_evidence(request, part)[0])}


def output_reserve(view, client):
    """Size the return in local model tokens, separately from wire bytes.

    Reuse the existing counter and its explicit conservative fallback. Never
    download an asset or enlarge the original physical output budget.
    """
    from data_agent.config import get_config
    from data_agent.llm.request_policy import RequestCapacityError, count_request_tokens
    cfg = get_config()
    physical = min(client.max_tokens or 65536, 65536)
    sample = {'command':'submit_review','decisions':{slot:{
        'disposition':'fix' if part['kind']=='text' else 'accept','reason':'原问与当前段核对依据。',
        **({'fixed_text':part['text']+' 仅限当前证据。'} if part['kind']=='text' else {}),
        **({'relation':'unresolved','limitations':part.get('limitations',[])} if part['kind']=='hypothesis' else {})}
        for slot,part in view['parts'].items()}}
    budget_cfg = getattr(client,'_budget_config',cfg)
    estimate = count_request_tokens(client.model_id,[{'role':'assistant','content':encode(sample)}],
        tokenizer_path=getattr(budget_cfg,'model_tokenizer',None))
    needed = estimate['tokens'] + min(5000, physical//2)
    if needed > physical:
        reason = ('本次返回缺少可核本地分词容量，保守上界超出现有物理输出额度。'
                  if estimate['method']=='utf8_conservative_estimate' else
                  '本次完整合法返回预留超出现有物理输出额度；开放内容未审核。')
        raise RequestCapacityError('publication_review_output_capacity',reason)
    return max(min(cfg.publication_review_max_tokens, physical), needed)


def fix_scope(view, response):
    """Observe actual replacement scope without inventing a quality threshold."""
    from difflib import SequenceMatcher
    from data_agent.agent.publication.contracts import strict_loads
    from data_agent.agent.publication.review_contract import MAX_AUDIT_BYTES
    rows=[]
    try:
        raw=strict_loads(response.text,max_bytes=MAX_AUDIT_BYTES)
        for slot,decision in raw.get('decisions',{}).items():
            part=view['parts'].get(slot,{})
            if part.get('kind')!='text' or decision.get('disposition')!='fix':continue
            before=part['text']; after=decision.get('fixed_text')
            if not isinstance(after,str):continue
            for key,value in part.get('retained_bindings',{}).items():after=after.replace('{{'+key+'}}',value)
            changes=[op for op in SequenceMatcher(None,before,after).get_opcodes() if op[0]!='equal']
            rows.append({'slot':slot,'before_chars':len(before),'after_chars':len(after),
                'removed_chars':sum(b-a for _,a,b,_,_ in changes),
                'inserted_chars':sum(b-a for _,_,_,a,b in changes)})
    except (ValueError,TypeError,AttributeError):
        return {'status':'invalid_return','text_parts':sum(p['kind']=='text' for p in view['parts'].values()),'fix_parts':None}
    denominator=sum(len(p['text']) for p in view['parts'].values() if p['kind']=='text')
    return {'status':'observed','text_parts':sum(p['kind']=='text' for p in view['parts'].values()),
        'fix_parts':len(rows),'original_chars':denominator,'parts':rows,
        'changed_original_ratio':sum(r['removed_chars'] for r in rows)/denominator if denominator else None,
        'inserted_ratio':sum(r['inserted_chars'] for r in rows)/denominator if denominator else None}


def _decision_fields(part, disposition):
    required = {'disposition'} | ({'reason'} if part['kind']=='request' else set())
    if part['kind']=='hypothesis':
        required |= {'relation','limitations'}
    optional = set() if part['kind']=='request' else {'reason'}
    if disposition=='fix' and part['kind']=='text':
        required.add('fixed_text')
    if disposition=='gap' and part['kind']=='text':
        optional.add('fixed_text')
    if disposition in {'accept', 'fix'} and part['kind']=='text':
        optional.add('segment_sources_only')
    return required, optional


def _readonly_product_member(part, root):
    position = part.get('presentation_position', {})
    return (part.get('kind') == 'constraint' and part.get('purpose') == 'product_presentation'
            and position.get('readonly') and position.get('owner', {}).get('ref') in root.get('support_refs', ())
            and bool(set(part['requirement_ids']).intersection(root['requirement_ids'])))


def scoped_request(request):
    """Freeze actual request membership; no words or labels classify duties."""
    from data_agent.agent.publication.review_sources import mechanical_source_refs
    from data_agent.agent.publication.contracts import digest
    active = deepcopy(request)
    active['wire_protocol'] = _owned_review_contract.PROTOCOL
    claims = {claim['id']: claim for claim in active['claims']}
    context = active.setdefault('answer_context', {})
    retained = {p['ref'] for p in context.setdefault('selected_products', []) if p['kind'] == 'claim'}
    retained.update(ref for row in context.get('historical_delivery', ()) for ref in row['products'].get('claim', ()))
    sums = {ref: _describe_sum(claim) for ref, claim in claims.items()}
    for part in active['parts']:
        refs = part['review_claim_refs'] = [ref for ref in part['claim_refs'] if ref in claims]
        anchors = retained
        if part['kind'] == 'text':
            evidence = scoped_literal_evidence(active, part)
            bound = mechanical_source_refs(evidence[0])
            if not set(bound['claims']).issubset(refs):
                raise ContractError('audit_evidence', '机械来源不属于当前片段。')
            active.setdefault('_text_evidence', {})[literal_identity(part)] = evidence
            anchors = retained.union(bound['claims'])
            if bound['rules']:
                part['review_rule_ids'] = bound['rules']
        declared = {sums[ref][0] for ref in refs if sums[ref][1]}
        part['review_claim_refs'] = [ref for ref in refs if ref in anchors
            or sums[ref][1] or sums[ref][0] not in declared]
        part['_model_claim_refs'] = _group_evidence(claims, part['review_claim_refs'], anchors)
    by_id = {part['part_id']: part for part in active['parts']}
    active['_request_units'] = []
    for part in active['parts']:
        if part['kind'] != 'request':
            continue
        members = [ref for ref in part.get('support_refs', ()) if ref in by_id
                   and by_id[ref]['kind'] in {'text', 'hypothesis'}]
        members += [row['part_id'] for row in active['parts'] if _readonly_product_member(row, part)]
        active['_request_units'].append({'part_id': part['part_id'], 'members': members,
            'root_sha256': digest(encode(part)),
            'members_sha256': digest(encode([by_id[ref] for ref in members]))})
    return active


def _describe_sum(claim):
    """Separate declared sums from extra fields of their own single-purpose receipt."""
    target = claim.get('target', {})
    args = target.get('parameters', {})
    basis = claim.get('basis_refs', ())
    if (target.get('tool') != 'describe_dataset' or len(basis) != 1
            or not args.get('sum_columns') or args.get('record_count')):
        return None, False
    return basis[0]['receipt_id'], target.get('statistic') == 'sum' and target.get('metric') in args['sum_columns']


def _group_evidence(claims, refs, fixed):
    """Fold exact receipt children into an already offered complete parent.

    Matching uses receipt identity and result paths, never equal-value source
    guessing. The host retains the full graph for binding/admission. Unique
    units, limits and all independent counterevidence remain in the model view.
    """
    def origin(claim):
        basis = claim.get('basis_refs', ())
        if len(basis) != 1:
            return None
        return {k:v for k,v in basis[0].items() if k != 'result_path'}, basis[0]['result_path']
    retained = []
    for ref in refs:
        child = claims[ref]
        source = origin(child)
        covered = False
        if ref not in fixed and source:
            for other in refs:
                parent = claims[other]
                ancestor = origin(parent)
                if (not ancestor or source[0] != ancestor[0] or len(ancestor[1]) >= len(source[1])
                        or source[1][:len(ancestor[1])] != ancestor[1]
                        or child.get('unit') != parent.get('unit')
                        or not set(child.get('limitations', ())) <= set(parent.get('limitations', ()))):
                    continue
                value = parent.get('value')
                try:
                    for key in source[1][len(ancestor[1]):]: value = value[key]
                except (KeyError, IndexError, TypeError):
                    continue
                if type(value) is type(child.get('value')) and value == child['value']:
                    covered = True
                    break
        if not covered: retained.append(ref)
    return retained


def _obligations(request, part):
    if part.get('retained_obligations'):
        return part['retained_obligations']
    if part.get('bound_obligations'):
        return part['bound_obligations']
    if part.get('_rejected_obligation_proposals'):
        return []
    if 'unsettled_ranges' in part:
        if part.get('necessary_scope',{}).get('results'):
            return [dict(row,kind='result') for row in part['unsettled_ranges']]
        return part['unsettled_ranges']
    return [{'source': {'start': 0, 'end': len(part['text'])}, 'kind': 'explanation'}]


def _lean_claim(claim, slot, source_versions):
    row = {'id': slot, 'label': claim['label'], 'unit': claim.get('unit')}
    if claim.get('limitations'):
        row['limitations'] = deepcopy(claim['limitations'])
    value = claim.get('value')
    if (claim.get('target', {}).get('business_product', {}).get('kind') == 'scenario'
            and isinstance(value,list) and value):
        shared = {name: value[0][name] for name in ('x', 'status', 'validation', 'observed_x_range')
                  if value and name in value[0] and all(item.get(name) == value[0][name] for item in value)}
        value = {**shared, 'families': [{name: child for name, child in item.items()
                  if name not in shared} for item in value]}
    # These are actual result fields: observation counts, exclusions, partial
    # completion and denominator limits affect meaning, not proof bookkeeping.
    row['value'] = deepcopy(value)
    scope = claim.get('scope', {})
    if scope.get('dataset'):
        row['dataset'] = scope['dataset']
    # Keep the original window's full applicability. The existing whole-request
    # capacity bound handles size; a per-claim cut cannot erase its conditions.
    time_scope = scope.get('time_scope')
    if isinstance(time_scope, str):
        try:
            time_scope = json.loads(time_scope)
        except ValueError:
            pass  # A bounded original date range is still relevant context.
    if isinstance(time_scope, (dict, list, str)) and time_scope:
        row['range'] = deepcopy(time_scope)
    if source_versions:
        row['source_versions'] = source_versions
    return row


def review_view(request):
    from data_agent.agent.publication.review_contract import decision_slots

    decisions = decision_slots(request)
    context = request.get('answer_context', {})
    history = context.get('historical_delivery', [])
    historical_refs = {ref for row in history for refs in row['products'].values() for ref in refs}
    selected_refs = {p['ref'] for p in context.get('selected_products', ())}
    actual = selected_refs | historical_refs
    parts = {}
    for slot, part in decisions.items():
        row = {key: part[key] for key in ('kind', 'text', 'purpose', 'statement', 'style',
                                         'limitations', 'measurement_scope', 'uncovered_request_spans',
                                         'execution_context_ref','chart_presentation','chart_artifact','source_scale_declaration',
                                         'presentation_position','presentation_source') if key in part}
        row['sources'] = part.get('_model_claim_refs', part.get('review_claim_refs', part['claim_refs']))
        row['return_contract'] = {disposition: {'required':sorted(required),'optional':sorted(optional)}
            for disposition in (('accept','fix','gap') if part['kind']=='text' else ('accept','gap'))
            for required, optional in [_decision_fields(part, disposition)]}
        if part['kind'] == 'text':
            retained = _retained_bindings(request, part)
            if retained:
                row['retained_bindings'] = {key: item['literal'] for key, item in retained.items()}
                row['binding_roles'] = {key: {'kind': item['kind'],
                    'authority': item['proof'].get('authority'),
                    **({'requirement_id':item['proof']['requirement_id'],
                        'source_turn':item['proof']['source_turn'], 'source':item['proof']['source']}
                       if item['kind']=='request_literal' else {}),
                    **({'roles': item['proof']['roles'], 'label': item['proof']['label']}
                       if item['kind'] == 'example' else {}),
                    **({'operations':[row['op'] for row in item['proof']['calculations']]}
                        if item['kind']=='program_arithmetic' else {}),
                     **({'execution_source':{key:deepcopy(item['proof']['origin'][key]) for key in
                         ('product_kind','product_ref','receipt_id','method','parameter_path')}}
                        if item['kind']=='execution_text' else {})} for key, item in retained.items()}
        parts[slot] = row

    by_id = {part['part_id']: slot for slot, part in decisions.items()}
    for unit in request.get('_request_units', ()):
        slot = by_id[unit['part_id']]
        part, row = decisions[slot], parts[slot]
        row['segments'] = [by_id[ref] for ref in unit['members']]
        row['membership_sha256'] = unit['members_sha256']
        row['scope'] = {key: deepcopy(part[key]) for key in ('necessary_scope','business_obligation') if key in part}
    for slot, part in decisions.items():
        if part['kind'] in {'style', 'constraint'}:
            parts[slot]['segments'] = [other for other, row in decisions.items()
                                       if row['part_id'] in part.get('support_refs', [])]
    allowed = {ref for part in parts.values() for ref in part['sources']}
    allowed.update(p['ref'] for p in context.get('selected_products', ()) if p['kind'] == 'claim')
    allowed.update(ref for row in history for ref in row['products'].get('claim', ()))
    selected = [claim for claim in request['claims'] if claim['id'] in allowed]
    slots = {claim['id']: f'c{index}' for index, claim in enumerate(selected)}
    for part in parts.values():
        part['sources'] = [slots[ref] for ref in part['sources'] if ref in slots]
    labels = request.get('claim_source_labels', {})
    claims = [_lean_claim(claim, slots[claim['id']], labels.get(claim['id'])) for claim in selected]
    from data_agent.agent.publication.review_contract import AUDIT_CHANNEL, RETURN_FIELDS
    result = {'protocol': _owned_review_contract.PROTOCOL, 'parts': parts, 'claims': claims,
              'response_contract': {'command': AUDIT_CHANNEL, 'keys': sorted(RETURN_FIELDS),
                                    'decision_slots': list(parts)}}
    if request.get('_presentation_proposals'):
        result['presentation_proposals'] = deepcopy(request['_presentation_proposals'])
    context_refs = {part['execution_context_ref'] for part in decisions.values()
                    if part.get('execution_context_ref') is not None}
    if context_refs:
        from .contracts import hypothesis_execution_context
        shared = request.get('hypothesis_execution_contexts', {})
        contexts, context_keys = {}, {}
        for slot, part in decisions.items():
            if part.get('execution_context_ref') is None:
                continue
            value = deepcopy(hypothesis_execution_context(part, shared))
            allowed = set(part.get('_model_claim_refs', part['claim_refs']))
            # The existing grouped comparison is the transmitted complete
            # product. Its omitted scalar duplicates confer no extra reads.
            value['claim_bases'] = [basis for basis in value['claim_bases'] if basis['claim_id'] in allowed]
            if {basis['claim_id'] for basis in value['claim_bases']} != allowed:
                raise ContractError('hypothesis_execution_context', '审核候选的当前测量没有逐项原执行依据。')
            used = {basis['receipt_id'] for row in value['claim_bases'] for basis in row['bases']}
            value['executions'] = [row for row in value['executions'] if row['receipt_id'] in used]
            for basis in value['claim_bases']:
                if basis['claim_id'] not in slots:
                    raise ContractError('hypothesis_execution_context', '审核未提供候选允许读取的完整测量集合。')
                basis['claim_id'] = slots[basis['claim_id']]
            key = encode(value)
            if key not in context_keys:
                reference = 'execution_context_' + str(len(context_keys))
                context_keys[key] = reference
                contexts[reference] = value
            parts[slot]['execution_context_ref'] = context_keys[key]
        result['hypothesis_execution_contexts'] = contexts
    products = {ref: {'kind': 'claim', 'source': slots[ref]} for ref in actual if ref in slots}
    for kind, key in (('artifact', 'artifacts'), ('effect', 'effects')):
        for product in context.get(key, ()):
            if product['id'] in actual:
                target = product.get('target', {})
                products[product['id']] = {'kind': kind, **{k: deepcopy(product[k]) for k in
                    ('type', 'description', 'action', 'arguments', 'object') if k in product},
                    **{k: deepcopy(target[k]) for k in ('dataset', 'parameters') if k in target},
                    **({'publication_level':target.get('chart_binding', {}).get('publication_level', 'unverified'),
                        'chart_presentation':deepcopy(target.get('chart_binding',{}).get('presentation',{}))}
                       if kind=='artifact' and product.get('type') in {'chart','plot'} else {})}
    product_slots = {ref: 'p' + str(i) for i, ref in enumerate(products)}
    result['products'] = {product_slots[ref]: product for ref, product in products.items()}
    selected_sources = {product['source'] for product in products.values() if product['kind'] == 'claim'}
    result['unselected_evidence'] = [claim['id'] for claim in claims if claim['id'] not in selected_sources]
    from data_agent.agent.publication.deliveries import chart_publication_gap
    unpublished = [{'type':p['type'],'description':p['description'],
        'dataset':p.get('target',{}).get('dataset'), 'gap':chart_publication_gap(p)}
        for p in context.get('unpublished_artifacts', ()) if chart_publication_gap(p)]
    if unpublished:result['unpublished_artifacts']=unpublished
    result['historical_delivery'] = [{
        'answer_id': row['answer_id'], 'requirement_id': row['requirement_id'],
        'products': [product_slots[ref] for kind, refs in row['products'].items() for ref in refs
                     if ref in product_slots and products[ref]['kind']==kind],
        **({'outcome': deepcopy(row['outcome'])} if 'outcome' in row else {}),
        'text': [p['text'] for p in row.get('text_parts', ())]} for row in history]
    if request.get('prior_context'):
        result['prior_context'] = deepcopy(request['prior_context'])
    result['current_candidate'] = {
        'segments': [slot for slot, part in decisions.items() if part['kind']=='text'],
        'products': [product_slots[ref] for ref in products if ref in selected_refs - historical_refs]}
    result['rendered_candidate'] = context.get('rendered_candidate')
    from data_agent.agent.publication.review_rules import rule_catalog
    rules = rule_catalog() if any(p.get('review_rule_ids') for p in decisions.values()) else {}
    for slot, part in decisions.items():
        if part['kind'] == 'request':
            parts[slot]['products'] = [product_slots[ref] for ref in part.get('support_refs', ()) if ref in product_slots]
        if part.get('review_rule_ids'):
            parts[slot]['rules'] = [{name: rules[key][name] for name in ('kind', 'value', 'unit', 'authority')
                                     if name in rules[key]} for key in part['review_rule_ids']]
    return result


def _rewrite(request, part, replacement):
    from data_agent.agent.publication.contracts import text

    replacement = text(replacement, limit=16000)
    runs = []
    for i, piece in enumerate(re.split(r'\{\{(b[0-9]+)\}\}', replacement)):
        if i % 2:
            runs.append({'keep': piece})
        elif piece:
            if '{{' in piece or '}}' in piece:
                raise ContractError('audit_correction', '修订文字引用了不存在的宿主绑定。')
            runs.append({'text': piece})
    return compile_correction(request, part, runs, retained=_retained_bindings(request, part),
                              knowledge_review=unmeasured_knowledge_candidate(request,part))


def prepare_decision(request, part, authored):
    """Check and compile one returned slot before it enters the composition."""
    from data_agent.agent.publication.review_contract import MAX_REASON_CHARS
    from data_agent.agent.publication.contracts import text

    row = dict(authored)
    disposition = row.get('disposition')
    fields(row, *_decision_fields(part, disposition))
    if 'segment_sources_only' in row and row['segment_sources_only'] is not True:
        raise ContractError('audit_evidence', '独立段落证明须明确确认本段来源足以支持全文。')
    if 'reason' in row:
        text(row['reason'], limit=MAX_REASON_CHARS)
    corrected = evidence = None
    if disposition == 'fix':
        if part['kind'] != 'text':
            raise ContractError('audit_disposition', '只有正文段可以纠偏，不能改写原问或选择产品。')
        corrected, evidence = _rewrite(request, part, row.pop('fixed_text'))
        row['disposition'] = 'accept'
    elif disposition == 'gap':
        replacement = row.pop('fixed_text', None)
        row['disposition'] = 'reject'
        if replacement is not None:
            if replacement != part['text']:
                corrected, evidence = _rewrite(request, part, replacement)
            else:
                evidence = scoped_literal_evidence(request, part)
                if evidence[2]:
                    raise ContractError('audit_numeric_coverage', '缺口说明含未绑定数量。')
            row.update(disposition='accept', coverage_excluded=True)
    elif disposition != 'accept':
        raise ContractError('audit_disposition', '开放段须返回保留、纠偏或缺口。')

    owned = set(part.get('review_claim_refs', part['claim_refs']))
    if part['kind'] != 'hypothesis':
        owned.update(part['requirement_ids'])
    if part['kind'] in {'style', 'constraint'}:
        owned.update(part.get('support_refs', ()))
    row['evidence_refs'] = sorted(owned)
    row.setdefault('reason', '本段通过语义审核。' if row['disposition'] == 'accept' else '本段语义未核定。')
    return row, corrected, evidence


def settle_reviewed_duties(request, verdicts, parts, intended, malformed):
    """Settle one semantic vote on the host-fixed retained composition."""
    from data_agent.agent.publication.review_contract import _failed
    from data_agent.agent.publication.contracts import digest
    original = {part['part_id']: part for part in request['parts']}
    actual = {p['ref'] for p in request.get('answer_context', {}).get('selected_products', ())}
    actual.update(ref for row in request.get('answer_context', {}).get('historical_delivery', ())
                  for refs in row['products'].values() for ref in refs)
    products = {claim['id'] for claim in request['claims'] if claim['id'] in actual and claim.get('value') is not None
                and not claim.get('target', {}).get('completion_gap')}
    products.update(row['id'] for row in request.get('answer_context', {}).get('artifacts', ())
        if not row.get('completion_gap') and not row.get('target', {}).get('completion_gap'))
    effects = {row['id']: row for row in request.get('answer_context', {}).get('effects', ())
        if not row.get('completion_gap') and not row.get('target', {}).get('completion_gap')}
    rows = {}
    for unit in request.get('_request_units', ()):
        pid = unit['part_id']
        part, row = original[pid], deepcopy(verdicts[pid])
        rows[pid] = row
        if part.get('purpose')=='business_obligation':
            continue  # Meaning only; the original root owns actual completion.
        if row['disposition'] == 'unassessed' or row.get('issue'):
            if row['disposition'] == 'unassessed' and not row.get('issue'):
                rows[pid] = _failed(row, ContractError('audit_missing_decision', '本次完整原问缺少合法裁决。'), ['request', pid])
            continue  # Preserve missing/invalid vote as the first deviation.
        try:
            if (digest(encode(part)) != unit['root_sha256']
                    or digest(encode([original[ref] for ref in unit['members']])) != unit['members_sha256']):
                raise ContractError('audit_unit_identity', '原问或宿主固定段归属在审核后发生变化。')
            if part.get('bound_obligations'):
                part=deepcopy(part)
                part['bound_obligations']=[duty for duty in part['bound_obligations']
                    if not duty.get('proposal_part_id') or verdicts[duty['proposal_part_id']]['disposition']=='accept']
                if not part['bound_obligations']:part['_rejected_obligation_proposals']=True
            changed = malformed or any(intended.get(ref) not in {'accept', 'fix', 'gap'}
                or intended[ref] in {'accept', 'fix'}
                and (verdicts[ref]['disposition'] != 'accept' or verdicts[ref].get('coverage_excluded'))
                for ref in unit['members'])
            if row['disposition'] == 'accept' and changed:
                raise ContractError('audit_unit_composition', '宿主准入改变了审核预期保留的正文，原问尚未闭合。')
            duties = _obligations(request, part)
            # A read-only presentation keeps its producer's proof role. Raw
            # program execution proves an operation, not business measurements
            # or an explanation supplied by an independent open-text segment.
            proof_products = products | {ref for ref, effect in effects.items()
                if effect['object']['kind'] != 'program_output'
                or any(duty.get('kind') == 'operation' for duty in duties)}
            supports = [ref for ref in unit['members'] if verdicts[ref]['disposition'] == 'accept'
                        and not verdicts[ref].get('coverage_excluded')
                        and (not _readonly_product_member(parts[ref], part)
                             or parts[ref]['presentation_position']['owner']['ref'] in proof_products)]
            retained_presentation = set()
            from .continuation_view import exact_rewrite_scope
            owners = [r for r in request['requirements'] if r['id'] in part['requirement_ids']]
            rewrite = (exact_rewrite_scope(request['requirements'], owners[0]) if len(owners)==1
                and request.get('_request_id') is not None
                and owners[0].get('source_turn')==request['_request_id'] else None)
            if (rewrite and verdicts.get('style:'+rewrite[0]['id'], {}).get('disposition')=='accept'
                    and not any(duty.get('kind') in {'result','operation'} for duty in _obligations(request,part))):
                retained_presentation = set().union(*rewrite[3].values()) & actual
            supports += [ref for ref in part.get('support_refs', ()) if ref in proof_products | retained_presentation]
            supports = list(dict.fromkeys(supports))
            accepted = row['disposition'] == 'accept'
            row['obligation_checks'] = [{'source': duty['source'], 'kind': duty.get('kind', 'explanation'),
                'outcome': 'satisfied' if accepted else 'missing',
                'support_refs': [ref for ref in supports if ref in duty['products']] if 'products' in duty else supports,
                'reason': row['reason']} for duty in duties if duty.get('kind') or supports or not accepted]
            row['evidence_refs'] = list(dict.fromkeys(row.get('evidence_refs', []) + supports))
            if part.get('request_root'):
                require_obligation_checks(request, part, row, parts, verdicts)
        except (ValueError, TypeError, KeyError) as exc:
            rows[pid] = _failed(dict(row, disposition='unassessed'), exc, ['request', pid] + getattr(exc, 'path', []))
    return rows


from data_agent.agent.publication.contracts import ContractError, digest, encode, fields
from data_agent.agent.publication.numeric_literals import numeric_atoms

def _source_literal_roles(request, part):
    """Resolve original syntax before either authored or reviewed partitions."""
    from data_agent.agent.publication.answer_references import literal_roles
    origin = part.get('text_origin')
    if origin is None:
        return literal_roles(request, part)
    if not isinstance(origin, dict) or 'text' not in origin:
        raise ContractError('audit_literal_units', '原文单元须保本次唯一完整父文，缺失或父来源循环时拒绝。')
    fields(origin, {'parent_part_id', 'text', 'sha256', 'source', 'substring_sha256'})
    parent_text, span = origin['text'], origin['source']
    parent_hash, child_hash = origin['sha256'], origin['substring_sha256']
    if (not isinstance(parent_text, str) or not isinstance(span, dict)
            or set(span) != {'start', 'end'} or type(span['start']) is not int or type(span['end']) is not int
            or not 0 <= span['start'] < span['end'] <= len(parent_text)
            or parent_hash != digest(parent_text)
            or parent_text[span['start']:span['end']] != part['text']
            or child_hash != digest(part['text'])):
        raise ContractError('audit_literal_units', '原文单元身份不属于原父片段。')
    start, end = span['start'], span['end']
    parent_roles = literal_roles(request, dict(part, text=parent_text))
    if any(token['source']['start'] < boundary < token['source']['end']
           for token in numeric_atoms(parent_text, opaque_spans=[r['source'] for r in parent_roles]) for boundary in (start, end)):
        raise ContractError('audit_literal_units', '不能把一个原文字面数量拆开。')
    roles = []
    # A slice cannot turn an inline number into a list marker or a filename
    # suffix into a new label.
    for role in parent_roles:
        source = role['source']
        if source['end'] <= start or end <= source['start']:
            continue
        if not start <= source['start'] < source['end'] <= end:
            raise ContractError('audit_literal_units', '不能拆断一个完整来源标签或语法身份。')
        item = deepcopy(role)
        item['source'] = {'start': source['start']-start, 'end': source['end']-start}
        roles.append(item)
    return roles

def literal_evidence(request, part):
    """Only recompiled host references and original typed roles cover digits."""
    from data_agent.agent.publication.answer_references import validate_host_bindings
    return validate_host_bindings(request, part), _source_literal_roles(request, part)

def analyze_literals(request, part):
    evidence = literal_evidence(request, part)
    return (*evidence, quantity_atoms(request, part, evidence=evidence))

def literal_identity(part):
    return digest(encode([part.get(key) for key in (
        'purpose', 'text', 'requirement_ids', 'claim_refs', 'host_bindings', 'text_origin')]))

def scoped_literal_evidence(request, part):
    return request.get('_text_evidence', {}).get(literal_identity(part)) or analyze_literals(request, part)

def quantity_atoms(request, part, *, evidence=None):
    """Return quantities outside the current segment's validated literal spans."""
    bindings, roles = literal_evidence(request, part) if evidence is None else evidence
    spans = [row['source'] for row in bindings + roles]
    opaque = [r['source'] for r in roles] + [r['source'] for r in bindings if r['kind']=='execution_text']
    return [atom for atom in numeric_atoms(part['text'], opaque_spans=opaque) if not any(
        span['start'] <= atom['source']['start'] and atom['source']['end'] <= span['end']
        for span in spans)]

def quantity_binding_context(host, *, requirements=None, execution_texts=(), quantity_refs=None):
    """Actual snapshot inputs; generation/intent flags grant no quantity role."""
    return {'claims':host['claims'],
            'requirements':host['requirements'] if requirements is None else requirements,
            'execution_texts':execution_texts,
            '_quantity_refs':quantity_refs,
            '_result_context':bool(host['data_identities'] or host.get('uses_result_context'))}

def unmeasured_knowledge_candidate(request, part):
    """Input provenance for the existing semantic review, never an exemption.

    These numbers have no empirical authority. Only the current typed review
    can retain the proposed knowledge and settle its original question; its
    gap/unavailable paths never acquire a numeric binding or a data product.
    Ordinary result-context prose keeps the strict receipt quantity contract.
    """
    return (request.get('_result_context') is False
            and part.get('kind')=='text' and part.get('purpose')=='knowledge'
            and not request['claims']
            and not request.get('answer_context',{}).get('selected_products')
            and not any(r.get('business_context') or r.get('necessary_scope')
                        or r.get('claim_ids') or r.get('artifact_ids')
                        for r in request['requirements']))

def compile_correction(request, part, runs, *, retained=None, knowledge_review=False):
    """A correction may use verified references without choosing new products."""
    from data_agent.agent.publication.answer_references import compile_runs, part_reference_catalog, selected_inline_claim_refs
    if not isinstance(runs, list) or any(isinstance(run, dict) and 'expression' in run for run in runs):
        raise ContractError('audit_correction', '审核纠偏只可引用现有产品，不发起新计算。')
    compiled = compile_runs(runs, part_reference_catalog(request, part), retained=retained)
    if not compiled['text'].strip() or compiled['text'] == part['text']:
        raise ContractError('audit_correction', '纠偏须给出实际变化的非空正文。')
    corrected = {**part, 'text': compiled['text'], 'host_bindings': compiled['host_bindings']}
    corrected.pop('text_origin', None)
    evidence = analyze_literals(request, corrected)
    unbound = evidence[2]
    if unbound:
        from collections import Counter
        original_literals=Counter(a['literal'] for a in scoped_literal_evidence(request, part)[2])
        retained_literals=Counter(a['literal'] for a in unbound)
        if (not knowledge_review or not unmeasured_knowledge_candidate(request,part)
                or retained_literals-original_literals):
            raise ContractError('audit_correction_quantity', '纠偏中的实际数量须用当前已核引用；知识修订不得新增无据数字。')
    original = set(selected_inline_claim_refs(part.get('host_bindings', [])))
    corrected_products = set(selected_inline_claim_refs(corrected['host_bindings']))
    published = {row['ref'] for row in request.get('answer_context', {}).get('selected_products', ())
                 if row['kind'] == 'claim' and set(part['requirement_ids']).intersection(row.get('requirement_ids', ()))}
    if not original <= corrected_products <= original | published:
        raise ContractError('audit_correction_products', '审核纠偏不得移除或新增终稿选择的产品。')
    return corrected, evidence

import data_agent.agent.publication.review_contract as _owned_review_contract


from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.publication.review_sources import review_evidence_refs

def require_obligation_checks(request, part, decision, parts, decisions):
    if decision['disposition'] != 'accept':
        return
    checks = decision['obligation_checks']
    if not checks:
        raise ContractError('audit_obligations', '原请求覆盖缺少原义务核对。')
    duties = _obligations(request, part)
    for duty, check in zip(duties, checks):
        start, end = check['source']['start'], check['source']['end']
        if not 0 <= start < end <= len(part['text']):
            raise ContractError('audit_obligation_source', '原义务必须定位非空原文区间。')
        support = check['support_refs']
        if check['outcome'] == 'missing' or not support:
            code={'result':'audit_obligation_result','operation':'audit_obligation_operation'}.get(check['kind'],'audit_obligation_missing')
            raise ContractError(code, '原必要义务仍有缺失或没有保留交付支持。')
        if any(ref in parts and (parts[ref]['kind'] not in {'text', 'hypothesis'} and not _readonly_product_member(parts[ref], part)
                or decisions[ref]['disposition'] != 'accept') for ref in support):
            raise ContractError('audit_obligation_support', '原义务引用了被拒或未核内容。')
        from data_agent.agent.publication.answer_references import selected_inline_claim_refs
        inline_products = {cid for ref in support if ref in parts and parts[ref]['kind'] == 'text'
                           for cid in selected_inline_claim_refs(decisions[ref].get('host_bindings', []))}
        if not inline_products.issubset(set(review_evidence_refs(request, part))):
            raise ContractError('audit_obligation_support', '正文引用的完整产品不属于该原义务允许范围。')
        if check['kind'] == 'operation':
            effects = [e for e in request.get('answer_context', {}).get('effects', []) if e['id'] in support]
            if check['outcome'] != 'satisfied' or not effects or any(e.get('completion_gap') for e in effects):
                raise ContractError('audit_obligation_operation', '必要操作须有当前已核完整效果；说明或建议不代替执行。')
            continue
        if check['kind'] != 'result' or check['outcome'] != 'satisfied':
            continue
        supported_products = [c for c in request['claims'] if c['id'] in set(support) | inline_products]
        from data_agent.agent.publication.deliveries import claim_is_result_product
        owners = [r for r in request['requirements'] if r['id'] in part['requirement_ids']]
        products = [c for c in supported_products if any(claim_is_result_product(c, r) for r in owners)]
        unavailable = {product['id'] for requirement in request.get('requirements', [])
            if requirement['id'] in part['requirement_ids']
            for product in requirement.get('gap_context',{}).get('products',[])}
        if unavailable.intersection(set(support) | inline_products):
            raise ContractError('audit_obligation_result', '必要结果引用了不可核来源产品；辅助成功不能代替缺失证明。')
        hypothesis_results = [parts[ref] for ref in support if ref in parts and parts[ref]['kind']=='hypothesis']
        delivery = duty.get('proposed_delivery')
        formal_hypothesis = delivery is not None and delivery['kind'] == 'hypothesis'
        from .deliveries import hypothesis_delivery_members
        expected = {name: identity for owner in owners
            for name, identity in owner.get('business_context', {}).get('source_data_identities', {}).items()}
        # The same original range may carry both a typed hypothesis delivery
        # and the general result duty. Reuse its exact current members rather
        # than asking that second duty to turn a permitted unknown into proof.
        declarations = [delivery] if formal_hypothesis else [row['proposed_delivery'] for row in duties
            if row.get('source') == duty.get('source')
            and row.get('proposed_delivery', {}).get('kind') == 'hypothesis']
        formal_measurements = {}
        for declaration in declarations:
            members = hypothesis_delivery_members(declaration, hypothesis_results, request['claims'], expected,
                rows=request['_hypothesis_catalogue'])
            complete = members and all(set(refs) <= set(support) | inline_products for _, refs in members)
            if formal_hypothesis and not complete:
                raise ContractError('audit_obligation_result', '必要假设交付缺少同范围的正式片段及实际保留当前测量。')
            if complete:
                formal_measurements.update((member['part_id'], set(refs)) for member, refs in members)
        if formal_hypothesis:
            hypothesis_results = [member for member in hypothesis_results if member['part_id'] in formal_measurements]
        for hypothesis in hypothesis_results:
            relation = decisions[hypothesis['part_id']]
            evidence = set(relation['evidence_refs']) & (formal_measurements[hypothesis['part_id']]
                if hypothesis['part_id'] in formal_measurements else set(hypothesis['claim_refs']))
            measurements = [c for c in request['claims'] if c['id'] in evidence]
            allowed = {'supported', 'refuted', 'contested', 'unresolved'} if hypothesis['part_id'] in formal_measurements else {'supported', 'refuted'}
            if (relation.get('relation') not in allowed or not measurements
                    or any(c.get('target',{}).get('completion_gap') or c.get('value') is None for c in measurements)):
                raise ContractError('audit_obligation_result', '必要关系结果仍未决、无当前测量或引用了未完成方法；辅助事实不能提升其证明等级。')
        if not (
                products or hypothesis_results or any(artifact['id'] in support
                    for artifact in request.get('answer_context', {}).get('artifacts', []))):
            raise ContractError('audit_obligation_result', '必要结果须有实际发表的已核产品；解释或业务登记不代替计算结果。')
        if (any(
                c.get('target', {}).get('completion_gap') or c.get('value') is None for c in supported_products)
                or any(a['id'] in support and a.get('target',{}).get('completion_gap')
                    for a in request.get('answer_context',{}).get('artifacts',[]))):
            raise ContractError('audit_obligation_result', '必要结果支持引用含未完成产品，其他辅助事实不能提升其证明等级。')
