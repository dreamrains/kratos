"""One independent semantic permission decision owned by the canonical request.

Permission is not a plan, a field confirmation, a source grant or completion.
The root is the only live owner. Referenced documents are immutable originals.
"""
from __future__ import annotations

def _create_execution_authorization_owner():
    from copy import deepcopy
    from dataclasses import dataclass
    import hashlib
    import json
    from pathlib import Path

    from .publication.contracts import ContractError, digest, encode, fields, strict_loads


    SCHEMA = 'request_execution_authorization.v1'
    CHANNEL = 'submit_authorization'
    MAX_RESPONSE_BYTES = 64000
    INSTRUCTIONS = (
        '独立核对本请求允许的操作，只通过唯一submit_authorization返回，不执行操作、不制定计划、不判完成。'
        'current_request是本次原文，prior_business仅帮助解析继续/代词，不能沿用历史授权。'
        '对tool_catalog每个实际合同给allow/deny/unknown；只有用户当前请求允许的动作才能allow。'
        '原问只要概念/方案、只改表达或明确不计算数据时，不允许业务启动、读取/计算/变换当前数据及为该计算发现工具。'
        '已有附件、历史曾分析、模型可能想用工具都不是计算许可。知识检索、独立文件/规则操作也须当前请求允许。'
        '当前请求明确要数据分析时，可允许实现该请求所需的现有方法和业务控制，不在这里挑算法、解释字段或代答确认。'
        '参数/字段/窗口仍不明确不等于请求禁止分析；真实歧义沿现有确认门解决。'
        '不能确定是否请求该动作就unknown；不能把reason或意图标签当额外许可。'
        '本次许可不证明来源、方法、用户确认或结论成立，后置一次审核独立核原问题和完成。'
    )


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


    def _tool_contract(definition):
        def owner(callable_value):
            if callable_value is None:
                return None
            value = getattr(callable_value, '__func__', callable_value)
            code = getattr(value, '__code__', None)
            if code is None:
                code = getattr(getattr(type(value), '__call__', None), '__code__', None)
            return {'module': getattr(value, '__module__', type(value).__module__),
                    'qualname': getattr(value, '__qualname__', type(value).__qualname__),
                    'code_sha256': hashlib.sha256(encode(_code_identity(code)).encode('utf-8')).hexdigest() if code is not None else None}
        capability = definition.capability
        return {'definition': definition.to_llm_schema(), 'origin': definition.origin,
                'capability': capability.to_dict() if capability is not None else None,
                'owners': {name: owner(getattr(definition, name)) for name in ('func', 'declare', 'input_fields')}}


    def _catalog():
        from data_agent.tools.registry import registry
        # Complete discovery is the same registry operation used by tool_search.
        rows = {}
        for index, name in enumerate(sorted(registry.tool_names)):
            contract = _tool_contract(registry.get(name))
            rows['tool_' + str(index)] = {'name': name, 'contract': contract,
                                         'contract_sha256': digest(encode(contract))}
        return rows


    def _catalog_view(catalog):
        # Authorization judges actions, not method parameters. Keep every actual
        # action and complete capability; the full schema/owner remains hash-bound
        # in the immutable local original rather than duplicated into model input.
        return {slot: {'name': row['name'],
                      'description': row['contract']['definition']['description'],
                      'capability': row['contract']['capability'],
                      'contract_sha256': row['contract_sha256']}
                for slot, row in catalog.items()}


    def _source_view(sources):
        return {name: {key: identity.get(key) for key in ('version_id', 'fingerprint', 'role')}
                for name, identity in sources.items()}


    def _prior_business(loop, history, root):
        owner_id = root.get('prior_business_requirement_id')
        if not owner_id:
            return []
        rows = []
        from .publication.requirements import _source
        for item in loop.context.analysis_state.answer_requirements:
            if (not item.get('request_root') or item.get('lifecycle_status') != 'active'
                    or item['id'] == root['id']
                    or not (item['id'] == owner_id or item.get('business_requirement_id') == owner_id)):
                continue
            try:
                # Compaction retains the original in its SHA-bound transcript,
                # not in the summary or necessarily in the live message tail.
                text = _source(history, item.get('source_message_ref'))
            except (ContractError, OSError, KeyError, TypeError) as exc:
                raise ContractError('execution_authorization_origin', '授权上下文原请求与规范历史不一致。') from exc
            if text != item.get('original_text'):
                raise ContractError('execution_authorization_origin', '授权上下文原请求与规范历史不一致。')
            rows.append({'request_id': item['source_message_ref'], 'text': text,
                         'necessary_scope': deepcopy(item.get('necessary_scope'))})
        return rows


    def tool_definition(request):
        decisions = {slot: {'enum': ['allow', 'deny', 'unknown']}
                     for slot in sorted(request['tool_catalog'])}
        return {'name': CHANNEL, 'description': '提交本次独立执行许可；不是主回答、执行计划或完成裁决。',
            'parameters': {'type': 'object', 'additionalProperties': False,
                'required': ['decisions', 'reason'], 'properties': {
                    'decisions': {'type': 'object', 'additionalProperties': False,
                                  'required': list(decisions), 'properties': decisions},
                    'reason': {'type': 'string', 'minLength': 1, 'maxLength': 500}}}}


    def _parse_decisions(request, original):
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
        return strict_loads(raw.decode('utf-8'), max_bytes=max(1, len(raw)))


    def _save_root(loop, root, record):
        state = loop.context.analysis_state
        before = deepcopy(root.get('execution_authorization'))
        revision = state.requirement_revision
        updated_at = state.updated_at
        root['execution_authorization'] = deepcopy(record)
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
                if (len(current) != 1 or current[0].get('execution_authorization') != record
                        or stored['requirement_revision'] != state.requirement_revision):
                    raise ContractError('execution_authorization_storage', '授权根保存回读不一致。',
                                        phase=phase)
        except BaseException as exc:
            if before is None:
                root.pop('execution_authorization', None)
            else:
                root['execution_authorization'] = before
            state.requirement_revision = revision
            state.updated_at = updated_at
            loop.context.requirement_revision = revision
            if isinstance(exc, OSError):
                raise ContractError('execution_authorization_storage', '授权根保存未完成。',
                                    path=['execution_authorization'], phase=phase) from exc
            raise
        # The first main request must be assembled only after durable permission.
        loop._prompt_cache_dirty = True
        loop._active_request_frame = None


    def _allowed(request, decisions):
        return {row['name']: row['contract_sha256'] for slot, row in request['tool_catalog'].items()
                if decisions['decisions'][slot] == 'allow'}


    def _current_record(loop):
        _, root, _, binding = _canonical(loop)
        record = root.get('execution_authorization')
        if record is None:
            return None
        if isinstance(record, dict):
            fields(record, {'schema', 'binding', 'status', 'input_digest', 'request_ref', 'allowed_contracts'},
                   {'response_ref', 'error_code', 'failure_ref'})
        if (not isinstance(record, dict) or record.get('schema') != SCHEMA
                or record.get('binding') != binding
                or record.get('status') not in {'requested', 'decided', 'rejected', 'unavailable'}):
            raise ContractError('execution_authorization_identity', '本次执行许可身份或状态无效。')
        original = _read_original(loop, record.get('request_ref'))
        request = original.get('input')
        if (not isinstance(request, dict) or request.get('binding') != binding
                or digest(encode(request)) != record.get('input_digest')
                or original.get('system') != INSTRUCTIONS
                or original.get('tools') != [tool_definition(request)]
                or digest(encode(original.get('tool_catalog_original'))) != request.get('catalog_sha256')
                or _catalog_view(original['tool_catalog_original']) != request.get('tool_catalog')
                or digest(encode(original.get('source_identities_original'))) != request.get('source_identities_sha256')
                or _source_view(original['source_identities_original']) != request.get('source_identities')):
            raise ContractError('execution_authorization_original', '授权请求原件与本次原根不一致。')
        if record['status'] == 'decided':
            response = _read_original(loop, record.get('response_ref'))
            decisions = _parse_decisions(request, response)
            if _allowed(request, decisions) != record.get('allowed_contracts'):
                raise ContractError('execution_authorization_original', '许可集合与原SDK裁决不一致。')
        else:
            if record.get('allowed_contracts') != {}:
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
        return record


    @dataclass(frozen=True)
    class AuthorizationFrame:
        session_id: str
        turn_id: str
        request_id: str
        request_json: str
        sources_json: str
        root_json: str
        requirement_revision: int

        def validate(self, loop):
            request = json.loads(self.request_json)
            _, root, _, binding = _canonical(loop)
            state = loop.context.analysis_state
            if (loop._interrupt_event.is_set() or self.session_id != loop.session_id
                    or self.turn_id != loop._publication_turn_id or self.request_id != binding['request_id']
                    or binding != request['binding']
                    or state.requirement_revision != self.requirement_revision
                    or encode(root) != self.root_json
                    or encode(loop.context.workspace._publication_source_identities()) != self.sources_json
                    or digest(encode(_catalog())) != request['catalog_sha256']):
                raise ContractError('stale_execution_authorization', '前置请求期间原文、来源、目录或原根已变化。')


    def authorization_needed(loop):
        return _current_record(loop) is None


    def authorize_once(loop):
        """Exactly one independent closed response per canonical request."""
        if _current_record(loop) is not None:
            return
        from data_agent.llm.client import LLMClient, bind_request_frame, bind_request_purpose
        from data_agent.llm.request_policy import ONE_SHOT
        history, root, source, binding = _canonical(loop)
        sources = loop.context.workspace._publication_source_identities()
        catalog = _catalog()
        request = {'schema': SCHEMA, 'binding': binding,
            'current_request': source, 'source_identities': _source_view(sources),
            'source_identities_sha256': digest(encode(sources)), 'catalog_sha256': digest(encode(catalog)),
            'current_uploads': deepcopy(getattr(loop, '_current_uploads', {})),
            'prior_business': _prior_business(loop, history, root), 'tool_catalog': _catalog_view(catalog)}
        client = loop.auxiliary_llm_client or loop.client
        if isinstance(client, LLMClient):
            client = client.for_purpose(request_policy=ONE_SHOT)
        tools = [tool_definition(request)]
        folder = 'authorization_' + digest(encode([binding, 'C14'])).removeprefix('sha256:')[:24]
        request_ref = _write_original(loop, folder, 'request.json',
            {'input': request, 'system': INSTRUCTIONS, 'tools': tools,
             'tool_catalog_original': catalog, 'source_identities_original': sources})
        record = {'schema': SCHEMA, 'binding': binding, 'status': 'requested',
                  'input_digest': digest(encode(request)), 'request_ref': request_ref,
                  'allowed_contracts': {}}
        _save_root(loop, root, record)
        frame = AuthorizationFrame(loop.session_id, loop._publication_turn_id, source['request_id'],
                                   encode(request), encode(sources), encode(root),
                                   loop.context.analysis_state.requirement_revision)
        loop._execution_authorization_client = client
        try:
            if loop._interrupt_event.is_set():
                raise ContractError('cancelled', '前置请求已取消，未派发新的授权调用。')
            with bind_request_purpose('execution_authorization'), bind_request_frame(frame):
                response = client.chat([{'role': 'user', 'content': encode(request)}],
                                       system=INSTRUCTIONS, tools=tools)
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
        original = {'text': response.text, 'tool_calls': [
            {'id': c.id, 'name': c.name, 'arguments': c.arguments, 'raw_arguments': c.raw_arguments}
            for c in response.tool_calls]}
        response_ref = _write_original(loop, folder, 'response.json', original)
        try:
            decisions = _parse_decisions(request, original)
        except ContractError as exc:
            completed = dict(record, status='rejected', response_ref=response_ref, error_code=exc.code)
        else:
            completed = dict(record, status='decided', response_ref=response_ref,
                             allowed_contracts=_allowed(request, decisions))
        _save_root(loop, root, completed)


    def _allowed_names(record):
        if record is None:
            return frozenset()
        from data_agent.tools.registry import registry
        allowed = set()
        for name, expected in record['allowed_contracts'].items():
            tool = registry.get(name)
            if tool is not None and digest(encode(_tool_contract(tool))) == expected:
                allowed.add(name)
        return frozenset(allowed)


    def allowed_tool_names(loop):
        return _allowed_names(_current_record(loop))


    def require_tool_permission(loop, name):
        from data_agent.tools.registry import registry
        record = _current_record(loop)
        expected = record['allowed_contracts'].get(name) if record is not None else None
        tool = registry.get(name)
        if expected is None or tool is None or digest(encode(_tool_contract(tool))) != expected:
            raise ContractError('execution_not_authorized',
                '本请求没有该动作的独立执行许可；请只交付当前允许的回答或说明真实未决项。',
                fault_scope='call', recoverability='correct_proposal')


    def prompt_hint(loop):
        record = _current_record(loop)
        return encode({'status': record['status'] if record else 'not_requested',
                       'permitted_tools': sorted(_allowed_names(record)),
                       'boundary': '仅以上动作可派发；不授来源/字段/方法或完成，不扩大工具合同。'})

    return authorization_needed, authorize_once, allowed_tool_names, require_tool_permission, prompt_hint


(authorization_needed, authorize_once, allowed_tool_names, require_tool_permission, prompt_hint) = _create_execution_authorization_owner()
del _create_execution_authorization_owner
