"""SSE completion is a durable publication boundary."""

from __future__ import annotations

import json
import math
from threading import Event

from data_agent.web.blueprints.chat import _feed_events
from data_agent.web.event_bus import EventQueue, SSEEvent
from tests.test_trusted_publication_semantics import engine  # noqa: F401


class _Loop:
    session_id = "publication-order"
    messages: list[dict] = []

    def __init__(self) -> None:
        self.save_count = 0
        self._interrupt_event = Event()

    def _auto_save(self) -> None:
        self.save_count += 1


class _Queue:
    def __init__(self, loop: _Loop) -> None:
        self.loop = loop
        self.events = []
        self.save_count_at_turn_end = None
        self.closed = False

    def put(self, event) -> None:
        self.events.append(event)
        if event.event == "turn_end":
            self.save_count_at_turn_end = self.loop.save_count

    def close(self) -> None:
        self.closed = True


def test_turn_end_is_emitted_only_after_a_durable_save(tmp_path, monkeypatch):
    from data_agent.agent.execution import TurnExecution
    from data_agent.session.run_state import RunStates

    monkeypatch.setattr("data_agent.session.history._sessions_dir", lambda: tmp_path)
    loop = _Loop()
    runs = RunStates()
    execution = TurnExecution(loop, runs, runs.begin(loop.session_id, "turn-publication-order"))
    queue = _Queue(loop)

    _feed_events(
        queue,
        loop,
        "turn-publication-order",
        execution.stream(iter(({"type": "text_delta", "text": "durable final answer"},))),
        runs,
    )

    assert [event.event for event in queue.events] == ["text_delta", "turn_end"]
    assert queue.save_count_at_turn_end == 1
    assert queue.events[-1].data["status"] == "failed"
    assert queue.closed is True


def test_event_queue_serializes_non_finite_tool_values_as_strict_json_null():
    queue = EventQueue()
    queue.put(SSEEvent("tool_result", {"web": {"score": math.nan, "bounds": [math.inf, -math.inf]}}))
    queue.close()

    raw = "".join(queue.iter())
    payload = next(line[6:] for line in raw.splitlines() if line.startswith("data: "))
    decoded = json.loads(payload, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))

    assert "NaN" not in raw and "Infinity" not in raw
    assert decoded == {"web": {"score": None, "bounds": [None, None]}}


def test_event_queue_emits_comment_keepalive_without_fabricating_product_events():
    queue = EventQueue()
    stream = queue.iter(heartbeat_interval_seconds=0.001)

    assert next(stream) == ": keepalive\n\n"
    queue.put(SSEEvent("turn_end", {"status": "completed"}))
    queue.close()
    remainder = "".join(stream)

    assert "event: turn_end" in remainder
    assert '"status": "completed"' in remainder


def test_a_busy_session_still_refuses_a_direct_second_request(engine):
    """Queueing is the page's behaviour; the API contract stays a refusal."""
    from data_agent.web.app import create_app
    from data_agent.session.run_state import RunStates

    loop, _ = engine
    app = create_app()
    app.config["TESTING"] = True
    runs = RunStates()
    runs.begin(loop.session_id, "in_flight")
    app.config["agent_manager"].runs = runs
    response = app.test_client().post("/api/chat", json={
        "session_id": loop.session_id, "message": "第二个问题"})
    assert response.status_code == 409, response.get_json()


def test_missing_history_and_run_state_reads_have_no_filesystem_side_effect(engine):
    from data_agent.session.history import load_canonical_history, load_session
    from data_agent.session.run_state import RunStates

    _, cfg = engine
    path = cfg.sessions_resolved / "unstarted"
    assert not path.exists()
    assert not load_canonical_history("unstarted").messages
    assert load_session("unstarted") is None
    assert RunStates().snapshot("unstarted") == {}
    assert not path.exists()
