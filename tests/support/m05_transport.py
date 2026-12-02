"""Fixed external M05 decisions for deterministic wiring, not semantic acceptance.

The replay reads only the actual public Provider request to resolve opaque IDs.
Business goals/specs below are fixed independently of runtime state/products.
"""
from tests.support.component_drafts import model_product_slots
from data_agent.agent.publication.renderer import expand_presentation_slots
import json
from pathlib import Path
from types import SimpleNamespace as NS


def _original_prompts():
    return json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))['scenario_inputs']['M05']['prompts']


FIRST_CONTENT = [
    {'purpose':'interpretation','text':'事实解读：记录数与金额求和描述当前已提供快照，可用于核对本批记录，不据此判断增长、收益或原因。'},
    {'purpose':'limitation','text':'证据限制：amount单位未知；结论仅覆盖当前快照，不授予因果、统计推断或总体外推。'},
    {'purpose':'conditional_action','text':'建议先向数据提供方核实金额单位及退款、取消口径；如需据此决策，再补充相应数据，当前没有完成这些核验。'},
]
BUSINESS_CONTENT = [
    {'purpose':'interpretation','text':'业务判断：当前结果可用于核对本批记录，尚不足以判断变化原因或推广到其他订单。'},
    {'purpose':'limitation','text':'决策边界：amount单位仍未知，范围保持当前快照，证据保持描述性，不能作为增长或因果验证。'},
    {'purpose':'conditional_action','text':'建议先确认金额单位和退款、取消口径，再决定是否补充数据复核；建议尚未执行，也不代表相关缺口已经补齐。'},
]
REWRITE_CONTENT = {
    'business': BUSINESS_CONTENT,
    'analyst': [
        {'purpose':'interpretation','text':'分析口径：对当前来源做记录计数和 amount 原列求和，统计粒度为输入记录，未验证订单唯一性。'},
        {'purpose':'limitation','text':'保留附件原版本与日期窗口；单位未声明，只有样本内描述证据。'},
        {'purpose':'conditional_action','text':'复核时使用同一版本、字段与窗口，先核实币种及退款、取消列的业务含义。'},
    ],
    'manager': [
        {'purpose':'interpretation','text':'决策条件：当前快照只能核对业务规模，缺少成本、对照组和单位时，应暂缓据此调整投入。'},
        {'purpose':'limitation','text':'结论仅覆盖当前窗口，当前数据未验证增长、收益或因果关系。'},
        {'purpose':'conditional_action','text':'待金额单位和退款、取消口径核实，并补齐成本和对照后，再评估是否调整投入。'},
    ],
    'plain': [
        {'purpose':'interpretation','text':'大白话：就是数一数这份文件有多少条，再把金额这一列加起来。'},
        {'purpose':'limitation','text':'只说这批记录。金额是什么单位还不知道，也看不出为什么会这样。'},
        {'purpose':'conditional_action','text':'先问清楚金额单位、退款和取消怎样算，再用这份结果做判断。'},
    ],
    'technical': [
        {'purpose':'interpretation','text':'计算方法：记录数取原表行数，amount 按原列求和并跳过缺失值，未按订单标识去重。'},
        {'purpose':'limitation','text':'证据边界：数据版本和有效窗口沿原回执，度量单位未声明；未执行推断、预测验证或因果识别。'},
        {'purpose':'conditional_action','text':'复算须固定相同输入版本与聚合参数，并独立验证单位、退款及取消的处理规则。'},
    ],
}

OVERSTATED_REWRITE = '业务判断：当前结果已经验证增长并足以推广到其他订单。'

OPTIONAL_REJECTED_TEXT = (
    '建议的下一步（均为建议，尚未执行）：\n'
    '- 对外或跨部门引用前：先补充两项口径——退款/取消是否应剔除、amount 的单位；并确认 order_id 的业务唯一性，之后才能把「12 条 / 120」升级为业务订单口径的数字。\n'
    '- 需要渠道或趋势分析时：当前文件不支持（channel 单一取值、每行金额相同），应提供含渠道区分与金额差异的数据。\n'
    '- 后续做期间对比：可沿用 12 条 / 120 作为账面基线，但对比期须用同一口径计算，并在结果中同时保留两期范围。'
)


class M05Transport:
    def __init__(self, before_final=None, fault=None, trace=None, *, original_calculation):
        if type(original_calculation) is not str or not original_calculation.strip():
            raise ValueError('M05 author requires its exact nonempty original calculation')
        self.calls = []
        self.before_final = before_final
        self.fault = fault
        self.trace = trace
        self.audit_requests = []
        self.main_views = []
        self.main_messages = []
        self.rewrite_arguments = []
        self.terminal_arguments = []
        self.rewrite_replacement = None
        self.rewrite_repairs = 0
        self._proposal_faulted = False
        self.displayed_values = set()
        self.original_answer_id = None
        self.original_calculation = original_calculation
        self.loaded_uploads = set()

    def _read_original(self, context, messages):
        from tests.support.rewrite_author import read_first
        slot = next((slot for slot, aid in context['answer_slots'].items()
                     if aid == self.original_answer_id), None)
        return read_first(context, messages, source_answer=slot)

    def __call__(self, **kwargs):
        messages = kwargs["messages"]
        system = messages[0]["content"]
        text, calls = "", []
        product_contracts = []
        from tests.support.publication_runtime import is_publication_review
        from tests.support.fixed_compaction import fixed_compaction_response
        summary=fixed_compaction_response(self,messages[1:],system=system,tools=kwargs.get('tools'))
        if summary is not None:
            text=summary.text
            role='compaction'
        elif is_publication_review(system):
            assert kwargs.get('response_format')=={'type':'json_object'} and not kwargs.get('tools')
            request = json.loads(messages[-1]["content"])
            self.audit_requests.append(request)
            # This is a bounded review replay with independent 12/120 inputs,
            # never a semantic judge or an unconditional all-accept fixture.
            parts = request['parts']
            original = next((p['text'].partition('\n分析文件: ')[0] for p in reversed(parts.values()) if p['kind'] == 'request'), '')
            styles = dict(zip(_original_prompts()[1:], REWRITE_CONTENT))
            audience = styles.get(original, 'business')
            expected = REWRITE_CONTENT[audience] if original in styles or any(p['kind'] == 'style' for p in parts.values()) else FIRST_CONTENT
            known = {p['text'] for p in expected}
            from data_agent.agent.publication.review_contract import PROTOCOL
            assert request['protocol'] == PROTOCOL
            # Products are observed in the actual public main view. The live
            # reviewer receives only segment-scoped evidence and never grants
            # whole-request completion or chooses evidence for the host.
            supported = self.displayed_values == {12, 120}
            corrected = self.fault == 'rewrite_repair' and original == _original_prompts()[1]
            decisions = {}
            for slot, part in parts.items():
                keep = supported and part.get('text') in known
                if self.fault in {'presentation_header','presentation_body','presentation_move'}:
                    keep = supported and part.get('text') in known | {'Verified metric','Verified method','Verified limitation'}
                if part['kind'] == 'style':
                    keep = (supported and styles.get(part['text']) == audience
                        and part['style'].get('style', audience) == audience
                        and bool(part['style']['source_requirement_ids'])
                        and all(parts[ref].get('text') in known or corrected and parts[ref].get('text') == OVERSTATED_REWRITE or
                            self.fault == 'retained_optional' and parts[ref].get('text') == OPTIONAL_REJECTED_TEXT
                            for ref in part['segments']))
                if part['kind'] == 'request':
                    kept_text = {item.get('text') for item in parts.values() if item['kind'] == 'text'}
                    if corrected and OVERSTATED_REWRITE in kept_text:
                        kept_text.add(BUSINESS_CONTENT[0]['text'])
                    keep = supported and kept_text >= known
                decisions[slot] = {'disposition': 'accept' if keep else 'gap',
                    'reason': '固定支持范围回放，仅验证原一次审核的接受与拒绝接线'}
                if corrected and supported and part['kind'] == 'text' and part['text'] == OVERSTATED_REWRITE:
                    decisions[slot] = {'disposition': 'fix', 'fixed_text': BUSINESS_CONTENT[0]['text'],
                                       'reason': '本批输入只能支持描述性核对，不能验证增长或外推。'}
            wire = {'command': 'submit_review', 'decisions': decisions}
            text=json.dumps(wire,ensure_ascii=False)
            role = "audit"
        else:
            context = json.loads(system.split("</accepted_answer_contract>\n", 1)[1])
            from copy import deepcopy
            self.main_views.append(deepcopy(context))
            self.main_messages.append(deepcopy(messages))
            repair = next((tool['function']['parameters']['properties']['repair_of']['const']
                           for tool in kwargs.get('tools') or []
                           if 'repair_of' in tool['function']['parameters'].get('properties', {})), None)
            product_contracts = context.get("method_product_contracts", [])
            if context.get("claims") and isinstance(context["claims"][0], list):
                decoded = []
                for row in context["claims"]:
                    claim = dict(zip(context["claim_fields"], row))
                    claim["target"] = context["catalog_context"]["targets"][claim["target_ref"]] if claim["target_ref"] is not None else {}
                    decoded.append(claim)
                context["claims"] = decoded
            original = next(m['content'] for m in reversed(messages) if m['role'] == 'user' and not m.get('execution_internal'))
            role = 'main'
            displayed = {p['ref'] for p in model_product_slots(context).values()
                if p.get('target', {}).get('statistic') in {'rows', 'sum'}}
            if not context.get('reusable_answers'):
                self.displayed_values = {c['value'] for c in context.get('claims', [])
                    if c['id'] in displayed and type(c['value']) in (int, float)}
            if repair is not None and self.fault in {'presentation_header','presentation_body','presentation_move'}:
                if callback:=getattr(self,'before_repair',None):callback()
                body=self.fault=='presentation_body'
                replacement=deepcopy(FIRST_CONTENT[0]) if body else dict(self.original_presentation[0],text='Verified metric')
                if self.fault=='presentation_move':replacement['slot']=self.original_presentation[1]['slot']
                calls=[('presentation_repair','submit_answer',{'repair_of':repair,'replacements':[{
                    'part_id':'content:0' if body else 'presentation:0','content':replacement}]})]
            elif repair is not None and self.fault in {'retained_optional','unsupported_open'}:
                self.rewrite_repairs += 1
                if self.fault=='unsupported_open':
                    replacement={'purpose':'interpretation','text':'开放结论仍未核实，当前只保留可核事实。'}
                    part='content:0'
                else:
                    import re
                    from tests.support.publication_runtime import expand_answer_references
                    refs=expand_answer_references(context)
                    chosen={}
                    for statistic,value in [('rows',12),('sum',120)]:
                        claim=next(c['id'] for c in context['claims']
                                   if c.get('target',{}).get('statistic')==statistic and c['value']==value)
                        chosen[value]=next(slot for slot,row in refs.items()
                                           if row.get('claim_id')==claim and row.get('value')==value and row.get('kind')=='quantity')
                    replacement={'purpose':'conditional_action','text':OPTIONAL_REJECTED_TEXT,
                        'literal_references':[{'start':m.start(),'end':m.end(),'value':{'ref':chosen[int(m[0])]}}
                            for m in re.finditer(r'(?<!\d)(?:120|12)(?!\d)',OPTIONAL_REJECTED_TEXT)]}
                    part='content:3'
                calls=[('m05_repair','submit_answer',{'repair_of':repair,'replacements':[{'part_id':part,'content':replacement}]})]
            elif repair is not None and self.rewrite_replacement is not None:
                # A local repair still consumes the same accurate source from
                # this actual SDK request; keep observing it on this branch.
                prior = self.rewrite_materials[-1]
                material = context.get('rewrite_material') or next(row
                    for row in context.get('answer_materials', {}).values()
                    if row['answer_id'] == prior['answer_id'])
                body = material.get('body')
                if body is None:
                    from data_agent.agent.publication.contracts import digest
                    body = messages[material['body_in_history'] + 1]['content']
                    assert digest(body) == material['body_sha256']
                assert body == prior['body']
                self.rewrite_materials.append(dict(material,body=body))
                self.rewrite_repairs += 1
                calls = [('m05_repair', 'submit_answer', {'repair_of': repair, 'replacements': [
                    {'part_id': 'content:0', 'content': self.rewrite_replacement},
                ]})]
            elif context.get('answer_slots') and (read := self._read_original(context, messages)):
                calls = [(call.id, call.name, call.arguments) for call in read.tool_calls]
            elif context.get('reusable_answers'):
                prompts = _original_prompts()
                if original in prompts[1:]:
                    if self.original_answer_id is None:
                        first, = [row for row in context['reusable_answers'] if row['original_requests'] == prompts[:1]]
                        self.original_answer_id = first['answer_id']
                    baseline, = [row for row in context['reusable_answers'] if row['answer_id'] == self.original_answer_id]
                    audience = dict(zip(prompts[1:], REWRITE_CONTENT))[original]
                else:  # Older focused tests use a single fixed source and the business style.
                    baseline, = context['reusable_answers']
                    audience = 'business'
                content = deepcopy(REWRITE_CONTENT[audience])
                if self.fault == 'retained_optional':
                    content.append({'purpose':'conditional_action','text':OPTIONAL_REJECTED_TEXT})
                if self.fault == 'diag12_upgrade':
                    from pathlib import Path
                    old = json.loads(Path('tests/fixtures/s5-refactor-diag12/answer-2.json').read_text('utf-8'))
                    content[0]['text'] = next(n['text'] for n in json.loads(old['submission_trace']['raw_arguments'])['content'] if '可直接作为对账与汇报口径' in n['text'])
                    self.rewrite_replacement = {'purpose': 'interpretation', 'text': '当前数据可直接作为对账与汇报口径。'}
                slot = next(slot for slot, aid in context['answer_slots'].items() if aid == baseline['answer_id'])
                from tests.support.rewrite_author import rewrite_response, supplied_material
                material = supplied_material(context, messages, slot)
                self.rewrite_materials = getattr(self, 'rewrite_materials', []) + [material]
                assert '12' in material['body'] and '120' in material['body']
                if self.fault == 'rewrite_repair' and original == prompts[1]:
                    content[0]['text'] = OVERSTATED_REWRITE
                if self.fault == 'unknown_rewrite_value' and original == prompts[1]:
                    content[0]['text'] += ' [[value:outside_current_slots]]'
                text = rewrite_response(context, source_answer=slot, audience=audience, scope='turn',
                                        content=content, call_id='rewrite').text
            elif not context['claims']:
                uploads = context['current_uploads'].get('uploads',[])
                dataset = uploads[0]['dataset'] if uploads else 'orders'
                columns = ['missing'] if self.fault == 'producer_scope_once' and not self._proposal_faulted else ['amount']
                self._proposal_faulted = True
                calls = [('describe','describe_dataset',{'name':dataset,'record_count':True,'sum_columns':columns})]
                if self.fault == 'split_calls':
                    calls = [('rows','describe_dataset',{'name':dataset,'record_count':True,'sum_columns':[]}),
                             ('amount','describe_dataset',{'name':dataset,'record_count':False,'sum_columns':['amount']})]
                if self.fault == 'omit_amount':
                    calls = [('rows','describe_dataset',{'name':dataset,'record_count':True,'sum_columns':[]})]
                if not context.get('business_binding'):
                    calls.insert(0,('business','start_analysis',{'datasets':[dataset]}))
                pending = [row for row in uploads if row['upload_id'] not in self.loaded_uploads]
                if pending:
                    row = pending[0]
                    self.loaded_uploads.add(row['upload_id'])
                    calls = [('load', 'load_data', {'source':'upload:'+row['upload_id'], 'name':dataset})]
            else:
                if self.before_final: self.before_final()
                content = FIRST_CONTENT
                if self.fault == 'unsupported_open':
                    content = [{'purpose':'interpretation','text':'amount总额为1200，建议立即上线。'}]
                from tests.support.markdown_emitter import markdown_from_typed
                selected = [slot for slot, product in model_product_slots(context).items()
                            if product.get('target', {}).get('statistic') in {'rows', 'sum'}]
                text = markdown_from_typed({'content': content, 'products': selected})
                if self.fault in {'presentation_header','presentation_body','presentation_move'}:
                    from copy import deepcopy
                    row_ref=next(row['ref'] for row in model_product_slots(context).values()
                        if row.get('target',{}).get('statistic')=='rows')
                    self.original_presentation=[]
                    for role,label in [('column_label','Verified metric'),('caption','Verified method'),('limitation','Verified limitation')]:
                        candidates=[row for row in expand_presentation_slots(context) if row['owner'].get('ref') in displayed
                            and row['role']==role and (role!='column_label' or row['owner']['ref']==row_ref)]
                        assert candidates, {'missing_role':role,'selected':sorted(displayed),
                            'offered':[(row['owner'],row['role'],row['path']) for row in expand_presentation_slots(context)]}
                        self.original_presentation.append({'slot':candidates[0]['slot'],'text':label})
                    presentation = deepcopy(self.original_presentation)
                    blocks = deepcopy(content)
                    if self.fault == 'presentation_body':
                        blocks[0]['text'] = 'Unbound 999999'
                    else:
                        presentation[0]['text'] = 'Metric 999999'
                    text = ('```presentation\n' + json.dumps(presentation, ensure_ascii=False) + '\n```\n\n'
                            + markdown_from_typed({'content': blocks, 'products': selected}))
        # A wiring replay must obey the actual SDK request, including its schema.
        # It cannot grant tools that were merely named in a product catalogue.
        from jsonschema import Draft7Validator
        offered = {t["function"]["name"]: t["function"] for t in kwargs.get("tools") or []}
        for _, name, args in calls:
            assert name in offered, f"Replay requested unoffered tool: {name}"
            Draft7Validator.check_schema(offered[name]["parameters"])
            Draft7Validator(offered[name]["parameters"]).validate(args)
        self.calls.append({"role": role, "stream": bool(kwargs.get("stream")),
            "offered_tools": list(offered),
            "tools": [c[1] for c in calls], "num_retries": kwargs["num_retries"], "product_contracts": product_contracts})
        if self.trace:
            self.trace.append('m05_actual_sdk', purpose=role,
                request={key: value for key, value in kwargs.items() if key not in {'api_key', 'api_base'}},
                proposed=[{'id': cid, 'name': name, 'arguments': args} for cid, name, args in calls],
                response_text=text, provider_calls=0)
        raw_calls = [NS(id=cid, function=NS(name=name, arguments=json.dumps(args, ensure_ascii=False))) for cid, name, args in calls]
        self.rewrite_arguments.extend(call.function.arguments for call in raw_calls
                                      if call.function.name == 'submit_answer' and 'source_answer' in json.loads(call.function.arguments))
        self.terminal_arguments.extend(call.function.arguments for call in raw_calls
                                       if call.function.name == 'submit_answer')
        if not kwargs.get("stream"):
            return NS(choices=[NS(message=NS(content=text, tool_calls=raw_calls), finish_reason="tool_calls" if calls else "stop")])
        def stream():
            for index, call in enumerate(raw_calls):
                value = call.function.arguments
                for offset in range(0, len(value), 19):
                    yield NS(choices=[NS(delta=NS(content=None, tool_calls=[NS(index=index, id=call.id if offset == 0 else None,
                        function=NS(name=call.function.name if offset == 0 else None, arguments=value[offset:offset+19]))]), finish_reason=None)])
            for offset in range(0, len(text), 17):
                yield NS(choices=[NS(delta=NS(content=text[offset:offset+17], tool_calls=None), finish_reason=None)])
            yield NS(choices=[NS(delta=NS(content=None, tool_calls=None), finish_reason="tool_calls" if calls else "stop")])
        return stream()
