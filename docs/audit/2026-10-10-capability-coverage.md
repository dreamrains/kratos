# 已有能力承接清单

> 2026-11-27范围更新：用户已确认代码阶段检查点4b17993e并授权合入外围删减文档。[删除设计](../superpowers/specs/2026-11-27-peripheral-feature-removal-design.md)维护批准范围；[唯一计划](../superpowers/plans/2026-11-04-requirements-convergence-plan.md)原§7.2.11／16／17维护具体修改、测试迁移和状态。e1c43566仅合并文档；用户现已明确恢复同包实施及本地验证。实际实施、候选与未验状态只归唯一计划；原需求／历史证据保留，退出不记通过。

> 2026-11-22 目标导航：原行、原方法／数值／模式、原始输入与历史状态继续保留；当前目标为[核心设计](../superpowers/specs/2026-11-18-n2c-core-delivery-improvement-design.md)的无强制计划主循环、一次范围 C14 和自动证据。原工具／计划／任务内部接口可由新正常链等价承接，不为兼容恢复。用户已授权外围具体删除按建议执行；下表已具名确定范围与替代，批准退出不标 PASS，原 77 行保留为历史追溯。实际状态只见[唯一计划 §7](../superpowers/plans/2026-11-04-requirements-convergence-plan.md#7-唯一当前状态与下一出口)。下文历史“当前”不指新架构已落地。


2026-11-26追溯说明：原77行、方法／模式／数值及批准退出范围保持。原入口的当前替代职责必须覆盖实际生产者、公开合同、正常／直接／失败／恢复、持久读取和独立验证消费者；共用夹具或旧接口先失败不证明该能力已被业务验收，也不授权恢复退休入口。完整输入／namespace、frame／call所有者及多会话Context隔离归原真实属主；工具实际产出不等同原问必答。具体反证、已改待验及剩余映射只见[唯一计划§7.1](../superpowers/plans/2026-11-04-requirements-convergence-plan.md#71-2026-11-26代码评审后的接续闭包)，本文不复制候选／通过状态，不新增能力条目或删原独有见证。

2026-11-26成本与见证补充：测试的重复编排、组合矩阵及完整往返可在原独有断言有具名等价见证后退重；保原77行、声明模式／方法／数值／权限及全部独有正反，不以节点数升降、删行或历史通过代签。实现、文件与旧→新见证要求只见[唯一计划§7.2](../superpowers/plans/2026-11-04-requirements-convergence-plan.md#72-原96项内的详细执行任务)，原能力表不复制运行状态。

## 已批准的外围范围变更（2026-11-22）

依据用户“外围具体删除按照你的建议实施”的明确授权，以下是目标范围，实施和验证均在唯一计划逐项记录。与下方原 77 行的原合同／历史证据分开，不能把文档批准标成生产已删除或测试通过。完整删除闭包与测试迁移见[核心设计 §6–7](../superpowers/specs/2026-11-18-n2c-core-delivery-improvement-design.md#6-已批准的外围删除与保留范围)，实施顺序只归唯一计划。

| 原条目／关联功能 | 目标状态 | 影响与替代 |
| --- | --- | --- |
| task_create、task_get、task_list、task_update | 批准退出；实施／验证见唯一计划 | 通用待办及任务 CRUD／依赖／运行持久读写／API／UI／CLI 一起删除；RunStates／事件显示运行，真实证据／AA 结算交付，答复可给分析方案 |
| add_mcp_server、enable_mcp_server、disable_mcp_server、delete_mcp_server、list_mcp_servers、call_mcp_tool | 批准退出；实施／验证见唯一计划 | 同删 MCP 配置／目录／连接／动态 schema／注册／通用外部调用及管理；核心文件、SQL 和本地分析保留，不保禁用兼容链 |
| load_skill、unload_skill、enable_skill、disable_skill、delete_skill，及安装管理 | 批准退出；实施／验证见唯一计划 | 退出动态生命周期、全局配置及会话 loaded 状态；受控静态方法材料、目录和必要按需读取保留 |
| create_knowledge_item、update_project_rules，及知识更新／删除／弃用／恢复／经验确认写入 API／UI | 批准退出；实施／验证见唯一计划 | 删除产品内资料管理；知识／规则检索和会话索引一并退出；必要静态方法保留，计算证据与准确历史迁到现有属主 |
| create_memory_candidate、list_memory_candidates、extract_memory_candidates、confirm_memory，及晋升／自动注入／管理 | 批准退出；实施／验证见唯一计划 | 删除自动长期记忆运行链；保连续聊天、精确历史／压缩、显式当前偏好和真实确认；旧记忆只作存档 |
| write_file、edit_file | 批准退出；实施／验证见唯一计划 | 不提供任意文件写入／编辑助手；真实分析工具、图表和受控导出承担必要产物，不保旧参数转发 |
| export_output | 批准退出；实施／验证见唯一计划 | 当前实现仅把 data 转发给 export_data；调用者直接迁移，CSV／Excel／JSON 全格式及字节／回滚边界保留；会话／单答文档导出同时退出 |
| list_skills | 批准收敛；实施／验证见唯一计划 | 只读受版本控制的静态方法目录；删除动态 enable／loaded／会话加载效果及对应元信息字段 |
| read_file、list_files | 批准收敛；实施／验证见唯一计划 | 仅当前有权的选定来源／原件／受控产物／静态材料读取及目录；保分页、原件 SHA、边界与真实权限，删除任意路径助手和递归扫描 |
| search_knowledge、retrieve_knowledge_context、show_project_rules | 批准退出；实施／验证见唯一计划 | 2026-11-27范围取代此前保留决定：知识／项目规则服务与索引完整退出；静态方法、计算证据与同会话准确历史保留，不以新规则服务替代 |
| 项目／对象管理（关联 UI／API／CLI，不另增原 77 行） | 批准收敛；实施／验证见唯一计划 | 保最小空间新建／列表／选择／会话分组和命名空间隔离；删项目重命名／删除、已有会话搬迁／解绑及独立管理面板，不删业务目标／来源对象属主 |
| 只读 catalog 元信息（关联交付合同） | 批准收敛；实施／验证见唯一计划 | 保有权文件 contents／entries、datasets／transform_history、静态方法目录；删 mcp_servers／mcp_health 与动态 Skills 状态的生产／合同／消费者，不留空表兼容 |

表中涉及 24 个原入口的产品退出，其原行／模式／方法说明和历史原件仍原样保留。剩余条目不按简单减法认定已验：退休公开名字、合并入口、模式与核心行为仍需真实消费者和独立见证。测试中只为已退出产品存在的断言可随功能删除；支撑核心来源／权限／原子存储／证据／历史／导出的共享断言先迁再删，不为保绿恢复退休接口。

> 历史追溯清单：以下“当前”、候选和PASS均指当时证据，不代表2026-11-04候选现状。现行阶段与差异承接出口只见[唯一计划](../superpowers/plans/2026-11-04-requirements-convergence-plan.md)§2／§4／§7；旧入口须按原行为的现消费者或批准退役映射承接，不恢复旧公开工具。


当前接续：[S4交接](2026-10-18-s4-handoff.md)；以下保留原合同及证据状态，S4尚未执行。

当前候选424文件437f271efb906fafa9dcf422279aa888bafbba3efa6593a6fef3485ddb46d93f；128已实施并包含于最终整库。S3按127四包本地出口签收，官方full3 7930通过/0失败/2跳过；原180仍118完整/62局部/0待审，不是完成率。自然/视觉/历史缺口保留，105不重开、runtime536，Provider/远端MCP0，S4/S5未开始。

77入口/62能力元数据/22族；28个顶层枚举字段/106个值。当前有限合同逐行核原断言和共享owner，并与一次同源完整JUnit对应；静态if/名称关联不算执行证明，不声称任意输入全组合、自然语义、最终视觉或远端服务执行。

2026-11-22 S2静态复核：77原能力条目保留；28枚举字段／106值在现schema仍有声明，含add_mcp_server与transform_data的parameters声明。两个退休名字已注明现职责。kind=hypothesis按用户批准的同次审核正式片段＋当前测量迁移；实际行为、全部模式运行和持久消费者仍待同候选S4／S5，不将静态集合核对称通过。

| 入口 | 当前owner | 公开模式 | 有限原合同 | 当前执行证据 |
| --- | --- | --- | --- | --- |
| ab_test | [statistics.py](../../src/data_agent/tools/statistics.py) | method=auto/ttest/mannwhitneyu/chi2；unit_aggregation=sum/mean | A/B四方法及分析单位sum/mean/配对；DID四格原估计和独立方差；SHAP模型前提及版本/完整类别；随机分配/因果假设未验证仍保持。 | 5函数/18实例通过 |
| add_mcp_server | [mcp_tools.py](../../src/data_agent/tools/mcp_tools.py) | transport=stdio/sse/streamable-http | 本地三transport配置必需字段、保存/读回/失败保旧；缓存目录与动态schema；隔离Session stub原isError/返回内容透传及错误，不启动任何远端连接。 | 4函数/33实例通过 |
| analyze_time_series | [eda.py](../../src/data_agent/tools/eda.py) | 按当前公开参数及具名条件 | 分布线性分位数/ddof0/退化未知；相关三方法及全矩阵；漏斗三原算法与auto；cohort日历/月龄；分解sum/mean与时序有效范围；全部按原字段、范围及方法绑定。 | 3函数/9实例通过 |
| apply_type_conversion | [data_clean.py](../../src/data_agent/tools/data_clean.py) | target_type=/datetime/numeric/percentage_to_float/bool/category/date_int_to_datetime/numeric_with_suffix | 七转换及auto、六缺失策略、三IQR、去重后真实行数/新增缺失和独立子对象；坏值/全空未知、失败原子保旧。 | 3函数/30实例通过 |
| ask_user_question | [interaction.py](../../src/data_agent/tools/interaction.py) | 按当前公开参数及具名条件 | 单卡多题逐题归属、仅真实业务歧义暂停、原决定显式引用精确复用/过期/skip；同步流式及原请求竞争唯一终局。 | 2函数/15实例通过 |
| assess_readiness | [data_understand.py](../../src/data_agent/tools/data_understand.py) | 按当前公开参数及具名条件 | 描述/预览/类型建议/质量/就绪/解释/派生原列与实际记录；诊断未知不授方法就绪，真实读表权限和版本不变。 | 2函数/13实例通过 |
| attribution_analysis | [ml.py](../../src/data_agent/tools/ml.py) | 按当前公开参数及具名条件 | 分类三方法/回归四方法及实际holdout/CV独立oracle、原标签/混淆矩阵；forecast auto/backtest原候选及有序留出；SHAP逐类别与当前精确模型/目标/版本。 | 2函数/23实例通过 |
| call_mcp_tool | [mcp_tools.py](../../src/data_agent/tools/mcp_tools.py) | 按当前公开参数及具名条件 | 本地三transport配置必需字段、保存/读回/失败保旧；缓存目录与动态schema；隔离Session stub原isError/返回内容透传及错误，不启动任何远端连接。 | 1函数/4实例通过 |
| causal_analysis | [statistics.py](../../src/data_agent/tools/statistics.py) | method=did | A/B四方法及分析单位sum/mean/配对；DID四格原估计和独立方差；SHAP模型前提及版本/完整类别；随机分配/因果假设未验证仍保持。 | 5函数/15实例通过 |
| classification | [ml.py](../../src/data_agent/tools/ml.py) | method=auto/logistic/rf | 分类三方法/回归四方法及实际holdout/CV独立oracle、原标签/混淆矩阵；forecast auto/backtest原候选及有序留出；SHAP逐类别与当前精确模型/目标/版本。 | 3函数/33实例通过 |
| clean_data | [data_clean.py](../../src/data_agent/tools/data_clean.py) | missing_strategy=keep/drop/fill_mean/fill_median/fill_mode/fill_constant；outlier_strategy=mark/cap/drop | 七转换及auto、六缺失策略、三IQR、去重后真实行数/新增缺失和独立子对象；坏值/全空未知、失败原子保旧。 | 4函数/36实例通过 |
| cohort_analysis | [eda.py](../../src/data_agent/tools/eda.py) | 按当前公开参数及具名条件 | 分布线性分位数/ddof0/退化未知；相关三方法及全矩阵；漏斗三原算法与auto；cohort日历/月龄；分解sum/mean与时序有效范围；全部按原字段、范围及方法绑定。 | 2函数/9实例通过 |
| compare_periods | [eda.py](../../src/data_agent/tools/eda.py) | 按当前公开参数及具名条件 | 分布线性分位数/ddof0/退化未知；相关三方法及全矩阵；漏斗三原算法与auto；cohort日历/月龄；分解sum/mean与时序有效范围；全部按原字段、范围及方法绑定。 | 3函数/4实例通过 |
| confirm_memory | [knowledge_tools.py](../../src/data_agent/tools/knowledge_tools.py) | 按当前公开参数及具名条件 | 真实文件/SQLite记忆和候选状态；创建、检索、确认、提取、规则修改的前后原效果/事务/权限；注记不授数据事实。 | 3函数/10实例通过 |
| contribute_decomposition | [eda.py](../../src/data_agent/tools/eda.py) | agg_func=sum/mean | 分布线性分位数/ddof0/退化未知；相关三方法及全矩阵；漏斗三原算法与auto；cohort日历/月龄；分解sum/mean与时序有效范围；全部按原字段、范围及方法绑定。 | 4函数/28实例通过 |
| correlation_analysis | [eda.py](../../src/data_agent/tools/eda.py) | method=pearson/spearman/kendall | 分布线性分位数/ddof0/退化未知；相关三方法及全矩阵；漏斗三原算法与auto；cohort日历/月龄；分解sum/mean与时序有效范围；全部按原字段、范围及方法绑定。 | 5函数/24实例通过 |
| create_chart | [visualization.py](../../src/data_agent/tools/visualization.py) | chart_type=line/bar/stacked_bar/scatter/box/histogram/heatmap/pie/funnel；purpose=exploratory/evidence/insight；aggregation=/sum/mean/median/count；scale_mode=/raw/normalize/index100 | 九图种、三purpose、原aggregation/scale、单多指标/分组/组合标签、选择器与原数据/结果引用、真实HTML/metadata及故障；最终浏览器/PNG视觉保留S4。 | 11函数/151实例通过 |
| create_knowledge_item | [knowledge_tools.py](../../src/data_agent/tools/knowledge_tools.py) | 按当前公开参数及具名条件 | 真实文件/SQLite记忆和候选状态；创建、检索、确认、提取、规则修改的前后原效果/事务/权限；注记不授数据事实。 | 3函数/16实例通过 |
| create_memory_candidate | [knowledge_tools.py](../../src/data_agent/tools/knowledge_tools.py) | 按当前公开参数及具名条件 | 真实文件/SQLite记忆和候选状态；创建、检索、确认、提取、规则修改的前后原效果/事务/权限；注记不授数据事实。 | 3函数/10实例通过 |
| curve_fitting | [curve_fitting.py](../../src/data_agent/tools/curve_fitting.py) | zero_values=exclude/keep；value_scale=unknown/fraction/percentage_points | 长宽表、原power/exponential/logarithmic三族独立回归公式、零值/成熟度/人数权重/敏感性和同一交付；只在观测内拟合，不授已验证预测。 | 6函数/62实例通过 |
| delete_mcp_server | [mcp_tools.py](../../src/data_agent/tools/mcp_tools.py) | 按当前公开参数及具名条件 | 本地三transport配置必需字段、保存/读回/失败保旧；缓存目录与动态schema；隔离Session stub原isError/返回内容透传及错误，不启动任何远端连接。 | 2函数/15实例通过 |
| delete_skill | [skill_tools.py](../../src/data_agent/tools/skill_tools.py) | 按当前公开参数及具名条件 | 全局隔离目录发现/加载/卸载/启禁/删除实际效果，当前会话加载隔离及源失效；不增加调用或扩权限。 | 2函数/26实例通过 |
| derive_features | [derive_features.py](../../src/data_agent/tools/derive_features.py) | feature_type=time_features/lag_features/rolling_features/ratio_features/bin_features/onehot_encoding | 六feature_type、原排序/lag/窗口/分母零值/onehot类别和实际子列；坏JSON/列冲突原子拒绝、父源保留。 | 3函数/37实例通过 |
| derive_field | [data_understand.py](../../src/data_agent/tools/data_understand.py) | 按当前公开参数及具名条件 | 描述/预览/类型建议/质量/就绪/解释/派生原列与实际记录；诊断未知不授方法就绪，真实读表权限和版本不变。 | 1函数/21实例通过 |
| describe_dataset | [data_understand.py](../../src/data_agent/tools/data_understand.py) | 按当前公开参数及具名条件 | 描述/预览/类型建议/质量/就绪/解释/派生原列与实际记录；诊断未知不授方法就绪，真实读表权限和版本不变。 | 3函数/14实例通过 |
| detect_data_quality | [data_understand.py](../../src/data_agent/tools/data_understand.py) | 按当前公开参数及具名条件 | 描述/预览/类型建议/质量/就绪/解释/派生原列与实际记录；诊断未知不授方法就绪，真实读表权限和版本不变。 | 2函数/11实例通过 |
| disable_mcp_server | [mcp_tools.py](../../src/data_agent/tools/mcp_tools.py) | 按当前公开参数及具名条件 | 本地三transport配置必需字段、保存/读回/失败保旧；缓存目录与动态schema；隔离Session stub原isError/返回内容透传及错误，不启动任何远端连接。 | 2函数/15实例通过 |
| disable_skill | [skill_tools.py](../../src/data_agent/tools/skill_tools.py) | 按当前公开参数及具名条件 | 全局隔离目录发现/加载/卸载/启禁/删除实际效果，当前会话加载隔离及源失效；不增加调用或扩权限。 | 2函数/26实例通过 |
| distribution_analysis | [eda.py](../../src/data_agent/tools/eda.py) | 按当前公开参数及具名条件 | 分布线性分位数/ddof0/退化未知；相关三方法及全矩阵；漏斗三原算法与auto；cohort日历/月龄；分解sum/mean与时序有效范围；全部按原字段、范围及方法绑定。 | 3函数/10实例通过 |
| edit_file | [file_ops.py](../../src/data_agent/tools/file_ops.py) | 按当前公开参数及具名条件 | read/list真实分页及可见文件、write/edit原效果；路径隔离/失败保旧/元数据原件和完整输出；不能冒充上传源或事实。 | 2函数/10实例通过 |
| enable_mcp_server | [mcp_tools.py](../../src/data_agent/tools/mcp_tools.py) | 按当前公开参数及具名条件 | 本地三transport配置必需字段、保存/读回/失败保旧；缓存目录与动态schema；隔离Session stub原isError/返回内容透传及错误，不启动任何远端连接。 | 2函数/19实例通过 |
| enable_skill | [skill_tools.py](../../src/data_agent/tools/skill_tools.py) | 按当前公开参数及具名条件 | 全局隔离目录发现/加载/卸载/启禁/删除实际效果，当前会话加载隔离及源失效；不增加调用或扩权限。 | 2函数/26实例通过 |
| export_conversation | [report.py](../../src/data_agent/tools/report.py) | reply_target=conversation/current_answer | conversation及精确current_answer/reply_id，三格式/图链接/压缩原历史；保存唯一AcceptedAnswer后导出及失败回执，正文不重算。 | 3函数/15实例通过 |
| export_data | [data_io.py](../../src/data_agent/tools/data_io.py) | 按当前公开参数及具名条件 | CSV/Excel/JSON真实格式及SQL只读快照；换版/上传票据/时序精度/三格式导出原值；失败不造新对象或丢旧下载。 | 3函数/29实例通过 |
| export_output | [data_io.py](../../src/data_agent/tools/data_io.py) | output_type=data；fmt=csv/excel/json | CSV/Excel/JSON真实格式及SQL只读快照；换版/上传票据/时序精度/三格式导出原值；失败不造新对象或丢旧下载。 | 3函数/28实例通过 |
| extract_memory_candidates | [knowledge_tools.py](../../src/data_agent/tools/knowledge_tools.py) | 按当前公开参数及具名条件 | 真实文件/SQLite记忆和候选状态；创建、检索、确认、提取、规则修改的前后原效果/事务/权限；注记不授数据事实。 | 1函数/3实例通过 |
| forecast | [ml.py](../../src/data_agent/tools/ml.py) | method=auto/backtest | 分类三方法/回归四方法及实际holdout/CV独立oracle、原标签/混淆矩阵；forecast auto/backtest原候选及有序留出；SHAP逐类别与当前精确模型/目标/版本。 | 4函数/8实例通过 |
| funnel_analysis | [eda.py](../../src/data_agent/tools/eda.py) | mode=auto/steps/aggregate/rates | 分布线性分位数/ddof0/退化未知；相关三方法及全矩阵；漏斗三原算法与auto；cohort日历/月龄；分解sum/mean与时序有效范围；全部按原字段、范围及方法绑定。 | 5函数/32实例通过 |
| get_analysis_summary | [analysis_flow.py](../../src/data_agent/tools/analysis_flow.py) | 按当前公开参数及具名条件 | 六入口原文/公开字段/原呈现、canonical原算式、精确目录和正式DAG；同一原件事务及旧协议只读；新事实仅原生回执授权。 | 9函数/43实例通过 |
| interpret_dataset | [data_understand.py](../../src/data_agent/tools/data_understand.py) | 按当前公开参数及具名条件 | 描述/预览/类型建议/质量/就绪/解释/派生原列与实际记录；诊断未知不授方法就绪，真实读表权限和版本不变。 | 3函数/16实例通过 |
| list_data | [data_io.py](../../src/data_agent/tools/data_io.py) | 按当前公开参数及具名条件 | CSV/Excel/JSON真实格式及SQL只读快照；换版/上传票据/时序精度/三格式导出原值；失败不造新对象或丢旧下载。 | 3函数/9实例通过 |
| list_files | [file_ops.py](../../src/data_agent/tools/file_ops.py) | 按当前公开参数及具名条件 | read/list真实分页及可见文件、write/edit原效果；路径隔离/失败保旧/元数据原件和完整输出；不能冒充上传源或事实。 | 3函数/12实例通过 |
| list_mcp_servers | [mcp_tools.py](../../src/data_agent/tools/mcp_tools.py) | 按当前公开参数及具名条件 | 本地三transport配置必需字段、保存/读回/失败保旧；缓存目录与动态schema；隔离Session stub原isError/返回内容透传及错误，不启动任何远端连接。 | 3函数/31实例通过 |
| list_memory_candidates | [knowledge_tools.py](../../src/data_agent/tools/knowledge_tools.py) | 按当前公开参数及具名条件 | 真实文件/SQLite记忆和候选状态；创建、检索、确认、提取、规则修改的前后原效果/事务/权限；注记不授数据事实。 | 2函数/7实例通过 |
| list_skills | [skill_tools.py](../../src/data_agent/tools/skill_tools.py) | 按当前公开参数及具名条件 | 全局隔离目录发现/加载/卸载/启禁/删除实际效果，当前会话加载隔离及源失效；不增加调用或扩权限。 | 2函数/6实例通过 |
| load_data | [data_io.py](../../src/data_agent/tools/data_io.py) | 按当前公开参数及具名条件 | CSV/Excel/JSON真实格式及SQL只读快照；换版/上传票据/时序精度/三格式导出原值；失败不造新对象或丢旧下载。 | 3函数/5实例通过 |
| load_skill | [skill_tools.py](../../src/data_agent/tools/skill_tools.py) | 按当前公开参数及具名条件 | 全局隔离目录发现/加载/卸载/启禁/删除实际效果，当前会话加载隔离及源失效；不增加调用或扩权限。 | 2函数/6实例通过 |
| load_sql | [data_io.py](../../src/data_agent/tools/data_io.py) | 按当前公开参数及具名条件 | CSV/Excel/JSON真实格式及SQL只读快照；换版/上传票据/时序精度/三格式导出原值；失败不造新对象或丢旧下载。 | 3函数/14实例通过 |
| preview_data | [data_understand.py](../../src/data_agent/tools/data_understand.py) | 按当前公开参数及具名条件 | 描述/预览/类型建议/质量/就绪/解释/派生原列与实际记录；诊断未知不授方法就绪，真实读表权限和版本不变。 | 3函数/13实例通过 |
| quick_profile | [data_understand.py](../../src/data_agent/tools/data_understand.py) | 按当前公开参数及具名条件 | 描述/预览/类型建议/质量/就绪/解释/派生原列与实际记录；诊断未知不授方法就绪，真实读表权限和版本不变。 | 2函数/20实例通过 |
| read_file | [file_ops.py](../../src/data_agent/tools/file_ops.py) | 按当前公开参数及具名条件 | read/list真实分页及可见文件、write/edit原效果；路径隔离/失败保旧/元数据原件和完整输出；不能冒充上传源或事实。 | 3函数/19实例通过 |
| record_analysis_plan（公开名字已退休） | [analysis_flow.commit_analysis_plan](../../src/data_agent/tools/analysis_flow.py)＋[workflow_projection](../../src/data_agent/agent/workflow_projection.py) | 当前正式计划事务直接承接，不恢复旧工具 | 六入口原文/公开字段/原呈现、canonical原算式、精确目录和正式DAG；同一原件事务及旧协议只读；新事实仅原生回执授权。 | 21函数/107实例通过 |
| record_analysis_spec | [analysis_flow.py](../../src/data_agent/tools/analysis_flow.py) | 按当前公开参数及具名条件 | 六入口原文/公开字段/原呈现、canonical原算式、精确目录和正式DAG；同一原件事务及旧协议只读；新事实仅原生回执授权。 | 7函数/30实例通过 |
| record_answer_targets（公开名字已退休） | [request_requirements](../../src/data_agent/agent/request_requirements.py)＋start／continue＋真实确认＋[publication](../../src/data_agent/agent/publication/service.py) | 当前原义务与正式交付直接承接，不恢复旧工具 | 六入口原文/公开字段/原呈现、canonical原算式、精确目录和正式DAG；同一原件事务及旧协议只读；新事实仅原生回执授权。 | 9函数/32实例通过 |
| record_data_requirement | [analysis_flow.py](../../src/data_agent/tools/analysis_flow.py) | 按当前公开参数及具名条件 | 六入口原文/公开字段/原呈现、canonical原算式、精确目录和正式DAG；同一原件事务及旧协议只读；新事实仅原生回执授权。 | 7函数/30实例通过 |
| record_evidence_record | [analysis_flow.py](../../src/data_agent/tools/analysis_flow.py) | 按当前公开参数及具名条件 | 六入口原文/公开字段/原呈现、canonical原算式、精确目录和正式DAG；同一原件事务及旧协议只读；新事实仅原生回执授权。 | 16函数/72实例通过 |
| regression_analysis | [ml.py](../../src/data_agent/tools/ml.py) | method=auto/linear/rf/gbrt | 分类三方法/回归四方法及实际holdout/CV独立oracle、原标签/混淆矩阵；forecast auto/backtest原候选及有序留出；SHAP逐类别与当前精确模型/目标/版本。 | 4函数/41实例通过 |
| reload_data | [data_io.py](../../src/data_agent/tools/data_io.py) | 按当前公开参数及具名条件 | CSV/Excel/JSON真实格式及SQL只读快照；换版/上传票据/时序精度/三格式导出原值；失败不造新对象或丢旧下载。 | 2函数/20实例通过 |
| retrieve_knowledge_context | [knowledge_tools.py](../../src/data_agent/tools/knowledge_tools.py) | 按当前公开参数及具名条件 | 真实文件/SQLite记忆和候选状态；创建、检索、确认、提取、规则修改的前后原效果/事务/权限；注记不授数据事实。 | 1函数/8实例通过 |
| run_python | [sandbox.py](../../src/data_agent/tools/sandbox.py) | 按当前公开参数及具名条件 | 当前权限/真实读取/显式参数与timeout先核；真实子进程/重放/结构result及完整stdout原件；预算/原件/恢复故障不授虚假数值。 | 3函数/8实例通过 |
| search_knowledge | [knowledge_tools.py](../../src/data_agent/tools/knowledge_tools.py) | 按当前公开参数及具名条件 | 真实文件/SQLite记忆和候选状态；创建、检索、确认、提取、规则修改的前后原效果/事务/权限；注记不授数据事实。 | 2函数/11实例通过 |
| segmentation_analysis | [eda.py](../../src/data_agent/tools/eda.py) | 按当前公开参数及具名条件 | 分布线性分位数/ddof0/退化未知；相关三方法及全矩阵；漏斗三原算法与auto；cohort日历/月龄；分解sum/mean与时序有效范围；全部按原字段、范围及方法绑定。 | 2函数/22实例通过 |
| shap_analysis | [statistics.py](../../src/data_agent/tools/statistics.py) | model_kind=auto/regression/classification | A/B四方法及分析单位sum/mean/配对；DID四格原估计和独立方差；SHAP模型前提及版本/完整类别；随机分配/因果假设未验证仍保持。 | 4函数/30实例通过 |
| show_project_rules | [knowledge_tools.py](../../src/data_agent/tools/knowledge_tools.py) | 按当前公开参数及具名条件 | 真实文件/SQLite记忆和候选状态；创建、检索、确认、提取、规则修改的前后原效果/事务/权限；注记不授数据事实。 | 2函数/11实例通过 |
| suggest_column_types | [data_clean.py](../../src/data_agent/tools/data_clean.py) | 按当前公开参数及具名条件 | 七转换及auto、六缺失策略、三IQR、去重后真实行数/新增缺失和独立子对象；坏值/全空未知、失败原子保旧。 | 2函数/18实例通过 |
| synthesize_time_series | [multifile.py](../../src/data_agent/tools/multifile.py) | 按当前公开参数及具名条件 | 当前多源自然日对齐与独立来源/版本，缺失和不可比明确；原实际读取/子对象持久化，synthesis不得回读原表。 | 3函数/11实例通过 |
| task_create | [task_tools.py](../../src/data_agent/tools/task_tools.py) | 按当前公开参数及具名条件 | 同会话/项目任务create/get/list/update、依赖及普通生命周期；跨源身份/额外字段/外部依赖原子拒绝；原证据产品仅解锁对应计算。 | 4函数/12实例通过 |
| task_get | [task_tools.py](../../src/data_agent/tools/task_tools.py) | 按当前公开参数及具名条件 | 同会话/项目任务create/get/list/update、依赖及普通生命周期；跨源身份/额外字段/外部依赖原子拒绝；原证据产品仅解锁对应计算。 | 2函数/8实例通过 |
| task_list | [task_tools.py](../../src/data_agent/tools/task_tools.py) | 按当前公开参数及具名条件 | 同会话/项目任务create/get/list/update、依赖及普通生命周期；跨源身份/额外字段/外部依赖原子拒绝；原证据产品仅解锁对应计算。 | 2函数/8实例通过 |
| task_update | [task_tools.py](../../src/data_agent/tools/task_tools.py) | 按当前公开参数及具名条件 | 同会话/项目任务create/get/list/update、依赖及普通生命周期；跨源身份/额外字段/外部依赖原子拒绝；原证据产品仅解锁对应计算。 | 4函数/11实例通过 |
| tool_search | [registry.py](../../src/data_agent/tools/registry.py) | 按当前公开参数及具名条件 | 公开schema/关键词匹配/发现全范围顺序、真实激活；未知名及错误/权限拒绝不扩大范围。 | 4函数/23实例通过 |
| top_n | [eda.py](../../src/data_agent/tools/eda.py) | 按当前公开参数及具名条件 | 分布线性分位数/ddof0/退化未知；相关三方法及全矩阵；漏斗三原算法与auto；cohort日历/月龄；分解sum/mean与时序有效范围；全部按原字段、范围及方法绑定。 | 3函数/7实例通过 |
| transform_data | [data_transform.py](../../src/data_agent/tools/data_transform.py) | operation=filter/select/rename/sort/group_aggregate/resample/pivot/merge；freq=D/W/ME/QE/YE；merge_how=inner/left/right/outer | 八operation、pivot宽长、全部原聚合和五频率/四merge方法；原父血缘、额外源、子快照/独立质量合同、参数优先级和失败回滚。 | 7函数/58实例通过 |
| unload_skill | [skill_tools.py](../../src/data_agent/tools/skill_tools.py) | 按当前公开参数及具名条件 | 全局隔离目录发现/加载/卸载/启禁/删除实际效果，当前会话加载隔离及源失效；不增加调用或扩权限。 | 2函数/26实例通过 |
| update_project_rules | [knowledge_tools.py](../../src/data_agent/tools/knowledge_tools.py) | 按当前公开参数及具名条件 | 真实文件/SQLite记忆和候选状态；创建、检索、确认、提取、规则修改的前后原效果/事务/权限；注记不授数据事实。 | 3函数/14实例通过 |
| what_if_simulation | [simulation.py](../../src/data_agent/tools/simulation.py) | mode=sensitivity/predict/optimize | sensitivity/predict/optimize三方法独立原算式/当前模型/约束和不适用；情景与分配不是干预收益事实。 | 5函数/44实例通过 |
| write_file | [file_ops.py](../../src/data_agent/tools/file_ops.py) | 按当前公开参数及具名条件 | read/list真实分页及可见文件、write/edit原效果；路径隔离/失败保旧/元数据原件和完整输出；不能冒充上传源或事实。 | 3函数/19实例通过 |

[具名原断言及当前JUnit](../../tmp/acu11-final/mode-contract-proof.json)、[实际旧责任引用](../../tmp/acu11-final/private-responsibility-review.json)。verified_topn_producer/_register_topn_contract/_positive_limit/_persist_planning_record无生产引用；原输入校验、同一子合同owner、只读协议及事务连接owner仍有实际职责，不因私有命名删除。

[历史指定切片原文](../../tmp/acu11-final/capability-history-before-final.md)只作保留材料，旧“剩余待核”不再作为当前待办。105组正常链退役审核和全部原断言/内核实例保留；没有重新开启退役审核。

2026-11-26实现评审澄清：本清单的77项及原180行为、方法／模式／参数／数值／权限和独有验收见证保持。publication及测试瘦身删除重复职责，不按文件／行数／节点数削减能力；纯内核组合、注册合同与权限边界、真实路由及完整链按各自独立判据验证。退休node先证明原业务断言到当前属主和必要接线的等价替代；名字存在、相似测试或另一候选通过不代覆盖。本次未重跑本清单资格，现行候选／失败／未到达及暂停只归唯一计划§7。

## 已批准范围变更 2026年11月27日

本次范围已获用户批准，并在4b17993e阶段性结束后合入唯一计划原§7.2.11／16／17；生产删除和测试迁移尚未实施、未验。本轮只更新文档，实施与验证安排见唯一计划§7。

| 原入口或关联职责 | 当前批准目标差异 | 保留及追溯 |
| --- | --- | --- |
| search_knowledge、retrieve_knowledge_context、show_project_rules | 从2026-11-22的只读保留改为后续完整退出 | 当前知识咨询、静态方法、规范历史／压缩、准确AA／回执读取保留；原77行不改 |
| create_knowledge_item、update_project_rules、create_memory_candidate、list_memory_candidates、extract_memory_candidates、confirm_memory | 延续先前退出并清残留，不恢复写链／候选／注入 | 旧资料作为数据保留，规则服务不等于方法条件或宿主权限 |
| export_conversation | 整会话／current_answer／单回复MD／HTML／PDF新生成、标题审核、操作效果和全部按钮退出 | 原会话／正式答案／图和旧导出文件保留，混合原题中的分析判据不删 |
| export_data；原export_output数据模式 | 数据导出继续保留；export_output仅重复别名按旧裁决退出 | CSV／Excel／JSON原值、字节／类型／失败回滚／冷下载合同不减，不新增兼容入口 |
| EvidenceStore／管理搜索／索引／workbench及trust（关联职责，不新增原77入口） | 后续完整退出 | 计算证据、压缩、正式AA、正文首次结果、假设／建议和准确证据入口保留，网页主交互／设置／静态方法仍在 |

上方2026-11-22表及原77入口表保持原行和历史状态；其中继续保留只读知识／规则／索引／报告导出的表述在本当前批准目标中被具名替代。批准范围、待实施、实施删除和验收通过分列，不能减少原清单或把退出视为修复通过。其余声明模式、方法／数值、权限及独有原问见证保持。
