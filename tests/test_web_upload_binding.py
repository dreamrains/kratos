"""Regression coverage for deterministic Web upload-to-session binding."""

from __future__ import annotations
from data_agent.llm.client import ToolCall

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


def test_chat_stages_exact_tickets_without_reading_before_the_model_turn(isolated_storage):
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
    assert observed['datasets'] == {}
    assert loop.context.workspace._publication_source_identities() == {}
    assert "retention.csv" in observed["turn_context"]
    assert 'Their contents have not been read or loaded.' in observed['turn_context']
    assert 'upload_id='+uploaded['upload_id'] in observed['turn_context']
    assert 'source=upload:'+uploaded['upload_id'] in observed['turn_context']
    assert 'suggested_name=retention' in observed['turn_context']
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
    assert loop.context.workspace._publication_source_identities() == {}
    _upload_native_input(loop, uploaded, 'orders', user='加载 orders.csv 为 orders，保留原始订单值。')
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


def test_list_files_skips_a_transient_entry_instead_of_failing_the_whole_listing(isolated_storage, monkeypatch):
    import hashlib
    from data_agent.agent.loop import AgentLoop
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    root=isolated_storage.workspace_resolved
    stable=root/"inbox"/"stable.csv"
    transient=root/"knowledge"/"knowledge.sqlite3-shm"
    stable.parent.mkdir(parents=True,exist_ok=True)
    transient.parent.mkdir(parents=True,exist_ok=True)
    stable.write_bytes(b"a\n1\n")
    transient.write_bytes(b"temporary")
    loop=AgentLoop(client=object(),session_id="transient_listing")
    native_operation_request(loop,"列出本轮明确选择的 stable.csv 与临时原件，不扫描其他路径。",["list_files"])
    author=authorize_existing_request(loop,proposed=[ToolCall('original_selected_listing','list_files',{'pattern':'**/*'})],permitted=["list_files"],files=[
        {"path":str(path),"sha256":"sha256:"+hashlib.sha256(path.read_bytes()).hexdigest()}
        for path in (stable,transient)])
    original_stat=Path.stat
    def flaky_stat(path,*args,**kwargs):
        if path==transient:raise FileNotFoundError(2,"transient file disappeared",str(path))
        return original_stat(path,*args,**kwargs)
    monkeypatch.setattr(Path,"stat",flaky_stat)
    receipt,catalogue=native_tool_receipt(loop,"registry","list_files",{"pattern":"**/*"})
    assert receipt and catalogue["skipped_entries"]==1 and catalogue["status"]=="partial",catalogue
    assert any(entry["canonical_path"]==str(stable.resolve()) for entry in catalogue["entries"])
    assert len(author.requests)==1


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
    authorize_existing_request(loop,permitted=permissions,proposed=proposed)
    kernel_request_frame(loop,permissions)
    _publication_owner.publication_prompt(loop)
    return kernel_request_frame(loop,permissions)


def _upload_native_input(loop,ticket,target,*,replace=False,user=None,select=False,expected_error=False):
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
    if expected_error:
        assert not rid and result.get("error"),result
        return result,None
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
    from data_agent.session.uploads import bind_uploads_to_session, stage_bound_uploads
    from data_agent.session.workspace import workspace
    loop=AgentLoop(client=object(),session_id="object_binding")
    with use_agent_context(loop.context),create_app().test_client() as client:
        if relation=="replace":
            old=_upload(client,"original.csv",b"amount\n10\n")
            bound=bind_uploads_to_session(loop.session_id,[old]);stage_bound_uploads(loop,bound)
            _upload_native_input(loop,old,"business")
            old_identity=workspace.get_data_identity("business")
        ticket=_upload(client,"not-a-version-heuristic.csv",b"amount\n20\n")
        bound=bind_uploads_to_session(loop.session_id,[ticket]);stage_bound_uploads(loop,bound)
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
        assert record["status"] == "claimed" and "dataset_name" not in record
        assert record["sha256"]==ticket["sha256"]
        assert receipt["arguments"]["name"]=="business"


@pytest.mark.parametrize("fault",["foreign_ticket","ambiguous_replace","invented_alias","invalid_path","repeat_ticket","changed_bytes"])
def test_upload_mapping_failure_cannot_replace_data_or_ticket(isolated_storage,monkeypatch,fault):
    from copy import deepcopy
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session,stage_bound_uploads,build_upload_object_binding_candidate
    from data_agent.session.workspace import workspace
    from tests.support.publication_inputs import load_original_input
    from tests.support.publication_runtime import native_tool_receipt
    loop=AgentLoop(client=object(),session_id="reject_object_binding")
    with use_agent_context(loop.context):
        for name,value in [("business",10),("other",30)]:
            path=isolated_storage.workspace_resolved/(name+".csv");path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text("amount\n"+str(value)+"\n",encoding="utf-8")
            receipt,loaded=load_original_input(loop,path,name)
            assert receipt and loaded["status"]=="loaded",loaded
        with create_app().test_client() as client:
            ticket=_upload(client,"source.csv",b"amount\n20\n")
            bound=bind_uploads_to_session(loop.session_id,[ticket]);stage_bound_uploads(loop,bound)
        frame=_upload_native_request(loop,"新附件对应的旧对象尚未明确，请先选择。")
        view=json.loads(frame.view_json)
        row={"upload_id":ticket["upload_id"],"relation":"replace","candidates":view["current_uploads"]["prior_objects"]}
        proposal={"source_ref":view["request_source"]["message_ref"],"relations":[row]}
        if fault=="foreign_ticket":row["upload_id"]="0"*32
        if fault=="invented_alias":row["candidates"]=["not_user_named"]
        if fault=="repeat_ticket":proposal["relations"].append(deepcopy(row))
        if fault=="changed_bytes":bound[0].path.write_bytes(b"amount\n999\n")
        record=bound[0].record_path.read_bytes()
        identities=deepcopy(loop.context.workspace._publication_source_identities())
        if fault=="invalid_path":
            # The original real producer owns dataset path validity. No old
            # semantic-binding callback is recreated to reject this for it.
            failed,result=native_tool_receipt(loop,"registry","load_data",{"source":"upload:"+ticket["upload_id"],"name":"../business"})
            assert not failed
            assert result["error_type"]=="data_load_error" and "invalid dataset alias" in result["error"]
        elif fault=="ambiguous_replace":
            candidate=build_upload_object_binding_candidate(loop,frame,proposal,turn_id="unanswered_card")
            confirmation_runtime.confirmation_service(loop).request(candidate)
            failed,result=native_tool_receipt(loop,"registry","reload_data",{"source":"upload:"+ticket["upload_id"],"name":"business"})
            assert not failed
            assert result.get("code")=="upload_object_selection",result
        else:
            expected="upload_object_shape" if fault=="repeat_ticket" else "upload_object_ticket" if fault=="changed_bytes" else "upload_object_candidates"
            with pytest.raises(ContractError) as failure:
                build_upload_object_binding_candidate(loop,frame,proposal,turn_id="bad_original_proposal")
            assert failure.value.code==expected
        assert identities==loop.context.workspace._publication_source_identities()
        assert record==bound[0].record_path.read_bytes()


@pytest.mark.parametrize("fault",["ticket","workspace_meta","analysis_state"])
def test_object_mapping_persistence_failure_restores_exact_namespace_metadata_and_tickets(isolated_storage,monkeypatch,fault):
    from copy import deepcopy
    from data_agent.agent.loop import AgentLoop
    from data_agent.web.app import create_app
    from data_agent.session import uploads as adapter
    from data_agent.session.workspace import Workspace
    from data_agent.tools import data_io
    from tests.support.publication_inputs import load_original_input, read_original_frame
    from tests.support.publication_runtime import native_tool_receipt
    from data_agent.llm.client import ToolCall

    loop=AgentLoop(client=object(),session_id="object_atomic_failure")
    source=isolated_storage.workspace_resolved/"original.csv"
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(b"amount\n10\n")
    receipt,loaded=load_original_input(loop,source,"business")
    assert receipt and loaded["status"]=="loaded",loaded
    with create_app().test_client() as client:
        ticket=_upload(client,"replacement.csv",b"amount\n20\n")
        bound=adapter.bind_uploads_to_session(loop.session_id,[ticket])
        adapter.stage_bound_uploads(loop,bound)
    args={"source":"upload:"+ticket["upload_id"],"name":"business"}
    _upload_native_request(loop,"用 replacement.csv 替换 business，保留其他对象与历史。",
        proposed=[ToolCall('actual-atomic-input','reload_data',args)])
    directory=isolated_storage.sessions_resolved/loop.session_id
    meta=directory/"workspace_meta.json"
    state_path=directory/"analysis_state.json"
    before_contracts=deepcopy(loop.context.analysis_state.dataset_contracts)
    before_identities=deepcopy(loop.context.workspace._publication_source_identities())
    originals={p:p.read_bytes() for p in (directory/"data").glob("*") if p.is_file()}
    snapshots={};fired=[];ticket_writes=[]
    def before_execute():
        # Only after real C14/admission/sealed dispatch, immediately before the producer.
        snapshots.update(meta=meta.read_bytes(),state=state_path.read_bytes(),ticket=bound[0].record_path.read_bytes())
    real_load=data_io._load_data
    def observe_producer(*args,**kwargs):
        result=real_load(*args,**kwargs)
        snapshots['state_after_producer']=state_path.read_bytes()
        return result
    monkeypatch.setattr(data_io,"_load_data",observe_producer)
    def retired_ticket_writer(*args,**kwargs):
        ticket_writes.append(True)
        raise AssertionError("New C19 input must not rewrite its original ticket")
    monkeypatch.setattr(adapter,"_write_json_atomic",retired_ticket_writer)
    if fault=="ticket":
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
    failed,data=native_tool_receipt(loop,"registry","reload_data",args,before_execute=before_execute)
    assert not failed and data["error_type"]=="data_load_error" and len(fired)==1,data
    # Producer rollback preserves the exact persisted state. The outer request
    # may separately record the real failed attempt; it cannot grant a result.
    assert snapshots and snapshots['state_after_producer']==snapshots['state']
    assert not ticket_writes and meta.read_bytes()==snapshots['meta']
    assert bound[0].record_path.read_bytes()==snapshots['ticket']
    assert loop.context.workspace._publication_source_identities()==before_identities
    assert loop.context.analysis_state.dataset_contracts==before_contracts
    assert {p:p.read_bytes() for p in (directory/"data").glob("*") if p.is_file()}==originals
    assert read_original_frame(loop,"business")["amount"].tolist()==[10]


@pytest.mark.parametrize("fault", [None, "foreign_span", "missing_span", "unmentioned_object"])
def test_recorded_m06_explicit_replacement_with_other_loaded_object(isolated_storage, monkeypatch, fault):
    from copy import deepcopy
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session,stage_bound_uploads,build_upload_object_binding_candidate
    from data_agent.session.workspace import workspace
    from tests.support.publication_runtime import native_tool_receipt
    material=json.loads(Path("tests/fixtures/p5-contract-reset-20261009.json").read_text(encoding="utf-8"))["m06_explicit_replacement"]
    loop=AgentLoop(client=object(),session_id="recorded_m06_object")
    with use_agent_context(loop.context),create_app().test_client() as client:
        for name,content in [(material["other_object"],b"sales\n120\n"),(material["object"],b"incremental_revenue,coupon_cost,channel_cost\n110,14,10\n")]:
            initial=_upload(client,name+".csv",content)
            stage_bound_uploads(loop,bind_uploads_to_session(loop.session_id,[initial]))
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
        bound=bind_uploads_to_session(loop.session_id,[ticket]);stage_bound_uploads(loop,bound)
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


def test_s1_upload_alias_contract_requires_actual_source_version_and_result_proof(isolated_storage,monkeypatch):
    import pandas as pd
    from copy import deepcopy
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.web.app import create_app
    from data_agent.session import uploads as adapter
    from tests.support.source_units import unit_request,external_source_write
    from tests.support.publication_runtime import native_tool_receipt
    from data_agent.agent.publication.products import collect_products
    loop=AgentLoop(client=object(),session_id='s1_alias_contract')
    with use_agent_context(loop.context),create_app().test_client() as client:
        ticket=_upload(client,'original.csv',b'amount\n10\n20\n')
        adapter.stage_bound_uploads(loop,adapter.bind_uploads_to_session(loop.session_id,[ticket]))
        _,receipt=_upload_native_input(loop,ticket,'business')
        original_identity=deepcopy(receipt['data_identities']['business'])
        unit_request(loop,'Count the current original business rows.')
        rid,count=native_tool_receipt(loop,'registry','describe_dataset',{'name':'business','record_count':True})
        assert rid and count['shape']['rows']==2 and loop.context.workspace.get('business')['amount'].tolist()==[10,20]
        state=loop.context.analysis_state;old_receipts=deepcopy(state.tool_receipts)
        external_source_write(loop,'business',pd.DataFrame({'amount':[99]}))
        denied,error=native_tool_receipt(loop,'registry','describe_dataset',{'name':'business','record_count':True})
        assert not denied and error.get('code') in {'stale_request_source','execution_not_authorized'},error
        assert state.tool_receipts==old_receipts and receipt['data_identities']['business']==original_identity
        assert any(g['receipt_id']==rid for g in collect_products(state,loop.session_id)[2])
        # A new persisted object is calculable with explicit C14 permission,
        # but lack of its real input proof cannot create a verified fact.
        external_source_write(loop,'actual_uncontracted',pd.DataFrame({'amount':[99]}))
        unit_request(loop,'Count actual_uncontracted; do not fabricate its missing original source proof.')
        contracts=deepcopy(state.dataset_contracts)
        rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'actual_uncontracted','record_count':True})
        assert rid and result['shape']['rows']==1,result
        claims,_,gaps,_,_=collect_products(state,loop.session_id)
        assert not any(c['basis_refs'][0]['receipt_id']==rid for c in claims)
        assert any(g['receipt_id']==rid and g['code']=='source_trust' for g in gaps),gaps
        assert state.dataset_contracts==contracts


@pytest.mark.parametrize("fault",[None,"load_failure"])
def test_s2_new_upload_discovers_prior_objects_after_actual_compute(isolated_storage,monkeypatch,fault):
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.web.app import create_app
    from data_agent.session import uploads as adapter
    from data_agent.session.workspace import workspace
    from tests.support.source_units import unit_request
    from tests.support.publication_runtime import native_tool_receipt
    loop=AgentLoop(client=object(),session_id='s2_upload_after_compute')
    with use_agent_context(loop.context),create_app().test_client() as client:
        initial=_upload(client,'business.csv',b'date,amount\n2026-09-01,10\n2026-09-02,20\n2026-09-03,20\n')
        adapter.stage_bound_uploads(loop,adapter.bind_uploads_to_session(loop.session_id,[initial]))
        _upload_native_input(loop,initial,'business')
        unit_request(loop,'Count the current business rows.')
        rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'business','record_count':True})
        assert rid and result['shape']['rows']==3
        original=workspace._publication_data_identity('business')
        ticket=_upload(client,'business-v2.csv',b'date,amount\n2026-09-01,99\n2026-09-02,99\n2026-09-03,99\n')
        bound=adapter.bind_uploads_to_session(loop.session_id,[ticket]);adapter.stage_bound_uploads(loop,bound)
        assert loop._current_uploads['prior_objects']==['business']
        reached=[]
        if fault:
            def fail_actual_input(*args,**kwargs):reached.append(True);return 'Error: injected actual ingestion failure'
            monkeypatch.setattr('data_agent.tools.data_io.load_data',fail_actual_input)
        result,receipt=_upload_native_input(loop,ticket,'business',replace=True,select=True,
            user='Replace the original business using business-v2.csv.',expected_error=bool(fault))
        if fault:
            assert reached and workspace._publication_data_identity('business')==original
            assert workspace.get('business')['amount'].tolist()==[10,20,20]
        else:
            assert workspace.get_data_identity('business')!=original
            assert workspace.get('business')['amount'].tolist()==[99,99,99]
            state=loop.context.analysis_state
            from data_agent.agent.publication.source_archives import hydrate_refs
            source=next(r for r in reversed(state.dataset_contracts) if r.get('dataset')=='business')
            assert hydrate_refs([source])[0]['dataset']=='business'


# S3 approved parameter contract and original atomic writer ownership.
import json, pandas as pd
from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine
from tests.test_trusted_publication_runtime import _NativeProductModel
import os
UPLOAD_ATOMIC_E=Path(os.environ.get('DATA_AGENT_S3_UPLOAD_ATOMIC_EVIDENCE','tmp/s3-upload-atomic-20261014-r2/evidence-promoted'));UPLOAD_ATOMIC_E.mkdir(exist_ok=True)
def _save_upload_atomic_probe(n,d):(UPLOAD_ATOMIC_E/n).write_text(json.dumps(d,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
def _upload_atomic_root_at(tmp_path,length):
 base=tmp_path/'sessions';n=length-len(str(base.resolve()))-1;assert n>0;root=base/('x'*n);root.mkdir(parents=True);assert len(str(root.resolve()))==length;return root
@pytest.mark.parametrize('length',[140,156])
@pytest.mark.parametrize('route',['direct','binding','normal'])
def test_existing_destination_does_not_need_longer_atomic_path_s3_upload_atomic(http_engine,tmp_path,monkeypatch,length,route):
 from data_agent.session import uploads
 from data_agent.web.app import create_app
 from data_agent.web.agent_manager import AgentManager
 from data_agent.session.history import load_session
 from data_agent.agent.publication.accepted_answers import read_answer
 _,cfg=http_engine;root=_upload_atomic_root_at(tmp_path,length);monkeypatch.setattr(cfg,'sessions_dir',root);sid='long_bind_case';raw=b'amount\n10\n20\n30\n';record={'value':'preserve'}
 if route=='direct':
  parent=root/sid/'uploads'/('a'*32);parent.mkdir(parents=True);dest=parent/'upload.json';dest.write_text(json.dumps(record),encoding='utf-8');error=None
  try:uploads._write_json_atomic(dest,{'value':'new exact'})
  except OSError as exc:error={'type':type(exc).__name__,'message':str(exc)}
  actual=json.loads(dest.read_text(encoding='utf-8'));_save_upload_atomic_probe(route+str(length)+'.json',{'route':route,'root_length':length,'destination_length':len(str(dest.resolve())),'original_temp_length':len(str(dest.with_name('.upload.json.'+'b'*32+'.tmp').resolve())),'result':actual,'error':error,'provider_calls':0});assert error is None and actual=={'value':'new exact'};return
 content='加载上传数据并将其命名为experiment；报告当前真实记录数。';model=_NativeProductModel(content,'experiment','describe_dataset',{'name':'experiment'},[{'kind':'measurement','scope':{'datasets':['experiment'],'quantity':'rows'}}], authorization_permissions='all');manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager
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
