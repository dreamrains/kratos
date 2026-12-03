# Q17 系统代码评审与交付诊断

2026-12-03（上海）。生产代码以 `codex/core-convergence-20261122` 的 `04ecde7f` 为本次复核点。需求取共享工作区最新版，保留此前未提交的批准内容。范围覆盖正常分析链、工具与证据、一次审核与正式交付、会话持久化、Web／CLI，以及决定阶段通过的测试与计划。原文件、归档和真实 Provider 批次保留各自身份。解决方案、实施顺序和完成判据以唯一计划 §7.6.2 的[会话持久化](../superpowers/plans/2026-11-04-requirements-convergence-plan.md#q17-session-persistence)与[真实原问交付](../superpowers/plans/2026-11-04-requirements-convergence-plan.md#q17-real-session-delivery)为准。

## 从需求到实际交付

| 依据 | 应由谁决定 | 原例反证 |
| --- | --- | --- |
| [VP 原版](../superpowers/validation/2026-09-06-analysis-value-preservation-acceptance.md) S06/S07、U05/U06，以及产品 EVD／HYP／REC | 分析实际执行并保全结果、方法、版本、限制及可独立成立的发现。主模型组织解释与条件建议。一次审核检查强度与适用边界。 | 原表已有计算。三处坏引用和七处声明失败进入发布后，仍可成立的解释与建议丢失。正式答复保留拉新归因，原件缺历史交易与获客来源。 |
| [IC 原版](../superpowers/validation/2026-09-07-intent-clarification-acceptance.md) Q03–Q05、Q13/Q14，以及多轮确认合同 | 主模型判断哪项歧义会改变结论。确认属主只处理真实卡、来源版本、回复与一次恢复。能完成的描述继续交付。 | 开放原问可以直接汇总售价。把售价份额提升为实收依赖或把重复记录当作到期续费便需要不同的数据或口径。原会话没有发卡，正式答复仍以收入和拉新作核心判断。 |
| [CP 原版](../superpowers/validation/2026-09-08-answer-content-acceptance.md) AC29–37、AC40，以及发布合同 | 实际保存的正文、证据与文件兑现原问。Web、CLI、SDK 消费同一正式身份，按各端能力展示。独立评估判断正文质量。 | 原稿先被展示后替换，最后保存的正文有空概况、无原趋势图、建议位置出现统计回填，开头称完整而业务状态是部分完成。 |

原件为[用户原问与工具记录](../../sessions/e0175d7bba5c/conversation.json)、[候选及拒绝原因](../../sessions/e0175d7bba5c/publication_rejected/candidate_19207847b4553df40e5db778.json)和[正式答复](../../sessions/e0175d7bba5c/analyses/answer_f3a34ab84955f996a5d3fa4a.json)。对照[架构会话](codex://threads/01a2391a-b12d-7863-ba27-b13fc5b08ee2)约定的过程折叠、主动给图及两项持久化裁决，当前已有公开过程、真实图表、窄 SQLite 和部分分支恢复见证。有这些见证的路径应保留。七轮较早就绪和后续首链固定传输分别有各自的候选和范围。

## 生产链和根因

| 首处偏离／当前职责 | 诊断和影响 |
| --- | --- |
| 主模型 → 工具执行 → 回执 → 候选 | 原案九条真实回执没有 `create_chart`，没有可检验的拉新归因。后面的发布器无法凭订单统计产生原趋势图或有效因果证据。主模型应在同一循环按原问选择实际图、判断必要确认、组织能用现有字段区分的解释。固定作者直接带图和建议，只能验证图与内容如何交付。 |
| 工具执行依赖发布内部 | Registry 在正常派发从 `publication.turns.current_turn_owner` 和 `facts.load_execution_binding` 取得执行上下文。发布反向消费工具目录、方法、数据及回执。一些方法在执行、回执适配、送审及用户读回都需要同一事实。实际跨职责往返的证据见 [Registry](../../src/data_agent/tools/registry.py#L916)、[执行绑定](../../src/data_agent/agent/publication/facts.py#L35)和[产品取证](../../src/data_agent/agent/publication/products.py#L382)。拆点是已授权派发身份和不可变回执，各只保一个属主。 |
| 候选编译 → 一次审核 → 正式组合 | 同段坏引用在 `turns.py` 使独立有效限制连同整块在送审前消失。普通主路径已复用有序组稿，提交前产品失效后的退化路径仍把已审文本抽出后放到产品之后。可选标题拒绝在 `service.py` 给原问增加缺口，回退原文字和事实后仍变为 `partial`。这三项分别是编译、迟到失效重组、覆盖结算的错误。应按剩余实际组成判定，避免引入二次审核和逐句硬判。 [编译](../../src/data_agent/agent/publication/turns.py#L1022) · [迟到失效](../../src/data_agent/agent/publication/runtime.py#L739) · [完成结算](../../src/data_agent/agent/publication/service.py#L755) |
| 实际度量 → 公开说明 | 同一原 Excel 的支付时间是 71 个不同时间戳、26 个自然日。真实 HTTP 选中售价合计产品时，正式正文仍写成「不重复日期数 71」，连带输出四列观测审计。周表仍公开 `W`、`sum`；原七个中文派生名则被解析器按格式拒绝，误报名称重复，主作者提示没有说明实际格式。需要核每个公开度量的含义、范围、分母与限制，不把渲染问题只当文案。 [计算](../../src/data_agent/tools/data_understand.py#L40) · [公开日期标签](../../src/data_agent/agent/publication/renderer.py#L601) · [声明解析](../../src/data_agent/agent/publication/markdown_author.py#L223) |
| 执行工具 → 公开事件 → Web 下载 | `file_ops.file_delivery_links` 拼装 `/api/files/`，publication 的工具展示在正式交付前把它装进事件，AgentLoop 对外段以 `web` 命名。下载路由内部还负责重读回执、来源、版和字节。正式引用已部分迁移给 Web，SSE 与刷新共用一处答复呈现，图带答复级参数而继承 CSV 按钮没传，删除父会话后实际是 404。整理应覆盖阶段文件、正式图／数据与继承下载，集中 URL 和组件，保留原来源权限与摘要核验。独立 Plotly HTML 是用户可下载产物，保留原生成和数据身份。 [工具 URL](../../src/data_agent/tools/file_ops.py#L608) · [公开事件](../../src/data_agent/agent/publication/products.py#L208) · [HTTP 取原件](../../src/data_agent/web/blueprints/artifacts.py#L15) · [下载按钮](../../src/data_agent/web/static/js/app.js#L1632) |
| 会话状态 → Web 与 CLI | `RunStates` 在 Web 目录操作真正的 SQLite 尝试状态。CLI `can_branch` 反向导入它并调用私有 `_read`。聊天路由也直接置 Loop 的 `_web_interrupt_prepared`，在终结分支写 `loop.messages`、触发 `_auto_save`、回读最后一条公开回复。页面接入同时拥有了恢复、运行状态和消息写入职责。应将这套已有状态规则归会话／运行属主，保同一尝试识别、迟到事件归属和取消效果，Web 只消费并投影。 [CLI](../../src/data_agent/agent/repl.py#L743) · [运行状态](../../src/data_agent/web/run_state.py#L71) · [HTTP 终结](../../src/data_agent/web/blueprints/chat.py#L47) |
| 已存原件 → 规范历史 → 投影 | 当前正式提交先写答复原件、保存分析状态并登记清单，再由 SQLite 提交消息引用和运行状态。提交前硬退出留下的文件可以存在，必须只以规范引用公开。旧会话仍有 JSON／JSONL 读入，已迁移会话优先 SQLite，保档案是必要；应核发现、迁移和正常读取的边界。当前规范读取逐条展开正式正文，公开／模型投影复用这条广入口。应按消费者取引用和必要原件，核旧答精确读取、单一写者、冷态成本及不涉及当前答复的损坏隔离。 [会话提交](../../src/data_agent/session/history.py#L864) · [事务 CAS](../../src/data_agent/session/history_store.py#L162) · [规范读取](../../src/data_agent/session/history.py#L125) |

静态扫描纳入 `src/data_agent` 中本包的 Python 导入，包括函数内导入。`agent.publication` 有 31 个 Python 文件、17,625 行，`tools` 有 106 个指向 publication 的导入位置，反向 70 个。扫描只用于找审查面，已沿正常调用确认上表的具体倒置。Web 的直接反向导入集中在 CLI 分支，URL 字面与状态写入还会跨目录。规模和依赖计数本身不判定功能错误。

## 为什么劣质原答能进入后续阶段

1. 原 180／77 多是跨环节行为。旧计划把按职责修复、旧协议测试迁移、验证波次和全范围签收压在一个 Q17 条目下。它给出了方向，却没有要求每个工作包从第一处错误走到用户实际交付，并证明对照反例恰好在预期一步失败。对同一链，作者、组稿、审核、持久化和浏览器容易被不同实施者各自认作已通过。
2. 旧会话的审核与组稿同时漏了问题，保存的 `partial`、正式正文的「完整」、以及观察工具的通过是三种不同结论。现在原问已有定向判据，但它要求固定的五段说明并查少数坏句。对已满足该判据的正文分别追加「获客增加是订单变化的决定因素，投入已被证明有效」「已核实到期续费率为 11.1%」和「支付时间不重复日期数为 71 天」，三份内容仍全部通过。固定作者能交付预写建议的测试，也不能证明自然模型会提出可用建议。已有 P08 独立评估与按原题对照应成为出口，不能靠扩大黑名单取得表面绿灯。 [现行省钱卡判据](../../tests/test_q17_publication_delivery.py#L67) · [既有独立评估入口](../../scripts/testing/p08_scenario_audit.py#L646)
3. 收集失败证据可以在修复前做。进入证据收集阶段并不意味着产品已经合格。实际漏洞是缺少强制从独立业务结果反判就绪的步骤，以及故障注入或旧夹具失效后仍沿进度标签推进。正式保存、读取和阶段级业务通过应各有证据。阶段已被反证推翻时，回到同一职责修复并保留失败原件。

## 历史失败与推进方式

两份历史同收集口径的 9,379 节点整库有 2,108、2,113 个红色节点，含执行失败和准备错误。对其中 1,638 个历史原节点的离线追踪，1,627 仍失败、11 通过。原报告按第一步责任归并为 15 个生产先修、1,119 个测试先修、492 个生产与测试合验、1 个环境、11 个当时通过。每项定位的证据强度不同，后一份全绿的定点不能改写这些历史终态。「测试先修」表示须先恢复原见证能到达的入口，后续仍要判业务结果。 [历史整库、逐节点因果与处置](../../artifacts/glm-cross-review-20261128/2026-12-02-residual-1638-root-cause-review.md#4-复跑范围与证据完整度) · [原测试程序盘点](../../artifacts/test-system-redesign-20261202/program-inventory.tsv)

继续按第一处偏离的属主收敛。用原 node ID 找原问和断言，再用一条正常入口反例验证根因能重现，修生产者与直连消费者，复核对应方法族，最后把结果写回原索引和执行归档。未达、已修、原保证获批退出、仍欠迁移的见证分别记录。现有两项先行工作合验后，按原 Q17 细目处理余项。全量原能力判定保留在最终出口，避免用增删了多少测试或剩余红灯净数替代产品通过。

## 方案的架构边界

```mermaid
flowchart LR
    Clients[Web／CLI／SDK] --> Loop[既有 AgentLoop 和运行控制]
    Loop --> Analysis[数据分析、实际工具与不可变回执]
    Loop --> Publication[有序候选、一次审核与正式答复]
    Analysis --> Publication
    Loop --> Session[规范历史、尝试、分支和答复引用]
    Publication --> Session
    Session --> Clients
```

重点是职责单向和操作身份贯通。分析与证据属主交付真实数据、方法、有效限制和稳定产物引用。发布负责语义成文、一次审核、保序减损与唯一正式答复。会话负责进度、恢复、引用及同一事务公开。客户端负责用其媒介展示、操作和读取。确认与来源授权继续由原属主执行。围绕这些现有模块迁移具体决定权，保一次循环；待授权讨论的工具供料取舍和产品竞争对比不纳入本轮生产拆分。只迁目录或改字段名无法达到上述边界。

## 本轮验证范围

8 个固定传输与局部入口探针复现上述行为，另有直接派生格式对照、三条语义反例及 29 项现有定点。现有定点验证既有范围，反例通过表示成功重现问题。日志、首次环境失败和修正复跑列在[执行归档](2026-12-01-plan-section7-execution-history.md#q17-系统评审与方案复核2026-12-03)。本轮用于方案复核，未修改生产或仓库测试，未开启新浏览器、整库或真实 Provider 验证。此前的合并暂缓结论继续适用。
