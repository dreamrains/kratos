# 测试义务与成本只读审计（2026-11-08）

审计钉住 N2 提交 `6be491dd3a8a9f034c5d3ec843a59cf7c4d2b33b`，分支 `claude/n2-protocol-20261106`。另一会话的源码/测试/计划在途改动均排除；本报告不修改唯一计划，不授予删除或运行权限，不构成第二实施计划。这里只写本审计报告和静态清单，未运行pytest（包括collection）、全量、Provider、浏览器或采样。

## 1. 结论与证据边界

现有测试库同时存在：明确重复、标题与实际判据不符、旧入口测试未迁、可降层的完整生命周期矩阵，以及必须保留的独立方法/权限/来源/冷恢复反例。不能说全部必要，也不能把高成本、旧文件名或历史缺原件一律当无用。P4四旧裁决模块/历史服务的退出已经取得具名证据，不重复把它们列为当前残留；但那次迁移不是全库去冗余审计。

本轮完成全树语法清点、函数体/参数重复比对、旧分类器静态消费者核对及原行为映射引用核对；对下表具名重复与12组HTTP矩阵作定点审阅。未完成4130个定义的逐条动态等价审计或180/77现候选整体验收；没有本轮墙钟或节省百分比。

## 2. 清点结果

| 指标 | 钉住提交的结果 | 限制 |
| --- | ---: | --- |
| 含测试定义的文件 | 296 | 不含纯支持脚本；不证明各文件必要或可删 |
| test_前缀函数定义 | 4132 | 含2个嵌套注册工具helper，不是4132个pytest节点 |
| 顶层/测试类语法候选定义 | 4130 | 仍不是实际collection |
| 函数级参数化装饰 | 1471 | 叠加轴会相乘 |
| 字面参数可确定部分的展开估算 | 8672 | 另54函数有动态参数；fixture/hook/类级装饰等尚未动态解析 |
| publication_runtime家族 | 12文件、387定义、1709字面展开 | 规模/形态是排查线索，不证明全冗余 |
| native_families + slice3 | 310定义、1198字面展开 | 算法与端到端层有不同职责，不整文件删 |
| 原行为映射 | 180唯一ID、399测试引用 | ID按去重计，不把附录重复行扩大分母 |

先前答复的4132/8674采用全AST前缀统计，其中2项是registry注册的嵌套低/高风险工具，非pytest独立用例。本次剔除后为4130/8672；这也说明不能把静态计数冒充精确收集。完整数据见[清点摘要](../../artifacts/test-obligation-cost-audit-20261108-r1/summary.json)及[函数清单](../../artifacts/test-obligation-cost-audit-20261108-r1/test-inventory.json)。

## 3. 明确重复、判据问题与旧入口

| 编号/处置 | 具名目标 | 已核事实及建议 |
| --- | --- | --- |
| D01 合并 | `tests/test_publication_synthesis.py::test_explicit_subquestion_requires_visible_result_or_specific_gap`；`tests/test_publication_synthesis.py::test_requirement_keyword_without_result_or_gap_stays_unassessed`；`tests/test_publication_synthesis.py::test_adjacent_requirement_number_does_not_cover_the_next_requirement` | 三个名称分别声称验证不同问题，但正文、输入、断言及装饰器完全相同，均为同一个未计算子问题场景。 保留一个共同缺口见证；另两个标题对应的“仅关键词”和“相邻数字越界”先核是否有真实不同输入的见证，没有则在低成本层补齐后再退役重复名称。 |
| D02 合并 | `tests/test_intent_classification.py::TestComprehensiveReport::test_short_report_keyword_chinese`；`tests/test_intent_classification.py::TestPriorityOrdering::test_report_beats_short_input` | 两处都调用plan_turn_intent("报告", NO_DATA_CTX)，断言同一枚举；类无不同装饰器或setup/teardown。 只需一个历史分类器见证，并入O01的owner迁移；此项与O01重叠，数量不相加。 |
| D03 合并 | `tests/test_verification_layer.py::TestCSeriesCalibration::test_c03_single_source_descriptive_fact_not_denied`；`tests/test_verification_layer.py::TestCSeriesCalibration::test_c07_missing_or_zero_semantics_not_fabricated` | 两处在同一类中记录相同研究注释并核实际sum=180；C07没有构造缺失或零值输入。 注释不能授事实权威的见证保一份；VP-C03保真实单源事实，VP-C07映射到真正缺失/零值及zero-policy见证，核原ID后再退役重复。 |
| D04 保留（修正判据） | `tests/test_web_overhaul.py::TestRewindUI::test_rewind_button_in_topbar`；`tests/test_web_overhaul.py::TestRewindUI::test_rewind_button_on_user_messages` | 两处都只断言showRewindDialog()在HTML任意位置出现，没有定位顶部栏或单条消息的控件。 先保两个控件/位置的业务义务，改为有位置约束的DOM/事件或合适UI证据；共同字符串检查可合并，不能把文本存在当浏览器行为。 |
| D05 合并 | `tests/test_comprehensive_analysis_flow.py::TestIntentClassification::test_fast_path_intents` | 参数列表从0计的18和19两行完全相同：(帮我看看这份数据, data_loaded, intent_negotiation)。 核nodeid引用后可只保留一行相同输入/判据；这里只确认一个静态参数位置，不承诺秒数。 |
| D06 合并 | `tests/test_publication_synthesis.py::test_unqualified_provenance_assertions_require_evidence`；`tests/test_publication_synthesis.py::test_provenance_taxonomy_rejects_unsupported_assertions_without_phrase_enumeration` | 函数体相同，但两组分别有5和3条不同来源分类文本，八条输入并不重复。 可合并为一个参数化实现，保全八条输入；固定作者先给reject，只证明拒绝后的发布行为，不证明自然模型能正确判断来源分类。 |
| O01 退役候选 | 85个函数/185个字面组合，完整清单见findings.json的O01 | 钉住提交的src/scripts里plan_turn_intent仅有定义，没有该函数的静态调用方，却有85个测试函数直接使用，字面参数可确定展开185项；同模块类型/常量仍有生产消费者。 分开原路由义务与作者准备用途：将原输入/独立oracle迁到dialogue/正常入口，再退役仅保护旧分类器的正例或旧助手依赖；保TurnIntent和共享常量，禁止整删intent.py。 |

上述四组同场景重复（D01/D02/D03/D04）有5个多余函数执行位置；D05另有1个重复参数位置。这里只确认语法/场景重复，不批准直接删6项，不证明能节省几秒；D02/D05又落在旧分类器集合里，不与O01相加。D04还缺两处实际UI位置的区分力，需要保留原行为并修正判据。D06的八条不同文本必须保留，合并实现不减少这些输入。

`plan_turn_intent`在固定提交的src/scripts中仅有定义，没有静态调用/导入该函数的消费者；当前正常入口消费dialogue的opening_scope/conversation_scope及原请求。intent.py中的TurnIntent、关键词常量等仍被生产消费，因此只审旧函数的测试职责，禁止按模块名整删。仓库外部调用/反射未证，O01需要先迁原输入与oracle到正常入口后再判退役。

原映射的VP-C03已有单源精确事实见证，VP-C07指向真实zero-policy用例；D03里的C07标题不应继续冒充缺失/零值覆盖。自动AST扫描还发现phase_comprehensive里两个return "ok"相同，但它们是低/高风险注册helper，装饰器及被测权限不同，已排除去重。这是必须手工复核的反例。

## 4. 完整HTTP矩阵降层候选

下表都是有条件降层候选，不是已经证明可删。保留每个方法/模式/数值/源版/权限及未知语义，用独立oracle在工具/产品层保持全矩阵，HTTP层按真正不同的输入合同、产品形状、效果、完成状态及持久消费者选择代表。新见证成立后才移除重复尾段，不能先删后找替代。

| 编号 | 当前完整HTTP目标及字面组合数 | 已有低层见证 | 必须保持/建议 |
| --- | --- | --- | --- |
| H01 | `tests/test_publication_runtime_inference.py::test_normal_app_did_actual_upload_plan_and_persisted_inference_boundary`；3 | `tests/test_trusted_publication_native_families.py::test_did_four_cell_point_estimate_and_independent_variance_oracle` | 保点估计/区间/缺单元格等区别；数值边界矩阵下沉，HTTP保完整及不可计算等不同交付形态。 |
| H02 | `tests/test_publication_runtime_inference.py::test_normal_app_ab_actual_upload_formal_method_plan_and_persisted_inference`；7 | `tests/test_trusted_publication_native_families.py::test_ab_each_public_method_has_independent_numeric_oracle_and_actual_method` | 保全部公开方法、配对/退化的独立数值判据；HTTP按结果/区间/未知形态选代表，不按算法标签逐一重跑公共尾段。 |
| H03 | `tests/test_publication_runtime_inference.py::test_normal_app_ml_actual_upload_formal_plan_model_metrics_and_persisted_explanation`；11 | `tests/test_trusted_publication_native_families.py::test_ml_classification_all_methods_preserve_original_label_mapping_and_confusion_oracle` | 分类/回归/SHAP及真实模型复用保独立见证；只审方法变化但SSE/保存/导出形态相同的重复，不能把三类业务并成一个例子。 |
| H04 | `tests/test_publication_runtime_inference.py::test_normal_app_cleaning_actual_new_table_partial_save_refresh_export`；5 | `tests/test_trusted_publication_native_families.py::test_cleaning_actual_filled_and_remaining_counts_match_created_object` | 保keep/drop/fill及真实新对象效果；策略数值下沉，HTTP保partial/complete等真正不同的持久状态。 |
| H05 | `tests/test_publication_runtime_inference.py::test_normal_app_type_conversion_actual_new_table_partial_save_refresh_export`；5 | `tests/test_trusted_publication_native_families.py::test_type_conversion_actual_values_and_audit_preserve_original_bad_value_policy` | 每个转换/坏值策略保低层全矩阵；仅在序列化和效果形态确实等价后分组保HTTP，不假定所有类型可互换。 |
| H06 | `tests/test_publication_runtime_inference.py::test_normal_app_distribution_actual_values_unknown_inference_sse_save_refresh_export`；6 | `tests/test_trusted_publication_native_families.py::test_distribution_degenerate_and_finite_ranges_keep_each_actual_column` | 保常数/单例/非有限/缺失/未知等结果；只有实际产品schema和失败处理等价时才共享生命周期。 |
| H07 | `tests/test_publication_runtime_inference.py::test_normal_app_funnel_actual_upload_exact_plan_full_results_sse_save_refresh_export`；7 | `tests/test_trusted_publication_native_families.py::test_funnel_missing_step_and_zero_denominator_stay_unknown` | 保顺序/集合/聚合/比例方法与零分母、缺步骤；不同产品种类仍有HTTP代表，等价后才替换公共尾段。 |
| H08 | `tests/test_publication_runtime_inference.py::test_normal_app_cohort_complete_months_actual_scope_sse_save_refresh_export`；6 | `tests/test_trusted_publication_native_families.py::test_cohort_complete_age_axis_distinguishes_observed_zero_and_future_unknown` | 保月龄、去重、排除及事件来源oracle；HTTP保矩阵完整性与观测零/未来未知形状。 |
| H09 | `tests/test_publication_runtime_inference.py::test_normal_app_segmentation_actual_clusters_unknown_std_scope_sse_save_refresh_export`；6 | `tests/test_trusted_publication_native_families.py::test_segmentation_closed_adapter_rejects_original_profiles_scope_and_receipt_tampering` | 保簇数/特征/范围、单例未知标准差和全画像；每个场景产品证明成立后才减少同形状往返。 |
| H10 | `tests/test_publication_runtime_inference.py::test_normal_app_topn_original_precision_exact_range_and_real_effect_sse_save_refresh_export`；6 | `tests/test_trusted_publication_native_families.py::test_topn_original_values_actual_sort_scope_and_real_derived_table` | 排序/范围/字段/精度下沉；HTTP只读结果和保存新对象/实际操作效果仍独立保留。 |
| H11 | `tests/test_publication_runtime_tabular.py::test_normal_app_forecast_original_points_unknown_bands_scope_sse_save_refresh_export`；6 | `tests/test_trusted_publication_native_families.py::test_forecast_finite_scope_and_duplicate_sum_are_audited` | 保小时/重复/缺失/短序列/不规则时间oracle与点/区间缺口；只替换公共生命周期，不删预测义务。 |
| H12 | `tests/test_publication_runtime_modes.py::test_normal_app_correlation_upload_plan_original_matrix_sse_save_refresh_export`；2 | `tests/test_trusted_publication_native_families.py::test_correlation_all_public_methods_preserve_full_matrix_and_undefined_cells` | 保三方法、全部矩阵单元和未定义值；先对照已有正式计划/重载见证，再选有区分力的HTTP方法组合。 |

K01保留：merge的structured/legacy是公开兼容形态，resample的operation/table是效果与结果差异；不能见尾段一样就合成一个happy path。K02保留分母/窗口/成本/确认和真换源独有行为；已有七项计量里known30/choose_buyers较慢，主要回执重复工作属于生产成本，不构成删除真实业务分支的理由。具体目标在[处置清单](../../artifacts/test-obligation-cost-audit-20261108-r1/findings.json)。

## 5. 历史映射与未验项

399个测试引用中，367可按记录路径静态定位，24个叶函数存在但类限定路径不全，8个旧函数名不存在。后两类是导航/承接欠账，不直接证明行为丢失，也不证明其他当前测试多余。全部引用及原ID见[映射审计](../../artifacts/test-obligation-cost-audit-20261108-r1/behavior-reference-audit.json)。

| 旧引用中未找到的函数名 | 原行为ID |
| --- | --- |
| `tests/test_execution_control.py::test_explicit_hypothesis_task_exposes_stable_ids_after_plan_before_evidence` | IC-Q14 |
| `tests/test_execution_control.py::test_python_fallback_allows_native_versioned_receipts_without_clearing_gap` | IC-Q08 |
| `tests/test_p08_boundary_finalization.py::test_m02_boundary_conclusion_finalizes_after_fallback_guard` | CP-AC07, VP-N12 |
| `tests/test_p08_boundary_finalization.py::test_m02_unbound_d30_value_still_rejected` | VP-N12 |
| `tests/test_publication_runtime_sessions.py::test_s3_original_e05_normal_deferred_read` | VP-E05 |
| `tests/test_slice3_method_integrity.py::test_f1_normal_original_nine_metrics_first_explicit_cost_or_missing_cost_keeps_supported_payments` | IC-B02, IC-M09, IC-Q05 |
| `tests/test_slice3_method_integrity.py::test_original_p5_ac16_both_real_results_omitted_repurchase_is_host_delivered` | CP-AC16, CP-AC30 |
| `tests/test_source_unit_boundary.py::test_ac25_normal_reuse_replans_original_unit_without_recomputation` | CP-AC25 |

diag16/19/20精确历史重放与旧字节读取仍按最新用户裁决保留“不可恢复、未验”，不伪造、不直接删/skip。P4已删除四模块及旧服务的记录见[迁移审计](../../.worktrees/n2c/docs/audit/2026-11-07-p4-consumer-migration.md)；原768函数名保留仅防迁移漏项，不是永久保留每个函数或证明每条assert等价。

## 6. 测试程序与入口

scripts/testing下8个Python程序加1份矩阵合同均在现行tests/TESTING.md/验收路线中有明确角色：run_regression及regression_evidence负责离线与留痕；p7 rehearsal负责Provider禁用正常app；real_matrix与http_matrix分担真实调用launcher/driver；scenario_audit与合同做离线审计/原输入；tool_surface_smoke与dependency_preflight做隔离smoke/依赖。没有证据把它们作为一组旧脚本直接删除。名字P7/P08不等于无用；本轮未执行任何入口，也不判整个tmp/历史脚本均可清理。

## 7. 成本与有效性结论

现有成本只有历史G3分布、已落地known30同输入对照和其他候选的具名局部JUnit。本报告不将不同候选/探针/覆盖范围的时间相加、排名成当前全库成本，也不从节点减少推导墙钟收益。历史timing-table七项与G3分布仅作优先审阅线索；当前分支修复在途，尚无当前完整合法collection的全库成本。

固定作者可以证明宿主在给定动作/裁决下的工具、守卫、编排和持久化；它不能自动预测真实模型会构造该动作、正确理解原问或给出有用解释。D01/D03/D04还表明不同标题可重复同一个观察，D06则由作者明确给reject，不是系统自动识别来源分类的语义证明。局部资格、历史全量、HTTP-only、浏览器和真实Provider必须分层报告。当前N2正在替换职责，本轮没有“当前上万项全绿”的证据。

## 8. 建议供唯一计划既有队列承接

本报告不改正在实施的唯一计划或抢文件所有权。可先在无共享冲突的范围核D01–D05及O01：原义务→当前owner→独立判据→保留/合并/降层/退役→最小新见证→旧实现退出。H01–H12随后按真实成本和独有覆盖复核，K01/K02保留区分，不设置拍脑袋的目标节点数或“删一半”指标。每次同时报告重复执行减少、判据区分力和生产路径墙钟，缺证据就记未取得；不靠增加新平台/runner/全量批来审计。

审计只完成具名E0判断；动态等价、UI位置、自然语义、缺原件替代及180/77整体验收不在本轮签收范围。
