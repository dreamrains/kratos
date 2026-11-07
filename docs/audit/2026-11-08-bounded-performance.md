# P4 后有界性能计量（2026-11-08）

执行边界和当前阶段只见[唯一计划 §7](../superpowers/plans/2026-11-04-requirements-convergence-plan.md#7-唯一当前状态与下一出口)。本次沿 §4.5 先计量授权原件读取和完整请求分词；未启动全量，没有生产缓存改动，也没有测试删除或 skip。

接管树为 `.worktrees/n2c`、`claude/n2-protocol-20261106`，HEAD `da4dcdec1cae0e3e86ff39f55cd40cf3048fe8ff`，索引/dirty/untracked 均空。相对 `054e46f4b67a13b28cc2f32c17013e303550cfd8` 无 src/tests/scripts 差异。r6 的77项封存文件逐 SHA 复核，源码、21项指定输入与配置摘要匹配；本次文档HEAD不倒签为r6候选。未改r1—r6封存；diag16/19/20精确历史重放及旧字节读取仍未验。

## 输入、入口和观察

原件在 [performance-20261108-r1](../../artifacts/performance-20261108-r1/measurement-summary.json)。通过本树Python和 `scripts/testing/run_regression.py quick` 精确收集6节点，再以同一 expected-collection 分别执行无探针和有探针批；独立运行目录、31项证据路径，Provider/MCP均禁用。

6节点为 `test_execution_authorization.py` 的原 pre/main/post 共享物理账本 `[3]`、原件/根身份变化拒绝4参数，以及 `test_m02_bounded_semantics.py` 原正常HTTP `[False]`。探针只包装现有函数和原件读取，不改结果；记录调用者、原件/完整payload摘要、UTF-8体量、message/tool/response_format体量与分段耗时。嵌套计时不能相加。

| 观察 | 6节点合计 | M02正常链 |
| --- | --- | --- |
| 授权原件实际read_bytes | 131次 / 15,778,141字节 / 0.10994秒；11种内容，120次重复内容 | 66次 / 7,952,736字节 / 0.0248秒 |
| 完整授权_current_record核验 | 73次 / 0.40336秒 | 34次 / 0.1913秒 |
| 授权encode | 3,440次 / 0.15442秒，含合同/代码/当前根等，非全可删 | 未将重编码等同可移除核验 |
| 完整payload序列化 | 46次 / 1,678,745字节 / 0.01993秒；32种内容，14次重复 | 20次 / 1,230,292字节 / 0.0152秒；5次重复 |
| 实际本地o200k_base分词 | 46次 / 0.17413秒 | 20次 / 0.1238秒 |

探针显式记录、摘要及体量统计耗时约0.01995秒，不含包装调度、时钟与可能的间接扰动；这不是探针总成本上限。无探针runner18.975秒，有探针14.905秒，冷/热初始化与调度不受控，差值不能认作负开销或提速。分段均为有探针观察，完整原始行保留在封存profile.json。

本组重复确实存在，但M02全部授权核验和全部分词合计也仅约0.315秒，必要检查仍不能移除。实际可优化部分更小。本轮据此停止性能延伸，不引入缓存；没有生产前后收益或Provider提速结论。其余四类候选不自动升为N2前置。

读取口径补充：131次是实际授权目录read_bytes的观测并集，包含写后回读和测试作者自身读取，不全等于可删的生产重读；其中117次通过授权owner的_read_original进入。内容相同也不自动证明权限检查可省。

## 固定作者首处偏离及复验

两个基线批均为5P/1F。失败节点的3笔物理调用已经完成并闭合；第三笔原SDK响应有合法 `submit_review` JSON正文，却被测试传输强制写成 `finish_reason=tool_calls`，当前审核按原守卫拒绝 `typed_audit_required`，最终answered断言失败。这是作者传输失配，不能改生产接受条件，也不能把基线失败倒签通过。

仅修改原测试的ModelResponse适配：实际有tool calls时保持tool_calls，否则保作者原finish_reason。原预算/目的顺序/不重试/无回执/answered断言全部保留。随后精确收集并执行38节点：原账本3种额度、原变化拒绝4种、原M02正常HTTP以及现有完整请求预算文件，38P，0F/0error/0skip，pytest17.33秒。包括大system/tools/history/response_format、输出额度变化和离线tokenizer边界；固定作者不签自然语义。

收集、两个基线（含原失败）、38节点收集/复验共5个闭合运行已逐成员SHA封存到同目录ZIP及manifest。原基线前后HEAD、索引、源码、输入、配置均匹配freeze；测试适配修正另记录身份，不覆盖原冻结。

测试删重节省：本轮未做。生产墙钟收益：本轮未改生产，未建立。Provider响应：本次性能计量未调用。全套时长：未测，保留N4。后续N2自然结果另记，不从这些本地秒数外推。
