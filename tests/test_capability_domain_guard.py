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


def test_every_data_capable_production_tool_names_a_dataset_the_guard_can_check(engine):
    """The refusal is only sufficient because no production tool declares a data capability bare.

    A declared capability with no dataset argument would be admitted with nothing to validate,
    which is the same hole in a different shape. This pins the inventory so a future tool that
    declares ``data.*`` without naming its dataset fails here instead of silently reopening it.

    ``list_data`` and ``list_skills`` are the deliberate exceptions: both are catalogue readers
    whose job is to enumerate names, and ``list_data`` is special-cased in
    ``dataset_arguments_for_tool`` to return the visible names rather than an argument.
    """
    from data_agent.agent.execution_scope import _LEGACY_DATASET_ARGUMENTS, _DATASET_ARGUMENT_NAMES
    from data_agent.tools.registry import registry
    # The engine fixture is what populates the registry with the real production tools.
    catalogue_readers = {'list_data', 'list_skills'}
    bare = []
    for name, tool in sorted(registry._tools.items()):
        capability = getattr(tool, 'capability', None)
        capability_id = getattr(capability, 'capability_id', '') if capability else ''
        if not capability_id.startswith(('data.', 'analysis.')):
            continue
        if name in catalogue_readers:
            continue
        properties = (getattr(tool, 'parameters', {}) or {}).get('properties') or {}
        names = {key for key in properties if key in _DATASET_ARGUMENT_NAMES}
        names |= set(_LEGACY_DATASET_ARGUMENTS.get(name, ()))
        if not names:
            bare.append((name, capability_id))
    assert bare == [], bare