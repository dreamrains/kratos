# 可信回复恢复实施：目标与来源索引

更新：2026-10-27（10-26建立）。本文是上下文恢复入口和来源索引，不是第二份执行计划。实际状态、下一步和阶段出口只见[唯一计划](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md)。用户本次明确要求整理详细计划、记录原始三主题需求及PRD，随后开始实施。

## 1. 压缩后首先恢复的目标

保留VP/IC/CP全部180行为、全部既定能力和原数值/权限/方法边界，恢复可信及时的验证反馈，完成共同合同的全调用方迁移，再证明自然任务正确、完整、可见、可用。2026-10-27最新裁决：性能改进为随过程实施的非强制项，不影响验收或阶段；不把性能目标重新加回前置门。测试数量、局部绿包、代码落地和历史通过都不是完成依据。

- VP：有依据的计算、解释、竞争假设和条件建议可交付；无依据事实/因果/外推/验证等级升级仍拒绝，不能以一概拒答代完成。
- IC：完成全部原问题，只询问影响结果的真实业务歧义；有效决定在原范围复用，确认不代计算、权限或方法证据。
- CP：已完成的有价值结果完整进入答案；原数值、范围、限制、图表、保存、刷新和导出一致；表达变化不能改变事实。
- 性能：小数据链耗时继续记录、随过程优化，依10-27最新裁决不阻断验收/阶段。测试准确反馈、原件与正常闭合仍必需；不为速度跳过权限或扩大预算。
- 原行为保留与旧内部机制退役分别判断；真实MCP、部署、自然Provider和正式S5分别保留授权/证据边界。

## 2. 原始三个主题及不可变原件

这里“原始”指重整前保存的主题计划/设计/验收原字节，不是最初用户消息逐字稿。10-10归档保存当时累计版本及dirty文档；旧阶段命令、机制和通过状态不能直接恢复执行。

| 主题 | 当前需求基线 | 原设计及验收追溯 | 唯一行为分母 |
| --- | --- | --- | --- |
| VP价值保留 | [09-06计划](../superpowers/plans/2026-09-06-analysis-value-preservation-plan.md) | [设计](../superpowers/specs/2026-09-06-analysis-value-preservation-design.md)；[验收](../superpowers/validation/2026-09-06-analysis-value-preservation-acceptance.md) | 84：I12/S8/N12/C8/E10/H12/A8/U8/B6 |
| IC意图澄清 | [09-07计划](../superpowers/plans/2026-09-07-intent-clarification-plan.md) | [设计](../superpowers/specs/2026-09-07-intent-clarification-design.md)；[验收](../superpowers/validation/2026-09-07-intent-clarification-acceptance.md) | 56：Q14/R10/L6/M10/O4/S6/B6 |
| CP内容表达 | [09-08计划](../superpowers/plans/2026-09-08-answer-content-optimization-plan.md) | [设计](../superpowers/specs/2026-09-08-answer-content-design.md)；[验收](../superpowers/validation/2026-09-08-answer-content-acceptance.md) | 40：AC01—40；CR-01—07内容要求 |

这九份同名文件的历史原字节均在 docs/audit/archive/2026-10-10-plan-reset/ 下保持原相对路径。逐SHA见[16成员清单](archive/2026-10-10-plan-reset/manifest.json)；CP另有[表达合同原件](archive/2026-10-10-plan-reset/docs/superpowers/specs/2026-09-08-answer-presentation-contract.md)。

本轮已核当前统一验收仅§7精确180唯一ID、源行逐条命中10-10原验收，前四栏与10-25前像逐字相同。其他章节再次引用同ID不增加分母；CP历史执行表重复40ID也不变80项。[本轮来源/编号核验](../../artifacts/trusted-answer-recovery-20261026-r1/source-manifest.json)记录实际SHA及适用性。

## 3. 规范分工与优先级

| 来源 | 唯一职责 |
| --- | --- |
| 当前明确用户裁决及[AGENTS](../../AGENTS.md) | 当前授权/边界，最新明确用户决定优先 |
| [产品PRD](../product/data-agent-product-requirements.md)、[发布PRD](../product/trusted-answer-publication-requirements.md) | 用户能力/方法和可信交付行为 |
| [设计](../superpowers/specs/2026-09-30-trusted-answer-pipeline-redesign.md) | 原请求/确认/执行/产品/发布/历史的责任合同 |
| [统一验收](../superpowers/validation/2026-09-30-trusted-answer-pipeline-acceptance.md) | 原180、独立oracle、全部能力/模式和内容硬门 |
| [唯一计划](../superpowers/plans/2026-09-22-analysis-agent-trust-reset-plan.md) | 唯一状态/顺序/退出/下一步 |
| [操作规程](../testing/acceptance-control-routes.md) | 进程/31路径/原件/浏览器/Provider闭合 |
| [原180映射](2026-10-10-original-behavior-map.md)、[原77能力](2026-10-10-capability-coverage.md) | 历史追溯，不是当前通过状态或第二任务表 |

10-25规范统一前八文档见[归档](archive/2026-10-25-contract-unification-r1/manifest.json)。本次改写前完整862文件、原计划/AGENTS/规程/交接见[候选ZIP](../../artifacts/trusted-answer-recovery-20261026-r1/candidate-original.zip)、[baseline](../../artifacts/trusted-answer-recovery-20261026-r1/baseline.json)及索引原字节。.env只记摘要，不归档密钥。

冲突按最新用户裁决、现行对应职责规范、可核原行为处理。历史审计中的“当前/下一步/已完成”只属当时身份；遇真实产品、方法或权限取舍给原件和备选，不能改宽测试或按散文猜事实。

## 4. 有价值分析与适用边界

| 来源 | 保留价值 | 不继承的结论 |
| --- | --- | --- |
| [核心流程复审](2026-10-21-core-flow-and-interface-review.md) | 原请求到工具/原件/公开答案的失配位置，非业务往返成本 | 旧分类/计划入口、旧批状态 |
| [参考实现](2026-10-21-agent-reference-and-core-debt-review.md)、[原生提议设计](2026-10-21-proposal-entry-replacement-design.md) | 同一循环/工具内核；原生工具合同；身份/权限由宿主核 | 上游质量背书、照搬框架、宽松修参/重试、秒级承诺 |
| [提示与发现](2026-10-21-prompt-and-tool-discovery-review.md)、[同源实施](2026-10-21-contract-and-prompt-convergence-implementation.md) | 一个主角色，SDK/搜索同源，清除结构提示冲突 | 3/9→7/9小样本不等于自然成功率或耗时，旧schema字节不作当前指标 |
| [R1—R6提案](2026-10-21-r1-r6-refactor-proposal.md)、[共享责任设计](2026-10-23-shared-responsibility-replacement-design.md) | 原义务/执行产品/正文/完成分权；原回执、同次审核；旧重复执行责任退出 | 静态接线等于全迁移；旧公开planner/选择器；弱changed升级完整命题真值 |
| [10-25独立评估](2026-10-25-trusted-answer-independent-assessment.md) | 证据外推、迁移与验证债务的反证、Git对照 | 当时候选状态直接当当前状态，须核实现SHA |

已落地结构值得保留：sync/stream/resume共用_run_events，工具共用_invoke_tool；模型不反复抄宿主身份；必要结果与可展示产品分开；完整原件与模型视图分开。边界内部仍可因正确性/成本失败而替换，不能用迁移名称给实现免责。已批准C14前置许可，旧“没有前置调用”的成本推论退出。

## 5. 压缩后恢复步骤

1. 读本页、AGENTS、唯一计划和最后实施收据；只从计划实际状态恢复，不从历史下一命令恢复。
2. 核cwd/worktree/branch/HEAD、全部dirty/untracked、索引原字节和.env摘要；HEAD不足以界定候选。
3. 核本树冻结验证进程；运行中不并发修改候选。
4. 核最新C21—C24：两处限定作者修正、D10收窄身份谓词、具名本地检查点及有门槛的前移自然开发反馈已批准；性能无阻断硬门。真实调用原预算/止损及正式S5每批精确授权继续，不能借此批准跨快照缓存或未知权限变化。
5. 取唯一当前工作包/文件所有权，保原输入/oracle，先证明测试到达原目标。
6. 用既有runner、独立进程/短目录及全部31变量；局部/完整离线/HTTP/浏览器/自然Provider/部署分别签证据。
7. 回写唯一计划与具名收据；同因两轮历史不清零，不以新批名重试、局部拼通过。

full10漏计37个PASS的[更正](../../artifacts/trusted-answer-recovery-20261026-r1/full10-corrected-node-ledger.json)不覆盖旧记录。full88原8798分母保留6331 PASS/212 FAIL/1 SKIP/1 ERROR、1未闭合/2252未执行，无最终JUnit/退出码；[闭合说明](../../artifacts/trusted-answer-recovery-20261026-r1/full88-closure-clarification.json)与[原件逐SHA清单](../../artifacts/trusted-answer-recovery-20261026-r1/full88-original-members.json)不签通过。核查时原进程已不存在，实际终止0个，退出原因未知。
