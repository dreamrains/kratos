"""P6 (D07): audience adaptation separated from proficiency (A01–A08)."""

import pytest
from tests.test_trusted_publication_semantics import engine

from data_agent.agent.prompts import (
    build_system_prompt,
    detect_audience,
    detect_user_proficiency,
    resolve_proficiency,
)


def _prompt(user_input: str, proficiency: str = "intermediate", audience: str | None = None) -> str:
    effective_audience = audience if audience is not None else detect_audience(user_input)
    return build_system_prompt(
        tool_list="list_data",
        user_input=user_input,
        proficiency=proficiency,
        audience=effective_audience,
    )


@pytest.mark.parametrize('original,wording', [
    ('用中文简短解释回归与因果的区别，不要建议或图。',
     '回归描述变量间的条件关系；因果结论还需要识别设计和相应假设。'),
    ('用中文标准篇幅解释回归与因果的区别，保留方法与限制，不要图。',
     '回归用条件关系描述变量怎样共同变化。系数解释依赖所选变量、函数形式和观测范围。'
     '因果解释还需要识别设计及相应假设；控制了部分变量也不能自动排除混杂。'),
    ('用中文详细解释回归与因果的区别，给公式、适用前提和反证，不要建议或图。',
     '线性回归可写为 $y=α+βx+ε$，其中系数描述所选模型中的条件关系。'
     '函数形式、测量口径和观测范围会限制解释；遗漏变量、反向关系和样本选择都可能改变观测关联。'
     '因果解释还需要识别设计及相应假设。即使拟合良好，存在共同原因仍可产生相同关联，'
     '因此拟合本身不能排除竞争解释，也不证明干预效果。这是方法说明，尚未分析任何用户数据。'),
    ('Explain regression versus causation in English; retain assumptions and limits, without recommendations or charts.',
     'Regression describes conditional relationships within a specified model and observed sample. '
     'A causal interpretation additionally requires an identification design and its assumptions. '
     'Confounding and reverse causation can explain the same association; model fit alone does not establish intervention effects.'),
    ('用中文表格比较回归与因果，只讲概念与适用条件，不要数值图或建议。',
     '| 概念 | 含义 | 条件与限制 |\n| --- | --- | --- |\n'
     '| 回归 | 描述条件关系 | 受模型设定、样本与测量口径限制 |\n'
     '| 因果 | 解释干预效果 | 需要识别设计与假设，关联和拟合本身不足 |'),
])
def test_explicit_expression_modes_keep_original_scope_through_sdk_review_and_cold_read(engine, original, wording):
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import _NativeProductModel, declare_review_original
    from tests.test_n2_multiturn_context import fixed_client
    loop, _ = engine
    requests = []
    author = _NativeProductModel(wording, None, None, None, [])
    client = fixed_client(author, requests)
    loop.client = loop.auxiliary_llm_client = client
    declare_review_original(loop, original=original)
    events = list(loop.stream_turn(original))
    state = loop.context.analysis_state
    assert state.accepted_answers, events
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    assert wording in answer['body'] and answer['audit_status'] == 'reviewed'
    assert all(row['status'] == 'answered' for row in answer['requirement_outcomes'])
    assert any(row['source_request'] == original for row in answer['source_snapshot']['requirements'])
    assert not state.tool_receipts and not answer['artifact_refs']
    main, = [row for row in requests if row['purpose'] == 'main']
    assert any(row.get('role') == 'user' and row.get('content') == original for row in main['messages'])
    assert len([row for row in requests if row['purpose'] == 'publication_review']) == 1
    restored = load_analysis_state(loop.session_id)
    assert read_answer(loop.session_id, restored.accepted_answers[-1]) == answer


class TestAudienceDetection:

    def test_a01_business_self_identification(self):
        assert detect_audience("我是业务人员，解释这些结果") == "business"
        prompt = _prompt("我是业务人员，解释这些结果")
        assert "受众适配（业务人员）" in prompt
        assert "业务含义" in prompt or "业务含义" in prompt

    def test_a02_analyst_self_identification(self):
        assert detect_audience("我是数据分析师，给方法细节") == "analyst"
        prompt = _prompt("我是数据分析师，给方法细节")
        assert "受众适配（数据分析师）" in prompt
        assert "口径" in prompt and "方法" in prompt

    def test_a03_manager_report_request(self):
        assert detect_audience("给管理层汇报这些结论") == "manager"
        prompt = _prompt("给管理层汇报这些结论")
        assert "受众适配（管理者）" in prompt
        assert "优先级" in prompt and "停止条件" in prompt

    def test_a04_shared_baseline_present_for_every_audience(self):
        audiences = ("business", "analyst", "manager", "general")
        prompts = {a: _prompt("分析收入趋势", audience=a) for a in audiences}
        baseline_markers = ("数值", "范围", "限制")
        for audience, prompt in prompts.items():
            assert "受众适配" in prompt, audience
            assert all(marker in prompt for marker in baseline_markers), audience

    def test_a05_current_turn_request_wins_over_previous(self):
        assert detect_audience("我是业务人员，解释这些结果") == "business"
        assert detect_audience("换成数据分析师视角，给出方法和误差") == "analyst"

    def test_a06_plain_language_switches_proficiency_per_turn(self):
        assert resolve_proficiency("auto", "用大白话解释这个结果", []) == "beginner"
        assert resolve_proficiency("auto", "给出 p 值、置信区间与效应量", []) == "advanced"

    def test_a07_no_identity_inferred_from_data_or_questions(self):
        assert detect_audience("分析经理带来的数据") == "general"
        assert detect_audience("什么是回归分析") == "general"

    def test_a08_mixed_request_keeps_per_turn_audience_and_shared_facts(self):
        audience = detect_audience("给管理层汇报，同时保留分析师口径")
        assert audience == "manager"
        prompt = _prompt("给管理层汇报，同时保留分析师口径")
        assert "受众适配（管理者）" in prompt
        # 共用底线保证同一事实集：分析口径信息在底线中保留
        assert "限制" in prompt

    def test_auto_proficiency_is_not_overwritten_by_detection(self):
        # D07: auto 检测值不得写回，后续轮次仍可重新检测
        assert detect_user_proficiency("用大白话", None) == "beginner"
        assert detect_user_proficiency("再看p值和置信区间", None) == "advanced"
