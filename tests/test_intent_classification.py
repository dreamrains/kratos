"""Shared TurnIntent types, mappings and data-summary helpers.

Retired semantic classifier cases are archived with the O01 migration; their
exact original sources and current consumer witnesses live separately.
"""

from dataclasses import fields

import pytest

from data_agent.agent.intent import (
    _LEGACY_INTENT_MAP,
    _PROMPT_LEVEL_MAP,
    TurnIntent,
    _action_for,
    _stage_for,
    infer_data_state,
)

# ── Shared fixtures ──────────────────────────────────────────

DATA_LOADED_CTX = "- main: 10 rows x 3 cols, columns: date, revenue, channel"
NO_DATA_CTX = ""


# ══════════════════════════════════════════════════════════════
# 1. TurnIntent dataclass
# ══════════════════════════════════════════════════════════════

class TestTurnIntentDataclass:

    def test_fields_present(self):
        """TurnIntent must expose exactly the expected fields."""
        expected = {
            "intent_type", "clarity", "data_state",
            "analysis_stage", "recommended_action", "execution_readiness",
            "reason", "ambiguities", "requested_outputs", "continuation_of_plan_id",
            "upload_bindings", "measurement_mappings",
        }
        actual = {f.name for f in fields(TurnIntent)}
        assert actual == expected

    def test_to_dict_returns_dict(self):
        ti = TurnIntent(
            intent_type="simple_response",
            clarity="clear",
            data_state="no_data",
            analysis_stage="follow_up",
            recommended_action="answer_directly",
        )
        d = ti.to_dict()
        assert isinstance(d, dict)
        assert d["intent_type"] == "simple_response"
        assert d["clarity"] == "clear"
        assert d["data_state"] == "no_data"
        assert d["analysis_stage"] == "follow_up"
        assert d["recommended_action"] == "answer_directly"
        assert d["execution_readiness"] == "missing_data"
        assert d["reason"] == ""
        assert d["ambiguities"] == []

    def test_to_dict_with_ambiguities(self):
        ti = TurnIntent(
            intent_type="directed_analysis",
            clarity="vague",
            data_state="data_loaded",
            analysis_stage="execute",
            recommended_action="run_analysis",
            reason="test",
            ambiguities=[{"kind": "ambiguous_direction", "detail": "trend vs comparison"}],
        )
        d = ti.to_dict()
        assert len(d["ambiguities"]) == 1
        assert d["ambiguities"][0]["kind"] == "ambiguous_direction"

    def test_default_reason_and_ambiguities(self):
        ti = TurnIntent(
            intent_type="simple_response",
            clarity="clear",
            data_state="no_data",
            analysis_stage="follow_up",
            recommended_action="answer_directly",
        )
        assert ti.reason == ""
        assert ti.ambiguities == []

    def test_reason_set(self):
        ti = TurnIntent(
            intent_type="simple_response",
            clarity="clear",
            data_state="no_data",
            analysis_stage="follow_up",
            recommended_action="answer_directly",
            reason="问候或致谢",
        )
        assert ti.reason == "问候或致谢"


# ══════════════════════════════════════════════════════════════
# 2. infer_data_state
# ══════════════════════════════════════════════════════════════

class TestInferDataState:

    def test_no_data_empty(self):
        assert infer_data_state("") == "no_data"

    def test_no_data_text_without_rows(self):
        assert infer_data_state("session started") == "no_data"

    def test_data_loaded_with_rows(self):
        assert infer_data_state(DATA_LOADED_CTX) == "data_loaded"

    def test_data_loaded_with_columns_prefix(self):
        assert infer_data_state("columns: a, b, c") == "data_loaded"

    def test_data_loaded_with_rows_only(self):
        assert infer_data_state("20 rows loaded") == "data_loaded"


# ══════════════════════════════════════════════════════════════
# 3. _stage_for helper
# ══════════════════════════════════════════════════════════════

class TestStageFor:

    @pytest.mark.parametrize("intent_type", [
        "simple_response", "knowledge_qa", "analysis_consultation", "result_followup",
    ])
    def test_conversation_intents_return_follow_up(self, intent_type):
        assert _stage_for(intent_type, "no_data") == "follow_up"
        assert _stage_for(intent_type, "data_loaded") == "follow_up"

    @pytest.mark.parametrize("intent_type", ["intent_negotiation", "data_requirement"])
    def test_guidance_intents_no_data_scope(self, intent_type):
        assert _stage_for(intent_type, "no_data") == "scope"

    @pytest.mark.parametrize("intent_type", ["intent_negotiation", "data_requirement"])
    def test_guidance_intents_data_loaded_discover(self, intent_type):
        assert _stage_for(intent_type, "data_loaded") == "discover"

    def test_data_operation_execute(self):
        assert _stage_for("data_operation", "no_data") == "execute"
        assert _stage_for("data_operation", "data_loaded") == "execute"

    def test_directed_analysis_no_data_scope(self):
        assert _stage_for("directed_analysis", "no_data") == "scope"

    def test_directed_analysis_data_loaded_execute(self):
        assert _stage_for("directed_analysis", "data_loaded") == "execute"

    def test_comprehensive_report_no_data_scope(self):
        assert _stage_for("comprehensive_report", "no_data") == "scope"

    def test_comprehensive_report_data_loaded_report(self):
        assert _stage_for("comprehensive_report", "data_loaded") == "report"

    def test_unknown_intent_returns_discover(self):
        assert _stage_for("something_else", "no_data") == "discover"


# ══════════════════════════════════════════════════════════════
# 4. _action_for helper
# ══════════════════════════════════════════════════════════════

class TestActionFor:

    @pytest.mark.parametrize("intent_type", [
        "simple_response", "knowledge_qa", "analysis_consultation", "result_followup",
    ])
    def test_conversation_intents_answer_directly(self, intent_type):
        assert _action_for(intent_type, "no_data") == "answer_directly"
        assert _action_for(intent_type, "data_loaded") == "answer_directly"

    def test_intent_negotiation_guide_analysis(self):
        assert _action_for("intent_negotiation", "no_data") == "guide_analysis"
        assert _action_for("intent_negotiation", "data_loaded") == "guide_analysis"

    def test_data_requirement_request_data(self):
        assert _action_for("data_requirement", "no_data") == "request_data"
        assert _action_for("data_requirement", "data_loaded") == "request_data"

    def test_data_operation_execute(self):
        assert _action_for("data_operation", "no_data") == "execute_operation"
        assert _action_for("data_operation", "data_loaded") == "execute_operation"

    def test_directed_analysis_no_data_request_data(self):
        assert _action_for("directed_analysis", "no_data") == "request_data"

    def test_directed_analysis_data_loaded_run(self):
        assert _action_for("directed_analysis", "data_loaded") == "run_analysis"

    def test_comprehensive_report_no_data_request_data(self):
        assert _action_for("comprehensive_report", "no_data") == "request_data"

    def test_comprehensive_report_data_loaded_generate(self):
        assert _action_for("comprehensive_report", "data_loaded") == "synthesize_analysis"

    def test_unknown_intent_returns_guide(self):
        assert _action_for("something_else", "no_data") == "guide_analysis"


# ══════════════════════════════════════════════════════════════
# 5. _LEGACY_INTENT_MAP backward compatibility
# ══════════════════════════════════════════════════════════════

class TestLegacyIntentMap:

    def test_all_legacy_keys_mapped(self):
        expected_keys = {"chat", "operation", "analysis_guidance", "data_requirement", "direct_analysis", "report"}
        assert set(_LEGACY_INTENT_MAP.keys()) == expected_keys

    def test_legacy_mappings_target_valid_intents(self):
        valid = {
            "simple_response", "knowledge_qa", "analysis_consultation",
            "result_followup", "intent_negotiation", "data_requirement",
            "data_operation", "directed_analysis", "comprehensive_report",
        }
        for v in _LEGACY_INTENT_MAP.values():
            assert v in valid

    def test_specific_mappings(self):
        assert _LEGACY_INTENT_MAP["chat"] == "simple_response"
        assert _LEGACY_INTENT_MAP["operation"] == "data_operation"
        assert _LEGACY_INTENT_MAP["analysis_guidance"] == "analysis_consultation"
        assert _LEGACY_INTENT_MAP["data_requirement"] == "data_requirement"
        assert _LEGACY_INTENT_MAP["direct_analysis"] == "directed_analysis"
        assert _LEGACY_INTENT_MAP["report"] == "comprehensive_report"


# ══════════════════════════════════════════════════════════════
# 6. _PROMPT_LEVEL_MAP correctness
# ══════════════════════════════════════════════════════════════

class TestPromptLevelMap:

    def test_covers_all_nine_intents(self):
        all_intents = {
            "simple_response", "knowledge_qa", "analysis_consultation",
            "result_followup", "intent_negotiation", "data_requirement",
            "data_operation", "directed_analysis", "comprehensive_report",
        }
        assert set(_PROMPT_LEVEL_MAP.keys()) == all_intents

    @pytest.mark.parametrize("intent_type", [
        "simple_response", "knowledge_qa", "analysis_consultation", "result_followup",
    ])
    def test_conversation_level(self, intent_type):
        assert _PROMPT_LEVEL_MAP[intent_type] == "conversation"

    @pytest.mark.parametrize("intent_type", ["intent_negotiation", "data_requirement"])
    def test_guidance_level(self, intent_type):
        assert _PROMPT_LEVEL_MAP[intent_type] == "guidance"

    def test_data_operation_quick(self):
        assert _PROMPT_LEVEL_MAP["data_operation"] == "quick"

    @pytest.mark.parametrize("intent_type", ["directed_analysis", "comprehensive_report"])
    def test_analysis_level(self, intent_type):
        assert _PROMPT_LEVEL_MAP[intent_type] == "analysis"

    def test_values_in_valid_set(self):
        valid_levels = {"conversation", "quick", "guidance", "analysis"}
        for v in _PROMPT_LEVEL_MAP.values():
            assert v in valid_levels
