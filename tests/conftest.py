"""Fail-closed defaults shared by the normal offline pytest suite."""
from __future__ import annotations

import os

import pytest


# The poison code resolves this name in each original owner's globals.
_o01_retired_calls: list[str]


@pytest.fixture
def no_retired_intent_decision(monkeypatch):
    """Reject the retired semantic owner, including previously captured aliases."""
    from data_agent.agent import intent, llm_intent

    calls = []

    def forbidden(*args, **kwargs):
        _o01_retired_calls.append('retired_intent_decision')
        raise AssertionError('The retired intent classifier cannot decide a current request.')

    for fn in (intent.plan_turn_intent, intent._try_llm_classify, llm_intent.classify_intent_llm):
        assert not fn.__closure__ and not forbidden.__closure__
        monkeypatch.setitem(fn.__globals__, '_o01_retired_calls', calls)
        monkeypatch.setattr(fn, '__code__', forbidden.__code__)
    yield
    assert calls == [], 'A caught classifier failure must not hide use of its old decision path.'


os.environ.update({
    "API_BASE": "http://127.0.0.1:9",
    "API_KEY": "data-agent-offline-no-provider",
    "GOLDEN_LIVE_SMOKE": "0",
    "DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED": "0",
    # Explicit synthetic endpoint capacity; never used to authorize transport.
    "MODEL_CONTEXT_TOKENS": "1000000",
    "MODEL_MAX_OUTPUT_TOKENS": "128000",
    "MODEL_TOKENIZER": "tiktoken:o200k_base",
})


@pytest.fixture(autouse=True)
def forbid_unmocked_provider_requests(monkeypatch):
    """Make accidental LLM calls fail immediately instead of waiting on I/O."""
    from data_agent.llm import client

    def forbidden_provider_call(*args, **kwargs):
        raise RuntimeError("Offline pytest forbids unmocked Provider requests")

    monkeypatch.setattr(client, "completion", forbidden_provider_call)
