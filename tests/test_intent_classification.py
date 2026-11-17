"""Shared TurnIntent data contract."""

from dataclasses import fields

from data_agent.agent.intent import TurnIntent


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
