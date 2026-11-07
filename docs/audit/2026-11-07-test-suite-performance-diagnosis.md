# 单测套件性能诊断（2026-11-07，v2 复核修订版）

> **修订记录**：v1（同日早些时候）按叶帧归因，把 tiktoken 分词误归为 JSON 编码，并据此排出修复优先级。Codex 只读复核指出后，本文按**全栈归因**对 speedscope 原件重算（脚本：`.superpowers/sdd/2026-11-04-requirements-convergence-plan/reanalyze_profile.py`），关键数字与复核一致（tiktoken 12.96% / 标准库 JSON 叶帧 10.67% / jsonschema 叶帧 12.83% / execution_authorization 栈占比 25.56%）。v2 修正归因、撤销未经证实的推断、把优先级改为"具名计量先行"。v1 的结论骨架（单次开销 × 调用量的乘法问题、CPU 在算不在等〔限采样窗〕）维持。

> **适用范围与执行入口**：本文是2026-11-07历史采样与归因记录，不是第二实施计划；9477及采样占比均不代表054e46f的全套基线。执行队列见[唯一计划§4.5](../superpowers/plans/2026-11-04-requirements-convergence-plan.md#45-性能与测试优化的单一队列)，当前批准边界只见§7。历史裸pytest/full命令不得恢复执行；统一使用本工作树Python及现有run_regression。完整离线只在N4。

## 一句话结论（v2）

全量 `uv run pytest tests/` 慢是**乘法问题**：9477 个用例 × 每用例结构性开销。30 秒采样窗（仅覆盖 p 块集成链）内可证实的最大具名链是**授权原件重读**（栈占比 25.56%，入口 `allowed_tool_names` 15.07%）与**同一请求重复分词**（叶帧 12.96%，`count_request_tokens`）；标准库 JSON 序列化叶帧 10.67%。这些数字只代表被采样的链，**不能外推到全 9477 项，也不能当各方案的预期提速**。

## 实测数据（可复现）

| 指标 | 值 | 取证方式 |
|---|---|---|
| 收集用例总数 | **9477**（5 个 s3 证据文件贡献 1140 个） | `pytest tests/ --co -q` → `9477 tests collected in 10.76s` |
| 全量墙钟/CPU（观测窗） | ≥71min 墙钟 / ≥56min CPU（**仅一个逻辑核口径的忙碌度，不构成"全程无等待"的证明**） | `Get-Process` CPU 计数器 |
| 中等重量文件均值 | ~1.2s/用例（9 文件 91 用例 107s） | 实测 |
| 30s 剖析存档 | `pyspy-baseline.speedscope`（**采样位置：`test_publication_runtime_inference/modes` 附近，覆盖面有限**） | `py-spy record --duration 30 --format speedscope` |
| 主线程快照 | `EventQueue.iter → Queue.get`（SSE 2s 心跳轮询，非死锁）；工作线程同时在 `_get_system_prompt`（`loop.py:1204`） | `py-spy dump` |

### 剖析热点（30 秒采样，**全栈归因**）

| 栈/叶占比 | 热点 | v2 归因 |
|---|---|---|
| **25.56%**（栈含） | `execution_authorization.py`，入口 `allowed_tool_names` 15.07%、`prompt_hint` 3.57%、`authorization_needed` 2.51%、`authorize_once` 1.67% 等 | **授权原件被多消费者反复读取/编码**。与其他热点重叠，不可加总。修复须保持"变化后必须重核"语义 |
| **12.96%**（叶） | tiktoken `Encoding.encode`，调用方 `count_request_tokens`（`request_policy.py:97`） | **token 预算估算**：每次预算检查把完整 messages+tools+schemas 序列化再分词（docstring 明示故意全量）。应查同一请求每轮被重复计数多少次 |
| **10.67%**（叶） | 标准库 json `encoder/decoder` | 真正的 JSON 序列化开销（含 `contracts.encode`、原子写落盘、SSE 响应等）。`digest(encode())` 模式 src 全域 106 处是候选对象，但**本次采样未单独证实其占比** |
| **12.83%**（叶）/19.83%（栈含） | jsonschema（`evolve/descend/__attrs_post_init__` 等） | **校验遍历成本**为主，非仅顶层构造器成本；缓存顶层 `Draft7Validator` 不会自动消除。`check_schema` 在本采样中 **0%**，"循环内 check_schema"未证实。`analysis_plan_contracts.py:37` 已有 `lru_cache` 私有 schema 模板缓存 |
| ≈**9%**（叶，mkdir/realpath/replace/open 合计约 20% 中的项目内可归因部分） | FS 操作的直接项目内调用方：`replace_file@atomic_files.py` 2.69%、`_session_dir@history.py` 2.29%、**`AgentConfig.sessions_resolved` 2.03% + `workspace_resolved` 1.23%（配置属性每次访问都做路径解析）**、`_write_json_atomic` 1.10%、`_hydrate_current_trust_ref` 1.06%、`write_text_atomic` 0.93% | 落盘/路径解析链。**配置属性反复解析是比"缓存所有 mkdir"更准的靶子**（注意：测试会 monkeypatch `sessions_dir`，缓存须以原始值为键） |
| **11.99%**（栈含） | `save_session`（最外项目帧 `web/chat.py`） | 每轮/每事件的会话落盘链。**save_session→index_session→记忆候选抽取→Store 初始化**这条链在本 30s 窗 **0%**（未观测到），列为待具名计量项而非已证热点 |

**与 P4 的关系（v2 修正）**：本采样 2269 个栈中，四个历史模块（historical_audit/historical_review_contract/review_quantities/review_professional）出现 **0 次**——"P4 删除会自然减少本次采样热点"**未获证实**，撤销该推断。逻辑上 r/s 块测试确实在构造这些模块的 wire schema，但其成本未进本窗，复测时另行归因。

## 已落地的生产对照（历史证据，统一见计划§4.3）

同输入 `known30` 配对：换源回执 **29.992→18.995s**、任务对账 29.230→18.355s、换源 HTTP+SSE 71.086→57.974s、runner 108.831→89.677s，最终完整核验保持 8→8。证明"消灭重复证明"有真实墙钟收益且不必牺牲终检。**新性能包应以该落地之后的源码为起点。**

## 两侧责任划分（v2）

**实现侧**——按链而非按占比：① 授权原件重读（25.56% 栈）② 同请求重复分词（12.96% 叶）③ 落盘/路径解析链（配置属性解析 + 原子写 ~9% 可归因叶）④ 标准库 JSON 序列化（10.67% 叶，`digest(encode())` 106 处为候选）⑤ jsonschema 遍历（12.83% 叶，机制性成本）⑥ SQLite 每操作重连（本窗占比小，21 个 `with self.connect()` 点待具名计量）。

**测试侧**：规模（9477、5 文件 1140）与形态（全栈 HTTP+SSE 当单测）是事实；但 v1 两处归因需修正——
- **顺序依赖的因果未定**：engine fixture（`test_trusted_publication_semantics.py:87`）逐测试 `tmp_path` 隔离 sessions/workspace/task 目录，"固定 session id 导致顺序依赖"不成立；全量败/单跑过的真因待查（候选：全局单例、残留线程、环境变量、monkeypatch 恢复）。
- **证据目录预置是入口差异**：`run_regression.py:153` 已为全部证据分区设环境变量并 `mkdir(parents)`；裸 `pytest tests/` 缺这些是入口问题（CLAUDE.md 仍以裸 pytest 为文档入口，属文档/入口不一致，须修其一）。

## 修复优先级（v2：具名计量先行，再做有界复用）

**第 0 步（先行，不改行为）**——三条具名计量，各产出一个数字：
1. 同一请求对象在一个轮次内被 `count_request_tokens` 完整序列化+分词的次数；
2. 一个轮次内授权原件（`allowed_tool_names`/`prompt_hint`/`authorization_needed` 触发的）被重读/重编码的次数，及哪些调用点在"授权未变"时重复取；
3. 一次全量跑中 `save_session→index_session→Store 初始化` 链的触发次数分布（本窗未捕获，先量清再定靶）。
   产出后按**计量结果**重排下列项的顺序，避免按采样占比拍脑袋。

**第 1 步（有界复用，逐项独立验收，先证复用条件与变化后拒绝）**：
- 授权重读：按"授权原件身份（digest）不变⇒复用，变化⇒重核"收口（对齐 P2 派发边界冻结绑定的既有模式）；
- 重复分词：同一轮次内同 payload 的计数结果复用（payload 以内容摘要为键，非对象 id）；
- 路径解析：`sessions_resolved/workspace_resolved` 以原始目录值为键缓存解析结果（monkeypatch 兼容）；
- `digest(encode())`：仅限**一次受控操作内**（如同一审核帧的多道门）复用，不可按对象身份全局缓存（dict/list 可变，P6 manifest 缓存键是内容寻址的 `(path, sha256)`，不能推广为 id 缓存安全的证据）；
- SQLite 连接：随 Store 生命周期复用（线程/事务/关闭语义先界定）。

**第 2 步（测试侧，逐项核义务）**：快速集 vs 完整验收集分层（参数化矩阵逐项核独有义务与替代见证，不以数量定冗余）；入口统一（runner 或 conftest 二选一补齐环境）。

## 有界计量入口

先冻结具名现有链、输入、候选、配置和独立oracle；以下占位符须替换为本批准确nodeid与全新运行身份，不是整套启动命令。是否执行及当前会话边界只见唯一计划§7。

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/testing/run_regression.py quick '<已冻结的nodeid>' --collect-only --run-dir 'tmp/<新身份>-collect'
.\.venv\Scripts\python.exe -X utf8 scripts/testing/run_regression.py quick '<已冻结的nodeid>' --expected-collection 'tmp/<新身份>-collect/collection.json' --run-dir 'tmp/<新身份>-verify'
```

沿现有证据环境与封存入口保存输入、配置摘要、collection、实际调用、结果和闭合原件；不得复用旧运行目录。若需py-spy，只对具名已启动进程采有限窗口，按现有reanalyze_profile.py全栈归因；不为采样先启动full。前后记录调用次数、体量、分段、墙钟及探针成本，完整度和环境可比。变化后拒绝须动态到达；固定作者、节点减少与净减行均不证明自然交付或整体提速。

验收原则：百分比是排查线索，不是提速承诺；测试删重节省、生产墙钟收益、Provider响应和全套时长分开报告。真实全套时长只由N4完整合法collection取得；本次有界结果不能外推。

## 边界与顺序

- 性能包承接P4冻结候选与known30既有实现，在同一计划队列内以独立检查点和可比输入计量；不重做已落地专项，阶段顺序及历史原件未验项的处理以唯一计划§7最新用户裁决为准。
- 本诊断全部取证在本机 Windows；Linux 侧各占比会变，方法不变。
