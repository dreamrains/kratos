"""Run deterministic, zero-Provider regression suites in an isolated directory."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shlex
import sys
import uuid


EVIDENCE_ENVIRONMENT_NAMES = ('DATA_AGENT_S3_ASK_EVIDENCE', 'DATA_AGENT_S3_AXIS_SELECTION_EVIDENCE', 'DATA_AGENT_S3_BUSINESS_TABLE_EVIDENCE', 'DATA_AGENT_S3_CATEGORY_SCALE_EVIDENCE', 'DATA_AGENT_S3_CHART_AGGREGATION_EVIDENCE', 'DATA_AGENT_S3_CHART_BINDING_EVIDENCE', 'DATA_AGENT_S3_CHART_BOX_AXIS_EVIDENCE', 'DATA_AGENT_S3_CHART_ERROR_EVIDENCE', 'DATA_AGENT_S3_CHART_FINITE_EVIDENCE', 'DATA_AGENT_S3_CHART_FUNNEL_LINE_EVIDENCE', 'DATA_AGENT_S3_CHART_MODES_EVIDENCE', 'DATA_AGENT_S3_CHART_PARAMETERS_EVIDENCE', 'DATA_AGENT_S3_CHART_SELECTORS_EVIDENCE', 'DATA_AGENT_S3_CHART_SERIES_EVIDENCE', 'DATA_AGENT_S3_CHART_SOURCE_EVIDENCE', 'DATA_AGENT_S3_CHART_WRITE_EVIDENCE', 'DATA_AGENT_S3_COMPACT_INTEGRITY_EVIDENCE', 'DATA_AGENT_S3_HTML_TEXT_EVIDENCE', 'DATA_AGENT_S3_LINE_TIME_EVIDENCE', 'DATA_AGENT_S3_NUMERIC_AXIS_EVIDENCE', 'DATA_AGENT_S3_ORIGINAL_BUDGET_EVIDENCE', 'DATA_AGENT_S3_ORIGINAL_SCOPE_EVIDENCE', 'DATA_AGENT_S3_PIE_AGGREGATION_EVIDENCE', 'DATA_AGENT_S3_PYTHON_EVIDENCE', 'DATA_AGENT_S3_STACKED_GROUPS_EVIDENCE', 'DATA_AGENT_S3_SYNTHESIS_ALIAS_EVIDENCE', 'DATA_AGENT_S3_SYNTHESIS_EVIDENCE', 'DATA_AGENT_S3_SYNTHESIS_PERSISTENCE_EVIDENCE', 'DATA_AGENT_S3_UNBOUND_GROUP_EVIDENCE', 'DATA_AGENT_S3_UPLOAD_ATOMIC_EVIDENCE', 'DATA_AGENT_S3_DISTRIBUTION_ID_EVIDENCE', 'DATA_AGENT_S3_ANALYSIS_SUMMARY_EVIDENCE', 'DATA_AGENT_S3_EVIDENCE_RECORD_EVIDENCE')

# Shared-owner smoke; explicit paths replace this set. Full collects every test.
QUICK_TESTS = (
    "tests/test_execution_control.py::test_budget_soft_and_hard_thresholds",
    "tests/test_execution_control.py::test_confirmation_checkpoint_preserves_physical_limits_errors_and_duplicates",
    "tests/test_execution_control.py::test_confirmation_checkpoint_does_not_reset_elapsed_time_after_restart",
    "tests/test_execution_control.py::test_confirmation_checkpoint_rejects_corruption_without_new_allowance",
    "tests/test_s5_native_entry.py::test_native_two_turns_use_real_producer_and_exact_answer_once",
    "tests/test_execution_authorization.py::test_authorized_original_normal_count_still_runs_native_method_and_once_review",
    "tests/test_execution_authorization.py::test_closed_unknown_or_invalid_authorization_never_grants_data_execution",
    "tests/test_execution_authorization.py::test_pre_main_post_share_the_original_physical_ledger_and_no_new_retry_allowance",
    "tests/test_execution_authorization.py::test_request_original_storage_failure_is_local_and_stops_before_any_physical_call",
    "tests/test_execution_authorization.py::test_source_version_change_while_authorization_inflight_has_no_late_authority",
    "tests/test_execution_authorization.py::test_cancellation_while_authorization_inflight_has_no_late_authority",
    "tests/test_trusted_publication_runtime.py::test_actual_business_confirmation_resume_publishes_once_and_replay_does_not_execute",
    "tests/test_upload_object_binding.py::test_selected_upload_cannot_be_consumed_through_another_actual_input",
    "tests/test_shared_contract_normal_chains.py::test_normal_upload_rows12_mean15_independent_review_cold_refresh_answer",
    "tests/test_trusted_publication_runtime.py::test_commit_failure_exposes_no_success_and_preserves_prior_history",
    "tests/test_filter_scope_proof.py::test_actual_filter_proof_fresh_fence_rejects_original_changes",
    "tests/test_trusted_publication_runtime.py::test_actual_http_sse_terminal_agrees_with_accepted_body_and_durable_run",
    "tests/test_trusted_publication_runtime.py::test_rewording_uses_exact_original_answer_and_its_current_receipts",
    "tests/test_request_business_owner.py::test_prior_request_scope_rejects_wrong_namespace_business_and_stale_origin",
    "tests/test_trusted_publication_runtime.py::test_exact_evidence_after_restart_reads_saved_answer_without_recalculating_data",
)

SLOW_TESTS = (
    "tests/real_data",
    "tests/test_comprehensive_analysis_flow.py",
    "tests/test_optimization_comparison.py",
    "tests/test_phase_comprehensive.py",
    "tests/test_pipeline_comprehensive.py",
)


def _new_run_dir(root: Path, requested: str | None) -> Path:
    if requested:
        run = (root / requested).resolve()
    else:
        stamp = datetime.now(timezone.utc).strftime("%y%m%d")
        run = (root / "tmp" / "r" / f"{stamp}-{uuid.uuid4().hex[:8]}").resolve()
    tmp_root = (root / "tmp").resolve()
    if not run.is_relative_to(tmp_root) or run.exists():
        raise SystemExit("run directory must be a fresh path inside repository tmp")
    run.mkdir(parents=True)
    return run


def _suite_paths(suite: str, requested: list[str]) -> list[str]:
    if suite == "full-offline" and requested:
        raise ValueError("full-offline always collects all tests; use quick for explicit test paths")
    if requested:
        return requested
    if suite == "quick":
        return list(QUICK_TESTS)
    if suite == "slow-offline":
        return list(SLOW_TESTS)
    return ["tests"]


def _full_display_options(value: str) -> list[str]:
    """Accept display options without inheriting hidden scope or stop controls."""
    tokens = shlex.split(value)
    result = []
    index = 0
    choices = {"--tb": {"auto", "long", "short", "line", "native", "no"},
               "--color": {"yes", "no", "auto"}}
    flags = {"-q", "-qq", "--quiet", "-v", "-vv", "-vvv", "--verbose",
             "--no-header", "--no-summary"}
    while index < len(tokens):
        token = tokens[index]
        if token in flags:
            result.append(token)
        else:
            option, separator, argument = token.partition("=")
            if option not in choices:
                label = option if option.startswith("-") else "positional argument"
                raise ValueError("full-offline refuses inherited pytest scope or unknown option: " + label)
            if not separator:
                index += 1
                argument = tokens[index] if index < len(tokens) else ""
            if argument not in choices[option]:
                raise ValueError("Invalid inherited pytest display option: " + option)
            result.append(option + "=" + argument)
        index += 1
    return result


def _expected_nodes(root: Path, requested: str | None) -> list[str] | None:
    if requested is None:
        return None
    value = json.loads((root / requested).read_text(encoding="utf-8"))
    if (not isinstance(value, dict) or value.get("schema") != "regression_collection.v1"
            or not isinstance(value.get("nodes"), list)
            or any(not isinstance(node, str) or not node for node in value["nodes"])):
        raise ValueError("Expected collection must contain regression_collection.v1 and original node IDs")
    nodes = value["nodes"]
    if len(set(nodes)) != len(nodes):
        raise ValueError("Expected collection contains duplicate node IDs")
    if "node_count" in value and (type(value["node_count"]) is not int or value["node_count"] != len(nodes)):
        raise ValueError("Expected collection node_count does not match its nodes")
    return nodes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", nargs="?", choices=("quick", "full-offline", "slow-offline"), default="full-offline")
    parser.add_argument("paths", nargs="*", help="optional explicit paths below tests/")
    parser.add_argument("--run-dir", help="fresh path below tmp/; generated automatically when omitted")
    parser.add_argument("--collect-only", action="store_true", help="freeze collection without executing tests")
    parser.add_argument("--expected-collection", help="previous collection.json whose exact node set must be collected")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[2]
    try:
        paths = _suite_paths(args.suite, args.paths)
        expected_nodes = _expected_nodes(root, args.expected_collection)
        display_options = (_full_display_options(os.environ.get("PYTEST_ADDOPTS", ""))
                           if args.suite == "full-offline" else [])
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    # Named nodes keep the quick suite bounded; full-offline still collects all tests.
    resolved_paths = [(root / path.split("::", 1)[0]).resolve() for path in paths]
    tests_root = (root / "tests").resolve()
    if any(not path.is_relative_to(tests_root) or not path.exists() for path in resolved_paths):
        raise SystemExit("every test path must exist below tests/")
    run = _new_run_dir(root, args.run_dir)

    os.environ.update(
        API_BASE="http://127.0.0.1:9",
        API_KEY="data-agent-offline-no-provider",
        GOLDEN_LIVE_SMOKE="0",
        DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED="0",
        WORKSPACE_DIR=str(run / "workspace"),
        SESSIONS_DIR=str(run / "sessions"),
    )
    # Bind every evidence partition before importing pytest/project modules.
    evidence_env = {name: str(run / 'evidence' / f'e{i:02}') for i, name in enumerate(EVIDENCE_ENVIRONMENT_NAMES)}
    os.environ.update(evidence_env, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', GIT_OPTIONAL_LOCKS='0')
    for path in evidence_env.values():Path(path).mkdir(parents=True,exist_ok=True)
    (run / 'evidence-env.json').write_text(json.dumps(evidence_env, indent=2), encoding='utf-8')
    sys.path[:0] = [str(root), str(root / "src")]

    import pytest
    from scripts.testing.regression_evidence import RegressionEvidence

    if args.suite == "full-offline":
        # Pass vetted presentation options explicitly; pytest must not reparse
        # the inherited environment and silently narrow this complete suite.
        os.environ.pop("PYTEST_ADDOPTS", None)

    # Legacy capture helpers use this basename as their evidence partition.
    # Each complete run needs a fresh partition as well as a fresh parent.
    basetemp = run / uuid.uuid4().hex[:8]
    print(f"suite={args.suite} tests={len(paths)} run_dir={run.relative_to(root)} basetemp={basetemp.relative_to(root)} provider_calls=forbidden")
    reporter = RegressionEvidence(run, root=root, full=args.suite == "full-offline",
                                  collect_only=args.collect_only, expected_nodes=expected_nodes)
    command = [
        *paths,
        "-q",
        *display_options,
        "-p", "no:cacheprovider",
        "--basetemp=" + str(basetemp),
        "--junitxml=" + str(run / "junit.xml"),
        *(["--collect-only"] if args.collect_only else []),
    ]
    exception = None
    try:
        exit_code = int(pytest.main(command, plugins=[reporter]))
    except KeyboardInterrupt as exc:
        exception, exit_code = exc, 2
    except BaseException as exc:
        exception, exit_code = exc, 3
    exit_code = reporter.finish(exit_code, exception)
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
