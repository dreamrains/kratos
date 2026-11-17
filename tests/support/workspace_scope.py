"""Shared fixtures for authoritative workspace scope and tool isolation."""

from __future__ import annotations

import pytest

from data_agent.session.task_manager import TaskManager
from data_agent.session.workspace import Workspace, workspace
from data_agent.tools.registry import ToolCapability, ToolDefinition, registry


def _stage3c0b_task(
    manager: TaskManager,
    *,
    session_id: str = "s1",
    project_name: str = "",
    datasets: list[str] | None = None,
    mode: str = "single",
    status: str = "in_progress",
) -> dict:
    plan = manager.create_plan(session_id=session_id, project_name=project_name, source="analysis_plan")
    task = manager.create(
        "analyze",
        session_id=session_id,
        project_name=project_name,
        plan_id=plan["id"],
        analysis_plan_id="analysis_plan_1",
        step_id="step_1",
        dataset_inputs=datasets or ["bound"],
        dataset_contract_ids=["contract_1"],
        combination_mode=mode,
    )
    if status=="completed":_terminal_fixture(manager,task["id"])
    else:manager.update(task["id"],status=status)
    return task


def _terminal_fixture(manager,tid):
    """Seed persisted terminal scope for reader-only unit tests, not completion authority."""
    task=manager.get(tid);task["status"]="completed";manager._save(task)


def _bind_manager(monkeypatch, manager: TaskManager) -> None:
    # Load tool modules before replacing a test-only global owner. Otherwise
    # task_tools' first import can retain this temporary manager after teardown
    # and contaminate later normal-App tests in the same process.
    from data_agent.tools import discover_tools
    discover_tools()
    import data_agent.session.task_manager as task_manager_module
    from data_agent.tools import task_tools

    monkeypatch.setattr(task_manager_module, "task_manager", manager)
    monkeypatch.setattr(task_tools, "task_manager", manager)


@pytest.fixture(autouse=True)
def _isolate_global_task_manager(tmp_path, monkeypatch):
    from data_agent.config import get_config

    # Reused session names belong to this case, including their immutable
    # authorization originals and the workspace identity bound to them.
    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    monkeypatch.setattr(cfg, "workspace_dir", tmp_path / "workspace")
    _bind_manager(monkeypatch, TaskManager(tasks_dir=tmp_path / "default_tasks"))


def _install_unclassified_reader(monkeypatch, name: str) -> None:
    monkeypatch.setitem(
        registry._tools,
        name,
        ToolDefinition(
            name=name,
            description="unclassified reader",
            func=lambda: str(workspace.get("secret")),
            parameters={"type": "object", "properties": {}},
            capability=None,
        ),
    )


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
