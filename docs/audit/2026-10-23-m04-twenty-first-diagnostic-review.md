# diag21-r1：M04首轮部分完成，真实诊断失败关闭

2026-10-23。用户精确批准冻结SHA **f89afd2791917283bcc85d490733cc26c6a15b94367c560e31062e128f7c05b3**，只执行M04原两提示一次真实诊断，最多20次共享物理调用，按冻结HTTP＋实际浏览器路线及停止规则执行。不重试、不回退、不续跑，远端MCP/提交推送禁用。本文件是本批审计收据，不是第二实施计划。

## 实际结果与授权闭合

| 项目 | 本批实际证据 |
| --- | --- |
| 唯一根/分支/HEAD | D:/Project/Daily/data-agent；main；883297dad3fb1197b403c558516f6d4a74162ecb |
| 执行候选 | 828完整候选/494实现清单/243 dirty，启动前、执行中及服务关闭后逐SHA核同；HEAD不代表完整候选 |
| 原件与环境 | 索引79274原字节保持，SHA 2b8691221d067a471defc320b1a85a982c603c870aa798695e7322392fd3b10d；.env只核SHA 497e58d367806da3838396a3c1af3bf8d77685b91a3a8a6793e742ee00c39a42，不复制/打印密钥；31证据变量先隔离 |
| 批次/会话 | 全新tmp/s5-native-diag21-r1，端口56967，会话3f95e345fe9b；原HTTP driver交互PTY及同一账本 |
| 真实调用 | **5/20**：4主、1原一次审核；4流/13,326块全部完整，5个started/dispatched/唯一settled，0 Provider错误/重试/回退/在途；13个工具提议均符合各次实际SDK schema |
| 原提示到达 | 首提示执行，唯一turn_end/completed；产生1接受对象，但7项outcomes为5 answered/2 partial，原驱动session_business_failure；第二提示/v2上传blocked，另18原提示未执行，不删20提示分母 |
| 原一次审核 | 第5调用，5个开放片段＋原请求覆盖共6项决定：5 accept/1 reject；整体覆盖accept、required_operations=[]（首轮独立任务）；没有新增审核或人工补签 |
| 实际浏览器 | 同会话首答、19项当前产品、2项待验证、partial说明、Refresh及页面reload已核；answer/workbench failed，refresh passed，无页面warning/error；failed收据SHA回传原PTY |
| 关闭与封存 | 服务7476、驱动13948、监听及临时IAB页均关闭；**94运行原件**及每件SHA封存，15余量失效，Provider重新禁用 |

原openai/glm-5.3、https://open.bigmodel.cn/api/paas/v4、max_tokens65536、宿主600秒/HTTP670秒、上下文1000000/输出容量128000/tokenizer=null及one_shot/SDK重试0保持；本批仅首份原合成CSV实际上传，原始3行10/20/20、合计50，未发送第二提示或第二份上传，更未发送其他11场景CSV内容。两份冻结原CSV的独立csv/Decimal原oracle与原SHA保持，v2三行10/10/10、合计30仅作未执行的原输入，不签自然证据。

## 完整原文到宿主完成判定

主1实际preview_data、describe_dataset及tool_search；主2提出三项描述性竞争候选，选择analyze_time_series及两组逐日compare_periods；主3实际保存4条EvidenceRecord；主4submit_answer。候选/方法未由测试脚本预定，也没有沿用上批固定响应。原主请求、实际SDK schema、完整响应/流块及工具反馈均保留。

原一次审核接受数值结论、拟合方向与严格逐日上升的区分、未决限制和条件建议；拒绝s21p0方法说明，理由为“保存4条”与支持/反证/冲突分类计数的关系及执行依据不足。**原件实际存在4条证据记录**，类别可以存在多关系，本收据保留审核原文，不把审核reason当作已证实的算术错误或根因。该拒绝片段未进入正文，其余4开放片段保留。原覆盖裁决明确说剔除该片段后仍完整覆盖原请求，并accept。

真正触发原driver停止的对象是宿主登记的analyze_time_series子需求rq_d4987a6db7789e5f7b30及原请求根rq_4f3145bb0e5f9e7064ce：该生产者登记**9项necessary_deliveries**，window_comparisons、change_points、autocorrelation、seasonality四项被实际产品标为evidence_insufficient，沿子项和根传递为partial。原用户要求描述性竞争假设及支持/反证/冲突/未决，并未单独请求滑窗、变点或季节性检验；选用该工具后，宿主将其附带输出全部纳入必需分母。3点不足的限制本身有真实来源，是否应据此阻断原任务的边界暴露为本次有限复审对象，不能以“多收数据”或换模型代替归责。

上述链由原请求、SDK主2参数、实际声明、回执、source_snapshot.pending_deliveries及原覆盖决定共同证明，不从最后失败reason猜根因。直接相关所有者是native.py的时序输出/产品缺口、原生声明与需求事务及原完成聚合；本次没有改源码、参数、oracle或退役这些必需项来追溯签通过。

## 独立的假设命题/判据/公开关系矛盾

主2第二候选原文是“严格逐日上升（09-01 < 09-02 < 09-03）”，输入decision_rule.predicate却为changed。主3保留了支持与反证提议及拟合方向的口径冲突，主终稿和原审核都明确指出20=20，严格逐日上升被反证。

宿主公开产品c_5b3c4f45e7c5271f76b59e15却把该候选标为**supported**，derivation.predicate=changed，实际evidence_id=84b04ffe51及trend.slope回执为依据；实际接受正文与工作台均显示“受当前结构化测量支持”，与保留正文中的“H1严格逐日上升被反证”并存。独立Decimal序列10/20/20不满足严格单调增加，属于可复核的命题—证明不一致，不能归为模型措辞随机或靠句子黑名单修复。

相关原所有者是hypotheses.py的changed方向关系投影及native.py的hypothesis_relation事实生成/公开标签：真实测量证明“变化/总体拟合方向”，不能据此授予整个更强候选命题已获支持。原审核此次接受了开放解释与整体覆盖，但未消除宿主自动生成产品与正文之间的矛盾；不追加一次审核改判。本批保留这个反例，尚未实施具体替换设计。

两项问题必须分开：四项时序缺口是本批首轮被停止的实际完成门；假设命题矛盾是同时真实可见的内容失败。局部方法说明被拒不是该完成门的根因。diag20同业务换源问题的第二轮在本批未到达，**不能据diag21给其修复签自然通过，也不能判其修复已失败**。

## 浏览器、原件与后续边界

官方IAB从首轮提前产品开始观察，记录v1记录数3/合计50及“答复尚未完成”；终态后核原接受正文、19/19产品、2项待验证、H1受支持矛盾、partial、Refresh/reload及console。冻结收据answer=failed/workbench=failed/refresh=passed，总状态failed；没有手动发送第二提示或点恢复。截图/AX均在原运行ZIP内，实际failed收据通过closed_ledger_stdin_v2回传同一驱动。

原机械audit_run_dir结果保存，不能替代本批实际内容/完成失败。调用/时长仅观测，不改模型、输出容量、截止或推理参数。辅助报告曾有路径替换断言、读取compact ledger不存在pending字段及收口身份不存在head字段的KeyError，均无Provider调用、源码变化或服务重启；分别用原started/dispatched/settled事件和原_git_head重核，原紧凑摘要及失败辅助快照保持。

artifacts/s5-native-diagnostic21-r1/closed-run-originals.zip的94原件SHA为**5af881d9e3efb0277f1e9251e39d9a723dd9ce72d6faaad510b15ab1939012b1**；closed-run-manifest.json逐原件字节/SHA、sdk-originals-index.json、closed-ledger-proof.json、delivery-owner-chain.json、bounded-content-findings.json、candidate-before-closeout.json及service-closed.json可复核。冻结/授权/日志/索引原字节另保留在同一持久目录。先封存执行候选，再仅更新本收据、唯一计划、操作规程和交接；收口后候选另存，不覆盖冻结。

原93项quick及Provider禁用browser02保持各自有限范围；本次真实反例暴露其自然覆盖边界，不改签原本地证据，也不拼接为两轮自然通过。后续只应在原需求/PRD/唯一计划内有限复审“必需交付范围”与“候选命题—结构化判据—已核关系”的原所有者责任；历史修复轮次、diag18—20及本批失败保留，沿§10.3判断集中裁决，不按新errorcode清零或自动第三轮补丁。本批未授权新修复/新Provider批次，不自动冻结下一批或续用15余量。完整离线、完整S4、正式预检及同候选两批完整自然S5门槛不变，完整自然M05/正式S5仍0；远端MCP、提交和推送继续禁用。
