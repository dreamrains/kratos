"""Fixed public-entry counterexamples for the approved unknown-first-answer gate.

Queue only until the parent closes the active freeze. Fixed decisions test
transport and ownership, never natural semantic quality. No tool/intent/scope
owner is patched or bypassed.
"""
from copy import deepcopy
import json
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
        self.main_views = []
        self.audit_requests = []
        self.classification_requests = []
        self.authorization_requests = []

    def for_purpose(self, **_kwargs):
        return self

    def chat(self, messages, system="", tools=None, **_kwargs):
        from data_agent.llm.client import Response, ToolCall
        from tests.support.execution_authorization import is_authorization_request,authorization_response
        if is_authorization_request(tools):
            request=json.loads(messages[-1]['content'])
            self.authorization_requests.append(deepcopy(request))
            return authorization_response(request,permitted='none' if self.case=='concept' or self.case=='review_unavailable' else 'all')
        if "审核数据相关开放片段" in system:
            request = json.loads(messages[-1]["content"])
            self.audit_requests.append(deepcopy(request))
            assert [r["text"] for r in request["shared_user_requests"]] == [self.request]
            if self.unavailable:
                # Exactly one actual invalid review, no fallback/retry.
                return Response(text="Fixed unavailable review; no typed decision was returned.")
            rows = []
            for part in request["parts"]:
                row = {"part_id": part["part_id"], "disposition": "accept",
                       "reason": "Frozen original-input oracle; natural semantic acceptance remains separate.",
                       "evidence_refs": part.get("support_refs") or part["requirement_ids"] + part.get("claim_refs", [])}
                if part.get("kind") == "text" and self.case == "false_1200":
                    assert part["text"] == FALSE_TOTAL
                    row.update(disposition="reject", reason="Original source total is180, and no current calculation supports1200.")
                if part.get("request_root"):
                    assert part["text"] == self.request
                    text_support = [p["part_id"] for p in request["parts"] if p.get("kind") == "text"
                                    and p["part_id"] in part["support_refs"] and self.case != "false_1200"]
                    row.update(disposition="accept" if self.outcome == "satisfied" else "reject")
                    row["obligation_checks"] = [{"source": {"start": 0, "end": len(self.request)},
                        "kind": self.kind, "outcome": self.outcome,
                        "support_refs": text_support if self.outcome == "satisfied" else [],
                        "reason": "Concept explanation can satisfy its original request; an unexecuted analysis remains missing."}]
                rows.append(row)
            from tests.support.audit_return import document
            payload = document(request, rows)
            return Response(tool_calls=[ToolCall("review", "submit_review", payload,
                                                raw_arguments=json.dumps(payload, ensure_ascii=False))])
        prompt = messages[-1].get("content", "")
        if "你是一个数据分析助手的意图分类器" in prompt:
            self.classification_requests.append(prompt)
            # Explicitly low-information classification author. This label is
            # never accepted as proof of pure consultation by the product.
            return Response(text=json.dumps({"intent_type": "knowledge_qa", "ambiguities": [],
                                             "requested_outputs": []}, ensure_ascii=False))
        assert "</accepted_answer_contract>\n" in system, "Unexpected auxiliary/model layer"
        view = json.loads(system.split("</accepted_answer_contract>\n", 1)[1])
        assert public_request_original(view)[1] == self.request
        assert "submit_answer" in {(t.get("function") or t)["name"] for t in tools or []}
        self.main_views.append(deepcopy(view))
        assert len(self.main_views) <= 2, "No adaptive author retry is configured"
        payload = {"content": deepcopy(self.content), "products": []}
        return Response(tool_calls=[ToolCall("terminal", "submit_answer", payload,
                                             raw_arguments=json.dumps(payload, ensure_ascii=False))])

    def stream_chat_structured(self, *args, **kwargs):
        from data_agent.llm.client import StreamComplete
        yield StreamComplete(self.chat(*args, **kwargs))


def _sdk_transport(author):
    """Actual LLMClient SDK objects/chunks; no parsed-response patching."""
    def transport(**kwargs):
        messages = kwargs["messages"]
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        visible = [m for m in messages if m["role"] != "system"]
        result = author.chat(visible, system=system, tools=kwargs.get("tools"))
        calls = [NS(id=c.id, type="function", function=NS(name=c.name,
                    arguments=c.raw_arguments or json.dumps(c.arguments, ensure_ascii=False))) for c in result.tool_calls]
        if not kwargs.get("stream"):
            return NS(choices=[NS(message=NS(content=result.text, tool_calls=calls, reasoning_content=""),
                                  finish_reason="tool_calls" if calls else "stop")], usage=None)
        def chunks():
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
    from data_agent.agent.loop import SuspendedForConfirmation
    response = loop.run_turn_structured(request)
    assert not isinstance(response, SuspendedForConfirmation)
    return response.content


@pytest.mark.parametrize("client_route", ["direct", "sdk"])
@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("case", list(CASES))
def test_original_unknown_first_answer_uses_one_review_even_with_knowledge_or_empty_proposal(engine, client_route, streaming, case):
    from data_agent.agent.publication.runtime import read_answer
    loop, _ = engine
    source = loop.context.workspace.get("orders").copy(deep=True)
    assert len(source) == 12 and source["amount"].sum() == 180
    loop.context.analysis_state.route_proposals = [{"id": "old_route", "label": "Revenue trend", "direction": "trend"}]
    author = _FixedFirstAnswer(case)
    _install(loop, author, client_route)
    body = _run(loop, author.request, streaming)
    state = loop.context.analysis_state
    assert len(author.main_views) == 1 and len(author.audit_requests) == 1
    assert len(author.authorization_requests)==1
    assert loop._publication_audit_used is True
    assert not state.tool_receipts and not state.pending_confirmations and not state.analysis_plan
    assert state.route_proposals == [{"id": "old_route", "label": "Revenue trend", "direction": "trend"}]
    assert loop.context.workspace.get("orders").equals(source)
    roots = [r for r in state.answer_requirements if r.get("request_root")]
    assert len(roots) == 1 and roots[0]["original_text"] == author.request
    request_parts = [p for p in author.audit_requests[0]["parts"] if p.get("request_root")]
    assert len(request_parts) == 1 and request_parts[0]["text"] == author.request
    assert request_parts[0]["source_turn"] == roots[0]["source_message_ref"]
    assert public_request_original(author.main_views[0])[1] == author.request
    assert len(state.accepted_answers) == 1
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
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
        assert not [p for p in author.audit_requests[0]["parts"] if p.get("kind") == "text"]
    if case == "review_unavailable":
        assert answer["audit_status"] == "unavailable" and CONCEPT_TEXT not in body
    assert read_answer(loop.session_id, state.accepted_answers[-1]) == answer
    assert len(author.audit_requests) == 1, "Reading AcceptedAnswer adds no review"


@pytest.mark.parametrize("client_route", ["direct", "sdk"])
@pytest.mark.parametrize("streaming", [False, True])
def test_same_concept_in_new_request_cannot_borrow_prior_request_review(engine, client_route, streaming):
    from data_agent.agent.publication.runtime import read_answer
    loop, _ = engine
    author = _FixedFirstAnswer("concept")
    _install(loop, author, client_route)
    first_body = _run(loop, author.request, streaming)
    first_ref = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    first_answer = read_answer(loop.session_id, first_ref)
    assert first_answer["body"] == first_body and len(author.audit_requests) == 1
    assert len(author.authorization_requests)==1
    second_body = _run(loop, author.request, streaming)
    assert len(author.main_views) == len(author.audit_requests) == 2
    assert public_request_original(author.main_views[0])[0] != public_request_original(author.main_views[1])[0]
    second = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert second["body"] == second_body and all(o["status"] == "answered" for o in second["requirement_outcomes"])
    assert second["source_snapshot"]["turn_id"] != first_answer["source_snapshot"]["turn_id"]
    assert read_answer(loop.session_id, first_ref) == first_answer
    assert not loop.context.analysis_state.tool_receipts
