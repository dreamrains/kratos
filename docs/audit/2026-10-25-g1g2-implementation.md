# 2026-10-25 G1/G2实施原件导航

当前顺序和退出只见[唯一计划](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md)。本文记录本轮实现与原件，不另立执行计划，不签阶段验收。

用户最新明确“增加自主子代理说明，而后开始实施”，已覆盖此前仅文档/新会话交接安排。当前继续D盘完整dirty/untracked候选；未暂存、提交或推送，Provider和远端MCP禁用。

## 身份与保全

- 本轮起点为`main / 883297dad3fb1197b403c558516f6d4a74162ecb`加完整dirty/untracked，并非仅HEAD。起点850文件逐SHA在[baseline](../../artifacts/trusted-answer-g1g2-20261025-r1/baseline.json)。新增字段反例后candidate02为851文件；文件数不代表能力完成率。
- 索引原始79274字节及SHA、原status、worktrees和全部具名修改前像保存在同批artifacts。candidate02预检逐字节核索引、无遗漏前像，见[preflight](../../artifacts/trusted-answer-g1g2-20261025-r1/candidate02-preflight.json)。`.env`只核SHA。
- 验证都由现有`run_regression.py`执行；同批`control.py`只保全身份、进程、日志及原件归档。原件ZIP成员逐SHA复核；中断批不补造JUnit，不覆盖原收据。

## 已写实现与当前限制

1. 必要范围生产、复用、冷读同用v2；统一绑定摘要和持久事件顺序。具名更替保兄弟、单位及公式，多子集更替原子验证，已选/未选依赖按真实原记录核定。
2. 生产者`input_fields`进入原生准入，在物理执行前核实际输入字段及原清洗SHA；字段确认继续使用原生命周期。当前正修低基数类型建议的用途边界，不能把任意读取都当作分类维度使用。
3. 不可核产品仅作同源非事实引用。原一次审核有效选择原结果missing后才可归缺证；可选产品、unassessed或成功辅助行数不能代必要结果。未增加模型审核层或运行账本。
4. 原确认、数值/引文终答、一次审核及浏览器M06作者夹具沿现合同迁移，原业务、数值和历史断言保留。当前[迁移AST导航](../../artifacts/trusted-answer-g1g2-20261025-r1/migration-integrity01.json)只比较本轮前像，9个变更测试文件无原测试函数删除，4个断言表达式重写均具名列出；它不证明执行通过。
5. 当前确认检查点的额外刷新会改变pre/guard/post故障序列。原件与源码表明七个custom reader没有进入新`input_fields`，缺口在本轮前像已存在；正在原确认/权限所有者修复，原计数、阻断及恢复断言不改。

## 本地原件与结论边界

| 批次 | 实际结果 | 证据与限制 |
| --- | --- | --- |
| scope-admission-red01 | 35节点，15通过/20失败 | [原收据](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/scope-admission-red01/receipt.json)；共享反例起点 |
| g1-shared-green01 | 178节点，173通过/5失败 | [原收据](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/g1-shared-green01/receipt.json)；五个无范围旧卡后已迁移，不能据此签全局G1 |
| g2-original-chains01 | 人工诊断结束，中断 | [原收据](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/g2-original-chains01/receipt.json)；1241.86秒，无完整JUnit；原失败和未到达项保留 |
| g1-shared02 / g2-original-chains02 | 两批均`0xC0000005`异常退出 | [G1](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/g1-shared02/receipt.json)、[G2](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/g2-original-chains02/receipt.json)；都在60秒原生栈采样触发时退出，无完整JUnit；不把此前PASSED拼成完整通过 |
| long-native-source03 | 1节点通过，pytest117.04秒 | [原收据](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/long-native-source03/receipt.json)；同候选关闭采样后的有界运行时对照，不替代原整文件 |
| long-f1-known30-03 | 人工结束诊断，中断 | [原收据](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/long-f1-known30-03/receipt.json)；580.73秒，已核10回执/0接受答案，栈在原信任原件hydrate路径；为处理已证独立权限缺口结束诊断，无新时限或失败判定，最终候选仍须完整重跑 |
| failure-owner-diagnostic03 | 14节点，2通过/12失败 | [原收据](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/failure-owner-diagnostic03/receipt.json)；七个权限顺序失败、五个留存正常例挂起，目录及sensitivity单例通过；只作归属诊断 |
| owner-counterexamples04 | 153个唯一节点，148通过/5失败，另1个重叠teardown error | [原收据](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/owner-counterexamples04/receipt.json)、[计数澄清](../../artifacts/trusted-answer-g1g2-20261025-r1/owner04-counts-clarification.json)；原权限、原F2及Q12通过；新有卡故障夹具误改只读dispatcher且teardown再次报错，三presence夹具误在当前scope读派生对象，跨秒目录反例实际失败。原收据计数器曾误减重叠error，保原件并追加澄清，未覆盖 |
| owner-counterexamples05 | 154节点全部通过 | [原收据](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/owner-counterexamples05/receipt.json)；同候选核原权限/F2/Q12、共享风险、class shadow前置读取及原目录篡改/提交与时间对照，不代G1/G2全局退出 |
| knowledge-owner05 | 118节点，117通过/1失败 | [原收据](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/knowledge-owner05/receipt.json)；真实索引变化/删除/拒绝/重试和原知识记忆行为通过，新增纯候选等价刷新独立RED |

两组并行验证使用相同候选、不同进程和31个互不重叠证据路径，见[隔离核验](../../artifacts/trusted-answer-g1g2-20261025-r1/checks02-isolation.json)。各批运行前后源码/索引/HEAD/环境核同。之后源码修改须新冻结，不能沿用旧候选收据。

空asyncio不导入项目，在受限执行通道卡于socketpair/accept，同命令批准通道0.0095秒完成，见[环境对照](../../artifacts/trusted-answer-g1g2-20261025-r1/empty-asyncio-environment01.json)。原图表节点在批准通道后正常越过；未据此修改PNG或工具超时源码。进程内faulthandler异常与产品长例分开，关闭选项后换源长例正常完成；另一长例没有因此获得通过结论。

目录原例广包失败而单例通过。owner04已控制同一请求/内容/原文位置、仅自动保存同秒/跨秒：同秒通过、跨秒失败。进一步只读打开已封存阶段DB副本（原DB未开，读前后SHA核同），schema均为9，跨秒唯一逻辑变化为`evidence_records.ev_native_contract_0.created_at`由12:00:00变成12:00:01，其他字段/表/来源位置均同；SQL trace指向原自动索引DELETE/INSERT/COMMIT。[投影原件](../../artifacts/trusted-answer-g1g2-20261025-r1/owner04-catalogue-db-projection01.json)与源码共同支持该无效写入归属；据此在原EvidenceStore事务修幂等，保留全部目录SHA、权限、篡改及commit负例，不改history/verify或另建账本。候选记忆刷新单列实际反例，普通目录原件没有memory_items，不能借它签另一所有者的根因或修复。

新夹具已分别修为在真实TaskManager I/O所有者注入故障、直接核同回执的完整measurement_records，保原故障/卡和alpha1/beta2数值；未扩大scope。独立复核另发现字段前置guard引用可被class shadow替换，已沿原不可替换guard捕获方式修复并补真实原件反例；实际执行guard原本仍拒绝，因此不声称已发生数据执行越权。上述新修改仍待新冻结核验。

knowledge05独立RED的实际断言、候选投影及封存前后DB只读核对证明：只有同一`memory_items`的`updated_at`由12:00:00变成12:00:01，其他字段/表均未变，见[候选原件复核](../../artifacts/trusted-answer-g1g2-20261025-r1/private-candidate-red-review05.json)。现仅在原私有自动刷新所有者对完全等价metadata返回原item；原JSON验证、candidate/rejected门、手工API、真实差异SQL与严格回读、原提取重试保持。此修复另待最终相关回归，不能用普通目录RED代签。

后续shared-owner-final06完整403节点为397通过/6失败，知识/记忆及该私有修复已通过；六个原操作+辅助效果反例均被新增缺口读取的`request['requirements']`触发KeyError，原纯辅助函数的最小合法输入此前只有claims+answer_context，测试与本轮前像一致。现仅改缺省上下文为空封闭集合，生产typed审核完整requirements与引用归属仍强制，原六个操作断言不改，待新冻结核验。

用户第四项已批准先剖析再限定优化。60秒窗口的原始code监测与源码支持收敛逐产品重复信任读取，完整事实/边界见唯一计划C11及[剖析解释](../../artifacts/trusted-answer-g1g2-20261025-r1/proof-profile-summary07.json)。已核监测清理，不把嵌套含时相加或当无观测开销SLO。为改批准候选，原g2-original-files06人工结束并封存：1250原节点782完成通过、468未闭合/未执行；其中known30首轮原数值/保存/刷新/导出已过，换源后续轮未完，不签完整case。以[正确节点导航](../../artifacts/trusted-answer-g1g2-20261025-r1/g2-final06-original-node-ledger07.json)为准，首次双-q输出只含文件汇总的解析失败另标无效，原文件保留。

当前限定实现仅在原collect_products内部传局部read_proof：完整成功item复用，unknown/失败走原读取；每次原整组supersession不改；结束前不带memo重读完整观察组（含unassessed恢复）核实际字节/父链、业务、权限、原记录与manifest。失稳丢全部首投影、从空结果有限重建一次，持续变化拒绝；最初优化条件不可建立且没有复用时原路径通行，不新加原API字段要求。原publish/commit函数与变更前函数SHA一致，见[实现身份](../../artifacts/trusted-answer-g1g2-20261025-r1/local-read-proof-implementation08.json)及[独立边界复核](../../artifacts/trusted-answer-g1g2-20261025-r1/r2-bounded-proof-safety-review07.json)。原F1仅追加本地HTTP阶段耗时JSONL观察，输入/值/权限/历史/导出断言不改；真实Provider usage保持未知，不填0。实现与新反例尚待执行，不签性能或阶段出口。

G1/G2尚未全局收口，G3/G4/H未启动，正式S5通过批数仍为0。性能硬门槛、Git检查点及正式真实批授权按唯一计划逐项办理。

## proof07闭合与当前剩余

- proof-boundaries07完整187节点：186通过、1作者冷恢复入口失败，182.675秒；源码/索引/.env核同，31路径和原件ZIP闭合，SHA d3e10a991ec68173267bf27deb4aae64aea70626671e77408e7e243b079b9ec4。原六个操作辅助函数最小输入、必要范围整文件及实际SHA/父源/权限/分组边界通过，不签全局。
- 唯一失败在原synthesis绑定器拒绝替换warm上下文，尚未进入cold证明核验。待应用的最小作者补丁见[r2-cold-proof-fixture-queued08](../../artifacts/trusted-answer-g1g2-20261025-r1/r2-cold-proof-fixture-queued08.json)：独立Context中经AgentManager恢复，原数值/真实篡改/来源缺口及warm上下文保持断言不删。
- f1-proof-benchmark07完整1通过，pytest2347.80秒、wrapper2350.157秒。首轮HTTP140.486秒、换源2201.837秒；两个turn均completed，原F1分子分母、窗口、同业务真实换源、原答案保留、保存/刷新/导出/冷读全部断言通过。只证明本地原例，不签自然或性能达标；真实Provider usage仍null。原件ZIP SHA c61e3c7a0f45a0f427731f659e64b88cb65b1ea1242a4ba175a6713827f8a6fb，31路径/全部成员SHA及候选前后核同。
- 原F1开始时与独立proof07有短时同机并行，旧首轮只有约10分钟粗观察；没有受控精确优化倍数。换源仍慢，未增缓存作用域/时限/预算，也未自动扩一般性能债。
- [最终调用点只读复核](../../artifacts/trusted-answer-g1g2-20261025-r1/bounded-proof-callsite-review09.json)核13个生产调用点及原1250中18函数50节点的直接断言；未发现新的确凿缓存源缺陷。它列明cold专门节点尚无有效执行证据，不以静态映射代通过。
- [G2只读复核](../../artifacts/trusted-answer-g1g2-20261025-r1/g2-exit-readonly-review08.json)及[阶段归属](../../artifacts/trusted-answer-g1g2-20261025-r1/g2-exit-stage-boundary08.json)核原180、69退役映射、77旧入口、原18与全部参数/断言。未发现无承接项；省略class的旧引用及咨询owner改名已回原需求核实，只有两个已批准替代入口未注册。G2先闭已知阻断和迁移反例，全收集集实际结果由G3同候选一次完整full-offline闭合，不额外重复整库前置。

两批已封存后解除冻结，修作者夹具并更新当前计划/原件导航，再做相关最终包。G3/G4/H仍未启动，正式S5通过0批。

## proof08闭合与G3准入

shared-owner-proof08完整422节点全部通过，无skip/error/failure，pytest319.08秒、wrapper322.035秒；原件ZIP SHA6df872642a4e232de17ad3ba4b178d72e7ca14a62bc7ccd136b1e39e317d8f3f，31路径/成员SHA及候选/索引/.env核同。冷恢复经原AgentManager与独立Context有效执行：warm/cold合计30、同stat真实篡改后无合计/真实source_trust缺口、原warm上下文保持通过。证明复用的全部19节点通过；旧失败不覆盖或改签。

文档QA08原180前四栏相同、296本地链接有效、索引原字节相同。其辅助Git子检查错误关闭autocrlf导致CRLF全算空白，旧记录保留，已在[澄清](../../artifacts/trusted-answer-g1g2-20261025-r1/document-integrity08-git-clarification.json)按仓库原设置重核，仅test_slice6_workbench_minimal.py:142既有空格，文件SHA与本轮起点相同，未修改无关文件。

开发出口与验收分开：G1/G2六共享责任当前具名阻断/迁移反例闭合，原180、能力/模式和原18具名有源责任、原输入/oracle及统一验证入口；静态导航不签全矩阵。此时转G3同候选统一SDK/完整full-offline/HTTP/本地链/实际浏览器，最终全收集集一次完整执行闭合，不为迁移再增一次全库前置。G3若失败收齐独立反馈后回共同所有者；G4/H仍未启动，正式S5通过0批。未暂存提交推送，Provider/MCP继续禁用。

## G3 SDK09完整失败反馈

[SDK09收据](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/g3-sdk09/receipt.json)75节点73通过/2失败，pytest157.50秒、wrapper160.058秒；31变量/原件ZIP SHA0be59f5d2a0d8e6f56920aa10283500b1573d1b3de4a3ae7626d4f126cb62d5a及候选/索引/.env核同。原SDK六返回、schema、原生参数、归属、rewrite及实际源多数反例通过；两个omit_amount同步/流式原断言预期行数12可见、总额120不应由该调用发出，实际二者均可见。

当前只确认行为差异，原断言不改。M05Transport实际参数为record_count=True,sum_columns=[]；describe原生产者仍生成完整field_statistics，native投影当前无条件发布其数值。须以原PRD、声明交付与辅助产品的区别、Git/前像、真实原回执/正文/审核共同核定，不能只凭reason或单次失败认定根因。此为普通产品/合同反馈，继续同候选完整full-offline收齐独立信息，再统一回共同所有者。

并行原47控制器迁移发现INTENT-04原ARPU缺分母/因果缺证负断言、B04完整命题与实际窗口的固定作者审核仍需精确承接。原输入/CSV/负断言保留；作者补丁仅排队原件，当前候选冻结期间不应用。原39CSV及原47/六场景消息、确认、依赖/actions输入包已逐SHA复制，导航在[g3-inputs09](../../artifacts/trusted-answer-g1g2-20261025-r1/g3-inputs09/input-manifest09.json)。未开始HTTP/浏览器或真实Provider，不能把控制器准备签阶段通过。

## 2026-10-26：full10中断保全与批准补正

中断后原launcher8468/pytest33044及同run进程均未发现，无最终JUnit/可观测退出码。完整收集8621保为6132通过、222失败、1跳过、1运行未闭合、2265未执行，不据中断说通过或把原因归给普通失败。原247输入与855候选/索引/.env同；53598原件成员ZIP逐SHA闭合，[收据](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/g3-full-offline10/receipt-interrupted21.json)与全节点表保留。

用户依次批准C12未知首答后置once、C13固定二元数学方法有界证明、C14独立前置动作授权并修改C8。精确收据分别为first-answer-review-user-decision15、fixed-binary-method-user-decision16、pre-execution-authorization-user-decision21。C14与主/后置共享原预算和时限，许可不代替语义完成或字段/方法证明。

C13原r2静态发现换列与同文件错producer绑定缺口，保原稿，最终r4以原issuer签章/列成员/真实callable及code对象闭合；最终独立review22r4仅静态，不签运行。原DID算法尾部、空/缺格/单条/bool与其他风险不变。

diag16七原代表均失败、31路径及源身份同、ZIP349f9973…闭合；diag18三原比例确认均已正确显示10%/0.1%/单位未知，answered后半因未提供auditor而partial，未证单位/renderer缺陷；diag20四咨询坏提议保原负断言，describe两例真实启动/统计，Python两例仅发现工具而未执行代码。后置不能倒签执行许可。

当前整合22含原producer/目录/字段门修复与作者/观察迁移，保原SDK输入、Python探索缺口、M06原110−14=96及86/skip、全部方法/数值/180。C14接入、剩余业务迁移和原矩阵尚未闭合，当前回G1/G2；任何quick仍仅具名开发证明，G3/G4/H及S5均未签。

## 2026-10-26：C15批准与原所有者补正

第八项直接用户裁决已封存，见[coded-math decision25](../../artifacts/trusted-answer-g1g2-20261025-r1/coded-mathematical-use-user-decision25.json)。最终队列26经独立复核31排除训练先更新cache而回执尚未落账时误借旧同摘要回执的时序；只在原ephemeral metadata保本次训练前checkpoint，原当前模型/真实参数/来源/回执证明仍全部重核，不建新存储或账本。

shared-invocation26与整合30的实际收据分别保全；原失败、中断及未核范围不覆盖。C14仍接入中，G1/G2未全局退出，G3/G4/H及正式S5未通过。

## 整合30/33/35及相关验证闭合

coded-math-owner30为224项194通过/30失败，ZIP1fdebc7cb52786f1ca1940960b738cd35d45fdbadd0b5ac7459dbe72d6d121c1；C15 48项45通过/3失败，原C13 19、字段24、必要范围42通过，原statistics 91为64通过/27失败。新3在setup读取已关闭任务的原数据，最小risk32保训练前真实frame交原风险生产者；27项继续逐原件归属，不据KeyError判产品根因。

shared-invocation26完整198项195通过/3失败，ZIPf0b1cb389331a0bed6477f146b7d05105ea213a2cfc666c44fa278918a1c7b7a；空声明原参数绑定已生效，实际completed/independent解析为synthesis后原Workspace仍禁raw。queue33令同一snapshot guard提前一致拒绝；新增正例fresh生命周期保全部原值，同节点保已完成后无读取/无新回执/不借旧step负例，不放宽Workspace。

整合30落实C15与原范围所有者/剩余7文件51hunks，M04 queue32保原6 SDK探索而去掉测试作者自造raw业务更替。整合35落实已独立复核的C14源26、共享fixture27、原主故障作者34及C15 risk32；均保原像/索引/.env，未暂存提交推送或Provider/MCP调用。源码落地不表示运行或全局迁移通过；下一相关冻结核验后仍按唯一计划G1/G2退出。

## 核心35/37原件与整合47

核心35完整503为191通过/312失败，ZIP3c752a1148cdb89ee15d6b06014795ba27006a62775372238efb8a57e1049a34。首次公共错误实际已自行结束，未额外终止；两个原件13谓词仅tools不等，写入required自然序与canonical读回词典序失配。严格比较保留，producer固定槽序，新批37为487通过/16失败，ZIP cbd94df0…；两批均31路径、完整成员SHA及候选/索引/.env同，无Provider/MCP。

37后续原件及stdlib实验又确认默认marshal对nested code引用数敏感；直接v2不支持3方法slice常量，终稿43保18个CodeType字段及全部typed常量为稳定摘要，80工具/174owner/4hashseed数据核同，真实code/constant变更仍改变SHA，独立review44不签行为。范围卡暖恢复失败源为effective confirmed scope尚无实际business link；delivery projection不再借未选业务。冷测试改真实AgentManager，保原历史offset。

C15三SHAP风险首次setup读取synthesis df为None，32后使用真实df但原risk仍在synthesis写而source_binding=null，旧同路径SHA也失配，不能把它定义成真实风险被proof吞掉。独立40逐原件核后，42在真实未执行SHAP的原admission/guard执行域内写risk，先核同版绑定和实际current风险再测三接口；这是第二轮，未收敛不自动第三修。

整合47具名33文件，原像、前后身份和索引/.env核同；末尾diff检查因新增一处尾空格退出2，源码此前已完整应用。只移除该1字节并新封[澄清48](../../artifacts/trusted-answer-g1g2-20261025-r1/golden-whitespace-correction48.json)，相关diff--check已0；旧失败检查不覆。原算法/数值/权限/180保留，G1/G2未全局退出，后续SDK、业务矩阵及完整G3/浏览器/真实Provider均按唯一计划。

## 完整49与整合61

49两批同862文件候选、原索引与环境，31证据路径分别隔离、无交集；都已自然完整结束，无残留验证进程。核心/SDK：561项，558通过、3失败，pytest1668.64秒；原业务矩阵：586项，540通过、46失败，wrapper979.996秒。两批并行耗时不作受控性能基线。[核心收据](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/core-sdk-owners49/receipt.json)、[业务收据](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/original-business-matrices49/receipt.json)、[隔离核验](../../artifacts/trusted-answer-g1g2-20261025-r1/checks49-isolation.json)保留原件及成员SHA，ZIP分别b31364ff030f0f4d728c97dcf253f9b0f2ce770e8b12bb73f930fa2b8a2a5929、d7c15da25e34287d4a734ba3c2db6bf659345105c6e0c0cd8e3d9a4e1c44a0c2。

C14授权、原预算/冷恢复与C13/C15数学证明在49核心批通过，C15真实风险第二轮setup已通过。SDK三变体的固定许可漏掉原问题明确要求的load_data，实际重复搜索130次而未执行目标distribution；其中missing_terminal虽原记通过，却未到EOF故障注入点，不能证明SDK断流边界。其余核心失败为变更合同在C14更早拒绝后的typed错误观察；原Frame合同变更拒绝仍独立保留。

业务46项逐原件分类：统计5项（4处测试作者缺json导入、1处导出发现轨迹观察）；记录12项（规划6、保存4、证据1私有SID路径及重入发现许可1）；会话22项（私有SID路径12、精确产品/完整卡展示观察6、旧未绑定卡过期2、同待确认卡producer身份恢复2）；聚合2、比较4与来源目录1为目标主体/多指标/重复审核假设及公开审核投影观察。路径问题有执行前request/response字节与259/260字符边界原件，不把全部失败归环境。只缩短测试私有会话ID，原输入、模式、payload ID、故障、数值、历史及参数节点不改。

[61整合收据](../../artifacts/trusted-answer-g1g2-20261025-r1/integration61-application.json)实际修改10文件，原像和前后逐SHA已存；60在写入前因精确CRLF匹配停止，未修改候选。61末尾工作树diff--check命中三处本轮前已存在的尾空格，保持原字节；[62增量检查](../../artifacts/trusted-answer-g1g2-20261025-r1/integration61-incremental-diff-check62.json)逐前像对照无新增空白错误，no-index返回1表示存在差异，stdout均空。未因检查失败重跑整合或覆盖历史。

生产源仅原confirmation/runtime.py两处：同一原请求/来源/版本/绑定且仍pending/suspended的同必要范围卡保留原producer字段；新请求的expiry维护可定位旧root尚未绑定业务的真实卡，默认当前卡/续跑不包含该旧root。原服务immutable检查、真实继续检查点/预算、权限与已拒绝/已解决状态均不放宽。[独立复核58](../../artifacts/trusted-answer-g1g2-20261025-r1/sessions-source-independent-review58.json)已核，真实恢复/过期结果仍待新批。

测试修正补齐固定原问题的load_data许可，要求原malformed/EOF故障确实发出；公开审核视图沿同答案精确映射回原snapshot核basis，原多指标目标逐指标独立声明。聚合派生主体在执行前具名，输出版本仅由原host元数据API绑定，不授原始读取权限。原一次运行审核不重复消费，缺失开放内容另用明确独立无auditor的PublicationService预览验证。当前G1/G2仍未全局退出，待同候选完整相关矩阵，再按唯一计划执行完整G3；不拼接49局部重跑为通过。

## 完整65与剩余15项

同一862文件候选两批均完整结束并封存。[核心/SDK65](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/core-sdk-owners65/receipt.json)：561/561通过，pytest510.82秒、wrapper514.361秒，ZIP370c19fad8546083ab8ef4ba594f1dce6d1a611ac24ca8808e1deb5297ba44e5。[原业务65](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/original-business-matrices65/receipt.json)：586项571通过/15失败，wrapper975.594秒，ZIP0f444b734d3169df754d8f0f2598e3d1cf49e7133e64beaa74dfd43d9e2ae270。两批零skip/error，Provider/MCP禁用，31路径隔离，候选/索引/.env前后核同；[70原参数节点核验](../../artifacts/trusted-answer-g1g2-20261025-r1/complete-related-matrices65-verification70.json)确认49与65集合完全相同，不是删分母。并行耗时不签硬SLO。

C14动作授权与原预算/冷恢复、C12未知首答、C13/C15数学证明及真实风险在完整核心65通过；原始SDK畸形参数和缺终止块已核实际目标响应到达及故障发出，正常分片均值15.5/保存/导出通过。统计业务91项、原记录全部节点及原确认卡身份/过期修正对应正反例均通过当前矩阵。

15项原失败仍开放：聚合12项停在同一declare_goal_deliveries准备入口的delivery_business_change，尚未到record_execution_targets；行数场景unrelated_rows进入字段卡，原问题/实际工具参数与原生产者风险须核；比较partial_user_span原预期answered实际partial；M04两轮事实/关系与新公开视图观察已过，后续原登记effect断言遇v1/v2两条，须核历史effect与当前交付边界。不能从这些断言或reason直接推定生产根因，分工只读原件与源码，待有界共同所有者提案；未改算法、匹配或权限来放过。

[66有界退出预检](../../artifacts/trusted-answer-g1g2-20261025-r1/g2-exit-preflight66.json)未发现65之外新增未承接源码/作者迁移项，但不预测结果、不签出口。另在既有G3控制路线发现旧概念首答零审核断言与C12冲突、未标记概念/改写的固定C14全许可及M04旧预览观察，需要原输入有限迁移，禁止新runner/以工具提议授权或删业务oracle。当前仍G1/G2；修正和适用验证完成后才新冻结完整G3，旧65局部通过不拼成阶段通过。

## 原所有者诊断与整合76

[72原行数作者](../../artifacts/trusted-answer-g1g2-20261025-r1/q12-rows-author-queued72.json)核实际describe提议只有record_count:true、sum_columns省略，按原选择合同仍属full_profile，触发真实amount风险有依据；只加sum_columns:[]，保真实风险生产、quick_profile和原14条/历史/导出。旧失败前完整HTTP捕获未落盘缺口如实保留，未伪补。

[74第二轮R3所有者](../../artifacts/trusted-answer-g1g2-20261025-r1/r3-business-test-owners-queued74.json)核聚合原业务封闭来源sales，51晚加by_channel被正确拒；现在原by_channel/rows2及方法参数在任何执行前声明，输出后只复核原delivery、核真实版本并原API绑定，不改validator。部分原文负例的固定reviewer原把数字request也reject，现只给冻结numeric requirement id接受覆盖，残缺行动与其覆盖继续拒。M04第二snapshot保历史v1登记，但实际accepted trace和当前owner只replace+v2；新断言明确两者相等、旧v1不被当前采用且历史原件全等。原断言与参数节点均保留，[父代理独立复核75](../../artifacts/trusted-answer-g1g2-20261025-r1/test-owner-independent-review75.json)已核。R3此为第二轮，同链若验证仍未收敛不自动第三补丁。

[既有路线68r3](../../artifacts/trusted-answer-g1g2-20261025-r1/g3-route-migration-queued68r3.json)只改固定rehearsal作者可选显式权限表；服务native及m05-prefix全部main/aux工厂具名配置，概念/改写none，仅导出有限动作，M06明确继续计算仍许可，未知none。单元fixture旧默认保持，不签自然语义。原47及M01—M06控制器核真实root/前置请求响应原件SHA、原输入/来源/工具合同、逐项权限、同请求resume不重调；C12首答原一次审核，M06两原缺证必须非answered。M04观察改由原CSV独立算10/20/diff10与10/10/diff0，核真实比较参数/上传SHA/两假设关系/失效/历史，不增加未被原提示要求的preview动作。固定响应不签自然质量。

[76实际整合](../../artifacts/trusted-answer-g1g2-20261025-r1/integration76-application.json)只改候选5文件（4测试+1固定rehearsal脚本），生产算法/准入未改，索引/.env/HEAD/staged核同。三个现有controller proposed字节另存g3_control76.py、g3_local_feedback76.py、g3_independent_oracles76.py；09与impl03原件不覆盖，新批冻结这三实际SHA与权限表/原输入。增量diff检查无新增空白错误。下一步新身份完整业务矩阵和原SDK六文件复验；未预测通过，未签G1/G2/G3。

## 完整79与SDK初始化83

[业务79](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/original-business-matrices79/receipt.json)完整586/586通过、零skip/error，pytest730.13秒、wrapper733.217秒；ZIP027957ad4ef7739ce59efd7c2f7a8ff6795a658bea03d0f92bd0b2126bdecc86。全部成员SHA、31隔离和候选/索引/.env核同，[原参数复核82](../../artifacts/trusted-answer-g1g2-20261025-r1/complete-business79-verification82.json)确认65全部586原节点精确同，15项在同一完整批次通过，非局部重跑拼接。R3第二轮已收敛，不再打开第三修复。固定模型结果仅证原具名合同/编排，不签自然语义或性能SLO。

[SDK79](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/sdk-owners79/receipt.json)完整75项73通过/2失败、无skip/error，pytest213.17秒，ZIPbc250aaba01166d80e34f6d672b70584ea58747134d583ca789bf3e605baa02d，原1080成员/候选/索引/.env核同。[80原件诊断](../../artifacts/trusted-answer-g1g2-20261025-r1/sdk-owners-closed-diagnosis80.json)核first-sdk私有调用已有规范原文/root却无前置授权，按原拒绝规则只剩submit/rewrite；不是误把front当main。另私有schema-view无规范请求。未见生产能力缺陷依据，不改默认拒绝。

[81精确队列](../../artifacts/trusted-answer-g1g2-20261025-r1/sdk-private-view-fixture-queued81.json)与[父代理复核82](../../artifacts/trusted-answer-g1g2-20261025-r1/sdk-private-view-parent-review82.json)仅两测试setup补现有authorize_once：first保原“检验当前orders数据。”及六合同，second建具名规范schema查看请求、只允许describe；全程还原auxiliary作者，无默认all/注入授权记录。原六域方法/schema/禁旧API/omit断言、SDK碎片和所有方法数值不改。

[83实际应用](../../artifacts/trusted-answer-g1g2-20261025-r1/sdk83-application.json)只改两测试文件，原像/AST/逐SHA与增量diff已核，原业务六文件及生产源码均未变。待全新身份完整原SDK六文件验证；业务79已通过范围可具名引用，不能把旧SDK失败抹去或提前签G1/G2/G3。满足当前门后进入唯一计划完整G3，不再加一般技术债或额外中间整库。

## SDK85与G1/G2开发出口86

[完整SDK85](../../artifacts/trusted-answer-g1g2-20261025-r1/checks/sdk-owners85/receipt.json)75/75通过、零skip/error，pytest194.33秒、wrapper196.746秒；ZIPf72252b2e08d2731e1d093f8ea8f60916f4aff3d8fcb5314914bcaf6cfbef978，31路径与全部成员SHA核闭，候选/索引/.env前后相同。两私有view原断言在真实规范请求/具名一次授权后通过；原79两失败不改签。

当前G1/G2开发出口满足：原六共享包、180/十五DoD/全部能力模式与独有断言/69退役/77旧入口/原18映射保留；有限作者/调用观察迁移有唯一承接，当前具名源责任阻断与原业务链闭合。核心65的全部生产src与21个被选测试源当前SHA完全相同，原支持夹具未变；固定rehearsal默认分支保持原行为，76新增只在真实G3服务配置启用。业务79六测试文件及生产实现当前逐SHA未变；83只改其外两SDK setup、完整85已验证，不重跑无影响中间整库。当前引用均为具名开发证据，未声称R1—R6、全能力或自然语义全局验收通过。

依据唯一计划进入新候选完整G3：先冻结原完整收集与原输入/oracle/31路径/新76控制器及源码/配置/环境/索引，再完整full-offline、不传路径裁集合；之后完整原47 HTTP/90动作及M01—M06原20提示/3确认、实际浏览器所有必要视觉条件。完整full-offline仍重新执行包含原75 SDK在内全部节点；85作为先行开发证据，不拼旧局部通过。原full10中断8621节点与历史失败完整保留，当前新批不得事后改签。G3失败先收齐安全独立反馈，回共同所有者，未知在途/身份/权限/隔离或系统性问题按原规程整批止损；90秒只观察，不采会致原生异常的faulthandler栈。G4/H/正式S5均未开始。
