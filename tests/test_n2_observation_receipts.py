"""Observation must not promote progress, a failed notice or stale content."""
import json

import pytest

from scripts.testing import run_p08_http_matrix as driver
from scripts.testing.p08_scenario_audit import audit_run_dir


@pytest.mark.parametrize('status', ['completed', 'failed', 'suspended'])
def test_current_projection_changes_are_observed_without_signing_usefulness(monkeypatch, status):
    state = {'session_id': 'owned', 'turn_id': 'current', 'status': status}
    events = [('turn_start', dict(state, status='running'))]
    events += [('products_changed', {})] * 4
    events += [('turn_end', dict(state, reply_content='saved body or failure notice'))]

    class Stream:
        headers = {'X-Data-Agent-Session-Id': 'owned'}
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def raise_for_status(self): pass
        def iter_lines(self, **kwargs):
            for name, value in events:
                yield 'event: ' + name
                yield 'data: ' + json.dumps(value)
                yield ''

    bodies = iter([('previous', 'old answer'), ('current', 'incidental row count'),
                   ('current', 'incidental row count'), ('current', 'requested comparison')])
    def read(method, url):
        if url.endswith('/run-state'): return state
        assert method == 'GET' and url.endswith('/owned/analysis')
        turn, content = next(bodies)
        return {'inflight_reply': {'turn_id': turn, 'content': content}}
    monkeypatch.setattr(driver.requests, 'post', lambda *a, **k: Stream())
    monkeypatch.setattr(driver, '_json', read)
    result = driver._chat('http://local', '/api/chat', {'session_id': 'owned'})
    observations = result['client_observations']
    visible = [r for r in observations if r['event'] == 'verified_result_visible']
    assert len(visible) == (3 if status == 'completed' else 2)
    assert [r['kind'] for r in visible[:2]] == ['verified_inflight'] * 2
    assert len({r['content_sha256'] for r in visible}) == len(visible)
    assert not any(r['event'] == 'first_useful_result' for r in observations)


@pytest.mark.parametrize('fault', ['none', 'duplicate', 'wrong_cap', 'wrong_order', 'unknown_event', 'unclosed'])
def test_frozen_scenario_markers_do_not_count_as_physical_calls(tmp_path, fault):
    freeze = {'execution_scope': ['M01', 'M03'], 'scenario_call_caps': {'M01': 20, 'M03': 20}}
    marker = {'at': 1.0, 'event': 'scenario_started', 'scenario': 'M01', 'cap': 20}
    if fault == 'wrong_cap': marker['cap'] = 21
    if fault == 'wrong_order': marker['scenario'] = 'M03'
    if fault == 'unknown_event': marker['event'] = 'unexpected_marker'
    rows = [marker] * (2 if fault == 'duplicate' else 1)
    rows += [{'at': 2.0, 'event': 'started', 'call_number': 1, 'session_id': 'owned',
              'scenario': 'M01', 'scenario_call_number': 1},
             {'at': 3.0, 'event': 'dispatched', 'call_number': 1}]
    if fault != 'unclosed': rows.append({'at': 4.0, 'event': 'stream_exhausted', 'call_number': 1})
    (tmp_path/'freeze.json').write_text(json.dumps(freeze), encoding='utf-8')
    (tmp_path/'provider-calls.jsonl').write_text('\n'.join(map(json.dumps, rows)), encoding='utf-8')
    report = audit_run_dir(tmp_path)
    check = next(c for c in report['run_checks'] if c['check'] == 'ledger_closed')
    assert check['passed'] is (fault == 'none')
