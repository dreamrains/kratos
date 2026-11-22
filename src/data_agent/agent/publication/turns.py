"""Main-response admission into the existing requirement/plan transaction.

These are local request views and an adapter to the original plan owner, not
another planner, state machine or completion store.
"""
from data_agent.agent.confirmation import runtime as confirmation_runtime
import data_agent.agent.request_requirements as _owned_request_requirements
import data_agent.agent.request_context as _owned_request_context
from copy import deepcopy
from dataclasses import dataclass, field
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from data_agent.session.history import load_canonical_history

from data_agent.agent.publication.contracts import ContractError, SCHEMA, encode, strict_loads, prior_delivery_products
from data_agent.agent.execution_authorization import permission_identity as _permission_identity, inspect_permission as _inspect_permission

_owner = ContextVar("main_response_owner", default=None)


def dispatch_guard_identity(frame_type):
    """In-process guard bindings of one frame, never a durable trust token."""
    return encode({name: {'function': id(fn), 'code': id(fn.__code__),
        'defaults': [id(v) for v in fn.__defaults__ or ()],
        'keywords': {k: id(v) for k, v in (fn.__kwdefaults__ or {}).items()}}
        for name in ('require_offered_tool', 'validate_admission', 'validate', '_validate_owner')
        for fn in [getattr(frame_type, name)]})


@contextmanager
def selected_baseline_metadata(loop, frame, baseline, answer_ref, *, native_read=False):
    """Yield explicit metadata inputs under this exact native/terminal fence."""
    _validate_baseline_metadata_origin(loop, frame, native_read=native_read)
    import json
    pinned = json.loads(frame.products_json).get('baseline_views', {}).get(baseline['answer_id'])
    if not pinned or pinned['answer_ref'] != answer_ref:
        raise ContractError('stale_answer_baseline', '选择的原答案期望与冻结原件不一致。')
    context = loop.context
    state = context.analysis_state
    from data_agent.agent.publication.answer_source import rewrite_original_targets
    history = load_canonical_history(loop.session_id)
    roots = rewrite_original_targets(loop, history, baseline['source_requirement_ids'])
    history_digest = history.sha256 if native_read else frame.history_digest
    proof = {'selection_kind': 'response', 'session_id': loop.session_id, 'request_id': frame.request_id,
             'answer_ref': deepcopy(answer_ref), 'root_ids': [r['id'] for r in roots],
             'data_identities': deepcopy(baseline['data_identities']), 'history_digest': history_digest}
    try:
        yield deepcopy(proof)
        _validate_baseline_metadata_origin(loop, frame, native_read=native_read)
        if (loop.context is not context or context.analysis_state is not state
                or load_canonical_history(loop.session_id).sha256 != history_digest):
            raise ContractError('stale_answer_baseline', '选择期间原上下文或规范请求已变化。')
    except ContractError as error:
        try:
            from data_agent.agent.publication.accepted_answers import _archive_product_failure
            if not getattr(error, '_product_view_diagnostic_attempted', False):
                _archive_product_failure(loop, frame, None, '', error, None, None, None, None,
                    selection={'metadata_selection': proof, 'workspace_scope': vars(loop.context.workspace_scope)},
                    stage='selected_metadata_read')
        except Exception:
            pass  # Diagnostics cannot mask the original product refusal.
        raise


def _validate_baseline_metadata_origin(loop, frame, *, native_read):
    if native_read:
        frame.validate_admission(loop)
        if encode(getattr(loop,'_effective_rule_context',{})) != frame.rules_json:
            raise ContractError('stale_request_rules','主请求实际规则上下文发生变化。')
    else:
        _validate_terminal_origin(loop, frame)


TERMINAL_CHANNEL = 'submit_answer'


def _replacement_schema(content_item, parts=None):
    return {'type': 'array', 'minItems': 1, 'maxItems': len(parts) if parts is not None else 256,
        'items': {'type': 'object', 'additionalProperties': False,
            'required': ['part_id', 'content'], 'properties': {
                'part_id': {'enum': list(parts)} if parts is not None else {'type':'string'},
                'content': content_item}}}


def terminal_tool_definition(loop=None, *, rewrite=False):
    """The actual terminal business contract, independent of plan stages."""
    if rewrite:
        answer_slot = {'type': 'string', 'pattern': r'^answer_[0-9]+$'}
        return {'name': 'rewrite_answer',
                'description': '选择本次准确原答及范围、受众。原问明确指向同一标题而确有多份原答时，提交全部对应槽供原卡确认。宿主核准后提供材料，用 submit_answer 交付。',
                'parameters': {'type': 'object', 'additionalProperties': False,
                    'required': ['audience', 'scope'],
                    'oneOf': [{'required': ['source_answer']}, {'required': ['source_answers']}],
                    'properties': {'source_answer': answer_slot,
                                   'source_answers': {'type':'array', 'minItems':2, 'maxItems':8,
                                                      'uniqueItems':True, 'items':answer_slot},
                                   'audience': {'enum': ['business', 'analyst', 'manager', 'plain', 'technical']},
                                   'scope': {'enum': ['turn', 'session']}}}}
    string = {'type':'string','minLength':1,'maxLength':12000}
    content_item = {
        'type':'object','additionalProperties':False,'required':['purpose','text'],
        'properties':{'purpose':{'enum':['knowledge','interpretation','limitation','conditional_action']},
                      'text':string,
                      'text_units':{'type':'array','minItems':1,'maxItems':32,
                          'description':'可选原文Unicode区间[start,end)，顺序完整覆盖非空白正文；每单元保完整前提/否定/AND和停止条件，原一次审核独立去留，不自动切句或改写。',
                          'items':{'type':'object','additionalProperties':False,'required':['start','end'],
                              'properties':{'start':{'type':'integer','minimum':0},'end':{'type':'integer','minimum':1}}}},
                      'position':{'enum':['before_products','after_products'],
                                  'description':'正文在本次已核产品块之前或之后；只控制排版。'}}}
    from data_agent.agent.publication.answer_references import run_schema
    content_item['properties']['runs'] = run_schema()
    # A product node is an explicit selection, not prose-to-fact inference.
    # Both selection forms feed the same owner/fresh checks and renderer.
    content_item.pop('required')
    content_item['properties']['product'] = {
        'type':'string','pattern':r'^product_[0-9]+$',
        'description':'显式选择本次product_slots中的一个产品，沿原产品块呈现真实值/图；不填数值或解释文本。'}
    content_item['oneOf'] = [
        {'required':['purpose','text'],'not':{'anyOf':[{'required':['product']},{'required':['runs']}]}},
        {'required':['purpose','runs'],'not':{'anyOf':[{'required':['product']},{'required':['text']}]}},
        {'required':['product'],'not':{'anyOf':[{'required':[key]}
            for key in ('purpose','text','runs','position','text_units')]}}]
    from data_agent.agent.publication.answer_references import quantity_run_schema
    content_item['properties']['literal_references'] = {
        'type': 'array', 'maxItems': 256,
        'description': '保原句时显式声明Unicode数量区间[start,end)和本次value引用；宿主核原字面/数值/单位，不猜语义。仅与text并用。',
        'items': {'type': 'object', 'additionalProperties': False, 'required': ['start', 'end', 'value'],
            'properties': {'start': {'type': 'integer', 'minimum': 0},
                           'end': {'type': 'integer', 'minimum': 1}, 'value': quantity_run_schema()}}}
    content_item['dependencies'] = {'literal_references': ['text']}
    properties = {'content': {'type':'array','maxItems':256,'items':content_item}}
    required=['content']
    properties['products'] = {'type':'array','uniqueItems':True,'maxItems':2048,
        'items':{'type':'string','pattern':r'^product_[0-9]+$'},
        'description':'选择本次product_slots实际需要的真实产品身份；宿主从回执绑定值、类型、指标、窗口、单位与来源。included_by_default=true的产品已按有效原问及回执纳入，不需再次选择。选择不能缩小原问分母或改变方法、权限。'}
    repair = getattr(loop, '_terminal_repair', None)
    if repair is not None:
        properties = {'repair_of': {'const': repair['token']},
            'replacements': _replacement_schema(content_item, repair['parts'])}
        required = ['repair_of', 'replacements']
    parameters = {'type':'object','additionalProperties':False,'required':required,'properties':properties}
    return {'name': TERMINAL_CHANNEL,
            'description':'提交解释、限制和条件建议。宿主按已核义务纳入必答产品，products可附加需要展示的产品。终稿独立提交，开放内容沿原一次审核。',
            'parameters':parameters}


def terminal_tool_definitions(loop=None):
    root = _owned_request_context.current_request_root(loop.context.analysis_state, loop.messages) if loop is not None else None
    if getattr(loop, '_terminal_repair', None) is not None or (
            root and root.get('execution_authorization', {}).get('status') in {'decided', 'rejected'}):
        return [terminal_tool_definition(loop)]
    return [terminal_tool_definition(loop), terminal_tool_definition(loop,rewrite=True)]


def terminal_recovery_checkpoint(loop):
    """Restore the same request's consumed allowance from existing session meta.

    Missing/corrupt repair details cannot create a new allowance. The original
    confirmation continuation also persists these fields in its turn tracking.
    """
    from data_agent.session.history import _read_meta_file, _session_dir
    request_id = _owned_request_context.current_request_message(loop.session_id, loop.messages).get('request_id')
    saved = _read_meta_file(_session_dir(loop.session_id)).get('terminal_recovery', {})
    if (request_id and isinstance(saved, dict) and saved.get('request_id') == request_id
            and saved.get('used')):
        loop._turn_finalization_recovery_used = True
    return {'request_id': request_id, 'used': bool(getattr(loop, '_turn_finalization_recovery_used', False))}


def terminal_submission_record(response):
    """Original submissions in the existing journal, outside model context."""
    calls = []
    for call in response.tool_calls:
        raw = getattr(call, 'raw_arguments', None)
        raw = raw if isinstance(raw, str) else encode(call.arguments)
        row = {'name': call.name, 'id': call.id}
        try:
            raw.encode('utf-8')
        except UnicodeEncodeError:
            row.update(raw_encoding='utf8_surrogatepass_hex', raw_arguments=raw.encode('utf-8', errors='surrogatepass').hex())
        else:
            row.update(raw_encoding='utf8', raw_arguments=raw)
        calls.append(row)
    record={'request_id': response.request_frame.request_id, 'turn_id': response.request_frame.turn_id,'calls':calls}
    if response.text:
        try:response.text.encode('utf-8')
        except UnicodeEncodeError:
            record.update(text_encoding='utf8_surrogatepass_hex',text=response.text.encode('utf-8',errors='surrogatepass').hex())
        else:record.update(text_encoding='utf8',text=response.text)
    return record


def record_terminal_failure(loop,response,error):
    """Keep every actual refused submission, including the final failed B."""
    from data_agent.agent.publication.accepted_answers import _archive_candidate
    import logging
    try:
        record=terminal_submission_record(response)
        raw=(record['text'] if not record['calls'] and record.get('text_encoding')=='utf8' else encode(record))
        snapshot=getattr(getattr(loop,'_publication_runtime',None),'snapshot',None)
        _archive_candidate(loop,snapshot,raw,[{'code':error.code,'reason':str(error),'path':error.path}])
    except Exception as secondary:
        # Fault observation cannot mask the original refusal or add a retry.
        logging.getLogger(__name__).warning('Terminal rejection archive failed: %s',type(secondary).__name__)


def _request_part_repair(loop, frame, raw, channel, original, issues, *, prepared):
    from .answer_references import expand_reference_tables
    if not issues or getattr(loop, '_turn_finalization_recovery_used', False):
        return
    turn = getattr(loop.context, 'turn_state', None)
    limit = getattr(getattr(turn, 'budget', None), 'max_elapsed_seconds', None)
    if limit is not None and turn.elapsed_seconds >= limit:
        return  # Existing publisher retains facts with no new author allowance.
    _validate_terminal_origin(loop, frame)
    from data_agent.agent.publication.contracts import digest
    parts = list(dict.fromkeys(issue['part_id'] for issue in issues))
    frozen = {key: getattr(frame, key) for key in
        ('session_id', 'turn_id', 'request_id', 'sources_json', 'goals_json',
         'bindings_json', 'products_json', 'rules_json', 'method_json', 'plan_state_json')}
    token = digest(encode({'frame': frozen, 'arguments': raw}))
    loop._terminal_repair = {'token': token, 'parts': parts, 'arguments': deepcopy(raw),
        'channel': channel, 'frame': frozen, 'prepared': prepared, 'runtime': loop._publication_runtime,
        'raw_arguments': original if isinstance(original, str) else encode(raw),
        'issues': deepcopy(issues)}
    if loop._terminal_rewrite_staged:
        state = loop.context.analysis_state
        loop._terminal_repair['staged_scope'] = (state.answer_requirements, state.requirement_revision,
                                                 list(loop.context.turn_requirement_ids))
    exc = ContractError('terminal_parts_repair', '终稿存在可重提的局部部件。',
                        fault_scope='call', recoverability='correct_proposal')
    exc.feedback = {'repair_of': token, 'parts': [
        {'part_id': part_id, 'submitted_part': deepcopy(raw['content'][int(part_id.split(':')[1])]),
         'errors': [{key: issue[key] for key in ('code', 'reason', 'path')}
                    for issue in issues if issue['part_id'] == part_id]} for part_id in parts],
        'instruction': '只替换具名坏部件；其余正文、产品、原问及顺序由宿主保留。使用本次实际提供的引用。',
        'available_products': list(__import__('json').loads(frame.view_json).get('product_slots', {})),
        'available_references': list(expand_reference_tables(__import__('json').loads(frame.view_json)))}
    raise exc


def _assemble_part_repair(repair, raw):
    if raw['repair_of'] != repair['token']:
        raise ContractError('terminal_repair_identity', '修复不属于原提交。')
    replacements = raw['replacements']
    ids = [row['part_id'] for row in replacements]
    if len(set(ids)) != len(ids) or set(ids) != set(repair['parts']):
        raise ContractError('terminal_repair_parts', '须且仅须替换全部具名坏部件，不能改变有效部件。')
    merged = deepcopy(repair['arguments'])
    for row in replacements:
        merged['content'][int(row['part_id'].split(':')[1])] = row['content']
    return merged, repair['channel']


def is_terminal_response(response):
    return not response.tool_calls or any(c.name in {TERMINAL_CHANNEL,'rewrite_answer'} for c in response.tool_calls)


def answer_owner(requirements, request_id):
    """The current canonical request owns prose; execution children own products."""
    owners = [r for r in requirements if r.get('request_root') and not r['withdrawn']
              and r.get('source_turn') == request_id]
    if len(owners) != 1:
        raise ContractError('answer_owner', '当前原请求没有唯一有效的宿主回答归属。')
    return owners[0]


@contextmanager
def bind_turn_owner(loop, frame):
    token = _owner.set((loop, frame))
    try:
        yield
    finally:
        _owner.reset(token)


def current_turn_owner():
    owner = _owner.get()
    if owner is None:
        raise ContractError("request_frame", "工具没有当前主响应归属。")
    return owner


@dataclass(frozen=True)
class RequestFrame:
    session_id: str
    turn_id: str
    request_id: str
    history_digest: str
    requirement_revision: int
    sources_json: str
    view_json: str
    tools_json: str = "[]"
    method_json: str = "{}"
    request_source_json: str = "{}"
    goals_json: str = "[]"
    products_json: str = "{}"
    bindings_json: str = "[]"
    plan_state_json: str = "{}"
    rules_json: str = "{}"
    permission_json: str = "null"
    prerequisites_json: str = "{}"
    guards_json: str = "{}"
    checked_starts: set = field(default_factory=set, init=False, compare=False, repr=False)
    proposed_actions_original: tuple = field(default=(), init=False, compare=False, repr=False)

    @property
    def proposed_actions(self):
        return [strict_loads(raw) for raw in self.proposed_actions_original]

    def bind_proposed_actions(self, calls):
        proposed = tuple(encode({'id': call.id, 'name': call.name,
            'arguments': deepcopy(call.arguments)}) for call in calls)
        if self.proposed_actions_original and self.proposed_actions_original != proposed:
            raise ContractError('request_proposals_changed', '本响应的完整动作顺序或参数已变化。')
        identifiers = [call.id for call in calls]
        if (any(not isinstance(value, str) or not value for value in identifiers)
                or len(set(identifiers)) != len(identifiers)):
            raise ContractError('request_proposals_identity', '本响应的实际动作身份缺失或重复。')
        if not self.proposed_actions_original:
            object.__setattr__(self, 'proposed_actions_original', proposed)

    @classmethod
    def capture(cls, loop, *, tools=None, _permission=_permission_identity, _guards=dispatch_guard_identity):
        from data_agent.tools.registry import registry
        history = load_canonical_history(loop.session_id)
        view = getattr(loop, "_publication_request_view", {})
        sources = loop.context.workspace._publication_source_identities()
        source = _owned_request_context.request_source_view(loop, history)
        if tools is not None and source != getattr(loop, '_publication_request_source', None):
            raise ContractError('request_source_view', '实际请求原文视图与规范历史不一致。')
        if tools is not None and (view.get('model_view_schema') != 'publication_model_view.v3'
                or view.get('request_source') != _owned_request_context.public_request_source(source)):
            raise ContractError('request_source_view', '实际请求未提供本版完整原文与全部引用区间。')
        goals = [r for r in loop.context.analysis_state.answer_requirements if r.get('lifecycle_status') == 'active']
        return cls(loop.session_id, loop._publication_turn_id, source["request_id"],
                   history.sha256, loop.context.analysis_state.requirement_revision,
                   encode(sources), encode(view), encode(tools or []), encode(loop._current_method_binding()),
                   encode(source), encode(goals), encode(getattr(loop, '_publication_terminal_products', {})),
                   encode(getattr(loop, '_publication_terminal_requirements', [])),
                   encode(loop.context.analysis_state.analysis_plan or {}),
                   encode(getattr(loop,"_effective_rule_context",{})), encode(_permission(loop)),
                   encode({name: list(registry.get(name).requires) for name in registry.tool_names}), _guards(cls))

    def source_span(self, source_ref=None):
        import json
        source = json.loads(self.request_source_json)
        source_ref = source['message_ref'] if source_ref is None else source_ref
        matches = [s for s in source['spans'] if s['ref'] == source_ref]
        if len(matches) != 1:
            raise ContractError('request_source_ref', '原文引用未由本次实际请求提供。', path=['source_ref'], fault_scope='call', recoverability='correct_proposal')
        span = matches[0]
        if (source['request_id'] != self.request_id or source['history_digest'] != self.history_digest
                or source['text'][span['start']:span['end']] != span['text']):
            raise ContractError('request_source_ref', '原文引用没有精确的当前消息归属。')
        return span

    def source_origin(self, source_ref):
        span = self.source_span(source_ref)
        return {'source_message_ref': self.request_id, 'source_start': span['start'],
                'source_end': span['end'], 'original_text': span['text']}

    def original_span(self, loop, reference, *, history=None):
        """Resolve only a source actually offered by this current response."""
        import json
        self.validate_admission(loop)
        offered=json.loads(self.view_json).get('original_request_slots',{})
        row=offered.get(reference) if isinstance(reference,str) else None
        state = loop.context.analysis_state
        original = _owned_request_requirements._original_request_rows(state, _owned_request_context.current_request_root(state, loop.messages)) if row else []
        if not any(reference == f'original_{i}' and row == candidate for i, candidate in enumerate(original)):
            raise ContractError('scope_amendment_origin','具名变更须选择本次实际提供的同业务旧原请求。',
                path=['original_ref'],fault_scope='call',recoverability='correct_proposal')
        _owned_request_requirements._verify_request_spans(loop.session_id, history or load_canonical_history(loop.session_id), [row])
        return deepcopy(row)

    def visible_refs(self):
        import json
        view = json.loads(self.view_json)
        visible = {kind: [p['id'] if isinstance(p, dict) else p[0] for p in view.get(key, [])]
                   for kind, key in (('claim', 'claims'), ('artifact', 'artifacts'), ('effect', 'effects'))}
        if view.get('model_view_issue'):
            for row in view.get('product_slots',{}).values():
                visible[row['kind']].append(row['ref'])
        return visible

    def answer_baseline(self, loop, answer_slot, *, with_products=False, native_read=False):
        return self._read_baseline(loop, answer_slot, with_products=with_products,native_read=native_read)[2]

    def _read_baseline(self, loop, answer_slot, *, with_products=False, native_read=False):
        import json
        from data_agent.agent.publication.answer_source import answer_baselines, _baseline_product_views
        from data_agent.agent.publication.accepted_answers import _archive_product_failure, read_answer
        offered = json.loads(self.view_json).get('reusable_answers', [])
        if len({b['answer_id'] for b in offered}) != len(offered):
            raise ContractError('answer_baseline','实际提供的原接受答案身份重复。')
        candidates = [b for i,b in enumerate(offered) if 'answer_'+str(i) == answer_slot]
        if len(candidates) != 1:
            raise ContractError('answer_baseline', '改写须选择本次提供的精确原接受答案。',
                path=['source_answer'], fault_scope='call', recoverability='correct_proposal')
        baseline = candidates[0]
        pinned = json.loads(self.products_json).get('baseline_views', {}).get(baseline['answer_id'])
        try:
            from data_agent.agent.publication.continuation_view import answer_summary
            if pinned is None:
                raise ContractError('stale_answer_baseline', '本次原答案没有冻结原件。')
            ref = pinned['answer_ref']
            original = read_answer(loop.session_id, ref)

            def selected(ref_to_read):
                if ref_to_read != ref:
                    raise ContractError('stale_answer_baseline', '规范原答登记与本次冻结原件不一致。')
                return original

            exact = answer_baselines(loop, answer_id=baseline['answer_id'], read=selected)
            if len(exact) != 1:
                raise ContractError('stale_answer_baseline', '本次原答案身份摘要与完整原对象不一致。')
            verified = answer_summary(exact[0])
            if 'turn_id' not in baseline:
                verified = {k:verified[k] for k in ('answer_id', 'session_id', 'content_sha256')}
                for req in exact[0]['requirements']:
                    if req.get('request_root') and req['id'] in baseline['source_requirement_ids']:
                        candidate = dict(verified, source_requirement_ids=[req['id']],
                                         original_requests=[req.get('source_request', req['text'])]
                                         if baseline['original_requests'] else [])
                        if candidate == baseline and req['id'] in exact[0]['source_requirement_ids']:
                            verified = candidate
                            break
            if verified != baseline:
                raise ContractError('stale_answer_baseline', '本次原答案身份摘要与完整原对象不一致。')
            baseline = exact[0]
            if with_products:
                with selected_baseline_metadata(loop, self, baseline, ref,native_read=native_read) as metadata:
                    products = _baseline_product_views(loop, ref, answer=original,metadata_selection=metadata)
                baseline = (baseline, products)
        except (ValueError, OSError, KeyError, TypeError) as cause:
            exc = (cause if isinstance(cause, ContractError) and cause.code == 'stale_answer_baseline'
                   else ContractError('stale_answer_baseline', '准确原答案原件或完整视图不能重新核定。'))
            if not getattr(cause, '_product_view_diagnostic_attempted', False):
                _archive_product_failure(loop, self, None, '', exc, None, None, pinned, None,
                    selection={'answer_id': baseline['answer_id'], 'answer_ref': (pinned or {}).get('answer_ref')},
                    stage='selected_baseline', first_error=cause)
            if exc is cause: raise
            raise exc from cause
        return ref, original, baseline

    def prior_request(self,loop,slot,*,business_id):
        import json
        self.validate_admission(loop)
        offered=json.loads(self.view_json).get('request_slots',{})
        row=offered.get(slot) if isinstance(slot,str) else None
        if row is None or row.get('business_id')!=business_id:
            raise ContractError('request_scope_ref','撤回须选择本次实际提供的同业务原追问。',
                path=['scope','source_request'],fault_scope='call',recoverability='correct_proposal')
        history = load_canonical_history(loop.session_id)
        current = _owned_request_context.current_request_message(loop.session_id, history.messages).get('request_id')
        if _owned_request_requirements._prior_request_rows(loop.context.analysis_state, current, selected=row['id']) != [row]:
            raise ContractError('stale_request_scope','原追问已变化、撤回或不再属于当前业务。')
        _owned_request_requirements._verify_request_spans(loop.session_id, history, [row])
        return deepcopy(row)

    def require_offered_tool(self, loop, registry, name, *, _inspect=_inspect_permission,
                             _inspect_code=_inspect_permission.__code__):
        """Admit against this actual request, without activating any tool group.

        Registry execution retains argument validation, hooks and permissions.
        Equal current and offered contracts make that its one schema authority.
        """
        import json
        self.validate_admission(loop)
        if _inspect.__code__ is not _inspect_code:
            raise ContractError('execution_authorization_owner', '真实许可检查所有者已变化。')
        _inspect(loop, json.loads(self.permission_json), name)
        prerequisites = json.loads(self.prerequisites_json)
        current = registry.get(name)
        if name in prerequisites and (current is None or current.requires != prerequisites[name]):
            raise ContractError('tool_contract_changed', '本帧钉扎的工具派发前提已变化。')
        offered = next((t for t in json.loads(self.tools_json) if t["name"] == name), None)
        if offered is None:
            raise ContractError("tool_not_offered", "该工具未在本次实际请求中提供；不能执行或自动扩组。",
                                fault_scope="call", recoverability="correct_proposal")
        current_view = next((t for t in loop._tools_for_current_round() if t['name'] == name), None)
        if current is None or encode(current_view) != encode(offered):
            raise ContractError('tool_contract_changed', '本次提供的工具合同已变化。')
    def _validate_owner(self, loop):
        if (getattr(loop, "_active_request_frame", None) is not self
                or self.session_id != loop.session_id or self.turn_id != loop._publication_turn_id
                or loop._interrupt_event.is_set()):
            raise ContractError("request_frame", "响应不属于当前有效请求，不能接受取消、晚到或跨会话结果。")

    def validate(self, loop):
        self._validate_owner(loop)
        late = getattr(loop, '_late_authorization', None)
        if late and late[0] is self:
            self.validate_admission(loop)
        elif loop.context.analysis_state.requirement_revision != self.requirement_revision:
            raise ContractError("stale_request_frame", "请求期间需求发生未声明变化。")
        if load_canonical_history(loop.session_id).sha256 != self.history_digest:
            raise ContractError("stale_request_frame", "请求期间原消息或需求发生未声明变化。")
        import json
        if encode(getattr(loop,'_effective_rule_context',{}))!=self.rules_json:
            raise ContractError('stale_request_rules','主请求实际规则上下文发生变化。')
        current = loop.context.workspace._publication_source_identities()
        if current != json.loads(self.sources_json):
            raise ContractError("stale_request_source", "请求期间来源版本发生变化。")
        goals = [r for r in loop.context.analysis_state.answer_requirements if r.get('lifecycle_status') == 'active']
        if (not late or late[0] is not self) and encode(goals) != self.goals_json:
            raise ContractError('stale_request_goal', '请求期间原目标或范围发生未声明变化。')
        if encode(loop.context.analysis_state.analysis_plan or {}) != self.plan_state_json:
            raise ContractError('stale_request_plan', '请求期间原计划或方法参数发生未声明变化。')

    def validate_admission(self, loop):
        """Recognize only this response's committed domain writes, never rebind it."""
        self._validate_owner(loop)
        expected = getattr(loop, '_native_admission_state', None)
        origin = (self.requirement_revision, self.plan_state_json, self.goals_json)
        committed = expected[1] if expected and expected[0] is self else origin + (self.sources_json,)
        if _admission_state(loop.context.analysis_state) != committed[:3]:
            raise ContractError('stale_admission', '需求或计划发生本响应以外的变化。')
        if encode(loop.context.workspace._publication_source_identities()) != committed[3]:
            raise ContractError('stale_request_source', '当前来源版本与原响应快照不一致。')

    def admitted_sources(self, loop):
        expected = getattr(loop, '_native_admission_state', None)
        return expected[1][3] if expected and expected[0] is self else self.sources_json

    def accept_admission(self, loop, *dispatch, sources=None):
        sources = self.admitted_sources(loop) if sources is None else sources
        loop._native_admission_state = (self, (*_admission_state(loop.context.analysis_state), sources), *dispatch)

    def accept_source_effect(self, loop, receipt_id):
        """Advance the existing admission checkpoint only by a verified effect.

        A producer's new dataset is not a replacement of the original input.
        No inventory observation alone can authorize a changed or missing source.
        """
        import json
        self._validate_owner(loop)
        expected = json.loads(self.admitted_sources(loop))
        current = loop.context.workspace._publication_source_identities()
        if current == expected:
            return
        from data_agent.agent.operation_effects import resolve_operation_effect
        from data_agent.agent.operation_contracts import INPUT_OPERATIONS
        effect = resolve_operation_effect(session_id=self.session_id, receipt_id=receipt_id) if receipt_id else None
        writes = {}
        if effect and effect['action'] in INPUT_OPERATIONS:
            writes = effect.get('source_writes', {})
        elif effect and effect['object']['kind'] == 'dataset':
            writes = {effect['object']['name']: effect['object']['identity']}
        if not writes:
            raise ContractError('stale_request_source', '来源变化没有本响应已核执行效果。')
        expected.update(writes)
        if current != expected:
            raise ContractError('stale_request_source', '来源变化超出本响应已核执行效果。')
        admission = loop._native_admission_state
        loop._native_admission_state = (self, admission[1][:3] + (encode(expected),), *admission[2:])


def _admission_state(state):
    return (state.requirement_revision, encode(state.analysis_plan or {}),
            encode([r for r in state.answer_requirements if r.get('lifecycle_status') == 'active']))


def current_business_owner(loop):
    """The selected business of this canonical request, independent of intent tags."""
    state = loop.context.analysis_state
    root = _owned_request_context.current_request_root(state, loop.messages)
    if root is None:return None
    from data_agent.agent.request_requirements import request_business_owners
    return next(iter(request_business_owners(state, root).values()), None)


def bind_start_obligations(loop, frame, arguments, *, proposed_calls=()):
    """Retain the proposed original duties before independent action permission."""
    from data_agent.agent.request_requirements import analysis_obligation_sources, bind_proposed_analysis_obligations
    from data_agent.agent.request_context import LOCAL_ANALYSIS_BINDING_VERSION
    frame.validate_admission(loop)
    root = _owned_request_context.ensure_request_root(loop)
    # This binds original spans and current ticket metadata only. The actual
    # start/read guards still wait for the real choice; blocking this producer
    # would also prevent the existing record-only card from ever becoming ready.
    old = analysis_obligation_sources(root)
    old_proposals = root.get('request_obligations', [])
    if ((old or old_proposals) and root.get('business_request',{}).get('action')=='start_analysis'
            and root['business_request']['arguments']==arguments):
        return  # Same already-bound action; frame/source validation above still applies.
    key = (encode(arguments), frame.admitted_sources(loop),
           encode([root['id'], root.get('request_upload_sources'), old, root.get('local_analysis_binding'), old_proposals]))
    if key in frame.checked_starts:
        return
    sources, bindings, obligations = bind_proposed_analysis_obligations(
        loop, root, arguments, proposed_calls=proposed_calls or frame.proposed_actions)
    if not sources and not obligations:
        return
    if old or old_proposals:
        if sources == old and bindings == root.get('local_analysis_binding', {}) and obligations == old_proposals:
            frame.checked_starts.add(key)
            return
        from data_agent.agent.execution_authorization import authorization_needed
        grows_unexecuted=(not root.get('business_request') and set(old)<=set(sources)
            and all(sources[name]==identity and bindings.get(name)==root['local_analysis_binding'][name]
                    for name,identity in old.items()) and all(row in obligations for row in old_proposals)
            and authorization_needed(loop))
        if not grows_unexecuted:
            raise ContractError('business_obligations_changed', '原问已登记的义务不能由新工具参数覆盖。',
                                fault_scope='call', recoverability='correct_proposal')
    state = loop.context.analysis_state
    revision, updated = state.requirement_revision, state.updated_at
    keys = {'local_analysis_sources': sources, 'local_analysis_binding': bindings, 'request_obligations': obligations,
            'local_analysis_binding_version': LOCAL_ANALYSIS_BINDING_VERSION}
    before = deepcopy(root)
    try:
        root.update(keys)
        state.requirement_revision += 1
        loop.context.requirement_revision = state.requirement_revision
        state.save()
    except BaseException:
        root.clear()
        root.update(before)
        state.requirement_revision, state.updated_at = revision, updated
        loop.context.requirement_revision = revision
        raise
    frame.accept_admission(loop)
    frame.checked_starts.add((key[0], key[1], encode([root['id'], root.get('request_upload_sources'), sources, bindings, obligations])))
    loop._prompt_cache_dirty = True


def admit_native_call(loop, frame, call, tool, arguments, *, on_input_preparation=None):
    """Bind execution products to the original request, without creating goals."""
    from data_agent.session.task_manager import task_manager
    from data_agent.tools.analysis_flow import commit_analysis_plan
    from data_agent.agent.analysis_plan_contracts import normalize_delivery
    from data_agent.agent.publication.contracts import digest
    from data_agent.agent.operation_contracts import direct_operation
    from data_agent.agent.analysis_plan_contracts import is_catalog_scope, is_file_scope
    errors = tool.argument_errors(arguments)
    if errors:
        raise ContractError('invalid_tool_arguments', encode(errors), path=errors[0]['path'], fault_scope='call', recoverability='correct_proposal')
    if tool.name in {'record_evidence_record','propose_hypotheses'} and current_business_owner(loop) is None:
        raise ContractError('business_binding_required', '注解或候选须属于本次已明确选择的真实业务；不能从工具错误创建业务。',
                            fault_scope='call', recoverability='correct_proposal')
    if tool.name == 'read_file' and arguments.get('view') == 'accepted_answer':
        qualify_read(loop, frame, arguments, fresh=True)
        root = _owned_request_context.ensure_request_root(loop)
        # Exact expression-source access belongs to the current canonical
        # request, never to the previous calculation's active execution cursor.
        return {'requirement_ids': [root['id']], 'required_delivery_ids': [],
                'execution_deliveries': [], 'input_data_identities': {}}
    if tool.name == 'preview_data':
        from data_agent.agent.local_analysis_permission import approved_preview_scope, approved_preview_reservation
        root = _owned_request_context.ensure_request_root(loop)
        if approval := approved_preview_scope(root):
            _, identity = approved_preview_reservation(loop, root, arguments, approval)
            return {'requirement_ids': [root['id']], 'required_delivery_ids': [], 'execution_deliveries': [],
                    'input_data_identities': {arguments['name']: identity}, 'exploration_only': True}
    if tool.declare is None:
        return False
    declarations = tool.declare(loop.context, arguments)
    from data_agent.agent.execution_scope import EXPLORATION_TOOLS
    empty_exploration = not declarations and tool.name in EXPLORATION_TOOLS
    if not declarations and not empty_exploration:
        return False
    root = _owned_request_context.ensure_request_root(loop)
    state = loop.context.analysis_state
    if tool.name == 'start_analysis':
        bind_start_obligations(loop, frame, arguments)
    from data_agent.agent.request_requirements import business_input_current, independent_continuation, request_business_owners
    owners = request_business_owners(state, root)
    before = deepcopy(state.__dict__)
    previous_ids = list(loop.context.turn_requirement_ids)
    domain_only = direct_operation(tool.name, arguments)
    metadata_only = domain_only or all(d['kind'] == 'table' and (is_catalog_scope(d['scope']) or is_file_scope(d['scope'])) for d in declarations)
    # Empty bounded exploration binds this invocation, never a prior step.
    # It declares no formal delivery and retains the original read/field guard.
    exploration = empty_exploration or (not metadata_only and not owners and tool.name in EXPLORATION_TOOLS)
    if not metadata_only and not owners and not exploration:
        raise ContractError('business_binding_required','正式计算前须在原业务事务明确新建、继续或换源关系。',recoverability='correct_proposal')
    metadata_only = metadata_only or exploration
    if metadata_only:
        # Declare the original request's desired transition before dispatch.
        # A failed mutation retains this pending requirement, never a fake effect.
        input_retirement = None
        continuation = None
        from data_agent.agent.operation_contracts import INPUT_OPERATIONS
        with task_manager.authority_guard():
            if tool.name in INPUT_OPERATIONS:
                from data_agent.tools.registry import registry
                from data_agent.agent.execution_authorization import require_tool_permission

                frame.validate_admission(loop)
                frame.require_offered_tool(loop, registry, tool.name)
                require_tool_permission(loop, tool.name, arguments)
            try:
                with task_manager.plan_transaction():
                    if tool.name in INPUT_OPERATIONS:
                        if tool.name == 'reload_data':
                            from data_agent.session.uploads import require_historical_reload_offer

                            require_historical_reload_offer(loop, frame, arguments)
                        scope = loop.context.workspace_scope
                        if scope is not None and scope.phase not in {'legacy','error'}:
                            if not callable(on_input_preparation):
                                raise ContractError('input_transaction_owner', 'Input preparation needs this invocation rollback owner.')
                            if scope.plan_id and task_manager.get_active_plan_id(loop.session_id, loop.context.project_name or '') != scope.plan_id:
                                raise ContractError('stale_admission', 'The original task plan changed before input preparation.')
                            sources = frame.admitted_sources(loop)
                            input_retirement = loop.prepare_for_bound_upload()
                            # Same-invocation cleanup only; never a model product,
                            # receipt field, cache or alternative permission proof.
                            on_input_preparation(input_retirement, sources)
                    if tool.name in {'start_analysis','continue_analysis','withdraw_current_analysis','replace_current_analysis_source'}:
                        from data_agent.tools.analysis_flow import _business_owner
                        from data_agent.agent.operation_contracts import operation_spec
                        with bind_turn_owner(loop,frame):
                            owner = root if tool.name=='start_analysis' else _business_owner(
                                data=arguments.get('data') if tool.name=='replace_current_analysis_source' else None,
                                task_id=arguments.get('task_id'))[2]
                        if tool.name=='withdraw_current_analysis':
                            from data_agent.tools.analysis_flow import _withdrawal
                            _withdrawal(loop,frame,owner,arguments.get('scope'))
                        if tool.name == 'continue_analysis' and arguments.get('readback') is not None:
                            from data_agent.agent.publication.continuation_view import qualify_prior_readback
                            qualify_prior_readback(root, owner, arguments)
                        spec=operation_spec(tool.name,arguments)
                        transition = {**deepcopy(spec),'owner_id':owner['id'],'source_message_ref':frame.request_id}
                        if tool.name == 'continue_analysis' and independent_continuation(
                                root, owner, proposed=arguments.get('obligations') is not None):
                            continuation = transition
                        else:
                            root['business_request'] = transition
                    outputs = [normalize_delivery(dict(d, requirement_id=root['id'], label=tool.name + ':' + str(i))) for i, d in enumerate(declarations)]
                    root['uses_data'] = True
                    state.requirement_revision += 1
                    loop.context.requirement_revision = state.requirement_revision
                    frame._validate_owner(loop)
                    state.save()
            except Exception as error:
                if getattr(error, 'code', None) == 'input_rollback_conflict':
                    raise  # Never overwrite a successor after compensation refused.
                # The task transaction restores task files; restore the original
                # preparation projection/scope too, never a successor projection.
                if input_retirement is not None:
                    loop.rollback_bound_upload(input_retirement)
                state.__dict__.clear();state.__dict__.update(before)
                loop.context.turn_requirement_ids=previous_ids
                loop.context.requirement_revision=state.requirement_revision
                if tool.name in INPUT_OPERATIONS:
                    state.save(touch=False)
                raise
        binding = {'requirement_ids': [root['id']], 'required_delivery_ids': [d['id'] for d in outputs],
                   'execution_deliveries': outputs, 'method': tool.name, 'method_parameters': deepcopy(arguments)}
        if domain_only: binding['input_data_identities'] = {}
        if exploration: binding['exploration_only'] = True
        frame.accept_admission(loop, {**binding, '_business_continuation': continuation})
        loop._prompt_cache_dirty = True
        return binding
    step_id = 'step_' + digest(encode([loop.session_id, frame.request_id, call.id])).removeprefix('sha256:')[:20]
    plan = deepcopy(state.analysis_plan or {})
    if any(s['step_id'] == step_id for s in plan.get('method_plan', [])):
        raise ContractError('duplicate_admission', '同一调用不能再次登记或执行。')
    sources = {name for d in declarations for name in d['scope'].get('datasets', [])}
    identities = {name: loop.context.workspace._publication_data_identity(name) for name in sources}
    if any(not identity for identity in identities.values()):
        raise ContractError('source_missing', '实际来源版本不可核。', fault_scope='call', recoverability='correct_proposal')
    business_id = root.get('business_requirement_id')
    if root.get('business_continuation') and identities:
        applicable = [owner for owner in owners.values() if all(
            business_input_current(state, owner, name, identity) for name, identity in identities.items())]
        if len(applicable) != 1:
            raise ContractError('business_source_binding','实际计算没有唯一的已登记业务来源。',recoverability='correct_proposal')
        business_id = applicable[0]['id']
    if business_id and tool.name != 'replace_current_analysis_source' and any(
            r.get('lifecycle_status') == 'active' and r.get('business_requirement_id') == business_id
            and sources.intersection(r.get('source_binding', {}).get('stale_source_dependencies', {}).get('datasets', []))
            for r in state.answer_requirements):
        raise ContractError('source_replacement_pending', '当前分析的旧派生对象依赖已替换来源；须基于新源重建并明确换绑。', recoverability='correct_proposal')
    deliveries = [normalize_delivery(dict(d, requirement_id=business_id or root['id'], label=tool.name + ':' + str(i)))
                  for i, d in enumerate(declarations)]
    ids = {d['id'] for d in deliveries}
    # These are execution-output declarations in the original plan, never
    # answer_requirements. An identical product moves to this exact step;
    # prior receipts retain their immutable registered plan artifacts.
    active = {r['id'] for r in state.answer_requirements if r.get('lifecycle_status') == 'active'}
    completed = {t.get('step_id') for t in task_manager.list_all(include_stale=True)
        if t.get('session_id') == loop.session_id and t.get('status') == 'completed'}
    needed = {s['step_id'] for s in plan.get('method_plan', []) if s['step_id'] not in completed}
    while True:
        expanded = needed | {dep for s in plan.get('method_plan', []) if s['step_id'] in needed
            for dep in s.get('required_evidence_step_ids', [])}
        if expanded == needed:break
        needed = expanded
    steps = []
    moved_steps = {}
    declared_by_id = {d['id']: d for d in deliveries}
    by_id = {r['id']: r for r in state.answer_requirements}
    business_inputs = _owned_request_requirements.plan_business_inputs(state, plan, loop.context.workspace)
    for original in plan.get('method_plan', []):
        if original['step_id'] in completed and original['step_id'] not in needed:
            continue  # Immutable plan artifacts/receipts retain completed products.
        if original.get('requirement_ids') and not active.intersection(original['requirement_ids']):
            continue
        kept = [d for d in original.get('required_deliveries', []) if d['id'] not in ids
            and (not by_id[d['requirement_id']].get('request_root')
                 or not by_id[d['requirement_id']].get('business_scope', {}).get('datasets')
                 or set(d['scope'].get('datasets', [])).issubset(business_inputs.get(
                     d['requirement_id'], set(by_id[d['requirement_id']]['business_scope']['datasets']))))]
        if kept:
            steps.append(dict(deepcopy(original), required_deliveries=kept))
        elif original.get('required_deliveries') and all(
                d['requirement_id'] == business_id and declared_by_id.get(d['id']) == d
                for d in original['required_deliveries']):
            # Only this exact producer's complete transfer replaces a node.
            # Partial steps and unrelated retired goals grant no dependency move.
            moved_steps[original['step_id']] = original.get('required_evidence_step_ids', [])
    for step in steps:
        step['required_evidence_step_ids'] = list(dict.fromkeys(
            step_id if sid in moved_steps else sid
            for sid in step.get('required_evidence_step_ids', [])))
    # Internal edges between merged producers become no self-edge. Keep every
    # external prerequisite; the existing validator rejects missing nodes/cycles
    # and the original transaction rolls back instead of silently deleting edges.
    upstream = list(dict.fromkeys(sid for dependencies in moved_steps.values()
                                 for sid in dependencies if sid not in moved_steps))
    steps.append(dict(step_id=step_id, goal=root['original_text'], expected_output='所选生产者的实际产品',
        evidence_requirements=['原请求、当前来源和真实工具回执'], dataset_inputs=sorted(sources),
        required_deliveries=deliveries, method=tool.name, method_parameters=deepcopy(arguments),
        combination_mode='independent', required_evidence_step_ids=upstream))
    plan.update(contract_version='stage3c0b.v2', requirement_revision=state.requirement_revision + 1,
                goal=root['original_text'], method_plan=steps)
    metadata_only = domain_only or all(d['kind'] == 'table' and (is_catalog_scope(d['scope']) or is_file_scope(d['scope'])) for d in deliveries)
    loop._record_owned_step(step_id)
    try:
        with task_manager.plan_transaction():
            state.requirement_revision += 1
            root['uses_data'] = True
            if sources and not metadata_only:
                business = next(r for r in state.answer_requirements if r['id'] == business_id and r.get('lifecycle_status') == 'active')
                if any(not business_input_current(state,business,n,identity) for n,identity in identities.items()):
                    raise ContractError('business_source_binding','计算来源不属于已登记原业务版本；须先沿原业务事务变更。',recoverability='correct_proposal')
            committed = commit_analysis_plan(plan, dispatch_step_id=step_id, _return_plan_locator=True)
            loop.context.turn_requirement_ids = list(dict.fromkeys(previous_ids + [root['id']]))
            loop.context.requirement_revision = state.requirement_revision
            state.save()
    except Exception:
        state.__dict__.clear(); state.__dict__.update(before)
        loop.context.turn_requirement_ids = previous_ids
        loop.context.requirement_revision = state.requirement_revision
        state.save(touch=False)
        raise
    loop._prompt_cache_dirty = True
    frame.accept_admission(loop)
    locator = committed.get("_plan_artifact_locator")
    if type(locator) is dict:
        loop._native_admission_state += ({"_formal_plan_artifact": {
            "plan_id": committed["plan"]["id"],
            "plan_sha256": committed["plan"]["plan_sha256"],
            "step_id": step_id, "method": tool.name,
            "method_parameters": deepcopy(arguments), "locator": deepcopy(locator),
        }},)
    suspension = loop._confirm_native_input_fields(tool, arguments, declarations)
    if suspension is not None:
        return suspension
    return True


def _stage_rewrite(loop, frame, arguments, view, products):
    """Qualify the exact source and stage its relationship for terminal admission."""
    from data_agent.agent.execution_authorization import require_resolved_reference
    from data_agent.agent.request_requirements import register_rewrite_style
    from data_agent.agent.publication.answer_source import rewrite_original_targets

    answer_id = view.get('answer_slots', {}).get(arguments['source_answer'])
    if pinned := products.get('baseline_views', {}).get(answer_id):
        require_resolved_reference(loop, pinned['answer_ref'], arguments=arguments)
    selection = frame._read_baseline(loop, arguments['source_answer'])
    _, _, baseline = selection
    material = view.get('rewrite_material', {})
    material_matches = material.get('answer_id') == baseline['answer_id'] and all(
        material.get(key) == arguments[key] for key in ('scope', 'audience'))
    if not material_matches:
        raise ContractError('answer_source_read_required', '改写正文须依据本次提供的准确原答材料和范围。')
    history = load_canonical_history(loop.session_id)
    roots = rewrite_original_targets(loop, history, baseline['source_requirement_ids'])
    state = loop.context.analysis_state
    root = next((r for r in state.answer_requirements if r.get('request_root')
                 and r.get('source_message_ref') == frame.request_id), None)
    if root is None:
        raise ContractError('request_origin', '改写前没有原规范请求。')
    frame.validate(loop)
    root.update(uses_data=True, source_answer_id=baseline['answer_id'],
        source_data_identities=deepcopy(baseline['data_identities']),
        context_sources=[{'requirement_id':r['id'], **{k:deepcopy(r.get(k,{})) for k in
            ('source_message_ref','business_scope','source_data_identities')}} for r in roots])
    style_id = register_rewrite_style(state, history, root, arguments['audience'], arguments['scope'])
    if state.answer_requirements != loop._terminal_origin_state['answer_requirements']:
        state.requirement_revision += 1
    loop.context.turn_requirement_ids = list(dict.fromkeys([root['id'], *(r['id'] for r in roots), style_id]))
    loop.context.requirement_revision = state.requirement_revision
    loop._terminal_rewrite_staged = True
    loop._prompt_cache_dirty = True
    return selection


def prepare_terminal_draft(loop, response):
    """Keep source/style transitions atomic with complete local admission."""
    from data_agent.utils.atomic_files import rollback_atomic_writes
    with loop._tool_lock:
        selection = _select_rewrite_source(loop, response)
        if selection:
            return None if selection is True else selection
        with terminal_state_transaction(loop):
            prepared = _prepare_terminal_draft(loop, response)
            if loop._terminal_rewrite_staged:
                _validate_terminal_origin(loop, response.request_frame)
                with rollback_atomic_writes():
                    loop.context.analysis_state.save()
            return prepared


@contextmanager
def terminal_state_transaction(loop):
    """Restore the original scope if terminal preparation or persistence fails."""
    state = loop.context.analysis_state
    before = deepcopy(state.__dict__)
    context_before = {key: deepcopy(getattr(loop.context, key)) for key in
                      ('turn_requirement_ids', 'requirement_revision')}
    last_index = loop._last_jsonl_idx
    views = {key: getattr(loop, key, None) for key in
             ('_publication_runtime', '_publication_service', '_accepted_answer')}
    loop._terminal_rewrite_staged = False
    loop._terminal_origin_state = before
    try:
        yield
    except BaseException:
        state.__dict__.clear()
        state.__dict__.update(before)
        for key, value in context_before.items():
            setattr(loop.context, key, value)
        loop._last_jsonl_idx = last_index
        for key, value in views.items():
            setattr(loop, key, value)
        loop._prompt_cache_dirty = True
        raise
    finally:
        loop._terminal_origin_state = None
        loop._terminal_rewrite_staged = False


def _terminal_submission(loop, response):
    import json

    calls = getattr(response, 'tool_calls', [])
    if not calls:
        raise ContractError('typed_terminal_required', '终稿须通过本次提供的 submit_answer 结构化通道提交，不能从散文提取JSON。')
    if len(calls) != 1 or calls[0].name not in {TERMINAL_CHANNEL, 'rewrite_answer'}:
        raise ContractError('typed_terminal_envelope', '终稿提交须独立，不能混入执行工具。')
    call, = calls
    offered = next((d for d in json.loads(response.request_frame.tools_json) if d['name'] == call.name), None)
    if offered is None or encode(offered) != encode(terminal_tool_definition(loop, rewrite=call.name == 'rewrite_answer')):
        raise ContractError('terminal_contract', '终稿通道没有在本次实际请求提供或合同已变化。')
    return call, offered


def _terminal_arguments(call):
    original = getattr(call, 'raw_arguments', None)
    raw = strict_loads(original if isinstance(original, str) else encode(call.arguments))
    if encode(raw) != encode(call.arguments):
        raise ContractError('typed_terminal_arguments', '解码参数与原始提交不一致。')
    return raw


def _select_rewrite_source(loop, response):
    from jsonschema import Draft7Validator
    from data_agent.agent.execution_authorization import authorize_rewrite, require_resolved_reference

    calls = getattr(response, 'tool_calls', [])
    if len(calls) != 1 or calls[0].name != 'rewrite_answer':
        return False
    call, offered = _terminal_submission(loop, response)
    arguments = _terminal_arguments(call)
    error = next(Draft7Validator(offered['parameters']).iter_errors(arguments), None)
    if error is not None:
        raise ContractError('typed_terminal_schema', '请选择本次原答、范围和受众。该工具不接收正文。', path=list(error.absolute_path))
    if 'source_answers' in arguments:
        import json
        from data_agent.agent.confirmation.models import SuspendedForConfirmation
        from data_agent.agent.publication.answer_source import build_rewrite_choice

        frame = response.request_frame
        root = _owned_request_context.current_request_root(loop.context.analysis_state, loop.messages)
        if not root or root.get('request_upload_sources') or root.get('execution_authorization'):
            raise ContractError('execution_rewrite_scope', '本次请求还有独立来源或已裁定的执行范围。')
        candidate = build_rewrite_choice(loop, frame, arguments,
                                         json.loads(frame.view_json), json.loads(frame.products_json))
        if root['id'] not in loop.context.turn_requirement_ids:
            loop.context.turn_requirement_ids.append(root['id'])
        suspended = confirmation_runtime.request_confirmation(loop, candidate)
        if not isinstance(suspended, SuspendedForConfirmation):
            raise ContractError('execution_reference_unresolved', '本次原答候选未形成有效选择卡。')
        return suspended
    selected = authorize_rewrite(loop, response.request_frame, arguments)
    if selected is None:
        raise ContractError('execution_rewrite_scope', '本次原答选择或当前许可不可核。')
    require_resolved_reference(loop, selected, arguments=arguments)
    loop._prompt_cache_dirty = True
    return True


def _validate_terminal_origin(loop, frame):
    original = getattr(loop, '_terminal_origin_state', None)
    if original is None or not getattr(loop, '_terminal_rewrite_staged', False):
        return frame.validate(loop)
    state = loop.context.analysis_state
    requirements, revision = state.answer_requirements, state.requirement_revision
    try:
        state.answer_requirements = original['answer_requirements']
        state.requirement_revision = original['requirement_revision']
        frame.validate(loop)
    finally:
        state.answer_requirements, state.requirement_revision = requirements, revision


def _prepare_terminal_draft(loop, response):
    """Admit one typed main response; original owners bind verified products.

    There is no free-text JSON fallback, tool execution, second ledger, or
    inference from prose. The host produces only the original renderer's draft.
    """
    import json
    from jsonschema import Draft7Validator
    from data_agent.agent.publication.snapshots import recheck_publication, snapshot_for_turn
    frame = response.request_frame
    frame.validate(loop)
    loop._publication_rule_context = json.loads(frame.rules_json)
    call, offered = _terminal_submission(loop, response)
    # Preserve the actual transport JSON until strict duplicate/Unicode parsing.
    original = getattr(call, 'raw_arguments', None)
    terminal_recovery_checkpoint(loop)
    repair = getattr(loop, '_terminal_repair', None)
    channel = call.name
    repair_failure = None
    if repair is not None and any(getattr(frame, key) != value for key, value in repair['frame'].items()):
        raise ContractError('stale_terminal_repair', '修复期间原来源、范围、产品或合同身份发生变化。')
    try:
        raw = _terminal_arguments(call)
        if repair is not None:
            bad = next(Draft7Validator(offered['parameters']).iter_errors(raw), None)
            if bad is not None:
                raise ContractError('typed_terminal_schema', '修复参数不符合本次合同。', path=list(bad.absolute_path))
            raw, channel = _assemble_part_repair(repair, raw)
    except ContractError as exc:
        if repair is None:
            raise
        # The one allowance was already consumed. Invalid replacement never
        # mutates accepted parts or starts another request; retain the original
        # draft with its actual local gaps and archive this failed proposal.
        raw, channel = deepcopy(repair['arguments']), repair['channel']
        repair_failure = {'code': exc.code, 'reason': str(exc), 'path': exc.path}
    parameters = terminal_tool_definition()['parameters']
    errors = list(Draft7Validator(parameters).iter_errors(raw))
    if repair is None and 'replacements' in raw:
        # An unsolicited replacement is still illegal. Diagnose its existing
        # structure in the first feedback, without admitting it or creating an
        # extra allowance. The actual return contract remains the offered one.
        schema = {'type':'object','properties':{'replacements':_replacement_schema(
            parameters['properties']['content']['items'])}}
        errors.extend(Draft7Validator(schema).iter_errors(raw))
    local_errors = {}
    local_diagnostics = []
    envelope_diagnostics = []
    for error in errors:
        path = list(error.absolute_path)
        paths = [path]
        if error.validator == 'additionalProperties' and isinstance(error.instance, dict):
            paths = [path + [key] for key in error.instance if key not in error.schema.get('properties', {})]
        elif error.validator == 'required' and isinstance(error.instance, dict):
            paths = [path + [key] for key in error.validator_value if key not in error.instance]
        if len(path) >= 2 and path[0] == 'content' and isinstance(path[1], int):
            # jsonschema.message embeds repr(instance), including arbitrary
            # model text and tool tracebacks. Keep originals in submitted_part,
            # not in the bounded, actionable diagnostic channel.
            expected = ('，需要'+str(error.validator_value) if error.validator == 'type' else '')
            local_errors.setdefault(path[1], ContractError('typed_terminal_schema',
                '终稿字段不符合'+str(error.validator)+'结构合同'+expected+'。', path=path))
            local_diagnostics.extend({'code': 'typed_terminal_schema',
                'reason': '终稿字段不符合'+str(error.validator)+'结构合同'+expected+'。',
                'path': actual_path, 'part_id': f'content:{path[1]}'} for actual_path in paths)
        else:
            envelope_diagnostics.extend({'code':'typed_terminal_schema',
                'reason':'终稿字段不符合'+str(error.validator)+'结构合同。', 'path':actual_path}
                for actual_path in paths)
    if envelope_diagnostics:
        exc = ContractError('typed_terminal_schema', '终稿参数不符合本次提供的结构合同。',
                            path=envelope_diagnostics[0]['path'])
        exc.feedback = {'errors': envelope_diagnostics + local_diagnostics,
            'return_contract': offered['parameters'],
            'instruction': '按本次完整合同重交；外壳与局部部件共用原一次额度。'}
        raise exc
    view = json.loads(frame.view_json)
    visible = frame.visible_refs()
    selected = set()
    rewrite_products = None
    baseline = None
    slots = view.get('product_slots', {})
    from data_agent.agent.publication.answer_references import compile_runs, resolve_run_slots, compile_literal_references, expand_reference_tables
    frozen_products = json.loads(frame.products_json)
    offered = frozen_products.get('terminal_references', {})
    offered_slots = {slot: offered[slot]['ref'] for slot in expand_reference_tables(view)}
    reference_catalog = {row['ref']: row['operand'] for slot, row in offered.items()
                         if slot in offered_slots}
    inline_content = {}
    for index,item in enumerate(raw['content']):
        if index in local_errors:
            continue
        try:
            if 'product' in item and item['product'] not in slots:
                raise ContractError('request_product_slot', '展示产品未在本次实际请求提供。', path=['product'])
            compiled = None
            if 'runs' in item:
                compiled = compile_runs([resolve_run_slots(run, offered_slots) for run in item['runs']],
                                        reference_catalog)
                if len(compiled['text']) > 12000:
                    raise ContractError('typed_terminal_schema', '引用渲染后的正文超过原长度上限。')
            elif item.get('literal_references'):
                compiled = compile_literal_references(item['text'],
                    [{**row, 'value': resolve_run_slots(row['value'], offered_slots)}
                     for row in item['literal_references']], reference_catalog)
            if 'text_units' in item:
                from data_agent.agent.publication.contracts import text_unit_spans
                from data_agent.agent.publication.answer_references import slice_host_bindings
                value = compiled['text'] if compiled is not None else item['text']
                for span in text_unit_spans(value, item['text_units']):
                    if compiled is not None:
                        slice_host_bindings(value, compiled['host_bindings'], span['start'], span['end'])
            if compiled is not None:
                inline_content[index] = compiled
        except ContractError as exc:
            local_errors[index] = exc
            local_diagnostics.append({'code': exc.code, 'reason': str(exc),
                'path': ['content', index] + exc.path, 'part_id': f'content:{index}'})
    rewrite = view.get('rewrite_material')
    if not rewrite:
        from data_agent.agent.execution_authorization import verified_rewrite_selection
        root = _owned_request_context.current_request_root(loop.context.analysis_state, loop.messages)
        if root and verified_rewrite_selection(loop, root):
            raise ContractError('stale_answer_baseline', '本轮所选原答的准确材料不可核。')
    if rewrite:
        matches = [slot for slot, aid in view['answer_slots'].items() if aid == rewrite['answer_id']]
        if len(matches) != 1:
            raise ContractError('stale_answer_baseline', '本轮改写材料缺少唯一准确原答。')
        if raw.get('products') or any('product' in item for item in raw['content']):
            raise ContractError('typed_terminal_schema', '改写沿用已核原产品，请提交正文。')
        answer_slot, = matches
        rewrite_scope = {'source_answer': answer_slot, 'scope': rewrite['scope'], 'audience': rewrite['audience']}
        rewrite_source = _stage_rewrite(loop, frame, rewrite_scope, view, frozen_products)
        _, _, baseline = rewrite_source
        selected = {(p['kind'],p['ref']) for p in baseline['published_products']}
    else:
        rewrite_source = None
        selections = list(raw.get('products', []))
        selections.extend(item['product'] for index,item in enumerate(raw['content'])
                          if index not in local_errors and 'product' in item)
        for slot in selections:
            if slot not in slots:
                raise ContractError('request_product_slot', '展示产品未在本次实际请求提供。', path=['products',slot])
            row = slots[slot]
            selected.add((row['kind'],row['ref']))
            selected.update((row['kind'], ref) for ref in row.get('members', ()))
    introduced = rewrite_source is not None
    source_views = frozen_products.get('read_sources', ())
    if any(list(view.get('answer_slots', {}).values()).count(row['answer_id']) != 1 for row in source_views):
        raise ContractError('stale_answer_source', '来源已不属于本次准确原答目录。')
    read = getattr(loop, '_publication_runtime', None)
    previous = json.loads(frame.bindings_json)
    fresh_snapshot = None
    if (not introduced and read and read.history.sha256 == frame.history_digest
            and read.snapshot.as_dict()['requirements'] == previous
            and read.read_sources == list(source_views)):
        try:
            fresh_snapshot = recheck_publication(loop, read, read.history)
        except (ValueError, OSError, KeyError, TypeError):
            # The fresh failure path keeps the original per-product diagnostics.
            pass
    if fresh_snapshot is None:
        metadata = selected_baseline_metadata(loop, frame, baseline, rewrite_source[0]) if introduced else nullcontext()
        with metadata as selection_data:
            fresh_snapshot = snapshot_for_turn(loop, _save=not introduced, verify_read_sources=source_views,
                                               previous_read=read, rewrite_source=rewrite_source,
                                               metadata_selection=selection_data)
    if introduced:
        rewrite_products = loop._publication_runtime.rewrite_products
        if rewrite_products is None:
            raise ContractError('stale_answer_baseline', '本次改写没有可核的精确原产品。')
        for kind, rows in rewrite_products.items():
            visible[kind].extend(rows)
    snapshot = fresh_snapshot.as_dict()
    requirements = [r for r in snapshot['requirements'] if not r['withdrawn'] and not r.get('answer_constraint')]
    # Registration may introduce the first direct answer's goals. Otherwise a
    # product becoming stale/ambiguous during this request cannot be substituted.
    if not introduced and previous != snapshot['requirements']:
        raise ContractError('stale_terminal_products', '当前原需求的产品绑定与实际请求视图不一致。')
    from data_agent.agent.publication.deliveries import formal_product_owners
    from data_agent.agent.publication.products import _product_maps
    available = _product_maps(snapshot['claims'], snapshot['artifacts'], snapshot['effects'])
    admissions = loop._publication_runtime.admissions
    selections = {key: {rid for rid, roles in admissions.get(key, {}).items()
                        if {'candidate', 'selected'} <= roles} for key in selected}
    if any(not owners for owners in selections.values()):
        raise ContractError('request_product_owner', '展示产品不属于本次原请求的有效来源与业务。')
    # Section membership is verified against this same admitted composition.
    selected_owners = {key: [rid for rid in owners if 'declared' in admissions[key][rid]]
                       for key, owners in selections.items()}
    owners = formal_product_owners(admissions, selected=selected_owners)
    verified = set()
    def require_product(kind, ref):
        if (kind, ref) in verified:
            return
        if ref not in visible.get(kind, []):
            raise ContractError('request_product_view', '宿主必答产品与实际请求视图不一致。', path=[kind, ref])
        expected = (rewrite_products[kind][ref] if rewrite_products is not None and ref in rewrite_products[kind]
                    else frozen_products.get(kind, {}).get(ref))
        if ref not in available[kind] or expected != available[kind][ref]:
            from data_agent.agent.publication.accepted_answers import _archive_product_failure
            exc = ContractError('stale_terminal_product', '产品原件、版本、范围或证明在请求期间变化。')
            _archive_product_failure(loop, frame, loop._publication_runtime.snapshot, encode(raw), exc, kind, ref,
                expected, available[kind].get(ref), selection={'answer_id': baseline['answer_id'],
                    'manifest': frozen_products.get('baseline_views', {}).get(baseline['answer_id'])} if baseline else None,
                stage='terminal_product')
            raise exc
        verified.add((kind, ref))
    sections = []
    by_id = {req['id']: req for req in requirements}
    for (kind, ref), rids in owners.items():
        retained = [rid for rid in rids if rid in selections.get((kind, ref), ())
                    or ref not in prior_delivery_products(by_id[rid]).get(kind, ())]
        if retained:
            require_product(kind, ref)
            sections.append({'requirement_ids': retained, 'parts': [{'kind': kind, 'ref': ref}]})
    owner = answer_owner(requirements, frame.request_id)
    offered_owner = answer_owner(previous, frame.request_id)
    offered_context = {'text':offered_owner['source_request'],
                       'claim_refs':[ref for ref in offered_owner.get('context_claim_ids',offered_owner['claim_ids'])
                                     if ref in frame.visible_refs()['claim']]}
    actual_context = {'text': _owned_request_context.answer_request_text(view), 'claim_refs': view['answer_request']['claim_refs']}
    if actual_context != offered_context:
        raise ContractError('request_context_view', '实际投递的原请求回答范围与宿主冻结绑定不一致。')
    supported = ([] if view.get('model_view_issue') else [ref for ref in
        owner.get('context_claim_ids', owner['claim_ids']) if ref in visible['claim']])
    for ref in supported:
        require_product('claim', ref)
    ids = [owner['id']]
    if baseline is not None:
        # Only this admitted rewrite payload belongs to its exact new style
        # owner. Unrelated text in this turn does not acquire that association.
        for requirement in requirements:
            style = requirement.get('answer_style', {})
            if (requirement.get('source_turn') == frame.request_id
                    and style.get('source_answer_id') == baseline['answer_id']
                    and style.get('scope') == rewrite_scope['scope']
                    and style.get('style') == rewrite_scope['audience']):
                ids.extend([requirement['id']] + style['source_requirement_ids'])
        ids = list(dict.fromkeys(ids))
    from data_agent.agent.publication.live_review import analyze_literals, literal_identity, quantity_binding_context, unmeasured_knowledge_candidate
    numeric_context = None
    issues = []
    preceding, following = [], []
    literal_evidence = {}
    for index, item in enumerate(raw['content']):
        try:
            if index in local_errors:
                raise local_errors[index]
            if 'product' in item:
                continue  # Already selected; the original product block owns rendering.
            compiled = inline_content.get(index)
            rendered_text = compiled['text'] if compiled else item['text']
            if compiled and not set(compiled['claim_refs']).issubset(supported):
                raise ContractError('unbound_text_claim', '行内引用不属于当前原问的已核证据。')
            refs = list(dict.fromkeys([ref for ref in supported if ('claim', ref) in owners]
                                      + (compiled['claim_refs'] if compiled else [])))
            if numeric_context is None:
                numeric_context = quantity_binding_context(snapshot, requirements=requirements,
                    rule_context=loop._publication_rule_context)
            numeric_part={'part_id':f'content:{index}', 'kind':'text', 'purpose':item['purpose'],'text':rendered_text,
                 'requirement_ids':ids, 'claim_refs':refs,
                 'host_bindings':compiled['host_bindings'] if compiled else []}
            evidence = analyze_literals(numeric_context, numeric_part)
            pending = evidence[2]
            if pending and not unmeasured_knowledge_candidate(numeric_context,numeric_part):
                raise ContractError('unbound_text_quantity',
                    '数量须使用本次真实引用或既有规则/示例/程序算术合同；宿主不能猜绑：'+
                    encode([atom['literal'] for atom in pending]), path=['content',index,'text'])
            literal_evidence[literal_identity(numeric_part)] = evidence
        except ContractError as exc:
            # No guessed binding or reference repair. The original publisher
            # owns partial delivery, rejected parts and unmet obligations.
            issue = {'code': exc.code, 'reason': str(exc), 'path': exc.path,
                     'part_id': f'content:{index}', 'requirement_ids': ids,
                     'submitted_part': deepcopy(item)}
            issues.append(issue)
            continue
        target = preceding if item.get('position') == 'before_products' else following
        target.append({'requirement_ids': ids, 'parts': [{'kind': 'text',
            'purpose': item['purpose'], 'text': rendered_text, 'claim_refs': refs,
            'host_bindings':numeric_part['host_bindings'],
            **({'text_units':deepcopy(item['text_units'])} if 'text_units' in item else {})}]})
    sections = preceding + sections + following
    if sum(len(p.get('text_units',[None])) for sec in sections for p in sec['parts'])>256:
        raise ContractError('parts_size','展开原文单元后仍须遵守原256节点上限。')
    from data_agent.agent.publication.contracts import PreparedDraft
    diagnostics = local_diagnostics + [issue for issue in issues
        if issue['part_id'] not in {row['part_id'] for row in local_diagnostics}]
    prepared = PreparedDraft(encode({'schema': SCHEMA, 'sections': sections, 'issues': issues,
        'submission_trace': {'raw_arguments': original if isinstance(original,str) else encode(call.arguments),
                             **({'initial_raw_arguments': repair['raw_arguments'],
                                 'initial_issues': repair['issues'], 'recovery_failure': repair_failure}
                                if repair is not None else {}),
                             'execution_progress': response.text}}),
                         fresh_snapshot.digest, snapshot=fresh_snapshot, product_admissions=admissions,
                         product_owners=owners,
                         literal_evidence=encode({'rules':loop._publication_rule_context, 'parts':literal_evidence}))
    _request_part_repair(loop, frame, raw, channel, original, diagnostics, prepared=prepared)
    return prepared



import json
from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.publication.contracts import ContractError

def qualify_read(loop, frame, arguments, *, fresh=False):
    """Explicit source selection before any source operand is offered."""
    frame.validate_admission(loop)
    from data_agent.tools.registry import registry
    from data_agent.agent.execution_authorization import require_tool_permission
    frame.require_offered_tool(loop, registry, 'read_file')
    require_tool_permission(loop, 'read_file', arguments)
    slots = json.loads(frame.view_json).get('answer_slots', {})
    answer_id = slots.get(arguments.get('source_answer'))
    if answer_id is None:
        raise ContractError('answer_baseline', '来源读取须选择本次提供的准确原答槽。',
                            path=['source_answer'], fault_scope='call', recoverability='correct_proposal')
    pinned = json.loads(frame.products_json)['baseline_views'][answer_id]['answer_ref']
    if (pinned['path'] != arguments['path'] or pinned['sha256'].removeprefix('sha256:') !=
            arguments['expected_sha256'].removeprefix('sha256:') or arguments.get('scope', 'turn') not in {'turn', 'session'}):
        raise ContractError('answer_source_identity', '原答路径、SHA或范围与本次明确选择不一致。')
    if fresh:
        # One full private freshness qualification in this invocation's native
        # admission. Other guard/reader checks repeat identity and permission;
        # no successful proof is cached across calls or requests.
        frame.answer_baseline(loop, arguments['source_answer'], with_products=True,native_read=True)
