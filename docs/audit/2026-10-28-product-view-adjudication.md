# 产品视图责任裁决与成套整改方案

2026-10-28，**待用户讨论确认，未实施**。本页记录设计与证据；执行状态只维护在[唯一计划](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md)。本轮不改生产、测试、依赖或配置，不导入/调用项目，不收集或执行测试，不恢复全量、Provider或浏览器批。

## 已证问题及本次目标

当前源码/测试沿candidate06；branch为codex/trusted-answer-recovery-20261027-c24，HEAD为2d55f867f97f12d20fb2d9bd8994c917e160aca9，完整dirty/untracked候选继续保留。最新原Window节点执行1FAIL、31.2363263秒：完整身份、真实6行/180/30、旧15/20原字节已通过；改写在生产stale_terminal_product门失败，后置审核、冷恢复和导出尚未到达。

同一真实mean30事实在native原件中为“筛选子表自身全表”，在已接受答案中为“原父来源的准确日期窗口”。两者值、单位、label、limitations、完整basis_refs及source_scope相同，9条scope/target字段路径不同。现snapshot按真实必要范围选择parent-window，复用目录却从collect_products直接并入child-self；accept_rewrite重新登记原目标后，又构造parent-window，严格整对象比较遂拒绝。

首个拒绝门由实际conversation内部原文唯一定位；具体frame/fresh私有对象对未保存，同ID双视图的具体因果由封存原件与已到达代码路径推导，不冒充动态抓取。原始FAIL、未到达项和历史次数保持。

本次建议统一**视图的重建、归属、冻结和复核规则**，保留两种合法subject。源码所有者、全部相关消费者、当前性与故障证据一起承接；不靠放宽一致性比较或继续改作者预期解决。

## 责任归属

| 环节 | 唯一责任与整改 | 保留边界 |
| --- | --- | --- |
| native producer、回执/原件reader | 继续产出与核验原真实事实、参数、parent/child及原SHA；不决定本次选哪个已接受答案 | native算法、fact ID、方法证明、原件/权限reader不改 |
| publication/runtime | 成为原出版链内唯一subject视图重建所有者；普通目标和准确基线都从fresh native base投影 | 不按数值/问句/latest猜scope，不建持久缓存或第二账本 |
| 原requirements所有者 | 以真实规范请求、原Store选择及原基线实际覆盖决定必要项完成和当前用途 | 未覆盖新need/兄弟保gap，partial/unknown不因改写升级，不由显示subject授完成权 |
| RequestFrame及终稿接纳 | 按准确answer_id分组冻结原基线视图；原source_answer槽选择一组；用同一规则fresh重建完整比较 | 原主调用、C14、一次后置审核、schema拒绝、预算均保持 |
| publish / commit / 当前复用与恢复 | 每次从本次canonical root/style的source_answer_id与真实原件重建同一视图和当前依赖 | 不仅在prepare临时覆盖；发布后revision/source/receipt/permission变化仍拒绝 |
| contracts | 严格校验有界视图描述、分组身份关联及宿主用途投影 | 类型/形状校验不代替来源授权；不能从可选字段缺失推导已完成或免检 |
| Service / renderer | 保持原一次语义审核与partial-baseline floor、原输出与限制 | 默认不修改；样式完成不把原分析缺口变成answered |
| 历史read_answer / export-reply | 继续按准确sid/ref/raw SHA读取原封存对象 | 不加当前Store或当前父源门，不改写旧15/20/30原件 |

## 推荐的成套设计

### 1. 从fresh原件重建，基线只提供已证明的subject描述

所有候选视图从真实collect/read_products的native base出发，沿现有project_filter_claim_subject选取合法subject。准确AcceptedAnswer经登记引用、真实原文件SHA、body和来源当前性核验后，提供其原已发表产品的typed subject描述及完整期望对象；它不能代替fresh事实。

重建结果必须与该准确基线的完整产品一致，再与本次冻结的描述/摘要一致。只允许原证明支持的child-self或parent-window，保全部值、scope、target、单位、限制、basis与来源证明；同ID或同值不等于合法等价。不得把父视图反投子视图当作canonical base，现helper的population/time_scope并不保证这种往返等价。

普通nonfilter、artifact、effect沿原身份/图表/操作/权限核验，不套filter投影。未知subject、真正原件冲突、错误来源或篡改保持拒绝。

### 2. 选择前按原答案分组，选择后使用准确组

- 原normal available/products_json只保存当前正常snapshot的产品。
- 在既有RequestFrame内按answer_id分组冻结compact manifest：准确answer_ref、kind/ref、typed subject和完整重建视图摘要。完整产品仍在原AA/回执及本次宿主临时对象中，不按基线复制大表，不生成新事实ID，不新增持久存储。
- 两个基线可以引用同一事实的两个合法subject。只有该kind/ref在normal及全部候选基线中的完整视图相同时，才沿原flat reusable格式及顺序提供。
- 出现合法多视图时，只省略有歧义的flat项；两个准确基线、完整原body、各组subject说明和原answer_slot均保留，不任取first/latest/parent/child，不删基线求无冲突。normal product_slots保持。
- 主模型仍只用原source_answer槽选择一个准确原答案；visible_refs跟随实际公开的组描述，终稿资格跟随实际选中组，不能借另一个未选基线完成任务。

建议在既有reusable_answers.published_products的kind/ref后补**可选compact subject**：实际dataset、metric/quantity、日期/filter、parent/child名称及subject kind。不得泄露完整路径/SHA/权限证明，不重复表格值；nonfilter全等时保留原字段与顺序。此公开元数据扩展属于本次待批准范围，必须测量完整请求token且遵守原容量门；不扩大预算、不静默截断原值或删除基线。

### 3. 选择后的权威贯穿全链

沿已有当前canonical root/style的source_answer_id、context_sources定位实际选择。不能用历史其他style、任一活动need或可变临时缓存支配当前请求。

snapshot_for_turn、prepare_terminal_draft、publish、commit最终snapshot digest及当前复用/恢复每次使用同一重建规则。保留原完整stale比较、基线当前性、发布revision/plan/confirmation/receipt/权限及最后snapshot复核；真实变化仍精确拒绝。失败后的登记状态不能成为跨请求免核授权。

### 4. 显示subject与实际交付用途分别受约束

选择child基线不能被其他parent need改色；显示child也不能删掉它实际承担的parent必要交付依赖。原requirements所有者仅从**真实已匹配且可承担完成的必要用途**投影current_use_views，不把所有offered基线、所有活动need或完整历史证明图一律当当前用途。

current_use_views拟放在**HostSnapshot顶层**，按真实requirement/delivery及kind/ref关联，携带typed subject、当前身份与完整视图绑定；它是有界只读投影，不写AnalysisState、不创建目标、事实、授权或新账本。contracts校验关联和边界；主模型view显式去除该root字段，Service原审核请求不透传该root字段，公开baseline requirements也不含它。完整HostSnapshot/AA保留，实际主/辅请求须观察确认零泄漏。

真实parent必要用途同步进入三处原fresh机制：

1. 当前身份集合保留实际所需parent＋child，不因显示child而删除。
2. shared filter producer还有实际parent当前消费者时，不能被归为仅历史来源。
3. 完整filter-scope fresh栅栏按该必要parent用途核实际原字节、条件、原件、parent/child和权限；仅增加parent version map不够。

纯child-self且无真实parent当前用途时，保原child当前与历史producer核验，不增加父源当前门。旧AA缺少新字段时，历史读取照旧；当前复用仅沿可核旧原件和原拒绝边界重建，不能把缺失当免检、补造旧完成证据或自动修订旧AA。

原Service的partial floor保持。新requirements覆盖输入还须有真实partial基线与未覆盖need反例，不能只引用floor代码未改作为完成证明。

这里必须分清两种依据：A决定所选改写的显示subject和原partial floor；若独立必要项B本来就在原snapshot scope内，且有自身canonical请求、真实Store精确need、自身已登记并交付的AA及当前native/完整证明，B由原所有者独立维持完成和current-use。不能因B不在A旧source IDs中就把原已完成B降为缺口，也不能仅因为B在offered基线列表或与A同fact就授予完成。B自身AA是这个“保留已交付成果”反例的强见证，**不是新增所有need必须先有AA才能首次完成的门槛**。

普通分析、C19和v1的原首次合法完成规则保持；新need若确实被已选公开产品在准确scope、当前business、native及完整证明下覆盖，仍可沿原责任链认领。新ID、不同owner或不在A旧source IDs中，不能单独成为拒绝依据。

原scoping保持，不为了构造反例强行加入或排除B。第6用途正控明确使用不同canonical owner：真实child AA A → 新B root真实parent必要卡/need → 同native事实经一次审核和commit形成真正parent AA B → 新turn准确改写A，实际观察原scope仍含B及其自身完成依据。该顺序不从A借B的完成；B root/need不在A旧source IDs中。若实际原scope不含B，则不能伪造这个parent-use正例。相同owner但不同修订仍保原Service floor，不借此不同owner案例宣称已验证另一种版本语义。

反例中的新need N必须是**实际未被所选公开产品或独立合法当前交付覆盖**的义务，不能仅按“新建”判为缺口。原scope包含这个未覆盖N时核其claim/gap及实际覆盖判断分支；原scope不包含N时，核原raw所有者仍保active待完成状态，当前AA不声称覆盖N，该覆盖分支明确记为NOT_REACHED。后者仅签raw所有者保护，不能替代本次改变的覆盖判断分支资格；若无法沿合法入口到达该受影响分支，保留缺口并阻断本包完成签收。不得为了让测试出现某个gap而手填business/context_sources，也不得排除本来应纳入的need来躲避当前性校验。

### 5. 故障须留下真实比较证据

沿既有publication_rejected/_archive_candidate，故障时保存实际kind/ref、选中answer及描述、实际冻结与fresh比较对象/摘要、Frame/snapshot身份。只记录实际调用点传来的对象，fresh未构建/引用缺失如实标记；不为补日志重跑投影器，不制造pair，不改变原首个拒绝code或让归档成功成为放行条件。

新见证委托原Frame.capture、snapshot和guard记录实际输入，保存到本批证据目录后再断言。期望subject、窗口、值和当前依赖从独立原数据/需求确定，不调用被测投影器生成oracle。

## 修改范围与旧责任退出

拟生产只动四个文件：

| 文件 | 限定修改 |
| --- | --- |
| runtime.py | 统一重建、per-answer目录/公开说明、当前root选中基线、snapshot/publish/commit/current/resume一致性及三处用途fresh接线、原拒绝证据归档 |
| turns.py | 原Frame按基线分组冻结、实际选择、accept_rewrite登记及终稿严格比较；原错误保留 |
| requirements.py | 原owner的基线覆盖/新need完成边界与真实current-use投影；原v1/v2/seed/Store/权限算法保持 |
| contracts.py | 可选compact subject与顶层host-only current_use_views的有界、唯一身份和引用校验 |

默认不改native算法/ID、facts、matcher、source_units、Service、renderer、TaskManager、upload、历史reader或导出方法。若实际必须改出此范围，先说明具体影响和有限见证再讨论，不自行扩大。

退出触及的旧决定权：raw baseline flat merge自行决定显示subject；rewrite后按无关活动need覆盖准确原基线；仅从显示child判断实际parent消费者已可历史化。保留原真实reader和拒绝门，不等同删功能，不重开已关闭退役审核。

## 有限验证提案

拟选择清单及逐node/oracle/旧收据/适用范围见artifacts/product-view-adjudication-20261028-r1/affected-tests-proposal.json。当前设计拟**17节点**，尚未收集或运行：

| 组 | 拟范围 | 判定用途 |
| --- | --- | --- |
| 原完整Window | 1 | 12/15→12/20→真实单卡→6/180/30→改写不增执行→fresh cold/刷新/准确历史导出，全部原41断言 |
| 原filter subject/fresh | 7个精确节点 | 同fact双subject、父换源后child合法、cold owner、source/producer/foreign三反例及不受支持filter不授parent范围 |
| 普通rewrite邻控 | describe/chart各1 | exact refs、无重执行、旧AA不变、一次分派；旧作者为固定transport且同实例，只签结构邻控，不冒称独立语义/数值方法证明 |
| 原publication late/current/export | 3个精确节点 | 原late tamper/missing拒绝和五plan/current/export保护 |
| 实际导出effect→rewrite | 1个既有绑定 | failed=False、fmt=markdown；静推ID需批准后精确collect确认，旧批无该node证据，不虚报旧PASS |
| 新双基线与视图选择 | 1个无参数节点 | 真canonical/Store/native/once-publication产生两个同fact准确AA，分别真实选择；不造AA、business、plan或手填授权 |
| 新真实变化与用途fresh | 1个无参数节点 | 具名6个内部case：source bytes、producer bytes、baseline bytes、后续真实turn、实际plan参数晚变、candidate后commit前parentCSV变字节；逐首门观察 |
| 新partial/未覆盖need | 1个无参数节点 | 真实已持久partial AA→typed rewrite，1/None/None、invalid1及原缺口保持，样式可完成，未覆盖新need不借同fact完成 |

每个新node内部case有独立真实前置、隔离/精确恢复、独立oracle、真实拒绝点及NOT_REACHED记录；不是模式/路线/参数笛卡尔。无合法新late-permission构造时，承接已有合法foreign与未变权限门，不伪造上下文或用任意早错签覆盖。

关键parent-use隔离：candidate已按真实child展示并独立承担已证parent必要用途后、commit前，只给真实parent CSV追加换行；值、child、版本元数据、history、Store、plan、filter/describe原JSON均不变。identity门应通过而parent完整原字节fresh必须拒绝，目标为原filter_scope_current；child-only原fresh不读该父CSV。必须记录实际delegated caller与首错，不能用最后publication_snapshot或早期child/frame错误冒称parent用途栅栏已到。

该正控使用上面的真实A→独立完成B→改写A序列，不把“A之后新建但尚未交付的parent need”当作A已经覆盖的义务。三个新见证均须观察actual scope和真实交付原件，不能先假设某个root必在当前scope。

已有13个旧节点与原collection、当前定义/参数已对照；导出额外binding为静态推导，三个新节点为拟实现。**17是批准对象提案，不是当前已运行分母。** 批准后静审最终diff、先精确collect再冻结实际一致集合；若名字或参数不一致，先停执行核名，不扩大/删分母。若真实双AA、partial或parent-use正控不能沿合法入口构造，具名记录产品/前置阻塞，不造前置求绿。

## 已有证据如何承接

- candidate06原失败及独审继续保留。前半段全身份、6/180/30和旧15/20已到达是有效局部证据；改写/cold/export仍未完成，所以必须完整重跑原Window，不能拼接两个批次签整链。
- candidate05的9P、candidate04含7项旧失败转绿在内的共50P及原2047批其他原件保留。只按来源、输入、方法、oracle和实际实现路径的适用范围承接，不按文件SHA变化全部作废，也不凭相同测试名或旧PASS无条件签收。
- 原算法/ML/统计参数、v1/v2 Store、metadata、原权限/预算/原件方法及已关闭退役，未触路径不重新运行。实现若改变这些分支，先给精确失效见证和替代范围；不能借此默认全文件或2047。
- 180行为和77能力是固定追溯分母，只更新本责任包证据引用、资格/结果/未达状态，不重新审核257项，不新增产品义务，不删独有断言。
- 已选旧节点历史耗时仅参考；原Window尚未到完整尾段，新增见证/完整后半段未运行，不能据旧总和承诺完成时间或全量加速。原容量、时限、调用/物理预算保持，性能仍非强制阶段门。

## 执行顺序、退出与止损（确认后才生效）

1. 保当前候选/原index/全部dirty与历史原件；冻结本包exact输入、oracle、合法前置和错误观察，不重跑旧失败重新找根因。
2. 四个生产文件与三个新见证成套承接，静审核全部实际调用者、model/audit可见字段、旧reader、current三门及退休分支。静审不签runtime。
3. 最终统一停编冻结候选；原runner、31证据变量、全新目录/身份，精确collect后运行同一有限集合一次。普通失败继续安全独立项，依赖未达具名保留；运行不改候选，不回填freeze。
4. 签本包必须同时满足：原Window全尾段完成；两种合法subject与两基线选择各自完整不串用；partial/newneed不升级；真实变更精确拒绝；parent必要用途完整fresh与child-only合法边界对称保持；ordinary/chart/effect结构邻控无回归；公开输入/预算与host-only字段正确；原件/分母/进程闭合及独审齐全。
5. 任何新失败只保全、归因和独审，不自动继续修补或新候选；历史次数不因新包清零。新产品/方法/权限/兼容取舍、四文件外生产影响、合法正控构造失败或需放宽原守卫时先讨论。

本包即使合格，也只签该责任闭合。测试系统全局、其余R1—R6、完整G3、浏览器/自然Provider和S5按唯一计划保留各自出口，本方案不恢复暂停批次。
