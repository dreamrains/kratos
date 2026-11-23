"""Component scope inputs; normal execution tests use the real C14 owner."""
from contextlib import contextmanager

import pytest

from data_agent.agent.context import use_agent_context
from data_agent.agent.execution_scope import WorkspaceScopeSnapshot


@pytest.fixture(autouse=True)
def _isolate_workspace_storage(tmp_path, monkeypatch):
    from data_agent.config import get_config
    cfg=get_config()
    monkeypatch.setattr(cfg,'sessions_dir',tmp_path/'sessions')
    monkeypatch.setattr(cfg,'workspace_dir',tmp_path/'workspace')


@contextmanager
def scoped_context(context, *, datasets=('bound',), phase='execution'):
    snapshot=WorkspaceScopeSnapshot(phase=phase,session_id=context.session_id,
        project_name=context.project_name or '',allowed_datasets=frozenset(datasets),
        error_type='scope_error' if phase=='error' else '')
    from data_agent.agent.context import _claim_authoritative_scope_controller
    # This is an explicit component scope input, never a model/C14 witness.
    current = context.workspace_scope or context.refresh_workspace_scope()
    if current == snapshot:
        with use_agent_context(context):
            yield context
        return
    _, _, _, bind = _claim_authoritative_scope_controller(context)
    bind(snapshot)
    try:
        with use_agent_context(context):
            yield context
    finally:
        bind(current)
