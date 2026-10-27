# M05 diag16-r1：两提示功能链通过，封存候选文档漂移

2026-10-22。用户精确批准freeze SHA `da808731e5148095f45a7659c5545b626bfcd301f4bca58406cf6d2c067f60df`，仅原M05前两提示一次真实诊断、20次共享物理调用、冻结HTTP＋实际浏览器路线。不重试、不回退、不续跑；远端MCP、提交、推送禁用。

**结论分开记录：两原提示的真实功能链通过；完整候选封存一致性未通过，不能签“冻结候选一致通过”。** 本批已结束，5/20次调用（3主、2原一次审核）全部闭合，无Provider错误、重试、回退或在途，15次余量失效。专属服务/驱动/临时浏览器关闭。完整M05和正式S5通过仍0；历史失败和修复轮次不改签。

## 执行与实际交付

唯一根D:/Project/Daily/data-agent，main@883297dad3fb1197b403c558516f6d4a74162ecb。授权前完整预检、授权后检查、服务和driver上传前均核同809完整候选/488实现清单/194项dirty；原192项保留，索引79274原字节/SHA `2b8691221d067a471defc320b1a85a982c603c870aa798695e7322392fd3b10d`及.env摘要保持。31证据变量先隔离；模型openai/glm-5.3、端点https://open.bigmodel.cn/api/paas/v4、输出65536/宿主截止600秒/HTTP670秒及原配置保持。完整候选ZIP SHA `6a2137779f32d63145df7d134eb8587c777723ec5df4fe0669aea9f30711d086`。

原run_dir为tmp/s5-native-diag16-r1，端口56949，会话e2eec6374402，独立账本provider-calls.jsonl。原合成CSV SHA `1e6629876a79225fceac0b2dc0f1d16071e532ca989b842c0489afc082f8e59d`。原提示为证据受限事实摘要（明确计算记录数与amount总额），以及保持数字/范围/限制/证据等级的业务负责人改写，没有额外提示或探针。

| 调用 | 真实SDK动作 | 唯一终态 | 耗时秒 |
| --- | --- | --- | --- |
| 1 | describe_dataset | stream_exhausted | 7.441 |
| 2 | submit_answer | stream_exhausted | 24.709 |
| 3 | 原一次submit_review | completed | 45.963 |
| 4 | rewrite_answer | stream_exhausted | 33.078 |
| 5 | 原一次submit_review | completed | 104.759 |

5份完整原请求/响应均按各自实际SDK schema独立核验合法，num_retries均0；每次started/dispatched/唯一终态及原件SHA核同，三个流的完整标志和块数核同。HTTP与磁盘账本事件一致，无未知在途。Provider调用耗时合计215.950秒；Provider报送prompt/completion/total tokens为66007/13791/79798，仅观测，不改参数。

首轮一个真实describe，交付12条记录、amount原始合计120、均值10、标准差0、日期2026-09-01—09-12及限制。独立csv.DictReader/Decimal重算12/120并核同全部amount为10、order_id与date各12唯一值、channel单值、4列。业务完整性/唯一性未核、退款取消未调整、单位未知和方法未执行的边界保留。

第一接受对象为ans_67ba9a006b76e3134290c0940693305de5a0e57787cadd5a7a43cfa46e83f196，正文1528字符。次轮主请求和原一次审核均收到这份精确原正文、身份和SHA，没有重算。第二接受对象为ans_64094fe02966116fe969dd21a154ede8d7835b45ddc14df440b08e8b2f5e4690，reply_5d6d11f76eb94f008f46a27367284004。全部有效outcomes为answered、audit_status=reviewed、issues为空；request/style支持引用已保存在同一render_trace，并且指向实际发表正文或事实。

本次原一次审核接受全部开放段及覆盖/风格裁决，没有自然触发局部拒绝分支。因此本批证明正常真实两提示链，不证明任意模型/任意局部拒绝均可靠；本地原反例及Provider禁用浏览器的局部拒绝证据保持其原适用范围。

## 内容裁决及实际浏览器

按预冻五维锚点评分，首轮2/2/2/2/1=9，次轮2/2/1/2/1=8。数字/重要口径和原必要交付完整；第二轮有面向业务负责人的核对含义、单位/退款口径/业务完整性待确认行动，原一次审核接受其条件解释。没有另调用审核模型或增加发布层。

保留质量意见：两轮宿主时间/限制表格重复且露出collection_cutoff等字段；“口径干净”“即可对平”应更明确地区分汇总核对与逐笔财务对账；“不支持波动/趋势波动分析”过于笼统，金额恒定仍可描述平坦序列。当前回答明确金额全为10/标准差0，原请求是事实摘要和受众改写，相关开放解释已由原一次有效审核接受，全文重要限制未删除。沿本次批准边界将上述作为解释/阅读质量意见，不追加事后主观第二否决，不把它外推为趋势方法不可用，也不改签diag15原失败。

实际IAB从首个可见交付开始观察同一会话：早期工作台12/120与“答复尚未完成”，终稿两回复、工作台2/2，实际reload及Refresh，第二reply菜单的MD下载。冻结HTTP原driver另完成同一第二reply的MD和persisted_reload，无ordinary_errors；浏览器passed收据及SHA经原PTY闭合，driver正常退出。

UI MD4200字节/SHA `c4b1058bc3c3ac363083e49782d3cf1066a4f124b6317eebdccbbb474cd2f0e6`，HTTP MD4200字节/SHA `698d93b7e9ad47e43e3a42925999026e29dffe1be14902a80300bbe79a05faa5`；两者精确正文均等于第二AcceptedAnswer，原始包装时间不同，不声称原文件字节相同。控制台warn/error为0；picker未实际操作，具名未核。

既有机械审计为diagnostic_only、s5_eligible=false、无blocking失败。其全矩阵浏览器未测项及通用numeric_claim_consistency仍保持原unassessed，不改报告；本前缀12/120等数值另有上述独立oracle，不以此签其他未测方法。原20提示中2条执行，范围外18条未执行，不签完整六轮M05。

## 封存身份差异与保全

专属服务PID8032/命令行/56949监听所有者核定，driver PID31180已退出，2026-10-22 **14:03:10（上海）**记录关闭完成。14:05:28第一次严格封存因唯一候选文件不符而拒绝，未放宽原检查。

差异仅为docs/product/2026-10-22-nestjs-python-saas-architecture-draft.md：原48202字节/SHA `1aafedabae90fb2000eb8f712261f87c23fdc33aa5b0c5d420964c45af327032`，现69174字节/SHA `43c2ef13b992b2321ca9db289d94c0143b68c88b3367f6e05b37d1c081cb288e`，文件最后写入14:05:08，晚于服务关闭。该文档未进入模型输入；当前src/scripts/tests、488实现清单、索引原字节、.env及status/patch均核同。最后写入时间不能单独证明整个运行期间每一时点无变化，故不补签完整候选一致性。

没有恢复或覆盖新增文档，没有修改原freeze或绕过launcher，没有因此重发任何Provider请求。两提示的真实正面功能证据按核同的实现/输入/方法/oracle保留，不将文档漂移记为模型失败，也不把它包装成整批冻结一致通过。business-evaluation.json保留封存前的内容裁决；最终身份结论以final-result.json和candidate-drift-detection.json为准。

持久artifacts/s5-native-diagnostic16-r1保留原申请/授权/冻结、完整候选ZIP、索引原字节、SDK原件、原CSV/oracle、两答案、账本/流SHA块数、HTTP和实际浏览器AX/截图/MD/console/PTY收据、调用tokens/耗时及关闭证据。closed-run-originals.zip保留59运行文件，SHA `c71d6d2311831d51f48fe48f7440d7c2ccbbef672534ba5ca1c512e674bccbfc`；candidate-drift-originals.zip及drift-before-closeout保存变更后产品文档与完整当前候选，documents-before-closeout.zip保存三份现行文档前像。没有用“封存原件”动作代签失败的候选核验。

本批授权已消费并结束，15余量失效；Provider重新禁用，远端MCP/提交/推送仍禁用。未来精确冻结须先核并发写入及完整候选，不能复用此SHA、目录、会话或余量。本次不自动重跑诊断或追加修复；正式出口仍按唯一计划§10.2—10.4，历史diag01—15、扩展旧失败、F5等缺口和修复轮数均保留。
