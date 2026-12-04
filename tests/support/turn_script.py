"""Scripted model turns through the real Flask/SSE entry.

One place defines what the fake model returns, where a turn is stopped and
what a test observes. Tests state user-visible outcomes, exact dispatch counts
and saved structured fields; they do not re-implement stop injection.
"""
from hashlib import sha256
from json import JSONDecodeError
from pathlib import Path
from types import SimpleNamespace as NS
from zipfile import ZipFile
import io
import json
import re

from data_agent.llm.client import LLMClient
from data_agent.llm.request_policy import ONE_SHOT
from data_agent.web.agent_manager import AgentManager
from data_agent.web.app import create_app
from tests.support.publication_runtime import read_sse_events


EVIDENCE = Path('docs/audit/evidence/q17-stage-a')
TICKET = '$ticket'  # the first upload's ticket; '$ticket:<stem>' names one upload


def original(name):
    """A sealed original from the manifest, checked by byte count and SHA-256."""
    manifest = json.loads((EVIDENCE / 'manifest.json').read_bytes())
    record, = [row for row in manifest['entries'] if row.get('file') == name]
    if record.get('archive'):
        with ZipFile(EVIDENCE / record['archive']) as archive:
            raw = archive.read(name)
    else:
        raw = (EVIDENCE / name).read_bytes()
    assert len(raw) == record['bytes'] and sha256(raw).hexdigest() == record['sha256'], name
    return raw


def local_original(source):
    """An original that exists only in this workspace; absent elsewhere, skip with a reason."""
    manifest = json.loads((EVIDENCE / 'manifest.json').read_bytes())
    record, = [row for row in manifest['entries'] if row.get('source') == source]
    assert record['location'] == 'local-workspace'
    path = Path(source)
    if not path.is_file():
        pytest_skip('local-workspace original missing: ' + source)
    raw = path.read_bytes()
    assert len(raw) == record['bytes'] and sha256(raw).hexdigest() == record['sha256'], source
    return raw


def pytest_skip(reason):
    import pytest
    pytest.skip(reason)


def publication_view(request):
    """The author context the host actually offered with this main request."""
    return json.loads(request['messages'][0]['content'].split('</accepted_answer_contract>\n', 1)[1])


def review_view(request):
    return json.loads(request['messages'][-1]['content'])


def decisions(view, decide):
    """A reviewer answer in the recorded S2 shape; ``decide(part, view)`` returns one verdict."""
    return json.dumps({'command': 'submit_review', 'decisions': {
        slot: decide(part, view) for slot, part in view['parts'].items()}}, ensure_ascii=False)


class Tool:
    """A tool round. ``arguments`` values may be ``TICKET`` or a function of the offered view;
    ``also`` adds further calls of the same batch after this one."""

    def __init__(self, name, arguments, *, body='', finish=None, also=()):
        self.name, self.arguments, self.body, self.finish = name, arguments, body, finish
        self.also = list(also)


class Draft:
    """Terminal Markdown, or a function of the offered author view."""

    def __init__(self, text, *, finish=None):
        self.text, self.finish = text, finish


class Review:
    """The one semantic review; ``decide(part, view)`` returns the verdict of one part."""

    def __init__(self, decide, response=None):
        self.decide = decide
        self.response = response  # (script, request, response) -> the answer actually returned


class Fail:
    def __init__(self, error):
        self.error = error


class Hook:
    """Run ``action(script)`` when its request arrives, then continue with the next step."""

    def __init__(self, action):
        self.action = action


class Chunks:
    """Recorded SDK stream chunks.

    ``rebind(script, request, call_id, arguments)`` returns rebound arguments of one
    recorded call, or None to keep the original; fragments are joined first.
    """

    def __init__(self, chunks, *, rebind=None):
        self.chunks, self.rebind = chunks, rebind


class Calls:
    """Recorded tool calls of one round: ``[{'id', 'name', 'arguments'(JSON text)}]`` and its prose."""

    def __init__(self, calls, body='', *, rebind=None):
        self.calls, self.body, self.rebind = calls, body, rebind


def Stop(point, tool=None):  # noqa: N802 - a script element, like Tool/Draft
    """Where the elapsed budget runs out: after a tool, at the next main request, at the draft or review."""
    return (point, tool)


def expire():
    """The elapsed budget ends now; the host's own deadline guard does the rest."""
    from data_agent.agent.context import get_current_context
    turn = get_current_context().turn_state
    turn.budget.max_elapsed_seconds = turn.elapsed_seconds


def _sdk_object(value):
    if isinstance(value, dict):
        return NS(**{key: _sdk_object(item) for key, item in value.items()})
    if isinstance(value, list):
        return [_sdk_object(item) for item in value]
    return value


def _wire(stream, *, calls=(), body='', finish=None):
    finish = finish or ('tool_calls' if calls else 'stop')
    calls = [NS(type='function', id=call['id'], index=index,
                function=NS(name=call['name'], arguments=call['arguments']))
             for index, call in enumerate(calls)]
    if not stream:
        return NS(choices=[NS(message=NS(content=body, tool_calls=calls), finish_reason=finish)])
    return iter((NS(choices=[NS(delta=NS(content=body, tool_calls=calls), finish_reason=finish)]),))


class Script:
    """The fake transport plus what it observed. One instance per turn."""

    def __init__(self, steps, *, stop=None, tool_budget=None, request_policy=None):
        self.steps = list(steps)
        self.stop = stop
        self.tool_budget = tool_budget
        self.request_policy = request_policy or ONE_SHOT
        self.requests = []  # 'main' or 'review', in SDK order
        self.views = []  # author views offered with each main request
        self.reviews = []  # views sent to the one review
        self.dispatched = []  # (tool name, deadline reached) for every real dispatch
        self.rebindings = []
        self.app = None
        self.tickets = {}
        self.ticket = None

    def _bind(self, value, view):
        if callable(value):
            return self._bind(value(view), view)
        if isinstance(value, dict):
            return {key: self._bind(item, view) for key, item in value.items()}
        if isinstance(value, list):
            return [self._bind(item, view) for item in value]
        if value == TICKET:
            return self.ticket
        if isinstance(value, str) and value.startswith(TICKET + ':'):
            return self.tickets[value[len(TICKET) + 1:]]
        return value

    def _rebound(self, step, request, call_id, arguments):
        """Apply a recorded call's rebinding and keep the original → replay pair as evidence."""
        if step.rebind is None:
            return arguments
        rebound = step.rebind(self, request, call_id, arguments)
        if rebound is not None and rebound != arguments:
            self.rebindings.append({'tool_call_id': call_id, 'original': arguments, 'replay': rebound})
        return arguments if rebound is None else rebound

    def __call__(self, **request):
        import pytest
        reviewed = bool(request.get('response_format'))
        step = self.steps.pop(0) if self.steps else None
        while isinstance(step, Hook):
            step.action(self)
            step = self.steps.pop(0) if self.steps else None
        wanted = (Review, Fail) if reviewed else (Tool, Draft, Fail, Chunks, Calls)
        assert isinstance(step, wanted), (
            f'unexpected {"review" if reviewed else "main"} request #{len(self.requests) + 1}; '
            f'next step is {type(step).__name__ if step else None}')
        if not reviewed:
            self.views.append(publication_view(request))
        self.requests.append('review' if reviewed else 'main')
        if reviewed:
            self.reviews.append(review_view(request))
            if self.stop and self.stop[0] == 'review':
                expire()
            if isinstance(step, Fail):
                raise step.error
            answer = _wire(False, body=decisions(review_view(request), step.decide))
            return step.response(self, request, answer) if step.response else answer
        if self.stop and self.stop[0] == 'request' and self.stop[1] == len(self.requests):
            expire()
        if self.tool_budget is not None and len(self.requests) == 1:
            from data_agent.agent.context import get_current_context
            get_current_context().turn_state.budget.max_tool_calls = self.tool_budget
        if isinstance(step, Fail):
            raise step.error
        if isinstance(step, Chunks):
            # Recorded arguments may stream in fragments; rebind the joined
            # original once and carry it in the first fragment.
            chunks = json.loads(json.dumps(step.chunks))
            fragments, call_ids = {}, {}
            for chunk in chunks:
                for choice in chunk['choices']:
                    for call in choice['delta'].get('tool_calls') or ():
                        function = call.setdefault('function', {})
                        if call.get('id'):
                            call_ids[call.get('index')] = call['id']
                        if function.get('arguments'):
                            fragments.setdefault(call.get('index'), []).append(function)
            for index, parts in fragments.items():
                try:
                    arguments = json.loads(''.join(part['arguments'] for part in parts))
                except JSONDecodeError:
                    continue
                rebound = self._rebound(step, request, call_ids.get(index), arguments)
                if rebound is not None:
                    parts[0]['arguments'] = json.dumps(rebound, ensure_ascii=False)
                    for part in parts[1:]:
                        part['arguments'] = ''
            return iter(_sdk_object(chunks))
        if isinstance(step, Calls):
            calls = []
            for index, call in enumerate(step.calls):
                arguments = self._rebound(step, request, call['id'], json.loads(call['arguments']))
                calls.append({'id': call['id'], 'name': call['name'],
                              'arguments': json.dumps(arguments, ensure_ascii=False)})
            return _wire(request.get('stream', False), body=step.body, calls=calls)
        if isinstance(step, Draft):
            text = step.text(self.views[-1]) if callable(step.text) else step.text
            if self.stop and self.stop[0] == 'draft':
                expire()
            return _wire(request.get('stream', False), body=text, finish=step.finish)
        view, calls = self.views[-1], []
        for index, call in enumerate([step, *step.also]):
            body = call.body(view) if callable(call.body) else call.body
            calls.append({'id': f'call_{len(self.requests)}' + (f'_{index}' if index else ''),
                          'name': call.name,
                          'arguments': json.dumps(self._bind(call.arguments, view), ensure_ascii=False)})
        return _wire(request.get('stream', False), body=body, finish=step.finish, calls=calls)


class Turn:
    """What one scripted turn produced, read back through public entries."""

    def __init__(self, script, sid, events, restored, loop):
        self.script, self.sid, self.events, self.restored, self.loop = script, sid, events, restored, loop
        ends = [row for kind, row in events if kind == 'turn_end']
        self.end = ends[0] if ends else None
        # Without a terminal (a lost notification) every saved answer of the session is this turn's.
        answer_id = self.end.get('answer_id') if self.end else None
        self.saved = [row for row in restored['messages'] if row.get('answer_id')
                      and (self.end is None or row['answer_id'] == answer_id)]

    @property
    def body(self):
        return self.end.get('reply_content') if self.end else None

    @property
    def notice(self):
        return self.end.get('execution_notice') if self.end else None

    @property
    def status(self):
        return self.end['status'] if self.end else None

    def formal(self):
        """The committed AcceptedAnswer of this turn, read like a cold client."""
        from data_agent.session.public_messages import read_accepted_reply
        assert len(self.saved) == 1, [row.get('answer_id') for row in self.saved]
        return read_accepted_reply(self.saved[0], self.sid)

    def public_text(self):
        """Everything a client can see for this turn: events, cold session and reply evidence."""
        from data_agent.web.app import create_app
        visible = [self.events, self.restored]
        if self.end and self.end.get('answer_id') and self.end.get('reply_id'):
            with create_app().test_client() as http:
                evidence = http.get(f'/api/sessions/{self.sid}/replies/{self.end["reply_id"]}/evidence')
            assert evidence.status_code == 200
            visible.append(evidence.get_json())
        return json.dumps(visible, ensure_ascii=False)

    def repeat_stop(self, code='elapsed_time'):
        """A repeated or late terminal calls the same stop entry again."""
        from data_agent.agent.context import use_agent_context
        from data_agent.agent.publication.runtime import publish_stopped_turn
        with use_agent_context(self.loop.context):
            return publish_stopped_turn(self.loop, code)


def run(script, sid, question, files, *, monkeypatch, expected_sha=None, terminal_lost=False):
    """Upload ``files``, send ``question`` in session ``sid`` and read the turn back cold."""
    from data_agent.tools.registry import registry
    execute = registry.execute

    def observe(name, arguments):
        from data_agent.agent.context import get_current_context
        reached = get_current_context().turn_state.deadline_reached
        script.dispatched.append((name, reached))
        result = execute(name, arguments)
        if script.stop and script.stop[0] == 'tool' and name == script.stop[1]:
            expire()
        return result

    monkeypatch.setattr(registry, 'execute', observe)
    llm = LLMClient(model_id='private/stage-a-offline', max_tokens=16384,
                    transport=script, request_policy=script.request_policy)
    script.app = create_app()
    script.app.config['agent_manager'] = AgentManager(
        client_factory=lambda **_: llm, auxiliary_client_factory=lambda: llm.for_purpose())
    files = files if isinstance(files, (list, tuple)) else [files]
    with script.app.test_client() as http:
        uploads = []
        for path in files:
            raw = path.read_bytes()
            if expected_sha:
                assert sha256(raw).hexdigest() == expected_sha, path
            upload = http.post('/api/upload', data={'file': (io.BytesIO(raw), path.name)})
            assert upload.status_code == 200, upload.get_data(as_text=True)
            ticket = upload.get_json()
            script.tickets[path.stem] = 'upload:' + ticket['upload_id']
            uploads.append(ticket)
        script.ticket = next(iter(script.tickets.values()), None)
        events = read_sse_events(http.post('/api/chat', json={
            'session_id': sid, 'message': question, 'uploads': uploads}))
        terminals = [row for kind, row in events if kind == 'turn_end']
        assert len(terminals) == (0 if terminal_lost else 1), [kind for kind, _ in events]
    with create_app().test_client() as cold:
        restored = cold.get('/api/sessions/' + sid)
        assert restored.status_code == 200, restored.get_data(as_text=True)[:800]
    if script.rebindings:
        from data_agent.config import get_config
        evidence = get_config().sessions_resolved.parent / (sid + '-replay-identity-map.json')
        evidence.write_text(json.dumps(script.rebindings, ensure_ascii=False, indent=2), encoding='utf-8')
    return Turn(script, sid, events, restored.get_json(), script.app.config['agent_manager'].get(sid))


def product_slots(view, *, tool=None, statistic=None, metric=None, dataset=None, kind=None, where=None):
    """Offered product slots by their public metadata (test-side lookup of what the host offered)."""
    from tests.support.component_drafts import model_product_slots
    fields = view['claim_fields']
    scopes = view['catalog_context']['scopes']
    datasets = {row[fields.index('id')]: scopes[row[fields.index('scope_ref')]].get('dataset')
                for row in view['claims']}
    return [slot for slot, row in model_product_slots(view).items()
            if (tool is None or row.get('target', {}).get('tool') == tool)
            and (statistic is None or row.get('target', {}).get('statistic') == statistic)
            and (metric is None or row.get('target', {}).get('metric') == metric)
            and (dataset is None or datasets.get(row['ref']) == dataset)
            and (kind is None or row.get('target', {}).get('business_product', {}).get('kind') == kind)
            and (where is None or where(row))]


def product_ref(view, **fields):
    """The claim/product reference behind the single offered slot matching ``fields``."""
    from tests.support.component_drafts import model_product_slots
    slot, = product_slots(view, **fields)
    return model_product_slots(view)[slot]['ref']


def chart_control(request_view, intent, *, source_ref=None):
    """The private stop_chart line a main model may send with a tool round."""
    offered = request_view['stop_chart_input']
    return 'stop_chart: ' + json.dumps({'intent': intent, 'source_ref': source_ref or offered['source_ref']})


def accept_all(part, view):
    """A reviewer that accepts everything, with the reason the request verdict requires."""
    return ({'disposition': 'accept', 'reason': '已对照原问核对实际保留的正文与产品。'}
            if part['kind'] == 'request' else {'disposition': 'accept'})


def shows(body, label, value):
    """``label`` renders ``value`` as a table cell or a single-product line."""
    return re.search(re.escape(label) + r'[\s：|]*' + re.escape(value) + r'(?:\D|$)', body.replace('\_', '_')) is not None


def body_rows(body):
    """Markdown table rows of a saved answer as ``{first cell: remaining cells}``."""
    return {row[0].strip(): row[1:] for row in
            (line.strip('|').split('|') for line in body.splitlines() if line.startswith('| '))
            if len(row) > 1}
