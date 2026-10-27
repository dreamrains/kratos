"""Publication closure is bookkeeping, never proof of an original result."""

from __future__ import annotations

import pytest

from data_agent.session.task_manager import task_manager


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(task_manager, "_dir", tmp_path / "tasks")
    monkeypatch.setattr(task_manager, "_next_id_val", 0)
    return task_manager


def test_host_closes_open_tasks_at_publication_with_reason(ledger):
    plan = ledger.create_plan(session_id="s3", goal="g", source="analysis_plan")
    t1 = ledger.create("S1", session_id="s3", plan_id=plan["id"],
                       analysis_plan_id="ap1", step_id="S1")
    ledger.start_next_ready_stage3c0b_task(session_id="s3", project_name="")
    t2 = ledger.create("S2", session_id="s3", plan_id=plan["id"],
                       analysis_plan_id="ap1", step_id="S2")

    closed = ledger.close_open_tasks_for_publication(
        session_id="s3", project_name="", reason="superseded_by_publication"
    )

    assert sorted(closed) == sorted([t1["id"], t2["id"]])
    for tid in (t1["id"], t2["id"]):
        task = ledger.get(tid)
        assert task["status"] == "closed_by_publication"
        assert task.get("closure_reason") == "superseded_by_publication"
    assert ledger.get_active_plan_id("s3", "") == plan["id"]  # terminal scope remains read-only


def test_closure_never_touches_other_sessions(ledger):
    plan = ledger.create_plan(session_id="s4", goal="g", source="analysis_plan")
    mine = ledger.create("mine", session_id="s4", plan_id=plan["id"], step_id="S1")
    other = ledger.create("other", session_id="s5", plan_id=plan["id"], step_id="S2")

    closed = ledger.close_open_tasks_for_publication(
        session_id="s4", project_name="", reason="superseded_by_publication"
    )
    assert closed == [mine["id"]]
    assert ledger.get(other["id"])["status"] == "pending"
