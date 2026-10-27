# M05 diag17-r1：原两提示有界诊断通过，冻结候选核同

2026-10-22。用户精确批准freeze SHA `73a2154930d25e2b692b147d61258efa1b62a89ba686f8f99f5e450575602e38`，仅M05原前两提示一次真实诊断，最多20次共享物理调用，按冻结HTTP＋实际浏览器路线及停止规则执行。不重试、不回退、不续跑；远端MCP、提交、推送禁用。

**结论：本次冻结范围内的原两提示真实诊断通过，执行前、执行中和关闭后的完整候选核验均一致。** 共5/20次共享调用（3主、2原一次审核），全部闭合，Provider错误/重试/回退/在途均0；15次余量失效，专属服务、驱动及临时浏览器已关闭。只证明所选两提示和实际操作，不签完整六轮M05、完整S4或正式S5，不改签diag16单一文档漂移及任何历史失败/修复轮数。

## 冻结身份与原件

唯一根D:/Project/Daily/data-agent，main@883297dad3fb1197b403c558516f6d4a74162ecb。812完整候选/489实现清单/197 dirty；完整候选ZIP SHA `4385fc3fdc09ebfd30181c68386a345910701f00e50162d7c6cfc9eeaaddd87e`。原索引79274字节及SHA `2b8691221d067a471defc320b1a85a982c603c870aa798695e7322392fd3b10d`、.env SHA `497e58d367806da3838396a3c1af3bf8d77685b91a3a8a6793e742ee00c39a42`保持，暂存0，全部原dirty/untracked保留。产品文档69174字节/SHA43c2ef13b992b2321ca9db289d94c0143b68c88b3367f6e05b37d1c081cb288e保持，只纳入本地完整候选，不发送模型。

全新tmp/s5-native-diag17-r1，端口56952，会话60636455a056，唯一provider-calls.jsonl；全部31证据变量先重定向。原openai/glm-5.3及https://open.bigmodel.cn/api/paas/v4，max_tokens65536、宿主600秒、HTTP670秒及其余冻结配置保持。原合成M01-sales.csv SHA `1e6629876a79225fceac0b2dc0f1d16071e532ca989b842c0489afc082f8e59d`，仅原事实摘要及保持数字/范围/限制/证据等级的业务负责人改写两提示，没有新探针或提示。

首次人工服务核验把HTTP文本与Windows CRLF原文件直接比较而失败；只读核定为原Flask read_text的通用行尾规范化，完整JSON和磁盘freeze SHA均精确一致，原HTTP driver本来也核完整JSON。未修改freeze、launcher、候选或输入，没有重发/重试Provider；该操作记录归service-preflight.json。

本次未改生产源码、测试、配置、模型、原schema或oracle。原Renderer本地证据仅在同实现/输入/方法/oracle范围复用，没有重跑整库或可选模型对照。收口文档前像先封存，后续只新增本审计并更新唯一计划、交接和规程；最终现场身份另存post-closeout-identity.json，不能用收口后的文档身份覆盖原冻结。

## 实际调用、内容与基线

| 调用 | 实际SDK动作 | 唯一终态 | 耗时秒 |
| --- | --- | --- | --- |
| 1 | describe_dataset | stream_exhausted | 20.096 |
| 2 | submit_answer | stream_exhausted | 43.847 |
| 3 | 原一次submit_review | completed | 70.786 |
| 4 | rewrite_answer | stream_exhausted | 36.851 |
| 5 | 原一次submit_review | completed | 118.295 |

5份完整原SDK请求/响应各按其实际提供schema独立核合法，num_retries均0。每调用started/dispatched/唯一终态、原件路径/SHA、流完整标志及块数核同；最终HTTP与磁盘账本事件一致，无未知在途。Provider报送prompt/completion/total tokens为68364/15445/83809，调用耗时合计289.875秒；只观测，不改参数或新增性能门。

首轮仅一次真实describe，交付12条、amount原始总额120及未知单位/日期范围/必要限制。独立csv.DictReader、Decimal、集合和statistics.stdev核同：12行×4列，全部amount=10、均值10/样本标准差0，order_id及date各12唯一值，日期09-01—09-12，channel仅all，字段无缺失。业务唯一性/完整业务集合未核，退款取消未调整，单位未知及未作因果/推断/预测验证均保留。

第一接受对象ans_b56e5fb8596541d07abd58f5e14fea602a13512a8a801ff51b84c789fc5855ec，正文1154字符。第二轮主请求和原一次审核均收到其精确正文、原ID/SHA，没有重算。第二接受对象ans_ccf84cbbaae302e2957d7e940236af143c7383add69f9da3040fae39fe568737，正文1045字符；两个答案有效outcomes均answered、audit_status=reviewed、issues为空。request/style支持引用进入同一AcceptedAnswer且指向实际发表内容。两个原一次审核接受全部9个开放片段及各自覆盖/风格裁决，本批没有自然触发局部拒绝分支，不能外推该分支或多模型已通过。

每份新答案的两项claim共享一张两行指标表和一份来源/日期/三条限制，逐claim ID/值/单位/所有者及实际body区间核同。模型正文均从offset310开始，原位追溯保持。没有改历史接受答案，也没有删除模型正文自身重复数字/限制的段落；不对不同真实回答的全文长度作排版收益归因。

## 内容裁决、质量意见与实际浏览器

按已冻结五维0/1/2锚点，两答均为需求覆盖2、口径方法2、有效解释1、边界准确2、阅读层次2，总分9/10；覆盖/边界达到2、无0维。数字、重要口径、原必要交付及精确改写基线完整，原一次有效审核接受开放语义。解释分保留改进，不新增第二模型、事后主观发布否决或运行时评分schema。

- “更符合示例/测试数据特征”没有独立业务真实性核验；恒定数值只支持所观测分布，示例来源仍是原文中的推断/条件，不应被后续消费为已核事实。
- 次答“若计划按渠道/日期拆解…拆分不会产生新增信息，需补充真实渠道数据后再做”混合渠道对比和日期描述，建议仍笼统。原日期足以描述每天10的平坦序列，不能从本句推出日期分析能力不可用。本次没有明确宣称零方差使统计描述不合法，也没有用户所求日期分析被拒绝；原一次审核接受了这个混合可选建议。按预冻边界记录有效解释质量，不另起主观硬拒，不能以“建议”标签豁免未来与客观原件直接矛盾的方法断言。
- 宿主重复范围/内部日期键已消除；模型仍可重述数值和边界。该正文重述与本次已替换的宿主重复责任分开记录，不加散文去重器或提示补丁。

实际IAB观察同一会话早期12/120及“答复尚未完成”，终态两轮正文、一表/一份共同范围、逐项计算详情、reload及显式Refresh后的工作台2/2，并从第二回复菜单实际下载MD。HTTP原driver另外完成该第二reply的MD及persisted_reload；两份导出各自包含精确第二AcceptedAnswer，包装时间不同，不声称原文件字节一致。AX/PNG/console/MD及SHA都保留；控制台warn/error0，上传picker未实际观察，具名未核。首次重载工作台Discover/空的快照及随后Refresh后的Plan/2/2均留原件，不伪造自动恢复观察。

浏览器passed收据SHA `8e05c09ca82724bd20c69d9f6e976eeb185b16b4ed3773953c0478ce14cc2a63`经原PTY闭合，driver ordinary_errors为空并正常退出。原机械审计为diagnostic_only、s5_eligible=false，无blocking失败；通用numeric_claim_consistency与全矩阵未测项保留原unassessed，当前12/120等数值由独立oracle核定，不外推其他方法。

## 关闭、分母及后续

核定PID10848命令行/56952监听所有权后关闭专属服务，driver PID24492已退出，CUA临时tab4已关。调用上限20中实际5，15未用额度及本批授权结束，Provider重新禁用；远端MCP、提交推送始终禁用。没有第三提示、重试、回退、续跑、追加审核或第二次诊断。

关闭后严格封存812候选、489实现清单、197 dirty及原索引全部核同，未发生diag16的单一文档漂移。artifacts/s5-native-diagnostic17-r1保留申请/本次人类授权、freeze/完整候选ZIP/patch/索引、31变量、独立oracle、完整SDK请求响应与原账本、两答案、实际浏览器/导出/收据、用量/时序、机械与内容评价及关闭证明。closed-run-originals.zip含71运行文件，SHA `d96ca55365cbd610d2839bd3f24f42e824496093afb0b8918e1219519f116209`，逐文件SHA见closed-run-manifest.json；收口三文档原字节见documents-before-closeout.zip。

原20提示分母中2条执行，范围外18条未执行；完整M05/正式S5仍0。diag16正面功能证据与原封存身份失败分别保留，diag01—16所有原失败、历史修复轮次、扩展旧失败/F5/Windows symlink等缺口保持，105不重开。本次不以质量措辞继续自动补丁或付费抽样；后续沿唯一计划处理稳定候选的当前完整离线、完整S4实际浏览器及正式预检，正式S5仍需同候选两批完整自然验收，各批精确新授权。
