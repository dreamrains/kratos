"""Capability-domain hole (plan §7.8.3a, option A): the guard's own paired witnesses.

The negative case is the leak reproduced before the fix (a capability-less tool reading an ungranted dataset);
the positive case is the same reading tool once it declares the data surface. Both go through the real
Workspace scope guard, not a fixture predicate.
"""
import pandas as pd

from tests.test_trusted_publication_semantics import engine  # noqa: F401


def _register(registry, monkeypatch, name, *, capability):
    from data_agent.tools.registry import ToolDefinition
    definition = ToolDefinition(
        name=name,
        description='capability-domain witness',
        func=lambda **kwargs: 'REACHED',
        parameters={'type': 'object', 'properties': {'name': {'type': 'string'}}},
        capability=capability,
    )
    monkeypatch.setitem(registry._tools, name, definition)


def test_unclassified_tool_cannot_read_an_ungranted_dataset(engine, monkeypatch):
    from data_agent.agent.execution_scope import ensure_tool_allowed_for_scope
    from data_agent.tools.registry import registry
    loop, _ = engine
    loop.context.workspace.add('secret', pd.DataFrame({'token': [9876]}))
    _register(registry, monkeypatch, 'plain_unclassified', capability=None)
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    scope = WorkspaceScopeSnapshot(phase='execution', session_id=loop.session_id,
                                   project_name=loop.context.project_name or '',
                                   allowed_datasets=frozenset({'orders'}))
    result = ensure_tool_allowed_for_scope(registry, scope, 'plain_unclassified', {'name': 'secret'},
                                           frozenset(loop.context.workspace.list_datasets()))
    assert result.allowed is False
    assert result.error_type == 'tool_capability_undeclared', result


def test_declaring_the_data_surface_admits_the_same_tool_for_a_granted_dataset(engine, monkeypatch):
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot, ensure_tool_allowed_for_scope
    from data_agent.tools.registry import ToolCapability, registry
    loop, _ = engine
    _register(registry, monkeypatch, 'declared_reader', capability=ToolCapability(capability_id='data.read'))
    scope = WorkspaceScopeSnapshot(phase='execution', session_id=loop.session_id,
                                   project_name=loop.context.project_name or '',
                                   allowed_datasets=frozenset({'orders'}))
    granted = ensure_tool_allowed_for_scope(registry, scope, 'declared_reader', {'name': 'orders'},
                                            frozenset(loop.context.workspace.list_datasets()))
    assert granted.allowed is True, granted
    refused = ensure_tool_allowed_for_scope(registry, scope, 'declared_reader', {'name': 'not_granted'},
                                            frozenset(loop.context.workspace.list_datasets()))
    assert refused.allowed is False and refused.error_type == 'dataset_outside_request_scope', refused


def test_production_tools_are_all_admitted_under_a_bound_scope(engine):
    """No production tool is caught by the new default refusal (the leak fix must not narrow real surfaces)."""
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot, ensure_tool_allowed_for_scope
    from data_agent.tools.registry import registry
    loop, _ = engine
    scope = WorkspaceScopeSnapshot(phase='execution', session_id=loop.session_id,
                                   project_name=loop.context.project_name or '',
                                   allowed_datasets=frozenset({'orders'}))
    refused = []
    for name in sorted(registry._tools):
        arguments = {'name': 'orders'} if name in {'describe_dataset', 'export_data'} else {}
        result = ensure_tool_allowed_for_scope(registry, scope, name, arguments,
                                               frozenset(loop.context.workspace.list_datasets()))
        if not result.allowed and result.error_type == 'tool_capability_undeclared':
            refused.append(name)
    assert refused == [], refused