"""P4-09／B.9: the body draft streams, and a run-time message queues (Q26).

The review found the loop dropping body deltas (`elif ev["type"] == "text_delta":
continue`) and the page disabling its input while a turn ran, so neither a draft
nor a queued message was possible.

A draft is not a published answer: it carries no review, no save and no proof,
and it must never expose the author's control sections. These witnesses check
the guard directly and through the real streaming turn.
"""
import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine  # noqa: F401


def _stream(text, step):
    """Drive the real per-fragment guard the way the loop consumes a stream."""
    from data_agent.agent.loop import _visible_draft_delta
    seen, released, out = "", 0, ""
    for index in range(0, len(text), step):
        seen = text[:min(index + step, len(text))]
        piece, released = _visible_draft_delta(released, seen)
        out += piece
    return out


AUTHORED = ('```calculations\n[{"id": "twice", "op": "sum", "inputs": ["q1", "q1"]}]\n```\n\n'
            '两次合计为 [[value:twice]]。\n\n[[product:product_0]]\n\n这里解释口径。')


@pytest.mark.parametrize("step", [1, 2, 3, 5, 7, 20, 500])
def test_a_draft_never_exposes_a_control_section_at_any_split(step):
    """Split inside the fence, inside a marker, or across both."""
    visible = _stream(AUTHORED, step)
    assert "calculations" not in visible, visible
    assert '"id"' not in visible, visible
    assert "```" not in visible, visible
    # The prose the author wrote still arrives, whatever the fragment size.
    assert "两次合计为 [[value:twice]]。" in visible, visible
    assert "这里解释口径。" in visible, visible


def test_ordinary_prose_reaches_the_reader_as_it_arrives():
    """Without any control section the draft is simply the text."""
    assert _stream("你好，这是解释。", 1) == "你好，这是解释。"
    assert _stream("你好，这是解释。", 3) == "你好，这是解释。"


def test_a_half_written_reference_waits_for_its_close():
    """A value marker is not truncated into visible text."""
    from data_agent.agent.loop import _visible_draft_delta
    piece, released = _visible_draft_delta(0, "值为 [[val")
    assert piece == "值为 ", piece
    piece, released = _visible_draft_delta(released, "值为 [[value:q1]] 元。")
    assert piece == "[[value:q1]] 元。", piece


def test_the_streaming_turn_emits_a_labelled_draft_then_the_answer():
    """The real loop yields draft_delta for body text, never as the answer."""
    import pathlib
    import tempfile
    from data_agent import config as config_module
    from data_agent.config import AgentConfig
    from data_agent.agent.loop import AgentLoop
    from data_agent.llm.client import Response, StreamComplete, StreamTextDelta

    saved = config_module._config
    tmp = pathlib.Path(tempfile.mkdtemp())
    config_module._config = AgentConfig(PROJECT_DIR=tmp / "p", SESSIONS_DIR=tmp / "s")

    class Streamer:
        def __init__(self):
            self.calls = 0

        def chat(self, messages, system="", tools=None, **kwargs):
            self.calls += 1
            return Response(text=AUTHORED if self.calls > 1 else "")

        chat_once = chat

        def stream_chat_structured(self, *args, **kwargs):
            self.calls += 1
            for index in range(0, len(AUTHORED), 3):
                yield StreamTextDelta(AUTHORED[index:index + 3])
            yield StreamComplete(Response(text=AUTHORED))

    try:
        loop = AgentLoop(client=Streamer(), session_id="draft-witness")
        events = [e for e in loop.stream_turn("解释一下。") if e["type"] == "draft_delta"]
        draft = "".join(e["text"] for e in events)
        assert events, "the body draft must be emitted while streaming"
        assert "calculations" not in draft and "```" not in draft, draft
        assert "两次合计为" in draft, draft
    finally:
        config_module._config = saved


def test_a_busy_session_still_refuses_a_direct_second_request(engine):
    """Queueing is the page's behaviour; the API contract stays a refusal."""
    from data_agent.web.app import create_app
    from data_agent.web.run_state import RunStates

    loop, _ = engine
    app = create_app()
    app.config["TESTING"] = True
    runs = RunStates()
    runs.begin(loop.session_id, "in_flight")
    app.config["agent_manager"].runs = runs
    response = app.test_client().post("/api/chat", json={
        "session_id": loop.session_id, "message": "第二个问题"})
    assert response.status_code == 409, response.get_json()