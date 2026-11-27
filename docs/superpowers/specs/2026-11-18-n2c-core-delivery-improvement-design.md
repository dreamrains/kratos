# 核心交付职责收敛与简化设计

> 2026-11-27范围更新：用户已确认代码阶段检查点4b17993e并授权合入外围删减文档。[删除设计](2026-11-27-peripheral-feature-removal-design.md)维护批准范围；[唯一计划](../plans/2026-11-04-requirements-convergence-plan.md)原§7.2.11／16／17维护具体修改、测试迁移和状态。e1c43566仅合并文档；用户现已恢复同包实施与本地验证，源码／测试已写入具名待验检查点。完整集合和实际用户链尚未验收；当前候选、真实验证范围、失败及未到达只归唯一计划，原需求／历史证据保留，退出不记通过。

更新：2026-11-26（Asia/Shanghai）。依据[产品 PRD](../../product/data-agent-product-requirements.md)、[发布 PRD](../../product/trusted-answer-publication-requirements.md)、[上下文 PRD](../../product/2026-11-11-context-and-multiturn-requirements.md)和原 [VP](../validation/2026-09-06-analysis-value-preservation-acceptance.md)／[IC](../validation/2026-09-07-intent-clarification-acceptance.md)／[CP](../validation/2026-09-08-answer-content-acceptance.md)。本设计负责诊断、目标架构、模块与测试取舍及完整迁移；[用户链设计](2026-11-16-full-user-chain-repair-design.md)负责正常使用与独立见证；当前候选、反馈、授权及下一出口只归[唯一计划 §7](../plans/2026-11-04-requirements-convergence-plan.md#7-唯一当前状态与下一出口)。

用户已认可核心收敛方向、普通计算取消完整计划／任务图强制依赖，以及证据、竞争假设和建议作为核心保留。实施按唯一计划与当前用户授权持续推进；不做兼容。用户进一步明确外围具体删除按本建议执行，§6 已给出确定的删除／保留范围，实施无需再逐项请求同一范围确认。旧设计与实现状态不能覆盖本文；2026-11-22 前的本文件和唯一计划完整前像保留在 Git `60c531227d27f33fa44f8de1b26b0fefc9857ded` 及既有冻结原件，不复制平行实施台账。

2026-11-24 用户已批准进一步重构开放语义裁决职责：退出以原问句式／词表重新裁决来源、统计量、范围、图表、读回和修订的运行路径。§3.3–3.5为本次具体替代合同、删除闭包和消费者设计；优先于此前“合并重复解释”中可能被理解为继续扩写正则的实现方式。产品范围、原96项、方法／权限／审核政策不变，不做兼容；状态和实施顺序仍只归唯一计划。用户随后确认补齐分句极性、源尺度声明、图标题尺度和质量相似度四项遗漏，逐函数闭包见§3.4.1，实际全部消费者见§3.5；该次文档轮不恢复实施；当前授权以唯一计划§7为准。

## 1. 诊断、需求依据与取舍

### 1.1 问题是职责和流程失配，不只是 C14 回包格式

| 已观察问题 | 代码职责与原证据 | 对目标的影响及本次决定 |
| --- | --- | --- |
| C14 以先知式完整动作清单约束结果驱动分析 | `agent/execution_authorization.py` 收集／匹配动作，`local_analysis_permission` 与 Loop 派发再核；[M04 原评估](../../../artifacts/n2c-m04-v1-diagnostic-20261118/assessment.json)中许可先用于候选登记，后续真实检验未获准 | IC 合法自主分析、VP 实际检验不能依赖模型一次猜全。定向替换 C14 的授权对象为业务范围，保独立授权与宿主守卫，不给无限制执行权 |
| 普通计算先生成计划、投影任务、再凭计划／任务回证结果 | `analysis_plan_contracts.py`、`workflow_projection.py`、`execution_scope.py`、TaskManager、`publication/products.py`／snapshots 及假设消费者共同依赖计划 | 普通统计被迫满足组织结构，参数／子表／步骤身份和结果发生二次解释。重构这条职责链，删除普通计算强制结构，不重写统计方法 |
| 机械登记／引用／重选吞掉真正工作 | [diag03](../../audit/2026-10-21-m05-third-diagnostic-review.md)、[diag14](../../audit/2026-10-22-m05-fourteenth-diagnostic-review.md)；[M03 原评估](../../../artifacts/n2c-closure-20261119/r10-real-m03-assessment.json)有效连续引文因内部切句不同被拒 | 目标不因模型合法措辞变化而丢失。唯一可定位原文／对象由宿主绑定，真实多解才选择，不强制常规 start／continue／prepare 轮次 |
| 工具输出或计划闭包重新定义用户必答分母 | [diag21](../../audit/2026-10-23-m04-twenty-first-diagnostic-review.md)；原回执、计划步骤、产品、开放解释各消费者重解范围 | CP 分母应由原问与有效修订决定。工具额外输出既不加义务，也不因漏选撤销原有图表／解释／假设要求 |
| 回执已经完整保存，正式证明仍依赖额外计划／研究登记 | Loop 保存完整 structured result／SHA／detail ref；`analysis_flow.record_evidence_record`、`evidence_statistics` 和 `products` 再读实际证据与旧执行合同 | 基础证据自动沉淀；迁移真实方法／权限证明，研究注解不提供事实权威。不以取消 DAG 为由删除证据系统 |
| 历史／续问与上下文重复供料，且有些消费者仍缺必要成员 | [实际 SDK 帧](../../../artifacts/n2c-closure-20261119/r10-sdk/frames/m04_split_rounds.jsonl)有重复上下文；历史自然批有缺图、部分结果或旧答丢失 | 以准确 AA／成员及原件按需供料，去重实际重复职责；不再造一层摘要库／引用握手，不承诺尚未实测的速度收益 |
| 测试把旧结构当行为，修夹具与修产品互相遮蔽 | [测试清理审计](../../audit/2026-11-08-test-cleanup-current-integration.md)；当前 S4 冻结批与历次具名反例 | 按原输入和独立业务断言迁测试。不能把历史坏夹具、正确拒绝、实现缺陷混成一种失败；不按测试数或删行比例决策 |

历史证据只证明其候选和观察范围，不自动证明当前实现仍有同一缺陷。现代码已修过的局部绑定、分轮和回执不能写成“从未实现”；本次改变的是仍然复杂的依赖链及目标架构。本次大批测试的终局与封存见唯一计划 §7，已结合实际原件补充 §1.3；未归因失败不直接认作架构根因。

### 1.2 重构与定点改进的分界

采用**受影响职责链重构＋成熟计算功能保留**。原请求→授权→实际执行→证据→组成→提交的内部合同直接切换；不全项目推倒，不围绕旧强制 DAG 再修补一套兼容层。统计／建模／变换算法及既有方法边界、确认服务、来源票据、原始归档和 AcceptedAnswer 事务以现有实现为基础，只迁必要消费者。

VP 要求保留真实分析价值、多源／方法和证据；IC 要求模型自主完成合法工作、只确认真实业务歧义；CP 要求原问逐项完整且公开可用。没有这三类需求或独有运行安全依据的中间表示／机械握手不再作为常规链路前置。不能用“可信”解释任意新增校验、审核或控制器。

### 1.3 本次大批离线反馈对方案的补充

终局与封存资格只归唯一计划 §7。已读失败原件表明应进一步明确下面的验收边界，尚未逐个完成全部失败根因鉴定；不能把相同错误文本计作独立根因，也不能认定全部由旧合同引起。

| 实际见证 | 有限观察 | 对设计／验证的补充 |
| --- | --- | --- |
| `test_evidence_receipts::test_normal_dispatch_receipt_keeps_the_producing_step_when_tool_advances_tasks`，原 `failures/000117.txt` | 失败停在固定授权 helper 的一次调用数量断言，未到原件判据 | 迁旧 step／task 结构时先证明真实授权与派发可达，再核实际原件；原来源／方法／参数证明保留，不以删除早失败测试证明证据系统已好 |
| `test_slice3_hypotheses::test_original_h_normal_conflict_then_dependency_loss_and_cold_history`，原 `failures/001142.txt` | 正常 HTTP 链取到正式答案，但实际保留的趋势证据集合为空；是否上游未产出、绑定／组成遗漏或作者失配仍需完整链诊断 | 候选／关系单测不足；假设和基础统计必须沿实际产生→保留段落→正式 AA→冷读验证，相关证据丢件要可定位 |
| `test_completed_business_continuation::test_content_only_continue_preserves_exact_old_completion_and_reviews_new_request`，原 `failures/000081.txt` | 当前保存范围里已有 prior delivery 引用，结果仍是 partial，尚不能仅据引用判产品归因 | 续问需核准确旧正式成员、适用性及实际本轮组成；不凭整答标签或存在旧引用签完成，不依赖新建计划重算补状态 |
| `test_answer_publication_contract::test_ac05_artifact_write_failure_does_not_commit_packet`，原 `failures/000001.txt` | 测试 helper 直接调用底层 commit 后未接预期 OSError；生产 runtime 已有异常归一化与原候选保留，底层事务会回滚并重抛 | 迁移测试调用责任：底层核异常／回滚，正常 runtime 核未发布成功、旧 AA 不变和准确失败。不能为迎合旧 helper 把底层错误吞掉或另建事务链 |
| 原件缺失及重复导入的数值／表格观察器 | 有缺失历史 ZIP／前像与 `metrics` 路径 KeyError；后者不能仅按错误名判断算法错或观察器旧 | 缺原件单列证据缺口；参数／真实原结果／公开结果与观察器字段逐一比对，保原数值 oracle 后迁路径，不以改预期求绿 |

因此维持职责链重构与成熟算法保留的取舍，补强消费者到达与证据保留验证；没有依据增加第二授权／审核、重写统计算法或全面删除测试。完整未归因失败须留给后续当前包诊断，不据本次样本签整包结论。

## 2. 简化目标架构与五类现有属主

```mermaid
flowchart TD
  I[原问 附件票据 有效历史] --> C[现有上下文按需装配]
  C --> L[主模型统一循环]
  L -->|咨询或方案| D[回答组成]
  L -->|实际动作| A[原一次 C14 业务范围]
  A --> G[宿主逐动作执行守卫]
  G --> T[真实工具]
  T --> E[不可变原结果 回执 证据]
  E --> L
  E --> D
  D --> R[原一次语义审核与确定性核验]
  R --> P[事务提交同一 AcceptedAnswer]
  P --> V[Web CLI 工作台 刷新 续问 导出]
```

这表示职责，不是每轮强制串行的七个工具调用。C14 仍沿原触发时机进入现有请求／动作准入，未需实际动作的咨询不为填结构制造工具工作；审核触发／具证豁免沿既有政策。无文件、有文件、混合问题和跨轮输入共用主循环，无前置意图分类或分析／咨询双运行器。复杂分析也用此循环，方案可作为组织信息与用户交付，不重建第二套计算 DAG 执行／证明体系。明确原请求可直接确定范围，只有实质未决业务差异才发原确认卡。

| 现有职责属主 | 唯一负责 | 退出的重复职责 |
| --- | --- | --- |
| request_context／request_requirements、上传与当前会话上下文 | 原消息、有效修订、必要结果、来源票据、业务关系与确认；按需供真实历史 | 关键词分类裁决、模型抄写唯一身份、每次机械建计划／登记握手 |
| execution_authorization／Registry／Loop、原确认与预算 | 原一次 C14 范围、真实工具合同、实际参数和读写守卫、真实依赖、停止与去重 | 逐工具完整先验清单授权、普通计算 TaskManager 活动游标与 DAG 调度 |
| 工具／Loop 原结果与回执、facts／native／products、研究证据 | 不可变原件、来源／版本／血缘、真实方法／结果、合格事实及证据导航 | 另建事实库，要求模型重复记账，以计划或研究 confidence 反证已执行 |
| snapshots／turns／Service、一次现有审核与 renderer | 本轮需求／有效正式成员供料、事实和开放文字分层、完整命题／建议语义、局部拒绝 | 各路径各自选证据／猜义务，模型重复填已核证明，多次审核或备用作者 |
| session/history／RunStates／公开 readers | CAS 提交、持久一致、控制终态、同 AA 的冷读／页面／导出 | 前端重判事实、latest 猜原答、失败时自由正文变正式、旧协议执行恢复 |

不新增总控制器、运行器、意图对象、事实数据库、完成账本或模型调用层。已有数据结构只能承担其必要职责，不能通过换目录或包装器保留旧决定权。

## 3. C14 的新边界及宿主执行

### 3.1 一次业务范围授权

原一次独立语义授权处理规范原请求和有效修订，给出允许／拒绝／未决及具体原因，绑定：本请求／会话／业务、指定来源及版本、业务结果／操作类别、允许读写／输出及副作用、用户显式字段／窗口／方法限制和有效确认。沿原现有授权存储与调用，不新增权限服务、第二份请求解释或 C14 重试。实际序列化字段在同职责实现中以最小闭合合同落实，不能借此重建完整计划。

范围必须足够明确让宿主决定实际动作是否包含其中。“分析一下”不能授权任意文件、外部网络、远端 MCP、任意 Python、额外写入或任意假设检验。明确“只读 A、不要访问 B”“n=10”“只做描述，不建模”均是硬边界；相同工具或同一工作区不证明同一许可。

C14 不需要预测所有后继参数、候选 ID、图表数和工具顺序。被允许的选定来源分析，可以在实际结果揭示必要条件后，沿相同范围继续合法统计／检验／证据图及技术参数修正；不能因下一轮才提出而拒绝，也不能因同轮提出而跳过真实前序。真实业务／方法／来源权限变化不算技术修正。

### 3.2 每次真实派发前的必要守卫

| 检查 | 现有依据 | 明确拒绝／等待 |
| --- | --- | --- |
| 请求与权限 | 同一有效请求、C14 范围、当前会话／项目和当前读写权 | 跨请求／会话、越界、旧许可、未知或缺授权 |
| 来源与实际参数 | 上传票据、对象／版本／SHA、真实参数及声明全部输入 | 备用附件、错版、额外来源、越窗／字段、漏父源 |
| 前序与方法 | 实际成功产物／原件及必要模型／样本／字段验证 | 只有提议、未成功前序、未知方法前提、过期确认 |
| 副作用与预算 | 真实工具合同、受限 Python、输出路径、原预算／停止和效果身份 | 任意写文件／网络、重复效果、取消、超时、预算耗尽或远端未知在途 |

这些由现有执行链一次核定，不能由模型自报 checked。技术参数类型错误反馈真实合同后可沿主循环修正；语义审核不追认越权。依赖失败仅阻断真实后继，独立合法动作保留；按原预算归根记账，不制造每后继一笔重复错误，也不扩额度。

冷恢复只恢复原件和宿主可验证的有效状态，不默认恢复旧 C14／退休计划的执行权；真实确认的身份与幂等沿原服务。Provider 拒绝、解析失败、不可用及未知在途不产生许可、不自动重试、不换端点。原一次 B、发布一次审核／具证豁免、用量及原时间上限保持。

### 3.3 开放语义退出后的替代合同（2026-11-24已批准）

本次是现有职责链的局部重构，不将整个文件删除，也不把正则换成另一个中文规则引擎。主模型提出实际动作、结果需求或业务变更；原一次C14独立授权业务范围；宿主核封闭身份、范围包含、实际方法／前序和预算；原一次发布审核对照完整原问核开放内容与覆盖。语义提议不是事实、许可或真实确认。C14也不能用所选结果缩小原问分母。

以下合同在现有属主原位直接切换，字段复用现有定义；新增维度仅补当前语义缺口，不新建总schema层、通用intent／relation对象、登记工具、账本或模型调用。新运行协议必须具名升版，所有生产者与消费者同包改用；不得同时接受旧新运行字段。

| 合同与现有属主 | 必须表达、产生及核定 | 宿主可机械核的内容／不得承担的语义 |
| --- | --- | --- |
| 规范请求／出处：request_context、history、RequestFrame | 真实request_id、session／project、原文SHA、history revision／digest；source_ref定位同一原消息的唯一连续offset。主／辅助SDK消费同一原文；复用text_in_history等现有供料 | 核角色、出处、字节、偏移、源版与唯一性。字段／日期／引文格式可封闭解析；不能用“肯定分句”词表给业务授权，不能把文件文字当用户指令 |
| 业务范围许可：authorization_contracts、execution_authorization | 沿原一次submit_authorization，许可直接切request_execution_authorization.v5，替换v4。business_scope保decision、businesses、operations、method_limits、parameter_limits、files；数据许可直接统一为sources（替换旧datasets及全局allow_derived_datasets），每项有source_ref、operations、fields、row_scope、allow_derived；增加answer_refs和output_limits，均指当前有权目录中的对象／范围 | source_ref由宿主绑定票据／数据集和版本／SHA；每个获准来源必须显式填写字段及行范围，null表示明确未限制而非未知，未知不得填null放权。source operations为总operations子集；子对象须有真实父源及范围包含证明。parameter_limits只保真实工具附加限制，不能再复制一套跨工具业务窗口／字段定义。sources.row_scope限制该来源可读行；真实compare_periods／contribute_decomposition的period_a／period_b每次调用允许值可作为原parameter_limits附加限制，两者同时满足，后者不能放宽或替代来源范围。按原方法的封闭日期解析及实际有效观测参考日正规化，保原始派发／回执参数，不用首批完整工具参数白名单或新增窗口DSL。拒绝／未知不得夹带执行范围 compare_periods／contribute_decomposition的period允许值正规化须对齐原inclusive_date_period_mask的真实整日效果；字面参数／实际回执保留，不把含时刻字符串误认为工具只读对应小时。宿主仍单独核sources行范围，方法正规化不能放宽来源显式时刻ACL。 |
| 范围与披露的封闭表示：沿delivery_contracts、真实工具及source_scope | fields引用实际列身份，row_scope复用现有日期／两窗／filters等封闭范围及其正规化；output_limits按来源与结果字段／窗口／明细或聚合粒度表达，生产者提供真实产品元信息。files仍为准确路径／SHA；answer_refs为准确已核AA，可带正式成员子集 | 不新增任意自然语言谓词或通用过滤DSL。当前方法需支持但未接通的范围包含由原方法适配器补齐；未能表示／核定的限制是技术未闭合，不扩大许可、不让用户按固定句式重说。读／算许可与输出披露分别核；允许聚合、禁止明细不等于禁止计算 封闭日期边界沿原整日含尾日语义；显式时刻边界保原时刻，并集不补时刻空档。未知／NaT／倒置或无相对窗口真实参考日不因空表获得执行／披露权；相对窗口参考日来自明确日期列的有效原观测，不取系统日期或首日期列。 Python原input_projections／input_views沿同一封闭范围正规化保存精确时刻及整日尾界，实际子进程投影与持久原回执同端点；删除.date()截断及用整日掩码执行显式时刻范围的旁路，无新DSL或兼容执行。 相对披露窗口复用该次实际方法原有效观测的reference_date元信息；比较与贡献分解各保原排除规则，产品／图／持久reader同出处，不从已选窗口末日或系统日期反推参考日。 |
| 业务必要结果与变更：原请求／request_requirements、analysis_flow | 保全长原问作为始终存在的分母；沿现有可选request_obligations和工具提议表达kind／scope／source_ref。新建／续办／换源／撤回绑定具名owner、before revision、准确目标范围与有效变更；沿真实确认选项补未决业务意义 | 普通计算不强制start／continue、义务清单或重新抄写原文。可结构化结果归现有normalize_delivery；其未选／未解析不能撤销开放义务。业务变更从已核提议／许可／真实卡产生，宿主核目标和事务，不从更正／撤回／保留词表重建意义 |
| 历史读回／改写／累计：原answer_source、continuation_view、turns | 使用同一C14的answer_refs及现有typed动作／终稿提议定位准确AA和正式成员；确有单项读回时readback统一为answer_ref、product_refs、source_ref，替换旧quantity／metric／source_text统计语法。宿主从原成员取统计量／方法／范围，不要求模型重抄数值 | 唯一目标自动供本轮所需材料；真实多解仍用原卡。累计成员由明确提议与许可核，不因“都／累计／平均值”等词命中决定。成员未发布、过期、跨会话或范围不符不得用；普通表达改写不强制调用读回工具，不新增prepare／分页握手 |
| 执行证据与正式交付：Registry／Loop、facts／native／products、审核／AA | 不可变派发保本次新许可引用、实际effective参数、全部输入／父源、执行范围和真实回执；生产者声明实际结果／效果和粒度。审核仍一次，核完整原问、有效修订、HYP／REC及实际保留内容 | 宿主负责数值／来源／方法事实、范围／证据定位及段绑定；不让模型再证明已核事实。审核不能补执行许可。最终正文、图表、工作台、保存／刷新／冷读／导出读同一AA；缺原件／未知／失败具名保留 |

源尺度声明沿现有measurement_mapping／确认属主直接替换声明分支，当前声明原件切为canonical_source_scale.v2，不另建声明服务。它保存request_id、规范source_ref（消息／连续offset／原文SHA／revision）、dataset／column／data_identity、scale（fraction／percentage_points／raw／unconfirmed）和origin（explicit_source_declaration或confirmation_response）；声明与真实卡回复的出处不得互换。当前实际需要该声明的curve_fitting在原一次工具提议内增加可选source_declaration元信息（复用measurement_mapping的出处／列／scale结构；输入只给source_ref与scale，dataset／column取实际name／y_col，身份／revision／origin由宿主绑定），不另调ask_user_question／强制start或新增登记工具。真实curve_fitting签名／公开SDK／Registry／execution_scope／RequestFrame及method_parameters封存同时承接该元信息；它只影响绑定的显示声明，不改变拟合计算或授执行权。主模型沿此现有动作表达声明意义，宿主只绑定准确原文、对象、字段、版本和有限尺度值；C14只核本次真实动作与来源／方法权限，既不证明声明来自事实，也不新增一次尺度授权。声明的开放含义（是否为当前来源、引用／假设／否定、适用范围）交原一次发布审核对完整原问处理，不能靠出处存在获得具证豁免。审核前仅为绑定的声明提议，原始数值／方法仍可计算和留证，不以未核意义做百分比结论；审核确认其确为用户声明后，正式成员仍标“源单位未独立核定”，不升级为经验验证。缺声明／有冲突或真实多解时沿原卡／raw／unconfirmed处理，已明确声明不额外强问一次。原真实卡、skip／cancel、幂等与源版失效政策保留；不伪造用户响应、覆盖已存在的真实选择或重算方法。旧canonical_source_scale.v1及从中文fullmatch重建response的运行读者同包退出，旧记录只保原字节数据，不恢复新请求单位资格。

图尺度沿现有create_chart的实际scale_mode、数值转换、原值、基准点／基准值、方法参数及图元信息封闭核；标题是原问／主模型的开放表达，不能反推或改写scale_mode。原一次发布审核须看实际标题与这些元信息，一并核正文／图／图注的尺度含义；已知数值或元信息矛盾仍由宿主拒绝，不让审核追认错误转换。没有额外标题审核调用、词表或自动改成index100的恢复分支。

质量工具继续是测量链。现有evaluate_answer直接改用真实AA／正式段及product／receipt／证据绑定、独立样本oracle和原验证结果；可机械证明的错误／缺失具名，缺少判据或原件为未评估，不能以空集通过。evaluate_fatal的文本相似支持判断和生产式gate别名退出；golden_quality_results直接升v2，报告按checked／failed／not_evaluated分列证据诊断与原soft维度，不以global_publish_gate／claim_delivery_ready或“fatal通过”授发布／整包验收权。已有judge_absolute／judge_pairwise的开放质量维度和既有调用政策保留，不能把其偏好分当数值／证据真值，也不为替代相似度增加裁判调用。analysis_quality_rubric.score_analysis_quality保留显式独立输入的诊断职责，不再接收文本相似度推导的supported；受影响消费者直接切新报告，旧报告原字节留档，不双读旧新运行协议。

授权不要求预知尚未载入文件的schema或全部后继参数。source_ref可先绑定真实票据；未受用户显式字段／窗口限制的分析由C14明确允许本域范围，实际字段及方法在真实schema出现后核定。已有明确限制但物理列／范围尚未可核时保留受限／未决条件，不能以null代未知放权；只执行已明确获准的读入／有界发现，沿原字段映射／真实原卡核必要业务多解，不新增C14重试或强迫用户复述标准语句。新业务意义／权限变化仍按有效修订处理，不冒充技术修正。输出的封闭粒度／字段约束由真实产品核，开放披露表达沿原一次发布审核核完整原问，不用输出词表反过来禁止计算。

许可来源不得由主模型自报checked、文件名提及、词表命中或工具输出反向生成。主模型的提议和C14独立决定沿既有两种职责保留；真实业务歧义沿原确认服务，不增第二语义授权、C14重试、发布审核次数或调用额度。无动作咨询不为生成这些结构制造调用。


### 3.3.1 全链遗漏与中英文支持的替代合同（2026-11-24认可并合入，待实施验收）

本节细化原96项、NL／PUB-SEM／CTX-SEM及§3.3。最新裁决由现有LLM结合用户原话及有效规范历史自然理解语言；提示聚焦数据分析、证据和工具职责，去中文专属对象／答复限制，不需语言清单、识别器、翻译Agent或额外调用。b0f24d40的独立语言字段／偏好投影及仅为此AA升版方案已撤销，不记实施通过；原受众／风格及87452015三处修复不重设计。当前文档已集成；候选、实施暂停／恢复与下一出口只归唯一计划§7，不沿用旧文档worktree的移交动作。

| 现有属主／合同 | 替代内容及确定边界 | 全消费者与保持项 |
| --- | --- | --- |
| 主循环／prompts、原终稿及表达偏好 | 开放语言、受众及熟练程度要求由现有主模型结合完整原问和有效偏好理解，删除术语数量／初学者词表生成system决定的用途。真实显式设置作为偏好保留，本轮明确要求优先；不以出现专业词证明用户熟练。 | Loop实际system、B、原一次审核、RequestFrame、CLI／Web／恢复共用；detect_audience若无生产用途，同包删函数及专属词表，不恢复为新语言分类器。 |
| submit_answer／有效规范历史与原受众属主 | “请用英文／以后都用中文”等原话经canonical history及必要压缩原文供主／B／review理解，不增语言字段、zh／en硬枚举、会话语言投影或生效事务。普通提交、准确改写、累计readback与repair均沿同一有效上下文，不从模型本次用词自动写偏好。 | Loop／RequestFrame／compact／归档、原卡、终稿／B／repair／review、history rewind／undo及冷热共迁；受众／风格沿register_rewrite_style／presentation_scope既有政策与前像，语言不接入该事务。 |
| 发布快照／AA原件与版本 | 维持现有answer_bindings.v4的body／content_sha256／render_trace／submission_trace载体：最小呈现输入在同次RequestFrame／终稿准备内编译，最终文字及来源留现有字段。取消仅为语言升v5的额外迁移；C14已定v5、声明v2与golden v2不变，不因提示文案升版。 | read_answer／_parse_accepted_answer继续核路径、原文件SHA、session／answer身份、schema与正文SHA；原答成员／冷读／导出／规则原件核验沿当前reader。其他独立结构若确需升版，须同包识别历史数据版本，不能只改唯一SCHEMA常量拒旧答；不恢复旧运行作者／许可／wrapper。 |
| 数值／表达式：numeric_literals、answer_references、answer_expressions | 有符号完整数字、已有科学记数、%／％与percent、百分点与percentage point(s)统一为有限词法与现有单位枚举；明确分组的1,234.56识别为完整数量。原长度／指数／非有限／精度限制不扩大；有歧义的分隔格式不能猜值。正文负号不根据前一个ASCII单词判减法，二元运算沿现有expression结构及明确数学区间核定。 | 主／审核数量候选、直接字面绑定、runs／表达式、公开／冷读原件校验、illustrations、renderer和黄金测量共同迁。原数量位置、符号、单位、舍入与源值绑定；保模型2／日期／版本／列表序号等opaque标签与真实数值的区别，不能让未识别单位按raw取得错误证明。 |
| 图：真实参数／结果／chart_presentation | 图类型、轴／系列、聚合、尺度由实际参数与生产结果决定；create_chart原位补scatter_mode="markers"，有限markers／lines+markers，保原线点能力，边界见§3.3.2。标题仅开放表达，不裁选mode；原一次审核核标题／图注与真实数组／角色／基准／窗口一致。 | _title_claims_series_comparison／_title_claims_rate／_metric_names_claim_rate／时间标题分支退出方法决定权；真实类型、有限性、系列数、重复分组聚合、坏基准、SHA及正式图来源继续核；Registry、回执、元信息、reader与独有样式断言同包迁。 |
| 角色／日期／证据范围 | 列名、粒度、主题与日期候选只作提示。方法资格来自真实类型、实际使用列与参数、原方法证明及有效字段含义／原卡；现有固定二元方法证明的边界保持。数据日期列的可解析观测范围与实际分析窗口分别表示，不能把首个date/time命中写成已执行范围。 | column_semantics→chart_contract／visualization／data_clean／data_features／auto_insight／data_understand及真实native／method_parameters共同核；evidence_statistics缺实际窗口时保未核，现有payload.time_scope仅写真实参数／过滤／结果可证范围，各日期观测用已有观察元信息保完整来源、有效／排除数。 漏斗步骤文字中的收入／cost等词不授或撤数学资格；真实计数仍核有限、非负整数和非全零，计数与金额混用的开放意义随原问、真实图值／证据交原一次chart_presentation，不添词表、确认或审核调用。 |
| 确认与检索／压缩 | 确认保原决策类别、具体缺失值、受影响操作、来源／scope、有效卡与预算；不按提问散文取消真实业务确认。历史准确提议目标优先供料，漏词／排序／容量不足不证明目标不存在或业务不明。摘要不因任意数字或工具名命中被认定完整。 | decision→policy→runtime／service／预算、_referenced_prior_requests→_prior_business／_fit_business_rows／_history_projection→C14枚举、_rewrite_candidates→snapshot／runtime、compact及持久归档共迁；独立合法项不被无关候选超限一起取消，不新增摘要审核调用。 |
| 只读规则及索引 | significance_alpha属现有受控配置的有限key规范化，中文稳定key本身不是开放语义错误；保默认／全局／对象／会话真实值、优先级、出处SHA及历史原件，坏值／未知不回默认。核心许可／方法／数值／AA正确性之后规范，不增前置门禁或双协议。自由规则仍沿原语义链；USER_CORRECTION只标实际用户具名修订。 | ProjectRules／rule_context／rule_catalog／answer_references／审核／AA及规则见证；EvidenceStore／history索引／retrieval／management同步无权投影，不恢复规则写管理／自动长期记忆；推测domain不排他隐藏相关材料，英文检索元信息与Registry同源。 |
| 自然呈现与宿主正式组成 | 先复用content.text／runs／literal_references、产品引用与原一次审核。真实product节点只选引用，不能直接写表头／必要限制，故按§3.3.2最小增加同次终稿presentation槽输入：模型只表达准确位置的文字，宿主仍填真实表格／值／单位／方法／源版／证据／状态，不重交模型重证／抄写。 | RequestFrame／终稿／B／repair／Service／Renderer各表、scope／gap／method／限制／HYP／REC、create_chart.title与图注、正式保存与history／public_messages／workbench／report全链；遗漏／拒绝槽不删必答事实或限制，沿原审核记录表达缺口。异常可暂中文，无整站i18n前置。 |
| quality_judge／golden v2 | system与absolute／pairwise聚焦数据分析评审角色、原问／有效上下文和同一软维度／证据／方法标准，去中文对象限定而不列语言清单；同义语言变化不自动加减分。每个请求维度机械核返回类型、完整结束、唯一JSON、整数1—5或better／same／worse；合法大小写正规化可保，未知不能补same、坏分不能补3或clamp成有效分。 | soft.absolute／pairwise每维度沿现有测量结果记checked或not_evaluated及原因；有效维度保原分，缺失／非法／截断与传输不可用留原件，不重试或加judge调用。golden evaluate_answer／CLI／摘要／报告／当前测试直切同v2形状，软分不授生产发布、事实或原96验收权。 |

quality_judge._SYSTEM目标文案为：“你是一位数据分析评审。根据业务问题、用户原话、有效上下文、提供的证据及评分维度评价最终答复；准确区分数值、单位、方法、适用边界与证据强度。只返回规定的JSON。”absolute／pairwise及原rubric去中文专属对象限制，维度／权重不变，不列语言清单、不自动翻译。MAIN_AGENT_ROLE、C14说明、B与live_review.INSTRUCTIONS同样聚焦本职分析／证据／工具职责。_VERDICT_ALIASES若仅维持非合同补答则随默认same／补3／clamp退出；未知维度未评估，无新调用／重试，原一次审核只处理开放表达和未决义务。

### 3.3.2 自然呈现、显式scatter样式及历史原件的具体合同（最新裁决）

**现有落点与最小必要增量。** turns.terminal_tool_definition已有content.text／runs／literal_references／text_units／position及products／content.product；product节点oneOf明确排斥文字。turns._prepare_terminal_draft按真实admissions／owners选择默认产品；Renderer._table、_period_heading、_scope_caption、claim_text、hypothesis_text、_public_gap_details及body共同限制仍有固定中文。因此正文自由文本不能替换这些必答产品的表头／方法／限制，删宿主产品再让模型抄表也不成立。保事实属主，只补文字位置，不新建语言层、翻译层或每产品调用。

| 合同位置 | 最小替代合同与边界 | 同包消费者与正反见证 |
| --- | --- | --- |
| 同次RequestFrame的准确文字位置 | 在现有view_json提供presentation_slots，由宿主按本次真实组成生成；每位置含slot、owner（现有kind／ref或requirement id）、path、原文字及role；可改写role仅heading／column_label／caption／limitation／status_text。path以原产品result_path／字段key等原事实位置定位，不以渲染行列序号定位；模型只回本次slot，不能指定任意路径或改事实单元格。涵盖产品及共有scope／限制／真实缺口，沿同一frame身份与完整性校验，不重复来源证明或持久化偏好。 | runtime／RequestFrame供料、snapshots／产品槽、turns默认成员选择、Renderer.bind_products／合并表头／共同限制及状态块。未选标签不取消included_by_default或原问义务；跨frame／错slot／重复冲突／已撤产品的文字不得写入别处。 |
| 同次可选产品／晚加入与合并 | 实际frame内全部已admitted且可选的product_slots均同时供必要文字槽，不仅默认产品；模型可在同次submit_answer选择非默认product并提交其presentation，无“先选→prepare→再终稿”。槽身份基于准确owner／原事实位置／role，不能用选择集合、合并表序号或最终列号命名。共有scope／限制按原事实位置保owner关系，组表合并只是投影，不改变槽绑定；不同owner文字有冲突时分别保留，不任取另一产品文字。 | runtime／RequestFrame可选产品供料、turns products／content.product与presentation同次编译、Service真实成员选择、Renderer.bind_products／_flush_claims／共同限制及trace。晚加入产品有真实新回执时沿后续正常frame重建视图，不加预登记；撤出后不消费其槽，不得扩大已公开集合。核默认A＋同次选择B、B加入／撤出、同名表头不同事实、共同scope增减与行列重排，A默认必答和原数组保持，B文字不串A。容量不足沿原材料缺口与独立项政策，B／repair沿原预算及准确frame／失败槽恢复，无新增握手／调用／强制多轮。 |
| submit_answer可选presentation | 顶层可选数组presentation，每项{slot, text}或{slot, runs}，text可复用literal_references／text_units，沿原互斥与引用编译；缺省空数组。沿原单节点12000字及展开后256节点额度，文字槽与原段共同计数，不另开额度或必填登记。product节点仍仅选引用；presentation不选产品、不授权，不改scope／unit／value／数组／source／方法／状态，也不替换须保留的原字段名、用户标签、路径和ID。 | terminal_tool_definition真实SDK／固定作者、_terminal_arguments／_prepare_terminal_draft、answer_references.compile_runs／compile_literal_references／expand_reference_tables、PreparedDraft／Service组成。宿主插值引用数值并输出整张表，不要求模型重抄表格、逐行选择或再证明已核值；句中数量沿原绑定。错数量／单位／身份按原边界拒，独立有效产品保留。 |
| 开放文字、一次审核与必要事实 | 现有content写产品前后说明／解释／条件建议，图标题复用create_chart.title；槽只覆盖这些位置无法承载的表头／图注／scope／方法／限制／状态文字。先编译引用，再将槽作为绑定准确owner的原段交原一次review；数量／来源仍由宿主核。未提交或拒绝的槽保宿主原文字及全部必要事实／限制；明确表达要求未满足时沿既有审核／缺口状态如实交代，不静默签完整。 | live_review实际供料／数量绑定、Service原段决定／义务结算、Renderer相应位置／trace、HYP／REC与缺口消费者。英文表头／必要限制可与正文一致；“未验证”改“已验证”、漏停止条件、表头偷换分母可拒，数据表完整且事实等级不被文字改掉。无新审核、模型重试、强制多轮或配置模式。 |
| 原执行数据的宿主只读位置（既有product_presentation内部增量） | program_output沿operation_effects与原sandbox实际inputs／input_projections／input_views／输出声明／result_data／回执证明原执行，不能升级专业业务方法。任意程序输出仅以全部实际输入字段／原行的records最坏上界证明披露；逐源字段／父字段映射、各scope相交及scope内并集保原时刻空档，不从代码、key、kind或标量外形猜更窄依赖／aggregate。上界不足是技术未证明，不改原读算许可；input_views字段、行数和范围说明各按自己的metadata路径核，输出可交付不授整件输入元信息。 | 宿主从原产品／receipt／result与产品SHA、准确path、序列化内容SHA生成readonly的execution_data位置，复用原一次constraint/product_presentation。主模型／B／repair无可写槽，Service拒自报role或替换／拼接，review只回accept／gap不回抄数据；数字只是原执行引文，不授quantity、单位、方法或新执行权。原问覆盖沿同次实际接受成员核，不从全部outputs新造必答门。拒绝／不可用不fallback raw；原全数据私有留存。此原件不套12000作者散文上限，仍受原snapshot整体及真实模型容量／预算，超限不截尾、不分批加审。同份当前规则原文／层级／SHA、C14与准确产品原件、原已显示路径及接受决定才可失败保留；同AA正文／trace冷读导出，不重执行／临时审核／改旧AA v4字节。 |
| B／repair／准确改写／累计readback | 普通终稿与B各在本次frame一次提交presentation，B不超原恢复预算；repair只补已有具名失败文字段／槽，不能扩大产品或改偏好。准确改写及累计readback沿原正式成员构建位置，无重算。现行source_answers是歧义候选，不冒累计成员选择；沿计划既定readback合同处理累计。失败不让LLM重抄全表作回退。 | turns原卡／终稿恢复／replacements、runtime／continuation_view／answer_source、Service／原段审核／保存。过期slot、跨原答槽拒；有效修补不重复表值／效果，累计不凭候选列表扩范围；取消／审核拒绝／保存失败均不产生语言状态。 |
| 生效／持久与原风格事务 | 文字在本次正式组成经原一次审核后形成同一AA原文；取消或save失败沿原提交原子性保旧AA，repair／B不增语言偏好。原受众register_rewrite_style在prepare_terminal_draft内、review前save；terminal_state_transaction仅对prepare／持久异常回滚。本轮不将其改成AA后生效，也不重设计审核拒绝／取消政策。 | Service._compose／Renderer.add_product、runtime保存、analysis_state及history CAS／rewind／undo，保87452015三处修复。原呈现提议留submission_trace，产品／限制／状态的最终文字与准确成员、区间留已有body／render_trace，不新增可选正式成员或AA必需字段，维持answer_bindings.v4。保存后刷新／冷热／导出读同AA，不翻译／重渲染／重算。 |
| create_chart的scatter_mode | 现签名无mode；显式多y以标题选lines+markers，默认两数值列固定markers，其他参数不能表示该选择。原函数原位加scatter_mode: str="markers"，SDK enum=["markers","lines+markers"]。scatter显式x／y、单／多y、color分组及默认两列均用此值；lines+markers按原观测顺序连点，不排序／补值／聚合或制造拟合证明。非scatter只接受缺省／markers（无效果），非默认及未知／空值在读源／写图前报参数错误；line原固有lines+markers不受其控制。 | Registry schema／tool_search、chart_input_arguments／input_fields／declare、chart_contract.validate_chart_request、SDK直接调用／逐次守卫、create_chart全部scatter分支、回执method_parameters、元信息有效scatter_mode与figure.data[*].mode、_save_chart、native.resolve_artifact／chart_binding.presentation／原chart_presentation审核、snapshot／AA／Renderer／get_chart_entries／report嵌入及冷下载。参数与trace不一致不得取得正式图资格，不给scatter伪造_count_chart_matches现有仅比较图的覆盖结算。 |
| scatter独有验收 | 同一有序x=[2,1,3]、y1=[20,10,30]、y2=[4,2,6]分别省略／显式markers／lines+markers，只改中文／Actual profit／实际拟合标题，不得改数组与模式。保各组真实x／y、缺值、color含缺失类别、单／多y／默认两列、选轴成对要求、result_ref实际／拟合多系列的线点能力与数组SHA。 | 迁原chart_semantics／chart_contract／curve_fitting／M03及图reader独有断言；非法、非scatter非默认、非数值／非有限、错证据／错窗／伪figure／坏SHA仍拒，失败无新增图文件。HTML／PNG／回执／元信息／AA／下载同一有效模式，无纯lines新模式或标题词表替身。 |

**图文件内部文字的最小合同（同包待实施／待验）。** 原P4-03／P4-10／P5-17同时迁以下真实生产位置：create_chart的heatmap分支从correlation_audit生成Pearson／共同有限观测／未知系数／非因果预测说明；其观测末段从observation_audit生成每列有限／缺失／转换失败／非有限数及completion_gap；_aggregation_hover_text生成有效数／聚合方法并赋trace.text／hovertemplate；未知聚合分支生成“未知不是0”及未知组有效数；_save_chart按purpose生成探索／计算绑定证据等级注解，随后同时保存figure元信息、HTML和静态PNG。原数值／数组／scope／实际方法／证据说明及必要限制都必须保留。

现有title仅能表述标题，AA外层presentation不能改先前已保存figure.annotations／trace.text／HTML／PNG；原create_chart在同一次调用原位增加可选chart_text对象（缺省None，正规化为空对象），与scatter_mode一同迁SDK／真实签名。它是模型给本次图的稀疏自然文字，不是语言枚举／偏好或第二图生成器；不接收插值模板、任意figure路径、完整hovertemplate或由模型提供的统计值。必须同包迁Registry／SDK、create_chart／_aggregation_hover_text／_save_chart、回执／元信息figure及SHA、native.resolve_artifact／chart_binding／chart_presentation、Service、get_chart_entries、report._validated_chart_entries／_html_from_markdown、web.blueprints.artifacts.serve_file及HTML／PNG冷下载；公开输出与持久原件保同一事实。

chart_text仅允许当前宿主固定文字的以下稳定key，所有值为非空字符串、沿原文字转义与容量边界；未知key、非字符串或显式空值在实际读取／写图前给具名参数错误，省略的key保原完整说明：valid_observations_label、pairwise_count_label、finite_label、source_rows_label、missing_label、conversion_failure_label、nonfinite_label、aggregation_label、observed_scope_label、pairwise_scope_note、missing_policy_note、incomplete_scope_note、noncausal_note、unknown_coefficient_note、unknown_not_zero_note、unknown_groups_label、known_group_counts_note、exploratory_note、result_bound_note、value_axis_label、normalized_axis_label、index100_axis_label。它们只替换对应标签／说明；每类只在真实分支存在时消费，不为填文字制造新的分析或图。

宿主仍从correlation_audit／observation_audit／aggregation_audit及真实purpose插入全部实际数值、原行列／分组名、Pearson／聚合方法标识、原单位、尺度／基准、scope、completion_gap状态及证据等级。模型不得经chart_text改数值／数组、单位、方法、scope／source、字段身份或publication_level；不能省略未知不等于0、成对样本／排除、非因果／预测限制及探索等级等原必需信息。文字只是开放提议，实际figure中的title／axis／annotations／trace.text／hover文字、原必要说明与对应宿主事实一起交原一次chart_presentation审核；存在output_limits时，字段／窗／粒度的机械证明不能提前授开放图文字的公开资格：原图继续供同次审核选用，公开工具事件、当前卡片、清单及直接格式下载等沿原审核后实际接受的准确AA成员；不得先公开图内文字再由终稿审核补认，也不增加一次图审核。错误数字沿原数量证明拒绝，抬升证据、偷换方法或删限制不得获得正式图资格。未通过时保真实图原件及准确失败／缺口，不能追加一次翻译／审核或把坏文字改成默认后伪称已通过。

create_chart按本次真实chart_text及数据只生成并保存一次原图，_aggregation_hover_text／各注解分支／_save_chart共用已校验文字与宿主值，动态hover变量仍由宿主建立。有效chart_text进入原method_parameters及图元信息，figure／HTML／PNG的实际文字与SHA按同一原件校核，不能只保存metadata而未改图片。核Registry schema／参数正规化／input_fields、直接SDK及逐次守卫、native.resolve_artifact／chart_binding／chart_presentation、Service／AA图引用、get_chart_entries、report._validated_chart_entries／_html_from_markdown、web.blueprints.artifacts.serve_file和冷下载。新文字不在发布后另写／替换同一图，旧AA及旧图原字节保持；本轮只改正文／外层图注不默认重画旧图，用户确实要求新图时沿原正常工具与权限、准确原产品引用生成新产物，不重算已有统计或原地改旧答。

在原图见证中增加chart_text省略、稀疏提供中英文／其他自然表达、错误／空key及越权改事实反例；分别观察相关图、聚合／未知组、观测损失及探索／正式图内注解和hover的真实内容。改文字不得改变独立预存的数组、实际scope／方法／计数、等级或旧字节，错文字不能借外层caption签通过；全部HTML／真实PNG及报告／冷读仍须各自有实际证据。

独有验收回原图程序及同会话浏览器下载：分别核raw／normalize／index100、多系列、heatmap成对缺失、聚合未知／已知组、探索／正式证据等级；预存独立数组、实际scope／方法、有效／排除数和必需限制，观察图内注解／hover、HTML与实际下载PNG，再核报告MD／HTML／PDF中同一正式图及冷读身份／SHA。错figure／SHA、缺必要说明、把未知当0、探索冒正式、静态PNG首次失败、保存失败／迟到各保真实失败或缺口，不只查AA外层caption或把元信息存在记图片通过。空标题不使本次实际选用的新图退出原一次chart_presentation审核，注解、hover及真实图元仍须随原图供料；审核状态标题不改写实际图标题。chart_text／scatter_mode及AA文字槽的实施、静态迁核与运行状态以唯一计划原行为准；合同明确不等于职责或行为已闭合，原任务与§5.2出口不减，不增加独立审批门。

报告工具的开放title沿原一次审核作为准确constraint片段处理：宿主从同请求已核派发／deferred结果取原title与参数／结果身份，不让终稿或review回抄／更换标题。会话与current_answer沿现有可靠保存后的导出链，原标题binding和report_source直接进入原review_view，不能占用hypothesis的execution_context_ref；conversation给同原绑定的公共消息与源身份，current_answer明确消费实际rendered_candidate。公共材料只作本次内部审核供料，AA trace保其来源摘要及准确标题决定，不重复装入整段旧历史；拒绝、不可用或容量不足不落盘另一个默认标题，保分析原件及具名未交付。会话仍绑定工具调用前已持久化的公开历史前缀与原图文件／SHA，不把终稿后新增消息／图混入原快照；current_answer仍绑定唯一保存原答。原格式、PDF真实降级、原文件／回执核验和HTTP用户主动历史下载保留；后者沿原独立存储reader，不新增模型或C14。B／repair及失败保留仅在同规则、披露材料、原工具title身份与同拟公开组成下复用已接受决定，否则保未核，不补一次审核或重写旧AA。

**旧AA原件、当前复用资格与版本边界。** read_answer先限定会话analyses目录与.json，再由_parse_accepted_answer核原文件SHA、session_id／answer_id、schema与正文SHA。当前仅一个SCHEMA比较，本轮保v4，不增加额外v4／v5 reader任务；不得补旧字段或再渲染。CanonicalAnswerOrigins.open／answer_source原答成员与runtime选中baseline沿原件及render_trace取准确正式成员；_verify_answer_sources／规则原件／产品proof另核当前复用资格，历史只读不证明新请求可复用过期源或获得旧许可。 完整source_snapshot作为私有证据原件保原路径／原字节／SHA，不因可读历史或C14.files准确路径自动成为正式公开成员或新的原始数据输入。通用raw读取、目录清单和直接下载不得代替answer_refs／render_trace的正式成员资格，也不得返回投影却沿用原文件SHA声称原字节；准确原答沿既有view=accepted_answer／source_page分别绑定私有原件SHA与公开view_sha256。 视图成员依原render_trace与host_bindings的准确路径：整项正式产品／整量保完整值，表或系列的单叶及表达式只携已保留的实际操作数，不据支撑claim身份公开其余未选值；表达式沿原proof.bindings恢复，不丢必要原操作数，也不按数值相等或正文词面扩成员。旧已存page／AA原件保持为数据，新读取视图按本轮准确正式组成计算view_sha，不由历史过宽页面恢复完整产品或执行资格。read_answer保内部完整核验，正文、正式成员、方法／证据详情及原MD／HTML／PDF等合法交付仍沿准确AA原引用；隐去复合快照链接不等于EVD-03/06闭合。 export_data工作目标沿原合法项目／数据目录及原会话output角色解析，逐次守卫与真实写入消费同一目标；不能把会话证明／答复／图／历史或已登记产物及原export_uuid不可变下载副本当可覆盖工作文件。丢登记不解除原不可变存储角色或授公开下载权；合法未登记工作副本继续可覆盖，真实数据／格式及披露政策不变，此为原件存储职责而非新增业务ACL／模型审批。原tool_outputs完整证明与transcripts规范压缩原件沿私有存储角色保原字节；通用公开下载／清单或旧登记标签不能把其中未选产品、内部请求和研究内容升为正式成员。用户证据查看与公开历史导出沿原准确答复及公开历史组成，内部获准原件读取／压缩恢复保原职责； file_page／catalog的file_binding仅认证实际字节或目录快照，不因data_identities为空而绕过已有披露约束，不能据此公开整件复合证明或transcript；原内部读取许可与真实结果仍保。新旧目录资格沿相同当前可读角色核，旧目录中的私有AA路径不由同SHA复活；普通文件的实际原回执／源版／SHA与字段／行范围仍沿原来源和产品属主核，不以文件名或业务词猜。独立合法项目文件、源文件、工作副本与无约束研究原件的交付继续各核原真实依据。 用户查看正式证据沿准确reply_id定位唯一原AA、核原正文与SHA，再由既有build_view给实际正式成员与准确操作数；Web折叠详情与冷历史同一视图，不以当前源失效追溯改写旧正文，也不由可查看恢复当前复用／执行资格。暖冷UI须以同一正式正文为准，同组终稿前文字不能拼接进已接受正文；缺原件、坏SHA、歧义或错目标具名局部拒绝，私有原件本身保持。 Web进度摘要不得顺带返回完整AnalysisState／研究goal副本；验收程序所需私有宿主状态从其隔离证据目录按原字节和摘要读取，不能以供给oracle为由扩大产品披露。analysis_flow原件的准确保存效果、原件合法查看及正式证据详情分别核原属主；只隐藏列表不足，直接下载与路径别名及丢登记也须守相同披露边界。研究独立原件无披露约束或能证明整件有权时保合法查阅，有output_limits而开放备注无字段／窗／粒度证明时不因登记或同会话公开全文，正式部分沿原一次审核及原证据详情属主。

正式结果的完整执行实参不因同一claim／回执／SHA而全部公开；程序、自由过滤表达式及其中数据常量、purpose、scope／limitations／derivation开放文字均须按实际拟公开内容及原一次审核保留段核定，不以参数类型或键名黑名单猜披露资格。完整实参／程序／实际输入／结果和证明仍留原host／回执，内部SDK／身份／审核供料不随公开view缩减；公开view只带准确正式整项或叶量、原生产者可证的闭合方法标识与来源版本，方法说明沿同AA原接受body区间及claim_refs绑定，不能把背景审核材料出现过等同于方法详情被接受。清洗必要数量区分原始行数、去重后阶段数、缺失删行、异常删行、最终行数和填充单元格数，沿原真实源／子版／阶段核验；转换保真实成功／失败数与缺失变化，重采样保有效／排除输入及输出桶数、实际频率和未知／真实零，不把计数种类互换。描述统计日期观测只沿原生产者真实datetime列的min／max／有效数／唯一数元信息，逐列按原output_limits核披露，并随正式产品保存；观测不是执行窗、采集截止或授权，不从通用scope JSON猜语义。产品详情仍共用原披露守卫及一次文字审核，实际允许的成员路径保存于原render_trace，准确原答选择／改写只复用原已发表成员与当前允许范围的交集，不因整项claim／effect身份或缺新限制重新展开私有详情；旧原答原字节／原body仍可读，不在冷读时重算或补方法。曲线输入依赖仍完整归原C14与_curve_points，不能统一冒充每个产品的公开字段集；完整points保原x／y／有效与排除数／weight_sum，y叶量、拟合／系数／误差、敏感性及图按实际公开角色分别证明，私有计算用的权重／成熟度不因参与计算自动成为每个输出的公开前提。必要固定方法／状态和限制保留；额外字段名、样本点数、x覆盖按原product_detail_paths逐成员核，x不是日历日期。数量与坐标分别选择，数量proof／公开source_page不旁带完整point行或未选x；表达式保其实际value_path操作数，不授新结果。全源真实行范围只作参与行包含的充分上界；直接来源曲线补原分组／成熟／有限值／零值掩码的准确物理行证明，完整点表含排除计数而保其诊断行，y／拟合／情景／图保实际纳入行，方法n／x覆盖引用全体纳入观测，字段配置只作元信息。不从x范围或第一日期列猜日历窗，不将不充分上界写成实际越界，也不因此禁止原已授权计算；相对范围保原父来源时钟，未知／空纳入不放权。完整原源的粗范围证明不足不等于源身份／字节漂移，不能清除已核的同次精确参与行批量结果；由原Workspace身份检查在真实漂移时失效缓存。批量布尔核验仅在本次守卫调用内复用，掩码不出Workspace，不建持久范围索引；源身份／字节不可核时不借旧True。多源自然日对齐沿原日期／有限值准备函数与同一timezone，实际数值按每源原始贡献时刻及真实metric_map核输出字段／范围；午夜桶标签只表日坐标，不证明原记录午夜、全天或共同连续覆盖。不同源字段不并成每源共同必需字段，None只能来自已核原日表缺席／outer关系，不由受限真值或未知来源制造；完整表须核全部真值和已核未知结构，不擅造删列／删行部分表。源总行／各原因排除统计核原完整源，有效数／日覆盖核实际有效贡献，aligned_rows／missing_aligned_dates核原对齐并集与缺席关系，不以单源coverage或min/max代签。结果与保存效果共用同次方法摘要，效果数量保原metadata角色，实际路径随原trace；精确行核验复用既有包含属主，只缓存本次布尔结果。完整来源身份保原结果及basis／来源引用可核，退出额外测量fact，不把身份原件中的数字变测量操作数；旧正式body／原件原字节仍按数据可读。预测保输入读取、最终有效历史、回测拟合训练、留出验证、未来输出和原源整体统计各自真实角色；未来表按原完整时间戳与实际date／target源字段映射核，未来输出权不授历史读取，历史诊断不借未来窗。真实有限筛样／同时间sum／时间点／步长与原train-validation分割由原准备函数保存并核；有效行不冒聚合时间点或期数，源整体缺失／排除不借有效窗公开。完整逐时观察留原结果，不重复复制到每个产品的方法摘要；精确成员行由原Workspace准备属主批量核，日期／行列表不出该核验，只有当次布尔结果复用，不建持久索引，源身份不可核不借旧True。公开详情按原product_detail_paths投影，必要固定方法／未校准／未知边界保留，不从自由scope JSON补范围。实际消费者核所用结构结果与宿主原执行摘要一致，原源观测reader不调用候选选择或polyfit；旧全结果重算reader同包删除。该摘要只证明原结果身份，方法／预测值／误差与残差正确性仍由原可信生产者和保留的独立数值oracle承担，不以同算法重跑或一个SHA签完整方法正确。贡献分解沿自己的有效观测参考日及实际两窗，必要有效记录数、窗口日数、聚合与舍入前真实百分比分母随正式产品保存，分母沿原方法实际运算保存，不从已舍入显示值反算；纯变化量不将私有分组计算依赖当公开字段，分组表保真实分组角色，单期结果核该期窗。源整体有效／排除／缺失／窗外／重叠审计不借两方法窗证明全源披露，按原源字段与完整行范围逐成员核；未获资格保必要定性缺口和完整私有原件，不公开未经核定的计数。原参数label及自由scope不代替实际方法窗，比较性说明用真实日数／比例／固定方法政策，不递归dump实参或warnings；严格计数不以布尔值冒整数。效果计数详情保原operation的metadata披露角色，逐成员仍核真实字段与完整输入行范围；数值表格本身不把操作元信息升级为aggregate，也不改变独立原生结果的原粒度。必要样本／窗口／分母／单位／排除／配置及显式要求的准确代码段仍须沿原正式文字／引用属主承接；缺精确详情记EVD-03/06未完，不能用哈希或隐藏链接签完整。主循环／并行／直接工具进度和SSE／Web、冷历史／CLI不顺带传播完整arguments。工具返回无output_limits也使用原产品投影，不直接dump原结构；Python未选输出及私有复合原件不进入临时公开产品／工具进度，实际选定结果沿终稿／原一次审核／同AA呈现，内部完整读取仍保。独立准确源文件／合法导出与无约束候选pending数据保原资格；仅登记不授命题真值。提交后导出同样只带原回执说明；有真实回执而缺公开摘要的旧消息不fallback完整私有内容，历史原件不改。规范provider消息、实际执行、C14、原件和内部审核的真实参数不裁剪。A/B实际组序由原计算保存显式group_order数组，不按持久JSON对象键序重解释第二组减第一组；真实消费对象须与原宿主结果摘要相等，原数学核验不由哈希替代。实际方法／设计／聚合枚举属必要固定政策，指标／分组身份与组值按真实aggregate字段核，单位字段身份按metadata核；私有单位／组身份不能沿默认footer旁带，独立差值／p值仍按自己的实际公开字段交付。原信息由producer ab_method_items供各层复用，默认紧凑说明不机械新增全套审计；已采用producer decoder的冻结外壳统一，但保生产者归属、必需字段及实际payload严格核。漏斗必要配置只取该次实际事件／预聚合／率列分支使用字段；原未使用参数不因此公开。步骤标签按真实事件／步骤／率列聚合角色，配置按metadata，实际比率操作数按原计数／率字段角色各核；总体比率分子／分母由原finish在同次原计算保存未舍入值，不从4位步骤显示值重算。完整率表还包含逐列有效／缺失／源计数，须同时满足其metadata与aggregate角色，不能裁掉诊断后冒原完整表；独立总体量按自己的实际成员交付。泛化scope参数／任意JSON形状的业务解释退出，比较日期及原文件片段位置各守原生产者，其他必要未知位置记缺口，不在冷读重生。时序必要方法从原日期／数值选择、有效观测覆盖与真实联合排除来，不将排序观测序号改日轴；实际日期窗口成员须核真实日期字段，整源诊断按metadata及完整原源范围核，不能借允许的纯数值产品。因素关联沿原方法回执参数、状态、真实筛样及有限特征原因码投影，原单位／时间列不冒聚类或相关校正；估计／VIF、源审计、单位与时间诊断、未估计特征按实际公开角色分别核，私有计算用的辅助列不因参与读取自动阻断合法系数／样本主量，也不旁带公开。完整原自由缺口保原件，公开必要定性缺口与获准准确原因／数量分开，不从原scope参数整对象补齐。聚类和cohort必要方法沿各自原结果的实际配置与观察元信息，不递归公开原parameters；请求／实际簇数、源／完整特征行、逐列缺失／联合排除、用户／时间／声明事件字段、原观测日期与末月状态各核metadata及原输入字段／范围，真实聚类和去重留存结果保持原角色。聚类带数据计数从政策footer移到本次获准方法位置，原完整limitations保工具原件，正文固定边界仍保；观测日期不充授权时刻。Top N必要方法只取原生产者已核结果的实际排序列／方向、请求上限、返回列及来源／返回行数，原records产品及sort_values／head算法保持。独立observation是原来源／返回诊断，按metadata和完整原源范围核，不能因工具含records分支而借明细许可或仅返回行窗口公开整源诊断；独立返回n的原结果职责保持。各方法成员沿原metadata字段／行资格核，未核排序字段不能沿旧业务参数标题旁带；原表或标量已合格不据此获得方法全集，受限详情留准确缺口。正文、whole scalar inline及原AA只保存真正显示的路径，冷读不补原scope或当前源。原生transform的选列、排序、重命名、分组聚合、合并、透视／melt必要配置沿原生产者的真实参数解释与准确输入schema投影，claim与effect共用同一配置，完整参数及忽略备注仍保私有原件；不把参数整对象或自报方法当公开依据。配置按真实输入字段角色及metadata核原output_limits，实际emit路径才随原AA保存，whole scalar的必要方法仍不授私有整表；merge键与rename字面字段保持原工具逗号／空格语义，cross无键及self-merge两侧依赖不丢。原生派生窄证明复用同一Workspace包含属主：准确创建回执／真实父版／子表等值核后，原transform生产者给物理参与位置；select／rename／sort／filter／group／resample／pivot／melt／merge不新增持久行账本，重复索引不作行身份。curve原纳入组、forecast原有限历史mask、逐源synthesis原贡献mask、Python真实input_views及普通图完整子表上界共用此证明；未来预测日期仍是输出坐标，需真实date字段角色映射，不能当训练行；input_views端点元信息不借参与行重标。现有完整输入充分上界只核原grant绑定的准确原源行与时钟，不拿派生桶标签或别名替父源；粗证明不足保技术未知和合法计算，更细参与行仍由原方法适配，不能将其当实际越界或新ACL。正式通用effect默认仅给实际操作、对象身份与已核闭合方法标识（如transform操作枚举），不因选择保存对象就dump整份arguments或内部permission_scope；确需参数原文沿下述执行文本引用及原一次审核，原内部实参与派发身份保持。该投影不授新执行权、不改旧AA／page字节，也不新增schema／方法审核阶段／调用。
原局部repair只承接同一草案准确文字位置：原位置／角色／原文与当前产品、来源、规则及方法保持一致时，允许本token的terminal_feedback追加引起的历史摘要变化；实际SDK和终稿准入保持同一位置关联，不开放全局旧槽或跨产品换槽。原披露守卫的frame指纹仅在同一次资格投影／参与行批量reader内复用，新调用、源版及提交仍重新核验。公开方法详情状态按实际正式整项／准确叶或表达式操作数、原producer必要方法成员与已接受正文路径判断；完整、缺必要成员、历史不可证和不适用分别表达，不把私有原件全集当默认必公开内容，不在冷读时重算或改旧AA。

项目工作文件的应用内下载须沿原session与准确来源／工具回执定位，不以裸项目路径、当前浏览器会话、进程active_project、同名／同字节或“未找到某轮回执”补公开权。现有files原路径／SHA、原C14 sources及完整文件读取范围核原选定文件；准确read_file只交付已核完整原页，list_files元数据本身不授内容权，需同原许可明确全文件读取且不绕页／方法附加限制；load_data／reload_data沿原input_file及实际输入效果核原对象。生成工作副本沿该session准确export_data回执的实际destination、真实输入／output_scope、当前字节与原不可变artifact_path／SHA核，不用另一个相同内容来源代替；未选或披露不合格、覆盖／缺原件／坏SHA／关系未知即拒此交付，不回退generic raw。正式产物默认仍用已登记session不可变副本及原AA组成链接，历史正式成员不因当前源变化而改写。原文件路由／工具公开摘要与CLI／Web／SSE／冷热读者同迁准确session_id／receipt_id引用，SID只定位原属主；发送已核过的同份字节，不在核后重新打开可变路径。保无额外披露限制的准确原始来源二进制／CSV及工作副本合法交付，不禁止export_destination实际写入、不裁剪导出原表、不扫描全部会话、不新增schema／sidecar／索引／审批或独立通用文件浏览产品；用户OS查看自己的文件不由该HTTP边界裁决。 公开artifact清单不得将未知type当默认公开类；原报告下载角色只承接真实reports目录与MD／HTML／PDF生产格式，不能靠给研究原件重标报告type获得资格。报告的来源附录按准确正式产品、原量绑定及已接受段的evidence_refs取必要原回执，不遍历source_snapshot全部私有claim／effect；完整私有证据原件与正式可见详情分别保留。



必要方法详情沿原facts／workspace的实际数量构固定行表，清洗／转换／重采样详情按准确成员路径复用原output_limits字段／粒度／行范围核定；运行态路径映射只定位同一effect的呈现成员，不另建事实、权限、持久索引或计数系统。完整输入作为实际范围上界时仍核同源身份及真实记录包含，不能以原允许读窗替代实际结果范围。固定、机械可定的默认状态／类型适配／未知限制不额外审核；实际异常等开放默认文字以同一owner／path／role进入既有presentation和原一次审核，模型替换同槽时不再重复提交原默认段。默认文字含未绑定数量或超原容量则保准确缺口，不猜绑、不截断；省略／拒绝／不可用时不fallback该开放字串，实际数量／状态／必要限制及原件保持。自动转换未应用列可保真实登记状态，具体开放原因须同次选用并审核；不能以整段原reason旁带解释。重采样实际默认频率与M／Y／Q适配、默认实际聚合映射由原工具同次写入原resample_audit，工作区原核验属主按相同真实源／参数重核；输出桶数另核实际子表，不拿桶数充输入样本数。正式整表随原产品保存准确方法／计数元信息，Renderer只插入该原值，不猜默认、不再读取Workspace或要求用户另选伴随审计产品；完整成员范围含实际日期与聚合字段，沿原output_limits核。旧AA与原回执字节不改。

准确执行文本沿现有answer_references增量增加execution_text角色，复用普通runs.ref、原一次开放内容审核与既有host_bindings／render_trace，不扩展用户原话、标签或数量角色。宿主仅从当前可用产品的准确持久派发原件生成有限参数字符串引用，绑定真实产品种类／ID、参数路径、session／receipt、原派发路径／SHA及实际结果身份；原件缺失、不匹配或无成功产品不提供引用，不遍历整个host建字符串库。引用权威仅为“该次记录中的该参数原文”，不证明逐分支执行、算法正确、方法前提、单位、结果或完成；数字不进入quantity／expression／百分比／用户确认或权限。编译从该宿主来源取完整原文，以能容纳原反引号的惰性代码块保字符，Web及原格式导出转义，不执行文字。模型不重抄原文或自报路径／hash，公开目录仅给可选位置；准确私有绑定保来源、原字面及Unicode跨度。

选择引用仍提交实际拟公开开放内容，原一次review读取真实渲染文字与source-only角色，按原问、披露限制及全篇义务接受／纠偏／拒绝；准确引文不豁免语义审核、不自动选择整claim／effect、不公开其他参数、输出或proof。机械依赖保真实product关系，不能伪造成事实evidence_refs；必要n／窗口／分母／单位／排除／配置仍须按原生产者及正式文字承接，代码引用可选不使EVD-03/06自动完整。正常／B／repair／取消／容量及保存失败沿原事务和额度；当前复用另核准确原产品与执行原件，冷历史仅从已接受正文／绑定恢复原文，不由旧参数dump反推接受、不重新审核／执行或补旧字段。AA v4的现有body／host_bindings／render_trace承载该引用增量，旧AA／proof／page原字节保留；公开视图与原格式导出保实际接受文字，私有原件SHA与view_sha不混用。

全部读取消费者包括session.public_messages._validate_reply_reference／read_accepted_reply／accepted_chart_artifacts／public_messages／assistant_replies、history展开／冷热、renderer.accepted_render_rows／rendered_product_refs、CanonicalAnswerOrigins／answer_source／runtime baseline、report._conversation_source／export_conversation／export_session_history／export_assistant_reply／_publication_appendix、review_context／rule_context的规则原件SHA核验以及workbench／Web／CLI／SSE／下载。正例为现有v4原问／原文／正式成员／原规则SHA在新运行下准确冷读与原格式导出，改写生成新AA且零重算；负例保越界、错会话／身份、坏文件／正文SHA、未知版本、非正式成员、失效源／错规则原件分别拒绝，不以历史只读放行执行。其他独立必需结构以后若确需新AA版本，须先证明现有字段不能承载并迁全writer与上述reader；当前reader按受支持历史数据版本核原身份／SHA，不调用旧运行作者／许可／wrapper，不仅改SCHEMA常量使旧答失效。

原一次开放审核须收到本请求已核C14的完整output_limits与真实source_ref→数据集／版／原字段父映射；复用本次publication_output_scope的同份结果，经现有review_context送入Service和实际review_view，当前材料不混入prior_context消歧。该材料只有原许可出处及披露约束，不含数据内容或另一份有效许可状态；审稿不能重新授权、扩大字段／窗口／粒度，允许且无附加限制与无记录／未决／拒绝保持区分，不为纯咨询强制C14或增加审核。相同产品集合下材料变化仍使旧Service失效，提交与失败保留按同份原件／来源映射核；旧段落不能借保留路径跨披露边界，一次预算不重开。内部AA原review_context保同份材料而公开视图不带出，历史正式正文／原字节不重审、不改写。

原typed引用须区分完整产品与实际量／坐标成员：父项已获披露可沿原资格，否则按本次真实生产者的准确result_path、字段、窗口和粒度核更细成员；无证明保技术缺口，不借非空路径跳过output_limits。直接多源日值沿各源原有限贡献时刻核，预测点沿原未来时间核，曲线y与显式x坐标按实际公开组成核；不由私有输入依赖推定公开字段，不把一叶选择成整表，不裁剪或改写原完整结果。有限资格集合只归本次原引用目录和编译／审核修订／保留围栏，不是新来源／权限索引，冻结绑定保该集合摘要；partial中的真实有限值与未知／完成缺口分责，必要方法详情仍需随正式成员交付，单个数字不签EVD完整。历史原AA／proof字节与正式正文作为原数据保持，准确冷读只沿原实际保留路径，不临时重算或授新执行权。

准确单叶的方法块复用原limitation／scope_claims，非完整claim。原trace增量scope_bindings绑定同AA已接受值段的part_id及已核claim_id／path／kind（表达式取真实操作数），只将实际发出的详情单元格路径记入product_detail_paths；准许集合和检查过的集合不等于已显示集合。读者核原body区间、值段关联与原事实路径，工作台普通解释无需conditional_action，按已接受typed值段及原方法关联进入现有结论区；既有workbench_answers缓存只投影实际引用成员，不授父产品或执行权，旧缓存缺投影时按准确原答重建。工作台不按父ID串另一叶的方法；公开view只为这类准确关联给必要part定位，不展开私有父表或改旧页数据。预测单个未来值可带真实模型使用的历史n／训练留出／未校准方法，但历史和未来日期各核本身披露角色，不把未来范围给历史统计授资格；多源单日和曲线单点须由各自贡献选择属主提供真实n／范围，不能直接套整次_scope_caption。多源原求和生产者在原结果按实际对齐位置／源保存该日有效贡献数、原始贡献时刻边界与实际字段；只给原日表产品必要元信息，不复制到所有摘要。边界仅为观察包络，不证明中间连续或全天覆盖；披露仍核原实际贡献行及本源字段。不同日的n／范围分别落原limitation段，读者按准确成员取本段，不借全源计数、另一源日标签或拒绝数值造None。曲线原points的typed y／x方法引用只取准确点：n_observed是该点原纳入数，不用全曲线effective_n代替；y／x／权重合计与成熟、零值、坏值排除计数按实际输出角色分别映射原字段，纳入行与诊断行仍由原curve_publication_positions核。真实coordinate保既有与y量相同的[index,y]路径，由kind定位同点x，方法段身份亦含kind；不新造[index,x]目录。只引坐标不顺带取y样本；必要加权／成熟／未知限制保留，受限详情具名，不能把私有计算辅助列整体变成y的公开前提。曲线独立标量的原point方法随同原target保留；原产品选择及行内数量绑定都交付本点方法，行内claim不复活整套潜在路径，原host_binding连接已接受值段及方法，工作台同读该准确原段；整项／标量详情只登记实际渲染路径，原数值合并展示仍保。共享正文束只在原回执／来源／方法与准确原单元格绑定成立时映射实际已显示的对应详情，并与该产品准许集合相交，不因同值、候选资格或父项存在补登记。曲线带真实x范围值的限制留本产品正文，不挪入仅固定政策的共享footer；共同/独有限制探测不授详情，实际输出原范围时才给该准确产品／同proof正文束登记。预测／贡献／多源claim同样按实际发出的固定方法、原数值／范围单元格记路径，未显示的潜在逐日元信息或未展开原对象不冒已交付。描述统计日期详情按实际显示的原类型化列对象记录，n／sum标量原同proof共享正文仅映射该正文确已显示且各自有权的日期成员；全部claim不再将准许集合直接当成已发表集合，effect也按原真实呈现属主记录确实存在的叶字段：清洗row_audit各阶段、missing_handling逐列计数与filled／remaining，转换实际计数／类型／列及skip实际列，重采样计数／真实频率／聚合／桶数、多源原方法。原分组范围仅沿已有字段／metadata证明核一次再授其闭合字段，不将含自由reason的整行或逻辑totals当作原件路径；开放原因原文与同次接受替换仍读原正文／trace，不因计数可见展开原私有对象。claim／effect均不再以候选集合冒实际显示集合。内部curve_point和synthesis_contributions也须同包经过原严格快照合同：只收本次原工具、原basis位置及闭合真实字段，前者y与原标量一致，后者按原对齐位置／非None来源绑定日／字段／n与时刻文本；不开放任意target属性，不靠模型瘦target掩盖冻结前拒绝。快照只核形状／身份／内部完整性，原生产者仍核真实原点／计数／时区／贡献时刻，源范围仍原逐次守卫；不在此重算或猜新范围。文字仍走同次可选presentation与原一次审核，固定事实／限制不由文字改写；保留时原方法段与已接受呈现决定按同份范围／真实路径复制，不读取时重生成。有限量成员可独立保留而不登记父产品，缺必要详情继续具名，原AA v4外层及历史原件字节不变。

### 3.4 逐项退出、保留与替代（完整用户链）

| 需退出的语义决定／当前符号 | 保留职责 | 替代与必须同时迁移的消费者 | 完成反证与用户链判据 |
| --- | --- | --- | --- |
| 来源“备用／只用／禁读／更正”句式裁决：_source_operation_forbidden、_analysis_source_excluded、_positive_source_clause及request_language.operation_segments／affirmative_operation／affirmative_directive | 票据／别名准确身份、真实原文出处、显式来源限制执行 | 原一次C14 sources＋有效具名修订；uploads、Registry／Loop、local_analysis_permission、source_archives、业务登记／换源共读，不再逐动作重读中文裁权 | 等价语序／否定／修订不改变同义范围；备用B零读取，错票／跨会话／越界仍拒；输出禁止不扩大为计算禁止 |
| 以加载／命名固定句式判授权：upload_input_requested、_named_upload_alias_clauses、_positional_alias_binding、_declared_upload_set的授权用途 | 上传顺序、准确upload_id／原文件与新别名绑定、冲突／覆盖／版本防护 | selected source_ref＋实际load/reload参数及原操作回执；纯字面名称／序号定位可留作无权提示，不能决定许可或缺授权时放行 | 同／异名及位置选择正确，文件名含否定／标点仍按真实票据；加载失败保旧；不能凭相同字节换源 |
| 统计量／限制语法：_measurement_atom、_literal_measurement、_verify_source_measurements、_implicit_order_measurements、_loaded_request_measurements及续办同类解释 | 实际字段类型、统计定义、计数／均值／求和、过滤范围／方法与样本核验 | 原kind／scope结果提议＋C14 sources／工具真实参数；local许可、native、deliveries、snapshots、presentation_scope、业务／确认消费者直接接新合同 | 均数／平均值／average同义提议资格一致，非同义sum／mean仍区分；未知列／错误窗／全表冒充子范围仍失败 |
| 固定日期句式／amount推断与逐源图专线：original_comparison_windows、_comparison_chart_scope、bound_comparison_charts／preview及金额字段特例 | 原双窗／逐源义务、真实比较结果、图源／参数／SHA与正式图资格 | 现有结果scope及compare_periods实际列／窗口／result_ref；visualization、deliveries、snapshots、图元信息／AA reader共用真实产品，不保M03专用问题语法 | 原六源六图完整；合法revenue或中文列不靠amount识别，等价日期表达不漏图；错窗／邻图／伪原件仍拒 |
| 词表决定单项／累计读回：literal_measurement_anchor、validate_prior_measurement内原文统计语法、prior_measurement_demand、explicit_cumulative_readback | 准确原业务／AA／成员、当前适用性、已交付与未完成区分 | 新readback与answer_refs，迁continuation_view、answer_source、snapshots、turns／runtime、原答读取／导出 | 远距／累计／单项同一原问读正确成员，纯读回零计算；不因换词丢原数值，不以latest／全部旧缺口补范围 |
| 撤回／更正／保留句式：withdrawal_directive、_WITHDRAWAL／_PRESERVE及scope_confirmation_control的业务裁决 | 具名部分撤回、before revision、兄弟义务、真实确认、回退及前像 | 原业务typed变更＋C14／原卡有效选择；analysis_flow、execution_authorization、confirmed_scope投影、history、workbench、冷热reader直接核目标／事务 | 仅撤一项不删兄弟；失败换源／回退保正确原范围，旧卡不复活；同义修订不要求“更正：”前缀 |
| 原问词命中建立必答／呈现：_sole_difference_scope、_uncovered_measurement_spans的语义用途及local统计绑定决定必选 | 原问分母、必要结果／解释／图／H／建议及具体缺口 | typed业务结果保可结构化项，完整原问交原一次审核；presentation_scope、deliveries、requirements、snapshots、Service、B／容量／失败路径共一组成 | 附带输出不加义务，未选不能撤原要求；合法差值／其他统计／解释按原问交付，局部问题不丢独立事实 |
| 预览／H／研究备注词表禁令：preview_forbidden及execution_authorization._check_action_scope内keyword_group_state | 用户真实限制、预览行数、方法与副作用范围 | C14 operations／method_limits／parameter_limits及sources，沿真实工具合同守卫，不靠术语出现建立许可或禁令 | “不要只做预览”不等于禁预览；真实禁止预览／建模仍拒，简单合计不强建H，证据自动留存不受备注词影响 |
| 语义侧的“先确认后执行”句式与死接线：confirmation_order／necessary_scope_pending等 | 实质业务歧义原卡、逐依赖暂停、有效选择及一次恢复／预算 | 原提议／有效卡／真实执行依赖归确认属主；核实际调用，未被调用的旧helper同包删除，不因定义存在声称它在线裁决 | 用户不必说标准句；无歧义不强发范围卡，取消／跳过不放权，独立量可先交付 |
| 检索排序／名字定位被当作业务选择的用途 | 可读目录、精确引用、容量内相关材料排序 | request_language／answer_source／C14历史供料中的匹配只作候选导航；最终target来自主模型提议、原一次许可或真实多解选择 | 词面接近不授旧业务／AA权，不命中不阻断有准确引用的合法目标，预算不足明确未供料而非伪完成 |

旧v4许可只保历史原件，不迁其执行权、不为迁移后台补一次C14或重算；用户的新请求按当前协议办理。AA／快照仅在承载结构实际变化时具名升版，当前全部读者直接切换，历史仍走已有只读数据入口。

旧local_analysis_sources／local_analysis_binding／local_analysis_binding_version、业务续办measurement_binding中由这些语法生成的权威字段、旧readback语法和M03专用binding及所有运行loader／转发在消费者迁完的同包删除。实际执行source_scope、filter proof、原卡scope、来源版本、原回执及方法事实不是退休对象，迁到上表现有属主继续核。历史原件／AA原字节保留为数据，不以旧授权／旧字段恢复新请求执行。

### 3.4.1 四项遗漏的逐函数交付边界

本表以87452015源码为反向调用基线，补足§3.4的概括，不新开功能或阶段。全部是原96项内待实施内容；不能因函数只返回offset、标为measurement-only或没有直接测试，就忽略其实际决定权。相反，也不将质量测量误报为已在线裁决发布。

| 函数／原任务 | 必须退出的职责及保留边界 | 直接替代合同、属主及全部消费者 | 独立正反例／退出标准 |
| --- | --- | --- | --- |
| request_language.operation_segments／P1-04、P1-12 | 退出以连接词、标点、引号和operand分段给动作判肯定／否定的依据。返回offset本身不证明授权。原文完整性、连续定位仍由request_source_view／source_ref负责 | _source_operation_forbidden的外／内两层调用及全部local_analysis_permission读取改sources／operations／fields／row_scope与有效修订。迁完后删除此无剩余必要消费者的函数，不保“预处理”备用 | “不要只读取A，还要读取B”与“读取A和B”同一有效许可下都能真实读A／B；真禁读B零读取。文件名／引用中的“但／不要”不裁权；错出处／SHA仍拒 |
| request_language.affirmative_operation／P1-04、P1-12 | 退出按prefix和“不”尾缀裁动作极性，保真实工具类型／effect核定 | _source_operation_forbidden的role／actions两处分支直接消费上述范围合同；同包删函数及其调用，无同义新helper | 并列／转折／多重否定不再改同义许可；变成真实禁止后仍在读取前拒绝，不能以删检查裸放行 |
| request_language.affirmative_directive／P1-04、P1-12、P4-02、P4-03 | 退出否定词命中裁来源、图范围、义务、缺源及差值必答；保无权候选导航，不能复用函数名藏新parser | 迁missing_source_clauses→check_missing_source_proposal、_comparison_chart_scope→bound_comparison_charts／preview、_affirmative_clause_span→_implicit_order_measurements／_declared_business_obligations、_positive_source_clause／_named_upload_alias_clauses→upload_input_requested、_sole_difference_scope及original_analysis_clauses的导入／下游；最终由新许可、typed结果／修订、真实产品和一次审核核。无必要剩余调用即删函数；仅删除实际无必要剩余消费者的_NEGATION等专属常量 | 缺源不会因同义改写伪造成用户缺数据；图／差值／原义务不被否定词误删。逐条反向查正常、直接、失败、冷读和测试作者，不能只改来源一个调用点 |
| declared_measurements.declaration_proof／P1-15、P2-02、P4-04 | 删除“是／为／is／uses”fullmatch、固定尺度词和否定／示例词表生成response／已确认资格的职责。保规范出处、原对象／列／源版／SHA及真实数值定义 | 同一measurement_mapping属主接typed声明，直接切canonical_source_scale.v2；意义由主模型提议及原一次发布审核核，宿主不再从原文重建意义。receipt_declaration、candidate构造、service、Workspace facade及native全部直切 | “该列按0到1记比例，0.10就是10%”与等价声明同资格；引用／假设／否定、数值看似0.1、只设value_scale都不自证源尺度；错列／源／版／span拒 |
| declared_measurements.receipt_declaration、native._confirmed_curve_scale／P2-02、P4-04 | 退出receipt／读取时重新跑声明语法或把声明混作真实卡回复；保回执实际name／y_col／x_col、版、冲突及原值／方法事实 | receipt_declaration只读当前绑定声明与实际回执相等性；_confirmed_curve_scale分辨声明／真实选择／未核单位，原一次审核前不把提议升百分比事实；_measurement_candidates／source_units／facts／products／快照及全部AA reader迁同一出处和等级 | .10按fraction可显示10%但保原值及源单位未独立核定；percentage_points为0.10%，raw／unconfirmed不强换算；声明与真卡冲突、换源或旧版不可静默沿用；冷热读同等级 |
| declared_measurements.bind_receipt_declaration、Loop._record_turn_tool_result中的接线／P1-15、P2-02 | 删除成功回执触发全文重解并自动造卡／代答的桥；保成功回执与当前声明绑定、失败不写入、一次效果 | Loop沿现有curve_fitting.source_declaration／回执记录直接关联已核身份的typed声明，不调用_respond冒充用户回复。bind_receipt_declaration若无独立机械职责即删；不得留同名转发／退休入口 | 原问已明确声明不多一次卡或模型；有既存raw／skip／真实选择不被桥覆盖，失败回执不造确认、重复回执不重复记录 |
| declared_measurements.build_measurement_mapping_candidate的source_declaration分支、ConfirmationService.bind_source_declaration／P1-15、P4-04 | 删除调用declaration_proof重解原文、request＋_respond伪造确认的分支；真实必要卡的选项、成本公式、schema、范围、版本和幂等保留 | 当前typed声明由原确认属主保存origin及绑定，不进入用户卡待答／代答流程；build_measurement_mapping_candidate保真正提问的构造，service仅保必要的机械声明写入，否则删旧方法。同步runtime许可／适用性、models／policy／store／actions、Workspace._publication_measurement_candidate／publication_measurement、native._measurement_candidates及持久读者 | 真卡选择仍只恢复一次、skip／取消不放权，M06五问三卡和原公式不变。声明不能覆盖选择、不能取得执行权；暖／冷／undo／版本变更和坏存储都到真实边界 |
| visualization.create_chart的标题尺度分支／P4-03、P5-17 | 删除“首日／首个／第一／first／base…100”判index100及recovery_options强改尺度；保raw／normalize／index100实际算法、原值、元信息、格式可用性和数值负例 | 正常／直接create_chart、_save_chart及图元信息、native图资格、deliveries／snapshots、一次review供料、AA／renderer／workbench／report／导出同迁。开放标题核原一次审核，宿主核实际scale_mode及数组 | raw标题“第一季度订单金额超过100元的分布”不误拒／不改scale；真的“首日=100”却raw／normalize不得作为一致正式图发布。保index100数组、基准、零／缺失基准及原所有图模式oracle，不能只删除旧测试 |
| answer_quality.extract_material_claims／P5-28 | 退出_MATERIAL_HINTS命中即证明重要陈述完整性的用途；可保纯分句供诊断，但其未命中不等于无义务或无实质陈述 | 实质陈述范围来自原问／AA正式成员／独立场景判据，evaluate_fatal／golden evaluate_answer不再用词表覆盖分母。quality_judge维度常量不受此退出影响 | 不含关键词的必要结论仍进入检查；相同词面、否定／因果及漏答分别可检，空evidence不是通过 |
| answer_quality._char_bigrams、is_supported_by_evidence／P5-28 | 删除>=0.4字面重叠生成supported真值的函数／接线；_char_bigrams若无真实必要消费者同包删，不为可能用途保工具 | evaluate_fatal及golden runner、直接测试改用当前正式证据绑定＋独立数值／方法oracle；开放质量沿既有judge，文本相似不授事实／验收权 | “收入增长20%”／“收入下降20%”以及“增长20%”／“增长50%”词近仍须可拒；同义但词远的正确事实可核；真反证、错源／窗、无原件为失败或未评估而非相似支持 |
| answer_quality.evaluate_fatal、build_judge_context、golden_answer_runner.evaluate_answer／P5-28 | evaluate_fatal的旧相似支持及空证据默认ready退出，旧函数无剩余职责则删；build_judge_context保问题／数据brief，并供当前所需真实成员和证据；不新增模型层 | evaluate_answer／run_golden_manifest、scripts/run_golden_answer_quality.py、golden_quality_results.v2写入／读取／摘要、tests/real_data/test_golden_answer_quality全部直接迁；score_analysis_quality只收独立已核输入，judge_absolute／pairwise保原软维度；删除旧gate输出／旧schema运行reader | checked／failed／not_evaluated有独立原因与出处，无证据不签通过，真验证失败不丢；新报告不能变生产发布许可或原96完成。模型裁判成本与调用不增，旧测量原件保字节不拼当前资格 |

本表所有退出以实际正常入口、直接调用、失败／恢复、持久读者和测试作者都不再用旧意义为准，不能只以grep无符号签完成。相似度当前只发现测量调用，不据此新增生产门禁。§3.5给出受影响程序的具名基线，实施发现的间接／动态消费者必须回填原任务并在同包切换。

### 3.4.2 全链具体退出边界与消费者补充

以下都是原任务内的函数闭包，实施任务／状态只见唯一计划§3.8.2；正常、直接、失败、恢复、持久读取和固定作者不能留旧决定权。

| 需替换的具体路径 | 必须同时迁移的消费者／保留职责 |
| --- | --- |
| confirmation.decision._explicit_method_permission→is_method_approval_shaped→represents_business_gap | confirmation.policy.QuestionPolicy.evaluate的非阻塞裁决、runtime.request_confirmation的重复许可预算、service／models／store／actions及interaction原提议／原卡；结构化纯方法类别仍不能制造业务卡，真实成本／窗／分母问题不因“是否使用模型”词样被压掉。 |
| visualization._title_claims_series_comparison／_title_claims_rate／_metric_names_claim_rate／_looks_like_identifier及_validate_chart_spec／create_chart scatter分支 | chart_contract.validate_chart_request、Registry／input_fields／declare、_save_chart／元信息、result_reference、native图资格、chart_presentation审核、snapshot／AA／renderer／report／workbench；警告、硬拒绝和实际改图分别核，不把warning写成已发生越权。 |
| column_semantics.is_identifier_name／is_monetary_name／is_measure_name的权威消费者 | chart_contract.infer_semantic_role／validate_chart_request、data_clean.infer_column_type／auto_clean／apply_type_conversion、data_features._classify_column_type、auto_insight、data_understand角色／主题／粒度与readiness、真实方法／native；候选命名提示可保，不能单独禁止显式合法分析或自动确定币种／业务单位。 |
| numeric_literals._unary_sign／_TOKEN／_FULL／literal_spec／numeric_atoms及字面绑定 | answer_references.build_reference_catalog／compile_literal_references／verify_literal／literal_roles、answer_expressions、live_review数量供料／段绑定、illustrations、renderer、历史AA原件校验与质量独立数值oracle；全词元、符号和单位同步，不能只改一个scanner。 |
| prompts.detect_user_proficiency／resolve_proficiency／detect_audience及专属词表 | Loop._build_system_prompt、MAIN_AGENT_ROLE／audience／proficiency块、原终稿／rewrite／repair／B、request_requirements表达记录、presentation_scope、原卡／回退／undo／冷热恢复；显式设置仍可用，孤立检测函数迁断言后删除。 |
| compact._summary_acknowledges_execution／_extract_compact_preview与执行／引用附录 | microcompact／compact、_fallback_originals／_preserved_references、history归档／public_messages／client请求投影、C14历史供料、主／B／审核及冷恢复；预览可有提示，不据词面证明已执行／语义完整，失败调用不写成成功。 |
| Loop._infer_retrieval_domain／KnowledgeRetrievalService及EvidenceStore._evidence_kind_for_message | knowledge.library／retrieval／evidence／models、history.index_session与只读management、Registry.tool_search／_tool_search_haystack／catalogue／静态材料；检索排序、候选标签和实际规则／修订权分开，零命中不隐藏能力或删除原义务。 |
| evidence_statistics._bound_dataset_time_scope及_project_computed_statistics | analysis_flow研究注解、原回执／实际method_parameters、Workspace必要读取、evidence_statistics／facts／native、假设与正式证据显示／冷读；缺真实window不以首列／名字补齐，完整观测范围可保为观察。 |
| review_rules.rule_catalog及受控配置规范化 | ProjectRules默认与真实只读层／prompt_snapshot、主／审核同rule_context、规则引用与单位证明、AA review_context／历史原件与独有正反见证；中文稳定key可属有限格式，不冒开放语义错误。significance_alpha保各层实际值／优先级／出处，不回默认；核心正确性之后安排，不新增门禁。 |
| quality_judge._SYSTEM／_absolute_user_prompt／_pairwise_user_prompt／_normalize_dimension／_judge | answer_quality原软维度与build_judge_context、golden_answer_runner.evaluate_answer／run_golden_manifest、run_golden_answer_quality／run_multifile_quality_scenarios与全部v2报告／摘要／测试；不以空返回、未知verdict或无效分数制造有效测量。 |
| request_language剩余极性／标题用途、request_source_view及孤立导入 | C14／answer_source全部历史候选与准确目标固定；request_context同次复用全文SHA／边界，保ref／offset。审查基点的source_lookups→missing_source_clauses断点已由主实施修复，合入保当前真实缺源回执接线，只反查残留；不重列已修待办，不恢复退休parser。 |


### 3.5 全消费者迁移边界

| 现有消费者组 | 必须实际核的正常／直接／失败／恢复及持久路径 |
| --- | --- |
| request_context、request_requirements、request_language、analysis_state | 规范源／出处、可选义务、业务修订／确认投影、request slots、回退前像、冷load；删除开放语义分支及无消费者helper，保机械生命周期 |
| authorization_contracts、execution_authorization、local_analysis_permission、Registry、Loop、RequestFrame | C14真实SDK schema／原始回包／持久许可、参数正规化、工具发现／主SDK与直接工具、逐次守卫、分轮／技术修正、预算／停止、冷恢复与未知拒绝 |
| uploads、data_io、Workspace／execution_scope、SQL／sandbox、多源／transform | 上传只stage、选定票据、真实load／reload、全部实际输入／父源、字段／行范围及子对象包含；输入事务／失败保旧、Python真实读取／回放和synthesis只消费证据 |
| tools.analysis_flow、tools.interaction、confirmation runtime／decision／service／actions／store／models／policy、declared_measurements | start／continue可选；必要范围／measurement mapping／typed源尺度声明及origin（curve_fitting源声明元信息→Registry／RequestFrame／Loop→当前原件）／成本公式／具名变更、原卡question／reason／options、真实业务变更、skip／cancel／expire、幂等与冷热恢复 |
| publication.turns、requirements、deliveries、presentation_scope、snapshots、runtime、service／renderer | 原问→提议／实际产物→资格→全组成→一次审核；普通／B／容量／审核不可用／提交失败共用，不能保旧parser备用作者或从产品倒造义务 |
| publication.facts、native、products、source_archives、source_units；研究记录／hypotheses／evidence_statistics | 执行前许可／请求／参数／实际读写证明、方法适用、来源档案／单位、H完整命题与正反证据；原件／冷恢复／依赖失效，不让语义提议变事实 |
| tools.visualization、图输入／元信息、结果引用与报告图读取 | compare实际列／窗／结果与图的来源及正式目的；一般列名、全部保留图模式、准确图／邻图反例、写入／回读失败及冷读 |
| publication.answer_source、continuation_view、accepted_answers、history／public_messages、workbench／trust_view、report | 精确AA／正式成员、单项／累计／改写、有效旧事实与未决义务；规范历史／压缩／冷读／当前报告及原MD／HTML／PDF／数据导出，旧答不改字节 |
| Web agent_manager／chat／sessions／commands／artifacts／SSE、RunStates、CLI／REPL | 同一请求／实际结果／原卡／回退与undo／偏好恢复；暖缓存／并发／停止／刷新／分支／真实下载及桌面键盘，父答不自动授分支事实 |
| answer_quality、golden_answer_runner、quality_judge、analysis_quality_rubric及测量CLI | evaluate_fatal／相似度旧接线退出；evaluate_answer／run_golden_manifest、build_judge_context、scripts/run_golden_answer_quality.py及golden_quality_results.v2运行报告直切；真实证据诊断与soft偏好分列，不接生产许可或替代独立验收 |
| 现有测试／fixed authors／真实回放脚本／文档 | 所有导入退休符号／读取旧字段／直接裸调／构造授权与审核的程序直接迁新合同；保独立原问、数值、模式、权限、原件与故障可检出性，不保旧新双helper |

四项遗漏的具名验证消费者基线（不代表已运行）：来源／分句覆盖test_request_business_owner、test_execution_authorization、test_upload_object_binding、test_n2c_s4_host_inclusion及原图／必要义务族；声明直接构造／读取覆盖test_p4_declared_measurements、test_authority_mutex_and_unit_binding、test_n2c_structured_source_veto、test_publication_runtime_modes、test_publication_runtime_statistics、test_publication_synthesis_observation_bounds、test_publication_synthesis_terminal、test_r2_measurement_confirmation、test_r3_aggregate_business_confirmation、test_r3_aggregate_host_claims、test_slice3_inference_limits、test_slice3_method_tools、test_trusted_publication_runtime、test_value_preservation_p7_boundaries。声明／确认还核scripts/testing/p08_scenario_audit.py、run_p7_browser_rehearsal.py与其原固定作者；图标题覆盖test_artifact_publication_contracts、原index100／normalize／raw方法及正式图族；质量覆盖tests/real_data/test_golden_answer_quality、原multifile_analysis_quality／multifile_real_data_scenarios及run_multifile_quality_scenarios的独立判据。这些既有文件只有受影响的作者／断言需迁，不能按文件名批量删或把未受影响rubric重写成另一平台。

这是当前代码反向引用的迁移基线。新增实际到达的间接／动态消费者直接补到唯一计划对应原行，不延期到另一个包；§3.4每项都须交付生产者、公开合同及本表全部受影响读者的退出证据。实施顺序与原96项具体剩余只见唯一计划§3.8／§5；用户链独立判据见用户链设计§6。

## 4. 证据、假设与建议的职责落地

### 4.1 基础证据自动形成，研究注解另层

Loop 已保存完整 structured result、SHA、detail ref、actual arguments、dataset refs 和 identities；工具保真实计算／变换效果。以这条现有链作为 EVD-01–08 的根，不另建事件溯源平台，也不要求每个计算后由模型补调 record_evidence_record。

`tools/analysis_flow.py` 的研究记录可关联真实工具结果，`tools/evidence_statistics.py` 校验原件并提取统计值；迁移其旧 plan／step 前置到实际派发绑定和原回执。模型 claim、confidence、interpretation 是研究备注；可核统计来自实际回执。缺原件或错版不能通过备注补齐。 同一研究记录关联多次真实方法时，样本数及其准确字段出处、显著性／区间和实际窗口归各自receipt的原method_detail；完整metrics按原回执保留。顶层共同摘要仅表达各次同方法／同定义且同值，并保具名出处，不把首／末值当所有方法共用条件或合并样本。原详情完整性沿各次真实必要字段诊断，无共同n／p／区间不等于每次未知；真正缺值／缺实际窗保持，原报告的model-reported部分仍是注解，完整标签不授事实／发布／执行权，无新质量门禁。

`knowledge/evidence.py` 是会话材料检索索引，能帮助检索与定位，不能证明计算。自动索引与自动 memory candidate 提取的耦合应拆开；保必要证据检索，不因删除外围记忆管理而删整包。完整结果、摘要、证据关系和最终事实使用已有存储／引用；不要再造第二份事实所有者。

`publication/facts.py`、`native.py`、`products.py` 和原 AA 继续承担资格、原件／方法核验、组成与持久读取。去掉完整计划门后，直接消费实际请求、来源、参数、方法及原件证明；旧计划曾承载的安全检查逐条迁走，不能变成事后补证明。正式段落只绑定其实际证据，失败保独立合格成员。

### 4.2 竞争假设保留完整业务语义

`agent/hypotheses.py` 保候选完整命题、请求／目标／来源版和实际测量；真实工具完成检验，研究证据关联支持与反证，原一次审核判断完整自由命题关系。宿主核证据存在、适用、当前及正式保留，不用词相似／changed／方向自动授强命题真值。 登记效果只公开实际登记状态，不在机械effect中回显全部开放命题；完整命题及其关系沿原一次审核正式保留。有output_limits或准确原C14／登记出处未核时，工具事件与工作台未审区域只呈实际登记待核状态，不把metadata粒度许可当散文披露证明；无约束且原propose／换源回执可核时，原未审命题仍可作为pending数据查看。正式renderer不回显未被原审核接受的H原文，工作台只从实际接受且已审的可见H trace取正式命题；原未完义务、私有完整原件和旧AA字节不删，也不把未审／被拒当反驳或完成。

保 HYP-01–07 的争议、未决、失效、不可检验及区分性下一步；原 H20／30 等样本与 H08 支持／反证两种顺序独有断言不变。删 plan／task 依赖时同包迁候选、检验、证据、状态投影、工作台、发布／失败及冷读；不能只让候选登记成功就宣称功能保留。

### 4.3 两类建议共用现有组成与审核

`route_capabilities.py` 的可执行性导航与 `workbench_view.py`／正式回答的建议展示归同一证据与原请求解释，合并重复资格推断；保必要 UI 投影，不新增推荐 Agent。下一步分析列依据／缺口／价值／字段／窗口／区分方法和就绪性；条件行动保对象／未来窗／完整触发 AND／动作／验证／停止。无据阈值标待验证，不给效果保证，建议不授执行权。无文件咨询可以交付专业方案。

工作台建议只投影同AA实际接受的原文字区间与原claim_refs，当前性按该段真实依赖核，不用全source_snapshot或需求context并集替代。正文仅保单叶／表达式时，沿准确成员目录恢复实际操作数身份，再复用原来源／回执／过滤／业务资格核；不得为显示建议把其整表或开放文字升级为宿主事实。依赖失效隐当前相关建议，未依赖该事实的独立已审方案保留；旧AA原文／SHA及准确历史导出不随当前资格改写，建议也不授权执行。

## 5. 功能模块保留、合并与删除清单

“删除”指目标实现职责退出，实施时同包切全部消费者；实际退出证据及未完项只见唯一计划。混合文件按职责拆迁，不能整文件盲删。

| 模块／职责 | 取舍及需求依据 | 影响与替代／消费者 |
| --- | --- | --- |
| 主 AgentLoop、Registry、当前上下文 | 保留并简化；IC 主模型自主工具选择、CP 连续交付 | 主／辅助 SDK、CLI／HTTP／SSE、确认恢复共用实际请求与结果；删重复上下文副本和机械回填 |
| request_context／request_requirements、start／continue／replace／withdraw | 保身份、原文、具名修订、确认与事务；删除开放问句解析的裁决权，见§3.3–3.5 | 业务含义由主模型提议、原一次C14／真实确认核定，宿主按封闭合同执行；普通计算无额外登记，多解不靠词表猜 |
| execution_authorization／local_analysis_permission | 重构授权对象和消费；保原独立 C14、权限和预算 | 首批动作列表不再封死后继；每次真实派发核范围／参数／来源／方法／副作用；SDK／直接／分轮／恢复一起切换 |
| analysis_plan_contracts 中交付类型、method 参数、business scope、result fields | 必要定义迁到现有真实属主，合并重复规则；VP 既有方法不变 | Registry／工具、请求、证据／native 及其消费者直接引用同一合同；不建新总 schema 层 |
| analysis_plan_contracts 中强制 DAG schema、拒环／步骤配额／formal_plan_required | 删除普通计算职责；缺乏常规用户价值 | 实际请求范围＋真实工具输入／前序／回执取代；保真实资源、1—16 多源与安全上限 |
| workflow_projection、commit_analysis_plan 普通计算建任务／推进 | 删除其计算控制与自动任务投影职责 | Loop 用真实工具结果继续；模型可直接输出方案，运行进度取 RunStates／事件。普通待办完整退出见 §6 |
| execution_scope 的 TaskManager 活动任务／阶段／游标选权 | 删除计算授权载体；保读取与方法边界 | scope 来自当前实际动作许可／真实前序；迁 Workspace／Python／多源／synthesis、子表、错误及恢复路径 |
| load_execution_plan 与任务 fresh／complete 作为事实必经证明 | 退役强制证明路径 | 原回执绑定当前请求／来源／参数／实际方法；迁 products、snapshots、H、单位、权限及冷读，不能用工作区同值补证 |
| TaskManager 的分析完成、结算／publication 清任务 | 删除计算副作用；CP 完成由真实交付决定 | 现有 RunStates 管轮次，原请求／AA 管交付；迁状态／页面／CLI／取消和重复效果，不让 task.completed 证明分析完成 |
| 回执、原件、facts／native／products／研究记录／证据索引 | 核心保留、合并重复核定；VP 可信分析 | EVD 全合同；研究注解与当前事实分层，迁全部存取／恢复及现有一次审核 |
| hypotheses／假设检验与工作台 | 核心保留，移除计划图前置 | HYP 全合同、真实检验／完整命题／双向证据／版本；不以简单算术替代竞争分析 |
| 分析建议／条件行动导航与展示 | 核心保留、统一资格与依据 | REC 全合同；正文／工作台／历史同一正式内容，无新增推荐层 |
| publication 全路径 | 收敛重复范围／选证据／资格推断；保实际必要属主 | 正常、B、语义审核、容量／审核失败、提交复核、冷读共一组成；保一次审核和局部拒绝，不并成万能大类 |
| 精确原答与 continuation_view | 保准确AA／成员／适用性，退出统计量语法和累计词表的决定权；见§3.4 | 同一提议与许可定位原答／成员，原回执证明数值；不重算、不强制prepare／再次选答／翻页，不因均数／均值换词改变资格 |
| 数据加载自动全量 profile／解释／跨表探索 | 改为按需；保必要解析和基础诊断 | 初次加载保真实身份／schema／必要质量反馈，深入分析由实际问题触发。方法必需质量验证不能后移或省略 |
| 数据方法／多源／受限 Python／真实图／SQL | 保留成熟算法、所有在范围内声明模式与数值 | 只迁执行绑定和结果消费者；不给全盘／任意网络权限，不把任意 stdout 升级为业务事实 |
| export_output 的纯 data 转发分支 | 删除重复入口，调用者直接迁 export_data，保实际格式能力 | 统一真实 CSV／Excel／JSON 效果证明及调用者；报告 MD／HTML 仍取准确 AA，不混为数据导出 |
| 确认、票据、预算、提交事务、冷恢复 | 核心保留，合并重复消费 | 真歧义原卡、skip 不授权、准确恢复一次；save 失败原子回滚、未知在途停止；源版变更只影响相关成员 |

## 6. 已批准的外围删除与保留范围

2026-11-22 用户明确：“外围具体删除按照你的建议实施”。据此将此前待定的接口范围落实如下；这是新会话的既定实施范围，不再以“待逐项确认”为阻断。新增加的产品、方法、权限或审核政策变化仍按原规则讨论。本节定义已批准范围，不登记生产完成；实际状态只见唯一计划。

| 外围项 | 确定取舍与删除闭包 | 保留／替代及需求依据 |
| --- | --- | --- |
| 通用待办与任务管理 | 删除 task_create／task_get／task_list／task_update、普通待办依赖／CRUD、TaskManager 运行控制／持久读写、tasks API、侧栏与 CLI 管理及独有测试；与计算 DAG 退出一起清全部消费者 | 分析方案直接答复，当前运行进度／停止由现有 RunStates／事件承担，交付完成由真实证据和 AA 承担。VP／IC／CP 不要求独立通用待办产品；保历史任务原件作数据，不保旧任务执行入口 |
| MCP 配置、目录、连接与通用远端调用 | 删除 add／enable／disable／delete／list_mcp_servers、call_mcp_tool、动态远端工具注册／schema、连接与生命周期、Agent／Web／CLI 管理及专属配置／依赖／测试 | 当前核心用上传文件、既有 SQL 只读能力和本地真实分析工具；无本轮必须保留的具名 MCP 数据源。以后如有具体业务需求再单独设计，不保禁用状态下的兼容运行链或旧目录占位 |
| 动态 Skills 生命周期 | 删除安装、load／unload／enable／disable／delete_skill、会话 loaded 状态及注入／配置管理、Web／CLI 管理与专属测试 | 保受版本控制的静态分析方法／参考材料与必要按需读取；list_skills 仅作受控静态方法目录，不再声明动态启停或会话加载效果。不建新的方法库服务 |
| 知识写入与规则管理 | 删除 create_knowledge_item、update_project_rules、知识创建／更新／删除／弃用／恢复 API 与管理 UI、经验确认等写入链；删除仅供这些写入的状态／缓存／测试 | 保 search_knowledge／retrieve_knowledge_context、只读 show_project_rules、必要参考资料与证据索引。材料由版本控制或受控运维维护，Agent 不承担资料后台管理；共享读模型及计算证据存储不得整包删 |
| 自动长期记忆 | 删除 create／list／extract_memory_candidates、confirm_memory、管理 API／UI、晋升／拒绝／弃用／自动注入与后台存储运行链，拆开证据索引顺带抽取记忆的耦合 | 保连续会话、完整历史／压缩、显式当前偏好、真实确认和准确历史结果。历史记忆存档不自动作为当前规则／许可／计算事实，必要资料按普通只读参考处理，不保旧记忆检索兼容链 |
| 通用文件编辑及任意路径助手 | 删除 write_file／edit_file 和任意目录写入／编辑／递归扫描的公开合同／权限／效果适配；read_file／list_files 仅保当前有权的选定来源、已有工具原件、受控产物／静态材料读取与目录 | 数据清洗／变换由真实工具，产物写入由受控导出／图表／现有存储。保分页、精确原件／SHA 和当前读权；目录可见不授内容读取或计算权，不保通用文件助手 fallback |
| 数据导出重复入口 | 删除仅转发 data 的 export_output 与专属接线／schema／别名测试，全部调用者直接迁 export_data | CSV／Excel／JSON 原值／字节／失败回滚能力保留；报告／会话导出仍读准确 AA，不能把重复别名退出当作删除导出功能 |
| 项目／对象管理 UI | 仅保最小空间新建、列表／选择和会话分组；删除项目重命名／删除、已有会话跨项目搬迁／解绑、独立管理面板及专属接口／命令／测试 | 保项目／会话稳定身份、存储命名空间、来源版本／血缘和隔离；新会话可选空间，已有归属不借 UI 管理重写。业务目标／来源对象所有者仍为核心，不按 objects.py 等文件名整删 |
| SQL／多源／高级统计、证据／竞争假设／建议 | 明确保留，按核心职责迁移，不列删除 | 对应 VP 有据分析、IC 合法自主工作和 CP 完整交付。删外围不能扩大读写权限、删除算法模式或破坏证据／确认／AA |

本节删除必须同包包含生产者、Registry／SDK／发现、Web／CLI、持久运行读写、配置／依赖、预检／文档及专属验证；不留转发、退休 loader、旧字段、feature flag 或“以后可用”的备用实现。共享存储、原子写入、只读检索与证据索引按实际消费者迁，不能因旧管理功能用过就一并删除。

原 77 条目的确定映射见[能力清单的范围变更表](../../audit/2026-10-10-capability-coverage.md#已批准的外围范围变更2026-11-22)。原行、原数值／方法／模式及历史原件作为追溯保留；标“批准退出／收敛／保留，待实施”，不标通过。已删除产品的专属断言无需伪造等价功能；其中仍支撑核心权限、原子保存、证据／历史／导出的独有断言须先迁移，才删旧测试及实现。

此前已批准的只读元信息交付随范围调整：保 file contents／entries、datasets／transform_history 及静态方法目录；删除 mcp_servers／mcp_health 和动态 Skills loaded／enabled 等运行状态的生产／合同／消费者，不为兼容保空目录／未知状态占位。真实空集合仍可按剩余有权目录完成。

## 7. 测试保留、合并和删除清单

继续用现有 `scripts/testing/run_regression.py`、原节点身份／输入／独立 oracle 与封存路线，不建设第二测试平台，不规定删测试百分比。下表文件名为仓库 `tests/` 下现有见证或测试族；实施前以实际收集与当前字节核对，不能只按字符串命中批量删除。

| 测试族／具名见证 | 取舍 | 必须保留或新增的独立判据 |
| --- | --- | --- |
| test_native_publication_statistics／models／time_series／grouped_analysis／transforms／effects／products | 保留方法族，移除强制计划夹具 | 真实数值、所有声明模式、有效／排除样本、源版／方法前提、图原件与操作效果 |
| test_execution_authorization、C14 分轮／拒绝与 local permission | 替换逐动作封闭清单断言 | 允许范围内后续／技术修正／跨轮；拒越源／越版／越窗／额外副作用。用户限定 n=10 时 n=11 仍拒；一次许可／预算不扩 |
| test_stage3c0b_execution_scope、scoped_workspace_* | 拆迁保边界 | 真实 Workspace／Python／多源／synthesis 域、跨会话／子表／错版拒绝；不再以当前 TaskManager 活动游标作为权源 |
| test_stage3c0b_plan_contracts | 按断言迁移，删图结构专属部分 | 原六图／实际参数／来源／方法／真实上限在新正常链保留；环、步骤编号、结构配额不再当产品要求 |
| test_stage3c0b_workflow_projection | 退役自动投影专属断言 | 不保“同 plan 重用 tasks”及通用 DAG 投影；其实际计算／依赖／副作用独有断言先迁到真实动作与回执 |
| test_task_reconcile_completion_owner、test_n2_task_lifecycle_projection、test_publication_task_closure | 去计算 task complete／清理断言 | 正常链真实结果、停止／取消／未知在途、一次效果与准确公开终态改由回执／RunStates／AA 验证 |
| test_n2c_task_result_references、test_task_manager_scope／versioning | 混合文件逐项拆分 | 通用任务 CRUD／实例／版本专属断言随已批准产品删除退出；核心结果错引用／原件／跨域安全迁实际新载体，不按混合文件名整删 |
| test_hypothesis_delivery_lifecycle、test_hypotheses、test_slice3_hypotheses | 核心保留，替换 plan／step／task 断言 | 原完整命题、H20／30 真样本、支持＋反证两顺序、H12 区分性下一步、换版局部失效、旧 AA 不变、一次语义审核 |
| test_n2c_m04_split_admission | 保合法分轮与越界对照 | 候选与检验各提一次可完成，统计真实执行且不重复；旧许可不能扩大窗口／来源或重复副作用 |
| test_evidence_receipts、test_evidence_projection_contracts、test_evidence_store | 核心保留并补自动留证链 | 实际回执／完整结果／SHA／重复调用身份，研究备注不授事实，错版／跨会话／坏原件拒绝，索引不等于计算证据，压缩后恢复 |
| test_shared_contract_normal_chains、test_unknown_first_answer_review、test_completed_business_continuation | 保正常用户链、合并重复机制观察 | 咨询有用、零成本合法、缺必要净值不签完成、换源／撤回只改对应义务、准确原答零重算及冷读／导出；不靠缺前置任意早错代签 |
| recommendations／conditional_action、trust inspector／workbench | 保产品独有断言，合并重复投影 | 推荐与已执行分离、依据／字段／区分方法、完整 AND／未来窗口／验证停止、无因果保证、同一正式组成 |
| 旧分类器／退休公开工具／兼容作者专属测试 | 已退役不恢复；剩余确认无独有行为后删除 | 原始输入、否定／混合目标／历史承接等业务 oracle 先迁新正常入口；已删 O01 不重列待删 |
| 外围管理测试 | 随对应产品决定逐项退役 | 按 §6 和原 77 变更表删除专属功能测试，迁仍在核心范围内的共享守卫；原输入／历史失败保留，不把批准退出记成修复通过 |

H01—H12 等历史清理审计已指出低层测试不等价覆盖全部用户链，不能以“底层有测”删独有尾链。重复观察合并必须证明输入／模式／oracle 和故障可检出性等价；必要浏览器、持久读取和原方法验收不能被单元测试替代。

## 8. 完整迁移、状态与完成标准

先沿现有调用链逐职责列生产者→公开合同→主／辅助 SDK→正常／直接／回退／恢复→持久 readers→测试，迁完同包删旧决定权。计算计划若无剩余真实消费者，应删除其代码和持久写入字段，不能留退休 loader／兼容读写执行；有用方法和交付定义移到真实属主后删除转发。

历史 AA、原结果、原请求与来源原件保持字节及准确引用可读，作为归档数据，不执行旧协议。活动中旧计划实例不默认转成新许可或回放副作用；只承接可核请求、来源、真实确认和既有已发生结果，无法证明可恢复的动作明确中止／需用户新请求，不能伪完成。持久变换依既有存储原子幂等、失败回滚；不增加通用迁移运行器。

静态完成需旧计算决定权和全部消费者退出，实际职责范围可审阅净减，不能只移动目录。行为完成需同一冻结候选由正常入口完整交付原问，保全部在范围内方法／权限／证据；定点、完整离线、HTTP、实际浏览器、真实 Provider 和部署证据分列。不以删行、9827 测试数、一次审核 accept 或旧候选成功签收。

实施次序、本次 9827 批状态、反馈分类、原阶段待核与后续授权只在唯一计划维护。新会话不得从本设计历史段或旧真实预算自动恢复实施／模型调用；生产、验证程序和脚本的后续修改按唯一计划§7及用户最新明确授权执行；本文不登记运行资格。

### 8.1 评审反证后的职责收敛（2026-11-26）

本节澄清既有目标，不新增产品能力、模型调用、合同平台或验收阶段；原96行中的实施／运行状态与缺口只归唯一计划§7.1。整包消费者未闭合时，原静态扫描只能证明其观察范围，不能把剩余问题统称测试陈旧或算法错误。

- **首次确认不依赖先计算或先登记。** 同一规范请求载入后的root→self仍是该请求，不是独立旧业务。必要统计选择卡沿当前已核C14来源／真实版本绑定，不要求额外start／计算回执才可确认；独立旧业务仍核其原冻结源。用户要求先选再交付时，卡生成失败是内部未完成，不得默认选一项后签原问完整；无新增卡／许可层。
- **实际产出、可选证据和必要交付分责。** 原工具declare／execution_deliveries与回执证明实际产出及受控效果，不单独决定原问必答分母或默认正式展示。snapshots／deliveries／Service复用现有原问、有效必要范围、产品选择及必要解释上下文；准备profile、元信息或未请求完整审计留原件／可恢复详情，不因“已执行”自动发表。显式完整profile、日数、全组、图及必要限制仍完整交付；正常、B、失败保留和持久读取共用同一组成，不按工具名另建第二需求解释器。
- **完整恢复与权限不混同。** 原Workspace属主恢复真实对象／版／SHA及完整namespace元信息；夹具和宿主冷恢复不得只恢复frame后伪设血缘已知。恢复不授模型读取权，坏／缺原件保具名故障及独立有效部分。
- **直接与多会话消费者迁完。** 直接Registry／func仍有准确frame／call／dispatch所有者；HTTP／冷恢复／导出沿现有隔离Context，不继承组件活scope。缺frame及外来活上下文拒绝保持，不为旧测试开放兼容入口。
- **删除重复编排，不删必要证明。** 源／方法／披露及原件核验有产品依据，不能按renderer／snapshots行数裁减；原输出声明重建业务分母、多处独立默认选择或测试复制完整准入流程应归回原真实属主。现有helper只保必要接口差异及独立输入／外部固定响应，不扩成第二运行器／通用测试平台；净变化按实际职责范围计算。

### 8.2 成本收敛、共享正文追溯与测试分层的职责边界（2026-11-26）

本节明确已采纳的职责收敛，不新增产品语义、模型层、平台、审批或测试阶段；具体文件、全部消费者、独立正反和当前结果只归唯一计划§7.2／§7。代码行数、错误码、monkeypatch数量或函数名检索只作定位，不能证明过度设计、功能缺失或整包完成。

- **真实边界与局部复用。** 在同一状态、无hook／效果／线程切换的准入段，已有规范历史、frame、工具合同／schema、权限和派发原件只由其原属主核一次，沿原对象／原参数局部复用。hook之后、实际worker入口、效果／持久提交前的必要当前性仍核；回滚前像由原事务属主一次保所需范围，不能用重复整状态deepcopy替代责任归位。不得缓存活权限／来源／预算，或新发已核定token跨时间代替复核；不设7→2或其余→1的次数门槛。
- **原工具合同与内部自检分责。** 工具func／declare／input_fields、参数和来源权限的真实漂移仍须能在效果前拒；内部守卫__code__／闭包形态本身不是用户能力，不永久固定其全部测试。纯重复自检可在保真实行为证据后退出；工厂按实际封装／上下文职责收敛，不能整批删除，更不能拿导入期代码规模冒逐调用成本。
- **只读消费不重分析。** 准确原结果、方法、输入及product_ref在原回执形成必要绑定，刷新／冷读／改写／导出只核原件、身份、源版、方法和披露适用性；退出reader重跑KMeans／OLS／预测／聚合，保首次算法与原数值，复用已实现片段而不恢复退休回放器。
- **同一正式正文共享存储。** 正文、源原件和每个claim／part／requirement／方法／披露关系保全。共享表或方法段在同一AA内只存一份正文，轨迹沿原body及准确位置绑定各成员，不能每个claim复制整张rendered_text。Renderer生产、Service／runtime候选与保留、accepted_answers、answer_source、continuation、review／requirements、Workbench、public_messages、CLI／Web、quality和所有导出同包迁当前读取；旧AA原字节不迁写，统一原件／正文定位，不建trace库、旁路索引或legacy执行层。
- **呈现位置保能力、去重复计算。** presentation_slots只收准确标题、列标签、图注、限制、状态等文字位置，不先格式化全表事实值；原同次终稿可选非默认产品及自然表达保持。先共享重复owner／path／文字和本轮必要供料，再以当前原件评估；不得用“每产品几个槽”硬限吞掉已承诺位置，不能靠裁表、少点或删方法／限制换速度。
- **计算、合同与接线分别见证。** 纯算法／数值在原内核验证全组合，注册工具公开入口继续原权限／frame守卫；正常、direct／Registry、stream／confirmation、冷读／导出和故障各保独有真实接线。helper退出生产派发复制，automatic沿Loop，direct／Registry不全用Loop冒充。C14 oracle为独立具名输入，负例不默认all；矩阵退重先有旧独有断言的等价承接，16具名SEM见证按实际行为核，不能只凑函数名或凭别名签完整覆盖。
- **证据与成本分别收敛。** 保原输入／oracle、候选／配置、真实授权／派发、回执／结果、审核／AA、错误及终局；沿既有manifest复用同SHA封存材料，减少重复复制／打包，不把日常诊断缩成只有events／result／failures，也不新建索引台账。无进展重提按原预算收口，性能按同工作量及真实边界／存储字节比较，不将90分钟预期改成自动超时或新SLO。小规模自然语义诊断与整包验收分列，须选定链本地就绪、冻结且另有真实Provider授权；“约10次”不是许可或预算。

### 8.3 publication结构性收敛与唯一职责来源（2026-11-26）

本节替换“每种工具在各阶段各核一遍”的做法，保持§2—§7的产品行为、方法／权限及现有一次C14／B／审核政策。逐工具适配本身必要；同一工具知识在适配、freeze、披露、渲染、读回及每claim重复解释才是整改对象。不以5000／14755行作为目标，不按31文件／653抛错／411拷贝数量裁能力。

**唯一实施形态：原producer一次形成真实元信息，一个位置适配当前产品，阶段只消费同一成员。** 复用ToolCapability.output_contract及当前原结果／method_items／回执／source_snapshot／claim、artifact、effect／detail_paths／AA；不增加通用结果合同、第二schema或元数据镜像、验证回调注册表、展示DSL／总IR／新门禁。尚缺元信息在原producer补，不能在下游从字段名／工具名／散文重推。已有表／图／标量不同布局保其真实差异，不要求所有方法一个样板。

| 当前属主 | 明确保留 | 明确退出及全链消费 |
| --- | --- | --- |
| 原tools方法／统计／ML／Python与实际Registry／回执 | 成熟算法／独立oracle、真实参数／结果、方法／单位、列行窗／样本／排除与父源角色、必要方法限制，在原结果形成时完成 | publication不再实现混淆矩阵／F1／R2／CV／SHAP均值、A/B区间／DID推断或分布分析；不把同算法包装成发布“核对回调”重跑。 |
| native及原operation适配 | 在一个位置映射已有产品／精确原result路径、语义元信息与源版绑定 | snapshots／scope／Renderer／冷reader不再逐工具重新解释实际方法和结果形状；producer不是自报verified权威，仍绑定真实原件。 |
| 原Loop／Registry／execution_authorization／Workspace | 同次请求、真实C14／参数／来源／权限、hook／worker／效果／提交边界、输入与持久事务回滚 | publication只消费原许可证明，退重复scope／parameter／file算法及内部代码形状自锁；保真实工具func／declare／input_fields合同漂移拒绝，退同边界逐产品八源码hash。 |
| snapshots／presentation_scope | 当前产品有界结构／成员，原角色与当前披露权限相交，未知仍未知，提交前真实变化复核 | 同边界重复schema、目录／方法遍历及每阶段重造临时角色证明退出；不因PRD未写output_limits变量名就删字段／窗口隔离。 |
| Renderer／Service／runtime | 原有限布局／自然文字位置、真实值／方法／必要限制、唯一正式组成／一次审核／覆盖／独立保留与原子保存 | 共享正文只存一次、各claim保身份与准确Unicode位置；槽发现不重构全表，正常／B／repair／保留用同成员，不为每分支重造资格。 |
| accepted_answers／answer_source及公开reader | 受信登记、会话／路径／schema／SHA、原body／trace及已接受成员；当前请求复用另沿已有source／许可属主核当前适用性 | 同原件／同不可变读取段只解析／投影一次，不重编同runs或重建同目录。“只验SHA”不成立，历史完整性不授当前源／规则／权限资格。Workbench／公开消息／report／quality及七处build_view消费同一职责，不新AA缓存／凭证。 |
| 数量表达三入口 | 事实表达式的单位／口径／有向区间，程序引用不授源单位，示例常量不授真实产品；原精度与界限 | 只合并重复Decimal原语／格式，不把三种权威合成一个宽松计算器，不造新DSL或硬统一精度。 |
| 现有测试辅助／原方法测试 | 独立输入／许可／预期、内核全组合、注册合同／真实接线／完整用户链的独有见证 | 先薄helper再随方法族迁，不先重写所有测试才改生产；无生产调用的model_product_slots／历史解码迁现有薄辅助，死函数退出，无兼容转发或第二运行器。 |

**同包完成与验收。** 原producer、当前公开结构、正常／直接／失败／回退／持久／导出和原独有测试一起迁，原96／180／77不减。按原forecast／curve／synthesis／Python／统计／监督模型族给真实“producer→适配→披露→呈现→AA／冷读”证据；下游不再为同一既有产品类型的方法字段各增独立解释，必要新布局差异具名。原值／SHA／方法／权限／未知／局部拒绝／回滚仍可检错，配合原计时／次数／字节比较，不以移目录、少跑测试、代码减少或一次全绿代签。全部具体文件、消费者、交错实施与当前剩余只归唯一计划§7.2.11—19；完整相关／全库仍按原20出口，不先重跑已知失败的长全库替代实施。

## 9 外围功能删除的当前批准设计

本次范围已获用户批准，并在4b17993e阶段性结束后合入唯一计划原§7.2.11／16／17；e1c43566文档合并检查点当时尚未实施生产删除和测试迁移，未验。用户后续已恢复同包实施；当前候选、实施与验证状态只见唯一计划§7，不把本段历史状态当作当前未实施判断。

§5–§7中“知识只读服务／项目规则／EvidenceStore会话索引／会话导出／工作台保留”的取舍由本次批准的删除目标替代：knowledge包、knowledge_tools、report、workbench_view、trust_view、management蓝图完整退出；历史、压缩、真实计算证据、AA、静态方法、图／数据导出和网页主交互保留。原条款及模式／数值作为追溯，不把历史功能要求标成已实现删除。

共享职责同包迁移：Loop去知识／规则供料与后置导出；history／analysis_state去自动索引与工作台缓存；operation／request_requirements／publication去会话导出合同、标题审核和效果；文件规则供审／比对退出，方法条件和真实参数保留。服务正文的当前产品投影归现有products和Renderer，由现有analysis接口承接，RunStates仅观察真实轮次／产品版本；删除/trust而不增加第二渲染器、预览缓存或模型调用。

全部配套Web页面／按钮／前端状态／样式／路由与依赖一起退出。静态方法页、设置、空间／会话、上传／SSE／确认、正文准确证据及图／数据文件服务继续保留；正文复用的工作台CSS先归正文再删除。历史原件原字节保留，不用兼容reader恢复退休功能。

原测试按职责拆迁：专属知识／规则／索引／导出／侧栏观察退役；混合文件中的数值、原件、SHA、来源／权限、晚到修订／压缩、确认、假设／建议、SSE及冷读判据先迁现有核心测试。数据导出全格式与方法全模式继续保留。按唯一计划原任务核实际候选及全部消费者，完成完整删除／迁移后验证；本文不复制任务状态或阶段出口。

测试收敛按唯一计划原§7.2.16／17逐文件执行：纯数值／方法披露规则／真实入口／完整业务链分别保独有断言，等价后删除旧函数体与退休专属文件；不在原长函数追加route分支，也不搬完整流程到另一目录。不得新建测试平台、总fixture／矩阵运行器或退重门禁。
