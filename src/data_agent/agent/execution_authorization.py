"""One independent semantic permission decision owned by the canonical request.

Permission is not a plan, a field confirmation, a source grant or completion.
The root is the only live owner. Referenced documents are immutable originals.
"""
from __future__ import annotations






def _create_authorization_original_reader():
    import hashlib
    from data_agent.agent.publication.contracts import ContractError
    from contextlib import contextmanager
    from contextvars import ContextVar
    from copy import deepcopy
    from types import SimpleNamespace
    from data_agent.agent.authorization_contracts import validate_record_header, validate_record_originals
    from data_agent.agent.publication.contracts import strict_loads

    _dispatch_originals = ContextVar('dispatch_authorization_originals', default=None)

    @contextmanager
    def execution_originals():
        """Share immutable proof checks while each admission verifies live bindings and bytes."""
        token = _dispatch_originals.set(({}, {}))
        try:
            yield
        finally:
            _dispatch_originals.reset(token)

    def authorization_session_root(loop):
        from data_agent.config import get_config
        base = get_config().sessions_resolved.resolve()
        root = (base / loop.session_id).resolve()
        if not root.is_relative_to(base):
            raise ContractError('execution_authorization_path', '授权原件会话路径越界。')
        return root

    def read_authorization_original(loop, reference):
        if (not isinstance(reference, dict) or set(reference) != {'path', 'sha256'}
                or not all(isinstance(reference[k], str) for k in reference)):
            raise ContractError('execution_authorization_original', '授权原件引用无效。')
        phase = 'execution_authorization_original_resolve'
        try:
            root = authorization_session_root(loop)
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

    def read_authorization_record(session_id, root, binding):
        record = root.get('execution_authorization')
        if record is None:
            return None
        validate_record_header(record, binding)
        loop = SimpleNamespace(session_id=session_id)
        original = read_authorization_original(loop, record.get('request_ref'))
        dispatch = _dispatch_originals.get()
        verified = dispatch[1] if dispatch is not None else {}
        previous = verified.get(id(original))
        if previous is not None and previous[0] == record:
            read_authorization_original(loop, record['response_ref'])
            return previous[1]
        response = (read_authorization_original(loop, record.get('response_ref'))
                    if record['status'] in {'decided', 'rejected'} else None)
        failure = (read_authorization_original(loop, record.get('failure_ref'))
                   if record['status'] == 'unavailable' else None)
        checked = validate_record_originals(record, binding, original, response=response, failure=failure)
        if record['status'] == 'decided':
            verified[id(original)] = (deepcopy(record), checked)
        return checked

    return execution_originals, authorization_session_root, read_authorization_original, read_authorization_record

(execution_originals, authorization_session_root, read_authorization_original, read_authorization_record) = _create_authorization_original_reader()
del _create_authorization_original_reader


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
    from .execution_scope import dataset_arguments_for_tool
    from .authorization_contracts import SCOPED_SCHEMA, CHANNEL, MAX_RESPONSE_BYTES, INSTRUCTION_PREFIX, BUDGET_POLICY_SCHEMA, BUDGET_SELECTION_SCHEMA, BUDGET_PROFILES, BUDGET_INSTRUCTIONS, _budget_policy, _request_instructions, _reason_schema, _selected_budget, _catalog_view, _source_view, _offered_answer_refs, tool_definition, _parse_decisions, _business_scope
    _session_root = authorization_session_root
    _read_original = read_authorization_original
    _read_record = read_authorization_record










    def _new_budget_policy(loop, binding, *, delayed=False):
        state = getattr(loop.context, 'turn_state', None)
        if state is None:
            # A direct host/kernel permission check has no turn budget owner.
            # Normal model dispatch requires the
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




    def _apply_budget(loop, record, *, state=None, initial=False):
        if record is None or record['status'] != 'decided' or 'budget_selection' not in record:
            return  # A direct host check has no model-selected budget.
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
            'source_sha256': source['text_sha256'], 'project_name': loop.context.project_name,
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


    def _tool_contract(definition):
        def owner(callable_value):
            if callable_value is None:
                return None
            value = getattr(callable_value, '__func__', callable_value)
            code = getattr(value, '__code__', None)
            if code is None:
                code = getattr(getattr(type(value), '__call__', None), '__code__', None)
            from inspect import unwrap
            implementation = unwrap(value)
            implementation_code = getattr(implementation, '__code__', code)
            if code is not None and implementation_code is not code:
                identity = [_code_digest(code), _code_digest(implementation_code)]
                fingerprint = hashlib.sha256(encode(identity).encode('utf-8')).hexdigest()
            else:
                fingerprint = _code_digest(code) if code is not None else None
            return {'module': getattr(value, '__module__', type(value).__module__),
                    'qualname': getattr(value, '__qualname__', type(value).__qualname__),
                    'code_sha256': fingerprint}
        capability = definition.capability
        contract = {'definition': definition.to_llm_schema(), 'origin': definition.origin,
                'capability': capability.to_dict() if capability is not None else None,
                'execution_domain': definition.execution_domain,
                'owners': {name: owner(getattr(definition, name)) for name in ('func', 'declare', 'input_fields')}}
        from inspect import Parameter, signature
        contract['defaults'] = {name: param.default for name, param in signature(definition.func).parameters.items()
                                if param.default is not Parameter.empty}
        return contract


    def _catalog(names):
        from data_agent.tools.registry import registry
        rows = {}
        for index, name in enumerate(sorted(set(names))):
            contract = _tool_contract(registry.get(name))
            rows['tool_' + str(index)] = {'name': name, 'contract': contract,
                                         'contract_sha256': digest(encode(contract))}
        return rows

    def tool_contract_fingerprints(names):
        """The same real-owner contract at the main request and its C14."""
        from data_agent.tools.registry import registry
        return {name:digest(encode(_tool_contract(registry.get(name))))
                for name in names if registry.get(name) is not None}






    def _referenced_prior_requests(current, originals, by_request):
        """Rank literal navigation candidates; words never settle their meaning."""
        import re
        from .request_language import QUOTED_HISTORY_NAME, literal_business_title, reference_terms

        wanted = reference_terms(current)
        hits = {rid: wanted.intersection(reference_terms(text)) for rid, text in originals.items()}
        owners_by_fragment = {}
        for rid, matches in hits.items():
            for match in matches:
                owners_by_fragment.setdefault(match, set()).add(by_request[rid]['business_requirement_id'])
        folded = current.casefold()
        labels = {label.casefold() for match in re.findall(QUOTED_HISTORY_NAME, current)
                  for label in match if label}
        # A historical quoted name can also occur unquoted in the current
        # question. Keep it even under negation: C14 sees the actual originals.
        for original in originals.values():
            for match in re.findall(QUOTED_HISTORY_NAME, original):
                labels.update(label.casefold() for label in match if label and label.casefold() in folded)
        patterns = [re.compile(r'(?<![a-z0-9_])' + re.escape(label) + r'(?![a-z0-9_])'
                              if label.isascii() else re.escape(label), re.IGNORECASE)
                    for label in labels]
        ranks, references = {}, {}
        for rid, original in originals.items():
            item = by_request[rid]
            title = literal_business_title(original)
            full_title = bool(item['id'] == item['business_requirement_id'] and title
                              and title[1].strip().casefold() in folded)
            spans = {title.span(1)} if full_title else set()
            for sentence in re.finditer(r'[^。！？!?；;\r\n]+[。！？!?；;]*', original):
                if any(pattern.search(sentence[0]) for pattern in patterns):
                    spans.add(sentence.span())
            if spans:
                references[rid] = [{'start': start, 'end': end, 'text': original[start:end]}
                                   for start, end in sorted(spans)]
            ranks[rid] = (2 if full_title else int(bool(spans)),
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


    def _prior_business(loop, messages, root, remaining, sources, read_prior, proposed=(), exact_requests=()):
        """Offer verified old business candidates independently of conversational recency."""
        selected = root.get('business_requirement_id')
        if selected == root['id']:
            selected = None
        state = loop.context.analysis_state
        members = [r for r in state.answer_requirements if r.get('request_root')
                   and r.get('lifecycle_status') == 'active' and r['id'] != root['id']]
        owners = {r['id'] for r in members if r.get('business_requirement_id') == r['id']}
        proposed_owners = ({row.get('action', {}).get('arguments', {}).get('task_id')
            for row in proposed} |
            {row['business_requirement_id'] for row in members if row['source_message_ref'] in exact_requests}) & owners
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

        exact_owners = proposed_owners | ({selected} if selected else set())
        groups = {}
        for rid in sorted(originals, key=lambda rid: (by_request[rid]['business_requirement_id'] not in exact_owners, priority(rid))):
            item = by_request[rid]
            owner_row = item['id'] in owners
            group = ('business', item['business_requirement_id']) if owner_row or item['business_requirement_id'] in exact_owners or rid in changes or rid in references else ('request', rid)
            groups.setdefault(group, []).append(rid)
        exact, optional, exclude = [], [], set()
        omissions = []
        missing_exact = {by_request[rid]['business_requirement_id'] for rid in by_request
                         if rid not in originals and by_request[rid]['business_requirement_id'] in exact_owners}
        for owner in sorted(missing_exact):
            omissions.append({'business_id': owner, 'reason': 'canonical_original_unavailable',
                'request_ids': sorted(rid for rid in by_request if by_request[rid]['business_requirement_id'] == owner)})
            exclude.update(rid for rid in by_request if by_request[rid]['business_requirement_id'] == owner)
        remaining -= 2  # Array brackets for prior_business.
        for (kind, key), request_ids in groups.items():
            is_referenced = kind == 'business' and (ranked_owners.get(key, (0, 0))[0] > 0
                                                   or key in proposed_owners)
            if kind == 'business' and key in missing_exact:
                continue
            if kind == 'business':
                request_ids.sort(key=lambda rid: by_request[rid]['id'] != key)
                has_original = by_request[request_ids[0]]['id'] == key
                # Prevent generic history from sending one piece of a group
                # that did not fit or has lost its original request.
                if is_referenced or len(request_ids) > 1 or not has_original:
                    exclude.update(request_ids)
                if not has_original:
                    if is_referenced:
                        omissions.append({'business_id': key, 'request_ids': request_ids, 'reason': 'canonical_original_unavailable'})
                    continue
            if kind == 'business' and (key in exact_owners or is_referenced):
                # Literal competitors are decision context, including negative
                # aliases. Supply their full original and effective revisions
                # through the existing complete SDK capacity check as well.
                exact.append(request_ids)
            else:
                optional.append((key, request_ids))
        # Relevant originals and effective changes remain complete; unrelated
        # history alone shares the incidental allowance.
        rows = []
        for request_ids in exact:
            # Exact proposed identities use the existing complete SDK request
            # capacity check. The incidental history allowance must not remove
            # their original conditions or effective amendments.
            group_rows = [verified_row(rid) for rid in request_ids]
            rows.extend(group_rows)
            remaining = max(0, remaining-sum(map(_history_row_size, group_rows)))
        bindings = {}
        for row in rows:
            answers = bindings.setdefault(row['business_id'], [])
            if 'answer_ref' in row:
                answers.append(row['answer_ref'])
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
        return rows, remaining, exclude, bindings, omissions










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




    def _current_record(loop, canonical=None):
        _, root, _, binding = canonical or _canonical(loop)
        return _read_record(loop.session_id, root, binding)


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
            names = [row['name'] for row in request['tool_catalog'].values()]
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


    def _check_action_scope(loop, root, source, name, arguments, record, grants):
        from .local_analysis_permission import check_scoped_analysis_proposal, check_unit_proposal
        from .publication.continuation_view import selected_prior_readback
        if root.get('business_request', {}).get('arguments', {}).get('readback') and arguments:
            from data_agent.tools.registry import registry
            if dataset_arguments_for_tool(registry,name,arguments) and selected_prior_readback(root):
                raise ContractError('prior_measurement_readback_only','本次只读回已交付成员，不再派发数据计算。',
                    fault_scope='call',recoverability='correct_proposal')
        check_scoped_analysis_proposal(loop,root,name,arguments,record=record,grants=grants)
        check_unit_proposal(loop,name,arguments)


    def _action(name, arguments, *, canonical=False):
        from data_agent.agent.operation_contracts import operation_requested, operation_spec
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


    def canonical_action_arguments(loop, name, arguments):
        if name == 'create_chart':
            from data_agent.tools.visualization import chart_input_arguments
            return chart_input_arguments(loop.context, arguments)
        return arguments


    def _method_parameters_permitted(scope, name, args, *, defer_periods=True):
        from data_agent.tools._utils import PERIOD_PARAMETERS
        for limit in scope['parameter_limits']:
            if limit['tool']!=name or defer_periods and limit['parameter'] in PERIOD_PARAMETERS.get(name,()):continue
            value=args.get(limit['parameter'])
            if ('values' in limit and not any(encode(value)==encode(v) for v in limit['values'])
                    or 'minimum' in limit and (type(value) not in {int,float} or value<limit['minimum'])
                    or 'maximum' in limit and (type(value) not in {int,float} or value>limit['maximum'])):
                return False
        return True


    def _scoped_permitted(loop, root, tool, arguments, record, *, sources, grants):
        scope=record['business_scope']
        if scope['decision']!='allow' or tool.execution_domain not in scope['operations']:
            return False
        if any(limit['operation']==tool.execution_domain and tool.name not in limit['methods']
               for limit in scope.get('method_limits',[])):
            return False
        original=record['request_original']
        rows=[row for row in original['tool_catalog_original'].values() if row['name']==tool.name]
        if len(rows)!=1 or not _same_tool_contract(tool,rows[0]):
            raise ContractError('tool_contract_changed','原 C14 所见真实工具合同或执行者已变化。')
        args=tool.effective_arguments(arguments)
        if tool.name=='export_data':
            from data_agent.tools.data_io import export_destination
            try:export_destination(loop.context,args['path'])
            except (ValueError,OSError,TypeError):return False
        if args.get('task_id') not in (None, root['id']) and args['task_id'] not in scope['businesses']:
            return False
        from data_agent.tools.registry import registry
        from .operation_contracts import operation_sources, INPUT_OPERATIONS
        names=set(dataset_arguments_for_tool(registry,tool.name,args))
        names.update(operation_sources(tool.name,args))
        if tool.name=='run_python':names.update(args.get('inputs',()))
        if tool.name=='start_analysis':names.update(args.get('datasets',()))
        if tool.name=='start_analysis':
            missing=sorted(name for name in names if not loop.context.workspace._publication_dataset_exists(name))
            if missing:
                offered_uploads={row['dataset'] for row in original['input'].get('current_uploads',{}).get('uploads',[])}
                selected_sources={row['source_ref'] for row in scope['sources']}
                if any(name in offered_uploads and name not in selected_sources for name in missing):return False
                frame=getattr(loop,'_active_request_frame',None)
                proposed=list(getattr(frame,'proposed_actions',()))
                # Earlier, still-unexecuted input proposals of this same C14
                # identify a pending technical dependency, never a loaded source.
                proposed.extend({'name':row['name'],'arguments':row['action']['arguments']}
                    for row in original['input'].get('proposed_actions',{}).values()
                    if row['name'] in INPUT_OPERATIONS and isinstance(row.get('action'),dict)
                    and isinstance(row['action'].get('arguments'),dict))
                pending=any(name in root.get('request_upload_sources',{}) or any(
                    (call['name'] if isinstance(call,dict) else call.name) in INPUT_OPERATIONS
                    and (call['arguments'] if isinstance(call,dict) else call.arguments).get('name')==name
                    for call in proposed) for name in missing)
                error=ContractError('input_effect_pending' if pending else 'business_source_missing',
                    '所提来源尚未成功载入。' if pending else '当前没有已载入的所提数据集。',
                    fault_scope='call',recoverability='correct_proposal')
                if not pending:error.source_gap={'datasets':missing}
                raise error
        if not names.issubset(grants):return False
        if any(tool.execution_domain not in grant['operations'] for source in names for grant in grants[source]):
            return False
        if sources is not None and any(not loop.context.workspace._receipt_identity_matches(n,sources.get(n)) for n in names):
            raise ContractError('stale_request_source','实际读取来源版本与本请求已核范围不一致。',fault_scope='call',recoverability='correct_proposal')
        if not _method_parameters_permitted(scope,tool.name,args):return False
        if tool.name in {'read_file','load_data','reload_data'} and not (tool.name=='read_file' and args.get('view')=='accepted_answer'):
            from .publication.contracts import digest
            from data_agent.tools.file_ops import _safe_path
            from data_agent.tools.data_io import _resolve_source
            path_arg=args['path'] if tool.name=='read_file' else args['source']
            try:
                path=(_safe_path if tool.name=='read_file' else _resolve_source)(path_arg).resolve()
                from .publication.accepted_answers import is_answer_original
                if is_answer_original(path):return False
                entries=[item for item in scope['files'] if (_safe_path if tool.name=='read_file' else _resolve_source)(item['path']).resolve()==path]
                # An unselected path is not a source to open for hashing.
                # A current explicit file or verified result handle must own it
                # before any bytes are read by this authorization guard.
                actual_sha=None
                actual_raw=None
                permitted=False
                if len(entries)==1:
                    refs={entries[0]['path']}
                    uploads=original['input'].get('current_uploads',{}).get('uploads',[])
                    for ticket in uploads:
                        if _resolve_source('upload:'+ticket['upload_id']).resolve()==path:
                            refs.add(ticket['dataset'])
                    for dataset,identity in original['source_identities_original'].items():
                        if any(origin.get('source_id')==digest(str(path)) for origin in identity.get('source_origins',[])):
                            refs.add(dataset)
                    if any(row['source_ref'] in refs and tool.execution_domain in row['operations']
                            and (tool.name!='read_file' or row['fields'] is None and row['row_scope'] is None)
                            for row in scope['sources']):
                        actual_raw=path.read_bytes()
                        actual_sha='sha256:'+hashlib.sha256(actual_raw).hexdigest()
                        permitted=actual_sha==entries[0]['sha256']
                if not permitted and tool.name=='read_file':
                    # Result handles exist only after the actual producer. C14
                    # grants the business scope, never predicts these paths or
                    # SHA values. Reuse the existing exact receipt reader.
                    from .publication.facts import load_receipt_result
                    from .publication.products import verify_product_seal
                    for receipt in loop.context.analysis_state.tool_receipts:
                        if (receipt.get('request_requirement_id')!=root['id']
                                or receipt.get('execution_authorization_ref')!=record['request_ref']):continue
                        references=[(key,receipt.get(key) or {}) for key in ('detail_ref','product_ref','summary_ref')]
                        material_binding=receipt.get('skills_binding')
                        if (receipt.get('tool_name')=='list_skills' and path_arg.replace('\\','/').startswith('methods/')
                                and isinstance(material_binding,dict) and isinstance(material_binding.get('files'),list)):
                            references.extend(('method_material',item) for item in material_binding['files'])
                        for key,ref in references:
                            if not isinstance(ref,dict) or not ref.get('path'):continue
                            referenced=Path(ref['path']).resolve() if key=='method_material' else _safe_path(ref['path']).resolve()
                            if referenced!=path:continue
                            if key=='summary_ref':
                                if (not isinstance(receipt.get('tool_call_id'),str) or not receipt['tool_call_id']
                                        or not isinstance(ref.get('sha256'),str) or not re.fullmatch(r'sha256:[0-9a-f]{64}',ref['sha256'])
                                        or ref['sha256']!=receipt.get('result_sha256')):continue
                                from data_agent.agent.compact import _content_addressed_path
                                from data_agent.config import get_config
                                own=(get_config().sessions_resolved/loop.session_id/'tool_outputs').resolve()
                                prefix=_content_addressed_path(own,receipt['tool_call_id'],'').name.rsplit('__',1)[0]
                                if path.parent!=own or not re.fullmatch(re.escape(prefix)+r'__[0-9a-f]{10}\.txt',path.name):continue
                            from .operation_contracts import operation_requested
                            load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'],
                                operation=operation_requested(receipt['tool_name'],receipt['method_parameters']))
                            if key=='product_ref' and not verify_product_seal(loop.context,receipt):continue
                            if actual_sha is None:
                                actual_raw=path.read_bytes()
                                actual_sha='sha256:'+hashlib.sha256(actual_raw).hexdigest()
                            if ref.get('sha256')!=actual_sha:continue
                            if key=='summary_ref' and _content_addressed_path(path.parent,receipt['tool_call_id'],actual_raw.decode('utf-8')).resolve()!=path:continue
                            permitted=True
                            break
                        if permitted:break
                if not permitted:return False
            except (ValueError,OSError):return False
        if tool.name=='reload_data' and args['name'] in original['source_identities_original'] and args['name'] not in {row['source_ref'] for row in scope['sources']}:
            return False
        if tool.name=='load_sql':
            if not any(v['parameter']=='connection_string' and 'values' in v
                    for v in scope['parameter_limits'] if v['tool']==tool.name):
                return False
            refs={ref for ref,source in original['input'].get('sql_sources',{}).items()
                  if source['connection_string']==args['connection_string']}
            if len(refs)!=1 or not any(row['source_ref'] in refs and tool.execution_domain in row['operations']
                                      for row in scope['sources']):
                return False
        return True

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


    def _history_projection(loop, history, root, sources, expanded, *, rewrite=None, confirmation=None, proposed=()):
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
                remaining = max(0, remaining-_history_row_size(pinned))
                if confirmation:
                    from .publication.accepted_answers import answer_sources_current
                    if not answer_sources_current(loop, origin.answer['source_snapshot']):
                        raise ContractError('stale_answer_baseline', '同名原答的已选来源版本已变化。')
                    return [], [pinned], {}, []
            requested_answers = {row.get('action', {}).get('arguments', {}).get('readback', {}).get('answer_ref')
                for row in proposed if row.get('name') == 'continue_analysis'
                and isinstance(row.get('action', {}).get('arguments', {}).get('readback'), dict)}
            exact_requests = {rid for rid, header in headers.items()
                              if header[2]['answer_ref']['answer_id'] in requested_answers}
            business, remaining, exclude, bindings, omissions = _prior_business(
                loop, messages, root, remaining, sources, read_prior, proposed, exact_requests)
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
            return business, ([pinned] if pinned else []) + list(reversed(retained)), bindings, omissions
        except ContractError:
            raise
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
        actions = {f'proposal_{index}': {'name':call.name,
            'action':_action(call.name, canonical_action_arguments(loop, call.name, call.arguments), canonical=True)}
            for index, call in enumerate(proposed)}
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
        from data_agent.tools.registry import registry
        catalog = _catalog([name for name in registry.tool_names if registry.get(name).execution_domain is not None])
        from data_agent.session.uploads import current_request_uploads
        schema = SCOPED_SCHEMA
        # Keep one complete original. Positional references remain available
        # without repeating overlapping sentences in the actual C14 request.
        current_source = {**source, 'spans': [
            {key: row[key] for key in ('ref', 'start', 'end')} for row in source['spans']]}
        request = {'schema': schema, 'binding': binding,
            'current_request': current_source, 'source_identities': _source_view(sources),
            'source_identities_sha256': digest(encode(sources)), 'catalog_sha256': digest(encode(catalog)),
            'current_uploads': current_request_uploads(loop, binding['request_id']),
            'tool_catalog': _catalog_view(catalog)}
        from data_agent.skills.catalogue import method_catalogue
        request['method_materials']=method_catalogue()[0]
        business, prior_context, historical_bindings, omissions = _history_projection(
            loop, history, root, sources, expanded, rewrite=rewrite, confirmation=confirmation,
            proposed=actions.values())
        request['prior_business'] = business
        if omissions:
            request['history_candidates_incomplete'] = True
            request['history_omissions'] = omissions
        if prior_context:
            request['prior_requests'] = prior_context
        offered_answers = _offered_answer_refs(request)
        if offered_answers or len(historical_bindings)>1:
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
        sql_sources={}
        for row in actions.values():
            if row['name']=='load_sql':
                connection=row['action']['arguments']['connection_string']
                source_id=digest(connection)
                sql_sources['sql:'+source_id]={'connection_string':connection,'source_id':source_id}
        if sql_sources:request['sql_sources']=sql_sources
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
                  'business_scope': None}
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
                             business_scope=_business_scope(request, catalog, decisions))
            selected = _selected_budget(request, decisions)
            if selected is not None:
                completed['budget_selection'] = selected
        _save_root(loop, root, completed)
        _apply_budget(loop, completed, initial=True)




    def _advance_request_sources(loop, root, record, current):
        """Advance only actual immutable effects produced under this same scope."""
        from .operation_contracts import INPUT_OPERATIONS, DATASET_OPERATIONS
        from .operation_effects import resolve_operation_effect
        original=record['request_original']
        expected=dict(original['source_identities_original'])
        from .local_analysis_permission import source_scope_grants,derived_source_grants
        grants=source_scope_grants(loop.context,root,record,expected)
        if expected==current:return expected,grants
        scope=record['business_scope']
        if scope['decision']!='allow':return expected,grants
        from data_agent.tools.registry import registry
        for receipt in loop.context.analysis_state.tool_receipts:
            name=receipt['tool_name'];binding=receipt.get('operation_binding') or {}
            if (name not in INPUT_OPERATIONS|DATASET_OPERATIONS or receipt.get('request_requirement_id')!=root['id']
                    or binding.get('session_id')!=loop.session_id
                    or receipt.get('execution_authorization_ref')!=record['request_ref']):continue
            tool=registry.get(name)
            if tool is None or tool.execution_domain not in scope['operations']:continue
            parents=binding.get('source_data_identities',{})
            if name in DATASET_OPERATIONS:
                if (not parents or any(expected.get(n)!=identity for n,identity in parents.items())
                        or not set(parents).issubset(grants)
                        or any(not grant['allow_derived'] or tool.execution_domain not in grant['operations']
                               for parent in parents for grant in grants[parent])):continue
            try:effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=receipt['id'])
            except (ValueError,OSError):continue
            if not effect:continue
            writes=(effect.get('source_writes',{}) if name in INPUT_OPERATIONS else
                    {effect['object']['name']:effect['object']['identity']} if effect['object']['kind']=='dataset' else {})
            if writes and all(current.get(n)==identity for n,identity in writes.items()):
                expected.update(writes)
                if name in DATASET_OPERATIONS:
                    grants[effect['object']['name']]=derived_source_grants(loop.context,receipt,effect,grants)
                else:
                    grants.update(source_scope_grants(loop.context,root,record,expected,input_effect=effect))
        return expected,grants


    def _provenance(frame, round_num, binding):
        return {'round': round_num,
                'proposed_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                'frame': {'request_id': binding['request_id'],
                          'turn_id': getattr(frame, 'turn_id', None),
                          'sources_sha256': digest(getattr(frame, 'sources_json', '{}'))}}

    def require_tool_permission(loop, name, arguments):
        from data_agent.tools.registry import registry
        if name=='tool_search':return  # local contract discovery grants no content/data reads
        canonical=_canonical(loop);_,root,source,_=canonical
        record=_current_record(loop,canonical);_apply_budget(loop,record)
        tool=registry.get(name)
        if tool is None or not isinstance(arguments,dict) or record is None or record['status']!='decided':
            raise ContractError('execution_not_authorized','本请求没有有效业务范围许可。',fault_scope='call',recoverability='correct_proposal')
        arguments=canonical_action_arguments(loop,name,arguments)
        current=loop.context.workspace._publication_source_identities()
        sources,grants=_advance_request_sources(loop,root,record,current)
        if _scoped_permitted(loop,root,tool,arguments,record,sources=sources,grants=grants):
            _bind_workspace_scope(loop,record,sources,grants)
            _check_action_scope(loop,root,source,name,arguments,record,grants)
            return
        error=ContractError('execution_not_authorized','实际动作超出本请求来源、参数、方法或副作用范围。',fault_scope='call',recoverability='correct_proposal')
        error.closed_denial_proof={'request_ref':deepcopy(record['request_ref']),'response_ref':deepcopy(record['response_ref']),
            'tool_name':name,'request_id':record['binding']['request_id'],'arguments_sha256':digest(encode(arguments)),'status':'closed_nonpermission'}
        raise error


    def authorize_proposed_actions(loop, frame, calls, round_num):
        canonical=_canonical(loop)
        if _current_record(loop,canonical) is not None:return
        from data_agent.tools.registry import registry
        actions={}
        for call in calls:
            tool=registry.get(call.name)
            if call.name=='tool_search' or tool is None or tool.argument_errors(call.arguments):continue
            args=canonical_action_arguments(loop,call.name,call.arguments)
            actions['proposal_'+str(len(actions))]={'name':call.name,'action':_action(call.name,args,canonical=True),
                'provenance':_provenance(frame,round_num,canonical[3])}
        if actions:
            yield from _authorize(loop,canonical,actions,None,response_frame=frame,round_num=round_num)
            _accept_authorization_frame(loop,frame)


    def authorize_rewrite(loop, frame, arguments):
        canonical = _canonical(loop)
        frame.validate(loop)
        answer = json.loads(frame.view_json).get('answer_slots', {}).get(arguments['source_answer'])
        baseline = json.loads(frame.products_json).get('baseline_views', {}).get(answer)
        if not baseline:
            return
        if _current_record(loop, canonical) is None:
            authorize_once(loop, rewrite={'answer_ref': baseline['answer_ref'],
                                          'scope': arguments['scope'], 'audience': arguments['audience']})
            _accept_authorization_frame(loop, frame)
        try:
            require_resolved_reference(loop, baseline['answer_ref'], arguments=arguments)
        except ContractError as exc:
            if exc.code == 'execution_reference_unresolved':
                # This proposal still has no readable original. A separately
                # allowed execution scope survives that local terminal error;
                # use the existing single repair without changing its grant.
                record = _current_record(loop, canonical)
                if (record and record['status'] == 'decided'
                        and record['business_scope']['decision'] == 'allow'
                        and record['business_scope']['operations']):
                    raise ContractError('execution_rewrite_scope',
                        '所提原答不属于本次准确许可；本轮已授权的独立执行范围仍待交付。') from exc
            raise
        return baseline['answer_ref']

    def _bind_workspace_scope(loop,record,sources,grants):
        from .execution_scope import WorkspaceScopeSnapshot
        scope=record['business_scope']
        names=set(grants)
        loop._AgentLoop__context_operation('bind_dispatch', WorkspaceScopeSnapshot(
            phase='execution',session_id=loop.session_id,project_name=loop.context.project_name or '',
            allowed_datasets=frozenset(names)))

    def restore_request_scope(loop):
        """Restore this original C14's current sources, without a new decision."""
        scope=loop.context.workspace_scope or loop.context.refresh_workspace_scope()
        if scope.phase not in {'idle','execution'}:
            return False
        canonical=_canonical(loop)
        record=_current_record(loop,canonical)
        if record is None or record['status']!='decided' or record['business_scope']['decision']!='allow':
            return False
        # Cold recovery has no dispatch scope. An active scope may already
        # have been narrowed at a mutable boundary; the original C14 cannot
        # widen it again while validating a pending confirmation.
        if scope.phase=='execution':
            return True
        current=loop.context.workspace._publication_source_identities()
        sources,grants=_advance_request_sources(loop,canonical[1],record,current)
        sources={name:identity for name,identity in sources.items() if current.get(name)==identity}
        _bind_workspace_scope(loop,record,sources,{name:rows for name,rows in grants.items() if name in sources})
        return True

    def _accept_authorization_frame(loop, frame):
        record=_current_record(loop)
        if record is not None and record['status']=='decided':
            sources,grants=_advance_request_sources(loop,_canonical(loop)[1],record,
                                            loop.context.workspace._publication_source_identities())
            _bind_workspace_scope(loop,record,sources,grants)
        loop._late_authorization = (frame, _record_identity(_current_record(loop)))
        # Advance only this response's admission checkpoint, just as for a
        # committed native action. No new model response or source view exists.
        loop._active_request_frame = frame
        # Keep prior source effects already verified for this same response.
        # C14 cannot rewind them to the pre-input frame or bind current state.
        frame.accept_admission(loop)


    def prompt_hint(loop):
        return ('实际计算沿本轮原一次 C14 业务范围授权；范围内合法分轮与技术修正可继续。'
                '宿主逐次核实际来源版本、字段/窗口/方法/参数、真实前序和受控副作用；目录和方案不授执行权。')


    def authorized_business_ids(loop):
        record = _current_record(loop)
        if record is None or record['status'] != 'decided' or record['business_scope']['decision'] != 'allow':
            return frozenset()
        return frozenset(record['business_scope']['businesses'])

    def require_historical_business(loop, business_id, *, confirmed=False):
        record = _current_record(loop)
        if (record is None or record['status'] != 'decided' or record['business_scope']['decision'] != 'allow'
                or business_id not in record['business_scope']['businesses']):
            raise ContractError('execution_not_authorized', '本动作的原业务不在本次 C14 业务范围内。',
                                fault_scope='call', recoverability='correct_proposal')
        if confirmed:
            return
        selected = record.get('history_business_id')
        offered = {row['business_id'] for row in record['request_original']['input'].get('prior_business', ())}
        if business_id not in offered or selected not in (None, business_id):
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
        if (record is None or record['status']!='decided'
                or record['business_scope']['decision']!='allow'):
            raise ContractError('execution_reference_unresolved','原答没有本轮准确读取许可。')
        selected_answer=answer_ref.get('answer_id')
        grants=[row for row in record['business_scope']['answer_refs'] if row['answer_ref']==selected_answer]
        offered=record['offered_history_answers'].get(selected_answer)
        bindings=record['historical_bindings']
        selected_business=record.get('history_business_id')
        if (len(grants)!=1 or not offered or any(offered[key]!=answer_ref.get(key) for key in ('answer_id','sha256'))
                or bindings and not any(ref['answer_id']==selected_answer and ref['sha256']==offered['sha256']
                    for owner,refs in bindings.items() if selected_business in (None,owner) for ref in refs)):
            raise ContractError('execution_reference_unresolved','所选原答不属于本次准确AA许可与当前业务。')
        if arguments is not None and grants[0]['product_refs'] is not None:
            selected=arguments.get('product_refs')
            if selected is None or not set(selected)<=set(grants[0]['product_refs']):
                raise ContractError('execution_rewrite_scope','原答读取超出本次具名正式成员许可。')

    def publication_output_scope(loop, *, with_review_context=False):
        """Read the same verified C14 for disclosure, independently of compute."""
        canonical = _canonical(loop)
        record = _current_record(loop, canonical)
        decision = record['business_scope']['decision'] if record and record['status']=='decided' else None
        output = None
        sources,grants = {},{}
        if decision=='allow':
            sources,grants = _advance_request_sources(loop, canonical[1], record,
                loop.context.workspace._publication_source_identities())
            output = deepcopy(record['business_scope']),grants,record
        if not with_review_context:
            return output
        # Materials for the existing semantic review, not a second permission
        # state. Keep every current limit, including sources with no product.
        identity = _record_identity(record)
        review = {'session_id':loop.session_id,'request_id':canonical[3]['request_id'],
            'source_sha256':canonical[3]['source_sha256'],
            'authorization':{key:deepcopy(identity[key]) for key in
                ('schema','status','input_digest','request_ref','response_ref')} if identity is not None else None,
            'decision':decision,
            'output_limits':deepcopy(output[0]['output_limits']) if output is not None else None,
            'source_bindings':[{'dataset':name,
                'identity':{key:deepcopy(sources[name][key]) for key in
                    ('version_id','fingerprint','parent_version_ids','ancestor_version_ids') if key in sources[name]},
                'origins':[{'source_ref':grant['source_ref'],
                    'field_origins':deepcopy(grant['_field_origins'])} for grant in rows]}
                for name,rows in grants.items() if name in sources]}
        return output,review

    def receipt_output_scope(context, receipt, *, with_grants=True):
        """Read a receipt's original disclosure scope; never grant new execution."""
        from data_agent.config import get_config
        from .request_context import _source
        from data_agent.session.history import load_canonical_history
        from types import SimpleNamespace
        roots=[root for root in context.analysis_state.answer_requirements
               if root.get('request_root') and root['id']==receipt.get('request_requirement_id')]
        if len(roots)!=1:
            raise ContractError('product_disclosure_origin','当前产品没有唯一原请求披露出处。')
        root=roots[0]
        original=_source(load_canonical_history(context.session_id),root['source_message_ref'])
        if original!=root['original_text']:
            raise ContractError('product_disclosure_origin','当前产品原请求与规范历史不一致。')
        cfg=get_config()
        binding={'session_id':context.session_id,'request_id':root['source_message_ref'],
                 'source_sha256':digest(original),'project_name':context.project_name,
                 'project_root':str(cfg.project_resolved.resolve()),'sessions_root':str(cfg.sessions_resolved.resolve())}
        record=_read_record(context.session_id,root,binding)
        if (record is None or record['status']!='decided' or record['business_scope']['decision']!='allow'
                or receipt.get('execution_authorization_ref')!=record['request_ref']):
            raise ContractError('product_disclosure_origin','当前产品没有同一原C14的披露依据。')
        if not with_grants or not record['business_scope']['output_limits']:
            return deepcopy(record['business_scope']),{},record
        sources,grants=_advance_request_sources(SimpleNamespace(context=context,session_id=context.session_id),
            root,record,context.workspace._publication_source_identities())
        return deepcopy(record['business_scope']),grants,record


    def rejected_publication_boundary(loop):
        # Only a recorded failure needs this extra projection. Decided normal
        # paths keep their existing checks and incur no additional proof read.
        _, root, _, _ = _canonical(loop)
        if root.get('execution_authorization', {}).get('status') != 'rejected':
            return None
        record = _current_record(loop)  # Re-check the original SDK rejection.
        return {'source_message_ref':record['binding']['request_id'],
                'status':'rejected', 'error_code':record['error_code']}

    def verify_recorded_source_change(context, root, original, receipts):
        """Verify authorization provenance of completed same-request effects."""
        from types import SimpleNamespace
        from data_agent.config import get_config
        from data_agent.agent.authorization_contracts import SCOPED_SCHEMA
        from data_agent.agent.operation_contracts import operation_spec

        authorization = root.get('execution_authorization')
        if root.get('original_text') != original:
            return False
        operations = []
        for receipt in receipts:
            name = receipt.get('tool_name')
            if (name not in {'load_data', 'reload_data', 'replace_current_analysis_source'}
                    or receipt.get('request_requirement_id') != root['id']
                    or root['id'] not in receipt.get('requirement_ids', ())):
                return False
            action = operation_spec(name, receipt['method_parameters'])
            before = receipt.get('operation_binding', {})
            if before.get('session_id') != context.session_id or before.get('operation') != action:
                return False
            operations.append({'name': name, 'action': action})
        if not operations:
            return False
        if not isinstance(authorization, dict) or authorization.get('schema') != SCOPED_SCHEMA:
            return False
        cfg = get_config()
        binding = {'session_id': context.session_id, 'request_id': root['source_message_ref'],
                   'source_sha256': digest(original), 'project_name': context.project_name,
                   'project_root': str(cfg.project_resolved.resolve()),
                   'sessions_root': str(cfg.sessions_resolved.resolve())}
        record = _read_record(context.session_id, root, binding)
        if record is None or record['status'] != 'decided':
            return False
        from data_agent.agent.publication.facts import load_execution_binding
        from data_agent.tools.data_io import _resolve_source
        scope=record['business_scope']
        if scope['decision']!='allow':return False
        if root.get('business_requirement_id') not in (None,root['id']) and root['business_requirement_id'] not in scope['businesses']:
            return False
        catalog=record['request_original']['tool_catalog_original']
        for receipt in receipts:
            dispatch=load_execution_binding(context,receipt)
            if dispatch.get('execution_authorization_ref')!=record['request_ref']:return False
            rows=[r for r in catalog.values() if r['name']==receipt['tool_name']]
            if len(rows)!=1:return False
            contract=rows[0]['contract'];domain=contract['execution_domain']
            if domain not in scope['operations'] or any(limit['operation']==domain and receipt['tool_name'] not in limit['methods'] for limit in scope.get('method_limits',[])):return False
            args=dispatch['method_parameters']
            if args.get('task_id') not in (None,root['id']) and args['task_id'] not in scope['businesses']:
                return False
            if not _method_parameters_permitted(scope,receipt['tool_name'],args,defer_periods=False):return False
            if receipt['tool_name'] in {'load_data','reload_data'}:
                before=dispatch['operation_binding']['input_file']
                matches=[file for file in scope['files'] if file['sha256']==before['sha256']
                    and digest(str(_resolve_source(file['path']).resolve()))==before['source_id']]
                if len(matches)!=1:return False
        return True


    def _record_identity(record):
        if record is None:
            return None
        return {key: deepcopy(record.get(key)) for key in
                ('schema', 'binding', 'status', 'input_digest', 'request_ref', 'response_ref')}

    def permission_identity(loop):
        """Pin existing originals, never a cached permission decision."""
        record = _current_record(loop)
        return _record_identity(record)

    def inspect_permission(loop, pinned, name):
        """Separate a stable closed non-permission from an altered contract."""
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
        contract = _tool_contract(definition)
        return digest(encode(contract)) == row['contract_sha256']


    return authorization_needed, authorize_once, require_tool_permission, prompt_hint, validate_execution_budget, rejected_publication_boundary, authorize_proposed_actions, permission_identity, inspect_permission, require_resolved_reference, require_historical_business, authorize_rewrite, canonical_action_arguments, verified_rewrite_selection, authorized_business_ids, publication_output_scope, receipt_output_scope, restore_request_scope, tool_contract_fingerprints, verify_recorded_source_change


(authorization_needed, authorize_once, require_tool_permission, prompt_hint, validate_execution_budget, rejected_publication_boundary, authorize_proposed_actions, permission_identity, inspect_permission, require_resolved_reference, require_historical_business, authorize_rewrite, canonical_action_arguments, verified_rewrite_selection, authorized_business_ids, publication_output_scope, receipt_output_scope, restore_request_scope, tool_contract_fingerprints, verify_recorded_source_change) = _create_execution_authorization_owner()
del _create_execution_authorization_owner


from data_agent.agent.publication.contracts import ContractError
from data_agent.session.public_messages import _expanded_public_history
from data_agent.agent.publication.answer_source import _answer_origins, rewrite_choice_is_current, rewrite_original_targets

def authorize_confirmed_rewrite(loop, record):
    """Resolve a durable choice into the same one-shot exact rewrite permission."""
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.agent.confirmation.models import confirmation_reference
    from data_agent.agent.request_context import current_request_message

    binding = record.resolution_params['rewrite_choice']
    if (record.status != ConfirmationStatus.RESOLVED or not rewrite_choice_is_current(loop.context, record)
            or current_request_message(loop.session_id, loop.messages).get('request_id') != binding['request_id']):
        raise ContractError('execution_reference_unresolved', '尚未取得本次有效的原答选择。')
    refs = [row['answer_ref'] for row in binding['answers'] if row['answer_ref']['answer_id'] == record.response]
    if len(refs) != 1:
        raise ContractError('execution_reference_unresolved', '确认回答未选中本次提供的准确原答。')
    proposal = {'answer_ref': refs[0], 'scope': binding['scope'], 'audience': binding['audience']}
    confirmed = confirmation_reference(record)
    authorize_once(loop, rewrite=proposal, confirmation={key: confirmed[key] for key in (
        'confirmation_id', 'response_id', 'record_version', 'response')})
    require_resolved_reference(loop, refs[0], arguments=proposal)
    loop._prompt_cache_dirty = True

def _selected_rewrite_basis(loop, history, effective_requirements, read=None):
    """Only the current canonical root/style can select an exact baseline."""
    from data_agent.agent.request_context import current_request_root

    state = loop.context.analysis_state
    root = current_request_root(state, history.messages)
    if not root or not (answer_id := root.get('source_answer_id')):
        return None
    relations = root.get('context_sources', ())
    styles = [r for r in effective_requirements if r.get('lifecycle_status') == 'active'
              and r.get('presentation_role') == 'style' and r['source_message_ref'] == root['source_message_ref']]
    if not styles or any(r.get('source_answer_id') != answer_id or r.get('context_sources') != relations for r in styles):
        raise ContractError('answer_baseline', '当前改写原答案与规范范围登记不一致。')
    roots = rewrite_original_targets(loop, history, [rel['requirement_id'] for rel in relations])
    by_id = {r['id']: r for r in roots}
    if any(any(by_id[rel['requirement_id']].get(k, {}) != rel[k]
               for k in ('source_message_ref','business_scope','source_data_identities')) for rel in relations):
        raise ContractError('answer_baseline', '本次已选原目标来源或范围变化。')
    refs = [ref for ref in state.accepted_answers if ref['answer_id'] == answer_id]
    if len(refs) != 1:
        raise ContractError('answer_baseline', '当前改写没有唯一原接受对象。')
    ref, = refs
    require_resolved_reference(loop, ref)
    if read is None:
        query = _answer_origins(loop)
        expanded = _expanded_public_history(history.messages, loop.session_id, strict=True)
        headers = [h for h in query.headers(expanded, before_request=root['source_message_ref'])
                   if h[2]['answer_ref'] == ref]
        answer = query.open(headers[0], strict=True).answer if len(headers) == 1 else None
    else:
        answer = read(ref)
    if (answer is None or root.get('source_data_identities') != answer['source_snapshot']['data_identities']
            or not by_id.keys() <= {r['id'] for r in answer['source_snapshot']['requirements'] if not r['withdrawn']}):
        raise ContractError('answer_baseline', '本次所选原接受对象、原目标或来源身份不可核。')
    return ref, answer, roots
