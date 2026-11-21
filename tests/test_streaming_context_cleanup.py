"""Context cleanup and durable delivery through the single publication path."""
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
import pytest
from data_agent.agent.context import AgentContext,get_current_context,use_agent_context
from data_agent.agent.loop import AgentLoop
from data_agent.session.workspace import Workspace
from tests.test_trusted_publication_runtime import AppClient


@pytest.fixture
def stream_loop(tmp_path,monkeypatch):
    from data_agent.config import get_config
    import data_agent.session.task_manager as module
    cfg=get_config()
    monkeypatch.setattr(cfg,"sessions_dir",tmp_path/"sessions")
    monkeypatch.setattr(cfg,"workspace_dir",tmp_path/"workspace")
    monkeypatch.setattr(module.task_manager,"_dir",tmp_path/"tasks")
    monkeypatch.setattr(module.task_manager,"_next_id_val",0)
    loop=AgentLoop(client=object(),session_id="stream-lifecycle")
    from data_agent.tools import task_tools
    assert task_tools.task_manager is module.task_manager
    class ControlledResponseClient(AppClient):
        def chat_once(self, messages, system='', response_format=None, **kwargs):
            if response_format == {'type': 'json_object'} and system.startswith('回答通用数据分析咨询或普通寒暄。只使用当前问题、通用知识'):
                from data_agent.llm.client import Response
                return Response(text='{"answer":"","needs_analysis":true}', finish_reason='stop')
            return super().chat_once(messages, system=system, response_format=response_format, **kwargs)
    loop.client=ControlledResponseClient(loop)
    return loop


@pytest.mark.parametrize("method",["stream_turn","resume_turn_streaming"])
@pytest.mark.parametrize("termination",["exhaustion","close","exception"])
@pytest.mark.parametrize("outer_context",[False,True],ids=["no-current","restore-outer"])
def test_streaming_context_is_bound_only_while_generator_runs(stream_loop,monkeypatch,method,termination,outer_context):
    loop=stream_loop
    if method=="resume_turn_streaming":
        # Lifecycle entry only; the actual durable response binding and replay
        # are covered by the runtime resolved/skipped/cancelled app cases.
        suspension=configure_resume(monkeypatch,loop)
    if termination=="exception":
        def explode(_round_num,*,streaming):
            yield {"type":"llm_call_start"}
            raise RuntimeError("stream exploded")
        monkeypatch.setattr(loop,"_model_round",explode)
    outer=AgentContext(session_id="outer",workspace=Workspace()) if outer_context else None
    def exercise():
        assert get_current_context() is outer
        declare_review_original(loop,original="什么是回归分析？")
        events=loop.stream_turn("什么是回归分析？") if method=="stream_turn" else loop.resume_turn_streaming(suspension.confirmation_id,"什么是回归分析？",expected_version=suspension.version,idempotency_key="lifecycle_answer_once")
        assert get_current_context() is outer
        try:
            event=next(events)
            assert event["type"]=="llm_call_start", event
            assert get_current_context() is loop.context
            if termination=="close": events.close()
            elif termination=="exception":
                with pytest.raises(RuntimeError,match="stream exploded"): list(events)
            else:
                remaining=list(events)
                assert any(e["type"]=="text_delta" for e in remaining)
                assert not any(e["type"]=="error" for e in remaining)
        finally: events.close()
        assert get_current_context() is outer
    if outer is None: exercise()
    else:
        with use_agent_context(outer): exercise()
    assert get_current_context() is None


def configure_resume(monkeypatch,loop):
    from tests.test_trusted_publication_runtime import request
    from data_agent.agent.confirmation.runtime import build_direct_question_candidate
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.agent.request_context import current_request_root
    from tests.support.publication_runtime import kernel_request_frame
    # Kernel lifecycle fixture, separate from the ordinary knowledge-turn
    # question policy. The existing loop owner binds and suspends the one card.
    with use_agent_context(loop.context):
        request(loop,"什么是回归分析？",kind="knowledge")
        frame=kernel_request_frame(loop,["ask_user_question"])
        root=current_request_root(loop.context.analysis_state,loop.messages)
        assert root is not None and root["source_message_ref"]==frame.request_id=="msg_runtime_0"
        assert root["original_text"]=="什么是回归分析？" and not root.get("uses_data")
        candidate=build_direct_question_candidate(session_id=loop.session_id,
            turn_id="lifecycle",message_version=len(loop.messages),request={
                "question":"本次交付需要解释哪个分析主题？", "options":[],
                "confirmation_type":"scope_confirmation",
                "blocking_reason":"交付主题由用户提供。"})
        suspension=confirmation_runtime.request_confirmation(loop, candidate)
        assert isinstance(suspension,SuspendedForConfirmation)
        records=confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records
        assert len(records)==1
        record=records[suspension.confirmation_id]
        assert record.status.value=="suspended" and record.version==suspension.version==2
        assert record.response is None
        binding=record.resolution_params["host_binding"]
        continuation=record.continuation_context
        assert binding["status"]=="request_only" and binding["session_id"]==loop.session_id
        assert binding["request_id"]==continuation["turn_id"]==loop._publication_turn_id
        assert root["id"] in continuation["requirement_ids"]
        return suspension


@pytest.mark.parametrize("method",["stream_turn","resume_turn_streaming"])
def test_final_stream_delta_is_persisted_before_it_is_yielded(stream_loop,monkeypatch,method):
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop=stream_loop
    if method=="resume_turn_streaming": suspension=configure_resume(monkeypatch,loop)
    declare_review_original(loop,original="什么是回归分析？")
    events=loop.stream_turn("什么是回归分析？") if method=="stream_turn" else loop.resume_turn_streaming(suspension.confirmation_id,"什么是回归分析？",expected_version=suspension.version,idempotency_key="lifecycle_answer_once")
    observed=[]
    seen=[]
    try:
        for event in events:
            seen.append(event)
            if event["type"]!="text_delta": continue
            observed.append(event["text"])
            stored=load_session(loop.session_id)["messages"][-1]
            assert stored["content"]==event["text"]
            assert read_answer(loop.session_id,stored["answer_ref"])["body"]==event["text"]
        assert len(observed)==1 and "回归" in observed[0], seen
        if method=="stream_turn":
            saved=load_session(loop.session_id)["messages"]
            original,=[m for m in saved if m.get("role")=="user" and m.get("request_id")]
            root,=[r for r in loop.context.analysis_state.answer_requirements if r.get("request_root")]
            assert root["source_message_ref"]==original["request_id"]
            assert root["original_text"]==original["content"]=="什么是回归分析？"
            assert not root.get("consultation_only")
    finally: events.close()
    assert get_current_context() is None


def test_explicit_card_resumes_original_after_short_input_and_independent_topic(stream_loop, monkeypatch):
    from copy import deepcopy
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.web.agent_manager import AgentManager
    from tests.test_n2_consultation_review_boundary import FixedAuthor, turn

    loop = stream_loop
    card = configure_resume(monkeypatch, loop)
    for question, reply in [
        ('好的', '收到。'),
        ('另一个问题，什么是右偏分布？', '右偏分布的右尾较长。'),
    ]:
        body, events = turn(loop, question, FixedAuthor(reply), True)
        assert body == reply
        assert not any(e['type'] == 'suspended' for e in events)
    stored = confirmation_runtime.confirmation_service(loop).get(loop.session_id, card.confirmation_id)
    assert stored.status.value == 'suspended' and stored.response is None
    originals = deepcopy(loop.context.analysis_state.accepted_answers)
    author = FixedAuthor('回归分析用于刻画变量之间的条件关系。')
    cold = AgentManager(client_factory=lambda **_: author).get_or_create(session_id=loop.session_id)
    events = list(cold.resume_turn_streaming(card.confirmation_id, '解释回归',
                  expected_version=card.version, idempotency_key='n2-exact-card'))
    assert any(e['type'] == 'text_delta' for e in events), events
    accepted = cold._accepted_answer
    assert accepted['source_snapshot']['requirements'][0]['source_request'] == '什么是回归分析？'
    assert [r['confirmation_id'] for r in accepted['source_snapshot']['confirmation_refs']] == [card.confirmation_id]
    assert cold.context.analysis_state.accepted_answers[:2] == originals
    assert all(read_answer(loop.session_id, ref) for ref in originals)
    stored = confirmation_runtime.confirmation_service(cold).get(loop.session_id, card.confirmation_id)
    assert stored.status.value == 'resolved' and stored.response == '解释回归'
    assert len(author.generations) == 1
    again = list(cold.resume_turn_streaming(card.confirmation_id, '解释回归',
                 expected_version=card.version, idempotency_key='n2-exact-card'))
    assert any(e.get('text') == accepted['body'] for e in again), again
    assert len(author.generations) == 1
    canonical = load_session(loop.session_id)['messages']
    assert sum(m.get('confirmation_request_id') is not None for m in canonical) == 1
