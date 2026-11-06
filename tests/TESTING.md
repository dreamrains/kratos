# Data Agent 测试指南

默认测试体系只验证确定性的离线行为。任何未显式替换的 Provider 请求都会立即失败，避免网络等待、隐式重试和误耗调用额度。

## 当前恢复实施（2026-10-26）

[目标与原件恢复入口](../docs/audit/2026-10-26-recovery-context.md)固定VP/IC/CP全部180行为、PRD及有效历史分析；[唯一计划](../docs/superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md)维护唯一状态和顺序。P1有效反馈、P2共同合同、P3生产正确性推进，完整G3/G4/H/S5仍保留。2026-10-27最新C24：性能随过程优化，不阻断验收/阶段；原分母/失败准确/进程闭合和安全预算仍必需。C23已批准共同保护/预算原件及六本地链通过后提前有界自然开发反馈，按唯一计划§8精确冻结，不签正式阶段或绕原常设授权上限。

每个正例应证明到达原目标功能，每个负例应证明到达预定拒绝边界；缺新前置导致提前拒绝不能代签原功能。固定模型仅核确定性合同和编排，不证明自然语义。原参数、数值、权限、方法、历史与180独有断言保留；旧105组退役不重开。局部绿包、静态SHA和历史批次均不签当前全局完成。

TaskManager正向夹具沿[现有engine](test_trusted_publication_semantics.py)隔离原实例的存储目录与可回滚编号。不要替换模块单例后让已导入的TaskTools继续持有旧对象；单例身份、消费者和实际任务目录必须一致。专门检验所有者失配的负例仍保留其真实拒绝目标，不能靠更换测试顺序隐藏污染，或以任意更早的error代签原守卫。

2026-10-28 C26已批准本轮限定有效性修正、明确去重及低风险纯构造优化；C25全量与功能暂停继续。原14节点的删除必须逐项对应具名保留见证，原180/77合同和全部独有参数/数值/权限保障保持。详情持久化正例须沿本次真实工具返回引用核实际原写入、存在、内容和原字节，不能在文件不存在时空过；若直接工具没有receipt，不伪造回执SHA。耗时参考只观察，产品deadline、预算及进程闭合仍必需。本包先统一冻结、核完整结构收集差异，再运行完整相关文件/反例；不重启原full78或用局部结果签完整阶段。生产合流/减少读取与有条件删除，待具体设计讨论确认后实施。

本次C26续办只运行具名相关节点。故障敏感性挑战通过外部测试插件在真实load完成及真实persist观察之后，分别移除本次原件、截断内容或改错返回引用；原测试必须在原件存在、SHA或精确引用断言上真实FAIL，不能改为xfail或把任意早期异常算成功。正例须独立正常通过。P05混合无关有效/缺失/坏SHA/路径别名原件时比较完整产品五元组，相关图表仍经真实解析器、实际字节和精确清单路径核验；原有native_unsupported图表诊断不应被测试误判为禁止正常图表。成本对照只报告同输入局部路径，不外推完整测试或自然任务耗时。

## 日常快速验证

2026-10-28完整责任包实施沿唯一计划§5/§6：先用便宜资格矩阵证明正常构造、规范原问、实际授权和独立预期，再冻结同一候选运行受影响的完整责任族及相邻正常链。测试资格和产品结果分别记录；原始FAIL、未到达目标、作者失配和未执行项不互相替代。测试不能以任意提前异常代签目标守卫，也不能让缺失原件空过。180需求、77能力的有限模式与独有断言保留，静态节点存在和历史绿测不自动升级为当前覆盖。

作者迁移核真实公开输入；主/辅助客户端按实际独立生命周期提供，独立冻结预期不读取主客户端私有状态。观察者核实际返回引用、原字节SHA、参数/源版及cold对象自己的上下文。替代旧执行链时逐原断言映射到真实新生产者/消费者/持久reader/错误合同，旧记录保持可读且不能重新激活；不以删失败节点或恢复旧副作用求绿。成本只对实际冻结范围报告，局部结果不签全量或自然语义。

在仓库根目录使用 PowerShell：

```powershell
.\.venv\Scripts\python.exe scripts\testing\run_regression.py quick
```

默认 quick 使用具名 20 个 selector 的共享所有者代表集（当前静态预期 76 节点），覆盖执行控制、发布与审核、来源权限、确认、恢复、预算、持久读取及必要 Web/SSE 消费者；它不代表所有数值方法、77 项能力或真实模型语义已经验收。窄改用显式路径补受影响的数值、适配入口和消费者，无需每个小包重跑 full。既有完整 G3 和稳定候选最终准入仍保留；独立且已授权的 S5 反馈不因其尚未完成而暂停。此前 79.979 秒只是旧 JUnit 对这些节点的耗时求和，并非新批实测、速度承诺或性能硬门。

## 全量离线回归

```powershell
.\.venv\Scripts\python.exe scripts\testing\run_regression.py full-offline
```

这是提交和推送前的权威默认入口，收集整个 `tests/`。运行器默认在较短的 `tmp/r/<日期>-<随机身份>/` 建立新目录；显式 `--run-dir tmp/<新目录>` 不会被暗中改写，已存在目录拒绝复用。首次导入pytest/项目前隔离workspace、sessions及全部31个证据变量。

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

本树唯一进度计划是 [可信发布重建总计划](../docs/superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md)。旧浏览器框架的退役记录保留在 [历史退役说明](../docs/testing/retired-browser-provider-matrix.md)，不表示当前全部演练/Provider脚本被删除或禁止准备。

| 入口 | 当前职责与边界 |
| --- | --- |
| run_regression.py | Provider禁止的quick/full-offline/slow-offline；完整离线不能代替app/视觉/自然验收 |
| run_p7_browser_rehearsal.py | 唯一隔离Provider禁用正常app入口；新目录、空闲端口、先health，按AGENTS选控制路线 |
| run_p08_real_matrix.py、run_p08_http_matrix.py | 独立真实Provider launcher/HTTP driver及同一账本；只能用于重新精确冻结并明确授权的批次，不能驱动禁用演练 |
| p08_scenario_audit.py、p08_real_matrix_contract.json | 原离线审计与场景模板；模板不是授权freeze，原散文/统计摘要不能替代v2回执claim或自然oracle |
| offline_tool_surface_smoke.py、dependency_preflight.py | 原隔离工具边界与依赖核对；相应测试保留 |
| run_golden_answer_quality.py、run_multifile_quality_scenarios.py | 原质量与多源输入准备能力；真实模型生成另授权 |

完整Provider禁用app批次必须预先冻结精确输入/顺序/选项/oracle，记录service exec/PID/port、上传票据SHA、SSE每轮唯一终态、durable状态/导出和runtime transport=0。HTTP-only picker/可见图表/浏览器刷新/console均unassessed；视觉使用官方IAB能力另签收。不新建浏览器框架或调用账本。

publication_synthesis.py/publication_audit.py旧源码已经精确退役；同名测试文件已迁入新行为，仍有实际回归职责。不能按“旧名字”整删测试，也不能删除原失败目录或字节备份。2026-10-02准备清理仅移除两处无调用helper，共16行，其他AST/原函数名保持，证据见唯一计划和 `tmp/p4-preparation-20261002-r2/test-helper-retirement.json`。


## 2026-11-03 具名冗余测试退役

本次删除 42 个冗余节点，不删除独有行为：U02 workbench 原生三请求、两次趋势和逐次审核链集中保留原三测试全部 9 条断言，删除两个仅重复构造的 U03 wrapper；导出存储故障矩阵保留 export_data 的 36 个原参数分支及完整字节/回滚断言，删除 export_output 逐项相同的 36 个内核重复分支，两个别名的实际 App 成功 12 节点、失败 6 节点及 schema/权限/参数边界仍保留；删除 4 个实现字符串 wrapper，由现有 AC33 真实图表和实际 app.js/marked 消费者保留所有权、全角引用、歧义、未知 hash、前后正文和 iframe 数量，补充真实可见拒绝提示及全角引用不重复列入 supplemental 的断言。

精确删除 ID、逐断言映射和本轮代码 diff 见 [限定退役实施收据](../artifacts/g3-completion-20261030-r1/review/performance-root-cause-20261102/retirement-implementation-20261103/receipt.json)。该变更不改生产、full-offline 收集规则、方法、权限、预算、原失败或历史归档。当前批结果与已冻结旧集合保持原身份；新合法全集由后续真实收集确认，不拼旧批 PASS。测试仅由当前批所有者统一冻结和启动；本收据的静态校验不算运行通过。
