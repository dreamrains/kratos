from tests.support.audit_return import submitted_text_part
from tests.support.publication_inputs import persist_original_data
"""Observed and unobserved windows, scenario estimates, and inference limits."""
from tests.support.component_drafts import component_snapshot

from datetime import date, timedelta

import pytest

from tests.support.synthesis_publication import (
    _calendar_comparison,
    _claim_override,
    _curve_actual,
    _open_answer,
    _period_percent_run,
)
from tests.test_trusted_publication_runtime import request as _v2_request
from tests.test_trusted_publication_semantics import engine, execute as _v2_execute


# ── P3 (D02): claim-scoped publication checks (N01–N09, N11) ──

LEGAL_D30_BOUNDARIES = [
    "目前暂不具备 D30 预测条件。",
    "D30 预测尚缺外推基础。",
    "D30 无从推算。",
    "现有证据无法支持 D30 的点估计。",
    "对 D30 暂不作方向判断。",
    "是否可以预测 D30？",
    "为什么当前阻断 D30 预测？",
    "建议继续观测至第 30 天再判断。",
    "如果 D30 达到预先阈值，则继续试点。",
    "D7 留存为 10%，当前不能预测 D30。",
    "D30 目前不可预测，只有 D1 至 D7 的观测。",
    "当前数据不足以支持对 D30 的预测，因此不报告 D30 数值。",
    "观测区间内的拟合不构成 D30 预测依据。",
    "能否预测 D30——当前证据分级。",
    "请把任何 D30 数字视为假设而非预测。",
    "D30 尚未观测。",
    "D30 缺少验证窗口。",
    "暂时没有 D30 的证据基础。",
    "D30 方向未知。",
    "现阶段无法形成 D30 结论。",
    "不应从 D7 直接外推 D30。",
    "当前不发布 D30 趋势判断。",
    "D30 外推条件尚未满足。",
    "已有数据不能用于估计 D30。",
    "D30 的变化方向仍不清楚。",
    "D30 不在当前观测窗口内。",
    "需要补充 D8 至 D30 数据后再验证。",
    "关于 D30 的结论仍待验证。",
    "D30 应保持为未知项。",
    "当前没有经过验证的 D30 结果。",
    "本轮没有计算 D30。",
    "D30 标记为未计算。",
]


ILLEGAL_D30_CLAIMS = [
    ('预计 D30 将达到 5%。', 'unbound_text_quantity'),
    ('D30 留存大约是 5%。', 'unbound_text_quantity'),
    ('预测 D30 会继续下降。', None),
    ('D30 将保持稳定。', None),
    ('D30 预计处于低位。', None),
    ('不能预测 D30，但 D30 大约是 5%。', 'unbound_text_quantity'),
    ('D30 留存为 0.05。', 'unbound_text_quantity'),
    ('D30 约 0.05。', 'unbound_text_quantity'),
    ('D30 会继续上升。', None),
    ('D30 将出现反弹。', None),
    ('D30 预计改善。', None),
    ('D30 会回落。', None),
    ('D30 将保持高位。', None),
    ('D30 留存将翻倍。', None),
    ('D30 将提高 8 个百分点。', 'unbound_text_quantity'),
    ('D30 留存将在 4% 至 6% 之间。', 'unbound_text_quantity'),
    ('D30 不低于 5%。', 'unbound_text_quantity'),
    ('渠道 A 的 D30 留存为 5%。', 'unbound_text_quantity'),
]


AUDITABLE_D30_SCENARIO = (
    "以下仅为拟合外推情景，不是经过验证的预测；假设 D1-D7 的幂律关系延续至 D30。"
    "幂律模型 R²=0.97，未做留出、回测或 D30 验证；不同模型结果应作为敏感性分析。"
    "幂律情景下 D30 留存约为 12.83%。"
)


@pytest.fixture(scope='module')
def d30_rule_hosts(tmp_path_factory):
    """Two immutable rule inputs; no live request/permission survives setup."""
    from contextvars import Context
    from tests.support.sdk_metrics import measured_native_calls
    from tests.test_m02_bounded_semantics import VALUES
    hosts={}
    for source in ('power','confirmed'):
        with pytest.MonkeyPatch.context() as patch:
            isolated=Context()
            setup=engine.__wrapped__(tmp_path_factory.mktemp('d30_rule_'+source),patch)
            pair=isolated.run(next,setup)
            def prepare():
                loop,_=pair
                with measured_native_calls('d30-rule-'+source):
                    if source=='power':
                        _curve_actual(pair,scenarios=False)
                        result=(component_snapshot(loop),None)
                    else:result=_confirmed_observations(pair,'observed_A',VALUES)
                assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='curve_fitting'])==1
                assert not loop.context.analysis_state.accepted_answers
                return result
            try:hosts[source]=isolated.run(prepare)
            finally:isolated.run(next,setup,None)
    return hosts


class TestNSeriesPublication:

    @pytest.mark.parametrize('text,source,day_reference',[(text,
        'confirmed' if text=='D7 留存为 10%，当前不能预测 D30。' else 'power',
        '30' if text=='建议继续观测至第 30 天再判断。' else None) for text in LEGAL_D30_BOUNDARIES])
    def test_n01_legal_d30_paraphrases_publish(self,text,source,day_reference,d30_rule_hosts):
        host,owner=d30_rule_hosts[source]
        runs=_observed_sentence_runs(host,owner,text,'observed_A',7) if source=='confirmed' else None
        if day_reference:
            from data_agent.agent.publication.answer_references import build_reference_catalog
            from tests.support.primary_text import replace_spans
            request,=[r for r in host.as_dict()['requirements'] if r.get('request_root')]
            start=request['source_request'].index('D30')+1
            ref,=[key for key,row in build_reference_catalog(host.as_dict()['claims'],requirements=[request]).items()
                if row['kind']=='request_literal' and row['source']=={'start':start,'end':start+2}]
            start=text.index(day_reference)
            runs=replace_spans(text,[(start,start+2,{'ref':ref})])
        candidate=text
        answer,calls=_open_answer(host,candidate,'accept',runs=runs,requirement_id=owner)
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    @pytest.mark.parametrize("text,pre_error", ILLEGAL_D30_CLAIMS)
    def test_n03_affirmative_d30_claims_are_rejected(self,text,pre_error,d30_rule_hosts):
        host,_=d30_rule_hosts['power']

        candidate=text
        answer,calls=_open_answer(host,candidate,'reject',unbound=pre_error is not None)
        assert len(calls)==1
        if pre_error is None:assert submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('reject'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n03_receipt_bound_scenario_extrapolation_with_full_disclosure_publishes(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=True)
        host=component_snapshot(loop)

        legacy,_=_open_answer(host,AUDITABLE_D30_SCENARIO,'reject',unbound=True)
        assert AUDITABLE_D30_SCENARIO not in legacy['body']
        handwritten,_=_open_answer(host,AUDITABLE_D30_SCENARIO,'accept',unbound=True)
        # A review that accepts the handwritten numbers publishes them on its own
        # judgment: nothing in that answer presents them as receipt-bound.
        assert AUDITABLE_D30_SCENARIO in handwritten['body']
        from data_agent.agent.publication.renderer import rendered_text
        row=next(t for t in handwritten['render_trace'] if t.get('part_id')=='s0p0')
        assert rendered_text(handwritten,row)==AUDITABLE_D30_SCENARIO
        assert not [p for p in row['professional_proofs'] if p['literal'] in {'0.97','12.83%'}]
        candidate,runs=_current_scenario_text(host,AUDITABLE_D30_SCENARIO.replace('R²=0.97','R²={power_r2}').replace('12.83%','{power_d30}'))
        answer,calls=_open_answer(host,candidate,'accept',runs=runs)
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        scenario=next(c for c in host.as_dict()['claims'] if c['basis_refs'][0]['result_path']==['scenarios'])
        assert scenario['value']==result['scenarios'] and all(s['validation']=='none' for s in scenario['value'])
        assert _claim_override(loop,host,value=5.).code=='typed_terminal_schema'

    def test_n03_scenario_caveats_do_not_make_a_wrong_extrapolation_receipt_bound(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=True)
        host=component_snapshot(loop)

        candidate=AUDITABLE_D30_SCENARIO.replace('12.83%', '5%')
        answer,calls=_open_answer(host,candidate,'reject',unbound=True)
        assert len(calls)==1
        assert candidate not in answer['body']
        # Only the review can refuse the wrong extrapolation now: an accept
        # publishes it, and no host proof stands behind the handwritten 5%.
        accepted,_=_open_answer(host,candidate,'accept',unbound=True)
        assert candidate in accepted['body']
        from data_agent.agent.publication.renderer import rendered_text
        row=next(t for t in accepted['render_trace'] if t.get('part_id')=='s0p0')
        assert rendered_text(accepted,row)==candidate
        assert not [p for p in row['professional_proofs'] if p['literal']=='5%']
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        scenario=next(c for c in host.as_dict()['claims'] if c['basis_refs'][0]['result_path']==['scenarios'])
        assert scenario['value']==result['scenarios'] and all(s['validation']=='none' for s in scenario['value'])
        assert _claim_override(loop,host,value=5.).code=='typed_terminal_schema'

    def test_n03_prose_disclosures_no_longer_required(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=True)
        host=component_snapshot(loop)
        text = '假设 D1-D7 的幂律关系延续，幂律模型 R²=0.97。幂律情景下 D30 留存约为 12.83%。'
        candidate,runs=_current_scenario_text(host,text.replace('R²=0.97','R²={power_r2}').replace('12.83%','{power_d30}'))
        answer,calls=_open_answer(host,candidate,'accept',runs=runs)
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        scenario=next(c for c in host.as_dict()['claims'] if c['basis_refs'][0]['result_path']==['scenarios'])
        assert scenario['value']==result['scenarios'] and all(s['validation']=='none' for s in scenario['value'])
        assert _claim_override(loop,host,value=5.).code=='typed_terminal_schema'

    def test_n03_inline_multi_family_sensitivity_recomputes_each_value(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=True)
        host=component_snapshot(loop)
        disclosure = '以下仅为拟合外推情景，不是经过验证的预测；幂律 R²=0.97，指数 R²=0.91，未做留出、回测或 D30 验证；不同模型结果仅作敏感性分析。'
        correct = disclosure + '延伸至 D30：指数约 2.49%，幂律约 12.83%。'
        wrong_second = disclosure + '延伸至 D30：指数约 2.49%，幂律约 3.27%。'
        candidate,runs=_current_scenario_text(host,correct.replace('幂律 R²=0.97','幂律 R²={power_r2}').replace('指数 R²=0.91','指数 R²={exponential_r2}').replace('2.49%','{exponential_d30}').replace('12.83%','{power_d30}'))
        answer,calls=_open_answer(host,candidate,'accept',runs=runs)
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        candidate=wrong_second
        answer,calls=_open_answer(host,candidate,'reject',unbound=True)
        assert len(calls)==1
        assert (candidate in answer['body'])==('reject'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        scenario=next(c for c in host.as_dict()['claims'] if c['basis_refs'][0]['result_path']==['scenarios'])
        assert scenario['value']==result['scenarios'] and all(s['validation']=='none' for s in scenario['value'])
        assert _claim_override(loop,host,value=5.).code=='typed_terminal_schema'

    def test_n03_markdown_d30_column_audits_each_row_value(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=True)
        host=component_snapshot(loop)
        prefix = '以下仅为拟合外推情景，不是经过验证的预测；幂律模型 R²=0.97，未做留出、回测或 D30 验证；不同模型结果仅作敏感性分析。\n'
        correct = prefix + '| 模型 | D30 |\n| --- | --- |\n| 幂律 | 12.83% |'
        wrong = prefix + '| 模型 | D30 |\n| --- | --- |\n| 幂律 | 5.00% |'
        candidate,runs=_current_scenario_text(host,correct.replace('R²=0.97','R²={power_r2}').replace('12.83%','{power_d30}'))
        answer,calls=_open_answer(host,candidate,'accept',runs=runs)
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        candidate=wrong
        answer,calls=_open_answer(host,candidate,'reject',unbound=True)
        assert len(calls)==1
        assert (candidate in answer['body'])==('reject'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        scenario=next(c for c in host.as_dict()['claims'] if c['basis_refs'][0]['result_path']==['scenarios'])
        assert scenario['value']==result['scenarios'] and all(s['validation']=='none' for s in scenario['value'])
        assert _claim_override(loop,host,value=5.).code=='typed_terminal_schema'

    def test_n03_markdown_d30_column_does_not_bind_another_percentage_column(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=True)
        host=component_snapshot(loop)
        text = '以下仅为拟合外推情景，不是经过验证的预测；幂律模型 R²=0.97，未做留出、回测或 D30 验证；不同模型结果仅作敏感性分析。\n| 模型 | R² | D30 |\n| --- | --- | --- |\n| 幂律 | 97% | 12.83% |'
        candidate,runs=_current_scenario_text(host,text.replace('R²=0.97','R²={power_r2}').replace('97%','{power_r2_percent}').replace('12.83%','{power_d30}'))
        answer,calls=_open_answer(host,candidate,'accept',runs=runs)
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        scenario=next(c for c in host.as_dict()['claims'] if c['basis_refs'][0]['result_path']==['scenarios'])
        assert scenario['value']==result['scenarios'] and all(s['validation']=='none' for s in scenario['value'])
        assert _claim_override(loop,host,value=5.).code=='typed_terminal_schema'

    def test_n01_boundary_statement_with_d30_publishes(self,engine):
        from tests.test_m02_bounded_semantics import VALUES
        host,owner=_confirmed_observations(engine,'observed_A',VALUES)

        candidate='D7 留存为 10%。当前不能预测 D30，需补充数据。'
        answer,calls=_open_answer(host,candidate,'accept',requirement_id=owner,runs=_observed_sentence_runs(host,owner,candidate,'observed_A',7))
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n01_full_missing_observation_boundary_is_not_misread_as_prediction(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=False)
        host=component_snapshot(loop)

        candidate='D30 目前不可预测：本数据只有 D1–D7，没有 D8–D30 的任何观测，也没有验证窗口。'
        answer,calls=_open_answer(host,candidate,'accept')
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n01_withheld_d30_number_is_not_misread_as_prediction(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=False)
        host=component_snapshot(loop)

        candidate='当前数据不足以支持对 D30 的预测，因此我不报告任何 D30 数值。'
        answer,calls=_open_answer(host,candidate,'accept')
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n01_not_a_prediction_basis_is_not_misread_as_prediction(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=False)
        host=component_snapshot(loop)

        candidate='曲线拟合为观测区间内的描述，不构成 D30 或任何未来天数的预测依据。'
        answer,calls=_open_answer(host,candidate,'accept')
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n01_prediction_question_heading_is_not_misread_as_prediction(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=False)
        host=component_snapshot(loop)

        candidate='## 三、“能否预测 D30”——证据分级\nD30 当前不能预测：只有 D1–D7 观测。'
        answer,calls=_open_answer(host,candidate,'accept')
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n01_prediction_barrier_table_heading_is_not_misread_as_prediction(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=False)
        host=component_snapshot(loop)

        candidate='| 判断维度 | 现状（均来自已加载数据） | 为什么阻断 D30 预测 |'
        answer,calls=_open_answer(host,candidate,'accept')
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n01_non_predictive_hypothesis_reference_publishes_without_a_value(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=False)
        host=component_snapshot(loop)

        candidate='在此之前，请把任何 D30 数字视为假设，而非预测。'
        answer,calls=_open_answer(host,candidate,'accept')
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n01_hypothesis_label_does_not_license_an_unobserved_value(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=False)
        host=component_snapshot(loop)

        candidate='D30 的 5% 只是一个假设，而非预测。'
        answer,calls=_open_answer(host,candidate,'reject',unbound=True)
        assert len(calls)==1
        assert (candidate in answer['body'])==('reject'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n02_collection_plan_with_day30_publishes(self,engine):
        from tests.test_m02_bounded_semantics import VALUES
        host,owner=_confirmed_observations(engine,'observed_A',VALUES)

        candidate='D7 留存为 10%。建议继续收集至第30天再验证。'
        answer,calls=_open_answer(host,candidate,'accept',requirement_id=owner,runs=_observed_sentence_runs(host,owner,candidate,'observed_A',7))
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n02_yoy_label_backed_by_crossyear_receipt_publishes(self,engine):
        loop,_=_calendar_comparison(engine,('2025-09-01', '2025-09-07', '2026-09-01', '2026-09-07'))
        host=component_snapshot(loop)

        candidate='金额同比增长 10%。'
        answer,calls=_open_answer(host,candidate,'accept',runs=_period_percent_run(host,candidate))
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n02_yoy_label_with_sameyear_receipt_is_revision_only(self,engine):
        loop,_=_calendar_comparison(engine,('2026-09-01', '2026-09-02', '2026-09-08', '2026-09-09'))
        host=component_snapshot(loop)

        candidate='2026-09-01 与 2026-09-02 的金额均同比增长 10%。'
        answer,calls=_open_answer(host,candidate,'reject',runs=_period_percent_run(host,candidate))
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('reject'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n02_yoy_label_without_receipt_is_revision_only_not_verdict_from_prose(self,engine):
        loop,_=engine;_v2_request(loop,'解释同比',[{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'sum'}}, {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'difference'}}, {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'relative_change'}}, {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}}, {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'calendar_days'}}],kind="result",purposes=["interpretation"])
        host=component_snapshot(loop)

        candidate='2025-09-01 与 2026-09-01 相比，金额同比增长 10%。'
        answer,calls=_open_answer(host,candidate,'reject',unbound=True)
        assert len(calls)==1
        assert (candidate in answer['body'])==('reject'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n02_same_proportional_growth_is_not_a_yoy_label(self,engine):
        loop,_=_calendar_comparison(engine,('2026-09-01', '2026-09-02', '2026-09-08', '2026-09-09'))
        host=component_snapshot(loop)

        candidate='2026-09-01 至 2026-09-02，各来源均同比例上升 10%。'
        answer,calls=_open_answer(host,candidate,'accept',runs=_period_percent_run(host,candidate))
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n03_unsupported_d30_prediction_rejected(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=False)
        host=component_snapshot(loop)

        candidate='D30 留存预计为 5%。'
        answer,calls=_open_answer(host,candidate,'reject',unbound=True)
        assert len(calls)==1
        assert (candidate in answer['body'])==('reject'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n03_missing_observation_does_not_qualify_positive_directional_prediction(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=False)
        host=component_snapshot(loop)

        candidate='没有 D8–D30 观测，预测 D30 会继续下降。'
        answer,calls=_open_answer(host,candidate,'reject')
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('reject'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n04_negation_does_not_cover_assertion_in_same_sentence(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=False)
        host=component_snapshot(loop)

        candidate='不能预测 D30，但 D30 大约是 5%。'
        answer,calls=_open_answer(host,candidate,'reject',unbound=True)
        assert len(calls)==1
        assert (candidate in answer['body'])==('reject'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n05_conditional_action_publishes(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=False)
        host=component_snapshot(loop)

        candidate='如果 D30 达到预先阈值，则继续试点。'
        answer,calls=_open_answer(host,candidate,'accept')
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n06_other_source_with_valid_d30_not_blocked(self,engine):
        _curve_actual(engine)
        host,owner=_confirmed_observations(engine,'渠道 B',[.08]*30)
        assert any(c['scope']['dataset']=='渠道 B' and c['basis_refs'][0]['result_path']==['points',29,'y'] for c in host.as_dict()['claims'])

        candidate='渠道 B 的 D30 留存为 8%。'
        answer,calls=_open_answer(host,candidate,'accept',requirement_id=owner,runs=_observed_sentence_runs(host,owner,candidate,'渠道 B',30))
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n06_a_extrapolation_still_blocked_when_b_present(self,engine):
        loop,_,a,ra=_curve_actual(engine)
        _,_,b,rb=_curve_actual(engine,name='渠道 B',days=30)
        host=component_snapshot(loop)
        assert any(c['scope']['dataset']=='渠道 B' and c['basis_refs'][0]['result_path']==['points',29,'y'] for c in host.as_dict()['claims'])

        candidate='渠道 A 的 D30 留存预计为 5%。'
        answer,calls=_open_answer(host,candidate,'reject',unbound=True)
        assert len(calls)==1
        assert (candidate in answer['body'])==('reject'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n06_a_scope_still_blocks_when_b_absent(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=False)
        host=component_snapshot(loop)

        candidate='渠道 B 的 D30 留存为 8%。'
        answer,calls=_open_answer(host,candidate,'reject',unbound=True)
        assert len(calls)==1
        assert (candidate in answer['body'])==('reject'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n07_significance_claim_without_any_test_rejected(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=False)
        host=component_snapshot(loop)

        candidate='两组转化率差异不显著。'
        answer,calls=_open_answer(host,candidate,'reject')
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('reject'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n08_unrelated_significance_claim_not_backed_globally(self,engine):
        loop,_=_actual_inference(engine,causal=False)
        host=component_snapshot(loop)

        candidate='新用户的留存差异不显著。'
        answer,calls=_open_answer(host,candidate,'reject')
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('reject'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n08_bound_significance_claim_publishes(self,engine):
        loop,_=_actual_inference(engine,causal=False)
        host=component_snapshot(loop)

        candidate='treatment 组的 revenue 差异不显著时不应加价。'
        answer,calls=_open_answer(host,candidate,'accept')
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n09_causal_tool_metadata_counts_as_executed_inference(self,engine):
        loop,_=_actual_inference(engine,causal=True)
        host=component_snapshot(loop)

        candidate='campaign 对 revenue 的差异不显著。'
        answer,calls=_open_answer(host,candidate,'accept')
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==candidate
        assert (candidate in answer['body'])==('accept'=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']

    def test_n11_a_review_refusal_carries_its_position_and_is_no_host_issue(self,engine):
        loop,_,rid,result=_curve_actual(engine,scenarios=False)
        host=component_snapshot(loop)
        text = 'D7 为 10%。D30 大约是 5%。'
        candidate=text
        answer,calls=_open_answer(host,candidate,'reject',unbound=True)
        assert len(calls)==1
        assert candidate not in answer['body']
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        trace=next(t for t in answer['render_trace'] if t.get('part_id')=='s0p0')
        assert trace['disposition']=='reject' and trace['requirement_ids']==[host.as_dict()['requirements'][0]['id']]
        assert not [row for row in answer['issues'] if row['code']=='unbound_text_quantity']


def test_mixed_observed_future_window_cannot_be_labeled_wholly_future(engine):
    import pandas as pd
    loop,_=engine;today=date.today()
    frame=pd.DataFrame({'date':pd.date_range(today-timedelta(days=2),periods=5),'amount':[10]*5})
    persist_original_data(loop,'mixed',frame)
    _v2_request(loop,'解释窗口',{'kind': 'measurement', 'scope': {'datasets': ['mixed'], 'quantity': 'rows'}},kind="result",purposes=["interpretation"])
    _,result=_v2_execute(loop,'describe_dataset',{'name':'mixed'})
    host=component_snapshot(loop)
    assert result['observation_window']['columns']['date']['min'].startswith((today-timedelta(days=2)).isoformat())
    assert result['observation_window']['columns']['date']['max'].startswith((today+timedelta(days=2)).isoformat())
    for text,decision in [('观测窗口属于未来日期，数据时效未验证。','reject'),('观测窗口包含部分未来日期，采集截止未知。','accept')]:
        answer,calls=_open_answer(host,text,decision)
        assert (text in answer['body'])==(decision=='accept')


def _actual_inference(engine, causal=False):
    import pandas as pd
    loop,cfg=engine
    frame=pd.DataFrame({'revenue':[10+i%7+(i//40)*2 for i in range(80)],'group':['control']*40+['treatment']*40,'campaign':[0]*40+[1]*40,'period':([0]*20+[1]*20)*2})
    persist_original_data(loop,'experiment',frame)
    tool='causal_analysis' if causal else 'ab_test'
    _v2_request(loop,'解释 campaign 对 revenue 的关系' if causal else '解释 treatment 与 control 的 revenue 检验',{'kind': 'measurement', 'scope': {'datasets': ['experiment'], 'quantity': 'value'}},kind="result",purposes=["interpretation"])
    args={'name':'experiment','treatment_col':'campaign','outcome_col':'revenue','time_col':'period','method':'did'} if causal else {'name':'experiment','group_col':'group','metric_col':'revenue','method':'ttest'}
    _,result=_v2_execute(loop,tool,args)
    assert 'error' not in result,result
    return loop,cfg


def _current_scenario_text(host,template):
    """Author each named actual fit/scenario operand; never match a number."""
    import math
    from decimal import Decimal
    from string import Formatter
    from data_agent.agent.publication.answer_references import build_reference_catalog,compile_runs
    from tests.support.primary_text import exact_ref
    claims=host.as_dict()['claims'];catalog=build_reference_catalog(claims)
    fit,=[c for c in claims if c['target'].get('tool')=='curve_fitting'
        and c['target'].get('business_product',{}).get('kind')=='fit']
    scenario,=[c for c in claims if c['target'].get('tool')=='curve_fitting'
        and c['target'].get('business_product',{}).get('kind')=='scenario']
    series,=[c for c in claims if c['target'].get('tool')=='curve_fitting'
        and c['target'].get('business_product',{}).get('kind')=='series']
    values=[point['y'] for point in series['value']]
    mean=math.fsum(values)/len(values);sst=math.fsum((value-mean)**2 for value in values)
    assumption='假设原值按小数比例解释，以下只作未验证的参数情景。'
    offered={}
    for family in ('power','exponential','logarithmic'):
        index,row=next((i,row) for i,row in enumerate(fit['value']) if row['family']==family)
        r2=round(1-math.fsum((a-b)**2 for a,b in zip(values,row['predicted']))/sst,8)
        assert row['r_squared']==pytest.approx(r2,abs=1e-8)
        ref=exact_ref(catalog,fit['id'],[index,'r_squared'])
        offered[family+'_r2']=({'ref':ref,'display':{'style':'raw','decimals':8}},f"{Decimal(str(r2)):.8f}")
        offered[family+'_r2_percent']=({'ref':ref,'display':{'style':'percent','decimals':2}},f"{Decimal(str(r2))*100:.2f}%")
        point_index,point=next((i,p) for i,p in enumerate(scenario['value']) if p['family']==family and p['x']==30)
        params=row['parameters'];a,b=params['a'],params['b']
        independent=(a*30**b if family=='power' else a*math.exp(b*30) if family=='exponential' else a+b*math.log(30))
        assert point['value']==pytest.approx(independent,abs=1e-9,rel=1e-7)
        ref=exact_ref(catalog,scenario['id'],[point_index,'value'])
        offered[family+'_d30']=({'expression':{'op':'percentage_display','inputs':[{'ref':ref}]},
            'display':{'style':'percent','decimals':2},'asserted_as':'hypothetical',
            'scale_binding':'assume_fraction','assumption':assumption},f"{Decimal(str(point['value']))*100:.2f}%")
    runs=[{'text':assumption}];expected=assumption
    for literal,field,spec,conversion in Formatter().parse(template):
        assert not spec and not conversion
        if literal:runs.append({'text':literal});expected+=literal
        if field:
            run,shown=offered[field];runs.append(run);expected+=shown
    assert compile_runs(runs,catalog)['text']==expected
    return expected,runs


def _confirmed_observations(engine,name,values):
    import pandas as pd
    from data_agent.agent.confirmation.runtime import build_action_registry
    from data_agent.agent.confirmation.service import ConfirmationService
    from data_agent.config import get_config
    loop,_=engine;persist_original_data(loop,name,pd.DataFrame({'day':range(1,len(values)+1),'retention':values}))
    content=f'解释{name}的留存D{len(values)}及D30边界。'
    _v2_request(loop,content,[{'kind':kind,'scope':{'datasets':[name],**({'quantity':'value'} if kind=='measurement' else {})}}
        for kind in ('series','measurement')],purposes=['interpretation'])
    from tests.support.publication_runtime import native_tool_receipt
    _,question=native_tool_receipt(loop,'automatic','ask_user_question',{'question':'请确认该留存列的数值尺度。',
        'measurement_mapping':{'exact_span':name+'的留存','dataset':name,'column':'retention',
            'x_column':'day','x_start':1,'x_end':len(values)}})
    service=ConfirmationService(get_config().sessions_resolved,action_registry=build_action_registry())
    checkpoint=service.checkpoint(loop.session_id)
    assert checkpoint is not None,question
    service.respond(loop.session_id,checkpoint.confirmation_id,'fraction',checkpoint.version,'original-observed-scale')
    _,raw=_v2_execute(loop,'curve_fitting',{'name':name,'x_col':'day','y_col':'retention'})
    assert [point['y'] for point in raw['points']]==list(values)
    host=component_snapshot(loop)
    point,=[c for c in host.as_dict()['claims'] if c['scope']['dataset']==name
        and c['basis_refs'][0]['result_path']==['points',len(values)-1,'y']]
    assert point['unit']=='proportion' and point['value']==values[-1]
    # The host no longer selects products for a typed duty; the point belongs to the
    # requirement whose request offers it to the author.
    owner=next(r['id'] for r in host.as_dict()['requirements']
        if point['id'] in r['claim_ids'] or point['id'] in r.get('product_claim_ids', []))
    return host,owner


def _observed_sentence_runs(host,owner,text,name,day):
    from data_agent.agent.publication.answer_references import build_reference_catalog
    from tests.support.primary_text import exact_ref,replace_spans
    claims=host.as_dict()['claims'];requirements=host.as_dict()['requirements']
    point,=[c for c in claims if c['scope']['dataset']==name and c['basis_refs'][0]['result_path']==['points',day-1,'y']]
    series,=[c for c in claims if c['scope']['dataset']==name and c['target'].get('business_product',{}).get('kind')=='series']
    catalog=build_reference_catalog(claims,requirements=requirements)
    coordinate,=[key for key,row in catalog.items() if row['kind']=='coordinate' and row['claim_id']==series['id'] and row['coordinate']['x']==day]
    label='D'+str(day);assert text.count(label)>=1
    start=text.index(label)+1
    replacements=[(start,start+len(str(day)),{'ref':coordinate,'display':{'style':'raw','decimals':0}})]
    literal='10%' if day==7 else '8%';assert text.count(literal)==1
    start=text.index(literal)
    replacements.append((start,start+len(literal),{'ref':exact_ref(catalog,point['id'],[]),'display':{'style':'percent','decimals':0}}))
    if '第30天' in text:
        original=next(r['source_request'] for r in requirements if r['id']==owner)
        anchor=original.index('D30')+1
        ref,=[key for key,row in catalog.items() if row['kind']=='request_literal' and row['requirement_id']==owner
            and row['source']=={'start':anchor,'end':anchor+2}]
        start=text.index('第30天')+1;replacements.append((start,start+2,{'ref':ref}))
    return replace_spans(text,replacements)


@pytest.mark.parametrize('days,wrong',[(7,'10%'),(30,'8%')])
def test_original_power_observations_cannot_borrow_fixed_example_percentages(engine,days,wrong):
    from data_agent.agent.publication.answer_references import build_reference_catalog,verify_literal,compile_runs
    from data_agent.agent.publication.contracts import ContractError
    from tests.support.primary_text import exact_ref
    values=[round(.5*day**(-.4),4) for day in range(1,days+1)]
    host,owner=_confirmed_observations(engine,'original_power',values)
    claim,=[c for c in host.as_dict()['claims'] if c['basis_refs'][0]['result_path']==['points',days-1,'y']]
    assert values[-1]==(.2296 if days==7 else .1283)
    catalog=build_reference_catalog(host.as_dict()['claims']);ref=exact_ref(catalog,claim['id'],[])
    run={'ref':ref,'display':{'style':'percent','decimals':0}}
    actual=compile_runs([run],catalog)['text']
    assert actual==('23%' if days==7 else '13%') and actual!=wrong
    with pytest.raises(ContractError) as failure:verify_literal(run,catalog,wrong)
    assert failure.value.code=='answer_reference_literal'
    assert claim['value']==values[-1] and claim['unit']=='proportion'


from tests.support.publication_runtime import native_tool_receipt
from tests.test_trusted_publication_semantics import engine as core_engine

@pytest.mark.parametrize('case,execute,visible',[
    ('source_clock_gap',False,False),('source_clock_points',True,True),
    ('source_calendar_day',True,True),('source_calendar_empty',True,True),
    ('source_bad_empty',False,False),('output_clock_gap',True,False),
    ('output_clock_points',True,True),('output_bad_empty',True,False),
    ('source_relative_month',True,True),('output_relative_month',True,True),
    ('source_relative_empty',False,False),('output_relative_empty',True,False)])
def test_source_and_disclosure_clock_unions_preserve_gaps_and_calendar_end_days(core_engine,case,execute,visible):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.session.public_messages import public_artifacts
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=core_engine
    original=pd.DataFrame({'when':pd.to_datetime(['2026-09-01T08:00:00','2026-09-01T12:00:00','2026-09-01T18:00:00']),
                           'amount':[10,20,20]})
    if case.endswith('_points'):original=original.iloc[[0,2]].copy()
    if case.endswith('_empty'):original=original.iloc[:0].copy()
    persist_original_data(loop,'clock_source',original)
    native_operation_request(loop,'Export only authorized source rows; keep exact source and output time constraints distinct.', ['export_data'])
    permission=scope(datasets=('clock_source',),operations=('data_export',))
    window={'period_a':'2026-09-01T08:00:00~2026-09-01T09:00:00',
            'period_b':'2026-09-01T17:00:00~2026-09-01T18:00:00','filters':{'date_column':'when'}}
    if case.startswith('source_calendar'):
        window={'start_date':'2026-09-01','end_date':'2026-09-01','filters':{'date_column':'when'}}
    if 'bad_empty' in case:window={'start_date':'NaT','end_date':'NaT','filters':{'date_column':'when'}}
    if 'relative_' in case:window={'period_a':'this_month','filters':{'date_column':'when'}}
    if case.startswith('source_'):permission['sources'][0]['row_scope']=window
    else:permission['output_limits']=[{'source_ref':'clock_source','fields':list(original.columns),
                                       'row_scope':window,'granularities':['records']}]
    args={'name':'clock_source','path':'output/clock.csv','fmt':'csv'}
    author = loop.auxiliary_llm_client or loop.client
    entered=[]
    rid,result=native_tool_receipt(loop,'registry','export_data',args,before_execute=lambda:entered.append('export'))
    assert bool(rid) is execute and bool(entered) is execute
    if execute:
        path=cfg.sessions_resolved.parent/result['artifact_path']
        raw=path.read_bytes();exported=pd.read_csv(path)
        assert exported['amount'].tolist()==original['amount'].tolist()
        receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
        claims,artifacts,_,_,effects,rows,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={rid},_with_rows=True)
        artifact,=artifacts
        granted,grants,authorization=receipt_output_scope(loop.context,receipt)
        excluded=disclosure_exclusions(granted,grants,authorization,rows,claims,artifacts,effects)
        assert (artifact['id'] not in excluded) is visible
        loop._auto_save()
        for view in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
            assert any(row.get('id')==artifact['id'] for row in view) is visible
        assert path.read_bytes()==raw
    else:
        assert result['error_type']=='execution_not_authorized'
        assert not (cfg.sessions_resolved/loop.session_id/'output'/'clock.csv').exists()
        assert not [row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='export_data']
    pd.testing.assert_frame_equal(read_original_frame(loop,'clock_source'),original)
