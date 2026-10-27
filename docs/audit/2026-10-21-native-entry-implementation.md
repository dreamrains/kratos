# 原生业务入口实施及有限本地出口（2026-10-21）

本次开工为2026-10-21，收口与新冻结准备为2026-10-22（Asia/Shanghai）；文件沿开工日期归档。

用户已批准复审设计；本轮按唯一计划N0—N4连续实施，未启用Provider/远端MCP，未暂存、提交或推送。开发根D:/Project/Daily/data-agent，main@883297dad3fb1197b403c558516f6d4a74162ecb。798候选/183 dirty前像逐SHA核同；完整ZIP、dirty补丁、索引原字节及身份归artifacts/s5-native-entry01。原索引/.env保持，全部原dirty和历史失败保留。

## 实施与删除责任

- turns.ensure_request_root在第一次主调用前保存完整请求父项到原answer_requirements；同一原请求幂等，原覆盖不依赖实际子调用。生产者生成子交付，父项投影同源结果；原一次审核仍检查完整原文，遗漏amount的反例保持partial。
- ToolDefinition复用原registry合同，声明回调由生产者自身持有。describe_dataset的真实参数增加record_count、sum_columns；未知列/非数值列/错类型在原事务前拒绝。仅宿主可取的原workspace schema元数据跨完成阶段保留，不授予模型原始数据读权。原生产者值、统计限制及独立native核验/Renderer保持。
- admit_native_call沿原需求/计划/任务事务先登记再执行，当前请求身份与内部ID由宿主绑定。原正式步骤累计追加，调用身份不重用；RequestFrame保留原快照，本响应已提交的领域写入单独核同，来源变化、取消和错归属仍拒绝。准入失败无半计划；原件写失败回滚原领域状态。实际正式计算仍走原scope guard/registry/回执。
- rewrite_answer独立终稿选择实际提供的精确原答案、audience、scope及实质内容，原目标关系由宿主登记；仍共用原PublicationService、原一次审核和唯一AcceptedAnswer。主与审核实际输入绑定同一完整基线，原事实不重算。
- 删除公开record_analysis_plan函数/注册、turn_proposal_schema/plan_input_schema及accept_turn_proposal旧全局解析、首次登记门、终稿重复提议schema、方法二次参数回填；旧_normalized_plan JSON适配退出。原计划校验/来源绑定/持久化/工作流事务作为commit_analysis_plan保留，输入为生产者已选择的领域对象。原提示中退休入口说明同步删除，不加模型专属提示补丁。
- 没有新增planner、框架、适配执行层、审核层或第二账本。现有LLMClient传输、算法证明、来源版本及原独立oracle不改。

## 原件与定点验证

先保留RED：red01为5失败/1通过，暴露退休入口和新请求父项尚不存在。diag13四个完整原SDK响应沿真实LLMClient回放，独立按当次实际schema继续拒绝，没有搬字段或改签。diag11/12原完整响应、原6片段/原错误审核返回继续回放，不以新固定审核替旧自然误判补通过。

quick01为6通过；quick02为6通过/2失败（新正常夹具未登记上传应有的原数据合同，已修夹具）；quick03为8通过。quick04/05均103通过/2失败/1跳过，暴露行数声明空metrics和完成阶段宿主参数元数据可见性，按唯一所有者修复；原日志和各次运行ZIP均保留。quick02输出日志为原系统编码，汇总打印解码错误也保留，后续子进程明确UTF8，没有覆盖原日志。

最终quick07：**120通过/0失败/1跳过，18.32秒**。范围为新原生入口跨接口文件、完整原发布pipeline/facts文件，以及diag11/12完整原响应指定回放；新用例核同步/流式两轮、同批两独立计算/计划追加/原任务、错误升级拒绝接线、仅交付子集、坏参数不留半计划、源版/取消/错归属拒绝、原件失败回滚。唯一skip是Windows不允许创建symlink，原环境缺口保持。不是完整离线通过；不以数量代替全能力完成率。

## Provider禁用实际浏览器

新run tmp/s5-native-browser02，端口56942，会话s5_native_browser02。服务健康明确provider_enabled=false；实际LLMClient碎片传输共5封（3主/2原一次审核），真实原M01-sales CSV/原前两提示，真实describe一次、两个唯一completed/AcceptedAnswer、保存/SSE、精确基线及原请求整体审核闭合。

实际IAB见到终稿前12/120及“已核计算结果2/2项，答复尚未完成”，释放固定本地屏障后见第一正文；同会话第二原提示改为业务负责人表达，原数字/行数/原始求和/未知单位/当前范围/业务用途未核限制保持。重载及工作台Refresh后仍2/2，两项详情实看12和120。实际点击第二reply的MD导出并取得本地下载路径；原件正文与精确第二接受对象核同，HTTP导出亦核同，console warn/error0。原deterministic audit全部blocking项通过。完整AX、截图、5份SDK请求、SSE、原件ZIP、UI MD/HTTP导出及摘要见artifacts/s5-native-entry01/browser2。

browser第一次服务启动后，普通权限进程视图不可见，被误判已退出；最终提升权限端口核查发现56941仍在监听，核同PID25312归属后实际关闭。该早期服务未产生应用请求/Provider调用。browser2普通沙箱启动/本机HTTP被WinError10013阻止，尚无应用调用。之后经工具权限审核允许，使用隐藏进程启动本批本地Provider禁用服务；没有改变产品权限/Provider配置。服务与临时页面均已关闭，收据保留。LiteLLM导入读取公共价格元数据曾DNS失败，只用本地备份，无Provider调用，不把该元数据读取记为自然模型证据。

## 当前边界及立即出口

当前M05必要纵向链有限出口满足，立即准备diag14：原M05前两提示、原输入及独立12/120判据，HTTP＋实际浏览器/刷新/指定第二reply MD，20次所有主/辅助/审核共享物理调用，新候选/目录/索引原字节/31证据变量。仅零调用预检，执行须新精确授权。

原生生产者准入声明当前实际接通describe；其他方法家族、目标/来源变更及撤回等原能力仍具名待承接，不能把本有限M05出口当作全家族完成，也不以旧全局登记作兼容旁路。旧模型登记夹具/直接调用旧函数的测试仍需按原业务目标迁移，未跑整库、不删原测试求绿。完整full-offline、完整S4、多模型自然可用性及正式S5均未签。

原固定审核的危险升级拒绝和合法内容保留只证明接线。真实语义审核可能继续误判，原diag12语义失败、diag13首失败/次blocked和diag01—13及所有历史修复轮数保持；正常自然两轮/正式S5通过仍0。新诊断不包含未经冻结的额外审核探针或模型对照，不继承旧会话/额度/授权。F5等具名历史缺口不伪造补齐，105不重开，性能仅观测。

最终收口核查纠正早期服务关闭记录，原diag14-r1冻结45bb3dd6d5dcc5ab753141d8540dd3c58269424425f9ffe2883554a170e2b45a因此失效，未获执行授权；原件保留。新diag14-r2重新冻结同一已验证源码及修正后的收据；不复用旧窗口或额度。
