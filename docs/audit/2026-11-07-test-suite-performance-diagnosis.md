# 单测套件性能诊断（2026-11-07，P4 会话取证）

## 一句话结论

全量 `uv run pytest tests/` 慢不是单个挂起点，而是**乘法问题**：9477 个用例 × 每用例数百毫秒的结构性开销（JSON 反复编解码、每次落盘的目录探测与原子替换、SQLite 每操作重连、jsonschema 校验器重建），再叠加"全栈 HTTP+SSE+完整 agent loop 被当作单测跑"的用例形态。CPU 实际在算（77% 占用），不在等。

## 实测数据（全部可复现）

| 指标 | 值 | 取证方式 |
|---|---|---|
| 收集用例总数 | **9477**（其中 5 个 s3 证据文件贡献 1140 个） | `pytest tests/ --co -q` → `9477 tests collected in 10.76s` |
| 全量墙钟/CPU（未跑完的观测窗） | 53min 墙钟 / 41min CPU（77% busy） | `Get-Process` CPU 计数器 |
| 中等重量文件均值 | ~1.2s/用例（9 文件 91 用例 107s） | 实测 |
| 30s CPU 剖析 | speedscope 存档 `.superpowers/sdd/2026-11-04-requirements-convergence-plan/pyspy-baseline.speedscope` | `py-spy record --pid <pytest> --duration 30 --format speedscope` |
| 主线程快照 | `EventQueue.iter → Queue.get`（SSE 流迭代，2s 心跳轮询，非死锁）；工作线程同时在跑 `AgentLoop._get_system_prompt` | `py-spy dump` |

### 剖析热点（30 秒采样，按叶帧占比）

| 占比 | 热点 | 归因 |
|---|---|---|
| 13.0% + 6.8% + 3.4% ≈ **23%** | `Encoding.encode` / `JSONEncoder.iterencode` / `raw_decode` | JSON 反复编解码。`contracts.encode`（`src/data_agent/agent/publication/contracts.py:50`）= `json.dumps(sort_keys=True, ensure_ascii=False)` **再加一次全文 `.encode('utf-8')` 校验扫描**；`digest(encode(...))` 双重模式 src 全域 **106 处**（publication/ 占 67），同一请求对象在审核多道门重复整体编码 |
| 6.5% + 5.7% + 4.2% + 3.4% ≈ **20%** | `Path.mkdir` / `realpath` / `Path.open` / `Path.replace` | 每次落盘的开销链：`_write_json_atomic`（`session/history.py:153`）**每次调用先 `path.resolve()` 仅为检查路径长度**（Windows 上 realpath 贵）→ uuid 临时文件 → replace；`save/load` 路径上多处 `mkdir(exist_ok=True)`（history.py:58/60/76/855/861/887）每次重探 |
| 3.2% + 2.0% ≈ **5%** | `KnowledgeDatabase.connect` / `_KnowledgeConnection.__exit__` | `sqlite_store.py:29` 每次 `connect()` 新建连接 + 3 条 PRAGMA（WAL/busy_timeout/foreign_keys）+ 关闭；**21 个调用点**全是 `with self.connect() as conn:` 一次性模式，无连接复用 |
| ≈ **6%** | jsonschema `Validator.evolve/descend/__attrs_post_init__` | `Draft7Validator(...)` 在 src 有 24 处构造点，逐次校验逐次构造 attrs 校验器对象 |

另有间接信号：工作线程快照落在 `_get_system_prompt`（`loop.py:1204`）——prompt 组装含 legacy 三层合并（domain/experience/rules），每 turn 全量重算。

## 两侧责任划分

**实现侧（热路径单次开销被调用量放大）**
1. `digest(encode(obj))` 无按对象身份缓存；审核链对同一 request 每道门重复整体编码（`audit.py` 内 3 处，live_review/runtime 更多）。P6-b 已证明同类缓存可行：manifest 按 `(path, sha256)` 缓存后避免了重复全读（见台账 8675d5c）。
2. `_write_json_atomic` 每次 `resolve()` 探长度 + 每次落盘 mkdir 探测；读路径 `_read_canonical_snapshot` 同样重。
3. SQLite 无连接复用，每操作 connect+PRAGMA+close。
4. jsonschema 校验器无复用；`check_schema` 在循环里逐次执行。

**测试侧（规模与形态问题）**
1. 参数化矩阵爆炸：5 个 s3 证据文件 1140 用例；全量 9477。
2. 全栈 HTTP+SSE+完整 agent loop 的用例当"单测"跑在默认套件里（py-spy 抓到的正是 `test_publication_runtime_inference` 的 SSE 等待+prompt 组装）。
3. 固定 session id → 已知顺序依赖（既有记录：全量跑败、单跑过）。
4. 运行态目录需要预置（2026-11-07 实录：`tmp/s3-*` 缺失导致 5 文件**收集期**失败）。

## 修复优先级（按性价比排序，均为独立可验收项）

| # | 项 | 入口 | 预期收益 | 验收 |
|---|---|---|---|---|
| ① | `digest(encode())` 按不可变对象身份缓存（audit 帧/manifest/snapshot 类调用点先改） | `contracts.py:50`、`audit.py` 3 处、`live_review.py`、`runtime.py` | 剖析 ~23% 的主要来源；真实回放批同样受益 | 复跑剖析 encode 占比显著下降；全量套件时长对照 |
| ② | 落盘路径去掉每次 `resolve()`/`mkdir`：目录探测一次性缓存、长度检查改用缓存的绝对路径 | `session/history.py:153-160、58-76、855-887` | ~20% 的一部分 | 同上；会话读写行为不变（sha/CAS 语义不动） |
| ③ | SQLite 连接复用（线程局部或随 Store 生命周期）+ PRAGMA 一次性 | `knowledge/sqlite_store.py:29-38` | ~5% | knowledge 套件全绿 |
| ④ | jsonschema 校验器按 schema 对象复用；避免循环内 `check_schema` | 24 个构造点 | ~6% 的一部分 | schema 校验行为不变 |
| ⑤ | 测试侧分层：参数化矩阵瘦身、全栈 e2e 打 marker 移出默认集、session id 隔离、预置目录改为 fixture 自建 | `tests/`（s3 系列为最大头） | 全量时长直接下降；顺序依赖收敛 | `--durations=50` 前后对照 |

## 复测协议（下一任务的验收手段）

```bash
# 环境：worktree 内必须先 uv sync --extra dev（裸 uv run 会用主仓 venv 测错树）
uv run pytest tests/ -q --tb=no --durations=50 -p no:cacheprovider   # 时长 + 最慢用例
uv run py-spy record --pid <pytest-pid> --duration 30 --format speedscope -o perf-after.speedscope
# 对照本次存档 pyspy-baseline.speedscope（同参数）
```

验收基线（本次观测）：全量 >53min（未完）、encode 族 ≈23%、FS 族 ≈20%、sqlite 连接族 ≈5%、validator 族 ≈6%。修复后全量时长与各族占比应同时显著下降；任何"提速"不得以跳过用例或放宽断言为代价。

## 边界与顺序

- **不与行为改动混包**：本诊断产生于 P4（四历史模块删除）执行期间；性能修复应在 P4 冻结候选之后独立成包，否则行数对照（≈15,100）与行为对照（全量失败名集）都会被污染。
- P4 删除 `historical_audit/historical_review_contract` 后，per-call 构造 wire schema 的部分负载会自然消失（`audit_tool_definition/json_review_schema` 在审核路径逐次构造），①④ 的收益中含这一块，复测时注意区分。
- 取证均在本机 Windows；Linux 侧 realpath/replace 成本不同，占比会变，方法不变。
