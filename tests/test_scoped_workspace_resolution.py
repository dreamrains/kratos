"""Immutable scope identities, ingress and public narrowing; task resolver retired."""
from dataclasses import FrozenInstanceError

import pandas as pd
import pytest

from data_agent.agent.context import AgentContext, use_agent_context
from data_agent.session.workspace import Workspace, workspace

from tests.support.scoped_context import _isolate_workspace_storage

def test_workspace_scope_snapshot_is_immutable_and_stably_fingerprinted():
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot

    first = WorkspaceScopeSnapshot(
        phase="execution",
        session_id="s1",
        project_name="p1",
        allowed_datasets=frozenset({"b", "a"}),
    )
    reordered = WorkspaceScopeSnapshot(
        phase="execution",
        session_id="s1",
        project_name="p1",
        allowed_datasets=frozenset({"a", "b"}),
    )

    assert first.fingerprint == reordered.fingerprint
    assert first.fingerprint.startswith("sha256:")
    with pytest.raises(FrozenInstanceError):
        first.phase = "legacy"


def test_fresh_no_plan_context_initializes_legacy_and_preserves_default_behavior(
    tmp_path,
    monkeypatch,
):
    import data_agent.session.workspace as workspace_module

    ownerless = workspace_module._bind_workspace_store(None, None)
    frame = pd.DataFrame({"value": [1]})
    workspace_module._workspace_operation(ownerless, "add", "legacy", frame, None)
    ctx = AgentContext(session_id="s1", workspace=Workspace())

    with use_agent_context(ctx):
        result = workspace_module._workspace_operation(ownerless, "get", "legacy")

    assert result is None
    assert ctx.workspace_scope.phase == "legacy"


def test_fresh_no_plan_context_can_bootstrap_planning_scope(tmp_path, monkeypatch):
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
        allowed_datasets=frozenset({"bound"}),
    )
    unsafe = [
        WorkspaceScopeSnapshot(),
        WorkspaceScopeSnapshot(
            phase="execution",
            session_id="s1",
            project_name="p1",
            allowed_datasets=frozenset({"bound", "secret"}),
        ),
        WorkspaceScopeSnapshot(
            phase="execution",
            session_id="other-session",
            project_name="p1",
            allowed_datasets=frozenset({"bound"}),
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
        allowed_datasets=frozenset({"bound"}),
    )
    with ctx.bind_workspace_scope(planning):
        with pytest.raises(PermissionError, match="workspace_scope_escalation"):
            with ctx.bind_workspace_scope(WorkspaceScopeSnapshot(
                phase="execution",
                session_id="s1",
                project_name="p1",
                allowed_datasets=frozenset({"bound"}),
            )):
                pass
