# Q17-PERSIST 会话持久化执行规格

2026-12-04（上海）。**用户已确认按本规格实施，在 Q17-DELIVERY 本地验收后直接接续。** 本稿细化[唯一计划 §7.6.2 与持久化执行说明](../plans/2026-11-04-requirements-convergence-plan.md#q17-session-persistence)、[附录 B.2](../plans/2026-11-04-requirements-convergence-plan.md#b2-读写解耦及全部保存消费者p1-0613p4-081014p5-11162024)及[阶段设计 §5](2026-12-03-analysis-delivery-stage-design.md#5-原子公开准确冷读与各端呈现)。产品与权限边界取[核心设计 §8.4](2026-11-18-n2c-core-delivery-improvement-design.md#84-会话持久化与原件归属)、[发布 PRD](../../product/trusted-answer-publication-requirements.md)和[多轮 PRD](../../product/2026-11-11-context-and-multiturn-requirements.md)。进度与完成状态由唯一计划维护。

## 1. 目标和当前证据

给定同一会话、原请求和当前执行尝试，正式提交使唯一的 `reply_id`、`answer_id` 及终态同时可读。正式正文、原件及可用部分在 SSE、刷新、冷进程、证据与文件读取和非 HTTP 入口保持同一身份。旧答和完整工具对可准确取回，按需读取，压缩不改规范事实。退出旧的公开决定权和重复写入是本包的交付条件。

[Q17-DELIVERY](2026-12-03-analysis-delivery-stage-design.md#q17-delivery-execution)先完成普通提交和止损的共用结算，沿现有正式提交接口核实现。Q17-PERSIST 随后迁移会话事务、运行归属和读面，消费已结算的正式答复、原问状态与停止原因。若 DELIVERY 的实测链路缺少必要存储能力，由本包属主提前交付该项最终接口。

| 已核现场 | 可据此判断的范围 |
| --- | --- |
| 原阶段 A 在各历史候选上已取得部分交付、图及 Flash 的局部 HTTP／Edge 冷读见证。后续反例推翻了旧出口判断。 | 复用[执行归档与原件](../../audit/2026-12-01-plan-section7-execution-history.md#q17-交付范围合并与后续边界2026-12-04)。本包迁移后重验受影响的接线和原断言，以最终候选的实际观察签收。 |
| [SQLite 层](../../../src/data_agent/session/history_store.py)已有 `sessions`、按 ordinal 排序的 `messages`、当前 `runs`、另存的 `model_context`。[正式提交](../../../src/data_agent/session/history.py#L864)先保原件，通过 `replace_history` 写变更位置后的消息行，SQLite 已可同事务写完成状态。 | 重用真实提交和事务。现有硬退出见证在调用 `save_session` 之前及 Web 结算之前，前者尚未进入 SQLite COMMIT 前的最后位置。 |
| 仓库 `sessions/` 当前无规范库文件。共 322 个子目录，其中 290 个有 `meta.json`，290 个有 `conversation.json`，无 `conversation.jsonl`。既有本地隔离运行已有 SQLite 与故障回放证据。 | 接收历史 archive 的分母以实际配置根上的只读迁移盘点为准。目录数量和本地隔离库各自记录。 |
| [Web `_feed_events`](../../../src/data_agent/web/blueprints/chat.py#L36)在终结时改消息、直接 `_auto_save`、从两个位置判定是否已提交。发布通过 `_web_publication_attempt` 才附当前尝试。CLI 分支从 Web 私有读路径判断忙态。 | 这些入口有实际决定权。仅移动模块或仅核 Web 正常成功不足以闭合。 |
| 规范行的已接受正文已改存引用，但 `load_canonical_history` 对 SQLite 行逐条读取答复原件以重算摘要。`analysis_state.accepted_answers` 和 `artifacts.json` 还保存答复引用，模型读者与文件保护仍读取分析状态。 | 冷读、继续派发和下载须跟踪真正使用的规范引用。提交前原件即便存在，也只能作为未公开数据。 |

## 2. 改动点与切换顺序

| 顺序 | 现行入口与直接读者 | 承接接口与本包出口 |
| --- | --- | --- |
| P1 规范记录与旧档 | `history.save_session`、`load_session`、`load_canonical_history`、`list_sessions`、`ensure_native_session_identity`。读者含 `project_manager`、`AgentManager`、Loop 恢复、Web sessions／commands 与 CLI `/history`、`/resume`、标签。 `migration.py` 现有审计主要核来源和文件身份。 | `history_store` 继续拥有规范记录和增量事务，`history` 提供规范位置与有界读面，旧档导入集中到会话属主，迁移审计加入消息／答复核对。 |
| P2 运行属主 | `web/run_state.py` 的 `RunStates`、OS 锁、`read_durable_run`、停止／孤儿恢复。`AgentManager`、chat／resume／interrupt、sessions／commands、CLI 分支和压缩依赖这些规则。 | 会话运行属主持有同一 SQLite 运行行、锁、CAS 与状态处理。Web、CLI、SDK 的正常、回退和早退路径都以同一属主登记、阻止重入并结算。 |
| P3 终结与正式提交 | Loop 的同步／结构化／流式与恢复入口、`publication.runtime`、`history.commit_accepted_answer`、Web `finish.settle`。现行 `_auto_save` 还负责请求过程、分析状态和实际空 workspace 的首次落盘。 | 发布负责审核后组成、原问完成度与缺项。Loop 的终结职责统一确定运行终态，会话事务按显式运行身份持久化正式引用、已结算的原问状态和运行状态，Web 消费公开事件与持久结果。 |
| P4 准确读回与访问 | `public_messages` 的 `read_accepted_reply`／`accepted_reply_evidence`／`accepted_artifacts`，`accepted_answers`、`history_origins`、`answer_source`、`continuation_view`、`snapshots`，Web `reply_presentation` 与 artifacts 蓝图。 | 正式答复查找只以已提交消息中的引用为准。现有正式访问判定同时供公开正文、证据、实际文件字节和续问使用，Web 转译 HTTP 和呈现。 |
| P5 压缩、分支与撤权 | `load/save_model_context`、`compact_model_context`、`branch_session`、`delete_session`、`revoke_dataset_version`、CLI `/rewind` 与 Web 对应路由。 | 在现有分支事务固定父历史及选轮位置。保仍获授权的原件，断开父活状态。来源属主保持独立撤权，所有读面消费同一来源失效结论。 |

实施从 P1 的归档样本和 P2／P3 的省钱卡首链开始，随后补齐 P4／P5 和全部见证。每个属主切换同步迁其正常、回退、历史和测试消费者。跨包使用此处定义的运行终态和正式访问接口。图和 CSV 按原格式及字节身份交付，链接构造、呈现和其余原问交付职责沿 Q17-DELIVERY。

## 3. 运行、身份和短事务

1. **接收。** 会话运行属主在现有跨进程会话锁内检查删除、运行、取消与未知状态。保留 `turn_id` 作为传给客户端停止命令的物理尝试身份，以原规范用户消息的 `request_id` 作为业务请求身份。初次执行和确认恢复可拥有不同 `turn_id`，恢复继承同一原 `request_id`、卡的对象版本及原预算。`AgentLoop.run_turn`、`run_turn_structured`、`stream_turn`、`resume_turn`、`resume_turn_streaming` 共享该规则。已有在途请求所有者在进入 Loop 前获取身份时显式传入，Loop 直接入口自行登记一次。先取得执行所有权再准备中断、恢复 workspace 和执行副作用。早退或生成器关闭由同一属主结算。
2. **请求重试。** 普通 Web 同一发送的重试拟复用稳定的客户端请求键，经宿主绑定会话、规范原问、附件票据与初始输入摘要。SDK 的显式重试沿同一合同；未声明重试的独立调用仍建立新原请求，不能凭相同文本合并。键进入现有规范请求记录及必要的运行登记，派发前已可辨认。在已分配会话上，相同键和内容若已完成，读原 `reply_id`、`answer_id` 和当前仍可访问的组成，技术重试新增模型、审核、工具、正式消息和文件引用均为零；正在执行拒绝另起尝试，身份相同但输入不符拒绝，未知效果从已有卡与回执确认后才可恢复。初次发送失联且未取得会话 ID 的客户端用同一键定位已分配的会话，局部失败不能借再次发送另建会话冒充恢复。确认证据和重复答卡使用现有确认 ID、`expected_version`、`idempotency_key` 和一次作用合同。保留过期、跳过、取消、错选项和已应用后失联的差异。
3. **保存原件。** 沿 `publication.runtime` 的现有真版本、读权、取消、审核及产物核验，经 `commit_accepted_answer` 固化唯一 `AcceptedAnswer`，保文件相对路径和 SHA-256、`content_sha256`、`snapshot_digest`。必要的证据、确认和文件已经在原属主保存并读回。构造正式引用和公开状态前继续使用现有来源／运行锁及比较。长文件 IO、候选生成、审核、渲染和分析算法在短事务之外。
4. **公开。** `history_store` 的 `BEGIN IMMEDIATE` 在同一事务比较 `(session_id, history_revision, history_sha256)` 和当前 `(turn_id, request_id, status)`。旧、已取消、已替换或删除的所有者无法结束新尝试。写本轮的必要消息差量、唯一已验证的正式引用、修订／摘要及当前 `runs` 终态。每个正式提交身份只向其规范位置写一次。相同提交指向已存在且匹配的 `reply_id` 与原件摘要时沿已存结果返回，身份一致而原件不同则拒绝。发布已结算的原问状态与引用同事务可见，运行停止原因按同次提交保存。失败、取消、预算耗尽和待答由现有终结路径保存准确状态及必要说明；内部诊断保留原归属。D12 有限交付沿交付包的共用结算。
5. **通知。** SQLite COMMIT 成功后才发正式 `turn_end` 或返回正式结果。提交前清理限本尝试未被引用的临时写入。提交后的错误按已提交引用恢复，任何通知失败或异常处理都不得回滚正式原件。SSE 的阶段进度与必要确认继续按已批准边界可见。CLI 同步正文、SDK 结构化结果和 Web live／refresh 选择同一 `reply_id`。Web 落地失败或取消文案取核心已结算的公开记录。迟到通知不反向保存或改写历史。读 `run-state` 时，失去 OS 所有权且仍未终结的运行按现有 CAS 恢复为 `unknown`，后到的旧执行不能覆盖新状态。

## 4. 真故障位置与同轮样例

使用[省钱卡原会话](../../../sessions/e0175d7bba5c/conversation.json)及[原正式答复](../../../sessions/e0175d7bba5c/analyses/answer_f3a34ab84955f996a5d3fa4a.json)对照原问及原件身份。执行样例沿 `test_savings_card_income_scope_uses_original_file_and_actual_confirmation` 的同份 Excel、售价口径卡及实际回执。下列 `R` 指这一条规范原请求，`A` 指答卡后的物理尝试，`P` 指其由实际运行产生的正式回复与原件。独立新进程核同一运行所得身份与摘要，各故障使用自己的隔离目录。

| 注入位置或后续操作 | 要观察的真实结果 |
| --- | --- |
| 原件落盘前磁盘错误／真正硬中断 | `P` 未公开，旧答、已收卡和可独立核对的原回执保持。失败准确结算，硬退出失去所有权后如实显示未知。后继独立请求可正常完成。 |
| 原答和必要文件已读回，差量消息及运行 UPDATE 已提交给 SQLite 连接，**实际 COMMIT 之前**硬退出 | 新进程读同库，`R` 的正式引用条数为 0，终态未报告 `P`，原文件可能作为未公开原件留下。历史、证据、文件接口和继续拟派发都不会采用 `P`。记录实际注入进程退出值及 SQLite 检查结果。 |
| **实际 COMMIT 返回后**，尚未进入任何正式通知或运行尾部写入时硬退出 | 新进程的规范引用数为 1，运行状态、答复、文件和所选图的位置指向 `P`；SQLite 行、原字节及 `answer_sha256` 相符。刷新、重启及重复请求／重复卡沿同一身份，保存计数和回执数不增。 |
| 正式提交前抢先取消、另一进程占有，或旧尝试迟到 | 比对当前行、实际 OS 所有权和规范版本，旧 `A` 不能写回；已有已提交结果在通知竞争中保持。补充独立后继正常成功与 Windows 真实写锁对照。 |
| 分支继承 `P` 后删父、再撤/删其某一来源 | 父会话普通读取关闭，子保同一 `P` 和仍授权正文／回执／文件。准确撤权后原件摘要和答复身份保持，现行访问投影收回相依部分并给出缺口，独立部分仍能冷读和下载。 |

扩展 `test_savings_card_cold_run_and_reply_agree_after_process_interruption` 的现有子进程和真实 HTTP 路线，把前一注入从 `save_session` 调用前移到 SQLite BEGIN 后、实际 COMMIT 之前。后一注入观测真实 COMMIT 返回与通知顺序，保留原故障及原非空业务断言。比较 `runs` 的请求、尝试及完成态，规范正式行的 `ordinal`、`reply_id`、`answer_ref`，以及所选产物对应的原 `receipt_id`、来源版本和文件 SHA-256。用 `test_commit_retention_boundaries.py`、`test_actual_http_sse_terminal_agrees_with_accepted_body_and_durable_run`、`test_run_state_heal.py` 和 `test_atomic_receipt_replacement.py` 的写失败、重复、跨执行者、迟到 SSE 及 Windows 写锁反例交叉验证。注入留在测试调用侧。

## 5. 冷读、旧档与存留原件

1. **规范读取。** SQLite 已迁行读取顺序、规范位置、运行身份和引用时直接取已提交记录。回复正文和证据按所用 `reply_id` 核对应原件的文件／正文摘要与 owner；列表、运行状态、分支边界定位和本轮无关历史不逐一展开原件。需消费的坏原件报该回复缺口，保独立回复及会话可读。留存原规范摘要及确认指向的实际片段语义，`model_context` 仅另存摘要、覆盖范围和 CAS 基线。冷热对照记录消息／完整工具对顺序、修订前后摘要、已读答复与回执计数、实际拟派发和算法调用计数。准确读回或纯改写保持原值、方法、单位、时间窗、证据等级，原算式与工具重算次数为零。
2. **旧档接收。** 在现有迁移审计报告按配置根枚举规范记录、可导入旧档、缺损旧档及忙态。旧顺序按原 JSON 后追加真实 JSONL 的契约读取，逐条比消息角色、原问及修订、完整工具对、回执、答复身份与原件摘要。现有 `meta.json`、JSON／JSONL、`run_state.json` 原字节保留。对没有可证正式引用的历史答复保原档可读身份，导入过程不构造 `AcceptedAnswer`。已损坏或失败的导入列具体会话及原因，保其它可验证历史，禁止以备份、旧 JSON 运行状态或缺件原答取得新执行权。只读审计应做在真实配置根，写入与故障先在可还原的隔离副本验证。经现有安全写入入口的单会话接收以原档摘要和 SQLite 建立状态为幂等边界。已迁会话的一般读取即使旧档缺件也只认 SQLite 及当前原件；未迁旧档集中读取，禁止恢复双写、反复追加合并或退休的历史执行协议。
3. **分支。** Web `/api/sessions/<id>/branch` 和 CLI `/rewind` 与 `/branch` 入口共享已有忙态规则和会话锁。用同一父规范快照取得 `parent_id`、父 revision/SHA-256、选定原问轮次和继承前缀的消息数与摘要，事务写子会话分支位置及必要继承引用，核父未删除或漂移。保原题下一轮预填、确认归属、完整工具对、继承答复及原 owner。运行、未决卡、临时许可和效果仍归原会话。先核分支落盘后删父、再核删父先发生及双分支祖先对照。父墓碑与仍被可访问子答引用的原件继续使用现有保留职责。
4. **撤权及实际下载。** `DELETE /api/sessions/<id>/datasets/<name>` 和 `POST .../revoke` 由现有来源版本属主按准确版本和血缘记录。公开校验从已提交的本地或继承答复解析原 owner、来源及文件摘要；读 `GET /api/sessions/<id>`、`.../replies/<reply_id>/evidence`、`/api/artifacts/<id>`、`/api/files/<path>` 与 SSE 动态检验，续问实际拟派发只取当前可用证据。浏览器与非 HTTP 读面用同一原件授权及字节核验；独立正式产物、仍有效的旧版本和独立计算保留。旧浏览器链接返回拒绝，下载对照实测有权字节及 SHA。损坏或撤权后的投影保原引用且显示具名缺口，避免向 SSE、文件和模型分别交付互相矛盾的事实。

## 6. 同包退出

- `web/run_state.py` 的执行状态权威归会话运行属主，直接切换 `AgentManager`、chat、sessions／commands、CLI 分支及受影响测试，移除旧模块接线及 `loop._web_publication_attempt`、`loop._web_interrupt_prepared`。Web `finish.settle` 的直接消息追加、`_auto_save`、以分析状态猜最后答复的路径同包退出。核心结果消费到 SSE 和历史端。
- 移除 `analysis_state.accepted_answers` 和 `artifacts.json` 在正式可见性上的独立权威。直接迁移 `history_origins`、`answer_source`、`continuation_view`、`snapshots`、`answer_quality`、`is_answer_original` 调用者与文件保护；仅从已提交规范行派生索引。原件所有者及不可被工具随意覆盖的约束保持。现行持久历史字段留旧档数据。
- 按 B.2 拆清 `_auto_save` 的状态变化责任：Loop 的请求、卡、工具、轮次终结、`retain_verified_results` 的真实状态继续必要增量保存。`AgentManager._create_locked` 和 `cmd_project` 以真实创建／切换写 namespace；纯快照、来源读取和状态读取没有写入或建目录副作用。逐项核 `_save`、直接保存、两份 JSON、规范历史全量序列化／合并及失真观察器的存活接线。真实输入／派生数据、原签收答复和文件字节的写者照原事务。

## 7. 具名验收与证据上限

| 原链与独立通过条件 | 现有入口与须采的证据 |
| --- | --- |
| 省钱卡首链。保原 Excel、有效售价／实收口径、已给口径直接计算和原单位限制。售价示例 2502；缺实收数据的对照保已知事实及明确缺口。 | `tests/test_savings_card_open_analysis.py`、`tests/test_stage_a_public_gaps.py`、`test_q17_publication_delivery.py`。正式 `/api/chat`、卡恢复、三处进程中断、最新运行和冷读身份，实际 Edge 刷新及分支继承的图或数据下载。 |
| M03 原六源及“好的，继续。”。每源为 `10i→11i`、各增 10%、每日 1 条。保持六个图、来源版本及最后有效的禁图／允许。 | `test_m03_per_source_chart_directive_and_rejection_through_http`、`test_original_b03_six_sources_real_compaction_cold_followup_and_exact_evidence`。同会话压缩前后、实际 Edge 刷新及逐图读取。在真实父／子链删父后核继承；另作真实删一源／撤权，核五个独立来源及旧地址拒绝，具名观察文件字节。 |
| M04 原竞争假设及换版。v1 原问及正式结论先存在，v2 源和真实检验另绑；失效限依赖该版的假设和证据。 | `test_original_m04_two_prompts_use_native_fixture_and_rebind_hypothesis_source`、`test_current_original_m04_missing_source_transition_is_independently_refused`。留原请求、两个 source version、独立对照、HTTP 刷新及冷启动拟派发；前序失败记录依赖阻断。 |
| M05 原六次表达中的准确改写。指定首次正式答复，保 12 条、120、未知单位及原范围，保原方法、证据强度和零重算。另按现有原见证取回中位数 15、合计 180，对独立新问才执行新算法。 | `test_original_m05_all_five_rewrites_select_the_first_formal_answer`、`test_m05_actual_main_client_app_two_turns_preview_reuse_refresh_and_export`、`test_cli_cold_history_displays_same_saved_answer_and_rejects_altered_identity`，现有 SDK 测量节点。对照错答 ID、错版、坏原件与常量列无据升级，实际核传输与算法入口。 |
| M06 原成本卡与冷恢复。账面收入 110、两项成本 14 和 10、所选净收益 86。另保已给口径、缺列、错卡、重复／过期／取消、同版复用和新版重核。 | `test_original_m06_raw_proposal_and_real_formula_have_separate_dependencies`、`test_original_m06_five_questions_keep_three_real_confirmations_and_versioned_formula`、`test_actual_business_confirmation_resume_publishes_once_and_replay_does_not_execute`。核原卡、真实版本和一次效果，HTTP 及 Edge 同会话观察卡与正式答复，另以 Loop 的同步／流式恢复读同一结果。 |
| 共用历史与故障。规范消息和工具对准确，CLI 分支具真实忙态和冷读，独立坏答复可局部失败。 | `test_canonical_history_compaction.py`、`test_session_branch_semantics.py`、`test_session_restore_boundaries.py`、`test_run_state_heal.py`、`test_sse_publication_order.py`、`test_migration.py`。补只有事务 COMMIT 前后、已迁档强制失效对照及跨进程操作才可见的缺口。统计会话写入次数／字节、原件读取次数和冷读耗时，沿同一候选、同一动作比较。 |

按[验收操作规程](../../testing/acceptance-control-routes.md)使用现行回归 runner 和 Provider 禁用的浏览器服务。先核原输入与独立判据，再保具体事务位置、退出值、数据库与原件身份、刷新及下载层观察、CLI 实际动作和 SDK 真实帧。复用[原阶段 A 原件](../../audit/evidence/q17-stage-a/README.md)和 T1—T11 已有见证，历史结果按所属候选追溯。真实 Provider 依唯一计划和现行授权。Q19 的原冻结批、账本和运行继续由原操作端处理。

签收时逐项核短事务、唯一身份、旧档、分支、撤权及旧决定权退出。迁移后在最终接口上以同一候选联验 Q17-DELIVERY 的真实原问、浏览器刷新及下载、确认恢复和续问。浏览器实际 CSV、正文冷读或同轮身份还缺直接证据时，按实测说明局部通过并保未闭合条件。完成后在同一提交写回唯一计划 §7.6.2、相关 §7.5、队列镜像和执行归档，运行 `python scripts/testing/check_work_queue.py`，随队列交接。
