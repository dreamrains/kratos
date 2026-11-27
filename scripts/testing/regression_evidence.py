"""Incremental evidence from the existing pytest process, without test control."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time
import traceback

import pytest


# A test may temporarily patch these modules. Evidence still uses the originals.
_open = open
_dumps = json.dumps
_replace = os.replace
_sha256 = hashlib.sha256
_monotonic = time.monotonic
_format_exception = traceback.format_exception
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)(\b(?:[a-z0-9]+[_-])*(?:api[_-]?key|token|authorization|password|secret)"
    r"[\"']?\s*[:=]\s*)(?:[\"'][^\"'\r\n]*[\"']|[^\s,;}\r\n]+)"
)
_BEARER = re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/=-]+")
_ENVIRONMENT_REPR = re.compile(r"(?m)^([ \t]*self\s*=\s*)(?:environ|_Environ)\([^\r\n]*")


def _safe_failure(value: str) -> str:
    # Do not add captured output, locals, environment values or request bodies.
    # Redact the token before the assignment matcher consumes "Bearer" as a
    # value; the reverse order could leave its following token unlabelled.
    value = _ENVIRONMENT_REPR.sub(r"\1[process environment omitted]", value)
    return _SECRET_ASSIGNMENT.sub(r"\1[REDACTED]", _BEARER.sub(r"\1[REDACTED]", value))


class RegressionEvidence:
    """Record pytest's native node IDs and phase reports in one run directory."""

    def __init__(self, run: Path, *, root: Path, full: bool,
                 collect_only: bool, expected_nodes: list[str] | None = None):
        self.run = run
        self.root = root
        self.full = full
        self.collect_only = collect_only
        self.explicit_collect_only = collect_only
        self.expected_nodes = expected_nodes
        self.started_at = _monotonic()
        self.sequence = 0
        self.failure_sequence = 0
        self.nodes: list[str] = []
        self.started: set[str] = set()
        self.finished: set[str] = set()
        self.reports: dict[str, list[dict]] = {}
        self.phase_counts = {when: {outcome: 0 for outcome in ("passed", "failed", "skipped")}
                             for when in ("setup", "call", "teardown")}
        self.collection_errors = 0
        self.collection_problem = False
        self.deselected: list[str] = []
        self.interrupted = False
        self.internal_error = False
        self.finalized = False
        (run / "failures").mkdir()
        self.events = _open(run / "events.jsonl", "x", encoding="utf-8", newline="\n")
        self._event("run_start", pid=os.getpid(), collect_only=collect_only)

    def _event(self, event: str, **fields) -> None:
        self.sequence += 1
        row = {"event": event, "seq": self.sequence,
               "elapsed_seconds": max(0.0, _monotonic() - self.started_at), **fields}
        self.events.write(_dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
        self.events.flush()

    def _json(self, name: str, value: dict) -> None:
        destination = self.run / name
        temporary = destination.with_name(destination.name + ".writing")
        with _open(temporary, "x", encoding="utf-8", newline="\n") as stream:
            stream.write(_dumps(value, ensure_ascii=False, indent=2) + "\n")
            stream.flush()
        _replace(temporary, destination)

    def _failure(self, text: str) -> str:
        self.failure_sequence += 1
        relative = f"failures/{self.failure_sequence:06d}.txt"
        with _open(self.run / relative, "x", encoding="utf-8", newline="\n") as stream:
            stream.write(_safe_failure(text))
            stream.write("\n")
            stream.flush()
        return relative

    def pytest_configure(self, config) -> None:
        actual_collect_only = bool(config.getoption("collectonly", default=False))
        if self.full:
            forbidden = ("keyword", "markexpr", "ignore", "ignore_glob", "deselect",
                         "maxfail", "lf", "stepwise", "stepwise_skip")
            enabled = [name for name in forbidden if config.getoption(name, default=None)]
            if actual_collect_only and not self.explicit_collect_only:
                enabled.append("implicit_collect_only")
            arguments = list(config.args)
            if (len(arguments) != 1 or "::" in arguments[0]
                    or (self.root / arguments[0]).resolve() != self.root / "tests"):
                enabled.append("test_paths")
            if enabled:
                raise pytest.UsageError("full-offline refuses pytest scope controls: " + ", ".join(enabled))
        self.collect_only = actual_collect_only

    def pytest_sessionstart(self, session) -> None:
        self._event("session_start", collect_only=self.collect_only)

    @pytest.hookimpl(tryfirst=True)
    def pytest_collectreport(self, report) -> None:
        if not report.failed:
            return
        original = report.longreprtext
        safe = _safe_failure(original)
        if safe != original:
            report.longrepr = safe
        self.collection_errors += 1
        path = self._failure(report.longreprtext)
        self._event("collection_report", nodeid=report.nodeid, outcome=report.outcome,
                    failure_path=path)

    def pytest_deselected(self, items) -> None:
        self.deselected.extend(item.nodeid for item in items)

    def pytest_collection_finish(self, session) -> None:
        self.nodes = [item.nodeid for item in session.items]
        duplicate_nodes = sorted(node for node, count in Counter(self.nodes).items() if count > 1)
        missing, unexpected = [], []
        if self.expected_nodes is not None:
            actual, expected = set(self.nodes), set(self.expected_nodes)
            missing = sorted(expected - actual)
            unexpected = sorted(actual - expected)
        self.collection_problem = bool(duplicate_nodes or missing or unexpected
                                       or (self.full and self.deselected))
        encoded = _dumps(self.nodes, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        collection = {"schema": "regression_collection.v1", "nodes": self.nodes,
                      "node_count": len(self.nodes), "unique_node_count": len(set(self.nodes)),
                      "nodes_sha256": _sha256(encoded).hexdigest(),
                      "collection_errors": self.collection_errors,
                      "deselected": self.deselected, "duplicate_nodes": duplicate_nodes,
                      "expected_supplied": self.expected_nodes is not None,
                      "missing": missing, "unexpected": unexpected,
                      "complete": not self.collection_errors and not self.collection_problem}
        self._json("collection.json", collection)
        self._event("collection_finish", node_count=len(self.nodes),
                    nodes_sha256=collection["nodes_sha256"], complete=collection["complete"])
        if self.collection_problem:
            raise pytest.UsageError("Regression collection differs from the complete frozen scope; see collection.json")

    def pytest_runtest_logstart(self, nodeid, location) -> None:
        self.started.add(nodeid)
        self._event("node_start", nodeid=nodeid)

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item) -> None:
        self._event("phase_start", nodeid=item.nodeid, when="setup")

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_call(self, item) -> None:
        self._event("phase_start", nodeid=item.nodeid, when="call")

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_teardown(self, item, nextitem) -> None:
        self._event("phase_start", nodeid=item.nodeid, when="teardown")

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_makereport(self, item, call):
        outcome = yield
        report = outcome.get_result()
        if report.failed:
            original = report.longreprtext
            safe = _safe_failure(original)
            if safe != original:
                # Sanitize before terminal/JUnit and the incremental evidence
                # consume the same failure; never change its observed outcome.
                report.longrepr = safe

    def pytest_runtest_logreport(self, report) -> None:
        row = {"when": report.when, "outcome": report.outcome,
               "duration": report.duration, "wasxfail": hasattr(report, "wasxfail")}
        self.reports.setdefault(report.nodeid, []).append(row)
        counts = self.phase_counts.setdefault(report.when, {})
        counts[report.outcome] = counts.get(report.outcome, 0) + 1
        if report.failed:
            row = {**row, "failure_path": self._failure(report.longreprtext)}
        self._event("phase_report", nodeid=report.nodeid, **row)

    def pytest_runtest_logfinish(self, nodeid, location) -> None:
        self.finished.add(nodeid)
        self._event("node_finish", nodeid=nodeid, outcome=self._node_outcome(nodeid))

    def pytest_keyboard_interrupt(self, excinfo) -> None:
        self.interrupted = True
        path = self._failure(str(excinfo.getrepr(showlocals=False)))
        self._event("interrupted", failure_path=path)

    def pytest_internalerror(self, excrepr, excinfo) -> None:
        self.internal_error = True
        self._event("internal_error", failure_path=self._failure(str(excrepr)))

    def pytest_sessionfinish(self, session, exitstatus) -> None:
        self._event("session_finish", exit_code=int(exitstatus))

    def _node_outcome(self, nodeid: str) -> str:
        if nodeid not in self.started:
            return "not_run"
        if nodeid not in self.finished:
            return "incomplete"
        reports = self.reports.get(nodeid, [])
        if any(row["outcome"] == "failed" and row["when"] != "call" for row in reports):
            return "error"
        if any(row["outcome"] == "failed" for row in reports):
            return "failed"
        skipped = [row for row in reports if row["outcome"] == "skipped"]
        if skipped:
            return "xfailed" if any(row["wasxfail"] for row in skipped) else "skipped"
        if not any(row["when"] == "teardown" for row in reports):
            return "incomplete"
        calls = [row for row in reports if row["when"] == "call"]
        if calls and all(row["outcome"] == "passed" for row in calls):
            return "xpassed" if any(row["wasxfail"] for row in calls) else "passed"
        return "incomplete"

    def finish(self, exit_code: int, exception: BaseException | None = None) -> int:
        """The runner owns the single terminal record after pytest has returned."""
        if self.finalized:
            raise RuntimeError("Regression evidence already finalized")
        self.finalized = True
        pytest_exit_code = int(exit_code)
        nodes = list(dict.fromkeys([*self.nodes, *self.reports, *sorted(self.started)]))
        outcomes = {node: self._node_outcome(node) for node in nodes}
        if exception is not None:
            path = self._failure("".join(_format_exception(type(exception), exception, exception.__traceback__)))
            self._event("runner_exception", exception_type=type(exception).__name__, failure_path=path)
        if self.collection_problem:
            status = "collection_mismatch"
        elif self.collection_errors:
            status = "collection_error"
        elif self.interrupted or isinstance(exception, KeyboardInterrupt):
            status = "interrupted"
        elif self.internal_error:
            status = "internal_error"
        elif exception is not None:
            status = "runner_error"
        else:
            status = {0: "collected" if self.collect_only else "passed", 1: "failed",
                      2: "interrupted", 3: "internal_error", 4: "usage_error",
                      5: "no_tests"}.get(exit_code, "runner_error")
        if status == "passed" and any(value in {"failed", "error"} for value in outcomes.values()):
            # A sessionfinish plugin can replace pytest's exit status. Its zero
            # cannot erase actual native phase failures already recorded here.
            status, exit_code = "failed", 1
        if status == "passed" and (not self.nodes or any(value in {"not_run", "incomplete"}
                                                        for value in outcomes.values())):
            status, exit_code = "runner_error", 3
        if status not in {"passed", "collected"} and exit_code == 0:
            exit_code = {"failed": 1, "interrupted": 2, "collection_mismatch": 4,
                         "collection_error": 2}.get(status, 3)
        result = {"schema": "regression_result.v1", "exit_code": int(exit_code), "status": status,
                  "pytest_exit_code": pytest_exit_code,
                  "collected": len(self.nodes), "finished": len(self.finished),
                  "node_outcomes": outcomes, "phase_counts": self.phase_counts,
                  "collection_errors": self.collection_errors, "collect_only": self.collect_only,
                  "junit_present": (self.run / "junit.xml").is_file(),
                  "elapsed_seconds": max(0.0, _monotonic() - self.started_at),
                  "finished_at": datetime.now(timezone.utc).isoformat()}
        self._event("run_finish", status=status, exit_code=int(exit_code))
        self._json("result.json", result)
        self.events.close()
        return int(exit_code)
