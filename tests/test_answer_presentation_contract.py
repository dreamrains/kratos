from pathlib import Path

from data_agent.agent.analysis_state import AnalysisSessionState
from data_agent.agent.synthesis_policy import derive_synthesis_policy


ROOT = Path(__file__).resolve().parents[1]


class _Intent:
    intent_type = "directed_analysis"
    recommended_action = "analyze"


def _state():
    state = AnalysisSessionState("presentation")
    state.evidence_records = [{"claim": "computed", "confidence": "high"}]
    return state


def test_ac30_briefness_does_not_remove_explicit_question_coverage_contract():
    policy = derive_synthesis_policy(
        intent=_Intent(), state=_state(), user_input="简短回答收入和复购率",
    )
    assert policy.answer_mode == "analytical"
    assert policy.risk_boundary=="host_claims"
    assert "core_answer" in policy.required_moves
    assert "brevity" not in policy.suppressed_moves


def test_ac31_explicit_presentation_preferences_remain_in_prompt_source():
    from data_agent.agent.prompts import build_system_prompt
    preference="保留各问题的必要结果；不为装饰强制作图。"
    prompt=build_system_prompt("submit_answer",user_requirements=preference)
    assert "<user_requirements>" in prompt and preference in prompt


def test_ac33_full_width_chart_wrapper_and_cross_session_filter_are_implemented():
    js = (ROOT / "src/data_agent/web/static/js/app.js").read_text(encoding="utf-8")
    assert "_normalizeChartWrappers" in js
    assert "［［" in js and "chart\\s*：" in js
    assert "_artifactBelongsToSession(art, this.currentSessionId)" in js
    assert "Chart reference is ambiguous" in js
    assert "_chartRefsFromContent(this._normalizeChartWrappers(turn.content || ''))" in js


def test_ac34_tables_and_charts_have_desktop_keyboard_and_open_fallbacks():
    js = (ROOT / "src/data_agent/web/static/js/app.js").read_text(encoding="utf-8")
    css = (ROOT / "src/data_agent/web/static/css/app.css").read_text(encoding="utf-8")
    assert 'tabindex="0"' in js
    assert 'title="${title}"' in js
    assert "Open chart in a new tab" in js
    assert ".markdown-table-scroll" in css


def test_ac35_data_backed_mermaid_is_not_used_as_chart_failure_fallback():
    js = (ROOT / "src/data_agent/web/static/js/app.js").read_text(encoding="utf-8")
    assert "Data-backed Mermaid charts are blocked" in js
    assert "verified numeric table" in js
