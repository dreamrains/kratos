"""One production review of authored segments, with host-owned result proofs.

Each authored segment carries only its assigned evidence and unresolved duties.
The return contains one verdict per segment. The host settles original duties.
"""
from copy import deepcopy
import json
import re

from .contracts import ContractError, encode, fields, METHOD_SCOPE_GUIDANCE


PROTOCOL = 'open_content_review.verdict.v2'
INSTRUCTIONS = (
    '审核新增开放正文及完整原问；已核事实由宿主证明，不复算或重新选源。'
    '按 response_contract 返回一个 JSON 对象。逐字使用 decision_slots 中的全部键，每个键恰有一个裁决。'
    '每槽的 parts[key].return_contract 给出可用 disposition 及其必要和可选字段，禁止任何其他键。'
    '原问、uncovered_request_spans、证据和候选正文只供核对，禁止回传请求字段。'
    'text段可accept/fix/gap；fix用fixed_text和本段{{b0}}等原数量标记，不新增裸数字或其它段标记。'
    'fix只纠正当前段已定位的错误关系、证据强度或遗漏的必要前提，保留原有正确分析、顺序和语气；'
    '可删除错误或收紧边界，必要时可补明同段条件；不扩题、不统一全篇文风、不用固定模板重写多段。'
    '无法在本段原证据和现有绑定内修正时给gap，不能追加作者、审核或重试。'
    'request槽必须分别给accept/gap和reason，不能fix原问。segments与products由宿主固定，不能重选或回填。'
    'request的accept表示：本回包预期保留的正文和实际产品完整回应原问，包括全部AND、否定、触发、停止及展示限制。'
    'uncovered_request_spans列出机械核验之外的原文，按实际语义核是否还有必要交付。'
    'text的gap表示不依靠该段完成原问；可选坏段被gap时，其他内容确实完整仍可接受request。'
    '缺原结果、方法、操作或必要条件时对request给gap并具名缺项；解释不能代替真实执行。'
    'purpose只是表达元数据，词语和D标签出现不证明完整性。未知尺度不变百分比，拟合情景不是验证预测。'
    '观测不产生行动规则，硬门槛须有原用户规则或明确适用的规范。'
    + METHOD_SCOPE_GUIDANCE +
    'hypothesis沿原relation/limitations合同裁决。constraint只判真实既定约束，不选择或删除产品。'
    'products是宿主已固定的产品身份；rendered_candidate是同一编译器形成的实际拟发布全文，segments定位本轮开放文字。'
    'claims只是必要辅助证据；unselected_evidence中的事实未发表，不能据目录值给原问完成。'
    '本轮候选current_candidate、适用历史正式交付historical_delivery、未发表辅助证据unselected_evidence分开提供；'
    '历史正式产品按当前有效成员和本轮补交一起核整问；不要把旧partial整体视为完成，也不要把其合法成员当未发表目录。'
    '历史交付的outcome是当时原义务的状态和缺口，仅供核对本轮是否实质补齐。区分尚未交付和从未计算；辅助证据能反证错误描述，但不能代替实际交付。'
    '仅有准确旧答读回时，按当前原问核旧交付是否足够；若原问需要新增分析或解释而当前未提供，保留缺口。'
    '本轮segments中来自旧答的文字仍是当前候选：旧事实引用或旧semantic_reviewed不证明整句现在适用。'
    '须按本轮实际产品审核其比较关系、完成叙述及交付依赖；图表等依赖失效时不能保留旧完整交付声明。'
    '合法叶值不证明整句关系正确；须核比较、等同、否定、AND、触发和停止是否符合证据，不猜作者本意。'
    '未测量的knowledge候选仍须核原问与全文：通用知识数字不要求项目回执；数据或混合义务没有实际依据不得接受。'
    'knowledge用途不授予豁免或事实证明；局部知识修订只保已有数字，不新增无据数值。'
    'prior_context用于理解指代、原话和已保存的表达；不能作为本轮数据、范围或完成证明。'
    'reason完整保留，不因超过展示摘要长度否决合法裁决；整包仍受严格JSON与UTF-8容量上限约束。'
    '原问accept覆盖未被显式排除的全部既定产品与保留正文；审核不可用不抹除事实，也不能授予原问完成。'
)


def _retained_bindings(request, part):
    from .answer_references import validate_host_bindings
    return {f'b{i}': row for i, row in enumerate(validate_host_bindings(request, part))}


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
    from .contracts import strict_loads
    from .audit import MAX_AUDIT_BYTES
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
    return required, optional


def scoped_request(request):
    """Freeze actual request membership; no words or labels classify duties."""
    from .review_sources import mechanical_source_refs
    from .contracts import digest
    active = deepcopy(request)
    active['wire_protocol'] = PROTOCOL
    claims = {claim['id']: claim for claim in active['claims']}
    context = active.get('answer_context', {})
    fixed_products = {p['ref'] for p in context.get('selected_products', ()) if p['kind'] == 'claim'}
    retained = fixed_products | {ref for node in context.get('nodes', ()) for ref in node.get('inline_claim_refs', ())}
    retained.update(ref for row in context.get('historical_delivery', ()) for ref in row['products'].get('claim', ()))
    sums = {ref: _describe_sum(claim) for ref, claim in claims.items()}
    for part in active['parts']:
        refs = part['review_claim_refs'] = [ref for ref in part['claim_refs'] if ref in claims]
        anchors = retained
        if part['kind'] == 'text':
            bound = mechanical_source_refs(active, part, [], part.get('host_bindings', []))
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
    if 'unsettled_ranges' in part:
        return part['unsettled_ranges']
    return [{'source': {'start': 0, 'end': len(part['text'])}, 'kind': 'explanation'}]


_PROVENANCE_KEYS = frozenset({'observation', 'completion_gaps', 'percentage_limitation'})


def _compact_value(value, depth=0):
    """Keep judgement inputs; drop provenance bookkeeping the host verifies."""
    if isinstance(value, dict):
        return {key: _compact_value(child, depth + 1)
                for key, child in value.items() if key not in _PROVENANCE_KEYS}
    if isinstance(value, list) and depth < 4:
        return [_compact_value(item, depth + 1) for item in value]
    return deepcopy(value)


def _lean_claim(claim, slot, source_versions):
    row = {'id': slot, 'label': claim['label'], 'unit': claim.get('unit')}
    if claim.get('limitations'):
        row['limitations'] = deepcopy(claim['limitations'])
    value = claim.get('value')
    if (claim.get('target', {}).get('business_product', {}).get('kind') == 'scenario'
            and isinstance(value,list) and value):
        shared = {name: value[0][name] for name in ('x', 'status', 'validation', 'observed_x_range')
                  if value and name in value[0] and all(item.get(name) == value[0][name] for item in value)}
        value = {**shared, 'families': [{name: item[name]
                  for name in ('family', 'value', 'x', 'status', 'validation', 'observed_x_range')
                  if name in item and name not in shared} for item in value]}
    row['value'] = _compact_value(value)
    scope = claim.get('scope', {})
    if scope.get('dataset'):
        row['dataset'] = scope['dataset']
    # A compact window descriptor is judgement-relevant; a serialized dataset
    # statistics dump is not per-claim evidence and once dominated the
    # dispatch message (r6 #09: claims 59.3% of the body).
    time_scope = scope.get('time_scope')
    if isinstance(time_scope, str):
        try:
            time_scope = json.loads(time_scope)
        except ValueError:
            pass  # A bounded original date range is still relevant context.
    if isinstance(time_scope, (dict, list, str)) and time_scope and len(encode(time_scope)) <= 128:
        row['range'] = deepcopy(time_scope)
    if source_versions:
        row['source_versions'] = source_versions
    return row


def review_view(request):
    from .audit import decision_slots

    parts = {}
    for slot, part in decision_slots(request).items():
        row = {key: part[key] for key in ('kind', 'text', 'purpose', 'statement', 'style',
                                         'limitations', 'measurement_scope', 'uncovered_request_spans') if key in part}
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
                       if item['kind']=='program_arithmetic' else {})} for key, item in retained.items()}
        elif part['kind'] == 'hypothesis':
            row['decision_fields'] = ['relation', 'limitations']
        parts[slot] = row

    by_id = {part['part_id']: slot for slot, part in decision_slots(request).items()}
    for unit in request.get('_request_units', ()):
        part = next(part for part in request['parts'] if part['part_id'] == unit['part_id'])
        row = parts[by_id[unit['part_id']]]
        row['segments'] = [by_id[ref] for ref in unit['members']]
        row['membership_sha256'] = unit['members_sha256']
        row['scope'] = {key: deepcopy(part[key]) for key in ('necessary_scope', 'execution_boundary') if key in part}
    for slot, part in decision_slots(request).items():
        if part['kind'] in {'style', 'constraint'}:
            parts[slot]['segments'] = [other for other, row in decision_slots(request).items()
                                       if row['part_id'] in part.get('support_refs', [])]
    allowed = {ref for part in parts.values() for ref in part['sources']}
    allowed.update(p['ref'] for p in request.get('answer_context', {}).get('selected_products', ()) if p['kind']=='claim')
    allowed.update(ref for row in request.get('answer_context', {}).get('historical_delivery', ())
                   for ref in row['products'].get('claim', ()))
    selected = [claim for claim in request['claims'] if claim['id'] in allowed]
    slots = {claim['id']: f'c{index}' for index, claim in enumerate(selected)}
    for part in parts.values():
        part['sources'] = [slots[ref] for ref in part['sources'] if ref in slots]
    labels = request.get('claim_source_labels', {})
    claims = [_lean_claim(claim, slots[claim['id']], labels.get(claim['id'])) for claim in selected]
    from .audit import AUDIT_CHANNEL, RETURN_FIELDS
    result = {'protocol': PROTOCOL, 'parts': parts, 'claims': claims,
              'response_contract': {'command': AUDIT_CHANNEL, 'keys': sorted(RETURN_FIELDS),
                                    'decision_slots': list(parts)}}
    context = request.get('answer_context', {})
    history = context.get('historical_delivery', [])
    historical_refs = {ref for row in history for refs in row['products'].values() for ref in refs}
    actual = {ref for unit in request.get('_request_units', ())
              for ref in next(p for p in request['parts'] if p['part_id'] == unit['part_id']).get('support_refs', ())
              if ref not in by_id}
    selected_refs = {p['ref'] for p in context['selected_products']} if 'selected_products' in context else actual
    current_refs = selected_refs - historical_refs
    actual.update(selected_refs | historical_refs)
    products = {ref: {'kind': 'claim', 'source': slots[ref]} for ref in actual if ref in slots}
    for kind, key in (('artifact', 'artifacts'), ('effect', 'effects')):
        for product in request.get('answer_context', {}).get(key, ()):
            if product['id'] in actual:
                target = product.get('target', {})
                products[product['id']] = {'kind': kind, **{k: deepcopy(product[k]) for k in
                    ('type', 'description', 'action', 'arguments', 'object') if k in product},
                    **{k: deepcopy(target[k]) for k in ('dataset', 'parameters') if k in target},
                    **({'publication_level':target.get('chart_binding', {}).get('publication_level', 'unverified')}
                       if kind=='artifact' and product.get('type') in {'chart','plot'} else {})}
    product_slots = {ref: 'p' + str(i) for i, ref in enumerate(products)}
    result['products'] = {product_slots[ref]: product for ref, product in products.items()}
    selected_sources = {product['source'] for product in products.values() if product['kind'] == 'claim'}
    result['unselected_evidence'] = [claim['id'] for claim in claims if claim['id'] not in selected_sources]
    from .deliveries import chart_publication_gap
    unpublished = [{'type':p['type'],'description':p['description'],
        'dataset':p.get('target',{}).get('dataset'), 'gap':chart_publication_gap(p)}
        for p in request.get('answer_context',{}).get('unpublished_artifacts',()) if chart_publication_gap(p)]
    if unpublished:result['unpublished_artifacts']=unpublished
    result['historical_delivery'] = [{
        'answer_id': row['answer_id'], 'requirement_id': row['requirement_id'],
        'products': [product_slots[ref] for kind, refs in row['products'].items() for ref in refs
                     if ref in product_slots and products[ref]['kind']==kind],
        **({'outcome': deepcopy(row['outcome'])} if 'outcome' in row else {}),
        'text': [p['rendered_text'] for p in row.get('text_parts', ())]} for row in history]
    if request.get('prior_context'):
        result['prior_context'] = deepcopy(request['prior_context'])
    result['current_candidate'] = {
        'segments': [slot for slot, part in decision_slots(request).items() if part['kind']=='text'],
        'products': [product_slots[ref] for ref in products if ref in current_refs]}
    from .renderer import candidate_text
    result['rendered_candidate'] = candidate_text(context, context['composition_claims']) if 'composition_claims' in context else None
    for slot, part in decision_slots(request).items():
        if part['kind'] == 'request':
            parts[slot]['products'] = [product_slots[ref] for ref in part.get('support_refs', ()) if ref in product_slots]
    if any(part.get('review_rule_ids') for part in request['parts']):
        from .review_rules import rule_catalog
        rules = rule_catalog(request)
        for slot, part in decision_slots(request).items():
            if part.get('review_rule_ids'):
                parts[slot]['rules'] = [{name: rules[key][name] for name in ('kind', 'value', 'unit', 'authority')
                                         if name in rules[key]} for key in part['review_rule_ids']]
    return result


def _rewrite(request, part, replacement):
    from .contracts import text
    from .review_contract import compile_correction, unmeasured_knowledge_candidate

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



def prepare_decisions(request, document):
    """Translate segment verdicts into host-bound assembly decisions."""
    from .audit import decision_slots, MAX_REASON_CHARS
    from .contracts import text
    from .review_contract import quantity_atoms, unmeasured_knowledge_candidate

    request, decisions = deepcopy(request), deepcopy(document['decisions'])
    if not isinstance(decisions, dict):
        raise ContractError('audit_decisions', '审核须按本次宿主槽位分别返回裁决。')
    errors, corrections = {}, {}
    request['_expected_dispositions'] = {slot: row.get('disposition') for slot, row in decisions.items() if isinstance(row, dict)}
    for slot, part in decision_slots(request).items():
        row = decisions.get(slot)
        if not isinstance(row, dict):
            continue
        part_id = part['part_id']
        try:
            disposition = row.get('disposition')
            required, optional = _decision_fields(part, disposition)
            fields(row, required, optional)
            if 'reason' in row:
                text(row['reason'], limit=MAX_REASON_CHARS)
            if disposition not in {'accept', 'fix', 'gap'}:
                raise ContractError('audit_disposition', '开放段须返回保留、纠偏或缺口。')
            if disposition == 'fix' and part['kind'] != 'text':
                raise ContractError('audit_disposition', '只有正文段可以纠偏，不能改写原问或选择产品。')
            if disposition == 'fix':
                corrected = _rewrite(request, part, row.pop('fixed_text'))
                corrections[part_id] = corrected
                row['disposition'] = 'accept'
            elif disposition == 'gap':
                replacement = row.pop('fixed_text', None)
                if replacement is None:
                    row['disposition'] = 'reject'
                else:
                    if replacement == part['text']:
                        if quantity_atoms(request, part):
                            raise ContractError('audit_numeric_coverage', '缺口说明含未绑定数量。')
                    else:
                        corrections[part_id] = _rewrite(request, part, replacement)
                    row.update(disposition='accept', coverage_excluded=True)
            elif (part['kind'] == 'text' and quantity_atoms(request, part)
                    and not unmeasured_knowledge_candidate(request,part)):
                raise ContractError('audit_numeric_coverage', '开放段含未绑定数量，请按本段已核事实纠偏。')
            owned = set(part.get('review_claim_refs', part['claim_refs']))
            if part['kind'] != 'hypothesis':
                owned.update(part['requirement_ids'])
            if part['kind'] in {'style', 'constraint'}:
                owned.update(part.get('support_refs', []))
            row['evidence_refs'] = sorted(owned)
            row.setdefault('reason', '本段通过语义审核。' if row['disposition'] == 'accept' else '本段语义未核定。')
        except (ValueError, TypeError, KeyError) as exc:
            errors[part_id] = {'code': getattr(exc, 'code', 'audit_return_schema'), 'reason': str(exc)}
    if errors:
        request['_review_preparation_errors'] = errors
    if corrections:
        request['_review_corrections'] = corrections
    return request, decisions


def settle_reviewed_duties(request, verdicts, parts):
    """Settle one semantic vote on the host-fixed retained composition."""
    from .audit import _failed, require_obligation_checks, decision_slots
    from .contracts import digest
    original = {part['part_id']: part for part in request['parts']}
    slots = {part['part_id']: slot for slot, part in decision_slots(request).items()}
    expected = request.get('_expected_dispositions', {})
    actual = {p['ref'] for p in request.get('answer_context', {}).get('selected_products', ())}
    if 'selected_products' not in request.get('answer_context', {}):
        actual = {ref for unit in request.get('_request_units', ())
                  for ref in original[unit['part_id']].get('support_refs', ()) if ref not in original}
    actual.update(ref for row in request.get('answer_context', {}).get('historical_delivery', ())
                  for refs in row['products'].values() for ref in refs)
    products = {claim['id'] for claim in request['claims'] if claim['id'] in actual and claim.get('value') is not None
                and not claim.get('target', {}).get('completion_gap')}
    products.update(row['id'] for key in ('artifacts', 'effects')
        for row in request.get('answer_context', {}).get(key, ())
        if not row.get('completion_gap') and not row.get('target', {}).get('completion_gap'))
    rows = {}
    for unit in request.get('_request_units', ()):
        pid = unit['part_id']
        part, row = original[pid], deepcopy(verdicts[pid])
        rows[pid] = row
        if row['disposition'] == 'unassessed' or row.get('issue'):
            if row['disposition'] == 'unassessed' and not row.get('issue'):
                rows[pid] = _failed(row, ContractError('audit_missing_decision', '本次完整原问缺少合法裁决。'), ['request', pid])
            continue  # Preserve missing/invalid vote as the first deviation.
        try:
            if (digest(encode(part)) != unit['root_sha256']
                    or digest(encode([original[ref] for ref in unit['members']])) != unit['members_sha256']):
                raise ContractError('audit_unit_identity', '原问或宿主固定段归属在审核后发生变化。')
            changed = request.get('_review_malformed') or any(expected.get(slots[ref]) not in {'accept', 'fix', 'gap'}
                or expected[slots[ref]] in {'accept', 'fix'}
                and (verdicts[ref]['disposition'] != 'accept' or verdicts[ref].get('coverage_excluded'))
                for ref in unit['members'])
            if row['disposition'] == 'accept' and changed:
                raise ContractError('audit_unit_composition', '宿主准入改变了审核预期保留的正文，原问尚未闭合。')
            supports = [ref for ref in unit['members'] if verdicts[ref]['disposition'] == 'accept'
                        and not verdicts[ref].get('coverage_excluded')]
            supports += [ref for ref in part.get('support_refs', ()) if ref in products]
            supports = list(dict.fromkeys(supports))
            accepted = row['disposition'] == 'accept'
            row['obligation_checks'] = [{'source': duty['source'], 'kind': duty.get('kind', 'explanation'),
                'outcome': 'satisfied' if accepted else 'missing', 'support_refs': supports,
                'reason': row['reason']} for duty in _obligations(request, part)]
            row['evidence_refs'] = list(dict.fromkeys(row.get('evidence_refs', []) + supports))
            if part.get('request_root'):
                require_obligation_checks(request, part, row, parts, verdicts)
        except (ValueError, TypeError, KeyError) as exc:
            rows[pid] = _failed(dict(row, disposition='unassessed'), exc, ['request', pid] + getattr(exc, 'path', []))
    return rows
