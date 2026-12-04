# Q17 阶段 A 原件索引

[清单](manifest.json)给出每件原件的原位置、字节数与 SHA-256。普通文件从当前目录相对读取，压缩件按 `archive` 和内部 `file` 读取，校验的是解压之后的原字节。快照内的历史相对链接以清单记录的原目录为基准。

| 用例 | 可从 Git 取得的记录 | 原件边界 |
| --- | --- | --- |
| T1 S1b 制图失败 | [S1b 样本](samples/project-S1b.json)和 [SDK 请求观测](s1b/requests.jsonl) | 应用层模型结果、工具参数、失败和终态；原 SDK 响应流及成功修正后缀未采集。 |
| T3／T4 S2 拟合修正 | [S2 样本](samples/project-S2.json)和 [候选、已保存答复以及拟合回执](s2-origins.zip) | 有原候选、已保存裁决及拟合明细；完整 SDK 审核包未采集。 |
| T10 Flash 中止 | [原问](flash/prompt.txt)、[独立复算](flash/oracle.json)、[派发账本](flash/provider-calls.jsonl)和 [SDK 流块](flash-sdk-responses.zip) | 保 8 次原始 SDK 响应记录。第 9 次未派发。原运行没有终稿审核或正式答复。 |
| T7 既有省钱卡会话 | [本地原件摘要](manifest.json) | `e0175d7bba5c` 原会话、正式答复、候选及含行级用户标识的工作簿保存在原工作区。同摘要定位，回放可从源工作区读取。留存源工作簿同样按清单从原工作区定位。 |

[原样本索引](samples/index.json)保持业务诊断当时的字节。其 `status` 记录运行状态。正式交付程度以实际存储的答复为准。[原阶段 A 测试入口](../../../superpowers/specs/2026-12-04-stage-A-stop-loss-execution-design.md#6-测试设计)继续由[Q17-DELIVERY](../../../superpowers/specs/2026-12-03-analysis-delivery-stage-design.md#q17-delivery-execution)承接。

## S2

`s2-origins.zip` 中的候选原稿有 17 个 `sections`，其中 13 个是文字段，另 4 个是结构化声明。正式保存的 `answer_d7357a8719c73dc4975221c6.json` 有 33 条 `render_trace`。28 条接受，`s3p0`、`s6p0`、`s9p0` 三段因修正被拒而扣留，`s8p0` 是未保留的标题。其余一条是请求级记录。原稿少四段，`requirement_outcomes` 为 `partial`，运行结束并保存了部分答复。三个数值修正及另一个组合问题可从同一正式答复的 `issues` 追溯。
