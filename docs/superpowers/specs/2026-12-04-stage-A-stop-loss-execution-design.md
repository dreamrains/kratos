# 阶段执行设计 A（重新实施）：止损与保留有依据的分析内容

2026-12-04。**草案，待用户确认。** 确认后本文替换 [2026-12-03 阶段 A 执行设计](2026-12-03-stage-A-stop-loss-execution-design.md) 成为阶段 A 的唯一执行设计；原文 §1 目标、§2 原件与 §8 边界沿用，§3—§7 以本文为准。目标与进度见[唯一计划 Q17](../plans/2026-11-04-requirements-convergence-plan.md#q17-stage-a)。依据：[发布 PRD §6—§7](../../product/trusted-answer-publication-requirements.md)（含 D12）、裁决 D2／D3／D4／D11b。实施者：ZCode（用户 2026-12-04 指派）。

## 0 为什么重新实施

`53cff024`、`8533a4d5`、`c1b8ba17`、`7b9c7ba8` 四次关闭 Q17-A，每次都被一个只改一个输入的独立反例推翻。`7b9c7ba8` 的代码在 HEAD 上 65／65 通过，同时下列探测成立（原件与 SHA-256 见[执行归档](../../audit/2026-12-01-plan-section7-execution-history.md)）：

| 探测 | 只改的输入 | 结果 |
| --- | --- | --- |
| 作者只选第一个产品 | 审核已接受具名缺项段 | 缺项段丢失，多出作者未选的合计 |
| 审核已接受的图 | 审核刚结束到截止点 | 图不交付，答复称“所求图表尚未随正式答复交付” |
| 纯文字答复审核全接受 | 截止点落在提交前 | 答复整体丢弃，终态 `failed` |
| 模型请求报错 | 已有一次计算结果 | `completed` 加部分答复，无任何可见的停止原因 |

共同根因两条：

1. `loop.py:2445-2448` 在 `publish()` 已返回已审答复后，因截止点丢弃该答复并走止损重组；`runtime.py:842-982` 的重组只取已审答复的 `claim` 行，再从头重算组成，`:643-651` 的围栏一旦发现组成有变就丢掉全部已审缺项。
2. `runtime.py:980-981` 吞掉全部 `ContractError`，止损发布失败不留原因。

另两条影响判断的事实：`ToolExecutionBudget.max_elapsed_seconds` 在 `src/` 与配置中从未赋值，时间上限在生产中未启用，产品 PRD 也写明“现有运行超时／预算不变”——前两条探测里的“审核后截止”目前只在测试中可达；生产可达的止损都发生在审核之前。`stop_gap`、`stop_chart` 两个模型侧协议在全部已归档真实证据中出现 0 次。

## 1 基线与范围

**基线 `7b9c7ba8`。** 逐改动点处置：

| 改动点 | 现有实现 | 处置 |
| --- | --- | --- |
| A-1／A-2 制图失败分型、继续与硬停 | `tools/visualization.py:264-297, 337-345, 414-432, 679-692, 1013-1030, 1439-1454`；`loop.py:2085-2115, 2242-2261` | 保留，按 §6 用行为测试重验 |
| A-3／A-4 审核显式句柄修正错绑 | `live_review.py:52-108, 339-346, 476-478, 665-690` | 保留，重验 |
| A-5 内部真实原因 | 审核轨迹保留原因码，公开不透出 | 保留；止损发布失败补真实原因（§4 第 5 步） |
| A-6 坏引用完整语境 | `turns.py:995-1070` | 保留，重验 |
| A-7 公开缺口只来自实际未交付 | `renderer.py:1899-1948` 删除诊断转公开 | 保留 |
| A-8 原选品原位 | `turns.py:942-960` | 保留 |
| A-9 去重 | `renderer.py:850-870` | 保留 |
| A-10 交付状态与读回 | `chat.py:36-224`；run-state `execution_stopped` | 替换公开呈现：补公开停止原因（§4 第 6 步） |
| A-11 作者提示 | `runtime.py:41` | 保留 |
| A-12 D12 止损交付 | `runtime.py:604-651, 771-824, 842-982, 1075-1082` | **整体替换（§3、§4）** |
| 阶段测试 | `tests/test_q17_stage_a_stop_loss.py`（1,658 行，65 节点） | **整体替换（§6）** |

不从 `a1269c97` 全部重写的理由：A-1 至 A-9 是需求的直接实现，评审未发现缺陷，重做不增加保证；不稳定且过度设计的是 D12 止损路径与测试套件，这两块按完整职责替换。

## 2 设计原则

1. **一轮只有一个发布属主。** 公开内容只来自两处：候选里经一次审核接受的段；宿主按真实状态渲染的产品、状态和缺口。审核理由、诊断、被扣原文永不公开。
2. **止损不新增模型调用。** 能交付什么只取决于止损时已经有什么，不重新推导一份已存在的答复。
3. **资格规则只用现有的产品准入**（`deliveries.product_admissions`、`claim_is_result_product`、`formal_product_owners`、`products._private_execution_claims`），不按工具名写特例。
4. **停止原因对用户可见、对审计可见。** 发布失败留真实原因码。
5. **不新增模型侧协议、不新增配置。** 现有 `stop_chart`（用户 12-04 确认）与 `stop_gap` 保留；时间上限不新增配置项。

## 3 止损模型

统一入口 `AgentLoop._stop_events(code, message)`（`loop.py:2299`，9 个调用点不变）。交付规则只看止损时已有什么：

| 止损时已有 | 交付 | 不交付 |
| --- | --- | --- |
| 本轮正式答复已提交 | 读回同一答复；重复或迟到的终结不再提交 | 第二份答复 |
| 本轮已审答复尚未提交 | 已审答复中被接受的全部产品（数值、图、操作结果）及其已审展示票；被接受并标 `stop_gap` 的具名缺项段 | 其余开放正文；作者未选的结果 |
| 有完整回执、没有已审答复 | 当前原问下宿主已准入的结果产品；图表的实际状态；宿主缺口块 | 任何模型文字；未经审核展示的图产物 |
| 没有适格结果，或正式提交失败 | 准确状态与停止原因 | — |
| 用户取消 | 现行取消语义 | 新的回退答复 |

止损原因不区分处理：工具调用／回退／连续错误预算、轮次上限、输出上限、空回包、模型请求失败、工具硬停、时间上限（当前未配置）走同一条路。已审答复那一行对应 PRD D12 原文“开放正文留在内部”：只带具名缺项，不带一般分析。

## 4 改动点操作

### 第 1 步 已审答复的止损取已审组成（`runtime.py`）

`publish_stopped_turn`（`:842-982`）检测到本轮有未提交的已审答复时，不再重算组成，改为调用现有 `_publish_fallback(..., retain_from=已审答复)`（`:779-802` 已有：按当前准入重新接纳已接受的产品、保留已审展示票、保留仍有效的已审文字）。只多一个过滤：保留的文字仅限 `stop_gap is True` 的段。

- `_independent_reviewed_text`（`:612-724`）：增加参数 `only=None`，`only(part)` 为假则跳过；删除 `stop_gaps_only` 整个分支（`:618-628, 633-637, 643-651, 660-663, 671-672, 693`）。
- `_publish_fallback`（`:771`）：删除 `stopped_review`，增加 `retained_text_only=None` 透传。
- 删除 `_reviewed_text_sources`（`:604`）及 `_commit` 里依赖它的止损撤权复查（`:1075-1082`）。撤权由新鲜快照上的 `formal_product_owners` 与 `_independent_reviewed_text` 的证据检查覆盖，与提交前产物失效的现有路径同一机制。
- `_commit`（`:1026`）的 `stop_code` 参数改为布尔 `execution_stopped`，只负责在 `completed_run` 里写运行标记（`:1088-1093`）。
- `service.py:613-614, 637-638`：删除强制的 `semantic_reviewed=True`，只保留 `stop_gap` 透传。普通正文段由 `runtime.py:664-667` 既有豁免判定。

### 第 2 步 无已审答复的止损取宿主准入的结果（`runtime.py`）

`publish_stopped_turn` 的无已审答复分支缩短为：取当前原问的回执（排除已撤权来源）→ `snapshot_for_turn(loop, issued_receipts=…)` → 产品属主来自 `formal_product_owners(read.admissions, retained=准入全集)` 再排除 `_private_execution_claims(host['claims'])` → 叶点去重沿用 `Renderer._curve_cell_covered`。删除 `:885-924` 里按 `run_python`、`transform_data filter`、`effective_n`、`matches(delivery…)` 写的分支。

图表状态（`:949-968`）保留四种：尚未生成、生成失败、已生成未随正式答复交付、未能核验。

### 第 3 步 缺口块的“其余交付范围”说明（`renderer.py:1922-1933`）

“原问其余交付范围尚未核定”不再取决于图表意图是否已知，改为：本次止损答复没有带入任何已审具名缺项段时给出。`issue` 的 `delivery_scope_unknown` 由 `publish_stopped_turn` 在组稿后按实际保留的文字填写。

### 第 4 步 止损发布失败留真实原因（`runtime.py:980-981`、`loop.py:2299-2313`）

`publish_stopped_turn` 在发布失败时抛出带原错误码的 `ContractError('publication_stopped', …)`，只在“没有可交付内容”时返回 `None`。`_stop_events` 捕获后把 `{code, reason}` 写入内部记录 `execution_error`，“内部诊断已记录”从此属实。

### 第 5 步 公开停止原因（`chat.py`、`session/public_messages.py`）

前端不渲染 `error` 事件的文字，也无人读取 `execution_stopped`；停止但已交付答复的轮次，用户目前只能看到正文里的“执行已停止”。改动：

- `public_messages.py` 增加 `stop_notice(code) -> str`，把停止原因码映射为一句公开说明：时间上限、输出上限（保留“提高 MAX_TOKENS 或更换模型”的原建议）、轮次上限、工具预算、执行守卫、工具硬停、模型请求失败、空回包。`chat.py` 现有的 `time_limit_stop` 特例（`:46, 63-65, 190`）改用该映射。
- `chat.py:settle()`：`published and durable.get("execution_stopped")` 时，`execution_notice` 设为 `**执行停止：** <原因>已保留本轮可核的结果，未完成项见答复。`。该字段随 `runs.finish` 写入运行状态，刷新后由 `app.js:_applyRunState` 重新显示；不写入规范会话消息，正式正文不变。

### 第 6 步 测试套件替换（§6）

## 5 接口样例

审核完成后到截止点，两个产品都已接受，其中一段缺项被审核接受：

```text
publish() → 已审答复 A（产品 c1、c2；正文 t1 分析、t2 缺项[stop_gap]；原图 a1 及展示票）
publish_stopped_turn(loop, 'elapsed_time')
  → _publish_fallback(retain_from=A, retained_text_only=lambda p: p.get('stop_gap') is True)
  → 正式答复：c1、c2、a1（原展示票）、t2；不含 t1
  → completed_run.execution_stopped = True
  → turn_end.execution_notice = **执行停止：** 本轮执行时间额度已用完。已保留本轮可核的结果，未完成项见答复。
```

审核之前停止（工具预算耗尽）：产品来自当前准入，正文只有宿主缺口块与图表状态，`execution_notice` 同上。

## 6 测试设计

### 6.1 支撑

新增 `tests/support/turn_script.py`，作为验收规程 §13.1 允许的“最小封存输入适配”，复用现有 `read_sse_events`、`upload_csv`、`model_product_slots`、`expand_answer_references`，不另建回放框架：

- **脚本步骤**：`Tool(name, arguments)`（`TICKET` 占位在运行时换成真实上传票据）、`Draft(markdown 或 作者视图的函数)`、`Review(判定函数)`、`Fail(异常)`。
- **止损点**（集中在一处，测试不再各写各的）：首次请求前、某工具之后、终稿到达时、审核回包时；另可直接抛出模型请求异常。时间上限通过设置 `turn_state.budget.max_elapsed_seconds`，工具预算通过设置 `max_tool_calls`。
- **观测量**：事件序列、`turn_end`、冷读会话、`read_accepted_reply` 的正式答复、每次工具派发及其是否发生在止损之后、主调用与审核调用次数（精确值）。
- **原件回放**：`recorded('samples/project-S1b.json', upto=…)` 读取清单并校验 SHA-256；票据与 `read_file` 路径按用例重绑并留痕。只在本地工作区存在的省钱卡原件缺失时以带原因的 `skip` 标出。

### 6.2 模块与矩阵

删除 `tests/test_q17_stage_a_stop_loss.py`，按职责拆成：

| 模块 | 行为（每条一个小测试） |
| --- | --- |
| `test_stage_a_tool_failures.py` | 绑定错误可纠正且本轮继续（S1b 原前缀）；写文件失败后照常成文、审核、提交；副作用不明时批内后续调用不派发；局部越权不放开读权；错误码分类表 |
| `test_stage_a_review_correction.py` | 显式句柄替换错绑（S2 原拟合回执）；裸数字、未知句柄、错槽被拒而其余段保留；同值不同角色不自动绑定；正负残差是不同句柄；同值异源不绑定；整次审核失效保原件不发布未审正文 |
| `test_stage_a_public_gaps.py` | 坏引用段带完整语境送审（省钱卡 `content:11`）；被扣句子的原句、标点变体、同义改述都不回流；审核理由不公开；未选产品不挪到无关标题；重复说明只渲染一次 |
| `test_stage_a_stop_delivery.py` | §3 五行各一例；作者只选部分产品；已接受的图随答复交付；撤权只留仍有权部分；重复与迟到终结不二次提交；图表四种状态与撤回；模型请求失败后结果保留且原因可见；四个截止点上止损后派发为零（精确计数） |
| `test_stage_a_status_readback.py` | 已答、部分、提交失败、取消的状态与保存正文一致；提交后通知丢失可刷新读回同一答复与图；停止原因在刷新后仍可见 |
| `test_stage_a_recorded_originals.py` | S1b、S2、Flash 前缀与省钱卡原会话的数据驱动回放，期望写成“应出现／不得出现”表 |

约束：每个测试只断言用户可见结果、派发计数和保存答复的结构化字段；不断言宿主模板句与表格列位（措辞另留一个快照测试）；假审核员按真实 S2 记录的形态返回（带 `reason` 与 `segment_sources_only`）；每个正例配一个只改一个输入的邻例。

### 6.3 旧节点去向

| 旧节点 | 去向 |
| --- | --- |
| 主传输重试、审核首次派发逾期（4） | `stop_delivery` 截止点一例的两个参数 |
| 被扣短句不回流（3） | `public_gaps` 一例的三个参数 |
| 图表意图的 9 种问法、6 种无效意图、不复用旧意图、确认改版本（18） | `stop_delivery` 图表状态与意图校验；9 种问法压成中英各一正一反，其余不再单列 |
| 制图失败、已生成未交付、尝试后撤回（3） | `stop_delivery` 图表状态 |
| S1b、S2 全稿、S2 修正（10） | `recorded_originals` 与 `review_correction` |
| 省钱卡三例 | `recorded_originals`、`public_gaps` |
| 图与读回六例 | `status_readback`、`tool_failures` |
| Flash 原前缀两例、受控止损八例、撤权四例、已审缺项组成四例（18） | `stop_delivery`、`recorded_originals` |

## 7 同包退出

- `runtime.py`：`stop_gaps_only` 及其围栏、`stopped_review`、`_reviewed_text_sources`、按工具名的止损分支、`except … pass`。
- `service.py`：两处强制 `semantic_reviewed=True`。
- `chat.py`：`time_limit_stop` 特例。
- `tests/test_q17_stage_a_stop_loss.py` 整个文件。
- 计划与队列里指向旧测试文件名和“阶段 A 本地出口通过”的表述按实际证据改写。

保留并说明理由：`stop_gap`、`stop_chart`（用户已确认；前者是 PRD D12 下已审缺项进入止损答复的唯一通道，后者是“明确要图却未取得图则具名”在无模型正文时的唯一来源）；`bind_request_guard` 等截止守卫；并行批次停止配对。

## 8 验证路线与提交次序

1. 文档：本设计、计划与队列更正、执行归档的接管记录，一次提交。
2. 支撑与保留部分的行为测试（`tool_failures`、`review_correction`、`public_gaps`、`recorded_originals`），在改生产代码前先对基线跑一遍，记录哪些通过——这是 A-1 至 A-9“保留”的证据。
3. 第 1、2、4 步（止损组成与真实原因）与 `stop_delivery`，一次提交。
4. 第 3、5 步（缺口说明与公开停止原因）与 `status_readback`，一次提交；用实际浏览器在同一会话刷新核对停止原因与答复。
5. 删除旧测试文件，更新计划 §7.5／§7.6.2 与验收规程链接，`check_work_queue.py` 通过。
6. 定点均用 `run_regression.py quick <具名路径> --run-dir tmp/r/<新目录>`；相邻入口复跑 `test_publication_runtime_*`、`test_execution_control`。整库不作为本包出口；真实模型自然验收依后续出口。

## 9 需要用户确认的裁决

1. **已审答复的止损范围**：按 PRD D12 原文只交付已审产品与具名缺项（本文方案，不改 PRD）；或修订 D12，审核完成后直接提交整份已审答复（可删除 `stop_gap` 协议，但属 PRD 变更）。
2. **公开停止原因**：是否在已交付可核结果的停止轮次显示停止原因（第 5 步）。不显示则维持现状。
3. **图表要求的来源**：保留 `stop_chart` 并在实施中用一次真实模型调用取证；或改为纯机械判定（只有实际尝试过制图才具名，未尝试则不提图）。
