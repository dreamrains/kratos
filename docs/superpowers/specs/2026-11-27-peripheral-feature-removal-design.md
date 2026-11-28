# 外围功能删除与核心分析保留设计

2026-11-28适用性更新：外围范围不扩大；最终诊断后按C01—C04同步三PRD、核心设计和唯一计划。已退出模块只核剩余消费者，不能再次列为待删生产者。本设计的历史定位不代表当前源码存在性或通过。独立C14、B／默认作者修复、逐成员披露、业务账本、事务回滚和生产重算现已按用户裁决退出目标；涉及共享职责以下按当前表述替代。

日期：2026-11-27（Asia/Shanghai）。2026-11-27，用户已确认4b17993e阶段性结束并授权合并；外围文档04aac2a9已纳入[唯一计划](../plans/2026-11-04-requirements-convergence-plan.md)原§7.2.11／16／17。范围已批准。e1c43566文档合并时，代码删除／共享职责与测试迁移尚未实施，行为未验；该检查点仅含文档。用户随后已明确恢复同包实施及离线／HTTP／浏览器验证；当前实施、候选和未验项只归唯一计划，不沿用本段历史状态作当前结论。

本设计维护已批准的稳定删除边界与保留职责，不维护第二份实施计划、负责人、候选、进度或完成台账。正式安排仍只进入[唯一实施计划](../plans/2026-11-04-requirements-convergence-plan.md)。原[产品 PRD](../../product/data-agent-product-requirements.md)、[发布 PRD](../../product/trusted-answer-publication-requirements.md)、[上下文 PRD](../../product/2026-11-11-context-and-multiturn-requirements.md)已同步本次批准的范围差异；当前任务、候选和状态只归唯一计划。

## 1 范围依据与生效边界

用户先提出暂时删除知识系统、记忆系统、会话导出和网页工作台，集中改进数据分析，之后再逐项重构；随后明确保留网页、只删右侧工作台，保留会话历史与压缩、计算证据和正式答案原件，并补充项目规则、会话检索以及全部配套网页和按钮。此前先隔离文档以保护在途实施；现在用户已通知阶段性结束，允许增量合并并更新唯一计划。该文档合并轮未改代码／测试；后续恢复实施按唯一计划当前状态推进。

隔离分支为 `codex/peripheral-removal-docs-20261127`，文档基线为 `fe0fb5aedf8f38a1fd9450cdc701ff148779a710`。源码定位参考该基线及此前主工作树的只读观察，不携入其未提交源码、测试或计划 WIP。已核主树阶段检查点4b17993e；仅合并04aac2a9文档增量，未带回旧计划。实施时仍按现行候选反查全部消费者。

本次具名裁减优先于之前“保留只读知识／项目规则／会话索引／会话导出／工作台”的目标条款；其他分析方法与数值保持；权限、审核和历史保证按最新C01—C04及A01—A08具名变更。该优先关系现为唯一计划的当前批准范围，不表示代码已退出这些功能。文档完成不等于生产删除或验收通过。

## 2 删除边界与核心保留合同

| 职责 | 批准删除范围 | 必须继续保留的行为 |
| --- | --- | --- |
| 知识系统 | 知识库模型、文件／SQLite 运行存储、查询、检索、自动供料、工具与管理接口 | 无文件知识咨询、受版本控制的静态分析方法材料及有权只读入口；不新建替代知识服务 |
| 长期记忆 | 候选、确认、提取、晋升、管理、注入及当前残留；不因历史字段复活 MemoryStore | 当前输入和有效历史中的明确约定、偏好、真实确认与会话连续性 |
| 项目规则 | 全局／项目／会话 project_rules.md 自动读取、合并、默认规则生成、show_project_rules、规则管理及文件规则供审接线 | 当前输入及有效历史里的业务口径；真实工具默认参数、方法条件、读写权限、字段披露、确认及预算守卫 |
| 会话检索 | 跨会话关键词／全局搜索、EvidenceStore 会话索引、保存时自动索引、手动索引和重建 | 会话列表与打开历史；规范历史、压缩原档、按准确身份定位并读取 AA／回执／原工具结果，继续支持准确续问 |
| 会话和答复导出 | export_conversation、整会话及 current_answer／单回复的全部新导出链，含Markdown／TXT静态文本替代 | export_data 的 CSV／Excel／JSON、真实图表及现有图／数据文件查看下载；聊天中的 Markdown、表格、公式与 Mermaid 显示 |
| 右侧工作台 | 侧栏、窄屏抽屉、结果聚合／待验证列表／侧栏建议投影、/trust 和专属持久缓存 | 网页聊天、上传、SSE、确认、停止、当前运行、正文首次有用结果、正文证据、图表、历史／刷新／冷读 |
| 配套网页 | 知识页、会话搜索和索引页、规则与记忆残留入口、会话及单答导出菜单／按钮／图标、工作台相关页面状态 | 模型设置、静态方法材料页、项目空间最小新建／选择／分组、会话列表、产物弹窗中的保留文件查看与下载 |

项目规则文件不能与宿主权限政策混同；独立C14及其业务范围合同按DEC-A01退出；规则服务删除后仍保真实来源版本、会话／路径、方法实际参数、必要确认与资源守卫，披露语义由主模型和原一次审核判断。会话搜索索引不能与计算证据混同；删除索引不删除完整结果、方法、回执、来源血缘、精确引用或接受答案。

## 3 成本与产品影响

知识／规则／会话索引一起退出后，knowledge 包可完整删除，避免保留只读运行尾部；成本为中等，重点在提示、历史保存、规则供审和混合测试。当前源码没有发现完整自动长期记忆链，也没有独立项目规则管理页，实际需清理残留，不把历史功能名当作仍有完整实现。

会话导出成本为中等偏高：它同时承担整会话、准确本次答案、标题审核、执行权限、效果证明和提交后状态；只删按钮会留下完整后台运行链。工作台成本为中等：除界面外，其索引写入和运行中结果读取已接入主链，必须先迁服务正文的职责，再整包退出。

删除后不会再自动补入持久规则或跨会话搜索材料，用户应在本次输入或有效同会话历史中给出业务约定。退出新报告文件生成是明确的交付范围裁减；不新增Markdown／TXT静态下载替代。复制正文仍可用，数据导出不冒充报告导出。网页和 CLI 的分析、证据、假设、建议、连续会话仍为核心。检索／索引维护和导出分支减少不构成性能提升证明；首次有用结果、正式完成时间及实际调用成本仍须观察。

## 4 生产文件与运行接线

### 4.1 整文件删除清单

以下路径均相对仓库根。共享职责在同一删除包内迁到现有属主；不留转发、兼容入口、禁用开关或备用实现。

| 文件 | 删除边界与前置迁移 |
| --- | --- |
| `src/data_agent/knowledge/__init__.py`、`library.py`、`retrieval.py`、`evidence.py`、`rules.py`、`models.py`、`sqlite_store.py` | 整包退出；先解除 Loop、历史索引、工具、管理接口及发布规则依赖；计算证据存储沿原属主保留 |
| `src/data_agent/tools/knowledge_tools.py` | 删除 search_knowledge、retrieve_knowledge_context、show_project_rules、服务单例和测试重置函数 |
| `src/data_agent/tools/report.py` | 删除整会话／单答复导出、HTML／PDF 转换、导出图表拼装、附录及其辅助函数；先迁所有共享测试观察 |
| `src/data_agent/agent/workbench_view.py`、`trust_view.py` | 仅将服务正文的当前请求产品读取／渲染迁出，随后删除工作台构建、聚合及缓存模型 |
| `src/data_agent/web/blueprints/management.py` | 当前全部接口均为知识、会话索引及搜索，整文件删除；静态方法材料由保留的 capability_admin.py 承担 |
| `src/data_agent/web/static/icons/kratos-export.svg` | 全部会话／答复导出引用移除后删除；不误删压缩、回退及通用文件下载图标 |

### 4.2 主循环与会话

| 现有属主 | 需要调整的职责 | 保留条件 |
| --- | --- | --- |
| `agent/loop.py`、`prompts.py` | 删 _build_retrieval_query、知识服务、project_rules 快照、domain_knowledge／experience_log 及相关缓存；删提交后导出初始化／事件／通知 | 原消息／有效修订、实际来源票据、无数据恢复提示、工具面与正常请求出口保留；user_requirements仅真实表达输入可保，旧业务义务投影退出；no_data_recovery保当前request_context接线，不恢复借project_rules供料的旧参数 |
| `session/history.py` | 删 _try_index_session_evidence 的保存／回退调用、session_knowledge_dir、提交 AA 时的 workbench_answer_scope／workbench_answers 写入及对应回滚字段 | 规范 JSON／JSONL 历史、原始工具对、transcripts／tool_outputs、必要提交事务／并发、AcceptedAnswer／准确读取及会话分支保持，不做业务状态事务回滚 |
| `agent/analysis_state.py` | 删 workbench_answers 的字段、序列化、读取与失效清理 | accepted_answers、evidence_records、tool_receipts、假设、真实执行记录和来源状态保留，宿主业务义务账本退出；不将旧字段变成新请求运行权威 |
| `config.py`、`project_manager.py` | 删 knowledge_dir 自动创建；修正关于长期知识归属的失效说明 | workspace／sessions／projects 命名空间、SQL 配置、模型设置与隔离保留 |
| `migration.py` | 删除 collect_legacy_project_knowledge_for_review 及专属调用／测试 | 真实数据与会话迁移职责保留；不新增清空历史知识的迁移脚本 |
| `agent/repl.py`、`tools/registry.py` | 删 /export、相关 help／报告替代提示、知识三工具、导出能力／分组／效果角色及 schema；搜索与默认工具面同步 | list_skills、get_analysis_summary、静态材料、/compact、会话／回退／分析命令和 data export 保留，不按 knowledge／report 字符串整组盲删 |

### 4.3 操作与发布

| 现有模块 | 退出的专属职责 | 不得连带删除 |
| --- | --- | --- |
| `agent/operation_contracts.py`、`operation_effects.py` | CONVERSATION_OPERATIONS、格式归一化、会话／当前回复来源绑定、deferred 状态、导出文件效果与权限范围 | 数据载入、清洗变换、数据导出、程序、业务和记录操作的真实合同与回执 |
| `agent/request_requirements.py` 与 Loop 调用点 | 仅服务会话导出的 record_operation_delivery_failure 和原操作失败登记接线 | 原问与有效修订、真实源变／撤回／确认及其他实际失败；不保宿主义务／必要范围分母 |
| `publication/facts.py`、`snapshots.py` | deferred_report_titles、导出来源与标题快照／终检供料 | 计算事实、原件、产品、来源及正式提交终检 |
| `publication/service.py`、`live_review.py`、`runtime.py`、`renderer.py` | report_title 提议／审核／保留、导出标题专属 trace、export_report_deliveries、后置导出事件／效果呈现 | 原一次开放内容审核、图表／表格标题、事实与方法、同次审核部分保留／有限纠正、失败状态和正式正文 |
| `publication/review_rules.py` 及 `answer_references.py`、`turns.py`、`continuation_view.py`、`answer_source.py` 等 | 文件项目规则生产、规则层解析、rule_context／rules_json 运行供料及仅为该服务存在的比对／缓存；逐消费者删除，不能留空对象壳维持旧服务 | review_method_preconditions 对应的方法条件目录、真实工具参数、当前请求约定、来源／权限／方法适用性和准确原答复用 |
| `publication/products.py`、`answer_source.py`、`session/public_messages.py` | 删除新导出操作专属成员识别、报告产物适配与已退职责；接回保留的当前正文产品投影 | 精确正式成员、方法详情、已审解释／建议、假设与原证据；历史数据不反授当前执行权 |

删除规则读取不能改变统计工具的默认参数。alpha 等实际方法值应按原工具参数及真实结果取证；当前原话中的业务口径仍由现有请求与原一次语义职责处理，不新增规则编辑器、口径服务或审核层。旧 AA 中冻结的规则／导出／工作台相关元信息作为历史数据保留；历史展示沿已保存正文、接受成员和通用原件校验读取，不重新运行旧规则解析、导出效果或退休工具。

实际开工须以引用、动态导入、工具注册／schema、正常／回退／直接／持久读者补全消费者。本文的文件定位不是固定数量门槛，不可据此跳过新增消费者。

## 5 正文首次结果与网页删除

### 5.1 工作台共享职责的迁移

旧工作台设计曾将inflight_reply／inflight_revision挂在/trust，并以“已核结果，解释待交付”提示。该历史定位不能恢复/trust、workbench缓存、全量默认产品展示或第二AA索引；已退模块不重建。

正文继续沿现有SSE、/run-state及确有活消费者的/analysis接线展示运行进度、明确标记的草稿和受控产品占位；真正可见产品须是主模型已选择并经宿主实际访问投影的原件。草稿产品有真实工具结果不等于整答已审核；不得使用“正式完成／审核已通过”的旧提示。组件更新按实际运行／产品版本触发，不轮询重建全部历史，不新建持久预览库或另一渲染器。

实际session／turn／request、来源版、产品身份／读权和必要方法仍核；披露语义交主模型／原审核，不恢复逐成员证明。错轮／坏原件不冒当前结果。正式完成来自可靠保存后的同一AA／reply；草稿可先见、可纠正／删除，刷新／断连／旧答读分别按真实状态展示。

### 5.2 前端清理

| 文件与位置 | 删除／调整 | 保留 |
| --- | --- | --- |
| `web/templates/index.html` 的 analysisWorkbench／drawer | 右侧 aside、打开／关闭按钮、遮罩、折叠、侧栏页签、键盘捕获、窗口事件和关联 inert | 聊天主区、真实确认卡、正常滚动及主交互焦点 |
| 同文件参考资料页面 | 知识库、会话搜索、全局搜索、重新索引、记忆／规则残留入口 | 原静态方法材料内容，不为剩余单栏目新建管理系统；模型设置保留 |
| 同文件会话菜单／回复气泡／产物弹窗 | 整会话和单答复导出、当前答复导出菜单、图标与格式选择 | 复制正文、会话打开／分组、实际图／数据文件查看下载及产物弹窗 |
| `web/static/js/app.js` | 删 knowledge／evidence／global search 状态与方法、indexEvidence、loadTrustView／trustView、抽屉和工作台辅助、lastWorkbenchResult、exportSession／exportConversation／exportSingleReply；观察者改读保留的运行／正文草稿／正式AA，/analysis仅在实际活消费者需要时保留，不是工作台 | 上传、SSE、停止、确认、模型设置、手动压缩、刷新／冷恢复、正文证据及产物访问 |
| `web/static/css/app.css` | 删专属工作台／检索／记忆／导出样式与不可达选择器 | 正文证据 details 当前复用 workbench-conclusion-details，先改为正文证据命名再清理；共享布局／方法页／设置样式保留 |
| `web/blueprints/chat.py`、`sessions.py`、`app.py`、`capabilities.py`、`artifacts.py` | 删后置导出通知、退休路由／blueprint 注册／能力声明；文件拒绝提示不再指向已删 reply export | 正常终态／错误通知、会话和正式证据读取、受控文件服务及私有原件拒绝；不能因删导出开放 AA／transcripts／tool_outputs |

### 5.3 必须撤掉的路由

| 方法 | 原接口 |
| --- | --- |
| GET | `/api/management/knowledge`、`/api/management/knowledge/search`、`/api/management/domains` |
| GET | `/api/management/search`、`/api/management/evidence/search` |
| POST | `/api/management/evidence/index` |
| GET | `/api/sessions/<session_id>/trust`、`/api/sessions/<session_id>/export` |
| POST | `/api/sessions/<session_id>/export-reply` |

退休接口从路由表删除，精确路径不再成功执行，不保兼容重定向、空列表占位或通用路由转发。`/api/skills`、`/api/compact`、会话／run-state／analysis、准确 replies/evidence、图与数据文件服务继续保留。当前没有独立项目规则管理页／写接口，不为凑删除清单新造旧页面。

## 6 原件与依赖处置

会话历史、JSONL、压缩 transcripts、完整 tool_outputs、计算结果、回执、源版／血缘、图原件、正式 AA 与原始需求／失败证据保持原字节及摘要。已有真实知识、记忆、规则文件和 SQLite、旧导出文件作为历史资料保留，停止运行读取和自动创建，不自动清空、重写或批量搬迁。仓库分发的旧示例配置与真实历史资料先区分；示例运行配置退出，原版本在 Git 可追溯。

历史查看不恢复退休规则／检索／导出作者；仍有权限的静态产物走原有受控文件读取，私有 AA、transcripts 和完整工具原件不变成任意公开下载。删除工作台缓存只影响活动状态中的退休字段，不改旧 AA 文件。纯历史查看与当前请求复用分责：后者仍核当前来源、实际读权／对象版本、参数和有效修订，不再要求C14或逐成员披露证明，旧规则快照不能对新请求生效。

`pyproject.toml` 和 `uv.lock` 删除 xhtml2pdf 专用依赖；冻结Markdown作者解析将复用mistune，独立测试观察也使用它；按目标保运行依赖，接线仍待实施；不再以报告导出退出推定它无用途。Flask、Jinja、KaTeX／字体、Plotly、Kaleido、SQLAlchemy、PyYAML 和分析库按真实保留消费者核定，不能因为旧导出或知识曾使用就整包移除。网页入口、CLI 和现有分析方法不改。

## 7 原始需求与目标差异追溯

原[180行为表](../../audit/2026-10-10-original-behavior-map.md)与[77能力表](../../audit/2026-10-10-capability-coverage.md)全部原行、原模式、方法／数值、原问、原见证与历史状态保持；以下只记录此次目标差异，不把退出记为修复通过，也不以减法重算完成率。

| 原要求或能力 | 具名退出部分 | 保留与替代见证 |
| --- | --- | --- |
| PROD-K01；search_knowledge、retrieve_knowledge_context、show_project_rules；原知识／记忆写工具 | 知识／项目规则运行服务及会话搜索索引；此前已退写链和长期记忆不恢复 | PROD-I02／I03 无文件咨询、静态方法、当前有效历史、准确 AA／回执读取 |
| export_conversation；PROD-O02 中会话／答复文件生成 | Markdown／HTML／PDF 新生成、标题审核和后置效果 | export_data 全格式／回滚；图文件、正文表格公式、准确正式证据；原题带导出后缀时保原题并具名记录退出的子要求 |
| VP-U07／CP-AC37 | 会话／单答文档导出介质完整退出，含Markdown／TXT简化替代 | 正文／历史／准确AA及图数据下载保留；待验证状态／条件／范围、排rejected候选／内部JSON、图静态替代／准确链接保留；原题保导出后缀并具名记录未支持子项 |
| VP-I02；原 export_data、export_output 的数据格式合同 | 不因名称含“导出”退出数据导出；重复 export_output 按先前裁决保持退役 | CSV／Excel／JSON 原值、真实工作副本与不可变副本、失败保旧字节；数据操作独有数值和权限不减 |
| VP-U01–U08；PROD-W01；CP-AC34 | 工作台六条／总数／展开、侧栏分类、抽屉和专属焦点次序 | 正文证据可理解、未验证／已核状态分明、不只靠颜色；网页主流程的桌面／键盘／回退／刷新与权限见证仍保留，不整项销掉原 U 行 |
| VP-B01／B03／B04／B06；HYP-06、REC-05 | 正文与工作台双投影及会话导出介质 | 原描述值、完整关键组、早期来源、命题与支持／反证、条件建议、限制／真实缺口进入正文／正式证据／历史；停止与确认不变 |
| VP-E01／E06／E07；EVD-01–08 | 仅会话搜索索引 | 完整原结果、尾部事实、SHA、压缩前持久化、重复／错源／缺原件边界；EvidenceStore 的检索断言不能冒计算证据合同 |
| CP-AC03／AC04／AC06／AC20／AC21／AC36；IC-L05／L06 | 仅已退出的导出介质、索引及 UI 投影 | 同源同版、唯一 AA、先保存后正式公开、局部修订、内部块不公开、历史 round-trip 与原字节不变 |
| CTX-01–08、DLG-01–10、PUB-CTX-01–05 | 跨会话关键词检索服务，非连续上下文 | 压缩、活动历史、准确指代、旧结果解释／累计／纯表达改写、确认及冷恢复；不要求用户提供内部 ID，不增加检索模型调用 |

项目规则文件不等于统计方法条件、宿主权限或历史意图分类器中的规则；这些核心职责不能借此次名称相同而退出或复活。原原始七问、M01–M06、C01–C12、SEM、H 场景与独立保留样本不重写；实施时只对本次确实退出的子要求注明范围变更，其他原分母和判据保持。

## 8 测试迁移与验证范围

### 8.1 按职责处理现有测试

| 测试或辅助族 | 实施处置 | 必须留下的独有判据 |
| --- | --- | --- |
| test_knowledge_*、test_retrieval_*、test_mvp_retrieval_budget_real_data、test_web_management* 的专属部分 | 随知识／规则／搜索产品退役；混合文件先拆出核心断言 | 原输入与数据保留；不能只通过修改 mock 让退休服务继续存在 |
| test_evidence_store、test_evidence_kinds、test_evidence_auto_index、test_mvp_memory_quality_real_data | 索引／候选专属断言退役；仍涉及原件、修订、隔离和压缩的独有断言先迁 | 例如索引测试中原具名修订卡／版本／原文在压缩后可核，迁到现有会话／确认／证据测试；不保搜索服务来测这些职责 |
| test_global_capabilities、test_project_intent_context、test_single_review_v8、test_migration、test_s5_functional_contract 及 scoped_workspace_* | 删除规则／检索专属设置和 monkeypatch，保其他能力、一次审核、项目／会话隔离 | 当前输入和工具参数可核、独立调用次数、拒越源；旧规则注入不能成为核心夹具前置 |
| test_export_conversation、test_export_projection_roundtrip | 导出转换／标题／文件生成专属断言退出；其余迁移 | 原回复碰撞只读、准确 AA 身份／正文／SHA、真实 HTTP SSE 结束、确认、旧图精确身份与可用图原件 |
| test_n2c_same_question_export | 保原问题与业务 oracle，只将明确会话导出子项标范围退出 | 日期／窗口／Top N／原总量、解释不裁计算、合法独立内容仍交付；不得悄悄删原问后缀获得通过 |
| test_multifile_workbench_view、test_slice6_workbench_minimal、test_trust_view、test_web_workbench_action_board | 纯工作台投影／布局专属断言退出，混合核心见证先迁 | 源变仅局部失效、假设状态、已审建议及原依据、跨会话隔离；不能整批删除 recommendations／hypotheses 测试 |
| test_web_workbench_parity、test_web_overhaul、test_recommendation_delivery、test_n2_current_evidence 等 | 取消退休接口和侧栏观察，迁到正文／正式证据／保留的当前产品读取 | 网页设置、上传／确认／SSE／刷新、首次有用结果、正式身份和真实数据文件下载 |
| test_publication_runtime_tabular_exports 及数据／图／方法族 | 核心保留，移除借 export_assistant_reply 观察结果的辅助步骤 | 原 CSV／Excel／JSON 数值／类型／字节／失败回滚、同一数据文件冷下载；全部在范围内方法和参数模式不减 |
| tests/support/rendered_text.py、slice3_publication.py、reference_materials.py、component_drafts.py 及直接导出读者 | 删除退休夹具；通用观察归现有辅助，退出对 report.py 的依赖 | 保独立数值／成员／范围判据；Markdown 独立解析只能证结构与字面，网页实际渲染由浏览器证明，不把测试解析器冒充产品渲染器 |

### 8.2 分层观察和反证

| 层次 | 必须覆盖 | 范围限制 |
| --- | --- | --- |
| 静态退出与收集 | 无活 import／工具注册／SDK schema／提示供料／索引创建／后台路径；退休路由消失，前端没有残留 fetch／按钮／样式依赖 | 普通知识咨询、knowledge 语义标签、通用参考及历史文件中的旧名字不是应一律清零的退休符号 |
| 离线方法与正常链 | 简单统计、咨询、混合请求、多源、方法全模式、证据／假设／建议；正常／同次有限纠正／审核不可用／部分保留／失败／取消／保存故障 | 先具名必要诊断，再完整受影响／相关及全库 full-offline，沿现有 run_regression.py；原未修失败、缺原件、未到达保留 |
| HTTP 和持久化 | 会话、analysis／run-state、SSE、准确 replies/evidence、压缩、会话分支、确认恢复、重启及图／数据下载 | 新结果与准确原 AA 一致；错 session／turn／SHA／版本／权限、缺原件仍拒，原件字节不改 |
| 实际浏览器 | 同会话上传→确认→正文先行结果→正式表图／证据→刷新／冷恢复→真实图／数据文件下载打开；1440px 和现有窄屏键盘 | 右侧工作台和配套页／按钮确实消失，主区无 inert／遮罩／焦点残留；HTTP 或字符串测试不能代视觉／picker／下载 |
| 响应与成本 | 同候选记录首次有用结果、正式完成时间、范围完整性、重复计算、实际调用／token 与可得费用 | 不凭删除文件或历史不同配置宣称提速，不新设未约定硬 SLO；不为补偿退休功能增加模型／审核层 |
| 真实 Provider | 唯一计划在候选就绪后规定的冻结原题及相邻例 | 本次文档不启动调用，不沿用历史授权、套餐余额或别批候选证据，固定作者只证编排 |

混合请求包含分析与已退出的规则管理／搜索／会话导出时，合法分析仍完整交付；明确未支持的子要求，不伪造文件、搜索结果或整题完成。旧文件能读取不代表新生成能力仍存在。

## 9 文档同步与唯一计划衔接

外围设计／三PRD／核心、用户链、上下文设计／180、77导航／README／验收规程随04aac2a9增量合入；本轮更新唯一计划和长期规则中的导出适用边界。原始追溯表原文保档、当前适用列具名更新，VP-U07／CP-AC37的会话导出介质具名退出；VP-I02数据导出保留。实现／验证状态只维护在唯一计划§7，不能据文档合并声称代码已删除或验收通过。

唯一计划原§7.2.11写生产文件／全部消费者／网页／规则和导出链退出；16写分页／SDK职责；17写core全部78函数及其他逐文件删除、独有断言迁移和验收；19—21沿用成本／离线／HTTP／浏览器验证。测试整改不得只追加分支、复制完整流程或另开测试计划；独有断言迁到真实现有属主后，重复源函数／专用文件同包立即删除。

当前停点为文档更新；恢复实施按唯一计划§7.3，不自动测试或调用Provider。实施后同步user_guide／实际运行材料及依赖，保用户数据／历史原件；原实现检查点4b17993e仍待验，不用新文档提交冒代码候选。
