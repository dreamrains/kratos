"""One current selection-then-submission shape for finite rewrite authors."""
from copy import deepcopy

from data_agent.llm.client import Response, ToolCall


def rewrite_response(view, *, source_answer, audience, scope, content, call_id):
    material=view.get('rewrite_material')
    if material is None:
        name='rewrite_answer'
        arguments={'source_answer':source_answer,'audience':audience,'scope':scope}
    else:
        assert material['answer_id']==view['answer_slots'][source_answer]
        assert material['audience']==audience and material['scope']==scope
        name='submit_answer'
        arguments={'content':deepcopy(content)}
        call_id=call_id+'_submit'
    return Response(tool_calls=[ToolCall(call_id,name,arguments)])
