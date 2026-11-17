"""Workspace scope resolution, plan state, and authoritative scope transitions."""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pandas as pd
import pytest

from data_agent.agent.context import AgentContext, use_agent_context
from data_agent.session.task_manager import TaskManager
from data_agent.session.workspace import Workspace, workspace

from tests.support.workspace_scope import (
    _bind_manager,
    _isolate_global_task_manager,
    _stage3c0b_task,
    _terminal_fixture,
)


def test_workspace_scope_snapshot_is_immutable_and_stably_fingerprinted():
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot

    first = WorkspaceScopeSnapshot(
        phase="execution",
        session_id="s1",
        project_name="p1",
        plan_id="plan_1",
        task_id=7,
        step_id="step_1",
        allowed_datasets=frozenset({"b", "a"}),
        dataset_contract_ids=frozenset({"contract_1"}),
    )
    reordered = WorkspaceScopeSnapshot(
        phase="execution",
        session_id="s1",
        project_name="p1",
        plan_id="plan_1",
        task_id=7,
        step_id="step_1",
        allowed_datasets=frozenset({"a", "b"}),
        dataset_contract_ids=frozenset({"contract_1"}),
    )

    assert first.fingerprint == reordered.fingerprint
    assert first.fingerprint.startswith("sha256:")
    with pytest.raises(FrozenInstanceError):
        first.phase = "legacy"


def test_resolver_uses_exact_blank_inbox_scope_and_active_plan(tmp_path):
    from data_agent.agent.execution_scope import resolve_workspace_scope

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    inbox = _stage3c0b_task(manager, datasets=["inbox"])
    _stage3c0b_task(manager, project_name="p1", datasets=["project"])

    scope = resolve_workspace_scope(manager, "s1", "")

    assert scope.task_id == inbox["id"]
    assert scope.project_name == ""
    assert scope.allowed_datasets == frozenset({"inbox"})


def test_resolver_preserves_exact_nonblank_session_and_project_identity(tmp_path):
    from data_agent.agent.execution_scope import resolve_workspace_scope

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    task = _stage3c0b_task(
        manager,
        session_id=" session  one ",
        project_name="Project  Alpha",
        datasets=["bound"],
    )

    scope = resolve_workspace_scope(manager, " session  one ", "Project  Alpha")

    assert scope.session_id == " session  one "
    assert scope.project_name == "Project  Alpha"
    assert scope.task_id == task["id"]


def test_active_stage3c0b_plan_without_current_task_fails_closed(tmp_path):
    from data_agent.agent.execution_scope import resolve_workspace_scope

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    task = _stage3c0b_task(manager, status="pending")

    scope = resolve_workspace_scope(manager, "s1", "")

    assert scope.plan_id == manager.get_active_plan_id("s1", "")
    assert scope.phase == "error"
    assert scope.task_id == 0
    assert scope.error_type == "stage3c0b_current_task_missing"
    assert task["id"]


def test_completed_stage3c0b_plan_stays_scoped_until_publication_closes_it(tmp_path):
    from data_agent.agent.execution_scope import resolve_workspace_scope

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    task = _stage3c0b_task(manager, status="in_progress")
    _terminal_fixture(manager,task["id"])

    scope = resolve_workspace_scope(manager, "s1", "")

    assert scope.phase == "synthesis"
    assert scope.error_type == ""
    assert scope.task_id == task["id"]
    assert scope.plan_id == task["plan_id"]
    manager.close_open_tasks_for_publication(session_id="s1")
    assert resolve_workspace_scope(manager, "s1", "").phase == "synthesis"


def test_completed_plan_synthesis_does_not_expand_to_other_step_datasets(tmp_path):
    from data_agent.agent.execution_scope import resolve_workspace_scope

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    first = _stage3c0b_task(manager, datasets=["dataset_a"])
    second = manager.create(
        "other step", session_id="s1", plan_id=first["plan_id"],
        analysis_plan_id="analysis_plan_1", step_id="step_2",
        dataset_inputs=["dataset_b"], dataset_contract_ids=["contract_b"],
    )
    _terminal_fixture(manager,first["id"])
    _terminal_fixture(manager,second["id"])

    scope = resolve_workspace_scope(manager, "s1", "")
    assert scope.phase == "synthesis"
    assert scope.allowed_datasets == frozenset()
    assert scope.dataset_contract_ids == frozenset()


def test_active_analysis_plan_without_task_records_fails_closed(tmp_path):
    from data_agent.agent.execution_scope import resolve_workspace_scope

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    plan = manager.create_plan(session_id="s1", source="analysis_plan")

    scope = resolve_workspace_scope(manager, "s1", "")

    assert scope.plan_id == plan["id"]
    assert scope.phase == "error"
    assert scope.error_type == "stage3c0b_current_task_missing"


def test_active_plan_without_task_records_fails_closed_conservatively(tmp_path):
    from data_agent.agent.execution_scope import resolve_workspace_scope

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    manager.create_plan(session_id="s1", source="user_replan")

    scope = resolve_workspace_scope(manager, "s1", "")

    assert scope.phase == "error"
    assert scope.error_type == "stage3c0b_current_task_missing"


def test_task_manager_does_not_introduce_active_plan_provenance_sidecar(tmp_path):
    manager = TaskManager(tasks_dir=tmp_path / "tasks")

    manager.create_plan(session_id="s1", source="analysis_plan")

    assert not (tmp_path / "tasks" / "active_plan_sources.json").exists()
    assert not hasattr(manager, "get_active_plan_source")


def test_fresh_no_plan_context_initializes_legacy_and_preserves_default_behavior(
    tmp_path,
    monkeypatch,
):
    import data_agent.session.workspace as workspace_module

    _bind_manager(monkeypatch, TaskManager(tasks_dir=tmp_path / "tasks"))
    ownerless = workspace_module._bind_workspace_store(None, None)
    frame = pd.DataFrame({"value": [1]})
    workspace_module._workspace_operation(ownerless, "add", "legacy", frame, None)
    ctx = AgentContext(session_id="s1", workspace=Workspace())

    with use_agent_context(ctx):
        result = workspace_module._workspace_operation(ownerless, "get", "legacy")

    assert result is None
    assert ctx.workspace_scope.phase == "legacy"


def test_fresh_no_plan_context_can_bootstrap_planning_scope(tmp_path, monkeypatch):
    _bind_manager(monkeypatch, TaskManager(tasks_dir=tmp_path / "tasks"))
    store = Workspace()
    store.add("orders", pd.DataFrame({"order_id": [1], "amount": [10]}))
    ctx = AgentContext(session_id="s1", workspace=store)
    assert ctx.workspace_scope is None

    with use_agent_context(ctx):
        with ctx.planning_workspace_scope(["orders"]):
            assert ctx.workspace_scope.phase == "planning"
            assert workspace.planning_schema("orders") == ["order_id", "amount"]

    assert ctx.workspace_scope.phase == "legacy"


def test_scope_binding_rejects_legacy_expansion_identity_change_and_phase_relaxation():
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
        dataset_contract_ids=frozenset({"contract_1"}),
    )
    unsafe = [
        WorkspaceScopeSnapshot(),
        WorkspaceScopeSnapshot(
            phase="execution",
            session_id="s1",
            project_name="p1",
            plan_id="plan_1",
            task_id=7,
            step_id="step_1",
            allowed_datasets=frozenset({"bound", "secret"}),
            dataset_contract_ids=frozenset({"contract_1"}),
        ),
        WorkspaceScopeSnapshot(
            phase="execution",
            session_id="other-session",
            project_name="p1",
            plan_id="plan_1",
            task_id=7,
            step_id="step_1",
            allowed_datasets=frozenset({"bound"}),
            dataset_contract_ids=frozenset({"contract_1"}),
        ),
    ]

    with ctx.bind_workspace_scope(execution):
        for forged in unsafe:
            with pytest.raises(PermissionError, match="workspace_scope_escalation"):
                with ctx.bind_workspace_scope(forged):
                    pass

    planning = WorkspaceScopeSnapshot(
        phase="planning",
        session_id="s1",
        project_name="p1",
        plan_id="plan_1",
        allowed_datasets=frozenset({"bound"}),
    )
    with ctx.bind_workspace_scope(planning):
        with pytest.raises(PermissionError, match="workspace_scope_escalation"):
            with ctx.bind_workspace_scope(WorkspaceScopeSnapshot(
                phase="execution",
                session_id="s1",
                project_name="p1",
                plan_id="plan_1",
                allowed_datasets=frozenset({"bound"}),
            )):
                pass


def test_public_refresh_rejects_legacy_downgrade_from_execution(tmp_path, monkeypatch):
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot

    _bind_manager(monkeypatch, TaskManager(tasks_dir=tmp_path / "tasks"))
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
        with pytest.raises(PermissionError, match="workspace_scope_escalation"):
            ctx.refresh_workspace_scope()


def test_public_refresh_rejects_resolver_dataset_expansion(tmp_path, monkeypatch):
    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _stage3c0b_task(manager, datasets=["a", "b"])
    _bind_manager(monkeypatch, manager)
    ctx = AgentContext(session_id="s1", project_name="", workspace=Workspace())

    full_scope = ctx.refresh_workspace_scope()
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    subset = WorkspaceScopeSnapshot(
        phase=full_scope.phase,
        session_id=full_scope.session_id,
        project_name=full_scope.project_name,
        plan_id=full_scope.plan_id,
        task_id=full_scope.task_id,
        step_id=full_scope.step_id,
        allowed_datasets=frozenset({"a"}),
        dataset_contract_ids=full_scope.dataset_contract_ids,
        combination_mode=full_scope.combination_mode,
    )

    with ctx.bind_workspace_scope(subset):
        with pytest.raises(PermissionError, match="workspace_scope_escalation"):
            ctx.refresh_workspace_scope()


def test_legacy_refresh_initializes_execution_and_exact_refresh_is_noop(tmp_path, monkeypatch):
    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _stage3c0b_task(manager, project_name="p1", datasets=["bound"])
    _bind_manager(monkeypatch, manager)
    ctx = AgentContext(session_id="s1", project_name="p1", workspace=Workspace())

    initial = ctx.refresh_workspace_scope()
    repeated = ctx.refresh_workspace_scope()

    assert initial.phase == "execution"
    assert repeated == initial
