# N1 D2：产品证明生命周期与版本消费者设计

日期：2026-11-04。本文是[当前唯一计划](../superpowers/plans/2026-11-04-requirements-convergence-plan.md)的 N1 设计产物，不维护另一份执行状态。用户已授权按新计划开始实施；本次只读代码并写本文，生产、测试、runner、配置均未修改，未运行测试或 Provider。以下接口名为拟实施内部接口，不冒称已有实现。

## 1. 本次具体决定与首包范围

1. 持久产品证据继续落在**原工具回执的 `receipt.product_ref`**；不新增 proof store、结果账本、完成记录或授权缓存。`product_ref` 保存不可变产品与原执行绑定，绝不表示现在仍有权限或原问题已经回答。
2. 首包保持 `SEALABLE_TOOLS == {describe_dataset}`。其余族先在一个同步、无副作用的读取范围内去重，不直接扩大持久封存范围。逐族取消读取重算前，必须证明原有重算承担的每项守卫有等价承接；仅有 SHA 或微基准不足以签收。
3. 首包不共享提示、模型返回、发布、提交之间的正向校验结果。它们跨请求等待、工具、审核或持久化边界，分别建立新读取范围。C11 只允许同次只读复用，不能把“一轮回答”解释成一个长寿命缓存。
4. 首包不改变 `requirement_revision` 的持久语义。先完成下面的版本消费者全链迁移设计，再做一个完整切换包；禁止先停增 revision、后补消费者。
5. 当前任务完成所有者去重及代码指纹包由原专项负责；本文不重复修改 `reconcile_deliveries` 已完成的单一 `update()` 委托，也不将专项有限结果当 D2 完成。

**首包可直接执行的工作**：先承接并验证现有 `_CollectTrustReadProof`，不是再实现一个同义 scope。该类已经在 `collect_products()` 的 trust hydration 中提供成功读取复用、完整组 fresh fence、失败整批丢弃和 close。先从实际调用证据确认还有哪些同次重复读取未被它覆盖；如果该范围已满足要求，直接承接，不为产生源码diff改名或包一层。未被覆盖的 receipt/products 重读只有在原件与调用计数证明必要后，才作为**原 owner 内的一个扩展**加入显式参数；不得并存两个 proof owner。先证明结果、错误、权限与原件行为等价，再报告减少量。此包不承诺消除四次发布边界重建，也不承诺整体性能收益。

## 2. 当前实现与可替换位置

下列行号对应本次读到的工作区；实施前按函数及末尾 SHA 复核，不能只凭 HEAD。

| 当前函数 | 已有职责 | 设计处理 |
| --- | --- | --- |
| `products.seal_products`（products.py:35） | 原回执成功后，以原 native verifier 生成 claims/gaps，保存 receipt、实现身份、单位绑定，再把 path/SHA 写回 `product_ref` | 保留唯一持久落点，不另存一份“已验证”事实；首包不扩封存族 |
| `products.read_products`（53） | 核唯一回执、路径/原件、结果SHA、源版/持久快照、实现及单位；未封存族走原 native verifier，冷读重建隔离 context | 保留公开入口和全部守卫；仅允许其原所有者在同次读取范围内借用成功结果 |
| `facts._load_receipt_result_originals`（116）、`load_receipt_result`（165） | 原计划、实际参数、范围、结果原件和 fresh result reference | 继续是读取原件权威；不能让新 scope 自己重新实现一套较弱校验 |
| `artifact_refs._CollectTrustReadProof`（50）、`finish`（164） | 同一 collect 内复用 current 读取；结束用无 memo 的原完整 groups 重核，前后比 live anchor 与 manifest | 复用/扩展这一所有者，不再套一个平行缓存类；负例、unknown、组抑制语义保留 |
| `runtime.collect_products`（68） | 全原回执→claims/artifacts/effects→技术来源资格；不稳定时丢弃整次结果，再沿原无复用路径最多一次 | 保留这个整体失败/回退语义；加入内部读取参数并把它传给重复读取的真实消费者 |
| `runtime.snapshot_for_turn`（603） | 原请求/有效确认、当前产品、必要范围、用途、历史基线→HostSnapshot | 后续包内共享同次已完成的产品目录和必要投影；不得让派生目录反向定义用户义务 |
| `requirements.bind_requirements`（1280）、`deliveries.project_deliveries`（388） | 同一目录在必要交付、展示和任务中各按所有者投影 | 仅共享同次目录/成功读取；不同 completion 语义仍分别由原所有者决定 |
| `runtime.commit`（1456）→`history.commit_accepted_answer`（1032） | fresh 原件/来源/确认/计划/快照核验后，以规范历史 revision+SHA CAS 写入同一 AA | 所有早期 scope 必须结束；提交另起 fresh scope，保原最终完整快照比较及 CAS |

当前算法重跑实例是 `native._validate_cohort_result`（1932）→`workspace` 的 `publication_cohort_result`（996）→`eda._cohort_result`，与实际工具执行使用同一算法。它证明结果与源表一致，不能代独立数学 oracle。取消它必须接住一致性守卫，不能把“同算法不是独立验证”偷换成“无需结果校验”。

## 3. 证据、当前资格与执行权限是三个对象

| 对象 | 存储与寿命 | 可以证明 | 不能证明 |
| --- | --- | --- | --- |
| 原回执＋`product_ref` | 原会话 `tool_outputs`，经原回执登记，永久保留原字节 | 这个执行、参数、来源身份对应什么结果/方法边界 | 当前源版、当前读取权、已回答整问、可以再执行 |
| 同次读取证明 | 原 owner 的函数栈内；`finish/close` 后销毁，不写到 loop/context/state/AA | 此次读取得到的完整结果在结束检查时仍与原 fresh 路径一致 | 下次调用、模型等待后、工具后、审核后、commit 时仍有效 |
| 当前执行许可 | 现有 C14 原件、workspace scope、真实确认、预算所有者 | 本次真实动作及参数可在原范围执行 | 数学正确、产品已发表、原问题完成 |
| 已接受答案 | 现有 AcceptedAnswer 原文、引用与SHA | 当时实际公开的唯一正文与结果 | 当前重用资格、再次计算许可、旧 partial 已变 answered |

历史 AA 读取仍用 `runtime.read_answer`（1440）、`_baseline_expected_views`（229）核封存身份，不因工具实现更新或换源而重写原正文。当前改写/重用另走 `_baseline_product_views`（266）、`answer_sources_current`（170）及 parent/current-use 校验。无源/无权时保历史展示语义，不把旧产品授予当前业务使用权。

## 4. 同次读取范围：明确算法与失败出口

### 4.1 内部接口与边界

现有 `begin_collect_read_proof()`、`read()`、`finish()`、`close()` 已实现下述生命周期的 trust-record 部分；**这些不是待补的新功能**。只有具名的 receipt/product 重读证据成立后，才在原 owner 扩展内部参数；避免新通用服务、同义包装器或第二缓存。下面是复用范围的合同形状，并非要求照此新增函数：

```text
original owner enters read scope
  -> capture complete current binding
  -> read_receipt_products(receipt, scope=local)
  -> collect / catalogue / project using only that local scope
  -> finish_with_original_fresh_read()
  -> return ordinary immutable snapshot/value
finally close_and_forget()
```

`scope` 不出现在模型 schema、产品字段、AcceptedAnswer 或长期 context 上。读取结果给调用者深复制或不可变值，不能让一个消费者修改其他消费者的可用产品。原无 scope 路径保持原行为；迁移完成后正常路径只选一个实现，不能同时跑两套判定并择优。

**首个承接落点是单次 `collect_products()` 的现有机制。** 未证未覆盖的重复工作前，生产不改。其后才可在一整个 `snapshot_for_turn()` 的同步只读构造内贯通；此时 `loop._auto_save()` 必须发生在 scope 开始之前。TaskManager 的一次完成判定是另一个范围，不与随后 task 写入共享证明。`prepare_terminal_draft()` 内若先登记 rewrite 需求，先完成该事务，再开始读取。任何工具执行、state/save、确认处理、Provider 调用、yield/await、上下文切换、scope 关闭都会结束复用资格。

### 4.2 读取键与进入检查

首包沿 `_CollectTrustReadProof._live_anchor()`（artifact_refs.py:71）的保守完整绑定，不先为速度缩键：当前 context/state 对象、session/project、canonical roots、workspace scope fingerprint、当前目标、原 ledger 内容、metadata baseline 选择、真实源身份和校验实现身份。另绑定该读取的完整 receipt、结果/计划/product_ref/manifest 的实际字节SHA，以及 operation/普通产品读取模式。

不得只按 receipt_id、plan_sha、revision、路径或 mtime/size 命中。相同 ID 重复出现仍由原 reader 拒绝。不同目标视图、parent-window 与 child-self、current-use 与历史 expectation 不能共用投影结果；最多共用同一底层成功读取，再由原投影函数按真实 subject 重建。

只 memo 原 reader 完整成功且 current 的结果。失败、unknown、权限拒绝、缺原件、无 live context、未关闭 scope、混合实现均不缓存为许可；无法建立优化前置条件且尚未复用时走原无缓存路径，不制造新的产品拒绝。已经复用后发现绑定漂移，整次视图标为不稳定，不继续发产品。

### 4.3 结束 fence

结束时依次执行：

1. 比较完整 live anchor 和实际 manifest 字节SHA，不能只比 revision。
2. 对本范围使用的每个 group/receipt，调用**未经过 memo 的原完整 fresh reader**；保持原路径、字节、计划、参数、来源、父源、权限、单位、catalog/file/skill/MCP 资格。首包对需要重算的未封存族仍重算；不把 memo 的结果自比较当 fence。
3. 比较 fresh 完整产品/缺口与第一次观察，包括原 groups 中 unknown 被新 current producer 抑制的变化。
4. 再比较 live anchor 和 manifest，随后销毁 cache/groups。只有全部一致才返回视图。

任一步失败：丢弃全部派生 claims/artifacts/effects/gaps，按 `collect_products` 现有语义至多做一次无复用重建；仍变化则保持 `source_trust_changed`。不得仅删不稳定产品后声称其余属于同一完整快照，不重放工具/副作用，不调用模型修复，不重置预算。

因此首包可能仍为“首次计算＋结束重验”，目标是消除中间消费者重复计算，**不是先承诺每个回执只算一次**。可用同输入记录真正 verifier/读取/算法调用数和完整耗时，但不把函数调用计数变成用户产品验收新硬门。

### 4.4 提交 fresh 与竞态边界

提示范围在主模型请求发送前关闭；终稿范围在得到 PreparedDraft 后关闭；发布范围在一次审核前后不能沿用许可；commit 另起范围，继续执行 `runtime.commit` 当前源/确认/原计划/回执/效果/图表/过滤范围和最终 `snapshot_for_turn` 比较，再进入 `commit_accepted_answer` 的历史 CAS。

新实现不得宣称消除了当前系统所有外部文件竞态。首包保持现有锁/CAS和提交 guard，不通过跨等待缓存扩大其窗口。若要把来源/权限核验与持久提交做成同一个原子事务，须先证明能由原 workspace/history 所有者覆盖，不增加第二写入日志；无法保持原行为时单列设计取舍。

## 5. 需求与执行版本分离：选择原字段，不增加持久计数账本

### 5.1 拟切换的数据合同

采用内部有类型绑定，而非新增一组自维护 epoch：

| 轴 | 原始权威与拟比较内容 | 变化的例子 |
| --- | --- | --- |
| H 原请求历史 | canonical history revision＋真实SHA、当前request_id/原文span | 新用户消息、真实确认消息、原文变化 |
| R 原需求/确认 | 原 `answer_requirements` 的受验证义务表示＋有效确认绑定；完成迁移后 `requirement_revision` 只记录该轴变化 | 新建/继续关联业务、必要范围增删/撤回、确认、换源绑定、表达需求；不是统计工具成功 |
| E 执行进展 | 现有不可变 plan id/SHA/locator、完整 step、实际回执原件引用集合及当前 task cursor；由原记录派生比较值，不另存计数 | 新工具准入、回执到达、依赖推进、完成/失败 |
| S 来源及父源 | workspace 原对象完整身份、persisted bytes证明、lineage/父源、当前不存在/存在谓词 | 同名换源、派生对象改变、内存/磁盘内容失配 |
| A 权限与预算 | 当前scope、原C14记录及真实工具合同、原确认、turn_state和预算fence | 授权状态、可读集合、方法合同、取消、额度变化 |
| I 计算/校验实现 | 原 native/facts/products/source_units 与实际注册工具合同的实现身份 | producer或verifier实现改变 |

R 的类型必须显式保留原文出处、业务关联、lifecycle/retired_by/continuation、原必要源、必要交付与已确认范围、presentation/source_answer、真实确认及撤回/换源记录。C14返回/预算和纯执行步骤不充用户义务，但必须进入 A/E。**不允许用“忽略几个字段”的散落黑名单实现 R；新增未知授权相关字段必须拒绝或沿原保守路径，不能静默漏出比较。**

初期读取类型可以从当前记录派生，原 `requirement_revision` 继续作保守 guard。它只能用于离线等价比较或一个明确尚未切换的调用路径，不能让新旧任一通过就放行。全消费者切换时同步更改所有 revision writer 与 reader；旧序列化字段的历史含义保持按版本读取，不改写历史plan/receipt/AA。若现有持久schema不能无损区分旧/新含义，先确定内部schema升级与旧只读/当前恢复策略，再实施，不能猜旧revision。

### 5.2 消费者迁移矩阵

“替代接口”是原 owner 内的输入类型/方法，不是新增服务。`request_binding`、`execution_binding`、`current_use_binding` 分别由原请求、执行和读取所有者提供；调用者不能自行重算或修改它们。

配套[静态消费者导航](../../artifacts/n1-design-20261104-r1/contract-consumers.json)列出26个src文件、237个AST位置，供实施定位。该清单明确只作语法导航；动态别名、字典读取和实际分派仍需在触及包内核对。下表是本次已读关键责任链，**不是全仓已穷尽证明**。当前无需为了穷尽237处继续扩审；版本切换包在修改前补齐自身真实读写与恢复消费者即可。

| 当前入口与定位 | 当前读取/写入 | 应失效的状态 | 替代接口与保留行为 |
| --- | --- | --- | --- |
| `AnalysisSessionState.from_dict/to_dict/save`，analysis_state.py:152/189/273；context.py:464 | 保存revision、requirements、plan、receipts，context镜像 | 持久schema不适用、回滚/恢复身份失配 | 原state序列化保版本；R/E由该状态派生，context仅引用不自增；旧完整记录不覆盖 |
| `ensure_request_root`，turns.py:515；`update_requirements`，requirements.py:848 | 原问root/原文/lifecycle，增revision | H/R变化 | 原请求owner返回 `request_binding`；语义事务才增R revision，原幂等/撤回守卫不变 |
| `propose_necessary_scope`/`load_confirmed_scope_requirements`/amendment投影，requirements.py:231/797/1648 | 原确认与必要范围、来源、元数据资格 | R/S/A、精确选择记录变化 | 原确认owner生成 effective requirement view；不从执行产品补必要项 |
| `record_execution_targets`，requirements.py:1111 | 以revision绑定真实delivery，可能改变requirements | 该绑定改变真实必答范围则R；纯step归属则E；S/A始终核 | 必须逐字段分类后拆入原request或execution事务，不按函数名一律改E |
| `RequestFrame.capture/validate/validate_admission`，turns.py:324/451/469 | H、revision、整goals/plan、sources、rules、tools | H/R/E/S/A/I任一相关变化或取消 | 一个 typed frame 组合原绑定；同一响应准入后仅接受原事务返回的合法E变更；不接受其他响应或外部并发改动 |
| `admit_native_call`，turns.py:579 | metadata/正式准入增revision；重写plan、登记task，维护 `_native_admission_state` | 原帧不再适用、method/inputs/owner改变 | 原执行owner返回 `execution_binding` 与变化结果；普通执行只变E，真正root/source/necessary修改仍变R；保持回滚和同ID拒绝 |
| `commit_analysis_plan`，analysis_flow.py:622；validator，analysis_plan_contracts.py:249 | 校需求revision、注册plan/任务；必要源绑定也可改变requirements | R/E/S/A以及原方法参数变化 | validator 接精确R绑定；plan仍不可变登记，当前执行只引用其 locator；如果冻结原业务来源，必须经原R事务，而不是无条件加/减revision |
| `load_execution_plan`，facts.py:20；`_load_receipt_result_originals`（116） | 当前或历史不可变plan、真实参数/结果原件 | 原登记/字节/方法/源范围不一致 | 原plan reader读取receipt自身的R/E历史绑定；不得把旧plan revision强对当前R，当前使用另核S/A |
| C14 `_save_root`/`AuthorizationFrame.validate`，execution_authorization.py:405/508 | 授权记录写root并增revision；校原文、root、source、catalog、budget | H/R/S/A/I、budget或turn对象变化 | 原C14存储不变；授权写入只改变A，frame显式同时核R/E相关约束；不因分轴少核真实原件或增调用 |
| `execution_scope.resolve_scope/ensure_tool_for_snapshot`，execution_scope.py:225/474 | active plan/task、inputs、methods、scope | E/S/A、当前计划/任务或参数变化 | 消费原execution binding；scope fingerprint仍由实际owner算，不能由R revision代授权 |
| `TaskManager.update/_task_delivery_projection/reconcile_deliveries`，task_manager.py:209/795/886 | step/receipt/required_deliveries的完成资格 | E/S/A和该step的R绑定变化 | 一次完成判断使用独立read scope，任务写入前结束；保实际完整交付、无回执不完成、依赖推进；不改成用户answered |
| `confirmation_binding_is_current`，confirmation/runtime.py:1117；loop恢复，loop.py:2569/2885 | 实际记录、选择、objects、requirements、源/权限，checkpoint | 相关R/S/A与确认原件变化 | 沿原确认binding重验；执行cursor单独推进不能无故废掉不相关确认，也不能用“R没变”跳过选择/权限 |
| 上传绑定 `_object_single_business_source`/guard，uploads.py:520/1101 | 原问、对象、源、权限及revision，真实load/reload | H/R/S/A、父源变化、实际效果失配 | 原upload事务显式绑定R/S/A，写入前后原fresh核；同一操作内回滚仍不得覆盖后继事务 |
| 假设 `_candidate_execution_scope`，hypotheses.py:382；native `_hypothesis_execution_context`（2232） | 原候选、原plan/整step、真实测量 | R/E/S/A/I、方法/计划适用性 | 继续分别保存测量历史E和当前适用E；不能用相同业务或仅SHA变化判支持/失效 |
| `snapshot_for_turn`（runtime.py:603）、`HostSnapshot.freeze`（contracts.py:290） | 需求、产品、当前用途、确认、历史、plan | H/R/E/S/A/I与模型实际投递视图变化 | 一个同步scope生成普通snapshot；snapshot显式带各绑定，不携带可再次授信scope |
| `prepare_terminal_draft`（turns.py:845）、`publish`（runtime.py:1398） | 原frame、产品选择、fresh完整产品、一次审核 | 原产品/subject/requirement/selected AA或当前资格改变 | 分别新scope，产品比较不因值相同放行；不借D2修M01漏选或M02数字语义 |
| `commit`（runtime.py:1456）、`commit_accepted_answer`（history.py:1032） | 全fresh核验、最终snapshot、history CAS | 任一绑定、原件、效果或确认变化 | commit自建fresh范围，原CAS/回滚/唯一answer身份保留；不消费早期“valid=true” |
| `read_answer/answer_baselines/_baseline_product_views`（runtime.py:1440/324/266）；`current_results`（products.py:133） | 历史封存、当前重新资格、冷读workspace | 历史原件变化与当前S/A/I变化分开 | 历史用sealed reader；current-use用新scope；工作台ready不升级原问完成 |
| 测试author/fixtures及HTTP/浏览器消费者 | 真实公开构造、恢复与导出 | 合同版本/输入结构变化 | 公开合同消费者随同包迁移；不替它们回填私有binding，不复制完整HTTP尾段 |

## 6. 分包切换与准确删除条件

此处是 N1 的依赖设计，不另维护进度；每包实际状态只回写唯一计划。

| 包 | 修改边界与依赖 | 切换后删除什么 | 退出证据 |
| --- | --- | --- | --- |
| D2-A 现有同次机制承接；必要时扩展 | 先核现有 `artifact_refs._CollectTrustReadProof` 及 `runtime.collect_products` 的原见证/调用。已满足则0源码修改；只有未覆盖重复读取已证时，再触及 `products.py`/`facts.py` 原owner。保API、封存族、revision | 仅删除已证明存在且被同一owner接管的同次重复调用点；不新建同义scope，不删原fresh reader/fence | 原合法产品相等；原异常/code相等；原件/权限/父源/同ID/组变化拒绝；结束后再调用必须fresh；记录调用数与耗时，不预签收益 |
| D2-B 单快照消费者 | A合格后，贯通 `snapshot_for_turn`→`bind_requirements`→`project_deliveries`；baseline/current-use按真实subject | 同snapshot重复构造同一catalogue/相同证明；调用方私自扫描同一原件的路径 | parent-window/child-self、选择准确AA、必要与可选产品各保持；M03同次48产品只按真owner共享，不吞独立义务 |
| D2-C 版本全链切换 | 上表R/E writer和所有reader同时迁移，包含C14、upload、确认、task、hypothesis、serialization | 执行-only分支对R revision的无条件增量；`_native_admission_state` 的旧匿名tuple及散落整dict比较，改为唯一typed binding；禁止新旧任一通过放行 | 同一响应连续合法工具、并发外来状态、取消晚到、真实换源/确认恢复、旧plan测量和cold读取成对见证；无未迁移消费者 |
| D2-D 逐族产品封存 | 在原receipt.product_ref内扩族；先提供每族原重算守卫→封存校验/fresh边界的逐项替代 | 仅删除已证明可由封存＋fresh等价承担的该族读取重算；原数学算法及独立oracle保留；历史未封存记录保明确旧reader | 结果被改并同步改detail SHA、产品文件/回执改动、源/父源/单位/权限/实现变化仍拒绝；合法冷读/当前重用与历史AA分别通过 |

D2-D不得以扩大 `SEALABLE_TOOLS` 一行完成。若篡改威胁可同时重写receipt、product_ref及其所有SHA，而新的封存结构无法像原重新计算一样识别，该守卫尚无替代：保留该族原计算，不能将SHA等式冒称等价证明。是否调整威胁边界属于必须讨论的实质变化。

原函数有未迁移族/历史版本消费者时，不整段删除；通过明确格式/owner选择唯一分支。历史只读适配可以保留，不能作为新写入的隐式fallback。最终调用关系须能证明当前新写路径不再走旧在线决定权，不以文件拆分/改名算退役。

## 7. 用户链与最低见证：复用原文，不新增场景配方

原文和候选定位见[本轮完整原文分析](2026-11-04-convergence-root-cause-review.md#3-沿真实操作顺序重放原文)及[原文链索引](../../artifacts/convergence-review-20261104-r1/original-chain-index.json)。D2验证必须沿原请求/数据/执行/结果/发布链，不按现有返回造oracle。

- **M01 q3**：12行、amount每行10；原describe/preview真实结果12/120。D2要求执行、封存、读取、任务与AA消费保持这些原值，且“有产品”不能代“已选择发表”。原漏选产品不由D2自动全选修复。只改读取包时复用真实原terminal作为对照，不把原partial改称通过。
- **M02**：七点0.55/0.42/0.31/0.24/0.18/0.13/0.10、三族、D30与未验证边界。方法/单位/scale属于原产品合同；`fraction`工具参数不是用户尺度确认。D2不处理文件标签误拒，该问题由D1负责；更快交付同一错误不能签本问可用。
- **M03**：六源10→11至60→66，原问48产品含42claim与6图，以及“好的，继续。”短问。同次共享产品证明须保每源/每图真实身份和原长问/当前短问区别；新增回执不能借用前一次快照。原首问成功AA、短问失败AA分别保留。

每个共享读取守卫只留有区分力的有限见证，不为每个算法复制HTTP尾段。涉及snapshot/commit/cold消费者的包复测同一代表会话尾段；纯内部重复读取包先用公开消费者/原件挑战证明等价，再承接身份未变的尾段。测试专项维护覆盖替换映射，本文不新建测试总矩阵或runner。

## 8. 已授权可执行与必须先讨论的边界

| 可在当前内部重构授权内执行 | 必须先形成具体取舍并讨论 |
| --- | --- |
| 先承接A已有同次机制；必要性证明后原owner内去重、原fresh结束校验、局部错误保真与显式传参；不变调用层/权限/范围/预算 | 跨Provider等待、跨工具/快照/发布/提交的正向证明复用；弱化fresh或C11 |
| B的同快照目录/投影复用，保持产品所有者和既有完成语义 | 默认全选产品、从结果倒推必要义务、让task completed代表用户answered |
| C在完整消费者与旧记录恢复方案可构造后，实施内部版本类型迁移及无语义变化的序列化升级 | 无法保留旧会话原行为而拟只读/失效/丢字段，或真正改变确认复用、权限、方法和历史可见性 |
| D按原威胁边界逐族提供等价证据后内部替换；只使用receipt.product_ref | 仅以可一起重写的SHA替代原重算的数值真实性守卫，或改变可被攻击/篡改的边界 |

设计无法证明等价时，先报告具体缺失保护及备选，不泛化为“全部重构要重新授权”。本设计也不批准额外审核、自动重试、Provider长批、扩大数据目的地或改变D1的自由文字政策。

当前明确未证项是：现有同次scope之外的剩余重复量和实际节省；所有族取消重算的等价篡改保护；R/E新持久合同的全消费者切换及旧记录恢复。它们不应被本文的接口设计或静态导航冒称完成。N1已交付的是首包可审阅的边界、原owner、退出与失败条件；执行时先用现有证据承接，不为源码修改硬选一个局部性能补丁。

## 9. 本次读取身份

以下是本次设计核读文件的SHA256，不是整个工作区冻结或新验证候选。其他线程可能继续有已授权修改，执行前重新核当前文件所有权与完整候选。

| 文件（均在 `src/data_agent`） | SHA256 |
| --- | --- |
| `agent/publication/products.py` | `48897a8318a2d06ec80b5b80c0340420519d6763a1e2ac1d96446a05ddd27122` |
| `agent/artifact_refs.py` | `1191800ed8436cbe59e2059c00a41c2d710498447df9fd9cfed4bb851b37c3d3` |
| `agent/publication/facts.py` | `2043e0285655d2db81c9249b12a70f61ddf5c72aea15391d9ae686eaa9898e97` |
| `agent/publication/turns.py` | `132e780a5a125f08a39f3664fe19106f42976afec27ae858ab9ff4bf402d7c56` |
| `agent/publication/runtime.py` | `8806772b18ab384a6c95f7c8a09aad699af2a9e6383b525c82b7ccbd47ffbb9e` |
| `agent/analysis_state.py` | `0616b6bda291a5722c05fefd6c5da5f88cfd9a0929127618f2f4b50b0dab10f9` |
| `session/task_manager.py` | `d1068279ad5ed8a2a92e4d8e651bb9cbcd587a58f8218ecb348aba98bf374060` |
