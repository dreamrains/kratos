# Data Agent 原始需求收敛与实现简化计划

更新：2026-11-23（Asia/Shanghai）。本版按2026-11-23用户要求回顾长期未结算的问题：**保留全部96项具体任务、原完成判据和设计覆盖，重写每项当前状态及明确剩余**；不以连续测试夹具迁移代替职责闭合，不再追加流水式状态。§3 是具体任务与结算，§4 是设计覆盖，§7 是唯一当前状态。本文是唯一任务与状态入口，不建平行计划／台账。

依据：[产品 PRD](../../product/data-agent-product-requirements.md)、[发布 PRD](../../product/trusted-answer-publication-requirements.md)、[上下文 PRD](../../product/2026-11-11-context-and-multiturn-requirements.md)、原 VP／IC／CP、[核心设计](../specs/2026-11-18-n2c-core-delivery-improvement-design.md)和[完整用户链设计](../specs/2026-11-16-full-user-chain-repair-design.md)。核心设计 §5 的18个模块事项、§6 的9项外围取舍、§7 的14个测试族，以及 §2–4／§8 的跨模块要求，均在本计划给出具体任务去向；不是仅引用这些章节作为未来补任务的工作。

## 1. 产品目标与不变边界

两个常规入口是无文件咨询和选定文件／多源的实际分析，共用一个主模型循环：原问／有效历史／票据→按需真实工具→自动完整证据→事实、解释、竞争假设／建议→原一次发布审核→提交同一 AcceptedAnswer→正文／工作台／续问／刷新／冷读／导出。原问和有效修订决定必答分母，文件存在不授读取／计算权。

普通计算取消完整 AnalysisPlan／DAG／TaskManager、机械 start／continue、常规改写选择／prepare／重选／强制分页的前置依赖；复杂分析也沿此循环，方案按需提供。C14 保原一次独立业务范围授权，宿主逐次核真实动作；范围内合法分轮和技术修正可继续，来源／权限／业务变化不借旧许可。

保成熟方法／数值／模式、多源／SQL／受限 Python、来源／版／血缘、真实确认／预算／停止、EVD-01–08、HYP-01–07、REC-01–05及准确 AA 全链。保一次 B、一次发布审核／具证豁免和现有额度／时限。不加模型层、分类器、规划器、总控制器、事实库、完成账本、推荐 Agent或测试平台。

外围24个原入口的退出及保留／收敛边界已获授权，具体任务见 P5-01–P5-12 与[原77变更表](../../audit/2026-10-10-capability-coverage.md#已批准的外围范围变更2026-11-22)。不重开相同取舍。不做兼容：旧代码、合同、字段、转发、作者、运行读写和专属验证同包删除；历史原文／回执／结果／AA作为数据保原字节，不恢复旧执行协议。批准退出不记通过，核心独有断言先迁再删。

## 2. 执行方式、状态与授权

- P1–P5 是同一完整替换包，编号用于执行和追溯，不代表96个新组件、运行合同或单独测试批。同一真实用户链可以共同验证多项任务，复用既有属主／存储／入口，不因拆任务再建一套系统。
- §3 各项均写明执行内容／属主、要迁移的消费者及完成判据。初始状态以 `23e2940e` 静态观察为基线；实施修改及未闭合消费者写回对应任务行：“部分”不是零实现，“主干已退”不是全部消费者退出，“未证”不等于没有代码。本次回顾将已有静态闭合证据的86项登记为“实施闭合”；其余10项具名保留实施剩余。所有96项验证仍停止，整项验收完成为0。
- “实施闭合”只用于本行生产者、合同及正常／直接／回退／恢复／持久消费者和验证程序的迁移已静态核清、旧决定权已退；不表示行为已通过。“实施部分”须写明确剩余。状态使用“实施／验证”两侧：先具名完成代码、合同、正常／直接／回退／恢复、持久reader及测试程序的迁移，记录实际调用／删除证据；行为见证在 §5 出口后集中执行。不能要求尚未允许执行的测试先通过，也不能用代码存在把验证写成已过。
- 用户已授权持续实施全部P1–P5并建立具名本地检查点，行为测试保持停止。实施期间只作必要编译／语法／合同形状／实际消费者静态核对；出口成立前不启动定点追绿、全量、HTTP或浏览器批。出口成立后按既有入口集中验证，不新增审批门。
- 真实 Provider、推送、合并、部署仍需具名授权；旧批额度、待验标签和历史通过不授当前资格。核实际分支／HEAD／dirty／index／所有者／冻结，保其他会话工作及无关SaaS草稿，不 reset／clean、整树覆盖或回到旧 main 重做。

## 3. 具体实施与验证迁移任务

每行的“完成判据”是必须保住的实际行为；实施期间先落实其生产／消费路径和独立验证程序，§5 后再运行。任务若已有主实现，应补齐剩余消费者／删除接线／证据，不重写已成立算法。任务内发现更细的真实消费者直接补到本行，不以“尚需从设计补完整任务”替代执行。

源码属主以仓库 `src/data_agent/` 下现有模块为准，测试名以 `tests/` 下当前实际收集／已封存原名为准。源文件已经删除时只核调用／存储／配置等残留及替代职责，不为完成表格恢复退休文件。

### 3.1 P1 请求、上下文、C14、真实派发与确认

主属主：[request_context](../../../src/data_agent/agent/request_context.py)、[request_requirements](../../../src/data_agent/agent/request_requirements.py)、[analysis_flow](../../../src/data_agent/tools/analysis_flow.py)、[execution_authorization](../../../src/data_agent/agent/execution_authorization.py)、[local_analysis_permission](../../../src/data_agent/agent/local_analysis_permission.py)、[Registry](../../../src/data_agent/tools/registry.py)、[Loop](../../../src/data_agent/agent/loop.py)、[上传属主](../../../src/data_agent/session/uploads.py)。

| 任务 | 设计来源 | 具体执行／修改／删除 | 必须迁移的消费者 | 交付与完成判据 | 状态：实施／验证 |
| --- | --- | --- | --- | --- | --- |
| P1-01 | §2／§5-M02 | request_context／request_requirements：由原消息建立规范请求、业务目标、来源、必要结果与显式限制；明确原问直接绑定，不以工具调用、空义务对象或模型重抄原文为前置。 | Web／CLI、analysis_flow、C14、publication requirements、历史读取。 | 无文件咨询、单量计算、问候＋计算、多目标均保原问分母；附带工具输出不加义务。 | 实施闭合（静态）：request_context在任何工具前从规范用户原文建立全长根，publication requirements直接投影原问分母，request_requirements只处理具名有效修订；附带预览／比较与坏可选产品不增加必要义务。咨询、单量、问候＋计算、多目标同步／流式及撤回兄弟原问程序、审核和冷读消费者已迁当前合同，不以登记／空对象／模型抄写为前置。验证：停止／未验收。 |
| P1-02 | §2／§5-M02 | analysis_flow 的 start／continue：取消唯一业务的强制登记与重复身份回填；沿原请求属主承接当前工作与新增合法计算。保真实多候选选择和准确业务归属，不用 latest／相似词猜。 | 普通主循环、直接工具、业务效果、确认恢复、发布、续问。 | 一个明确统计无 start／continue 也真实执行、留证并发布；多业务指代不明时只处理真实选择。 | 实施闭合（静态）：真实派发在既有C14范围内直接把计算／效果绑定规范请求，未调用start／continue仍有实际源版、回执及AA；显式start仅补业务约束，continue／业务变更经准确原业务属主，真多候选走原确认而非latest。同步／流式直接计算、失败后续做、原卡幂等、冷热业务恢复及发布消费者已迁，原实际数值和历史判据保留。验证：停止／未验收。 |
| P1-03 | §5-M02／§8 | request_requirements 的 replace／withdraw／有效修订：只更改具名目标、窗、分母或来源，保兄弟义务和历史；新源成功且身份可核才替换，失败原子回滚。 | 上传换版、原卡、业务效果、执行域、证据失效、AA／冷热恢复。 | 只撤回一项不删除其他项；同名／异名换源、换窗和失败换源保正确旧状态；新题不继承全部旧缺口。 | 实施闭合（静态）：具名原请求／业务变更沿现事务结算，同名仅真实reload新版本可换，异名保旧对象；必要范围投影只改对应源／窗／分母／撤回项，历史操作不重写、兄弟与独立新题不继承旧缺口。现正常链含同名换版→最后6天均值30→撤回计数→准确改写／冷导出，原异名与传递派生失效程序保留；新增实际换源保存前／写后故障核内存、磁盘、属主及旧AA原字节回滚。验证：停止／未验收。 |
| P1-04 | §1.1／§5-M02 | 唯一原文／对象由宿主机械定位：合并 analysis_flow／request_language／request_requirements 的重复切句、引文和身份解释；连续多句真实归属可接受，明确否定和后续修订优先。 | 业务登记、C14、比较／图表、终稿、B、审核、冷读。 | M03 合法连续76字引文不因内部51字切句误拒；伪造、跨请求／不连续引文、错ID／SHA／版／类型仍拒。 | 实施闭合（静态）：规范原文唯一定位、全长偏移／SHA／对象身份归现有请求属主；连续多句按完整肯定分句核，不设51字切句，M03原76字及伪造／跨请求／不连续／错ID／SHA／版／类型反例保留。明确禁令按完整原文守界；同一对象／操作的“更正：”可顺序替换较早禁令，普通肯定、其他对象／操作及较晚禁令不借此放权；上传重复禁读解释直接并入同属主。原业务登记／C14／B／审核／冷读均消费同一规范出处，补真实同步／流式→一次审核→冷AA及票据载入正反程序。验证：停止／未验收。 |
| P1-05 | §2／§5-M01 | Loop／当前上下文：咨询、文件分析、混合输入、跨轮返回共用主模型；九类标签只作追溯，删除残余分类／咨询探测／关键词路由的决定权。 | 普通 turn、stream_turn、CLI／HTTP／SSE、主 SDK 请求与工具发现。 | 无文件能专业答复；有附件且禁止读取时不读；混合知识＋计算都交付；不增加模型层或模式选择。 | 实施闭合（静态）：无文件咨询／选定数据／混合输入共用Loop与typed submit_answer，主SDK无意图分类／咨询探测调用层。MAIN_AGENT_ROLE及CLI／HTTP／SSE实际主入口保禁读附件与知识＋计算；九标签仅追溯。9处固定作者的退休answer/needs_analysis备用分支直接删除，当前主／审核与原问题／判据保留，故意错协议审核反例不改。验证：停止／未验收。 |
| P1-06 | §2／§5-M01 | prompts／RequestFrame／publication.runtime：将同一请求、有效修订、工具合同、必要当前状态供主、C14、B、审核；去重复上下文副本／机械回填，不删必要事实、反证或工具配对。 完整请求按真实系统提示／历史／schema／格式预算计量，保既有软目标、必要输出预留与容量边界。 | 实际主／辅助 SDK、compact、确认恢复、容量路径、源／证据引用。 | 检查实际拟派发帧的身份、内容、顺序和权限域；同内容不重复多份；合法推理块按 Provider 协议续传，原件不变。 | 实施闭合（静态）：同一规范原问／修订／必要状态供主、C14、原B与一次审核。主系统视图改text_in_history／SHA／全量偏移，完整原文只在实际用户消息；RequestFrame核同一实际视图，直接／SDK／固定作者及存储观察同步迁新必需参数，无旧双形态。C14只留一份完整原问与偏移，原答正文用既有body_in_history／准确材料。保主／B完整系统＋历史＋schema／格式预算、一次安全压缩、软目标／必要输出预留／硬拒绝，原推理块按Provider协议与工具配对续传；原数值／反证不裁。新增实际同步／流式SDK无重复及消息位置／角色／SHA负例，容量／冷恢复程序保留。验证：停止／未验收。 |
| P1-07 | §3.2／§5-M18 | session/uploads 与 web/chat：上传阶段仅存文件、认领票据、SHA和必要身份；移出 ingest_bound_uploads 在主循环前直接 load_data 的真实解析／清洗／分析。 | 上传路由、Loop._bound_upload_ingestion_scope、准备／恢复、load_data、Workspace、请求与回执。 | 发送前不进行未获本轮许可的表读取／计算；选定票据经同一 C14 与正常派发真实载入；禁读备用附件不被自动解析。 | 实施闭合（静态）：create_pending_upload只存原字节／SHA／票据，Web与golden仅bind→stage，主循环前无解析／清洗／load；每次load／reload／SQL经同一C14、真实admission与输入事务。HTTP原正例改实际load回执和解析时已存在一次C14；禁读零CSV解析，保正常／直接／失败／原卡及冷热恢复程序，不再以无load却已载表的旧假设签正例。验证：停止／未验收。 |
| P1-08 | §3.2／§5-M18 | 上传与来源身份：统一票据→会话→原问→准确版本／SHA，保上传顺序、位置别名、重复认领、取消和来源档案；缺失／错误身份不以名字或字节相同代替。 退出按测试问题全文／固定文件hash授预览或方法许可的特例，精确SHA只证明原件身份。 | 同步／流式、load／reload／replace、直接入口、历史重载、原确认、数据及文件读取。 | A／B同轮上传仅授权A时不读B；错版／跨会话／冲突别名拒绝；失败换版保旧结果与身份；一次认领／效果。 | 实施闭合（静态）：票据认领／stage核session／upload_id／路径／大小／SHA与原问，加载版／原件／历史reload准确分离；位置序列／显式别名／同名及21份全局位置、重复认领／取消、同异名换版／冲突／跨session／错SHA与原卡程序保留。输入原件经不可变派发和完整历史归档核，不以名字／同值授权；上传后外部换版改真实磁盘999×12且旧identity先失效，后继零执行。验证：停止／未验收。 |
| P1-09 | §3.1／§5-M03 | execution_authorization／authorization_contracts：在原一次 C14 内落最小业务范围合同，绑定请求／会话／业务、指定源版、结果／操作类别、读写／输出／副作用、字段／窗／方法限制及有效确认；替换首批完整工具参数白名单。 | C14 SDK、原授权记录、Registry、Loop、Workspace、本地许可、确认／冷恢复。 | 允许／拒绝／未决及原因可核；不是“分析一下”就任意读文件／Python／网络；许可不以计划或模型 checked 证明。 | 实施闭合（静态）：原一次C14 v4以规范请求／会话／业务、准确源版、操作／读写／副作用、字段／窗／方法／文件／确认及预算保最小范围，取代首批全参数白名单；authorization_contracts公开SDK、原件／root、Registry／Loop／Workspace及冷热原记录消费同合同。原允许／拒绝／未决／解析或Provider失败、原件损坏／错owner、预算／确认程序已迁，不凭plan／checked授许可。验证：停止／未验收。 |
| P1-10 | §3.1 | C14 记录和后续消费：允许范围内结果驱动的后继、同批／分轮及技术参数修正；不要求预知候选ID／图数／全参数，不因晚一轮提出而拒绝。 | authorize_proposed_actions、require_tool_permission、方法／产物绑定、后继读取。 | 先预览后选择合法拟合／检验、候选N轮检验N+1轮均可完成；新增业务／源版／方法权限／副作用不借旧许可。 | 实施闭合（静态）：_current_record／_scoped_permitted只复用同原请求业务域，逐次核实际参数／方法／源版；_advance_request_sources只承接本域真实输入／派生效果。M04真实SDK候选N轮／检验N+1／合法后窗同一C14，显式越窗仍拒；默认与显式同参数、结果后继及新增来源／方法／副作用正反例归原守卫，无首轮全动作清单。验证：停止／未验收。 |
| P1-11 | §3.2四项守卫 | Registry／Loop／工具输入属主在每次派发前核同一有效请求／范围，准确来源版与全部输入、实际参数、读写、方法前提、真实前序、确认及预算；规范化与执行消费同一参数。 | 正常 invoke／stream、Registry直接、SQL／Python／多源／子表、operation与native结果。 | 错会话／请求／版、备用源、越窗／字段、漏父源、未成功前序、旧模型／过期确认、额外副作用均无执行效果。 | 实施闭合（静态）：正常invoke／stream、Registry直接和native入口均核同帧有效请求、准确源版／全部父输入、实际有效参数、字段方法用途、确认、预算及真实前序；缺帧／错域／错版／迟到／额外副作用在实际读取／写前拒绝。SQL只读及query／连接限制、Python实际子进程读集／timeout与封闭输出、多父变换／对齐均承接同一binding。原真实11行C14在途、备用源／越窗字段／漏父／失败前序／过期确认和同值跨会话反例保留，独立兄弟与修正继续；无旧决定权fallback。验证：停止／未验收。 |
| P1-12 | §3.1–3.2／§5-M03 | local_analysis_permission：把原文、别名、local_analysis_binding 的重复正向许可和方法限制解释归并到原请求／C14／确认既有属主；保可机械核的显式禁读、字段／窗／方法及真实卡约束。 | 工具收集、Registry、Workspace、输入操作、派生读取、publication适用性。 | 不靠限定工具词表吞合法方法；n=10不放n=11，只描述不建模、不要读B等仍拒；“只讨论方法”真确认不授计算。 | 实施闭合（静态）：local_analysis_permission正向业务／源／方法许可已归原请求和C14；只保原文显式禁读、字段／窗口限制、真实筛选子表证明、源单位列及有效原卡／换源顺序守卫。缺登记不否定合法计算，reload的原业务／卡约束非第二正向许可。原n10／11、A不读B、限定窗／子表及只讨论方法选择的正常／直接／冷热程序已接同属主。验证：停止／未验收。 |
| P1-13 | §3.2／§5-M01 | Registry.execute／data_io._validate_native_input_commit：关闭缺 request_frame 后跳过授权继续执行的模型工具旁路；与正常派发共一请求／C14／回执边界。受控宿主存储／恢复明确属主，不能靠默认 legacy 放行。 | Registry直接、工具内部调用、SDK／CLI／Web、上传／恢复、Workspace输入事务。 | 直接模型工具缺帧／错帧无效果；合法宿主恢复仍可读必需存档且不自动执行模型动作；不追加一次 C14。 | 实施闭合（静态）：Registry入口守卫→真实RequestFrame／C14→封存派发→data_io末次提交均已切换；宿主Workspace存储／恢复另有明确入口，不为缺帧模型调用放行。依据registry.py、loop.py、data_io.py及缺帧／实际派发程序。 验证：停止／未验收。 |
| P1-14 | §3.2 | 真实依赖与效果：以后继所消费的实际成功原件／生产回执判断就绪，不以提议／同名工作区对象／task.completed 代替；同一实际作用幂等。 | Loop批次／分轮、前序失败反馈、输入事务、子表、图表、确认续行。 | 依赖未就绪不执行；独立合法兄弟继续；一个根失败不按每个后继重复扣错，重复副作用不发生。 | 实施闭合（静态）：Loop以规范实际动作／effective参数及本请求当前源版回执去重，不以task完成；顺序写／并行独立读均经同一Registry守卫，成功真实派生效果才推进来源。原同响应筛选→派生→240合计、12行独立结果程序保留；补同批／分轮真实参数失败、未产生子源的后继零执行、独立结果保留／partial、原一次C14内修正及重复仅一次效果。持久化／预算／未知硬失败仍停止，不以宽容分支吞错。验证：停止／未验收。 |
| P1-15 | §3.2／§5-M18 | confirmation 原服务／运行时：只问实质未决业务差异，有效原决定适用时复用；卡、题、对象／版、选择、有效revision与检查点绑定，独立项不被无关卡暂停。 | M06成本／净值、普通澄清、record-only、resume／stream_resume、Web卡、冷热恢复。 | skip／取消／过期／散文“好的”不授未选口径；准确回复只恢复一次，旧卡不吞独立知识题；保五问三确认。 | 实施闭合（静态）：原confirmation服务／decision／runtime将卡、原问、对象／源版、选择与有效revision和真实预算检查点绑定；可适用原决定复用，旧卡不暂停独立知识。正常／record-only／sync／stream／HTTP及冷热resume、skip／cancel／expire／散文／错版和幂等程序保留。M06补原五问三确认整链（第2／3／5问），86→同版复用86→新版重新确认96；局部原公式正反例补冷runtime、重复resume零新调用／效果且AA原字节、真实磁盘源变。验证：停止／未验收。 |
| P1-16 | §3.2末段／§5-M18 | 现有 Budget／execution_control／RunStates：保持同一物理调用、usage、时间、取消和未知在途属主；拒绝／解析失败／Provider不可用不默认许可，不重试换端点。 | C14／主／一次B／一次发布审核、工具、确认恢复、停止／迟到及公开终态。 | 预算／套餐耗尽、取消、未知远端在途按原规则停止；部分结果与未执行如实，不能补0用量／扩额度／借新请求重开旧许可。 | 实施闭合（静态）：LLMClient同一物理派发点禁SDK嵌套重试，主／C14／B／审核各保原请求purpose及实际帧，usage缺失保None、不记0；C14／审核派生客户端纳入原interrupt。原Budget／确认checkpoint保消耗与elapsed，取消／超时／未闭C14不授旧许可，迟到由帧和RunStates挡住。现physical ledger cap1–4、原B后一次审核、未知stream关闭、预算漂移、套餐／窗口／取消／冷恢复程序齐，未知远端在途按现ledger停止、不换端点。验证：停止／未验收。 |

### 3.2 P2 无强制计划的计算职责、真实读取域与按需加载

主属主：[delivery_contracts](../../../src/data_agent/agent/delivery_contracts.py)、[execution_scope](../../../src/data_agent/agent/execution_scope.py)、[Context](../../../src/data_agent/agent/context.py)、[Workspace](../../../src/data_agent/session/workspace.py)、[data_io](../../../src/data_agent/tools/data_io.py)、[sandbox](../../../src/data_agent/tools/sandbox.py)、[multifile](../../../src/data_agent/tools/multifile.py)及各真实方法生产者。

| 任务 | 设计来源 | 具体执行／修改／删除 | 必须迁移的消费者 | 交付与完成判据 | 状态：实施／验证 |
| --- | --- | --- | --- | --- | --- |
| P2-01 | §5-M04 | delivery_contracts（原analysis_plan_contracts）的交付类型归位：逐种将 measurement／table／series／fit／forecast／scenario／hypothesis／chart／artifact／operation 与开放文字的真实定义归现有生产者／publication合同；删已退休计划包装与转发。 | Registry声明、tools declarers、请求义务、facts／native／products、作者与持久reader。 | 每种保留类型有真实生产者及正常／失败消费者；工具定义与实际输出一致；不新增总schema层或保旧计划别名。 | 实施部分：交付定义已归delivery_contracts和真实生产者。剩余：逐种核measurement至operation及开放文字的SDK、失败及持久reader，不仅核名称。验证：停止。 |
| P2-02 | §5-M04／M16 | 方法参数定义归真实工具／Registry：统一派发、defaults／显式覆盖、输入校验及回执method_parameters；请求只保业务限制，publication只核已发生方法，不重解参数。 | 统计／EDA／时序／ML／模拟／变换／图／文件／SQL／Python实际入口及native适配。 | 原所有声明模式、类型／枚举／默认与数值边界不变；显式默认值覆盖有效；注册接受实际工具不支持的参数必须退出。 | 实施部分：Registry签名defaults／effective_arguments进入派发与回执。剩余：闭合全部方法枚举／默认／边界及剩余读取者，清注册与真实参数不一致。验证：停止。 |
| P2-03 | §5-M04／M08 | business_scope／result_fields归位：业务原问／范围由request_requirements承接，实际结果字段／最小产物／方法声明由工具及native承接；删重复scope normalization、单位／来源／完成反推。 | 业务事务、实际执行binding、evidence_statistics、products／snapshots／H、单位核验与冷读。 | 同一原问／源版／参数／结果在所有消费者一致；实际字段不能被旧计划交付字段改义或截断；schema与结果可达。 | 实施部分：业务范围与真实结果字段已有分属主实现。剩余：核单位／来源／完成反推、schema／native／H／冷读的剩余重复解释。验证：停止。 |
| P2-04 | §5-M05 | 删除强制DAG schema、环／自依赖／缺步骤／步号校验、formal_plan_required及每目标32／每步64／每计划12等专属结构配额与错误接线；保真实工具输入／资源上限。 | 公开schema／SDK、请求准入、Loop、工具、publication、状态持久及旧夹具。 | 无计划的普通统计可执行；复杂分析也不启第二DAG运行链；1—16多源、输出容量、时间／调用预算和真实前序边界不扩。 | 实施闭合（静态）：强制DAG schema／步骤校验／专属结构配额及formal_plan_required已全退；公开delivery与真实Registry仍核业务范围和资源边界。原plan_contracts程序迁为六图必要分母、各交付类型、稳定声明身份及真实Python 1／4／16源、17源／重复／隐藏源拒绝，无第二DAG运行器。验证：停止／未验收。 |
| P2-05 | §5-M06 | workflow_projection／commit_analysis_plan 的计算建任务、推进、重用和自动投影职责全部退出；移走仍必要的数据／方法定义后删代码、导入、状态字段、正常／回退接线。 | analysis_flow、Loop、Context、SDK、任务副作用、冷恢复和专属测试。 | 实际结果驱动主循环继续，可按需给方案；不再生成通用任务／图作为计算前置；旧函数名或动态转发不能对新请求裁决。 | 实施闭合（静态）：workflow投影／commit_analysis_plan及自动建通用任务的实现、SDK、Context／状态字段、冷loader和转发已退。原workflow程序用同一规范原问／一次C14逐轮真实行数12／均值15并提交同AA，另保两次真实Python结果与原件重放；实际前序与一次效果由Loop／Registry负责，P1-14／P5-18承接实际失败／修复边界；M03／unified_source原登记失败阻断断言直接迁真实C14与独立来源，无registration_dependency_pending作者或消费者。验证：停止／未验收。 |
| P2-06 | §5-M07 | execution_scope／Context：去TaskManager活动任务、阶段／游标选权；删除planning_workspace_scope、planning_schema／quality／preview与preview ContextVar等已无生产必要的旧规划域。 | Workspace、工具发现、Python／SQL／多源／synthesis、子表、错误／恢复、冷Context及夹具。 | 当前动作范围来自本轮真实许可与前序，切热／冷实例不借旧域；旧预览/规划API不可对新请求放权，共享来源守卫仍在。 | 实施闭合（静态）：execution_scope／Context仅idle／execution／error，由原C14及当前实际前序绑定；无TaskManager活动游标、planning域／preview ContextVar。Workspace、Python／SQL、多父／子表、产品synthesis和冷热错误恢复直接消费该域。scoped_workspace与execution_scope程序改受控初始源、明确组件输入／真实C14／Registry，6个Python／解释程序不再因缺帧提前失败，模块影子攻击须到实际body。验证：停止／未验收。 |
| P2-07 | §5-M08 | 删除 load_execution_plan、任务fresh／complete作为事实必经证明；用原回执内执行前请求／来源／参数／实际方法证明替代，直接迁每个读取者。 | publication products、snapshots、facts／native、hypotheses、evidence_statistics、单位、权限、synthesis及持久reader。；明查collect_products、snapshot重核、H适用性、单位与synthesis等正常／回退读取者，不以新字段名遮旧证明职责。 | 相同结果／同名表／工作区存在不能补造证明；完整原件可经当前消费者使用；缺当前绑定不允许事后追认或关闭原任务。 | 实施闭合（静态）：facts.load_execution_binding核不可变执行前原件、session／真实方法／effective参数／来源／许可，load_receipt_result供collect_products／native；snapshot重核、H、source_units、synthesis／原归档均直接消费该证明，无load_execution_plan／任务fresh或complete。单位原程序改受控初始源，保120及未知币种／原业务确认反例；原件缺失、损坏、同值换版和冷热reader程序保留。验证：停止／未验收。 |
| P2-08 | §5-M09 | 退出分析task完成／reconcile／publication清任务副作用和任务状态→业务完成映射；运行进度／停止只由RunStates／事件，业务交付由请求／AA。 | Loop、runtime／commit、页面／CLI进度、停止／取消、恢复、任务证明夹具。 | 成功保存partial可有completed运行终态但不能把业务标全完成；停止／未知在途／一次真实效果仍准确，不靠清任务修完成。 | 实施闭合（静态）：任务完成／reconcile／publication清任务及task→业务完成映射已退；实际进度／取消／持久终态由RunStates，AA只结原请求交付。原实际Python已执行但产品未选仍completed＋未answered程序保留；failed／cancelled／unknown冷热状态、忙碌拒绝、准确停止、迟到旧轮及已结束新轮、原一次effects与同值不补证程序齐。finish在现有锁内核当前owner后才结尾写历史／终态，退出_finish_execution旧占位。验证：停止／未验收。 |
| P2-09 | §3.2／§5-M07 | Workspace默认域与读取门：移除模型执行缺Context／缺当前scope时的legacy广域fallback；受控宿主加载历史／存储读写保原唯一属主，当前执行域不可升级为legacy。 | get／list／metadata／history、context绑定、输入事务、直接工具、热／冷恢复。 | 新项目／会话／分支不继承源或许可；默认域不列／读任意表，授权A不读B；合法元信息和精确历史仍可恢复。 | 实施闭合（静态）：Workspace默认idle／缺owner／缺scope不列不读，无legacy广域升级；get／list／metadata／history及mutator统一原scope；宿主精确归档／存储恢复不授模型新权。组件正范围不再从空域自行绑定，正常prompt／meta用实际C14；多父／传递子表实际执行，右父真实持久换版先证旧identity失效再拒子读取。跨session／project／Context／冷热／空目录程序保留，隐藏数据不泄漏。验证：停止／未验收。 |
| P2-10 | §5-M16 | 受限Python迁实际作用域：inputs、实际读取、参数／timeout与业务绑定在执行前可核；真实子进程、结构result／stdout原件、重放与错误继续保留。 | sandbox、Workspace门、Loop派发／回执、native／程序算术、保存和恢复。 | 纯封闭算术可无原表；越源／额外输入／任意路径／网络拒绝；stdout／模型代码说明不自行成为已核业务事实。 | 实施闭合（静态）：Python以同一inputs／实际读集／timeout／业务binding进入受中断属主管理的真实子进程，保stdout／结构result／完整代码重放，封闭算术可无原表；无帧fallback已删。沿原AST守卫补方法取别名／from导入、pandas I/O构造／诊断写文件、模块I/O／模板及格式字符串反射；query复用原filter封闭表达式属主，不加运行层。三入口拒绝程序核零子进程及原预算修正，合法query行数6／合计120、普通／嵌套格式化保原值；实际超时／取消、1—16输入、失败／冷读与任意stdout不升级事实程序齐。两处timeout观察函数迁当前中断参数。验证：停止／未验收。 |
| P2-11 | §5-M16 | SQL入口保只读查询及真实快照：将连接／query／来源身份、实际参数、权限、加载／换版事务接到本轮同一派发和回执，迁直接及恢复入口。 | load_sql／data_io、Workspace输入事务、source_archives、native、持久目录和导出。 | SQL真实执行及原件可核，失败不造表不覆盖旧版；同源摘要不代权限，不打印连接密钥，不新增远端MCP或数据库执行器。 | 实施闭合（静态）：load_sql保既有SQLite SELECT／WITH与强制query_only核验，执行前固定connection／query／源身份，原返回类型与原始／分析双快照及两SHA进入同一输入事务。Registry／直接／正常SQL实际载入、空结果／错query／冲突／越路径／安装或持久故障、真实归档／冷热reader及export_data消费已迁；恢复只读准确物化原件，不重跑数据库，不以连接摘要代许可。错误不返回driver连接／SQL正文，失败不造表／覆旧版。验证：停止／未验收。 |
| P2-12 | §5-M07／M16 | 多源分析保independent显式1—16输入与synthesis只消费证据；全部实际父源／版、独立失败、产物血缘按同一动作绑定，不由单任务默认源猜。 | multifile、compare／merge／派生、Workspace、synthesis权限、结果产品与历史。 | 独立源失败不吞兄弟结果；联合读取声明全部输入；synthesis不能回原表，未许可的子表／祖先源不能用同值补证。 | 实施闭合（静态）：独立1—16实际输入、多源compare／merge／派生与2／16父对齐均按明确完整输入及真实父源／版封存，产品／历史以原派发和当前源复核；未知对齐值不补0。联合输入数学错误改call级可修正，保独立计数12；持久化／基础设施故障仍硬停回滚。补最大16父持久对齐与无原表授权冷产品程序，原独立失败／隐藏祖先／同值跨域／血缘／真实游戏原件程序保留；三处验证消费者退synthesis旧phase，当前idle可核正式原件但不暴露原表，不授新读取。验证：停止／未验收。 |
| P2-13 | §5-M04／M16 | 清洗／变换／派生迁真实方法与效果：保filter/select/rename/sort/group_aggregate/resample/pivot/merge、结构参数优先级、父源血缘、实际新对象／计数和失败回滚。 | data_clean／data_transform、Workspace、operation_contracts／effects、字段风险、单位、native及数据导出。 | count／size／缺失／坏日期、实际父版本／基数／粒度沿原合同；二元／分类／SHAP用途证明只解对应数学风险，不代C14、业务确认或因果证据。 | 实施闭合（静态）：清洗／转换／派生共用实际方法参数、前置源版与效果，结构显式默认优先，保全部filter/select/rename/sort/group_aggregate/resample/pivot/merge及双父血缘。独立原值程序补select／rename／sort／pivot／周重采样60、120；原整数溢出、count非空／size行数、坏日期／缺失／空桶／真实0、部分结果、冷热改写及故障回滚程序保留。参数数学错可在原预算修正，持久故障硬停；二元／分类／SHAP数学用途证明仍不授业务许可／因果。验证：停止／未验收。 |
| P2-14 | §5-M15 | 按需载入：load只做解析、身份、schema和必要基础诊断；删除自动全量profile／interpret／insight／跨表扫描，以及_register_loaded_data_bundle内每次classify_file_relationship。 | data_io、data_bundle、data_pool／active_bundle／file_relationship状态、摘要、历史恢复与相关来源断言。 | 保当前有权来源清单与精确身份；跨文件关系／深入解释由实际请求和工具触发；方法必需质量校验仍真实执行，不因删自动分析省略。 | 实施闭合（静态）：load／reload共用_load_data，SQL沿同一元信息属主；preview改有界样本，不再全列nunique／missing；不调profile／interpret／insight／跨表分类。data_pool／active_bundle仅目录，旧关系只作存档／离线测量，无在线选权；冷恢复不重解析。data_bundle、trustworthy_load、load_brief、relationship及原缺失值程序已归当前入口／显式质量生产者。验证：停止／未验收。 |
| P2-15 | §5-M04／§8 | 清除迁定义后孤立schema、缓存、因旧字段存在而保留的解析／序列化：核_structure_schemas／scope_resolution_schema／business_spec_kind_constraints等实际调用，迁必要消费者再删。 | delivery_contracts、工具真实schema、business scope／结果类型、直接调用者、持久读写与测试。 | 无生产属主的旧结构不因测试存在保活；有活职责保真实定义而非删接口求绿；不增dummy字段、假缓存或新总合同模块。 | 实施闭合（静态）：_structure_schemas／scope_resolution_schema／business_spec_kind_constraints及孤立缓存／旧字段解析已退。当前业务范围和交付定义归delivery_contracts，analysis_flow仅直接引用共享scope／kind，真实参数归Registry／工具；正常／直接／持久reader消费实际派发与当前结构，无dummy或计划别名保活。验证：停止／未验收。 |

### 3.3 P3 证据、竞争假设、分析推荐及条件行动

主属主：[Loop](../../../src/data_agent/agent/loop.py)、[研究记录](../../../src/data_agent/tools/analysis_flow.py)、[evidence_statistics](../../../src/data_agent/tools/evidence_statistics.py)、[EvidenceStore](../../../src/data_agent/knowledge/evidence.py)、[hypotheses](../../../src/data_agent/agent/hypotheses.py)、[facts](../../../src/data_agent/agent/publication/facts.py)／[native](../../../src/data_agent/agent/publication/native.py)／[products](../../../src/data_agent/agent/publication/products.py)、[workbench_view](../../../src/data_agent/agent/workbench_view.py)。EVD／HYP／REC逐项落实，不缩成“保留特色功能”。

| 任务 | 设计来源 | 具体执行／修改／删除 | 必须迁移的消费者 | 交付与完成判据 | 状态：实施／验证 |
| --- | --- | --- | --- | --- | --- |
| P3-01 | §4.1／EVD-01 | Loop／真实工具：读取、清洗、变换、基础统计、建模、检验及制图自动沉淀完整原结果／效果、回执、摘要和准确引用，移除必须另调record_evidence_record或有plan／step才留证的前置。 | _record_turn_tool_result、生产者、分析状态、facts／native／products、上下文、存档。 | 不经研究登记也有真实完整依据；未执行／失败／未知在途不生成成功证据，记录失败不伪装计算完成。 | 实施闭合（静态）：Loop正常／stream／直接invoke共用_record_turn_tool_result，先归真实派发及完整结构原件／摘要再供产品；不经研究登记。失败／未知在途不记成功回执，记录或存档失败不能形成合格产品；evidence_receipts、projection、session_evidence_budget保真实派发及无登记程序。验证：停止／未验收。 |
| P3-02 | §4.1／EVD-02 | 工具／回执／evidence_statistics保存适用条件：请求／业务、票据／源对象／版／SHA／父血缘、实际参数／方法／验证、粒度、有效／排除样本、窗／分母／单位、局限。 | 生产者、执行binding、研究记录、事实适配、H、publication、恢复及导出。 | 各量用实际来源／样本／参数，零值和未知区分；缺单位不补币种、缺样本不补0，相关字段随同一证据可恢复。 | 实施闭合（静态）：真实binding／完整结果／native与审核保源版／父血缘、参数／方法／窗／粒度／有效与排除样本／单位／限制。修同记录重复AB投影覆盖：每次检验按原回执保完整结果；补真实12／9有效样本及缺样本未知／明确零程序。各正式reader不以研究摘要授事实，未声明单位不补币种。验证：停止／未验收。 |
| P3-03 | §1.3／§4.1／EVD-03 | data_io._persist_trust_record／_utils.persist_detail／atomic_files：统一原件身份与落盘序列化字节，修LF身份／Windows CRLF写入导致重复元信息碰撞；语义hash与文件hash各核其定义，不强行混等。 | load／reload／interpret／派生、Workspace元信息、源档案、回执／产品／SHA读取及冷恢复。 | 同一原件重复保存幂等，读回内容／实际字节／引用匹配；真实内容变化不能覆盖原件，捕获写入／回读失败保原状态与历史。 | 实施闭合（静态）：persist_detail／trust记录以规范UTF8字节赋身份，复用旧CRLF原件不覆盖；Workspace快照／元信息及AnalysisState在各自现有写入点即时回读准确字节，实际输入／派生事务与AA提交负责回滚。原file新建／reload／SQL的写后、原始／分析快照／meta／state真实字节损坏及回滚不可用程序已迁实际C14／派发，事务内核内存、信任、原磁盘及冷恢复。验证：停止／未验收。 |
| P3-04 | §4.1／EVD-03 | 完整结果与摘要分层：原工具输出先持久化，活动上下文用真实摘要／预览及可核引用；压缩／分页／冷读从准确原件恢复所需完整内容，不以摘要覆盖原结果。 | Loop输出截短、compact、read_file、source_archives、answer_source、持久reader。 | 大结果、重复tool_call_id的不同内容、连续压缩、必要未读明细均不丢／不混；缺件、坏SHA、越页／越域具名，不编已读。 | 实施闭合（静态）：Loop完整结构／summary_ref→compact内容寻址原件→read_file完整页／SHA→source_archives／answer_source准确恢复分责；有损替换前先存且回读，失败保完整消息。重复call ID同值／异值、长ID、大结果、连续压缩、坏SHA／缺件／页域及cold程序保原件，不以摘要作证明。验证：停止／未验收。 |
| P3-05 | §4.1／EVD-04／07 | 研究注解与事实权威分开：analysis_flow的claim／confidence／interpretation仅注解，真实统计值由evidence_statistics核实际原回执，任意stdout／检索命中／模型checked不授事实或完成。 | 研究记录、Knowledge/EvidenceStore、facts／native、假设、审核与renderer。 | 研究备注能定位原件但不能改已核值／方法；无回执自报统计／置信度不获正式事实，合法知识常数仍可交付。 | 实施闭合（静态）：analysis_flow仅留研究注解，evidence_statistics从当前原回执供值和方法，reported详情另存；EvidenceStore仅索引可回查原消息，缺原件不返旧summary。native／H／宿主段绑定／一次审核及renderer不把置信度／stdout／检索命中或checked当事实；原同值伪注解／算术及知识常数程序保留。验证：停止／未验收。 |
| P3-06 | §4.1／EVD-04 | facts／native／products按实际保留段落绑定具体事实组、支持／反证、方法与限制，合并重复资格／原件核查；生产前方法／权限证明迁实际派发，不能执行后补造。 | snapshots、PreparedDraft admissions／owners、正文／图、H、B／审核、失败保留。 | 一个有效值不授权整段散文；同源、同版、同参数的完整事实组保留，候选证据未实际采纳不能伪称已支撑正文。 | 实施闭合（静态）：真实派发前封存证明→products完整事实组→requirements admissions／owners→PreparedDraft→Service段绑定→renderer共用当前原件；开放语义只一次审核，不重证数值。原未采用候选／跨段、不同方法条件／局部坏原件及已审行内段独立保留程序已接，错源依赖仍移除。验证：停止／未验收。 |
| P3-07 | §4.1／EVD-05 | 来源／业务适用变化的依赖失效：换版、撤回、改窗／分母只失效依赖证据／结论，保旧版本原件、旧AA字节和无关业务有效事实。 | source_archives、原业务／确认、products／H／workbench、当前正文及冷读。 | 相同数值／摘要／文件名／旧审核不能恢复失效事实；无关来源不全局失效，历史保原性质且不成为新许可。 | 实施闭合（静态）：源档案／request_requirements原具名修订／business_input_current→products／H／workbench按依赖核准确源版、窗／分母／撤回，旧AA只读、无关业务保留。semantics原旧版反例改真实持久写且核旧身份失效；异源先有真实对象后核业务守卫，错数量／窗与换源／撤回暖冷原程序保留，不借同值／摘要／旧审核。验证：停止／未验收。 |
| P3-08 | §4.1／EVD-06 | 提供用户可理解的证据查看：来源、方法、关键结果、限制和必要详情入口从同一正式组成投影；正文／工作台／刷新／冷读／续问／导出引用相同AA及证据。 | workbench_view、renderer、public_messages、会话API／JS、HTML／MD及保留导出。 | 用户能从结论追到实际依据及完整结果，不能只在内部JSON／state留存；页面不重新判事实，冷读／导出不猜latest。 | 实施闭合（静态）：renderer从正式事实组呈关键原值／来源／口径／方法条件及限制，结构详情不截原结果；workbench→准确AA ID→public_messages／会话→同reply导出闭合，JS不重判事实。exact导航正反例与实际HTTP冷读／MDHTML下载程序已迁；运行可见／浏览器可用性仍待集中验证。验证：停止／未验收。 |
| P3-09 | §4.1／EVD-08 | 证据局部故障合同：区分缺原件、坏引用／SHA、过期、方法未核、未执行、预算与保存失败，精确说明缺口并保独立合格内容。 | 工具回执、products、正常／容量／审核失败路径、公开终态、历史及UI。 | 内部证据故障不写成用户没给文件；诚实缺口不抵消必要结果未完成；一个可选坏证据不清空正确整答。 | 实施闭合（静态）：products区分原件／SHA／适用性并投source_trust_unavailable，renderer不误称用户未供；正常及fallback共admissions／owners，审核拒／不可用／容量／预算保独立当前结果及必要具体缺口。session_evidence_budget、commit_retention及行内原源／无关图故障程序保部分交付，不以诚实缺口签全完成。验证：停止／未验收。 |
| P3-10 | §4.2／HYP-01 | 按真实需要触发竞争假设：显式竞争解释或原因／驱动／异常诊断保相关候选，用户要求至少两个时完整保留；简单合计、普通改写不强制套假设链。 | 主循环／analysis_flow、hypotheses、原业务义务、终稿及工作台。 | 既不丢用户要求的竞争解释，也不为简单统计制造候选／计划／确认调用；不以附带假设输出扩必答分母。 | 实施闭合（静态）：MAIN_AGENT_ROLE按原请求保竞争解释，propose_hypotheses仅登记实际候选；无简单统计前置。H01／Q14和recommendation正常入口保多个完整候选及简单计数无H；附带候选不改原义务。验证：停止／未验收。 |
| P3-11 | §4.2／HYP-02 | hypotheses候选保完整statement、ID、原请求／业务／目标指标、真实来源版，区分描述／统计／因果／预测，修订有原义务关系。 | 候选生产、研究记录、真实检验、snapshot、同次审核、正文／历史。 | 原完整命题不缩成changed／方向标签；源／版／目标不能靠文字相似合并或重绑，旧命题原件保留。 | 实施闭合（静态）：build_candidate_set按会话／业务／原请求／准确源版／完整命题及类型赋ID，原件不可变；rebind_candidate_source只携原句和规则到获准新源，不改旧原件。native／snapshot／单次审核／AA／工作台及H02／03／换版程序均读同一候选。验证：停止／未验收。 |
| P3-12 | §4.2／HYP-03 | 竞争解释给区分性检验：列候选间可区分信号、所需字段／粒度／窗、方法及前提；把计划检验、已具数据和实际已执行分开。 | 主模型候选／分析、工具参数、研究记录、正文／工作台下一步。 | 缺数据明确不可检验及补数要求；给方法建议不声称已运行，不重复要求无意义确认或额外推荐Agent。 | 实施闭合（静态）：区分性检验是原已审正式content，非自动模板／角色猜测；H12实际入口按orders／segment／历史窗给方法、前提、未执行及缺字段原文。实际测量与建议分离，正文／工作台／冷读及MD／HTML实际下载程序已接同AA。验证：停止／未验收。 |
| P3-13 | §4.2／HYP-04 | 实际检验和正反证：许可内真实工具执行，关联可核原件、实际样本／方法适用与支持／反证；候选、检验、证据消费者同包脱离plan／task。 | 统计／时序／比较、analysis_flow、evidence_statistics、hypotheses、native及publication。 | 只登记候选不算交付；均值／方向／changed不能证明严格递增、因果或任意强句；n与原值可独立复算。 | 实施闭合（静态）：C14／派发原件→native测量→H执行上下文已脱离plan／task证明；原趋势0.4、两期4／4与3／7、原全表均值20／六行窗口30及H08原120／130各有独立原值／参数／样本程序。研究方向或checked不授完整命题真值。验证：停止／未验收。 |
| P3-14 | §4.2／HYP-05 | 完整自由命题关系沿原一次语义审核，宿主核证据存在、当前／适用与正式保留；公开支持、反驳、争议、未决、失效、不可检验及其依据。 | H snapshot、native／review合同、audit／live_review、render_trace及工作台。 | 无支持不等于反驳，支持＋反证两种到达顺序均保争议；不以词相似／changed给整句真值，不增加二次审核。 | 实施闭合（静态）：自由命题只由原一次review判断关系；宿主绑定实际测量与来源／业务／正式成员。H08双顺序、支持／反驳／未决／未检验／失效及审核不可用程序保各自强度，不用方向或候选state替代；当前关系无第二审核。验证：停止／未验收。 |
| P3-15 | §1.3／§4.2／HYP-06 | 假设完整交付：把完整命题、状态、关键正反证、方法限制和区分性下一步纳入实际正文／工作台及准确正式成员，不只保存候选state或信任分数。 | hypotheses→真实结果→products／snapshot→终稿／审核→AA→workbench／历史。 | 原趋势与两期比较证据均实际进入正式保留集合；H20／30真样本、H08双顺序／H12下一步有完整尾链见证。 | 实施闭合（静态）：完整命题／关系／原测量／限制及H12下一步进入同次Service组成、AA与工作台；requirements直接保必要H的测量，模型省略或空products不抹除。H08双顺序、20／30、原趋势及两期共同正式保留和MD／HTML冷读实际下载程序已接，非仅state断言。验证：停止／未验收。 |
| P3-16 | §4.2／HYP-07 | 假设跨轮／换源：按真实业务／证据身份复用；相关输入／前提变更只重核依赖命题和证据，保原AA及无关成员，冷热读取一致。 | candidate_evidence_snapshot、原请求／确认、AA currentness、workbench、历史及导出。 | 换版只失效相关关系，旧AA字节不被新状态改写；后继分析不能继承旧执行许可；未检验／失效不伪装已反驳。 | 实施闭合（静态）：candidate_evidence_snapshot／execution_scope与hypothesis_fragment_current核准确业务／源版／实际派发及原测量集合；无关业务不失效，相关新测量重审，未变续问复用原段。换版／缺件／错窗／局部图失效的暖冷程序保旧AA字节且不恢复旧执行许可。验证：停止／未验收。 |
| P3-17 | §4.2／§8 | 清理hypotheses中只剩测试的旧注解／brief／测量／方向消费者：核update_hypotheses_from_evidence、hypotheses_prompt_brief等实际用途，把独有原值／错源／错版判据迁当前native／同次审核链后删孤立实现。 | hypotheses、质量上下文、旧测试作者、真实检验／正式关系消费者。 | 既不为测试保第二套旧路线，也不把当前只做注解的helper误称在线真值裁决；原H业务反例继续可达。 | 实施闭合（静态）：hypotheses旧update／brief／测量方向／建议模板及角色回调均退出；状态摘要／候选持久helper保活职责。原14个helper用例映到当前H01–H09注解参数、H02／03真实派发、H08双顺序、H12正文；H03作者改核业务／源版／执行原件，不读current_plan／step；旧AA缺执行元数据只读且不授当前关系。验证：停止／未验收。 |
| P3-18 | §4.3／REC-01 | 无文件咨询能交付专业分析方案：按问题给步骤、所需数据／字段、粒度、窗口、适用方法和局限，沿同一主循环／原审核／AA。 | 普通输入、主模型上下文、knowledge参考、终稿与公开reader。 | 无文件不强制上传／建业务／任务／计划，不虚构已分析用户数据；混合问题咨询部分先有用且计算义务不被吞。 | 实施闭合（静态）：专业方案沿MAIN_AGENT_ROLE→同一Loop／typed终稿→一次审核→AA→工作台／原答／冷读／MD和HTML；无前置上传／业务／计划。recommendation_delivery原六维方案程序已扩实际SDK的纯咨询／混合12行计算，consultation_boundary保失败／局拒与预算，同一原文和限制保留。验证：停止／未验收。 |
| P3-19 | §4.3／REC-02 | 数据后推荐下一步分析：具体写依据／证据缺口、价值、所需字段／粒度／窗、拟用方法、区分何种解释，以及就绪／待补数／待确认状态。 | 现有正式content、证据与原请求、workbench导航／pending及历史。 | 不是泛模板或只在提示里加字；推荐未执行须明示，依据与实际结果相符且不同问题给真实相关下一步。 | 实施闭合（静态）：recommendation_delivery以同一真实两窗30／50结果分别给规模／渠道与净收益分析，正式原段保依据、缺口、字段／粒度／窗、价值、方法及就绪／待补数；answered／partial都由同AA投影到workbench与冷热导出，不建推荐判断层。验证：停止／未验收。 |
| P3-20 | §4.3／REC-03 | 条件行动包含对象、未来窗口、完整触发AND、动作、验证及停止条件；阈值取用户规则／有效依据，或明确标待验证假设。 | 正式作者、原一次审核、reviewed guidance、renderer／workbench、AA保存／冷读。 | AND不丢项，历史窗口不冒充未来执行窗；不制造阈值依据、收益或效果保证；缺必要条件时准确未核。 | 实施闭合（静态）：同一正式行动原段保对象、未来下一完整周、财务保本线且成本对账的完整AND、试验／净收益复核／停止及待确认性质；漏AND／历史窗／无据阈值收益保证局拒，独立30／50结果保留，冷热导出读同AA。验证：停止／未验收。 |
| P3-21 | §4.3／REC-04 | 建议的结论强度／权限：无因果证据可给有边界的验证行动，不宣称因果／预测／利润保证；推荐本身不授权读取、计算或写入；遵守用户不要建议。 | 主循环、C14／宿主守卫、开放文字审核、实际工具／终稿。 | 不靠建议触发未授权执行；无据升级被局部拒绝，合法条件行动仍能保留；不强加不需要的建议但保必要限制。 | 实施闭合（静态）：建议只作正式内容，不改变C14／Registry逐次执行许可；原程序真实提议被禁Python并核物理子进程未进入。不要建议可局拒该段而保计数／比较，无因果证据仍保有边界验证行动，虚假保证不获正式成员。验证：停止／未验收。 |
| P3-22 | §4.3／REC-05 | 合并建议资格与依据：route_capabilities旧分支已退，现有正文／workbench投影直接消费同一原请求、真实证据、缺口及已审正式content，不复制推荐判断或账本。 | 正式作者、snapshot／审核、reviewed guidance、工作台／历史／刷新／导出。 | 两类建议同一AA可见，候选导航不冒充已审交付；无新增推荐Agent／分类器／调用层，旧旁路与兼容消费者清完。 | 实施闭合（静态）：旧route_capabilities及推荐旁路已退；_reviewed_guidance只读同AA当前且已审的准确文字span／claim_refs，JS／模板只展示及准确answer_id导航。recommendation与H12程序核暖冷同段及源变隐去依赖建议，不新增Agent／分类／调用／账本。验证：停止／未验收。 |

### 3.4 P4 统一正式组成、提交、精确续问与连续公开

主属主：[snapshots](../../../src/data_agent/agent/publication/snapshots.py)、[turns](../../../src/data_agent/agent/publication/turns.py)、[Service](../../../src/data_agent/agent/publication/service.py)、[runtime](../../../src/data_agent/agent/publication/runtime.py)、[answer_source](../../../src/data_agent/agent/publication/answer_source.py)／[continuation_view](../../../src/data_agent/agent/publication/continuation_view.py)、[history](../../../src/data_agent/session/history.py)、[public_messages](../../../src/data_agent/session/public_messages.py)、[compact](../../../src/data_agent/agent/compact.py)、原控制／确认及Web／CLI消费者。

| 任务 | 设计来源 | 具体执行／修改／删除 | 必须迁移的消费者 | 交付与完成判据 | 状态：实施／验证 |
| --- | --- | --- | --- | --- | --- |
| P4-01 | §2／§5-M13 | snapshots／turns／Service／runtime收敛正式组成资格：同一原问、源版、回执／产物和admissions／owners决定事实／产品成员，模型只组织表达／可选内容，不在每条路径重选证据或再定义义务。 | 正常终稿、一次B、audit／live_review、renderer、容量／审核失败、提交复核、冷读。 | 同一成员在全部路径资格一致，必要属主各自保留；不因有多个函数就盲合万能大类，不建新完成账本或第二选择层。 | 实施闭合（静态）：requirements／product_admissions／formal_product_owners→turns PreparedDraft→Service共用同次成员；B保原合法段和选择，容量／审核fallback保prepared owner，提交变更用新admissions按原已接受成员缩窄。无二次选择层；必要漏选、可选只差值、B／局拒／不可用／提交失效及冷读原程序均已切当前合同。验证：停止／未验收。 |
| P4-02 | §5-M13／用户链M03 | necessary scope／default products：宿主将原问明确要求、有效范围内且由唯一真实合格回执证明的成员纳入正常草案，模型漏槽／null／未选不能撤回原图／解释／假设义务，附带输出不加分母。 | request_requirements、products／deliveries、PreparedDraft、B／审核、失败保留及coverage。 | 六源比较缺图不能签全完成；工具额外九产物不变必答项；有效修订／撤回才改分母，独立结果与具体缺口保留。 | 实施闭合（静态）：原request_requirements→requirements的必要投影→admissions默认owner→PreparedDraft／Service／失败保留共一分母。M03省略／空／null一次B、必要H省略／空、必要解释有／无及超过原九项附带统计不增分母的程序已迁；原scope确认／具名撤回／换源／修订保兄弟与具体缺口，独立数值仍可保留。验证：停止／未验收。 |
| P4-03 | §5-M16／用户链M03 | 真实图表与数据产品迁实际证明：比较／制图的源、版、producer、参数、字段、窗口、purpose及原件／访问身份一致；先行结果与正式成员等级分开。 | create_chart／native、图目录／renderer、工作台、正文、刷新／导出及原件失效重核。 | M03六源两窗指标／计数与六张实际证据图逐源交付；探索JSON图不冒充正式数据图；PNG／依赖阻断如实，不凭仅HTML签全部格式可用。 | 实施闭合（静态）：真实chart／native按源版、执行前方法／参数／purpose及HTML／元信息字节重核；探索JSON不作正式数据图。M03原76字封存原件SHA已核，6源两窗各10n／11n、差n／10%、各1条与六图独立原值／源版／同C14程序齐；正常保存→冷读→六HTML实际下载／精确AA导出保原字节。PNG首次失败记录及无虚假PNG文件单独核，不以HTML签所有格式可用；原图格式／聚合／轴／范围／源变故障程序保留。验证：停止／未验收。 |
| P4-04 | §5-M10／M13 | facts／native／deliveries保完整事实组、单位／窗／分母／粒度、值与方法限制，宿主机械结算范围／封闭算术，删除模型重复证明／数字从散文猜取。 | 工具产出、源单位／口径、snapshot、正式段落、review输入、renderer和公开reader。 | 零、未知、排除样本和完整组不丢；任意Python／模型自报verified不能升级；数值／单位／日期／来源错误不由LLM批准。 | 实施部分：事实组／封闭算术／单位已有机械属主。剩余：核全部日期／单位／n／分母／粒度／未知及持久reader，不以模型批准数值。验证：停止。 |
| P4-05 | §5-M13／用户链M05 | 正式作者保原问所需解释与表达：简短／标准／详细、受众、语言、公式／表图等原全模式确有变化，事实、方法、限制与证据等级保持。 | 主终稿、原一次B、style／content、renderer、AA及改写素材。 | M05六问与原内容五维判据逐项满足；不能同一摘要换标题代签，详细不添虚构事实，用户不需要建议／图时不强塞。 | 实施闭合（静态）：原唯一主作者显式承接语言、长度、受众和公式／表图，简短聚焦、标准交代依据、详细展开前提／反证，不强塞图或建议、不改变事实等级；开放正文仍走原一次审核。M05原六问五受众、数值12／120、原日期／未知单位／计算／来源及同AA冷导出程序保留，补中文三篇幅、英文和概念表格的正常SDK／审核／冷读独立文本程序；固定作者不代自然表达验收。验证：停止／未验收。 |
| P4-06 | §4.2–4.3／§5-M13 | 原一次发布审核供料／职责：传原问题、实际保留候选、有效历史正式成员、必要辅助支持与反证，审核完整自由命题／开放内容及未决覆盖；已核事实证明、选择与段落绑定由宿主。 | main／B、review_contract／sources、audit／live_review、一次额度与具证豁免。 | 主模型见的必要历史不能从审核丢失；旧已审仍适用内容不重复当新增；审核不改数值／来源／范围、不补义务，不新增审核／分类层。 | 实施闭合（静态）：RequestFrame主／B与原一次live_review从同一实际草案／原问／所选旧AA、完整当前测量和正反证供料，精确长原答不按12KB省正文。lean仅压重复证明，完整观测／排除／局限／窗与独有结果字段保留；宿主绑段、数值／来源／范围不由模型重证，无第二审核。single_review、consultation_boundary、H及B实际SDK程序保一次额度／豁免。验证：停止／未验收。 |
| P4-07 | §5-M13 | 局部拒绝与失败组成：正常、容量不足、审核不可用／局部拒绝共用相同资格及保留集合；准确列必要缺口／未核限制，独立正确事实／可审表达仍可交付。 仅去未请求重复详情，必要结果／完整组／限制不静默裁掉；硬容量不足在传输前准确拒并保事实及未核项。 | PreparedDraft、retain／fallback、Service／renderer、当前请求outcomes及保存。 | 可选坏段不清空整答；必需开放内容被拒不能签answered；无文件咨询不因无数据回执失败，无自由正文／备用作者绕过审核和正式对象。 | 实施闭合（静态）：正常／容量不足／审核不可用／局拒均从当前admissions／owners组成，不返自由正文；必要开放内容未交付仍partial，独立事实保留。提交前局部图／行内源变按依赖保已审当前段、去失效段；一次B／硬容量、无文件咨询、预算与原缺口／冷读程序齐，不裁必要完整结果或限制。验证：停止／未验收。 |
| P4-08 | §5-M18／§8 | history／runtime正式提交：执行前后身份和效果、源版／原件、参数及组成保存前重核；同一AA经CAS原子保存／回读成功后作为正式答复公开。 | commit_accepted_answer、state／canonical history、SSE／HTTP／CLI、artifacts、导出和错误终态。 | 磁盘／会话保存／回读失败回滚且旧AA不变，不发布成功；候选未正式流出；底层事务抛错／runtime归一化分责，不为旧helper吞掉底层异常。 | 实施闭合（静态）：runtime先核原请求／范围／执行与实际产品，再由history原历史锁／CAS及磁盘事务保存AA／state／manifest／规范会话；新增提交后规范消息、版本、SHA及计数回读，成功后Loop才发正文。仅runtime与component持久helper两直接调用均传同interrupt_event；原写前后／回读损坏／取消／CRLF复用／同ID冲突／并发追加程序已迁，底层抛错与runtime未发布分责。验证：停止／未验收。 |
| P4-09 | §5-M18 | 取消／并发／迟到／确认恢复和轮次终态迁统一控制：提交、恢复、停止前后均用同一请求／运行身份／版本及效果，迟到回包不能覆已提交结果。 | execution_control、RunStates、Loop、confirmation、runtime、持久终态／页面。 | 取消不追加成功，重复resume不重复效果；运行completed与业务partial独立，未知在途保真实状态，不由TaskManager或前端猜。 | 实施闭合（静态）：RunStates原锁统一begin／stop／finish，finish核活动与磁盘owner，旧轮／终态／孤儿不能覆盖新状态；历史结尾／通知及终态在同锁内一次settle。Loop原请求／frame／interrupt与AA CAS守迟到产物，恢复沿原卡和持久预算；stop_target／run_state_heal／answer_targets／统计选择及M06暖冷重复resume程序承接取消、并发、迟到、未知与一次效果，completed运行和partial业务分责。验证：停止／未验收。 |
| P4-10 | §5-M13／M18 | 公开／持久reader统一精确AA：public_messages、accepted_answers／history、会话API、工作台、app.js、CLI及报告导出读同一接受身份／正式成员，取消latest与前端事实重判。 | 正文、SSE、侧栏／图、刷新／重启／冷读、MD／HTML及原保留格式。 | 正文／图／方法／假设／建议／缺口在各界面一致，下载实际打开；只存在文件或API路径不签可用，先行核验结果不冒充正式完成。 | 实施部分：准确AA／宿主导出主干已接，补充图核登记HTML原件；HTTP路径包含守界；工作台→原答以AA ID经正常会话读取定位，跨会话切换清原定位；SSE尾按已提交AA ID定位唯一规范正文，不因并发追加用户消息漏回原AA，复播按原reply_id。剩余：闭合其余SSE／HTTP／CLI／JS、冷读及所有格式；真实下载／浏览器留集中验证。验证：停止。 |
| P4-11 | §5-M14 | answer_source／continuation_view／turns：唯一可核原答直接按本轮范围供正文、事实、方法、限制、未完项与成员；取消必须rewrite_answer先只选源、下一轮submit_answer，以及prepare／重选／强制分页。 | 公开terminal合同、实际SDK、authorize_rewrite、正常／B／审核／失败、原答控制及冷恢复。 | 只改表达在同次终稿交付、计算计数不增；真多解仍准确选择／原卡，显式详情读取仍守读权，不保旧两轮作者或转发工具。 | 实施闭合（静态）：submit_answer同次接受准确source_answer／scope／audience及正文，主／B／审核共同使用实际提供的完整原答或准确历史位置；多候选沿原选择卡，显式详情仍守原读权。清除演练ScriptedClient最后一个rewrite_answer两轮作者，所有调用直接提交当前终稿；原多解、远距错选、容量拒绝、局部B修复、失败不留绑定及冷热原答程序保留，无prepare／分页握手或转发。验证：停止／未验收。 |
| P4-12 | §5-M14／用户链C04–C12 | 准确续问／累计／远距引用：选择真实业务／AA／本轮必要成员，A交甲、B补乙、C累计取实际正式组成，原答partial／answered标签不代成员证明。 | history_origins／answer_source、主／审核取材、业务owner、换源撤回、冷读和终稿。 | 短继续承接相关未完项，独立新题不继承所有旧缺口；已有prior_delivery引用不自动升级完成；找不到原答准确缺口，不取latest／标题猜。 | 实施闭合（静态）：history_origins按规范原文及准确AA组织业务／正式成员，answer_source与continuation_view仅提供本轮相关事实、方法、限制和实际补交；短继续不假造读回，新题不带入全部旧缺口。原A→B→C累计、远距／同标题真多解、partial仅内容续问不升完成、源变／撤回与冷压缩后准确读回程序已迁；旧标签／prior_delivery不授完成或计算权，找不到原件具名缺口。验证：停止／未验收。 |
| P4-13 | §5-M01／M14／§8 | compact与原答恢复：先保存逐SHA完整轮次／AA／工具配对，实际缩短上下文；按本轮供必要历史与证据，去重复原答／执行上下文副本，不丢有效否定／修订或必要反证。 | compact、源分页／complete_reads、RequestFrame、主／辅助SDK、history／confirmation及cold Context。 | 压缩后精确改写／历史对照／确认幂等读同一档；摘要不变原文／事实权威，单短轮不伪造可压缩，不用历史前N字符静默裁义务。 | 实施闭合（静态）：compact先逐SHA保完整轮次／工具配对／AA，再在安全用户轮边界实际缩短历史；短单轮不制造可压缩结果。主／C14／B／审核按本轮供必要历史和反证，不以前N字符裁原问；主原问和准确原答改同次messages引用去重复。原连续压缩、最旧档／晚更正、相同tool ID不同内容、原件保存失败、确认原问冷恢复及推理续传程序保留，完整原件不改、摘要不授事实／执行权。验证：停止／未验收。 |
| P4-14 | §8存量状态 | 历史AA／原请求／源／结果作为数据原字节可读；活动旧计划只承接可核请求、来源、真实确认与已发生结果，不默认转换旧执行权或回放副作用。 | AnalysisState序列化／load、Workspace、confirmation检查点、原件／AA reader、RunStates。 | 存量迁移原子、幂等、失败回滚；无法证明可恢复动作明确中止／需新请求，不伪完成；无旧plan loader／作者／执行fallback或通用迁移运行器。 | 实施闭合（静态）：历史AA／回执／源版／规范prefix原字节保数据，当前只消费可核派发／源版／确认，不加载旧计划或补执行权限。AnalysisState首次移出未知／退休字段及显式reset先按原字节SHA封存于session archives，当前序列化不保旧字段；保存／封存／回读失败恢复旧文件并去新残件，读坏原件不能用新空状态覆盖。load／save／reset保既有project属主并拒session／archive软链越主；原readonly协议／缺原件／冷恢复与新原子幂等程序齐，旧stage仅注解。验证：停止／未验收。 |
| P4-15 | 用户链§4／§5-M18 | 跨入口／冷热链迁同一合同：CLI、同步／流式、Web上传／原卡、直接组件、错误恢复和分支共享当前请求、真实结果、正确原答及公开终态。 | REPL／agent_manager、chat／resume／uploads／sessions／artifacts、实际浏览器与持久对象。 | 同会话刷新／重启／导出及分支历史语义一致；父答案不自动授分支事实，HTTP-only不代浏览器／picker／下载；无文件局部通过不代数据链。 | 实施部分：CLI resume身份修复，HTTP／宿主导出与准确恢复主干已切。剩余：闭合同步／流式／直接／原卡／分支／冷重启用户链，不用HTTP-only替浏览器。验证：停止。 |

### 3.5 P5 外围完整退出、材料／配置及每个测试族的具体迁移

所有者按各行现有功能归属迁，不按目录整包删。P5-01–P5-13是生产／材料职责；P5-14–P5-28是本包必须同时迁好的独立验证程序与原判据，当前不启动行为测试。

| 任务 | 设计来源 | 具体执行／修改／删除 | 必须迁移的消费者 | 交付与完成判据 | 状态：实施／验证 |
| --- | --- | --- | --- | --- | --- |
| P5-01 | §6第1项／§5-M06／09 | 完整退出通用待办：task_create／get／list／update、普通依赖／CRUD、TaskManager运行控制／持久读写、tasks API、侧栏、CLI和专属测试；清剩余导入、状态、效果和publication清任务接线。 | Registry／SDK／发现、Loop／Context、UI／REPL、项目／会话加载、测试作者。 | 不恢复已删除文件／禁用转发；运行进度／停止由RunStates，交付由回执／AA；历史任务仅存档，接口404本身不代保留能力验收。 | 实施闭合（静态）：通用task生产者、Registry／SDK／发现、TaskManager运行持久、tasks API／侧栏／CLI和专属CRUD测试已退出；当前运行／停止由RunStates，交付由实际回执／AA，不保转发。原共享停止／迟到／恢复迁具名run原身份，结果／错误引用及暖冷原卡迁真实producer／export，外围共享权限／历史／存储已按P5-19／20／27承接；原任务仅原件数据，404不计保留能力通过。验证：停止／未验收。 |
| P5-02 | §6第2项 | 完整退出MCP：add／enable／disable／delete／list_mcp_servers、call_mcp_tool、动态schema／工具注册、连接／生命周期、Agent／Web／CLI管理及仅供MCP的配置／依赖／测试。 | 启动导入／Registry、模型schema／发现、配置加载、预检、管理UI／API和命令。 | 启动及新请求无远端连接／动态注册／旧目录占位／禁用备用链；保上传、SQL、当前本地工具和原LLM传输，不按包名误删仍有活职责的依赖。 | 实施闭合（静态）：Registry／发现、Agent／Web／CLI及config／bootstrap／依赖／预检无MCP连接、管理、动态注册或默认功能开关；混合Web旧写界面／样式已退。两个隔离程序删除退休MCP_ENABLED占位，实际启动变量与31个仍有具名输出属主的证据变量保留；未知远端工具不获本地能力。验证：停止／未验收。 |
| P5-03 | §6第3项 | 动态Skills安装／load／unload／enable／disable／delete、会话loaded状态／注入、全局配置及Web／CLI管理和专属测试退出；静态list_skills只读受版本控制材料目录与实际身份。 | skills catalogue、skill_tools、prompts／context、Registry／SDK、管理路由／JS、配置。 | 必要方法可发现／按需读取，静态目录源文件／SHA一致且可真实为空；无enabled／loaded效果宣称、动态服务或旧生命周期转发。 | 实施闭合（静态）：method_catalogue静态目录／精确path和SHA→list_skills／GET skills／CLI／受控read_file→catalog binding v2／native／审核／AA与冷reader；无加载／启用／安装／自动注入或状态占位。global_capabilities与runtime_extensions保正常／真实空集合、文件变更／错SHA／缺目录／读拒／坏元信息／越路径等原程序，UI只读材料。验证：停止／未验收。 |
| P5-04 | §6第3项／§5-M01 | 静态材料内容同步：full_report／ecommerce等SKILL与catalogue说明移除tools_required强制调用、Block必问、报错求用户指导、强制完整报告／假设流程；保可选方法及前提。 | 受控材料／哈希、实际注入／只读目录、模型提示、业务确认及测试期望。 | 简单统计不被材料拉成全流程；技术错误反馈真实合同并在范围内修正，实质业务歧义才原卡；不因保材料重建动态Skills或规划器。 | 实施闭合（静态）：full_report／ecommerce材料已去tools_required、强制Block／报告／假设及报错求指导；实际消费者是静态catalogue与受控read_file，无动态装载／自动注入。 验证：停止／未验收。 |
| P5-05 | §6第4项 | 知识写入／规则管理退出：create_knowledge_item／update_project_rules、知识创建／更新／删除／弃用／恢复API／管理UI、经验确认等写链及只供写入的状态／缓存／测试。 | knowledge_tools、management／capability_admin、CLI／Web、效果合同及配置。 | 保search_knowledge／retrieve_knowledge_context／show_project_rules、必要只读参考及EvidenceStore；共享只读模型／索引不整包删，资料维护归版本控制／受控运维。 | 实施闭合（静态）：KnowledgeLibrary仅get／list／search，management知识路由只读；模型、CLI／Web、效果合同无知识／规则写入链。EvidenceStore及受控参考索引保留。 验证：停止／未验收。 |
| P5-06 | §6第5项／§4.1 | 自动长期记忆create／list／extract候选、confirm、晋升／拒绝／弃用、管理API／UI、自动注入／检索兼容及后台存储运行链全退出；解除EvidenceStore索引顺带抽记忆的耦合。 | knowledge/retrieval／models／sqlite、context／prompts、session索引、管理／CLI、配置与测试。 | 连续会话／完整历史／压缩／显式当前偏好／确认和证据索引保留；旧记忆数据不自动变当前规则／许可／事实，不能为历史字段恢复MemoryStore。 | 实施闭合（静态）：知识／检索只发现user／import受控参考；MemoryStore、抽取／确认／晋升／管理／自动注入和后台链已退，EvidenceStore只索引并回查原会话。旧记忆作为历史数据不进入当前检索／规则／许可／事实；管理混合程序、sqlite无memory_items、真实原消息索引及当前上下文／压缩／偏好消费者保活。验证：停止／未验收。 |
| P5-07 | §6第6项 | 通用文件助手收敛：删write_file／edit_file、任意路径写／编辑／递归扫描合同、权限、效果和适配；read_file／list_files仅当前有权选定来源、真实工具原件、受控产物和静态材料。 | file_ops、Registry／SDK、operation/effects、目录／元信息、页读取、历史证据与导出。 | 分页／精确SHA／当前读权可核；目录可见不授权内容读取或计算，A许可不读B、不能遍历整工作树；必要产物由真实工具／图／受控导出写。 | 实施闭合（静态）：write_file／edit_file及任意写／编辑／整树扫描合同、权限、效果／适配已退。file_ops目录只枚举C14选定来源、当前session受控产物／成功回执原件和静态材料；路径含session／遍历守界。read_file原UTF8分页、Unicode／CRLF／精确SHA／续页及允许／禁读、同值备用文件不打开、实际后继、快照损坏和冷读／导出程序保留；目录不授内容或计算权。验证：停止／未验收。 |
| P5-08 | §6第7项／§5-M17 | 删除仅data转发的export_output工具／schema／SDK／CLI／权限效果接线和别名专属测试；全部调用者直接迁export_data，不保wrapper／旧参数转发。 | data_io、工具发现／提示、operation绑定、应用导出、测试作者和当前文档。 | CSV／Excel／JSON原值、无损／时间及类型说明、字节／路径／回滚原合同保留；报告／会话MD／HTML等仍取精确AA，不把别名退出当删除导出。 | 实施闭合（静态）：所有生产调用直接使用export_data；Registry／SDK／CLI／权限／效果中无export_output别名或wrapper，原格式／原值／失败回读程序保留。 验证：停止／未验收。 |
| P5-09 | §6第8项 | 项目／对象UI仅保空间新建、列表／选择与会话分组；删项目重命名／删除、已有会话跨项目搬迁／解绑、独立管理面板及API／CLI／别名／专属测试。 | objects路由、project／session状态、app.js／模板、REPL／命令、源／历史绑定。 | 新会话选空间，现有归属不借管理改写；稳定命名空间、源版／血缘／隔离保留，业务目标与来源对象属主不因文件名objects被整删。 | 实施闭合（静态）：ProjectManager只保创建／列表／定位／新会话登记；objects仅GET／POST projects，AgentManager拒改既有归属，CLI选择项目新建Loop，无搬迁／解绑／重命名／删除入口；AnalysisState直接load／save／reset也拒既有project改绑，默认reset保所属并封存原字节。 验证：停止／未验收。 |
| P5-10 | §6末段 | 只读元信息合同直接切换：保file contents／entries、datasets／transform_history、静态方法目录及真实空集合；删mcp_servers／mcp_health、动态Skills loaded／enabled的生产／schema／native／状态和读取者。 | list_data／file／skills、交付声明、catalog快照／产品、审核／AA及冷reader、Web／CLI。 | 元信息无dataset_inputs／计划／任务也可正常交付；目录／缓存不授内容或远端权限，无空表／未知状态兼容占位；历史原件保数据性质。 | 实施闭合（静态）：file entries／contents、datasets／transform_history和静态skills合同、绑定v2、native／审核／AA／UI／冷热reader直接切当前字段，无MCP或loaded／enabled回退。目录原程序归受控初始namespace、实际C14空／选定范围、跨会话派发、真实新派生及持久源变；删plan／step空字段断言。冷读空范围仅核同一派发／结果／范围原件，不恢复隐藏数据；保会话非空、元信息不改／AA原字节及真实已知空命名空间程序。验证：停止／未验收。 |
| P5-11 | §6删除闭包／§8 | 配置／依赖／启动预检同包清理：删除仅服务退役功能的配置字段、环境变量、初始化、后台线程／连接、功能开关、依赖和各消费者；不保无用途占位。 | config、bootstrap／Registry、CLI／Web设置、dependency_preflight、runner声明变量／fingerprint。 | 以当前活属主的完整隔离集合冻结，不为历史31字段数保虚假配置；workspace／sessions／原件、来源权限和预算隔离不减；不影响其他活消费者。 | 实施闭合（静态）：config／resolver、启动／Registry／Web和dependency_preflight／pyproject无退休MCP／记忆／动态Skills配置、初始化／线程或依赖；保实际模型容量／预算和Workspace／Session／知识证据路径。runner完整隔离变量逐一有当前证据输出属主，未为历史31数留假变量；launcher程序改核整个环境键的恢复及失败分支，不仅固定字段数，不输出凭据。验证：停止／未验收。 |
| P5-12 | §5–8／§6删除闭包 | 当前能力文档／材料与实现同包：README、三PRD、两设计、验收导航、TESTING／操作规程、公开schema／目录说明同步保留／收敛／退出；唯一计划只维护任务／当前证据。 | 用户可见说明、提示／SDK说明、测试入口、原180／77当前导航与已批准范围映射。 | 不再宣称自动经验积累／动态MCP／待办／任意文件助手；原需求／数值／历史行不改成通过，批准退出和实际实现／验证分开。 | 实施闭合（静态）：README、三PRD、当前能力与验收／测试入口、配置／依赖及用户手册同步无强制计划主循环和已批准外围取舍；当前导航按实际Registry／只读目录、资料／静态方法及真实上传入口。手册删除不存在的领域切换注入步骤，CLI/data说明改为选定文件后按本轮授权读取；原180／77和历史失败不改PASS，唯一计划继续区分实施、静态核对及待验。验证：停止／未验收。 |
| P5-13 | §8／§1.2 | 整体瘦身按实际职责：核源／范围／证据／资格重复实现、孤立helper、动态导入／回调／旧字段／持久loader是否仍裁新请求；必要职责归原属主后立即删退休代码及接线。 | 所有改动生产者、公开／直接／回退／恢复／持久消费者、测试；包含迁目录后的新增文件。 | 用完整调用链、实际请求／产品与反证证明退出；Git差异按整个职责范围计净变化，移动目录／文件变小不算闭合，无删行／删测试百分比目标。 | 实施部分：多处旧setter／角色回调／裸读取wrapper已随消费者退出；556个生产／测试Python文件的语法、本地模块及公开导入名静态核清，残留object_manager与H formal_plan helper直接迁当前属主，未恢复转发；两处外部换版程序按真实source_units导入。剩余：按实际调用链归并源／范围／证据／资格重复职责；不按名字或全库命中盲删活helper。验证：停止。 |
| P5-14 | §7第1族 | 迁test_native_publication_statistics／models／time_series／grouped_analysis／transforms／effects／products：去强制计划夹具，保每种真实方法／模式、数值、有效／排除样本、源版、适用条件、图／效果原件。 | 真实工具→派发binding→native／products→AA／持久reader；按原77／PRD逐模式映射。 | 分布／相关／A-B／DID／ML/SHAP／时序拟合预测／EDA多源／变换／模拟等原独立oracle不改；metrics路径错误先对实际结果归因，不靠改数求绿。 | 实施部分：成熟方法族及当前入口／原件准备程序已迁；共享native_method_call参数改tool_name，避免吞掉真实name=；ML坏输入迁真实派发并逐故障核原错误码、零训练保存／成功回执，退出裸调早错。载入预览的原缺失值判据已归显式质量生产者，补载入／冷恢复不触发全量profile的程序。剩余：逐其他原方法／模式／输入／oracle核未闭消费者，分宿主存储、模型调用和故障；不机械扫全库add命中。验证：停止。 |
| P5-15 | §7第2族／§1.3回执前置 | 迁test_execution_authorization及C14/local permission族：替换首批allowed_contracts／参数先验清单观察，使用实际独立范围请求与宿主派发；固定作者只能回答自己用途。 | 正常／直接／SDK、分轮、scope、实际工具次数、原回执／效果；不改黄金主响应。 | 合法后继／技术修正／跨轮通过，越源／版／窗／副作用、n10→11仍拒；缺帧／未知／拒绝无效果，目标前置已到达而非helper先错代签。 | 实施闭合（静态）：execution_authorization／c14_closed_refusal／allowed_drift及local范围程序使用实际独立C14与封存派发，保SDK直接／流式、分轮与技术修正、未知／拒绝／原件和真实owner故障、预算／取消、n10／11、禁读与原卡限制。源变为真实持久11行／999且先核原identity失效；许可旧版不授新版，零执行，独立知识与未完成计算分别核终态；未加全局磁盘核、改黄金响应或改权限政策。验证：停止／未验收。 |
| P5-16 | §7第3族 | 迁test_stage3c0b_execution_scope及scoped_workspace_*：保真实Workspace／Python／SQL／多源／synthesis／子表／跨会话／错版／原始读取域，去TaskManager活动游标与planning载体断言。 | 当前请求／C14、Context冷热、Workspace真实存储和权限、直接入口。 | 正例真实计算／读原件，负例在目标读取边界拒绝；宿主存储和模型执行分责，不能统一提前error代全部安全反例。 | 实施闭合（静态）：execution_scope／scoped_workspace族无TaskManager／planning／synthesis阶段权源；真实C14／Registry的正常、直接、流式、跨session／project、子表／多父、错误／恢复与不可伪造Scope消费者已迁。原42／84独立Python读值、空域／隐藏读的真实子进程到达、解释的只选源／双源关系、模块影子body断言保留；旧mode/status占位去除，实际源变先证磁盘99及旧identity失败。验证：停止／未验收。 |
| P5-17 | §7第4族 | 拆迁test_stage3c0b_plan_contracts：保六图／实际参数／来源／方法／真实上限／业务变更独有断言，移到新正常链；删除环、步骤编号、DAG配额等纯结构断言。 | 现Registry／工具声明、业务owner、实际回执／产品及正式范围，全部原独立输入／oracle。 | 一项原业务断言有明确新落点／对应模式；不能整文件按plan名删，也不能为原结构正例恢复计划接口。 | 实施闭合（静态）：原六图必要义务及M03实际六比较／六图分别迁当前声明和正常SDK／产物／冷导出链；参数、原作用域修订及独立数值保原方法族、core_business_scope和source/window当前链。1／4／16输入、17／重复／隐藏源反例经真实Python派发；纯环／步骤编号／DAG配额已退出，不恢复计划工具、别名或结构正例。验证：停止／未验收。 |
| P5-18 | §7第5族 | 退役test_stage3c0b_workflow_projection的自动任务投影／同plan重用tasks专属断言；把实际计算、前序依赖、一次副作用原独有断言先迁Loop动作／回执。 | 真实前序→实际工具→产物／效果／终态，原正反输入与故障边界。 | 不保空projector或测试专用旧作者；迁移后的反例确实能推翻错误依赖／重复作用，旧结构删除不伪称方法通过。 | 实施闭合（静态）：旧自动workflow投影和同plan生成tasks专属结构已退；原12／15数值与两次Python完整原件移到当前Loop。实际前序／一次效果归native_business_contracts同响应及分轮链、execution_authorization省略／显式default去重、M04真实比较；补真实变换参数失败→两个后继零执行→兄弟12→同许可修复240。原单／多父持久写失败事务继续硬停且保快照。验证：停止／未验收。 |
| P5-19 | §7第6族 | 迁test_task_reconcile_completion_owner、test_n2_task_lifecycle_projection、test_publication_task_closure：去task complete／publication清任务断言，保真实结果、fresh原件、取消／超时／未知在途／一次效果及公开终态。 | 回执／RunStates／AA／正常与故障恢复，不注入task状态造完成。 | 已计算结果与partial准确，旧步骤／同值不能借用当前证明；新正常入口及冷持久消费者保原失败可检出性。 | 实施闭合（静态）：旧task complete／清任务／fresh字段专属断言已退；保真实回执／派发／持久源证明、AA业务状态与RunStates分责。task_lifecycle、architecture lifecycle、run_state_heal／stop_target、实际超时及answer_targets原程序承接partial准确保存、取消／未知／一次作用／并发追加；补迟到5类终态不可覆新终态／无活动owner不可finish、finalize只在原锁内一次、旧SSE尾零历史追加。验证：停止／未验收。 |
| P5-20 | §7第7族 | 拆test_n2c_task_result_references、test_task_manager_scope／versioning等混合文件：通用CRUD／实例／版本专属功能随批准退出删，结果错引用／坏SHA／跨域／源版等核心安全断言迁实际新载体。 | 真实派发／原件／operation／公开读取／当前作用域，不按旧文件名整删。 | 每个保留核心反例到达原目标边界；批准产品退出单列，不能以404／unknown tool算保留能力通过或恢复通用TaskManager。 | 实施闭合（静态）：通用CRUD／实例／版本专属功能退出；混合结果引用迁confirmation_result_references的真实producer→原卡→导出／统计→暖冷resume，保10／20／30、缺必要导出、坏原件SHA及新SDK ID重复效果断言。core_business_scope／filter_scope_proof／cold workbench保错请求、跨会话同字节和实际源版反例。result_reference不再取最后一条回执，多实际回执共路径须用已有具名回执读法，否则报歧义；重复真实派发各原件与证据统计不丢。验证：停止／未验收。 |
| P5-21 | §7第8族／§1.3假设尾链 | 迁test_hypothesis_delivery_lifecycle、test_hypotheses、test_slice3_hypotheses：替换plan／step／task断言，保完整命题、H20／30真样本、支持反证两顺序、H12下一步、换版局部失效、旧AA不变与一次审核。 | 候选→真实统计／检验→原件→正式保留集合→工作台／冷读，旧helper独有断言迁同次审核链。 | 趋势与比较原证据实际保留，弱方向不能证明强命题；不能只状态单测通过或改提示模板签全生命周期。 | 实施闭合（静态）：test_hypotheses／slice3_hypotheses／hypothesis_delivery_lifecycle已沿实际候选／派发／测量→一次审核→正式成员／正文／工作台→暖冷／导出；H01—H12独有命题、0.4／4与4／20与30／120与130、双到达顺序和真实源／原件故障保留。旧H03元数据按原SHA只读，不授旧执行权；省略／空产品及冷读实际MD／HTML下载已接。验证：停止／未验收。 |
| P5-22 | §7第9族 | 迁test_n2c_m04_split_admission：保候选N轮、真实统计／检验N+1轮各提一次、同范围继续和实际前序，删除只保批次动作清单的作者假设。 | 主／C14用途、真实tool calls／回执／效果、同批与分轮。 | 统计确实运行且不重复，后轮合法动作可执行；旧许可不能扩大窗口／来源或重复副作用，误拒／越权成对可检出。 | 实施闭合（静态）：M04原候选／窗口输入直接走正常HTTP和真实SDK：初始只派load的一次C14，候选N轮与真实检验N+1及合法后窗继续；核实际封存参数、三行原10／20／20及sum50、四个窗口原比较和一次审核／AA。显式越窗零执行，重复候选只保一次实际回执及already_executed事件，不恢复两次物理作用或首批清单。验证：停止／未验收。 |
| P5-23 | §7第10族／EVD-01–08 | 迁test_evidence_receipts／projection_contracts／store：旧step/task载体改真实不可变派发与原件；补无研究登记自动留证、完整结果恢复、坏SHA／错版／跨域／重复callID、索引与事实分层。 | 实际授权与工具→完整结果／hash→段落证据／AA→压缩／冷读／导出，证据索引自动化。 | 先证真实前置已到，再核原件／引用；研究注解／置信度不授事实；未在旧批收集的store不冒充已验，内存／存储故障可真实检出。 | 实施闭合（静态）：evidence_receipts／projection_contracts／store与auto_index按真实C14／不可变派发／完整结果及SHA→段落／AA→压缩／暖冷／导出迁移；缺件／错SHA／版本／域、长及重复callID原值、无研究登记自动留证与索引原件失效均有当前程序。重复AB保每回执原检验；source故障先证实际原件／生产到达，未把index或研究注解当事实。验证：停止／未验收。 |
| P5-24 | §7第11族／§1.3续问与保存 | 迁test_shared_contract_normal_chains／unknown_first_answer_review／completed_business_continuation：保有用咨询、零成本合法、缺必要净值不完成、换源／撤回只改对应、准确原答零重算和冷读／导出。 | 正常应用链／原卡／真实原件／AA／当前终态；事务底层与runtime各按原职责观察。 | 已有prior_delivery不凭标签升级完成；底层OSError核回滚／抛出，runtime核准确未发布和旧AA不变，不靠旧helper返回形状改生产语义。 | 实施闭合（静态）：shared_contract正常上传／原卡／零成本与缺净值、源换版→具名窗／撤回→同答改写／冷导出，unknown-first无据事实与真实0，completed-business短继续／partial／累计原问均迁当前链；M01—M06原独有输入、M05六问及M06三原卡分属现程序。局部图／行内源提交前实故障保持可保原组成，同AA冷导出；底层OSError与runtime未发布／原AA不变按真实边界分责，不改oracle求绿。验证：停止／未验收。 |
| P5-25 | §7第12族／REC／HYP | 保recommendations／conditional_action、trust inspector／workbench独有断言，合并重复投影观察；新增或迁移两类建议的实际正式内容尾链。 | 依据／缺口、字段／区分方法、就绪性、完整AND／未来窗／验证停止、相同AA及原件身份。 | 推荐与已执行分开、不保证因果收益，用户不要建议有效；状态／JSON里存在不代正文／工作台可用，故障仍能推翻相同结论。 | 实施闭合（静态）：recommendation_delivery、H12、trust inspector／workbench均沿同AA原已审span与真实依据；两问题不同分析建议、完整未来窗AND／验证停止／阈值待核、虚假保证局拒／不要建议／不授Python及源变、冷热导出原文有程序。工作台旧三分区数断言改核正式建议独立展示且未执行；两源变反例改真实持久写／原身份失效及cold，准确AA导航保留。实际浏览器可用性待集中验证。验证：停止／未验收。 |
| P5-26 | §7第13族／§1.3原件不足 | 旧分类器／退休公开工具／兼容作者专属测试退出：原否定／混合目标／历史承接／数值／权限独有oracle迁新普通入口；已退O01不重列待删。历史ZIP／preimage缺失单列证据不足。 | 固定作者／component helpers、真实请求／工具／审核用途及持久读者，不读取主客户端私态生成预期。 | 无等价业务断言不得盲删，不为缺原件改SHA或伪造通过；旧协议作者不能兼答新用途，未到目标不能以任意早错代签。 | 实施部分：退休作者／分类生产路径已退；AppClient、golden、runtime_modes、R4、S5、single_review、slice3、stream cleanup、unknown-review九处旧咨询协议备用分支已删，当前主／审核及故意坏审核反例保留。剩余：核其余目标边界；缺artifacts/n2-request-delivery-20261105-r1/real-originals.zip，对两访问点具名原件不足跳过，恢复原件后仍须迁原提议参数／scope消费者；不重造、不算通过。验证：停止。 |
| P5-27 | §7第14族／§6 | 外围管理测试逐原77变更表退休：区分批准退出专属输入／功能断言与共享核心权限／原子保存／证据／历史／导出断言，后者迁完才删对应混合实现／测试。 | 24原入口、保留／收敛文件／Skills目录／知识／项目空间、配置／预检／UI／CLI。 | 原输入／历史失败和原77行保留，批准退出不记修复通过；不为删测试而保备用实现，不遗漏保留功能的真实正常与负例。 | 实施闭合（静态）：按原77变更表逐24外围入口退出专属CRUD／动态配置／写管理程序，参考／规则／证据索引、静态目录／读取、项目新建／列表／新会话选择、实际权限／原子保存／历史／导出独有断言已迁。补漏test_project_manager退休绑定／解绑消费者，改真实已保存新会话登记及幂等／错属主负例；history旧object_name写别名和无消费者的通用改元数据入口直接删除，普通保存保原项目且拒改绑，原件不变。验证：停止／未验收。 |
| P5-28 | §7末段／§8 | 测试去重与成本：逐输入／模式／oracle／故障可检出性证明等价后合并重复观察／构造；核H01—H12用户尾链、浏览器、持久读取及原方法独有断言不会被低层存在替代。 | 现有runner／collection／events／原件／JUnit／外层退出、冻结与独立运行身份。 | 不设删除比例／测试数量门；局部／历史批不拼完整资格，collector不是PASS，失败／阻断／未到／未执行分列；成本仅报实测范围。 | 实施部分：部分等价观察和现runner已复用，无删除比例目标。剩余：停止无边界横向夹具改写；按输入／模式／故障可检出性合并，核H01—H12及浏览器／持久尾链。验证：停止。 |

#### P5-14 的方法／模式核对范围

本表是需要实际迁绑定／适配／oracle的具体方法族，不授权改算法或缩小原声明模式。每个仍在范围内的原77条目、参数枚举和原独有输入／数值／容差，在对应方法族落当前具名见证；不以仅保工具名称或通过一个模式代整族。

| 方法族 | 必须保留的模式／路径 | 必须保留的独立边界与原判据 |
| --- | --- | --- |
| 加载／存储／导出 | CSV／TSV、Excel、JSON／JSONL、SQL只读快照；同名／异名换版与失败保旧；数据CSV／Excel／JSON和原报告格式。 | 票据／原字节／版本／父源、原值／类型说明／时间精度、真实下载、写入与回读失败回滚；不保export_output别名。 |
| 清洗／转换／变换 | 七种转换及auto，六缺失策略、三IQR；filter/select/rename/sort/group_aggregate/resample/pivot/merge；D/W/ME/QE/YE及四种merge。 | count／size／nunique分开、全缺失SUM未知；坏值／坏日期／有效及联合排除、父源／粒度／基数、宽长pivot、结构参数优先级及实际效果。 |
| 描述／分布／相关 | 描述完整事实组；分布原线性分位数、ddof=0及偏度／峰度；pearson／spearman／kendall完整矩阵与每对有效数。 | 无观测／退化／常数／非有限为原合同的未知／部分完成；普通自相关对角线与常数Kendall未知区别；不暗删弱／零相关。 |
| A/B／DID | auto／ttest／mannwhitneyu／chi2，分析单位与sum／mean；DID四格原估计。 | 独立单位／配对、原CI／p值方法；缺格不补零、小样本只点估计、零方差不造显著，两期不能称平行趋势已验；既定原数值／容差保持。 |
| 拟合／预测／时序 | curve原power／exponential／logarithmic、长宽表、zero_values exclude／keep、value_scale三模式、成熟度／权重／敏感性；forecast auto／backtest；时序原方法。 | 原尺度与原值、完整序列／365点等原见证不截断；有序回测与验证未知边界，simple／prophet退休别名仍拒；不把拟合或raw自相关升级已验证预测／季节性。 |
| 分类／回归／归因／SHAP | classification auto／logistic／rf；regression auto／linear／rf／gbrt；原holdout／CV；SHAP auto／regression／classification及原归因模式。 | 实际模型／训练回执／来源版，原标签／正类统计、每类／宏平均、逐类SHAP等权聚合；错模型／版本／方法前提拒绝，不授业务好坏或因果。 |
| EDA／分组／分解 | 漏斗原三算法及auto、cohort日历／月龄、分群原模式、TopN、分解sum／mean、因素分析与多组完整结果。 | 漏斗时序／去重／零分母，cohort完整年龄轴，缺席组均值null而权重0，负变动用原分母，TopN真实排序／列序／原值，因素推断／单位／样本局限保持。 |
| 模拟／情景 | sensitivity／predict／optimize原三模式与算式／模型前提／约束。 | 零基线、唯一字面分组／歧义拒绝、完整约束；优化仅候选非数学最优，算术情景非干预收益，不新增优化器。 |
| 多源／Python／图 | independent 1—16输入、synthesis证据消费；受限Python真实输入／执行／重放；当前真实图模式／字段／目的。 | 全部输入／父版本／血缘、独立失败、禁止synthesis回原表；任意stdout非事实；正式图必须真实原件／同源窗，探索图不冒充必要证据图。 |

## 4. 设计逐项覆盖与具体任务去向

以下“覆盖”只说明设计要求已转为可执行任务，不表示代码已迁完、全面源码审核或行为验收已完成。§5／§6／§7 的每个原表行保留名称和顺序，防止阶段标题再次代替细项；没有只写“以后读设计补齐”的空行。

### 4.1 核心设计跨模块条款

| 原条款／明确决定 | 具体任务／保留边界 |
| --- | --- |
| §1.1 诊断七类：首批许可／强制计划／机械登记／输出重写分母／证据登记／重复上下文／旧结构测试 | P1-01、P1-04、P1-06、P1-09–P1-14；P2-04–P2-08；P3-01–P3-09；P4-02、P4-11；P5-14–P5-28 |
| §1.2 重构边界：职责链替换、成熟算法保留、无新运行层 | P2-01–P2-15；P5-13–P5-14；§1–2禁止扩设计的边界 |
| §1.3 回执测试未到／假设证据未保留／旧交付partial／保存helper／原件与metrics路径 | P5-15、P5-23；P3-15、P5-21；P4-12、P5-24；P4-08、P5-24；P5-14、P5-26。按原件分类，不自动重开旧候选缺陷 |
| §2 五类属主及统一主循环／按需上下文／无机械七调用 | P1-01–P1-16、P2-01–P2-09、P3-01–P3-22、P4-01–P4-15；属主与具体消费者已在各任务列明 |
| §3.1 许可身份／范围字段、明确限制、合法后继和参数修正 | P1-09–P1-12；P1-14；P5-15、P5-22 |
| §3.2 请求、来源、前序方法、副作用预算四项守卫，独立兄弟／恢复／失败止损 | P1-07–P1-16；P2-09–P2-13；P4-09、P4-14；P5-15–P5-16 |
| §4.1 自动原结果、统计值与注解、索引／记忆解耦、事实适配／段落绑定 | P3-01–P3-09、P3-17；P5-05–P5-07；P5-23 |
| §4.2 完整命题／真实检验／一次审核关系／多状态／公开／版本 | P3-10–P3-17；P5-21–P5-22 |
| §4.3 两类建议／同证据资格／无新Agent | P3-18–P3-22；P4-06；P5-25 |
| §6 删除闭包、原77状态标记、共享核心断言、只读元信息新范围 | P5-01–P5-12、P5-27；P4-14；不保空目录、未知动态状态和转发 |
| §7 旧输入／独立oracle、H01–H12、等价去重／无数量门 | P5-14–P5-28；§5验证阶段执行既有入口，不为每行新建测试平台 |
| §8 全消费者迁移／旧权退出／净减，历史与活动状态原子迁移，分层完成／授权 | P2-04–P2-09、P2-15；P4-08–P4-15；P5-01–P5-13、P5-28；§5–7 |

### 4.2 核心设计 §5：模块保留／合并／删除

| 原表行 | 原事项 | 本计划具体任务 |
| --- | --- | --- |
| 5-01 | 主 AgentLoop、Registry、当前上下文 | P1-05、P1-06、P1-13、P1-15、P4-13、P4-15 |
| 5-02 | request_context／request_requirements、start／continue／replace／withdraw | P1-01、P1-02、P1-03、P1-04、P1-08、P4-12 |
| 5-03 | execution_authorization／local_analysis_permission | P1-09、P1-10、P1-11、P1-12、P1-13、P1-14、P1-16 |
| 5-04 | analysis_plan_contracts 中交付类型、method 参数、business scope、result fields | P2-01、P2-02、P2-03、P2-15 |
| 5-05 | analysis_plan_contracts 中强制 DAG schema、拒环／步骤配额／formal_plan_required | P2-04、P5-17 |
| 5-06 | workflow_projection、commit_analysis_plan 普通计算建任务／推进 | P2-05、P5-18 |
| 5-07 | execution_scope 的 TaskManager 活动任务／阶段／游标选权 | P2-06、P2-09、P2-10、P2-11、P2-12、P5-16 |
| 5-08 | load_execution_plan 与任务 fresh／complete 作为事实必经证明 | P2-07、P3-01、P3-02、P3-05、P3-06 |
| 5-09 | TaskManager 的分析完成、结算／publication 清任务 | P2-08、P4-09、P5-19、P5-20 |
| 5-10 | 回执、原件、facts／native／products／研究记录／证据索引 | P3-01、P3-02、P3-03、P3-04、P3-05、P3-06、P3-07、P3-08、P3-09、P5-23 |
| 5-11 | hypotheses／假设检验与工作台 | P3-10、P3-11、P3-12、P3-13、P3-14、P3-15、P3-16、P3-17、P5-21、P5-22 |
| 5-12 | 分析建议／条件行动导航与展示 | P3-18、P3-19、P3-20、P3-21、P3-22、P5-25 |
| 5-13 | publication 全路径 | P4-01、P4-02、P4-04、P4-05、P4-06、P4-07、P4-08、P4-09、P4-10 |
| 5-14 | 精确原答与 continuation_view | P4-11、P4-12、P4-13 |
| 5-15 | 数据加载自动全量 profile／解释／跨表探索 | P1-07、P1-08、P2-14 |
| 5-16 | 数据方法／多源／受限 Python／真实图／SQL | P2-02、P2-10、P2-11、P2-12、P2-13、P4-03、P5-14 |
| 5-17 | export_output 的纯 data 转发分支 | P5-08、P4-10 |
| 5-18 | 确认、票据、预算、提交事务、冷恢复 | P1-08、P1-15、P1-16、P3-03、P3-07、P4-08、P4-09、P4-14、P4-15 |

### 4.3 核心设计 §6：外围删除／保留

| 原表行 | 原事项 | 本计划具体任务 |
| --- | --- | --- |
| 6-01 | 通用待办与任务管理 | P5-01、P2-05、P2-08、P5-19、P5-20、P5-27 |
| 6-02 | MCP 配置、目录、连接与通用远端调用 | P5-02、P5-10、P5-11、P5-27 |
| 6-03 | 动态 Skills 生命周期 | P5-03、P5-04、P5-10、P5-11、P5-27 |
| 6-04 | 知识写入与规则管理 | P5-05、P3-05、P5-11、P5-27 |
| 6-05 | 自动长期记忆 | P5-06、P3-04、P3-05、P5-11、P5-27 |
| 6-06 | 通用文件编辑及任意路径助手 | P5-07、P3-04、P5-10、P5-27 |
| 6-07 | 数据导出重复入口 | P5-08、P5-14、P5-27 |
| 6-08 | 项目／对象管理 UI | P5-09、P4-14、P4-15、P5-27 |
| 6-09 | SQL／多源／高级统计、证据／竞争假设／建议 | P2-02、P2-10、P2-11、P2-12、P3-01、P3-10、P3-18、P5-14 |

### 4.4 核心设计 §7：测试保留／合并／删除

| 原表行 | 原事项 | 本计划具体任务 |
| --- | --- | --- |
| 7-01 | test_native_publication_statistics／models／time_series／grouped_analysis／transforms／effects／products | P5-14 |
| 7-02 | test_execution_authorization、C14 分轮／拒绝与 local permission | P5-15 |
| 7-03 | test_stage3c0b_execution_scope、scoped_workspace_* | P5-16 |
| 7-04 | test_stage3c0b_plan_contracts | P5-17 |
| 7-05 | test_stage3c0b_workflow_projection | P5-18 |
| 7-06 | test_task_reconcile_completion_owner、test_n2_task_lifecycle_projection、test_publication_task_closure | P5-19 |
| 7-07 | test_n2c_task_result_references、test_task_manager_scope／versioning | P5-20 |
| 7-08 | test_hypothesis_delivery_lifecycle、test_hypotheses、test_slice3_hypotheses | P5-21 |
| 7-09 | test_n2c_m04_split_admission | P5-22 |
| 7-10 | test_evidence_receipts、test_evidence_projection_contracts、test_evidence_store | P5-23 |
| 7-11 | test_shared_contract_normal_chains、test_unknown_first_answer_review、test_completed_business_continuation | P5-24 |
| 7-12 | recommendations／conditional_action、trust inspector／workbench | P5-25 |
| 7-13 | 旧分类器／退休公开工具／兼容作者专属测试 | P5-26 |
| 7-14 | 外围管理测试 | P5-27 |

### 4.5 产品与正常用户链的完成分母

- EVD-01→P3-01；EVD-02→P3-02；EVD-03→P3-03–P3-04；EVD-04→P3-05–P3-06；EVD-05→P3-07；EVD-06→P3-08；EVD-07→P3-05；EVD-08→P3-09。均同时落实P5-23的真实证据尾链。
- HYP-01–HYP-07分别→P3-10–P3-16；旧孤立消费者→P3-17；完整生命周期／分轮见证→P5-21–P5-22。REC-01–REC-05分别→P3-18–P3-22，公开及独立判据→P5-25。
- 无文件咨询／文件统计／混合输入→P1-01、P1-05、P1-07–P1-13、P3-18、P5-24；目录／只读元信息→P5-03、P5-07、P5-10；多源／方法／SQL／Python→P2-02、P2-10–P2-13、P4-03–P4-04、P5-14–P5-16。
- 原M01实际统计／方法单位→P2-02、P4-04、P5-14；M02限定探索／拟合→P1-10、P2-02、P5-14–P5-15；M03六源两窗及六图→P1-04、P2-12、P4-02–P4-03、P5-17；M04竞争假设→P3-10–P3-17、P5-21–P5-22；M05六问全表达模式→P4-05、P4-11、P5-24；M06五问三确认→P1-15、P2-13、P4-09、P5-24。
- 原C04–C12的换题返回、短继续／远距／累计、冷压缩、禁读附件、混合问题、无据999行／合法知识常数、旧卡／停止→P1-05、P1-08、P1-15–P1-16、P3-05、P4-09–P4-13、P4-15、P5-24、P5-26。
- 原13 CSV／20问／3确认及真实依赖、原七问／相邻例、六类独立保留样本各保原身份／输入／oracle，不能互相替换。原180／77及H01—H12的独有方法／数值／权限／历史尾链按P5-14–P5-28迁，不因低层已有测试或产品阶段调整丢失。

## 5. 实施顺序、重启行为验证与交付出口

### 5.1 实施时持续保持完整分母

1. 从 `23e2940e` 的既有迁移继续，不回退重做。从P1-07–P1-13及P2-06／P2-09贯通上传票据、当前请求、一次范围许可、实际派发／读取／回执，连同P3-01–P3-03的真实原件闭环；已有代码只补缺口／消费者，不把这组当整个包。
2. 随真实依赖继续全部P1／P2及P3–P5任务。源／方法／交付定义归位、计划证明退出、证据／HYP／REC完整链、统一组成／改写／公开、外围配置／材料／测试迁移必须在本包落实，不能改成“后续优化”。必要原件字节修复并入真实生产者，不另开追绿工程。单项阻塞具名保留，继续推进不依赖它的任务；不能把某一初期任务反复修到全绿当作后续所有设计开工的前置。
3. 每次接手、压缩后和准备提交时读§1、§3、§7，恢复全部任务的实施／验证状态与下一动作；按真实代码补具名消费者，不删未完成行，不只保当前P1任务。任务落实／证据写回对应行及§7，禁止追加dev批次流水或平行状态表。
4. 每项核生产者→公开合同→主／辅助SDK→正常／直接／回退／恢复→持久reader→独有业务断言，优先找反证；不能用文件删了、符号无命中、编译／局部通过或一次提交换取完成。需要静态查调用、规范实际请求／参数／产物与持久读取，不能凭“设计已读”代替落实。
5. 实施阶段只作必要编译／JS语法／合同形状／消费者核对，迁测试程序但不启动定点追绿、全量、HTTP／浏览器批。发现新业务方法、权限、审核政策取舍先讨论；同一已批准范围无需重问许可，不加运行器／合同层／门禁来代替迁移。

### 5.2 重新启动行为验证的必要条件

全部§3任务的**实施侧**已有当前代码及全消费者／旧权退出证据，§4无未承接设计项，原业务独有验证程序已迁、批准退出与缺原件具名记录，且静态反证核对没有推翻闭合。验证侧仍可标待证，不能要求先跑已被暂停的测试形成循环。更新同一可审阅完整候选与实际差异，再按现有入口集中验证，无需新增同范围审批门；实施条件不足则继续当前任务，不重演提前“静态封口”。

### 5.3 验证与最终声明

使用现有[runner／操作规程](../../testing/acceptance-control-routes.md)与[统一验收](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md)：受影响合同／方法族及正常正反例→完整相关／需要的全库离线→必要HTTP和实际浏览器，同会话核表图、确认／停止、刷新／冷读、真实下载打开。保冻结候选、原输入／独立oracle、完整阶段统计／外层退出、原件／ZIP逐SHA；collection不是PASS，局部／历史结果不拼当前资格。

实际产品出口是原问完整、正确、可见、有用且有据交付，EVD／HYP／REC及同AA全链和旧决定权退出同时成立。原方法数值／权限／确认／预算／提交守卫保持；失败／依赖阻断／未到／未执行分列，缺原件不造通过。记录首次有用结果、正式完成、误拒／多余确认／机械轮次与实际成本，不新增硬SLO／百分比门。定点、整包本地、浏览器、自然语义和部署证据分层；真实模型须本地完整路径具备后另获授权，不能自动沿用旧额度。

## 6. 必要历史与代码依据

- 本轮生产评审基点 `23e2940ea3262bec3a9a8b67662c2b69101ee48f`，后续文档提交不改其代码／运行身份。已确认缺口包括Registry.execute缺request_frame跳过许可、chat在stream_turn前ingest／直接load_data、Workspace默认legacy广域、旧planning域／自动文件关系分类、元信息LF身份与Windows文本写入、rewrite_answer先选再下一轮终稿。各自已分解入P1-07／P1-12／P1-13、P2-06／P2-09／P2-14、P3-03、P4-11，不能只修这些就签其余任务。
- [23e2940e中断全库](../../../artifacts/core-convergence-20261123-rc01/full01-interrupted-summary.json)：收集9044，完成2357（2097过／259败／1跳），1项开始未结束、6686未开始，无完整result／JUnit；用户叫停、外层退出1／PID已停，源码／索引／配置无漂移。不是完整full-offline。
- [浏览器局部原件](../../../artifacts/core-convergence-20261123-rc01/candidate-and-browser-summary.json)：咨询AA／刷新／冷读／真实MD下载局部可核，上传后两项数据交付失败保留；该较早摘要的still running已被中断终局取代，不能代数据全链。
- [60c53122受影响批](../../../artifacts/n2c-s4-20261122-r01/c07-affected-summary.json)：349模块／9827项，8493过／1323败／11跳，旧候选已封存、失败未全归因，不是当前资格。
- [旧长计划原字节](../../../artifacts/core-convergence-review-20261123/plan-before-consolidation.md.txt)保存dev流水／停测／事故记录，SHA256 `fe00f8053ae89e31f2b0c2bd1666d9617b53fb95c06d4645bc5673ab3cb4ded5`；`adb169d5`保存随后过度压缩的计划。本版替换其任务摘要，不删Git／ZIP／manifest／独立判据／原失败，也不再复制历史日志。
- 事故结论保持：完整职责迁移曾被错误等同于模块删除／符号检索／编译／局部通过，提前静态封口和启动全库；该资格已撤回。本次又把精简日志做成精简任务，现以具体执行任务与逐设计覆盖纠正。文档任务覆盖不等于源码已全面核实或实施／验收完成。

## 7. 唯一当前状态与下一出口

- **现场／保存：** `D:\Project\Daily\data-agent`，分支`codex/core-convergence-20261122`。本次回顾前全部改动已存`4ccf3e5b68b08eb35f996bcfa1f82a7b43d60e3b`；本地最新HEAD以Git为准，生产基点仍为`23e2940e`。索引为空，无关SaaS草稿未跟踪／未暂存；其他写入方CLAUDE.md更新已单独存为bcbcece4，无源码交叠并保留；未发现活动冻结，未切main、回退、推送、合并或部署。
- **完整结算：** 分母96项不变。实施侧静态闭合86项：P1全部16项、P2-04–15、P3全部22项、P4-01–03／05–09／11–14、P5-01–12／15–25／27；这是对已有职责与消费者的复核结算，不是86项行为验收。其余10项的明确剩余已逐行写回§3。P1实施剩0，P2剩3，P3实施剩0，P4剩3，P5剩4；各阶段均未完成，验证／验收完成均为0，§5.2仍不成立。
- **回顾结论：** 产品范围未转向：仍是原请求→一次C14→真实工具／原件→证据／H／建议→一次正式审核→同AA公开／恢复；未发现新增模型层或第二规划／测试平台。实际执行方式有偏离：长期按测试文件和搜索命中横向迁移，未及时按完整职责结算；状态混写实施缺口和待验，并堆积操作细节。回顾前自`2041ccc3`起52个本地检查点涉及57个生产文件及174个测试文件，这些只描述改动范围、不证明完成或性能。现停止这种滚动展开，按§3具名剩余及职责依赖闭合；宿主存储、模型入口、真实故障和纯数据读取先分责，再决定是否修改，不能把所有Workspace.add命中视为缺陷。
- **阻碍／风险：** 无需用户新增权限即可继续本地实施；行为测试停止不是实施阻碍，也不能循环要求先测试才能结算实施。已确认缺`artifacts/n2-request-delivery-20261105-r1/real-originals.zip`，对应原回放见证保留为原件不足，不重造、不算通过；`reference/test_doc`清单9文件均已静态核原大小与SHA一致。反证已发现旧Web混合程序仍要求任务／MCP／动态Skills／记忆写界面：已逐实际配置／参考／目录／检索消费者补核，P5-02／03／06已结算，P5-01共享停止／恢复／结果引用已迁当前RunStates／实际producer，P5-27补漏项目旧方法及历史写别名；不把生产退出当行为验收。其余风险是未行为验证、其余权限／方法故障程序未到目标及P1／P2／P4尾链未全闭合；不是已确认全包生产失败。
- **继续实施：** P3证据／H／两类建议、P4正式组成／必要成员／一次审核／失败保留与提交及对应P5程序已按当前生产／合同／正常故障／持久消费者静态结算；全部行为仍待证。P4-08补规范历史写后回读，原历史锁保留，不新增锁层。继续P4-04／10／15的完整事实、精确公开与跨入口冷热链；P1-05／09／10／12原统一主入口、范围许可与限制及P5-15／22已静态结算；外围MCP／动态Skills／长期记忆与配置、只读元信息已静态结算；继续P2-01／02／03的类型／方法／实际字段，P4-04／10／15的完整事实／准确公开／跨入口，以及P5-13／14／26／28的职责简化／方法见证／缺原件／尾链同包闭合。缺口在原属主修，不建新选择／完成层；缺原件不阻断独立项，不再横扫全库夹具，不列阶段计划或追加流水。
- **授权／出口：** 持续建立具名待验本地检查点。行为测试、collection、HTTP、浏览器与真实Provider均未重启；实施侧全部任务与消费者满足§5.2后才冻结同一完整候选并按既有入口集中验证。真实Provider、推送、合并、部署仍须另授权；局部静态闭合不授整包就绪或阶段验收。
