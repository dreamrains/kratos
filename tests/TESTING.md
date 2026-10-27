# Data Agent 测试指南

默认测试体系只验证确定性的离线行为。任何未显式替换的 Provider 请求都会立即失败，避免网络等待、隐式重试和误耗调用额度。

## 当前恢复实施（2026-10-26）

[目标与原件恢复入口](../docs/audit/2026-10-26-recovery-context.md)固定VP/IC/CP全部180行为、PRD及有效历史分析；[唯一计划](../docs/superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md)维护唯一状态和顺序。P1有效反馈、P2共同合同、P3生产正确性推进，完整G3/G4/H/S5仍保留。2026-10-27最新C24：性能随过程优化，不阻断验收/阶段；原分母/失败准确/进程闭合和安全预算仍必需。C23已批准共同保护/预算原件及六本地链通过后提前有界自然开发反馈，按唯一计划§8精确冻结，不签正式阶段或绕原常设授权上限。

每个正例应证明到达原目标功能，每个负例应证明到达预定拒绝边界；缺新前置导致提前拒绝不能代签原功能。固定模型仅核确定性合同和编排，不证明自然语义。原参数、数值、权限、方法、历史与180独有断言保留；旧105组退役不重开。局部绿包、静态SHA和历史批次均不签当前全局完成。

## 日常快速验证

在仓库根目录使用 PowerShell：

```powershell
.\.venv\Scripts\python.exe scripts\testing\run_regression.py quick
```

该套件覆盖执行控制、回复合成、工具恢复和 Web/SSE 生命周期，用于开发过程中的快速反馈。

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
