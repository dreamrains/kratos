"""Task management tools.

Ordinary task metadata and dependencies coexist with host-owned analysis tasks.
"""

from __future__ import annotations

import json
from typing import Optional

from data_agent.session.task_manager import task_manager
from data_agent.tools.registry import registry
from data_agent.agent.operation_contracts import (
    TASK_HOST_FIELDS, task_json_value, task_workflow_fields, single_task_update_fields,
    ordinary_task_creation_fields,
)
from data_agent.agent.authorization_contracts import task_id_argument_schema
from data_agent.agent.operation_effects import operation_deliveries


def _context():
    try:
        from data_agent.agent.context import get_current_context
        return get_current_context()
    except Exception:
        return None


def _session_id() -> str:
    ctx = _context()
    if ctx is not None:
        return ctx.session_id
    from data_agent.agent.publication.contracts import ContractError
    raise ContractError("task_context", "任务操作需要当前明确的会话上下文。")


def _project_name() -> str:
    ctx = _context()
    if ctx is not None and ctx.project_name:
        return ctx.project_name
    return ""


def _scoped_task(task_id):
    if type(task_id) is not int:
        return None
    return task_manager.get_for_scope(task_id, _session_id(), _project_name())


def _scope_error() -> str:
    # Do not reveal whether a foreign task exists, its content, or its owner.
    return json.dumps({"error": "Task not found in current scope", "error_type": "task_scope_not_found"})


def _foreign_creation_scope(fields: dict) -> bool:
    return bool(
        (_session_id() and fields.get("session_id", _session_id()) != _session_id())
        or (_context() is not None and fields.get("project_name", _project_name()) != _project_name())
    )


def _update_scope_error(update: dict) -> str | None:
    current = _scoped_task(update.get("task_id", 0))
    if current is None:
        return _scope_error()
    if any(key in update and update[key] != current.get(key, "") for key in ("session_id", "project_name")):
        return _scope_error()
    for key in ("addBlocks", "addBlockedBy"):
        value = task_json_value(update.get(key))
        if value is None:
            continue
        if not isinstance(value, list) or any(type(tid) is not int or tid <= 0 for tid in value):
            return json.dumps({"error": key + " must be a JSON array of positive task IDs"})
        if any(_scoped_task(tid) is None for tid in value):
            return _scope_error()
    return None


@registry.register(
    name="task_create",
    declare=lambda context, args: operation_deliveries(context, args, 'task_create'),
    description=(
        "创建本会话的普通待办任务，支持单个任务和批量 tasks JSON。"
        "单个或批量恰一项返回唯一task.id；同响应后继可用producer_index和固定[task,id]引用，多项不猜首项。"
        "分析计算的执行任务由原请求及实际工具准入登记。"
    ),
    schema_overrides={
        "tasks": {"description": '批量创建模式：JSON 数组 [{"subject": "...", "description": "..."}]'},
    },
)
def task_create(
    subject: str = "",
    description: str = "",
    tasks: str = "",
    workflow_id: str = "",
    project_name: str = "",
    stage: str = "",
    node_type: str = "",
    analysis_spec_id: str = "",
    required_data: str = "",
    expected_output: str = "",
    evidence_ids: str = "",
    confirmation_ids: str = "",
    required_capability: str = "",
    evidence_requirements: str = "",
    confirmation_policy: str = "",
) -> str:
    with task_manager.plan_transaction():
        if project_name and _foreign_creation_scope({"project_name": project_name}):
            return _scope_error()

        common_fields = ordinary_task_creation_fields(locals(), _project_name())

        if tasks:
            try:
                task_list_data = json.loads(tasks)
            except json.JSONDecodeError:
                return json.dumps({"error": "tasks 必须是有效的 JSON 数组"}, ensure_ascii=False)
            if not isinstance(task_list_data, list):
                return json.dumps({"error": "tasks 必须是 JSON 数组"}, ensure_ascii=False)

            # Check the entire batch before plan supersession or the first write.
            if any(isinstance(t, dict) and _foreign_creation_scope(t) for t in task_list_data):
                return _scope_error()

            if any(not isinstance(t, dict) or not isinstance(t.get("subject"), str) or not t["subject"] for t in task_list_data):
                return json.dumps({"error": "tasks 每项须包含非空 subject"}, ensure_ascii=False)
            if any(TASK_HOST_FIELDS.intersection(t) for t in task_list_data):
                return json.dumps({"error": "Analysis execution bindings are host-owned; use the original business transaction and native tools"})
            if any(set(t)-{'subject','description','session_id'}-task_workflow_fields(t).keys() for t in task_list_data):
                return json.dumps({"error": "tasks 包含未声明的任务字段"}, ensure_ascii=False)

            created = []
            for t in task_list_data:
                if not isinstance(t, dict):
                    continue
                fields = ordinary_task_creation_fields(locals(), _project_name(), t)
                task = task_manager.create(
                    subject=t.get("subject", ""),
                    description=t.get("description", ""),
                    session_id=t.get("session_id") or _session_id(),
                    **fields,
                )
                created.append(task)
            return json.dumps({
                "created": len(created),
                "plan_id": common_fields.get("plan_id", ""),
                "tasks": created,
                **({'task': {'id': created[0]['id']}} if len(created) == 1 else {}),
            }, ensure_ascii=False, indent=2)

        if not subject:
            return json.dumps({"error": "subject 不能为空"}, ensure_ascii=False)
        task = task_manager.create(
            subject=subject,
            description=description,
            session_id=_session_id(),
            **common_fields,
        )
        return json.dumps({**task, 'task': {'id': task['id']}}, ensure_ascii=False, indent=2)


@registry.register(
    name="task_update",
    declare=lambda context, args: operation_deliveries(context, args, 'task_update'),
    description=(
        "更新任务状态和分析工作流字段。status 可选：pending/blocked/in_progress/completed/failed/superseded/archived/deleted。"
        "支持批量 updates JSON。"
    ),
    schema_overrides={
        "task_id": task_id_argument_schema(),
        "status": {"description": "可选状态：pending/blocked/in_progress/completed/failed/superseded/archived/deleted"},
        "updates": {"description": '批量更新模式：JSON 数组 [{"task_id": 1, "status": "completed"}]；status 可用 pending/blocked/in_progress/completed/failed/superseded/archived/deleted'},
    },
)
def task_update(
    task_id: int = 0,
    status: str = "",
    owner: str = "",
    addBlocks: Optional[str] = None,
    addBlockedBy: Optional[str] = None,
    updates: str = "",
    result_summary: str = "",
    evidence_ids: str = "",
    confirmation_ids: str = "",
    limitations: str = "",
    confidence: str = "",
    stage: str = "",
    node_type: str = "",
    expected_output: str = "",
    required_capability: str = "",
    evidence_requirements: str = "",
    confirmation_policy: str = "",
) -> str:
    with task_manager.plan_transaction():
        if updates:
            try:
                update_list = json.loads(updates)
            except json.JSONDecodeError:
                return json.dumps({"error": "updates 必须是有效的 JSON 数组"}, ensure_ascii=False)
            if not isinstance(update_list, list):
                return json.dumps({"error": "updates 必须是 JSON 数组"}, ensure_ascii=False)
            if any(not isinstance(update, dict) for update in update_list):
                return json.dumps({"error": "updates 每项必须是对象"}, ensure_ascii=False)
            if any(set(update)-{'task_id','status','owner','addBlocks','addBlockedBy'}-task_workflow_fields(update).keys()
                   for update in update_list):
                return json.dumps({"error": "updates 包含未声明的任务字段"}, ensure_ascii=False)

            # Foreign IDs and dependency endpoints must fail before any batch write.
            for update in update_list:
                if isinstance(update, dict):
                    error = _update_scope_error(update)
                    if error:
                        return error

            # A model may annotate or explicitly fail a scoped step. The plan's
            # identity, dataset bindings and dependencies are host-owned.
            for u in update_list:
                current=_scoped_task(u.get("task_id",0))
                if (TASK_HOST_FIELDS.intersection(u) or current
                        and task_manager._is_stage3c0b_scoped_task(current)
                        and {'addBlocks', 'addBlockedBy'}.intersection(u)):
                    return json.dumps({"error":"Scoped task bindings are owned by the validated analysis plan"})
            results = []
            for u in update_list:
                if not isinstance(u, dict):
                    continue
                tid = u.get("task_id")
                if not tid:
                    continue
                task = task_manager.update(
                    tid,
                    status=u.get("status"),
                    owner=u.get("owner"),
                    addBlocks=task_json_value(u.get("addBlocks")),
                    addBlockedBy=task_json_value(u.get("addBlockedBy")),
                    **task_workflow_fields(u),
                )
                if task:
                    results.append(task)
            return json.dumps({"updated": len(results), "tasks": results}, ensure_ascii=False, indent=2)

        if not task_id:
            return json.dumps({"error": "task_id 不能为空"}, ensure_ascii=False)

        error = _update_scope_error({"task_id": task_id, "addBlocks": addBlocks, "addBlockedBy": addBlockedBy})
        if error:
            return error
        current = _scoped_task(task_id)
        if current and task_manager._is_stage3c0b_scoped_task(current) and (addBlocks or addBlockedBy):
            return json.dumps({"error":"Scoped dependencies are owned by the validated analysis plan"})
        fields = single_task_update_fields(locals())
        task = task_manager.update(
            task_id,
            status=status or None,
            owner=owner or None,
            addBlocks=task_json_value(addBlocks),
            addBlockedBy=task_json_value(addBlockedBy),
            **fields,
        )
        if task is None:
            return json.dumps({"error": f"Task {task_id} not found"}, ensure_ascii=False)
        return json.dumps(task, ensure_ascii=False, indent=2)


@registry.register(
    name="task_get",
    declare=lambda context, args: operation_deliveries(context, args, 'task_get'),
    description="获取指定任务详情。task_id也可引用本次完整响应前序task_create：{producer_index:零起始位置,result_path:[task,id]}。",
    schema_overrides={"task_id": task_id_argument_schema()},
)
def task_get(task_id: int) -> str:
    task = _scoped_task(task_id)
    if task is None:
        return _scope_error()
    return json.dumps(task, ensure_ascii=False, indent=2)


@registry.register(
    name="task_list",
    description="列出本会话／项目的可见普通待办及当前分析任务状态。",
)
def task_list() -> str:
    return task_manager.format_list(session_id=_session_id(), project_name=_project_name())
