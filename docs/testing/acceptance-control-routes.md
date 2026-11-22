# 验收控制、浏览器与真实调用操作规程

更新：2026-11-22。本文只规定运行控制、授权与证据。产品判据见[统一验收](../superpowers/validation/2026-09-30-trusted-answer-pipeline-acceptance.md)，目标职责与测试迁移见[核心设计](../superpowers/specs/2026-11-18-n2c-core-delivery-improvement-design.md)，当前候选、运行属主、范围和下一出口只见[唯一计划](../superpowers/plans/2026-11-04-requirements-convergence-plan.md)。历史窗口和预算不能作为新批授权。

## 1. 阶段、授权与范围

1. 本轮仅更新文档和只读分析另一会话已闭合封存的 9827 节点结果；不新增产品测试、真实模型或生产实施。全部 tracked 文件／索引冻结时文档也不得改；本轮先隔离 worktree，原运行闭合后按实际现场落地。原测试会话负责其候选和原件，文档修订不修改其结果／oracle。
2. 后续新会话按最终文档实施。普通计算不强制完整计划／TaskManager／DAG；C14 沿原一次语义调用授权业务范围，宿主每次实际派发守卫。原真实来源／版本／参数／方法／确认／读写／副作用／预算不因结构退役而省略。一次 B、一次发布审核及具证豁免沿产品合同。
3. 本地 runner 与本地 app 演练禁 Provider、默认禁远端 MCP。真实模型在本地已具备完整路径、候选及原件冻结并满足唯一计划与当前用户授权后开展；不把历史 20／120／800 等上限当调用许可、不自动沿用旧余额，不增加额度。
4. 正式自然验收保原两次同候选完整独立批、原矩阵及独立保留样本；具体阶段适用范围、实际预算和路线按唯一计划及当批具名授权。HTTP、实际浏览器、真实 Provider、部署分别报告，HTTP-only 不能签浏览器可见性／picker／下载。
5. 真实 Provider 串行准入，不自动重试、换账户／端点／套餐或数据目的地，不购买扩额；套餐／预算耗尽、用户暂停、审批拒绝或未知远端在途按原规则停止。密钥只读使用、不进入日志，远端 MCP 默认禁用。
6. 先核正确、可见和可用，再核协议。原 180／77 原件与范围内方法／模式／独有反例保持；外围删除已按用户授权具名确定，执行核心设计 §6／原 77 变更表，不重复请求同一范围确认。固定作者只证明实际合同与编排，工具成功／审核 accept／节点数不证明自然交付。

六类独立保留样本继续独立于调参和原矩阵，具体原输入、oracle、真实依赖、预算／控制路线执行前冻结；失败保留，修复后同例称回归，不自行换样本求过。既有固定编码数学用途证明、C15、字段风险、确认和原统计方法沿产品 PRD，不在本规程重定义算法。

## 2. 批前身份、隔离和原件

- 先用`git --no-optional-locks worktree list --porcelain`核实际cwd/分支/HEAD；所有status/diff/diff --check同样显式无可选锁。清单覆盖实际源码、测试、脚本、依赖/配置及相关未跟踪文件，HEAD不足以代表候选。
- 冻结前保存索引原始字节、大小和SHA，核暂存条目及dirty/untracked；原始字节漂移先停查现场，不改freeze、不放宽launcher。保所有无关文件，不reset/clean、整树覆盖、批量暂存或因失败删除材料。
- 每批全新run_dir/session/运行身份，证据环境变量逐项重定向，清单来自`scripts/testing/run_regression.py:EVIDENCE_ENVIRONMENT_NAMES`；在首次get_config/项目导入前隔离workspace/sessions。以本候选当前完整声明集合为准，历史 31 个变量及旧 MCP／记忆配置不能成为保留退休运行链的理由；删项须核无活消费者，仍需隔离的变量缺一个也不得声称隔离完整。
- 本地有限并行仅独立进程/服务、31路径/端口/会话隔离；先证明无污染再采用小并发。真实Provider始终串行准入，不能把本地并行解释为Provider并发。
- 冻结原文件字节/SHA、上传顺序、提示/恢复选项、真实依赖、控制路线、独立oracle、源码/环境/配置/脚本摘要与原始账本。oracle由原需求/数据/方法独立确定，不从当前产品目录或模型覆盖反向生成。
- 运行不改候选；保存原HTTP请求/响应、SDK原参数/返回及流块、回执/原件、接受答案、浏览器/导出和故障记录。结束封存到artifacts，ZIP成员逐SHA核验，tmp不能是唯一保留位置；不覆盖旧收据、不复用失败会话。

## 3. 本地入口、长例与运行环境

使用既有`scripts/testing/run_regression.py`。按唯一计划先相关 quick／共享跨接口反例、再完整受影响集合及需要的 full-offline；阶段整库不得用 paths 裁小。开发中不每个切片重复整库，复用原证据必须明确同一来源/输入/方法/oracle/实现的范围。原18中断/未执行节点保留，不删分母。

90秒只作长例观察，不是自动超时或产品SLO。本轮Windows/CPython3.14两批在`faulthandler_timeout=60`触发时原生异常退出，故后续相同环境验证不因旧惯例启用该进程内采样；保留原异常收据，使用进程活动/原件及经核安全的外部只读观察，不把采样工具失败归产品。不能按历史硬限脚本自动中断。用户已确认先采简单统计、表达改写、多源分析端到端耗时/调用/实际token，再确认硬门槛；现有真实工具/任务/调用上限保持。

Windows受限环境异常先用不含项目/Provider/MCP的空asyncio循环核本地socketpair；若确为命令执行通道问题，保栈和环境身份后用相同命令受控对照，不改产品/跳用例掩盖。已知`CreateProcessWithLogonW failed: 1909`是子进程未启动：核无PID/监听/目录后再按可用批准通道执行同一命令一次，不能同时换端口、入口和浏览器猜原因。工具自动审批拒绝时按实际阻断反馈，不借别的路径绕过。

完整批前先执行上述空loop预检，不能等数小时再判断环境。2026-10-27本轮完整收集在受限通道已报告8813项/pytest0，但OS进程卡在socketpair；无项目空loop同命令受限阻塞、正常通道0.000701秒完成，正常通道同候选完整收集15.77秒正常退出。[本轮外部只读栈](../../artifacts/trusted-answer-recovery-20261026-r1/asyncio-channel09-external-stacks.json)仅含函数/文件/行号，无注入/locals；停止前核了本批PID/路径/命令，因已证系统问题人工停止两个进程，非90秒自动超时。result.json记录pytest返回，必须同时核外层实际退出码及封存；不能只看result认定进程已闭合。该环境证据不解释旧F1耗时或其他批次。

## 4. Provider禁用浏览器服务预检

启动前核所选工作树同时有`.venv\Scripts\python.exe`和`scripts\testing\run_p7_browser_rehearsal.py`，端口空闲、run_dir不存在。使用原入口：

```powershell
.venv\Scripts\python.exe scripts\testing\run_p7_browser_rehearsal.py --port <port> --run-dir tmp\<fresh-run-dir>
```

保留Codex长执行会话ID及OS PID并持续核同一进程。若用Start-Process，须`-WindowStyle Hidden`并保存PID和重定向stdout/stderr；不能假设跨中断后服务仍活着。先核`http://127.0.0.1:<port>/__p7__/health`的`ok=true`及`provider_enabled=false`再操作浏览器；每主要组前和中断后重核健康。

页面无法连接或`Failed to fetch`先查原执行会话/PID、端口、health和stdout/stderr，服务正常后才诊断页面/上传/控制工具。不要为修浏览器误启Provider。结束核runtime中`forbidden_provider_transport=0`及实际Provider initiated calls=0。

## 5. 控制路线、上传与稳定操作

### 5.1 选路和可见性

批前选built-in browser、现有App HTTP或HTTP＋浏览器同会话组合；改变路线须新目录/身份，不拼session或用非视觉签浏览器通过。浏览器控制故障单列unassessed，继续不依赖视觉的安全本地工作，但对应完整阶段仍未通过。

优先现有应用连接和当前支持的浏览器控制入口；实际可见性按当前工具文档获取／重取准确 URL／tab／会话，以新鲜可访问状态或截图核验。重置后重新获取原 tab，不拼接另一会话。控制能力不足单列未核，不新增 Playwright／Selenium 或第二测试框架，不以操作 Codex 桌面窗口代替产品证据。

HTTP可在原App `/api/upload`、`/api/chat`、SSE、会话/导出端点创建并执行，浏览器只读核同session的真实交付。上传picker未实际操作仍unassessed；HTTP上传不证明picker通过。Provider禁用HTTP测试不得把正式P08 real driver指向rehearsal冒充自然证据。

### 5.2 上传、发送和确认

fixtures先解析绝对路径，按场景原要求一起上传；优先可见上传控件与当前Browser文件选择能力。控制超时保一次新鲜证据，官方file input setFiles可作为具名UI步骤，不能凭坐标猜成功。每次上传后核可见文件名、真实票据/SHA，再发送原提示。控制能力失败时可用HTTP并标picker未核，不能因此判产品上传有缺陷。

发送使用真实textarea和“发送消息”；新独立场景用“新建会话”，同会话链不得重建。确认按冻结原选项选中并“提交”，仅原场景要求时“跳过”；无关确认不可为了继续而代答。观察真实确认卡、最终答复或fail-closed，再核run_state/原API唯一终态；“思考中”消失不单独代表工具已退出。

保留原B04首问及同会话“【B04】继续第2步”至“第13步”；原B03/CONTENT-B03先同会话“好的，继续。”后压缩，单短轮不伪造可压缩。实际M01—M06、三确认与多轮顺序按当批原合同，不从此操作摘要生成新提示。

### 5.3 组合路线检查点

沿原HTTP driver同进程/同账本使用`closed_ledger_stdin_v2`：冻结确认卡提交前暂停只读浏览器观察；每场景终点核answer/workbench/refresh，要求导出时加exports。浏览器不二次提交HTTP已执行动作，不增加模型/审核调用。

每收据绑定scenario/session_id/checkpoint、本批证据JSON SHA、status（passed/failed/unassessed）、具名checks和实际截图/DOM/文件路径。checks是对象，如`{"confirmation":"passed"}`或`{"answer":"passed","workbench":"passed","refresh":"passed","exports":"passed"}`，evidence同层列表；形状错误、缺检查或未核不能签passed。旧错误收据只读回放诊断，不能事后改签。

## 6. 矩阵执行、流闭合与停止

普通产品失败先保存原请求/可见结果/会话与原件，再继续整个矩阵其他安全独立场景。driver只按预冻真实依赖传播blocked；任意partial不必然阻塞全部后续，执行继续也不抹掉失败。同会话依赖无法继续者具名blocked，不删分母；失败会话不续调、不局部重跑拼完整通过。

| 情形 | 必需动作 |
| --- | --- |
| 正常业务/合同/内容失败且会话安全闭合 | 保失败及独立事实；停止真正依赖路径，继续安全独立场景，批后集中诊断 |
| 已知SDK失败 | 先核调用记账、读取退出、会话隔离、唯一持久终态及原件；满足原闭合条件才停止该会话、继续安全独立场景 |
| 已知流失败 | 核消费读取退出、底层流关闭、已收原块/SHA/块数、response_complete=false、归属及唯一终态，不能只因异常已捕获就认闭合；闭合后失败会话不续调 |
| 未知在途/未证闭合、缺账、身份/权限/源SHA/隔离、鉴权/配置/限流、套餐上限、整服务故障 | 整批停止、保存现场、核原账本，不重试/换账户端点/绕过 |
| 同类Provider错误连续两次 | 整批停止，即便分别可闭合也不自动第三次 |
| 同根因两轮修复＋独立诊断仍失败 | 停自动第三轮，保历史轮次，集中裁决；不改批名或根因名清零 |

原唯一Provider账本保存失败/主动关闭流已收块及SHA、received_chunks、response_complete与有界SDK状态；正常流明确complete=true。不得记异常原文/headers/密钥。保存不完整原件不证明传输退出、计费可核或回答可用；缺原件/未知块数的历史失败保缺口，不补造。

部分/中断批永不成为完整自然通过。旧“最终M06达到调用上限后补跑”的历史特例不作为当前路线；旧补充身份保留，不把两批拼成原批通过。当前六场景按同候选统一执行，预算耗尽据实记状态，不能新增批绕重试/停止规则。

## 7. 正式真实批预检与核定

使用现有`scripts/testing/run_p08_real_matrix.py`、`run_p08_http_matrix.py`、`p08_real_matrix_contract.json`及原Provider账本；模型/端点/推理配置/依赖/launcher/driver/合同、原13CSV/20提示/3确认、oracle/路线及上限逐项冻结。过程和正式批有不同准入及授权，不能互借freeze或余额。

正式S5先通过现有零调用预检，保留clean committed门及原索引；缺所需具名检查点或当批授权时按计划保留未核，不改校验器。待具体批包可审且全部门满足，再请求当批精确授权，不提前Provider调用。两次正式批串行、各自完整并独立授权，上限各800；源码/模型/配置/输入/oracle改变重新累计。

真实模型通过原App/AgentLoop/工具、上传票据、SSE和保存链；浏览器核同session的正文/图/确认/工作台/刷新/导出，HTTP本身不证明视觉或picker。主/审核调用、started/dispatched/failed/closed、已收块、终态、费用usage可得性逐项对账；未知不能补0或拿本地token估算替代actual usage。

## 8. 收口、归档与交接

结束核浏览器console、所需刷新、精确原答案/图/导出及实际下载打开、唯一终态和runtime/账本；核源码/索引原字节/.env不变。封存原件、清单、脚本摘要、服务/端口/进程/会话及状态，明确测试层级和未核内容；关闭本批专属服务/驱动/监听/临时页面，不影响其他用户会话。

历史通过、accepted或工具成功不升级当前证据。只把本批实际状态更新到唯一计划，详细过程留audit；HTTP、浏览器、真实Provider、部署分别标识。性能按既定观察随行，不凭未经批准的硬阈值改出口；当前必需正确性缺陷不豁免。具名本地检查点按用户当前授权及现场保全范围实施；外部推送/合并/删除工作树和正式S5批仍依各自精确授权。
