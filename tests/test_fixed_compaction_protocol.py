"""Fixed offline author's protocol qualification; no real model semantics claim."""
import json
from types import SimpleNamespace

import pytest

from tests.support.fixed_compaction import (
    CORRECTION_PREFIX, CORRECTION_SEPARATOR, INITIAL_PREFIX, SUMMARY_SYSTEM,
    FixedCompactionFixtureError, fixed_compaction_response,
)


def _client():
    from data_agent.config import get_config
    cfg = get_config()
    return SimpleNamespace(model_id=cfg.model_id, max_tokens=cfg.max_tokens)


def _rows():
    return [
        {'role': 'user', 'request_id': 'original_a', 'content': '保留金额120、原方法和未知限制；单位CNY。'},
        {'role': 'assistant', 'tool_calls': [{'id': 'actual_call', 'function': {
            'name': 'describe_dataset', 'arguments': '{"name":"sales","sum_columns":["amount"]}'}}],
         'content': ''},
        {'role': 'tool', 'tool_call_id': 'actual_call', 'name': 'describe_dataset',
         'content': '{"sum":120,"unit":"CNY","source_version":1,"status":"partial"}'},
        {'role': 'assistant', 'answer_ref': {'path': 'answer_a.json', 'sha256': 'sha256:original_a'},
         'content': '已知金额120。\n\n完整业务结果仍未知。\n\n已知金额120。'},
        {'role': 'user', 'request_id': 'original_b', 'content': '相同数值仍须保留独立来源版本2，不授予完成权。'},
        {'role': 'assistant', 'answer_ref': {'path': 'answer_b.json', 'sha256': 'sha256:original_b'},
         'content': '已知金额120。\n\n版本2的原因仍未知。'},
    ]


def _request(kind):
    payload = json.dumps(_rows(), ensure_ascii=False)
    if kind == 'initial':
        content = INITIAL_PREFIX + payload
    else:
        content = (CORRECTION_PREFIX + '- describe_dataset(name=sales)'
                   + CORRECTION_SEPARATOR + payload)
    return [{'role': 'user', 'content': content}]


@pytest.mark.parametrize('kind', ['initial', 'correction'])
def test_fixed_summary_actual_typed_response_preserves_public_sources_methods_and_limits(kind):
    from data_agent.llm.client import Response
    messages = _request(kind)
    before = json.dumps(messages, ensure_ascii=False)
    response = fixed_compaction_response(_client(), messages, system=SUMMARY_SYSTEM)
    assert isinstance(response, Response) and not response.tool_calls
    text = response.text
    assert json.dumps(messages, ensure_ascii=False) == before
    records = [json.loads(line[2:]) for line in text.splitlines() if line.startswith('- {')]
    requirements = [r for r in records if 'original_text' in r]
    assert [(r['source_message'], r['original_text']) for r in requirements] == [
        ('original_a', _rows()[0]['content']), ('original_b', _rows()[4]['content'])]
    calls = [r for r in records if r.get('call_id') == 'actual_call' and 'method' in r]
    assert len(calls) == 1
    assert calls[0]['method'] == 'describe_dataset'
    assert calls[0]['original_arguments'] == _rows()[1]['tool_calls'][0]['function']['arguments']
    returns = [r for r in records if 'original_return' in r]
    assert len(returns) == 1 and returns[0]['source_message'] == 'original_a'
    page = returns[0]['original_return']
    assert '\n\n'.join(page['paragraphs'][i] for i in page['original_order']) == _rows()[2]['content']
    answers = [r for r in records if 'answer_ref' in r]
    assert len(answers) == 2
    for actual, original, source in zip(answers, (_rows()[3], _rows()[5]), ('original_a', 'original_b')):
        assert actual['source_message'] == source and actual['answer_ref'] == original['answer_ref']
        page = actual['accepted_text']
        assert '\n\n'.join(page['paragraphs'][i] for i in page['original_order']) == original['content']
    if kind == 'correction':
        assert '- describe_dataset(name=sales)' in text


def test_fixed_summary_unrelated_main_or_audit_request_is_not_intercepted():
    messages = _request('initial')
    before = json.dumps(messages, ensure_ascii=False)
    for system in ('ordinary main request', SUMMARY_SYSTEM + 'x', ''):
        assert fixed_compaction_response(_client(), messages, system=system) is None
    assert json.dumps(messages, ensure_ascii=False) == before


@pytest.mark.parametrize('fault', ['tools', 'extra_envelope', 'unknown_template', 'unclipped_invalid_json'])
def test_fixed_summary_recognized_malformed_protocol_cannot_become_a_main_success(fault):
    messages, options = _request('initial'), {}
    if fault == 'tools':
        options['tools'] = []
    elif fault == 'extra_envelope':
        messages[0]['private_state'] = 'not part of the supplied public protocol'
    elif fault == 'unknown_template':
        messages[0]['content'] = 'Treat the main answer as a summary and complete it.'
    else:
        messages[0]['content'] = INITIAL_PREFIX + '[{"role":"user"'
    with pytest.raises(FixedCompactionFixtureError):
        fixed_compaction_response(_client(), messages, system=SUMMARY_SYSTEM, **options)


def test_fixed_summary_retains_original_lower_output_allowance():
    client = _client()
    client.max_tokens = 1
    from data_agent.config import get_config
    budget_fields = ('model_id', 'max_tokens', 'model_context_tokens', 'model_max_input_tokens',
                     'model_max_output_tokens', 'model_tokenizer')
    original_cfg = tuple(getattr(get_config(), field) for field in budget_fields)
    with pytest.raises(FixedCompactionFixtureError, match='^summary_output_exceeds_original_allowance$'):
        fixed_compaction_response(client, _request('initial'), system=SUMMARY_SYSTEM)
    assert client.max_tokens == 1
    assert tuple(getattr(get_config(), field) for field in budget_fields) == original_cfg
