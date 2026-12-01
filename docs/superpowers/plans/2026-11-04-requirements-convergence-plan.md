# Data Agent 原始需求收敛与实现简化计划

更新：2026-11-28，Asia/Shanghai。**唯一实施计划。当前阶段：按用户2026-11-28实施指令执行P1—P5，处于首包第1切片之后，实际状态见§7.4—§7.5，未签任何整包完成。** 本地离线／HTTP／同会话浏览器验证已授权；真实Provider／judge／远端MCP调用、推送、合并、部署仍须另行具名授权。

依据：[产品 PRD](../../product/data-agent-product-requirements.md)、[发布 PRD](../../product/trusted-answer-publication-requirements.md)、[上下文 PRD](../../product/2026-11-11-context-and-multiturn-requirements.md)、原 VP／IC／CP、[核心设计](../specs/2026-11-18-n2c-core-delivery-improvement-design.md)、[完整用户链](../specs/2026-11-16-full-user-chain-repair-design.md)、[冻结合同](../../audit/2026-11-28-agent-minimal-target-design-cross-review.md)及[最终综合分析](../../audit/2026-11-28-final-diagnostic-and-frozen-contract-review.md)。任务只在本文，审计文档记录原因与证据，不另建执行台账。

## 1. 产品目标与不变边界

VP 保有据分析价值与原方法／模式／真实数值，IC 保完整原问自主理解与真实业务歧义确认，CP 保完整专业内容、正式身份与可用交付。无文件咨询和数据分析共一主模型循环，不强制计划／DAG／业务登记。

A01—A08 已认可：宿主直授附件、退出独立授权模型与业务范围合同；取消数量硬门；草稿可见和执行中输入；纯改写／续问无独立许可；会话回退用分支；披露交模型与一次审核；读取结果不重算；退出宿主义务账本；更早真实协议检验。保实际访问、原算法／源版／父源、必要确认、预算、完整原件和可靠保存。

C01 采纳乙，配置仅标题／列标签／行标签／说明，保必要回退、chart_text和独立文件说明。C02 接受通用表达式、细粒度证明与自动恢复缩减，保六种一层派生、块级原样保留及准确旧结果读回，独有见证具名迁核。C03 冻结 Markdown／可选引用／一次审核合同，本轮已按全部测试结果集中分析并更新文档。C04 完善可填写推理强度的模型配置，不把推理档位当延迟根因继续研究，不默认降档。

工作台、知识／规则服务／索引、会话／单答文档导出等已批准外围继续退出；原图／数据下载、真实证据／假设／建议、静态方法、SQL／Python与最小空间选择保。没有兼容作者、旧字段转发、退休执行读者或测试专用旧入口；历史原问／结果／回执／AA作为数据保字节。

## 2. 责任、追溯和授权

原96个ID保留。本轮用户已要求统一相关文档，旧“首五格永远冻结”的写法由当前目标替换；旧96行及改前文档原字节在[本次归档](../../../artifacts/frozen-contract-doc-update-20261128/before-documents/)，[原行数据](../../../artifacts/frozen-contract-doc-update-20261128/original-96-rows.json)与[摘要](../../../artifacts/frozen-contract-doc-update-20261128/before-manifest.json)保存原职责／消费者／独有见证。不是删除原需求，也不是另建计划；当前实施只执行下表，不把旧C14／B／数字证明／工作台条文当活指令。

每个职责迁移覆盖生产者、公开合同、正常／直接工具、失败／停止／恢复、持久读取、SDK／CLI／Web、保留文件及独立验证。旧决定权退出是同包交付物，移动目录或主模型填等价新字段不算删除。原方法已正确实现者只迁消费者，不重写算法；已退函数无定义者不重新安排待删。

实现建议（如N17按实际输入供料、候选显式传递）与已认可政策分开，依据及成本见综合分析§5.1；本表安排其职责落点，不将其冒充新增用户裁决或作者协议。

状态区分：批准变更、实现缺陷、原计划内未完、存量已存在／待验证、模型不合约／语义、环境／观察器问题。静态存在或原局部通过不签整项；缺原件／失败／阻断／混杂／未到达具名保留。自然语言用途、数字／披露／覆盖及恢复保证的弱化具名记录，不修改测试把退出标通过。

用户已于2026-11-28下达实施指令（P1—P5，目标原VP／IC／CP）；付费模型／judge仍另按具名候选、原输入、预算和止损，不自动沿用本次126调用余额。保共享工作区17项既有修改、索引与SaaS草稿，不reset／clean或整树覆盖。

## 3. 具体实施与验证迁移任务

下表是原96项的当前工作，完成判据均待对应新候选验证。列“原追溯”仅指改前来源，旧文字原件可查，不作为已退机制当前要求。

### 3.1 P1 请求、直授、上下文与真实控制

| ID | 当前工作 | 生产／消费入口 | 完成判据 | 分类与当前状态 | 原追溯 |
| --- | --- | --- | --- | --- | --- |
| P1-01 | 保原问和有效修订原件／请求身份，删除业务目标、必要范围、义务覆盖账本与登记前置 | request_context／request_requirements、Loop、Service、history | 咨询／混合／多目标实际交付，原问不从工具或模型覆盖反推；旧语义账本不裁新请求 | 批准变更，待实施 | §2／§5-M02 |
| P1-02 | 取消 start／continue 为普通计算前置，保准确当前来源与真实多候选导航 | analysis_flow、Loop、工具、旧答读取 | 普通 count／sum 不登记业务也能执行；多解才确认，方案不变成强制 DAG | 计划内未完，核剩余消费者 | §2／§5-M02 |
| P1-03 | 将回退改为会话分支，退出业务目标／义务的历史事务倒回 | history、session、确认与来源读取、Web重发 | A→继续→分支→B 只用有效历史，旧答不变；外部效果不声称回滚，真正加载／保存事务仍可恢复 | 批准变更，待迁移 | §5-M02／§8／2026-11-23评审 |
| P1-04 | 保准确原话／角色／来源身份，已退中文肯定性函数不重建，清剩余语义预处理 | request source、工具供料、直接／冷读入口 | 连续原文不因分句／标点误拒；坏 ID／SHA／版可拒；同轮自然语言用途不再签旧硬许可保证 | 存量退出已见，待消费者核验 | §1.1／§5-M02／2026-11-23评审 |
| P1-05 | 咨询、数据、混合、换题返回共一主循环，无意图分类／模式路由 | Loop、SDK／CLI／Web | 无文件专业回答，有文件不强制计算，混合任务均被考虑；不增加语义模型层 | 保留主实现，待正常链验证 | §2／§5-M01 |
| P1-06 | 稳定提示、当前状态和实际请求帧去重复，保必要原问／历史／工具对／证据和真实容量 | prompts、RequestFrame、Loop、LLMClient | 实际派发材料有准确来源和必要入口，无 C14／B 副本；不静默裁任务，记录组件用量和缓存 | 计划内未完与供料缺陷 | §2／§5-M01／2026-11-23评审 |
| P1-07 | 上传仅落盘建票据，模型动作前宿主直授；不自动解析分析，不让模型回显路径 SHA 授权 | uploads、chat、data_io、Registry | 上传后无隐式计算，选中票据真实可加载；伪票据、跨会话、路径越界在读前拒绝 | A01替换，待实施 | §3.2／§5-M18 |
| P1-08 | 同会话票据及派生的稳定目录含未加载历史来源，身份由宿主绑定 | session/uploads、source catalogue、data_io、冷恢复 | M03 六票据后续仍可发现／读取；同名错版／坏SHA不替换；无需当前轮再次上传 | 已观察实现缺陷，待修 | §3.2／§5-M18 |
| P1-09 | 完整退出独立 C14 调用、授权 schema／提示／记录与主模型回显 files | execution_authorization、authorization_contracts、Loop、SDK | 实际请求无授权模型及 submit_authorization；合法调用不再受 files 猜测或 name 参数策略拒绝 | A01批准删除，待实施 | §3.1／§5-M03 |
| P1-10 | 迁 C14 历史／改写／预算承载到原来源、旧答读取和 Budget，不保转发壳 | 授权记录读者、answer_source、RunStates、Budget | 同会话直授可续用，纯改写无独立许可；实际预算与卡不因删授权丢失 | 批准变更与计划内未完 | §3.1 |
| P1-11 | 真实派发核实际来源版、全部输入、schema／参数、方法前提、资源及副作用 | Registry、Loop、工具输入属主 | 真实越界／错版／非法参数零效果，合法后继可执行；不把自然语言方法限制复建成策略语言 | 保留守卫，待迁核 | §3.2四项守卫 |
| P1-12 | 拆除 local permission 对 C14 policy 的依赖，保真正 Workspace／文件／SQL／Python 边界 | local_analysis_permission、execution_scope、工具 | 正常／直接／恢复共实际边界；同轮不要读B等旧语义硬拒不伪记通过，方法自身非法仍拒 | 批准变更，待实施 | §3.1–3.2／§5-M03／2026-11-23评审 |
| P1-13 | 直接工具也走真实请求／执行身份，合法宿主恢复明确属主 | Registry.execute、data_io提交、SDK／CLI／Web | 缺失／伪造执行身份无真实效果，冷恢复可读原件但不自动执行旧动作；不以C14缺失拒全部合法操作 | 现有接线待等价迁核 | §3.2／§5-M01 |
| P1-14 | 真实前序和一次效果由回执与操作状态证明，不用 task／业务完成 | 工具依赖、Workspace变换、效果记录 | 同名同值不能代前序；独立动作不被旧缺口吞掉，失败加载保原数据 | 保留能力，待验证 | §3.2 |
| P1-15 | 必要确认沿原卡保问题／理由／选项、对象版、有效决定和一次恢复 | confirmation、interaction、Loop、Web | M06 三卡原公式及同版复用／新版重核到达；不把选择补数据，skip／过期／重复resume无新增效果 | 计划内未完，旧词改写已退不重建 | §3.2／§5-M18／2026-11-23评审 |
| P1-16 | 预算、取消、超时、未知在途和物理调用只归现有控制属主 | Budget、execution_control、RunStates、Provider ledger | 实际调用与时间可核，耗尽停止且已发生／未执行分开；退出C14不丢预算、不新增额度或自动重试 | 保留边界，待迁核 | §3.2末段／§5-M18 |

### 3.2 P2 工具、方法与实际读域

| ID | 当前工作 | 生产／消费入口 | 完成判据 | 分类与当前状态 | 原追溯 |
| --- | --- | --- | --- | --- | --- |
| P2-01 | 交付类型和真实方法元信息归原工具／回执／产品，去计划总schema | delivery_contracts、Registry、native／products | measurement／table／series／fit／forecast／scenario／hypothesis／chart／effect 各有真实生产和消费者 | 计划内未完 | §5-M04 |
| P2-02 | 方法参数 schema、默认／显式值、真实执行与回执同源，不让模型合同重解释 | 原工具、Registry、receipt、native | 原类型／枚举／默认／finite边界不减，签名接收与公开schema一致；坏值在真实执行前给具体错误 | 保留实现与未完迁核 | §5-M04／M16／2026-11-23评审 |
| P2-03 | 退出 business_scope 语义策略；保原结果字段、单位、来源与实际输入定义 | 工具结果字段、native、Workspace | 不依赖业务账本或计划字段重建结果；真实字段完整，未知不靠模型补 | A01/A07替换，待实施 | §5-M04／M08 |
| P2-04 | 核已退 DAG、结构配额及 formal_plan_required 无剩余决定权 | 工具目录、公开schema、正常／失败入口 | 无计划普通统计真实可执行；1—16多源、真实输入／输出／时间上限保留 | 定义已退，核接线与行为 | §5-M05 |
| P2-05 | workflow_projection／commit plan 已退，清必要定义的剩余旧读者 | Loop、旧导入／持久数据读者 | 无任务投影前置或测试专用兼容作者，真实结果驱动后续 | 已观察模块退出，待验证 | §5-M06 |
| P2-06 | 活动 task／阶段／游标不再选权，真实输入域归现有属主 | execution_scope、Context、Workspace | 冷热实例同实际域，旧规划字段不授访问；不重建总scope管理器 | 计划内迁核 | §5-M07 |
| P2-07 | 退出 load_execution_plan／task fresh 事实前置，消费原真实派发与回执 | native、facts、来源版与旧结果读取 | 无plan仍可核原结果；缺真实回执、错源／版／参数仍失败，不追认伪造执行 | 计划内未完 | §5-M08 |
| P2-08 | 清 task complete／reconcile／publication清任务副作用 | RunStates、publication、Loop结果 | 运行completed与原问完成分开，partial准确，无需清任务才能结束 | 计划内迁核 | §5-M09 |
| P2-09 | Workspace只保实际数据读写、加载失败恢复与实例隔离 | Workspace、storage、SQL／Python、session Context | 跨会话／错版／越界无读取；不缓存活许可；读取快照不触发全量保存 | 保留能力与成本整改 | §3.2／§5-M07 |
| P2-10 | 受限 Python 保真实声明输入／输出、代码原件、沙盒与合法数学 | sandbox、Registry、native、原件读取 | 原inputs／outputs和有限JSON／超时保；可执行表达式不冒业务方法证明，原工具可用时不替其算法 | 保留实现，独有见证待验 | §5-M16 |
| P2-11 | SQL保只读查询、连接身份、原查询与结果快照 | load_sql、连接配置、Workspace、receipt | 无当前上传也可发现合法SQL；拒写查询／未配连接，不借文件直授扩大连接 | 保留实现，供料待迁 | §5-M16 |
| P2-12 | independent 1—16源与synthesis只消费证据不变 | multifile、全部输入父源、图与产品 | 六来源全部真实算／图／尾部事实到达，独立失败隔离，不混源单位／时间 | 正链未到达，待实现与验证 | §5-M07／M16 |
| P2-13 | 清洗／变换／派生保原算法、父源、原子性和类型未知政策 | data_clean、transform、derive_features、data_io | 原六类特征及全部模式数值不变；父源和有效／排除范围可恢复 | 保留方法，待消费者迁核 | §5-M04／M16 |
| P2-14 | 按真实需要profile／读取材料，预览完整原件引用可用 | 数据理解、静态方法、tool output | 普通计算不被全量profile或先搜索强制阻塞；必要方法前提和风险不默删 | 计划内未完 | §5-M15 |
| P2-15 | 清退旧计划schema／序列化／缓存和语义字段，实际结果类型保留 | delivery_contracts、models、旧持久读者 | 新请求无退休运行字段或旧作者；历史数据可只读，不恢复旧执行协议 | 计划内未完 | §5-M04／§8 |

### 3.3 P3 完整证据、竞争假设与建议

| ID | 当前工作 | 生产／消费入口 | 完成判据 | 分类与当前状态 | 原追溯 |
| --- | --- | --- | --- | --- | --- |
| P3-01 | 基础工具自动保存完整证据，无逐项研究登记前置 | Loop结果记录、receipt、persist_detail | 无record_evidence也有完整原结果，失败／未执行不造成功证据 | 保留核心，待正常链验证 | §4.1／EVD-01 |
| P3-02 | 生产者一次记录方法适用、参数、粒度、样本、窗、分母、单位及限制 | 原工具、evidence_statistics、native | 原方法具体条件完整可核，来源声明不冒验证，读取不再算 | 计划内未完 | §4.1／EVD-02 |
| P3-03 | 原结果／回执／SHA／副作用原件原子保存并明确归属 | data_io、_utils、atomic_files、持久读取 | 坏SHA／缺原件可检出，重复真实call一次记录；不再依赖业务义务对象 | 保留存储与迁核 | §1.3／§4.1／EVD-03 |
| P3-04 | 完整原结果、窗口预览、摘要和研究备注分层 | tool output、result reference、history compaction | 大结果和最后来源可读回，预览不能冒完整读取或全量交付 | 保留能力，待验证 | §4.1／EVD-03 |
| P3-05 | 研究注解和置信度仅是备注，按需保人工／模型记录 | record_evidence_record、hypotheses、质量测量 | 注解／方向／相似度不授事实，不因取消业务账本删除必要研究关系 | 保留核心，核旧权威退出 | §4.1／EVD-04／07 |
| P3-06 | 主张与具体真实依据、反证和方法关联，退出逐成员披露证明 | facts、native、products、audit | 宿主核真实值／源版；自由关系交一次审核；不恢复通用数量证明图 | A05变更与能力迁核 | §4.1／EVD-04 |
| P3-07 | 源版和适用条件改变只影响相关结果／关系 | lineage、hypothesis状态、历史AA | v1原件保留，v2真实检验不冒旧证据，独立有效来源保留 | M04正链未证，待验证 | §4.1／EVD-05 |
| P3-08 | 修证据分组展示与共享方法路径绑定，不重复渲染整表 | answer_source、renderer、public evidence API、Web | M05 所有作用成员方法详情准确，partial不能掩盖；一份正文多引用不显示多份整段 | 已观察缺陷与原7.2.15 | §4.1／EVD-06 |
| P3-09 | 缺失、坏原件、未核、失败和未知在途具名局部处理 | 证据读取、原审核、HTTP错误 | 独立合格结果保留；不把系统故障写成缺数据，也不以诚实缺口签可算完成 | 保留故障语义，待验证 | §4.1／EVD-08 |
| P3-10 | 竞争解释按用户目标或真实诊断需要触发，无通用登记前置 | 主循环、propose_hypotheses、实际检验 | 至少两假设要求不漏，简单合计／改写不套强制流程 | 保留核心，主链未证 | §4.2／HYP-01 |
| P3-11 | 假设保完整命题、必要ID、目标指标与源版 | hypotheses、正文／证据、历史 | 不缩成方向标签；删除业务账本不删除假设身份和版本关系 | 保留能力 | §4.2／HYP-02 |
| P3-12 | 区分性检验给信号、字段、粒度、窗口与方法前提 | 主模型方案、工具、audit | 建议与实际执行分开，缺数据可说明不可检验，不伪造支持 | 保留能力，待验证 | §4.2／HYP-03 |
| P3-13 | 实际检验关联支持／反证／冲突／未决原结果 | 统计工具、证据关系、hypothesis状态 | 双方向反例和完整原命题核，词重叠／置信度不代实际关系 | 保留能力，待验证 | §4.2／HYP-04 |
| P3-14 | 完整自由关系由原一次审核，宿主只核真实引用与源版 | hypothesis审核、products、renderer | 支持与反证并存保争议；无支持不自动反驳，候选不当事实 | 保留能力，待迁核 | §4.2／HYP-05 |
| P3-15 | 完整假设、状态、依据、方法与下一步在正文／证据可用 | 正文、准确证据入口、旧答读取 | 不以内部JSON／状态存在签可见，不恢复工作台 | 已批准载体替换，未验 | §1.3／§4.2／HYP-06 |
| P3-16 | 跨轮／换版保旧原件，必要卡及关系只局部重核 | history、lineage、hypotheses、确认 | 先真实v1再v2完成正链；无前置单列阻断，不用v2局部载入签整链 | M04依赖阻断，待验证 | §4.2／HYP-07 |
| P3-17 | 清假设旧计划／brief／测试权威，保必要事实与状态 | hypotheses、测试作者、持久数据 | 无测试专用旧接口；原H20／30与数值独有反例有具名新落点 | 计划内未完 | §4.2／§8 |
| P3-18 | 无文件给专业方案及适用边界 | 主模型、原审核、正文 | 无需上传／业务登记／终稿工具，步骤／字段／窗口有用，不虚构执行 | 局部咨询正证，完整待验 | §4.3／REC-01 |
| P3-19 | 依据真实结果给下一步分析价值、要求及可区分解释 | recommendations、正文、audit | 已就绪／缺源／待确认分明，用户不要建议有效，推荐不冒执行 | 保留能力，待验证 | §4.3／REC-02 |
| P3-20 | 条件行动保对象、未来窗、完整AND、动作、验证与停止 | 用户规则、真实依据、同次审核 | M01原规则两条件不丢，未知阈值不自造因果收益 | 正链未完成，待验证 | §4.3／REC-03 |
| P3-21 | 分析强度与执行权限分开，未验证拟合／观察保准确等级 | 原方法、hypothesis／recommendation、audit | D30情景不升验证预测，缺因果不一概禁止条件试验建议 | 保留能力，待验证 | §4.3／REC-04 |
| P3-22 | 建议资格归同一实际证据与审核，退出重复账本／工作台依赖 | 正文、证据、history、quality | 两类建议实际正式内容到达，保存／刷新同一版本，不建推荐Agent | 计划内收敛 | §4.3／REC-05 |

### 3.4 P4 Markdown、审核、提交与连续公开

| ID | 当前工作 | 生产／消费入口 | 完成判据 | 分类与当前状态 | 原追溯 |
| --- | --- | --- | --- | --- | --- |
| P4-01 | 将强制作者工具／整篇JSON改冻结Markdown；展开与最终组成一条清楚数据流 | turns、Service、runtime、Loop | 普通正文可结束，无purpose／旧runs／任意slot；待审与正式变化可解释 | C03待实施 | §2／§5-M13 |
| P4-02 | 退出必要范围分类、默认必答产品与语义覆盖，模型明确选品 | Service、request_requirements、publication view | 产品标记实际选中并按位置显示；可选量不自动选全表，未选产品不自动广播 | A07/C03待实施 | §5-M13／用户链M03 |
| P4-03 | 落实四类显示配置／chart_text及独立图／数据文件消费 | visualization、renderer、公开API、PNG／HTML／下载 | 原真实数组／参数／scope／方法／必要说明保持，友好名称准确，旧件不变 | C01待落实，已有参数不重加 | §5-M16／用户链M03 |
| P4-04 | 取消全数字门，保可选标量与六种一层派生唯一算术属主 | answer_references／expressions、turns、native | 四二元与sum/product一元以上、显式重复、规范百分比／零分母准确；旧派生读回不重算 | A02/C02/C03待实施 | §5-M10／M13 |
| P4-05 | 作者保原问解释和表达价值，产品默认说明去冗余 | 主模型、四类显示、原审核、正文 | 受众真变化，M05不能无据排除同价交易；不抄整表／不重复两套限制 | 已观察模型语义与展示问题 | §5-M13／用户链M05 |
| P4-06 | 原一次审核核自由数字／方法／完整性／披露和保留组合，返回合同同源 | audit、live_review、Service、LLMClient | 悬空标签／条件前提／M05升级能被独立判据发现；非法根字段未核状态准确，不新增二审 | 保留审核，迁核与质量缺陷 | §4.2–4.3／§5-M13 |
| P4-07 | 块级保留／删除／同次有限纠正，退出B／数字repair／容量作者和自动后写 | runtime、audit、failure、Loop终态 | 无可用审核或空终稿真实未完成，保草稿／原件；partial不伪报全部完成 | C02批准损失，待实施 | §5-M13 |
| P4-08 | 可靠正式提交保幂等／并发／必要事务；显式传实际候选和提交结果 | runtime、Service、history、Loop／Web | 同草稿幂等、保存失败不报完成、旧AA不覆盖；维护重构不成授权退出前置 | 保留保证与计划内未完 | §5-M18／§8 |
| P4-09 | 接正文草稿、默认排队、转向／迟到／取消身份，保一次真实恢复 | Loop、StreamTextDelta、SSE、前端、RunStates | 草稿可见且状态明确，声明不泄露，重试不重复，迟到不覆盖新请求 | A03/C03待实施 | §5-M18 |
| P4-10 | 公开／持久读者只读一份准确正式AA及紧凑trace | answer_source、public_messages、Web、图数据读者 | 共享组方法／正文只显示一份，坏SHA／缺失明确；不读取时重算／翻译 | 已观察缺陷与原计划未完 | §5-M13／M18／2026-11-23评审 |
| P4-11 | 准确原答／必要标量／已保存派生目录供改写及累计读取 | answer_source、continuation_view、turns、history | 零分析重算，不从正文抄数，不按当前值填旧文；作者无需rewrite_of | A04/C03待迁移 | §5-M14 |
| P4-12 | 历史目录／分页／准确ID替字面排序，保长距与全部必要来源 | answer_source、history、主模型供料 | 无词重叠也可定位，真实多解才卡，必要材料未齐明确而非不存在 | N15及M03供料缺陷 | §5-M14／用户链C04–C12 |
| P4-13 | 压缩先保原件、工具对、原问／修订／卡，精确恢复 | compaction、context、history、result reference | 活动历史确实缩短，旧AA原件不变；六图／尾部事实须有真正前置才签保真 | 局部正证，完整未验 | §5-M01／M14／§8 |
| P4-14 | 回退／冷恢复按分支和当前真实身份，不执行旧协议 | history、session、确认、数据读取 | 有效历史正确、旧卡不复活，真实数据事务保；不保业务状态事务倒回 | A04变更，待实施 | §8存量状态／2026-11-23评审 |
| P4-15 | 正常／SDK／CLI／HTTP／浏览器／冷读同合同 | 各入口、真实配置／存储Context、文件读取 | 图／数据下载来自同AA，工作台／会话文档导出退出；不靠组件夹具伪造scope | 完整消费者未验 | 用户链§4／§5-M18／2026-11-23评审 |

### 3.5 P5 外围、配置与验证迁移

| ID | 当前工作 | 生产／消费入口 | 完成判据 | 分类与当前状态 | 原追溯 |
| --- | --- | --- | --- | --- | --- |
| P5-01 | 通用待办已退出的定义不重建，核配置／公开／持久／测试死接线 | Task旧入口、Web／CLI、运行记录 | Task CRUD无新请求路径；真实运行、证据、AA和前序不被误删 | 已见模块退出，待闭合 | §6第1项／§5-M06／09 |
| P5-02 | MCP管理／目录／连接／动态注册／通用调用完整退出 | 配置、注册、Web／CLI、旧readers | 不保禁用壳或动态schema，实际本地方法和SQL保留 | 已见模块退出，待闭合 | §6第2项 |
| P5-03 | 动态Skills生命周期退出，保受控静态方法材料 | skill tools、catalog、加载配置、材料读取 | 无loaded/enabled运行状态兼容；所需静态材料正常可读 | 原批准范围，待核 | §6第3项 |
| P5-04 | 静态方法材料同步真实工具、算法及新职责 | library／skills静态文本、README、目录 | 不再要求计划／C14／数字证明前置，不伪造方法／依赖支持 | 计划内未完 | §6第3项／§5-M01 |
| P5-05 | 知识／规则服务及会话检索索引退出，共享原件职责迁活属主 | 知识工具旧消费者、历史目录、配置数值约定 | 不恢复search_knowledge等；真实证据、准确历史和必要规则数值仍可得 | 批准删除，存量退出待核 | §6第4项 |
| P5-06 | 自动长期记忆链／EvidenceStore管理退出，保完整计算证据 | 旧store consumers、后台、配置、原件 | 无候选晋升／自动注入；计算原件与假设关系不被整体删除 | 批准删除，待闭合 | §6第5项／§4.1 |
| P5-07 | 通用写／编辑退出，读限合法来源／原件／产物／静态材料 | file_ops、schema、SDK／CLI、读取守卫 | 无任意文件助手，合法分页与空集合真返回；目录不授任意路径 | 原批准范围，待核 | §6第6项 |
| P5-08 | export_output别名及会话／单答文档生成导出退出 | report旧链、API／UI／CLI、数据export | export_data CSV／Excel／JSON原值和图／数据下载保；退出项不标通过 | 批准范围，旧表矛盾已修文档 | §6第7项／§5-M17 |
| P5-09 | 空间保新建／选择／会话分组，退出重命名／删除／搬迁管理 | objects UI／API／CLI、session归属 | 稳定namespace和数据对象血缘保，不能用删除管理改写历史归属 | 原批准范围，待核 | §6第8项 |
| P5-10 | 当前元信息与工具目录只保真实活能力 | catalog、tool schema、数据／材料入口 | 无MCP／动态Skills占位，空列表不代未知；无上传仍可发现SQL／旧源 | 计划内未完 | §6末段 |
| P5-11 | C04沿现有模型设置加可填写推理强度及真实持久／请求消费 | config、GET/POST config、弹窗、LLMClient／创建者 | 输入→保存→重开→实际参数全链；未填／不支持明确、不默认降档，不增加时延对照 | 已认可配置缺口，待实施 | §6删除闭包／§8 |
| P5-12 | 正式文档统一冻结职责，保持原方法／180／77／96追溯 | 三PRD、设计、唯一计划、验收、README／手册／材料 | 旧C14／B／数量门／工作台／会话导出不再是当前指令；批准退出不记通过 | 本轮文档更新，行为未实施 | §5–8／§6删除闭包 |
| P5-13 | 清重复scope／资格／旧字段、无用helper和退休读写，完整职责净减 | 全部活生产／回退／持久消费者 | 已退函数不重新建；移动文件不算删除，无净减行比例目标 | 计划内未完 | §8／§1.2／2026-11-23评审 |
| P5-14 | 保全部原统计／模型／变换／多源／模拟独有模式和数值oracle，迁旧夹具 | native统计、models、time_series、transforms等测试 | A/B／DID／SHAP／预测／六特征等真实算法不改；真实输入原件到目标层 | 保留方法，当前整包未验 | §7第1族／2026-11-23评审 |
| P5-15 | C14专属测试退役，真实守卫和新直授正反迁正常入口 | execution_authorization／local permission测试族 | 真实越界仍拒；同轮自然语言用途旧硬保证具名弱化，不能改期望伪记原保证通过 | 批准变更，待测试迁移 | §7第2族／§1.3回执前置 |
| P5-16 | Workspace／Python／SQL／多源／父源／跨会话原读域独有反例保留 | execution_scope／scoped_workspace测试族 | 真计算正例与目标读取边界负例成对，不用unknown tool早错代安全验证 | 保留边界，待迁核 | §7第3族 |
| P5-17 | 计划结构测试拆真实图／参数／方法／范围及图内说明正反 | plan_contracts、artifact／PNG／HTML测试族 | DAG环／步骤配额退出；六图／真实数组／未知组／文件说明仍真验，不用外层文本冒图内 | 批准结构缩减，业务见证保留 | §7第4族 |
| P5-18 | workflow投影专属断言退出，实际前序／一次效果迁Loop | workflow_projection测试族 | 旧结构不恢复，错误依赖／重复副作用能被真实新链检出 | 计划内未完 | §7第5族 |
| P5-19 | task结算测试迁运行控制、真实结果和partial／取消 | task completion／lifecycle／publication测试族 | task complete不冒用户完成；超时／未知在途／冷读仍可检出 | 计划内未完 | §7第6族 |
| P5-20 | 混合旧任务／历史引用测试拆核心身份／版本／原件消费者 | result references、history／TaskManager混合族 | 坏SHA／跨域／错版真正到边界；CRUD退出不以404签核心能力通过 | 计划内未完 | §7第7族 |
| P5-21 | 假设全生命周期独有命题、H20／30、正反证及换版原例迁新链 | hypothesis delivery／hypotheses／slice族 | 完整命题、两顺序反例、H12下一步、旧AA不变，不能只状态单测签完成 | 核心正链未证 | §7第8族／§1.3假设尾链 |
| P5-22 | 分轮候选／真实检验各一次，去首批动作清单假设 | m04_split_admission测试族 | 后轮合法检验可执行，真实前序与一次副作用保；不再以C14方法猜测阻断 | 批准变更，待迁核 | §7第9族 |
| P5-23 | 证据完整原件、坏SHA／错版／重复call及自动留证见证保留 | evidence_receipts／projection／store测试族 | 研究备注不授真值，退休EvidenceStore管理断言与原件安全断言分开迁 | 计划内未完 | §7第10族／EVD-01–08 |
| P5-24 | 正常多轮／改写／确认／冷读及配置全链，修观察器参数和namespace | shared normal、unknown first、continuation、HTTP族 | M05语义升级能失败，M06卡与计算分开；0耗时评估不冒实际时延，目录复制错误不怪生产 | 已观察验证问题，待迁核 | §7第11族／§1.3续问与保存／2026-11-23评审 |
| P5-25 | 建议／条件行动与证据UI保独有可见断言，退工作台载体 | recommendations、conditional_action、Web证据族 | 完整AND／停止、真实方法状态和分组不重复；不用JSON存在代可见 | 载体替换及UI缺陷 | §7第12族／REC／HYP |
| P5-26 | 退休分类／作者／公开工具专属断言退出，业务独有输入转主循环 | 旧intent／终稿proof／兼容测试族 | Markdown、字面示例、无文件数字、混合目标仍可完成；不增“被引用才消费”条件 | C03冻结迁移 | §7第13族／§1.3原件不足 |
| P5-27 | 外围专属测试退役，权限／原子保存／证据／历史共享断言先迁 | 原77外围相关测试／配置 | 原输入和退出依据留档，未知原件具名unassessed，不为删测试保退休实现 | 批准退出，待闭合 | §7第14族／§6 |
| P5-28 | 独立内容／数值／方法判据与测试去重，修评估错参／环境／冻结范围 | quality、golden、现有runner、全部测试辅助 | 标准passed不能漏M05升级；原180／77和逐文件见证在位，七轮不代CP40，失败／阻断／混杂分列 | 计划内未完及测量缺陷 | §7末段／§8／2026-11-23评审 |

### 3.6 方法与独有输入

原工具全部声明模式、算法、数值／单位／窗口／父源／有效排除与方法条件见产品 PRD §5／§9／§10和原77表。保 A/B 配对／退化、DID效应与原区间、Pearson原值、SHAP当前模型、原预测auto/backtest、曲线普通／加权、D30层次、六类特征lag／窗口／零分母及原子性等。已退休 simple／prophet 别名不恢复，不因删计划／C14而改算法。

原机制表的重复引用不构成新分母：原始行为始终 VP84＋IC56＋CP40＝180，统一验收的机制表引用同ID不另计。原20自然问题、确认回复、复制环境尝试和恢复事件分别统计，不因多段补跑扩原问题数。

## 4. 完整职责与原设计覆盖

核心设计五类属主和原18模块落在P1—P5；EVD01—08→P3-01—09，HYP01—07→P3-10—17，REC01—05→P3-18—22。CTX01—08、DLG01—10、PUB-CTX01—05→P1与P4。C01→P4-03／05／10，C02→P4-04／07及P5测试，C03→P4作者全链，C04→P5-11及实际请求消费者。

退出需贯通公开接口、配置、schema、prompt、存储运行读写、回退与验证。真实方法／权限／确认／预算／正式保存不随旧目录删除；任何不在批准范围的能力缺失回原项处理，不能将“候选可提交”代原问完成。

### 4.1 N01—N17目标到任务对照

DEC-A／DEC-C表示用户裁决（原讨论稿短写A／C不改）；VP-A／VP-C等、IC-…、CP-AC…表示原180需求；CTX-C01—12表示上下文用户链；N为讨论稿目标／实现建议。原编号和原文字不重编。N17具体预算／供料细节是实现建议，不冒新增用户能力缩减裁决。

参考原件及采用边界见[综合分析§7](../../audit/2026-11-28-final-diagnostic-and-frozen-contract-review.md)。下表连接参考原则、目标和任务；数据真值／六种派生／四类显示／审核是本产品要求，不因参考coding agent没有对应机制就删除。

| 目标 | 参考结论或产品取舍 | 原任务 | 独立完成判据／保证变化 |
| --- | --- | --- | --- |
| N01 同会话直授来源／派生 | Pi历史／活动分支分责；DEC-A01／04 | P1-07／08／10、P4-12／14 | 后续仍能读未加载历史票据；无跨会话／任意工作区授权 |
| N02 Markdown作者 | 参考单循环／消息与执行分责；本产品简化作者 | P4-01／07、P5-24／26 | 普通正文能结束、字面代码不误消费；无终稿工具／purpose／新增识别条件 |
| N03 可选产品／标量 | 本产品准确填值能力 | P4-02／04／10／11 | 整项产品及所选值准确，手写数交原审核；不签全正文逐数证明 |
| N04 六种一层派生 | 本产品数值需求／DEC-C02 | P4-04、P5-14／26／28 | 六运算、基数／尺度／零分母／重复引用正反，旧派生读回不重算 |
| N05 块保留／有限纠正 | 本产品原一次审核、组合成立 | P4-05—08 | 未改块原样；不增二审／默认作者修复／细粒度证明 |
| N06 审核不可用 | 传输成功与交付分开、诚实失败 | P4-06／07、P5-28 | 坏回包不升正式，原件／草稿可读，自动挽救减少具名 |
| N07 乙四类显示 | 本产品业务表达；DEC-C01 | P4-03／05／10、P5-17／25 | 标题／列／行／说明、必要回退、chart_text和独立文件说明，无任意槽 |
| N08 自然语言／受众 | 消息历史承载语境，保持原语言裁决 | P1-04—06、P4-05、P5-24 | 无lang／翻译调用；表达真变化而事实／强度不漂移 |
| N09 正式保存 | 会话历史与外部效果分责 | P4-08／10／14、P5-20／24 | 幂等／并发／故障／冷读保；草稿先见不取消正式保存 |
| N10 运行中输入 | Kimi队列／转向／取消边界 | P4-09／14、P1-03／16 | 默认排队、安全边界转向，迟到归原请求，不伪回滚已派发效果 |
| N11 草稿访问投影 | Pi事件与结果分开；ZCode权限与完成分开 | P4-03／09、P5-24／25 | 未选产品／私有原件不广播，提前暴露风险按G06接受 |
| N12 内部正式记录 | 历史结构与作者正文分责；保本产品AA | P4-01／08／10／15 | 作者不填内部字段，一份body／紧凑位置／准确身份贯通读者 |
| N13 主模型选择历史 | 参考单循环按材料选择，不加枚举模型 | P1-06／08／10、P4-11／12 | 多附件／准确旧答已供料，真多解才卡；选择不反授权限 |
| N14 正文增量 | Pi事件流／Kimi控制；本项目Web接线 | P4-09／15、P5-24／25／28 | 首推理／首正文／首草稿事件／首浏览器正文绘制分开，隐藏声明和占位／替换正确 |
| N15 退出字面预选 | Pi准确历史／分支启发，不保证无限窗口 | P1-06／08、P4-11—14 | 无字面重叠仍可目录／分页／ID读回；不改名保排名裁剪 |
| N16 推理强度 | 用户DEC-C04，不以参考项目替用户降档 | P5-11／12／24、P1-06 | 输入／保存／重开／客户端／实际参数一致，无档位时延对照 |
| N17 提示组件／工具供料 | 参考工具与历史分责；稳定前缀为本项目实现建议 | P1-06、P2-01／03、P5-10／11／28 | 稳定指令／schema前缀与动态后部，常用工具无需搜索；必要证据／容量不删，不承诺缓存命中率 |

## 5. 实施顺序与验证

### 5.1 当前包顺序

1. 先落实P1直授和历史来源供料、P4作者／数字门／义务账本退出，贯通真实工具与一次审核／可靠保存；迁所有实际消费者，不保旧链回退。
2. 同包完成证据／方法／假设／建议、旧答读回、草稿控制、四类显示、配置与外围剩余接线；已有正确算法不改。
3. 原件、独立判据及具名正反核所选完整本地路径；之后在另行具名授权下更早跑七轮真实协议检验，不等完整离线全库才发现模型无法使用合同。
4. 完成完整受影响／相关／全库离线、HTTP及同会话实际浏览器与保留文件下载；不以小诊断代完整分母。CP-AC40同候选连续两次完整自然矩阵仍保，每批单独授权和原始输入冻结。

### 5.2 证据与完成

算法独立oracle、正常主循环、失败、冷热恢复、HTTP、浏览器和Provider分别陈述。实际前置必须到达；六图未产生不测假下载，v1未读不能签换版局部失效。审核／运行completed／窄标准passed与业务完成分开。内容独立判据须能推翻M05常量列语义升级，不用词相似或平均分抵消事实错误。

### 5.3 运行控制

沿[验收操作规程](../../testing/acceptance-control-routes.md)及现有脚本，不建新测试平台／台账。本轮不跑测试、启动服务或Provider；未来冻结源码、配置、原问题／CSV／卡／oracle和预算，未知在途、套餐／预算耗尽、实际候选漂移按既定规则停止。另一所有者无关讨论稿不冒原候选漂移，但真正测试输入漂移仍拒。

### 5.4 早期七轮与附录B依赖

七条逐字原问、附件SHA、五个会话组、原确认／压缩／刷新动作、VP／IC／CP判据、失败依赖及排除范围只归[统一验收§6.3](../validation/2026-09-30-trusted-answer-pipeline-acceptance.md)。预算方案：全部物理Provider starts≤120、从第一调用起7200秒派发窗口；尚未授权执行，不沿用旧800或launcher默认值。未来另冻结实际候选／配置／目的地及确认预算，本轮不运行。

附录B不是B.1→B.9全部串行，不要求全部测试迁完才做较早诊断：

| 依赖 | 可并行／前置 | 七轮和最终出口 |
| --- | --- | --- |
| B.1唯一执行＋B.5作者／SDK | 依P1直授／真实守卫、P4 Markdown／原一次审核；生产属主先稳定，薄辅助同步 | 七轮所用正常执行／作者／实际SDK须本地正反闭合 |
| B.2读写＋B.9持久／配置／旧答 | 可与执行迁移并行，真实变化属主分责 | 所选加载／卡／保存／图／旧答路径须闭合；未核C04完整UI不签其完成 |
| B.3观察器＋B.4测试组织 | 准确正文可解析后并行，保原oracle；不留长期兼容支路 | 所用本地测试须有效；纯观察成本整改不另成Provider门禁 |
| B.6历史实验／测量＋B.7runner | 随实际退休／新属主同步；默认禁Provider／隔离先成立 | 七轮用到的driver／selector／原件捕获已适配，最终collection无退休节点 |
| B.8 HTTP／浏览器＋B.9交付UI | 原问／oracle先冻结，随同一生产链接线 | 七轮实际草稿／正式／卡／六图／刷新可达，完整包再核全部其余模式／文件／链 |

七轮是同包内选定链证据，不交付半包／签P1—P5完成。候选变化后旧七轮只保原身份，最终验收须同一最终冻结候选；不能为“早”跑本地不可达路径，也不能把所有B.1—9全部验收作为七轮前置。

## 6. 历史追溯

[VP阶段记录](../validation/2026-09-06-value-preservation-stage-records.md)和[原P08计划](../validation/2026-09-07-p08-full-matrix-validation-plan.md)保历史executed_failed／not_accepted，不以局部修复转整包通过。改前计划、三PRD、设计及原180／77的本轮前字节见本次归档；更早局部批次、失败与中断仍归原候选和原件，不拼当前通过。最终诊断四有调用段＋零派发段、环境混杂和人工评估纠正见综合分析。现有源码和索引未因本轮文档更新修改。

## 7. 唯一当前状态与下一出口

### 7.1 已核实事实与证据边界

最终原候选HEAD e7ab24ba、分支codex/core-convergence-20261122，17项dirty，原1042冻结文件／索引由诊断闭合记录确认未变；当前文档已按用户指令更新，不借旧字节承诺签新实现。累计started126、pending0，服务已闭合。23条真实观察含20原问、一次卡恢复及两次混杂环境尝试；20问运行最终14 completed／6 failed，不是70%业务通过。

局部正证据：无文件咨询有内容，M05 12／120原值与浏览器刷新、部分改写，M03实际压缩和原AA保持，M06一张真实卡与准确回复。原六来源／六图、D1—D7与D30完整分析、假设v1→v2、三张必要卡／复用／换版、文件下载正链未全部成立。M05技术改写标准passed仍有无据语义升级和方法详情partial，M06窄评估纠正为passed仍无净收益计算。

### 7.2 原96项内的具体执行任务

以下保原22小节编号，细化当前任务，不另造实施阶段或任务总数。

#### 7.2.1 检查点、文档与当前写权（P5-12／13／28）

本轮只同步文档及原始追溯。后续核实际branch／HEAD／dirty／index与文件所有者，当前既有17项修改和无关SaaS保留。新目标候选与旧诊断身份分开，文档更新不签源码完成。

#### 7.2.2 早拒、预算与无进展（P1-09—16、P5-15／24／28）

具体退出：loop的_WRAP_UP_GUARD_MESSAGE／_FINALIZATION_GUARD_MESSAGE／_FINALIZATION_RECOVERY_MESSAGE／_PUBLICATION_RECOVERY_MESSAGE、_maybe_inject_wrap_up、config.wrap_up_round／WRAP_UP_ROUND及校验／测试／说明的旧固定轮次催终稿；_turn_finalization_mode／旧恢复标志、只供应terminal_tool_definitions、typed_terminal_required和closed_tool_response专用分支同步删除。不以救援作者／新循环替代。

删除300轮专用强制总结提示，收敛仅使用现有预算提示，不与8轮／finalization叠加。310轮是通用安全兜底，暂保；物理调用／时间／取消／真实无进展由现有执行控制属主结算，不因邻近终稿逻辑就删除、不新增循环上限配置／策略语言，也不把310当应跑满的额度。

turns.py:645—646处于旧execution_not_authorized分支，并非全局“参数错就收尾”；许可分支随C14删除。真实坏参数／路径／源／资源仍拒并记录，同一坏调用的重复错误由现有预算停止。软收敛或单次调用拒绝不关闭其他合法工具／ask_user_question；预算内的必要卡沿原主循环可提出，不新增补问模型。计算工具额度耗尽只关闭受该额度约束的执行；ask_user_question沿现有meta规则，在总体Provider／时间／取消边界内仍可提出，不能用全局finalization覆盖这一能力。总体Provider调用／时间预算耗尽、取消、未知在途或真实无进展硬止损后仍停止，不为提问开无限例外、不重置预算／追加作者修复。卡恢复核准确身份和已用预算。

独立出口：普通Markdown终止，无必调终稿工具；软收敛仍能发真实必要卡；重复坏调用有限停止且零副作用；总体硬预算／取消后零新派发，单个工具额度只约束对应工具；sync／stream／resume／冷恢复一致。迁Loop／execution_control／turns、config／环境／SDK／CLI／固定作者及selectors，旧finalization不得保决定权。

先删除独立授权与数量门制造的拒绝循环，不另扩旧错误豁免。原C14承载的预算回既有Budget配置与物理调用属主，固定宿主配置不由新意图模型推断。拒绝／技术修正／实际成功效果分开；无进展停止和资源边界保。

#### 7.2.3 完整原输入、存储根与夹具（P1-08／13、P5-14／16／23）

原CSV／query／params／全部源和回执可核；复制目录与原许可绑定不同的环境尝试单列。新合同不再依赖旧许可，但会话／原件真实路径和存储Context仍需正确；不能放宽生产边界来迎合错夹具。

#### 7.2.4 正常执行属主与测试编排（P1-13、P5-14／17／20／24）

本轮已核辅助第二执行体、五处test调用test及固定作者／SDK观察耦合；具体删除片段、消费者和独有断言承接见附录B.1／B.3—B.6，不只按原则迁移。

测试辅助只构造输入并调用真实被测入口，不手写另一套Loop／授权／发布、不调用其他test函数编排。重复观察可合并，原独有数值／权限／故障到原目标边界；不以任意早错代通过。

#### 7.2.5 多会话与配置Context隔离（P2-09、P5-11／16／20／24）

HTTP／CLI／质量测量和冷恢复消费真实session／workspace配置，不借全局活scope。C04贯通弹窗、API白名单、配置读写、客户端创建及请求，支持／未填／非法值明确，不改在测帧、不另做时延对照。

#### 7.2.6 首次统计、选择与恢复（P1-07／08／15、P4-14、P5-24）

原问明确时不强制业务登记；真正成本／分母／字段意义未定才卡。保原题理由和选项，不能按amount标签改造用户目标；选择不补数据，同版复用／新版重核真实到计算，旧卡不被分支复活。

#### 7.2.7 实际产出、选品与原问完整性（P3-08、P4-02／05／07、P5-24）

工具回执只证实际产出，不自动默认必答或反推原问。删除业务义务账本和必要范围分类；主模型选产品／位置，原审核对照完整原问。整项引用与标量不同，独立验收保可算结果分母。

#### 7.2.8 直授、SQL与真实工具合同（P1-09—13、P2-02／09／11、P5-15）

C14作者、策略schema、files回显、parameter_limits／answer_refs／output_limits及其运行读者完整退出。实际SQL连接／只读查询、Python／文件边界、schema默认参数与方法前提保。M06 name公开／消费冲突随旧政策删除，不新增补丁语言。

#### 7.2.9 EVD、假设与两类建议（P3-01—22、P5-14／21／25／28）

真实工具自动完整留证；保方法与适用性、完整命题、正反证、区分性检验及条件行动AND。研究登记可选不强制；无v1前序不能验证v2失效，不为删业务账本误删假设必要ID。

#### 7.2.10 业务账本退出与有效历史（P1-01—06／10、P3-03、P4-11—15）

删除规范化业务目标／义务／覆盖与摘要重复结算，保原问和修订原文、源／结果／卡／运行身份。历史无字面重叠仍可目录定位；M03所有claimed历史票据进入合法导航，不新增语义预选器。

#### 7.2.11 外围完整退出与共享职责（P5-01—10／12—28）

保此前批准范围：待办、MCP、动态Skills、知识／规则与索引、自动记忆、通用写／编辑、工作台、会话／单答文档导出退休。真实证据、静态方法、模型设置、图／数据下载及原子存储核心先迁。已退模块不重新安排代码删除。

#### 7.2.12 全方法、显示与原独有见证（P2-01—13、P3-08、P4-03／10／14、P5-14—28）

原方法／模式／数值不重写，分类编码数学用途不冒业务身份，真正单位／参数边界保。C01只四类显示，必要回退及独立文件说明、chart_text／scatter_mode已有入口不重加；读回和PNG／HTML实际消费均核。

#### 7.2.13 同一边界校验与必要事务（P1-11—13、P2-09、P4-08／14）

复用同次不可变原件证明，去只读快照触发全量保存与重复前像；不缓存活权限。分支退出业务语义回滚，但数据加载失败恢复、真实操作及提交并发／幂等事务不删；不将CAS全面替换列前置。

#### 7.2.14 读取原结果退出重算（P2-01—13、P3-08、P4-11、P5-14／16／20）

算法在原生产者一次执行；facts／native封闭适配、旧答／摘要／审核／冷读只读真实回执。六种有限派生唯一属主，旧已算派生读取不重算。独立算法oracle是测试，不作为生产第二计算。

#### 7.2.15 共享正文、方法绑定与界面（P3-08、P4-01／06／10／11、P5-24／25／28）

修M05组表所有作用成员的方法路径，保一份body和紧凑trace；证据UI不每成员复显整段。候选add_remaining与正式inline去重目前解释1002→659，统一待审／正式组成关系，不能把全部差异先定错误删除。

#### 7.2.16 分页和历史导航成本（P1-06、P4-11—13、P5-20／24／28）

保精确目录／分页／ID和明确省略；一次读取内复用原AA解码与视图，不每页重建全量内容。去测试SDK中的重复发布／授权编排，既有公开入口和唯一存储真实使用。

#### 7.2.17 逐文件验证迁移与独有断言（P5-14—28）

附录A保原函数记录；附录B新增本轮按实际职责核清的执行辅助、持久读写、观察器、五处整链包装、固定作者／SDK、历史源码比较、runner和HTTP／浏览器／配置／旧答配套迁移。附录B不是另加任务或阶段，全部回填原P1／P4／P5。详细原因与成本见[测试系统补充审查](../../audit/2026-11-28-test-system-and-prd-classification-review.md)。

逐文件处置见本计划附录A，改前原134行表及全部原函数文字保归档。原C14／数字证明／备用作者等结构断言按批准退出，算法、身份、版本、条件行动、实际UI及失败可检出性有具名新落点后才删重复体；本轮不改测试代码。

#### 7.2.18 最终失败的首偏离与内容反例（P3-08、P4-06、P5-13／24／28）

保原20问、补跑、混杂与未到达。M05常量列无据业务升级、M06确认与数据分开、非法审核根字段、缺对象不能由准入拒绝证明，均入独立判据；不能用原标准passed排除这些真实问题。

#### 7.2.19 可比成本、提示与最小原件（P1-06／16、P5-11／28）

_get_system_prompt已有基础_prompt_cache，但每次仍拼执行／目录／publication动态材料，_begin_turn_input置dirty；不能称“完全无缓存”，本地字符串缓存也不等于Provider前缀命中。按N17将稳定指令与同状态下稳定schema放前缀，原问／实时目录／结果／控制放后部的正确宿主上下文；同配置／schema／无状态变化的前缀字节稳定。动态读权／卡／源变化须真实更新，不能为命中缓存锁旧状态或隐藏工具。沿现有SDK原件记前缀摘要／长度、工具集合和可得cached_tokens，未提供不补0；不新建缓存服务或承诺命中率。

四时刻分记：Provider首推理分片（可得）、首正文分片、首草稿SSE事件、同会话浏览器首正文绘制；再记提交起点／首次有用结果／正式保存及可见。只需推理分片时间，不要求展示私有推理；缺数据不从token或平均速率反推。定义只归操作规程§12，不加产品硬SLO或档位对照。

计首次草稿／首次有用结果／正式保存及完整性，Provider／HTTP／浏览器时刻分开；评估行0耗时不计客户端完成。N17组件预算和缓存按实际材料，不静默删证据；C04只核推理强度配置，不扩对照实验。

#### 7.2.20 完整受影响与全库离线（P5-13—28、全96）

静态和独立正反先使所选完整路径可达，再更早授权七轮协议检验；最终仍需完整受影响／相关／full-offline及原模式。失败／跳过／阻断／未执行分列，不拼历史局部批，测试收集不是运行通过。

#### 7.2.21 真实HTTP、浏览器与保留文件（P4-03／08—15、P5-17／24／25／28）

同一会话实际操作验证草稿／正式、确认、刷新、证据和图／数据下载；先有真实产物才验打开文件，不造替代图。reply_artifacts仅图表不能代全部产品，浏览器摘录不冒完整DOM或全方法通过。

#### 7.2.22 退休结算与死接线（P1、P2-15、P3-08、P5-13／19／26）

清仍可对新请求裁决的旧授权、任务结算、业务覆盖、数字证明、B／repair恢复接线；已无定义的_close_ledger等不恢复。历史原件保数据性质，不保兼容执行、重定向壳或测试专用旧实现。

### 7.3 当前下一出口

首包（§5.1第1步）尚未闭合。**逐项任务、缺口与批次出口见 §7.9**（96 项＝A3／B9／C22／D6／E56，按“要做什么、怎么算做完”组织）；本节的“下一出口”是范围判断，不是工作清单。

**已落地：** P4-01子步骤1—3与入口切换（普通Markdown即终稿；typed通道、finalization／wrap-up、`submit_answer`提示均已退出，提交`584e87e2`、`b18cb36a`、`6ebf7aa0`、`e7fcecfe`），改写身份改由旧答产品绑定承担；P4-04数量硬门退出（入口、组成、默认文字三处拒绝，审核接受否决与缺口说明检查，目的标签豁免；未绑定数字以`unbound_quantities`交给一次审核）。**未开始或未闭合：** P1-01／P4-02义务账本与必要范围退出；P4-07块级替换与`repair_of`的审核侧消费；P4-11旧答产品／标量载体（导航态旧答当前无可绑定引用，CONS-04、重述与`test_n2_consultation_review_boundary`的长答复写共3节点具名xfail／失败）；多候选改写卡已按裁决2退出；§7.4所列验证消费者残留。下一出口＝上述生产退出落地并贯通“真实工具→一次审核→可靠保存”的正常、失败、恢复、持久读取、SDK／CLI／Web链，同包迁完其全部消费者。在此之前不出具局部通过以外的声明，也不启动七轮真实协议检验。逐项状态以§7.5为准，§3表“分类与当前状态”列保留批准时的原分类，不改写。

### 7.4 本轮实施实际状态（2026-11-28实施起）

用户已下实施指令。**已完成的是首包第1切片的一部分，不是首包，更不是P1—P5。**

**已落地（生产，均已编译并通过所在定向族）：**

- 独立执行授权退出（P1-09／10）：`execution_authorization.py`（1,601行）与`authorization_contracts.py`（338行）两个生产模块共1,939行删除，另删测试辅助`tests/support/execution_authorization.py`（190行）；源码中`submit_authorization`／`request_execution_authorization`／`authorize_once`／`execution_authorization`／`parameter_limits`／`output_limits`／`execution_boundary`均0命中。
- 宿主同会话直授（P1-07／08）：`AgentLoop._grant_session_sources()`以会话数据身份＋本请求票据＋本次写入目标绑定执行范围；`session_upload_tickets()`列举本会话全部票据（含未加载）；字面文件名历史回补（N15）退出。
- A05披露证明退出（P3-06）：`presentation_scope.py` 1,067→428行，`disclosure_exclusions`／`current_disclosure`／`file_delivery_*`及其读者删除。
- 改写身份改由当前root＋style承载（`answer_source.current_rewrite_selection`），确认记录只服务多候选卡窗口。
- Registry承接`tool_contract_fingerprints`与`canonical_action_arguments`。
- **2026-11-28审计补回的三项真实边界**（删C14时未迁、本次核对才发现）：
  1. `read_file`原始读取：位置不再授读取权。`file_ops.require_readable_source`只认本会话已认领票据（字节须与票据一致）、本会话回执记录的工具原件、`list_skills`回执点名的方法材料；其余（含工作区内未直授文件、他会话产物）`file_not_granted`，`fault_scope=call`、零回执。单一入口在`_read_file_page`，正常派发在准入捕获处即拒，直接调用同边界。
  2. 文件型SQLite：数据库路径交给`load_data`同一属主`_resolve_source`（他会话产物、系统路径拒；内存库放行）；路径不存在时拒，不再因连接新建空库。
  3. `admit_native_call`逐次核读入数据集的来源版本与本帧起始一致（装载类工具及本帧自写来源除外）。
  4. 同一请求只绑定一个历史业务，改选须经确认卡（整库实测暴露的第三处漏迁）：属主为请求root的`business_requirement_id`（`analysis_flow._business_owner`），显式选择须落在本次候选内，唯一候选只在无选择时作默认；见证`tests/test_request_business_binding.py`2/2。

**已核证据（本地离线，`run_regression`＋`.venv`）：**

- 直授族`tests/test_host_source_grant.py` **10/10**（`tmp/r/impl-grant-20`）：首轮零授权调用、后续轮加载历史票据、模型别名、按可用性给工具面、跨会话票据拒、坏字节拒、仅变化时重绑、票据原文可读、未直授文件拒读、他会话／缺失数据库拒读。
- 文件边界补回**之前**：`test_publication_runtime_statistics`76/76、`test_scripted_current_review`42/42、`test_publication_runtime_modes`＋scripted 8F均为基线既有；statistics＋confirmation＋trusted语义合计38F/323P对基线72F（`tmp/r/impl-core-09`，0新增失败、修复34）；业务边界10/10、指纹3/3、套件卫生7/7；整库经harness收集9,602节点0错误。
- 文件边界补回**之后**（`tmp/r/impl-core-10`，9文件480节点）：46F／434P对基线87F，**0新增失败、修复41**——`test_publication_runtime_statistics`76/76、`test_scripted_current_review`42/42、业务边界／指纹／套件卫生全过、trusted语义36F（基线37）、modes 8F与confirmation 2F均为基线既有。直授族10/10（`tmp/r/impl-grant-22`，含票据字节被改时报`upload_object_ticket`）。
- **“0新增失败”只对上一条所列族成立。** 另测涉及`read_file`的23文件（`tmp/r/impl-readfile-01`，1,602节点）：379F对基线112F，**新增308、修复41**。新增中34个来自新文件边界（全部在`test_publication_runtime_files.py`：11个期待旧`execution_not_authorized`、约14个用“仅凭位置可读”的`read.txt`夹具）；其余是首包第1切片后尚未迁移的测试消费者，按文件：`test_publication_runtime_files`120、`test_request_business_owner`45、`test_n2_multiturn_context`30、`test_native_business_contracts`19、`test_publication_runtime_evidence_records`18、`test_answer_source_handoff`18、`test_publication_runtime_extensions`15、`test_native_publication_transforms`13、`test_publication_runtime_session_evidence_budget`11、`test_artifact_publication_contracts`6、`test_native_source_catalog`3、`test_n2_current_evidence`3、`test_n2_request_delivery`2、`test_web_overhaul`2、`test_completed_business_continuation`／`test_global_capabilities`／`test_s5_native_entry`各1。**整库实测**（`tmp/r/impl-full-01`，提交`866e5a34`，1小时57分）：9,604节点，2,074F／7,501P／25S／4E；对基线（9,915节点，1,681F／8,111P／119S／4E）**新增失败864个、分布在74个文件**（基线通过→现在失败），另有11个节点基线因副本缺真实数据而跳过、在主树本来就失败（6文件，如`test_phase_comprehensive`的并行读取与六文件解释），不计为新增；修复475，退役节点324，新增节点13。按根因的近似分布（依junit归类，总数略有出入）：C14残留约344（`scope()`253、`authorize_existing_request`52、其他未定义名称39）；A05残留约178（`disclosure_exclusions`导入140、披露期望34、其他4）；期待旧`execution_not_authorized`拒绝码36；**本切片的迁移缺陷**（`require_session_scope`替换后未导入41、构造参数错位12、解包错误10、`permission_identity`6、残留变量与`PermissionClient`各4）；新文件边界34；多候选业务续问卡行为变化约35（27处弹卡、8处未弹）；私有操作数不再由宿主隐藏（待P4-01作者入口，见下）；finalization专用工具面8（随§7.2.2退出）；义务账本期望约20；“原请求：未完成”11尚未逐个定性；`AnalysisStateRestoreError`2与CLI“未弹确认卡”8经复跑确认均为基线既有失败。拆分清单：`tmp/impl-20261128-baseline/full-01-new-split.json`。
- **测量后的处理（均已提交）：** 第三处漏迁（同一请求只绑定一个历史业务）已补回并有见证；行尾损伤已恢复；`test_coded_mathematical_dimension_proof`与`test_fixed_binary_dimension_proof`里被插进docstring的导入已移出（41个新增失败→0，其余66节点通过）。`interpret_original_frames`夹具曾试改为“移除未提供数据集”，因使持久化命名空间元数据不一致而撤回，相关4个节点待按“宿主直授整个会话、同伴即会话其他数据集”重定期望。
- 尚未复跑：`test_native_publication_transforms.py`（本轮多处迁移后）。
- **2026-11-29入口切换后：** statistics族由48F（固定模型仍发已不提供的`submit_answer`而逐轮悬挂）经`584e87e2`、`b18cb36a`、`6ebf7aa0`降到4F；本轮改写身份与提示迁移后**74P／2xf**（`tmp/r/impl-sw-21`、`-24`、`-25`）。同组scripted 42/42、analysis_entry 3/3、prompt_system全过、markdown_author 24、markdown_emitter 8、rewrite_identity 6，合计**174P／2xf**（`tmp/r/impl-sw-25`，7文件）。HEAD`6ebf7aa0`工作树（`.worktrees/impl-head-20261129`，`tmp/r/head-20261129-a`）同组3F，均为切换遗留并已迁移：scripted下载场景（固定作者的产品选择器挂在已删的`submit_answer`调用上，终稿为空致审核unavailable）、analysis_entry的typed改写调用断言、C14退役后遗留的`with pytest.raises(AssertionError): pass`。**两处xfail为导航态旧答改写**（见§7.6未闭合a），不计通过。
- 行尾复核：`eol_audit2.py 2a9b2bb9`对279个变更文件报3项，逐项核为误报——两项是文件末尾空元素与基线内部空行的对齐歧义，一项是混合行尾文件因删除行而主导行尾改变（逐行行尾未变）。
- **18个改写与续问消费族的前后对比（`e7fcecfe`对`6ebf7aa0`）：** 主树`tmp/r/impl-sw-26-after`357F／513P，HEAD工作树`impl-sw-26-before`385F／485P，可比870节点：**新增失败0、修复28**（`tmp/impl-20261128-baseline/delta.py`，只比两边都收集到的节点）。
- **P4-04数量硬门退出（2026-11-29）：** 按冻结稿“数量硬门的完整退出”实施——删`turns._prepare_terminal_draft`正文数量拒绝与死typed presentation块（含其数量检查）、`service._compose`正文拒绝与默认文字拒绝、`audit._admit_segment`对审核接受的否决（`audit_numeric_coverage`）、`live_review.prepare_decision`对缺口说明的检查、目的标签豁免`unmeasured_knowledge_candidate`；审核纠偏改为与目的无关的“不得新增既未绑定又不在原块的数字”（`audit_correction_quantity`保留）。替代职责：审核请求的文本行带`unbound_quantities`（宿主未绑定的数字，剔除`D7`、`M03-source-1`一类名称片段），审核提示要求对照事实核对。保留：`analyze_literals`证据与trace（`professional_status`区分`bound_checks`／`semantic_only`）、宿主渲染真值、可选标量、六种派生、纠偏不得增删产品。
- **P4-04证据：** 核心9文件**187P／2xf**（`tmp/r/impl-p404-09`）；18个数量门消费文件对`e7fcecfe`工作树（`impl-head-e7fcecfe`，`tmp/r/p404-tail-before`164F／324P）：现125F／363P，可比472节点**新增失败0、修复37**（`tmp/r/impl-p404-08`）。改写的见证：statistics B02与scripted程序输出负控制（宿主列出未绑定数字、审核拒绝错误天数、程序输出仍不成业务结果）、`test_inline_reference_review`6、`test_single_review_v8`5、`test_n2_review_authors`、`test_n2_failure_diagnostics`、`test_review_source_ownership`、`test_review_v11_boundaries`、`test_trusted_publication_pipeline`、`test_publication_synthesis_*`（`_open_answer`的`expect_error='unbound_text_quantity'`改为`unbound=True`：文字进入审核、数字被点名、审核裁决决定是否发布）、`test_n2_consultation_review_boundary`（固定作者改产出Markdown：1P／30F→29P／2F）。**接受的代价（不计通过）：** 接受一切的审核会把手写错数发布出去，答案trace只标`semantic_only`／无`host_bound`证明；缺口说明保留原文字时同样不再被宿主拒绝。
- **P4-04尚未处理：** `test_n2_audit_purpose_budget`／`test_n2_responsibility_repair`的B修复轮见证（`RepairMain`依赖`repair_of`工具，属P4-07消费尾部）；上述18文件中剩余125F为C14／A05／typed发射器残留。
- **对比方法更正（2026-11-29）：** 前两条的“修复37”“修复28”与卡退出初测的“修复13／17”是对**缺少未入库输入**的对照工作树算出的：基线一侧因缺`artifacts/`（31项）、`tmp/`（约780项）输入与工作树路径过长而失败，这些不是修复；更严重的是同一节点两侧都失败会**掩盖**真实的 behaviour 变化（`test_n2_source_user_replay.py`5个数量门见证即被这样掩盖，已迁，10/10）。之后改用短路径工作树`D:/Project/Daily/wta`加目录联接补齐输入（`tmp/impl-20261128-baseline/fair_worktree.py`），以`delta.py`（只比两边都收集的节点）加`masked.py`（只在改后出现的错误签名）复核。**公平基线结果：** 卡退出12族可比416节点，新增失败0；数量门18文件可比468节点，新增失败0；P4-07见证退出2文件新增失败0（`D:/Project/Daily/wta/tmp/r/*-before-fair`对主树`tmp/r/impl-*`）。
- **具名退出（P4-07／§7.2.2，2026-11-29，不记通过）：** `test_n2_responsibility_repair.py`的`test_local_parts_share_one_feedback_and_preserve_good_content`（3）、`test_consumed_recovery_survives_cold_tracking_reset_without_new_allowance`、`test_feedback_capacity_retains_facts_only_when_pre_dispatch_and_current`（3）、`test_feedback_aggregates_all_parts_and_never_refreshes_allowance_or_fences`（4）及`RepairMain`夹具，`test_n2_audit_purpose_budget.py::test_host_numeric_issue_uses_original_B_before_narrow_actual_audit`——均为B修复轮、finalization恢复、修复请求容量拒绝的见证，机制已随§7.2.2与P4-07删除（冻结稿：取消专用B、数字repair与容量作者模式）。**保留保证的在位见证：** 局部无效块被扣留、其余内容经一次审核发布且无作者修复轮（`test_publication_runtime_statistics.py::test_existing_rehearsal_emits_only_current_draft_and_bounded_audit[B01-ACTION-MULTI-NEG…]`）；审核不可用或容量不足时保已核事实而不完成原问（`test_n2_responsibility_repair.py::test_unavailable_review_keeps_verified_facts_but_never_completes_natural_original`——**2026-11-30核实现为失败，见§7.7②**——与同文件`test_capacity_fallback_keeps_actual_effect_values_when_claim_sharing_is_unavailable`）；审核请求预算（`test_n2_audit_purpose_budget.py::test_long_legal_return_capacity_is_reserved_before_dispatch_without_raising_original_cap`）。
- **对照工作树：** `.worktrees/impl-head-20261129`、`.worktrees/impl-head-e7fcecfe`已回收（用户裁决3授权；回收前先解除全部目录联接）；`D:/Project/Daily/wta`为当前对照工作树，用完后以`fair_worktree.py unlink`解除联接再`git worktree remove`。
- 尚未复跑：整库比对；`test_native_publication_transforms.py`。

**具名退出（不记通过）：** C14派发门及窄权限参数（A01，含`wrong_permission`／`tampered_requirement`模式）；纯咨询“宿主拒绝未请求执行”4节点退为一次审核语义（P1-05）；`test_wrong_m05_original_cannot_authorize_a_second_answer`2节点（纯改写无独立许可，正向见证为`test_selected_python_field_rewording_retains_exact_original_receipt`）。

**对上一轮记录的更正：**

- 上轮把测试残留记为“14文件`FixedAuthorizationClient`”，漏记了A05退出造成的披露类残留。实测残留见下表。
- 上轮未发现`read_file`与SQLite两项边界缺口，已在本次补回。
- 原17项WIP：`test_confirmation_runtime.py`的5行新增中，`assert author.requests[0]['current_request']['text']==content`所观察的C14请求已不存在，迁为`current['original_text']==content`（同一保证：本次出现的新请求原文即content）；其余4行在位。
- 行尾：首包批量迁移脚本把95个文件的行尾整体改写（多为LF→CRLF）并在5个源码文件末尾留下孤立`\r`，此前的两次检查都没发现。已按改前提交`2a9b2bb9`逐行恢复（提交`5f6da1ad`，去行尾内容逐字节一致，审计脚本`eol_audit2.py`归零）。`da293c28`／`6fde0cd6`／`76019357`中这些文件因此显示为整文件改写，阅读时用`--ignore-cr-at-eol`。

**验证消费者残留（静态扫描`tests/`与`scripts/`：使用了已退名称且模块内无定义，或导入的名称在源码中已不存在；共33文件，91处未定义使用、26处已失导入）：**

| 类别 | 文件 | 处置归属 |
| --- | --- | --- |
| C14辅助未定义使用（运行即`NameError`，18文件） | `test_publication_runtime_files`、`test_upload_object_binding`（`authorize_existing_request`9）、`test_n2_multiturn_context`（`c14`4、`FixedAuthorizationClient`、`authorize_proposed_actions`）、`test_review_source_ownership`、`test_native_publication_time_series`（`scope`8）、`test_publication_runtime_tabular_exports`（`scope`4）、`test_publication_runtime_chart_source`（`scope`3）、`test_publication_synthesis_curves`（`scope`3）、`test_answer_source_handoff`、`test_artifact_publication_contracts`、`test_atomic_receipt_replacement`、`test_necessary_scope_amendment`、`test_n2c_local_input_handoff`、`test_n2_responsibility_repair`、`test_publication_runtime_evidence_records`、`test_publication_synthesis_observation_bounds`、`test_web_overhaul`（`business_scope`）、`tests/support/native_publication_cases.py`（`scope`3） | 删C14作者块与`scope()`政策对象；访问事实改用直授、`scope_probe.require_session_scope`、真实回执与请求root |
| A05披露符号（未定义或导入已失，12文件，与上行重叠5文件） | `test_publication_synthesis_curves`（`receipt_output_scope`9）、`test_native_publication_grouped_analysis`（`publication_output_scope`5）、`test_review_source_ownership`、`test_native_publication_time_series`、`test_publication_runtime_chart_source`、`test_publication_runtime_files`、`test_publication_runtime_tabular_exports`、`test_publication_synthesis_provenance`、`test_native_publication_products`、`test_native_publication_statistics`、`test_artifact_publication_contracts`、`test_publication_synthesis_observation_bounds` | A05已退；宿主“已提供”路径改无条件，已发表期望仍由脚本审核决定 |
| 非C14／A05的已失导入（需逐个判定是基线既有还是迁移所致，12文件） | `_upload`：`test_m02_bounded_semantics`、`test_r4_contract_handoffs`、`test_r4_professional_checks`、`test_r4_ratio_selection`、`test_review_return_contract`（另`M05_PROMPT`）；`isolated_storage`：`test_bounded_delivery_admission`、`test_n2c_m04_split_admission`（另`M04_PROMPT`）、`test_unified_source_admission`；`BudgetAuthor`：`test_rootless_confirmation_budget_compatibility`；`_S3_WRITE_PNG`：`test_artifact_publication_contracts`；`scenario_ledger`：`scripts/testing/p08_scenario_audit.py`、`scripts/testing/run_p08_http_matrix.py` | 先对照基线运行结果：基线已失败者记为既有，基线通过者属本切片须迁 |
| 本切片造成的迁移缺陷 | 已处理66个（提交`61d7d988`、`1c98ca45`、`30677bf1`）：修复45（docstring内导入37、`permission_identity`6、`PermissionClient`与已删测试模块里的`install`／`accepted`2）；具名退出15（已撤许可不得复用证明4、自然语言来源否决10、冗余用途参数1）；改写后因该文件基线即不可运行而未验4（`proposal`改读真实回执）。仍在：`test_upload_object_binding`6与`test_n2_multiturn_context`4的解包错误（位于整片残留文件内，随残留迁）；`interpret`期望4（`test_phase4`的`dataset_reads`按“同伴即会话其他数据集”重定期望待做） | 已闭合大部分，余项具名 |
| 结构化作者`purpose`／`runs` | 166文件／74文件 | 不在本切片处理，随P4-01 Markdown入口整体迁移 |

### 7.5 P1—P5逐项实施台账（2026-11-28实施起，只记实测）

**本表只记实测状态，不记任务安排；要做什么见 §7.9。** 表内 74/96 行没有可执行内容（43 行只有“—”或“未做”，31 行只有短标记），2026-12-01 起不再把本表当工作清单使用。

状态含义：**已实施**＝本轮落地并在所列范围本地核验；**部分**＝该职责只完成具名的一部分；**未开始**＝计划内退出或实现尚未动；**存量·未动**＝改前已有实现，本轮未触碰，仍待按计划核验；**存量已退·待核**＝定义在源码中已0命中，接线与行为未验。“已实施”均指局部范围，不构成整项通过。

| ID | 状态 | 已核证据／缺口 |
| --- | --- | --- |
| P1-01 | 部分（生产退出已落地，测试尾部未闭合） | **结算侧义务账本已随P4-02退出；必要范围与typed义务账本的生产与消费已按§7.7 R1—R9退出（生产`b443f496`；测试系统与一处提交期调用修正`87dd8eed`、`5722af1b`、`0ca59fdd`）。** 已删：`host_necessary_scope.v1`卡及其登记、具名变更、`confirmed_necessary_scope`→`necessary_deliveries`／`required_delivery_contracts`、`start_analysis`／`continue_analysis`的`obligations`与`request_obligations`、`mechanical_settlements`、`carried_checks`、`require_obligation_checks`、必要用途视图写入、`pending_deliveries`、按确认范围限定的缺口与主体视图；26个源码文件净减约2,690行。保留：通用卡、口径卡、业务选择卡、附件对象卡及其绑定失效／恢复一次／skip不授权；`require_business_effects`；只读回的"default"角色；`verified_limits`经`gap.requirement_ids`发布；源单位经原生`execution_deliveries`核定。**证据边界：** 整库收集9,491节点0错误；`test_host_source_grant`10/10；核心族statistics 63P／11F／2xf、scripted 30P／12F、confirmation_runtime 193P／4F、trusted_runtime 34P／9F、trusted_semantics 32P／34F（`tmp/r/impl-p101-13`），其中新增失败尚未对公平基线分类。**具名退出（不记通过）：** 三个必要范围专属文件（40个测试）及27个只观察账本的测试，清单在`tmp/impl-20261128-baseline/p101-retired-tests.json`；其中6个（`test_confirmation_session_api`2、`test_request_business_owner`2、`test_session_restore_boundaries`2）只是以范围卡为载体见证会话倒回／撤销／冷恢复，须改经通用卡重表。**未做：** 约100个测试文件的尾部分类与迁移（`obligations`／`necessary_scope`夹具残留、账本断言）；整库前后对比（基线`D:/Project/Daily/wta`＠`6ffa20f3`、after-0＠`5722af1b`在`D:/Project/Daily/wtb`，两份整库运行在2026-11-30仍在进行；完成须再在最终提交上跑一次after）；持久状态中`request_obligations`等惰性字段的读取核验；BusinessSpec子范围撤回恒拒的见证；独立续用不再要求义务提议的见证 |
| P1-02 | 部分 | `admit_native_call`已不要求start／plan；多候选业务导航“未经确认卡不得改绑”规则已迁到请求root（见证2/2）；脚本作者未传`task_id`导致的约35个弹卡／未弹差异待迁；完整正常链待验 |
| P1-03 | 未开始 | `branch_session`存在；`REQUEST_REWIND_FIELDS`等请求倒回仍在；A→继续→分支→B正链未做 |
| P1-04 | 存量·未动 | 原话／角色／来源身份与连续原文不误拒待消费者核验 |
| P1-05 | 存量·未动 | 主循环无意图路由；无文件咨询2节点由基线失败转通过；混合／换题返回完整链未验 |
| P1-06 | 部分 | C14提示／回显副本随模块删除；稳定前缀、组件用量记录、缓存（N17）未做 |
| P1-07 | 已实施 | 直授10/10；“上传后无隐式计算”仅静态核（`session/uploads`无解析调用），HTTP上传路由未逐行核 |
| P1-08 | 部分 | 全票据目录、后续轮可见可加载、跨会话／坏字节拒已证；同名错版不替换、冷恢复后目录、派生稳定目录未验 |
| P1-09 | 部分 | 两模块及策略形状已退（源码0命中）；§7.2.2所列wrap-up／finalization退出未做；测试残留见§7.4 |
| P1-10 | 部分 | 改写选择迁root＋style；预算承载（Budget／RunStates）与卡未因删授权丢失待核 |
| P1-11 | 部分 | 本轮补回read_file、SQLite路径、逐次来源版本三项；错版／非法参数／方法前提／资源既有守卫未逐项复核 |
| P1-12 | 部分 | `local_analysis_permission`367→130行保单位／来源／公式检查；Workspace／Python边界存量待核 |
| P1-13 | 存量·未动 | 无当前调用属主即拒已见证；冷恢复不自动执行旧动作未核 |
| P1-14 | 存量·未动 | — |
| P1-15 | 存量·未动 | 确认族195P／2F（均基线既有）；M06三卡正链未验 |
| P1-16 | 存量·未动 | — |
| P2-01 | 存量·未动 | — |
| P2-02 | 存量·未动 | — |
| P2-03 | 部分 | C14业务范围策略形状源码0命中；结果字段／单位／来源存量 |
| P2-04 | 存量已退·待核 | `formal_plan_required`0命中 |
| P2-05 | 存量已退·待核 | `workflow_projection`／`commit_plan`／`load_execution_plan`0命中 |
| P2-06 | 存量·未动 | — |
| P2-07 | 存量·未动 | — |
| P2-08 | 存量已退·待核 | `task_complete`／`reconcile`／`_close_ledger`0命中 |
| P2-09 | 部分 | 跨会话／越界读拒已证（直授族）；读取快照不触发全量保存待核 |
| P2-10 | 存量·未动 | — |
| P2-11 | 部分 | 只读与后端保护在工具内；本轮补回数据库路径边界；“无当前上传可发现合法SQL”供料未迁 |
| P2-12 | 未开始 | 六来源正链未到达 |
| P2-13 | 存量·迁移中 | 算法不改；`test_native_publication_transforms`迁移后待整文件复跑，3项私有方法字段不发布属P4-01 |
| P2-14 | 存量·未动 | — |
| P2-15 | 存量已退·待核 | 旧计划schema／序列化定义0命中；持久读者未核 |
| P3-01 | 存量·未动 | — |
| P3-02 | 存量·未动 | — |
| P3-03 | 存量·未动 | — |
| P3-04 | 存量·未动 | — |
| P3-05 | 存量·未动 | — |
| P3-06 | 已实施 | A05逐成员披露证明退出（生产）；测试残留约25文件见§7.4 |
| P3-07 | 存量·未动 | — |
| P3-08 | 存量·未动 | — |
| P3-09 | 存量·未动 | — |
| P3-10 | 存量·未动 | — |
| P3-11 | 存量·未动 | — |
| P3-12 | 存量·未动 | — |
| P3-13 | 存量·未动 | — |
| P3-14 | 存量·未动 | — |
| P3-15 | 存量·未动 | — |
| P3-16 | 存量·未动 | — |
| P3-17 | 未开始 | 假设旧计划／brief／测试权威未清 |
| P3-18 | 存量·未动 | 无文件咨询局部正证 |
| P3-19 | 存量·未动 | — |
| P3-20 | 存量·未动 | — |
| P3-21 | 存量·未动 | — |
| P3-22 | 存量·未动 | — |
| P4-01 | 部分（入口已切换） | 解析器与绑定单测24/24（`68278f63`、`7968f0b0`）、测试发射器（`8bd0a74d`）；**入口切换已提交**：`turns.is_terminal_response`把无工具调用的响应当作终稿，`_prepare_terminal_draft`以解析器输出建稿（`584e87e2`），typed通道、finalization／wrap-up、`wrap_up_round`删除，`submit_answer`提示全部迁为Markdown合同；空草稿发布未完成答并选默认产品（`b18cb36a`，默认产品账本随P4-02退出）；purpose在service侧改为可选（`6ebf7aa0`）；改写身份按旧答产品绑定判定（见§7.6）。statistics 74P／2xf、scripted 42/42、analysis_entry 3/3（`tmp/r/impl-sw-25`）。**未做：** service目的账本退出（P4-02）、块级替换与`repair_of`（P4-07）、测试尾部（`purpose`约166文件／`runs`约74文件）、导航态旧答改写载体（P4-11）、草稿流式（N14） |
| P4-02 | 部分（结算已翻转） | **目的准入已退出（`965e501f`）**：`supported_open_goals`删除、`unrequested_purpose`拒绝与conditional_action缺口特判删除；入口空稿默认产品选择删除。**结算翻转已落地（本轮提交）**：`business_obligation`提案槽、`bound_obligations`输入、gap投影中的义务咨询、宿主产品展示核对、purpose记账（`delivered_purposes`／`gap_guidance`／`open_reasons`／`unreviewed_purposes`／`missing_purposes`）与`missing_claims`等结算项全部删除；`complete = 审核接受覆盖段 ∧ 无宿主缺口`；**纯产品交付**（无开放文字、不进审核）由宿主机械事实结算：原问声明的全部产品均已交付且无缺口；`_obligations`回退为空（仅已确认`necessary_scope`的`unsettled_ranges`保留逐项duty），`settle_reviewed_duties`仅在duties存在时做义务核对。**新增一条机械一致性规则**（非账本）：同一份审核接受了原问覆盖、却拒绝了该覆盖的全部成员且无任何保留支撑 ⇒ `audit_unit_composition`——这是宿主固定组成（`_request_units`）内的自相矛盾，与冻结稿N05“审核须判断保留组合成立”一致；审核者保留部分成员或只排除可选段时仍由其自行裁决。**接受的变化（不计通过）**：审核者接受覆盖并把一段文字留作缺口说明（gap+fixed_text）时，原问现在可为answered——旧账本靠purpose记账否决，该否决已退出；程序输出是否支撑覆盖改由审核判断，宿主只保`completion_gap=evidence_insufficient`。证据：16族对`0c4171d7`公平基线537可比节点**新增失败0**（`tmp/r/impl-p101-06`对`p101-before-fair`，`masked.py`仅余id变体签名）；见证迁移：程序输出负控制20例（审核者按用例期望表自行投gap）、`test_descriptive_total[None]`（组件流注入gap审核者，期望failed＋理由）、B05两例（`obligation_checks`读取改为核覆盖裁决）、M02拒绝见证（code改`audit_unit_composition`）。**未做：** `necessary_scope`机器与`"default"`交付角色（已确认必要范围的交付，随P1-01退出）；`require_obligation_checks`在confirmed-scope路径仍在；约166文件purpose测试尾部 |
| P4-03 | 存量·未动 | C01四类显示承载待落实 |
| P4-04 | 已实施（局部） | `sum`／`product`已在唯一算术属主（`7e438b70`）；**数量硬门已退出**：入口／组成／默认文字三处拒绝、审核接受否决、缺口说明检查、目的标签豁免均删，未绑定数字以`unbound_quantities`交一次审核，审核纠偏不得新增未绑定数字。核心187P／2xf；18个消费文件对`e7fcecfe`新增失败0、修复37（§7.4）。**未做：** B修复轮见证随P4-07；整库比对；真实模型下“报告正文误接受” |
| P4-05 | 存量·未动 | — |
| P4-06 | 存量·未动 | 一次审核保留；数字／方法／完整性／披露迁核未做 |
| P4-07 | 部分 | `_request_part_repair`／`_assemble_part_repair`／`terminal_recovery_checkpoint`及修复额度已随入口切换删除；数量门及其修复轮随P4-04退出；修复轮在运行时的残留（无调用方的`_commit_retained_repair`、`_publish_fallback`的容量拒绝钩子、`loop.py`／`compact.py`里已无生产者的`terminal_feedback`过滤）已删，源码`repair_of`0命中；压缩相关5族89节点前后无变化（`tmp/r/impl-p407-02`对工作树`p407-before`）；审核不可用时保留草稿与计算原件未核；`RepairMain`类B修复轮见证11节点已具名退出（§7.4），其保留保证另有在位见证 |
| P4-08 | 存量·未动 | — |
| P4-09 | 存量·未动 | 草稿可见与执行中输入接线待核 |
| P4-10 | 存量·未动 | — |
| P4-11 | 部分 | 改写读取原答材料随`current_rewrite_selection`恢复；改写身份由宿主按“本轮无证据工具成功＋绑定仅经已读旧答可达的产品”判定（`turns._bound_rewrite`，`tests/test_rewrite_identity.py`6/6），改写只重发作者标记的旧产品。**已落地（2026-11-30，读取触发载体；`2c8a9448`／`2b2ee10f`／`a2d6eb5e`）：** 作者经`read_file view=accepted_answer`完整读取旧答后，快照用既有`qualify`重核其已发布产品（`_PublicationRead.read_products`），视图列为带`accepted_answer_ids`与`read_source`的产品槽；`_bound_rewrite`改以`read_source`判定身份；本轮另有新证据时绑定的读取载体产品按块扣留并带诊断，不整稿拒绝。CONS-04与重述两节点解除xfail并通过，`tests/test_rewrite_carrier.py`三个见证通过（导航态旧答改写、读后纯文字终稿、混合轮扣留）。**具名未做：** 无产品的旧答无法识别为改写（裁决1，s5 skip保留）；多候选经通用卡确认的替代见证待建；`test_answer_source_handoff.py`的23个已登记改写见证在基线、after-1与现候选失败集一致（另有原因，归测试尾部）；多候选改写卡已退出（2026-11-29裁决2） |
| P4-12 | 部分 | 字面文件名预选已退；历史目录／分页／准确ID存量待核 |
| P4-13 | 存量·未动 | — |
| P4-14 | 未开始 | 分支／冷恢复按当前真实身份（与P1-03同包） |
| P4-15 | 存量·未动 | 浏览器作者三格式下载1节点由基线失败转通过；完整消费者未验 |
| P5-01 | 存量已退·待核 | Task CRUD 0命中 |
| P5-02 | 存量已退·待核 | MCP 0命中 |
| P5-03 | 存量·未动 | 静态方法材料（`skills_binding`）保留 |
| P5-04 | 存量·未动 | — |
| P5-05 | 存量已退·待核 | `search_knowledge`0命中 |
| P5-06 | 存量已退·待核 | EvidenceStore 0命中 |
| P5-07 | 部分 | 通用写／编辑0命中；读取边界本轮补回 |
| P5-08 | 存量·未动 | `export_output`别名3文件5处待核 |
| P5-09 | 存量已退·待核 | 重命名／删除／搬迁0命中 |
| P5-10 | 存量·未动 | — |
| P5-11 | 未开始 | C04推理强度配置未实现 |
| P5-12 | 文档 | 三PRD、设计、计划已按冻结合同同步；本节为实施状态回填 |
| P5-13 | 部分 | 已净减：C14 1,939行、`presentation_scope`−639、`local_analysis_permission`−237；整包净减未完 |
| P5-14 | 存量·未动 | 算法oracle不改 |
| P5-15 | 部分 | C14专属测试族已删；真实守卫与直授正反已迁正常入口（直授10/10、业务边界10/10、指纹3/3）；**整库实测相对基线新增失败864个（74文件）**，其后已处理66个（修复45、具名退出15、改写后未验4）；余项分类见§7.4 |
| P5-16 | 部分 | 跨会话票据、坏字节、未直授文件、他会话数据库负例已入直授族；其余scoped_workspace族存量 |
| P5-17 | 存量·已迁 | `test_stage3c0b_plan_contracts`25/25（六图见证改核`obligation_origins`） |
| P5-18 | 存量·未动 | — |
| P5-19 | 存量·未动 | — |
| P5-20 | 存量·未动 | — |
| P5-21 | 存量·未动 | — |
| P5-22 | 存量·未动 | — |
| P5-23 | 存量·未动 | — |
| P5-24 | 存量·未动 | — |
| P5-25 | 存量·未动 | — |
| P5-26 | 未开始 | 随P4-01迁移 |
| P5-27 | 存量·未动 | — |
| P5-28 | 存量·未动 | — |

附录C的169项历史失败尚未按本台账逐项复核；其根因多数落在上表“未开始”项（数量门、义务账本、typed作者）与首包消费者残留，待对应生产退出落地后逐项处置。

### 7.6 P4-01 Markdown作者入口的落点与子步骤（2026-11-28梳理；2026-11-29子步骤1、3的生产者已落地）

**进度（2026-11-29）：** 子步骤1解析器、3名称绑定与**2入口切换已接入回合并提交**（`584e87e2`入口、`b18cb36a`空草稿、`6ebf7aa0`目的空值及其后的改写身份提交）：`turns.is_terminal_response`把无工具调用的响应当作终稿，`_prepare_terminal_draft`以`bind_author_draft(parse_author_markdown(text), view)`建稿；typed通道、finalization／wrap-up、`wrap_up_round`与全部`submit_answer`提示（`prompts.py`角色、`<accepted_answer_contract>`、`reusable_answer_policy`、`model_view_instruction`、`read_file`描述）均已迁为Markdown合同。子步骤4只在service侧把purpose改为可选，`supported_open_goals`等账本退出未做。子步骤6已落地一半：`turns._bound_rewrite`在“本轮无证据工具成功”的回合里，按草稿绑定的**仅经已读旧答可达的产品**（`accepted_answer_ids`）确定唯一原答，`_stage_rewrite`改收宿主判定，改写只重发作者标记的旧产品。命名决定不变：标记里的NAME就是宿主已在模型视图中提供的槽名——`[[product:product_N]]`用`product_slots`的键，`[[value:q…]]`用`answer_references`的标量槽，声明id不得与之重名。

**现状（源码取证）：** `turns.is_terminal_response`已把“无工具调用”的响应视为终止；但`_terminal_submission`随即以`typed_terminal_required`拒绝普通文本并进入finalization恢复轮（`_turn_finalization_mode`下只提供`submit_answer`）。因此§7.2.2的退出与P4-01是同一处改动的两面：普通Markdown必须直接成为终稿。现数据流：`submit_answer`参数（`content`项含`purpose`／`runs`／`literal_references`／`text_units`／`product`，另有`products`／`presentation`／`source_answer(s)`／`audience`／`scope`／`repair_of`）→`_prepare_terminal_draft`校验schema并`compile_runs`→`PreparedDraft`→`runtime.publish`（一次审核＋组成）→`commit`。

**冻结合同要点（审计稿§终稿的最小作者合同）：** 普通Markdown可直接结束；`[[product:名]]`独立成段＝整项选择＋插入位置；`[[value:名]]`可选行内标量；第一个顶层```calculations围栏（允许前有开场白）为`[{id,op,inputs}]`声明，须先于依赖引用；行内代码／围栏／引用／转义中的标记保持字面；不填purpose、旧runs、literal_references、text_units、presentation、repair_of、replacements、lang；仅剩普通文字不构成错误；同响应带真实工具调用时正文只作草稿。

**已有可复用属主：** `answer_expressions.evaluate`（唯一算术属主，六种一层派生已在`OPERATIONS`）；行内`{ref:槽}`及`display`／`decimals`显示格式；`product_slots`与`expand_reference_tables`；块级审核`settle_reviewed_duties`。

**子步骤（同包交付，每步一个检查点）：**

1. **解析器（新增生产者，纯函数）** 复用已声明依赖`mistune>=3.0`的行内语法识别代码跨度与转义；块到源位置的映射需行级切分（mistune AST不提供源范围）。顶层块切分（段落／列表／表格／围栏代码／引用），识别`[[product:]]`与`[[value:]]`及calculations围栏；输出内部内容项（文本块→runs，产品段→选择＋位置，声明→交`answer_expressions`求值），未知引用／坏声明给局部诊断。独立单测，不接消费者。
2. **入口切换＋§7.2.2退出** `is_terminal_response`、删`_terminal_submission`／`typed_terminal_required`／`_turn_finalization_mode`／仅供应`terminal_tool_definitions`／`closed_tool_response`／`_WRAP_UP_GUARD_MESSAGE`／`_FINALIZATION_*`／`_PUBLICATION_RECOVERY_MESSAGE`／`_maybe_inject_wrap_up`／`wrap_up_round`；`_prepare_terminal_draft`改以解析器输出建`PreparedDraft`。300轮强制总结提示删除，310兜底保留。
3. **标量与产品字面名（N03）** 宿主在公开视图提供稳定短名并内部绑定答复／产品／回执／结果位置／版本；草稿内不得静默改绑；不强制全量数量目录常驻。
4. **purpose退出（与P4-02同包）** service的`supported_open_goals`、`open_purposes`、按目的准入与“默认必答产品”改由主模型选择＋一次审核对照完整原问；审核无标签也核数字／方法／完整性／披露。
5. **块级保留／删除／有限替换（P4-07）** 退`repair_of`／`replacements`／`_request_part_repair`／`_assemble_part_repair`；审核按块给决定，宿主只核引用与产品未被改写。
6. **旧答改写** 不再有`source_answer(s)`／`audience`／`scope`字段：准确原答身份由旧答读取与产品／标量绑定承担；多候选经现有确认卡；`_stage_rewrite`／`build_rewrite_choice`随之改签名或退出。
7. **消费者** 提示与工具目录（去`submit_answer`）、草稿流式（N14：声明不转发、产品用受控占位）、SSE／前端、SDK／CLI固定作者（`ScriptedClient`、`_NativeProductModel`、`M05Transport`改产出Markdown）、测试（`purpose`166文件／`runs`74文件随此迁移）、选择器与驱动。

**子步骤6的未闭合项（2026-11-29，均不计通过）：**

- (a) **导航态旧答没有可绑定载体。** “换成给业务同事看的说明”“只保留金额原值重述”这类回合里，旧答只以摘要和正文进入上下文（`answer_materials`仅`context_only`），`product_slots`为空、标量未授予，作者无从用产品／标量绑定表达改写，宿主无法识别。`test_rehearsal_consultation…[CONS-04-True]`与`test_selected_python_field_rewording_retains_exact_original_receipt`因此`xfail(strict=True)`，同根因另见`test_n2_consultation_review_boundary.py::test_exact_selected_long_answer_reaches_main_and_same_single_review`（2节点，`prior_context.accepted_answers`里没有旧答）。属P4-11载体供料（调试原件`tmp/impl-20261128-baseline/debug_cons2.json`、`debug_reword.json`）。设计路径是作者经现有读取能力（`read_file view=accepted_answer`）读取原答后，宿主提供其产品引用与标量；读取后的视图是否提供可绑定的产品槽待核（`test_completed_business_continuation`显示读取后旧标量进入`answer_references`）。另一条做法是在提示构建时为全部候选打开原答并发布其产品槽，这与`_rewrite_candidates`“不打开未选原答”的成本边界冲突，不采用。**已闭合（2026-11-30）：** 载体按读取触发落地（§7.5 P4-11行、§7.7③）。`workspace_scope_guard_error`的真实原因不是文件边界：`turns._validate_baseline_metadata_origin`末尾一行孤立的`return not response…`（基线即有）引发`NameError`，被`loop.py`准入的通用`except Exception`统一换成该错误；已删。
- (b) **标量引用不单独承载改写身份。** 冻结条文写“产品／标量绑定”；若仅引用旧答标量也判为改写，“解释刚才的结果”这类无工具续问会被登记展示要求并把旧需求重新纳入本轮范围，偏离原行为。本实现只让“仅经旧答可达的产品”承载身份，标量按既有引用目录渲染。这是实现取舍，**2026-11-29用户裁决：按上述分析执行，判定为否。**
- (c) **多候选改写卡已退出（2026-11-29；用户指令“先核价值，有价值则重建、无价值则退出”，核对后判定退出）。** **依据核对：** 产品PRD PROD-I04与“纯改写准确读原AA…不要求作者再填rewrite_of”、发布PRD PUB-11及“准确旧答读取带原答ID、源版、当前读权与必要标量”、上下文PRD DLG-08／PUB-CTX-05都只要求纯改写读准确原答、不重算、身份不由作者字段给出；上下文PRD DLG-04“真实多解才确认，不靠latest或字面排名”与DLG-10“真实卡按身份回复一次”是对确认行为的要求，不规定由宿主从作者字段生成选项；改进设计§旧答改写与冻结稿同句“多个候选确实影响结果时，主模型通过现有确认卡询问”；IC保“真实业务歧义确认”同理。**判定：** 该模块只剩一项独有作用——以卡记录而非绑定确定改写对象，这正是冻结合同与规则6（身份由绑定承担；用户裁决1同向）替换掉的第二身份来源；其触发是已退休的typed `source_answers`，重建则须新增作者面（违反“不扩作者协议”），故无独立价值。**已删：** `answer_source`的`REWRITE_CHOICE`／`_rewrite_choice_rows`／`_rewrite_options`／`build_rewrite_choice`／`rewrite_choice_is_current`／`selected_rewrite_is_current`、`current_rewrite_selection`的确认记录分支（只留root＋style身份）与`records`参数、确认运行时两处钩子、确认模型一处归属分支，源码0命中。**行为归属：** 真实多解时由主模型用`ask_user_question`（通用卡，带稳定选项值与一次恢复语义）确认，再绑定所选原答的产品。**具名退出（不记通过）：** `test_n2_current_evidence.py::test_same_title_rewrite_restores_exact_card_and_only_reads_selected_answer`（2节点，原已因C14退出失败）；替代见证“同题两答→经通用卡确认→只改写所选原答、另一答原字节不变”依赖P4-11载体，待建。证据：12族公平基线对比可比416节点，新增失败0（§7.4）。
- (d) **读取路径在该夹具不通。** 设计写“准确原答应通过现有读取能力进入上下文”，但statistics引擎夹具内`read_file view=accepted_answer`被`workspace_scope_guard_error`拒绝（调试实测），归P1-01文件边界残留一并核。
- (e) **空终稿。** 现实现把无正文、无默认产品的终稿发布为空答；冻结合同“空终稿”行要求说明本轮未完成、保原件、不以空内容签完成，随P4-02／P4-07核定。
- (f) **对照工作树。** `.worktrees/impl-head-20261129`（`6ebf7aa0`）与`.worktrees/impl-head-e7fcecfe`（现指向最近一次提交，用于改前对照）：**2026-11-29用户授权：后续不再使用时由实施者判断并回收。**

**替换规则（2026-11-29源码取证；子步骤2＋4＋5与P1-01／P4-02／§7.2.2为同一块改动，按此实施）：**

1. `turns._prepare_terminal_draft`：入口改为无工具调用的响应文本（删`_terminal_submission`／`_terminal_arguments`／typed schema校验／修复额度`terminal_recovery_checkpoint`／`_request_part_repair`／`_assemble_part_repair`／presentation槽／`literal_references`／`text_units`）；内容由`bind_author_draft(parse_author_markdown(response.text), view)`给出，声明值经`answer_expressions.evaluate`求值后作为标量操作数（须先补`sum`／`product`）；段落按文档顺序——文本块一段（无purpose）、`[[product:]]`一段，仅显式选中的产品进入`owners`，默认必答产品退出；删`unbound_text_quantity`（turns.py两处、service.py一处）。
2. `service._compose`：文本段不再按purpose准入（删`supported_open_goals`对文本的`unrequested_purpose`、`conditional_action`特判、`gap_guidance`、`delivered_purposes`／`unreviewed_purposes`／`open_reasons`）；结果结算改为`complete = 审核接受该请求覆盖段 and 无coverage_gaps`，删`missing_purposes`、`missing_claims／artifacts／effects`、`pending_deliveries`／`obligation_origins`／`projected_gap`；`require_business_effects`保留（实际产出由回执证明）；`add_remaining`只补显式选中而未显示的产品。宿主自有块（`request_coverage`／`constraint`／`style`／`chart_presentation`／`product_presentation`／`source_scale_declaration`）是宿主块类型而非作者purpose，保留。
3. `live_review`：审核请求的文本块不带purpose，按purpose的分支退出；块级保留／删除／有限替换保留。
4. `loop.py`／`config.py`：删typed终稿恢复分支、`_turn_finalization_mode`、`terminal_tool_definitions`、`closed_tool_response`、wrap-up四条消息、`_maybe_inject_wrap_up`与`wrap_up_round`；工具投影不再含`submit_answer`。
5. 持久记录：`render_trace[].purpose`、`open_purposes`等字段随生产者退出；旧答作为数据保留，读者须同时接受有无这些字段的历史记录。
6. 测试侧：共享固定模型经`tests/support/markdown_emitter.py`（已落地，提交`8bd0a74d`）产出Markdown；断言purpose的测试改为断言内容与审核决定。

**下一步：** (1) 子步骤5块级替换（P4-07，连同`RepairMain`见证）与子步骤4的service账本退出（P4-02）；(2) P4-11载体——导航态旧答已发布产品作为可绑定引用（绑定时才做`_read_baseline`的精确资格核定），解除CONS-04与重述两处xfail；(3) 测试尾部（`purpose`约166文件／`runs`约74文件）；(4) 首包其余消费者。P4-04已落地（§7.5）。

**不在本入口内：** C01四类显示配置的同次承载（P4-03，“另行明确”）；数量硬门退出（P4-04，独立子步骤）。

### 7.7 P1-01 必要范围与义务账本退出的落点与替换规则（2026-11-29取证；2026-11-30生产退出已落地，测试尾部进行中）

**边界取证（冻结原文）：** 冻结稿§491—506：退出“宿主规范化业务目标、必要范围、按目的登记、义务覆盖和由此自动判定answered”，保留的机械记录是“确认卡身份、具体选择、依赖参数／版本及消费状态”（确认真实选择、只恢复一次、拒绝过期确认）；并明文规定“记录的唯一作用若仍是让宿主决定一项业务是否必须完成、能否撤回或已覆盖，仍属退出职责”。产品PRD PROD-C01与计划§7.2.6保留真实确认（原问明确时不强制登记；真正成本／分母／字段意义未定才卡；同版复用、相关变化重核、skip不授权、恢复一次）。

**取证分类结论（源码通读，逐处判定）：**

1. **`host_necessary_scope.v1`卡本身是账本登记入口，不是须保留的真实确认。** 卡文即“确认本次原请求的完整必要范围…只有确认此完整范围，才能据此判断提前问题是否涉及原请求的必要结果”；其决议记录（`resolution_params.necessary_scope`／`necessary_scope_binding`）的唯一消费方是`confirmed_scope_requirements`。确认运行时50处引用全部属于该卡的构造、绑定失效检查、冷恢复对象或其消费（`build_necessary_scope_candidate`、`build_scope_amendment_candidate`、`scope_amendment_is_current`、`confirmation_binding_is_current`两分支、`historical_confirmation_payloads`的绑定对象、`time_window`不阻塞的账本分支、`_full_table_count_requirements`、`suspend_confirmation`分支），无一属于通用卡／口径卡／业务选择卡的记录。
2. **`necessary_deliveries`只由已确认范围写入**（`confirmed_scope_requirements`与具名变更投影），没有其他生产者。故随账本退出的还有：`necessary_delivery_refs`、`required_delivery_contracts／refs`、`confirmed_delivery`、`mechanical_settlements`、`carried_checks`、`unsettled_ranges`、confirmed-scope路径的`require_obligation_checks`、必要用途视图`current_use_views`的写入、`pending_deliveries`、`shared_rewrite_needs`、被确认范围限定的过滤主体视图。
3. **M06三张真实卡走独立生产者`host_measurement_mapping.v1`**（口径确认`metric_definition`，`decision_key`由会话／原句／数据集／列／数据版本播种，天然“同版复用／新版重核”），与必要范围机器无关。通用卡`ask_user_question`的同版复用由`_matching_resolution`（稳定决定键＋`data_version`＝`_host_confirmation_binding`的来源身份版本）承担，数据换版即不再复用。二者均保留。
4. **typed业务目标同属账本：** `start_analysis`／`continue_analysis`的`obligations`写入`request_obligations`，经`project_deliveries`、`obligation_origins`、`retained_obligations`进入同一套机械缺口与义务核对。首个数据工具调用已自动绑定请求root的来源身份（`admit_native_call`），`start_analysis`不再承担登记前置。
5. **`"default"`交付角色有两个来源：** 账本匹配的`direct_product_refs`（退出）与只读回`readback.product_refs`（`snapshots`只读回分支，保留——“把刚才的结果再给我看”）。角色与`direct_product_refs`字段保留，只删账本供料。
6. **必须迁移的守护：** (a) `verified_limits`的源单位限制已由`gap.requirement_ids`独立发布（原生`execution_deliveries`声明），账本循环只是重复匹配；`hypothesis_pending`限制只在“必要假设交付”下发布，随账本退出（具名）。(b) 源单位核定（`source_units`）经回执的原生`execution_deliveries`继续成立，删除`necessary_deliveries`声明源即可。(c) 业务事务效果仍由`require_business_effects`核对。(d) 旧答读取只核摘要、身份与正文摘要，不校验账本字段；读者对旧记录中的`current_use_views`、`pending_deliveries`、`host_obligation_checks`等按存储事实读取，不重跑退休证明。

**替换规则（按属主，同包交付）：**

- R1 `request_requirements.py`：删必要范围schema／提议／choices／replacement／`confirmed_scope_requirements`／`confirmed_delivery`／`load_confirmed_scope_requirements`／`request_revision_references`（已无调用方）／`_project_request_obligations`／`validate_confirmed_necessary_scope`／整套具名变更／typed义务提议（`_declared_business_obligations`、`business_obligation_origins`、`business_delivery_proposals`、`bind_proposed_analysis_obligations`、`qualify_continued_obligations`）；`confirmation_ids_for_request`去`host_necessary_scope.v1`分支；`target_datasets`只读`business_scope.datasets`；`independent_continuation`去`proposed`。保留：`register_rewrite_style`、`resolve_confirmation`、`selected_business_task`、回执归属与来源现行性、`require_business_effects`、`_host_confirmation_binding`、请求槽位。
- R2 确认运行时与合同：删三函数与上述分支；`UserConfirmationRequired.necessary_scope`、`ask_user_question(necessary_scope=…)`及其schema、`loop`对该字段的注入、`execution_scope`的结构化校验键、`local_analysis_permission.necessary_scope_binding`一并删除；`host_nonblocking_reason`失去唯一生产者，连同策略分支删除；`confirmation_policy.is_obsolete_confirmation_record`把`host_necessary_scope.v1`／`host_necessary_scope_amendment.v1`列为退休生产者（旧记录保为数据，不可续接）。
- R3 `analysis_flow`：`start_analysis`／`continue_analysis`去`obligations`参数、schema与纯操作分支；`continue_analysis`的独立续用不再要求typed义务（接受的变化）；`turns.bind_start_obligations`删除；`_withdrawal`去按已确认范围解析子范围的分支，BusinessSpec子范围撤回恒拒`business_scope_ambiguous`，整业务与`source_request`两种撤回不变（撤回事务本体归P1-03）。
- R4 `service._compose`：请求段一律进一次审核（`review_requests=request_parts`）；删机械结算、沿用核对、`host_checks`、`unsettled_ranges`、`obligation_checks`、`host_obligation_checks`、假设“正式交付”登记；`complete`仍为“审核接受覆盖∧无宿主缺口”，纯产品交付仍由宿主机械事实结算；`semantic_coverage`不再以沿用核对为条件。
- R5 `live_review`：`settle_reviewed_duties`只保单元身份、`audit_missing_decision`与`audit_unit_composition`；删`_obligations`、`require_obligation_checks`、`bound／retained_obligations`、审核视图里的`necessary_scope／business_obligation`。
- R6 `requirements.py`／`presentation_scope.py`／`deliveries.py`：删`required_delivery_contracts／refs`、`necessary_scope`投影、`project_current_uses`、`mechanical_settlements`及两个确认范围伴随规则；`presentation_products`只投影请求属主的已核产品，`direct`恒空；`project_deliveries`、`hypothesis_delivery_members`、`projected_gap`的账本调用删除；`catalogue`、`product_admissions`、`formal_product_owners`、`matches`、`delivery_candidates`保留。
- R7 `snapshots.py`：有效需求即状态中的需求（不再投影已确认范围）；删账本供料（`shared_rewrite_needs`、`current_deliveries`、主体视图按必要范围重选、`pending_deliveries`、`current_use_views`构造与校验、`answer_baseline.obligation_origins`）；`current_use_views`作为存储格式字段恒写空表（旧答读者仍读）；`direct_product_refs`只由只读回分支产生。
- R8 旧答读取（`answer_source.py`／`continuation_view.py`／`contracts.py`）：删`obligation_origins`、`published_checks`、`_published_obligation_checks`、`_verify_carried_checks`、`_host_settlement_current`、`remaining_request_ranges`及`deferred_completed_refs`的账本分支；原请求段是否成立读存储的`disposition`；续答身份去账本字段。
- R9 其余读者：`audit.source_gap_products`去确认范围过滤；`answer_references`去`confirmed_scope`标量；`renderer`去`pending_deliveries`与`uncovered_request_spans`（后者本无生产者）；`source_units`去`necessary_deliveries`声明源；`operation_effects`去撤回的必要交付交集核对；`runtime`去`delivery_projection`与机械结算上下文；`continuation_requirement_identity`去账本键。
- R10 测试：账本见证具名退出（必要范围／具名变更／替换／机械结算／沿用核对／必要用途／typed义务）；确认见证改经通用卡或口径卡保留；其余随迁移。

**接受的变化（不计通过）：** 已确认必要范围不再使请求免审或自动answered；跨轮续答不再沿用旧答的逐段义务核对，每轮原问段整体交一次审核；`start_analysis`／`continue_analysis`不再登记typed结果义务，独立续用无须义务提议；BusinessSpec子范围撤回不可用；`continue_analysis`未带新义务时的旧产品沿用规则现适用于全部续用；`time_window`提问不再因登记的必要范围被宿主改为不阻塞；必要假设交付不再有正式片段登记。整库公平基线：`D:/Project/Daily/wta`＠`6ffa20f3`，`tmp/r/p101-full-before-fair`。

**进度（2026-11-30）：** R1—R9生产侧已落地（见§7.5 P1-01行）。实施中纠正的三处：提交复核仍向`current_confirmation_refs`传已删关键字（每份答复提交即TypeError，`0ca59fdd`修正）；测试系统的脚本作者改为自行选择全部已提供产品（原“默认必答”由账本提供），范围提议改经通用卡（相同选项）；组件夹具把固定作者的产品选择经公开`bindings`输入记入快照，宿主不再登记任何义务。**下一步：** (1) 两份整库运行完成后以`delta.py`＋`masked.py`得到新增失败全表，按文件分为夹具残留／账本断言／真实回归；(2) 逐文件迁移或具名退出；(3) 六个倒回／冷恢复见证改经通用卡重表；(4) 在最终提交上重跑整库after并更新本节。

**测试耗时与无效测试（2026-11-30，用户指示）：** 用户问及两份整库为何变慢并指示：是否整库由实施者决定，但须解决已存在的无效、低效测试，不让开发大量时间花在等待测试结果上。实测（`tmp/impl-20261128-baseline/timing_cmp.py`，对照`impl-full-01`的1小时56分）：典型节点没有变慢（逐节点耗时比中位数：基线1.00、after-0 0.97），两个整库并发没有可见影响；多出的时间集中在空转测试——基线跑到63%用128分钟（前次同位置79分钟），其中`test_n2c_m04_split_admission.py`的13个节点占39.3分钟（前次0.4分钟）：它们断言已退出的一次授权（`c14`轮次、授权计数、`execution_not_authorized`、授权参数上限），Markdown入口切换后其脚本作者等不到该调用而跑到约310轮兜底，且改前改后都失败。同类空转（改前1秒、现在数十到数百秒、均失败）：`test_publication_runtime_session_evidence_budget.py::test_s3_original_e10_…`四个参数各约80秒，`test_publication_runtime_semantics.py::test_original_table_formula_and_chart_contract_after_load_keeps_all_deliveries`180秒。**已处理：** `test_n2c_m04_split_admission.py`整文件具名退出（6个测试／13个节点，`496d1a86`；依据A01与P1-09／10／11；替代见证为直授族与业务边界族；“咨询性提问不能代替实际假设检验”这一条可能是独有保证，列为待建替代见证），`measure_sdk_frames.py`去掉对应场景项。**尾部规模（静态分诊，`triage_tail.py`，提及不等于判决）：** 148个文件里444个测试函数直接提到已退出机制——账本205（93文件）、C14 86（42文件）、A05 66（25文件）、typed终稿153（77文件），清单在`tmp/impl-20261128-baseline/p101-triage.tsv`。**整库取舍（用户同日澄清）：** 是否跑整库完全由实施者按需要决定，不依据用户以往的做法，仅在用户明确声明停止或不执行时受约束。**当前做法（实施者自定，非用户规则）：** 定向族按单元跑，整库按取证需要后台跑，且不作为任何实施步骤的前置；每类先处理空转与纯机制见证，再处理需在当前合同上重表的保证。**后续提交（同日）：** `fa71f85d`把两个仍在讲已退出的typed终稿轮、跑到轮次兜底的见证改为具名skip（`test_publication_runtime_session_evidence_budget.py::test_s3_original_e10_normal_app_tool_budget_preserves_independent_fact_and_missing_goal`四个参数、`test_publication_runtime_semantics.py::test_original_table_formula_and_chart_contract_after_load_keeps_all_deliveries`；二者各带仍需要的保证——预算耗尽保独立事实与缺口、加载后全部交付保留——待在Markdown终稿上重表，不计通过）；`0ff4974f`在效果与变换两族只删“宿主对已声明交付算出缺口”的断言（该判断已归一次审核），对基线已完成部分比对：186节点中28个两边都失败、13个新增失败、0个修复；`0c64a19b`恢复`freeze_host_snapshot`对存储字段`current_use_views`的回读（恒空，非空拒绝），修正`b443f496`删掉关键字后`freeze_host_snapshot(**host)`回环失败的缺陷。**当前未闭合的夹具缺陷：** 上述13个新增失败都期望操作效果出现在`declared_product_ids(host,'effect')`。组件夹具路径已可经`bindings`记入固定作者的选择，但走生产快照（`snapshot_for_turn`）的测试无法注入——这类断言原本见证“typed义务变成宿主选定的产品”，现须逐个改表为“产品已提供给作者”（`product_effect_ids`等）或经草稿选择；`authored_products()`对操作效果的匹配也待核。**逐文件分类不必等整库：** `cmp_baseline.py <定向运行目录> <文件…>`用基线已完成部分给出新增／修复／两边都失败三张清单。

**after-0整库完成（2026-11-30 02:07，`D:/Project/Daily/wtb/tmp/r/p101-full-after0-fair`，候选`5722af1b`，2小时14分）：** 9,491节点，3,827失败／5,469通过／117跳过／2xfail／76错误。该候选早于`0ca59fdd`与`0c64a19b`两处修正，数字只是上界；基线（`wta`）仍在运行，完整新增失败表待其完成后以`delta.py`＋`masked.py`给出。**完整空转清单（前次整库里很快、现在≥30秒的节点），已处理：** `8b0bfd75`退出`test_r4_contract_handoffs.py::test_pure_rewrite_retains_sealed_obligation_origin_and_still_checks_current_support`（只观察已退出的原义务出处，3节点）；**`4a968eae`恢复M01封存主路径见证**——`test_unknown_first_answer_review.py`的`test_ordinary_consultation_and_retired_override_through_original_entry`与`test_ordinary_m01_consultation_and_scoped_followup_survive_cold_open`在`866e5a34`通过，入口切换后固定作者仍调用已退出的`submit_answer`而每个节点空转65—93秒并失败；作者改为直接以普通Markdown作答、原“终稿工具已提供”断言改为“未提供”，**5个节点通过（`tmp/r/impl-p101-17`，5.9秒）**；其`tool_call`用例只见证已退出的一次授权，具名退出。`fd42a770`将`test_s5_abc_handoffs.py::test_productless_real_rewrite_binds_only_its_retained_body_and_original_owners`（4节点，`866e5a34`通过）具名skip：首个终稿仍是typed，且无产品的原答没有可绑定产品（§7.6 a的P4-11载体），不计通过。**仍未处理的空转（约3.6分钟／次）：** `test_slice3_publication.py::test_original_p5_normal_same_answer_and_distinct_gaps_survive_refresh_all_exports[budget_missing]`（70秒）、`test_p08_http_matrix_driver.py::test_owned_projection_failure_still_executes_next_actual_app_scenario`（60秒）、`test_comprehensive_analysis_flow.py::TestConversationFlow::test_streaming_without_guard_buffers_final_text_until_completion`（39秒，`866e5a34`通过）、`test_host_source_grant.py`两个通过但各需40—49秒的拒绝测试。`test_unknown_first_answer_review.py`的`_FixedFirstAnswer`仍是typed作者，待转。

**基线完成与typed作者转换（2026-11-30 02:30）：** 基线整库（`wta`＠`6ffa20f3`）9,622节点，2,523失败／6,976通过／117跳过／2xfail／4错误，2小时55分。`delta.py`对after-0：9,491个可比节点新增失败1,386，该候选早于测试系统T2迁移（925个节点仍因导入`project_deliveries`失败、282个因已修的提交复核TypeError失败），只作粗分诊：新增最多的是statistics 60、native_business_contracts 55、evidence_records 55、request_business_owner 49、native_publication_statistics 43、audience_adaptation 36。**实施者决定在`bfd7c156`上重跑整库取准确现状**（`D:/Project/Daily/wtb`＠该提交，`tmp/r/p101-full-after1-fair`，02:20启动，后台），完成后以`delta.py`＋`masked.py`对基线出准确表。**已恢复的见证：** `69c22fb4`把`_FixedFirstAnswer`改为Markdown作答后，`test_unknown_first_answer_review.py`**32个节点全部通过（`tmp/r/impl-p101-18`），而公平基线里同样32个全部失败**——首答经一次审核（知识说明、诚实缺口、错数、空稿、审核不可用，直连与SDK、流式与非流式）、正式交付前纠正开放文字、新请求不借用旧审核，重新有在位见证。**typed作者转换：** `convert_typed.py`只改写单行形态`Response(tool_calls=[ToolCall(id,'submit_answer',payload)])`→`Response(text=markdown_from_typed(payload))`。`fcd4ec7e`变换族8处：150通过／22失败（此前137／35），对基线修复9、两边都失败19、新增3；`423c029f`分组分析与答源交接两族11处，结果不变（两边都失败78、新增9）。清单`p101-typed-emitters.tsv`：40个文件74处仍在发已退出的终稿工具，尚余约37个文件55处（多行形态、按名查工具等需手工）。**native-*尾部（statistics、grouped_analysis、products、time_series等约150个节点）的共同阻塞已定位：** 这些测试登记typed规格、执行工具后取生产快照（`component_snapshot`在有活动请求根时直接走`snapshot_for_turn`），断言`declared_product_ids(host)`等于规格对应的产品，再由`draft(host)`选入——改前该结果由账本提供，现在没有任何属主填写。组件路径可经`bindings`注入，生产快照路径不能。拟采用的解法：规格完全留在测试系统，由固定作者选择——测试侧规格写入者同时登记（会话、需求）→交付，`draft`与`declared_product_ids`按快照的会话与需求取回规格，用原匹配规则在快照自己的产品上选出；不把`declared_product_ids`放宽为全部已提供产品。未实施。

**准确前后对比（2026-11-30 03:56，候选`bfd7c156`对基线`6ffa20f3`，同一联接环境）：** after-1（`D:/Project/Daily/wtb/tmp/r/p101-full-after1-fair`）9,491节点，2,822失败／6,456通过／126跳过／57错误／2xfail，1小时35分（基线2小时55分；空转清理与单独运行所致）。`classify_new2.py`：可比9,463节点，**新增失败599、修复182、退役不再收集159、新增收集0**。新增失败按失败签名：直接发已退出的`obligations=`参数62；使用已删账本名称或辅助110（`declared_delivery_gaps`57、已删名称53）；固定作者选择为空（native-*阻塞）12；其余415里按内容同属账本尾部的有`KeyError: request_obligations`7、`KeyError: obligations`5、`KeyError: necessary_scope_binding`8、空列表类断言（`len([])`、`assert []`、解包得到0个）约90、正文为空导致的产品或文字断言约16、审核回包含已退字段4；另有67个无E行的错误（夹具或setup阶段）。清单：`tmp/impl-20261128-baseline/p101-after1.new.txt`、`.fixed.txt`、`.gone.txt`。**结论边界：** 这是测试尾部在`bfd7c156`的准确规模（599个节点、约109个文件），不是生产缺陷计数；其中每一类都须逐个判定为迁移、重表或具名退出。修复182个是基线失败而现通过的节点，其来源（账本退出、测试系统迁移、见证退出）尚未逐类核对，不记为通过。

**按开工顺序对照五项（2026-11-30，用户指出顺序未落实后核实）：** ① P1-01生产：账本机器、机械结算、沿用核对、义务核对、必需交付合同已删；**`"default"`角色此前未退**——账本供料已断，但只读回成员仍让产品不经作者选择进入答复。已按§7.6规则1退出（`722dd122`）：角色、`direct_product_refs`、`formal_product_owners`的无选择模式、模型视图`included_by_default`与两句提示全部删除；只读回成员与其他产品一样由作者用标记选择。**计划内未完成依赖：** 执行中产品预览原以默认产品为数据源，现改读本轮草稿里作者已选的产品（`loop._inflight_product_owners`），草稿流式（N14）落地前没有来源。测试侧：固定脚本作者改为按自己的规格选择已提供的产品并记入`spec_selected`（`6b03cf1c`）；statistics族63通过不变。**同时修复一处自引入的生产缺陷（`722dd122`）：** `b443f496`删义务核对校验时连带删掉了旧文字片段校验循环前的`parts`赋值，使快照带历史交付的答复（续问、只读回）在冻结时抛`UnboundLocalError`；此前的定向族都未走到这条路径。已恢复原默认值，并删掉记录构造里重复的`text_parts`项；见证`test_n2c_c06_readback.py::test_explicit_cumulative_request_keeps_both_precise_members`恢复通过。② P4-07：块级保留、纠偏、审核预算的15个在位见证通过；**“审核不可用时保留已核事实”未闭合**——`test_n2_responsibility_repair.py::test_unavailable_review_keeps_verified_facts_but_never_completes_natural_original`在基线与现候选都失败于第306行（已发表事实为空，应为12与180）。已定位：基线靠默认产品经`_publish_fallback`发布，默认角色退出后该路径没有任何产品来源；下一步是在审核不可用路径发布**草稿里作者已选的产品**（不出正文、不完成原问），同根因的另两个见证在`test_n2_publication_simplification.py`（`test_unavailable_single_review_retains_only_chosen_products_with_visible_gap[M01]`、`test_unavailable_review_preserves_explicit_inline_product_without_open_text`）。③ P4-11未动。④ 测试尾部进行中（见上）。⑤ 未做。

**② P4-07 更正与结果（`506481d0`）：** 上一段把“审核不可用时已核事实为空”记成生产缺口，核对后是夹具残留——`ProjectionMain`靠改写`submit_answer`调用来选行数／合计产品，该调用已不存在，作者从未在Markdown终稿里命名产品。改为经产品筛选在终稿选择后，**无需改生产**：作者选中的产品由宿主在审核不可用时照常发布，开放文字不发布、原问不计完成。`test_n2_responsibility_repair.py`对公平基线（`tmp/r/impl-p407-w04`）：`test_unavailable_review_keeps_verified_facts_but_never_completes_natural_original`、`test_capacity_fallback_keeps_actual_effect_values_when_claim_sharing_is_unavailable`、`test_response_projection_cannot_shrink_original_and_rejected_display_keeps_other_facts`、`test_root_vote_covers_products_without_optional_positive_scope_rows`四个在位见证通过（其中三个此前两边都失败）。同文件其余15个两边都失败为既有残留。`test_n2_publication_simplification.py`的两个审核不可用见证仍新增失败，且该文件整文件运行与按节点运行结果不同（顺序依赖），待单独处理。**③ P4-11 载体（未动，落点已核）：** 导航态旧答在视图里只有摘要与正文（`answer_materials`，`context_only`），`product_slots`为空；`reusable_answers`来自已打开的基线（`answer_baselines`，含`published_products`），而`_rewrite_candidates`只按消息头排序、不打开未选原答（成本边界）。拟采用的最小载体：对进入候选的少数旧答读取其正式答复，把其已发布产品作为可绑定产品槽提供（带`accepted_answer_ids`），精确资格核定仍在绑定时由`_read_baseline`完成。这会改变“不打开未选原答”的成本边界，属设计取舍，实施前须与用户确认。

**③ P4-11 结果（2026-11-30；`2c8a9448`、`2b2ee10f`、`a2d6eb5e`）：** 用户批准读取触发载体（“同意，同时你不用考虑旧会话的兼容问题，不要有历史负担”）。**第1步根因：** `read_file view=accepted_answer`被`workspace_scope_guard_error`拒绝，不是`context.operate_scope('refresh_authoritative')`，而是`loop.py`准入的通用`except Exception`把真实异常统一换成了该错误；真实异常是`turns._validate_baseline_metadata_origin`末尾一行孤立的`return not response.tool_calls…`（别处旧函数体残留，基线`6ffa20f3`即有）引发的`NameError`——凡带产品的旧答读取（`with_products=True`）从未通过。**同链另两处死点（均由`584e87e2` Markdown入口切换留下、消费者仍在）：** `terminal_state_transaction`丢了`loop._terminal_origin_state`的生产者与失败时对`turn_requirement_ids`的还原；`_stage_rewrite`返回选择字典，而其唯一调用方与新快照取的是`_read_baseline`的三元组——自那以后经Markdown终稿的改写暂存必崩。**载体：** 完整读取且来源仍有效的旧答（已在`read_sources`）由快照用既有`qualify`全量重核，取其已发布产品记入`_PublicationRead.read_products`（重核不通过则只留历史语境）；视图把这些产品列为`product_slots`，带`accepted_answer_ids`与`read_source=True`，本轮已提供的产品不重复；提示词改为先读完全文再改写（与11-08设计§8.3用户确认的选择D一致：部分页不授完整读取权；原“普通改写不要求……强制分页”是载体缺失时的过渡表述）。**身份：** `_bound_rewrite`改以`read_source`判定——带数量的旧claim本就经读取的标量语境进入冻结产品，原`ref not in products`判据对统计类产品恒不成立。**混合轮：** 本轮另有新证据、或改写对象是另一答时，绑定的读取载体产品按块扣留并带`request_product_owner`诊断（记入答复`issues`），其余终稿正常交付。**见证：** `tests/test_rewrite_carrier.py`（导航态旧答改写：旧产品原样重发、`basis_refs`一致、只多一次读取回执、原答字节不变；读后纯文字终稿为本轮答复；混合轮扣留）；`tests/test_rewrite_identity.py`按`read_source`重表6/6；CONS-04与重述解除xfail通过（演练13个咨询用例全过）。测试侧同步：固定改写作者与演练`ScriptedClient`先读后绑；`rewrite_response`原以槽名比对答案id、从不绑定；演练审核对CONS-04的风格断言改为宿主合同（受众取已登记展示偏好，无登记即`plain`，`loop.py`“without a terminology-based proficiency verdict”）。**范围上限：** 以上是本地组件与固定作者证据。`test_answer_source_handoff.py`在载体补丁前后及全部修复后失败集均与after-1逐节点一致（23，无新增、无复活）；发布相关文件的定向回归`tmp/r/impl-p411-targeted`结果待记。无产品旧答的改写仍不可识别（裁决1）。

**④ 测试尾部与定向回归（2026-11-30；`da883fbb`、`22cfdc96`、`a8d22f36`、`e0c305d6`、`f02a0944`）：** **定向回归**（a2d6eb5e，136个发布相关文件经入口整文件运行，`tmp/r/impl-p411-targeted`）对after-1：共同5,189节点，**转好209、新增28、同样失败1,660、同样通过3,292**。转好209的归因：140个落在有测试尾部提交的文件（69c22fb4 27、0e8f5cc0 69、fcd4ec7e 16、c2a24d05 11、113991ca 8、7eef8ea0 4、506481d0 3、a2d6eb5e 2）；69个所在文件没有测试改动，可核实的签名是“答复混入作者未选的产品”，对应默认角色退出（如tabular_sources 10、confirmation_continuation 2），其余未逐一归因，不计通过。**新增28逐个单跑全部复现**（非子集顺序效应），分三类并全部处理：(A) 4个`spec_selected`无默认值——固定作者的状态，测试辅助自身的回归（`22cfdc96`）；(B) 4个图表用户链——基线的`partial`来自默认角色交付的行数claim（带缺口的图表产物基线与现在都不进准入），作者现在点名它用作图表证据的行数与图表（`f02a0944`）；(C) 20个默认角色退出后的夹具残留——流水线草稿补产品部件并按冻结结算规则改期望（`a8d22f36`，该文件29→4），组件见证传入作者选择、候选池去掉已退出的`direct_product_refs`、假设交付见证选择测量产品并以`evidence_refs`取代已退出账本的`delivery_ids`（`e0c305d6`）。**生产缺陷两处（`da883fbb`）：** (1) 暂存并保存改写关系后，发布被拒、取消或持久化失败时，内存与磁盘都留下改写关系——违反§8.4规则5，该路径随载体落地才可达；`restore_terminal_origin`成为唯一还原点，循环在发布／中断／持久化失败路径丢弃已暂存改写；迟到拒绝见证扩为终稿准入期与发布期两段并核内存与磁盘。(2) Markdown绑定器只查`answer_references`，压缩表（数量行槽、执行文本槽）里的全部槽被判为未知引用，而终稿冻结的恰是展开后的槽；且`SCALAR_KINDS`漏了`execution_text`（模型合同明文允许`[[value:]]`引用）。绑定器改用与终稿相同的`expand_reference_tables`；精确执行文本见证（11节点）与原始程序输出见证通过。**`test_answer_source_handoff.py` 23失败→0**（45节点＋1具名xfail）：27页批量读取改走会话票据（原始读取需会话授证内的属主，而非工作区位置）；改写族先读后写并为固定审核器声明全部被覆盖原问；具名退出5个参数（part_repair×2、aggregate_only、终稿恢复轮×2，随各自机制退出，不记通过）；会话范围（多目标）改写身份标为具名xfail——产品PRD L255的独立保留样本门，不在单个准确旧答的载体内。**其余：** `test_trusted_publication_pipeline.py` 29→4（余4属purpose尾部：纯文字需求的完成现在需要被接受的请求覆盖段）；类型化`submit_answer`参数校验见证4个随通道退出；手工构造图表产物的见证标为具名skip（待在真实create_chart链上重表，组合阶段读取生产者元数据文件）。**范围上限：** 以上均为本地组件与固定作者证据。after-2整库（`f02a0944`，`D:/Project/Daily/wtb/tmp/r/p101-full-after2-fair`）运行中，完成后出对基线与after-1的准确表，再按授权unlink并移除两个工作树。④余项：purpose尾部（约166文件）、modes余6、default角色具名见证、typed作者约55处、已删名称约110处。

**④ 续（2026-11-30；`63066cfb`、`35347ed1`、`5e8ac262`、`459708b2`）：** **modes：** `project_deliveries`已不存在，6处读取分别改为目录、请求裁决与回执属主；账本投影见证`test_current_explanation_permission_cannot_complete_a_missing_goal`（3节点）随账本具名退出；对齐见证（全部参数）、曲线零值策略（两个参数）、六源无图变体、探索回执见证通过；六源带图变体在基线即失败（图表未绑定证据、不进准入），保留为具名尾部项。**产品缺陷（`35347ed1`）：** Markdown终稿把所有未带类型化`position`属性的文字一律排在产品之后，而普通Markdown无法表达该属性——作者写在产品标记之前的引言被发布在产品之后；合同写的是用标记“插入该项准确产品”，顺序应为字面顺序。现在第一个标记之前的文字位于产品之前、标记之后的文字在后（标记之间的文字仍排在产品后：三段式section没有交错）。见证`test_selected_host_products_honor_the_authored_position`两种位置通过；statistics、首答审核、handoff、transform四族对此无新增失败。**具名退出：** `included_by_default`标志见证（默认产品角色）；`test_unparsed_*_accepts_the_original_confirmed_scope`两个及其辅助（必要范围确认卡）；`test_request_business_owner.py`中7个判据为已删账本函数（义务绑定、义务核对、必要证明）或直接发送`obligations=`的见证（43节点）。**设计§8.5“原四问完整链”通过（`459708b2`）：** `test_real_completion_then_repeated_exact_rewrite_does_not_revive_partial_ancestor`——真实完成、续问、连续两次精确改写全部answered，原答字节不变，只多两次完整读取；`test_same_turn_completion_and_rewording_requires_the_original_missing_measurement`四个参数通过，其合并作者原发送类型化`submit_answer`被重试到310轮安全阀（308秒→17秒）。`test_n2_current_evidence.DirectMain`的选择原写在已退役的`submit_answer`调用上（死代码），现经公开产品筛选。**范围上限：** 本地组件与固定作者证据；after-2整库运行中（`f02a0944`，不含上述四提交）。

**④ 续二（2026-11-30 晚；`63066cfb`…`f99d93a1`）：** **after-2完成**（`f02a0944`，`D:/Project/Daily/wtb/tmp/r/p101-full-after2-fair`，1小时59分）：9,445节点，2,462失败／6,848通过／127跳过／1 xfail／7错误。对after-1（共同9,431）：**新增13、转好396**；对基线：**新增293、转好267、具名退役191**。**新增13已全部解决**（组件判据用`claim_ids`——账本时代的宿主强制交付，结算翻转后恒为空；改为`selected_product_ids`，5个节点的空集合签名、3个答案覆盖见证、3个判据迁移、共享责任改写族、冷启动原生产品）。**其余批次：** modes文件迁移`project_deliveries`读取（`63066cfb`）；**Markdown终稿字面顺序缺陷**（`35347ed1`：无类型化`position`属性的文字一律排在产品之后，作者写在前面的引言被发布在后面；现在第一个产品标记之前的文字在前）；7个账本判据见证具名退出（`5e8ac262`）；§8.5“原四问完整链”通过（`459708b2`，连续两次精确改写、原答字节不变，308秒→17秒）；33+3处类型化`submit_answer`发送转Markdown（`a4ff9e75`、`920f9c4e`）；上传别名家族空转修复（`773a21b9`，10–14分钟→26秒，5节点中1个端到端通过）；流水线文件68通过/1具名skip（`e04ab91d`，after-1时29失败）；组件判据迁移13节点（`b78906bf`）；内容覆盖见证3节点（`95796851`）；固定改写作者翻页读且抗压缩（`6534f24a`：逐页读到`next_offset`为空，完整性以宿主`read_answer_sources`为准，保留原答材料的已发布引用；62个改写见证通过）；交付缺口读数15节点（`bc5fe322`）；21个账本判据见证具名退出+6个链见证去掉中途账本读数（`d98832d7`）；证据记录判据28节点（`e4d7b5d4`）；直接派发辅助去退役`obligations=`（`faa5a737`）；三个C14/账本线字段见证具名退出（`f99d93a1`，该文件11失败/258通过，晚间起点33失败）。**after-3已启动**（`6534f24a`，`D:/Project/Daily/wtb/tmp/r/p101-full-after3-fair`），完成后出对基线与after-2的准确表。**具名剩余：** 约110处“已删名称”类测试尾部（多数判据为账本函数本身，按文件逐个具名退出或重表）；`purpose`尾部（纯文字需求完成需根需求的请求覆盖段——已用“根需求+请求覆盖段”验证路径）；会话范围（多目标）改写身份（产品PRD L255独立样本门）；多候选通用卡确认替代见证；手工图表产物与六源带图见证；上传别名余4节点；本文件余11。**范围上限：** 以上为本地组件与固定作者证据；阶段验收仍需after-3完整表与用户裁决。

**⑤ after-3完整表（`6534f24a`，`D:/Project/Daily/wtb/tmp/r/p101-full-after3-fair`，1小时27分46秒）：** 9,395节点，**2,354失败／6,906通过／127跳过／1 xfail／7错误**。**对after-2（`f02a0944`，共同9,393）：新增0、转好58、同样失败2,489、同样通过6,846**——晚间全部提交无回归且有净改进。**对基线（`wta`）：可比9,379，新增242、转好297、仅基线有（具名退役）243、仅候选有16。** 新增242的分类：已删名称类15（另有`_declared_delivery_gap`导入14——`bc5fe322`已修）、`obligations=`直接发送7（`faa5a737`/`c3524d05`已覆盖部分）、空选择`len([])`类33、`ask_user_question`16、无E行7，余为各夹具判据。**注意：after-3不含`bc5fe322`、`d98832d7`、`e4d7b5d4`、`faa5a737`、`f99d93a1`、`e3efdb66`、`89f22138`、`c3524d05`八个提交**，故其新增242中至少约57个（交付缺口15、证据记录28、账本判据退出21等）在最终提交上应消失。**after-4已启动**（`c3524d05`，最终提交，`D:/Project/Daily/wtb/tmp/r/p101-full-after4-fair`），完成后以它作为首包闭合的准确表；本次不改动主树代码。**范围上限：** 以上为本地离线证据。after-4的准确表与用户对剩余尾部（purpose／N-series、会话范围改写身份、多候选通用卡见证、手工图表产物等）的裁决仍是阶段验收前提。继续阅读：§7.5 P1-01行、§7.6规则1／6、§7.7④。

**④ 续三（2026-12-01 凌晨）：** after-3的242个新增中，晚间后续提交继续消减：证据记录判据28（`e4d7b5d4`）、交付缺口读数15（`bc5fe322`）、`host_necessary_scope`卡恢复族16（`27a12a2b`，卡随P1-01退出）、`scripted_current_review` 11（`7ece57ff`：程序单独交付不得由一次审核接受而完成；`effect_only`按N05机械一致性规则记`audit_unit_composition`；锚点测试6节点随账本退出，文件36/0）、统计族判据3处改读固定作者选择（`4070a997`，文件72通过/4失败：导出artifact_ids为空3、账本结果身份1，均具名保留）、`test_native_publication_models` 137/0（交付缺口修复后全过）。**剩余尾部（具名，不计通过）：** purpose／N-series 13（`_open_answer`的run引用越出该需求的允许目录，需按新判据重写夹具）；`native_business_contracts` 24（M04两提示、引号测量字段、联合限制等）；统计族4；rbo 11；上传别名4；会话范围（多目标）改写身份（产品PRD L255独立样本门）；多候选通用卡确认替代见证；手工图表产物与六源带图见证。**after-4（`c3524d05`）已完成。**

**⑤ 首包闭合最终表（2026-12-01 02:36，冻结HEAD `f1ff4c05`，`tmp/r/p101-full-final-fair`，1小时31分）：** **9,293节点，2,203失败／7,047通过／35跳过／1 xfail／7错误**（基线：9,622节点，2,523失败／6,976通过／117跳过／2 xfail／4错误）。**逐节点转移（共同9,277）：通过→通过6,654、失败→失败2,060、失败→通过295、通过→失败131、跳过→通过80、跳过→失败12、失败→跳过10、错误→错误4、通过→错误2、失败→错误1、失败→xfail 1。** **新增失败145（含通过→错误2），按文件：** slice3_inference_limits 16、synthesis_observation_bounds 7、slice3_request_scope 6、synthesis_provenance 6、native_producer_admission 6、native_business_completion 6、request_business_owner 5、publication_runtime_semantics 5、bounded_delivery_admission 5、unified_source_admission 4、slice3_method_tools 4、statistics 4、n2_publication_simplification 4、confirmation_statistical_scope 4，余为1–3个文件。这些新增绝大多数是同根因的夹具判据（读已删账本名/账本投影、或经`_open_answer`/`run`夹具直接发送已退役`obligations=`与C14许可域），与after-2/3/4的表一致；已核对并非同一节点在相邻运行间抖动（after-3→after-4仅1个偶发）。**跳过从117降到35**：80个原跳过节点现为通过（此前标为解决后待重表的见证已被重表），12个跳过变失败、10失败变跳过均具名。**退役345（仅基线有）**为P1-01/P4-11等删减的具名退出（不计通过）。**证据：** `tmp/r/p101-fair-runs/{before,after1,after2,after3,after4}`与本次`tmp/r/p101-full-final-fair`；两个公平工作树已unlink并移除，主树`tmp/`与`artifacts/`未受影响。**结论边界：** 首包生产退出（①P1-01 ②P4-07 ③P4-11）与§8.5改写链已由本节证据支持；**阶段验收仍须用户裁决**，因为仍有145个新增失败与约140个既有失败（多为purpose/N-series与账本判据夹具）未闭合，且真实Provider与浏览器验收不在本节范围。

### 7.8 剩余工作盘点与后续任务计划（2026-12-01，依据§5.1、§7.5、§7.7与最终表）

**依据与范围。** 以产品PRD（PROD-I04等）、发布PRD（PUB-07／11／CTX-05）、上下文PRD（DLG-04／08／10）、两份改进设计（生成→发布简化；n2c核心交付）与VP／IC／CP原需求为准。§5.1规定首包（第1步）＝P1直授与历史来源供料、P4作者／数字门／义务账本退出，并贯通“真实工具→一次审核→可靠保存”及其全部实际消费者；第2步以后（证据／方法／假设／建议接线、草稿控制、四类显示、配置与外围）属后续包。**本盘点只对首包作出判断，不对P2—P5整包签收。**

#### 7.8.1 首包范围内已闭合（有直接证据）

| 项 | 证据 |
| --- | --- |
| P1-01 必要范围与义务账本机器退出 | 生产：`722dd122`、`f9a2fd9c`；§7.5 P1-01行、§7.7③④ |
| P1-01 `"default"`产品角色退出 | `722dd122`；只读回成员由作者标记选择 |
| P4-01子步骤1—3与Markdown入口切换 | `584e87e2`、`b18cb36a`、`6ebf7aa0`、`e7fcecfe`；typed通道、finalization／wrap-up退出 |
| P4-02 结算翻转与purpose记账退出 | `965e501f`、`91ef249e`；`complete = 审核接受覆盖 ∧ 无宿主缺口` |
| P4-04 数字硬门退出（局部） | 入口／组成／默认文字三处拒绝删除；未绑定数字交一次审核 |
| P4-07 块级保留／删除／同次有限纠正 | `506481d0`，四个在位见证通过 |
| P4-11 读取触发载体 | `2c8a9448`、`2b2ee10f`、`a2d6eb5e`、`35347ed1`；CONS-04与重述解除xfail，§8.5原四问改写链通过（`459708b2`） |
| 可靠保存的发布期丢弃（规则5） | `da883fbb`：发布被拒／取消／持久化失败不留改写关系 |
| 能力域空洞（§7.8.3a A方案） | `baa8a82b`：未声明数据面的工具拒绝访问工作区；生产工具零误伤 |
| 300轮强制总结提示退出（§7.2.2） | `baa8a82b` |
| 在途产品归属签名对齐 | `610f10b4`：7处两参调用改为显式`None` |

#### 7.8.1a 测试系统简化（附录B未完成项，2026-12-01核实）

1. **`native_tool_receipt`仍复制输入事务与回执编排。** 该支撑自行重建了生产`_record_turn_tool_result`的输入事务与回执写入，使夹具可以绕开真实回执属主；它掩盖了“回执由谁产生”这一被判事项。**处置方向：** 改为调用真实回执属主；若某些断言需要定制回执，应显式在其测试内构造并注明理由。**状态：未开始。**
2. **正文观察器按查询创建解析器。** 每次观察都新建解析器实例，导致同一正文在不同调用间不可比，且无法证明观察的是同一载体。**处置方向：** 解析器随载体生命周期创建一次。**状态：未开始。**
3. **测量脚本通过`AgentLoop.__setattr__`偷换作者。** 测量用脚本直接改写`AgentLoop`实例属性以替换作者，绕过冻结的作者入口，使测量结果不能证明真实入口行为。**处置方向：** 经公开作者入口注入。**状态：未开始。**

三项均属“测试系统仍在复制生产职责”，只靠继续迁移断言无法消除；按§7.8.5不得计入任何通过。

#### 7.8.2 首包范围内的剩余（2026-12-01 状态）

**⚠ 本节表格已于 2026-12-01 过期，逐项任务以 §7.9 为准。** 下表保留为当时的失败签名记录，其中 C14 许可域构造器、`disclosure_exclusions`、`execution_binding_ref`、`authorize_existing_request`、`necessary_deliveries`、`_PublicationRead.projection` 六项均已关闭；`test_interaction` 的 10 处 `DID NOT RAISE` 仍为基线缺陷。下面是本会话改动前的原记，不再更新。

本条原先按冻结运行 `f1ff4c05` 的失败签名盘点（`NameError: scope` 239、`disclosure_exclusions` 128、账本字段 207、夹具残留约 120、通过转失败 131、小族若干）。**该盘点已随本会话的执行过期**，现状如下：

| 原项 | 现状 |
| --- | --- |
| C14 许可域构造器 `scope(...)`（原 239 节点） | **已退出**，`df4d697f`／`4f48788a`／`dde7f3e4`；全库 0 引用 |
| `disclosure_exclusions`（原 128 节点） | **已退出**，同上；全库 0 引用 |
| `execution_binding_ref`（原 56 节点） | **已修**，`7b7d1cac`；断言改为读回执上的引用 |
| `authorize_existing_request`（原 58 节点） | **已删**，`2e9111a1`；死调用 |
| `DID NOT RAISE`（原 57 节点） | **已判定**，`395d3c35`；守卫有效，是探针时点错位。`test_interaction` 的 10 处另列为基线缺陷 |
| `necessary_deliveries`（原 128 节点） | **待设计**，见 §7.8.3e：请求字段承载的不止本次调用的声明，试验回退 |
| `_PublicationRead.projection`、`main`／`_Main`、C 类固定作者、小族 | **待办**，见 §7.8.4 |

**改动面的实测**（33 个文件，逐节点）：冻结失败 710 → 现 556，**修复 155、真实新增 0**。未改动文件的状态沿用冻结运行的表；这不是整库结论。

#### 7.8.3 首包外（P2—P5后续包，本阶段不实施）

`P1-03／04／05／13／14／15／16`、`P2-01／02／06／07／10／12／14`、`P3-01—05／07—22`、`P4-03／05／06／08／09／10／13／14／15`、`P5-02—06／08／10／11／14／18—28`。其中`P2-04／05／08／15`、`P5-01／05／06／09`为“存量已退·待核”，只需核对退役后无新请求裁决入口，不需新建。`P5-12`为文档项，随本轮同步。

#### 7.8.3a 本段新核实的四个事实（2026-12-01，`test_scoped_workspace_dispatch`）

1. **夹具失效（已修，测试侧）：** `tests/support/workspace_scope.py::authorize_scope` 原调用 `loop._grant_session_sources()`，而该属主把**本会话全部已加载数据集**写入允许集合；于是测试自行放入的 `secret` 数据集被一并授权，越权负例不再触发。在 P1-01 直授模型下这是夹具与属主职责不匹配。现改为直接 `bind_dispatch` 命名集合（与生产 `_grant_session_sources` 构造的是同一个 `WorkspaceScopeSnapshot`）。
2. **探针越权（已修，测试侧）：** `tests/support/scope_probe.py::require_session_scope` 同样先调 `_grant_session_sources()`，等于“先扩大范围再核对范围”。现只读当前 `workspace_scope`，不授予任何来源。
3. **能力域空洞（2026-12-01 已按A方案修复，生产`baa8a82b`）：** 无`capability`的自定义工具，守卫不推断其数据集参数（`dataset_arguments_for_tool`只在`capability_id`以`data.`／`analysis.`开头时提取，或命中显式参数名表）。已用最小探针复现：`plain_unclassified`工具在`allowed_datasets={'bound'}`的范围内读取`secret`并写入工具消息，**基线与候选行为一致**（既有缺陷）。**A方案＝生产者显式声明＋保守默认拒绝：** 新增`undeclared_workspace_access()`，对既无数据能力域、又不含显式数据集参数表、又不产生声明交付的工具返回`tool_capability_undeclared`；`tool_search`／`get_analysis_summary`为控制面豁免。全registry扫描证明**无生产工具在绑定范围内被拒**。见证`tests/test_capability_domain_guard.py`成对：未声明工具读未授权数据集被拒／同一工具声明数据面后按数据集名逐项校验；第三例断言生产工具无一被新规则误伤。

**A方案的准确边界（2026-12-01补核）：** "声明数据能力域"本身**不足以**完成校验——守卫只能核对工具在参数里**真正点名的数据集**。全registry盘点：除两个目录读取器外，所有声明`data.*`／`analysis.*`的工具都带可校验的数据集参数。两个例外是`list_data`（在`dataset_arguments_for_tool`里被特判为返回可见名单，参数无数据集名）与`list_skills`（枚举技能而非工作区对象）。第四例见证`test_every_data_capable_production_tool_names_a_dataset_the_guard_can_check`把这份盘点钉住：将来若有工具只声明能力域而不点名数据集，会在此失败而不是静默重开同一空洞。
4. **同族见证的连带修正（`339d514f`）：** 新拒绝使27个以“未分类工具”为载体的见证攻击体不再执行，`assert_probe_reached`如实报“attack body was not reached”。**处置＝改载体而非删断言**：载体统一声明`data.read`**并显式命名所读数据集**（仅声明能力域而无数据集参数仍无可校验项，等于把空洞换个位置），名称由`unclassified`改为`admitted`，拒绝本身只在`test_capability_domain_guard.py`见证一次。两处顺带证实的真实语义：(a) 同批次前一次成功调用后宿主按P1-01把**本会话全部数据集**写入范围，故“同会话secret不可读”属已退出的C14单次授权前提，两个变异见证改为尝试**跨上下文**取数（外来store）才保留原命题；(b) `kernel_request_frame`首次持久化须带loop的项目身份，否则后续真实保存被判为改项目而拒绝。对after4净值：agent-loop 5F→2F（修复3），dispatch 27F→27F，**两家族新增失败为0**。
5. **相关测试状态：** `test_scoped_workspace_dispatch.py`在基线与候选**逐节点一致**的27个失败，其判据仍依赖已退出的C14授权语义，逐项处置归§7.8.4第2—3批。


#### 7.8.3b 三项生产残留的处置结果（2026-12-01）

| 残留 | 判定 | 落点 |
| --- | --- | --- |
| 300轮强制总结提示仍在`loop.py` | **真实残留**：计划§7.2.2已令其随定轮协议删除，却在`_run_events`里对300轮注入未审核的系统提醒 | 已删`baa8a82b`；310轮通用阀与既有预算提示保留 |
| `host_necessary_scope.v1`仍在卡白名单 | **Codex误判，不删**：`confirmation_policy.py`中该串是**对历史已退役记录的识别**，无生产者会再生成；删除会使老会话的卡无法被正确识别为退役记录 | 不改动 |
| web在途产品归属`current_request_products` | **真实缺陷（测试侧）**：生产签名`(context, request, selected)`的`selected`为必填；7处测试调用仍传两参，在模型请求路径内抛`TypeError`并被记为`provider_request_failed` | 已修`610f10b4`（一律显式传`None`＝无在途草稿）；五文件新增失败0、修复1 |

**另需记录：** 块级保留／删除／同次有限纠正（P4-07）已于`506481d0`落地并有四个在位见证通过（§7.8.1第7行），不属于待办。

#### 7.8.3c 第1批执行结果：C14 披露脚手架退出（2026-12-01）

**取证（先于处置）。** `scope(...)`、`disclosure_exclusions`、`receipt_output_scope`、`publication_output_scope`、`current_disclosure`、`authorization_scope` 均已不在生产（随 `da293c28` 的宿主会话直授退出）。AST 核查证明 `permission` 只被写入、从未被读回，也从未作为参数传给任何生产调用——删除它是删脚手架，不是删证据。`tests/support/native_publication_cases.py` 的两个构造器同时返回 `window`／`expected_input` 等**仍在用**的值，故一并保留。

**两步处置（`df4d697f`、`4f48788a`、`dde7f3e4`）：**
1. 删死构造：`permission = scope(...)`、`permission[...]` 写入、`allow_derived` 循环；空块头一并清理。
2. 只退**消费已删符号的行**及其专属局部变量。其余断言（图表标题与数值、403 拒绝、SHA 校验、`render_trace`、原问完成）全部保留。
3. 判据整体属该链的测试经`tests_p101_lib.retire`具名退出并记入`p101-retired-tests.json`（`test_disclosure_review_material_keeps_no_record_empty_limits_and_nonpermission_distinct` 6 个参数化）。

**实测（对冻结运行逐节点）：** 18 个文件共 **99 个节点转为通过**，0 个真实新增；唯一"新增"`test_original_year_window_keeps_all_current_curve_observations` 是既有的 `DATA_AGENT_S3_ASK_EVIDENCE` 环境依赖（该族须走`run_regression.py`），HEAD 原文即如此。全库已无上述任一符号的引用。

**保留的例外与理由：** 未整测退出的那些测试仍验证真实发布行为——例如 `test_curve_leaf_method_keeps_point_sample_separate_from_curve_and_private_diagnostics` 的曲线取值与权重、`test_restricted_chart_open_text_is_private_until_the_original_once_review_and_saved_aa` 的 403 与 SHA。退出只限于披露上限断言本身。

#### 7.8.3d 第2批执行结果：`DID NOT RAISE` 的安全判定（2026-12-01）

**先把安全项查清再动手。** 对 `test_scoped_workspace_dispatch` 的 38 处 `DID NOT RAISE` 做了独立探针：在隔离环境下对同一工具名与同一越界数据集调用 `require_session_scope`，守卫**仍然拒绝**（`dataset_outside_request_scope`），对已授权数据集**正常放行**。因此这不是守卫失效。

**真实原因（时点错位）：** 这三个见证把探针放在 `_process_tool_calls` **之后**。按 P1-01 直授模型，一次成功调用会让宿主把**本会话全部数据集**写入 `allowed_datasets`，于是探针问的是"宿主刚授予的数据能不能读"——答案是可以，而工具输出里其实已经带了 `dataset_outside_request_scope`。同一语义在 §7.8.3a 第4条已记录一次。

**处置（`395d3c35`）：** 探针移到批次**之前**，输出断言保留，于是"该调用被拒 ∧ 循环从未见到秘密"在时点前后都被检查。同时把期望拒绝码从已退出的 `execution_not_authorized`（生产 0 处）改为 `dataset_outside_request_scope`。改名映射后对冻结运行：**同 27 个失败节点，0 新增**，38 处 `DID NOT RAISE` 消失。

**未处置并说明理由：** `test_interaction` 的 10 处 `DID NOT RAISE`（期望 `UserConfirmationRequired`）是**基线既有行为**——`tests/support/publication_runtime.py` 的 `native_tool_receipt` 在 `admit_native_call` 返回 `SuspendedForConfirmation` 时提前返回，工具根本未执行，该短路在 HEAD 即存在。生产工具本身仍无条件抛出（`interaction.py:483`），Loop 也仍正确转成 suspension。改这批测试会连带把原本通过的用例改红（实测新增 3 个），故**回退改动并留作基线缺陷**，归后续以 suspension 载体重写的批次。

#### 7.8.3e 第3批执行结果（2026-12-01，部分完成）

**本会话改动面的整体核对（2026-12-01）：** 本会话自冻结运行 `f1ff4c05` 起共改动 33 个测试文件（含 4 个支撑模块）。对这 33 个文件统一实跑并与冻结运行逐文件对比：

| | 失败节点 |
| --- | --- |
| 冻结运行（同一文件集） | 710 |
| 当前树 | 556 |

**净修复 154 个节点**，且每个文件都已单独核对为"新增 0"（逐文件明细见各提交说明与 §7.8.3c／§7.8.3d，以及 `7b7d1cac`、`2e9111a1`）。这不是整库结论——未改动文件的状态沿用冻结运行的表。

**逐节点复核（2026-12-01，补测）：** 对同一 33 个文件做了完整节点级比对（不是只比计数）：

| | 节点数 |
| --- | --- |
| 冻结运行失败节点（同一文件集） | 710 |
| 当前失败节点 | 556 |
| 修复 | **155** |
| 新增 | **1** |

那唯一一项是 `test_native_publication_time_series.py::test_original_year_window_keeps_all_current_curve_observations`，原因为 `KeyError: 'DATA_AGENT_S3_ASK_EVIDENCE'`。按其冻结运行自己的 `evidence-env.json` 提供该变量后**该节点通过**，所以它是**测量口径差异**（`run_regression.py` 会注入这批 `DATA_AGENT_S3_*` 证据路径，裸 pytest 不会），不是代码回归。**改动面的真实新增为 0。**

已落地并实测：

| 项 | 处置 | 实测 |
| --- | --- | --- |
| `dispatch['execution_binding_ref']`（10 处） | 该字段在**回执**上，`verified_dispatch_original` 返回的是 binding 内容，断言指错了层 | `7b7d1cac`：47 节点转通过（`tabular_time_series` 22→0），0 新增 |
| `authorize_existing_request`（9 处） | 生产已删、返回值从未被读取、各测试随后都改走 `kernel_request_frame` | `2e9111a1`：15 节点转通过（44F→29F），0 新增 |
| 能力域边界的两个目录读取器例外 | 用见证钉住盘点 | `33c83bc5` |

**待处置（需先定做法）：** `necessary_deliveries`（23 文件）不是单纯的死引用——`tests/support/plan_inputs.py::install_declared_deliveries` 仍在**写入**该字段（root 请求走 `request_obligations`，非 root 走 `necessary_deliveries`），`tests/support/source_units.py` 与 `test_source_unit_*` 再从 `q['necessary_deliveries']` 取用。已核实：**`necessary_deliveries` 与 `request_obligations` 在生产均为 0 处**，现行载体是**回执上的 `execution_deliveries`**（由派发提议产生，`turns.py:516`、`operation_effects.py:306`）。因此该支撑函数目前是空转记账：写进去的字段没有任何生产消费者，测试却依赖它。

**已试并回退（2026-12-01）：** 把支撑改为"返回声明、测试从 `declared_deliveries` 读"的局部载体。结果四族中三族持平、`test_source_unit_transform` **新增 2 个失败**——因为原字段在某些用例里由别处写入、内容多于本次调用，本地载体取到空列表，丢了"追加交付不改变已有交付"这条语义。**结论：这不是机械替换能解决的问题**，需要先设计测试侧的声明清单与生产 `execution_deliveries` 的对应关系（尤其"同一请求多次申报"的累积语义）。回退后工作树与冻结状态一致。

#### 7.8.4 后续任务顺序（2026-12-01 状态更新）

**已完成，不必重做（证据见 §7.8.3b／3c／3d／3e 与对应提交）：**

| 原批次 | 状态 | 证据 |
| --- | --- | --- |
| 第1批 `scope()`／`disclosure_exclusions` 具名退出 | **完成** | `df4d697f`、`4f48788a`、`dde7f3e4`；99 节点 |
| 第2批 `DID NOT RAISE` 判定 | **完成**（`test_interaction` 10 处另列） | `395d3c35`；守卫有效，探针时点错位 |
| 第3批 `execution_binding_ref` | **完成** | `7b7d1cac`；47 节点 |
| 第3批 `authorize_existing_request` | **完成** | `2e9111a1`；15 节点 |
| 能力域边界盘点钉住 | **完成** | `33c83bc5` |
| 待办二 `_PublicationRead.projection` | **完成** | `cf43065c`；4 节点，改读 `gaps` 与 `completion_gap` |
| typed 通道 `_terminal_tool` 残留 | **完成** | `cf43065c`；5 文件，见证改到 renderer 守卫 |
| 待办一 `necessary_deliveries` 登记表 | **完成** | `8ff2b32d`；四文件 9 修复／0 新增 |
| wrap-up／finalization 见证具名退出 | **完成（不记通过）** | `ce2ab768`；8 节点退出，310 轮守卫列为未闭合 |
| `normal_chains` 漏修的 `execution_binding_ref` | **完成** | `be2693cf`；3/21→11/21 |

**剩余，按建议顺序：**

1. ~~`necessary_deliveries` 支撑改造~~ **完成（2026-12-01，`8ff2b32d`）。** 设计定案：两个字段在生产 0 处引用（现行载体是回执的 `execution_deliveries`，由工具自己的 `declare` 在真正执行时写入），测试侧声明改放**夹具自有登记表**（挂在 loop 上、按 session 镜像，供只拿到 snapshot 的辅助读回），保留产品原有累积语义（同 id 不重复、后追加不替换先前）。三个要点：`authored_products`／`selected_product_ids` 必须解析该登记表，否则固定作者选不出产品、草稿无 parts；root 与非 root 共用一张表，否则请求根丢声明（上一轮试验的 2 个新增即此）；`declared_product_ids` 同样要穿 `loop`。逐节点对公平基线：四文件 215 可比节点，**修复 9、新增 0**（56 通过，原 47）。
2. ~~`_PublicationRead.projection`（4 节点）~~ **完成（2026-12-01，`cf43065c`）。交接里"改读 `read_products`／`read_sources`"的写法不适用**：这 4 个节点是三种不同事实，分别落在 `_PublicationRead.gaps`（回执级失败码）与 claim 的 `target.completion_gap` 上，已按各自载体迁移，4 节点全部转通过。
3. **`main`／`_Main(filters)` 等剩余夹具残留**：重表到现行执行入口。部分已修：`test_shared_contract_normal_chains` 漏修一处的 `execution_binding_ref`（`be2693cf`，3/21→11/21，0 新增）。
4. **C 类固定作者（`turn_start…` 签名）**：按新载体改写，参照 `459708b2`／`6534f24a`。
5. **小族收尾**：N-series 1、curves 残余（`projection` 4 已随第 2 项完成；`delivery_projection` 1 仍在）、rbo 11、统计 4、`native_business_contracts` 24。
6. **测试系统简化（§7.8.1a）**：`native_tool_receipt` 归还回执属主 → 正文观察器 → 测量脚本；三项都属"夹具复制生产职责"，改完须重跑受影响的成对见证。
7. **`test_interaction` 的 10 处 `DID NOT RAISE`**：HEAD 既有缺陷（fixture 的 suspension 短路），须以 suspension 载体重写，改前先确认不会把现有通过用例改红。
8. **闭包验证**：在冻结候选上跑一次完整 `full-offline`，对基线出"新增／修复／退役"表；任何新增须具名归因。之后按 §7.2.21 在同一会话做实际 HTTP 与浏览器验收（需用户授权启动服务）。
9. **§7.2.20 的七轮真实协议检验**：仍须用户单独授权（120 次物理 Provider 调用／7200 秒窗口）。

**交接文案：** 新会话从上文§7.8接手，另见[首包后续推进交接](../plans/2026-12-01-first-package-handoff.md)。

#### 7.8.5 完成声明规则（沿用§7.7与AGENTS.md）

局部通过≠整包；具名退出≠通过；测试数量与入口接通不证明业务完成。每个批次须记录：原判据、处置方式（修复／重表／具名退出）、证据目录、以及是否有在位见证替代。D类守卫失效若无法在当期补回，必须在计划中标为**未闭合**，不得计入退出。

### 7.9 未闭合项逐项任务表（2026-12-01建立，替代按状态词的模糊盘点）

**为什么有这一节。** §7.5 只记实测状态，96 行里 74 行没有可执行内容（43 行只有“—”或“未做”，31 行只有一句短标记）。按那种写法读不出“下一步做什么、怎样算做完”，实际执行时就会漏项。本节把同一批 96 项改成**任务表**：每行写清要做什么、入口在哪里、完成判据是什么、归哪个批次、当前卡在哪。

**读法。** `批次` 指 §7.9.7 的执行顺序（B0 最优先）；`缺口` 是本项离开“完成”还差的具体动作，不写“未做”。一个条目可以出现在多个批次里（先做入口、后做核验），以行内拆分为准。

**证据底数。** 冻结运行 `f1ff4c05`（`tmp/r/p101-full-final-fair`）：9,293 节点，2,203 失败／7,047 通过／35 跳过／1 xfail／7 错误；基线 `6ffa20f3`：2,523 失败／6,976 通过。两者按节点比对见 §7.7。本节所有“实测”均指该冻结表，或本节标注的单文件运行。

#### 7.9.1 分类总表（96 项，按剩余工作性质）

| 类 | 数量 | 含义 | 判定依据 |
| --- | --- | --- | --- |
| A 已落地，只欠闭包证据 | 3 | 生产与见证在位，缺整库表／HTTP／浏览器证据 | §7.8.1 |
| B 已退出，只欠核验无新裁决入口 | 9 | `src/` 里 0 引用，缺“旧路径不能裁决新请求”的直接核验 | 本节 7.9.3 |
| C 生产已落地，测试消费者未闭合 | 22 | 生产退出有证据，测试仍读旧载体或旧口径 | §7.5 行内“未做”＋§7.8.3c／3d／3e |
| D 完全未开始 | 6 | 生产与测试都还没有 | 本节 7.9.5 |
| E 存量实现，未按新协议核验 | 56 | 生产有属主，未见按当前合同的端到端核验 | 本节 7.9.6 |

合计 3＋9＋22＋6＋56＝96（P1-14 由 E 上移 C，因其无生产属主）。**D 与 E 是此前完全没有安排的 62 项**；C 的 22 项原只安排了测试尾部、没有逐项判据。

#### 7.9.2 A 类：已落地，只欠闭包证据（3 项）

| ID | 已完成的事 | 还差什么 | 批次 |
| --- | --- | --- | --- |
| P1-07 | 宿主同会话直授；`test_host_source_grant` 10/10 | 整库表里本族的稳定性；“上传后无隐式计算”只有静态核 | B1 |
| P3-06 | A05 逐成员披露证明退出（生产） | 测试残留约 25 文件（§7.4 表） | B1 |
| P4-04 | 数量硬门三处拒绝删除；未绑定数字交一次审核 | 真实模型下“报告正文误接受”未测（接受的代价已在 §7.4 具名） | B4 |

#### 7.9.3 B 类：已退出，只欠核验（9 项，不新建）

判定：`formal_plan_required`／`workflow_projection`／`task_complete`／`plan_schema`／`search_knowledge`／`EvidenceStore`／`rename_dataset`／`mcp`／Task CRUD 在 `src/` 均 0 引用（2026-12-01 实测）。

| ID | 已退的东西 | 要核什么（不是重建） | 批次 |
| --- | --- | --- | --- |
| P2-04 | DAG／结构配额／`formal_plan_required` | 无计划普通统计真实可执行；1—16 多源上限仍在 | B2 |
| P2-05 | `workflow_projection`／commit plan | 无任务投影前置；真实结果驱动后续 | B2 |
| P2-08 | `task_complete`／reconcile／清任务副作用 | 运行 completed 与原问完成分开 | B2 |
| P2-15 | 旧计划 schema／序列化／缓存 | 新请求无退休运行字段；历史可只读 | B2 |
| P5-01 | 通用 Task CRUD | 无新请求路径；真实运行／证据／AA 未误删 | B2 |
| P5-02 | MCP 管理／目录／动态注册 | 无禁用壳；本地方法与 SQL 保留 | B2 |
| P5-05 | 知识／规则服务、检索索引 | 真实证据与准确历史仍可得 | B2 |
| P5-06 | 自动长期记忆链／EvidenceStore 管理 | 无候选晋升／自动注入；原件未整体删除 | B2 |
| P5-09 | 空间重命名／删除／搬迁管理 | namespace 与血缘保；历史归属不被改写 | B2 |

#### 7.9.4 C 类：生产已落地，测试消费者未闭合（22 项；含从 E 上移的 P1-14）

这一类的共同形态：生产退出有提交与见证，但测试仍在读已删字段、旧拒绝码或旧口径。处置顺序是**先读旧载体 → 判“守卫失效”还是“见证错位” → 改载体或具名退出**，不得删断言。

| ID | 生产已落地的部分 | 测试侧缺口（具体动作） | 批次 |
| --- | --- | --- | --- |
| P1-01 | 必要范围与义务账本、`"default"`角色退出（`722dd122`｜`f9a2fd9c`） | 约 100 文件尾部：`obligations`／`necessary_scope` 夹具、账本断言。**本会话已做**：`necessary_deliveries`／`request_obligations` 迁到夹具登记表（`8ff2b32d`，9 修复／0 新增）；余下按失败图逐族清 | B3 |
| P1-02 | 取消 start／continue 前置 | 测试仍要求登记才能执行的分支 | B3 |
| P1-06 | 提示去重复（部分） | 稳定前缀／组件用量／缓存（N17）**未做**，属 D 类工作 | B5 |
| P1-08 | 票据目录与历史来源 | 同名错版／后续轮可发现的负例 | B3 |
| P1-09 | C14 退出（生产） | `§7.2.2` 的 wrap-up／finalization 测试**已具名退出**（`ce2ab768`）；余为夹具残留 | B3 |
| P1-10 | C14 历史／改写承载迁移 | 预算与卡未因删授权丢失的见证 | B3 |
| P1-11 | 逐次来源版本、SQL、文件三项边界 | 错版／非法参数零效果的负例 | B3 |
| P1-12 | `local_analysis_permission` 367→130 行 | 同轮“不要读 B”一类旧语义硬拒的处置 | B3 |
| P2-03 | `business_scope` 策略退出 | 结果字段／单位／来源不依赖账本重建 | B3 |
| P2-09 | Workspace 隔离 | “读取快照不触发全量保存”待核 | B3 |
| P2-11 | SQL 只读与连接身份 | 无当前上传可发现合法 SQL 的见证 | B3 |
| P2-13 | 清洗／变换算法不变 | `test_native_publication_transforms` 迁移后待整文件复跑（3 项） | B3 |
| P4-01 | Markdown 入口切换（`584e87e2` 等） | `purpose` 约 166 文件、`runs` 约 74 文件的尾部；`_terminal_tool` **本会话已清**（`cf43065c`） | B3／B6 |
| P4-02 | 结算翻转（`965e501f`） | `require_obligation_checks` 在 confirmed-scope 路径仍在（需核是否还有生产者） | B3 |
| P4-07 | 块级保留／删除／有限纠正（`506481d0`） | B 修复轮见证随机制删除，需在位替代 | B3 |
| P4-11 | 读取触发载体（`2c8a9448` 等） | 无产品旧答无法识别（裁决 1，s5 skip 保留）；多候选经通用卡确认的替代见证未建 | B4 |
| P4-12 | 历史目录／分页（部分） | 长距定位与“必要材料未齐”的区分 | B3 |
| P5-07 | 通用写／编辑退出 | 读限合法来源与分页空集合的正负例 | B3 |
| P5-13 | 重复 scope／旧字段清理（部分） | 退休读写与无用 helper 的净减 | B3 |
| P5-15 | C14 专属测试退役（部分） | 真实越界的在位见证 | B3 |
| P5-16 | 原读域独有反例（部分） | 真计算正例与边界负例成对 | B3 |
| **P1-14** | **无生产实现**：§7.5 标“存量·未动”，但 `prior_effect`／`operation_state` 在 `src/` 均 0 命中 | **新增操作状态属主**，使“真实前序和一次效果”不只由回执一侧证明；同名同值不能代前序，独立动作不被旧缺口吞掉，失败加载保原数据 | **B3（首项，真缺口）** |

#### 7.9.5 D 类：完全未开始（6 项，这是此前最严重的缺口）

这 6 项在生产与测试里都没有实现。前 3 项在 §7.8.3 被一句“首包外，本阶段不实施”整体带过，**P2-12 与 P3-17 除需求表那一行外全文无安排**。

| ID | 要做什么（原要求） | 入口 | 完成判据 | 批次 |
| --- | --- | --- | --- | --- |
| P1-03 | 把历史回退从“事务倒回”改为**会话分支**；退出业务目标／义务的历史事务倒回 | `history`、`session`、确认与来源读取、Web 重发 | A→继续→分支→B 只用有效历史，旧答不变；外部效果不声称回滚；真正加载／保存事务仍可恢复 | B6 |
| P4-14 | 回退／冷恢复按分支和**当前真实身份**，不执行旧协议 | `history`、`session`、确认、数据读取 | 有效历史正确、旧卡不复活，真实数据事务保；不保业务状态事务倒回 | B6 |
| P2-12 | 1—16 独立源与 synthesis 只消费证据不变 | `multifile`、全部输入父源、图与产品 | 六来源全部真实算／图／尾部事实到达；独立失败隔离；不混源单位／时间 | B5 |
| P3-17 | 清假设旧计划／brief／测试权威，保必要事实与状态 | `hypotheses`、测试作者、持久数据 | 无测试专用旧接口；原 H20／H30 与数值独有反例有具名新落点 | B5 |
| P5-11 | C04：沿现有模型设置加**可填写推理强度**及真实持久／请求消费 | `config`、GET/POST config、弹窗、`LLMClient`／创建者 | 输入→保存→重开→实际参数全链；未填／不支持明确、不默认降档；不增加时延对照 | B5 |
| P5-26 | 退休分类／作者／公开工具专属断言退出，业务独有输入转主循环 | 旧 `intent`／终稿 proof／兼容测试族 | Markdown、字面示例、无文件数字、混合目标仍可完成；不增“被引用才消费”条件 | B5 |

注：P1-03 与 P4-14 是同一对（分支语义），必须一起做，否则回退与冷恢复会分叉。

#### 7.9.6 E 类：存量实现，未按当前合同核验（56 行；P1-14 已上移 B3）

这一类的判定：`src/` 里有生产属主（符号实测见下），但**没有一次按当前合同的端到端核验**。它不是“没写代码”，而是“不知道还能不能用”。处置方式：为每项补一条**独立判据**的端到端见证，然后按 §7.8.5 记“通过”或具名“未闭合”。

**E 类的两个子型，处置方式不同：**

- **E1「存量·未动」（55 行，其中 P1-14 已上移 B3）：** 改前已有，本轮未触碰。需要**先判当前是否仍成立**——多数会通过（算法未改），个别已被本轮退出波及。
- **E2「存量·迁移中」（1 项，P2-13，列在 §7.9.4 C 类）：** 迁移到一半，需整文件复跑。

**逐项（`属主` 列＝实测命中的生产符号）：**

| ID | 要核的完成判据 | 属主（`src/` 命中） | 批次 |
| --- | --- | --- | --- |
| P1-04 | 连续原文不因分句／标点误拒；坏 ID／SHA 可拒 | `original_text`=68、`continuation_refs`=8 | B4 |
| P1-05 | 无文件专业回答、有文件不强制计算、混合均被考虑 | `intent`=22（无 `mode_router`，符合“无意图路由”） | B4 |
| P1-13 | 缺失／伪造执行身份无真实效果；冷恢复可读原件不自动执行 | `require_current_call`=3 | B4 |
| P1-15 | M06 三卡原公式及同版复用／新版重核到达 | `confirmation_checkpoint`=4、`host_measurement_mapping`=5 | B4 |
| P1-16 | 实际调用与时间可核；耗尽停止且已发生／未执行分开 | `BudgetExceeded`=14、`execution_control`=6 | B4 |
| P2-01 | 九类交付各有真实生产与消费 | `business_product`=79 | B5 |
| P2-02 | 原类型／枚举／默认／finite 边界不减 | `method_parameters`=102、`argument_errors`=6 | B5 |
| P2-06 | 冷热实例同实际域，旧规划字段不授访问 | `workspace_scope`=69、`active_scope`=33 | B4 |
| P2-07 | 无 plan 仍可核原结果；缺真实回执仍失败 | `execution_binding`=54、`load_execution_binding`=21 | B4 |
| P2-10 | 原 inputs／outputs 与有限 JSON／超时保 | `run_python`=51、`sandbox`=53 | B5 |
| P2-14 | 普通计算不被全量 profile 强制阻塞 | `profile`=65 | B5 |
| P3-01 | 无 `record_evidence` 也有完整原结果 | `evidence_record`=52、`collect_products`=11 | B5 |
| P3-02 | 原方法具体条件完整可核 | `method_members`=112、`limitations`=181 | B5 |
| P3-03 | 坏 SHA／缺原件可检出；重复真实 call 一次记录 | `atomic`=79、`tool_receipts`=89 | B5 |
| P3-04 | 大结果与最后来源可读回，预览不冒完整读取 | `preview`=91、`page`=73 | B5 |
| P3-05 | 注解／方向／相似度不授事实 | `annotation`=128、`confidence`=62 | B5 |
| P3-07 | v1 原件保留，v2 不冒旧证据 | `source_data_identities`=69、`version_id`=86 | B5 |
| P3-08 | M05 所有作用成员方法详情准确，partial 不掩盖 | `product_detail_paths`=59、`renderer`=130 | B4 |
| P3-09 | 独立合格结果保留；系统故障不写成缺数据 | `completion_gap`=92 | B4 |
| P3-10 | 至少两假设要求不漏；简单合计不套强制流程 | `hypothesis`=275 | B5 |
| P3-11 | 不缩成方向标签；账本删除不删假设身份 | `hypothesis_sets`=23 | B5 |
| P3-12 | 建议与实际执行分开；缺数据可说明不可检验 | `ab_test`=29 | B5 |
| P3-13 | 双方向反例与完整原命题核 | `hypothesis_relation`=2（**仅 2 处，需确认是否仍完整**） | B5 |
| P3-14 | 支持与反证并存保争议；候选不当事实 | `review`=322、`audit`=285 | B5 |
| P3-15 | 不以内部 JSON 存在签可见 | `hypothesis`=275 | B4 |
| P3-16 | 先真实 v1 再 v2 完成正链 | `hypothesis_sets`=23、`source_data_identities`=69 | B5 |
| P3-18 | 无需上传／业务登记即可给专业方案 | `consultation`=8、`knowledge`=16 | B4 |
| P3-19 | 已就绪／缺源／待确认分明；推荐不冒执行 | `recommend`=34 | B4 |
| P3-20 | M01 原规则两条件不丢 | `conditional`=13、`scenario`=116 | B4 |
| P3-21 | D30 情景不升验证预测 | `verified_limits`=10、`professional_status`=3 | B4 |
| P3-22 | 两类建议正式内容到达，保存／刷新同版本 | `recommendation`=14 | B4 |
| P4-03 | 四类显示配置与独立图／数据文件消费 | `chart_text`=42、`presentation`=226 | B5 |
| P4-05 | 受众真变化，M05 不能无据排除同价交易 | `audience`=21 | B5 |
| P4-06 | 悬空标签／条件前提／M05 升级能被独立判据发现 | `review_parts`=3、`live_review`=6 | B4 |
| P4-08 | 同草稿幂等、保存失败不报完成 | `idempotency`=34、`commit`=112 | B5 |
| P4-09 | 草稿可见、重试不重复、迟到不覆盖 | `text_delta`=10、`stream`=137 | B4 |
| P4-10 | 共享组方法／正文只显示一份 | `accepted_answer`=124、`read_answer`=28 | B4 |
| P4-13 | 活动历史缩短、旧 AA 原件不变 | `compaction`=25、`compact`=167 | B4 |
| P4-15 | 图／数据下载来自同 AA | `reply_artifact`=9、`download`=21 | B4 |
| P5-03 | 无 loaded／enabled 运行状态兼容 | `skill`=81 | B4 |
| P5-04 | 不再要求计划／C14／数字证明前置 | `skill`=81 | B4 |
| P5-08 | `export_data` 原值与下载保；退出项不标通过 | `export_data`=13、`export_output_scope` 仍在（`data_io.py:992`） | B5 |
| P5-10 | 无 MCP／动态 Skills 占位；无上传仍可发现 SQL／旧源 | `catalogue`=69、`list_data`=50 | B4 |
| P5-12 | 旧 C14／B／数量门／工作台／会话导出不再是当前指令 | 文档项，随本轮同步 | B0 |
| P5-14 | A/B／DID／SHAP／预测／六特征算法不改 | `golden`=23、`oracle`=30 | B5 |
| P5-17 | DAG 环／步骤配额退出；六图仍真验 | `workflow`=15（`plan_contract`=0，符合退出） | B4 |
| P5-18 | 旧结构不恢复，错误依赖能被新链检出 | `workflow`=15 | B4 |
| P5-19 | task complete 不冒用户完成 | `task`=175 | B4 |
| P5-20 | 坏 SHA／跨域／错版真正到边界 | `task`=175 | B4 |
| P5-21 | 完整命题、两顺序反例、旧 AA 不变 | `hypothesis`=275 | B5 |
| P5-22 | 后轮合法检验可执行 | `hypothesis`=275 | B5 |
| P5-23 | 研究备注不授真值；原件安全断言与退休管理断言分开 | `evidence`=399 | B5 |
| P5-24 | M05 语义升级能失败；M06 卡与计算分开 | `http`=125、`sse`=388 | B4 |
| P5-25 | 完整 AND／停止、真实方法状态与分组 | `recommendation`=14、`conditional`=13 | B4 |
| P5-27 | 未知原件具名 unassessed；不为删测试保退休实现 | `retire`=41、`unassessed`=44 | B5 |
| P5-28 | 标准 passed 不漏 M05 升级；原 180／77 见证在位 | `judge`=36、`criterion`=4 | B5 |

#### 7.9.7 批次与出口（按此顺序执行）

| 批次 | 内容 | 入口／方法 | 出口判据 |
| --- | --- | --- | --- |
| **B0** | 文档同步：本节与 §7.5／§7.8 对齐；§7.8.2 的过期表标注作废 | 直接改文档 | 计划内无“已过期仍以现状呈现”的表 |
| **B1** | A 类 3 项收口：整库稳定性、A05 测试残留、P4-04 真实模型代价 | 整库 + 定向 | 3 项各具名证据 |
| **B2** | B 类 9 项核验：只核“旧路径不能裁决新请求” | 定向探针 + 正常入口 | 9 项各一条直接证据 |
| **B3** | C 类 22 项测试尾部；**先 P1-14（无生产属主，需新实现）** | 失败图逐族 | 每族“修复／具名退出”，新增 0 |
| **B4** | E 类 B4 子集（29 项，多为可见性／历史／建议） | 端到端见证 | 每项独立判据 |
| **B5** | E 类 B5 子集（26 项，多为方法／证据／算法）＋ D 类 P2-12／P3-17／P5-11／P5-26 | 端到端见证 + 新实现 | 每项独立判据；D 类需新生产 |
| **B6** | D 类 P1-03＋P4-14（分支语义，成对做） | 生产改造 | 两问正链＋旧答不变 |
| **B7** | 闭包：冻结候选 → 完整 `full-offline` → 分类表 → HTTP＋浏览器（需授权） | §7.2.20／§7.2.21 | 任何新增具名归因 |

**B0 之前不做任何实现**：先让计划本身准确，否则批次执行会继续按过期盘点走。

#### 7.9.8 本节建立时发现的两个新事实

1. **P1-14 没有生产属主。** `prior_effect`／`operation_state` 在 `src/` 均 0 命中；“真实前序和一次效果由回执与操作状态证明”这条需求目前只有回执一侧，没有操作状态一侧。它不属于“存量·未动”，而是一个**真缺口**，已列为 B3 首项。这也说明 §7.5 的“存量·未动”标签会掩盖真实缺口。
2. **P3-13 的生产属主只剩 2 处**（`hypothesis_relation`）。原要求是“实际检验关联支持／反证／冲突／未决原结果”，2 处是否仍支撑四种关系需要核；若不足，按 §7.8.5 记“未闭合”而不是“通过”。

#### 7.9.9 完成声明规则（沿用，不因本节放宽）

本节只提供任务组织，不改变 §7.7／§7.8.5 的完成判据：局部通过≠整包；具名退出≠通过；测试数量与入口接通不证明业务完成。每项完成后须回填 §7.5 对应行并与本节批次出口对齐；两者不一致时以**本节批次出口**为准，因为它是按“要做什么”写的。


## 附录 A 逐文件与原函数验证处置

原7.2.17表的独有输入／oracle／历史处置原字节见改前归档。下表给每个原记录的当前落点；类型规则不是批量删除许可，具体故障必须到其目标边界。旧自然语言权限／逐数字／句级／自动作者／文档导出等保证按C02及外围裁决具名改变，其余业务见证保留。两列中的原文件／函数名是追溯，不要求恢复已删公开名。

| 原文件或函数记录 | 当前任务／层次 | 必须保留或具名替代 |
| --- | --- | --- |
| `test_scope_permits_later_native_method_and_technical_correction` | P5-15／16：直授与真实访问 | 原独有依据：同一业务晚到方法及技术修正，无独立原许可→直授边界；按冻结变更迁核，不声明已验 |
| `test_actual_dispatch_retains_scope_boundaries` | P5-15／16：直授与真实访问 | 原独有依据：实际派发／scope边界与零越权效果；按冻结变更迁核，不声明已验 |
| `test_ordinary_count_and_sum_deliver_without_start_plan_or_task` | P5-15／16：直授与真实访问 | 原独有依据：count／sum原180，无start／Task前置；按冻结变更迁核，不声明已验 |
| `test_result_rehash_cannot_replace_actual_dispatch_parameters` | P5-15／16：直授与真实访问 | 原独有依据：回执重hash不能替代实际参数；原结果／派发篡改拒绝；按冻结变更迁核，不声明已验 |
| `test_later_round_filter_uses_real_parent_receipt_and_keeps_complete_result` | P5-15／16：直授与真实访问 | 原独有依据：后轮filter真实父回执／完整结果／原父版；按冻结变更迁核，不声明已验 |
| `test_saved_answer_and_complete_products_survive_cold_read` | P5-15／16：直授与真实访问 | 原独有依据：同一保存AA／全产品／方法／SHA，冷读零分析重算；按冻结变更迁核，不声明已验 |
| `test_file_input_receipt_authorizes_later_round_alias_without_derived_grant` | P5-15／16：直授与真实访问 | 原独有依据：文件输入真实票据授权晚轮别名，不补派生许可；按冻结变更迁核，不声明已验 |
| `test_hypotheses_use_actual_measurements_without_a_plan` | P5-21／22：真实假设、分轮与源版 | 原独有依据：无plan也有实际测量／支持反证／完整假设；按冻结变更迁核，不声明已验 |
| `test_later_result_read_needs_real_same_request_original_not_predicted_sha` | P5-15／16：直授与真实访问 | 原独有依据：后轮read结果必须同请求真实原件，预测SHA拒绝；按冻结变更迁核，不声明已验 |
| `test_independent_sources_join_the_same_business_only_when_actually_used` | P5-15／16：直授与真实访问 | 原独有依据：独立源只有实际使用才归同业务；按冻结变更迁核，不声明已验 |
| `test_sql_scope_allows_later_query_correction_and_keeps_explicit_query_limit` | P5-15／16：直授与真实访问 | 原独有依据：SQL后续合法修正与显式query限制不互相冒充；按冻结变更迁核，不声明已验 |
| `test_sql_explicit_source_keeps_real_query_alias_fields_rows_and_connection_limits` | P5-15／16：直授与真实访问 | 原独有依据：SQL真实query／alias／字段／行／连接限制逐项保留；按冻结变更迁核，不声明已验 |
| `test_optional_business_scope_after_inspection_keeps_the_same_actual_owner` | P5-15／16：直授与真实访问 | 原独有依据：inspect后的可选业务仍归原实际owner；按冻结变更迁核，不声明已验 |
| `test_actual_primary_result_is_delivered_with_current_selection_without_registration_or_recalculation` | P5-15／16：直授与真实访问 | 原独有依据：实际主结果按本次选择正式交付，无登记／重算前置；按冻结变更迁核，不声明已验 |
| `test_actual_data_operation_uses_current_selection_without_registering_its_goal` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：数据操作当前选择、无需登记goal；真实效果不减；按冻结变更迁核，不声明已验 |
| `test_same_source_business_authorization_rejects_another_owner_even_after_confirmation` | P5-15／16：直授与真实访问 | 原独有依据：同源不同业务owner在确认后仍拒，保零效果；按冻结变更迁核，不声明已验 |
| `test_actual_dispatch_originals_cannot_be_replaced_by_receipt_or_header_edits` | P5-15／16：直授与真实访问 | 原独有依据：header／receipt编辑不能替代派发原件；按冻结变更迁核，不声明已验 |
| `test_hot_auto_save_preserves_changed_durable_source_and_c14_stops_next_read` | P5-23：真实原件与证据 | 原独有依据：热保存保独立写者新源，下一次原许可→直授边界源漂移停止；字节／完整namespace；按冻结变更迁核，不声明已验 |
| `test_ordinary_known_rows_remain_partial_without_discharge_of_unexecuted_report` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：已知行仅partial，不免除未执行必要分析；已退报告子项另标退出；按冻结变更迁核，不声明已验 |
| `test_plain_full_profile_delivers_complete_real_products_with_current_selection` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：完整profile默认产品及当前选择，不裁字段／原值；按冻结变更迁核，不声明已验 |
| `test_actual_ratio_method_metadata_survives_derive_and_cold_correction` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：ratio真实方法元信息、derive后与冷改写一致；按冻结变更迁核，不声明已验 |
| `test_load_is_basic_and_actual_interpretation_owns_rich_metadata` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：load只基础诊断，interpret才有丰富实际方法；按冻结变更迁核，不声明已验 |
| `test_actual_dispatch_defaults_and_explicit_parameters_share_the_real_registry_owner` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：默认／显式参数同Registry owner，保真实公开func／回执；按冻结变更迁核，不声明已验 |
| `test_business_omission_and_explicit_none_preserve_actual_original_and_dispatch` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：business省略与显式None原派发区别、原件不改；按冻结变更迁核，不声明已验 |
| `test_current_result_cards_share_saved_disclosure_scope_without_hiding_computation` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：两支原值150／实际计算；源字段披露／准确source_page与正文／冷AA一致；按冻结变更迁核，不声明已验 |
| `test_chart_disclosure_uses_the_same_actual_field_selection_as_its_guard` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：图实际字段选择与原guard同源，不漏私有字段；按冻结变更迁核，不声明已验 |
| `test_public_chart_lists_downloads_reports_and_delete_use_original_disclosure_identity` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：公开图列表／下载／delete准确身份；仅报告生成子断言删除；按冻结变更迁核，不声明已验 |
| `test_data_export_disclosure_uses_actual_complete_fields_and_each_original_row` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：全部字段／每条原始行的CSV／Excel／JSON披露；按冻结变更迁核，不声明已验 |
| `test_export_source_acl_checks_all_copied_columns_and_each_row_before_writing` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：复制全部列与每行先ACL后写，坏授权零文件效果；按冻结变更迁核，不声明已验 |
| `test_result_chart_disclosure_maps_actual_aliases_to_original_fields` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：图结果alias映射真实原字段；按冻结变更迁核，不声明已验 |
| `test_chart_date_disclosure_uses_the_explicit_column_and_complete_original_source_bound` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：显式date列与完整原源窗，不取猜测列；按冻结变更迁核，不声明已验 |
| `test_source_and_disclosure_clock_unions_preserve_gaps_and_calendar_end_days` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：clock并集缺口／自然日端点；独立source与disclosure不互授；按冻结变更迁核，不声明已验 |
| `test_period_parameter_domain_matches_actual_whole_day_effect_without_relaxing_source_clock_acl` | P5-14／17：原算法、模式与实际图 | 原独有依据：period整天效果与源clock ACL分开，不放宽许可；按冻结变更迁核，不声明已验 |
| `test_python_child_and_original_receipt_preserve_exact_clock_projection` | P5-23：真实原件与证据 | 原独有依据：Python子结果／原回执精确clock，父09／10→30不偷换；按冻结变更迁核，不声明已验 |
| `test_relative_disclosure_uses_each_original_methods_actual_reference_after_exclusions` | P5-14／17：原算法、模式与实际图 | 原独有依据：相对披露按每个方法排除后真实参考日；按冻结变更迁核，不声明已验 |
| `test_private_aa_original_does_not_become_generic_file_or_input_authority_with_full_file_source_grants` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：私有AA原件不因file source全权变通用公开／输入；按冻结变更迁核，不声明已验 |
| `test_research_originals_keep_saved_effects_without_disclosing_unproved_notes` | P5-23：真实原件与证据 | 原独有依据：research原effect保留，未证明note不公开为事实；按冻结变更迁核，不声明已验 |
| `test_restricted_chart_open_text_is_private_until_the_original_once_review_and_saved_aa` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：受限chart开放文字审核前私有，接受后按准确AA公开；按冻结变更迁核，不声明已验 |
| `test_export_working_destination_cannot_replace_originals_and_later_legal_export_keeps_same_c14` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：工作目标不替原件；合法后继data export沿同原许可→直授边界；按冻结变更迁核，不声明已验 |
| `test_private_compound_file_products_keep_internal_reads_without_publishing_unknown_scope` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：复合私有文件可内部读，不公开未知scope；按冻结变更迁核，不声明已验 |
| `test_old_catalogue_original_keeps_bytes_but_cannot_requalify_a_private_aa_entry` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：旧catalogue字节保留但不重新授私有AA资格；按冻结变更迁核，不声明已验 |
| `test_shared_project_working_copies_require_their_exact_receipt_and_original_scope` | P5-23：真实原件与证据 | 原独有依据：共享项目工作副本需要准确receipt与原scope；按冻结变更迁核，不声明已验 |
| `test_candidate_registration_and_rejected_words_do_not_bypass_once_review_disclosure` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：候选登记／被拒文字不能绕过披露与once review；按冻结变更迁核，不声明已验 |
| `test_selected_filter_effect_does_not_publish_private_predicate_arguments` | P5-14／17：原算法、模式与实际图 | 原独有依据：filter效果不公开私有predicate参数；按冻结变更迁核，不声明已验 |
| `test_cleaning_default_open_reason_shares_original_review_without_losing_real_counts` | P5-14／17：原算法、模式与实际图 | 原独有依据：清洗reason状态／实际9→6→5及filled1，不丢原计数；按冻结变更迁核，不声明已验 |
| `test_selected_total_qualifies_each_saved_date_observation_separately` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：每个日期observation独立资格，不借total；按冻结变更迁核，不声明已验 |
| `test_synthesis_keeps_each_sources_raw_contributions_fields_and_structural_unknown` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：各源raw贡献／字段／结构None，保30／300及原10／20；按冻结变更迁核，不声明已验 |
| `test_future_forecast_output_permission_does_not_authorize_training_source_rows` | P5-15／16：直授与真实访问 | 原独有依据：未来输出权不授训练源行；按冻结变更迁核，不声明已验 |
| `test_forecast_disclosure_uses_future_holdout_and_source_as_distinct_members` | P5-14／17：原算法、模式与实际图 | 原独有依据：未来／holdout／source三类成员独立，原forecast32／2次拟合；按冻结变更迁核，不声明已验 |
| `test_contribution_total_keeps_own_method_windows_without_private_group_or_global_audit` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：贡献total自己方法窗，私有组／全局audit不泄露，1.23456789不裁精度；按冻结变更迁核，不声明已验 |
| `test_weighted_curve_outputs_do_not_inherit_all_private_input_fields` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：加权曲线输出不继承全部私有输入字段；按冻结变更迁核，不声明已验 |
| `test_curve_disclosure_uses_actual_member_rows_not_the_complete_source_upper_bound` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：curve实际成员行，非完整source上界；.1／n2／weight400不冒n7；按冻结变更迁核，不声明已验 |
| `test_once_review_receives_current_limits_for_filtered_source_and_real_derived_alias` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：filtered source／真实derived alias的当前限制确实供审；按冻结变更迁核，不声明已验 |
| `test_disclosure_review_material_keeps_no_record_empty_limits_and_nonpermission_distinct` | P5-15／16：直授与真实访问 | 原独有依据：无record／空limits／无permission三种不同含义；按冻结变更迁核，不声明已验 |
| `test_changed_disclosure_material_invalidates_service_cache_without_reopening_once_review` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：披露材料变化缓存失效，不重开once review或借旧资格；按冻结变更迁核，不声明已验 |
| `test_bad_current_c14_original_stops_before_semantic_review_with_same_products` | P5-15／16：直授与真实访问 | 原独有依据：坏当前原许可→直授边界原件先于语义review拒，同产品仍不获权；按冻结变更迁核，不声明已验 |
| `test_fresh_daily_leaf_is_qualified_without_publishing_its_excluded_parent_or_neighbors` | P5-14／17：原算法、模式与实际图 | 原独有依据：新daily叶合法，不公开排除父行／邻叶；按冻结变更迁核，不声明已验 |
| `test_daily_leaf_method_uses_its_own_contributors_not_global_or_neighbor_samples` | P5-14／17：原算法、模式与实际图 | 原独有依据：daily方法只取本叶贡献者，非全局／邻样本；按冻结变更迁核，不声明已验 |
| `test_curve_leaf_method_keeps_point_sample_separate_from_curve_and_private_diagnostics` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：curve point样本独立于全曲线和私有diagnostics；按冻结变更迁核，不声明已验 |
| `test_describe_actual_method_members_follow_the_shared_scalar_body_component` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：describe实际method成员与共享scalar正文一致；按冻结变更迁核，不声明已验 |
| `test_forecast_single_future_operand_uses_its_actual_timestamp_without_refitting` | P5-14／17：原算法、模式与实际图 | 原独有依据：单未来operand真实timestamp，读取不重新fit；按冻结变更迁核，不声明已验 |
| `test_exact_python_output_uses_original_input_upper_bound_and_once_readonly_review` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：exact输出原输入上界及readonly review，原150=40+50+60；accept／reject／unavailable全保；按冻结变更迁核，不声明已验 |
| `test_resampled_table_method_members_follow_their_own_actual_metadata_qualification` | P5-14／17：原算法、模式与实际图 | 原独有依据：resample表各成员自身metadata资格；按冻结变更迁核，不声明已验 |
| `test_real_filtered_child_count_does_not_publish_its_private_predicate_as_scope` | P5-14／17：原算法、模式与实际图 | 原独有依据：真实filtered child count不把private predicate当scope公开；按冻结变更迁核，不声明已验 |
| `test_python_from_daily_child_uses_original_source_instants_not_bucket_midnight` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：daily子输入Python用原source时刻而非桶午夜；按冻结变更迁核，不声明已验 |
| `test_native_transform_method_is_actual_scoped_metadata_not_the_whole_parameter_json` | P5-14／17：原算法、模式与实际图 | 原独有依据：transform实际scoped方法，不dump整parameter JSON；按冻结变更迁核，不声明已验 |
| `test_transform_configuration_uses_real_field_origins_without_exposing_private_or_normalizing_labels` | P5-14／17：原算法、模式与实际图 | 原独有依据：真实字段origin、私有字段／归一化label不得泄露；按冻结变更迁核，不声明已验 |
| `test_transform_from_daily_child_keeps_original_clock_for_count_and_configuration` | P5-14／17：原算法、模式与实际图 | 原独有依据：daily子transform的count／config保原clock；按冻结变更迁核，不声明已验 |
| `test_actual_cross_and_self_merge_keys_keep_both_source_field_roles` | P5-14／17：原算法、模式与实际图 | 原独有依据：cross／self merge两父源key角色都保留；按冻结变更迁核，不声明已验 |
| `test_topn_actual_method_follows_formal_member_without_parameter_dump` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：TopN正式成员方法，非参数整包dump；按冻结变更迁核，不声明已验 |
| `test_topn_observation_uses_metadata_and_original_source_range` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：TopN metadata／原source窗及真实精度；按冻结变更迁核，不声明已验 |
| `test_original_cluster_and_cohort_method_members_follow_the_actual_formal_product` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：cluster／cohort原方法成员／实际正式产品；按冻结变更迁核，不声明已验 |
| `test_actual_time_series_and_factor_method_roles_preserve_results_without_private_scope_dump` | P5-14／17：原算法、模式与实际图 | 原独有依据：time_series／factor原角色与结果，不泄私有scope；按冻结变更迁核，不声明已验 |
| `test_funnel_actual_branch_and_original_operands_follow_formal_member` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：funnel实际branch／原operand，.33335／.5／.6667；按冻结变更迁核，不声明已验 |
| `test_ab_original_group_order_and_unit_footer_follow_actual_output_roles` | P5-14／17：原算法、模式与实际图 | 原独有依据：原group顺序／unit footer／21／5／-16；9数值例继续原_ab_test_result；按冻结变更迁核，不声明已验 |
| `test_group_source_calendar_days_keeps_its_own_field_endpoints_and_same_answer_details` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：group自然日自身字段端点与同AA details；按冻结变更迁核，不声明已验 |
| `test_derived_curve_members_bind_native_parent_positions_and_original_clock` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：native父位置／真实clock／重复索引，curve原3次生产；按冻结变更迁核，不声明已验 |
| `test_native_derived_publication_readers_keep_parent_instants_and_future_coordinates` | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：全部派生reader保父原时刻／未来坐标与真实成员，不移除方法族；按冻结变更迁核，不声明已验 |
| 修改文件 | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：立即删除的重复测试／夹具／职责；按冻结变更迁核，不声明已验 |
| tests/test_native_publication_statistics.py | P5-14／17：原算法、模式与实际图 | 原独有依据：不给已下沉9例再包tool→AA→cold；清原方法组合中仅为读数重复构建发布上下文；按冻结变更迁核，不声明已验 |
| tests/test_native_publication_transforms.py | P5-14／17：原算法、模式与实际图 | 原独有依据：删除聚合9方法／重采样9频率和别名的重复发布往返；合并core迁来的同规则组合，不复制route乘积；按冻结变更迁核，不声明已验 |
| tests/test_native_publication_time_series.py | P5-14／17：原算法、模式与实际图 | 原独有依据：36组时间序列／factor与forecast相同字段资格不重复终稿冷存；删除export_assistant_reply观察；按冻结变更迁核，不声明已验 |
| tests/test_native_publication_grouped_analysis.py、test_native_publication_products.py、test_publication_synthesis_curves.py／provenance.py／observation_bounds.py | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：合并同一method成员／字段／角色规则的旧包装和core迁入重复；不扩一套矩阵运行器。D30原32合法／18非法原句保持全部参数和逐句实际组合／一次局部裁决，d30_rule_hosts只预备两份不可变HostSnapshot（原幂律7点与独立确认七点.10）；各真实原许可→直授边界／curve只一次，独立Context与配置在返回前结束，不共享活许可／Loop／workspace；旧每句重做原相同拟合准备已删。原N11相同输入的第二次完整组合体删除，准确part／code／拒绝和原快照不变保一次；按冻结变更迁核，不声明已验 |
| tests/test_native_producer_admission.py、test_native_input_fields.py、test_execution_authorization.py | P5-15／16：直授与真实访问 | 原独有依据：不把全部参数／schema组合升级完整发布；去已退value_col／必要交付等内部协议夹具；不能裸调带守卫公开func冒纯函数；按冻结变更迁核，不声明已验 |
| tests/test_s5_renderer_compact.py、test_publication_runtime_chart_axes.py、test_chart_contract.py、test_artifact_publication_contracts.py及原图族 | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：删除为重复同一表／图字段规则而进行全发布及会话原导出→保留图／数据下载；不得仅凭图存在删真实artifact／HTML／PNG见证；按冻结变更迁核，不声明已验 |
| tests/test_publication_runtime_tabular_exports.py | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：删除无生产者绑定的手写trust准备（真实原输入／原导出→保留图／数据下载回执保留）；退出借会话原导出→保留图／数据下载读AA的步骤；JSON非文本／重复列名两个纯序列化拒绝留原_serialize_json_export；不为每类型例重复全宿主发布；按冻结变更迁核，不声明已验 |
| tests/test_publication_runtime_files.py、test_publication_runtime_storage.py | P5-27：外围退出，迁共享安全 | 原独有依据：删除KnowledgeDatabase／搜索／规则前置及会话原导出→保留图／数据下载观察；Python36共享机械组合不全走once-review；质量六例test_quality_diagnostic_exact_scope_unknown_and_unrounded_iqr直测data_understand._quality_result，test_type_advice_exact_rules_sample_scope_and_no_mutation及完整301记录test_type_advice_bounded_unique_sample_and_visible_values直测data_clean._type_suggestions_result；原str／rich及真实workspace不变迁test_type_advice_direct_text_and_registry_result_share_original_schema，正常HTTP、拒绝与源变仍保原族，独立oracle未改，等价待验；按冻结变更迁核，不声明已验 |
| tests/support/publication_runtime.py及test_native_business_contracts.PublicModel／run的全部消费者 | P5-21／22：真实假设、分轮与源版 | 原独有依据：PublicModel／run的无消费root_kind提示已删，同次固定正文由29／7调用者独立给terminal_content；hypothesis_delivery_lifecycle、request_business_owner、trusted_publication_runtime全迁，不影响原实际产品选择／许可。删除规则组合中的session保存／工具发现／schema重建／原许可→直授边界与完整发布编排复制；_NativeProductModel仅作为固定外部响应，不复制admission／确认／事务／封存运行器；按冻结变更迁核，不声明已验 |
| tests/support/component_drafts.py、publication_inputs.py、source_units.py、session_publication.py、synthesis_publication.py、execution_authorization.py | P5-15／16：直授与真实访问 | 原独有依据：删退休知识／规则／report字段、重复选产品／运行／保存和仅为完整链存在的固定作者；合并确实相同输入构造，不能迁生产策略到辅助；按冻结变更迁核，不声明已验 |
| tests/support/rendered_text.py、slice3_publication.py、reference_materials.py、sdk_roundtrip.py、sdk_metrics.py | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：report._markdown_to_html、原导出→保留图／数据下载观察代理和知识／规则服务fixture退出；Markdown字面／结构用现有测试辅助中的独立mistune解析（开发依赖），不调用prod Renderer产生expected；opt-in测量不默认铺全库；按冻结变更迁核，不声明已验 |
| tests/test_publication_runtime_session_cleaning_confirmation.py／conflict_recovery.py／delivery.py／question_reuse.py、test_shared_contract_normal_chains.py、test_native_business_contracts.py、test_s5_delivery_integrity.py、test_hypothesis_delivery_lifecycle.py、test_recommendation_delivery.py、test_n2_current_evidence.py、test_publication_runtime_tabular_catalogue.py、test_slice3_session_continuity.py | P5-21／22：真实假设、分轮与源版 | 原独有依据：删除相同业务oracle每次多格式report／原工作台→正文／证据投影及重复终稿构造；四个session族删除body.encode／decode自证与.md调试写者，原JSON原件、真实冷AA／reply／evidence及确认版本／86／96等断言不减；按core表承接独有链，不再建第二总正常链文件；按冻结变更迁核，不声明已验 |
| tests/test_knowledge_comprehensive.py、test_knowledge_database_initialization.py、test_knowledge_integration.py、test_knowledge_library.py、test_knowledge_models.py、test_knowledge_retrieval.py、test_knowledge_tools_phase1.py、test_knowledge_tools_phase15.py | P5-14／17：原算法、模式与实际图 | 原独有依据：整文件知识／规则产品测试随knowledge完整退出，删除专用fixture／导入／目录和索引初始化，不迁成新只读知识测试；按冻结变更迁核，不声明已验 |
| tests/test_knowledge_database.py | P5-23：真实原件与证据 | 原独有依据：两函数均属于已退KnowledgeDatabase（WAL／busy_timeout和completed_database_transaction原连接GC），随整文件删除；不为保节点引入替代DB／平台；按冻结变更迁核，不声明已验 |
| tests/test_retrieval_budget_phase2.py、test_retrieval_phase15.py、test_retrieval_phase2.py、test_mvp_memory_quality_real_data.py、test_mvp_retrieval_budget_real_data.py、test_evidence_auto_index.py | P5-23：真实原件与证据 | 原独有依据：整文件检索预算／索引／记忆候选测试退役，不保保存时索引或空查询API；按冻结变更迁核，不声明已验 |
| tests/test_evidence_store.py | P5-23：真实原件与证据 | 原独有依据：删除索引／重建／搜索／DB字节／搜索limit等专属函数；content_ref路径／session校验、原件消失、旧标签／word无修订权、真实named_delta压缩后card／scope／revision等独有断言先迁后删源文件；按冻结变更迁核，不声明已验 |
| tests/test_evidence_kinds.py | P5-23：真实原件与证据 | 原独有依据：两函数test_index_session_keeps_tool_records_and_original_correction_text_without_revision_authority、test_index_words_and_role_cannot_create_a_named_revision的索引包装删除，先迁原核心断言后删文件；按冻结变更迁核，不声明已验 |
| tests/test_web_management.py、test_web_management_comprehensive.py、test_web_management_search_phase15.py | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：管理查询／重建／搜索路由专属测试整文件退出；退休精确路由不成功由现有test_global_capabilities或test_web_overhaul一处核路由表，不给每条路由新建全套负例；按冻结变更迁核，不声明已验 |
| tests/test_web_management_ui_phase15.py | P5-23：真实原件与证据 | 原独有依据：test_reference_ui_retains_read_search_and_evidence_index退休；test_management_ui_keeps_chinese_utf8_text的共享断言迁test_web_local_vendor_assets.py／test_web_overhaul.py后删源文件；按冻结变更迁核，不声明已验 |
| tests/test_export_conversation.py | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：支持格式／converter／报告title与appendix等纯原导出→保留图／数据下载函数退役。test_removed_report_route_has_no_compatibility_endpoint的路由退出断言并入现有Web能力例一处，随后删除源文件；按冻结变更迁核，不声明已验 |
| tests/test_export_projection_roundtrip.py | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：public_history_and_both_export_scopes中的两原导出→保留图／数据下载scope退出，其确认／图／正式身份断言迁既有公开history测试；repeated_owned_chart_links的原导出→保留图／数据下载包装退，完整重复链接／值／字节迁artifact_publication_contracts；按冻结变更迁核，不声明已验 |
| tests/test_n2c_same_question_export.py | P5-24／26／28：正常链／契约／独立内容 | 原独有依据：去原导出→保留图／数据下载工具／标题／文件生成专属expect和fixture，完整同题分析程序迁test_native_business_contracts.py／test_n2_current_contract_journeys.py对应现有例，随后删源文件；按冻结变更迁核，不声明已验 |
| tests/test_multifile_workbench_view.py、test_web_workbench_action_board.py | P5-25／27：正文／证据可见，退休载体 | 原独有依据：纯workbench/trust投影／bounded列表函数退出，文件删除；共享当前scope与原产品身份正反迁现有test_web_bounded_auxiliary.py／test_n2_current_evidence.py；按冻结变更迁核，不声明已验 |
| tests/test_trust_view.py、test_slice6_workbench_minimal.py | P5-21／22：真实假设、分轮与源版 | 原独有依据：empty trust、六条／total展开、抽屉和仅侧栏布局断言退休；其余旧验证指纹、source替换、hypothesis stale、readable basis、guidance owner／review先迁后删文件；按冻结变更迁核，不声明已验 |
| tests/test_web_workbench_parity.py（已删） | P5-25／27：正文／证据可见，退休载体 | 原独有依据：共享断言已迁test_global_capabilities.py::test_web_capabilities_describe_cli_parity_and_local_mode及test_web_overhaul.py::test_web_analysis_state_endpoint_and_reset；原工作台→正文／证据观察退出，行为待验；按冻结变更迁核，不声明已验 |
| tests/test_global_capabilities.py、test_project_intent_context.py、test_single_review_v8.py、test_migration.py、test_s5_functional_contract.py；六个test_scoped_workspace_{agent_loop,context_identity,dataset_access,dispatch,refresh,resolution}.py | P5-27：外围退出，迁共享安全 | 原独有依据：删除规则／knowledge／retrieval专属设置／monkeypatch／空规则协议；不用全文件删除解决混合测试；按冻结变更迁核，不声明已验 |
| scripts/testing/run_p7_browser_rehearsal.py、运行说明／skills/materials及上列测试实际脚本消费者 | P5-27：外围退出，迁共享安全 | 原独有依据：清会话export／trust／knowledge引用、退休作者和旧UI导航；不建兼容脚本、第二浏览器演练／runner；按冻结变更迁核，不声明已验 |

## 附录 B 测试系统及配套消费者的具体迁移

本附录把原§7.2.4／12—21及P5-14—28细化到实际对象，不增加原96项、模型层、作者字段或新测试平台。基线e7ab24ba＋原17项dirty；本轮仅文档，以下均待实施／验证。完整静态调用位置见[消费者原件](../../../artifacts/frozen-contract-doc-update-20261128/testing-system-review/static-consumers.json)和[持久化调用原件](../../../artifacts/frozen-contract-doc-update-20261128/testing-system-review/persistence-consumers.json)，动态调用实施时继续反查；不以静态文件数代完整闭合。

### B.1 删除辅助拥有的生产执行副本（P1-13，P5-15／16／24／28）

删除tests/support/publication_runtime.py::native_tool_receipt的direct／Registry分支中_input_preparation_transaction→admit_native_call→暂停／bind_turn_owner→执行→ToolResult正规化→_record_turn_tool_result→finish及自有异常结算。必要共同责任归现有AgentLoop._invoke_tool／_invoke_tool_prepared及Registry真实入口；无新Coordinator、执行框架或模型route参数。

保独立原输入、真实direct注册func／Registry.execute／automatic入口差异、hook／worker／timeout／预算／参数及故障时点，薄辅助只选入口并观察实际回执／data／ToolResult／原生返回。旧许可字段和强制业务登记不保空兼容参数，存活调用消费同一真实执行流程。

| 实际生产／辅助消费者 | 同包动作 | 独有见证及退出条件 |
| --- | --- | --- |
| Loop._invoke_tool／_invoke_tool_prepared／_record_turn_tool_result，Registry.execute／native_entry | 共同准入／输入事务／一次执行／回执由生产属主承担，内部入口选择不进入模型schema | 缺frame、错实际参数、hook前拒绝、worker内变化、取消／未知在途及一次效果仍到真实边界 |
| publication_runtime.kernel_request_frame／kernel_response／native_method_result／native_method_call／native_operation_request | 只保组件输入或正常入口选择；删除C14作者、默认发现激活／义务登记等旧前置 | 组件scope不冒自然模型，正常链实际读源／执行／留证；direct不暗改成Registry |
| publication_inputs.load_original_input／interpret_original_frames／input_original_result | 转唯一实际调用及真实上传票据，原CSV／query／params保 | 完整字段／源版／SQL参数／输入失败及namespace原例仍可检出 |
| publication_records._planning_invoke／_evidence_record_invoke／_analysis_summary_invoke | 退出无独有用途业务登记；证据注解／摘要只读或真实保存归现有属主 | 研究备注不变事实，sample_size=0不丢，保存失败保原件 |
| hypothesis_cases.register_amount_candidates／publish_original_candidate，slice3_publication._p1_original_call | 迁真实工具与同次审核，不预填义务完成或另记回执 | 完整命题、双向证据、两顺序反例、换版／未执行区分检验保 |
| workspace_scope.authorize_scope与probe helpers；execution_authorization辅助 | 独立授权作者／参数合同随A01删除，真实组件读域刺激留在实际scope属主 | 跨会话／工作区／坏票据／错源版负例保，不用unknown tool／任意早错签安全通过 |
| scripts/testing/offline_tool_surface_smoke._tool | 继续真实动态Registry／隔离subprocess；删除绕过主属主的准备与回执副本 | 活工具全模式有实际入口，退休工具不恢复占位 |

四薄入口当前静态覆盖153个文件；native_tool_receipt有593处／121文件。调用文件原地迁存活职责，不以153为新搬迁指标。必要原反例在test_execution_authorization、test_native_input_fields、test_s5_request_tool_contract、test_confirmation_runtime、test_atomic_receipt_replacement等现有族保；C14专属期待退出，当前真实读取／一次效果／故障断言迁活属主。

### B.2 读写解耦及全部保存消费者（P1-06／13，P4-08／10—14，P5-11／16／20／24）

删除snapshot_for_turn默认_auto_save及_save控制参数，Loop._auto_save的全可读数据persist_dataset／回读及仅为此存在的persist_workspace；不把数据写入移到读取helper。数据／namespace归commit_ingestion及实际派生事务，消息／控制状态按实际变更保存，正式AA归commit_accepted_answer。

| 具体消费者 | 迁移与保留 |
| --- | --- |
| Loop._prepare_analysis_turn、run_turn、run_turn_structured、_resume_turn_impl、_prepare_confirmation_resume、_process_tool_calls、_run_events | 原13处_auto_save调用逐个区分消息／运行恢复状态及数据变化，不全删；停止反复序列化无变化数据，预算／卡／终态准确持久 |
| repl.run_repl.cmd_project两处；AgentManager._create_locked；chat._feed_events.finish.settle | 空namespace只在真实创建时保存一次，切换与冷恢复仍核真实Context；未就绪不补造空目录证明 |
| runtime.retain_verified_results；snapshots.snapshot_for_turn | 前者按当前草稿／原件和必要状态保存；后者纯读，不靠观察触发写入 |
| source_units.source_unit_disclosures／changed_original_data／unit_request | 删读取前_auto_save和全部数据重写；external_source_write／persist_original_data仍写实际新数据；新版本不被旧RAM覆盖 |
| native_publication_cases._s1_register、component_drafts.component_snapshot、plan_inputs.component_record | 删重复persist／save_meta／整套_auto_save，退出义务登记和_save转传；真实输入由原写者保存 |
| runtime._commit／turns._prepare_terminal_draft及component_snapshot的snapshot_for_turn(_save=...) | 删除退休参数／旧作者接线，存活读取消费纯快照；不留转发壳 |
| test_hypothesis_delivery_lifecycle、test_n2_current_evidence、test_recommendation_delivery、test_slice3_publication、test_trusted_publication_runtime的9处显式_save调用（含上述生产／support） | 原故障位置及准确输入保，去掉写入控制参数；缺／坏原件仍拒，不能任意异常算测试通过 |
| config.sessions_resolved等路径getter及其真正创建／写入属主 | 路径取得不隐式mkdir；首次会话／数据／文件创建位置负责建目录，配置切换／相对路径／冷读仍可用，不恢复项目规则服务 |

本轮AST共定位77处_auto_save调用／44文件，其中生产19处／6文件；其余全部实际位置在持久化原件，不按同名机械删除。原test_atomic_receipt_replacement的独立新写者、test_artifact_publication_contracts的派生持久化／idle保存、test_session_restore_boundaries、test_streaming_context_cleanup及AA保存故障族继续核。草稿提前可见不取消正式保存前后的准确状态；业务历史事务倒回退出不取消真实加载／提交事务。

### B.3 观察器一次解析与同段结果读取（P3-08，P4-10—13，P5-20／24／25／28）

rendered_text._read作为一次显式解析入口；visible_text／table_rows／has_pair／has_number／has_numeric_literal／has_record／has_matrix_cell只消费已解析对象。删查询内再解析及“传字符串仍自动读”的兼容分支；span_text仍核原正文准确跨度。386处／48个文件按静态原件全部切换，不只改365点代表。每个答案／不同跨度分别解析，不设全局会话缓存、不用parser结果代浏览器。

生产读取只复用同次不可变原件的解码、摘要、目录和方法上下文；HostSnapshot公开副本隔离、revision变化及真实权限／来源／确认变化仍核。answer_source已有_encoded_view／method缓存不重建一套；补未闭合的实际消费者和成本。组表全部作用成员的方法路径与紧凑trace迁同一正文，partial缺口不能改complete。原全矩阵／365点／准确旧答／换参／坏SHA及同长度同mtime篡改反例保。

### B.4 五处整链包装与分层矩阵（P5-14／17／20／24／28）

| 当前调用test的位置 | 同包替换 | 保留能力／独有断言 |
| --- | --- | --- |
| test_n2_review_readiness:83→test_n2_publication_simplification:513 | 原M01／02／03同一次真实请求顺便观察字段，删readiness整链包装 | 公共模型帧、合法Markdown／审核、退休作者字段不再供应；不得靠再次执行原链只证明字段名 |
| test_n2_multiturn_context:359→本文件:292 | 独有anchor原话变体合并参数，不调用test函数 | 三种指代缺省、准确旧答／非latest／零重算；旧quote_source等作者必填期待退休 |
| test_publication_runtime_time_synthesis:217→本文件:100 | 在一次正常执行后继续快照／重启观察，不另跑同样基线 | baseline／save_only／no_save，完整aligned_data、父源版、观测零与未观测null |
| test_scripted_current_review:288→本文件:109 | 合并with_native／proposed_program_effect／effect_only与省略旧锚点的原话变体 | 原生数值与程序效果区分、无旧机械锚点也准确承接；自由数字硬票据／宿主义务保证退出 |
| test_slice3_session_continuity:793→本文件:33 | 旧数据只读与当前真实skip各取一次必要小链观察，不让测试调用测试 | 准确旧历史不变、旧卡不执行、当前skip不授权及一次恢复 |

C06已有3条独立业务链、F1已有product×3成本与两源版的数值／血缘矩阵，不再“重新拆出”或恢复旧计算步骤。方法全模式／oracle在原工具核，真实入口／hook／worker差异在所属边界，跨职责正常链保代表及独有尾链。不得把所有参数×路由×生命周期机械相乘，也不得将真正不同的数值／范围／并发条件当重复删掉。

### B.5 固定作者、审核回包与SDK适配（P1-09—13，P4-01—07／11，P5-15／24／26／28）

| 具体文件／入口 | 必须删除或替换 | 必须保留／完成判据 |
| --- | --- | --- |
| tests/support/execution_authorization及所有is_authorization_request／authorization_response消费者 | submit_authorization、all／files补票作者、C14参数／成员／自然语言策略合同整链退出 | 宿主真实上传／历史票据正例，跨会话／源版／路径边界；新请求实际无独立授权调用 |
| publication_runtime.AppClient／_NativeProductModel／NativeRewriteModel／原终稿构造，m05_transport，rewrite_author，n2_browser_author | 旧submit_answer／content目的／runs／repair_of／任意槽及义务登记适配退出；普通Markdown直接结束 | 固定作者可构造普通正文／产品位置／可选值和六种派生；公开结果及独立输入是唯一可用事实，不读私有Loop生成预期 |
| component_drafts、canonical_plan、plan_inputs、publication_inputs／records、source_units、slice3_publication、synthesis_publication、chart_publication | 按实际保留用途迁真实组件／产品，不用旧计划和业务义务给正常入口补前置；无消费者的旧辅助立即删除 | 全方法独立数值、源版／身份、条件行动与故障不丢；组件fixture不是自然模型见证 |
| audit_return.document／bind／sdk_response，review_contract_author.segment_verdict | 正例构造器只格式化显式裁决；不作为非法模型返回清洗器；旧历史协议数据不执行兼容裁决 | 缺command、额外根字段、重复键、错slot／身份／组合的负例以原SDK字节进入一次审核；M06非法回包不被辅助修好 |
| sdk_roundtrip.observe_roundtrips／assert_valid_roundtrips，publication_runtime.decode_review_request，review_observation | 不再要求主作者终稿工具，保实际文本／分片／响应与审核对应；删依赖旧作者schema的观察期待 | Unicode／工具参数分片、JSON审核与普通Markdown主作者区分；观察不拦截或修补故意坏返回 |
| tests/conftest.record_sdk_frame_metrics中ADAPT_AUTHORS及measure_sdk_frames | 删测量时改AgentLoop.__setattr__和从test文件注入transport；要测SDK的场景显式注入现有LLMClient固定transport | SDK字段／响应由真实客户端装配和解码；测量只记录转发，未启用不改变作者／执行路径 |
| shared fixture／固定作者从tests.test_*导入 | 随真实属主变化将实际共享定义归现有support；删除旧test转发与退休作者，不要求所有1501条导入搬家 | 不新增“通用场景运行器”实现另一套Loop；原独立fixture输入与正常入口仍可用 |

独立数值质量工具和正确语义反例保在测量／验收位置，不接回生产数量门。不新建作者兼容层、第二审核或专用修复器。

### B.6 历史实验、代码身份与测量脚本（P1-06，P5-13／15／19／24／26／28）

- test_execution_code_fingerprint._owners执行历史原件／另载authorization／追闭包的旧合同和旧性能期待退出，不为其保C14符号。真实func／declare／input_fields改变、原件字节／实际参数漂移的活边界测试由Registry／执行属主保；内部布局和业务保障分开，不按“私有函数”批删。
- test_publication_runtime_chart_artifact_writes::test_chart_display_title_never_becomes_file_path的original_preimage AST exec／tmp依赖／缺件skip比较分支退出当前collection。恶意标题／路径隔离、真实当前生产者和失败／并发文件manifest反例保，原源码和历史收据作为数据不删除。
- test_n2_publication_simplification等源码无旧名字断言只证退出接线，配真实可达正负；不以静态字段表代正常交付，也不为保旧私有名字增加壳。
- tests/support/sdk_metrics.measured_native_calls与_profile_native_threads、measure_sdk_frames.SCENARIOS、src退休符号引用同包更新；未启用不观察，保现有明确单次profile／计数互斥和恢复钩子，不扩默认全库全线程跟踪。
- 当前conftest的离线禁Provider保；容量／预算专门场景显式覆写真实请求边界，不能借全局大容量签实际Provider。C04只测可填写／保存／重开／真实传参，不做档位时延对照。

历史原件不执行为当前资格，独有攻击／故障输入不丢；profiled wall与正常吞吐分开。对相同完整输出给真正读取／序列化／发布／回执和模型调用次数，不能以静态行数或删节点比例保证收益。

### B.7 runner、工具目录与全库口径（P5-10／13／14／24／26—28）

保run_regression／RegressionEvidence单一正常入口、Provider默认禁止、独立运行目录／隔离变量、原生node集合、setup／call／teardown、逐错原栈／脱敏、Junit／唯一result及外层进程闭合。不同用途的记录不按表示种类删除，不重造结果汇总／审批系统。180／77是追溯，不强制日常逐条跑完整链。

同包迁QUICK_TESTS／SLOW_TESTS、measure_sdk_frames.SCENARIOS、offline_tool_surface_smoke、tests/support/tool_surface_manifest.json、dependency_preflight与EVIDENCE_ENVIRONMENT_NAMES的活用途；退休产品专属selectors／变量／依赖／环境隔离和文件路径无活消费者后删除。全量实际收集并执行全部保留tests，不用ignore／skip／xfail或夜间降级保失效库，不用静态377文件或历史9880nodes当当前collection。

算法独立全组合、入口差异、故障与正式跨职责链分工，已合格无新反证不重复跑完整集合；新反证／变化修所属职责后按同候选完整出口验证。不把旧P5重构误做“每删除一项就两层全跑”。

### B.8 HTTP、真实批与浏览器脚本（P1-06／08／15，P4-01—15，P5-17／20／24／25／28）

| 配套文件／入口 | 具体迁移及仍保能力 |
| --- | --- |
| run_p08_http_matrix._check_turn_publication／_dependency_problem等 | 不从source_snapshot.requirements／requirement_outcomes反推业务分母；原问／CSV／实际执行和独立oracle核计算完整性。缺对象不靠“请上传／下一步”词数或准入拒绝证明，保HTTP终态／AA／body一致及完整真实依赖 |
| run_p7_browser_rehearsal.MatrixModel／P4_REQUESTS／旧注册作者 | 删C14及submit_answer、purpose／proof／业务登记路径，主作者／审核／压缩按真实用途注入现有固定transport；脚本不读产品私有状态自动构造黄金数值，不变另一套生产流程 |
| run_p08_real_matrix、p08_real_matrix_contract.json、p08_scenario_audit | 原13CSV／20问题／3卡和原顺序／oracle／真实前置保持；当前合同／候选配置／数据根／代码与实际测试输入精确冻结，另一所有者无关讨论稿变化不当代码漂移。诊断／恢复／环境混杂分别记，不能把23观察当23原问 |
| 原HTTP driver＋Browser／JSON收据＋封存 | 真实主／审核／压缩及工具计数、唯一终态、pending／超时闭合、实际卡和准确回复保；评估错参及0耗时纠正而不抹旧记录，不为补验证自动重放原题 |
| p08_scenario_audit及golden／multifile／real_data质量入口 | 独立数值、方法与完整性、M05常量列语义升级、悬空标签及完整AND反例保；字面相似／关键词／平均软分不代语义，不新增生产judge或放宽原数值 |

脚本尚未改、旧批仅证其实际范围；固定浏览器模型不签自然语义。真实Provider／judge／远端MCP和部署仍按各自已有政策与当批授权，当前不启动。

早期七轮的选择器是B.8的必要接线：当前_frozen_matrix_contract按每场景前n问裁剪，须在原launcher／HTTP driver内支持显式原题序号／会话组／依赖映射，保原prompt SHA、before_prompt上传、confirmations和后动作。特别是EP-07为无前置依赖的原M06第3问，新会话只上传M06-promo.csv；不能裁成原第1问、错拿第2题卡回复，或隐式多跑前两问。原题号与EP号同时入既有记录。所选输入、总预算和SHA预检不匹配即拒绝；不另建七轮执行器，当前规格尚非可直接传给旧diagnostic_turns的配置。

### B.9 Web／CLI／配置／准确旧结果的配套闭合（P1-03／06／08／15，P4-03／08—15，P5-11／20／24／25／28）

| 新目标或保留能力 | 必须同时迁的消费者与具名断言 |
| --- | --- |
| 草稿正文／普通Markdown | Loop StreamTextDelta→SSE→前端Markdown／图组件、SDK／CLI及保存读取；声明隐藏、分片引用缓冲、产品占位、草稿替换，不把no text_delta旧期待当目标。草稿可泄露风险按批准保证变化，正式保存／唯一终态仍核 |
| 运行中输入、暂停／取消／恢复 | chat API／输入UI／RunStates／Loop队列与安全边界、确认存储／Web卡和CLI回复、迟到工具回执；重复／冷恢复不新预算、不重执行、原卡和准确回复保 |
| 会话分支 | history／session／回退UI／重发、agent_manager重开、确认和来源目录；离开分支旧AA原字节可读，当前分支不复活旧卡、不回滚工具副作用，实际加载／提交事务保 |
| 乙四类显示配置与必要说明 | 作者同次有限显示→原审核→Renderer／表格／chart_text→AA／图文件→Web／冷读／实际PNG／HTML下载；旧值／源版不变，独立文件必要说明不跨文件去重，装饰可删但有信息表头保 |
| 准确旧答／标量与已存派生 | answer_source／accepted_answers／continuation_view／read_file、history／Web证据／SDK作者／实际图数据读取；目录／分页准确，零分析重算、不填当前值、不因作者无rewrite_of拒绝；旧未支持通用表达式原结果作为数据读回 |
| 完整方法／证据／假设／建议 | 原生产者／回执／产品→Service／原审核→紧凑trace→answer_source→public_messages／Web证据／文件，组表作用成员方法路径、双向证据／完整命题／局部失效／条件AND保；无前序不造正例 |
| C04推理强度 | config／持久化键、GET/POST config白名单、LLMClient创建／请求适配、agent_manager／主审核压缩归属、app.js弹窗／index.html输入、CLI／冷重开、固定SDK观察和说明；合法／未填／非法／不支持状态明确，脱敏请求实值一致、不默认降档、不改变在途帧 |
| 外围删除残余 | Registry／tool_surface／SDK／脚本selectors／CLI帮助／前端菜单与页、依赖／环境／文档／持久读者一起切。已删knowledge／workbench等模块不重建；真实图数据下载、静态方法、最小空间、计算证据和准确历史的共享断言先迁 |

所有这些消费者属于同一包，不将“生产改了、测试／浏览器作者后续再迁”作为出口。原M03六图／压缩／下载、M04旧版→新版、M05六种表达、M06三卡／复用／换版必须真有前序；未到达具名保留，不造替代fixture。

### B.10 本附录的完成判据（原P5-12—28，无新增阶段）

1. 重复编排、读时写、查询内重解析、整链观察包装、旧作者／证明和历史执行分支实际退出；无兼容壳、退休名字或测试专用旧路径。
2. 正常／direct／Registry／worker／失败／确认／冷热／Web／CLI／文件实际消费者和本轮静态位置核全，原业务／算法／方法／输入／反例和批准保证变化具名可追溯；不要求保每个旧node或私有函数身份。
3. 采用独立oracle核保留内容、配置传参及内容语义；固定回包／类型合法／产品存在不能签自然质量。M05无据升级及M06非法审核回包不能被测试构造器洗掉。
4. 同等原输入、完整输出和配置观察实际执行／读取／解析／保存／回执／模型调用及首次有用结果。p91是历史参照，未实际测新候选前不承诺比例或硬SLO。
5. 验证顺序、冻结身份与原最终两次自然矩阵仍按§5。无代码修改／测试／Provider调用由本轮文档触发；原未验项继续归当前唯一计划。

## 附录 C p91原169个失败逐项处置

来源：原tmp/r/p91/events.jsonl和逐错栈；[逐项观察／原SHA](../../../artifacts/frozen-contract-doc-update-20261128/document-review-corrections/p91-failure-observations.json)只作证据，处置归本表。169个不同node均保历史failed，本轮无PASS；共根因须证据成立，缺件／未知根因／原17项WIP未验分开，不把全部失败算夹具或退休。

原批9880收集、2765完成（2593通过／169失败／3跳过）、1项中断、7114未开始，没有完整pytest／OS通过终态。169不含未开始项，不能把未到达算通过或已删除。同类动作复用原任务，不要求保旧node身份；数值／业务／源／故障独有见证须到真实边界。当前均为具名处置、未重跑。

| 序 | 原失败node | 实际首偏离（截取） | 分类 | 原任务／具体处置 |
| --- | --- | --- | --- | --- |
| 1 | `tests/test_analysis_quality_guard_scope.py::test_current_hypothesis_view_excludes_prior_business_ids` | AssertionError: Use changed_original_data for a subsequent source version | 夹具前置限制；业务保留 | P3-10／P5-21／24：改用真实换版写者，不在既有source上用首次写入helper；保当前假设不串旧业务，按新版正常入口验证。 |
| 2 | `tests/test_analysis_state_v2.py::test_retired_state_is_preserved_as_exact_original_without_reactivating_fields[False]` | AttributeError: 'NoneType' object has no attribute 'phase' | 状态／观察边界需区分 | P1-06／P4-14／P5-20／24：None.phase例核真实refresh后idle与原件不变；目录exists例改观察原路径，getter纯化归B.2；保坏身份零写入。 |
| 3 | `tests/test_analysis_state_v2.py::test_retired_state_is_preserved_as_exact_original_without_reactivating_fields[True]` | AttributeError: 'NoneType' object has no attribute 'phase' | 状态／观察边界需区分 | P1-06／P4-14／P5-20／24：None.phase例核真实refresh后idle与原件不变；目录exists例改观察原路径，getter纯化归B.2；保坏身份零写入。 |
| 4 | `tests/test_analysis_state_v2.py::test_analysis_state_identity_cannot_escape_the_owning_root[../other]` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_analysis_state_identity_c0/sessions').exists | 状态／观察边界需区分 | P1-06／P4-14／P5-20／24：None.phase例核真实refresh后idle与原件不变；目录exists例改观察原路径，getter纯化归B.2；保坏身份零写入。 |
| 5 | `tests/test_analysis_state_v2.py::test_analysis_state_identity_cannot_escape_the_owning_root[..]` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_analysis_state_identity_c1/sessions').exists | 状态／观察边界需区分 | P1-06／P4-14／P5-20／24：None.phase例核真实refresh后idle与原件不变；目录exists例改观察原路径，getter纯化归B.2；保坏身份零写入。 |
| 6 | `tests/test_analysis_state_v2.py::test_analysis_state_identity_cannot_escape_the_owning_root[a/b]` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_analysis_state_identity_c2/sessions').exists | 状态／观察边界需区分 | P1-06／P4-14／P5-20／24：None.phase例核真实refresh后idle与原件不变；目录exists例改观察原路径，getter纯化归B.2；保坏身份零写入。 |
| 7 | `tests/test_analysis_state_v2.py::test_analysis_state_identity_cannot_escape_the_owning_root[a\\b]` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_analysis_state_identity_c3/sessions').exists | 状态／观察边界需区分 | P1-06／P4-14／P5-20／24：None.phase例核真实refresh后idle与原件不变；目录exists例改观察原路径，getter纯化归B.2；保坏身份零写入。 |
| 8 | `tests/test_analysis_state_v2.py::test_analysis_state_identity_cannot_escape_the_owning_root[D:foreign]` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_analysis_state_identity_c4/sessions').exists | 状态／观察边界需区分 | P1-06／P4-14／P5-20／24：None.phase例核真实refresh后idle与原件不变；目录exists例改观察原路径，getter纯化归B.2；保坏身份零写入。 |
| 9 | `tests/test_answer_numeric_consistency.py::test_ac22_bound_product_rejects_tenfold_display_and_accepts_integer_rounding` | KeyError: 'necessary_deliveries' | 退休字段夹具依赖；数值保留 | P4-04／P5-14／26／28：退出necessary_deliveries与全数字证明期待，保22400×.051和×.01417的独立真值／量级反例及可选标量正确性。 |
| 10 | `tests/test_answer_numeric_consistency.py::test_ac23_small_rate_product_rejects_3200_and_accepts_317` | KeyError: 'necessary_deliveries' | 退休字段夹具依赖；数值保留 | P4-04／P5-14／26／28：退出necessary_deliveries与全数字证明期待，保22400×.051和×.01417的独立真值／量级反例及可选标量正确性。 |
| 11 | `tests/test_answer_publication_contract.py::test_ac05_artifact_write_failure_does_not_commit_packet` | OSError: disk full | 抛错／返回值观察失配；故障保证保留 | P4-08／P5-24：当前WIP改核具名OSError；仍核原故障时点、AA／历史／文件不半提交，不以任意异常签故障通过。 |
| 12 | `tests/test_answer_publication_contract.py::test_ac05_session_save_failure_rolls_back_public_reply_and_packet` | OSError: save failed | 抛错／返回值观察失配；故障保证保留 | P4-08／P5-24：当前WIP改核具名OSError；仍核原故障时点、AA／历史／文件不半提交，不以任意异常签故障通过。 |
| 13 | `tests/test_answer_publication_contract.py::test_ac10_fact_groups_remain_whole_and_naturally_ordered` | TypeError: 'NoneType' object is not subscriptable | 未形成AA后解引用；首偏离待核 | P3-08／P4-01／P5-24：从实际加载／终稿／审核／提交找首偏离；保完整事实组与自然顺序，不给None造成功AA。 |
| 14 | `tests/test_architecture_request_lifecycle.py::test_evidence_nested_parameter_errors_precede_missing_receipts` | AssertionError: assert {('record_json',)} == {('record_jso...'tool_calls')} /  / Extra items in the left set: | 结构／校验层失配待核 | P2-01／P3-02／P5-23／24：核record_json公开类型和实际错误位置，坏嵌套未写状态；不为旧path字符串保退休封装，不删证据备注真实输入边界。 |
| 15 | `tests/test_chart_semantics.py::test_high_cardinality_numeric_identifier_bar_is_rejected_without_artifacts` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_high_cardinality_numeric_0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 16 | `tests/test_chart_semantics.py::test_high_cardinality_text_bar_is_rejected_without_artifacts` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_high_cardinality_text_bar0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 17 | `tests/test_chart_semantics.py::test_low_cardinality_numeric_identifier_bar_uses_category_axis` | assert 'Chart saved:' in '{"error": "Numeric coordinates cannot preserve their original integer values in the renderer; use exact categorical l...ent verified values as a table."}], "phase": "execution", "fault… | 合法category轴被拒的生产缺陷；WIP未验 | P4-03／P5-17／24：visualization已有5行category轴WIP；保原整数标签和值、实际HTML／PNG及正常入口，不改成错误正例。 |
| 18 | `tests/test_chart_semantics.py::test_measure_vs_measure_bar_is_rejected_without_artifacts` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_measure_vs_measure_bar_is0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 19 | `tests/test_chart_semantics.py::test_mostly_non_numeric_measure_is_rejected` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_mostly_non_numeric_measur0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 20 | `tests/test_chart_semantics.py::test_duplicate_bar_categories_require_explicit_aggregation` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_duplicate_bar_categories_0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 21 | `tests/test_chart_semantics.py::test_duplicate_date_line_requires_explicit_aggregation` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_duplicate_date_line_requi0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 22 | `tests/test_chart_semantics.py::test_divergent_multi_metric_bar_requires_explicit_scale_mode` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_divergent_multi_metric_ba0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 23 | `tests/test_chart_semantics.py::test_stacked_bar_duplicate_groups_require_explicit_aggregation` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_stacked_bar_duplicate_gro0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 24 | `tests/test_chart_semantics.py::test_line_rejects_high_cardinality_unordered_category_axis` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_line_rejects_high_cardina0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 25 | `tests/test_chart_semantics.py::test_scatter_rejects_mostly_non_numeric_axis` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_scatter_rejects_mostly_no0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 26 | `tests/test_chart_semantics.py::test_histogram_rejects_numeric_identifier` | json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0) | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 27 | `tests/test_chart_semantics.py::test_histogram_rejects_mostly_non_numeric_values` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_histogram_rejects_mostly_0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 28 | `tests/test_chart_semantics.py::test_histogram_without_numeric_columns_is_rejected_before_save` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_histogram_without_numeric0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 29 | `tests/test_chart_semantics.py::test_pie_rejects_negative_measure` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_pie_rejects_negative_meas0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 30 | `tests/test_chart_semantics.py::test_pie_rejects_high_cardinality_instead_of_silent_top_ten` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_pie_rejects_high_cardinal0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 31 | `tests/test_chart_semantics.py::test_empty_chart_spec_is_rejected_before_save` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_empty_chart_spec_is_rejec0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 32 | `tests/test_chart_semantics.py::test_constant_heatmap_is_rejected_before_save` | AssertionError: assert not True / +  where True = exists() / +    where exists = WindowsPath('D:/Project/Daily/data-agent/tmp/r/p91/5e0e5534/test_constant_heatmap_is_rejec0/sessions/native_contract/charts').exi… | 目录存在不等于新增图；观察器过时 | P4-03／P5-17／24：改比较真实图文件／manifest前后及写调用，不能断言charts目录不存在；保此原非法参数／语义拒绝及零新增图。 |
| 33 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[same-direct]` | AssertionError: assert 'turn_a1acd73...88539f0d74b01' == 'msg_54f04ab0...cee9f8472d49c' /  / - msg_54f04ab0551649dea75cee9f8472d49c | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 34 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[same-registry]` | AssertionError: assert 'turn_5476900...3bc808605198b' == 'msg_71aa6ebf...5646c69519a33' /  / - msg_71aa6ebfbf3945129ae5646c69519a33 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 35 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[same-automatic]` | AssertionError: assert 'turn_45c7e64...2d0b2aeea9eed' == 'msg_8e81e432...ae91f01f95a44' /  / - msg_8e81e432bad04cfd9f4ae91f01f95a44 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 36 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[unrelated-direct]` | AssertionError: assert 'turn_06b7ba8...5b61ad0098d95' == 'msg_2650ebc7...d3b0e4062d3dd' /  / - msg_2650ebc7b9704e4289bd3b0e4062d3dd | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 37 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[unrelated-registry]` | AssertionError: assert 'turn_dc4eb65...4a63755d2d252' == 'msg_71b2f915...f7eb9dd70cca0' /  / - msg_71b2f9159f1d4c1a953f7eb9dd70cca0 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 38 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[unrelated-automatic]` | AssertionError: assert 'turn_b6a8aa2...6d9750981a357' == 'msg_7d576a5e...980ac1a2fe57e' /  / - msg_7d576a5e008747fea82980ac1a2fe57e | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 39 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[changed_source-direct]` | AssertionError: assert 'turn_fda3662...49fff3c465b09' == 'msg_640b5056...ff375f79e7bf5' /  / - msg_640b5056928c42d09a9ff375f79e7bf5 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 40 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[changed_source-registry]` | AssertionError: assert 'turn_8ae32ec...6f5198ca29200' == 'msg_b2a4f992...bacdafe4ab58d' /  / - msg_b2a4f99240514f06978bacdafe4ab58d | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 41 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[changed_source-automatic]` | AssertionError: assert 'turn_6b34f73...8e37d2007a290' == 'msg_b71576cf...828c7410dde5d' /  / - msg_b71576cf71cf4a99b18828c7410dde5d | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 42 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[wrong_permission-direct]` | AssertionError: assert 'turn_e0de345...ca1d60f5e6509' == 'msg_8e2893fb...2004e94379dac' /  / - msg_8e2893fb9a4c432baad2004e94379dac | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 43 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[wrong_permission-registry]` | AssertionError: assert 'turn_8f750ff...e6a579eed8eed' == 'msg_3b41828d...8f250422426b5' /  / - msg_3b41828de0064fe7a1f8f250422426b5 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 44 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[wrong_permission-automatic]` | AssertionError: assert 'turn_3290c92...26a984c35309c' == 'msg_599bc0f9...ec0e8774b022e' /  / - msg_599bc0f913914b8d82aec0e8774b022e | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 45 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[tampered_requirement-direct]` | AssertionError: assert 'turn_2b1843d...55d8da15293a0' == 'msg_1f115bc2...2f2f36d3a1976' /  / - msg_1f115bc2e732429b9392f2f36d3a1976 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 46 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[tampered_requirement-registry]` | AssertionError: assert 'turn_894b9bc...5c02e55ff0998' == 'msg_549462a7...97730e7ce24db' /  / - msg_549462a7345542e28d197730e7ce24db | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 47 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[tampered_requirement-automatic]` | AssertionError: assert 'turn_85ed104...931654b57bfd3' == 'msg_4f8348a0...fa5849499f922' /  / - msg_4f8348a0a7e44685a64fa5849499f922 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 48 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[ambiguous_requirements-direct]` | AssertionError: assert 'turn_bd11386...9dff6047732df' == 'msg_53c58448...447597a452a1c' /  / - msg_53c58448721840bcb41447597a452a1c | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 49 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[ambiguous_requirements-registry]` | AssertionError: assert 'turn_9b02244...ec6ccddaa3605' == 'msg_5be3511c...3546685dde672' /  / - msg_5be3511cd8ec4826b083546685dde672 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 50 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[ambiguous_requirements-automatic]` | AssertionError: assert 'turn_73fe9a8...fb214f95185de' == 'msg_9a42ee0c...9c773d1ac2af6' /  / - msg_9a42ee0c48b647a9a499c773d1ac2af6 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 51 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[different_goal-direct]` | AssertionError: assert 'turn_39f1bc3...2e000327d063d' == 'msg_ee5e23d9...d33879d4ae969' /  / - msg_ee5e23d9aff24dbb9f4d33879d4ae969 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 52 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[different_goal-registry]` | AssertionError: assert 'turn_c8f210e...7c15e8e8b4902' == 'msg_83a31aed...98de455235c87' /  / - msg_83a31aed0f2047e186398de455235c87 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 53 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[different_goal-automatic]` | AssertionError: assert 'turn_fb3e247...50d353f1c6208' == 'msg_eaa2b1f7...6bffa3125bcb7' /  / - msg_eaa2b1f7768b43fa8ba6bffa3125bcb7 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 54 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[unbound_next_request-direct]` | AssertionError: assert 'turn_c5b2f2f...26ef5ac4a678c' == 'msg_5256e4f2...6d2abb3d37922' /  / - msg_5256e4f2cfb24599aa56d2abb3d37922 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 55 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[unbound_next_request-registry]` | AssertionError: assert 'turn_e58c498...9e59a27425f8f' == 'msg_1d32dab8...3a92b172683e7' /  / - msg_1d32dab8f212404d8813a92b172683e7 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 56 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[unbound_next_request-automatic]` | AssertionError: assert 'turn_2e8feca...c2d9683b74f79' == 'msg_a23b4806...c6e6fd599c162' /  / - msg_a23b48069915486183fc6e6fd599c162 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 57 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[unbound_same_request-direct]` | AssertionError: assert 'turn_a3272b6...5762bed47acba' == 'msg_1df30a12...1844b76af8d53' /  / - msg_1df30a1247fa4104b971844b76af8d53 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 58 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[unbound_same_request-registry]` | AssertionError: assert 'turn_745fff1...52fe17d6fb26c' == 'msg_9078a326...84f16f8b6837c' /  / - msg_9078a326a678416eacd84f16f8b6837c | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 59 | `tests/test_confirmation_runtime.py::test_s3_host_bound_reuse_checks_real_request_objects_versions_and_permissions[unbound_same_request-automatic]` | AssertionError: assert 'turn_d0f99f3...f5d8a3bcaf7ca' == 'msg_20c2ef64...388b09b1a5f34' /  / - msg_20c2ef64319d446ea6d388b09b1a5f34 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 60 | `tests/test_confirmation_runtime.py::test_s3_pending_bound_answer_revalidates_before_state_action[changed_source-direct]` | AssertionError: assert 'turn_00544f1...4c4b17ad3daa9' == 'msg_f83954a1...bc5d2300e4e49' /  / - msg_f83954a1033345e8bfebc5d2300e4e49 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 61 | `tests/test_confirmation_runtime.py::test_s3_pending_bound_answer_revalidates_before_state_action[changed_source-registry]` | AssertionError: assert 'turn_6070f7b...670034e31f41e' == 'msg_0784bfb9...fb68c8c0c9fd2' /  / - msg_0784bfb9c4b449ee9b7fb68c8c0c9fd2 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 62 | `tests/test_confirmation_runtime.py::test_s3_pending_bound_answer_revalidates_before_state_action[changed_source-automatic]` | AssertionError: assert 'turn_474b838...dd5a7e565ba1a' == 'msg_5966d986...b01a9492a952c' /  / - msg_5966d9862b6c4fb2897b01a9492a952c | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 63 | `tests/test_confirmation_runtime.py::test_s3_pending_question_request_domain_preserves_original_without_reusing_prior_unbound[False-False-direct]` | AssertionError: assert 'turn_c9ec0ad...4d874185f174f' == 'msg_d95e02f9...27da1579b47bc' /  / - msg_d95e02f9c33a4e97ad927da1579b47bc | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 64 | `tests/test_confirmation_runtime.py::test_s3_pending_question_request_domain_preserves_original_without_reusing_prior_unbound[False-False-registry]` | AssertionError: assert 'turn_f078bfa...867f37909e262' == 'msg_0c31e984...af29bf82ee913' /  / - msg_0c31e984fabe4eb5a3faf29bf82ee913 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 65 | `tests/test_confirmation_runtime.py::test_s3_pending_question_request_domain_preserves_original_without_reusing_prior_unbound[False-False-automatic]` | AssertionError: assert 'turn_f672c83...bdbe765a4ac88' == 'msg_273585e3...09afe75780e58' /  / - msg_273585e3f43a4f7b9c609afe75780e58 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 66 | `tests/test_confirmation_runtime.py::test_s3_pending_question_request_domain_preserves_original_without_reusing_prior_unbound[True-False-direct]` | AssertionError: assert 'turn_4325598...762dabd8c37a6' == 'msg_86b6e7d3...857aeae7dce59' /  / - msg_86b6e7d3746541e28e1857aeae7dce59 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 67 | `tests/test_confirmation_runtime.py::test_s3_pending_question_request_domain_preserves_original_without_reusing_prior_unbound[True-False-registry]` | AssertionError: assert 'turn_c791f63...49ba9d0d58621' == 'msg_1a88216e...59ead9f33f4d5' /  / - msg_1a88216e91334b4386359ead9f33f4d5 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 68 | `tests/test_confirmation_runtime.py::test_s3_pending_question_request_domain_preserves_original_without_reusing_prior_unbound[True-False-automatic]` | AssertionError: assert 'turn_6119f94...ad63000014e2e' == 'msg_f1e17c90...987af92ebb684' /  / - msg_f1e17c90a81f47678bb987af92ebb684 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 69 | `tests/test_confirmation_runtime.py::test_s3_pending_question_request_domain_preserves_original_without_reusing_prior_unbound[True-True-direct]` | AssertionError: assert 'turn_bc813e2...219460bb7f894' == 'msg_085e4189...b97de4f0121ae' /  / - msg_085e41890885418cba5b97de4f0121ae | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 70 | `tests/test_confirmation_runtime.py::test_s3_pending_question_request_domain_preserves_original_without_reusing_prior_unbound[True-True-registry]` | AssertionError: assert 'turn_6c1a605...ccb3b83ea67a7' == 'msg_8927b78d...063cbdad5913d' /  / - msg_8927b78dbfff4b6bbf1063cbdad5913d | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 71 | `tests/test_confirmation_runtime.py::test_s3_pending_question_request_domain_preserves_original_without_reusing_prior_unbound[True-True-automatic]` | AssertionError: assert 'turn_647382f...0d87c16489b52' == 'msg_921a216f...3bb182c9c88d7' /  / - msg_921a216f7b524346aff3bb182c9c88d7 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 72 | `tests/test_confirmation_runtime.py::test_s3_unbound_group_occurrence_remains_owned_without_resolving_any_original_child[direct]` | AssertionError: assert 'turn_d57d2e2...f4debe2685c8f' == 'msg_1e692a54...62b5e92815bab' /  / - msg_1e692a54c88348e29df62b5e92815bab | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 73 | `tests/test_confirmation_runtime.py::test_s3_unbound_group_occurrence_remains_owned_without_resolving_any_original_child[registry]` | AssertionError: assert 'turn_b37db3f...44d1238f634fe' == 'msg_9e079672...31f8cb17550e4' /  / - msg_9e079672ee724b58a3631f8cb17550e4 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 74 | `tests/test_confirmation_runtime.py::test_s3_q12_top_mapping_requires_actual_source_object_and_current_permission[wrong_permission-direct]` | AssertionError: assert 'turn_f46d633...b234ac9ab6df2' == 'msg_6a81e51e...f547f90d5eef3' /  / - msg_6a81e51ea1824216a5af547f90d5eef3 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 75 | `tests/test_confirmation_runtime.py::test_s3_q12_top_mapping_requires_actual_source_object_and_current_permission[wrong_permission-registry]` | AssertionError: assert 'turn_619e5e8...3e4d357b2f3af' == 'msg_1d4783dd...8c01eb7ef336c' /  / - msg_1d4783dd438d4dddbe28c01eb7ef336c | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 76 | `tests/test_confirmation_runtime.py::test_s3_p3_original_decision_display_change_and_other_session_boundary[paraphrase-direct]` | AssertionError: assert 'turn_1a29f2a...872b4dd3ef749' == 'msg_d59291f5...73cf22c422d19' /  / - msg_d59291f529f24d359c673cf22c422d19 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 77 | `tests/test_confirmation_runtime.py::test_s3_p3_original_decision_display_change_and_other_session_boundary[paraphrase-registry]` | AssertionError: assert 'turn_bbc1e1a...d4239bf28e1a7' == 'msg_81080da1...016648a823acd' /  / - msg_81080da1a9104de0a94016648a823acd | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 78 | `tests/test_confirmation_runtime.py::test_s3_p3_original_decision_display_change_and_other_session_boundary[paraphrase-automatic]` | AssertionError: assert 'turn_de8454e...4348442ea8ab6' == 'msg_0cc5ee50...90a32bfe87a03' /  / - msg_0cc5ee505232463a96390a32bfe87a03 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 79 | `tests/test_confirmation_runtime.py::test_s3_p3_original_decision_display_change_and_other_session_boundary[other_session-direct]` | AssertionError: assert 'turn_c89f1c7...0f58e519d9c44' == 'msg_7c554566...d41f13af7c948' /  / - msg_7c55456658df4c27bd9d41f13af7c948 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 80 | `tests/test_confirmation_runtime.py::test_s3_p3_original_decision_display_change_and_other_session_boundary[other_session-registry]` | AssertionError: assert 'turn_37a6dfa...5ef891039f46b' == 'msg_4a9aad1e...60647c2dc4afa' /  / - msg_4a9aad1eeff74c54a0660647c2dc4afa | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 81 | `tests/test_confirmation_runtime.py::test_s3_p3_original_decision_display_change_and_other_session_boundary[other_session-automatic]` | AssertionError: assert 'turn_22ed937...73946feb3aa88' == 'msg_96c56b37...7fcb53207ab4a' /  / - msg_96c56b371c8843c0a8e7fcb53207ab4a | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 82 | `tests/test_confirmation_runtime.py::test_s3_p3_explicit_decision_reference_cannot_create_authority[missing_ref]` | AssertionError: assert 'turn_9bd415f...10672792d9d17' == 'msg_f1853e2b...9f9e05ef2f260' /  / - msg_f1853e2b275e44a9afe9f9e05ef2f260 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 83 | `tests/test_confirmation_runtime.py::test_s3_p3_explicit_decision_reference_cannot_create_authority[unknown_ref]` | AssertionError: assert 'turn_433a1ac...ab6b513a87f3e' == 'msg_1fcaf68e...ec603131581ea' /  / - msg_1fcaf68ea99a4736be9ec603131581ea | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 84 | `tests/test_confirmation_runtime.py::test_s3_p3_explicit_decision_reference_cannot_create_authority[changed_options]` | AssertionError: assert 'turn_6a359e0...d0a0504773516' == 'msg_467d947f...1ada66dc91194' /  / - msg_467d947fa6f545ae9321ada66dc91194 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 85 | `tests/test_confirmation_runtime.py::test_s3_p3_explicit_decision_reference_cannot_create_authority[changed_kind]` | AssertionError: assert 'turn_ea752bd...e1900c06eb4aa' == 'msg_b269a417...85ab61c9e1519' /  / - msg_b269a41782b847daacf85ab61c9e1519 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 86 | `tests/test_confirmation_runtime.py::test_s3_p3_explicit_decision_reference_cannot_create_authority[changed_data]` | AssertionError: assert 'turn_9e276b4...b8ddb791e6af8' == 'msg_dc03851a...f650851db5468' /  / - msg_dc03851a2c78417ba20f650851db5468 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 87 | `tests/test_confirmation_runtime.py::test_s3_p3_explicit_decision_reference_cannot_create_authority[new_state_action]` | AssertionError: assert 'turn_7fbf648...15a8641b57eba' == 'msg_bd9edbe6...d5fa50c14a8a5' /  / - msg_bd9edbe6f3cf46c8a91d5fa50c14a8a5 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 88 | `tests/test_confirmation_runtime.py::test_s3_p3_explicit_decision_reference_cannot_create_authority[unbound]` | AssertionError: assert 'turn_9c08722...36567142e2db9' == 'msg_41e20f4d...60d760189a029' /  / - msg_41e20f4d558d4806a0d60d760189a029 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 89 | `tests/test_confirmation_runtime.py::test_s3_p3_explicit_decision_reference_cannot_create_authority[skipped]` | AssertionError: assert 'turn_9ca62a7...de85907ac7291' == 'msg_29abe96f...cb98986dcced6' /  / - msg_29abe96fca294ee481ccb98986dcced6 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 90 | `tests/test_confirmation_runtime.py::test_s3_p3_group_reuse_keeps_original_question_identity[child]` | AssertionError: assert 'turn_002cd8e...0e7a069074980' == 'msg_42a8a5df...066c4a90a34e4' /  / - msg_42a8a5df6a7e42e1b03066c4a90a34e4 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 91 | `tests/test_confirmation_runtime.py::test_s3_p3_group_reuse_keeps_original_question_identity[parent]` | AssertionError: assert 'turn_eada19c...f2d077d9c7e29' == 'msg_308044c8...b509ac6178c59' /  / - msg_308044c8dd7f438fbd3b509ac6178c59 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 92 | `tests/test_confirmation_runtime.py::test_s3_p3_group_reuse_keeps_original_question_identity[group]` | AssertionError: assert 'turn_cd3a3ed...9a1e8d3427bb5' == 'msg_c3c78d80...06226421a45b3' /  / - msg_c3c78d80137b4bccbd106226421a45b3 | 观察器身份误比已证；WIP未验 | P1-15／P5-24：原失败将turn_id与msg_id相比；当前17项既有WIP已改对应身份。保每个原mode／卡题／对象版／越域／一次恢复，不据修改签通过。 |
| 93 | `tests/test_data_features.py::TestBuildDataCharacteristicsCard::test_contains_column_type_counts` | AssertionError: assert 'ID' in '[data_features]\nDataset: test_ds ／ 50 rows x 3 cols\nQuality: 100/100 ／ 0 warnings, 0 blocks\nColumns: 2 numeric, 1 categorical, 0 date; 1 identifier-name candidates (unverified… | 旧按名定ID期待；业务边界保留 | P1-04／P2-14／P5-24：列名只给未验证identifier候选，不把真实numeric变成已证业务ID；当前WIP已改期待，仍核值／dtype和真正方法前提。 |
| 94 | `tests/test_data_features.py::TestClassifyColumnType::test_int_column_all_unique_is_id` | AssertionError: assert 'numeric' == 'id' /  / - id | 旧按名定ID期待；业务边界保留 | P1-04／P2-14／P5-24：列名只给未验证identifier候选，不把真实numeric变成已证业务ID；当前WIP已改期待，仍核值／dtype和真正方法前提。 |
| 95 | `tests/test_data_features.py::TestClassifyColumnType::test_high_cardinality_unique_id` | AssertionError: assert 'numeric' == 'id' /  / - id | 旧按名定ID期待；业务边界保留 | P1-04／P2-14／P5-24：列名只给未验证identifier候选，不把真实numeric变成已证业务ID；当前WIP已改期待，仍核值／dtype和真正方法前提。 |
| 96 | `tests/test_data_features.py::TestClassifyColumnType::test_numeric_id_like_classified_as_id` | AssertionError: assert 'numeric' == 'id' /  / - id | 旧按名定ID期待；业务边界保留 | P1-04／P2-14／P5-24：列名只给未验证identifier候选，不把真实numeric变成已证业务ID；当前WIP已改期待，仍核值／dtype和真正方法前提。 |
| 97 | `tests/test_data_features.py::TestEdgeCases::test_mixed_types_in_dataframe` | AssertionError: assert 'numeric' == 'id' /  / - id | 旧按名定ID期待；业务边界保留 | P1-04／P2-14／P5-24：列名只给未验证identifier候选，不把真实numeric变成已证业务ID；当前WIP已改期待，仍核值／dtype和真正方法前提。 |
| 98 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[coupon-money]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 99 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[coupon-repeat]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 100 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[coupon-preference]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 101 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[coupon-frequency]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 102 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[coupon-payment]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 103 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[coupon-daily]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 104 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[coupon-bands]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 105 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[both-money]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 106 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[both-repeat]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 107 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[both-preference]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 108 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[both-frequency]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 109 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[both-payment]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 110 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[both-daily]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 111 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[both-bands]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 112 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[missing-money]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 113 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[missing-repeat]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 114 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[missing-preference]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 115 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[missing-frequency]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 116 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[missing-payment]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 117 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[missing-daily]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 118 | `tests/test_f1_product_lineage.py::test_original_f1_product_values_parameters_and_actual_native_lineage[missing-bands]` | PermissionError: workspace_context_mutation: cannot replace the active agent context while scope phase is execution | 真实Context接线冲突；根因闭合待验 | P2-09／P5-16／24：在实际生产者／输入事务绑定正确Context，保该产品×成本×两版和全部父源；不改全局执行顺序掩盖，不将早期PermissionError当目标拒绝。 |
| 119 | `tests/test_golden_scenarios.py::test_golden_savings_card_effect_evaluation_current_author` | ValueError: Existing session project cannot be changed / ValueError: Existing session project cannot be changed | 项目身份持久接线缺陷；WIP未验 | P1-06／P4-14／P5-24：核首次native身份保存project_name；loop/history已有WIP修补，保当前项目、原源和真实golden结果，须正常／冷恢复验证。 |
| 120 | `tests/test_golden_scenarios.py::test_golden_revenue_decline_attribution_current_author` | ValueError: Existing session project cannot be changed / ValueError: Existing session project cannot be changed | 项目身份持久接线缺陷；WIP未验 | P1-06／P4-14／P5-24：核首次native身份保存project_name；loop/history已有WIP修补，保当前项目、原源和真实golden结果，须正常／冷恢复验证。 |
| 121 | `tests/test_golden_scenarios.py::test_golden_funnel_conversion_analysis_current_author` | ValueError: Existing session project cannot be changed / ValueError: Existing session project cannot be changed | 项目身份持久接线缺陷；WIP未验 | P1-06／P4-14／P5-24：核首次native身份保存project_name；loop/history已有WIP修补，保当前项目、原源和真实golden结果，须正常／冷恢复验证。 |
| 122 | `tests/test_golden_scenarios.py::test_golden_originals_keep_numeric_products_without_unsolicited_research` | ValueError: Existing session project cannot be changed / ValueError: Existing session project cannot be changed | 项目身份持久接线缺陷；WIP未验 | P1-06／P4-14／P5-24：核首次native身份保存project_name；loop/history已有WIP修补，保当前项目、原源和真实golden结果，须正常／冷恢复验证。 |
| 123 | `tests/test_interaction.py::TestAskUserQuestionTool::test_single_question_with_options` | Failed: DID NOT RAISE &lt;class 'data_agent.agent.confirmation.models.UserConfirmationRequired'&gt; | 入口／异常／挂起消费待核 | P1-15／P5-24：区分native异常与Loop真实suspended回执、准入与执行时点；核卡实际生成／一次恢复／零未授权效果，不能仅换异常期待。 |
| 124 | `tests/test_interaction.py::TestAskUserQuestionTool::test_single_question_multi_select` | Failed: DID NOT RAISE &lt;class 'data_agent.agent.confirmation.models.UserConfirmationRequired'&gt; | 入口／异常／挂起消费待核 | P1-15／P5-24：区分native异常与Loop真实suspended回执、准入与执行时点；核卡实际生成／一次恢复／零未授权效果，不能仅换异常期待。 |
| 125 | `tests/test_interaction.py::TestAskUserQuestionTool::test_options_comma_separated_fallback` | Failed: DID NOT RAISE &lt;class 'data_agent.agent.confirmation.models.UserConfirmationRequired'&gt; | 入口／异常／挂起消费待核 | P1-15／P5-24：区分native异常与Loop真实suspended回执、准入与执行时点；核卡实际生成／一次恢复／零未授权效果，不能仅换异常期待。 |
| 126 | `tests/test_interaction.py::TestAskUserQuestionTool::test_empty_options_string` | Failed: DID NOT RAISE &lt;class 'data_agent.agent.confirmation.models.UserConfirmationRequired'&gt; | 入口／异常／挂起消费待核 | P1-15／P5-24：区分native异常与Loop真实suspended回执、准入与执行时点；核卡实际生成／一次恢复／零未授权效果，不能仅换异常期待。 |
| 127 | `tests/test_interaction.py::TestAskUserQuestionTool::test_invalid_json_options_fallback_to_comma` | Failed: DID NOT RAISE &lt;class 'data_agent.agent.confirmation.models.UserConfirmationRequired'&gt; | 入口／异常／挂起消费待核 | P1-15／P5-24：区分native异常与Loop真实suspended回执、准入与执行时点；核卡实际生成／一次恢复／零未授权效果，不能仅换异常期待。 |
| 128 | `tests/test_interaction.py::TestAskUserQuestionTool::test_multi_question_over_four_is_explicitly_rejected` | AssertionError: assert ('execution' == 'admission' /  / - admission | 入口／异常／挂起消费待核 | P1-15／P5-24：区分native异常与Loop真实suspended回执、准入与执行时点；核卡实际生成／一次恢复／零未授权效果，不能仅换异常期待。 |
| 129 | `tests/test_interaction.py::TestCliSuspensionHandling::test_invalid_questions_json_is_rejected_before_suspension` | AssertionError: assert ('execution' == 'admission' /  / - admission | 入口／异常／挂起消费待核 | P1-15／P5-24：区分native异常与Loop真实suspended回执、准入与执行时点；核卡实际生成／一次恢复／零未授权效果，不能仅换异常期待。 |
| 130 | `tests/test_interaction.py::TestCliSuspensionHandling::test_options_without_description` | Failed: DID NOT RAISE &lt;class 'data_agent.agent.confirmation.models.UserConfirmationRequired'&gt; | 入口／异常／挂起消费待核 | P1-15／P5-24：区分native异常与Loop真实suspended回执、准入与执行时点；核卡实际生成／一次恢复／零未授权效果，不能仅换异常期待。 |
| 131 | `tests/test_interaction.py::TestOptionParsing::test_two_options_minimum` | Failed: DID NOT RAISE &lt;class 'data_agent.agent.confirmation.models.UserConfirmationRequired'&gt; | 入口／异常／挂起消费待核 | P1-15／P5-24：区分native异常与Loop真实suspended回执、准入与执行时点；核卡实际生成／一次恢复／零未授权效果，不能仅换异常期待。 |
| 132 | `tests/test_interaction.py::TestOptionParsing::test_four_options_maximum` | Failed: DID NOT RAISE &lt;class 'data_agent.agent.confirmation.models.UserConfirmationRequired'&gt; | 入口／异常／挂起消费待核 | P1-15／P5-24：区分native异常与Loop真实suspended回执、准入与执行时点；核卡实际生成／一次恢复／零未授权效果，不能仅换异常期待。 |
| 133 | `tests/test_n2_lean_claim_range.py::test_lean_claim_drops_stat_blobs_but_keeps_compact_windows` | AssertionError: assert ('range' not in {'dataset': 'orders', 'id': 'c9', 'label': 'amount·sum', 'range': {'collection_cutoff': 'unknown', 'columns': {'date': {'distinct_values': 14, 'max': '2026-09-20 00:00:00'… | 仅删字段的瘦身判据不充分 | P1-06／P3-08／P5-24：保必要range／observation与完整原件；仅模型预览去冗余，按实际字节／读取及保真核，不以缺字段本身签性能。 |
| 134 | `tests/test_n2_lean_claim_range.py::test_comparison_values_drop_provenance_bookkeeping` | AssertionError: assert 'observation' not in {'aggregation': {'operator': 'sum'}, 'change_pct': 10.0, 'completion_gaps': [], 'diff': 70.0, ...} | 仅删字段的瘦身判据不充分 | P1-06／P3-08／P5-24：保必要range／observation与完整原件；仅模型预览去冗余，按实际字节／读取及保真核，不以缺字段本身签性能。 |
| 135 | `tests/test_n2_multiturn_context.py::test_original_obligations_survive_authorization_and_terminal_selection[wrong-window]` | AssertionError: assert ('2026-01-01' in '原请求：未完成；所查询数据集 independent 当前存在；存在性不代表已取得本次分析结果；原请求仍有未完成或未核的交付。') | 原问／日期／行动未交付；首偏离待核 | P1-08／P4-06／P5-24：原日期、范围及AND行动业务反例保；旧C14／义务字段期待退出，迁真实供料／Markdown／一次审核后追首偏离，不以缺口冒完成。 |
| 136 | `tests/test_n2_multiturn_context.py::test_original_obligations_survive_authorization_and_terminal_selection[wrong-day]` | AssertionError: assert ('2026-01-01' in '原请求：未完成；所查询数据集 independent 当前存在；存在性不代表已取得本次分析结果；所查询数据集 only\\_requested\\_day 当前不存在；未产生计算结果；原请求仍有未完成或未核的交付。') | 原问／日期／行动未交付；首偏离待核 | P1-08／P4-06／P5-24：原日期、范围及AND行动业务反例保；旧C14／义务字段期待退出，迁真实供料／Markdown／一次审核后追首偏离，不以缺口冒完成。 |
| 137 | `tests/test_n2_multiturn_context.py::test_original_obligations_survive_authorization_and_terminal_selection[whole-for-day-wording]` | AssertionError: assert ('2026-01-01' in '原请求：未完成；所查询数据集 independent 当前存在；存在性不代表已取得本次分析结果；原请求仍有未完成或未核的交付。') | 原问／日期／行动未交付；首偏离待核 | P1-08／P4-06／P5-24：原日期、范围及AND行动业务反例保；旧C14／义务字段期待退出，迁真实供料／Markdown／一次审核后追首偏离，不以缺口冒完成。 |
| 138 | `tests/test_n2_multiturn_context.py::test_original_obligations_survive_authorization_and_terminal_selection[whole-for-inline-day]` | AssertionError: assert ('2026-01-01' in '原请求：未完成；所查询数据集 independent 当前存在；存在性不代表已取得本次分析结果；原请求仍有未完成或未核的交付。') | 原问／日期／行动未交付；首偏离待核 | P1-08／P4-06／P5-24：原日期、范围及AND行动业务反例保；旧C14／义务字段期待退出，迁真实供料／Markdown／一次审核后追首偏离，不以缺口冒完成。 |
| 139 | `tests/test_n2_multiturn_context.py::test_original_obligations_survive_authorization_and_terminal_selection[wrong-inline-day]` | AssertionError: assert ('2026-01-01' in '原请求：未完成；所查询数据集 independent 当前存在；存在性不代表已取得本次分析结果；所查询数据集 only\\_requested\\_day 当前不存在；未产生计算结果；原请求仍有未完成或未核的交付。') | 原问／日期／行动未交付；首偏离待核 | P1-08／P4-06／P5-24：原日期、范围及AND行动业务反例保；旧C14／义务字段期待退出，迁真实供料／Markdown／一次审核后追首偏离，不以缺口冒完成。 |
| 140 | `tests/test_n2_multiturn_context.py::test_original_obligations_survive_authorization_and_terminal_selection[whole-for-column-wording]` | AssertionError: assert ('2026-01-01' in '原请求：未完成；所查询数据集 independent 当前存在；存在性不代表已取得本次分析结果；原请求仍有未完成或未核的交付。') | 原问／日期／行动未交付；首偏离待核 | P1-08／P4-06／P5-24：原日期、范围及AND行动业务反例保；旧C14／义务字段期待退出，迁真实供料／Markdown／一次审核后追首偏离，不以缺口冒完成。 |
| 141 | `tests/test_n2_multiturn_context.py::test_reviewed_r43_original_and_action_boundary[chinese-date]` | AssertionError: assert '2026 年 1 月 1 日' in '原请求：未完成；所查询数据集 independent 当前不存在；未产生计算结果；原请求仍有未完成或未核的交付。' | 原问／日期／行动未交付；首偏离待核 | P1-08／P4-06／P5-24：原日期、范围及AND行动业务反例保；旧C14／义务字段期待退出，迁真实供料／Markdown／一次审核后追首偏离，不以缺口冒完成。 |
| 142 | `tests/test_n2_multiturn_context.py::test_reviewed_r43_original_and_action_boundary[standby-scoped]` | AssertionError: assert '2026-01-01' in '原请求：未完成；所查询数据集 spare 当前不存在；未产生计算结果；原请求仍有未完成或未核的交付。' | 原问／日期／行动未交付；首偏离待核 | P1-08／P4-06／P5-24：原日期、范围及AND行动业务反例保；旧C14／义务字段期待退出，迁真实供料／Markdown／一次审核后追首偏离，不以缺口冒完成。 |
| 143 | `tests/test_n2_multiturn_context.py::test_reviewed_r43_original_and_action_boundary[standby-batch]` | AssertionError: assert '2026-01-01' in '原请求：未完成；所查询数据集 spare 当前不存在；未产生计算结果；原请求仍有未完成或未核的交付。' | 原问／日期／行动未交付；首偏离待核 | P1-08／P4-06／P5-24：原日期、范围及AND行动业务反例保；旧C14／义务字段期待退出，迁真实供料／Markdown／一次审核后追首偏离，不以缺口冒完成。 |
| 144 | `tests/test_n2_receipt_consumer_replay.py::test_explicit_comparison_survives_scope_proposal_about_unobserved_action` | AssertionError: assert 'necessary_scope_binding' == 'necessary_sc...licit_windows' /  / - necessary_scope_explicit_windows | 旧必要范围错误码期待退出 | P1-01／P4-02／P5-26：不保necessary_scope_*硬证明或精确旧错误码；原明确时期比较、真实输入／参数／数值和开放行动边界迁新链。 |
| 145 | `tests/test_n2_retain_prior_products.py::test_published_product_refs_collects_accepted_rows` | AssertionError: assert {'c_dead', 'c_need', 'c_opt'} == ['c_need', 'c_opt', 'c_dead'] /  / Use -v to get more diff | 内部set／list期待；业务保留 | P4-02／11／P5-24：不用旧返回类型固定生产者；保准确成员集合及产品标记／正式正文顺序，未选产品不自动广播。 |
| 146 | `tests/test_n2_review_readiness.py::test_pure_json_chart_is_offered_without_reopening_raw_sources[synthesis]` | TypeError: WorkspaceScopeSnapshot.__init__() got an unexpected keyword argument 'combination_mode' | 退休参数夹具失配；绘图正例保留 | P4-03／P5-17／24：删除combination_mode旧scope参数；真实JSON图探索可生成、不可冒用户数据事实，保来源／文件与真实正常入口。 |
| 147 | `tests/test_n2_review_readiness.py::test_pure_json_chart_is_offered_without_reopening_raw_sources[error]` | TypeError: WorkspaceScopeSnapshot.__init__() got an unexpected keyword argument 'combination_mode' | 退休参数夹具失配；绘图正例保留 | P4-03／P5-17／24：删除combination_mode旧scope参数；真实JSON图探索可生成、不可冒用户数据事实，保来源／文件与真实正常入口。 |
| 148 | `tests/test_n2_source_user_replay.py::test_original_v9_request_and_unmodified_return_remain_rejected[r01]` | FileNotFoundError: [Errno 2] No such file or directory: 'D:\\Project\\Daily\\data-agent\\artifacts\\n2-inline-references-20261104-r1\\natural-originals-manifest.json' | 历史原件缺失；旧证明与保留能力分开 | P4-04／11／P5-26／28：缺件保持unassessed；旧数量／假设尺度／细粒度证明期待按DEC-C02退出，准确标量／源身份及错语义反例具名迁活属主，不造原回包。 |
| 149 | `tests/test_n2_source_user_replay.py::test_original_v9_request_and_unmodified_return_remain_rejected[r02]` | FileNotFoundError: [Errno 2] No such file or directory: 'D:\\Project\\Daily\\data-agent\\artifacts\\n2-inline-references-20261104-r1\\natural02-originals-manifest.json' | 历史原件缺失；旧证明与保留能力分开 | P4-04／11／P5-26／28：缺件保持unassessed；旧数量／假设尺度／细粒度证明期待按DEC-C02退出，准确标量／源身份及错语义反例具名迁活属主，不造原回包。 |
| 150 | `tests/test_n2_source_user_replay.py::test_parameter_and_scenario_numbers_are_not_host_bindable_on_an_accept[signed_formula-\u5bf9\u6570\u65cf y=0.56522\u22120.23771\xb7ln(x)]` | FileNotFoundError: [Errno 2] No such file or directory: 'D:\\Project\\Daily\\data-agent\\artifacts\\n2-inline-references-20261104-r1\\natural02-originals-manifest.json' | 历史原件缺失；旧证明与保留能力分开 | P4-04／11／P5-26／28：缺件保持unassessed；旧数量／假设尺度／细粒度证明期待按DEC-C02退出，准确标量／源身份及错语义反例具名迁活属主，不造原回包。 |
| 151 | `tests/test_n2_source_user_replay.py::test_parameter_and_scenario_numbers_are_not_host_bindable_on_an_accept[scenario_ratio-\u6307\u6570\u4e0e\u5e42\u5f8b\u7684 D30 \u60c5\u666f\u503c\u76f8\u5dee\u7ea6 255 \u500d]` | FileNotFoundError: [Errno 2] No such file or directory: 'D:\\Project\\Daily\\data-agent\\artifacts\\n2-inline-references-20261104-r1\\natural02-originals-manifest.json' | 历史原件缺失；旧证明与保留能力分开 | P4-04／11／P5-26／28：缺件保持unassessed；旧数量／假设尺度／细粒度证明期待按DEC-C02退出，准确标量／源身份及错语义反例具名迁活属主，不造原回包。 |
| 152 | `tests/test_n2_source_user_replay.py::test_observed_ratio_binds_by_role_without_guessing_ties` | FileNotFoundError: [Errno 2] No such file or directory: 'D:\\Project\\Daily\\data-agent\\artifacts\\n2-inline-references-20261104-r1\\natural02-originals-manifest.json' | 历史原件缺失；旧证明与保留能力分开 | P4-04／11／P5-26／28：缺件保持unassessed；旧数量／假设尺度／细粒度证明期待按DEC-C02退出，准确标量／源身份及错语义反例具名迁活属主，不造原回包。 |
| 153 | `tests/test_n2_source_user_replay.py::test_original_exp_derived_25_percent_cannot_pass_an_accept_without_quantity_proof` | FileNotFoundError: [Errno 2] No such file or directory: 'D:\\Project\\Daily\\data-agent\\artifacts\\n2-inline-references-20261104-r1\\natural02-originals-manifest.json' | 历史原件缺失；旧证明与保留能力分开 | P4-04／11／P5-26／28：缺件保持unassessed；旧数量／假设尺度／细粒度证明期待按DEC-C02退出，准确标量／源身份及错语义反例具名迁活属主，不造原回包。 |
| 154 | `tests/test_n2_source_user_replay.py::test_assumption_quote_must_exist_in_the_same_text_at_the_expression_owner` | FileNotFoundError: [Errno 2] No such file or directory: 'D:\\Project\\Daily\\data-agent\\artifacts\\n2-inline-references-20261104-r1\\natural02-originals-manifest.json' | 历史原件缺失；旧证明与保留能力分开 | P4-04／11／P5-26／28：缺件保持unassessed；旧数量／假设尺度／细粒度证明期待按DEC-C02退出，准确标量／源身份及错语义反例具名迁活属主，不造原回包。 |
| 155 | `tests/test_n2_source_user_replay.py::test_equal_preview_and_curve_values_select_by_role_never_by_value` | FileNotFoundError: [Errno 2] No such file or directory: 'D:\\Project\\Daily\\data-agent\\artifacts\\n2-inline-references-20261104-r1\\natural02-originals-manifest.json' | 历史原件缺失；旧证明与保留能力分开 | P4-04／11／P5-26／28：缺件保持unassessed；旧数量／假设尺度／细粒度证明期待按DEC-C02退出，准确标量／源身份及错语义反例具名迁活属主，不造原回包。 |
| 156 | `tests/test_n2_source_user_replay.py::test_authored_source_selection_is_not_a_verdict_field[self]` | FileNotFoundError: [Errno 2] No such file or directory: 'D:\\Project\\Daily\\data-agent\\artifacts\\n2-inline-references-20261104-r1\\natural02-originals-manifest.json' | 历史原件缺失；旧证明与保留能力分开 | P4-04／11／P5-26／28：缺件保持unassessed；旧数量／假设尺度／细粒度证明期待按DEC-C02退出，准确标量／源身份及错语义反例具名迁活属主，不造原回包。 |
| 157 | `tests/test_n2_source_user_replay.py::test_authored_source_selection_is_not_a_verdict_field[foreign]` | FileNotFoundError: [Errno 2] No such file or directory: 'D:\\Project\\Daily\\data-agent\\artifacts\\n2-inline-references-20261104-r1\\natural02-originals-manifest.json' | 历史原件缺失；旧证明与保留能力分开 | P4-04／11／P5-26／28：缺件保持unassessed；旧数量／假设尺度／细粒度证明期待按DEC-C02退出，准确标量／源身份及错语义反例具名迁活属主，不造原回包。 |
| 158 | `tests/test_n2_structural_contract.py::test_original_selected_comparisons_share_context_without_losing_source_or_trace` | FileNotFoundError: [Errno 2] No such file or directory: 'artifacts\\n2-consumers-20261106-r2\\real-originals.zip' | 历史ZIP缺失；结构退休不冒通过 | P4-01／02／10／P5-26／28：找回具名原件或保缺件未核；业务账本／默认选品结构退出，完整事实组、准确源版／方法／旧答和正文组成独有反例保。 |
| 159 | `tests/test_n2_structural_contract.py::test_original_m03_body_settles_real_comparison_presentation[none]` | FileNotFoundError: [Errno 2] No such file or directory: 'artifacts\\n2-consumers-20261106-r2\\real-originals.zip' | 历史ZIP缺失；结构退休不冒通过 | P4-01／02／10／P5-26／28：找回具名原件或保缺件未核；业务账本／默认选品结构退出，完整事实组、准确源版／方法／旧答和正文组成独有反例保。 |
| 160 | `tests/test_n2_structural_contract.py::test_original_m03_body_settles_real_comparison_presentation[missing_table]` | FileNotFoundError: [Errno 2] No such file or directory: 'artifacts\\n2-consumers-20261106-r2\\real-originals.zip' | 历史ZIP缺失；结构退休不冒通过 | P4-01／02／10／P5-26／28：找回具名原件或保缺件未核；业务账本／默认选品结构退出，完整事实组、准确源版／方法／旧答和正文组成独有反例保。 |
| 161 | `tests/test_n2_structural_contract.py::test_original_m03_body_settles_real_comparison_presentation[wrong_chart_source]` | FileNotFoundError: [Errno 2] No such file or directory: 'artifacts\\n2-consumers-20261106-r2\\real-originals.zip' | 历史ZIP缺失；结构退休不冒通过 | P4-01／02／10／P5-26／28：找回具名原件或保缺件未核；业务账本／默认选品结构退出，完整事实组、准确源版／方法／旧答和正文组成独有反例保。 |
| 162 | `tests/test_n2_structural_contract.py::test_original_m03_body_settles_real_comparison_presentation[added_explanation]` | FileNotFoundError: [Errno 2] No such file or directory: 'artifacts\\n2-consumers-20261106-r2\\real-originals.zip' | 历史ZIP缺失；结构退休不冒通过 | P4-01／02／10／P5-26／28：找回具名原件或保缺件未核；业务账本／默认选品结构退出，完整事实组、准确源版／方法／旧答和正文组成独有反例保。 |
| 163 | `tests/test_n2_structural_contract.py::test_original_partial_answer_defers_only_current_delivered_products` | FileNotFoundError: [Errno 2] No such file or directory: 'artifacts\\n2-consumers-20261106-r2\\real-originals.zip' | 历史ZIP缺失；结构退休不冒通过 | P4-01／02／10／P5-26／28：找回具名原件或保缺件未核；业务账本／默认选品结构退出，完整事实组、准确源版／方法／旧答和正文组成独有反例保。 |
| 164 | `tests/test_n2_structural_contract.py::test_saved_mixed_request_settles_products_only_and_keeps_open_obligation[False-windows]` | FileNotFoundError: [Errno 2] No such file or directory: 'artifacts\\n2-structural-20261106-r3\\real-originals.zip' | 历史ZIP缺失；结构退休不冒通过 | P4-01／02／10／P5-26／28：找回具名原件或保缺件未核；业务账本／默认选品结构退出，完整事实组、准确源版／方法／旧答和正文组成独有反例保。 |
| 165 | `tests/test_n2_structural_contract.py::test_saved_mixed_request_settles_products_only_and_keeps_open_obligation[False-curve]` | FileNotFoundError: [Errno 2] No such file or directory: 'artifacts\\n2-structural-20261106-r3\\real-originals.zip' | 历史ZIP缺失；结构退休不冒通过 | P4-01／02／10／P5-26／28：找回具名原件或保缺件未核；业务账本／默认选品结构退出，完整事实组、准确源版／方法／旧答和正文组成独有反例保。 |
| 166 | `tests/test_n2_structural_contract.py::test_saved_mixed_request_settles_products_only_and_keeps_open_obligation[True-windows]` | FileNotFoundError: [Errno 2] No such file or directory: 'artifacts\\n2-structural-20261106-r3\\real-originals.zip' | 历史ZIP缺失；结构退休不冒通过 | P4-01／02／10／P5-26／28：找回具名原件或保缺件未核；业务账本／默认选品结构退出，完整事实组、准确源版／方法／旧答和正文组成独有反例保。 |
| 167 | `tests/test_n2_structural_contract.py::test_saved_mixed_request_settles_products_only_and_keeps_open_obligation[True-curve]` | FileNotFoundError: [Errno 2] No such file or directory: 'artifacts\\n2-structural-20261106-r3\\real-originals.zip' | 历史ZIP缺失；结构退休不冒通过 | P4-01／02／10／P5-26／28：找回具名原件或保缺件未核；业务账本／默认选品结构退出，完整事实组、准确源版／方法／旧答和正文组成独有反例保。 |
| 168 | `tests/test_n2c_c06_readback.py::test_missing_readback_is_refused_and_old_members_do_not_expand` | AssertionError: ([{'reason': '', 'requirement_id': 'rq_49560961fb2cb961c526', 'source_turn': 'msg_b0f125e446dc4889ae4b001ae9a33516', '...ment_id': 'rq_5ab3b512740571015a3d', 'source_turn': 'msg_9d10ecf1d03f4442… | 旧readback／裸数字判据需迁 | P4-11／P5-20／24：退出作者readback握手和宿主义务期待；保准确旧答／所选标量、不扩未选产品。日期里的12不等于额外订单数产品，不能用裸数字扫描断言。 |
| 169 | `tests/test_n2c_c06_readback.py::test_explicit_readback_publishes_only_the_sum_and_its_exact_answer` | AssertionError: assert not True / +  where True = &lt;function has_numeric_literal at 0x000001DE78F25DD0&gt;('amount：sum：180（单位未知）\n\n来源与口径：orders；观测日期列 day：2026-09-01 00:00:00 至 2026-09-12 00:00:00；有效日期记录：12；不重复日期数：… | 旧readback／裸数字判据需迁 | P4-11／P5-20／24：退出作者readback握手和宿主义务期待；保准确旧答／所选标量、不扩未选产品。日期里的12不等于额外订单数产品，不能用裸数字扫描断言。 |

缺原件先核是否纯退休机制，否则保持unassessed并找原件；不造相似回包签历史通过。批准退出不是修复通过。
