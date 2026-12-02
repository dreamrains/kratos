"""B.7: every measurement selector must collect a real node (Q34).

The m06_three_cards selector still named the bare [exact-http] id after the real
test became parametrised by (author, route), so it collected nothing and the
scenario silently measured an empty set.
"""
import subprocess
import sys

import pytest

from scripts.testing.measure_sdk_frames import SCENARIOS
from scripts.testing.run_regression import QUICK_TESTS, SLOW_TESTS


def _collects(node):
    result = subprocess.run([sys.executable, '-m', 'pytest', node, '--collect-only', '-q'],
                            capture_output=True, text=True)
    return result.returncode == 0, (result.stdout or '') + (result.stderr or '')


@pytest.mark.parametrize('name', sorted(SCENARIOS))
def test_each_sdk_scenario_selector_collects_a_real_node(name):
    node = SCENARIOS[name]
    ok, output = _collects(node)
    assert ok, f'{name} selects nothing: {node}\n{output[-600:]}'
    assert 'no tests ran' not in output, f'{name} selects nothing: {node}'


def test_the_m06_selector_names_the_author_parameterised_variant():
    """The real node carries an author; the bare route id would not collect."""
    node = SCENARIOS['m06_three_cards']
    assert 'matrix_sdk' in node or 'browser_script_sdk' in node, node
    assert node.endswith(']'), node


def test_m05_measurement_uses_original_repeated_continue_and_exact_rewrite():
    assert SCENARIOS['m05_exact_rewrite'] == (
        'tests/test_completed_business_continuation.py::'
        'test_repeated_continue_and_exact_rewrite_keep_the_original_completion_anchor')


def test_measurement_fails_on_missing_frames_and_preserves_independent_results(tmp_path, monkeypatch):
    import json
    from pathlib import Path
    from scripts.testing import measure_sdk_frames as measure

    def run_child(command, *, env, **kwargs):
        node = command[4]
        if node == 'failed':
            return subprocess.CompletedProcess(command, 1, '', 'failed node')
        if node == 'measured':
            frame = dict(purpose='main', tool_count=1, tool_schema_bytes=10,
                         system_bytes=20, history_bytes=30, request_bytes=60)
            Path(env['DATA_AGENT_SDK_METRICS']).write_text(json.dumps(frame) + '\n', encoding='utf-8')
        return subprocess.CompletedProcess(command, 0, '', '')

    monkeypatch.setattr(measure, 'ROOT', tmp_path)
    monkeypatch.setattr(subprocess, 'run', run_child)
    monkeypatch.setattr(measure, 'SCENARIOS', {'absent': 'absent', 'measured': 'measured'})
    assert measure.main(['--out', 'first']) == 1
    first = json.loads((tmp_path / 'first/baseline.json').read_bytes())['scenarios']
    assert first['absent']['measurement'] == 'no_frames'
    assert first['measured']['measurement'] == 'valid' and first['measured']['calls'] == 1
    monkeypatch.setattr(measure, 'SCENARIOS', {'failed': 'failed'})
    assert measure.main(['--out', 'second']) == 1
    failed = json.loads((tmp_path / 'second/baseline.json').read_bytes())['scenarios']['failed']
    assert failed['measurement'] == 'node_failed' and failed['exit_code'] == 1


def test_quick_and_slow_selectors_still_have_live_consumers_and_collect():
    assert QUICK_TESTS and SLOW_TESTS
    assert all(isinstance(node, str) and '::' in node for node in QUICK_TESTS)
    ok, output = _collects(QUICK_TESTS[0])
    assert ok, output[-400:]
