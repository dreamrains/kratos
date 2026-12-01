# 新会话交接：交叉评审后的实施接手（2026-12-01）

## 0 一句话状态

评审确认当前**不能认定只剩测试修复**：8 项生产缺陷与 7 项测试系统缺口已承接进计划 §7.8 与队列 Q20–Q34，均未修。本会话曾判"完成"的 Q08、Q12、Q13 已按反例**撤回并重开**。整库 `q08-full` 正在跑，终态未出，不得据此签任何完成。

## 1 现场与入口

| 项 | 值 |
| --- | --- |
| 工作区 | `D:\Project\Daily\data-agent`，分支 `codex/core-convergence-20261122` |
| 交接 HEAD | `fa9ca0218dc37faadea7f8441a624098d0ea8efb`，工作树干净 |
| 唯一计划 | `docs/superpowers/plans/2026-11-04-requirements-convergence-plan.md` |
| **评审依据** | `artifacts/glm-cross-review-20261128/2026-12-01-consolidated-code-review-and-implementation-handoff.md` |
| 执行归档 | `docs/audit/2026-12-01-plan-section7-execution-history.md` |
| 队列入口 | `python scripts/testing/check_work_queue.py --next`（**不是** `check_work_ledger.py`，那个不存在） |
| 在跑整库 | `tmp/r/q08-full`（交接时约 4,700/9,283） |

**读顺序：** 本文件 → `AGENTS.md` → 评审文档 → 计划 **§7.4／§7.6／§7.8**。

## 2 必须先读的三件事

### 2.1 评审推翻了本会话四处判断，均已核实成立

| 本会话曾判 | 反例位置 | 结论 |
| --- | --- | --- |
| T-02「无对应实现」 | `tests/support/rendered_text.py:39` 每次 `mistune.create_markdown` | 解析器每查询新建 |
| T-03「全库无对应实现」 | `tests/conftest.py:58` 的 `ADAPT_AUTHORS` + `AgentLoop.__setattr__` | 我只搜了 `scripts/`，漏了 conftest |
| Q12「空值不发」 | `config.update_runtime_config` 对空串 `continue` | 空值存不进去 |
| Q13「回退已改分支」 | `app.js:445` 仍 POST `/rewind` | branch 只是并列入口 |

### 2.2 三处完成声明已撤回，对应到新队列

- **Q08 试点** → **Q28**：`route=direct` 仍最终调 Registry；生产者返回 `str` 时辅助按回执**重建** `ToolResult`，`artifacts`／`suggested_next` 未保留。实测反证：`test_artifact_publication_contracts` 图族 10 项因 `artifacts=None` 变红。
- **Q12** → **Q21**：空值清空无效；`unsupported` 冷加载报 `ValidationError`。
- **Q13** → **Q22**：页面按钮未迁。

### 2.3 本会话自己造成的两处回归已修，但教训要带走

- `declared_unit_deliveries` 缺导入 → 128 节点 `NameError`，整库才暴露（已修，`f992ad3b`）
- `test_artifact_publication_contracts` 的 10 项从基线通过变红，我曾误报为 Q08 引入（实为 `c245bff4` 删 `permission` 的语义退出）

## 3 队列（19 项，按序执行）

**先修生产缺陷，再迁测试系统，最后闭包与真实协议。**

| # | 归属 | 核心判据 |
| --- | --- | --- |
| Q08 | T-01 | **与 Q28 合并**，不再单独推进 |
| Q17 | E 类 56 项 | 有见证族 ≠ 目标成立；逐项判"通过／具名未闭合" |
| **Q20** | D1 P1-07／11／12、P2-11 | 未授予文件经绝对路径／搜索路径／SQL 连接均在读取前拒绝，与 `read_file` 同边界 |
| **Q21** | D2 P5-11 | 空值真正清空；`unsupported` 冷加载可用；非法值不污染 |
| **Q22** | D3 P1-03／P4-14 | 页面回退入口改走分支；旧 undo／快照按无活用途退出 |
| **Q23** | D4 P4-01／04 | 六种派生从正常 Markdown 入口到正式保存；`sum(12,12)`＝24 |
| **Q24** | D5 P4-01／07 | 围栏代码原样保留；产品按作者顺序插入，不集中到中间 |
| **Q25** | D6 P4-01／02／07 | 完全空稿不得凭审核 accept 完成 |
| **Q26** | D7 P4-09、B.9 | 草稿增量可见；运行中输入排队／转向 |
| **Q27** | D8 P4-03、B.9 | 四类显示配置同次承载（**须先具名讨论语法**） |
| **Q28** | B1／Q08 | 三入口各走预期路径；原生 `str`／ToolResult／`artifacts` 精确保留 |
| **Q29** | B2 | 快照与读取不隐式写全工作区 |
| **Q30** | B3／T-02 | 同一答案／跨度解析一次，七个查询函数消费同一对象 |
| **Q31** | B4 | 四处整链包装按独有输入迁移 |
| **Q32** | B5／T-03 | 删 ADAPT 开关与 `__setattr__` 注入 |
| **Q33** | B6 | 删历史图表执行分支 |
| **Q34** | B7 | 同步 `m06_three_cards` 选择器 |
| Q18 | P5-28 | 闭包：冻结候选 → full-offline → 分类表 |
| Q19 | P5-28 | 七轮真实协议（**已授权，可自行发起**） |

## 4 执行规则

1. **开工先跑** `check_work_queue.py --next`，按序取第一项；完工在**同一次提交**里更新 §7.6.2（勾掉）与 §7.5（P 项则增一行），并让校验通过。
2. **每项先复现反例**再动手；反例消失才算修好，同时保合法正链与原字段／数值／方法／来源。
3. **"0 新增"必须附整库对比**，不得只报单族；本会话两次因此误报。
4. **"有测试族"不证明目标成立**——Q17 已证明 56 项都有族，但 D4／D7 的代码直接反证目标未实现。
5. **固定审核器 accept 的探针**只证宿主转换／状态行为，不证语义正确。
6. 评审明确**不**作为修复项扩大的六条（审核根形状、Web 读私有属性、固定作者 typed 意图、C14 旧卡名、回执 warning／partial、"84 项未入队"）见 §7.8.3，不要重开。
7. 执行过程、逐节点状态、证据写**归档**，不复制进计划。

## 5 硬约束

- 只用 `.venv\Scripts\python.exe`。整库或依赖 `${DATA_AGENT_S3_*}` 的族走 `scripts/testing/run_regression.py`；裸 pytest 要 `PYTHONUTF8=1 --rootdir=.` 并自设 `WORKSPACE_DIR`／`SESSIONS_DIR`。
- 提交前必跑：`tmp/impl-20261128-baseline/eol_line_repair.py HEAD --apply <files>` 再 `eol_audit2.py HEAD`，须为 **0 个文件有反转行**。本会话多次踩到 CRLF 翻转（一次 1,606 行改动全是行尾）。
- 禁止 `git reset`／`clean`／整树覆盖；禁止推送／合并／部署。
- **真实 Provider 已获长期授权，可自行发起**，不必再问；七轮仍按统一验收 §6.3 的原问、SHA、判据与预算（120 次／7200 秒）执行。
- 远端 MCP 默认禁用；密钥只读、不入日志。

## 6 常见坑（本会话新增）

- 未跟踪文件不能 `git stash push <path>`；先 `git status` 确认跟踪状态。
- 删已退役符号时，测试里可能有**函数内局部导入**，全局搜不到——要按调用点搜。
- `ToolResult.artifacts` 是独立字段，不在 `data` 里；从 detail JSON 重建 ToolResult 会丢它。
- 属主 `_invoke_tool` 成功后调 `_grant_session_sources()`，把**本会话全部数据集**写入范围——依赖"其他数据集不可读"的断言会红，这是 P1-01 直授语义，不是缺陷。
- 裸 pytest 缺 `DATA_AGENT_S3_*` 会产生假失败（`KeyError`），须用 `run_regression.py` 或按其 `evidence-env.json` 注入。

## 7 整库终态（待补）

`tmp/r/q08-full` 交接时约 4,700/9,283。**新会话第一步请先读它的 `result.json`**：

- 若已完成：用 `tmp/impl-20261128-baseline/q18_table.py tmp/r/q08-full tmp/r/p101-full-final-fair` 出"修复／新增／退役"表，新增逐项归因，写入计划 §7.4 与归档。
- 若已中断：按 `events.jsonl` 的 `node_finish` 计数记录到哪，具名保留为未闭合，不得当整包结果。

参考：上一份整库 `p101-after6-full` 为 9,283 节点、2,025 失败、7,218 通过。评审明确 2,025 不能全当生产问题，也不能全当夹具——须按首偏离逐项分类（生产缺陷／测试消费者／批准行为变化／环境／模型语义／未知缺原件）。