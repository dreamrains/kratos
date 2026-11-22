"""Finite authors submit exact source and expression in the same terminal."""
from copy import deepcopy
from data_agent.llm.client import Response, ToolCall


def rewrite_response(view, *, source_answer, audience, scope, content, call_id):
    material = view.get('rewrite_material') or view.get('answer_materials', {}).get(source_answer)
    assert material is not None and material['answer_id'] == view['answer_slots'][source_answer]
    return Response(tool_calls=[ToolCall(call_id, 'submit_answer', {
        'source_answer': source_answer, 'audience': audience, 'scope': scope,
        'content': deepcopy(content)})])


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
