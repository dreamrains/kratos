# P4 消费者迁移审计（2026-11-07）

接管底座为 `93ada34b377a483d54377199b48905d7fa564523`，分支 `claude/n2-protocol-20261106`。本轮是 P4 局部实施检查点，**P4 尚未完成**。唯一当前状态及下一出口只维护实施计划 §7；本文件保存本轮原件、变更理由和证据适用范围。

## 原断言和消费者归属

写代码前保存了接管提交的 40 文件静态集合及完整原函数：`artifacts/p4-retirement-20261107-r1/consumer-assertions-before.json`，包含 nodeid、参数、输入、作者、原 assert/raises 及 SHA。文件内共有 768 个测试函数、4811 个 assert，包含未受本包影响的函数；这不是本轮测试分母或需求完成率。`consumer-owners.md` 逐文件登记原独有义务、独立 oracle 和当前 owner。初始索引原始字节保存在 `index-before.bin`。

本轮以下 15 个测试文件的历史服务导入退出；原数值、来源、方法、单位、权限、局部保留、恢复断言继续在当前发布服务上验证：

`test_answer_content_coverage.py`、`test_artifact_publication_contracts.py`、`test_basic_summary_binding.py`、`test_missing_dataset_host_claim.py`、`test_output_rendering_contracts.py`、`test_prior_described_result_binding.py`、`test_provenance_revision_only.py`、`test_publication_audit_view.py`、`test_publication_runtime_sessions.py`、`test_r2_measurement_confirmation.py`、`test_r3_aggregate_host_claims.py`、`test_r3_comparison_host_claims.py`、`test_s5_contract_convergence.py`、`test_trusted_publication_facts.py`、`test_trusted_publication_semantics.py`。

`support/m05_transport.py` 和 `support/publication_runtime.py` 的旧审核指令导入也已退出。合计 17 文件从原静态集合退出，当前仍有 23 文件命中旧模块/历史服务。该计数不签业务等价、职责全部退出或整包完成；其余支持分支与四历史模块仍保留。

## 实际职责迁移

- M05 传输和独立许可包装器使用实际 live 审核目的分流，审核与主调用分账。保留冻结输入的 12 条/120、三类开放内容、原许可、禁止重算、预览、改写、保存、刷新、冷读和导出断言。原审核者的来源选择/coverage 信封不再参与这些正常请求。
- 完整宿主对象、准确旧答基线、要求身份和 proof graph 的断言移到实际 `_evaluate_review` 边界；真实 SDK 请求仍只接收当前按段视图。没有为了旧测试向模型重新铺开完整旧答。
- `AuditClient` 只接收当前协议，删除其旧裁决分支。旧 `units`、model-selected `semantic_sources` 等错误挑战改为当前非法字段/槽挑战，原局部拒绝、相邻保留、幂等及一次调用断言保持。
- M02 作者改用实际 `review_live`。已确认尺度的 45 个百分点由主草案引用真实两点、通过现有 `percentage_point_change` 和 `percentage_points` 显示合同编译；未确认尺度、虚构成熟门槛仍拒绝。原七点、三族、D30、条件和公开生命周期断言未删除，原正常链仍有具名红灯。
- R4 的实际 live 视图已经压缩为数值与范围，不能把已删去的宿主观测 proof 重新交给审核者验证。两期 10/40/30、日均和范围在实际视图上核对；有效行数/日历日/有界常数关系的原断言在最终完整宿主产品上保留。两个原正常 HTTP 参数到达冷读/导出。
- 咨询作者明确响应 App 已存在的独立咨询探测请求，再进入原一次发布审核路径；没有改变咨询豁免政策或增加调用层。规则快照的一致性在实际宿主请求、主提示及接受对象上核对。

有一条局部保留正例的原“当前正确结果已保留。”没有回应其原问中的观察边界。作者补入明确的描述性限制，保留原句及坏邻段，原无 gap/answered/单次调用/幂等断言不放宽。M05 可选坏段的旧 model-unit 坐标形状则由真实宿主 part 身份、原提交全文 SHA、拒绝段未公开及原答字节未变承接，不伪造 `text_origin`。

## 宿主消费者缺口

本轮沿真实请求核实并修复了下列现有职责的缺口，均不新增模型回包字段或调用层：

1. 无正文义务的目的组与回包结算组失配；语义票一度使用原问自身作为支持。现在只消费该义务实际绑定的票，支持来自当前准入的真实产品，不以原问自证。
2. 某个 owner 没有正文时，另一 owner 的正文不能使它退出一次审核。派发门按实际 owner 核对；缺必要结果/效果仍不能借解释完成。
3. 结算守卫失败不能保留 accept，也不能继续计入 reviewed 的 seen 集合。现有 `test_n2_single_duty_binding.py` 增补有效/变更原范围正反例，要求失败为 unassessed 且不签 reviewed。
4. style/constraint 消费实际保留片段，不能把已拒可选片段重新作为支持。`gap` 附合法原文用于保留文字但不授予未决义务完成，承接原固定作者“局部有效、原义务仍缺”的独立裁决。

## 具名验证及限制

使用本工作树 `.venv/Scripts/python.exe` 和现有 `scripts/testing/run_regression.py quick`，每批独立目录和 31 项证据环境，Provider/MCP 禁用。中间批用于诊断；每批 collection/result/events/failure 与实际会话、回执、答复、导出原件保留，不拼为全量通过。最终冻结候选、精确 collection 与收据见同一证据目录的 freeze/封存清单。

具名开发观察包括：原九红灯 9F；`owner-scope-live` 17P；`final-style` 19P；`final-contracts` 43P；`final-render` 57P/1 OS symlink skip。`final-current-a` 的 4F、`final-current-b` 的 1F 与之前全部失败原文仍保留，其后针对职责的修正不清零历史。各批有重叠，不相加为新通过包。OS skip 是符号链接创建权限，不作业务成功，也不删除该反例。

受限命令通道的空 asyncio 循环未退出；完全相同命令在正常批准通道闭合。后续具名验证使用该通道。咨询 IndexError 的原 worker 调用栈只记录文件/行/函数，没有 locals 或密钥；原件证明其首偏离在测试作者解析咨询请求，不并入 M05 或宿主业务失败。

## 未闭合义务

- M02 两个原 HTTP 参数仍未签完整交付。原问被留作一个未决义务，包含 D1/D7/D30；当前按段职责绑定没有形成完整支持。合法数值已保留不等于原问已完成，不能靠统一 accept 或改变预期销项。
- 短续问首轮已到达有产品支持的审核；第二轮准确继承的旧 owner 与当前新根之间尚缺可消费支持。`business_answer_baselines` 是跨版本只读历史，不能填入产品清单来授当前事实或执行权。本轮没有这样修补；完整冷读/导出尾段仍未到达。
- 规则、普通说明/示例、引用纠错及密集原文的数字能力差异仍受原守卫约束。用户要求先审[具体设计](2026-11-07-p4-numeric-capability-design.md)，尚未实施合同扩展。
- diag19 在原路径、Git 路径历史及现有封存 ZIP 目录/已知会话成员中未恢复。另 diag16/diag20 依赖目录也缺失；diag20 原件节点实际报 FileNotFoundError，不能记业务失败。现有封存和 Git 检索记录保留，不造 fixture、不删除原用例。diag20 文件中另五个真实业务效果见证的首偏离是把 live 字典当旧列表读取，已转实际宿主请求并分别验证 owner/request/parameters/citation 守卫，不能混称全部为原件缺失。
- 其余旧消费者、支持分支、四模块、正常/回退/恢复/提交/冷读的整体旧决定权退出仍未签收。性能包、N2 原七问、N3/N4 未因这些局部通过自动开启。

本轮没有删除测试函数，也没有性能改动。测试删重节省、生产墙钟收益、整体性能证据均未取得；上列秒数仅是具名开发批耗时，不外推为整体提速，也不作为独立阶段门。
