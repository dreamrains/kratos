# Data Agent 首包后续推进 — 新会话交接（2026-12-01，三批测试侧工作完成后）

> **本文件已于 2026-12-01 被取代，仅作历史记录。**
>
> 唯一待办来源是[唯一计划 §7.6 任务队列](2026-11-04-requirements-convergence-plan.md#76-唯一任务队列开工先读本节完工同次提交回写)。
> 本文件中的“剩余工作”“第5.5批”“第6批”等清单已并入该队列；文中对计划 §7.4—§7.9 的引用
> 指向已移出的执行过程，现位于[归档](../audit/2026-12-01-plan-section7-execution-history.md)。


## 0. 一句话状态

P1-01（义务账本机器＋`"default"`产品角色）、P4-07（块级保留／删除／有限替换）、P4-11（读取触发旧答载体）的**生产退出已完成并有直接证据**；能力域空洞已按 **A 方案**修复（`baa8a82b`），三项生产残留已处置（`baa8a82b`／`339d514f`／`610f10b4`）。

测试侧已完成三批：C14 披露脚手架退出（99 节点）、`DID NOT RAISE` 安全判定、`execution_binding_ref`／`authorize_existing_request`（62 节点）。改动面逐节点核对：**修复 155、真实新增 0**。

首包（计划§5.1第1步）**仍未闭合**——剩余在测试消费者的账本读数、少量夹具、通过转失败批次与验收。**任何整包或阶段完成声明都还没有签，也不应签。**

## 1. 环境与硬约束

- 仓库 `D:\Project\Daily\data-agent`，分支 `codex/core-convergence-20261122`。开会话先 `git --no-optional-locks log --oneline -8` 与 `status --short` 核对现场；**HEAD 与下面第2节的表都可能已前进，以计划§7.8为准**。
- 读顺序：本文件 → `AGENTS.md` → 计划 `docs/superpowers/plans/2026-11-04-requirements-convergence-plan.md` 的 **§5.1、§7.5、§7.7、§7.8**。
- 只用 `.venv\Scripts\python.exe`。注意：本次会话已验证**直接 pytest 也可用**（`PYTHONUTF8=1`，显式 `--rootdir=.`，独立 `WORKSPACE_DIR`／`SESSIONS_DIR` 到 `tmp/r/`），但整库或依赖 `${DATA_AGENT_S3_*}` 的族仍须走 `scripts/testing/run_regression.py`。
- 禁止：`git reset`／`clean`／整树覆盖、推送／合并／部署、真实 Provider／judge／远端 MCP 调用（后两者须用户单独授权）。密钥只读、不入日志。
- 允许：**本地提交**（用户已长期授权），按主题分组、只暂存具名文件，排除 `tmp/`、`.worktrees/`、SaaS 草稿。
- 提交前必做：`tmp/impl-20261128-baseline/eol_line_repair.py HEAD --apply <files>` 再 `eol_audit2.py HEAD`，须为 **0 个文件有反转行**（本会话两次踩到 CRLF 翻转，一次让 1,812 行改动掩盖了真实 50 行）。
- **整库是否跑由我（agent）决定**，不受用户历史偏好约束；用户只在明确说“停／不要跑”时才约束。但**开发不得等测试**：长跑放后台，用 `events.jsonl` 的 `node_finish` 计数非阻塞查看。

## 2. 已落地的事实（可直接引用，不必重查）

| 内容 | 位置 |
| --- | --- |
| 首包整库最终表（冻结 HEAD `f1ff4c05`，2026-12-01 02:36） | `tmp/r/p101-full-final-fair`；表在计划§7.7末 |
| 基线（`6ffa20f3`）与 after1–4 运行证据 | `tmp/r/p101-fair-runs/{before,after1,after2,after3,after4}`（逐字节校验过） |
| 对比工具 | `tmp/impl-20261128-baseline/`：`classify_new2.py`、`cmp_two_runs.py`、`sig_all.py`、`classify_regressions.py`、`slow_nodes2.py`、`junit_summary.py`、`file_outcomes.py`（**单文件节点级对比，本会话主力**）、`map_failures.py`（新写：把每节点映射到首条断言） |
| 补丁工具 | 同目录：`p101_lib.Doc`（字节安全编辑）、`tests_p101_lib.retire/mark`、`deleted_name_tests.py`、`stale_decorators.py` |
| 本会话新写的工具 | `map_failures.py`（失败映射到首条断言）、`probe_retired_chain.py`（逐测试判“脚手架失败/自身失败”）、`inventory_c14_disclosure.py`（查出涉及已退符号的测试）、`drop_scope_construction2.py`（删死构造，处理多行与空块）、`retire_disclosure_assertions.py`（只退消费已删符号的行）、`drop_authorize_existing_request.py`、`find_did_not_raise.py` |

**整库表（`f1ff4c05`）**：9,293 节点，2,203 失败／7,047 通过／35 跳过／1 xfail／7 错误；基线 9,622／2,523失败／6,976通过／117跳过。逐节点：失败→通过 295、**通过→失败 131（含 2 个转错误）**、跳过→通过 80、跳过→失败 12、失败→跳过 10、345 个仅基线有（具名退役）。

**本会话新增可引用事实：**

| 事实 | 提交 |
| --- | --- |
| 能力域空洞按 A 方案修复：`undeclared_workspace_access()` 拒绝“无数据能力域、不在显式参数表、不产声明交付”的工具；`tool_search`／`get_analysis_summary` 控制面豁免；**全 registry 扫描证明无生产工具误伤** | `baa8a82b` |
| 300 轮强制总结提示已删除（计划§7.2.2）；310 轮通用阀保留 | `baa8a82b` |
| 27 个以“未分类工具”为载体的见证改载体（声明 `data.read` **且显式命名数据集**），名称 `unclassified`→`admitted`；两家族新增失败 0，agent-loop 5F→2F | `339d514f` |
| `current_request_products` 7 处两参调用改为显式 `None`（生产 `selected` 必填，两参在模型请求路径抛 `TypeError`→`provider_request_failed`） | `610f10b4` |
| **第1批完成**：C14 披露脚手架（`scope`／`disclosure_exclusions`／`receipt_output_scope`／`publication_output_scope`）全部退出；99 节点转通过，0 真实新增 | `df4d697f`、`4f48788a`、`dde7f3e4`、`e6299800` |
| **第2批完成**：`DID NOT RAISE` 安全判定——守卫有效，是探针放在了直授扩大范围之后；38 处消失，27F 不变 | `395d3c35`、`29f57629` |
| **第3批部分完成**：`dispatch['execution_binding_ref']` 指错层（47 节点）＋ `authorize_existing_request` 死调用（15 节点），共 62 节点转通过 | `7b7d1cac`、`2e9111a1` |
| 能力域边界钉住：两个目录读取器例外（`list_data`／`list_skills`）写成见证 | `33c83bc5` |
| **整体核对（节点级）**：本会话改动的 33 个测试文件，冻结失败 710 → 现 556，**修复 155、真实新增 0**。唯一表面新增是 `DATA_AGENT_S3_ASK_EVIDENCE` 环境缺失（`run_regression.py` 会注入，裸 pytest 不会），按其 `evidence-env.json` 提供后通过 | `1c7e2e97`、`fe96a5db` |

## 3. 剩余工作（2026-12-01 本会话结束时）

### 已完成（不必重做，证据在计划 §7.8.3c／3d／3e）
第1批（C14 披露脚手架退出）、第2批（`DID NOT RAISE` 安全判定）、第3批的 `execution_binding_ref` 与 `authorize_existing_request` 两项。

### 待办一：`necessary_deliveries` 支撑改造（已试并回退，需先设计）
**不是死引用。** `tests/support/plan_inputs.py::install_declared_deliveries` 仍在写该字段（root 请求写 `request_obligations`，非 root 写 `necessary_deliveries`），`source_units.py` 与 `test_source_unit_*` 再从 `q['necessary_deliveries']` 取。生产这两个字段**均为 0 处**，现行载体是回执上的 `execution_deliveries`。

**已试做法与失败原因：** 改成"支撑返回声明、测试从 `declared_deliveries` 读"。三族持平、`test_source_unit_transform` 新增 2 失败——原字段在某些用例里由别处写入、内容多于本次调用，本地载体取到空列表，丢了"追加交付不改变已有交付"的语义。**须先设计与 `execution_deliveries` 的对应关系（特别是同一请求多次申报的累积语义），不要机械替换。**

### 待办二：`_PublicationRead.projection`（4 节点）
改读 `read_products`／`read_sources`。

### 待办三：`main`／`_Main(filters)` 等剩余夹具残留
重表到现行执行入口。

### 待办四：C 类固定作者（`turn_start…` 签名）
按新载体改写，参照 `459708b2`／`6534f24a`。清单用
`classify_regressions.py tmp/r/p101-full-final-fair tmp/r/p101-fair-runs/before` 复现。

### 待办五：小族收尾
N-series 余 1；`curves` 残余（`projection` 4、`delivery_projection` 1）；rbo 11；统计 4；`native_business_contracts` 24。

### 已知但不属本包（留作基线缺陷）
`test_interaction` 的 10 处 `DID NOT RAISE`：`tests/support/publication_runtime.py::native_tool_receipt` 在 `admit_native_call` 返回 `SuspendedForConfirmation` 时提前返回，工具未执行；该短路在 HEAD 即存在。生产工具仍无条件抛异常、Loop 仍正确转 suspension。改这批会把原本通过的用例改红（实测 +3），故按 suspension 载体重写留给后续批次。

### 第5.5批：测试系统简化（计划§7.8.1a，附录B未完成项）
1. `native_tool_receipt` 仍复制输入事务与回执编排 → 改为调用真实回执属主。
2. 正文观察器按查询创建解析器 → 随载体生命周期创建一次。
3. 测量脚本经 `AgentLoop.__setattr__` 偷换作者 → 经公开作者入口注入。

三项都属“测试系统在复制生产职责”，只迁移断言无法消除；**未开始**，不得计入任何通过。

### 第6批：闭包与验收
1. 冻结候选 → 跑一次 `full-offline`（自行决定）→ `classify_new2.py` 对基线出“新增／修复／退役”表，任何新增具名归因。
2. 同会话实际 HTTP＋浏览器验收（需用户授权启动服务）；`reply_artifacts` 不能代替全部产品。
3. 七轮真实协议检验（120 次 Provider／7200 秒窗口）**须用户单独授权**。

### 具名待建（缺载体，不是“未开始”）
- 会话范围（多目标）改写身份：产品 PRD L255 的独立保留样本门，当前 `test_current_sdk_rewrite_material…[session]` 为具名 xfail。
- 多候选改写经通用卡确认的替代见证。
- 手工图表产物与六源带图见证。

## 4. 判定规则（勿忘）

- 局部通过 ≠ 整包；**具名退出 ≠ 通过**；测试数量、入口接通、单次模型回包都不证明业务完成。
- 声称“职责已迁移”必须看真实调用链与实际拟派发请求；声称“旧路径已退出”必须核对正常、回退、兼容入口是否仍能对新请求裁决。
- 先找能推翻结论的证据；任何一项必需条件被反证，就不签完成。
- **“攻击体未到达”不是通过**：`assert_probe_reached` 报未达时必须改载体或具名退出，绝不能删断言。
- **`DID NOT RAISE` 先判“守卫失效”还是“见证错位”**：用隔离探针直接调守卫，确认它对新址仍在拒绝，再动断言。本会话三处是探针放在了直授扩大范围之后。
- **断言指错层 ≠ 机制退出**：`dispatch['execution_binding_ref']` 一例说明了这点——字段在回执上，binding 是它的内容；修正后 47 个节点转通过。删断言会白丢覆盖。
- **支撑在写已退字段时，先查谁读它**：`necessary_deliveries` 的试验证明“写的人”和“读的人”可能是同一批夹具，改动会连带丢掉累积语义。先设计再动手。
- 每个批次结束：更新计划 §7.5 对应行、§7.7／§7.8 进度记，必要时更新记忆日志 `slice1-c14-retirement-2026-11-28.md`（只追加）。

## 5. 常见坑（已踩过）

- **CRLF 翻转**：任何用 `read_text`/`write_text` 改测试文件都会把全文行尾翻成 CRLF，git diff 从 50 行变 1,812 行。提交前必跑 `eol_line_repair.py HEAD --apply`；混合行尾文件（如 `workspace_scope.py` 32 CRLF/45 LF）需按行体对齐回 HEAD 的各自行尾。
- `'read_source' in text` 是 `read_sources` 的子串 → 幂等判断用更长字面量。
- 多行字符串别经 `python -c` 传；用 Write 写脚本。
- `retire()` 会留下多行 `parametrize` → `stale_decorators.py FILE --remove`。
- 模块级 `logging` 在测试里被禁用：看被吞异常用 monkeypatch `Logger.error` ＋ `traceback.format_exc()`。
- **`_isolate_workspace_storage` 是 pytest fixture，不能直接调用**；要作为测试参数请求。固定 `session_id` 的用例若真走到 `_auto_save`，会因会话已有别的项目名而 `ValueError: Existing session project cannot be changed`。
- **P1-01 直授语义**：同批次中前一次成功调用后，宿主把**本会话全部数据集**写入 `allowed_datasets`；因此“同会话 secret 不可读”属已退出的 C14 单次授权前提。要见证越权必须用**跨上下文**（外来 store）。这一点会影响任何以“secret 读不到”为断言的夹具。
- 夹具固定审核器只接受**派发前声明**的原问／文本；未声明 → `audit_transport` → 审核不可用 → 只发产品、不发正文。
- 新守卫的准入拒绝码是 `tool_capability_undeclared`；写新夹具工具时，只要它触达工作区就必须声明 `data.*`／`analysis.*` 能力域**并**给出可校验的数据集参数。