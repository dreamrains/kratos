"""Executable identity of a real tool contract: live owner, not a retired module.

The independent oracle is the sealed historical fingerprint helper
(tests/fixtures/code-fingerprint-20261104/original.py.txt): its digests must
equal the digests the live Registry now produces for the same code objects.
"""

import hashlib
import inspect
from pathlib import Path

import pytest

FIXTURE = Path('tests/fixtures/code-fingerprint-20261104/original.py.txt')
FIXTURE_SHA = '673d7f2d1f9b77b1dbb702dd6d775cdadfe21a8f1e0e1671821eaa1293561028'


@pytest.fixture(autouse=True)
def _discovered():
    from data_agent.tools import discover_tools
    discover_tools()


def _sealed(monkeypatch):
    from data_agent.agent.publication.contracts import encode
    raw = FIXTURE.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == FIXTURE_SHA
    sealed = {'hashlib': hashlib, 'encode': encode}
    exec(compile(raw, str(FIXTURE), 'exec'), sealed)
    return sealed


def test_live_registry_fingerprint_matches_the_sealed_contract(monkeypatch):
    from data_agent.tools.registry import registry, tool_contract, tool_contract_fingerprints
    from data_agent.agent.publication.contracts import digest, encode

    sealed = _sealed(monkeypatch)
    definition = registry.get('describe_dataset')
    assert definition is not None
    reference = sealed['_tool_contract'](definition)
    reference['execution_domain'] = definition.execution_domain
    reference['defaults'] = {name: parameter.default
        for name, parameter in inspect.signature(definition.func).parameters.items()
        if parameter.default is not inspect.Parameter.empty}
    # The sealed oracle predates the registered-entry wrapper: when the wrapper
    # and its real implementation differ, the live contract binds both digests.
    for name in ('func', 'declare', 'input_fields'):
        value = getattr(definition, name)
        if value is None:
            continue
        value = getattr(value, '__func__', value)
        wrapped = getattr(value, '__code__', None)
        implementation = getattr(inspect.unwrap(value), '__code__', wrapped)
        if wrapped is not None and implementation is not wrapped:
            hashes = [hashlib.sha256(encode(sealed['_code_identity'](code)).encode()).hexdigest()
                      for code in (wrapped, implementation)]
            reference['owners'][name]['code_sha256'] = hashlib.sha256(encode(hashes).encode()).hexdigest()
    assert digest(encode(reference)) == tool_contract_fingerprints(['describe_dataset'])['describe_dataset']
    assert tool_contract(definition)['owners']['func']['code_sha256'] == reference['owners']['func']['code_sha256']


def test_changing_a_live_owner_changes_its_fingerprint(monkeypatch):
    from functools import wraps
    from data_agent.tools.registry import registry, tool_contract_fingerprints

    definition = registry.get('describe_dataset')
    before = tool_contract_fingerprints(['describe_dataset'])['describe_dataset']
    original = definition.func

    @wraps(original)
    def changed(*args, **kwargs):
        return original(*args, **kwargs)

    monkeypatch.setattr(definition, 'func', changed)
    after = tool_contract_fingerprints(['describe_dataset'])['describe_dataset']
    assert before != after, 'A different real executor must change the contract identity'
    monkeypatch.setattr(definition, 'func', original)
    assert tool_contract_fingerprints(['describe_dataset'])['describe_dataset'] == before


def test_unsupported_mutable_constant_cannot_become_cached_identity():
    from data_agent.tools.registry import _code_identity

    with pytest.raises(TypeError):
        _code_identity({'mutable': 1})
