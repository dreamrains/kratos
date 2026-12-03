"""Canonical request identity and original positions, including cold confirmation recovery."""
from copy import deepcopy
from contextlib import contextmanager
from contextvars import ContextVar
from data_agent.session.history import load_canonical_history
from data_agent.agent.publication.contracts import ContractError, digest, encode, strict_loads

_confirmation_request = ContextVar("original_confirmation_request", default=None)

_STOP_CHART_PREFIX = 'stop_chart:'
_STOP_CHART_INTENTS = ('required', 'withdrawn', 'unspecified')


def stop_chart_input(loop):
    """Bind only effective user input. Tool messages never advance this version."""
    request = current_request_message(loop.session_id, loop.messages)
    request_id = request.get('request_id')
    if not request_id:
        return {}
    text = request['content']
    for message in reversed(loop.messages):
        if message.get('role') == 'user' and message.get('request_id') == request_id:
            break
        if (message.get('confirmation_request_id') == request_id
                and not message.get('inherited_from') and message.get('confirmation_free_input')):
            revision = message['confirmation_display']['answer']
            version = digest(encode([text, message['content']]))
            ref = _request_span_ref(loop.session_id, request_id, version, 0, len(revision))
            return {'source_ref': ref, 'confirmation_text': revision}
    return {'source_ref': _request_span_ref(loop.session_id, request_id, digest(text), 0, len(text))}


def _chart_requirement_record(loop, request_id, input_ref):
    for message in reversed(loop.messages):
        record = message.get('stop_chart_requirement', {})
        if (message.get('execution_internal') and not message.get('inherited_from')
                and record.get('request_id') == request_id and record.get('source_ref') == input_ref):
            return record
    return {}


def chart_requirement_at_stop(loop, request_id):
    input_ref = stop_chart_input(loop).get('source_ref')
    return _chart_requirement_record(loop, request_id, input_ref).get('intent') if input_ref else None


def consume_stop_chart_record(loop, response):
    """Consume the optional private line from a complete, bound tool response."""
    lines = (response.text or '').splitlines(keepends=True)
    controls = [line.strip() for line in lines if line.lstrip().startswith(_STOP_CHART_PREFIX)]
    if not controls:
        return response.text or ''
    frame = response.request_frame
    offered = strict_loads(frame.view_json).get('stop_chart_input', {})
    current = stop_chart_input(loop)
    if current and offered == current:
        intent = None
        if (not loop.context.turn_state.deadline_reached and len(controls) == 1
                and len(controls[0]) <= 160 and response.finish_reason in {'stop', 'tool_calls'}):
            try:
                payload = strict_loads(controls[0][len(_STOP_CHART_PREFIX):].strip())
            except (ValueError, TypeError):
                payload = None
            if (isinstance(payload, dict) and set(payload) == {'intent', 'source_ref'}
                    and payload['intent'] in _STOP_CHART_INTENTS and payload['source_ref'] == current['source_ref']):
                intent = payload['intent']
        ref = current['source_ref']
        previous = _chart_requirement_record(loop, frame.request_id, ref)
        conflicting = previous.get('conflicting', False) or (
            previous.get('intent') is not None and intent is not None and previous['intent'] != intent)
        loop.messages.append({'role': 'system', 'content': '', 'execution_internal': True,
                              'stop_chart_requirement': {'request_id': frame.request_id,
                                                         'source_ref': ref, 'intent': None if conflicting else intent,
                                                         'conflicting': conflicting}})
    return ''.join(line for line in lines if not line.lstrip().startswith(_STOP_CHART_PREFIX))


def request_source_view(loop, history=None):
    """Lossless positional references, never semantic segmentation or a ledger.

    The whole message and punctuation/line delimited spans are offered together.
    Identical text at distinct positions has distinct references. Only the host
    resolves them back to canonical offsets; the model never copies text/hash.
    """
    import re
    history = history or load_canonical_history(loop.session_id)
    request = current_request_message(loop.session_id, history.messages)
    original = request.get('content', '')
    text_sha256 = digest(original)
    # A message's identity survives tool corrections. Freshness belongs to the
    # response frame, independently of this immutable message/position identity.
    def ref(start, end):
        return _request_span_ref(loop.session_id, request.get('request_id',''), text_sha256, start, end)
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
            'text': original, 'text_sha256': text_sha256, 'message_ref': ref(0, len(original)), 'spans': [
                {'ref': ref(start, end), 'start': start, 'end': end, 'text': original[start:end]}
                for start, end in sorted(ranges)]}

def _request_span_ref(session_id, request_id, text_sha256, start, end):
    from data_agent.agent.publication.contracts import digest
    return 'src_' + digest(encode([[session_id,request_id,text_sha256],start,end])).removeprefix('sha256:')[:24]


def request_source_reference_schema():
    """An offered span or an exact continuous range on the offered message."""
    return {'anyOf':[{'type':'string','minLength':1},
        {'type':'object','additionalProperties':False,'required':['message_ref','start','end'],
         'properties':{'message_ref':{'type':'string','minLength':1},
            'start':{'type':'integer','minimum':0},'end':{'type':'integer','minimum':1}}}]}


def resolve_request_source(loop, source_ref=None):
    """Resolve current canonical offsets; neither quote nor punctuation decides meaning."""
    source = request_source_view(loop)
    ref = source['message_ref'] if source_ref is None else source_ref
    if isinstance(ref,dict):
        fields_allowed={'message_ref','start','end'}
        start,end=ref.get('start'),ref.get('end')
        if (set(ref)!=fields_allowed or ref.get('message_ref')!=source['message_ref']
                or type(start) is not int or type(end) is not int or not 0<=start<end<=len(source['text'])):
            raise ContractError('business_obligation_origin', '原文连续区间未绑定本次准确消息。',
                fault_scope='call',recoverability='correct_proposal')
        return source, {'ref':_request_span_ref(loop.session_id,source['request_id'],source['text_sha256'],start,end),
            'start':start,'end':end,'text':source['text'][start:end]}
    matches = [row for row in source['spans'] if row['ref']==ref]
    if len(matches)!=1:
        raise ContractError('business_obligation_origin', '提议未引用本次规范原问中的准确位置。',
            fault_scope='call',recoverability='correct_proposal')
    return source,matches[0]


def public_request_source(source, messages):
    """Reuse the actual user text; offsets carry no second copy of it.

    This position is a transport text carrier, not request identity authority.
    The host's message_ref still belongs to the canonical current request.
    """
    supplied = [index for index, row in enumerate(messages)
                if row.get('role') == 'user' and row.get('content') == source['text']]
    if not supplied:
        raise ContractError('request_source_view', '实际请求历史未提供完整用户原文。')
    return {'message_ref': source['message_ref'], 'text_in_history': supplied[-1],
            'text_sha256': source['text_sha256'], 'spans': [
                {key: row[key] for key in ('ref', 'start', 'end')} for row in source['spans']]}

def expand_request_source(source, messages):
    """Decode only the actual public SDK view and its supplied messages."""
    from data_agent.agent.publication.contracts import digest
    history = list(messages)
    if (history and history[0].get('role') == 'system'
            and '</accepted_answer_contract>\n' in history[0].get('content', '')):
        history = history[1:]
    index = source.get('text_in_history')
    if type(index) is not int or not 0 <= index < len(history):
        raise ContractError('request_source_view', '原问未引用实际提供的用户消息位置。')
    message = history[index]
    whole = message.get('content')
    if (message.get('role') != 'user' or not isinstance(whole, str)
            or digest(whole) != source.get('text_sha256')):
        raise ContractError('request_source_view', '实际提供的完整原问缺失。')
    complete = [row for row in source['spans'] if row['ref'] == source['message_ref']]
    if len(complete) != 1 or complete[0].get('start') != 0 or complete[0].get('end') != len(whole):
        raise ContractError('request_source_view', '完整原问引用区间无效。')
    rows = []
    for row in source['spans']:
        start, end = row.get('start'), row.get('end')
        if type(start) is not int or type(end) is not int or not 0 <= start <= end <= len(whole):
            raise ContractError('request_source_view', '原文引用区间越界。')
        value = whole[start:end]
        if set(row) != {'ref', 'start', 'end'}:
            raise ContractError('request_source_view', '原文引用须由实际消息位置和原文偏移提供。')
        rows.append({'ref': row['ref'], 'text': value})
    return {'message_ref': source['message_ref'], 'spans': rows}

def answer_request_text(view, messages):
    request = view['answer_request']
    if request.get('source_ref') != view['request_source']['message_ref']:
        raise ContractError('request_context_view', '回答范围未引用本次完整原问。')
    source = expand_request_source(view['request_source'], messages)
    return next(row['text'] for row in source['spans'] if row['ref'] == source['message_ref'])

def compact_request_context(view, source, messages):
    view['request_source'] = public_request_source(source, messages)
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


def ensure_request_root(loop):
    """Retain the original request before any selected child or model call."""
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
        local_sources = getattr(loop, '_current_local_sources', None)
        existing = dict(id=rid, original_text=message['content'], semantic_kind='request',
            lifecycle_status='active', origin=ORIGIN, business_scope={}, request_root=True,
            uses_data=False,
            source_message_ref=message['request_id'], source_start=0, source_end=len(message['content']),
            source_history_revision=history.revision, source_history_digest=history.sha256)
        if isinstance(local_sources, dict) and local_sources and getattr(loop, '_current_local_sources_request_id', None) is None:
            # Same claim rule as upload staging: only the real new root takes
            # the host-named files waiting for it; retries and resume never
            # rebind them, and a stale set is never carried into a new root.
            existing['request_local_sources'] = deepcopy(local_sources)
        if data_context:
            from data_agent.session.uploads import verified_upload_sources
            identities = verified_upload_sources(loop, bound_uploads['uploads'])
            existing['request_upload_sources'] = {
                u['dataset']: {'filename': u['filename'], 'identity': identities[u['dataset']]}
                for u in bound_uploads['uploads'] if u['dataset'] in identities}
        previous_revision = state.requirement_revision
        try:
            state.answer_requirements.append(existing)
            state.requirement_revision += 1
            state.save()
        except BaseException:
            if existing in state.answer_requirements:
                state.answer_requirements.remove(existing)
            state.requirement_revision = previous_revision
            raise
        if pending_uploads is not None:
            loop._current_uploads = pending_uploads
        if existing.get('request_local_sources'):
            # The host-named files are now this root's grant; a later request
            # in the same session must name its own sources.
            loop._current_local_sources = {}
            try:
                loop._current_local_sources_request_id = message['request_id']
            except AttributeError:
                pass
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

def stage_local_sources(loop, references) -> dict:
    """The host names the exact local files this request may read.

    ``/data`` and any other host entry that starts a request from local files
    binds those exact bytes here. The model can neither add to nor re-point the
    binding; a changed file is refused by its recorded digest.
    """
    import hashlib
    from pathlib import Path
    recorded = {}
    for reference in references or ():
        if not isinstance(reference, str) or not reference.strip():
            raise ContractError('local_source_reference', '本地来源须是本请求明确给出的文件路径。')
        raw_reference = reference.strip()
        if raw_reference.startswith('upload:'):
            raise ContractError('local_source_reference', '上传票据不是本地文件来源。')
        path = Path(raw_reference).expanduser()
        if not path.is_absolute():
            try:
                from data_agent.tools.data_io import _resolve_source
                path = _resolve_source(raw_reference)
            except (OSError, ValueError):
                path = Path.cwd() / path
        try:
            resolved = path.resolve()
            raw = resolved.read_bytes() if resolved.is_file() else None
        except OSError as exc:
            raise ContractError('local_source_missing', f'本请求给出的本地来源不可读：{reference}') from exc
        if raw is None:
            raise ContractError('local_source_missing', f'本请求给出的本地来源不是文件：{reference}')
        recorded[str(resolved)] = 'sha256:' + hashlib.sha256(raw).hexdigest()
    loop._current_local_sources = recorded
    try:
        loop._current_local_sources_request_id = None
    except AttributeError:
        pass
    return recorded


def current_request_root(state, messages):
    """Pure canonical ownership, also used by cold session projections."""
    message = current_request_message(state.session_id, messages)
    if not message:
        return None
    roots = [r for r in state.answer_requirements if r.get('request_root')
             and r.get('source_message_ref') == message['request_id'] and r.get('lifecycle_status') == 'active']
    if (len(roots) != 1 or roots[0].get('original_text') != message.get('content')
            or roots[0].get('source_start') != 0 or roots[0].get('source_end') != len(message.get('content', ''))):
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


import re

ORIGIN = "canonical_requirement.v4"


def _upload_reference_lines(intake):
    return {'分析文件: ' + ticket['filename'] for ticket in intake.values()}

def _without_upload_footer(original, intake):
    """Blank the browser's file annotations, preserving canonical offsets."""
    footers = _upload_reference_lines(intake)
    return ''.join(re.sub(r'[^\r\n]', ' ', line) if line.rstrip('\r\n') in footers else line
                   for line in original.splitlines(keepends=True))
