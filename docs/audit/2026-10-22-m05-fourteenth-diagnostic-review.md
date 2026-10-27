# M05 diag14-r2：原生入口真实诊断失败收口

2026-10-22。用户对精确申请明确回复“确认批准申请，请执行”。本批已经结束；不重试、不回退、不续跑，不修改实现或模型。历史失败轮数全部保留。

## 执行身份与结果

- 唯一根D:/Project/Daily/data-agent，main，HEAD 883297dad3fb1197b403c558516f6d4a74162ecb。冻结SHA `62669ac0bf94109f0526c13c08a9511fbf1fb6496c539d01a43c6687cf8580e1`；800完整候选、486源码清单文件、185项dirty在运行前后逐SHA核同。HEAD不是完整候选。
- 原始索引79274字节与保全副本逐字节一致，SHA `2b8691221d067a471defc320b1a85a982c603c870aa798695e7322392fd3b10d`；.env SHA `497e58d367806da3838396a3c1af3bf8d77685b91a3a8a6793e742ee00c39a42`不变，不打印或复制密钥。
- 模型openai/glm-5.3，端点https://open.bigmodel.cn/api/paas/v4，原M05前两提示及M01-sales.csv，20次共享物理调用上限。31个证据变量按冻结重定向；原HTTP＋实际IAB路线；驱动在任何上传前已核PTY stdin。
- 新目录tmp/s5-native-diag14-r2，端口56943，新会话82700a40e2f4。仅首提示执行，因业务要求未完成而失败；第二提示依赖blocked，未发送。完整原20提示中范围外18项未执行，合计19项未执行；不能签完整M05。
- 共享调用3次：2主流式调用＋1原一次语义审核，3次均已闭合，0Provider错误/SDK重试/回退/在途/远端MCP。两条流198、476块，完整响应与请求的原件SHA及会话归属均核同。首轮唯一completed终态；生命周期完成不等于业务通过。
- 有一份部分AcceptedAnswer：`ans_5725d802884086a4634dd48e1aecd47f69a03127e9edfd3f17b294b34b2ed413`，正文SHA `8bce2bfefec647184b1017133a9e9ad494e444beb39be93601765234fb5bd8bf`。正常自然两轮通过仍0，正式S5通过仍0。
- 准确PID24536/命令行/监听所有者核同后服务关闭，临时浏览器关闭；余17次失效。无暂存、提交、推送、源码/测试/配置/oracle修改。

## 原请求—工具—发布的实际边界

1. 第1次主响应选择真实`describe_dataset(name="M01-sales", record_count=true, sum_columns=["amount"])`；原生准入成功，在执行前登记原正式计划/需求，原生产者实际计算得到12条和总额120。旧diag13的全局JSON错层在本次未复发。
2. 第2次实际主请求的`execution_targets`同时提供父请求`rq_58091ea332f9bade975d`和计算子目标`rq_bced248952316365d2de`，两者对应同一原请求。`submit_answer.content[].goal_refs`是普通字符串数组，未声明只能引用父请求；实际公开说明还表示无需生成内部ID。
3. 第2次主响应提交3个正文片段（事实摘要、支撑观察、证据限制），每段引用这两个已经提供的目标。对两次完整原SDK工具参数进行独立jsonschema回放均合法，不存在diag13那种包裹层级/schema错误。
4. 宿主`turns.py`终稿准备却在存在request_root时把`current`缩为父请求集合，再用`set(goal_refs).issubset(current)`校验。因多带一个已提供的子目标，三个正文片段均记录`terminal_goal_ref`并全部排除。失败原片段逐字保留在答案issues及submission_trace中，没有转换、猜绑定或补写。
5. 原一次审核只收到原请求整体覆盖项，没有收到这三个被排除的正文片段。审核返回accept；宿主仍将父请求判为partial，发布真实12/120底稿和“部分开放说明未核；下一步建议未核”。该审核accept不能证明原模型摘要或语义合格。
6. 原驱动据实际requirement_outcomes判首轮失败，按冻结停止依赖次轮；没有人为继续发送第二提示，也没有以可见事实/AcceptedAnswer代签业务完成。

首要阻断的直接所有者是**宿主公开目标集合与终稿实际接收集合不一致**。宿主把内部父子责任暴露为可引用目标，却未用同一边界约束公开合同和准入；原生入口的删除工作没有消除这项结构性责任泄漏。这不是更换模型的证据，也不能靠逐句提示模型“只选父项”收口。本次所有主参数均满足实际SDK schema，计算成功；不可再把当前失败概括成模型持续错层。

本次也不能签其他语义质量：原摘要尚未经过原一次审核，次轮原答案基线投递/风格/原diag12无据对账升级的自然验证均blocked。原diag12缺基线与独立语义误判、其他历史失败及未核项保持，不因本次换入口而清零。

## 本地绿测漏掉了什么

原固定正常链的`submit_answer`内容没有显式goal_refs，走唯一父请求的默认绑定，因此quick120通过/1环境skip及Provider禁用浏览器两轮，只证明那个输入分支接通。它们没有覆盖“模型从实际可见父子目标选取引用”的跨接口反例。该遗漏属于合同/验证边界，不能用更多固定回答或不同模型掩盖，也不代表所有已核计算失效。

后续集中处理的有限边界应是原生终稿对宿主原请求/计划责任的所有权，以及公开合同—实际请求视图—准入校验使用同一可接受范围；保留父项覆盖、子项正式计算、原回执和一次审核。不得加适配层、引用修补器、提示补丁或第二审核。本收据不自动开始下一轮修复或新调用；涉及具体合同取舍时按唯一计划§10.3集中裁决。

## 实际浏览器与关闭证据

实际IAB先在同一新会话观察未完成状态；首轮后真实reload保留相同会话、12/120、未知单位、日期和限制，以及部分完成文字。工作台实际Refresh后显示2/2已验证测量、任务进度1/1，展开计算详情可见12条和120。原请求摘要失败，工作台事实可见不代签摘要完整。

冻结要求的第2轮精确reply MD不存在，所以该导出blocked，不用首轮或会话全量导出替代。浏览器receipt为failed，answer=failed、workbench/refresh=passed、exports=blocked_dependent_path；PTY检查点成功接收并退出，未复发旧EOF；控制台warn/error为0。

关闭时额外字节对比检查曾失败：`/p08-ledger`用read_text输出，把Windows磁盘CRLF归一为LF，因而与磁盘逐字节不等；该额外检查没有留存HTTP原字节。不重启服务补签该检查。原HTTP驱动两次闭合账本核验、磁盘3条调用的请求/响应SHA/块数、唯一会话和终态均独立核通过；这项核验脚本错误保留于ledger-closure.json，不冒充模型或Provider失败。

## 原件入口

持久目录`artifacts/s5-native-diagnostic14-r2/`：

- freeze.json、authorization-request.md、authorization-received.json、evidence-env.json、authorized-preexecution-check.json；diag14-r1失效原件不改签。
- native-boundary-replay.json：两次SDK实际响应拼接、独立schema回放、公开父子目标、实际root限定、全部原片段拒收及原审核decision。
- result.json、ledger-closure.json、candidate-after-batch-before-docs.json、service-closure.json、实际浏览器AX/截图/console。
- closed-run.zip：完整新运行原件（原输入、SDK请求/响应、账本、会话、计划/回执/部分答案、HTTP和浏览器收据），SHA `f7f35d8f75cdf5bdc543f6a6cd77d063a892654d8ca85c05f897d5f23f0dea78`。
- sealed-run-manifest.json：逐文件SHA；documents-before-closeout.zip：本次改写计划/交接/规程前的原字节。运行中冻结800/185保持，收口新增本审计文档后801/186；全部原dirty和索引保留。

正式S5仍须稳定同候选的完整离线、完整S4实际浏览器及两个独立完整自然批次，各批新精确授权。本次小诊断不能代签，也不为了本次封存重开全项目审计、105或可选多模型对照。
