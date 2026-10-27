# M05 diag03：真实诊断结果与参数合同断点

2026-10-21。当前阶段状态只归[唯一计划§10](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md#10-s5连续两次完整自然验收)。本批按用户精确授权执行；本收据不授权新调用、提交或推送，也不把失败回放写成自然通过。

## 本批结果

冻结SHA `d4ffe5f2e9d88d4d8238dbb26cd35212ba02644b230ee369421ba9e09625ae15`；D:/Project/Daily/data-agent、main@883297d、707完整文件/419源码/82项dirty执行期间全相同，原索引字节和.env不变。执行tmp/s5-refactor-diag03，原M05前两提示、原M01-sales.csv、原12条/amount总额120独立oracle；模型openai/glm-5.3、原端点/参数，12共享物理调用上限。远端MCP禁用。

| 项目 | 结果 |
| --- | --- |
| 业务 | **failed**；首提示未计算/交付12/120，无AcceptedAnswer；第二提示依赖blocked，未发送 |
| 真实调用 | 5主/0审核；5派发、5流正常耗尽、0失败传输、0预算拒绝、0在途 |
| 耗时/用量 | 调用区间58.918秒；逐次19.469/5.932/9.434/13.131/9.921秒；Provider报告prompt 48906、completion 3131、total 52037 tokens。无首个可用产品/接受正文时间，不称体验或性能达标 |
| 原审计 | ledger_closed=true；唯一持久failed终态，工具5声明/5答复闭合；内容与必需导出失败，driver退出0只表示按规程记录完毕 |
| 实际浏览器 | 同会话1e2126a5f989可见失败通知、工作台无已验证结论；刷新一致。没有早期已核产品/终稿/可导出的新接受答案 |
| 关闭 | PID19516/端口56838已关闭；7次未用额度失效；失败会话不续调 |

原件、授权全文、31证据变量、5对原请求/响应及每流SHA/块数、4份原计划提议、HTTP/会话/回执/审计、实际浏览器截图与AX均归artifacts/s5-refactor-diagnostic03；raw-real-run.zip与ended-manifest.json封存。诊断执行中未修改源码或oracle，未暂存/提交/推送。最初driver启动被自动审批以数据/目的地授权不足拒绝，尚无派发；只读核对用户引用申请的SHA、数据SHA及端点后，同一命令获自动审批通过。没有改命令绕过拒绝或产生额外Provider调用。

## 已确认的责任链

1. **工具可见性修复在自然请求生效**：前4次请求提供登记/发现；第4份提议成功登记describe_dataset。第5次实际SDK请求包含同一registry的describe_dataset定义，模型也实际调用describe_dataset。原diag02“计划已接受但下一请求没有方法”的宿主断点在本样本闭合；不能将本批失败写成该修复没有生效。
2. **机械登记仍消耗4轮**：第一份交付缺kind/local_ref被公开schema拒绝；第二份source_text把正文与文件行合并丢换行；第三份唯一原文却填occurrence=1，两次被原文门拒绝；第四份正文原文＋occurrence=0合法登记。原文定位门没有放宽，也没有人为补提议。
3. **计划已接受工具没有声明/实现的参数**：四份提议均携带method_parameters：`columns=["amount"]`、`include_dataset_stats=true`、`statistics=["rows","sum","missing_count","missing_pct"]`。公开plan_input_schema与内部analysis_plan_schema对method_parameters均只要求object；turns.accept_turn_proposal原样转交，已保存的原计划保留这三个键。
4. **模型本次实际遵守工具调用接口**：第5次工具定义仅声明必填name；原函数`data_understand.describe_dataset(name: str)`也只接受name。模型调用`{"name":"M01-sales"}`；loop._invoke_tool按已存method_parameters逐项比较，因缺那三个键在执行前报method_parameters/stop。实际工具未执行，没有业务计算回执。JSON schema没有additionalProperties=false，不能误写为schema已禁止额外键；照抄额外参数与Python函数签名仍不相容。
5. **宿主合同矛盾不能归为只需模型回填**：登记时接受了函数不能执行的参数，再由执行端强求逐字回填。取消执行比较或静默丢弃参数也会失去显式方法选择约束，均不能作为收口。业务所需rows/sum已在原necessary_deliveries中，不应再凭相似字段制造一组工具参数。

责任定位仅限原失败依赖：publication/turns.py的plan_input_schema与原子登记适配、analysis_plan_contracts.py的method_parameters合同、loop.py唯一内核比较、tools/data_understand.py真实函数及registry实际公开schema。没有重新开展全项目审计、猜模型reasoning或扩大到全部方法。

## 下一项具体取舍

建议以原registry方法合同为执行参数唯一所有者，替换“任意dict可登记＋执行时盲比”的两段责任：登记时核工具真实声明/实现的参数；不存在的参数在原事务内给typed错误且不留下半计划。业务指标/统计量仍归原BusinessSpec/交付，不能静默丢参数或按场景名特判。原算法、权限/来源/预算/确认及一次审核保持。

需要集中明确的实现边界是：合法已登记参数是否由宿主沿原计划绑定到唯一工具内核，取消要求模型再次机械回填；或继续要求模型复述，但在登记时就拒绝不可执行参数。前者更符合本轮替换重复责任的目标，但必须保留显式变更/实际调用差异的拒绝，不能以默认合并覆盖新取舍。参数本体及缺省行为须与真实工具同源；不是再补一条describe_dataset提示或理想固定夹具。

本批已按授权完整收口，不在失败会话自动第三次补调用、不自动改源码后复用余额，也不改oracle、缩分母或擅自扩大协议。下一项参数归属取舍以上述具体断点供裁决；不宣称diag01/02/03是同一行代码根因，亦不以重命名根因无限重置止损轮数。三批分别12/7/5调用，候选不同，均首轮失败、第二提示blocked，不能拼成通过。正式完整S5自然通过仍0；r05的27失败、r19的11失败、当前full-offline/完整S4未运行、确认恢复/其他方法/条件测试迁移和F5历史缺口均保留，105不重开。
