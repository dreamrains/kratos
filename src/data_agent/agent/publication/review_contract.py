"""Host literal and correction validation shared by current and historical readers."""

from data_agent.agent.publication.contracts import ContractError


from data_agent.agent.publication.contracts import ContractError

AUDIT_REQUEST_SCHEMA = "publication_audit_request.v13"

MAX_AUDIT_BYTES = 64_000  # Response parser bound; request capacity is enforced by LLMClient.

MAX_REASON_CHARS = MAX_AUDIT_BYTES

AUDIT_CHANNEL = 'submit_review'

RETURN_FIELDS = frozenset({'command', 'decisions'})

AGGREGATE_KINDS = frozenset({'request', 'style', 'constraint'})

def decision_slots(request):
    return {'part_'+str(i):p for i,p in enumerate(request['parts'])}

def _failed(fallback, exc, path):
    code = getattr(exc, 'code', 'audit_transport')
    reason = str(exc) if isinstance(exc,ContractError) else '审核传输失败：'+type(exc).__name__
    return {**fallback, 'issue':{'code':code,'reason':reason,'path':path,'phase':'audit'}}


PROTOCOL = 'open_content_review.verdict.v2'
