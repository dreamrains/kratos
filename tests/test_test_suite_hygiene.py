"""Guard the canonical test suite against silent exclusions and live-test drift."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
REMOVED_LEGACY_RUNNERS = {
    "regression_test.py",
    "test_sse_reactivity.py",
    "test_tools_comprehensive.py",
    "test_v10_new.py",
    "test_v91.py",
    "test_web_gui.py",
    "test_web_workbench_replacement.py",
}
NON_TEST_SUPPORT_MODULES = {
    # Existing input/fixed-response/thin SDK support; none contains tests.
    "tests/support/component_drafts.py",
    "tests/support/hypothesis_cases.py",
    "tests/support/n2_browser_author.py",
    "tests/support/primary_text.py",
    "tests/support/publication_inputs.py",
    "tests/support/review_contract_author.py",
    "tests/support/review_observation.py",
    "tests/support/rewrite_author.py",
    "tests/support/scoped_context.py",
    "tests/support/sdk_metrics.py",
    "tests/support/sdk_roundtrip.py",
    "tests/__init__.py",
    "tests/conftest.py",
    "tests/support/__init__.py",
    "tests/support/real_data_manifest.py",
    "tests/support/synthesis_publication.py",
    "tests/support/chart_publication.py",
    "tests/support/source_units.py",
    "tests/support/session_publication.py",
    "tests/support/workspace_scope.py",
    "tests/support/publication_records.py",
    "tests/support/native_method_cases.py",
    "tests/support/native_publication_cases.py",
    "tests/support/slice3_original_inputs.py",
    "tests/support/slice3_publication.py",
    "tests/support/publication_runtime.py",  # Extracted shared models/fixtures;no tests are hidden here.
    "tests/support/audit_return.py",  # Typed fixed review transport; no semantic oracle.
    "tests/support/canonical_plan.py",  # Shared original internal plan fixture.
    "tests/support/m05_transport.py",  # Fixed original six-turn transport, no test exclusion.
    "tests/support/plan_inputs.py",  # Canonical history/goal setup shared by plan tests.
    "tests/support/scope_probe.py",  # Live dataset-boundary probe; no tests.
    "tests/support/rendered_text.py",  # Visible Markdown/table observer only; no test functions or exclusions.
    "tests/support/fixed_compaction.py",  # Shared fixed summary transport; no test definitions or exclusions.
    "tests/support/markdown_emitter.py",  # Typed-intent to frozen Markdown emitter; no tests.
    "tests/support/stage_a_replays.py",
    "tests/support/turn_script.py",
}


def test_test_tree_has_no_silent_collection_exclusions() -> None:
    conftest = TESTS / "conftest.py"
    assert not conftest.exists() or "collect_ignore" not in conftest.read_text(encoding="utf-8")


def test_removed_legacy_runners_do_not_return() -> None:
    present = {path.name for path in TESTS.rglob("*.py")}
    assert REMOVED_LEGACY_RUNNERS.isdisjoint(present)


def test_every_python_test_asset_is_pytest_discoverable() -> None:
    undiscoverable = [
        path.relative_to(ROOT).as_posix()
        for path in TESTS.rglob("*.py")
        if not path.name.startswith("test_")
        and path.relative_to(ROOT).as_posix() not in NON_TEST_SUPPORT_MODULES
    ]
    assert undiscoverable == []


def test_retired_acceptance_harness_does_not_return() -> None:
    for directory in (ROOT / "scripts" / "acceptance", TESTS / "acceptance"):
        assert not directory.exists() or not any(directory.rglob("*"))


def test_normal_tests_do_not_import_acceptance_helpers() -> None:
    offenders = [
        path.relative_to(ROOT).as_posix()
        for path in TESTS.rglob("*.py")
        if path.resolve() != Path(__file__).resolve()
        and "scripts.acceptance" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


def test_test_modules_do_not_embed_repo_specific_absolute_paths_or_exit() -> None:
    offenders: list[str] = []
    for path in TESTS.rglob("*.py"):
        if path == Path(__file__):
            continue
        source = path.read_text(encoding="utf-8")
        if "D:\\\\Project\\\\Daily\\\\data-agent" in source or "sys.exit(" in source:
            offenders.append(path.relative_to(ROOT).as_posix())
    assert offenders == []


def test_testing_guide_exists() -> None:
    assert (TESTS / "TESTING.md").is_file()
