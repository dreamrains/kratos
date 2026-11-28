# 测试系统、配套迁移与PRD分类补充审查

日期：2026-11-28，Asia/Shanghai。基线为e7ab24ba及原17项源码／测试修改。本轮静态读取当前代码、既有运行原件、tmp三份PRD草稿和用户指定的[审查过度设计与未完成项](codex://threads/01a21f54-ed5a-7022-b1e3-46ebb5c4dae7)。没有导入项目运行、执行pytest收集／测试、启动服务或调用模型；只更新文档。原结论见[最终综合分析](2026-11-28-final-diagnostic-and-frozen-contract-review.md)，任务与完成状态只归[唯一计划](../superpowers/plans/2026-11-04-requirements-convergence-plan.md)，具体消费者补入其附录B，不另建实施清单。

## 1 直接结论

**上一轮已经覆盖方向，但没有把测试系统和配套迁移全部写到足以直接实施的粒度。** 原96项、22节和106条旧测试记录保追溯，不等于已经列全执行辅助、固定作者、SDK适配、成本观察、HTTP／浏览器驱动、配置和持久读取的联动。尤其“helper不能复制执行”“观察器解析一次”需要明确具体副本、活消费者与独有断言的承接，不能只作为整改原则。

当前有明确过度设计：辅助层拥有第二套生产流程；字段观察包装重跑整条用户链；同一正文反复解析；为旧作者／授权协议维护大量派生适配；测试执行旧源码以证明新路径；读取辅助暗中写数据。也有不应删除的分责：算法oracle、真实入口差异、字节篡改、确认／并发故障、冷读、浏览器、实际文件可用性与增量运行原件。

目标是让一项业务错误在适当属主可检出，原业务独有见证不丢；不是让所有断言都经过最昂贵的完整链，也不是将旧库改成参考后另建一套精简库。冻结作者合同不增加字段、解释器或恢复作者。

## 2 PRD草稿：借分类，不恢复旧政策

已核的草稿为tmp/real-diagnostic-20261128-remaining05/document-drafts下main.md、publication.md、context.md；完整原件已在本次文档证据包。它们分别按以下方式组织：

| 草稿 | 可以借鉴的分类 | 不采用的内容 |
| --- | --- | --- |
| main | 产品目标→九类用户旅程→核心能力→通用来源／数值规则→确认／会话→方法与模式→交付→证据／假设／建议 | “保一次C14、一次B”、原业务分母／成员证明等旧机制，以及将历史实现细节当产品成功条件 |
| publication | 成功定义→事实与解释属主→原问／变更→完整性／缺口→方法／详情→审核→历史展示→容量 | 将宿主义务结算继续当真值、旧专用成稿恢复和现已退出的机械保证 |
| context | 目标／非目标→CTX→DLG→发布与核心延续→具名用户链 | 将原C14供料、B、旧导出或业务事务回滚恢复为当前合同 |

正式文档采用**按功能域导航、通用规则只写一处、方法模式集中查表、跨域用户链单独验收**的方式。九类用户目的仍只追溯，不成为分类器或路由；不新增PRD数量、需求编号、能力或权限。方法的独有数值和拒绝条件不能为了缩表消失，180／77保原追溯。

产品PRD的功能导航连接输入／处理、分析方法、多源、证据／假设／建议、工具控制、会话、发布、界面及配置；发布PRD负责可见答复和保证变化，上下文PRD负责原话、有效历史、来源导航及控制。算法实现、消费者名单与运行步骤归设计／唯一计划，PRD不复制逐文件施工。

## 3 本轮实际核查与成本边界

[静态消费者原件](../../artifacts/frozen-contract-doc-update-20261128/testing-system-review/static-consumers.json)解析377份tests与scripts/testing的Python文件，不导入执行：

| 观察 | 当前结果 | 可支持／不可支持 |
| --- | --- | --- |
| native_tool_receipt | 593处直接调用、121个调用文件 | 说明迁移传播范围；不是593份独有业务，更不是全删许可 |
| native_method_result／native_method_call／kernel_request_frame | 分别100／264／131处调用，29／23／57个文件 | 需沿存活薄入口迁唯一执行属主，不能再发明另一套helper接口要求全部调用者重写 |
| 7个正文查询 | 386处调用、48个文件 | 当前查询会反复进入_read；可统一消费一次解析结果，不设全局可变缓存 |
| 直接调用test_* | 5处可解析调用点 | readiness确有纯观察重跑；其余有独有变体，需逐项合并，不能按名字批量删除 |
| 从tests.test_*导入 | 1501条导入项 | 说明共享fixture／固定作者与测试文件耦合；包含正常fixture，不等于1501份重复，不给全量搬迁指标 |

静态解析只覆盖可解析的直接调用，动态getattr、注册和运行工厂仍须反查。完整调用位置保JSON，作为源事实而非第二计划。

[既有p91原件复算](../../artifacts/frozen-contract-doc-update-20261128/testing-system-review/p91-observations.json)：已报告setup35.178秒、call3850.834秒、teardown0.596秒；2764条call报告中位数0.255秒，129条超过5秒合计2360.478秒，占已报告call时间61.3%。M03原完整链36.597秒，readiness包装同链36.580秒。这是中断旧批的局部成本，不能外推当前完整库耗时、全部测试根因或整改后的提速比例。慢的算法／模型本身未必多余，优先删除已证重复执行和观察工作。

## 4 具体问题、替代和能力保留

### 4.1 执行辅助拥有第二套生产流程

[publication_runtime.native_tool_receipt](../../tests/support/publication_runtime.py#L100)的automatic分支调用Loop；direct／Registry分支却手写_input_preparation_transaction、admit_native_call、暂停、bind_turn_owner、ToolResult转换、_record_turn_tool_result、finish和异常分相。这是有代码证据的责任重复，不是因为helper长。

删除辅助自有的生产编排，必要步骤归现有Loop执行属主；薄辅助只供独立输入、选择真实入口及观察真实回执。保direct的注册func、Registry参数／hook／timeout和automatic完整调用入口差异，以及data／tool／native实际返回观察。不允许三种route都偷偷变成Registry，或用helper预填许可制造正常入口。

完整消费者除四个公共薄入口，还包括publication_inputs、publication_records、hypothesis_cases、slice3_publication、workspace_scope、offline_tool_surface_smoke。旧execution_authorization辅助随C14退出，不保空实现或all许可占位；其中跨会话／错版／真实读取边界的独有断言迁活属主。详见唯一计划附录B.1。

### 4.2 固定作者、登记与证明辅助继续包着旧产品

[execution_authorization.authorization_response](../../tests/support/execution_authorization.py#L12)会按公共请求给sources和files补上传路径／SHA，提供理想的授权回包。这可以证明当时接口编排，不能验证真实模型会给同样许可。本次诊断恰好暴露了这个差距。退出该作者及submit_authorization识别，不将补票过程改名为新作者步骤。

publication_runtime、m05_transport、rewrite_author、component_drafts、canonical_plan、plan_inputs、source_units、n2_browser_author及脚本Matrix作者要按冻结Markdown、可选引用和六种派生迁核。旧purpose／runs／repair_of／任意presentation／业务登记不再进入生产语义。固定作者只消费被供给的公共工具结果／旧答页；不得读Loop私有状态得出黄金事实、偷偷执行宿主操作或依据主模型选择生成验收分母。

[audit_return.document](../../tests/support/audit_return.py#L24)是固定裁决的格式构造器，按return_contract裁字段；[review_contract_author](../../tests/support/review_contract_author.py#L11)还把correct／reject改写为当前词。不能据此认定全部测试无效：它们明确区分fixture元数据与模型原回包。需要明确两类用途：正例可构造合法回包；模型非法字段／缺command／重复键／错误身份负例必须走未经构造器过滤的原SDK字节。保同一次审核，不让测试把坏返回自动洗成成功，也不因此添加第二审核。

### 4.3 观察器把查询变成重复全文处理

[rendered_text._read](../../tests/support/rendered_text.py#L39)每次建Markdown parser并解析。visible_text、table_rows、has_pair、has_number、has_numeric_literal、has_record、has_matrix_cell又逐次调用；has_number在表未命中时还会为正文再解析一次。365点／整矩阵反复查值会放大纯观察成本。

每个答案／准确跨度由调用者解析一次，七个查询消费解析结果。不同答案／跨度分别解析，span_text保持精确位置读取。旧字符串自动重解析分支同包退出，48个调用文件全部切换；不新增全局缓存、HTML真值或浏览器模拟器。原日期、负数、未知、表头／完整矩阵等独立判据保留；Markdown解析结果仍不代浏览器显示。

### 4.4 五处“测试调用测试”要逐项处理

| 当前调用位置 | 独有差异 | 推荐处理与保留 |
| --- | --- | --- |
| test_n2_review_readiness.py:83 | 仅观察M01／02／03同一次真实请求字段 | 把请求／schema观察并入原test_n2_publication_simplification完整链，删包装执行体；普通Markdown和原审核合法／非法边界改成当前期待，不再等submit_answer |
| test_n2_multiturn_context.py:359 | omit_quote、omit_quote_source、rows_minimal三种指代 | 将独有原话／历史变体合并到同一参数化场景，保准确旧答／非latest／零重算；旧作者anchor字段要求退出，不因调用test而直接删三种业务反例 |
| test_publication_runtime_time_synthesis.py:217 | 正常链后追加真实快照与重启核对 | 原同一链一次执行后接重启观察，保baseline／save_only／no_save及完整aligned_data、零／未知、源版；不为冷读再执行完整基线 |
| test_scripted_current_review.py:288 | with_native／proposed_program_effect／effect_only与omit_quote／omit_both组合 | 并到该审核案例的显式参数层，保原生结果／程序效果的区别及无需旧机械锚点的原话承接；业务义务宿主结算要求退出，程序效果仍不等于分析解释 |
| test_slice3_session_continuity.py:793 | 旧协议只读之后验证当前skip链可用 | 旧结果原文可读／旧卡不执行和当前真实skip分别核；复用一次当前小链观察，不调用另一个test，不把历史执行协议恢复成兼容实现 |

“提取公共helper”本身不算退重；若基线与包装仍各重跑一次完整流程，只是换名字。独有路径应在一个合适场景中核，原条件及故障敏感性仍须检出。

### 4.5 方法矩阵和完整用户链分层，避免重复拆迁

C06当前已有3条业务链，F1当前已有product×coupon／both／missing数值与血缘矩阵；这两项是已写、待适配和完整验证，不再列“从头拆出矩阵”的新任务。F1每种独有产品／成本、两版源和完整父源不能按行数减掉。原方法的全部模式、单位／尺度／样本排除、独立数值oracle仍在原生产者层。

完整链用于验证跨职责：工具供给、真实执行、一次审核、实际表图、保存／冷读、卡／分支及下载；不把每个局部字段／参数／故障组合都乘上全部生命周期。direct、Registry、worker、sync／stream有独有接线差异时保代表；各层测不同错误不是重复。不新增“必须每个参数在所有入口全笛卡尔积运行”的要求。

### 4.6 读取辅助、生产读写和配置getter一起迁

当前snapshot_for_turn仍默认_auto_save；Loop._auto_save仍遍历有权数据并persist_dataset。source_units.unit_request／source_unit_disclosures／changed_original_data、native_publication_cases._s1_register、component_drafts.component_snapshot和plan_inputs.component_record也显式写数据或全量保存。这些不是测试断言成本，而是读／组装阶段承担真实持久化。

删除读时写和重复数据重写；数据及namespace归commit_ingestion／真实派生事务，消息／控制状态归实际变更边界，AA归正式提交。纯读不暗中创建“有效空来源”，已有缺／坏元信息仍未知。config.sessions_resolved等getter的mkdir归真正创建／写入位置，首次新建仍可用、冷热路径和配置切换仍正确。不能只删_auto_save却让fixture继续预写隐藏前置。

全部生产、support和显式_save调用在唯一计划附录B.2具名列出；保存故障、独立写者、空namespace、准确旧结果及图／数据文件读回各保原见证。业务历史事务回滚已缩减，实际加载／提交事务不随之消失。

### 4.7 测量适配不能改变被测对象

[conftest.record_sdk_frame_metrics](../../tests/conftest.py#L33)在ADAPT_AUTHORS=1时改AgentLoop.__setattr__，将非LLMClient作者替换成从另一个test导入的SDK transport；[measure_sdk_frames](../../scripts/testing/measure_sdk_frames.py#L66)正会打开此开关。这不等于正常测试或真实Provider测量。推荐让需要测SDK的现有场景直接注入显式固定transport，测量只观察真实请求；删除测量时全局自动换作者的责任。保SDK分片、实际请求／响应和主／审核区分，不用本地token估算冒actual usage。

[sdk_metrics.measured_native_calls](../../tests/support/sdk_metrics.py#L48)是显式启用，未配置就yield；cProfile与入口计数也互斥。因此不能称全库默认都被profiler拖慢。它依赖一长串私有符号，C14／展示槽／旧编译器退出时须同步更新实际被测属主，不能为测量保退休API或静默跳过全部观察。profiled wall不当正常吞吐，跨线程cumulative不编总占比。

conftest的Provider禁用继续保留。大容量离线默认只用于无关预算的测试；容量／提示测试须显式核真实配置边界及完整请求组件，不能借1000000 tokens默认声称真实模型容量已验证。C04新增配置消费测试核输入→持久化→重开→客户端→脱敏实际参数，不做推理档位时延对照。

### 4.8 历史源码执行和布局自锁不能成为新版本资格

[test_execution_code_fingerprint._owners](../../tests/test_execution_code_fingerprint.py#L21)执行历史Python原件，再独立加载authorization模块、追闭包私有函数并作性能比较；这是旧合同迁移实验，不应迫使新C14退出后保相同实现。其“旧算法相等／私有布局／历史性能”专属期待随旧机制退出；真实注册func／declare／input_fields漂移、同长度同mtime字节变化等当前有用反例按真实派发属主保留，不整批删“代码身份”。

[test_chart_display_title_never_becomes_file_path](../../tests/test_publication_runtime_chart_artifact_writes.py#L174)还有从tmp原visualization.py抽AST并exec旧_save_chart的original_preimage分支，缺原件会skip。该历史比较保为数据，当前collection只验证实际当前图生产者的路径隔离、恶意标题、真实PNG／HTML／文件失败和并发manifest；不执行退休源码为现行通过依据。独有攻击输入不删，静态“没有旧名字”检查只能证明退出接线，不能代正常合法绘图。

私有函数、源码读取或monkeypatch本身不是删除理由。提交前故障、worker内权限变化、同SHA不同绑定等内部时点需要这样的刺激。按其能检出的错误决定归属，避免把所有私有调用一刀切成过度设计。

### 4.9 runner与证据记录：保必要观测，删重复执行

现有run_regression与regression_evidence应继续使用；不新增测试平台、结果总账或审批状态机。

| 记录／控制 | 独有用途 | 本轮判断 |
| --- | --- | --- |
| collection.json | 本候选原生node集合、完整范围及差异 | 保；不能以收集代执行，也不把180／77作为每天重复运行180＋77轮 |
| events.jsonl＋阶段报告 | 中断时知道开始／完成和setup／call／teardown，立即定位失败 | 保；append／flush是中断可恢复观察，未测瓶颈前不删日志求快 |
| failures原栈 | 立即保存具体首偏离，敏感值脱敏 | 保；不能只保最终均值或按摘要合并根因 |
| result.json | pytest实际返回后的唯一总结，区分未运行／中断 | 保；本进程不能证明自己的OS退出，外层闭合另核 |
| JUnit | 工具互操作的原pytest报告 | 可保；与增量事件不是同一用途，不因此再实现一种执行／状态结算 |
| expected_collection与全库禁隐藏过滤 | 防误称全量 | 保；专门定点仍走quick，不能把减测试改成隐式ignore／skip |

quick固定节点、slow代表集、成本脚本selectors和EVIDENCE_ENVIRONMENT_NAMES要随退休合同同包更新；旧权限测试不能留成quick入口指向不存在节点，新增stream／配置也不能只在新文件中孤立存在。精确测试集来源为当前collection，历史9880等不是永远固定分母。最终全量继续真实执行当前全部保留测试，不能把有独立价值的旧库降为夜间参考。

### 4.10 HTTP、浏览器、固定模型和原始验收也必须迁

run_p08_http_matrix._check_turn_publication（记录动作名current_publication_assessment）仍从source_snapshot.requirements／requirement_outcomes计算passed和未完成，缺对象分支还用“下一步／请上传”的词次数判定；这与业务账本退出、语义审核及原问独立判据有直接冲突。继续保实际请求／来源／回执／内容和正式身份的观察，将宿主语义覆盖字段移出验收分母，原可计算项、缺对象正负及确认仍由独立oracle核。缺对象不能由调用被拒来证明。

run_p7_browser_rehearsal中的MatrixModel、P4_REQUESTS、旧C14作者、submit_answer、从测试文件导入的方案／hypothesis注册要同步；p08_real_matrix_contract、p08_scenario_audit、offline_tool_surface_smoke、dependency_preflight和tool_surface_manifest一起核活功能。原13CSV／20原问／3确认与真实依赖不交换，不能用另一套小demo签原矩阵；固定浏览器模型不提供自然模型质量证据。

SSE正文增量、声明隐藏、产品占位、草稿替换、输入排队／安全转向／迟到、分支、旧卡、正式保存／刷新和独立文件说明需要真实Web／CLI／HTTP／持久读取消费者。仅改后端作者／helper会漏主UI和冷读，测试中的no text_delta等旧期待也必须按草稿保证变化调整。已审正式末帧持久化、唯一终态和失败不冒成功仍保留。

独立内容评估加入M05常量列无据升级、审核漏悬空标签、M06正确卡并不补数据，以及非法review原回包。数值质量测量继续独立，不接回生产数量门；原错误评估参数／复制存储根／文档冻结误报分别修既有驱动，不以放宽生产守卫求绿。

## 5 与指定会话的取舍

采用其已获当前代码印证的删除点、p91局部成本、真实入口／故障差异和“不能按私有调用占比删测试”。其四薄入口153个调用文件已由本轮静态反查复现，具体调用保原件，不把数字当新增任务分母。C06／F1已拆、AA读取已有编码／方法缓存等更正同样保留；现有缓存不等于所有性能目标已满足。

不直接采用旧会话建议把load_execution_binding移入execution_authorization：最新冻结目标要退出该模块的独立授权职责，不能迁入一个即将退休的属主。保实际派发证明的现有职责，按本包真实消费者归位；不因模块依赖不好看增加总协调层，也不将单纯搬函数设为准入。

旧逐成员披露、语义义务机械结算、B／repair与业务回滚要求按最新裁决退出；保实际读权、准确旧结果、必要加载／保存事务。不能复制旧会话对这些保证的要求覆盖最新政策。候选显式传参仍是中等维护收益，不升级为授权整改前置。

不采用“每删一项重跑所有层”“先另建约30条规则库再把旧库降级”“只按mtime/size缓存有效资格”“仅验AA哈希就复用旧结果”。这些要么重复运行，要么改变现有真实边界。历史结果与参考会话不能代当前正常入口证据。

## 6 文档补充、下一出口和不确定性

本轮只补功能分类和完整迁移粒度：三PRD导航、核心设计验证分责、唯一计划附录B／原P5任务、统一验收、测试指南与操作规程；原96ID及原22节不增加，原180／77和作者冻结条文保持。测试支持文件／脚本将来随生产职责同包迁移，不为保旧fixture恢复旧产品。

本轮可证明的是具体重复体与实际调用点、既有原件成本和当前计划遗漏；不能证明整改后的净减代码、当前全库节点数／通过或响应时长。377仅为静态解析文件数，不是pytest collection。动态消费者、全部模式和故障敏感性仍须在实施候选中反查与验证。规则：有独有行为才保必要刺激，等价合并成立才删重复体；没有新增并行台账、兼容作者或测试专用旧执行路径。

后续仍沿唯一计划：先闭合所选完整本地路径，再具名授权的较早七轮真实协议检验，继续完整离线／HTTP／实际浏览器／保留文件及最终两次完整自然矩阵。本轮未启动任何一层运行。

## 7 GLM复核后的补充

本次复核进一步补上早期七轮的实际输入／判据／预算方案（统一验收§6.3），N01—N17对照及B项依赖（唯一计划§4.1／5.4），p91原169失败逐项处置（附录C），允许真实回包作为离线输入而非oracle（测试指南／统一验收§11.2），以及四个反馈时刻（操作规程§12）。都是原任务细化，不增需求、作者字段、模型层或调用授权。原17项WIP保留，所有历史失败与未验状态不变。
