# M05 首次重构自然诊断及必要修复收据

后续状态：diag02已经结束且失败，先前离线正常链证明存在工具可见性漏检，详见[第二诊断集中裁决](2026-10-21-m05-second-diagnostic-decision.md)；当前执行只见唯一计划。

2026-10-21。执行次序仍只归[唯一计划§10](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md#10-s5连续两次完整自然验收)。这是一次有界诊断的原件分析和获批范围内修复，不是新审计计划或调用授权。

## 真实结果

用户对freeze SHA `20d823e94ac7c18bb6a3548ae15cf1dde681df9939524fdd16378fe515c74988`明确答复“是”，据此仅执行tmp/s5-refactor-diag01、原M05前两提示、最多12次共享物理调用。授权和原件保全于artifacts/s5-refactor-diagnostic01，旧window05未续用。

| 项 | 原件支持的结果 |
| --- | --- |
| 业务交付 | 失败；首轮无已接受需求、无正式计算、无12/120产品或接受答案；第二提示blocked未发送 |
| 调用 | 12主/0审核，12派发/12正常耗尽流/0在途；下一派发被cap拒绝，未第13次外发；原件SHA/块数/同会话逐项核同 |
| 耗时 | 首次started至末次stream_exhausted为133.010秒；没有首个可用产品或接受正文时间；不得把失败更快称为效率改善 |
| 控制与浏览器 | driver按原预算拒绝规则global_stop；实际同会话ec9b3e5b86ee工作台为空，失败终态刷新一致；不补造driver未到达的视觉检查点 |
| 自动审计 | 原p08_scenario_audit verdict=failed；ledger_closed按原规则因denied记录为false。12个物理流本身全闭合不能改写此检查为通过 |
| 身份/隔离 | 执行期间699完整候选、索引原字节、.env均同冻结；Provider原件/运行/会话/日志/截图已ZIP和SHA封存；服务17612/端口56834已关闭 |

没有SDK失败、Provider重试/回退、失败会话续跑、额外范围、MCP、提交或推送。该批额度已结束，没有剩余授权。正式S5完整自然通过仍0。

## 原请求到拒绝点的具体边界

原请求明确计算订单记录数与amount总额；5份登记提议原字节见original-plan-proposals.json，未改成理想答案：

1. 第一份多了turn_proposal根的presentation_style；公开schema正确拒绝，保留原拒绝。
2. source_text拼接正文和文件行时丢换行，不是原消息连续片段；原文定位正确拒绝，不放宽原文/occurrence门。
3. statistic写为带说明的`rows(订单记录数)`等。公开schema只声明任意string，内部却要求精确quantity；错误延后到business_metric。
4. 第四份statistic已改成rows/sum/count，但delivery.kind为fact_summary；第五份改成result。公开schema仍认为任意string合法，内部DELIVERY_KINDS只接受限定类型，最后只向模型返回笼统invalid_required_delivery。之后6次tool_search未能解决该合同缺失，最终触及总预算。

前两项是模型非法提议被合法拒绝；后两项确认了宿主公开/执行合同不一致和能力视图不足。这个有限事实不证明全部系统根因或自然质量已经解决。实际模型选择run_python；首份本地固定回放直接选择describe_dataset，只签其接线，不能代签自然方法选择。

## 当前修复与本地证据

- TurnProposal的kind/statistic直接复用原DELIVERY_KINDS/QUANTITIES；公开window准确声明当前已适配的all_observations，不再把任意对象都呈现为可执行窗口。不改业务含义、不将陌生字符串猜成rows，不缩原需求分母。
- 当前可提前交付生产者的类型/统计量/参数合同进入实际主请求。describe_dataset的描述与核验枚举来自同一原生适配所有者；不让模型在未见合同前猜产品类型，不复制77方法联合schema或增加方法LLM。其他原方法仍可发现，尚未适配的责任保持未核，不据此退役能力。
- 5份真实提议无修改复制到tests/fixtures/s5-refactor-diag01。r14公开字段反例5失败保留；r15经实际registry边界返回具体kind/statistic错误并无登记副作用。r15相关quick 29 passed / 11.35秒，含真实LLMClient/App/同步/分片流、12/120、独立GET、表达复用、篡改、frame、原子回滚、SDK闭合和HTTP观察。原oracle未改，未删测试。
- browser05：新端口56835、m05_browser05，Provider禁用实际浏览器先见2/2项12/120及“答复尚未完成”，再核两轮正文/表达差异、刷新与2/2已验证结论；HTTP精确MD导出成功，原生MD查看器未核。全部原件和截图保全，服务22820已关闭。固定模型及固定审核只证明修复后正常接线，不能宣布自然诊断通过。

当前索引/.env保持，r05的229通过/27失败原件及其确认恢复/其他能力覆盖仍待迁移闭合；没有完整full-offline、完整S4或新正式S5通过。本次不处理一般技术债，也不为取得绿色恢复旧执行链。

## 下一有限出口

相关反例/quick/新实际浏览器闭合，立即准备tmp/s5-refactor-diag02、artifacts/s5-refactor-diagnostic02、端口56836的新候选精确冻结及零调用预检，再申请一次原M05前两提示、最多12共享调用。上批授权不沿用；≤7调用和60/120秒仅观察，effort不变。

若下一次获授权的独立诊断仍显示同一公开合同根因不收敛，先提出具体替代方案供裁决，不自动进入第三轮修补。完整M05/M02/M06、全库和全部测试整理不成为首个反馈的新前置；正式S5准入仍按唯一计划§10.2。Provider默认禁用；没有新真实批、MCP、提交或推送授权。
