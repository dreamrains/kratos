"""Tests for analysis_flow.py tools: record_data_requirement, record_analysis_spec,
record_analysis_plan, record_evidence_record."""

import json
import pytest
from unittest.mock import patch, MagicMock

from tests.support.plan_inputs import bind_plan_fixture

from data_agent.agent.analysis_plan_contracts import STAGE3C0B_CONTRACT_VERSION
from data_agent.agent.context import AgentContext, use_agent_context
from data_agent.session.workspace import Workspace


def _make_ctx(session_id="flow_test"):
    return AgentContext(session_id=session_id, project_name=None, workspace=Workspace())


def _stage3c0b_plan(depth=None):
    plan = {
        "requirement_revision": 0,
        "contract_version": STAGE3C0B_CONTRACT_VERSION,
        "goal": "analyze banner performance",
        "method_plan": [
            {
                "step_id": "step_banner",
                "goal": "Analyze banner performance.",
                "dataset_inputs": ["banner"],
                "combination_mode": "independent",
                "expected_output": "Banner evidence",
                "required_deliveries": [{
                    'requirement_id': 'rq_plan_fixture',
                    'kind': 'measurement',
                    'label': 'Analyze banner performance.: Banner evidence'
                , "scope": {"datasets": ['banner'], "quantity": "rows"}}],
                "evidence_requirements": ["click_rate"],
            },
        ],
        "visualization_strategy": [],
    }
    if depth is not None:
        plan["depth"] = depth
    return plan


def _add_banner_contract(ctx):
    from data_agent.agent.analysis_state import AnalysisSessionState

    ctx.analysis_state = AnalysisSessionState(session_id=ctx.session_id, project_name=ctx.project_name)
    ctx.analysis_state.dataset_contracts.append({"dataset": "banner", "id": "contract_banner", "quality_status": "ready"})
    return ctx


class TestRecordDataRequirement:
    def test_valid_requirement(self):
        from data_agent.tools.analysis_flow import record_data_requirement
        ctx = _make_ctx()
        with use_agent_context(ctx):
            req = {
                "goal": "analyze revenue",
                "must_have_data": ["revenue column"],
                "recommended_data": ["time column"],
                "optional_data": ["channel"],
                "missing_limitations": ["no causal claims"],
                "minimum_viable_analysis": "describe revenue distribution",
            }
            result = json.loads(record_data_requirement(json.dumps(req)))

        assert result["type"] == "data_requirement"
        assert result["saved"].startswith("sessions/")
        assert result["requirement_id"]

    def test_missing_required_fields(self):
        from data_agent.tools.analysis_flow import record_data_requirement
        ctx = _make_ctx()
        with use_agent_context(ctx):
            result = json.loads(record_data_requirement(json.dumps({"goal": "test"})))

        assert "error" in result
        assert "缺少字段" in result["error"]

    def test_invalid_json(self):
        from data_agent.tools.analysis_flow import record_data_requirement
        result = json.loads(record_data_requirement("not json"))
        assert "error" in result

    def test_no_session_context(self):
        """Without agent context, should still return an error gracefully."""
        from data_agent.tools.analysis_flow import record_data_requirement
        # Don't set context — should fail gracefully
        result = json.loads(record_data_requirement(json.dumps({
            "goal": "test",
            "must_have_data": ["x"],
            "recommended_data": [],
            "optional_data": [],
            "missing_limitations": [],
            "minimum_viable_analysis": "describe",
        })))
        # Either saves or returns error about no session
        assert "error" in result or "saved" in result


class TestRecordAnalysisSpec:
    def test_valid_spec(self):
        from data_agent.tools.analysis_flow import record_analysis_spec
        ctx = _make_ctx("spec_test")
        with use_agent_context(ctx):
            spec = {
                "goal": "evaluate savings card",
                "question_type": "evaluation",
                "metrics": ["revenue", "retention"],
                "dimensions": ["channel"],
                "required_data": ["orders"],
                "method_plan": [
                    {"step": "profile data", "node_type": "data_check",
                     "required_capability": "data.profile", "expected_output": "summary",
                     "evidence_requirements": ["schema"]},
                ],
                "limitations": ["non-randomized"],
            }
            result = json.loads(record_analysis_spec(json.dumps(spec)))

        assert result["type"] == "analysis_spec"
        assert result["analysis_spec_id"]

    def test_legacy_spec_is_display_only_and_does_not_create_workflow(self, monkeypatch):
        from data_agent.tools.analysis_flow import record_analysis_spec
        from data_agent.tools import task_tools

        def fail_if_called(_payload):
            raise AssertionError("legacy specs must not create workflow tasks")

        monkeypatch.setattr(task_tools, "create_workflow_tasks_from_spec", fail_if_called)

        ctx = _make_ctx("legacy_spec_display_only")
        with use_agent_context(ctx):
            spec = {
                "goal": "evaluate savings card",
                "question_type": "evaluation",
                "metrics": ["revenue", "retention"],
                "dimensions": ["channel"],
                "required_data": ["orders"],
                "method_plan": [
                    {"step": "profile data", "node_type": "data_check",
                     "required_capability": "data.profile", "expected_output": "summary",
                     "evidence_requirements": ["schema"]},
                ],
                "limitations": ["non-randomized"],
            }
            result = json.loads(record_analysis_spec(json.dumps(spec)))

        assert result["workflow"] == {
            "created": 0,
            "task_ids": [],
            "display_only": True,
            "reason": "legacy_analysis_spec_display_only",
        }

    def test_missing_fields(self):
        from data_agent.tools.analysis_flow import record_analysis_spec
        ctx = _make_ctx()
        with use_agent_context(ctx):
            result = json.loads(record_analysis_spec(json.dumps({"goal": "test"})))
        assert "error" in result

    def test_invalid_json(self):
        from data_agent.tools.analysis_flow import record_analysis_spec
        result = json.loads(record_analysis_spec("invalid"))
        assert "error" in result


class TestInternalPlanTransaction:
    def _original(self,ctx,depth=None):
        raw=_stage3c0b_plan(depth)
        # These are explicit original test requirements, not method products
        # promoted to user obligations by a public model proposal.
        for i,step in enumerate(raw['method_plan']):
            step['required_deliveries']=[{'requirement_id':'fixture','kind':'measurement',
                'label':'Original banner '+str(i),'scope':{'datasets':['banner'],
                'quantity':'rows' if i==0 else 'sum',**({'metrics':['click_rate']} if i else {})}}]
        return bind_plan_fixture(ctx.analysis_state,raw)

    @pytest.mark.parametrize('depth',[None,'lightweight','standard','comprehensive'])
    def test_original_plan_and_depth_commit_atomically_in_the_domain(self,depth):
        from data_agent.tools.analysis_flow import commit_analysis_plan
        from data_agent.tools.registry import registry
        ctx=_add_banner_contract(_make_ctx('original_internal_'+str(depth)))
        with use_agent_context(ctx):
            raw=self._original(ctx,depth)
            result=commit_analysis_plan(raw)
        assert 'record_analysis_plan' not in registry.tool_names
        assert result['plan']['id'] and result['plan']['goal']==raw['goal']
        assert len(result['workflow']['task_ids'])==len(raw['method_plan'])
        assert result['workflow']['started_task_id'] in result['workflow']['task_ids']
        assert [s['step_id'] for s in result['plan']['method_plan']]==[s['step_id'] for s in raw['method_plan']]
        if depth is not None:assert result['plan']['depth']==depth

    @pytest.mark.parametrize('fault',['missing_version','invalid_depth'])
    def test_invalid_original_plan_does_not_mutate_the_domain(self,fault):
        from copy import deepcopy
        from data_agent.tools.analysis_flow import commit_analysis_plan
        from data_agent.agent.publication.contracts import ContractError
        ctx=_add_banner_contract(_make_ctx('invalid_internal_'+fault))
        with use_agent_context(ctx):
            raw={'goal':'test'} if fault=='missing_version' else self._original(ctx,'invalid_depth')
            before=deepcopy(ctx.analysis_state.to_dict())
            with pytest.raises((ValueError,ContractError)) as error:commit_analysis_plan(raw)
            if fault=='invalid_depth':assert error.value.code=='invalid_plan_shape'
            assert ctx.analysis_state.to_dict()==before


class TestAnalysisFlowControllerLegacyCutover:
    def test_controller_keeps_legacy_spec_display_only(self):
        from tests.support.legacy_analysis.analysis_flow_controller import AnalysisFlowController
        from data_agent.agent.analysis_state import AnalysisSessionState

        state = AnalysisSessionState(session_id="controller_legacy_cutover")
        state.analysis_spec = {
            "goal": "legacy trend analysis",
            "method_plan": [{"step": "trend analysis"}],
        }

        result = AnalysisFlowController("controller_legacy_cutover").ensure_workflow_tasks(state)

        assert result == {
            "created": 0,
            "task_ids": [],
            "display_only": True,
            "reason": "legacy_analysis_spec_display_only",
        }


class TestRecordEvidenceRecord:
    def test_valid_evidence(self):
        from data_agent.tools.analysis_flow import record_evidence_record
        ctx = _make_ctx("evidence_test")
        with use_agent_context(ctx):
            evidence = {
                "claim": "Revenue increased by 15%",
                "dataset": "main",
                "method": "trend analysis",
                "tool_calls": [{"name": "analyze_time_series"}],
                "result_summary": "Revenue grew 15% YoY",
                "limitations": "Only covers 6 months",
                "confidence": "high",
            }
            result = json.loads(record_evidence_record(json.dumps(evidence)))

        assert result["type"] == "evidence_record"
        assert result["evidence_id"]
        assert result["statistical_detail_status"]

    def test_invalid_confidence(self):
        from data_agent.tools.analysis_flow import record_evidence_record
        ctx = _make_ctx()
        with use_agent_context(ctx):
            evidence = {
                "claim": "test", "dataset": "main", "method": "trend",
                "tool_calls": [], "result_summary": "up", "limitations": "",
                "confidence": "super_high",
            }
            result = json.loads(record_evidence_record(json.dumps(evidence)))
        assert "error" in result
        assert "invalid_confidence" in result.get("error_type", "")

    def test_valid_confidence_values(self):
        from data_agent.tools.analysis_flow import record_evidence_record
        for conf in ("high", "medium", "low", "speculative"):
            ctx = _make_ctx(f"conf_{conf}")
            with use_agent_context(ctx):
                evidence = {
                    "claim": "test", "dataset": "main", "method": "trend",
                    "tool_calls": [], "result_summary": "up", "limitations": "",
                    "confidence": conf,
                }
                result = json.loads(record_evidence_record(json.dumps(evidence)))
            assert "error" not in result

    def test_missing_required_fields(self):
        from data_agent.tools.analysis_flow import record_evidence_record
        ctx = _make_ctx()
        with use_agent_context(ctx):
            result = json.loads(record_evidence_record(json.dumps({"claim": "test"})))
        assert "error" in result
        assert "缺少字段" in result["error"]

    def test_invalid_json(self):
        from data_agent.tools.analysis_flow import record_evidence_record
        result = json.loads(record_evidence_record("not json"))
        assert "error" in result

    def test_statistical_detail_status_marked(self):
        from data_agent.tools.analysis_flow import record_evidence_record
        ctx = _make_ctx("stat_test")
        with use_agent_context(ctx):
            # Minimal evidence — should mark statistical details as missing
            evidence = {
                "claim": "test", "dataset": "main", "method": "trend",
                "tool_calls": [], "result_summary": "up", "limitations": "",
                "confidence": "medium",
            }
            result = json.loads(record_evidence_record(json.dumps(evidence)))
        assert result["statistical_detail_status"] == "missing"
        assert len(result["statistical_detail_gaps"]) > 0

    def test_statistical_detail_status_complete_with_all_fields(self):
        from data_agent.tools.analysis_flow import record_evidence_record
        ctx = _make_ctx("stat_complete")
        with use_agent_context(ctx):
            evidence = {
                "claim": "test", "dataset": "main", "method": "trend",
                "tool_calls": [], "result_summary": "up", "limitations": "",
                "confidence": "high",
                "metrics": {"revenue": "15% growth"},
                "sample_size": "10000",
                "time_scope": "2024-Q1 to Q4",
                "calculation_method": "YoY comparison",
                "method_detail": "year-over-year",
                "significance": "p < 0.05",
                "correlation": "0.8",
                "confidence_interval": "[12%, 18%]",
            }
            result = json.loads(record_evidence_record(json.dumps(evidence)))
        assert result["statistical_detail_status"] == "complete"
        assert result["statistical_detail_gaps"] == []

    def test_invalid_insight_type(self):
        from data_agent.tools.analysis_flow import record_evidence_record
        ctx = _make_ctx()
        with use_agent_context(ctx):
            evidence = {
                "claim": "test", "dataset": "main", "method": "trend",
                "tool_calls": [], "result_summary": "up", "limitations": "",
                "confidence": "high", "insight_type": "invalid_type",
            }
            result = json.loads(record_evidence_record(json.dumps(evidence)))
        assert "error" in result
        assert "invalid_insight_type" in result.get("error_type", "")

    def test_valid_insight_types(self):
        from data_agent.tools.analysis_flow import record_evidence_record
        for itype in ("trend", "anomaly", "contribution", "driver", "evaluation"):
            ctx = _make_ctx(f"itype_{itype}")
            with use_agent_context(ctx):
                evidence = {
                    "claim": "test", "dataset": "main", "method": "trend",
                    "tool_calls": [], "result_summary": "up", "limitations": "",
                    "confidence": "high", "insight_type": itype,
                }
                result = json.loads(record_evidence_record(json.dumps(evidence)))
            assert "error" not in result

    def test_competing_hypotheses_must_be_list(self):
        from data_agent.tools.analysis_flow import record_evidence_record
        ctx = _make_ctx()
        with use_agent_context(ctx):
            evidence = {
                "claim": "test", "dataset": "main", "method": "trend",
                "tool_calls": [], "result_summary": "up", "limitations": "",
                "confidence": "high", "competing_hypotheses": "not a list",
            }
            result = json.loads(record_evidence_record(json.dumps(evidence)))
        assert "error" in result

    def test_competing_hypotheses_valid_list(self):
        from data_agent.tools.analysis_flow import record_evidence_record
        ctx = _make_ctx()
        with use_agent_context(ctx):
            evidence = {
                "claim": "test", "dataset": "main", "method": "trend",
                "tool_calls": [], "result_summary": "up", "limitations": "",
                "confidence": "high",
                "competing_hypotheses": [{"hypothesis": "seasonality", "excluded": True}],
            }
            result = json.loads(record_evidence_record(json.dumps(evidence)))
        assert "error" not in result


class TestCompetingHypothesesSchema:

    def _record(self, competing) -> str:
        import json as _json

        from data_agent.tools.analysis_flow import record_evidence_record

        ctx = _make_ctx()
        with use_agent_context(ctx):
            return record_evidence_record(_json.dumps({
            "claim": "结构化关系校验",
            "dataset": "sales",
            "method": "period compare",
            "tool_calls": ["compare_periods"],
            "result_summary": "revenue delta computed",
            "limitations": [],
            "confidence": "medium",
            "competing_hypotheses": competing,
        }, ensure_ascii=False))

    def test_structured_relation_requires_complete_fields(self):
        result = json.loads(self._record([{
            "hypothesis_id": "hyps_sales_period_compare_h1",
            "relation": "supports",
            "observed": "increased",
        }]))

        assert "error" in result
        assert result.get("error_type") == "invalid_competing_hypotheses"

    def test_structured_relation_rejects_unknown_direction(self):
        result = json.loads(self._record([{
            "hypothesis_id": "hyps_sales_period_compare_h1",
            "relation": "supports",
            "metric": "revenue",
            "observed": "exploded",
        }]))

        assert "error" in result

    def test_structured_relation_valid_entry_passes(self):
        result = json.loads(self._record([{
            "hypothesis_id": "hyps_sales_period_compare_h1",
            "relation": "supports",
            "metric": "revenue",
            "observed": "increased",
        }]))

        assert "error" not in result

    def test_legacy_freeform_entry_still_accepted_as_unvalidated(self):
        result = json.loads(self._record([{"hypothesis": "seasonality", "excluded": True}]))

        assert "error" not in result
