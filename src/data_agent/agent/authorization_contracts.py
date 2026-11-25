"""The existing C14 mechanical protocol, without request selection, I/O or grants."""

def _create_authorization_contracts():
    from copy import deepcopy
    from data_agent.agent.publication.contracts import ContractError, digest, encode, fields, strict_loads
    from data_agent.agent.execution_control import ToolExecutionBudget as BudgetDefinition
    SCOPED_SCHEMA = 'request_execution_authorization.v5'
    CHANNEL = 'submit_authorization'
    MAX_RESPONSE_BYTES = 64000
    INSTRUCTION_PREFIX = (
        '独立核对本请求允许的操作，只通过唯一submit_authorization返回，不执行操作、不制定计划、不判完成。'
        'current_request是本次原文，prior_requests及prior_business仅帮助解析继续/代词，不能沿用历史授权。'
    )
    BUDGET_POLICY_SCHEMA = 'turn_budget_policy.v1'
    BUDGET_SELECTION_SCHEMA = 'turn_budget_selection.v1'
    BUDGET_PROFILES = {}
    for profile in ('interactive', 'analysis', 'deep'):
        original_budget = BudgetDefinition(profile=profile)
        BUDGET_PROFILES[profile] = {key: getattr(original_budget, key)
                                    for key in ('max_tool_calls', 'max_fallback_calls')}
    BUDGET_INSTRUCTIONS = (
        '同一次许可还可用budget_profile选择原有预算档位：interactive用于简短交流、咨询、表达或数据操作，'
        'analysis用于针对问题分析，deep仅用于当前原问明确要求的综合报告。'
        '按current_request及合法上下文判断，不按模型打算调用多少工具、附件数量或结果升级。'
        '只能选择给定三档，不能返回数值额度；省略沿当前analysis兼容默认。'
        '档位不授工具、来源、字段、方法或完成权限，不重置恢复中的额度。'
    )

    def _budget_policy(request):
        policy = request.get('budget_policy')
        if policy is None and 'budget_policy' not in request:
            return None  # Exact original v1 protocol, including its old parser.
        if (not isinstance(policy, dict) or set(policy) != {'schema', 'profiles', 'host_restrictions'}
                or policy['schema'] != BUDGET_POLICY_SCHEMA or policy['profiles'] != BUDGET_PROFILES
                or not isinstance(policy['host_restrictions'], dict)
                or set(policy['host_restrictions']) - set(BUDGET_PROFILES['analysis'])
                or any(type(v) is not int or v < 0 or v > BUDGET_PROFILES['deep'][k]
                       for k, v in policy['host_restrictions'].items())):
            raise ContractError('execution_authorization_budget_policy', '原预算政策版本或宿主限制不可核。')
        return policy

    def _request_instructions(request):
        instructions = (INSTRUCTION_PREFIX + '按完整原问给 business_scope：允许的历史业务、来源、业务操作类别、明确字段/窗口/方法/行数限制和文件范围。'
                        'businesses 从 prior_business 选择本次原问允许继续或变更的原业务ID；当前新请求由宿主绑定，不需列入。历史同源不代表同一业务，消歧选择不能扩大该范围。'
                        'proposed_actions 仅说明当前提议，不是封闭动作清单；不预测后继参数、顺序或产物ID。'
                        '只授权原问明确的业务范围；未知/拒绝不授任何操作。sources逐来源写operations、fields、row_scope及allow_derived。'
                        'source_ref选择本次source_identities、current_uploads或sql_sources中的准确引用，身份由宿主绑定原票据、版本与SHA。'
                        'SQL来源fields/row_scope约束实际查询结果；还须用parameter_limits明确连接及原问的query限制，未选择的SQL来源不授读取权。'
                        'fields和row_scope必须显式填写；null仅表示原问明确未限制，未知限制不得填null放权。'
                        '字段/业务窗口放sources，不复制到parameter_limits；后者只放真实工具附加参数限制（例如preview_data的n）。'
                        '尚未读入文件不要求预知schema；只授权明确允许的读入/有界发现，出现真实字段后核范围。'
                        'answer_refs只选准确已核AA；output_limits按source_ref、fields、row_scope和granularities限制披露。'
                        'granularities的aggregate、records、metadata分别表示聚合、明细、元信息；没有该来源输出限制表示未额外限制披露。'
                        '范围内合法分轮和技术修正可继续；description 不含模型/推断，inference 不证明因果前提，python 不授任意文件或网络。'
                        'sources只选当前有权来源；新子对象须全部真实父源分别allow_derived且范围包含、原回执可核。')
        if _budget_policy(request) is not None:
            instructions += BUDGET_INSTRUCTIONS
        if request.get('proposed_rewrite'):
            instructions += ' 本次仅有指定原答和表达范围提议。仅当原问授权这份准确原答及范围时将其放入business_scope.answer_refs。'
        if request.get('rewrite_confirmation'):
            instructions += ' rewrite_confirmation 是本轮原卡的已核用户选择；只核所选原答及本轮表达范围，不再消歧。'
        if request.get('rewrite_material_requested'):
            instructions += ' 所选范围内的同一正式原答将用于本轮改写，不授权读取其他回复或数据。'
        if any('source_identities' in row for row in request.get('prior_business', ())):
            instructions += ' prior_business 行中的 source_identities 对应该条正式答复的来源版本。'
        if any('effective_source_identities' in row for row in request.get('prior_business', ())):
            instructions += (' effective_source_identities 是该业务经本行原换源生效、且与本次目录同版的来源。'
                             'text_sha256 标记因预算只提供原文引用的换源行。这些历史依据只用于消歧。')
        if any('text_excerpt' in row for row in request.get('prior_business', ())):
            instructions += (' text_excerpt 是同一历史原文的首尾逐字摘录，tail_start 是尾段起始字符位置，'
                             'original_chars 和 sha256 标识完整原文。中间未显示的条件不得推定；仍只按本次原问授权。')
        if any(row.get('text_excerpt', {}).get('reference_spans') for row in request.get('prior_business', ())):
            instructions += (' reference_spans 是同一历史原文中与本次字面指代相符的完整原句及字符位置。'
                             '相同字面可能出现在不同业务、引用或否定中，由你根据原句消歧。')
        if request.get('history_selection'):
            instructions += ' 历史动作要绑定所指对象时，从 prior_business 核本次原问确指的 history_business_id。'
            if request.get('rewrite_authorization'):
                instructions += ('改写须从 prior_business 或 prior_requests 选择原问所指的准确answer_refs。'
                                 '仅选择能独立确定的对象，单一候选也不能默认授予改写。依据不足留空。')
            else:
                instructions += '改写须同时给准确answer_refs。仅选择能独立确定的对象，依据不足留空。'
        if request.get('history_candidates_incomplete'):
            instructions += ' 部分历史候选依据超限或不全；缺失目标不得视为不存在或从邻近答复代替。完整提供的独立目标仍按其原文及本次提议核定，缺依据的指代保持未确定。'
        if request.get('cross_round_proposals'):
            instructions += (' proposed_actions 的 provenance 标明每项提出轮次、归属帧与时间。'
                             '本请求待许可的动作可由多轮组成；逐项核其对象、参数和原问依据，而不是只核本轮。'
                             '旧帧只表归属，实际来源版本和前序效果按当前请求核。')
        return instructions

    def _reason_schema(request):
        schema = {'type':'string','minLength':1,'maxLength':500}
        binding = request['binding']
        expected = {'current_request': {'source_message_ref':binding['request_id'],
                    'source_sha256':binding['source_sha256']}}
        if request.get('reason_sources') != expected:
            raise ContractError('execution_authorization_origin','短依据引用没有绑定本次完整规范原问。')
        # Narrow the same required bounded field. Never truncate an SDK
        # response, accept partial decisions, or infer permission from it.
        schema['enum'] = list(expected)
        return schema

    def _selected_budget(request, decisions):
        policy = _budget_policy(request)
        if policy is None:
            return None
        profile = decisions.get('budget_profile', 'analysis')
        limits = {key: min(value, policy['host_restrictions'].get(key, value))
                  for key, value in BUDGET_PROFILES[profile].items()}
        return {'schema': BUDGET_SELECTION_SCHEMA, 'profile': profile,
                'origin': 'explicit' if 'budget_profile' in decisions else 'default',
                'policy_sha256': digest(encode(policy)), **limits}

    def _catalog_view(catalog):
        index = {}
        for slot, row in catalog.items():
            contract = row['contract']
            capability = contract['capability'] or {}
            description = contract['definition']['description'].split('\n能力与前提：', 1)[0]
            index[slot] = {'name': row['name'], 'description': description[:200], 'origin': contract['origin'], 'execution_domain': contract['execution_domain'],
                           'parameters': sorted(contract['definition']['parameters'].get('properties', {}))}
            index[slot].update({key: capability[key] for key in
                ('category', 'risk_level', 'requires_confirmation') if key in capability})
        return index

    def _source_view(sources):
        return {name: {key: identity.get(key) for key in ('version_id', 'fingerprint', 'role')}
                for name, identity in sources.items()}

    def _offered_answer_refs(request):
        return {row['answer_ref']['answer_id']:row['answer_ref']
                for key in ('prior_business','prior_requests') for row in request.get(key, ())
                if 'answer_ref' in row}

    def tool_definition(request):
        from data_agent.tools.registry import EXECUTION_DOMAINS
        names = sorted(row['name'] for row in request['tool_catalog'].values())
        source_ref = {'type':'string','minLength':1,
            'description':'准确source_identities名称、current_uploads.dataset、sql_sources引用，或同一许可files中的准确path。'}
        operations = {'type':'array','uniqueItems':True,'items':{'enum':sorted(set(EXECUTION_DOMAINS.values()))}}
        columns = {'type':['array','null'],'minItems':0,'uniqueItems':True,
                   'items':{'type':'string','minLength':1}}
        from data_agent.agent.delivery_contracts import business_scope_schema
        row_parameters = business_scope_schema()['properties']['parameters']['properties']
        row_scope = {'type':['object','null'],'additionalProperties':False,'minProperties':1,
                     'properties':{key:deepcopy(row_parameters[key]) for key in
                         ('start_date','end_date','period_a','period_b','filters')}}
        # Existing date/filter proofs bind an exact physical date column.
        row_scope['properties']['filters'] = {'type':'object','additionalProperties':False,
            'required':['date_column'],'properties':{'date_column':{'type':'string','minLength':1}}}
        source = {'type':'object','additionalProperties':False,
            'required':['source_ref','operations','fields','row_scope','allow_derived'],
            'properties':{'source_ref':source_ref,'operations':deepcopy(operations),
                'fields':columns,'row_scope':row_scope,'allow_derived':{'type':'boolean'}}}
        answers = sorted(_offered_answer_refs(request))
        answer = {'type':'object','additionalProperties':False,'required':['answer_ref','product_refs'],
            'properties':{'answer_ref':{'enum':answers} if answers else {'not':{}},
                'product_refs':{'type':['array','null'],'minItems':1,'uniqueItems':True,
                    'items':{'type':'string','minLength':1}}}}
        output = {'type':'object','additionalProperties':False,
            'required':['source_ref','fields','row_scope','granularities'],
            'properties':{'source_ref':source_ref,'fields':deepcopy(columns),
                'row_scope':deepcopy(row_scope),'granularities':{'type':'array','uniqueItems':True,
                    'items':{'enum':['aggregate','records','metadata']}}}}
        businesses = sorted({row['business_id'] for row in request.get('prior_business', ())})
        scope = {'type':'object','additionalProperties':False,
            'required':['decision','businesses','sources','operations','method_limits','parameter_limits','answer_refs','output_limits','files'],
            'properties':{
                'decision':{'enum':['allow','deny','unknown']},
                'businesses':{'type':'array','uniqueItems':True,'items':{'enum':businesses}} if businesses else {'type':'array','maxItems':0},
                'sources':{'type':'array','uniqueItems':True,'items':source},
                'operations':operations,
                'answer_refs':{'type':'array','uniqueItems':True,'items':answer},
                'output_limits':{'type':'array','uniqueItems':True,'items':output},
                'method_limits':{'type':'array','items':{'type':'object','additionalProperties':False,
                    'required':['operation','methods'],'properties':{
                        'operation':{'enum':sorted(set(EXECUTION_DOMAINS.values()))},
                        'methods':{'type':'array','minItems':1,'uniqueItems':True,'items':{'enum':names}}}}},
                'files':{'type':'array','uniqueItems':True,'items':{'type':'object','additionalProperties':False,'required':['path','sha256'],'properties':{'path':{'type':'string','minLength':1},'sha256':{'type':'string','pattern':'^sha256:[0-9a-f]{64}$'}}}},
                'parameter_limits':{'type':'array','items':{'type':'object','additionalProperties':False,
                    'required':['tool','parameter'], 'properties':{
                        'tool':{'enum':names},'parameter':{'type':'string','minLength':1},
                        'values':{'type':'array','minItems':1},'minimum':{'type':'number'},'maximum':{'type':'number'}},
                    'anyOf':[{'required':['values']},{'required':['minimum']},{'required':['maximum']}]}}}}
        tool={'name':CHANNEL,'description':'提交原一次业务范围授权；实际动作由宿主逐次核权，不制定执行计划。',
              'parameters':{'type':'object','additionalProperties':False,'required':['business_scope','reason'],
                            'properties':{'business_scope':scope,'reason':_reason_schema(request)}}}
        if _budget_policy(request) is not None:
            tool['parameters']['properties']['budget_profile']={'enum':list(BUDGET_PROFILES)}
        if request.get('history_selection'):
            rows=request['prior_business']
            if rows:tool['parameters']['properties']['history_business_id']={'enum':sorted({r['business_id'] for r in rows})}
        return tool

    def _parse_decisions(request, original):
        if original.get('finish_reason') not in {'stop', 'tool_calls'}:
            raise ContractError('execution_authorization_truncated', '前置许可没有完整结束，不能使用其中的许可。')
        calls = original.get('tool_calls')
        if (not isinstance(calls, list) or len(calls) != 1
                or not isinstance(calls[0], dict) or calls[0].get('name') != CHANNEL):
            raise ContractError('typed_execution_authorization', '前置许可须由唯一submit_authorization返回。')
        call = calls[0]
        raw = call.get('raw_arguments')
        raw = encode(call.get('arguments')) if raw is None else raw
        value = strict_loads(raw, max_bytes=MAX_RESPONSE_BYTES)
        if value != call.get('arguments'):
            raise ContractError('execution_authorization_arguments', '授权原始参数与SDK实际解码参数不一致。')
        from jsonschema import Draft7Validator
        errors = list(Draft7Validator(tool_definition(request)['parameters']).iter_errors(value))
        if errors:
            raise ContractError('execution_authorization_contract', '授权槽位、裁决或结构不符合本次合同。',
                                path=list(errors[0].absolute_path))
        _business_scope(request, None, value)
        return value

    def _business_scope(request, catalog, decisions):
        scope=deepcopy(decisions['business_scope'])
        from data_agent.tools.registry import registry
        offered_sources=set(request['source_identities']) | {
            row['dataset'] for row in request.get('current_uploads',{}).get('uploads',[])} | {
            row['path'] for row in scope['files']} | set(request.get('sql_sources',{}))
        if any(row['source_ref'] not in offered_sources for row in scope['sources']):
            raise ContractError('execution_authorization_scope','来源引用没有本次准确目录、票据或有界文件身份。')
        domains=set()
        for limit in scope.get('method_limits',[]):
            if limit['operation'] in domains or any(registry.get(name).execution_domain!=limit['operation'] for name in limit['methods']):
                raise ContractError('execution_authorization_constraint','方法约束须属于唯一且准确的业务操作类别。')
            domains.add(limit['operation'])
        for limit in scope['parameter_limits']:
            tool=registry.get(limit['tool'])
            if tool is None or limit['parameter'] not in tool.argument_schema().get('properties',{}):
                raise ContractError('execution_authorization_constraint','范围约束没有对应的真实工具参数。')
            from data_agent.tools._utils import PERIOD_PARAMETERS, period_parameter_bounds
            period_parameter=limit['parameter'] in PERIOD_PARAMETERS.get(tool.name, ())
            if limit['parameter'] in {'name','data','datasets','inputs','column','columns','metric','metrics',
                    'x_col','y_col','date_col','start_date','end_date','period_a','period_b','filters'} and not period_parameter:
                raise ContractError('execution_authorization_constraint','来源、字段与业务行范围须由sources统一表达。')
            if period_parameter:
                import pandas as pd
                if set(limit)!={'tool','parameter','values'}:
                    raise ContractError('execution_authorization_constraint','真实日期窗口的每次调用附加限制须给允许值。')
                try:
                    for value in limit['values']:
                        period_parameter_bounds(value,pd.Timestamp('2000-01-01'))
                except (ValueError,TypeError,OverflowError) as exc:
                    raise ContractError('execution_authorization_constraint','日期参数附加限制不是该工具支持的有限窗口。') from exc
            if 'minimum' in limit and 'maximum' in limit and limit['minimum']>limit['maximum']:
                raise ContractError('execution_authorization_constraint','范围参数下限超过上限。')
        for collection, key in (('sources','source_ref'),('answer_refs','answer_ref'),('output_limits','source_ref')):
            refs=[row[key] for row in scope[collection]]
            if len(refs)!=len(set(refs)):
                raise ContractError('execution_authorization_scope','同一对象的范围必须唯一，不能以多条许可拼接扩大。')
        if any(not set(row['operations']).issubset(scope['operations']) for row in scope['sources']):
            raise ContractError('execution_authorization_scope','逐来源操作必须属于本次总操作范围。')
        if any(row['source_ref'] not in {s['source_ref'] for s in scope['sources']} for row in scope['output_limits']):
            raise ContractError('execution_authorization_scope','披露限制必须绑定本次来源范围。')
        if scope['decision']!='allow' and any(scope[key] for key in
                ('businesses','sources','operations','method_limits','parameter_limits','answer_refs','output_limits','files')):
            raise ContractError('execution_authorization_scope','拒绝或未知不得夹带执行许可。')
        return scope

    def validate_record_header(record, binding):
        validate_contract_owner()
        if record is None:
            return None
        if isinstance(record, dict):
            fields(record, {'schema', 'binding', 'status', 'input_digest', 'request_ref', 'business_scope'},
                   {'response_ref', 'error_code', 'failure_ref', 'budget_selection'})
        if (not isinstance(record, dict) or record.get('binding') != binding
                or record.get('status') not in {'requested', 'decided', 'rejected', 'unavailable'}):
            raise ContractError('execution_authorization_identity', '本次执行许可身份或状态无效。')
        if record['schema'] != SCOPED_SCHEMA:
            raise ContractError('execution_not_authorized', '历史按名许可仅供查阅。',
                                fault_scope='call', recoverability='correct_proposal')


    def validate_record_originals(record, binding, original, *, response=None, failure=None):
        validate_contract_owner()
        request = original.get('input')
        catalog = original.get('tool_catalog_original')
        if (not isinstance(request, dict) or request.get('binding') != binding
                or request.get('schema') != record['schema']
                or digest(encode(request)) != record.get('input_digest')
                or original.get('system') != _request_instructions(request)
                or original.get('tools') != [tool_definition(request)]
                or not isinstance(catalog, dict) or digest(encode(catalog)) != request.get('catalog_sha256')
                or _catalog_view(catalog) != request.get('tool_catalog')
                or digest(encode(original.get('source_identities_original'))) != request.get('source_identities_sha256')
                or _source_view(original['source_identities_original']) != request.get('source_identities')):
            raise ContractError('execution_authorization_original', '授权请求原件与本次原根不一致。')
        decisions = {}
        if record['status'] == 'decided':
            decisions = _parse_decisions(request, response)
            allowed = _business_scope(request, catalog, decisions)
            if allowed != record.get('business_scope'):
                raise ContractError('execution_authorization_original', '许可集合与原SDK裁决不一致。')
            selected = _selected_budget(request, decisions)
            if ((selected is None and 'budget_selection' in record)
                    or selected is not None and record.get('budget_selection') != selected):
                raise ContractError('execution_authorization_original', '原预算选择与实际SDK响应不一致。')
        else:
            if record.get('business_scope') is not None or 'budget_selection' in record:
                raise ContractError('execution_authorization_original', '未取得有效授权的原请求不能含许可集合。')
            if record['status'] == 'rejected':
                original_response = response
                try:
                    _parse_decisions(request, original_response)
                except ContractError as exc:
                    if exc.code != record.get('error_code'):
                        raise ContractError('execution_authorization_original', '原授权拒绝原因与原响应不一致。')
                else:
                    raise ContractError('execution_authorization_original', '有效授权不能伪装为非法响应。')
            elif record['status'] == 'unavailable':
                fields(failure, {'error_type', 'code', 'physical_outcome'})
                if (not isinstance(failure.get('error_type'), str) or not failure['error_type']
                        or failure.get('physical_outcome') != 'not_determined_here'):
                    raise ContractError('execution_authorization_original', '失败调用原件不可核定。')
            if record['status'] in {'requested', 'unavailable'}:
                # The original physical request is unclosed or failed. It is not
                # a closed semantic deny/unknown, and cannot fund a fresh attempt
                # or let a cold/resumed loop continue to a new main request.
                raise ContractError('execution_authorization_unclosed',
                    '本请求的前置调用未取得可用闭合响应；停止本轮，保留原请求及失败原件。')
        checked = {**record, 'request_original': original,
                'history_candidates_incomplete': bool(request.get('history_candidates_incomplete')),
                'historical_bindings': original.get('historical_bindings', {}),
                'history_business_id': decisions.get('history_business_id'),
                'offered_history_answers': _offered_answer_refs(request)}
        return checked

    def validate_contract_owner():
        if any(fn.__code__ is not code for fn, code in contract_codes):
            raise ContractError('execution_authorization_owner', '原执行许可机械合同代码身份已变化。')

    contract_codes = tuple((fn, fn.__code__) for fn in (_budget_policy, _request_instructions, _reason_schema, _selected_budget, _catalog_view, _source_view, _offered_answer_refs, tool_definition, _parse_decisions, _business_scope, validate_record_header, validate_record_originals, validate_contract_owner))
    return SCOPED_SCHEMA, CHANNEL, MAX_RESPONSE_BYTES, INSTRUCTION_PREFIX, BUDGET_POLICY_SCHEMA, BUDGET_SELECTION_SCHEMA, deepcopy(BUDGET_PROFILES), BUDGET_INSTRUCTIONS, _budget_policy, _request_instructions, _reason_schema, _selected_budget, _catalog_view, _source_view, _offered_answer_refs, tool_definition, _parse_decisions, _business_scope, validate_record_header, validate_record_originals, validate_contract_owner

(SCOPED_SCHEMA, CHANNEL, MAX_RESPONSE_BYTES, INSTRUCTION_PREFIX, BUDGET_POLICY_SCHEMA, BUDGET_SELECTION_SCHEMA, BUDGET_PROFILES, BUDGET_INSTRUCTIONS, _budget_policy, _request_instructions, _reason_schema, _selected_budget, _catalog_view, _source_view, _offered_answer_refs, tool_definition, _parse_decisions, _business_scope, validate_record_header, validate_record_originals, validate_contract_owner) = _create_authorization_contracts()
del _create_authorization_contracts
