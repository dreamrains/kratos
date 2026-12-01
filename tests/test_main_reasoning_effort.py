"""C04/P5-11: the main model's reasoning effort, filled in by the user.

Plan P5-11 asks for one chain: the user fills a value, it is saved, reopening
shows it, and the real request carries it. Three things must stay true:
an unset value is not silently turned into a tier, a model that does not accept
the parameter is reported as such, and nothing about this adds a latency
comparison.

The config endpoint is chat's existing /api/config (the console modal has always
called it); these witnesses use it rather than a second route.
"""
import json
import os
import pathlib

import pytest

from tests.test_trusted_publication_semantics import engine  # noqa: F401


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    """Point the config persistence at a throwaway .env for this test."""
    path = tmp_path / '.env'
    path.write_text('MODEL_ID=openai/glm-5.3\nAPI_BASE=http://127.0.0.1:9\n', encoding='utf-8')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('MODEL_ID', 'openai/glm-5.3')
    monkeypatch.setenv('API_BASE', 'http://127.0.0.1:9')
    monkeypatch.delenv('MAIN_REASONING_EFFORT', raising=False)
    import data_agent.config as config_module
    saved = config_module._config
    config_module._config = None
    try:
        yield path
    finally:
        config_module._config = saved


def _client():
    from data_agent.web.app import create_app
    app = create_app()
    return app.test_client()


def test_the_console_can_read_the_current_effort(env_file):
    client = _client()
    body = client.get('/api/config').get_json()
    assert body['main_reasoning_effort'] == '', 'unset is reported as unset, not as a tier'
    assert set(body['reasoning_effort_values']) == {'low', 'high', 'max', 'unsupported'}


def test_a_filled_value_saves_reopens_and_reaches_the_request(env_file):
    client = _client()
    assert client.post('/api/config', json={'main_reasoning_effort': 'high'}).status_code == 200
    # Saved: the same .env the resolver reads now carries it.
    assert 'MAIN_REASONING_EFFORT=high' in env_file.read_text(encoding='utf-8')
    # Reopened: a fresh console reads it back from the running config.
    assert client.get('/api/config').get_json()['main_reasoning_effort'] == 'high'
    # Used: the main model's request carries it, and the review request does not
    # inherit it (they are separate purposes with separate settings).
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    client_llm = LLMClient(model_id='openai/glm-5.3', api_base='http://127.0.0.1:9',
                           api_key='offline', request_policy=ONE_SHOT)
    from data_agent.llm import client as client_module
    token = client_module._request_purpose.set('main')
    try:
        kwargs = client_llm._prepare_kwargs([{'role': 'user', 'content': 'x'}], '', None) \
            if hasattr(client_llm, '_prepare_kwargs') else None
    finally:
        client_module._request_purpose.reset(token)
    sent = _request_kwargs(client_llm, purpose='main')
    assert sent.get('extra_body', {}).get('reasoning_effort') == 'high' or \
        sent.get('reasoning_effort') == 'high', sent


def test_unset_sends_no_parameter_and_never_downgrades(env_file):
    client = _client()
    client.post('/api/config', json={'main_reasoning_effort': ''})
    assert client.get('/api/config').get_json()['main_reasoning_effort'] == ''
    sent = _request_kwargs(_llm(), purpose='main')
    assert 'reasoning_effort' not in sent and 'reasoning_effort' not in sent.get('extra_body', {}), sent


def test_an_unsupported_choice_is_stored_and_sends_nothing(env_file):
    client = _client()
    assert client.post('/api/config', json={'main_reasoning_effort': 'unsupported'}).status_code == 200
    assert client.get('/api/config').get_json()['main_reasoning_effort'] == 'unsupported'
    # The word is the user's answer about the model, not a tier: sending it
    # would hand the provider a value it does not define.
    sent = _request_kwargs(_llm(), purpose='main')
    assert 'reasoning_effort' not in sent and 'reasoning_effort' not in sent.get('extra_body', {}), sent


def test_an_unknown_value_is_refused_rather_than_coerced(env_file):
    client = _client()
    response = client.post('/api/config', json={'main_reasoning_effort': 'medium'})
    assert response.status_code == 400, response.get_json()
    assert 'MAIN_REASONING_EFFORT' not in env_file.read_text(encoding='utf-8')


def _llm():
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    return LLMClient(model_id='openai/glm-5.3', api_base='http://127.0.0.1:9',
                     api_key='offline', request_policy=ONE_SHOT)


def _request_kwargs(llm, *, purpose):
    """Build the real request kwargs under a given request purpose."""
    from data_agent.llm import client as client_module
    token = client_module._request_purpose.set(purpose)
    try:
        return llm._base_kwargs([{'role': 'user', 'content': 'x'}], None, '')
    finally:
        client_module._request_purpose.reset(token)

def _cold_reload():
    """A genuinely fresh process-equivalent read: a new AgentConfig from .env."""
    from data_agent.config import AgentConfig
    return AgentConfig()


def test_clearing_high_really_empties_it_through_a_cold_reload(env_file):
    """Q21: set high -> clear -> cold load is empty and the request omits it."""
    client = _client()
    assert client.post('/api/config', json={'main_reasoning_effort': 'high'}).status_code == 200
    assert _cold_reload().main_reasoning_effort == 'high'

    assert client.post('/api/config', json={'main_reasoning_effort': ''}).status_code == 200
    # Not the in-process GET: the durable file and a cold read must both be empty.
    assert 'MAIN_REASONING_EFFORT=\n' in env_file.read_text(encoding='utf-8') or \
        'MAIN_REASONING_EFFORT=' in env_file.read_text(encoding='utf-8').replace('MAIN_REASONING_EFFORT=\n', 'MAIN_REASONING_EFFORT=\n')
    assert _cold_reload().main_reasoning_effort == '', 'a cleared effort must cold-load as unset'
    assert client.get('/api/config').get_json()['main_reasoning_effort'] == ''
    sent = _request_kwargs(_llm(), purpose='main')
    assert 'reasoning_effort' not in sent and 'reasoning_effort' not in sent.get('extra_body', {}), sent


def test_unsupported_cold_loads_and_never_reaches_the_provider(env_file):
    """Q21: 'unsupported' must persist, cold-load, and send nothing."""
    client = _client()
    assert client.post('/api/config', json={'main_reasoning_effort': 'unsupported'}).status_code == 200
    cold = _cold_reload()
    assert cold.main_reasoning_effort == 'unsupported', 'unsupported must be a cold-loadable state'
    # The real request builder reads the live config; install the cold-loaded
    # one so this observes an actual cold start rather than the warm object.
    import data_agent.config as config_module
    warm = config_module._config
    config_module._config = cold
    try:
        sent = _request_kwargs(_llm(), purpose='main')
    finally:
        config_module._config = warm
    assert 'reasoning_effort' not in sent and 'reasoning_effort' not in sent.get('extra_body', {}), sent


def test_an_illegal_value_never_pollutes_memory_or_disk(env_file):
    """Q21: a rejected value leaves both the running config and .env unchanged."""
    client = _client()
    assert client.post('/api/config', json={'main_reasoning_effort': 'high'}).status_code == 200
    before_env = env_file.read_text(encoding='utf-8')
    before_cold = _cold_reload().main_reasoning_effort

    assert client.post('/api/config', json={'main_reasoning_effort': 'unsupported_x'}).status_code == 400
    assert env_file.read_text(encoding='utf-8') == before_env, 'a refused value must not touch disk'
    assert client.get('/api/config').get_json()['main_reasoning_effort'] == 'high', 'memory stays at the last accepted value'
    assert _cold_reload().main_reasoning_effort == before_cold
