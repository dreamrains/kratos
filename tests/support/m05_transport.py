"""Fixed external M05 decisions for deterministic wiring, not semantic acceptance.

The replay reads only the actual public Provider request to resolve opaque IDs.
Business goals/specs below are fixed independently of runtime state/products.
"""
import json
from types import SimpleNamespace as NS


class ExplicitAuthorizationTransport:
    """Separate typed front SDK response; never consumes the main replay.

    The test author must supply its independent permission oracle. This is an
    offline transport adapter, not a local grant or a production default.
    """
    def __init__(self, main_transport, *, permitted):
        self.main_transport=main_transport
        self.permitted=permitted
        self.physical_calls=[]
        self.authorization_requests=[]

    def __call__(self, **kwargs):
        from copy import deepcopy
        from tests.support.execution_authorization import is_authorization_request,authorization_response
        tools=kwargs.get('tools')
        front=is_authorization_request(tools)
        from data_agent.agent.publication.historical_audit import AUDIT_INSTRUCTIONS
        system=kwargs['messages'][0]['content']
        role='authorization' if front else 'audit' if system==AUDIT_INSTRUCTIONS else 'main'
        self.physical_calls.append({'role':role,'stream':bool(kwargs.get('stream')),
                                    'num_retries':kwargs['num_retries']})
        if not front:
            return self.main_transport(**kwargs)
        assert not kwargs.get('stream'),'The independent front uses the original one-shot sync owner.'
        request=json.loads(kwargs['messages'][-1]['content'])
        self.authorization_requests.append(deepcopy(request))
        permitted=self.permitted(request) if callable(self.permitted) else self.permitted
        response=authorization_response(request,permitted=permitted)
        calls=[NS(id=c.id,function=NS(name=c.name,arguments=c.raw_arguments)) for c in response.tool_calls]
        return NS(choices=[NS(message=NS(content=response.text,tool_calls=calls),finish_reason='tool_calls')])


def _m05_permission_oracle(request):
    """Exact frozen inputs only; no keywords, product-derived or unknown allow."""
    from pathlib import Path
    prompts=json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))['scenario_inputs']['M05']['prompts']
    calculate={prompts[0],
        '计算记录数与amount总额，解释限制并给建议。',
        '请计算记录数与amount总额，并给出证据限制。',
        '计算当前记录数与amount总额并说明限制。',
        '请计算记录数与amount总额并解释证据限制。',
        '计算当前记录数与amount总额',
        '计算当前记录数和amount总额',
        '请先计算当前记录数和amount总额，说明证据限制。',
        '明确计算订单记录数与amount总额'}
    rewrite=set(prompts[1:])|{
        '面向业务负责人表达，保持数字、范围与重要限制。',
        '请改成业务负责人表达，强调可行动含义，保持数字、范围和证据等级。',
        '请面向业务负责人改写，保留数字和限制。',
        '给业务负责人改写，保留数字与限制',
        '按原答案给业务负责人改写',
        '按业务负责人改写，但保持数字和限制。'}
    original=request['current_request']['text']
    if original in calculate:return ('start_analysis','describe_dataset')
    if original in rewrite:return ()
    raise AssertionError('M05 author needs an explicit original-input permission oracle: '+repr(original))

FIRST_CONTENT = [
    {'purpose':'interpretation','text':'事实解读：记录数与金额求和描述当前已提供快照，可用于核对本批记录，不据此判断增长、收益或原因。'},
    {'purpose':'limitation','text':'证据限制：amount单位未知；结论仅覆盖当前快照，不授予因果、统计推断或总体外推。'},
    {'purpose':'conditional_action','text':'建议先向数据提供方核实金额单位及退款、取消口径；如需据此决策，再补充相应数据，当前没有完成这些核验。'},
]
BUSINESS_CONTENT = [
    {'purpose':'interpretation','text':'业务判断：当前结果可供负责人核对本批记录，尚不足以判断变化原因或推广到其他订单。'},
    {'purpose':'limitation','text':'决策边界：amount单位仍未知，范围保持当前快照，证据保持描述性，不能作为增长或因果验证。'},
    {'purpose':'conditional_action','text':'建议负责人先确认金额单位和退款、取消口径，再决定是否补充数据复核；建议尚未执行，也不代表相关缺口已经补齐。'},
]
OPTIONAL_REJECTED_TEXT = (
    '建议的下一步（均为建议，尚未执行）：\n'
    '- 对外或跨部门引用前：先补充两项口径——退款/取消是否应剔除、amount 的单位；并确认 order_id 的业务唯一性，之后才能把「12 条 / 120」升级为业务订单口径的数字。\n'
    '- 需要渠道或趋势分析时：当前文件不支持（channel 单一取值、每行金额相同），应提供含渠道区分与金额差异的数据。\n'
    '- 后续做期间对比：可沿用 12 条 / 120 作为账面基线，但对比期须用同一口径计算，并在结果中同时保留两期范围。'
)


class M05Transport:
    def __init__(self, before_final=None, fault=None):
        self.calls = []
        self.before_final = before_final
        self.fault = fault
        self.audit_requests = []
        self.main_views = []
        self.authorization_requests = []
        self.rewrite_arguments = []
        self._proposal_faulted = False

    def __call__(self, **kwargs):
        messages = kwargs["messages"]
        system = messages[0]["content"]
        text, calls = "", []
        product_contracts = []
        from tests.support.execution_authorization import is_authorization_request,authorization_response
        from data_agent.agent.publication.historical_audit import AUDIT_INSTRUCTIONS
        if is_authorization_request(kwargs.get('tools')):
            request=json.loads(messages[-1]['content'])
            from copy import deepcopy
            self.authorization_requests.append(deepcopy(request))
            response=authorization_response(request,permitted=_m05_permission_oracle(request))
            calls=[(c.id,c.name,c.arguments) for c in response.tool_calls]
            role='authorization'
        elif system == AUDIT_INSTRUCTIONS:
            assert kwargs.get('response_format')=={'type':'json_object'} and not kwargs.get('tools')
            from data_agent.agent.publication.review_wire import expand_review_view
            request = expand_review_view(json.loads(messages[-1]["content"]))
            self.audit_requests.append(request)
            # This is a bounded review replay with independent 12/120 inputs,
            # never a semantic judge or an unconditional all-accept fixture.
            known = {p['text'] for p in FIRST_CONTENT + BUSINESS_CONTENT}
            values = [c['value'] for c in request['claims']]
            emitted = {n['ref'] for n in request['answer_context']['nodes'] if n.get('kind') == 'claim'}
            delivered = [c['value'] for c in request['claims'] if c['id'] in emitted]
            supported = 12 in delivered and 120 in delivered and any(
                p['kind']=='text' and p['text'] in known for p in request['parts'])
            decisions = [
                    {"part_id": p["part_id"], "disposition": "accept" if supported and (p['text'] in known or
                        (p['kind']=='request' or p['kind']=='style' and p['style']['style']=='business' and p['style']['source_requirement_ids'])
                        and all(n.get('kind')!='text' or n['text'] in known or
                            self.fault=='retained_optional' and n['text']==OPTIONAL_REJECTED_TEXT
                            for n in request['answer_context']['nodes'])) else "reject",
                     "reason": "固定支持范围回放，仅验证原一次审核的接受与拒绝接线",
                     "evidence_refs": list(dict.fromkeys(p["requirement_ids"] + p.get("claim_refs", [])))}
                    for p in request["parts"]]
            kept = {d['part_id'] for d in decisions if d['disposition']=='accept'}
            content_ids = {p['part_id'] for p in request['parts'] if p['kind']=='text'}
            for part, decision in zip(request['parts'], decisions):
                if part['kind'] in {'request','style','constraint'} and decision['disposition']=='accept':
                    decision['evidence_refs'] = [ref for ref in part['support_refs']
                        if ref not in content_ids or ref in kept]
            for part, decision in zip(request['parts'], decisions):
                if part.get('request_root'):
                    decision['obligation_checks'] = [{'source': {'start': 0, 'end': len(part['text'])},
                        'kind': 'result', 'outcome': 'satisfied' if decision['disposition'] == 'accept' else 'missing',
                        'support_refs': [ref for ref in decision['evidence_refs'] if ref in part['support_refs']],
                        'reason': 'Fixed original 12/120 retained-content coverage; no natural semantics claim.'}]
            from tests.support.audit_return import document
            from jsonschema import Draft7Validator
            wire=document(request, decisions)
            Draft7Validator(request['response_contract']).validate(wire)
            text=json.dumps(wire,ensure_ascii=False)
            role = "audit"
        else:
            context = json.loads(system.split("</accepted_answer_contract>\n", 1)[1])
            from copy import deepcopy
            self.main_views.append(deepcopy(context))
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
            if context.get('reusable_answers'):
                assert len(context['reusable_answers']) == 1
                baseline = context['reusable_answers'][0]
                content = deepcopy(BUSINESS_CONTENT)
                if self.fault == 'retained_optional':
                    content.append({'purpose':'conditional_action','text':OPTIONAL_REJECTED_TEXT})
                if self.fault == 'diag12_upgrade':
                    from pathlib import Path
                    old = json.loads(Path('tests/fixtures/s5-refactor-diag12/answer-2.json').read_text('utf-8'))
                    content[0]['text'] = next(n['text'] for n in json.loads(old['submission_trace']['raw_arguments'])['content'] if '可直接作为对账与汇报口径' in n['text'])
                calls = [('rewrite','rewrite_answer',{'source_answer':next(slot for slot,aid in context['answer_slots'].items() if aid==baseline['answer_id']),'audience':'business','scope':'turn','content':content})]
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
            else:
                if self.before_final: self.before_final()
                content = FIRST_CONTENT
                if self.fault == 'unsupported_open':
                    content = [{'purpose':'interpretation','text':'amount总额为1200，建议立即上线。'}]
                calls = [('terminal','submit_answer',{'content':content,'products':[slot for slot,p in context.get('product_slots',{}).items() if p.get('target',{}).get('statistic') in {'rows','sum'}]})]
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
        raw_calls = [NS(id=cid, function=NS(name=name, arguments=json.dumps(args, ensure_ascii=False))) for cid, name, args in calls]
        self.rewrite_arguments.extend(call.function.arguments for call in raw_calls
                                      if call.function.name == 'rewrite_answer')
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
