"""Finite authors submit exact source and expression in the same terminal."""
from copy import deepcopy
from data_agent.llm.client import Response, ToolCall


def rewrite_response(view, *, source_answer, audience, scope, content, call_id):
    material = view.get('rewrite_material') or view.get('answer_materials', {}).get(source_answer)
    assert material is not None and material['answer_id'] == view['answer_slots'][source_answer]
    return Response(tool_calls=[ToolCall(call_id, 'submit_answer', {
        'source_answer': source_answer, 'audience': audience, 'scope': scope,
        'content': deepcopy(content)})])
