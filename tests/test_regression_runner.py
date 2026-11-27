"""Exercise the real offline runner in small, isolated pytest subprocesses."""

from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import textwrap
import time
import xml.etree.ElementTree as ET

import pytest


ROOT = Path(__file__).resolve().parents[1]
RUNNER_FILES = ("run_regression.py", "regression_evidence.py")
MICRO_PROCESS_TIMEOUT = 60
EVIDENCE_NAMES = tuple(
    "DATA_AGENT_S3_" + name
    for name in (
        "ASK_EVIDENCE AXIS_SELECTION_EVIDENCE BUSINESS_TABLE_EVIDENCE "
        "CATEGORY_SCALE_EVIDENCE CHART_AGGREGATION_EVIDENCE CHART_BINDING_EVIDENCE "
        "CHART_BOX_AXIS_EVIDENCE CHART_ERROR_EVIDENCE CHART_FINITE_EVIDENCE "
        "CHART_FUNNEL_LINE_EVIDENCE CHART_MODES_EVIDENCE CHART_PARAMETERS_EVIDENCE "
        "CHART_SELECTORS_EVIDENCE CHART_SERIES_EVIDENCE CHART_SOURCE_EVIDENCE "
        "CHART_WRITE_EVIDENCE COMPACT_INTEGRITY_EVIDENCE HTML_TEXT_EVIDENCE "
        "LINE_TIME_EVIDENCE NUMERIC_AXIS_EVIDENCE ORIGINAL_BUDGET_EVIDENCE "
        "ORIGINAL_SCOPE_EVIDENCE PIE_AGGREGATION_EVIDENCE PYTHON_EVIDENCE "
        "STACKED_GROUPS_EVIDENCE SYNTHESIS_ALIAS_EVIDENCE SYNTHESIS_EVIDENCE "
        "SYNTHESIS_PERSISTENCE_EVIDENCE UNBOUND_GROUP_EVIDENCE UPLOAD_ATOMIC_EVIDENCE "
        "DISTRIBUTION_ID_EVIDENCE ANALYSIS_SUMMARY_EVIDENCE EVIDENCE_RECORD_EVIDENCE"
    ).split()
)
MINI_INI = (
    "[pytest]\n"
    "disable_test_id_escaping_and_forfeit_all_rights_to_community_support = true\n"
)


def _mini_repo(tmp_path: Path, sources: dict[str, str]) -> Path:
    repo = tmp_path / "r"
    target = repo / "scripts" / "testing"
    target.mkdir(parents=True)
    for name in RUNNER_FILES:
        shutil.copyfile(ROOT / "scripts" / "testing" / name, target / name)
    (repo / "pytest.ini").write_text(MINI_INI, encoding="utf-8")
    for relative, source in sources.items():
        path = repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(source), encoding="utf-8")
    return repo


def _environment(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    for name in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONPATH"):
        env.pop(name, None)
    env.update(
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
        GIT_OPTIONAL_LOCKS="0",
    )
    env.update(extra or {})
    return env


def _command(repo: Path, *arguments: str) -> list[str]:
    return [
        sys.executable,
        "-X", "utf8", "-B",
        str(repo / "scripts" / "testing" / "run_regression.py"),
        *arguments,
    ]


def _stop_owned_micro_process(process: subprocess.Popen) -> None:
    """A timeout protects only the tiny subprocess created by this test."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        # A Windows venv launcher can have a separate interpreter child.
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True, check=False, timeout=10,
        )
    else:
        process.kill()
    process.wait(timeout=10)


def _run(repo: Path, *arguments: str, extra_env: dict[str, str] | None = None):
    command = _command(repo, *arguments)
    process = subprocess.Popen(
        command, cwd=repo, env=_environment(extra_env),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    try:
        output, _ = process.communicate(timeout=MICRO_PROCESS_TIMEOUT)
    except subprocess.TimeoutExpired:
        _stop_owned_micro_process(process)
        output, _ = process.communicate(timeout=10)
        pytest.fail("The isolated micro runner exceeded 60 seconds.\n" + output)
    finally:
        _stop_owned_micro_process(process)
    return subprocess.CompletedProcess(command, process.returncode, output)


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _events(run: Path, *, live: bool = False) -> list[dict]:
    path = run / "events.jsonl"
    if not path.exists():
        return []
    raw = path.read_text(encoding="utf-8")
    lines = raw.splitlines()
    if live and raw and not raw.endswith("\n"):
        lines = lines[:-1]
    return [json.loads(line) for line in lines if line]


def _failure_text(run: Path, events: list[dict]) -> str:
    texts = []
    for event in events:
        if not event.get("failure_path"):
            continue
        relative = Path(event["failure_path"])
        assert not relative.is_absolute()
        path = (run / relative).resolve()
        assert path.is_relative_to(run.resolve())
        texts.append(path.read_text(encoding="utf-8"))
    return "\n".join(texts)


def test_runner_records_original_nodes_and_distinct_pytest_phases(tmp_path):
    repo = _mini_repo(tmp_path, {"tests/test_lifecycle.py": '''
        import pytest

        @pytest.mark.parametrize("value", [1, 2], ids=["words with spaces", "中文 参数"])
        def test_pass(value):
            assert value > 0

        def test_fail():
            raise AssertionError("ordinary call failure marker; Authorization: Bearer fixtureBearer1234; API_KEY=fixtureKey1234")

        @pytest.mark.skip(reason="declared skip marker")
        def test_skip():
            raise AssertionError("must not execute")

        @pytest.fixture
        def bad_setup():
            raise RuntimeError("setup failure marker")

        def test_setup_error(bad_setup):
            raise AssertionError("must not execute")

        @pytest.fixture
        def bad_teardown():
            yield
            raise RuntimeError("teardown failure marker")

        def test_double_failure(bad_teardown):
            raise AssertionError("double call failure marker")
    '''})
    completed = _run(repo, "full-offline", "--run-dir", "tmp/check")
    assert completed.returncode == 1, completed.stdout
    run = repo / "tmp" / "check"
    expected = {
        "tests/test_lifecycle.py::test_pass[words with spaces]": "passed",
        "tests/test_lifecycle.py::test_pass[中文 参数]": "passed",
        "tests/test_lifecycle.py::test_fail": "failed",
        "tests/test_lifecycle.py::test_skip": "skipped",
        "tests/test_lifecycle.py::test_setup_error": "error",
        "tests/test_lifecycle.py::test_double_failure": "error",
    }
    collection = _json(run / "collection.json")
    assert collection["schema"] == "regression_collection.v1"
    assert collection["nodes"] == list(expected)
    assert collection["node_count"] == 6
    result = _json(run / "result.json")
    assert result["schema"] == "regression_result.v1"
    assert result["status"] == "failed" and result["exit_code"] == 1
    assert result["collected"] == result["finished"] == 6
    assert result["node_outcomes"] == expected
    assert result["junit_present"] is True
    assert result["phase_counts"]["call"]["failed"] == 2
    assert result["phase_counts"]["setup"]["failed"] == 1
    assert result["phase_counts"]["teardown"]["failed"] == 1
    events = _events(run)
    reports = [event for event in events if event["event"] == "phase_report"]
    assert all(event["duration"] >= 0 for event in reports)
    assert all(event["nodeid"] in expected for event in reports)
    assert Counter(event["nodeid"] for event in events if event["event"] == "node_finish") == Counter(expected.keys())
    failures = [event for event in reports if event["outcome"] == "failed"]
    assert len(failures) == len({event["failure_path"] for event in failures}) == 4
    details = _failure_text(run, failures)
    for marker in ("ordinary call", "setup failure", "teardown failure", "double call"):
        assert marker in details
    assert "fixtureBearer1234" not in details and "fixtureKey1234" not in details
    # The independent JUnit representation can have two records for one node.
    xml_outcomes: dict[str, set[str]] = {}
    for case in ET.parse(run / "junit.xml").iter("testcase"):
        xml_outcomes.setdefault(case.attrib["name"], set()).update(
            child.tag for child in case if child.tag in {"failure", "error", "skipped"}
        )
    observed = {
        "tests/test_lifecycle.py::" + name:
            "error" if "error" in tags else "failed" if "failure" in tags
            else "skipped" if "skipped" in tags else "passed"
        for name, tags in xml_outcomes.items()
    }
    assert observed == expected
    # Exercise a real plugin that incorrectly masks all native failures with a
    # zero exit. The outer result must retain the original evidence and fail.
    (repo / "conftest.py").write_text(textwrap.dedent('''
        import pytest

        @pytest.hookimpl(trylast=True)
        def pytest_sessionfinish(session, exitstatus):
            session.exitstatus = 0
    '''), encoding="utf-8")
    masked = _run(repo, "full-offline", "--run-dir", "tmp/masked")
    assert masked.returncode == 1, masked.stdout
    masked_result = _json(repo / "tmp" / "masked" / "result.json")
    assert masked_result["pytest_exit_code"] == 0
    assert masked_result["status"] == "failed" and masked_result["node_outcomes"] == expected


def test_failure_is_readable_while_the_next_node_is_still_running(tmp_path):
    repo = _mini_repo(tmp_path, {"tests/test_live.py": '''
        from pathlib import Path
        import time

        def test_01_fail():
            raise AssertionError("readable before suite completion")

        def test_02_wait():
            Path("waiting").write_text("ready", encoding="utf-8")
            while not Path("release").exists():
                time.sleep(0.02)
    '''})
    run = repo / "tmp" / "live"
    with (repo / "child-output.txt").open("wb") as output:
        process = subprocess.Popen(
            _command(repo, "full-offline", "--run-dir", "tmp/live"),
            cwd=repo, env=_environment(), stdout=output, stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 45
            while not (repo / "waiting").exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.02)
            assert (repo / "waiting").exists(), (repo / "child-output.txt").read_text(encoding="utf-8")
            assert process.poll() is None
            assert not (run / "result.json").exists()
            events = _events(run, live=True)
            assert any(event.get("event") == "phase_report" and event.get("nodeid") == "tests/test_live.py::test_01_fail"
                       and event.get("when") == "call" and event.get("outcome") == "failed" for event in events)
            assert "readable before suite completion" in _failure_text(run, events)
            (repo / "release").write_text("continue", encoding="utf-8")
            assert process.wait(timeout=15) == 1
        finally:
            (repo / "release").write_text("continue", encoding="utf-8")
            _stop_owned_micro_process(process)
    result = _json(run / "result.json")
    assert result["finished"] == 2 and result["status"] == "failed"


def test_collection_error_has_original_failure_and_no_executed_nodes(tmp_path):
    repo = _mini_repo(tmp_path, {"tests/test_bad_import.py": '''
        raise RuntimeError("original collection failure marker")
    '''})
    completed = _run(repo, "full-offline", "--run-dir", "tmp/collection")
    assert completed.returncode == 2, completed.stdout
    run = repo / "tmp" / "collection"
    result = _json(run / "result.json")
    assert result["status"] == "collection_error" and result["exit_code"] == 2
    assert result["finished"] == 0 and not result["node_outcomes"]
    events = _events(run)
    assert "original collection failure marker" in _failure_text(run, events)
    assert not any(event["event"] == "node_start" for event in events)


def test_interrupt_and_hard_exit_preserve_partial_execution_without_fake_success(tmp_path):
    for mode, action, exit_code in (
        ("interrupt", "raise KeyboardInterrupt()", 2),
        ("hard", "os._exit(17)", 17),
        ("internal", "assert True", 3),
    ):
        repo = _mini_repo(tmp_path / mode, {"tests/test_exit.py": f'''
            import os

            def test_01_pass():
                assert True

            def test_02_exit():
                {action}

            def test_03_not_reached():
                raise AssertionError("must not execute")
        '''})
        if mode == "internal":
            (repo / "conftest.py").write_text(textwrap.dedent('''
                import pytest

                @pytest.hookimpl(trylast=True)
                def pytest_runtest_logstart(nodeid, location):
                    if nodeid.endswith("::test_02_exit"):
                        raise RuntimeError("controlled pytest internal hook failure")
            '''), encoding="utf-8")
        completed = _run(repo, "full-offline", "--run-dir", "tmp/exit")
        assert completed.returncode == exit_code, completed.stdout
        run = repo / "tmp" / "exit"
        assert _json(run / "collection.json")["node_count"] == 3
        events = _events(run)
        assert any(event["event"] == "phase_report" and event.get("nodeid") == "tests/test_exit.py::test_01_pass"
                   and event.get("when") == "call" and event.get("outcome") == "passed" for event in events)
        assert any(event["event"] == "node_start" and event.get("nodeid") == "tests/test_exit.py::test_02_exit" for event in events)
        assert not any(event["event"] == "node_start" and event.get("nodeid") == "tests/test_exit.py::test_03_not_reached" for event in events)
        if mode == "hard":
            assert not (run / "result.json").exists()
        else:
            result = _json(run / "result.json")
            assert result["status"] == ("internal_error" if mode == "internal" else "interrupted")
            assert result["exit_code"] == exit_code
            assert result["node_outcomes"]["tests/test_exit.py::test_02_exit"] != "passed"
            assert result["node_outcomes"]["tests/test_exit.py::test_03_not_reached"] == "not_run"
            if mode == "internal":
                assert any(event["event"] == "internal_error" for event in events)
                assert "controlled pytest internal hook failure" in _failure_text(run, events)


def test_offline_environment_precedes_test_import_and_runner_import_has_no_side_effects(tmp_path):
    repo = _mini_repo(tmp_path, {"tests/test_environment.py": '''
        import json
        import os
        from pathlib import Path

        expected = json.loads(Path("expected-names.json").read_text(encoding="utf-8"))
        run = Path(os.environ["WORKSPACE_DIR"]).parent
        mapping = json.loads((run / "evidence-env.json").read_text(encoding="utf-8"))
        assert set(mapping) == set(expected) and len(mapping) == 33
        assert len(set(mapping.values())) == 33
        assert all(os.environ[name] == mapping[name] for name in expected)
        assert all(Path(value).resolve().is_relative_to(run.resolve()) for value in mapping.values())
        assert Path(os.environ["SESSIONS_DIR"]).parent == run
        observed = {name: os.environ[name] for name in (
            "API_BASE", "API_KEY", "GOLDEN_LIVE_SMOKE", "DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED")}
        assert observed == {
            "API_BASE": "http://127.0.0.1:9", "API_KEY": "data-agent-offline-no-provider",
            "GOLDEN_LIVE_SMOKE": "0",
            "DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED": "0"}
        (run / "observed-at-import.json").write_text(json.dumps(observed), encoding="utf-8")

        def test_import_was_isolated():
            assert (run / "observed-at-import.json").is_file()
    '''})
    (repo / "expected-names.json").write_text(json.dumps(EVIDENCE_NAMES), encoding="utf-8")
    probe = '''
        import json, os, sys
        from pathlib import Path
        before = dict(os.environ)
        pytest_was_loaded = "pytest" in sys.modules
        from scripts.testing.run_regression import EVIDENCE_ENVIRONMENT_NAMES
        expected = json.loads(Path("expected-names.json").read_text(encoding="utf-8"))
        assert set(EVIDENCE_ENVIRONMENT_NAMES) == set(expected)
        assert dict(os.environ) == before
        assert ("pytest" in sys.modules) == pytest_was_loaded
        assert not Path("tmp").exists()
    '''
    imported = subprocess.run(
        [sys.executable, "-X", "utf8", "-B", "-c", textwrap.dedent(probe)],
        cwd=repo, env=_environment(), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=MICRO_PROCESS_TIMEOUT, check=False,
    )
    assert imported.returncode == 0, imported.stdout + imported.stderr
    dirty_environment = {name: "old-evidence-partition" for name in EVIDENCE_NAMES}
    dirty_environment.update(
        API_BASE="https://never-contact.invalid", API_KEY="sentinel-not-a-real-key",
        DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED="1",
        GOLDEN_LIVE_SMOKE="1",
        WORKSPACE_DIR="old-workspace", SESSIONS_DIR="old-sessions",
    )
    completed = _run(repo, "full-offline", "--run-dir", "tmp/env", extra_env=dirty_environment)
    assert completed.returncode == 0, completed.stdout
    assert _json(repo / "tmp" / "env" / "result.json")["status"] == "passed"


def test_explicit_collection_and_expected_nodes_distinguish_execution_from_collection(tmp_path):
    repo = _mini_repo(tmp_path, {"tests/test_collect.py": '''
        from pathlib import Path

        def test_first():
            with Path("executed.txt").open("a", encoding="utf-8") as handle:
                handle.write("first\\n")

        def test_second():
            with Path("executed.txt").open("a", encoding="utf-8") as handle:
                handle.write("second\\n")
    '''})
    collected = _run(repo, "full-offline", "--collect-only", "--run-dir", "tmp/collect")
    assert collected.returncode == 0, collected.stdout
    first_run = repo / "tmp" / "collect"
    expected_nodes = ["tests/test_collect.py::test_first", "tests/test_collect.py::test_second"]
    assert _json(first_run / "collection.json")["nodes"] == expected_nodes
    result = _json(first_run / "result.json")
    assert result["status"] == "collected" and result["finished"] == 0
    assert not (repo / "executed.txt").exists()
    expected_path = repo / "expected.json"
    expected = {"schema": "regression_collection.v1", "nodes": expected_nodes, "node_count": 2}
    expected_path.write_text(json.dumps(expected), encoding="utf-8")
    executed = _run(repo, "full-offline", "--expected-collection", str(expected_path), "--run-dir", "tmp/exact")
    assert executed.returncode == 0, executed.stdout
    assert (repo / "executed.txt").read_text(encoding="utf-8").splitlines() == ["first", "second"]
    expected["nodes"] = [expected_nodes[0], "tests/test_collect.py::test_missing"]
    expected_path.write_text(json.dumps(expected), encoding="utf-8")
    mismatch = _run(repo, "full-offline", "--expected-collection", str(expected_path), "--run-dir", "tmp/mismatch")
    assert mismatch.returncode == 4, mismatch.stdout
    mismatch_run = repo / "tmp" / "mismatch"
    assert _json(mismatch_run / "collection.json")["nodes"] == expected_nodes
    assert _json(mismatch_run / "result.json")["status"] == "collection_mismatch"
    assert (repo / "executed.txt").read_text(encoding="utf-8").splitlines() == ["first", "second"]
    expected["nodes"] = [expected_nodes[0], expected_nodes[0]]
    expected_path.write_text(json.dumps(expected), encoding="utf-8")
    duplicate = _run(repo, "full-offline", "--expected-collection", str(expected_path), "--run-dir", "tmp/duplicate")
    assert duplicate.returncode != 0
    assert not (repo / "tmp" / "duplicate").exists()


def test_full_suite_rejects_hidden_filters_but_accepts_display_options(tmp_path):
    repo = _mini_repo(tmp_path, {"tests/test_all.py": '''
        def test_selected():
            assert True

        def test_other():
            assert True
    '''})
    explicit = _run(repo, "full-offline", "tests/test_all.py", "--run-dir", "tmp/explicit")
    assert explicit.returncode != 0 and not (repo / "tmp" / "explicit").exists()
    for number, options in enumerate(("-k selected", "--maxfail=1", "--ignore=tests/test_all.py", "--collect-only")):
        run_name = "tmp/hidden" + str(number)
        rejected = _run(repo, "full-offline", "--run-dir", run_name, extra_env={"PYTEST_ADDOPTS": options})
        assert rejected.returncode != 0, rejected.stdout
        assert not (repo / run_name).exists()
    (repo / "pytest.ini").write_text(MINI_INI + "addopts = -k selected\n", encoding="utf-8")
    configured = _run(repo, "full-offline", "--run-dir", "tmp/configured")
    assert configured.returncode == 4, configured.stdout
    rejected_config = _json(repo / "tmp" / "configured" / "result.json")
    assert rejected_config["status"] == "usage_error"
    assert rejected_config["collected"] == rejected_config["finished"] == 0
    (repo / "pytest.ini").write_text(MINI_INI, encoding="utf-8")
    displayed = _run(repo, "full-offline", "--run-dir", "tmp/display", extra_env={"PYTEST_ADDOPTS": "-vv --tb=short"})
    assert displayed.returncode == 0, displayed.stdout
    result = _json(repo / "tmp" / "display" / "result.json")
    assert result["collected"] == result["finished"] == 2 and result["status"] == "passed"


def test_runner_rejects_existing_or_external_run_directory_and_external_test_path(tmp_path):
    repo = _mini_repo(tmp_path, {"tests/test_one.py": "def test_one():\n    assert True\n"})
    existing = repo / "tmp" / "existing"
    existing.mkdir(parents=True)
    original = b"original run bytes\x00\xff"
    (existing / "sentinel.bin").write_bytes(original)
    repeated = _run(repo, "full-offline", "--run-dir", "tmp/existing")
    assert repeated.returncode != 0
    assert sorted(path.name for path in existing.iterdir()) == ["sentinel.bin"]
    assert (existing / "sentinel.bin").read_bytes() == original
    outside_run = tmp_path / "outside-run"
    outside = _run(repo, "full-offline", "--run-dir", str(outside_run))
    assert outside.returncode != 0 and not outside_run.exists()
    outside_test = tmp_path / "test_outside.py"
    outside_test.write_text("raise AssertionError('external test must not import')\n", encoding="utf-8")
    selected = _run(repo, "quick", str(outside_test), "--run-dir", "tmp/outside-test")
    assert selected.returncode != 0
    assert not (repo / "tmp" / "outside-test" / "result.json").exists()


def test_process_environment_is_omitted_before_console_junit_and_failure_evidence(tmp_path):
    repo = _mini_repo(tmp_path, {"tests/test_environment_failure.py": '''
        import os

        def test_environment_failure():
            identity = lambda value: value
            isolated = os._Environ({"FIXTURE_AUTH_TOKEN": os.environ["FIXTURE_AUTH_TOKEN"]},
                                   identity, identity, identity, identity)
            isolated["CONTROLLED_MISSING_ENVIRONMENT_KEY"]
    '''})
    secret = "fixturePrivateEnvironmentValue123"
    result = _run(repo, "full-offline", "--run-dir", "tmp/environment-redaction",
                  extra_env={"FIXTURE_AUTH_TOKEN": secret})
    run = repo / "tmp/environment-redaction"
    events = _events(run)
    assert result.returncode == 1
    failed = [e for e in events if e["event"] == "phase_report" and e["outcome"] == "failed"]
    assert [(e["nodeid"], e["when"]) for e in failed] == [
        ("tests/test_environment_failure.py::test_environment_failure", "call")]
    details = _failure_text(run, events)
    public = result.stdout + details + (run / "junit.xml").read_text(encoding="utf-8")
    assert "KeyError" in details and "CONTROLLED_MISSING_ENVIRONMENT_KEY" in details
    assert secret not in public and "self = environ(" not in public
