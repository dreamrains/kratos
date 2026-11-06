"""Artifact relevance filtering preserves products and the real file verifier.

The fixture produces the chart and measurement through their registered tools.
Only the existing manifest or actual chart bytes are changed below; the resolver
observer always delegates to the real owner and supplies no successful proof.
"""
from copy import deepcopy
import hashlib
import json

import pytest

from tests.support.publication_runtime import request
from tests.test_trusted_publication_semantics import engine, execute


def _original_chart(engine):
    from data_agent.agent.publication.runtime import collect_products
    from data_agent.session.history import list_artifacts

    loop, cfg = engine
    request(loop, "交付当前记录数和原金额图，保留真实来源。", [
        {"kind": "measurement", "scope": {"datasets": ["orders"], "quantity": "rows"}},
        {"kind": "chart", "scope": {"datasets": ["orders"]}},
    ])
    execute(loop, "describe_dataset", {"name": "orders", "record_count": True})
    receipt_id, result = execute(loop, "create_chart", {
        "data": "orders", "chart_type": "bar", "x_col": "day",
        "y_col": "amount", "title": "Original amount chart",
    })
    assert receipt_id and result.get("artifact_path"), result
    reference = next(item for item in list_artifacts(loop.session_id)
                     if item["path"] == result["artifact_path"])
    original = collect_products(loop.context.analysis_state, loop.session_id)
    claims, artifacts, gaps, identities, effects = original
    rows = [claim for claim in claims if claim.get("target", {}).get("statistic") == "rows"]
    assert len(rows) == 1 and rows[0]["value"] == 12
    assert len(artifacts) == 1 and artifacts[0]["id"] == reference["id"]
    assert artifacts[0]["target"]["receipt_id"] == receipt_id
    assert identities["orders"] == loop.context.workspace.get_data_identity("orders")
    # The chart is a real artifact, not an arbitrary numerical field adapter.
    # Keep that exact native diagnostic; do not mistake it for a missing chart
    # or silently tolerate unrelated source/measurement failures.
    assert gaps == [{
        "receipt_id": receipt_id, "code": "native_unsupported",
        "reason": "该工具没有公开测量适配；原产物仍可保留，不能自动提升任意字段。",
    }]
    assert effects == []
    file = cfg.sessions_resolved.parent / result["artifact_path"]
    assert reference["sha256"] == "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest()
    return loop, cfg, reference, original, file


def _observe_real_resolver(monkeypatch):
    from data_agent.agent.publication import runtime

    original = runtime.resolve_artifact
    calls = []

    def observe(**arguments):
        calls.append(deepcopy(arguments))
        return original(**arguments)

    monkeypatch.setattr(runtime, "resolve_artifact", observe)
    return calls


def test_irrelevant_valid_missing_bad_sha_and_path_alias_preserve_all_products(engine, monkeypatch):
    from data_agent.agent.publication.runtime import collect_products
    from data_agent.session.history import list_artifacts, register_artifact

    loop, cfg, reference, expected, _ = _original_chart(engine)
    root = cfg.sessions_resolved / loop.session_id
    notes = root / "notes"
    notes.mkdir()
    good = notes / "unrelated.txt"
    good.write_text("Independent unrequested original", encoding="utf-8")
    bad = notes / "bad-digest.txt"
    bad.write_text("Actual bytes with a deliberately wrong manifest SHA", encoding="utf-8")
    paths = [
        f"sessions/{loop.session_id}/notes/unrelated.txt",
        f"sessions/{loop.session_id}/notes/missing.txt",
        f"sessions/{loop.session_id}/notes/bad-digest.txt",
        reference["path"].replace("/charts/", "/charts/./"),
    ]
    for path in paths:
        register_artifact(loop.session_id, path, "file", "Not an executed chart product")
    manifest = list_artifacts(loop.session_id)
    next(item for item in manifest if item["path"] == paths[2])["sha256"] = "sha256:" + "0" * 64
    (root / "artifacts.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert next(item for item in manifest if item["path"] == paths[0])["sha256"]
    assert not (notes / "missing.txt").exists()
    assert next(item for item in manifest if item["path"] == paths[3])["sha256"] == reference["sha256"]

    calls = _observe_real_resolver(monkeypatch)
    actual = collect_products(loop.context.analysis_state, loop.session_id)

    # Compare the complete product tuple, including claims, gaps, identities
    # and effects; retaining the chart alone would miss collateral changes.
    assert actual == expected
    assert [call["artifact_id"] for call in calls] == [reference["id"]]
    assert calls[0]["expected_sha256"] == reference["sha256"]
    assert not {item["id"] for item in manifest if item["path"] in paths} & {
        call["artifact_id"] for call in calls
    }


@pytest.mark.parametrize("fault", ["file_bytes", "manifest_sha", "raw_path_alias"])
def test_related_chart_still_requires_exact_manifest_path_and_actual_bytes(engine, monkeypatch, fault):
    from data_agent.agent.publication.runtime import collect_products
    from data_agent.session.history import list_artifacts

    loop, cfg, reference, expected, file = _original_chart(engine)
    manifest_path = cfg.sessions_resolved / loop.session_id / "artifacts.json"
    if fault == "file_bytes":
        file.write_bytes(file.read_bytes() + b"\nchanged original chart bytes\n")
        assert "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest() != reference["sha256"]
    else:
        manifest = list_artifacts(loop.session_id)
        related = next(item for item in manifest if item["id"] == reference["id"])
        if fault == "manifest_sha":
            related["sha256"] = "sha256:" + "0" * 64
        else:
            related["path"] = related["path"].replace("/charts/", "/charts/./")
            assert related["path"] != reference["path"]
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    calls = _observe_real_resolver(monkeypatch)
    actual = collect_products(loop.context.analysis_state, loop.session_id)

    assert actual[1] == []  # A stale or merely equivalent path grants no chart.
    assert (actual[0], actual[2], actual[3], actual[4]) == (
        expected[0], expected[2], expected[3], expected[4]
    )
    assert [call["artifact_id"] for call in calls] == (
        [] if fault == "raw_path_alias" else [reference["id"]]
    )
    assert loop.context.analysis_state.accepted_answers == []
