"""Golden final-answer quality measurement harness.

Measurement-only layer. Not imported by agent runtime synthesis.
"""

from __future__ import annotations
from typing import Any
from pathlib import Path

import json

GOLDEN_MANIFEST_SCHEMA = "golden_answer_scenarios.v1"
ALLOWED_SOFT_DIMENSIONS = {
    "rigor",
    "insight_depth",
    "guidance",
    "data_explanation",
    "direction_expansion",
    "synthesis",
}


class GoldenManifestError(ValueError):
    pass



class ScenarioNeedsConfirmation(GoldenManifestError):
    """Preserve the actual unresolved card; measurement never chooses for a user."""
    def __init__(self,scenario_id,session_id,confirmation,*,model_id=None):
        super().__init__(f'scenario {scenario_id}: needs an original user confirmation')
        self.details={'session_id':session_id,'model':model_id,'confirmation_id':confirmation.confirmation_id or confirmation.suspension_id,
            'question':confirmation.question,'options':confirmation.options}


def load_golden_manifest(path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise GoldenManifestError(f"malformed golden manifest: {exc}") from exc
    if not isinstance(manifest, dict):
        raise GoldenManifestError("golden manifest root must be an object")
    if manifest.get("schema_version") != GOLDEN_MANIFEST_SCHEMA:
        raise GoldenManifestError(
            f"golden manifest schema_version must be {GOLDEN_MANIFEST_SCHEMA}"
        )
    scenarios = manifest.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        raise GoldenManifestError("golden manifest scenarios must be a non-empty list")
    for index, scenario in enumerate(scenarios):
        if not isinstance(scenario, dict) or not isinstance(scenario.get("id"), str):
            raise GoldenManifestError(f"scenario {index} requires a string id")
        required_files = scenario.get("required_files")
        if (
            not isinstance(required_files, list)
            or not required_files
            or not all(isinstance(name, str) and name for name in required_files)
        ):
            raise GoldenManifestError(
                f"scenario {scenario['id']} has invalid required_files"
            )
        if not isinstance(scenario.get("business_question"), str) or not scenario["business_question"]:
            raise GoldenManifestError(
                f"scenario {scenario['id']} requires a business_question"
            )
        focus = scenario.get("soft_dimension_focus", [])
        if not isinstance(focus, list) or not set(focus).issubset(ALLOWED_SOFT_DIMENSIONS):
            raise GoldenManifestError(
                f"scenario {scenario['id']} has invalid soft_dimension_focus"
            )
        if 'oracles' in scenario and not isinstance(scenario['oracles'],list):
            raise GoldenManifestError(f"scenario {scenario['id']} has invalid independent oracles")
        criteria=scenario.get('independent_criteria',[])
        if not isinstance(criteria,list) or any(not isinstance(value,str) or not value for value in criteria):
            raise GoldenManifestError(f"scenario {scenario['id']} has invalid independent criteria")
    return manifest


import uuid
from datetime import datetime, timezone

from data_agent.agent.answer_quality import measure_evidence, build_judge_context
from data_agent.agent.quality_judge import judge_absolute, judge_pairwise


def evaluate_answer(
    answer_text: str,
    state,
    question: str,
    dimensions: list[str],
    *,
    baseline_answer: str | None = None,
    judge_client=None,
    answer_ref=None,
    oracles=(),
    criteria=(),
) -> dict[str, Any]:
    evidence=measure_evidence(answer_text,state,answer_ref=answer_ref,oracles=oracles,criteria=criteria)
    context=build_judge_context(state,question,evidence=evidence)
    data_brief = context["data_brief"]
    soft: dict[str, Any] = {
        "absolute": judge_absolute(answer_text, question, data_brief, dimensions, client=judge_client),
        "pairwise": None,
    }
    if baseline_answer is not None:
        soft["pairwise"] = judge_pairwise(
            baseline_answer, answer_text, question, data_brief, dimensions, client=judge_client
        )
    return {"evidence":evidence,"soft":soft}


def read_baseline(baseline_dir: Path, scenario_id: str) -> str | None:
    path = baseline_dir / f"{scenario_id}.txt"
    return path.read_text(encoding="utf-8") if path.is_file() else None


def write_baseline(baseline_dir: Path, scenario_id: str, answer_text: str) -> None:
    baseline_dir.mkdir(parents=True, exist_ok=True)
    (baseline_dir / f"{scenario_id}.txt").write_text(answer_text, encoding="utf-8")


def drive_agent_for_scenario(scenario: dict[str, Any], data_dir: Path, *, client=None) -> tuple[str, Any, str | None]:
    from data_agent.tools import discover_tools  # ensure tools registered
    from data_agent.agent.loop import AgentLoop, FinalResponse
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.uploads import create_pending_upload,bind_uploads_to_session,stage_bound_uploads

    discover_tools()
    project_name = f"golden_{scenario['id']}"
    session_id = uuid.uuid4().hex[:12]
    loop = AgentLoop(client=client, session_id=session_id, project_name=project_name)
    # loop.client is the effective client used (passed-in or a default LLMClient),
    # so read the model id from it for traceability.
    agent_model_id = getattr(loop.client, "model_id", None)
    with use_agent_context(loop.context):
        references=[]
        root=data_dir.resolve()
        for name in scenario['required_files']:
            source=(root/name).resolve()
            if not source.is_relative_to(root):
                raise GoldenManifestError(f"scenario {scenario['id']}: original input escapes data_dir")
            with source.open('rb') as stream:references.append(create_pending_upload(source.name,stream))
        uploads=bind_uploads_to_session(session_id,references)
        footer=stage_bound_uploads(loop,uploads)
        original=scenario['business_question']
        result=loop.run_turn_structured(original+('\n\n'+footer if footer else ''))
        if isinstance(result,SuspendedForConfirmation):
            raise ScenarioNeedsConfirmation(scenario['id'],session_id,result,model_id=agent_model_id)
        if isinstance(result, FinalResponse):
            final_text = result.content
        else:
            raise GoldenManifestError(f"scenario {scenario['id']}: no published final answer; session {session_id}")
        accepted=getattr(loop,'_accepted_answer',None)
        if not isinstance(accepted,dict) or accepted.get('body')!=final_text:
            raise GoldenManifestError(f"scenario {scenario['id']}: final response has no matching AcceptedAnswer; session {session_id}")
    state = load_analysis_state(session_id, project_name)
    return final_text, state, agent_model_id


def run_golden_manifest(
    manifest_path: Path,
    data_dir: Path,
    output_root: Path,
    *,
    mode: str = "generate",
    baseline_dir: Path | None = None,
    judge_client=None,
    agent_client=None,
) -> Path:
    manifest = load_golden_manifest(manifest_path)
    generated_at = datetime.now(timezone.utc)
    scenario_results: list[dict[str, Any]] = []
    agent_model_id: str | None = None
    for scenario in manifest["scenarios"]:
        missing = [n for n in scenario["required_files"] if not (data_dir / n).is_file()]
        if missing:
            scenario_results.append({"id": scenario["id"], "status": "missing_required_files", "missing_files": missing})
            continue
        if mode == "generate":
            try:
                answer_text,state,agent_model_id=drive_agent_for_scenario(scenario,data_dir,client=agent_client)
            except ScenarioNeedsConfirmation as exc:
                agent_model_id=exc.details['model']
                scenario_results.append({'id':scenario['id'],'status':'needs_confirmation',
                    'question':scenario['business_question'],**exc.details})
                continue
            except GoldenManifestError as exc:
                scenario_results.append({'id':scenario['id'],'status':'failed',
                    'question':scenario['business_question'],'reason':str(exc)})
                continue
        else:
            raise GoldenManifestError("evaluate mode requires stored answers; use the CLI evaluator")
        baseline = read_baseline(baseline_dir, scenario["id"]) if baseline_dir else None
        evaluation = evaluate_answer(
            answer_text,
            state,
            scenario["business_question"],
            scenario.get("soft_dimension_focus", []),
            baseline_answer=baseline,
            judge_client=judge_client,
            oracles=scenario.get("oracles",[]),criteria=scenario.get("independent_criteria",[]),
        )
        scenario_results.append(
            {
                "id": scenario["id"],
                "status": "evaluated",
                "question": scenario["business_question"],
                "answer_text": answer_text,
                "evaluation": evaluation,
            }
        )
    # Read the actual measured requests, including failures. Empty dimensions
    # must not initialize a judge solely to populate report metadata.
    soft_results = [measurement for row in scenario_results if row['status'] == 'evaluated'
                    for measurement in row['evaluation']['soft'].values() if measurement is not None]
    models = {measurement['response']['model'] for measurement in soft_results
              if measurement['response'] is not None and measurement['response']['model'] is not None}
    judge_model_id = next(iter(models)) if len(models) == 1 else None
    result = {
        "schema_version": "golden_quality_results.v2",
        "generated_at": generated_at.isoformat(),
        "mode": mode,
        "manifest": str(manifest_path.resolve()),
        "data_dir": str(data_dir.resolve()),
        "run": {
            "mode": mode,
            "model": agent_model_id,
            "judge_model": judge_model_id,
            "baseline_ref": str(baseline_dir.resolve()) if baseline_dir else None,
        },
        "scenarios": scenario_results,
        "summary": {status: sum(
            (row.get('evaluation',{}).get('evidence',{}).get('status','not_evaluated')
             if row['status']=='evaluated' else 'failed' if row['status']=='failed' else 'not_evaluated')==status
            for row in scenario_results) for status in ('checked','failed','not_evaluated')},
        "soft_summary": {mode: {status: sum(
            dimension['status'] == status
            for row in scenario_results if row['status'] == 'evaluated'
            for dimension in ((row['evaluation']['soft'][mode] or {}).get('dimensions', {})).values())
            for status in ('checked', 'not_evaluated')} for mode in ('absolute', 'pairwise')},
    }
    result_dir = output_root / generated_at.strftime("%Y%m%dT%H%M%S.%fZ")
    result_dir.mkdir(parents=True, exist_ok=False)
    result_path = result_dir / "results.json"
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result_path
