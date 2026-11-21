# 三类阻塞集中裁决方案

2026-10-29。**待讨论确认，未实施。** 本次仅读封存原件/冻结代码与整理文档；未导入或调用项目、collect、运行测试、修改源码/测试/配置。执行状态仍只见唯一计划。

## 结论与证据等级

上批17节点13P/4F、164.30秒的结果及所有历史次数保持。四失败对应三责任簇，不是四个独立根因。原180需求/77能力保留，不重盘257项或重跑2047。

1. **Window为已动态确认的作者歧义。** 全表20和末6天30均是合法公开产品；原Reviewer只按工具/别名/指标要求唯一。旧stale门已跨，实际仅渲染30，新AA审核不可用、原root partial/style failed，cold/export仍未达。
2. **filter有两处串联的生产合同冲突。** task2/plan的ID、SHA、step、交付及requirement IDs在封存值中相等；原root文本/来源身份亦相等，但业务root仅有parent身份，步骤实际输入是child。TaskManager用业务root身份匹配child步骤，构成明确静态阻断。进一步发现：仅让task2完成仍不够，原resolver在tasks终态后取输入交集，original∩native_child为空，必要范围卡仍按原raw范围拒绝。不能承诺“补一个完成hook就好”。这些是封存值与代码的充分推导；当时scope对象和projection返回未抓取，不能补写成动态trace。
3. **partial有选择前目录资格循环。** AA/结果/四类元数据原件均在且SHA匹配；actual canonical只剩operation，main尚未调用。prompt和Frame.answer_baseline均在准确基线关联之前fresh重建；元数据资格却依赖本turn已选择业务。后续accept_rewrite才关联原roots。仅挪prompt一处不足。实际hydrate/all_gaps返回未保存，具体过滤reason保持静态归因；首缺rows也是按原循环顺序推导，不能假称捕获异常path。

归因原件：artifacts/product-view-implementation-20261029-r1下production-run01-diagnosis.json、witness-run01-qualification-diagnosis.json、independent-qualified-targets-run01.json及independent-run01-diagnosis-consistency.json。本次新增分析放在artifacts/three-blocker-adjudication-20261029-r1。

## 最小整改责任

| 责任 | 建议修改 | 保留边界与验收 |
| --- | --- | --- |
| Window测试审核作者 | 原Reviewer按独立冻结的公开窗口参数/subject及part.support_refs消歧，再核值；WindowReviewer不再删全表claim后审核 | 不按30挑事实、不隐藏20、不用first/latest；保原41断言。顺序交换仍正确，错值/错窗/缺support/同scope重复均拒绝 |
| 执行步骤消费者 | TaskManager._task_delivery_projection区分步骤交付与业务必要交付。步骤身份必须来自实际已核plan/step/receipt输入绑定及同源当前性，不能直接把当前workspace身份当原expected | 不改业务必要范围、不手动完成task、不更换单例；真实child步骤闭合，错plan/step/源版、缺真实交付或原partial/gap不闭合；执行结束不代专业任务完成 |
| 必要范围卡所有者 | 明确卡仅核身份元数据的许可合同；创建、响应、currentness、resume与持久choice replay分别承接 | 不改execution/synthesis原raw读取范围，不把交集改并集，不以旧成功或business标签单独授权；原v1/v2/权限拒绝保持 |
| baseline目录与准确选择所有者 | 两阶段expected/fresh：选择前封存历史期望；准确选择后才以有界原owner关联通过原元数据门fresh重建，完整比较后提交原root/style | AA只提供期望，不能充fresh事实；不默认active/allowners，不加continue，不删rows/table支持项；原publish/commit/current/resume继续独立fresh |
| 故障观察者 | 在实际拒绝点保kind/ref、实际scope/owner、同次collect gaps、已构建对象；未构建明确标记 | 不重跑投影补日志，不改变首错；诊断失败只作为次要错误，不添账本 |

拟生产范围为task_manager.py、publication/requirements.py、confirmation/runtime.py、publication/runtime.py、publication/turns.py、artifact_refs.py六个所有者；最后一个承接context-local metadata selector及原C11证明anchor。精确消费者调用点见分析JSON。native算法、facts原件reader、通用matcher/deliveries、Service/renderer及execution_scope的原raw交集不改。实际必须超出这些所有者时先报具体差异，不自动扩包。

## 两项必须确认的合同

### A. 必要范围卡的元数据许可

推荐只讨论一个窄分支：真实当前计划有非空stage tasks，所需事实步骤由真实交付证明闭合、resolver真实进入synthesis，本canonical已选准确业务，原来源/版本/ACL及原读取回执仍可核时，允许record-only必要范围卡核该业务具名来源的身份元数据。失败、跳过、取消及空任务集合本身不授权。

这是**卡元数据许可的明确裁决点**，不能称为纯完成状态修复。现有test_scope_card_cannot_authorize_after_relevant_identity_changes[read_permission]要求撤去scope读取许可后拒绝，新方案必须继续拒绝。建议在原卡binding中区分新增authority证明，绑定原请求/业务/source版本、实际准入依据及可撤销权限；不增加独立存储或确认次数。旧卡无新证明走原规则，不自动升级。

创建与响应时必须核当前证明及原scope/权限变化；resolved choice的历史replay核原真实选择及当时完整授权，不能用后续plan/phase改写历史。后续实际执行、换源或发布仍各自核当前权限/源版，不借历史choice授raw权。本次具名来源的原C14动作授权及现行ACL/元数据许可必须可核，不能仅凭旧读取回执跨请求授信。若现有所有者不能给出独立可撤销的元数据权限证明，维持拒绝，不用businessowner标签补造。

不批准该合同的保守出口：保持父卡拒绝，明确双基线正控未闭合，不能以TaskManager修复代签。

### B. 精确基线选择与fresh核验的先后

推荐选择前仅从真实登记引用、canonical正文、原AA原字节/SHA与合法subject形成**sealed expected manifest**；历史候选不声称已获本次当前读取资格。普通current产品仍用原catalog。不要把历史候选flat合并为当前事实。

准确source_answer选择后，先核Frame、实际offered slot、注册引用/正文及原active source roots。以context-local的只读selector关联这些确切roots，使原selected-business元数据所有者逐次核原来源/回执/权限；不暂改共享Loop字段，不改AnalysisState、WorkspaceScope或active business。原owner已撤回/不可核或未知/失配仍拒绝；非当前active-business游标不等于inactive，既有五计划中最早答案的准确复用必须保留。selector绑定session/request/AA/源版，其他请求不能继承。

在该有界作用域fresh重建全部rendered与support产品，并与sealed完整对象/摘要比较。C11读证明必须finish/close后退出selector，anchor包含准确选择身份，不允许cache逃逸。未知/缺件/篡改不fallback另一AA。

fresh成功后才在staged requirements副本用原update_requirements逻辑生成root/style变更，二次校验Frame及规范revision后，沿唯一state写入所有者一次应用/原save，可复用现有atomic_files写入/回滚能力；不能称已有accept事务，亦不另建通用事务框架或crash journal。**accept_rewrite当前并无可假定的原rollback事务。** 实施准入须证明原写入同步/CAS覆盖并发；不能证明时先提交精确同步补充设计，不用临时共享字段或事后盲回滚。持久化未知结果停止并核原件，不自动重试。

这两阶段及selector是待确认的资格顺序合同，不是性能减读许可；不减少选择后的原fresh门、方法/权限证明或调用预算。

## 有限复测与证据承接

精确提案清单见artifacts/three-blocker-adjudication-20261029-r1/proposed-selection23.json（15个已运行原节点、6个静态绑定、2个未实现新节点，均非本轮运行分母）。拟以原17中实际受影响的15节点为基础：原4失败、7个filter/source-fresh（步骤闭合改变后续scope）、2个普通rewrite、1个export-effect rewrite及E02五计划最早答案准确复用（均触及基线选择重排）。原E09 tamper/missing两个首次发布控制按“无新selector、原步骤身份等价、commit/历史出口门未改”的实际路径依据承接；若最终diff破坏依据，先具名报失效，不能默认全17或整个文件重跑。

增加六个便宜原保护绑定，名称按当前AST静核，尚未collect：

- test_necessary_scope.py::test_scope_card_cannot_authorize_after_relevant_identity_changes的source_version/read_permission两绑定；
- 同文件test_confirmed_result_cannot_borrow_same_source_product_from_other_business；
- 同文件test_current_root_scope_before_business_does_not_grant_execution_or_borrow_old_owner的prior_business=True、direct/registry两绑定；
- test_stage3c0b_execution_scope.py::test_dataset_guard_blocks_synthesis_from_raw_dataset。

拟再增加两个本地无参数资格见证：步骤身份/完成防误认，以及新增卡metadata authority创建—响应—撤权/currentness。正反变体只围绕该合同，不复制HTTP全链。拟范围合计23个绑定（15原影响节点＋6原廉价保护＋2新节点），这是待确认清单而非运行分母；批准后必须精确绑定/收集，名字不符只核名，不补成参数笛卡尔或扩文件族。

Window作者敏感性嵌入原节点；原两个filter见证必须从真实步骤闭合与父卡开始，正常走两基线选择、旧字段兼容和6类late故障；partial必须完整走真实partial—纯改写—未覆盖N分支，不能靠scope外raw状态代签。新card正控须在同一个真实空交集synthesis阶段实际证明raw仍被拒绝。准确选择的隔离资格嵌入原partial改写阶段及原6故障node，不新增节点：实际观察selector进入、C11 finish/close、finally reset；source/producer故障至少真正到已选作用域内拒绝，另一Context/请求不可见；失败无选择造成的root/style/revision残留或可消费proof，预算消耗与失败审计不回滚；普通submit不能引用未选sealed产品。如果全在更早守卫拒绝，则隔离目标NOT_REACHED，不签通过。实施前须冻结这些到达点/oracle，不加故障类型或模型轮次。

原180/77固定索引、C26、原51/10及本批13P只按同来源/输入/方法/oracle/实现路径适用范围承接。保所有原FAIL、未知原值、原AA/任务/卡/结果原字节，未达项不删，不拼批签完整Window。无全量、Provider或浏览器批。

## 验收与止损

确认后成套实现源码、全部消费者、持久reader/currentness及观察者，再停编冻结一次有限批；普通失败继续安全独立项，依赖未达保BLOCKED。不得按小切片反复23→17→31文件扩跑。

完成须同时证明：正确范围作者有正反敏感性；真实child步骤不借业务root错误身份且可正常完成；父卡metadata许可与raw禁止并存、撤权/跨业务拒绝；精确选择前不授当前事实权、选择后全对象fresh及原权限成立；partial/None/限制不升级且N分支真正到达；全部失败与原件、分母、进程闭合及独审齐全。任何关键目标未达，即使pytest绿也不签包。

历史次数不清零。任一新失败只保全/归因/独审，不自动下一候选；新权限/兼容取舍、同步/CAS无法证明、范围外文件、需要增加确认/模型/预算、改变raw范围或删除原事实/断言时停止讨论。整体测试资格、后续G3/G4/H/S5仍按唯一计划分别签收，本方案通过不自动恢复暂停批次。
