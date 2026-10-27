# M04 diag19-r1：真实两提示失败关闭

2026-10-22。唯一根D:/Project/Daily/data-agent，main，HEAD 883297dad3fb1197b403c558516f6d4a74162ecb。用户精确批准冻结SHA c9910c296023b1a4351d73f4e2d933c4557a7c03bb2c0d0943760526b52a2a98；本记录是执行收据，不另立实施计划，不授权新修复或调用。

## 授权执行、身份与账本

M04两原提示、两份原CSV、同一新会话c273ae2101fe，原launcher/HTTP driver与官方IAB组合路线执行。仅openai/glm-5.3、https://open.bigmodel.cn/api/paas/v4，原主/辅/一次审核共享20物理调用。实际8次（6主、2原一次审核），6条流共12849块、2条非流审核全部SHA及唯一终态核同；0Provider错误/重试/回退/续跑/在途。剩余12次失效，不继承任何旧额度。

822完整候选/492实现清单/237 dirty在执行前及关闭后逐SHA核同，79274字节原索引逐字节相等，.env SHA保持。31证据变量独立隔离，未改源码/测试/配置/原提示/CSV/oracle或历史接受答案。Provider密钥未输出/归档；远端MCP、暂存/提交/推送均0。Python本机进程24176和原驱动30552及端口56960/专属IAB页已关闭，Provider重新禁用。运行候选ZIP d4c10cad…保持；完整身份见candidate-before-closeout.json。之后只更新本收据、原计划/规程/交接及修复收据，当前收口身份另存，不能与冻结运行身份混用。

## 顺着用户链核到的事实

1. 首提示：describe_dataset分别读取v1 analysis/raw均成功，3行、合计50；原diag18父源stale_request_source不再出现。原SDK首次公开tool_search、describe_dataset、ask_user_question、submit_answer、rewrite_answer五项。三个合法工具搜索（多词读取/Python/预览关键词）反馈均0匹配，未调用行级/比较/假设工具。原一次审核接受4正文片段与整体覆盖，公开三种形态H1/H2/H3及证据、反证和未决说明；接受对象ans_76db40b96f0480f3ee02474db981874f8650656bd70f7a78ae3ddded1804c3f9。持久hypothesis_sets/evidence_records为0；有文字判断，但没有原请求所需可追踪假设/证据关系。
2. 原驱动在首轮唯一completed终态、业务answered和4调用闭账后自动进入第二原提示，未等待额外人工裁决；因此两提示确已执行。收口发现首轮领域记录缺失，不追溯把已执行第二轮改为blocked，也不拼其他局部重跑。原全部记录保留。
3. 次提示：v2 analysis/raw均成功，3行、合计30；没有调用当前分析换源操作，也未重判持久假设关系。原用户已要求新版本，正文却再把当前有效版本声明列为未决，两版并存而未完成原当前分析替换。原调用6返回普通正文没有工具提议，随后沿既有循环第7调用submit_answer；这两次均有原件，不删调用或称重试。
4. 第8调用为原一次审核，对3正文与整体均返回accept，但s4p0引用c_8db5346c814d57a099d1dae0（v2 amount 75%分位=10）不在该片段实际SDK evidence_refs枚举内。该事实在本次审核完整claims中真实存在，且同条审核的其他片段可引用它；不是伪造事实或跨会话引用。完整oneOf校验和逐片段集合差异保留于sdk-originals-index.json、bounded-content-findings.json，不能仅以“模型schema错”宣布根因，更不能由此改模型、补提示、搬引用或加审核。
5. 宿主把该核心事实正文降为未核，保留有效限制/条件建议及工具事实，三项当前业务义务partial。第二接受对象ans_c214b6af2daa9a92522e90e514fbae2957482777e2e972049e1e60f2383ac136存在，执行终态completed，但原驱动ordinary_errors具名列出三项unfinished requirements，最终本批failed。原审核的整体accept未代签被降级后正文的必要覆盖。

## 内容判据与浏览器

原独立CSV/Decimal oracle仍为v1三天10/20/20合计50、v2三天10/10/10合计30，单位未知。本次两版基本量正确且父子读取接通；不能因此签假设/新版本用户任务完成。按已冻结“必答遗漏直接失败”退出：首轮缺原假设审计关系，次轮缺当前替换/关系重判及保留后的核心解释，不以评分或原accept覆盖这些缺口，不事后加语义黑名单。开放措辞、n=3限制的准确性等质量争议保留原文与原一次审核，不加第二审核或临时固定答案裁决。

实际IAB在同会话核两答、原首答保留、50/30来源、原第二答部分完成；工作台展开8项当前结论同时见v1/v2来源、无假设关系及3项未完成。工作台Refresh与页面reload都恢复上述状态，console warn/error为空。浏览器checks为answer failed/workbench failed/refresh passed；failed收据SHA 800bc6b6f79bfb6907e46c7310da6500adfa8406a4106dc7604943ae3117d576交原PTY后驱动正常退出。刷新操作通过只证明持久可见，不把任务失败改签。picker、v2上传失败回滚负触发、其他18原提示与完整S4/S5未核；本次未执行未冻结的导出。

## 阶段与剩余责任

R2原换源实现的本地正向证据保留，但本次自然选择没有到达；R4竞争假设和审核引用域仍有具名未闭合；R6实际公开/发现/准入需对照原用户链和真实SDK审查。不能把最近的引用拒绝视为三者共同根因，也不能把换源/假设未达一概归为模型不遵循。R1—R6未整体签，所有旧测试迁移、原full02/完整S4失败、browser01失败及全部历史修复轮次保持。只完成本批诊断，不自动修复、重跑或开启下一额度。

原source-exit06必要83、publication07另21、扩展权限107通过/87项原同名失败、Provider禁用browser02均按原实现和输入范围保留；未重跑整库、不签新完整离线/S4。完整自然M05/正式S5仍0，正式S5仍需稳定同候选完整离线、完整S4实际浏览器及正式预检，再两批完整独立自然验收，各批精确新授权。

## 原件

持久目录artifacts/s5-native-diagnostic19-r1：精确申请/用户授权、freeze、完整候选ZIP/patch、原索引、31变量、原CSV/独立oracle、8次完整SDK请求响应及SHA/块数、持久会话与回执、实际AX/截图/console/failed收据、账本闭合、机械审计和收口身份。closed-run-originals.zip保存100文件，SHA fd6dc120974a71feebabc911dcc70f45f4b764b5e3d4297130639c8100ed8b3b；逐文件清单见closed-run-manifest.json。mechanical-audit.json的有限协议检查与自然任务失败分开，不以其局部绿项签完成；原件仅在本机封存，未送Provider。
