"""Web presentation of stable references in the canonical accepted reply."""

from urllib.parse import quote, urlencode

from data_agent.agent.publication.accepted_answers import public_answer_access, read_answer
from data_agent.agent.publication.renderer import accepted_render_rows
from data_agent.session.public_messages import accepted_artifacts, public_reply, reply_original


def tool_delivery_summary(summary, files, session_id):
    """Present the execution owner's verified file references as Web download links."""
    links = []
    for file in files:
        path = quote(file['path'], safe='/')
        query = urlencode({'session_id': session_id, 'receipt_id': file['receipt_id']})
        label = file['label'].replace('\\', '\\\\').replace('[', '\\[').replace(']', '\\]')
        links.append(f'[{label}](/api/files/{path}?{query})')
    return '\n\n'.join([summary, *links])


def accepted_reply_presentation(reply, session_id, public_replies=None):
    """Use the original access checks and the exact accepted body offsets."""
    if not (reply.get('answer_ref') or reply.get('inherited_answer_ref')):
        return [], []
    try:
        owner, reference = reply_original(reply, session_id)
        answer = read_answer(owner, reference)
        body, restricted = public_answer_access(answer)
        if body != reply.get('content'):
            return [], []
        parts = (public_answer_access(answer, evidence=True)['parts'] if restricted else
                 accepted_render_rows(answer, {'artifact', 'continuation'}, visible=True))
    except (OSError, ValueError, KeyError, TypeError):
        return [], []
    artifacts = accepted_artifacts(reply, session_id, answer=answer)
    if owner != session_id:
        query = urlencode({'session_id': session_id, 'reply_id': reply['reply_id']})
        artifacts = [dict(artifact, reply_query=query) for artifact in artifacts]
    by_artifact = {artifact['id'] for artifact in artifacts}
    placements = []
    for part in parts:
        location = {'start': part['start'], 'end': part['end']}
        if part['kind'] == 'artifact' and part['ref'] in by_artifact:
            # Archived Markdown links already occupy this position. They
            # remain readable against the same verified file identity.
            if '](/api/files/' not in body[part['start']:part['end']]:
                placements.append(dict(location, artifact_id=part['ref']))
        elif part['kind'] == 'continuation' and part.get('reply_id'):
            candidates = (public_replies if public_replies is not None else
                          [public_reply(session_id, part["reply_id"])])
            matches = [row for row in candidates if row.get('reply_id') == part['reply_id']
                       and (row.get('answer_ref') or row.get('inherited_answer_ref'))
                       and reply_original(row, session_id) == (owner, part.get('answer_ref'))
                       and row.get('source_access') != 'restricted']
            if len(matches) == 1:
                placements.append(dict(location, reply_id=part['reply_id']))
    return artifacts, placements
