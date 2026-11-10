from __future__ import annotations

import uuid
from typing import Any

from data_agent.agent.analysis_plan_contracts import STAGE3C0B_CONTRACT_VERSION, validate_analysis_plan_contract
from data_agent.session.task_manager import TaskManager
from data_agent.agent.publication.deliveries import OPEN_KINDS


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (int, float, bool)):
        return str(value)
    return ""


def _step_subject(step: dict[str, Any], index: int) -> str:
    # A native step already names its actual producer. The user goal remains
    # in the original plan/details; it is not copied into every progress card.
    from data_agent.tools.registry import registry
    tool = registry.get(step.get('method', ''))
    if tool is not None:
        label = tool.description.split('。',1)[0].split('\n',1)[0].split('（',1)[0].split('：',1)[0].strip()
        sources=[_text(name) for name in step.get('dataset_inputs',[]) if _text(name)]
        params=step.get('method_parameters') or {}
        metrics=params.get('metrics',[])
        if not isinstance(metrics,list):metrics=[metrics]
        fields=[_text(m.get('name') if isinstance(m,dict) else m) for m in metrics]
        fields += [_text(params.get('y_col'))] if params.get('y_col') else []
        fields=list(dict.fromkeys(value for value in fields if value))
        subject=('、'.join(sources)+'：' if sources else '')+label
        return subject+(' · '+'、'.join(fields) if fields else '')
    return (
        _text(step.get("task"))
        or _text(step.get("subject"))
        or _text(step.get("title"))
        or _text(step.get("goal"))
        or f"Analysis step {index}"
    )


def _matches_existing_projection(task: dict[str, Any], *, analysis_plan_id: str, workflow_id: str, analysis_spec_id: str) -> bool:
    if analysis_plan_id and task.get("analysis_plan_id") == analysis_plan_id:
        return True
    if workflow_id and task.get("workflow_id") == workflow_id:
        return True
    return bool(analysis_spec_id and task.get("analysis_spec_id") == analysis_spec_id)


def _find_step_duplicate(
    manager: TaskManager,
    *,
    session_id: str,
    project_name: str,
    task_plan_id: str,
    analysis_plan_id: str,
    step_id: str,
) -> dict[str, Any] | None:
    for task in manager.list_for_scope(session_id=session_id, project_name=project_name):
        if task.get("plan_id") != task_plan_id:
            continue
        if task.get("analysis_plan_id") != analysis_plan_id:
            continue
        if task.get("step_id") != step_id:
            continue
        if task.get("status") in ("deleted", "archived", "superseded"):
            continue
        return task
    return None


def project_plan_to_workflow_tasks(
    manager: TaskManager,
    plan: dict[str, Any],
    *,
    session_id: str,
    project_name: str = "",
    source: str = "analysis_plan",
) -> dict[str, Any]:
    """Reconcile one validated plan and its task graph as one transaction."""
    with manager.plan_transaction():
        return _project_plan_to_workflow_tasks(
            manager, plan, session_id=session_id, project_name=project_name, source=source,
        )


def _project_plan_to_workflow_tasks(
    manager: TaskManager,
    plan: dict[str, Any],
    *,
    session_id: str,
    project_name: str,
    source: str,
) -> dict[str, Any]:
    if plan.get("contract_version") != STAGE3C0B_CONTRACT_VERSION:
        return {
            "created": 0,
            "reused": 0,
            "task_ids": [],
            "error": "legacy_plan_display_only",
        }

    method_plan = plan.get("method_plan")
    if not isinstance(method_plan, list) or not method_plan:
        return {
            "created": 0,
            "reused": 0,
            "task_ids": [],
            "error": "missing_method_plan",
        }
    if any(not isinstance(step, dict) for step in method_plan):
        return {
            "created": 0,
            "reused": 0,
            "task_ids": [],
            "error": "invalid_method_plan_step",
        }

    # A workflow projects a host-validated plan; it must not reapply an already
    # committed requirement repair without that transaction's original state.
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication.contracts import ContractError
    from copy import deepcopy
    context = get_current_context()
    current = getattr(getattr(context, "analysis_state", None), "analysis_plan", None)
    if context is not None and context.session_id == session_id and current == plan and current.get("plan_sha256"):
        plan = deepcopy(current)
    else:
        validation = validate_analysis_plan_contract(plan)
        if not validation.ok:
            return {"created": 0, "reused": 0, "task_ids": [], "error": validation.error_type}
        plan = validation.plan
    method_plan = [step for step in plan["method_plan"] if any(d["kind"] not in OPEN_KINDS for d in step["required_deliveries"])]
    plan_id = plan["id"]
    workflow_id = _text(plan.get("workflow_id")) or f"wf_{uuid.uuid4().hex[:8]}"
    analysis_spec_id = _text(plan.get("id"))

    active_tasks = manager.list_active_for_scope(
        session_id=session_id,
        project_name=project_name,
    )
    matching_active = [
        task for task in active_tasks
        if task.get("plan_id")
        and task.get("task_kind") == "plan_task" and task.get("status")!="closed_by_publication"
        if _matches_existing_projection(
            task,
            analysis_plan_id=plan_id,
            workflow_id=_text(plan.get("workflow_id")),
            analysis_spec_id=analysis_spec_id,
        )
    ]
    if not method_plan and not matching_active:
        return {"created":0,"reused":0,"task_ids":[],"reason":"answer_obligations_only"}
    if matching_active:
        existing_workflow_id = _text(matching_active[0].get("workflow_id"))
        if existing_workflow_id:
            workflow_id = existing_workflow_id
        plan_record = {
            "id": matching_active[0].get("plan_id", ""),
            "version": matching_active[0].get("plan_version", 1),
        }
    else:
        plan_record = manager.create_plan(
            session_id=session_id,
            project_name=project_name,
            goal=_text(plan.get("goal")),
            source=source,
            analysis_spec_id=analysis_spec_id,
            workflow_id=workflow_id,
        )

    created: list[dict[str, Any]] = []
    reused: list[dict[str, Any]] = []
    by_step_id: dict[str, dict[str, Any]] = {}

    for index, step in enumerate(method_plan, 1):
        if not isinstance(step, dict):
            continue
        explicit_step_id = _text(step.get("step_id"))
        step_id = explicit_step_id or f"step_{index}"
        if explicit_step_id:
            duplicate = _find_step_duplicate(
                manager,
                session_id=session_id,
                project_name=project_name,
                task_plan_id=plan_record["id"],
                analysis_plan_id=plan_id,
                step_id=step_id,
            )
        else:
            duplicate = manager.find_duplicate_task(
                session_id=session_id,
                plan_id=plan_record["id"],
                subject=_step_subject(step, index),
                analysis_spec_id=analysis_spec_id,
            )
        if duplicate:
            appended=sorted(duplicate.get("required_delivery_ids",[]))!=sorted(d["id"] for d in step["required_deliveries"] if d["kind"] not in OPEN_KINDS)
            updated = manager.update(
                duplicate["id"],
                subject=_step_subject(step,index)[:120],
                **({"status":"pending"} if appended and duplicate.get("status")=="completed" else {}),
                description=_text(step.get("expected_output")),
                workflow_id=workflow_id,
                project_name=project_name,
                stage="execute",
                node_type=_text(step.get("node_type")) or "analysis",
                analysis_spec_id=analysis_spec_id,
                analysis_plan_id=plan_id,
                step_id=step_id,
                plan_sha256=plan.get("plan_sha256", ""),
                requirement_ids=list(step.get("requirement_ids") or []),
                required_delivery_ids=[d["id"] for d in step.get("required_deliveries", []) if d["kind"] not in OPEN_KINDS],
                dataset_inputs=list(step.get("dataset_inputs") or []),
                dataset_contract_ids=list(step.get("dataset_contract_ids") or []),
                combination_mode=_text(step.get("combination_mode")),
                required_evidence_step_ids=list(step.get("required_evidence_step_ids") or []),
                required_data=list(step.get("dataset_inputs") or []),
                expected_output=_text(step.get("expected_output")),
                required_capability=_text(step.get("required_capability")),
                evidence_requirements=list(step.get("evidence_requirements") or []),
                confirmation_policy=step.get("confirmation_policy") or {},
            )
            duplicate = updated or duplicate
            reused.append(duplicate)
            by_step_id[step_id] = duplicate
            continue
        task = manager.create(
            subject=_step_subject(step, index)[:120],
            description=_text(step.get("expected_output")),
            session_id=session_id,
            workflow_id=workflow_id,
            project_name=project_name,
            stage="execute",
            node_type=_text(step.get("node_type")) or "analysis",
            analysis_spec_id=analysis_spec_id,
            analysis_plan_id=plan_id,
            step_id=step_id,
            plan_sha256=plan.get("plan_sha256", ""),
            requirement_ids=list(step.get("requirement_ids") or []),
            required_delivery_ids=[d["id"] for d in step.get("required_deliveries", []) if d["kind"] not in OPEN_KINDS],
            dataset_inputs=list(step.get("dataset_inputs") or []),
            dataset_contract_ids=list(step.get("dataset_contract_ids") or []),
            combination_mode=_text(step.get("combination_mode")),
            required_evidence_step_ids=list(step.get("required_evidence_step_ids") or []),
            required_data=list(step.get("dataset_inputs") or []),
            expected_output=_text(step.get("expected_output")),
            required_capability=_text(step.get("required_capability")),
            evidence_requirements=list(step.get("evidence_requirements") or []),
            confirmation_policy=step.get("confirmation_policy") or {},
            plan_id=plan_record["id"],
            plan_version=plan_record.get("version", 1),
            plan_status="active",
            task_kind="plan_task",
            source=source,
        )
        created.append(task)
        by_step_id[step_id] = task

    for task in active_tasks:
        if (task.get("session_id") == session_id
                and task.get("project_name", "") == project_name
                and task.get("plan_id") == plan_record["id"]
                and task.get("analysis_plan_id") == plan_id
                and task.get("task_kind") == "plan_task"
                and task.get("step_id") not in by_step_id
                and task.get("status") in {"pending", "blocked", "in_progress"}):
            # A removed producer is history, never another runnable candidate.
            # Completed originals and other owners' tasks remain untouched.
            manager.update(task["id"], status="superseded", plan_status="superseded",
                           superseded_by=plan.get("plan_sha256") or plan_id)

    current_tasks = created + reused
    for task in current_tasks:
        if task.get("status") == "completed":
            # Completion belongs to current verified deliveries, not a reused
            # step name or an old plan digest. Removed completed history is not
            # in this current projection and is deliberately left unchanged.
            projection = manager._task_delivery_projection(task)
            required = task.get("required_delivery_ids", [])
            if not required or any(d not in projection or projection[d]["gap"] is not None for d in required):
                raise ContractError("workflow_completion_binding", "已完成步骤缺少当前计划的有效交付证明。")
    for task in current_tasks:
        task["blocks"], task["blockedBy"] = [], []
    for task in current_tasks:
        for dependency_step in task.get("required_evidence_step_ids") or []:
            dependency = by_step_id.get(dependency_step)
            if dependency is None:
                raise ContractError("workflow_dependency_binding", "当前步骤依赖未投影为同计划任务。")
            if dependency.get("status") != "completed":
                task["blockedBy"].append(dependency["id"])
                dependency["blocks"].append(task["id"])
    # Replace both operational directions, not their union with an old plan.
    # The original transaction restores all files if any part cannot be saved.
    for task in current_tasks:
        task["blocks"] = sorted(set(task["blocks"]))
        task["blockedBy"] = sorted(set(task["blockedBy"]))
        manager._save(task)

    started_task_id = manager.start_next_ready_stage3c0b_task(
        session_id=session_id,
        project_name=project_name,
        plan_id=plan_record["id"],
    )
    started_task = manager.get(started_task_id) if started_task_id else None

    return {
        "workflow_id": workflow_id,
        "plan_id": plan_record["id"],
        "analysis_plan_id": plan_id,
        "created": len(created),
        "reused": len(reused),
        "task_ids": [task["id"] for task in created + reused],
        "started_task_id": started_task_id,
        "current_step": ({
            "step_id": started_task.get("step_id"),
            "dataset_inputs": list(started_task.get("dataset_inputs") or []),
            "combination_mode": started_task.get("combination_mode"),
        } if isinstance(started_task, dict) else None),
    }
