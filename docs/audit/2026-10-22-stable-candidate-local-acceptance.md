# 稳定候选当前完整离线、S4实际浏览器与正式零调用预检

2026-10-22。按用户最新批准沿唯一计划§10.2执行。本批没有Provider、远端MCP、提交或推送；不是新的真实诊断，diag01—17失败、修复轮次及所有历史缺口保留。**当前完整离线失败，完整S4失败，正式预检阻断，正式S5完整通过仍0。** 不把固定传输的完成终态算作自然语义通过。

## 1. 候选和改动范围

- 唯一根D:\Project\Daily\data-agent，main，HEAD 883297dad3fb1197b403c558516f6d4a74162ecb；worktree列表、实际cwd及环境已核。开工813完整候选/489实现清单/198 dirty与diag17 post-closeout逐SHA核同，HEAD不是全部候选。
- `artifacts/s5-stable-candidate01/baseline.json`、source-snapshot.zip、candidate.patch、index-preserved.bin保存前像。索引原始79274字节及SHA `2b8691221d067a471defc320b1a85a982c603c870aa798695e7322392fd3b10d`逐字节保持；.env SHA `497e58d367806da3838396a3c1af3bf8d77685b91a3a8a6793e742ee00c39a42`保持，密钥未输出。69174字节产品架构文档及SHA43c2ef13…完整保留。
- 本批唯一测试文件改动是`tests/test_stage3c0b_plan_contracts.py`：已删除的公开record_analysis_plan入口断言迁移到现有宿主commit_analysis_plan及原schema/事务。无生产源码、依赖、配置或原业务oracle改动；没有恢复旧公开入口/别名/适配器。开工计划更新后，运行候选为813/489/**199 dirty**；完整离线full02和S4从开始到服务关闭逐SHA核同，见pre-closeout-identity.json和browser01/verification.json。
- 每批导入项目配置前重定向全部31证据变量，Provider禁用。full01/full02、plan01/plan02、prototype01、browser01、formal-preflight01分开保存身份；原输入和失败不覆盖。源码运行完成后才更新收口文档，文档前像另存documents-before-closeout.zip。

## 2. 当前完整离线结果与有限归类

| 运行 | 实际结果 | 含义 |
| --- | --- | --- |
| full01 | collection 1 error，27.83秒 | 原plan_contracts导入已删除record_analysis_plan；未执行测试，不算整库完成 |
| plan01 | 78通过/10失败，25.70秒 | 新迁移测试替换全局TaskManager污染相邻用例；原失败保留 |
| plan02 | 88通过/0失败，20.26秒 | 改为隔离原singleton的目录/计数器，保留原计划持久化、依赖、原子回滚、版本及禁止旧公开入口断言；三文件为plan_contracts、native_entry、native_ownership |
| full02 | **6040通过/2170失败/9错误/2跳过**，1695.81秒 | 原run_regression.py full-offline完整执行，8221节点，候选始终不变；未通过 |

全部JUnit、控制台、31变量、候选快照及运行原件归`full01-originals.zip`、`plan01-originals.zip`、`plan02-originals.zip`、`full02-originals.zip`，完整失败清单见`full02-failure-inventory.json`。

已能直接核定的范围：230项ImportError引用已删除record_analysis_plan，189项引用已删除_record_normalized_plan，共419项旧API迁移失败。9个setup错误均在test_s5_functional_contract.py：原夹具未走当前规范请求根的建立路径，调用_get_system_prompt时requirements为空，触发answer_owner拒绝；这些测试的业务断言尚未执行。139项invalid_fields、75项answer_ref缺失等是**报错签名计数，不是已完成根因归类**。不能把2170项全说成2170个生产缺陷，也不能全部归咎于旧测试。其余失败保留未逐项核定，不以大规模删测/降低断言收口。

当前full02内stage3c0b_plan_contracts 62、native_entry 18、native_ownership 8、renderer_compact 24、retained_publication 11均通过；只能签其范围。2跳过为未授权live smoke及Windows不允许symlink创建，后者仍是历史环境缺口，不冒充已核。

## 3. 当前S4完整矩阵尝试

冻结路线`combined_http_api_browser`，原M01—M06/20提示/3确认、13CSV及原oracle分母保持。全新端口56953、tmp/s4-stable-native01、六独立会话；原normal App的upload→chat→SSE→唯一持久终态→工作台/导出。固定外部模型只读取实际公开SDK请求并选择原生工具，不翻译旧提议，不读宿主内部状态；实际参数先经所投递schema校验。原一次固定审核只用于接线，不能代签开放语义。

| 场景/会话 | 原提示执行结果 | 原始反馈与未到达依赖 |
| --- | --- | --- |
| M01 cd0b73a33f55 | T1—3 completed；T4 failed | describe成功；compare_periods返回formal_plan_required，行动对比/后续出口未完成 |
| M02 78b09aea0a55 | T1 failed | curve_fitting返回formal_plan_required；D1—D7/D30家族/R²及交付未完成 |
| M03 1036bfc0af33 | T1 failed；T2 blocked | compare_periods返回formal_plan_required；六来源表/图、压缩及导出未完成 |
| M04 6630fdbe0813 | T1 failed；T2 blocked | preview后compare_periods返回formal_plan_required；竞争假设/源版替换未到达，不宣称已测其正确性 |
| M05 c926e5edc1e6 | 六原提示均completed | 一次describe，五次实际rewrite_answer显式选同一首答ID；只签固定传输接线/保值，不签完整自然M05 |
| M06 bb881bd53daf | T1 failed；T2—5 blocked | list_data返回consultation_execution_not_requested；3确认/公式/同版复用/新版重确认未到达 |

20原提示中14执行，**9为运行完成终态、5失败、6依赖blocked**；0/3确认到达。普通独立场景均继续，未删分母或把局部重跑拼为一批通过。原始反馈完整保存于raw-scenario-verdicts.json及各会话conversation/tool_outputs；不是从模型解释猜根因。

六会话实际IAB正文/工作台/同会话刷新及reload留AX和PNG。M05六份独立接受对象保留12条/120、未知单位、原日期范围/三限制，每份一张事实表/一份共同范围；render_trace覆盖各已回答义务。第二reply `reply_ef8171a6712c4f9aa171c19c89c2dc85`的UI与HTTP新MD/HTML原件，除生成时间及换行外正文/来源附录一致，原文件各自SHA保留，**不宣称两文件原字节相同**。HTML原件实际打开；MD直接打开被浏览器控制端拦截，实际打开未核，未用派生预览代签。

1440及实测747宽度已核；747工作台Esc关闭及焦点回原按钮通过。最初标747的桌面宽截图保留为失效尝试，以M05-747-confirmed和keyboard.json为准。hidden input自动选择超时后，按实际截图中的可见附件图标打开chooser，原CSV已附加，未额外发送分析请求；picker通过，不误记产品上传故障。HTTP导出检查初次CRLF/错误supporting_part_ids字段假设和同分钟同字节多文件假设均保留在本次工具记录，最终按原正文、render_trace和全部同字节原路径核定，没有改实现迁就检查。

**仍未签**：AC17、AC33/37、图/公式/3确认、完整压缩和冷进程恢复；依赖未到达与未核分别见verification.json。reload不是冷进程恢复。所有局部正面项不能签完整S4。driver退出0只说明矩阵尝试和原件记录完成，业务S4结果failed。服务PID5144/监听归属核实后关闭，端口释放、临时页关闭、视口复位。runtime只含server_start，实际Provider调用0，未触发forbidden_provider_transport。

## 4. 已证实的替换未贯通边界

**B1：原生正式计算缺宿主准入。** 全部tools源码只有describe_dataset注册了`declare=`。Tool.declare默认None；admit_native_call遇None即返回False，只有原工具声明才建立原需求子交付/正式步骤、源版与原计划事务。compare_periods和curve_fitting虽有公开schema/产物元数据，却没有实际准入声明；scope guard因此正确保留formal_plan_required，实际选择无法进入正式执行。不是换模型能解决的问题，也不是Renderer重排表格导致。另用全新原生固定distribution_analysis通过原App raw transport独立复现相同阻断（prototype01：1通过/2失败），旧提议夹具不再参与该反例。

**B2：无附件的原生目录检查没有数据责任承接。** _prepare_analysis_turn统一初始化intent_negotiation，ensure_request_root在无附件时uses_data=False；list_data既没有原生准入承接，也不在CONSULTATION_TOOLS中，故正式作用域前即遭consultation_execution_not_requested。这里不是本批调用了意图模型后“模型分类错了”，而是原生入口替换后默认宿主状态未被这项真实选择承接。不能通过提示要求先造一个计算目标或将所有咨询全开权限解决。

**T1：旧测试/固定传输仍依赖退役控制链。** 原tests/support/publication_runtime等仍发送record_analysis_plan、旧answer_bindings.v2/宿主字段。必须按同一业务oracle迁移实际原生输入，保留故障注入、权限/数值/来源/原子性断言。迁移测试本身不能代替B1/B2生产接通；本次只迁移具名plan_contracts，不批量处理419项或2170项。

这否定“描述统计M05接通即可推定全部能力承接”的假设；前几次收据仅签M05必要链，当前证据将余下必需能力确认为硬阻断，不能再以有限绿测申请正式S5。历史失败不清零，也不把本次固定本地失败添加成新的自然诊断轮。

## 5. 后续最小边界与验收，不是新执行计划

唯一顺序仍见总计划§10。本记录只给出本批失败所需边界：

1. 正式计算由**原生产者**基于实际已选参数声明精确数据、指标/日期窗口/模型/情景点及业务产品；宿主继续用原需求/计划事务绑定当前请求、源版、执行步骤与回执。模型选择方法和关系，宿主不生成未来业务计划。先compare_periods、curve_fitting及distribution原跨接口反例，再核原矩阵的图/假设/确认所需原能力；不能只给注册表补静态output_contract而认为可执行。
2. list_data当前会话目录检查沿原目录能力建立适合读操作的公开准入；不能要求不存在的数据先产生正式计算计划，也不能让这个入口授权跨会话/被撤回/不可见对象或衍生计算。缺文件的一个具体下一步由原一次审核对完整原请求裁决。删去依赖旧intent标签才承接该真实操作的被替代责任，保留原权限/确认/源版护栏。
3. 旧测试按具名责任映射迁移到真实原生选择和现有宿主事务；不恢复record_analysis_plan、不新增通用适配器/提示/审核/账本，不把全部生产者机械映射到describe。每个当前必需家族必须有真实正反链；原数值、方法、单位、来源、失效与任务完成oracle保留。
4. 原设计§5.3已明确新计算承接，但replaces_goal_id/撤回/来源替换等公开操作名、未来业务义务若原能力无法承接，仍须给出具体合同裁决；不能以“补declare”隐藏新权限/业务变更。正式族修复与这些新合同取舍必须分开说明，暂不在本次验证中改生产源码。

退出仍是当前必要反例/正常链、完整full-offline 0失败、同候选完整S4实际浏览器全部必需项、正式预检和精确新授权。无需可选模型或一般性能优化；多模型自然证据只随未来实际对用户宣称的支持范围补充，不限制模型掩盖B1/B2。修复后新候选重新签完整出口，历史本批failed不可改写成pass。

## 6. 正式零调用预检

`formal-preflight01/result.json`记录调用**原**run_p08_real_matrix._prepare(root, fresh_run, 800, port, diagnostic_turns=None)；socket audit hook禁止任何网络操作。原launcher返回`real Provider freeze requires a clean committed source tree`，run目录、freeze及账本均未创建；候选/索引未变，0Provider/0远端MCP，不改干净门、不拿diagnostic分支代正式预检。800只是参数上界草案，无执行授权。

当前还有full02与S4失败，故此时提交也不能获得正式准入，不申请无效真实额度或仅为过门提交。后续实际修复并满足§10.2后，再准备具名提交/保全清单，若需提交另获授权；正式S5仍要求**同一候选两批独立完整自然验收，各批精确新授权**。diag17余额/目录/旧授权不续用。

本批全量保全目录为`artifacts/s5-stable-candidate01`。full及S4原件ZIP、失败清单、候选快照、31变量、浏览器截图/AX、接受答案/导出/运行日志均在可持久保存位置；不只留tmp。收口后候选身份另存post-closeout-identity.json，文档变化不追溯改变执行候选。
