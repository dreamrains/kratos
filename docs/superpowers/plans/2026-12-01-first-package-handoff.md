# Data Agent 首包后续推进 — 新会话交接（2026-12-01）

## 0. 一句话状态

P1-01（义务账本机器＋`"default"`产品角色）、P4-07（块级保留／删除／有限替换）、P4-11（读取触发旧答载体）的**生产退出已完成并有直接证据**；首包（计划§5.1第1步）尚未闭合——剩余全部在**测试消费者与遗留夹具**上，且已按“修复／重表／具名退出”三类分好。**任何整包或阶段完成声明都还没有签，也不应签。**

## 1. 环境与硬约束

- 仓库 `D:\Project\Daily\data-agent`，分支 `codex/core-convergence-20261122`。开会话时先 `git --no-optional-locks log --oneline -8` 与 `status --short` 核对现场；**HEAD 与下面第2节的表可能已前进，以计划§7.8为准**。
- 读顺序：本文件 → `AGENTS.md` → 计划 `docs/superpowers/plans/2026-11-04-requirements-convergence-plan.md` 的 **§5.1、§7.5、§7.7、§7.8**。
- 只用 `.venv\Scripts\python.exe`；测试必须走 `scripts/testing/run_regression.py quick <paths> --run-dir tmp/r/<name>`（`full-offline` 不接受显式路径）。直接用 pytest 会因可编辑安装指向别处产生假结果。
- 禁止：`git reset`／`clean`／整树覆盖、推送／合并／部署、真实 Provider／judge／远端 MCP 调用（后两者须用户单独授权）。密钥只读、不入日志。
- 允许：**本地提交**（用户已长期授权），按主题分组、只暂存具名文件，排除 `tmp/`、`.worktrees/`、SaaS 草稿。
- 提交前必做：`tmp/impl-20261128-baseline/eol_repair.py 6ffa20f3 --apply` 再 `eol_audit2.py 6ffa20f3`，只允许 `test_canonical_history_compaction.py`、`test_confirmation_session_api.py` 的 `lineflip=1` 已知误报。
- **整库是否跑由我（agent）决定**，不受用户历史偏好约束；用户只在明确说“停／不要跑”时才约束。但**开发不得等测试**：长跑放后台，用 `events.jsonl` 的 `node_finish` 计数非阻塞查看，不要反复阻塞轮询。

## 2. 已落地的事实（可直接引用，不必重查）

| 内容 | 位置 |
| --- | --- |
| 首包最终整库表（冻结 HEAD `f1ff4c05`，2026-12-01 02:36） | `tmp/r/p101-full-final-fair`；表在计划§7.7末 |
| 基线（`6ffa20f3`）与 after1–4 运行证据 | `tmp/r/p101-fair-runs/{before,after1,after2,after3,after4}`（逐字节校验过） |
| 对比工具 | `tmp/impl-20261128-baseline/`：`classify_new2.py`（对基线）、`cmp_two_runs.py`（任意两运行）、`sig_all.py`（按签名分组）、`classify_regressions.py`（新增失败归类）、`slow_nodes2.py`、`junit_summary.py`、`file_outcomes.py` |
| 补丁工具 | 同目录：`p101_lib.Doc`（字节安全编辑）、`tests_p101_lib.retire/mark`、`deleted_name_tests.py`（AST 找引用已删账本名的测试）、`stale_decorators.py`（清理 retire 遗留的孤立 parametrize） |

**最终表（`f1ff4c05`）**：9,293 节点，2,203 失败／7,047 通过／35 跳过／1 xfail／7 错误；基线 9,622／2,523失败／6,976通过／117跳过。逐节点：失败→通过 295、**通过→失败 131（含 2 个转错误）**、跳过→通过 80、跳过→失败 12、失败→跳过 10、345 个仅基线有（具名退役）。

**已修复并提交的代表批次**（均在 HEAD 历史中，可按需 `git show`）：`2c8a9448`；`2b2ee10f`；`a2d6eb5e`；`da883fbb`（规则5＋绑定器展开）；`35347ed1`（Markdown 字面顺序——**产品缺陷**）；`459708b2`（设计§8.5改写链）；`a4ff9e75`（33处类型化发送）；`773a21b9`（上传别名空转 10–14min→26s）；`6534f24a`（固定改写作者翻页／抗压缩）；`f137fa98`（N-series 13→1）；`6e307379`（scope 夹具＋探针不再扩大边界）。

## 3. 剩余工作（按阻塞程度与安全优先级排序）

### 第1批：C14 许可域夹具具名退出（最大单块，约 367 节点）
- `scope(...)` 已无定义：13 文件 45 处（`test_artifact_publication_contracts`、`test_native_publication_{statistics,products,time_series,grouped_analysis}`、`test_publication_runtime_{files,evidence_records,chart_source,tabular_exports}`、`test_publication_synthesis_curves`、`test_review_source_ownership`、`test_shared_contract_normal_chains`、`test_atomic_receipt_replacement`、`test_web_overhaul`）。其判据是C14许可／输出粒度（239 个 `NameError: scope` 节点）。
- `disclosure_exclusions` 导入失败 128 节点（同属C14披露排除）。
- **做法**：逐文件确认其断言是否**全部**属于C14机制；若同一测试还含产品值／原问完成等仍有效的断言，先重表那部分再由其它在位见证覆盖，**不得整体删掉有独立价值的内容**。具名退出须在计划§7.5对应行与`p101-retired-tests.json`记录：原判据、退出理由（依§7.2.8／§7.2.22）、替代见证（如有）。

### 第2批：安全项优先（须先判定，不得当“退出”处理）
- **能力域空洞（已核实，待裁决）**：`capability=None` 的自定义工具可读会话内任意数据集（最小探针已复现，基线与候选一致）。计划§7.8.3a 已记。**这是生产策略变更，须先向用户提出**：是否改为“无能力域即拒绝访问工作区”，或“未声明能力域必须显式声明数据集参数”。
- **`DID NOT RAISE` 57 节点**：其中 `test_scoped_workspace_dispatch` 19 个、`test_s5_typed_terminal` 12 个、`test_interaction` 9 个、其余零散。逐个判定是“机制已退出”还是**守卫失效**；守卫失效必须在当期补回，并在计划中标未闭合，不得计入退出。
- `test_scoped_workspace_dispatch` 27 失败在基线与候选**逐节点一致**，夹具已修正但通过数未变，说明其判据仍依赖C14授权语义；与上一条一并处置。

### 第3批：夹具重表（约 250 节点）
- `execution_binding_ref` KeyError 56 节点：先核该字段是否仍在 `operation_effects` 派发原件中；若在，改为读该属主，否则具名退出。
- `authorize_existing_request`（58）、`main`（19）、`_Main(filters)`（21）、`AgentLoop` 解包（22）：重表到 `kernel_request_frame` ＋ `WorkspaceScopeSnapshot` 现状。
- `necessary_deliveries` 128、`pending_deliveries` 14、`obligations` 6、`business_changes` 3：账本字段，具名退出（先确认无其它有效断言同处）。
- `_PublicationRead.projection` 4：改读 `read_products`／`read_sources`。

### 第4批：通过转失败 131 节点的逐个处置
用 `classify_regressions.py tmp/r/p101-full-final-fair tmp/r/p101-fair-runs/before` 复现清单；其中 C 类（`turn_start…` 签名，95 节点）多为固定作者未按新载体改写——照 `459708b2`／`6534f24a` 的模式修；`assert False`、`IndexError`、`StopIteration` 等逐文件找第一处偏离。

### 第5批：小族收尾
N-series 余 1；`curves` 残余（`disclosure_exclusions` 27、`projection` 4、`delivery_projection` 1）；上传别名 4（对象选择路径不挂起、错票据多回执）；rbo 11；统计 4；`native_business_contracts` 24。

### 第6批：闭包与验收
1. 冻结候选 → 跑一次 `full-offline`（自行决定）→ `classify_new2.py` 对基线出“新增／修复／退役”表，任何新增具名归因。
2. 同会话实际 HTTP＋浏览器验收（需用户授权启动服务）；`reply_artifacts` 不能代替全部产品。
3. 七轮真实协议检验（120 次 Provider／7200 秒窗口）**须用户单独授权**。

### 具名待建（不是“未开始”，是缺载体）
- 会话范围（多目标）改写身份：产品 PRD L255 的独立保留样本门，当前 `test_current_sdk_rewrite_material…[session]` 为具名 xfail。
- 多候选改写经通用卡确认的替代见证。
- 手工图表产物与六源带图见证（现有手工产物缺生产者元数据文件，标为 skip 待真实 `create_chart` 链重表）。

## 4. 判定规则（勿忘）

- 局部通过 ≠ 整包；**具名退出 ≠ 通过**；测试数量、入口接通、单次模型回包都不证明业务完成。
- 声称“职责已迁移”必须看真实调用链与实际拟派发请求；声称“旧路径已退出”必须核对正常、回退、兼容入口是否仍能对新请求裁决。
- 先找能推翻结论的证据；任何一项必需条件被反证，就不签完成。
- 每个批次结束：更新计划 §7.5 对应行、§7.7／§7.8 进度记，必要时更新记忆日志 `slice1-c14-retirement-2026-11-28.md`（只追加）。

## 5. 常见坑（已踩过）

- `'read_source' in text` 是 `read_sources` 的子串 → 幂等判断用更长字面量。
- 多行字符串别经 `python -c` 传（反斜杠被吃）；用 Write 工具写脚本。
- `retire()` 会留下多行 `parametrize` → 跑 `stale_decorators.py FILE --remove`。
- 模块级 `logging` 在测试里被禁用：看被吞异常用 monkeypatch `Logger.error` 并 `traceback.format_exc()`。
- 夹具固定审核器只接受**派发前声明**的原问／文本（`declare_review_original`、`model.review_originals/review_texts`）；未声明 → `audit_transport` → 审核不可用 → 只发产品、不发正文。
- 直接用 pytest 跑 `${DATA_AGENT_S3_*}` 依赖的测试会 KeyError；走 `run_regression.py`。