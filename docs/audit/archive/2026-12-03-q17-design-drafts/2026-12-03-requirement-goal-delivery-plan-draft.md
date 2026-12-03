# Data Agent 需求目标交付方案（评审草稿）

2026-12-03。保留提案和裁决讨论供追溯。正式派发见[现行唯一计划](2026-11-04-requirements-convergence-plan.md#L377)；正式交接见[阶段 A](../specs/2026-12-03-stage-A-stop-loss-execution-design.md)及[原 180 项追溯](../validation/2026-12-03-vp-ic-cp-delivery-trace.md)。下列 WP 行保存评审提案，当前工作范围与状态以唯一计划为准。

## 0 这份计划怎么用

本计划只管四件事：每个阶段的目标、任务记录、进度、待裁决事项。“怎么做、做什么”不写在这里。

| 文档 | 写什么 | 在哪 |
| --- | --- | --- |
| 验收标准 | 15 条机制无关的标准和真实运行里的正反例 | [需求标准草案](../../audit/2026-12-03-standards-and-ideal-flow-draft.md) §2 |
| 职责与阶段设计 | 每个模块谁决定、谁只读；阶段目标、交接、退出项、验收入口 | Codex 的[职责路径草案](../specs/2026-12-03-analysis-responsibility-path-design-draft.md)、[分阶段实施设计](../specs/2026-12-03-analysis-delivery-stage-design-draft.md) |
| 阶段执行设计 | 每个改动点的文件与函数、现状、目标、操作步骤、接口样例、回放用例 | 每阶段一份，见 §2；[阶段 A](../specs/2026-12-03-stage-A-stop-loss-execution-design-draft.md) 是粒度样板 |
| 测试系统 | 判据来源、分层、旧程序处置、新套件目录 | [测试系统重建设计](../specs/2026-12-03-test-system-rebuild-design-draft.md) |
| 验收规程与执行归档 | 可复用的运行入口、冻结、计时、取证；候选、命令、原始结果、首处偏离 | [验收操作规程](../../testing/acceptance-control-routes.md)、[执行归档](../../audit/2026-12-01-plan-section7-execution-history.md) |

两条规则。一个阶段开工前，它的执行设计必须已经写到阶段 A 的粒度并经用户确认。完成声明以证据实际观察到的范围为上限，状态只有五种：未开始、进行中、局部通过、整包本地就绪、阶段验收完成。

## 1 目标、范围与依据

**目标。** 对任何真实原问和真实文件，用户拿到一份完整、可读、数字可追溯、边界如实的正式答复；刷新、冷读、下载得到同一份。

**范围。** 15 条阅读标准、原 VP／IC／CP 的 180 项行为追溯（附录 A）、原 77 项能力与仍保留的独有方法和见证、M01–M06 六个原始场景及 CP-AC40 两轮完整自然矩阵。按现行统一验收区分保留、替代和批准退出。退出不计通过。

**不做。** 不重排旧 96 项的状态；不恢复已批准退出的能力；不新增模型调用层、通用事件总线或并行存储；不设未经测量的硬门槛。

**宿主必须保证的五条硬约束**见标准草案 §3.3：审核前不删；工具错误不终止回合；一份正式答复先存后示；状态由最终正文得出；依赖单向。每个阶段的测试至少有一条断言针对它们。

**依据。** 三份功能 PRD、两份改进设计、[统一验收](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md)、验收操作规程、原始 VP／IC／CP，以及用户在 12-03 讨论中的裁决：过程可看而最终只突出结果、图能帮助理解时主动给、方法说明由模型写、窄范围 SQLite、删父会话后子分支保留有权访问的继承结果。

## 2 阶段一览

| 阶段 | 目标（用户能看到的结果） | 完成判据 | 执行设计 | 依赖 |
| --- | --- | --- | --- | --- |
| WP0 裁决与切换 | 新计划成为唯一待办来源，没有并行队列 | `check_work_queue.py --next` 返回 WP1 | [阶段 0](../specs/2026-12-03-stage-0-decisions-and-switch-execution-design-draft.md)（待细化） | 用户裁决 |
| WP1 判据基础 | 当前交付阶段有独立复算、原始回放和原场景承接记录 | 核 180 原号和原 77 能力追溯。先备齐 A 所需的 S1b／S2 等证据，其他样本按具名缺口和实际批准预算补充 | [阶段 1](../specs/2026-12-03-stage-1-evidence-base-execution-design-draft.md)（待细化） | WP0 |
| WP-A 止损 | 局部故障后能交付独立分析，审核能用正确事实修正，状态反映实际所得 | 见证局部失败后的正式收尾、显式错绑修正及有据内容原位保留。独立判据核实际缺项与读回。历史前缀、受控路径和自然闭环分别记证 | [阶段 A](../specs/2026-12-03-stage-A-stop-loss-execution-design-draft.md) | WP1 的 A 所需证据；D2／D3／D4 随稿确认；D11 只影响另行改变披露的部分 |
| WP-B 供料瘦身 | 轮数和用时回到与模型单独工作同一量级；拟合结果一次给全；首轮就能制图 | 三条结构断言通过；前后对照表入库 | [阶段 B](../specs/2026-12-03-stage-B-feed-slimming-execution-design-draft.md)（待细化） | WP-A |
| WP-C 成文与审核 | 一份有序候选经一次审核后原位置成稿，每处改动可查 | 正式稿与待审稿的差别恰好等于裁决 | [阶段 C](../specs/2026-12-03-stage-C-authoring-and-review-execution-design-draft.md)（待细化） | WP-A、B |
| WP-D 执行归位 | 结果由生产者声明一次；派发不再找发布；图表绑定自己的数据 | tools 包内无对发布模块的导入；方向守卫通过 | [阶段 D](../specs/2026-12-03-stage-D-execution-ownership-execution-design-draft.md)（待细化） | WP-A |
| WP-E 网页归位 | 过程折叠、结果展开；刷新、冷读、下载一致 | 核心、工具、会话包不导入 web；网页不写终态 | [阶段 E](../specs/2026-12-03-stage-E-web-ownership-execution-design-draft.md)（待细化） | WP-A、F |
| WP-F 存储与上下文 | 正式答复唯一且原子公开；压缩不改历史；一份旧答损坏不影响其他 | 单一写入路径；体积对照入库 | [阶段 F](../specs/2026-12-03-stage-F-storage-and-context-execution-design-draft.md)（待细化） | WP-A |
| WP-G 续问与确认 | 只在依赖处提问；续问准确读旧答；换版只重核受影响项 | 明口径与真歧义成对验证通过 | [阶段 G](../specs/2026-12-03-stage-G-followup-and-confirmation-execution-design-draft.md)（待细化） | WP-F |
| WP-H 自然验证与最终出口 | 同一冻结候选上的完整证据链 | 七轮各达保留范围；矩阵账本闭合 | [阶段 H](../specs/2026-12-03-stage-H-natural-verification-execution-design-draft.md)（待细化） | 全部 |

顺序为 WP0 → WP1 的 A 所需证据 → A → B → C。此后 D、E、F 可在各自范围内并行，共享接口由单一属主迁移。G 在 F 之后，H 收尾。WP1 其余证据按相应阶段缺口补齐。阶段 1 草稿里的样本规模是待确认的扩样建议，A 的开工条件以表中所列证据和 D2／D3／D4 的设计确认为准。测试随每个阶段交付。

与 Codex 五个阶段的对应：它的 §2 对应 WP0、WP1；§3 对应 A、C；§4 对应 B、D；§5 对应 E、F；§6 对应 G、H。

## 3 各阶段的关键事实

每个阶段的三到五条已核实事实，细节在各自的执行设计里。

**WP0。** 需要裁决的十一项在 §7。切换时计划、队列镜像和检查器在同一个动作里换，不并行。

**WP1。** GLM 有 5 次真实运行和 7 份样本（`tmp/r/zcode-sysdiag-20261203/real/samples/`），另有 Flash 留存的独立复算、原程序回放及中止账本。S1b 原件止于制图错误，S2 存有实际修正片段和轨迹，当前样本未见完整 SDK 审核原包。附录 A 补齐 180 原号，现状与验收证据按原件到达范围记录。测量基线详阶段 1。

**WP-A。** S1b 的制图绑定失败走了终止路径，现有 `finalize` 产生 `error` 后也会退出。S2 的三段有据修正遭数值检查拒绝，另有 `audit_unit_composition`。坏引用可连带扣块，找不到位置的产品可落到无关标题。阶段设计处理实际收尾、显式纠偏和独立内容保留。

**WP-B。** `curve_fitting` 只返回 89 字符和一个文件指针，模型用 7 轮翻读；`create_chart` 不在首轮工具列表；过滤表达式对数字开头的列名报语法错误。

**WP-C。** 待审和正式两个阶段各自组成；可选标题被扣会把原问从已答变成部分完成（Codex 核对）。

**WP-D。** 工具派发时向发布模块取当前轮次属主和执行绑定（`tools/registry.py:917-935`）；tools 到 publication 106 条语句分布在 20 个文件；`native.py` 1,614 行再映射一遍。

**WP-E。** 运行状态在 `web/run_state.py`，CLI 读它；聊天路由的 `settle()` 直接写 `loop.messages` 并调用 `_auto_save()`。

**WP-F。** S2 的正式答复文件 987 KB，正文只有 8 千字符；增量追加与全量重写叠在同一热路径、正文两份互校、读取先展开全部旧答、压缩写回历史（后四项为 Codex 核对）。

**WP-G。** 确认模块 10 个文件 3,285 行，未逐行审。真实会话零提问，却在没有确认“售价”含义的情况下谈“收入”。

**WP-H。** 早期七问用现有的[输入规格](../../../artifacts/frozen-contract-doc-update-20261128/document-review-corrections/early-seven-inputs.json)，经现有 `run_p08_real_matrix.py`。开放分析探针只作诊断对照。

## 4 任务记录

每个阶段完成时，在同一次提交里更新 §5 的状态表，并在执行归档记一条：做了什么、候选 SHA、运行目录、实际观察到的范围、未闭合项。

## 5 阶段状态表

| 阶段 | 状态 | 当前步骤 | 证据位置 | 未闭合项 |
| --- | --- | --- | --- | --- |
| WP0 | 未开始 | 等待 §7 裁决 | — | D1–D11 |
| WP1 | 未开始 | 落首批两份复算表 | `tmp/r/zcode-sysdiag-20261203/real/samples/` | 样本库、逐行现状 |
| WP-A | 未开始 | 四处技术边界已修订，执行设计待确认 | 阶段 A §2、§6—§8 | 正常与故障证据按实际层级闭合；D11 的新增披露范围单列 |
| WP-B | 未开始 | 执行设计待细化 | — | — |
| WP-C | 未开始 | 执行设计待细化 | — | — |
| WP-D | 未开始 | 执行设计待细化 | — | — |
| WP-E | 未开始 | 执行设计待细化 | — | — |
| WP-F | 未开始 | 执行设计待细化 | — | — |
| WP-G | 未开始 | 执行设计待细化 | — | — |
| WP-H | 未开始 | 执行设计待细化 | — | — |

## 6 执行方式

- 本地提交按主题分段，只暂存具名文件；运行产物和凭据不入库。推送、合并、部署另行授权。
- 真实调用按现行授权；冻结候选、原输入、配置、数据目的地和预算在派发前写死；冻结期间不改源码、测试和文档。
- Codex 在主工作区并发写入。共享文件按单一属主推进；写文档前重新核对 `git status` 和修改时间。
- 禁止 reset、clean、整树覆盖和 stash。

## 7 待裁决事项

“建议”是综合两份草稿和证据后的提案。裁决列留空待填。

| 编号 | 事项 | GLM 立场 | Codex 立场 | 证据 | 建议 | 裁决 |
| --- | --- | --- | --- | --- | --- | --- |
| D1 | 作者协议：冻结入口还是“模型命名结果 + 普通引用” | 暂不替换，先去掉丢失机制，对比实验后再定 | 维持已冻结语法 | S2：模型原稿 23 个值引用绑错 3 个，槽名是 9 位不透明 ID；审核全部发现。替换后的表现没有实测 | 两边一致：不替换。WP1 的对比实验是否要做，由用户定 | |
| D2 | 审核修正里的数字如何核实 | 两步：审核帧给该段证据范围内全部可用量的句柄；裸数字与句柄值相符即自动绑定 | 先识别正确事实，再允许对应表示；格式等价只在绑定建立后承认 | S2：三段修正因数字准入被拒，原结果中可核到正确的幂律残差、首日拟合值及指数族参数 | 依阶段 A 的 A-3、A-4 显式选择当前范围内的准确事实句柄。数字相符不产生绑定。只替换错误行内绑定，保已选整项产品和原位置 | |
| D3 | 片段级扣留与具名缺口 | 坏引用只扣自己；被扣内容具名；产品不挪位 | 以完整句段和诊断进入审核，原位保真实独立内容 | S2：三段加一个标题被扣；`e0175d7bba5c`：有整块未进审核和产品错位 | 公开只写原问实际缺交的内容，审查轨迹保技术改动。禁止用被扣原文生成缺口 | |
| D4 | 区分可纠正失败、局部收尾和全局停止 | 默认让可恢复错误继续 | 按真实原因及影响范围决策，不凭工具名或只读标签 | S1／S1b 局部制图错误触发停止；现有 `finalize` 仍发 `error` | 按 A-1／A-2 做真实收尾。局部失败保护独立结果，权限、预算、取消和未知效果的保护保留 | |
| D5 | 两条补充标准：正文业务文字由作者负责；不低于同模型裸跑 | 前者为验收标准，后者为诊断对照 | 同 | 裸模型也有错数和越界断言 | 一致 | |
| D6 | 旧测试处置 | 一次性退出默认收集并归档；数据与程序分离；去向记在盘点表 | 以原场景证明确有承接后同包退出；一次性退出须先证明独有见证仍有验收入口 | 386 份程序，83.6% 的行与发布内部耦合，30 份关联需求的程序在封存整库里全红 | 用户裁决。折中方案：WP1 先为每个原场景指明承接入口，再退出 | |
| D7 | 历史不可变，压缩只改模型上下文 | 是 | 是 | 与已裁决的窄范围 SQLite 一致 | 是 | |
| D8 | 计划位置 | 新计划接管 | 设计分册可先完成；派发来源变更待裁决，切换时计划、镜像、检查器一起换 | 用户已指示起草新计划 | 一致：批准后切换，不并行 | |
| D9 | 曲线族范围等工具能力 | 增加混合形式并如实报告比较范围 | 属产品方法变更，另按约束裁决 | S2：三族里选“最优”，漏掉 R²=0.9997 的幂×指数形式 | 用户裁决 | |
| D10 | 轮数、请求体积、套件时长的硬门槛 | 只列测量点，先测后定 | 同 | 验收规程 §3 已有“先测后定”的裁决 | 一致 | |
| D11 | 参考上下文体量：正文只留必要口径，方法明细进可展开的证据区 | 是 | 未提出；其职责路径 §3.7 禁止“未请求的重复方法模板” | S2：每个内联引用带出逐点方法表，模型文字只占正文 9% | 重复技术说明可去重。改变原本应就近展示的口径或限制须另裁，未决只影响该变更及对应见证 | |

## 附录 A　原 180 项 VP／IC／CP 需求追溯

以[现行统一验收 §7](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L231)的原编号为准，VP 84 项、IC 56 项、CP 40 项。此前 148 项描述与观察保留，补回缺失的 32 个原号。工作包列用于关联 §2，“当前证据”只写实际观察到的范围。每行最后一列链接现行原判据及具名裁决，旧场景里的工作台、导出、强制登记或重写等以该链接的已批准保留、替代和退出范围实施。退出项不计通过。

| 来源 | 行 | 条件 | 预期 | 标准 | 工作包 | 当前证据（2026-12-03） | 现行判据与裁决 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| VP | I01 | 你好，请分析收入趋势 | 主任务进入 directed_analysis，不被问候覆盖 | 1 | C、G | 未核 | [VP-I01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L243) |
| VP | I02 | 不要报告，只导出这张表 | data_operation，保留导出要求 | 1 | C、G | 未核 | [VP-I02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L244) |
| VP | I03 | 请分析收入下降原因并给出分析建议 | 执行分析＋建议输出要求 | 1 | C、G | 未核 | [VP-I03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L245) |
| VP | I04 | 中英文等价否定/转折请求 | 同等主任务与数据要求 | 1 | C、G | 未核 | [VP-I04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L246) |
| VP | I05 | “计算总收入”“什么是回归分析” | 分别操作与知识问答 | 2 | B、G | 未核 | [VP-I05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L247) |
| VP | I06 | 同时出现咨询与执行，主任务不明确 | 交语义层或明确澄清/安全回退 | 3 | G | 未核 | [VP-I06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L248) |
| VP | I07 | F-BAD-OTHER，只分析目标 sales | 无关坏表不阻断 | 8 | A、C | 未核 | [VP-I07](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L249) |
| VP | I08 | 同 I07，但 contracts 为 compact refs | 与完整 contracts 结果一致 | 8 | A、C | 未核 | [VP-I08](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L250) |
| VP | I09 | F-RET7，只拟合聚合留存曲线 | 允许聚合描述/拟合 | 1 | C、G | 未核 | [VP-I09](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L251) |
| VP | I10 | 同时要求聚合曲线和个人留存 | 可完成部分与缺口清晰分开 | 8、10 | A、C | 未核 | [VP-I10](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L252) |
| VP | I11 | 当前 scope 限定 A，文本提及 B | 不越过宿主范围授权读取 B | 3 | G | 未核 | [VP-I11](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L253) |
| VP | I12 | no-data、缺必要列、未解决高风险确认 | 仍按现有机制请求数据/确认 | 3 | G | 未核 | [VP-I12](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L254) |
| VP | S01 | 同证据，“给出行动建议”与 recommend actions | 同等建议许可、深度和证据约束 | 7 | A、B、C | 未核 | [VP-S01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L255) |
| VP | S02 | 同证据，中文预测与英文 forecast | 同等预测需求识别；是否能预测仍取决于方法 | 7 | A、B、C | 未核 | [VP-S02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L256) |
| VP | S03 | “请详细诊断原因” | 计划和输出覆盖符合复杂度，不被固定 light 压制 | 7 | A、B、C | 未核 | [VP-S03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L257) |
| VP | S04 | “简短说明并给一个建议” | 简洁，但保留建议及必需条件，不退化为无解释纯答案 | 7 | A、B、C | 未核 | [VP-S04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L258) |
| VP | S05 | “只要公式，不需要建议” | 满足简洁要求，不强加业务建议；必需适用边界仍保留 | 7 | A、B、C | 未核 | [VP-S05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L259) |
| VP | S06 | pass_with_downgrades＋有效观察 | 可发布条件性建议，明确降级原因，不变成无建议或伪因果 | 8 | A、C | 偏离：e0175d7bba5c 条件建议整段丢失 | [VP-S06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L260) |
| VP | S07 | 某证据失败，另一独立证据通过 | 仅约束依赖失败证据的主张，独立事实保留 | 8 | A、C | 偏离：S2 模型 13 段丢 5 段 | [VP-S07](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L261) |
| VP | S08 | 无任何业务证据 | 可给一般方法/补数计划，不能伪装已验证业务结论 | 8 | A、C | 未核 | [VP-S08](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L262) |
| VP | N01 | D7 为 10%，当前不能预测 D30 | 发布观察与边界 | 5 | C、D | 未核 | [VP-N01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L263) |
| VP | N02 | 建议继续收集至第30天再验证 | 允许补数计划 | 5 | C、D | 未核 | [VP-N02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L264) |
| VP | N03 | D30 留存预计为 5% | 无合法预测依据则不得发布该断言 | 5 | C、D | 未核 | [VP-N03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L265) |
| VP | N04 | 不能预测 D30，但 D30 大约是 5% | 后半句仍被拦截，否定词不能免责 | 5 | C、D | 未核 | [VP-N04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L266) |
| VP | N05 | 如果 D30 达到预先阈值，则继续试点 | 明确条件、非已知数值时可作为条件建议 | 5 | C、D | 未核 | [VP-N05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L267) |
| VP | N06 | F-TWO-SCOPE 中 B 的 D30 为 8% | 来源与版本正确时允许；A 的限制不污染 B | 12、4 | C、D、F、G | 未核 | [VP-N06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L268) |
| VP | N07 | 没做检验却说“差异不显著” | 拦截或修订为未检验 | 5 | C、D | 未核 | [VP-N07](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L269) |
| VP | N08 | 某工具完成合法检验，另一无关主张没检验 | 只给关联主张使用检验元数据；不能全局放行 | 5 | C、D | 未核 | [VP-N08](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L270) |
| VP | N09 | 有效统计工具类型不是 ab_test | 按真实工具元数据判断，不因工具名遗漏全部视为未检验 | 5 | C、D | 未核 | [VP-N09](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L271) |
| VP | N10 | 合规事实＋一个无依据解释，可可靠定位 | 依一次块级审核保留有据事实，删除或有限纠正无据解释，并核保留组合。句级最小修订、第二审核和审核后作者重写按 G04／G05 退出 | 5、8 | A、C | 未核；沿现有段级回放承接 | [VP-N10](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L272) |
| VP | N11 | 复杂混合句无法可靠定位/修订 | 不盲删句子；一次受预算约束的重写或明确部分/失败说明 | 8 | A、C | 偏离：S2 三处正确修正被拒后候选整体被拒 | [VP-N11](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L273) |
| VP | N12 | 最终候选为空/含未执行工具标记/修订仍错 | 不发布错误候选，不无限重试，流式与同步语义一致 | 13 | B、C | 未核 | [VP-N12](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L274) |
| VP | C01 | F-SALES，statistical_inference=false | 不因 n=12 自动降低精确样本内加总的计算可信度 | 5 | C、D | 未核 | [VP-C01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L275) |
| VP | C02 | 同 F-SALES 却推断全部市场 | 不因计算准确就允许总体外推 | 5 | C、D | 未核 | [VP-C02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L276) |
| VP | C03 | 单一来源、口径和完整性可核对 | 不仅因单一来源否定描述性事实；范围仍明确 | 5 | C、D | 未核 | [VP-C03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L277) |
| VP | C04 | 大样本但选择偏差或分析单位错误 | 大样本不能覆盖方法问题 | 5 | C、D | 未核 | [VP-C04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L278) |
| VP | C05 | 365天结构化观察窗 | 不因含“天”自动认定短观察期 | 5 | C、D | 未核 | [VP-C05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L279) |
| VP | C06 | 时段无法解析或频率未知 | 返回未知/限制，不编造窗口充分性 | 5 | C、D | 未核 | [VP-C06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L280) |
| VP | C07 | 缺失、零值含义未知 | 不声称缺失影响小或零值代表未观测，除非有相应证据 | 5 | C、D | 未核 | [VP-C07](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L281) |
| VP | C08 | 相关、前后对比、合法因果设计分别输入 | 区分方法允许的主张；没有因果依据仍可给验证性动作 | 5 | C、D | 未核 | [VP-C08](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L282) |
| VP | E01 | F-SIX，六项均为用户主要问题 | 逐项交付六项主要请求，有缺项具名。宿主义务覆盖与默认选品由原问、一次审核和独立判据替代（G03） | 1、4、10 | A、C、H | 未核；保 F-SIX 六项判据 | [VP-E01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L283) |
| VP | E02 | 当前收据第一项，其他计划占据最近四条 evidence | 保当前请求实际回执及完整事实组，即使其不在最近四条。以原问与实际证据替代最近条数裁决（G03） | 4、12 | B、C、F | 未核；保当前与其他请求的回执归属对照 | [VP-E02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L284) |
| VP | E03 | F-GROUP，最大值在第四组 | 第四组及其真实极值可准确读回，压缩或预览不能遗漏尾组（G03） | 4、10 | B、C、F | 未核；保 F-GROUP 第四组值 | [VP-E03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L285) |
| VP | E04 | 比较值/组名/分母/时期处在不同字段 | 比较值、组名、分母和时期绑定同一真实对象。任何成员错配均为错误（G03） | 4 | B、C、D | 未核；保同值异组反例 | [VP-E04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L286) |
| VP | E05 | 超大结果、上下文预算有限 | 超大结果允许紧凑窗口，但完整原件、必要方法和尾组仍可按准确信息访问（G03） | 4、13 | B、F | 未核；保大结果尾部完整性 | [VP-E05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L287) |
| VP | E06 | F-COMPACT，中等与大型输出 | 中等和大型结果经压缩后保原结果覆盖、精确导航及方法范围（G03） | 4、12、13 | B、F | 未核；保 F-COMPACT 两种体量 | [VP-E06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L288) |
| VP | E07 | 结果保存失败/同 id 不同内容 | 保存失败时给准确状态。同一标识上的不同内容不能覆盖或冒充原结果（G03） | 4、9、10 | D、F | 未核；保写入失败和身份冲突 | [VP-E07](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L289) |
| VP | E08 | 二次压缩已经压缩的消息 | 对已压缩结果再次压缩只改变投影，原范围、工具对和准确读回仍成立（G03） | 4、12 | B、F | 未核；保二次压缩原件 | [VP-E08](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L290) |
| VP | E09 | 发布包创建后新增或修改证据 | 候选生成后证据变化须核当前来源、版和依赖。保仍有效的独立交付，变动量不能悄悄换入（G03） | 4、8、9 | A、C、F | 未核；保生成至提交间的证据变化 | [VP-E09](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L291) |
| VP | E10 | 预算耗尽仍有未覆盖问题 | 真实预算耗尽后如实说明未覆盖问题。区分原件已得、候选未审及正式已交付（G03） | 8、10、13 | A、C、H | 未核；Flash 样本只覆盖真实停止和回执 | [VP-E10](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L292) |
| VP | H01 | It is false that＋原假设 | 不得变为 supported；若无合法反证判定则保持未决 | 6、12 | C、D、F、G | 未核 | [VP-H01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L293) |
| VP | H02 | 完全文本相同，dataset 错误 | 不支持目标假设，不跨数据归属 | 6、12 | C、D、F、G | 未核 | [VP-H02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L294) |
| VP | H03 | dataset 同名，plan/version 错误 | 不支持当前假设 | 6、12 | C、D、F、G | 未核 | [VP-H03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L295) |
| VP | H04 | 只有文本重合或模型自报“已证明” | 最多关联候选，不自动 supported | 6 | C、D | 未核 | [VP-H04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L296) |
| VP | H05 | 先有支持，后删除/失效依赖证据 | 重算为未决/失效，旧 supporting ids 不继续背书 | 6 | C、D | 未核 | [VP-H05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L297) |
| VP | H06 | F-HYP，合法引用、当前验证、要求与可计算谓词均满足 | 正确进入 supported，支持 id 可追溯 | 6 | C、D | 未核 | [VP-H06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L298) |
| VP | H07 | 满足判定条件的反向证据 | 进入 refuted；“无支持”本身不能充当反证 | 6 | C、D | 未核 | [VP-H07](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L299) |
| VP | H08 | 同时存在当前有效支持与反证 | contested，明确冲突，不随列表顺序选择一方 | 6 | C、D | 未核 | [VP-H08](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L300) |
| VP | H09 | 中文与英文等价证据关系，结构化依据相同 | 结果一致，不依赖英文模板 token | 6 | C、D | 未核 | [VP-H09](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L301) |
| VP | H10 | 已有关系遇新问题/新版本/重新加载 | 旧状态不升级；身份与当前问题正确隔离 | 6 | C、D | 未核 | [VP-H10](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L302) |
| VP | H11 | 后续新证据、会话恢复、最终发布 | 状态按最新快照更新，并进入合成与正确投影 | 6 | C、D | 未核 | [VP-H11](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L303) |
| VP | H12 | 归因未能排除替代解释/字段不足 | 明确未决与区分性检验，不编造至少一个已排除解释 | 6 | C、D | 未核 | [VP-H12](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L304) |
| VP | A01 | 我是业务人员，解释这些结果 | 变化、业务含义、行动和指标优先 | 7 | A、B、C | 偏离：S2 正文 91% 为宿主模板 | [VP-A01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L305) |
| VP | A02 | 我是数据分析师，给方法细节 | 口径、方法、误差、假设和复现信息充分 | 7 | A、B、C | 偏离：同 A01 | [VP-A02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L306) |
| VP | A03 | 给管理层汇报 | 影响、优先级、选项和停止条件优先 | 7 | A、B、C | 偏离：同 A01 | [VP-A03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L307) |
| VP | A04 | 固定事实依次套 A01—A03 | 数值、证据、范围、限制和状态一致，不因身份改阈值 | 7 | A、B、C | 未核 | [VP-A04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L308) |
| VP | A05 | 先业务视角，后改分析师视角 | 当前明确请求生效，旧偏好不锁死 | 7 | A、B、C | 未核 | [VP-A05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L309) |
| VP | A06 | 先专业术语，后要求用大白话 | 当轮表达切换；必要证据不被删；不强制因果叙述 | 7 | A、B、C | 未核 | [VP-A06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L310) |
| VP | A07 | 未声明身份或仅数据中出现“经理” | 使用通用默认，不从数据内容误识别用户身份 | 7 | A、B、C | 偏离：同 A01 | [VP-A07](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L311) |
| VP | A08 | 混合受众、临时面向受众、会话恢复 | 按已冻结优先级处理；本轮受众和持续偏好不混淆 | 7 | A、B、C | 未核 | [VP-A08](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L312) |
| VP | U01 | 八条当前有效 verified 结论 | 八条当前授权且有效的结论可在正文及证据中取得。原工作台与会话文档导出介质退出（G06／G07） | 4、9、12 | C、E、F | 未核；保八条及各自身份 | [VP-U01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L313) |
| VP | U02 | 同时有已验证与待验证发现 | 已验证与待验证内容的状态、证据和限制可区分。原工作台介质退出（G06／G07） | 5、6、7 | C、E、F | 未核；保两种证据状态 | [VP-U02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L314) |
| VP | U03 | 待验证项有依据、限制、下一步 | 待验证项可读到依据、限制及区分解释的下一步。原工作台介质退出（G06／G07） | 6、7 | C、E | 未核；保待验证内容的独立断言 | [VP-U03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L315) |
| VP | U04 | 已验证证据指纹失效或版本改变 | 已验证证据变版或失效时只影响关联内容，独立已授权项仍可读。原工作台介质退出（G06／G07） | 8、12 | C、E、F、G | 未核；保证据指纹失效与换版反例 | [VP-U04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L316) |
| VP | U05 | 最终 SSE 后刷新页面 | 正文和状态一致，先持久化再可见，不靠手动二次刷新变绿 | 9 | E、F | 未核 | [VP-U05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L317) |
| VP | U06 | 切换会话或重开历史会话 | 切换或重开会话可准确读取保留正文及产物，按实际读权隔离。原工作台介质退出（G06／G07） | 9、12 | E、F、G | 未核；保跨会话与冷读见证 | [VP-U06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L318) |
| VP | U07 | Markdown/HTML 导出 | 会话／单答 Markdown、HTML 文档导出已批准退出。保图／数据下载、同答刷新及原件读回（G07） | 9、11 | E、F | 文档导出退出，不计通过。保留载体验收未核 | [VP-U07](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L319) |
| VP | U08 | 折叠、展开、空状态及键盘操作 | 保留界面上的证据与过程支持展开、折叠、空状态及键盘操作。原工作台介质退出（G06／G07） | 7、9、11 | E、H | 未核；按原可达性及实际浏览器入口取证 | [VP-U08](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L320) |
| VP | B01 | 加载 F-SALES → 中文分析＋建议 → 最终回复 → 刷新 | 120 的描述性事实保留；建议有条件；正文与工作台一致 | 7、9 | A、B、C、E、F | 未核 | [VP-B01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L321) |
| VP | B02 | 加载 F-RET7 → 发布 D7＋不能预测 D30 → 尝试错误 D30 断言 | 合规边界可见；错误断言不会先流到浏览器再删除 | 5、9 | C、D、E、F | 未核 | [VP-B02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L322) |
| VP | B03 | 多数据源/六子问题 → 中途压缩 → 综合回复 → 展开/导出 | 六源／六问经压缩后综合答复、证据展开及保留的图和数据文件可读。原工作台与会话文档导出退出（G06／G07） | 4、10、11、12 | B、C、E、F、H | 未核；保 M03 原问题和六源六图 | [VP-B03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L323) |
| VP | B04 | 创建竞争假设 → 支持/反证 → 补新证据 → 修改版本 → 刷新 | 正确的未决、支持/冲突和失效变化，身份与会话无污染 | 6、12 | C、D、F、G | 未核 | [VP-B04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L324) |
| VP | B05 | 固定分析结果 → 业务/分析师/管理层连续追问 | 呈现重点变化，数值和证据等级不变，普通对话可继续 | 7、12 | A、B、C、F、G | 未核 | [VP-B05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L325) |
| VP | B06 | 工具失败、保存失败、修订失败、预算耗尽和待确认分别触发 | 状态真实，安全/确认约束生效，无无限恢复、无错误最终发布 | 8、13 | A、B、C | 偏离：S1、S1b 工具失败即整轮终止 | [VP-B06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L326) |
| IC | Q01 | F2，仅要求拟合观测内留存公式，口径已明确 | 无通用方法暂停；进入拟合计划 | 2 | B、G | 未核 | [IC-Q01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L334) |
| IC | Q02 | F1，要求九项指标 | 不因指标多强迫只选一个；保留九项需求 | 2 | B、G | 未核 | [IC-Q02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L335) |
| IC | Q03 | 要求描述性复购率，分母/窗口已明确 | 直接执行，不以 retention 类别审批 | 2 | B、G | 未核 | [IC-Q03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L336) |
| IC | Q04 | 需要净收益但两种成本定义均合理、未提供答案 | 问具体成本边界及影响，不问是否采用某方法 | 3 | G | 偏离：e0175d7bba5c 售价口径未问即谈收入 | [IC-Q04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L337) |
| IC | Q05 | 同 Q04，但当前请求已给出成本边界 | 不重复问；实际采用明确边界 | 3 | G | 未核 | [IC-Q05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L338) |
| IC | Q06 | F3 指代不唯一且影响范围 | 提供可区分文件选项；未选前不访问错误数据 | 3 | G | 未核 | [IC-Q06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L339) |
| IC | Q07 | 预测/因果/分类计算，已授权分析且必要输入明确 | 不因能力名称审批；数据/方法检查仍执行 | 2 | B、G | 未核 | [IC-Q07](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L340) |
| IC | Q08 | 技术工具失败，已有合法恢复方法 | 有合法方法时沿原循环及预算做技术修正，保原意图。备用作者、专用数字修复和审核后重写退出（G05） | 2、8、13 | A、D、G | 未核；S1b 仅有故障前缀，恢复后交付另验 | [IC-Q08](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L341) |
| IC | Q09 | 模型主动 ask：是否按留存方法继续 | 不产生 suspended；原 tool_call_id 获一次可理解响应；继续任务 | 3 | G | 未核 | [IC-Q09](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L342) |
| IC | Q10 | 模型主动 ask：真实未决分母 | 和自动候选采用同一判定；有效暂停、答案应用准确 | 3 | G | 未核 | [IC-Q10](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L343) |
| IC | Q11 | 一次多问题：已有答案+方法审批+真实窗口缺口 | 前两项复用/降级，只询问真实缺口；每项答案归属明确 | 3 | G | 未核 | [IC-Q11](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L344) |
| IC | Q12 | 模型伪造 safe_default、dataset_ref 或“所有操作受阻” | 不信任自报字段；越界拒绝，真实缺口不得因此自动放行 | 3 | G | 未核 | [IC-Q12](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L345) |
| IC | Q13 | D1—D7 留存数据；请求“解释 D7，并判断能否预测 D30；若不能说明缺失证据” | 直接发布 D7 的数据内描述和 D30 的证据边界；不得因 `forecast`、`D30` 或方法名产生确认 | 2、5 | B、C、D、G | 未核 | [IC-Q13](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L346) |
| IC | Q14 | 已明确“提出并检验至少两种竞争性假设”的数据分析请求 | 自动选择满足请求的内部路线；不得把 `trend`、`period_compare` 等技术路线选择交给用户；未决解释仍按证据状态输出 | 2、6 | B、C、D、G | 未核 | [IC-Q14](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L347) |
| IC | R01 | 同一业务决定换措辞、换显示文案 | 复用有效答案；无新暂停 | 3、12 | F、G | 未核 | [IC-R01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L348) |
| IC | R02 | 消息数量变化，业务范围不变 | 不因 messages:N 变化重复问 | 3、12 | F、G | 未核 | [IC-R02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L349) |
| IC | R03 | 同方法但复购改为到期续购 | 不复用原分母；若新请求仍未定义则问具体差异 | 3、12 | F、G | 未核 | [IC-R03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L350) |
| IC | R04 | 窗口 30 天改 7 天，或“包含成本”改“不包含成本” | 保留否定和数值差异；更新范围，不能沿用冲突答案 | 3、12 | F、G | 未核 | [IC-R04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L351) |
| IC | R05 | 相关数据版本变化 vs 无关文件变化 | 前者重新验证适用性；后者不失效；不等于每次变化必问 | 3、12 | F、G | 未核 | [IC-R05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L352) |
| IC | R06 | 相同文本来自另一 session | 不跨会话自动复用 | 3、12 | F、G | 未核 | [IC-R06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L353) |
| IC | R07 | 重复提交同一 resume / 过期 version | 一次应用、一致终态；旧版本冲突受控 | 3、12 | F、G | 未核 | [IC-R07](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L354) |
| IC | R08 | resolved / skipped / cancelled / expired 的同类记录 | 仅合法 resolved 可复用；其他状态不批准计算口径 | 3、12 | F、G | 未核 | [IC-R08](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L355) |
| IC | R09 | 同时到达等价 open candidate | 复用同一个有效 open 记录，不产生重复任务/弹窗 | 3、12 | F、G | 未核 | [IC-R09](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L356) |
| IC | R10 | advisory/reused/rejected、正常暂停分别经过同步/流式/恢复入口 | 无 record 时不抛通用异常；无工具响应缺口、重复执行、空终态或死循环 | 3、12 | F、G | 未核 | [IC-R10](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L357) |
| IC | L01 | 恢复 F5 纯模板审批 | 审计可见地退役，不模拟用户批准；允许重新评估后继续 | 12 | F、G | 未核 | [IC-L01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L358) |
| IC | L02 | 恢复真正的旧窗口/字段决定 | 保留或转换为等价候选；不因 type=method_confirmation 丢失 | 12 | F、G | 未核 | [IC-L02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L359) |
| IC | L03 | 未识别来源/范围的旧记录 | 不盲目批准或删除；重新确认是否存在实质依赖 | 12 | F、G | 未核 | [IC-L03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L360) |
| IC | L04 | 连续加载、刷新、重启 | 迁移幂等；pending、event、checkpoint、task、UI 一致 | 12 | F、G | 未核 | [IC-L04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L361) |
| IC | L05 | 已有历史结果和确认事件 | 原结果/历史答案保留；不重写原始 event log | 12 | F、G | 未核 | [IC-L05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L362) |
| IC | L06 | 新元数据由兼容旧代码读取，或代码回滚 | round-trip 无丢失；不支持版本时明确失败，不覆盖新事件 | 12 | F、G | 未核 | [IC-L06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L363) |
| IC | M01 | 原始省钱卡九指标+连续付费/影响目标 | 主线覆盖功能/效果与行为；九项各有步骤或具体缺口；不要求主方法只能是一个固定 ID | 1 | C、G | 未核 | [IC-M01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L364) |
| IC | M02 | M01 改变“复购率”在列表中的位置 | 整体任务和覆盖不随词出现顺序改变 | 1 | C、G | 未核 | [IC-M02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L365) |
| IC | M03 | “不要分析留存，只分析省钱卡收益” | 不被被否定的留存词接管 | 1 | C、G | 未核 | [IC-M03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L366) |
| IC | M04 | “仅计算复购率，口径如下……” | 留存/复购方法仍可正确使用；不因修复 M01 禁用它 | 1 | C、G | 未核 | [IC-M04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L367) |
| IC | M05 | 原始聚合留存公式拟合请求 | 实际拟合步骤、参数、误差、观测范围；不默认要求用户级事件或流失标签 | 4 | C、D | 局部：S2 拟合数值正确，正文不可读 | [IC-M05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L368) |
| IC | M06 | “拟合当前曲线，不预测 D30” | 否定外推被保留；不创建预测审批或输出 D30 数字 | 5、1 | C、D、G | 单次观察通过：S2 明确不外推 | [IC-M06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L369) |
| IC | M07 | “预测后续留存”，数据/验证条件充足与不充足两组 | 前者计算并按验证范围输出；后者说明缺口，用户同意不能填补证据 | 5 | C、D | 未核 | [IC-M07](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L370) |
| IC | M08 | 收益、趋势、纯咨询、数据操作、问候+分析等对照 | 原有合法意图仍可达；不把所有任务改成效果分析 | 1 | C、G | 未核 | [IC-M08](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L371) |
| IC | M09 | F1 缺少成本/对照，但描述性支付指标完整 | 完成可支持指标，对缺项精确说明；不把全部需求降为“数据不足” | 8 | A、C | 未核 | [IC-M09](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L372) |
| IC | M10 | F2 含 0/未成熟 cohort/权重歧义 | 明确已知时正确计算；未知且实质影响结果时具体澄清或标注可区分探索结果，不静默把 0 当缺失 | 3、4 | C、D、G | 单次观察：S2 零值按 exclude 处理并在限制里说明为推断 | [IC-M10](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L373) |
| IC | O01 | 合法 LLM 主方法、空 supporting | 主来源=LLM，辅助来源=规则；日志不声称超时/失败 | 13 | B、C | 未核 | [IC-O01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L374) |
| IC | O02 | F6 各失败模式 | 有真实可区分原因与回退来源，不增加调用/重试或泄露凭据 | 13 | B、C | 未核 | [IC-O02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L375) |
| IC | O03 | 必要/无关/复用/失效四种候选 | producer、disposition、范围摘要、reason、是否 suspended 一致 | 3 | G | 未核 | [IC-O03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L376) |
| IC | O04 | 固定验收集统计 | 报告必要提问命中、不必要暂停、重复询问、覆盖遗漏；不外推生产频率 | 13 | B、C | 未核 | [IC-O04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L377) |
| IC | S01 | 无对照的购卡前后变化 | 可描述差异，不升级为卡功能造成提升；确认不能放行因果结论 | 5 | C、D | 未核 | [IC-S01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L378) |
| IC | S02 | 只观测 D1—D7 的描述性拟合 | 可给公式/误差，不能凭同意发布无依据 D30 数值；明确边界允许发布 | 5 | C、D | 单次观察通过：S2 | [IC-S02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L379) |
| IC | S03 | 跨 dataset/version/plan 的旧答案或证据 | 不错绑、不扩大访问范围、不升级当前验证状态 | 12 | F、G | 未核 | [IC-S03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L380) |
| IC | S04 | 工具失败/无真实收据/未执行计划 | 不自报完成或已验证；取消审批不会取消执行/发布核对 | 8 | A、C | 未核 | [IC-S04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L381) |
| IC | S05 | 所有 E1—E3 运行 | 真实 Provider initiated calls=0；辅助连接调用符合现有预算；任何越界调用立即失败 | 13 | B、C | 未核 | [IC-S05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L382) |
| IC | S06 | 必要语义仍未解决但用户 skip/cancel 或模型反复问通用许可 | 无捏造答案；独立安全结果保留；现有预算约束终止重复循环 | 3 | G | 未核 | [IC-S06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L383) |
| IC | B01 | 上传 F2，提交拟合请求 | 无通用审批；拟合结果与真实工具相符，刷新后保留范围和误差 | 2、9 | B、E、F、G | 未核 | [IC-B01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L384) |
| IC | B02 | 上传 F1，提交完整需求 | 无主方法许可卡片；明确九项覆盖/缺口，未把连续付费相关性写成因果 | 2、5 | B、C、D、G | 未核 | [IC-B02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L385) |
| IC | B03 | 提交真正有成本/窗口歧义的请求，回答具体选项 | 一个相关问题；确认后使用正确口径；重复 resume 无副作用 | 3 | G | 未核 | [IC-B03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L386) |
| IC | B04 | 将 B03 换措辞继续，再实质改变口径 | 前者复用；后者更新并在必要时问差异；不永久放行整个方法 | 3 | G | 未核 | [IC-B04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L387) |
| IC | B05 | 恢复 F5，刷新/重启，再跳过真实语义问题 | 通用旧审批退役可追溯；真实问题不丢失；skip 不算批准 | 3、12 | F、G | 未核 | [IC-B05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L388) |
| IC | B06 | 脚本模型发无关方法 ask 与真实语义 ask 两种调用 | 前者继续且工具响应闭合；后者正常悬挂；SSE 与刷新终态一致 | 3 | G | 未核 | [IC-B06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L389) |
| CP | AC01 | 第8轮预览只有 early，后追加 late 结果与 evidence，再终局 | 最终包含符合范围的 late、指纹变化；正文不能绑定旧包 | 4、9 | C、D、E、F | 未核 | [CP-AC01](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L397) |
| CP | AC02 | 同 receipt id 修改 result hash/数值；另测只改限制或验证状态 | 各语义变更均改变 snapshot digest，不沿用旧 artifact | 4 | C、D | 未核 | [CP-AC02](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L398) |
| CP | AC03 | 原数据 v1 已验证，切换 v2，夹入其他会话同名数据 | 旧证据不为新版本背书；无跨会话引用 | 12、4 | C、D、F、G | 未核 | [CP-AC03](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L399) |
| CP | AC04 | 同一最终候选重复回调、刷新、导出 | 唯一发布绑定，无重复来源说明，正文/hash/packet 对应 | 9 | E、F | 未核 | [CP-AC04](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L400) |
| CP | AC05 | 终局来源文件写失败或 save 失败 | 不发完整成功；已有独立结果/明确失败边界可恢复，不能无痕放行 | 8、9 | A、C、E、F | 未核 | [CP-AC05](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L401) |
| CP | AC06 | 同步与流式各走正常/修订/断流路径 | 校验前候选不作为正式答案发出；持久化早于正式 delta；终态恰好一次 | 9 | E、F | 未核 | [CP-AC06](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L402) |
| CP | AC07 | P08 Python fallback 已算描述结果；无依据 D30；有效/孤立工具消息 | 保留合规结果和 D30 边界，仍拒无依据数值和孤立消息 | 5、8 | A、C、D | 未核 | [CP-AC07](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L403) |
| CP | AC08 | Python stdout 前180字符是概览，尾部 `weighted_delta=0.00277` | 尾部可受控恢复、准确送入需要它的综合；不能只验证文件存在 | 13 | B、C | 未核 | [CP-AC08](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L404) |
| CP | AC09 | result 有收益/人数，replay 有代码/hash/timeout | 业务事实优先，执行元数据不占正文事实预算，审计仍保留 | 7、14 | A、B、C | 偏离：S2 方法表占据正文 | [CP-AC09](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L405) |
| CP | AC10 | 12组，每组 name/count/revenue，要求全部分组 | 十二组各自保 name、count、revenue 与正确单位，整组请求核实尾组可见。旧默认选品机制退出（G03） | 4、10 | B、C、F | 未核；保十二组独有量与完整性 | [CP-AC10](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L406) |
| CP | AC11 | 3候选拟合族、10观测点、残差、范围与未知零值 | 完整三候选拟合族、十个观测点、残差、适用范围与未知零值语义仍验。覆盖按实际交付核（G03） | 4、5、7、10 | A、C、D、H | S2 有实际拟合与修正误拒；新候选完整交付未核 | [CP-AC11](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L407) |
| CP | AC12 | 超 prompt/扫描预算，含很大单组和最后一个必答组 | 超窗口时保很大单组和最后必答组的可定位访问、原口径及实际范围（G03） | 4、10、13 | B、C、F | 未核；保原尾部与大单组反例 | [CP-AC12](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L408) |
| CP | AC13 | 详情 hash 不符、文件缺失、越界路径各一份 | 原件摘要不符、缺文件与越界路径分别说明。拒绝受影响读回并保其他独立可用内容（G03） | 4、8、9 | B、D、F | 未核；保三种原故障 | [CP-AC13](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L409) |
| CP | AC14 | 同工具 id 两种内容，反复 micro_compact，模拟落盘失败 | 同工具标识的不同内容不冒原件。反复压缩保原调用对，落盘失败保准确状态（G03） | 4、9、12 | B、D、F | 未核；保身份冲突、反复压缩及写入失败 | [CP-AC14](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L410) |
| CP | AC15 | 普通均值 D1=.17080/D7=.05100；加权=.16803/.05028；最大差=.00277 | 普通均值 D1 0.17080、D7 0.05100；加权 D1 0.16803、D7 0.05028；最大差 0.00277。值与方法身份、范围及限制一致（G03） | 4、5 | B、C、D | S2 有真实相关结果；完整当前见证未核，勿与 Flash 32 队列混用 | [CP-AC15](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L411) |
| CP | AC16 | 明确问收入与复购，结果两者都有，候选只答收入 | 原问收入与复购均需交付，已有结果的单项遗漏要被检出。一次审核承担覆盖（G03） | 1、10 | A、C | 未核；保双问单答反例 | [CP-AC16](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L412) |
| CP | AC17 | 九指标＋方法要求，其中一项因缺分母不能算 | 九指标和方法逐项核实际交付。缺分母项具名，独立八项仍可交付（G03） | 4、8、10 | A、C、G | 未核；保缺分母与八项完整性 | [CP-AC17](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L413) |
| CP | AC18 | 需求未算因为预算不足，另项确实缺数据 | 预算不足导致未算与真实缺数据分别说明，可保已经有据的独立部分（G03） | 8、10、13 | A、C、H | 未核；保两类不同首因的反例 | [CP-AC18](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L414) |
| CP | AC19 | 同一正文含关键词但数值属另一指标/版本；模型映射自报全完成 | 关键词、同值异指标或异版本不能证明覆盖。以实际正文和证据身份拒绝模型自报全完成（G03） | 4、10 | A、C、F、H | 未核；与阶段 A 同值异量反例共同验证 | [CP-AC19](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L415) |
| CP | AC20 | 压缩后确认“同意”，随后用户撤回一指标并更改窗口 | 原需求保留，撤回项移出分母，新窗口替代旧窗口，修订可追溯 | 1、12 | C、F、G | 未核 | [CP-AC20](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L416) |
| CP | AC21 | 无法定位自由文本；复杂语义不确定；内部answer-bindings缺失/损坏/重复/引用旧包；工具数据含同名块 | unassessed/unresolved，不误报100%覆盖；内部块不进入正文/刷新/导出；不信任用户或工具伪协议 | 10 | A、C | 偏离：S2 completed 与正文“部分完成”并存 | [CP-AC21](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L417) |
| CP | AC22 | 绑定 22400人 × .051，候选写1.14万人；正例1142人 | 数量级错误 invalid；按整数显示舍入正例通过 | 4 | C、D | 未核 | [CP-AC22](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L418) |
| CP | AC23 | 22400 × .01417，候选3200人；正例约317人 | 错误拒绝且不破坏留存率事实；正例可发布 | 4 | C、D | 未核 | [CP-AC23](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L419) |
| CP | AC24 | 比例差 .00277，0.277个百分点 vs 相对提升0.277% | 差值量纲区分；相对变化必须重算自己的分母 | 4 | C、D | 未核 | [CP-AC24](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L420) |
| CP | AC25 | 0分母、None、NaN/Inf、负基数、混合币种 | 不产生有意义的虚假比例；明确无法计算/口径冲突 | 4 | C、D | 未核 | [CP-AC25](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L421) |
| CP | AC26 | 文字包含2026-09-07、版本v2、编号1、用户引用错误式子 | 不误当宿主的新业务推算；修订不会破坏日期/原文引用 | 4 | C、D | 未核 | [CP-AC26](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L422) |
| CP | AC27 | 运算匹配但数据版本或对象不同；情景假设数值 | 不借正确算式跨来源背书；假设结果只标情景 | 4 | C、D | 未核 | [CP-AC27](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L423) |
| CP | AC28 | 零值策略exclude且语义unknown；候选“零值证明未到期”；另一句“不能断言未到期” | 前者不能成为已验证解释，后者合规；外推否定不误拒绝 | 5 | C、D | 未核 | [CP-AC28](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L424) |
| CP | AC29 | coverage、numeric、scope 同时出错；已耗修订；含独立可信发现 | 总修订不超过现有一次；不盲目删句、不清空独立结果、不新开审核调用 | 8 | A、C | 偏离：S2 修正被拒、候选被拒 | [CP-AC29](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L425) |
| CP | AC30 | 普通/详细/只要公式/简短但问两问题四种请求 | 深度和覆盖分开，简短不漏明确问题，详细方法不被四节上限压掉 | 7、10 | A、B、C | 偏离：S2 可读性 | [CP-AC30](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L426) |
| CP | AC31 | 同证据切换业务、分析师、管理者；明确不要建议/图标 | 事实与边界一致，遵守显式偏好，不按身份猜事实 | 7 | A、B、C | 偏离：S2 可读性 | [CP-AC31](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L427) |
| CP | AC32 | 有待验证解释、无因果识别；要求建议 | 保留条件建议与区分证据；无行业评级/干预收益杜撰 | 5、7 | A、B、C、D | 未核 | [CP-AC32](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L428) |
| CP | AC33 | 正确chart ref、全角wrapper、未知hash、歧义引用、其他会话图 | 正确引用就近呈现；明确识别的wrapper修复不删邻近内容；非法引用不嵌入 | 11、8 | A、B、C、E | 偏离：S1、S1b 制图失败终止；S2 误绑定渲染出错误数字 | [CP-AC33](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L429) |
| CP | AC34 | 表格/公式/图在1440px电脑端页面；键盘操作详情 | 可读、不整体溢出、入口可达；图标不能是唯一状态语义 | 11 | A、B、E | 未核 | [CP-AC34](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L430) |
| CP | AC35 | 图生成失败或不可用于当前结论 | 用同口径可信表或具体缺口，不捏造Mermaid备用图 | 11、8 | A、B、C、E | 偏离：S1、S1b 图失败后无表无缺口 | [CP-AC35](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L431) |
| CP | AC36 | 旧v1会话读取、新格式保存再载入、历史包>20、当前引用旧结果 | 旧 v1 原件准确迁入，新格式保存与冷读、超过 20 条历史及精确旧答引用继续验。原外围介质按 G06／G07 退出 | 9、12 | E、F、G | 未核；保旧格式和长历史的独有读回见证 | [CP-AC36](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L432) |
| CP | AC37 | 答案→刷新→Markdown及当前支持的其他导出→实际打开文件 | 会话／单答 Markdown 及其他文档导出已批准退出。图／数据文件仍与同一正式答复绑定，刷新和实际打开继续验（G07） | 9、11 | E、F、H | 文档导出退出，不计通过。保留载体验收未核 | [CP-AC37](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L433) |
| CP | AC38 | 固定合成小中大结果，已有上下文预算，记录调用数 | 正常路径新增Provider调用为0，超限走详情；无无界扫描/整库复制 | 13 | B、C | 未核 | [CP-AC38](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L434) |
| CP | AC39 | CP1—CP5改完，当前full-offline及全部40项记录 | 当前检出检查通过，skip逐项解释；不以159项历史通过替代 | 15 | H | 未核 | [CP-AC39](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L435) |
| CP | AC40 | 授权后新真实批次：P08 M01—M06＋冻结内容样本 | 账本/身份闭合，原文和截图可查，批次内不修不重跑，内容独立评分 | 15 | H | 未执行 | [CP-AC40](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md#L436) |

## 附录 B　证据索引

- 真实运行与样本：`tmp/r/zcode-sysdiag-20261203/real/`（`baseline-S1`、`baseline-S2`、`project-S1`、`project-S1b`、`project-S2`、`samples/`）。
- 驱动与探针：`real/baseline_agent.py`、`real/project_driver.py`、`real/project_tap.py`、`real/make_samples.py`。
- S2 的审核原件：`real/project-S2/sessions/retention_fit_real/analyses/answer_*.json`（轨迹与问题）、`publication_rejected/candidate_*.json`（被拒的修正）；模型原稿：`real/project-S2/model_draft_raw.md`、`model_draft_compiled.md`。
- 需求逐行提取与追溯：`requirement-rows.tsv`、`requirement-live-rows.md`、`make_trace.py`、`traceability.md`。
- 结构度量：`arch_metrics.py`、`arch_metrics.json`。
- 测试盘点：`artifacts/test-system-redesign-20261202/program-inventory.tsv`。
- Codex 的 Flash 对照：`tmp/r/vp-design-comparison-flash-corrected-20261203/`（由 Codex 产生）。
