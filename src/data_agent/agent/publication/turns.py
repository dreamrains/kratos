"""Main-response admission into the existing requirement/plan transaction.

These are local request views and an adapter to the original plan owner, not
another planner, state machine or completion store.
"""
import data_agent.agent.request_requirements as _owned_request_requirements
import data_agent.agent.request_context as _owned_request_context
from copy import deepcopy
from dataclasses import dataclass, field
from contextlib import contextmanager, nullcontext
from data_agent.session.history import load_canonical_history

from data_agent.agent.publication.contracts import ContractError, SCHEMA, encode, strict_loads, prior_delivery_products, digest
from data_agent.tools.registry import tool_contract_fingerprints as _tool_contract_fingerprints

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
    history = load_canonical_history(loop.session_id, materialize_answers=False)
    roots = rewrite_original_targets(loop, history, baseline['source_requirement_ids'])
    history_digest = history.sha256 if native_read else frame.history_digest
    proof = {'selection_kind': 'response', 'session_id': loop.session_id, 'request_id': frame.request_id,
             'answer_ref': deepcopy(answer_ref), 'root_ids': [r['id'] for r in roots],
             'data_identities': deepcopy(baseline['data_identities']), 'history_digest': history_digest}
    try:
        yield deepcopy(proof)
        _validate_baseline_metadata_origin(loop, frame, native_read=native_read)
        if (loop.context is not context or context.analysis_state is not state
                or load_canonical_history(loop.session_id, materialize_answers=False).sha256 != history_digest):
            raise ContractError('stale_answer_baseline', '选择期间原上下文或规范请求已变化。')
    except ContractError as error:
        try:
            from data_agent.agent.publication.accepted_answers import _archive_product_failure
            if not getattr(error, '_product_view_diagnostic_attempted', False):
                _archive_product_failure(loop, frame, None, '', error, None, None, None, None,
                    selection={'metadata_selection': proof, 'workspace_scope': {**vars(loop.context.workspace_scope),
                        'allowed_datasets': sorted(loop.context.workspace_scope.allowed_datasets)}},
                    stage='selected_metadata_read')
        except Exception:
            pass  # Diagnostics cannot mask the original product refusal.
        raise


def _validate_baseline_metadata_origin(loop, frame, *, native_read):
    if native_read:
        frame.validate_admission(loop)
    else:
        _validate_terminal_origin(loop, frame)


def is_terminal_response(response):
    """A response with no tool call is the author's terminal Markdown."""
    return not any(getattr(call, "name", "") for call in response.tool_calls or ())


def answer_owner(requirements, request_id):
    """The current canonical request owns prose; execution children own products."""
    owners = [r for r in requirements if r.get('request_root') and not r['withdrawn']
              and r.get('source_turn') == request_id]
    if len(owners) != 1:
        raise ContractError('answer_owner', '当前原请求没有唯一有效的宿主回答归属。')
    return owners[0]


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
    tool_contracts_json: str = "{}"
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
    def capture(cls, loop, *, tools=None, _contracts=_tool_contract_fingerprints):
        from data_agent.tools.registry import registry
        history = load_canonical_history(loop.session_id, materialize_answers=False)
        view = getattr(loop, "_publication_request_view", {})
        sources = loop.context.workspace._publication_source_identities()
        loop._frame_written_sources = set()
        source = _owned_request_context.request_source_view(loop, history)
        if tools is not None and source != getattr(loop, '_publication_request_source', None):
            raise ContractError('request_source_view', '实际请求原文视图与规范历史不一致。')
        if tools is not None and (view.get('model_view_schema') != 'publication_model_view.v4'
                or view.get('request_source') != _owned_request_context.public_request_source(source, loop._provider_messages() or [])):
            raise ContractError('request_source_view', '实际请求未提供本版完整原文与全部引用区间。')
        goals = [r for r in loop.context.analysis_state.answer_requirements if r.get('lifecycle_status') == 'active']
        return cls(loop.session_id, loop._publication_turn_id, source["request_id"],
                   history.sha256, loop.context.analysis_state.requirement_revision,
                   encode(sources), encode(view), encode(tools or []), encode(loop._current_method_binding()),
                   encode(source), encode(goals), encode(getattr(loop, '_publication_terminal_products', {})),
                   encode(getattr(loop, '_publication_terminal_requirements', [])),
                   tool_contracts_json=encode(_contracts([t['name'] for t in tools or []])))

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
        _owned_request_requirements._verify_request_spans(loop.session_id, history or load_canonical_history(loop.session_id, materialize_answers=False), [row])
        return deepcopy(row)

    def visible_refs(self):
        import json
        view = json.loads(self.view_json)
        visible = {kind: [p['id'] if isinstance(p, dict) else p[0] for p in view.get(key, [])]
                   for kind, key in (('claim', 'claims'), ('artifact', 'artifacts'), ('effect', 'effects'))}
        for material in view.get('answer_materials', {}).values():
            visible['claim'].extend(c['id'] for c in material.get('claims', ()))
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
        history = load_canonical_history(loop.session_id, materialize_answers=False)
        current = _owned_request_context.current_request_message(loop.session_id, history.messages).get('request_id')
        if _owned_request_requirements._prior_request_rows(loop.context.analysis_state, current, selected=row['id']) != [row]:
            raise ContractError('stale_request_scope','原追问已变化、撤回或不再属于当前业务。')
        _owned_request_requirements._verify_request_spans(loop.session_id, history, [row])
        return deepcopy(row)

    def require_offered_tool(self, loop, registry, name, *,
                             _contracts=_tool_contract_fingerprints):
        """Admit against this actual request, without activating any tool group.

        Registry execution retains argument validation, hooks and the host grant.
        Equal current and offered contracts make that its one schema authority.
        """
        import json
        self.validate_admission(loop)
        current = registry.get(name)
        offered = next((t for t in json.loads(self.tools_json) if t["name"] == name), None)
        if offered is None:
            raise ContractError("tool_not_offered", "该工具未在本次实际请求中提供；不能执行或自动扩组。",
                                fault_scope="call", recoverability="correct_proposal")
        current_view = next((t for t in loop._tools_for_current_round() if t['name'] == name), None)
        if current is None or encode(current_view) != encode(offered):
            raise ContractError('tool_contract_changed', '本次提供的工具合同已变化。')
        if json.loads(self.tool_contracts_json).get(name) != _contracts([name]).get(name):
            raise ContractError('tool_contract_changed', '本次提供的真实工具执行者或私有合同已变化。')
    def _validate_owner(self, loop):
        if (getattr(loop, "_active_request_frame", None) is not self
                or self.session_id != loop.session_id or self.turn_id != loop._publication_turn_id
                or loop._interrupt_event.is_set()):
            raise ContractError("request_frame", "响应不属于当前有效请求，不能接受取消、晚到或跨会话结果。")

    def validate(self, loop):
        """Check this response's origin, including its own committed admission.

        A later call in the same response may commit its business binding; that
        advance belongs to this frame and is not an unannounced third-party
        change. Anything else still refuses.
        """
        self._validate_owner(loop)
        admitted = getattr(loop, '_native_admission_state', None)
        committed = admitted[1] if admitted and admitted[0] is self else (
            self.requirement_revision, self.goals_json)
        if (loop.context.analysis_state.requirement_revision, encode(
                [r for r in loop.context.analysis_state.answer_requirements
                 if r.get('lifecycle_status') == 'active'])) != committed[:2]:
            raise ContractError("stale_request_frame", "请求期间需求发生未声明变化。")
        if load_canonical_history(loop.session_id, materialize_answers=False).sha256 != self.history_digest:
            raise ContractError("stale_request_frame", "请求期间原消息或需求发生未声明变化。")
        import json
        current = loop.context.workspace._publication_source_identities()
        expected_sources = admitted[1][2] if admitted and admitted[0] is self else self.sources_json
        if encode(current) != expected_sources:
            raise ContractError("stale_request_source", "请求期间来源版本发生变化。")
    def validate_admission(self, loop):
        """Recognize only this response's committed domain writes, never rebind it."""
        self._validate_owner(loop)
        expected = getattr(loop, '_native_admission_state', None)
        origin = (self.requirement_revision, self.goals_json)
        committed = expected[1] if expected and expected[0] is self else origin + (self.sources_json,)
        if _admission_state(loop.context.analysis_state) != committed[:2]:
            raise ContractError('stale_admission', '需求或计划发生本响应以外的变化。')
        if encode(loop.context.workspace._publication_source_identities()) != committed[2]:
            raise ContractError('stale_request_source', '当前来源版本与原响应快照不一致。')

    def admitted_sources(self, loop):
        expected = getattr(loop, '_native_admission_state', None)
        return expected[1][2] if expected and expected[0] is self else self.sources_json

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
        loop._native_admission_state = (self, _admission_state(loop.context.analysis_state) + (encode(expected),), *admission[2:])


def _admission_state(state):
    return (state.requirement_revision, encode([r for r in state.answer_requirements if r.get('lifecycle_status') == 'active']))


def _bound_rewrite(loop, frame, view, bound):
    """The one exact answer a Markdown draft re-expresses, or None.

    The author names no source answer. A product offered only through an
    answer read this turn (read_source) is reachable by binding it alone; in a
    turn that produced no evidence, a draft binding such products of exactly
    one answer re-expresses it. A scalar citation renders through the public
    reference catalogue and carries no identity: an explanation of an old
    result is an answer of this turn, as is a draft that binds nothing old.
    """
    if getattr(loop, '_turn_successful_publication_tools', None):
        return None
    read = {aid for slot, aid in view.get('answer_slots', {}).items()
            if slot in view.get('answer_materials', {})}
    origins = set()
    for item in bound['content']:
        if item['kind'] != 'product':
            continue
        row = view.get('product_slots', {}).get(item['slot'], {})
        if row.get('read_source'):
            origins.update(row.get('accepted_answer_ids', ()))
    if len(origins) != 1 or not origins <= read:
        return None
    from data_agent.agent.publication.presentation_scope import current_presentation_style
    return {'answer_id': next(iter(origins)), 'scope': 'turn',
            'audience': current_presentation_style(loop.context.analysis_state.answer_requirements,
                                                   frame.request_id)}


def _stage_rewrite(loop, frame, selection, view, products):
    """Qualify the exact source and stage its relationship for terminal admission.

    ``selection`` is the host's own identification of the rewritten answer: its
    offered slot, the read scope and the presentation preference in force.
    """
    ref, original, baseline = frame._read_baseline(loop, selection['source_answer'])
    material = view.get('rewrite_material') or view.get('answer_materials', {}).get(selection['source_answer'], {})
    material_matches = (material.get('answer_id') == baseline['answer_id']
        and (material.get('context_only') is True or all(material.get(key) == selection[key] for key in ('scope', 'audience')))
        and (material.get('body') == original['body']
             or type(material.get('body_in_history')) is int
             and material.get('body_sha256') == digest(original['body'])))
    if not material_matches:
        raise ContractError('answer_source_read_required', '改写正文须依据本次提供的准确原答材料和范围。')
    history = load_canonical_history(loop.session_id, materialize_answers=False)
    from data_agent.agent.publication.answer_source import rewrite_original_targets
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
    from data_agent.agent.request_requirements import register_rewrite_style
    requirement_ids = [root['id'], *(r['id'] for r in roots)]
    requirement_ids.append(register_rewrite_style(state, history, root, selection['audience'], selection['scope']))
    if state.answer_requirements != loop._terminal_origin_state['answer_requirements']:
        state.requirement_revision += 1
    loop.context.turn_requirement_ids = list(dict.fromkeys(requirement_ids))
    loop.context.requirement_revision = state.requirement_revision
    loop._terminal_rewrite_staged = True
    loop._prompt_cache_dirty = True
    return ref, original, baseline


@contextmanager
def terminal_state_transaction(loop):
    """Restore the original scope if terminal preparation or persistence fails."""
    state = loop.context.analysis_state
    before={key:deepcopy(getattr(state,key)) for key in
        ('answer_requirements','requirement_revision','updated_at')}
    # A staged rewrite advances the root and adds its style requirement; the
    # frame is still validated against, and the revision decided from, this origin.
    loop._terminal_origin_context = {key: deepcopy(getattr(loop.context, key)) for key in
                                     ('turn_requirement_ids', 'requirement_revision')}
    loop._terminal_rewrite_staged = False
    loop._terminal_origin_state = before
    try:
        yield
    except BaseException:
        restore_terminal_origin(loop)
        raise


def restore_terminal_origin(loop):
    """The state before terminal admission; nothing staged since then stays live or persisted."""
    state = loop.context.analysis_state
    for key,value in loop._terminal_origin_state.items():
        setattr(state,key,deepcopy(value))
    for key, value in loop._terminal_origin_context.items():
        setattr(loop.context, key, value)
    loop._prompt_cache_dirty = True
    loop._terminal_rewrite_staged = False
    state.save(touch=False)


def discard_staged_rewrite(loop):
    """A refused, cancelled or unpersisted publication leaves no rewrite relationship behind."""
    if loop._terminal_rewrite_staged:
        restore_terminal_origin(loop)


def prepare_terminal_draft(loop, response):
    """Read this response's Markdown as the author draft; one review follows."""
    from data_agent.utils.atomic_files import rollback_atomic_writes
    with loop._tool_lock:
        with terminal_state_transaction(loop):
            prepared = _prepare_terminal_draft(loop, response)
            if loop._terminal_rewrite_staged:
                _validate_terminal_origin(loop, response.request_frame)
                with rollback_atomic_writes():
                    loop.context.analysis_state.save()
            return prepared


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
    """Admit this response's Markdown draft; original owners bind verified products.

    The author writes ordinary Markdown with optional markers and one optional
    leading calculations fence. This owner reads it into blocks, binds the
    names to what this request offers and lets the existing publisher compose,
    review once and save. Nothing is inferred from prose and no JSON shell is
    required.
    """
    import re

    from data_agent.agent.publication.markdown_author import bind_author_draft, parse_author_markdown
    from data_agent.agent.publication.snapshots import recheck_publication, snapshot_for_turn
    frame = response.request_frame
    frame.validate(loop)
    text = getattr(response, 'text', None)
    text = text if isinstance(text, str) else ''
    view = json.loads(frame.view_json)
    draft = parse_author_markdown(text)
    if draft.indivisible:
        raise ContractError('answer_declaration_unclosed',
                            '计算声明围栏未闭合，草稿与原件已保留，本轮未完成。')
    bound = bind_author_draft(draft, view)
    raw = {'content': [], 'products': list(bound['products'])}
    local_issues = []
    local_errors, local_diagnostics, sections = {}, [], []
    for item in bound['content']:
        if item['kind'] == 'product':
            raw['content'].append({'product': item['slot']})
        elif item['kind'] == 'text':
            row = {'runs': item['runs']}
            if 'issue' in item:
                row['issue'] = item['issue']
            raw['content'].append(row)
        # code and quote blocks are shown exactly as written
        elif item['kind'] in {'fence', 'code', 'quote'}:
            raw['content'].append({'text': item.get('raw', item['text'])})
    for row in bound['diagnostics']:
        if row['code'] in {'product_reference_unknown', 'value_reference_unknown'}:
            continue  # the held block below carries this diagnostic with its authored text
        local_issues.append({'code': row['code'], 'reason': row['reason'],
                             'part_id': None, 'submitted_part': {k: v for k, v in row.items() if k != 'reason'}})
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
    # A leading calculations fence declares one-layer arithmetic over operands
    # this request already offers. The author names the short wire slots the
    # public catalogue showed (``q…``/``x…``); the arithmetic owner evaluates
    # stable references, and the result is registered as a scalar row this
    # draft can then cite through [[value:<declared id>]].
    declaration_issues = []
    declared_catalog = {}
    calculations = bound.get('calculations') or ()
    if calculations:
        from data_agent.agent.publication.answer_expressions import evaluate as _evaluate_expression
        from data_agent.agent.publication.answer_expressions import declared_scalar_row as _declared_row
        from data_agent.agent.publication.contracts import ContractError as _ContractError
        for declaration in calculations:
            if declaration['id'] in offered_slots or declaration['id'] in reference_catalog:
                declaration_issues.append({'code': 'calculation_id_collision',
                    'reason': f"计算声明 '{declaration['id']}' 与本次已有引用同名，未使用该名称。",
                    'path': ['calculations', declaration['id']]})
                continue
            try:
                # The wire name is a slot, not a stable reference. Resolve it in
                # the catalogue this frame actually offered; a name the host did
                # not offer stays foreign rather than being guessed.
                inputs = []
                for name in declaration['inputs']:
                    if name in offered_slots:
                        inputs.append({'ref': offered_slots[name]})
                    elif name in reference_catalog:
                        inputs.append({'ref': name})
                    else:
                        raise _ContractError('answer_reference_foreign',
                            f"计算声明引用的 '{name}' 不在本次目录。")
                expression = {'op': declaration['op'], 'inputs': inputs}
                evaluated = _evaluate_expression(expression, reference_catalog)
            except _ContractError as exc:
                declaration_issues.append({'code': exc.code,
                    'reason': f"计算声明 '{declaration['id']}' 未成立：{exc}",
                    'path': ['calculations', declaration['id']]})
                continue
            declared_catalog[declaration['id']] = evaluated
        for name, evaluated in declared_catalog.items():
            # The declared name resolves to its own scalar row; the internal
            # declaration marker never enters the compiled schema. The row is
            # also offered as a terminal reference so a later compile of the
            # same draft (review, composition) resolves the same name.
            row = _declared_row(name, evaluated)
            reference_catalog[name] = row
            offered_slots[name] = name
            offered[name] = {'ref': name, 'operand': deepcopy(row)}
    for issue in declaration_issues:
        local_issues.append({**issue, 'part_id': None,
                             'submitted_part': {k: v for k, v in issue.items() if k != 'reason'}})
    rewrite = view.get('rewrite_material') or _bound_rewrite(loop, frame, view, bound)
    inline_content = {}
    for index,item in enumerate(raw['content']):
        if index in local_errors:
            continue
        try:
            if 'product' in item and item['product'] not in slots:
                raise ContractError('request_product_slot', '展示产品未在本次实际请求提供。', path=['product'])
            if 'product' in item and slots[item['product']].get('read_source') and not (
                    rewrite and rewrite['answer_id'] in slots[item['product']].get('accepted_answer_ids', ())):
                # A read answer's product is kept only as that exact answer's rewrite.
                raise ContractError('request_product_owner', '读取的原答产品只能随该原答的改写保留，不属于本次原请求的有效来源与业务。', path=['product'])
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
    if not rewrite:
        from data_agent.agent.publication.answer_source import current_rewrite_selection
        root = _owned_request_context.current_request_root(loop.context.analysis_state, loop.messages)
        if root and current_rewrite_selection(loop, root):
            raise ContractError('stale_answer_baseline', '本轮所选原答的准确材料不可核。')
    if rewrite:
        matches = [slot for slot, aid in view['answer_slots'].items() if aid == rewrite['answer_id']]
        if len(matches) != 1:
            raise ContractError('stale_answer_baseline', '本轮改写材料缺少唯一准确原答。')
        answer_slot, = matches
        rewrite_scope = {'source_answer': answer_slot, 'scope': rewrite['scope'], 'audience': rewrite['audience']}
        rewrite_source = _stage_rewrite(loop, frame, rewrite_scope, view, frozen_products)
        _, _, baseline = rewrite_source
    else:
        rewrite_source = None
    # A rewrite shows the products of its source answer that the author
    # marked, like any other draft; nothing old is republished unmarked.
    held = {item['product'] for index,item in enumerate(raw['content'])
            if index in local_errors and 'product' in item}
    selections = [slot for slot in raw.get('products', []) if slot not in held]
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
            # Composing a draft reads the current products; it does not write the
            # workspace. Whatever this turn really changed was already saved by
            # its own input/derive transaction, and the answer commit owns the
            # formal record.
            fresh_snapshot = snapshot_for_turn(loop, verify_read_sources=source_views,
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
    loop._inflight_product_owners = owners  # the author's selection of this turn's draft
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
    # Product position follows the author's order. A product marker sits at a
    # content index, so two products with three explanations between them stay
    # interleaved instead of collapsing into one central block.
    positions = {}
    for index, item in enumerate(raw['content']):
        slot = slots.get(item.get('product'))
        if slot:
            positions.setdefault((slot['kind'], slot['ref']), index)
    grouped = []
    for (kind, ref), rids in owners.items():
        if (kind, ref) not in positions:
            continue
        retained = [rid for rid in rids if rid in selections.get((kind, ref), ())
                    or ref not in prior_delivery_products(by_id[rid]).get(kind, ())]
        if retained:
            require_product(kind, ref)
            grouped.append((positions[kind, ref],
                            {'requirement_ids': retained, 'parts': [{'kind': kind, 'ref': ref}]}))
    grouped.sort(key=lambda row: row[0])
    product_sections = grouped
    sections = [row for _, row in grouped]
    owner = answer_owner(requirements, frame.request_id)
    offered_owner = answer_owner(previous, frame.request_id)
    # Historical answer materials can carry completed claims without offering
    # them as current answer context. Match the actual current claim projection.
    context_refs={row['id'] if isinstance(row,dict) else row[0] for row in view.get('claims',[])}
    if view.get('model_view_issue'):
        context_refs.update(row['ref'] for row in view.get('product_slots',{}).values() if row['kind']=='claim')
    offered_context = {'text':offered_owner['source_request'],
                       'claim_refs':[ref for ref in offered_owner.get('context_claim_ids',offered_owner['claim_ids'])
                                     if ref in context_refs]}
    actual_context = {'text': _owned_request_context.answer_request_text(view, loop._provider_messages() or []), 'claim_refs': view['answer_request']['claim_refs']}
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
    from data_agent.agent.publication.live_review import analyze_literals, literal_identity, quantity_binding_context
    numeric_context = None
    execution_texts = [{key:deepcopy(row[key]) for key in ('text','origin')}
                       for row in reference_catalog.values() if row['kind']=='execution_text']
    issues = []
    ordered = []
    literal_evidence = {}
    for index, item in enumerate(raw['content']):
        try:
            if index in local_errors:
                raise local_errors[index]
            if 'product' in item:
                continue  # Already selected; the original product block owns rendering.
            if 'issue' in item:
                raise ContractError(item['issue']['code'], item['issue']['reason'],
                                    path=['content', index])
            compiled = inline_content.get(index)
            rendered_text = compiled['text'] if compiled else (item.get('text') or '')
            if compiled and not set(compiled['claim_refs']).issubset(supported):
                raise ContractError('unbound_text_claim', '行内引用不属于当前原问的已核证据。')
            refs = list(dict.fromkeys([ref for ref in supported if ('claim', ref) in owners]
                                      + (compiled['claim_refs'] if compiled else [])))
            if numeric_context is None:
                numeric_context = quantity_binding_context(snapshot, requirements=requirements,
                    execution_texts=execution_texts,
                    quantity_refs=loop._publication_runtime.quantity_refs)
            numeric_part={'part_id':f'content:{index}', 'kind':'text', 'purpose':item.get('purpose'),'text':rendered_text,
                 'requirement_ids':ids, 'claim_refs':refs,
                 'host_bindings':compiled['host_bindings'] if compiled else []}
            # A number without a host binding reaches the review as an unbound
            # quantity; the host neither guesses a binding nor refuses it.
            literal_evidence[literal_identity(numeric_part)] = analyze_literals(numeric_context, numeric_part)
        except ContractError as exc:
            # No guessed binding or reference repair. The original publisher
            # owns partial delivery, rejected parts and unmet obligations.
            submitted = deepcopy(item)
            if 'runs' in submitted:
                # The block as authored, with its value markers written back.
                submitted['text'] = ''.join(run['text'] if 'text' in run else '[[value:%s]]' % run['ref']
                                            for run in submitted['runs'])
            issue = {'code': exc.code, 'reason': str(exc), 'path': exc.path,
                     'part_id': f'content:{index}', 'requirement_ids': ids,
                     'submitted_part': submitted}
            if item.get('issue', {}).get('name'):
                issue['name'] = item['issue']['name']
            issues.append(issue)
            if ('runs' not in item or item.get('issue', {}).get('code') == 'product_reference_unknown'
                    or exc.code not in {'value_reference_unknown', 'answer_reference_foreign'}):
                continue
            # Keep the full block's syntax and valid bindings in the one
            # review. Unresolved marker names are private diagnostics.
            runs = []
            for run in item['runs']:
                if 'text' in run:
                    runs.append({'text': re.sub(r'\[\[value:[^\]\r\n]+\]\]', '【未解析引用】', run['text'])})
                    continue
                try:
                    resolved = resolve_run_slots(run, offered_slots)
                    compile_runs([resolved], reference_catalog)
                except ContractError:
                    runs.append({'text': '【未解析引用】'})
                else:
                    runs.append(resolved)
            compiled = compile_runs(runs, reference_catalog)
            if ('【未解析引用】' not in compiled['text']
                    or not set(compiled['claim_refs']).issubset(supported)):
                continue
            rendered_text = compiled['text']
            refs = list(dict.fromkeys([ref for ref in supported if ('claim', ref) in owners]
                                      + compiled['claim_refs']))
            numeric_part = {'host_bindings': compiled['host_bindings'], 'reference_issue': issue['code']}
        # Text and products keep the order the author wrote them in. Each text
        # block records the content index it came from, so a product marker
        # between two explanations stays between them instead of being moved
        # to a single central block.
        ordered.append((index, {'requirement_ids': ids, 'parts': [{'kind': 'text',
            'purpose': item.get('purpose'), 'text': rendered_text, 'claim_refs': refs,
            'host_bindings':numeric_part['host_bindings'],
            **({'reference_issue':numeric_part['reference_issue']} if 'reference_issue' in numeric_part else {}),
            **({'text_units':deepcopy(item['text_units'])} if 'text_units' in item else {})}]}))
    interleaved = sorted([(position, section) for position, section in product_sections]
                         + ordered, key=lambda row: row[0])
    # Both a new answer and a rewrite of a named answer keep the author's own
    # order: a product marker between two explanations stays between them.
    sections = [row for _, row in interleaved]
    # The four approved display kinds, resolved onto positions this product
    # actually offers. A friendly title or label changes only the shown text;
    # it never renames a field, moves a value or invents a new position.
    presentation = []
    display_issues = []
    for entry in bound.get('presentation') or ():
        slot = entry['product']
        if slot not in slots:
            display_issues.append({'code': 'presentation_product',
                'reason': f"展示配置引用了本次未提供的产品 {slot}。",
                'path': ['presentation', slot], 'part_id': None,
                'submitted_part': {k: v for k, v in entry.items() if k != 'reason'}})
            continue
        row = slots[slot]
        owner = {'kind': row['kind'], 'ref': row['ref']}
        # The publisher identifies each display row by the product slot the
        # author named; without it the owner/path/text row cannot be matched to
        # a position it was written for.
        if 'title' in entry:
            product = frozen_products[row['kind']][row['ref']]
            target = product.get('target', {})
            ranked_records = (target.get('tool') == 'top_n' and
                              target.get('business_product', {}).get('parameters', {}).get('topn_output') == 'records')
            path, role = (['value', 'heading'], 'heading') if ranked_records else (['scope'], 'caption')
            presentation.append({'slot': slot, 'owner': owner, 'path': path, 'role': role,
                                 'text': entry['title']})
        if 'note' in entry:
            presentation.append({'slot': slot, 'owner': owner, 'path': ['limitations', 0],
                                 'role': 'limitation', 'text': entry['note']})
        for key, role in (('columns', 'column_label'), ('rows', 'row_label')):
            for field, text in (entry.get(key) or {}).items():
                presentation.append({'slot': slot, 'owner': owner, 'path': [field], 'role': role,
                                     'text': text})
    for issue in display_issues:
        local_issues.append(issue)
    if sum(len(p.get('text_units',[None])) for sec in sections for p in sec['parts'] if p.get('kind')=='text')>256:
        raise ContractError('parts_size','展开原文单元后仍须遵守原256节点上限。')
    from data_agent.agent.publication.contracts import PreparedDraft
    diagnostics = local_diagnostics + [issue for issue in issues
        if issue['part_id'] not in {row['part_id'] for row in local_diagnostics}]
    issues.extend(local_issues)
    prepared = PreparedDraft(encode({'schema': SCHEMA, 'sections': sections, 'issues': issues, 'presentation':presentation,
        'submission_trace': {'raw_arguments': text,
                             'execution_progress': response.text}}),
                         fresh_snapshot.digest, snapshot=fresh_snapshot, product_admissions=admissions,
                         product_owners=owners,
                         literal_evidence=encode({'parts':literal_evidence,
                             'quantities_sha256':digest(encode(loop._publication_runtime.quantity_refs))}))
    return prepared



import json

def qualify_read(loop, frame, arguments, *, fresh=False):
    """Explicit source selection before any source operand is offered."""
    from data_agent.tools.registry import registry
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


