"""Executable identity reuse preserves the original complete authorization contract."""
import cProfile
import hashlib
import importlib.util
import inspect
import json
from pathlib import Path
import pstats
import sys
import time

import pytest

from tests.test_trusted_publication_semantics import engine


FIXTURE = Path('tests/fixtures/code-fingerprint-20261104/original.py.txt')
FIXTURE_SHA = '673d7f2d1f9b77b1dbb702dd6d775cdadfe21a8f1e0e1671821eaa1293561028'


def _owners(monkeypatch):
    from data_agent.agent.publication.contracts import encode
    raw = FIXTURE.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == FIXTURE_SHA
    original = {'hashlib': hashlib, 'encode': encode}
    exec(compile(raw, str(FIXTURE), 'exec'), original)
    path = Path(__file__).parents[1] / 'src/data_agent/agent/execution_authorization.py'
    name = 'data_agent.agent._code_fingerprint_probe'
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    contract = inspect.getclosurevars(module.tool_contract_fingerprints).nonlocals['_tool_contract']
    code_digest = inspect.getclosurevars(contract).nonlocals['_code_digest']
    identity = inspect.getclosurevars(code_digest).nonlocals['_code_identity']
    return original, contract, code_digest, identity


def _identity_calls(action, identity):
    profiler = cProfile.Profile()
    result = profiler.runcall(action)
    code = identity.__code__
    entry = pstats.Stats(profiler).stats.get((code.co_filename, code.co_firstlineno, code.co_name))
    return result, entry[1] if entry is not None else 0


def test_complete_live_catalogue_matches_original_contract(engine, monkeypatch, tmp_path):
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.contracts import encode
    original, current, _, identity = _owners(monkeypatch)
    def reference_contract(definition):
        # Preserve the sealed executable-code oracle. The current dispatch
        # contract also binds the actual domain, signature defaults and both
        # the registered entry wrapper and its real implementation.
        row = original['_tool_contract'](definition)
        row['execution_domain'] = definition.execution_domain
        row['defaults'] = {name: parameter.default
            for name, parameter in inspect.signature(definition.func).parameters.items()
            if parameter.default is not inspect.Parameter.empty}
        for name in ('func', 'declare', 'input_fields'):
            value = getattr(definition, name)
            if value is None:
                continue
            value = getattr(value, '__func__', value)
            wrapped_code = getattr(value, '__code__', None)
            implementation_code = getattr(inspect.unwrap(value), '__code__', wrapped_code)
            if wrapped_code is not None and implementation_code is not wrapped_code:
                hashes = [hashlib.sha256(encode(original['_code_identity'](code)).encode()).hexdigest()
                          for code in (wrapped_code, implementation_code)]
                row['owners'][name]['code_sha256'] = hashlib.sha256(encode(hashes).encode()).hexdigest()
        return row
    names = sorted(registry.tool_names)
    assert names
    rows = {}
    times = {}
    for label, contract in [('original', reference_contract), ('current', current)]:
        started = time.perf_counter()
        rows[label] = [{name: contract(registry.get(name)) for name in names} for _ in range(2)]
        times[label] = time.perf_counter() - started
    assert rows['original'] == rows['current']
    assert rows['original'][0] == rows['original'][1] == rows['current'][1]
    # Cost observation does not define authorization or the task oracle.
    (tmp_path / 'code-fingerprint-catalogue-comparison.json').write_text(json.dumps({
        'tools': names, 'contracts_sha256': hashlib.sha256(encode(rows['current'][0]).encode()).hexdigest(),
        'seconds': times, 'same_full_contracts': True, 'Provider': 0,
        'scope': 'Same live registry, two catalogue constructions; component only, no whole-chain speed claim'},
        ensure_ascii=False), 'utf-8')


def test_exact_code_identity_reuse_keeps_all_metadata_and_bounded_eviction(monkeypatch, tmp_path):
    from data_agent.agent.publication.contracts import encode
    original, _, current_digest, identity = _owners(monkeypatch)

    def subject(value):
        return value + 1

    code = subject.__code__
    expected = lambda value: hashlib.sha256(encode(original['_code_identity'](value)).encode()).hexdigest()
    cold, cold_calls = _identity_calls(lambda: current_digest(code), identity)
    warm, warm_calls = _identity_calls(lambda: current_digest(code), identity)
    assert cold == warm == expected(code)
    assert cold_calls > 0 and warm_calls == 0
    # Python code equality may omit metadata. The original contract includes it.
    variants = [code.replace(co_filename='exact-code-original-' + str(i) + '.py') for i in range(257)]
    assert all(other.co_code == code.co_code and other.co_filename != code.co_filename for other in variants)
    fingerprints = [current_digest(other) for other in variants]
    assert fingerprints == [expected(other) for other in variants]
    assert len(set(fingerprints)) == len(variants) and cold not in fingerprints
    after, after_calls = _identity_calls(lambda: current_digest(code), identity)
    assert after == cold and after_calls > 0
    (tmp_path / 'code-fingerprint-identity-eviction.json').write_text(json.dumps({
        'cold_identity_calls': cold_calls, 'warm_identity_calls': warm_calls,
        'after_eviction_identity_calls': after_calls, 'original_code_sha256': cold,
        'metadata_variants': len(variants), 'distinct_complete_digests': len(set(fingerprints)),
        'python_equal_with_different_filename': code == variants[0], 'Provider': 0}), 'utf-8')


def test_unsupported_mutable_constant_cannot_become_cached_permission(monkeypatch):
    original, _, current_digest, _ = _owners(monkeypatch)
    mutable = []
    code = (lambda: None).__code__.replace(co_consts=(mutable,))
    for value in [None, 'changed']:
        mutable.append(value)
        with pytest.raises(TypeError, match='Unsupported executable code constant: list'):
            original['_code_identity'](code)
        with pytest.raises(TypeError, match='Unsupported executable code constant: list'):
            current_digest(code)
