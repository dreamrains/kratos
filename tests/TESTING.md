# Data Agent 测试指南

更新：2026-11-22。测试入口继续使用现有 runner；[唯一计划](../docs/superpowers/plans/2026-11-04-requirements-convergence-plan.md)维护候选、范围、属主、当前授权和出口，[操作规程](../docs/testing/acceptance-control-routes.md)维护运行／封存，[核心设计 §7](../docs/superpowers/specs/2026-11-18-n2c-core-delivery-improvement-design.md#7-测试保留合并和删除清单)维护本次测试取舍。历史计划和下面的退役收据仅作追溯，不恢复其执行窗口。

默认确定性离线测试禁用 Provider；未显式替换的调用立即失败。当前按唯一计划持续实施完整P1–P5，行为测试和collection保持停止。先闭合全部实施、消费者及独有验证程序，§5.2成立后冻结完整候选，再沿现有入口集中验证；历史批和局部静态核对不授资格。

## 测试迁移与证据

普通计算取消完整 AnalysisPlan／DAG／TaskManager 强制依赖，C14 改为原一次业务范围授权和宿主逐动作守卫。替换旧结构断言及 fixture，保原业务输入／独立 oracle、数值／容差／模式／方法、来源／版本／权限和效果。混合文件逐断言拆迁，不能整文件按名字删；外围专属测试按核心设计 §6／原 77 已批准变更表退出；其中共享核心安全／证据／持久断言先迁再删，不为保绿恢复旧产品。

核心保留自动完整留证与恢复、完整竞争命题和双向证据、两类建议、真实正常用户链和准确 AA 的持久／冷读／导出。原 180／77 的原文和历史结果不覆盖；当前通过必须有当前候选证据。旧分类器／退休作者的专属内部断言退出不代表其否定、混合目标、历史承接等业务反例可以删。

正例实际到达并完成合法功能，负例实际到达预定边界；缺新前置提前出错不算拒绝目标通过。固定作者仅证明实际编排，不证明自然语义。故障敏感性核实际原件／SHA／精确引用，缺原件不能空过，不能以任意早期异常代签。独立作者不读取主客户端私有状态生成预期，持久 reader 核冷对象自己的上下文。

测试数量、静态 selector 或收集成功不构成通过。节点及 setup／call／teardown 分开，失败／依赖阻断／未到达／未执行具名保留。重复观察仅在独有输入／模式／oracle 和故障可检出性等价后合并；H01–H12 等独有尾链不由低层测试自动覆盖。不按测试数量或固定删减比例优化。

通用待办与 TaskManager 已批准完整退出，普通 CRUD／实例／版本、tasks API／侧栏／CLI 专属测试随功能删除；计算结果、来源／权限／原件／停止／一次效果等仍属核心的独有断言迁到实际动作／RunStates／AA，不保旧任务夹具求绿。旧夹具污染与作者失配仍需按原件诊断，不以换执行顺序隐藏。

删除外围生产者时同步清 Registry／SDK、动态连接／schema、UI／CLI、持久运行读写、配置／依赖和测试预检；证据索引、只读知识、静态方法、空间隔离和受控导出保留，不能按管理目录整包删除。原 9827 失败保历史；“批准退出”不是“修复通过”，不再要求修已删除产品到全绿。

## 日常定向验证

以下命令供唯一计划§5.2成立并冻结完整候选后使用；实施期间只核必要语法、声明形状和消费者，不运行定向行为批：

```powershell
.\.venv\Scripts\python.exe scripts\testing\run_regression.py quick
```

quick 的实际 selector／节点以该候选配置和真实 collection 为准，不在指南固定历史节点数。定向验证补受影响数值／入口／持久消费者；原 whole-suite、HTTP、浏览器、真实模型和部署证据分列。成本只报告同输入实测，不凭局部耗时外推整库／自然模型提速，90 秒仅观察。

## 全量离线回归

```powershell
.\.venv\Scripts\python.exe scripts\testing\run_regression.py full-offline
```

这是完整离线入口，收集整个 `tests/`；何时需要整库由唯一计划和当前阶段确定，不能以受影响批冒充 full-offline。运行器默认在较短的 `tmp/r/<日期>-<随机身份>/` 建立新目录；显式 `--run-dir tmp/<新目录>` 不会被暗中改写，已存在目录拒绝复用。首次导入pytest/项目前隔离workspace、sessions及当前 runner 声明的全部证据变量。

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
| p08_scenario_audit.py、p08_real_matrix_contract.json | 原离线审计与场景模板；模板不是授权freeze，原散文/统计摘要不能替代v2回执claim或自然oracle |
| offline_tool_surface_smoke.py、dependency_preflight.py | 原隔离工具边界与依赖核对；相应测试保留 |
| run_golden_answer_quality.py、run_multifile_quality_scenarios.py | 原质量与多源输入准备能力；真实模型生成另授权 |

完整Provider禁用app批次必须预先冻结精确输入/顺序/选项/oracle，记录service exec/PID/port、上传票据SHA、SSE每轮唯一终态、durable状态/图数据下载和runtime transport=0。HTTP-only picker/可见图表/浏览器刷新/console均unassessed；视觉使用官方IAB能力另签收。不新建浏览器框架或调用账本。

publication_synthesis.py/publication_audit.py旧源码已经精确退役；同名测试文件已迁入新行为，仍有实际回归职责。不能按“旧名字”整删测试，也不能删除原失败目录或字节备份。2026-10-02准备清理仅移除两处无调用helper，共16行，其他AST/原函数名保持，证据见唯一计划和 `tmp/p4-preparation-20261002-r2/test-helper-retirement.json`。


## 2026-11-03 具名冗余测试退役（历史记录）

以下记录保留当时的范围和原件身份。当前批准退出的工作台、会话／单答文档导出及其专属测试，以唯一计划§7.2.11／16／17为准；保留图及CSV／Excel／JSON数据文件，历史通过不转为当前通过。

本次删除 42 个冗余节点，不删除独有行为：U02 workbench 原生三请求、两次趋势和逐次审核链集中保留原三测试全部 9 条断言，删除两个仅重复构造的 U03 wrapper；导出存储故障矩阵保留 export_data 的 36 个原参数分支及完整字节/回滚断言，删除 export_output 逐项相同的 36 个内核重复分支，两个别名的实际 App 成功 12 节点、失败 6 节点及 schema/权限/参数边界仍保留；删除 4 个实现字符串 wrapper，由现有 AC33 真实图表和实际 app.js/marked 消费者保留所有权、全角引用、歧义、未知 hash、前后正文和 iframe 数量，补充真实可见拒绝提示及全角引用不重复列入 supplemental 的断言。

精确删除 ID、逐断言映射和本轮代码 diff 见 [限定退役实施收据](../artifacts/g3-completion-20261030-r1/review/performance-root-cause-20261102/retirement-implementation-20261103/receipt.json)。该变更不改生产、full-offline 收集规则、方法、权限、预算、原失败或历史归档。当前批结果与已冻结旧集合保持原身份；新合法全集由后续真实收集确认，不拼旧批 PASS。测试仅由当前批所有者统一冻结和启动；本收据的静态校验不算运行通过。
