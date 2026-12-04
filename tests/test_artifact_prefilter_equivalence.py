"""Observe the actual chart manifest and file at the ordinary HTTP commit boundary."""

from data_agent.session.history import committed_answer_refs
import data_agent.agent.publication.products as _owner_data_agent_agent_publication_products
from data_agent.agent.publication import accepted_answers as accepted_answer_owner
from copy import deepcopy
import hashlib
import io
import json

import pytest

from tests.test_shared_contract_normal_chains import engine as http_engine


ORIGINAL = "交付当前记录数和原金额图，保留真实来源。"


def _chart_turn(engine, monkeypatch, tmp_path, change):
    from plotly.graph_objects import Figure

    from data_agent.agent.publication import runtime
    from data_agent.session.history import list_artifacts, load_session
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from tests.test_n2_multiturn_context import ReturnAuthor, fixed_client

    _, cfg = engine
    # The optional image has no vote. Keep the actual HTML renderer and write.
    def no_png(*args, **kwargs):
        raise OSError("Optional PNG unavailable in the local fixture")

    monkeypatch.setattr(Figure, "to_image", no_png)
    setup = "请计算本轮附件 orders.csv 的记录数。"
    count = ("describe_dataset", {"name": "orders", "record_count": True})
    start = ("start_analysis", {"datasets": ["orders"]})
    author = ReturnAuthor(setup, [start, count], ("load_data", "start_analysis", "describe_dataset"),
                          [], select=None, statistic="rows")
    author.dataset="orders"
    requests = []
    client = fixed_client(author, requests)
    manager = AgentManager(client_factory=lambda **_: client, auxiliary_client_factory=lambda: client)
    app = create_app()
    app.config["agent_manager"] = manager
    sid = "chart_prefilter"
    raw = "day,amount\n" + "".join(f"2026-09-{day:02d},{10 if day <= 6 else 20}\n" for day in range(1, 13))

    def send(http, text, uploads=()):
        response = http.post("/api/chat", json={"session_id": sid, "message": text, "uploads": list(uploads)})
        assert response.status_code == 200
        events = response.get_data(as_text=True)
        (tmp_path / ("setup.sse" if uploads else "original.sse")).write_text(events, encoding="utf8")
        assert '"status": "completed"' in events, events

    with app.test_client() as http:
        ticket = http.post("/api/upload", data={"file": (io.BytesIO(raw.encode()), "orders.csv")},
                           content_type="multipart/form-data")
        assert ticket.status_code == 200
        assert ticket.json["sha256"] == "sha256:" + hashlib.sha256(raw.encode()).hexdigest()
        author.ticket=ticket.json
        send(http, setup, [ticket.json])
        loop = manager.get(sid)
        state = loop.context.analysis_state
        previous = deepcopy(committed_answer_refs(state.session_id))
        chart = ("create_chart", {"data": "orders", "chart_type": "bar", "x_col": "day",
                                  "y_col": "amount", "title": "Original amount chart",
                                  "purpose":"evidence", "evidence_ids":"$source_count"})
        model = ReturnAuthor(ORIGINAL, [start, count, chart], ("start_analysis", "describe_dataset", "create_chart"),
                             [], select=None)
        model.product_filters = [{"kind": "claim", "statistic": "rows"}, {"kind": "artifact"}]
        model.authored_business_batch=set()
        model.batch_actions=False
        model.review_titles.add("Original amount chart")
        loop.client = loop.auxiliary_llm_client = fixed_client(model, requests)
        original_commit = runtime._commit
        seen = []

        def observe_commit(active, message, text, **kwargs):
            candidate = active._accepted_answer
            if active is loop and not seen and candidate and candidate["source_snapshot"]["artifacts"]:
                assert committed_answer_refs(state.session_id) == previous
                root = cfg.sessions_resolved / sid
                artifact, = candidate["source_snapshot"]["artifacts"]
                reference, = [item for item in list_artifacts(sid) if item["id"] == artifact["id"]]
                file = root / artifact["path"]
                data = file.read_bytes()
                assert reference["sha256"] == artifact["sha256"] == "sha256:" + hashlib.sha256(data).hexdigest()
                (tmp_path / "original-chart.html").write_bytes(data)
                receipt_ids = tuple(active.context.turn_receipt_ids)
                expected = _owner_data_agent_agent_publication_products.collect_products(state, sid, receipt_ids=receipt_ids)
                claims, artifacts, gaps, identities, effects = expected
                rows, = [claim for claim in claims if claim.get("target", {}).get("statistic") == "rows"]
                assert rows["value"] == 12 and artifacts == [next(a for a in candidate["source_snapshot"]["artifacts"]
                                                                if a["id"] == artifact["id"])]
                assert artifacts[0]["target"]["receipt_id"] in receipt_ids
                assert identities["orders"] == active.context.workspace.get_data_identity("orders")
                assert not gaps and not effects
                touched = change(root, reference, file)
                calls = _observe_real_resolver(monkeypatch)
                actual = _owner_data_agent_agent_publication_products.collect_products(state, sid, receipt_ids=receipt_ids)
                seen.append((reference, expected, actual, calls[:], touched))
                assert committed_answer_refs(state.session_id) == previous
            return original_commit(active, message, text, **kwargs)

        monkeypatch.setattr(runtime, "_commit", observe_commit)
        send(http, ORIGINAL)
        assert seen, (model.calls, [])
        reference, expected, actual, calls, touched = seen[0]
        saved = load_session(sid)["messages"][-1]
        answer = accepted_answer_owner.read_answer(sid, saved["answer_ref"])
        panel = http.get(f"/api/sessions/{sid}").get_json()
        assert any(row.get("answer_ref") == saved["answer_ref"] and row["content"] == answer["body"]
                   for row in panel["messages"])
        assert "12" in answer["body"]
        (tmp_path / "chart-fault-proof.json").write_text(json.dumps({
            "original": ORIGINAL, "reference": reference, "expected": expected, "actual": actual,
            "resolver_calls": calls, "fault": touched, "answer": answer, "requests": requests, "Provider": 0,
        }, ensure_ascii=False, indent=2), encoding="utf8")
        return reference, expected, actual, calls, touched, answer


def _observe_real_resolver(monkeypatch):
    from data_agent.agent.publication import facts

    original = facts.resolve_artifact
    calls = []

    def observe(**arguments):
        calls.append(deepcopy(arguments))
        return original(**arguments)

    monkeypatch.setattr(facts, "resolve_artifact", observe)
    return calls


def test_irrelevant_valid_missing_bad_sha_and_path_alias_preserve_all_products(http_engine, monkeypatch, tmp_path):
    from data_agent.session.history import list_artifacts, register_artifact

    def change(root, reference, file):
        notes = root / "notes"
        notes.mkdir()
        good = notes / "unrelated.txt"
        good.write_text("Independent unrequested original", encoding="utf-8")
        bad = notes / "bad-digest.txt"
        bad.write_text("Actual bytes with a deliberately wrong manifest SHA", encoding="utf-8")
        paths = [f"sessions/{root.name}/notes/{name}" for name in ("unrelated.txt", "missing.txt", "bad-digest.txt")]
        paths.append(reference["path"].replace("/charts/", "/charts/./"))
        for path in paths:
            register_artifact(root.name, path, "file", "Not an executed chart product")
        manifest = list_artifacts(root.name)
        entries = {item["path"]: item for item in manifest}
        entries[paths[2]]["sha256"] = "sha256:" + "0" * 64
        (root / "artifacts.json").write_text(json.dumps(manifest), encoding="utf-8")
        assert entries[paths[0]]["sha256"] and not (notes / "missing.txt").exists()
        assert entries[paths[3]]["sha256"] == reference["sha256"]
        return [entries[path]["id"] for path in paths]

    ref, expected, actual, calls, unrelated, answer = _chart_turn(http_engine, monkeypatch, tmp_path, change)
    assert actual == expected
    assert [call["artifact_id"] for call in calls] == [ref["id"]]
    assert calls[0]["expected_sha256"] == ref["sha256"]
    assert not set(unrelated) & {call["artifact_id"] for call in calls}
    assert [a["id"] for a in answer["source_snapshot"]["artifacts"]] == [ref["id"]]


@pytest.mark.parametrize("fault", ["file_bytes", "manifest_sha", "raw_path_alias"])
def test_related_chart_still_requires_exact_manifest_path_and_actual_bytes(http_engine, monkeypatch, tmp_path, fault):
    from data_agent.session.history import list_artifacts

    def change(root, reference, file):
        if fault == "file_bytes":
            file.write_bytes(file.read_bytes() + b"\nchanged original chart bytes\n")
            assert "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest() != reference["sha256"]
        else:
            manifest = list_artifacts(root.name)
            related, = [item for item in manifest if item["id"] == reference["id"]]
            if fault == "manifest_sha":
                related["sha256"] = "sha256:" + "0" * 64
            else:
                related["path"] = related["path"].replace("/charts/", "/charts/./")
                assert related["path"] != reference["path"]
                assert (root / related["path"].split("/", 2)[2]).resolve() == file.resolve()
            (root / "artifacts.json").write_text(json.dumps(manifest), encoding="utf-8")
        return fault

    ref, expected, actual, calls, touched, answer = _chart_turn(http_engine, monkeypatch, tmp_path, change)
    assert touched == fault
    assert not actual[1] and not answer["source_snapshot"]["artifacts"] and not answer["artifact_refs"]
    assert (actual[0], actual[2], actual[3], actual[4]) == (expected[0], expected[2], expected[3], expected[4])
    assert [call["artifact_id"] for call in calls] == ([] if fault == "raw_path_alias" else [ref["id"]])
