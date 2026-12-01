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


def test_quick_and_slow_selectors_still_have_live_consumers_and_collect():
    assert QUICK_TESTS and SLOW_TESTS
    assert all(isinstance(node, str) and '::' in node for node in QUICK_TESTS)
    ok, output = _collects(QUICK_TESTS[0])
    assert ok, output[-400:]
