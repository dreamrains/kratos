"""Host direct grant of session sources: independent oracles on the real loop.

No independent authorization model exists any more. These tests drive the real
``AgentLoop.stream_turn`` with a scripted model and read every request the host
actually dispatches. Expected values come from the CSV text written here, never
from a host ledger or a model's own numbers.
"""
from __future__ import annotations

from data_agent.session.history import committed_answer_refs

import hashlib
import io
import json
import re
from copy import deepcopy

import pytest

from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.publication.live_review import INSTRUCTIONS
from data_agent.llm.client import Response, StreamComplete, StreamTextDelta, ToolCall
from data_agent.session.uploads import bind_uploads_to_session, stage_bound_uploads

SALES = b"day,amount\n" + b"".join(f"2026-09-{day:02d},10\n".encode() for day in range(1, 13))
OTHER = b"day,amount\n2026-09-01,3\n2026-09-02,4\n"
TICKET_LINE = re.compile(r"- (\S+) \(upload_id=([0-9a-f]{32}), source=upload:[0-9a-f]{32}, "
                         r"sha256=(sha256:[0-9a-f]{64}), (loaded_as=\S+|not loaded)\)")


@pytest.fixture
def storage(tmp_path, monkeypatch):
    from data_agent.config import get_config

    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    monkeypatch.setattr(cfg, "workspace_dir", tmp_path / "workspace")
    return cfg


def _csv_bytes(rows: list[tuple[str, int]]) -> bytes:
    return b"day,amount\n" + b"".join(f"{day},{amount}\n".encode() for day, amount in rows)


def _upload(http, filename: str, raw: bytes) -> dict:
    response = http.post("/api/upload", data={"file": (io.BytesIO(raw), filename)})
    assert response.status_code == 200, response.get_data(as_text=True)
    ticket = response.get_json()
    assert ticket["sha256"] == "sha256:" + hashlib.sha256(raw).hexdigest()
    return ticket


class Recorder:
    """Every request the host dispatches to the scripted model, kept verbatim."""

    def __init__(self, inner):
        self.inner, self.requests = inner, []

    def chat(self, messages, system="", tools=None, **kwargs):
        self.requests.append({"system": system, "tools": [tool["name"] for tool in tools or []],
                              "messages": deepcopy(messages)})
        return self.inner.chat(messages, system=system, tools=tools, **kwargs)

    def chat_once(self, messages, system="", response_format=None, **kwargs):
        self.requests.append({"system": system, "tools": [], "messages": deepcopy(messages)})
        return self.inner.chat_once(messages, system=system, response_format=response_format, **kwargs)

    def stream_chat_structured(self, *args, **kwargs):
        response = self.chat(*args, **kwargs)
        if response.text:
            yield StreamTextDelta(response.text)
        yield StreamComplete(response)

    @property
    def main_requests(self):
        return [row for row in self.requests if row["system"] != INSTRUCTIONS]


class ByTicketId:
    """Mixin: the scripted model names a ticket by the id the host catalogued."""

    @staticmethod
    def current_upload_source(view, ticket):
        return "upload:" + ticket["upload_id"]


def _refused(messages):
    """The owner already answered this call with a refusal payload."""
    import json as _json
    for message in reversed(list(messages or ())):
        if message.get('role') != 'tool':
            continue
        try:
            payload = _json.loads(message.get('content') or '')
        except (TypeError, ValueError):
            continue
        if isinstance(payload, dict) and (payload.get('error_type') or payload.get('code')):
            return True
    return False


class SingleCall:
    """One authored tool proposal, retried a few times, then the author stops.

    Retries matter: they prove a refusal is not a one-shot that a repeat slips
    past. What did not matter is running the same refused call to the generic
    310-round stop - that burned ~40s per witness and buried the first
    deviation under 300 identical refusals.
    """

    def __init__(self, name, arguments, *, attempts=3):
        self.proposal, self.requests = (name, arguments), []
        self.attempts = attempts
        self.refused = 0

    def chat(self, messages, system="", tools=None, **kwargs):
        self.requests.append(system)
        if _refused(messages):
            self.refused += 1
        if self.refused >= self.attempts:
            return Response(text="")
        return Response(tool_calls=[ToolCall("single", *self.proposal)])

    chat_once = chat

    def stream_chat_structured(self, *args, **kwargs):
        yield StreamComplete(self.chat(*args, **kwargs))


def _run(loop, text, turn_context=""):
    return list(loop.stream_turn(text, turn_context=turn_context))


def _assert_no_authorization_call(recorder, events):
    for row in recorder.requests:
        assert "submit_authorization" not in row["tools"], row["tools"]
        assert "<execution_permission>" not in row["system"]
    purposes = [event["purpose"] for event in events if event["type"] == "llm_call_start"]
    assert purposes and set(purposes) <= {"main", "publication_review", "context_compaction"}, purposes


def _catalogue(system):
    return {filename: {"upload_id": upload_id, "sha256": sha, "state": state}
            for filename, upload_id, sha, state in TICKET_LINE.findall(system)}


def _loop(recorder, session_id):
    from data_agent.agent.loop import AgentLoop

    return AgentLoop(client=recorder, session_id=session_id)


def test_first_round_loads_the_request_ticket_without_any_authorization_call(storage):
    from data_agent.web.app import create_app
    from tests.support.publication_runtime import _NativeProductModel, declare_review_original

    with create_app().test_client() as http:
        ticket = _upload(http, "sales.csv", SALES)
    model = _NativeProductModel("", "sales", "describe_dataset", {"name": "sales", "sum_columns": ["amount"]}, [],
        product_filters=[{"kind": "claim", "tool": "describe_dataset", "dataset": "sales", "statistic": "rows"},
                         {"kind": "claim", "tool": "describe_dataset", "dataset": "sales", "statistic": "sum", "metric": "amount"}])
    model.ticket = ticket
    recorder = Recorder(model)
    loop = _loop(recorder, "grant-first-round")
    original = "请先计算当前订单的记录数与 amount 总额。"
    declare_review_original(loop, original=original)
    turn_context = stage_bound_uploads(loop, bind_uploads_to_session(loop.session_id, [ticket]))

    events = _run(loop, original, turn_context)

    assert not [event for event in events if event["type"] in {"error", "suspended"}], events
    _assert_no_authorization_call(recorder, events)
    first = recorder.main_requests[0]
    assert {"load_data", "describe_dataset"} <= set(first["tools"]), first["tools"]
    assert "<source_grant>" in first["system"]
    assert _catalogue(first["system"]) == {"sales.csv": {
        "upload_id": ticket["upload_id"], "sha256": ticket["sha256"], "state": "not loaded"}}
    receipts = loop.context.analysis_state.tool_receipts
    assert [row["tool_name"] for row in receipts] == ["load_data", "describe_dataset"]
    assert receipts[0]["arguments"] == {"source": "upload:" + ticket["upload_id"], "name": "sales"}
    described = json.loads((storage.sessions_resolved / loop.session_id / receipts[1]["detail_ref"]["path"]).read_text("utf-8"))
    # Independent oracle: twelve rows of ten are written above.
    amount = next(row for row in described["field_statistics"] if row["name"] == "amount")
    assert described["shape"]["rows"] == 12 and amount["stats"]["sum"] == 120, described
    assert len(committed_answer_refs(loop.session_id)) == 1


def test_later_turn_sees_unloaded_historical_tickets_and_loads_one_without_uploading_again(storage):
    from data_agent.web.app import create_app
    from tests.support.publication_runtime import _NativeProductModel, declare_review_original

    with create_app().test_client() as http:
        first_ticket = _upload(http, "a.csv", _csv_bytes([("2026-09-01", 3), ("2026-09-02", 4)]))
        later_ticket = _upload(http, "b.csv", _csv_bytes([("2026-09-01", 5), ("2026-09-02", 6), ("2026-09-03", 7)]))
    loop = _loop(Recorder(None), "grant-historical-ticket")
    first = _NativeProductModel("", "a", "describe_dataset", {"name": "a", "sum_columns": ["amount"]}, [])
    first.ticket = first_ticket
    recorder = Recorder(first)
    loop.client = recorder
    original = "请计算 a 的记录数与 amount 总额。"
    declare_review_original(loop, original=original)
    events = _run(loop, original, stage_bound_uploads(loop, bind_uploads_to_session(loop.session_id, [first_ticket, later_ticket])))
    assert not [event for event in events if event["type"] in {"error", "suspended"}], events

    # A short continuation: no new attachment, only the session's own history.
    class Historical(ByTicketId, _NativeProductModel):
        pass

    later = Historical("", "b", "describe_dataset", {"name": "b", "sum_columns": ["amount"]}, [])
    later.ticket = later_ticket
    recorder = Recorder(later)
    loop.client = recorder
    declare_review_original(loop, original="好的，继续。")
    events = _run(loop, "好的，继续。")

    assert not [event for event in events if event["type"] in {"error", "suspended"}], events
    _assert_no_authorization_call(recorder, events)
    continuation = recorder.main_requests[0]
    assert {"load_data", "reload_data"} <= set(continuation["tools"]), continuation["tools"]
    session_data = continuation["system"].split("Datasets of this session (directly usable):\n", 1)[1].split("\nUpload tickets", 1)[0]
    assert sorted(session_data.split("\n")) == ["- a: 2 rows x 2 cols, columns: day, amount",
                                                "- a__raw: 2 rows x 2 cols, columns: day, amount"], session_data
    assert _catalogue(continuation["system"]) == {
        "a.csv": {"upload_id": first_ticket["upload_id"], "sha256": first_ticket["sha256"], "state": "loaded_as=a,a__raw"},
        "b.csv": {"upload_id": later_ticket["upload_id"], "sha256": later_ticket["sha256"], "state": "not loaded"}}
    loads = [row for row in loop.context.analysis_state.tool_receipts if row["tool_name"] == "load_data"]
    assert [row["arguments"] for row in loads] == [
        {"source": "upload:" + first_ticket["upload_id"], "name": "a"},
        {"source": "upload:" + later_ticket["upload_id"], "name": "b"}]
    assert sorted(loop.context.workspace.list_datasets()) == sorted(["a", "a__raw", "b", "b__raw"])
    assert len(committed_answer_refs(loop.session_id)) == 2


def test_model_chosen_alias_is_granted_even_when_it_differs_from_the_suggested_name(storage):
    from data_agent.web.app import create_app
    from tests.support.publication_runtime import _NativeProductModel, declare_review_original

    with create_app().test_client() as http:
        ticket = _upload(http, "M06-promo.csv", _csv_bytes([("2026-09-01", 110), ("2026-09-02", 14)]))
    model = _NativeProductModel("", "m06_promo", "describe_dataset", {"name": "m06_promo", "sum_columns": ["amount"]}, [])
    model.ticket = ticket
    recorder = Recorder(model)
    loop = _loop(recorder, "grant-alias")
    original = "请将 M06-promo.csv 加载为 m06_promo，并计算 amount 总额。"
    declare_review_original(loop, original=original)
    events = _run(loop, original, stage_bound_uploads(loop, bind_uploads_to_session(loop.session_id, [ticket])))

    assert not [event for event in events if event["type"] in {"error", "suspended"}], events
    assert "m06_promo" in loop.context.workspace.list_datasets()
    described = [row for row in loop.context.analysis_state.tool_receipts if row["tool_name"] == "describe_dataset"]
    assert len(described) == 1 and described[0]["arguments"]["name"] == "m06_promo"


def test_loading_tools_follow_actual_source_availability(storage):
    from data_agent.web.app import create_app
    from tests.support.publication_runtime import _NativeProductModel, declare_review_original

    with create_app().test_client() as http:
        ticket = _upload(http, "later.csv", OTHER)
    recorder = Recorder(_NativeProductModel("没有数据时只作回答。", None, None, None, []))
    loop = _loop(recorder, "grant-availability")
    declare_review_original(loop, original="什么是 p 值？")
    assert not [event for event in _run(loop, "什么是 p 值？") if event["type"] == "error"]
    assert "load_data" not in recorder.main_requests[0]["tools"]
    assert "load_data" not in recorder.main_requests[0]["system"].split("本次工具视图：", 1)[1].split("。", 1)[0]
    assert "<no_data_recovery>" not in recorder.main_requests[0]["system"]

    stage_bound_uploads(loop, bind_uploads_to_session(loop.session_id, [ticket]))
    describe = _NativeProductModel("", "later", "describe_dataset", {"name": "later", "sum_columns": ["amount"]}, [])
    describe.ticket = ticket
    recorder = Recorder(describe)
    loop.client = recorder
    declare_review_original(loop, original="请计算 later 的 amount 总额。")
    assert not [event for event in _run(loop, "请计算 later 的 amount 总额。") if event["type"] == "error"]
    assert {"load_data", "reload_data"} <= set(recorder.main_requests[0]["tools"])
    assert "<no_data_recovery>" not in recorder.main_requests[0]["system"]


def test_ticket_claimed_by_another_session_is_refused_before_its_bytes_are_read(storage):
    from data_agent.web.app import create_app

    with create_app().test_client() as http:
        foreign = _upload(http, "foreign.csv", SALES)
        own = _upload(http, "own.csv", OTHER)
    owner = _loop(SingleCall("load_data", {}), "grant-owner")
    bind_uploads_to_session(owner.session_id, [foreign])
    outsider = _loop(SingleCall("load_data", {"source": "upload:" + foreign["upload_id"], "name": "stolen"}), "grant-outsider")
    bind_uploads_to_session(outsider.session_id, [own])
    # The foreign ticket has no storage location in this session at all.
    assert not (storage.sessions_resolved / outsider.session_id / "uploads" / foreign["upload_id"]).exists()
    events = _run(outsider, "请读取 foreign.csv 并计算总额。")

    message = next(m for m in outsider.messages if m.get("role") == "tool")
    assert "upload_object_ticket" in message["content"] and "附件登记原件不可核" in message["content"], message["content"]
    assert "stolen" not in outsider.context.workspace._publication_source_identities()
    # A repeat does not slip past the owner: every attempt was refused, and the
    # refused call never produced a receipt or a dataset.
    assert outsider.context.analysis_state.tool_receipts == []
    assert set(outsider.context.workspace.list_datasets()) == set()
    refusal = next(m for m in outsider.messages if m.get("role") == "tool")
    assert "upload_object_ticket" in refusal["content"]


def test_ticket_whose_bytes_changed_after_upload_is_refused_before_parsing(storage):
    from data_agent.web.app import create_app

    with create_app().test_client() as http:
        ticket = _upload(http, "sales.csv", SALES)
    loop = _loop(SingleCall("load_data", {"source": "upload:" + ticket["upload_id"], "name": "sales"}), "grant-tampered")
    bind_uploads_to_session(loop.session_id, [ticket])
    stored = storage.sessions_resolved / loop.session_id / "uploads" / ticket["upload_id"] / "sales.csv"
    stored.write_bytes(SALES.replace(b",10\n", b",11\n", 1))

    _run(loop, "请读取 sales.csv 并计算总额。")

    message = next(m for m in loop.messages if m.get("role") == "tool")
    assert "upload_object_ticket" in message["content"] and "附件实际字节与原登记不一致" in message["content"], message["content"]
    assert not loop.context.workspace._publication_source_identities()
    assert not [row for row in loop.context.analysis_state.tool_receipts if row["tool_name"] == "load_data"]


def test_grant_is_rebound_only_when_the_granted_sources_change(storage):
    from data_agent.agent.context import use_agent_context

    loop = _loop(Recorder(None), "grant-rebind")
    with use_agent_context(loop.context):
        assert loop.context.refresh_workspace_scope().phase == "idle"
        loop._grant_session_sources()
        first = loop.context.workspace_scope
        assert first.phase == "execution" and first.allowed_datasets == frozenset()
        loop._grant_session_sources()
        assert loop.context.workspace_scope is first
        loop._grant_session_sources(write_targets=("new_table",))
        assert loop.context.workspace_scope is not first
        assert loop.context.workspace_scope.allowed_datasets == frozenset({"new_table"})


def test_session_ticket_original_is_readable_by_its_ticket_reference(storage):
    from data_agent.web.app import create_app
    from tests.support.publication_runtime import native_tool_receipt

    with create_app().test_client() as http:
        ticket = _upload(http, "sales.csv", SALES)
    loop = _loop(Recorder(None), "grant-ticket-read")
    bind_uploads_to_session(loop.session_id, [ticket])
    from data_agent.agent.context import use_agent_context

    with use_agent_context(loop.context):
        receipt_id, page = native_tool_receipt(loop, "registry", "read_file",
            {"path": "upload:" + ticket["upload_id"], "offset": 0, "max_chars": 2000})
    assert receipt_id, page
    assert page["content"] == SALES.decode("utf-8") and page["sha256"] == hashlib.sha256(SALES).hexdigest(), page


def test_load_data_refuses_an_ungranted_file_by_every_input_path(storage):
    """The exact review counterexample: read_file refused, load_data must too (Q20).

    Absolute path, workspace search path and a session output path are all just
    locations. None of them is a source; only a real owner is (a claimed ticket,
    this request's own named file, a recorded original, or a loaded source).
    """
    import sqlite3
    from data_agent.agent.context import use_agent_context
    from data_agent.web.app import create_app
    from tests.support.publication_runtime import native_tool_receipt

    with create_app().test_client() as http:
        ticket = _upload(http, "sales.csv", SALES)
    loop = _loop(Recorder(None), "grant-load-boundary")
    bind_uploads_to_session(loop.session_id, [ticket])
    loop._grant_session_sources()
    with use_agent_context(loop.context):
        project_file = storage.workspace_resolved / "not-granted.csv"
        project_file.parent.mkdir(parents=True, exist_ok=True)
        project_file.write_bytes(OTHER)
        planted = storage.sessions_resolved / loop.session_id / "output" / "planted.csv"
        planted.parent.mkdir(parents=True, exist_ok=True)
        planted.write_bytes(OTHER)
        database = storage.workspace_resolved / "ungranted.sqlite"
        with sqlite3.connect(database) as db:
            db.execute("create table t(amount integer)")
            db.execute("insert into t values (5)")

        references = {
            "absolute": str(project_file),
            "search": "not-granted.csv",
            "session_output": "output/planted.csv",
        }
        before = {r["id"] for r in loop.context.analysis_state.tool_receipts}
        for label, reference in references.items():
            receipt_id, refused = native_tool_receipt(loop, "registry", "load_data",
                {"source": reference, "name": "stolen_" + label})
            assert not receipt_id, (label, refused)
            assert refused["code"] == "file_not_granted", (label, refused)
            assert refused["phase"] == "admission" and refused["fault_scope"] == "call", (label, refused)
            assert "day,amount" not in json.dumps(refused), (label, refused)
            assert "stolen_" + label not in loop.context.workspace.list_datasets(), label
        _, refused_sql = native_tool_receipt(loop, "registry", "load_sql",
            {"connection_string": f"sqlite:///{database.as_posix()}",
             "query": "SELECT sum(amount) AS total FROM t", "name": "stolen_sql"})
        assert refused_sql["error_type"] == "sql_connection_not_granted", refused_sql
        assert "stolen_sql" not in loop.context.workspace.list_datasets()
        # No receipt, namespace object or persisted dataset came from any refusal.
        assert {r["id"] for r in loop.context.analysis_state.tool_receipts} == before
        assert sorted(loop.context.workspace.list_datasets()) == sorted([])


def test_named_local_source_and_session_history_stay_loadable(storage):
    """The same owner keeps the legitimate chains: a named file, ticket, and its history."""
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.request_context import ensure_request_root, stage_local_sources
    from data_agent.web.app import create_app
    from tests.support.publication_runtime import kernel_request_frame, native_tool_receipt

    with create_app().test_client() as http:
        ticket = _upload(http, "sales.csv", SALES)
    loop = _loop(Recorder(None), "grant-named-local")
    bind_uploads_to_session(loop.session_id, [ticket])
    named = storage.workspace_resolved / "named.csv"
    named.parent.mkdir(parents=True, exist_ok=True)
    named.write_bytes(OTHER)
    with use_agent_context(loop.context):
        # 1) A host-named local file loads, and its session history keeps it loadable.
        stage_local_sources(loop, [str(named)])
        kernel_request_frame(loop, ["load_data"])
        receipt_id, loaded = native_tool_receipt(loop, "registry", "load_data",
            {"source": str(named), "name": "named"})
        assert receipt_id and loaded["status"] == "loaded", loaded
        receipt_id, again = native_tool_receipt(loop, "registry", "load_data",
            {"source": "named.csv", "name": "named_copy"})
        assert receipt_id and again["status"] == "loaded", again
        # 2) A claimed ticket still loads, and a derived dataset stays readable.
        receipt_id, ticketed = native_tool_receipt(loop, "registry", "load_data",
            {"source": "upload:" + ticket["upload_id"], "name": "sales"})
        assert receipt_id and ticketed["status"] == "loaded", ticketed
        # 3) A different, unnamed workspace file is still refused in the same session.
        other = storage.workspace_resolved / "later-unseen.csv"
        other.write_bytes(OTHER)
        _, refused = native_tool_receipt(loop, "registry", "load_data",
            {"source": str(other), "name": "unseen"})
        assert refused["code"] == "file_not_granted", refused


def test_raw_file_read_needs_an_owned_ticket_or_a_recorded_tool_original(storage):
    """Location inside the workspace never grants a raw read (P1-11/12, P5-07)."""
    from data_agent.agent.context import use_agent_context
    from data_agent.config import get_config
    from data_agent.web.app import create_app
    from tests.support.publication_runtime import native_tool_receipt

    with create_app().test_client() as http:
        ticket = _upload(http, "sales.csv", SALES)
    loop = _loop(Recorder(None), "grant-owned-read")
    bind_uploads_to_session(loop.session_id, [ticket])
    loop._grant_session_sources()
    with use_agent_context(loop.context):
        # A file that only exists in the workspace was never granted to this session.
        project_file = storage.workspace_resolved / "unselected.csv"
        project_file.parent.mkdir(parents=True, exist_ok=True)
        project_file.write_bytes(OTHER)
        planted = storage.sessions_resolved / loop.session_id / "output" / "planted.csv"
        planted.parent.mkdir(parents=True, exist_ok=True)
        planted.write_bytes(OTHER)
        for reference in (str(project_file), "unselected.csv", f"sessions/{loop.session_id}/output/planted.csv", "output/planted.csv"):
            receipt_id, refused = native_tool_receipt(loop, "registry", "read_file", {"path": reference})
            assert not receipt_id and refused["code"] == "file_not_granted", (reference, refused)
            assert refused["fault_scope"] == "call" and refused["recoverability"] == "correct_proposal", refused
            assert "day,amount" not in json.dumps(refused)
        assert not [row for row in loop.context.analysis_state.tool_receipts if row["tool_name"] == "read_file"]

        # The claimed ticket itself stays readable in this session by its ticket reference.
        receipt_id, page = native_tool_receipt(loop, "registry", "read_file",
            {"path": "upload:" + ticket["upload_id"], "max_chars": 2000})
        assert receipt_id and page["content"] == SALES.decode("utf-8"), page
        stored = storage.sessions_resolved / loop.session_id / "uploads" / ticket["upload_id"] / "sales.csv"
        stored.write_bytes(SALES.replace(b",10\n", b",11\n", 1))
        receipt_id, changed = native_tool_receipt(loop, "registry", "read_file",
            {"path": "upload:" + ticket["upload_id"], "max_chars": 2000})
        # A changed ticket is reported by the ticket owner, with the same code as loading it.
        assert not receipt_id and changed["code"] == "upload_object_ticket" and "2026-09" not in json.dumps(changed), changed
        stored.write_bytes(SALES)

        # A real tool original is readable once this session's receipt recorded it.
        from tests.support.publication_runtime import kernel_request_frame
        kernel_request_frame(loop, ["load_data", "describe_dataset"])
        loaded_id, loaded = native_tool_receipt(loop, "registry", "load_data", {"source": "upload:" + ticket["upload_id"], "name": "sales"})
        assert loaded_id and "error" not in loaded, loaded
        described_id, described = native_tool_receipt(loop, "registry", "describe_dataset", {"name": "sales", "record_count": True})
        assert described_id and "error" not in described, described
        original = next(row for row in loop.context.analysis_state.tool_receipts if row["id"] == described_id)["detail_ref"]
        receipt_id, page = native_tool_receipt(loop, "registry", "read_file", {"path": original["path"], "max_chars": 2000})
        assert receipt_id and page["sha256"] == original["sha256"].removeprefix("sha256:"), (original, page)

    # Without an active session there is no grant: the registry refuses a call that has no turn owner.
    from data_agent.tools.registry import registry
    with pytest.raises(ContractError, match="当前主响应归属"):
        registry.execute("read_file", {"path": str(project_file)})


def test_file_backed_sql_reads_only_a_database_this_session_may_read(storage):
    """A connection string is a data source read with the same owner as load_data (P1-11/12, P2-11)."""
    import sqlite3
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.request_context import stage_local_sources
    from data_agent.web.app import create_app
    from tests.support.publication_runtime import kernel_request_frame, native_tool_receipt

    database = storage.workspace_resolved / "sales.sqlite"
    database.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database) as db:
        db.execute("create table sales(day text, amount integer)")
        db.executemany("insert into sales values (?, ?)", [("2026-09-01", 10), ("2026-09-02", 11)])
    raw = database.read_bytes()
    loop = _loop(Recorder(None), "grant-sql")
    loop._grant_session_sources()
    with use_agent_context(loop.context):
        # Existence in the workspace is not a grant: the host must name the
        # database for this request (`/data`-style local source) before it reads.
        _, ungranted = native_tool_receipt(loop, "registry", "load_sql",
            {"connection_string": f"sqlite:///{database.as_posix()}", "query": "SELECT sum(amount) AS total FROM sales", "name": "ungranted"})
        assert ungranted["error_type"] == "sql_connection_not_granted", ungranted
        assert "ungranted" not in loop.context.workspace.list_datasets()

        # A new request names the database as its local source before its root
        # is created; the grant belongs to that request, not to the path.
        from uuid import uuid4
        loop.messages.append({'role': 'user', 'request_id': 'msg_' + uuid4().hex,
                              'content': '用本请求给出的 SQLite 数据库核对 sales 合计。'})
        stage_local_sources(loop, [str(database)])
        kernel_request_frame(loop, ["load_sql"])
        _, memory = native_tool_receipt(loop, "registry", "load_sql",
            {"connection_string": "sqlite://", "query": "SELECT 7 AS amount", "name": "memory"})
        assert "error" not in memory, memory
        _, granted = native_tool_receipt(loop, "registry", "load_sql",
            {"connection_string": f"sqlite:///{database.as_posix()}", "query": "SELECT sum(amount) AS total FROM sales", "name": "workspace_db"})
        assert "error" not in granted, granted
        assert loop.context.workspace.list_datasets()["workspace_db"]["rows"] == 1

        foreign = storage.sessions_resolved / "another-session" / "output" / "secret.sqlite"
        foreign.parent.mkdir(parents=True, exist_ok=True)
        foreign.write_bytes(raw)
        _, refused = native_tool_receipt(loop, "registry", "load_sql",
            {"connection_string": f"sqlite:///{foreign.as_posix()}", "query": "SELECT sum(amount) AS total FROM sales", "name": "stolen"})
        assert refused["error_type"] == "sql_connection_not_granted" and "stolen" not in loop.context.workspace.list_datasets(), refused

        missing = storage.workspace_resolved / "created-by-connect.sqlite"
        _, refused = native_tool_receipt(loop, "registry", "load_sql",
            {"connection_string": f"sqlite:///{missing.as_posix()}", "query": "SELECT 1", "name": "new_file"})
        assert refused["error_type"] == "sql_connection_not_granted" and not missing.exists(), refused
