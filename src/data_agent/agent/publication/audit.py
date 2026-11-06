"""One bounded semantic request; it cannot change the host manifest."""
from copy import deepcopy
from dataclasses import dataclass

from .contracts import ContractError, digest, encode, fields, refs, strict_loads, text

AUDIT_SCHEMA = "publication_audit.v12"
# Host-owned runtime version, never negotiated from a model response. Older
# captured tuples can be evaluated statelessly for read-only diagnosis; their
# digest cannot bind the current publisher's request.
AUDIT_REQUEST_SCHEMA = "publication_audit_request.v12"
LEGACY_PROFESSIONAL_SCHEMA = "publication_audit_request.v7"
MAX_AUDIT_BYTES = 64_000  # Response parser bound; request capacity is enforced by LLMClient.
MAX_REASON_CHARS = 500
AUDIT_CHANNEL = 'submit_review'
AGGREGATE_KINDS = frozenset({'request', 'style', 'constraint'})
AUDIT_INSTRUCTIONS = (
    '审核同一冻结答案。只返回一次 JSON 命令 submit_review，含 command、decisions、coverage，按 response_contract。'
    'parts 是开放正文、候选关系、约束及原请求。审核证据适用性、方法、条件和必要交付。已核产品值、单位、来源、实际效果由宿主确定。'
    '同一 reference_slots 用于来源和覆盖，各槽允许范围仍按本段。只在需要额外语义来源时填写 semantic_sources，已绑定数量无需再报来源或数量。'
    '整段一致时直接给 disposition 和 reason。只有独立内容需要不同裁决时才返回 units，连续覆盖原段，前提、否定、AND 和停止条件放在同一 group。'
    '必要时在 accept 裁决中用 correction 定向改写开放文字，只纠正有问题的命题，保留其余事实、前提和限制。'
    '纠偏可用本段 reference_catalog 中当前已核引用，不添事实、计算、产品、规则、权限或原义务。不确定或无法合法纠正时 reject 或 unassessed。'
    '自由正文中未绑定数量仍按 quantity_atoms 与 quantity_choices 核对，all 要核完，explicit_only 按命题选择。'
    '无量纲、百分比、百分点、假设、舍入和范围均按实际方法和数据适用性判断。无据数值、强推断或把情景当已验证预测须纠正或拒绝。'
    'professional_checks 仅核量化行动阈值、可靠性门槛或跨窗口算术，其他正文用空数组。观测值本身不成立为规则。'
    '按完整 shared_user_requests 分别核 result、operation、explanation、presentation，在对应 coverage 槽内给 obligation_checks。'
    '只有真实保留的正文、实际展示且适用的已核完整产品、或真实操作效果能支持各自义务。保留的原义务用 obligation_catalog 原槽。'
    '概念解释无需数据产品；数据任务未完成如实 missing。合法未知限原问题允许的边界，不能替代所需结果或操作。'
    '检查实际保留或纠偏后的正文与条件。旧答只按 inherited_answer 的原范围承接；候选关系依据实际测量及整步骤来源，无法支持时保未决。'
    '按实际版本、确认范围和未撤回原义务判定，禁止跨源偷换量纲、标签代观测、选择已拒单元或猜引用。'
    'wire_layout.shared_locations 标识的 $shared 取 shared_values 对应原值，part_ref 指 parts，response_contract 的 $ref 是 Draft7。'
)


def source_gap_products(requirement):
    """Closed intent bounds missing-proof references, without creating needs."""
    context=requirement.get('gap_context',{})
    if context.get('code')!='source_trust_unavailable':return []
    products=context.get('products',[])
    confirmed=requirement.get('necessary_scope')
    if not confirmed:return products
    from .requirements import _scope_subset
    return [product for product in products if any(
        _scope_subset(product['scope'],result['scope']) is not None
        for result in confirmed['results'])]


def review_evidence_refs(request, part):
    """The host requirement owns evidence; a prose citation is not a grant."""
    visible = {claim['id'] for claim in request['claims']}
    owned = [cid for req in request['requirements'] if req['id'] in part['requirement_ids']
             for cid in req.get('context_claim_ids', req['claim_ids']) if cid in visible]
    return list(dict.fromkeys(part['requirement_ids'] + part['claim_refs'] + owned
        + (part.get('support_refs', []) if part.get('kind') in AGGREGATE_KINDS else [])))


@dataclass(frozen=True)
class AuditSubmission:
    """Host-bound return value of the original single semantic request."""
    request_digest: str
    arguments: str


def coverage_slots(request):
    """Fixed structural slots bound before dispatch, never guessed from a return."""
    requests=[p for p in request['parts'] if p.get('kind')=='request']
    return {('request' if len(requests)==1 else 'request_'+str(i)):p
        for i,p in enumerate(requests)}


def decision_slots(request):
    if '_review_decisions' in request:return request['_review_decisions']
    return {'part_'+str(i):p for i,p in enumerate(request['parts']) if p.get('kind')!='request'}


def reference_slots(request):
    """A request-local dictionary; persisted proofs retain their exact identities."""
    if '_review_references' in request:return request['_review_references']
    identities = list(dict.fromkeys(ref for p in request['parts']
        for ref in review_evidence_refs(request, p)))
    return {'e'+str(i):ref for i,ref in enumerate(identities)}


def review_view(request):
    view=deepcopy(request)
    # Currentness and original delivery proofs are host-owned, as are receipt
    # proofs stripped by public_claim_target. The semantic view keeps the exact
    # accepted identity/outcome/obligations and all original prose and values.
    from .contracts import public_inherited_answer
    projected_requirements = set()
    def semantic_requirement(requirement):
        identity = id(requirement)
        if identity in projected_requirements:
            return
        projected_requirements.add(identity)
        if 'inherited_answer' in requirement:
            requirement['inherited_answer'] = public_inherited_answer(requirement['inherited_answer'])
        for name in ('answer_baseline', 'business_answer_baselines'):
            values = requirement.get(name, [])
            values = [values] if isinstance(values, dict) else values
            for baseline in values:
                for original in baseline.get('requirements', []):
                    semantic_requirement(original)
    for requirement in view['requirements']:
        semantic_requirement(requirement)
        from .review_contract import part_numeric_atoms, request_source_part
        requirement['request_quantities'] = part_numeric_atoms(request, request_source_part(requirement))
    for name in ('answer_baselines', 'business_history'):
        for baseline in view.get('answer_context', {}).get(name, []):
            for requirement in baseline.get('requirements', []):
                semantic_requirement(requirement)
    quantity_offers={}
    view['reference_slots']=reference_slots(request)
    slots={p['part_id']:slot for slot,p in decision_slots(request).items()}
    for part in view['parts']:
        if part['part_id'] in slots:part['decision_slot']=slots[part['part_id']]
        if request.get('schema')==AUDIT_REQUEST_SCHEMA and part.get('kind')=='text':
            part['professional_full_span']={'start':0,'end':len(part['text'])}
    if request.get('schema')==AUDIT_REQUEST_SCHEMA:
        from .review_contract import quantity_atoms,literal_evidence,curve_text,continuation_coverage_source,proposed_units
        from .answer_references import part_reference_catalog,public_reference_catalog
        from .review_quantities import quantity_offer
        from .review_sources import semantic_source_catalog
        for part in view['parts']:
            origin = continuation_coverage_source(request, part)
            if origin is not None:part['obligation_source'] = origin
            if part.get('request_root'):
                from .review_ranges import request_ranges, obligation_catalog
                part['request_ranges'] = request_ranges(part, atoms=part_numeric_atoms(request,part))
                if part.get('retained_obligations'):
                    part['obligation_catalog'] = obligation_catalog(part)
            if part.get('kind')=='text':
                from .review_contract import part_numeric_atoms
                part['professional_quantities'] = part_numeric_atoms(request, part)
                bindings,roles=literal_evidence(request,part)
                part['host_bindings']=bindings
                part['literal_roles']=roles
                part['semantic_source_slots']=list(semantic_source_catalog(request,part))
                part['review_units']=[{'id': u['id'], 'source': u['source']} for u in proposed_units(request,part)]
                # Professional structure/quantity selections are independent
                # of whether the main author already bound every body number.
                part['reference_catalog']=public_reference_catalog(part_reference_catalog(request,part))
                part['quantity_coverage'] = 'all' if curve_text(request, part) else 'explicit_only'
                if True:
                    part['quantity_atoms']=quantity_atoms(request,part)
                    if part['quantity_atoms']:
                        part['quantity_offer']=quantity_offer(request,part)
                        quantity_offers[part['part_id']]=part['quantity_offer']
                    for unit in part['review_units']:
                        span=unit['source']
                        unit['quantity_tokens']=[a['id'] for a in part['quantity_atoms']
                            if span['start']<=a['source']['start'] and a['source']['end']<=span['end']]
        from .review_rules import rule_catalog
        view['rule_catalog']=rule_catalog(request)
        shape_request=dict(request,parts=[dict(p,_quantity_offer=quantity_offers[p['part_id']])
            if p['part_id'] in quantity_offers else p for p in request['parts']])
        view['response_contract']=json_review_schema(request,shape_request=shape_request)
    return view


def reference_set_schema(request, allowed, *, required=False):
    return {'type':'object','additionalProperties':False,'maxProperties':128,
        'minProperties':1 if required else 0,
        'properties':{slot:{'const':True} for slot,ref in reference_slots(request).items() if ref in allowed}}


def audit_tool_definition(request):
    fragments, coverage = {}, {}
    slots={p['part_id']:slot for slot,p in coverage_slots(request).items()}
    fragments_by_id={p['part_id']:slot for slot,p in decision_slots(request).items()}
    for part in request['parts']:
        allowed = review_evidence_refs(request, part)
        variant={'type':'object', 'additionalProperties':False,
            'required':['disposition','reason','evidence_refs'], 'properties':{
                'disposition':{'enum':['accept','reject','unassessed']},
                'reason':{'type':'string','minLength':1,'maxLength':MAX_REASON_CHARS,'pattern':r'\S'},
                'evidence_refs':reference_set_schema(request, allowed, required=True)}}
        if request.get('schema') in {AUDIT_REQUEST_SCHEMA,LEGACY_PROFESSIONAL_SCHEMA} and part.get('kind') == 'text':
            variant['required'].append('professional_checks')
            variant['properties']['professional_checks'] = professional_check_schema(request, part)
        if part.get('kind') == 'request' and part.get('request_root'):
            variant['required'].append('obligation_checks')
            variant['properties']['obligation_checks'] = obligation_check_schema(part, request=request)
        if part.get('kind') == 'hypothesis':
            variant['required'] += ['relation', 'limitations']
            variant['properties'].update(relation={'enum': ['supported', 'refuted', 'contested', 'unresolved']},
                limitations={'type': 'array', 'maxItems': 32, 'items': {'type': 'string', 'minLength': 1, 'maxLength': 2000}})
        if request.get('schema')==AUDIT_REQUEST_SCHEMA:
            from .review_contract import quantity_atoms,unit_support_schema,unit_source_schema
            from .review_quantities import quantity_choice_schema
            from .review_sources import semantic_source_schema
            if part.get('kind')=='text':
                variant['required'].remove('evidence_refs')
                variant['properties'].pop('evidence_refs')
                variant['properties']['semantic_sources']=semantic_source_schema(request,part)
                if quantity_atoms(request,part):
                    variant['properties']['quantity_choices']=quantity_choice_schema(request,part)
                from .answer_references import run_schema
                correction = run_schema()
                correction['items']['oneOf'] = correction['items']['oneOf'][:2]
                variant['properties']['correction'] = correction
                unit=deepcopy(variant)
                unit['required'] += ['source','group']
                unit['properties'].update(source=unit_source_schema(request,part),
                    group={'type':'integer','minimum':0,'maximum':31})
                variant={'oneOf':[variant, {'type':'object','additionalProperties':False,'required':['units'],
                    'properties':{'units':{'type':'array','minItems':1,'maxItems':32,'items':unit}}}]}
            if part.get('request_root'):
                variant['required'].remove('evidence_refs')
                variant['properties'].pop('evidence_refs')
                variant['properties']['obligation_checks']['items']['properties']['support_units']=unit_support_schema(request,part)
        if part.get('kind') == 'request':
            variant['description']='对应输入parts中coverage_slot='+slots[part['part_id']]+'的原请求覆盖。'
            if part.get('request_root'):
                variant['description'] += 'obligation_checks须置于本对象内，与disposition/reason/evidence_refs同级。'
            coverage[slots[part['part_id']]] = variant
        else:
            fragments[fragments_by_id[part['part_id']]] = variant
    return {'name':AUDIT_CHANNEL,
        'description':'提交本次开放内容裁决和原请求覆盖；定向纠偏限开放文字和当前已核引用。',
        'parameters':{'type':'object','additionalProperties':False,'required':['decisions','coverage'],
            'properties':{'coverage':{'type':'object','additionalProperties':False,
                'required':list(coverage),'properties':coverage},
                'decisions':{'type':'object','additionalProperties':False,
                    'required':list(fragments),'properties':fragments}}}}


def professional_check_schema(request, part):
    if request.get('schema') == AUDIT_REQUEST_SCHEMA:
        from .review_professional import check_schema
        return check_schema(request, part)
    return _legacy_professional_check_schema(request, part)


def require_professional_checks(request, part, raw_checks, disposition):
    if request.get('schema') == AUDIT_REQUEST_SCHEMA:
        from .review_professional import require_checks
        return require_checks(request, part, raw_checks, disposition)
    return _legacy_require_professional_checks(request, part, raw_checks, disposition)


def _legacy_professional_check_schema(request, part):
    """Current text contract; historical captured requests remain read-only."""
    allowed=set(review_evidence_refs(request, part))
    slots=reference_slots(request)
    def reference_type(identities):
        aliases=[slot for slot,ref in slots.items() if ref in allowed and ref in identities]
        return {'type':'string','enum':aliases} if aliases else {'not':{}}
    origin={'type':'object','additionalProperties':False,'required':['start','end'],
        'properties':{'start':{'type':'integer','minimum':0},'end':{'type':'integer','minimum':1}}}
    source=deepcopy(origin)
    for field in source['properties'].values():field['maximum']=len(part['text'])
    path={'type':'array','maxItems':16,'items':{'oneOf':[
        {'type':'integer','minimum':0},{'type':'string','minLength':1,'maxLength':128}]}}
    product={'type':'object','additionalProperties':False,'required':['kind','ref','path'],
        'properties':{'kind':{'const':'current_product'},
            'ref':reference_type({c['id'] for c in request['claims']}),'path':path}}
    rule={'type':'object','additionalProperties':False,'required':['kind','ref'],
        'properties':{'kind':{'const':'user_rule'},
            'ref':reference_type(set(part['requirement_ids'])),'source':origin,'path':path},
        'oneOf':[{'required':['source'],'not':{'required':['path']}},
                 {'required':['path'],'not':{'required':['source']}}]}
    from .review_rules import rule_catalog
    origins=rule_catalog(request) if request.get('schema')==AUDIT_REQUEST_SCHEMA else {}
    additional=[{'type':'object','additionalProperties':False,'required':['kind','ref'],
        'properties':{'kind':{'const':kind},'ref':{'enum':[k for k,v in origins.items() if v['kind']==kind]}}}
        for kind in ('project_rule','method_condition') if any(v['kind']==kind for v in origins.values())]
    origin_schema={'oneOf':[rule]+additional} if additional else rule
    base={'source':source}
    ordinary={'type':'object','additionalProperties':False,'required':['source','kind','verdict'],
        'properties':dict(base,kind={'const':'other_content'},verdict={'const':'semantic_only'})}
    threshold={'type':'object','additionalProperties':False,
        'required':['source','kind','threshold','basis','asserted_as','verdict'],
        'properties':dict(base,kind={'const':'action_threshold'},
            threshold={'type':'object','additionalProperties':False,'required':['unit'],
                'oneOf':[{'required':['value'],'not':{'anyOf':[{'required':['lower']},{'required':['upper']}]}},
                         {'required':['lower','upper'],'not':{'required':['value']}}],
                'properties':{'value':{'type':'number'},'lower':{'type':'number'},'upper':{'type':'number'},
                              'unit':{'type':['string','null'],'minLength':1,'maxLength':128}}},
            rule_origin=origin_schema, asserted_as={'enum':['applicable_rule','illustration']},
            verdict={'enum':['supported','invalid','unassessed']},
            basis={'oneOf':[rule,product,*additional,
                {'type':'object','additionalProperties':False,'required':['kind','label'],
                    'properties':{'kind':{'const':'explicit_example'},'label':source}},
                {'type':'object','additionalProperties':False,'required':['kind'],
                    'properties':{'kind':{'const':'unsupported'}}}]} )}
    from data_agent.tools.eda import constant_window_relation_schema
    arithmetic={'type':'object','additionalProperties':False,
        'required':['source','kind','basis','premises','verdict'],
        'properties':dict(base,kind={'const':'window_arithmetic'},basis=product,
            premises=constant_window_relation_schema(),verdict={'enum':['supported','invalid','unassessed']})}
    quantity={'type':'object','additionalProperties':False,
        'required':['source','kind','inputs','operation','result','result_unit','display_decimals','asserted_as','scale_binding','verdict'],
        'properties':dict(base,kind={'const':'curve_quantity'},
            inputs={'type':'array','minItems':1,'maxItems':2,'items':product},
            operation={'enum':['raw','difference','ratio','percent_change','percentage_point_change','percentage_display']},
            result={'type':'number'},result_unit={'enum':['raw','ratio','percent','percentage_points']},
            display_decimals={'type':'integer','minimum':0,'maximum':8},
            asserted_as={'enum':['factual','hypothetical']},
            scale_binding={'enum':['current','assume_fraction','assume_percentage_points']},label=source,
            verdict={'enum':['supported','invalid','unassessed']})}
    return {'type':'array','minItems':1,'maxItems':32,'items':{'oneOf':[ordinary,threshold,arithmetic,quantity]}}


def _professional_span(value, original):
    if (not isinstance(value,dict) or set(value)!={'start','end'}
            or type(value['start']) is not int or type(value['end']) is not int
            or not 0<=value['start']<value['end']<=len(original)):
        raise ContractError('audit_professional_source','专业依据没有定位非空的原文区间。')
    quoted=original[value['start']:value['end']]
    if not quoted.strip():
        raise ContractError('audit_professional_source','空白不能作为专业命题或依据标签。')
    return quoted


def _professional_value(value, path):
    """Only dictionary/list traversal, never attributes or expression evaluation."""
    for key in path:
        if isinstance(value,dict) and isinstance(key,str) and key in value:
            value=value[key]
        elif isinstance(value,list) and type(key) is int and 0<=key<len(value):
            value=value[key]
        else:
            raise ContractError('audit_professional_path','专业依据路径不在实际原对象中。')
    return value


def _professional_product(request, part, basis):
    ref=basis['ref']
    allowed=set(review_evidence_refs(request, part))
    claim=next((c for c in request['claims'] if c['id']==ref and ref in allowed),None)
    if claim is None or claim.get('target',{}).get('completion_gap') or claim.get('value') is None:
        raise ContractError('audit_professional_basis','专业依据须为本片段允许的当前完整产品，不能借历史或背景目录授信。')
    return claim,_professional_value(claim['value'],basis['path'])


def _threshold_values(threshold):
    from math import isfinite
    values=[threshold['value']] if 'value' in threshold else [threshold['lower'],threshold['upper']]
    if any(type(v) not in (int,float) or not isfinite(v) for v in values) or len(values)==2 and values[0]>values[1]:
        raise ContractError('audit_threshold_value','门槛须为有限数或有序完整区间。')
    return values


def _professional_rule_origin(request,part,basis,threshold):
    if basis.get('kind') in {'project_rule','method_condition'}:
        from .review_rules import resolve_rule_origin
        return resolve_rule_origin(request,basis,threshold)
    requirement=next((r for r in request['requirements'] if r['id']==basis['ref']
        and r['id'] in part['requirement_ids']),None)
    if requirement is None:
        raise ContractError('audit_threshold_origin','阈值原规则不属于本片段的有效原请求。')
    if 'source' in basis:
        original=requirement.get('source_request','');quote=_professional_span(basis['source'],original)
        return {'requirement_id':requirement['id'],'source_turn':requirement['source_turn'],
            'source_sha256':digest(original),'source':basis['source'],'original_text_sha256':digest(quote)}
    path=basis['path']
    if (len(path)<5 or path[0]!='results' or type(path[1]) is not int
            or path[2:4]!=['scope','parameters'] or not requirement.get('necessary_scope')):
        raise ContractError('audit_threshold_origin','阈值须绑定原已确认业务范围的参数路径。')
    value=_professional_value(requirement['necessary_scope'],path)
    expected=threshold['value'] if 'value' in threshold else [threshold['lower'],threshold['upper']]
    if value!=expected or isinstance(value,bool):
        raise ContractError('audit_threshold_value','阈值不等于原已确认业务参数。')
    return {'requirement_id':requirement['id'],'confirmed_scope_path':path,'value':value,
            'confirmed_scope_sha256':digest(encode(requirement['necessary_scope']))}


def _curve_quantity_proof(request,part,check,references):
    from decimal import Decimal, localcontext
    from data_agent.agent.evidence_contracts import validate_derived_measurements
    operands=[];claims=[];bindings=[]
    for raw in check['inputs']:
        basis=deepcopy(raw);basis['ref']=references[basis['ref']]
        claim,value=_professional_product(request,part,basis)
        kind=claim.get('target',{}).get('business_product',{}).get('kind')
        path=basis['path'];field='y' if kind=='series' else 'value' if kind=='scenario' else None
        if (claim['target'].get('tool')!='curve_fitting' or field is None or len(path)!=2
                or type(path[0]) is not int or path[1]!=field or type(value) not in (int,float)):
            raise ContractError('audit_curve_operand','曲线数量须绑定原series观测或scenario值的精确路径。')
        number=Decimal(str(value))
        if not number.is_finite():raise ContractError('audit_curve_operand','曲线数量不是有限数。')
        row=claim['value'][path[0]]
        if kind=='scenario' and (row.get('status')!='unvalidated' or row.get('validation')!='none'):
            raise ContractError('audit_curve_operand','外推情景不能升级为验证预测。')
        operands.append(number);claims.append(claim)
        bindings.append({'claim_id':claim['id'],'value_path':path,'value':value,
            'coordinate':deepcopy(row),'scope':deepcopy(claim['scope']),
            'public_claim_sha256':digest(encode(claim))})
    op=check['operation'];arity=1 if op in {'raw','percentage_display'} else 2
    if len(operands)!=arity or len({c['id'] for c in claims})!=1:
        raise ContractError('audit_curve_operand','本次曲线运算须来自同一已核完整产品及正确操作数数目。')
    claim=claims[0];scale=claim['target'].get('curve_scale_binding',{})
    source_unit=claim['target'].get('source_unit_proof',{})
    if not scale and source_unit.get('verified') is True and claim.get('unit') in {'proportion','percent'}:
        scale={'unit':claim['unit'],'source_unit_proof':deepcopy(source_unit)}
    unit=scale.get('unit')
    actual=unit in {'proportion','percent'}
    hypothetical=check['asserted_as']=='hypothetical'
    if hypothetical:
        if 'label' not in check:raise ContractError('audit_curve_scale','条件尺度须有原文明示假设。')
        label=_professional_span(check['label'],part['text'])
        unit={'assume_fraction':'proportion','assume_percentage_points':'percent'}.get(check['scale_binding'])
        if unit is None:raise ContractError('audit_curve_scale','假设尺度须明确其假设而非授事实。')
    elif check['scale_binding']!='current':
        raise ContractError('audit_curve_scale','事实数量不能借假设尺度。')
    if op in {'percentage_point_change','percentage_display'} and unit not in {'proportion','percent'}:
        raise ContractError('audit_curve_scale','百分比或百分点的实际尺度尚未核定。')
    output={'raw':'raw','difference':'raw','percent_change':'percent',
            'percentage_point_change':'percentage_points','percentage_display':'percent'}.get(op)
    if op=='ratio':output=check['result_unit'] if check['result_unit'] in {'ratio','percent'} else None
    if check['result_unit']!=output:raise ContractError('audit_curve_unit','运算与所报单位不一致。')
    with localcontext() as ctx:
        ctx.prec=50
        if op in {'raw','percentage_display'}:
            expected=operands[0]*(100 if op=='percentage_display' and unit=='proportion' else 1)
        else:
            kernel=op if op!='percentage_point_change' or unit=='proportion' else 'difference'
            # percentage-point change is B-A; difference's original order is A-B.
            values=list(reversed(operands)) if op=='percentage_point_change' and unit=='percent' else operands
            rows=[{'id':str(i),'value':str(v),'unit':claim.get('unit'),
                'data_identity':claim['id'],'population_scope':claim['scope'].get('population',''),
                'time_scope':claim['scope'].get('time_scope','')} for i,v in enumerate(values)]
            result=validate_derived_measurements([{'operation':kernel,'operand_refs':['0','1'],'result':'0'}],rows)
            if result.ok:expected=Decimal(result.record['derived_measurements'][0]['result'])
            elif result.error_type=='derived_result_mismatch':expected=Decimal(result.details['expected'])
            else:raise ContractError('audit_curve_arithmetic',result.message)
            if op=='ratio' and output=='percent':expected*=100
        rounded=expected.quantize(Decimal(1).scaleb(-check['display_decimals']))
        if not Decimal(str(check['result'])).is_finite() or Decimal(str(check['result']))!=rounded:
            raise ContractError('audit_curve_arithmetic','显示值与原封闭算术及明确显示精度不一致。')
    return {'status':'illustrative' if hypothetical else 'arithmetic_supported',
        'bindings':bindings,'operation':op,'exact_result':str(expected),'displayed_result':str(rounded),
        'result_unit':output,'actual_scale_verified':actual,'scale_binding':deepcopy(scale),
        'authority':'hypothetical_only' if hypothetical else 'current_curve_arithmetic_only',
        'scenario_is_observed':False if claim['target']['business_product']['kind']=='scenario' else None}


def _legacy_require_professional_checks(request, part, raw_checks, disposition):
    from jsonschema import Draft7Validator
    schema=professional_check_schema(request,part)
    if request.get('schema')==AUDIT_REQUEST_SCHEMA:schema['minItems']=0
    errors=list(Draft7Validator(schema).iter_errors(raw_checks))
    if errors:
        raise ContractError('audit_professional_contract','专业核对字段、原文或本次引用不符合合同。',
                            path=['professional_checks']+list(errors[0].absolute_path))
    # Whole text coverage is explicit. An empty list or a supported subset does
    # not silently certify the remaining content. Classification still belongs
    # to this one semantic review; ordinary content gains no mathematical proof.
    cursor=0
    coverage_checks=raw_checks if request.get('schema')!=AUDIT_REQUEST_SCHEMA else []
    for check in sorted(coverage_checks,key=lambda row:row['source']['start']):
        span=check['source']
        _professional_span(span,part['text'])
        if span['start']<cursor or part['text'][cursor:span['start']].strip():
            raise ContractError('audit_professional_coverage','专业核对重叠或遗漏原片段正文。')
        cursor=span['end']
    if request.get('schema')!=AUDIT_REQUEST_SCHEMA and part['text'][cursor:].strip():
        raise ContractError('audit_professional_coverage','专业核对遗漏原片段尾段。')
    references=reference_slots(request)
    proofs=[]
    for raw in raw_checks:
        check=deepcopy(raw)
        proof={'source':check['source'],'kind':check['kind'],'review_verdict':check['verdict'],
               'source_text_sha256':digest(_professional_span(check['source'],part['text']))}
        if check['kind']=='other_content':
            proof.update(status='semantic_only',authority='original_single_semantic_review')
            proofs.append(proof)
            continue
        if check['kind']=='curve_quantity':
            proof.update(_curve_quantity_proof(request,part,check,references))
            proofs.append(proof)
            continue
        basis=check['basis']
        if 'ref' in basis:basis['ref']=references.get(basis['ref'],basis['ref'])
        if check['kind']=='window_arithmetic':
            claim,item=_professional_product(request,part,basis)
            if claim.get('target',{}).get('tool')!='compare_periods':
                raise ContractError('audit_window_arithmetic','条件窗口算术只消费原比较产品。')
            from data_agent.tools.eda import check_constant_window_relation
            periods=strict_loads(claim['scope']['time_scope'],max_bytes=4096)
            result=check_constant_window_relation(item,periods,check['premises'])
            proof.update(status='arithmetic_supported' if result['status']=='supported' else result['status'],
                binding={'claim_id':claim['id'],'value_path':basis['path'],
                    'public_claim_sha256':digest(encode(claim)),'scope':deepcopy(claim['scope'])},
                conditional_arithmetic=result)
        else:
            threshold=check['threshold']
            values=_threshold_values(threshold)
            proof['threshold']=deepcopy(threshold)
            proof['asserted_as']=check['asserted_as']
            if basis['kind']=='unsupported':
                proof.update(status='unassessed',authority='none')
            elif basis['kind']=='explicit_example':
                label=_professional_span(basis['label'],part['text'])
                proof.update(status='illustrative' if check['asserted_as']=='illustration' else 'invalid',
                    binding={'label':basis['label'],'label_sha256':digest(label)},authority='example_only')
            elif basis['kind']=='current_product':
                claim,value=_professional_product(request,part,basis)
                if type(value) not in (int,float) or values!=[value] or claim['unit']!=threshold['unit']:
                    raise ContractError('audit_threshold_value','量化门槛与原产品值或单位不一致。')
                proof.update(status='checked_value',binding={'claim_id':claim['id'],
                    'value_path':basis['path'],'value':value,'unit':claim['unit'],
                    'scope':deepcopy(claim['scope']),'public_claim_sha256':digest(encode(claim))})
            else:
                binding=_professional_rule_origin(request,part,basis,threshold)
                proof.update(status='source_bound_semantic',binding=binding,
                    authority='original_rule_binding; meaning remains single semantic review')
        if check['kind']=='action_threshold' and check['asserted_as']=='applicable_rule' and proof['status']=='checked_value':
            origin=check.get('rule_origin')
            if origin is None:proof.update(status='unassessed',authority='value_without_rule')
            else:
                origin=deepcopy(origin);origin['ref']=references.get(origin['ref'],origin['ref'])
                proof['rule_origin']=_professional_rule_origin(request,part,origin,threshold)
        proofs.append(proof)
    if disposition=='accept':
        bad=next((p for p in proofs if p['status'] in {'invalid','unassessed'}
                  or p['kind']!='other_content' and p['review_verdict']!='supported'),None)
        if bad is not None:
            exc=ContractError('audit_window_arithmetic' if bad['kind']=='window_arithmetic'
                else 'audit_threshold_basis','片段存在无依据门槛或未成立的条件算术，不能按accept发表。')
            exc.professional_proofs=proofs
            raise exc
    return proofs


def obligation_check_schema(part, *, request=None):
    schema = {'type': 'array', 'maxItems': 128, 'items': {
        'type': 'object', 'additionalProperties': False,
        'required': ['source', 'kind', 'outcome', 'support_refs', 'reason'],
        'properties': {
            'source': {'type': 'object', 'additionalProperties': False,
                'required': ['start', 'end'], 'properties': {
                    'start': {'type': 'integer', 'minimum': 0, 'maximum': len(part['text'])},
                    'end': {'type': 'integer', 'minimum': 1, 'maximum': len(part['text'])}}},
            'kind': {'enum': ['result', 'operation', 'explanation', 'presentation'],
                'description': '按原义务与既有动作/效果合同选类，不按动词、工具名或现有effects有无分类。result=数据计算/比较/检验结果，须实际发表已核产品；operation=原本要求的实际动作/效果，可含只读动作，缺当前同义务effect仍不满足，不得改类绕过；explanation=定义/方法/解释/条件建议/边界；presentation=呈现要求。内部读源/可选保存不增原义务，模型手算不自授checked。'},
            'outcome': {'enum': ['satisfied', 'legitimate_unknown', 'missing']},
            'support_refs': (reference_set_schema(request, part.get('support_refs', [])) if request is not None
                else {'type': 'array', 'maxItems': 128, 'uniqueItems': True,
                    'items': {'type': 'string', 'enum': part.get('support_refs', [])}}),
            'reason': {'type': 'string', 'minLength': 1, 'maxLength': MAX_REASON_CHARS}}}}
    anchors = part.get('retained_obligations', [])
    if anchors:
        schema['minItems'] = schema['maxItems'] = len(anchors)
        schema['items']['allOf'] = [{'oneOf': [
            {'properties':{'source':{'const':anchor['source']},'kind':{'const':anchor['kind']}}}
            for anchor in anchors]}]
    if request is not None and request.get('schema') == AUDIT_REQUEST_SCHEMA:
        from .review_ranges import range_schema, request_ranges, obligation_catalog
        item = schema['items']
        if anchors:
            item.pop('allOf', None)
            item['required'] = [key for key in item['required'] if key not in {'source', 'kind'}] + ['obligation_id']
            item['properties'].pop('source')
            item['properties'].pop('kind')
            item['properties']['obligation_id'] = {'enum': list(obligation_catalog(part))}
        else:
            item['required'].remove('source')
            from .review_contract import part_numeric_atoms
            item['properties']['source'] = range_schema(part['text'], request_ranges(part, atoms=part_numeric_atoms(request,part)))
    return schema


def require_obligation_checks(request, part, decision, parts, decisions):
    from jsonschema import Draft7Validator
    checks = decision['obligation_checks']
    anchors = part.get('retained_obligations', [])
    if anchors:
        # A style audit checks the retained old task, not a new denominator.
        # Outcome and current support still pass all original checks below.
        expected = [encode(anchor) for anchor in anchors]
        actual = [encode({k:check[k] for k in ('source','kind')}) for check in checks]
        if len(actual) != len(expected) or sorted(actual) != sorted(expected):
            raise ContractError('audit_obligation_origin','纯改写不能重分类、遗漏或增添原接受对象的必要义务。')
    errors = list(Draft7Validator(obligation_check_schema(part)).iter_errors(checks))
    if errors:
        raise ContractError('audit_obligations', '原义务核对的原文、范围或引用不符合本次合同。')
    if decision['disposition'] != 'accept':
        return
    if not checks:
        raise ContractError('audit_obligations', '原请求覆盖缺少原义务核对。')
    remaining = part.get('unsettled_ranges', [])
    if remaining:
        # A successful check for one span cannot hide an untouched duty.
        intervals = sorted((row['source']['start'], row['source']['end']) for row in checks)
        for span in remaining:
            start, end = span['source']['start'], span['source']['end']
            cursor = start
            for a, b in intervals:
                if start <= a <= cursor and cursor < b <= end:
                    cursor = b
            if cursor != end:
                raise ContractError('audit_obligation_missing', '原请求仍有未核定的剩余原文区间。')
            if span.get('kind') == 'explanation':
                scoped = [row for row in checks if start <= row['source']['start']
                          < row['source']['end'] <= end]
                if any(row['kind'] != 'explanation' for row in scoped):
                    raise ContractError('audit_obligation_origin', '原解释或建议不能重分类为计算或执行。')
                accepted_purposes = {parts[ref].get('purpose') for row in scoped
                                     for ref in row['support_refs'] if ref in parts
                                     and decisions[ref]['disposition'] == 'accept'}
                if not set(span.get('purposes', ())) <= accepted_purposes:
                    raise ContractError('audit_obligation_support', '原解释或建议缺少实际保留的对应正文。')
    for check in checks:
        if check['source']['start'] >= check['source']['end']:
            raise ContractError('audit_obligation_source', '原义务必须定位非空原文区间。')
        if 'unsettled_ranges' in part and not any(
                span['source']['start'] <= check['source']['start'] < check['source']['end'] <= span['source']['end']
                for span in part['unsettled_ranges']):
            raise ContractError('audit_obligation_source', '语义审核只能核本次未决原文，不重判宿主已核交付。')
        support = check['support_refs']
        if check['outcome'] == 'missing' or not support:
            raise ContractError('audit_obligation_missing', '原必要义务仍有缺失或没有保留交付支持。')
        if any(ref in parts and (parts[ref]['kind'] not in {'text', 'hypothesis'}
                or decisions[ref]['disposition'] != 'accept') for ref in support):
            raise ContractError('audit_obligation_support', '原义务引用了被拒或未核内容。')
        inline_products = set()
        if request.get('schema') == AUDIT_REQUEST_SCHEMA:
            from .answer_references import validate_host_bindings, selected_inline_claim_refs
            for ref in support:
                if ref in parts and parts[ref]['kind'] == 'text' and decisions[ref]['disposition'] == 'accept':
                    retained = dict(parts[ref], host_bindings=decisions[ref].get('host_bindings', []))
                    inline_products.update(selected_inline_claim_refs(validate_host_bindings(request, retained)))
            if not inline_products.issubset(set(review_evidence_refs(request, part))):
                raise ContractError('audit_obligation_support', '正文引用的完整产品不属于该原义务允许范围。')
        supported_products = [c for c in request['claims'] if c['id'] in set(support) | inline_products]
        from .contracts import claim_is_result_product
        owners = [r for r in request['requirements'] if r['id'] in part['requirement_ids']]
        products = [c for c in supported_products if any(claim_is_result_product(c, r) for r in owners)]
        unavailable = {product['id'] for requirement in request.get('requirements', [])
            if requirement['id'] in part['requirement_ids']
            for product in requirement.get('gap_context',{}).get('products',[])}
        if check['kind']=='result' and check['outcome']=='satisfied' and unavailable.intersection(set(support) | inline_products):
            raise ContractError('audit_obligation_result', '必要结果引用了不可核来源产品；辅助成功不能代替缺失证明。')
        hypothesis_results = [parts[ref] for ref in support if ref in parts and parts[ref]['kind']=='hypothesis']
        if check['kind']=='result' and check['outcome']=='satisfied':
            for hypothesis in hypothesis_results:
                relation = decisions[hypothesis['part_id']]
                evidence = set(relation['evidence_refs']) & set(hypothesis['claim_refs'])
                measurements = [c for c in request['claims'] if c['id'] in evidence]
                if (relation.get('relation') not in {'supported','refuted'} or not measurements
                        or any(c.get('target',{}).get('completion_gap') or c.get('value') is None for c in measurements)):
                    raise ContractError('audit_obligation_result', '必要关系结果仍未决、无当前测量或引用了未完成方法；辅助事实不能提升其证明等级。')
        if check['kind'] == 'result' and check['outcome'] == 'satisfied' and not (
                products or hypothesis_results or any(artifact['id'] in support
                    for artifact in request.get('answer_context', {}).get('artifacts', []))):
            raise ContractError('audit_obligation_result', '必要结果须有实际发表的已核产品；解释或业务登记不代替计算结果。')
        if check['kind'] == 'result' and check['outcome'] == 'satisfied' and (any(
                c.get('target', {}).get('completion_gap') or c.get('value') is None for c in supported_products)
                or any(a['id'] in support and a.get('target',{}).get('completion_gap')
                    for a in request.get('answer_context',{}).get('artifacts',[]))):
            raise ContractError('audit_obligation_result', '必要结果支持引用含未完成产品，其他辅助事实不能提升其证明等级。')
        effects = [effect for effect in request.get('answer_context',{}).get('effects',[])
                   if effect['id'] in support]
        if check['kind']=='operation' and check['outcome']=='satisfied' and (
                not effects or any(effect.get('completion_gap') for effect in effects)):
            raise ContractError('audit_obligation_operation', '必要操作须有当前已核完整效果；辅助成功不能提升同集合中的未完成效果，说明或建议不代替执行。')
        if check['outcome'] == 'legitimate_unknown' and check['kind'] == 'operation':
            raise ContractError('audit_obligation_missing', '未知说明不能代替必要操作效果。')


@dataclass(frozen=True, eq=False)
class ReviewFrame:
    request_digest: str
    purpose: str = 'publication_review'


def review_frame(request):
    if request.get('schema') != AUDIT_REQUEST_SCHEMA:
        raise ContractError('audit_request_version', '当前审核帧不接受历史请求。')
    return ReviewFrame(digest(encode(request)))


request_frame = review_frame


def admit_review(request, response, *, expected_frame=None):
    """Admit only a body returned within the exact locally captured call frame."""
    if request.get('schema') != AUDIT_REQUEST_SCHEMA:
        raise ContractError('audit_request_version', '当前审核入口不接受历史请求版本。')
    if (type(expected_frame) is not ReviewFrame or expected_frame.purpose != 'publication_review'
            or expected_frame.request_digest != digest(encode(request))
            or getattr(response, 'request_frame', None) is not expected_frame
            or getattr(response, 'request_purpose', None) != 'publication_review'):
        raise ContractError('audit_identity', '审核响应未绑定本次实际宿主请求帧。')
    if getattr(response, 'tool_calls', []) or getattr(response, 'finish_reason', 'stop') != 'stop':
        raise ContractError('typed_audit_required', '本次审核只接受预先声明的JSON命令对象。')
    raw = getattr(response, 'text', None)
    value = strict_loads(raw, max_bytes=MAX_AUDIT_BYTES)
    fields(value, {'command', 'decisions', 'coverage'})
    if value['command'] != AUDIT_CHANNEL:
        raise ContractError('invalid_fields', '审核命令不符合预先声明。')
    return AuditSubmission(expected_frame.request_digest, raw)


def _resolve_references(value, slots):
    if not isinstance(value,dict) or len(value)>128 or any(k not in slots or v is not True for k,v in value.items()):
        raise ContractError('audit_evidence', '审核证据须选择本次宿主字典中的集合槽位。')
    return [slots[k] for k in value]


def _audit_document(response):
    """Read historical envelopes only; the executable path never calls this."""
    if not isinstance(response, str):
        return strict_loads(encode(response), max_bytes=MAX_AUDIT_BYTES)
    if len(response.encode("utf-8")) > MAX_AUDIT_BYTES:
        raise ContractError("protocol_size", "审核响应超过大小上限。")
    # Only the complete, single JSON fence is a transport envelope. Never
    # extract a JSON-looking substring from prose or repair its contents.
    raw = response.strip()
    opener = "```json\r\n" if raw.startswith("```json\r\n") else "```json\n"
    if raw.startswith(opener) and raw.endswith("\n```"):
        raw = raw[len(opener):-len("\n```")]
    return strict_loads(raw, max_bytes=MAX_AUDIT_BYTES)


def review_parts(request, auditor):
    fallback = {part["part_id"]:{"disposition":"unassessed","reason":"开放片段审核不可用。"}
                for part in request["parts"]}
    if auditor is None:
        return fallback, "unavailable"
    unit_split={}
    from .live_review import PROTOCOL
    live = request.get('wire_protocol') == PROTOCOL
    try:
        if request.get('schema') not in {AUDIT_REQUEST_SCHEMA, LEGACY_PROFESSIONAL_SCHEMA}:
            raise ContractError('audit_request_version', '历史版本仅保留原件诊断，不作为当前审核回退。')
        response = auditor(deepcopy(request))
        if not isinstance(response, AuditSubmission):
            raise ContractError('typed_audit_required', '审核返回不是本次typed通道的宿主绑定。')
        if response.request_digest != digest(encode(request)):
            raise ContractError("audit_identity", "审核快照或草案身份不一致。")
        response = strict_loads(response.arguments, max_bytes=MAX_AUDIT_BYTES)
        if request.get('schema') == AUDIT_REQUEST_SCHEMA:
            fields(response, {'command','decisions','coverage'})
            if response['command'] != AUDIT_CHANNEL:
                raise ContractError('audit_identity', '宿主绑定返回的命令不是本次审核。')
            response = {k: response[k] for k in ('decisions', 'coverage')}
            if live:
                from .live_review import prepare_decisions
                request, response = prepare_decisions(request, response)
            elif 'wire_protocol' in request:
                raise ContractError('audit_request_version', '历史在线审核仅供原件诊断。')
            else:
                from .review_contract import prepare_units
                request, response, unit_split, _ = prepare_units(request, response)
        else:
            from .review_contract import return_schema
            fields(response, {'schema','command','request_digest','decisions','coverage'})
            if (response['schema'] != return_schema(request) or response['command'] != AUDIT_CHANNEL
                    or response['request_digest'] != digest(encode(request))):
                raise ContractError('audit_identity', '历史诊断返回与原请求身份不一致。')
            response = {k: response[k] for k in ('decisions','coverage')}
            unit_split = {}
        fallback={p['part_id']:{'disposition':'unassessed','reason':'开放片段审核不可用。'} for p in request['parts']}
        parts = {part["part_id"]:part for part in request["parts"]}
        decisions = response["decisions"]
        coverage = response['coverage']
        if not isinstance(coverage,dict):
            raise ContractError('audit_coverage','请求覆盖须按宿主目录固定槽位返回。')
        if not isinstance(decisions,dict) or len(decisions)>len(parts):
            raise ContractError("audit_decisions", "审核 decision 数量无效。")
        result, seen, invalid = dict(fallback), set(), set()
        malformed = False
        unlocated = []
        rows = []
        fragments=decision_slots(request)
        for slot,row in decisions.items():
            if slot not in fragments or not isinstance(row,dict) or 'part_id' in row:
                malformed=True
                unlocated.append({'code':'audit_part_ref','reason':'审核片段槽位或归属无效。',
                    'path':['decisions',slot],'part_id':None,'phase':'audit','submitted_decision':deepcopy(row)})
                continue
            rows.append((dict(row,part_id=fragments[slot]['part_id']),False))
        references=reference_slots(request)
        slots=coverage_slots(request)
        for slot, row in coverage.items():
            if slot not in slots or not isinstance(row,dict) or 'part_id' in row:
                malformed = True
                unlocated.append({'code':'audit_coverage_ref','reason':'请求覆盖槽位或归属无效。',
                    'path':['coverage',slot],'part_id':None,'phase':'audit','submitted_decision':deepcopy(row)})
                continue
            rows.append((dict(row,part_id=slots[slot]['part_id']), True))
        for index,(row,coverage_row) in enumerate(rows):
            pid = row.get("part_id") if isinstance(row,dict) else None
            if not isinstance(pid,str) or pid not in parts or (parts[pid].get('kind')=='request') != coverage_row:
                malformed = True
                unlocated.append({'code':'audit_part_ref','reason':'审核引用未知片段。',
                    'path':['decisions',index,'part_id'],'part_id':None,'phase':'audit','submitted_decision':deepcopy(row)})
                continue
            if pid in seen:
                invalid.add(pid)
                result[pid] = _failed(fallback[pid],ContractError('duplicate_audit_part','审核片段裁决重复。'),['decisions',index,'part_id'])
                continue
            seen.add(pid)
            try:
                part = parts[pid]
                current_text = request.get('schema') == AUDIT_REQUEST_SCHEMA and part.get('kind') == 'text'
                if pid in request.get('_review_preparation_errors',{}):
                    e=request['_review_preparation_errors'][pid]
                    raise ContractError(e['code'],e['reason'],path=e.get('path',[]))
                fields(row,{"part_id","disposition","reason"}
                    | ({'semantic_sources'} if current_text and not live else {'evidence_refs'})
                    | ({'obligation_checks'} if part.get('request_root') else set())
                    | ({'professional_checks'} if not live and part.get('kind')=='text' else set())
                    | ({'relation', 'limitations'} if part.get('kind') == 'hypothesis' else set()),
                    {'quantity_bindings', 'correction'} if current_text and not live else set())
                correction = None
                corrected = request.get('_review_corrections', {}).get(pid)
                if corrected is None and current_text and 'correction' in row:
                    if row['disposition'] != 'accept' or row['quantity_bindings'] or row['professional_checks']:
                        raise ContractError('audit_correction', '纠偏须是本次接受的开放文字，原文数量位置不能用于纠偏后文字。')
                    from .review_contract import compile_correction
                    corrected = compile_correction(request, part, row['correction'])
                if corrected is not None:
                    correction = {'text': corrected['text'], 'original_sha256': digest(part['text']),
                                  'source': deepcopy(part.get('text_origin') or {'part_id': pid,
                                                'start': 0, 'end': len(part['text'])})}
                    part = corrected
                if current_text and not live:
                    from .review_sources import select_semantic_sources
                    evidence_refs = select_semantic_sources(request, part, row['semantic_sources'])
                else:
                    evidence_refs = _resolve_references(row["evidence_refs"], references)
                if not set(evidence_refs).issubset(set(review_evidence_refs(request, part))):
                    raise ContractError("audit_evidence", "审核引用了当前片段以外的证据。")
                if (not isinstance(row["disposition"],str) or row["disposition"] not in {"accept","reject","unassessed"}
                        or not current_text and not evidence_refs):
                    raise ContractError("audit_disposition", "审核裁决缺少定位依据。")
                try:
                    reason = text(row["reason"],limit=MAX_REASON_CHARS)
                except ContractError as exc:
                    exc.path = ['reason']
                    raise
                if pid not in invalid:
                    result[pid] = {"disposition":row["disposition"],"reason":reason,
                                   "evidence_refs":evidence_refs}
                    if request.get('schema') in {AUDIT_REQUEST_SCHEMA,LEGACY_PROFESSIONAL_SCHEMA} and part.get('kind')=='text':
                        proofs = [] if live else require_professional_checks(
                            request, part, row['professional_checks'], row['disposition'])
                        from .review_contract import literal_evidence
                        if request.get('schema')==AUDIT_REQUEST_SCHEMA:
                            bindings,roles=literal_evidence(request,part)
                            proofs += [dict(deepcopy(binding),status='host_bound') for binding in bindings]
                            proofs += [dict(deepcopy(role),status='literal_bound',authority=role['proof']['authority']) for role in roles]
                            if not live and row['disposition']=='accept':
                                from .review_contract import require_quantity_bindings
                                quantities=require_quantity_bindings(request,part,row.get('quantity_bindings',[]))
                                proofs+=quantities
                                bindings += [deepcopy(p['binding']) for p in quantities if p['role']!='rule']
                            from .answer_references import validate_host_bindings
                            bindings.sort(key=lambda binding:binding['source']['start'])
                            retained=dict(part,host_bindings=bindings)
                            result[pid]['host_bindings']=validate_host_bindings(request,retained)
                            from .review_sources import mechanical_source_refs
                            mechanical = (mechanical_source_refs(request,part,proofs,result[pid]['host_bindings'])
                                if row['disposition']=='accept' else {'claims':[],'requirements':[],'rules':[]})
                            combined = list(dict.fromkeys(evidence_refs + mechanical['claims'] + mechanical['requirements']))
                            if not set(combined).issubset(set(review_evidence_refs(request,part))):
                                raise ContractError('audit_evidence','机械来源不属于当前片段。')
                            result[pid].update(evidence_refs=combined,semantic_sources=evidence_refs,
                                               mechanical_sources=mechanical)
                        result[pid]['professional_proofs']=proofs
                        result[pid]['professional_status']=('semantic_only' if all(p['status']=='semantic_only' for p in proofs)
                            else 'bound_checks' if row['disposition']=='accept' else 'unassessed')
                        if correction is not None:
                            result[pid]['correction'] = correction
                            parts[pid] = part
                    if part.get('request_root'):
                        result[pid]['obligation_checks'] = deepcopy(row['obligation_checks'])
                        for check in result[pid]['obligation_checks']:
                            check['support_refs']=_resolve_references(check['support_refs'],references)
                    if part.get('kind') == 'hypothesis':
                        if row['relation'] not in {'supported', 'refuted', 'contested', 'unresolved'}:
                            raise ContractError('audit_hypothesis_relation', '未知候选关系。')
                        if not isinstance(row['limitations'], list) or len(row['limitations']) > 32:
                            raise ContractError('audit_hypothesis_limits', '候选方法限制必须有界。')
                        for limit in row['limitations']: text(limit, limit=2000)
                        if row['disposition'] == 'accept' and row['relation'] != 'unresolved' and not set(evidence_refs).intersection(part['claim_refs']):
                            raise ContractError('audit_hypothesis_evidence', '候选关系缺少该候选的实际当前测量。')
                        result[pid].update(relation=row['relation'], limitations=deepcopy(row['limitations']))
            except (ValueError,TypeError,KeyError) as exc:
                invalid.add(pid)
                result[pid] = _failed(fallback[pid],exc,['decisions',index]+getattr(exc,'path',[]))
                result[pid]['issue']['submitted_decision']=deepcopy(row)
                if hasattr(exc,'professional_proofs'):
                    result[pid].update(professional_proofs=exc.professional_proofs,professional_status='unassessed')
        groups={}
        for pid,part in parts.items():
            if '_coherence_group' in part:
                groups.setdefault(tuple(part['_coherence_group']),[]).append(pid)
        for members in groups.values():
            if any(result[p]['disposition']!='accept' for p in members):
                for pid in members:
                    if result[pid]['disposition']=='accept':
                        invalid.add(pid)
                        result[pid]=_failed(fallback[pid],ContractError('audit_unit_dependency','完整条件组含未核或被拒单元，不能丢前提发表。'),['units'])
        # Resolve after all content rows, so transport order does not affect
        # support. Aggregate rows cannot support one another or themselves.
        for pid, part in parts.items():
            decision = result[pid]
            if part.get('request_root') and 'obligation_checks' in decision:
                try:
                    require_obligation_checks(request, part, decision, parts, result)
                except (ValueError, TypeError, KeyError) as exc:
                    invalid.add(pid)
                    result[pid] = _failed(fallback[pid], exc, ['decisions', pid, 'obligation_checks'])
                    result[pid]['obligation_checks'] = deepcopy(decision['obligation_checks'])
                    continue
            if part.get('kind') not in AGGREGATE_KINDS or decision['disposition'] != 'accept':
                continue
            support = set(decision['evidence_refs']) & set(part.get('support_refs', []))
            if not support or any(ref in parts and
                    (parts[ref]['kind'] not in {'text', 'hypothesis'} or result[ref]['disposition'] != 'accept') for ref in support):
                invalid.add(pid)
                result[pid] = _failed(fallback[pid], ContractError('audit_support',
                    '整体覆盖没有有效的保留正文或实际发表对象支持。'), ['decisions', pid, 'evidence_refs'])
        valid = seen-invalid
        if unlocated and result:
            result[next(iter(result))]['issues']=unlocated
        if unit_split:
            from .review_contract import aggregate_units
            result = aggregate_units(result, unit_split)
        return result, ("reviewed" if len(valid)==len(parts) and not malformed else "incomplete" if valid else "unavailable")
    except Exception as exc:
        failed={pid:_failed(value,exc,getattr(exc,'path',[])) for pid,value in fallback.items()}
        if unit_split:
            from .review_contract import aggregate_units
            failed = aggregate_units(failed, unit_split)
        return failed, "unavailable"


def _failed(fallback, exc, path):
    code = getattr(exc, 'code', 'audit_transport')
    reason = str(exc) if isinstance(exc,ContractError) else '审核传输失败：'+type(exc).__name__
    return {**fallback, 'issue':{'code':code,'reason':reason,'path':path,'phase':'audit'}}


def json_review_schema(request, *, shape_request=None):
    schema=deepcopy(audit_tool_definition(request if shape_request is None else shape_request)['parameters'])
    schema['required'].append('command')
    schema['properties']['command'] = {'const': AUDIT_CHANNEL}
    return schema
