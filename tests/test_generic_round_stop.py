"""The generic 310-round stop is the only remaining round ceiling.

Plan 7.2.2 removed the fixed-round wrap-up nudge and the 300-round forced-summary
reminder; the generic safety valve at loop.py (round_num >= 310) stayed. When the
wrap-up witnesses were retired in ce2ab768 this stop lost its only coverage, so
it is witnessed here against the live loop rather than assumed.

The fixture is a model that always proposes the same harmless read. A real turn
must end in the generic stop instead of looping forever, and the stop must be
reported as an error rather than as a completed answer.
"""
from tests.test_trusted_publication_semantics import engine


class _NeverFinishes:
    """Always proposes one more call; never authors a terminal answer."""

    def __init__(self):
        self.rounds = 0

    def chat(self, messages, system='', tools=None, **kwargs):
        from data_agent.llm.client import Response, ToolCall
        from tests.support.fixed_compaction import fixed_compaction_response
        compacted = fixed_compaction_response(self, messages, system=system, tools=tools, **kwargs)
        if compacted is not None:
            return compacted
        self.rounds += 1
        offered = {(t.get('function') or t)['name'] for t in tools or []}
        if 'list_data' not in offered:
            return Response(tool_calls=[ToolCall('round_%d_search' % self.rounds, 'tool_search',
                                                 {'keyword': 'list_data'})])
        return Response(tool_calls=[ToolCall('round_%d_list' % self.rounds, 'list_data', {})])

    def stream_chat_structured(self, *args, **kwargs):
        from data_agent.llm.client import StreamComplete
        yield StreamComplete(self.chat(*args, **kwargs))


def test_the_generic_round_stop_ends_a_turn_that_never_finishes(engine):
    loop, _ = engine
    model = _NeverFinishes()
    loop.client = model
    # Enter through the host's own turn preparation so the request budget,
    # publication turn id and request root exist; the loop refuses a model round
    # without them.
    loop._reset_turn_tracking()
    loop._begin_turn_input('列出当前数据。')
    loop._prepare_analysis_turn('列出当前数据。')
    events = list(loop._run_events('列出当前数据。', streaming=False))
    errors = [e for e in events if e.get('type') == 'error']
    assert errors, 'a turn that never finishes must end in the generic stop'
    assert any('安全轮次上限' in str(e.get('message')) for e in errors), errors
    # The stop is a refusal, not a completed answer.
    assert not any(e.get('type') == 'turn_end' and e.get('status') == 'completed' for e in events)
    # It fired at the documented ceiling, not earlier.
    assert model.rounds >= 310, model.rounds