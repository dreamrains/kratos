"""One independent semantic permission decision owned by the canonical request.

Permission is not a plan, a field confirmation, a source grant or completion.
The root is the only live owner. Referenced documents are immutable originals.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

_dispatch_originals = ContextVar('dispatch_authorization_originals', default=None)


@contextmanager
def execution_originals():
    """Share immutable proof checks while each admission verifies live bindings and bytes."""
    token = _dispatch_originals.set(({}, {}))
    try:
        yield
    finally:
        _dispatch_originals.reset(token)


def _create_execution_authorization_owner():
    from copy import deepcopy
    from dataclasses import asdict, dataclass, replace
    import hashlib
    import json
    import re
    from pathlib import Path

    from .publication.contracts import ContractError, digest, encode, fields, strict_loads
    from .execution_control import ToolExecutionBudget as BudgetDefinition
    from .local_analysis_permission import bound_analysis_sources


    LEGACY_SCHEMA = 'request_execution_authorization.v1'
    SCHEMA = 'request_execution_authorization.v2'
    SCOPED_SCHEMA = 'request_execution_authorization.v3'
    CHANNEL = 'submit_authorization'
    MAX_RESPONSE_BYTES = 64000
    INSTRUCTION_PREFIX = (
        '独立核对本请求允许的操作，只通过唯一submit_authorization返回，不执行操作、不制定计划、不判完成。'
        'current_request是本次原文，prior_requests及prior_business仅帮助解析继续/代词，不能沿用历史授权。'
    )
    ACTION_POLICY = (
        '原问只要概念/方案、只改表达或明确不计算数据时，不允许业务启动、读取/计算/变换当前数据及为该计算发现工具。'
        '已有附件、历史曾分析、模型可能想用工具都不是计算许可。知识检索、独立文件/规则操作也须当前请求允许。'
        '准确旧答的表达改写可仅许可read_file的已提供原答来源视图；此读取不许可当前数据分析、业务启动或重算，仍核本次工具合同、原答身份和来源。'
        '当前请求确需澄清历史指代时，可许可按同会话精确身份读取原答或压缩归档；历史读取不授当前数据执行。'
        '当前请求明确要数据分析时，可允许实现该请求所需的现有方法和业务控制，不在这里挑算法、解释字段或代答确认。'
        '主Agent初始只呈现部分工具，其他已许可方法须经既有tool_search发现后取得真实调用合同；C14本次目录不是主Agent当轮已获的完整工具视图。当前原请求明确需要数据分析且实现所需能力不在初始工具视图时，tool_search是发现现有工具合同的元数据动作，应随本请求所需非初始能力一并允许，不要求用户逐工具点名，也不在此挑算法。发现不授予执行权，不读取或计算用户数据；被发现方法仍须本次自身许可及原来源、字段、确认和参数guard，搜索消耗既有预算。纯咨询、只改表达或明确不计算数据时，仍不为不存在的分析授权发现；不得从历史许可、reason或unknown推定额外放行。'
        '参数/字段/窗口仍不明确不等于请求禁止分析；真实歧义沿现有确认门解决。'
    )
    COMPLETION_POLICY = '本次许可不证明来源、方法、用户确认或结论成立，后置一次审核独立核原问题和完成。'
    LEGACY_INSTRUCTIONS = (
        INSTRUCTION_PREFIX
        + '对tool_catalog每个实际合同给allow/deny/unknown；只有用户当前请求允许的动作才能allow。'
        + ACTION_POLICY
        + '不能确定是否请求该动作就unknown；不能把reason或意图标签当额外许可。'
        + COMPLETION_POLICY
        + 'reason只给本次核心许可依据，按原合同保持1至500字符，不逐工具重复说明；decisions仍须按本次tool_catalog完整返回全部槽位，不省略、不截断、不用reason代替槽位裁决。'
    )
    INSTRUCTIONS = (
        INSTRUCTION_PREFIX
        + 'tool_catalog是本次完整工具索引。allowed_slots只列当前原问明确允许的独立工具槽；没有明确许可就返回空列表。'
        + ACTION_POLICY
        + '普通描述、比较、拟合、出图及基于结果的条件建议直接使用真实计算回执。仅在原问确需登记研究备注或核定竞争假设时许可record_evidence_record；仅在实际任务需要比较竞争解释时许可propose_hypotheses。'
        + COMPLETION_POLICY
        + '每槽单独判断，不按类别整组授权。未列的槽没有许可，reason不授予许可。'
    )
    BUDGET_POLICY_SCHEMA = 'turn_budget_policy.v1'
    BUDGET_SELECTION_SCHEMA = 'turn_budget_selection.v1'
    # The original budget constructor remains the numeric authority. This is
    # only its frozen three-profile view for the same C14 request contract.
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
        if request['schema'] == SCOPED_SCHEMA:
            instructions = (INSTRUCTION_PREFIX + '仅核 proposed_actions 中实际提出的工具、对象和参数是否为原问授权。'
                            '只返回允许的槽位和原问依据 current_request；未知、越界或与本次原问无关均不选。')
        else:
            legacy = request['schema'] == LEGACY_SCHEMA
            instructions = LEGACY_INSTRUCTIONS if legacy else INSTRUCTIONS
        if _budget_policy(request) is not None:
            instructions += BUDGET_INSTRUCTIONS
        if request['schema'] != SCOPED_SCHEMA and 'reason_sources' in request:
            _reason_schema(request)
            instructions += (' 本次reason是reason_sources中精确的原文依据引用，只返回current_request，'
                '不另写自由长理由。该引用定位本次完整原问，不授予许可')
            instructions += '；所有实际裁决仍须逐槽完整返回。' if legacy else '。'
        if request.get('attachment_analysis'):  # Reproduce historical sealed request bytes.
            instructions += (' attachment_analysis 仅把实际提议的业务登记和拟合槽与本轮真实票据一起呈现。'
                             '核原问确实使用该附件、未指向其他对象，并核实际列、拟合及情景点。'
                             '备用附件、否定或来源不明确时不选；只有两项都符合原问才同时选择。')
        if request.get('proposed_rewrite'):
            instructions += ' 本次仅有指定原答和表达范围提议。仅当原问授权这份准确原答及范围时选其 history_answer_id。'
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
                instructions += ('改写须从 prior_business 或 prior_requests 选择原问所指的准确 history_answer_id。'
                                 '仅选择能独立确定的对象，单一候选也不能默认授予改写。依据不足留空。')
            else:
                instructions += '改写须同时给准确 history_answer_id。仅选择能独立确定的对象，依据不足留空。'
        if request.get('prior_reference_incomplete') or request.get('history_candidates_incomplete'):
            instructions += ' 字面匹配的业务依据超限或不全，不能凭剩余历史确定该指代；需依赖该指代的许可保持未确定。'
        return instructions


    def _reason_schema(request):
        schema = {'type':'string','minLength':1,'maxLength':500}
        if 'reason_sources' in request:
            binding = request['binding']
            expected = {'current_request': {'source_message_ref':binding['request_id'],
                        'source_sha256':binding['source_sha256']}}
            if request['reason_sources'] != expected:
                raise ContractError('execution_authorization_origin','短依据引用没有绑定本次完整规范原问。')
            # Narrow the same required bounded field. Never truncate an SDK
            # response, accept partial decisions, or infer permission from it.
            schema['enum'] = list(expected)
        return schema


    def _new_budget_policy(loop, binding):
        state = getattr(loop.context, 'turn_state', None)
        if state is None:
            # A direct host/kernel permission check has no turn budget owner.
            # Keep its original v1 protocol; normal model dispatch requires the
            # real host-created execution state before any physical call.
            return None
        origin = getattr(state, '_budget_policy_origin', None)
        if origin is None:
            return None  # Existing direct-host budgets are not a fresh selection.
        if origin != (loop.session_id, binding['request_id']):
            raise ContractError('execution_authorization_budget_state', '原预算初始化不属于当前请求。')
        budget = getattr(state, 'budget', None)
        if budget is None or budget.profile not in BUDGET_PROFILES:
            raise ContractError('execution_authorization_budget_state', '原请求缺少可核的宿主预算。')
        restrictions = {}
        for key, default in BUDGET_PROFILES[budget.profile].items():
            actual = getattr(budget, key, None)
            if type(actual) is not int or not 0 <= actual <= default:
                raise ContractError('execution_authorization_budget_state', '未知自定义预算不能扩大或重新解释。')
            if budget.profile != 'analysis' or actual < default:
                restrictions[key] = actual
        return {'schema': BUDGET_POLICY_SCHEMA, 'profiles': deepcopy(BUDGET_PROFILES),
                'host_restrictions': restrictions}


    def _budget_fence(state):
        if state is None:
            return None
        return encode({'budget': asdict(state.budget), 'started_at': state.started_at,
                       'tool_calls': state.tool_calls, 'fallback_calls': state.fallback_calls,
                       'chart_calls': state.chart_calls, 'call_order': state._call_order,
                       'seen_calls': state.seen_calls, 'successful_calls': sorted(state.successful_calls),
                       'tool_errors': state.tool_errors, 'tool_receipt_ids': state.tool_receipt_ids,
                       'consecutive_errors': state.consecutive_errors, 'repeated_errors': state.repeated_errors})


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


    def _apply_budget(loop, record, *, state=None, initial=False):
        if record is None or record['status'] != 'decided' or 'budget_selection' not in record:
            return  # Original v1 checkpoints keep their exact original limits.
        state = state if state is not None else getattr(loop.context, 'turn_state', None)
        if state is None or getattr(state, 'budget', None) is None:
            raise ContractError('execution_authorization_budget_state', '已核预算缺少原执行对象。')
        selected = record['budget_selection']
        wanted = {key: selected[key] for key in ('profile', 'max_tool_calls', 'max_fallback_calls')}
        current = {key: getattr(state.budget, key, None) for key in wanted}
        binding = (loop.session_id, record['binding']['request_id'])
        pending = getattr(state, '_authorization_pending_binding', None)
        if current != wanted:
            if (not initial or pending != binding or state.tool_calls != 0 or state.fallback_calls != 0
                    or state._call_order or state.seen_calls or state.successful_calls or state.tool_receipt_ids):
                raise ContractError('execution_authorization_budget_state', '当前或恢复预算与原独立选择不一致；未重置额度。')
            # Replace only the three profile-derived fields of the same original
            # execution object. Elapsed time, counters and every other limit stay.
            state.budget = replace(state.budget, **wanted)
        if pending == binding:
            del state._authorization_pending_binding


    def validate_execution_budget(loop, *, state=None):
        """Check the original choice without applying or resetting a checkpoint."""
        _apply_budget(loop, _current_record(loop), state=state)


    def _canonical(loop):
        from data_agent.config import get_config
        from data_agent.session.history import load_canonical_history
        from .publication.turns import current_request_root, request_source_view
        history = load_canonical_history(loop.session_id)
        root = current_request_root(loop.context.analysis_state, history.messages)
        if root is None:
            raise ContractError('execution_authorization_origin', '执行许可没有唯一规范原请求。')
        source = request_source_view(loop, history)
        cfg = get_config()
        binding = {'session_id': loop.session_id, 'request_id': source['request_id'],
            'source_sha256': digest(source['text']), 'project_name': loop.context.project_name,
            'project_root': str(cfg.project_resolved.resolve()), 'sessions_root': str(cfg.sessions_resolved.resolve())}
        return history, root, source, binding


    def _code_identity(value):
        """Complete code data, independent of object sharing/reference counts."""
        from types import CodeType
        import struct
        if isinstance(value, CodeType):
            names = ('co_argcount', 'co_posonlyargcount', 'co_kwonlyargcount',
                'co_nlocals', 'co_stacksize', 'co_flags', 'co_code', 'co_consts',
                'co_names', 'co_varnames', 'co_filename', 'co_name', 'co_qualname',
                'co_firstlineno', 'co_linetable', 'co_exceptiontable',
                'co_freevars', 'co_cellvars')
            return ['python_code_contract.v1',
                {name: _code_identity(getattr(value, name)) for name in names}]
        if value is None:
            return ['none']
        if value is Ellipsis:
            return ['ellipsis']
        if type(value) is bool:
            return ['bool', value]
        if type(value) is int:
            return ['int', hex(value)]
        if type(value) is float:
            return ['float64', struct.pack('>d', value).hex()]
        if type(value) is complex:
            return ['complex128', struct.pack('>dd', value.real, value.imag).hex()]
        if type(value) is str:
            return ['str_utf8_surrogatepass', value.encode('utf-8', 'surrogatepass').hex()]
        if type(value) is bytes:
            return ['bytes', value.hex()]
        if type(value) is tuple:
            return ['tuple', [_code_identity(item) for item in value]]
        if type(value) is frozenset:
            return ['frozenset', sorted((_code_identity(item) for item in value), key=encode)]
        if type(value) is slice:
            return ['slice', [_code_identity(value.start), _code_identity(value.stop), _code_identity(value.step)]]
        # A future unsupported constant cannot silently lose identity fields.
        raise TypeError('Unsupported executable code constant: ' + type(value).__name__)


    # This private bounded cache contains only complete fingerprints of exact
    # immutable CodeType objects. Live schemas, owners, capabilities, request
    # permission, source versions and budgets are never cached here.
    from collections import OrderedDict
    from threading import Lock
    code_digests = OrderedDict()
    code_digest_lock = Lock()

    def _code_digest(code):
        from types import CodeType
        if type(code) is not CodeType:
            return hashlib.sha256(encode(_code_identity(code)).encode('utf-8')).hexdigest()
        with code_digest_lock:
            key = id(code)
            cached = code_digests.get(key)
            if cached is not None and cached[0] is code:
                code_digests.move_to_end(key)
                return cached[1]
            fingerprint = hashlib.sha256(encode(_code_identity(code)).encode('utf-8')).hexdigest()
            code_digests[key] = (code, fingerprint)
            if len(code_digests) > 256:
                code_digests.popitem(last=False)
            return fingerprint


    def _tool_contract(definition, *, exact=True):
        def owner(callable_value):
            if callable_value is None:
                return None
            value = getattr(callable_value, '__func__', callable_value)
            code = getattr(value, '__code__', None)
            if code is None:
                code = getattr(getattr(type(value), '__call__', None), '__code__', None)
            return {'module': getattr(value, '__module__', type(value).__module__),
                    'qualname': getattr(value, '__qualname__', type(value).__qualname__),
                    'code_sha256': _code_digest(code) if code is not None else None}
        capability = definition.capability
        contract = {'definition': definition.to_llm_schema(), 'origin': definition.origin,
                'capability': capability.to_dict() if capability is not None else None,
                'owners': {name: owner(getattr(definition, name)) for name in ('func', 'declare', 'input_fields')}}
        if exact:
            from inspect import Parameter, signature
            contract['defaults'] = {name: param.default for name, param in signature(definition.func).parameters.items()
                                    if param.default is not Parameter.empty}
            contract['requires'] = definition.requires
        return contract


    def _catalog(names):
        from data_agent.tools.registry import registry
        rows = {}
        for index, name in enumerate(names):
            contract = _tool_contract(registry.get(name))
            rows['tool_' + str(index)] = {'name': name, 'contract': contract,
                                         'contract_sha256': digest(encode(contract))}
        return rows


    def _catalog_view(catalog, schema):
        if schema in {SCHEMA, SCOPED_SCHEMA}:
            index = {}
            for slot, row in catalog.items():
                contract = row['contract']
                capability = contract['capability'] or {}
                description = contract['definition']['description'].split('\n能力与前提：', 1)[0]
                index[slot] = {'name': row['name'], 'description': description[:200],
                               'origin': contract['origin']}
                index[slot].update({key: capability[key] for key in
                    ('category', 'risk_level', 'requires_confirmation') if key in capability})
            return index
        # Rebuild the exact archived view when verifying a v1 original.
        return {slot: {'name': row['name'],
                      'description': row['contract']['definition']['description'],
                      'capability': row['contract']['capability'],
                      'contract_sha256': row['contract_sha256']}
                for slot, row in catalog.items()}


    def _source_view(sources):
        return {name: {key: identity.get(key) for key in ('version_id', 'fingerprint', 'role')}
                for name, identity in sources.items()}


    def _referenced_prior_requests(current, originals, by_request):
        """Use the same original spans to rank and to show literal references."""
        import re
        from .request_language import (HISTORICAL_DEMONSTRATIVE, QUOTED_HISTORY_NAME, has_affirmative_keyword,
                                       history_action, history_operand, literal_business_title, reference_terms)

        wanted = reference_terms(current)
        hits = {rid: wanted.intersection(reference_terms(text)) for rid, text in originals.items()}
        owners_by_fragment = {}
        for rid, matches in hits.items():
            for match in matches:
                owners_by_fragment.setdefault(match, set()).add(by_request[rid]['business_requirement_id'])
        folded_current = current.casefold()
        # Quotation delimiters belong to the reference, not the name. A
        # prefix in an unquoted phrase can be separated only at a name already
        # quoted in the canonical history. Keep all matching businesses.
        quoted_name = QUOTED_HISTORY_NAME
        demonstrative = r'(?=\s*' + HISTORICAL_DEMONSTRATIVE + r')'
        bare = set(re.findall(r'(?<!\w)(\w+?)' + demonstrative, folded_current))
        named = {name for original in originals.values()
                 for match in re.findall(quoted_name, original.casefold()) for name in match if name}
        # Quoted names are references only where they act as an operand
        # of the current noun phrase. A quote that declares a name does
        # not bind an older business that happens to use the same label.
        possessive = r'(?=\s*的)'
        known_possessive = {name for match in re.findall('(?:' + quoted_name + ')' + possessive, folded_current)
                            for name in match if name in named}
        quoted = known_possessive | {
            name for match in re.findall('(?:' + quoted_name + ')' + demonstrative, folded_current)
            for name in match if name}

        def label_pattern(label):
            token = re.escape(label)
            return re.compile(r'(?<![a-z0-9_])' + token + r'(?![a-z0-9_])'
                              if label.isascii() else token, re.IGNORECASE)

        labels = set(quoted) | bare
        if bare:
            for name in named:
                if any(phrase.endswith(name) and (not name.isascii() or label_pattern(name).search(phrase))
                       for phrase in bare):
                    labels.add(name)
        patterns = {label: label_pattern(label) for label in labels}

        ranks, references = {}, {}
        for rid, original in originals.items():
            item = by_request[rid]
            title = literal_business_title(original)
            title_text = title[1].strip() if title else ''
            full_title = (item['id'] == item['business_requirement_id'] and title is not None
                          and title_text.casefold() in folded_current)
            spans = set()
            if full_title:
                operand = history_operand(re.escape(title_text.casefold()))
                for use in re.finditer(history_action(operand)
                                       + r'(?=\s|[，,。；;、！？!?]|$)|' + operand + r'\s*(?:'
                                       + HISTORICAL_DEMONSTRATIVE + r'|的(?:正式|原|旧)?答复)', folded_current):
                    if has_affirmative_keyword(current, (use[0],)):
                        spans.add(title.span(1))
                        break
            matched = {name for name, pattern in patterns.items() if pattern.search(original)}
            if matched:
                for sentence in re.finditer(r'[^。！？!?；;\r\n]+[。！？!?；;]*', original):
                    if any(patterns[name].search(sentence[0]) for name in matched):
                        spans.add(sentence.span())
            if spans:
                references[rid] = [{'start': start, 'end': end, 'text': original[start:end]}
                                   for start, end in sorted(spans)]
            ranks[rid] = (2 if full_title and title.span(1) in spans else int(bool(spans)),
                          sum(len(owners_by_fragment[match]) == 1 for match in hits[rid]))
        return ranks, references


    def _effective_source_changes(state, owners, sources):
        changes = {}
        for owner in state.answer_requirements:
            if owner['id'] not in owners:
                continue
            current = owner.get('source_data_identities', {})
            remaining = set(current)
            for change in reversed(owner.get('business_changes', [])):
                if change.get('operation') != 'replace_source':
                    continue
                name, identity = change['replacement'], change['new_identity']
                if name in remaining:
                    remaining.remove(name)
                    if current[name] == identity == sources.get(name):
                        changes.setdefault(change['source_message_ref'], {})[name] = change
        return changes


    def _history_row_size(row):
        # Charge the separator too so the encoded array stays bounded.
        return len(encode(row).encode('utf-8')) + 1


    def _fit_business_rows(rows, budget, references, *, allow_excerpt):
        """Fit a whole business, preserving its references before spending on text."""
        size = _history_row_size
        if sum(map(size, rows)) <= budget:
            return rows
        if not allow_excerpt:
            return []

        def excerpt(row, text, sha, count):
            if count >= len(text):
                return row
            head = count * 2 // 3
            tail_start = len(text) - (count - head)
            quoted = {'head': text[:head], 'tail': text[tail_start:], 'tail_start': tail_start,
                      'original_chars': len(text), 'sha256': sha}
            if row['request_id'] in references:
                quoted['reference_spans'] = references[row['request_id']]
            return {**{key: value for key, value in row.items() if key != 'text'}, 'text_excerpt': quoted}

        texts = [row['text'] for row in rows]
        shas = [digest(text) for text in texts]
        minimum = 144
        packed = [excerpt(row, text, sha, minimum) for row, text, sha in zip(rows, texts, shas)]
        spare = budget - sum(map(size, packed))
        if spare < 0:
            return []
        # Keep shorter originals whole whenever possible, then fill out the
        # longer ones without taking away the other requests' literal excerpts.
        for i in sorted(range(len(rows)), key=lambda i: size(rows[i])):
            allowance = size(packed[i]) + spare
            if size(rows[i]) <= allowance:
                fitted = rows[i]
            else:
                fitted = packed[i]
                low, high = minimum + 1, len(texts[i]) - 1
                while low <= high:
                    count = (low + high) // 2
                    candidate = excerpt(rows[i], texts[i], shas[i], count)
                    if size(candidate) <= allowance:
                        fitted = candidate
                        low = count + 1
                    else:
                        high = count - 1
            packed[i] = fitted
            spare = allowance - size(fitted)
        return packed


    def _prior_business(loop, expanded, root, remaining, sources):
        """Offer verified old business candidates independently of conversational recency."""
        from data_agent.session.history import request_message_owners
        from .publication.runtime import read_answer

        selected = root.get('business_requirement_id')
        if selected == root['id']:
            selected = None
        state = loop.context.analysis_state
        members = [r for r in state.answer_requirements if r.get('request_root')
                   and r.get('lifecycle_status') == 'active' and r['id'] != root['id']]
        owners = {r['id'] for r in members if r.get('business_requirement_id') == r['id']}
        if selected:
            owners.intersection_update({selected})
        by_request = {r['source_message_ref']: r for r in members
                      if r.get('business_requirement_id') in owners}
        originals, answer_refs = {}, {}
        registered = {ref['answer_id']: ref for ref in state.accepted_answers}
        for request_id, message in request_message_owners(expanded):
            if request_id not in by_request or message.get('inherited_from'):
                continue
            if message.get('request_id') == request_id:
                if request_id in originals or by_request[request_id]['original_text'] != message.get('content'):
                    raise ContractError('execution_authorization_origin', '授权上下文原请求与规范历史不一致。')
                originals[request_id] = message['content']
            ref = message.get('answer_ref')
            if ref and registered.get(ref['answer_id']) == ref:
                answer_refs[request_id] = (ref, message.get('content'))

        if selected and set(originals) != set(by_request):
            raise ContractError('execution_authorization_origin', '所选旧业务的规范原请求缺失。')
        changes = _effective_source_changes(state, owners, sources)
        referenced, references = _referenced_prior_requests(
            root['original_text'], originals, by_request)
        ranked_owners = {}
        for rid, rank in referenced.items():
            if rid in references or selected:
                owner_id = by_request[rid]['business_requirement_id']
                ranked_owners[owner_id] = max(rank, ranked_owners.get(owner_id, (0, 0)))

        def priority(rid):
            item = by_request[rid]
            if item['business_requirement_id'] in ranked_owners and (item['id'] in owners or rid in changes or rid in references):
                title, overlap = ranked_owners[item['business_requirement_id']]
                return 0, -title, -overlap, item['id'] not in owners
            title, overlap = referenced[rid]
            return 1, -title, -overlap, item['id'] not in owners

        def verified_row(request_id):
            item = by_request[request_id]
            row = {'request_id': request_id, 'text': originals[request_id],
                   'business_id': item['business_requirement_id'],
                   'necessary_scope': deepcopy(item.get('necessary_scope'))}
            prior_answer = answer_refs.get(request_id)
            if prior_answer:
                ref, body = prior_answer
                try:
                    answer = read_answer(loop.session_id, ref)
                    snapshot = answer['source_snapshot']
                    if answer['body'] == body and any(
                            req.get('request_root') and req['source_turn'] == request_id
                            for req in snapshot['requirements']):
                        row['answer_ref'] = {'answer_id': answer['answer_id'],
                                             'content_sha256': answer['content_sha256'], 'sha256': ref['sha256']}
                        identities = snapshot['data_identities']
                        if identities:
                            row['source_identities'] = _source_view(identities)
                        if request_id in changes and any(
                                req.get('request_root') and req['id'] == item['id'] and req['source_turn'] == request_id
                                and req.get('business_request') == item.get('business_request')
                                for req in snapshot['requirements']):
                            proved = {effect['object']['identity'].get('change_sha256')
                                      for effect in snapshot['effects']
                                      if effect.get('action') == 'replace_current_analysis_source'
                                      and effect['details']['source_message_ref'] == request_id
                                      and effect['object']['identity'].get('business_requirement_id') == row['business_id']}
                            effective = {name: change['new_identity'] for name, change in changes[request_id].items()
                                         if digest(encode(change)) in proved and identities.get(name) == change['new_identity']}
                            if effective:
                                row['effective_source_identities'] = _source_view(effective)
                except (ValueError, OSError, KeyError, TypeError):
                    pass  # An unavailable answer grants no historical basis.
            return row

        groups = {}
        for rid in sorted(originals, key=priority):
            item = by_request[rid]
            owner_row = item['id'] in owners
            group = ('business', item['business_requirement_id']) if owner_row or rid in changes or rid in references else ('request', rid)
            groups.setdefault(group, []).append(rid)
        explicit, optional, exclude = [], [], set()
        incomplete = False
        remaining -= 2  # Array brackets for prior_business.
        for (kind, key), request_ids in groups.items():
            is_referenced = kind == 'business' and ranked_owners.get(key, (0, 0))[0] > 0
            if kind == 'business':
                request_ids.sort(key=lambda rid: by_request[rid]['id'] != key)
                has_original = by_request[request_ids[0]]['id'] == key
                # Prevent generic history from sending one piece of a group
                # that did not fit or has lost its original request.
                if is_referenced or len(request_ids) > 1 or not has_original:
                    exclude.update(request_ids)
                if not has_original:
                    incomplete |= is_referenced
                    continue
            if is_referenced:
                explicit.extend(request_ids)
            else:
                optional.append((key, request_ids))
        # Competing literal matches share the budget before any candidate
        # gets more text or unrelated history is considered.
        rows = _fit_business_rows([verified_row(rid) for rid in explicit], remaining, references, allow_excerpt=True)
        incomplete |= bool(explicit and not rows)
        bindings = {}
        for row in rows:
            answers = bindings.setdefault(row['business_id'], [])
            if 'answer_ref' in row:
                answers.append(row['answer_ref'])
        remaining -= sum(map(_history_row_size, rows))
        for key, request_ids in optional:
            if remaining <= 0:
                break
            allow_excerpt = len(request_ids) > 1 or key in ranked_owners
            if not allow_excerpt and len(encode(originals[request_ids[0]]).encode('utf-8')) >= remaining:
                continue
            group_rows = _fit_business_rows([verified_row(rid) for rid in request_ids], remaining, references,
                                            allow_excerpt=allow_excerpt)
            rows.extend(group_rows)
            remaining -= sum(map(_history_row_size, group_rows))
            exclude.update(row['request_id'] for row in group_rows)
        return rows, remaining, exclude, bindings, incomplete


    def _offered_answer_refs(request):
        return {row['answer_ref']['answer_id']:row['answer_ref']
                for key in ('prior_business','prior_requests') for row in request.get(key, ())
                if 'answer_ref' in row}


    def _attach_prior_answer_refs(loop, expanded, rows):
        if not rows:
            return
        from data_agent.session.history import request_message_owners
        from .publication.runtime import read_answer

        by_request = {row['request_id']:row for row in rows}
        registered = {ref['answer_id']:ref for ref in loop.context.analysis_state.accepted_answers}
        for request_id, message in request_message_owners(expanded):
            ref = message.get('answer_ref')
            if (request_id not in by_request or not ref or message.get('inherited_from')
                    or registered.get(ref['answer_id']) != ref):
                continue
            try:
                answer = read_answer(loop.session_id, ref)
            except (ValueError, OSError, KeyError, TypeError):
                continue
            if answer['body'] == message.get('content') and any(
                    req.get('request_root') and req['source_turn']==request_id
                    for req in answer['source_snapshot']['requirements']):
                by_request[request_id]['answer_ref'] = {k:ref[k] for k in ('answer_id','sha256')}


    def tool_definition(request):
        slots = sorted(request['tool_catalog'])
        if request['schema'] == LEGACY_SCHEMA:
            key = 'decisions'
            selection = {'type': 'object', 'additionalProperties': False,
                         'required': slots, 'properties': {slot: {'enum': ['allow', 'deny', 'unknown']}
                                                            for slot in slots}}
        else:
            key = 'allowed_slots'
            selection = {'type': 'array', 'uniqueItems': True, 'maxItems': len(slots)}
            if slots:
                selection['items'] = {'type': 'string', 'enum': slots}
        tool = {'name': CHANNEL, 'description': '提交本次独立执行许可；不是主回答、执行计划或完成裁决。',
            'parameters': {'type': 'object', 'additionalProperties': False,
                'required': [key, 'reason'], 'properties': {key: selection, 'reason': _reason_schema(request)}}}
        if _budget_policy(request) is not None:
            tool['parameters']['properties']['budget_profile'] = {'enum': list(BUDGET_PROFILES)}
        if request.get('history_selection'):
            rows = request['prior_business']
            if rows:
                tool['parameters']['properties']['history_business_id'] = {
                    'enum':sorted({row['business_id'] for row in rows})}
            answers = sorted(_offered_answer_refs(request))
            if answers:
                tool['parameters']['properties']['history_answer_id'] = {'enum':answers}
        return tool


    def _parse_decisions(request, original):
        if request['schema'] != LEGACY_SCHEMA and original.get('finish_reason') not in {'stop', 'tool_calls'}:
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
        return value


    def _session_root(loop):
        from data_agent.config import get_config
        base = get_config().sessions_resolved.resolve()
        root = (base / loop.session_id).resolve()
        if not root.is_relative_to(base):
            raise ContractError('execution_authorization_path', '授权原件会话路径越界。')
        return root


    def _write_original(loop, folder, name, value):
        phase = 'execution_authorization_original_resolve'
        try:
            root = _session_root(loop)
            path = root / 'request_execution_authorization' / folder / name
            phase = 'execution_authorization_original_mkdir'
            path.parent.mkdir(parents=True, exist_ok=True)
            phase = 'execution_authorization_original_resolve'
            if not path.resolve().is_relative_to(root / 'request_execution_authorization'):
                raise ContractError('execution_authorization_path', '授权原件路径越界。')
            raw = (encode(value) + '\n').encode('utf-8')
            phase = 'execution_authorization_original_write'
            # Exclusive creation preserves abandoned/unknown originals too. A conflict
            # is not a reason to reuse an unaccounted physical request.
            with path.open('xb') as stream:
                stream.write(raw)
            phase = 'execution_authorization_original_readback'
            stored = path.read_bytes()
        except OSError as exc:
            raise ContractError('execution_authorization_storage', '授权原件保存未完成。',
                                path=[name], phase=phase) from exc
        if stored != raw:
            raise ContractError('execution_authorization_storage', '授权原件写入回读不一致。',
                                path=[name], phase=phase)
        return {'path': path.relative_to(root).as_posix(),
                'sha256': 'sha256:' + hashlib.sha256(raw).hexdigest()}


    def _read_original(loop, reference):
        if (not isinstance(reference, dict) or set(reference) != {'path', 'sha256'}
                or not all(isinstance(reference[k], str) for k in reference)):
            raise ContractError('execution_authorization_original', '授权原件引用无效。')
        phase = 'execution_authorization_original_resolve'
        try:
            root = _session_root(loop)
            path = (root / reference['path']).resolve()
            if not path.is_relative_to(root / 'request_execution_authorization') or path.suffix != '.json':
                raise ContractError('execution_authorization_path', '授权原件引用越界。')
            phase = 'execution_authorization_original_read'
            raw = path.read_bytes()
        except OSError as exc:
            raise ContractError('execution_authorization_storage', '授权原件读取未完成。',
                                path=[reference['path']], phase=phase) from exc
        if 'sha256:' + hashlib.sha256(raw).hexdigest() != reference['sha256']:
            raise ContractError('execution_authorization_original', '授权原件SHA不一致。')
        # Request originals are already bounded by the real request-capacity owner;
        # do not silently add a smaller context cap to this read-only copy.
        dispatch = _dispatch_originals.get()
        if dispatch is None:
            return strict_loads(raw.decode('utf-8'), max_bytes=max(1, len(raw)))
        decoded = dispatch[0]
        key = (path, reference['sha256'])
        if key not in decoded:
            decoded[key] = strict_loads(raw.decode('utf-8'), max_bytes=max(1, len(raw)))
        return decoded[key]


    def _save_root(loop, root, record, *, key='execution_authorization'):
        state = loop.context.analysis_state
        before = deepcopy(root.get(key))
        revision = state.requirement_revision
        updated_at = state.updated_at
        root[key] = deepcopy(record)
        state.requirement_revision += 1
        loop.context.requirement_revision = state.requirement_revision
        phase = 'execution_authorization_root_write'
        try:
            from data_agent.utils.atomic_files import rollback_atomic_writes
            with rollback_atomic_writes():
                path = state.save()
                phase = 'execution_authorization_root_readback'
                stored = json.loads(path.read_text(encoding='utf-8'))
                current = [r for r in stored['answer_requirements'] if r.get('id') == root['id']]
                if (len(current) != 1 or current[0].get(key) != record
                        or stored['requirement_revision'] != state.requirement_revision):
                    raise ContractError('execution_authorization_storage', '授权根保存回读不一致。',
                                        phase=phase)
        except BaseException as exc:
            if before is None:
                root.pop(key, None)
            else:
                root[key] = before
            state.requirement_revision = revision
            state.updated_at = updated_at
            loop.context.requirement_revision = revision
            if isinstance(exc, OSError):
                raise ContractError('execution_authorization_storage', '授权根保存未完成。',
                                    path=[key], phase=phase) from exc
            raise
        # The first main request must be assembled only after durable permission.
        loop._prompt_cache_dirty = True
        loop._active_request_frame = None


    def _allowed(request, catalog, decisions):
        slots = (decisions['allowed_slots'] if request['schema'] != LEGACY_SCHEMA else
                 [slot for slot, choice in decisions['decisions'].items() if choice == 'allow'])
        if request['schema'] == SCOPED_SCHEMA:
            return {slot: digest(encode([catalog[slot]['contract_sha256'], request['proposed_actions'][slot]]))
                    for slot in slots}
        return {catalog[slot]['name']: catalog[slot]['contract_sha256'] for slot in slots}


    def _current_record(loop, canonical=None, *, historical=False):
        _, root, _, binding = canonical or _canonical(loop)
        record = root.get('execution_authorization')
        if record is None:
            return None
        if isinstance(record, dict):
            fields(record, {'schema', 'binding', 'status', 'input_digest', 'request_ref', 'allowed_contracts'},
                   {'response_ref', 'error_code', 'failure_ref', 'budget_selection'})
        if (not isinstance(record, dict) or record.get('schema') not in {SCOPED_SCHEMA, SCHEMA, LEGACY_SCHEMA}
                or record.get('binding') != binding
                or record.get('status') not in {'requested', 'decided', 'rejected', 'unavailable'}):
            raise ContractError('execution_authorization_identity', '本次执行许可身份或状态无效。')
        if not historical and record['schema'] != SCOPED_SCHEMA:
            raise ContractError('execution_not_authorized', '历史按名许可仅供查阅。',
                                fault_scope='call', recoverability='correct_proposal')
        original = _read_original(loop, record.get('request_ref'))
        dispatch = _dispatch_originals.get()
        verified = dispatch[1] if dispatch is not None else {}
        previous = verified.get(id(original))
        if previous is not None and previous[0] == record:
            _read_original(loop, record['response_ref'])
            return previous[1]
        request = original.get('input')
        catalog = original.get('tool_catalog_original')
        if (not isinstance(request, dict) or request.get('binding') != binding
                or request.get('schema') != record['schema']
                or digest(encode(request)) != record.get('input_digest')
                or original.get('system') != _request_instructions(request)
                or original.get('tools') != [tool_definition(request)]
                or not isinstance(catalog, dict) or digest(encode(catalog)) != request.get('catalog_sha256')
                or _catalog_view(catalog, request['schema']) != request.get('tool_catalog')
                or digest(encode(original.get('source_identities_original'))) != request.get('source_identities_sha256')
                or _source_view(original['source_identities_original']) != request.get('source_identities')):
            raise ContractError('execution_authorization_original', '授权请求原件与本次原根不一致。')
        decisions = {}
        if record['status'] == 'decided':
            response = _read_original(loop, record.get('response_ref'))
            decisions = _parse_decisions(request, response)
            # Old originals sealed a request-wide denial. Verify that decision
            # as recorded without allowing the old marker to grant new actions.
            allowed = {} if request.get('prior_reference_incomplete') else _allowed(request, catalog, decisions)
            if allowed != record.get('allowed_contracts'):
                raise ContractError('execution_authorization_original', '许可集合与原SDK裁决不一致。')
            selected = _selected_budget(request, decisions)
            if ((selected is None and 'budget_selection' in record)
                    or selected is not None and record.get('budget_selection') != selected):
                raise ContractError('execution_authorization_original', '原预算选择与实际SDK响应不一致。')
        else:
            if record.get('allowed_contracts') != {} or 'budget_selection' in record:
                raise ContractError('execution_authorization_original', '未取得有效授权的原请求不能含许可集合。')
            if record['status'] == 'rejected':
                original_response = _read_original(loop, record.get('response_ref'))
                try:
                    _parse_decisions(request, original_response)
                except ContractError as exc:
                    if exc.code != record.get('error_code'):
                        raise ContractError('execution_authorization_original', '原授权拒绝原因与原响应不一致。')
                else:
                    raise ContractError('execution_authorization_original', '有效授权不能伪装为非法响应。')
            elif record['status'] == 'unavailable':
                failure = _read_original(loop, record.get('failure_ref'))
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
                'prior_reference_incomplete': bool(request.get('prior_reference_incomplete')
                    or request.get('history_candidates_incomplete')),
                'historical_bindings': original.get('historical_bindings', {}),
                'history_business_id': decisions.get('history_business_id'),
                'history_answer_id': decisions.get('history_answer_id'),
                'offered_history_answers': _offered_answer_refs(request)}
        if record['status'] == 'decided':
            verified[id(original)] = (deepcopy(record), checked)
        return checked


    @dataclass(frozen=True)
    class AuthorizationFrame:
        session_id: str
        turn_id: str
        request_id: str
        request_json: str
        sources_json: str
        root_json: str
        requirement_revision: int
        budget_json: str | None
        execution_state: object

        def validate(self, loop):
            request = json.loads(self.request_json)
            names = [request['proposed_actions']['tool_' + str(i)]['name']
                     for i in range(len(request['proposed_actions']))]
            _, root, _, binding = _canonical(loop)
            state = loop.context.analysis_state
            if (loop._interrupt_event.is_set() or self.session_id != loop.session_id
                    or self.turn_id != loop._publication_turn_id or self.request_id != binding['request_id']
                    or binding != request['binding']
                    or state.requirement_revision != self.requirement_revision
                    or encode(root) != self.root_json
                    or encode(loop.context.workspace._publication_source_identities()) != self.sources_json
                    or digest(encode(_catalog(names))) != request['catalog_sha256']
                    or loop.context.turn_state is not self.execution_state
                    or _budget_fence(loop.context.turn_state) != self.budget_json):
                raise ContractError('stale_execution_authorization', '前置请求期间原文、来源、目录或原根已变化。')


    def authorization_needed(loop):
        history, root, _, _ = canonical = _canonical(loop)
        record = _current_record(loop, canonical)
        if record is not None:
            _apply_budget(loop, record, initial=True)
            return False
        return True


    def _research_allowed(source, name, loop=None, *, root=None, replacements=()):
        if name not in {'record_evidence_record', 'propose_hypotheses'}:
            return True
        from .request_language import QUOTED_HISTORY_NAME, keyword_group_state
        terms = ('竞争假设', '竞争性假设', 'competing hypotheses',
                 '竞争原因', '竞争性原因', '竞争解释', '竞争性解释',
                 'competing causes', 'competing explanations')
        if name == 'record_evidence_record':
            terms += ('研究备注', '记录证据', '登记证据', 'evidence note')
        if keyword_group_state(source['text'].casefold(), terms) == 'affirmative':
            return True
        if name == 'propose_hypotheses' and loop is not None:
            # An explicit original proposition to test is a hypothesis even
            # when the user asks to reconcile competing evidence for one claim.
            if re.search(r'(?:^|[，。；！？\n])\s*(?:请\s*)?检验\s*(?:' + QUOTED_HISTORY_NAME + ')',
                         source['text']):
                return True
            # Re-judging the already-registered hypothesis business after a
            # version change stays inside that business's own scope. A fresh
            # registration on any other business keeps the original terms.
            from .publication.turns import current_business_owner
            owner = current_business_owner(loop)
            state = loop.context.analysis_state
            research = {r.get('business_requirement_id') for r in state.hypothesis_sets}
            if owner and owner['id'] in research:
                return True
            if root is None:
                return False
            from .publication.requirements import upload_input_requested
            uploads = root.get('request_upload_sources', {})
            return any(
                root_req['id'] in research and root_req.get('business_requirement_id') == root_req['id']
                and root_req.get('lifecycle_status') == 'active'
                and old_name in root_req.get('source_data_identities', {})
                and new_name in uploads and upload_input_requested(root, new_name, 'reload_data', old_name)
                for root_req in state.answer_requirements for old_name, new_name in replacements)
        return False


    def _action(name, arguments, *, canonical=False):
        from .publication.native import operation_requested, operation_spec
        if operation_requested(name, arguments):
            return operation_spec(name, arguments)
        if canonical:
            from data_agent.tools.registry import registry
            try:
                if name in {'read_file', 'list_files'}:
                    from data_agent.tools.file_ops import _file_arguments
                    arguments = _file_arguments(name, arguments)
                else:
                    arguments = registry.get(name).effective_arguments(arguments)
            except (TypeError, ValueError) as exc:
                raise ContractError('operation_arguments', str(exc), fault_scope='call',
                                    recoverability='correct_proposal') from exc
        return {'name': name, 'arguments': deepcopy(arguments)}


    def _continuation_target(loop, root, arguments):
        from .publication.requirements import business_task_binding, selected_business_task

        binding = business_task_binding(loop.context)
        task, confirmed = selected_business_task(root, binding, arguments.get('task_id'))
        if task is None:
            if binding['task_ids']:
                return None, False  # Only the original record-only choice can proceed.
            raise ContractError('business_task_missing','没有当前可继续的原业务任务。',recoverability='finalize')
        owner = next(r for r in binding['tasks'] if r['id'] == task)
        sources = owner['source_data_identities'] or {}
        if not sources or any(binding['sources'].get(name) != identity for name, identity in sources.items()):
            raise ContractError('business_source_changed','原业务当前来源版本不可核。',recoverability='correct_proposal')
        return {'task_id':task, 'source_data_identities':sources}, confirmed

    def canonical_action_arguments(loop, name, arguments):
        if name == 'create_chart':
            from data_agent.tools.visualization import chart_input_arguments
            return chart_input_arguments(loop.context, arguments)
        return arguments


    def _proposal(loop, root, name, arguments):
        arguments = canonical_action_arguments(loop, name, arguments)
        result = {'name': name, 'action': _action(name, arguments, canonical=True)}
        confirmed = False
        if name == 'continue_analysis':
            result['business_target'], confirmed = _continuation_target(loop, root, arguments)
        return result, confirmed

    def _scoped_permitted(loop, root, tool, arguments, record):
        original = record['request_original']
        proposal, confirmed = _proposal(loop, root, tool.name, arguments)
        targets = (proposal.get('business_target'),)
        if targets[0] is not None and confirmed:
            targets += (None,)
        for slot in record['allowed_contracts']:
            frozen = original['input']['proposed_actions'][slot]
            row = original['tool_catalog_original'][slot]
            if (frozen['name'] != tool.name or frozen.get('business_target') not in targets
                    or not _same_tool_contract(tool, row)):
                continue
            action = frozen['action']
            if tool.name in {'read_file', 'list_files'}:
                actual = proposal['action']['arguments']
                offered = _action(tool.name, action['arguments'], canonical=True)['arguments']
                if encode(actual) == encode(offered) or (tool.name == 'read_file'
                        and actual.get('view') == 'accepted_answer' and offered['offset'] == 0
                        and {**actual, 'offset': 0} == offered):
                    return slot
            elif encode(proposal['action'] if 'defaults' in row['contract'] else _action(tool.name, arguments)) == encode(action):
                return slot
        return None

    def _history_projection(loop, history, root, sources):
        from data_agent.session.public_messages import _expanded_public_history
        from .publication.turns import AUXILIARY_HISTORY_BYTES

        try:
            expanded = _expanded_public_history(history.messages, loop.session_id, strict=True)
            return expanded, _prior_business(loop, expanded, root, AUXILIARY_HISTORY_BYTES - 2, sources)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            raise ContractError('execution_authorization_origin',
                                '同会话压缩归档不可核，未派发独立许可。') from exc


    def authorize_once(loop, *, proposed=(), rewrite=None):
        """Exactly one independent closed response per canonical request."""
        existing = _current_record(loop)
        if existing is not None:
            _apply_budget(loop, existing, initial=True)
            return
        from data_agent.llm.client import LLMClient, bind_request_frame, bind_request_purpose
        from data_agent.llm.request_policy import ONE_SHOT
        history, root, source, binding = _canonical(loop)
        if not proposed and rewrite is None:
            return
        sources = loop.context.workspace._publication_source_identities()
        catalog = _catalog([call.name for call in proposed])
        actions = {}
        if proposed:
            for index, call in enumerate(proposed):
                slot = 'tool_' + str(index)
                actions[slot], _ = _proposal(loop, root, call.name, call.arguments)
        from data_agent.web.blueprints.uploads import current_request_uploads
        schema = SCOPED_SCHEMA
        request = {'schema': schema, 'binding': binding,
            'current_request': source, 'source_identities': _source_view(sources),
            'source_identities_sha256': digest(encode(sources)), 'catalog_sha256': digest(encode(catalog)),
            'current_uploads': current_request_uploads(loop, binding['request_id']),
            'tool_catalog': _catalog_view(catalog, schema)}
        from .publication.turns import prior_request_context
        try:
            expanded, projection = _history_projection(loop, history, root, sources)
            business, remaining, exclude, historical_bindings, incomplete = projection
            request['prior_business'] = business
            if incomplete:
                request['history_candidates_incomplete'] = True
            prior_context = prior_request_context(loop.session_id, history, binding['request_id'],
                expanded=expanded, remaining=remaining, exclude=exclude)
            _attach_prior_answer_refs(loop, expanded, prior_context)
            while prior_context and len(encode(prior_context).encode('utf-8')) > remaining + 2:
                prior_context.pop(0)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            raise ContractError('execution_authorization_origin',
                                '同会话压缩归档不可核，未派发独立许可。') from exc
        if prior_context:
            request['prior_requests'] = prior_context
        offered_answers = _offered_answer_refs(request)
        if not incomplete and (offered_answers or len(historical_bindings)>1):
            request['history_selection'] = True
            if offered_answers:
                request['rewrite_authorization'] = True
        request['proposed_actions'] = actions
        if rewrite:
            request['proposed_rewrite'] = rewrite
        request['reason_sources'] = {'current_request': {
            'source_message_ref':binding['request_id'], 'source_sha256':binding['source_sha256']}}
        execution_state = loop.context.turn_state
        # A late proposal cannot replace a budget already used by local actions.
        if execution_state is not None and not (
                execution_state.tool_calls or execution_state.fallback_calls or execution_state._call_order
                or execution_state.seen_calls or execution_state.successful_calls or execution_state.tool_receipt_ids):
            policy = _new_budget_policy(loop, binding)
            if policy is not None:
                request['budget_policy'] = policy
                execution_state._authorization_pending_binding = (loop.session_id, binding['request_id'])
        client = loop.auxiliary_llm_client or loop.client
        if isinstance(client, LLMClient):
            client = client.for_purpose(request_policy=ONE_SHOT)
        tools = [tool_definition(request)]
        folder = 'authorization_' + digest(encode([binding, 'C14'])).removeprefix('sha256:')[:24]
        instructions = _request_instructions(request)
        request_ref = _write_original(loop, folder, 'request.json',
            {'input': request, 'system': instructions, 'tools': tools,
             'tool_catalog_original': catalog, 'source_identities_original': sources,
             'historical_bindings': historical_bindings})
        record = {'schema': schema, 'binding': binding, 'status': 'requested',
                  'input_digest': digest(encode(request)), 'request_ref': request_ref,
                  'allowed_contracts': {}}
        _save_root(loop, root, record)
        frame = AuthorizationFrame(loop.session_id, loop._publication_turn_id, source['request_id'],
                                   encode(request), encode(sources), encode(root),
                                   loop.context.analysis_state.requirement_revision,
                                   _budget_fence(execution_state), execution_state)
        loop._execution_authorization_client = client
        try:
            if loop._interrupt_event.is_set():
                raise ContractError('cancelled', '前置请求已取消，未派发新的授权调用。')
            with bind_request_purpose('execution_authorization'), bind_request_frame(frame):
                response = client.chat([{'role': 'user', 'content': encode(request)}],
                                       system=instructions, tools=tools)
            if getattr(response, 'request_frame', None) is not frame:
                raise ContractError('execution_authorization_identity', '前置响应不属于本次独立调用。')
            frame.validate(loop)
        except Exception as exc:
            # No request is retried and no transport error becomes a semantic
            # unknown. The original turn failure/stop path still receives it.
            if root.get('execution_authorization') == record:
                try:
                    failure_ref = _write_original(loop, folder, 'failure.json',
                        {'error_type': type(exc).__name__, 'code': getattr(exc, 'code', None),
                         'physical_outcome': 'not_determined_here'})
                    _save_root(loop, root, dict(record, status='unavailable', failure_ref=failure_ref))
                except Exception as persistence_error:
                    exc.add_note('Authorization failure-original persistence also failed: ' + type(persistence_error).__name__)
            raise
        finally:
            if getattr(loop, '_execution_authorization_client', None) is client:
                loop._execution_authorization_client = None
        original = {'text': response.text, 'finish_reason': response.finish_reason, 'tool_calls': [
            {'id': c.id, 'name': c.name, 'arguments': c.arguments, 'raw_arguments': c.raw_arguments}
            for c in response.tool_calls]}
        response_ref = _write_original(loop, folder, 'response.json', original)
        try:
            decisions = _parse_decisions(request, original)
        except ContractError as exc:
            completed = dict(record, status='rejected', response_ref=response_ref, error_code=exc.code)
        else:
            completed = dict(record, status='decided', response_ref=response_ref,
                             allowed_contracts=_allowed(request, catalog, decisions))
            selected = _selected_budget(request, decisions)
            if selected is not None:
                completed['budget_selection'] = selected
        _save_root(loop, root, completed)
        _apply_budget(loop, completed, initial=True)


    def verify_recorded_source_change(context, root, original, receipts):
        """Verify authorization provenance of completed same-request effects."""
        from types import SimpleNamespace
        from data_agent.config import get_config

        operations = []
        for receipt in receipts:
            name = receipt.get('tool_name')
            if (name not in {'load_data', 'reload_data', 'replace_current_analysis_source'}
                    or receipt.get('request_requirement_id') != root['id']
                    or root['id'] not in receipt.get('requirement_ids', ()) or receipt.get('exploration_only')):
                return False
            action = _action(name, receipt['arguments'])
            before = receipt.get('operation_binding', {})
            if before.get('session_id') != context.session_id or before.get('operation') != action:
                return False
            operations.append({'name': name, 'action': action})
        cfg = get_config()
        binding = {'session_id': context.session_id, 'request_id': root['source_message_ref'],
                   'source_sha256': digest(original), 'project_name': context.project_name,
                   'project_root': str(cfg.project_resolved.resolve()),
                   'sessions_root': str(cfg.sessions_resolved.resolve())}
        loop = SimpleNamespace(session_id=context.session_id)
        record = _current_record(loop, (None, root, None, binding), historical=True)
        if not operations or record is None or record['status'] != 'decided':
            return False
        allowed = record['allowed_contracts']
        if record['schema'] != SCOPED_SCHEMA:
            return all(operation['name'] in allowed for operation in operations)
        request = record['request_original']['input']
        proposed = request['proposed_actions']
        return all(operation in (proposed[slot] for slot in allowed) for operation in operations)


    def discoverable_tool_names(loop):
        """Registry metadata remains separate from permission to execute a proposal."""
        from data_agent.tools.registry import registry
        _, root, source, _ = _canonical(loop)
        # Discover a hypothesis proposal before the actual replacement only
        # where the original names a current uploaded replacement.
        uploads = root.get('request_upload_sources', {})
        replacements = [(name, uploaded) for req in loop.context.analysis_state.answer_requirements
                        if req.get('request_root') and req.get('business_requirement_id') == req['id']
                        for name in req.get('source_data_identities', {})
                        for uploaded in uploads] if uploads else ()
        return frozenset(name for name in registry.tool_names
                         if _research_allowed(source, name, loop, root=root, replacements=replacements))


    def _advance_input_sources(loop, root, record, current):
        from .publication.native import INPUT_OPERATIONS, resolve_operation_effect

        original = record['request_original']
        expected = dict(original['source_identities_original'])
        inputs = [original['input']['proposed_actions'][slot]['action'] for slot in record['allowed_contracts']
                  if original['input']['proposed_actions'][slot]['name'] in INPUT_OPERATIONS]
        if expected == current or not inputs:
            return expected
        for receipt in loop.context.analysis_state.tool_receipts:
            binding = receipt.get('operation_binding') or {}
            action = binding.get('operation')
            if receipt.get('request_requirement_id') != root['id'] or action not in inputs:
                continue
            target = action['arguments']['name']
            if expected.get(target, {}) != binding.get('target_before') or current.get(target) == expected.get(target):
                continue
            try:
                effect = resolve_operation_effect(session_id=loop.session_id, receipt_id=receipt['id'])
            except ContractError:
                continue
            writes = effect.get('source_writes', {}) if effect else {}
            if writes and all(current.get(name) == identity for name, identity in writes.items()):
                expected.update(writes)
        return expected


    def _request_input_identities(loop, root, record):
        """Inputs an approved slot may actually read: bound obligations,
        ticket-verified input requests, proposed business targets. A plain
        upload ticket or a pre-existing same-name object is none of these."""
        from .local_analysis_permission import authorized_request_inputs
        from .publication.requirements import analysis_obligation_sources
        bound = analysis_obligation_sources(root)
        inputs = dict(bound)
        inputs.update({name: identity for name, identity in authorized_request_inputs(loop, root).items()
                       if name not in bound})
        for proposal in record['request_original']['input']['proposed_actions'].values():
            inputs.update({name: identity for name, identity
                           in ((proposal.get('business_target') or {}).get('source_data_identities', {}) or {}).items()
                           if name not in bound})
        return inputs


    def _bounded_chart_license(loop, root, tool, arguments, record):
        """One host-verified evidence chart per this request's approved
        comparison; the original request keeps its single C14."""
        if (tool is None or tool.name != 'create_chart' or not isinstance(arguments, dict)
                or arguments.get('purpose') != 'evidence' or arguments.get('evidence_ids')
                or arguments.get('result_ref') or arguments.get('data_json')
                or arguments.get('aggregation') or arguments.get('scale_mode') != 'raw'
                or arguments.get('chart_type') not in {'bar', 'line'}):
            return False
        from .publication.requirements import original_chart_requested
        if not original_chart_requested(root):
            return False
        dataset = arguments.get('data')
        if not isinstance(dataset, str) or not dataset:
            return False
        if record is None or record.get('status') != 'decided':
            return False
        original = record['request_original']
        if not any(slot in record['allowed_contracts']
                   and item['name'] == 'compare_periods'
                   and item['action']['arguments'].get('name') == dataset
                   for slot, item in original['input']['proposed_actions'].items()):
            return False
        receipts = [r for r in loop.context.analysis_state.tool_receipts
                    if r.get('request_requirement_id') == root['id']
                    and r.get('tool_name') == 'compare_periods'
                    and r.get('arguments', {}).get('name') == dataset]
        if not receipts:
            return False
        args = receipts[-1]['arguments']
        metrics = [metric for metric in (args.get('metrics') or []) if isinstance(metric, str)]
        if (args.get('date_col') != arguments.get('x_col')
                or arguments.get('y_col') not in metrics):
            return False
        identity = loop.context.workspace._publication_data_identity(dataset)
        return bool(identity and loop.context.workspace._receipt_identity_matches(dataset, identity))


    def require_tool_permission(loop, name, arguments=None):
        from data_agent.tools.registry import registry
        from .local_analysis_permission import (check_scoped_analysis_proposal, check_unit_proposal,
            current_analysis_sources, current_request_local_permission, deny_action, scoped_child_permission)
        from .publication.requirements import analysis_obligation_sources
        canonical = _canonical(loop)
        _, root, source, _ = canonical
        record = _current_record(loop, canonical)
        if isinstance(arguments, dict):
            arguments = canonical_action_arguments(loop, name, arguments)
        _apply_budget(loop, record)
        if not _research_allowed(source, name, loop):
            deny_action()
        child_permission = scoped_child_permission(loop, root, name, arguments)
        if child_permission is False:
            deny_action()
        tool = registry.get(name)
        check_scoped_analysis_proposal(loop, root, name, arguments, child_permission=child_permission)
        if name == 'read_file' and record and record['status'] == 'decided':
            from .publication.answer_source import inherited_source_read
            if inherited_source_read(loop, getattr(loop, '_active_request_frame', None), root, arguments):
                return
        bound = current_analysis_sources(loop, analysis_obligation_sources(root))
        if child_permission or current_request_local_permission(loop, root, name, arguments, bound):
            check_unit_proposal(loop, name, arguments)
            return
        if name == 'create_chart' and isinstance(arguments, dict) and _bounded_chart_license(
                loop, root, tool, canonical_action_arguments(loop, name, arguments), record):
            return
        if record is not None:
            if tool is not None and isinstance(arguments, dict):
                if _scoped_permitted(loop, root, tool, arguments, record):
                    original = record['request_original']
                    if name == 'describe_dataset' and any(
                            arguments['name'] in (proposal.get('business_target') or {}).get('source_data_identities', {})
                            for proposal in original['input']['proposed_actions'].values()):
                        from .publication.requirements import request_business_owners
                        owners = request_business_owners(loop.context.analysis_state, root)
                        if not any(arguments['name'] in owner.get('source_data_identities', {}) for owner in owners.values()):
                            deny_action()
                    before = original['source_identities_original']
                    current = loop.context.workspace._publication_source_identities()
                    frame = getattr(loop, '_active_request_frame', None)
                    if (frame is not None
                            and getattr(loop, '_late_authorization', None) == (frame, _record_identity(record))
                            and json.loads(frame.sources_json) == before):
                        # The admission owner advances this view only after an
                        # actual operation effect from this same response.
                        frame.validate_admission(loop)
                        before = json.loads(frame.admitted_sources(loop))
                    else:
                        before = _advance_input_sources(loop, root, record, current)
                    inputs = _request_input_identities(loop, root, record)
                    bound_now = analysis_obligation_sources(root)
                    # A registration this response failed leaves its datasets
                    # without a bound obligation; a later corrected, bound
                    # registration re-admits them.
                    denied = getattr(loop, '_registration_denied_datasets', frozenset()) - bound_now.keys()
                    # Input operations own their write targets elsewhere; every
                    # other tool's dataset arguments are read targets here.
                    from .execution_scope import dataset_arguments_for_tool
                    from .publication.native import INPUT_OPERATIONS
                    read_targets = ([value for value in dataset_arguments_for_tool(registry, name, arguments)
                                     if isinstance(value, str)]
                                    if name not in INPUT_OPERATIONS else [])
                    dataset = read_targets[0] if read_targets else None
                    if isinstance(dataset, str) and dataset in denied:
                        pass  # The dependent read waits for the corrected proposal.
                    elif read_targets and inputs:
                        # An approved slot reads only an input of this request
                        # at its current verified version; a same-name object
                        # from another turn is not that input.
                        originals = original['source_identities_original']
                        writes = {n for n, identity in before.items() if originals.get(n) != identity}
                        expected = {target: inputs.get(target) or (before.get(target) if target in writes else None)
                                    for target in read_targets}
                        if all(identity and current.get(target) == identity
                               for target, identity in expected.items()):
                            return
                        if any(target in inputs and current.get(target) != inputs[target]
                               for target in read_targets):
                            raise ContractError('stale_request_source',
                                '本请求输入的当前来源版本已变化，不能按旧版本执行。',
                                fault_scope='call', recoverability='correct_proposal')
                        if all(target not in before and target not in current
                               and not loop.context.workspace._publication_dataset_exists(target)
                               for target in read_targets):
                            raise ContractError('dataset_missing', '当前会话缺少所请求的数据集。',
                                                path=['name'], fault_scope='call', recoverability='correct_proposal')
                    elif isinstance(dataset, str):
                        if dataset in before and current.get(dataset) == before[dataset]:
                            return
                        if (dataset not in before and dataset not in current
                                and not loop.context.workspace._publication_dataset_exists(dataset)):
                            raise ContractError('dataset_missing', '当前会话缺少所请求的数据集。',
                                                path=['name'], fault_scope='call', recoverability='correct_proposal')
                    elif current == before:
                        return
        if name == 'start_analysis' and isinstance(arguments, dict):
            datasets = arguments.get('datasets')
            if isinstance(datasets, list) and getattr(loop, '_registration_denied_datasets', None) is not None:
                loop._registration_denied_datasets = frozenset(
                    set(loop._registration_denied_datasets) | {str(d) for d in datasets})
        if record and record['status'] == 'decided' and isinstance(arguments, dict):
            try:
                deny_action()
            except ContractError as exc:
                exc.closed_denial_proof = {
                    'request_ref': deepcopy(record['request_ref']), 'response_ref': deepcopy(record['response_ref']),
                    'tool_name': name, 'request_id': record['binding']['request_id'],
                    'arguments_sha256': digest(encode(arguments)), 'status': 'closed_nonpermission',
                }
                raise
        deny_action()


    def pending_action_proposals(loop, calls):
        from .local_analysis_permission import (current_analysis_sources,
                                                current_request_local_permission, scoped_child_permission)
        from .publication.requirements import analysis_obligation_sources
        from data_agent.tools.registry import registry
        canonical = _canonical(loop)
        source = canonical[2]
        root = canonical[1]
        if _current_record(loop, canonical) is not None:
            return ()
        replacements = [(call.arguments['data'], call.arguments['replacement']) for call in calls
                        if call.name == 'replace_current_analysis_source'
                        and not registry.get(call.name).argument_errors(call.arguments)]
        bound = current_analysis_sources(loop, analysis_obligation_sources(root))
        proposed = []
        for call in calls:
            tool = registry.get(call.name)
            if tool is None or tool.argument_errors(call.arguments):
                continue
            candidates = [pair for pair in replacements if pair[1] == call.arguments.get('data')]
            if not _research_allowed(source, call.name, loop, root=root, replacements=candidates):
                continue
            if (current_request_local_permission(loop, root, call.name, call.arguments, bound)
                    or scoped_child_permission(loop, root, call.name, call.arguments) is True):
                continue
            if (call.name == 'describe_dataset' and call.arguments['name'] in bound_analysis_sources(root)
                    and not call.arguments.get('source_unit_columns')):
                # The original closed measurement owns denial of wrong args.
                # A semantic vote cannot expand this known scope.
                continue
            if call.name == 'continue_analysis':
                try:
                    _continuation_target(loop, root, call.arguments)
                except ContractError:
                    continue  # Dispatch returns the original target fault.
            # Catalog visibility is not authorization. Every well-formed
            # proposal of this response stays visible to the one SDK decision;
            # the dispatch-side guards own each precise rejection.
            proposed.append(call)
        return tuple(proposed)


    def authorize_proposed_actions(loop, frame, calls):
        from data_agent.tools.registry import registry
        frame.validate_admission(loop)
        for call in calls:
            frame.require_offered_tool(loop, registry, call.name)
        authorize_once(loop, proposed=calls)
        _accept_authorization_frame(loop, frame)

    def authorize_rewrite(loop, frame, arguments):
        canonical = _canonical(loop)
        root = canonical[1]
        if root.get('request_upload_sources') or _current_record(loop, canonical) is not None:
            return
        frame.validate(loop)
        answer = json.loads(frame.view_json).get('answer_slots', {}).get(arguments['source_answer'])
        baseline = json.loads(frame.products_json).get('baseline_views', {}).get(answer)
        if not baseline:
            return
        authorize_once(loop, rewrite={'answer_ref': baseline['answer_ref'],
                                      'scope': arguments['scope'], 'audience': arguments['audience']})
        _accept_authorization_frame(loop, frame)

    def _accept_authorization_frame(loop, frame):
        loop._late_authorization = (frame, _record_identity(_current_record(loop)))
        # Advance only this response's admission checkpoint, just as for a
        # committed native action. No new model response or source view exists.
        state = loop.context.analysis_state
        loop._active_request_frame = frame
        loop._native_admission_state = (frame, (state.requirement_revision, encode(state.analysis_plan or {}),
            encode([r for r in state.answer_requirements if r.get('lifecycle_status') == 'active']), frame.sources_json))


    def prompt_hint(loop):
        canonical = _canonical(loop)
        record = _current_record(loop, canonical)
        if bound_analysis_sources(canonical[1]):
            return ('当前只读分析按本轮附件、工具和实际参数由宿主派发前逐项核权；发现不等于许可。'
                    '必要结果由原回执直接交付。')
        return ('本轮受控动作逐个核原问、对象版本及参数。目录、附件与业务登记均不授予计算权限。'
                + ('已明确的相关动作可在同批逐项提议。' if record is None
                   else '本轮独立许可已使用。仅能派发获准的精确动作或宿主可独立核定的动作。'))


    def require_historical_business(loop, business_id, *, confirmed=False):
        record = _current_record(loop)
        if not record or confirmed:
            return
        selected = record.get('history_business_id')
        if record['prior_reference_incomplete'] or selected not in (None, business_id):
            raise ContractError('execution_reference_unresolved', '本动作未绑定本次原问的明确历史业务。',
                                fault_scope='call', recoverability='correct_proposal')

    def require_resolved_reference(loop, answer_ref, *, arguments=None):
        from .publication.requirements import analysis_obligation_sources
        canonical = _canonical(loop)
        record = _current_record(loop, canonical)
        if record is None:
            raise ContractError('execution_rewrite_scope',
                '原答尚未获本轮精确许可。请先明确本轮业务提议或核实原答。')
        if analysis_obligation_sources(canonical[1]):
            # A single-source rewrite cannot settle an independent upload
            # obligation. The ordinary submission consumes those receipts.
            raise ContractError('execution_rewrite_scope',
                '本请求还有独立附件分析。请按实际业务和回执提交，单独改写原答不能完成本轮。')
        if record['status'] != 'decided':
            raise ContractError('execution_reference_unresolved', '独立许可未确定，未选用原答。')
        selected_answer = record.get('history_answer_id')
        offered = record['offered_history_answers'].get(selected_answer)
        bindings = record['historical_bindings']
        selected_business = record.get('history_business_id')
        if (not offered or any(offered[key] != answer_ref[key] for key in ('answer_id','sha256'))
                or bindings and not any(ref['answer_id']==selected_answer and ref['sha256']==offered['sha256']
                    for owner, refs in bindings.items() if selected_business in (None, owner) for ref in refs)):
            raise ContractError('execution_reference_unresolved', '选定原答未取得本次精确历史许可，未选用原答。')
        if arguments is not None:
            request = record['request_original']['input']
            rewrite = request.get('proposed_rewrite')
            if rewrite is not None:
                permitted = rewrite == {'answer_ref': answer_ref, 'scope': arguments['scope'], 'audience': arguments['audience']}
            else:
                selected_reads = (request['proposed_actions'][slot] for slot in record['allowed_contracts'])
                permitted = any(action['name'] == 'read_file' and call.get('view') == 'accepted_answer'
                    and call['path'] == answer_ref['path'] and call['scope'] == arguments['scope']
                    and call['expected_sha256'].removeprefix('sha256:') == answer_ref['sha256'].removeprefix('sha256:')
                    for action in selected_reads for call in (action['action']['arguments'],))
            if not permitted:
                raise ContractError('execution_rewrite_scope', '本次许可没有选定原答的同范围改写或来源读取。')

    def rejected_publication_boundary(loop):
        # Only a recorded failure needs this extra projection. Decided normal
        # paths keep their existing checks and incur no additional proof read.
        _, root, _, _ = _canonical(loop)
        if root.get('execution_authorization', {}).get('status') != 'rejected':
            return None
        record = _current_record(loop)  # Re-check the original SDK rejection.
        return {'source_message_ref':record['binding']['request_id'],
                'status':'rejected', 'error_code':record['error_code']}

    def _record_identity(record):
        if record is None:
            return None
        return {key: deepcopy(record.get(key)) for key in
                ('schema', 'binding', 'status', 'input_digest', 'request_ref', 'response_ref')}

    def permission_identity(loop):
        """Pin existing originals, never a cached permission decision."""
        _validate_permission_owner()
        record = _current_record(loop)
        return _record_identity(record)

    def inspect_permission(loop, pinned, name):
        """Separate a stable closed non-permission from an altered contract."""
        _validate_permission_owner()
        canonical = _canonical(loop)
        record = _current_record(loop, canonical)
        identity = _record_identity(record)
        late = getattr(loop, '_late_authorization', None)
        if identity != pinned and not (pinned is None and late == (loop._active_request_frame, identity)):
            raise ContractError('execution_authorization_identity', '本帧原执行许可身份发生变化。')
        if record is not None:
            from data_agent.tools.registry import registry
            definition = registry.get(name)
            if any(row['name'] == name and (definition is None
                   or not _same_tool_contract(definition, row))
                   for row in record['request_original']['tool_catalog_original'].values()):
                raise ContractError('tool_contract_changed', '原C14钉扎的完整工具合同或执行者已变化。')


    def _same_tool_contract(definition, row):
        contract = _tool_contract(definition, exact='defaults' in row['contract'])
        return digest(encode(contract)) == row['contract_sha256']


    def _validate_permission_owner():
        if any(fn.__code__ is not code for fn, code in permission_owner_codes):
            raise ContractError('execution_authorization_owner', '真实执行许可所有者已变化，不能恢复提议。')

    # Only immutable code identities are pinned; records/sources/contracts are
    # re-read on every inspection. Public module aliases confer no authority.
    permission_owner_codes = tuple((fn, fn.__code__) for fn in
        (permission_identity, inspect_permission, _validate_permission_owner, require_tool_permission,
         _canonical, _current_record, _read_original, _tool_contract, _same_tool_contract,
         canonical_action_arguments, _action, _scoped_permitted, _advance_input_sources,
         _parse_decisions, _allowed, _request_input_identities, _record_identity))
    return authorization_needed, authorize_once, require_tool_permission, prompt_hint, validate_execution_budget, rejected_publication_boundary, pending_action_proposals, authorize_proposed_actions, permission_identity, inspect_permission, discoverable_tool_names, verify_recorded_source_change, require_resolved_reference, require_historical_business, authorize_rewrite, canonical_action_arguments


(authorization_needed, authorize_once, require_tool_permission, prompt_hint, validate_execution_budget, rejected_publication_boundary, pending_action_proposals, authorize_proposed_actions, permission_identity, inspect_permission, discoverable_tool_names, verify_recorded_source_change, require_resolved_reference, require_historical_business, authorize_rewrite, canonical_action_arguments) = _create_execution_authorization_owner()
del _create_execution_authorization_owner
