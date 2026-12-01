"""Q38: an ungranted object is refused before any byte of it is read.

The four file entries of the product are ``read_file`` (raw page), ``load_data``
(a file input), ``load_sql`` (a file-backed database) and the workspace file
catalogue ``list_files``. Each one is driven through its real admission,
dispatch and receipt owner with a scripted model; the counters below wrap
``Path.read_bytes``/``open`` so the assertion is about the physical read, never
about the refusal payload alone.

A granted object keeps its recorded version: reading it back returns the bytes
the owner staged, while a file changed at the same path is a different version
and is reported instead of being returned as the old one.
"""
from __future__ import annotations

import hashlib
import io
import json
import sqlite3
from pathlib import Path

import pytest

from data_agent.agent.publication.contracts import ContractError
from tests.support.publication_runtime import (
    kernel_request_frame,
    native_operation_request,
    native_tool_receipt,
)

SALES = b"day,amount\n" + b"".join(f"2026-09-{day:02d},10\n".encode() for day in range(1, 13))
OTHER = b"day,amount\n2026-09-01,3\n"


@pytest.fixture
def storage(tmp_path, monkeypatch):
    from data_agent.config import get_config

    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    monkeypatch.setattr(cfg, "workspace_dir", tmp_path / "workspace")
    return cfg


class _Recorder:
    """The scripted model that never proposes anything; the test does the calls."""

    def __init__(self):
        self.requests = []

    def chat(self, messages, system="", tools=None, **kwargs):
        from data_agent.llm.client import Response

        self.requests.append({"system": system, "tools": [t["name"] for t in tools or []],
                              "messages": messages})
        return Response(text="")

    chat_once = chat

    def stream_chat_structured(self, *args, **kwargs):
        from data_agent.llm.client import StreamComplete

        yield StreamComplete(self.chat(*args, **kwargs))


def _loop(session_id):
    from data_agent.agent.loop import AgentLoop

    return AgentLoop(client=_Recorder(), session_id=session_id)


class _ByteCounter:
    """Counts reads of one exact path, before and after the refusal."""

    def __init__(self, monkeypatch, target: Path):
        self.target = target.resolve()
        self.reads = 0
        self.opens = 0
        counter = self
        real_read = Path.read_bytes
        real_open = io.open

        def read_bytes(path, *args, **kwargs):
            if counter._same(path):
                counter.reads += 1
            return real_read(path, *args, **kwargs)

        def tracked_open(file, *args, **kwargs):
            if counter._same(file):
                counter.opens += 1
            return real_open(file, *args, **kwargs)

        monkeypatch.setattr(Path, "read_bytes", read_bytes)
        monkeypatch.setattr(io, "open", tracked_open)

    def _same(self, candidate):
        try:
            return Path(candidate).resolve() == self.target
        except (OSError, TypeError, ValueError):
            return False

    @property
    def total(self):
        return self.reads + self.opens


def test_four_ungranted_entries_read_zero_bytes_of_the_candidate(storage, monkeypatch):
    """Absolute, workspace-search, session-output and database paths all refuse first."""
    from data_agent.agent.context import use_agent_context

    loop = _loop("q38-zero-byte")
    project_file = storage.workspace_resolved / "candidate.csv"
    project_file.parent.mkdir(parents=True, exist_ok=True)
    project_file.write_bytes(OTHER)
    planted = storage.sessions_resolved / loop.session_id / "output" / "planted.csv"
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_bytes(OTHER)
    database = storage.workspace_resolved / "candidate.sqlite"
    with sqlite3.connect(database) as db:
        db.execute("create table t(amount integer)")
        db.execute("insert into t values (5)")

    cases = [
        ("read_file", {"path": str(project_file)}, project_file),
        ("read_file", {"path": "output/planted.csv"}, planted),
        ("load_data", {"source": str(project_file), "name": "stolen"}, project_file),
        ("load_data", {"source": "candidate.csv", "name": "searched"}, project_file),
        ("load_data", {"source": "output/planted.csv", "name": "output"}, planted),
        ("load_sql", {"connection_string": f"sqlite:///{database.as_posix()}",
                      "query": "SELECT sum(amount) AS total FROM t", "name": "sql"}, database),
    ]
    with use_agent_context(loop.context):
        before = {row["id"] for row in loop.context.analysis_state.tool_receipts}
        for name, arguments, target in cases:
            counter = _ByteCounter(monkeypatch, target)
            receipt_id, refused = native_tool_receipt(loop, "registry", name, arguments)
            assert not receipt_id, (name, arguments, refused)
            assert counter.total == 0, (name, arguments, counter.total)
            code = refused.get("code") or refused.get("error_type")
            assert code in {"file_not_granted", "sql_connection_not_granted"}, (name, arguments, refused)
            assert "2026-09" not in json.dumps(refused), (name, arguments)
        # No receipt, dataset or other durable effect came from any refusal.
        assert {row["id"] for row in loop.context.analysis_state.tool_receipts} == before
        assert loop.context.workspace.list_datasets() == {}

    # The catalogue entry is not a content read either: an ungranted file is
    # absent from the enumeration instead of being opened to hash it.
    with use_agent_context(loop.context):
        native_operation_request(loop, "列出本会话可读的文件目录。", ["list_files"])
        counter = _ByteCounter(monkeypatch, project_file)
        receipt_id, catalog = native_tool_receipt(loop, "registry", "list_files", {"pattern": "**/*"})
        assert receipt_id and catalog["schema_version"] == "file_catalog.v1", catalog
        assert counter.total == 0, counter.total
        assert all("candidate.csv" not in row["path"] for row in catalog["entries"]), catalog


def test_host_named_source_reads_the_exact_staged_version(storage, monkeypatch):
    """A granted file is readable; the same path changed is a different version."""
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.request_context import stage_local_sources

    loop = _loop("q38-version")
    named = storage.workspace_resolved / "named.csv"
    named.parent.mkdir(parents=True, exist_ok=True)
    named.write_bytes(OTHER)
    with use_agent_context(loop.context):
        stage_local_sources(loop, [str(named)])
        kernel_request_frame(loop, ["read_file"])
        receipt_id, page = native_tool_receipt(loop, "registry", "read_file",
                                               {"path": str(named), "max_chars": 2000})
        assert receipt_id and page["content"] == OTHER.decode("utf-8"), page
        assert page["sha256"] == hashlib.sha256(OTHER).hexdigest(), page

        # Same path, new bytes: not the version this request named.
        named.write_bytes(SALES)
        receipt_id, changed = native_tool_receipt(loop, "registry", "read_file",
                                                  {"path": str(named), "max_chars": 2000})
        assert not receipt_id and changed["code"] == "file_source_changed", changed
        assert "2026-09" not in json.dumps(changed), changed

        # An explicit new request stages the new version; that version is readable
        # and the old receipt still describes the old bytes.
        from uuid import uuid4
        loop.messages.append({"role": "user", "request_id": "msg_" + uuid4().hex,
                              "content": "请读取换版后的 named.csv 原文。"})
        stage_local_sources(loop, [str(named)])
        kernel_request_frame(loop, ["read_file"])
        again, second = native_tool_receipt(loop, "registry", "read_file",
                                            {"path": str(named), "max_chars": 2000})
        assert again and second["sha256"] == hashlib.sha256(SALES).hexdigest(), second


def test_loaded_dataset_source_keeps_the_loaded_version(storage, monkeypatch):
    """A dataset loaded from a file stays readable as that version; drift is refused."""
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.request_context import stage_local_sources
    from tests.support.publication_inputs import load_original_input

    loop = _loop("q38-loaded")
    source = storage.inbox_dir / "orders.csv"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(SALES)
    with use_agent_context(loop.context):
        receipt_id, loaded = load_original_input(loop, source, "orders")
        assert receipt_id and loaded["status"] == "loaded", loaded
        identity = loop.context.workspace.get_data_identity("orders")
        digests = {origin.get("file_sha256") for origin in identity.get("source_origins") or ()}
        assert "sha256:" + hashlib.sha256(SALES).hexdigest() in digests, identity

        # Same session, later request: the loaded version is still a source.
        from uuid import uuid4
        loop.messages.append({"role": "user", "request_id": "msg_" + uuid4().hex,
                              "content": "请再读一次已加载订单文件的原文。"})
        kernel_request_frame(loop, ["read_file"])
        receipt_id, page = native_tool_receipt(loop, "registry", "read_file",
                                               {"path": str(source), "max_chars": 2000})
        assert receipt_id and page["sha256"] == hashlib.sha256(SALES).hexdigest(), page

        # The host-named path is repaired in place: content drift is not the
        # loaded version, and is refused rather than served as the old answer.
        source.write_bytes(OTHER)
        receipt_id, changed = native_tool_receipt(loop, "registry", "read_file",
                                                  {"path": str(source), "max_chars": 2000})
        assert not receipt_id and changed["code"] == "file_source_changed", changed


def test_reload_of_a_changed_file_is_an_explicit_new_version(storage):
    """A changed file the host names again is a legitimate new version."""
    from data_agent.agent.context import use_agent_context

    loop = _loop("q38-reload")
    source = storage.inbox_dir / "metrics.csv"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(SALES)
    with use_agent_context(loop.context):
        from tests.support.publication_inputs import load_original_input

        first, loaded = load_original_input(loop, source, "metrics")
        assert first and loaded["status"] == "loaded", loaded
        original_version = loop.context.workspace.get_data_identity("metrics")["version_id"]
        source.write_bytes(OTHER)
        from uuid import uuid4
        loop.messages.append({"role": "user", "request_id": "msg_" + uuid4().hex,
                              "content": "请把 metrics 更新为新版文件。"})
        from data_agent.agent.request_context import stage_local_sources

        stage_local_sources(loop, [str(source)])
        kernel_request_frame(loop, ["reload_data"])
        second, reloaded = native_tool_receipt(loop, "registry", "reload_data",
                                               {"source": str(source), "name": "metrics"})
        assert second and reloaded["status"] == "loaded", reloaded
        current = loop.context.workspace.get_data_identity("metrics")
        assert current["version_id"] != original_version, current
        rows = loop.context.workspace.list_datasets()
        assert rows["metrics"]["rows"] == 1, rows["metrics"]
        assert original_version in loop.context.workspace.get_data_identity(
            reloaded["archived_dataset"])["version_id"], reloaded


def test_raw_read_of_another_sessions_upload_is_refused(storage):
    """The cross-session negative stays: another session's stored file grants nothing.

    Resolution refuses the foreign path before any tool read; either refusal is
    a pre-read refusal, and the bytes never travel in the payload.
    """
    from data_agent.agent.context import use_agent_context

    loop = _loop("q38-cross-session")
    foreign = storage.sessions_resolved / "another-session" / "uploads" / ("a" * 32) / "foreign.csv"
    foreign.parent.mkdir(parents=True, exist_ok=True)
    foreign.write_bytes(SALES)
    with use_agent_context(loop.context):
        receipt_id, refused = native_tool_receipt(loop, "registry", "read_file",
                                                  {"path": str(foreign), "max_chars": 2000})
        assert not receipt_id, refused
        code = refused.get("code") or refused.get("error_type")
        assert code in {"file_not_granted", "execution_failed"}, refused
        assert "2026-09" not in json.dumps(refused)