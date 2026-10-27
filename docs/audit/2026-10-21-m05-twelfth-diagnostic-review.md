# M05 第十二次真实诊断收口：合同接缝闭合，语义误放行仍在

2026-10-21；只签本次原M05前两提示诊断，不签完整M05/正式S5。唯一执行状态仍归[总计划§10](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md#10-s5连续两次完整自然验收)。本批不再修源码或提示、不准备diag13、不沿用余量。

## 1. 授权、身份与实际执行

用户在diag12精确申请后明确回复“确认批准，请执行”。冻结SHA 485041af8c774cef2c3f3627d98139915613e65471088e5cbd3adb04fedc1d7d，D:/Project/Daily/data-agent，main@883297dad3fb1197b403c558516f6d4a74162ecb；777完整文件/468源码清单条目/162 dirty，索引原字节SHA 2b8691221d067a471defc320b1a85a982c603c870aa798695e7322392fd3b10d、.env SHA 497e58d367806da3838396a3c1af3bf8d77685b91a3a8a6793e742ee00c39a42。执行前后完整候选、源码、status、索引原字节及.env逐项核同，运行中无源码/测试/提示/oracle修改，无暂存/提交/推送。

仅tmp/s5-refactor-diag12、新会话7fdc40536a92、原M01-sales.csv及M05前两提示；既有openai/glm-5.3/原端点，20次共享上限，one_shot/num_retries0。实际7次（5主/2原审核），5流全部完整耗尽、2非流式完整返回，原请求/响应SHA及会话核同，0Provider错误/重试/回退/拒额/在途。13次余量及本批授权已失效；专属服务PID28276/56859与临时浏览器已关闭，远端MCP始终禁用。

| 调用 | 实际动作 | 账本起止秒数 |
| --- | --- | --- |
| 1 | record_analysis_plan＋独立tool_search | 38.409 |
| 2 | record_analysis_plan纠正原提议 | 13.152 |
| 3 | describe_dataset，一次正式计算 | 11.778 |
| 4 | submit_answer首轮终稿 | 34.552 |
| 5 | 原一次submit_review | 44.784 |
| 6 | submit_answer，原子reuse＋style及改写终稿 | 102.912 |
| 7 | 原一次submit_review，含整篇style项 | 111.862 |

首轮终态148.392秒，第二轮215.962秒；真实describe产品事件68.099秒，先前41.986/55.682秒products_changed分别发生在查找/登记后，不能冒充计算交付。prompt128586、completion28038、total156624 tokens，只观测；没有达到20次才停，未发生额度拒绝，不能将失败归因于调用上限不够。

## 2. 哪些已得到真实验证，哪些没有

两个唯一durable completed、两个AcceptedAnswer。首轮原目标answered；第二轮原目标及style均answered，两答案issues空、audit_status=reviewed。**这只证明宿主机械状态，没有证明真实语义合格；正常自然两轮及正式完整通过仍0。**

- 首轮确实公开12条记录/amount总额120、未知单位、正式描述方法、当前范围、无因果/外推权限、解释/限制及未执行的条件建议；内容在所测范围可用，不据此签完整场景或工具历史协议通过。
- call5返回唯一submit_review并附514字符说明，三条reason为146/184/133字符，全部符合实际SDK合同并准入；旧text空值误拒未复发。伴随说明不进入公开正文。
- call6直接提出原结果reuse与role=style/style=manager/scope=turn，三个正文片段明确只归原结果目标；style保留原ID、原文、原目标关系，open_purposes空、必答claim0、同源版24上下文。实际请求已提供reusable_open_content及whole_answer_review合同，未自动猜正文归属；原一次审核确实收到第四个整篇style项，没有额外模型层。
- 第二轮未重算，describe仍只有一次，原来源版本核同，12/120和未知单位保持；没有重新触发旧knowledge错误归属或跨目标claim拒绝。
- call7四条reason为178/133/137/158字符，唯一typed返回、引用与结构都合法、全accept。当前失败不能再归为超长理由、没走工具、伴随文字、缺24上下文或style四个独立义务。

## 3. 仍然失败的内容及原所有者

第二轮公开原句：

> 数据基础干净：order_id 12 条全部唯一，order_id 与 amount 均无缺失，可直接作为对账与汇报口径。

> 数据无缺失、order_id 无重复，不需要先做清洗即可使用。

当前claims能证明快照行数、sum、唯一值/缺失与日期等描述统计，不能因此证明业务口径、源数据真实性/完整性、入账一致或业务用途已经适用。第一轮还明确保留了“记录数为行数，不代表业务订单实体的去重结果……业务唯一性未单独核验”；第二轮整篇改写没有据新核验取得这些业务权限，不能借“范围限当前窗口”“是建议”“另有证据边界”升级事实强度。

call7的真实reason把“唯一且无缺失”作为“数据基础干净”的支持，认为“对账汇报口径已限定当前窗口，无越界”；又以建议标签及未宣称已执行接受行动段，最后整篇style也判数字/范围/限制/等级未改。这与diag11对账适用性误放行是同一明确边界上的不收敛，不能改名为另一个机械根因。原一次审核已能看到24个claims的实际target/方法/统计量和原用户请求，仍作出错误语义判断。

本次否定的假设是：补齐原审核事实方法语义投影、返回合同及整篇style责任后，就足以让当前组合在该反例上可靠守住证据用途边界。可以证明其中两项确定性替换真实生效；不能证明全部合同、模型能力或架构普遍正确，也不能只凭一个反例断言唯一根因是模型或上下文长度。**不再自动改协议、堆提示/例外词表、叠加适配层或第二审核求绿。**

## 4. 控制失败、错误提议及原审计缺口

本次额外只读检查写错账本URL为/p08-provider-calls，返回404；原端点是/p08-ledger，冻结驱动本身使用正确路径。随后检查用HTTP文本与正在追加的磁盘字节做相等断言也失败，已改为原记录前缀核对，终局稳定账本按全部原记录核同。两次观察错误均保留，不是Provider失败，不重发提示；执行前原wrapper已断言账本不存在/会话空并核全部冻结身份。

**本次启动没有保持driver stdin，导致场景末浏览器回执input()遇EOF。** 当时7次全部闭合、两原提示已执行；驱动按冻结规则记录global_stop/untrusted_batch_state后exit1。该操作错误由本次启动造成，不归因于产品或Provider；未重跑、未续调、未另起会话，也不伪造visual_checkpoint_result。后续只完成已冻结允许的同会话实际浏览器/导出观察，独立视觉收据明确driver_acknowledged=false，不能把驱动批次改签通过。

首主提议有一次真实可恢复错误：goal.source_ref本身是实际提供的合法引用，但upload_bindings.source_ref填了goal local_ref而非原文ref；宿主request_source_ref拒绝，下一主响应改正后继续。这是原一次提议纠正，不能计作Provider重试，也不能将goal原文误称为未提供。

当前规范历史另有同一record_analysis_plan调用ID的“Previous turn ended early / repaired”占位与真实成功tool返回并存。原所有者AgentLoop._repair_broken_tool_sequence只扫描紧邻tool消息；本次实际第二Provider请求没有该占位，不能据此解释当前语义误判。该现场与对应成功返回已保存为canonical-repair-observation.json，不自动扩大成本轮补丁任务。

原冻结deterministic auditor exit1，s5_eligible=false：tool_pairing_closed失败（declared4/answered5）、export_dual_artifacts失败（conversation=True/publication=False，files2）、tasks_terminal失败（active_plan_registered）；包括browser:M05:scenario_end和numeric_claim_consistency等原必需评估仍unassessed。其他未执行18原提示分母保持。不因独立实际浏览器观察或MD一致而补写旧driver成功记录，不改oracle或补未冻动作求绿。

实际浏览器独立核到提前2/2/未完成标签、两轮正文、第二轮错误表述、同会话重载/Refresh工作台2/2及第二确切reply的UI/HTTP MD。两个原件正文逐字等于同一第二AcceptedAnswer，console warn/error0；视觉answer=failed，workbench/refresh/exports=passed，总体failed。75个运行原件及SHA归artifacts/s5-refactor-diagnostic12/raw-run.zip，另保留完整SDK/审核回放、两答案、账本、截图/完整AX、控制错误与冻结后身份；一致地复制错误内容不是内容质量通过。

## 5. 集中止损与有限替代方案（待裁决，不实施）

原单循环/单工具内核/RequestFrame/原需求计划/ToolResult回执/一次审核/唯一AcceptedAnswer保持。当前停止自动修源码、提示和诊断准备；diag01—12均结束，不因本轮调用少就续用13次，当前无新Provider/远端MCP/提交/推送授权。

建议先决定下面的具体方向，再决定是否实施或另冻调用；不同时展开新一轮全项目审计：

| 方向 | 具体工作与退出 | 收益、代价及风险 |
| --- | --- | --- |
| A：推荐先做原审核模型的适用性对照 | 保持当前源码/合同，选定一个具名且已有可用配置的替代模型；用本批原call5正例与call7完整反例及原schema，各最多两次，共最多4次新物理调用，核是否既接受有效内容又拒绝无据业务用途。模型/目的地/原件及上限另精确授权；仍不签M05/S5，不自动再换模型或加额。 | 用原真实封包区分当前审核能力与宿主机械接缝，避免再改返回协议。更换单审核模型不增加审核层，但可能增加延迟/成本；几次对照不能证明整体可靠，也不能保证主Agent产出可用，若失败就保留不适用结论。候选模型尚未选定，本批不擅改配置或另调Provider。 |
| B：若坚持当前模型，裁决原目标的证据投影范围 | 将“同业务范围24个辅助剖面默认进入模型视图”改为“按原目标/当前问题提供必要事实，额外剖面须被明确需求承接”。只替换原RequestFrame投影与消费者，不增加过滤适配层/词表；原产品原件、必要事实/范围/限制及明确额外分析能力必须保留。原反例和同源正常链后再独立新冻。 | 本批错误确实大量借用未请求的唯一值/缺失/常量剖面；减少默认投影可能降低误推断机会，但这只是待验证假设。即使只给12/120，当前模型仍可能无据升级；投影过窄也会损伤解释质量，不能预称解决或用理想夹具代签。 |
| C：保守保持现状 | 不新增调用/重构，只明确当前首轮内容有限可用、次轮语义失败；暂停正常两轮交付与上线声明。 | 无新调用/迁移风险，但原M05目标仍未达到，不能删除失败分母或签S5。 |

不能以“改用更严提示再试”“schema再加几项”“多一个judge”替代本次集中裁决。EOF/原文引用定位/工具历史配对及正式已知生命周期缺口需要分别记账到原责任，不把它们冒充这次语义根因或新增无界前置。当前完整full-offline、完整S4、R1—R5全家族/R6条件迁移和同候选两批正式自然矩阵仍未签；原439/178、833/25、F5及其他具名历史缺口保持，105不重开，性能A/B/C未批准。
