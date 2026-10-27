# diag10 后两项发布责任替换：有限实施与本地出口

本轮按用户集中批准实施两项边界；不把两个已证实的接口断点称为全项目唯一根因，不抹去 diag10 触发自动第三轮止损的历史。唯一当前计划仍为 [总计划§10](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md#10-s5连续两次完整自然验收)。本记录不是 Provider 调用授权。

## 1. 身份与批准范围

唯一根 D:/Project/Daily/data-agent，main@883297dad3fb1197b403c558516f6d4a74162ecb。实施前逐字核同 diag10 post-documentation identity：756 文件、139 dirty；索引原始字节和 SHA 2b8691221d067a471defc320b1a85a982c603c870aa798695e7322392fd3b10d、.env SHA 497e58d367806da3838396a3c1af3bf8d77685b91a3a8a6793e742ee00c39a42 保留。基线、全候选 ZIP、31 个重定向证据变量、原索引及后续材料在 artifacts/s5-open-publication-contract01/。无暂存、提交、推送、工作树修改或新的真实 Provider/远端 MCP 调用。

批准一：原一次语义审核有实际 typed SDK 返回合同，宿主绑定原请求身份，公开并保留原 500 字符上限及局部 code/path。批准二：表达只沿本轮明确 typed reuse 的原目标继承当前同来源/版本/方法/参数/范围的已核解释上下文；目的/引用集合与发布准入同源。保持事实权威、原一次审核、版本/权限/归属校验及 partial，辅助证据不扩大必答分母。

## 2. 原反例与责任替换

| 原可核失败 | 原责任所有者的替换 | 删除或继续拒绝 |
| --- | --- | --- |
| 原审核 reason 732/626/541 字符超过未公开的 500 上限；463 字符行合法 | audit.py 生成 submit_review SDK schema 与局部校验，reason 同一常量；AuditSubmission 由宿主绑定整个原请求，runtime 仅一次 chat 返回该类型 | 删除审核自由文本 JSON 执行、模型 SHA 回填；不截断理由、不修 JSON、不追加审核或重试 |
| 原错误 knowledge 目标归属及跨表达目标日期引用被拒绝 | service.py 的 supported_open_goals 同时生成实际模型 open_content 视图与原准入结果；原目标引用仍按同一规则核定 | 错误 knowledge 仍拒绝；独立 conditional_action 优先保持，不按散文改目的或归属 |
| 表达仅两必答事实，原结果有 24 个核验上下文 | 原需求事务从实际接受的 reuse 记录 context_sources；bind_requirements 从当前原件核验重建，逐项核原目标、来源与业务范围，并限于原必答产品同次执行的证明身份 | 明确 reuse 时移除“最近答案”填范围；不复制旧散文、其他执行、整个快照或其他目标，不增加必答事实 |
| 局部 invalid_text 被通用未核掩盖 | 审核错误进入原 AcceptedAnswer issues，保留 code/path/phase/片段及原 decision；独立合法行仍可发表 | 原公开缺口继续避免泄漏内部异常，不建第二错误账本 |

_audit_document 只供历史原件读取/测试，不再有运行调用者。新的返回通道不登记为应用工具、不产生执行回执、不经过另一工具内核。RequestFrame、原需求/计划事务、原 ToolResult/回执和 AcceptedAnswer 提交链保持；没有新增 planner、judge、审核层或持久账本。

原件固定在 tests/fixtures/s5-refactor-diag10/，附 SHA 清单。原两份完整响应文字经实际 LLMClient/SDK 适配逐字回放，被新通道以 typed_audit_required 拒绝（original-wire-replay/result.json），没有把旧模型 accept 重签为自然语义通过。另将原 decisions 不改一字送至新逐行准入，三条超长理由仍 invalid_text 且定位 decisions/index/reason，独立 463 字符行保留；历史快照的错误目的/日期引用仍拒绝。历史绝对权限根不转换为新授权；正常链另外使用当前真实原生产品证明。

## 3. RED、迁移与相关 quick

所有执行使用既有 run_regression.py quick，Provider 网络禁用、MCP 禁用，各运行全部 31 个证据变量隔离，运行前后完整候选核同。

| 批次 | 结果 | 解释 |
| --- | --- | --- |
| red01 | 7 失败 / 3 通过 | 新 typed 审核接口缺失，原目的/范围拒绝控制成立 |
| red02 | 1 失败 / 4 通过 | 当前原生产品的明确表达复用上下文尚未接通 |
| quick01 | 43 通过 / 0 失败 | 原反例、实际 SDK、M05 两轮与当前上下文控制 |
| quick02 | 85 通过 / 5 失败 | 原审核测试仍使用旧 wire；三个旧自由文本/v2 执行恢复断言与已批准删除路径冲突 |
| quick03 | 303 通过 / 1 失败 | 迁移后仍一条用旧模型摘要检查 stale；须由 PreparedDraft/RequestFrame 宿主身份检查承接 |
| red03 | 1 失败 | 明确 reuse 仍同时保存最近答案绑定；删除该重复来源责任 |
| quick04 | 304 通过 / 0 失败 | 19 个相关入口完整执行；最终运行代码候选 |

迁移保留事实数值、原用户条件、范围/版本、独立拒绝、一次审核、归档、partial 和旧快照拒绝断言。旧散文不再先失败后自动生成可发表草案；失败原文归档且宿主事实保留，未授予 AcceptedAnswer。旧模型 digest 测试改核宿主 PreparedDraft 身份；语义 oracle 没变。五个既有测试文件的具名函数 34/12/4/5/6 全保留，无测试函数删除，见 test-migration-census.json。新文件不是自然审核签收器，固定语义决定只验证接线，未用数量声明需求完成率。其他未迁移旧协议测试及历史全库失败仍属正式出口义务，未借本轮签收。

## 4. 同会话实际浏览器

browser22：端口 56856，PID 26584，会话 m05_browser22；原 M05 前两提示、原 M01-sales.csv SHA 1e6629876a79225fceac0b2dc0f1d16071e532ca989b842c0489afc082f8e59d。既有 Provider 禁用正常 App/HTTP/SSE，外部 SDK 为固定回放，真实 describe_dataset 只执行一次；四次主响应、每轮一次审核，无真实 Provider 调用。

实际浏览器看见提前 2/2 产品、记录数 12、amount sum 120、单位未知和“答复尚未完成”标签；终稿两轮都含非空解释、限制、建议，需求均 answered。同源版不重算，刷新工作台 2/2，页面重载后同会话两条正文保持。第二条确切 reply 的 HTTP MD 与 UI MD 共两原文件逐字匹配同一 AcceptedAnswer 正文，原来源元数据独立保留；浏览器警告/错误为空。服务及临时标签已关闭，端口无监听。服务运行前后候选字节核同。

早期保存的 AX 为“无变化”增量响应，原文件保留；首个完整 AX 工具观察及实际截图均含早期产品。归档脚本首次因此失败，后改从注明工具观察来源的 early-observation.json 与原截图 SHA 核证，未改变产品 oracle；原脚本与失败 receipt 保留。另一次归档辅助脚本的 utf8-sig 编码名笔误及纠正也保留。它们不是运行产品通过的替代证据。全部 HTTP/SSE/SDK 请求、会话、回执、答案、导出、截图与源身份归档，见 browser22/observation.json 及封存清单。

## 5. 当前结论与有限下一步

两项原责任替换已在上述本地范围贯通，反例仍按原边界拒绝。假设“替换这些已证实的接口矛盾后，M05 自然两轮可正常交付”尚待一次独立真实诊断检验；不能凭 typed/本地固定轨迹认定其成立，更不能宣布全项目根因已解决。

有限出口已到，停止运行代码变更，准备 diag11：全新 tmp/s5-refactor-diag11、原 M05 前两提示一次、20 次共享物理调用上限、冻结 HTTP＋实际浏览器路线、原模型/端点/数据/oracle 与停止规则，先零调用冻结再另获精确授权。性能仅观测；无当前真实调用授权，不继承 diag10 的 13 次余量/旧会话或任何旧授权。

当前未运行完整 full-offline/完整 S4；原 439 项 261 过/178 失败、833 项 808 过/25 失败、原 auditor 双导出/计划状态残留检查、F5 及其他具名历史缺口保持。原 R1—R5 全家族义务、R6 条件迁移和正式 S5 门不变，正式完整自然通过仍 0。一次独立诊断若继续不收敛，按原止损规则提出已拒绝假设和具体替代，不以新名字重置轮数或继续提示/适配补丁。
