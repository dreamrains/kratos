"""Exact public old-answer reads, with private proofs owned by the host.

No new fact store or execution permission. Views are deterministic projections
of the existing canonical answer; delivery evidence lives on original messages.
"""
from copy import deepcopy
import json

from .contracts import ContractError, digest, encode, public_claim_target

MODE = 'accepted_answer'
PAGE = 'accepted_answer_source_page.v1'
VIEW = 'accepted_answer_source_view.v1'


def build_view(answer, scope):
    """Project saved render identities, never match prose to equal numbers."""
    from .answer_references import build_reference_catalog, terminal_reference_catalog, reference_slots
    if scope not in {'turn', 'session'}:
        raise ContractError('answer_source_scope', '原答读取范围须为turn或session。')
    claims = {c['id']: c for c in answer['source_snapshot']['claims']}
    rendered = set()
    quantities = set()
    parts = []
    for trace in answer['render_trace']:
        if trace['disposition'] != 'accepted' or not trace.get('rendered_text'):
            continue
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
            'products': [{'kind': t['kind'], 'ref': t['ref']} for t in answer['render_trace']
                         if t['disposition'] == 'accepted' and t.get('rendered_text')
                         and t['kind'] in {'claim', 'artifact', 'effect'}]}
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


def record_provided(loop, frame, request):
    """Called only after a full response has closed and its frame validated."""
    import hashlib
    delivered = {m['tool_call_id']: m['content'] for m in request['messages'] if m.get('role') == 'tool'}
    for message in loop.messages:
        content = message.get('content')
        if message.get('role') == 'tool' and delivered.get(message.get('tool_call_id')) == content:
            message['_provided_content_sha256'] = hashlib.sha256(content.encode('utf-8')).hexdigest()
    pages = {m['tool_call_id']: m['content'] for m in request['messages']
             if m.get('role') == 'tool' and _page(m.get('content'))}
    if not pages:
        return
    from data_agent.config import get_config
    from data_agent.utils.atomic_files import write_bytes_atomic
    proof = {'schema': 'provided_source_request.v1', 'request_id': frame.request_id,
             'turn_id': frame.turn_id, 'history_digest': frame.history_digest,
             'sources_json': frame.sources_json, 'response_closed': True, 'request': request}
    raw = encode(proof).encode('utf-8')
    sha = digest(raw.decode('utf-8'))
    relative = 'tool_outputs/provided_source_' + sha.removeprefix('sha256:') + '.json'
    path = get_config().sessions_resolved / loop.session_id / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    write_bytes_atomic(path, raw)
    for message in loop.messages:
        if message.get('role') == 'tool' and pages.get(message.get('tool_call_id')) == message.get('content'):
            message['_source_provided'] = {'path': relative, 'sha256': sha,
                                          'request_id': frame.request_id,
                                          'content_sha256': digest(message['content'])}


def complete_reads(loop, request_id):
    """Validated receipts intersect actual outgoing/closed request pages.

    Pending pages may be offered in the current frame. They cannot be admitted
    until that same frame's response has closed. Compacted old pages require
    the saved exact closed request, never a marker or execution receipt alone.
    """
    from data_agent.config import get_config
    from .facts import load_receipt_result
    from data_agent.session.artifact_paths import resolve_reference
    roots = {r['id'] for r in loop.context.analysis_state.answer_requirements
             if r.get('source_message_ref') == request_id}
    receipts = {r['tool_call_id']: r for r in loop.context.analysis_state.tool_receipts
                if r['tool_name'] == 'read_file' and r.get('request_requirement_id') in roots}
    if not receipts:
        return set()
    actual = {m.get('tool_call_id'): m.get('content') for m in loop._provider_messages() or []
              if m.get('role') == 'tool'}
    spans = {}
    for message in loop.messages:
        call = message.get('tool_call_id')
        if message.get('role') != 'tool' or call not in receipts:
            continue
        receipt = receipts[call]
        try:
            _, _, result, _ = load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])
            content = actual.get(call)
            page = _page(content)
            if page != result:
                marker = message.get('_source_provided', {})
                if marker.get('request_id') != request_id:
                    continue
                path = resolve_reference(marker['path'], project=get_config().project_resolved,
                    sessions=get_config().sessions_resolved, session_id=loop.session_id)
                raw = path.read_bytes()
                if digest(raw.decode('utf-8')) != marker['sha256']:
                    continue
                proof = json.loads(raw)
                if (proof.get('schema') != 'provided_source_request.v1' or proof.get('request_id') != request_id
                        or proof.get('response_closed') is not True):
                    continue
                candidates = [m['content'] for m in proof['request']['messages']
                              if m.get('role') == 'tool' and m.get('tool_call_id') == call]
                if len(candidates) != 1 or digest(candidates[0]) != marker['content_sha256']:
                    continue
                page = _page(candidates[0])
            if page != result or not receipt['arguments'].get('expected_sha256'):
                continue
            if page.get('schema_version') == PAGE:
                key = (page['path'], page['sha256'], page['scope'], page['view_sha256'])
            elif page.get('schema_version') == 'file_page.v1':
                key = (page['path'], page['sha256'], 'raw', '')
            else:
                continue
            spans.setdefault(key, []).append((page['offset'], page['end_offset'], page['total_chars']))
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


def source_context(loop, request_id, canonical_products):
    """Presentation-only operands from deliberately and completely read AA."""
    from .runtime import read_answer, _baseline_expected_views
    products = {kind: {} for kind in ('claim', 'artifact', 'effect')}
    catalogs = {}
    selections = []
    complete = complete_reads(loop, request_id)
    for path, sha, scope, view_sha in sorted(complete):
        refs = [r for r in loop.context.analysis_state.accepted_answers
                if r['path'] == path and r['sha256'].removeprefix('sha256:') == sha]
        if len(refs) != 1:
            continue  # ordinary files are not answer-source authority
        answer = read_answer(loop.session_id, refs[0])
        view, catalog = build_view(answer, 'turn' if scope == 'raw' else scope)
        if scope != 'raw' and digest(encode(view)) != view_sha:
            raise ContractError('answer_source_changed', '来源视图与完整读取证明不一致。')
        _, expected = _baseline_expected_views(loop, refs[0])
        ids = {row['claim_id'] for row in catalog.values() if row.get('claim_id')}
        for cid in ids:
            claim = expected['claim'].get(cid)
            if claim is None or canonical_products['claim'].get(cid) != claim:
                raise ContractError('stale_answer_source', '原数量来源、版本或方法资格不能重新核定。')
            products['claim'][cid] = claim
        for ref, operand in catalog.items():
            if ref in catalogs and catalogs[ref] != operand:
                raise ContractError('answer_source_conflict', '所选原答的同一数量身份发生冲突。')
            catalogs[ref] = operand
        selections.append({'answer_id': answer['answer_id'], 'scope': scope,
                           'answer_ref': refs[0], 'view_sha256': digest(encode(view))})
    return selections, products, catalogs, {(path, sha) for path, sha, scope, _ in complete if scope == 'raw'}
