"""Fixed current-verdict authors and the real admission boundary.

No semantic oracle, source selection or coverage proof is supplied here.
Captured historical documents are read-only data, never executable decisions.
"""
from data_agent.agent.publication.audit import review_frame,review_parts,admit_review
from data_agent.agent.publication.contracts import encode
from data_agent.llm.client import Response


def response(value):
    return Response(text=encode(value))


def submitted_text_part(request):
    """Locate the single submitted text, keeping every captured review part."""
    parts=request['parts']
    rows=[row for row in (parts.values() if isinstance(parts,dict) else parts)
          if row['kind']=='text' and not row.get('presentation_position')]
    assert len(rows)==1,rows
    return rows[0]


def document(request, decisions):
    """Render explicit fixture business verdicts on their current slots.

    Fixture metadata is not a model wire. Deliberately malformed model-field
    tests submit their raw document to bind without this author. Unknown and
    duplicate identities stay invalid instead of disappearing.
    """
    from data_agent.agent.publication.review_contract import decision_slots
    from tests.support.review_contract_author import live_verdict,segment_verdict
    if not live_verdict(request):
        raise ValueError('Historical review requests are read-only; author a current scoped request.')
    if isinstance(request.get('parts'), dict):
        # Scoped verdict.v2: the part ids are the decision slots; only the
        # return-contract fields for each slot are authored.
        rows = {}
        for row in decisions:
            slot = row['part_id']
            part = request['parts'].get(slot, {})
            allowed = set()
            for shape in part.get('return_contract', {}).values():
                allowed |= set(shape.get('required', [])) | set(shape.get('optional', []))
            verdict = segment_verdict(row)
            verdict = {key: value for key, value in verdict.items() if key in allowed}
            rows[slot] = verdict
        return {'command':'submit_review','decisions':rows}
    parts={part['part_id']:slot for slot,part in decision_slots(request).items()}
    rows={}
    for row in decisions:
        slot=parts.get(row['part_id'],row['part_id'])
        original=next((part for part in request['parts'] if part['part_id']==row['part_id']),None)
        if original is not None and original['kind']=='request' and row['part_id'] not in parts:
            continue  # Host-settled duties are not SDK verdict slots.
        verdict=segment_verdict(row)
        rows[slot]=[rows[slot],verdict] if slot in rows else verdict
    return {'command':'submit_review','decisions':rows}


def bind(request, document):
    from data_agent.llm.client import bind_request_purpose,bind_request_frame
    frame=review_frame(request)
    with bind_request_purpose('publication_review'),bind_request_frame(frame):
        returned=response(document)
    return admit_review(request,returned,expected_frame=frame)


def sdk_response(request, decisions):
    """Authored JSON-mode SDK body, never a manufactured tool call."""
    from types import SimpleNamespace as NS
    return NS(choices=[NS(message=NS(content=encode(document(request,decisions)),
        tool_calls=[],reasoning_content=''),finish_reason='stop')],usage=None)
