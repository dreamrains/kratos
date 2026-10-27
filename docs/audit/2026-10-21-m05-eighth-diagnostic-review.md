# diag08：M05 原两提示真实诊断收口

2026-10-21，Asia/Shanghai。当前执行状态只归[唯一计划§10](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md#10-s5连续两次完整自然验收)。本记录保留已结束真实批的证据与有限分析，不授权下一次调用或成为另一份执行计划。

## 结果和授权结束

用户精确批准 freeze `sha256:a865b9fe5c7d395e30d59a583cae483b1492b4a10a5a6b2a18ea485c5aaf6b1b`、`tmp/s5-refactor-diag08`、原 M05 前两提示、原 CSV/oracle、HTTP＋同会话实际浏览器，以及最多20次主/辅助/原审核共享物理调用。授权原文及目的地见[authorization.json](../../artifacts/s5-refactor-diagnostic08/authorization.json)。

**本批失败并已结束：第一提示 failed，第二提示 blocked、未发送，0 份 AcceptedAnswer。** 5次主调用、0次辅助、0次审核；5次正常流耗尽，无 Provider 错误、额度拒绝或在途。未触及20次上限，剩余15次失效。不存在重试、回退、失败会话续跑或新的批次。远端 MCP、提交、推送均未启用。

会话 `0b92c60fe9c1`，唯一执行轮 `t_3431f1`。原驱动在账本闭合后等待实际浏览器收据；回填的是 **failed**，驱动以 ordinary scenario failure 收口，进程退出0不能解释为业务通过。原审计器退出1、verdict=failed、s5_eligible=false；原两提示分母未缩减。正式完整自然通过仍0。

## 身份与原件

- 唯一开发根 `D:/Project/Daily/data-agent`，main@883297dad3fb1197b403c558516f6d4a74162ecb；冻结候选747完整文件、446源码清单、129 dirty/untracked。HEAD只是历史基线。
- 执行前逐项核完整候选、源码清单、dirty原文、runtime、原索引字节、.env及封存文件；批次结束、任何计划文档修改前再次核同，见[post-batch-frozen-identity.json](../../artifacts/s5-refactor-diagnostic08/post-batch-frozen-identity.json)。候选在运行中未改。
- 索引原字节与 `index-preserved.bin` 相同，SHA `2b8691221d067a471defc320b1a85a982c603c870aa798695e7322392fd3b10d`；.env SHA `497e58d367806da3838396a3c1af3bf8d77685b91a3a8a6793e742ee00c39a42`。未暂存/提交/推送或清理其他工作树。
- 31证据变量在项目导入前全部重定向，既有 Provider 仅在本批精确预检后启用；原 launcher/driver、模型、端点、输出预算、100万上下文、600秒超时及原停止规则固定。
- 原 run 的58份文件逐项复制并逐字节核对到[raw-run.zip](../../artifacts/s5-refactor-diagnostic08/raw-run.zip)，归档 SHA `628862053399cc3a60614ffcec522496b36d931196d9e837ec222de9f2466106`；见[原件清单](../../artifacts/s5-refactor-diagnostic08/raw-run-manifest.json)。全部真实请求/流块、HTTP事件、CSV、会话、状态、工具原件、冻结快照/patch保留，不能只依赖 tmp。
- 每次 started/dispatched/stream_exhausted 成对，原请求/响应 SHA、块数及 response_complete 均核同。块数依次1402、20、516、114、1745；只有一个 SSE turn_end，durable 状态 failed，工具声明与返回6/6。见[账本核对](../../artifacts/s5-refactor-diagnostic08/ledger-reconciliation.json)、[执行摘要](../../artifacts/s5-refactor-diagnostic08/execution-summary.json)及[原审计器结果](../../artifacts/s5-refactor-diagnostic08/scenario-audit.json)。
- 确认无在途、驱动退出后，核 PID13368 命令归属并关闭本批服务；56850已无监听，服务父进程退出。临时浏览器页在中断后已不存在，未另开服务或页面续跑。原授权/预检/冻结文件未改写。

一次零调用 HTTP 检查最初误将 `/p08-freeze` 的传输字节 SHA 与磁盘 CRLF 文件 SHA直接相比而断言失败。派发前独立核明：服务的 read_text 只将 CRLF 转 LF，返回 JSON 与原冻结完全相同，响应字节也恰等于该换行归一化；磁盘仍为获批SHA，账本仍为空。检查更正与原响应保留在[service-pre-dispatch.json](../../artifacts/s5-refactor-diagnostic08/service-pre-dispatch.json)。没有重冻、修改候选或重试真实调用。

## 原请求到失败的具体链

原第一提示仍要求当前 `M01-sales.csv` 的订单记录数和 amount 总额；CSV SHA为 `1e6629876a79225fceac0b2dc0f1d16071e532ca989b842c0489afc082f8e59d`，独立 oracle 是12行、sum=120、单位未知、同来源/范围的描述性证据。未改成其他统计量或只验总额。

| 调用 | 实际行为及结果 |
| --- | --- |
| 1 | 同一响应并列 tool_search 与 record_analysis_plan，违反原登记独占批次合同；两项都收到 early_termination，无工具副作用。不能把该搜索计为成功发现。 |
| 2 | 只登记计划，但 changes 缺 op，并额外提出非必答 count；真实公开结构校验返回 invalid_tool_arguments 和 path，未接受这份计划。 |
| 3 | 模型删除 count、补 op 后登记成功。sum 范围为 metrics=[amount]，rows 范围为 metrics=[order_id]；原登记事务接受两项交付和一个 describe 步骤。 |
| 4 | describe_dataset 实际执行一次，原件确有 shape.rows=12 和 amount.sum=120。主会话产品视图只有 amount sum 对应已声明交付，rows 未匹配到声明。 |
| 5 | 模型调用 record_answer_targets，显式绑定总额及行数两个真实目录ID；第二个绑定触发 delivery_mismatch，recoverability=stop，本轮 failed。没有走到 submit_answer 或一次语义审核。 |

公开输出及工具参数原样提取到[public-model-output.json](../../artifacts/s5-refactor-diagnostic08/public-model-output.json)，不以模型解释推断事实，也没有摘录内部推理。第5次之前实际提供视图中，行数事实 `c_459c1870c294e1fdf8563235` 的 declared_delivery_ids=[]；总额 `c_eb1708fce781537a5bc4fefd` 则已对应 `dl_aa4a96e8c4453e8328a95b1a`。

### 已证事实与有限归因

1. **登记、生产者及匹配的合同没有闭合。** 原计划接受 quantity=rows 且 metrics=[order_id]；describe 的行数产品没有列度量。`analysis_plan_contracts.py:227—244`只拒未知统计量或必须列统计量缺列，没有拒 dataset 统计量携带不适用列；`deliveries.matches`在267行要求声明列是产品列的子集。因此登记接受、工具确实算出12、绑定仍不可能通过。这个差异不是新的业务需求，也不能靠忽略 metrics、把 rows 改成 count、猜意图或改 oracle 掩盖。
2. **局部发布的改动未覆盖执行产品绑定失败。** 终稿 PreparedDraft/PublicationService 的局部保留路径在本批未被调用。`requirements.record_execution_targets:360—361`遇一项不匹配便抛错，现行错误政策把 delivery_mismatch 作为 stop；整轮在终稿前结束。总额事实仍留在计算产品中，但没有成为 AcceptedAnswer。不能声称终稿局部保留已经解决这条链。
3. **提示/查找效率和开放内容质量本批均不能签通过。** 搜索与登记同批被原规则拒绝，随后两次修正登记；无终稿、无审核，所以解释、限制、建议、第二轮表达变更、同版复用及精确导出均未得到自然正证据。本批没有再次撞到 diag07 的外层进度/错目标终稿门，也不说明这些旧修复无价值。

本批否定的是“当前规范记录与生产者统计量声明已经足以闭合这份自然计划”的假设。它不证明网络、模型能力、20次预算或算法本身是根因；不能把目录有12/120或离线191通过解释为正常交付。

## 实际浏览器与性能观察

同一会话实际 IAB 可见失败提示、当前产品 **1/2**、amount sum=120、单位未知、暂无已验证结论。工作台 Refresh 后相同；整页 reload 后先显示 Discover，再 Refresh 恢复同会话 Plan/1项产品和失败提示。见[视觉收据](../../artifacts/s5-refactor-diagnostic08/visual-M05-end.json)、[刷新后的截图](../../artifacts/s5-refactor-diagnostic08/browser-after-reload-refresh.png)及同名 AX 原件。

视觉结论：answer=failed，workbench=failed，refresh=passed，exports=unassessed。失败依赖路径没有有效 AcceptedAnswer，未将失败提示导出冒充原必需答案导出。上传由冻结HTTP路线完成，picker未核；终稿前实际浏览器产品未及时捕获，保持unassessed。不能将 HTTP products_changed 当成已核的提前浏览器交付。中断后浏览器绑定不存在，未补造 console 记录。

首轮 SSE turn_end 客户端观测为90.364秒；计划后 products_changed 在50.287秒，describe结果后的通知在63.961秒，前者不能算实际计算完成时间。5次请求累计 prompt_tokens=173816、completion_tokens=4601、total_tokens=178417；输入是逐请求累计、包含重复/缓存上下文，不是唯一输入量或计费金额。性能仅观测，没有新增硬门。未触20次上限，不能以增加额度解决本次提前 stop。

## 下一有限范围与保留边界

下一范围只围绕该原反例的必要所有者：先在原计划/真实生产者合同中统一 dataset/column 统计量的业务含义，让不适用声明在接受前以定位错误拒绝；沿原产品匹配和局部错误政策核清独立正确交付的保留，不增加适配层、模型回填或提示特例。保留原参数先回放，再验证合法原两提示。非法字段不得静默删，来源/版本/权限/范围检查不得放宽。

“在原登记处拒错并由同一合同生成产品含义”可在既有批准的同源合同目标内考虑；代价是复核 rows/calendar_days 与列统计量的现有断言和必要覆盖，不能只加 rows 特判。“继续补提示、增恢复轮次或加额度”不减少此处接受/消费差异，不推荐；另建 planner/judge/账本或整树重写也没有本批依据。本次只执行并收口已授权诊断，未改运行源码或自动启动下一修复轮。是否已触同根因两轮止损须按原修复归属核账，不因新批号重置，也不以批数直接冒充同根因轮数。

完整 full-offline 未运行、旧扩展833仍808通过/25失败；完整S4、其他方法/确认恢复及F5等具名缺口保持。R1—R6尚非全能力完成，105不重开，性能A/B/C未批准。diag01—08累计63次物理调用，两提示完整自然通过仍0；下一真实诊断或正式批都必须全新精确冻结和授权。
