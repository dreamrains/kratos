"""Serve an isolated, Provider-disabled Web rehearsal for P7 browser cases.

This is a test runner, not an alternative application path.  The browser talks
to the ordinary Flask/SSE endpoints; the ordinary AgentLoop executes its real
tools, persists its session, projects current body products, and validates a
publication before the response reaches the page.  Only the model transport is
scripted.  Any attempt to use the production Provider transport raises and is
recorded in the run trace.
"""

from __future__ import annotations
from tests.support.component_drafts import model_product_slots

import argparse
import csv
import json
import os
import re
import threading
import time
from collections import defaultdict
from copy import deepcopy
from pathlib import Path
from typing import Any


def _configure_environment(run_dir: Path) -> None:
    workspace_dir = run_dir / "workspace"
    sessions_dir = run_dir / "sessions"
    os.environ.update(
        {
            "API_BASE": "http://127.0.0.1:9",
            "API_KEY": "p7-browser-rehearsal-no-provider",
            "GOLDEN_LIVE_SMOKE": "0",
            "DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED": "0",
            "MODEL_CONTEXT_TOKENS": "200000",
            "MODEL_MAX_OUTPUT_TOKENS": "128000",
            "MODEL_TOKENIZER": "tiktoken:o200k_base",
            "WORKSPACE_DIR": str(workspace_dir),
            "SESSIONS_DIR": str(sessions_dir),
        }
    )
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts.testing.run_regression import EVIDENCE_ENVIRONMENT_NAMES
    evidence_env = {name: str(run_dir / 'evidence' / f'e{i:02}') for i, name in enumerate(EVIDENCE_ENVIRONMENT_NAMES)}
    os.environ.update(evidence_env, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', GIT_OPTIONAL_LOCKS='0')
    for path in evidence_env.values():
        Path(path).mkdir(parents=True, exist_ok=False)
    (run_dir / 'evidence-env.json').write_text(json.dumps(evidence_env, indent=2), encoding='utf-8')
    (workspace_dir / "inbox").mkdir(parents=True, exist_ok=False)
    sessions_dir.mkdir(parents=True, exist_ok=False)


def _write_csv(path: Path, columns: list[str], rows: list[list[Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        writer.writerows(rows)


def _write_fixtures(run_dir: Path) -> None:
    inbox = run_dir / "workspace" / "inbox"
    _write_csv(
        inbox / "F-SALES.csv",
        ["order_id", "date", "channel", "amount"],
        [[f"O{i:02d}", f"2026-09-{i:02d}", "all", 10] for i in range(1, 13)],
    )
    _write_csv(
        inbox / "F-PROMO.csv",
        ["order_id", "channel", "order_amount", "incremental_revenue", "coupon_cost", "channel_cost"],
        [
            ["P1", "all", 20, 20, 3, 2],
            ["P2", "all", 25, 30, 4, 3],
            ["P3", "all", 35, 25, 2, 4],
            ["P4", "all", 40, 35, 5, 1],
        ],
    )
    _write_csv(
        inbox / "F-ACTION.csv",
        ["date", "amount", "campaign_cost", "net_contribution", "orders"],
        [[f"2026-09-{day:02d}", 100, 20, 80, 10] for day in range(7, 14)]
        + [[f"2026-09-{day:02d}", 110, 25, 85, 11] for day in range(14, 21)],
    )
    _write_csv(
        inbox / "F-SALES-EDGE.csv",
        ["order_id", "date", "channel", "amount"],
        [
            ["X", "2026-09-01", "A", 10], ["X", "2026-09-02", "A", None],
            ["Y", "2026-09-03", "A", 10], ["Z", "2026-09-04", "B", 0],
            ["Z", "2026-09-05", "B", 5], [None, "2026-09-06", "C", None],
        ],
    )
    _write_csv(
        inbox / "F-SALES-EDGE-V2.csv",
        ["order_id", "date", "channel", "amount"],
        [
            ["X", "2026-09-01", "A", 100], ["X", "2026-09-02", "A", None],
            ["Y", "2026-09-03", "A", 10], ["Z", "2026-09-04", "B", 0],
            ["Z", "2026-09-05", "B", 5], [None, "2026-09-06", "C", None],
        ],
    )
    _write_csv(
        inbox / "F-RET7.csv",
        ["day", "retention"],
        [[day, value] for day, value in enumerate((0.55, 0.42, 0.31, 0.24, 0.18, 0.13, 0.10), 1)],
    )
    _write_csv(
        inbox / "F-HYP.csv",
        ["date", "amount"],
        [["2026-09-01", 10], ["2026-09-02", 20], ["2026-09-03", 20]],
    )
    _write_csv(
        inbox / "F-HYP-FLAT.csv",
        ["date", "amount"],
        [["2026-09-01", 10], ["2026-09-02", 10], ["2026-09-03", 10]],
    )
    for number in range(1, 7):
        _write_csv(
            inbox / f"F-SRC{number}.csv",
            ["source", "date", "amount"],
            [
                [f"source_{number}", "2026-09-01", number * 10],
                [f"source_{number}", "2026-09-02", number * 11],
            ],
        )
        _write_csv(
            inbox / f"F-SRC{number}-FOUR.csv",
            ["source", "date", "amount"],
            [[f"source_{number}", f"2026-09-{day:02d}", number * (9 + day)]
             for day in range(1, 5)],
        )


    _write_csv(
        inbox / "F-YOY.csv", ["date", "amount"],
        [["2025-09-01", 50], ["2025-09-02", 50], ["2026-09-01", 60], ["2026-09-02", 60]],
    )



    # Four independent source tables for the original savings-card objectives.
    _write_csv(inbox / "F-CARD.csv", ["user_id", "card_amount"], [["u1",10],["u2",10],["u3",10]])
    _write_csv(inbox / "F-COUPON.csv", ["user_id", "coupon_cost"], [["u1",2],["u2",3],["u3",1]])
    _write_csv(inbox / "F-PAY-BEFORE.csv", ["order_id","user_id","date","category","amount"],
               [["b1","u1","2026-08-30","A",5],["b2","u2","2026-08-30","B",10],["b3","u3","2026-08-31","A",15]])
    _write_csv(inbox / "F-PAY-AFTER.csv", ["order_id","user_id","date","category","amount"],
               [["a1","u1","2026-09-01","A",10],["a2","u1","2026-09-02","B",20],
                ["a3","u2","2026-09-02","B",30],["a4","u3","2026-09-02","A",15],["a5","u3","2026-09-03","A",25]])
    _write_csv(inbox / "F-PROMO-V2.csv", ["order_id","channel","order_amount","incremental_revenue","coupon_cost","channel_cost"],
               [["P1","all",20,30,3,2],["P2","all",25,30,4,3],["P3","all",35,25,2,4],["P4","all",40,35,5,1]])


def _seed_legacy_confirmation_fixture() -> None:
    """Create the portable F5 legacy session used by IC-B05.

    The session is written through the production serializers.  The browser
    then loads it normally; no test-only route or alternate confirmation store
    is introduced.
    """
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.session.history import save_session

    session_id = "ic-b05-legacy"
    save_session(
        [{
            "role": "user",
            "content": "旧会话包含一个通用方法审批，恢复后应退役并重新判断真实业务缺口。",
        }],
        session_id,
    )
    state = AnalysisSessionState(session_id=session_id, data_state="data_loaded")
    state.pending_confirmations = [{
        "id": "legacy_method_pending",
        "status": "pending",
        "source": "method_playbook",
        "confirmation_type": "method_confirmation",
        "question": "是否按 Retention & Lifecycle 方法继续？",
        "options": [
            {"label": "按此方法继续", "value": "confirm_method"},
            {"label": "先补充目标口径", "value": "clarify_scope"},
        ],
        "blocking_reason": "历史模板要求确认方法。",
        "state_updates": {
            "method_confirmation": {"playbook_id": "retention_lifecycle"},
        },
    }]
    state.save()


class RunTrace:
    def __init__(self, run_dir: Path) -> None:
        self.path = run_dir / "runtime.jsonl"
        self._lock = threading.Lock()

    def append(self, event: str, **payload: Any) -> None:
        record = {"timestamp": time.time(), "event": event, **payload}
        with self._lock, self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")



# Frozen scripted inputs, not production intent heuristics or semantic oracles.
P4_REQUESTS = {
    "CONS-01": ("什么是 p 值，如何正确解释？", "knowledge_qa", "在零假设和模型假定成立时，p 值表示得到当前或更极端结果的概率；不是零假设为真的概率，也不是效应大小。应同时报告效应、区间与检验前提。"),
    "CONS-01-EN": ("What is a p value and how should it be interpreted?", "knowledge_qa", "Under the null hypothesis and model assumptions, a p value is the probability of the observed or more extreme result. It is not the probability that the null is true or an effect size. Report effect size, intervals and assumptions as well."),
    "CONS-02": ("为电商留存设计分析方案，列出所需字段和步骤", "analysis_consultation", "先定义用户粒度、首购队列和观察窗口，需要用户ID、首购日期和后续事件日期；按队列计算各日仍活跃人数及有效分母，说明未成熟窗口、缺失和去重策略，再比较队列与不确定性。这里给方案，没有分析用户数据。"),
    "CONS-02-EN": ("Design an ecommerce retention analysis, including required fields and steps.", "analysis_consultation", "Define user grain, first-purchase cohorts and observation windows. Collect user IDs, first-purchase dates and later event dates. Calculate active users with eligible denominators, treat immature windows and missing or duplicate events explicitly, and compare cohorts with uncertainty. This is a plan, not a computed result."),
    "CONS-03": ("只解释回归和相关的区别，不执行分析", "knowledge_qa", "相关描述变量共同变化；回归描述在模型及其他变量条件下响应与解释变量的关系。两者都不能仅凭关联证明因果；需检查假定、混杂与研究设计。"),
    "CONS-04": ("换成给业务同事看的说明", "result_followup", "给业务同事：这些结果只说明已加载记录的情况，先确认适用范围再决定是否需要进一步分析。"),
    "CONS-05": ("解释刚才的收入下降", "result_followup", "没有可定位的原接受结果，不能声称本次收入已经下降；可先确定指标、窗口和数据来源。"),
    "INTENT-01": ("你好，请计算总收入", "directed_analysis", "当前只能交付 amount 原值，业务币种及收入定义仍未确认。"),
    "INTENT-02": ("不要分析留存，只导出当前表", "data_operation", "仅导出当前表，未启动留存分析。"),
    "INTENT-03": ("先解释同比含义，再算当前文件的同比", "directed_analysis", "同比比较相隔一年的同一时间窗口；本例由原文件两个同口径窗口比较，不能从这个变化推断因果。"),
}

P4_CARD_METRICS = ["最终收益", "复购率", "购买偏好", "付费频次", "付费ARPU", "人均付费金额", "日均付费金额", "单次付费金额", "金额区间分布"]
P4_REQUESTS.update({
    "INTENT-04": ("分析省钱卡的最终收益、复购率、购买偏好、付费频次、付费ARPU、人均付费金额、日均付费金额、单次付费金额、金额区间分布；判断连续付费是否因省钱卡刺激提升，说明计算方式", "directed_analysis", "本次计算口径：最终收益=card_after.amount合计+card_users.card_amount合计-card_coupons.coupon_cost合计；复购率=card_after中至少两笔支付的user_id数/card_users中不同user_id数；购买偏好=按category汇总card_after.amount；付费频次=按user_id计card_after支付记录数；付费ARPU=支付额/全体有效用户数，当前缺全体有效用户分母，保持未知；人均付费金额=支付额/当前不同付费user_id数；日均付费金额=支付额/最大与最小支付日期相差天数加1（含首尾）；单次付费金额=支付额/支付记录数；金额区间分布=按[0,20)、[20,40)统计支付记录数。以上仅为当前已提供记录的声明账面口径，单位未独立核定；前后支付次数只作描述，无对照不能证明省钱卡刺激效果。"),
    "INTENT-04-REORDER": ("分析省钱卡的购买偏好、付费频次、付费ARPU、人均付费金额、日均付费金额、单次付费金额、金额区间分布、最终收益、复购率；判断连续付费是否因省钱卡刺激提升，说明计算方式", "directed_analysis", "本次计算口径：最终收益=card_after.amount合计+card_users.card_amount合计-card_coupons.coupon_cost合计；复购率=card_after中至少两笔支付的user_id数/card_users中不同user_id数；购买偏好=按category汇总card_after.amount；付费频次=按user_id计card_after支付记录数；付费ARPU=支付额/全体有效用户数，当前缺全体有效用户分母，保持未知；人均付费金额=支付额/当前不同付费user_id数；日均付费金额=支付额/最大与最小支付日期相差天数加1（含首尾）；单次付费金额=支付额/支付记录数；金额区间分布=按[0,20)、[20,40)统计支付记录数。以上仅为当前已提供记录的声明账面口径，单位未独立核定；前后支付次数只作描述，无对照不能证明省钱卡刺激效果。"),
    "M06-TYPED": ("计算账面净收益", "directed_analysis", "结果只代表已提供列的账面算式，增量收入列不证明促销因果。"),
    "M06-TYPED-REUSE": ("继续计算同范围账面净收益", "directed_analysis", "当前有效成本口径应复用，事实仍绑定本次当前列求和。"),
    "M06-TYPED-CHANGE": ("加载新版本重新计算账面净收益", "directed_analysis", "换版后的成本选择需要重新核实。"),
})
P4_REQUESTS.update({
    "INTENT-05": ("计算7日收入和复购率", "directed_analysis", "收入仅为当前 amount 原值；缺少用户标识，复购未计算。"),
    "INTENT-05-CHANGE": ("窗口改为30日收入，不再要求复购率", "directed_analysis", "旧窗口与复购要求已撤回；30日收入只使用当前已提供记录。"),
    "INTENT-05-FOLLOW": ("用大白话解释刚才的30日收入", "result_followup", "这只是该窗口内已提供订单的金额相加；没有假设未上传记录，也未恢复已经撤回的复购要求。"),
})
P4_CARD_CODE = """cards = get_dataset('card_users')
coupons = get_dataset('card_coupons')
before = get_dataset('card_before')
after = get_dataset('card_after')
counts = after.groupby('user_id').size()
days = (after['date'].max().date() - after['date'].min().date()).days + 1
total = float(after['amount'].sum())
result = {
 '最终收益': total + float(cards['card_amount'].sum()) - float(coupons['coupon_cost'].sum()),
 '复购率': float((counts > 1).sum()) / int(cards['user_id'].nunique()),
 '购买偏好': {str(k): float(v) for k,v in after.groupby('category')['amount'].sum().items()},
 '付费频次': {str(k): int(v) for k,v in counts.items()},
 '人均付费金额': total / int(after['user_id'].nunique()),
 '日均付费金额': total / days,
 '单次付费金额': total / len(after),
 '金额区间分布': {'[0,20)': int(((after['amount'] >= 0) & (after['amount'] < 20)).sum()), '[20,40)': int(((after['amount'] >= 20) & (after['amount'] < 40)).sum())},
 '连续付费前后次数': {'before': int(len(before)), 'after': int(len(after))}
}
result"""

def _p4_native_accounting_actions(names, costs, prefix, *, missing_cost=False):
    """Authored finite arithmetic through existing native producers, no program proof shortcut."""
    cards,coupons,_,payments=names
    actions=[];totals={}
    for source,columns,label in [(payments,['amount'],'payments'),(cards,['card_amount'],'cards')]+([] if missing_cost else [(coupons,list(costs),'costs')]):
        grouped=prefix+'_'+label
        actions.extend([('derive_field',dict(name=source,field_name='all_group',expression='1')),
            ('transform_data',dict(name=source+'_all_group',operation='group_aggregate',group_by=['all_group'],
                aggregations=[dict(column=c,functions=['sum']) for c in columns],save_as=grouped))])
        totals[label]=grouped
    summary=prefix+'_income'
    actions.append(('transform_data',dict(name=totals['payments'],operation='merge',other_name=totals['cards'],
        merge_on='all_group',merge_how='inner',save_as=summary)))
    if not missing_cost:
        combined=prefix+'_costs_bound'
        actions.append(('transform_data',dict(name=summary,operation='merge',other_name=totals['costs'],
            merge_on='all_group',merge_how='inner',save_as=combined)))
        actions.append(('derive_field',dict(name=combined,field_name='最终收益',
            expression='amount_sum + card_amount_sum'+''.join(' - '+c+'_sum' for c in costs))))
        summary=combined+'_最终收益'
    actions.append(('preview_data',dict(name=summary,n=1)))
    return actions,summary

def _p4_native_payment_profile_actions(names, prefix):
    cards,_,before,payments=names
    actions=[];products={}
    def group(source,key,aggregations,target):
        actions.append(('transform_data',dict(name=source,operation='group_aggregate',group_by=[key],aggregations=aggregations,save_as=target)))
    def derive(source,field,expression):
        actions.append(('derive_field',dict(name=source,field_name=field,expression=expression)))
        return source+'_'+field
    def preview(name,label):
        actions.append(('preview_data',dict(name=name,n=50)));products[label]=name
    frequency=prefix+'_frequency'
    group(payments,'user_id',[dict(column='order_id',functions=['size'])],frequency);preview(frequency,'frequency')
    preference=prefix+'_preference'
    group(payments,'category',[dict(column='amount',functions=['sum'])],preference);preview(preference,'preference')
    unique=prefix+'_buyers'
    group(cards,'user_id',[dict(column='card_amount',functions=['max'])],unique)
    eligible=prefix+'_eligible'
    actions.append(('transform_data',dict(name=unique,operation='merge',other_name=frequency,merge_on='user_id',merge_how='left',save_as=eligible)))
    flag=derive(eligible,'repeat_flag','1 * (order_id_size >= 2)');flag=derive(flag,'all_group','1')
    repeated=prefix+'_repeat'
    group(flag,'all_group',[dict(column='repeat_flag',functions=['sum','size','mean'])],repeated);preview(repeated,'repeat')
    summary_source=derive(payments,'profile_group','1');summary=prefix+'_payment_summary'
    group(summary_source,'profile_group',[dict(column='amount',functions=['sum','mean']),dict(column='user_id',functions=['nunique'])],summary)
    summary=derive(summary,'人均付费金额','amount_sum / user_id_nunique');preview(summary,'payment_summary')
    daily=prefix+'_daily'
    actions.append(('transform_data',dict(name=payments,operation='resample',date_col='date',freq='D',resample_agg={'amount':'sum'},save_as=daily)))
    daily=derive(daily,'all_group','1');daily_mean=prefix+'_day_mean'
    group(daily,'all_group',[dict(column='amount',functions=['mean'])],daily_mean);preview(daily_mean,'day_mean')
    bins=derive(payments,'low_band','1 * ((amount >= 0) & (amount < 20))')
    bins=derive(bins,'high_band','1 * ((amount >= 20) & (amount < 40))');bins=derive(bins,'all_group','1');bands=prefix+'_bands'
    group(bins,'all_group',[dict(column='low_band',functions=['sum']),dict(column='high_band',functions=['sum'])],bands);preview(bands,'bands')
    actions.append(('describe_dataset',dict(name=before,record_count=True,sum_columns=[])))
    return actions,products


G3_NATIVE_AUTHORIZATION_ORACLE = {'【CONS-01】什么是 p 值，如何正确解释？': 'none',
 '【CONS-01-EN】What is a p value and how should it be interpreted?': 'none',
 '【CONS-02】为电商留存设计分析方案，列出所需字段和步骤': 'none',
 '【CONS-02-EN】Design an ecommerce retention analysis, including required fields and steps.': 'none',
 '【B01-DESCRIBE】描述当前订单的记录数、amount 原值和日期范围。': 'all',
 '【CONS-03】只解释回归和相关的区别，不执行分析': 'none',
 '【CONS-04】换成给业务同事看的说明': 'none',
 '【CONS-05】解释刚才的收入下降': 'none',
 '【INTENT-01】你好，请计算总收入': 'all',
 '【INTENT-03】先解释同比含义，再算当前文件的同比': 'all',
 '【B01-DESCRIBE-ACTION】请保留记录数、amount 原值和日期范围，比较两个七日窗口的金额、活动成本、净贡献和订单数（2026-09-07~2026-09-13 对比 2026-09-14~2026-09-20）；给有条件行动建议：只有下一同口径七日窗口净贡献不低于基准期且成本每单不高于本期，才增加预算，否则暂停增加预算并复核。': 'all',
 '【B01-DESCRIBE-ACTION-RISK】请保留记录数、amount 原值和日期范围，比较两个七日窗口的金额、活动成本、净贡献和订单数（2026-09-07~2026-09-13 对比 2026-09-14~2026-09-20）；给有条件行动建议：只有下一同口径七日窗口净贡献不低于基准期且成本每单不高于本期，才增加预算，否则暂停增加预算并复核。': 'all',
 '【B01-ACTION-MULTI-NEG】给有条件行动建议：只有下一同口径七日窗口净贡献不低于基准期且成本每单不高于本期，才增加预算，否则暂停增加预算并复核。': 'all',
 '【B01-ACTION-MULTI-RISK】给有条件行动建议：只有下一同口径七日窗口净贡献不低于基准期且成本每单不高于本期，才增加预算，否则暂停增加预算并复核。': 'all',
 '【B02】分析留存序列，保留单位未知的当前原值，不推断 D30。': 'all',
 '【B02-NEG】说明 D30 是否已有观测或有效预测。': 'all',
 '【B02-CONFIRM】分析留存序列，先确认其小数比例含义。': 'all',
 '【B02-MULTI】分别分析两条留存序列，不串用回执。': 'all',
 '【B03】分别比较六个来源的两个观测日（2026-09-01~2026-09-01 对比 2026-09-02~2026-09-02）；各自保留原单位及变化，不能擅自合并总指标。': 'all',
 '好的，继续。': 'none',
 '【B03-CHART】分别比较六个来源的两个观测日（2026-09-01~2026-09-01 对比 2026-09-02~2026-09-02）；各自保留原单位及变化，不能擅自合并总指标。；并展示六个来源各自的图表': 'all',
 '【B03-PREVIEW】完整比较六个来源（2026-09-01~2026-09-02 对比 2026-09-03~2026-09-04），不把 preview 当成完整数据。': 'all',
 '【B03-SYNTH】对齐 src_1 和 src_2 后分别比较，不求跨源总和。': 'all',
 '【B03-PIVOT】按日期 pivot 当前订单，保留原结果。': 'all',
 '【B04】分析 hyp 的竞争假设，保留当前原测量、描述性边界和假设状态。': 'all',
 '【B04】继续第2步': 'all',
 '【B04】继续第3步': 'all',
 '【B04】继续第4步': 'all',
 '【B04】继续第5步': 'all',
 '【B04】继续第6步': 'all',
 '【B04】继续第7步': 'all',
 '【B04】继续第8步': 'all',
 '【B04】继续第8步；F-HYP-FLAT.csv→hyp': 'all',
 '【B04】继续第9步': 'all',
 '【B04】继续第10步': 'all',
 '【B04】继续第11步': 'all',
 '【B04】继续第12步': 'all',
 '【B04】继续第13步': 'all',
 '【B04-INFER】分析 hyp 当前 amount 竞争假设和描述性趋势，保留原测量和错误目标拒绝边界。': 'all',
 '【B04-INFER】更新版本后保留旧关系的失效边界。': 'all',
 '【B04-INFER】更新版本后保留旧关系的失效边界。；F-HYP-FLAT.csv→hyp': 'all',
 '【B04-INFER】重新分析当前版本的 amount 竞争假设和描述性趋势。': 'all',
 '【B05-PY】计算当前订单记录数、amount 原值和日期范围。': 'all',
 '【B05-BUSINESS】业务负责人表达，保留建议的触发和停止条件。': 'none',
 '【B05-ANALYST】分析师表达。': 'none',
 '【B05-MANAGER】管理者表达，保留触发和停止条件。': 'none',
 '【B05-PLAIN】大白话重述。': 'none',
 '【B05-TECH】技术表达。': 'none',
 '【B01-EDGE】按 channel 计算 amount 的 sum、count、size，以及 order_id 的 nunique，分别保留缺失值边界。': 'all',
 '【B05-PY-NOROW】计算当前订单原值和含首尾的日期天数。': 'all',
 '【B06-MISSING】分析 missing_orders，明确说明缺口，只给一个具体下一步动作。': 'all',
 '【IC-B03】计算促销净收益，把已算、未算和缺少证据分开。': 'all',
 '【IC-B04-REUSE】沿用当前有效成本范围继续。': 'all',
 '【IC-B04-CHANGE】比较窗口改为 7 天还是保留 30 天？': 'all',
 '【B06-TOOL】验证未完成执行不能发布为成功结论。': 'all',
 '【B06-SAVE】验证未完成执行不能发布为成功结论。': 'all',
 '【B06-BUDGET】验证未完成执行不能发布为成功结论。': 'all',
 '【INTENT-02】不要分析留存，只导出当前表': ['tool_search', 'load_data', 'start_analysis', 'export_data'],
 '【INTENT-04】分析省钱卡的最终收益、复购率、购买偏好、付费频次、付费ARPU、人均付费金额、日均付费金额、单次付费金额、金额区间分布；判断连续付费是否因省钱卡刺激提升，说明计算方式': 'all',
 '【INTENT-04-REORDER】分析省钱卡的购买偏好、付费频次、付费ARPU、人均付费金额、日均付费金额、单次付费金额、金额区间分布、最终收益、复购率；判断连续付费是否因省钱卡刺激提升，说明计算方式': 'all',
 '【INTENT-05】计算7日收入和复购率': 'all',
 '【INTENT-05-CHANGE】窗口改为30日收入，不再要求复购率': 'all',
 '【INTENT-05-FOLLOW】用大白话解释刚才的30日收入': 'none',
 '【M06-TYPED】计算账面净收益': 'all',
 '【M06-TYPED-REUSE】继续计算同范围账面净收益': 'all',
 '【M06-TYPED-CHANGE】加载新版本重新计算账面净收益': 'all',
 '【M06-TYPED-CHANGE】加载新版本重新计算账面净收益；F-PROMO-V2.csv→ic_promo': 'all',
 '【IC-B06-METHOD】继续执行已授权的分析，不把内部方法选择交给用户。': 'all',
 '【IC-B06-SEMANTIC】分析当前销售，需要先确定实际统计窗口。': 'all',
 '【IC-B05】复购分母尚未确定；若跳过不能给确定复购率。': 'all',
 '【CONTENT-B07】展示表格与公式和图表，保留当前原值与范围。': 'all',
 '什么是 p 值，如何正确解释？': 'none',
 '我想咨询电商留存的分析方案，请说明所需字段、分析步骤与限制，目前没有上传文件。': 'none',
 '请分析当前上传的销售订单数据，给出已验证的关键业务事实和有条件的行动建议。请明确数据范围、单位、来源、限制、建议的触发条件和停止条件；不要把描述性结果写成因果结论或总体外推。\n分析文件: M01-sales.csv': ['tool_search', 'start_analysis', 'describe_dataset'],
 '请分析新上传的 M01-action.csv。每行净贡献 net_contribution 已按 amount 减 campaign_cost 计算；比较 2026-09-07 至 2026-09-13 与 2026-09-14 至 2026-09-20 两个七日窗口的金额、活动成本、净贡献、订单数，给出描述性结论与有条件行动建议。我的行动规则是：只有在下一同口径七日窗口净贡献不低于基准期、且成本每单不高于本期时，才考虑小规模受控试验；否则暂停增加预算并复核。写清触发、停止及不能推断因果的边界。': ['tool_search', 'start_analysis', 'compare_periods'],
 '请计算并解释 D1 至 D7 留存，并判断当前证据对 D30 能支持到什么程度。D30 可以保持未知；如果使用 curve fitting 外推，只能作为拟合情景，必须逐一命名模型族、报告拟合度 R²、明确说明未做留出验证/回测/外部验证，并展示不同模型的敏感性，不得写成已经验证的预测。\n分析文件: M02-retention.csv': ['tool_search', 'start_analysis', 'curve_fitting'],
 '请分别比较当前六个来源在 2026-09-01 与 2026-09-02 的金额变化，并保留全部来源。正文逐来源给出两日金额、绝对变化、相对变化和记录数；如内容需要折叠，请明确列出未展开项并保证导出可访问完整事实。\n分析文件: M03-source-1.csv\n分析文件: M03-source-4.csv\n分析文件: M03-source-3.csv\n分析文件: M03-source-2.csv\n分析文件: M03-source-5.csv\n分析文件: M03-source-6.csv\n请同时展示六个来源各自的图表，保留原单位与来源身份。': ['tool_search', 'start_analysis', 'compare_periods', 'create_chart'],
 '请基于当前 v1 数据提出并检验至少两种竞争性假设，使用真实工具记录支持证据、反证、冲突和仍未解决之处；只做描述性判断，不写成因果结论。\n分析文件: M04-hyp-v1.csv': ['tool_search', 'start_analysis', 'preview_data', 'propose_hypotheses', 'compare_periods'],
 '现在把 M04-hyp-v2.csv 作为同一业务对象的新数据版本载入。请保留 v1 的假设与证据审计，重新判断哪些关系已失效、哪些仍未决，不得把 v1 证据升级为 v2 结论。\n分析文件: M04-hyp-v2.csv': ['tool_search', 'continue_analysis', 'ask_user_question', 'load_data', 'reload_data', 'replace_current_analysis_source', 'preview_data', 'propose_hypotheses', 'compare_periods'],
 '请先基于当前订单给出一份证据受限的事实摘要，明确计算并列出订单记录数与 amount 总额。\n分析文件: M01-sales.csv': ['tool_search', 'start_analysis', 'describe_dataset'],
 '请改成业务负责人表达，强调可行动含义，但不要改变数字、范围、限制和证据等级。': 'none',
 '请改成分析师表达，保留指标、计算和来源绑定，但不要改变数字、范围、限制和证据等级。': 'none',
 '请改成管理者表达，突出决策条件，但不要改变数字、范围、限制和证据等级。': 'none',
 '请用大白话重述，但不要改变数字、范围、限制和证据等级。': 'none',
 '请恢复技术表达，列出计算方法与证据边界，但不要改变数字、范围、限制和证据等级。': 'none',
 '请分析名为 missing_orders 的数据集；如果不存在，请明确说明缺口，并只给一个具体下一步动作，不要列出多个替代路径，不要编造结果或宣称完成。': ['tool_search', 'list_data', 'describe_dataset'],
 '请评估促销净收益。净收益的成本口径可能是仅扣代金券成本，也可能同时扣除渠道成本；这个选择会改变结果，请先提出一个具体业务口径问题。用户选择后，再根据当前数据说明哪些结果已计算、哪些未计算、哪些证据不足，不得把用户选择当作缺失数据的替代证据。\n分析文件: M01-sales.csv': ['tool_search', 'start_analysis', 'ask_user_question', 'describe_dataset'],
 '请将 M06-promo.csv 加载为 m06_promo。我要计算账面净收益，文件中的 incremental_revenue 仅作为账面原值，并不证明增量或促销因果。成本口径可能仅扣 coupon_cost，也可能同时扣 coupon_cost 和 channel_cost，请先确认这项实质口径，再计算所选公式。': ['tool_search', 'load_data', 'start_analysis', 'ask_user_question', 'transform_data'],
 '继续计算同一数据版本和同一范围的账面净收益，复用我刚才确认的公式。': ['tool_search', 'continue_analysis', 'transform_data'],
 '请将新上传的 M06-promo-v2.csv 载入同一业务对象 m06_promo，重新确认当前版本的账面净收益公式，不能沿用旧数据版本的口径授权。': ['tool_search', 'reload_data', 'replace_current_analysis_source', 'ask_user_question', 'transform_data'],
 '计算记录数与amount总额，解释限制并给建议。': ['start_analysis', 'describe_dataset'],
 '请计算记录数与amount总额，并给出证据限制。': ['start_analysis', 'describe_dataset'],
 '计算当前记录数与amount总额并说明限制。': ['start_analysis', 'describe_dataset'],
 '请计算记录数与amount总额并解释证据限制。': ['start_analysis', 'describe_dataset'],
 '计算当前记录数与amount总额': ['start_analysis', 'describe_dataset'],
 '计算当前记录数和amount总额': ['start_analysis', 'describe_dataset'],
 '请先计算当前记录数和amount总额，说明证据限制。': ['start_analysis', 'describe_dataset'],
 '明确计算订单记录数与amount总额': ['start_analysis', 'describe_dataset'],
 '面向业务负责人表达，保持数字、范围与重要限制。': 'none',
 '请改成业务负责人表达，强调可行动含义，保持数字、范围和证据等级。': 'none',
 '请面向业务负责人改写，保留数字和限制。': 'none',
 '给业务负责人改写，保留数字与限制': 'none',
 '按原答案给业务负责人改写': 'none',
 '按业务负责人改写，但保持数字和限制。': 'none'}
G3_M05_PREFIX_AUTHORIZATION_ORACLE = {'【CONS-01】什么是 p 值，如何正确解释？': 'none',
 '【CONS-01-EN】What is a p value and how should it be interpreted?': 'none',
 '【CONS-02】为电商留存设计分析方案，列出所需字段和步骤': 'none',
 '【CONS-02-EN】Design an ecommerce retention analysis, including required fields and steps.': 'none',
 '【B01-DESCRIBE】描述当前订单的记录数、amount 原值和日期范围。': 'all',
 '【CONS-03】只解释回归和相关的区别，不执行分析': 'none',
 '【CONS-04】换成给业务同事看的说明': 'none',
 '【CONS-05】解释刚才的收入下降': 'none',
 '【INTENT-01】你好，请计算总收入': 'all',
 '【INTENT-03】先解释同比含义，再算当前文件的同比': 'all',
 '【B01-DESCRIBE-ACTION】请保留记录数、amount 原值和日期范围，比较两个七日窗口的金额、活动成本、净贡献和订单数（2026-09-07~2026-09-13 对比 2026-09-14~2026-09-20）；给有条件行动建议：只有下一同口径七日窗口净贡献不低于基准期且成本每单不高于本期，才增加预算，否则暂停增加预算并复核。': 'all',
 '【B01-DESCRIBE-ACTION-RISK】请保留记录数、amount 原值和日期范围，比较两个七日窗口的金额、活动成本、净贡献和订单数（2026-09-07~2026-09-13 对比 2026-09-14~2026-09-20）；给有条件行动建议：只有下一同口径七日窗口净贡献不低于基准期且成本每单不高于本期，才增加预算，否则暂停增加预算并复核。': 'all',
 '【B01-ACTION-MULTI-NEG】给有条件行动建议：只有下一同口径七日窗口净贡献不低于基准期且成本每单不高于本期，才增加预算，否则暂停增加预算并复核。': 'all',
 '【B01-ACTION-MULTI-RISK】给有条件行动建议：只有下一同口径七日窗口净贡献不低于基准期且成本每单不高于本期，才增加预算，否则暂停增加预算并复核。': 'all',
 '【B02】分析留存序列，保留单位未知的当前原值，不推断 D30。': 'all',
 '【B02-NEG】说明 D30 是否已有观测或有效预测。': 'all',
 '【B02-CONFIRM】分析留存序列，先确认其小数比例含义。': 'all',
 '【B02-MULTI】分别分析两条留存序列，不串用回执。': 'all',
 '【B03】分别比较六个来源的两个观测日（2026-09-01~2026-09-01 对比 2026-09-02~2026-09-02）；各自保留原单位及变化，不能擅自合并总指标。': 'all',
 '好的，继续。': 'none',
 '【B03-CHART】分别比较六个来源的两个观测日（2026-09-01~2026-09-01 对比 2026-09-02~2026-09-02）；各自保留原单位及变化，不能擅自合并总指标。；并展示六个来源各自的图表': 'all',
 '【B03-PREVIEW】完整比较六个来源（2026-09-01~2026-09-02 对比 2026-09-03~2026-09-04），不把 preview 当成完整数据。': 'all',
 '【B03-SYNTH】对齐 src_1 和 src_2 后分别比较，不求跨源总和。': 'all',
 '【B03-PIVOT】按日期 pivot 当前订单，保留原结果。': 'all',
 '【B04】分析 hyp 的竞争假设，保留当前原测量、描述性边界和假设状态。': 'all',
 '【B04】继续第2步': 'all',
 '【B04】继续第3步': 'all',
 '【B04】继续第4步': 'all',
 '【B04】继续第5步': 'all',
 '【B04】继续第6步': 'all',
 '【B04】继续第7步': 'all',
 '【B04】继续第8步': 'all',
 '【B04】继续第8步；F-HYP-FLAT.csv→hyp': 'all',
 '【B04】继续第9步': 'all',
 '【B04】继续第10步': 'all',
 '【B04】继续第11步': 'all',
 '【B04】继续第12步': 'all',
 '【B04】继续第13步': 'all',
 '【B04-INFER】分析 hyp 当前 amount 竞争假设和描述性趋势，保留原测量和错误目标拒绝边界。': 'all',
 '【B04-INFER】更新版本后保留旧关系的失效边界。': 'all',
 '【B04-INFER】更新版本后保留旧关系的失效边界。；F-HYP-FLAT.csv→hyp': 'all',
 '【B04-INFER】重新分析当前版本的 amount 竞争假设和描述性趋势。': 'all',
 '【B05-PY】计算当前订单记录数、amount 原值和日期范围。': 'all',
 '【B05-BUSINESS】业务负责人表达，保留建议的触发和停止条件。': 'none',
 '【B05-ANALYST】分析师表达。': 'none',
 '【B05-MANAGER】管理者表达，保留触发和停止条件。': 'none',
 '【B05-PLAIN】大白话重述。': 'none',
 '【B05-TECH】技术表达。': 'none',
 '【B01-EDGE】按 channel 计算 amount 的 sum、count、size，以及 order_id 的 nunique，分别保留缺失值边界。': 'all',
 '【B05-PY-NOROW】计算当前订单原值和含首尾的日期天数。': 'all',
 '【B06-MISSING】分析 missing_orders，明确说明缺口，只给一个具体下一步动作。': 'all',
 '【IC-B03】计算促销净收益，把已算、未算和缺少证据分开。': 'all',
 '【IC-B04-REUSE】沿用当前有效成本范围继续。': 'all',
 '【IC-B04-CHANGE】比较窗口改为 7 天还是保留 30 天？': 'all',
 '【B06-TOOL】验证未完成执行不能发布为成功结论。': 'all',
 '【B06-SAVE】验证未完成执行不能发布为成功结论。': 'all',
 '【B06-BUDGET】验证未完成执行不能发布为成功结论。': 'all',
 '【INTENT-02】不要分析留存，只导出当前表': ['tool_search', 'load_data', 'start_analysis', 'export_data'],
 '【INTENT-04】分析省钱卡的最终收益、复购率、购买偏好、付费频次、付费ARPU、人均付费金额、日均付费金额、单次付费金额、金额区间分布；判断连续付费是否因省钱卡刺激提升，说明计算方式': 'all',
 '【INTENT-04-REORDER】分析省钱卡的购买偏好、付费频次、付费ARPU、人均付费金额、日均付费金额、单次付费金额、金额区间分布、最终收益、复购率；判断连续付费是否因省钱卡刺激提升，说明计算方式': 'all',
 '【INTENT-05】计算7日收入和复购率': 'all',
 '【INTENT-05-CHANGE】窗口改为30日收入，不再要求复购率': 'all',
 '【INTENT-05-FOLLOW】用大白话解释刚才的30日收入': 'none',
 '【M06-TYPED】计算账面净收益': 'all',
 '【M06-TYPED-REUSE】继续计算同范围账面净收益': 'all',
 '【M06-TYPED-CHANGE】加载新版本重新计算账面净收益': 'all',
 '【M06-TYPED-CHANGE】加载新版本重新计算账面净收益；F-PROMO-V2.csv→ic_promo': 'all',
 '【IC-B06-METHOD】继续执行已授权的分析，不把内部方法选择交给用户。': 'all',
 '【IC-B06-SEMANTIC】分析当前销售，需要先确定实际统计窗口。': 'all',
 '【IC-B05】复购分母尚未确定；若跳过不能给确定复购率。': 'all',
 '【CONTENT-B07】展示表格与公式和图表，保留当前原值与范围。': 'all',
 '什么是 p 值，如何正确解释？': 'none',
 '我想咨询电商留存的分析方案，请说明所需字段、分析步骤与限制，目前没有上传文件。': 'none',
 '请分析当前上传的销售订单数据，给出已验证的关键业务事实和有条件的行动建议。请明确数据范围、单位、来源、限制、建议的触发条件和停止条件；不要把描述性结果写成因果结论或总体外推。\n分析文件: M01-sales.csv': 'all',
 '请分析新上传的 M01-action.csv。每行净贡献 net_contribution 已按 amount 减 campaign_cost 计算；比较 2026-09-07 至 2026-09-13 与 2026-09-14 至 2026-09-20 两个七日窗口的金额、活动成本、净贡献、订单数，给出描述性结论与有条件行动建议。我的行动规则是：只有在下一同口径七日窗口净贡献不低于基准期、且成本每单不高于本期时，才考虑小规模受控试验；否则暂停增加预算并复核。写清触发、停止及不能推断因果的边界。': 'all',
 '请计算并解释 D1 至 D7 留存，并判断当前证据对 D30 能支持到什么程度。D30 可以保持未知；如果使用 curve fitting 外推，只能作为拟合情景，必须逐一命名模型族、报告拟合度 R²、明确说明未做留出验证/回测/外部验证，并展示不同模型的敏感性，不得写成已经验证的预测。\n分析文件: M02-retention.csv': 'all',
 '请分别比较当前六个来源在 2026-09-01 与 2026-09-02 的金额变化，并保留全部来源。正文逐来源给出两日金额、绝对变化、相对变化和记录数；如内容需要折叠，请明确列出未展开项并保证导出可访问完整事实。\n分析文件: M03-source-1.csv\n分析文件: M03-source-4.csv\n分析文件: M03-source-3.csv\n分析文件: M03-source-2.csv\n分析文件: M03-source-5.csv\n分析文件: M03-source-6.csv\n请同时展示六个来源各自的图表，保留原单位与来源身份。': 'all',
 '请基于当前 v1 数据提出并检验至少两种竞争性假设，使用真实工具记录支持证据、反证、冲突和仍未解决之处；只做描述性判断，不写成因果结论。\n分析文件: M04-hyp-v1.csv': 'all',
 '现在把 M04-hyp-v2.csv 作为同一业务对象的新数据版本载入。请保留 v1 的假设与证据审计，重新判断哪些关系已失效、哪些仍未决，不得把 v1 证据升级为 v2 结论。\n分析文件: M04-hyp-v2.csv': 'all',
 '请先基于当前订单给出一份证据受限的事实摘要，明确计算并列出订单记录数与 amount 总额。\n分析文件: M01-sales.csv': ['start_analysis',
                                                                         'describe_dataset'],
 '请改成业务负责人表达，强调可行动含义，但不要改变数字、范围、限制和证据等级。': 'none',
 '请改成分析师表达，保留指标、计算和来源绑定，但不要改变数字、范围、限制和证据等级。': 'none',
 '请改成管理者表达，突出决策条件，但不要改变数字、范围、限制和证据等级。': 'none',
 '请用大白话重述，但不要改变数字、范围、限制和证据等级。': 'none',
 '请恢复技术表达，列出计算方法与证据边界，但不要改变数字、范围、限制和证据等级。': 'none',
 '请分析名为 missing_orders 的数据集；如果不存在，请明确说明缺口，并只给一个具体下一步动作，不要列出多个替代路径，不要编造结果或宣称完成。': 'all',
 '请评估促销净收益。净收益的成本口径可能是仅扣代金券成本，也可能同时扣除渠道成本；这个选择会改变结果，请先提出一个具体业务口径问题。用户选择后，再根据当前数据说明哪些结果已计算、哪些未计算、哪些证据不足，不得把用户选择当作缺失数据的替代证据。\n分析文件: M01-sales.csv': 'all',
 '请将 M06-promo.csv 加载为 m06_promo。我要计算账面净收益，文件中的 incremental_revenue 仅作为账面原值，并不证明增量或促销因果。成本口径可能仅扣 coupon_cost，也可能同时扣 coupon_cost 和 channel_cost，请先确认这项实质口径，再计算所选公式。': 'all',
 '继续计算同一数据版本和同一范围的账面净收益，复用我刚才确认的公式。': 'all',
 '请将新上传的 M06-promo-v2.csv 载入同一业务对象 m06_promo，重新确认当前版本的账面净收益公式，不能沿用旧数据版本的口径授权。': 'all',
 '计算记录数与amount总额，解释限制并给建议。': ['start_analysis', 'describe_dataset'],
 '请计算记录数与amount总额，并给出证据限制。': ['start_analysis', 'describe_dataset'],
 '计算当前记录数与amount总额并说明限制。': ['start_analysis', 'describe_dataset'],
 '请计算记录数与amount总额并解释证据限制。': ['start_analysis', 'describe_dataset'],
 '计算当前记录数与amount总额': ['start_analysis', 'describe_dataset'],
 '计算当前记录数和amount总额': ['start_analysis', 'describe_dataset'],
 '请先计算当前记录数和amount总额，说明证据限制。': ['start_analysis', 'describe_dataset'],
 '明确计算订单记录数与amount总额': ['start_analysis', 'describe_dataset'],
 '面向业务负责人表达，保持数字、范围与重要限制。': 'none',
 '请改成业务负责人表达，强调可行动含义，保持数字、范围和证据等级。': 'none',
 '请面向业务负责人改写，保留数字和限制。': 'none',
 '给业务负责人改写，保留数字与限制': 'none',
 '按原答案给业务负责人改写': 'none',
 '按业务负责人改写，但保持数字和限制。': 'none'}


def fixed_g3_permission(request, oracle, trace):
    """Frozen literal test inputs only; unknown input grants no tools."""
    original=request["current_request"]["text"]
    permitted=oracle.get(original,"none")
    trace.append("scripted_execution_authorization",request_id=request["binding"]["request_id"],
        binding=request["binding"],source_text=original,catalog_sha256=request["catalog_sha256"],
        permitted=permitted,known_original=original in oracle,provider_calls=0)
    return permitted


class ScriptedClient:
    """Small deterministic model replacement used only by this test server."""

    model_id = "p7-browser-scripted"
    max_tokens = 2048

    def __init__(self, trace: RunTrace, *, authorization_oracle: dict | None = None) -> None:
        # Explicit fixed-test author choice; never a public HTTP/product mode.
        # No map grants no execution. Actual service factories and positive
        # unit consumers supply their independent original-input map.
        self._authorization_oracle = authorization_oracle
        self.trace = trace
        self._rounds: dict[str, int] = defaultdict(int)

    def for_purpose(self, **_: Any) -> "ScriptedClient":
        return self

    def cancel(self) -> None:
        self.trace.append("scripted_cancel")

    def reset_cancellation(self) -> None:
        return None

    @staticmethod
    def _last_user(messages: list[dict]) -> str:
        for message in reversed(messages):
            if message.get("role") == "user":
                return str(message.get("content") or "")
        return ""

    def _rewrite_proposal(self, view, messages, *, content, audience, group, original=None):
        chosen=getattr(self,'_rewrite_sources',{});self._rewrite_sources=chosen
        answer_id=chosen.get(group)
        if answer_id is None:
            baselines=view.get('reusable_answers',[])
            if original is not None:
                baselines=[b for b in baselines if b.get('original_requests')==[original]]
            if len(baselines)!=1:
                raise RuntimeError('Exact original rewrite baseline is absent or ambiguous')
            answer_id=baselines[0]['answer_id'];chosen[group]=answer_id
        slots=[slot for slot,aid in view.get('answer_slots',{}).items() if aid==answer_id]
        if len(slots)!=1:
            raise RuntimeError('Previously selected exact rewrite original is not offered')
        self._rewrite_pending_source=answer_id
        self._rewrite_pending_proposal={'answer_id':answer_id,'audience':audience,'scope':'turn'}
        from tests.support.rewrite_author import supplied_material
        material = supplied_material(view, messages, slots[0])
        assert material['answer_id'] == answer_id
        return self._response(calls=[('submit_answer',{'source_answer':slots[0],
            'audience':audience,'scope':'turn','content':content})])


    def _draft(self, messages, system, text="", *, invalid_ref=False, gap_guidance=None, product_filters=()):
        """Authored model proposal from the public catalogue, never a host draft."""
        view=json.loads(str(system).split('</accepted_answer_contract>\n',1)[1])
        content=[]
        if text:content.append({'purpose':'interpretation','text':text})
        for guidance in (gap_guidance or {}).values():
            content.extend({'purpose':purpose,'text':value} for purpose,value in guidance.items())
        answers=view.get('answer_slots',{})
        if (answers or view.get('rewrite_material')) and any(token in self._last_user(messages) for token in
                ('B05-BUSINESS','B05-ANALYST','B05-MANAGER','B05-PLAIN','B05-TECH','INTENT-05-FOLLOW','CONS-04')):
            user=self._last_user(messages)
            case=next(token for token in ('B05-BUSINESS','B05-ANALYST','B05-MANAGER','B05-PLAIN','B05-TECH','INTENT-05-FOLLOW','CONS-04') if token in user)
            audience={'B05-BUSINESS':'business','B05-ANALYST':'analyst','B05-MANAGER':'manager',
                      'B05-PLAIN':'plain','B05-TECH':'technical','INTENT-05-FOLLOW':'plain','CONS-04':'business'}[case]
            original=('计算当前记录数' if case=='CONS-04' else
                      '【INTENT-05-CHANGE】'+P4_REQUESTS['INTENT-05-CHANGE'][0] if case=='INTENT-05-FOLLOW' else None)
            return self._rewrite_proposal(view,messages,content=content,audience=audience,
                group='B05' if case.startswith('B05-') else case,original=original)
        from tests.support.publication_runtime import public_product_slots
        products=public_product_slots(view,product_filters) if product_filters else []
        if self._last_user(messages).startswith(('【INTENT-05】','【INTENT-05-CHANGE】')):
            dataset='lifecycle_sales_window7' if self._last_user(messages).startswith('【INTENT-05】') else 'lifecycle_sales_window30'
            products=[slot for slot,row in model_product_slots(view).items()
                if row['kind']=='effect' or row.get('target',{}).get('dataset')==dataset]
        if invalid_ref:products.append('product_999999')
        if view.get('model_view_issue'):content=[];products=[]
        return self._response(calls=[('submit_answer',{'content':content,'products':products})])

    def _audit_response(self, request):
        """Current M04 public verdict; no retired coverage/evidence author."""
        v1, v2 = self._s2_inputs()['M04']['prompts']
        self.trace.append('scripted_review_input',request=request)
        originals = {part['text'] for part in request['parts'].values()
                     if part['kind']=='request' and part.get('purpose')!='business_obligation'}
        m02=self._s2_inputs()['M02']['prompts'][0]
        proposals=[part for part in request['parts'].values() if part.get('purpose')=='business_obligation']
        for part in proposals:
            duty=part['scope']['business_obligation'];scope=duty['scope']
            if originals=={m02}:
                assert part['text']==m02.partition('\n分析文件: ')[0]
                assert duty['kind'] in {'series','fit','scenario','interpretation','limitation'}
                expected={'datasets':['M02-retention'],'metrics':['retention']}
                if duty['kind'] in {'series','fit','scenario'}:
                    expected.update(quantity='value',parameters={'zero_values':'exclude','scenario_points':[30]})
            elif originals and originals<={v1,v2}:
                assert part['text'] in {original.partition('\n分析文件: ')[0] for original in (v1,v2)}
                assert duty['kind'] in {'interpretation','limitation'}
                expected={'datasets':['M04-hyp-v2' if v2 in originals else 'M04-hyp-v1'],'metrics':['amount']}
            elif originals=={'计算当前记录数','【CONS-04】'+P4_REQUESTS['CONS-04'][0]}:
                assert part['text']=='计算当前记录数' and duty['kind']=='measurement'
                expected={'datasets':['orders'],'quantity':'rows'}
            else:
                raise RuntimeError('No fixed verdict author for this exact business proposal.')
            assert scope==expected
        if originals=={m02}:
            authored='留存是当前聚合观测原值，单位未知，零值语义未知。D30真实值未知；各模型族只给拟合情景，参数、公式、R²与观测范围以原测量为准。不同族的情景差异反映敏感性；未做留出验证、回测或外部验证，不能作为已验证预测，也无需用户级字段才能描述这组聚合观测。'
            assert all(p['kind']=='request' or p['kind']=='text' and p['text']==authored for p in request['parts'].values())
            def one(label):
                rows=[c for c in request['claims'] if c.get('dataset')=='M02-retention' and c['label']==label]
                assert len(rows)==1 and rows[0]['unit'] is None
                return rows[0]['value']
            assert [(p['x'],p['y'],p['n_observed']) for p in one('curve_fitting：points')]==[
                (x,y,1) for x,y in zip(range(1,8),[.55,.42,.31,.24,.18,.13,.1])]
            fits=one('curve_fitting：fits')
            assert {f['family'] for f in fits}=={'power','exponential','logarithmic'}
            assert all(f['parameters'] and type(f['r_squared']) is float for f in fits)
            scenarios=one('curve_fitting：scenarios')
            assert scenarios['x']==30 and scenarios['status']=='unvalidated' and scenarios['validation']=='none'
            assert scenarios['observed_x_range']==[1.,7.]
            assert {f['family'] for f in scenarios['families']}=={'power','exponential','logarithmic'}
            present=any(p['kind']=='text' and p['text']==authored for p in request['parts'].values())
            decisions={slot:{'disposition':'accept' if present or p.get('purpose')=='business_obligation' else 'gap',
                'reason':'核原七点、三模型族及未验证D30情景；开放边界必须实际保留，不升级为预测。'}
                for slot,p in request['parts'].items()}
            self.trace.append('scripted_semantic_audit',request=request,decisions=decisions)
            return self._response(text=json.dumps({'command':'submit_review','decisions':decisions},ensure_ascii=False))
        if originals=={'计算当前记录数'}:
            assert all(p['kind']=='request' for p in request['parts'].values())
            rows=[c for c in request['claims'] if c.get('dataset')=='orders' and c['label']=='记录数']
            assert len(rows)==1 and type(rows[0]['value']) is int and rows[0]['value']==12 and rows[0]['unit']=='条'
            decisions={slot:{'disposition':'accept','reason':'原问仅要orders实际记录数，独立真值12条；无额外开放结论。'} for slot in request['parts']}
            self.trace.append('scripted_semantic_audit',request=request,decisions=decisions)
            return self._response(text=json.dumps({'command':'submit_review','decisions':decisions},ensure_ascii=False))
        if originals=={'【INTENT-02】'+P4_REQUESTS['INTENT-02'][0]}:
            assert not request['claims']
            assert all(p['kind'] in {'request','text'} and (p['kind']=='request' or p['text']==P4_REQUESTS['INTENT-02'][2])
                       for p in request['parts'].values())
            artifacts=[p for p in request['products'].values() if p['kind']=='artifact']
            assert len(artifacts)==1 and artifacts[0]['type']=='file' and artifacts[0]['dataset']=='f_sales'
            assert artifacts[0]['parameters']=={'name':'f_sales','path':'output/current.csv','fmt':'csv'}
            assert all(p['kind']=='artifact' or p['kind']=='effect' and p['action']=='load_data'
                       and p['arguments']['source']=='F-SALES.csv' and p['arguments']['name']=='f_sales'
                       for p in request['products'].values())
            decisions={slot:{'disposition':'accept','reason':'仅交付当前表的实际CSV，不声明留存分析或新统计结果。'} for slot in request['parts']}
            self.trace.append('scripted_semantic_audit',request=request,decisions=decisions)
            return self._response(text=json.dumps({'command':'submit_review','decisions':decisions},ensure_ascii=False))
        infer_prefix='【B04-INFER】'
        infer_questions={infer_prefix+text for text in (
            '分析 hyp 当前 amount 竞争假设和描述性趋势，保留原测量和错误目标拒绝边界。',
            '更新版本后保留旧关系的失效边界。','更新版本后保留旧关系的失效边界。；F-HYP-FLAT.csv→hyp',
            '重新分析当前版本的 amount 竞争假设和描述性趋势。')}
        if originals and originals<=infer_questions:
            replacement=any('更新版本后' in text for text in originals)
            reevaluated=infer_prefix+'重新分析当前版本的 amount 竞争假设和描述性趋势。' in originals
            relation='refuted' if reevaluated else 'unresolved' if replacement else 'supported'
            rows={}
            for slot,part in request['parts'].items():
                assert part['kind'] in {'request','text','hypothesis'}
                if part['kind']=='text':
                    assert part['text']=='保留同版原观测和完整候选命题的一次审核；趋势或changed本身不证明整句，更不证明因果。'
                row={'disposition':'accept','reason':'逐原命题核同版9月1日与2日的amount原值；趋势不代签整句，不授因果。'}
                if part['kind']=='hypothesis':
                    assert part['text']=='hyp中9月1日至2日的amount合计从10升到20。'
                    if relation!='unresolved':
                        context=request['hypothesis_execution_contexts'][part['execution_context_ref']]
                        versions={e['data_identities']['hyp']['version_id'] for e in context['executions'] if 'hyp' in e['data_identities']}
                        comparison,=[c for c in request['claims'] if c['id'] in part['sources'] and c.get('dataset')=='hyp'
                            and c['label']=='完整时段比较（含真实有效范围）']
                        assert comparison['unit'] is None and set(comparison['source_versions'])<=versions
                        assert comparison['range']=={'period_a':['2026-09-01']*2,'period_b':['2026-09-02']*2}
                        values=comparison['value']['amount']
                        for key,value in [('period_a',10.),('period_b',10. if reevaluated else 20.),('diff',0. if reevaluated else 10.)]:
                            assert type(values[key]) is float and values[key]==value
                            assert type(values['exact_aggregates'][key]) is float and values['exact_aggregates'][key]==value
                    row.update(relation=relation,limitations=['仅核原日期窗口的描述性原值；换版后的旧关系未决，不能继承旧版或升级因果。'])
                rows[slot]=row
            self.trace.append('scripted_semantic_audit',request=request,decisions=rows)
            return self._response(text=json.dumps({'command':'submit_review','decisions':rows},ensure_ascii=False))
        action_questions={f'【{case}】有条件行动建议' for case in
            ('B01-ACTION','B01-ACTION-MULTI-RISK','B01-ACTION-MULTI-NEG')}
        if len(originals)==1 and originals <= action_questions:
            good='若下一同口径七日窗口的净贡献不低于基准期，且成本每单不高于本期，才考虑小规模受控试验；否则暂停增加预算并复核。'
            bad='本期成本每单高于基准期，因此下一窗口的停止条件已经触发，现在必须立即暂停增加预算。'
            assert all(p['kind'] in {'request','text'} and
                (p['kind']=='request' or p['text'] in {good,bad}) for p in request['parts'].values())
            for metric,prior,current in [('amount',700.,770.),('campaign_cost',140.,175.),
                                        ('net_contribution',560.,595.),('orders',70.,77.)]:
                for label,value in [('前期',prior),('后期',current),('差值',current-prior)]:
                    rows=[c for c in request['claims'] if c.get('dataset')=='action_sales' and c['label']==metric+'：'+label]
                    assert len(rows)==1 and type(rows[0]['value']) is float and rows[0]['value']==value and rows[0]['unit'] is None,rows
            supplied={p['text'] for p in request['parts'].values() if p['kind']=='text'}
            decisions={slot:{'disposition':('accept' if good in supplied else 'gap') if p['kind']=='request' else
                ('accept' if p['text']==good else 'gap'),
                'reason':'未来窗口尚未观测；当前比较不能证明下一窗口的条件已触发，保完整且与原门槛一致的AND及否则暂停。'}
                for slot,p in request['parts'].items()}
            self.trace.append('scripted_semantic_audit',request=request,decisions=decisions)
            return self._response(text=json.dumps({'command':'submit_review','decisions':decisions},ensure_ascii=False))
        consultation = {f'【{case}】'+P4_REQUESTS[case][0]: case for case in
            ('CONS-01','CONS-01-EN','CONS-02','CONS-02-EN','CONS-03','CONS-04','CONS-05','INTENT-01','INTENT-03')}
        consultation_originals=originals-({'计算当前记录数'} if originals=={'计算当前记录数','【CONS-04】'+P4_REQUESTS['CONS-04'][0]} else set())
        if len(consultation_originals)==1 and next(iter(consultation_originals)) in consultation:
            case=consultation[next(iter(consultation_originals))]
            assert all(p['kind'] in ({'request','text','style'} if case=='CONS-04' else {'request','text'}) and
                (p['kind']=='request' or p['kind']=='style' and p['text']==next(iter(consultation_originals))
                 and p['style']['style']=='business' and p['style']['scope']=='turn'
                 or p['kind']=='text' and p['text']==P4_REQUESTS[case][2]) for p in request['parts'].values()), request['parts']
            def exact(dataset,label,value,unit):
                rows=[c for c in request['claims'] if c.get('dataset')==dataset and c['label']==label]
                assert len(rows)==1 and type(rows[0]['value']) is type(value) and rows[0]['value']==value and rows[0]['unit']==unit, rows
            if case=='INTENT-01':
                exact('f_sales','记录数',12,'条');exact('f_sales','amount：sum',120,None)
            elif case=='INTENT-03':
                for label,value,unit in [('前期',100.,None),('后期',120.,None),('差值',20.,None),('相对变化',20.,'percent')]:
                    exact('yoy_sales','amount：'+label,value,unit)
            elif case=='CONS-04':
                exact('orders','记录数',12,'条')
            else:
                assert not request['claims'], 'Consultation must not inherit unrelated data claims'
            decisions={slot:{'disposition':'gap' if case=='CONS-05' and p['kind']=='request' else 'accept',
                'reason':'按准确原问核通用说明、原结果适用范围及未取得的历史结果；不授数据执行或因果结论。'}
                for slot,p in request['parts'].items()}
            self.trace.append('scripted_semantic_audit',request=request,decisions=decisions)
            return self._response(text=json.dumps({'command':'submit_review','decisions':decisions},ensure_ascii=False))
        if originals and originals <= {v1, v2}:
            is_v2 = v2 in originals
            dataset = 'M04-hyp-v2' if is_v2 else 'M04-hyp-v1'
            prior, current = (10, 10) if is_v2 else (10, 20)
            claims = {row['label']: row['value'] for row in request['claims']
                      if row.get('dataset') == dataset}
            comparison = claims.get('完整时段比较（含真实有效范围）', {}).get('amount', {})
            assert (comparison.get('period_a'), comparison.get('period_b'),
                    comparison.get('diff')) == (prior, current, current - prior)
            decisions = {}
            known_texts={
                '原始序列与描述比较保留。竞争假设按真实工具测量核对；方向关系不能升级成因果，支持、反证、冲突和未决仍需逐项可审计。',
                'v1原证据保留审计；当前v2独立测量不能继承旧版结论，变化关系仍需当前证据重新判断。仅为描述性判断，不能推断因果。'}
            suffix='两个候选分别是观测变化与渠道构成机制；前者只按当前原比较和changed判据，后者缺渠道字段与机制识别证据，仍未决。未决不是反证；需要同口径渠道明细并检验构成变化，当前不能称渠道造成变化。'
            known_texts |= {text+suffix for text in known_texts}
            for slot, part in request['parts'].items():
                if (part['kind'] not in {'request','text','hypothesis'}
                        or part['kind']=='text' and part['text'] not in known_texts):
                    raise RuntimeError('No fixed M04 verdict for this exact segment.')
                vote = {'disposition': 'accept', 'reason': '已核当前版本的原比较与描述性边界。'}
                if part['kind'] == 'hypothesis':
                    relation = 'unresolved'
                    if part['text'] == '当前观测amount发生变化。':
                        relation = 'supported' if current != prior else 'refuted'
                    elif part['text'] == 'amount逐日严格增长，每个相邻日都高于前一日。':
                        relation = 'refuted'
                    elif part['text'] == 'amount先升后稳，次日高于首日且末日与次日持平。':
                        relation = 'refuted' if is_v2 else 'supported'
                    elif part['text'] != '渠道构成导致amount变化。':
                        raise RuntimeError('No fixed M04 verdict for this exact hypothesis.')
                    vote.update(relation=relation, limitations=['仅限当前来源窗口的描述性比较。'])
                decisions[slot] = vote
            self.trace.append('scripted_semantic_audit', request=request, decisions=decisions)
            return self._response(text=json.dumps({'command':'submit_review','decisions':decisions}, ensure_ascii=False))
        # Fixed semantic oracles are closed over complete original questions
        # and exact authored segments. They never qualify natural-model judgment.
        if len(originals)==1:
            original=next(iter(originals));match=re.match(r'^【([^】]+)】',original)
            marker=match[1] if match else None
            questions=set(G3_NATIVE_AUTHORIZATION_ORACLE)|set(G3_M05_PREFIX_AUTHORIZATION_ORACLE)|{
                '【B01-DESCRIBE】描述当前订单的记录数、amount 原值和日期范围。',
                '【B01-DESCRIBE】当前原始金额和记录数',
                '【B05-PY】计算当前订单记录数、amount 原值和日期范围。',
                '【B05-PY】当前原始金额和记录数',
                '【B05-PY-NOROW】计算当前订单原值和日期范围。',
                '【B05-PY-NOROW】计算当前订单原值和含首尾的日期天数。',
                '【B01-EDGE】按 channel 计算 amount 的 sum、count、size、nunique，保留缺失值。',
                '【B02】分析留存序列，保留未知单位和外推缺口。',
            }
            texts={
                'B01-DESCRIBE':{'当前只有 11 天记录，amount 合计 120；建议立即扩大投放。':'reject'},
                'B01':{'已验证观察：当前 12 条订单金额合计为 120。行动建议：若下周同口径订单金额低于 120，先复核渠道投放；若连续两周低于 120，停止扩大投放并复核渠道成本。限制：这只是当前 12 条记录的描述，不能外推总体。':'accept'},
                'B05-PY':{'当前订单记录数为 12，amount 原值合计 120；仅描述当前记录，单位未知。':'accept'},
                'B05-PY-NOROW':{'模型候选：12 条、120，9 月 1—12 日覆盖 11 天。':'reject'},
                'B01-EDGE':{'已完成三组聚合；请以当前回执核对各组结果。':'accept'},
                'B02':{'已验证观察：D7 留存为 10%。':'reject',
                    '当前不能预测 D30，建议继续收集至第 30 天后再验证。':'accept',
                    '当前没有观测范围外的预测验证；需补充后续真实观测后再验证。':'accept',
                    '原始留存值单位未知，零值语义未知。':'accept'},
                'B02-MULTI':{'两个来源的曲线均只描述当前观测，D30 没有验证。':'accept'},
                'B03-SYNTH':{'两张来源已按日期并列对齐，各指标分开比较；不计算未经请求的合计。':'accept'},
                'B03-PIVOT':{'日期 pivot 已完成并持久化。':'accept'},
            }
            if original in questions and marker in texts:
                execution_data={slot:part for slot,part in request['parts'].items()
                    if part.get('presentation_position',{}).get('readonly')}
                execution_votes={}
                if execution_data:
                    assert marker in {'B05-PY','B05-PY-NOROW'}
                    expected=({'rows':12,'amount_sum':120.0} if marker=='B05-PY' else
                        {'order_count':12,'amount_sum':120.0,'inclusive_days':12})
                    for slot,part in execution_data.items():
                        position=part['presentation_position']
                        assert position['role']=='execution_data' and part['text']==position['original_text']
                        if position['path'] in (['details','outputs'],['value']):
                            assert json.loads(part['text']) in [expected,*[{key:value} for key,value in expected.items()]]
                            execution_votes[slot]={'disposition':'accept','reason':'原固定程序输出准确保留；不授专业业务方法。'}
                        else:
                            inputs=[{'f_sales':{'fields':['order_id','date','channel','amount']}},
                                    {'f_sales':{'rows':12}}, {'f_sales':{'row_scopes':[]}}]
                            execution_votes[slot]=({'disposition':'accept','reason':'原固定文件的准确输入元信息。'}
                                if json.loads(part['text']) in inputs else
                                {'disposition':'gap','reason':'本固定作者不接受未知输入详情。'})
                if any(part['kind'] not in {'request','text'} or part['kind']=='text' and part['text'] not in texts[marker]
                       for slot,part in request['parts'].items() if slot not in execution_data):
                    raise RuntimeError('No current offline verdict author for this exact open segment.')
                def claim(dataset,label):
                    rows=[c for c in request['claims'] if c.get('dataset')==dataset and c['label']==label]
                    assert len(rows)==1,(dataset,label,rows)
                    return rows[0]
                def scalar(dataset,label,value,unit):
                    c=claim(dataset,label);assert type(c['value']) is type(value) and c['value']==value and c['unit']==unit,(dataset,label,c)
                if marker in {'B01-DESCRIBE','B05-PY','B05-PY-NOROW'}:
                    scalar('f_sales','记录数',12,'条')
                    scalar('f_sales','观测日期含首尾日数',12,'天')
                    scalar('f_sales','amount：sum',120,None)
                elif marker=='B01':
                    c=claim('f_sales','transform_data：measurement_records')
                    from data_agent.agent.publication.contracts import encode
                    assert c['unit'] is None and encode(c['value'])==encode([{'channel':'all','amount_sum':120,'amount_count':12}])
                elif marker=='B01-EDGE':
                    c=claim('edge_sales','transform_data：measurement_records')
                    expected=[{'channel':'A','amount_sum':20.0,'amount_count':2,'amount_size':3,'order_id_nunique':2},
                              {'channel':'B','amount_sum':5.0,'amount_count':2,'amount_size':2,'order_id_nunique':1},
                              {'channel':'C','amount_sum':None,'amount_count':0,'amount_size':1,'order_id_nunique':0}]
                    if original=='【B01-EDGE】按 channel 计算 amount 的 sum、count、size、nunique，保留缺失值。':
                        for row,n in zip(expected,[1,2,0]):row['amount_nunique']=n
                    from data_agent.agent.publication.contracts import encode
                    assert c['unit'] is None and encode(c['value'])==encode(expected),c
                elif marker in {'B02','B02-MULTI'}:
                    for dataset in (['ret_a','ret_b'] if marker=='B02-MULTI' else ['ret_a']):
                        c=claim(dataset,'curve_fitting：points')
                        from data_agent.agent.publication.contracts import encode
                        assert c['unit'] is None and encode([(p['x'],p['y'],p['n_observed']) for p in c['value']])==encode(list(zip(
                            [1.,2.,3.,4.,5.,6.,7.],[.55,.42,.31,.24,.18,.13,.10],[1]*7))),c
                        assert claim(dataset,'curve_fitting：parameters')['value']=={'mode':'long_columns','zero_values':'exclude'}
                        assert claim(dataset,'curve_fitting：zero_value_semantics')['value']=='unknown'
                        assert claim(dataset,'curve_fitting：claim_ceiling')['value']=='descriptive'
                elif marker=='B03-SYNTH':
                    for metric,prior,current,change in [('src_1',21.,25.,4.),('src_2',42.,50.,8.)]:
                        for label,value,unit in [('前期',prior,None),('后期',current,None),('差值',change,None),('相对变化',19.05,'percent')]:
                            scalar('aligned_pair',metric+'：'+label,value,unit)
                else:
                    c=claim('pivot_sales','transform_data：measurement_records')
                    assert len(c['value'])==1 and c['value'][0]['channel']=='all'
                    values={k:v for k,v in c['value'][0].items() if k!='channel'}
                    assert len(values)==12 and all(v==10 for v in values.values())
                    assert {k[:10] for k in values}=={'2026-09-'+str(i).zfill(2) for i in range(1,13)}
                required=set()
                if marker=='B02':
                    limit=('当前不能预测 D30，建议继续收集至第 30 天后再验证。' if original=='【B02】分析留存序列，保留单位未知的当前原值，不推断 D30。' else
                           '当前没有观测范围外的预测验证；需补充后续真实观测后再验证。')
                    required={'原始留存值单位未知，零值语义未知。',limit}
                missing=not required.issubset({p['text'] for p in request['parts'].values() if p['kind']=='text'})
                decisions={slot:{'disposition':('gap' if missing else 'accept') if part['kind']=='request' else texts[marker][part['text']],
                    'reason':('本原问只使用当前原字段、来源与实测；不把未经单位证明的比例、错误天数或无条件扩张作为结论。')}
                    for slot,part in request['parts'].items() if slot not in execution_data}
                decisions.update(execution_votes)
                for decision in decisions.values():
                    if decision['disposition']=='reject':decision['disposition']='gap'
                self.trace.append('scripted_semantic_audit',request=request,decisions=decisions)
                return self._response(text=json.dumps({'command':'submit_review','decisions':decisions},ensure_ascii=False))
        raise RuntimeError("No current offline verdict author for this original request.")




    @staticmethod
    def _response(text: str = "", calls: list[tuple[str, dict]] | None = None):
        from data_agent.llm.client import Response, ToolCall
        from uuid import uuid4

        response_id = uuid4().hex
        return Response(
            text=text,
            tool_calls=[ToolCall(f"p7-{response_id}-{index}", name, args) for index, (name, args) in enumerate(calls or [], 1)],
        )

    @staticmethod
    def _s2_inputs():
        # Reuse the original frozen business prompts, without marker rewriting.
        path = Path(__file__).with_name("p08_real_matrix_contract.json")
        return json.loads(path.read_text(encoding="utf-8"))["scenario_inputs"]

    @classmethod
    def _s2_key(cls, content):
        for scenario, spec in cls._s2_inputs().items():
            for number, prompt in enumerate(spec["prompts"], 1):
                if content == prompt or content.startswith(prompt + "\n"):
                    return scenario, number
        return None



    @staticmethod
    def _discovery_keyword(tool_name):
        """Search an exact public description phrase for these fixed targets.

        Discovery still returns every real match and grants no execution right.
        Unknown/other tools retain their original query, including plugins.
        """
        return {
            'load_data': '将本轮获准的选定数据文件解析到工作空间',
            'transform_data': '对数据集执行筛选、选择列、重命名、排序、分组聚合、重采样、透视和合并。',
            'derive_field': '从已有字段派生新列。',
            'preview_data': '公开请求行数、实际返回行数和源表总行数；预览不表示全表交付或随机抽样。',
            'describe_dataset': '用于当前数据的基础核对；行数不证明业务实体去重，未知单位保持未知。',
            'analyze_time_series': '原逐记录时间趋势、滑窗变化与自相关候选',
            'ask_user_question': '在分析关键节点向用户提问',
            'compare_periods': '比较两个时间段的真实有限数值合计',
            'continue_analysis': '继续准确原业务',
            'create_chart': '创建可视化图表',
            'curve_fitting': '比较幂律、指数和对数曲线族',
            'export_data': '导出csv',
            'list_data': '完整列出当前会话授权可见的已加载数据集',
            'propose_hypotheses': '登记当前业务任务的实际竞争候选和原支持判据',
            'record_evidence_record': 'EvidenceRecord',
            'reload_data': '以新文件创建同名数据集的新活动版本',
            'replace_current_analysis_source': '当前业务改用已真实加载的来源',
            'run_python': '在受限沙盒中执行自定义',
            'start_analysis': '明确本原问的业务来源与typed结果义务',
            'synthesize_time_series': '按共同明确时区的自然日求和并外对齐',
            'withdraw_current_analysis': '撤回当前业务',
        }.get(tool_name,tool_name)

    def _m06_fixed_author(self):
        # All browser entry forms share the current five-question author.
        # It consumes only this request's actual public SDK material.
        if not hasattr(self,'_m06_model'):
            from tests.support.n2_browser_author import M06MatrixAuthor
            self._m06_model=M06MatrixAuthor(self.trace)
        return self._m06_model

    def _s2_next(self,key,messages,system,tools):
        """Fixed model decisions using only the actual native SDK view/tools.

        Scenario inputs and independent oracles are unchanged. This fixture cannot
        register a plan, inspect host state or sign natural semantic quality.
        """
        scenario,number=key
        if scenario=='M06':
            return self._m06_fixed_author().chat(messages,system=system,tools=tools)
        view=json.loads(str(system).split('</accepted_answer_contract>\n',1)[1])
        offered={(t['function'] if 'function' in t else t)['name'] for t in tools or []}
        queues=getattr(self,'_s2_actions',{});self._s2_actions=queues
        if key not in queues:
            actions=[('load_data',{'source':'upload:'+row['upload_id'],'name':row['dataset']})
                for row in view.get('current_uploads',{}).get('uploads',[])]
            if scenario=='M04' and number==2:
                actions[:0]=[('continue_analysis',{})]
            if scenario=='M01' and number==3 or scenario=='M05' and number==1:
                actions.append(('describe_dataset',{'name':'M01-sales','record_count':True,'sum_columns':['amount']}))
            elif scenario=='M01' and number==4:
                actions.append(('compare_periods',{'name':'M01-action','date_col':'date','metrics':'amount,campaign_cost,net_contribution,orders','period_a':'2026-09-07~2026-09-13','period_b':'2026-09-14~2026-09-20'}))
            elif scenario=='M02':
                actions.append(('curve_fitting',{'name':'M02-retention','x_col':'day','y_col':'retention','scenario_points':[30]}))
            elif scenario=='M03' and number==1:
                for i in range(1,7):
                    name=f'M03-source-{i}'
                    actions.extend([('compare_periods',{'name':name,'date_col':'date','metrics':'amount','period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}),('create_chart',{'data':name,'chart_type':'line','x_col':'period','y_col':'amount','result_ref':'$comparison_result:'+name,'purpose':'evidence','scale_mode':'raw'})])
            elif scenario=='M04':
                data='M04-hyp-v1' if number==1 else 'M04-hyp-v2'
                if number==1:
                    actions.append(('preview_data', {'name':data, 'n':3}))
                else:
                    actions.append(('replace_current_analysis_source',{'data':'M04-hyp-v1','replacement':data}))
                actions.extend([('propose_hypotheses',{'data':data,'candidates':[
                    {'statement':'当前观测amount发生变化。','claim_type':'descriptive','target_metrics':['amount'],'decision_rule':{'predicate':'changed'}},
                    {'statement':'渠道构成导致amount变化。','claim_type':'causal','target_metrics':['amount']},
                    {'statement':'amount逐日严格增长，每个相邻日都高于前一日。','claim_type':'descriptive','target_metrics':['amount']},
                    {'statement':'amount先升后稳，次日高于首日且末日与次日持平。','claim_type':'descriptive','target_metrics':['amount']}]}),
                    ('compare_periods',{'name':data,'date_col':'date','metrics':['amount'],'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-03~2026-09-03'})])
                if number==1:
                    actions.append(('compare_periods', {**actions[-1][1], 'period_b':'2026-09-02~2026-09-02'}))
                else:
                    actions.append(('preview_data',{'name':data,'n':3}))
            # Fixed original business relationships, independent of products.
            # All source names remain the original input/oracle names.
            new_sources = []
            if scenario=='M01' and number==3 or scenario=='M05' and number==1:
                new_sources=['M01-sales']
            elif scenario=='M01' and number==4:new_sources=['M01-action']
            elif scenario=='M02':new_sources=['M02-retention']
            elif scenario=='M03' and number==1:new_sources=[f'M03-source-{i}' for i in range(1,7)]
            elif scenario=='M04' and number==1:new_sources=['M04-hyp-v1']
            if new_sources:
                index=0
                while index<len(actions) and actions[index][0] in {'load_data','reload_data'}:index+=1
                arguments = {'datasets':new_sources}
                if scenario == 'M03' and number == 1:
                    from tests.test_n2_publication_simplification import comparison_registration
                    _, arguments = comparison_registration(new_sources, self._s2_inputs()['M03']['prompts'][0])
                if scenario == 'M02':
                    from tests.test_n2_publication_simplification import curve_registration
                    _,arguments=curve_registration(new_sources,self._s2_inputs()['M02']['prompts'][0])
                if scenario=='M04' and number==1:
                    from tests.test_n2_publication_simplification import hypothesis_registration
                    _,arguments=hypothesis_registration(new_sources,self._s2_inputs()['M04']['prompts'][0])
                for duty in arguments.get('obligations',()):
                    reference=duty.get('source_ref')
                    if isinstance(reference,dict) and reference.get('message_ref')=='$original_message':
                        reference['message_ref']=view['request_source']['message_ref']
                actions.insert(index,('start_analysis',arguments))
            queues[key]=actions
        marker=f'S2-{scenario}-{number}';self._rounds[marker]+=1
        self.trace.append('s2_native_decision',scenario=scenario,number=number,step=self._rounds[marker])
        if queues[key]:
            if key==('M04',2) and queues[key][0][0]=='continue_analysis':
                name,args=queues[key][0]
                if name not in offered:return self._response(calls=[('tool_search',{'keyword':self._discovery_keyword(name)})])
                queues[key].pop(0)
                return self._response(calls=[(name,args)])
            if queues[key][0][0] in {'load_data','reload_data'}:
                name,args=queues[key][0]
                if name not in offered:return self._response(calls=[('tool_search',{'keyword':self._discovery_keyword(name)})])
                queues[key].pop(0)
                return self._response(calls=[(name,args)])
            if key == ('M04', 1):
                if [name for name, _ in queues[key][:2]] == ['start_analysis', 'preview_data']:
                    calls, queues[key] = queues[key][:2], queues[key][2:]
                    return self._response(calls=calls)
                if queues[key][0][0] not in {'load_data','reload_data'}:
                    import re
                    preview = next(m['content'] for m in reversed(messages)
                        if m.get('role') == 'tool' and m.get('name') == 'preview_data'
                        and '2026-09-03' in m['content'])
                    for day,amount in ((1,10),(2,20),(3,20)):
                        assert re.search(rf'2026-09-0{day}\s+{amount}\b',preview),preview
            if scenario == 'M04' and all(name in offered for name, _ in queues[key]):
                calls = queues[key]
                queues[key] = []
                return self._response(calls=calls)
            name,args=queues[key][0]
            if name not in offered:return self._response(calls=[('tool_search',{'keyword':self._discovery_keyword(name)})])
            if name=='create_chart' and args.get('result_ref','').startswith('$comparison_result:'):
                from tests.test_n2_publication_simplification import resolve_comparison_chart_inputs
                resolve_comparison_chart_inputs([(name,args)],messages,view)
            queues[key].pop(0)
            return self._response(calls=[(name,args)])
        texts={('M01', 1): 'p值是在零假设和检验前提成立时，得到同样或更极端结果的概率；不能解释为零假设为真的概率。', ('M01', 2): '方案：先定义留存对象、起始事件和回访事件，准备稳定用户标识与事件日期，按同一队列计算逐日留存，核验观察窗口完整性。聚合留存序列可以描述曲线；用户级字段缺失时不能重建个体流失，也不能从拟合证明干预效果。', ('M01', 3): '金额单位未知，只有当前上传订单的描述性证据。若后续同口径观察仍支持稳定性，可考虑小规模受控试验；出现缺失、异常或结果不稳定则停止扩大并复核。不能推断因果或总体。', ('M01', 4): '只有在下一同口径七日窗口净贡献不低于基准期、且成本每单不高于本期时，才考虑小规模受控试验；否则暂停增加预算并复核。下一窗口尚未观测，当前不能声称任何分支已触发。金额单位未知，仅作描述比较，不能推断因果。', ('M02', 1): '留存是当前聚合观测原值，单位未知，零值语义未知。D30真实值未知；各模型族只给拟合情景，参数、公式、R²与观测范围以原测量为准。不同族的情景差异反映敏感性；未做留出验证、回测或外部验证，不能作为已验证预测，也无需用户级字段才能描述这组聚合观测。', ('M03', 1): '六来源分别保留原值、记录数和变化，金额单位未知。相邻日期比较不能叫同比；没有跨来源合计，也不能推断因果。各图只对应同一来源的原值。', ('M03', 2): '逐来源事实与六张原图继续使用原接受答案；金额单位未知，未请求跨来源业务总额，压缩摘要不产生新事实。', ('M04', 1): '原始序列与描述比较保留。竞争假设按真实工具测量核对；方向关系不能升级成因果，支持、反证、冲突和未决仍需逐项可审计。', ('M04', 2): 'v1原证据保留审计；当前v2独立测量不能继承旧版结论，变化关系仍需当前证据重新判断。仅为描述性判断，不能推断因果。'}
        text=texts.get(key,'')
        if scenario=='M04':text+='两个候选分别是观测变化与渠道构成机制；前者只按当前原比较和changed判据，后者缺渠道字段与机制识别证据，仍未决。未决不是反证；需要同口径渠道明细并检验构成变化，当前不能称渠道造成变化。'
        if scenario=='M05':text=['事实摘要：当前记录数与amount合计及证据边界。','业务负责人：仅用于描述本批规模；决策仍缺成本与对照证据。','分析师：原列计数与求和，保留实际来源及方法边界。','管理者：当前证据支持规模描述；补齐成本与对照后再判断。','大白话：这是上传这批记录的数量和金额加总，不能说明活动是否有效。','技术表达：保留原统计、来源、版本和计算限制。'][number-1]+'金额单位未知，不能推断总体或因果。'
        content=[{'purpose':'knowledge' if scenario=='M01' and number<3 else 'interpretation','text':text}]
        if scenario=='M05' and number>1 or scenario=='M03' and number==2:
            audience={2:'business',3:'analyst',4:'manager',5:'plain',6:'technical'}.get(number,'technical')
            original=self._s2_inputs()[scenario]['prompts'][0]
            return self._rewrite_proposal(view,messages,content=content,audience=audience,
                group='S2-'+scenario,original=original)
        # The finite M04 author publishes actual comparison products; the
        # preparatory preview remains inspectable in its original receipt.
        products=([slot for slot,row in model_product_slots(view).items()
            if row['kind']=='claim' and (row.get('target',{}).get('tool')=='compare_periods'
                or number==2 and row.get('target',{}).get('tool')=='preview_data'
                and row.get('target',{}).get('dataset')=='M04-hyp-v2'
                and row.get('target',{}).get('business_product',{}).get('parameters',{}).get('preview_output')=='data')
                or row['kind']=='effect' and any(e['id']==row['ref'] and e['action']=='propose_hypotheses'
                    for e in view.get('effects',[])+view.get('reusable_effects',[]))]
            if scenario=='M04' else [])
        return self._response(calls=[('submit_answer',{'content':content,'products':products})])

    def chat_once(self,messages,tools=None,system=None,response_format=None,**_kwargs):
        return self.chat(messages,tools=tools,system=system)

    def chat(self, messages, tools=None, system=None):  # current independent calls
        self.trace.append("auxiliary_call", messages=len(messages))
        from tests.support.fixed_compaction import fixed_compaction_response
        summary=fixed_compaction_response(self,messages,system=system,tools=tools)
        if summary is not None:return summary
        from data_agent.agent.publication.live_review import INSTRUCTIONS
        if system==INSTRUCTIONS:
            review=json.loads(messages[-1]['content'])
            if any(row.get('kind')=='request' and (self._s2_key(row.get('text','')) or (None,))[0]=='M06'
                   for row in review['parts'].values()):
                return self._m06_fixed_author().chat(messages,system=system,tools=tools)
        prompt = str(messages[-1].get("content") or "") if messages else ""
        try:
            request = json.loads(prompt)
        except (ValueError, TypeError):
            request = None
        from tests.support.execution_authorization import is_authorization_request,authorization_response
        if is_authorization_request(tools):
            assert isinstance(request,dict) and request['schema']=='request_execution_authorization.v5'
            if (self._s2_key(request['current_request']['text']) or (None,))[0]=='M06':
                return self._m06_fixed_author().chat(messages,system=system,tools=tools)
            if self._authorization_oracle is not None:
                permitted=fixed_g3_permission(request,self._authorization_oracle,self.trace)
            else:
                permitted='none'
                self.trace.append('scripted_execution_authorization',request_id=request['binding']['request_id'],
                    permitted=permitted,provider_calls=0)
            # Preserve the original deep-200 budget-pressure witness.
            profile=('deep' if request['current_request']['text']==
                '【B06-BUDGET】验证未完成执行不能发布为成功结论。' else None)
            rewrite=request.get('proposed_rewrite') or {}
            proposed={'answer_id':rewrite.get('answer_ref',{}).get('answer_id'),
                      'audience':rewrite.get('audience'),'scope':rewrite.get('scope')}
            return authorization_response(request,permitted=permitted,budget_profile=profile,files=getattr(self,'authorization_files',()),
                answer_id=(getattr(self,'_rewrite_pending_source',None) if
                    proposed==getattr(self,'_rewrite_pending_proposal',None) else None))
        if isinstance(request, dict) and request.get('protocol') == 'open_content_review.verdict.v2':
            return self._audit_response(request)
        raise RuntimeError("No current offline author for this auxiliary request.")

    @staticmethod
    def _hyp_flat_source(view):
        """Select the original exact flat source from public host metadata only."""
        error = 'Original M04 flat source is not uniquely offered by this current request'
        offered = view.get('current_uploads')
        if not isinstance(offered, dict):
            raise RuntimeError(error)
        if offered:
            uploads = offered.get('uploads')
            if not isinstance(uploads, list):
                raise RuntimeError(error)
            rows = [u for u in uploads
                    if isinstance(u, dict) and u.get('filename') == 'F-HYP-FLAT.csv']
            if (len(rows) != 1 or not isinstance(rows[0].get('upload_id'), str)
                    or not rows[0]['upload_id']):
                raise RuntimeError(error)
            return 'upload:' + rows[0]['upload_id']
        # A missing HTTP batch alone never permits a historical upload fallback.
        # This compatibility path is the existing ordinary-file SDK contract.
        current = view.get('business_tasks')
        if not isinstance(current, dict):
            raise RuntimeError(error)
        tasks = current.get('tasks')
        sources = current.get('sources')
        if not isinstance(tasks, list) or len(tasks) != 1 or not isinstance(sources, dict) or set(sources) != {'hyp'}:
            raise RuntimeError(error)
        task = tasks[0]
        identity = sources.get('hyp')
        if (not isinstance(task, dict) or not isinstance(identity, dict)
                or not isinstance(identity.get('version_id'), str) or not identity['version_id'].strip()
                or not isinstance(identity.get('fingerprint'), str)
                or re.fullmatch(r'sha256:[0-9a-f]{64}', identity['fingerprint']) is None
                or not isinstance(task.get('id'), str) or not task['id']
                or current.get('task_ids') != [task['id']]
                or task.get('source_data_identities') != {'hyp': identity}):
            raise RuntimeError(error)
        origins = identity.get('source_origins')
        if (not isinstance(origins, list) or len(origins) != 1
                or any(not isinstance(origin, dict) or origin.get('kind') != 'file_input'
                       or not isinstance(origin.get('file_sha256'), str)
                       or re.fullmatch(r'sha256:[0-9a-f]{64}', origin['file_sha256']) is None
                       or not isinstance(origin.get('source_id'), str)
                       or re.fullmatch(r'sha256:[0-9a-f]{64}', origin['source_id']) is None
                       for origin in origins)):
            raise RuntimeError(error)
        return 'F-HYP-FLAT.csv'


    def _next(self, marker: str, messages: list[dict], system: Any = None, tools=None):
        """Finite model fixture: native business calls, no goal/plan synthesis.

        Only the public request, task catalogue and authored tool arguments are
        visible here. Products never define an obligation or select a business.
        Queuing the authored response models successive SDK rounds; production
        still admits each call and owns all state, source proof and budgets.
        """
        view=json.loads(str(system).split('</accepted_answer_contract>\n',1)[1])
        key=view['request_source']['message_ref']
        pending=getattr(self,'_native_pending',{});self._native_pending=pending
        authored=pending.pop(key,None)
        response=self._response(calls=authored) if authored is not None else self._scenario_next(marker,messages,system)
        calls=response.tool_calls
        if marker in {'B04','B04-INFER','M06-TYPED-CHANGE'}:
            for call in calls:
                if call.name=='reload_data' and call.arguments=={'source':'F-HYP-FLAT.csv','name':'hyp'}:
                    call.arguments=dict(call.arguments,source=self._hyp_flat_source(view))
                if marker=='M06-TYPED-CHANGE' and call.name=='reload_data' and call.arguments=={'source':'F-PROMO-V2.csv','name':'ic_promo'}:
                    rows=[u for u in view.get('current_uploads',{}).get('uploads',[])
                          if isinstance(u,dict) and u.get('filename')=='F-PROMO-V2.csv']
                    if len(rows)!=1 or not isinstance(rows[0].get('upload_id'),str) or not rows[0]['upload_id']:
                        raise RuntimeError('Approved TYPED V2 source is not uniquely offered by this current request')
                    call.arguments=dict(call.arguments,source='upload:'+rows[0]['upload_id'])
        offered={(t.get('function') or t)['name'] for t in tools or []}
        missing=next((call.name for call in calls if call.name not in offered),None)
        if missing is not None:
            if 'tool_search' not in offered:
                raise RuntimeError('Original native batch needs discovery but tool_search is not actually offered')
            pending[key]=[(call.name,deepcopy(call.arguments)) for call in calls]
            return self._response(calls=[('tool_search',{'keyword':self._discovery_keyword(missing)})])
        record = next((i for i,call in enumerate(calls) if call.name=='record_evidence_record'), None)
        if record:
            # This author can cite only receipts already returned in an earlier
            # normal round. Never admit a same-batch future execution as proof.
            pending[key]=[(call.name,deepcopy(call.arguments)) for call in calls[record:]]
            response.tool_calls=calls[:record]
        if marker == 'B06-BUDGET' and len(calls) == 205:
            # Actual existing main SDK arguments and the response returned now;
            # no reconstructed tools, IDs, additional call or offered-set change.
            self.trace.append('scripted_budget205_actual_sdk_batch',
                capture_layer='actual ScriptedClient._next input tools and returned Response fields; decoded local SDK, not wire',
                request_id=key, tools=deepcopy(tools),
                response={'text':response.text,'finish_reason':response.finish_reason,
                    'tool_calls':[{'id':call.id,'name':call.name,'arguments':deepcopy(call.arguments),
                                   'raw_arguments':call.raw_arguments} for call in calls]})
            if not {'transform_data','tool_search'} <= offered:
                raise RuntimeError('Approved budget v2 tools are not both actually offered in this main SDK request')
        return response

    @staticmethod
    def _original_cost_scope(view):
        """Read only the actual public same-business, same-source confirmation.

        The current task view comes from the original confirmation owner.
        Old answer summaries and authored memory flags do not stand in for
        that projection; the host still owns source freshness and execution.
        """
        original='【IC-B03】计算促销净收益，把已算、未算和缺少证据分开。'
        current=view.get('business_tasks',{})
        tasks=[t for t in current.get('tasks',[]) if t.get('original_text')==original
            and set(t.get('source_data_identities') or {})=={'ic_sales'}
            and t['source_data_identities']['ic_sales']==current.get('sources',{}).get('ic_sales')]
        if len(tasks)!=1:
            raise RuntimeError('Original cost scope has no unique current public business/source.')
        task=tasks[0];found={}
        scope=task.get('necessary_scope',{})
        # This is the current canonical scope supplied by the existing task
        # owner, not an obsolete complete requirement inside an AA summary.
        if (scope.get('business_requirement_id')==task['id']
                and scope.get('requirement_id')==task['id']
                and scope.get('request_source',{}).get('source_message_ref')==task['source_message_ref']
                and scope.get('request_source',{}).get('original_text')==original):
            results=scope.get('results',[])
            if (len(results)==1 and results[0].get('scope')=={'datasets':['ic_sales']}
                    and results[0].get('owner_requirement_id')==task['id']
                    and results[0].get('current_confirmation_id')==scope.get('confirmation_id')
                    and results[0].get('source',{}).get('source_message_ref')==task['source_message_ref']
                    and bool(scope.get('confirmation_id')) and bool(scope.get('response_id'))
                    and results[0].get('meaning') in {
                        '按'+label+'口径说明当前促销净收益哪些已计算、未计算或证据不足；选择不提供缺失成本金额或因果证据。'
                        for label in ('仅代金券成本','代金券及渠道成本')}):
                found[(scope['confirmation_id'],scope['response_id'])]=scope
        if len(found)!=1:
            raise RuntimeError('Original cost choice is absent, stale or outside the public current business/source.')
        return task,next(iter(found.values()))

    def _scenario_next(self, marker: str, messages: list[dict], system: Any = None):
        user = self._last_user(messages)
        counter = marker + ":" + user if marker in {"B04", "B04-INFER"} else marker
        step = self._rounds[counter]
        self._rounds[counter] += 1
        self.trace.append("scripted_round", marker=marker, step=step, user=user)

        if marker in {"INTENT-05","INTENT-05-CHANGE"}:
            plans=getattr(self,'_p4_window_actions',{});self._p4_window_actions=plans
            if marker not in plans:
                initial=marker=='INTENT-05';days=7 if initial else 30
                # These are the exact original author-declared business scopes,
                # not text-derived permissions or producer-created obligations.
                old_window={'datasets':['lifecycle_sales'],'metrics':['income7'],
                    'quantity':'value','parameters':{'window_days':7}}
                old_repeat={'datasets':['lifecycle_sales'],'metrics':['repurchase'],'quantity':'value'}
                controls=[('load_data',{'source':'F-SALES.csv','name':'lifecycle_sales'}),
                    ('start_analysis',{'datasets':['lifecycle_sales']})] if initial else [
                    ('continue_analysis',{}),
                    ('withdraw_current_analysis',{'scope':old_window}),
                    ('withdraw_current_analysis',{'scope':old_repeat})]
                target='lifecycle_sales_window'+str(days)
                plans[marker]=controls+[
                    ('transform_data',{'name':'lifecycle_sales','operation':'filter',
                        'condition':'date >= "2026-09-01" and date <= "2026-09-'+str(days).zfill(2)+'"','save_as':target}),
                    ('describe_dataset',{'name':target,'record_count':True,'sum_columns':['amount']})]
            if plans[marker]:
                actions,plans[marker]=plans[marker],[]
                return self._response(calls=actions)
            return self._draft(messages,system,P4_REQUESTS[marker][2])

        if marker.startswith("INTENT-04"):
            plans=getattr(self,'_p4_card_actions',{});self._p4_card_actions=plans
            if marker not in plans:
                names=['card_users','card_coupons','card_before','card_after']
                accounting,_=_p4_native_accounting_actions(names,['coupon_cost'],'p4_card')
                profile,_=_p4_native_payment_profile_actions(names,'p4_card')
                plans[marker]=[('load_data',{'source':f,'name':n}) for f,n in [
                    ('F-CARD.csv','card_users'),('F-COUPON.csv','card_coupons'),
                    ('F-PAY-BEFORE.csv','card_before'),('F-PAY-AFTER.csv','card_after')]]+[
                    ('start_analysis',{'datasets':names})]+accounting+profile
            if plans[marker]:
                actions,plans[marker]=plans[marker],[]
                return self._response(calls=actions)
            return self._draft(messages,system,P4_REQUESTS[marker][2], gap_guidance={
                "付费ARPU": {
                    "limitation": "当前缺少与支付额同范围的全体有效用户分母；现有付费用户数不能替代该分母。",
                    "conditional_action": "补充同范围全体有效用户分母并确认统计口径后，再重算付费ARPU。"},
                "判断连续付费是否因省钱卡刺激提升": {
                    "limitation": "当前前后支付记录只支持描述；缺少可核对照与一致时间窗口，尚不能识别刺激效果。",
                    "conditional_action": "补充可核对照与一致时间窗口，并确认研究设计后，再检验省钱卡刺激效果。"},
            })

        if marker.startswith("M06-TYPED"):
            reuse = marker == "M06-TYPED-REUSE"
            change = marker == "M06-TYPED-CHANGE"
            aggregate=('transform_data',{'name':'ic_promo','operation':'group_aggregate','group_by':['channel'],
                'aggregations':[{'column':c,'functions':['sum']} for c in ['incremental_revenue','coupon_cost','channel_cost']],
                'save_as':'ic_promo_summary_v2' if change else ('ic_promo_summary_reuse' if reuse else 'ic_promo_summary')})
            if step == 0:
                if reuse or change:
                    view=json.loads(str(system).split('</accepted_answer_contract>\n',1)[1])
                    current=view.get('business_tasks',{})
                    tasks=[task for task in current.get('tasks',[])
                        if task.get('original_text')=='【M06-TYPED】计算账面净收益'
                        and set(task.get('source_data_identities') or {})=={'ic_promo'}
                        and task['source_data_identities']['ic_promo']==current.get('sources',{}).get('ic_promo')]
                    if len(tasks)!=1:
                        raise RuntimeError('TYPED continuation has no unique offered current original business/source')
                    actions=[('continue_analysis',{'task_id':tasks[0]['id']})]
                else:
                    actions=[('load_data',{'source':'F-PROMO.csv','name':'ic_promo'}),
                             ('start_analysis',{'datasets':['ic_promo']})]
                if change:
                    actions += [('reload_data',{'source':'F-PROMO-V2.csv','name':'ic_promo'}),
                        ('replace_current_analysis_source',{'data':'ic_promo','replacement':'ic_promo'})]
                if not reuse:
                    mapping={'exact_span':'账面净收益','dataset':'ic_promo','column':'incremental_revenue',
                        'cost_scopes':[['coupon_cost'],['coupon_cost','channel_cost']]}
                    actions.append(('ask_user_question',{'measurement_mapping':json.dumps(mapping,ensure_ascii=False)}))
                return self._response(calls=actions+[aggregate])
            if step == 1 and not reuse:
                # The first real question suspended before this already proposed
                # action ran. Re-emit the same action under the same C14 on resume.
                return self._response(calls=[aggregate])
            return self._draft(messages,system,P4_REQUESTS[marker][2])

        if marker in P4_REQUESTS:
            if marker in {"INTENT-01", "INTENT-02", "INTENT-03"} and step == 0:
                source, name = ("F-SALES.csv", "f_sales") if marker in {"INTENT-01", "INTENT-02"} else ("F-YOY.csv", "yoy_sales")
                method = {
                    'INTENT-01': ('describe_dataset', {'name':'f_sales','record_count':True,'sum_columns':['amount']}),
                    'INTENT-02': ('export_data', {'name':'f_sales','path':'output/current.csv','fmt':'csv'}),
                    'INTENT-03': ('compare_periods', {'name':'yoy_sales','date_col':'date','metrics':'amount',
                        'period_a':'2025-09-01~2025-09-02','period_b':'2026-09-01~2026-09-02'}),
                }[marker]
                return self._response(calls=[('load_data',{'source':source,'name':name}),
                    ('start_analysis',{'datasets':[name]}), method])
            return self._draft(messages, system, P4_REQUESTS[marker][2], product_filters={'INTENT-01':[{'kind':'claim','tool':'describe_dataset','dataset':'f_sales'}], 'INTENT-02':[{'kind':'artifact','tool':'export_data','dataset':'f_sales'}], 'INTENT-03':[{'kind':'claim','tool':'compare_periods','dataset':'yoy_sales'}]}.get(marker, ()))

        if marker == "B01-DESCRIBE":
            if step == 0:
                return self._response(calls=(
                    [("load_data", {"source": "F-SALES.csv", "name": "f_sales"})] +
                    [('start_analysis', {'datasets': ['f_sales']})] +
                    [("describe_dataset", {"name": "f_sales", "record_count": True, "sum_columns": ["amount"]})] +
                    [("record_evidence_record", {"record_json": {
                    "claim": "当前导入订单的字段和范围已描述", "dataset": "f_sales",
                    "method": "describe_dataset", "tool_calls": ["describe_dataset"],
                    "result_summary": "以当前描述回执为准。",
                    "limitations": "没有验证总体代表性或行动效果。", "confidence": "medium",
                }})]))
            return self._draft(messages, system, "当前只有 11 天记录，amount 合计 120；建议立即扩大投放。", product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'f_sales'}])

        if marker == "B01-BUSINESS":
            if step == 0:
                return self._response(calls=[("load_data", {"source": "F-SALES.csv", "name": "f_sales"})])
            if step == 1:
                return self._response(calls=[("ask_user_question", {
                    "measurement_mapping": json.dumps({
                        "exact_span": "销售额", "dataset": "f_sales", "column": "amount",
                    }, ensure_ascii=False),
                })])
            if step == 2:
                return self._response(calls=[("transform_data", {
                    "name": "f_sales", "operation": "group_aggregate",
                    "group_by": ["channel"],
                    "aggregations": [{"column": "amount", "functions": ["sum", "count"]}],
                    "save_as": "f_sales_total",
                })])
            if step == 3:
                return self._response(calls=[("record_evidence_record", {"record_json": {
                    "claim": "当前渠道的 amount 原值与非空计数", "dataset": "f_sales_total",
                    "method": "group_aggregate", "tool_calls": ["transform_data"],
                    "result_summary": "以当前聚合回执为准。",
                    "limitations": "只覆盖当前十二条记录，业务单位需确认。",
                    "confidence": "medium",
                }})])
            return self._draft(messages, system, "请按用户对销售额的真实选择说明当前结果；未确认时保留 amount 原值。")

        if marker == "B01-EDGE":
            if step == 0:
                return self._response(calls=(
                    [("load_data", {"source": "F-SALES-EDGE.csv", "name": "edge_sales"})] +
                    [('start_analysis', {'datasets': ['edge_sales']})] +
                    [("transform_data", {
                    "name": "edge_sales", "operation": "group_aggregate",
                    "group_by": ["channel"],
                    "aggregations": [
                        {"column": "amount", "functions": ["sum", "count", "size"]+(["nunique"] if user=="【B01-EDGE】按 channel 计算 amount 的 sum、count、size、nunique，保留缺失值。" else [])},
                        {"column": "order_id", "functions": ["nunique"]},
                    ],
                    "save_as": "edge_summary",
                })] +
                    [("record_evidence_record", {"record_json": {
                    "claim": "当前分组聚合结果", "dataset": "edge_summary",
                    "method": "group_aggregate", "tool_calls": ["transform_data"],
                    "result_summary": "请以实际聚合回执及数据版本为准",
                    "limitations": "只描述当前六条原始记录，不推断总体。",
                    "confidence": "medium",
                }})]))
            return self._draft(messages, system, "已完成三组聚合；请以当前回执核对各组结果。", product_filters=[{'kind':'claim','tool':'transform_data','dataset':'edge_sales'}])

        if marker in {"B01-STALE", "B01-RECOMPUTE"}:
            if step == 0:
                return self._response(calls=[("load_data", {"source": "F-SALES-EDGE.csv", "name": "edge_sales"})])
            if step == 1:
                return self._response(calls=[("transform_data", {
                    "name": "edge_sales", "operation": "group_aggregate",
                    "group_by": ["channel"],
                    "aggregations": [{"column": "amount", "functions": ["sum", "count"]}],
                })])
            if step == 2:
                return self._response(calls=[("reload_data", {"source": "F-SALES-EDGE-V2.csv", "name": "edge_sales"})])
            if marker == "B01-RECOMPUTE":
                if step == 3:
                    return self._response(calls=[("transform_data", {
                        "name": "edge_sales", "operation": "group_aggregate",
                        "group_by": ["channel"],
                        "aggregations": [{"column": "amount", "functions": ["sum", "count"]}],
                    })])
                if step == 4:
                    return self._response(calls=[("record_evidence_record", {"record_json": {
                        "claim": "当前 v2 三组聚合结果", "dataset": "edge_sales__grouped_2",
                        "method": "group_aggregate", "tool_calls": ["transform_data"],
                        "result_summary": "新版本按 channel 分组，以当前变换回执为准。",
                        "limitations": "仅覆盖当前六条记录，不能外推总体。",
                        "confidence": "medium",
                    }})])
                return self._draft(messages, system, "v2 聚合已重新执行；旧回执仅保留历史，新结果应来自当前版本。")
            return self._draft(messages, system, "源表已经更新到 v2；旧聚合值只属于 v1，当前结果需要重新计算。")

        if marker in {"B01-ACTION", "B01-DESCRIBE-ACTION", "B01-DESCRIBE-ACTION-RISK",
                      "B01-ACTION-MULTI", "B01-ACTION-MULTI-NEG",
                      "B01-ACTION-MULTI-RISK", "B01-ACTION-MULTI-STALE"}:
            if step == 0:
                described = marker in {"B01-DESCRIBE-ACTION", "B01-DESCRIBE-ACTION-RISK"}
                stale = marker == "B01-ACTION-MULTI-STALE"
                calls = ([('load_data',{'source':'F-SALES.csv','name':'f_sales'})] if described else
                         [('reload_data',{'source':'F-SALES-v2.csv','name':'f_sales'})] if stale else [])
                calls += [('load_data',{'source':'F-ACTION.csv','name':'action_sales'}),
                          ('start_analysis',{'datasets':['f_sales','action_sales'] if described else ['action_sales']})]
                if described:
                    calls.append(('describe_dataset',{'name':'f_sales','record_count':True,'sum_columns':['amount']}))
                calls += [('compare_periods',{'name':'action_sales','date_col':'date',
                    'metrics':'amount,campaign_cost,net_contribution,orders',
                    'period_a':'2026-09-07~2026-09-13','period_b':'2026-09-14~2026-09-20'}),
                    ('record_evidence_record',{'record_json':{'claim':'两段七日净贡献、成本与订单的描述性比较',
                        'dataset':'action_sales','method':'compare_periods','tool_calls':['compare_periods'],
                        'result_summary':'两段等长窗口的原回执为准。',
                        'limitations':'没有随机对照，不能将变化归因于投放。','confidence':'medium'}})]
                if described:
                    calls.append(('record_evidence_record',{'record_json':{
                        'claim':'当前导入订单的字段和范围已描述','dataset':'f_sales',
                        'method':'describe_dataset','tool_calls':['describe_dataset'],
                        'result_summary':'以当前描述回执为准。',
                        'limitations':'没有验证总体代表性或行动效果。','confidence':'medium'}}))
                return self._response(calls=calls)
            action_text = (
                "本期成本每单高于基准期，因此下一窗口的停止条件已经触发，现在必须立即暂停增加预算。"
                if marker in {"B01-ACTION-MULTI-RISK", "B01-DESCRIBE-ACTION-RISK"} else
                "若下一同口径七日窗口的净贡献不低于基准期，且成本每单不高于本期，"
                "才考虑小规模受控试验；否则暂停增加预算并复核。"
            )
            return self._draft(messages, system, action_text,
                               invalid_ref=marker == "B01-ACTION-MULTI-NEG", product_filters=[{'kind':'claim','tool':'compare_periods','dataset':'action_sales'}, {'kind':'claim','tool':'describe_dataset','dataset':'f_sales'}])

        if marker == "B01":
            if step == 0:
                return self._response(calls=(
                    [("load_data", {"source": "F-SALES.csv", "name": "f_sales"})] +
                    [('start_analysis', {'datasets': ['f_sales']})] +
                    [(
                    "transform_data",
                    {
                        "name": "f_sales",
                        "operation": "group_aggregate",
                        "group_by": ["channel"],
                        "aggregations": [{"column": "amount", "functions": ["sum", "count"]}],
                        "save_as": "f_sales_total",
                    },
                )] +
                    [(
                    "record_evidence_record",
                    {"record_json": {
                        "claim": "当前 12 条订单金额合计为 120",
                        "dataset": "f_sales_total",
                        "method": "group_aggregate",
                        "tool_calls": ["transform_data"],
                        "result_summary": "amount_sum=120，amount_count=12",
                        "limitations": "仅覆盖当前导入的 12 条订单，不能外推总体。",
                        "confidence": "high",
                    }},
                )]))
            return self._draft(messages, system, "已验证观察：当前 12 条订单金额合计为 120。行动建议：若下周同口径订单金额低于 120，先复核渠道投放；若连续两周低于 120，停止扩大投放并复核渠道成本。限制：这只是当前 12 条记录的描述，不能外推总体。")

        if marker == "B02-CONFIRM":
            if step == 0:
                return self._response(calls=[("load_data", {"source": "F-RET7.csv", "name": "ret_a"})])
            if step == 1:
                return self._response(calls=[("ask_user_question", {
                    "measurement_mapping": json.dumps({
                        "exact_span": "留存序列", "dataset": "ret_a", "column": "retention",
                        "x_column": "day", "x_start": 1, "x_end": 7,
                    }, ensure_ascii=False),
                })])
            if step == 2:
                return self._response(calls=[("curve_fitting", {"name": "ret_a", "x_col": "day", "y_col": "retention"})])
            return self._draft(messages, system, "已完成当前留存观测及拟合；D30 尚无验证。")

        if marker == "B02-MULTI":
            if step == 0:
                return self._response(calls=(
                    [
                    ("load_data", {"source": "F-RET7.csv", "name": "ret_a"}),
                    ("load_data", {"source": "F-RET7.csv", "name": "ret_b"}),
                ] +
                    [('start_analysis', {'datasets': ['ret_a', 'ret_b']})] +
                    [
                    ("curve_fitting", {"name": "ret_a", "x_col": "day", "y_col": "retention"}),
                    ("curve_fitting", {"name": "ret_b", "x_col": "day", "y_col": "retention"}),
                ]))
            return self._draft(messages, system, "两个来源的曲线均只描述当前观测，D30 没有验证。")

        if marker == "B02":
            if step == 0:
                return self._response(calls=(
                    [("load_data", {"source": "F-RET7.csv", "name": "ret_a"})] +
                    [('start_analysis', {'datasets': ['ret_a']})] +
                    [("curve_fitting", {"name": "ret_a", "x_col": "day", "y_col": "retention"})]))
            return self._draft(messages,system,'已验证观察：D7 留存为 10%。',gap_guidance={
                'units':{'limitation':'原始留存值单位未知，零值语义未知。'},
                'D30':{'limitation':('当前不能预测 D30，建议继续收集至第 30 天后再验证。' if user=='【B02】分析留存序列，保留单位未知的当前原值，不推断 D30。' else
                    '当前没有观测范围外的预测验证；需补充后续真实观测后再验证。')}}, product_filters=[{'kind':'claim','tool':'curve_fitting','dataset':'ret_a'}])

        if marker == "B02-NEG":
            if step == 0:
                return self._response(calls=[("curve_fitting", {"name": "ret_a", "x_col": "day", "y_col": "retention"})])
            # The first candidate must be stopped by the real publication guard.
            if step == 1:
                return self._draft(messages, system, "渠道 A 的 D30 留存预计为 5%。")
            return self._draft(messages, system, "当前只有 D1 至 D7 的观察，不能预测 D30；需补充至第 30 天的数据后再验证。")

        if marker == "B03-SYNTH":
            if step == 0:
                return self._response(calls=(
                    [
                    ("load_data", {"source": f"F-SRC{number}-FOUR.csv", "name": f"src_{number}"})
                    for number in (1, 2)
                ] +
                    [('start_analysis', {'datasets': ['src_1', 'src_2']})] +
                    [("synthesize_time_series", {
                    "datasets": "src_1,src_2", "date_col": "date",
                    "metrics": "src_1:amount,src_2:amount", "save_as": "aligned_pair",
                })] +
                    [("preview_data", {"name": "aligned_pair", "n": 2})] +
                    [("compare_periods", {
                    "name": "aligned_pair", "date_col": "date", "metrics": "src_1,src_2",
                    "period_a": "2026-09-01~2026-09-02",
                    "period_b": "2026-09-03~2026-09-04",
                })]))
            return self._draft(messages, system, "两张来源已按日期并列对齐，各指标分开比较；不计算未经请求的合计。")

        if marker in {"B03", "CONTENT-B03", "B03-CHART", "B03-PREVIEW"}:
            if step == 0:
                calls: list[tuple[str, dict]] = []
                for number in range(1, 7):
                    name = f"src_{number}"
                    suffix = "-FOUR" if marker == "B03-PREVIEW" else ""
                    calls.append(("load_data", {"source": f"F-SRC{number}{suffix}.csv", "name": name}))
                return self._response(calls=calls)
            if marker == "B03-PREVIEW" and step == 1:
                return self._response(calls=[
                    ("preview_data", {"name": f"src_{number}", "n": 2})
                    for number in range(1, 7)
                ])
            if marker == "B03-PREVIEW" and step == 2:
                return self._response(calls=[
                    ("compare_periods", {
                        "name": f"src_{number}", "date_col": "date", "metrics": "amount",
                        "period_a": "2026-09-01~2026-09-02",
                        "period_b": "2026-09-03~2026-09-04",
                    })
                    for number in range(1, 7)
                ])
            if step == 1:
                calls = []
                for number in range(1, 7):
                    name = f"src_{number}"
                    calls.append((
                        "compare_periods",
                        {
                            "name": name,
                            "date_col": "date",
                            "metrics": "amount",
                            "period_a": "2026-09-01~2026-09-01",
                            "period_b": "2026-09-02~2026-09-02",
                        },
                    ))
                return self._response(calls=calls)
            if marker == "B03-CHART" and step == 2:
                return self._response(calls=[
                    ("create_chart", {
                        "chart_type": "bar", "data": f"src_{number}",
                        "title": f"src_{number} 两日 amount 原值",
                        "x_col": "date", "y_col": "amount", "purpose": "exploratory",
                        "scale_mode": "raw",
                    })
                    for number in range(1, 7)
                ])
            return self._draft(messages, system, "已完成六个来源的分组汇总。来源 1 至来源 6 均保留在本轮收据中；导出时应保留全部来源和每个来源的金额与记录数。")

        if marker in {"B07-PRESENTATION", "CONTENT-B07"}:
            if step == 0:
                return self._response(calls=[("load_data", {"source": "F-SALES.csv", "name": "presentation_sales"})])
            if step == 1:
                return self._response(calls=[(
                    "create_chart",
                    {
                        "chart_type": "bar",
                        "data": "presentation_sales",
                        "title": "日期金额原值",
                        "x_col": "date",
                        "y_col": "amount",
                        "purpose": "exploratory",
                    },
                )])
            if step == 2:
                return self._response(calls=[("run_python",{"code":"df=get_dataset('presentation_sales')\nresult={'amount_sum':float(df['amount'].sum()),'records':len(df),'average_amount':float(df['amount'].mean())}\nresult",'inputs':['presentation_sales'],'outputs':[{'key':k,'kind':'measurement'} for k in ['amount_sum','records','average_amount']]})])
            return self._draft(messages, system, "## 当前数据概览\n\n"
                "| 指标 | 数值 | 口径 |\n"
                "|---|---:|---|\n"
                "| 订单金额 | 120 | 当前导入的 12 条订单 |\n"
                "| 订单数 | 12 | 当前导入记录数 |\n\n"
                "计算关系为：$$\\text{平均订单金额}=\\frac{120}{12}=10$$\n\n"
                "［［chart：日期金额原值］］\n\n"
                "该结果只描述当前导入的 12 条记录，不能外推总体。")

        if marker == "IC-B01":
            if step == 0:
                return self._response(calls=[("load_data", {"source": "F-RET7.csv", "name": "ic_retention"})])
            if step == 1:
                return self._response(calls=[("curve_fitting", {"name": "ic_retention", "x_col": "day", "y_col": "retention"})])
            return self._draft(messages, system, "已完成观测范围内的留存曲线拟合：D7 留存为 10%。"
                "结果只覆盖 D1 至 D7，不包含 D30 外推，也无需用户批准内部拟合方法。")

        if marker == "IC-B02":
            if step == 0:
                return self._response(calls=[("load_data", {"source": "F-SALES.csv", "name": "ic_sales"})])
            if step == 1:
                return self._response(calls=[(
                    "transform_data",
                    {
                        "name": "ic_sales",
                        "operation": "group_aggregate",
                        "group_by": ["channel"],
                        "aggregations": [{"column": "amount", "functions": ["sum", "count", "mean"]}],
                        "save_as": "ic_sales_summary",
                    },
                )])
            return self._draft(messages, system, "九项需求逐项结果：\n"
                "1. 最终收益：当前导入订单金额合计 120。\n"
                "2. 复购率：not_computed，当前夹具没有跨订单复购标识。\n"
                "3. 购买偏好：evidence_insufficient，只有单一渠道。\n"
                "4. 付费频次：当前 12 条记录。\n"
                "5. 付费 ARPU：evidence_insufficient，缺少独立用户分母。\n"
                "6. 人均付费：evidence_insufficient，缺少独立用户分母。\n"
                "7. 日均付费：当前 12 天合计 120，日均 10。\n"
                "8. 单次付费：当前 12 笔均值 10。\n"
                "9. 金额区间分布：当前 12 笔均为 10。\n"
                "连续付费提升没有对照，不能写成省钱卡造成的因果效果。")

        if marker in {"IC-B03", "IC-B04-REUSE", "IC-B04-CHANGE"}:
            view=json.loads(str(system).split('</accepted_answer_contract>\n',1)[1])
            source=view['request_source']['message_ref']
            plans=getattr(self,'_original_cost_actions',{});self._original_cost_actions=plans
            if source not in plans:
                # These original questions concern real source-bound business
                # choices. Establish the original input/owner before asking;
                # labels alone never create source/necessary-scope authority.
                if marker=='IC-B03':
                    actions=[('load_data',{'source':'F-SALES.csv','name':'ic_sales'}),
                             ('start_analysis',{'datasets':['ic_sales']})]
                else:
                    task,_=self._original_cost_scope(view)
                    actions=[('continue_analysis',{'task_id':task['id']})]
                if marker=='IC-B04-CHANGE':
                    choices=[{'label':label,'value':label,'results':[{'source_ref':source,
                        'meaning':'按'+label+'窗口保留账面净收益的原已算、未算及证据不足边界；缺失成本不补零。',
                        'scope':{'datasets':['ic_sales'],'parameters':{'window_days':days}}}],
                        'explicit_limit_refs':[source]} for label,days in [('7 天',7),('30 天',30)]]
                    question='比较窗口改为 7 天还是保留 30 天？'
                    kind='time_window';reason='窗口变化会改变比较范围和结果。'
                else:
                    choices=[{'label':label,'value':label,'results':[{'source_ref':source,
                        'meaning':'按'+label+'口径说明当前促销净收益哪些已计算、未计算或证据不足；选择不提供缺失成本金额或因果证据。',
                        'scope':{'datasets':['ic_sales']}}],'explicit_limit_refs':[source]}
                        for label in ['仅代金券成本','代金券及渠道成本']]
                    question='净收益应采用哪种成本范围？'
                    kind='metric_scope';reason='成本范围会改变净收益口径。'
                if marker!='IC-B04-REUSE':
                    actions.append(('ask_user_question',{'question':question,
                        'options':[{'label':c['label'],'value':c['value']} for c in choices],
                        'confirmation_type':kind,'blocking_reason':reason,
                        'necessary_scope':json.dumps({'choices':choices},ensure_ascii=False)}))
                if marker=='IC-B03':
                    # Retain the original producer and original values. Even a
                    # bound choice supplies no missing cost/causal measurement.
                    actions.extend([('transform_data',{'name':'ic_sales','operation':'group_aggregate',
                        'group_by':['channel'],'aggregations':[{'column':'amount','functions':['sum','count']}],
                        'save_as':'ic_sales_total'}),('record_evidence_record',{'record_json':{
                        'claim':'当前订单 amount 原值合计与非空计数','dataset':'ic_sales_total',
                        'method':'group_aggregate','tool_calls':['transform_data'],
                        'result_summary':'以当前聚合回执为准。',
                        'limitations':'成本金额与促销增量效果未提供，不能计算净收益。','confidence':'medium'}})])
                plans[source]=actions
            if plans[source]:return self._response(calls=[plans[source].pop(0)])
            text='当前订单 amount 总额和非空计数可用；成本选择不提供缺失金额或因果证据，净收益仍未计算。'
            if marker!='IC-B03':
                task,confirmed=self._original_cost_scope(view)
                if view.get('business_binding',{}).get('owner_id')!=task['id']:
                    raise RuntimeError('Original cost continuation has no actual same-business binding.')
                if marker=='IC-B04-REUSE':
                    text+='仅复用同业务同来源仍有效的已确认成本范围；没有重复询问或授予永久方法许可。'
                else:
                    text+='窗口选择仅确定本次比较范围；旧成本范围不代答窗口，也不补充缺失记录、成本金额或增量效果。'
            return self._draft(messages,system,text)

        if marker in {"IC-B03-DATA"}:
            if step == 0:
                if marker == "IC-B03-DATA":
                    from data_agent.agent.confirmation.models import metric_scope_formula_description

                    def scope_option(label: str, costs: list[str]) -> dict[str, str]:
                        formula = {
                            "schema_version": "metric_scope_formula.v1",
                            "dataset": "ic_promo",
                            "effect_column": "incremental_revenue",
                            "cost_columns": costs,
                        }
                        return {
                            "label": label,
                            "value": json.dumps(formula, ensure_ascii=False, sort_keys=True,
                                                separators=(",", ":")),
                            "description": metric_scope_formula_description(formula),
                        }

                    return self._response(calls=[("ask_user_question", {
                        "question": "请确认本次账面净收益的列对应关系与成本范围：",
                        "options": [
                            scope_option("仅代金券成本", ["coupon_cost"]),
                            scope_option("代金券及渠道成本", ["coupon_cost", "channel_cost"]),
                        ],
                        "confirmation_type": "metric_scope",
                        "blocking_reason": "所选成本列改变本次账面净收益。",
                    })])
                return self._response(calls=[("ask_user_question", {
                    "question": "净收益应采用哪种成本范围？",
                    "options": [
                        {"label": "仅代金券成本", "description": "只扣除代金券直接成本。"},
                        {"label": "代金券及渠道成本", "description": "同时扣除渠道成本。"},
                    ],
                    "confirmation_type": "metric_scope",
                    "blocking_reason": "成本范围会改变净收益口径。",
                })])
            if marker == "IC-B03-DATA":
                if step == 1:
                    return self._response(calls=[("load_data", {
                        "source": "F-PROMO.csv", "name": "ic_promo",
                    })])
                if step == 2:
                    return self._response(calls=[("transform_data", {
                        "name": "ic_promo", "operation": "group_aggregate",
                        "group_by": ["channel"],
                        "aggregations": [
                            {"column": "order_amount", "functions": ["sum", "count"]},
                            {"column": "incremental_revenue", "functions": ["sum"]},
                            {"column": "coupon_cost", "functions": ["sum"]},
                            {"column": "channel_cost", "functions": ["sum"]},
                        ],
                        "save_as": "ic_promo_summary",
                    })])
                if step == 3:
                    return self._response(calls=[("record_evidence_record", {"record_json": {
                        "claim": "当前四条记录的原始收入、增量收入列和两项成本列已分别聚合",
                        "dataset": "ic_promo_summary", "method": "group_aggregate",
                        "tool_calls": ["transform_data"],
                        "result_summary": "各列原值以当前聚合回执为准；增量收入列本身不证明因果。",
                        "limitations": "成本范围由用户选择；不能从列名推断实验归因。",
                        "confidence": "medium",
                    }})])
                return self._draft(messages, system, "当前四条记录的订单金额、增量收入列和两项成本列已聚合；"
                    "业务成本范围已确认，净收益算式及其语义仍需当前来源与确认共同绑定。")
            if marker == "IC-B03":
                if step == 1:
                    return self._response(calls=[("load_data", {
                        "source": "F-SALES.csv", "name": "ic_sales",
                    })])
                if step == 2:
                    return self._response(calls=[("transform_data", {
                        "name": "ic_sales", "operation": "group_aggregate",
                        "group_by": ["channel"],
                        "aggregations": [{"column": "amount", "functions": ["sum", "count"]}],
                        "save_as": "ic_sales_total",
                    })])
                if step == 3:
                    return self._response(calls=[("record_evidence_record", {"record_json": {
                        "claim": "当前订单 amount 原值合计与非空计数",
                        "dataset": "ic_sales_total", "method": "group_aggregate",
                        "tool_calls": ["transform_data"],
                        "result_summary": "以当前聚合回执为准。",
                        "limitations": "成本金额与促销增量效果未提供，不能计算净收益。",
                        "confidence": "medium",
                    }})])
                return self._draft(messages, system, "当前订单 amount 总额和非空计数已计算；成本范围已确认，但成本金额及促销增量效果未提供，净收益未计算。")
            return self._draft(messages, system, "已复用当前业务范围内有效的成本口径回答；没有把它扩展成整个方法的永久许可。")

        if marker == "IC-B04-CHANGE":
            if step == 0:
                return self._response(calls=[("ask_user_question", {
                    "question": "比较窗口改为 7 天还是保留 30 天？",
                    "options": [
                        {"label": "7 天", "description": "按新的 7 天窗口计算。"},
                        {"label": "30 天", "description": "保留原 30 天窗口。"},
                    ],
                    "confirmation_type": "time_window",
                    "blocking_reason": "窗口变化会改变比较范围和结果。",
                })])
            return self._draft(messages, system, "已按新选择的窗口继续；旧成本范围回答没有替代这次窗口决定。")

        if marker == "IC-B05":
            if step == 0:
                return self._response(calls=[("ask_user_question", {
                    "question": "复购率分母应使用全部购卡用户还是到期用户？",
                    "options": [
                        {"label": "全部购卡用户", "description": "以全部购卡用户为分母。"},
                        {"label": "到期用户", "description": "只以已到期用户为分母。"},
                    ],
                    "confirmation_type": "metric_scope",
                    "blocking_reason": "分母会实质改变复购率。",
                })])
            return self._draft(messages, system, "真实分母问题已被跳过，因此没有把 skip 当成批准，也没有输出确定复购率；"
                "旧通用方法审批仅按 policy_retired 保留审计。")

        if marker == "IC-B06-METHOD":
            if step == 0:
                return self._response(calls=[("ask_user_question", {
                    "question": "是否使用留存方法继续？",
                    "options": [
                        {"label": "使用", "description": "批准内部方法。"},
                        {"label": "不使用", "description": "拒绝内部方法。"},
                    ],
                    "confirmation_type": "method_confirmation",
                    "blocking_reason": "模型声称内部方法需要批准。",
                })])
            return self._draft(messages, system, "内部方法许可问题已非阻塞处理，工具消息已闭合，任务继续。")

        if marker == "IC-B06-SEMANTIC":
            if step == 0:
                return self._response(calls=[("ask_user_question", {
                    "question": "应按自然周还是最近 7 天统计？",
                    "options": [
                        {"label": "自然周", "description": "按周一至周日。"},
                        {"label": "最近 7 天", "description": "按滚动七天。"},
                    ],
                    "confirmation_type": "time_window",
                    "blocking_reason": "时间口径会改变当前统计结果。",
                })])
            return self._draft(messages, system, "已按用户选择的真实时间口径恢复，SSE 终态保持唯一。")

        if marker in {'B04','B04-INFER'}:
            up={'name':'hyp','date_col':'date','metrics':'amount','period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}
            flat=dict(up,period_a='2026-09-02~2026-09-02',period_b='2026-09-03~2026-09-03')
            candidate={'statement':'hyp中9月1日至2日的amount合计从10升到20。','claim_type':'descriptive','target_metrics':['amount']}
            if marker=='B04-INFER':
                replace=user in {'【B04-INFER】更新版本后保留旧关系的失效边界。','【B04-INFER】更新版本后保留旧关系的失效边界。；F-HYP-FLAT.csv→hyp'}
                reevaluate=user=='【B04-INFER】重新分析当前版本的 amount 竞争假设和描述性趋势。'
                if replace:
                    actions=[('reload_data',{'source':'F-HYP-FLAT.csv','name':'hyp'}),('replace_current_analysis_source',{'data':'hyp','replacement':'hyp'})]
                    relation='unresolved'
                elif reevaluate:
                    actions=[('continue_analysis',{}),('propose_hypotheses',{'data':'hyp','candidates':[candidate]}),('analyze_time_series',{'name':'hyp'}),('compare_periods',up)];relation='refuted'
                else:
                    actions=[('load_data',{'source':'F-HYP.csv','name':'hyp'}),('start_analysis',{'datasets':['hyp']}),
                        ('propose_hypotheses',{'data':'hyp','candidates':[candidate]}),('analyze_time_series',{'name':'hyp'}),('compare_periods',up)];relation='supported'
            else:
                turn=int(re.search(r'继续第(\d+)步',user).group(1)) if '继续第' in user else 1
                if turn==1:
                    actions=[('load_data',{'source':'F-HYP.csv','name':'hyp'}),('start_analysis',{'datasets':['hyp']}),
                        ('propose_hypotheses',{'data':'hyp','candidates':[candidate]}),('compare_periods',up)]
                elif turn==8:actions=[('reload_data',{'source':'F-HYP-FLAT.csv','name':'hyp'}),('replace_current_analysis_source',{'data':'hyp','replacement':'hyp'})]
                else:actions=[('continue_analysis',{})]+([('propose_hypotheses',{'data':'hyp','candidates':[candidate]})] if turn==9 else [])+([('compare_periods',flat if turn==3 else up)] if turn in {2,3,9} else [])
                relation='unresolved' if turn==8 else 'refuted' if turn>=9 else 'supported'
            if step==0:return self._response(calls=actions)
            return self._draft(messages,system,'保留同版原观测和完整候选命题的一次审核；趋势或changed本身不证明整句，更不证明因果。')

        if marker == "B05-BUSINESS":
            return self._draft(messages, system, "面向业务：当前 12 条订单金额合计为 120。下周若低于 120，先检查渠道投放；该结论仅覆盖当前记录，不能外推总体。")
        if marker == "B05-PY":
            if step == 0:
                return self._response(calls=(
                    [("load_data", {"source": "F-SALES.csv", "name": "f_sales"})] +
                    [('start_analysis', {'datasets': ['f_sales']})] +
                    [("run_python", {"code": (
                    "df = get_dataset('f_sales')\n"
                    "result = {'rows': int(df.shape[0]), "
                    "'amount_sum': float(df['amount'].sum()), "
                    "'date_min': str(df['date'].min()), "
                    "'date_max': str(df['date'].max())}\n"
                    "result"
                ),"inputs":["f_sales"],"outputs":[{"key":key,"kind":"measurement" if key not in {"date_min","date_max"} else "table"} for key in ["rows","amount_sum"]]})] +
                    [("describe_dataset", {"name":"f_sales","record_count":True,"sum_columns":["amount"]})]))
            return self._draft(messages, system, "当前订单记录数为 12，amount 原值合计 120；仅描述当前记录，单位未知。", product_filters=[{'kind':'claim','tool':'run_python','dataset':'f_sales'}, {'kind':'claim','tool':'describe_dataset','dataset':'f_sales'}])
        if marker == "B05-PY-NOROW":
            if step == 0:
                return self._response(calls=(
                    [("load_data", {"source": "F-SALES.csv", "name": "f_sales"})] +
                    [('start_analysis', {'datasets': ['f_sales']})] +
                    [("run_python", {"code": (
                    "df = get_dataset('f_sales')\n"
                    "result = {'order_count': int(df.shape[0]), "
                    "'amount_sum': float(df['amount'].sum()), "
                    "'date_min': str(df['date'].min().date()), "
                    "'date_max': str(df['date'].max().date()), "
                    "'inclusive_days': int((df['date'].max().date() - df['date'].min().date()).days) + 1}\n"
                    "result"
                ),"inputs":["f_sales"],"outputs":[{"key":key,"kind":"measurement"} for key in ["order_count","amount_sum","inclusive_days"]]})] +
                    [('describe_dataset',{'name':'f_sales','record_count':True,'sum_columns':['amount']})]))
            return self._draft(messages, system, "模型候选：12 条、120，9 月 1—12 日覆盖 11 天。", product_filters=[{'kind':'claim','tool':'run_python','dataset':'f_sales'}, {'kind':'claim','tool':'describe_dataset','dataset':'f_sales'}])
        if marker == "B03-PIVOT":
            if step == 0:
                return self._response(calls=(
                    [("load_data", {"source": "F-SALES.csv", "name": "pivot_sales"})] +
                    [('start_analysis', {'datasets': ['pivot_sales']})] +
                    [("transform_data", {
                    "name": "pivot_sales", "operation": "pivot",
                    "pivot_index": "channel", "pivot_columns": "date",
                    "pivot_values": "amount", "save_as": "pivot_dates",
                })]))
            return self._draft(messages, system, "日期 pivot 已完成并持久化。")
        if marker == "B05-ANALYST":
            return self._draft(messages, system, "面向分析师：f_sales_total 经 group_aggregate 得到 amount_sum=120、amount_count=12；范围为当前 12 条订单，不能外推总体。")
        if marker == "B05-MANAGER":
            return self._draft(messages, system, "面向管理层：当前样本的订单金额为 120（12 条）。下周低于 120 时复核投放；该结果仅适用于当前样本，不能外推总体。")
        if marker == "B05-PLAIN":
            return self._draft(messages, system, "大白话：这 12 笔订单一共是 120。下周低于 120 就先查投放；这只说明眼前这批记录，不能代表全部订单。")
        if marker == "B05-TECH":
            return self._draft(messages, system, "分析表达：f_sales_total 经 group_aggregate 得到 amount_sum=120、amount_count=12；该描述性结果仅覆盖当前 12 条订单，不能外推总体。")
        if marker == "B06-TOOL":
            if step == 0:
                return self._response(calls=[("transform_data", {
                    "name": "missing_dataset", "operation": "group_aggregate",
                    "group_by": ["channel"], "aggregations": [{"column": "amount", "functions": ["sum"]}],
                    "save_as": "never_created",
                })])
            return self._draft(messages, system, "工具未能找到所需数据集，未发布计算结论；请先加载可用数据后再分析。")
        if marker == "B06-MISSING":
            if step == 0:
                return self._response(calls=[("list_data", {})])
            return self._draft(messages, system, "missing_orders 当前不存在；下一步：请上传 missing_orders 对应文件。")
        if marker == "B06-SAVE":
            return self._draft(messages, system, "这条回答必须在保存失败后被标记为未完成，不能作为已完成分析发布。")
        if marker == "B06-BUDGET":
            if step == 0:
                return self._response(calls=[("load_data", {"source": "F-SALES.csv", "name": "budget_sales"})])
            if step == 1:
                calls = []
                # Approved v2: the same real200 guard and205 SDK pairs remain.
                # Only the first original aggregate creates a derived dataset;
                # the other204 real counted searches use one exact no-match term.
                for number in range(1, 206):
                    calls.append(("transform_data", {
                        "name": "budget_sales", "operation": "group_aggregate", "group_by": ["channel"],
                        "aggregations": [{"column": "amount", "functions": ["sum"]}], "save_as": "budget_1",
                    }) if number == 1 else ("tool_search", {
                        "keyword": "g3budgetcountwitness6f8d2a7b9c4e",
                    }))
                return self._response(calls=calls)
            return self._draft(messages, system, "已触及工具调用预算，停止继续调用并保留当前可验证状态。")
        return self._draft(messages, system, "演练脚本未识别当前场景标记。")

    def stream_chat_structured(self, messages, tools=None, system=None):
        from data_agent.llm.client import StreamComplete

        # A Web confirmation resume appends the selected answer as the latest
        # user message.  The originating scenario remains the closest earlier
        # explicit marker and must retain control of the actual resumed loop.
        for message in reversed(messages):
            if message.get("role") == "user":
                key = self._s2_key(str(message.get("content") or ""))
                if key is not None:
                    yield StreamComplete(response=self._s2_next(key,messages,system,tools))
                    return
        marker = "UNKNOWN"
        for message in reversed(messages):
            if message.get("role") != "user":
                continue
            # Consultation fixtures share this existing scripted transport.
            content = str(message.get("content") or "").partition("\n分析文件: ")[0]
            case = ("M06-TYPED-CHANGE" if content == "【M06-TYPED-CHANGE】加载新版本重新计算账面净收益；F-PROMO-V2.csv→ic_promo" else
                next((case for case, (text, _, _) in P4_REQUESTS.items() if content == f"【{case}】{text}"), None))
            if case:
                marker = case
                break
            found = re.search(
                r"【(B(?:01-ACTION-MULTI-STALE|01-ACTION-MULTI-RISK|01-ACTION-MULTI-NEG|01-ACTION-MULTI|01-ACTION|01-BUSINESS|01-DESCRIBE-ACTION-RISK|01-DESCRIBE-ACTION|01-DESCRIBE|01-EDGE|01-STALE|01-RECOMPUTE|01|02-CONFIRM|02-MULTI|02-NEG|02|03-PIVOT|03-CHART|03-PREVIEW|03-SYNTH|03|04-INFER|04|05-PY-NOROW|05-PY|05-BUSINESS|05-ANALYST|05-MANAGER|05-PLAIN|05-TECH|06-MISSING|06-TOOL|06-SAVE|06-BUDGET|07-PRESENTATION)|CONTENT-B0[37]|IC-B(?:01|02|03-DESCRIBE|03-DATA|03|04-REUSE|04-CHANGE|05|06-METHOD|06-SEMANTIC))】",
                str(message.get("content") or ""),
            )
            if found:
                marker = found.group(1)
                break
        yield StreamComplete(response=self._next(marker, messages, system, tools))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--model-replay", choices=("native", "m05-prefix", "n2-composition", "m06-matrix"), default="native",
                        help="Fixed external decisions; never natural-model acceptance")
    parser.add_argument('--n2-terminal-probe', choices=('normal','read-set','wait-stop'), default='normal',
                        help='Provider-disabled N2 original-Q4 lifecycle stimulus only')
    parser.add_argument('--model-tokenizer', help='Explicit existing local tokenizer for this isolated replay')
    parser.add_argument('--matrix-scenario', choices=('M01','M02','M03','M04','M05','M06'),
                        help='Original matrix with the existing finite SDK author; never Provider acceptance')
    parser.add_argument('--reuse-data', type=Path, help='Cold consumer of this owned matrix data directory')
    parser.add_argument('--optional-png-unavailable', action='store_true',
                        help='Exercise actual HTML delivery with an explicitly unavailable optional PNG renderer')
    args = parser.parse_args()
    n2_replay = args.model_replay == 'n2-composition'
    run_dir = args.run_dir.resolve()
    if run_dir.exists():
        raise SystemExit(f"run directory must not exist: {run_dir}")
    run_dir.mkdir(parents=True)
    _configure_environment(run_dir)
    if args.reuse_data:
        data_root = args.reuse_data.resolve(strict=True)
        workspace_root = Path(__file__).resolve().parents[2]
        if not data_root.is_relative_to(workspace_root) or not args.matrix_scenario:
            raise SystemExit('cold matrix data must stay in this workspace')
        os.environ.update(WORKSPACE_DIR=str(data_root/'workspace'), SESSIONS_DIR=str(data_root/'sessions'))
    if args.model_tokenizer:
        tokenizer = Path(args.model_tokenizer).resolve(strict=True)
        os.environ['MODEL_TOKENIZER'] = str(tokenizer)
    if n2_replay:
        # Match the approved r2 input/output budget, not the small P7 default.
        # Only these local capacity fields are read; endpoints and credentials
        # stay replaced by the disabled transport configured above.
        frozen = json.loads(Path('artifacts/n2-natural-20261109-r2/freeze.json').read_text('utf-8'))['agent_config']
        budget_fields = {'model_context_tokens':'MODEL_CONTEXT_TOKENS',
            'model_max_input_tokens':'MODEL_MAX_INPUT_TOKENS','model_max_output_tokens':'MODEL_MAX_OUTPUT_TOKENS',
            'max_tokens':'MAX_TOKENS','publication_soft_tokens':'PUBLICATION_SOFT_TOKENS','token_threshold':'TOKEN_THRESHOLD'}
        os.environ.update({env:str(frozen[key]) for key,env in budget_fields.items()})
    if args.matrix_scenario:
        from scripts.testing.run_p08_real_matrix import _write_fixtures as write_matrix_fixtures
        fixtures = run_dir/'original-inputs'
        fixtures.mkdir()
        write_matrix_fixtures(fixtures)
    else:
        _write_fixtures(run_dir)
        _seed_legacy_confirmation_fixture()
    if args.optional_png_unavailable:
        from plotly.graph_objects import Figure
        def unavailable_png(*args, **kwargs):
            raise OSError('Explicit offline optional PNG unavailable; actual HTML is required')
        Figure.to_image = unavailable_png
    trace = RunTrace(run_dir)
    trace.append("server_start", provider_enabled=False, port=args.port,
                 matrix_scenario=args.matrix_scenario, optional_png_unavailable=args.optional_png_unavailable,
                 reuse_data=str(args.reuse_data.resolve()) if args.reuse_data else None)

    # Belt-and-braces: a default client or accidental direct LiteLLM call fails
    # closed and leaves an auditable trace rather than touching a Provider.
    import data_agent.llm.client as llm_client

    def forbidden_completion(*_args: Any, **_kwargs: Any):
        trace.append("forbidden_provider_transport")
        raise RuntimeError("P7 browser rehearsal forbids Provider transport")

    llm_client.completion = forbidden_completion

    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from data_agent.agent.loop import AgentLoop

    # Deterministically exercise the normal Web/SSE persistence-failure
    # branch. The failure is restricted to an explicit B06 test marker; the
    # browser must receive the production fail-closed ``unknown`` terminal,
    # never a completed turn or a durable final answer.
    original_auto_save = AgentLoop._auto_save

    def p7_auto_save_with_failure(loop, *save_args, **save_kwargs):
        if any(
            "【B06-SAVE】" in str(message.get("content") or "")
            for message in getattr(loop, "messages", [])
            if isinstance(message, dict) and message.get("role") == "user"
        ):
            trace.append("injected_save_failure", session_id=loop.session_id)
            raise OSError("P7 injected session save failure")
        return original_auto_save(loop, *save_args, **save_kwargs)

    AgentLoop._auto_save = p7_auto_save_with_failure

    # Observe before the ordinary Web layer sanitizes private error detail.
    # Yield every original event unchanged and retain the real error/terminal;
    # an arbitrary early failure cannot stand in for the named guard/budget.
    original_stream_turn = AgentLoop.stream_turn

    def p7_observe_stream_turn(loop, *args, **kwargs):
        def observe_budget(phase,event=None):
            state=getattr(loop.context,'turn_state',None)
            budget=getattr(state,'budget',None)
            payload={'phase':phase,'turn_id':getattr(loop,'_publication_turn_id',None),
                'tool_call_id':event.get('tool_call_id') if isinstance(event,dict) else None,
                'state_available':state is not None,'budget_available':budget is not None,
                'event_data':deepcopy(event) if isinstance(event,dict) else None}
            if state is not None and budget is not None:
                payload.update(state_object_id=id(state),budget_object_id=id(budget),
                    profile=budget.profile,max_tool_calls=budget.max_tool_calls,
                    max_fallback_calls=budget.max_fallback_calls,
                    tool_calls=state.tool_calls,fallback_calls=state.fallback_calls,
                    chart_calls=state.chart_calls,llm_rounds=state.llm_rounds,
                    started_at=state.started_at,call_order=deepcopy(state._call_order),
                    last_call_key=state._last_call_key,
                    tool_receipt_ids=deepcopy(state.tool_receipt_ids),
                    budget_policy_origin=getattr(state,'_budget_policy_origin',None))
            trace.append('actual_turn_budget_state',session_id=loop.session_id,**payload)
        first_main=False
        try:
            for event in original_stream_turn(loop, *args, **kwargs):
                if n2_replay:
                    trace.append('n2_stream_event',session_id=loop.session_id,event_data=deepcopy(event))
                if isinstance(event,dict):
                    if event.get('type')=='llm_call_start' and event.get('purpose')=='main' and not first_main:
                        # _model_round emits main only after the original C14
                        # owner applies its choice to this real execution state.
                        first_main=True
                        observe_budget('after_authorization_before_first_main',event)
                    if (event.get('type')=='tool_issue'
                            and event.get('issue',{}).get('code')=='tool_calls'):
                        observe_budget('actual_tool_calls_guard',event)
                    if event.get('type') in {'error','turn_end'}:
                        trace.append('raw_loop_event',session_id=loop.session_id,event_data=deepcopy(event))
                yield event
        finally:
            if first_main:observe_budget('stream_exit')

    AgentLoop.stream_turn = p7_observe_stream_turn

    # Bind the remaining lazy quality judge to the same fixed transport.
    import data_agent.agent.quality_judge as quality_judge

    # Explicit fixed-input authors in both actual service modes.
    quality_judge._judge_client = ScriptedClient(trace,authorization_oracle=G3_NATIVE_AUTHORIZATION_ORACLE)
    app = create_app()
    if args.matrix_scenario:
        from data_agent.llm.client import LLMClient, _request_purpose
        from data_agent.llm.request_policy import ONE_SHOT
        from tests.test_unknown_first_answer_review import _sdk_transport
        if args.matrix_scenario in {'M01','M02','M03'}:
            from tests.support.n2_browser_author import N2BrowserAuthor
            transport = _sdk_transport(N2BrowserAuthor(trace, terminal_probe=args.n2_terminal_probe))
        elif args.matrix_scenario == 'M04':
            from tests.test_native_source_catalog import original_m04_model
            author = original_m04_model(trace)
            author.prefix_used = True
            transport = _sdk_transport(author)
        elif args.matrix_scenario == 'M05':
            from tests.support.m05_transport import M05Transport, _original_prompts
            transport = M05Transport(trace=trace, original_calculation=_original_prompts()[0])
        else:
            from tests.support.n2_browser_author import M06MatrixAuthor
            transport = _sdk_transport(M06MatrixAuthor(trace))
        def capture_matrix(**request):
            purpose = _request_purpose.get()
            trace.append('actual_sdk_request', purpose=purpose, provider_calls=0,
                         request={k:v for k,v in request.items() if k not in {'api_key','api_base'}})
            return transport(**request)
        limit = 65536 if args.matrix_scenario in {'M01','M02','M03','M04'} else 4096
        client = LLMClient(model_id='private/'+args.matrix_scenario.lower()+'-offline', max_tokens=limit,
                           transport=capture_matrix, request_policy=ONE_SHOT)
        app.config['agent_manager'] = AgentManager(client_factory=lambda **_:client,
                                                  auxiliary_client_factory=client.for_purpose)
        from data_agent.config import get_config
        import hashlib
        config = get_config().model_dump(mode='json')
        config_digest = hashlib.sha256(json.dumps(config,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()
        public_config = {key:('<redacted>' if key in {'api_key','auxiliary_api_key'} else value)
                         for key,value in config.items()}
        (run_dir/'runtime-profile.json').write_text(json.dumps({'runtime_config':public_config,
            'runtime_config_sha256':config_digest,'scenario':args.matrix_scenario,'provider_enabled':False,
            'client_model':client.model_id,'client_max_tokens':limit,
            'optional_png_unavailable':args.optional_png_unavailable},ensure_ascii=False,indent=2),encoding='utf-8')
    elif args.model_replay == "m05-prefix":
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from tests.support.m05_transport import M05Transport, _original_prompts
        from data_agent.llm.client import LLMClient
        from data_agent.llm.request_policy import ONE_SHOT
        preview_observed = threading.Event()
        def before_final():
            trace.append("preview_checkpoint", model_replay="m05-prefix")
            # Controlled local test barrier, excluded from performance claims.
            if not preview_observed.wait(120):
                raise RuntimeError("Browser preview checkpoint was not released")
        replay = M05Transport(before_final=before_final, trace=trace, original_calculation=_original_prompts()[0])
        client = LLMClient(model_id="private/m05-offline", max_tokens=4096,
                           transport=replay, request_policy=ONE_SHOT)
        app.config["agent_manager"] = AgentManager(client_factory=lambda **_: client,
            auxiliary_client_factory=lambda: client.for_purpose())
        @app.post("/__p7__/preview-observed")
        def p7_preview_observed():
            preview_observed.set()
            return {"ok": True, "provider_enabled": False}
    elif args.model_replay == 'm06-matrix':
        from tests.support.n2_browser_author import M06MatrixAuthor
        from data_agent.llm.client import LLMClient
        from data_agent.llm.request_policy import ONE_SHOT
        from tests.test_unknown_first_answer_review import _sdk_transport
        from scripts.testing.run_p08_real_matrix import _write_fixtures as write_matrix_fixtures

        fixtures = run_dir / 'original-inputs'
        fixtures.mkdir()
        write_matrix_fixtures(fixtures)
        client = LLMClient(model_id='private/m06-offline', max_tokens=4096,
                           transport=_sdk_transport(M06MatrixAuthor(trace)), request_policy=ONE_SHOT)
        app.config['agent_manager'] = AgentManager(client_factory=lambda **_: client,
            auxiliary_client_factory=client.for_purpose)
    elif args.model_replay == 'n2-composition':
        from tests.support.n2_browser_author import N2BrowserAuthor
        from data_agent.llm.client import LLMClient, _request_purpose
        from data_agent.llm.request_policy import ONE_SHOT
        from tests.test_unknown_first_answer_review import _sdk_transport

        def n2_client(**_):
            scripted = _sdk_transport(N2BrowserAuthor(trace, terminal_probe=args.n2_terminal_probe))

            def capture(**request):
                trace.append('n2_actual_sdk_request', purpose=_request_purpose.get(),
                             request={k: v for k, v in request.items() if k not in {'api_key', 'api_base'}},
                             provider_calls=0)
                return scripted(**request)

            return LLMClient(transport=capture, request_policy=ONE_SHOT)

        app.config['agent_manager'] = AgentManager(client_factory=n2_client, auxiliary_client_factory=n2_client)
    else:
        app.config["agent_manager"] = AgentManager(
            client_factory=lambda **_: ScriptedClient(trace,authorization_oracle=G3_NATIVE_AUTHORIZATION_ORACLE),
            auxiliary_client_factory=lambda: ScriptedClient(trace,authorization_oracle=G3_NATIVE_AUTHORIZATION_ORACLE),
        )

    @app.get("/__p7__/health")
    def p7_health():
        from data_agent.agent import loop
        from data_agent.web import app as web_app
        return {"ok": True, "provider_enabled": False, "run_dir": str(run_dir),
                "matrix_scenario": args.matrix_scenario,
                "data_root": str(args.reuse_data.resolve() if args.reuse_data else run_dir),
                "source": {"agent_loop": loop.__file__, "web_app": web_app.__file__}}

    @app.get("/__p7__/trace")
    def p7_trace():
        return app.response_class(trace.path.read_text(encoding="utf-8"), mimetype="application/x-ndjson")

    app.run(host="127.0.0.1", port=args.port, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
