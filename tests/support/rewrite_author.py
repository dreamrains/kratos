"""Finite authors re-express an exact source answer in the same terminal Markdown."""
from copy import deepcopy
from data_agent.llm.client import Response, ToolCall


def read_first(view):
    """Read the one offered old answer completely before a rewrite of it.

    A registered rewrite (rewrite_material) and a read that already carries its
    products need no further page; otherwise the offered slot is read in full.
    """
    source_answer = next(iter(view['answer_slots']))
    if view.get('rewrite_material') or any(row.get('read_source')
                                            for row in view.get('product_slots', {}).values()):
        return None
    detail = view['answer_details'][source_answer]
    return Response(tool_calls=[ToolCall('read_old_answer', 'read_file', {
        'path': detail['path'], 'expected_sha256': detail['expected_sha256'],
        'view': 'accepted_answer', 'source_answer': source_answer, 'scope': 'turn',
        'offset': 0, 'max_chars': 2000})])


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
    kept = [slot for slot, row in view.get('product_slots', {}).items()
            if row.get('read_source') and view['answer_slots'][source_answer] in row.get('accepted_answer_ids', ())]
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
