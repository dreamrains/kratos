"""Associate a registered accepted reply with its canonical original request."""
from collections import Counter, defaultdict
from typing import NamedTuple

from data_agent.session.history import committed_answer_refs

from .contracts import ContractError


class AnswerOrigin(NamedTuple):
    request_id: str
    business_id: str
    message: dict
    answer: dict


class CanonicalAnswerOrigins:
    """One read attempt. Origin association gives no product or execution authority."""

    def __init__(self, state, read_answer, *, sessions_root, confirmations=None):
        self.state = state
        self.read_answer = read_answer
        self.sessions_root = sessions_root
        self.references = defaultdict(list)
        for ref in committed_answer_refs(state.session_id):
            self.references[ref['answer_id']].append(ref)
        self.roots = defaultdict(list)
        self.business_members = defaultdict(list)
        for req in state.answer_requirements:
            business = req.get('business_requirement_id') or req['id']
            self.business_members[business].append(req)
            if req.get('request_root'):
                self.roots[req['source_message_ref']].append(req)
        self._confirmations = confirmations

    def _bridged(self, responses, root, business, answer):
        if not responses:
            return True
        if any(not isinstance(response, str) or not response.startswith('<confirmation_response ')
               for response in responses):
            return False
        from data_agent.agent.confirmation.models import confirmation_response_origin
        from data_agent.agent.confirmation.store import ConfirmationStore

        if self._confirmations is None:
            self._confirmations = ConfirmationStore(self.sessions_root, self.state.session_id).read_only()
        members = self.business_members[business]
        ids = {req['id'] for req in members}
        sources = {req['source_message_ref'] for req in members}
        seen = set()
        for response in responses:
            card = confirmation_response_origin(response, self._confirmations, root=root,
                associated=ids, sources=sources, answer=answer)
            if card is None or card in seen:
                return False
            seen.add(card)
        return True

    def _published_request(self, snapshot):
        """Find the AA's own request, apart from earlier roots it retains."""
        latest = None
        revisions = set()
        for row in snapshot['requirements']:
            if not row.get('request_root'):
                continue
            roots = self.roots.get(row['source_turn'], [])
            if len(roots) != 1 or roots[0]['id'] != row['id']:
                return None
            revision = roots[0].get('source_history_revision')
            if type(revision) is not int or revision in revisions:
                return None
            revisions.add(revision)
            if latest is None or revision > latest[0]:
                latest = revision, row
        return latest[1] if latest is not None else None

    def headers(self, messages, *, before_request=None, request_sources=None, strict=False):
        """Check canonical reply ownership before opening any accepted objects."""
        def accepted_message(message):
            return (message.get('role') == 'assistant' and isinstance(message.get('answer_ref'), dict)
                    and not message.get('inherited_from') and not message.get('publication_rejected')
                    and not message.get('execution_internal'))

        def refuse(reason):
            if strict:
                raise ContractError('answer_origin', reason)

        reply_messages = [m for m in messages if accepted_message(m)]
        answer_counts = Counter(m['answer_ref']['answer_id'] for m in reply_messages
            if isinstance(m['answer_ref'].get('answer_id'), str))
        reply_counts = Counter(m['reply_id'] for m in reply_messages if isinstance(m.get('reply_id'), str))
        request_counts = Counter(m['request_id'] for m in messages
            if m.get('role') == 'user' and isinstance(m.get('request_id'), str)
            and m['request_id'] and not m.get('inherited_from'))
        requests = {m['request_id']: m for m in messages if m.get('request_id') in request_counts
                    and m.get('role') == 'user' and not m.get('inherited_from')}
        original = None
        responses = []
        for message in messages:
            if message.get('role') == 'user':
                source = message.get('request_id')
                source = source if isinstance(source, str) else None
                if source and source == before_request and not message.get('inherited_from'):
                    break
                if source:
                    original = None if message.get('inherited_from') else message
                    responses = []
                elif resumed := message.get('confirmation_request_id'):
                    if original is None or original.get('request_id') != resumed:
                        original = requests.get(resumed)
                        responses = []
                    if original is not None:
                        responses.append(message.get('content'))
                elif original is not None:
                    responses.append(message.get('content'))
                continue
            if original is None or not accepted_message(message):
                continue
            source = original['request_id']
            if request_sources is not None and source not in request_sources:
                continue
            roots = self.roots.get(source, [])
            text = original.get('content')
            if (request_counts[source] != 1 or len(roots) != 1 or not isinstance(text, str)
                    or roots[0].get('original_text') != text or roots[0].get('source_start') != 0
                    or roots[0].get('source_end') != len(text)):
                refuse('接受答案没有唯一规范原请求。')
                continue
            root, = roots
            business = root.get('business_requirement_id') or root['id']
            ref = message['answer_ref']
            aid, reply = ref.get('answer_id'), message.get('reply_id')
            if (not isinstance(aid, str) or self.references.get(aid) != [ref]
                    or not isinstance(reply, str) or not reply or answer_counts[aid] != 1
                    or reply_counts[reply] != 1):
                refuse('接受答案没有唯一规范注册或回复归属。')
                continue
            yield root, business, message, tuple(responses)

    def open(self, header, *, strict=False):
        from data_agent.session.public_messages import read_accepted_reply

        root, business, message, responses = header
        ref = message['answer_ref']
        aid = ref['answer_id']
        source, text = root['source_message_ref'], root['original_text']
        try:
            answer = self.read_answer(ref)
            if (answer is None or answer['answer_id'] != aid or answer['session_id'] != self.state.session_id
                    or not ref.get('snapshot_digest') or answer.get('snapshot_digest') != ref['snapshot_digest']):
                raise ContractError('answer_origin', '接受答案的原件与规范回复不一致。')
            read_accepted_reply(message, self.state.session_id, answer=answer)
            snapshot = answer['source_snapshot']
            owner = self._published_request(snapshot)
            if (snapshot.get('session_id') != self.state.session_id
                    or snapshot['turn_id'] != answer['turn_id'] or owner is None
                    or owner['id'] != root['id'] or owner['source_turn'] != source
                    or owner.get('source_request') != text
                    or owner.get('business_context', {}).get('owner_id', root['id']) != business
                    or not self._bridged(responses, root, business, answer)):
                raise ContractError('answer_origin', '接受答案与规范原请求、业务或确认恢复身份不一致。')
        except (ValueError, KeyError, TypeError, OSError) as exc:
            if strict:
                if isinstance(exc, ContractError) and exc.code == 'answer_origin':
                    raise
                raise ContractError('answer_origin', '接受答案的原件与规范回复不一致。') from exc
            return None
        return AnswerOrigin(source, business, message, answer)

    def scan(self, messages, *, before_request=None, request_sources=None, strict=False):
        for header in self.headers(messages, before_request=before_request,
                                   request_sources=request_sources, strict=strict):
            if origin := self.open(header, strict=strict):
                yield origin
