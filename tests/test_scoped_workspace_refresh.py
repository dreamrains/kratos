"""Authoritative workspace refresh, transient failures, and task-scope races."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from data_agent.agent.loop import AgentLoop
from data_agent.llm.client import ToolCall
from data_agent.session.task_manager import TaskManager
from data_agent.session.workspace import Workspace
from data_agent.tools.registry import ToolDefinition, registry

from tests.support.publication_runtime import kernel_request_frame, kernel_response
from tests.support.workspace_scope import (
    _bind_manager,
    _install_unclassified_reader,
    _install_unsafe_classified_reader,
    _isolate_global_task_manager,
    _stage3c0b_task,
    _terminal_fixture,
)


def test_authoritative_controller_allows_trusted_task_to_synthesis_transition(
    tmp_path,
    monkeypatch,
):
    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    task = _stage3c0b_task(manager, datasets=["bound"])
    _bind_manager(monkeypatch, manager)
    store = Workspace()
    store.add("bound", pd.DataFrame({"value": [1]}))
    store.add("secret", pd.DataFrame({"token": [9876]}))
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.analysis_state = None
    loop.context.workspace = store

    def complete_task_and_start_synthesis():
        _terminal_fixture(manager,task["id"])
        synthesis = manager.create(
            "synthesis",
            session_id="s1",
            plan_id=task["plan_id"],
            analysis_plan_id="analysis_plan_1",
            step_id="synthesis",
            dataset_inputs=["secret"],
            dataset_contract_ids=["contract_secret"],
            combination_mode="synthesis",
        )
        manager.update(synthesis["id"], status="in_progress")
        return "transitioned"

    monkeypatch.setitem(
        registry._tools,
        "trusted_task_transition",
        ToolDefinition(
            name="trusted_task_transition",
            description="complete one trusted task and start synthesis",
            func=complete_task_and_start_synthesis,
            parameters={"type": "object", "properties": {}},
            capability=None,
        ),
    )
    _install_unclassified_reader(monkeypatch, "read_after_trusted_transition")
    calls = [
        ToolCall(id="transition", name="trusted_task_transition", arguments={}),
        ToolCall(id="read-after-transition", name="read_after_trusted_transition", arguments={}),
    ]

    list(loop._process_tool_calls(kernel_response(loop,calls), round_num=1))

    outputs = [message["content"] for message in loop.messages if message.get("role") == "tool" and message.get("name") != "tool_search"]
    assert all("9876" not in output for output in outputs)
    assert loop.context.workspace_scope.phase == "synthesis"
    assert loop.context.workspace_scope.step_id == "synthesis"


def test_authoritative_post_tool_refresh_converts_legacy_downgrade_to_error(
    tmp_path,
    monkeypatch,
):
    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _stage3c0b_task(manager, datasets=["bound"])
    _bind_manager(monkeypatch, manager)
    store = Workspace()
    store.add("bound", pd.DataFrame({"value": [1]}))
    store.add("secret", pd.DataFrame({"token": [9876]}))
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.analysis_state = None
    loop.context.workspace = store
    invoked = []
    _install_unsafe_classified_reader(monkeypatch, "read_after_plan_disappears", store, invoked)

    def remove_active_plan():
        manager._set_active_plan_id("", "s1", "")
        return "removed"

    monkeypatch.setitem(
        registry._tools,
        "remove_active_plan",
        ToolDefinition(
            name="remove_active_plan",
            description="simulate an authoritative plan transition race",
            func=remove_active_plan,
            parameters={"type": "object", "properties": {}},
            capability=None,
        ),
    )
    calls = [
        ToolCall(id="remove-plan", name="remove_active_plan", arguments={}),
        ToolCall(
            id="read-secret",
            name="read_after_plan_disappears",
            arguments={"dataset": "secret"},
        ),
    ]

    list(loop._process_tool_calls(kernel_response(loop,calls), round_num=1))

    outputs = [message["content"] for message in loop.messages if message.get("role") == "tool" and message.get("name") != "tool_search"]
    assert invoked == []
    assert all("9876" not in output for output in outputs)
    assert loop.context.workspace_scope.phase == "error"
    assert loop.context.workspace_scope.error_type == "workspace_scope_authoritative_downgrade"


class _TransientManagerFailure:
    def __init__(self, manager, *, method_name, fail_on):
        self.manager = manager
        self.method_name = method_name
        self.fail_on = fail_on
        self.calls = 0

    def get_active_plan_id(self, *args, **kwargs):
        if self.method_name == "get_active_plan_id":
            self.calls += 1
            if self.calls == self.fail_on:
                raise RuntimeError("sensitive transient detail 9876")
        return self.manager.get_active_plan_id(*args, **kwargs)

    def list_all(self, *args, **kwargs):
        if self.method_name == "list_all":
            self.calls += 1
            if self.calls == self.fail_on:
                raise RuntimeError("sensitive transient detail 9876")
        return self.manager.list_all(*args, **kwargs)


@pytest.mark.parametrize("path", ["single", "streaming"])
def test_scope_guard_manager_or_resolver_failure_is_closed_and_recovers(
    tmp_path,
    monkeypatch,
    path,
):
    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _stage3c0b_task(manager, datasets=["bound"])
    flaky = _TransientManagerFailure(
        manager,
        method_name="get_active_plan_id" if path == "single" else "list_all",
        fail_on=2,
    )
    _bind_manager(monkeypatch, flaky)
    store = Workspace()
    store.add("bound", pd.DataFrame({"value": [1]}))
    invoked = []
    _install_unsafe_classified_reader(monkeypatch, "transient_guard_reader", store, invoked)
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.analysis_state = None
    loop.context.workspace = store
    call = ToolCall(id="transient-read", name="transient_guard_reader", arguments={"dataset": "bound"})

    if path == "single":
        loop._invoke_tool(call,0,kernel_request_frame(loop,[(call).name]))
        loop._invoke_tool(call,0,kernel_request_frame(loop,[(call).name]))
        outputs = [message["content"] for message in loop.messages if message.get("role") == "tool" and message.get("name") != "tool_search"]
    else:
        list(loop._process_tool_calls(kernel_response(loop,[call]),round_num=1))
        list(loop._process_tool_calls(kernel_response(loop,[call]),round_num=2))
        outputs = [m['content'] for m in loop.messages if m.get('tool_call_id')==call.id and m.get('role')=='tool']

    assert invoked == ["bound"]
    assert "workspace_scope_guard_error" in outputs[0]
    assert "9876" not in outputs[0]


def test_streaming_scope_guard_registry_failure_is_closed_and_recovers(tmp_path, monkeypatch):
    manager = TaskManager(tasks_dir=tmp_path / "tasks")
    _stage3c0b_task(manager, datasets=["bound"])
    _bind_manager(monkeypatch, manager)
    store = Workspace()
    store.add("bound", pd.DataFrame({"value": [1]}))
    invoked = []
    _install_unsafe_classified_reader(monkeypatch, "stream_guard_reader", store, invoked)
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.analysis_state = None
    loop.context.workspace = store
    tool_calls = [
        ToolCall(id="stream-one", name="stream_guard_reader", arguments={"dataset": "bound"}),
        ToolCall(id="stream-two", name="stream_guard_reader", arguments={"dataset": "bound"}),
    ]
    # Establish the canonical request, typed permission and response frame
    # before injecting a failure into the actual execution pipeline.
    response = kernel_response(loop, tool_calls)
    original_get = registry.get
    calls = 0
    failed_lookups = []

    def flaky_get(name):
        nonlocal calls
        calls += 1
        if calls == 1:
            failed_lookups.append(name)
            raise RuntimeError("sensitive registry detail 9876")
        return original_get(name)

    monkeypatch.setattr(registry, "get", flaky_get)

    events = list(loop._process_tool_calls(response, round_num=1))
    outputs = [message["content"] for message in loop.messages if message.get("role") == "tool" and message.get("name") != "tool_search"]

    assert failed_lookups == ["stream_guard_reader"]
    assert invoked == ["bound"]
    assert len(outputs) == 2
    assert "workspace_scope_guard_error" in outputs[0]
    assert "workspace_scope_guard_error" not in outputs[1]
    issues = [event["issue"] for event in events if event.get("type") == "tool_issue"]
    assert len(issues) == 1 and issues[0]["code"] == "workspace_scope_guard_error"
    assert "9876" not in json.dumps(outputs + events, ensure_ascii=False, default=str)
    assert any(event.get("type") == "error" for event in events)


class _SequencedScopeManager:
    def __init__(self, states):
        self.states = list(states)
        self.calls = 0
        self.current = None

    def get_active_plan_id(self, _session_id, _project_name=""):
        state = self.states[min(self.calls, len(self.states) - 1)]
        self.calls += 1
        self.current = state
        if isinstance(state, Exception):
            raise state
        return state["plan_id"]

    def list_all(self, *, include_stale=False):
        assert include_stale is True
        return list(self.current["tasks"])


def _sequenced_scope_state(
    datasets,
    *,
    plan_id="plan_1",
    task_id=1,
    step_id="step_1",
    mode="single",
):
    if not plan_id:
        return {"plan_id": "", "tasks": []}
    return {
        "plan_id": plan_id,
        "tasks": [{
            "id": task_id,
            "session_id": "s1",
            "project_name": "",
            "plan_id": plan_id,
            "analysis_plan_id": "analysis_plan_1",
            "step_id": step_id,
            "dataset_inputs": list(datasets),
            "dataset_contract_ids": [f"contract_{task_id}"],
            "combination_mode": mode,
            "status": "in_progress",
        }],
    }


@pytest.mark.parametrize("path", ["single", "streaming"])
def test_guard_checkpoint_closes_active_to_missing_race_once_per_guard(
    tmp_path,
    monkeypatch,
    path,
):
    active = _sequenced_scope_state(["bound"])
    manager = _SequencedScopeManager([active, _sequenced_scope_state([], plan_id="")])
    _bind_manager(monkeypatch, manager)
    store = Workspace()
    store.add("bound", pd.DataFrame({"value": [1]}))
    store.add("secret", pd.DataFrame({"token": [9876]}))
    invoked = []
    _install_unsafe_classified_reader(monkeypatch, "race_reader", store, invoked)
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.analysis_state = None
    loop.context.workspace = store
    call = ToolCall(id=f"race-{path}", name="race_reader", arguments={"dataset": "secret"})

    if path == "single":
        loop._invoke_tool(call,0,kernel_request_frame(loop,[(call).name]))
        output = loop.messages[-1]["content"]
    elif path == "streaming":
        list(loop._process_tool_calls(kernel_response(loop,[call]), round_num=1))
        output = loop.messages[-1]["content"]

    assert invoked == []
    assert "9876" not in output
    assert "workspace_scope_authoritative_downgrade" in output
    assert loop.context.workspace_scope.phase == "error"
    assert manager.calls == 2


def test_guard_checkpoint_uses_guard_time_task_and_narrowed_dataset(tmp_path, monkeypatch):
    first = _sequenced_scope_state(["bound", "secret"])
    second = _sequenced_scope_state(["bound"], task_id=2, step_id="step_2")
    manager = _SequencedScopeManager([first, second])
    _bind_manager(monkeypatch, manager)
    store = Workspace()
    store.add("bound", pd.DataFrame({"value": [1]}))
    store.add("secret", pd.DataFrame({"token": [9876]}))
    invoked = []
    _install_unsafe_classified_reader(monkeypatch, "task_switch_reader", store, invoked)
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.analysis_state = None
    loop.context.workspace = store
    call = ToolCall(id="task-switch", name="task_switch_reader", arguments={"dataset": "secret"})

    loop._invoke_tool(call,0,kernel_request_frame(loop,[(call).name]))

    assert invoked == []
    assert "dataset_outside_current_task_scope" in loop.messages[-1]["content"]
    assert loop.context.workspace_scope.task_id == 2
    assert loop.context.workspace_scope.allowed_datasets == frozenset({"bound"})
    assert manager.calls == 2


def test_guard_checkpoint_accepts_authoritative_dataset_expansion(tmp_path, monkeypatch):
    first = _sequenced_scope_state(["bound"])
    expanded = _sequenced_scope_state(["bound", "secret"])
    manager = _SequencedScopeManager([first, expanded, expanded])
    _bind_manager(monkeypatch, manager)
    store = Workspace()
    store.add("bound", pd.DataFrame({"value": [1]}))
    store.add("secret", pd.DataFrame({"token": [9876]}))
    invoked = []
    _install_unsafe_classified_reader(monkeypatch, "expanded_reader", store, invoked)
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.analysis_state = None
    loop.context.workspace = store
    call = ToolCall(id="expanded", name="expanded_reader", arguments={"dataset": "secret"})

    loop._invoke_tool(call,0,kernel_request_frame(loop,[(call).name]))

    assert invoked == ["secret"]
    assert loop.context.workspace_scope.allowed_datasets == frozenset({"bound", "secret"})
    assert manager.calls == 3


def test_guard_checkpoint_stores_transient_error_and_recovers(tmp_path, monkeypatch):
    active = _sequenced_scope_state(["bound"])
    manager = _SequencedScopeManager([
        active,
        RuntimeError("sensitive transient detail 9876"),
        active,
        active,
        active,
    ])
    _bind_manager(monkeypatch, manager)
    store = Workspace()
    store.add("bound", pd.DataFrame({"value": [1]}))
    invoked = []
    _install_unsafe_classified_reader(monkeypatch, "recovering_reader", store, invoked)
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.analysis_state = None
    loop.context.workspace = store
    call = ToolCall(id="recovering", name="recovering_reader", arguments={"dataset": "bound"})

    loop._invoke_tool(call,0,kernel_request_frame(loop,[(call).name]))
    first_output = loop.messages[-1]["content"]
    first_scope = loop.context.workspace_scope
    loop._invoke_tool(call,0,kernel_request_frame(loop,[(call).name]))

    assert invoked == ["bound"]
    assert "workspace_scope_guard_error" in first_output
    assert "9876" not in first_output
    assert first_scope.phase == "error"
    assert first_scope.error_type == "workspace_scope_guard_error"
    assert loop.context.workspace_scope.phase == "execution"
    assert manager.calls == 5


def test_authoritative_refresh_sanitizes_resolver_failure_and_recovers(monkeypatch):
    active = _sequenced_scope_state(["bound"])
    manager = _SequencedScopeManager([
        RuntimeError("sensitive direct refresh detail 9876"),
        active,
    ])
    _bind_manager(monkeypatch, manager)
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.analysis_state = None

    failed = loop._AgentLoop__context_operation("refresh")
    recovered = loop._AgentLoop__context_operation("refresh")

    assert failed.phase == "error"
    assert failed.error_type == "workspace_scope_guard_error"
    assert failed.message == "Workspace scope guard failed."
    assert "9876" not in repr(failed)
    assert recovered.phase == "execution"
    assert recovered.allowed_datasets == frozenset({"bound"})


@pytest.mark.parametrize("path", ["single", "streaming"])
def test_pre_refresh_failure_is_sanitized_blocks_tool_and_recovers(monkeypatch, path):
    active = _sequenced_scope_state(["bound"])
    manager = _SequencedScopeManager([
        RuntimeError("sensitive pre refresh detail 9876"),
        active,
        active,
        active,
    ])
    _bind_manager(monkeypatch, manager)
    store = Workspace()
    store.add("bound", pd.DataFrame({"value": [1]}))
    invoked = []
    _install_unsafe_classified_reader(monkeypatch, "pre_refresh_reader", store, invoked)
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.analysis_state = None
    loop.context.workspace = store
    call = ToolCall(id=f"pre-refresh-{path}", name="pre_refresh_reader", arguments={"dataset": "bound"})

    if path == "single":
        loop._invoke_tool(call,0,kernel_request_frame(loop,[(call).name]))
        first_output = loop.messages[-1]["content"]
        loop._invoke_tool(call,0,kernel_request_frame(loop,[(call).name]))
        second_output = loop.messages[-1]["content"]
        serialized_events = ""
    elif path == "streaming":
        first_events = list(loop._process_tool_calls(kernel_response(loop,[call]), round_num=1))
        first_output = loop.messages[-1]["content"]
        second_events = list(loop._process_tool_calls(kernel_response(loop,[call]), round_num=2))
        second_output = loop.messages[-1]["content"]
        serialized_events = json.dumps(first_events + second_events, ensure_ascii=False, default=str)

    assert invoked == ["bound"]
    assert "workspace_scope_guard_error" in first_output
    assert "9876" not in first_output + second_output + serialized_events
    assert loop.context.workspace_scope.phase == "execution"


@pytest.mark.parametrize("path", ["single", "streaming"])
def test_post_tool_refresh_failure_is_sanitized_recorded_and_recovers(monkeypatch, path):
    active = _sequenced_scope_state(["bound"])
    manager = _SequencedScopeManager([
        active,
        active,
        RuntimeError("sensitive post refresh detail 9876"),
        active,
        active,
        active,
    ])
    _bind_manager(monkeypatch, manager)
    store = Workspace()
    store.add("bound", pd.DataFrame({"value": [1]}))
    invoked = []
    _install_unsafe_classified_reader(monkeypatch, "post_refresh_reader", store, invoked)
    loop = AgentLoop(client=object(), session_id="s1")
    loop.context.analysis_state = None
    loop.context.workspace = store
    call = ToolCall(id=f"post-refresh-{path}", name="post_refresh_reader", arguments={"dataset": "bound"})

    if path == "single":
        loop._invoke_tool(call,0,kernel_request_frame(loop,[(call).name]))
        first_output = loop.messages[-1]["content"]
        first_scope = loop.context.workspace_scope
        loop._invoke_tool(call,0,kernel_request_frame(loop,[(call).name]))
        second_output = loop.messages[-1]["content"]
        serialized_events = ""
    elif path == "streaming":
        first_events = list(loop._process_tool_calls(kernel_response(loop,[call]), round_num=1))
        first_output = loop.messages[-1]["content"]
        first_scope = loop.context.workspace_scope
        second_events = list(loop._process_tool_calls(kernel_response(loop,[call]), round_num=2))
        second_output = loop.messages[-1]["content"]
        serialized_events = json.dumps(first_events + second_events, ensure_ascii=False, default=str)

    assert invoked == ["bound", "bound"]
    assert first_scope.phase == "error"
    assert first_scope.error_type == "workspace_scope_guard_error"
    assert "workspace_scope_guard_error" in first_output
    assert "9876" not in first_output + second_output + serialized_events
    assert loop.context.workspace_scope.phase == "execution"
