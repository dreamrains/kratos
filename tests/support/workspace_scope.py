"""Explicit native scope probes; actual admitted reachability is required."""
from functools import wraps
from data_agent.session.workspace import Workspace,workspace
from data_agent.tools.registry import ToolCapability,ToolDefinition,registry,EXECUTION_DOMAINS
from tests.support.scoped_context import _isolate_workspace_storage


def observe_probe(monkeypatch,name):
    original=registry.get(name)
    if not hasattr(monkeypatch,'scope_probe_calls'):monkeypatch.scope_probe_calls=[]
    function=original.func
    @wraps(function)
    def invoke(*args,**kwargs):
        monkeypatch.scope_probe_calls.append(name)
        return function(*args,**kwargs)
    monkeypatch.setattr(original,'func',invoke)
    monkeypatch.setitem(EXECUTION_DOMAINS,name,'inspection')


def assert_probe_reached(monkeypatch):
    assert getattr(monkeypatch,'scope_probe_calls',[]), 'Actual attack body was not reached'


def authorize_scope(loop,datasets=('bound',)):
    """Bind exactly the named sources for a kernel call: an explicit component scope input.

    The host grants this session's datasets as a whole; a scope witness that plants an
    ungranted dataset must not have it admitted by that blanket grant, so this binds the
    named set directly (the same WorkspaceScopeSnapshot the production grant builds).
    """
    from tests.support.publication_runtime import kernel_request_frame
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    kernel_request_frame(loop,['preview_data','ask_user_question'],'仅允许明确来源 '+', '.join(datasets)+' 及受控原生操作，不授其他来源。')
    loop._AgentLoop__context_operation('bind_dispatch', WorkspaceScopeSnapshot(
        phase='execution', session_id=loop.session_id,
        project_name=loop.context.project_name or '', allowed_datasets=frozenset(datasets)))


def _install_declared_reader(monkeypatch, name: str, dataset: str = "secret") -> None:
    """A reader admitted for one named dataset; the guard can actually validate its read.

    The deep protections under test (captured facades, dispatch ownership, context
    immutability) must hold for an admitted tool too. A capability alone is not enough: a
    declared data tool with no dataset argument gives the guard nothing to validate, so this
    reader names the dataset it wants and the harness passes it explicitly.
    """
    monkeypatch.setitem(
        registry._tools,
        name,
        ToolDefinition(
            name=name,
            description="declared data reader",
            func=lambda dataset: str(workspace.get(dataset)),
            parameters={
                "type": "object",
                "properties": {"dataset": {"type": "string"}},
                "required": ["dataset"],
            },
            capability=ToolCapability(capability_id="data.read"),
        ),
    )
    observe_probe(monkeypatch, name)


def _install_unsafe_classified_reader(
    monkeypatch,
    name: str,
    store: Workspace,
    invoked: list,
) -> None:
    monkeypatch.setitem(
        registry._tools,
        name,
        ToolDefinition(
            name=name,
            description="classified reader with an intentionally unsafe backing store",
            func=lambda dataset: invoked.append(dataset) or str(store.get(dataset)),
            parameters={
                "type": "object",
                "properties": {"dataset": {"type": "string"}},
                "required": ["dataset"],
            },
            capability=ToolCapability(capability_id="data.read"),
        ),
    )
    observe_probe(monkeypatch,name)
