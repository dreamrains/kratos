"""Application ownership of one current publication snapshot and answer."""
from data_agent.agent import operation_effects
import data_agent.agent.publication.products as _owned_products
import data_agent.agent.publication.answer_source as _owned_answer_source
import data_agent.agent.publication.snapshots as _owned_snapshots
import data_agent.agent.publication.facts as _owned_facts
from copy import deepcopy
import logging
from time import monotonic

from data_agent.config import get_config

from data_agent.session.history import load_canonical_history
from data_agent.session.public_messages import _expanded_public_history
from data_agent.agent.publication.contracts import ContractError, PreparedDraft, continuation_requirement_identity, encode, digest, SCHEMA, strict_loads, prior_delivery_records
from data_agent.agent.publication.renderer import accepted_render_rows, rendered_text
from data_agent.agent.publication.facts import load_receipt_result
from data_agent.agent.publication import accepted_answers
from data_agent.agent.publication.service import PublicationService


def _model_target(target):
    from .contracts import public_claim_target
    value=public_claim_target(target)
    # Exact parameters stay in the author context. Host-only frozen rendering
    # projections are not repeated on every point in the model's target table.
    for key in ('observed_date_columns','resample_audit','resample_output_rows','curve_observation','curve_point','contribution_method','forecast_method','synthesis_method','synthesis_contributions','transform_method','ranking_method','segmentation_method','cohort_method','time_series_method','attribution_method','funnel_method','ab_method'):
        value.pop(key,None)
    return value


def publication_prompt(loop, *, base_prompt="", rebind_repair=True):
    snapshot, baselines = _owned_snapshots.snapshot_for_turn(loop, with_baselines=True, offer_rewrites=True)
    return _publication_prompt(loop, snapshot, baselines, base_prompt, rebind_repair=rebind_repair)


def _publication_prompt(loop, snapshot, baselines, base_prompt, *, rebind_repair=True):
    instruction = """<accepted_answer_contract>
登记提供实际对象及必要原文，方法和参数由对应工具表达。工具发现不授予许可；依赖可核后再提议。正式展示按原问、有效修订和实际回执；同一结果无需重复登记。制图和文件下载使用真实产品标记；不要手写应用内的文件地址或旧答 URL。
完成计算后不再调用工具，直接输出普通Markdown作为终稿；解释、限制、缺项、补证说明及建议都写在正文里，下一步分析与条件性业务行动保依据、所需字段/窗口/方法、就绪或缺口，推荐不表示已执行。终稿经同一次审核、保存后成为正式答案；工具轮中的散文不会进入审核或正式答案。
仅随工具调用的主模型响应使用私有单行 stop_chart: {"intent":"required","source_ref":"实际引用"}。intent 为 required（明确要图）、withdrawn（最后明确不画）、unspecified（已判断无明确要求），只用 stop_chart_input.source_ref，按完整原问和最后有效用户修订判断。若 stop_chart_input 提供 confirmation_text，它是最新有效自由回复。首个工具回合或该引用变化时提供，其他回合可沿用。该行只给截止后的交付说明，不影响工具准入，不写入终稿。
开放分析先交付实际结论和可核证据。走势、结构或比较用真实图能帮助理解时主动制图；显式要图依约交付，禁止或取消以最后有效要求为准。按受众用自然语言或准确的统计术语说明实际方法，将来源、去重规则、分母、窗口和限制写在相应结论旁。工具标识和回执字段留在证据里；可计算的原值放在相关标题下，删空标题和重复限制。有缺项时说明具体缺项以及需要什么才可补齐。只按已知字段解释金额，实收、单位等缺失口径保持未知。
局部制图失败时，若能按回执纠正则用准确来源和结果纠正；图仍未生成时，保留已取得的同口径结果，并说明图和其他实际缺项。
终稿可选用三种写法：独立成段的[[product:产品槽名]]选择并插入该项准确产品；行内[[value:标量槽名]]引用answer_references中的标量或本次声明的派生值；正文第一个顶层围栏若为calculations，其内容是[{id,op,inputs}]数组，op限difference、ratio、percent_change、percentage_point_change、sum、product，输入只用真实标量名，声明须先于依赖它的引用。行内代码、代码围栏、引用和反斜杠转义中的标记保持字面。未解析的标记所在块保留诊断并交同一次审核，宿主不猜换对象。
product_slots列出本轮已提供的产品，都不会自动进入答复，用产品标记选择才加入。类型、指标、窗口、单位与来源由宿主从回执绑定。必需结果未取得仍保留缺口。改写旧答时先按answer_details用read_file读完全文，读完后该答已发布且仍有效的产品列入product_slots（带read_source）；再直接写新正文，用产品与标量引用保留原答的实际结果，宿主据此确定所改写的原答且不重算，本轮另有新证据时读取的原答产品不能带入；确有多个影响结果的候选时先用提问工具向用户确认。
展示选择不改变原请求义务、必要效果或完成标准。解释和条件建议沿原一次审核；保持单位、范围和证据强度，建议不表示已经执行。无需生成内部ID、SHA或revision。
</accepted_answer_contract>
"""
    from data_agent.llm.request_policy import count_request_tokens, resolve_request_budget
    from data_agent.llm.client import _tool_payload
    cfg = get_config()
    model = getattr(loop.client, "model_id", None)
    if not isinstance(model, str): model = cfg.model_id
    output = getattr(loop.client, "max_tokens", None)
    if type(output) is not int: output = cfg.max_tokens
    policy = resolve_request_budget(model, cfg, output)
    from data_agent.agent.request_context import current_request_root, request_source_view, stop_chart_input
    from data_agent.agent.request_requirements import request_context_slots
    read = loop._publication_runtime
    source = request_source_view(loop, read.history)
    host = snapshot.as_dict()
    carried = {r['id']: prior_delivery_records(r) for r in host['requirements'] if prior_delivery_records(r)}
    provider_messages = getattr(loop, '_preparing_provider_messages', None)
    if provider_messages is None:
        provider_messages = loop._provider_messages() or []
    messages = [{k:v for k,v in m.items() if k not in {"reply_id", "publication_rejected"}} for m in provider_messages]
    offered_tools = loop._tools_for_current_round()
    tools = _tool_payload(offered_tools) if offered_tools else None
    def measure(value):
        system = base_prompt + "\n\n" + instruction + encode(value)
        return policy.estimate([{"role":"system","content":system}] + messages, tools)["tokens"]
    from data_agent.agent.publication.continuation_view import answer_summary, deferred_completed_refs
    deferred = deferred_completed_refs(host, loop.context.analysis_state, source['request_id'],
        [b for b in baselines if 'published_products' in b], read_paths=read.read_paths)
    from data_agent.agent.publication.turns import answer_owner
    owner = answer_owner(host['requirements'], source['request_id'])
    context = model_publication_context(host, loop.context.analysis_state, owner,
                                        rows=read.rows,
                                        completed_detail=deferred,
                                        source_claim_ids={row['claim_id'] for row in read.source_catalog.values()
                                                          if row.get('claim_id')})
    context['stop_chart_input'] = stop_chart_input(loop)
    if cfg.publication_soft_tokens is not None:
        tokens = count_request_tokens(cfg.model_id, [{"role": "system", "content": encode(context)}],
                                      tokenizer_path=cfg.model_tokenizer)["tokens"]
        context["model_view_budget"] = {"soft_target_tokens": cfg.publication_soft_tokens,
                                        "expanded_past_soft_target": tokens > cfg.publication_soft_tokens}
    context['reusable_answers'] = [answer_summary(b) if 'requirements' in b else b for b in baselines]
    if read.history_coverage:
        context['history_coverage'] = deepcopy(read.history_coverage)
    context['answer_slots'] = {'answer_'+str(i):b['answer_id'] for i,b in enumerate(baselines)}
    loop._publication_terminal_requirements = host['requirements']
    available = _owned_products._product_maps(host['claims'], host['artifacts'], host['effects'])
    from data_agent.session.uploads import current_request_uploads
    uploads = current_request_uploads(loop, source['request_id'])
    context['current_uploads'] = {k:v for k,v in uploads.items() if k != 'request_id'}
    context['upload_alias_sources'] = [
        {'source':'upload:'+row['upload_id'], 'suggested_dataset':row['dataset'],
         'name_origin':'ticket_suggestion', 'alias_operation':'load_data', 'alias_parameter':'name'}
        for row in uploads.get('uploads', [])]
    loop._publication_request_source = source
    from data_agent.agent.publication.products import public_product_contracts
    context["selected_method_contracts"] = public_product_contracts({d['name'] for d in offered_tools})
    context['reusable_answer_policy'] = ('准确原答正文与引用按本轮必要候选提供。'
        '改写直接在本轮终稿写新正文，用产品与标量引用保留原答的准确结果，沿原一次审核；宿主按所引用的旧答确定改写对象，不重算。'
        'answer_materials是历史语境；body_in_history指本次messages（不计单独主system参数）的零基位置，同一原答正文只供一份。'
        '引用后宿主核当前来源、方法和正式成员，未引用的旧值不授当前事实。'
        '确有多个影响结果的候选时先用提问工具向用户确认，再引用所选原答。'
        '要改写或重述某个旧答，先按 answer_details 用 read_file（view=accepted_answer，source_answer选该答槽）读完全文；'
        '读完后该答已发布且仍有效的产品列入product_slots并标read_source，未读取的旧答只供语境，不能作为改写对象。')
    if read.rewrite_material is not None:
        context['rewrite_material'] = read.rewrite_material
    if carried:
        context['prior_deliveries'] = {
            rid: [{'answer_id': row['answer_id'],
                   'counts': {kind: len(refs) for kind, refs in row['products'].items()}}
                  for row in rows]
            for rid, rows in carried.items()}
        context['reusable_answer_policy'] += ('prior_deliveries 是仍有效且已实际写入旧答的产品。'
            '原问可仍有未完成的表达或解释，按真实缺口继续；这些已交付产品无需搜索工具或再计算。')
    from data_agent.agent.publication.answer_source import business_task_binding
    verified_history = read.messages if read.archive_digests is not None else None
    context['business_tasks'] = business_task_binding(loop.context, history=read.history,
                                                      verified_history=verified_history)
    # The current canonical request is independent of the persistent business.
    current_request = current_request_root(loop.context.analysis_state, loop.messages)
    context['request_slots'], context['original_request_slots'] = request_context_slots(
        loop.context.analysis_state, read.history, source['request_id'], current_request,
        verified_history=verified_history)
    context['business_binding'] = deepcopy(current_request.get('business_request')) if current_request else None
    if current_request and current_request.get('business_continuation'):
        context['business_continuation'] = {key:deepcopy(value)
            for key,value in current_request['business_continuation'].items()}
    registered = {ref['answer_id']: ref for ref in loop.context.analysis_state.accepted_answers}
    baseline_views = {aid: {'answer_ref': registered[aid]} for aid in context['answer_slots'].values()}
    admissions = read.admissions
    eligible = {kind: set() for kind in available}
    for (kind, ref), owners in admissions.items():
        if ref not in deferred[kind] and any({'candidate', 'selected'} <= roles for roles in owners.values()):
            eligible[kind].add(ref)
    context['answer_details'] = {slot: {'path':registered[aid]['path'],
        'expected_sha256':registered[aid]['sha256'].removeprefix('sha256:'),
        'source_view': {'view': 'accepted_answer', 'source_answer': slot, 'scopes': ['turn', 'session']}}
        for slot, aid in context['answer_slots'].items()}
    context['read_answer_sources'] = deepcopy(read.read_sources)
    context['product_slots'] = {}
    from data_agent.agent.publication.products import complete_product_groups
    complete_groups = complete_product_groups(available['claim'].values())
    def slot_metadata(kind, ref):
        p = available[kind][ref]
        metadata = {k:deepcopy(p[k]) for k in ('label','scope','unit','target','limitations') if k in p}
        if kind=='claim':
            from .renderer import product_label
            metadata['label']=product_label(p,allowed_paths=read.product_detail_paths.get(ref,[]))
        if kind == 'claim' and 'target' in metadata:
            metadata['target'] = _model_target(metadata['target'])
        return metadata
    for kind in eligible:
        for ref in sorted(eligible[kind]):
            context['product_slots']['product_'+str(len(context['product_slots']))] = {
                'kind':kind, 'ref':ref, **slot_metadata(kind, ref)}
            origins = [record['answer_id'] for req in host['requirements'] for record in prior_delivery_records(req)
                       if ref in record['products'][kind]]
            if origins:
                context['product_slots']['product_'+str(len(context['product_slots'])-1)]['accepted_answer_ids'] = list(dict.fromkeys(origins))
            members = complete_groups.get(ref) if kind == 'claim' else None
            if members and set(members) <= eligible['claim']:
                context['product_slots']['product_'+str(len(context['product_slots'])-1)]['members'] = members
    # A complete read offers that exact old answer's published products as its
    # own (read_source): the author binds them to re-express that answer; they
    # never become this request's evidence. A product this request already
    # offers keeps its own slot.
    for aid, products in sorted(read.read_products.items()):
        for kind, rows in products.items():
            for ref in sorted(rows):
                if ref in eligible[kind]:
                    continue
                available[kind].setdefault(ref, rows[ref])
                context['product_slots']['product_'+str(len(context['product_slots']))] = {
                    'kind':kind, 'ref':ref, **slot_metadata(kind, ref),
                    'accepted_answer_ids':[aid], 'read_source':True}
    if current_request and current_request.get('business_request', {}).get('arguments', {}).get('readback'):
        context['readback_product_policy'] = ('readback.product_refs所指成员与同业务其他准确原答的获准正式成员都列在product_slots，'
            '用产品标记选择才加入，accepted_answer_ids给准确原答。'
            '许可不等于必须选择，未发表或失效成员不提供，均不得重算。')
    context['model_view_instruction'] += ('带members的产品槽是原生产者的完整组，选择该槽即选择组内真实产品；'
        '完整比较或拟合分析优先选择完整组，再用行内引用解释重点，无需逐叶拼表或复述全部数值。'
        '范围明确只要求部分时仍只选相应产品；不得全选无关候选。')
    context['model_view_instruction'] += (
        '可在 Markdown 的 presentation 围栏中写 JSON 数组，每项以 product 指定本次所选产品槽；'
        '可填 title、columns（字段到列标签）、rows（字段到行标签）、note。'
        '未配置的位置沿用产品原文；实际值、单位、范围、方法与状态取自产品。')
    # Read handles project the same receipt originals; they grant no new
    # filesystem authority and never replace the immutable publication proof.
    receipts={r['id']:r for r in loop.context.analysis_state.tool_receipts}
    detail_handles={}
    for row in context['product_slots'].values():
        p=available[row['kind']][row['ref']]
        for proof in p.get('basis_refs', []):
            receipt=receipts.get(proof['receipt_id'])
            if receipt and receipt.get('detail_ref'):
                ref=receipt['detail_ref']
                detail_handles[receipt['id']]={'receipt_id':receipt['id'],'result_ref':ref['path'],
                    'file_sha256':ref['sha256'].removeprefix('sha256:')}
    context['product_details']=list(detail_handles.values())
    from data_agent.agent.publication.answer_references import build_reference_catalog, compact_reference_roles, compact_reference_tables, expand_reference_tables, reference_slots, terminal_reference_catalog
    reference_claim_ids = set(context['answer_request']['claim_refs'])
    reference_claim_ids.update(eligible['claim'])
    reference_claim_ids.intersection_update(row[0] for row in context['claims'])
    reference_catalog = build_reference_catalog([p for cid,p in available['claim'].items() if cid in reference_claim_ids],
        product_slots=context['product_slots'], requirements=[owner],
        execution_texts=[row for row in read.execution_texts
            if row['origin']['product_ref'] in eligible[row['origin']['product_kind']]])
    # Source-specific operands are restricted to saved rendered products/paths;
    # a supporting claim does not expose every unrendered leaf in its receipt.
    source_catalog = read.source_catalog
    source_ids = {r['claim_id'] for r in source_catalog.values() if r.get('claim_id')}
    source_ids.update(row['origin']['product_ref'] for row in source_catalog.values()
                      if row['kind']=='execution_text' and row['origin']['product_kind']=='claim')
    reference_catalog = {ref: row for ref, row in reference_catalog.items()
                         if row.get('claim_id') not in source_ids or ref in source_catalog}
    def current_operand(row):
        if row['kind'] != 'execution_text':
            return True
        origin = row['origin']
        product = available[origin['product_kind']].get(origin['product_ref'])
        return product is not None and digest(encode(product)) == origin['product_sha256']
    reference_catalog.update((key,row) for key,row in source_catalog.items() if current_operand(row))
    from data_agent.agent.publication.answer_source import build_view
    context['answer_materials'] = {}
    historical_catalog = {}
    source_products = {('claim',cid) for cid in source_ids}
    source_products.update((row['origin']['product_kind'],row['origin']['product_ref'])
                           for row in source_catalog.values() if row['kind']=='execution_text')
    # Navigation keeps the public answer, while binding a historical quantity
    # or inspecting its private product metadata requires the exact read.
    associated_answers = {row['answer_id'] for row in read.read_sources}
    for slot, aid in context['answer_slots'].items():
        if aid not in associated_answers:
            # Navigation supplies canonical public prose, not an unselected
            # answer's private snapshot or authority to reuse its products.
            from data_agent.session.public_messages import _validate_reply_reference
            replies = [m for m in read.messages if m.get('role') == 'assistant'
                       and m.get('answer_ref') == registered[aid]
                       and not m.get('inherited_from') and not m.get('publication_rejected')
                       and not m.get('execution_internal')]
            if len(replies) != 1:
                continue
            reply, = replies
            try:
                _validate_reply_reference(reply)
            except ValueError:
                continue
            supplied = [i for i,m in enumerate(provider_messages)
                        if m.get('role') == 'assistant' and m.get('content') == reply['content']]
            body = ({'body_in_history': supplied[0]} if len(supplied) == 1 else {'body': reply['content']})
            context['answer_materials'][slot] = {'answer_id': aid, **body,
                'body_sha256': registered[aid]['content_sha256'], 'context_only': True}
            continue
        original = accepted_answers.read_answer(loop.session_id, registered[aid], reads=read.answer_reads)
        material, catalog = build_view(original, 'turn',method_members=snapshot._method_members, reads=read.answer_reads)
        source_products.update((row['kind'],row['ref']) for row in material['products'])
        supplied = [index for index, message in enumerate(provider_messages)
                    if message.get('role') == 'assistant' and message.get('content') == material['body']]
        body = ({'body_in_history': supplied[0]} if supplied else {'body': material['body']})
        # The public evidence view selects members, not the internal method
        # context. Rewrites still need the original parameters and limitations
        # of those exact whole members; no other private products are added.
        material_ids={claim['id'] for claim in material['claims']}
        context['answer_materials'][slot] = {'answer_id': aid, **body,
            'body_sha256': digest(material['body']), 'context_only': True,
            'claims': [{key: _model_target(c[key]) if key=='target' else deepcopy(c[key])
                        for key in ('id','label','target','unit','scope','limitations')}
                       for c in original['source_snapshot']['claims'] if c['id'] in material_ids],
            'outcomes': deepcopy(original['requirement_outcomes'])}

        for ref, operand in catalog.items():
            if not current_operand(operand):
                continue
            if ref in reference_catalog:
                current,saved=deepcopy(reference_catalog[ref]),deepcopy(operand)
                # Product slots locate this frame; a quantity's optional x
                # locator is not part of its canonical numeric proof.
                if current.get('kind') in {'quantity','coordinate'} and current.get('kind')==saved.get('kind'):
                    for item in (current,saved):
                        item.pop('product_slots',None)
                        if item['kind']=='quantity':item.pop('coordinate',None)
                if current!=saved:
                    raise ContractError('answer_source_conflict', '当前与历史引用的准确身份冲突。')
            historical_catalog[ref] = operand
    # Read-only original answers supply their actually retained input quotes;
    # selecting a result never revives every private parameter in that receipt.
    accepted_references = source_catalog.keys() | historical_catalog.keys()
    reference_catalog = {key:row for key,row in reference_catalog.items()
        if row['kind']!='execution_text' or key in accepted_references
        or (row['origin']['product_kind'],row['origin']['product_ref']) not in source_products}
    reference_catalog.update(historical_catalog)
    qualified_quantities=set(read.quantity_refs)
    reference_catalog={key:row for key,row in reference_catalog.items()
        if row['kind'] not in {'quantity','coordinate','window_record'} or key in qualified_quantities}
    operands = terminal_reference_catalog(reference_catalog)
    operand_slots = reference_slots(operands)
    context['answer_references'] = {slot: operands[ref] for slot, ref in operand_slots.items()}
    context['model_view_instruction'] += ('execution_text引用只显示准确调用参数原文；可用[[value:标量槽名]]引用，'
        '无需重抄代码。它不证明结果、算法正确或所有分支执行，其中数字不能参与数量运算。'
        '原文仍是拟公开开放内容，随本次原一次审核核请求与披露限制，不自动选择整个产品。')
    context['model_view_instruction'] += (
        ' 正文引用数量时用[[value:标量槽名]]引用实际 answer_references 槽，按业务含义、路径和单位核原值；'
        '派生只用calculations声明的六种一层运算。列名、观测范围和值尺度参数不能证成实际比例尺度。'
        '规则引用不产生数据事实；坐标、示例、假设及程序算术保其证据边界，不能替代实际交付。'
        '建议分段保完整 AND、触发和停止条件。未来条件仍待观察，先交付不依赖该条件的当前结果。'
        'remaining_answer_obligations 是所有尚未闭合的原文义务。保完整结果、方法、操作和开放内容；正文连接本轮用途，避免重复已交付事实和共同限制。'
        'answer_request.source_gap 有 next_step 时宿主会给出这一个动作，正文只补必要说明。')
    from data_agent.agent.publication.contracts import METHOD_SCOPE_GUIDANCE
    context['model_view_instruction'] += METHOD_SCOPE_GUIDANCE + (
        '正式图使用现有create_chart的purpose=evidence/insight及原证据合同；'
        'exploratory只供探索查看，不是正式答案产品，不补足正式图义务。'
        '只有无新要求且原任务确已完整完成的回读才可仅给精确回链。')
    quantity_example = next((key for key,row in context['answer_references'].items()
        if row['kind'] == 'quantity' and row.get('path') == []), None)
    if quantity_example is not None:
        context['content_example'] = '结合已核结果 [[value:%s]]，解读其适用范围，实际业务含义仍须结合原口径。' % quantity_example
        context['model_view_instruction'] += 'content_example演示本轮真实标量标记的写法，只作格式参考，不是新增结果或建议。'
    full_product_slots = context['product_slots']
    context['product_slots'] = _share_slot_claim_metadata(context)
    if context['product_slots'] != full_product_slots:
        context['model_view_instruction'] += (
            ' product_slots带claim_metadata=true时，scope/limitations由同ref的claims行和catalog_context提供；target_ref引用catalog_context.targets，方法和指标均保留；parameters_ref同样引用catalog_context.parameters。')
    from data_agent.agent.request_context import compact_request_context
    compact_reference_roles(context)
    compact_reference_tables(context)
    compact_request_context(context, source, provider_messages)
    context['model_view_instruction'] += (
        ' request_source.text_in_history是本次messages（不计单独主system参数）中完整原问的零基位置，text_sha256核其原字节；span按start/end从该用户消息取原文，全部ref仍可用。'
        'answer_request.source_ref及原问字段中的{source_ref:...}均指该完整原问，不缩小回答分母。'
        'answer_references的role_ref为reference_roles零基索引，精确代替producer_role；路径、原值、单位和方法能力未删。')
    context['model_view_instruction'] += (' source_claim_rows按claims零基行号精确表示source_claim_refs；原产品ID取该行id，不授其他叶或产品。')
    if context.get('answer_reference_tables'):
        context['model_view_instruction'] += ('answer_reference_tables按claim_id和path共享claims原值；path为该claim.value内的精确数组路径，columns列出键及共同引用属性，key=null表示原数组元素；'
            'row_slots的行号与原表行号相同、列按columns排列；slot_products按实际引用槽保存各点的product_slots连接，不改变共享列描述。coordinate_from_row=true时coordinate为原产品整行，kind=coordinate的值取该行x，path仍指原列。每个非null槽仍是实际ref，其原值为该claim.value[行号][列key]；null不提供引用。')
    if context.get('answer_execution_text_tables'):
        context['model_view_instruction'] += ('answer_execution_text_tables共享准确执行参数引用描述；每个rows项[实际引用槽,产品ref]使用该表reference及source_product={kind:product_kind,ref:产品ref}。product_rows=true时第二项是claims的零基行号，产品ref取该行id；answer_references中的source_claim_rows同样精确表示source_claim_refs。未删引用、产品或原参数。')
    # Check the final actual view, including uploads, exact baselines and slots.
    # A capacity gap cannot erase verified products or approve unread prose.
    if measure(context) > policy.input_allowance:
        context['model_view_issue']={'code':'publication_context_size',
            'reason':'必要交付及上下文超过当前模型完整请求的token容量预算；原件与产品保留，开放解释未核。'}
    if context.get('model_view_issue'):
        original_effects={effect['id']:effect for effect in host['effects']}
        context['effects']=[deepcopy(original_effects[effect['id']]) for effect in context['effects']]
        context['answer_request']={'text':owner['source_request'],
            'claim_refs':[ref for ref in owner.get('context_claim_ids',owner['claim_ids'])
                          if ref in {p['ref'] for p in full_product_slots.values() if p['kind'] == 'claim'}]}
        context['claims']=[]
        context['product_slots']=full_product_slots
        context['answer_references']={}
        context.pop('answer_execution_text_tables',None)
        context.pop('answer_reference_tables', None)
        context.pop('reference_roles', None)
        context.pop('catalog_context',None)
        context.pop('rewrite_material', None)
        context['model_view_instruction']='容量不足；可用product_slots选择原已核产品，开放解释本轮未核。原必要义务不变，不得宣称全部完成。request_source.text_in_history指本次messages（不计单独主system参数）的完整用户原问，span按start/end取原文；answer_request.source_ref指该完整原问。'
        compact_request_context(context, source, provider_messages)
    loop._publication_model_view_issue=context.get('model_view_issue')
    loop._publication_request_view = context
    offered_references = expand_reference_tables(context)
    loop._publication_terminal_products = {**available, 'baseline_views': baseline_views,
        'read_sources': deepcopy(read.read_sources),
        'terminal_references': {slot: {'ref': ref, 'operand': reference_catalog[ref]}
                                for slot, ref in operand_slots.items()
                                if slot in offered_references}}
    return instruction+encode(context)


def _share_slot_claim_metadata(context):
    """A presentation slot points to the same offered claim and its metadata."""
    fields=context['claim_fields']
    claims={row[fields.index('id')]:row[fields.index('target_ref')] for row in context['claims']}
    result={}
    for key,slot in context['product_slots'].items():
        if slot['kind']=='claim' and slot['ref'] in claims:
            shared={k:v for k,v in slot.items() if k not in {'scope','limitations','target'}}
            target=claims[slot['ref']]
            if target is not None:shared['target_ref']=target
            result[key]=dict(shared,claim_metadata=True)
        else:result[key]=slot
    return result


def model_publication_context(host, state, owner, *, rows, completed_detail,
                              source_claim_ids=()):
    """Project the issued catalogue; proofs never occupy model slots."""
    visible = {cid for req in host["requirements"] if not req["withdrawn"]
               for cid in req.get("context_claim_ids", req["claim_ids"]) + req["claim_ids"]}
    visible.difference_update(completed_detail['claim'] - set(source_claim_ids))
    context = {k: v for k, v in host.items() if k not in {'requirements', 'current_use_views', 'claims'}}
    for kind, key in (('artifact', 'artifacts'), ('effect', 'effects')):
        context[key] = [p for p in host.get(key, []) if p['id'] not in completed_detail[kind]]
    context['answer_request'] = {'text':owner['source_request'],
                                'claim_refs':[ref for ref in owner.get('context_claim_ids',owner['claim_ids']) if ref in visible]}
    if owner.get('gap_context', {}).get('next_step'):
        context['answer_request']['source_gap'] = deepcopy(owner['gap_context'])
    business = owner.get('business_context', {})
    if business:
        context['business_task'] = deepcopy(business)
    context["catalogue_fields"]=["id","kind","metrics","quantity","parameters","declared_delivery_ids"]
    # The complete predispatch step membership stays in immutable receipts and
    # is not repeated on every catalogue row of the model view.
    rows = [dict(row, declared_delivery_ids=[]) for row in rows]
    context["catalogue"]=[[row[k] for k in context["catalogue_fields"]] for row in rows if (set(row["artifact_ids"]) - completed_detail["artifact"]) or (set(row.get("effect_ids", [])) - completed_detail["effect"])]
    catalogue_by_claim={r["id"]:r for r in rows if r["claim_ids"]}
    tables = {"scopes":[],"limitations":[],"targets":[],"parameters":[]}
    indexes = {key:{} for key in tables}
    def intern(key, value):
        encoded = encode(value)
        if encoded not in indexes[key]:
            indexes[key][encoded] = len(tables[key])
            tables[key].append(deepcopy(value))
        return indexes[key][encoded]
    def target_view(target):
        value=_model_target(target)
        if "parameters" in value:value["parameters_ref"]=intern("parameters",value.pop("parameters"))
        product=value.get("business_product")
        if isinstance(product,dict) and "parameters" in product:
            product["parameters_ref"]=intern("parameters",product.pop("parameters"))
        return value
    # A fixed column schema removes repeated field names without losing IDs.
    context["claim_fields"] = ["id","label","value","unit","scope_ref","limitations_ref","target_ref","delivery_kind","quantity","declared_delivery_ids"]
    context["claims"] = [[c["id"],c["label"],deepcopy(c["value"]),c["unit"],
                          intern("scopes",c["scope"]),intern("limitations",c["limitations"]),
                          intern("targets",target_view(c["target"])) if "target" in c else None,
                          catalogue_by_claim.get(c["id"],{}).get("kind"),catalogue_by_claim.get(c["id"],{}).get("quantity"),
                          catalogue_by_claim.get(c["id"],{}).get("declared_delivery_ids",[])]
                         for c in host["claims"] if c["id"] in visible]
    context["catalog_context"] = tables
    context["model_view_schema"] = "publication_model_view.v4"
    context["model_view_instruction"] = "claims每行按claim_fields命名；delivery_kind非空的claim ID同时是宿主目录ID；scope_ref/limitations_ref/target_ref为catalog_context数组精确索引；target及其business_product的parameters_ref精确引用catalog_context.parameters，参数没有省略或改变。完整证明只在宿主，引用原ID，不补值或猜路径。"
    receipts = {r["id"]:r for r in state.tool_receipts}
    deferred_details = {}
    for claim in host["claims"]:
        if claim["id"] in visible:
            continue
        for proof in claim["basis_refs"]:
            receipt = receipts.get(proof["receipt_id"])
            if receipt is None: continue
            key = (receipt["id"], proof["result_sha256"])
            item = deferred_details.setdefault(key, {"receipt_id":receipt["id"], "result_ref":receipt["detail_ref"]["path"],
                         "result_sha256":proof["result_sha256"], "file_sha256":receipt["detail_ref"]["sha256"].removeprefix("sha256:"), "claim_ids":[]})
            if claim["id"] not in item["claim_ids"]: item["claim_ids"].append(claim["id"])
    context["deferred_details"] = list(deferred_details.values())
    # The soft target never truncates a required value or excludes a source.
    # Expand to the actual whole-request allowance; split only at its hard bound.
    context["model_view_instruction"] += (
        "工具参数使用当前实际提供的合同，selected_method_contracts描述产出。"
        "续问补充先前仅在回执中计算的指标时，从deferred_details选对应回执，"
        "用read_file的raw视图读取path=result_ref、expected_sha256=file_sha256，必要时读完分页。"
        "读取后使用本轮目录中该字段的标量或产品引用，保留原方法和来源。"
        "工具的实际参数、来源版本和产物由宿主绑定回执。预算按完整请求token核算，软目标不改变必答分母。"
    )
    from data_agent.agent.publication.contracts import public_effect, EFFECT_VALUE_GUIDANCE
    context['effects'] = [public_effect(effect, [c for c in host['claims'] if c['id'] in visible])
                          for effect in context.get('effects', [])]
    if any(effect.get('details_claim_refs') for effect in context['effects']):
        context['model_view_instruction'] += EFFECT_VALUE_GUIDANCE
    return context


def _review_once(loop, request):
    if getattr(loop,"_publication_audit_used",False):
        raise ContractError("audit_budget","本轮审核额度已使用。")
    loop._publication_audit_used=True
    client=loop.auxiliary_llm_client or loop.client
    from data_agent.llm.client import LLMClient
    turn = getattr(loop.context, 'turn_state', None)
    guard = turn.ensure_time_remaining if turn is not None else None
    from data_agent.agent.publication.audit import admit_review, review_frame
    from data_agent.agent.publication.live_review import INSTRUCTIONS, review_view, output_reserve, fix_scope
    from data_agent.llm.client import bind_request_purpose, bind_request_frame, bind_request_guard
    if guard is not None:
        guard()
    frame = review_frame(request)
    with _owned_snapshots._publication_phase(loop, 'review_view', draft_digest=request['draft_digest']):
        view = review_view(request)
    with _owned_snapshots._publication_phase(loop, 'wire_encode', draft_digest=request['draft_digest']):
        encoded = encode(view)
    if isinstance(client, LLMClient):
        reserve = output_reserve(view, client)
        timeout = min(client.timeout, 600)
        remaining = guard() if guard is not None else None
        if remaining is not None:
            timeout = min(timeout, remaining)
        client = client.for_purpose(max_tokens=reserve, timeout=timeout)
    started = monotonic()
    # SDK/network/queue/service waiting is inclusive wall time, not model CPU.
    with _owned_snapshots._publication_phase(loop, 'sdk_wait', draft_digest=request['draft_digest'], inclusive=True):
        loop._publication_review_client = client
        response = None
        try:
            interrupted = getattr(loop, '_interrupt_event', None)
            if interrupted is not None and interrupted.is_set():
                raise ContractError('cancelled', '本轮已停止。')
            if guard is not None:
                guard()
            with bind_request_purpose("publication_review"), bind_request_frame(frame), bind_request_guard(guard):
                response=client.chat_once([{ "role":"user","content":encoded}],system=INSTRUCTIONS,response_format={"type":"json_object"})
        finally:
            loop._publication_review_client = None
            if response is None:
                loop._publication_review_metrics={'status':'no_response','purpose':'publication_review',
                    'draft_digest':request['draft_digest'],'sdk_wall_seconds':monotonic()-started,
                    'prompt_tokens':None,'completion_tokens':None,'reasoning_tokens':None,
                    'fix_scope':None,'independent_quality':'unassessed'}
                logging.getLogger(__name__).info('publication_review_baseline %s',encode(loop._publication_review_metrics))
    with _owned_snapshots._publication_phase(loop, 'frame_admission', draft_digest=request['draft_digest']):
        metrics={'request_digest':digest(encoded),'draft_digest':request['draft_digest'],
            'sdk_wall_seconds':monotonic()-started,'request_bytes':len(encoded.encode('utf-8')),
            'response_bytes':len(response.text.encode('utf-8')),
            'purpose':'publication_review','model':getattr(client,'model_id',None),
            'max_tokens':getattr(client,'max_tokens',None),'timeout':getattr(client,'timeout',None),
            'prompt_tokens':getattr(response,'prompt_tokens',None),'completion_tokens':getattr(response,'completion_tokens',None),
            'reasoning_tokens':getattr(response,'reasoning_tokens',None),'fix_scope':fix_scope(view,response),
            'independent_quality':'unassessed','false_rejections':None,'missed_detections':None}
        loop._publication_review_metrics=metrics
        logging.getLogger(__name__).info('publication_review_baseline %s',encode(metrics))
        return admit_review(request,response,expected_frame=frame)


def publish(loop, draft):
    if not isinstance(draft, PreparedDraft) or draft.snapshot is None:
        raise ContractError('request_terminal_draft', '新请求须经规范终稿准入。')
    if _owned_snapshots._publication_root(loop, draft.snapshot.as_dict()) is None:
        raise ContractError('request_origin', '当前请求没有唯一规范原问，不能发布。')
    with _owned_snapshots._publication_phase(loop, 'publish_total', inclusive=True):
        service = _publication_service_for(loop, draft)
        with _owned_snapshots._publication_phase(loop, 'service_publish', inclusive=True):
            answer = service.publish(draft)
        return _record_candidate(loop, draft, answer)


def _publication_service_for(loop, raw):
    snapshot = raw.snapshot
    if raw.snapshot_digest != snapshot.digest:
        exc = ContractError('stale_terminal_products', '终稿快照已经变化。')
        accepted_answers._archive_candidate(loop, snapshot, raw, [{'code': exc.code, 'reason': str(exc)}])
        raise ContractError('request_terminal_draft', '宿主终稿合同错误：'+exc.code, path=exc.path)
    cache=getattr(loop,"_publication_service",None)
    read = loop._publication_runtime
    _owned_snapshots._verify_publication_state(loop,snapshot.as_dict(),read)
    if (cache is None or cache.snapshot.digest!=snapshot.digest or cache.product_detail_paths!=read.product_detail_paths
            or cache.quantity_refs!=read.quantity_refs
):
        # One audit budget belongs to this turn even if a late snapshot changed.
        used=getattr(loop,"_publication_audit_used",False)
        cache=PublicationService(snapshot,auditor=None if used else lambda request: _review_once(loop,request),model_view_issue=getattr(loop,"_publication_model_view_issue",None),
            current_request_id=(_owned_snapshots._publication_root(loop,snapshot.as_dict()) or {}).get('source_message_ref'),
            prior_context=read.review_context, execution_texts=read.execution_texts,
            product_detail_paths=read.product_detail_paths, quantity_refs=read.quantity_refs)
        loop._publication_service=cache
    return cache


def _record_candidate(loop, raw, answer):
    loop._accepted_answer=answer.as_dict()
    rejected=[t for t in loop._accepted_answer["render_trace"] if t["disposition"] in {"reject","rejected","unassessed"}]
    if rejected or loop._accepted_answer["issues"]:
        accepted_answers._archive_candidate(loop,raw.snapshot,raw.encoded,loop._accepted_answer["issues"]+rejected)
    return loop._accepted_answer["body"],None




def commit(loop,assistant_msg,final_text, *, stop=None):
    service = getattr(loop, '_publication_service', None)
    if service is not None and _owned_snapshots._publication_root(loop, service.snapshot.as_dict()) is None:
        return '最终回答未能可靠保存，未发布成功结果：request_origin。'
    with _owned_snapshots._publication_phase(loop, 'commit_total',
            draft_digest=(getattr(loop, '_accepted_answer', None) or {}).get('draft_digest', ''), inclusive=True):
        return _commit(loop, assistant_msg, final_text, stop=stop)


def _stop_gap(part):
    return part.get('stop_gap') is True


def _reviewed_deliverables(answer):
    """What a stop may deliver of a reviewed answer: accepted products and reviewed named gaps."""
    return (any(accepted_render_rows(answer, {'claim', 'artifact', 'effect'}, visible=True))
            or any(_stop_gap(row) for row in accepted_render_rows(answer, {'text'}, visible=True)))


def _chart_state(loop, host, tool_name=None):
    """The required chart's actual state among the products ``host`` still holds (None when not asked for)."""
    from data_agent.agent.request_context import current_request_root
    root = current_request_root(loop.context.analysis_state, loop.messages)
    if root is None:
        return None
    request_id = root['source_message_ref']
    current = {row['id'] for row in loop.context.analysis_state.answer_requirements
               if row.get('source_message_ref') == request_id}
    return _stopped_chart(loop, request_id, current, host, tool_name)


def _stop_issue(loop, code, tool_name, host):
    """What the composition says about a stopped turn, judged on the products ``host`` still holds."""
    return {'code': 'execution_stopped', 'reason': '执行已停止，仍有原请求内容未交付。',
            'stop_code': code, 'stopped_chart': _chart_state(loop, host, tool_name)}


def _lost_reviewed_charts(answer, previous, current, denied=()):
    """Charts the reviewed answer showed that the commit re-check no longer holds.

    Each keeps the title its reviewed composition showed, which is public there,
    unless a revoked source withdrew the chart.
    """
    reviewed = {row['id']: row for row in previous.get('artifacts', [])}
    held = {row['id'] for row in current.get('artifacts', [])}
    return [{'ref': ref,
             'title': '' if ref in denied else reviewed[ref].get('target', {}).get('parameters', {}).get('title') or ''}
            for row in accepted_render_rows(answer, {'artifact'}, visible=True)
            if (ref := row['ref']) in reviewed and reviewed[ref].get('type') == 'chart' and ref not in held]


def _retain_unchanged_deliveries(loop, previous, fresh, answer, *, retained_text_only=None, stop=None):
    """On product invalidation, keep only independently verified old products."""
    old, current = previous.as_dict(), fresh.as_dict()
    fence = ('session_id', 'turn_id', 'history_revision', 'requirement_revision', 'confirmation_refs')
    if any(old[key] != current[key] for key in fence) or [
            continuation_requirement_identity(req) for req in old['requirements']] != [
            continuation_requirement_identity(req) for req in current['requirements']]:
        raise ContractError('publication_snapshot', '答复的原请求、确认或执行计划已变化。')
    lost = False
    for kind in ('claims', 'artifacts', 'effects'):
        originals = {row['id']: row for row in old.get(kind, [])}
        remaining = {row['id']: row for row in current.get(kind, [])}
        if any(originals.get(ref) != row for ref, row in remaining.items()):
            raise ContractError('publication_snapshot', '当前快照含本次交付未核定的新产品。')
        lost = lost or originals.keys() != remaining.keys()
    if not lost:
        raise ContractError('publication_snapshot', '终局生成后当前交付快照已变化。')
    # A stopped turn keeps its stop wording. A reviewed chart the re-check no
    # longer holds is named by its own product, for a normal commit and a stop alike.
    issue = (_stop_issue(loop, stop['code'], stop.get('tool_name'), current) if stop else
             {'code': 'publication_product_invalidated',
              'reason': '部分来源或产物在提交前失效，相关结果和解释未完成。'})
    from data_agent.session.source_revocation import revoked_versions
    revoked = revoked_versions(loop.session_id)
    issue['lost_charts'] = _lost_reviewed_charts(
        answer, old, current, accepted_answers.revoked_answer_products(answer, revoked)[1] if revoked else ())
    return _publish_fallback(loop, fresh, issue,
        {'schema': SCHEMA, 'sections': [], 'submission_trace': answer.get('submission_trace', {})},
        retain_from=answer, retained_text_only=retained_text_only)


def _reviewed_text_sources(part):
    mechanical = part.get('mechanical_sources', {})
    return (set(part.get('claim_refs', ())) | set(part.get('inline_claim_refs', ()))
            | set(part.get('semantic_sources', ())) | set(mechanical.get('claims', ()))
            | set(mechanical.get('requirements', ()))
            | {row['ref'] for row in mechanical.get('products', ())})


def _independent_reviewed_text(answer, current, owners, *, state, execution_texts=(),
                               quantity_refs=None, product_detail_paths=None, only=None):
    """Keep exact reviewed spans whose full original support remains available."""
    _render_spans = {}
    old = answer['source_snapshot']
    projected = {r['id']:r for r in current['requirements'] if not r['withdrawn']}
    required = ('gap', 'gap_context', 'pending_deliveries', 'claim_ids', 'artifact_ids', 'effect_ids', 'prior_deliveries')
    unchanged = {r['id'] for r in old['requirements'] if r['id'] in projected and all(
        r.get(key) == projected[r['id']].get(key) for key in required)}
    lost_owners = {}
    for product in accepted_render_rows(answer, {'claim','artifact','effect'}, visible=True, spans=_render_spans):
        still_owned = owners.get((product['kind'], product['ref']), ())
        lost = set(product['requirement_ids']) - set(still_owned)
        unchanged.difference_update(lost)
        lost_owners.setdefault(product['ref'], set()).update(lost)
    evidence = {row['id']: row for key in ('claims','artifacts','effects') for row in current.get(key, ())}
    retained = []
    context_traces=None
    verified_contexts=set()
    from .review_contract import PROTOCOL
    markdown_review = (answer.get('schema') == SCHEMA
                       and answer.get('review_context', {}).get('wire_protocol') == PROTOCOL
                       and answer.get('audit_status') == 'reviewed')
    for part in accepted_render_rows(answer, {'text', 'hypothesis'}, visible=True, spans=_render_spans):
        if only is not None and not only(part):
            continue
        if part.get('semantic_reviewed') is not True and not (
                markdown_review and part['kind'] == 'text'
                and 'semantic_reviewed' not in part and part.get('purpose') is None):
            continue
        requirements = set(part['requirement_ids'])
        refs = _reviewed_text_sources(part)
        scope = projected.keys() if part.get('segment_sources_only') is True else unchanged
        if part['kind']=='hypothesis':
            old_part = next((row for row in old.get('hypotheses', ()) if row['part_id']==part['part_id']), None)
            current_part = next((row for row in current.get('hypotheses', ()) if row['part_id']==part['part_id']), None)
            old_claims = {row['id']: row for row in old['claims']}
            current_claims = {row['id']: row for row in current['claims']}
            from data_agent.agent.hypotheses import candidate_execution_scope
            if not accepted_answers.hypothesis_fragment_current(part, old_part, current_part, old_claims, current_claims,
                    execution_scope=candidate_execution_scope(state, old_part,
                        old.get('hypothesis_execution_contexts', {})) if old_part else None):
                continue
            # Current proof is required for every semantic dependency. The
            # existing lost_owners check below covers actual formal products;
            # context-only measurements need not become extra public duties.
            scope = projected.keys()

        if (not requirements <= scope or not refs <= evidence.keys() | scope
                or any(requirements & lost_owners.get(ref, set()) for ref in refs)):
            continue
        if part.get('host_bindings'):
            from .answer_references import validate_host_bindings
            try:
                validate_host_bindings({'claims':current['claims'], 'requirements':current['requirements'],
                    'execution_texts':execution_texts, '_quantity_refs':quantity_refs},
                    dict(part,claim_refs=part.get('claim_refs', part.get('inline_claim_refs', [])),
                         text=rendered_text(answer,part, spans=_render_spans)))
            except ContractError:
                continue
        from .answer_source import method_context_members
        contexts=[]
        if context_traces is None:
            context_traces=tuple(accepted_render_rows(answer,{'limitation'},visible=True,spans=_render_spans))
        for context in context_traces:
            if not context.get('scope_bindings') or not any(row['part_id']==part['part_id'] for row in context['scope_bindings']):continue
            if id(context) not in verified_contexts:
                method_context_members(answer,context,spans=_render_spans)
                verified_contexts.add(id(context))
            bindings=[row for row in context['scope_bindings'] if row['part_id']==part['part_id']]
            members=[{key:row[key] for key in ('kind','claim_id','path')} for row in bindings]
            claims_in_context=list(dict.fromkeys(row['claim_id'] for row in bindings))
            context=dict(context,scope_bindings=bindings,scope_claims=claims_in_context,
                ref=context.get('ref') if context.get('ref') in claims_in_context else claims_in_context[0])
            if product_detail_paths is not None and any(path not in product_detail_paths.get(member['claim_id'],())
                    for member in members for path in context.get('product_detail_paths',())):continue
            decisions=[deepcopy(trace) for trace in accepted_render_rows(answer,{'constraint'}, spans=_render_spans)
                if trace.get('purpose')=='product_presentation'
                and trace.get('presentation_position',{}).get('owner',{}).get('ref') in context['scope_claims']
                and any(row['part_id']==context['part_id'] for row in trace.get('owner_ranges',()))]
            contexts.append(dict(deepcopy(context),text=rendered_text(answer,context, spans=_render_spans),_presentation_traces=decisions))
        retained.append(dict(deepcopy(part),text=rendered_text(answer,part, spans=_render_spans),method_contexts=contexts))
    return retained


def _retained_product_presentations(answer,snapshot,owners,detail_paths):
    """Reuse accepted presentations only at the same original product and scope."""
    _render_spans = {}
    from .renderer import presentation_slots
    host=snapshot.as_dict()
    positions=presentation_slots(host,{str(i):{'kind':kind,'ref':ref} for i,(kind,ref) in enumerate(owners)},
        identity=snapshot.digest,product_detail_paths=detail_paths,method_members=snapshot._method_members)
    current={encode(row['source_binding']):row for row in positions if row.get('readonly')}
    retained=[]
    old_artifacts={row['id']:row for row in answer['source_snapshot']['artifacts']}
    visible_owners={}
    for row in accepted_render_rows(answer,{'artifact'},visible=True, spans=_render_spans):
        visible_owners.setdefault(row['ref'],set()).update(row['requirement_ids'])
    votes={row['part_id']:row for row in accepted_render_rows(answer,{'constraint'}, spans=_render_spans)
        if row.get('purpose')=='chart_presentation' and row.get('semantic_reviewed') is True}
    for artifact in host['artifacts']:
        ref=artifact['id']
        owned=set(owners.get(('artifact',ref),()))
        vote=votes.get('chart:'+ref)
        if (artifact.get('type')=='chart' and owned and old_artifacts.get(ref)==artifact
                and vote is not None and set(vote['requirement_ids'])==owned
                and visible_owners.get(ref)==owned):
            retained.append({'purpose':'chart_presentation','artifact':deepcopy(artifact),
                'requirement_ids':sorted(owned)})
    for trace in accepted_render_rows(answer,{'constraint'}, spans=_render_spans):
        position=trace.get('presentation_position',{})
        if (not trace.get('semantic_reviewed') or not position.get('readonly')
                or position.get('role')!='execution_data'):continue
        row=current.get(encode(position.get('source_binding')))
        text=trace.get('presentation_text')
        if row is None or text!=row['original_text'] or text!=position.get('original_text'):continue
        if trace.get('presentation_source')!={'start':0,'end':len(text),'sha256':digest(text)}:continue
        # An accepted vote without its actual original owner span is no public
        # delivery and cannot seed a failed-commit recovery.
        ranges=trace.get('owner_ranges',())
        if not any(rendered_text(answer,part, spans=_render_spans) is not None
                and position['path'] in part.get('product_detail_paths',())
                and any(all(part.get(key)==span.get(key) for key in ('part_id','start','end')) for span in ranges)
                for part in accepted_render_rows(answer,{position['owner']['kind']},visible=True, spans=_render_spans)
                if part.get('ref')==position['owner']['ref']):continue
        retained.append(dict(deepcopy(row),text=text))
    return retained


def _publish_fallback(loop, snapshot, issue, document, *, prepared=None, retain_from=None,
                      retained_text_only=None, require_product=False):
    """Retain a prepared composition or previously admitted independent products."""
    _render_spans = {}
    from data_agent.agent.publication.deliveries import formal_product_owners

    read = loop._publication_runtime
    owners = prepared.product_owners if prepared else {}
    if retain_from is not None:
        accepted = {}
        whole_products = {}
        for trace in accepted_render_rows(retain_from, {'claim', 'artifact', 'effect'}, visible=True, spans=_render_spans):
            key = (trace['kind'], trace['ref'])
            accepted.setdefault(key, set()).update(trace['requirement_ids'])
            if not trace.get('inline'):
                whole_products.setdefault(key, set()).update(trace['requirement_ids'])
        owners = formal_product_owners(read.admissions, retained=accepted)
        document = {**document, 'sections': [
            {'requirement_ids': retained_owners, 'parts': [{'kind': kind, 'ref': ref}]}
            for (kind, ref), retained_owners in
            formal_product_owners(read.admissions, retained=whole_products).items()
        ]}
    draft = PreparedDraft(encode(document), snapshot.digest, snapshot=snapshot,
        product_admissions=prepared.product_admissions if prepared else read.admissions, product_owners=owners,
        literal_evidence=prepared.literal_evidence if prepared else None)
    retained_text = _independent_reviewed_text(retain_from, snapshot.as_dict(), owners,
        state=loop.context.analysis_state, execution_texts=read.execution_texts,
        quantity_refs=read.quantity_refs, product_detail_paths=read.product_detail_paths,
        only=retained_text_only) if retain_from else []
    retained_presentation=(_retained_product_presentations(retain_from,snapshot,owners,
        read.product_detail_paths) if retain_from else [])
    service = PublicationService(snapshot, model_view_issue=issue,
                                 prior_context=read.review_context,
                                 current_request_id=(_owned_snapshots._publication_root(loop,snapshot.as_dict()) or {}).get('source_message_ref'),
                                 retained_text=retained_text, retained_presentation=retained_presentation,
                                 execution_texts=read.execution_texts,
                                 product_detail_paths=read.product_detail_paths, quantity_refs=read.quantity_refs)
    composed = service.publish(draft)
    retained = composed.as_dict()
    actual = _published_product_refs(retained) if require_product or retain_from is not None else {}
    quantities=_published_quantities(retained) if require_product or retain_from is not None else set()
    if require_product and not any(actual.values()) and not quantities:
        raise ContractError('publication_snapshot', '本轮没有独立有效产品可保留。')
    retained_ids = {part['part_id'] if part['kind'] == 'hypothesis' else 'retained:' + part['part_id']
                    for part in retained_text}
    if (retain_from is not None
            and not any(actual[k] & refs for k, refs in _published_product_refs(retain_from).items())
            and not quantities & _published_quantities(retain_from)
            and not any(row['part_id'] in retained_ids
                        for row in accepted_render_rows(retained, {'text','hypothesis'}, visible=True))):
        raise ContractError('publication_snapshot', '提交前原交付已失效，没有独立有效产品可保留。')
    loop._publication_service, loop._accepted_answer = service, retained
    return retained


def _published_product_refs(answer):
    from data_agent.agent.publication.renderer import rendered_product_refs

    return rendered_product_refs(answer)


def _published_quantities(answer):
    """Actual retained operands count as members, without selecting parents."""
    _render_spans = {}
    from .answer_references import quantity_members
    return {(row['claim_id'],row['kind'],encode(row['path']))
        for trace in accepted_render_rows(answer,{'text'},visible=True, spans=_render_spans)
        for row in quantity_members(trace.get('host_bindings',()))}


def _stopped_chart(loop, request_id, current, host, tool_name):
    """Actual state of a chart the user asked for when the turn stopped."""
    from data_agent.agent.request_context import chart_requirement_at_stop
    if chart_requirement_at_stop(loop, request_id) != 'required':
        return None
    chart_receipts = {row['id'] for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'create_chart'
                      and row.get('request_requirement_id') in current}
    verified_charts = {row['target'].get('receipt_id') for row in host['artifacts'] if row['type'] == 'chart'}
    stopped_chart = 'not_generated'
    for message in reversed(loop.messages):
        if message.get('role') != 'tool' or message.get('name') != 'create_chart':
            continue
        if receipt_id := message.get('tool_receipt_ref', {}).get('receipt_id'):
            if receipt_id in chart_receipts:
                stopped_chart = 'not_published' if receipt_id in verified_charts else 'unverified'
                break
        issue = message.get('tool_issue', {})
        if issue.get('request_id') == request_id and issue.get('phase') == 'execution':
            stopped_chart = 'unverified' if issue.get('recoverability') == 'stop' else 'failed'
            break
    if stopped_chart == 'not_generated' and tool_name == 'create_chart':
        stopped_chart = 'unverified'
    return stopped_chart


def _unreviewed_stop_products(loop, snapshot, request_id, receipts, selected):
    """Results that need no review: measurements and series the producer declared as its
    output, the row count of a filter's stored table, and a draft's explicit selection.

    Everything the host offers also contains diagnostics a producer returns beside
    its declared result; at a stop nobody has chosen among those, so they stay out.
    """
    from data_agent.agent.publication.deliveries import formal_product_owners, matches
    from .renderer import Renderer
    host = snapshot.as_dict()
    read = loop._publication_runtime
    claims = {claim['id']: claim for claim in host['claims']}
    rows = {row['id']: row for row in read.rows}
    owners = {}
    for req in host['requirements']:
        if req['withdrawn'] or req['source_turn'] != request_id:
            continue
        selected_claims = {ref for (kind, ref), ids in selected.items()
                           if kind == 'claim' and req['id'] in ids and ref in claims}
        selected_receipts = {basis['receipt_id'] for ref in selected_claims
                             for basis in claims[ref]['basis_refs']}
        for ref in dict.fromkeys([*req['claim_ids'], *req.get('display_product_refs', ()), *sorted(selected_claims)]):
            claim = claims.get(ref)
            if claim is None or claim['value'] is None:
                continue
            # An incomplete scope or a program output still needs the single
            # review of its method and disclosure. A stopped turn has neither.
            if claim['target'].get('completion_gap'):
                continue
            if ref not in selected_claims and ref not in req['claim_ids']:
                row = rows.get(ref)
                product_kind = claim['target'].get('business_product', {}).get('kind')
                if (row is None or row['kind'] not in {'measurement', 'series'}
                        or product_kind not in {None, 'measurement', 'series'}):
                    continue
                # An explicit selection already determines which view of
                # this same calculation answers the request.
                if selected_receipts.intersection(row['receipt_ids']):
                    continue
                # A producer can return incidental diagnostics beside the
                # actual declared result. Only exact matches qualify.
                declared = any(matches(delivery, row, receipt.get('input_data_identities', {}))
                               for rid in row['receipt_ids'] if (receipt := receipts.get(rid))
                               for delivery in receipt.get('execution_deliveries', ()))
                # The stored filter effect also attests its child's row
                # count. It does not attest any custom calculation on it.
                filtered_count = (claim['target'].get('tool') == 'transform_data'
                                  and claim['target'].get('parameters', {}).get('operation') == 'filter'
                                  and claim['basis_refs'][0]['result_path'] == ['rows'])
                if not declared and not filtered_count:
                    continue
            owners.setdefault(('claim', ref), []).append(req['id'])
    owners = formal_product_owners(read.admissions, retained=owners)
    for key, ids in list(owners.items()):
        claim = claims[key[1]]
        if key in selected:
            continue
        path = claim['basis_refs'][0]['result_path']
        if not (claim['target'].get('curve_point') or
                claim['target'].get('tool') == 'curve_fitting' and path == ['effective_n']):
            continue
        whole = [claims[ref] for (_, ref), parent_ids in owners.items()
                 if set(ids) <= set(parent_ids) and isinstance(claims[ref]['value'], list)]
        # The series already shows this receipt's fitted input count in its
        # method. The separate execution diagnostic repeats it.
        count_in_series = path == ['effective_n'] and any(
            table['target'].get('tool') == 'curve_fitting'
            and len(table['basis_refs']) == 1
            and table['basis_refs'][0] == {**claim['basis_refs'][0], 'result_path': ['points']}
            and table['target'].get('curve_observation', {}).get('effective_n') == claim['value']
            for table in whole)
        if count_in_series or Renderer._curve_cell_covered(claim, whole):
            del owners[key]
    return owners


def publish_stopped_turn(loop, code, *, tool_name=None):
    """Deliver what the stopped turn already holds: no model call, dispatch or recomputation."""
    if loop._interrupt_event.is_set():
        return None
    try:
        from data_agent.agent.request_context import current_request_root
        from data_agent.session.source_revocation import identity_revoked, revoked_versions

        reviewed = getattr(loop, '_accepted_answer', None)
        if reviewed and reviewed['turn_id'] != loop._publication_turn_id:
            reviewed = None
        if reviewed:
            saved = next((m['answer_ref'] for m in loop.messages
                          if m.get('answer_id') == reviewed['answer_id'] and m.get('answer_ref')), None)
            if saved is not None:
                answer = accepted_answers.read_answer(loop.session_id, saved)
                return accepted_answers.public_answer_access(answer)[0]
            # Open prose stays internal at a stop. A reviewed answer with no
            # accepted product and no reviewed named gap has nothing to
            # deliver; its unselected results are not promoted either.
            if not _reviewed_deliverables(reviewed):
                return None
        state = loop.context.analysis_state
        root = current_request_root(state, loop.messages)
        if root is None:
            return None
        request_id = root['source_message_ref']
        current = {row['id'] for row in state.answer_requirements
                   if row.get('source_message_ref') == request_id}
        revoked = revoked_versions(loop.session_id)
        receipts = {row['id']: row for row in state.tool_receipts
                    if row.get('request_requirement_id') in current
                    and not any(identity_revoked(identity, revoked)
                                for identity in row.get('data_identities', {}).values())}
        if not receipts and not reviewed:
            return None
        read = loop._publication_runtime
        loop._auto_save()
        if reviewed:
            # The reviewed composition keeps the scope it was reviewed on, minus
            # any receipt whose source was revoked since.
            receipts = {row['id']: row for row in state.tool_receipts}
            snapshot = _owned_snapshots.snapshot_for_turn(loop, previous_read=read,
                verify_read_sources=read.read_sources, issued_receipts={
                    rid for rid in read.receipt_digests if not any(
                        identity_revoked(identity, revoked)
                        for identity in receipts.get(rid, {}).get('data_identities', {}).values())})
            # The commit-time invalidation fence, minus the history revision this
            # stop's own internal record advances.
            changed = [key for key in ('session_id', 'turn_id', 'requirement_revision', 'confirmation_refs')
                       if reviewed['source_snapshot'][key] != snapshot.as_dict()[key]]
            if changed:
                raise ContractError('publication_stopped', '答复的原请求、确认或执行计划已变化：' + ', '.join(changed))
        else:
            snapshot = _owned_snapshots.snapshot_for_turn(loop, issued_receipts=receipts)
        issue = _stop_issue(loop, code, tool_name, snapshot.as_dict())
        if reviewed:
            # A chart the review showed that this snapshot no longer holds, for
            # example because its source was revoked since, is named by its product.
            issue['lost_charts'] = _lost_reviewed_charts(
                reviewed, reviewed['source_snapshot'], snapshot.as_dict(),
                accepted_answers.revoked_answer_products(reviewed, revoked)[1] if revoked else ())
            answer = _publish_fallback(loop, snapshot, issue, {'schema': SCHEMA, 'sections': []},
                                       retain_from=reviewed, retained_text_only=_stop_gap)
        else:
            owners = _unreviewed_stop_products(loop, snapshot, request_id, receipts,
                getattr(loop, '_inflight_product_owners', None) or {})
            if not owners or loop._interrupt_event.is_set():
                return None
            document = {'schema': SCHEMA, 'sections': [
                {'requirement_ids': ids, 'parts': [{'kind': kind, 'ref': ref}]}
                for (kind, ref), ids in owners.items()]}
            prepared = PreparedDraft(encode(document), snapshot.digest, snapshot=snapshot,
                                     product_admissions=loop._publication_runtime.admissions, product_owners=owners)
            answer = _publish_fallback(loop, snapshot, issue, document, prepared=prepared, require_product=True)
        # The public stop cause is saved with the answer: live UI and a cold read show the same text.
        failure = commit(loop, {'role': 'assistant', 'content': answer['body']}, answer['body'],
                         stop={'code': code, 'tool_name': tool_name})
        if failure is None:
            return loop._accepted_answer['body']
        raise ContractError('publication_stopped', failure)
    except ContractError as exc:
        raise ContractError('publication_stopped', f'{code}/{exc.code}：{exc}') from exc


def retain_verified_results(loop, reason, *, frame=None):
    """Close with verified local products after a failed controlled action."""
    try:
        if frame is not None:
            frame.validate(loop)
            pinned = strict_loads(frame.products_json)
            pinned_receipts = _owned_facts._snapshot_receipt_ids({
                'claims': pinned['claim'].values(), 'artifacts': pinned['artifact'].values(),
                'effects': pinned['effect'].values()})
        read = getattr(loop, '_publication_runtime', None)
        history = None
        if frame is not None and read is not None and read.history.sha256 == frame.history_digest:
            loop._auto_save()
            history = load_canonical_history(loop.session_id)
        # An unchanged canonical journal can retain the issued product owners.
        # Tool errors or an authorization transition use the new request facts.
        snapshot = (_owned_snapshots.recheck_publication(loop, read, history) if history is not None
                    and history.sha256 == read.history.sha256 else None)
        if snapshot is None:
            snapshot = _owned_snapshots.snapshot_for_turn(loop, previous_read=read,
                issued_receipts=pinned_receipts if frame is not None else None)
        if frame is not None:
            for kind, key in [('claim', 'claims'), ('artifact', 'artifacts'), ('effect', 'effects')]:
                if any(pinned.get(kind, {}).get(row['id']) != row for row in snapshot.as_dict().get(key, [])):
                    return None
        if not any(r.get('effect_ids') or r.get('product_effect_ids')
                   or frame is not None and r.get('claim_ids')
                   for r in snapshot.as_dict()['requirements']
                   if not r['withdrawn']):
            return None
        issue = {'code': 'tool_contract_changed', 'reason': reason}
        retained = _publish_fallback(loop, snapshot, issue, {'schema': SCHEMA, 'sections': []},
                                     require_product=frame is not None)
        message = {'role': 'assistant', 'content': retained['body']}
        if commit(loop, message, retained['body']) is not None:
            return None
        return loop._accepted_answer['body']
    except (ValueError, OSError, TypeError, KeyError):
        return None


def _commit(loop,assistant_msg,final_text, *, stop=None):
    from data_agent.session.history import commit_accepted_answer
    answer=getattr(loop,"_accepted_answer",None)
    if not answer or answer["body"]!=final_text:
        return "终局没有同一接受答案身份，未发布。"
    service = loop._publication_service
    candidate = answer
    original_message = deepcopy(assistant_msg)
    try:
        snapshot = service.snapshot
        host = snapshot.as_dict()
        previous=[m for m in loop.messages if m.get("answer_id")==answer["answer_id"]]
        if previous:
            if len(previous)!=1 or accepted_answers.read_answer(loop.session_id,previous[0]["answer_ref"])["body"]!=final_text:
                raise ContractError("answer_replay", "答案重复提交身份冲突。")
            return None
        current=load_canonical_history(loop.session_id)
        read = loop._publication_runtime
        if read.snapshot.digest != snapshot.digest:
            raise ContractError('publication_snapshot', '终局没有同一原发布快照。')
        if read.history.sha256 != current.sha256 or current.revision != host['history_revision']:
            raise ContractError("publication_revision","终局生成后规范历史或需求已变化。")
        _owned_snapshots._verify_publication_state(loop, host, read)
        _owned_snapshots._verify_publication_origins(loop, host, read.messages, read.read_sources)
        try:
            _owned_snapshots._verify_publication_products(loop, host, read)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            invalid_artifacts = exc.invalid if isinstance(exc, _owned_snapshots._PublicationArtifactsChanged) else {}
            if invalid_artifacts:
                try:
                    accepted_answers._archive_candidate(loop, snapshot, encode(answer),
                        [dict(reason, artifact_id=ref) for ref, reason in invalid_artifacts.items()],
                        diagnostic={'stage': 'commit'})
                except (ValueError, OSError, KeyError, TypeError):
                    pass
            fresh = _owned_snapshots.snapshot_for_turn(loop, previous_read=read,
                verify_read_sources=read.read_sources, issued_receipts=read.receipt_digests,
                excluded_artifacts=set(invalid_artifacts))
            narrowed = loop._publication_runtime
            host = fresh.as_dict()
            _owned_snapshots._verify_publication_state(loop, host, narrowed)
            _owned_snapshots._verify_publication_origins(loop, host, narrowed.messages, narrowed.read_sources)
            # Recheck the narrowed composition before replacing the candidate;
            # failure leaves the original service and pending answer in place.
            _owned_snapshots._verify_publication_products(loop, host, narrowed)
            answer = _retain_unchanged_deliveries(loop, snapshot, fresh, answer,
                retained_text_only=_stop_gap if stop else None, stop=stop)
            assistant_msg['content'] = answer['body']
        if host["mode"]=="consultation" and not host["uses_result_context"]:
            assistant_msg["context_kind"]="knowledge"
        metadata = loop._build_session_meta()
        attempt = getattr(loop, '_web_publication_attempt', None)
        commit_options = {'interrupt_event': loop._interrupt_event}
        if attempt:
            from datetime import datetime, timezone
            stopped = {}
            if stop:
                from data_agent.session.public_messages import stopped_delivery_notice
                stopped = {'execution_stopped': True,
                           'notice': stopped_delivery_notice(stop['code'], tool_name=stop.get('tool_name'))}
            commit_options['completed_run'] = {
                'session_id': loop.session_id, 'turn_id': attempt,
                'answer_id': answer['answer_id'], 'status': 'completed',
                'updated_at': datetime.now(timezone.utc).isoformat(), **stopped,
            }
        committed=commit_accepted_answer(loop.session_id,loop.messages,assistant_msg,loop.context.analysis_state,answer,current,metadata,
            **commit_options)
        loop.messages[:]=committed
        return None
    except Exception as exc:
        if 'read' in locals():
            loop._publication_runtime = read
        loop._publication_service, loop._accepted_answer = service, candidate
        assistant_msg.clear()
        assistant_msg.update(original_message)
        if getattr(exc, 'code', None) == 'cancelled':
            return '本轮已停止。'
        # Preserve the first real fence failure, without embedding a traceback
        # into public prose or replacing it with the generic exception class.
        code = getattr(exc, 'code', type(exc).__name__)
        try:
            accepted_answers._archive_candidate(loop, locals().get('snapshot'), encode(answer),
                [{'code': code, 'reason': str(exc)}], diagnostic={'stage': 'commit'})
        except (ValueError, OSError, TypeError, KeyError):
            pass
        return "最终回答未能可靠保存，未发布成功结果："+code+"。"




class ReadOnlySessionError(ValueError):
    """Stored sessions from a different runtime protocol remain read only."""


def is_read_only_session(stored):
    """Explicit incompatible protocols stay read only even without messages."""
    return bool(stored and stored.get("publication_schema") != SCHEMA
                and (stored.get("messages") or stored.get("publication_schema") not in (None, "")))


def require_writable(session_id):
    from data_agent.session.history import load_session, session_is_deleted
    if session_is_deleted(session_id):
        raise ReadOnlySessionError("会话已删除，请新建会话开始分析。")
    stored=load_session(session_id)
    if is_read_only_session(stored):
        raise ReadOnlySessionError("旧会话仅供查阅，请新建会话开始分析。")
    # The same writable-session owner checks an existing state before either
    # a cold creation or a hot mutation can overwrite an unreadable original.
    from data_agent.agent.analysis_state import load_analysis_state
    load_analysis_state(session_id)


def resumed_answer(loop,confirmation_id):
    """Resolved replay cannot execute another continuation or reinterpret a choice."""
    from data_agent.agent.confirmation.models import confirmation_reference

    records = _owned_snapshots._read_confirmation_records(loop)
    record = records.records.get(confirmation_id)
    if record is None:
        return None
    current = confirmation_reference(record) if records.integrity_status == 'ok' else None
    messages = _expanded_public_history(load_canonical_history(loop.session_id).messages, loop.session_id)
    query = _owned_answer_source._answer_origins(loop, confirmations=records)
    turn_id = record.continuation_context.get('turn_id')
    request_id = (record.continuation_context.get('request_id')
        or record.resolution_params.get('measurement_mapping', {}).get('source_message_ref'))
    headers = list(query.headers(messages, request_sources={request_id} if request_id else None))
    for header in reversed(headers):
        origin = query.open(header, strict=True)
        answer, owner = origin.answer, origin.message
        if turn_id and answer['turn_id'] != turn_id:
            continue
        saved = [r for r in answer['source_snapshot'].get('confirmation_refs', ()) if r['confirmation_id'] == confirmation_id]
        if not saved:
            continue
        if saved != [current]:
            raise ContractError('confirmation_replay', '恢复确认或原接受答案的回复身份不可唯一核定。')
        try:
            accepted_answers._verify_answer_sources(loop, answer['source_snapshot'], filter_diagnostics=True)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            raise ContractError('confirmation_replay', '恢复后原答案的实际来源证明无法重新核定。') from exc
        return {'body': answer['body'], 'reply_id': owner['reply_id']}
    return None

# The post-commit effect uses the original captured permission owner.
