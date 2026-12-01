"""B.5 / T-03: measurement records the real SDK assembly, never a swapped author (Q32).

The review found conftest replacing AgentLoop.__setattr__ so that assigning a
test author was silently turned into an LLMClient, and measure_sdk_frames turning
that on with DATA_AGENT_SDK_METRICS_ADAPT_AUTHORS. Measured and unmeasured runs
therefore had different authors, which makes any frame comparison unsound.
"""
import os
import pathlib


def test_no_author_swap_switch_exists_anywhere():
    """The switch and the setattr hook are gone, not merely disabled."""
    root = pathlib.Path(__file__).resolve().parents[1]
    switch = 'ADAPT' + '_AUTHORS'   # assembled so this file is not its own offender
    offenders = []
    for base in ('src', 'tests', 'scripts'):
        for path in (root / base).rglob('*.py'):
            text = path.read_text(encoding='utf-8', errors='replace')
            if switch in text and path.name != pathlib.Path(__file__).name:
                offenders.append(str(path.relative_to(root)))
    assert not offenders, offenders
    conftest = (root / 'tests' / 'conftest.py').read_text(encoding='utf-8')
    assert "__setattr__" not in conftest, 'conftest must not hook AgentLoop.__setattr__'


def test_metrics_are_recorded_without_any_author_substitution(tmp_path, monkeypatch):
    """Frames come from the real client assembly the test itself builds."""
    import json
    from tests.support.sdk_metrics import record
    frames = tmp_path / 'frames.jsonl'
    monkeypatch.setenv('DATA_AGENT_SDK_METRICS', str(frames))
    record({'messages': [{'role': 'user', 'content': 'x'}], 'tools': []},
           purpose='main', identity={'session_id': 's', 'turn_id': 't'})
    rows = [json.loads(line) for line in frames.read_text(encoding='utf-8').splitlines() if line]
    assert rows and rows[-1]['purpose'] == 'main'


def test_the_agent_loop_assignment_keeps_the_object_it_was_given():
    """Assigning a fixed author must store that author, not a wrapper."""
    import pathlib as _p
    import tempfile
    from data_agent import config as config_module
    from data_agent.config import AgentConfig
    from data_agent.agent.loop import AgentLoop

    saved = config_module._config
    tmp = _p.Path(tempfile.mkdtemp())
    config_module._config = AgentConfig(PROJECT_DIR=tmp / 'p', SESSIONS_DIR=tmp / 's')
    try:
        class Author:
            def chat(self, *a, **k):
                raise AssertionError('not called')

        author = Author()
        loop = AgentLoop(client=object(), session_id='q32-probe')
        loop.client = author
        assert loop.client is author, 'the loop must hold the author it was given'
    finally:
        config_module._config = saved
