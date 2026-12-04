"""P6 (D07): audience adaptation separated from proficiency (A01–A08)."""

from data_agent.session.history import committed_answer_refs

import pytest
from tests.test_trusted_publication_semantics import engine

from data_agent.agent.prompts import (
    build_system_prompt,
    resolve_proficiency,
)


def _prompt(user_input: str, proficiency: str = "auto", audience: str | None = None) -> str:
    effective_audience = audience if audience is not None else "general"
    return build_system_prompt(
        tool_list="list_data",
        user_input=user_input,
        user_requirements=user_input,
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
    assert committed_answer_refs(state.session_id), events
    answer = read_answer(loop.session_id, committed_answer_refs(state.session_id)[-1])
    assert wording in answer['body'] and answer['audit_status'] == 'reviewed'
    assert all(row['status'] == 'answered' for row in answer['requirement_outcomes'])
    assert any(row['source_request'] == original for row in answer['source_snapshot']['requirements'])
    assert not state.tool_receipts and not answer['artifact_refs']
    main, = [row for row in requests if row['purpose'] == 'main']
    assert any(row.get('role') == 'user' and row.get('content') == original for row in main['messages'])
    assert len([row for row in requests if row['purpose'] == 'publication_review']) == 1
    restored = load_analysis_state(loop.session_id)
    assert read_answer(loop.session_id, committed_answer_refs(restored.session_id)[-1]) == answer


@pytest.mark.parametrize('audience,heading,markers', [
    ('business','业务人员',('业务含义',)),
    ('analyst','数据分析师',('口径','方法')),
    ('manager','管理者',('优先级','停止条件')),
    ('general','通用',('核心发现',)),
])
def test_explicit_audience_keeps_shared_facts_and_original_request(audience,heading,markers):
    original='给管理层汇报，同时保留分析师口径'
    prompt=_prompt(original,audience=audience)
    assert '受众适配（'+heading+'）' in prompt
    assert all(value in prompt for value in ('数值','范围','限制',*markers))
    assert original in prompt


@pytest.mark.parametrize('originals', [
    ('我是业务人员，解释这些结果',),
    ('我是数据分析师，给方法细节',),
    ('给管理层汇报这些结论',),
    ('我是业务人员，解释这些结果','换成数据分析师视角，给出方法和误差'),
    ('用大白话解释这个结果','给出 p 值、置信区间与效应量'),
    ('分析经理带来的数据',),
    ('什么是回归分析',),
    ('给管理层汇报，同时保留分析师口径',),
    ('用大白话','再看p值和置信区间'),
    ('帮我看下这个数据，我不太懂',),
    ('简单说一下啥意思',),
    ('看一眼这个数据',),
    ('能不能通俗一点说',),
    ('做个时间序列的ARIMA分析，看看季节性分解',),
    ('检查一下这个回归模型的p值和置信区间',),
    ('用A/B测试验证这个假设，检查显著性',),
    ('分析一下销售数据的趋势',),
    ('对比一下各渠道的转化率',),
    ('做一个相关性分析',),
    ('做个回归分析看看p值','再检查一下置信区间','继续分析'),
    ('帮我看看这个数据有什么问题',),
    ('用 Mann-Whitney U 检验对比两组的转化率差异，看 p 值和 effect size',),
    ('什么是 p 值？','怎么理解置信区间？','帮我分析'),
    ('帮我看下数据',),('我不太懂这个',),('能不能通俗一点解释',),
    ('做个回归分析看看R²和显著性水平',),
    ('时间序列ARIMA模型，检查一下季节性和自相关',),
    ('对比各渠道的转化率',),('做个聚类分析看看k-means效果',),
    ('I am a beginner: explain p-values and confidence intervals in plain English.',),
])
def test_original_audience_and_proficiency_wording_reaches_sdk_without_host_classification(engine,originals):
    """Original parser inputs now witness actual supply, not natural-model quality."""
    from tests.support.publication_runtime import _NativeProductModel, declare_review_original
    from tests.test_n2_multiturn_context import fixed_client
    loop,_=engine; requests=[]
    for original in originals:
        author=_NativeProductModel('尚未执行数据计算；此处只保留本轮说明要求。',None,None,None,[])
        for declared in originals: declare_review_original(author,original=declared)
        declare_review_original(loop,original=original)
        loop.client=loop.auxiliary_llm_client=fixed_client(author,requests)
        list(loop.stream_turn(original))
        current=[row for row in requests if row['purpose']=='main' and
            any(message.get('role')=='user' and message.get('content')==original for message in row['messages'])]
        assert current, original
        frame=current[-1]
        system='\n'.join(message.get('content','') for message in frame['messages']
            if message.get('role')=='system' and isinstance(message.get('content'),str))
        assert '你是数据分析助手' in system
        assert not any('用户水平适配（'+level+'）' in system for level in ('初学者','中等','高级'))
        assert loop.context.user_proficiency=='auto' and not hasattr(loop.context,'detected_proficiency')
    for original in originals:
        assert any(any(message.get('role')=='user' and message.get('content')==original
            for message in request['messages']) for request in requests if request['purpose']=='main')
        assert any(message.get('role')=='user' and message.get('content')==original for message in frame['messages'])


def test_explicit_proficiency_is_preserved_and_auto_has_no_inferred_level():
    for level in ('beginner','intermediate','advanced','auto'):
        assert resolve_proficiency(level)==level
    assert '用户水平适配' not in _prompt('I am a beginner asking about regression and p-values.')
