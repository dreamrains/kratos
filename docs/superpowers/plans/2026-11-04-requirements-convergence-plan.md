# Data Agent 原始需求收敛与实现简化计划

更新：2026-11-23（Asia/Shanghai）。本版修正 `adb169d5` 把任务压成阶段／缺口摘要的问题：删除历史开发流水，**保留并展开全部已批准实施事项**。§3 是具体执行任务，§4 是与设计逐条的覆盖对照，§7 是唯一当前状态；不得再让实施会话自行从阶段标题补出任务。本文是唯一任务与状态入口，不建平行计划／台账。

依据：[产品 PRD](../../product/data-agent-product-requirements.md)、[发布 PRD](../../product/trusted-answer-publication-requirements.md)、[上下文 PRD](../../product/2026-11-11-context-and-multiturn-requirements.md)、原 VP／IC／CP、[核心设计](../specs/2026-11-18-n2c-core-delivery-improvement-design.md)和[完整用户链设计](../specs/2026-11-16-full-user-chain-repair-design.md)。核心设计 §5 的18个模块事项、§6 的9项外围取舍、§7 的14个测试族，以及 §2–4／§8 的跨模块要求，均在本计划给出具体任务去向；不是仅引用这些章节作为未来补任务的工作。

## 1. 产品目标与不变边界

两个常规入口是无文件咨询和选定文件／多源的实际分析，共用一个主模型循环：原问／有效历史／票据→按需真实工具→自动完整证据→事实、解释、竞争假设／建议→原一次发布审核→提交同一 AcceptedAnswer→正文／工作台／续问／刷新／冷读／导出。原问和有效修订决定必答分母，文件存在不授读取／计算权。

普通计算取消完整 AnalysisPlan／DAG／TaskManager、机械 start／continue、常规改写选择／prepare／重选／强制分页的前置依赖；复杂分析也沿此循环，方案按需提供。C14 保原一次独立业务范围授权，宿主逐次核真实动作；范围内合法分轮和技术修正可继续，来源／权限／业务变化不借旧许可。

保成熟方法／数值／模式、多源／SQL／受限 Python、来源／版／血缘、真实确认／预算／停止、EVD-01–08、HYP-01–07、REC-01–05及准确 AA 全链。保一次 B、一次发布审核／具证豁免和现有额度／时限。不加模型层、分类器、规划器、总控制器、事实库、完成账本、推荐 Agent或测试平台。

外围24个原入口的退出及保留／收敛边界已获授权，具体任务见 P5-01–P5-12 与[原77变更表](../../audit/2026-10-10-capability-coverage.md#已批准的外围范围变更2026-11-22)。不重开相同取舍。不做兼容：旧代码、合同、字段、转发、作者、运行读写和专属验证同包删除；历史原文／回执／结果／AA作为数据保原字节，不恢复旧执行协议。批准退出不记通过，核心独有断言先迁再删。

## 2. 执行方式、状态与授权

- P1–P5 是同一完整替换包，编号用于执行和追溯，不代表96个新组件、运行合同或单独测试批。同一真实用户链可以共同验证多项任务，复用既有属主／存储／入口，不因拆任务再建一套系统。
- §3 各项均写明执行内容／属主、要迁移的消费者及完成判据。初始状态以 `23e2940e` 静态观察为基线；实施修改及未闭合消费者写回对应任务行：“部分”不是零实现，“主干已退”不是全部消费者退出，“未证”不等于没有代码。当前没有任务登记为整项完成。
- 状态使用“实施／验证”两侧：先具名完成代码、合同、正常／直接／回退／恢复、持久reader及测试程序的迁移，记录实际调用／删除证据；行为见证在 §5 出口后集中执行。不能要求尚未允许执行的测试先通过，也不能用代码存在把验证写成已过。
- 用户已授权持续实施全部P1–P5并建立具名本地检查点，行为测试保持停止。实施期间只作必要编译／语法／合同形状／实际消费者静态核对；出口成立前不启动定点追绿、全量、HTTP或浏览器批。出口成立后按既有入口集中验证，不新增审批门。
- 真实 Provider、推送、合并、部署仍需具名授权；旧批额度、待验标签和历史通过不授当前资格。核实际分支／HEAD／dirty／index／所有者／冻结，保其他会话工作及无关SaaS草稿，不 reset／clean、整树覆盖或回到旧 main 重做。

## 3. 具体实施与验证迁移任务

每行的“完成判据”是必须保住的实际行为；实施期间先落实其生产／消费路径和独立验证程序，§5 后再运行。任务若已有主实现，应补齐剩余消费者／删除接线／证据，不重写已成立算法。任务内发现更细的真实消费者直接补到本行，不以“尚需从设计补完整任务”替代执行。

源码属主以仓库 `src/data_agent/` 下现有模块为准，测试名以 `tests/` 下当前实际收集／已封存原名为准。源文件已经删除时只核调用／存储／配置等残留及替代职责，不为完成表格恢复退休文件。

### 3.1 P1 请求、上下文、C14、真实派发与确认

主属主：[request_context](../../../src/data_agent/agent/request_context.py)、[request_requirements](../../../src/data_agent/agent/request_requirements.py)、[analysis_flow](../../../src/data_agent/tools/analysis_flow.py)、[execution_authorization](../../../src/data_agent/agent/execution_authorization.py)、[local_analysis_permission](../../../src/data_agent/agent/local_analysis_permission.py)、[Registry](../../../src/data_agent/tools/registry.py)、[Loop](../../../src/data_agent/agent/loop.py)、[上传属主](../../../src/data_agent/session/uploads.py)。

| 任务 | 设计来源 | 具体执行／修改／删除 | 必须迁移的消费者 | 交付与完成判据 | 状态：实施／验证 |
| --- | --- | --- | --- | --- | --- |
| P1-01 | §2／§5-M02 | request_context／request_requirements：由原消息建立规范请求、业务目标、来源、必要结果与显式限制；明确原问直接绑定，不以工具调用、空义务对象或模型重抄原文为前置。 | Web／CLI、analysis_flow、C14、publication requirements、历史读取。 | 无文件咨询、单量计算、问候＋计算、多目标均保原问分母；附带工具输出不加义务。 | 部分/待证 |
| P1-02 | §2／§5-M02 | analysis_flow 的 start／continue：取消唯一业务的强制登记与重复身份回填；沿原请求属主承接当前工作与新增合法计算。保真实多候选选择和准确业务归属，不用 latest／相似词猜。 | 普通主循环、直接工具、业务效果、确认恢复、发布、续问。 | 一个明确统计无 start／continue 也真实执行、留证并发布；多业务指代不明时只处理真实选择。 | 部分/待证 |
| P1-03 | §5-M02／§8 | request_requirements 的 replace／withdraw／有效修订：只更改具名目标、窗、分母或来源，保兄弟义务和历史；新源成功且身份可核才替换，失败原子回滚。 | 上传换版、原卡、业务效果、执行域、证据失效、AA／冷热恢复。 | 只撤回一项不删除其他项；同名／异名换源、换窗和失败换源保正确旧状态；新题不继承全部旧缺口。 | 部分/待证 |
| P1-04 | §1.1／§5-M02 | 唯一原文／对象由宿主机械定位：合并 analysis_flow／request_language／request_requirements 的重复切句、引文和身份解释；连续多句真实归属可接受，明确否定和后续修订优先。 | 业务登记、C14、比较／图表、终稿、B、审核、冷读。 | M03 合法连续76字引文不因内部51字切句误拒；伪造、跨请求／不连续引文、错ID／SHA／版／类型仍拒。 | 部分（连续原文定位已改；业务归属／否定及原76字见证仍待消费者复核）/待证 |
| P1-05 | §2／§5-M01 | Loop／当前上下文：咨询、文件分析、混合输入、跨轮返回共用主模型；九类标签只作追溯，删除残余分类／咨询探测／关键词路由的决定权。 | 普通 turn、stream_turn、CLI／HTTP／SSE、主 SDK 请求与工具发现。 | 无文件能专业答复；有附件且禁止读取时不读；混合知识＋计算都交付；不增加模型层或模式选择。 | 部分/待证 |
| P1-06 | §2／§5-M01 | prompts／RequestFrame／publication.runtime：将同一请求、有效修订、工具合同、必要当前状态供主、C14、B、审核；去重复上下文副本／机械回填，不删必要事实、反证或工具配对。 完整请求按真实系统提示／历史／schema／格式预算计量，保既有软目标、必要输出预留与容量边界。 | 实际主／辅助 SDK、compact、确认恢复、容量路径、源／证据引用。 | 检查实际拟派发帧的身份、内容、顺序和权限域；同内容不重复多份；合法推理块按 Provider 协议续传，原件不变。 | 部分；原C14共享上下文预算的五个独立来源预载迁真实文件回执，保甲乙丙丁戊各3300—4100字原文及跨业务引用／换附件，实际SDK与容量仍待集中验证。/待证 |
| P1-07 | §3.2／§5-M18 | session/uploads 与 web/chat：上传阶段仅存文件、认领票据、SHA和必要身份；移出 ingest_bound_uploads 在主循环前直接 load_data 的真实解析／清洗／分析。 | 上传路由、Loop._bound_upload_ingestion_scope、准备／恢复、load_data、Workspace、请求与回执。 | 发送前不进行未获本轮许可的表读取／计算；选定票据经同一 C14 与正常派发真实载入；禁读备用附件不被自动解析。 | 实施中（HTTP与保留golden驱动共用票据存储→认领→stage；提前load及广域入口已退，生产CLI/data走原请求；全部上传／故障程序未全闭）/待证 |
| P1-08 | §3.2／§5-M18 | 上传与来源身份：统一票据→会话→原问→准确版本／SHA，保上传顺序、位置别名、重复认领、取消和来源档案；缺失／错误身份不以名字或字节相同代替。 退出按测试问题全文／固定文件hash授预览或方法许可的特例，精确SHA只证明原件身份。 | 同步／流式、load／reload／replace、直接入口、历史重载、原确认、数据及文件读取。 | A／B同轮上传仅授权A时不读B；错版／跨会话／冲突别名拒绝；失败换版保旧结果与身份；一次认领／效果。 | 实施中（票据与真实数据版本分离，原件及对象卡／换源reader已切；冷恢复不再解析无身份旧文件或提升旧备份；历史恢复的SDK窄化不再借票据loaded／dataset_name，改消费当前精确票据与既有verified_route_archive完整物理换源证明；原100→200→100、缺归档／坏结果／坏派发／相同字节未执行票据反例已补未运行；剩余别名／原卡程序未闭）；对象卡共同夹具默认取得具名本轮C14；需另行独立授权的程序明确不提前消费；非法卡换版通过宿主外部真实写入触发，历史卡预载迁真实load；第四票据仅claimed且零输入回执，不再期待上传自动载入，均未运行。；原上传别名禁读程序从同一真实票据实际载入A／A.csv／shadow，再将原A／B票据关联本轮；保相同完整身份与禁止A／两表、只用B等原正反例，不依赖上传自动解析。/待证 |
| P1-09 | §3.1／§5-M03 | execution_authorization／authorization_contracts：在原一次 C14 内落最小业务范围合同，绑定请求／会话／业务、指定源版、结果／操作类别、读写／输出／副作用、字段／窗／方法限制及有效确认；替换首批完整工具参数白名单。 | C14 SDK、原授权记录、Registry、Loop、Workspace、本地许可、确认／冷恢复。 | 允许／拒绝／未决及原因可核；不是“分析一下”就任意读文件／Python／网络；许可不以计划或模型 checked 证明。 | 部分；C14现存共享session作者从v3及首批提议=工具目录的假设切v4独立业务范围；旧allowed_slots作者退出，咨询拒绝按当前typed scope响应；原引用／原字节及一次调用观察保留未运行。/待证 |
| P1-10 | §3.1 | C14 记录和后续消费：允许范围内结果驱动的后继、同批／分轮及技术参数修正；不要求预知候选ID／图数／全参数，不因晚一轮提出而拒绝。 | authorize_proposed_actions、require_tool_permission、方法／产物绑定、后继读取。 | 先预览后选择合法拟合／检验、候选N轮检验N+1轮均可完成；新增业务／源版／方法权限／副作用不借旧许可。 | 部分/待证 |
| P1-11 | §3.2四项守卫 | Registry／Loop／工具输入属主在每次派发前核同一有效请求／范围，准确来源版与全部输入、实际参数、读写、方法前提、真实前序、确认及预算；规范化与执行消费同一参数。 | 正常 invoke／stream、Registry直接、SQL／Python／多源／子表、operation与native结果。 | 错会话／请求／版、备用源、越窗／字段、漏父源、未成功前序、旧模型／过期确认、额外副作用均无执行效果。 | 实施中（Registry／原生入口共核当前帧、C14、真实有效参数和封存字节；文件守卫先匹配路径／真实结果原件再读SHA；直接入口先核实际封存派发，再消费可能读源的许可，参数身份用规范JSON区分bool／int／float，facts原始wire复核同切；同值／异值B零读与合法A、已封存合法分页下False／0及1.0偷换的正反程序已补未运行；全部直接／失败消费者未闭）/待证 |
| P1-12 | §3.1–3.2／§5-M03 | local_analysis_permission：把原文、别名、local_analysis_binding 的重复正向许可和方法限制解释归并到原请求／C14／确认既有属主；保可机械核的显式禁读、字段／窗／方法及真实卡约束。 | 工具收集、Registry、Workspace、输入操作、派生读取、publication适用性。 | 不靠限定工具词表吞合法方法；n=10不放n=11，只描述不建模、不要读B等仍拒；“只讨论方法”真确认不授计算。 | 实施中（正向业务／方法权归C14；去历史统计固定工具白名单，真实筛选子源可供已许可方法；保原文禁读及确认／字段／窗约束；全部局限程序未闭）/待证 |
| P1-13 | §3.2／§5-M01 | Registry.execute／data_io._validate_native_input_commit：关闭缺 request_frame 后跳过授权继续执行的模型工具旁路；与正常派发共一请求／C14／回执边界。受控宿主存储／恢复明确属主，不能靠默认 legacy 放行。 | Registry直接、工具内部调用、SDK／CLI／Web、上传／恢复、Workspace输入事务。 | 直接模型工具缺帧／错帧无效果；合法宿主恢复仍可读必需存档且不自动执行模型动作；不追加一次 C14。 | 实施中（缺帧放行已删；Registry直接／原生函数／输入解析及写入重核同属主；直接组件验证程序未全迁）/待证 |
| P1-14 | §3.2 | 真实依赖与效果：以后继所消费的实际成功原件／生产回执判断就绪，不以提议／同名工作区对象／task.completed 代替；同一实际作用幂等。 | Loop批次／分轮、前序失败反馈、输入事务、子表、图表、确认续行。 | 依赖未就绪不执行；独立合法兄弟继续；一个根失败不按每个后继重复扣错，重复副作用不发生。 | 实施中（无生产消费者的工具名成功set／requires已连Context、帧、授权合同及测试作者删除；真实模型／输入前提保原生产者，Loop去重两侧改消费真实签名defaults及回执method_parameters，省略／显式相同默认值的同批／分轮读取与实际导出程序已补；独立兄弟及完整一次效果消费者未全闭）/待证 |
| P1-15 | §3.2／§5-M18 | confirmation 原服务／运行时：只问实质未决业务差异，有效原决定适用时复用；卡、题、对象／版、选择、有效revision与检查点绑定，独立项不被无关卡暂停。 | M06成本／净值、普通澄清、record-only、resume／stream_resume、Web卡、冷热恢复。 | skip／取消／过期／散文“好的”不授未选口径；准确回复只恢复一次，旧卡不吞独立知识题；保五问三确认。 | 实施中（原确认属主及已改正常原卡链保留；F1组件原卡已迁同次C14／真实直接提问，相关版本由实际载入→同业务换源→继续，具名核原卡字节与旧绑定；另补真实派生生产者／必需导出跨原卡及冷热resume的同次C14／原分母程序；确认runtime移除整个Registry.execute替身，15处原提问生产者改真实准入；初始orders7条10元持久原件→同C14真实元信息前置，源变20元／999改实际独立持久写并核旧身份失效；并发卡到达用一次真实信号后并发原服务、保真实帧；原request_only／同业务换显示／原单题与子题显式引用／新问题改真实规范消息→冷读准确版本→当前一次C14，不手改turn身份；源变重问恢复实际20／999版本，窄许可用当前C14空数据域，待答缩域用实际属主故障，原卡／旧答保字节程序仍在；均未运行，全部恢复与M06仍待核）/待证 |
| P1-16 | §3.2末段／§5-M18 | 现有 Budget／execution_control／RunStates：保持同一物理调用、usage、时间、取消和未知在途属主；拒绝／解析失败／Provider不可用不默认许可，不重试换端点。 | C14／主／一次B／一次发布审核、工具、确认恢复、停止／迟到及公开终态。 | 预算／套餐耗尽、取消、未知远端在途按原规则停止；部分结果与未执行如实，不能补0用量／扩额度／借新请求重开旧许可。 | 部分；业务登记原保存／取消程序迁真实C14／封存派发后故障；新增实际状态写入后保存失败／写入中取消，并保同C14恢复后的合法一次登记，程序未运行。/待证 |

### 3.2 P2 无强制计划的计算职责、真实读取域与按需加载

主属主：[delivery_contracts](../../../src/data_agent/agent/delivery_contracts.py)、[execution_scope](../../../src/data_agent/agent/execution_scope.py)、[Context](../../../src/data_agent/agent/context.py)、[Workspace](../../../src/data_agent/session/workspace.py)、[data_io](../../../src/data_agent/tools/data_io.py)、[sandbox](../../../src/data_agent/tools/sandbox.py)、[multifile](../../../src/data_agent/tools/multifile.py)及各真实方法生产者。

| 任务 | 设计来源 | 具体执行／修改／删除 | 必须迁移的消费者 | 交付与完成判据 | 状态：实施／验证 |
| --- | --- | --- | --- | --- | --- |
| P2-01 | §5-M04 | delivery_contracts（原analysis_plan_contracts）的交付类型归位：逐种将 measurement／table／series／fit／forecast／scenario／hypothesis／chart／artifact／operation 与开放文字的真实定义归现有生产者／publication合同；删已退休计划包装与转发。 | Registry声明、tools declarers、请求义务、facts／native／products、作者与持久reader。 | 每种保留类型有真实生产者及正常／失败消费者；工具定义与实际输出一致；不新增总schema层或保旧计划别名。 | 部分/待证 |
| P2-02 | §5-M04／M16 | 方法参数定义归真实工具／Registry：统一派发、defaults／显式覆盖、输入校验及回执method_parameters；请求只保业务限制，publication只核已发生方法，不重解参数。 | 统计／EDA／时序／ML／模拟／变换／图／文件／SQL／Python实际入口及native适配。 | 原所有声明模式、类型／枚举／默认与数值边界不变；显式默认值覆盖有效；注册接受实际工具不支持的参数必须退出。 | 实施中（Registry真实签名defaults进入准入、声明和封存method_parameters；原始wire参数另保追溯；native／facts／效果／来源／文件／续问／H冷热reader切准确有效参数，同请求动作去重亦切有效参数，不再比较原始wire；派生列原列保全／历史reload与filter生产者筛选亦切真实method_parameters；文件原件的默认参数亦改取Registry真实签名，保raw／accepted_answer原绑定codec，不另手写defaults；全部模式及其余程序未全核）/待证 |
| P2-03 | §5-M04／M08 | business_scope／result_fields归位：业务原问／范围由request_requirements承接，实际结果字段／最小产物／方法声明由工具及native承接；删重复scope normalization、单位／来源／完成反推。 | 业务事务、实际执行binding、evidence_statistics、products／snapshots／H、单位核验与冷读。 | 同一原问／源版／参数／结果在所有消费者一致；实际字段不能被旧计划交付字段改义或截断；schema与结果可达。 | 部分/待证 |
| P2-04 | §5-M05 | 删除强制DAG schema、环／自依赖／缺步骤／步号校验、formal_plan_required及每目标32／每步64／每计划12等专属结构配额与错误接线；保真实工具输入／资源上限。 | 公开schema／SDK、请求准入、Loop、工具、publication、状态持久及旧夹具。 | 无计划的普通统计可执行；复杂分析也不启第二DAG运行链；1—16多源、输出容量、时间／调用预算和真实前序边界不扩。 | 主干已退/待证 |
| P2-05 | §5-M06 | workflow_projection／commit_analysis_plan 的计算建任务、推进、重用和自动投影职责全部退出；移走仍必要的数据／方法定义后删代码、导入、状态字段、正常／回退接线。 | analysis_flow、Loop、Context、SDK、任务副作用、冷恢复和专属测试。 | 实际结果驱动主循环继续，可按需给方案；不再生成通用任务／图作为计算前置；旧函数名或动态转发不能对新请求裁决。 | 主干已退/待证 |
| P2-06 | §5-M07 | execution_scope／Context：去TaskManager活动任务、阶段／游标选权；删除planning_workspace_scope、planning_schema／quality／preview与preview ContextVar等已无生产必要的旧规划域。 | Workspace、工具发现、Python／SQL／多源／synthesis、子表、错误／恢复、冷Context及夹具。 | 当前动作范围来自本轮真实许可与前序，切热／冷实例不借旧域；旧预览/规划API不可对新请求放权，共享来源守卫仍在。 | 实施中（planning域、ContextVar及Workspace规划API已删；组件域程序已迁，剩余范围反例未全核）/待证 |
| P2-07 | §5-M08 | 删除 load_execution_plan、任务fresh／complete作为事实必经证明；用原回执内执行前请求／来源／参数／实际方法证明替代，直接迁每个读取者。 | publication products、snapshots、facts／native、hypotheses、evidence_statistics、单位、权限、synthesis及持久reader。；明查collect_products、snapshot重核、H适用性、单位与synthesis等正常／回退读取者，不以新字段名遮旧证明职责。 | 相同结果／同名表／工作区存在不能补造证明；完整原件可经当前消费者使用；缺当前绑定不允许事后追认或关闭原任务。 | 实施中（各类真实派发原件及全参数供正常／持久事实读取；统计旧call-ID猜路及H孤立测量证明已退；全部旧计划混合验证及剩余消费者未全核）/待证 |
| P2-08 | §5-M09 | 退出分析task完成／reconcile／publication清任务副作用和任务状态→业务完成映射；运行进度／停止只由RunStates／事件，业务交付由请求／AA。 | Loop、runtime／commit、页面／CLI进度、停止／取消、恢复、任务证明夹具。 | 成功保存partial可有completed运行终态但不能把业务标全完成；停止／未知在途／一次真实效果仍准确，不靠清任务修完成。 | 主干已退/待证 |
| P2-09 | §3.2／§5-M07 | Workspace默认域与读取门：移除模型执行缺Context／缺当前scope时的legacy广域fallback；受控宿主加载历史／存储读写保原唯一属主，当前执行域不可升级为legacy。 | get／list／metadata／history、context绑定、输入事务、直接工具、热／冷恢复。 | 新项目／会话／分支不继承源或许可；默认域不列／读任意表，授权A不读B；合法元信息和精确历史仍可恢复。 | 实施中（默认idle无权，新请求清前轮域；方法输入夹具迁独立持久属主，冷恢复仅准确版本快照不授读权；进程级图表会话与项目目录写入fallback已退，全部读取反例未全核）/待证 |
| P2-10 | §5-M16 | 受限Python迁实际作用域：inputs、实际读取、参数／timeout与业务绑定在执行前可核；真实子进程、结构result／stdout原件、重放与错误继续保留。 | sandbox、Workspace门、Loop派发／回执、native／程序算术、保存和恢复。 | 纯封闭算术可无原表；越源／额外输入／任意路径／网络拒绝；stdout／模型代码说明不自行成为已核业务事实。 | 实施中（恢复组件的实际封闭算术2、NumPy均值2.0、UTC日期、禁open／pathlib与内部模块拒绝已接同C14／真实派发；原代码及purpose／supplemental合同保留，尚未运行；原Python timeout的bool／1.75／字符串1／0／-1／31先以合法封存派发配前置拒绝／零子进程，再实际默认30计算2；默认／1／30的原传参及重放合同保留，输出沿既有证据变量或独立tmp、无import时建目录；原pandas／NumPy IO拒绝、封闭2及sandbox_replay亦迁当前入口，未运行；其余子进程／作用域／重放／失败消费者未全闭）/待证 |
| P2-11 | §5-M16 | SQL入口保只读查询及真实快照：将连接／query／来源身份、实际参数、权限、加载／换版事务接到本轮同一派发和回执，迁直接及恢复入口。 | load_sql／data_io、Workspace输入事务、source_archives、native、持久目录和导出。 | SQL真实执行及原件可核，失败不造表不覆盖旧版；同源摘要不代权限，不打印连接密钥，不新增远端MCP或数据库执行器。 | 实施中（原SQLite实际查询／返回类型／origin双SHA、CTE只读、未知后端零连接、query_only未证零查询及连接／dispose／备份／元信息／信任故障程序已接独立连接串C14与真实派发；存储oracle读同一受控宿主原件而非权限过滤空集合，未运行；其余SQL／恢复消费者未全闭）/待证 |
| P2-12 | §5-M07／M16 | 多源分析保independent显式1—16输入与synthesis只消费证据；全部实际父源／版、独立失败、产物血缘按同一动作绑定，不由单任务默认源猜。 | multifile、compare／merge／派生、Workspace、synthesis权限、结果产品与历史。 | 独立源失败不吞兄弟结果；联合读取声明全部输入；synthesis不能回原表，未许可的子表／祖先源不能用同值补证。 | 实施中（现synthesis参数属主在许可收集／派发前返回具名可修正invalid_parameter，不把漏指标归域故障，不新增校验层；真实三源248天对齐、三父血缘与零缺日及漏metric原反例迁当前输入／一次许可，原R05的71／13757／63／62／15315配对及原SHA保留且具名缺件；publication_runtime_time_synthesis保原7声明及13输入模式，默认／小时／非有限／排除3／重复／时区／0与未知／超2^53的18014398509481986全值、四真实持久故障与六危险别名迁当前派发；快照只核实际数据／namespace与元信息，保失败派发原件；冷读核同一落盘对象且idle原表仍拒，均未运行，其他多源及消费者未闭）/待证 |
| P2-13 | §5-M04／M16 | 清洗／变换／派生迁真实方法与效果：保filter/select/rename/sort/group_aggregate/resample/pivot/merge、结构参数优先级、父源血缘、实际新对象／计数和失败回滚。 | data_clean／data_transform、Workspace、operation_contracts／effects、字段风险、单位、native及数据导出。 | count／size／缺失／坏日期、实际父版本／基数／粒度沿原合同；二元／分类／SHAP用途证明只解对应数学风险，不代C14、业务确认或因果证据。 | 实施中（单位链原TopN／select／双父merge前置迁当前真实派发；原20／10子快照写入失败在准入后真实writer核、只比较存储／信任原件回滚，保实际失败回执职责；同值lookalike实际持久新对象、父变99真实独立写，不用被拒的raw add代源变；全部转换及消费者仍未全闭）；原filter_scope的存储正例迁持久原始frame→当前请求／真实filter→实际子表；重复行／替值／索引／列序／dtype故障、时内／时区／缺日期／文本与空窗／零值独立判据保留，describe同一C14后继，未运行。；数学用途证明消费者在重建原分组／编码观察前复用_workspace._receipt_identity_matches核准确持久源，避免仅RAM身份相同而进入旧证明读取；不新增数学分类器、模型层或业务豁免。/待证 |
| P2-14 | §5-M15 | 按需载入：load只做解析、身份、schema和必要基础诊断；删除自动全量profile／interpret／insight／跨表扫描，以及_register_loaded_data_bundle内每次classify_file_relationship。 | data_io、data_bundle、data_pool／active_bundle／file_relationship状态、摘要、历史恢复与相关来源断言。 | 保当前有权来源清单与精确身份；跨文件关系／深入解释由实际请求和工具触发；方法必需质量校验仍真实执行，不因删自动分析省略。 | 实施中（load全量profile及自动关系调用已退；孤立分类器／摘要／关系writer删除，保实际来源清单且同源重复登记无二次效果；清单不选择／清空当前来源；原最新／比较、20×5／12与45／失败回滚程序已迁，载入残留不可达自动profile详情分支及固定旧引用已删除，真实原件由实际派发回执属主保存；原publication_runtime_files的质量／类型／解释输入与直接／失败调用已迁持久原件和真实派发，49个声明保留；原上传失败改HTTP获准load_data真实写入后的结构／文本故障，保旧orders与新对象回滚、票据仅认领、不成功留证，程序未运行；原共享线索程序由真实source保列派生analysis，在source-only许可下不读orders，再新请求对照；原副本不冒充独立源、两个peer关系不冒充target关系，输入5／6／7及10／20／30保留；其他加载消费者未全核）；信任记录程序保实际两份清洗日志／预览／合同及原8行数据，load不再期待自动route，批准退出不计通过；brief保真实指纹及内部引用。/待证 |
| P2-15 | §5-M04／§8 | 清除迁定义后孤立schema、缓存、因旧字段存在而保留的解析／序列化：核_structure_schemas／scope_resolution_schema／business_spec_kind_constraints等实际调用，迁必要消费者再删。 | delivery_contracts、工具真实schema、business scope／结果类型、直接调用者、持久读写与测试。 | 无生产属主的旧结构不因测试存在保活；有活职责保真实定义而非删接口求绿；不增dummy字段、假缓存或新总合同模块。 | 实施中（无消费者的scope_resolution／kind_constraints／缓存、阶段关键词回退及active游标trust helper已退；实际方法的质量、样本未知／错误及历史数据程序迁现属主，其他定义归属未全核）/待证 |

### 3.3 P3 证据、竞争假设、分析推荐及条件行动

主属主：[Loop](../../../src/data_agent/agent/loop.py)、[研究记录](../../../src/data_agent/tools/analysis_flow.py)、[evidence_statistics](../../../src/data_agent/tools/evidence_statistics.py)、[EvidenceStore](../../../src/data_agent/knowledge/evidence.py)、[hypotheses](../../../src/data_agent/agent/hypotheses.py)、[facts](../../../src/data_agent/agent/publication/facts.py)／[native](../../../src/data_agent/agent/publication/native.py)／[products](../../../src/data_agent/agent/publication/products.py)、[workbench_view](../../../src/data_agent/agent/workbench_view.py)。EVD／HYP／REC逐项落实，不缩成“保留特色功能”。

| 任务 | 设计来源 | 具体执行／修改／删除 | 必须迁移的消费者 | 交付与完成判据 | 状态：实施／验证 |
| --- | --- | --- | --- | --- | --- |
| P3-01 | §4.1／EVD-01 | Loop／真实工具：读取、清洗、变换、基础统计、建模、检验及制图自动沉淀完整原结果／效果、回执、摘要和准确引用，移除必须另调record_evidence_record或有plan／step才留证的前置。 | _record_turn_tool_result、生产者、分析状态、facts／native／products、上下文、存档。 | 不经研究登记也有真实完整依据；未执行／失败／未知在途不生成成功证据，记录失败不伪装计算完成。 | 部分/待证 |
| P3-02 | §4.1／EVD-02 | 工具／回执／evidence_statistics保存适用条件：请求／业务、票据／源对象／版／SHA／父血缘、实际参数／方法／验证、粒度、有效／排除样本、窗／分母／单位、局限。 | 生产者、执行binding、研究记录、事实适配、H、publication、恢复及导出。 | 各量用实际来源／样本／参数，零值和未知区分；缺单位不补币种、缺样本不补0，相关字段随同一证据可恢复。 | 实施中（真实回执及有效method_parameters为适用性属主；研究投影中group_aggregate／resample／pivot的输出行数不再冒充统计sample_size，未由方法给出n时保未知；三模式均补真实12条→1行、金额120／12格10、分组源观测与重采样有效／排除计数的完整原件／准确回执程序，自报999仅注解，未运行；全部单位／样本／分母及持久消费者未闭）/待证 |
| P3-03 | §1.3／§4.1／EVD-03 | data_io._persist_trust_record／_utils.persist_detail／atomic_files：统一原件身份与落盘序列化字节，修LF身份／Windows CRLF写入导致重复元信息碰撞；语义hash与文件hash各核其定义，不强行混等。 | load／reload／interpret／派生、Workspace元信息、源档案、回执／产品／SHA读取及冷恢复。 | 同一原件重复保存幂等，读回内容／实际字节／引用匹配；真实内容变化不能覆盖原件，捕获写入／回读失败保原状态与历史。 | 实施中（原子UTF-8按字节写；旧CRLF原件原字节复用，新增字节／冲突验证程序待集中执行）；载入／SQL及信任详情持久化不再清洗会话ID、转存别名目录或临时改状态属主；详情目录直接消费既有history会话路径属主，信任状态保准确session_id；正常8行信任记录／4行brief、非法会话零源读取及原件不变程序已迁未运行，旧CRLF复用保留；其他事务／冷读未全闭。；正式AA原件写入与恢复沿同一不可变规则：已有文件比较完整规范对象，同ID不同内容拒绝覆盖；相同对象复用原字节／原SHA，保存后再核字节未漂移；不把旧CRLF统一重写为LF。/待证 |
| P3-04 | §4.1／EVD-03 | 完整结果与摘要分层：原工具输出先持久化，活动上下文用真实摘要／预览及可核引用；压缩／分页／冷读从准确原件恢复所需完整内容，不以摘要覆盖原结果。 | Loop输出截短、compact、read_file、source_archives、answer_source、持久reader。 | 大结果、重复tool_call_id的不同内容、连续压缩、必要未读明细均不丢／不混；缺件、坏SHA、越页／越域具名，不编已读。 | 实施中（长结果分页组件改从真实Python完整回执→同请求C14读实际原件→压缩保页及原字节；优化对比26个现存程序保留，500行摘要／56.3及.72结构原件仍核真实写入，原四文件切当前载入回执／完整SHA，原ORIGINAL_PROMPT经实际compact供料及准确transcript恢复程序保留；原工具回执先保完整摘要的summary_ref及原输出SHA再缩短视图，正常派发／直接组件／文件目录切同一引用，原C14只消费当前真实生产者、准确调用名空间／字节，不从目录或文本链授读取；摘要归档失败留完整原输出。原same-call-ID双输出、CP08的.00277及2500／21000尾部、CP12的150组／149.00277／元每人及硬容量零传输程序迁真实分页；未选／无生产者／伪引用零读取、坏字节拒绝及同C14正确页、实际归档故障程序已补未运行；原compact纯组件另核14个完整轮次实际缩短、摘要真实供料与准确前缀逐消息恢复，v17／abc123及禁旧源原文保完整档，不代主SDK供料或AA交付；E05原3000条完整结果由真实orders文件reload保历史后派发TopN，已迁同C14分页及坏期望SHA／坏原件两类准确拒绝；原六源保存后原件页改显式宿主reader核SHA／原文，仍不声称SDK分页；其他大结果／压缩消费者未闭）；原snapshot_read_proof读取复用及缺件组从真实load元信息开始；不以提前授权错代原件reader，原真实读取次数判据保留未运行。/待证 |
| P3-05 | §4.1／EVD-04／07 | 研究注解与事实权威分开：analysis_flow的claim／confidence／interpretation仅注解，真实统计值由evidence_statistics核实际原回执，任意stdout／检索命中／模型checked不授事实或完成。 | 研究记录、Knowledge/EvidenceStore、facts／native、假设、审核与renderer。 | 研究备注能定位原件但不能改已核值／方法；无回执自报统计／置信度不获正式事实，合法知识常数仍可交付。 | 实施中（统计共用facts准确原件，stdout解析／旧路径fallback已退；研究写入／冷热导航分权；EvidenceStore读取时拒当前已拒绝原消息，摘要不替缺件／坏件，保旧索引作数据；原record组件保置信度／关系枚举及15%／10000／2024窗／p<.05／.8／CI原注解，改以12条实际时序回执核统计，空选择／缺帧无效果；完整证据消费者未闭）/待证 |
| P3-06 | §4.1／EVD-04 | facts／native／products按实际保留段落绑定具体事实组、支持／反证、方法与限制，合并重复资格／原件核查；生产前方法／权限证明迁实际派发，不能执行后补造。 | snapshots、PreparedDraft admissions／owners、正文／图、H、B／审核、失败保留。 | 一个有效值不授权整段散文；同源、同版、同参数的完整事实组保留，候选证据未实际采纳不能伪称已支撑正文。 | 部分/待证 |
| P3-07 | §4.1／EVD-05 | 来源／业务适用变化的依赖失效：换版、撤回、改窗／分母只失效依赖证据／结论，保旧版本原件、旧AA字节和无关业务有效事实。 | source_archives、原业务／确认、products／H／workbench、当前正文及冷读。 | 相同数值／摘要／文件名／旧审核不能恢复失效事实；无关来源不全局失效，历史保原性质且不成为新许可。 | 部分；原AA摘要／digest来源换版程序改实际持久写入，旧12行回执在3行新版本下失效；冷打开后以新原请求／新C14实际得到3行，不借旧许可重算；基本sum30／999换版与坏原件独立反例保留，程序未运行。/待证 |
| P3-08 | §4.1／EVD-06 | 提供用户可理解的证据查看：来源、方法、关键结果、限制和必要详情入口从同一正式组成投影；正文／工作台／刷新／冷读／续问／导出引用相同AA及证据。 | workbench_view、renderer、public_messages、会话API／JS、HTML／MD及保留导出。 | 用户能从结论追到实际依据及完整结果，不能只在内部JSON／state留存；页面不重新判事实，冷读／导出不猜latest。 | 部分/待证 |
| P3-09 | §4.1／EVD-08 | 证据局部故障合同：区分缺原件、坏引用／SHA、过期、方法未核、未执行、预算与保存失败，精确说明缺口并保独立合格内容。 | 工具回执、products、正常／容量／审核失败路径、公开终态、历史及UI。 | 内部证据故障不写成用户没给文件；诚实缺口不抵消必要结果未完成；一个可选坏证据不清空正确整答。 | 部分/待证 |
| P3-10 | §4.2／HYP-01 | 按真实需要触发竞争假设：显式竞争解释或原因／驱动／异常诊断保相关候选，用户要求至少两个时完整保留；简单合计、普通改写不强制套假设链。 | 主循环／analysis_flow、hypotheses、原业务义务、终稿及工作台。 | 既不丢用户要求的竞争解释，也不为简单统计制造候选／计划／确认调用；不以附带假设输出扩必答分母。 | 部分/待证 |
| P3-11 | §4.2／HYP-02 | hypotheses候选保完整statement、ID、原请求／业务／目标指标、真实来源版，区分描述／统计／因果／预测，修订有原义务关系。 | 候选生产、研究记录、真实检验、snapshot、同次审核、正文／历史。 | 原完整命题不缩成changed／方向标签；源／版／目标不能靠文字相似合并或重绑，旧命题原件保留。 | 实施中（当前候选保完整statement／类型／指标／真实业务与源；新候选不再携退休关系账本及空自动检验字段，proposed只记录实际登记，不授已审关系；全部修订／历史读者仍待核）/待证 |
| P3-12 | §4.2／HYP-03 | 竞争解释给区分性检验：列候选间可区分信号、所需字段／粒度／窗、方法及前提；把计划检验、已具数据和实际已执行分开。 | 主模型候选／分析、工具参数、研究记录、正文／工作台下一步。 | 缺数据明确不可检验及补数要求；给方法建议不声称已运行，不重复要求无意义确认或额外推荐Agent。 | 实施中（自动区分性建议模板及角色猜测链已退；具体字段／粒度／窗／方法／前提或缺口由同次已审正式content交付，H12已迁两类角色上下文及元信息缺失程序，未执行）/待证 |
| P3-13 | §4.2／HYP-04 | 实际检验和正反证：许可内真实工具执行，关联可核原件、实际样本／方法适用与支持／反证；候选、检验、证据消费者同包脱离plan／task。 | 统计／时序／比较、analysis_flow、evidence_statistics、hypotheses、native及publication。 | 只登记候选不算交付；均值／方向／changed不能证明严格递增、因果或任意强句；n与原值可独立复算。 | 部分/待证 |
| P3-14 | §4.2／HYP-05 | 完整自由命题关系沿原一次语义审核，宿主核证据存在、当前／适用与正式保留；公开支持、反驳、争议、未决、失效、不可检验及其依据。 | H snapshot、native／review合同、audit／live_review、render_trace及工作台。 | 无支持不等于反驳，支持＋反证两种到达顺序均保争议；不以词相似／changed给整句真值，不增加二次审核。 | 部分/待证 |
| P3-15 | §1.3／§4.2／HYP-06 | 假设完整交付：把完整命题、状态、关键正反证、方法限制和区分性下一步纳入实际正文／工作台及准确正式成员，不只保存候选state或信任分数。 | hypotheses→真实结果→products／snapshot→终稿／审核→AA→workbench／历史。 | 原趋势与两期比较证据均实际进入正式保留集合；H20／30真样本、H08双顺序／H12下一步有完整尾链见证。 | 实施中（完整当前候选由实际业务／源版本决定可见，不由角色注解原件代判；原趋势／两期结果、H20／30及H12正文／工作台／保存尾链程序保留并迁当前缺口字段；全部用户交付仍待证）/待证 |
| P3-16 | §4.2／HYP-07 | 假设跨轮／换源：按真实业务／证据身份复用；相关输入／前提变更只重核依赖命题和证据，保原AA及无关成员，冷热读取一致。 | candidate_evidence_snapshot、原请求／确认、AA currentness、workbench、历史及导出。 | 换版只失效相关关系，旧AA字节不被新状态改写；后继分析不能继承旧执行许可；未检验／失效不伪装已反驳。 | 实施中（当前实际业务／源／原派发决定关系适用；暖读补原候选父源实际字节身份，与冷读同核；保原冷档来源证明、不授raw读取；扩原真实窗口换版见证核暖／冷一致及旧AA字节，其余跨轮未全闭）/待证 |
| P3-17 | §4.2／§8 | 清理hypotheses中只剩测试的旧注解／brief／测量／方向消费者：核update_hypotheses_from_evidence、hypotheses_prompt_brief等实际用途，把独有原值／错源／错版判据迁当前native／同次审核链后删孤立实现。 | hypotheses、质量上下文、旧测试作者、真实检验／正式关系消费者。 | 既不为测试保第二套旧路线，也不把当前只做注解的helper误称在线真值裁决；原H业务反例继续可达。 | 实施中（旧update／brief／测量方向helper及自动distinguishing模板、角色裁决／WB回调、空关系字段已退；公开缺口／冻结SDK视图／正常与冷消费者同切；必要来源、原派发及全参数证明保原属主，H全生命周期尚未证）/待证 |
| P3-18 | §4.3／REC-01 | 无文件咨询能交付专业分析方案：按问题给步骤、所需数据／字段、粒度、窗口、适用方法和局限，沿同一主循环／原审核／AA。 | 普通输入、主模型上下文、knowledge参考、终稿与公开reader。 | 无文件不强制上传／建业务／任务／计划，不虚构已分析用户数据；混合问题咨询部分先有用且计算义务不被吞。 | 实施中（无文件方案仍走同一审核／AA，正式建议纳入工作台状态与原件索引；无文件方案的字段／粒度／窗口／方法限制、零执行及冷读导出程序已补，未运行）/待证 |
| P3-19 | §4.3／REC-02 | 数据后推荐下一步分析：具体写依据／证据缺口、价值、所需字段／粒度／窗、拟用方法、区分何种解释，以及就绪／待补数／待确认状态。 | 现有正式content、证据与原请求、workbench导航／pending及历史。 | 不是泛模板或只在提示里加字；推荐未执行须明示，依据与实际结果相符且不同问题给真实相关下一步。 | 实施中（answered与partial均从同AA已审原段投影建议，保依据与源当前性；规模／渠道与净收益两类不同原问程序已补，剩余实际消费者未全核）/待证 |
| P3-20 | §4.3／REC-03 | 条件行动包含对象、未来窗口、完整触发AND、动作、验证及停止条件；阈值取用户规则／有效依据，或明确标待验证假设。 | 正式作者、原一次审核、reviewed guidance、renderer／workbench、AA保存／冷读。 | AND不丢项，历史窗口不冒充未来执行窗；不制造阈值依据、收益或效果保证；缺必要条件时准确未核。 | 实施中（原一次审核及精确原段沿同AA到工作台；完整AND／未来窗／待确认阈值／验证停止正例与漏项／历史窗／保证收益负例程序已补，未运行）/待证 |
| P3-21 | §4.3／REC-04 | 建议的结论强度／权限：无因果证据可给有边界的验证行动，不宣称因果／预测／利润保证；推荐本身不授权读取、计算或写入；遵守用户不要建议。 | 主循环、C14／宿主守卫、开放文字审核、实际工具／终稿。 | 不靠建议触发未授权执行；无据升级被局部拒绝，合法条件行动仍能保留；不强加不需要的建议但保必要限制。 | 实施中（建议不授执行权沿现C14守卫；用户不要建议、无因果保证与额外Python实际派发拒绝程序已补，全部入口未全核）/待证 |
| P3-22 | §4.3／REC-05 | 合并建议资格与依据：route_capabilities旧分支已退，现有正文／workbench投影直接消费同一原请求、真实证据、缺口及已审正式content，不复制推荐判断或账本。 | 正式作者、snapshot／审核、reviewed guidance、工作台／历史／刷新／导出。 | 两类建议同一AA可见，候选导航不冒充已审交付；无新增推荐Agent／分类器／调用层，旧旁路与兼容消费者清完。 | 实施中（删除按consultation模式隐藏AA的工作台分支，保存现有成员索引含已审建议，冷热精确原件共用资格；JS与共享侧栏消费同原段，无新增推荐裁决，完整公开链未证）/待证 |

### 3.4 P4 统一正式组成、提交、精确续问与连续公开

主属主：[snapshots](../../../src/data_agent/agent/publication/snapshots.py)、[turns](../../../src/data_agent/agent/publication/turns.py)、[Service](../../../src/data_agent/agent/publication/service.py)、[runtime](../../../src/data_agent/agent/publication/runtime.py)、[answer_source](../../../src/data_agent/agent/publication/answer_source.py)／[continuation_view](../../../src/data_agent/agent/publication/continuation_view.py)、[history](../../../src/data_agent/session/history.py)、[public_messages](../../../src/data_agent/session/public_messages.py)、[compact](../../../src/data_agent/agent/compact.py)、原控制／确认及Web／CLI消费者。

| 任务 | 设计来源 | 具体执行／修改／删除 | 必须迁移的消费者 | 交付与完成判据 | 状态：实施／验证 |
| --- | --- | --- | --- | --- | --- |
| P4-01 | §2／§5-M13 | snapshots／turns／Service／runtime收敛正式组成资格：同一原问、源版、回执／产物和admissions／owners决定事实／产品成员，模型只组织表达／可选内容，不在每条路径重选证据或再定义义务。 | 正常终稿、一次B、audit／live_review、renderer、容量／审核失败、提交复核、冷读。 | 同一成员在全部路径资格一致，必要属主各自保留；不因有多个函数就盲合万能大类，不建新完成账本或第二选择层。 | 部分/待证 |
| P4-02 | §5-M13／用户链M03 | necessary scope／default products：宿主将原问明确要求、有效范围内且由唯一真实合格回执证明的成员纳入正常草案，模型漏槽／null／未选不能撤回原图／解释／假设义务，附带输出不加分母。 | request_requirements、products／deliveries、PreparedDraft、B／审核、失败保留及coverage。 | 六源比较缺图不能签全完成；工具额外九产物不变必答项；有效修订／撤回才改分母，独立结果与具体缺口保留。 | 部分；原内容覆盖AC17的八个独立amount=1…8来源在首次方法前全部持久准备，实际各回执支撑八项，保第九项缺分母具体缺口；不由后加源借旧C14，程序未运行。；M01原比较／只差值／否定合计消费者以准确CSV实际load替代模型facade写入及重复信任登记；保原700／770、140／175、560／595、70／77与差值70、同原正文／工作台／保存选择及AND建议缺失不完成，程序未运行。/待证 |
| P4-03 | §5-M16／用户链M03 | 真实图表与数据产品迁实际证明：比较／制图的源、版、producer、参数、字段、窗口、purpose及原件／访问身份一致；先行结果与正式成员等级分开。 | create_chart／native、图目录／renderer、工作台、正文、刷新／导出及原件失效重核。 | M03六源两窗指标／计数与六张实际证据图逐源交付；探索JSON图不冒充正式数据图；PNG／依赖阻断如实，不凭仅HTML签全部格式可用。 | 实施中（图表轴／时间／聚合／计数／归一化／模式／来源／实际写入故障族迁当前准入和富结果；M03原六来源两窗值／计数与六张证据图及字节程序保留，尚未运行，PNG及完整公开链未证）；R07手造回执迁实际71订单→按日重采样→显式无订单日补零→重命名→注解→制图，原30日／1818／684／4个零日与工作簿SHA保留；图绑定实际直接父版本及完整root来源，注解不授正式事实；未知证据ID反例保目标制图边界，程序未运行。/待证 |
| P4-04 | §5-M10／M13 | facts／native／deliveries保完整事实组、单位／窗／分母／粒度、值与方法限制，宿主机械结算范围／封闭算术，删除模型重复证明／数字从散文猜取。 | 工具产出、源单位／口径、snapshot、正式段落、review输入、renderer和公开reader。 | 零、未知、排除样本和完整组不丢；任意Python／模型自报verified不能升级；数值／单位／日期／来源错误不由LLM批准。 | 部分；原数值一致性22400×rate及Decimal舍入／错误显示、原7点retention未验证D30参数情景等输入迁持久源，基本2行10／20摘要及模型31／原30、原12组／150组和大小三档当前版本输入保原数值／未知／界限，均未运行。/待证 |
| P4-05 | §5-M13／用户链M05 | 正式作者保原问所需解释与表达：简短／标准／详细、受众、语言、公式／表图等原全模式确有变化，事实、方法、限制与证据等级保持。 | 主终稿、原一次B、style／content、renderer、AA及改写素材。 | M05六问与原内容五维判据逐项满足；不能同一摘要换标题代签，详细不添虚构事实，用户不需要建议／图时不强塞。 | 部分/待证 |
| P4-06 | §4.2–4.3／§5-M13 | 原一次发布审核供料／职责：传原问题、实际保留候选、有效历史正式成员、必要辅助支持与反证，审核完整自由命题／开放内容及未决覆盖；已核事实证明、选择与段落绑定由宿主。 | main／B、review_contract／sources、audit／live_review、一次额度与具证豁免。 | 主模型见的必要历史不能从审核丢失；旧已审仍适用内容不重复当新增；审核不改数值／来源／范围、不补义务，不新增审核／分类层。 | 部分/待证 |
| P4-07 | §5-M13 | 局部拒绝与失败组成：正常、容量不足、审核不可用／局部拒绝共用相同资格及保留集合；准确列必要缺口／未核限制，独立正确事实／可审表达仍可交付。 仅去未请求重复详情，必要结果／完整组／限制不静默裁掉；硬容量不足在传输前准确拒并保事实及未核项。 | PreparedDraft、retain／fallback、Service／renderer、当前请求outcomes及保存。 | 可选坏段不清空整答；必需开放内容被拒不能签answered；无文件咨询不因无数据回执失败，无自由正文／备用作者绕过审核和正式对象。 | 部分/待证 |
| P4-08 | §5-M18／§8 | history／runtime正式提交：执行前后身份和效果、源版／原件、参数及组成保存前重核；同一AA经CAS原子保存／回读成功后作为正式答复公开。 | commit_accepted_answer、state／canonical history、SSE／HTTP／CLI、artifacts、导出和错误终态。 | 磁盘／会话保存／回读失败回滚且旧AA不变，不发布成功；候选未正式流出；底层事务抛错／runtime归一化分责，不为旧helper吞掉底层异常。 | 实施中（同一提交重核程序保实际合计30前置，扩原结果／封存派发字节在提交前变化不得保存为原完整候选；仍须补全部事务／恢复消费者）；commit_accepted_answer必需消费同一物理运行的interrupt_event，运行时及直接组件消费者同步切换；将原保存前取消核查移入存储事务，并在状态／历史实际保存后、原子事务退出前复核。取消按既有ContractError恢复AA／状态／历史／制品原字节，不留无信号旧调用入口；程序未运行。；AA已有路径不再只核answer_id后覆盖；完整对象相同才复用原原件，内容冲突保持原字节。原target_persistence扩真实候选孤存CRLF复用与同ID冲突两模式，原候选15／180、成功冷读导出及失败完整状态／磁盘回滚判据保留，未运行。/待证 |
| P4-09 | §5-M18 | 取消／并发／迟到／确认恢复和轮次终态迁统一控制：提交、恢复、停止前后均用同一请求／运行身份／版本及效果，迟到回包不能覆已提交结果。 | execution_control、RunStates、Loop、confirmation、runtime、持久终态／页面。 | 取消不追加成功，重复resume不重复效果；运行completed与业务partial独立，未知在途保真实状态，不由TaskManager或前端猜。 | 部分；_commit_business_change将实际状态保存、提交后原请求归属复核及admission前移置于既有rollback_atomic_writes，异常同时恢复原状态字节与内存／context；无新增控制器或调用。四种登记故障的具名程序未运行，其他并发／迟到及确认链未全闭。；原answer_targets保存故障族扩cancel_after_save／cancel_after_history，在实际状态保存和CAS历史保存后设置同一个运行事件；核旧字节／完整状态回滚、无公开AA及cancelled终态，保原ok／四保存故障；其他并发／迟到仍待核。/待证 |
| P4-10 | §5-M13／M18 | 公开／持久reader统一精确AA：public_messages、accepted_answers／history、会话API、工作台、app.js、CLI及报告导出读同一接受身份／正式成员，取消latest与前端事实重判。 | 正文、SSE、侧栏／图、刷新／重启／冷读、MD／HTML及原保留格式。 | 正文／图／方法／假设／建议／缺口在各界面一致，下载实际打开；只存在文件或API路径不签可用，先行核验结果不冒充正式完成。 | 实施中（同AA建议与元信息索引到共享侧栏；HTTP会话下载与模型导出共用精确历史快照／原子写入属主，CLI目录直接读静态材料；正文／图与全部冷热格式及实际下载仍未全证）；原终端／HTTP正文图表投影程序的整会话导出改宿主export_session_history准确sid，不裸调模型工具；保单答选定图与整会话include-all原范围及旧AA／图字节，未运行。/待证 |
| P4-11 | §5-M14 | answer_source／continuation_view／turns：唯一可核原答直接按本轮范围供正文、事实、方法、限制、未完项与成员；取消必须rewrite_answer先只选源、下一轮submit_answer，以及prepare／重选／强制分页。 | 公开terminal合同、实际SDK、authorize_rewrite、正常／B／审核／失败、原答控制及冷恢复。 | 只改表达在同次终稿交付、计算计数不增；真多解仍准确选择／原卡，显式详情读取仍守读权，不保旧两轮作者或转发工具。 | 实施中（公开合同及全部rewrite_answer工具作者已退，同次submit携原答／正文；远距候选实际正文与方法元信息直接供料并去消息重复；原卡／容量／持久程序仍待全核）/待证 |
| P4-12 | §5-M14／用户链C04–C12 | 准确续问／累计／远距引用：选择真实业务／AA／本轮必要成员，A交甲、B补乙、C累计取实际正式组成，原答partial／answered标签不代成员证明。 | history_origins／answer_source、主／审核取材、业务owner、换源撤回、冷读和终稿。 | 短继续承接相关未完项，独立新题不继承所有旧缺口；已有prior_delivery引用不自动升级完成；找不到原答准确缺口，不取latest／标题猜。 | 部分/待证 |
| P4-13 | §5-M01／M14／§8 | compact与原答恢复：先保存逐SHA完整轮次／AA／工具配对，实际缩短上下文；按本轮供必要历史与证据，去重复原答／执行上下文副本，不丢有效否定／修订或必要反证。 | compact、源分页／complete_reads、RequestFrame、主／辅助SDK、history／confirmation及cold Context。 | 压缩后精确改写／历史对照／确认幂等读同一档；摘要不变原文／事实权威，单短轮不伪造可压缩，不用历史前N字符静默裁义务。 | 部分/待证 |
| P4-14 | §8存量状态 | 历史AA／原请求／源／结果作为数据原字节可读；活动旧计划只承接可核请求、来源、真实确认与已发生结果，不默认转换旧执行权或回放副作用。 | AnalysisState序列化／load、Workspace、confirmation检查点、原件／AA reader、RunStates。 | 存量迁移原子、幂等、失败回滚；无法证明可恢复动作明确中止／需新请求，不伪完成；无旧plan loader／作者／执行fallback或通用迁移运行器。 | 实施中（坏／不可读／错会话状态拒绝覆盖，历史AA保字节；冷恢复无身份旧源的重解析／清洗／备份提升已删，保精确快照；原40／25行及历史不读源／新许可才载入程序已迁，其余活动旧状态消费者待核）/待证 |
| P4-15 | 用户链§4／§5-M18 | 跨入口／冷热链迁同一合同：CLI、同步／流式、Web上传／原卡、直接组件、错误恢复和分支共享当前请求、真实结果、正确原答及公开终态。 | REPL／agent_manager、chat／resume／uploads／sessions／artifacts、实际浏览器与持久对象。 | 同会话刷新／重启／导出及分支历史语义一致；父答案不自动授分支事实，HTTP-only不代浏览器／picker／下载；无文件局部通过不代数据链。 | 实施中（CLI resume新建正确身份Loop／Context并复用当前客户端，只恢复精确快照、不改旧Loop身份；共享会话下载／CLI静态目录和PDF当前模式已切，CLI／流式／确认／分支完整链未闭）/待证 |

### 3.5 P5 外围完整退出、材料／配置及每个测试族的具体迁移

所有者按各行现有功能归属迁，不按目录整包删。P5-01–P5-13是生产／材料职责；P5-14–P5-28是本包必须同时迁好的独立验证程序与原判据，当前不启动行为测试。

| 任务 | 设计来源 | 具体执行／修改／删除 | 必须迁移的消费者 | 交付与完成判据 | 状态：实施／验证 |
| --- | --- | --- | --- | --- | --- |
| P5-01 | §6第1项／§5-M06／09 | 完整退出通用待办：task_create／get／list／update、普通依赖／CRUD、TaskManager运行控制／持久读写、tasks API、侧栏、CLI和专属测试；清剩余导入、状态、效果和publication清任务接线。 | Registry／SDK／发现、Loop／Context、UI／REPL、项目／会话加载、测试作者。 | 不恢复已删除文件／禁用转发；运行进度／停止由RunStates，交付由回执／AA；历史任务仅存档，接口404本身不代保留能力验收。 | 主干已退/待证 |
| P5-02 | §6第2项 | 完整退出MCP：add／enable／disable／delete／list_mcp_servers、call_mcp_tool、动态schema／工具注册、连接／生命周期、Agent／Web／CLI管理及仅供MCP的配置／依赖／测试。 | 启动导入／Registry、模型schema／发现、配置加载、预检、管理UI／API和命令。 | 启动及新请求无远端连接／动态注册／旧目录占位／禁用备用链；保上传、SQL、当前本地工具和原LLM传输，不按包名误删仍有活职责的依赖。 | 主干已退/待证 |
| P5-03 | §6第3项 | 动态Skills安装／load／unload／enable／disable／delete、会话loaded状态／注入、全局配置及Web／CLI管理和专属测试退出；静态list_skills只读受版本控制材料目录与实际身份。 | skills catalogue、skill_tools、prompts／context、Registry／SDK、管理路由／JS、配置。 | 必要方法可发现／按需读取，静态目录源文件／SHA一致且可真实为空；无enabled／loaded效果宣称、动态服务或旧生命周期转发。 | 主干已退；目录真实回执的静态文件引用已接同请求同C14的read_file消费者，先核精确目录来源／派发和原SHA，不从methods目录本身放权；未列文件／缺生产者零读取、目录绑定篡改及字节变更拒绝配实际正确页程序已补未运行/待证 |
| P5-04 | §6第3项／§5-M01 | 静态材料内容同步：full_report／ecommerce等SKILL与catalogue说明移除tools_required强制调用、Block必问、报错求用户指导、强制完整报告／假设流程；保可选方法及前提。 | 受控材料／哈希、实际注入／只读目录、模型提示、业务确认及测试期望。 | 简单统计不被材料拉成全流程；技术错误反馈真实合同并在范围内修正，实质业务歧义才原卡；不因保材料重建动态Skills或规划器。 | 实施已改（full_report／ecommerce移除强制工具／Block必问／报错求指导及强制假设流程；实际注入仍待核）/待证 |
| P5-05 | §6第4项 | 知识写入／规则管理退出：create_knowledge_item／update_project_rules、知识创建／更新／删除／弃用／恢复API／管理UI、经验确认等写链及只供写入的状态／缓存／测试。 | knowledge_tools、management／capability_admin、CLI／Web、效果合同及配置。 | 保search_knowledge／retrieve_knowledge_context／show_project_rules、必要只读参考及EvidenceStore；共享只读模型／索引不整包删，资料维护归版本控制／受控运维。 | 主干已退/待证 |
| P5-06 | §6第5项／§4.1 | 自动长期记忆create／list／extract候选、confirm、晋升／拒绝／弃用、管理API／UI、自动注入／检索兼容及后台存储运行链全退出；解除EvidenceStore索引顺带抽记忆的耦合。 | knowledge/retrieval／models／sqlite、context／prompts、session索引、管理／CLI、配置与测试。 | 连续会话／完整历史／压缩／显式当前偏好／确认和证据索引保留；旧记忆数据不自动变当前规则／许可／事实，不能为历史字段恢复MemoryStore。 | 实施中（主动运行链已退；现移除自动晋升来源枚举，来源按原字符串留数据，当前list／search／自动retrieve在读内容前仅取受控user／import；旧记录只按明确ID读取，不改索引行或原件；999旧晋升与42／5正式参考、缺旧文件不污染当前检索程序已补，未运行）/待证 |
| P5-07 | §6第6项 | 通用文件助手收敛：删write_file／edit_file、任意路径写／编辑／递归扫描合同、权限、效果和适配；read_file／list_files仅当前有权选定来源、真实工具原件、受控产物和静态材料。 | file_ops、Registry／SDK、operation/effects、目录／元信息、页读取、历史证据与导出。 | 分页／精确SHA／当前读权可核；目录可见不授权内容读取或计算，A许可不读B、不能遍历整工作树；必要产物由真实工具／图／受控导出写。 | 实施中（通用写／编辑已退；当前文件默认值归Registry签名；原分页组件8方法迁同次C14与真实直接／Registry／正常schema入口，保UTF-8／CRLF、行数／700字符、偏移／EOF、返回类型、旧结果原件及页摘要不再截短；未选B字节读取顺序及直接派发参数身份已修，成对程序未运行；混合质量／类型建议／解释、目录及正常原问／持久尾链仍未全闭）/待证 |
| P5-08 | §6第7项／§5-M17 | 删除仅data转发的export_output工具／schema／SDK／CLI／权限效果接线和别名专属测试；全部调用者直接迁export_data，不保wrapper／旧参数转发。 | data_io、工具发现／提示、operation绑定、应用导出、测试作者和当前文档。 | CSV／Excel／JSON原值、无损／时间及类型说明、字节／路径／回滚原合同保留；报告／会话MD／HTML等仍取精确AA，不把别名退出当删除导出。 | 主干已退/待证 |
| P5-09 | §6第8项 | 项目／对象UI仅保空间新建、列表／选择与会话分组；删项目重命名／删除、已有会话跨项目搬迁／解绑、独立管理面板及API／CLI／别名／专属测试。 | objects路由、project／session状态、app.js／模板、REPL／命令、源／历史绑定。 | 新会话选空间，现有归属不借管理改写；稳定命名空间、源版／血缘／隔离保留，业务目标与来源对象属主不因文件名objects被整删。 | 主干已退/待证 |
| P5-10 | §6末段 | 只读元信息合同直接切换：保file contents／entries、datasets／transform_history、静态方法目录及真实空集合；删mcp_servers／mcp_health、动态Skills loaded／enabled的生产／schema／native／状态和读取者。 | list_data／file／skills、交付声明、catalog快照／产品、审核／AA及冷reader、Web／CLI。 | 元信息无dataset_inputs／计划／任务也可正常交付；目录／缓存不授内容或远端权限，无空表／未知状态兼容占位；历史原件保数据性质。 | 实施中（当前正式效果合同及renderer退出task／memory／skill对象和enabled／loaded回退；只接受真实保留生产者的dataset／file／business_task／program_output，原AA读取保退休字段为原始数据；完整持久元信息消费者未全核）/待证 |
| P5-11 | §6删除闭包／§8 | 配置／依赖／启动预检同包清理：删除仅服务退役功能的配置字段、环境变量、初始化、后台线程／连接、功能开关、依赖和各消费者；不保无用途占位。 | config、bootstrap／Registry、CLI／Web设置、dependency_preflight、runner声明变量／fingerprint。 | 以当前活属主的完整隔离集合冻结，不为历史31字段数保虚假配置；workspace／sessions／原件、来源权限和预算隔离不减；不影响其他活消费者。 | 实施中（无生产消费者的Registry动态add及旧按名依赖状态／帧字段已清；当前配置／预检与保留入口仍待全核）/待证 |
| P5-12 | §5–8／§6删除闭包 | 当前能力文档／材料与实现同包：README、三PRD、两设计、验收导航、TESTING／操作规程、公开schema／目录说明同步保留／收敛／退出；唯一计划只维护任务／当前证据。 | 用户可见说明、提示／SDK说明、测试入口、原180／77当前导航与已批准范围映射。 | 不再宣称自动经验积累／动态MCP／待办／任意文件助手；原需求／数值／历史行不改成通过，批准退出和实际实现／验证分开。 | 迁移中（README／手册／PRD／设计／TESTING／控制规程及统一验收退休范围同步；当前实现与静态／行为资格分开；load_data实际SDK说明移除自动洞察／所有计算必载入的退休承诺，read_file说明准确选定范围；剩余导航仍待全核）/待证 |
| P5-13 | §8／§1.2 | 整体瘦身按实际职责：核源／范围／证据／资格重复实现、孤立helper、动态导入／回调／旧字段／持久loader是否仍裁新请求；必要职责归原属主后立即删退休代码及接线。 | 所有改动生产者、公开／直接／回退／恢复／持久消费者、测试；包含迁目录后的新增文件。 | 用完整调用链、实际请求／产品与反证证明退出；Git差异按整个职责范围计净变化，移动目录／文件变小不算闭合，无删行／删测试百分比目标。 | 实施中（图表进程级session setter／全局变量及无会话写项目fallback连Loop／CLI／文件／输入／报告／记录调用者同退；会话元信息归现Context闭包getter，无旧转发；当前效果退休种类／验证／renderer分支及自动晋升来源枚举连公开导出、只读材料夹具同退；factor_relationships孤立裸读取包装已在唯一消费者迁真实attribution_analysis后删除，原OLS／HC3／Holm／VIF算法未改；其余职责及持久读取未全核）/待证 |
| P5-14 | §7第1族 | 迁test_native_publication_statistics／models／time_series／grouped_analysis／transforms／effects／products：去强制计划夹具，保每种真实方法／模式、数值、有效／排除样本、源版、适用条件、图／效果原件。 | 真实工具→派发binding→native／products→AA／持久reader；按原77／PRD逐模式映射。 | 分布／相关／A-B／DID／ML/SHAP／时序拟合预测／EDA多源／变换／模拟等原独立oracle不改；metrics路径错误先对实际结果归因，不靠改数求绿。 | 迁移中（原五native方法族保模式／数值／容差，首次输入不借冷恢复覆盖、富结果及有效参数／真实版本保留；artifact、时段比较、pipeline88／综合72／优化26／单位11+13+4个现存方法已迁具名准入及独立原件，数量仅声明不计通过；slice2保23方法，转换／配对61与排除1、-1220.1311／.0186／.027699、重复468／7206／6738、D05的59／1926原值保留；五文件格式、GBK／显式格式、准确load→reload历史、原子失败及SQL族迁真实输入／存储属主。原simple／prophet和坏期数仍明确拒，slice3_method_tools的曲线／预测／因素／相关直接与Registry入口迁实际派发；原D09的.1880／-.7167／.9824容差、零排除6、F2宽长／加权／成熟／零值矩阵、30点／缺1日／预测5及24／7点预测6、.3/.5/.7全对强度边界保留；原留存文件均具名依赖，全部未运行，相关格式／模式及其余消费者继续核）；原R07四个程序保原oracle及数值，改实际方法链、完整父源／原字节及研究注解／事实分层，缺指定原件单列skip；载入信任及brief实际回执迁移，全部未运行。；共享synthesis_publication三类输入及三点曲线迁持久源，保.2296／D30未知、三拟合族及正常图HTML／受控PNG失败；曲线研究注解走真实派发，原错误参数篡改显式核原回执不再形成事实／实际缺口，不借all(empty)代签。原F1成本五模式／M03否定留存收益124输入迁真实载入；生成副本原10+20=30保实际load→export→load、不同版本及session_generated根来源，独立统计不能满足原上传义务；均未运行。；answer_content_coverage／answer_numeric_consistency／answer_publication_contract／basic_summary_binding保全部原声明及原oracle；大小三档同会话改实际版本持久化／冷打开后新请求，不用活动facade.add或静态语法代实际结果。其余Workspace初始／故障消费者继续核。；当前未提交的原方法／字段／容量输入准备迁移已保存：n2_r3_repair、n2_request_delivery、native_producer_admission、native_input_fields及150组容量回退改受控持久输入；原143／零斜率／均值10、两日10／11、60行方法族、Amount101—112与150组原值保留。仅初始准备迁移，相关换版故障未全闭，程序未运行。/待证 |
| P5-15 | §7第2族／§1.3回执前置 | 迁test_execution_authorization及C14/local permission族：替换首批allowed_contracts／参数先验清单观察，使用实际独立范围请求与宿主派发；固定作者只能回答自己用途。 | 正常／直接／SDK、分轮、scope、实际工具次数、原回执／效果；不改黄金主响应。 | 合法后继／技术修正／跨轮通过，越源／版／窗／副作用、n10→11仍拒；缺帧／未知／拒绝无效果，目标前置已到达而非helper先错代签。 | 迁移中（缺帧、封存派发坏字节、引号列名及窗口兄弟限制保同次C14／真实入口；同批／分轮省略／显式默认n10与csv核一次真实作用及原值；未获准B在路径边界内而零hash读取，同值／异值各配合法A；直接当前派发参数与原wire的bool／int／float差异用实际合法分页作前置、核错误提议零读取。interaction13入口／52方法及confirmation52方法仍保原判据，程序均未运行，架构嵌套字段错误迁正常schema入口、真实曲线用完整x/y派发而非事后手建回执；项目隔离程序改两个真实Loop各自持久a／b原件和独立C14，切换前原域归idle且不借旧许可；数据需求及前后30天方案沿原记录属主和准确会话目录，均未运行；其余参数／分轮／恢复族未全迁）；上传对象选择程序保卡本身零效果，C14与后续实际替换分责；多映射和不同权限作者仍各只一次；正常及拒绝消费者未全闭。；原business_registration的save／cancel不再以未封存裸调用观察早错，改真实派发后定点、实际写后异常／取消及合法恢复成对程序；原请求／源版／C14保同一身份，未运行。；原合同漂移四刺激（说明、callable、同schema替身、仅code_filename）继续核实际SDK定义／完整合同原件和零执行，改消费business_scope的真实方法限制，不读退休allowed_contracts；预算三档及非法／非fresh／在途漂移、来源理由与纯表达无执行观察同步当前deny／rejected／unavailable合同，全部未运行。；core_business_scope的合法后继不只查许可，实际同C14预览5行及describe12行；备用源999与独立second999改持久原输入，变版反例通过宿主外部真实写入挑战同一旧许可，参数11／错方法保原拒绝并核Registry实际派发拒绝码及零成功回执，未运行。；n2c_derived_source_handoff改真实文件reload，删除手造源身份；无生产回执的同值子表、改变输出均由宿主实际持久写入，不伪造source_identities字典；拒绝消费者同时走Registry，独立原合计180与合法derived360保留，未运行。/待证 |
| P5-16 | §7第3族 | 迁test_stage3c0b_execution_scope及scoped_workspace_*：保真实Workspace／Python／SQL／多源／synthesis／子表／跨会话／错版／原始读取域，去TaskManager活动游标与planning载体断言。 | 当前请求／C14、Context冷热、Workspace真实存储和权限、直接入口。 | 正例真实计算／读原件，负例在目标读取边界拒绝；宿主存储和模型执行分责，不能统一提前error代全部安全反例。 | 迁移中（idle／扩域／Context复制／外token及精确快照反例接当前域；新增无身份旧输入零解析／零备份晋升、恢复后仍无读权与新许可真实42合计程序；其他Python／多源组件未全闭）；field_decision_roles的F2长／宽及非缺失count输入改受控宿主持久源，原真实cleaning风险原件、字段用途与population100／300、成熟度7／3、缺失／零值判据不变；不借facade.add补新模型源。全部未运行。；C13 DID及C15分类／SHAP／敏感性source_version反例改宿主真实持久换版，不借被拒facade.add；旧证明在原数据reader前拒绝，DID另恢复全部原持久字节核原同scope证明合法，原风险SHA及原标签／分组／算法断言保留，未运行。/待证 |
| P5-17 | §7第4族 | 拆迁test_stage3c0b_plan_contracts：保六图／实际参数／来源／方法／真实上限／业务变更独有断言，移到新正常链；删除环、步骤编号、DAG配额等纯结构断言。 | 现Registry／工具声明、业务owner、实际回执／产品及正式范围，全部原独立输入／oracle。 | 一项原业务断言有明确新落点／对应模式；不能整文件按plan名删，也不能为原结构正例恢复计划接口。 | 迁移中（1／4／16输入、17／重复／隐读反例已切；六图缺口用六种真实图类型，M03正常程序逐六来源核原两窗10n／11n／n／10%、两窗各1行及六证据图SHA，不以占位view类型或结构代替；全部参数／业务变化消费者未全核）/待证 |
| P5-18 | §7第5族 | 退役test_stage3c0b_workflow_projection的自动任务投影／同plan重用tasks专属断言；把实际计算、前序依赖、一次副作用原独有断言先迁Loop动作／回执。 | 真实前序→实际工具→产物／效果／终态，原正反输入与故障边界。 | 不保空projector或测试专用旧作者；迁移后的反例确实能推翻错误依赖／重复作用，旧结构删除不伪称方法通过。 | 迁移中（旧自动任务投影已退；原12行／均值15与两个Python原程序从真实文件载入后沿同原问派发／审核，不靠测试手建trust或任务；完整依赖／一次效果消费者未闭）/待证 |
| P5-19 | §7第6族 | 迁test_task_reconcile_completion_owner、test_n2_task_lifecycle_projection、test_publication_task_closure：去task complete／publication清任务断言，保真实结果、fresh原件、取消／超时／未知在途／一次效果及公开终态。 | 回执／RunStates／AA／正常与故障恢复，不注入task状态造完成。 | 已计算结果与partial准确，旧步骤／同值不能借用当前证明；新正常入口及冷持久消费者保原失败可检出性。 | 迁移中（已从23e2940e父提交读回原件；纯task关闭／reconcile计数退出，原mean30保现filter见证；现snapshot独立sum30程序扩来源／结果／实际派发字节在新收集／发出草案／提交前变化，载入夹具接真实C14；RunStates冷热取消／失败／未知和partial程序保留，全部实际公开终态尚未证）/待证 |
| P5-20 | §7第7族 | 拆test_n2c_task_result_references、test_task_manager_scope／versioning等混合文件：通用CRUD／实例／版本专属功能随批准退出删，结果错引用／坏SHA／跨域／源版等核心安全断言迁实际新载体。 | 真实派发／原件／operation／公开读取／当前作用域，不按旧文件名整删。 | 每个保留核心反例到达原目标边界；批准产品退出单列，不能以404／unknown tool算保留能力通过或恢复通用TaskManager。 | 迁移中（核到实际原文件test_task_plan_versioning的4项为退休任务／plan状态专属；原scope混合的-1752净值、56样本／.9825拟合注解迁当前真实回执前置下的缺失／未执行工具拒绝及零AA；原读取／导出作用的省略／显式默认值重复程序迁同一次C14及新调用ID；原test_n2c_task_result_references共享判据迁test_confirmation_result_references：真实10／20／30派生表→原卡→原值CSV，核卡前／后生产、暖冷、新SDK ID、坏生产者原件、漏必需导出、重复作用／resume；导出沿真实artifact合同，partial不冒充完成；程序未运行，换源回滚及跨域共享反例仍须逐个迁闭，不用纯CRUD退出代签）/待证 |
| P5-21 | §7第8族／§1.3假设尾链 | 迁test_hypothesis_delivery_lifecycle、test_hypotheses、test_slice3_hypotheses：替换plan／step／task断言，保完整命题、H20／30真样本、支持反证两顺序、H12下一步、换版局部失效、旧AA不变与一次审核。 | 候选→真实统计／检验→原件→正式保留集合→工作台／冷读，旧helper独有断言迁同次审核链。 | 趋势与比较原证据实际保留，弱方向不能证明强命题；不能只状态单测通过或改提示模板签全生命周期。 | 迁移中（原H数值、双到达顺序、H20／30、H12及弱方向／强命题接实际派发→一次审核→AA；新候选空关系账本／自动建议字段已退，Q14实际统计原件缺失与H12角色元信息缺失分开；真实换版及暖冷父源适用程序已迁，全部生命周期未证）；原slice3假设两个研究注解作者直接／Registry均切实际native调用；原S5双候选180／0先真实reload并建立准确新原问，保实际12行／180合计与候选原命题；其余完整生命周期／公开尾链待核。/待证 |
| P5-22 | §7第9族 | 迁test_n2c_m04_split_admission：保候选N轮、真实统计／检验N+1轮各提一次、同范围继续和实际前序，删除只保批次动作清单的作者假设。 | 主／C14用途、真实tool calls／回执／效果、同批与分轮。 | 统计确实运行且不重复，后轮合法动作可执行；旧许可不能扩大窗口／来源或重复副作用，误拒／越权成对可检出。 | 迁移中（保原三日10／20／20、完整四命题及原批次；作者先真实载入，候选N／检验N+1沿一次范围C14；合法后轮窗与显式窗口限制成对、重复声明保一个原件且物理调用各留回执；SDK／事件及完整结果待证）/待证 |
| P5-23 | §7第10族／EVD-01–08 | 迁test_evidence_receipts／projection_contracts／store：旧step/task载体改真实不可变派发与原件；补无研究登记自动留证、完整结果恢复、坏SHA／错版／跨域／重复callID、索引与事实分层。 | 实际授权与工具→完整结果／hash→段落证据／AA→压缩／冷读／导出，证据索引自动化。 | 先证真实前置已到，再核原件／引用；研究注解／置信度不授事实；未在旧批收集的store不冒充已验，内存／存储故障可真实检出。 | 迁移中（原71／1818／684及248／.000112／.98等独立值保原，研究输入／JSON／置信度／关系负例到真实生产者；完整原件与摘要分层、旧索引不可替坏件、来源／结果／派发字节晚变程序已迁。analysis_quality保21方法：四真实文件仅按各自必要原件具名skip、加载错误不再skip，9指标／连续付费等独立数学oracle保宿主原件，35%／31.8%／7/63／15／12／50及原局限性保注解、实际12条回执不推因果或自动阈值；单轮不伪造压缩，完整多轮原件另有既有程序。全部未运行；质量六原输入／八类篡改、类型12规则及301条／20不同值／8展示、解释10列／六实际peer／日期80%与75%相邻例均保真实前置；闲置缺帧与故障读取域配实际成功前置，旧planning专属退出；原同HTTP上传／SSE／冷读／导出程序保留，均未运行。另迁verification_layer原7声明、quality_control原3、stage3c0b_evidence_contracts原7及system_data_analysis_quality_audit原4：真实合计180／三点斜率5、原5／120／10000／365天及DID1200自报保注解；删已退verify_analysis_claims引用，未执行工具／空选择拒绝，预览不补样本与显著性；真实游戏ARPU误差<.002、加权留存差>.001、匹配率≥.9和证据检索预算800／1200原判据保留，各项只按必要原件具名skip；均未运行。完整结果／压缩／跨域／故障及公开消费者未全闭）；上传持久化三故障改在真实C14／准入／封存派发后观察生产者，实际快照／元信息／状态写入后注入异常；保producer原状态字节及旧10／新20回滚、全持久数据／票据不变和零成功回执，区别外层失败记账；未运行。/待证 |
| P5-24 | §7第11族／§1.3续问与保存 | 迁test_shared_contract_normal_chains／unknown_first_answer_review／completed_business_continuation：保有用咨询、零成本合法、缺必要净值不完成、换源／撤回只改对应、准确原答零重算和冷读／导出。 | 正常应用链／原卡／真实原件／AA／当前终态；事务底层与runtime各按原职责观察。 | 已有prior_delivery不凭标签升级完成；底层OSError核回滚／抛出，runtime核准确未发布和旧AA不变，不靠旧helper返回形状改生产语义。 | 迁移中（准确原答／远距／跨会话／多解卡／重写作者已切；原M06旧派生999／正式86的换版程序改真实新源和冷请求，旧回执原样保留；F1 related原卡已迁实际新源载入／同一原业务替换与继续，直接问卡接真实派发且删除手改turn ID；原卡字节与绑定失效判据保留；历史票据恢复不读取已退加载标志，沿准确归档证明供选，原AA字节保持程序已补未运行；原压缩后会话导出使用准确export_session_history宿主读取，不执行裸模型工具或改会话getter；模型／Registry导出格式程序用新规范原问和实际当前派发，旧公开原消息保留；其他原上传程序未闭）；unknown-first-answer与shared session目的作者切当前v4，原咨询／冷／混合／上传／意外工具与保存恢复输入保留；不因旧schema早错代发布审核／交付，程序未运行。；原持久组件helper及严格观察签名均传实际Loop停止事件；原HTTP保存故障输入／15与180候选值和冷读导出正例保留，新取消模式未运行。；n2_current_contract_journeys、n2c_s4_host_inclusion、n2_publication_simplification原M01准备切真实载入回执，封存ZIP原CSV字节不改；这些仍是有具名准备输入的离线公开链程序，不代新上传正常矩阵或Provider资格。/待证 |
| P5-25 | §7第12族／REC／HYP | 保recommendations／conditional_action、trust inspector／workbench独有断言，合并重复投影观察；新增或迁移两类建议的实际正式内容尾链。 | 依据／缺口、字段／区分方法、就绪性、完整AND／未来窗／验证停止、相同AA及原件身份。 | 推荐与已执行分开、不保证因果收益，用户不要建议有效；状态／JSON里存在不代正文／工作台可用，故障仍能推翻相同结论。 | 迁移中（两类正式建议与无文件方案、AND／未来窗／权限／源变及冷热导出程序已补；H建议资格直接消费同AA已审原段，旧role/template回调和缺口字段同退，原H12具体字段动作保留；浏览器及全部故障尾链未证）/待证 |
| P5-26 | §7第13族／§1.3原件不足 | 旧分类器／退休公开工具／兼容作者专属测试退出：原否定／混合目标／历史承接／数值／权限独有oracle迁新普通入口；已退O01不重列待删。历史ZIP／preimage缺失单列证据不足。 | 固定作者／component helpers、真实请求／工具／审核用途及持久读者，不读取主客户端私态生成预期。 | 无等价业务断言不得盲删，不为缺原件改SHA或伪造通过；旧协议作者不能兼答新用途，未到目标不能以任意早错代签。 | 迁移中（自动文件关系／关键词阶段回退专属判断按批准范围退出，原否定／最新／历史／质量／未知／失败均保新入口；smoke的81调用、综合流程72／优化26及phase4的15／phase_comprehensive的61个原声明均保留，数量只作静态分母。真实输入／单次C14／完整参数／原件、原50行正常与流式、两问题、坏JSON及格式错误均迁当前属主；phase解释不再替换模块workspace或以空结果跳过断言，选定peer独立许可、真实user_id／日期及2/3重合率、原结构filter／group／sort／双父merge／真实小样本注解和摘要导航已迁；恢复程序用隔离会话目录，不再import时改编码或清facade字典。各项只按必要原件具名skip，全部未运行；其他固定作者／直接与失败消费者、缺原件及完整公开尾链未闭）；n2_receipt_consumer_replay保封存v1视图／原卡文本作为数据，原source_ref仅按准确原文映射当前帧，现准确文件载入后执行当前协议；缺ZIP／原件仍按原具名依赖，不重造SHA。same_question_export的引号复合列A合计和B原11及A/B拒绝／扩展许可程序改持久源，未运行。/待证 |
| P5-27 | §7第14族／§6 | 外围管理测试逐原77变更表退休：区分批准退出专属输入／功能断言与共享核心权限／原子保存／证据／历史／导出断言，后者迁完才删对应混合实现／测试。 | 24原入口、保留／收敛文件／Skills目录／知识／项目空间、配置／预检／UI／CLI。 | 原输入／历史失败和原77行保留，批准退出不记修复通过；不为删测试而保备用实现，不遗漏保留功能的真实正常与负例。 | 迁移中（原smoke由33dcecfc的104项在0663c866批准退出6项：test_file_write_read／edit／edit_duplicate_text／edit_not_found与test_export_output_data_type／unsupported_type，均不记通过；共享hello world原字节／缺件迁受控原件reader，三格式原2×2数据迁export_data真实回读；当前效果合同以真实派生效果作正例再单改退休kind，历史AA相同字节继续可读；旧晋升元信息保原行／原文件且不进当前知识检索，其他外围混合断言未全核）；独立工具清单具名移除P5-01／05／06十个已批准退出项，保56个实际注册声明；原CRLF文件身份程序迁同一次C14／真实Registry分页，坏期望SHA精确拒绝，未运行。；瞬时目录项程序不再依赖整树扫描，先明确选定稳定／临时两原件并授权，实际list_files保partial与独立稳定项；上传混合非法路径／未选原卡改真实Registry入口，程序未运行。/待证 |
| P5-28 | §7末段／§8 | 测试去重与成本：逐输入／模式／oracle／故障可检出性证明等价后合并重复观察／构造；核H01—H12用户尾链、浏览器、持久读取及原方法独有断言不会被低层存在替代。 | 现有runner／collection／events／原件／JUnit／外层退出、冻结与独立运行身份。 | 不设删除比例／测试数量门；局部／历史批不拼完整资格，collector不是PASS，失败／阻断／未到／未执行分列；成本仅报实测范围。 | 迁移中（golden票据链／H等价观察已迁；既有smoke保98项存续声明、6项批准退出另列，81处调用用既有准入、不新建runner，元信息真空及参数错误定位、三格式回读判据同步；旧104通过数不作当前门槛，时长未测且保原180秒预算；其余去重／用户尾链未闭）/待证 |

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

- **现场／身份：** `D:\Project\Daily\data-agent`，分支 `codex/core-convergence-20261122`；接手HEAD `2041ccc35c68044da98b99d0c4be2895a5d6fcdf`，生产基点`23e2940e`，本地待验HEAD以Git为准（最近已记录`c35b134e`）。索引在每个具名检查点后为空；既有无关SaaS草稿保持未跟踪、未暂存。未发现新增属主登记或活动冻结；普通进程查询未见Python／pytest运行，CIM不可用。未切main、回退或覆盖既有迁移。
- **完整分母：** 仍为§3全部96项P1–P5。已实施内容及尚缺消费者直接记各任务行，具体文件和检查点以Git为准；不追加开发流水或平行计划。
- **当前结论：** 全部实施侧、持久／公开消费者及独有验证程序尚未闭合，§5.2不成立。P1–P5、S4及N2／N3／N4均未完成，没有冻结完整候选。尤其尚缺原请求／实际来源与全部直接入口，完整方法／EVD／HYP／REC链，正式组成／一次审核／容量／保存恢复，及P5混合原卡／生产者结果引用等消费者；不能用已删模块或已写程序代签。
- **证据范围：** 仅必要Python声明编译、AST导入／全局符号、前端语法和具名静态调用核对。57份工具schema检查只对应`684fa220`声明（唯一submit_answer、无动态add），之后未增工具schema。行为测试、collection、HTTP、浏览器和真实Provider继续停止；新程序未运行，性能未测。静态反证已纠正首次原件覆盖、原生富结果、活域切Context及裸工具夹具，仍需继续找未迁消费者。
- **下一动作：** 按§3／§4同包推进全部96项。已迁原图、信任／上传、跨轮输入／C14、曲线／生成副本／研究注解及准确导出程序未运行；业务及AA保存中取消、AA原件冲突／CRLF复用已补生产边界与程序未运行。继续核仍用Workspace活动写入的初始／换版／故障消费者（core_business_scope与字段角色已迁未运行；数学用途证明持久源复核及反例已迁未运行；继续权限／源交接等），再核完整EVD／HYP／REC、正式组成／一次审核、容量与冷热恢复。已迁内容覆盖／数值／摘要等程序不以声明数或语法代闭合；目录／规则、原卡及HTTP／浏览器尾链仍待核。单项未闭具名保留并推进独立项，不转后续优化；压缩后重读§1／§3／§7。
- **授权／出口：** 持续建立具名待验本地检查点；全部实施及消费者满足§5.2后才冻结同一完整候选集中验证。真实Provider、推送、合并与部署仍须另授权。
