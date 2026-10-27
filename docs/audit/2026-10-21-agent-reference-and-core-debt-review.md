# 智能体参考实现、核心技术债与替换边界审查

状态：2026-10-21，**仅公开源码阅读、当前候选静态审查和文档修订；下述采用/退役项均为待讨论建议，没有实施授权**。服务于[R1—R6](2026-10-21-r1-r6-refactor-proposal.md)，阶段和顺序只归[唯一计划](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md)。原window05失败与具名未核项保持；本文不构成另一份执行计划。

## 1. 判断与证据限度

已确认核心存在结构性技术债：同一控制责任有同步/流式、顺序/并行的不同实现；业务语义在分类、方法建议、计划、执行参数、产品和终稿间反复表达；字符串错误和工具名启发式参与流程；多组本轮标志由同一大类协调。**应替换这些重复责任，而不是继续在每条路径加适配器、状态标志和测试夹具。**

文件大不是单独的缺陷证据，Pi也没有替Data Agent实现可信分析合同。本轮能够高把握核定责任重复和若干静态风险，不能据此证明所有77工具不可用、引用项目没有缺陷，或借鉴后必然达到秒级体验。window05具体直接原因仍按[核心流程复审](2026-10-21-core-flow-and-interface-review.md)逐项列明，不能被“loop太大”这一解释替代。

用户提出“不断增代码却无显著改善”需要拆开看：当前loop为209,531物理字节/4190行；当前dirty相对HEAD的LF规范化净差只有933字节/11行。这只比较当前HEAD与dirty，**不是整个重构的增长量**；早期HEAD不含当时完整dirty，未建立同口径历史全候选比较，不能宣称历次重构都净增某个数量。

## 2. 引用来源与公平比较

公开仓库按提交固定，下载28份相关源码、文档、测试和MIT许可证，逐一核Git blob SHA1及SHA256。只读访问公开GitHub，没有安装依赖、导入或执行远程代码，没有上传本地源码/会话/密钥。固定目录、哈希见[upstream-source-manifest.json](../../artifacts/s5-agent-reference-review01/upstream-source-manifest.json)。未读全库，不把抽样称全面质量审计。

| 仓库 | 固定提交 | 本轮重点 |
| --- | --- | --- |
| earendil-works/pi | 9df819de392d610c43d1aaa0830d56219a6321ff，2026-10-20提交 | agent-loop、Agent包装、类型、完整会话层/压缩/存储、循环及事件结算测试；15份 |
| shareAI-lab/learn-claude-code | ce8f9f186058939da54c9d6fead78dfb5d0fd6c3，2026-09-28提交 | 用户指定s_full、当前s01/03/04/15/16/17及说明；13份 |

| 文件/职责 | 字节/行 | 可作什么比较 |
| --- | --- | --- |
| 本项目loop.py | 209531 / 4190 | 通用控制、业务准备、确认、压缩、执行、质量/假设提示和发布适配混合 |
| Pi agent-loop.ts | 29513 / 949 | 通用模型/工具循环；不是完整coding-agent |
| Pi agent.ts、types.ts | 19748 / 613、21234 / 539 | 状态/运行结算包装及合同，未计入其循环文件 |
| Pi agent-session.ts | 162151 / 4428 | 上层会话复杂度仍存在，不能说小循环意味着全应用同样小 |
| 教程agents/s_full.py | 37785 / 779 | 旧12章capstone，不是当前全部实现 |
| 教程s15_integrated_harness/code.py | 128018 / 3326 | 当前累计机制示例，另有s16/s17专题 |

字节为原文件字节，行数含空行/注释、语言及换行不同，不作生产效率排名。教程README明确两条轨道及教学定位；它是第三方课程，**不是Claude Code官方源码或经同需求验证的生产实现**。引用其简洁思路，不能继承其生产健壮性结论。若以后直接移植代码，应保留MIT归属；本稿只建议责任/接口模式，不引入新框架依赖或TypeScript迁移。

主源：[Pi循环](https://github.com/earendil-works/pi/blob/9df819de392d610c43d1aaa0830d56219a6321ff/packages/agent/src/agent-loop.ts)、[Agent包装](https://github.com/earendil-works/pi/blob/9df819de392d610c43d1aaa0830d56219a6321ff/packages/agent/src/agent.ts)、[类型](https://github.com/earendil-works/pi/blob/9df819de392d610c43d1aaa0830d56219a6321ff/packages/agent/src/types.ts)、[完整会话层](https://github.com/earendil-works/pi/blob/9df819de392d610c43d1aaa0830d56219a6321ff/packages/coding-agent/src/core/agent-session.ts)、[教程README](https://github.com/shareAI-lab/learn-claude-code/blob/ce8f9f186058939da54c9d6fead78dfb5d0fd6c3/README.md)、[指定s_full](https://github.com/shareAI-lab/learn-claude-code/blob/ce8f9f186058939da54c9d6fead78dfb5d0fd6c3/agents/s_full.py)。

## 3. 当前核心债务：事实、风险与待核分开

| 具名对象 | 已核内容与把握 | 拟替代责任；不能扩大推论 |
| --- | --- | --- |
| loop._stream_analysis_loop:3383 与 _loop_impl:3863 | 两套循环分别调用主客户端、处理工具/恢复/收尾；结构重复，高 | 一套run_turn驱动，同步消费终态、流式转发允许事件；不是将原两套函数分别搬入两个文件 |
| _process_tool_calls:3140、_execute_tools_sequential:3618/_execute_single_tool:3673、_execute_tools_parallel:3782 | 多处重复准入、预算、上下文、执行绑定、结果/错误、回执及进度；并行版本ensure/record未传source_version，顺序传入；接口差异，高 | 同一工具调用内核，调度只决定串行/有限并行。版本去重的实际影响需用相邻新版反例核，不能直接宣称权限已绕过 |
| 并行submit:3850—3851 | lambda只绑定t=tc，没有绑定ctx；ctx是循环外层后绑定变量，延迟启动可取得后一个Context，或同Context重入报错；静态机制高 | 显式将每调用的Context/绑定作为参数传入共享内核。**本窗未证明发生**，不将它记为六场景失败的根因；实施时用受控屏障验证 |
| _record_turn_tool_result、准备/质量/假设方法和本轮标志 | loop共134个def节点（含嵌套等）；AgentLoop类62个self赋值属性名，包含服务/缓存，不是62种状态。全文件74不能误称全为AgentLoop | 确定性请求/预算/错误保留原所有者；删重复派生标志；业务产物投影代替工具名“已分析”推断。不得只包成大TurnContext而保持全部隐式依赖 |
| _is_analysis_quality_guard_candidate:2228 | 用_turn_tools_used与_SUBSTANTIVE_TOOLS交集跳过提醒；集合含record_analysis_plan等记录工具；工具名不能证明实际完成，高 | 原必要交付/真实产物判断是否缺项；不增加新的质量LLM。提醒是否触发的真实影响另测，不把此启发式当原窗唯一原因 |
| registry ToolResult:25 | 已有summary/data/artifacts/suggested_next分工；from_str保留原JSON结构，高 | 沿原ToolResult补足typed outcome和可用产品摘要，不新建另一个通用结果体系。真正问题是字符串错误、模型只见摘要/路径且仍需人工业务绑回 |
| publication/native.py，160159字节 | 大量生产者验证/产品适配集中，window05出现参数n当结果和类型/范围接不上，高 | 按现有生产者合同唯一拥有业务产品/核验；不能一刀删独立验证或读GET里的复算而无等价证明，也不把分文件当归属已解决 |
| SuspensionManager:220—271 | src/scripts未找到生产实例化，现存引用在旧确认/编码测试；当前resume走typed confirmation runtime，高但静态检索不证明不存在外部用户 | 作为条件退役候选：核CLI/外部导入/动态引用后删默认写helper，把UTF8及恢复断言转到真实确认边界；历史suspension原件与必要只读读取保留。不立即删公开类或旧文件 |
| _has_substantive_turn_evidence、_has_publishable_turn_evidence | 当前src/tests检索只见定义；写集合仍有调用，中 | 条件核动态调用后去掉无消费者的重复状态；不是为“减字段”删真正安全状态 |

本轮没有充分证明某整个算法家族“低可用可删”。可以定位的是**交付协议/控制责任低效、若干旧辅助接口疑似只为测试存在**。原结构汇总、比较、拟合、图表及存储已出现真实产物，应保留并核业务可交付性；假设、Python、表达续问需要重接职责；其余方法状态仍按具名证据，不因六场景失败全部降为不可用。

## 4. 能解决当前问题的借鉴项

| 参考与具体机制 | 本次建议 | 删除旧责任及所解问题 | 验证限度 |
| --- | --- | --- | --- |
| Pi agentLoop/agentLoopContinue共用runLoop；seq/parallel共用prepare/execute/finalize | **纳入R1/R4/R6**：一通用控制循环、一工具调用内核；会话、流式和同步只是适配器 | 删除双循环及多路守卫/错误/回执实现；减少修一条漏另一条，保证取消/失败/恢复同义 | 单核本身不解决scope和数值绑定，必须与R2/R3一起验证 |
| Pi transformContext→convertToLlm、prepareRequest在真正请求边界运行 | **纳入R2/R6**：原始历史/来源保留；从当前业务阶段生成唯一可恢复模型视图和本地frame | 替代各处拼系统提示、复写巨大schema、机械SHA回填；让真实发送内容可审计 | 不复制字节/4容量估算，不丢原推理协议字段，不让转写改变源/权限 |
| Pi content/details/structuredContent及isError分开 | **纳入R3/R4**，沿现有ToolResult，而非新增一层 | 模型获关键业务值/限制/引用，宿主保留完整原件；错误码不再从中文/英文散文猜；减少额外目录发现 | 新摘要不能替代原产品核验，模型看到数据仍不证明答案完成 |
| Pi Agent等待异步事件监听处理结束才idle；会话事件持久顺序测试 | **纳入R4/R5**：持久成功→产品可见/答案可见→终态，并核底层传输和worker关闭 | 删除多个入口自行宣布完成及error永久锁failed；早期工作台只显示已核产品 | 不用agent_end一词替代本项目流关闭/账本闭合，不继承自动续调 |
| 教程s01/s_full只有一个可读模型—工具循环，功能经同一派发点接入 | **纳入上述同核**：保留分析领域服务，循环只决下一控制动作 | 替代通用循环直接理解每个统计方法、质量模板、发布错误细节的责任 | 简单循环缺少本项目信任合同，不能直接替换成几十行while |
| 教程s16固定编排形状写在宿主 | **有限纳入R2/R3**：已明确选择的方法，其参数构造、原回执和业务产品装配由现有合同确定 | 删除模型重复填写内部选择器、SHA和相同业务范围；不新增工作流引擎 | 不自动执行模型未选择/用户未授权的方法，不另建Workflow工具/journal/第二DAG |
| 教程s17“模型想停≠目标已完成” | **只纳入原则**：以原必要交付和现有一次终审决定交付状态 | 删除“用了某工具/没tool_call就业务完成”的判断 | 不引入PromptGoalEvaluator，后者每次停止另调模型，会增加延迟/审核层数；不自动续跑付费请求 |
| Pi循环/事件结算测试以可控stream、工具和异步屏障覆盖真实公共边界 | **纳入测试整理**：同一事件轨迹核同步/流式等价，控制取消、落盘失败、乱序和ctx绑定 | 替换理想AppClient读内部state的完整正常链、各分支重复大场景；保留独立业务oracle | 这些离线替身也不能证明自然理解；原响应回放和单场景真实验证仍必需 |

具体主源：[Pi工具调用公共内核](https://github.com/earendil-works/pi/blob/9df819de392d610c43d1aaa0830d56219a6321ff/packages/agent/src/agent-loop.ts#L508)、[请求模型视图](https://github.com/earendil-works/pi/blob/9df819de392d610c43d1aaa0830d56219a6321ff/packages/agent/src/agent-loop.ts#L381)、[事件结算](https://github.com/earendil-works/pi/blob/9df819de392d610c43d1aaa0830d56219a6321ff/packages/agent/src/agent.ts#L559)、[教程固定流程](https://github.com/shareAI-lab/learn-claude-code/blob/ce8f9f186058939da54c9d6fead78dfb5d0fd6c3/s16_workflow_runtime/code.py)、[目标循环](https://github.com/shareAI-lab/learn-claude-code/blob/ce8f9f186058939da54c9d6fead78dfb5d0fd6c3/s17_goal_loop/code.py)。

## 5. 对既有R1—R6提案的收紧

原提案如果只加TurnProposal、frame、spec、binding、envelope、issue等名词，保留双循环和多路径，仍可能成为又一次堆叠。建议修改为：

1. **R1/R4/R6共用内核**：一run_turn事件迭代器，模型同步/流驱动均产同一完整响应边界；一invoke_tool处理准备、守卫、执行、原件和typed结果。同步API消费至终态，SSE只映射允许事件，确认恢复仍从同一runner起新请求。保留Python，不因参考项目采用另一语言/异步框架。
2. **仅四个有界策略边界**：请求视图准备；工具调用准入；原结果持久/产品投影；终稿提交。它们是原服务的固定内部调用，不是可任意改写参数/事实的hooks平台，不新建依赖注入/插件体系。具体失败与状态由原唯一所有者返回。
3. **拟议对象是责任视图**：frame为每请求本地不可变关联；BusinessSpec在原必要交付/计划中规范一次；ExecutionBinding沿原派发回执；ProductEnvelope落原ToolResult/回执产品；ToolIssue沿原错误结构。不额外保存五套可漂移的业务状态，也不把所有现有标志原样搬进一个巨对象。
4. **唯一停止权**：run的控制终态不等于业务完成，业务完成仍从原必要交付/AcceptedAnswer推导；全局身份/权限/未知在途问题优先停止。失败原件和未满足义务保留，同义务合法后继才解除其可恢复阻断。
5. **提前结果边界保持**：工作台只接受已持久并通过原产品核验的计算事实；不把Pi原始text/thinking stream直接公开成可信正文；终稿仍原一次审核/AcceptedAnswer。无法安全复用的产品核验暂不提前显示。

通用内核重构不声称减少所有业务模块。需要明确注销旧控制路径，旧会话仅只读；不得以兼容为由保留两套可执行新旧runtime。现有对外同步/流式API可适配同核，接口迁移仍需用户裁决。

## 6. 仅记录后续优化、或明确不采用

| 内容 | 当前判断与理由 |
| --- | --- |
| Pi完整coding-agent会话封装、通用扩展系统、教程多agent/teams/cron/MCP | 当前无证据证明是可信分析的短板；不引入框架/新调度服务，也不启用远端MCP |
| Skill按需加载及更激进的工具分组/缓存 | 项目已有tool_search/skill_loader；当前先按阶段收敛schema/结果。更细粒度缓存、跨轮分组可后续量测；不要把已有机制重新实现一遍 |
| s16完整工作流runtime、独立journal恢复和缓存LLM步骤 | 已有计划/任务/回执；再加会产生第二控制和完成来源。需要固定服务型任务时可另议，当前不采用自动恢复/复用旧调用授权 |
| s17额外完成评估模型与自动继续 | 与原一次审核和有界物理调用不符，本轮拒绝；目标满足看原业务判据，不再付费让另一个模型猜一遍 |
| s_full shell文本黑名单、宽松args处理 | 教学示例不能替代现有sandbox、来源/确认和权限，拒绝移植其安全边界 |
| s_full按文本长度/4估token、裁掉老工具正文后再付费摘要；s15 with_retry/反应式重试 | 不能保证容量/原件或调用上限；不采用，保留原容量门/原件/账本和无重试约束 |
| 直接复制Pi所有hook顺序/结果改写 | prepareToolCall先schema验证、beforeToolCall后仍可改参数；after hook可替换结果。对本项目必须最终参数冻结后重核scope/权限，事实产品不可被后置修辞改写；不照搬 |
| Pi批次所有结果terminate才停、自动follow-up/finishTurn继续 | 不是本项目全局停止策略；任一全局身份/权限/在途未知不能等全批都要求停；不得因此新增物理调用 |
| 强制loop小于某行数或把native分为十个文件 | 只可作维护性观测，不能代替责任减少、正确性和体验。当前不设人为代码行预算 |

## 7. 如何证明替换有效，避免再次只增代码

必须同时给出替换前后：

- **责任和代码清单**：主语义解释入口1、通用循环1、工具调用准入/回执内核1、业务定义所有者1、原一次终审；旧方法/分支调用图消失，不能只委托到原函数。统计整个生产改动集合（含新模块）的字节/行/重复控制节点，防止拆文件伪减量；保留必须的领域算法/校验，不强迫净负行牺牲能力。
- **离线替代证据**：实际主客户端到真实工具/产品/发布连接；少量统一事件轨迹、取消/落盘/并行Context屏障；原六场景失败的确定性跨接口反例。测试删除候选必须有独有断言/替代节点与前后结果；不让新理想夹具替新协议代签。
- **真实收益证据**：按R1—R6既定提案先另冻/另授权M05原前两提示，核12/120、真实表达变化、不重算、不虚报换源、产品/正文可见及刷新导出，记录全部调用/等待。原同前缀20调用/799.993秒为背景；目标≤7调用、60/120秒仍待讨论，不从小文件推出必然达标。首可用产品、正文、终态分别计时。
- **后续分母不缩**：试点成功后再核M02/M06等接口家族及所有原能力，最终完整离线、S4真实浏览器、正式同候选连续两次完整自然通过。诊断没有签正式S5的权力；任一未达项具名保留。

当前本轮仅E0：所有运行、测试、脚本、.env、HEAD与索引字节保持，未做动态复现或性能测量。索引原件、文档前件、当前代码指标和上游原文件归artifacts/s5-agent-reference-review01；不覆盖旧收据。原F5、D历史清理、65旧引用、旧索引原件、Windows symlink及全部具名方法/视觉/性能未核项继续保留，105退役不重开。
