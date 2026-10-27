# M05第十次诊断：计算与提前交付成立，开放发布未闭合，触发集中止损

日期：2026-10-21。阶段/下一步只见[唯一计划§1/§10](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md)。本文是原件、责任和待裁决替代方案，不是新的实施授权或并行计划。本批后没有改运行源码、提示、测试、oracle或Provider配置，没有准备diag11。

## 1. 精确批准、候选与结果

用户对diag10精确申请回复“确认批准申请，请实施”。本批freeze SHA `1fe8a98d8045dedfe1540628737048180d108547043d9b71315e0383b99a34bd`；D:/Project/Daily/data-agent，main@883297dad3fb1197b403c558516f6d4a74162ecb，755候选文件/450源码清单/138 dirty。原M05前两提示一次、原M01-sales.csv/独立oracle、20次主/辅助/原一次审核共享上限、HTTP＋实际IAB、既有openai/glm-5.3端点和配置均冻结。全部旧批授权不继承。

执行前、批次后文档改变前，完整候选、原索引字节、dirty、.env、SDK环境与封存文件均核同，见`artifacts/s5-refactor-diagnostic10/{pre-execution-identity,post-batch-frozen-identity}.json`。原索引SHA `2b8691221d067a471defc320b1a85a982c603c870aa798695e7322392fd3b10d`；.env SHA `497e58d367806da3838396a3c1af3bf8d77685b91a3a8a6793e742ee00c39a42`。31证据变量隔离，密钥只读未打印，远端MCP禁用。

| 项目 | 实际结果 |
| --- | --- |
| 执行实例 | tmp/s5-refactor-diag10；PID16592/port56855；同一新会话dbfc4adaad09 |
| 物理调用 | 7次：5主、2原审核；0辅助、0重试、0回退、0Provider错误/拒额、0在途 |
| 流与原件 | 5流正常耗尽、2非流式正常返回；请求/响应原件SHA、块数/归属核同，唯一账本闭合 |
| 首轮 | HTTP及durable completed、1 AcceptedAnswer，但原需求coverage=partial |
| 第二轮 | HTTP及durable completed、1新AcceptedAnswer，旧结果目标与新表达目标均partial |
| 计算与复用 | 记录数12、amount sum120、单位未知、描述性等级正确；仅1次describe，同源版复用，无重算 |
| 实际浏览器 | 终稿前2/2已核12/120并标“答复尚未完成”；最终两轮partial可见、工作台2/2、刷新同会话 |
| 精确MD | 实际UI和HTTP均导出第二确切reply，两个MD正文逐字等于第二AcceptedAnswer，包含其未满足项 |
| 批次判定 | 两轮正常自然通过0；完整M05/正式S5通过0。原确定性auditor exit1，不拼通过 |
| 关闭 | 服务/端口已关，临时浏览器关闭；13次未用额度失效、授权结束，无新调用/提交/推送 |

首reply `reply_d2009f0fe4f84c9c91aec13a1003d206`；第二reply `reply_afb82e4bfb504fb6bb6511808f5180e7`。第二轮能够沿原计划复用计算，不代表开放内容已完成。AcceptedAnswer是持久接受对象，其coverage仍须逐项核定；completed不能代签内容。

## 2. 原始流程与实际改进范围

| 调用 | 类型/行为 | Provider耗时秒 | 结果 |
| --- | --- | --- | --- |
| 1 | 主：record_analysis_plan | 34.801 | 把datasets/statistics误放到describe的method_parameters，原合同定位拒绝，call/correct_proposal，无半计划 |
| 2 | 主：record_analysis_plan | 5.330 | 主Agent纠正为真实name参数，rows/sum正式计划接受 |
| 3 | 主：describe_dataset | 5.222 | 原工具产生12/120及同回执核验上下文，工作台2/2提前可见 |
| 4 | 主：submit_answer | 22.818 | 开放内容进入原PublicationService；knowledge片段本地拒绝，2片段交一次审核 |
| 5 | 原审核 | 85.289 | 2条accept提议、身份/证据引用正确；reason超500，二者未核 |
| 6 | 主：表达续问submit_answer | 111.337 | 无新计算，复用原事实；有knowledge及条件行动范围拒绝，2片段交一次审核 |
| 7 | 原审核 | 96.753 | 2条accept提议；解释reason超500未核，限制reason合法并接受 |

首轮客户端在158436.687ms观察到唯一终态，第二轮208792.402ms。Provider用量输入108976/output28670/合计137646 tokens；这些是7个请求累计，不是峰值上下文。两次审核约182秒、表达主调用约111秒；不据此擅改模型/effort/timeout或性能门。实际tools同紧凑UTF-8口径：首阶段49118字节、登记后28238，审核无tools；≤7或60/120秒仍只观测。

HTTP记录products_changed约43.94/49.56秒，事件名不单独证明完整产品就绪；实际浏览器于08:19:35.789 UTC明确核12/120/未完成。原件含其时间、DOM与截图，不把事件时点冒充视觉时点。

diag09的首请求参数拒绝本批未再发生；所有调用完成。首次方法参数错误得到原typed局部纠正、正确产品被实际自然主链执行/投影、同版表达不重算，这些有本批证据。它们没有证明整个公开回答链闭合，也不证明全部R1—R5/其他方法完成。

## 3. 审核合同的确定性断点

原件：`provider-requests/0005-{request,response}.json`、`0007-{request,response}.json`。用原`_audit_document/review_parts/text`只读重放，未修改模型响应、未截断reason、未调用新模型，见`audit-validation-replay.json`。

| 原审核行 | 模型提议 | reason字符数 | 原宿主上限/实际归宿 |
| --- | --- | --- | --- |
| call5/s3p0 interpretation | accept | 732 | 500；invalid_text→unassessed |
| call5/s4p0 limitation | accept | 626 | 500；invalid_text→unassessed |
| call7/s4p0 interpretation | accept | 541 | 500；invalid_text→unassessed |
| call7/s6p0 limitation | accept | 463 | 500内；接受 |

两次snapshot/draft digest核同，4条evidence_refs都在对应part的需求/claim范围内；不是枚举拼写错误、快照漂移或未定位引用。原`audit.py`把reason交`text(limit=500)`，失败仅将该行回退“开放片段审核不可用”，没有把未核语义授信；安全门本身没有被绕过。

当前审核请求仅以散文要求schema/摘要/decisions/定位，未提供reason的500上限，也没有SDK输出schema；局部invalid_text原因又没有进入原审核返回的具名issue，仅保通用未核。**因此不能再将其笼统称自然内容质量不足；这是实际模型可见返回合同与宿主机械准入不完整对齐的证据。** 仍不能从模型的accept直接签语义通过，4行的内容是否充分是另一层审核问题；本批只证明3行因机械长度未进入接受。

## 4. 开放目的与表达证据归属：合法拒绝，继承边界待裁决

原`PublicationService`保留逐目标检查，不猜内容应改成哪个purpose：

- 第一答复1个、第二答复2个knowledge片段引用原结果目标；该目标无明确knowledge义务，计算上下文默认只支持interpretation/limitation及有条件的建议，故`unrequested_purpose`。不能将这些拒绝直接改写为宿主误拒，也不能把knowledge静默改成interpretation。实际typed终稿仍统一提供四个purpose枚举，目标适用条件分布在宿主发布检查/视图中。
- 原结果目标有24个同回执已核解释claim；表达目标的claim/context集合只含12/120两个必答claim。主Agent的conditional_action片段引用两个目标，并引用这两个claim及同回执日期范围claim `c_defec8d30e73244014bb24d2`。
- 表达目标明确要求conditional_action时，原规则优先该显式开放义务；原结果目标不再作为隐式建议上下文的supported owner。日期claim虽然属于同源版的原结果目标上下文，却不在表达目标的两个claim内，故`unbound_text_claim`、该建议未进入语义审核。

这不是缺数据、计算错误、源版串用或JSON损坏。究竟应继承“原目标当前已核同范围解释上下文”，还是只限“此前已公开/必答两项事实”，是表达复用的产品/合同边界；不能通过放宽所有claim或文字相似度决定。原审核仍必须检查新的开放内容，未审首轮解释不能直接继承为已接受语义。当前结果不授权改覆盖分母、自动改目标/引用或把partial升为answered。

## 5. 原审计/历史缺口与证据限度

原auditor exit1。其运行层矩阵终态/账本检查通过，session仍报`export_dual_artifacts`（conversation=true/publication=false）及`tasks_terminal`（active_plan_registered残留）。本批前缀只冻结refresh和精确第二reply的MD，完整M05其余导出/生命周期未执行；这两个原检查结果保持，不修改oracle、不补做未冻结动作求绿。独立核出的两轮partial及缺实质解释/条件建议已经足以否定本批正常内容通过，不能用原审计未单列该缺口来签通过。

完整原件67文件、原输入、原账本、流/非流式响应、会话、计划/接受答案/精确导出、实际浏览器和原审计归持久`raw-run.zip`及SHA清单。运行前后755候选/450源码/dirty/原索引/.env核同；之后仅允许更新本记录/唯一计划的状态，原freeze和收据不追改。

原195项quick仅证明已测结构/接线，不覆盖此次超长审核返回与跨目标引用组合的自然选择；不增加理想响应夹具代签。439项261过/178失败、833项808过/25失败、full-offline/完整S4、其他家族及F5等保持。105退役不重开，性能A/B/C未批准。账本无Provider失败，没有新调用/提交/推送授权。

## 6. 止损与具体替代方案：待集中裁决，不实施

按原保守记账，diag08后整链收口第1轮，diag09后空allOf纠正第2轮；diag10独立诊断仍未收敛公开合同链。**停止自动第3轮，不再写补丁或申请下一真实批。** 本批证实计算/参数纠正/提前产品有进展，否定“主终稿typed化和固定合法审核轨迹已足够证明开放发布合同完成”的假设；不扩大成另一次无界架构审计。

建议只集中裁决以下同一发布边界内的两项，复用原所有者：

1. **原一次审核也采用真实typed返回合同。** 由现有audit定义同时提供SDK结构和宿主校验；reason沿原500上限，裁决枚举、part定位、证据范围明确。snapshot/draft身份由宿主绑定当前原请求，模型仍只作逐片段语义判断及实际证据定位；不增加审核层数。原审核局部失败沿既有issues保code/path/part_id，公开仍给安全缺口。替换散文JSON返回/模型回填摘要身份及通用“不可用”吞机械原因的责任，保留原件/严格拒绝/一次额度。收益是删去隐藏机械任务；风险是当前Provider的typed审核通道仍需离线SDK核验和新有界实测，不能承诺自然语义必过。
2. **表达复用明确采用哪一个解释证据边界，并同源公开purpose/引用适用集。** 推荐仅沿原typed reuse关系继承原目标当前已核、同来源/版本/方法/参数/业务范围的解释上下文；不继承未审开放结论、不拉全snapshot、不增来源或必答分母。原发布所有者向当前RequestFrame投影允许集，SDK展示能表达的结构/静态限制，动态目标/权限/范围继续原校验；不增加回填字段或猜映射。收益是原结果的表达/行动说明可在原证据范围重写；风险是必须区别原目标核验上下文与仅已发表事实，越界/换版/新增显式独立行动仍拒绝。

若用户选择更保守的替代，表达目标继续只限已公开/必答事实，额外核验上下文只用于原结果目标独立片段；同时实际合同需明确该范围并保留未满足表达义务。它减少继承边界，代价是更强的逐目标内容路由及可能的解释损失，不能把损失签成原M05通过。两种选择均不放宽审核、长度、引用、事实或覆盖oracle。

获得集中裁决后，有限实施先只读回放本批原审核与跨目标反例、再贯通原两轮/浏览器；达到原有限出口才新冻/新授权。此处没有实施该提案，没有准备diag11，也没有授权任何调用。
