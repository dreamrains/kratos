"""Canonical request identity and original positions, including cold confirmation recovery."""
from copy import deepcopy
from contextlib import contextmanager
from contextvars import ContextVar
from data_agent.session.history import load_canonical_history
from data_agent.agent.publication.contracts import ContractError, encode

_confirmation_request = ContextVar("original_confirmation_request", default=None)

def request_source_view(loop, history=None):
    """Lossless positional references, never semantic segmentation or a ledger.

    The whole message and punctuation/line delimited spans are offered together.
    Identical text at distinct positions has distinct references. Only the host
    resolves them back to canonical offsets; the model never copies text/hash.
    """
    import re
    from data_agent.agent.publication.contracts import digest
    history = history or load_canonical_history(loop.session_id)
    request = current_request_message(loop.session_id, history.messages)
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

def public_request_source(source):
    """One original text plus exact host offsets; all offered refs survive."""
    return {'message_ref': source['message_ref'], 'spans': [
        {'ref': row['ref'], 'start': row['start'], 'end': row['end'],
         **({'text': row['text']} if row['ref'] == source['message_ref'] else {})}
        for row in source['spans']]}

def expand_request_source(source):
    """Decode the public source alone, without private request-frame data."""
    whole = next((row.get('text') for row in source['spans'] if row['ref'] == source['message_ref']), None)
    if not isinstance(whole, str):
        raise ContractError('request_source_view', '实际提供的完整原问缺失。')
    rows = []
    for row in source['spans']:
        start, end = row.get('start'), row.get('end')
        if type(start) is not int or type(end) is not int or not 0 <= start <= end <= len(whole):
            raise ContractError('request_source_view', '原文引用区间越界。')
        value = whole[start:end]
        if 'text' in row and row['text'] != value:
            raise ContractError('request_source_view', '原文引用不等于完整原问的该区间。')
        rows.append({'ref': row['ref'], 'text': value})
    return {'message_ref': source['message_ref'], 'spans': rows}

def answer_request_text(view):
    request = view['answer_request']
    if request.get('source_ref') != view['request_source']['message_ref']:
        raise ContractError('request_context_view', '回答范围未引用本次完整原问。')
    source = expand_request_source(view['request_source'])
    return next(row['text'] for row in source['spans'] if row['ref'] == source['message_ref'])

def compact_request_context(view, source):
    view['request_source'] = public_request_source(source)
    request = view['answer_request']
    if request.get('text') == source['text']:
        request.pop('text')
        request['source_ref'] = source['message_ref']
    business = view.get('business_task', {})
    for key in ('original_request', 'current_request'):
        if business.get(key) == source['text']:
            business[key] = {'source_ref': source['message_ref']}

AUXILIARY_HISTORY_BYTES = 12_000

def prior_request_context(session_id, history, request_id, *, strict=False, expanded=None,
                          remaining=AUXILIARY_HISTORY_BYTES, exclude=()):
    """Bound auxiliary context using complete original messages, without interpreting intent."""
    from data_agent.session.public_messages import _expanded_public_history

    context = []
    messages = (_expanded_public_history(list(history.messages), session_id, strict=strict)
                if expanded is None else expanded)
    for message in reversed(messages):
        identity = message.get('request_id')
        if (message.get('role') != 'user' or not identity or identity == request_id
                or identity in exclude or message.get('inherited_from')):
            continue
        content = message.get('content')
        if not isinstance(content, str):
            continue
        size = len(content.encode('utf-8'))
        if size > remaining:
            break
        remaining -= size
        context.append({'request_id': identity, 'text': content})
        if len(context) == 8:
            break
    return list(reversed(context))

def _prior_request_rows(state, current, *, selected=None):
    roots={r['id']:r for r in state.answer_requirements if r.get('request_root')}
    rows=[]
    candidates = roots.values() if selected is None else [roots.get(selected)]
    for req in candidates:
        if req is None:
            continue
        business=req.get('business_requirement_id')
        if (req.get('lifecycle_status')!='active' or not business or business==req['id']
                or req.get('source_message_ref')==current or business not in roots
                or roots[business].get('lifecycle_status')!='active' or req.get('source_answer_id')):
            continue
        rows.append({'id':req['id'],'business_id':business,'source_message_ref':req['source_message_ref'],
            'source_start':req['source_start'],'source_end':req['source_end'],'text':req['original_text']})
    return rows

def _original_request_rows(state, root):
    from data_agent.agent.request_requirements import selected_business_owners
    owners=selected_business_owners(state,[root['id']] if root else [])
    if len(owners)!=1:return []
    business=next(iter(owners))
    rows=[]
    for req in state.answer_requirements:
        if (not req.get('request_root') or req.get('lifecycle_status')!='active'
                or req.get('business_requirement_id')!=business or req['id']==root['id']
                or req.get('source_answer_id')):continue
        a,b=req['source_start'],req['source_end']
        rows.append({'owner_requirement_id':req['id'],'business_requirement_id':business,
            'source_message_ref':req['source_message_ref'],'source_start':a,'source_end':b,
            'original_text':req['original_text']})
    return rows

def request_context_slots(state, history, request_id, root, *, verified_history=None):
    """Project both exact-reference namespaces from one canonical history."""
    prior = _prior_request_rows(state, request_id)
    original = _original_request_rows(state, root)
    _verify_request_spans(state.session_id, history, [*prior, *original], verified_history=verified_history)
    return ({f'request_{i}': row for i, row in enumerate(prior)},
            {f'original_{i}': row for i, row in enumerate(original)})

def _verify_request_spans(session_id, history, rows, *, verified_history=None):
    if not rows:
        return
    from data_agent.agent.request_context import canonical_request_sources
    sources = canonical_request_sources(history, {row['source_message_ref'] for row in rows},
                                        session_id, verified_history=verified_history)
    for row in rows:
        if sources[row['source_message_ref']][row['source_start']:row['source_end']] != row.get('text', row.get('original_text')):
            raise ContractError('requirement_source', '旧原请求与规范历史不一致。')

def ensure_request_root(loop):
    """Retain the original request before any selected child or model call."""
    from data_agent.agent.request_requirements import ORIGIN
    from data_agent.agent.publication.contracts import digest
    history = load_canonical_history(loop.session_id)
    message = current_request_message(loop.session_id, history.messages)
    if not message:
        raise ContractError('request_origin', '没有可核原请求。')
    state = loop.context.analysis_state
    rid = 'rq_' + digest(encode([loop.session_id, message['request_id'], 'request'])).removeprefix('sha256:')[:20]
    existing = next((r for r in state.answer_requirements if r['id'] == rid), None)
    if existing is None:
        uploads = getattr(loop, '_current_uploads', {})
        pending_uploads = None
        if uploads.get('uploads') and uploads.get('request_id') is None:
            # Only real new-root creation claims the ingestion waiting for it.
            # Rendering, admission retries and same-root resume never rebind it.
            pending_uploads = deepcopy(uploads)
            pending_uploads['request_id'] = message['request_id']
        bound_uploads = pending_uploads if pending_uploads is not None else uploads
        data_context = bool(bound_uploads.get('uploads')) and bound_uploads.get('request_id') == message['request_id']
        existing = dict(id=rid, original_text=message['content'], semantic_kind='request',
            lifecycle_status='active', origin=ORIGIN, business_scope={}, request_root=True,
            uses_data=False,
            source_message_ref=message['request_id'], source_start=0, source_end=len(message['content']),
            source_history_revision=history.revision, source_history_digest=history.sha256)
        if data_context:
            from data_agent.agent.local_analysis_permission import verified_upload_sources
            identities = verified_upload_sources(loop, bound_uploads['uploads'])
            existing['request_upload_sources'] = {
                u['dataset']: {'filename': u['filename'], 'identity': identities[u['dataset']]}
                for u in bound_uploads['uploads'] if u['dataset'] in identities}
        from data_agent.agent.confirmation.runtime import confirmation_order
        if order := confirmation_order(existing):
            existing['confirmation_order'] = order
        state.answer_requirements.append(existing)
        state.requirement_revision += 1
        state.save()
        if pending_uploads is not None:
            loop._current_uploads = pending_uploads
    elif (current_request_root(state, history.messages) is not existing
            or existing.get('consultation_only', False)):
        raise ContractError('request_origin', '原请求已变化、撤回或执行绑定已退出，请重新发起请求。')
    loop.context.turn_requirement_ids = list(dict.fromkeys([rid] + list(loop.context.turn_requirement_ids)))
    loop.context.requirement_revision = state.requirement_revision
    return existing

@contextmanager
def bind_confirmation_request(session_id, request_id):
    token = _confirmation_request.set((session_id, request_id))
    try:
        yield
    finally:
        _confirmation_request.reset(token)

def canonical_request_message(session_id, messages, request_id):
    """Find one unchanged user original, including the verified archive."""
    from data_agent.session.public_messages import _expanded_public_history
    history = _expanded_public_history(list(messages), session_id)
    matches = [m for m in history if m.get('role') == 'user' and m.get('request_id') == request_id
               and not m.get('inherited_from')]
    return matches[0] if len(matches) == 1 else {}

def current_request_message(session_id, messages):
    """Select a genuine user message or the owner of a typed control response."""
    binding = _confirmation_request.get()
    if binding is not None and binding[0] == session_id:
        return canonical_request_message(session_id, messages, binding[1])
    from data_agent.session.history import message_request_id
    for message in reversed(messages):
        if request_id := message_request_id(message):
            return message if message.get('request_id') else canonical_request_message(session_id, messages, request_id)
    return {}

def current_request_root(state, messages):
    """Pure canonical ownership, also used by cold session projections."""
    from data_agent.agent.request_requirements import LOCAL_ANALYSIS_BINDING_VERSION
    message = current_request_message(state.session_id, messages)
    if not message:
        return None
    roots = [r for r in state.answer_requirements if r.get('request_root')
             and r.get('source_message_ref') == message['request_id'] and r.get('lifecycle_status') == 'active']
    if (len(roots) != 1 or roots[0].get('original_text') != message.get('content')
            or roots[0].get('source_start') != 0 or roots[0].get('source_end') != len(message.get('content', ''))
            or roots[0].get('local_analysis_binding_version', LOCAL_ANALYSIS_BINDING_VERSION) != LOCAL_ANALYSIS_BINDING_VERSION):
        return None
    return roots[0]


from data_agent.session.history import CanonicalHistorySnapshot, _history_sha256
from data_agent.agent.publication.contracts import ContractError

def _history(snapshot):
    if (not isinstance(snapshot, CanonicalHistorySnapshot) or type(snapshot.revision) is not int
            or snapshot.revision < 0 or snapshot.message_count != len(snapshot.messages)
            or snapshot.sha256 != _history_sha256(snapshot.messages)):
        raise ContractError("requirement_history", "需求必须来自完整且摘要匹配的规范历史。")
    return snapshot.messages

def _source(snapshot, ref):
    from data_agent.agent.context import get_current_context
    context = get_current_context()
    return _request_source_reader(snapshot, context.session_id if context else None)(ref)

def _request_source_reader(snapshot, session_id, *, verified_history=None):
    """Read requested originals through the same verified snapshot."""
    from data_agent.session.public_messages import _expanded_public_history

    messages = _history(snapshot)
    def index(rows):
        sources = {}
        for message in rows:
            ref = message.get('request_id')
            if (isinstance(ref, str) and message.get('role') == 'user' and not message.get('inherited_from')
                    and isinstance(message.get('content'), str)):
                sources[ref] = None if ref in sources else message['content']
        return sources

    live = index(messages)
    archived = None

    def resolve(ref):
        nonlocal archived
        if ref not in live and archived is None and session_id is not None:
            try:
                archived = index(verified_history if verified_history is not None else
                                 _expanded_public_history(messages, session_id, strict=True))
            except (ValueError, OSError, KeyError, TypeError) as exc:
                raise ContractError('requirement_archive_digest', str(exc)) from exc
        sources = live if ref in live else archived or {}
        if ref not in sources:
            raise ContractError('requirement_source', '需求没有唯一的真实用户消息来源。')
        if sources[ref] is None:
            raise ContractError('requirement_source', '原用户消息身份重复。')
        return sources[ref]
    return resolve

def canonical_request_sources(snapshot, refs, session_id, *, verified_history=None):
    resolve = _request_source_reader(snapshot, session_id, verified_history=verified_history)
    return {ref: resolve(ref) for ref in refs}
