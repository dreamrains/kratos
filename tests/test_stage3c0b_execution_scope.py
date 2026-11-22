from __future__ import annotations
from tests.support.publication_runtime import kernel_request_frame,kernel_response

import json
from dataclasses import FrozenInstanceError

import pandas as pd
import pytest

from data_agent.agent.context import AgentContext, use_agent_context
from data_agent.agent.analysis_state import AnalysisSessionState, analysis_state_summary
from data_agent.agent.loop import AgentLoop
from data_agent.llm.client import Response, ToolCall
from data_agent.session.workspace import Workspace
from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
from tests.support.scoped_context import scoped_context
from tests.support.workspace_scope import authorize_scope,observe_probe
from data_agent.tools.registry import ToolCapability, ToolDefinition, ToolResult, registry


@pytest.fixture(autouse=True)
def _isolate_request_storage(tmp_path, monkeypatch):
    from data_agent.config import get_config

    # Scope cases reuse their session IDs; each case owns its immutable C14
    # originals and the workspace identity bound to that request.
    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    monkeypatch.setattr(cfg, "workspace_dir", tmp_path / "workspace")


def _install_tool(monkeypatch, name, func, parameters, capability):
    definition = ToolDefinition(
        name=name,
        description="test tool",
        func=func,
        parameters=parameters,
        capability=capability,
    )
    monkeypatch.setitem(registry._tools, name, definition)
    if capability is not None:
        monkeypatch.setitem(registry._capabilities, name, capability)


    observe_probe(monkeypatch,name)










def test_execution_scope_is_immutable_and_has_independent_sets():
    from data_agent.agent.execution_scope import ExecutionScope

    first = ExecutionScope(active=False)
    second = ExecutionScope(active=False)

    assert first.allowed_datasets is not second.allowed_datasets
    with pytest.raises(FrozenInstanceError):
        first.active = True


def test_dataset_guard_blocks_unbound_dataset_and_allows_bound_dataset(tmp_path):
    from data_agent.agent.execution_scope import ensure_dataset_for_snapshot

    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(['banner']))

    blocked = ensure_dataset_for_snapshot(snapshot, dataset="iap")
    allowed = ensure_dataset_for_snapshot(snapshot, dataset=" banner ")

    assert blocked.allowed is False
    assert blocked.error_type == "dataset_outside_request_scope"
    assert allowed.allowed is True


def test_run_python_get_dataset_cannot_read_unbound_dataset(tmp_path, monkeypatch):
    import data_agent.tools.sandbox as sandbox

    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(["banner"]))
    ws = Workspace()
    ws.add("banner", pd.DataFrame({"value": [1]}))
    ws.add("iap", pd.DataFrame({"secret": [9876]}))
    monkeypatch.setattr(sandbox, "workspace", ws)
    ctx = AgentContext(session_id="s1", workspace=ws)

    with scoped_context(ctx, datasets=["banner"]):
        payload = json.loads(sandbox.run_python("result={'value':int(get_dataset('iap')['secret'].iloc[0])}",inputs=['iap'],outputs=[{'key':'value','kind':'measurement'}]))

    assert "dataset_outside_request_scope" in payload.get("result", "")
    assert "9876" not in payload.get("result", "")


def test_run_python_cannot_read_without_an_allowed_source(tmp_path, monkeypatch):
    import data_agent.tools.sandbox as sandbox

    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset([]))
    ws = Workspace()
    ws.add("banner", pd.DataFrame({"secret": [9876]}))
    monkeypatch.setattr(sandbox, "workspace", ws)
    ctx = AgentContext(session_id="s1", workspace=ws)

    with scoped_context(ctx, datasets=[]):
        payload = json.loads(sandbox.run_python("result={'value':int(get_dataset('banner')['secret'].iloc[0])}",inputs=['banner'],outputs=[{'key':'value','kind':'measurement'}]))

    assert "dataset_outside_request_scope" in payload.get("result", "")
    assert "9876" not in payload.get("result", "")


def test_run_python_keeps_independently_allowed_reads_working(tmp_path, monkeypatch):
    import data_agent.tools.sandbox as sandbox

    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(["banner"]))
    ws = Workspace()
    ws.add("banner", pd.DataFrame({"value": [42]}))
    ws.add("iap", pd.DataFrame({"value": [84]}))

    with scoped_context(AgentContext(session_id="s1", workspace=ws), datasets=["banner"]):
        allowed = json.loads(sandbox.run_python("result={'value':int(get_dataset('banner')['value'].iloc[0])}",inputs=['banner'],outputs=[{'key':'value','kind':'measurement'}]))
    with scoped_context(AgentContext(session_id="legacy", workspace=ws), datasets=["iap"]):
        inactive = json.loads(sandbox.run_python("result={'value':int(get_dataset('iap')['value'].iloc[0])}",inputs=['iap'],outputs=[{'key':'value','kind':'measurement'}]))

    assert allowed["result_data"] == {"value":42}
    assert allowed["dataset_reads"] == ["banner"]
    assert allowed["dataset_read_identities"]["banner"]["version_id"]
    assert inactive["result_data"] == {"value":84}
    assert inactive["dataset_reads"] == ["iap"]
    assert "list_datasets" not in sandbox._build_safe_globals()
    assert "get_metadata" not in sandbox._build_safe_globals()


def test_interpret_dataset_does_not_scan_unbound_datasets(tmp_path, monkeypatch):
    import data_agent.tools.data_understand as data_understand

    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(["banner"]))
    ws = Workspace()
    ws.add("banner", pd.DataFrame({"user_id": [1, 2], "value": [10, 20]}))
    ws.add("iap", pd.DataFrame({"user_id": [1, 2], "secret": [9876, 9877]}))
    monkeypatch.setattr(data_understand, "workspace", ws)
    monkeypatch.setattr("data_agent.tools._utils.workspace", ws)

    with scoped_context(AgentContext(session_id="s1", workspace=ws), datasets=["banner"]):
        result = data_understand.interpret_dataset("banner")

    assert isinstance(result, ToolResult)
    assert result.data is not None
    assert result.data.get("cross_dataset_hints", []) == []
    assert "iap" not in result.summary


def test_interpret_dataset_rejects_before_inspecting_an_unallowed_source(tmp_path, monkeypatch):
    import data_agent.tools.data_understand as data_understand

    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset([]))
    ws = Workspace()
    ws.add("banner", pd.DataFrame({"secret": [9876]}))
    monkeypatch.setattr(data_understand, "workspace", ws)
    monkeypatch.setattr("data_agent.tools._utils.workspace", ws)
    inspected = []
    monkeypatch.setattr(
        data_understand,
        "_classify_columns",
        lambda df: inspected.append(df) or {},
    )

    with scoped_context(AgentContext(session_id="s1", workspace=ws), datasets=[]):
        result = data_understand.interpret_dataset("banner")

    payload = json.loads(result)
    assert payload["error_type"] == "dataset_outside_request_scope"
    assert inspected == []


def test_interpret_dataset_keeps_relationships_within_allowed_scope(tmp_path, monkeypatch):
    import data_agent.tools.data_understand as data_understand

    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(["banner", "iap"]))
    ws = Workspace()
    ws.add("banner", pd.DataFrame({"user_id": [1, 2], "value": [10, 20]}))
    ws.add("iap", pd.DataFrame({"user_id": [1, 2], "value": [30, 40]}))
    monkeypatch.setattr(data_understand, "workspace", ws)
    monkeypatch.setattr("data_agent.tools._utils.workspace", ws)

    with scoped_context(AgentContext(session_id="s1", workspace=ws), datasets=["banner", "iap"]):
        result = data_understand.interpret_dataset("banner")

    assert isinstance(result, ToolResult)
    assert result.data is not None
    assert any(
        hint["other_dataset"] == "iap"
        for hint in result.data.get("cross_dataset_hints", [])
    )


def test_single_tool_guard_blocks_before_registry_execution(tmp_path, monkeypatch):
    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(['banner']))
    called = []
    capability = ToolCapability("data.test_read", category="data_view")
    _install_tool(
        monkeypatch,
        "scope_test_read",
        lambda name: called.append(name) or "executed",
        {"type": "object", "properties": {"name": {"type": "string"}}},
        capability,
    )
    loop = AgentLoop(client=object(), session_id="s1")
    tc = ToolCall(id="tc_single", name="scope_test_read", arguments={"name": "iap"})

    for source_name in ['banner']:
        if not loop.context.workspace._publication_dataset_exists(source_name):loop.context.workspace.add(source_name,pd.DataFrame({'scope_input':[1]}))
    authorize_scope(loop,datasets=['banner'])
    assert "dataset_outside_request_scope" in loop._current_execution_scope_guard(tc.name,dict(tc.arguments))
    result = loop._invoke_tool(tc,0,kernel_request_frame(loop,[(tc).name]));events=result

    assert not any(e["type"]=="error" for e in result)
    assert called == []
    payload = next(e["issue"] for e in events if e["type"]=="tool_issue")
    assert payload["code"] == "execution_not_authorized"


def test_streaming_tool_guard_blocks_before_registry_execution(tmp_path, monkeypatch):
    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(['banner']))
    called = []
    capability = ToolCapability("data.test_stream_read", category="data_view")
    _install_tool(
        monkeypatch,
        "scope_test_stream_read",
        lambda name: called.append(name) or "executed",
        {"type": "object", "properties": {"name": {"type": "string"}}},
        capability,
    )
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.analysis_state = None
    tc = ToolCall(id="tc_stream", name="scope_test_stream_read", arguments={"name": "iap"})

    for source_name in ['banner']:
        if not loop.context.workspace._publication_dataset_exists(source_name):loop.context.workspace.add(source_name,pd.DataFrame({'scope_input':[1]}))
    authorize_scope(loop,datasets=['banner'])
    assert "dataset_outside_request_scope" in loop._current_execution_scope_guard(tc.name,dict(tc.arguments))
    events=list(loop._process_tool_calls(kernel_response(loop,[tc]), round_num=1))

    assert called == []
    payload = next(e["issue"] for e in events if e["type"]=="tool_issue")
    assert payload["code"] == "execution_not_authorized"


def test_parallel_guard_validates_every_dataset_argument(tmp_path, monkeypatch):
    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(["banner"]))
    called = []
    capability = ToolCapability("analysis.test_compare", category="relationship")
    _install_tool(
        monkeypatch,
        "scope_test_compare",
        lambda left, right: called.append((left, right)) or "executed",
        {
            "type": "object",
            "properties": {
                "left": {"type": "string"},
                "right": {"type": "string"},
            },
        },
        capability,
    )
    loop = AgentLoop(client=object(), session_id="s1")
    calls = [
        ToolCall(
            id="tc_parallel_1",
            name="scope_test_compare",
            arguments={"left": "banner", "right": "iap"},
        ),
        ToolCall(
            id="tc_parallel_2",
            name="scope_test_compare",
            arguments={"left": "banner", "right": "banner"},
        ),
    ]

    for source_name in ["banner"]:
        if not loop.context.workspace._publication_dataset_exists(source_name):loop.context.workspace.add(source_name,pd.DataFrame({'scope_input':[1]}))
    authorize_scope(loop,datasets=["banner"])
    assert "dataset_outside_request_scope" in loop._current_execution_scope_guard(calls[0].name,dict(calls[0].arguments))
    events = list(loop._process_tool_calls(kernel_response(loop,calls),round_num=1))
    outputs={m['tool_call_id']:m['content'] for m in loop.messages if m.get('role')=='tool' and m.get('name')!='tool_search'}

    assert called == [("banner", "banner")]
    assert next(e["issue"]["code"] for e in events if e["type"]=="tool_issue" and e["tool_call_id"]=="tc_parallel_1") == "execution_not_authorized"
    assert outputs['tc_parallel_2'] == "executed"
    assert len([e for e in events if e['type']=='tool_result'])==2


def test_tool_guard_checks_all_references_even_when_first_is_blocked(tmp_path, monkeypatch):
    import data_agent.agent.execution_scope as execution_scope

    capability = ToolCapability("analysis.test_compare", category="relationship")
    _install_tool(
        monkeypatch,
        "scope_test_all_references",
        lambda left, right: "unused",
        {
            "type": "object",
            "properties": {
                "left": {"type": "string"},
                "right": {"type": "string"},
            },
        },
        capability,
    )
    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(["banner"]))

    from types import SimpleNamespace
    visited=[]
    class Names(frozenset):
        def __contains__(self,name):
            visited.append(name)
            return super().__contains__(name)
    observed=SimpleNamespace(active=True,error_type='',allowed_datasets=Names(['banner']))
    result=execution_scope.ensure_tool_allowed_for_scope(registry,observed,'scope_test_all_references',
        {'left':'iap','right':'banner'})
    assert not result.allowed and result.error_type=='dataset_outside_request_scope'
    assert visited==['iap','banner']


def test_legacy_native_dataset_reader_is_classified_without_capability(monkeypatch):
    from data_agent.agent.execution_scope import dataset_arguments_for_tool

    _install_tool(
        monkeypatch,
        "interpret_dataset",
        lambda name: "unused",
        {"type": "object", "properties": {"name": {"type": "string"}}},
        None,
    )

    assert dataset_arguments_for_tool(registry, "interpret_dataset", {"name": "iap"}) == ["iap"]


def test_unrelated_tool_with_name_argument_is_not_falsely_guarded(tmp_path, monkeypatch):
    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(['banner']))
    called = []
    capability = ToolCapability("workflow.rename", category="workflow")
    _install_tool(
        monkeypatch,
        "scope_test_rename",
        lambda name: called.append(name) or "renamed",
        {"type": "object", "properties": {"name": {"type": "string"}}},
        capability,
    )
    loop = AgentLoop(client=object(), session_id="s1")
    tc = ToolCall(id="tc_rename", name="scope_test_rename", arguments={"name": "iap"})

    for source_name in ['banner']:
        if not loop.context.workspace._publication_dataset_exists(source_name):loop.context.workspace.add(source_name,pd.DataFrame({'scope_input':[1]}))
    authorize_scope(loop,datasets=['banner'])
    loop._invoke_tool(tc,0,kernel_request_frame(loop,[(tc).name]))

    assert called == ["iap"]
    assert loop.messages[-1]["content"] == "renamed"


@pytest.mark.parametrize(
    ("tool_name", "arguments"),
    [
        ("create_chart", {"chart_type": "bar", "data": "iap"}),
        (
            "export_data",
            {"name": "iap", "path": "data/iap.csv"},
        ),
    ],
)
def test_real_dataset_output_tools_block_unbound_datasets(
    tmp_path,
    monkeypatch,
    tool_name,
    arguments,
):
    from data_agent.tools import data_io, visualization  # noqa: F401

    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(['banner']))
    executed = []
    monkeypatch.setattr(
        registry,
        "execute",
        lambda name, params: executed.append((name, params)) or ToolResult(summary="executed"),
    )
    loop = AgentLoop(client=object(), session_id="s1")
    tc = ToolCall(id=f"tc_{tool_name}", name=tool_name, arguments=arguments)

    for source_name in ['banner']:
        if not loop.context.workspace._publication_dataset_exists(source_name):loop.context.workspace.add(source_name,pd.DataFrame({'scope_input':[1]}))
    authorize_scope(loop,datasets=['banner'])
    guard=loop._current_execution_scope_guard(tc.name,tc.arguments)
    assert json.loads(guard)['error_type']=='dataset_outside_request_scope'
    events=loop._invoke_tool(tc,0,kernel_request_frame(loop,[tc.name]))
    assert executed==[]
    # Both real producers require a current business before dispatch. The
    # independent guard above still owns the out-of-scope dataset rejection.
    assert next(e['issue']['code'] for e in events if e['type']=='tool_issue')=='execution_not_authorized'



def test_create_chart_without_dataset_is_forced_to_unique_current_scope_dataset(
    tmp_path,
    monkeypatch,
):
    from data_agent.tools import visualization  # noqa: F401

    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(["banner"]))
    loop = AgentLoop(client=object(), session_id="s1")
    loop._AgentLoop__context_operation('bind_dispatch',snapshot)
    loop.context.workspace.add("banner", pd.DataFrame({"x": [1]}))
    arguments = {"chart_type": "bar"}

    with scoped_context(loop.context, datasets=["banner"]):
        error = loop._current_execution_scope_guard("create_chart", arguments)

    assert error == ""
    assert arguments["data"] == "banner"


@pytest.mark.parametrize("datasets", [[], ["banner", "iap"]])
def test_create_chart_auto_read_fails_closed_without_unique_scope_dataset(
    tmp_path,
    monkeypatch,
    datasets,
):
    from data_agent.tools import visualization  # noqa: F401

    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(datasets))
    loop = AgentLoop(client=object(), session_id="s1")
    loop._AgentLoop__context_operation('bind_dispatch',snapshot)
    arguments = {"chart_type": "bar"}

    error = loop._current_execution_scope_guard("create_chart", arguments)

    assert json.loads(error)["error_type"] == "dataset_scope_requires_unique_dataset"
    assert "data" not in arguments


def test_create_chart_cannot_fall_back_when_scoped_dataset_is_unavailable(
    tmp_path,
    monkeypatch,
):
    from data_agent.tools import visualization  # noqa: F401

    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(["banner"]))
    loop = AgentLoop(client=object(), session_id="s1")
    loop._AgentLoop__context_operation('bind_dispatch',snapshot)
    loop.context.workspace.add("iap", pd.DataFrame({"x": [1]}))

    with scoped_context(loop.context, datasets=["banner"]):
        error = loop._current_execution_scope_guard(
            "create_chart",
            {"chart_type": "bar", "data": "banner"},
        )

    assert json.loads(error)["error_type"] == "current_request_dataset_unavailable"


def test_streaming_create_chart_cannot_auto_read_without_an_allowed_source(tmp_path, monkeypatch):
    from data_agent.tools import visualization  # noqa: F401

    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset([]))
    executed = []
    monkeypatch.setattr(
        registry,
        "execute",
        lambda name, params: executed.append((name, params)) or ToolResult(summary="executed"),
    )
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.analysis_state = None
    tc = ToolCall(id="tc_chart_synthesis", name="create_chart", arguments={"chart_type": "bar"})

    for source_name in []:
        if not loop.context.workspace._publication_dataset_exists(source_name):loop.context.workspace.add(source_name,pd.DataFrame({'scope_input':[1]}))
    authorize_scope(loop,datasets=[])
    events=list(loop._process_tool_calls(kernel_response(loop,[tc]), round_num=1))

    assert executed == []
    payload = next(e["issue"] for e in events if e["type"]=="tool_issue")
    assert payload["code"] == "dataset_scope_requires_unique_dataset"













def test_snapshot_tool_guard_is_pure_and_does_not_resolve_manager_or_workspace(monkeypatch):
    import data_agent.agent.execution_scope as execution_scope
    import data_agent.session.workspace as workspace_module

    snapshot = execution_scope.WorkspaceScopeSnapshot(
        phase="execution",
        session_id="s1",
        allowed_datasets=frozenset({"bound"}),
    )
    monkeypatch.setattr(
        execution_scope,
        "current_context_execution_scope",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("manager accessed")),
    )
    monkeypatch.setattr(
        workspace_module.workspace,
        "list_datasets",
        lambda: (_ for _ in ()).throw(AssertionError("workspace accessed")),
    )

    result = execution_scope.ensure_tool_allowed_for_scope(
        registry,
        snapshot,
        "create_chart",
        {"data": "bound"},
    )

    assert result.allowed is True


def test_dataset_argument_format_is_tool_declared_and_each_source_is_guarded(tmp_path, monkeypatch):
    from data_agent.agent.execution_scope import dataset_arguments_for_tool, ensure_dataset_for_snapshot
    snapshot=WorkspaceScopeSnapshot(phase='execution',session_id='s1',allowed_datasets=frozenset(["a", "b"]))
    capability = ToolCapability("analysis.multi", input_contract={"dataset_argument_separators": {"datasets": ","}})
    _install_tool(monkeypatch, "declared_multi", lambda datasets: "unused",
        {"type": "object", "properties": {"datasets": {"type": "string"}}}, capability)
    names = dataset_arguments_for_tool(registry, "declared_multi", {"datasets": "a, b, foreign"})
    assert names == ["a", "b", "foreign"]
    assert [ensure_dataset_for_snapshot(snapshot, dataset=n).allowed for n in names] == [True, True, False]
    capability.input_contract = {}
    assert dataset_arguments_for_tool(registry, "declared_multi", {"datasets": "a,b"}) == ["a,b"]
