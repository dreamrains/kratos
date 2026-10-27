"""Fixed semantic decisions use the same typed return as the real client.

This helper supplies no semantic oracle and accepts no historical envelope.
"""
from data_agent.agent.publication.audit import admit_review
from data_agent.agent.publication.contracts import encode
from data_agent.llm.client import Response,ToolCall


def response(document):
    return Response(tool_calls=[ToolCall('review','submit_review',document,raw_arguments=encode(document))])


def document(request, decisions):
    """Construct current fixture output explicitly; bind never migrates responses."""
    from copy import deepcopy
    from data_agent.agent.publication.audit import coverage_slots,decision_slots,reference_slots
    requests = {p['part_id']:slot for slot,p in coverage_slots(request).items()}
    parts = {p['part_id']:slot for slot,p in decision_slots(request).items()}
    references={ref:slot for slot,ref in reference_slots(request).items()}
    def selected(refs):return {references.get(ref,ref):True for ref in refs}
    coverage, fragments = {}, {}
    for value in decisions:
        row = deepcopy(value)
        pid=row.pop('part_id')
        row['evidence_refs']=selected(row['evidence_refs'])
        for check in row.get('obligation_checks',[]):check['support_refs']=selected(check['support_refs'])
        if pid in requests:
            coverage[requests[pid]] = row
        else:
            fragments[parts.get(pid,pid)]=row
    return {'decisions':fragments,'coverage':coverage}


def bind(request, document):
    return admit_review(request,response(document))


def sdk_response(request, decisions):
    """Authored raw SDK return for tests of the real LLMClient boundary."""
    from types import SimpleNamespace as NS
    call=NS(id='review',type='function',function=NS(name='submit_review',arguments=encode(document(request,decisions))))
    return NS(choices=[NS(message=NS(content='',tool_calls=[call],reasoning_content=''),finish_reason='tool_calls')],usage=None)
