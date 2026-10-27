"""One authoritative physical ledger, with isolated frozen scenario budgets."""
from types import SimpleNamespace

import pytest


def test_each_scenario_has_twenty_physical_calls_without_borrowing_or_retry(tmp_path, monkeypatch):
    from data_agent.agent import context
    from scripts.testing.run_p08_real_matrix import ProviderLedger
    owner = SimpleNamespace(session_id='first')
    monkeypatch.setattr(context,'get_current_context',lambda:owner)
    ledger = ProviderLedger(tmp_path/'provider-calls.jsonl',40,scenario_caps={'M01':20,'M02':20})
    physical = []
    call = ledger.wrap(lambda **kwargs: physical.append(1) or {'value':'original'})
    ledger.begin_scenario('M01')
    for _ in range(20):call()
    with pytest.raises(RuntimeError,match='scenario physical call cap'):call()
    assert len(physical)==ledger.count==20 and not ledger._pending and not ledger._provider_fault
    owner.session_id='second'
    ledger.begin_scenario('M02')
    for _ in range(20):call()
    with pytest.raises(RuntimeError,match='scenario physical call cap'):call()
    assert len(physical)==ledger.count==40 and ledger._scenario_counts=={'M01':20,'M02':20}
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
