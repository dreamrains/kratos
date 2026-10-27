# R1—R6接口、状态及交付重构审查稿

当前裁决（2026-10-21）：用户已批准R1—R6、兼容及有条件测试迁移/删除，要求持续本地实施，先完成M05最小纵向闭环。原模型策略保持；调用数/秒数仅观测，12次仅拟议诊断上限。原审查内容作为前置提案及证据保留，实施/验证状态只归唯一计划§10；不授权Provider、远端MCP、提交或推送。

状态：2026-10-21，**提案待讨论，仅文档与静态审查，不是实施批准**。依据[核心流程复审](2026-10-21-core-flow-and-interface-review.md)及用户本次要求，细化接口、状态、删除责任、离线验证和单场景真实验证。实施顺序与阶段状态只由[唯一计划](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md)管理；本文不是并行计划。配套[测试/脚本审查](2026-10-21-offline-test-and-script-review.md)及[参考实现/技术债审查](2026-10-21-agent-reference-and-core-debt-review.md)。后者已读用户指定Pi和教程的固定提交，仅收紧本提案，不引入另一执行计划。[新会话交接](2026-10-21-s5-refactor-handoff.md)提供导航；何时停止扩项/恢复诊断及正式S5，只见唯一计划§10，本稿不新增准入门。

## 1. 建议裁决与不可突破的边界

建议采用：**一套通用运行循环和工具调用内核；一个主Agent语义入口；宿主管机械身份与执行权限；生产者直接返回业务产品；工作台提前显示已核计算产品，正式正文仍一次提交。** 原九类意图、77注册能力、原算法、范围/来源/版本、有效确认、原一次开放片段审核和不可变AcceptedAnswer保留。修改公开合同/语义职责并不自动证明质量提升。

需要用户裁决的重点：

| 事项 | 推荐边界 | 备选及代价 |
| --- | --- | --- |
| 通用内核 | 同步/流式/确认恢复共用一个runner；顺序/并行共用工具准入、执行、原件和typed结果内核，替换旧分支 | 只拆文件或在旧路径外再包hooks仍保留重复控制，不建议；不引入新agent框架 |
| 主语义入口 | 取消独立分类/方法LLM作为运行前置；主循环首个提议承担目标、变更、偏好、来源绑定和必要计划，宿主只验证/登记 | 保留分类、仅减字段也能修部分机械问题，但仍保留串行调用及多次业务解释；不建议称完整系统修复 |
| 提前交付 | 现有工作台增加“已核计算结果，答复尚未完成”，只投影已持久化/核验的产品；正文一次提交 | 直接提前发布阶段性AcceptedAnswer需要新答案版本、引用、导出和一次审核预算语义，首期不建议；本提案不实施它 |
| 运行兼容 | 新可执行会话使用新协议（暂名v3）；旧会话/答案保留只读核验与显示；不迁移旧原件、不保留两条可执行链 | 静默兼容v2提议会保留原SHA/选择器/旧控制责任，增加歧义，拒绝采用 |
| 性能实验 | 先固定原模型策略验证结构和调用数，再另冻角色effort对照；业务判据不变 | 同时改变架构与effort能更快试体验，但无法分辨原因；不能据此认定架构收益 |
| 产品核验复用 | 已核typed产品随原回执保存，读取时重核原件/源/权限和合同版本；不在GET里重新拟合或执行Python | 这是需明确批准的证明复用边界；未证明与原验证等价的产物不提前展示，不能以性能为由跳过必须核验 |
| 测试整理 | 按独有断言/接口责任合并重复，重写虚假正常链；删除仅发生在替代覆盖闭合后 | 不能按文件名/旧日期/行数或总耗时批量删除。105已关闭退役结论不重开，旧性能A/B/C不因本稿自动采用 |

没有授权新Provider、MCP、提交、推送、测试删除或源码修改。所有字段/名字是拟议接口，不是当前已存在的API。

## 2. 接口总图与所有者

```mermaid
flowchart TD
  A[原消息、上传票据、有效历史] --> B[AgentLoop捕获本地RequestFrame]
  B --> C[主LLM提出TurnProposal]
  C --> D[唯一提议登记器：校验并原子登记]
  D --> Q[真实口径未决：原Confirmation服务]
  Q --> B
  D --> E[同一BusinessSpec与必要计划]
  E --> F[原派发门、工具、回执]
  F --> G[生产者产品核验与唯一归属投影]
  G --> W[工作台：已核计算产品]
  G --> B
  C --> H[结构终稿及原一次开放审核]
  H --> I[AcceptedAnswer一次提交：正文、刷新、导出]
```

图中的状态只是原运行/需求/产物的职责投影，不增持久状态机、事实库或完成账本。知识/方案可在主调用第一轮直接提交终稿，无须先付费调用一个分类器或强制调用计划工具。

| 拟议对象/函数 | 输入、输出 | 所有者与约束 |
| --- | --- | --- |
| run_turn(context, model_driver) | 同一请求/原状态＋同步或流式模型驱动→唯一内部事件序列及终态 | AgentLoop通用内核；同步/HTTP/SSE/确认恢复只适配，同步和流式不再各自编排 |
| invoke_tool(prepared_call, context) | 最终参数＋当前权限/版本/预算→原ToolResult、原回执和typed outcome | 原工具派发内核唯一处理准入、执行及结果；调度器只串行/有限并行，不另记一次工具成功或回执 |
| RequestFrame（本地不可变对象） | 当前request/session、历史与需求revision、源/确认身份、实际提供的产品引用及宿主快照→与一次实际主请求绑定的上下文 | AgentLoop创建；LLMClient只透传不透明本地关联，绝不放进Provider参数让模型回填；一请求一frame，不能用全局“最新frame” |
| TurnProposal | 原文定位、九类意图、目标add/reuse/replace/withdraw、变更轴、表达偏好、上传票据绑定、明确指标/成本口径提议 | 主Agent提出语义；宿主验证原文/引用/权限。intent标签只作呈现/预算建议，不能自身授权计算 |
| accept_turn_proposal(frame, proposal, optional_plan) | 验原frame仍适用→暂存全部相互依赖变更→原需求/计划/任务事务→宿主稳定引用或typed问题 | **一个宿主实现**，沿requirements/analysis_plan_contracts所有者重构；不是新的模型或planner |
| BusinessSpec | 来源引用、度量/统计量、粒度、窗口、单位/分母、方法及必要参数→唯一规范业务定义 | 语义来自原提议/有效确认；日期和单位只按显式合同规范化，不能猜范围/币种或把count改成rows |
| ExecutionBinding | BusinessSpec引用、当前plan/step、实际source/version、原权限、完整工具参数→派发前绑定 | 原execution_scope/工具适配所有者生成并核验，模型不再复制该对象 |
| ProductEnvelope（派生视图） | 原回执/实际结果＋执行前绑定→typed值/表/图/效果、完整范围/方法限制、可追溯引用 | 原生产者/native唯一适配；完整匹配才投影。不是模型声明的事实，不另存第二份权威数值 |
| answer_bindings新草案 | 该请求提供的目标/产品引用、开放文字及明确用途→局部接受/缺口 | 不含模型生成的snapshot_digest；宿主仍存真实摘要。草案只可引用frame允许的当前产品 |
| current_results工作台视图 | 已持久化原回执＋当前需求/来源权限→ready/partial/stale/unavailable产品组 | 与终稿共享产品核验器；不进入accepted_answers，不授予整任务完成，不从模型散文抽取内容 |

## 3. R1：统一主Agent语义入口

### 3.1 首轮协议与调用方式

不新增一次“总规划”模型调用。沿现有主LLMClient的两种自然出口共用TurnProposal校验器：

1. **数据/操作/需要探索或确认**：原`record_analysis_plan`入口重构，接受`{turn_proposal?, plan?}`；首次必须有turn_proposal。scope-only提议可先登记目标/来源并进行原有限探索；`plan`缺失绝不开放正式计算。后续同目标追加计划只引用已登记目标，不再提交一份意图。保留公开工具名，退役旧plan_json内重复业务选择器和模型revision回填。
2. **直接知识/方案、可复用已核结果的表达续问**：新终稿草案可携带尚未登记的首个turn_proposal，与正文草案一起由同一宿主实现处理。无新数据执行；不是让咨询先调用一次计划工具再回答。
3. 首次登记与正式数据工具不能混在同一工具批次依赖返回的临时ID；整个不合法混合批次在副作用前拒绝。后续已绑定的独立读取可沿原派发规则执行，写能力仍按原规则串行。
4. 允许一次格式/结构恢复的范围仍使用既有额度，不引入新恢复预算、Provider retry或隐藏分类fallback。原请求已登记的提议以当前request关联核幂等；不能重复撤回/生成目标。

拟议TurnProposal关键字段：

| 字段 | 语义与校验 |
| --- | --- |
| intent_type | 保留九类；不得靠knowledge标签绕过数据事实/执行门 |
| changes[].local_ref | 本提议内引用新目标用的短标签；宿主生成持久ID，短标签不能跨请求授权 |
| changes[].source_text / occurrence | 原消息精确片段，宿主唯一定位；同文多处时必须明确位置，不做模糊匹配 |
| changes[].op / target_ref | add/reuse/replace/withdraw；reuse只接受既有同类目标引用，不能携带改范围字段 |
| changes[].change_axis | replace时显式goal/source/presentation，必须与目标类型及字段相容；表达替换不产生source_binding.pending |
| changes[].business_spec | 仅真实业务要求；复用不重填；未确定的业务含义列ambiguities，不伪造默认 |
| upload_bindings | 仅本轮已提供票据和逐字业务别名；绑定沿原uploads权限/字节核验，不能任意路径扩源 |
| measurement_mappings | 明确的原指标→真实列/成本组成提议；原一次有效确认才解决真歧义 |

对于“报告”“只重述”“有文件但只咨询”，宿主不再用旧关键词规则抢先改变目标。主Agent明确提出混合任务时，咨询和数据目标分别登记，计算只对正式接受的数据目标执行。

### 3.2 原子性及恢复

- 原文/目标/reuse/变更依赖先在暂存副本验证，再提交；来源加载沿原上传事务单独有成功回执。加载未成功时目标可保留明确pending，但不能提交半个可执行计划或用旧表替新源。
- 已有授权范围内探索不能被追认为正式完成。探索后补充明确方法/参数，仍须正式计划接受后重新产生正式回执。
- 真业务歧义才进入原Confirmation：open→resolved/expired/cancelled；只有仍适用的resolved决定可用。恢复重新创建下一主请求frame，不恢复旧在途响应；技术JSON错误不问用户。
- 语义完整性仍有模型局限。原一次终稿审核继续看完整用户请求、全部原目标和条件；模型漏提目标不能因结构合法而声称完成。离线独立业务判据和真实样本仍必须保留，不新增前置模型审核。

### 3.3 删除/保留责任及本窗关联

拟删除默认运行调用：`loop._prepare_analysis_turn→plan_turn_intent(enrich...)`的独立分类、`llm_intent`分类Provider及词法fallback作为执行控制、`prepare_turn→select_playbooks→llm_playbook`独立方法Provider、旧analysis_spec/文字数据特征对目标/stage的重新裁决。方法知识、九类标签/数据类型、原需求校验、方法前提和工具发现保留；不按整个文件一刀删除。

对应M03/M05 reuse失败、多次语义表达及分类串行成本。必须有“主客户端解析→提议→登记→执行→终稿”的真实连接离线链；不能只给登记器喂完美字典。

### 3.4 共用运行内核，替换旧控制路径（与R4/R6共同承担）

依据[参考审查](2026-10-21-agent-reference-and-core-debt-review.md)，本提案不能只增加语义协议。当前`_stream_analysis_loop`与`_loop_impl`各自编排，`_process_tool_calls`、`_execute_tools_sequential/_execute_single_tool`、`_execute_tools_parallel`重复守卫/结果责任，必须在同一获批迁移中注销旧控制路径。

拟采用一个`run_turn`内部事件迭代器：capture/admit→model_wait→响应完整且绑定有效→提议登记/工具批次，或终稿提交→持久成功→唯一终态；工具成功后进入下一主请求，业务确认则从原服务suspend并结束当前运行，resolved后用同核建立新请求。同步模型驱动和流式模型驱动都交付同一完整响应边界；途中片段只作受控进度，不提前转成AcceptedAnswer。无需把项目整体改成asyncio，也不复制Pi或教程框架。

一个`invoke_tool`承担：参数解析/显式规范化→schema与业务/权限/版本最终校验→原预算确定性准入→捕获每调用Context与execution binding→原registry执行→核原结果/落盘/业务产品→同call的typed outcome、消息及进度。参数冻结后不得被before hook改写；事实产品不能被after hook润色。串行和有限并行只负责排程；确认/有写效果的操作沿原串行权限，原同批依赖限制保留。预算/成功归属使用原调用身份，不让并行worker依赖共享“最后一次调用”变量，不能在多条路径重复计数。

仅保留四个固定内部策略边界：请求视图准备、工具准入、原结果持久/产品投影、终稿提交。由现有唯一服务实现，不做任意可改参数/结果的插件平台。生产者算法、确认服务、来源权限、原预算/Provider账本、压缩存储及publication继续各自负责，不塞进通用while循环。

收敛对象规模：RequestFrame仅本地关联；BusinessSpec规范进原需求/计划；ExecutionBinding沿原派发回执；ProductEnvelope沿原ToolResult/回执；ToolIssue沿原错误结构。这些是责任/类型视图，**不新建多套持久模型、状态机或账本**。本轮62个AgentLoop self赋值属性名包括服务和缓存，不是62状态；新TurnContext也不能原样打包全部旧标志而不删除重复投影。

取消/全局故障必须先核模型流、worker和账本闭合，再发对应终态；业务未完成与控制run结束分开。旧会话只读，新可执行会话在同核原子接管；禁止为兼容保留双可执行runtime。实际外部API兼容和协议切换仍待裁决。

删除证明：原双循环不能作为fallback再被调用；原三路工具后处理不再分别写预算/错误/回执；同步/流式/确认恢复以同事件轨迹核等价。并行ctx后绑定为新增静态风险，实施时用延迟启动屏障测每call的Context，不能将未发生证明的风险写作window05根因。相关计划/产品/发布原失败仍须分别通过，单核不单独证明内容质量。

## 4. R2：业务定义与请求身份只绑定一次

BusinessSpec由显式字段表达，例如`dataset_ref=orders、metric=amount、statistic=sum、window=all_observations`；rows是另一度量，不能从n/count/nunique借用。两窗口是两个带明确起止/含端点规则的对象；单日规范化为同日起止，不补时区。ratio_of_sums保留原两端、单位和分母，不新增公式/单位代数。

方法描述符来自既有能力/生产者合同；复杂方法的公开参数由其唯一合同提供，不能模型凭内部输出路径选择业务类型。对未支持的组合明确未核/不支持，不过滤未知字段后假装匹配。现有77能力的独有合同必须逐族承接，不能只实现试点场景后删其他方法。

模型提议中的临时目标引用在登记事务中解析；宿主派生当前requirement_revision、plan/step、版本、摘要、权限。必要交付、实际执行、native产品共同引用同一个规范定义，而非各自产生可漂移的参数字典。序列化可以复制值，语义所有者不能复制。

**RequestFrame校验顺序**：捕获已保存原消息/历史、需求和当前源→形成实际请求及可引用产品视图→LLMClient本地绑定响应→返回时核该frame未过期/错会话/取消→仅接受该frame声明的原子提议→正式发布前核应有的结果revision、来源和权限→保存。提议导致的已登记revision变化属于同一明确事务，不是允许任意把旧响应重新绑到最新快照。工具轮以后建立新frame；未由该响应声明的并发变更一律不重基。

同步Response与StreamComplete均需保留本地关联；超时/取消/晚到响应不能利用最后一个frame。冷恢复只从持久原需求/来源创建新请求，已失败/未知在途不续跑。旧v2会话/原答案继续只读核验，不静默升级或覆盖。

删除：模型SHA/revision机械回填、以旧摘要格式恢复继续猜SHA、各层窗口字符串再解释、靠工具/statistic/result_path选择器表达业务义务。保留：所有宿主SHA、源字节、权限、stale/replay与提交再核。

对应M02/M06旧摘要、M03日期/输出类型漂移、M06非法business_parameters。离线应核错frame、晚到、换源、混合窗口、未知参数均拒绝，而合法同日表示产生同一范围。

## 5. R3：真实产品直接投影到原交付

正式工具仍由模型选择并经原派发门，生产者以原算法计算；结果归属来自执行前ExecutionBinding。ProductEnvelope派生自唯一原回执，含：kind、BusinessSpec引用、原值/完整表/图或效果、单位/粒度/窗口/分母、实际读取/排除、方法限制和原件引用；输入参数单列为parameters，不注册成业务测量。

匹配结果只有四种：

| 条件 | 处理 |
| --- | --- |
| 前置归属、来源版、全部业务参数及类型都核同且唯一 | 自动投影；无需正常路径record_answer_targets |
| 多个不同有效候选 | 同源已核目录明确选择；原选择工具保留此职责，不以最新/评分/数值相等自动选 |
| 无候选或类型/范围不同 | typed缺口；不改业务要求迁就结果，不追认探索回执 |
| 一个独立产品组部分失败 | 保留完整成功组及真实缺口，原需求整体仍partial/not_computed等；不丢分母 |

同一比较或拟合结果的完整组直接作为一个可呈现产品，正文能显示完整表，参数/残差仍可查；默认摘要不得迫使模型四页读取7556字符才知基本结果。大原件仍有read_file/恢复能力，不删除文件工具。

拟将typed业务产品及其核验合同/实现身份封套保存在**同一不可变原回执/结果产物**内，不维护额外事实文件或完成表。计算/必要重放与数值核验发生在产品首次成立的原责任处；每次读取/提交仍核该原件摘要、当前来源版本/权限、原归属及核验合同适用性。GET不能为了轮询再拟合或跑Python。原合同若不能在保持证明力的前提下只核封套，其早期产品先不展示并具名未核，原终稿必要验证仍保留；不能用“已有verified标签”跳过核验。此证明复用属于待讨论边界，并未实施旧性能缓存提案。

EvidenceRecord保留研究注释/关系提议等职责，不强制让模型把同一原生测量再登记一遍才可发布。假设关系仍核实际原测量与合法谓词，不能由annotation提升事实。

删除：正常链重复目录发现和手动绑定、从n等输入参数生成用户统计事实、重复范围解释、按JSON形状猜业务类型。对应M01/M03算对交不出、M02方法表缺、M05rows选择，以及read_file/绑定往返。效果操作仍走原operation合同，不为非事实工具伪造测量。

## 6. R4：状态流转、假设和错误各自归位

沿三个已有平面区分状态，不把它们拼成一个巨型枚举：

| 平面 | 流转与权威 |
| --- | --- |
| 运行RunStates | 原running→suspended/resumed→completed/failed/cancelled/unknown；completed只说明持久终局，业务coverage另核 |
| 原需求/计划 | active→明确replace/withdraw；source替换才pending→成功加载核验→frozen；presentation替换只改变相应偏好；计划只能消费当前有效目标 |
| 产品与答案 | 原工具结果→回执持久/核验→产品ready/partial；源变为stale、原件不可核为unavailable；接受终稿及coverage独立于产品存在 |

ToolIssue拟保留`code、phase、fault_scope、recoverability、obligation_ref、allowed_next_actions`，由错误产生者赋值。不能由模型散文、通用关键词或一个recoverable布尔值授信。原始失败仍保留在原工具消息/执行日志；后继成功回执只引用被解决的issue/tool_call及同义务身份，不修改旧失败原件、不建第二错误账本。

- schema/缺正式计划等已知可恢复提议错误：原预算内允许合法后继；只有同目标/版/义务的成功证明才解除未决，单纯“继续”无效。
- 实际执行失败、保存失败、未知权限/源摘要/在途：不因其他工具成功消除；终态和批次隔离按既有规则。
- 普通内容失败记录后继续其他冻结独立场景；运行安全上的全局故障仍停整窗。架构共性缺陷与运行时“全局停止条件”不是一个概念。
- 公开SSE区分可恢复tool_issue和致命error；前端终态来自durable RunStates，不靠某条历史error永久锁定。接受了合法部分答案可completed+partial，不假报任务通过。

竞争假设用本次实际候选原文、ID、区分判据、登记时点；计算前登记才能称预登记，看到数据后提出须保留事后属性。模板只作方法建议，不自动成为已登记业务候选。原支持/反驳/未决/stale关系与原测量核验保留。

删除：registry异常丢code、按错误文字猜修复、工具通用提示覆盖typed原因、analysis_state按结果散文触发stage回退、假设模板冒实际候选、所有replace共用来源pending、任意error锁死failed。对应M04、M05、M06的失真；不增加Provider重试、错误预算或用户技术确认。

## 7. R5：已核结果提前交付的精确边界

当前`workbench_view.build_workbench_view`只循环`accepted_answers`，因此新增早期视图是实质产品/权限边界变更，不能说现有页面已经支持。本提案推荐**工作台产品预览＋正文一次提交**，不采用分阶段AcceptedAnswer。

### 7.1 什么时候可以显示

以下条件全部成立：正式前置目标/范围/原权限有效；真实执行已结束；不可变结果/回执已持久并读回可核；业务语义、单位/分母、范围排除和方法限制完整；产品与原交付唯一核同；当前源/确认仍适用。未核方法只能标明“当前参数下探索计算”，不升级为已验证预测/因果。

不是工具return就显示，不显示原始工具JSON、模型推理或未审正文。每个已显示产品组必须自身完整；六源只完成一源时显示“来源1/6的计算结果，任务未完成”，不隐去另外五个目标。

### 7.2 API、事件与显示

- 沿现有`GET /api/sessions/<id>/trust-view`扩展拟议`workbench.current_results`，保留终稿的verified_conclusions；投影由同一collect_products/native及业务匹配器生成，不另写事实生成器或持久副本。
- 每组返回turn/request、产品与原件引用、范围和核验限定、current状态、rendered_content及view_digest；DOM显示“已核计算结果 / 答复尚未完成”，不称“已验证结论”。rendered_content沿原Renderer的事实表/公式/图白名单，不从自由正文解析。
- 持久化完成后才发SSE`products_changed`失效通知（不把原始结果大包再发一次）；浏览器按同一会话重新GET。turn/generation核同，乱序通知不能覆盖新会话；断线/刷新也通过GET重建。
- 可加入聊天区的轻量入口“已产生计算结果，查看工作台”，属于状态提示，不是第二份分析正文；不展示已审前的业务解释/动作。

### 7.3 中断、换版、刷新与导出

| 情况 | 早期视图 | 正式答案/导出 |
| --- | --- | --- |
| 仍计算/审核中 | 完整已核产品可见，明确剩余义务 | 没有新AcceptedAnswer，不能伪造导出reply_id |
| 最终成功提交 | 产品引用与终稿同源同版核同；以接受答案呈现解释/建议，避免重复卡片 | 原不可变AcceptedAnswer，刷新/精确导出一致 |
| 后继独立步骤失败或用户停止 | 已核产品可保留，显示本轮failed/cancelled及任务未完成；不能自称部分答案已接受 | 原已保存答案不改；失败/停止状态按现有公开历史，不自动导出预览为最终答案 |
| 数据换版/确认过期 | 当前视图相关产品标stale或撤出current；历史原件仍可核查 | 不改旧AcceptedAnswer正文，原事实的历史身份保留 |
| 回执/权限/SHA不可核 | 隐藏该当前产品并具名unavailable；触及全局安全条件按规程停止 | 不从旧卡补事实，不静默重算 |
| 冷恢复 | 从已持久原件重建，缺原件不显示；不恢复旧在途响应 | 只读显示已有接受答案；新执行按原恢复/权限门 |

预览首期不提供单独Markdown/HTML/PDF导出，不把预览转换为AcceptedAnswer，也不增加阶段性语义审核。若用户要求预览可导出或逐段正文发布，必须另定其非终稿标记、固定快照、引用和审计语义；不在本轮顺带实现。

对应长时间无可用结果及正文最后整合瓶颈。**它不能代替R1—R4修复完整交付**，不能仅加进度条就宣称效率问题解决。

## 8. R6：模型请求、工具视图与测时

第一阶段只减少结构往返，保持原模型/端点、600秒截止/输出策略及既有一次审核。第二阶段另冻effort处理：主分析high、审核low是拟议对照，不是已批准配置；与第一阶段结果分别记录，不挑选最快/最绿的一次。

公开schema按scope/正式执行/终稿阶段提供必要合同和可发现能力，不将77种方法完整联合schema每轮内联。共有BusinessSpec定义只维护一次，当前已选方法的参数说明由同一生产者生成。未知能力可沿原tool_search发现；不能隐藏能力造成任务漏项。扩展是否减少字节却增加发现调用须实测。

普通工具结果直接返回完整关键表/方法比较和精确限制，审计图/大残差留可恢复详情；当用户明确要求全部正文时仍完整交付。保留Provider协议需要的多轮工具状态，不无条件删除reasoning_content，不把字节当tokens。

拟测时间点：

| 记录点 | 定义及用途 |
| --- | --- |
| t0 | HTTP接收原提示，浏览器同时记录发送的performance时间 |
| t_admit/t_dispatch | 运行准入、每次实际Provider派发，沿唯一账本记录关联 |
| t_first_chunk/t_first_text/t_last_chunk | 本地观察流首块/首文字/末块；首块可能只是思考或角色，不能当用户首答案 |
| t_tool_start/end、t_receipt_durable | 实际工具与持久化分段，不能把父项等待与子项重复相加 |
| t_product_ready/t_product_visible | 产品核验完/浏览器实际看到完整可用产品；两者分开 |
| t_answer_committed/t_answer_visible/t_terminal | 正文提交、浏览器可见、唯一终态，区分首可用结果和最终完成 |

同进程用monotonic；跨浏览器/服务按request/turn关联分别报告，未经时钟校准不直接相减。新增时间字段进入现有运行trace/Provider账本，不建第二调用账本；不得为计时保存密钥或headers。缺字段明确未知。没有Provider服务端时间时仍不能拆出真实排队与纯推理。

## 9. 单场景真实诊断清单与耗时评价（仅准备）

建议首诊断使用**M05原前两轮依赖前缀**：原CSV M01-sales.csv，第一轮明确12记录/amount120，第二轮业务负责人表达且不改数字、范围、限制和证据等级。不把该前缀称完整M05通过；其余四表达轮及导出/刷新判据仍保留。通过后按未覆盖风险选用新独立会话的完整M05或M02/M06诊断；不强制逐个先绿才准入正式S5。最小闭环达到唯一计划§10.1即可申请首小诊断，不先等待所有方法/测试整理或整库；失败会话不续跑。

建议新目录`tmp/<fresh-id>`及artifacts保全、HTTP＋实际浏览器同会话；原请求/上传/确认/独立oracle不改。前缀建议授权上限12物理调用（主/审核共享），不借其他包、不retry/fallback/续跑。**12是待授权止损上限，不是正常完成目标。** 新候选全部dirty、索引原字节、源/输入/脚本/oracle、模型参数、目的地、控制路线、停止策略和31证据环境变量需按原规程另冻精确清单，目前没有可执行授权。

独立判据：两轮都真实可见12/120、实际日期范围/未知单位不变；第二轮表达确有变化、没有新版源提示或内部ID；计算结果先于终稿审核在工作台可见；刷新不丢/不错版；唯一终态/原件/账本闭合。可计算项不能用缺口代替。预览正确、正文错误仍诊断失败。

原window05同前缀为20调用（16主＋2分类＋2审核），调用区间合计799.993秒；只用于这个相同前缀比较，不拿全M05的31调用/29.8分钟作对照。原资料缺首可用产品时间，不能事后补造。

**建议评估目标，尚待用户确认**：

- 结构：独立分类/方法调用0；唯一匹配手动绑定调用0；第一轮主调用≤4、原一次审核≤1；第二轮不重算，主调用1＋审核≤1；前缀总计目标≤7调用。
- 产品时延方向：首轮工作台可用产品目标≤60秒、接受正文目标≤120秒，表达续问正文目标≤60秒。这是待验证的体验目标，不是当前承诺或擅改S5硬门；原max策略可能达不到，仍据实报告。
- 首次一遍只报观测值，不报P90；如需重复测量，另行授权相同处理的独立新会话至少3次报中位/范围，不能失败后自动重跑筛绿。P90需要足量样本才报告。effort对照每个处理独立冻结，普通失败也保留。
- 因果拆分：先比较正确交付与调用数，再比较同架构effort的时延/推理量；直接Provider对照仅在另授权同数据范围后用于开销估计，不代签产品质量。工具和存储实测另列，不从总差额猜原因。

正式S5仍完整20提示/3确认、实际浏览器、两次同候选独立自然通过。普通可隔离失败继续已冻结独立范围，依赖blocked保留分母；未知在途/身份/权限/记账/服务等全局条件仍整窗停止。单场景诊断成功不授权自动扩面或进入部署。

## 10. 每项的离线出口与删除责任验收

| 项 | 必需跨接口正反例 | 删除责任的核定方式 |
| --- | --- | --- |
| R1 | 同核同步/流式/确认恢复、并行Context/取消/落盘反例；原知识/方案、混合请求、表达reuse、真口径确认；篡改原文/未知目标/批内依赖/漏目标不能冒完成 | 原双循环及多路工具控制注销，搜同步/流式/恢复全部调用点；分类/方法Provider断言0；无词法fallback重新授予执行 |
| R2 | 错frame/取消晚到/旧版/错会话、同日规范/不同窗口、原参数未知字段 | 模型schema不再含SHA机械字段；宿主仍核完整身份；旧会话仅只读且旧原件字节不变 |
| R3 | 真实生产者→独立业务spec→投影→正文；sum/rows/count/n不同、错单位、错分母、额外源、多个候选 | 每个生产者只有一份业务语义定义；正常唯一产品不需手动绑定，原算法/oracle不调用匹配器生成预期 |
| R4 | 可恢复门拒绝→同义务合法成功、未解决错误仍失败、风格/来源分离、实际假设与时点 | 失败原件不改，后继证明精确；没有文本错误分类/模板冒候选/粗粒度pending |
| R5 | 持久化前不显示、完整产品早显、源换版/篡改/取消/冷恢复、乱序通知、最终导出只指原接受答案 | 早期视图与终稿共用核验/Renderer；不创建预览AcceptedAnswer或新事实账本 |
| R6 | 同一模型实际请求捕获/参数拼接/片段流/截止、各阶段schema可见与全能力发现 | 没有schema裁剪漏目标，没有隐式模型/参数fallback；trace与唯一账本能关联但不重复计数 |

审查全部生产改动集合（含新模块）的字节/行和控制所有者数量，不以loop单文件变小为收益；内部视图不得复制持久权威。配套测试必须按独有责任保留/改写/合并，见测试审查附件，不能新造大量理想Response来替这些出口签收。稳定候选仍需最终完整full-offline、当前S4实际浏览器及后续精确自然验收；当前无新测试运行或新通过声明。F5、历史清理、旧引用/旧索引字节、Windows symlink、方法/视觉/性能等具名未核项继续保留。

## 11. 当前调用点与应删除责任清单

| 当前具名接口/调用点 | 采用提案后的处理 |
| --- | --- |
| loop._stream_analysis_loop、_loop_impl；_process_tool_calls、_execute_tools_sequential/_execute_single_tool、_execute_tools_parallel | 一runner＋一工具调用内核接管；删除各路独立守卫/预算/回执/错误/收尾，不作为fallback；同步/流式/恢复适配同核 |
| loop.py:1216/1218的plan_turn_intent及1257的refine_turn_intent_with_state | 用主响应的唯一TurnProposal替代语义前置/二次语义裁决；方法真实前提转为对应执行合同/确认门 |
| prompts.py::_classify_task、build_system_prompt的turn_intent=None分支、_legacy_classify_task | 提示构造只接收显式已知阶段/公开上下文；不能缺参数时暗中再分类，也不保留词法后备执行入口 |
| analysis_flow_controller.prepare_turn→select_playbooks、method_playbooks.apply_selection_to_state/_build_analysis_spec | 方法资料保留，独立模型选择及建议规格改写goal/stage/义务的责任退出默认链 |
| tools/analysis_flow.record_analysis_plan、analysis_plan_contracts、workflow_projection | 保留原计划/任务事务，接入同一TurnProposal与BusinessSpec；任务只投影，不重新决定业务范围 |
| loop._capture_tool_execution_binding、流式3247/同步3703/派发3814等调用点 | 同一invoke_tool按当前计划捕获/核验binding并生成原回执；旧分支不再独立后处理。导出608调用点保留operation边界 |
| publication.runtime.publish/snapshot_for_turn、contracts.parse_draft、LLMClient Response/StreamComplete | 不再让模型抄SHA；改为本地frame关联及当前性核验；保留宿主摘要和一次审核 |
| publication.native._minimal_business_product及各_validate_*、deliveries.matches/project_deliveries、requirements.record_execution_targets | 共用规范业务定义和真实生产者；唯一产品自动投影，显式选择仅保留歧义职责，不保留旧选择器猜测fallback |
| trust_workflow_runtime.maybe_create_hypothesis_set及loop._maybe_inject_synthesis_policy/_verify_before_publication | 去掉自动模板登记成实际候选的责任；实际候选/关系核验不删除，建议资料不授信 |
| registry.execute/_classify_error/format_result、analysis_state.check_regression_triggers、chat._feed_events | 保留typed错误及明确状态转换，删除丢code/按文字猜动作/任意error锁终态 |
| workbench_view.build_workbench_view、sessions.get_session_trust_view、app.js SSE与工作台 | 新增受控current_results投影；原accepted_answers/verified_conclusions只来自正式接受答案，不混合权威 |

行号定位本轮未改代码的候选，仅作审查入口；实施后须用全调用点搜索及原反例证明旧责任消失，不能只保留本表。当前代码中仍存在的方法/通用提示并不都造成了本窗具体失败，删除范围应按上述责任及批准边界核定。

## 12. 三个具体交接例（协议示意，不可执行清单）

### 12.1 M05首轮及表达续问

首轮主Agent提交的语义形状拟为：

```json
{
  "turn_proposal": {
    "intent_type": "data_operation",
    "changes": [{
      "local_ref": "summary",
      "op": "add",
      "kind": "result",
      "source_text": "明确计算并列出订单记录数与 amount 总额",
      "deliveries": [
        {"local_ref": "orders", "kind": "measurement", "business_spec": {"dataset_ref": "orders", "metric": null, "statistic": "rows", "window": {"kind": "all_observations"}}},
        {"local_ref": "amount", "kind": "measurement", "business_spec": {"dataset_ref": "orders", "metric": "amount", "statistic": "sum", "window": {"kind": "all_observations"}}}
      ]
    }]
  },
  "plan": {"steps": [{"local_ref": "summarize", "delivery_refs": ["orders", "amount"], "method_ref": "describe_dataset", "method_parameters": {}}]}
}
```

示意中orders必须来自同一次原票据绑定或本会话已存在的明确对象，不能自造。没有票据别名时，原upload_bindings仍须同时声明并核原文；输入版本由宿主加载成功后绑定。`method_parameters`只含显式业务参数，name及内部输出选择器不在这里重复；原工具实际完整参数由同一个descriptor构造。单位/粒度/排除等完整字段沿BusinessSpec/生产者合同，省略未知单位不代表默认人民币。

| 时点 | 宿主动作与可见状态 |
| --- | --- |
| 主调用1返回 | 核原frame及原文，原子登记两个必要交付；明确源成功加载并绑定后才接受可执行计划；工具参数尚未执行 |
| 主调用2选择真实describe_dataset | 派发前核该计划/对象/版；原工具返回并核验12/120、真实日期范围及未知单位；同一回执持久、工作台通知 |
| 工作台GET | 12记录/120及口径完整可见，仍running、答复尚未完成；不能用n=12或某列count替代 |
| 主调用3提交引用/解释 | 只引用本frame确有的已核产品；一次审核裁决数据相关开放解释；身份/保存成功后正文显示，run completed、coverage按实际完整度 |
| 表达续问 | 首个主响应中提交presentation变更并引用原同版产品；无数据加载/计算、无重新抄scope；一次必要审核后接受新正文，旧答案不改 |

这是目标正常路径，不假定真实模型一定只用这三轮；超过目标或漏项据实失败/分析，不删中间调用。若模型先要探索，允许scope-only登记及原有限探索，但探索结果不追认为正式完成。

### 12.2 M06成本确认与恢复

主Agent提议的成本列含两个真正不同的范围→宿主保留同一原净收益目标的未决口径→原Confirmation登记并suspend。金额等已明确且正式执行的独立产品可先展示，净收益保持needs_confirmation；没有执行的产品不预先补出。

有效用户响应只解决原card、版本和该成本口径。resume创建新的frame，在原目标上冻结所选成本参数并重核当前源；若成本列缺失则给准确缺口，不把缺列当零。Python若为所选方法，参数仅由同一业务合同映射；代码不能更改前置范围。任何失败原件保留，其他工具成功不解除未解决的Python义务。后续86→86→96必须在新的完整场景到达后才签，前两轮诊断不能代签。

### 12.3 M02原值、拟合与情景

原七点series、三族fit、D30情景/敏感性分别为显式必要交付，但共享同一原源/指标/zero_values等业务定义。curve_fitting生产者返回完整组及方法限制；宿主按原前置交付投影，不让模型从result_path或comparison_output猜类型。D7=0.1保持原量级/未知单位；负对数D30明确为该函数外推情景，不称验证过的留存预测。模型组织方法比较/限制，一次审核处理推断强度，Renderer出完整可读表；独立CSV/数学预期核数值，而非以“草案JSON合法”通过。
