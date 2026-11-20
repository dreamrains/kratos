# 19项失效原件的独立替代判据审查

当前稳定开发字节的独立官方回归95/95通过，0失败、0跳过，117.20秒；受审724文件、HEAD、raw index、私配摘要及138依赖首尾相同。三个此前真实反例在当前源码的纯判据及实际HTTP/load正反例中关闭。本次所选范围未发现新的阻断。

这支持将19个失效精确回放实现迁为具名、非执行历史审计数据。历史19项仍逐项记unrecoverable，不能改记通过、跳过或xfail；原180行为/77能力及模式、方法、数值、权限和独有判据不缩减。测试退役/替代后的整包资格仍须新的同一冻结候选联合出口，本报告不签整包。

身份原件：`artifacts\n2c-refactor-20261120\alternative-review\stable-equivalence-review-v2.json`，SHA `ab9021f156f72f5cbdf9338d9b2af88fc6b0114aedf9a444b2c59e06e74097cc`。HEAD `4a4f315edca7c0581eac55efea57e48506a7cd29`，索引 `4f18e71a0c389221c0c61a9902b03f88d871931b45686b34e13d43027be7422e`。本轮request_requirements SHA `f3b7b260c6bc2b1e63b31486f78775357da102144dcf9f32b74dcfc0de0bae24`。

实际运行：`tmp/eqi2/result.json`，SHA `db1352522d3bae7bc965e81db590aec0000f2f4c022379753b06d76719f99354`；完整node映射及各原件摘要见同名JSON。

## 五组独立判据

|组|实际见证与结论|
|---|---|
|N_SDK|真实LLMClient流式主请求、同步JSON审核；原始字节与解码ID/name/args逐一对照，独立按实际offer严格验schema/return_contract。故意非法审核仍交生产拒收；raw坏JSON/缺finish_reason到达真实解析失败。|
|N_M04_MISSING|原两问、真实附件缺换源正常链首拒；旧业务/AA保留。合法换源、新独立业务30及冷恢复正例；真实来源回执构建的完整Publisher机械负例分别保留，未伪造正常链。|
|N_RENDER|四个M05正常参数均核两答12/120、09-01至09-12完整精度、共同来源/限制只呈现一次、所有独立声明文本及span exact；旧AA原字节、不重算、身份/单位/未知/日期/转义负例均保留。|
|N_READ|真实新产AA在warm/cold读取时禁Renderer.add/add_claim与模型出站，body/ref/原字节一致；六类真实AA副本篡改独立拒绝。未造历史旧格式。|
|N_DIAG14|实际12/120及当前offer正例；明确标为synthetic的三段旧goal_refs在sync/stream逐段拒收，原输入保留、不得进原问审核、原root partial/一次B边界；当前唯一owner及四类错误owner、optional/required独立判据保留。|

## 逐项映射

|历史项|原node|替代判据|本地技术结论|
|---|---|---|---|
|D20-SDK-01|`tests/test_native_business_completion.py::test_complete_diag20_sdk_originals_replay[1]`|N_SDK, N_M04_MISSING|替代已实证；精确历史仍unrecoverable|
|D20-SDK-02|`tests/test_native_business_completion.py::test_complete_diag20_sdk_originals_replay[2]`|N_SDK, N_M04_MISSING|替代已实证；精确历史仍unrecoverable|
|D20-SDK-03|`tests/test_native_business_completion.py::test_complete_diag20_sdk_originals_replay[3]`|N_SDK, N_M04_MISSING|替代已实证；精确历史仍unrecoverable|
|D20-SDK-04|`tests/test_native_business_completion.py::test_complete_diag20_sdk_originals_replay[4]`|N_SDK, N_M04_MISSING|替代已实证；精确历史仍unrecoverable|
|D20-SDK-05|`tests/test_native_business_completion.py::test_complete_diag20_sdk_originals_replay[5]`|N_SDK, N_M04_MISSING|替代已实证；精确历史仍unrecoverable|
|D20-SDK-06|`tests/test_native_business_completion.py::test_complete_diag20_sdk_originals_replay[6]`|N_SDK, N_M04_MISSING|替代已实证；精确历史仍unrecoverable|
|D20-SDK-07|`tests/test_native_business_completion.py::test_complete_diag20_sdk_originals_replay[7]`|N_SDK, N_M04_MISSING|替代已实证；精确历史仍unrecoverable|
|D20-SDK-08|`tests/test_native_business_completion.py::test_complete_diag20_sdk_originals_replay[8]`|N_SDK, N_M04_MISSING|替代已实证；精确历史仍unrecoverable|
|D20-SDK-09|`tests/test_native_business_completion.py::test_complete_diag20_sdk_originals_replay[9]`|N_SDK, N_M04_MISSING|替代已实证；精确历史仍unrecoverable|
|D20-SDK-10|`tests/test_native_business_completion.py::test_complete_diag20_sdk_originals_replay[10]`|N_SDK, N_M04_MISSING|替代已实证；精确历史仍unrecoverable|
|D20-SDK-11|`tests/test_native_business_completion.py::test_complete_diag20_sdk_originals_replay[11]`|N_SDK, N_M04_MISSING|替代已实证；精确历史仍unrecoverable|
|D20-SDK-12|`tests/test_native_business_completion.py::test_complete_diag20_sdk_originals_replay[12]`|N_SDK, N_M04_MISSING|替代已实证；精确历史仍unrecoverable|
|D20-PUBLISHER|`tests/test_native_business_completion.py::test_exact_diag20_publisher_original_cannot_sign_missing_business_contract`|N_M04_MISSING|替代已实证；精确历史仍unrecoverable|
|D20-CHAIN|`tests/test_native_business_completion.py::test_actual_m04_original_two_turns_cannot_be_all_answered`|N_M04_MISSING|替代已实证；精确历史仍unrecoverable|
|D16-PUBLISH-1|`tests/test_s5_renderer_compact.py::test_diag16_complete_original_publish_shares_scope_and_keeps_every_fact_and_text[1]`|N_RENDER, N_READ|替代已实证；精确历史仍unrecoverable|
|D16-PUBLISH-2|`tests/test_s5_renderer_compact.py::test_diag16_complete_original_publish_shares_scope_and_keeps_every_fact_and_text[2]`|N_RENDER, N_READ|替代已实证；精确历史仍unrecoverable|
|D16-READ|`tests/test_s5_renderer_compact.py::test_historical_answer_read_is_exact_and_does_not_call_the_new_renderer`|N_READ|替代已实证；精确历史仍unrecoverable|
|D14-OFFER|`tests/test_s5_native_ownership.py::test_diag14_original_parent_child_selection_is_not_repaired_into_native_input`|N_DIAG14|替代已实证；精确历史仍unrecoverable|
|D14-REFUSAL|`tests/test_s5_native_ownership.py::test_original_diag14_binding_is_rejected_before_review_without_reference_repair`|N_DIAG14|替代已实证；精确历史仍unrecoverable|

## 仍有的边界

M04缺换源原链在准入拒绝，未准v2计算30，也未到完整选定旧业务的语义审查；正常首拒、Publisher机械反例与合法换源/独立业务正例各有独立作用，不能拼称历史自然语义合取已复现。旧自然散文、精确chunk/UUID与旧AA原字节不可恢复。开放语义错误判据仍独立保留。

raw三格的真实local load均精确绑定本次票据SHA/source_id/完整identity；正常mean15.5为一次C14及一次review；坏JSON/无finish_reason各在可解析计算提议前失败，0C14/0review、无AA，但保留准确input receipt。这是解析阶段与local input的实际分责，未以假C14填数。

SDK观察器独立于生产validator，故意stale-conflict仍到生产invalid_fields；它只用于此处串行有限作者，未声称并发通用证明。M05作者必填original_calculation并显式迁规范/自定义原问，未以默认M05原句替换custom请求。

父代理另报eq9扩展native_entry有258P/10F（9个消费者及第20个diag13缺件）；它们不在本次19项或95节点资格内。退役封存须保真正Git/审计源前像及摘要，不能将重建fixture或synthetic响应标成历史恢复。

本次未改生产/测试/驱动/计划/索引，未真实Provider、远端MCP、浏览器或部署；无自然N2–N4验收结论。
