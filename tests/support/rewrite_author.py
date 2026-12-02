"""Finite authors re-express an exact source answer in the same terminal Markdown."""
import json
from copy import deepcopy
from data_agent.llm.client import Response, ToolCall


def _read_pages(messages, detail):
    """The accepted-answer source pages of one exact file already in the request, in offset order."""
    pages = []
    for message in messages:
        if message.get('role') != 'tool':
            continue
        try:
            page = json.JSONDecoder().raw_decode(message.get('content', ''))[0]
        except (ValueError, TypeError):
            continue
        if (isinstance(page, dict) and page.get('schema_version') == 'accepted_answer_source_page.v1'
                and page.get('path') == detail['path'] and page.get('sha256') == detail['expected_sha256']):
            pages.append(page)
    # Every page still visible in the request (compaction may have removed earlier ones).
    return sorted(pages, key=lambda page: page['offset'])


def read_first(view, messages, *, source_answer=None):
    """Read the one offered old answer completely before a rewrite of it.

    A registered rewrite (rewrite_material) and a read that already carries its
    products need no further page. Otherwise the offered slot is paged through
    read_file: the continuation offset comes from the latest visible page's
    next_offset, and completeness from the host's read_answer_sources (earlier
    pages may already be compacted out of the request). A refused read is not
    retried: a productless old answer exposes nothing after its read, and
    re-issuing reads spun the turn to the round cap.
    """
    if source_answer is None:
        source_answer = next(iter(view['answer_slots']))
    answer_id = view['answer_slots'][source_answer]
    if ((view.get('rewrite_material') or {}).get('answer_id') == answer_id
            or any(row.get('read_source') and answer_id in row.get('accepted_answer_ids', ())
                   for row in view.get('product_slots', {}).values())
            or answer_id in {row.get('answer_id') for row in view.get('read_answer_sources', ())}):
        return None
    detail = view['answer_details'][source_answer]
    start = max((i for i, message in enumerate(messages) if message.get('role') == 'user'), default=0)
    turn_messages = messages[start:]
    pages = _read_pages(turn_messages, detail)
    if pages:
        latest = pages[-1]
        if latest.get('next_offset') is None:
            return None  # the last page was read; the host exposes the products, or the answer has none
        offset = latest['next_offset']
    else:
        for message in turn_messages:
            for call in message.get('tool_calls', ()):
                function = call.get('function', {})
                if function.get('name') != 'read_file':
                    continue
                args = function.get('arguments', {})
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        continue
                if (isinstance(args, dict) and args.get('path') == detail['path']
                        and args.get('expected_sha256') == detail['expected_sha256']):
                    return None  # a refused read of this exact version in this turn
        offset = 0
    return Response(tool_calls=[ToolCall('read_old_answer', 'read_file', {
        'path': detail['path'], 'expected_sha256': detail['expected_sha256'],
        'view': 'accepted_answer', 'source_answer': source_answer, 'scope': 'turn',
        'offset': offset, 'max_chars': 2000})])


def rewrite_response(view, *, source_answer, audience, scope, content, call_id):
    """Frozen Markdown for a rewrite of ``source_answer``.

    The author names no source answer on the wire: the identity is carried by
    the exact products of that answer which the Markdown binds. The retired
    ``audience`` and ``scope`` intents have no carrier; the host keeps the
    registered presentation preference.
    """
    from tests.support.markdown_emitter import markdown_from_typed
    material = view.get('rewrite_material') or view.get('answer_materials', {}).get(source_answer)
    assert material is not None and material['answer_id'] == view['answer_slots'][source_answer]
    # Every slot that carries the answer's identity: the read carrier's slots, and the same
    # answer's products this request already offers as carried (prior) deliveries.
    # The refs the old answer published are listed in its material (claims), so the author keeps
    # them whether the host offers them as read carriers, carried deliveries or the still-active
    # business's own products.
    published = {claim['id'] for claim in material.get('claims', ())}
    kept = [slot for slot, row in view.get('product_slots', {}).items()
            if view['answer_slots'][source_answer] in row.get('accepted_answer_ids', ())
            or row.get('ref') in published]
    return Response(text=markdown_from_typed(
        {'content': deepcopy(content) + [{'product': slot} for slot in kept], 'products': []}))


def supplied_material(view, messages, source_answer):
    """Read only exact source bytes supplied in this actual SDK request."""
    from data_agent.agent.publication.contracts import digest
    material = deepcopy(view.get('rewrite_material') or view['answer_materials'][source_answer])
    assert material['answer_id'] == view['answer_slots'][source_answer]
    if 'body' not in material:
        # Native clients receive system as a separate argument. SDK adapters
        # may include it as the first message; the host index excludes system.
        history = list(messages)
        if history and history[0].get('role')=='system' and '</accepted_answer_contract>\n' in history[0].get('content',''):
            history=history[1:]
        message = history[material['body_in_history']]
        assert message['role'] == 'assistant'
        material['body'] = message['content']
    assert digest(material['body']) == material.get('body_sha256', digest(material['body']))
    return material
