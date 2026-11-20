# 19 项缺原件的替代判据只读审查

审查字节：冻结7 HEAD `4a4f315edca7c0581eac55efea57e48506a7cd29`。用户明确没有备份并要求替代验证；本报告不继续寻原件、不改生产或测试、不另维护实施状态。19项精确历史回放均为 **unrecoverable**，重建见证不称作原件恢复。原180行为／77能力及方法、模式、数值、权限与独有判据分母不缩。

## 逐项识别

完整 nodeid、原断言、现有见证、证据级别和退役条件见同名JSON `historical_rows`。SDK各编号的确切原工具参数、文本和分块已丢失，报告不能补成这些内容。

| 历史项 | 独有技术／业务判据 | 现有支持与仍缺条件 |
| --- | --- | --- |
| D20-SDK-01 | 流式主响应原解码、当次旧工具schema；原失败响应无replace | 当前实际M04/M05与raw adapter；补N_SDK实际逐请求schema/原参数保持；缺换源另归N_M04_MISSING |
| D20-SDK-02 | 流式主响应原解码、当次旧工具schema；原失败响应无replace | 当前实际M04/M05与raw adapter；补N_SDK实际逐请求schema/原参数保持；缺换源另归N_M04_MISSING |
| D20-SDK-03 | 流式主响应原解码、当次旧工具schema；原失败响应无replace | 当前实际M04/M05与raw adapter；补N_SDK实际逐请求schema/原参数保持；缺换源另归N_M04_MISSING |
| D20-SDK-04 | 流式主响应原解码、当次旧工具schema；原失败响应无replace | 当前实际M04/M05与raw adapter；补N_SDK实际逐请求schema/原参数保持；缺换源另归N_M04_MISSING |
| D20-SDK-05 | 流式主响应原解码、当次旧工具schema；原失败响应无replace | 当前实际M04/M05与raw adapter；补N_SDK实际逐请求schema/原参数保持；缺换源另归N_M04_MISSING |
| D20-SDK-06 | 非流式review原解码，原submit_review及旧schema | 当前实际M04/M05与raw adapter；补N_SDK实际逐请求schema/原参数保持；缺换源另归N_M04_MISSING |
| D20-SDK-07 | 流式主响应原解码、当次旧工具schema；原失败响应无replace | 当前实际M04/M05与raw adapter；补N_SDK实际逐请求schema/原参数保持；缺换源另归N_M04_MISSING |
| D20-SDK-08 | 流式主响应原解码、当次旧工具schema；原失败响应无replace | 当前实际M04/M05与raw adapter；补N_SDK实际逐请求schema/原参数保持；缺换源另归N_M04_MISSING |
| D20-SDK-09 | 流式主响应原解码、当次旧工具schema；原失败响应无replace | 当前实际M04/M05与raw adapter；补N_SDK实际逐请求schema/原参数保持；缺换源另归N_M04_MISSING |
| D20-SDK-10 | 流式主响应原解码、当次旧工具schema；原失败响应无replace | 当前实际M04/M05与raw adapter；补N_SDK实际逐请求schema/原参数保持；缺换源另归N_M04_MISSING |
| D20-SDK-11 | 流式主响应原解码、当次旧工具schema；原失败响应无replace | 当前实际M04/M05与raw adapter；补N_SDK实际逐请求schema/原参数保持；缺换源另归N_M04_MISSING |
| D20-SDK-12 | 非流式review原解码，原submit_review及旧schema | 当前实际M04/M05与raw adapter；补N_SDK实际逐请求schema/原参数保持；缺换源另归N_M04_MISSING |
| D20-PUBLISHER | 审核accept／正确新表事实不能签未完成的业务换源 | 现有effect component/实际effect身份反例；必须保Publisher机械负例＋正常语义遗漏负例 |
| D20-CHAIN | 原两问／两CSV正常HTTP；缺同业务关系不能全answered | 现有M04合法换版正向；缺当前合法槽、只漏换源的正常负例 |
| D16-PUBLISH-1 | 首答12/120、完整日期/限制一次、全部文本、共用claim span | 已有正常M05＋renderer组件；缺正常首答完整合取N_RENDER |
| D16-PUBLISH-2 | 准确原答改写无重算、完整标量/文本/span、旧原件不变 | 已有正常改写；缺次答同样完整合取N_RENDER |
| D16-READ | 存答精确原字节，禁用新Renderer仍可读 | 已有exact读/旧AA字节比较；必须补真实新AA的forbidden-Renderer读N_READ |
| D14-OFFER | 公开offer与实际接收一致；退出模型父子目标选择，不修补引用 | 当前ownership正链6/6及owner负格；补N_DIAG14完整三片段负链 |
| D14-REFUSAL | 三段原样排除、逐issue保存、无段进入审核、保12/120及partial | 已有schema/local error组件；必须完整SDK→terminal→审核→保存负链N_DIAG14 |

## 需要成立的五组替代判据

这是判据分组，可增强现有测试并共享一次正常运行的原件；不要求增加五套重复运行，也不建立生产控制层。当前只做代码审查，未实现或执行这些新替代。

### N_SDK：当前SDK实际编解码及合同

建议增强或增加的具名入口：`tests/test_native_business_completion.py::test_current_sdk_roundtrip_uses_offered_contracts_for_original_m04_and_m05`。

1. Use unchanged current frozen M04/M05 prompts and original13 CSV bytes with normal HTTP/AgentLoop and actual LLMClient raw adapter; independent fixed author only, no real Provider.
2. Capture every actual request and parsed response; validate tool-call names/args against that exact actual offer and assert parsed raw arg bytes unchanged. Main stream includes multi-call indices, fragments and Unicode; actual synchronous current review JSON receives all exact slots.
3. Keep one C14/one review per request, current B budget, retries0; permission request counted separately. Paired malformed/duplicate JSON and missing terminal retain independent fail-closed assertions.
4. Real computations and independently expected12/120, dates01–12 and50/30/source/hypothesis facts must arrive. SDK-only parse tests cannot discharge business/semantic rows.
5. Do not reproduce old absence of replace as a positive invariant, old call counts as a policy, or old submit_review tool-call envelope; current review uses JSON response contract.

不能据此声称：No reconstruction of the10 exact historical main responses or2 review responses. Their per-call exact contents remain lost.

### N_M04_MISSING：M04缺业务换源负例与合法正例

建议增强或增加的具名入口：`tests/test_native_business_completion.py::test_original_m04_missing_transition_cannot_sign_whole_request_with_correct_new_values`。

1. Keep the two unchanged original M04 questions and original source bytes (v1 amount10/20/20, total50; v2 amount10/10/10,total30; dates2026-09-01..03), same session, real producer receipts and actual current offered slots.
2. Controlled main omits only same-business replace/continuation effect; no retired schema, wrong historical IDs, malformed tools or empty input as the cause of rejection. Preserve the first old AA and independent useful facts.
3. Independent C14 oracle selects/authorizes only the original intended business and actual allowed proposals. If this correctly rejects before publication, save that first rejection and label Publisher not reached. Never widen permission or add C14 to reach it.
4. For open semantic omission, original once-review must see complete second question, actual prior business/source/history and current candidate; independently vote missing-operation coverage. New-table30 or correct prose alone must not sign original replacement complete. This does not claim two deliberately wrong semantic votes are mechanically repaired.
5. Separately retain a Publisher mechanical negative with an actually fixed required transition and missing/foreign/request/parameter/unsupported effect, including deliberately accepting review; original remains partial/failed while independent legal member remains. If normal dispatch refuses before Publisher, this component is still required separately.
6. Pair legitimate actual replacement/current-only v2 positive and legitimate independent new-business30 positive; keep unrelated old business/old AA bytes, cold/current/history views and once budgets.

不能据此声称：Exact diag20 false-complete snapshot/old transcript recovery; neither schema refusal nor normal M04 answered alone replaces this negative.

### N_RENDER：正常两轮完整呈现合取

建议增强或增加的具名入口：`tests/test_s5_renderer_compact.py::test_current_original_m05_two_turn_publication_keeps_complete_scalar_and_text_oracle`。

1. Use real original M01-sales CSV12 rows amount10 with exact original M05 first two prompts, HTTP/actual SDK/describe then exact rewrite; one describe, no recompute and one C14/review per request.
2. For both actual final AAs: exactly two retained scalar claims with independent12条/120单位未知, same full identity and shared trace start; exactly one source/scope presentation, original dates2026-09-01 00:00:00 through2026-09-12 00:00:00 and every producer limitation once in shared text.
3. Accepted source text/interpretation/limitation/conditional action should be independently declared fresh text (explicitly not historical model output), delivered byte-for-byte; every render_trace start/end slices exact body. Rejected optional text must stay excluded when separately testing it.
4. Known date structure does not expose collection_cutoff/observed_date_columns; extra/unknown fields/units/null0, different owners/scopes/nonadjacent claims remain existing paired negative cases.
5. First AA raw bytes/reference SHA remain unchanged after second publication, cold refresh and exact reply MD/HTML delivery. No assertion on historical body count2 or old length1528/1797 can be re-created and called exact recovery.

不能据此声称：All lost diag16 natural prose, old body1528/1797 or exact560-char historical reduction.

### N_READ：真实存答不重新渲染

建议增强或增加的具名入口：`tests/test_s5_renderer_compact.py::test_current_saved_answer_read_never_regenerates_body_or_mutates_original_bytes`。

1. Obtain a real accepted AA from normal production, freeze its exact raw bytes/ref/SHA/body; no hand-authored production metadata or counterfeit old AA.
2. For exact native read_answer and cold session read, monkeypatch Renderer.add_claim/other active regeneration entry to raise if called; return the exact stored object and unchanged bytes.
3. Keep negative controls for body/hash/identity/session/path tamper and no recovered authority; export/refresh read the same stored formal answer.
4. If legacy wire-format read behavior is itself uniquely required, use a genuinely available different historical fixture as separate evidence; do not alter fresh AA schema/fields to pretend it is lost diag16.

不能据此声称：Lost diag16 old serialized object or its old duplicate presentation byte-for-byte.

### N_DIAG14：当前offer与三片段旧字段拒收完整链

建议增强或增加的具名入口：`tests/test_s5_native_ownership.py::test_legacy_target_fields_are_refused_per_part_in_actual_current_sdk_after_real_production`。

1. Normal real12/120 producer + actual LLMClient sync/stream pair. Actual public view/terminal schema has no execution_targets/goal_refs/internal model-selected owner IDs; legal knowledge/interpretation/limitation/conditional pieces still bind host single original owner and can complete the positive pair.
2. New explicitly synthetic three-part legacy-field submission (not diag14 recovered output) references two invented old-style parent/child strings. Send through current raw adapter into actual normal terminal path after successful real calculations.
3. Every invalid submitted part preserved exactly with typed_terminal_schema issue, no silent stripping/rebinding or text fallback; all three excluded before the original once review. Independent12/120 retained, original unfinished prose obligation stays partial/failed, one current root/no fabricated historical goals.
4. One C14, current B budget/at most one repair, original once audit; no extra model calls. If repair is exercised, pair refusing legacy parts with a separately valid repaired body, without dropping first rejection evidence.
5. Pure jsonschema rejection alone is not the substitute for full SDK→prepare→review→save behavior. Keep distinct valid public native knowledge type positive and missing/ambiguous/foreign/withdrawn owner negative.

不能据此声称：Exact old schema that previously offered2 parent/child targets, old three natural paragraphs, or original terminal body/UUIDs.

## 关键语义边界

diag20原12个节点中，1–5及7–11走流式LLMClient，6/12直接非流式_parse_response。每项核心是原schema下SDK合法；10条原响应没有replace只说明历史失败，**不能把现行正常链继续不replace当保护行为**。现行review已用JSON response_contract，不应恢复旧review工具包裹来模仿原件。

M04负例必须分开：已固定的typed必要操作缺effect时，即使审核accept也不能机械完成；从未提出换源的开放语义遗漏，则核完整原问、此前业务和当前证据确实到达原一次审核，由独立oracle判缺项。不能用旧ID、退休schema或第一次权限拒绝冒称已到Publisher；也不能承诺两次语义裁决都故意答错后宿主仍能猜出原意。正常合法M04已answered不代上述负例。

diag16的旧两个自然正文和旧body字节无法重建，不能复刻报告中的1528/1797或560字符差值称精确恢复。可保行为的是：实际新生产者的同源12/120及01–12日期、必要限制一次、全部新固定但独立声明的合法文字逐字保留、准确trace区间、旧存答不变和禁Renderer读取。现有12格身份/单位/null/日期/转义组件继续保留，不能单独代正常全链。

diag14的历史自然首答并未完成，三个合法旧schema片段没进审核，次问被阻断；替代不得宣称补回自然语义成功。新负例明确标synthetic legacy-field input，实际SDK后逐片段拒绝，并与当前合法知识／解释／限制正文的单owner正常正例配对。

## 有限M05作者合同：15个调用点

将`original_calculation`改为keyword-only必填非空字符串并删除隐式/or默认，是合适的测试作者合同收束。它只选准确历史原问，不能扩大闭集许可oracle，不能从产品反推历史选择，更不能把任意原问自动列为许可。已显式的两处保原句，单轮custom尚未触发历史选择也应显式；保一条wrong-original实际拒绝、零第二AA及构造漏参/空串负例。

| 调用 | 原问来源 | 分类 |
| --- | --- | --- |
| `tests/test_execution_authorization.py:355` | _original_prompts()[0] | canonical |
| `tests/test_n2_publication_simplification.py:851` | scenario_inputs.M05.prompts[0] | canonical |
| `tests/test_p08_http_matrix_driver.py:408` | freeze.scenario_inputs.M05.prompts[0] | canonical |
| `tests/test_review_return_contract.py:119` | M05_PROMPT = contract scenario M05 prompt0 | canonical |
| `tests/test_s5_delivery_context.py:174` | 计算记录数与amount总额，解释限制并给建议。 | custom |
| `tests/test_s5_main_turn.py:53` | contract scenario M05 prompts[0] | canonical |
| `tests/test_s5_main_turn.py:226` | spec.prompts[0] | canonical |
| `tests/test_s5_main_turn.py:420` | 明确计算订单记录数与amount总额 | custom |
| `tests/test_s5_native_entry.py:111` | 请先计算当前记录数和amount总额，说明证据限制。 | custom_already_explicit |
| `tests/test_s5_native_ownership.py:63` | 请计算记录数与amount总额，并给出证据限制。 | custom_already_explicit |
| `tests/test_s5_native_ownership.py:130` | 计算当前记录数与amount总额并说明限制。 | historical_to_archive |
| `tests/test_s5_retained_publication.py:153` | 请计算记录数与amount总额并解释证据限制。 | custom |
| `tests/test_s5_whole_answer_contract.py:89` | 计算当前记录数和amount总额 | custom |
| `scripts/testing/run_p7_browser_rehearsal.py:1979` | matrix scenario M05 contract prompts[0] | canonical |
| `scripts/testing/run_p7_browser_rehearsal.py:2020` | model-replay=m05-prefix, M05 contract prompts[0] | canonical |

8处规范M05、6处活跃custom（其中2处已显式）及1处拟封历史diag14，共15处。规范M05入口也显式取当前合同prompt0；custom原文不改。retained_optional旧focused作者当前缺准确原问，不能先引用其为已通过替代，必须同步作者和2AA/C14/审核计数后复验。

## 可退役与不能转签的范围

19项均可在上述映射的**真正等价证据通过后**退役其失效的精确重放实现：保留具名历史只读审计记录、源字节/摘要/原报告指针及unrecoverable结论。这里“只读”是非执行数据，不保旧协议运行、兼容转发或新请求可到达入口。不得用skip/xfail转绿，不删原180/77对应业务判据，也不把不同模型／原问／源版本降分母。

现阶段没有任何一项因为本criteria报告已完成退役或替代验收；N_M04_MISSING、N_RENDER、N_READ、N_DIAG14的未保全合取仍需父任务实施/增强，N_SDK可复用现有真实正常入口但需明确所有实际请求的合同与独立内容oracle。历史精确原话、旧UUID、旧流分块／旧SHA与自然Provider裁决不能由替代测试证明，继续只作原报告级追溯；真实Provider没有授权。

审计来源：三个缺件测试文件、现行相关正常/组件/安全消费者，diag14/16/20原审计及修复收据；逐文件SHA见JSON。冻结7已封独立报告未改，本报告为附加判据审查，不代唯一计划§7。
