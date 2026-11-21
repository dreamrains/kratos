# 剩余八项失败：责任裁决与限定整改提案

2026-10-28，**本提案已获当前用户指令批准开始实施；以下保留已审分析和范围，实际进度见唯一计划**。本页保存分析和提案，唯一执行状态仍在[唯一计划](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md)。本页原分析阶段未改生产、测试或配置，未运行项目/测试或Provider、未重建180/77清单。批准后的实施结果：candidate04精确51项完整结束50P/1F、234.3579114秒，旧8项7P/1F、39相邻控制及4新见证通过；剩余Window额外消费者按原出口讨论。实现/原件/独审见artifacts/eight-failure-implementation-20261028-r1/report.md，以下提案与“未运行”描述保留原分析时点。

分析基于candidate03、原2047项批次封存原件及现行实际调用链。原结果2038P/8F/1个OS符号链接跳过不变；本页的静态因果推演不是新的运行通过证明。精确输入、SHA、guard分支及交叉复核在artifacts/shared-contract-failure-adjudication-20261028-r1。

**先前未归因的两项，现已查清决定原因。**

超大分组的表没有丢失。原结果first=180、280组、最后组amount=999，以及模型视图、输入预算、完整正文的断言均已到达。决定partial的是：原夹具把该输出声明为必要业务table；native对自定义Python table保留“缺少独立专业方法证明”的completion_gap；catalogue→project_deliveries→bind_requirements把这个gap交给发布器。完整表已呈现使fulfilled成立，但gap非空使complete不成立，因而必须partial。即使只有一个owner、审核全部accept，这条gap仍在；上轮发现的重复owner不是决定原因。

原用例要求完整保留程序输出，不是在证明该程序已计算出经过独立验证的专业业务量。999是程序字面输出的保留对象，不是已验证的orders业务统计。建议沿现有program_output操作效果和一次审核的operation/presentation合同承接：程序交付正例仍须answered，并保180/280/999、原文、完整模型视图及正文；专业result负例仍须拒绝完成。统一为真实单原请求root，退出旧非root必要table作者。**不删除answered要求，不清专业gap，不让程序成功或固定审核授予专业证明。** 该合法正例尚未在新前置下运行；若现有正常合同不能承接，转为具体生产合同缺口讨论，不能继续改宽作者。

重采样的已知表也没有在算法层丢失。原真实值[1,None,None]、坏日期1条、partial以及operation effect均已到达。实际旧夹具只有内部nonroot目标和活动task，没有start_analysis产生的真实业务owner。派生表不在task显式输入orders列表内，元数据当前性转入_receipt_bound_metadata_current；selected_business_owners为空是首个决定False的条件。collect_products据此排除含该child的claim，独立保留effect，故operation分支通过而table的claim_ids为空。不是把断言改看context_claim_ids即可解决。

建议只迁移这项集成作者的合法前置：真实start_analysis→automatic正式resample→同业务、当前、非exploratory的真实plan/step/producer回执，保留活动execution及显式输入仅orders。实际正式resample admission返回True，自动入口不会走清空plan/step的简化dict分支。新正控须观察这些事实；若正常入口做不到，即为生产承接缺口，禁止手填business/plan或改走legacy。

这里须区分两种权限：原读取算法本来允许满足完整parent版本和source origins闭包的同源派生表，orders-only不等于child必不可读；业务元数据当前性另需真实owner/回执。**保原raw读取算法及允许/拒绝行为，不新增grant、不新增业务标签读门。** 未授权parent、新origin、外业务元数据仍不能借此授信。

**八项责任、整改与退出。** 下列序号对应原批次八个失败，不是新开八个重试根因；既有次数不清零。

| 原失败 | 责任归属及拟整改 | 必须保留的退出证据 |
| --- | --- | --- |
| 1. necessary_scope非法JSON错误归类 | 生产接纳边界：仅把confirmation/runtime.py新增strict_loads提案解码异常纳入原call/correct_proposal归类，保strict_loads/schema及原分发 | 六种原非法提案均为原call/correct_proposal，零新卡/状态写；合法v2和amendment不误拒；不能把错误预期改为turn，也不能兜底降低权限/来源/持久完整性等原终止错误 |
| 2. 换窗30未交付 | 生产source owner：workspace原滤窗证明沿原data_io数据源resolver读真实上传原件，继续核路径身份、原字节SHA、真实父子及完整frame。该链本地主/审核作者同时按公开business_product.parameters选窗 | 同一次正常链12/15→换源12/20→一次原卡改窗→6行/180/30→改写/cold/导出完整交付；旧15/20原字节不变；真源/SHA/权限突变拒绝。20与30同时存在时按日期参数选30，不能按数值、latest或私有ID选择 |
| 3. 原问末尾变更仍判当前 | 生产原请求所有者：original_ref若指完整旧request_root，核当前canonical完整原问身份；pending卡及持久重放共用。合法局部change_source/limit出处仍核各自原span | 原全文未变正常；原43字后追加、前缀/中间变更失效；合法局部引用不被一律升级成整问；无关后续消息不使旧引用因整库hash失效；真实选择、兄弟、v2及历史保持 |
| 4. deepcopy只读参数失败 | 此节点作者：按原record序列化表示复制最外层dict，再deepcopy；用实际record构造候选payload突变 | 正控先过，突变确发生，命中实际不可变payload比较；原record和store字节不变。未构造突变不算产品放行 |
| 5. foreign上下文切换先被拒绝 | 此节点作者：全新空Context内正常建立foreign会话，再交原claim给真实filter guard；保原热execution换owner拒绝 | 真正到达filter_scope_current；原源上下文保持；原热绑定权限不放宽，不用copy_context带入热owner |
| 6. 超大组完整但partial | 验收对象/作者承接：按上述程序执行与原输出呈现正例＋专业完成负例，真实单root，不改native/audit/发布完成权 | 原正例answered及180/280/999、完整模型/正文/预算断言全部保留；原代码可回放；假报专业result satisfied实际命中audit_obligation_result，不能answered。正常正例仍受阻则提交生产缺口 |
| 7. internal_contract故障未注入 | 此故障作者：在products.read_products实际调用的native producer边界注入合同异常，并记录它确被本回执调用；不替换无效runtime别名 | 原internal/parameter/post_dispatch三项分别命中各自真实错误；真实三期31/32/33正产物仍完整。这只证明消费者对生产者故障的准确传播，不签native识别坏原件的能力；真实坏字节/篡改反例继续独立承接 |
| 8. resample partial表无claim | 此集成作者的旧业务前置不满足现元数据合同；按上述真实自动正式路线迁移，先保原门。当前失败不是新的计算错误 | 真实业务、plan/step、producer、current/非exploratory、execution/orders-only可核；表及[1,None,None]/invalid1/partial实际进入可选/发表结果；缺业务负例仍不可授信，已授权raw派生读取行为不变。做不到则转生产缺口，不填内部权威字段 |

第2项是完整责任闭合的一套改动：只修reader、留下只按dataset/metric/statistic筛选的作者，下一轮仍可能误取20。公开模型视图通过catalog_context精确解引用business_product.parameters，审核使用实际收到的公开参数；原件SHA/完整身份继续由宿主观察者核，不塞隐藏字段给审核。沿现有一次发布审核、C14及原预算，不增加卡、调用层或专业方法豁免。

**建议实施范围与顺序，须确认后才生效。**

1. 引用本轮已查清的原RED，不重跑旧失败来重新发现根因。先把八项的真实前置、独立预期和可观察事实定稿；在失败前保存实际HostSnapshot目标、outcome reason、公开审核输入、原件指针与首次guard，避免只留下partial/空数组而再次猜测。
2. 一套改动处理三处生产合同及五处作者/验收承接，含第2项已知相邻选择器。局部修改该用例作者，不全局改request()、_s1_register、基础模型作者或所有消费者。不得改PublicationService强制answered、native专业gap、原元数据/祖先权限门、ARTIFACT_DIRS、算法、确认或预算。
3. 静态独审核实际diff与责任范围后冻结一个候选。每个负例先具备真实正控及实际突变/故障证据；然后按精确影响清单跑一次。普通失败继续安全独立项，未到达目标单列，不能靠早错签guard。
4. 同一根因再不收敛，或两个合法正控暴露新生产合同缺口，保原件、停自动续修，集中讨论。此次方案不能作为无限重试或新包名重置历史次数的许可。

拟改生产仅限requirements里的完整旧root引用、confirmation/runtime里的原错误边界、workspace滤窗证明的数据源读取。data_io原resolver本体、native算法/专业gap、products、audit、PublicationService及原读取/元数据权限算法保持。若实际需要改这些共享合同，先说明新增影响与有限见证，再讨论，不自动扩大。

**复测与证据承接。** 精确原node ID及分组在artifacts/shared-contract-failure-adjudication-20261028-r1/affected-retest-proposal.json；47个原节点已仅用封存collection核名，未收集或执行新测试。

- 47个原节点＝8个原失败＋39个相邻控制，按ID去重，只在最终冻结候选跑一次，不再重复54→4→31阶梯。同一包含共享v2解析边界变化，因此None/zero两条正常链仍须最终复测一次；不是每个小改动都重跑它们。
- 另拟4个独有见证：合法partial出处与完整旧root区别、异会话同字节源拒绝、完整程序输出不能被报成专业完成、缺业务resample元数据负例。它们是具名现合同保护，未实现/未收集，不以凑数量新增。
- 原47节点在上批call合计约282.23秒，只作历史成本参考；新增正控及窗口30后段尚未执行，不能承诺未来耗时或增加原时限/预算。
- 其余1999个原生PASS及1个OS skip的原件保留。PASS只在同来源/输入/方法/oracle及实际实现路径仍适用时承接，不自动全部签成资格合格；OS skip继续未核。未改的统计、ML、13个字面语法、原resample算例/频率及其他能力不用因文件邻近而重算。
- 180/77固定覆盖索引及原数值/模式/方法/权限保持，不重建清单，不删除旧断言或原节点。历史失败及旧未到达项不抹去；最终完整候选的G3/浏览器/自然Provider/S5仍按唯一计划另行满足，不由这51个拟见证代签。
- 若最终diff触及共享parser、真实source resolver、基础Reviewer或多源流程以外的消费者，先给具体失效见证和替代范围；不能仅因某文件SHA变化抹去全部证据，也不能仅因旧节点PASS或文件未改就无条件复用。

本轮没有为“查清”再跑2047项。两项原失败的决定因果已由封存原件和现行代码闭合；建议的新合法正控是否能通过，仍是确认后实际运行要证明的事项，不能提前标绿。
