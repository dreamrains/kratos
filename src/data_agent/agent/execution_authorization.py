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
    from datetime import datetime, timezone
    import hashlib
    import json
    import re
    from pathlib import Path

    from .publication.contracts import ContractError, digest, encode, fields, strict_loads
    from .execution_control import ToolExecutionBudget as BudgetDefinition
    from .local_analysis_permission import bound_analysis_sources


    SCOPED_SCHEMA = 'request_execution_authorization.v3'
    CHANNEL = 'submit_authorization'
    MAX_RESPONSE_BYTES = 64000
    INSTRUCTION_PREFIX = (
        '独立核对本请求允许的操作，只通过唯一submit_authorization返回，不执行操作、不制定计划、不判完成。'
        'current_request是本次原文，prior_requests及prior_business仅帮助解析继续/代词，不能沿用历史授权。'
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
        instructions = (INSTRUCTION_PREFIX + '仅核 proposed_actions 中实际提出的工具、对象和参数是否为原问授权。'
                        '只返回允许的槽位和原问依据 current_request；未知、越界或与本次原问无关均不选。')
        if _budget_policy(request) is not None:
            instructions += BUDGET_INSTRUCTIONS
        if request.get('proposed_rewrite'):
            instructions += ' 本次仅有指定原答和表达范围提议。仅当原问授权这份准确原答及范围时选其 history_answer_id。'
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
                instructions += ('改写须从 prior_business 或 prior_requests 选择原问所指的准确 history_answer_id。'
                                 '仅选择能独立确定的对象，单一候选也不能默认授予改写。依据不足留空。')
            else:
                instructions += '改写须同时给准确 history_answer_id。仅选择能独立确定的对象，依据不足留空。'
        if request.get('history_candidates_incomplete'):
            instructions += ' 字面匹配的业务依据超限或不全，不能凭剩余历史确定该指代；需依赖该指代的许可保持未确定。'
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


    def _new_budget_policy(loop, binding, *, delayed=False):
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
            if delayed:
                # Exploration or confirmation already produced local effects.
                # A later C14 may still record the request's default profile,
                # but no selection can expand the remaining original allowance.
                restrictions[key] = actual
            elif budget.profile != 'analysis' or actual < default:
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
        from data_agent.agent.request_context import current_request_root, request_source_view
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


    def _catalog_view(catalog):
        index = {}
        for slot, row in catalog.items():
            contract = row['contract']
            capability = contract['capability'] or {}
            description = contract['definition']['description'].split('\n能力与前提：', 1)[0]
            index[slot] = {'name': row['name'], 'description': description[:200], 'origin': contract['origin']}
            index[slot].update({key: capability[key] for key in
                ('category', 'risk_level', 'requires_confirmation') if key in capability})
        return index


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


    def _effective_source_changes(members, owners, sources):
        changes = {}
        for owner in members:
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


    def _prior_business(loop, messages, root, remaining, sources, read_prior):
        """Offer verified old business candidates independently of conversational recency."""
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
        originals = {}
        for request_id, message in messages:
            if request_id not in by_request or message.get('inherited_from'):
                continue
            if message.get('request_id') == request_id:
                if request_id in originals or by_request[request_id]['original_text'] != message.get('content'):
                    raise ContractError('execution_authorization_origin', '授权上下文原请求与规范历史不一致。')
                originals[request_id] = message['content']

        if selected and set(originals) != set(by_request):
            raise ContractError('execution_authorization_origin', '所选旧业务的规范原请求缺失。')
        changes = _effective_source_changes(members, owners, sources)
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
            origin = read_prior(request_id)
            if origin is not None:
                answer, message = origin.answer, origin.message
                try:
                    snapshot = answer['source_snapshot']
                    row['answer_ref'] = {'answer_id': answer['answer_id'], 'content_sha256': answer['content_sha256'],
                                         'sha256': message['answer_ref']['sha256']}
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


    def tool_definition(request):
        slots = sorted(request['tool_catalog'])
        selection = {'type': 'array', 'uniqueItems': True, 'maxItems': len(slots)}
        if slots:
            selection['items'] = {'type': 'string', 'enum': slots}
        tool = {'name': CHANNEL, 'description': '提交本次独立执行许可；不是主回答、执行计划或完成裁决。',
            'parameters': {'type': 'object', 'additionalProperties': False,
                'required': ['allowed_slots', 'reason'],
                'properties': {'allowed_slots': selection, 'reason': _reason_schema(request)}}}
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
        return {slot: digest(encode([catalog[slot]['contract_sha256'], request['proposed_actions'][slot]]))
                for slot in decisions['allowed_slots']}


    def _current_record(loop, canonical=None):
        _, root, _, binding = canonical or _canonical(loop)
        record = root.get('execution_authorization')
        if record is None:
            return None
        if isinstance(record, dict):
            fields(record, {'schema', 'binding', 'status', 'input_digest', 'request_ref', 'allowed_contracts'},
                   {'response_ref', 'error_code', 'failure_ref', 'budget_selection'})
        if (not isinstance(record, dict) or record.get('binding') != binding
                or record.get('status') not in {'requested', 'decided', 'rejected', 'unavailable'}):
            raise ContractError('execution_authorization_identity', '本次执行许可身份或状态无效。')
        if record['schema'] != SCOPED_SCHEMA:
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
                or _catalog_view(catalog) != request.get('tool_catalog')
                or digest(encode(original.get('source_identities_original'))) != request.get('source_identities_sha256')
                or _source_view(original['source_identities_original']) != request.get('source_identities')):
            raise ContractError('execution_authorization_original', '授权请求原件与本次原根不一致。')
        decisions = {}
        if record['status'] == 'decided':
            response = _read_original(loop, record.get('response_ref'))
            decisions = _parse_decisions(request, response)
            allowed = _allowed(request, catalog, decisions)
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
                'history_candidates_incomplete': bool(request.get('history_candidates_incomplete')),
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
        archive_digests: tuple

        def validate(self, loop):
            from data_agent.session.history import verify_canonical_transcript

            request = json.loads(self.request_json)
            names = [request['proposed_actions']['tool_' + str(i)]['name']
                     for i in range(len(request['proposed_actions']))]
            history, root, _, binding = _canonical(loop)
            state = loop.context.analysis_state
            if (loop._interrupt_event.is_set() or self.session_id != loop.session_id
                    or self.turn_id != loop._publication_turn_id or self.request_id != binding['request_id']
                    or binding != request['binding']
                    or history.sha256 != request['current_request']['history_digest']
                    or state.requirement_revision != self.requirement_revision
                    or encode(root) != self.root_json
                    or encode(loop.context.workspace._publication_source_identities()) != self.sources_json
                    or digest(encode(_catalog(names))) != request['catalog_sha256']
                    or loop.context.turn_state is not self.execution_state
                    or _budget_fence(loop.context.turn_state) != self.budget_json):
                raise ContractError('stale_execution_authorization', '前置请求期间原文、来源、目录或原根已变化。')
            try:
                for name, sha in self.archive_digests:
                    verify_canonical_transcript(loop.session_id, name, sha)
            except (OSError, ValueError) as exc:
                raise ContractError('stale_execution_authorization', '前置请求期间原归档字节已变化。') from exc


    def authorization_needed(loop):
        history, root, _, _ = canonical = _canonical(loop)
        record = _current_record(loop, canonical)
        if record is not None:
            _apply_budget(loop, record, initial=True)
            return False
        return True


    def _check_action_scope(loop, root, source, name, arguments, *, staged_inputs=(), pending=(),
                            authorized_sources=None):
        from .local_analysis_permission import (approved_preview_reservation, approved_preview_scope,
            check_scoped_analysis_proposal, check_unit_proposal, deny_action,
            replacement_analysis_sources, scoped_child_permission)
        from .publication.continuation_view import prior_measurement_operand
        from .request_language import keyword_group_state

        if root.get('business_request', {}).get('arguments', {}).get('readback') and arguments:
            from .execution_scope import dataset_arguments_for_tool
            from data_agent.tools.registry import registry

            if dataset_arguments_for_tool(registry, name, arguments) and prior_measurement_operand(root):
                raise ContractError('prior_measurement_readback_only', '本次只读回已交付统计，不再派发数据计算。',
                                    fault_scope='call', recoverability='correct_proposal')
        if name == 'export_conversation' and isinstance(arguments, dict) and arguments.get('reply_target') != 'current_answer':
            from data_agent.agent.request_requirements import bound_report_export
            if bound_report_export(root):
                raise ContractError('report_export_target', '本次原问要求导出本轮正式答复，请选择 current_answer。',
                                    fault_scope='call', recoverability='correct_proposal')
        if name == 'withdraw_current_analysis' and isinstance(arguments, dict):
            from data_agent.agent.request_requirements import withdrawal_directive

            if withdrawal_directive(root, arguments.get('scope')) is False:
                deny_action()

        if name in {'start_analysis', 'describe_dataset'}:
            from data_agent.agent.request_requirements import upload_input_requested

            uploads = root.get('request_upload_sources', {})
            targets = arguments['datasets'] if name == 'start_analysis' else [arguments['name']]
            if any(not loop.context.workspace._publication_dataset_exists(target)
                   and any(upload_input_requested(root, ticket, 'load_data', target) for ticket in uploads)
                   for target in targets):
                raise ContractError('input_effect_pending', '该对象须等待本轮明确要求的附件实际载入。',
                                    fault_scope='call', recoverability='correct_proposal')

        approval = approved_preview_scope(root) if name in {'preview_data', 'describe_dataset'} else None
        if name == 'preview_data' and approval:
            approved_preview_reservation(loop, root, arguments, approval)
            return True, {}
        if (name == 'describe_dataset' and approval and approval['before_c14']
                and isinstance(arguments, dict) and arguments.get('name') == approval['source']['dataset']):
            identity = root.get('source_data_identities', {}).get(arguments['name'])
            registered = any(ref.get('business_requirement_id') == root['id']
                       and ref.get('dataset') == arguments['name']
                       and ref.get('source_data_identity') == identity
                       for ref in loop.context.analysis_state.hypothesis_sets)
            # A candidate proposed for this request is a real dependency even
            # before it is registered: the one C14 may carry it with the test,
            # and dispatch runs the candidate first.
            proposed = bool(_pending_study_candidates(pending, arguments['name']))
            if not (registered or proposed):
                raise ContractError('study_candidates_pending',
                    '限定预览仅支持确定检验方案。请先提出本轮竞争假设及其实际检验，再请求所需统计。',
                    fault_scope='call', recoverability='correct_proposal')
        if name == 'preview_data':
            from data_agent.agent.request_requirements import analysis_obligation_sources, bound_comparison_preview, original_analysis_clauses, original_comparison_windows

            sources = analysis_obligation_sources(root)
            dataset = arguments.get('name')
            if (dataset in sources and len(sources) > 1 and sources.keys() == root.get('request_upload_sources', {}).keys()
                    and original_comparison_windows(set.intersection(*(set(original_analysis_clauses(root, name))
                                                                         for name in sources)))
                    and loop.context.workspace._receipt_identity_matches(dataset, sources[dataset])):
                previews = bound_comparison_preview(root)
                if dataset not in previews:
                    schema = loop.context.workspace._native_input_schema(dataset) or {}
                    fields = '、'.join(f'{column} ({dtype})' for column, dtype in schema.items())
                    raise ContractError('comparison_preview_unneeded',
                        f'当前逐源比较可直接提议 compare_periods。来源 {dataset} 的当前字段：{fields}。',
                        fault_scope='call', recoverability='correct_proposal')
                if arguments.get('n', 10) != previews[dataset]:
                    raise ContractError('comparison_preview_scope', '逐源预览须使用原问指定的行数。',
                                        fault_scope='call', recoverability='correct_proposal')
                if root.get('business_requirement_id') != root['id']:
                    raise ContractError('business_binding_required', '逐源预览须在本轮原来源登记后执行。',
                                        fault_scope='call', recoverability='correct_proposal')

        # Keep explicit prohibitions at execution admission. C14 judges the
        # meaning of the actual proposal, including requests in other wording.
        prohibited_terms = {
            'propose_hypotheses': ('竞争假设', '竞争性假设', '竞争原因', '竞争性原因', '竞争解释',
                                   '竞争性解释', '区分性检验', 'competing hypotheses', 'competing causes',
                                   'competing explanations'),
            'record_evidence_record': ('研究备注', '记录证据', '登记证据', 'evidence note'),
        }
        if name in prohibited_terms and keyword_group_state(source['text'], prohibited_terms[name]) == 'negated':
            deny_action()
        if name == 'preview_data':
            from data_agent.agent.request_requirements import preview_forbidden

            if preview_forbidden(root):
                raise ContractError('exploration_forbidden', '原问明确不要预览。请直接提出已核对象上的实际检验。',
                                    fault_scope='call', recoverability='correct_proposal')
        replacement = replacement_analysis_sources(loop, root)
        child = scoped_child_permission(loop, root, name, arguments)
        if child is False:
            deny_action()
        planned_sources = set()
        for proposal in pending:
            producer, args = proposal['name'], proposal['action']['arguments']
            target = None
            if producer == 'transform_data':
                target = args.get('save_as')
            elif producer == 'derive_field':
                from data_agent.tools.data_understand import derived_field_output_name
                target = derived_field_output_name(args['name'], args['field_name'])
            if target and not loop.context.workspace._publication_dataset_exists(target):
                planned_sources.add(target)
        check_scoped_analysis_proposal(loop, root, name, arguments, replacement,
            child_permission=child, staged_inputs=staged_inputs, authorized_sources=authorized_sources,
            planned_sources=planned_sources)
        if name in {'start_analysis', 'preview_data', 'describe_dataset'}:
            # Explicit ordering belongs to the original request. A proposed
            # card or a quoted reply cannot stand in for a resolved card.
            from .local_analysis_permission import (awaiting_explicit_scope_selection,
                current_analysis_sources, local_action_allowed)
            from data_agent.agent.request_requirements import analysis_obligation_sources

            if (awaiting_explicit_scope_selection(loop, root)
                    and not local_action_allowed(loop, root, name, arguments,
                        current_analysis_sources(loop, analysis_obligation_sources(root)), replacement)):
                raise ContractError('confirmation_pending', '原问要求先确认口径；当前动作须等待有效选择。',
                                    fault_scope='call', recoverability='correct_proposal')
        if isinstance(arguments, dict):
            check_unit_proposal(loop, name, arguments)
            if name == 'start_analysis' and arguments.get('missing_source') is not None:
                from data_agent.agent.request_requirements import check_missing_source_proposal
                check_missing_source_proposal(loop, root, arguments['datasets'], arguments['missing_source'])
        return child, replacement


    def _action(name, arguments, *, canonical=False):
        from data_agent.agent.operation_effects import operation_requested, operation_spec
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


    def _continuation_target(loop, root, arguments, *, history=None, verified_history=None):
        from data_agent.agent.publication.answer_source import business_task_binding
        from data_agent.agent.request_requirements import selected_business_task

        binding = business_task_binding(loop.context, history=history, verified_history=verified_history)
        task, confirmed = selected_business_task(root, binding, arguments.get('task_id'))
        if task is None:
            if binding['task_ids']:
                return None, False  # Only the original record-only choice can proceed.
            raise ContractError('business_task_missing','没有当前可继续的原业务任务。',recoverability='finalize')
        owner = next(r for r in binding['tasks'] if r['id'] == task)
        sources = owner['source_data_identities'] or {}
        if not sources or any(binding['sources'].get(name) != identity for name, identity in sources.items()):
            raise ContractError('business_source_changed','原业务当前来源版本不可核。',recoverability='correct_proposal')
        if arguments.get('readback') is not None:
            from .publication.continuation_view import qualify_prior_readback
            qualify_prior_readback(root, owner, arguments)
        return {'task_id':task, 'source_data_identities':sources}, confirmed

    def canonical_action_arguments(loop, name, arguments):
        if name == 'create_chart':
            from data_agent.tools.visualization import chart_input_arguments
            return chart_input_arguments(loop.context, arguments)
        if (name == 'describe_dataset' and isinstance(arguments, dict)
                and arguments.get('record_count') is True and 'sum_columns' not in arguments):
            from data_agent.agent.request_requirements import request_analysis_delivery_bindings
            from data_agent.agent.request_context import current_request_root

            root = current_request_root(loop.context.analysis_state, loop.messages)
            if root is not None:
                _, bindings = request_analysis_delivery_bindings(root)
                measures = bindings.get(arguments.get('name'), {}).get('measurements', [])
                if measures and all(measure['quantity'] == 'rows' for measure in measures):
                    return {**arguments, 'sum_columns': []}
        if name == 'ask_user_question':
            from .confirmation.runtime import canonical_scope_question
            from data_agent.tools.registry import registry

            if not registry.get(name).argument_errors(arguments):
                return canonical_scope_question(loop, arguments)
        return arguments


    def _proposal(loop, root, name, arguments, *, history=None, verified_history=None):
        result = {'name': name, 'action': _action(name, arguments, canonical=True)}
        confirmed = False
        if name == 'continue_analysis':
            result['business_target'], confirmed = _continuation_target(
                loop, root, arguments, history=history, verified_history=verified_history)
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

    def _authorization_history(loop, history):
        from data_agent.session.history import verify_canonical_transcript
        from data_agent.session.public_messages import _expanded_public_history

        try:
            read = getattr(loop, '_publication_runtime', None)
            if (read is not None and read.history.sha256 == history.sha256
                    and read.archive_digests is not None):
                for name, sha in read.archive_digests:
                    verify_canonical_transcript(loop.session_id, name, sha)
                return read.messages, read.archive_digests
            archive_digests = []
            expanded = _expanded_public_history(history.messages, loop.session_id, strict=True,
                                                archive_digests=archive_digests)
            return expanded, tuple(archive_digests)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            raise ContractError('execution_authorization_origin',
                                '同会话压缩归档不可核，未派发独立许可。') from exc


    def _history_projection(loop, history, root, sources, expanded, *, rewrite=None, confirmation=None):
        from data_agent.session.history import request_message_owners
        from data_agent.agent.publication.answer_source import _answer_origins
        from data_agent.agent.request_context import AUXILIARY_HISTORY_BYTES, prior_request_context

        try:
            messages = list(request_message_owners(expanded))
            origins = _answer_origins(loop)
            headers = {header[0]['source_message_ref']: header
                       for header in origins.headers(expanded, before_request=root['source_message_ref'])}
            opened = {}

            def read_prior(request_id):
                if request_id not in opened:
                    header = headers.get(request_id)
                    opened[request_id] = origins.open(header) if header is not None else None
                return opened[request_id]

            remaining = AUXILIARY_HISTORY_BYTES - 2
            pinned = None
            if rewrite:
                # Reserve room for the exact offered choice before admitting
                # recent context. No unrelated answer supplies its authority.
                candidates = [rid for rid, header in headers.items()
                              if header[2]['answer_ref'] == rewrite['answer_ref']]
                if len(candidates) != 1 or (origin := read_prior(candidates[0])) is None:
                    raise ContractError('execution_rewrite_scope', '改写所选原答的规范回复已失效。')
                request_id, = candidates
                ref = origin.message['answer_ref']
                pinned = {'request_id': request_id, 'text': headers[request_id][0]['original_text'],
                          'answer_ref': {key: ref[key] for key in ('answer_id', 'sha256')}}
                remaining -= _history_row_size(pinned)
                if remaining < 0:
                    raise ContractError('execution_rewrite_scope', '所选原答的原请求超过本次许可上下文容量。')
                if confirmation:
                    from .publication.accepted_answers import answer_sources_current
                    if not answer_sources_current(loop, origin.answer['source_snapshot']):
                        raise ContractError('stale_answer_baseline', '同名原答的已选来源版本已变化。')
                    return [], [pinned], {}, False
            business, remaining, exclude, bindings, incomplete = _prior_business(
                loop, messages, root, remaining, sources, read_prior)
            if pinned:
                exclude = {*exclude, pinned['request_id']}
                if any(row.get('answer_ref', {}).get('answer_id') == pinned['answer_ref']['answer_id']
                       for row in business):
                    pinned = None
                else:
                    # Retain the canonical business identity if this answer
                    # was outside the optional historical business window.
                    business_id = headers[pinned['request_id']][1]
                    if bindings:
                        bindings.setdefault(business_id, []).append(pinned['answer_ref'])
            prior = prior_request_context(loop.session_id, history, root['source_message_ref'],
                                          expanded=expanded, remaining=remaining, exclude=exclude)
            retained = []
            for row in reversed(prior):
                request_id = row['request_id']
                if _history_row_size(row) > remaining + 1:
                    break
                if origin := read_prior(request_id):
                    ref = origin.message['answer_ref']
                    row['answer_ref'] = {key: ref[key] for key in ('answer_id', 'sha256')}
                remaining -= _history_row_size(row)
                if remaining < -1:
                    break
                retained.append(row)
            return business, ([pinned] if pinned else []) + list(reversed(retained)), bindings, incomplete
        except (ValueError, OSError, KeyError, TypeError) as exc:
            raise ContractError('execution_authorization_origin',
                                '同会话压缩归档不可核，未派发独立许可。') from exc


    def authorize_once(loop, *, proposed=(), rewrite=None, confirmation=None):
        canonical = _canonical(loop)
        existing = _current_record(loop, canonical)
        if existing is not None:
            _apply_budget(loop, existing, initial=True)
            return
        if not proposed and rewrite is None:
            return
        history, root, _, _ = canonical
        projection = _authorization_history(loop, history)
        actions = {
            f'tool_{index}':_proposal(loop, root, call.name, canonical_action_arguments(loop, call.name, call.arguments),
                history=history, verified_history=projection[0])[0]
            for index, call in enumerate(proposed)
        }
        for _ in _authorize(loop, canonical, actions, projection, rewrite=rewrite, confirmation=confirmation):
            pass


    def _authorize(loop, canonical, actions, projection, *, rewrite=None, confirmation=None,
                   response_frame=None, round_num=None):
        """Seal and dispatch the one exact C14 request for this original."""
        from data_agent.llm.client import LLMClient, bind_request_frame, bind_request_purpose
        from data_agent.llm.request_policy import ONE_SHOT

        history, root, source, binding = canonical
        expanded, archive_digests = projection if projection is not None else _authorization_history(loop, history)
        sources = loop.context.workspace._publication_source_identities()
        catalog = _catalog([row['name'] for row in actions.values()])
        from data_agent.session.uploads import current_request_uploads
        schema = SCOPED_SCHEMA
        request = {'schema': schema, 'binding': binding,
            'current_request': source, 'source_identities': _source_view(sources),
            'source_identities_sha256': digest(encode(sources)), 'catalog_sha256': digest(encode(catalog)),
            'current_uploads': current_request_uploads(loop, binding['request_id']),
            'tool_catalog': _catalog_view(catalog)}
        business, prior_context, historical_bindings, incomplete = _history_projection(
            loop, history, root, sources, expanded, rewrite=rewrite, confirmation=confirmation)
        request['prior_business'] = business
        if incomplete:
            request['history_candidates_incomplete'] = True
        if prior_context:
            request['prior_requests'] = prior_context
        offered_answers = _offered_answer_refs(request)
        if not incomplete and (offered_answers or len(historical_bindings)>1):
            request['history_selection'] = True
            if offered_answers:
                request['rewrite_authorization'] = True
        for row in actions.values():
            row.setdefault('provenance', _provenance(response_frame, round_num, binding))
        if any(row['provenance'].get('round') != round_num for row in actions.values()):
            # The permission set spans rounds. Attribution comes from the
            # original frame; current source versions and prior effects are
            # re-checked below and at dispatch.
            request['cross_round_proposals'] = True
        request['proposed_actions'] = actions
        if rewrite:
            request['proposed_rewrite'] = rewrite
        if confirmation:
            request['rewrite_confirmation'] = confirmation
        request['reason_sources'] = {'current_request': {
            'source_message_ref':binding['request_id'], 'source_sha256':binding['source_sha256']}}
        execution_state = loop.context.turn_state
        # A fresh request records its budget policy even when exploration or a
        # confirmation already produced local effects.  A delayed policy pins
        # the remaining allowance so no profile selection can expand it.
        if execution_state is not None:
            local_effects = bool(execution_state.tool_calls or execution_state.fallback_calls
                or execution_state._call_order or execution_state.seen_calls
                or execution_state.successful_calls or execution_state.tool_receipt_ids)
            policy = _new_budget_policy(loop, binding, delayed=local_effects)
            if policy is not None:
                request['budget_policy'] = policy
        client = loop.auxiliary_llm_client or loop.client
        if isinstance(client, LLMClient):
            client = client.for_purpose(request_policy=ONE_SHOT)
        tools = [tool_definition(request)]
        folder = 'authorization_' + digest(encode([binding, 'C14'])).removeprefix('sha256:')[:24]
        instructions = _request_instructions(request)
        state = loop.context.analysis_state
        frame = AuthorizationFrame(loop.session_id, loop._publication_turn_id, source['request_id'],
                                   encode(request), encode(sources), encode(root), state.requirement_revision,
                                   _budget_fence(execution_state), execution_state, archive_digests)
        if response_frame is not None:
            yield {"type": "llm_call_start", "round": round_num, "purpose": "execution_authorization"}
            if loop._interrupt_event.is_set():
                raise ContractError('cancelled', '前置请求已取消，未派发新的授权调用。')
            from data_agent.tools.registry import registry
            response_frame.validate_admission(loop)
            for action in actions.values():
                response_frame.require_offered_tool(loop, registry, action['name'])
            frame.validate(loop)
        if 'budget_policy' in request:
            execution_state._authorization_pending_binding = (loop.session_id, binding['request_id'])
        request_ref = _write_original(loop, folder, 'request.json',
            {'input': request, 'system': instructions, 'tools': tools,
             'tool_catalog_original': catalog, 'source_identities_original': sources,
             'historical_bindings': historical_bindings})
        record = {'schema': schema, 'binding': binding, 'status': 'requested',
                  'input_digest': digest(encode(request)), 'request_ref': request_ref,
                  'allowed_contracts': {}}
        _save_root(loop, root, record)
        frame = replace(frame, root_json=encode(root), requirement_revision=state.requirement_revision)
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
        from .local_analysis_permission import recorded_local_input_allowed

        authorization = root.get('execution_authorization')
        if root.get('original_text') != original:
            return False
        operations = []
        local = []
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
            local.append(recorded_local_input_allowed(SimpleNamespace(context=context),root,receipt))
        if not operations:
            return False
        if authorization is None:
            return all(local)  # Only the original exact local load; never reload/replace.
        if not isinstance(authorization, dict) or authorization.get('schema') != SCOPED_SCHEMA:
            return False
        cfg = get_config()
        binding = {'session_id': context.session_id, 'request_id': root['source_message_ref'],
                   'source_sha256': digest(original), 'project_name': context.project_name,
                   'project_root': str(cfg.project_resolved.resolve()),
                   'sessions_root': str(cfg.sessions_resolved.resolve())}
        record = _current_record(SimpleNamespace(session_id=context.session_id), (None, root, None, binding))
        if record is None or record['status'] != 'decided':
            return False
        allowed = record['allowed_contracts']
        request = record['request_original']['input']
        proposed = request['proposed_actions']
        # Provenance is attribution for the permission set, not part of the
        # approved action. Compare the canonical name and exact action only.
        return all(locally_allowed or any(operation['name'] == proposed[slot].get('name')
                       and operation['action'] == proposed[slot].get('action')
                       for slot in allowed) for operation,locally_allowed in zip(operations,local))


    def _advance_request_sources(loop, root, record, current):
        """Replay only successful, exactly approved source writes in receipt order."""
        from data_agent.agent.operation_effects import INPUT_OPERATIONS, DATASET_OPERATIONS, resolve_operation_effect
        from .local_analysis_permission import recorded_local_input_allowed

        original = record['request_original']
        expected = dict(original['source_identities_original'])
        inputs = [original['input']['proposed_actions'][slot]['action'] for slot in record['allowed_contracts']
                  if original['input']['proposed_actions'][slot]['name'] in INPUT_OPERATIONS | DATASET_OPERATIONS]
        if expected == current:
            return expected
        for receipt in loop.context.analysis_state.tool_receipts:
            binding = receipt.get('operation_binding') or {}
            action = binding.get('operation')
            if (receipt.get('request_requirement_id') != root['id']
                    or root['id'] not in receipt.get('requirement_ids', ()) or receipt.get('exploration_only')
                    or binding.get('session_id') != loop.session_id):
                continue
            name = receipt['tool_name']
            if action not in inputs and not (name in INPUT_OPERATIONS
                                            and recorded_local_input_allowed(loop, root, receipt)):
                continue
            try:
                same_action = _action(name, receipt['arguments']) == action
            except ContractError:
                continue
            if not same_action:
                continue
            if name in INPUT_OPERATIONS:
                if expected.get(action['arguments']['name'], {}) != binding.get('target_before'):
                    continue
            elif (not binding.get('source_data_identities') or any(
                    expected.get(n) != identity for n, identity in binding['source_data_identities'].items())):
                continue
            try:
                effect = resolve_operation_effect(session_id=loop.session_id, receipt_id=receipt['id'])
            except ContractError:
                continue
            if not effect:
                continue
            writes = (effect.get('source_writes', {}) if name in INPUT_OPERATIONS else
                      {effect['object']['name']: effect['object']['identity']}
                      if effect and effect['object']['kind'] == 'dataset' else {})
            if writes and all(current.get(name) == identity for name, identity in writes.items()):
                expected.update(writes)
        return expected


    def _request_input_identities(loop, root, record):
        """Inputs an approved slot may actually read: bound obligations,
        ticket-verified input requests, proposed business targets. A plain
        upload ticket or a pre-existing same-name object is none of these."""
        from .local_analysis_permission import authorized_request_inputs
        from data_agent.agent.request_requirements import analysis_obligation_sources
        bound = analysis_obligation_sources(root)
        inputs = authorized_request_inputs(loop, root)
        for proposal in record['request_original']['input']['proposed_actions'].values():
            inputs.update((proposal.get('business_target') or {}).get('source_data_identities') or {})
        return {**inputs, **bound}


    def _bounded_chart_license(loop, root, arguments, record):
        """Recheck the product of the exact comparison approved in this request."""
        from .local_analysis_permission import deny_action
        from data_agent.agent.request_requirements import bound_comparison_charts
        from data_agent.tools.registry import registry
        from data_agent.tools.visualization import comparison_chart_input

        if not bound_comparison_charts(root) or arguments.get('purpose') != 'evidence':
            return False
        if not record or record['status'] != 'decided':
            deny_action()
        bound = comparison_chart_input(loop.context, root, arguments)
        if not bound or not _scoped_permitted(
                loop, root, registry.get('compare_periods'), bound[3]['arguments'], record):
            deny_action()
        return True


    def _pending_comparison_previews(loop, root, requested):
        from .publication.facts import load_receipt_result
        from data_agent.agent.request_requirements import analysis_obligation_sources

        sources = analysis_obligation_sources(root)
        pending = set(requested)
        for receipt in loop.context.analysis_state.tool_receipts:
            if receipt.get('request_requirement_id') != root['id'] or receipt['tool_name'] != 'preview_data':
                continue
            name = receipt['arguments'].get('name')
            if (name not in pending or receipt['arguments'].get('n', 10) != requested[name]
                    or receipt['data_identities'] != {name: sources[name]}):
                continue
            _, _, preview, _ = load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])
            if (preview['dataset'] == name and preview['observation']['requested_rows'] == requested[name]
                    and preview['observation']['scope'] == 'first_rows'):
                pending.remove(name)
        return pending


    def _order_comparison_preview_actions(loop, root, actions):
        from data_agent.agent.request_requirements import bound_comparison_preview

        requested = bound_comparison_preview(root)
        if not requested:
            return actions
        pending = _pending_comparison_previews(loop, root, requested)
        if not pending:
            return actions
        previewed, comparisons = set(), set()
        for action in actions.values():
            dataset = action['action']['arguments'].get('name')
            if action['name'] == 'preview_data' and dataset in pending:
                previewed.add(dataset)
            if action['name'] == 'compare_periods' and dataset in requested and pending <= previewed:
                comparisons.add(dataset)
        if comparisons == requested.keys():
            # Both proposals use already loaded, checked inputs. The actual
            # comparison still waits for the preceding preview receipts.
            return actions
        independent = [action for action in actions.values()
                       if not (action['name'] in {'preview_data', 'compare_periods'}
                               and action['action']['arguments'].get('name') in requested)]
        return {f'tool_{i}': action for i, action in enumerate(independent)}


    # Proposals without any real effect.  They may be recorded for this
    # request, but never make the permission set ready by themselves.
    NON_EFFECT_TOOLS = frozenset({'propose_hypotheses', 'preview_data', 'tool_search'})
    # Source operations, exports and withdrawals do have real effects, but they
    # are not the study tests an M04-style bounded preview is waiting for.
    # A question can persist/suspend a real confirmation, so it may need the
    # existing C14 by itself. It is still never an empirical hypothesis test.
    NON_TEST_TOOLS = NON_EFFECT_TOOLS | frozenset({'ask_user_question','export_conversation', 'load_data', 'reload_data',
        'replace_current_analysis_source', 'withdraw_current_analysis', 'read_file', 'list_files'})

    def _pending_store(loop):
        store = getattr(loop, '_pending_execution_proposals', None)
        if not isinstance(store, dict):
            store = {}
            loop._pending_execution_proposals = store
        return store

    def _pending_for(loop, binding):
        rows = _pending_store(loop).get(binding['request_id'], [])
        return deepcopy(rows) if isinstance(rows, list) else []

    def _save_pending(loop, binding, rows):
        store = _pending_store(loop)
        if rows:
            store[binding['request_id']] = deepcopy(rows)
        else:
            store.pop(binding['request_id'], None)

    def _proposal_identity(row):
        """Canonical action identity; the first proposal keeps its provenance."""
        return digest(encode([row['name'], row['action']['arguments']]))

    def _provenance(frame, round_num, binding):
        return {'round': round_num,
                'proposed_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                'frame': {'request_id': binding['request_id'],
                          'turn_id': getattr(frame, 'turn_id', None),
                          'sources_sha256': digest(getattr(frame, 'sources_json', '{}'))}}

    def _order_pending_proposals(rows):
        """Deduplicate by identity; candidates first, bound charts last."""
        ordered, seen = [], set()
        for row in rows:
            identity = _proposal_identity(row)
            if identity in seen:
                continue
            seen.add(identity)
            ordered.append(row)
        return ([row for row in ordered if row['name'] == 'propose_hypotheses']
                + [row for row in ordered if row['name'] not in {'propose_hypotheses', 'create_chart'}]
                + [row for row in ordered if row['name'] == 'create_chart'])

    def _pending_study_candidates(rows, dataset):
        return [row for row in rows if row['name'] == 'propose_hypotheses'
                and row['action']['arguments'].get('data') == dataset
                and len(row['action']['arguments'].get('candidates') or []) >= 2]

    def _registered_study_candidates(loop, root, dataset):
        return any(ref.get('business_requirement_id') == root['id'] and ref.get('dataset') == dataset
                   for ref in loop.context.analysis_state.hypothesis_sets)

    def _bound_chart_proposal(loop, root, arguments):
        """Pre-receipt check for a chart proposed with its bound comparison."""
        from data_agent.agent.request_requirements import bound_comparison_charts

        name = arguments.get('data')
        comparison = (root.get('local_analysis_binding', {}).get(name) or {}).get('comparison') or {}
        return bool(name in bound_comparison_charts(root)
                    and arguments.get('purpose') == 'evidence'
                    and arguments.get('chart_type') in {'bar', 'line'}
                    and arguments.get('scale_mode') in (None, '', 'raw')
                    and (arguments.get('x_col'), arguments.get('y_col'))
                        == (comparison.get('date_column'), comparison.get('metric')))

    def _comparison_receipt(loop, root, name):
        return any(receipt.get('request_requirement_id') == root['id']
                   and receipt['tool_name'] == 'compare_periods'
                   and not receipt.get('exploration_only')
                   and name in (receipt.get('data_identities') or {})
                   for receipt in loop.context.analysis_state.tool_receipts)

    def _chart_dependencies_ready(loop, root, rows):
        """A bound chart waits for its comparison receipt, in this set or earlier."""
        for index, row in enumerate(rows):
            if row['name'] != 'create_chart':
                continue
            if not _bound_chart_proposal(loop, root, row['action']['arguments']):
                continue  # An ordinary evidence chart keeps its original path.
            name = row['action']['arguments'].get('data')
            produced = any(prior['name'] == 'compare_periods'
                           and prior['action']['arguments'].get('name') == name
                           for prior in rows[:index])
            if not produced and not _comparison_receipt(loop, root, name):
                return False
        return True

    def _authorization_ready(loop, root, approval, rows):
        """At least one real test, local dependencies held, nothing waiting."""
        from .local_analysis_permission import approved_preview_completed

        if not rows or not any(row['name'] not in NON_EFFECT_TOOLS for row in rows):
            return False
        if approval and approval['before_c14'] and not approved_preview_completed(loop, root, approval):
            return False
        if approval and approval.get('requires_hypothesis_tests'):
            dataset = approval['source']['dataset']
            if (not any(row['name'] not in NON_TEST_TOOLS for row in rows)
                    or (not _pending_study_candidates(rows, dataset)
                        and not _registered_study_candidates(loop, root, dataset))):
                return False
        from data_agent.agent.request_requirements import bound_comparison_preview

        requested = bound_comparison_preview(root)
        if requested:
            pending = _pending_comparison_previews(loop, root, requested)
            offered = {row['action']['arguments'].get('name') for row in rows
                       if row['name'] == 'preview_data'}
            if not pending <= offered:
                return False
        if not _chart_dependencies_ready(loop, root, rows):
            return False
        return True


    def _named_same_alias_replacement(loop, root, name, arguments):
        from data_agent.agent.request_requirements import upload_input_requested

        if name == 'reload_data':
            target = arguments.get('name')
        elif name == 'replace_current_analysis_source' and arguments.get('data') == arguments.get('replacement'):
            target = arguments.get('data')
        else:
            return None
        uploads = root.get('request_upload_sources', {})
        if (isinstance(target, str) and len(uploads) == 1
                and upload_input_requested(root, next(iter(uploads)), 'replace_current_analysis_source', target)
                and any(r.get('request_root') and r.get('business_requirement_id') == r['id']
                        and r.get('lifecycle_status') == 'active'
                        and target in r.get('source_data_identities', {})
                        for r in loop.context.analysis_state.answer_requirements)):
            return target
        return None


    def _order_same_alias_replacement(loop, root, actions):
        paired, reloaded, scoped = set(), set(), {}
        for slot, action in actions.items():
            name = action['name']
            target = _named_same_alias_replacement(loop, root, name, action['action']['arguments'])
            if target is None:
                continue
            scoped[slot] = target
            if name == 'reload_data':
                reloaded.add(target)
            elif target in reloaded:
                paired.add(target)
        retained = [action for slot, action in actions.items()
                    if slot not in scoped or scoped[slot] in paired]
        return {f'tool_{i}': action for i, action in enumerate(retained)}


    study_proposal_hint = (
        '本轮竞争候选已留在本请求待许可集合，尚未执行。下一轮只补会产生实际效果的检验动作'
        '（同一来源、具体列和窗口），宿主会把该候选与本轮检验一起提交唯一 C14；不必重述候选。'
    )
    study_candidates_hint = (
        '请先在本请求提出至少两项同源竞争候选；候选只记录在待许可集合，不执行、不占 C14。'
        '下一轮只补检验动作即可。'
    )


    def require_tool_permission(loop, name, arguments):
        from data_agent.tools.registry import registry
        from .local_analysis_permission import (current_analysis_sources, current_request_local_permission,
            deny_action, approved_preview_completed, approved_preview_scope)
        from data_agent.agent.request_requirements import analysis_obligation_sources, bound_comparison_preview
        canonical = _canonical(loop)
        _, root, source, binding = canonical
        record = _current_record(loop, canonical)
        if isinstance(arguments, dict):
            arguments = canonical_action_arguments(loop, name, arguments)
        _apply_budget(loop, record)
        tool = registry.get(name)
        current = loop.context.workspace._publication_source_identities()
        before = _advance_request_sources(loop, root, record, current) if record and record['status'] == 'decided' else {}
        produced = {n: identity for n, identity in before.items()
                    if record['request_original']['source_identities_original'].get(n) != identity}
        comparison_chart = name == 'create_chart' and isinstance(arguments, dict) and _bounded_chart_license(
            loop, root, arguments, record)
        bound = current_analysis_sources(loop, analysis_obligation_sources(root))
        from .execution_scope import dataset_arguments_for_tool
        from data_agent.agent.operation_effects import INPUT_OPERATIONS
        denied = getattr(loop, '_registration_denied_datasets', frozenset()) - bound.keys()
        blocked = (denied.intersection(dataset_arguments_for_tool(registry, name, arguments))
                   if name not in INPUT_OPERATIONS and isinstance(arguments, dict) else set())
        if blocked and not current_request_local_permission(loop, root, name, arguments, bound, {}):
            raise ContractError('registration_dependency_pending',
                '前置业务登记未成立，本动作未派发、没有执行效果。先修正 start_analysis 的原问绑定；'
                '待绑定来源：' + '、'.join(sorted(blocked)),
                path=['start_analysis', *sorted(blocked)], fault_scope='call', recoverability='correct_proposal')
        child, replacement = _check_action_scope(loop, root, source, name, arguments, authorized_sources=produced)
        if record is None and isinstance(arguments, dict) and _named_same_alias_replacement(loop, root, name, arguments):
            raise ContractError('source_replacement_inputs_pending',
                '同名业务换版请在同次提议先给出本轮票据的 reload_data，再给出同名 replace_current_analysis_source。'
                '后者只在真实重载回执和新版本成立后执行。',
                fault_scope='call', recoverability='correct_proposal')
        if name in {'preview_data', 'compare_periods'} and isinstance(arguments, dict):
            requested = bound_comparison_preview(root)
            if arguments.get('name') in requested and (record is None or name == 'compare_periods'
                    and _pending_comparison_previews(loop, root, requested)):
                raise ContractError('comparison_preview_pending',
                    '原问要求先逐源预览。请在同次提议中先列限定预览，再列已明确来源、列和窗口的比较。',
                    fault_scope='call', recoverability='correct_proposal')
        if name == 'read_file' and record and record['status'] == 'decided':
            from .publication.answer_source import carried_source_read
            if carried_source_read(loop, getattr(loop, '_active_request_frame', None), root, arguments):
                return
        if child or current_request_local_permission(loop, root, name, arguments, bound, replacement) or comparison_chart:
            return
        if (approval := approved_preview_scope(root)) and approval['before_c14']:
            if not approved_preview_completed(loop, root, approval):
                raise ContractError('exploration_pending', '先完成本轮票据上的限定预览，再提出实际检验。',
                                    fault_scope='call', recoverability='correct_proposal')
            if record is None and isinstance(arguments, dict):
                proposal = {'name': name, 'action': _action(name, arguments, canonical=True)}
                if any(_proposal_identity(row) == _proposal_identity(proposal)
                       for row in _pending_for(loop, binding)):
                    # The proposal is recorded but the permission set is not
                    # ready yet (for example only candidates, no real test).
                    raise ContractError('study_proposal_pending', study_proposal_hint,
                                        fault_scope='call', recoverability='correct_proposal')
                if approval.get('requires_hypothesis_tests') and name not in NON_TEST_TOOLS:
                    raise ContractError('study_candidates_pending', study_candidates_hint,
                                        fault_scope='call', recoverability='correct_proposal')
        if record is not None:
            if tool is not None and isinstance(arguments, dict):
                if _scoped_permitted(loop, root, tool, arguments, record):
                    original = record['request_original']
                    if name == 'describe_dataset' and any(
                            arguments['name'] in (proposal.get('business_target') or {}).get('source_data_identities', {})
                            for proposal in original['input']['proposed_actions'].values()):
                        from data_agent.agent.request_requirements import request_business_owners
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
                    before = _advance_request_sources(loop, root, record, current)
                    inputs = _request_input_identities(loop, root, record)
                    registered = (root.get('source_data_identities', {})
                                  if root.get('business_requirement_id') == root['id']
                                  and root.get('business_request', {}).get('action') == 'start_analysis'
                                  else {})
                    denied = getattr(loop, '_registration_denied_datasets', frozenset()) - registered.keys()
                    # Input operations own their write targets elsewhere; every
                    # other tool's dataset arguments are read targets here.
                    from .execution_scope import dataset_arguments_for_tool
                    from data_agent.agent.operation_effects import INPUT_OPERATIONS
                    read_targets = ([value for value in dataset_arguments_for_tool(registry, name, arguments)
                                     if isinstance(value, str)]
                                    if name not in INPUT_OPERATIONS else [])
                    if read_targets and not denied.intersection(read_targets):
                        expected = before
                        if inputs:
                            originals = original['source_identities_original']
                            writes = {n: identity for n, identity in before.items() if originals.get(n) != identity}
                            expected = {**inputs, **writes}
                        if all(expected.get(target) and current.get(target) == expected[target] for target in read_targets):
                            return
                        if any(target in inputs and current.get(target) != inputs[target] for target in read_targets):
                            raise ContractError('stale_request_source',
                                '本请求输入的当前来源版本已变化，不能按旧版本执行。',
                                fault_scope='call', recoverability='correct_proposal')
                        if all(target not in before and target not in current
                               and not loop.context.workspace._publication_dataset_exists(target)
                               for target in read_targets):
                            raise ContractError('dataset_missing', '当前会话缺少所请求的数据集。',
                                                path=['name'], fault_scope='call', recoverability='correct_proposal')
                    elif not read_targets and current == before:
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


    def authorize_proposed_actions(loop, frame, calls, round_num):
        from .execution_scope import dataset_arguments_for_tool
        from .local_analysis_permission import (current_analysis_sources, current_request_local_permission,
            approved_preview_completed, approved_preview_scope, staged_replacement_input)
        from data_agent.agent.operation_effects import INPUT_OPERATIONS
        from data_agent.agent.request_requirements import analysis_obligation_sources
        from data_agent.tools.registry import registry
        canonical = _canonical(loop)
        history, root, source, binding = canonical
        if _current_record(loop, canonical) is not None:
            # The sole decision is closed: no later proposal inherits it.
            _save_pending(loop, binding, [])
            return
        approval = approved_preview_scope(root)
        if (approval and approval['before_c14']
                and not approved_preview_completed(loop, root, approval)):
            return  # The real exploration receipt precedes this request's sole C14.
        bound = current_analysis_sources(loop, analysis_obligation_sources(root))
        rejected = getattr(loop, '_registration_denied_datasets', frozenset()) - bound.keys()
        # Proposals recorded in earlier rounds of this same request stay
        # available, but each is re-checked under the current frame: the old
        # frame only records attribution and grants no execution right.
        retained = []
        for row in _pending_for(loop, binding):
            try:
                _check_action_scope(loop, root, source, row['name'], deepcopy(row['action']['arguments']),
                                    pending=retained)
            except ContractError:
                continue  # A changed window, source or instruction withdraws it.
            if row['name'] not in INPUT_OPERATIONS and rejected.intersection(
                    dataset_arguments_for_tool(registry, row['name'], row['action']['arguments'])):
                continue
            retained.append(row)
        proposed = []
        projection = None
        staged_inputs = set()
        registration_pending = False
        for call in calls:
            tool = registry.get(call.name)
            supplied = call.arguments
            if (call.name == 'create_chart' and isinstance(supplied, dict)
                    and tool is not None and not tool.argument_errors(supplied)
                    and supplied.get('data', '') == ''
                    and not supplied.get('data_json') and not supplied.get('result_ref')):
                sources = None
                for row in [*retained, *proposed]:
                    if row['name'] == 'continue_analysis' and row.get('business_target'):
                        sources = set(row['business_target']['source_data_identities'])
                    elif row['name'] == 'replace_current_analysis_source':
                        change = row['action']['arguments']
                        if sources is None:
                            from .publication.answer_source import business_task_binding
                            from .request_requirements import selected_business_task
                            try:
                                tasks = business_task_binding(loop.context, data=change['data'], history=history)
                                selected, _ = selected_business_task(root, tasks)
                                if selected is not None:
                                    target, _ = _continuation_target(loop, root, {'task_id':selected}, history=history)
                                    if target is not None:
                                        sources = set(target['source_data_identities'])
                            except ContractError:
                                pass  # Actual dispatch retains its precise target/source refusal.
                        if sources is not None and change['data'] in sources:
                            sources.remove(change['data']); sources.add(change['replacement'])
                if sources is not None and len(sources) == 1:
                    # The default after this exact proposed transition differs
                    # from the pre-execution workspace default. Freeze that
                    # operand in the sole authorization; dispatch still needs
                    # the successful approved replacement and exact identity.
                    supplied = {**supplied, 'data': next(iter(sources))}
            arguments = canonical_action_arguments(loop, call.name, supplied)
            if tool is None or tool.argument_errors(arguments):
                continue
            try:
                if call.name == 'create_chart' and not _bound_chart_proposal(loop, root, arguments):
                    # Keep the original path for non-evidence or unbound charts:
                    # exploratory charts stay admissible through this C14 while
                    # a chart with no bound duty keeps its original denial.
                    _bounded_chart_license(loop, root, arguments, None)
                child, replacement = _check_action_scope(loop, root, source, call.name, arguments,
                                                         staged_inputs=staged_inputs,
                                                         pending=[*retained, *proposed])
                if child:
                    continue
                if call.name == 'continue_analysis':
                    if projection is None:
                        projection = _authorization_history(loop, history)
                    target, _ = _continuation_target(loop, root, arguments, history=history, verified_history=projection[0])
                if call.name == 'ask_user_question' and (proposal := arguments.get('necessary_scope')):
                    from .confirmation.runtime import build_necessary_scope_candidate

                    build_necessary_scope_candidate(loop, frame, proposal, turn_id=frame.turn_id)
                if call.name == 'replace_current_analysis_source':
                    uploaded = staged_replacement_input(loop, root, history, arguments)
                    if uploaded is not None:
                        staged_inputs.add(uploaded)
                if current_request_local_permission(loop, root, call.name, arguments, bound, replacement):
                    if (call.name == 'start_analysis' and root.get('business_requirement_id') != root['id']
                            and not any(row['name'] not in NON_EFFECT_TOOLS for row in proposed)):
                        registration_pending = True
                    continue
            except ContractError:
                continue  # Dispatch will return the original scope or target fault.
            if call.name not in INPUT_OPERATIONS and rejected.intersection(
                    dataset_arguments_for_tool(registry, call.name, arguments)):
                continue  # Only a real binding or independent local permission can unblock it.
            row = {'name': call.name, 'action': _action(call.name, arguments, canonical=True),
                   'provenance': _provenance(frame, round_num, binding)}
            if call.name == 'continue_analysis':
                row['business_target'] = target
            proposed.append(row)
        merged = _order_pending_proposals([*retained, *proposed])
        actions = {f'tool_{i}': row for i, row in enumerate(merged)}
        actions = _order_same_alias_replacement(loop, root, actions)
        actions = _order_comparison_preview_actions(loop, root, actions)
        ordered = list(actions.values())
        if registration_pending:
            # The same response is reconsidered after the real local start.
            # Only older proposals need carrying; these calls still belong to
            # this frame and must not be replayed or reordered as old work.
            _save_pending(loop, binding, retained)
            return
        if not _authorization_ready(loop, root, approval, ordered):
            _save_pending(loop, binding, ordered)
            return  # Keep the sole C14 available for a real, ready test set.
        carried_ids = {_proposal_identity(row) for row in retained}
        carried = [deepcopy(row) for row in ordered if _proposal_identity(row) in carried_ids]
        _save_pending(loop, binding, [])
        if ordered:
            yield from _authorize(loop, canonical, {f'tool_{i}': row for i, row in enumerate(ordered)},
                                  projection, response_frame=frame, round_num=round_num)
            _accept_authorization_frame(loop, frame)
            loop._carried_authorized_actions = carried
            # Dispatch follows this decision's order, so a bound chart waits
            # for its comparison receipt inside the same batch.
            loop._authorized_action_order = [(row['name'], deepcopy(row['action']['arguments']))
                                             for row in ordered]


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
        return baseline['answer_ref']

    def _accept_authorization_frame(loop, frame):
        loop._late_authorization = (frame, _record_identity(_current_record(loop)))
        # Advance only this response's admission checkpoint, just as for a
        # committed native action. No new model response or source view exists.
        loop._active_request_frame = frame
        # Keep prior source effects already verified for this same response.
        # C14 cannot rewind them to the pre-input frame or bind current state.
        frame.accept_admission(loop)


    def prompt_hint(loop):
        from .local_analysis_permission import approved_preview_completed, approved_preview_scope

        canonical = _canonical(loop)
        record = _current_record(loop, canonical)
        root = canonical[1]
        if (approval := approved_preview_scope(root)) and approval['before_c14']:
            if not approved_preview_completed(loop, root, approval):
                dataset, rows = approval['source']['dataset'], approval['max_rows']
                return (f'本轮先登记已验票的 {dataset}，再用 preview_data(name="{dataset}", n={rows}) '
                        '取得限定字段。预览只用于探索。实际检验使用本轮唯一 C14。')
            if record is None and approval.get('requires_hypothesis_tests'):
                return study_proposal_hint
        if approval and not approval['before_c14']:
            dataset, rows = approval['source']['dataset'], approval['max_rows']
            return (f'本轮原票允许一次 preview_data，限 {dataset} 分析版、'
                    f'{"、".join(approval["columns"])} 两列和最多 {rows} 行。'
                    '实际拟合沿本轮唯一 C14。')
        if bound_analysis_sources(canonical[1]):
            return ('当前只读分析按本轮附件、工具和实际参数由宿主派发前逐项核权；发现不等于许可。'
                    '必要结果由原回执直接交付。')
        return ('本轮受控动作逐个核原问、对象版本及参数。目录、附件与业务登记均不授予计算权限。'
                + ('已明确的相关动作可在同批逐项提议。用户要求先选影响结果的业务口径时，'
                   '先用 ask_user_question 及其结构化范围合同提交原卡，再提议依赖该选择的动作。' if record is None
                   else '本轮独立许可已使用。仅能派发获准的精确动作或宿主可独立核定的动作。'))


    def require_historical_business(loop, business_id, *, confirmed=False):
        record = _current_record(loop)
        if not record or confirmed:
            return
        selected = record.get('history_business_id')
        if record['history_candidates_incomplete'] or selected not in (None, business_id):
            raise ContractError('execution_reference_unresolved', '本动作未绑定本次原问的明确历史业务。',
                                fault_scope='call', recoverability='correct_proposal')

    def require_resolved_reference(loop, answer_ref, *, arguments=None):
        canonical = _canonical(loop)
        _require_resolved_reference(canonical[1], _current_record(loop, canonical), answer_ref, arguments)

    def verified_rewrite_selection(loop, root):
        """Project only the current C14 decision for the exact rewrite proposal."""
        stored = root.get('execution_authorization') or {}
        if stored.get('status') != 'decided':
            return None
        if stored.get('schema') != SCOPED_SCHEMA:
            # A historical named permit stays read-only. It grants no selection
            # in this frame, while sourcing still reads the original answer.
            return None
        canonical = _canonical(loop)
        record = _current_record(loop, canonical)
        request = record and record['request_original']['input']
        proposal = request and request.get('proposed_rewrite')
        if proposal:
            try:
                _require_resolved_reference(canonical[1], record, proposal['answer_ref'], proposal)
            except ContractError:
                return None
        return proposal or None

    def _require_resolved_reference(root, record, answer_ref, arguments):
        from data_agent.agent.request_requirements import analysis_obligation_sources
        if record is None:
            raise ContractError('execution_rewrite_scope',
                '原答尚未获本轮精确许可。请先明确本轮业务提议或核实原答。')
        if analysis_obligation_sources(root):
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
         canonical_action_arguments, _action, _check_action_scope, _scoped_permitted, _advance_request_sources,
         _parse_decisions, _allowed, _request_input_identities, _record_identity,
         _pending_for, _save_pending, _proposal_identity, _order_pending_proposals,
         _pending_study_candidates, _registered_study_candidates, _authorization_ready,
         _bound_chart_proposal, _comparison_receipt, _chart_dependencies_ready))
    return authorization_needed, authorize_once, require_tool_permission, prompt_hint, validate_execution_budget, rejected_publication_boundary, authorize_proposed_actions, permission_identity, inspect_permission, verify_recorded_source_change, require_resolved_reference, require_historical_business, authorize_rewrite, canonical_action_arguments, verified_rewrite_selection


(authorization_needed, authorize_once, require_tool_permission, prompt_hint, validate_execution_budget, rejected_publication_boundary, authorize_proposed_actions, permission_identity, inspect_permission, verify_recorded_source_change, require_resolved_reference, require_historical_business, authorize_rewrite, canonical_action_arguments, verified_rewrite_selection) = _create_execution_authorization_owner()
del _create_execution_authorization_owner
