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


def test_fresh_context_has_no_default_dataset_grant(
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
    assert ctx.workspace_scope.phase == "idle"


def test_fresh_context_cannot_create_a_read_grant_from_a_snapshot(tmp_path, monkeypatch):
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    store = Workspace()
    store.add("orders", pd.DataFrame({"order_id": [1], "amount": [10]}))
    ctx = AgentContext(session_id="s1", workspace=store)
    with use_agent_context(ctx):
        assert workspace.get('orders') is None
        assert workspace.list_datasets() == {}
        with pytest.raises(PermissionError, match='workspace_scope_escalation'):
            with ctx.bind_workspace_scope(WorkspaceScopeSnapshot(
                    phase='execution', session_id='s1', allowed_datasets=frozenset({'orders'}))):
                pass
        assert workspace.get('orders') is None
    pd.testing.assert_frame_equal(store.get('orders'), pd.DataFrame({'order_id':[1], 'amount':[10]}))


def test_scope_binding_rejects_expansion_identity_change_and_phase_relaxation():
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

    from tests.support.scoped_context import scoped_context
    with scoped_context(ctx, datasets=["bound"]):
        for forged in unsafe:
            with pytest.raises(PermissionError, match="workspace_scope_escalation"):
                with ctx.bind_workspace_scope(forged):
                    pass

    failed = AgentContext(session_id='s2', workspace=Workspace())
    with scoped_context(failed, datasets=[], phase='error'):
        with pytest.raises(PermissionError, match="workspace_scope_escalation"):
            with failed.bind_workspace_scope(WorkspaceScopeSnapshot(
                    phase='execution', session_id='s2', allowed_datasets=frozenset({'bound'}))):
                pass
