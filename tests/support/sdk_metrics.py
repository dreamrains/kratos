"""Opt-in measurement of the actual outbound SDK frame.

Set ``DATA_AGENT_SDK_METRICS`` to a file path to record one JSON line per
physical request. Nothing is recorded when the variable is unset, so the
normal offline suite keeps its exact behaviour and cost.
"""
from __future__ import annotations

import json
import os
import itertools
import threading
import hashlib
from copy import deepcopy

_sequence = itertools.count(1)
_lock = threading.Lock()


def _token_count(text):
    """Local estimate only; None when no tokenizer is available."""
    try:
        import tiktoken
        return len(tiktoken.get_encoding(os.environ.get('MODEL_TOKENIZER', 'o200k_base')
                                         .split(':', 1)[-1]).encode(text))
    except Exception:  # noqa: BLE001 - measurement must never fail a test
        return None


def record(kwargs, *, purpose=None, identity=None):
    path = os.environ.get('DATA_AGENT_SDK_METRICS')
    if not path:
        return
    messages = list(kwargs.get('messages') or [])
    system = kwargs.get('system')
    if system is None and messages and messages[0].get('role') == 'system':
        system = messages[0].get('content')
        messages = messages[1:]
    system = system if isinstance(system, str) else json.dumps(system or '', ensure_ascii=False, default=str)
    visible = messages
    tools = kwargs.get('tools') or []
    body = {key: value for key, value in kwargs.items() if key not in {'api_key', 'api_base'}}
    request_text = json.dumps(body, ensure_ascii=False, default=str)
    row = {
        'purpose': purpose,
        'identity': identity or {},
        'measurement_boundary': 'sdk_transport_dispatch',
        'tool_count': len(tools),
        'tool_schema_bytes': len(json.dumps(tools, ensure_ascii=False, default=str).encode()),
        'tool_names': [((tool.get('function') or tool).get('name')) for tool in tools],
        'system_bytes': len(system.encode()),
        'history_messages': len(visible),
        'history_bytes': len(json.dumps(visible, ensure_ascii=False, default=str).encode()),
        'request_bytes': len(request_text.encode()),
        'request_tokens_estimate': _token_count(request_text),
        'system_tokens_estimate': _token_count(system),
    }
    if purpose == 'main' and '<tool_catalogue>\n' in system:
        from data_agent.tools.registry import registry
        from data_agent.agent.loop import catalogue_text
        current = catalogue_text(registry)
        legacy = json.dumps(registry.catalogue(), ensure_ascii=False)
        marker = '<tool_catalogue>\n' + current
        assert system.count(marker) == 1, 'Catalogue sample does not match this actual request'
        paired = deepcopy(body)
        if 'system' in paired:
            paired['system'] = paired['system'].replace(marker, '<tool_catalogue>\n' + legacy, 1)
        else:
            paired['messages'][0]['content'] = system.replace(marker, '<tool_catalogue>\n' + legacy, 1)
        old_text = json.dumps(paired, ensure_ascii=False, default=str)
        row['paired_catalogue'] = {
            'basis': 'same dispatched frame; reconstruct only prior JSON catalogue formatting',
            'current_bytes': len(request_text.encode()), 'prior_format_bytes': len(old_text.encode()),
            'current_tokens_estimate': row['request_tokens_estimate'],
            'prior_format_tokens_estimate': _token_count(old_text),
            'identical_tools_sha256': hashlib.sha256(json.dumps(tools, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
        }
    if os.environ.get('DATA_AGENT_SDK_METRICS_TEXT'):
        # Opt-in second switch: keep the exact text for section analysis.
        row['system_text'] = system
        row['tools_text'] = json.dumps(tools, ensure_ascii=False, default=str)
        row['actual_request'] = json.loads(request_text)
    with _lock:
        row['physical_sequence'] = next(_sequence)
        with open(path, 'a', encoding='utf-8') as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + '\n')
