"""Identity, ownership, context propagation, and object lifetime."""

from __future__ import annotations

import copy
import gc
import pickle
import weakref
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from types import SimpleNamespace

import pandas as pd
import pytest

from data_agent.agent.context import (
    AgentContext,
    get_current_context,
    reset_current_context,
    set_current_context,
    use_agent_context,
)
from data_agent.agent.loop import AgentLoop
from data_agent.session.task_manager import TaskManager
from data_agent.session.workspace import Workspace, workspace
from data_agent.tools.registry import ToolDefinition, registry

from tests.support.workspace_scope import (
    _bind_manager,
    _isolate_global_task_manager,
    _stage3c0b_task,
)


@pytest.mark.parametrize(
    ("mode", "status"),
    [("synthesis", "in_progress"), ("single", "pending")],
)
def test_reflection_does_not_expose_raw_workspace_from_context_or_proxy(
    tmp_path,
    monkeypatch,
    mode,
    status,
):
    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _stage3c0b_task(manager, datasets=["secret"], mode=mode, status=status)
    _bind_manager(monkeypatch, manager)
    store = Workspace()
    store.add("secret", pd.DataFrame({"secret_column": [9876]}))

    with use_agent_context(AgentContext(session_id="s1", workspace=store)) as ctx:
        ctx.refresh_workspace_scope()
        public_workspace = ctx.workspace
        inspected = [ctx, public_workspace, workspace]
        exposed = []
        for owner in inspected:
            try:
                reflected_items = vars(owner).items()
            except TypeError:
                reflected_items = ()
            for name, value in reflected_items:
                if isinstance(value, Workspace):
                    exposed.append((type(owner).__name__, name))
            for name in dir(owner):
                try:
                    value = getattr(owner, name)
                except Exception:
                    continue
                if isinstance(value, Workspace):
                    exposed.append((type(owner).__name__, name))

        import data_agent.session.workspace as workspace_module

        exposed.extend(
            ("workspace_module", name)
            for name, value in vars(workspace_module).items()
            if isinstance(value, Workspace)
        )

    assert exposed == []


@pytest.mark.parametrize("operation", ["get", "datasets_view"])
def test_global_workspace_reflection_cannot_recover_default_binding_or_bypass_scope(operation):
    import data_agent.session.workspace as workspace_module
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot

    secret_name = "reflection_default_secret"
    workspace.remove(secret_name)
    workspace.add(secret_name, pd.DataFrame({"token": [9876]}))
    binding_type = type(workspace_module._bind_workspace_store(None, None))
    reflected_tokens = []
    for owner in (workspace, workspace_module):
        reflected_tokens.extend(
            value for value in vars(owner).values() if isinstance(value, binding_type)
        )
        for name in dir(owner):
            try:
                value = getattr(owner, name)
            except Exception:
                continue
            if isinstance(value, binding_type):
                reflected_tokens.append(value)
    store = Workspace()
    store.add("bound", pd.DataFrame({"visible": [1]}))
    execution = WorkspaceScopeSnapshot(
        phase="execution",
        allowed_datasets=frozenset({"bound"}),
    )

    try:
        with use_agent_context(AgentContext(session_id="s1", workspace=store)) as ctx:
            with ctx.bind_workspace_scope(execution):
                for token in reflected_tokens:
                    if operation == "get":
                        assert workspace_module._workspace_operation(
                            token,
                            operation,
                            secret_name,
                        ) is None
                    else:
                        view = workspace_module._workspace_operation(token, operation)
                        assert set(view) == {"bound"}
                        assert not isinstance(view, Workspace)
        assert reflected_tokens == []
    finally:
        workspace.remove(secret_name)


@pytest.mark.parametrize(
    ("phase", "write_error", "expected_names"),
    [
        ("planning", "Error: planning_cannot_mutate_raw_data", {"bound"}),
        ("execution", "Error: dataset_outside_current_task_scope", {"bound"}),
        ("synthesis", "Error: synthesis_cannot_mutate_raw_data", set()),
        ("error", "Error: error_cannot_mutate_raw_data", set()),
    ],
)
def test_ownerless_token_operations_follow_active_nonlegacy_scope(
    phase,
    write_error,
    expected_names,
):
    import data_agent.session.workspace as workspace_module
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot

    ownerless = workspace_module._bind_workspace_store(None, None)
    workspace_module._workspace_operation(
        ownerless,
        "add",
        "legacy_secret",
        pd.DataFrame({"token": [9876]}), None,
    )
    store = Workspace()
    store.add("bound", pd.DataFrame({"visible": [1]}))
    store.set_metadata("bound", "context", "scoped context")
    ctx = AgentContext(session_id="s1", workspace=store)
    snapshot = WorkspaceScopeSnapshot(
        phase=phase,
        allowed_datasets=frozenset({"bound"}),
        error_type="scope_error" if phase == "error" else "",
    )

    with use_agent_context(ctx):
        with ctx.bind_workspace_scope(snapshot):
            secret = workspace_module._workspace_operation(ownerless, "get", "legacy_secret")
            datasets = workspace_module._workspace_operation(ownerless, "datasets_view")
            metadata = workspace_module._workspace_operation(ownerless, "metadata_view")
            result = workspace_module._workspace_operation(
                ownerless,
                "add",
                "intruder",
                pd.DataFrame({"x": [1]}), None,
            )

    assert result == write_error
    assert secret is None
    assert set(datasets) == expected_names
    assert set(metadata) == expected_names
    assert not isinstance(datasets, Workspace)
    assert store.get("intruder") is None


def test_ownerless_token_preserves_legacy_behavior_outside_active_context():
    import data_agent.session.workspace as workspace_module

    ownerless = workspace_module._bind_workspace_store(None, None)
    frame = pd.DataFrame({"value": [1]})

    assert "Error:" not in workspace_module._workspace_operation(ownerless, "add", "legacy", frame, None)
    pd.testing.assert_frame_equal(
        workspace_module._workspace_operation(ownerless, "get", "legacy"),
        frame,
    )
    datasets = workspace_module._workspace_operation(ownerless, "datasets_view")
    datasets["legacy"].loc[0, "value"] = 2
    assert workspace_module._workspace_operation(ownerless, "get", "legacy").loc[0, "value"] == 1


def test_fresh_active_execution_scope_closes_ownerless_operation_window(tmp_path, monkeypatch):
    import data_agent.session.workspace as workspace_module

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _stage3c0b_task(manager, datasets=["bound"])
    _bind_manager(monkeypatch, manager)
    ownerless = workspace_module._bind_workspace_store(None, None)
    workspace_module._workspace_operation(
        ownerless,
        "add",
        "legacy_secret",
        pd.DataFrame({"token": [9876]}), None,
    )
    store = Workspace()
    store.add("bound", pd.DataFrame({"visible": [1]}))
    ctx = AgentContext(session_id="s1", workspace=store)
    assert ctx.workspace_scope is None

    with use_agent_context(ctx):
        secret = workspace_module._workspace_operation(ownerless, "get", "legacy_secret")
        datasets = workspace_module._workspace_operation(ownerless, "datasets_view")
        write = workspace_module._workspace_operation(
            ownerless,
            "add",
            "intruder",
            pd.DataFrame({"x": [1]}), None,
        )

    assert secret is None
    assert set(datasets) == {"bound"}
    assert write == "Error: dataset_outside_current_task_scope"
    assert ctx.workspace_scope.phase == "execution"
    assert store.get("intruder") is None


def test_fresh_missing_current_task_scope_closes_ownerless_operation_window(
    tmp_path,
    monkeypatch,
):
    import data_agent.session.workspace as workspace_module

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _stage3c0b_task(manager, datasets=["bound"], status="pending")
    _bind_manager(monkeypatch, manager)
    ownerless = workspace_module._bind_workspace_store(None, None)
    workspace_module._workspace_operation(
        ownerless,
        "add",
        "legacy_secret",
        pd.DataFrame({"token": [9876]}), None,
    )
    ctx = AgentContext(session_id="s1", workspace=Workspace())
    assert ctx.workspace_scope is None

    with use_agent_context(ctx):
        secret = workspace_module._workspace_operation(ownerless, "get", "legacy_secret")
        datasets = workspace_module._workspace_operation(ownerless, "datasets_view")
        write = workspace_module._workspace_operation(
            ownerless,
            "add",
            "intruder",
            pd.DataFrame({"x": [1]}), None,
        )

    assert secret is None
    assert datasets == {}
    assert write == "Error: error_cannot_mutate_raw_data"
    assert ctx.workspace_scope.phase == "error"
    assert ctx.workspace_scope.error_type == "stage3c0b_current_task_missing"


def test_fresh_active_context_rejects_forged_legacy_and_expanded_bindings(
    tmp_path,
    monkeypatch,
):
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _stage3c0b_task(manager, datasets=["bound"])
    _bind_manager(monkeypatch, manager)
    ctx = AgentContext(session_id="s1", workspace=Workspace())
    forged = [
        WorkspaceScopeSnapshot(),
        WorkspaceScopeSnapshot(
            phase="execution",
            session_id="s1",
            allowed_datasets=frozenset({"bound", "secret"}),
        ),
    ]
    assert ctx.workspace_scope is None

    for snapshot in forged:
        with pytest.raises(PermissionError, match="workspace_scope_escalation"):
            with ctx.bind_workspace_scope(snapshot):
                pass

    assert ctx.workspace_scope.phase == "execution"
    assert ctx.workspace_scope.allowed_datasets == frozenset({"bound"})


@pytest.mark.parametrize(
    ("field_name", "new_value"),
    [("project_name", ""), ("session_id", "other-session")],
)
def test_fresh_active_identity_cannot_change_before_any_workspace_operation(
    tmp_path,
    monkeypatch,
    field_name,
    new_value,
):
    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _stage3c0b_task(
        manager,
        session_id="s1",
        project_name="p1",
        datasets=["bound"],
    )
    _bind_manager(monkeypatch, manager)
    ctx = AgentContext(session_id="s1", project_name="p1", workspace=Workspace())
    assert ctx.workspace_scope is None

    with pytest.raises(PermissionError, match="workspace_identity_mutation"):
        setattr(ctx, field_name, new_value)

    assert ctx.session_id == "s1"
    assert ctx.project_name == "p1"
    assert ctx.workspace_scope.phase == "execution"


def test_fresh_missing_task_error_scope_rejects_identity_mutation(tmp_path, monkeypatch):
    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _stage3c0b_task(
        manager,
        session_id="s1",
        project_name="p1",
        datasets=["bound"],
        status="pending",
    )
    _bind_manager(monkeypatch, manager)
    ctx = AgentContext(session_id="s1", project_name="p1", workspace=Workspace())

    with pytest.raises(PermissionError, match="workspace_identity_mutation"):
        ctx.project_name = ""

    assert ctx.project_name == "p1"
    assert ctx.workspace_scope.phase == "error"
    assert ctx.workspace_scope.error_type == "stage3c0b_current_task_missing"


def test_fresh_identity_guard_blocks_real_unclassified_tool_before_read(
    tmp_path,
    monkeypatch,
):
    import data_agent.session.workspace as workspace_module

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _stage3c0b_task(
        manager,
        session_id="s1",
        project_name="p1",
        datasets=["bound"],
    )
    _bind_manager(monkeypatch, manager)
    ownerless = workspace_module._bind_workspace_store(None, None)
    workspace_module._workspace_operation(
        ownerless,
        "add",
        "legacy_secret",
        pd.DataFrame({"token": [9876]}), None,
    )
    ctx = AgentContext(session_id="s1", project_name="p1", workspace=Workspace())

    def mutate_then_read():
        get_current_context().project_name = ""
        return str(workspace_module._workspace_operation(ownerless, "get", "legacy_secret"))

    monkeypatch.setitem(
        registry._tools,
        "fresh_identity_mutation_reader",
        ToolDefinition(
            name="fresh_identity_mutation_reader",
            description="attempt identity mutation before reading",
            func=mutate_then_read,
            parameters={"type": "object", "properties": {}},
            capability=None,
        ),
    )

    with use_agent_context(ctx):
        result = registry.execute("fresh_identity_mutation_reader", {})

    assert "9876" not in result.summary
    assert "workspace_identity_mutation" in result.summary
    assert ctx.project_name == "p1"


def test_identity_construction_noop_legacy_restore_and_exact_whitespace(
    tmp_path,
    monkeypatch,
):
    _bind_manager(monkeypatch, TaskManager(tasks_dir=tmp_path / "tasks"))
    ctx = AgentContext(
        session_id=" session one ",
        project_name=" Project Alpha ",
        workspace=Workspace(),
    )
    assert ctx.workspace_scope is None
    assert not any("identity_guard_ready" in name for name in dir(ctx))

    ctx.session_id = " session one "
    ctx.project_name = " Project Alpha "
    assert ctx.workspace_scope is None

    ctx.project_name = " Restored Project "
    assert ctx.project_name == " Restored Project "
    assert ctx.workspace_scope is None
    ctx.session_id = " restored session "
    assert ctx.session_id == " restored session "
    assert ctx.workspace_scope is None


def test_fresh_active_exact_whitespace_identity_is_preserved(tmp_path, monkeypatch):
    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _stage3c0b_task(
        manager,
        session_id=" session one ",
        project_name=" Project Alpha ",
        datasets=["bound"],
    )
    _bind_manager(monkeypatch, manager)
    ctx = AgentContext(
        session_id=" session one ",
        project_name=" Project Alpha ",
        workspace=Workspace(),
    )

    ctx.session_id = " session one "
    ctx.project_name = " Project Alpha "
    assert ctx.workspace_scope is None
    with pytest.raises(PermissionError, match="workspace_identity_mutation"):
        ctx.project_name = "Project Alpha"

    assert ctx.project_name == " Project Alpha "
    assert ctx.workspace_scope.phase == "execution"


def test_workspace_scope_contextvars_are_not_discoverable_on_context_or_module():
    from contextvars import ContextVar
    import data_agent.agent.context as context_module

    ctx = AgentContext(session_id="s1", workspace=Workspace())

    with pytest.raises(TypeError):
        vars(ctx)
    assert not any(isinstance(value, ContextVar) for value in vars(context_module).values())

    loop = AgentLoop(client=object(), session_id="controller-claim")
    assert not any("authority" in name or "controller" in name for name in dir(loop.context))
    with pytest.raises(RuntimeError, match="controller is unavailable"):
        context_module._claim_authoritative_scope_controller(loop.context)


def test_nonlegacy_context_identity_is_immutable_except_exact_noop():
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot

    ctx = AgentContext(session_id="s1", project_name="p1", workspace=Workspace())
    execution = WorkspaceScopeSnapshot(
        phase="execution",
        session_id="s1",
        project_name="p1",
        plan_id="plan_1",
        task_id=7,
        step_id="step_1",
        allowed_datasets=frozenset({"bound"}),
    )

    with ctx.bind_workspace_scope(execution):
        ctx.session_id = "s1"
        ctx.project_name = "p1"
        with pytest.raises(PermissionError, match="workspace_identity_mutation"):
            ctx.session_id = "s2"
        with pytest.raises(PermissionError, match="workspace_identity_mutation"):
            ctx.project_name = "p2"

    ctx.session_id = "s2"
    ctx.project_name = "p2"
    assert (ctx.session_id, ctx.project_name) == ("s2", "p2")


def test_contextvar_scope_is_isolated_and_propagates_to_worker(tmp_path, monkeypatch):
    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _stage3c0b_task(manager, session_id="s1", datasets=["one"])
    _stage3c0b_task(manager, session_id="s2", datasets=["two"])
    _bind_manager(monkeypatch, manager)
    one = AgentContext(session_id="s1", workspace=Workspace())
    two = AgentContext(session_id="s2", workspace=Workspace())
    one.workspace.add("one", pd.DataFrame({"x": [1]}))
    one.workspace.add("two", pd.DataFrame({"x": [2]}))
    two.workspace.add("one", pd.DataFrame({"x": [1]}))
    two.workspace.add("two", pd.DataFrame({"x": [2]}))

    with use_agent_context(one):
        one.refresh_workspace_scope()
        copied = copy_context()
        with ThreadPoolExecutor(max_workers=1) as pool:
            worker_names = pool.submit(copied.run, lambda: set(workspace.list_datasets())).result()
    with use_agent_context(two):
        two.refresh_workspace_scope()
        main_names = set(workspace.list_datasets())

    assert worker_names == {"one"}
    assert main_names == {"two"}


def test_explicit_blank_project_name_does_not_fall_back_to_object_name():
    loop = AgentLoop(
        client=object(),
        session_id="s1",
        object_name="legacy-project",
        project_name="",
    )

    assert loop.context.project_name == ""


@pytest.mark.parametrize(
    ("session_data", "expected_project", "expected_workspace_action"),
    [
        ({"project_name": "", "object_name": "legacy-project"}, "", ("clear", None)),
        ({"object_name": "legacy-project"}, "legacy-project", ("set", "legacy-project")),
        (
            {"project_name": "  exact project  ", "object_name": "legacy-project"},
            "  exact project  ",
            ("set", "  exact project  "),
        ),
    ],
)
def test_restore_object_context_uses_project_key_presence_and_exact_identity(
    monkeypatch,
    session_data,
    expected_project,
    expected_workspace_action,
):
    import data_agent.agent.analysis_state as analysis_state_module
    import data_agent.session.history as history
    import data_agent.tools.knowledge_tools as knowledge_tools

    loop = AgentLoop(client=object(), session_id="s1", project_name="initial-project")
    workspace_actions = []
    active_objects = []
    monkeypatch.setattr(history, "load_session", lambda session_id: dict(session_data))
    monkeypatch.setattr(
        workspace,
        "set_project",
        lambda name: workspace_actions.append(("set", name)) or "ok",
    )
    monkeypatch.setattr(
        workspace,
        "clear_project",
        lambda: workspace_actions.append(("clear", None)) or "ok",
    )
    monkeypatch.setattr(knowledge_tools, "set_active_session", lambda session_id: None)
    monkeypatch.setattr(knowledge_tools, "set_active_object", active_objects.append)
    monkeypatch.setattr(
        analysis_state_module,
        "load_analysis_state",
        lambda session_id, project_name: SimpleNamespace(project_name=project_name),
    )

    loop.restore_object_context()

    assert loop.context.project_name == expected_project
    assert loop.context.analysis_state.project_name == expected_project
    assert workspace_actions == [expected_workspace_action]
    assert active_objects == [expected_project]


def test_copied_context_keeps_scope_snapshot_when_original_context_is_rebound():
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot

    ctx = AgentContext(session_id="s1", workspace=Workspace())
    first = WorkspaceScopeSnapshot(
        phase="execution",
        allowed_datasets=frozenset({"one", "two"}),
    )
    second = WorkspaceScopeSnapshot(
        phase="synthesis",
        allowed_datasets=frozenset({"two"}),
    )

    with use_agent_context(ctx):
        with ctx.bind_workspace_scope(first):
            copied = copy_context()
            with ctx.bind_workspace_scope(second):
                assert ctx.workspace_scope == second
                assert copied.run(lambda: ctx.workspace_scope) == first


def test_agent_context_has_no_mutable_dict_or_authority_token_attributes():
    ctx = AgentContext(session_id="s1", workspace=Workspace())

    with pytest.raises(TypeError):
        vars(ctx)
    assert "__dict__" not in dir(ctx)
    assert not any("scope_token" in name or "workspace_token" in name for name in dir(ctx))
    with pytest.raises(AttributeError):
        object.__setattr__(ctx, "_AgentContext__scope_token", object())
    with pytest.raises(AttributeError):
        object.__setattr__(ctx, "_AgentContext__workspace_token", object())


def test_context_registries_do_not_keep_context_or_facade_alive():
    ctx = AgentContext(session_id="gc", workspace=Workspace())
    facade = ctx.workspace
    context_ref = weakref.ref(ctx)
    facade_ref = weakref.ref(facade)

    del facade
    del ctx
    gc.collect()

    assert context_ref() is None
    assert facade_ref() is None


def test_current_context_transition_allows_same_object_no_current_and_true_legacy():
    active = AgentContext(session_id="active", workspace=Workspace())
    donor = AgentContext(session_id="donor", workspace=Workspace())

    outer = set_current_context(active)
    same = set_current_context(active)
    reset_current_context(same)
    legacy_replacement = set_current_context(donor)
    assert get_current_context() is donor
    reset_current_context(legacy_replacement)
    assert get_current_context() is active
    reset_current_context(outer)
    assert get_current_context() is None

    bootstrap = set_current_context(donor)
    assert get_current_context() is donor
    reset_current_context(bootstrap)
    assert get_current_context() is None


def test_context_workspace_dispatch_installer_is_not_public_after_import():
    import data_agent.agent.context as context_module

    assert not hasattr(context_module, "_install_context_workspace_binding")


def test_current_context_reset_token_cannot_be_replayed_or_used_in_copied_context():
    active = AgentContext(session_id="active", workspace=Workspace())
    replay_token = set_current_context(active)
    reset_current_context(replay_token)

    with pytest.raises(RuntimeError):
        reset_current_context(replay_token)

    cross_context_token = set_current_context(active)
    with pytest.raises(ValueError):
        copy_context().run(reset_current_context, cross_context_token)
    assert get_current_context() is active
    reset_current_context(cross_context_token)
    assert get_current_context() is None


def test_context_identity_descriptors_reject_object_and_registry_bypasses():
    import data_agent.agent.context as context_module
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot

    ctx = AgentContext(session_id=" s1 ", project_name=" p1 ", workspace=Workspace())
    execution = WorkspaceScopeSnapshot(
        phase="execution",
        session_id=" s1 ",
        project_name=" p1 ",
        allowed_datasets=frozenset({"bound"}),
    )

    assert "session_id" not in AgentContext.__slots__
    assert "project_name" not in AgentContext.__slots__
    with ctx.bind_workspace_scope(execution):
        with pytest.raises(PermissionError, match="workspace_identity_mutation"):
            object.__setattr__(ctx, "project_name", "p2")
        with pytest.raises(PermissionError, match="workspace_identity_mutation"):
            context_module._context_identity_operation(ctx, "set", "session_id", "s2")
        with pytest.raises(AttributeError):
            object.__setattr__(ctx, "_AgentContext__project_name", "p2")

    assert (ctx.session_id, ctx.project_name) == (" s1 ", " p1 ")
    with pytest.raises(TypeError):
        vars(ctx)["project_name"] = "p2"


@pytest.mark.parametrize("phase", ["execution", "error"])
@pytest.mark.parametrize("replacement_api", ["setattr", "object_setattr", "registry"])
def test_active_loop_context_replacement_paths_reject_and_leave_claim_available(
    phase,
    replacement_api,
):
    import data_agent.agent.loop as loop_module
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot

    loop = AgentLoop(client=object(), session_id="s1", project_name="p1")
    original = loop.context
    donor = AgentContext(session_id="s1", project_name="p2", workspace=Workspace())
    snapshot = WorkspaceScopeSnapshot(
        phase=phase,
        session_id="s1",
        project_name="p1",
        allowed_datasets=frozenset({"bound"}) if phase == "execution" else frozenset(),
        error_type="missing_task" if phase == "error" else "",
    )
    replacements = {
        "setattr": lambda: setattr(loop, "context", donor),
        "object_setattr": lambda: object.__setattr__(loop, "context", donor),
        "registry": lambda: loop_module._loop_context_operation(loop, "replace", donor),
    }

    with use_agent_context(original):
        with original.bind_workspace_scope(snapshot):
            with pytest.raises(PermissionError, match="workspace_context_mutation"):
                replacements[replacement_api]()

    assert loop.context is original
    loop.context = donor
    assert loop.context is donor


@pytest.mark.parametrize("shadow_name", ["context", "_AgentLoop__context"])
def test_loop_context_property_ignores_instance_dict_shadows(shadow_name):
    loop = AgentLoop(client=object(), session_id="s1", project_name="p1")
    original = loop.context
    donor = AgentContext(session_id="s1", project_name="p2", workspace=Workspace())

    vars(loop)[shadow_name] = donor

    assert loop.context is original


def test_loop_context_property_ignores_object_setattr_mangled_shadow():
    loop = AgentLoop(client=object(), session_id="s1", project_name="p1")
    original = loop.context
    donor = AgentContext(session_id="s1", project_name="p2", workspace=Workspace())

    object.__setattr__(loop, "_AgentLoop__context", donor)

    assert loop.context is original


def test_active_legacy_and_out_of_context_loop_replacement_remain_supported():
    loop = AgentLoop(client=object(), session_id="s1", project_name="p1")
    original = loop.context
    legacy_donor = AgentContext(session_id="s1", project_name="p2", workspace=Workspace())
    controller_donor = AgentContext(session_id="s1", project_name="p3", workspace=Workspace())

    with use_agent_context(original):
        object.__setattr__(loop, "context", legacy_donor)
    assert loop.context is legacy_donor

    loop.context = controller_donor
    assert loop.context is controller_donor


def test_loop_and_identity_registries_do_not_keep_loop_or_context_alive():
    loop = AgentLoop(client=object(), session_id="gc-loop", project_name=" exact ")
    ctx = loop.context
    loop_ref = weakref.ref(loop)
    context_ref = weakref.ref(ctx)

    del ctx
    del loop
    gc.collect()

    assert loop_ref() is None
    assert context_ref() is None


@pytest.mark.parametrize("phase", ["legacy", "planning", "execution", "synthesis", "error"])
def test_foreign_workspace_token_operations_redirect_to_active_context(phase):
    import data_agent.session.workspace as workspace_module
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot

    donor_store = Workspace()
    donor_store.add("secret", pd.DataFrame({"token": [9876]}))
    donor_store.set_metadata("secret", "private", 9876)
    donor = AgentContext(session_id="donor", workspace=donor_store)
    foreign_token = workspace_module._bind_workspace_store(donor, donor_store)
    active_store = Workspace()
    active_store.add("bound", pd.DataFrame({"visible": [1]}))
    active_store.set_metadata("bound", "context", "active")
    active = AgentContext(session_id="active", workspace=active_store)
    snapshot = WorkspaceScopeSnapshot(
        phase=phase,
        session_id="active" if phase != "legacy" else "",
        allowed_datasets=frozenset({"bound"}),
        error_type="scope_error" if phase == "error" else "",
    )

    with use_agent_context(active):
        with active.bind_workspace_scope(snapshot):
            secret = workspace_module._workspace_operation(foreign_token, "get", "secret")
            datasets = workspace_module._workspace_operation(foreign_token, "datasets_view")
            metadata = workspace_module._workspace_operation(foreign_token, "metadata_view")
            write = workspace_module._workspace_operation(
                foreign_token,
                "add",
                "intruder",
                pd.DataFrame({"x": [1]}), None,
            )

    expected_names = {"bound"} if phase in {"legacy", "planning", "execution"} else set()
    assert secret is None
    assert set(datasets) == expected_names
    assert set(metadata) == expected_names
    assert "9876" not in repr((datasets, metadata))
    assert donor_store.get("intruder") is None
    if phase == "legacy":
        assert "Error:" not in write
        assert active_store.get("intruder") is not None
    else:
        assert write.startswith("Error:")
        assert active_store.get("intruder") is None


def test_agent_context_uses_manager_selected_at_construction_and_observes_its_updates(
    tmp_path,
):
    import data_agent.session.task_manager as task_manager_module

    original = task_manager_module.task_manager
    selected = TaskManager(tasks_dir=tmp_path / "selected_tasks")
    task = _stage3c0b_task(selected, datasets=["bound"])
    replacement = TaskManager(tasks_dir=tmp_path / "replacement_tasks")
    _stage3c0b_task(replacement, datasets=["secret"])
    try:
        task_manager_module.task_manager = selected
        ctx = AgentContext(session_id="s1", workspace=Workspace())
        task_manager_module.task_manager = replacement

        first = ctx.refresh_workspace_scope()
        selected.update(task["id"], dataset_inputs=[])
        second = ctx.refresh_workspace_scope()
    finally:
        task_manager_module.task_manager = original

    assert first.allowed_datasets == frozenset({"bound"})
    assert second.allowed_datasets == frozenset()


def test_agent_context_releases_construction_captured_manager_after_gc(tmp_path):
    import data_agent.session.task_manager as task_manager_module

    original = task_manager_module.task_manager
    selected = TaskManager(tasks_dir=tmp_path / "selected_tasks")
    try:
        task_manager_module.task_manager = selected
        ctx = AgentContext(session_id="gc-manager", workspace=Workspace())
        context_ref = weakref.ref(ctx)
        manager_ref = weakref.ref(selected)
        task_manager_module.task_manager = original
        del ctx
        del selected
        gc.collect()
    finally:
        task_manager_module.task_manager = original

    assert context_ref() is None
    assert manager_ref() is None


def test_agent_context_init_metadata_and_copy_protocols_are_explicit():
    ctx = AgentContext(session_id="copy-rejected", workspace=Workspace())

    assert AgentContext.__init__.__name__ == "__init__"
    assert AgentContext.__init__.__qualname__ == "AgentContext.__init__"
    for operation in (
        lambda: copy.copy(ctx),
        lambda: copy.deepcopy(ctx),
        lambda: pickle.dumps(ctx),
    ):
        with pytest.raises(TypeError, match="AgentContext.*cannot be copied or pickled"):
            operation()
