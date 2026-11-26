# 完整用户链与收敛验收设计

更新：2026-11-26（Asia/Shanghai）。本设计规定简化后正常使用、保留产品结果与独立验证；职责、模块／测试取舍及删除见[核心设计](2026-11-18-n2c-core-delivery-improvement-design.md)。依据[产品 PRD](../../product/data-agent-product-requirements.md)、[发布 PRD](../../product/trusted-answer-publication-requirements.md)、[上下文 PRD](../../product/2026-11-11-context-and-multiturn-requirements.md)与原 [VP](../validation/2026-09-06-analysis-value-preservation-acceptance.md)／[IC](../validation/2026-09-07-intent-clarification-acceptance.md)／[CP](../validation/2026-09-08-answer-content-acceptance.md)。状态／授权只归[唯一计划 §7](../plans/2026-11-04-requirements-convergence-plan.md#7-唯一当前状态与下一出口)。

用户已认可普通计算不强制完整计划和任务图、C14 改业务范围授权、证据／竞争假设／建议核心保留及项目收敛方向。实施按唯一计划与当前用户授权持续推进，不做兼容。用户已授权外围具体删除按建议执行，确定范围见核心设计 §6／原 77 变更表，新会话无需重复确认同一范围。旧文档前像保留于 Git `60c531227d27f33fa44f8de1b26b0fefc9857ded` 和既有冻结原件。

2026-11-24用户已批准开放语义裁决职责重构。来源／统计量／比较／图表／历史读回／修订的中文句式不再是许可或完成的前置语法；替代合同及全消费者见核心设计§3.3–3.5，本设计§6将其落实到独立用户链。原96项、M01–M06、C01–C12、180／77和既有外围取舍均保留；本文件不登记实施通过。

## 1. 贯通规则

- 原问和有效修订决定必答分母；准确原文、业务、来源／版本、确认及显式限制保留。单一工具、附带输出、计划步数、图表默认数不能重写分母。
- 同一主循环负责咨询、实际工具选择、分析与表达。文件存在不迫使读取；无文件不迫使拒答；混合问题各自交付。不加分类器／第二规划器／双运行器／额外模型层。
- 实际计算只依赖一次 C14 业务范围与宿主逐动作守卫、真实前序、必要方法／确认及预算，不依赖完整 AnalysisPlan／TaskManager／DAG 或机械 start／continue。方法和安全职责必须迁移而非删除。
- 基础分析自动保完整原结果／回执／SHA／来源版／方法／参数，摘要供上下文；模型研究注解不是事实权威。证据、完整假设命题及建议须进入实际交付和精确历史。
- 默认沿原一次语义审核／具证豁免，一次 B 和既有预算。未知／拒绝／审核不可用与未执行如实保留，不新增重试／备用作者。合法独立部分不能被可选坏片段清空。
- 正式保存成功后公开同一 AcceptedAnswer；真实核验中的先行结果不冒充正式完成。正文／图／工作台／刷新／冷读／导出一致，原业务完成与轮次终态分开。
- 退休合同、字段、接线和执行读取同包删除；原请求／结果／AA 作为数据可读，无旧协议兼容作者或执行 fallback。

## 2. 两条常规旅程与必要扩展

| 用户旅程 | 正常链与实际结果 | 不应发生 |
| --- | --- | --- |
| 无文件概念／分析咨询 | 当前原问＋必要历史→主模型给解释／方法／数据方案→原政策审核→同 AA 保存／展示 | 强建数据业务／计划／任务、要求无必要上传、给虚构已算数值或以无工具自动免审 |
| 上传文件后问具体统计 | 票据选定来源→C14 范围与宿主守卫→真实工具→自动证据→结果解释→审核／提交 | 为算一个量先完整登记计划和任务图，或 C14 首批动作封死后续合法检验 |
| 多源比较与逐源图 | 原问逐源／窗口／指标范围保留，全部真实来源可核，实际计算和证据图逐项交付 | 探索图当正式图、缺图仍签完整、跨源未经许可合计、漏选产品撤销原义务 |
| 基于结果提出竞争假设 | 候选→竞争解释→区分检验→真实正反证据→完整命题关系／限制／下一步 | 登记候选即算完成；changed／均值变化证明严格趋势或因果；未检验称已反驳 |
| 分析建议／条件行动 | 咨询给可实施方案；数据后给有依据下一步／条件动作与验证停止 | 新推荐调用层、无依据收益保证、建议自动变执行许可、完整 AND 丢项 |
| 真业务歧义／缺数据 | 只暂停依赖项；原确认卡明确待定口径，可算／可答独立项先交付 | 无关卡吞独立题；skip／“好的”暗自选卡；系统失败当用户缺文件 |
| 续问／改写／跨轮返回 | 精确 AA／当前业务及本轮必要成员供料，纯表达不重算；合法新计算按当前范围 | latest 猜原答、强制 prepare／重选／分页、继承全部旧缺口／旧许可 |
| 换源／撤回／部分修订 | 原请求所有者更新具名范围，新源成功才替换，依赖证据重核，无关项／旧 AA 保留 | 最新一句覆盖整业务、同名自动授权、失败换源覆盖原状态 |
| 目录／只读元信息 | 有权快照给当前文件、数据集、变换历史、静态方法及保留工具目录；真实空列表可完成 | 虚构数据集／统计计划作为交付前置、保 MCP／动态状态兼容占位、列目录授予文件内容读取或计算权 |

## 3. 关键场景与原独立判据

| 场景 | 保留的独有结果和反例 | 需求／验收依据 |
| --- | --- | --- |
| M01 常规统计、方法／单位 | 原真实数据与数值、粒度／窗口／分母／单位，零值合法；必要量缺失不能签完整 | VP、IC、CP，原 180／77 方法族 |
| M02 曲线与后继分析 | 原限定预览、真实拟合／图／方法边界；同批或结果出来后再选合法参数均可行 | 原 M02 输入／oracle，C14 范围内正例与越界负例 |
| M03 六源两日期比较＋逐源图 | 原六源两窗指标、记录数、逐源真实 evidence 图，源／版／参数／原件／方法匹配 | 原矩阵 CSV／原问／图表要求；76 字连续引文不能因内部切句不同误拒 |
| M04 竞争假设全生命周期 | 原候选、真实检验、正反证据和完整命题；分轮各提一次，不重复副作用；换版相关失效 | HYP-01–07、原 H20／30、H08 双顺序／H12 下一步、M04 原问 |
| M05 表达全模式 | 六问受众／语言／简短／标准／详细／公式等实际变化；准确 AA、事实／限制／证据等级保持，零重算 | CP、原表达独有判据，不以同一摘要换标题代签 |
| M06 真实确认 | 五问／三确认原顺序、对象与口径完整 AND，成本／净值等待对应原卡，独立合法量可交付 | IC／CP，跳过／取消／过期／重入／冷恢复及一次效果 |
| C04–C12 上下文邻例 | 原独立知识、短继续、远距指代、累积成员、冷压缩、附件禁止读取、混合咨询计算、无据 999 行／合法知识常数、旧卡与停止 | 上下文 PRD CTX／DLG／PUB-CTX；不以新主体选择裁剪历史／权限 |
| 证据恢复与公开 | 自动保存基础分析全结果、摘要可回原件、坏 SHA／错版／跨会话拒绝、换版只失效相关项、精确 AA 冷读／导出 | EVD-01–08、PUB-02／04／10；检索命中／备注无事实权威 |
| 建议两类交付 | 下一步的依据／字段／价值／区分方法，条件行动对象／未来窗／完整触发／验证停止 | REC-01–05；未执行明确、无数据不编结论、建议不授权 |

原矩阵为既有 13 CSV／20 问／3 确认及真实依赖，原七问／相邻例和六类独立保留样本不互相替换。原测试函数名和 fixture 可迁，原原问、方法、数值、声明模式及独有正反例不因结构退出而丢失。外围产品按已批准确定范围退出并单列，不把未交付旧功能写成通过。

## 4. 全部入口与消费者

| 层次 | 必须同包迁移 |
| --- | --- |
| 请求与公开合同 | Web／CLI 普通输入，工具发现／schema，主模型、C14、B、审核及直接调用者；原问修订、上传与有效确认 |
| 实际执行 | 正常／同批／分轮／依赖失败、受限 Python／多源／synthesis、停止／取消／未知在途和预算；源版／真实前序／副作用检查 |
| 证据与组成 | 原结果／SHA／方法、研究记录与索引、产品／图表资格、完整命题关系、建议与局部失败；不复读计划作强制证明 |
| 提交和公开 | 当前正式组成、保存失败回滚／并发／迟到、SSE／正文／工作台、刷新／重启／冷读／分支及 MD／HTML 下载 |
| 续问与历史 | 精确 AA／成员、原件权限、压缩恢复、短继续／换题返回／改写／累计／来源变化／撤回，不继承旧执行协议 |
| 验证 | 正常与直接、生产者和持久 reader、原程序／固定作者／故障敏感性挑战及实际浏览器；旧结构断言迁到真实业务见证 |

## 5. 验证、成本与完成

先用现有本地正常入口和封存原件，证明实际工具参数／来源／结果／公开组成以及旧决定权退出。正确拒绝与正常完成成对验证；负例必须到达目标边界，不能缺前置先错即算安全。固定作者只证明编排，不证明自然语言理解与分析质量。

受影响合同／数值／证据族→完整核心正常链→本地组合／HTTP／实际浏览器，同一冻结候选按唯一计划执行。刷新／冷读／导出用实际浏览器及同会话验证，HTTP-only 不代签视觉／下载。真实模型在本地完整路径具备后按当前授权、预算及原件封存另行开展；本轮不启动。

记录首次有用结果、正式完成、交付完整度、误拒／多余确认、重复计算／机械工具轮次、实际调用与 Provider usage。字节、本地估算 token、Provider 统计和时延分开。历史重复上下文是诊断依据，未经同条件实测不宣称提速；不新增未经用户确认的硬 SLO 或百分比门槛。

每种实际观察分别陈述通过、失败、依赖阻断、未到达和未执行；9827 个节点不是 9827 个独立产品需求，局部通过不签整包。本轮运行闭合后的反馈补充由唯一计划维护，不能在测试中漂移候选或修改独立判据迎合输出。

## 6. 开放语义职责重构的逐项用户链验收

下表SEM编号是原96任务的具名见证，不是新增阶段、产品功能或第97项任务。现有测试入口、fixed authors、方法oracle和浏览器脚本承接；目标程序尚须在实施中编写／迁移，本次文档更新不代表程序存在或通过。完整原问、独立预期、真实输入及预期授权／拒绝先固定；不从候选输出回填预期。

| 见证／原任务 | 原用户操作、同义正例及实质反例 | 必须实际观察的结果／消费者 | 现有承接位置与目标程序 |
| --- | --- | --- | --- |
| SEM01／P1-01、05、06；P3-18；P5-24 | 无文件咨询→混合知识＋单文件统计；同义中英文／客套开头／换序。反例为虚构已计算、未提供却声称读表 | 同一主循环，无新分类／登记／额外C14；实际SDK完整原文、咨询有用、计算有真实回执、一次既有审核和准确AA | test_shared_contract_normal_chains、test_recommendation_delivery；新增test_semantic_equivalence_keeps_normal_consult_and_calculation_chain |
| SEM02／P1-04、08、09、12、13；P5-15 | 选A、B备用；“不要把A只作参考”／等价肯定、更正／普通肯定不撤禁、后来的明确否定。文件名含不要／标点／quoted内容。实质反例为真的禁读B／错票／跨会话 | 同义ground-truth许可下实际load／计算范围相同；B零解析／读取／回执；actual source_ref与票据／新别名可核。主模型提议错误不能成为授权，无旧parser按词面重判或缺帧放行 | test_request_business_owner、test_execution_authorization、test_upload_object_binding；新增test_semantic_source_scope_enforces_exact_ticket_without_sentence_grammar |
| SEM03／P1-09、12；P2-02；P4-02；P5-15 | “算A合计，不展示原始明细”及先限制后计算／英文同义；实质反例为禁止读取、禁止计算、额外明细输出 | 聚合实际执行、披露限制在产品／正文结算生效；禁止明细不变成禁止计算，也不因允许计算放明细。对照正确拒绝到达真正执行／发布边界 | test_execution_authorization、test_request_business_owner、test_shared_contract_normal_chains；新增test_calculation_permission_and_disclosure_scope_are_independent |
| SEM04／P1-01、10、12；P2-02；P4-02、12；P5-14、20 | amount均值／平均数／均数／average、sum／mean非同义对照；行数与非缺失count不同。新计算及准确旧答读回各一条 | typed结果scope相同就选同一真实统计；读回从准确AA成员取原值／方法，零重算。不存在列、sum冒mean、错误分母、未发布值仍拒；原正常及坏方法oracle保持 | test_native_publication_statistics、test_n2_multiturn_context；新增test_readback_uses_exact_product_without_statistic_phrase_parser |
| SEM05／P1-10、12；P2-10–13；P4-04；P5-16 | 同一字段／日期范围／n=10的等价表达，先filter再算与合法直接有界方法；反例为n=11、越窗、额外列、错误父源／synthesis回原表 | 实际输入fields／row_scope与许可包含关系、真实filter proof、派发／版本／方法有效；同批／分轮一致、独立合法量不被无关限制吞掉。SQL／Python仍真实受限，无泛化解释器 | test_filter_scope_proof、test_scoped_workspace_dataset_access及现有Python／SQL族；新增test_semantic_scope_is_checked_against_actual_reads_and_lineage |
| SEM06／P1-04；P2-12；P4-02、03；P5-17 | 原M03六源两日期六图不改；补相同问题换序／日期表达、revenue及中文指标、已知一源／六源／既有1—16输入边界。反例错列／错窗／邻图／缺一图 | 每源真实比较与evidence图从实际参数／result_ref产生，非amount也闭合；原问逐源图不靠comparison_charts句式。保原数值、原六图身份／SHA／方法及未知，冷读与导出仍同AA | 原test_stage3c0b_plan_contracts的现职责程序、test_native_publication_grouped_analysis、test_slice3_publication；新增test_generic_period_comparison_and_charts_have_no_request_template_dependency |
| SEM07／P1-02、06、09；P4-11–13；P5-20、24 | A→B→远距返回A；单项旧统计→累计多个已交付成员；只改表达／好的继续对照；实质多候选、过期和分支对照 | 当前提议／C14 answer_refs精确绑定AA／成员，同义措辞不影响是否供料；无latest／全旧缺口默认继承、无prepare／再次选答／强制分页；压缩冷读恢复同原件，改写／读回计算计数不增 | test_n2_multiturn_context、test_completed_business_continuation、test_n2c_task_result_references的现职责程序；新增test_history_selection_uses_exact_members_not_cumulative_keywords |
| SEM08／P1-03、15；P4-05、09、14、15；P5-24 | 换窗／换源／仅撤一项／等价修订、真实范围多解原卡；分析A→继续A→回退／undo→新题；两次session风格后撤第二次 | 具名before revision／原目标、真实卡与前像可核；兄弟不变，失败换源原子保旧，已发生数据副作用不倒放。CLI／Web同一历史事务、确认响应不另成原问；旧风格正确恢复，旧卡／C14不复活；暖冷及并发冲突保原字节 | test_request_business_owner、test_confirmation_session_api、test_canonical_history_compaction、test_shared_contract_normal_chains；扩上次三处评审原程序并新增test_typed_amendment_and_rewind_do_not_reparse_user_directives |
| SEM09／P3-01–09、10–22；P5-21–23、25 | 原EVD完整分析、H20／30及支持反证两顺序、H12下一步；两类建议不同问题、完整AND和未来窗；反例伪confidence／词面同向／未执行建议 | 基础分析自动原结果／方法／样本／范围留证；完整命题／正反证与必要建议进入正文和工作台，原一次审核核开放关系。研究注解、主模型提议和C14均不变事实证明或自动执行建议 | 原evidence_receipts／hypothesis_delivery_lifecycle／slice3_hypotheses／recommendation_delivery；在原用例迁新许可／结果合同，不另造全accept作者 |
| SEM10／P1-06、13–16；P3-03、09；P4-01、06–10、15；P5-28 | 错source_ref／SHA／版／请求、伪原文／伪字段、C14 unknown／deny／解析或Provider失败、原卡skip／过期、预算／取消、落盘／CAS故障 | 全部反例先到达目标守卫；无越权读取、额外调用／重试或晚提交，独立事实及准确缺口保留。原件缺失不写成用户缺数据；不存在通过旧字段／旧parser／退休作者恢复的路径 | test_execution_authorization、test_publication_runtime_*、test_confirmation_*及原事务族；新增test_retired_semantic_paths_cannot_restore_permission_or_completion |

同义fixture只改变措辞，业务目标、数据、独立数值／方法oracle和预期许可保持不变；负例必须实质改变来源、范围、方法、效果或证据。宿主离线链可用独立固定的许可／审核响应核结构与消费者，但不得据此宣称主模型／C14自然理解已通过；真实语义观察另按原授权进行，不追加调用次数或新样本门槛。

静态退出需要核原语义生产者、真实C14／主SDK请求、当前许可、正常／直接／失败／恢复、全部持久reader与验证程序；“符号无命中”只作辅助。每行在同一冻结候选先核受影响合同／方法与正反链，再完整相关／离线，最后必要HTTP及实际浏览器。浏览器沿同会话实见正文／表图／原卡、回退编辑／undo／偏好、1440px／键盘／焦点、刷新／冷读及实际MD／HTML／原保留格式下载打开；HTTP和字符串检查不代签这些出口。

本表与原M01–M06、C01–C12、H01–H12、原180行为／77能力及六独立保留样本同时保留。新增语义重构不得删上次回退／披露／风格缺陷的反证，不重写原输入或oracle求绿。每项失败、依赖阻断、未到达、未执行单列；候选漂移或反证推翻当前实施承诺时回原任务修复，旧批不拼资格。响应与成本仅报同候选实测的首次有用／正式完成、重复提议／计算／确认、调用及token；当前没有正则CPU瓶颈结论，不设置删行、删测试比例或新硬SLO。

### 6.1 四项遗漏的独立见证细化（并入原SEM，不新增验收阶段）

本节补足SEM02／03／06／08／09／10，仍落原96项，不缩小原七问、全部模式／方法／数值、HYP／REC及六独立保留样本。下列目标函数是待实施的程序，当前未编写／运行；fixture固定语义只核宿主迁移，自然语义仍需按原授权观察实际主模型／C14／原一次审核，不以固定回包代签。

| 四项／原任务／函数闭包 | 原问正例及必须能推翻实现的反例 | 正常操作链必须观察的结果 | 既有程序及待补见证 |
| --- | --- | --- | --- |
| 分句极性／P1-04、P1-12、P4-02／03、P5-15；operation_segments、affirmative_operation、affirmative_directive及全部间接消费者 | “不要只读取A，还要读取B”≈“读取A和B”；来源名／引用含“但／不要”、转折并列／更正。反例为真禁B、错票／越窗／额外列，不是同义样本硬给相反许可 | 同义有效范围下实际读取与结果相同，真禁B零读取；图、缺源、必要义务、差值及首次／续办／失败／冷读都不经肯定句helper再裁决。原问SHA／offset及M03连续76字不退化 | test_request_business_owner、test_execution_authorization、test_upload_object_binding、test_n2c_s4_host_inclusion及原图／义务族；补test_operation_segments_no_longer_decides_semantic_permission，保SEM02／03／04原反例 |
| 源尺度声明／P1-15、P2-02、P4-04、P5-28；declaration_proof、receipt_declaration、bind_receipt_declaration、build_measurement_mapping_candidate声明分支、service.bind_source_declaration、native._confirmed_curve_scale | “该列按0到1记比例，0.10就是10%”及等价中英文声明；percentage_points对照。反例为引用、如果／假设、否定、只传value_scale、错列／源／版／span、已存在raw／skip或真实卡选择冲突 | typed声明只绑定该请求／字段／源版，原一次审核核其是否为用户对当前源的声明；宿主核出处／原值／方法，不伪造卡回复、不多一次C14／卡。fraction .10显示10%，percentage_points .10显示0.10%，保原值与源单位未独立核定；未知不强转换，真卡／skip不覆盖。成功／失败／重复回执、重启／换源／回退／undo及冷AA读同一等级 | 核心设计§3.5列全13个candidate直接消费者及test_p4_declared_measurements、确认／p08审计／P7浏览器原作者；补test_typed_source_scale_preserves_declaration_origin_without_regex_confirmation及test_source_scale_conflict_and_cold_read_keep_raw_values；原曲线权重／成熟／零值／M06公式及五问三卡oracle不变 |
| 图标题尺度／P4-03、P5-17；create_chart标题分支及正式图读者 | scale_mode=raw、标题“第一季度订单金额超过100元的分布”；对照真“首日=100”却raw／normalize、index100正确数组、零／缺失基准等原反例 | 正例经真实create_chart不误拒、不改scale／数组。真标题与实际尺度矛盾由原一次审核及真实元信息检查阻止成为一致正式成员，不能因删regex签通过；宿主继续拒已知转换／元信息数值错误。原六源六图、原模式及格式边界保留，AA／刷新／冷读／图下载一致 | test_artifact_publication_contracts原test_normalized_title_cannot_silently_plot_raw_values的业务断言迁到实际正式交付边界；保原index100数组程序，补test_quarter_and_amount_title_does_not_imply_index100及test_actual_chart_scale_and_open_title_are_reviewed_once；HTTP不代实际浏览器图下载 |
| 质量测量／P5-28；extract_material_claims、_char_bigrams、is_supported_by_evidence、evaluate_fatal、build_judge_context、evaluate_answer及报告写读 | 收入增长20%／下降20%、增长20%／50%词近但事实不同；同义词远且正确；遗漏无词表命中必要结论、真反证、错源／窗、空证据／无判据；保原真实验证失败 | 词近不能产生supported，词远可由实际AA／product／receipt绑定和独立oracle核。golden_quality_results.v2分checked／failed／not_evaluated，不把空证据／未评估变通过；保真实失败及原soft维度和原件，旧gate字段不再作为当前运行报告／生产门禁或整包验收。无新增judge／Provider调用 | tests/real_data/test_golden_answer_quality、原multifile_analysis_quality及multifile_real_data_scenarios、scripts/run_golden_answer_quality.py／run_multifile_quality_scenarios.py；补test_lexical_similarity_cannot_certify_evidence_support及test_quality_report_marks_missing_witness_as_not_evaluated，并迁golden_answer_runner.run_golden_manifest／CLI／摘要全部读写 |

四项同时核旧函数／分支／字段、公开SDK、正常及异常消费者的实际退出；未迁的入口、旧报告reader、仅改名的相似度／极性parser都能推翻完成。三处87452015修复继续沿SEM03／08及原§3.6见证验证：CLI／Web共享完整回退、计算与披露独立、回退恢复被删替代者覆盖前的正确风格；未运行不写通过。实施次序与测试准入只归唯一计划§5，该次文档轮只改文档；当前实施授权与状态以唯一计划§7为准。

### 6.2 全链遗漏及中英文对应见证（并入原SEM01—10，已合入，待实施验收）

本节将本轮认可的职责落实到正常用户链，语言按最新自然历史原则；不增阶段、平台、分母或真实调用。精确合同见核心设计§3.3.1／§3.3.2／§3.4.2，实施／状态只归唯一计划§3.8.2／§7。相关文档已集成，实施状态及暂停／恢复只归唯一计划§7。以下为应迁／扩的独立见证，不是已编写、运行或通过。

每例预存原输入、来源／身份、独立数值／方法／权限／表达与AA判据，观察实际主／C14／B／review供料、真实读取／参数／效果／回执、正文／表图／原卡、保存／刷新／独立冷读／下载。固定作者只证合同与编排，不能预注正确关系证明自然理解。

| 原SEM／原行为 | 对应正反输入或故障 | 必须观察的独立结果／消费者 |
| --- | --- | --- |
| SEM01／02／03：同义输入与真实禁令 | “计算A合计，不展示明细”／“Compute A's total without displaying individual records”；真禁B、引用禁令、错票／跨会话／越字段／越窗。 | 合计真实相同、披露受限，真禁B零解析；引用不成指令；主／C14／守卫同范围，原单位／method／来源／原卡保留，迁slice3_request_scope／execution_authorization／shared。 |
| SEM08／10：确认不是问句分类 | “是否使用净收益模型，退款计入还是不计入成本？”及同义英文；纯内部方法问题；skip／cancel、重复resume、旧卡／在途。 | 真口径差异有原卡与选择，纯方法非阻塞，不按词样计错预算或减少M06五问三卡；恢复一次、版本／停止与独立兄弟保持，迁confirmation_decision／runtime。 |
| SEM06：标题与显式scatter样式 | Actual profit、真实际／拟合却缺系列、Corporate revenue、时间／首日100标题；x=[2,1,3]与多y／color，省略／显式markers／lines+markers，仅换中英标题；默认两列、result_ref、非法或非scatter非默认值。 | 标题不误拒、不改数组／模式；scatter_mode与实际trace.mode、method_parameters／元信息／HTML／PNG／AA／冷下载一致，line样式不受控。坏参数读源／写图前拒；真缺系列／尺度矛盾仍拒，保六图、raw／normalize／index100、1—16输入／数组／坏SHA，迁chart_semantics／chart_contract／curve_fitting／M03及reader。 |
| SEM05／06／09：名称候选与真实角色 | 中英／无提示列名、grid_x等合法坐标；已核真实标识／单位限制、坏值／非有限、重复组、缺字段、原二元方法证明。 | 名称不独自禁止合法方法或确定单位；真实前提／风险／原卡有效。清洗保原值／坏值规则，profile候选不变事实，迁automatic_column_semantics与原P5-14方法族。 |
| SEM04／05／09：符号与单位词法 | The margin is -5%、冒号负数、中文负数；percent／%、percentage points／百分点、明确源单位、1,234.56；a-5、v2／模型2／日期／列表／坏指数。 | 完整词元／符号与独立源值同一，百分比／百分点不混，二元运算沿expression结构；opaque标签不冒测量，finite／precision／指数／未知单位负例保持。数量候选→绑定→review→AA→冷读，不靠只输出%回避英文输入。 |
| SEM01／07／08：语言原话与受众事务 | 英文初学者问p-values与confidence intervals；“请用英文／以后都用中文”及较晚要求、压缩／回退删除／undo、改受众、只要合计不要建议图；普通／准确改写／累计／B／repair／取消／review拒绝／save失败。 | 术语数不升级水平；主／B／review得到有效原话与必要压缩原文，自然理解表达；回退后无孤立语言状态。受众沿原prepare内review前save与异常政策，不改成AA后生效，87452015三处修复／前像保持；无语言字段／硬枚举／新调用，保M05六问／五维判据。 |
| SEM07／10：准确历史与容量 | 英文空格／短名／下划线旧标题、同义继续、长原问中间条件、准确task_id／answer_ref；负面大候选、同名多解、超限／未发表／坏SHA。 | 准确目标／修订进真实主／C14／review供料，不命中不当不存在；无关超限不取消独立项，缺材料具名、真多解原卡，不取latest。准确改写／单项／累计零重算原正式成员，迁n2_multiturn_context／history_context_repair／completed_business_continuation。 |
| SEM07／08／10：压缩与原件 | 摘要含2026却漏执行、正确无数字摘要、失败调用、较晚更正／否定／反证、连续压缩／冷恢复／坏归档／容量。 | 数字／工具名不证明完整或成功；原件先存、真实状态／配对／准确引用保留，缺归档／超限不伪完成，无摘要裁判，迁compact_preservation／p08_compaction_fidelity／fixed_compaction_protocol及C07／08。 |
| SEM01／02／09：检索／索引／受控规则 | 中英跨行业、引用／否定、准确工具名／英文同义检索；助手correct／用户引用“不是”；各层真实alpha／SHA、significance_alpha、英文自由规则、坏值。 | domain不排他隐藏，零命中不等于无能力，索引不造修订。中文稳定key是受控格式，不冒开放语义错误；规范化保默认／全局／对象／会话实际值／优先级／出处，坏值不回默认、不留新双协议。核心正确性后整理，无新前置门禁。 |
| SEM05／09：实际分析窗 | created_date／paid_date换序／改名、工具明确日期、真实过滤子范围、Python内部范围无明确结果窗。 | 实际窗仅真实参数／过滤／结果可证，不从首列或全表补；观测范围另保、未知具名，其他统计不连带丢弃，核evidence_statistics／研究注解／假设／正式证据及reader。 |
| SEM01／06／07／08／10：自然呈现与同一AA | 标量／组表／比较／拟合／HYP／REC、scope／method／缺口／共同限制；content／runs与同次presentation；同次新选非默认产品及合并／撤出，错／跨frame槽、漏／拒槽、“未验证”变“已验证”／偷换表头分母；v4旧／新AA、保存失败／迟到／回退／undo。 | 宿主保全表／值／单位／源版／证据／状态与默认必答，模型不抄整表；槽绑定准确事实位置，选产品与文字一次提交、合并不串槽，无额外prepare握手。漏／拒文字保必要事实／限制，表达不足沿原审核／缺口如实记。浏览器／工作台／刷新／独立冷读／MD／HTML／PDF／原数据下载同AA／SHA；旧字节不改／不翻译／重算，语言升版撤销不记通过。 |
| SEM09／10：软测量与规范引用效率 | P5-28同义中英与方向／数值反例、合法枚举／大小写／缺维度／未知／非整数／越界／截断／不可用；P1-04／P4-13另用长原问／多span／分隔核引用复用。 | 同标准不要求软分机械相等，有效维度保分、坏返回未评估、不补same／3或clamp，独立oracle不变。P1-04不承担软judge；source_ref／offset／全文SHA前后一致，局部与整链效率分列实测，未测不承诺速度，无新SLO／调用／平台。 |

图文件内audit／聚合hover／证据等级与必要限制归原P4-03／P4-10／P5-17同包迁移：原create_chart同次可选chart_text给稳定位置的自然文字，宿主保全部真实值／数组／计数／scope／方法／等级和必要说明，原一次审核核文字与事实一致；参数、全部生产／reader与独有HTML／真实PNG下载见证见核心设计§3.3.2。AA外层槽不冒图内完成，无语言字段／偏好、翻译调用、第三图系统、发布后另写或读取时改旧图；合同已明确但实施／验收仍待证，撤销设计不记通过。

原M／C／H、六保留样本、180／77、全部算法／声明模式／数值／权限／缺原件仍是分母；局部例、结构检查、删符号或单次模型回包不能替代同候选整包验收。按唯一计划§5／§7实施和授权。

### 6.3 消费者迁移与评审反例的独立见证（2026-11-26）

以下并入原SEM／M01—M06、C01—C12、H01—H12和原96行，不增分母或测试平台；候选／失败归因／实施状态见唯一计划§7.1。

| 原职责／原行 | 正常正例 | 必须保留的反例与实际消费者 |
| --- | --- | --- |
| SEM03／08；P1-07／12／15、P5-24 | 上传后、首个计算前让用户选全表记录数或amount均值；同次C14，选后真实3／20，暖／冷resume及重放一次效果；不额外start | 未选、卡生成失败不签已选择／原问完整；错版／错源／跨会话／旧卡与独立项保留；实际HTTP／SSE、浏览器原卡／刷新与同AA导出 |
| SEM01／06／10；P3-08／P4-07、P5-13／14／24 | 仅全表计数时允许内部准备，但正式结果不自动附诊断表；明确完整profile／日数／全组时全部交付，原方法／范围／必要限制保持 | 不让execution_deliveries扩大原问、不因未选删必答；B／局部拒绝／容量／保留／冷AA／MDHTMLPDF同一组成，未请求完整审计仍可按准确原件恢复 |
| SEM01／08／10；P5-14／16／20／23／24 | 独立输入完整恢复namespace；直接与Registry合法派发有frame／call；HTTP／冷恢复和导出隔离组件活scope | 真缺frame、外来活scope、坏namespace／字节／SHA、旧权限、错call仍拒且原效果不变；每个负例须到目标边界，不能让setup先错冒通过 |
| 原14族；P5-14—28 | 固定C14收到独立作者的实际proposed动作／准确源／文件SHA及方法范围；当前字段／回执消费者不依退休协议 | 同一原数值／方法／权限／故障oracle保留；公开summary不当raw JSON，旧plan字段不裁新资格；缺历史原件／环境／作者／实现／未到分列，注入异常核真实回滚／未公开 |

共用准备故障可放大成很多参数化失败；修复后仍要核每个原业务断言真正到达，不能把症状消失当原需求全过。完整相关／全库保实际collection、setup／call／teardown及未到／中断分母，记录新故障第一偏离与当次真实SDK原件；未录下的旧请求不补造。原完整浏览器和真实下载出口保持，不以固定作者、test_client或字符串检查替代。

### 6.4 成本收敛的独立见证（2026-11-26）

成本收敛不减SEM／M／C／H及180／77原分母；唯一计划§7.2.13—19负责实施，§7.2.20—21负责现有完整验证路线，不在本文复制当前状态。

| 既有职责 | 必须观察的实现行为 | 不能代替的原独立见证 |
| --- | --- | --- |
| 原预算／修正与必要卡 | 同根因拒绝按原上限及时结束，合法技术修正继续；继续旧业务卡不因无关当前请求变expired | 原真实Loop反馈repair、3／20首次选择冷热四支、继续旧业务sync／stream两支、取消／并行／耗尽及原C14次数 |
| 原结果读取 | 已接受原结果经刷新、冷读、改写和导出不增加分析fit／predict／聚合执行，原生产次数独立计数 | 原forecast2次／curve3次、KMeans／因素方法及原结果数值，源变／方法漂移／坏SHA拒复用；原AA字节不变 |
| 原自然呈现 | 收集槽位不完整格式化事实单元格，正式组成仍保全部所选值、方法和限制 | 3000记录／365点／完整表图、同scope／readonly位置、共同段与独有段、B／repair／失败保留及所有导出 |
| 测试分层与分页 | 完整分页原字节／91页义务由准确属主见证，真实入口保必要路由和篡改边界；组合规则全正反仍可达 | 旧node／独有断言到新属主＋接线见证映射；direct／registry差异、CRLF／Unicode／尾页／SHA／私有AA不减，无法等价替代则原例保留 |
| 成本证据 | 同输入／oracle／配置下分别记录wall、CPU、实际工具／拟合／渲染／准备次数及完整阶段耗时 | 不把更深正确执行当纯开销，不以固定作者签自然质量，不用删测试数／少保存原件／90分钟自动截断冒改善 |

共享正文及publication职责的验收补充：同一AA内多claim／inline／method／receipt共享公开跨度，原成员、单位、必要方法、审核／拒绝、覆盖及准确位置逐个可核，但不重复保存全文；start=0合法，Unicode字符位置不混文件字节。同值不同位置、拒绝／空／坏跨度、跨AA、私有邻叶和未审图不能借共享跨度取得资格。正常／B／repair／保留／取消／save失败、Workbench／CLI、刷新／冷读及MD／HTML／PDF／PNG消费同一原正式对象，全部所选3000行／365点及方法、原图SHA保留。

统计正确性由原producer及独立算法oracle见证，读取旧答不得再算A/B配对区间、DID p／CI或分布分位数“复证”；输入／来源／参数／版本／坏SHA仍拒复用。纯kernel全组合、注册公开合同和实际owner／权限边界、真实Loop路由、用户完整链分层见证，helper不复制生产准入／回执。原SEM具名测试可更名，但必须证明原操作、独立判据、正常与故障消费者均可达；计算sum180通过不代正式／冷读披露正确。当前落实与缺口只归唯一计划§7.1／7.2，不另设状态表。

结构性收敛的独立见证：对原forecast／curve／synthesis／Python／统计／监督模型，核原producer元信息只在唯一适配处映射，下游披露／显示／保存／冷读不各造工具语义或再跑同算法；同一既有产品类型增加方法字段不应迫使8—11个阶段文件各自解释。真实布局差异与原全部方法／权限正反保留，不按文件数验收。历史只读SHA不能独立证明当前请求权限；原正式体直接投影且私有snapshot不公开，源／规则／许可变更仍按原适用边界拒。事实／程序引用／示例三种数量权威不能因合算术原语串权，原精度／有向舍入和示例不授事实的反例必须保留。具体文件、全部消费者与交错迁移归唯一计划原22项，不新立验收阶段。
