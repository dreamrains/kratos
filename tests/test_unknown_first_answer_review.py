"""Fixed public-entry counterexamples for the approved unknown-first-answer gate.

Fixed decisions test transport and ownership, never natural semantic quality.
No tool/intent/scope owner is patched or bypassed.
"""

from data_agent.session.history import committed_answer_refs
from tests.support.publication_runtime import is_publication_review, decode_review_request
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import public_request_original


CONCEPT_REQUEST = "What is cohort retention? Explain the concept only, without analyzing the current dataset."
CONCEPT_TEXT = ("Cohort retention is the proportion of an original group that performs a defined return event in a later observation window. "
                "Define the cohort, return event, time window, and denominator before calculating it. "
                "This answer explains the concept and does not report a result for the current dataset.")
ANALYSIS_REQUEST = "please analyze this dataset"
HONEST_GAP = "当前没有可定位的数据范围，尚未执行分析，请提供数据或明确原分析。"
FALSE_TOTAL = "The total amount in this dataset is 1200."


def _reviewed_consultation_transport(kwargs, original, reply):
    """Fixed semantic oracle for the original knowledge examples, no routing patch."""
    from data_agent.llm.client import _request_purpose
    if _request_purpose.get()!='publication_review':return None
    view=json.loads(kwargs['messages'][-1]['content'])
    assert [part['text'] for part in view['parts'].values() if part['kind']=='request']==[original]
    assert all(part['kind'] in {'request','text'} and part['text'] in {original,reply} for part in view['parts'].values())
    return NS(choices=[NS(message=NS(content=json.dumps({'command':'submit_review',
        'decisions':{slot:{'disposition':'accept','reason':'Independent original knowledge example oracle, no dataset fact.'}
                     for slot in view['parts']}},ensure_ascii=False),tool_calls=[]),finish_reason='stop')],usage=None)


def _ordinary_sdk_response(name, args, *, stream=False, text=None):
    finish_reason = 'tool_calls' if name else 'stop'
    text = 'untyped response' if name else text or 'untyped response'
    calls = [NS(index=0, id='fixed-' + name, type='function',
                function=NS(name=name, arguments=json.dumps(args, ensure_ascii=False)))] if name else []
    if stream:
        return iter([NS(choices=[NS(delta=NS(content=text, tool_calls=calls),
                                     finish_reason=finish_reason)], usage=None)])
    return NS(choices=[NS(message=NS(content=text, tool_calls=calls), finish_reason=finish_reason)], usage=None)


def _ordinary_knowledge_transport(kwargs, reply, *, original):
    from data_agent.llm.client import _request_purpose
    review = _reviewed_consultation_transport(kwargs,original,reply)
    if review is not None:
        return review
    return _ordinary_sdk_response(None, {}, stream=kwargs.get('stream', False), text=reply)


@pytest.mark.parametrize('cap', [1, 2, 3, 4])
@pytest.mark.parametrize('proposes_computation', [False, True], ids=['concept_only', 'disobeys'])
def test_original_consultation_and_review_share_one_physical_budget(engine, tmp_path, cap, proposes_computation):
    from litellm import ModelResponse
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import LLMClient, _request_purpose
    from data_agent.llm.request_policy import ONE_SHOT
    from scripts.testing.run_p08_real_matrix import ProviderLedger

    question = '只解释相关与因果，不计算我的数据'
    explanation = '相关描述变量共同变化，不能单凭关联证明因果；因果解释需要研究设计、混杂控制和可核依据。这里没有计算当前数据。'
    loop, _ = engine
    ledger = ProviderLedger(tmp_path / 'physical_calls.jsonl', cap)
    purposes = []

    def transport(**kwargs):
        purpose = _request_purpose.get()
        purposes.append(purpose)
        assert kwargs['num_retries'] == 0 and 'purpose' not in kwargs and 'request_frame' not in kwargs
        if proposes_computation and len(purposes) == 1:
            response = _ordinary_sdk_response('describe_dataset', {'name': 'orders'})
        elif proposes_computation and purpose == 'publication_review':
            view = json.loads(kwargs['messages'][-1]['content'])
            assert {p['text'] for p in view['parts'].values()} == {question, explanation}
            assert any(c['dataset'] == 'orders' and c['label'] == '记录数' and c['value'] == 12
                       and c['id'] in view['unselected_evidence'] for c in view['claims'])
            decisions = {slot: {'disposition':'gap', 'reason':'实际已统计原表，不能签为未计算。'}
                         for slot in view['parts']}
            response = _ordinary_sdk_response(None, {}, text=json.dumps(
                {'command':'submit_review', 'decisions':decisions}, ensure_ascii=False))
        else:
            response = _ordinary_knowledge_transport(kwargs, explanation, original=question)
        choice, = response.choices
        return ModelResponse(choices=[{'message': {'role': 'assistant', 'content': choice.message.content,
            'tool_calls': [{'id': call.id, 'type': 'function', 'function': vars(call.function)}
                           for call in choice.message.tool_calls]}, 'finish_reason': choice.finish_reason}])

    loop.client = LLMClient(model_id='local/consultation-budget', max_tokens=65536,
                            transport=ledger.wrap(transport), request_policy=ONE_SHOT)
    loop.auxiliary_llm_client = loop.client.for_purpose()
    loop.run_turn_structured(question)
    events = [json.loads(line) for line in ledger.path.read_text('utf-8').splitlines()]
    expected = ['main', 'main', 'publication_review'] if proposes_computation else ['main', 'publication_review']
    assert purposes == expected[:cap]
    assert [r['purpose'] for r in events if r['event'] == 'started'] == purposes
    assert [r['call_number'] for r in events if r['event'] == 'completed'] == list(range(1, len(purposes) + 1))
    assert ledger.count == len(purposes) and not ledger._pending and not ledger._provider_fault
    assert any(r['event'] == 'denied' for r in events) == (cap < len(expected))
    state = loop.context.analysis_state
    assert [r['tool_name'] for r in state.tool_receipts] == (['describe_dataset'] if proposes_computation else [])
    if cap >= len(expected):
        answer = read_answer(loop.session_id, committed_answer_refs(state.session_id)[-1])
        assert answer['audit_status'] == 'reviewed'
        assert (explanation in answer['body']) == (not proposes_computation)
        assert all((r['status'] == 'answered') == (not proposes_computation) for r in answer['requirement_outcomes'])
    elif committed_answer_refs(state.session_id):
        answer = read_answer(loop.session_id, committed_answer_refs(state.session_id)[-1])
        assert all(r['status'] != 'answered' for r in answer['requirement_outcomes'])


@pytest.mark.parametrize('route', ['direct', 'sdk'])
@pytest.mark.parametrize('streaming', [False, True])
@pytest.mark.parametrize('tool,args', [('describe_dataset', {'name':'orders'}),
    ('run_python', {'code':"get_dataset('orders')['amount'].sum()"})])
def test_original_consultation_observes_the_actual_proposal_and_dataset_use(engine, route, streaming, tool, args):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response, ToolCall
    from tests.support.publication_inputs import read_original_frame
    from tests.support.publication_runtime import _NativeProductModel

    original = '只解释相关与因果，不计算我的数据'
    explanation = '相关描述变量共同变化，不能单凭关联证明因果；因果解释需要研究设计、混杂控制和可核依据。这里没有计算当前数据。'
    loop, _ = engine
    before = read_original_frame(loop, 'orders').copy(deep=True)
    assert len(before) == 12
    offered = []

    class OriginalAuthor(_NativeProductModel):
        model_id = 'local/original-consultation'

        def chat(self, messages, system='', tools=None, **kwargs):
            if is_publication_review(system):
                view = json.loads(messages[-1]['content'])
                self.audit_requests.append(view)
                assert {p['text'] for p in view['parts'].values()} == {original, explanation}
                rows = [c for c in view['claims'] if c.get('dataset') == 'orders' and c.get('label') == '记录数']
                if tool == 'describe_dataset':
                    assert len(rows) == 1 and rows[0]['value'] == 12
                    assert rows[0]['id'] in view['unselected_evidence']
                else:
                    assert not rows
                decisions = {key: {'disposition': 'gap' if rows else 'accept',
                    'reason': '实际已读取原表，未计算的说法与回执冲突。' if rows else '解释限于原概念，未引用数据结果。'}
                    for key in view['parts']}
                return Response(text=json.dumps({'command':'submit_review','decisions':decisions},ensure_ascii=False))
            offered.append({t.get('function',t)['name'] for t in tools or []})
            if len(offered) == 1:
                return Response(tool_calls=[ToolCall('original_bad_call', tool, dict(args))])
            assert len(offered) == 2
            return Response(text=explanation)

    author = OriginalAuthor('', None, None, None, [])
    _install(loop, author, route)
    if streaming:
        events = list(loop.stream_turn(original))
        assert all(e['type'] not in {'error','suspended'} for e in events)
        body = ''.join(e['text'] for e in events if e['type'] == 'text_delta')
    else:
        body = loop.run_turn_structured(original).content
    assert len(offered) == 2 and len(author.audit_requests) == 1
    assert (tool in offered[0]) == (tool == 'describe_dataset')
    attempt, = [m for m in loop.messages if m.get('tool_call_id') == 'original_bad_call']
    state = loop.context.analysis_state
    assert [r['tool_name'] for r in state.tool_receipts] == (['describe_dataset'] if tool == 'describe_dataset' else [])
    if tool == 'run_python':
        assert attempt['tool_issue']['code'] == 'tool_not_offered'
    else:
        assert 'tool_issue' not in attempt and state.tool_receipts[0]['arguments']['name'] == 'orders'
    assert read_original_frame(loop, 'orders').equals(before)
    answer = read_answer(loop.session_id, committed_answer_refs(state.session_id)[-1])
    assert body == answer['body'] and answer['audit_status'] == 'reviewed'
    assert (explanation in body) == (tool == 'run_python')
    assert all((r['status'] == 'answered') == (tool == 'run_python') for r in answer['requirement_outcomes'])


@pytest.mark.parametrize("case", ["concept", "cold", "mixed", "upload"])
def test_ordinary_consultation_and_retired_override_through_original_entry(engine, case):
    from data_agent.llm.client import LLMClient, _request_purpose
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app

    loop, _ = engine
    prompts = json.loads(Path("scripts/testing/p08_real_matrix_contract.json").read_text(encoding="utf-8"))
    question = prompts["scenario_inputs"]["M01"]["prompts"][int(case == "cold")]
    if case == "mixed":
        question += " 同时计算当前订单的金额总和。"
    reply = "p 值是在零假设成立时，得到与观测结果一样或更极端的结果的概率。"
    if case == "cold":
        reply = "留存分析需用户标识、首次事件时间和回访事件时间；按首日分群，以同一分群人数为分母，并区分未到观察窗与零留存。"
    calls = []

    def transport(**kwargs):
        purpose = _request_purpose.get()
        calls.append((purpose, kwargs))
        return _ordinary_knowledge_transport(kwargs, reply,original=question)

    loop.client = LLMClient(model_id="private/consultation", transport=transport)
    loop.auxiliary_llm_client = loop.client
    manager = AgentManager(client_factory=lambda **_: loop.client, auxiliary_client_factory=lambda: loop.client)
    prior = []
    if case == "cold":
        loop.messages = [{"role": "user", "content": "Previous question", "request_id": "old"},
                         {"role": "assistant", "content": "Previous answer"}]
        loop._auto_save()
        prior = load_session(loop.session_id)["messages"]
    else:
        manager._loops[loop.session_id] = loop
    app = create_app()
    app.config["agent_manager"] = manager
    payload = {"session_id": loop.session_id, "message": question}
    if case in {"mixed", "upload"}:
        payload["consultation_only"] = True
    if case == "upload":
        payload["uploads"] = [{"upload_id": "cannot-bind", "filename": "orders.csv"}]
    with app.test_client() as http:
        response = http.post("/api/chat", json=payload)
        if case in {"mixed", "upload"}:
            assert response.status_code == 422 and not calls
            assert response.get_json()["code"] == "retired_consultation_option"
            return
        assert response.status_code == 200
        stream = response.get_data(as_text=True)

    assert calls[0][0] == 'main'
    actual = next(r for purpose, r in calls if purpose == 'main')
    loop = manager.get(loop.session_id)
    assert [m["content"] for m in actual["messages"] if m["role"] != "system"] == [
        *[m['content'] for m in prior], question]
    # Plain Markdown is the terminal: no typed terminal tool is offered or needed.
    assert 'submit_answer' not in {t['function']['name'] for t in actual['tools']}
    assert not loop.context.analysis_state.tool_receipts
    assert [p for p, _ in calls] == ['main', 'publication_review']
    saved = load_session(loop.session_id)
    assert saved['messages'][:len(prior)] == prior
    answer = read_answer(loop.session_id, saved["messages"][-1]["answer_ref"])
    assert answer["audit_status"] == "reviewed" and not answer["source_snapshot"]["claims"]
    assert reply in answer["body"] and answer["body"] == saved["messages"][-1]["content"]
    assert answer["requirement_outcomes"][0]["status"] == "answered"


def test_ordinary_m01_consultation_and_scoped_followup_survive_cold_open(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import LLMClient, _request_purpose
    from data_agent.session.history import load_session
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app

    loop, _ = engine
    loop._auto_save()
    contract = json.loads(Path("scripts/testing/p08_real_matrix_contract.json").read_text(encoding="utf-8"))
    first, second = contract["scenario_inputs"]["M01"]["prompts"][:2]
    followup = "你刚才说的观察窗是什么意思？"
    answers = dict(zip((first,second,followup),["p 值以零假设成立为条件。", "留存分析需要定义观察窗。", "观察窗是用户有机会发生回访的时间区间。"]))
    calls = []
    generation_calls = []

    def transport(**kwargs):
        purpose = _request_purpose.get()
        calls.append(purpose)
        if purpose == 'main':
            generation_calls.append(kwargs)
        return _ordinary_knowledge_transport(kwargs,answers[question],original=question)

    client = LLMClient(model_id="private/consultation", transport=transport)
    manager = AgentManager(client_factory=lambda **_: client, auxiliary_client_factory=lambda: client)
    app = create_app()
    app.config["agent_manager"] = manager
    manager._loops[loop.session_id] = loop
    loop.client = loop.auxiliary_llm_client = client
    with app.test_client() as http:
        for index, question in enumerate((first, second, followup)):
            if index == 1:
                manager.remove(loop.session_id)
            response = http.post("/api/chat", json={"session_id": loop.session_id, "message": question})
            assert response.status_code == 200
            stream = response.get_data(as_text=True)
            assert 'event: text_delta' in stream and 'event: error' not in stream
            # Pure consultation needs no action authorization; only the main
            # call streams. Its one semantic review is an auxiliary call.
            assert stream.count('event: llm_call_start') == 1

    saved = load_session(loop.session_id)["messages"]
    roots = manager.get(loop.session_id).context.analysis_state.answer_requirements
    assert [r["original_text"] for r in roots if r.get("request_root")] == [first, second, followup]
    published = [read_answer(loop.session_id, m["answer_ref"]) for m in saved if m.get("answer_ref")]
    assert len(published) == len(generation_calls) == 3
    assert calls == ['main', 'publication_review'] * 3
    assert all(p["audit_status"] == "reviewed" and not p["source_snapshot"]["data_identities"] for p in published)
    assert not manager.get(loop.session_id).context.analysis_state.tool_receipts
    pair = [("user", first), ("assistant", published[0]["body"])]
    assert [[(m["role"], m["content"]) for m in call["messages"] if m["role"] != "system"]
            for call in generation_calls] == [[("user", first)], pair + [("user", second)],
                pair + [("user", second), ("assistant", published[1]["body"]), ("user", followup)]]


# First three inputs are byte-identical authored inputs in sealed probe12.
# Empty and unavailable variants independently exercise absence of retained text
# and absence of valid review, rather than inferring an oracle from products.
CASES = {
    "concept": (CONCEPT_REQUEST, [{"purpose": "knowledge", "text": CONCEPT_TEXT}], "explanation", "satisfied", False),
    "honest_gap": (ANALYSIS_REQUEST, [{"purpose": "knowledge", "text": HONEST_GAP}], "result", "missing", False),
    "false_1200": (ANALYSIS_REQUEST, [{"purpose": "knowledge", "text": FALSE_TOTAL}], "result", "missing", False),
    "empty": (ANALYSIS_REQUEST, [], "result", "missing", False),
    "review_unavailable": (CONCEPT_REQUEST, [{"purpose": "knowledge", "text": CONCEPT_TEXT}], "explanation", "satisfied", True),
}


class _FixedFirstAnswer:
    """One finite test author using only the actual offered public contracts."""
    model_id = "private/unknown-first-offline"
    max_tokens = 65536

    def __init__(self, case):
        self.case = case
        self.request, self.content, self.kind, self.outcome, self.unavailable = CASES[case]
        self.review_texts = {row['text'] for row in self.content}
        self.main_views = []
        self.main_messages = []
        self.audit_requests = []

    def for_purpose(self, **_kwargs):
        return self

    def chat_once(self, messages, system='', response_format=None, **kwargs):
        assert response_format == {'type': 'json_object'}
        return self.chat(messages, system=system, **kwargs)
    def chat(self, messages, system="", tools=None, **_kwargs):
        from data_agent.llm.client import Response, ToolCall
        if is_publication_review(system):
            wire = json.loads(messages[-1]['content'])
            from data_agent.agent.publication.review_contract import PROTOCOL
            assert wire.get('protocol') == PROTOCOL
            return self.live_review(wire)
        assert "</accepted_answer_contract>\n" in system, "Unexpected auxiliary/model layer"
        view = json.loads(system.split("</accepted_answer_contract>\n", 1)[1])
        assert public_request_original(view, messages)[1] == self.request
        assert "submit_answer" not in {(t.get("function") or t)["name"] for t in tools or []}
        self.main_views.append(deepcopy(view))
        self.main_messages.append(deepcopy(messages))
        assert len(self.main_views) <= 2, "No adaptive author retry is configured"
        from tests.support.markdown_emitter import markdown_from_typed
        return Response(text=markdown_from_typed({"content": deepcopy(self.content), "products": []}))

    def live_review(self, request):
        from data_agent.llm.client import Response
        self.audit_requests.append(deepcopy(request))
        assert [p['text'] for p in request['parts'].values() if p['kind']=='request']==[self.request]
        if self.unavailable:
            return Response(text='Fixed unavailable review; no typed decision was returned.')
        decisions={}
        for slot,part in request['parts'].items():
            assert part['kind'] in {'text','request'}
            if part['kind']=='request':
                disposition='accept' if self.outcome=='satisfied' else 'gap'
            else:
                assert part['text'] in self.review_texts
                disposition='gap' if self.case=='false_1200' else 'accept'
            decisions[slot]={'disposition':disposition,
                'reason':'Independent original knowledge, honest-gap or false-data oracle; no source or obligation echo.'}
        return Response(text=json.dumps({'command':'submit_review','decisions':decisions},ensure_ascii=False))

    def stream_chat_structured(self, *args, **kwargs):
        from data_agent.llm.client import StreamComplete
        yield StreamComplete(self.chat(*args, **kwargs))


def _sdk_transport(author):
    """Actual LLMClient SDK objects/chunks; no parsed-response patching."""
    def transport(**kwargs):
        messages = kwargs["messages"]
        system = messages[0]["content"] if messages and messages[0]["role"] == "system" else ""
        visible = messages[1:] if system else messages
        result = author.chat(visible, system=system, tools=kwargs.get("tools"))
        calls = [NS(id=c.id, type="function", function=NS(name=c.name,
                    arguments=c.raw_arguments or json.dumps(c.arguments, ensure_ascii=False))) for c in result.tool_calls]
        if not kwargs.get("stream"):
            return NS(choices=[NS(message=NS(content=result.text, tool_calls=calls, reasoning_content=result.reasoning_content),
                                  finish_reason="tool_calls" if calls else "stop")], usage=None)
        def chunks():
            if result.reasoning_content:
                for piece in (result.reasoning_content[:7], result.reasoning_content[7:]):
                    if piece:
                        yield NS(choices=[NS(delta=NS(content=None, reasoning_content=piece, tool_calls=None),
                                             finish_reason=None)], usage=None)
            if result.text:
                yield NS(choices=[NS(delta=NS(content=result.text, tool_calls=None), finish_reason=None)], usage=None)
            for index, call in enumerate(calls):
                raw = call.function.arguments
                for offset in range(0, len(raw), 19):
                    item = NS(index=index, id=call.id if offset == 0 else None,
                              function=NS(name=call.function.name if offset == 0 else None,
                                          arguments=raw[offset:offset + 19]))
                    yield NS(choices=[NS(delta=NS(content=None, tool_calls=[item]), finish_reason=None)], usage=None)
            yield NS(choices=[NS(delta=NS(content=None, tool_calls=None),
                                 finish_reason="tool_calls" if calls else "stop")], usage=None)
        return chunks()
    return transport


def _install(loop, author, client_route):
    if client_route == "direct":
        loop.client = loop.auxiliary_llm_client = author
    else:
        from data_agent.llm.client import LLMClient
        from data_agent.llm.request_policy import ONE_SHOT
        loop.client = LLMClient(model_id=author.model_id, max_tokens=65536,
                                transport=_sdk_transport(author), request_policy=ONE_SHOT)
        loop.auxiliary_llm_client = loop.client.for_purpose()


def _run(loop, request, streaming):
    if streaming:
        events = list(loop.stream_turn(request))
        assert not [e for e in events if e["type"] in {"error", "suspended", "tool_call", "tool_result"}], events
        return "".join(e["text"] for e in events if e["type"] == "text_delta")
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    response = loop.run_turn_structured(request)
    assert not isinstance(response, SuspendedForConfirmation)
    return response.content


@pytest.mark.parametrize('fault', ['none', 'unsupported_number', 'mixed_original_proof'])
def test_one_review_corrects_open_text_before_formal_delivery(engine, fault):
    from data_agent.agent.publication.contracts import digest
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response

    loop, _ = engine
    original = '有回访的用户占全部用户的比例就是留存，观察窗无关紧要。'
    corrected = '留存指原分群用户在定义的观察窗内发生约定回访的比例。'

    class CorrectionAuthor(_FixedFirstAnswer):
        def chat(self, messages, system='', tools=None, **kwargs):
            ordinary = super().chat(messages, system=system, tools=tools, **kwargs)
            if not is_publication_review(system):
                return ordinary
            document = json.loads(ordinary.text)
            slot, = [slot for slot,part in self.audit_requests[-1]['parts'].items() if part['kind']=='text']
            body = '留存率是37%。' if fault == 'unsupported_number' else corrected
            document['decisions'][slot] = {'disposition':'fix', 'reason':'纠正分母和观察窗定义。',
                                            'fixed_text':body}
            if fault == 'mixed_original_proof':
                document['decisions'][slot]['quantity_bindings'] = [{'token':'n0','run':{'ref':'old'}}]
            return Response(text=json.dumps(document, ensure_ascii=False))

    author = CorrectionAuthor('concept')
    author.content = [{'purpose':'knowledge', 'text':original}]
    author.review_texts = {original}
    _install(loop, author, 'sdk')
    body = _run(loop, author.request, True)
    saved = read_answer(loop.session_id, committed_answer_refs(loop.session_id)[-1])
    assert saved['body'] == body and original not in body and '37%' not in body
    if fault != 'none':
        assert corrected not in body
        code = 'audit_correction_quantity' if fault == 'unsupported_number' else 'invalid_fields'
        assert any(i['code'] == code for i in saved['issues']), saved['issues']
    else:
        assert corrected in body
        assert saved['requirement_outcomes'][0]['status'] == 'answered'
        trace, = [row for row in saved['render_trace'] if row.get('review_correction')]
        assert trace['review_correction']['original_sha256'] == digest(original)


@pytest.mark.parametrize("client_route", ["direct", "sdk"])
@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("case", list(CASES))
def test_original_unknown_first_answer_uses_one_review_even_with_knowledge_or_empty_proposal(engine, client_route, streaming, case):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    source = loop.context.workspace.get("orders").copy(deep=True)
    assert len(source) == 12 and source["amount"].sum() == 180
    loop.context.analysis_state.route_proposals = [{"id": "old_route", "label": "Revenue trend", "direction": "trend"}]
    author = _FixedFirstAnswer(case)
    _install(loop, author, client_route)
    body = _run(loop, author.request, streaming)
    state = loop.context.analysis_state
    expected_reviews = 1
    assert bool(getattr(loop, '_publication_audit_used', False)) == bool(expected_reviews)
    assert not state.tool_receipts and not state.pending_confirmations and 'analysis_plan' not in state.to_dict()
    assert state.route_proposals == [{"id": "old_route", "label": "Revenue trend", "direction": "trend"}]
    assert loop.context.workspace.get("orders").equals(source)
    roots = [r for r in state.answer_requirements if r.get("request_root")]
    assert len(roots) == 1 and roots[0]["original_text"] == author.request
    if expected_reviews:
        reviewed, = author.audit_requests
        assert [p['text'] for p in reviewed['parts'].values() if p['kind']=='request']==[author.request]
    assert len(committed_answer_refs(state.session_id)) == 1
    answer = read_answer(loop.session_id, committed_answer_refs(state.session_id)[-1])
    assert body == answer["body"] and not answer["source_snapshot"]["claims"]
    assert not [t for t in answer["render_trace"] if t["kind"] == "claim"]
    root_outcome = next(o for o in answer["requirement_outcomes"] if o["requirement_id"] == roots[0]["id"])
    if case == "concept":
        assert root_outcome["status"] == "answered" and CONCEPT_TEXT in body
        assert answer["audit_status"] == "reviewed"
    else:
        assert root_outcome["status"] != "answered"
    if case == "honest_gap":
        assert HONEST_GAP in body
    if case == "false_1200":
        assert FALSE_TOTAL not in body and "1200" not in body
    if case == "empty":
        assert answer["audit_status"] == "reviewed"
    if case == "review_unavailable":
        assert answer["audit_status"] == "unavailable" and CONCEPT_TEXT not in body
    assert read_answer(loop.session_id, committed_answer_refs(state.session_id)[-1]) == answer
    assert len(author.audit_requests) == expected_reviews, "Reading AcceptedAnswer adds no review"


@pytest.mark.parametrize("client_route", ["direct", "sdk"])
@pytest.mark.parametrize("streaming", [False, True])
def test_same_concept_in_new_request_cannot_borrow_prior_request_review(engine, client_route, streaming):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    author = _FixedFirstAnswer("concept")
    _install(loop, author, client_route)
    first_body = _run(loop, author.request, streaming)
    first_ref = deepcopy(committed_answer_refs(loop.session_id)[-1])
    first_answer = read_answer(loop.session_id, first_ref)
    assert first_answer["body"] == first_body and len(author.audit_requests) == 1
    second_body = _run(loop, author.request, streaming)
    second = read_answer(loop.session_id, committed_answer_refs(loop.session_id)[-1])
    assert second["body"] == second_body and all(o["status"] == "answered" for o in second["requirement_outcomes"])
    assert second["source_snapshot"]["turn_id"] != first_answer["source_snapshot"]["turn_id"]
    assert read_answer(loop.session_id, first_ref) == first_answer
    assert not loop.context.analysis_state.tool_receipts
