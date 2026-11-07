# 原始需求、真实用户链与长期不收敛复盘

日期：2026-11-04。本文是分析证据，不维护第二份执行计划；当前路线、阶段出口与剩余工作只见[新计划](../superpowers/plans/2026-11-04-requirements-convergence-plan.md)。

## 1. 结论与证据边界

长期不收敛的主要问题是：**从理解用户要求、真实计算到可用答案的交接合同过于复杂，模型反复重新表达宿主已经掌握的身份和义务；局部加固没有稳定地完成整条责任链迁移，验证又偏向理想协议和拒绝安全性。** 逐步增加的证明、重建和重测工作同时提高了执行成本与反馈成本。历史上已多次提出相同改进原则，但没有持续用“用户链可用＋所有消费者迁移＋旧在线责任退出”约束每次实施。

这不是“算法都坏了”“测试全无效”或“审核都不需要”。本轮找到了真实成功对照；现有数值、来源、权限、确认与持久化保护有保留价值。不能据代码大或某份测试报告直接判定每一项技术债都是失败根因。

本轮进行了：原始需求与PRD核读、具名Git差异回查、关键生产调用链阅读、M01/M02/M03历史真实原文按操作顺序回放，以及一个当前合同的确定性重放。没有逐行审完全部能力，没有重新执行完整自然用户矩阵，也没有修改生产、测试或runner。

证据强度分为：

| 类别 | 本轮能证明 | 不能证明 |
| --- | --- | --- |
| 历史原文链 | 当时实际请求、工具、审核和公开后果，以及首个偏离 | 历史缺陷当前仍存在 |
| 当前代码调用链 | 当前所有者、重复工作、版本与协议耦合 | 未测的失败概率、整体耗时比例 |
| 当前确定性重放 | 原文中的合法文件标签仍被同一消费者误拒 | 整个M02再次失败，或修这一个点就能解决M02 |
| 历史/专项测试 | 对应冻结候选与实际到达路径的有限资格 | 当前自然语义稳定、全系统完成或整库提速 |

本轮代码身份由[源清单](../../artifacts/convergence-review-20261104-r1/label-replay-01/source-before.json)和[源码快照](../../artifacts/convergence-review-20261104-r1/label-replay-01/source-before.zip)固定；分支 `codex/trusted-answer-recovery-20261027-c24`，HEAD `2d55f867`。工作区有大量既有未提交改动，不能用HEAD代表被审源码。

## 2. 回到原始要求：目标不等于当前机制

| 主题 | 原目标 | 本轮判断 |
| --- | --- | --- |
| VP | 有依据的观察、解释、假设和条件行动应保留；不能以保守拒答损失已具备能力 | 正确拒绝只是必要条件，可算内容与合法解释也必须交付 |
| IC | 自主完成已授权分析，只确认真正影响结果的业务歧义 | 技术ID、字段协议和模型自身不确定性不应转成用户反复确认 |
| CP | 已完成的有价值分析进入最终答案；原数值、范围、图表、刷新与导出一致 | 工具成功、AA存在或传输completed都不能代替答案内容验收 |

原始累计文档见归档中的 [VP§2—§3](archive/2026-10-10-plan-reset/docs/superpowers/plans/2026-09-06-analysis-value-preservation-plan.md)、[IC§1—§3](archive/2026-10-10-plan-reset/docs/superpowers/plans/2026-09-07-intent-clarification-plan.md)、[CP需求](archive/2026-10-10-plan-reset/docs/superpowers/plans/2026-09-08-answer-content-optimization-plan.md)。当前[产品PRD§1—§7](../product/data-agent-product-requirements.md)与[发布PRD§1—§7](../product/trusted-answer-publication-requirements.md)继续作为行为合同。

原180行为和77能力是追溯与覆盖集合，不是必须保留180套状态机、77套完整HTTP尾段或当前所有内部字段的理由。反过来，后续用户已批准的C14、一次审核、方法细则和旧会话只读不能以“最初没写”为由擅自删除；改变这些政策要给具体替代保护并讨论。

## 3. 沿真实操作顺序重放原文

主要原件是[R5封存ZIP](../../artifacts/g3-completion-20261030-r1/real-s5-full-browser-r5/r5-stopped-originals.zip)，对应[原manifest](../../artifacts/g3-completion-20261030-r1/real-s5-full-browser-r5/r5-stopped-originals.manifest.json)。本轮重新校验了64个成员SHA，索引了call08—35的28次真实请求/响应、4份AA及具名HTTP行：[原文链索引](../../artifacts/convergence-review-20261104-r1/original-chain-index.json)。流式回包按原块顺序恢复tool call，不修改原参数。

最近R7是宿主执行审批阻塞、零调用，不能当成新模型失败或改后效果。R5只实际送出7/20提示、36调用结清，M04—M06未启动；以下不把它写成完整六例全部失败。

### 3.1 M02：计算和产品已存在，发布仍在证明交接中失败

原请求要求解释D1—D7，并判断D30能支持到什么程度；允许未知，拟合时列模型族、R²、验证边界和敏感性。

| 原顺序 | 直接原件中的事实 |
| --- | --- |
| 上传 | `M02-retention.csv` 七点为0.55/0.42/0.31/0.24/0.18/0.13/0.10，SHA `98790ad7c3be06a98bc01399b3bf96a4a2ca05211dbcccfa108e600c0192f281` |
| call20—22 | 前置许可后start/preview/describe/search；day与retention尺度两题被原确认机制定为advisory，没有真实用户尺度确认 |
| call23 | `curve_fitting` 使用原表、`scenario_points=[30]`、`value_scale=fraction`。该参数不能冒充用户确认尺度 |
| 结果 | `run/sessions/0d4884cf2f9a/tool_outputs/result-429c074bf32c-d1ab043fe5ac_detail.json` 包含七点、三族参数/R²、完整拟合值、D30情景及validation none |
| call24 | `submit_answer` 明确选择12个products及三个正文片段；本问不能归因为未选产品 |
| call25 | 一次审核既出现普通preview标量被选作coordinate，又把真实文件标签送进数量证明；两种问题分开 |
| 正式答案 | `run/sessions/0d4884cf2f9a/analyses/answer_b3bce87a17f45a410257af37.json` 有三段audit_numeric_label、root audit_obligation_support，audit unavailable、root partial |
| 用户可见 | `run/http-matrix.jsonl` 第50行completed，第56行publication assessment failed；浏览器下载MD 8393bytes、SHA `b3859e9f1de6070dbbb201666481c88a928fcb1823bf74805bdc5f42a88cf709` 与服务端一致 |

这条链证明“真实计算→产品存在→能保存导出”仍不等于“原任务完成”。同时不是所有拒绝都错：无证尺度升级应继续拒绝，不能为通过M02而把fraction提议变成已确认单位。

冻结schema曾将 `coordinate=None` 的preview day标量列入coordinate选择，再由消费者拒绝。当前目录schema已经收窄、操作数目录已经共享，不能重复报成尚未修。真实模型是否能稳定遵守改后合同，尚无R7反馈。

### 3.2 一个当前仍存在的独立误拒：文件名里的“02”

call25原请求SHA `3994672e971003c47b87942801ecf3fa4ac920fd7d9648459690feb54db2c85c`；原返回SHA `1dc6ce6cb4c6a207d9e51bde18d629243c22dbb80ca192b864b6e72b3da744ca`。

原段 `s13p0` 前缀为：

```text
三、方法与限制说明

方法：数据 M02-retention.csv
```

原审核返回将n0绑定为 `source_label=M02-retention.csv`。数字02位于[18,20)，完整标签从17开始，且原用户请求确实包含这个标签。当前 `review_contract.py:180` 使用 `rfind(label, 0, atom_end)`，却要求完整标签在数字末尾之前结束，返回-1，随后误拒。不是缺原文件、无来源或模型凭空编标签。

本轮运行[离线重放脚本](../../artifacts/convergence-review-20261104-r1/replay_original_label.py)，结果见[result.json](../../artifacts/convergence-review-20261104-r1/label-replay-01/result.json)：

- 完整原段＋完整原返回在当前schema先得到 `audit_numeric_binding`；当前schema已变，不能冒称仍首先触发旧标签错误。
- 原文逐字前缀＋原第一个binding、原claims/requirements不变，确定性触发 `audit_numeric_label`。
- 邻接合法D30标签通过，外来标签拒绝。
- 当前 `require_numeric_bindings` 函数AST与R5相同；外部schema并非相同。
- 独立进程、31证据环境隔离、所有网络连接显式禁止，实际网络尝试0、Provider0；全部src与索引前后相同，原生退出0。

这是**当前原文片段合同的复现**，结合已核历史完整操作链，可确认一条仍在的局部误拒原因；不是本轮重新跑通/跑坏整个用户链。未据此自动改单行或加文件名特判。它应作为新数字/标签/来源类型设计的反例，连同正确自由数字表达和无据数字一起验证。

### 3.3 M01：算对、发表和收尾是三个不同边界

M01 q3原问要已验证关键业务事实和条件行动；原CSV是12行、每行amount10。

call08登记业务，09真实describe/preview，10写证据；call11提交四段正文包含12/120，**没有products**。call12审核把正文当作result义务支持，并对“至少1个完整业务周期”的无据阈值产生不完整裁决。AA `answer_5ddfa9b4f9516c71d38a4c71.json` 最终分别以 `audit_obligation_result`、`audit_threshold_basis` 拒绝对应支持/建议，root partial。

这里不能用“products可选”取消必答结果的交付；也不能为了保留建议而默认所有建议阈值有依据。应让终稿选择与局部建议表达可操作，避免相同事实已算出却必须靠模型重新拼协议才能进入答案。

M01 q4另一条链：call16比较参数错误被拒，17改参后实际比较成功；call19又出现证据字段缺失及重复preview，原工具消息允许finalize，旧loop却没有把execution_guard交给收尾路径。HTTP第36行failed，本问没有最终AA。

当前loop已接入该收尾交接，原116有限验证包含预算不重置、同ID拒绝、已有结果发布、cold/MD尾段。**旧流失败是历史原因，不再写成当前未修。** 当前完整自然四问仍未由这些固定作者见证代签。

### 3.4 M03：成功对照与短续问失败

六源原值分别10→11直到60→66。call28六次比较，29六图，30选择48产品（42claim＋6图）。call31审核使用真实分区，只剔除“各来源为前一来源的2倍”错误括注，保留合法内容。AA `answer_61ab85cb3ba7c2a574eb6edb.json` 原root answered，六图浏览器可见。**这证明局部拒绝和完整保留有实际成功路径。**

紧接用户原文“好的，继续。”：call33关联原业务，34仍选择48产品；call35同时看见旧长问request_0与当前短问request_1，却把旧长问当作当前短问的obligation quote。新AA `answer_7c1fbab97f980b7332f21d6f.json` 原root answered、新root因 `audit_literal_anchor` partial。

原请求里两个身份本身正确，错误发生在审核返回的覆盖引用。当前 `continuation_coverage_source` 已显式区分当前消息与业务覆盖身份，原字段及正常HTTP有有限通过证据；当前完整六源自然续问尚未证明通过。

## 4. 当前实现中值得替换的结构

下面的行号对应本轮源码快照；后续编辑需按函数重新定位。它们说明可优化机制，不能单凭静态阅读外推全局收益。

| 结构事实 | 代码路径 | 可以怎样简化，保留什么 |
| --- | --- | --- |
| 提示、终稿、发布、提交分别重建事实快照 | runtime.publication_prompt:1047；turns.prepare_terminal_draft:900；runtime.publish:1399；runtime.commit:1510 → snapshot_for_turn | 消费同一次完整只读证明，结束检查与提交fresh仍保；跨次变化重新核，不能弱缓存 |
| 产品读取可能再次运行实际算法 | runtime.collect_products:68 → products.read_products:53 → native.resolve_native_products:886 → native._validate_cohort_result:1932 → workspace:996 → eda._cohort_result；工具执行也调用该算法 | 区分不可变结果封存和动态来源/权限验证；重复同一算法不是独立数学oracle，不应无限进入读取路径 |
| 工具进展与需求修订耦合 | turns.admit_native_call:579，正式准入复制/裁剪/重接计划:687—774并增加requirement_revision；RequestFrame:306—340/451—481核整组目标、计划、绑定 | 分开需求/确认修订、执行进展、来源/权限变化；完整迁移C14、scope、TaskManager、恢复与发布消费者 |
| 审核同时承担语义判断和协议编译 | review_contract.numeric_binding_schema/require_numeric_bindings:116—232；prepare_units:265—411；audit.response_contract；一次审核读取与返回 | 稳定数值/标签类型、宿主机械绑定、明确语义所有者；保持自由合法表达及一次审核，不加转换层后全留旧协议 |
| 顶层错误压扁责任域 | loop._model_round:3133—3180 包含授权、构建、SDK和frame校验；_run_events将多类错误称LLM请求失败；runtime.commit:1518—1520只返回异常类型 | 保留原code、阶段和owner，区分宿主合同、模型语义、Provider、环境、测试作者；不根据顶层reason修prompt |

不要误删不同的完成语义：执行步骤completed、原问题answered、持久化终态是不同事实。应清楚交接而不是压成一个布尔值。历史sealed答案可读、当前结果可复用、再次执行有权限也须分开，不能因新实现使旧正文被重算或覆盖。

最新局部修复已经存在：`task_manager.reconcile_deliveries` 已委托update一次，任务投影先匹配回执再collect。不能再引用旧双投影图声称这点完全未修；剩余重复snapshot、读原件和重算仍须分别测量。

## 5. 慢在哪里：生产成本与测试成本分账

本轮不重跑8小时全量，也不凭profile累计比例推算收益。历史原件计时回放见[用户链时延材料](../../artifacts/g3-completion-20261030-r1/latency-user-chain-20261104-r1/report.md)及其原始timeline；本轮核了对应真实请求/响应。

- 历史g3f06 9035节点、9032P/3skip，约8.10小时；F1单节点约19450.47秒。它说明成本高度集中，不等于全部普通测试都毫无价值；当前全集分母不能沿用旧9035冒充新收集。
- R5 M02从提交到终态约783.17秒；其中curve_fitting单次工具结果报告约677ms（含回执处理），约778.74秒落在SDK调用边界，一次后审约489.99秒。677ms不是全部工具合计；SDK区间包含传输、客户端、模型与捕获，不等于纯模型CPU。
- 该后审user payload实测427937字符；Provider usage输入162761、输出44659，其中reasoning39907。它是真实合同负担，不是模型必须消耗同样时长的因果保证。
- 纯咨询仍经过前置许可、主回答、后审；原C14请求包含约80实际工具槽、2.23万输入token。80槽不等于77能力分母；取消这层属于政策变化，不能偷偷当性能修复。
- 当前共享操作数目录、完成所有者等已有局部改进，尚无改后完整自然或长链成本证据。schema毫秒级基准、删42节点或局部P不能签整体提速。

测试专项承担F1拆解、重复HTTP尾段的义务映射、有效新见证及旧实现退役；本审查不复制其实施。生产热点应按同输入、完整到达、同环境测独占成本和重复工作，不能将删除测试的节省写成用户实际提速。

## 6. Git与文档揭示的持续失败方式

| 历史证据 | 当时已知道什么 | 为什么不能仅再写一次原则 |
| --- | --- | --- |
| [09-30控制复盘](2026-09-30-trust-rebuild-control-review.md) | “安全事实摘要”替代可信完整回答，静态断点拖到真实批次发现 | 必须同时验合法开放内容与真实任务完成 |
| f7210e1 与 [10-09系统审查§8](2026-10-09-requirements-system-review.md) | 同次重构新增OPEN_KINDS跳过投影，却保留TaskManager全部交付完成门；新validator未同步公开schema | 真实共同合同不是只给模块换名字；需同包迁移所有消费者和公开schema |
| [10-10复盘](2026-10-10-project-retrospective.md) | 3530P/2skip、47组90回合没有覆盖正常构造顺序；明确提出完整用户链先行 | 阶段出口必须检查见证是否走正常入口，不由测试总数代替 |
| [10-18性能审查](2026-10-18-offline-performance-review.md) | 7932实例已约51分，历史读取/写入重复已可见 | 不能把时间成本一直当将来问题；但不同候选也不能直接算增长倍率 |
| [10-21反思](2026-10-21-post-diag08-architecture-and-repair-retrospective.md) | 再次承认同类原因未消除；工具槽减少但schema字节可能增多 | 缩工具数、换协议名不是可操作性证明；同因不能重新编号清零 |
| [10-25独立评估](2026-10-25-trusted-answer-independent-assessment.md) | 必要scope生产者/消费者版本不一致，原子迁移未完成 | 新入口存在不等于旧责任退役或全消费者完成迁移 |

Git具体差异：f7210e1为95文件、+3743/-2593，能定位上述同次引入矛盾；38f47ed为362文件、+69843/-25267的大包整合。后者可证明整合规模，**不能当所有当前缺陷的唯一引入提交**。旧公开record_analysis_plan等已经退役的机制也不能写成当前仍在。

过程责任应明确承担：严格校验和测试见证不断增加，但每次更改公开协议时没有稳定同步全部消费者、作者、错误归属和正常模型使用形态；每次最新错误又容易成为下一轮局部优化中心。原计划还不断吸收历史和裁决，使阶段完成条件与“当前状态”难以恢复。仅让新计划变短，不能自动解决这些实施问题。

## 7. 优化取舍与防止再积债

建议保留算法、工作区版本/血缘、真实确认、回执和AcceptedAnswer基础，以完整责任为替换单位；不建议整树回退或再建并行执行架构。

必须一起交付的四项是：**用户可见行为、原文与合法/危险变体、全部消费者迁移、旧在线决定权退出。** 对共享保存/恢复/导出尾段用代表完整用户链承接，只在触及相应消费者或生命周期时重验，不再每族复制一遍全尾段。

重设计应优先处理：需求/执行版本耦合；不可变计算与动态授信混合；模型反复填写机械证明；顶层错误掩盖责任域。单个文件名误拒不单独成为一个新重构项目，也不以一行修好冒称共同设计已收敛。

需讨论的材料在新计划D1/D2：正确自由数字句、条件数字、文件/日期标签、单位转换、无据数字的前后表示；证明落在现有何种对象、如何失效；全部消费者和旧字段的退役清单。取消C14、增加重试/审核层、削弱fresh或限制原有表达能力均不在本轮默认范围。

## 8. 本轮验证记录

- 原始链索引：64成员逐SHA、28真实调用原件、4AA、具名HTTP行；只读回放，不是新模型运行。
- 当前标签合同重放：独立进程退出0、Provider/网络0、源码和索引前后一致；完整旧段先因当前schema拒绝，原文片段精确复现标签误拒，正反控制分别通过/拒绝。诊断复现不记产品PASS。
- 原文索引脚本首次将流式回包当普通对象读取而退出1，随后只修该本轮只读分析脚本以按块恢复，最终退出0；原产品/测试/原件不改。这是分析工具错误，不计项目测试失败或模型问题。
- 新计划经需求/历史与架构两路只读复核，在测试专项释放冻结后修正了全量“相关失败”措辞、每包重复尾段及计划重写/快照重建混淆，并补全证明失效消费者和自由数字合法表达判据；不把文档审查当功能验证。
- 旧全部失败、未达和历史原件保持；本轮没有新Provider、full-offline、实际浏览器任务或生产修复结果。


## N2实际反馈补证：表示迁移尚未带来任务收敛

参见N2包report与两批原件。首包本地40/1/132各批及后续candidate03具名177均与自然结果分列。两次新M02各7物理调用，均partial；不能用已经算对、AA保存成功、浏览器图正常或局部绿签原问题完成。

沿原操作链回放，r01主终稿0 runs，数量/未知单位偏离；r02三scenario引用编译通过，但主文字仍混入无据额外主张，后审多报六个self-part和两越范围图表来源而先在schema拒绝。独立后段重放另证数量遗漏/假设不匹配，不能用删除多余evidence_refs一处修补就把r02改判通过。两批全部原始失败保留。

已实测审核输入从134196降到62662 tokens，审核耗时反而371.19→541.60秒；原问相同但主稿/选择产品不同，不是严格性能A/B，不据此认定压缩必然使推理更慢。能确认的是：无损表示减少不等于成功率或总时延改善。r02仍有46696 completion tokens（其中42853 reasoning tokens）。不能继续只追字段体量，必须完成模型职责与宿主机械身份的实质归属。

这给前述历史共同模式提供新的实测佐证：协议改版若仍让模型重复复制已存在的来源/证明，就可能把同一负担从旧字段搬到新字段；固定作者能够完成理想协议，也不能代替自然用户链可用性。此为架构收敛风险，不把本次单一错误当作三个月全部问题的唯一根因。已按唯一计划停止第三次同型复跑，回N1限定收口开放说明责任。

## N2原七问补证：响应成本、交付生命周期与计划完整性

原M01四问/M02一问/M03两问的新批n2-journeys-r01已关闭，43 started/43 settled/0 pending，501成员原件封存；938文件与真实freeze一致，index/env不变，两专属服务PID及8996监听关闭。详[闭合收据](../../artifacts/n2-source-owner-20261104-r1/journeys-postrun.json)、[独立内容复核](../../artifacts/n2-source-owner-20261104-r1/independent-journey-content-review.md)。driver exit0只证明采集协议闭合：M01三partial一failed；M02审核到600秒宿主deadline，未返回完整审核，不据预审候选推断其最终语义结论；M03首答内部answered、短续问又降级。全部原失败保留，不与宿主230P合并签收。

用户观察“13分钟仍无结果”须同时解释两条真实链。M03首问客户端终态599.652秒，确实近10分钟；SDK调用区间合536.255秒，六源工具wrapper合50.589秒，其中六图33.183秒。SDK时间含网络、客户端及Provider等待，工具时间含准入、执行、压缩、封存与fresh，不是纯模型CPU/纯图算法。现有测量尚不能给内部所有者精确分时。六次初始compare_periods因metrics被编码成JSON字符串而拒，后改为实际名称才正确执行，原参数形状及工具schema须一起审查，不能把拒绝摘要当数据缺失。

首答已在15:17:37 UTC落盘，completed状态至下一turn开始仅165.952ms；观察页却仍只有首问和生成中状态，实际reload后才出现首答、六表与六图。这不是后端尚未生成首答。只读代码显示：观察页没有会话级SSE订阅，只轮询run-state；旧runId与新turn不同时直接return，且只在旧loading清除后拉历史。它与现场现象吻合；未直接读取浏览器内部旧runId，不冒称该分支已动态命中。须以会话/turn的持久交付恢复处理，不能靠增加轮询频率或要求用户刷新规避。详[UI恢复分析](../../artifacts/n2-source-owner-20261104-r1/m03-observer-ui-recovery-analysis.md)及实际[刷新前](../../artifacts/n2-source-owner-20261104-r1/m03-before-refresh.png)/[最终状态](../../artifacts/n2-source-owner-20261104-r1/m03-final.png)。

短问“好的，继续。”本身又用754.050秒，无新计算，却经过continue_analysis、未命名业务缺口的ask_user_question被拒、复述、审核。第一AA的业务rq_c80…已经answered；第二轮原业务支持集合为空仍被纳入覆盖重判，最终failed，当前短问自身answered。因此正文“已完成”与宿主尾注“原请求未完成”矛盾。第一偏离应沿历史完成交付的当前可用性→continue→支持集合→审核→任务终态查证，不能只补审核器缺失的几个引用。之后compact另29.695秒，是原driver显式动作，不算首答/续问响应；压缩与实际MD下载保两AA原文/身份，不修复此前降级。详[原时序](../../artifacts/n2-source-owner-20261104-r1/m03-timing-review.md)。

原37/42响应的Provider上报usage亦可复核：首审94973 prompt tokens、28243 completion tokens（含24284 reasoning）；短续问后审反增至123221 prompt、41779 completion（含38345 reasoning），两次cached_tokens均2624。两问输入分别为286412/351077原件bytes，字节、字符和token不混算。当前审核表示中相同102 claims、每text重复的来源目录、requirements与business_history双份历史等是可定位的输入放大；它们保留的信息不能直接删除。减少重复表示与让宿主拥有机械身份可在同一审核信息内重设计，但本批不是受控A/B，不能据此承诺耗时或token减少比例。

续问的代码所有权已进一步核实：publication/runtime.py:626—631按continuation_refs及同business_id把旧root纳入当前active，即使此前已answered；service.py:56将非withdrawn的active项继续按本轮待核，:195—207只从当前同requirement_id节点和必选产品构造支持。turns.py:973/1017把本次四段正文归给当前短问，旧root实际必选claim/artifact为空，故旧支持集合必空。business_answer_baselines在runtime.py:379—405原本是历史语义上下文，明确不授当前事实/执行权限；其中也不携带可直接继承的published_products/outcomes。**复用业务身份、保留历史上下文、继承已完成交付是三个不同责任，当前实现只连通前两者，却对第三者重新要求本轮支持。** 因此不能自动补旧引用、把全部历史当当前事实，或简单跳过旧任务审核来修绿；替代设计必须保精确AA/业务/请求/来源版本及当前授信边界，另保历史sealed可读性。

更上游的analysis_flow._bind_business_request:147—155已将当前短问、旧owner及同业务active写入turn_requirement_ids/continuation_refs；因此问题不是后审临时漏字段。现有test_publication_runtime_modes.py:977—996虽测continue，shared作者tests/support/publication_runtime.py:475—478仍自动选择public_product_slots，没有复现真实主稿只有content、无products的形态，也未逐旧root比较两个AA。这说明固定作者如何掩盖一个实际生命周期缺口，不能由230P推断该路径已可用；补见证须保真实自然形态和独立身份oracle，不删除原测试或继续自动补产品。详[生命周期设计复核](../../artifacts/n2-source-owner-20261104-r1/completed-business-continuation-design-review.md)。

另已在原37审核输入与最终AA/浏览器对照确认：模型原稿的连续Markdown表格被宿主审核单元拼接插入空行，最终只表头成表，六行变管道文本；后附六个正式产品表仍有值。不能把这个阅读退化归给模型排版。未知单位下的整体“贡献最大”以及免责声明掩盖强因果措辞也不能仅凭内部reviewed/answered签独立内容合格。

计划审查结论同样有限且明确：旧新计划§6已保M01—M06和180行为/77能力，但阶段表只展开前三链，M04竞争假设换版、M05六轮表达、M06真实确认/双版本的进入条件及出口确实遗漏。已在唯一计划§4.1补齐；原矩阵未改，也未扩大已封存批。六自然链仍不代全部声明模式，N3须逐原义务承接并在N4前消除未分配必需项。详[完整性复核](../../artifacts/n2-source-owner-20261104-r1/plan-completeness-review.md)。文档补全不是这些功能已通过验证。

后续处理在原D1/D2所有者内完成：机械身份与量值回归宿主、保语义选择，已完成交付与新请求生命周期分清，公开原文结构保真，运行观察能恢复持久结果；先原文与合法/危险相邻复现，再新候选自然反馈。保C14/一次审核/源与权限/预算，不以换模型、提高超时、自动重试或第三次同型字段补丁结案。
