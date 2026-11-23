"""Scoped dataset views, workspace mutations, persistence, and restored data."""

from __future__ import annotations

import copy
import json

import pandas as pd
import pytest

from data_agent.agent.context import AgentContext, get_current_context, use_agent_context
from data_agent.agent.loop import AgentLoop
from data_agent.session.workspace import Workspace, workspace

from tests.support.scoped_context import scoped_context, _isolate_workspace_storage


def test_scoped_proxy_hides_unbound_dataset_and_returns_read_copies(tmp_path, monkeypatch):
    store = Workspace()
    store.add("bound", pd.DataFrame({"value": [1]}))
    store.add("secret", pd.DataFrame({"token": [9876]}))
    ctx = AgentContext(session_id="s1", workspace=store)

    with scoped_context(ctx,phase="execution"):
        assert set(workspace.list_datasets()) == {"bound"}
        assert workspace.exists("bound") is True
        assert workspace.exists("secret") is False
        assert workspace.get("secret") is None
        assert workspace.get_metadata("secret") == {}
        assert set(workspace._datasets) == {"bound"}
        frame = workspace.get("bound")
        frame.loc[0, "value"] = 100
        assert workspace.get("bound").loc[0, "value"] == 1


def test_public_context_workspace_cannot_bypass_error_scope(
    tmp_path,
    monkeypatch,
):
    write_error="Error: error_cannot_mutate_raw_data"
    store = Workspace()
    store.add("secret", pd.DataFrame({"secret_column": [9876]}))
    store.set_metadata("secret", "context", "private context")

    with scoped_context(AgentContext(session_id="s1", workspace=store),phase="error") as ctx:
        public_workspace = get_current_context().workspace
        assert not isinstance(public_workspace, Workspace)
        assert public_workspace.get("secret") is None
        assert public_workspace.list_datasets() == {}
        assert public_workspace._datasets == {}
        assert public_workspace._metadata == {}
        assert public_workspace.add("new", pd.DataFrame({"x": [1]})) == write_error
        assert public_workspace.set_metadata("secret", "context", "changed") == write_error

    assert store.get("new") is None
    assert store.get_metadata("secret", "context") == "private context"


def test_receipt_identity_check_survives_narrower_read_scope_without_exposing_data():
    store = Workspace()
    store.add("prior", pd.DataFrame({"value": [1]}))
    store.add("current", pd.DataFrame({"value": [2]}))
    current_identity = store.get_data_identity("current")
    with scoped_context(AgentContext(session_id="receipt_scope", workspace=store),datasets=('prior',)):
        assert workspace.get("current") is None
        assert workspace.get_data_identity("current") == {}
        assert workspace._receipt_identity_matches("current", current_identity)
        assert not workspace._receipt_identity_matches(
            "current", {**current_identity, "version_id": "stale"},
        )
        assert not workspace._receipt_identity_matches("current", {})


def test_opaque_workspace_capability_operations_still_enforce_scope(
    tmp_path,
    monkeypatch,
):
    write_error="Error: error_cannot_mutate_raw_data"
    import data_agent.session.workspace as workspace_module

    store = Workspace()
    store.add("secret", pd.DataFrame({"secret_column": [9876]}))

    with scoped_context(AgentContext(session_id="s1", workspace=store),phase="error") as ctx:
        token = workspace_module._bind_workspace_store(None, None)
        get_operation = getattr(workspace_module, "_workspace_get_operation", None)
        add_operation = getattr(workspace_module, "_workspace_add_operation", None)
        generic_operation = getattr(workspace_module, "_workspace_operation", None)
        assert callable(get_operation)
        assert callable(add_operation)
        assert callable(generic_operation)
        assert get_operation(token, "secret") is None
        assert add_operation(token, "new", pd.DataFrame({"x": [1]})) == write_error
        assert generic_operation(token, "get", "secret") is None
        assert generic_operation(token, "add", "generic_new", pd.DataFrame({"x": [1]}), None) == write_error

    assert store.get("new") is None
    assert store.get("generic_new") is None


def test_ungranted_context_cannot_preview_or_read_metadata(monkeypatch):
    store = Workspace()
    frame = pd.DataFrame({'order_id':[1,2,3], 'amount':[10,20,30]})
    store.add('orders', frame)
    store.set_metadata('orders', 'quality', {'missing':0})
    with use_agent_context(AgentContext(session_id='s1', workspace=store)):
        assert workspace.get('orders') is None
        assert workspace.get_metadata('orders') == {}
        assert workspace.list_datasets() == {}
    pd.testing.assert_frame_equal(store.get('orders'), frame)


@pytest.mark.parametrize("surface", ["public", "opaque"])
@pytest.mark.parametrize("phase", ["error"])
def test_restricted_scope_blocks_every_workspace_mutator_and_persistence(
    tmp_path,
    monkeypatch,
    surface,
    phase,
):
    import data_agent.session.history as history
    import data_agent.session.workspace as workspace_module
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot

    monkeypatch.setattr(history, "_session_dir", lambda session_id: tmp_path)
    store = Workspace()
    original = pd.DataFrame({"order_id": [1], "amount": [10]})
    store.add("orders", original)
    store.set_metadata("orders", "quality", {"missing": 0})
    store._active_project = "original-project"
    ctx = AgentContext(session_id="s1", workspace=store)

    with use_agent_context(ctx):
        scope = ctx.bind_workspace_scope(WorkspaceScopeSnapshot(
            phase=phase, session_id=ctx.session_id, allowed_datasets=frozenset(), error_type='scope_error'))
        with scope:
            if surface == "public":
                calls = [
                    lambda: workspace.add("new", pd.DataFrame({"x": [1]})),
                    lambda: workspace.derive("orders", "derived", original, "copy"),
                    lambda: workspace.set_metadata("orders", "quality", {"missing": 1}),
                    lambda: workspace.log_transform("orders", "filter", "orders", "x > 0"),
                    lambda: workspace.save_meta("s1"),
                    lambda: workspace.persist_dataset("s1", "orders"),
                    lambda: workspace.set_project("other-project"),
                    lambda: workspace.clear_project(),
                    lambda: workspace.remove("orders"),
                    lambda: workspace.install_loaded_data("orders", original, original, {"kind": "file_input"}, "copy", True),
                ]
            else:
                token = workspace_module._bind_workspace_store(None, None)
                operate = workspace_module._workspace_operation
                calls = [
                    lambda: operate(token, "add", "new", pd.DataFrame({"x": [1]}), None),
                    lambda: operate(token, "derive", "orders", "derived", original, "copy"),
                    lambda: operate(token, "set_metadata", "orders", "quality", {"missing": 1}),
                    lambda: operate(token, "log_transform", "orders", "filter", "orders", "x > 0"),
                    lambda: operate(token, "save_meta", "s1"),
                    lambda: operate(token, "persist", "s1", "orders"),
                    lambda: operate(token, "set_project", "other-project"),
                    lambda: operate(token, "clear_project"),
                    lambda: operate(token, "remove", "orders"),
                    lambda: operate(token, "install_loaded_data", "orders", original, original, {"kind": "file_input"}, "copy", True),
                ]

            results = [call() for call in calls]

    assert results == [f"Error: {phase}_cannot_mutate_raw_data"] * len(calls)
    pd.testing.assert_frame_equal(store.get("orders"), original)
    assert store.get("new") is None
    assert store.get("derived") is None
    assert store._derived_lineage == {}
    assert store.get_metadata("orders")["quality"] == {"missing": 0}
    assert store.get_data_identity("orders")["role"] == "raw"
    assert store.get_transform_log() == []
    assert store.active_project == "original-project"
    assert not (tmp_path / "workspace_meta.json").exists()
    assert not (tmp_path / "data").exists()


@pytest.mark.parametrize("surface", ["public", "opaque"])
@pytest.mark.parametrize("operation", ["set_project", "clear_project"])
def test_execution_scope_blocks_project_identity_mutations(
    tmp_path,
    monkeypatch,
    surface,
    operation,
):
    import data_agent.project_manager as project_manager_module
    import data_agent.session.workspace as workspace_module

    def forbidden_manager():
        raise AssertionError('A scoped action must stop before project identity management')
    monkeypatch.setattr(project_manager_module,'get_project_manager',forbidden_manager)
    store = Workspace()
    store.add("bound", pd.DataFrame({"visible": [1]}))
    store.add("secret", pd.DataFrame({"token": [9876]}))

    with scoped_context(AgentContext(session_id="s1", project_name="", workspace=store)) as ctx:
        if surface == "public":
            result = (
                workspace.set_project("other-project")
                if operation == "set_project"
                else workspace.clear_project()
            )
        else:
            token = workspace_module._bind_workspace_store(None, None)
            result = workspace_module._workspace_operation(
                token,
                operation,
                *(["other-project"] if operation == "set_project" else []),
            )

        assert result == "Error: execution_cannot_change_project_identity"
        assert ctx.workspace_scope.phase == "execution"
        assert workspace.get("secret") is None

    assert store.active_project is None


def test_ungranted_metadata_and_raw_views_do_not_expose_stored_details():
    store = Workspace()
    store.add("orders", pd.DataFrame({"order_id": [1], "amount": [10]}))
    store.set_metadata("orders", "schema", {"grain": "one row per order"})
    store.set_metadata("orders", "quality", {"missing": 0})
    store.set_metadata("orders", "context", "private planning context")
    store.set_metadata("orders", "secret", {"token": 9876})
    store.set_metadata("orders", "raw_notes", "do not disclose")

    with use_agent_context(AgentContext(session_id="s1", workspace=store)) as ctx:
        metadata = workspace.get_metadata("orders")
        metadata_view = workspace._metadata
        datasets_view = workspace._datasets

    assert metadata == {}
    assert metadata_view == {}
    assert datasets_view == {}
    exposed = repr((metadata, metadata_view, datasets_view))
    assert "private planning context" not in exposed
    assert "9876" not in exposed
    assert "do not disclose" not in exposed


def test_ungranted_dataset_inventory_does_not_disclose_private_metadata():
    store = Workspace()
    store.add("orders", pd.DataFrame({"order_id": [1], "amount": [10]}))
    store.set_metadata("orders", "quality", {"missing": 0})
    store.set_metadata("orders", "secret", {"token": 9876})
    store.set_metadata("orders", "context", "private planning notes")

    with use_agent_context(AgentContext(session_id="s1", workspace=store)) as ctx:
        info = workspace.list_datasets()

    assert info == {}
    assert "9876" not in repr(info)
    assert "private planning notes" not in repr(info)


def test_workspace_module_does_not_expose_raw_storage_resolver():
    import data_agent.session.workspace as workspace_module

    assert not hasattr(workspace_module, "_resolve_internal_workspace")
    assert not any(
        "storage" in name and callable(getattr(workspace, name))
        for name in dir(workspace)
    )


def test_execution_save_meta_serializes_only_scope_approved_dataset_details(
    tmp_path,
    monkeypatch,
):
    import data_agent.session.history as history

    monkeypatch.setattr(history, "_session_dir", lambda session_id: tmp_path)
    store = Workspace()
    store.add("bound", pd.DataFrame({"visible_column": [1]}))
    store.add("secret", pd.DataFrame({"secret_column": [9876]}))
    store.set_metadata("secret", "_source_path", "secret/source.csv")
    store.set_metadata("secret", "context", "private context")
    with scoped_context(AgentContext(session_id="s1", workspace=store)):
        workspace.save_meta("s1")

    payload = json.loads((tmp_path / "workspace_meta.json").read_text(encoding="utf-8"))
    from data_agent.session.workspace_metadata import workspace_metadata_datasets
    assert set(workspace_metadata_datasets(payload)) == {"bound"}
    serialized = json.dumps(payload)
    assert "secret" not in serialized
    assert "secret_column" not in serialized
    assert "secret/source.csv" not in serialized
    assert "private context" not in serialized


def test_loop_profile_and_session_meta_use_scoped_facade(tmp_path, monkeypatch):
    from tests.support.publication_inputs import persist_original_data
    loop = AgentLoop(client=object(), session_id="s1")
    monkeypatch.setattr(loop, "_build_retrieval_query", lambda messages: "")
    persist_original_data(loop,"bound", pd.DataFrame({"visible": [1]}))
    persist_original_data(loop,"secret", pd.DataFrame({"hidden_column": [9876]}))

    from tests.support.publication_runtime import kernel_request_frame
    from tests.support.execution_authorization import FixedAuthorizationClient
    from data_agent.agent.execution_authorization import authorize_once,require_tool_permission
    from data_agent.llm.client import ToolCall
    with use_agent_context(loop.context):
        kernel_request_frame(loop,['preview_data'],'仅读取 bound 的一行预览。')
        loop.auxiliary_llm_client=FixedAuthorizationClient(permitted="all",business_scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':['inspection'],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in ['bound']],
        'operations':['inspection'],
        'parameter_limits':[],
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]})
        authorize_once(loop,proposed=[ToolCall('preview','preview_data',{'name':'bound','n':1})])
        require_tool_permission(loop,'preview_data',{'name':'bound','n':1})
        profile = loop._build_system_prompt()
        meta = loop._build_session_meta()

    assert "bound" in profile and "visible" in profile
    assert "secret" not in profile and "hidden_column" not in profile
    assert set(meta["datasets"]) == {"bound"}


def test_verified_multi_parent_and_transitive_datasets_keep_exact_reader_boundary(tmp_path,monkeypatch):
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.execution_authorization import authorize_once,require_tool_permission
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import FixedAuthorizationClient
    from tests.support.publication_runtime import kernel_request_frame,native_tool_receipt
    from data_agent.tools.data_io import _record_trust_workflow
    from tests.support.publication_inputs import read_original_frame
    from tests.support.source_units import external_source_write
    store=Workspace()
    for name in ['left','right','secret']:store.add(name,pd.DataFrame({'key':[1],'value':[1]}))
    store.derive_multi(['left','secret'],'foreign',pd.DataFrame({'value':[9876]}),expression='foreign join')
    for name in store.list_datasets():store.persist_dataset('s1',name)
    store.save_meta('s1')
    right_identity=store.get_data_identity('right')
    loop=AgentLoop(client=object(),session_id='s1');loop.context.workspace=store
    with use_agent_context(loop.context):
        kernel_request_frame(loop,['transform_data','derive_field'])
        for name in ['left','right']:
            _record_trust_workflow(session_id='s1',state=loop.context.analysis_state,dataset=name,
                df=store.get(name),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
        permission={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':['transformation','inspection'],'fields':None,'row_scope':None,'allow_derived':True} for _source_name in ['left','right']],
        'operations':['transformation','inspection'],
        'parameter_limits':[],
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]}
        author=FixedAuthorizationClient(permitted='all',business_scope=permission)
        loop.auxiliary_llm_client=author
        merge={'name':'left','other_name':'right','operation':'merge','merge_on':'key','save_as':'joined'}
        authorize_once(loop,proposed=[ToolCall('join','transform_data',merge)])
        rid,result=native_tool_receipt(loop,'automatic','transform_data',merge)
        assert rid and 'error' not in result,result
        rid,result=native_tool_receipt(loop,'automatic','derive_field',
            {'name':'joined','field_name':'value','expression':'value_x + value_y + 1'})
        assert rid and 'error' not in result,result
        require_tool_permission(loop,'describe_dataset',{'name':'joined_value'})
        assert workspace.get('joined_value')['value'].tolist()==[3]
        assert workspace.get('foreign') is None and workspace.get('secret') is None
        assert workspace.derive_multi(['left','secret'],'forged',pd.DataFrame({'value':[9876]}),expression='unauthorized').startswith('Error:')
        workspace.set_metadata('joined_value','quality',{'checked':True})
        assert workspace.get_metadata('joined_value','quality')=={'checked':True}
        assert len(author.requests)==1
    external_source_write(loop,'right',pd.DataFrame({'key':[1],'value':[99]}))
    assert read_original_frame(loop,'right')['value'].tolist()==[99]
    assert not loop.context.workspace._receipt_identity_matches('right',right_identity)
    with use_agent_context(loop.context):
        with pytest.raises(ContractError) as rejected:require_tool_permission(loop,'describe_dataset',{'name':'joined_value'})
        assert rejected.value.code in {'execution_not_authorized','stale_request_source'}


@pytest.mark.parametrize("surface", ["public", "opaque"])
def test_execution_cannot_call_file_installation_to_replace_or_widen_datasets(tmp_path, monkeypatch, surface):
    import data_agent.session.workspace as module
    store = Workspace(); frame = pd.DataFrame({"amount": [1]})
    store.add("bound", frame); store.add("unrelated", pd.DataFrame({"secret": [999]}))
    before = copy.deepcopy(store.list_datasets())
    with scoped_context(AgentContext(session_id="s1", workspace=store),phase="execution") as ctx:
        assert ctx.workspace_scope.phase == "execution"
        with pytest.raises(ValueError, match="file_ingestion_requires_ingestion_scope"):
            if surface == "public": workspace.install_loaded_data("bound", frame, frame, {"kind": "file_input"}, "copy", True)
            else: module._workspace_operation(module._bind_workspace_store(None, None), "install_loaded_data", "bound", frame, frame, {"kind": "file_input"}, "copy", True)
    assert store.list_datasets() == before
    assert not store.get_transform_log()


@pytest.mark.parametrize("case", ["exact", "tampered", "foreign", "overwrite", "unsafe", "rollback", "read_only", "malformed_metadata"])
def test_host_snapshot_rehydration_keeps_scope_and_rejects_unowned_or_changed_data(tmp_path, monkeypatch, case):
    from data_agent.config import get_config
    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    producer = Workspace(); frame = pd.DataFrame({"amount": [7, 13, 22]})
    target = "bound" if case == "overwrite" else "saved"
    producer.add(target, frame, source_origin={"kind": "sql_query", "source_id": "frozen", "query_sha256": "frozen"})
    identity = producer.get_data_identity(target)
    sid = "other" if case == "foreign" else "s1"
    producer.persist_dataset(sid, target); producer.save_meta(sid)
    if case == "tampered":
        backup = cfg.sessions_resolved / sid / "data" / (target + ".parquet")
        if backup.exists(): pd.DataFrame({"amount": [999]}).to_parquet(backup)
        else: pd.DataFrame({"amount": [999]}).to_pickle(backup.with_suffix(".pkl"))
    if case == "read_only":
        monkeypatch.setattr("data_agent.migration.read_session_migration_status", lambda *a: {"mode": "read_only_missing_original"})
    if case == "malformed_metadata":
        (cfg.sessions_resolved / sid / "workspace_meta.json").write_text("[]", encoding="utf-8")
    store = Workspace(); store.add("bound", pd.DataFrame({"amount": [1]}))
    before = copy.deepcopy(store.list_datasets()); log = copy.deepcopy(store.get_transform_log())
    if case == "rollback":
        original = Workspace.set_metadata
        def fail(*a, **kw):
            original(*a, **kw)
            raise RuntimeError("injected restore metadata failure")
        monkeypatch.setattr(Workspace, "set_metadata", fail)
    with scoped_context(AgentContext(session_id="s1", workspace=store),phase="execution") as ctx:
        scope = ctx.workspace_scope
        assert scope.phase == "execution"
        assert workspace.get("saved") is None
        if case == "rollback":
            with pytest.raises(RuntimeError, match="injected restore"):
                workspace._restore_persisted_snapshot(target)
        else:
            assert workspace._restore_persisted_snapshot("../other/saved" if case == "unsafe" else target) is (case == "exact")
        assert ctx.workspace_scope == scope
        assert workspace.get("saved") is None  # Disk materialization grants no task read access.
    if case == "exact":
        pd.testing.assert_frame_equal(store.get(target), frame)
        assert store.get_data_identity(target) == identity
    else:
        assert store.list_datasets() == before and store.get_transform_log() == log
