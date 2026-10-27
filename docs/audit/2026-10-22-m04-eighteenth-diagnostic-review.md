# diag18-r1：M04原两提示真实诊断失败关闭

本批按用户精确批准的冻结SHA `a611b2f51b9b008b4fe239d22d8169821117adb6fe665bafdf1d9df447cf715a` 执行，使用原launcher、原HTTP driver及官方IAB实际浏览器，没有改源码、提示、模型、冻结、测试或oracle。阶段状态只归[唯一计划](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md)。

## 实际范围与停止

- D:/Project/Daily/data-agent，main，HEAD 883297dad3fb1197b403c558516f6d4a74162ecb；819完整候选/491实现清单/234 dirty，执行前、执行中、关闭后逐SHA核同。原索引79274字节逐字节相等，SHA 2b8691221d067a471defc320b1a85a982c603c870aa798695e7322392fd3b10d；.env只核摘要，保持不变。原件归artifacts/s5-native-diagnostic18-r1。
- 唯一Provider仍为openai/glm-5.3 / https://open.bigmodel.cn/api/paas/v4，max_tokens=65536、截止600秒、HTTP读超时670秒，one_shot、SDK重试0。31证据变量使用本批独立目录。没有继承旧会话、授权或额度。
- 全新会话9671509f70fe，仅执行M04原提示1及v1原CSV上传。提示1为failed；提示2、v2上传及依赖动作blocked，其他18原提示未执行。没有同会话续调或局部重跑。
- 仅1/20共享物理调用，1主/0辅助/0原一次审核；started、dispatched、stream_exhausted各唯一，5777流块完整，response_complete=true，0Provider错误/重试/回退/在途。请求SHA 1b53312c54f9e324f39cfd12031380d5f34ca44c48b91cc27155207045f04f2a，响应SHA bb0e5665dbce3e1da2573b086cf853d80a6f8e6f755ba87fa9ac647d4cfc1edd。
- Provider账本调用耗时111.471秒，prompt_tokens=5875、completion_tokens=5898（reasoning_tokens=5704），只观测性能。原一次审核、假设检验及自然终稿均未到达，不能评价其语义质量或补给通过分数。
- 原驱动接收failed视觉收据后退出；专属服务PID30292、驱动PID11644均已核退出，56957无监听，临时IAB页已关闭。19未用额度失效，Provider重新禁用；远端MCP、提交、推送均0。

## 原请求—实际响应—宿主反馈

实际主请求同时明确展示同一上传生成的M04-hyp-v1和M04-hyp-v1__raw，附有分析版及raw父版本的真实身份、上传SHA与父子谱系。describe_dataset公开合同允许当前真实数据名，不要求模型提供内部父子目标或身份字段。

一次完整SDK响应提出六个工具调用：describe_dataset(M04-hyp-v1)、describe_dataset(M04-hyp-v1__raw)，以及四个tool_search（compare_periods、read_file、create_chart、hypothesis）。六项参数逐一按**本次实际投递SDK schema**核合法，没有字段错层、猜目标ID或伪造数据名。

第一项正常计算并保存原回执：3行，amount合计50、均值16.666666666666668、样本标准差5.773502691896257，原观测窗2026-09-01至09-03、单位未知。第二项在原RequestFrame.validate_admission被`stale_request_source`阻断，原文“当前来源版本与原响应快照不一致。”；未执行raw计算。后四项保留early_termination配对消息，没有执行工具发现。会话唯一durable终态failed；1个成功回执、0假设集、0 AcceptedAnswer。

## 有限归因与责任边界

这次已经证实的是宿主来源快照检查与执行读域变化的混用，不能归为模型不遵循或开放语义审核失误：

1. 原上传反馈里的analysis/raw两份data_identity，与失败关闭后的workspace_meta逐字段一致；父版本、同一上传来源及原文件SHA均核同。没有新源上传或物理版本替换证据。
2. turns.py的`_request_sources`先以`workspace.list_datasets()`枚举来源，再并入active需求来源；但workspace.py的visible_datasets/readable按当前执行scope过滤该列表。
3. 首个原生生产者经原计划事务登记后，当前执行读域缩至M04-hyp-v1。raw是该分析版的父源，现有权限传递只沿父到派生方向，不因允许读子表自动允许读父表。于是后续准入重算得到的来源集合可从两项变为一项；validate_admission把**视域变化**当成**物理来源变化**。
4. 原需求及工具视图展示了raw真实对象，失败又发生在第二工具的来源快照校验，尚未进入它自身的必要交付/读取准入。这是控制面来源身份、公开可选对象与每调用执行权限尚未全族统一的问题。不能通过禁止模型选raw、提示提醒、别名、删掉原版本检查或把父子权限一律放开收口。

下一修复边界应仍归原RequestFrame/Workspace/原计划事务：稳定控制面来源目录与每工具实际读域各守原职责，原请求可见且真实的具名输入须走原宿主准入；同响应内前项合法登记不使后项获得虚假的stale判定，真正来源变化、错会话/错版及未授权读取仍硬拒。先以本批实际两describe与分析/父源/派生/独立对象的跨接口反例证明，再沿原正常链验证。此处只是本批失败的责任定位，**本批没有开始修复、另冻或新调用**；不重开全项目审计，不清零历史轮次。

R1/R2/R6仍不能签全族完成；R3的原生产者计算和R5的已存产品提前可见在本次有限接通；R4假设/换源及原一次审核自然链因前置失败未到达。114/38/26相关quick与browser03固定模型正面证据保留原适用范围，不能覆盖本次自然选择反例。完整离线、完整S4及正式预检保持原状态，正式S5仍需同候选两批完整自然验收，各批新精确授权。

## 实际浏览器与封存

已按用户要求读取tests/TESTING.md及验收规程，并使用官方IAB；此前Computer Use对Edge的应用权限拒绝仅是控制入口探查，不算项目失败或Provider尝试，未操作用户Edge页面。IAB首次直接URL观察需等待异步读取；从列表选中同一会话后失败通知与工作台出现，后续页面reload等待读取完成后核同，没有重复提示。

实际可见失败通知、工作台“已核计算结果（2/2项），答复尚未完成”、3条/50及单位未知、来源和限制。工作台Refresh及只读页面reload保持同一失败会话和已存计算；没有最终接受答案或两版假设审计。视觉收据answer=failed、workbench=passed、refresh=unassessed，整项failed；这里的终态刷新不补签未到达的第二轮依赖动作。console warn/error为空；上传picker、两版关系比较及实际失败上传回滚触发保持未核。

持久包：closed-run-originals.zip保存55运行原件及逐条SHA，ZIP SHA ab20ba017cf76b056d9ac19278477ae723f219eb53abf9254165cc689fc0a573。原完整请求/SDK流、实际schema、工具消息、原回执/计划/来源、唯一账本、HTTP逐轮证据、失败视觉收据/DOM/截图全部保留。机械审计failed；其余完整矩阵视觉missing/unassessed按范围外18提示保留，不能添作本次已执行事实。documents-before-closeout.zip保存下列收口文档修改前原字节；收口发生于服务/驱动关闭且完整819候选核同之后，修改文档不冒称冻结运行候选。索引及全部原dirty/untracked保持，不删历史证据。
