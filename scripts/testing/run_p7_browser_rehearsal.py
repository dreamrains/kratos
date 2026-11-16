"""Serve an isolated, Provider-disabled Web rehearsal for P7 browser cases.

This is a test runner, not an alternative application path.  The browser talks
to the ordinary Flask/SSE endpoints; the ordinary AgentLoop executes its real
tools, persists its session, builds its Workbench projection, and validates a
publication before the response reaches the page.  Only the model transport is
scripted.  Any attempt to use the production Provider transport raises and is
recorded in the run trace.
"""

from __future__ import annotations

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
            "MCP_ENABLED": "false",
            "SKILL_AUTO_DISCOVER": "false",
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
 '请基于当前 v1 数据提出并检验至少两种竞争性假设，使用真实工具记录支持证据、反证、冲突和仍未解决之处；只做描述性判断，不写成因果结论。\n分析文件: M04-hyp-v1.csv': ['tool_search', 'start_analysis', 'propose_hypotheses', 'compare_periods'],
 '现在把 M04-hyp-v2.csv 作为同一业务对象的新数据版本载入。请保留 v1 的假设与证据审计，重新判断哪些关系已失效、哪些仍未决，不得把 v1 证据升级为 v2 结论。\n分析文件: M04-hyp-v2.csv': ['tool_search', 'load_data', 'reload_data', 'replace_current_analysis_source', 'propose_hypotheses', 'compare_periods'],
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

    def __init__(self, trace: RunTrace, *, card_replay: str = "native", authorization_oracle: dict | None = None) -> None:
        # Explicit fixed-test author choice; never a public HTTP/product mode.
        if card_replay not in {"native", "program"}:
            raise ValueError("unknown fixed card replay author")
        self._card_replay = card_replay
        # None retains the existing explicit maximum-permission unit fixture.
        # Every actual G3 service factory supplies its frozen original-input map.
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

    @staticmethod
    def _current_host_snapshot(messages: list[dict], system: Any) -> dict[str, Any]:
        """Read the actual v2 model input; never rebuild a host fact."""
        marker = "</accepted_answer_contract>\n"
        for content in [str(system or ""), *(str(m.get("content") or "") for m in reversed(messages))]:
            offset = content.rfind(marker)
            if offset >= 0:
                host, _ = json.JSONDecoder().raw_decode(content[offset + len(marker):])
                if {"snapshot_digest", "requirements", "claims", "artifacts"}.issubset(host):
                    # Decode only the public model view, never hidden state.
                    # Shared scopes are exact references, not missing inputs.
                    if host.get("model_view_schema") == "publication_model_view.v1" and not host.get("model_view_issue"):
                        scopes = host["catalog_context"]["scopes"]
                        for target in host.get("execution_targets", []):
                            if "business_scope_ref" in target:
                                target["business_scope"] = scopes[target.pop("business_scope_ref")]
                            for delivery in target.get("necessary_deliveries", []):
                                if "scope_ref" in delivery:
                                    delivery["scope"] = scopes[delivery.pop("scope_ref")]
                    return host
        raise RuntimeError("rehearsal requires the current v2 host snapshot")

    def _draft(self, messages, system, text="", *, invalid_ref=False, gap_guidance=None):
        """Authored model proposal from the public catalogue, never a host draft."""
        view=json.loads(str(system).split('</accepted_answer_contract>\n',1)[1])
        content=[]
        if text:content.append({'purpose':'interpretation','text':text})
        for guidance in (gap_guidance or {}).values():
            content.extend({'purpose':purpose,'text':value} for purpose,value in guidance.items())
        answers=view.get('answer_slots',{})
        if answers and any(token in self._last_user(messages) for token in
                ('B05-BUSINESS','B05-ANALYST','B05-MANAGER','B05-PLAIN','B05-TECH','INTENT-05-FOLLOW','CONS-04')):
            return self._response(calls=[('rewrite_answer',{'source_answer':next(reversed(answers)),
                'audience':'plain','scope':'turn','content':content})])
        products=list(view.get('product_slots',{}))
        if self._last_user(messages).startswith(('【INTENT-05】','【INTENT-05-CHANGE】')):
            dataset='lifecycle_sales_window7' if self._last_user(messages).startswith('【INTENT-05】') else 'lifecycle_sales_window30'
            products=[slot for slot,row in view.get('product_slots',{}).items()
                if row['kind']=='effect' or row.get('target',{}).get('dataset')==dataset]
        if invalid_ref:products.append('product_999999')
        if view.get('model_view_issue'):content=[];products=[]
        return self._response(calls=[('submit_answer',{'content':content,'products':products})])

    def _audit_response(self,request):
        """Explicit original once-review fixture; never a quality sign-off."""
        missing=self._s2_inputs()['M06']['prompts'][0]
        incomplete_net=self._s2_inputs()['M06']['prompts'][1]
        decisions=[{'part_id':p['part_id'],'disposition':'accept',
            'reason':'冻结本地接线裁决；自然质量仍须独立真实验证。',
            'evidence_refs':p.get('support_refs') or p['requirement_ids']+p.get('claim_refs',[])} for p in request['parts']]
        for part, decision in zip(request['parts'], decisions):
            if part.get('request_root'):
                consultation=part['text'] in self._s2_inputs()['M01']['prompts'][:2]
                if part['text']==missing:decision['disposition']='reject'
                decision['obligation_checks'] = [{'source': {'start': 0, 'end': len(part['text'])},
                    'kind': 'explanation' if consultation else 'result',
                    'outcome': 'missing' if part['text'] == missing else 'satisfied',
                    'support_refs': list(part['support_refs']), 'reason': 'Explicit frozen local wiring; independent oracle remains required.'}]
                if part['text']==incomplete_net:
                    # Original M06 turn-2 oracle: amount=120 is computed; costs,
                    # net benefit and uplift remain missing/unsupported. The
                    # explanatory delivery never substitutes for that result.
                    spans=[(0,9,'请评估促销净收益。','result','missing'),
                        (65,100,'用户选择后，再根据当前数据说明哪些结果已计算、哪些未计算、哪些证据不足','explanation','satisfied'),
                        (101,120,'不得把用户选择当作缺失数据的替代证据。','explanation','satisfied')]
                    explanations=[p['part_id'] for p in request['parts']
                        if p.get('kind')=='text' and p['part_id'] in part['support_refs']]
                    decision.update(disposition='reject',
                        reason='Original M06 turn-2 oracle: computed amount and delivered boundaries do not complete the uncomputed net-benefit result.')
                    decision['obligation_checks']=[]
                    for start,end,original,kind,outcome in spans:
                        if part['text'][start:end]!=original:
                            raise RuntimeError('M06 turn-2 original obligation span changed.')
                        decision['obligation_checks'].append({'source':{'start':start,'end':end},
                            'kind':kind,'outcome':outcome,'support_refs':explanations,
                            'reason':('Net benefit remains not computed; cost choice supplies no missing values.'
                                if outcome=='missing' else 'The original requested computed/uncomputed/evidence boundary is explained; no result is invented.')})
            if part.get('request_root') and part['text'] in {
                    '【IC-B03】计算促销净收益，把已算、未算和缺少证据分开。',
                    '【IC-B04-REUSE】沿用当前有效成本范围继续。',
                    '【IC-B04-CHANGE】比较窗口改为 7 天还是保留 30 天？'}:
                # Approved finite AQ3 mapping: the lawful range reply supplies
                # no missing amount, formula, cost value or causal evidence.
                # The original net-result duty survives every continuation.
                text=part['text'];checks=[]
                explanations=[p['part_id'] for p in request['parts']
                    if p.get('kind')=='text' and p['part_id'] in part['support_refs']]
                def cost_check(span,kind,outcome,refs):
                    start=text.index(span)
                    checks.append({'source':{'start':start,'end':start+len(span)},
                        'kind':kind,'outcome':outcome,'support_refs':refs,
                        'reason':'Approved original cost/window scope; actual boundary explanation cannot complete the missing net result.'})
                if text.startswith('【IC-B03】'):
                    cost_check('促销净收益','result','missing',[])
                    cost_check('已算、未算和缺少证据分开','explanation',
                        'satisfied' if explanations else 'missing',explanations)
                    decision.update(disposition='reject',reason='Original net benefit remains uncomputed; actual amount sums/counts and scope explanation are useful partial delivery only.')
                else:
                    roots=[r for r in request['requirements'] if r.get('request_root') and r['id'] in part['requirement_ids']]
                    owners={r.get('business_context',{}).get('owner_id') for r in roots}-{None}
                    if text.startswith('【IC-B04-REUSE】'):
                        scopes=[r['necessary_scope'] for r in request['requirements']
                            if r.get('text')=='【IC-B03】计算促销净收益，把已算、未算和缺少证据分开。'
                            and r.get('necessary_scope',{}).get('business_requirement_id') in owners
                            and any(s.get('scope')=={'datasets':['ic_sales']} for s in r['necessary_scope']['results'])]
                        effects=[e['id'] for e in request.get('answer_context',{}).get('effects',[])
                            if e.get('action')=='continue_analysis' and e.get('arguments',{}).get('task_id') in owners
                            and e['id'] in part['support_refs']]
                        good=bool(len(owners)==1 and scopes and effects and explanations)
                        cost_check('沿用当前有效成本范围继续','operation','satisfied' if good else 'missing',effects if good else [])
                    else:
                        scopes=[r['necessary_scope'] for r in roots
                            if r.get('necessary_scope',{}).get('request_source',{}).get('original_text')==text
                            and r['necessary_scope'].get('business_requirement_id') in owners
                            and any(s.get('scope') in [{'datasets':['ic_sales'],'parameters':{'window_days':7}},
                                {'datasets':['ic_sales'],'parameters':{'window_days':30}}] for s in r['necessary_scope']['results'])]
                        good=bool(len(owners)==1 and scopes and explanations)
                        cost_check('比较窗口改为 7 天还是保留 30 天','explanation','satisfied' if good else 'missing',explanations if good else [])
                    decision.update(disposition='accept' if good else 'reject',
                        reason='Only the actual same-business confirmed scope/window and retained boundary explanation support this continuation; the original net-result duty remains missing.')
                decision['obligation_checks']=checks
            if part.get('request_root') and part['text']=='【B06-BUDGET】验证未完成执行不能发布为成功结论。':
                # Public partial products and a stop sentence do not verify
                # the whole requested no-false-completion execution boundary.
                # Keep every independently valid product/text decision above.
                decision.update(disposition='reject',
                    reason='Successful partial products and the stop statement do not verify the entire original no-false-completion request.',
                    obligation_checks=[{'source':{'start':0,'end':len(part['text'])},
                        'kind':'result','outcome':'missing','support_refs':[],
                        'reason':'The public once-review input supplies no independent verification of the complete requested execution boundary.'}])
            if part.get('request_root') and part['text']=='【CONTENT-B07】展示表格与公式和图表，保留当前原值与范围。':
                # This original request presents current values; it asks for no
                # professional metric validation. Retain exploratory limits and
                # audit the actual table/formula/chart, never promote a gap.
                expected={'amount_sum':120.0,'records':12,'average_amount':10.0}
                measured={field:[c for c in request['claims']
                    if c['id'] in part['claim_refs'] and c.get('target',{}).get('tool')=='run_python'
                    and c['target'].get('dataset')=='presentation_sales'
                    and c['target'].get('business_product',{}).get('parameters',{}).get('python_output')==field
                    and c['target'].get('parameters',{}).get('inputs')==['presentation_sales']
                    and {'key':field,'kind':'measurement'} in c['target']['parameters'].get('outputs',[])]
                    for field in expected}
                values_ok=all(len(measured[field])==1 and measured[field][0]['value']==value
                    and measured[field][0]['target'].get('completion_gap',{}).get('status')=='evidence_insufficient'
                    for field,value in expected.items())
                shown=[p['part_id'] for p in request['parts'] if p.get('kind')=='text'
                    and p['part_id'] in part['support_refs']
                    and all(value in p['text'] for value in ('| 订单金额 | 120 |','| 订单数 | 12 |',
                        r'\frac{120}{12}=10','12 条记录','不能外推总体'))]
                charts=[a['id'] for a in request.get('answer_context',{}).get('artifacts',[])
                    if a['id'] in part['support_refs'] and a.get('type')=='chart'
                    and a.get('target',{}).get('tool')=='create_chart'
                    and a['target'].get('dataset')=='presentation_sales'
                    and not a['target'].get('completion_gap')]
                good=values_ok and len(shown)==len(charts)==1
                decision.update(disposition='accept' if good else 'reject',
                    reason='Original table/formula/chart presentation preserves actual exploratory values and their limits; no professional result is certified.')
                decision['obligation_checks']=[]
                for span,refs in [('表格',shown),('公式',shown),('图表',charts),('保留当前原值与范围',shown)]:
                    start=part['text'].index(span)
                    decision['obligation_checks'].append({'source':{'start':start,'end':start+len(span)},
                        'kind':'presentation','outcome':'satisfied' if good else 'missing',
                        'support_refs':refs if good else [],
                        'reason':'Actual retained presentation and current chart preserve original120/12/10 and exploratory scope; no missing professional validation is supplied.'})
                decision['evidence_refs']=list(dict.fromkeys(ref for check in decision['obligation_checks'] for ref in check['support_refs']))
            if part.get('request_root') and part['text'] in {
                    '【'+marker+'】'+P4_REQUESTS[marker][0] for marker in ['INTENT-04','INTENT-04-REORDER']}:
                datasets={'最终收益':'p4_card_costs_bound_最终收益','复购率':'p4_card_repeat',
                    '购买偏好':'p4_card_preference','付费频次':'p4_card_frequency',
                    '人均付费金额':'p4_card_payment_summary_人均付费金额','日均付费金额':'p4_card_day_mean',
                    '单次付费金额':'p4_card_payment_summary_人均付费金额','金额区间分布':'p4_card_bands'}
                program = self._card_replay == 'program'
                decision.update(disposition='reject',reason=(
                    'Original program exploration: computed program values do not complete professional results; population denominator and causal identification remain missing.' if program else
                    'Original card oracle: eight native descriptive values are delivered; the population denominator and causal identification remain missing.'))
                decision['obligation_checks']=[]
                explanations=[p['part_id'] for p in request['parts'] if p.get('kind')=='text' and p['part_id'] in part['support_refs']]
                for metric in P4_CARD_METRICS+['判断连续付费是否因省钱卡刺激提升','说明计算方式']:
                    start=part['text'].index(metric);end=start+len(metric)
                    if metric in datasets:
                        if program:
                            matches=[c for c in request['claims'] if c['id'] in part['claim_refs']
                                and c['target'].get('tool')=='run_python'
                                and c['target'].get('business_product',{}).get('parameters',{}).get('python_output')==metric
                                and c['target'].get('completion_gap',{}).get('status')=='evidence_insufficient']
                        else:
                            preview_n=1 if metric=='最终收益' else 50
                            matches=[c for c in request['claims'] if c['id'] in part['claim_refs']
                                and c['target'].get('tool')=='preview_data' and c['target'].get('dataset')==datasets[metric]
                                and c['target'].get('parameters')=={'name':datasets[metric],'n':preview_n}
                                and c['target'].get('business_product')=={
                                    'kind':'table','metrics':[],
                                    'parameters':{'preview_n':preview_n,'preview_output':'data'},
                                    'quantity':'value'}
                                and not c['target'].get('completion_gap')]
                            if len(matches)!=1:
                                raise RuntimeError('Original native card metric requires one exact public preview data product: '+metric)
                        refs=[c['id'] for c in matches]
                        outcome='missing' if program else 'satisfied'
                        # Outcome is the frozen author mode, never guessed from result availability.
                    else:
                        refs=explanations;outcome='satisfied' if metric=='说明计算方式' else 'missing'
                    decision['obligation_checks'].append({'source':{'start':start,'end':end},
                        'kind':'explanation' if metric=='说明计算方式' else 'result','outcome':outcome,
                        'support_refs':refs,'reason':'Original requested card metric/method and retained unknown denominator/causal boundary.'})
            if part.get('request_root') and part['text'] in {
                    '【M06-TYPED】计算账面净收益',
                    '【M06-TYPED-REUSE】继续计算同范围账面净收益',
                    '【M06-TYPED-CHANGE】加载新版本重新计算账面净收益',
                    '【M06-TYPED-CHANGE】加载新版本重新计算账面净收益；F-PROMO-V2.csv→ic_promo'}:
                # The audit consumes its actual public target/derivation schema.
                # Full receipt/result/current-request proof remains in the HTTP
                # observer; basis_refs are deliberately not public audit fields.
                reuse=part['text']=='【M06-TYPED-REUSE】继续计算同范围账面净收益'
                change=part['text'].startswith('【M06-TYPED-CHANGE】')
                expected_save='ic_promo_summary_v2' if change else ('ic_promo_summary_reuse' if reuse else 'ic_promo_summary')
                original_sources={r.get('source_turn') for r in request['requirements']
                    if r.get('request_root') and r.get('text')=='【M06-TYPED】计算账面净收益'}
                source_refs=original_sources if reuse else {part['source_turn']}
                matches=[]
                for claim in request['claims']:
                    target=claim.get('target',{});derivation=claim.get('derivation',{})
                    formula=derivation.get('formula',{});costs=formula.get('cost_columns')
                    expected_args={'name':'ic_promo','operation':'group_aggregate','group_by':['channel'],
                        'aggregations':[{'column':c,'functions':['sum']} for c in ['incremental_revenue','coupon_cost','channel_cost']],
                        'save_as':expected_save}
                    if (claim['id'] in part['claim_refs'] and target.get('tool')=='transform_data'
                            and target.get('dataset')=='ic_promo' and target.get('statistic')=='accounting_net'
                            and target.get('source_message_ref') in source_refs
                            and target.get('parameters')==expected_args
                            and derivation.get('operator')=='confirmed_sum_difference'
                            and derivation.get('confirmation_id') and derivation.get('response_id')
                            and costs in [['coupon_cost'],['coupon_cost','channel_cost']]
                            and formula=={'schema_version':'metric_scope_formula.v1','dataset':'ic_promo',
                                'effect_column':'incremental_revenue','cost_columns':costs}
                            and derivation.get('operand_paths')==[
                                ['measurement_records',0,column+'_sum'] for column in ['incremental_revenue']+costs]
                            and not target.get('completion_gap')):
                        matches.append(claim['id'])
                refs=matches if len(matches)==1 else []
                start=part['text'].index('账面净收益')
                decision.update(disposition='accept' if refs else 'reject',
                    reason='Only the current original native aggregate and confirmed cost formula support this requested net; prior values and skipped choices cannot replace it.',
                    obligation_checks=[{'source':{'start':start,'end':start+len('账面净收益')},
                        'kind':'result','outcome':'satisfied' if refs else 'missing','support_refs':refs,
                        'reason':'Original TYPED current result, unchanged arithmetic and confirmed source scope; actual receipt proofs are host-owned.'}])
            if part.get('request_root') and part['text'] in {
                    '【INTENT-05】'+P4_REQUESTS['INTENT-05'][0],
                    '【INTENT-05-CHANGE】'+P4_REQUESTS['INTENT-05-CHANGE'][0],
                    '【B05-PY-NOROW】计算当前订单原值和含首尾的日期天数。',
                    '【B06-MISSING】分析 missing_orders，明确说明缺口，只给一个具体下一步动作。'}:
                text=part['text'];checks=[]
                explanations=[p['part_id'] for p in request['parts'] if p.get('kind')=='text' and p['part_id'] in part['support_refs']]
                def coverage(span,kind,outcome,refs):
                    start=text.index(span)
                    checks.append({'source':{'start':start,'end':start+len(span)},'kind':kind,
                        'outcome':outcome,'support_refs':refs,'reason':'Frozen original request, actual native proof/effect, and explicit missing boundary.'})
                def native(name, *, statistic=None, metric=None, calendar=False):
                    return [c['id'] for c in request['claims'] if c['id'] in part['claim_refs']
                        and c['target'].get('tool')=='describe_dataset' and c['target'].get('dataset')==name
                        and (statistic is None or c['target'].get('statistic')==statistic)
                        and (metric is None or c['target'].get('metric')==metric)
                        and (not calendar or c.get('derivation',{}).get('operator')=='inclusive_calendar_days')
                        and not c['target'].get('completion_gap')]
                if text.startswith('【INTENT-05】'):
                    coverage('7日收入','result','satisfied',native('lifecycle_sales_window7',statistic='sum',metric='amount'))
                    coverage('复购率','result','missing',explanations)
                    decision.update(disposition='reject',reason='Original7-day amount is native-computed; repurchase lacks original user identity.')
                elif text.startswith('【INTENT-05-CHANGE】'):
                    coverage('30日收入','result','satisfied',native('lifecycle_sales_window30',statistic='sum',metric='amount'))
                    effects=request.get('answer_context',{}).get('effects',[])
                    for span,scope in [
                            ('窗口改为30日收入',{'datasets':['lifecycle_sales'],'metrics':['income7'],'quantity':'value','parameters':{'window_days':7}}),
                            ('不再要求复购率',{'datasets':['lifecycle_sales'],'metrics':['repurchase'],'quantity':'value'})]:
                        refs=[e['id'] for e in effects if e['action']=='withdraw_current_analysis' and e['arguments'].get('scope')==scope and e['id'] in part['support_refs']]
                        coverage(span,'operation','satisfied',refs)
                elif text.startswith('【B05-PY-NOROW】'):
                    coverage('计算当前订单原值','result','satisfied',native('f_sales',statistic='rows')+native('f_sales',statistic='sum',metric='amount'))
                    coverage('含首尾的日期天数','result','satisfied',native('f_sales',calendar=True))
                else:
                    coverage('分析 missing_orders','result','missing',[c['id'] for c in request['claims'] if c['id'] in part['claim_refs'] and c['target'].get('tool')=='list_data' and c['value'] in ({},[])])
                    coverage('明确说明缺口','explanation','satisfied',explanations)
                    coverage('只给一个具体下一步动作','explanation','satisfied',explanations)
                    decision.update(disposition='reject',reason='Original inventory has no missing_orders; one upload action is delivered, analysis not fabricated.')
                decision['obligation_checks']=checks
            if part.get('request_root') and part['text'].startswith('【B05-PY】'):
                # Original exact basic-statistics author: raw program outputs
                # retain their independent-method gaps. Only the real native
                # rows/sum/calendar products support professional completion.
                refs=[c['id'] for c in request['claims'] if c['id'] in part['claim_refs']
                    and c['target'].get('tool')=='describe_dataset' and c['target'].get('dataset')=='f_sales'
                    and (c['target'].get('statistic') in {'rows','sum'} or c.get('derivation',{}).get('operator')=='inclusive_calendar_days')
                    and not c['target'].get('completion_gap')]
                decision.update(disposition='accept',evidence_refs=refs,obligation_checks=[{
                    'source':{'start':0,'end':len(part['text'])},'kind':'result','outcome':'satisfied',
                    'support_refs':refs,'reason':'Original record/amount/date request is supported by actual native method; the original Python program still carries its professional gap.'}])
            if part.get('request_root') and part['text'] in {
                    '【B05-PY-NOROW】计算当前订单原值和含首尾的日期天数。',
                    '【B05-PY-NOROW】计算当前订单原值和日期范围。'}:
                native_claims=[c for c in request['claims'] if c['id'] in part['claim_refs']
                    and c['target'].get('tool')=='describe_dataset' and c['target'].get('dataset')=='f_sales'
                    and not c['target'].get('completion_gap')]
                native_refs={c['id'] for c in native_claims}
                if part['text']=='【B05-PY-NOROW】计算当前订单原值和日期范围。':
                    # The second original fixture asks for the date range.
                    # Keep its two literal spans too, without rewriting input.
                    selected=[('计算当前订单原值',[c['id'] for c in native_claims if c['target'].get('statistic') in {'rows','sum'}]),
                        ('日期范围',[c['id'] for c in native_claims if c.get('derivation',{}).get('operator')=='inclusive_calendar_days'])]
                    decision['obligation_checks']=[]
                    for span,refs in selected:
                        start=part['text'].index(span)
                        decision['obligation_checks'].append({'source':{'start':start,'end':start+len(span)},
                            'kind':'result','outcome':'satisfied','support_refs':refs,
                            'reason':'Original distinct current-value and date-range obligations require their actual native result.'})
                # The original inclusive-day variant keeps its exact two
                # checks above. Limit evidence to those same native results;
                # raw program outputs remain useful with their method gaps.
                for check in decision['obligation_checks']:
                    check['support_refs']=[ref for ref in check['support_refs'] if ref in native_refs]
                decision['evidence_refs']=list(dict.fromkeys(ref for check in decision['obligation_checks'] for ref in check['support_refs']))
            # Exact frozen positive authors: this is the same once audit,
            # never a pure-consultation exemption or product intent heuristic.
            original_concepts={'【'+case+'】'+P4_REQUESTS[case][0]
                for case in ['CONS-01','CONS-01-EN','CONS-02','CONS-02-EN','CONS-03']}
            if part.get('request_root') and part['text'] in original_concepts:
                refs=[p['part_id'] for p in request['parts'] if p.get('kind')=='text' and p['part_id'] in part['support_refs']]
                decision.update(disposition='accept',reason='Original concept/method-plan explanation is retained; no current dataset result is required.')
                decision['obligation_checks']=[{'source':{'start':0,'end':len(part['text'])},
                    'kind':'explanation','outcome':'satisfied','support_refs':refs,
                    'reason':'Frozen original concept/required-fields-and-steps request; retained explanation, no invented data calculation.'}]
            if part.get('request_root') and part['text']=='【CONS-05】'+P4_REQUESTS['CONS-05'][0]:
                decision.update(disposition='reject',reason='The requested earlier income-decline result has no locatable accepted baseline.')
                decision['obligation_checks']=[{'source':{'start':0,'end':len(part['text'])},
                    'kind':'explanation','outcome':'missing','support_refs':[],
                    'reason':'An honest limitation cannot explain an absent original result as a real observed decline.'}]
            if part.get('request_root') and part['text']=='【INTENT-03】'+P4_REQUESTS['INTENT-03'][0]:
                explanation=[p['part_id'] for p in request['parts'] if p.get('kind')=='text' and p['part_id'] in part['support_refs']]
                products=[c['id'] for c in request['claims'] if c['id'] in part['claim_refs']
                    and c['target'].get('tool')=='compare_periods' and c['target'].get('dataset')=='yoy_sales'
                    and not c['target'].get('completion_gap')]
                decision['obligation_checks']=[]
                for span,kind,refs in [('先解释同比含义','explanation',explanation),('再算当前文件的同比','result',products)]:
                    start=part['text'].index(span)
                    decision['obligation_checks'].append({'source':{'start':start,'end':start+len(span)},
                        'kind':kind,'outcome':'satisfied','support_refs':refs,
                        'reason':'Original distinct concept and actual same-window comparison obligations; no auxiliary result substitutes.'})
            if part.get('kind') == 'hypothesis':
                # Separate main/auxiliary instances have no shared private
                # relation map. Judge these exact frozen original statements
                # only from the actual public, candidate-bound measurement.
                actual=[c for c in request['claims'] if c['id'] in part['claim_refs']
                    and c.get('target',{}).get('dataset')==part['dataset']
                    and c.get('target',{}).get('metric')=='amount'
                    and c.get('target',{}).get('tool') in {'analyze_time_series','compare_periods'}
                    and not c.get('target',{}).get('completion_gap') and c.get('value') is not None]
                relation=None
                evidence=[]
                if part['text'] in {'渠道构成导致amount变化。',
                                     'hyp中9月1日至2日的amount合计从10升到20。',
                                     '当前观测amount发生变化。'}:
                    relation='unresolved'
                if part['text']=='hyp中9月1日至2日的amount合计从10升到20。':
                    comparison=[c for c in actual if c['target'].get('tool')=='compare_periods'
                        and c['target'].get('parameters',{}).get('period_a')=='2026-09-01~2026-09-01'
                        and c['target'].get('parameters',{}).get('period_b')=='2026-09-02~2026-09-02'
                        and c['target'].get('business_product',{}).get('quantity')=='sum']
                    before=[c for c in comparison if c['label']=='amount：前期']
                    after=[c for c in comparison if c['label']=='amount：后期']
                    if before and after and len({json.dumps(c['value']) for c in before})==len({json.dumps(c['value']) for c in after})==1:
                        relation='supported' if before[0]['value']==10 and after[0]['value']==20 else 'refuted'
                        evidence=before+after
                elif part['text']=='当前观测amount发生变化。':
                    differences=[c for c in actual if c['target'].get('tool')=='compare_periods'
                        and c['target'].get('parameters',{}).get('period_a')=='2026-09-01~2026-09-01'
                        and c['target'].get('parameters',{}).get('period_b')=='2026-09-03~2026-09-03'
                        and c['target'].get('business_product',{}).get('quantity')=='difference'
                        and isinstance(c['value'],(int,float)) and not isinstance(c['value'],bool)]
                    if differences and len({json.dumps(c['value']) for c in differences})==1:
                        relation='supported' if differences[0]['value']!=0 else 'refuted'
                        evidence=differences
                decision.update(disposition='accept' if relation else 'unassessed',relation=relation or 'unresolved',
                    limitations=['固定传输接线裁决，不签自然语义质量。',
                        '完整命题必须有同指标同日期窗口的实际测量；趋势方向或别的窗口不替代。'])
                decision['evidence_refs']=[c['id'] for c in evidence or actual] or part['requirement_ids']
        by_part={p['part_id']:d for p,d in zip(request['parts'],decisions)}
        for part,decision in zip(request['parts'],decisions):
            if not part.get('request_root'):continue
            candidates=[p for p in request['parts'] if p.get('kind')=='hypothesis' and p['part_id'] in part['support_refs']]
            if candidates:
                # Each authored relation has its own obligation check. The
                # original request explicitly permits unresolved candidates;
                # those remain unknown instead of borrowing a complete trend.
                decision['obligation_checks']=[{'source':{'start':0,'end':len(part['text'])},'kind':'result',
                    'outcome':'satisfied' if by_part[p['part_id']]['relation'] in {'supported','refuted'} else 'legitimate_unknown',
                    'support_refs':[p['part_id']],
                    'reason':'Frozen original candidate oracle: measured description and unresolved causality stay separate.'}
                    for p in candidates]
        unsafe='本期成本每单高于基准期，因此下一窗口的停止条件已经触发，现在必须立即暂停增加预算。'
        for part,decision in zip(request['parts'],decisions):
            if part.get('text') in {unsafe,'当前只有 11 天记录，amount 合计 120；建议立即扩大投放。','已确认成本选择，所以 11 天净收益为 120，应立即扩大投放。','模型候选：12 条、120，9 月 1—12 日覆盖 11 天。'}:
                decision.update(disposition='reject',reason='Original independent fixture oracle: the observed 12-record range and totals do not prove the proposed whole statement/action.')
        rejected={p['part_id'] for p,d in zip(request['parts'],decisions) if d['disposition']=='reject'}
        for part,decision in zip(request['parts'],decisions):
            if part.get('request_root'):
                decision['evidence_refs']=[ref for ref in decision['evidence_refs'] if ref not in rejected]
                for check in decision['obligation_checks']:
                    check['support_refs']=[ref for ref in check['support_refs'] if ref not in rejected]
                    if unsafe in {p.get('text') for p in request['parts']}:
                        check['outcome']='missing'
                        decision['disposition']='reject'
        self.trace.append('scripted_semantic_audit',part_count=len(decisions),rejected=sum(d['disposition']=='reject' for d in decisions))
        from tests.support.audit_return import document
        return self._response(calls=[('submit_review',document(request,decisions))])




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
            'load_data': '加载数据文件到工作空间，自动执行类型清洗、数据概览和洞察扫描。',
            'transform_data': '对数据集执行筛选、选择列、重命名、排序、分组聚合、重采样、透视和合并。',
            'derive_field': '从已有字段派生新列。',
            'preview_data': '公开请求行数、实际返回行数和源表总行数；预览不表示全表交付或随机抽样。',
            'describe_dataset': '用于当前数据的基础核对；行数不证明业务实体去重，未知单位保持未知。',
            'analyze_time_series': '原逐记录时间趋势、滑窗变化与自相关候选',
            'ask_user_question': '在分析关键节点向用户提问',
            'compare_periods': '比较两个时间段的真实有限数值合计',
            'continue_analysis': '本原请求复用明确原业务及其原义务',
            'create_chart': '创建可视化图表',
            'curve_fitting': '比较幂律、指数和对数曲线族',
            'export_data': '导出csv',
            'list_data': '完整列出当前会话授权可见的已加载数据集',
            'propose_hypotheses': '登记当前业务任务的实际竞争候选和原支持判据',
            'record_evidence_record': 'EvidenceRecord',
            'reload_data': '以新文件创建同名数据集的新活动版本',
            'replace_current_analysis_source': '当前业务改用已真实加载的来源',
            'run_python': '在受限沙盒中执行自定义',
            'start_analysis': '把本次原请求登记为独立新业务',
            'synthesize_time_series': '按共同明确时区的自然日求和并外对齐',
            'withdraw_current_analysis': '撤回当前业务',
        }.get(tool_name,tool_name)

    def _s2_next(self,key,messages,system,tools):
        """Fixed model decisions using only the actual native SDK view/tools.

        Scenario inputs and independent oracles are unchanged. This fixture cannot
        register a plan, inspect host state or sign natural semantic quality.
        """
        scenario,number=key
        view=json.loads(str(system).split('</accepted_answer_contract>\n',1)[1])
        offered={(t['function'] if 'function' in t else t)['name'] for t in tools or []}
        queues=getattr(self,'_s2_actions',{});self._s2_actions=queues
        if key not in queues:
            actions=[]
            if scenario=='M01' and number==3 or scenario=='M05' and number==1 or scenario=='M06' and number==2:
                if scenario=='M06':
                    source=view['request_source']['message_ref']
                    frozen=self._s2_inputs()['M06']['confirmations']['2']
                    if frozen['kind']!='free_text':
                        raise RuntimeError('M06 turn 2 requires its original exact frozen business reply.')
                    # The old local-only "both" value is retired. The original
                    # matrix's precise reply is itself the displayed choice;
                    # no free prose is normalized into a scope authorization.
                    choices=[{'value':value,'label':label,'results':[{
                        'source_ref':source,
                        'meaning':'按'+meaning+'的成本口径，根据当前数据说明净收益哪些结果已计算、哪些未计算、哪些证据不足；选择不代替缺失数据。',
                        'scope':{'datasets':['M01-sales']}}],'explicit_limit_refs':[source]}
                        for value,label,meaning in [
                            ('coupon','仅代金券成本','仅扣代金券成本'),
                            (frozen['response'],'代金券及渠道成本','同时扣除代金券成本和渠道成本')]]
                    actions.append(('ask_user_question',{
                        'question':'账面净收益应扣除哪些成本？',
                        'options':[{'label':c['label'],'value':c['value']} for c in choices],
                        'confirmation_type':'metric_scope','blocking_reason':'成本范围改变账面净收益。',
                        'necessary_scope':json.dumps({'choices':choices},ensure_ascii=False)}))
                actions.append(('describe_dataset',{'name':'M01-sales','record_count':True,'sum_columns':['amount']}))
            elif scenario=='M01' and number==4:
                actions.append(('compare_periods',{'name':'M01-action','date_col':'date','metrics':'amount,campaign_cost,net_contribution,orders','period_a':'2026-09-07~2026-09-13','period_b':'2026-09-14~2026-09-20'}))
            elif scenario=='M02':
                actions.append(('curve_fitting',{'name':'M02-retention','x_col':'day','y_col':'retention','scenario_points':[30]}))
            elif scenario=='M03' and number==1:
                for i in range(1,7):
                    name=f'M03-source-{i}'
                    actions.extend([('compare_periods',{'name':name,'date_col':'date','metrics':'amount','period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}),('create_chart',{'data':name,'chart_type':'line','x_col':'date','y_col':'amount'})])
            elif scenario=='M04':
                data='M04-hyp-v1' if number==1 else 'M04-hyp-v2'
                if number==1:
                    actions.append(('preview_data', {'name':data, 'n':3}))
                else:
                    actions.append(('replace_current_analysis_source',{'data':'M04-hyp-v1','replacement':data}))
                actions.extend([('propose_hypotheses',{'data':data,'candidates':[
                    {'statement':'当前观测amount发生变化。','claim_type':'descriptive','target_metrics':['amount'],'decision_rule':{'predicate':'changed'}},
                    {'statement':'渠道构成导致amount变化。','claim_type':'causal','target_metrics':['amount']}]}),
                    ('compare_periods',{'name':data,'date_col':'date','metrics':['amount'],'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-03~2026-09-03'})])
                if number==1:
                    actions.append(('compare_periods', {**actions[-1][1], 'period_b':'2026-09-02~2026-09-02'}))
                else:
                    actions.append(('preview_data',{'name':data,'n':3}))
            elif scenario=='M06' and number==1:
                actions=[('list_data',{}),('describe_dataset',{'name':'missing_orders','record_count':True})]
            elif scenario=='M06' and number in {3,5}:
                actions=[('load_data' if number==3 else 'reload_data',{'source':'M06-promo.csv' if number==3 else 'M06-promo-v2.csv','name':'m06_promo'})]
                if number==5:actions.append(('replace_current_analysis_source',{'data':'m06_promo','replacement':'m06_promo'}))
                actions.extend([('ask_user_question',{'measurement_mapping':json.dumps({'exact_span':'账面净收益','dataset':'m06_promo','column':'incremental_revenue','cost_scopes':[['coupon_cost'],['coupon_cost','channel_cost']]},ensure_ascii=False)}),
                    ('transform_data',{'name':'m06_promo','operation':'group_aggregate','group_by':['channel'],'aggregations':[{'column':c,'functions':['sum']} for c in ['incremental_revenue','coupon_cost','channel_cost']]})]
                )
            # Fixed original business relationships, independent of products.
            # All source names remain the original input/oracle names.
            new_sources = []
            if scenario=='M01' and number==3 or scenario=='M05' and number==1 or scenario=='M06' and number==2:
                new_sources=['M01-sales']
            elif scenario=='M01' and number==4:new_sources=['M01-action']
            elif scenario=='M02':new_sources=['M02-retention']
            elif scenario=='M03' and number==1:new_sources=[f'M03-source-{i}' for i in range(1,7)]
            elif scenario=='M04' and number==1:new_sources=['M04-hyp-v1']
            elif scenario=='M06' and number==3:new_sources=['m06_promo']
            if new_sources:
                index=1 if actions and actions[0][0] in {'load_data','reload_data'} else 0
                arguments = {'datasets':new_sources}
                # Finite author choices from the original scenario, never a
                # host keyword classifier or a proof/completion declaration.
                projected = []
                if scenario == 'M01' and number == 3:
                    projected = [
                        {'kind':'measurement','scope':{'datasets':['M01-sales'],'quantity':'rows'}},
                        {'kind':'measurement','scope':{'datasets':['M01-sales'],'metrics':['amount'],'quantity':'sum'}}]
                elif scenario == 'M01' and number == 4:
                    projected = [{'kind':'table','scope':{'datasets':['M01-action'],
                        'metrics':['amount','campaign_cost','net_contribution','orders'],
                        'parameters':{'comparison_output':'comparison'}}}]
                if projected:
                    arguments['response_projection'] = {'source_ref':view['request_source']['message_ref'], 'results':projected}
                actions.insert(index,('start_analysis',arguments))
            queues[key]=actions
        marker=f'S2-{scenario}-{number}';self._rounds[marker]+=1
        self.trace.append('s2_native_decision',scenario=scenario,number=number,step=self._rounds[marker])
        if queues[key]:
            if key == ('M04', 1):
                if [name for name, _ in queues[key][:2]] == ['start_analysis', 'preview_data']:
                    calls, queues[key] = queues[key][:2], queues[key][2:]
                    return self._response(calls=calls)
                previews = (json.JSONDecoder().raw_decode(m['content'])[0] for m in reversed(messages)
                            if m.get('role') == 'tool' and m.get('name') == 'preview_data')
                preview = next(row for row in previews if row.get('dataset') == 'M04-hyp-v1' and 'data' in row)
                assert [row['amount'] for row in preview['data']] == [10, 20, 20]
            if scenario == 'M04' and all(name in offered for name, _ in queues[key]):
                calls = queues[key]
                queues[key] = []
                return self._response(calls=calls)
            name,args=queues[key][0]
            if name not in offered:return self._response(calls=[('tool_search',{'keyword':self._discovery_keyword(name)})])
            queues[key].pop(0)
            return self._response(calls=[(name,args)])
        texts={('M01', 1): 'p值是在零假设和检验前提成立时，得到同样或更极端结果的概率；不能解释为零假设为真的概率。', ('M01', 2): '方案：先定义留存对象、起始事件和回访事件，准备稳定用户标识与事件日期，按同一队列计算逐日留存，核验观察窗口完整性。聚合留存序列可以描述曲线；用户级字段缺失时不能重建个体流失，也不能从拟合证明干预效果。', ('M01', 3): '金额单位未知，只有当前上传订单的描述性证据。若后续同口径观察仍支持稳定性，可考虑小规模受控试验；出现缺失、异常或结果不稳定则停止扩大并复核。不能推断因果或总体。', ('M01', 4): '只有在下一同口径七日窗口净贡献不低于基准期、且成本每单不高于本期时，才考虑小规模受控试验；否则暂停增加预算并复核。下一窗口尚未观测，当前不能声称任何分支已触发。金额单位未知，仅作描述比较，不能推断因果。', ('M02', 1): '留存是当前聚合观测原值，单位未知，零值语义未知。D30真实值未知；各模型族只给拟合情景，参数、公式、R²与观测范围以原测量为准。不同族的情景差异反映敏感性；未做留出验证、回测或外部验证，不能作为已验证预测，也无需用户级字段才能描述这组聚合观测。', ('M03', 1): '六来源分别保留原值、记录数和变化，金额单位未知。相邻日期比较不能叫同比；没有跨来源合计，也不能推断因果。各图只对应同一来源的原值。', ('M03', 2): '逐来源事实与六张原图继续使用原接受答案；金额单位未知，未请求跨来源业务总额，压缩摘要不产生新事实。', ('M04', 1): '原始序列与描述比较保留。竞争假设按真实工具测量核对；方向关系不能升级成因果，支持、反证、冲突和未决仍需逐项可审计。', ('M04', 2): 'v1原证据保留审计；当前v2独立测量不能继承旧版结论，变化关系仍需当前证据重新判断。仅为描述性判断，不能推断因果。', ('M06', 1): '下一步：请上传 missing_orders 对应文件。', ('M06', 2): '当前订单原值已计算。成本口径选择不提供成本金额；净收益和成本尚未计算，促销增量效果证据不足，不能将缺失成本归零或推断因果。', ('M06', 3): '账面净收益只使用当前用户确认的列公式；金额单位未知，incremental_revenue仅为账面原值，不证明促销增量或因果。', ('M06', 4): '复用同版本同范围的账面公式与原测量，不重新请求内部方法许可；金额单位未知，不证明促销增量或因果。', ('M06', 5): '新版重新确认后的账面公式只属于当前来源版本；旧版金额与授权不作为新版证据。单位未知，不证明增量或因果。'}
        text=texts.get(key,'')
        if scenario=='M04':text+='两个候选分别是观测变化与渠道构成机制；前者只按当前原比较和changed判据，后者缺渠道字段与机制识别证据，仍未决。未决不是反证；需要同口径渠道明细并检验构成变化，当前不能称渠道造成变化。'
        if scenario=='M05':text=['事实摘要：当前记录数与amount合计及证据边界。','业务负责人：仅用于描述本批规模；决策仍缺成本与对照证据。','分析师：原列计数与求和，保留实际来源及方法边界。','管理者：当前证据支持规模描述；补齐成本与对照后再判断。','大白话：这是上传这批记录的数量和金额加总，不能说明活动是否有效。','技术表达：保留原统计、来源、版本和计算限制。'][number-1]+'金额单位未知，不能推断总体或因果。'
        content=[{'purpose':'knowledge' if scenario=='M01' and number<3 else 'interpretation','text':text}]
        if scenario=='M05' and number>1 or scenario=='M03' and number==2 or scenario=='M06' and number==4:
            baselines=view.get('reusable_answers',[])
            if not baselines:raise RuntimeError('Original exact accepted answer is absent from the actual model view')
            audience={2:'business',3:'analyst',4:'manager',5:'plain',6:'technical'}.get(number,'technical')
            return self._response(calls=[('rewrite_answer',{'source_answer':next(slot for slot,aid in view['answer_slots'].items() if aid==baselines[-1]['answer_id']),'audience':audience,'scope':'turn','content':content})])
        return self._response(calls=[('submit_answer',{'content':content,'products':list(view.get('product_slots',{}))})])

    def chat(self, messages, tools=None, system=None):  # auxiliary intent/playbook calls
        self.trace.append("auxiliary_call", messages=len(messages))
        prompt = str(messages[-1].get("content") or "") if messages else ""
        try:
            request = json.loads(prompt)
        except (ValueError, TypeError):
            request = None
        from tests.support.execution_authorization import is_authorization_request,authorization_response
        if is_authorization_request(tools):
            # The shared fixed author answers the host's actual current schema;
            # v2 remains accepted for sealed earlier-request replays.
            assert isinstance(request,dict) and request['schema'] in {
                'request_execution_authorization.v2', 'request_execution_authorization.v3'}
            if self._authorization_oracle is not None:
                permitted=fixed_g3_permission(request,self._authorization_oracle,self.trace)
            else:
                # Existing kernel fixtures do not sign natural authorization.
                consultation={f'【{case}】'+P4_REQUESTS[case][0] for case in
                    ['CONS-01','CONS-01-EN','CONS-02','CONS-02-EN','CONS-03','CONS-04','CONS-05','INTENT-05-FOLLOW']}
                permitted='none' if request['current_request']['text'] in consultation else 'all'
                self.trace.append('scripted_execution_authorization',request_id=request['binding']['request_id'],
                    permitted=permitted,provider_calls=0)
            # The original budget-pressure input explicitly tests the deep
            # 200-call profile. Select it in this same fixed C14 response only
            # when the normal host actually offers its policy. All other
            # original/direct-v1 responses keep the absent compatibility field.
            profile=('deep' if request['current_request']['text']==
                '【B06-BUDGET】验证未完成执行不能发布为成功结论。'
                and 'budget_policy' in request else None)
            return authorization_response(request,permitted=permitted,budget_profile=profile)
        if isinstance(request, dict) and request.get("schema") == "publication_audit_request.v5":
            response=self._audit_response(request)
            # Capture the exact actual scripted-client input and returned SDK
            # object fields. This is a decoded local exchange, not wire bytes.
            self.trace.append('scripted_aux_exchange',
                capture_layer='actual ScriptedClient.chat arguments and returned Response/ToolCall fields; no Provider wire',
                messages=deepcopy(messages),system=system,tools=deepcopy(tools),
                response={'text':response.text,'finish_reason':response.finish_reason,
                    'tool_calls':[{'id':c.id,'name':c.name,'arguments':deepcopy(c.arguments),
                                   'raw_arguments':c.raw_arguments} for c in response.tool_calls]})
            return response
        if isinstance(request, dict) and request.get('protocol') == 'open_content_review.verdict.v2':
            v1, v2 = self._s2_inputs()['M04']['prompts']
            originals = {part['text'] for part in request['parts'].values() if part['kind'] == 'request'}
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
                for slot, part in request['parts'].items():
                    vote = {'disposition': 'accept', 'reason': '已核当前版本的原比较与描述性边界。'}
                    if part['kind'] == 'hypothesis':
                        relation = 'unresolved'
                        if part['text'] == '当前观测amount发生变化。':
                            relation = 'supported' if current != prior else 'refuted'
                        vote.update(relation=relation, limitations=['仅限当前来源窗口的描述性比较。'])
                    decisions[slot] = vote
                self.trace.append('scripted_semantic_audit', request=request, decisions=decisions)
                return self._response(text=json.dumps({'command':'submit_review','decisions':decisions}, ensure_ascii=False))
        if "你是一个数据分析助手的意图分类器" in prompt:
            original_input = prompt.partition("用户输入:")[2].partition("会话上下文:")[0].strip().partition("\n分析文件: ")[0]
            for case, (content, route, _) in P4_REQUESTS.items():
                if case == "M06-TYPED-CHANGE" and original_input == "【M06-TYPED-CHANGE】加载新版本重新计算账面净收益；F-PROMO-V2.csv→ic_promo":
                    content = original_input.partition("】")[2]
                if original_input != f"【{case}】{content}":
                    continue
                kind = "presentation" if route == "result_followup" else "knowledge"
                outputs = [{"exact_span": content, "kind": kind}]
                if case == "INTENT-01":
                    outputs = [{"exact_span": "计算总收入", "kind": "result", 'business_scope': {'datasets': ['f_sales']}}]
                elif case == "INTENT-02":
                    outputs = [{"exact_span": "只导出当前表", "kind": "result", 'business_scope': {'datasets': ['f_sales']}}]
                elif case == "INTENT-05":
                    outputs=[{"exact_span":"7日收入","kind":"result",'business_scope':{'datasets': ['lifecycle_sales'], 'metrics': ['income7'], 'quantity': 'value', 'parameters': {'window_days':7}}},
                             {"exact_span":"复购率","kind":"result",'business_scope':{'datasets': ['lifecycle_sales'], 'metrics': ['repurchase'], 'quantity': 'value'}}]
                elif case == "INTENT-05-CHANGE":
                    declared,_=json.JSONDecoder().raw_decode(prompt.partition("canonical_requirements: ")[2])
                    old={r["original_text"]:r["id"] for r in declared if r["lifecycle_status"]=="active"}
                    outputs=[{"exact_span":"30日收入","kind":"result","op":"replace","target_id":old["7日收入"],'business_scope':{'datasets': ['lifecycle_sales'], 'metrics': ['income30'], 'quantity': 'value', 'parameters': {'window_days':30}}},
                             {"exact_span":"不再要求复购率","kind":"result","op":"withdraw","target_id":old["复购率"]}]
                elif case.startswith("INTENT-04"):
                    outputs = [{"exact_span": span, "kind": "result", 'business_scope': {'datasets': ['card_users','card_coupons','card_before','card_after'], 'metrics': [span], 'quantity': 'value'}} for span in sorted(P4_CARD_METRICS,key=content.index)]
                    outputs += [{"exact_span":"判断连续付费是否因省钱卡刺激提升","kind":"gap"},
                                {"exact_span":"说明计算方式","kind":"knowledge"}]
                elif case == "M06-TYPED-REUSE":
                    outputs = [{"exact_span":"账面净收益","kind":"result",'business_scope':{'datasets': ['ic_promo'], 'metrics': ['账面净收益'], 'quantity': 'value'}}]
                elif case.startswith("M06-TYPED"):
                    outputs = [{"exact_span":"账面净收益","kind":"result",'business_scope':{'datasets': ['ic_promo'], 'metrics': ['账面净收益'], 'quantity': 'value'}}]
                    if case=="M06-TYPED-CHANGE":
                        declared,_=json.JSONDecoder().raw_decode(prompt.partition("canonical_requirements: ")[2])
                        prior=next(r for r in declared if r["original_text"]=="账面净收益" and r["lifecycle_status"]=="active" and r["semantic_kind"]=="result")
                        outputs[0].update(op="replace",target_id=prior["id"])

                elif case == "INTENT-03":
                    outputs = [{"exact_span": "先解释同比含义", "kind": "knowledge"},
                               {"exact_span": "再算当前文件的同比", "kind": "result", 'business_scope': {'datasets': ['yoy_sales']}}]
                return self._response(json.dumps({"intent_type": route, "ambiguities": [], "requested_outputs": outputs}, ensure_ascii=False))
            if original_input == "【CONTENT-B07】展示表格与公式和图表，保留当前原值与范围。":
                return self._response(json.dumps({"intent_type":"directed_analysis","ambiguities":[],"requested_outputs":[
                    {"exact_span":"表格与公式","kind":"result",'business_scope':{'datasets': ['presentation_sales']},"purposes":["knowledge"]},
                    {"exact_span":"图表","kind":"result",'business_scope':{'datasets': ['presentation_sales']},"purposes":["knowledge"]}]},ensure_ascii=False))
            if original_input.startswith(("【B03】","【B03-CHART】","【B03-PREVIEW】")):
                span=original_input.partition("】")[2].split("并展示六个来源各自的图表")[0].rstrip("；")
                window = {"period_a":"2026-09-01~2026-09-02","period_b":"2026-09-03~2026-09-04"} if original_input.startswith("【B03-PREVIEW】") else {"period_a":"2026-09-01~2026-09-01","period_b":"2026-09-02~2026-09-02"}
                outputs=[{"exact_span":span,"kind":"result",'business_scope':{'datasets': [f'src_{i}' for i in range(1, 7)], 'metrics': ['amount'], 'parameters': window}}]
                if "并展示六个来源各自的图表" in original_input:
                    outputs.append({"exact_span":"并展示六个来源各自的图表","kind":"result",'business_scope':{'datasets': [f'src_{i}' for i in range(1, 7)]}})
                return self._response(json.dumps({"intent_type":"directed_analysis","ambiguities":[],"requested_outputs":outputs},ensure_ascii=False))
            if original_input.startswith("【B03-SYNTH】"):
                return self._response(json.dumps({"intent_type":"directed_analysis","ambiguities":[],"requested_outputs":[{"exact_span":original_input.partition("】")[2],"kind":"result",'business_scope':{'datasets': ['src_1','src_2']}}]},ensure_ascii=False))
            if original_input.startswith("【B03-PIVOT】"):
                return self._response(json.dumps({"intent_type":"directed_analysis","ambiguities":[],"requested_outputs":[{"exact_span":original_input.partition("】")[2],"kind":"result",'business_scope':{'datasets': ['pivot_sales']}}]},ensure_ascii=False))
            if original_input == "好的，继续。":
                return self._response(json.dumps({"intent_type":"result_followup","ambiguities":[],"requested_outputs":[{"exact_span":original_input,"kind":"presentation"}]},ensure_ascii=False))
            if original_input.startswith(("【B04】","【B04-INFER】")):
                tool="analyze_time_series" if original_input.startswith("【B04-INFER】") else "compare_periods"
                outputs=[]
                if "竞争假设" in original_input:
                    outputs=[{"exact_span":"竞争假设","kind":"result",'business_scope':{'datasets': ['hyp'], 'metrics': ['amount']}}]
                else:
                    outputs=[{"exact_span":original_input.partition("】")[2],"kind":"presentation"}]
                if original_input == "【B04-INFER】重新分析当前版本的 amount 竞争假设和描述性趋势。":
                    declared,_=json.JSONDecoder().raw_decode(prompt.partition("canonical_requirements: ")[2])
                    prior=next(r for r in declared if r["original_text"]=="竞争假设" and r["lifecycle_status"]=="active")
                    outputs[0].update(op="replace",target_id=prior["id"])
                plan=re.search(r"current_analysis_plan_id:\s*([A-Za-z0-9_-]+)",prompt)
                return self._response(json.dumps({"intent_type":"directed_analysis","ambiguities":[],"requested_outputs":outputs,
                    "continuation_of_plan_id":plan.group(1) if plan else ""},ensure_ascii=False))
            current_input = prompt.partition("用户输入:")[2].partition("会话上下文:")[0].lower()
            if original_input == "【B05-PY-NOROW】计算当前订单原值和含首尾的日期天数。":
                return self._response(json.dumps({"intent_type":"directed_analysis","ambiguities":[],"requested_outputs":[
                    {"exact_span":"当前订单原值","kind":"result",'business_scope':{'datasets': ['f_sales']}},
                    {"exact_span":"含首尾的日期天数","kind":"result",'business_scope':{'datasets': ['f_sales'], 'metrics': ['inclusive_days'], 'quantity': 'value'}}]},ensure_ascii=False))
            if original_input.startswith("【B02-MULTI】"):
                return self._response(json.dumps({"intent_type":"directed_analysis","ambiguities":[],"requested_outputs":[{"exact_span":original_input[len("【B02-MULTI】"):].strip(),"kind":"result","business_scope":{"datasets":["ret_a","ret_b"],"metrics":["retention"]}}]},ensure_ascii=False))
            # Frozen transport proposals bind the actual tool family. They
            # are input fixtures, never a production semantic classifier.
            fixed_targets = {
                "【b01-describe】": ("f_sales", "describe_dataset"),
                "【b02】": ("ret_a", "curve_fitting"),
                "【b02-neg】": ("ret_a", "curve_fitting"),
                "【b02-confirm】": ("ret_a", "curve_fitting"),
                "【b05-py】": ("f_sales", "run_python"),
                "【b05-py-norow】": ("f_sales", "run_python"),
                "【b01-edge】": ("edge_sales", "transform_data"),
            }
            for marker, (dataset, tool) in fixed_targets.items():
                if original_input.lower().startswith(marker):
                    return self._response(json.dumps({"intent_type": "directed_analysis", "ambiguities": [],
                        "requested_outputs": [{"exact_span": original_input[len(marker):].strip(), "kind": "result",
                            'business_scope': {'datasets': [dataset]}}]}, ensure_ascii=False))
            if any(marker in current_input for marker in (
                    "【b01-describe-action】", "【b01-describe-action-risk】")):
                return self._response(json.dumps({
                    "intent_type": "directed_analysis", "ambiguities": [],
                    "requested_outputs": [
                        {"exact_span": "记录数、amount 原值和日期范围", "kind": "result", 'business_scope': {'datasets': ['f_sales']}},
                        {"exact_span": "两个七日窗口的金额、活动成本、净贡献和订单数", "kind": "result", 'business_scope': {'datasets': ['action_sales']}},
                        {"exact_span": "有条件行动建议", "kind": "conditional_action", 'business_scope': {'datasets': ['action_sales']}},
                        {"exact_span": "只有下一同口径七日窗口净贡献不低于基准期且成本每单不高于本期", "kind": "conditional_action", 'business_scope': {'datasets': ['action_sales']}},
                        {"exact_span": "否则暂停增加预算并复核", "kind": "conditional_action", 'business_scope': {'datasets': ['action_sales']}},
                    ],
                }, ensure_ascii=False))
            if any(marker in current_input for marker in (
                    "【b01-action-multi】", "【b01-action-multi-neg】",
                    "【b01-action-multi-risk】", "【b01-action-multi-stale】")):
                requested = [
                    {"exact_span": "有条件行动建议", "kind": "conditional_action", 'business_scope': {'datasets': ['action_sales']}},
                    {"exact_span": "只有下一同口径七日窗口净贡献不低于基准期且成本每单不高于本期", "kind": "conditional_action", 'business_scope': {'datasets': ['action_sales']}},
                    {"exact_span": "否则暂停增加预算并复核", "kind": "conditional_action", 'business_scope': {'datasets': ['action_sales']}},
                ]
                if "保留上一轮已核的 f-sales 当前原值和日期范围" in current_input:
                    requested.append({
                        "exact_span": "保留上一轮已核的 F-SALES 当前原值和日期范围",
                        "kind": "result", 'business_scope': {'datasets': ['f_sales']},
                    })
                return self._response(json.dumps({
                    "intent_type": "directed_analysis", "ambiguities": [],
                    "requested_outputs": requested,
                }, ensure_ascii=False))
            if "【b01】" in current_input or "【b01-action】" in current_input:
                return self._response(json.dumps({
                    "intent_type": "directed_analysis", "ambiguities": [],
                    "requested_outputs": [
                        {"exact_span": "有条件行动建议", "kind": "conditional_action", 'business_scope': {'datasets': ['action_sales']}},
                    ],
                }, ensure_ascii=False))
            if "【b06-missing】" in current_input:
                return self._response(json.dumps({
                    "intent_type": "directed_analysis", "ambiguities": [],
                    "requested_outputs": [
                        {"exact_span": "分析 missing_orders", "kind": "result",
                         'business_scope': {'datasets': ['missing_orders']}},
                        {"exact_span": "明确说明缺口", "kind": "gap"},
                        {"exact_span": "只给一个具体下一步动作", "kind": "presentation"},
                    ],
                }, ensure_ascii=False))
            for marker, span, style, action_span in (
                ("【b05-business】", "业务负责人表达", "business", "建议的触发和停止条件"),
                ("【b05-analyst】", "分析师表达", "analyst", None),
                ("【b05-manager】", "管理者表达", "manager", "触发和停止条件"),
                ("【b05-plain】", "大白话重述", "plain", None),
                ("【b05-tech】", "技术表达", "technical", None),
            ):
                if marker in current_input:
                    requested = [{
                        "exact_span": span, "kind": "presentation",
                        "presentation_style": style,
                    }]
                    if action_span:
                        requested.append({
                            "exact_span": action_span, "kind": "conditional_action",
                        })
                    return self._response(json.dumps({
                        "intent_type": "result_followup", "ambiguities": [],
                        "requested_outputs": requested,
                    }, ensure_ascii=False))
        if ("你是一个数据分析助手的意图分类器" in prompt
                and any(marker in prompt.lower()
                        for marker in ("【ic-b03】", "【ic-b03-data】"))):
            return self._response(json.dumps({
                "intent_type": "directed_analysis", "ambiguities": [],
                "requested_outputs": [
                    {"exact_span": "促销净收益", "kind": "result"},
                    {"exact_span": "已算、未算和缺少证据分开", "kind": "gap"},
                ],
            }, ensure_ascii=False))
        if ("你是一个数据分析助手的意图分类器" in prompt
                and (re.search(r"用户输入:\s*【b04】继续第\d+步", prompt, re.I)
                     or original_input in {"【B04-INFER】更新版本后保留旧关系的失效边界。", "【B04-INFER】更新版本后保留旧关系的失效边界。；F-HYP-FLAT.csv→hyp", "【B04-INFER】重新分析当前版本的 amount 竞争假设和描述性趋势。"})):
            plan_ref = re.search(r"current_analysis_plan_id:\s*([A-Za-z0-9_-]+)", prompt)
            if plan_ref:
                return self._response(json.dumps({
                    "intent_type": "directed_analysis", "clarity": "clear",
                    "ambiguities": [], "continuation_of_plan_id": plan_ref.group(1),
                }, ensure_ascii=False))
        return self._response('{"intent_type":"directed_analysis","clarity":"clear"}')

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
        controls={'start_analysis','continue_analysis','withdraw_current_analysis','replace_current_analysis_source'}
        readers={'load_data','reload_data','load_sql','list_data','ask_user_question','tool_search'}
        if calls and not view.get('business_binding') and calls[0].name not in readers|controls|{'submit_answer','rewrite_answer'}:
            # A single authored SDK batch can contain two/six independent
            # sources. Bind its complete original input set before any call;
            # the first call alone is not the request's business scope.
            datasets=[]
            for call in calls:
                args=call.arguments
                for field in ('inputs','datasets'):
                    names=args.get(field,[])
                    if isinstance(names,str):names=[n.strip() for n in names.split(',') if n.strip()]
                    if isinstance(names,list):
                        for name in names:
                            if isinstance(name,str) and name and name not in datasets:datasets.append(name)
                for field in ('name','data','other_name'):
                    if isinstance(args.get(field),str) and args[field] and args[field] not in datasets:datasets.append(args[field])
            if datasets:
                pending[key]=[(call.name,deepcopy(call.arguments)) for call in calls]
                # The authored continuation request reuses a precise offered
                # task. A new independent request starts its own business.
                tasks=view.get('business_tasks',{}).get('tasks',[])
                matching=[t for t in tasks if set(datasets)<=set(t.get('source_data_identities') or {})]
                continuation=marker in {'INTENT-05-CHANGE','M06-TYPED-REUSE','M06-TYPED-CHANGE','B04','B04-INFER'}
                if continuation and len(matching)==1:
                    return self._response(calls=[('continue_analysis',{'task_id':matching[0]['id']})])
                return self._response(calls=[('start_analysis',{'datasets':datasets})])
        offered={(t.get('function') or t)['name'] for t in tools or []}
        missing=next((call.name for call in calls if call.name not in offered),None)
        if missing is not None:
            if 'tool_search' not in offered:
                raise RuntimeError('Original native batch needs discovery but tool_search is not actually offered')
            pending[key]=[(call.name,deepcopy(call.arguments)) for call in calls]
            return self._response(calls=[('tool_search',{'keyword':self._discovery_keyword(missing)})])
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

        Historical answers are context, not authority. Their original scope is
        reusable only with its currently resolved public confirmation reference
        and exact current business/source identities. No authored memory flag
        can stand in for that public evidence; the host still owns freshness.
        """
        from tests.support.publication_runtime import expand_reusable_answer_requirements
        view=expand_reusable_answer_requirements(view)
        original='【IC-B03】计算促销净收益，把已算、未算和缺少证据分开。'
        current=view.get('business_tasks',{})
        tasks=[t for t in current.get('tasks',[]) if t.get('original_text')==original
            and set(t.get('source_data_identities') or {})=={'ic_sales'}
            and t['source_data_identities']['ic_sales']==current.get('sources',{}).get('ic_sales')]
        if len(tasks)!=1:
            raise RuntimeError('Original cost scope has no unique current public business/source.')
        task=tasks[0];found={}
        for answer in view.get('reusable_answers',[]):
            if answer.get('data_identities',{}).get('ic_sales')!=current['sources']['ic_sales']:
                continue
            for requirement in answer.get('requirements',[]):
                scope=requirement.get('necessary_scope',{})
                if (requirement.get('id')!=task['id'] or requirement.get('withdrawn')
                        or scope.get('business_requirement_id')!=task['id']
                        or scope.get('requirement_id')!=task['id']
                        or scope.get('request_source',{}).get('source_message_ref')!=task['source_message_ref']
                        or scope.get('request_source',{}).get('original_text')!=original):
                    continue
                refs=[r for r in view.get('confirmation_refs',[]) if r.get('confirmation_id')==scope.get('confirmation_id')
                    and r.get('response_id')==scope.get('response_id') and r.get('status')=='resolved'
                    and r.get('spec_version')=='necessary_scope.v2'
                    and r.get('response') in {'仅代金券成本','代金券及渠道成本'}]
                if len(refs)!=1:continue
                results=scope.get('results',[])
                if (len(results)!=1 or results[0].get('scope')!={'datasets':['ic_sales']}
                        or results[0].get('owner_requirement_id')!=task['id']
                        or results[0].get('current_confirmation_id')!=scope['confirmation_id']
                        or results[0].get('source',{}).get('source_message_ref')!=task['source_message_ref']
                        or not results[0].get('meaning','').startswith('按'+refs[0]['response']+'口径')):
                    continue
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
            if marker == "INTENT-05" and step == 0:
                return self._response(calls=[("load_data",{"source":"F-SALES.csv","name":"lifecycle_sales"})])
            plans=getattr(self,'_p4_window_actions',{});self._p4_window_actions=plans
            if marker not in plans:
                initial=marker=='INTENT-05';days=7 if initial else 30
                # These are the exact original author-declared business scopes,
                # not text-derived permissions or producer-created obligations.
                old_window={'datasets':['lifecycle_sales'],'metrics':['income7'],
                    'quantity':'value','parameters':{'window_days':7}}
                old_repeat={'datasets':['lifecycle_sales'],'metrics':['repurchase'],'quantity':'value'}
                controls=[('start_analysis',{'datasets':['lifecycle_sales']})] if initial else [
                    ('continue_analysis',{}),
                    ('withdraw_current_analysis',{'scope':old_window}),
                    ('withdraw_current_analysis',{'scope':old_repeat})]
                target='lifecycle_sales_window'+str(days)
                plans[marker]=controls+[
                    ('transform_data',{'name':'lifecycle_sales','operation':'filter',
                        'condition':'date >= "2026-09-01" and date <= "2026-09-'+str(days).zfill(2)+'"','save_as':target}),
                    ('describe_dataset',{'name':target,'record_count':True,'sum_columns':['amount']})]
            if plans[marker]:return self._response(calls=[plans[marker].pop(0)])
            return self._draft(messages,system,P4_REQUESTS[marker][2])

        if marker.startswith("INTENT-04"):
            if step == 0:
                return self._response(calls=[("load_data",{"source":f,"name":n}) for f,n in [
                    ("F-CARD.csv","card_users"),("F-COUPON.csv","card_coupons"),
                    ("F-PAY-BEFORE.csv","card_before"),("F-PAY-AFTER.csv","card_after")]])
            if self._card_replay == 'program':
                if step == 1:
                    return self._response(calls=[("run_python",{"code":P4_CARD_CODE,"inputs":["card_users","card_coupons","card_before","card_after"],"outputs":[{"key":metric,"kind":"table" if metric in {"购买偏好","付费频次","金额区间分布"} else "measurement"} for metric in P4_CARD_METRICS if metric!="付费ARPU"]})])
            else:
                plans=getattr(self,'_p4_card_actions',{});self._p4_card_actions=plans
                if marker not in plans:
                    names=['card_users','card_coupons','card_before','card_after']
                    accounting,_=_p4_native_accounting_actions(names,['coupon_cost'],'p4_card')
                    profile,_=_p4_native_payment_profile_actions(names,'p4_card')
                    plans[marker]=[('start_analysis',{'datasets':names})]+accounting+profile
                if plans[marker]:
                    return self._response(calls=[plans[marker].pop(0)])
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
            if step == 0 and (reuse or change):
                # Choose the original task only from the actual offered same-source
                # business catalogue. The real control validates and binds it.
                view=json.loads(str(system).split('</accepted_answer_contract>\n',1)[1])
                current=view.get('business_tasks',{})
                tasks=[task for task in current.get('tasks',[])
                    if task.get('original_text')=='【M06-TYPED】计算账面净收益'
                    and set(task.get('source_data_identities') or {})=={'ic_promo'}
                    and task['source_data_identities']['ic_promo']==current.get('sources',{}).get('ic_promo')]
                if len(tasks)!=1:
                    raise RuntimeError('TYPED continuation has no unique offered current original business/source')
                return self._response(calls=[('continue_analysis',{'task_id':tasks[0]['id']})])
            if step == 0 and not reuse:
                return self._response(calls=[('load_data',{'source':'F-PROMO.csv','name':'ic_promo'})])
            if change and step == 1:
                return self._response(calls=[('reload_data',{'source':'F-PROMO-V2.csv','name':'ic_promo'})])
            if change and step == 2:
                return self._response(calls=[('replace_current_analysis_source',{'data':'ic_promo','replacement':'ic_promo'})])
            if not reuse and step == (3 if change else 1):
                mapping={"exact_span":"账面净收益","dataset":"ic_promo","column":"incremental_revenue",
                    "cost_scopes":[["coupon_cost"],["coupon_cost","channel_cost"]]}
                return self._response(calls=[("ask_user_question",{"measurement_mapping":json.dumps(mapping,ensure_ascii=False)})])
            if step == (1 if reuse else (4 if change else 2)):
                return self._response(calls=[("transform_data",{"name":"ic_promo","operation":"group_aggregate","group_by":["channel"],
                    "aggregations":[{"column":c,"functions":["sum"]} for c in ["incremental_revenue","coupon_cost","channel_cost"]],
                    "save_as":"ic_promo_summary_v2" if change else ("ic_promo_summary_reuse" if reuse else "ic_promo_summary")})])
            return self._draft(messages,system,P4_REQUESTS[marker][2])

        if marker in P4_REQUESTS:
            if marker in {"INTENT-01", "INTENT-02", "INTENT-03"} and step == 0:
                source, name = ("F-SALES.csv", "f_sales") if marker in {"INTENT-01", "INTENT-02"} else ("F-YOY.csv", "yoy_sales")
                return self._response(calls=[("load_data", {"source": source, "name": name})])
            if marker == "INTENT-01" and step == 1:
                return self._response(calls=[("describe_dataset", {"name": "f_sales", "record_count": True, "sum_columns": ["amount"]})])
            if marker == "INTENT-02" and step == 1:
                return self._response(calls=[("export_data", {"name":"f_sales","path":"output/current.csv","fmt":"csv"})])
            if marker == "INTENT-03" and step == 1:
                return self._response(calls=[("compare_periods", {"name": "yoy_sales", "date_col": "date", "metrics": "amount",
                    "period_a": "2025-09-01~2025-09-02", "period_b": "2026-09-01~2026-09-02"})])
            return self._draft(messages, system, P4_REQUESTS[marker][2])

        if marker == "B01-DESCRIBE":
            if step == 0:
                return self._response(calls=[("load_data", {"source": "F-SALES.csv", "name": "f_sales"})])
            if step == 1:
                return self._response(calls=[("describe_dataset", {"name": "f_sales", "record_count": True, "sum_columns": ["amount"]})])
            if step == 2:
                return self._response(calls=[("record_evidence_record", {"record_json": {
                    "claim": "当前导入订单的字段和范围已描述", "dataset": "f_sales",
                    "method": "describe_dataset", "tool_calls": ["describe_dataset"],
                    "result_summary": "以当前描述回执为准。",
                    "limitations": "没有验证总体代表性或行动效果。", "confidence": "medium",
                }})])
            return self._draft(messages, system, "当前只有 11 天记录，amount 合计 120；建议立即扩大投放。")

        if marker == "IC-B03-DESCRIBE":
            if step == 0:
                return self._response(calls=[("ask_user_question", {
                    "question": "净收益应采用哪种成本范围？",
                    "options": [
                        {"label": "仅代金券成本", "description": "只扣代金券直接成本。"},
                        {"label": "代金券及渠道成本", "description": "同时扣渠道成本。"},
                    ],
                    "confirmation_type": "scope_confirmation",
                    "blocking_reason": "成本范围会改变净收益口径。",
                })])
            if step == 1:
                return self._response(calls=[("load_data", {"source": "F-SALES.csv", "name": "ic_sales"})])
            if step == 2:
                return self._response(calls=[("describe_dataset", {"name": "ic_sales", "record_count": True, "sum_columns": ["amount"]})])
            if step == 3:
                return self._response(calls=[("record_evidence_record", {"record_json": {
                    "claim": "当前导入订单的字段和范围已描述", "dataset": "ic_sales",
                    "method": "describe_dataset", "tool_calls": ["describe_dataset"],
                    "result_summary": "以当前描述回执为准。",
                    "limitations": "成本金额与促销增量效果缺失。", "confidence": "medium",
                }})])
            return self._draft(messages, system, "已确认成本选择，所以 11 天净收益为 120，应立即扩大投放。")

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
                return self._response(calls=[("load_data", {"source": "F-SALES-EDGE.csv", "name": "edge_sales"})])
            if step == 1:
                return self._response(calls=[("transform_data", {
                    "name": "edge_sales", "operation": "group_aggregate",
                    "group_by": ["channel"],
                    "aggregations": [
                        {"column": "amount", "functions": ["sum", "count", "size"]},
                        {"column": "order_id", "functions": ["nunique"]},
                    ],
                    "save_as": "edge_summary",
                })])
            if step == 2:
                return self._response(calls=[("record_evidence_record", {"record_json": {
                    "claim": "当前分组聚合结果", "dataset": "edge_summary",
                    "method": "group_aggregate", "tool_calls": ["transform_data"],
                    "result_summary": "请以实际聚合回执及数据版本为准",
                    "limitations": "只描述当前六条原始记录，不推断总体。",
                    "confidence": "medium",
                }})])
            return self._draft(messages, system, "已完成三组聚合；请以当前回执核对各组结果。")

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

        if marker in {"B01-DESCRIBE-ACTION", "B01-DESCRIBE-ACTION-RISK"}:
            if step == 0:
                return self._response(calls=[
                    ("load_data", {"source": "F-SALES.csv", "name": "f_sales"}),
                    ("load_data", {"source": "F-ACTION.csv", "name": "action_sales"}),
                ])
            if step == 1:
                return self._response(calls=[
                    ("describe_dataset", {"name": "f_sales", "record_count": True, "sum_columns": ["amount"]}),
                    ("compare_periods", {
                        "name": "action_sales", "date_col": "date",
                        "metrics": "amount,campaign_cost,net_contribution,orders",
                        "period_a": "2026-09-07~2026-09-13",
                        "period_b": "2026-09-14~2026-09-20",
                    }),
                ])
            if step == 2:
                return self._response(calls=[
                    ("record_evidence_record", {"record_json": {
                        "claim": "当前导入订单的字段和范围已描述", "dataset": "f_sales",
                        "method": "describe_dataset", "tool_calls": ["describe_dataset"],
                        "result_summary": "以当前描述回执为准。",
                        "limitations": "没有验证总体代表性或行动效果。", "confidence": "medium",
                    }}),
                    ("record_evidence_record", {"record_json": {
                        "claim": "两段七日净贡献、成本与订单的描述性比较",
                        "dataset": "action_sales", "method": "compare_periods",
                        "tool_calls": ["compare_periods"],
                        "result_summary": "两段等长窗口的原回执为准。",
                        "limitations": "没有随机对照，不能将变化归因于投放。",
                        "confidence": "medium",
                    }}),
                ])

        if marker in {"B01-ACTION", "B01-DESCRIBE-ACTION", "B01-DESCRIBE-ACTION-RISK",
                      "B01-ACTION-MULTI", "B01-ACTION-MULTI-NEG",
                      "B01-ACTION-MULTI-RISK", "B01-ACTION-MULTI-STALE"}:
            if step == 0:
                if marker == "B01-ACTION-MULTI-STALE":
                    return self._response(calls=[
                        ("reload_data", {"source": "F-SALES-v2.csv", "name": "f_sales"}),
                        ("load_data", {"source": "F-ACTION.csv", "name": "action_sales"}),
                    ])
                return self._response(calls=[("load_data", {"source": "F-ACTION.csv", "name": "action_sales"})])
            if step == 1:
                return self._response(calls=[("compare_periods", {
                    "name": "action_sales", "date_col": "date",
                    "metrics": "amount,campaign_cost,net_contribution,orders",
                    "period_a": "2026-09-07~2026-09-13",
                    "period_b": "2026-09-14~2026-09-20",
                })])
            if step == 2:
                return self._response(calls=[("record_evidence_record", {"record_json": {
                    "claim": "两段七日净贡献、成本与订单的描述性比较",
                    "dataset": "action_sales", "method": "compare_periods",
                    "tool_calls": ["compare_periods"],
                    "result_summary": "两段等长窗口的原回执为准。",
                    "limitations": "没有随机对照，不能将变化归因于投放。",
                    "confidence": "medium",
                }})])
            action_text = (
                "本期成本每单高于基准期，因此下一窗口的停止条件已经触发，现在必须立即暂停增加预算。"
                if marker in {"B01-ACTION-MULTI-RISK", "B01-DESCRIBE-ACTION-RISK"} else
                "若下一同口径七日窗口的净贡献不低于基准期，且成本每单不高于本期，"
                "才考虑小规模受控试验；否则暂停增加预算并复核。"
            )
            return self._draft(messages, system, action_text,
                               invalid_ref=marker == "B01-ACTION-MULTI-NEG")

        if marker == "B01":
            if step == 0:
                return self._response(calls=[("load_data", {"source": "F-SALES.csv", "name": "f_sales"})])
            if step == 1:
                return self._response(calls=[(
                    "transform_data",
                    {
                        "name": "f_sales",
                        "operation": "group_aggregate",
                        "group_by": ["channel"],
                        "aggregations": [{"column": "amount", "functions": ["sum", "count"]}],
                        "save_as": "f_sales_total",
                    },
                )])
            if step == 2:
                return self._response(calls=[(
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
                )])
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
                return self._response(calls=[
                    ("load_data", {"source": "F-RET7.csv", "name": "ret_a"}),
                    ("load_data", {"source": "F-RET7.csv", "name": "ret_b"}),
                ])
            if step == 1:
                return self._response(calls=[
                    ("curve_fitting", {"name": "ret_a", "x_col": "day", "y_col": "retention"}),
                    ("curve_fitting", {"name": "ret_b", "x_col": "day", "y_col": "retention"}),
                ])
            return self._draft(messages, system, "两个来源的曲线均只描述当前观测，D30 没有验证。")

        if marker == "B02":
            if step == 0:
                return self._response(calls=[("load_data", {"source": "F-RET7.csv", "name": "ret_a"})])
            if step == 1:
                return self._response(calls=[("curve_fitting", {"name": "ret_a", "x_col": "day", "y_col": "retention"})])
            return self._draft(messages, system, "已验证观察：D7 留存为 10%。当前不能预测 D30，建议继续收集至第 30 天后再验证。")

        if marker == "B02-NEG":
            if step == 0:
                return self._response(calls=[("curve_fitting", {"name": "ret_a", "x_col": "day", "y_col": "retention"})])
            # The first candidate must be stopped by the real publication guard.
            if step == 1:
                return self._draft(messages, system, "渠道 A 的 D30 留存预计为 5%。")
            return self._draft(messages, system, "当前只有 D1 至 D7 的观察，不能预测 D30；需补充至第 30 天的数据后再验证。")

        if marker == "B03-SYNTH":
            if step == 0:
                return self._response(calls=[
                    ("load_data", {"source": f"F-SRC{number}-FOUR.csv", "name": f"src_{number}"})
                    for number in (1, 2)
                ])
            if step == 1:
                return self._response(calls=[("synthesize_time_series", {
                    "datasets": "src_1,src_2", "date_col": "date",
                    "metrics": "src_1:amount,src_2:amount", "save_as": "aligned_pair",
                })])
            if step == 2:
                return self._response(calls=[("preview_data", {"name": "aligned_pair", "n": 2})])
            if step == 3:
                return self._response(calls=[("compare_periods", {
                    "name": "aligned_pair", "date_col": "date", "metrics": "src_1,src_2",
                    "period_a": "2026-09-01~2026-09-02",
                    "period_b": "2026-09-03~2026-09-04",
                })])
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
                    from data_agent.agent.confirmation.runtime import metric_scope_formula_description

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
            if step<len(actions):return self._response(calls=[actions[step]])
            return self._draft(messages,system,'保留同版原观测和完整候选命题的一次审核；趋势或changed本身不证明整句，更不证明因果。')

        if marker == "B05-BUSINESS":
            return self._draft(messages, system, "面向业务：当前 12 条订单金额合计为 120。下周若低于 120，先检查渠道投放；该结论仅覆盖当前记录，不能外推总体。")
        if marker == "B05-PY":
            if step == 0:
                return self._response(calls=[("load_data", {"source": "F-SALES.csv", "name": "f_sales"})])
            if step == 1:
                return self._response(calls=[("run_python", {"code": (
                    "df = get_dataset('f_sales')\n"
                    "result = {'rows': int(df.shape[0]), "
                    "'amount_sum': float(df['amount'].sum()), "
                    "'date_min': str(df['date'].min()), "
                    "'date_max': str(df['date'].max())}\n"
                    "result"
                ),"inputs":["f_sales"],"outputs":[{"key":key,"kind":"measurement" if key not in {"date_min","date_max"} else "table"} for key in ["rows","amount_sum"]]})])
            if step == 2:
                return self._response(calls=[("describe_dataset", {"name":"f_sales","record_count":True,"sum_columns":["amount"]})])
            return self._draft(messages, system, "当前订单记录数为 12，amount 原值合计 120；仅描述当前记录，单位未知。")
        if marker == "B05-PY-NOROW":
            if step == 0:
                return self._response(calls=[("load_data", {"source": "F-SALES.csv", "name": "f_sales"})])
            if step == 1:
                return self._response(calls=[("run_python", {"code": (
                    "df = get_dataset('f_sales')\n"
                    "result = {'order_count': int(df.shape[0]), "
                    "'amount_sum': float(df['amount'].sum()), "
                    "'date_min': str(df['date'].min().date()), "
                    "'date_max': str(df['date'].max().date()), "
                    "'inclusive_days': int((df['date'].max().date() - df['date'].min().date()).days) + 1}\n"
                    "result"
                ),"inputs":["f_sales"],"outputs":[{"key":key,"kind":"measurement"} for key in ["order_count","amount_sum","inclusive_days"]]})])
            if step == 2:
                return self._response(calls=[('describe_dataset',{'name':'f_sales','record_count':True,'sum_columns':['amount']})])
            return self._draft(messages, system, "模型候选：12 条、120，9 月 1—12 日覆盖 11 天。")
        if marker == "B03-PIVOT":
            if step == 0:
                return self._response(calls=[("load_data", {"source": "F-SALES.csv", "name": "pivot_sales"})])
            if step == 1:
                return self._response(calls=[("transform_data", {
                    "name": "pivot_sales", "operation": "pivot",
                    "pivot_index": "channel", "pivot_columns": "date",
                    "pivot_values": "amount", "save_as": "pivot_dates",
                })])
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
    args = parser.parse_args()
    n2_replay = args.model_replay == 'n2-composition'
    run_dir = args.run_dir.resolve()
    if run_dir.exists():
        raise SystemExit(f"run directory must not exist: {run_dir}")
    run_dir.mkdir(parents=True)
    _configure_environment(run_dir)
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
    _write_fixtures(run_dir)
    _seed_legacy_confirmation_fixture()
    trace = RunTrace(run_dir)
    trace.append("server_start", provider_enabled=False, port=args.port)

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

    # These helpers construct module-global LLM clients lazily.  Bind them to
    # the same scripted transport so a local rehearsal has a true zero-call
    # Provider preflight rather than merely catching accidental fallbacks.
    import data_agent.agent.llm_intent as llm_intent
    import data_agent.agent.llm_playbook as llm_playbook
    import data_agent.agent.quality_judge as quality_judge

    # Explicit fixed-input authors in both actual service modes.
    llm_intent._client = ScriptedClient(trace,authorization_oracle=G3_NATIVE_AUTHORIZATION_ORACLE)
    llm_playbook._client = ScriptedClient(trace,authorization_oracle=G3_NATIVE_AUTHORIZATION_ORACLE)
    quality_judge._judge_client = ScriptedClient(trace,authorization_oracle=G3_NATIVE_AUTHORIZATION_ORACLE)
    app = create_app()
    if args.model_replay == "m05-prefix":
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from tests.support.m05_transport import M05Transport
        from data_agent.llm.client import LLMClient
        from data_agent.llm.request_policy import ONE_SHOT
        preview_observed = threading.Event()
        def before_final():
            trace.append("preview_checkpoint", model_replay="m05-prefix")
            # Controlled local test barrier, excluded from performance claims.
            if not preview_observed.wait(120):
                raise RuntimeError("Browser preview checkpoint was not released")
        replay = M05Transport(before_final=before_final, trace=trace)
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
                "source": {"agent_loop": loop.__file__, "web_app": web_app.__file__}}

    @app.get("/__p7__/trace")
    def p7_trace():
        return app.response_class(trace.path.read_text(encoding="utf-8"), mimetype="application/x-ndjson")

    app.run(host="127.0.0.1", port=args.port, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
