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
from data_agent.session.task_manager import TaskManager
from data_agent.session.workspace import Workspace
from data_agent.tools.registry import ToolCapability, ToolDefinition, ToolResult, registry


@pytest.fixture(autouse=True)
def _isolate_request_storage(tmp_path, monkeypatch):
    from data_agent.config import get_config

    # Scope cases reuse their session IDs; each case owns its immutable C14
    # originals and the workspace identity bound to that request.
    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    monkeypatch.setattr(cfg, "workspace_dir", tmp_path / "workspace")


def _scoped_task(
    manager: TaskManager,
    *,
    session_id: str = "s1",
    project_name: str = "",
    datasets: list[str] | None = None,
    contracts: list[str] | None = None,
    mode: str = "single",
    step_id: str = "step_banner",
) -> dict:
    plan = manager.create_plan(
        session_id=session_id,
        project_name=project_name,
        goal="Analyze banner",
        source="analysis_plan",
    )
    task = manager.create(
        "Analyze banner",
        session_id=session_id,
        project_name=project_name,
        plan_id=plan["id"],
        plan_version=plan["version"],
        analysis_plan_id="analysis_plan_banner",
        step_id=step_id,
        dataset_inputs=datasets if datasets is not None else ["banner"],
        dataset_contract_ids=contracts if contracts is not None else ["contract_banner"],
        combination_mode=mode,
    )
    manager.update(task["id"], status="in_progress")
    return task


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


def test_current_execution_scope_selects_unique_in_progress_task(tmp_path):
    from data_agent.agent.execution_scope import current_execution_scope

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    task = _scoped_task(manager, datasets=["  banner  ", ""], contracts=[" contract_banner "])

    scope = current_execution_scope(manager, "s1")

    assert scope.active is True
    assert scope.task_id == task["id"]
    assert scope.step_id == "step_banner"
    assert scope.combination_mode == "single"
    assert scope.allowed_datasets == {"banner"}
    assert scope.dataset_contract_ids == {"contract_banner"}


def test_failed_computation_advances_only_independent_tasks_without_forging_success(tmp_path):
    """R3 M02 completed two steps in one tool round, then lost task scope."""
    from data_agent.agent.execution_scope import resolve_workspace_scope

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    plan = manager.create_plan(session_id="m02", source="analysis_plan")
    common = {"session_id": "m02", "plan_id": plan["id"], "analysis_plan_id": "ap_m02"}
    first = manager.create("Observe", step_id="s1", dataset_inputs=["retention"], **common)
    second = manager.create("Fit", step_id="s2", dataset_inputs=["retention"], **common)
    final = manager.create("Synthesize", step_id="s3", combination_mode="synthesis", **common)
    manager.update(first["id"], addBlocks=[final["id"]])
    manager.update(second["id"], addBlocks=[final["id"]])
    manager.start_next_ready_stage3c0b_task(session_id="m02")

    assert manager.update(first["id"], status="completed") is None
    assert resolve_workspace_scope(manager, "m02").task_id == first["id"]
    manager.update(first["id"], status="failed")
    assert resolve_workspace_scope(manager, "m02").task_id == second["id"]
    assert manager.get(final["id"])["blockedBy"] == [first["id"],second["id"]]

    assert manager.update(second["id"], status="completed") is None
    manager.update(second["id"], status="failed")
    scope = resolve_workspace_scope(manager, "m02")
    assert scope.phase == "error"
    assert manager.get(final["id"])["status"] == "pending"
    assert manager.get(final["id"])["blockedBy"] == [first["id"],second["id"]]


def test_manual_completion_does_not_cross_session_or_plan(tmp_path):
    from data_agent.agent.execution_scope import resolve_workspace_scope

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    first = _scoped_task(manager, session_id="first")
    other = _scoped_task(manager, session_id="other", datasets=["other_data"])
    assert manager.update(first["id"], status="completed") is None
    manager.update(first["id"], status="failed")

    assert resolve_workspace_scope(manager, "first").phase == "synthesis"
    assert resolve_workspace_scope(manager, "other").task_id == other["id"]


def test_manual_completion_does_not_advance_legacy_tasks_without_active_plan(tmp_path):
    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    first = manager.create("old step", session_id="legacy", analysis_plan_id="old", step_id="s1")
    second = manager.create("old pending", session_id="legacy", analysis_plan_id="old", step_id="s2")
    manager.update(first["id"], status="in_progress")

    manager.update(first["id"], status="completed")

    assert manager.get(second["id"])["status"] == "pending"


def test_execution_scope_is_immutable_and_has_independent_sets():
    from data_agent.agent.execution_scope import ExecutionScope

    first = ExecutionScope(active=False)
    second = ExecutionScope(active=False)

    assert first.allowed_datasets is not second.allowed_datasets
    with pytest.raises(FrozenInstanceError):
        first.active = True


def test_no_in_progress_or_legacy_in_progress_task_keeps_scope_inactive(tmp_path):
    from data_agent.agent.execution_scope import current_execution_scope

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    legacy = manager.create("Legacy task", session_id="s1")
    manager.update(legacy["id"], status="in_progress")

    scope = current_execution_scope(manager, "s1")

    assert scope.active is False
    assert scope.error_type == ""


def test_multiple_in_progress_stage3c0b_tasks_fail_closed(tmp_path):
    from data_agent.agent.execution_scope import current_execution_scope

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager)
    second = manager.create(
        "Analyze IAP",
        session_id="s1",
        plan_id=manager.get_active_plan_id("s1"),
        analysis_plan_id="analysis_plan_banner",
        step_id="step_iap",
        dataset_inputs=["iap"],
    )
    manager.update(second["id"], status="in_progress")

    scope = current_execution_scope(manager, "s1")

    assert scope.active is False
    assert scope.error_type == "multiple_in_progress_tasks"
    assert "only one" in scope.message.lower()


def test_scope_isolated_by_session_and_project(tmp_path):
    from data_agent.agent.execution_scope import current_execution_scope

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, session_id="s1", project_name="p1", datasets=["banner"])
    _scoped_task(manager, session_id="s1", project_name="p2", datasets=["iap"], step_id="step_iap")

    scope = current_execution_scope(manager, "s1", "p1")

    assert scope.allowed_datasets == {"banner"}
    assert scope.step_id == "step_banner"


def test_dataset_guard_blocks_unbound_dataset_and_allows_bound_dataset(tmp_path):
    from data_agent.agent.execution_scope import ensure_dataset_allowed_for_current_task

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager)

    blocked = ensure_dataset_allowed_for_current_task(manager, "s1", dataset="iap")
    allowed = ensure_dataset_allowed_for_current_task(manager, "s1", dataset=" banner ")

    assert blocked.allowed is False
    assert blocked.error_type == "dataset_outside_current_task_scope"
    assert allowed.allowed is True


def test_dataset_guard_blocks_synthesis_from_raw_dataset(tmp_path):
    from data_agent.agent.execution_scope import ensure_dataset_allowed_for_current_task

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, mode="synthesis")

    result = ensure_dataset_allowed_for_current_task(manager, "s1", dataset="banner")

    assert result.allowed is False
    assert result.error_type == "synthesis_cannot_read_raw_dataset"


def test_run_python_get_dataset_cannot_read_unbound_dataset(tmp_path, monkeypatch):
    import data_agent.session.task_manager as task_manager_module
    import data_agent.tools.sandbox as sandbox

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, datasets=["banner"])
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    ws = Workspace()
    ws.add("banner", pd.DataFrame({"value": [1]}))
    ws.add("iap", pd.DataFrame({"secret": [9876]}))
    monkeypatch.setattr(sandbox, "workspace", ws)
    ctx = AgentContext(session_id="s1", workspace=ws)

    with use_agent_context(ctx):
        payload = json.loads(sandbox.run_python("result={'value':int(get_dataset('iap')['secret'].iloc[0])}",inputs=['iap'],outputs=[{'key':'value','kind':'measurement'}]))

    assert "dataset_outside_current_task_scope" in payload.get("result", "")
    assert "9876" not in payload.get("result", "")


def test_run_python_get_dataset_blocks_raw_reads_during_synthesis(tmp_path, monkeypatch):
    import data_agent.session.task_manager as task_manager_module
    import data_agent.tools.sandbox as sandbox

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, datasets=[], mode="synthesis")
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    ws = Workspace()
    ws.add("banner", pd.DataFrame({"secret": [9876]}))
    monkeypatch.setattr(sandbox, "workspace", ws)
    ctx = AgentContext(session_id="s1", workspace=ws)

    with use_agent_context(ctx):
        payload = json.loads(sandbox.run_python("result={'value':int(get_dataset('banner')['secret'].iloc[0])}",inputs=['banner'],outputs=[{'key':'value','kind':'measurement'}]))

    assert "synthesis_cannot_read_raw_dataset" in payload.get("result", "")
    assert "9876" not in payload.get("result", "")


def test_run_python_get_dataset_keeps_allowed_and_inactive_reads_working(tmp_path, monkeypatch):
    import data_agent.session.task_manager as task_manager_module
    import data_agent.tools.sandbox as sandbox

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, datasets=["banner"])
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    ws = Workspace()
    ws.add("banner", pd.DataFrame({"value": [42]}))
    ws.add("iap", pd.DataFrame({"value": [84]}))

    with use_agent_context(AgentContext(session_id="s1", workspace=ws)):
        allowed = json.loads(sandbox.run_python("result={'value':int(get_dataset('banner')['value'].iloc[0])}",inputs=['banner'],outputs=[{'key':'value','kind':'measurement'}]))
    with use_agent_context(AgentContext(session_id="legacy", workspace=ws)):
        inactive = json.loads(sandbox.run_python("result={'value':int(get_dataset('iap')['value'].iloc[0])}",inputs=['iap'],outputs=[{'key':'value','kind':'measurement'}]))

    assert allowed["result_data"] == {"value":42}
    assert allowed["dataset_reads"] == ["banner"]
    assert allowed["dataset_read_identities"]["banner"]["version_id"]
    assert inactive["result_data"] == {"value":84}
    assert inactive["dataset_reads"] == ["iap"]
    assert "list_datasets" not in sandbox._build_safe_globals()
    assert "get_metadata" not in sandbox._build_safe_globals()


def test_interpret_dataset_does_not_scan_unbound_datasets(tmp_path, monkeypatch):
    import data_agent.session.task_manager as task_manager_module
    import data_agent.tools.data_understand as data_understand

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, datasets=["banner"])
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    ws = Workspace()
    ws.add("banner", pd.DataFrame({"user_id": [1, 2], "value": [10, 20]}))
    ws.add("iap", pd.DataFrame({"user_id": [1, 2], "secret": [9876, 9877]}))
    monkeypatch.setattr(data_understand, "workspace", ws)
    monkeypatch.setattr("data_agent.tools._utils.workspace", ws)

    with use_agent_context(AgentContext(session_id="s1", workspace=ws)):
        result = data_understand.interpret_dataset("banner")

    assert isinstance(result, ToolResult)
    assert result.data is not None
    assert result.data.get("cross_dataset_hints", []) == []
    assert "iap" not in result.summary


def test_interpret_dataset_blocks_synthesis_before_inspecting_data(tmp_path, monkeypatch):
    import data_agent.session.task_manager as task_manager_module
    import data_agent.tools.data_understand as data_understand

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, datasets=[], mode="synthesis")
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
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

    with use_agent_context(AgentContext(session_id="s1", workspace=ws)):
        result = data_understand.interpret_dataset("banner")

    payload = json.loads(result)
    assert payload["error_type"] == "synthesis_cannot_read_raw_dataset"
    assert inspected == []


def test_interpret_dataset_keeps_relationships_within_allowed_scope(tmp_path, monkeypatch):
    import data_agent.session.task_manager as task_manager_module
    import data_agent.tools.data_understand as data_understand

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, datasets=["banner", "iap"])
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    ws = Workspace()
    ws.add("banner", pd.DataFrame({"user_id": [1, 2], "value": [10, 20]}))
    ws.add("iap", pd.DataFrame({"user_id": [1, 2], "value": [30, 40]}))
    monkeypatch.setattr(data_understand, "workspace", ws)
    monkeypatch.setattr("data_agent.tools._utils.workspace", ws)

    with use_agent_context(AgentContext(session_id="s1", workspace=ws)):
        result = data_understand.interpret_dataset("banner")

    assert isinstance(result, ToolResult)
    assert result.data is not None
    assert any(
        hint["other_dataset"] == "iap"
        for hint in result.data.get("cross_dataset_hints", [])
    )


def test_single_tool_guard_blocks_before_registry_execution(tmp_path, monkeypatch):
    import data_agent.session.task_manager as task_manager_module

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager)
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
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

    result = loop._invoke_tool(tc,0,kernel_request_frame(loop,[(tc).name]));events=result

    assert any(e["type"]=="error" for e in result)
    assert called == []
    payload = next(e["issue"] for e in events if e["type"]=="tool_issue")
    assert payload["code"] == "dataset_outside_current_task_scope"


def test_streaming_tool_guard_blocks_before_registry_execution(tmp_path, monkeypatch):
    import data_agent.session.task_manager as task_manager_module

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager)
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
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

    events=list(loop._process_tool_calls(kernel_response(loop,[tc]), round_num=1))

    assert called == []
    payload = next(e["issue"] for e in events if e["type"]=="tool_issue")
    assert payload["code"] == "dataset_outside_current_task_scope"


def test_parallel_guard_validates_every_dataset_argument(tmp_path, monkeypatch):
    import data_agent.session.task_manager as task_manager_module

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, datasets=["banner"])
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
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

    events = list(loop._process_tool_calls(kernel_response(loop,calls),round_num=1))
    outputs={m['tool_call_id']:m['content'] for m in loop.messages if m.get('role')=='tool' and m.get('name')!='tool_search'}

    assert called == [("banner", "banner")]
    assert next(e["issue"]["code"] for e in events if e["type"]=="tool_issue" and e["tool_call_id"]=="tc_parallel_1") == "dataset_outside_current_task_scope"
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
    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, datasets=["banner"])

    class TrackingManager:
        def __init__(self, wrapped):
            self.wrapped = wrapped
            self.list_calls = 0

        def get_active_plan_id(self, *args, **kwargs):
            return self.wrapped.get_active_plan_id(*args, **kwargs)

        def list_all(self, *args, **kwargs):
            self.list_calls += 1
            return self.wrapped.list_all(*args, **kwargs)

    tracking_manager = TrackingManager(manager)

    result = execution_scope.ensure_tool_allowed_for_current_task(
        registry,
        tracking_manager,
        "s1",
        "",
        "scope_test_all_references",
        {"left": "iap", "right": "banner"},
    )

    assert result.allowed is False
    assert result.error_type == "dataset_outside_current_task_scope"
    assert tracking_manager.list_calls == 1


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
    import data_agent.session.task_manager as task_manager_module

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager)
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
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

    loop._invoke_tool(tc,0,kernel_request_frame(loop,[(tc).name]))

    assert called == ["iap"]
    assert loop.messages[-1]["content"] == "renamed"


@pytest.mark.parametrize(
    ("tool_name", "arguments"),
    [
        ("create_chart", {"chart_type": "bar", "data": "iap"}),
        (
            "export_output",
            {"output_type": "data", "name": "iap", "path": "data/iap.csv"},
        ),
    ],
)
def test_real_dataset_output_tools_block_unbound_datasets(
    tmp_path,
    monkeypatch,
    tool_name,
    arguments,
):
    import data_agent.session.task_manager as task_manager_module
    from data_agent.tools import data_io, visualization  # noqa: F401

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager)
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    executed = []
    monkeypatch.setattr(
        registry,
        "execute",
        lambda name, params: executed.append((name, params)) or ToolResult(summary="executed"),
    )
    loop = AgentLoop(client=object(), session_id="s1")
    tc = ToolCall(id=f"tc_{tool_name}", name=tool_name, arguments=arguments)

    guard=loop._current_task_scope_guard(tc.name,tc.arguments)
    assert json.loads(guard)['error_type']=='dataset_outside_current_task_scope'
    events=loop._invoke_tool(tc,0,kernel_request_frame(loop,[tc.name]))
    assert executed==[]
    # Both real producers require a current business before dispatch. The
    # independent guard above still owns the out-of-scope dataset rejection.
    assert next(e['issue']['code'] for e in events if e['type']=='tool_issue')=='business_binding_required'



def test_create_chart_without_dataset_is_forced_to_unique_current_scope_dataset(
    tmp_path,
    monkeypatch,
):
    import data_agent.session.task_manager as task_manager_module
    from data_agent.tools import visualization  # noqa: F401

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, datasets=["banner"])
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.workspace.add("banner", pd.DataFrame({"x": [1]}))
    arguments = {"chart_type": "bar"}

    with use_agent_context(loop.context):
        error = loop._current_task_scope_guard("create_chart", arguments)

    assert error == ""
    assert arguments["data"] == "banner"


@pytest.mark.parametrize("datasets", [[], ["banner", "iap"]])
def test_create_chart_auto_read_fails_closed_without_unique_scope_dataset(
    tmp_path,
    monkeypatch,
    datasets,
):
    import data_agent.session.task_manager as task_manager_module
    from data_agent.tools import visualization  # noqa: F401

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, datasets=datasets)
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    loop = AgentLoop(client=object(), session_id="s1")
    arguments = {"chart_type": "bar"}

    error = loop._current_task_scope_guard("create_chart", arguments)

    assert json.loads(error)["error_type"] == "dataset_scope_requires_unique_dataset"
    assert "data" not in arguments


def test_create_chart_cannot_fall_back_when_scoped_dataset_is_unavailable(
    tmp_path,
    monkeypatch,
):
    import data_agent.session.task_manager as task_manager_module
    from data_agent.tools import visualization  # noqa: F401

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, datasets=["banner"])
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.workspace.add("iap", pd.DataFrame({"x": [1]}))

    with use_agent_context(loop.context):
        error = loop._current_task_scope_guard(
            "create_chart",
            {"chart_type": "bar", "data": "banner"},
        )

    assert json.loads(error)["error_type"] == "current_task_dataset_unavailable"


def test_streaming_create_chart_cannot_auto_read_during_synthesis(tmp_path, monkeypatch):
    import data_agent.session.task_manager as task_manager_module
    from data_agent.tools import visualization  # noqa: F401

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, mode="synthesis")
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    executed = []
    monkeypatch.setattr(
        registry,
        "execute",
        lambda name, params: executed.append((name, params)) or ToolResult(summary="executed"),
    )
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.analysis_state = None
    tc = ToolCall(id="tc_chart_synthesis", name="create_chart", arguments={"chart_type": "bar"})

    events=list(loop._process_tool_calls(kernel_response(loop,[tc]), round_num=1))

    assert executed == []
    payload = next(e["issue"] for e in events if e["type"]=="tool_issue")
    assert payload["code"] == "synthesis_cannot_read_raw_dataset"


def test_export_output_non_data_mode_is_not_treated_as_dataset_read(tmp_path, monkeypatch):
    import data_agent.session.task_manager as task_manager_module
    from data_agent.tools import data_io  # noqa: F401

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager)
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    executed = []
    monkeypatch.setattr(
        registry,
        "execute",
        lambda name, params: executed.append((name, params)) or ToolResult(summary="disabled"),
    )
    loop = AgentLoop(client=object(), session_id="s1")
    tc = ToolCall(
        id="tc_export_report",
        name="export_output",
        arguments={"output_type": "report_md", "name": "iap"},
    )

    assert loop._current_task_scope_guard(tc.name,tc.arguments)==''
    events=loop._invoke_tool(tc,0,kernel_request_frame(loop,[tc.name]))
    assert executed==[]
    assert next(e['issue']['code'] for e in events if e['type']=='tool_issue')=='invalid_tool_arguments'



def test_analysis_state_summary_injects_compact_current_task_scope(tmp_path, monkeypatch):
    import data_agent.session.task_manager as task_manager_module

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    task = _scoped_task(manager, project_name="p1", datasets=["iap", "banner"])
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    state = AnalysisSessionState(session_id="s1", project_name="p1")

    summary = analysis_state_summary(state)

    assert (
        f"current_task_scope: task_id={task['id']}, step_id=step_banner, "
        "mode=single, datasets=banner,iap"
    ) in summary


def test_analysis_state_summary_survives_scope_lookup_failure(monkeypatch):
    import data_agent.agent.execution_scope as execution_scope

    monkeypatch.setattr(
        execution_scope,
        "current_execution_scope",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("broken")),
    )

    summary = analysis_state_summary(AnalysisSessionState(session_id="s1"))

    assert "session_id: s1" in summary
    assert "current_task_scope" not in summary


def test_successful_tool_does_not_generically_complete_stage3c0b_task(tmp_path, monkeypatch):
    import data_agent.session.task_manager as task_manager_module

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    task = _scoped_task(manager)
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    loop = AgentLoop(client=object(), session_id="s1")

    loop._auto_track_task_progress("describe_dataset", True)

    assert manager.get(task["id"])["status"] == "in_progress"


def test_generic_legacy_completion_does_not_cross_project_scope(tmp_path, monkeypatch):
    import data_agent.session.task_manager as task_manager_module

    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, project_name="p1")
    legacy = manager.create("Other project legacy", session_id="s1", project_name="p2")
    manager.update(legacy["id"], status="in_progress")
    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    loop = AgentLoop(client=object(), session_id="s1", project_name="p1")

    loop._auto_track_task_progress("describe_dataset", True)

    assert manager.get(legacy["id"])["status"] == "in_progress"


def test_snapshot_tool_guard_is_pure_and_does_not_resolve_manager_or_workspace(monkeypatch):
    import data_agent.agent.execution_scope as execution_scope
    import data_agent.session.workspace as workspace_module

    snapshot = execution_scope.WorkspaceScopeSnapshot(
        phase="execution",
        session_id="s1",
        plan_id="plan_1",
        task_id=1,
        step_id="step_1",
        allowed_datasets=frozenset({"bound"}),
        dataset_contract_ids=frozenset({"contract_1"}),
    )
    monkeypatch.setattr(
        execution_scope,
        "resolve_workspace_scope",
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
    from data_agent.agent.execution_scope import dataset_arguments_for_tool, ensure_dataset_allowed_for_current_task
    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _scoped_task(manager, datasets=["a", "b"], mode="independent")
    capability = ToolCapability("analysis.multi", input_contract={"dataset_argument_separators": {"datasets": ","}})
    _install_tool(monkeypatch, "declared_multi", lambda datasets: "unused",
        {"type": "object", "properties": {"datasets": {"type": "string"}}}, capability)
    names = dataset_arguments_for_tool(registry, "declared_multi", {"datasets": "a, b, foreign"})
    assert names == ["a", "b", "foreign"]
    assert [ensure_dataset_allowed_for_current_task(manager, "s1", dataset=n).allowed for n in names] == [True, True, False]
    capability.input_contract = {}
    assert dataset_arguments_for_tool(registry, "declared_multi", {"datasets": "a,b"}) == ["a,b"]
