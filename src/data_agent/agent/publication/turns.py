"""Main-response admission into the existing requirement/plan transaction.

These are local request views and an adapter to the original plan owner, not
another planner, state machine or completion store.
"""
from copy import deepcopy
from dataclasses import dataclass
from contextlib import contextmanager
from contextvars import ContextVar

from .contracts import ContractError, SCHEMA, encode, strict_loads

_owner = ContextVar("main_response_owner", default=None)
TERMINAL_CHANNEL = 'submit_answer'


def terminal_tool_definition(loop=None, *, rewrite=False):
    """The actual terminal business contract, independent of plan stages."""
    string = {'type':'string','minLength':1,'maxLength':12000}
    properties = {'content': {'type':'array','maxItems':256,'items': {
        'type':'object','additionalProperties':False,'required':['purpose','text'],
        'properties':{'purpose':{'enum':['knowledge','interpretation','limitation','conditional_action']},
                      'text':string,
                      'position':{'enum':['before_products','after_products'],
                                  'description':'正文在本次已核产品块之前或之后；只控制排版。'}}}}}
    required=['content']
    if not rewrite:
        properties['products'] = {'type':'array','uniqueItems':True,'maxItems':2048,
            'items':{'type':'string','pattern':r'^product_[0-9]+$'},
            'description':'选择本次product_slots中的正文产品；只控制展示，不改变原请求或必要效果。'}
    if rewrite:
        properties.update(source_answer={'type':'string','pattern':r'^answer_[0-9]+$'}, audience={'enum':['business','analyst','manager','plain','technical']},
                          scope={'enum':['turn','session']})
        required += ['source_answer','audience','scope']
    return {'name':'rewrite_answer' if rewrite else TERMINAL_CHANNEL,
            'description':('同源改写明确提供的原接受答案，保留事实、范围与限制。' if rewrite else '提交实质终稿；已核事实由宿主绑定。') + '终稿独立提交，开放内容沿原一次审核。',
            'parameters':{'type':'object','additionalProperties':False,'required':required,'properties':properties}}


def terminal_tool_definitions(loop=None):
    return [terminal_tool_definition(loop), terminal_tool_definition(loop,rewrite=True)]


def is_terminal_response(response):
    return not response.tool_calls or any(c.name in {TERMINAL_CHANNEL,'rewrite_answer'} for c in response.tool_calls)


def answer_owner(requirements, request_id):
    """The current canonical request owns prose; execution children own products."""
    owners = [r for r in requirements if r.get('request_root') and not r['withdrawn']
              and r.get('source_turn') == request_id]
    if len(owners) != 1:
        raise ContractError('answer_owner', '当前原请求没有唯一有效的宿主回答归属。')
    return owners[0]


def request_source_view(loop, history=None):
    """Lossless positional references, never semantic segmentation or a ledger.

    The whole message and punctuation/line delimited spans are offered together.
    Identical text at distinct positions has distinct references. Only the host
    resolves them back to canonical offsets; the model never copies text/hash.
    """
    import re
    from data_agent.session.history import load_canonical_history
    from .contracts import digest
    history = history or load_canonical_history(loop.session_id)
    request = next((m for m in reversed(history.messages)
                    if m.get('role') == 'user' and m.get('request_id')), {})
    original = request.get('content', '')
    # A message's identity survives tool corrections. Freshness belongs to the
    # response frame, independently of this immutable message/position identity.
    owner = [loop.session_id, request.get('request_id', ''), digest(original)]
    def ref(start, end):
        return 'src_' + digest(encode([owner, start, end])).removeprefix('sha256:')[:24]
    ranges = {(0, len(original))} if original else set()
    for pattern in (r'[^\r\n]+', r'[^。！？!?；;\r\n]+[。！？!?；;]*', r'[^，,。！？!?；;\r\n]+[，,。！？!?；;]*'):
        for match in re.finditer(pattern, original):
            start, end = match.span()
            # Whitespace is not an inferred obligation. Its original offsets
            # remain available through the whole-message and line references.
            while start < end and original[start].isspace(): start += 1
            while end > start and original[end - 1].isspace(): end -= 1
            if start < end: ranges.add((start, end))
    return {'request_id': request.get('request_id', ''), 'history_digest': history.sha256,
            'text': original, 'message_ref': ref(0, len(original)), 'spans': [
                {'ref': ref(start, end), 'start': start, 'end': end, 'text': original[start:end]}
                for start, end in sorted(ranges)]}


def prior_request_slots(loop):
    """Offer exact prior continuation messages, without semantic segmentation."""
    from data_agent.session.history import load_canonical_history
    from .requirements import _source
    history=load_canonical_history(loop.session_id)
    current=next((m['request_id'] for m in reversed(history.messages) if m.get('role')=='user' and m.get('request_id')),None)
    roots={r['id']:r for r in loop.context.analysis_state.answer_requirements if r.get('request_root')}
    rows=[]
    for req in roots.values():
        business=req.get('business_requirement_id')
        if (req.get('lifecycle_status')!='active' or not business or business==req['id']
                or req.get('source_message_ref')==current or business not in roots
                or roots[business].get('lifecycle_status')!='active' or req.get('source_answer_id')):
            continue
        original=_source(history,req['source_message_ref'])
        if original[req['source_start']:req['source_end']]!=req['original_text']:
            raise ContractError('request_origin','原追问身份与规范原文不一致。')
        rows.append({'id':req['id'],'business_id':business,'source_message_ref':req['source_message_ref'],
            'source_start':req['source_start'],'source_end':req['source_end'],'text':req['original_text']})
    return {'request_'+str(i):row for i,row in enumerate(rows)}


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

    @classmethod
    def capture(cls, loop, *, tools=None):
        from data_agent.session.history import load_canonical_history
        history = load_canonical_history(loop.session_id)
        request = next((m for m in reversed(history.messages) if m.get("request_id") and m.get("role") == "user"), {})
        view = getattr(loop, "_publication_request_view", {})
        sources = loop.context.workspace._publication_source_identities()
        source = request_source_view(loop, history)
        if tools is not None and source != getattr(loop, '_publication_request_source', None):
            raise ContractError('request_source_view', '实际请求原文视图与规范历史不一致。')
        goals = [r for r in loop.context.analysis_state.answer_requirements if r.get('lifecycle_status') == 'active']
        return cls(loop.session_id, loop._publication_turn_id, request.get("request_id", ""),
                   history.sha256, loop.context.analysis_state.requirement_revision,
                   encode(sources), encode(view), encode(tools or []), encode(loop._current_method_binding()),
                   encode(source), encode(goals), encode(getattr(loop, '_publication_terminal_products', {})),
                   encode(getattr(loop, '_publication_terminal_requirements', [])),
                   encode(loop.context.analysis_state.analysis_plan or {}))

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

    def visible_refs(self):
        import json
        view = json.loads(self.view_json)
        visible = {kind: [p['id'] if isinstance(p, dict) else p[0] for p in view.get(key, [])]
                   for kind, key in (('claim', 'claims'), ('artifact', 'artifacts'), ('effect', 'effects'))}
        visible['claim'].extend(p['id'] for p in view.get('reusable_products', []))
        visible['artifact'].extend(p['id'] for p in view.get('reusable_artifacts', []))
        visible['effect'].extend(p['id'] for p in view.get('reusable_effects', []))
        if view.get('model_view_issue'):
            for row in view.get('product_slots',{}).values():
                visible[row['kind']].append(row['ref'])
        return visible

    def answer_baseline(self, loop, answer_slot):
        import json
        from .runtime import answer_baselines
        offered = json.loads(self.view_json).get('reusable_answers', [])
        if len({b['answer_id'] for b in offered}) != len(offered):
            raise ContractError('answer_baseline','实际提供的原接受答案身份重复。')
        candidates = [b for i,b in enumerate(offered) if 'answer_'+str(i) == answer_slot]
        if len(candidates) != 1:
            raise ContractError('answer_baseline', '改写须选择本次提供的精确原接受答案。',
                path=['source_answer'], fault_scope='call', recoverability='correct_proposal')
        baseline = candidates[0]
        sources = loop.context.workspace._publication_source_identities()
        if any(sources.get(n) != identity for n, identity in baseline['data_identities'].items()):
            raise ContractError('stale_answer_baseline', '原接受答案的来源版本已变化。')
        if baseline not in answer_baselines(loop):
            raise ContractError('stale_answer_baseline', '实际提供的原接受答案已变化或来源不再有效。')
        return baseline

    def prior_request(self,loop,slot,*,business_id):
        import json
        self.validate_admission(loop)
        offered=json.loads(self.view_json).get('request_slots',{})
        row=offered.get(slot) if isinstance(slot,str) else None
        if row is None or row.get('business_id')!=business_id:
            raise ContractError('request_scope_ref','撤回须选择本次实际提供的同业务原追问。',
                path=['scope','source_request'],fault_scope='call',recoverability='correct_proposal')
        current=prior_request_slots(loop)
        if row not in current.values():
            raise ContractError('stale_request_scope','原追问已变化、撤回或不再属于当前业务。')
        return deepcopy(row)

    def require_offered_tool(self, loop, registry, name):
        """Admit against this actual request, without activating any tool group.

        Registry execution retains argument validation, hooks and permissions.
        Equal current and offered contracts make that its one schema authority.
        """
        import json
        self._validate_owner(loop)
        offered = next((t for t in json.loads(self.tools_json) if t["name"] == name), None)
        if offered is None:
            raise ContractError("tool_not_offered", "该工具未在本次实际请求中提供；不能执行或自动扩组。")
        current = registry.get(name)
        current_view = next((t for t in loop._tools_for_current_round() if t['name'] == name), None)
        if current is None or encode(current_view) != encode(offered):
            raise ContractError('tool_contract_changed', '本次提供的工具合同已变化。')
        return {}

    def _validate_owner(self, loop):
        if (getattr(loop, "_active_request_frame", None) is not self
                or self.session_id != loop.session_id or self.turn_id != loop._publication_turn_id
                or loop._interrupt_event.is_set()):
            raise ContractError("request_frame", "响应不属于当前有效请求，不能接受取消、晚到或跨会话结果。")

    def validate(self, loop):
        from data_agent.session.history import load_canonical_history
        self._validate_owner(loop)
        if (loop.context.analysis_state.requirement_revision != self.requirement_revision
                or load_canonical_history(loop.session_id).sha256 != self.history_digest):
            raise ContractError("stale_request_frame", "请求期间原消息或需求发生未声明变化。")
        import json
        current = loop.context.workspace._publication_source_identities()
        if current != json.loads(self.sources_json):
            raise ContractError("stale_request_source", "请求期间来源版本发生变化。")
        goals = [r for r in loop.context.analysis_state.answer_requirements if r.get('lifecycle_status') == 'active']
        if encode(goals) != self.goals_json:
            raise ContractError('stale_request_goal', '请求期间原目标或范围发生未声明变化。')
        if encode(loop.context.analysis_state.analysis_plan or {}) != self.plan_state_json:
            raise ContractError('stale_request_plan', '请求期间原计划或方法参数发生未声明变化。')

    def validate_admission(self, loop):
        """Recognize only this response's committed domain writes, never rebind it."""
        self._validate_owner(loop)
        state = loop.context.analysis_state
        expected = getattr(loop, '_native_admission_state', None)
        actual = (state.requirement_revision, encode(state.analysis_plan or {}),
                  encode([r for r in state.answer_requirements if r.get('lifecycle_status') == 'active']))
        origin = (self.requirement_revision, self.plan_state_json, self.goals_json)
        committed = expected[1] if expected and expected[0] is self else origin + (self.sources_json,)
        if actual != committed[:3]:
            raise ContractError('stale_admission', '需求或计划发生本响应以外的变化。')
        if encode(loop.context.workspace._publication_source_identities()) != committed[3]:
            raise ContractError('stale_request_source', '当前来源版本与原响应快照不一致。')

    def admitted_sources(self, loop):
        expected = getattr(loop, '_native_admission_state', None)
        return expected[1][3] if expected and expected[0] is self else self.sources_json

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
        from .native import resolve_operation_effect, INPUT_OPERATIONS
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


def ensure_request_root(loop):
    """Retain the original request before any selected child or model call."""
    from data_agent.session.history import load_canonical_history
    from .requirements import ORIGIN
    from .contracts import digest
    history = load_canonical_history(loop.session_id)
    message = next((m for m in reversed(history.messages) if m.get('role') == 'user' and m.get('request_id')), None)
    if message is None:
        raise ContractError('request_origin', '没有可核原请求。')
    state = loop.context.analysis_state
    rid = 'rq_' + digest(encode([loop.session_id, message['request_id'], 'request'])).removeprefix('sha256:')[:20]
    existing = next((r for r in state.answer_requirements if r['id'] == rid), None)
    if existing is None:
        uploads = getattr(loop, '_current_uploads', {})
        data_context = bool(uploads.get('uploads')) and uploads.get('request_id') in {None, message['request_id']}
        existing = dict(id=rid, original_text=message['content'], semantic_kind='request',
            lifecycle_status='active', origin=ORIGIN, business_scope={}, request_root=True,
            uses_data=data_context,
            source_message_ref=message['request_id'], source_start=0, source_end=len(message['content']),
            source_history_revision=history.revision, source_history_digest=history.sha256)
        if state.active_business_requirement_id:
            existing['prior_business_requirement_id']=state.active_business_requirement_id
        state.answer_requirements.append(existing)
        state.requirement_revision += 1
        state.save()
    elif existing['original_text'] != message['content'] or existing['lifecycle_status'] != 'active':
        raise ContractError('request_origin', '原请求已变化或撤回。')
    loop.context.turn_requirement_ids = list(dict.fromkeys([rid] + list(loop.context.turn_requirement_ids)))
    loop.context.requirement_revision = state.requirement_revision
    return existing


def current_request_root(state, messages):
    """Pure canonical ownership, also used by cold session projections."""
    message = next((m for m in reversed(messages)
                    if m.get('role') == 'user' and m.get('request_id')), None)
    if message is None:
        return None
    roots = [r for r in state.answer_requirements if r.get('request_root')
             and r.get('source_message_ref') == message['request_id'] and r.get('lifecycle_status') == 'active']
    if (len(roots) != 1 or roots[0].get('original_text') != message.get('content')
            or roots[0].get('source_start') != 0 or roots[0].get('source_end') != len(message.get('content', ''))):
        return None
    return roots[0]


def current_business_owner(loop):
    """The selected business of this canonical request, independent of intent tags."""
    state = loop.context.analysis_state
    root = current_request_root(state, loop.messages)
    if root is None:return None
    from .requirements import selected_business_owners
    return next(iter(selected_business_owners(state, [root['id']]).values()), None)


def admit_native_call(loop, frame, call, tool, arguments):
    """Bind execution products to the original request, without creating goals."""
    from data_agent.agent.intent import TurnIntent
    from data_agent.session.task_manager import task_manager
    from data_agent.tools.analysis_flow import commit_analysis_plan
    from data_agent.agent.analysis_plan_contracts import normalize_delivery
    from .contracts import digest
    from .native import direct_operation
    from .deliveries import is_catalog_scope, is_file_scope
    errors = tool.argument_errors(arguments)
    if errors:
        raise ContractError('invalid_tool_arguments', encode(errors), path=errors[0]['path'], fault_scope='call', recoverability='correct_proposal')
    if tool.name in {'record_evidence_record','propose_hypotheses'} and current_business_owner(loop) is None:
        raise ContractError('business_binding_required', '注解或候选须属于本次已明确选择的真实业务；不能从工具错误创建业务。',
                            fault_scope='call', recoverability='correct_proposal')
    if tool.declare is None:
        return False
    declarations = tool.declare(loop.context, arguments)
    from data_agent.agent.execution_scope import EXPLORATION_TOOLS
    empty_exploration = not declarations and tool.name in EXPLORATION_TOOLS
    if not declarations and not empty_exploration:
        return False
    root = ensure_request_root(loop)
    state = loop.context.analysis_state
    before = deepcopy(state.__dict__)
    previous_ids = list(loop.context.turn_requirement_ids)
    previous_intent = loop.context.turn_intent
    domain_only = direct_operation(tool.name, arguments)
    metadata_only = domain_only or all(d['kind'] == 'table' and (is_catalog_scope(d['scope']) or is_file_scope(d['scope'])) for d in declarations)
    # Empty bounded exploration binds this invocation, never a prior step.
    # It declares no formal delivery and retains the original read/field guard.
    exploration = empty_exploration or (not metadata_only and not root.get('business_requirement_id') and tool.name in EXPLORATION_TOOLS)
    if not metadata_only and not root.get('business_requirement_id') and not exploration:
        raise ContractError('business_binding_required','正式计算前须在原业务事务明确新建、继续或换源关系。',recoverability='correct_proposal')
    metadata_only = metadata_only or exploration
    if metadata_only:
        # Declare the original request's desired transition before dispatch.
        # A failed mutation retains this pending requirement, never a fake effect.
        try:
            with task_manager.plan_transaction():
                if tool.name in {'start_analysis','continue_analysis','withdraw_current_analysis','replace_current_analysis_source'}:
                    from data_agent.tools.analysis_flow import _business_owner
                    from .native import operation_spec
                    with bind_turn_owner(loop,frame):
                        owner = root if tool.name=='start_analysis' else _business_owner(
                            data=arguments.get('data') if tool.name=='replace_current_analysis_source' else None,
                            task_id=arguments.get('task_id'))[2]
                    if tool.name=='withdraw_current_analysis':
                        from data_agent.tools.analysis_flow import _withdrawal
                        _withdrawal(loop,frame,owner,arguments.get('scope'))
                    spec=operation_spec(tool.name,arguments)
                    root['business_request']={**deepcopy(spec),'owner_id':owner['id'],'source_message_ref':frame.request_id}
                outputs = [normalize_delivery(dict(d, requirement_id=root['id'], label=tool.name + ':' + str(i))) for i, d in enumerate(declarations)]
                root['uses_data'] = True
                state.requirement_revision += 1
                loop.context.requirement_revision = state.requirement_revision
                loop.context.turn_intent = TurnIntent('directed_analysis', 'clear', 'data_loaded', 'execute', 'guide_analysis')
                frame._validate_owner(loop)
                state.save()
        except Exception:
            state.__dict__.clear();state.__dict__.update(before)
            loop.context.turn_requirement_ids=previous_ids
            loop.context.turn_intent=previous_intent
            loop.context.requirement_revision=state.requirement_revision
            raise
        binding = {'requirement_ids': [root['id']], 'required_delivery_ids': [d['id'] for d in outputs],
                   'execution_deliveries': outputs, 'method': tool.name, 'method_parameters': deepcopy(arguments)}
        if domain_only: binding['input_data_identities'] = {}
        if exploration: binding['exploration_only'] = True
        loop._native_admission_state = (frame, (state.requirement_revision, encode(state.analysis_plan or {}),
            encode([r for r in state.answer_requirements if r.get('lifecycle_status') == 'active']),
            frame.admitted_sources(loop)), binding)
        loop._prompt_cache_dirty = True
        return binding
    step_id = 'step_' + digest(encode([loop.session_id, frame.request_id, call.id])).removeprefix('sha256:')[:20]
    plan = deepcopy(state.analysis_plan or {})
    if any(s['step_id'] == step_id for s in plan.get('method_plan', [])):
        raise ContractError('duplicate_admission', '同一调用不能再次登记或执行。')
    sources = {name for d in declarations for name in d['scope'].get('datasets', [])}
    business_id = root.get('business_requirement_id')
    if business_id and tool.name != 'replace_current_analysis_source' and any(
            r.get('lifecycle_status') == 'active' and r.get('business_requirement_id') == business_id
            and sources.intersection(r.get('source_binding', {}).get('stale_source_dependencies', {}).get('datasets', []))
            for r in state.answer_requirements):
        raise ContractError('source_replacement_pending', '当前分析的旧派生对象依赖已替换来源；须基于新源重建并明确换绑。', recoverability='correct_proposal')
    identities = {name: loop.context.workspace._publication_data_identity(name) for name in sources}
    if any(not identity for identity in identities.values()):
        raise ContractError('source_missing', '实际来源版本不可核。', fault_scope='call', recoverability='correct_proposal')
    deliveries = [normalize_delivery(dict(d, requirement_id=root.get('business_requirement_id', root['id']), label=tool.name + ':' + str(i)))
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
    for original in plan.get('method_plan', []):
        if original['step_id'] in completed and original['step_id'] not in needed:
            continue  # Immutable plan artifacts/receipts retain completed products.
        if original.get('requirement_ids') and not active.intersection(original['requirement_ids']):
            continue
        by_id = {r['id']: r for r in state.answer_requirements}
        kept = [d for d in original.get('required_deliveries', []) if d['id'] not in ids
            and (not by_id[d['requirement_id']].get('request_root')
                 or not by_id[d['requirement_id']].get('business_scope', {}).get('datasets')
                 or set(d['scope'].get('datasets', [])).issubset(by_id[d['requirement_id']]['business_scope']['datasets']))]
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
    try:
        with task_manager.plan_transaction():
            state.requirement_revision += 1
            root['uses_data'] = True
            if sources and not metadata_only:
                business_id = root['business_requirement_id']
                business = next(r for r in state.answer_requirements if r['id'] == business_id and r.get('lifecycle_status') == 'active')
                from .requirements import business_input_current
                if any(not business_input_current(state,business,n,identity) for n,identity in identities.items()):
                    raise ContractError('business_source_binding','计算来源不属于已登记原业务版本；须先沿原业务事务变更。',recoverability='correct_proposal')
            commit_analysis_plan(plan, dispatch_step_id=step_id)
            loop.context.turn_requirement_ids = list(dict.fromkeys(previous_ids + [root['id']]))
            loop.context.requirement_revision = state.requirement_revision
            loop.context.turn_intent = TurnIntent('directed_analysis', 'clear', 'data_loaded', 'execute', 'guide_analysis')
            state.save()
    except Exception:
        state.__dict__.clear(); state.__dict__.update(before)
        loop.context.turn_requirement_ids = previous_ids
        loop.context.turn_intent = previous_intent
        loop.context.requirement_revision = state.requirement_revision
        state.save(touch=False)
        raise
    loop._prompt_cache_dirty = True
    loop._native_admission_state = (frame, (state.requirement_revision, encode(state.analysis_plan or {}),
        encode([r for r in state.answer_requirements if r.get('lifecycle_status') == 'active']),
        frame.admitted_sources(loop)))
    suspension = loop._confirm_native_input_fields(tool, arguments, declarations)
    if suspension is not None:
        return suspension
    return True


def accept_rewrite(loop, frame, arguments):
    """Reuse an exact offered accepted object in the original requirement store."""
    from data_agent.agent.intent import TurnIntent
    baseline = frame.answer_baseline(loop, arguments['source_answer'])
    state = loop.context.analysis_state
    roots = [r for r in state.answer_requirements if r['id'] in baseline['source_requirement_ids'] and r.get('lifecycle_status') == 'active' and (r['semantic_kind'] == 'result' or r.get('request_root'))]
    if not roots:
        raise ContractError('answer_baseline', '原答案没有当前有效的原目标。')
    root = ensure_request_root(loop)
    root.update(uses_data=True, source_answer_id=baseline['answer_id'],
        source_data_identities=deepcopy(baseline['data_identities']),
        context_sources=[{'requirement_id':r['id'], **{k:deepcopy(r.get(k,{})) for k in ('source_message_ref','business_scope','source_data_identities')}} for r in roots])
    # Style is a whole-answer obligation; it does not create four content goals.
    from .requirements import update_requirements
    from data_agent.session.history import load_canonical_history
    ids = update_requirements(state, load_canonical_history(loop.session_id), frame.request_id,
        [{'op':'add','start':0,'end':len(root['original_text']),'kind':'presentation',
          'presentation_role':'style','presentation_style':arguments['audience'],
          'presentation_scope':arguments['scope'],'source_answer_id':baseline['answer_id']}],
        expected_revision=state.requirement_revision)
    style = next(r for r in state.answer_requirements if r['id'] in ids)
    style['context_sources'] = deepcopy(root['context_sources'])
    loop.context.turn_requirement_ids = list(dict.fromkeys([root['id']] + [r['id'] for r in roots] + ids))
    loop.context.turn_intent = TurnIntent('result_followup', 'clear', 'data_loaded', 'synthesis', 'guide_analysis')
    loop.context.requirement_revision = state.requirement_revision
    state.save()
    loop._prompt_cache_dirty = True


def prepare_terminal_draft(loop, response):
    """Admit one typed main response; original owners bind verified products.

    There is no free-text JSON fallback, tool execution, second ledger, or
    inference from prose. The host produces only the original renderer's draft.
    """
    import json
    from jsonschema import Draft7Validator
    from .runtime import snapshot_for_turn
    frame = response.request_frame
    frame.validate(loop)
    calls = getattr(response, 'tool_calls', [])
    if not calls:
        raise ContractError('typed_terminal_required', '终稿须通过本次提供的 submit_answer 结构化通道提交，不能从散文提取JSON。')
    if len(calls) != 1 or calls[0].name not in {TERMINAL_CHANNEL,'rewrite_answer'}:
        raise ContractError('typed_terminal_envelope', '终稿提交须独立，不能混入执行工具。')
    offered = next((d for d in json.loads(frame.tools_json) if d['name'] == calls[0].name), None)
    if offered is None or encode(offered) != encode(terminal_tool_definition(loop, rewrite=calls[0].name == 'rewrite_answer')):
        raise ContractError('terminal_contract', '终稿通道没有在本次实际请求提供或合同已变化。')
    call = calls[0]
    # Preserve the actual transport JSON until strict duplicate/Unicode parsing.
    original = getattr(call, 'raw_arguments', None)
    raw = strict_loads(original if isinstance(original, str) else encode(call.arguments))
    errors = list(Draft7Validator(offered['parameters']).iter_errors(raw))
    local_errors = {}
    for error in errors:
        path = list(error.absolute_path)
        if len(path) >= 2 and path[0] == 'content' and isinstance(path[1], int):
            local_errors.setdefault(path[1], ContractError('typed_terminal_schema', error.message, path=path))
        else:
            raise ContractError('typed_terminal_schema', '终稿参数不符合本次提供的结构合同。', path=path)
    if encode(raw) != encode(call.arguments):
        raise ContractError('typed_terminal_arguments', '解码参数与原始提交不一致。')
    view = json.loads(frame.view_json)
    visible = frame.visible_refs()
    selected = set()
    slots = view.get('product_slots', {})
    if call.name == 'rewrite_answer':
        baseline = frame.answer_baseline(loop, raw['source_answer'])
        selected = {(p['kind'],p['ref']) for p in baseline['published_products']}
        accept_rewrite(loop, frame, raw)
    else:
        for slot in raw.get('products', []):
            if slot not in slots:
                raise ContractError('request_product_slot', '展示产品未在本次实际请求提供。', path=['products',slot])
            row = slots[slot]
            selected.add((row['kind'],row['ref']))
    introduced = call.name == 'rewrite_answer'
    snapshot = snapshot_for_turn(loop).as_dict()
    requirements = [r for r in snapshot['requirements'] if not r['withdrawn'] and not r.get('answer_constraint')]
    previous = json.loads(frame.bindings_json)
    # Registration may introduce the first direct answer's goals. Otherwise a
    # product becoming stale/ambiguous during this request cannot be substituted.
    if not introduced and previous != snapshot['requirements']:
        raise ContractError('stale_terminal_products', '当前原需求的产品绑定与实际请求视图不一致。')
    eligible = {(kind,ref) for req in requirements
        for kind,key in (('claim','claim_ids'),('artifact','artifact_ids'),('effect','effect_ids'))
        for ref in req.get(key,[]) + req.get('product_'+key,[])}
    if not selected.issubset(eligible):
        raise ContractError('request_product_owner', '展示产品不属于本次原请求的有效来源与业务。')
    frozen = json.loads(frame.products_json)
    fresh = {kind: {p['id']: p for p in snapshot[key]} for kind, key in
             (('claim', 'claims'), ('artifact', 'artifacts'), ('effect', 'effects'))}
    def require_product(kind, ref):
        if ref not in visible.get(kind, []):
            raise ContractError('request_product_view', '宿主必答产品与实际请求视图不一致。', path=[kind, ref])
        if ref not in fresh[kind] or frozen.get(kind, {}).get(ref) != fresh[kind][ref]:
            raise ContractError('stale_terminal_product', '产品原件、版本、范围或证明在请求期间变化。')
    sections, product_sections = [], {}
    for requirement in requirements:
        has_product = False
        for kind, key in (('claim', 'claim_ids'), ('artifact', 'artifact_ids'), ('effect', 'effect_ids')):
            for ref in dict.fromkeys(requirement.get(key, []) +
                    [r for r in requirement.get('product_'+key, []) if (kind,r) in selected]):
                require_product(kind, ref)
                has_product = True
                # The same immutable product can satisfy the result and its
                # presentation continuation. Retain both owners, render once.
                identity = (kind, ref)
                if identity not in product_sections:
                    product_sections[identity] = {'requirement_ids': [], 'parts': [{'kind': kind, 'ref': ref}]}
                    sections.append(product_sections[identity])
                product_sections[identity]['requirement_ids'].append(requirement['id'])
        if not has_product:
            sections.append({'requirement_ids': [requirement['id']], 'parts': []})
    owner = answer_owner(requirements, frame.request_id)
    offered_owner = answer_owner(previous, frame.request_id)
    offered_context = {'text':offered_owner['source_request'],
                       'claim_refs':offered_owner.get('context_claim_ids',offered_owner['claim_ids'])}
    if view.get('answer_request') != offered_context:
        raise ContractError('request_context_view', '实际投递的原请求回答范围与宿主冻结绑定不一致。')
    supported = [] if view.get('model_view_issue') else owner.get('context_claim_ids', owner['claim_ids'])
    if not set(supported).issubset(visible['claim']):
        raise ContractError('request_context_view', '当前回答范围引用未投递的事实。')
    ids = [owner['id']]
    issues = []
    preceding, following = [], []
    for index, item in enumerate(raw['content']):
        try:
            if index in local_errors:
                raise local_errors[index]
            refs = supported
        except ContractError as exc:
            # No guessed binding or reference repair. The original publisher
            # owns partial delivery, rejected parts and unmet obligations.
            issue = {'code': exc.code, 'reason': str(exc), 'path': exc.path,
                     'part_id': f'content:{index}', 'requirement_ids': ids,
                     'submitted_part': deepcopy(item)}
            issues.append(issue)
            continue
        # A reference to an offered but now changed proof is global, not a
        # locatable model mistake; it must never enter partial publication.
        for ref in refs: require_product('claim', ref)
        target = preceding if item.get('position') == 'before_products' else following
        target.append({'requirement_ids': ids, 'parts': [{'kind': 'text',
            'purpose': item['purpose'], 'text': item['text'], 'claim_refs': refs}]})
    sections = preceding + sections + following
    from .contracts import PreparedDraft
    return PreparedDraft(encode({'schema': SCHEMA, 'sections': sections, 'issues': issues,
        'submission_trace': {'raw_arguments': original if isinstance(original,str) else encode(call.arguments),
                             'execution_progress': response.text}}),
                         loop._publication_runtime[1].digest)
