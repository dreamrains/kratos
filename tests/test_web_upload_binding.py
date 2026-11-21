"""Regression coverage for deterministic Web upload-to-session binding."""

from __future__ import annotations

from data_agent.agent.confirmation import runtime as confirmation_runtime
from data_agent.agent.publication import runtime as _publication_owner

import io
from pathlib import Path

import pytest


@pytest.fixture
def isolated_storage(tmp_path, monkeypatch):
    from data_agent.config import get_config

    cfg = get_config()
    monkeypatch.setattr(cfg, "workspace_dir", tmp_path / "workspace")
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    return cfg


def _upload(
    client,
    filename: str = "retention.csv",
    content: bytes = b"day,retention\n1,0.4\n7,0.2\n",
) -> dict:
    response = client.post(
        "/api/upload",
        data={"file": (io.BytesIO(content), filename)},
        content_type="multipart/form-data",
    )
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()


def test_upload_returns_an_opaque_ticket_without_publishing_a_shared_inbox_file(
    isolated_storage,
):
    from data_agent.web.app import create_app

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        payload = _upload(client)

    assert payload["filename"] == "retention.csv"
    assert len(payload["upload_id"]) == 32
    assert "path" not in payload
    assert not (isolated_storage.inbox_dir / "retention.csv").exists()
    ticket_dir = isolated_storage.sessions_resolved / ".pending_uploads" / payload["upload_id"]
    assert (ticket_dir / "upload.json").is_file()
    assert (ticket_dir / "retention.csv").is_file()


def test_pending_upload_can_be_cancelled_without_deleting_claimed_data(isolated_storage):
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        pending = _upload(client, content=b"x\n1\n")
        cancelled = client.delete(f"/api/upload/{pending['upload_id']}")
        assert cancelled.status_code == 200
        assert not (
            isolated_storage.sessions_resolved
            / ".pending_uploads"
            / pending["upload_id"]
        ).exists()

        claimed = _upload(client, content=b"x\n2\n")
        bound = bind_uploads_to_session(
            "session-one",
            [{"upload_id": claimed["upload_id"], "filename": claimed["filename"]}],
        )[0]
        repeated = client.delete(f"/api/upload/{claimed['upload_id']}")

    assert repeated.status_code == 200
    assert bound.path.is_file()


def test_chat_binds_and_loads_upload_before_the_model_turn(isolated_storage):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.session.workspace import workspace
    from data_agent.web.app import create_app

    loop = AgentLoop(client=object(), session_id="upload-session")
    observed: dict = {}

    def fake_stream(message: str, turn_context: str = ""):
        with use_agent_context(loop.context):
            observed["datasets"] = workspace.list_datasets()
        observed["message"] = message
        observed["turn_context"] = turn_context
        yield {"type": "text_delta", "text": "analysis started"}

    loop.stream_turn = fake_stream

    class Manager:
        @staticmethod
        def get_or_create(session_id=None, model_id=None):
            assert session_id == "upload-session"
            return loop

    app = create_app()
    app.config.update(TESTING=True, agent_manager=Manager())
    with app.test_client() as client:
        uploaded = _upload(client)
        response = client.post(
            "/api/chat",
            json={
                "session_id": "upload-session",
                "message": "请拟合留存率公式\n分析文件: retention.csv",
                "uploads": [
                    {"upload_id": uploaded["upload_id"], "filename": uploaded["filename"]}
                ],
            },
            buffered=True,
        )

    assert response.status_code == 200
    assert "analysis started" in response.get_data(as_text=True)
    assert "retention" in observed["datasets"]
    assert "retention__raw" in observed["datasets"]
    assert "retention.csv" in observed["turn_context"]
    assert 'server verified these attachment tickets' in observed['turn_context']
    assert 'upload_id='+uploaded['upload_id'] in observed['turn_context']
    assert 'load_source=upload:'+uploaded['upload_id'] in observed['turn_context']
    assert "Do not ask for file paths or reload into the same name." in observed["turn_context"]
    bound_file = (
        isolated_storage.sessions_resolved
        / "upload-session"
        / "uploads"
        / uploaded["upload_id"]
        / "retention.csv"
    )
    assert bound_file.is_file()
    assert not (
        isolated_storage.sessions_resolved
        / ".pending_uploads"
        / uploaded["upload_id"]
    ).exists()


def test_same_session_upload_retires_old_execution_scope_before_loading(isolated_storage, monkeypatch):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.session.task_manager import task_manager
    from data_agent.session.workspace import workspace
    from data_agent.web.app import create_app
    import pandas as pd

    monkeypatch.setattr(task_manager, "_dir", isolated_storage.workspace_resolved / "tasks")
    monkeypatch.setattr(task_manager, "_next_id_val", 0)
    loop = AgentLoop(client=object(), session_id="upload-replan")
    from data_agent.agent.analysis_state import load_analysis_state
    from tests.test_stage3c0b_workflow_projection import _validated_plan
    state=load_analysis_state(loop.session_id)
    original_projection=state.set_analysis_plan(_validated_plan());state.save()
    loop.context.analysis_state=state
    with use_agent_context(loop.context):
        workspace.add("old_data", pd.DataFrame({"x": [1]}))
    old_plan = task_manager.create_plan(session_id=loop.session_id, goal="Old data plan")
    old_task = task_manager.create(
        "Old execution step",
        session_id=loop.session_id,
        plan_id=old_plan["id"],
        status="in_progress",
        dataset_inputs=["old_data"],
    )
    loop.context.refresh_workspace_scope()
    observed = {}

    def fake_stream(message, turn_context=""):
        with use_agent_context(loop.context):
            observed["datasets"] = workspace.list_datasets()
        yield {"type": "text_delta", "text": "ready"}

    loop.stream_turn = fake_stream

    class Manager:
        @staticmethod
        def get_or_create(session_id=None, model_id=None):
            return loop

    app = create_app()
    app.config.update(TESTING=True, agent_manager=Manager())
    with app.test_client() as client:
        uploaded = _upload(client, filename="next.csv", content=b"x\n2\n")
        response = client.post(
            "/api/chat",
            json={"session_id": loop.session_id, "message": "continue", "uploads": [uploaded]},
            buffered=True,
        )

    assert response.status_code == 200
    assert {"next", "next__raw"} <= set(observed["datasets"])
    assert task_manager.get_active_plan_id(loop.session_id) == ""
    assert task_manager.get(old_task["id"])["status"] == "superseded"
    assert state.analysis_plan is None and state.analysis_spec is None
    assert state.regression_history[-1]["analysis_plan"]==original_projection
    assert task_manager.get_active_plan_id(loop.session_id)==""
    assert load_analysis_state(loop.session_id).regression_history[-1]["analysis_plan"]==original_projection


def test_failed_upload_ingestion_restores_plan_scope_and_removes_partial_datasets(
    isolated_storage,
    monkeypatch,
):
    import json
    import pandas as pd
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.session.task_manager import task_manager
    from data_agent.session.workspace import workspace
    from data_agent.tools import data_io
    from data_agent.web.app import create_app

    monkeypatch.setattr(task_manager, "_dir", isolated_storage.workspace_resolved / "tasks")
    monkeypatch.setattr(task_manager, "_next_id_val", 0)
    loop = AgentLoop(client=object(), session_id="upload-rollback")
    from data_agent.agent.analysis_state import load_analysis_state
    from tests.test_stage3c0b_workflow_projection import _validated_plan
    state=load_analysis_state(loop.session_id)
    original_projection=state.set_analysis_plan(_validated_plan());state.save()
    loop.context.analysis_state=state
    with use_agent_context(loop.context):
        workspace.add("old_data", pd.DataFrame({"x": [1]}))
    old_plan = task_manager.create_plan(session_id=loop.session_id, goal="Old data plan")
    old_task = task_manager.create(
        "Old execution step",
        session_id=loop.session_id,
        plan_id=old_plan["id"],
        plan_status="active",
        analysis_plan_id=old_plan["id"],
        step_id="step_old",
        combination_mode="independent",
        dataset_inputs=["old_data"],
    )
    task_manager.update(old_task["id"], status="in_progress")
    loop.context.refresh_workspace_scope()

    def fail_after_partial_load(_path, name):
        workspace.add(f"{name}__raw", pd.DataFrame({"x": [2]}))
        workspace.add(name, pd.DataFrame({"x": [2]}))
        return "Error: derived analysis copy failed"

    monkeypatch.setattr(data_io, "load_data", fail_after_partial_load)

    class Manager:
        @staticmethod
        def get_or_create(session_id=None, model_id=None):
            return loop

    app = create_app()
    app.config.update(TESTING=True, agent_manager=Manager())
    with app.test_client() as client:
        uploaded = _upload(client, filename="broken.csv", content=b"x\n2\n")
        response = client.post(
            "/api/chat",
            json={"session_id": loop.session_id, "message": "continue", "uploads": [uploaded]},
        )

    assert response.status_code == 422
    assert task_manager.get_active_plan_id(loop.session_id) == old_plan["id"]
    restored_task = task_manager.get(old_task["id"])
    assert restored_task["status"] == "in_progress"
    assert restored_task["plan_status"] == "active"
    assert loop.context.workspace_scope.plan_id == old_plan["id"]
    assert state.analysis_plan==original_projection and state.analysis_spec is None
    assert state.regression_history==[]
    assert load_analysis_state(loop.session_id).analysis_plan==original_projection
    with use_agent_context(loop.context):
        assert set(workspace.list_datasets()) == {"old_data"}
    record_path = (
        isolated_storage.sessions_resolved
        / loop.session_id
        / "uploads"
        / uploaded["upload_id"]
        / "upload.json"
    )
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["status"] == "failed"
    assert "derived analysis copy failed" in record["error"]


def test_metadata_publication_failure_restores_prior_workspace_metadata(
    isolated_storage,
    monkeypatch,
):
    import pandas as pd
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.session.task_manager import task_manager
    from data_agent.session.workspace import workspace
    from data_agent.web.app import create_app
    from data_agent.session import uploads as uploads_module

    monkeypatch.setattr(task_manager, "_dir", isolated_storage.workspace_resolved / "tasks")
    monkeypatch.setattr(task_manager, "_next_id_val", 0)
    loop = AgentLoop(client=object(), session_id="upload-metadata-rollback")
    with use_agent_context(loop.context):
        workspace.add("old_data", pd.DataFrame({"x": [1]}))
        workspace.save_meta(loop.session_id)
    meta_path = isolated_storage.sessions_resolved / loop.session_id / "workspace_meta.json"
    meta_before = meta_path.read_bytes()
    old_plan = task_manager.create_plan(session_id=loop.session_id, goal="Old plan")
    old_task = task_manager.create(
        "Old step", session_id=loop.session_id, plan_id=old_plan["id"],
    )
    loop.context.refresh_workspace_scope()

    monkeypatch.setattr(
        uploads_module,
        "_update_ingestion_record",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("metadata record write failed")),
    )

    class Manager:
        @staticmethod
        def get_or_create(session_id=None, model_id=None):
            return loop

    app = create_app()
    app.config.update(TESTING=True, agent_manager=Manager())
    with app.test_client() as client:
        uploaded = _upload(client, filename="next.csv", content=b"x\n2\n")
        response = client.post(
            "/api/chat",
            json={"session_id": loop.session_id, "message": "continue", "uploads": [uploaded]},
        )

    assert response.status_code == 422
    assert meta_path.read_bytes() == meta_before
    assert task_manager.get_active_plan_id(loop.session_id) == old_plan["id"]
    assert task_manager.get(old_task["id"])["status"] == "pending"
    with use_agent_context(loop.context):
        assert set(workspace.list_datasets()) == {"old_data"}


def test_claimed_upload_cannot_be_rebound_to_another_session(isolated_storage):
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        uploaded = _upload(client)

    refs = [{"upload_id": uploaded["upload_id"], "filename": uploaded["filename"]}]
    first = bind_uploads_to_session("session-one", refs)
    assert first[0].session_id == "session-one"
    assert bind_uploads_to_session("session-one", refs)[0].path == first[0].path
    with pytest.raises(ValueError, match="not available"):
        bind_uploads_to_session("session-two", refs)


def test_upload_context_does_not_promote_repeated_ids_or_reclassify_prices(isolated_storage):
    from data_agent.agent.loop import AgentLoop
    from data_agent.web.app import create_app

    loop = AgentLoop(client=object(), session_id="semantic-upload")
    observed = {}

    def fake_stream(message, turn_context=""):
        observed["context"] = turn_context
        yield {"type": "text_delta", "text": "ready"}

    loop.stream_turn = fake_stream

    class Manager:
        @staticmethod
        def get_or_create(session_id=None, model_id=None):
            return loop

    rows = ["user_id,支付时间,商品名称,售价"]
    for i in range(20):
        rows.append(f"{700000000000000000 + i % 2},2026-04-{i+7:02d},周卡,{[12,45][i%2]}")
    app = create_app()
    app.config.update(TESTING=True, agent_manager=Manager())
    with app.test_client() as client:
        uploaded = _upload(client, filename="orders.csv", content=("\n".join(rows)).encode("utf8"))
        response = client.post("/api/chat", json={"session_id":"semantic-upload", "message":"比较订单金额", "uploads":[uploaded]}, buffered=True)
    assert response.status_code == 200
    context = observed["context"]
    assert 'upload_id='+uploaded['upload_id'] in context and uploaded['sha256'] in context
    from data_agent.agent.context import use_agent_context
    with use_agent_context(loop.context):
        loaded=loop.context.workspace.get('orders').copy()
    assert loaded['user_id'].map(str).tolist()==[str(700000000000000000+i%2) for i in range(20)]
    assert loaded['售价'].tolist()==[12,45]*10
    assert "user_id 整体呈" not in context and "的 user_id" not in context
    assert "列 '售价'" not in context


def test_same_filename_uploads_are_isolated_by_ticket_and_session(isolated_storage):
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        first = _upload(client, content=b"x\n1\n")
        second = _upload(client, content=b"x\n2\n")

    assert first["upload_id"] != second["upload_id"]
    assert first["sha256"] != second["sha256"]
    first_bound = bind_uploads_to_session(
        "session-one",
        [{"upload_id": first["upload_id"], "filename": first["filename"]}],
    )[0]
    second_bound = bind_uploads_to_session(
        "session-two",
        [{"upload_id": second["upload_id"], "filename": second["filename"]}],
    )[0]
    assert first_bound.path != second_bound.path
    assert first_bound.path.read_bytes() == b"x\n1\n"
    assert second_bound.path.read_bytes() == b"x\n2\n"


def test_ticket_binding_rejects_bytes_changed_after_upload(isolated_storage):
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        uploaded = _upload(client)

    staged = (
        isolated_storage.sessions_resolved
        / ".pending_uploads"
        / uploaded["upload_id"]
        / uploaded["filename"]
    )
    staged.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="integrity verification"):
        bind_uploads_to_session(
            "session-one",
            [{"upload_id": uploaded["upload_id"], "filename": uploaded["filename"]}],
        )


def test_filename_recovery_treats_session_upload_name_as_a_literal(isolated_storage):
    from data_agent.agent.context import AgentContext, use_agent_context
    from data_agent.session.workspace import Workspace
    from data_agent.tools.data_io import _resolve_source

    uploaded = (
        isolated_storage.sessions_resolved
        / "session-one"
        / "uploads"
        / ("a" * 32)
        / "[retention].csv"
    )
    uploaded.parent.mkdir(parents=True, exist_ok=True)
    uploaded.write_text("day,retention\n1,0.4\n", encoding="utf-8")
    context = AgentContext(session_id="session-one", workspace=Workspace())

    with use_agent_context(context):
        resolved = _resolve_source("[retention].csv")

    assert resolved == uploaded


def test_chat_rejects_a_forged_ticket_without_starting_the_model_turn(isolated_storage):
    from data_agent.agent.loop import AgentLoop
    from data_agent.web.app import create_app

    loop = AgentLoop(client=object(), session_id="forged-session")
    started = False

    def fake_stream(message: str):
        nonlocal started
        started = True
        yield {"type": "text_delta", "text": "must not run"}

    loop.stream_turn = fake_stream

    class Manager:
        @staticmethod
        def get_or_create(session_id=None, model_id=None):
            return loop

    app = create_app()
    app.config.update(TESTING=True, agent_manager=Manager())
    with app.test_client() as client:
        response = client.post(
            "/api/chat",
            json={
                "session_id": "forged-session",
                "message": "analyze",
                "uploads": [{"upload_id": "0" * 32, "filename": "retention.csv"}],
            },
        )

    assert response.status_code == 422
    assert response.headers["X-Data-Agent-Session-Id"] == "forged-session"
    assert "not available" in response.get_json()["error"]
    assert started is False


def test_list_files_skips_a_transient_entry_instead_of_failing_the_whole_listing(
    isolated_storage,
    monkeypatch,
):
    from data_agent.tools.file_ops import list_files
    import json

    root = isolated_storage.workspace_resolved
    stable = root / "inbox" / "stable.csv"
    transient = root / "knowledge" / "knowledge.sqlite3-shm"
    stable.parent.mkdir(parents=True, exist_ok=True)
    transient.parent.mkdir(parents=True, exist_ok=True)
    stable.write_text("a\n1\n", encoding="utf-8")
    transient.write_bytes(b"temporary")

    original_stat = Path.stat

    def flaky_stat(path, *args, **kwargs):
        if path == transient:
            raise FileNotFoundError(2, "transient file disappeared", str(path))
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", flaky_stat)
    result = list_files("**/*")

    assert "inbox\\stable.csv" in result or "inbox/stable.csv" in result
    catalogue = json.loads(result)
    assert catalogue["skipped_entries"] == 1 and catalogue["status"] == "partial"
    assert any(entry["path"] == "inbox/stable.csv" for entry in catalogue["entries"])
    assert "Error" not in result


def test_frontend_sends_structured_uploads_and_blocks_send_while_uploading():
    js = Path("src/data_agent/web/static/js/app.js").read_text(encoding="utf-8")
    html = Path("src/data_agent/web/templates/index.html").read_text(encoding="utf-8")

    assert "body.uploads" in js
    assert "upload_id" in js
    assert "this.isUploading" in js[js.index("async sendMessage"):js.index("async uploadFile")]
    assert "removeUploadedFile(fi)" in html
    remove_upload = js[js.index("async removeUploadedFile"):]
    assert "method: 'DELETE'" in remove_upload
    assert "if (!response.ok)" in remove_upload
    assert "this.uploadedFiles = this.uploadedFiles.filter" in remove_upload
    assert ':disabled="sessionReadOnly || isUploading || (!inputText.trim() && !uploadedFiles.length)"' in html


def test_first_party_web_assets_are_content_versioned(isolated_storage):
    from data_agent.web.app import create_app

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        html = client.get("/").get_data(as_text=True)

    assert "/static/js/app.js?v=" in html
    assert "/static/css/app.css?v=" in html


def _upload_native_request(loop, user, *, proposed=(), permissions=("tool_search", "load_data", "reload_data", "start_analysis", "replace_current_analysis_source", "ask_user_question")):
    """Use original preparation/C14 and public views for input-owner checks."""
    from data_agent.tools import discover_tools
    discover_tools()
    from tests.support.publication_runtime import prepare_original_request, kernel_request_frame
    from tests.support.execution_authorization import authorize_existing_request
    prepare_original_request(loop,user)
    if proposed:
        authorize_existing_request(loop,permitted=permissions,proposed=proposed)
    kernel_request_frame(loop,permissions)
    _publication_owner.publication_prompt(loop)
    return kernel_request_frame(loop,permissions)


def _upload_native_input(loop, ticket, target, *, replace=False, user=None, select=False):
    from tests.support.publication_runtime import native_tool_receipt
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.session.uploads import build_upload_object_binding_candidate
    from tests.test_upload_object_binding import select_binding
    action="reload_data" if replace else "load_data"
    user=user or ("用本次附件替换 business 原对象。" if replace else "加载为 "+target)
    from data_agent.llm.client import ToolCall
    frame=_upload_native_request(loop,user,proposed=[ToolCall('actual-upload-input',action,{
        'source':'upload:'+ticket['upload_id'],'name':target})])
    if select:
        view=json.loads(frame.view_json)
        candidate=build_upload_object_binding_candidate(loop,frame,{
            "source_ref":view["request_source"]["message_ref"],
            "relations":[{"upload_id":ticket["upload_id"],"relation":"replace",
                          "candidates":view["current_uploads"]["prior_objects"]}]},turn_id="actual_upload_selection")
        select_binding(loop,candidate,[target])
    rid,result=native_tool_receipt(loop,"automatic",action,{"source":"upload:"+ticket["upload_id"],"name":target})
    assert rid and result["status"]=="loaded",result
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
    assert effect["object"]["name"]==target and effect["object"]["identity"]==result["data_identity"]
    assert receipt["operation_binding"]["input_file"]["sha256"]==ticket["sha256"]
    return result,receipt


@pytest.mark.parametrize("relation",["new","replace"])
def test_structured_upload_mapping_uses_exact_user_alias_and_retains_old_version(isolated_storage,monkeypatch,relation):
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session, ingest_bound_uploads
    from data_agent.session.task_manager import task_manager
    from data_agent.session.workspace import workspace
    monkeypatch.setattr(task_manager,"_dir",isolated_storage.workspace_resolved/"tasks")
    loop=AgentLoop(client=object(),session_id="object_binding")
    with use_agent_context(loop.context),create_app().test_client() as client:
        if relation=="replace":
            old=_upload(client,"original.csv",b"amount\n10\n")
            bound=bind_uploads_to_session(loop.session_id,[old]);ingest_bound_uploads(loop,bound)
            _upload_native_input(loop,old,"business")
            old_identity=workspace.get_data_identity("business")
        ticket=_upload(client,"not-a-version-heuristic.csv",b"amount\n20\n")
        bound=bind_uploads_to_session(loop.session_id,[ticket]);ingest_bound_uploads(loop,bound)
        before_ticket=bound[0].record_path.read_bytes()
        result,receipt=_upload_native_input(loop,ticket,"business",replace=relation=="replace",
            user="这是同一业务对象新版" if relation=="replace" else "请加载为 business",select=relation=="replace")
        assert workspace.get_data_identity("business")==result["data_identity"]
        assert workspace.get("business")["amount"].tolist()==[20]
        if relation=="replace":
            archived=[n for n,info in workspace.list_datasets().items() if info.get("metadata",{}).get("archived_from")=="business"]
            assert len(archived)==1 and workspace.get_data_identity(archived[0])==old_identity
            assert workspace.get(archived[0])["amount"].tolist()==[10]
            assert receipt["operation_binding"]["target_before"]==old_identity
        assert bound[0].record_path.read_bytes()==before_ticket
        record=json.loads(before_ticket)
        assert record["dataset_name"]==loop._current_uploads["uploads"][0]["dataset"]
        assert record["sha256"]==ticket["sha256"]
        assert receipt["arguments"]["name"]=="business"


@pytest.mark.parametrize("fault",["foreign_ticket","ambiguous_replace","invented_alias","invalid_path","repeat_ticket","changed_bytes"])
def test_upload_mapping_failure_cannot_replace_data_or_ticket(isolated_storage,monkeypatch,fault):
    from copy import deepcopy
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session,ingest_bound_uploads,build_upload_object_binding_candidate
    from data_agent.session.task_manager import task_manager
    from data_agent.session.workspace import workspace
    from data_agent.tools.data_io import load_data
    from tests.support.publication_runtime import native_tool_receipt
    monkeypatch.setattr(task_manager,"_dir",isolated_storage.workspace_resolved/"tasks")
    loop=AgentLoop(client=object(),session_id="reject_object_binding")
    with use_agent_context(loop.context):
        for name,value in [("business",10),("other",30)]:
            path=isolated_storage.workspace_resolved/(name+".csv");path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text("amount\n"+str(value)+"\n",encoding="utf-8")
            assert json.loads(load_data(str(path),name))["status"]=="loaded"
        with create_app().test_client() as client:
            ticket=_upload(client,"source.csv",b"amount\n20\n")
            bound=bind_uploads_to_session(loop.session_id,[ticket]);ingest_bound_uploads(loop,bound)
        frame=_upload_native_request(loop,"新附件对应的旧对象尚未明确，请先选择。")
        view=json.loads(frame.view_json)
        row={"upload_id":ticket["upload_id"],"relation":"replace","candidates":view["current_uploads"]["prior_objects"]}
        proposal={"source_ref":view["request_source"]["message_ref"],"relations":[row]}
        if fault=="foreign_ticket":row["upload_id"]="0"*32
        if fault=="invented_alias":row["candidates"]=["not_user_named"]
        if fault=="repeat_ticket":proposal["relations"].append(deepcopy(row))
        if fault=="changed_bytes":bound[0].path.write_bytes(b"amount\n999\n")
        record=bound[0].record_path.read_bytes()
        identities={n:workspace.get_data_identity(n) for n in workspace.list_datasets()}
        if fault=="invalid_path":
            # The original real producer owns dataset path validity. No old
            # semantic-binding callback is recreated to reject this for it.
            result=json.loads(load_data("upload:"+ticket["upload_id"],"../business"))
            assert result["error_type"]=="data_load_error" and "invalid dataset alias" in result["error"]
        elif fault=="ambiguous_replace":
            candidate=build_upload_object_binding_candidate(loop,frame,proposal,turn_id="unanswered_card")
            confirmation_runtime.confirmation_service(loop).request(candidate)
            from data_agent.agent.publication.turns import bind_turn_owner
            from data_agent.tools.data_io import reload_data
            with bind_turn_owner(loop,frame):
                result=json.loads(reload_data("upload:"+ticket["upload_id"],"business"))
            assert result.get("code")=="upload_object_selection",result
        else:
            expected="upload_object_shape" if fault=="repeat_ticket" else "upload_object_ticket" if fault=="changed_bytes" else "upload_object_candidates"
            with pytest.raises(ContractError) as failure:
                build_upload_object_binding_candidate(loop,frame,proposal,turn_id="bad_original_proposal")
            assert failure.value.code==expected
        assert identities=={n:workspace.get_data_identity(n) for n in workspace.list_datasets()}
        assert record==bound[0].record_path.read_bytes()


@pytest.mark.parametrize("fault",["ticket","workspace_meta","analysis_state"])
def test_object_mapping_persistence_failure_restores_exact_namespace_metadata_and_tickets(isolated_storage,monkeypatch,fault):
    import pandas as pd
    from copy import deepcopy
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.turns import admit_native_call,bind_turn_owner
    from data_agent.web.app import create_app
    from data_agent.session import uploads as adapter
    from data_agent.session.task_manager import task_manager
    from data_agent.session.history import _session_dir
    from data_agent.session.workspace import workspace,Workspace
    from data_agent.tools.registry import registry
    from data_agent.llm.client import ToolCall
    monkeypatch.setattr(task_manager,"_dir",isolated_storage.workspace_resolved/"tasks")
    loop=AgentLoop(client=object(),session_id="object_atomic_failure")
    with use_agent_context(loop.context):
        source=isolated_storage.workspace_resolved/"original.csv";source.parent.mkdir(parents=True,exist_ok=True)
        source.write_text("amount\n10\n",encoding="utf-8")
        from data_agent.tools.data_io import load_data
        assert json.loads(load_data(str(source),"business"))["status"]=="loaded"
        with create_app().test_client() as client:
            ticket=_upload(client,"replacement.csv",b"amount\n20\n")
            bound=adapter.bind_uploads_to_session(loop.session_id,[ticket]);adapter.ingest_bound_uploads(loop,bound)
        args={"source":"upload:"+ticket["upload_id"],"name":"business"}
        frame=_upload_native_request(loop,"用 replacement.csv 替换 business，保留其他对象与历史。",
            proposed=[ToolCall('actual-atomic-input','reload_data',args)])
        # Freeze at the real last input write boundary after its typed native
        # admission. Pending request obligations remain legitimate history.
        call=ToolCall("real_input_write_failure","reload_data",args)
        admit_native_call(loop,frame,call,registry.get("reload_data"),args)
        meta=_session_dir(loop.session_id)/"workspace_meta.json"
        before_meta=meta.read_bytes();before_ticket=bound[0].record_path.read_bytes()
        state_path=_session_dir(loop.session_id)/"analysis_state.json"
        before_state=state_path.read_bytes();before_contracts=deepcopy(loop.context.analysis_state.dataset_contracts)
        before=deepcopy(workspace.list_datasets());log=deepcopy(workspace.get_transform_log())
        fired=[];ticket_writes=[]
        def retired_ticket_writer(*args,**kwargs):
            ticket_writes.append(True)
            raise AssertionError("New C19 input must not rewrite its original ticket")
        monkeypatch.setattr(adapter,"_update_ingestion_record",retired_ticket_writer)
        if fault=="ticket":
            # The replaced ticket-rewrite site is retired. Challenge the real
            # replacement snapshot write, while proving zero ticket writes.
            original=Workspace.persist_dataset
            def failing(self,*args,**kwargs):
                result=original(self,*args,**kwargs)
                if args[1]=="business" and not fired:
                    fired.append("actual_input_snapshot")
                    raise OSError("after actual replacement snapshot write")
                return result
            monkeypatch.setattr(Workspace,"persist_dataset",failing)
        elif fault=="workspace_meta":
            original=Workspace.save_meta
            def failing(self,*args,**kwargs):
                result=original(self,*args,**kwargs)
                if not fired:
                    fired.append("actual_workspace_meta")
                    raise OSError("after actual metadata write")
                return result
            monkeypatch.setattr(Workspace,"save_meta",failing)
        else:
            original=loop.context.analysis_state.save
            def failing(*args,**kwargs):
                result=original(*args,**kwargs)
                if loop.context.analysis_state.dataset_contracts!=before_contracts and not fired:
                    fired.append("actual_analysis_state")
                    raise OSError("after actual analysis state write")
                return result
            monkeypatch.setattr(loop.context.analysis_state,"save",failing)
        with bind_turn_owner(loop,frame):
            result=registry.execute("reload_data",args)
        data=result.data or json.loads(result.summary)
        assert data["error_type"]=="data_load_error" and len(fired)==1,data
        assert not ticket_writes
        assert workspace.list_datasets()==before and workspace.get_transform_log()==log
        assert meta.read_bytes()==before_meta and bound[0].record_path.read_bytes()==before_ticket
        assert state_path.read_bytes()==before_state
        assert loop.context.analysis_state.dataset_contracts==before_contracts


@pytest.mark.parametrize("fault", [None, "foreign_span", "missing_span", "unmentioned_object"])
def test_recorded_m06_explicit_replacement_with_other_loaded_object(isolated_storage, monkeypatch, fault):
    from copy import deepcopy
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session,ingest_bound_uploads,build_upload_object_binding_candidate
    from data_agent.session.task_manager import task_manager
    from data_agent.session.workspace import workspace
    from tests.support.publication_runtime import native_tool_receipt
    material=json.loads(Path("tests/fixtures/p5-contract-reset-20261009.json").read_text(encoding="utf-8"))["m06_explicit_replacement"]
    monkeypatch.setattr(task_manager,"_dir",isolated_storage.workspace_resolved/"tasks")
    loop=AgentLoop(client=object(),session_id="recorded_m06_object")
    with use_agent_context(loop.context),create_app().test_client() as client:
        for name,content in [(material["other_object"],b"sales\n120\n"),(material["object"],b"incremental_revenue,coupon_cost,channel_cost\n110,14,10\n")]:
            initial=_upload(client,name+".csv",content)
            ingest_bound_uploads(loop,bind_uploads_to_session(loop.session_id,[initial]))
            # Filename-derived original aliases already are the exact targets.
        original_id=workspace.get_data_identity(material["object"])
        other_id=workspace.get_data_identity(material["other_object"])
        from data_agent.llm.client import ToolCall
        _upload_native_request(loop,"分析 "+material["object"]+" 的原业务，保留其他对象。",
            proposed=[ToolCall('actual-original-business','start_analysis',{'datasets':[material['object']]})])
        rid,result=native_tool_receipt(loop,"automatic","start_analysis",{"datasets":[material["object"]]})
        assert rid and result["status"]=="started",result
        ticket=_upload(client,material["filename"],material["csv"].encode("utf-8"))
        assert ticket["sha256"]==material["csv_sha256"]
        bound=bind_uploads_to_session(loop.session_id,[ticket]);ingest_bound_uploads(loop,bound)
        frame=_upload_native_request(loop,material["user_input"],proposed=[
            ToolCall('actual-m06-input','reload_data',{'source':'upload:'+ticket['upload_id'],'name':material['object']}),
            ToolCall('actual-m06-replace','replace_current_analysis_source',{'data':material['object'],'replacement':material['object']})])
        view=json.loads(frame.view_json)
        proposal={"source_ref":view["request_source"]["message_ref"],"relations":[{
            "upload_id":ticket["upload_id"],"relation":"replace","candidates":view["current_uploads"]["prior_objects"]}]}
        before_ticket=bound[0].record_path.read_bytes()
        if fault in {"foreign_span","missing_span"}:
            if fault=="foreign_span":proposal["source_ref"]="src_"+"0"*24
            else:proposal.pop("source_ref")
            with pytest.raises(ContractError) as failure:
                build_upload_object_binding_candidate(loop,frame,proposal,turn_id="malformed_original_reference")
            assert failure.value.code==("request_source_ref" if fault=="foreign_span" else "invalid_fields"),failure.value.code
        elif fault=="unmentioned_object":
            from data_agent.session.uploads import guard_upload_object_replacement
            from data_agent.agent.publication.contracts import digest
            args={'source':'upload:'+ticket['upload_id'],'name':material['other_object']}
            actual_input={'path':str(bound[0].path.resolve()),'source_id':digest(str(bound[0].path.resolve())),
                          'sha256':ticket['sha256'],'size':ticket['size']}
            with pytest.raises(ContractError) as direct_source:
                guard_upload_object_replacement(loop.context,tool_name='reload_data',
                    arguments=args,input_file=actual_input,frame=frame)
            assert direct_source.value.code=='upload_object_selection'
            _,result=native_tool_receipt(loop,"automatic","reload_data",{"source":"upload:"+ticket["upload_id"],"name":material["other_object"]})
            assert result.get('code') in {'upload_object_selection','execution_not_authorized'},result
        else:
            rid,result=native_tool_receipt(loop,"automatic","reload_data",{"source":"upload:"+ticket["upload_id"],"name":material["object"]})
            assert rid and result["status"]=="loaded",result
            replacement_id=workspace.get_data_identity(material["object"])
            assert replacement_id!=original_id
            assert workspace.get(material["object"])["incremental_revenue"].sum()==120
            archives=[n for n,info in workspace.list_datasets().items() if info.get("metadata",{}).get("archived_from")==material["object"]]
            assert len(archives)==1 and workspace.get_data_identity(archives[0])==original_id
            rid,changed=native_tool_receipt(loop,"automatic","replace_current_analysis_source",{"data":material["object"],"replacement":material["object"]})
            assert rid and changed["status"]=="source_replaced",changed
        assert workspace.get_data_identity(material["other_object"])==other_id
        assert bound[0].record_path.read_bytes()==before_ticket
        if fault:
            assert workspace.get_data_identity(material["object"])==original_id
        else:
            assert not [r for r in confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records.values()
                        if r.source=="host_upload_object_binding.v1"],"Explicit actual relation must not add a card"


def test_s1_upload_alias_contract_requires_exact_current_identity(isolated_storage,monkeypatch):
    import pandas as pd
    from copy import deepcopy
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.web.app import create_app
    from data_agent.session import uploads as adapter
    from data_agent.session.task_manager import task_manager
    from tests.test_trusted_publication_runtime import request
    monkeypatch.setattr(task_manager,"_dir",isolated_storage.workspace_resolved/"tasks")
    loop=AgentLoop(client=object(),session_id="s1_alias_contract")
    with use_agent_context(loop.context),create_app().test_client() as client:
        ticket=_upload(client,"original.csv",b"amount\n10\n20\n")
        adapter.ingest_bound_uploads(loop,adapter.bind_uploads_to_session(loop.session_id,[ticket]))
        _,receipt=_upload_native_input(loop,ticket,"business",user="加载为business")
        request(loop,"统计business记录数",{"kind":"measurement","scope":{"datasets":["business"],"quantity":"rows"}})
        plan=deepcopy(loop.context.analysis_state.analysis_plan)
        from data_agent.tools.analysis_flow import commit_analysis_plan
        valid=commit_analysis_plan(plan)
        assert "error" not in valid,valid
        assert receipt["data_identities"]["business"]==loop.context.workspace._publication_data_identity("business")
        assert loop.context.workspace.get("business")["amount"].tolist()==[10,20]
        loop.context.workspace.add("business",pd.DataFrame({"amount":[99]}))
        plan=deepcopy(loop.context.analysis_state.analysis_plan)
        plan["requirement_revision"]=loop.context.analysis_state.requirement_revision
        from data_agent.agent.publication.contracts import ContractError
        def plan_originals():
            own=isolated_storage.sessions_resolved/loop.session_id
            paths=list((own/"analysis_flow").glob("*.json"))
            paths.extend([own/"analysis_state.json",own/"artifacts.json"])
            paths.extend(task_manager.dir.glob("*.json"))
            return {str(path):path.read_bytes() for path in paths if path.is_file()}
        before_plan=deepcopy(loop.context.analysis_state.analysis_plan)
        before_originals=plan_originals()
        with pytest.raises(ContractError) as version_failure:commit_analysis_plan(plan)
        assert version_failure.value.code=="requirement_version"
        assert loop.context.analysis_state.analysis_plan==before_plan
        assert plan_originals()==before_originals
        assert loop.context.workspace.get("business")["amount"].tolist()==[99]

        # The retired alias bridge formerly made the stale alias disappear
        # from the contract index. A direct native contract retains its own
        # name, so source-version refusal above and missing-contract refusal
        # below are distinct original-owner witnesses.
        from tests.support.publication_runtime import prepare_original_request
        from tests.support.plan_inputs import declare_component_requirements, component_record
        uncontracted="actual_uncontracted"
        loop.context.workspace.add(uncontracted,pd.DataFrame({"amount":[99]}))
        identity=deepcopy(loop.context.workspace._publication_data_identity(uncontracted))
        assert identity and not any(r.get("dataset")==uncontracted for r in loop.context.analysis_state.dataset_contracts)
        contracts=deepcopy(loop.context.analysis_state.dataset_contracts)
        content="统计 actual_uncontracted 记录数；没有当前数据合同则拒绝提交计划。"
        root=prepare_original_request(loop,content)
        rid,=declare_component_requirements(loop,[component_record(loop,root['source_message_ref'],source_start=0,source_end=len(content),semantic_kind='result',business_scope={'datasets': [uncontracted], 'quantity': 'rows'},attributes={})])
        req=next(r for r in loop.context.analysis_state.answer_requirements if r["id"]==rid)
        assert req["source_data_identities"][uncontracted]==identity
        missing_plan={"contract_version":"stage3c0b.v2",
            "requirement_revision":loop.context.analysis_state.requirement_revision,
            "goal":content,"method_plan":[{"step_id":"actual_missing_contract",
                "goal":content,"dataset_inputs":[uncontracted],"combination_mode":"independent",
                "expected_output":"当前原对象的记录数","evidence_requirements":["原当前数据合同"],
                "method":"describe_dataset","method_parameters":{"name":uncontracted,"record_count":True},
                "required_deliveries":[{"requirement_id":rid,"kind":"measurement",
                    "label":"原对象当前记录数","scope":{"datasets":[uncontracted],"quantity":"rows"}}]}],
            "visualization_strategy":[]}
        before_plan=deepcopy(loop.context.analysis_state.analysis_plan)
        before_originals=plan_originals()
        with pytest.raises(ContractError) as missing_failure:commit_analysis_plan(missing_plan)
        assert missing_failure.value.code=="missing_dataset_contract"
        assert loop.context.analysis_state.analysis_plan==before_plan
        assert plan_originals()==before_originals
        assert loop.context.analysis_state.dataset_contracts==contracts
        assert loop.context.workspace._publication_data_identity(uncontracted)==identity


@pytest.mark.parametrize("fault",[None,"load_failure"])
def test_s2_new_upload_discovers_prior_objects_after_factual_task_finishes(isolated_storage,monkeypatch,fault):
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.web.app import create_app
    from data_agent.session import uploads as adapter
    from data_agent.session.task_manager import task_manager
    from data_agent.session.workspace import workspace
    from tests.support.workspace_scope import _stage3c0b_task
    monkeypatch.setattr(task_manager,"_dir",isolated_storage.workspace_resolved/"tasks")
    loop=AgentLoop(client=object(),session_id="s2_upload_after_compute")
    with use_agent_context(loop.context),create_app().test_client() as client:
        initial=_upload(client,"business.csv",b"date,amount\n2026-09-01,10\n2026-09-02,20\n2026-09-03,20\n")
        adapter.ingest_bound_uploads(loop,adapter.bind_uploads_to_session(loop.session_id,[initial]))
        original=workspace.get_data_identity("business");before=set(workspace.list_datasets())
        _stage3c0b_task(task_manager,session_id=loop.session_id,datasets=["business"],mode="synthesis")
        assert loop.context.refresh_workspace_scope().phase=="synthesis"
        assert workspace.list_datasets()=={} and workspace.get("business") is None
        ticket=_upload(client,"business-v2.csv",b"date,amount\n2026-09-01,99\n2026-09-02,99\n2026-09-03,99\n")
        if fault:monkeypatch.setattr("data_agent.tools.data_io.load_data",lambda *a,**kw:"Error: injected actual ingestion failure")
        bound=adapter.bind_uploads_to_session(loop.session_id,[ticket])
        if fault:
            with pytest.raises(adapter.UploadIngestionError):adapter.ingest_bound_uploads(loop,bound)
            assert workspace._publication_data_identity("business")==original
            assert all(workspace._publication_dataset_exists(n) for n in before)
            assert loop.context.refresh_workspace_scope().phase=="synthesis"
        else:
            adapter.ingest_bound_uploads(loop,bound)
            assert loop._current_uploads["prior_objects"]==["business"]
            _upload_native_input(loop,ticket,"business",replace=True,user="用 business-v2.csv 替换 business 原对象。")
            assert workspace.get_data_identity("business")!=original
            assert workspace.get("business")["amount"].tolist()==[99,99,99]
            from data_agent.agent.publication.source_archives import hydrate_refs
            state=loop.context.analysis_state
            assert state.active_scope["active_dataset"]=="business"
            source=next(r for r in reversed(state.dataset_contracts) if r.get("dataset")=="business")
            assert hydrate_refs([source])[0]["dataset"]=="business"
            route=next(r for r in reversed(state.route_proposals) if r.get("dataset")=="business")
            assert hydrate_refs([route])[0]["dataset"]=="business"


# S3 approved parameter contract and original atomic writer ownership.
import json, pandas as pd
from tests.test_trusted_publication_semantics import engine
from tests.test_trusted_publication_runtime import _NativeProductModel
import os
UPLOAD_ATOMIC_E=Path(os.environ.get('DATA_AGENT_S3_UPLOAD_ATOMIC_EVIDENCE','tmp/s3-upload-atomic-20261014-r2/evidence-promoted'));UPLOAD_ATOMIC_E.mkdir(exist_ok=True)
def _save_upload_atomic_probe(n,d):(UPLOAD_ATOMIC_E/n).write_text(json.dumps(d,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
def _upload_atomic_root_at(tmp_path,length):
 base=tmp_path/'sessions';n=length-len(str(base.resolve()))-1;assert n>0;root=base/('x'*n);root.mkdir(parents=True);assert len(str(root.resolve()))==length;return root
@pytest.mark.parametrize('length',[140,156])
@pytest.mark.parametrize('route',['direct','binding','normal'])
def test_existing_destination_does_not_need_longer_atomic_path_s3_upload_atomic(engine,tmp_path,monkeypatch,length,route):
 from data_agent.session import uploads
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 _,cfg=engine;root=_upload_atomic_root_at(tmp_path,length);monkeypatch.setattr(cfg,'sessions_dir',root);sid='long_bind_case';raw=b'amount\n10\n20\n30\n';record={'value':'preserve'}
 if route=='direct':
  parent=root/sid/'uploads'/('a'*32);parent.mkdir(parents=True);dest=parent/'upload.json';dest.write_text(json.dumps(record),encoding='utf-8');error=None
  try:uploads._write_json_atomic(dest,{'value':'new exact'})
  except OSError as exc:error={'type':type(exc).__name__,'message':str(exc)}
  actual=json.loads(dest.read_text(encoding='utf-8'));_save_upload_atomic_probe(route+str(length)+'.json',{'route':route,'root_length':length,'destination_length':len(str(dest.resolve())),'original_temp_length':len(str(dest.with_name('.upload.json.'+'b'*32+'.tmp').resolve())),'result':actual,'error':error,'provider_calls':0});assert error is None and actual=={'value':'new exact'};return
 content='加载上传数据并将其命名为experiment；报告当前真实记录数。';model=_NativeProductModel(content,'experiment','describe_dataset',{'name':'experiment'},[{'kind':'measurement','scope':{'datasets':['experiment'],'quantity':'rows'}}]);manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager
 with app.test_client() as h:
  response=h.post('/api/upload',data={'file':(io.BytesIO(raw),'experiment.csv')},content_type='multipart/form-data');ticket=response.get_json();assert response.status_code==200,ticket;model.ticket=ticket
  if route=='binding':
   error=None;bound=None
   try:bound=uploads.bind_uploads_to_session(sid,[ticket])
   except OSError as exc:error={'type':type(exc).__name__,'message':str(exc)}
   _save_upload_atomic_probe(route+str(length)+'.json',{'route':route,'root_length':length,'ticket':ticket,'error':error,'bound':[str(x.path) for x in bound] if bound else [],'provider_calls':0});assert error is None and len(bound)==1 and bound[0].path.read_bytes()==raw;return
  response=h.post('/api/chat',json={'session_id':sid,'message':content,'uploads':[ticket]});text=response.get_data(as_text=True);events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in text.split('\n\n') if b.startswith('event:')];refresh=h.get('/api/sessions/'+sid).get_json()
 saved=load_session(sid);a=read_answer(sid,saved['messages'][-1]['answer_ref']) if saved and saved['messages'][-1].get('answer_ref') else None;_save_upload_atomic_probe(route+str(length)+'.json',{'route':route,'root_length':length,'ticket':ticket,'raw_hex':raw.hex(),'response_status':response.status_code,'response_text':text,'events':events,'saved':saved,'answer':a,'refresh':refresh,'session_dir':str(root/sid),'provider_calls':0});assert response.status_code==200 and a and a['requirement_outcomes'][0]['status']=='answered';ids={t['ref'] for t in a['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'};assert any(c['id'] in ids and c['value']==3 and c['target'].get('statistic')=='rows' for c in a['source_snapshot']['claims'])

@pytest.mark.parametrize('phase',['temporary','replace'])
def test_upload_atomic_failure_keeps_old_snapshot_and_no_residue_s3_upload_atomic(engine,tmp_path,monkeypatch,phase):
 from data_agent.session import uploads
 dest=tmp_path/'upload.json';dest.write_bytes(b'{"old":true}');before=dest.read_bytes();original_write=Path.write_text;original_replace=Path.replace;fired=[]
 def write(p,*a,**kw):
  if p.parent==dest.parent and p!=dest and not fired and phase=='temporary':fired.append(phase);p.write_bytes(b'PARTIAL');raise OSError('INJECT_UPLOAD_ATOMIC')
  return original_write(p,*a,**kw)
 def replace(p,target):
  if Path(target)==dest and not fired and phase=='replace':fired.append(phase);raise OSError('INJECT_UPLOAD_ATOMIC')
  return original_replace(p,target)
 monkeypatch.setattr(Path,'write_text',write);monkeypatch.setattr(Path,'replace',replace)
 with pytest.raises(OSError,match='INJECT_UPLOAD_ATOMIC'):uploads._write_json_atomic(dest,{'new':True})
 residue=[p.name for p in dest.parent.glob('*.tmp')];_save_upload_atomic_probe('fault_'+phase+'.json',{'phase':phase,'fired':fired,'before_hex':before.hex(),'after_hex':dest.read_bytes().hex(),'residue':residue,'provider_calls':0});assert dest.read_bytes()==before and not residue
