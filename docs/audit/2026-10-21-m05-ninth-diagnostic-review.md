# M05第九次诊断：首请求拒绝、原件收口及空schema合取纠正

日期：2026-10-21。当前执行/剩余工作只见[唯一计划§10](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md#10-s5连续两次完整自然验收)。本文保留diag09真实结果及其后的有界离线纠正，不是另一个计划或任何新调用授权。

## 1. 已批准身份与实际执行

用户在diag09精确申请后回复“确认批准，请实施”，批准冻结SHA `189ca11c695e5c479241cda127e6a36c58eebb23dfa8c9e9450cadb11309e314`、`tmp/s5-refactor-diag09`、M05原前两提示一次、20次主/辅助/原一次审核共享上限、冻结HTTP＋实际IAB路线及原停止规则。仅本批启用既有Provider；远端MCP、提交和推送仍禁用。原批准/原件在`artifacts/s5-refactor-diagnostic09/`，密钥不打印。

执行前核D:/Project/Daily/data-agent、main@883297dad3fb1197b403c558516f6d4a74162ecb，754候选文件/450项源码清单/137 dirty、完整快照/patch/SHA，原索引字节及.env，31变量、SDK环境与冻结全部一致。原索引SHA `2b8691221d067a471defc320b1a85a982c603c870aa798695e7322392fd3b10d`，.env SHA `497e58d367806da3838396a3c1af3bf8d77685b91a3a8a6793e742ee00c39a42`。实际PID16056/56853，服务根200、freeze规范JSON核同、原调用账本为空，随后原driver只发送首提示；新会话`cee649461059`。

| 实际项 | 结果 |
| --- | --- |
| 物理尝试 | 1主请求；0辅助/0审核/0重试/0回退 |
| Provider结果 | `BadRequestError`；SDK消息“API调用参数有误，请检查文档。” |
| 账本 | call1 started→failed；SDK调用已退出，未返回stream、无dispatched/响应块；pending 0 |
| 首提示 | durable failed，唯一turn_end；客户端5822.006ms观察到终态；Provider尝试约2.158秒 |
| 第二提示 | 依赖blocked，未发送，不续跑失败会话 |
| 分析交付 | 0分析工具执行、0AcceptedAnswer，无12/120产品；自然业务/开放内容质量无响应可核 |
| 原件与用量 | 请求SHA核同；冻结账本在stream产生前未捕获错误响应原体，明确保留缺口；tokens/计费用量未知，不补零 |
| 批次关闭 | 全局停止；服务/端口已关闭，无在途；19次未用额度失效，授权结束 |

这是参数/API层首请求拒绝，不能称自然主Agent再次选错计划，也不能称业务修复有效或无效。driver泛化报“账本missing/failed/denied/excess”来自原Provider失败停止门，不据此宣称账本原件损坏。已知失败事件闭合不代表原确定性审计通过：原auditor exit1，`ledger_closed`仍因dispatched0/failed1判失败，该失败原样保留。

## 2. 浏览器与原件保全

实际IAB查看同一会话，首提示与通用执行失败通知可见；工作台无已核结论。工作台Refresh、整页重载后仍为同一失败会话；没有点击重新发送、回退或追加提示。控制台warnings/errors空。初次Refresh定位时工作台处于折叠，定位无匹配；按实际可见“工作台”打开后只读刷新，未引起聊天动作。

原driver在全局停止处退出，没有抵达其visual checkpoint。另存`browser-observation.json`明确`post_global_stop_observation`，不补造driver确认或签通过；早期产品/导出因没有AcceptedAnswer记unassessed，不能把失败通知的导出当正式答案。截图/DOM、唯一账本、请求原件、会话和冻结共39文件归`raw-run.zip`及SHA清单。批次后的任何源码/文档改动前，`post-batch-frozen-identity.json`已证全部754候选、450源码、dirty、原索引/.env及封存文件未变。

## 3. 可复现的schema缺陷与置信边界

在零新调用下对比diag08和diag09原第一请求：模型、端点、max_tokens、timeout、num_retries、stream等非messages/tools参数相同。对真实SDK工具定义做JSON Schema Draft 2020-12元规范检查：diag08通过；diag09的`record_analysis_plan`及`submit_answer`均失败，消息`[] should be non-empty`，具体节点：

`turn_proposal → changes.items → deliveries.items → allOf[0].then.properties.business_spec.allOf = []`

原函数`business_spec_kind_constraints`去掉共享规则后无剩余，仍把`allOf: []`输出到真实SDK。这是上一轮字段合并引入的实现错误。宿主对实例做iter_errors/validate没有先check_schema，固定传输也没校验实际SDK schema元规范，故193项绿测遗漏了请求格式边界。这里承认可定位的生成缺陷，不能再次把本地绿测外推为Provider就绪。

Provider原报错没有定位字段，也没有原HTTP错误响应体；因此不能证明它只因该节点拒绝，不能另猜供应商子集限制或新模型参数限制。当前确定事实是请求定义不符合标准元规范，必须先纠正；修正是否被该Provider接受仍待新精确授权诊断，不能重用diag09或余额。

## 4. 已批准范围内的必要离线纠正

本次先停止/封存diag09，再沿既有合同所有者修正；没有修改业务oracle、参数范围、产物选择、发布/审核、错误恢复政策、模型或额度。新证据包`artifacts/s5-schema-export-repair01/`保留diag09原源码ZIP、原索引和修改前函数字节。

- 原`business_spec_kind_constraints`只有确有剩余规则时才输出allOf；无剩余时省略这个空合取。共享约束仍由原外层schema拥有，未过滤未知字段或放宽业务条件。没有新增适配层、Provider提示补丁或运行重试。
- 在现有`test_s5_request_tool_contract.py`加入首阶段/已登记两个参数分支，通过真实AgentLoop→LLMClient→捕获的SDK tools做元规范检查。旧实现red01两项均失败；修正后和原相关15路径/节点一起quick01 **195通过/0失败，59.56秒**，包含原M05两轮/纠正/实际冻结容量。运行中候选核同，Provider/远端MCP0。
- 独立`schema-equivalence.json`核14种交付kind和5个公开阶段/通道定义；新定义逐结构等于旧定义仅省略空allOf的结果，全部元规范有效。它证明业务约束未改，不证明自然语义或Provider供应商支持。
- 上次browser21有限链只在同一运行/业务判据/产品/审核/持久化/JS未变的范围复用；本轮未重跑真实浏览器正常链，不写成新浏览器绿灯。diag09失败截图保留，不能用旧截图替换本批失败。

相关quick不是完整full-offline。此前439项261过/178失败、833项808过/25失败、完整S4及其他家族/历史缺口仍保持。没有删除测试/方法、重开105或实施性能A/B/C。

## 5. 停点和下一次反馈

保守沿同一公开合同链计账：diag08后的功能责任集中收口记第1轮，diag09后空allOf必要纠正记第2轮，不因API层错误换名重置。下一独立精确诊断若仍暴露同类合同不收敛，停止自动第3轮，提交被否定假设和具体替代方案供裁决。

有限本地出口仍成立，立即准备`tmp/s5-refactor-diag10`原M05前两提示、20次共享物理上限的新冻结和零调用申请，详见`artifacts/s5-refactor-diagnostic10/authorization-request.md`。没有新Provider调用、远端MCP、提交或推送授权；diag09的19余量不可转用。该诊断仍不签全部R1—R5、完整M05或正式S5。
