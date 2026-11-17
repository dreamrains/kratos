"""Exact public old-answer reads, with private proofs owned by the host.

No new fact store or execution permission. Views are deterministic projections
of the existing canonical answer; delivery evidence lives on original messages.
"""
from copy import deepcopy
import json

from .contracts import ContractError, accepted_render_rows, digest, encode, public_claim_target

MODE = 'accepted_answer'
PAGE = 'accepted_answer_source_page.v1'
VIEW = 'accepted_answer_source_view.v1'
REWRITE_CHOICE = 'rewrite_answer_choice.v1'


def _rewrite_choice_rows(context, original, title):
    """Resolve same-title canonical reply identities without opening their bodies."""
    from data_agent.agent.request_language import literal_business_title
    from data_agent.config import get_config
    from data_agent.session.history import load_canonical_history
    from data_agent.session.public_messages import _expanded_public_history
    from .history_origins import CanonicalAnswerOrigins
    from .runtime import read_answer

    history = load_canonical_history(context.session_id)
    messages = _expanded_public_history(history.messages, context.session_id, strict=True)
    requests = [m for m in messages if m.get('role') == 'user' and m.get('request_id') == original]
    if len(requests) != 1 or title.casefold() not in requests[0]['content'].casefold():
        return None, []
    origins = CanonicalAnswerOrigins(context.analysis_state, lambda ref: read_answer(context.session_id, ref),
                                     sessions_root=get_config().sessions_resolved)
    rows = []
    for root, _, reply, _ in origins.headers(messages, before_request=original):
        label = literal_business_title(root['original_text'])
        if root.get('lifecycle_status') == 'active' and label and label[1].strip().casefold() == title.casefold():
            rows.append({'answer_ref': deepcopy(reply['answer_ref']), 'reply_id': reply['reply_id'],
                         'request_text': root['original_text'], 'request_id': root['source_message_ref']})
    return requests[0]['content'], rows


def _rewrite_options(rows):
    from data_agent.agent.confirmation.models import ConfirmationOption

    return tuple(ConfirmationOption(value=row['answer_ref']['answer_id'],
        label=f"第 {index} 份：{row['request_text'][:160]}", description='对应已保存的准确原答')
        for index, row in enumerate(rows, 1))


def build_rewrite_choice(loop, frame, arguments, view, products):
    from data_agent.agent.confirmation.models import AnswerMode, QuestionCandidate
    from data_agent.agent.request_language import literal_business_title

    frame.validate(loop)
    ids = {view.get('answer_slots', {}).get(slot) for slot in arguments['source_answers']}
    baselines = products.get('baseline_views', {})
    originals = [row['original_requests'][0] for row in view.get('reusable_answers', ())
                 if row['answer_id'] in ids and len(row.get('original_requests', ())) == 1]
    titles = {label[1].strip().casefold() for original in originals if (label := literal_business_title(original))}
    if len(originals) != len(ids) or len(titles) != 1:
        raise ContractError('execution_reference_unresolved', '候选原答没有同一项可核的具名歧义。')
    title, = titles
    original, rows = _rewrite_choice_rows(loop.context, frame.request_id, title)
    if (original is None or any(aid in original for aid in ids) or len(rows) != len(ids)
            or {row['answer_ref']['answer_id'] for row in rows} != ids
            or any(baselines.get(row['answer_ref']['answer_id'], {}).get('answer_ref') != row['answer_ref'] for row in rows)):
        raise ContractError('execution_reference_unresolved', '本次同名原答的完整候选及准确身份不可核。')
    binding = {'request_id': frame.request_id, 'request_sha256': digest(original), 'title': title, 'answers': rows,
               'scope': arguments['scope'], 'audience': arguments['audience']}
    version = digest(encode(binding))
    return QuestionCandidate(confirmation_id='rewrite_'+version[-24:], session_id=loop.session_id,
        turn_id=frame.turn_id, decision_key=loop.session_id+':rewrite:'+version,
        source=REWRITE_CHOICE, operation='rewrite_answer', question='请选择要改写的原答。',
        decision_impact='选择决定本轮要保留的准确结果与口径。', answer_mode=AnswerMode.SINGLE_SELECT,
        options=_rewrite_options(rows), blocking_surfaces=('publication',), skippable=False,
        resolution_action='record_confirmation_answer', data_version=version, spec_version=REWRITE_CHOICE,
        resolution_params={'decision_kind':'goal_choice', 'missing_value':'同名原答',
                           'affected_operations':['rewrite_answer'], 'rewrite_choice': binding})


def rewrite_choice_is_current(context, record):
    try:
        binding = record.resolution_params['rewrite_choice']
        original, rows = _rewrite_choice_rows(context, binding['request_id'], binding['title'])
        return (record.session_id == context.session_id and record.spec_version == REWRITE_CHOICE
                and original is not None and digest(original) == binding['request_sha256']
                and rows == binding['answers'] and record.options == _rewrite_options(rows)
                and record.data_version == digest(encode(binding)))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def selected_rewrite_is_current(loop, record, selected):
    from .runtime import answer_sources_current, read_answer

    refs = [row['answer_ref'] for row in record.resolution_params['rewrite_choice']['answers']
            if row['answer_ref']['answer_id'] == selected]
    if len(refs) != 1:
        return False
    try:
        return answer_sources_current(loop, read_answer(loop.session_id, refs[0])['source_snapshot'])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def authorize_confirmed_rewrite(loop, record):
    """Resolve a durable choice into the same one-shot exact rewrite permission."""
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.agent.confirmation.runtime import confirmation_reference
    from data_agent.agent.execution_authorization import authorize_once, require_resolved_reference
    from .turns import current_request_message

    binding = record.resolution_params['rewrite_choice']
    if (record.status != ConfirmationStatus.RESOLVED or not rewrite_choice_is_current(loop.context, record)
            or current_request_message(loop.session_id, loop.messages).get('request_id') != binding['request_id']):
        raise ContractError('execution_reference_unresolved', '同名原答尚未取得本次有效选择。')
    refs = [row['answer_ref'] for row in binding['answers'] if row['answer_ref']['answer_id'] == record.response]
    if len(refs) != 1:
        raise ContractError('execution_reference_unresolved', '确认回答未选中本次提供的准确原答。')
    proposal = {'answer_ref': refs[0], 'scope': binding['scope'], 'audience': binding['audience']}
    confirmed = confirmation_reference(record)
    authorize_once(loop, rewrite=proposal, confirmation={key: confirmed[key] for key in (
        'confirmation_id', 'response_id', 'record_version', 'response')})
    require_resolved_reference(loop, refs[0], arguments=proposal)
    loop._prompt_cache_dirty = True


def build_view(answer, scope):
    """Project saved render identities, never match prose to equal numbers."""
    from .answer_references import build_reference_catalog, terminal_reference_catalog, reference_slots
    if scope not in {'turn', 'session'}:
        raise ContractError('answer_source_scope', '原答读取范围须为turn或session。')
    claims = {c['id']: c for c in answer['source_snapshot']['claims']}
    rendered = set()
    quantities = set()
    parts = []
    for trace in accepted_render_rows(answer, visible=True):
        if trace['kind'] == 'claim':
            rendered.add(trace['ref'])
        bindings = trace.get('host_bindings', [])
        for binding in bindings:
            proof = binding.get('proof', {})
            if proof.get('claim_id') in claims and 'path' in proof:
                quantities.add((proof['claim_id'], encode(proof['path'])))
        parts.append({k: deepcopy(trace[k]) for k in ('kind', 'ref', 'start', 'end') if k in trace})
    ids = rendered | {cid for cid, _ in quantities}
    catalog = build_reference_catalog([claims[cid] for cid in sorted(ids)])
    catalog = {ref: row for ref, row in catalog.items() if row.get('claim_id') in rendered
               or (row.get('claim_id'), encode(row.get('path'))) in quantities}
    operands = terminal_reference_catalog(catalog)
    slots = reference_slots(operands)
    view = {'schema': VIEW, 'answer_id': answer['answer_id'], 'scope': scope,
            'content_sha256': answer['content_sha256'], 'body': answer['body'],
            'parts': parts, 'answer_references': {slot: operands[ref] for slot, ref in slots.items()},
            'claims': [{k: public_claim_target(c[k]) if k == 'target' else deepcopy(c[k])
                        for k in ('id', 'label', 'value', 'unit', 'scope', 'target', 'limitations')}
                       for cid, c in claims.items() if cid in ids],
            'products': [{k: row[k] for k in ('kind', 'ref')} for row in parts
                         if row['kind'] in {'claim', 'artifact', 'effect'}]}
    return view, catalog


def source_page(context, path, *, expected_sha256, source_answer, scope, offset, max_chars, limit):
    """Rebuild exact public bytes, also used by historical receipt verification.

    Actual dispatch separately qualifies its offered slot through RequestFrame;
    a historical read receipt itself grants neither data access nor fact trust.
    """
    from .runtime import read_answer
    refs = [r for r in context.analysis_state.accepted_answers
            if r['path'] == path and r['sha256'].removeprefix('sha256:') == expected_sha256.removeprefix('sha256:')]
    if len(refs) != 1 or not source_answer:
        raise ContractError('answer_source_identity', '来源视图须绑定准确登记原答、原SHA及已提供槽。')
    answer = read_answer(context.session_id, refs[0])
    view, _ = build_view(answer, scope)
    text = encode(view)
    if type(offset) is not int or not 0 <= offset <= len(text):
        raise ValueError('offset exceeds source view')
    if type(max_chars) is not int or not 1 <= max_chars <= 2000:
        raise ValueError('max_chars must be 1 to 2000')
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError('limit must be a positive integer or null')
    content = text[offset:offset + max_chars]
    if limit is not None:
        content = ''.join(content.splitlines(keepends=True)[:limit])
    end = offset + len(content)
    return {'schema_version': PAGE, 'path': path, 'sha256': refs[0]['sha256'].removeprefix('sha256:'),
            'answer_id': answer['answer_id'], 'scope': scope, 'view_sha256': digest(text),
            'content_sha256': answer['content_sha256'], 'offset': offset, 'end_offset': end,
            'next_offset': end if end < len(text) else None, 'total_chars': len(text),
            'total_bytes': len(text.encode('utf-8')), 'returned_chars': len(content),
            'content': content, 'limit': limit, 'max_chars': max_chars,
            'text_view': '准确公开来源视图；SHA绑定私有原件，view_sha256另绑定完整视图；offset按Unicode字符计算。'}


def inherited_source_read(loop, frame, root, arguments):
    """Bind a continuation page to the accepted answer or its exact receipt."""
    if not frame or not isinstance(arguments, dict):
        return False
    transition = root.get('business_request', {})
    if transition.get('action') != 'continue_analysis':
        return False
    view = json.loads(frame.view_json)
    completion = view.get('business_completion', {})
    owner = transition['owner_id']
    slot = arguments.get('source_answer')
    answer = view.get('answer_slots', {}).get(slot)
    detail = view.get('answer_details', {}).get(slot, {})
    anchors = {item['answer_id'] for item in completion.get('inherited_prior', [])
               if item['requirement_id'] == owner and item['status'] == 'answered'}
    checksum = arguments.get('expected_sha256')
    if (completion.get('business_requirement_id') != owner or len(anchors) != 1
            or not isinstance(checksum, str) or not checksum):
        return False
    checksum = checksum.removeprefix('sha256:')
    if arguments.get('view') == MODE:
        return (anchors == {answer}
            and answer is not None and detail.get('path') == arguments.get('path')
            and detail.get('expected_sha256') == checksum
            and arguments.get('scope','turn') in detail.get('source_view', {}).get('scopes', ()))
    if arguments.get('view', 'raw') != 'raw':
        return False
    from .runtime import read_answer
    refs = [ref for ref in loop.context.analysis_state.accepted_answers if ref['answer_id'] in anchors]
    if len(refs) != 1:
        return False
    if arguments.get('path') == refs[0]['path']:
        return checksum == refs[0]['sha256'].removeprefix('sha256:')
    original = read_answer(loop.session_id, refs[0])
    rendered = {row['ref'] for row in accepted_render_rows(original, {'claim'}) if owner in row['requirement_ids']}
    receipt_ids = {proof['receipt_id'] for claim in original['source_snapshot']['claims'] if claim['id'] in rendered
                   for proof in claim['basis_refs']}
    return any(r['id'] in receipt_ids and r.get('detail_ref', {}).get('path') == arguments.get('path')
               and r['detail_ref']['sha256'].removeprefix('sha256:') == checksum
               for r in loop.context.analysis_state.tool_receipts)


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
        frame.answer_baseline(loop, arguments['source_answer'], with_products=True)


def _page(content):
    try:
        row = json.JSONDecoder().raw_decode(content)[0]
        return row if isinstance(row, dict) and row.get('schema_version') in {PAGE, 'file_page.v1'} else None
    except (ValueError, TypeError):
        return None


def _request_id(loop):
    from .turns import current_request_message
    return current_request_message(loop.session_id, loop.messages).get('request_id', '')


def source_delivery_checkpoint(loop, request_id=None):
    """Index original closed requests in the existing meta checkpoint only."""
    from data_agent.session.history import _read_meta_file, _session_dir
    request_id = _request_id(loop) if request_id is None else request_id
    cached = getattr(loop, '_source_delivery', None)
    if not isinstance(cached, dict) or cached.get('request_id') != request_id:
        value = _read_meta_file(_session_dir(loop.session_id)).get('source_delivery', {})
        if (not isinstance(value, dict) or set(value) != {'schema', 'request_id', 'requests'}
                or value.get('schema') != 'source_delivery_checkpoint.v1'
                or value.get('request_id') != request_id or not isinstance(value.get('requests'), list)):
            value = {'schema': 'source_delivery_checkpoint.v1', 'request_id': request_id, 'requests': []}
        loop._source_delivery = deepcopy(value)
    return deepcopy(loop._source_delivery)


def _closed_requests(loop, request_id):
    from data_agent.config import get_config
    state = source_delivery_checkpoint(loop, request_id)
    root = get_config().sessions_resolved / loop.session_id
    for reference in state['requests']:
        try:
            if not isinstance(reference, dict) or set(reference) != {'path', 'sha256'}:
                continue
            sha = reference['sha256']
            expected = 'tool_outputs/provided_source_' + sha.removeprefix('sha256:') + '.json'
            if reference['path'] != expected or len(sha) != 71 or not sha.startswith('sha256:'):
                continue
            path = root / expected
            if not path.resolve().is_relative_to((root / 'tool_outputs').resolve()):
                continue
            raw = path.read_bytes()
            if digest(raw.decode('utf-8')) != sha:
                continue
            proof = json.loads(raw)
            if (proof.get('schema') == 'provided_source_request.v1' and proof.get('request_id') == request_id
                    and proof.get('response_closed') is True and isinstance(proof.get('request', {}).get('messages'), list)):
                yield proof['request']
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue  # no original request proof, no provided-page authority


def provided_outputs(loop, request_id=None):
    """Current-request transport frontier, reconstructed from original proof."""
    request_id = _request_id(loop) if request_id is None else request_id
    cached = getattr(loop, '_provided_tool_outputs', {})
    outputs = set(cached.get('outputs', ())) if cached.get('request_id') == request_id else set()
    for request in _closed_requests(loop, request_id):
        outputs.update(_provided_output_keys(request))
    return outputs


def _provided_output_keys(request):
    return {(m.get('tool_call_id'), digest(m['content']).removeprefix('sha256:'))
            for m in request['messages'] if m.get('role') == 'tool' and isinstance(m.get('content'), str)}


def record_provided(loop, frame, request):
    """After full response/frame closure; never edit canonical messages."""
    from data_agent.config import get_config
    from data_agent.session.history import _read_meta_file
    from data_agent.utils.atomic_files import write_bytes_atomic
    cached = getattr(loop, '_provided_tool_outputs', {})
    if cached.get('request_id') != frame.request_id:
        cached = loop._provided_tool_outputs = {'request_id': frame.request_id, 'outputs': set()}
    cached['outputs'].update(_provided_output_keys(request))
    if not any(m.get('role') == 'tool' and _page(m.get('content')) for m in request['messages']):
        return
    proof = {'schema': 'provided_source_request.v1', 'request_id': frame.request_id,
             'turn_id': frame.turn_id, 'history_digest': frame.history_digest,
             'sources_json': frame.sources_json, 'response_closed': True, 'request': request}
    raw = encode(proof).encode('utf-8')
    sha = digest(raw.decode('utf-8'))
    relative = 'tool_outputs/provided_source_' + sha.removeprefix('sha256:') + '.json'
    root = get_config().sessions_resolved / loop.session_id
    state = source_delivery_checkpoint(loop, frame.request_id)
    reference = {'path': relative, 'sha256': sha}
    if reference not in state['requests']:
        state['requests'].append(reference)
    try:
        with loop._tool_lock:
            (root / 'tool_outputs').mkdir(parents=True, exist_ok=True)
            write_bytes_atomic(root / relative, raw)
            meta = _read_meta_file(root)
            if not meta and (root / 'meta.json').exists():
                raise ValueError('Existing session metadata is unavailable')
            write_bytes_atomic(root / 'meta.json', encode(dict(meta, source_delivery=state)).encode('utf-8'))
            loop._source_delivery = state
    except (OSError, ValueError, TypeError) as exc:
        raise ContractError('source_delivery_checkpoint', '闭合请求的读取证明未能可靠保存。') from exc


def complete_reads(loop, request_id):
    """Receipt pages intersect actual outgoing or exact closed request pages.

    Pending pages belong to the outgoing frame; only that frame's validated
    response can use them. The meta index never proves a page by itself.
    """
    from .facts import load_receipt_result
    roots = {r['id'] for r in loop.context.analysis_state.answer_requirements
             if r.get('source_message_ref') == request_id}
    receipts = [r for r in loop.context.analysis_state.tool_receipts
                if r['tool_name'] == 'read_file' and r.get('request_requirement_id') in roots]
    if not receipts:
        return set()
    pages = {}
    requests = list(_closed_requests(loop, request_id))
    requests.append({'messages': loop._provider_messages() or []})
    for request in requests:
        for message in request['messages']:
            page = _page(message.get('content')) if message.get('role') == 'tool' else None
            if page is not None:
                pages.setdefault(message.get('tool_call_id'), set()).add(encode(page))
    spans = {}
    for receipt in receipts:
        try:
            candidates = pages.get(receipt['tool_call_id'], ())
            if not candidates or not receipt['arguments'].get('expected_sha256'):
                continue
            _, _, result, _ = load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])
            if encode(result) not in candidates:
                continue
            if result.get('schema_version') == PAGE:
                key = (result['path'], result['sha256'], result['scope'], result['view_sha256'])
            elif result.get('schema_version') == 'file_page.v1':
                key = (result['path'], result['sha256'], 'raw', '')
            else:
                continue
            spans.setdefault(key, []).append((result['offset'], result['end_offset'], result['total_chars']))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    complete = set()
    for key, ranges in spans.items():
        totals = {r[2] for r in ranges}
        if len(totals) != 1:
            continue
        end = 0
        for start, stop, _ in sorted(ranges):
            if start > end:
                break
            end = max(end, stop)
        if end == next(iter(totals)):
            complete.add(key)
    return complete


def source_context(loop, complete, canonical_claims, read, *, rewrite=None):
    """Use verified presentation operands from exact reads or a C14-selected rewrite."""
    from .runtime import _baseline_expected_views, answer_sources_current
    claims, catalogs, selections, read_paths = {}, {}, [], set()
    sources = [(*source, False) for source in sorted(complete)]
    material = None
    if rewrite:
        ref = rewrite['answer_ref']
        sources.append((ref['path'], ref['sha256'].removeprefix('sha256:'), rewrite['scope'], '', True))
    for path, sha, scope, view_sha, selected_rewrite in sources:
        refs = [r for r in loop.context.analysis_state.accepted_answers
                if r['path'] == path and r['sha256'].removeprefix('sha256:') == sha]
        if len(refs) != 1:
            if scope == 'raw':
                read_paths.add((path, sha))
            continue  # ordinary files are not answer-source authority
        answer = read(refs[0])
        if answer is None:
            raise ContractError('answer_source_changed', '完整读取所指的原答当前不可核。')
        view, catalog = build_view(answer, 'turn' if scope == 'raw' else scope)
        actual_sha = digest(encode(view))
        if not selected_rewrite and scope != 'raw' and actual_sha != view_sha:
            raise ContractError('answer_source_changed', '来源视图与完整读取证明不一致。')
        if not answer_sources_current(loop, answer['source_snapshot']):
            continue  # The closed read is still historical; it offers no current operands.
        expected = _baseline_expected_views(loop, refs[0], answer=answer)['claim']
        ids = {row['claim_id'] for row in catalog.values() if row.get('claim_id')}
        if any(cid not in expected or canonical_claims.get(cid) != expected[cid]
               for cid in ids):
            continue  # Qualify the entire read before publishing any of its context.
        claims.update((cid, expected[cid]) for cid in ids)
        for ref, operand in catalog.items():
            if ref in catalogs and catalogs[ref] != operand:
                raise ContractError('answer_source_conflict', '所选原答的同一数量身份发生冲突。')
            catalogs[ref] = operand
        selections.append({'answer_id': answer['answer_id'], 'scope': scope,
                           'answer_ref': refs[0], 'view_sha256': actual_sha})
        if selected_rewrite:
            selections[-1]['authorization'] = 'rewrite_selection'
            material = {'answer_id': answer['answer_id'], 'scope': scope, 'audience': rewrite['audience'],
                        'body': view['body'], 'outcomes': deepcopy(answer['requirement_outcomes'])}
        if scope == 'raw':
            read_paths.add((path, sha))
    return selections, claims, catalogs, read_paths, material
