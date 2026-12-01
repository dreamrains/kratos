"""Fail-closed defaults shared by the normal offline pytest suite."""
from __future__ import annotations

import os

import pytest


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


@pytest.fixture(autouse=True)
def record_sdk_frame_metrics(monkeypatch):
    """Opt-in only: record each physical request when a file is configured."""
    import os

    path = os.environ.get('DATA_AGENT_SDK_METRICS')
    if not path:
        yield
        return
    from data_agent.llm.client import LLMClient, _request_purpose, _request_frame
    real_init = LLMClient.__init__

    def measured_init(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        transport = getattr(self.transport, '_sdk_metrics_original', self.transport)
        if transport is not None:
            def measured(**request):
                from tests.support.sdk_metrics import record
                frame = _request_frame.get()
                record(request, purpose=_request_purpose.get(),
                       identity={'session_id': getattr(frame, 'session_id', None),
                                 'turn_id': getattr(frame, 'turn_id', None)})
                return transport(**request)
            measured._sdk_metrics_original = transport
            self.transport = measured
    monkeypatch.setattr(LLMClient, '__init__', measured_init)
    yield
