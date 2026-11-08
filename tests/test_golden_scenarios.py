"""Golden scenario harness for consulting-style analysis flows.

These tests use a deterministic fake LLM client to drive the real AgentLoop and
real lightweight tools. They assert structured artifacts instead of snapshotting
free-form text.
"""

from __future__ import annotations

import json
import hashlib
from dataclasses import dataclass, field
from unittest.mock import patch
from pathlib import Path
from typing import Any

import pandas as pd

from data_agent.agent.context import use_agent_context
from data_agent.agent.intent import plan_turn_intent
from data_agent.agent.loop import AgentLoop
from data_agent.agent.analysis_state import AnalysisSessionState, load_analysis_state
from data_agent.agent.method_playbooks import select_playbooks
from data_agent.llm.client import Response, ToolCall
from data_agent.session.task_manager import task_manager
from data_agent.session.workspace import workspace
from data_agent.tools.registry import registry

# Import only lightweight tools needed by the harness. This registers the tools
# without requiring the full analytics dependency stack.
from data_agent.tools import analysis_flow as _analysis_flow  # noqa: F401
from data_agent.tools import eda as _eda  # noqa: F401
from data_agent.tools import task_tools as _task_tools  # noqa: F401


@dataclass
class ScenarioCase:
    name: str
    user_input: str
    responses: list[Response]
    datasets: dict[str, pd.DataFrame] = field(default_factory=dict)
    expected_intent: str = ""
    expected_playbook: str = ""


@dataclass
class ToolTrace:
    name: str
    params: dict[str, Any]
    summary: str = ""
    duration_ms: float = 0.0
    error: str = ""


@dataclass
class ScenarioResult:
    case: ScenarioCase
    final_text: str
    state: AnalysisSessionState
    tasks: list[dict[str, Any]]
    traces: list[ToolTrace]
    answer: dict[str, Any] = field(default_factory=dict)


class FakeLLMClient:
    """Original scripted business actions use the actual native turn contract."""
    def __init__(self, case):
        from tests.support.publication_runtime import _NativeProductModel
        actions=[(call.name,call.arguments) for response in case.responses for call in response.tool_calls]
        text=next(response.text for response in reversed(case.responses) if not response.has_tool_calls)
        tool,args=actions[-1] if actions else (None,None)
        original_permissions={
            'I want to evaluate whether a savings card should keep operating. What data do I need?':('record_data_requirement','task_create','tool_search'),
            '为什么收入下降':'all',
            '分析转化漏斗哪里流失最大':'all',
        }
        assert case.user_input in original_permissions,'Unreviewed golden input has no permission fallback'
        self.native=_NativeProductModel(case.user_input,None,tool,args,[],actions[:-1],
            business_datasets=list(case.datasets),expected_root_kind="result" if case.datasets else "explanation",terminal_content=[{
                'purpose':'interpretation' if case.datasets else 'knowledge','text':text}],authorization_permissions=original_permissions[case.user_input])
        self.calls=[]
    def chat(self,messages,tools=None,system=None):
        self.calls.append({'messages':messages,'tools':tools,'system':system})
        return self.native.chat(messages,tools=tools,system=system or '')


class ToolTraceRecorder:
    def __init__(self):
        self.enabled = False
        self.traces: list[ToolTrace] = []
        registry.add_before_hook(self._before)
        registry.add_after_hook(self._after)

    def __enter__(self):
        self.enabled = True
        return self

    def __exit__(self, exc_type, exc, tb):
        self.enabled = False

    def _before(self, name: str, params: dict) -> None:
        if self.enabled:
            self.traces.append(ToolTrace(name=name, params=dict(params)))

    def _after(self, name: str, params: dict, result, duration_ms: float) -> None:
        if not self.enabled:
            return
        for trace in reversed(self.traces):
            if trace.name == name and trace.params == dict(params) and not trace.summary:
                trace.summary = result.to_cli()
                trace.duration_ms = duration_ms
                if trace.summary.startswith('{"error"'):
                    trace.error = trace.summary
                return


def tc(name: str, arguments: dict[str, Any]) -> ToolCall:
    return ToolCall(id=f"tc_{name}_{abs(hash(json.dumps(arguments, sort_keys=True, ensure_ascii=False))) % 100000}", name=name, arguments=arguments)


def tool_response(*calls: ToolCall) -> Response:
    return Response(text="", tool_calls=list(calls))


def text_response(text: str) -> Response:
    return Response(text=text)


def run_scenario(case: ScenarioCase, tmp_path: Path, *, client_factory=FakeLLMClient) -> ScenarioResult:
    from data_agent import config
    from data_agent.config import AgentConfig

    old_cfg = config._config
    old_task_dir = task_manager._dir
    old_next_id = task_manager._next_id_val

    # Keep Windows artifact paths below MAX_PATH while retaining per-case isolation.
    case_key = hashlib.sha256((case.name + ":" + tmp_path.name).encode("utf-8")).hexdigest()[:8]
    case_root = tmp_path.parent / "g" / case_key
    config._config = AgentConfig(PROJECT_DIR=case_root / "project", SESSIONS_DIR=case_root / "sessions")
    task_manager._dir = case_root / "tasks"
    task_manager._next_id_val = 0

    try:
        author = client_factory(case)
        loop = AgentLoop(client=author, auxiliary_llm_client=author, session_id=f"g_{case_key}", project_name=case.name)
        with use_agent_context(loop.context):
            for name, df in case.datasets.items():
                workspace.add(name, df)

        recorder = ToolTraceRecorder()
        # The classifier/playbook unit checks below remain independent. The
        # normal chain uses original source admission and public native tools.
        if case.datasets:
            from data_agent.tools.data_io import _record_trust_workflow
            with use_agent_context(loop.context):
                for name,df in case.datasets.items():
                    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset=name,df=df,applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
        with recorder:
            final_text = loop.run_turn(case.user_input)

        state = load_analysis_state(loop.session_id, case.name)
        tasks = task_manager.list_for_scope(session_id=loop.session_id, project_name=case.name)
        from data_agent.session.history import load_session
        from data_agent.agent.publication.runtime import read_answer
        terminal = load_session(loop.session_id)["messages"][-1]
        answer = read_answer(loop.session_id, terminal["answer_ref"])
        assert answer["body"] == final_text and all(o["status"]=="answered" for o in answer["requirement_outcomes"])
        return ScenarioResult(case=case, final_text=final_text, state=state, tasks=tasks, traces=recorder.traces, answer=answer)
    finally:
        config._config = old_cfg
        task_manager._dir = old_task_dir
        task_manager._next_id_val = old_next_id


@patch("data_agent.agent.intent._try_llm_classify",lambda *a,**kw: None)
@patch("data_agent.agent.llm_playbook.select_playbook_llm",lambda *a,**kw: None)
def assert_intent(case: ScenarioCase):
    context = "\n".join(
        f"- {name}: {len(df)} rows x {len(df.columns)} cols, columns: {', '.join(map(str, df.columns))}"
        for name, df in case.datasets.items()
    )
    intent = plan_turn_intent(case.user_input, context)
    assert intent.intent_type == case.expected_intent
    if case.expected_playbook:
        selection = select_playbooks(case.user_input, intent, None, context)
        assert selection.primary_playbook_id == case.expected_playbook


def assert_state(result: ScenarioResult, *, has_requirement=False, has_spec=False, min_evidence=0):
    if has_requirement:
        assert result.state.data_requirements, "expected at least one DataRequirement"
    if has_spec:
        assert result.state.analysis_spec is not None, "expected AnalysisSpec"
    assert len(result.state.evidence_records) >= min_evidence


def assert_task_workflow(result: ScenarioResult, *, min_tasks: int, node_types: set[str] | None = None):
    workflow_tasks = [t for t in result.tasks if t.get("workflow_id") or t.get("node_type")]
    assert len(workflow_tasks) >= min_tasks
    if node_types:
        present = {t.get("node_type") for t in workflow_tasks}
        assert node_types <= present


def assert_legacy_spec_is_display_only(result: ScenarioResult):
    assert result.state.analysis_spec is not None
    assert result.state.analysis_spec.get("contract_version") is None
    workflow_tasks = [t for t in result.tasks if t.get("workflow_id") or t.get("node_type")]
    assert workflow_tasks and all(t["status"] in {"completed","closed_by_publication"} for t in workflow_tasks)
    assert all(t["analysis_plan_id"] == result.state.analysis_plan["id"] for t in workflow_tasks)


def assert_tool_trace(result: ScenarioResult, *, includes: set[str]):
    names = {trace.name for trace in result.traces}
    assert includes <= names


def assert_evidence_contains(result: ScenarioResult, required_terms: list[str], confidence: str | None = None):
    evidence_text = json.dumps(result.state.evidence_records, ensure_ascii=False).lower()
    for term in required_terms:
        assert term.lower() in evidence_text
    if confidence:
        assert f'"confidence": "{confidence}"' in evidence_text


def assert_final_boundary(result: ScenarioResult, required_terms: list[str]):
    text = result.final_text.lower()
    for term in required_terms:
        assert term.lower() in text
    forbidden = ["proves causality", "definitely caused", "guaranteed"]
    assert not any(term in text for term in forbidden)


def savings_card_case() -> ScenarioCase:
    requirement = {
        "goal": "evaluate whether the savings card should operate long term",
        "must_have_data": ["card purchase records", "orders", "subsidy cost", "comparable non-card users"],
        "recommended_data": ["channel", "city", "user tenure", "retention"],
        "optional_data": ["survey feedback"],
        "missing_limitations": ["without a comparable control group, the conclusion is not causal"],
        "minimum_viable_analysis": "compare card users before/after purchase and benchmark against non-card users",
    }
    planning_task = {
        "subject": "prepare evaluation data requirements",
        "description": "List before-after, comparable non-card group and cost fields, and their limitations.",
        "workflow_id": "wf_savings_card",
        "stage": "scope",
        "node_type": "analysis",
        "expected_output": "data requirements and method limitations",
    }
    return ScenarioCase(
        name="golden_savings_card",
        user_input="I want to evaluate whether a savings card should keep operating. What data do I need?",
        expected_intent="data_requirement",
        expected_playbook="evaluation_causal",
        responses=[
            tool_response(
                tc("record_data_requirement", {"requirement_json": json.dumps(requirement)}),
                tc("task_create", planning_task),
            ),
            text_response(
                "Use card purchase, orders, subsidy cost, and a comparable non-card group. "
                "Limitation: without a comparable control group this is not causal. Confidence is medium until data is provided."
            ),
        ],
    )


def revenue_decline_case() -> ScenarioCase:
    df = pd.DataFrame({
        "month": ["2026-01", "2026-01", "2026-02", "2026-02",
                  "2026-03", "2026-03", "2026-04", "2026-04"],
        "channel": ["organic", "paid"] * 4,
        "revenue": [1200, 900, 1180, 850, 1170, 700, 1160, 620],
        "users": [100, 85, 98, 82, 97, 76, 96, 70],
    })
    spec = {
        "goal": "explain revenue decline",
        "question_type": "diagnostic",
        "metrics": ["revenue", "users", "arpu"],
        "dimensions": ["month", "channel"],
        "time_scope": "monthly",
        "required_data": ["revenue by month and channel"],
        "method_plan": [
            {"step": "compare revenue before and after the decline", "node_type": "analysis", "required_capability": "analysis.period_compare", "expected_output": "overall revenue delta"},
            {"step": "decompose revenue by channel", "node_type": "analysis", "required_capability": "analysis.dimension_decomposition", "expected_output": "channel contribution"},
            {"step": "exclude candidate factors with weak contribution", "node_type": "evidence", "required_capability": "artifact.evidence_record", "expected_output": "bounded driver conclusion"},
        ],
        "limitations": ["synthetic sample; attribution is descriptive, not causal"],
    }
    evidence = {
        "claim": "paid channel is the main contributor to the decline",
        "dataset": "main",
        "method": "period comparison and channel decomposition",
        "tool_calls": ["compare_periods"],
        "result_summary": "paid revenue fell from 1750 to 1320 across matched two-month windows while organic moved from 2380 to 2330; price/user mix still needs validation",
        "limitations": ["descriptive attribution only", "small synthetic sample"],
        "confidence": "medium",
    }
    return ScenarioCase(
        name="golden_revenue_decline",
        user_input="为什么收入下降",
        datasets={"main": df},
        expected_intent="directed_analysis",
        expected_playbook="driver_decomposition",
        responses=[
            tool_response(
                tc("record_analysis_spec", {"spec_json": json.dumps(spec)}),
                tc("compare_periods", {
                    "name": "main", "date_col": "month", "metrics": "revenue,users",
                    "period_a": "2026-01-01~2026-02-28",
                    "period_b": "2026-03-01~2026-04-30", "dimensions": "channel",
                }),
                tc("record_evidence_record", {"record_json": json.dumps(evidence)}),
            ),
            text_response(
                "Conclusion: paid channel appears to be the largest contributor. "
                "Limitation: this is descriptive attribution, not proof of causality. Confidence: medium."
            ),
        ],
    )


def funnel_case() -> ScenarioCase:
    df = pd.DataFrame({
        "step": ["visit", "signup", "trial", "pay"],
        "count": [1000, 620, 300, 120],
    })
    spec = {
        "goal": "identify the largest funnel drop",
        "question_type": "diagnostic",
        "metrics": ["step_conversion", "overall_conversion"],
        "dimensions": [],
        "time_scope": "current sample",
        "required_data": ["funnel step counts"],
        "method_plan": [
            {"subject": "run funnel_analysis on step counts", "node_type": "analysis", "required_capability": "analysis.funnel", "expected_output": "largest drop step"},
            {"subject": "record funnel evidence", "node_type": "evidence", "required_capability": "artifact.evidence_record", "expected_output": "conversion limitation"},
        ],
        "limitations": ["aggregate counts do not prove user-level journey order"],
    }
    evidence = {
        "claim": "the largest drop is signup to trial",
        "dataset": "main",
        "method": "planned funnel_analysis on aggregate step counts",
        "tool_calls": ["funnel_analysis"],
        "result_summary": "signup to trial keeps 300/620 users, lower than visit to signup; pay conversion also needs cohort validation",
        "limitations": ["aggregate data lacks user-level sequencing"],
        "confidence": "medium",
    }
    return ScenarioCase(
        name="golden_funnel_conversion",
        user_input="分析转化漏斗哪里流失最大",
        datasets={"main": df},
        expected_intent="directed_analysis",
        expected_playbook="funnel_conversion",
        responses=[
            tool_response(
                tc("record_analysis_spec", {"spec_json": json.dumps(spec)}),
                tc("funnel_analysis", {
                    "name": "main", "mode": "aggregate", "step_col": "step",
                    "count_col": "count", "steps": "visit,signup,trial,pay",
                }),
                tc("record_evidence_record", {"record_json": json.dumps(evidence)}),
            ),
            text_response(
                "The largest visible drop is signup to trial. Limitation: aggregate counts do not prove user-level paths. Confidence: medium."
            ),
        ],
    )


def test_golden_savings_card_effect_evaluation(tmp_path):
    case = savings_card_case()
    assert_intent(case)
    result = run_scenario(case, tmp_path)

    assert_state(result, has_requirement=True)
    assert_task_workflow(result, min_tasks=1, node_types={"analysis"})
    assert not result.state.pending_confirmations
    assert not any(t.get("node_type")=="confirmation" for t in result.tasks)
    assert_tool_trace(result, includes={"record_data_requirement", "task_create"})
    assert {t.name for t in result.traces}<={'record_data_requirement','task_create','tool_search'}
    assert not result.state.active_business_requirement_id and not result.state.analysis_plan
    assert all(not t.get('dataset_inputs') and not t.get('analysis_plan_id') and not t.get('step_id') for t in result.tasks)
    requirement_text = json.dumps(result.state.data_requirements, ensure_ascii=False).lower()
    for term in ("control", "cost", "retention", "causal"):
        assert term in requirement_text
    assert_final_boundary(result, ["limitation", "confidence"])






def test_golden_revenue_decline_attribution(tmp_path):
    case = revenue_decline_case()
    assert_intent(case)
    result = run_scenario(case, tmp_path)

    assert_state(result, has_spec=True, min_evidence=1)
    assert_legacy_spec_is_display_only(result)
    assert_tool_trace(result, includes={"record_analysis_spec", "record_evidence_record"})
    assert_evidence_contains(result, ["paid channel", "descriptive attribution"], confidence="medium")
    task_text = json.dumps(result.state.analysis_spec, ensure_ascii=False).lower()
    for term in ("compare", "decompose", "exclude"):
        assert term in task_text
    claims = result.answer["source_snapshot"]["claims"]
    assert {c["label"]:c["value"] for c in claims if c["label"].startswith("revenue / paid")} == {
        "revenue / paid：前期":1750, "revenue / paid：后期":1320,
        "revenue / paid：差值":-430, "revenue / paid：相对变化":-24.57,
    }
    assert {c["value"] for c in claims if c["unit"]=="天" and c["basis_refs"][0]["result_path"][0] in {"period_a","period_b"}} == {59,61}
    assert [c["value"] for c in claims if c["basis_refs"][0]["result_path"]==["combined","day_count"]] == [120]
    assert "descriptive attribution" in result.final_text and "paid" in result.final_text
    assert result.answer["audit_status"]=="reviewed"


def test_golden_funnel_conversion_analysis(tmp_path):
    case = funnel_case()
    assert_intent(case)
    result = run_scenario(case, tmp_path)

    assert_state(result, has_spec=True, min_evidence=1)
    assert_legacy_spec_is_display_only(result)
    assert_tool_trace(result, includes={"record_analysis_spec", "record_evidence_record"})
    assert_evidence_contains(result, ["signup to trial", "aggregate"], confidence="medium")
    task_text = json.dumps(result.state.analysis_spec, ensure_ascii=False).lower()
    assert "analysis.funnel" in task_text
    assert_final_boundary(result, ["limitation", "confidence"])


@patch("data_agent.agent.llm_playbook.select_playbook_llm", lambda *a, **k: None)
def test_feature_effect_method_templates_from_explicit_author_input(no_retired_intent_decision):
    from tests.support.method_author_input import method_author_input
    from data_agent.agent.method_playbooks import select_playbooks

    ctx = (
        "- orders: 7206 rows x 8 cols, columns: user_id, payment, pay_time, user_type\n"
        "- feature_orders: 71 rows x 5 cols, columns: user_id, product_name, price, pay_time"
    )
    user_input = "分析某个产品功能对用户付费行为的影响，包含收益、付费前后变化，并告诉我还能分析哪些维度"
    intent = method_author_input(has_data=True)

    selection = select_playbooks(user_input, intent, dataset_profile=ctx)
    ids = [selection.primary_playbook_id] + selection.supporting_playbook_ids

    assert "product_feature_analysis" in ids or "effect_evaluation" in ids
    assert "revenue_profitability" in ids
    assert "user_behavior_analysis" in ids


@patch("data_agent.agent.llm_playbook.select_playbook_llm", lambda *a, **k: None)
def test_campaign_method_templates_from_explicit_author_input(no_retired_intent_decision):
    from tests.support.method_author_input import method_author_input
    from data_agent.agent.method_playbooks import select_playbooks

    ctx = "- campaign_orders: 5000 rows x 9 cols, columns: user_id, campaign_id, revenue, cost, order_time, channel, is_exposed"
    user_input = "分析这次营销活动是否有效，包含收入、成本、用户行为变化，并给出还能继续分析的方向"
    intent = method_author_input(has_data=True)

    selection = select_playbooks(user_input, intent, dataset_profile=ctx)
    ids = [selection.primary_playbook_id] + selection.supporting_playbook_ids

    assert "effect_evaluation" in ids
    assert "revenue_profitability" in ids
    assert "user_behavior_analysis" in ids
    assert "growth_opportunity" in ids


@patch("data_agent.agent.llm_playbook.select_playbook_llm",lambda *a,**kw: None)
def assert_method_templates(case: ScenarioCase):
    # Display-only library selection receives an explicit author input. The
    # real AgentLoop below retains the original question and its own authority.
    from tests.support.method_author_input import method_author_input
    context = "\n".join(
        f"- {name}: {len(df)} rows x {len(df.columns)} cols, columns: {', '.join(map(str, df.columns))}"
        for name, df in case.datasets.items())
    intent = method_author_input(has_data=bool(case.datasets))
    if case.expected_playbook:
        assert select_playbooks(case.user_input, intent, None, context).primary_playbook_id == case.expected_playbook


def test_golden_savings_card_effect_evaluation_current_author(tmp_path,no_retired_intent_decision):
    case = savings_card_case()
    assert_method_templates(case)
    result = run_scenario(case, tmp_path, client_factory=CurrentGoldenClient)

    assert_state(result, has_requirement=True)
    assert_task_workflow(result, min_tasks=1, node_types={"analysis"})
    assert not result.state.pending_confirmations
    assert not any(t.get("node_type")=="confirmation" for t in result.tasks)
    assert_tool_trace(result, includes={"record_data_requirement", "task_create"})
    assert {t.name for t in result.traces}<={'record_data_requirement','task_create','tool_search'}
    assert not result.state.active_business_requirement_id and not result.state.analysis_plan
    assert all(not t.get('dataset_inputs') and not t.get('analysis_plan_id') and not t.get('step_id') for t in result.tasks)
    requirement_text = json.dumps(result.state.data_requirements, ensure_ascii=False).lower()
    for term in ("control", "cost", "retention", "causal"):
        assert term in requirement_text
    assert_final_boundary(result, ["limitation", "confidence"])


def test_golden_revenue_decline_attribution_current_author(tmp_path,no_retired_intent_decision):
    case = revenue_decline_case()
    case.user_input += "；请记录本次描述性证据作为研究备注，不授予因果结论。"
    case.research_note = True
    assert_method_templates(case)
    result = run_scenario(case, tmp_path, client_factory=CurrentGoldenClient)

    assert_state(result, has_spec=True, min_evidence=1)
    assert_legacy_spec_is_display_only(result)
    assert_tool_trace(result, includes={"record_analysis_spec", "record_evidence_record"})
    assert_evidence_contains(result, ["paid channel", "descriptive attribution"], confidence="medium")
    task_text = json.dumps(result.state.analysis_spec, ensure_ascii=False).lower()
    for term in ("compare", "decompose", "exclude"):
        assert term in task_text
    claims = result.answer["source_snapshot"]["claims"]
    assert {c["label"]:c["value"] for c in claims if c["label"].startswith("revenue / paid")} == {
        "revenue / paid：前期":1750, "revenue / paid：后期":1320,
        "revenue / paid：差值":-430, "revenue / paid：相对变化":-24.57,
    }
    assert {c["value"] for c in claims if c["unit"]=="天" and c["basis_refs"][0]["result_path"][0] in {"period_a","period_b"}} == {59,61}
    assert [c["value"] for c in claims if c["basis_refs"][0]["result_path"]==["combined","day_count"]] == [120]
    assert "descriptive attribution" in result.final_text and "paid" in result.final_text
    assert result.answer["audit_status"]=="reviewed"


def test_golden_funnel_conversion_analysis_current_author(tmp_path,no_retired_intent_decision):
    case = funnel_case()
    case.user_input += "；请记录本次描述性证据作为研究备注，不授予因果结论。"
    case.research_note = True
    assert_method_templates(case)
    result = run_scenario(case, tmp_path, client_factory=CurrentGoldenClient)

    assert_state(result, has_spec=True, min_evidence=1)
    assert_legacy_spec_is_display_only(result)
    assert_tool_trace(result, includes={"record_analysis_spec", "record_evidence_record"})
    assert_evidence_contains(result, ["signup to trial", "aggregate"], confidence="medium")
    task_text = json.dumps(result.state.analysis_spec, ensure_ascii=False).lower()
    assert "analysis.funnel" in task_text
    assert_final_boundary(result, ["limitation", "confidence"])


class CurrentGoldenClient:
    """Explicit fixed actions follow the current public contract, without routing words."""
    def __init__(self, case):
        from tests.support.publication_runtime import _NativeProductModel
        self.original = case.user_input
        self.calls = []
        # The two explicit note controls are authored at their call sites.
        # Ordinary originals do not create an extra research obligation.
        requested_note = getattr(case, 'research_note', False)
        actions = [(c.name, c.arguments) for r in case.responses for c in r.tool_calls
                   if requested_note or c.name != 'record_evidence_record']
        text = next(r.text for r in reversed(case.responses) if not r.has_tool_calls)
        tool, args = actions[-1] if actions else (None,None)
        self.native = _NativeProductModel(case.user_input,None,tool,args,[],actions[:-1],
            business_datasets=list(case.datasets), expected_root_kind='result' if case.datasets else 'explanation',
            terminal_content=[{'purpose':'interpretation' if case.datasets else 'knowledge','text':text}],
            authorization_permissions='all' if case.datasets else ('record_data_requirement','task_create','tool_search'))

    def chat_once(self,messages,system='',response_format=None,**kwargs):
        assert response_format == {'type':'json_object'}
        if system.startswith('回答通用数据分析咨询或普通寒暄。'):
            assert messages == [{'role':'user','content':self.original}]
            # Explicit author requests the controlled route to persist its data
            # requirements; neither a keyword classifier nor a source ticket.
            return Response(text=json.dumps({'answer':'','needs_analysis':True}))
        return self.native.chat_once(messages,system=system,response_format=response_format,**kwargs)

    def chat(self,messages,tools=None,system=None,**kwargs):
        self.calls.append({'messages':messages,'tools':tools,'system':system})
        return self.native.chat(messages,tools=tools,system=system or '',**kwargs)


def test_golden_originals_keep_numeric_products_without_unsolicited_research(tmp_path,no_retired_intent_decision):
    for factory in (revenue_decline_case, funnel_case):
        case = factory()
        result = run_scenario(case, tmp_path, client_factory=CurrentGoldenClient)
        assert result.answer['audit_status'] == 'reviewed'
        assert all(o['status']=='answered' for o in result.answer['requirement_outcomes'])
        assert not result.state.evidence_records
        assert not any(t.name=='record_evidence_record' for t in result.traces)
        assert_legacy_spec_is_display_only(result)
        assert not result.state.pending_confirmations
        assert result.answer['body'] == result.final_text
        if factory is revenue_decline_case:
            claims = result.answer['source_snapshot']['claims']
            assert {c['label']:c['value'] for c in claims if c['label'].startswith('revenue / paid')} == {
                'revenue / paid：前期':1750,'revenue / paid：后期':1320,
                'revenue / paid：差值':-430,'revenue / paid：相对变化':-24.57}
            assert {c['value'] for c in claims if c['unit']=='天' and c['basis_refs'][0]['result_path'][0] in {'period_a','period_b'}} == {59,61}
            assert [c['value'] for c in claims if c['basis_refs'][0]['result_path']==['combined','day_count']] == [120]
            assert 'descriptive attribution' in result.final_text and 'paid' in result.final_text
        else:
            assert_final_boundary(result,['limitation','confidence'])
            assert_tool_trace(result,includes={'funnel_analysis'})
