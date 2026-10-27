# 配套离线测试、脚本与重复责任审查

当前裁决（2026-10-21）：用户已批准R1—R6、兼容及有条件测试迁移/删除，要求持续本地实施，先完成M05最小纵向闭环。原模型策略保持；调用数/秒数仅观测，12次仅拟议诊断上限。原审查内容作为前置提案及证据保留，实施/验证状态只归唯一计划§10；不授权Provider、远端MCP、提交或推送。

状态：2026-10-21，**静态盘点及待讨论整理清单，没有删除/修改测试或脚本，没有收集/运行pytest或启动服务/Provider**。服务于[R1—R6审查稿](2026-10-21-r1-r6-refactor-proposal.md)，新增[Pi/教程参考及技术债复审](2026-10-21-agent-reference-and-core-debt-review.md)仅细化下述替代策略，进度只归[唯一计划](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md)。用户要求重构时同步审查测试有效性，本稿不以减数量作为优化成功。[新会话交接](2026-10-21-s5-refactor-handoff.md)仅导航；有限恢复门归唯一计划§10，不能要求先删完全部候选或跑完所有可选诊断才回真实验证。105已关闭退役审核保持原结论，旧性能A/B/C保持未批准。

## 1. 盘点范围和证据限制

实际读取tests/和scripts/下全部222份Python文件并解析AST，无语法解析错误：tests下213份、scripts下9份；测试文件中有3615个test_函数定义，函数体中计得12392条静态assert语句。**不是参数化展开后的用例数、覆盖率或当前整库运行数**；未执行pytest collection，也未运行coverage/profile。

原始清单含文件SHA、函数/类/行、装饰器/参数、导入、主入口及候选重复组，见[offline-static-inventory.json](../../artifacts/s5-refactor-review01/offline-static-inventory.json)。引用及M05前缀历史比较见[references-and-diagnostic-baseline.json](../../artifacts/s5-refactor-review01/references-and-diagnostic-baseline.json)。字符串引用只作线索，动态加载/CLI/文档调用须另核。

8组函数体AST相同的候选共20个函数：6组连参数/装饰器也相同，存在10个冗余函数定义候选；另外2组参数化文本集合不同，不可按函数体相同直接删除。尚未据此批准任何删除，不能把3615→3605写成已完成，更不能预报节省多少分钟。

本轮先核原690项完整清单的候选身份：main@883297dad3fb1197b403c558516f6d4a74162ecb、56项dirty/untracked、411源码清单、原始索引和.env均与前一复审相符。新增本稿等文档后的身份另存artifacts/s5-refactor-review01；原历史收据不变。

## 2. 测试应承担什么，不应代签什么

| 层次 | 保留/补强的职责 | 不应使用的证明 |
| --- | --- | --- |
| 纯合同/内核 | 业务spec、方法算术、来源/参数/类型、权限、状态规则；正例和拒绝反例同在 | schema合法、目录存在不能当业务完整 |
| 生产者—消费者接口 | 实际工具产生原回执→native产品→原交付→公开事实；独立预期核值/单位/范围/粒度 | 不能用同一个匹配器或编译器反向生成expected scope和值 |
| 主客户端/AgentLoop连接 | 原传输响应/片段参数→真实LLMClient→需求/计划/派发→发布/保存，保留同步/流式/恢复代表链 | mock上层chat返回完美Response不能单独签主客户端边界 |
| HTTP及生命周期 | 真上传票据、确认、隔离、唯一终态、冷恢复、刷新/精确导出 | completed或HTTP200不能当内容通过 |
| 浏览器 | 实际可见、窄屏/键盘、图表和导出打开 | 静态HTML中有某字符串不能证明按钮位置、焦点或视觉正确 |
| 自然语义 | 真实模型能理解原任务、正确提出方法/范围、完整解释和有用建议 | 固定judge accept/reject、任一理想模型夹具不能证明语义质量 |

目标是在付费前挡住**确定性的跨接口失败**，不是声称离线可以证明任意模型语义。新问题可归为三类：宿主合同/状态问题应尽可能离线暴露；模型对公开协议的误用应由已录原响应回放和接口简化提前暴露；开放理解/建议质量仍需少量真实调用及人工/独立判据。

## 3. 必须改写的正常链和替身责任

| 具名对象 | 已核现状 | 拟整理方式与保留能力 |
| --- | --- | --- |
| tests/support/publication_runtime.py::AppClient | 直接读loop/state构造计划，并用当前snapshot/已绑定claim拼终稿；8个测试/支持文件含引用 | 保留直接宿主合同测试的显式builder；从“正常模型/端到端能力”证明中撤出。引用逐点改为外部固定提议或原传输回放，再删除AppClient/intent_for_app的运行旁路职责 |
| 同文件intent_for_app | monkeypatch plan_turn_intent绕开实际语义入口；8文件含引用 | R1采用后替换为主客户端首轮提议；需要单测纯宿主时直接调用宿主边界并明确E1，不伪称正常App语义 |
| 同文件_NativeProductModel | 21文件含引用；只读**公开请求**的产品/目标视图，不读内部workspace/state；给定固定业务spec并完美引用 | 不等同内部state作弊，应保留其产品接线证明。逐步替换重复语义正常链，固定输出不得据当前实现的claim_ids自动决定应答覆盖；独立CSV/业务期望不变 |
| run_p7_browser_rehearsal.py::ScriptedClient | 18个测试/支持文件含引用；兼做浏览器场景脚本、固定审核、辅助分类/方法、公开视图解析 | 保留Provider禁用服务与浏览器路线；可复用无副作用的传输/公开视图支持移入tests/support；普通pytest不再导入整份服务launcher来取模型脚本。删除已被R1替代的分类/方法fixture分支，不整删场景/确认/原输入 |
| tests/test_llm_app_transport.py::RawTransport | 确有真实LLMClient同步/分段流接线、缺终态/坏参数及保存导出断言；内部还调用理想业务模型 | 保留独有传输边界与断言；添加/替换少量原响应轨迹，明确其“固定业务决策”范围。不因有脚本模型就误删主客户端覆盖 |
| tests/test_s5_feedback_boundaries.py、test_s5_delivery_integrity.py、test_s5_window04_repairs.py | 有截止/账本/流闭合/隔离/参数/来源等有效反例，也有旧分类/模型SHA/schema结构断言 | 按函数分：安全和真实方法合同保留；已退役协议断言替换为R1/R2同一业务边界，旧原请求/响应作为拒绝或只读样本保留；不把整个“S5旧文件”删除 |

**允许读取公开请求来解析引用，不等于允许替身读取内部state来替模型制定正确业务语义。** 两者都不能当真实理解质量，但前者可用于确定性协议接线。新的正常链原期望来自CSV和独立目标说明，不来自模型替身输出或生产匹配器。

## 4. 可以具体合并的重复候选

下列都是当前函数体复核，不重做旧105组是否应退役的裁决。保留原组记录；若节点受旧保留结论约束，新增替代映射必须说明本次R1—R6为何改变其责任，不能悄悄覆盖旧结论。

| 组/位置 | 具体候选 | 整理建议及替代证明 |
| --- | --- | --- |
| T01 test_phase_comprehensive.py:490/506/522/538/570 | high_confidence_small_sample_downgraded、small_sample_descriptive_not_downgraded、non_significant_downgraded、no_limitations_warned、record_evidence_auto_downgrades五个函数体完全相同，实际都断言confidence不自动降级/不授予推断 | 合为一个命名准确的annotation不授信测试，候选删除4定义；保留high、sample_size5、非显著、原sum180及不自动downgrade的全部断言。名称声称不同情形但输入没有变化，不能继续算五类覆盖 |
| T02 test_publication_synthesis.py:312/323/334 | explicit_subquestion_requires_visible_result_or_specific_gap、requirement_keyword_without_result_or_gap_stays_unassessed、adjacent_requirement_number_does_not_cover_the_next_requirement完全相同 | 保留明确两目标一结果一缺口用例，候选删除2定义；关键词/相邻数字不得继续假称已测，结合test_answer_content_coverage.py::test_ac16_two_explicit_requirements_cannot_be_satisfied_by_one_metric及明确错绑ref反例核真实边界 |
| T03 同文件TestESeriesPacket:1036/1044 | b03_explicit_all_sources_request_retains_every_source_with_facts与e01_all_primary_subquestion_sources_kept同体、同参数/类 | 一个六源完整保留用例映射两个需求ID，候选删除1定义；全部六来源、原值、回执及覆盖断言保留，不删尾部源反例 |
| T04 test_verification_layer.py:287/363 | c03_single_source_descriptive_fact_not_denied与c07_missing_or_zero_semantics_not_fabricated同体 | 合为真实annotation不得改事实用例，候选删除1定义；“缺失≠零”须由已有原方法空值/零值合同承接，不能拿没有该输入的测试名称签覆盖 |
| T05 test_intent_classification.py:447/832 | short_report_keyword_chinese与report_beats_short_input同体，输入都是“报告” | 旧规则仍运行时只需一个；R1切换后删除强制关键词分类断言，保留“短报告请求仍正确理解”的主入口外部提议/目标保留样本。候选重复1定义，不保留已退役算法只为测试名 |
| T06 test_web_overhaul.py:264/267 | rewind_button_in_topbar与rewind_button_on_user_messages都只assert同一showRewindDialog字符串 | 候选重复1定义。实际模板当前只有顶部一处调用，不应宣称用户消息按钮也验证；保留真实顶部结构/禁用条件，键盘/可见入口由浏览器核 |
| T07 test_publication_synthesis.py:269/1022 | 两个拒绝来源断言的函数体相同，但参数分别5条/3条不同文本 | **不删参数**；可合为一个具名参数集合/统一纯publication审核请求边界测试，固定reject只证明路由与局部拒绝，不证明自然审核器理解这些句子 |
| T08 同文件:283/1009 | 两个接受非断言/限定来源文字的函数体相同，参数各4条 | 同上，保留参数并标注证明层次；不得按函数体相同全删。无需每句话都重新走全App/工具/导出 |

6组候选合计10个冗余函数定义，只是有限整理；没有当前逐例耗时，不能拿它解释51分钟或承诺明显提速。实现前须保留精确node ID、装饰器、fixture作用域/副作用、原独有断言、替代节点、前后收集差异和定向结果。仅抽共用helper不减少执行实例，也不应被报告为性能优化。

## 5. 随R1—R6退役或迁移的旧测试责任

| 当前文件/家族 | 条件性删除/改写范围 | 必须迁移保留 |
| --- | --- | --- |
| test_intent_classification.py、test_llm_intent.py、test_method_selection_coverage.py | R1默认独立分类/方法调用退役后，不再保留规则优先级、fallback、Provider调用选择作为新运行要求 | 九类任务、否定/主目标、混合九指标不缩减、短句、无文件咨询、清楚原来源、主方法/辅助资料来源诚实。新入口调用数和无额外Provider单独核 |
| test_intent_refinement.py、test_analysis_entry.py、test_method_playbooks.py | 对数据质量标签/关键词直接改stage、自动模板接管目标的断言按新职责撤销；不是整文件删除 | 真方法前提、当前数据合同、显式成本/窗口歧义、能力发现、方法知识、确认时效与无关对象不阻断 |
| publication_*、test_answer_*中的SHA/selector/target fixture | 去掉模型复制snapshot_digest/内部选择器成功的强制要求；移除与新协议冲突的完美回填路径 | 宿主frame/replay/错源/错权限、不可变历史/精确导出、数值/单位/窗口/分母、全部原目标及局部错误保留 |
| test_web_sse_lifecycle.py、test_architecture_request_lifecycle.py | “任何error事件都永久failed”不能继续作为统一产品要求；保留其原致命Provider错误反例 | 致命/未知不completed、局部问题有合法后继才解、唯一durable终态、取消/在途/晚到隔离 |
| test_web_workbench_*、test_answer_presentation_contract.py | 早期产品与接受结论分栏、当前结果展示/刷新新增语义；旧“只有AcceptedAnswer可出现在任何工作台位置”需定点更新 | 终稿已审解释/动作权威、旧结果stale、完整事实/图/键盘、原精确导出、无内部信息泄露 |
| test_slice3_method_integrity.py、test_trusted_publication_native_families.py等慢枚举 | 不按4518行/192函数整删；同责任原正常链继续承接，避免在新测试重复一整套方法矩阵 | 原方法选择、算法、零/空/缺失、成熟/权重、来源版本、完整表和回执等独有判据。R2/R3仅增/替换生产者—消费者断点 |
| test_optimization_comparison.py的preview/上下文及旧会话测试 | “有下降/增加关键词”“比旧字符串截断长”只能保留为原压缩预览行为，不再记内容质量覆盖；旧版本号/历史对比常量不能当当前性能基线 | 原件可恢复、当前原需求不丢、workspace冷恢复/任务过滤等真实断言保留；若R6替代具体预览实现，按原保留责任定点迁移，不整删该文件 |

不是改掉不符合实现的测试。凡删除旧断言，必须指出它在新批准设计中为何不再是产品要求，并留下行为等价或明确替代记录。新设计未批准前，本表不改变当前测试门。

## 6. 九个脚本逐项处理

当前9个脚本均有现行职责、CLI或测试引用，**没有证据允许整批删除旧脚本**。run_regression.py虽无Python文件字符串引用，但它是文档指定CLI入口，不能据“0代码引用”判死。

| 脚本 | 建议 | 需整理/可退役责任 |
| --- | --- | --- |
| scripts/testing/run_regression.py | 保留唯一quick/full-offline/slow-offline入口 | quick当前17入口含整个native_families、Web/确认多个文件，不保证快速；按影响责任和已有代表节点重排，完整仍收全部保留测试。统一31证据变量隔离目前仍靠外层，列为需批准的整理，不偷偷采用旧A提案 |
| run_p7_browser_rehearsal.py | 保留Provider禁用正常App服务、health和浏览器场景 | 去掉R1旧辅助分类/方法分支，拆出仅供测试复用的无副作用支持，取消pytest反向依赖服务脚本；场景输入/顺序与原独立oracle保留 |
| run_p08_real_matrix.py | 保留唯一真实launcher、冻结和物理调用账本 | 新frame/模型策略/时间字段写现有记录；候选/精确授权/停止条件不放宽，不做新平台 |
| run_p08_http_matrix.py | 保留原矩阵driver、依赖前缀、浏览器检查点 | 对接早期产品和最终正文不同判据，普通失败继续独立场景；不为浏览器验收再发同一提示 |
| p08_scenario_audit.py | 保留对原件的离线审计 | 更新新接口和产品/终稿状态定位；不把预览可见、completed、关键词或目录存在当业务通过，不补改旧收据 |
| offline_tool_surface_smoke.py | 保留子进程隔离与原104检查 | 与同方法内核用例的独有断言需逐条映射后才可迁移重复内容；不先删冷进程导入/工具注册烟测，也不把纯import算数值覆盖 |
| dependency_preflight.py | 保留依赖/格式宣称核查 | 与运行入口复用同一声明，不另起依赖扫描器；find_spec不等于运行算法已验证 |
| scripts/run_multifile_quality_scenarios.py | 保留原输入可用性准备 | 它只返回ready_for_execution并明确不打分，不重复真实矩阵执行；名字旧也不能删掉输入/manifest校验 |
| scripts/run_golden_answer_quality.py | 条件性收敛/退役独立在线generate入口 | 当前驱动Agent再调用absolute/pairwise测量judge，非P08同一账本/冻结入口；不是当前六包产品审核。原manifest/loader、解析及确定性测试保留；确有测量需求时先定义独立精确授权与统一计数，不让默认脚本另发调用。替代能力核同之前不整删runner/API |

golden质量judge是测量工具，不是已经发现本窗隐藏运行审核的证据；不能混为一谈。它的固定评分测试只验证解析/拼接，不证明回答真的浅或因果错误被真实judge识别。`test_live_smoke_single_scenario`的历史skip继续保留原因，不默认启用。

## 7. 哪些本窗问题应在离线就被发现

| 原问题 | 拟定最小且有区分力的离线检查 | 现有承接位置 |
| --- | --- | --- |
| M03窗口/measurement不匹配 | 手写独立业务spec＋真实compare_periods生产者结果→消费者完整投影；同日等价对照、不同日/错误kind反例 | trusted_publication_semantics、native_families、slice3原比较族 |
| M02/M06旧SHA/非法JSON | 原响应保留坏字节进入真实LLMClient/发布；新frame错会话/取消晚到拒绝；不把旧SHA替为当前值再称修复 | llm_app_transport、publication_runtime_storage/semantics |
| M03/M05 reuse多字段 | 实际原提议进入登记边界；新reuse明确禁止范围变更，但允许同目标合法表达 | trusted_publication_semantics::test_equivalent_continuation_reuses_canonical_business_goal_atomically及主入口代表链 |
| 风格替换误标换源 | 两次真实API请求，共用同版源；第二次只set/replace表达，既不加载也不pending，原12/120保留 | runtime_semantics、web_workbench_action_board、audience_adaptation |
| n参数冒业务结果 | n=12但真实表只有3行、另有空值；独立预期rows3/count2，产品中n仅参数，不存在可满足rows的输入n测量 | native_families、basic_summary_binding、原top_n方法族 |
| M04恢复后仍failed | 一个已知可恢复门拒绝→同义务真实成功→终态不再引用已解决错误；换源/另一目标成功不能解错 | web_sse_lifecycle、architecture_request_lifecycle |
| 假设模板不对应实际候选 | 原文候选/判据/登记时点→原测量关系→公开同一ID；改写候选不沿用旧支持，事后不称预登记 | hypotheses、evidence_projection_contracts、slice3假设族 |
| M06Python参数/恢复建议 | 原三次参数反例核派发前拒绝和准确code；正确业务spec只由同一owner生成执行参数，不能提示修Python语法 | scoped_workspace、tool_recovery、s5_delivery_integrity |
| M02拟合全组正文缺 | 原7点/三族真实输出→完整表/限制/情景，预期数值从原CSV独立计算；原始量级不改百分比 | publication_synthesis、runtime_tabular、slice3曲线族 |
| 早期产品及刷新/导出 | 保存失败/换版/篡改/乱序/冷恢复反例；早期工作台显示完整产品，正式reply导出只核接受答案 | web_workbench_parity/action_board、export_projection_roundtrip、llm_app_transport代表链 |

上述名称是现有责任承接位置，不表示它们当前已覆盖全部新场景。实现时优先替换/增强原代表链；新增只有当独有断点无法映射时才建立。不要为每个新参数复制完整上传/模型/导出流程。

原响应回放不改原件：旧协议→新协议的机械转换另存转换规则/SHA/前后引用映射，保留业务错误；不得把scope/指标/类型纠正后当作原自然提议。公开引用占位映射只能使用该请求确实提供的引用，不读取内部状态推导expected。回放证明宿主行为，不证明新模型自然生成质量。

## 8. 整理后的执行组织与有效性门

建议仍使用原run_regression.py，不新造pytest框架：

1. **定点/quick**：按R1—R6共享责任选择已有节点；纯合同覆盖全部相关参数，正常App保留同步/流式/确认恢复的代表链。quick必须报告实际节点数/耗时/影响清单，不用“17个入口”假装规模很小。
2. **跨接口录制回放**：少量原失败与相邻正常对照经过真实主客户端、真实工具、发布/保存；仅网络传输替换。不依赖浏览器服务launcher，不把固定审核裁决标为语义验证。
3. **有界单场景真实反馈**：相关quick后即可另冻/授权M05前缀；不先等整库。失败反馈先归责，正常路径未改善不继续堆新绿色夹具。达到最小闭环即准备精确授权，不等待全部重复整理或全部方法适配；不把其他单场景诊断强加为正式S5新前置。
4. **最终稳定候选**：全部已保留节点完整full-offline、当前S4实际浏览器；之后正式自然矩阵按原门。整理前后的节点变化有可审清单，不能拼局部通过。

每个删除/迁移项必须带：原node ID/参数与输入、独有业务断言、被替代实现责任、替代节点、相邻负例、调用者/CLI/文档引用、原件备份和前后定向结果。旧105组的结论作为约束读取，不重审整个集合；本次只处理新协议退役责任和本次具名重复。

有效性不能只看行覆盖。优先用已有反例/故障注入核：改变一个真实金额、错绑一个源/目标、把rows换count、丢一个必答产物、复活旧frame、保存失败或在途未知，测试应确实失败；不要建立全库mutation平台或以全库变异率为新门。若预期由实现反向生成，先拆开oracle再谈覆盖。

性能评估先复用原JUnit/profile作有限背景，不估算当前节省时间；实现后同节点/输入/oracle/机器/独立目录对比采样，并分setup/call/teardown、真实读写/计算与报告。不能以减少方法/关索引/fsync、共享可变engine、缩短截止或扩大skip换速度。旧A/B/C的I/O/生命周期优化需另讨论，本文不批准。

本轮只完成审查：测试/脚本源码字节保持、无删除、无测试运行、无服务/Provider/MCP、无提交推送。具名历史缺口、原失败/账本/会话和验收标准全部保留。

## 9. 参考实现带来的测试责任收敛（待讨论）

Pi循环和事件结算测试的可借鉴点是：在真实公共调用边界控制模型流/工具/监听完成顺序，断言实际事件序列；不是另造一个能读取内部state的完美模型。已固定上游原文件和Git blob/SHA，见artifacts/s5-agent-reference-review01/upstream-source-manifest.json。未运行其代码，也不继承它的质量结论。

| 替代对象 | 最小有效验证 | 删/迁移的旧责任及限度 |
| --- | --- | --- |
| 双循环/多路工具控制 | 同一手写模型轨迹和独立产品oracle，经真实LLMClient及同核执行；同步与流式只比较应有的最终事实/状态、回执归属与事件先后；分段与取消另选代表输入 | 不为所有业务参数再复制一次完整同步/流式App链；删原分支专属“绕过主入口也成功”的夹具，仅保留实际运输协议差异 |
| 工具准入与并行Context | 有界只读调用使用不同Context/源版；受控屏障延迟到全部submit后再执行，核call/上下文/参数/回执一一对应；同源同版重复拒绝、新版按原规则核 | 对loop.py:3851后绑定ctx静态风险作确定性复现；不是随机睡眠碰运气，不假装window05已发生；原权限/不同来源反例复用 |
| 持久化与终态 | 延迟/失败原消息、回执或答案保存，核产品不先显示、终态不抢跑；取消和晚到模型响应不重绑frame；worker/流未闭合不得宣布可续调 | 复用web_sse_lifecycle、architecture_request_lifecycle和传输代表链；不为每种统计方法跑一遍全落盘故障矩阵 |
| ToolResult/typed问题 | 同一实际错误码经registry→工具结果→Agent控制→用户允许文字，核不按散文猜类别；同义务合法后继才解除阻断 | 替换纯字符串前缀和固定泛化建议的正常路径断言；真实错误原件和用户缺口不删 |
| 旧SuspensionManager/无消费者集合 | 核全部CLI/外部/动态入口；在真正confirmation runtime复用UTF8往返、旧文件只读、恢复隔离断言 | 条件退役旧writer/helper及仅自测helper的重复测试，不删历史原件，不将未核外部导入判为不存在 |

仍用原pytest/run_regression.py和已有支持层，不建立通用事件模拟平台、全库mutation平台或第二浏览器框架。对并行和结算使用少量deterministic barrier，不新增长sleep。现有算法独立预期保留；原自然响应按坏字节回放，业务预期不由新的TurnProposal/compiler生成。

删除批准与实现前后验证仍按§8清单；105旧审核不重开。本节未新增/修改测试、脚本或任何运行代码，未执行测试；同核、typed结果及新的公开协议仍待讨论。
