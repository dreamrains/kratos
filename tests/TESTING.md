# Data Agent 测试指南

更新：2026-12-01。测试入口继续使用现有 runner；[唯一计划](../docs/superpowers/plans/2026-11-04-requirements-convergence-plan.md)维护候选、范围、属主、当前授权和出口，[操作规程](../docs/testing/acceptance-control-routes.md)维护运行／封存，[核心设计 §7](../docs/superpowers/specs/2026-11-18-n2c-core-delivery-improvement-design.md#7-验证迁移)维护本次测试取舍。历史计划和下面的退役收据仅作追溯，不恢复其执行窗口。

默认确定性离线测试禁用Provider；未替换调用立即失败。真实Provider已获长期授权，可在就绪、冻结、各批预算／止损及宿主审批满足后自行发起，无需重复确认；仅通过现有具名真实入口执行，不解除离线禁用。每次局部验证必须附相应候选整库对比。历史诊断不证明新合同通过，也不自动沿用旧预算。此次文档核对不发起软件测试或真实调用。

## 测试迁移与证据

按[唯一计划](../docs/superpowers/plans/2026-11-04-requirements-convergence-plan.md)§5／§7.6迁原96任务及全部配套消费者。所选职责链本地正反与冷读就绪（每次局部附整库对比）→冻结后依长期授权更早七轮真实协议诊断→全部原需求／附录闭合及完整离线／HTTP／同会话浏览器→同候选两次完整自然矩阵。七轮不代算法或正式验收、不等整库全绿；最终两批预算各自冻结，不套七轮额度。

独立C14业务许可、数量硬拒绝、旧终稿目的／展示槽、业务义务账本、逐成员披露证明、生产二次重算、B与默认作者修复、业务事务回滚均按批准范围退出。只退旧机制期待，保原业务输入／数值／方法／全部模式／独立oracle；自然语言披露和自由数字的确定性保证缩减必须具名，不伪称等价迁移。现有缺失模块不再列重复删除任务，已存在的工具参数不再列新增功能。

批准退出不是修复通过。原180（84／56／40）与77逐名保原文追溯。工作台、知识／规则／会话检索、通用待办、会话／单答文档导出专属见证退出；真实分析、计算证据、竞争假设与双向证据、条件行动、静态方法、准确旧AA和图／数据下载仍需独有验证。自动恢复缩减不等于可删除必要方法和准确历史。

正例到达并完成合法功能，负例到达实际目标边界；早期缺前置不能代签。固定作者只证合同编排，运行completed／审核accept不证原问完整。M05的标准passed仍有无据分布判断；M06评估脚本纠正不代表净收益计算完成。参见[最终原件分析](../docs/audit/2026-11-28-final-diagnostic-and-frozen-contract-review.md)。

节点及setup／call／teardown分开，失败／依赖阻断／未到达／未执行保留。重复观察仅在独有输入／模式／oracle及故障敏感性等价时合并，不按数量删；全部原测试接收方见唯一计划附录A。一次审核、草稿流、产品／正文／证据位置、方法详情、压缩后原问、来源换版、确认恢复和分支迟到各核真实消费者，不另建测试编排或调用账本。

### 录制真实回包可作离线输入

允许把已封存的真实模型请求／响应／流块作为现有固定transport的回归输入，复现曾出现的合法或非法返回；这是输入，不是正确性预期。保原字节／SHA、来源候选／配置／场景／会话／用途及故障，oracle仍从原问／原CSV／独立方法／预冻结规则得出，不能从该回包的数值或裁决倒写预期，也不能实施后择优换评分。

默认离线禁Provider；只用现有SDK／Loop／工具和固定transport，不新增另一套回放执行器或把历史Python当程序执行。退休作者／C14／旧格式只作原件或负例，不因录制而恢复兼容入口。脱敏、路径／身份替换或节选须另记派生夹具身份与SHA、转换依据，不能冒原实时对话字节。离线回放不计新真实模型／自然质量通过；真实调用沿长期授权、具名冻结及原就绪／预算／止损执行，无需重复确认。

## 当前迁移检查范围

[补充审查](../docs/audit/2026-11-28-test-system-and-prd-classification-review.md)核实了辅助执行、五处测试包装、正文解析和配套脚本的具体问题；[唯一计划附录B](../docs/superpowers/plans/2026-11-04-requirements-convergence-plan.md#附录-b-测试系统及配套消费者的具体迁移)是施工依据，不在本指南复制调用表或新增阶段。

- 辅助只供独立输入／实际入口选择／回执观察，准入、输入事务、一次效果与错误结算归生产。C14补票作者、旧终稿／证明／修复作者及历史代码执行路径同包退出。
- rendered_text同一正文／跨度显式解析一次，七个查询及全部调用者切换；不留字符串自动重解析，不设全局缓存。真实浏览器／下载另核。
- 五处test调用test按各自独有条件合并。C06已有三条独立链、F1已有数值／血缘矩阵，不再把它们算新增拆分工作；全部原参数／成本／版本／方法oracle保。
- SDK测量使用场景显式固定transport，只记录转发；不由测量hook改AgentLoop.__setattr__替换作者。故意坏审核回包走原始字节，不先经合法裁决构造器过滤。
- QUICK_TESTS／SLOW_TESTS、指标脚本selectors、EVIDENCE_ENVIRONMENT_NAMES、工具面manifest、HTTP／浏览器固定模型／评估和配置输入／实际请求／旧答读取一起迁。字段存在、collection成功不代消费者正确。

collection／events／原错栈／JUnit／result记录不同观察，继续用既有runner；不因形式多删必要证据，不保另一套长期失效库或以夜间降级代退休。当前只改文档，不收集／跑测试，不授Provider调用。

## 日常定向验证

以下是现有入口示例；何时运行和冻结范围按唯一计划，不因本次文档更新自动执行：

```powershell
.\.venv\Scripts\python.exe scripts\testing\run_regression.py quick
```

quick 的实际 selector／节点以该候选配置和真实 collection 为准，不在指南固定历史节点数。定向验证补受影响数值／入口／持久消费者；原 whole-suite、HTTP、浏览器、真实模型和部署证据分列。成本只报告同输入实测，不凭局部耗时外推整库／自然模型提速，90 秒仅观察。

## 全量离线回归

```powershell
.\.venv\Scripts\python.exe scripts\testing\run_regression.py full-offline
```

这是完整离线入口，收集整个 `tests/`；按用户要求每次局部验证都附相应候选完整整库对比，不能以受影响批冒充full-offline；未完成的整库保留未闭合。运行器默认在较短的 `tmp/r/<日期>-<随机身份>/` 建立新目录；显式 `--run-dir tmp/<新目录>` 不会被暗中改写，已存在目录拒绝复用。首次导入pytest/项目前隔离workspace、sessions及当前 runner 声明的全部证据变量。

每批目录保留：`collection.json`记录完整原生nodeid与收集差异；`events.jsonl`逐项追加并flush节点开始、setup/call/teardown及完成事件；`failures/*.txt`立即保存失败栈；`junit.xml`保留pytest原报告；`result.json`在pytest.main实际返回后生成唯一pytest终局。它不能观测自身OS进程退出，必须另外核外层实际退出码和封存。节点与阶段分别统计，call失败且teardown错误仍是一个节点。中断保留未完成和未执行节点；原生崩溃/硬退出可能没有result，不能推断通过。完整批先按操作规程做实际执行通道空asyncio预检；本轮已证受限通道可能在pytest返回后卡住socketpair，不能把这个现象当测试仍在计算或把它外推为全部历史慢测的原因。

`failures/*.txt`不收集locals/输出正文，并对常见密钥赋值及Bearer做脱敏；原pytest stdout/JUnit属于未经这一过滤器处理的原件，不能宣称整批归档已脱敏。测试及诊断不得打印真实密钥或敏感请求。

仅冻结收集集而不执行：

```powershell
.\.venv\Scripts\python.exe scripts\testing\run_regression.py full-offline --collect-only --run-dir tmp/collection-new
```

后续完整执行可追加 `--expected-collection tmp/collection-new/collection.json`，按原生节点集合与唯一计数核同；丢失、重复、隐藏筛选或收集错误拒签。collect-only的结果明确为collected，不表示测试通过。full-offline只接受继承的展示选项，拒绝 `-k/-m/--lf/-x` 等筛选/提前停止及未识别选项；定向验证使用quick。

数据量较大或耗时较长的用例也可以单独运行：

```powershell
.\.venv\Scripts\python.exe scripts\testing\run_regression.py slow-offline
```

定向路径用于quick/slow-offline，且只能位于 `tests/` 下；完整full-offline不得以显式路径或隐藏筛选裁剪。定向验证不能代替最终全量回归。测试反馈预算与产品/Provider超时分别处理，90秒仍只观察，不自动强杀。

## 静态与编译检查

```powershell
.\.venv\Scripts\python.exe -m compileall -q src scripts tests
node --check src\data_agent\web\static\js\app.js
git --no-optional-locks diff --check
```

## 当前验收入口与历史退役范围

本树唯一进度计划是 [唯一实施计划](../docs/superpowers/plans/2026-11-04-requirements-convergence-plan.md)。旧浏览器框架的退役记录保留在 [历史退役说明](../docs/testing/retired-browser-provider-matrix.md)，不表示当前全部演练/Provider脚本被删除或禁止准备。

| 入口 | 当前职责与边界 |
| --- | --- |
| run_regression.py | Provider禁止的quick/full-offline/slow-offline；完整离线不能代替app/视觉/自然验收 |
| run_p7_browser_rehearsal.py | 唯一隔离Provider禁用正常app入口；新目录、空闲端口、先health，按AGENTS选控制路线 |
| run_p08_real_matrix.py、run_p08_http_matrix.py | 独立真实Provider launcher/HTTP driver及同一账本；只能用于重新精确冻结并明确授权的批次，不能驱动禁用演练 |
| p08_scenario_audit.py、p08_real_matrix_contract.json | 原离线审计与场景模板；模板不是授权freeze；实际工具回执、准确产品和独立业务oracle不可由模型摘要替代 |
| offline_tool_surface_smoke.py、dependency_preflight.py | 原隔离工具边界与依赖核对；相应测试保留 |
| run_golden_answer_quality.py、run_multifile_quality_scenarios.py | 原质量与多源输入准备能力；真实模型生成限既有授权用途与具名冻结／预算，不新增调用层 |

完整Provider禁用app批次必须预先冻结精确输入/顺序/选项/oracle，记录service exec/PID/port、上传票据SHA、SSE每轮唯一终态、durable状态/图数据下载和runtime transport=0。HTTP-only picker/可见图表/浏览器刷新/console均unassessed；视觉使用官方IAB能力另签收。不新建浏览器框架或调用账本。

publication_synthesis.py/publication_audit.py旧源码已经精确退役；同名测试文件已迁入新行为，仍有实际回归职责。不能按“旧名字”整删测试，也不能删除原失败目录或字节备份。2026-10-02准备清理仅移除两处无调用helper，共16行，其他AST/原函数名保持，证据见唯一计划和 `tmp/p4-preparation-20261002-r2/test-helper-retirement.json`。


## 2026-11-03 具名冗余测试退役（历史记录）

以下记录保留当时的范围和原件身份。当前批准退出的工作台、会话／单答文档导出及其专属测试，以唯一计划§7.2.11／16／17为准；保留图及CSV／Excel／JSON数据文件，历史通过不转为当前通过。

本次删除 42 个冗余节点，不删除独有行为：U02 workbench 原生三请求、两次趋势和逐次审核链集中保留原三测试全部 9 条断言，删除两个仅重复构造的 U03 wrapper；导出存储故障矩阵保留 export_data 的 36 个原参数分支及完整字节/回滚断言，删除 export_output 逐项相同的 36 个内核重复分支，两个别名的实际 App 成功 12 节点、失败 6 节点及 schema/权限/参数边界仍保留；删除 4 个实现字符串 wrapper，由现有 AC33 真实图表和实际 app.js/marked 消费者保留所有权、全角引用、歧义、未知 hash、前后正文和 iframe 数量，补充真实可见拒绝提示及全角引用不重复列入 supplemental 的断言。

精确删除 ID、逐断言映射和本轮代码 diff 见 限定退役实施收据（历史原路径 `artifacts/g3-completion-20261030-r1/review/performance-root-cause-20261102/retirement-implementation-20261103/receipt.json` 本次未找到）。该变更不改生产、full-offline 收集规则、方法、权限、预算、原失败或历史归档。当前批结果与已冻结旧集合保持原身份；新合法全集由后续真实收集确认，不拼旧批 PASS。测试仅由当前批所有者统一冻结和启动；本收据的静态校验不算运行通过。

早期七轮的逐字原问／独立判据／依赖／预算方案只归统一验收§6.3，附录B前置见唯一计划§5.4；p91原169个失败逐项处置见唯一计划附录C，WIP／缺件／首偏离待核均未记通过。
