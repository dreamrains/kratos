import json

from data_agent.agent.analysis_state import AnalysisSessionState, load_analysis_state
from data_agent.agent.confirmation.models import SuspendedForConfirmation
from data_agent.agent.loop import SuspensionManager
def test_analysis_state_utf8_roundtrip(tmp_path, monkeypatch):
    from data_agent import config
    from data_agent.config import AgentConfig

    old_cfg = config._config
    config._config = AgentConfig(PROJECT_DIR=tmp_path / "project", SESSIONS_DIR=tmp_path / "sessions")
    try:
        state = AnalysisSessionState(session_id="utf8_state", project_name="省钱卡项目")
        state.goal = "评估省钱卡是否值得长期运营"
        state.analysis_spec = {"goal": "分析收入、留存、成本", "limitations": ["不能直接推断因果"]}
        state.evidence_records.append({"claim": "省钱卡用户消费更高", "confidence": "medium"})
        state.save()

        loaded = load_analysis_state("utf8_state")
        assert loaded.project_name == "省钱卡项目"
        assert loaded.goal == "评估省钱卡是否值得长期运营"
        assert loaded.analysis_spec["limitations"][0] == "不能直接推断因果"
        assert loaded.evidence_records[0]["claim"] == "省钱卡用户消费更高"
    finally:
        config._config = old_cfg


def test_suspension_utf8_roundtrip(tmp_path):
    manager = SuspensionManager(tmp_path / "sessions")
    suspension = SuspendedForConfirmation(
        suspension_id="utf8_confirm",
        question="请选择 ROI 口径",
        options=[{"label": "收入/成本", "description": "投入产出比"}],
        context=json.dumps({"原因": "缺少成本数据"}, ensure_ascii=False),
        snapshot={"messages": [{"role": "user", "content": "预测下月收入和 ROI"}]},
        confirmation_type="method_confirmation",
        blocking_reason="预测和 ROI 需要确认口径",
        state_updates=json.dumps({"goal": "预测下月收入和 ROI"}, ensure_ascii=False),
    )

    manager.save(suspension)
    loaded = manager.load("utf8_confirm")

    assert loaded.question == "请选择 ROI 口径"
    assert loaded.options[0]["description"] == "投入产出比"
    assert "缺少成本数据" in loaded.context
    assert loaded.blocking_reason == "预测和 ROI 需要确认口径"
