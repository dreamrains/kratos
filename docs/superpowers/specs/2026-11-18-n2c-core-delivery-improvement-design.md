# n2c 核心交付职责收敛改进设计

2026-11-21 更新（Asia/Shanghai）。依据[产品 PRD](../../product/data-agent-product-requirements.md)、[可信发布 PRD](../../product/trusted-answer-publication-requirements.md)、[上下文 PRD](../../product/2026-11-11-context-and-multiturn-requirements.md)、原 [VP](../validation/2026-09-06-analysis-value-preservation-acceptance.md)／[IC](../validation/2026-09-07-intent-clarification-acceptance.md)／[CP](../validation/2026-09-08-answer-content-acceptance.md)及[完整用户链修复设计](2026-11-16-full-user-chain-repair-design.md)。本文规定目标职责、合同迁移、结构和验证；当前候选、实施顺序、实际状态、授权和下一出口只归[唯一实施计划 §7](../plans/2026-11-04-requirements-convergence-plan.md#7-唯一当前状态与下一出口)。

2026-11-20 六项完整重构、publication 全目录与 SDK 第二轮范围继续。2026-11-21 用户批准先职责级清理、再完整实施、静态阶段汇报确认后才进入测试修复；Loop 与普通任务／分析执行边界纳入同包，主开发现场后续统一 main。本轮用户已明确恢复 S0—S3，当前权威三文档与生产现场已统一 main；全部测试、真实模型及推送仍禁，S3 汇报后停下回顾预期规划是否完全落实，等待确认。权限、方法、原确认、一次 C14、一次 B、现行一次窄审核及具证豁免、预算和提交政策不变。旧版原字节见[11-20 前像](../../audit/archive/2026-11-20-n2c-refactor-preimage/manifest.json)及[11-21 文档前像](../../../artifacts/n2c-refactor-20261120/documentation-convergence-20261121/before.json)，不从历史交接恢复执行。

## 1. 背景与改进目标

历次真实运行暴露的不是一种 JSON 错误，而是原问→登记、公开合同→实际工具、许可→派发、回执→正式组成、原答→续问以及开放内容→审核之间的职责失配。已删除旧模块不等于这些决定都已收敛；文件变小、固定作者通过或一次审核 accept 均不证明原业务完整交付。保已工作的上传、计算、回执、确认、审核、AcceptedAnswer 与持久消费者，不重写统计算法。

| 原证据 | 已观察事实与用途 | 不得扩大的结论 |
| --- | --- | --- |
| 10 月诊断审计 | 公开登记接受实际工具不支持的参数、公开目标与终稿接收集合失配、工具附带输出扩大必答分母等均有具名报告。见 [diag03](../../audit/2026-10-21-m05-third-diagnostic-review.md)、[diag14](../../audit/2026-10-22-m05-fourteenth-diagnostic-review.md)、[diag21](../../audit/2026-10-23-m04-twenty-first-diagnostic-review.md)。 | 报告不是当前实现仍有原缺陷的证明；原件不可得时只记报告级追溯，不能声称完成原件重放。 |
| 11-08 至 11-10 八批自然运行 | 184 笔调用的 368 份请求／响应摘要可核；包含产品遗漏、历史组成缺料、探索图冒充正式图及操作路线中断。见[原七问审计](../../audit/2026-11-09-n2-natural-seven-review.md)与[11-10 独立结果](../../../artifacts/n2-natural-20261110-r3/independent-results.json)。 | 已执行、依赖阻断和操作路线未派发分列；历史局部成功不转签当前候选。 |
| 8fb5051、e11ea06 两批原矩阵 | 39 笔为 11 问失败／9 阻断；49 笔为 7 过／5 失败／8 阻断，原件可核。见[39 笔封存](../../../tmp/n2-n15g-real-full-02/sealed-result.json)、[49 笔封存](../../../tmp/n2-p2-p86-real-02/sealed-result.json)。 | C14 批后拒绝、分轮时点和引文来源等旧失败是回归来源，不是当前待办的自动清单。 |
| 457b856d 的 M04 | 真实探索有 10／20／20，C14 先用于候选登记，后续检验未获许可。见[原评估](../../../artifacts/n2c-m04-v1-diagnostic-20261118/assessment.json)。 | 当前已有分轮实施及局部见证，剩余自然资格按唯一计划分类，不重开旧实现。 |
| ca06675 的真实 M03 | 首条 start_analysis 引文是原问中唯一连续的 76 字区间，却因不等于宿主切出的 51 字比较句被拒。两个预览无许可，第三个触发预算终止，其余提前终止；54.607 秒失败，1 次主调用，C14／审核均未到达。见[原评估](../../../artifacts/n2c-closure-20261119/r10-real-m03-assessment.json)与[原件清单](../../../artifacts/n2c-closure-20261119/r10-real-m03-20261120/manifest.json)。 | 只修引文能越过该边界，不证明比较、六图、审核和续问自然通过；原回包尚未提出比较／制图动作。 |
| ca06675 的实际 SDK | M04 最大样本 355,482 字节，系统提示 221,084、工具 schema 95,061、历史 18,002；本地估算 113,176 tokens。四份相同执行上下文各 18,742 字节，重复三份共 56,226 字节。见[实际帧](../../../artifacts/n2c-closure-20261119/r10-sdk/frames/m04_split_rounds.jsonl)。 | 字节、估算 token 与 Provider usage 分开；重复体量不能单独证明失败根因或实际提速。 |

目标是消除重复业务决定和机械回填，使模型的合法措辞、顺序、工具选择及分轮能被现有宿主承接。清理先核无消费者、退休及重复接线，活职责连全部消费者直接替换；不能先删必要功能或把旧 dirty 实现整体当正确基线。验收保原 180 行为、77 能力、全部声明模式和原内容质量判据。不以行数、错误码数、零互导或第一条真实成功替代完整交付。

## 2. 准入与来源身份

### 2.1 原问绑定、分轮与真实依赖

规范请求根持用户原话、有效修订、业务归属、真实上传票、准确版本和已提交确认。模型沿现有 start／continue／replace／withdraw 与确认动作表达业务选择，不新增通用 intent／relation 对象、总流程控制器或理解调用。请求定位和业务义务归属分责，具体符号迁移见 §6.3。

自然语言绑定的目标是“真实原文区间＋规范身份”，不是所有字段改为包含匹配。需要引文时，引文必须来自当前指定原件；可唯一定位并包含已核锚区间，且没有改变对象、日期、指标、限制或有效修订时，归一到同一绑定。连续多句可共同描述同一义务；不接受拼造、不连续却声明单一区间、跨请求引文或以旧指令覆盖后来修订。可唯一机械绑定时不要求模型抄写。真实多解交主模型选择或原业务确认，不能靠最短句、关键词、名字相似或包含关系猜定。反馈给出当前许可内的原文锚点／可选身份、错误路径、正确类型和缺少的依赖。

M03 本次 76 字连续区间应绑定到相同六源、两日期、金额及逐源交付要求，不再以内部切句全等拒绝。另一段包含旧句但后来明确取消、改窗或改源的区间不得沿用旧义务。审核槽号、当前产品引用、原答 ID／SHA、来源版本及布尔／数值类型继续准确校验；不能将字符串 true 转成布尔，或将未知改为零。

execution_authorization 持规范动作、原 C14 和待办提议；Registry 定义真实工具合同；local_analysis_permission 只核已批准本地边界；AgentLoop 派发并收集真实回执。收集与派发消费同一动作归属、参数规范及依赖。状态至少区分已判拒绝、待真实依赖、待业务确认、需 C14、可执行；这是现有动作状态，不另建运行器或账本。

- M02 保合法预览→拟合的同批及分轮，不以尚未登记的读取吞掉唯一许可。
- M04 保原限定探索、候选第 N 轮提出／检验第 N+1 轮补齐、候选和检验各只提一次；未就绪不消耗 C14，已核待办不要求重述。C14 逐项核真实就绪动作，派发前仍核前序效果。
- M06 原普通澄清仅记录选择；必要范围卡由确认运行时更新对应口径。不依赖选项的原列聚合按已批准边界可先获 C14，所选公式与发布须等准确原卡。确认答复不成为新义务原文。
- 同一 C14 内获准且真实成功的派生产物，可由后继获准动作读取；提议、工作区存在或目标同名不能代替生产回执。C14 结案后不得重开、借旧许可或授予未批动作。

登记失败只阻断实际依赖它的动作；同批独立合法动作按自身许可处理。未派发的依赖动作配对一次明确反馈，不能伪造执行失败或成功回执，也不能把同一前置失败按每个依赖反复计为独立错误。根错误、独立错误及重复非法提议由原 ToolExecutionBudget 统一记账，保原上限和止损。可修复反馈须有回到原主循环的实际路径，不加恢复 Agent 或全局额度。越权等原安全条件仍立即按原规则停止。

### 2.2 上传票据随准入迁移

session/uploads 已承接的票据、会话认领、请求关联、历史重载和换源身份保为唯一来源职责；Web 路由只作解析及响应翻译。不得因本次重构回搬到 Flask，或保留旧 Web 转发。调用者消费同一请求／会话／票据／SHA／分析版及角色身份。

同步核上传／取消、重复认领、仅要求 A 而同轮另上传 B、位置别名与上传顺序、同名替换、错版／跨会话、历史重载、确认恢复与失败换版回滚。已退出的迁移只保替代见证，不重新列待实施；仍有消费者偏离时在唯一计划具名。精确原件摘要核对继续保留，但不得用测试问题全文命中替代真实请求归属。M04／M02 具名预览的许可范围不在重构中扩大。

## 3. M03 逐源制图与正式结算

原问和有效修订决定是否需要逐源图。已唯一绑定的义务直接供料；存在真实选择时才需模型引用当前可用对象。当前 comparison_charts 的引文、对象／null 和缺省含义一并迁移：模型漏填、漏选或提交 null 不能撤回原问已确立的六图义务；只有用户有效不要图／取消／恢复才能改变分母。未绑定的真实语义保持待核及准确缺口，不能保存为完整。

删除 _comparison_chart_scope 的内部切句全等裁决，以及原文句式／制图词表决定当前义务的重复解释。保原文归属、日期合法性、真实业务范围和有效修订；无法唯一绑定时不以 startswith 或字符串 contains 自动授予范围。生产者、实际 SDK、直接调用、C14、终稿、B、审核、容量回退及冷恢复同包切到当前合同。

实际比较回执证明每源两日金额、绝对／相对变化和记录数；图表核准确 producer、回执摘要、字段、两窗、版本、purpose=evidence 和可访问原件。六图可在已核比较后走现有有界制图路径，不新增 C14。缺图或仅探索图时保合法比较并逐源列缺口；错源、错指标／窗／版与失效图不能签完整。

### 3.1 先行投影与正式组成

原问明确要求、在有效范围内且由唯一有效回执证明的成员，由宿主纳入正常草案。模型选择额外产品及表达；冲突候选不能自动合并。先行工作台、正式组成、B、审核不可用及提交失效共享成员资格，分别记录“先行可见”和“正式完整”。产品槽、默认资格、说明文字从同一绑定生成，不沿历史推理或跨帧槽号决定资格。原问分母不由工具附带输出或执行步骤重定义。

## 4. C06 精确续问和改写

CanonicalAnswerOrigins、answer_source 与 continuation_view 按本轮所选业务、精确 AcceptedAnswer、原字节及需要的正式成员取材。用户只问合计时不多送行数；显式累计才读取适用的多轮组成。主模型选择实际业务／原答、范围与受众一次；唯一定位可机械供料，不把标题、latest 或摘要当身份。

普通改写沿准确原答提供正文、事实、方法、限制、未完成项和证据等级，不依赖本轮再生成 canonical_claims，不重算、不要求 prepare／再次选答或强制分页。显式历史详情读取保原权限。A 给甲、B 补乙、C 累计须从实际正式成员承接，不能以整答状态或最近一答代替组成。

主请求、终稿、B、审核和回退使用同一取材集合。真实换版、撤回或规则变化只影响依赖它的成员；独立新题不自动继承旧缺口。准确原答 ID／SHA、当前读权与适用性继续严格核验。历史数据可读不等于恢复退休运行协议或旧执行许可。

## 5. 分步验证、旧权退出和整包出口

先按职责确定生产者、SDK、全部正常／直接／恢复／失败及持久消费者和独立判据，再静态完成清理及完整实施；依 §6.6 阶段报告获用户明确确认后才运行验证。实施期同步迁测试程序，不以短批边跑边补设计。原始失败回包不改字节；旧协议在旧合同下解释当时失败，当前实现用原业务输入及当前合法合同验证替代，不为重放恢复旧协议，也不把改过的原回包签自然通过。

| 反例家族 | 当前合同的独立判据 |
| --- | --- |
| 原文与公开合同 | 本次 M03 连续超集、合法短／长区间、明确否定后恢复、多对象／日期、附注、确认答复及伪造区间；实际提供的合法形状与真实消费者一致。 |
| 授权与依赖 | 批后派发、批内／分轮、已成功派生产物、失败前序、独立兄弟动作、错源／版／会话、未批读写；依赖阻断零效果且有一次配对反馈。 |
| 产品与完整性 | 12／120 漏选、只算 12、不同范围缺口、六比较／六正式图与探索图、M04 三日／换版、未请求附带产物不扩大分母。 |
| 原答及公开消费者 | 精确／远距／累计改写、原卡恢复、停止竞争、冷压缩、刷新和 Markdown／HTML 下载核同一 AA；旧 AA 不变、零重复计算。 |
| 审核协议及开放语义 | 错／漏槽、过长／非法返回与保存失败保原拒绝；“合计／均值／标准差完全一致”、常数序列方法误判及更强假设命题矛盾按原内容判据独立失败。不能靠目录变化宣称消除语义错误。 |

固定作者必须覆盖合法措辞／顺序／引用范围变化，不能与生产代码共用同一切句或选择算法作为唯一 oracle。迁移原行为 ID、原输入、独有断言及安全拒绝后，删除旧作者、重复断言和退休入口。沿现有八个测试驱动的各自角色更新，不预设删除驱动或另建平行验证系统。旧 88 失败／158 未完成、N3 Slice3 基线见证按唯一计划逐项承接，不用相同失败集合代签通过。

静态与动态证据共同证明旧决定退出：已退役的实现、合同、文件、转发和接线同包删除；正常、直接、恢复与失败路径均不能进入。原问、回包、版本血缘及 AA 原件作为数据保留，现行读取不授旧执行权。行数和依赖计量仅用于检查职责变化，不设绝对净减门槛。

## 6. 当前收口包的职责与验证

本节替换此前“继续局部修复直至就绪”的推进方式。保原六项职责，以完整业务决定为细分单位，先清理，再全消费者直迁，静态阶段汇报经用户确认后测试。本文只规定设计，当前任务、字节、历史三分和下一动作只见唯一计划 §7。

### 6.1 五条横切规则

1. 原问、有效修订与规范身份唯一。真实原文区间按 §2 核验；可机械绑定时不强制模型抄写。准确 ID／SHA／槽／数值／类型不模糊处理，未决语义不能按产品、步骤或字面近似补造。
2. 以完整职责替换。一个决定只有一个属主，所有正常／直接／失败／恢复／持久消费者同时切换；退休代码、合同、转发、旧作者同包删除，历史原件仅作数据。已退出／仍在线／自然未证只在计划 §7 维护，不能不断重开已退出任务。
3. 减量按完整职责计。迁出、原地改写、新文件、schema、辅助实现一起记生产净变化，测试和封存分列；不能以目录变小、删注释或删保留能力证明简化。新增判断须说明原属主为何不能承担、替代哪个旧判断及全部消费者；无法说明先讨论。不设任意行数配额，不新增为控制体量而运行的门禁。
4. 流程沿现有 AgentLoop、Registry、原业务／确认／回执、TaskManager 和 AA；分支／循环包括咨询、纯操作、探索、歧义、改写、换版与停止恢复。不新建总控制器、分类器、关系理解／写作 Agent、事实库、账本、权限缓存或第三套任务框架。
5. 政策及证据层分开。一次 C14／B／审核、确认、权限、方法及预算保留；派发核当前权限，发布核真实效果，提交核当前版本，冷读核原件，各自必要检查不删除，复制的解析／领域判断不重复。开放语义独立验收，局部通过、静态齐备、本地整包与自然签收不互代。合同或目标调整先讨论。

### 6.2 六项职责与全部入口

| 同包职责 | 唯一属主及保留功能 | 直接切换与退出 |
| --- | --- | --- |
| 原问／业务／来源 | request_context 持原消息；request_requirements 归一真实提议、确认、修订与当前版本；上传票据归 session/uploads | start／continue／replace／withdraw、公式 mapping、necessary_scope 及存量同版记录一次归一。所有发布／C14／历史消费同一投影，不重复解释问句或把确认答复当原问；见 §6.8。 |
| 准入／执行／恢复 | Registry 实际合同；execution_authorization 许可与依赖；Loop 实际编排；confirmation 真卡与控制 | 同批／分轮／直接工具、失败反馈、冷热恢复与预算核同动作；退出重复解析、依赖级联计错、rootless 执行预算恢复和普通待办夺分析计划；见 §6.3、§6.9。 |
| 回执／产品／完整性 | 原工具回执；facts 原件；native 封闭语义；deliveries 成员匹配；任务效果仍归 operation_effects | 先行可见、正式必答／额外选择、图表、B、审核及失败交付同源。工具输出不定义业务分母；任务状态／effect 与已核业务测量不相互代签。 |
| publication 完整分层 | 合同、事实、成员、快照、表达／一次审核、提交单向分责，runtime 只编排 | 全目录及所有调用者按 §6.3 处理，不用换目录、函数内 import、re-export 或隐式回调保旧决定权。 |
| SDK 结构压缩 | Registry／快照按用途投影实际合同与证据 | 主／C14／审核及实际辅助用途、工具发现、恢复共迁；纯减量与结构变更分别举证，见 §6.4。 |
| 会话／公开消费者 | 会话历史／RunStates／AA 事务和准确原答读取；任务可见性按真实 scope；页面仅投影 | 普通输入、独立新题、短继续、原卡、停止、压缩／冷读、六图及 MD／HTML 真下载一致；不拿缓存、latest 或活动任务代替当前请求。 |

普通 task_tools 不生成／替换分析计划，TaskManager 保原单存储与作用域，workflow_projection 只投影已核 AnalysisPlan。保原普通字段及单／批／依赖模式，系统计划绑定只由宿主事务写；不能把有用普通任务元数据全部删掉或静默清洗非法参数。普通 task completed 不证明分析完成。

### 6.3 完整 publication 符号归属与断环

下表为目标归属，不是完成声明。清理／迁移从当前实际代码出发，已迁好的职责只核剩余消费者，不重新实现。优先复用现有属主；文件变小不算职责退出。

| 当前符号／职责 | 目标与必须删除的旧判断 | 必迁消费者及静态复核 |
| --- | --- | --- |
| turns.current_request_root／ensure_request_root／current_request_message 等定位 | request_context 唯一定位，底层不导入 publication 编排、产品或审核 | turns、义务、原答／续问、许可／确认、CLI／Web／冷热恢复；原身份及原文不变，无旧转发 |
| request_requirements 的测量／比较／图／修订与多路提议 | 本模块唯一归一原义务，复用已有 kind／scope；原文真实性和业务含义分开；删消费者再切句、重复抄写和业务默认 explanation | analysis_flow、interaction／确认、C14／本地许可、图表、requirements／deliveries／presentation_scope、AA及冷读；全原问与兄弟不丢 |
| Loop._suspend_for_confirmation_request／_request_confirmation_candidate／_resolve_runtime_confirmation | 候选构造与版本／选项／幂等更新归现 confirmation；Loop 只调用暂停／恢复。纯 record-only 组件直接用服务，不恢复执行预算；退出 _rootless_control_checkpoint 及专属分支 | 正常主循环、CLI、HTTP／SSE、直接组件、业务／口径／附件卡、并发与冷热恢复；保零额外调用和同一原预算，不以组件转成新用户请求 |
| Loop._capture_tool_execution_binding／_record_turn_tool_result／_invoke_tool_prepared | Loop保一个真实派发编排链；动作／来源纯归一复用operation_contracts，换源尝试／回执对原义务的更新归request_requirements，图失败归deliveries.record_chart_delivery_failure，回执数据写入沿AnalysisState.add_tool_receipt及现有原件保存。Registry／许可守执行边界，TaskManager测量步骤在真实回执到达推进，正式假设步骤再消费§6.8批准的同次审核AA片段；Loop不再逐工具重推数据来源或直接重判业务 | 调度串并行、直接工具、所有工具效果、失败原件、TaskManager、提交／冷读及安全消费者。删除重复领域解释与只写不读 pending_text_events；不新造执行控制器 |
| task_tools 普通 task_create／update 与 _ensure_llm_plan_for_batch | 普通任务不造 llm_plan、不隐式绑定 spec、不改活动分析计划；删除 _incoming_has_explicit_plan 对系统计划的越权通道及普通任务一概阻断。TaskManager 保系统计划不能被非结构来源替换 | create/get/update/list、整数／批量／依赖、工具发现／实际SDK、scope、任务显示／Web、效果／审核、冷读／存量迁移；无全局最后session回退 |
| create_workflow_tasks_from_spec 与 commit_analysis_plan／workflow_projection | 业务提交事务直接投影已核当前计划；相同登记状态不在 tools 桥接及 projection 再各判一次，消费者切完删除桥接 | AnalysisPlan 提交／回滚、注册步骤、独立／synthesis／全部原模式、task scope／ready／closure及原独有断言；保当前计划／SHA与输入验证 |
| native.operation_spec／OPERATION_TOOLS／INPUT_OPERATIONS 及效果 | 纯操作合同归 operation_contracts，原件效果归 operation_effects；底层不得调用请求定位、产品目录或 runtime | 工具声明、许可、RequestFrame.accept_source_effect、native／提交、普通与动态任务效果；实际参数／前后状态和实例不被重造 |
| contracts／facts／native 的来源当前性 | facts 原件读取、source_scope 纯来源／版本／范围核验，不能由合同回调 native | contracts 纯结构、facts／native／products／source_units、AA／冷读；错源版路径拒绝不丢 |
| products→runtime 的原件／信任／历史过滤 | 原件验证归 facts／source_archives，产品资格归 products，请求适用性显式输入；删除回读运行层造当前权威 | 正常／直接 products、快照、TaskManager 事实投影、提交／导出、材料重建；同回执同资格 |
| requirements.bind_requirements ↔ deliveries／presentation_scope | requirements 只映射已归一义务；deliveries 唯一成员匹配，presentation_scope 投影；删除各自再推原问／重建分母 | 快照、默认成员／额外选择、PreparedDraft、一次审核、失败组成、工作台／续问；实际交付与已计算分列 |
| runtime 快照装配与 HostSnapshot.freeze 域入口 | snapshots.freeze_host_snapshot 统一域装配与事实／义务校验；contracts 只保不可变结构与编码，不回调上层；已删旧入口不恢复 | 正常／直接构造、解析、主模型、B／审核、提交／序列化／冷读；直接入口不能绕过域约束 |
| 假设逐候选 execution_context | snapshots共享上下文，纯严格校验消费明确计划／来源／实际回执／claim_bases；原审核执行适用性复用hypotheses.candidate_execution_scope，准确原审片段与候选快照同源，不以候选原plan ID代替当前计划／整步骤；删旧嵌入及回填 | hypotheses、快照、主请求、workbench、review_view／live_review、任务、原答／续问及容量／恢复；保逐候选允许集合、原整步骤不变的追加计划沿用及证据强度 |
| answer_source／continuation_view 与 turns／runtime | 准确AA及逐成员适用性归读取属主，请求定位归 request_context；当前快照由调用者提供，删除反调运行层 | 普通／精确／远距／累计、原卡／主请求／B／审核／失败、压缩／冷读／导出；同原字节、零重算 |
| audit ↔ live_review、answer_references ↔ audit | review_contract 纯返回／槽／上限，review_sources 引用清单；audit 只编排原一次裁决，live_review 处理片段 | 实际审核帧及返回、B、Service；准确槽／证据、局部坏段及不可用，不二次审核 |
| answer_references ↔ illustrations／program_arithmetic | 共享纯数值／字面归 numeric_literals；高层表达编译调用底层，底层不回调总入口 | 知识值、示例、封闭算术、零／未知／精度及全部原模式；散文不升级事实 |
| runtime／turns 提交、恢复和导出 | turns 保当前RequestFrame／终稿及一次B；runtime 只调用已核快照、组成／审核与会话事务，删除第二套请求／成员／取材／完成判定 | 同步／SSE、容量／审核失败、保存／回滚、取消／迟到、刷新／冷读／下载；同AA及唯一终态 |

全目录都在覆盖内：contracts／numeric_literals 保纯结构；facts／source_archives／historical_documents／history_origins 保原件；native／products／source_units 保唯一语义适配与目录；requirements／deliveries／presentation_scope 保用途与结算；accepted_answers／answer_source／continuation_view 保准确读取；answer_references／answer_expressions／illustrations／program_arithmetic／renderer 保表达；review_contract／review_sources／review_rules／audit／live_review 保一次审核；turns／service／runtime 保帧准入、组合和提交。其余当前文件和新增同职责文件也计入，不凭未列名跳过。

依赖方向：规范请求与真实执行输入→事实／原义务→成员→快照→表达／一次审核→原事务→公开消费者。拆 execution_authorization 的纯规范化／引用解析仍保私有许可身份及实际来源复核，不因缩短闭包暴露安全权威。不得增加仅为搬代码的Facade／Controller、第二类状态或执行缓存；若必须新增承接现有完整职责的文件，先在本计划写清替代符号和全部消费者，不边写边加架构。

### 6.4 SDK：纯减量与合同迁移

| 类别 | 允许变更 | 必需证据 |
| --- | --- | --- |
| 纯减量 | 重复说明、相同用途重复证据／详情、重复序列化去除 | 同一实际出站帧配对，合法／非法参数集合、必填／枚举、确认卡、发现与首次必要详情、C14／派发不变。不用宽 schema、关键词隐藏能力或漏证据省字节 |
| 合同迁移 | hypothesis_execution_contexts 共享引用、原问义务机械字段省略／统一提议、task_id有界前序引用等当前必要变更 | 明列生产者／公开schema／校验／SDK／审核／恢复／持久消费者，旧字段与回填协议同包退出；严格类型及权限保持。不能称“同合同压缩” |

共享上下文仍由宿主在同一快照生成 execution_context_0 等映射，每 hypothesis 只持 execution_context_ref；按实际内容、计划、来源版和所需claims证明相同时才共享。严格核引用存在、当前会话／快照、候选计划、逐项输入、真实执行、claim_bases和每候选读取集合；原 validate_hypothesis_execution_context 实质不删，旧原件保持字节但不授当前许可。

56,226重复字节只是 ca06675 原样本参考。原 M01无文件、M02拟合、M04分轮、M05精确改写、M06三卡的主／C14／审核及实际辅助用途，用真实LLMClient固定传输捕获实际SDK帧重测，和纯schema检查分列。共享定义仅在既有Provider支持且实际提供合同等价时使用，不为本轮启动Provider取证。先去已证重复；不预报usage、自然首次合法率或实际提速，字节／估算token／实际用量分别报告。

### 6.5 测试、程序与删除同职责迁移

| 删除／替换对象 | 保留行为及新属主 | 全部消费者与退出证据 |
| --- | --- | --- |
| task_tools._step_subject／_step_description／_ensure_active_plan_for_spec | 真实标题与已核计划投影仍由 workflow_projection | 当前源码／scripts／测试及动态字符串／monkeypatch引用核完删除旧辅助；不把原标题或任务行为删掉 |
| TaskManager.migrate_legacy_session_active_plan | 旧数据可读；当前新实例数据迁移不改变旧计划／状态含义 | 唯一旧测试迁为历史只读／当前恢复独有行为，删除旧运行迁移入口及调用，不按旧pending强制supersede |
| complete_matching_tasks_from_evidence 与 record_evidence旧完成接线 | 研究注解／保存效果保留；真实回执到达由 reconcile_deliveries 推进 | analysis_flow、旧evidence／stage／scope测试直迁真实回执；删除同义转发及用注解触发完成的观察器；不能由confidence／label解锁步骤 |
| _ensure_llm_plan_for_batch／_incoming_has_explicit_plan、普通任务阻断／全局session回退 | 普通单／批／依赖与字段语义；系统计划与scope保护保留 | 工具／Registry／SDK、TaskManager/list／显示、CLI／Web、effects／审核／冷读同时切换后删；不先放宽active分析计划保护 |
| Loop.pending_text_events、恒真buffer_text_events旧分支及无用局部 | 提交前不公开草稿，提交后只发同一AA | 主循环同步／流式、停止／断流、拒稿／一次B及保存先后独有断言迁到真实入口；删只写不读缓冲，不恢复自由正文fallback |
| Loop._rootless_control_checkpoint及专属预算恢复 | 正常卡规范请求、原预算；纯record-only组件直接确认服务 | CLI／HTTP／直接组件／冷热、伪native脱根与旧卡反控迁到当前边界；删旧执行入口，零额外C14和预算重置 |
| create_workflow_tasks_from_spec中重复登记与桥接 | 已验证业务提交事务及 workflow_projection | commit_analysis_plan、scope／step、直接安全／失败回滚／任务显示、原观察点一起直迁；保真实当前计划校验，不以转发保旧API |
| 复制的原文／动作／引用／成员判断 | 请求／授权／成员各一个规则实现，必要时点各核明确边界 | 主／C14／直接／恢复／B／审核／冷读／提交同迁；正常及回退均不能进入旧裁决，不能用动态导入隐藏 |
| 旧protocol作者、理想全选、共享生产切句oracle及过期错误码断言 | 原输入／独立业务真值、方法／模式／数值／权限与独有反控 | _NativeProductModel／Scripted／Switch、component、native_terminal_draft与八驱动各按其真实角色迁。组件不叫正常链；unknown输入不得统一accept；already_executed以实际副作用判，不倒逼新guard |

先复核实际调用者再删除，活职责先直接替换后同包删除。已退役死模块、旧意图／Controller／legacy_analysis仅查不可达，不重新列任务；golden_answer_runner有质量CLI消费者保留。既有八个驱动角色不同，不预设删程序。原180／77及模式映射在既有清单更新，独有断言随迁，无新平行计划或审批台账。phase=legacy等名字若仍代表当前无分析计划访问域，不等于已退休实现，不能按名字删权限。

### 6.6 职责分步与实施验证

本表替换此前S0—S5推进顺序。用户已明确恢复S0—S3实施；测试仍须S3阶段汇报后另获明确确认。实现期间迁测试代码但不运行产品测试；不拿多轮短批推动临时设计。S1先删明确无当前消费者或无效的接线；仍有必需消费者的活实现列入S2直接替换后当场删除，不先造成断链，也不拖到测试或N5。

| 步骤 | 必须完成的内容／产物 | 明确停点 |
| --- | --- | --- |
| S0 保护与统一现场 | 核主目录／n2c／s12的HEAD、索引、dirty、原件和需求；按具名差异区分已含／独有／冲突／退休；保全后整合主工作区main，三文档及必要依据／证据一并迁，只有一个当前计划和写入者 | 本轮已恢复整合；不得整包照搬s12、reset／clean、整树覆盖或回收。既有必需行为无法由既定合同表达时，此时先讨论，不以无授权代码补洞 |
| S1 职责级清理 | 删除明确无消费者、退休辅助、重复转发和无用缓冲；活职责在新消费者直接承接后同包删除；同步迁测试程序与独有断言 | 形成“清理检查点，未验收”；无功能证明不称干净可用，不删原始证据或必要安全边界 |
| S2 完整实施 | 完成§6.2六项、§6.3全符号／目录、§6.8／6.9合同、存量任务、SDK及§6.10全部消费者。清理和替换在一个包，但不继续增加未经讨论的语义分支 | 只做实现和静态核对，不运行回归／HTTP／浏览器／模型；有合同、权限或目标调整先停相关工作讨论 |
| S3 阶段报告与静态复核 | 按每业务决定给保留功能、依据、新属主、存储字段、实际调用者、旧符号删除、正常／失败／恢复／持久路径、原行为和待用独立判据；核完整职责体量、候选及未解项，独立静态评审先过 | 必需项未齐不称实施齐备；齐备只代表静态迁移。向用户阶段汇报后必须等待明确确认进入测试修复，旧调用授权／换会话不等于确认 |
| S4 本地验证与修复 | 用户确认后冻结实际源码／测试／配置／输入／依赖／导入／索引。先预定具名正反例，再全部受影响相关消费者；保原始失败及当前合法替代，分类实现／观察器／合同／环境／未到 | 实现偏差按已定合同修；观察器保原业务oracle；合同缺口回讨论。变更重冻及复验，不拼前候选通过，不因局部绿签整类 |
| S5 同候选联合出口 | 同一最终候选原13CSV／20问／3卡、两邻例、C04–C12、相关离线、安全／持久、SDK两类、实际浏览器／冷读／六图／真下载及最终独立评审 | 所有必需项到达并合格才签本地，N2／N3／N4另按原出口；本轮真实模型／推送仍禁，无新授权不自动前移诊断 |

### 6.7 同候选验收、早期反馈与未决政策

本地§4.4及N2／N3／N4标准沿唯一计划与[完整用户链§5](2026-11-16-full-user-chain-repair-design.md#5-同一候选的完整本地验收)。最终候选要同时证明原行为、全部消费者及旧决定退出；完整离线全库仍归N4，本包先验实际受影响相关集合。原5794加新增的collection变更须逐项保独有义务，不以删失败／改输入／减少模式过关。

实施齐备、静态评审、定点通过、HTTP、实际浏览器、本地整包、真实Provider与部署分列。原输入及oracle固定，响应覆盖／可计算完成各100%；原内容五维及核心错值／必答遗漏／无据升级／合法内容误拒保原失败判据。静态删除、零互导、目录净减、合法schema、审核accept、一次AA或自然单链都不能独占完成权。

当前S0—S3实施已恢复，所有测试仍禁；完整实施与S3汇报回顾后获用户明确确认，才进入本地测试。旧§4.8.3早期反馈政策不能越过当前暂停和就绪；后续真实诊断另需具名用户授权、预算、候选及宿主审批，不重新解释已消耗授权。一次C14无法表达真实必需后继、权限／审核／确认／方法或预算必须改变时，带原问、准确动作和拒绝对照先讨论，不改范围许可／补C14／增加模型层。

### 6.8 原问义务的唯一归一合同

原消息和有效业务修订固定分母。request_requirements在现有原请求／业务存储内持规范义务投影，复用已有DELIVERY_KINDS、normalize_delivery和business_scope_schema，不新造通用intent／relation对象、完成账本或理解调用。

2026-11-21 实施中用户明确批准：仅纯操作可用 `start_analysis(datasets=[], obligations=[{kind:"operation", action_index:...}])`。每项必须引用同一完整 SDK 响应中已有、无需数据来源的真实规范动作；不能混入测量／解释或借空来源执行数据操作。归一后的提议统一存入规范原请求 `request_obligations` 投影，数据业务的提议也直迁同一字段；不以虚拟 dataset／空字符串分组、不留第二份绑定。此路径不创建数据分析计划或分析执行任务；原一次 C14、原权限、真实副作用及一次语义审核保持。正常／直接工具、失败、恢复、持久读取、发布、SDK 和作者同步迁移；旧嵌在来源绑定里的提议在本包删除。

| 输入来源 | 归一规则 | 不能授予的权威 |
| --- | --- | --- |
| 原问唯一可机械核的来源／原量及既有绑定 | 使用准确原文区间、数据身份、指标／窗口／限制；同义连续区间归同一义务，已核信息不重提 | 不能靠新关键词表猜开放业务或自动许可 |
| start／continue.obligations | 只提尚缺kind／scope；宿主绑定唯一原文及来源；操作action_index指向本响应已提出的具名规范动作，长代码和完整参数只取该动作 | 不是真实用户确认，不写confirmed necessary_scope，不从执行步骤扩原问 |
| measurement_mapping公式提议及同业务存量有效记录 | 明确算式变体已有业务含义，复用同一归一；真实所选公式及当前来源仍由原卡核 | 名称／尺度／字段类型只是来源属性，不自造结果义务；不要求再次start提同一含义 |
| necessary_scope真实卡及有效范围更替 | 仅按准确原文／业务／选项／版本更新具名项，保未覆盖兄弟与旧答 | 引用整问不等于整问已确认，skip／cancel／未选／错版不封闭范围 |
| 历史继续、readback与准确AA | 本轮只取需要且仍适用的原成员；义务、原字节、方法、限制与未完项随同供料 | 不按latest、整答状态或当前工具重建分母；旧已审内容不冒充新计算 |

各输入归一一次，provenance保原文、版本、提议或确认身份。派发、产品和发布消费相同投影；requirements只映射发布用途，deliveries匹配真实成员，presentation_scope只投影。删多处切句、重新定位及selection决定等级的替代路径。已退出的临时等级补丁不重新实施。

唯一来源／原文可机械绑定时，省source_text／dataset不增加握手；显式引文须真原文、唯一出现、有效修订。多源完整scope保全部来源，内部声明分组键不能缩读取域；真实多解交主模型或原业务确认，不能猜第一表／最短句。缺业务含义准确向主循环给当前合法形状及路径，原问与已合格结果保留，不默认为解释完成、不归咎缺用户数据、不让用户批准技术字段。

业务未决的range不得默认explanation；纯知识、已明确解释和纯操作保持正常，不一律强建数据业务。原问语义、提议是否适合、开放文本覆盖仍在现一次审核；业务提议部件只裁其含义，原问部件核实际完整保留的覆盖。完整原问只提供一次，提议用准确锚点及规范范围，不重复展开全证据或引入新返回字段／审核调用。额外错误提议被拒不扩大原分母。

宿主独立核结果／效果等级、真实成员和正式交付。只选claim／effect／漏选都不改变原问：探索Python不能签专业测量；明确要求原始程序输出的原问仍可用；合格原生加额外探索不被污染；只计算未交付不能签完成。ratio_of_sums与sum／difference不可互换，保合法方法及原派生血缘，不能改正确数值来适配错误提议。任意开放语义误报仍有可能，不能承诺机械结构消灭全部错误accept。

确认顺序与业务完成分责：字面控制区间只作定位，真实RESOLVED卡及准确执行检查点由确认投影统一证明；删除confirmed_scope_control多处缓存／重建／再比较，不能让它独立决定许可或整问覆盖。具证豁免仍保原边界；未覆盖文字交现一次审核，不扩大句式表或擅改豁免策略。

C06同规则：quantity及sum/mean的真实metric由模型提出，当前准确AA／业务／来源／原问唯一时宿主绑定；rows无须metric:null。多答、多源或同统计多解不猜，显式ID／SHA／版本／引文及披露范围保持严格。普通改写零重算并保旧缺口；新独立题不自动带旧未完义务。

2026-11-22 实施中用户明确批准 `kind=hypothesis` 的交付结算合同：以同一次既有审核后形成的正式假设片段及当前真实测量结算，不等待已无生产者的 `hypothesis_relation` 封闭事实。原问要求证明时，只有有据的 supported／refuted 可完成；原问允许未决／争议时，可交付 unresolved／contested 的准确状态与证据，不宣称命题成立。开放候选不是事实，审核失败／缺失不产生正式关系；旧已保存事实和 AA 仅按原字节及原证明读取，不恢复旧生产协议。生产、提议／必要交付、正常及失败发布、分析任务结算、续问和持久／冷读／导出消费者同包迁移，复用现有片段、一次审核、真实回执与 AcceptedAnswer，不新增审核、模型调用、账本或独立意图分类。证明强度与原问允许状态仍由原一次审核裁定，宿主核当前证据、正式片段及实际保留组成。

### 6.9 同 C14 动态任务引用和任务身份

保整数task_id；新动态形状严格为 {"producer_index":0,"result_path":["task","id"]}，其中producer_index为0—199内的整数，只用于task_create→task_get／task_update（包括原updates中的task_id）。索引指本次完整SDK响应零起始前序动作，模型不猜Provider随机call.id；固定唯一结果路径不泛化任意工具或JSONPath。

1. RequestFrame在排序／本地过滤／派发之前封存完整动作原顺序、真实call.id及响应摘要；schema、发现说明、C14、直接调用和恢复使用同一有界纯解析。
2. execution_authorization第一次C14冻结准确producer／consumer、原完整其余参数及实际提供合同。两者均获准才有依赖，不因工具名字、对象同名或目录存在获得许可；未就绪不伪造成功，不重开旧C14。
3. 派发只从同请求／同C14／准确生产call的唯一成功真实回执及原件SHA取int（拒bool）；核来源证明、当前session／project和任务instance_id，替换该task_id后再走现Registry、scope与权限。工具实现只见int，模型原始SDK参数保持原字节，回执保有效参数及原批准／实际call关联。
4. 创建前暂停：原未执行动作恢复后有新call.id／索引，仅参数完整一致且能唯一对应原已批producer时建立实际映射；后继引用必须指向本响应已成功真实回执。创建后暂停：复用原回执，不重create；已完成后继同样不重做。前向／越界／歧义、错call／字段、失败／未批／跨请求前序、未批后继和改参数拒绝。冷热均不补C14、不重置预算。
5. 引用结构与不可变证明还原共享一份纯实现，沿现authorization_contracts／operation_contracts分责，派发属主核当前能否执行，operation_effects核当时真实效果；保两个必要时点，不复制两套重建规则，不新增令牌／权限缓存。TaskManager持一份稳定实例及实际前后状态，读取历史创建事件不与后续当前状态硬比较。
6. 已执行判断复用原回执和已批动作身份，Loop输出原合法already_executed语义；动态适配仍拒绝绕过原动作重复执行。删测试只接受task_result_already_executed私有异常码的口径，不为让它变绿增加一套状态。实际回执数、任务实例、状态变化和额外副作用是独立判据。
7. task_create单个或批量恰一项提供唯一task.id句柄；原批量多项、已知整数更新、普通字段和依赖模式保留，多项不猜首项。若既有必测链确需同C14承接多项新ID而固定路径不足，S0先提交具名原问／动作／边界供讨论，不能实施中添加通用索引或改授权政策，也不能把batch=1称完整多项链。
8. 存量任务：TaskManager在受控事务中给现存真实对象一次稳定instance_id并持久，原子／幂等、scope不变；不能每次读取生成新身份、覆盖已存在身份或丢旧任务。此为当前数据结构迁移，不恢复退休协议；旧回执／AA不补造创建证明，删除后复用数字ID不得借旧实例。记录迁移前后摘要、对象数与失败回滚，测试阶段核冷重启。
9. 任务效果实际交给现有products／快照／一次审核／持久消费者，审核只见实际出站帧中的真实任务状态与统计，不读主模型私有缓存。普通任务完成不成分析义务，统计确认不能代签明确要求的任务操作；任务前后字段零值、空值及原更新默认语义不改。

### 6.10 全部消费者一次迁齐的核对范围

每行是同一合同的消费者组，不能只迁主入口；实际符号／所有调用点在唯一计划对应职责中记录，不另立当前台账。以下覆盖正常及回退，新增调用者也直接纳原行。

| 消费者组 | 必迁文件／入口 | 统一消费与独立判据 |
| --- | --- | --- |
| 业务生产者 | analysis_flow.start／continue／replace／withdraw、request_context／request_requirements | 全原问、准确来源、kind／scope、action_index，已有提议不重复填；语义缺料与用户数据缺料分清 |
| 真实确认 | interaction、confirmation.models／declared_measurements／service／runtime／continuation，session/uploads原对象卡 | 公式／必要范围／控制／附件原卡、选择版本／幂等／跳过／取消，原问不是确认回复，兄弟不被覆盖 |
| 公开合同／SDK | Registry注册／schema、task_tools、工具发现、主请求／C14／审核／实际辅助用途、measure_sdk_frames现入口 | 原提供合同和实际校验一致，唯一机械字段可省；正确类型、首次必要详情、工具可达不减 |
| 动作收集／许可 | RequestFrame.bind_proposed_actions、execution_authorization、local_analysis_permission、原执行预算 | 完整响应索引与稳定批准身份、当前参数／来源及真实前序，收集与派发同动作，零额外C14 |
| 实际派发／效果 | Loop实际工具链、Registry.execute直接安全、task_tools、TaskManager、operation_contracts／operation_effects、facts／native | 工具只收有效参数，原始SDK与实际receipt分开保真；当前scope／实例及当时原件分别核，普通任务不夺分析计划 |
| 产品／表达／完整性 | products、deliveries、requirements、presentation_scope、snapshots、turns、service、live_review、review_contract／renderer／runtime | 同分母、同成员资格、同实际保留正文，B／审核失败／容量不另造组成，闭合不由选择或任务状态代签 |
| 原答／续问 | CanonicalAnswerOrigins、accepted_answers、answer_source、continuation_view、原读取权限／详情 | 准确AA／SHA、义务及正式成员适用性、完成锚点／partial原因，普通／远距／累计和C06按需取材，零重算 |
| 持久／冷热恢复 | AnalysisState、会话history／public_messages、confirmation检查点／store、TaskManager、compact、RunStates | 原请求／义务／批准与实际call／回执／instance不丢，存量迁移与停止／保存回滚，旧许可不授新请求 |
| 页面／CLI／公开 | REPL、Web agent_manager与chat/resume/session/upload/export、task_display／任务接口、app.js工作台与真实下载 | 全部只投影当前正式身份及真实控制；咨询／新题／返回旧题、确认／停止／六图、刷新／冷读／MD／HTML同AA；不为本轮改通用视觉 |
| 测试／程序 | 共享_NativeProductModel／Scripted／Switch、component/native fixtures、原八驱动、180行为及77能力模式映射 | 原输入／原数值／方法／权限和独有断言保留，组件与正常SDK证据分层，实际LLMClient固定传输不称真实Provider；旧作者／注入点／私有码断言迁完删除 |

静态阶段必须逐组查正常、直接、失败、恢复及持久字段和调用去向，给出删除与未解；不能仅搜不到旧函数就签完整。测试阶段对同一候选逐组到达，独立评审核实际拟派发与保存内容，任何必需缺口限制下一步与完成声明。
