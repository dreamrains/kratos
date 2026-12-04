# Q17-DELIVERY 交付执行规格

2026-12-04，已确认的交付实施规格。依据[交付设计 §8.1—8.5](2026-12-03-analysis-delivery-stage-design.md#q17-delivery-execution)、[阶段 A 执行设计](2026-12-04-stage-A-stop-loss-execution-design.md)、[唯一计划 §7.6.2](../plans/2026-11-04-requirements-convergence-plan.md#762-当前队列2026-12-04交付范围合并)和[原 VP／IC／CP 追溯](../validation/2026-12-03-vp-ic-cp-delivery-trace.md)。[成文前缺图处理](2026-12-04-q17-prewrite-chart-decision.md)单列原需求、既有证据和具名验收。

## 1. 当前链和实施顺序

文档检查点为 `42142e59`。Q17-A、Q17-SELECT 的保留范围由本项承接。封存证据各按原候选和入口解读。当前正常链是 `AgentLoop._invoke_tool_prepared` → 实际派发／执行原件 → `_record_turn_tool_result` → 事实、产品及一次审核 → `runtime.commit` → `session.history.commit_accepted_answer` → 实时消息及正式读面。备用链是工具局部失败后继续执行、审核前必要说明回退、D12 终结及提交前复查。这些链必须实际走通。

1. 先迁移筛选结果声明和渲染去重，并保单一回执原件。用 Flash 检查第一次相关回包就见完整结果组及适用方法。
2. 让原审核组成和覆盖判定穿过普通提交、D12 及提交复查。用正常 HTTP 和冷读重放原连续收窄、未选产物失效及完成度反例。
3. 在同包迁移执行身份与文件呈现。用正常、直接、失败回退入口反证旧属主能否影响新请求。跑 §6 的原问和受影响读面。
4. 现有 `commit_accepted_answer` 的接口下完成本地验收。Q17-PERSIST 经自身规格确认后接交付结果，迁移运行归属、事务及冷读；在最终接口同一候选联合验收。确有现有存储缺陷阻断交付时，交付包记录复现，持久化属主交出该项最终接口后直接消费。Q17-D6 的默认收集与 Q37 的最终冻结验收各沿现行队列执行。

## 2. §8.1 生产者结果身份与呈现

### 2.1 筛选后确已保存表的行数

- **现状与属主。** `tools/data_transform.py:transform_data` 在 `workspace.derive` 成功后以 `len(result)` 返回 `rows`，已有 `transform_deliveries` 声明操作和部分表结果。现行 `publication/runtime.py:_unreviewed_stop_products` 以工具名、操作和 `['rows']` 特判准入。将筛选行数声明移到 `transform_deliveries`，实值仍经 `transform_data` 成功保存后产生，沿 `_record_turn_tool_result` 接到真实回执。准入用现有原生产品适配和 `deliveries.matches` 核实声明、结果路径、父子来源／版本及实际筛选口径。绑定空表的真实 `0`；失败时没有行数产品。模型省略可选 `deliveries` 时由生产者声明生效。
- **样例。** Flash 的筛选动作将原队列表的指定区间保存成派生表。以实际工具参数、父表版本、派生表版本、执行回执 ID、`result_path=['rows']` 和整数 `32` 标识此次交付；`32` 是筛选后观察行数。权重 `730657` 来自实际求和的独立回执，从该回执发布。另一日期区间、同名换版、等值异源、程序打印 `32` 仍各有自己的证据和处置。
- **消费者及退出。** 正常作者从现行产品槽选品，进度、证据、已审止损和审核前止损从同一准入结果消费；已保存答复沿原引用读回。删除 `_unreviewed_stop_products` 的 `filtered_count` 分支。不把行数由显示字符串、操作摘要或源表样本量反推回准入。
- **验收。** 以 `test_flash_prefix_stops_with_host_verified_results_only` 的原前缀重验普通与止损提交，并加零行真实保存、保存失败、同名换版、同值异源及附带程序自述的对照。独立统计代码校验原值。只在截止前有已核派生和回执时交付 `32`，并核实际下一 SDK 请求给到行数及日期范围。

### 2.2 拟合表、叶点和有效观测数

- **现状与属主。** 拟合生产者继续给原点集、方法和诊断。`publication/renderer.py:Renderer` 已按范围、呈现配置和候选原件处理曲线展示。普通终稿、回退组稿和 `products.tool_display_projection` 共用渲染层。为 `_unreviewed_stop_products` 从表中剔除叶点或 `effective_n` 的逻辑迁出入口，把等价关系交由 Renderer 按实际渲染消费。结算使用 Renderer 发回的实际产品与等价呈现关系；产品仍可在证据中追溯。
- **样例。** 同一拟合回执、同一日期窗及模型实际参数下，`['points', 0]` 的值若已由 `['points']` 的对应行按同一尺度呈现，只展示一次。`['effective_n']` 只有在同一表的方法区实际给出相同有效样本口径及值时才等价。显式选择独立结果、不同回执或权重、不同拟合范围／尺度，以及尚未展示的必要方法继续呈现。
- **消费者及退出。** 将现行选品顺序、选品的显式性及现有四类呈现配置传给同一 Renderer。去重不删档案诊断、不移除选中的独立业务结果，保原单位、分母、限制和必要方法。删除 `_unreviewed_stop_products` 对 `curve_point`、`curve_fitting/effective_n` 和 `Renderer._curve_cell_covered` 的调用。提交复查只依据最终可见组成及渲染证明的等价关系，不按内部产品 ID 的数量判降级。
- **验收。** `test_flash_native_fit_stop_keeps_declared_results_and_reviewed_named_gap` 核正常及止损只见一份实际适用方法。S2 核相同回执叶点去重、普通正文仍需披露的方法及格式。反例用同值异源、不同权重或范围、显式独立选品和仅有摘要但未呈现 `effective_n` 的表，核文面与证据均保正确独立身份。

## 3. §8.2 由一次审核结算最终交付

### 3.1 审核基准和接口

`service.py:PublicationService` 的 `request_coverage` 已在 `live_review.py:settle_reviewed_units` 核对审核单位与预期保留组成，但当前返回只稳定保存整问裁决，后续收窄又从 _accepted_answer 的最近一次重组继续。由 `PublicationService` 在原一次审核的正式组稿边界保留原基准，`runtime.publish`／`runtime.commit`／`publish_stopped_turn` 消费同一份本轮基准。基准绑定会话、请求、有效修订、原审核快照和裁决，引用已接受段及实际产品的原身份与顺序。冻结后保存或重读时沿现有答复引用，持久层只写已结算结果和运行状态。

用现有 `request_coverage` 审核单位及产品、正文区间和可核缺项，保原裁决可证的范围。先确认现有审核上下文与固定组成能否指明原问必需的解释，再核最终组成是否交付了对应内容。确定该解释只存在于扣留段时，公开说明解释未交付。单个审核接受只能证原组成时，最终组成须完整保留或由 Renderer 核等价后才能沿用已答全；信息不足则覆盖保未知。沿原审核合同验证，缺少语义依据的具体反例留在本包审议。审核理由和被扣正文留在内部。

| 输入样例 | 原审核基准 | 最终结算 |
| --- | --- | --- |
| 「求订单合计」 | `request:r1` 对当前修订，覆盖由真实合计 `claim:c30` 满足；未选图 `chart:x` 不在裁决依赖 | 图 `x` 失效仍保存合计，状态已答。D12 可另记停止原因。 |
| 「求订单合计并解释下降原因」 | 同一合计；原问的解释只由已审正文位置 `text:p2` 交付，范围由同次裁决确认 | D12 保合计并扣留普通分析正文，正式答复说明「订单下降原因未交付」。公开说明用已核缺项类别和当前允许公开的对象标签。 |
| 「画 A、B 两图，另算合计」 | 已审图按两份产物 ID 绑定，另有独立合计 | 第一次收窄收回 A 的来源，第二次 B 文件失效。最终保合计；同时说明两项实际缺失。A 只用授权范围允许的通用标签，B 以仍可公开的标题定位。 |

产品等价仅从现有准入、Renderer 可见位置和同一底层事实得出。一次审核过的具名缺项按原段和依赖重核；实际补交后撤下已解决缺项。文本位置用审核原位置相对顺序和已核依赖，相同图按产物 ID 去重，同名不同图分别结算。当前权限限制公开标签、标题和正文范围。开放正文的语义判断归原审核，提交复查只做机械核对。

### 3.2 三种止损路径与正常提交复查

| 路径 | 当前入口和目标行为 | 具名对照与终态 |
| --- | --- | --- |
| **已有正式提交** | `publish_stopped_turn`／终结重入先按本轮正式答复引用查同一答复。当前读权沿 `read_answer`、`public_answer_access` 和已授权产物读面重核。保提交时的业务程度与运行观察，后续撤权只收回相应读面。 | `test_lost_terminal_notification_still_reads_back_the_same_answer_and_chart` 加重复终结和已提交后撤权。原答复和仍授权图的字节、答复及回复 ID 一致，重复保存次数为零。 |
| **已审且未提交** | 从原审核基准保实际已审产品、有效具名缺项、各自顺序；普通开放正文留内部。用最终可交付组成重新消费原覆盖判定。没有适格结果时保持准确终态；保存失败按实际失败。 | `test_the_same_receipts_deliver_what_the_stop_finds` 下面分别验证仅需合计而已答全、合计与解释而解释未交付、已审纯文字整体扣留，以及已审图失效和独立图保留。保存失败无可见成功答复。 |
| **仅有回执** | `publish_stopped_turn` 通过现有必要说明回退消费本轮、同来源版、权限仍有效且口径和实际产物可核的独立产品。对于开放交付覆盖未核的范围，保未知；可证明的缺项按 §5 或实际结果出具。 | `test_flash_prefix_stops_with_host_verified_results_only` 加无资格结果、撤权和未知在途反例。有一份合格正式答复时冷读同一身份；只有运行状态时无正式成功答复。 |
| **普通提交或止损提交复查** | `_commit` 每次重核精确原问、有效修订、确认、取消、快照、访问与产物，收窄只允许原组成之子集和已核等价。用原基准对照最终组成；提交前再失效时先前缺项仍由原基准算出。保持当前 `commit_accepted_answer` 调用和错误归属。 | 承接正常 HTTP 原反例 `zr2/r4`、`zr2/r6` 与一次丢图 `zr2/r3`。依次验先撤权再掉图、无关未选图失效、必要已选图失效、两个同名图只掉一个、外观回退但内容等价、后来补足原缺项。两次收窄中加入无关产物变化对照。 |

当前 `runtime._retain_unchanged_deliveries`、`_publish_fallback` 和 `service._compose` 分担终局判定。合并为同一组稿结算，删除从上次回退答案倒推整个已审集合的路径、重复计算已审掉图的调用支路，以及 `interrupted_root` 对全部停止场景的完成度降级。审核后掉图比较以原审核中的实际产物 ID 为基准，审核前的来源由 §5 的产品裁决决定。运行截止、Provider 失败、工具失败和明确取消保原事件与终态。取消不新发回退；重复终结零副作用。对三种止损路径分别采截止前后的主调用、审核、工具进入、实际计算和正式写入数，截止后前三类执行及计算增量为零；正式提交至多一次。

## 4. §8.5 执行、SDK 供料、公开呈现

### 4.1 执行属主与 Registry

- **生产与接口。** 当前 `AgentLoop._invoke_tool_prepared` 同时用于普通和直接生产者执行，从 `publication.turns.bind_turn_owner/admit_native_call` 进准入，`operation_effects.capture_execution_binding/seal_execution_binding` 保存实物。Registry 的 `_require_current_call` 读取 `publication.turns.current_turn_owner` 与 `publication.facts.load_execution_binding`。将执行作用域绑定和派发准入交给 `agent` 的执行属主，原件读取／核验移到 `operation_effects` 与现有原件写者同处。`RequestFrame` 继续提供其当前源帧及版本证明；发布消费生产者封存值。Registry 正常调用、`tool_search`、直接生产者和回退路径均从执行属主取得所需作用域。同步逐一迁移 `data_io`、`analysis_flow`、`file_ops`、`sandbox`、`visualization`、`workspace`、`uploads`、`hypotheses`、确认和发布读者对这两个旧入口的引用，删除旧定义与转接。
- **身份样例。** 会话 `s1`、原问 `r1`、本轮帧及派发 ID、真实 `transform_data` 有效参数、父版、允许读取来源和允许写入目标、原件 `{path, sha256}`。恢复真实待答卡后，准入沿实际有效回复和重取的当前版本完成；该卡只授权原对象范围。执行成功后增加实际效果与回执；发布不得据候选给执行放权。确认前、跨源错版、错帧、同名伪造派发、原件内容变化或取消时无实际副作用。
- **验收。** 在正常 Loop 与 HTTP 实测 `load_data`／筛选写入／制图／文件调用；同一真实生产者经 Loop 直接执行入口，对照 `Registry.execute` 缺执行作用域、串请求、非本轮票据及同轮错误摘要。局部制图失败可继续独立算项，停止回退只读回执。`tool_search` 的直接目录读取与受准入调用各核现行承诺。以旧符号引用检查辅助实际派发证据；发布模块的旧入口不可供任何执行路径调用。

### 4.2 普通工具轮供料与交付阶段

- **生产与接口。** 真实回执和 `ToolResult` 的现有摘要／可取明细负责供料。`AgentLoop` 的系统提示构造及 `runtime.publication_prompt`／`model_publication_context` 本轮在普通工具帧只保原问、有效历史、工具及所需产品信息，停止构造和发送完整发布目录；终稿与一次审核沿各自当前的实需视图供料。按实际 `LLMClient` 发给 SDK 的 `messages`、工具、引用、物理请求计数与序列化长度核查。短结果首条充分供料，长结果从现有工具明细可精确取尾部，原件和位置保持可追溯。
- **验收。** Flash 第一条相关工具结果及紧随的实际 SDK 帧必须含 32 队列、730,657 日新增权重、五项加权原值和同一个含首尾日期窗及权重口径。反例分别去掉 D30、偷换分母或换日期、截断长明细尾部、工具回包有值但实际下一条 SDK 请求缺值、继续全量构造目录后只从视图删除字段。CP-AC08 独有见证按原 `weighted_delta=0.00277` 核实际作者取回。记录首次有用、正式可见时间、调用与输入体积，沿原响应约定计时。

### 4.3 文件、图和公开过程

- **生产与接口。** `tools/file_ops.file_delivery_bytes` 的请求归属、路径、原值和字节核验仍承重。将 `file_delivery_links` 使用的已核数据变为语言无关的产物引用，包含会话、回执或正式答复引用、受控文件引用和授权标签。例如进度项绑定 `s1/receipt:f1` 的受控文件引用；正式图绑定 `s1/reply:r1` 中的 `artifact:g1` 与原字节摘要。正文与公开事件保持原顺序和实际能力。
- **正常与失败消费者。** `products.tool_display_projection` 及 Loop 只产生可公开文字和受控引用。`web.blueprints.chat` 将同轮进度转为 SSE；`web.reply_presentation.accepted_reply_presentation`、`web.blueprints.sessions` 和 `web.blueprints.artifacts` 用当前正式答复或已获准回执构造 Web 路径、定位、下载与读权复核。CLI／SDK 沿同一答复和产品身份消费文本与引用。保已归档正文中的有效链接原字节。局部失败只显示实际失败及仍可读产品；撤权、跨会话、错回执、失效和缺少文件均不产生当前可用承诺。
- **退出。** 删除生产工具层的 `file_delivery_links` URL／Markdown 拼装和发布进度中的调用。新事件与正文只消费受控引用，Web 内迁移所需的实际展示桥，清掉用字符串重写弥补旧路径的受影响接线。已有历史答复的链接按原件读取。
- **验收。** 迁移 `test_file_delivery_normal_app_plan_save_refresh_export`、`test_file_delivery_commit_rechecks_actual_source_after_render` 及阶段 A 图失败、75/33 两源撤权和通知丢失见证。实际浏览器打开图和文件，核响应字节与对应正式答复；用坏回执、换源和未发表文件验证拒绝。发送阶段见真实可读进度，必要卡可操作；保存之后过程默认折叠，可展开，同一页面有原正文与引用。对无效候选、审核诊断、原始工具控制字段、未交付图、空标题和内部 ID 逐个负向检查，实时、刷新、复制、证据和下载保持各自展示规则。

## 5. §8.4 成文前图表

明确要图沿普通原问直做；原问和有效修订由 `request_context` 供正常主模型，实际制图回执、一次审核和正式答复提供各自状态。局部失败且可继续时，主模型按原问处理或明确说明未交付。早停只消费截止前已有的同请求、同对象、同源版证据。确有证据则具体说明，无法核定则公开实际停止和已核结果，并保覆盖未知。已审图缺失按原审核里的实际图身份结算。最后有效撤回或变更直接适用。

同包拟删除 `request_context` 中的 `stop_chart_input`、`consume_stop_chart_record`、`chart_requirement_at_stop` 和私有状态，新请求退出 `runtime` 的 `stop_chart` 提示、Loop 的私有行消费以及 `_stopped_chart` 对该标记的依赖。`_stopped_chart` 当前已核的制图失败／已生成未提交等状态并入共同结算，使用真实产物与回执；旧会话的内部记录按原始数据保留。现有阶段用例从用户文本与真实调用状态迁移，停止前无具名证据的例单列。无需用户选项、专用确认、关键词判断或止损后补调。[处理和验收](2026-12-04-q17-prewrite-chart-decision.md)

## 6. §8.3／§8.5 原问题与独立验收

| 原入口和实际证据 | 正例判据 | 反例与记录边界 |
| --- | --- | --- |
| **S1b，T1。** `test_s1b_bad_reference_reaches_the_review_with_its_context_and_is_corrected`；核 [S1b 留存](../../audit/evidence/q17-stage-a/README.md)的原问和工具失败。 | 局部制图故障后可独立交付；坏引用位置带原上下文进入一次审核，只能依真实当前句柄纠正和形成正式结果。可生成时查图文件与同一正式答复。 | 按原失败和受控成功后缀各记。拒绝错帧、错定义、借旧回执及把未生成的图标成已交付。原 SDK 响应流和成功修正自然后缀未采集。 |
| **S2，T3／T4。** `test_s2_archived_draft_publishes_with_the_recorded_corrections`；[原稿、裁决及拟合回执](../../audit/evidence/q17-stage-a/README.md#s2)。 | 保 28 条接受与三处扣段、未保留标题各自原归属。当前正例核同样本、权重、零值口径下的指数／对数／幂律三族、有限纠正后原数值及独立文字。显式混合曲线单例披露实际比较范围与预测限制。 | 同值异源、错尺度／错分母、删整段及将样本内拟合写成已验证预测。完整 SDK 审核包未采集。录制裁决与受控回包分记。 |
| **Flash，T10。** `test_flash_prefix_stops_with_host_verified_results_only`、`test_flash_native_fit_stop_keeps_declared_results_and_reviewed_named_gap`；[原问、SDK 流块及判据](../../audit/evidence/q17-stage-a/README.md)。 | 真实日期 2020-07-01 至 2020-08-01 含首尾，32 队列及 730,657 权重，按独立 oracle 核 D1、D7、D14、D21、D30；保三种实际拟合及适用说明。审核后用明确缺项和独立保留产品对照，审核前按已有事实交付。 | 主流块到第 8 次，第 9 次未派发，原运行无审核和正式答复。审核与后缀是受控输入。否决五项错位、阶段解释凭空补足、从审核理由回填等反例。 |
| **省钱卡，T7、VP-A01—08、CP-AC16／17／30—35、IC-Q04／05／10／13／14。** `test_savings_card_open_analysis.py` 与 `test_stage_a_public_gaps.py` 从原工作簿及原问发起。 | 独立复算 71 条、63 人、71 个不同支付时间戳与 26 个自然日，以及实际首尾时间。7／63 表达为观察期重复下单。正文有实质概况；必要口径就近展示，业务受众与分析师按同一事实变换深度；在原业务确有歧义时真实收入／分母卡影响读取或计算。 | 售价 2502 当实收、时间戳当自然日、重复下单当到期续费、重大问项遗漏仍报完成、标签替代实际算项、错口径回复或已有口径仍问、渲染吞掉适用方法。用审批后所选实际解释核收入适用性；缺列具名并保独立结果。原会话和原工作簿用清单摘要从源工作区只读取得。 |
| **P08 M04 原两问与 M01 原条件行动，VP-B04。** 现有正式 HTTP 驱动、原输入、`test_slice3_hypotheses.py` 的底层见证。 | M04 先有旧版真实检验，再换到新来源版本，至少两种可以区分的解释，逐一核依据、反证、适用方法和未决。M01 保原双条件共同触发、验证依据及停止条件。 | 以旧版关系冒充新版、两个候选实际同一解释、相关写成因果、删一个并列条件或停止条件。缺正式前序时该项登记依赖阻断。带编号的 IC-M01／M04 独立原问另保原追溯。 |

用现有 `tests/support/turn_script.py`、`tests/support/stage_a_replays.py` 和[验收规程 §13](../../testing/acceptance-control-routes.md#13-录制回包与独立评分)，沿原六个 `test_stage_a_*` 模块及受影响的正常测试入口跑定点。每次只将原引用重绑到实际运行产出的同类身份，存来源与映射，对照原问和独立业务事实。先用原运行脚本和候选区分历史红例；同一候选复用已有有效运行。回放只替换 SDK 传输，实际工具、审核消费、组稿、保存和读面保持生产链。浏览器用同会话防止另起数据或换答。

分别记录原件观测、固定 SDK、正常 Loop、HTTP 和实际浏览器的结果及未到达项。自然模型的主动选法、必要确认、图和竞争解释以同一原问的真实观察为准，真实 Provider 按现行冻结条件和授权。Q19 只核原 `.worktrees/qi` 账本和候选；不接管原批。Q17-PERSIST 后的联合出口同一候选核原问、刷新、图、数据下载、确认恢复和续问。Q37 保留最终整库、HTTP、实际浏览器和两次完整自然矩阵。
