"""Real P08 evidence files and admission boundaries; no live transport or service."""
from __future__ import annotations

import builtins
from copy import deepcopy
import errno
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

import pytest

from scripts.testing.run_regression import EVIDENCE_ENVIRONMENT_NAMES

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = ROOT / "artifacts/trusted-answer-g1g2-20261025-r1/g3-inputs09/m01-m06"
FULL_TURNS = {"M01": 4, "M02": 1, "M03": 2, "M04": 2, "M05": 6, "M06": 5}


def _launcher():
    spec = importlib.util.spec_from_file_location(
        "p08_evidence_isolation_owner", ROOT / "scripts/testing/run_p08_real_matrix.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _restore_environment(monkeypatch):
    # Register every changed variable with pytest before the real helper writes it.
    names = (*EVIDENCE_ENVIRONMENT_NAMES, "WORKSPACE_DIR", "SESSIONS_DIR",
             "MCP_ENABLED", "SKILL_AUTO_DISCOVER", "DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED",
             "MAX_TOKENS", "PYTHONUTF8", "PYTHONDONTWRITEBYTECODE", "GIT_OPTIONAL_LOCKS")
    for name in names:
        monkeypatch.setenv(name, os.environ.get(name, ""))
    monkeypatch.setenv("API_BASE", "http://127.0.0.1:9")
    monkeypatch.setenv("API_KEY", "offline-evidence-isolation-unit")
    monkeypatch.setenv("DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED", "0")
    monkeypatch.syspath_prepend(str(ROOT))


def _actual_evidence(run):
    """Check observable isolation, without reconstructing the eNN algorithm."""
    saved = json.loads((run / "evidence-env.json").read_text(encoding="utf-8"))
    assert set(saved) == set(EVIDENCE_ENVIRONMENT_NAMES)
    assert len(saved) == 31
    actual = {name: Path(os.environ[name]) for name in EVIDENCE_ENVIRONMENT_NAMES}
    assert {name: str(path) for name, path in actual.items()} == saved
    resolved = {path.resolve() for path in actual.values()}
    assert len(resolved) == 31
    assert all(path.is_absolute() and path.is_dir() for path in actual.values())
    assert all(path.is_relative_to(run.resolve()) for path in resolved)
    assert Path(os.environ["WORKSPACE_DIR"]) == run / "workspace"
    assert Path(os.environ["SESSIONS_DIR"]) == run / "sessions"
    return saved


def _tree_state(directory):
    state = {}
    for path in [directory, *sorted(directory.rglob("*"))]:
        relative = path.relative_to(directory).as_posix()
        if path.is_symlink():
            state[relative] = ("symlink", os.readlink(path))
        elif path.is_dir():
            state[relative] = ("directory", path.stat().st_mtime_ns)
        else:
            state[relative] = ("file", path.read_bytes(), path.stat().st_mtime_ns)
    return state


def _intercept_import(monkeypatch, name, module, before=None):
    original_import = builtins.__import__

    def observe(requested, globals=None, locals=None, fromlist=(), level=0):
        if level == 0 and requested == name:
            if before is not None:
                before()
            return module
        return original_import(requested, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", observe)


def _reject_frozen_without_repair(launcher, monkeypatch, run, frozen):
    (run / "freeze.json").write_text(json.dumps(frozen), encoding="utf-8")
    before = _tree_state(run)

    def after_isolation(*_args, **_kwargs):
        pytest.fail("Invalid isolation reached a later source/config gate")

    # A malformed miniature freeze must fail at isolation, not a later generic mismatch.
    monkeypatch.setattr(launcher, "_git_head", after_isolation)
    monkeypatch.setattr(launcher, "_frozen_matrix_contract", after_isolation)
    monkeypatch.setenv("DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED", "1")
    with pytest.raises(SystemExit, match="evidence isolation"):
        launcher._load_frozen_preflight(run.parent.parent, run, 120, 8858,
                                       diagnostic_turns=FULL_TURNS)
    assert os.environ["DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED"] == "0"
    assert _tree_state(run) == before
    assert not (run / "provider-calls.jsonl").exists()
    assert not (run / "provider-requests").exists()


def test_fresh_preflight_isolates_31_paths_before_first_config_read(tmp_path, monkeypatch):
    launcher = _launcher()
    inherited = tmp_path / "previous-run"
    inherited.mkdir()
    for name in EVIDENCE_ENVIRONMENT_NAMES:
        directory = inherited / name
        directory.mkdir()
        (directory / "untouched.txt").write_text(name, encoding="utf-8")
        monkeypatch.setenv(name, str(directory))
    old_state = _tree_state(inherited)
    run = tmp_path / "tmp" / "fresh-preflight"
    events = []
    config = ModuleType("data_agent.config")

    class FirstConfigurationRead(Exception):
        pass

    def observe(label):
        _actual_evidence(run)
        assert os.environ["DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED"] == "0"
        events.append(label)

    def get_config():
        observe("get_config")
        raise FirstConfigurationRead

    get_config.cache_clear = lambda: observe("cache_clear")
    config.get_config = get_config
    _intercept_import(monkeypatch, "data_agent.config", config,
                      before=lambda: observe("config_import"))
    with pytest.raises(FirstConfigurationRead):
        launcher._prepare(tmp_path, run, 120, 8858, diagnostic_turns=FULL_TURNS)
    assert [event for event in events if event != "cache_clear"] == ["config_import", "get_config"]
    assert _tree_state(inherited) == old_state
    assert os.environ["MCP_ENABLED"] == os.environ["SKILL_AUTO_DISCOVER"] == "false"
    assert not list((run / "sessions").iterdir())
    assert not (run / "provider-calls.jsonl").exists()
    assert not (run / "provider-requests").exists()
    # Compare generated original bytes, rather than deriving the fixture from itself.
    originals = {path.name: path.read_bytes() for path in (ORIGINAL / "fixtures").glob("*.csv")}
    actual = {path.name: path.read_bytes() for path in (run / "fixtures").glob("*.csv")}
    assert len(originals) == len(actual) == 13 and actual == originals


def test_frozen_isolation_reuses_exact_manifest_without_rewriting_it(tmp_path, monkeypatch):
    launcher = _launcher()
    run = tmp_path / "tmp" / "frozen"
    isolation = launcher._configure_isolation(run)
    saved = _actual_evidence(run)
    assert isolation["variables"] == saved
    manifest = run / isolation["manifest_path"]
    assert manifest == run / "evidence-env.json"
    assert isolation["manifest_sha256"] == "sha256:" + hashlib.sha256(manifest.read_bytes()).hexdigest()
    for name, value in saved.items():
        monkeypatch.setenv(name, value)
    before = _tree_state(run)
    result = launcher._configure_isolation(run, network_enabled=True,
                                          frozen={"evidence_environment": deepcopy(isolation)})
    assert result == isolation and _actual_evidence(run) == saved
    assert _tree_state(run) == before
    assert os.environ["DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED"] == "1"
    assert not (run / "provider-calls.jsonl").exists()
    assert not (run / "provider-requests").exists()


@pytest.mark.parametrize("fault", [
    "frozen_map_missing", "frozen_sha_missing", "manifest_missing", "changed_manifest_bytes",
    "directory_missing", "saved_variable_missing", "saved_path_outside_run", "malformed_manifest",
])
def test_frozen_isolation_drift_fails_before_config_without_repair(tmp_path, monkeypatch, fault):
    launcher = _launcher()
    run = tmp_path / "tmp" / fault
    isolation = launcher._configure_isolation(run)
    frozen = {"evidence_environment": deepcopy(isolation)}
    manifest = run / "evidence-env.json"
    first = next(iter(EVIDENCE_ENVIRONMENT_NAMES))
    outside = tmp_path / "foreign-evidence"
    outside.mkdir()
    (outside / "untouched.txt").write_text("not owned by this run", encoding="utf-8")
    outside_before = _tree_state(outside)
    if fault == "frozen_map_missing":
        del frozen["evidence_environment"]["variables"]
    elif fault == "frozen_sha_missing":
        del frozen["evidence_environment"]["manifest_sha256"]
    elif fault == "manifest_missing":
        manifest.unlink()
    elif fault == "changed_manifest_bytes":
        manifest.write_bytes(manifest.read_bytes() + b"\n")
    elif fault == "directory_missing":
        Path(isolation["variables"][first]).rmdir()
    elif fault in {"saved_variable_missing", "saved_path_outside_run"}:
        saved = json.loads(manifest.read_text(encoding="utf-8"))
        if fault == "saved_variable_missing":
            del saved[first]
        else:
            saved[first] = str(outside)
        manifest.write_text(json.dumps(saved), encoding="utf-8")
        # Even matching an altered file/hash to an altered freeze cannot grant a foreign map.
        frozen["evidence_environment"]["variables"] = saved
        frozen["evidence_environment"]["manifest_sha256"] = "sha256:" + hashlib.sha256(manifest.read_bytes()).hexdigest()
    else:
        manifest.write_text("{", encoding="utf-8")
    _reject_frozen_without_repair(launcher, monkeypatch, run, frozen)
    assert _tree_state(outside) == outside_before


def test_real_directory_symlink_cannot_redirect_a_frozen_partition(tmp_path, monkeypatch):
    launcher = _launcher()
    run = tmp_path / "tmp" / "real-redirect"
    isolation = launcher._configure_isolation(run)
    partition = Path(next(iter(isolation["variables"].values())))
    outside = tmp_path / "foreign-real-directory"
    outside.mkdir()
    (outside / "untouched.txt").write_text("foreign original", encoding="utf-8")
    before = _tree_state(outside)
    partition.rmdir()
    try:
        partition.symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        unsupported = {errno.EACCES, errno.EPERM, getattr(errno, "ENOTSUP", -1),
                       getattr(errno, "EOPNOTSUPP", -1), getattr(errno, "ENOSYS", -1)}
        if getattr(exc, "winerror", None) == 1314 or exc.errno in unsupported:
            pytest.skip("Actual OS directory symlink unavailable; physical redirect remains unassessed; actual manifest escape is tested separately")
        raise
    assert partition.is_symlink() and partition.resolve() == outside.resolve()
    _reject_frozen_without_repair(launcher, monkeypatch, run,
                                 {"evidence_environment": deepcopy(isolation)})
    assert _tree_state(outside) == before


def test_original_matrix_formal_gate_and_six_physical_budgets_are_preserved(tmp_path, monkeypatch):
    launcher = _launcher()
    original = json.loads((ORIGINAL / "matrix-contract.original.json").read_text(encoding="utf-8"))
    current = json.loads((ROOT / launcher.MATRIX_CONTRACT_PATH).read_text(encoding="utf-8"))
    comparison = deepcopy(current)
    old_clause = original["scenario_inputs"]["M01"]["hard_oracles"][-1]
    new_clause = comparison["scenario_inputs"]["M01"]["hard_oracles"][-1]
    assert new_clause and new_clause != old_clause and "no data-related audit" not in new_clause
    comparison["scenario_inputs"]["M01"]["hard_oracles"][-1] = old_clause
    assert comparison == original  # All M01 content/numbers and every other scenario are exact.
    scenarios = current["scenario_inputs"]
    assert {name: len(spec["prompts"]) for name, spec in scenarios.items()} == FULL_TURNS
    assert sum(FULL_TURNS.values()) == 20
    assert {name: sorted(spec.get("confirmations", {})) for name, spec in scenarios.items()} == {
        "M01": [], "M02": [], "M03": [], "M04": [], "M05": [], "M06": ["2", "3", "5"]}
    assert len({name for spec in scenarios.values() for name in spec["fixtures"]}) == 13
    config = ModuleType("data_agent.config")
    config.get_config = lambda: SimpleNamespace(llm_timeout_seconds=120)
    with monkeypatch.context() as observed:
        _intercept_import(observed, "data_agent.config", config)
        diagnostic = launcher._frozen_matrix_contract(ROOT, 8858, FULL_TURNS)
    for name, original_spec in scenarios.items():
        observed = diagnostic["scenario_inputs"][name]
        # The original diagnostic helper materializes optional empty confirmations.
        assert observed.get("confirmations", {}) == original_spec.get("confirmations", {})
        assert {key: value for key, value in observed.items() if key != "confirmations"} == {
            key: value for key, value in original_spec.items() if key != "confirmations"}
    assert diagnostic["diagnostic_unexecuted_turns"] == []
    rejected = tmp_path / "tmp" / "over-budget"
    with pytest.raises(SystemExit, match="20 physical calls"):
        launcher._prepare(tmp_path, rejected, 121, 8858, diagnostic_turns=FULL_TURNS)
    assert not rejected.exists()

    dirty_calls = []

    def reject_dirty(path):
        dirty_calls.append(path)
        raise SystemExit("original formal dirty gate")

    monkeypatch.setattr(launcher, "_require_clean_source", reject_dirty)
    formal = tmp_path / "tmp" / "formal-dirty"
    with pytest.raises(SystemExit, match="original formal dirty gate"):
        launcher._prepare(tmp_path, formal, 120, 8858)
    assert dirty_calls == [tmp_path] and not formal.exists()
    monkeypatch.setattr(sys, "argv", ["run_p08_real_matrix.py", "--port", "8858", "--run-dir",
        str(tmp_path / "tmp" / "not-authorized"), "--call-cap", "120",
        "--diagnostic-turns", json.dumps(FULL_TURNS)])
    with pytest.raises(SystemExit, match="requires --authorized"):
        launcher.main()

    # Actual original ledger with a counted local transport, never a Provider client.
    context = ModuleType("data_agent.agent.context")
    owner = SimpleNamespace(session_id="")
    context.get_current_context = lambda: owner
    _intercept_import(monkeypatch, "data_agent.agent.context", context)
    ledger = launcher.ProviderLedger(tmp_path / "physical-calls.jsonl", 120,
                                     scenario_caps={name: 20 for name in FULL_TURNS})
    physical = []
    call = ledger.wrap(lambda **_kwargs: physical.append(owner.session_id) or {"value": "original"})
    for scenario in FULL_TURNS:
        owner.session_id = scenario + "-only-session"
        ledger.begin_scenario(scenario)
        for _ in range(20):
            call()
        with pytest.raises(RuntimeError, match="scenario physical call cap"):
            call()
        assert physical.count(owner.session_id) == 20
    assert ledger.count == len(physical) == 120
    assert not ledger._pending and not ledger._provider_fault
    with pytest.raises(RuntimeError, match="next frozen scenario"):
        ledger.begin_scenario("M01")
