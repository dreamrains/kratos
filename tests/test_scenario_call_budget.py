"""One authoritative physical ledger, with isolated frozen scenario budgets."""
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize('caps', [{'M01': 20, 'M02': 20}, {'M01': 8, 'M02': 3}])
def test_each_scenario_stops_at_its_frozen_physical_budget(tmp_path, monkeypatch, caps):
    import json
    from data_agent.agent import context
    from scripts.testing.run_p08_real_matrix import ProviderLedger
    from scripts.testing import run_p08_http_matrix as driver
    owner = SimpleNamespace(session_id='first')
    monkeypatch.setattr(context,'get_current_context',lambda:owner)
    total = sum(caps.values())
    ledger = ProviderLedger(tmp_path/'provider-calls.jsonl',total,scenario_caps=caps)
    physical = []
    call = ledger.wrap(lambda **kwargs: physical.append(1) or {'value':'original'})
    ledger.begin_scenario('M01')
    for _ in range(caps['M01']):call()
    with pytest.raises(RuntimeError,match='scenario physical call cap'):call()
    assert len(physical)==ledger.count==caps['M01'] and not ledger._pending and not ledger._provider_fault
    owner.session_id='second'
    ledger.begin_scenario('M02')
    for _ in range(caps['M02']):call()
    with pytest.raises(RuntimeError,match='scenario physical call cap'):call()
    assert len(physical)==ledger.count==total and ledger._scenario_counts==caps
    wire = ledger.path.read_text('utf-8')
    monkeypatch.setattr(driver.requests, 'get', lambda *_, **__: SimpleNamespace(
        text=wire, raise_for_status=lambda: None))
    assert driver._ledger_state('http://offline', total, tmp_path, scenario_caps=caps) == {
        'started': total, 'dispatched': total, 'completed': total, 'failed': 0, 'denied': 0,
        'scenario_cap_reached': ['M01', 'M02'], 'scenario_counts': caps}
    denied = [row for line in wire.splitlines() if (row := json.loads(line))['event'] == 'scenario_cap_reached']
    assert [row['physical_calls'] for row in denied] == list(caps.values())
    with pytest.raises(RuntimeError,match='next frozen scenario'):ledger.begin_scenario('M01')


def test_scenario_budget_cannot_override_global_fault_or_change_session_owner(tmp_path, monkeypatch):
    from data_agent.agent import context
    from scripts.testing.run_p08_real_matrix import ProviderLedger
    owner=SimpleNamespace(session_id='same')
    monkeypatch.setattr(context,'get_current_context',lambda:owner)
    ledger=ProviderLedger(tmp_path/'provider-calls.jsonl',40,scenario_caps={'M01':20,'M02':20})
    call=ledger.wrap(lambda **_: {'value':'original'})
    ledger.begin_scenario('M01');call()
    ledger.begin_scenario('M02')
    with pytest.raises(RuntimeError,match='scenario/session owner'):call()
    assert ledger.count==1 and ledger._provider_fault


def test_dispatch_window_blocks_the_next_call_and_preserves_closed_ledger(tmp_path, monkeypatch):
    import json
    from scripts.testing import run_p08_real_matrix as launcher

    clock = [10.0]
    monkeypatch.setattr(launcher.time, "monotonic", lambda: clock[0])
    ledger = launcher.ProviderLedger(tmp_path / "provider-calls.jsonl", 3, dispatch_window_seconds=5)
    physical = []
    call = ledger.wrap(lambda: physical.append(clock[0]) or {})
    clock[0] = 100.0
    call()
    clock[0] = 104.0
    call()
    clock[0] = 105.0
    with pytest.raises(RuntimeError, match="dispatch window expired"):
        call()
    rows = [json.loads(line) for line in ledger.path.read_text(encoding="utf-8").splitlines()]
    assert physical == [100.0, 104.0]
    assert [row["call_number"] for row in rows if row["event"] == "completed"] == [1, 2]
    assert rows[-1]["event"] == "denied" and rows[-1]["reason"] == "dispatch_window_expired"
    assert not ledger._pending


def test_unproven_stream_close_preserves_original_and_stops_the_batch(tmp_path):
    import json
    from scripts.testing.run_p08_real_matrix import ProviderLedger

    ledger = ProviderLedger(tmp_path / 'provider-calls.jsonl', 3)
    call = ledger.wrap(lambda **_: iter([{'choices': []}]))
    stream = call(stream=True)
    assert next(stream) == {'choices': []}
    assert stream.close() is False
    assert stream.close() is False
    assert ledger._pending == {1}
    with pytest.raises(RuntimeError, match='provider_failure_latched'):
        call(stream=True)
    rows = [json.loads(row) for row in ledger.path.read_text('utf-8').splitlines()]
    terminal, = [row for row in rows if row['event'] == 'stream_closed']
    assert terminal['received_chunks'] == 1 and terminal['response_complete'] is False
    assert json.loads((tmp_path / terminal['response_path']).read_text('utf-8')) == [{'choices': []}]
    assert ledger.count == 1
