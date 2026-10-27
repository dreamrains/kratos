# M05 最小纵向实施收据

后续状态：本收据保留首次自然诊断前的本地身份；diag01随后失败及当前修复见[首次诊断收据](2026-10-21-m05-first-diagnostic-review.md)，当前执行只见唯一计划。

2026-10-21；这是已授权实施的有限收据，执行顺序仍只归[唯一计划§10](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md#10-s5连续两次完整自然验收)。不改原输入、oracle、兼容裁决或验收分母。R1—R6尚未全能力完成；本次到达的是M05前两原提示的本地诊断出口。

## 实现及退出的责任

| 原问题/责任 | 当前唯一所有者及替换 | 本次证明范围 |
| --- | --- | --- |
| 主响应之前重复分类、方法决策；同步/流式重复编排 | loop._run_events及_model_round；旧_loop_impl/_stream_analysis_loop删除，默认prepare不再调用独立分类/方法LLM | 真实LLMClient同步及分片流→主提议→原计划/工具→接受答案；确认恢复及其他意图仍待当前协议覆盖 |
| 三路工具准入、预算、结果及回执维护 | loop._invoke_tool；_process_tool_calls仅排程；旧_execute_tools_sequential/_execute_single_tool/_execute_tools_parallel删除，before/after hook只获副本 | M05串行正常链、取消/过期frame、原SDK闭合/唯一账本反例；并行屏障及复杂恢复不能由本收据代签 |
| 模型抄SHA/revision及重复业务定义 | publication.turns本地RequestFrame、同一登记事务；BusinessSpec规范进原需求/计划，宿主沿原执行绑定派发 | v3请求不收模型SHA；错会话/取消/源变更/新增源/revision/owner拒绝；未知交付/错误metric/额外字段整提议回滚，连updated_at也保留 |
| 正确12/120仍需手动结果绑定，表达续问触发换源 | 原describe_dataset回执的sealed产品、原delivery投影；presentation与source变更轴分开 | 真实12条×10独立预期；第二轮零工具/不重算、数字/未知单位/证据边界不变，表达正文不同；原答案不可变 |
| 原错误丢类型、任意error导致前端锁死 | 原ToolResult及tool_issue、原RunStates终态；只对同义务/同源已知可恢复问题记录后继解决 | 当前M05及范围/身份负例；假设、确认与复杂工具错误全族仍待承接 |
| 等终稿才有可用结果、GET依赖运行线程ctx | 原回执落盘后products_changed；workbench.current_results显式消费该会话state，复用原核验器和Renderer | 独立HTTP GET在终稿前显示12/120；篡改原件隐藏；GET不再计算；正文接受后不重复展示未完成预览 |
| 内部协议维护和耗时不可辨 | 当前阶段公开schema、完整关键产品视图、原HTTP driver观测时点 | driver收到header即输出会话，单字节读取SSE并实时报告产品通知；只作观测，无新增调用或账本 |

新可执行会话answer_bindings.v3，旧v2只读显示/既有导出，不静默迁移或保留旧可执行runtime。ToolResult/原回执、一次开放审核、AcceptedAnswer仍是原责任链。封套只落同一原回执/结果产物，不另建事实库或完成账本。当前可提前核验复用的方法只有describe_dataset；其他方法保留原终稿必要核验，不能由本次试点宣布已迁移或删除。

## 验证与原件

- 实施前逐文件核同411源码/694完整清单，62项原dirty/untracked、索引原字节和.env摘要与交接一致；前像ZIP、baseline.json和index-preserved.bin见artifacts/s5-refactor-impl01。没有暂存、提交、推送或删除原件。
- 最新相关quick：artifacts/s5-refactor-r13，28 passed / 11.38秒，使用原run_regression.py；覆盖主客户端/App链、独立GET、身份/原子性/TopN元数据、SDK截止/闭合/账本，以及实时观察driver与launcher。固定模型及固定审核只验证接线和确定性计算，不签自然语义质量或耗时目标。
- 实际浏览器：artifacts/s5-refactor-browser03，m05_browser03，端口56833。先在终稿前看到“已核计算结果（2/2项），答复尚未完成”、记录数12、amount总额120及未知单位/描述性限制；随后两轮正文完成，第二轮业务表达有变化、无新版来源提示。刷新后两轮正文、12/120及2/2已验证结论保留；第二轮精确MD导出成功，浏览器实际点击导出且服务返回原件200。原生MD查看器未核，不能据此签完整S4视觉。截图/AX、HTTP/SSE、原票据/输入、run_state和全部会话原件保全。服务和具名端口均已关闭。
- browser03期间的产品源码与r13相同；其后只改HTTP driver实时观察及对应测试，r13已验证这些差异，不重跑未受影响浏览器链。真实模型调用0、远端MCP调用0；排练有测试专用终稿等待屏障，耗时不能拿来比较Provider性能。

所有失败保留：r01中断，r02—04接线/夹具及路径问题，r05较广quick为229通过/27失败；r07原反例将TopN结果n与parameters.n混淆后按真实算法澄清，原件不改；r10独立GET反例失败，r11原子回滚跨秒暴露updated_at变化；browser01环境不可达、browser02早期工作台为空。后续相关通过不能覆盖这些历史记录。r05的27失败包含旧入口/分类/模板夹具及确认恢复，尚未全部完成替代覆盖审结，保留具名清单；本次未删测试。未运行当前完整full-offline、完整S4或新正式S5。

## 有限出口及剩余工作

只为原M05前两提示准备一次新dirty快照诊断，12物理调用仍为拟议上限，主/辅助/一次审核共用；不是已获额度。冻结候选/原索引字节/输入/oracle/模型参数/目的地/31证据变量/HTTP＋实际浏览器路线，零调用预检后申请精确授权。拟议目录tmp/s5-refactor-diag01，保全artifacts/s5-refactor-diagnostic01；原window05、旧会话和额度不续用。性能≤7调用及60/120秒只观察，effort未变。

后续只按原失败和必要依赖承接其他方法/窗口/确认/假设，证明剩余替代责任及必要能力；当前BusinessSpec只适配all_observations，其他窗口明确拒绝而不猜测。完整M05/M02/M06不是逐个先绿的新关卡；一般技术债和重复测试全清不作前置。稳定候选满足唯一计划§10.2就准备正式S5，不延长审计。Provider、远端MCP、提交、推送均未授权。本次咨询不改变节点或实施边界。
