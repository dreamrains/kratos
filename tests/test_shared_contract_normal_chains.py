"""Normal HTTP qualification chains with independent public-input reviewers.

These are deterministic contract witnesses, not natural semantic or browser
acceptance. The original 180/77 and adjacent numerical matrices remain required.
"""
from tests.support.component_drafts import model_product_slots
from data_agent.agent.confirmation import runtime as confirmation_runtime
from tests.support.publication_runtime import is_publication_review, decode_review_request
from contextvars import Context
from copy import deepcopy
import csv
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path

import pytest

from tests.support.publication_runtime import _NativeProductModel, NativeRewriteModel
from tests.test_trusted_publication_semantics import engine as _component_engine


@pytest.fixture
def engine(tmp_path,monkeypatch):
    # HTTP requests and their host observations have their own context. Keep
    # the component input's live scope out of that request lifecycle; preserve
    # the original cross-context workspace guard and identical input fixture.
    original_context=Context()
    setup=_component_engine.__wrapped__(tmp_path,monkeypatch)
    value=original_context.run(next,setup)
    try:
        yield value
    finally:
        original_context.run(next,setup,None)


_INPUTS = {
    "orders-v1.csv": (b"day,amount\n2026-09-01,10\n2026-09-02,10\n2026-09-03,10\n"
                      b"2026-09-04,10\n2026-09-05,10\n2026-09-06,10\n2026-09-07,20\n"
                      b"2026-09-08,20\n2026-09-09,20\n2026-09-10,20\n2026-09-11,20\n2026-09-12,20\n"),
    "orders-v2.csv": (b"day,amount\n2026-09-01,10\n2026-09-02,10\n2026-09-03,10\n"
                      b"2026-09-04,10\n2026-09-05,10\n2026-09-06,10\n2026-09-07,30\n"
                      b"2026-09-08,30\n2026-09-09,30\n2026-09-10,30\n2026-09-11,30\n2026-09-12,30\n"),
    "sales.csv": b"day,amount\n2026-09-01,100\n2026-09-02,200\n",
    "processing.csv": b"day,cost\n2026-09-01,10\n2026-09-02,0\n",
    "voucher-missing.csv": b"day,cost\n2026-09-01,10\n2026-09-02,\n",
    "voucher-zero.csv": b"day,cost\n2026-09-01,10\n2026-09-02,0\n",
}
_INPUT_SHA = {
    "orders-v1.csv": "b576217082fcd6f9abb2eaf88054c71299c8a69a70461446eb8ffbdf46cb1078",
    "orders-v2.csv": "c8ba84543382724ad00e79e38d3bee60e37a6b4dc93726cbaf0de68bd0b2fd87",
    "sales.csv": "b75802773094c9414d3edb71aea8f783ce7fe178ae155283234cad8340533210",
    "processing.csv": "1feef2f1af80243c102c6137ad017a16952e4d01348f6ae92505f22ba8f2ba67",
    "voucher-missing.csv": "cd1e08980f36a9dbb3a19405e2823bbe0f04c6789d44f281a2a6aff3a1e4aa20",
    "voucher-zero.csv": "1feef2f1af80243c102c6137ad017a16952e4d01348f6ae92505f22ba8f2ba67",
}


def _raw(name):
    raw = _INPUTS[name]
    assert hashlib.sha256(raw).hexdigest() == _INPUT_SHA[name]
    return raw


def _claim(span, dataset, statistic, value, *, metric=None, tool="describe_dataset", label=None,
           outcome="satisfied", parameters=None):
    target = {"tool": tool, "dataset": dataset}
    if statistic is not None:
        target["statistic"] = statistic
    if metric is not None:
        target["metric"] = metric
    result = {"span": span, "target": target, "value": value, "label": label, "outcome": outcome}
    if parameters is not None: result["parameters"] = deepcopy(parameters)
    return result


def _record_author_checks(stage):
    """Preserve exact fixed-client checks before the product catches them."""
    def decorate(method):
        def checked(self,messages,system='',tools=None,**kwargs):
            try:
                return method(self,messages,system,tools,**kwargs)
            except Exception as error:
                if getattr(self,'_last_qualification_error',None) is not error:
                    self._last_qualification_error=error
                    request={'messages':deepcopy(messages),'system':system,'tools':deepcopy(tools)}
                    item={'stage':stage,'client':type(self).__name__,'exception_type':type(error).__name__,
                        'assertion':str(error),'public_request':request,
                        'independent_expectations':deepcopy(getattr(self,'checks',[])),
                        'attribution':'Unassigned: the observed mismatch may be a product defect or an author/precondition error; inspect the exact public request.',
                        'fixed_client_error':True}
                    errors=getattr(self,'qualification_errors',None)
                    if errors is None:self.qualification_errors=[];errors=self.qualification_errors
                    errors.append(item)
                    try:
                        from data_agent.config import get_config
                        import uuid
                        parsed=json.loads(messages[-1]['content']) if messages and isinstance(messages[-1].get('content'),str) else {}
                        sid=parsed.get('binding',{}).get('session_id')
                        if not sid and '</accepted_answer_contract>\n' in system:
                            sid=json.loads(system.split('</accepted_answer_contract>\n',1)[1]).get('session_id')
                        sid=sid or getattr(self,'_qualification_session_id',None)
                        base=get_config().sessions_resolved.resolve()
                        folder=(base/(sid or 'fixed_author_diagnostics')/'qualification_errors').resolve()
                        assert folder.is_relative_to(base)
                        folder.mkdir(parents=True,exist_ok=True)
                        path=folder/(stage+'-'+uuid.uuid4().hex+'.json')
                        path.write_text(json.dumps(item,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
                        item['diagnostic_path']=str(path)
                    except Exception as diagnostic_error:
                        error.add_note('Fixed-client diagnostic persistence failed: '+repr(diagnostic_error))
                raise
        return checked
    return decorate


class _Main(_NativeProductModel):
    """Finite proposals from actual offered contracts; never authors a review."""

    def __init__(self, actions, filters, *, proposal=None):
        super().__init__("", None, None, None, [], actions, terminal_content=[],
                         product_filters=filters, necessary_scope_proposal=proposal, authorization_permissions='all')
        self.public_views = []
        self.action_batches = []

    @_record_author_checks('main')
    def chat(self, messages, system="", tools=None, **kwargs):
        from tests.support.fixed_compaction import fixed_compaction_response
        _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kwargs.items() if k not in {'system', 'tools'}})
        if _summary_response is not None:
            return _summary_response
        from tests.support.execution_authorization import is_authorization_request
        assert not is_authorization_request(tools), "Main author cannot authorize itself."
        assert not is_publication_review(system), "Main author cannot review itself."
        view = json.loads(system.split("</accepted_answer_contract>\n", 1)[1])
        self.public_views.append(deepcopy(view))
        response = super().chat(messages, system, tools, **kwargs)
        if response.tool_calls and all(call.name != 'submit_answer' for call in response.tool_calls):
            self.action_batches.append(tuple(call.name for call in response.tool_calls))
        return response


class _RewriteMain(NativeRewriteModel):
    def __init__(self):
        super().__init__(audience="plain")
        self.public_views = []

    @_record_author_checks('main')
    def chat(self, messages, system="", tools=None, **kwargs):
        from tests.support.fixed_compaction import fixed_compaction_response
        _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kwargs.items() if k not in {'system', 'tools'}})
        if _summary_response is not None:
            return _summary_response
        from tests.support.execution_authorization import is_authorization_request
        assert not is_authorization_request(tools)
        assert not is_publication_review(system)
        self.public_views.append(deepcopy(json.loads(system.split("</accepted_answer_contract>\n", 1)[1])))
        return super().chat(messages, system, tools, **kwargs)


class _Reviewer:
    """Frozen numeric oracle plus actual public input, independent of main state."""

    model_id = "private/shared-contract-independent-review"
    max_tokens = 65536

    def __init__(self, original, checks, permitted, *, prior_texts=(), baseline=None, texts=(),output_limits=()):
        self.original = original
        self.checks = deepcopy(checks)
        self.permitted = tuple(permitted)
        self.prior_texts = tuple(prior_texts)
        self.baseline = baseline
        self.texts = tuple(texts)
        self.output_limits=deepcopy(list(output_limits))
        self.authorization_requests = []
        self.audit_requests = []

    @staticmethod
    def _claim_target(claim):
        if isinstance(claim.get("target"), dict):
            return claim["target"]
        label = claim.get("label") or ""
        if label == "记录数":
            return {"tool": "describe_dataset", "dataset": claim.get("dataset"), "statistic": "rows"}
        if "：" in label:
            metric, statistic = label.split("：", 1)
            if (statistic in {'前期', '后期', '差值', '相对变化'}
                    and {'period_a', 'period_b'} <= set(claim.get('range') or {})):
                return {'tool': 'compare_periods', 'dataset': claim.get('dataset'), 'metric': metric}
            return {"tool": "describe_dataset", "dataset": claim.get("dataset"),
                    "metric": metric, "statistic": statistic}
        return {"dataset": claim.get("dataset")}

    def _validate_parts(self, request):
        assert isinstance(request['parts'],dict)
        for part in request['parts'].values():
            if part['kind']=='request':
                assert part['text'] in {self.original,*self.prior_texts}
            elif part['kind']=='text':
                assert part['text'] in self.texts
            elif part['kind']=='style':
                assert part['text'] == self.original and self.baseline is not None
                assert part['style']['style']=='plain' and part['style']['scope']=='turn'
            else:
                raise AssertionError('No declared fixed author for this part')

    def _decisions(self, request):
        self._validate_parts(request)
        matched=[]
        for expected in self.checks:
            values=[claim for claim in request['claims']
                if all(self._claim_target(claim).get(key)==value for key,value in expected['target'].items())
                and (expected['label'] is None or claim['label']==expected['label'])]
            assert len(values)==1, ('Frozen expected claim unavailable',expected,values)
            actual,=values
            assert actual['value']==expected['value'], ('Frozen value mismatch',expected,actual)
            matched.append(actual)
        assert matched and request['parts']
        rows=[]
        for slot,part in request['parts'].items():
            assert {claim['id'] for claim in matched} <= set(part['sources'])
            rows.append({'part_id':slot,
                'disposition':'gap' if any(check['outcome']=='missing' for check in self.checks) else 'accept',
                'reason':'Frozen original-input values and actual retained membership checked; unknown is not zero.'})
        return rows


    def chat_once(self, messages, system='', response_format=None, **kwargs):
        assert response_format == {'type': 'json_object'}
        return self.chat(messages, system=system, **kwargs)
    @_record_author_checks('auxiliary')
    def chat(self, messages, system="", tools=None, **kwargs):
        from tests.support.execution_authorization import is_authorization_request, authorization_response
        from tests.support.audit_return import document, response
        request = decode_review_request(messages)
        if is_authorization_request(tools):
            assert request["current_request"]["text"] == self.original
            self._qualification_session_id=request['binding']['session_id']
            self.authorization_requests.append(deepcopy(request))
            response=authorization_response(request, permitted=self.permitted)
            if self.output_limits:
                call,=response.tool_calls
                call.arguments['business_scope']['output_limits']=deepcopy(self.output_limits)
                call.raw_arguments=json.dumps(call.arguments,ensure_ascii=False)
            return response
        assert is_publication_review(system), "Auxiliary author received an unexpected purpose."
        self.audit_requests.append(deepcopy(request))
        decisions = self._decisions(request)
        return response(document(request, decisions))





_AFTER_WINDOW={'datasets':['orders'],'metrics':['amount'],'quantity':'mean',
    'parameters':{'start_date':'2026-09-07','end_date':'2026-09-12','filters':{'date_column':'day'}}}


class _AmendMain(_Main):
    """Names the old source only from the actual public current catalogue."""
    @_record_author_checks('main')
    def chat(self,messages,system='',tools=None,**kwargs):
        from tests.support.fixed_compaction import fixed_compaction_response
        _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kwargs.items() if k not in {'system', 'tools'}})
        if _summary_response is not None:
            return _summary_response
        view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
        offered={(t.get('function') or t)['name'] for t in tools or []}
        if self.actions and self.actions[0][0]=='ask_user_question' and 'ask_user_question' in offered:
            from data_agent.llm.client import Response,ToolCall
            self.public_views.append(deepcopy(view));self.step+=1
            self.actions.pop(0);self.calls.append('ask_user_question')
            self.action_batches.append(('ask_user_question',))
            originals=[(ref,row) for ref,row in view['original_request_slots'].items()
                       if row['original_text']==_COUNT_PROMPT]
            assert len(originals)==1,view['original_request_slots']
            proposal={'schema':'necessary_scope_amendment.v1','amendments':[{
                'original_ref':originals[0][0],'source_ref':view['request_source']['message_ref'],
                'before':{'datasets':['orders'],'metrics':['amount'],'quantity':'mean'},
                'after':[{'meaning':'当前orders最后6天amount均值','scope':deepcopy(_AFTER_WINDOW)}]}],
                'explicit_limit_refs':[]}
            return Response(tool_calls=[ToolCall('actual_named_amendment','ask_user_question',
                {'necessary_scope':json.dumps(proposal,ensure_ascii=False)})])
        if not self.actions:
            from tests.support.publication_runtime import public_product_slots
            selected=public_product_slots(view,self.product_filters)
            means=[model_product_slots(view)[slot] for slot in selected
                if model_product_slots(view)[slot]['kind']=='claim']
            assert len(means)==1,'Exactly one actual offered window product must be selected'
            target=means[0]['target']
            assert target['dataset']=='orders' and target['statistic']=='mean' and target['metric']=='amount'
            assert view['catalog_context']['parameters'][target['business_product']['parameters_ref']]==_AFTER_WINDOW['parameters']
        return super().chat(messages,system,tools,**kwargs)






class _WindowReviewer(_Reviewer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for check in self.checks:
            if check["target"].get("statistic") == "mean":
                check["parameters"] = deepcopy(_AFTER_WINDOW["parameters"])

    def _decisions(self, request):
        self._validate_parts(request)
        means=[claim for claim in request['claims'] if claim.get('label')=='amount：mean' and claim.get('dataset')=='orders']
        assert any(claim['value']==30 for claim in means), means
        assert any(claim.get('label')=='记录数' and claim.get('dataset')=='orders_last6' and claim['value']==6 for claim in request['claims'])
        effect,=[product for product in request['products'].values() if product['kind']=='effect' and product.get('action')=='withdraw_current_analysis']
        assert effect['arguments']=={'scope':{'datasets':['orders'],'quantity':'rows'}}
        # Prior full-table mean20 is context; the explicit window oracle is30.
        filtered={**request,'claims':[claim for claim in request['claims']
            if not (claim.get('label')=='amount：mean' and claim['value']==20)]}
        return super()._decisions(filtered)


class _WindowRewriteReviewer(_Reviewer):
    def __init__(self, *args, baseline_id, window_prompt, **kwargs):
        super().__init__(*args, **kwargs)
        self.baseline_id = baseline_id
        self.window_prompt = window_prompt

    def chat(self, messages, system='', tools=None, **kwargs):
        from tests.support.execution_authorization import is_authorization_request, authorization_response
        if is_authorization_request(tools):
            request=json.loads(messages[-1]['content'])
            self.authorization_requests.append(deepcopy(request))
            return authorization_response(request, permitted=self.permitted,
                                          answer_id=self.baseline_id)
        return super().chat(messages, system=system, tools=tools, **kwargs)

    def _decisions(self, request):
        self._validate_parts(request)
        mean,=[claim for claim in request['claims'] if claim['label']=='amount：mean' and claim.get('dataset')=='orders']
        assert mean['value']==30
        assert all(claim['label']!='记录数' for claim in request['claims'])
        style,=[part['style'] for part in request['parts'].values() if part['kind']=='style']
        assert style['source_answer_id']==self.baseline_id
        assert [part['text'] for part in request['parts'].values() if part['kind']=='request']==[self.original]
        return [{'part_id':slot,'disposition':'accept',
            'reason':'The exact original window, independently checked mean30 and declared wording are preserved.'}
            for slot in request['parts']]





class _ExactRewriteMain(_RewriteMain):
    rewrite_text = '这项均值用于核对所选窗口内的表现，属于当前样本的描述性统计。'

    def __init__(self,baseline):
        super().__init__();self.baseline=baseline
    @_record_author_checks('main')
    def chat(self,messages,system='',tools=None,**kwargs):
        from tests.support.fixed_compaction import fixed_compaction_response
        _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kwargs.items() if k not in {'system', 'tools'}})
        if _summary_response is not None:
            return _summary_response
        from data_agent.llm.client import Response,ToolCall
        view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
        self.public_views.append(deepcopy(view))
        baselines=[r for r in view['reusable_answers']
                   if r.get('body')==self.baseline or r.get('content_sha256')==self.baseline]
        assert len(baselines)==1,'Select exact offered30 answer, not guessed latest or private history ID'
        slots=[slot for slot,aid in view['answer_slots'].items() if aid==baselines[0]['answer_id']]
        assert len(slots)==1
        from tests.support.rewrite_author import supplied_material, rewrite_response
        material = supplied_material(view,messages,slots[0])
        offered = {tool.get('function', tool)['name'] for tool in tools}
        assert 'submit_answer' in offered and 'rewrite_answer' not in offered
        assert '30.0' in material['body'] and '2026-09-12' in material['body']
        return rewrite_response(view,source_answer=slots[0],audience='plain',scope='turn',
            content=[{'purpose':'interpretation','text':self.rewrite_text}],call_id='actual_exact_window_rewrite')


def _app(main, reviewer):
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    assert main is not reviewer
    manager = AgentManager(client_factory=lambda **_: main, auxiliary_client_factory=lambda: reviewer)
    app = create_app()
    app.config["agent_manager"] = manager
    return app, manager


def _upload(http, filename):
    raw = _raw(filename)
    response = http.post("/api/upload", data={"file": (io.BytesIO(raw), filename)},
                         content_type="multipart/form-data")
    assert response.status_code == 200
    ticket = response.get_json()
    assert ticket["sha256"] == "sha256:" + hashlib.sha256(raw).hexdigest()
    return ticket


def _events(response):
    assert response.status_code == 200
    return [(block.split("\n", 1)[0][7:], json.loads(block.split("\ndata: ", 1)[1]))
            for block in response.get_data(as_text=True).split("\n\n") if block.startswith("event:")]


def _answer(http, manager, sid, events, *, audit_status='reviewed'):
    loop=manager.get(sid)
    qualification_errors=[error for client in ((loop.client,loop.auxiliary_llm_client) if loop else ())
                          for error in getattr(client,'qualification_errors',[])]
    assert not qualification_errors, json.dumps({'fixed_client_qualification_errors':qualification_errors,
        'meaning':'Exact public expectation/actual mismatch; product-vs-author attribution remains independent. This is not a real Provider transport failure.'},
        ensure_ascii=False,indent=2,default=str)
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    ends = [value for name, value in events if name == "turn_end"]
    assert len(ends) == 1 and ends[0]["status"] == "completed", events
    assert not [value for name, value in events if name == "error"], events
    saved = [m for m in load_session(sid)["messages"] if m.get("answer_ref")][-1]
    answer = read_answer(sid, saved["answer_ref"])
    assert answer["body"] == saved["content"] == ends[0]["reply_content"]
    durable = http.get("/api/sessions/" + sid + "/run-state").get_json()
    assert durable["status"] == "completed"
    loop = manager.get(sid)
    assert loop.client is not loop.auxiliary_llm_client
    assert answer["audit_status"] == audit_status
    return loop, saved, answer


def _receipt_originals(loop, cfg, sources, expected_calls):
    # HTTP owns a different loop from the component fixture. Observe its
    # exact stored originals in an independent context, as cold_read does.
    return Context().run(_receipt_originals_in_context, loop, cfg, sources, expected_calls)


def _receipt_originals_in_context(loop, cfg, sources, expected_calls):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.agent.publication.contracts import digest, encode
    receipts = loop.context.analysis_state.tool_receipts
    originals = []
    for name, arguments in expected_calls:
        rows = [r for r in receipts if r["tool_name"] == name and r["arguments"] == arguments]
        assert rows, (name, arguments, receipts)
        receipt = rows[-1]
        assert sum(r["request_requirement_id"] == receipt["request_requirement_id"] for r in rows) == 1
        raw = (cfg.sessions_resolved / loop.session_id / receipt["detail_ref"]["path"]).read_bytes()
        assert "sha256:" + hashlib.sha256(raw).hexdigest() == receipt["detail_ref"]["sha256"]
        detail = json.loads(raw)
        assert receipt["request_requirement_id"] in receipt["requirement_ids"]
        if name in {"describe_dataset", "compare_periods", "derive_field"}:
            from tests.support.publication_inputs import verified_dispatch_original
            dispatch, _ = verified_dispatch_original(loop, receipt)
            assert dispatch['execution_authorization_ref']==receipt['execution_authorization_ref']
            assert dispatch['input_data_identities'] and receipt['data_identities']
        observed = {"receipt": deepcopy(receipt), "detail": detail}
        if name == "replace_current_analysis_source":
            # Business operations bind their actual old/new owner state in
            # operation_binding; data_identities is legitimately empty here.
            before = receipt["operation_binding"]
            assert before["permission_scope"] == "current_session_business"
            assert before["operation"] == {"action": name, "arguments": arguments}
            assert before["source_message_ref"] == detail["source_message_ref"]
            assert detail["status"] == "source_replaced"
            owner_id = detail["business_requirement_id"]
            owners = [r for r in loop.context.analysis_state.answer_requirements if r["id"] == owner_id]
            assert len(owners) == 1 and owner_id in before["business_ids"]
            current = [r for r in loop.context.analysis_state.answer_requirements
                       if r["id"] == receipt["request_requirement_id"]
                       and r["source_message_ref"] == detail["source_message_ref"]]
            assert len(current) == 1
            changes = [c for c in owners[0]["business_changes"] if c["operation"] == "replace_source"
                       and c["source_message_ref"] == detail["source_message_ref"]
                       and c["data"] == arguments["data"] and c["replacement"] == arguments["replacement"]]
            assert len(changes) == 1
            change = changes[0]
            assert change["old_identity"] == before["business_source_identities"][owner_id][arguments["data"]]
            assert change["new_identity"] == owners[0]["source_data_identities"][arguments["replacement"]]
            assert change["old_identity"] != change["new_identity"]
            with use_agent_context(loop.context):
                effect = resolve_operation_effect(session_id=loop.session_id, receipt_id=receipt["id"])
                identity = loop.context.workspace._publication_data_identity(arguments["replacement"])
            assert change["new_identity"] == identity == before["original_source_identity"]
            assert effect["action"] == name and effect["arguments"] == arguments
            # Undo originals stay in the sealed receipt, outside the public effect.
            public_before={key:value for key,value in before.items() if key!='business_preimage'}
            assert effect["before"] == public_before and effect["receipt_id"] == receipt["id"]
            assert 'business_preimage' not in effect['before']
            preimage=before['business_preimage']
            assert preimage['active_business_requirement_id']==current[0]['id']
            prior_owner,=[row for row in preimage['requirements'] if row['id']==owner_id]
            assert prior_owner['fields']['source_data_identities']==before['business_source_identities'][owner_id]
            assert prior_owner['fields']['business_scope']==owners[0]['business_scope']
            assert prior_owner['fields']['lifecycle_status']=='active'
            assert effect["permission_scope"] == "current_session_business"
            assert effect["object"]["kind"] == "business_task"
            assert effect["object"]["identity"] == {
                "business_requirement_id": owner_id, "change_sha256": digest(encode(change))}
            assert effect["details"]["source_message_ref"] == detail["source_message_ref"]
            observed.update(effect=effect, change=deepcopy(change))
        originals.append(observed)
    with use_agent_context(loop.context):
        identities = {name: deepcopy(loop.context.workspace._publication_data_identity(name)) for name in sources}
    source_originals = {name: _source_original(loop, cfg, name, ticket, identities[name])
                        for name, ticket in sources.items()}
    return {"originals": originals, "identities": identities, "source_originals": source_originals}


def _source_original(loop, cfg, name, ticket, identity):
    """Observe the actual host or model input owner, without inventing a receipt."""
    import pandas as pd
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.session.workspace import _read_persisted_snapshot
    from data_agent.session.history import load_canonical_history
    session = (cfg.sessions_resolved / loop.session_id).resolve()
    directory = session / "uploads" / ticket["upload_id"]
    assert directory.resolve().is_relative_to(session) and not directory.is_symlink()
    record_path = directory / "upload.json"
    assert not record_path.is_symlink()
    record_raw = record_path.read_bytes()
    record = json.loads(record_raw)
    # The claim owns the immutable ticket; the exact input receipt and durable
    # dataset below prove that the current request actually loaded its bytes.
    assert record["schema_version"] == 1 and record["status"] == "claimed"
    assert record["upload_id"] == ticket["upload_id"] and record["session_id"] == loop.session_id
    assert record["filename"] == ticket["filename"]
    path = directory / ticket["filename"]
    assert path.resolve().is_relative_to(directory.resolve()) and not path.is_symlink()
    raw = path.read_bytes()
    assert raw == _raw(ticket["filename"])
    assert len(raw) == record["size"] == ticket["size"]
    assert "sha256:" + hashlib.sha256(raw).hexdigest() == record["sha256"] == ticket["sha256"]
    source_id = "sha256:" + hashlib.sha256(str(path.resolve()).encode("utf-8")).hexdigest()
    assert identity["version_id"] and identity["fingerprint"] and identity["parent_version_ids"]
    assert identity["source_origins"] == [{"kind": "uploaded_file", "file_sha256": ticket["sha256"],
        "source_id": source_id, "session_id": loop.session_id}]
    persisted = _read_persisted_snapshot(loop.session_id, name, sessions_root=cfg.sessions_resolved)
    assert persisted is not None
    info, frame = persisted
    assert info["data_identity"] == identity and Path(info["source_path"]).resolve() == path.resolve()
    # Independent fixed CSV cells, not a production fingerprint/matcher, decide
    # whether this durable object really contains the declared original values.
    expected = list(csv.DictReader(io.StringIO(_raw(ticket["filename"]).decode("utf-8"))))
    actual = frame.to_dict("records")
    assert len(actual) == len(expected) and list(frame.columns) == list(expected[0])
    for row, frozen in zip(actual, expected):
        for column, value in frozen.items():
            if column == "day":
                assert str(row[column])[:10] == value
            elif value == "":
                assert pd.isna(row[column])
            else:
                assert Decimal(str(row[column])) == Decimal(value)
    message = next(m for m in reversed(load_canonical_history(loop.session_id).messages)
                   if m.get("role") == "user" and m.get("request_id"))
    current_ids = {r["id"] for r in loop.context.analysis_state.answer_requirements
                   if r.get("request_root") and r["source_message_ref"] == message["request_id"]}
    assert current_ids
    loaded = [r for r in loop.context.analysis_state.tool_receipts
              if r["tool_name"] in {"load_data", "reload_data"} and r["arguments"].get("name") == name
              and r["request_requirement_id"] in current_ids]
    assert len(loaded) == 1
    receipt = loaded[0]
    assert receipt["arguments"] in (
        {"source": "upload:" + ticket["upload_id"], "name": name},
        {"source": ticket["filename"], "name": name},
    )
    detail_raw = (session / receipt["detail_ref"]["path"]).read_bytes()
    assert "sha256:" + hashlib.sha256(detail_raw).hexdigest() == receipt["detail_ref"]["sha256"]
    detail = json.loads(detail_raw)
    assert detail["dataset"] == name and detail["data_identity"] == identity
    assert receipt["operation_binding"]["input_file"] == {"sha256": ticket["sha256"], "source_id": source_id}
    with use_agent_context(loop.context):
        effect = resolve_operation_effect(session_id=loop.session_id, receipt_id=receipt["id"])
    assert effect["before"] == receipt["operation_binding"]
    assert effect["arguments"]["source"] == receipt["arguments"]["source"] and effect["arguments"]["name"] == name
    assert effect["object"] == {"kind": "dataset", "name": name, "identity": identity}
    owner = {"route": "actual_model_input", "receipt": deepcopy(receipt), "detail": detail, "effect": effect}
    return {**owner, "source_path": str(path.resolve()), "source_sha256": hashlib.sha256(raw).hexdigest(),
            "metadata": info, "durable_rows": actual}


def _cold_refresh_answer(cfg, sid, saved, answer, *, artifact_bytes=None):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer

    def cold_read():
        # A new manager and actual cold context, never the old engine context.
        app, manager = _app(object(), object())
        with app.test_client() as http:
            refreshed = http.get("/api/sessions/" + sid).get_json()
            cold = manager.get_or_create(session_id=sid)
            with use_agent_context(cold.context):
                assert read_answer(sid, saved["answer_ref"]) == answer
                for artifact_path, original in (artifact_bytes or {}).items():
                    artifact = http.get('/api/files/' + artifact_path)
                    assert artifact.status_code == 200
                    assert artifact.get_data() == original
                identities = {name: cold.context.workspace._publication_data_identity(name)
                              for name in answer["source_snapshot"]["data_identities"]}
                assert identities == answer["source_snapshot"]["data_identities"]
                matching = [m for m in refreshed["messages"] if m.get("answer_ref") == saved["answer_ref"]]
                assert len(matching) == 1 and matching[0]["content"] == answer["body"]
                evidence=http.get('/api/sessions/'+sid+'/replies/'+saved['reply_id']+'/evidence')
                assert evidence.status_code==200 and evidence.get_json()['body']==answer['body']
                assert evidence.get_json()['answer_id']==answer['answer_id']
                assert read_answer(sid,saved['answer_ref'])==answer
        return {'refresh':refreshed,'evidence':evidence.get_json(),'cold_identities':identities}

    return Context().run(cold_read)


def _calls(main, reviewer, *, pre=1, post=1):
    assert len(reviewer.authorization_requests) == pre
    assert len(reviewer.audit_requests) == post
    assert not main.authorization_requests and not main.audit_requests
    batches = getattr(main, 'action_batches', None)
    if batches is None:
        assert len(main.public_views) == len(main.calls) + 1
    else:
        assert len(main.public_views) == len(batches) + 1
        assert [name for batch in batches for name in batch] == main.calls
    return {"pre": pre, "main": len(main.public_views), "post": post,
            "public_authorization": reviewer.authorization_requests,
            "public_review": reviewer.audit_requests, "public_main_views": main.public_views}


def _write(tmp_path, name, **evidence):
    (tmp_path / (name + ".json")).write_text(json.dumps({
        **evidence, "Provider": 0, "browser": "unassessed", "natural_semantics": "unassessed",
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


_COUNT_PROMPT = "加载附件为orders；给出记录数和amount均值，使用全12行原值。"
_COUNT_FILTERS = [{"kind": "claim", "tool": "describe_dataset", "dataset": "orders", "statistic": "rows"},
                  {"kind": "claim", "tool": "describe_dataset", "dataset": "orders", "statistic": "mean", "metric": "amount"}]
_COUNT_ARGS = {"name": "orders", "record_count": True, "sum_columns": ["amount"]}


def _count_checks(mean):
    return [_claim("记录数", "orders", "rows", 12),
            _claim("amount均值", "orders", "mean", mean, metric="amount")]


@pytest.mark.parametrize('prompt',[
    '分析 orders-v1.csv。统计 orders-v1.csv 的记录数和 amount 均值。说明统计范围。',
    '统计 orders-v1.csv 的 amount 平均数和记录数，并说明原表统计范围。',
    '请给出 orders-v1.csv 的记录数、amount 均数及其统计范围。',
    'Compute the row count and average of amount in orders-v1.csv. Explain the statistical scope.',
])
def test_normal_upload_rows12_mean15_independent_review_cold_refresh_answer(engine, tmp_path, prompt):
    from tests.test_n2_publication_simplification import ReceiptAuthor
    from tests.test_n2_request_delivery import RemainingReview

    _, cfg = engine
    dataset = "orders-v1"
    note = "这些统计量的范围为当前上传的原表。"
    # Request the row/profile intent emitted by this author, with exact
    # original obligations below; do not additionally request amount sum.
    arguments = {'name':dataset,'record_count':True}
    obligations = [{'kind':'measurement','scope':{'datasets':[dataset],**scope}}
        for scope in ({'quantity':'rows'}, {'metrics':['amount'],'quantity':'mean'})]
    main = ReceiptAuthor([("start_analysis", {"datasets":[dataset],'obligations':obligations}), ("describe_dataset", arguments)],
        lambda product: product.get("target", {}).get("tool") == "describe_dataset"
        and product["target"].get("statistic") in {"rows", "mean"}
        and product["target"].get("metric") in {None, "amount"},
        [{"purpose":"interpretation", "text":note}], authorization_permissions='all')

    def check_public_inputs(request):
        parts = request["parts"]
        assert all(part.get("text") in {prompt, note} for part in parts.values()), parts
        assert any(part.get("text") == note for part in parts.values()), parts
        selected = {row["source"] for row in request["products"].values() if row["kind"] == "claim"}
        claims = [row for row in request["claims"] if row["id"] in selected]
        assert len(claims) == 2 and all(row.get("dataset") == dataset for row in claims), claims
        assert {row["label"]:row["value"] for row in claims} == {"记录数":12, "amount：mean":15}, claims

    class Review(RemainingReview):
        @_record_author_checks('review')
        def chat(self, messages, system="", tools=None, **kwargs):
            from data_agent.agent.publication.live_review import INSTRUCTIONS
            if system == INSTRUCTIONS:
                request=json.loads(messages[-1]['content'])
                try:check_public_inputs(request)
                except AssertionError:
                    self.qualification_errors=getattr(self,'qualification_errors',[])+[{
                        'check':'normal_actual_review_material','actual':request}]
                    raise
            return super().chat(messages, system=system, tools=tools, **kwargs)

    reviewer = Review(originals=[prompt],texts=[note],proposals=obligations, authorization_permissions='all')
    app, manager = _app(main, reviewer)
    sid = "shared_normal_count"
    with app.test_client() as http:
        ticket = _upload(http, "orders-v1.csv")
        main.tickets[dataset] = ticket
        events = _events(http.post("/api/chat", json={"session_id":sid, "message":prompt, "uploads":[ticket]}))
        loop, saved, answer = _answer(http, manager, sid, events)
    assert not main.errors
    assert all(o["status"] == "answered" for o in answer["requirement_outcomes"])
    claims = {c["id"]: c for c in answer["source_snapshot"]["claims"]}
    retained = [claims[p["ref"]] for p in answer["render_trace"] if p["kind"] == "claim" and p["disposition"] == "accepted"]
    assert {c["target"]["statistic"]: c["value"] for c in retained} == {"rows": 12, "mean": 15}
    originals = _receipt_originals(loop, cfg, {dataset: ticket}, [("describe_dataset", arguments)])
    detail = originals["originals"][0]["detail"]
    amount, = [field for field in detail["field_statistics"] if field["name"] == "amount"]
    assert detail["shape"]["rows"] == 12 and amount["stats"]["sum"] == 180 and amount["stats"]["mean"] == 15
    assert not confirmation_runtime.confirmation_service(loop)._store(sid).load_records()

    review, = reviewer.wire
    check_public_inputs(review)
    faults = []
    for fault in ("value", "missing_field", "unknown_part", "statistic"):
        request = deepcopy(review)
        mean = next(c for c in request["claims"] if c["label"] == "amount：mean")
        if fault == "value":
            mean["value"] = 999
        elif fault == "missing_field":
            mean.pop("dataset")
        elif fault == 'statistic':
            mean['label']='amount：sum'
        else:
            request["parts"]["foreign"] = {"text":"This part has no frozen oracle."}
        with pytest.raises(AssertionError) as rejected:
            check_public_inputs(request)
        faults.append({"fault": fault, "rejected": str(rejected.value)})
    _write(tmp_path, "rows12-mean15", events=events, answer=answer, originals=originals,
           calls={"authorization":reviewer.authorization_requests, "main":main.views, "review":reviewer.wire},
           author_faults=faults, cold=_cold_refresh_answer(cfg, sid, saved, answer))


@pytest.mark.parametrize("missing", [True, False], ids=["None", "zero"])
def test_normal_three_sources_real_cost_choice_preserves_none_and_zero(engine, tmp_path, missing):
    return _cost_chain(engine, tmp_path, missing)


def test_cost_choice_cannot_complete_the_original_when_net_products_are_omitted(engine, tmp_path):
    return _cost_chain(engine, tmp_path, False, omit_net=True)


def _cost_chain(engine, tmp_path, missing, *, omit_net=False):
    _, cfg = engine
    sid = "shared_normal_cost_" + ("missing" if missing else "zero")
    original = "加载sales、processing、voucher三个附件；确认成本范围后，计算收入合计、手续费合计、已知券成本、第一日净值、第二日净值和两日完整净值；缺失数据保留未知。"
    source_scopes = [
        {"source_ref": "$original_message", "meaning": "两天收入原值", "scope": {"datasets": ["sales"], "metrics": ["amount"], "quantity": "sum"}},
        {"source_ref": "$original_message", "meaning": "手续费原成本", "scope": {"datasets": ["processing"], "metrics": ["cost"], "quantity": "sum"}},
        {"source_ref": "$original_message", "meaning": "券成本原值且缺失不能补零", "scope": {"datasets": ["voucher"], "metrics": ["cost"], "quantity": "sum"}},
    ]
    # Cost selection fixes operands, not the remaining net-value obligations.
    net_scopes = [{'source_ref': '$original_message', 'meaning': meaning,
                   'scope': {'datasets': ['sales', 'processing', 'voucher'], 'metrics': ['amount', 'cost']}}
                  for meaning in ('第一日净值', '第二日净值', '两日完整净值')]
    proposal = {"choices": [
        {"value": "both", "label": "手续费与券成本都纳入", "results": source_scopes + net_scopes, "explicit_limit_refs": ["$original_message"]},
        {"value": "processing_only", "label": "仅纳入手续费", "results": source_scopes[:2] + [
            {**row, 'scope': {**row['scope'], 'datasets': ['sales', 'processing']}} for row in net_scopes],
         "explicit_limit_refs": ["$original_message"]},
    ]}
    actions = [
        ("start_analysis", {"datasets": ["sales", "processing", "voucher"]}),
        ("ask_user_question", {"question": "本次净值包含哪些原成本？", "options": [
            {"label": "手续费与券成本都纳入", "value": "both"}, {"label": "仅纳入手续费", "value": "processing_only"}]}),
        ("transform_data", {"name": "processing", "operation": "rename", "rename_mapping": {"cost": "processing_cost"}, "save_as": "processing_named"}),
        ("transform_data", {"name": "voucher", "operation": "rename", "rename_mapping": {"cost": "voucher_cost"}, "save_as": "voucher_named"}),
        ("transform_data", {"name": "sales", "operation": "merge", "other_name": "processing_named", "merge_on": "day", "merge_how": "inner", "save_as": "sales_processing"}),
        ("transform_data", {"name": "sales_processing", "operation": "merge", "other_name": "voucher_named", "merge_on": "day", "merge_how": "inner", "save_as": "all_costs"}),
        ("derive_field", {"name": "all_costs", "field_name": "net", "expression": "amount - processing_cost - voucher_cost"}),
        ("describe_dataset", {"name": "sales", "record_count": False, "sum_columns": ["amount"]}),
        ("describe_dataset", {"name": "processing", "record_count": False, "sum_columns": ["cost"]}),
        ("describe_dataset", {"name": "voucher", "record_count": False, "sum_columns": ["cost"]}),
        ("compare_periods", {"name": "all_costs_net", "date_col": "day", "metrics": ["net"], "period_a": "2026-09-01~2026-09-01", "period_b": "2026-09-02~2026-09-02"}),
    ]
    if not missing:
        actions.append(("describe_dataset", {"name": "all_costs_net", "record_count": False, "sum_columns": ["net"]}))
    filters = [{"kind": "claim", "tool": "describe_dataset", "dataset": name, "statistic": "sum", "metric": metric}
               for name, metric in (("sales", "amount"), ("processing", "cost"), ("voucher", "cost"))]
    filters.append({"kind": "claim", "tool": "compare_periods", "dataset": "all_costs_net", "metric": "net"})
    if not missing:
        filters.append({"kind": "claim", "tool": "describe_dataset", "dataset": "all_costs_net", "statistic": "sum", "metric": "net"})
    if omit_net:
        filters = filters[:3]
    checks = [_claim("收入合计", "sales", "sum", 300, metric="amount"),
              _claim("手续费合计", "processing", "sum", 10, metric="cost"),
              _claim("已知券成本", "voucher", "sum", 10, metric="cost"),
              _claim("第一日净值", "all_costs_net", None, 80, metric="net", tool="compare_periods", label="net：前期"),
              _claim("第二日净值", "all_costs_net", None, None if missing else 200, metric="net", tool="compare_periods", label="net：后期", outcome="missing" if missing else "satisfied")]
    checks.append(_claim("两日完整净值", "all_costs_net", None if missing else "sum", None if missing else 280,
                         metric="net", tool="compare_periods" if missing else "describe_dataset",
                         label="net：后期" if missing else None, outcome="missing" if missing else "satisfied"))
    permitted = ("tool_search", "load_data", "start_analysis", "ask_user_question", "transform_data", "derive_field", "describe_dataset", "compare_periods")
    class CostMain(_Main):
        """Register and confirm first; the dependent plan is one later response."""

        def __init__(self, authored, *args, **kwargs):
            super().__init__(authored, *args, **kwargs)
            self.plan = list(self.actions)
            self.actions = []
            self.phase = 'register'
            self.batch_actions = True

        def chat(self, messages, system='', tools=None, **kwargs):
            if '</accepted_answer_contract>\n' in (system or ''):
                resumed = any(m.get('role') == 'user' and 'confirmation_response' in str(m.get('content', ''))
                              for m in messages)
                if self.phase == 'register':
                    self.phase = 'awaiting'
                    # Discover the dependent contracts first so the whole plan
                    # can arrive as one response after the scope confirmation.
                    self.actions = [('tool_search', {'keyword': 'derive_field'}),
                                    ('tool_search', {'keyword': 'compare_periods'}),
                                    *self.plan[:2]]        # start_analysis + the scope card
                elif self.phase == 'awaiting' and resumed:
                    self.phase = 'plan'
                    self.actions = list(self.plan[2:])   # the dependent plan, one response
            return super().chat(messages, system=system, tools=tools, **kwargs)

    main = CostMain(actions, filters, proposal=proposal)
    class CostReviewer(_Reviewer):
        def _decisions(self, request):
            self._validate_parts(request)
            if not omit_net:
                return super()._decisions(request)
            selected = {row['source'] for row in request['products'].values() if row['kind'] == 'claim'}
            shown = [c for c in request['claims'] if c['id'] in selected]
            assert not any(c['dataset'] == 'all_costs_net' for c in shown)
            assert sorted(c['value'] for c in shown) == [10, 10, 300]
            return [{'part_id': slot, 'disposition': 'reject', 'reason': '原问要求的净值未在正文交付。',
                     'evidence_refs': sorted(selected), 'obligation_checks': [
                         {'source': {'start': original.index(check['span']),
                                     'end': original.index(check['span']) + len(check['span'])},
                          'kind': 'result', 'outcome': 'missing', 'support_refs': [],
                          'reason': '计算存在但原问净值未在本次正文交付。'} for check in checks[3:]]}
                    for slot, part in request['parts'].items() if part['kind'] == 'request']
    reviewer = CostReviewer(original, checks, permitted)
    app, manager = _app(main, reviewer)
    with app.test_client() as http:
        tickets = {name: _upload(http, filename) for name, filename in (
            ("sales", "sales.csv"), ("processing", "processing.csv"),
            ("voucher", "voucher-missing.csv" if missing else "voucher-zero.csv"))}
        main.tickets = tickets
        suspended = _events(http.post("/api/chat", json={"session_id": sid, "message": original, "uploads": list(tickets.values())}))
        ends = [value for name, value in suspended if name == "turn_end"]
        assert len(ends) == 1 and ends[0]["status"] == "suspended", suspended
        loop = manager.get(sid)
        record = confirmation_runtime.confirmation_service(loop).checkpoint(sid)
        assert record.resolution_params["necessary_scope_binding"]["session_id"] == sid
        assert {option.value for option in record.options} >= {"both", "processing_only"}
        assert not reviewer.audit_requests
        assert not any(r["tool_name"] in {"derive_field", "compare_periods"} for r in loop.context.analysis_state.tool_receipts)
        events = _events(http.post("/api/chat/resume", json={"session_id": sid, "confirmation_id": record.confirmation_id,
            "user_response": "both", "expected_version": record.version, "idempotency_key": "frozen_both_costs"}))
        loop, saved, answer = _answer(http, manager, sid, events)
    resolved = confirmation_runtime.confirmation_service(loop).get(sid, record.confirmation_id)
    assert resolved.response == "both" and resolved.response_id == "frozen_both_costs"
    assert len(confirmation_runtime.confirmation_service(loop)._store(sid).load_records()) == 1
    statuses = {row["status"] for row in answer["requirement_outcomes"] if row["status"] != "withdrawn"}
    assert statuses == ({"partial"} if missing or omit_net else {"answered"}), answer
    # The original numerical oracle checks the final AA as well as the review.
    from tests.support.publication_runtime import published_refs
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    for expected in (checks[:3] if omit_net else checks):
        values = [c for c in shown if all(_Reviewer._claim_target(c).get(k) == v
                  for k, v in expected['target'].items())
                  and (expected['label'] is None or c['label'] == expected['label'])]
        assert len(values) == 1 and values[0]['value'] == expected['value'], (expected, values)
    originals = _receipt_originals(loop, cfg, tickets, [row for row in actions if row[0] in {"derive_field", "describe_dataset", "compare_periods"}])
    comparison = next(row["detail"] for row in originals["originals"] if row["receipt"]["tool_name"] == "compare_periods")
    assert comparison["metrics"]["net"]["exact_aggregates"] == {
        "period_a": 80, "period_b": None if missing else 200, "diff": None if missing else 120}
    voucher = next(row["detail"] for row in originals["originals"] if row["receipt"]["arguments"].get("name") == "voucher")
    cost, = [field for field in voucher["field_statistics"] if field["name"] == "cost"]
    assert cost["missing_count"] == int(missing) and cost["stats"]["sum"] == 10
    _write(tmp_path, "multisource-" + ("None" if missing else "zero"), suspended=suspended, events=events,
           confirmation=resolved.to_dict(), answer=answer, originals=originals, calls=_calls(main, reviewer),
           cold=_cold_refresh_answer(cfg, sid, saved, answer))


def test_normal_source_only_replacement_keeps_scope_and_original_answer_after_cold_read(engine, tmp_path):
    """No extra initial scope card is invented to manufacture a later replaces ID."""
    from data_agent.agent.publication.accepted_answers import read_answer
    _, cfg = engine
    first = _Main([("start_analysis", {"datasets": ["orders"]}), ("describe_dataset", _COUNT_ARGS)], _COUNT_FILTERS)
    first_review = _Reviewer(_COUNT_PROMPT, _count_checks(15), ("tool_search", "load_data", "start_analysis", "describe_dataset"))
    app, manager = _app(first, first_review)
    sid = "shared_normal_replace"
    with app.test_client() as http:
        old_ticket = _upload(http, "orders-v1.csv")
        first.tickets = {"orders": old_ticket}
        events = _events(http.post("/api/chat", json={"session_id": sid, "message": _COUNT_PROMPT, "uploads": [old_ticket]}))
        loop, old_saved, old_answer = _answer(http, manager, sid, events)
        old_ref = deepcopy(old_saved["answer_ref"])
        old_raw = (cfg.sessions_resolved / sid / old_ref["path"]).read_bytes()
        before_owner = deepcopy(next(r for r in loop.context.analysis_state.answer_requirements
                                     if r["id"] == loop.context.analysis_state.active_business_requirement_id))
        inventory=loop.context.workspace._bound_upload_inventory()
        assert inventory.get('orders') is True,{'inventory':inventory,
            'identity':loop.context.workspace._publication_data_identity('orders')}
        current = "同一orders业务改用本次附件；必要范围不变，重新给出记录数和amount均值，保留旧答案。"
        ticket = _upload(http, "orders-v2.csv")
        actions = [("reload_data", {"source": ticket["filename"], "name": "orders"}),
                   ("replace_current_analysis_source", {"data": "orders", "replacement": "orders"}),
                   ("describe_dataset", _COUNT_ARGS)]
        main = _Main(actions, _COUNT_FILTERS)
        # The same-alias replacement contract requires reload and replace in
        # the same proposal; the measurement follows the verified new version.
        main.batch_actions = True
        main.coalesce_tools = {"reload_data", "replace_current_analysis_source", "describe_dataset"}
        reviewer = _Reviewer(current, _count_checks(20), ("tool_search", "reload_data", "replace_current_analysis_source", "describe_dataset"), prior_texts=(_COUNT_PROMPT,))
        loop.client, loop.auxiliary_llm_client = main, reviewer
        changed = _events(http.post("/api/chat", json={"session_id": sid, "message": current, "uploads": [ticket]}))
        loop, saved, answer = _answer(http, manager, sid, changed)
    assert all(o["status"] == "answered" for o in answer["requirement_outcomes"])
    assert read_answer(sid, old_ref) == old_answer
    assert (cfg.sessions_resolved / sid / old_ref["path"]).read_bytes() == old_raw
    owner = next(r for r in loop.context.analysis_state.answer_requirements if r["id"] == before_owner["id"])
    assert owner["source_data_identities"]["orders"] != before_owner["source_data_identities"]["orders"]
    assert owner.get("necessary_deliveries") == before_owner.get("necessary_deliveries")
    assert not confirmation_runtime.confirmation_service(loop)._store(sid).load_records()
    originals = _receipt_originals(loop, cfg, {"orders": ticket}, actions[1:])
    changed_source = next(row for row in originals["originals"]
                          if row["receipt"]["tool_name"] == "replace_current_analysis_source")
    assert changed_source["change"]["old_identity"] == before_owner["source_data_identities"]["orders"]
    assert changed_source["change"]["new_identity"] == originals["identities"]["orders"]
    source20_saved,source20_answer=deepcopy(saved),deepcopy(answer)
    source20_raw=(cfg.sessions_resolved/sid/saved['answer_ref']['path']).read_bytes()
    window_prompt='把amount均值改为只看2026-09-07至2026-09-12最后6天；不再要求全表记录数，保留其余原义务与历史答案。'
    filter_args={'name':'orders','operation':'filter',
        'condition':"day >= '2026-09-07' and day <= '2026-09-12'",'save_as':'orders_last6'}
    describe_window={'name':'orders_last6','record_count':True,'sum_columns':['amount']}
    # The original narrowing is locally verifiable and does not consume the
    # one C14; the card then confirms the named window change, and the
    # dependent measurement uses the remaining authorization.
    window_actions=[('withdraw_current_analysis',{'scope':{'datasets':['orders'],'quantity':'rows'}}),
        ('ask_user_question',{}),('transform_data',filter_args),('describe_dataset',describe_window)]
    window_main=_AmendMain(window_actions,[
        {'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'mean','metric':'amount',
         'parameters':deepcopy(_AFTER_WINDOW['parameters'])},
        {'kind':'effect','action':'withdraw_current_analysis'}])
    window_main.batch_actions = True
    window_main.coalesce_tools = {'withdraw_current_analysis', 'transform_data', 'describe_dataset'}
    window_review=_WindowReviewer(window_prompt,[_claim('amount均值','orders','mean',30,metric='amount')],
        ('tool_search','withdraw_current_analysis','ask_user_question','transform_data','describe_dataset'),
        prior_texts=(_COUNT_PROMPT,current))
    loop.client,loop.auxiliary_llm_client=window_main,window_review
    with app.test_client() as http:
        suspended=_events(http.post('/api/chat',json={'session_id':sid,'message':window_prompt}))
        ends=[v for n,v in suspended if n=='turn_end']
        assert len(ends)==1 and ends[0]['status']=='suspended',suspended
        records=confirmation_runtime.confirmation_service(loop)._store(sid).read_only().records
        assert len(records)==1,'Initial/source-only turns add no card; current delta has exactly one card'
        card=confirmation_runtime.confirmation_service(loop).checkpoint(sid)
        assert card.source=='host_necessary_scope_amendment.v1'
        assert card.resolution_action=='record_confirmation_answer' and '非历史完整确认' in card.question
        assert card.resolution_params['necessary_scope_amendment']['amendments'][0]['after'][0]['scope']==_AFTER_WINDOW
        assert not window_review.audit_requests
        assert not any(r['tool_name']=='transform_data' and r['arguments']==filter_args
                       for r in loop.context.analysis_state.tool_receipts)
        changed_window=_events(http.post('/api/chat/resume',json={'session_id':sid,'confirmation_id':card.confirmation_id,
            'user_response':'confirm_amendment','expected_version':card.version,'idempotency_key':'actual_last6_choice'}))
        loop,saved,answer=_answer(http,manager,sid,changed_window)
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    from data_agent.agent.request_requirements import load_confirmed_scope_requirements
    from data_agent.session.history import load_canonical_history
    effective=load_confirmed_scope_requirements(loop.context.analysis_state,load_canonical_history(sid))
    root=next(r for r in effective if r['id']==before_owner['id'])
    assert root['original_text']==_COUNT_PROMPT and not root.get('confirmed_necessary_scope')
    assert any(c['operation']=='withdraw' and c['scope']=={'datasets':['orders'],'quantity':'rows'} for c in root['business_changes'])
    selected_claims={c['id']:c for c in answer['source_snapshot']['claims']}
    displayed=[selected_claims[p['ref']] for p in answer['render_trace'] if p['kind']=='claim' and p['disposition']=='accepted']
    assert len(displayed)==1 and displayed[0]['value']==30
    host_scope=displayed[0]['target']['source_scope']
    assert host_scope['source_dataset']=='orders' and host_scope['child_dataset']=='orders_last6'
    assert host_scope['parameters']==_AFTER_WINDOW['parameters']
    from data_agent.agent.context import use_agent_context
    with use_agent_context(loop.context):
        assert host_scope['source_data_identity']==loop.context.workspace._publication_data_identity('orders')
        assert host_scope['child_data_identity']==loop.context.workspace._publication_data_identity('orders_last6')
    actual_producer=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==host_scope['producer_receipt_id'])
    assert actual_producer['tool_name']=='transform_data' and actual_producer['arguments']==filter_args
    assert host_scope['producer_detail_ref']==actual_producer['detail_ref']
    assert host_scope['producer_result_sha256']==actual_producer['structured_result_sha256']
    assert displayed[0]['target']['dataset']=='orders'
    assert displayed[0]['target']['business_product']['parameters']==_AFTER_WINDOW['parameters']
    assert not any(c['target'].get('statistic')=='rows' for c in displayed)
    window_originals=_receipt_originals(loop,cfg,{},[window_actions[0],window_actions[2],window_actions[3]])
    from data_agent.session.workspace import _read_persisted_snapshot
    child_info,child_frame=_read_persisted_snapshot(sid,'orders_last6',sessions_root=cfg.sessions_resolved)
    expected_rows=list(csv.DictReader(io.StringIO(_raw('orders-v2.csv').decode())))[6:]
    actual_rows=child_frame.to_dict('records')
    assert len(actual_rows)==len(expected_rows)==6 and list(child_frame.columns)==['day','amount']
    for actual,expected in zip(actual_rows,expected_rows):
        assert str(actual['day'])[:10]==expected['day'] and Decimal(str(actual['amount']))==Decimal(expected['amount'])==30
    assert read_answer(sid,old_ref)==old_answer and read_answer(sid,source20_saved['answer_ref'])==source20_answer
    assert (cfg.sessions_resolved/sid/old_ref['path']).read_bytes()==old_raw
    assert (cfg.sessions_resolved/sid/source20_saved['answer_ref']['path']).read_bytes()==source20_raw
    before_rewrite=deepcopy(loop.context.analysis_state.tool_receipts)
    rewrite_prompt='面向管理者用简明表达改写，保留当前amount均值、已确认范围与限制，不恢复记录数义务。'
    rewrite=_ExactRewriteMain(answer['content_sha256'])
    rewrite_review=_WindowRewriteReviewer(rewrite_prompt,
        [_claim('amount均值','orders','mean',30,metric='amount', parameters=_AFTER_WINDOW['parameters'])],('submit_answer',),
        prior_texts=(_COUNT_PROMPT,current,window_prompt),baseline=answer['body'],
        baseline_id=answer['answer_id'],window_prompt=window_prompt,texts=[_ExactRewriteMain.rewrite_text])
    loop.client,loop.auxiliary_llm_client=rewrite,rewrite_review
    with app.test_client() as http:
        rewritten_events=_events(http.post('/api/chat',json={'session_id':sid,'message':rewrite_prompt}))
        loop,rewritten_saved,rewritten=_answer(http,manager,sid,rewritten_events)
    assert all(o['status']=='answered' for o in rewritten['requirement_outcomes'])
    assert loop.context.analysis_state.tool_receipts==before_rewrite
    assert len(rewrite_review.authorization_requests) == len(rewrite_review.audit_requests) == 1
    assert len(rewrite.public_views)==1 and bool(rewrite.public_views[0]['answer_materials'])
    assert rewrite.rewrite_text in rewritten['body'] and rewrite.rewrite_text not in answer['body']
    displayed_ids = {p['ref'] for p in rewritten['render_trace']
                     if p['kind'] == 'claim' and p['disposition'] == 'accepted'}
    assert displayed_ids == {displayed[0]['id']}
    assert rewritten['source_snapshot']['confirmation_refs'] == answer['source_snapshot']['confirmation_refs']
    rewritten_requests = {t['part_id']: t for t in rewritten['render_trace'] if t['kind'] == 'request'}
    for original in (t for t in answer['render_trace'] if t['kind'] == 'request'):
        retained = rewritten_requests[original['part_id']]
        assert retained['disposition'] == 'accepted' and retained['semantic_reviewed'] is False
        assert {c['kind']: (c['source'], c['outcome'], c['support_refs']) for c in retained['obligation_checks']} == {
            c['kind']: (c['source'], c['outcome'], c['support_refs']) for c in original['obligation_checks']}
    assert read_answer(sid,saved['answer_ref'])==answer and read_answer(sid,old_ref)==old_answer
    assert read_answer(sid,source20_saved['answer_ref'])==source20_answer
    assert (cfg.sessions_resolved/sid/old_ref['path']).read_bytes()==old_raw
    assert (cfg.sessions_resolved/sid/source20_saved['answer_ref']['path']).read_bytes()==source20_raw
    assert len(confirmation_runtime.confirmation_service(loop)._store(sid).read_only().records)==1
    _write(tmp_path,'source-window-replacement',initial=old_answer,source20=source20_answer,current=answer,
        source_events=changed,window_suspended=suspended,window_events=changed_window,
        before_owner=before_owner,owner=owner,calls=[_calls(first,first_review,pre=1),_calls(main,reviewer),
            _calls(window_main,window_review),_calls(rewrite,rewrite_review)],originals=originals,
        window_originals=window_originals,child_identity=child_info['data_identity'],rewritten=rewritten,
        rewritten_events=rewritten_events,cold=_cold_refresh_answer(cfg,sid,rewritten_saved,rewritten),
        named_window_change='Actual public original reference; one current real card; original rows withdrawn; exact last6mean30')


@pytest.mark.parametrize(('prompt','scope','authorized_scope'), [
    ('请不要撤回 orders 的记录数，保留本业务原有义务。', {'datasets':['orders'],'quantity':'rows'},None),
    ('请撤回 orders 的记录数。', {'datasets':['other'],'quantity':'rows'},{'datasets':['orders'],'quantity':'rows'}),
    ('请撤回 orders 的 amount 合计。', {'datasets':['orders'],'metrics':['cost'],'quantity':'sum'},
        {'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}),
    ('不再要求全表记录数。', {'datasets':['orders'],'quantity':'rows',
                             'parameters':{'start_date':'2026-09-07','end_date':'2026-09-12'}},
        {'datasets':['orders'],'quantity':'rows'}),
    ('请撤回 orders 的记录数，不要撤回 orders 的记录数。', {'datasets':['orders'],'quantity':'rows'},None),
], ids=['preserve','wrong-source','wrong-metric','wrong-window','conflict'])
def test_withdrawal_requires_current_original_scope(engine, prompt, scope, authorized_scope):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_n2_publication_simplification import ReceiptAuthor
    from tests.test_n2_request_delivery import RemainingReview

    main = _Main([('start_analysis', {'datasets':['orders']}), ('describe_dataset', _COUNT_ARGS)], _COUNT_FILTERS)
    review = _Reviewer(_COUNT_PROMPT, _count_checks(15), ('tool_search','load_data','start_analysis','describe_dataset'))
    app, manager = _app(main, review)
    session_id = 'shared_wrong_withdrawal_scope'
    with app.test_client() as http:
        ticket = _upload(http, 'orders-v1.csv')
        main.tickets = {'orders':ticket}
        events = _events(http.post('/api/chat', json={
            'session_id':session_id, 'message':_COUNT_PROMPT, 'uploads':[ticket],
        }))
        loop, saved, answer = _answer(http, manager, session_id, events)
        state = loop.context.analysis_state
        owner_id = state.active_business_requirement_id
        before = deepcopy(next(r for r in state.answer_requirements if r['id'] == owner_id))
        denied = ReceiptAuthor([('withdraw_current_analysis', {'scope':scope})], lambda row:False, authorization_permissions='all')
        reviewer = RemainingReview(originals=[_COUNT_PROMPT,prompt], authorization_permissions='all')
        reviewer.authorization_permissions = () if authorized_scope is None else ('withdraw_current_analysis',)
        if authorized_scope is not None:
            reviewer.authorization_scope={'decision':'allow','businesses':[owner_id],
                'sources':[{'source_ref':'orders','operations':['business_change'],'fields':None,'row_scope':None,'allow_derived':False}],
                'operations':['business_change'],'method_limits':[{'operation':'business_change','methods':['withdraw_current_analysis']}],
                'parameter_limits':[{'tool':'withdraw_current_analysis','parameter':'scope','values':[authorized_scope]}],
                'files':[],'answer_refs':[],'output_limits':[]}
        loop.client, loop.auxiliary_llm_client = denied, reviewer
        _events(http.post('/api/chat', json={'session_id':session_id, 'message':prompt}))
    assert not any(r['tool_name'] == 'withdraw_current_analysis' for r in state.tool_receipts)
    assert next(r for r in state.answer_requirements if r['id'] == owner_id) == before
    assert len(reviewer.authorization_requests)==1
    assert any(action['name'] == 'withdraw_current_analysis' for request in reviewer.authorization_requests
               for action in request['proposed_actions'].values())
    assert read_answer(session_id, saved['answer_ref']) == answer


@pytest.mark.parametrize('compacted', [False,True])
def test_normal_rewind_resend_preserves_scope_and_same_answer_chain(engine, tmp_path, compacted):
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_canonical_history
    _, cfg = engine
    first = _Main([('start_analysis',{'datasets':['orders']}),
                   ('describe_dataset',_COUNT_ARGS)], _COUNT_FILTERS)
    first_review = _Reviewer(_COUNT_PROMPT, _count_checks(15),
        ('tool_search','load_data','start_analysis','describe_dataset'))
    if compacted:
        repeated_limit = ('记录仅反映当前读取范围，尚未进行业务实体去重；已保存答复保留相同来源、方法和限制。\n\n' * 64).rstrip()
        first.terminal_content = [{'purpose':'limitation','text':repeated_limit}]
        first_review.texts = (repeated_limit,)
    app, manager = _app(first, first_review)
    sid = 'shared_normal_rewind_resend_' + str(compacted)
    with app.test_client() as http:
        ticket = _upload(http, 'orders-v1.csv')
        first.tickets = {'orders':ticket}
        events = _events(http.post('/api/chat', json={
            'session_id':sid,'message':_COUNT_PROMPT,'uploads':[ticket]}))
        loop, kept, kept_answer = _answer(http, manager, sid, events)
        owner = deepcopy(next(r for r in loop.context.analysis_state.answer_requirements
                              if r['id']==loop.context.analysis_state.active_business_requirement_id))
        kept_path = cfg.sessions_resolved / sid / kept['answer_ref']['path']
        kept_bytes = kept_path.read_bytes()
        continued = '继续原orders业务。'
        continuation = _Main([('continue_analysis',{'task_id':owner['id']})],
                              [{'kind':'effect','action':'continue_analysis'}])
        continue_review = _NativeProductModel('',None,None,{},[], review_original=continued, authorization_permissions='all')
        continue_review.review_originals.add(_COUNT_PROMPT)
        loop.client, loop.auxiliary_llm_client = continuation, continue_review
        events = _events(http.post('/api/chat', json={'session_id':sid,'message':continued}))
        loop, removed, removed_answer = _answer(http, manager, sid, events)
        assert len(continue_review.authorization_requests)==len(continue_review.audit_requests)==1
        source = next(m['request_id'] for m in load_canonical_history(sid).messages
                      if m.get('role')=='user' and m.get('content')==continued)
        removed_root = next(r['id'] for r in loop.context.analysis_state.answer_requirements
                            if r.get('source_message_ref')==source)
        removed_path = cfg.sessions_resolved / sid / removed['answer_ref']['path']
        removed_bytes = removed_path.read_bytes()
        event_paths = list((cfg.sessions_resolved / sid / 'confirmations').glob('*.jsonl'))
        confirmation_originals = {path:path.read_bytes() for path in event_paths}
        transcript_originals = {}
        if compacted:
            from data_agent.agent.compact import compact_history
            from data_agent.session.history import save_session
            snapshot = load_canonical_history(sid)
            shorter = compact_history(sid,loop.client,loop.messages,loop._compact_state,token_threshold=0)
            assert len(shorter)<len(loop.messages) and any(m.get('canonical_transcript') for m in shorter)
            save_session(shorter,sid,merge_protect=False,
                expected_history_revision=snapshot.revision,expected_history_sha256=snapshot.sha256)
            loop.messages = shorter
            loop._last_jsonl_idx = len(shorter)
            transcript_originals = {path:path.read_bytes() for path in
                                    (cfg.sessions_resolved / sid / 'transcripts').glob('*.jsonl')}
            assert transcript_originals
            assert len(http.get(f'/api/sessions/{sid}/rewind-info').json['rounds'])==2
        response = http.post(f'/api/sessions/{sid}/rewind', json={'round':2})
        assert response.status_code==200 and response.json['user_message']==continued, response.json
        assert http.get(f'/api/sessions/{sid}/run-state').json['status']=='idle'
        refreshed = http.get(f'/api/sessions/{sid}').json
        assert [m['answer_ref']['answer_id'] for m in refreshed['messages'] if m.get('answer_ref')]==[kept_answer['answer_id']]
        cold = load_analysis_state(sid)
        assert removed_root not in {r['id'] for r in cold.answer_requirements}
        assert all(r.get('request_requirement_id')!=removed_root for r in cold.tool_receipts)
        restored = next(r for r in cold.answer_requirements if r['id']==owner['id'])
        assert restored['source_data_identities']==owner['source_data_identities']
        assert restored.get('business_scope')==owner.get('business_scope') and not restored.get('continuation_refs')
        assert [ref['answer_id'] for ref in cold.accepted_answers]==[kept_answer['answer_id']]
        assert kept_path.read_bytes()==kept_bytes and removed_path.read_bytes()==removed_bytes
        assert all(path.read_bytes()==raw for path,raw in confirmation_originals.items())
        assert all(path.read_bytes()==raw for path,raw in transcript_originals.items())
        # A distinct original obtains its own front decision and actual result.
        original = '计算orders的记录数和amount均值，只用当前原表。'
        main = _Main([('describe_dataset',_COUNT_ARGS)], _COUNT_FILTERS)
        reviewer = _Reviewer(original, _count_checks(15), ('tool_search','describe_dataset'),
                             prior_texts=(_COUNT_PROMPT,))
        loop.client, loop.auxiliary_llm_client = main, reviewer
        events = _events(http.post('/api/chat', json={'session_id':sid,'message':original}))
        loop, saved, answer = _answer(http, manager, sid, events)
        assert len(reviewer.authorization_requests)==len(reviewer.audit_requests)==1
        assert answer['source_snapshot']['requirements'][0]['source_request']==original
        final = load_analysis_state(sid)
        assert {ref['answer_id'] for ref in final.accepted_answers}=={kept_answer['answer_id'],answer['answer_id']}
        assert removed_answer['answer_id'] not in json.dumps(refreshed,ensure_ascii=False)
    cold_kept = _cold_refresh_answer(cfg, sid, kept, kept_answer)
    cold_new = _cold_refresh_answer(cfg, sid, saved, answer)
    assert all(m.get('answer_id')!=removed_answer['answer_id'] for m in cold_new['refresh']['messages'])
    assert kept_path.read_bytes()==kept_bytes and removed_path.read_bytes()==removed_bytes
    _write(tmp_path,'normal-rewind-resend',first=kept_answer,removed=removed_answer,
        final=answer,cold_kept=cold_kept,cold_new=cold_new,Provider=0)


def test_rewind_same_name_source_change_keeps_actual_data_and_retires_unrestorable_scope(engine, tmp_path):
    from data_agent.agent.analysis_state import load_analysis_state
    from tests.support.publication_inputs import read_original_frame
    _, cfg = engine
    first = _Main([('start_analysis',{'datasets':['orders']}),
                   ('describe_dataset',_COUNT_ARGS)],_COUNT_FILTERS)
    review = _Reviewer(_COUNT_PROMPT,_count_checks(15),
                       ('tool_search','load_data','start_analysis','describe_dataset'))
    app, manager = _app(first,review)
    sid = 'shared_rewind_same_name_source'
    with app.test_client() as http:
        first.tickets = {'orders':_upload(http,'orders-v1.csv')}
        events = _events(http.post('/api/chat',json={'session_id':sid,'message':_COUNT_PROMPT,
                                                    'uploads':[first.tickets['orders']]}))
        loop, kept, kept_answer = _answer(http,manager,sid,events)
        owner_id = loop.context.analysis_state.active_business_requirement_id
        original_identity = deepcopy(next(r for r in loop.context.analysis_state.answer_requirements
                                          if r['id']==owner_id)['source_data_identities']['orders'])
        kept_path = cfg.sessions_resolved / sid / kept['answer_ref']['path']
        kept_bytes = kept_path.read_bytes()
        current = '同一orders业务改用本次附件；必要范围不变，重新给出记录数和amount均值，保留旧答案。'
        ticket = _upload(http,'orders-v2.csv')
        actions = [('reload_data',{'source':ticket['filename'],'name':'orders'}),
                   ('replace_current_analysis_source',{'data':'orders','replacement':'orders'}),
                   ('describe_dataset',_COUNT_ARGS)]
        main = _Main(actions,_COUNT_FILTERS)
        main.batch_actions = True
        main.coalesce_tools = {'reload_data','replace_current_analysis_source','describe_dataset'}
        reviewer = _Reviewer(current,_count_checks(20),
            ('tool_search','reload_data','replace_current_analysis_source','describe_dataset'),prior_texts=(_COUNT_PROMPT,))
        loop.client,loop.auxiliary_llm_client = main,reviewer
        events = _events(http.post('/api/chat',json={'session_id':sid,'message':current,'uploads':[ticket]}))
        loop, removed, removed_answer = _answer(http,manager,sid,events)
        actual_identity = deepcopy(loop.context.workspace._publication_data_identity('orders'))
        assert actual_identity!=original_identity and read_original_frame(loop,'orders').amount.mean()==20
        response = http.post(f'/api/sessions/{sid}/rewind',json={'round':2})
        assert response.status_code==200,response.json
        cold = load_analysis_state(sid)
        restored = next(r for r in cold.answer_requirements if r['id']==owner_id)
        assert restored['source_data_identities']['orders']==original_identity
        assert restored['lifecycle_status']=='retired' and restored['retired_by']['reason']=='rewind_source_unavailable'
        assert not cold.active_business_requirement_id
        assert loop.context.workspace._publication_data_identity('orders')==actual_identity
        assert read_original_frame(loop,'orders').amount.mean()==20 and kept_path.read_bytes()==kept_bytes
        assert [ref['answer_id'] for ref in cold.accepted_answers]==[kept_answer['answer_id']]
        refreshed = http.get(f'/api/sessions/{sid}').json
        assert [m['content'] for m in refreshed['messages'] if m.get('answer_ref')]==[kept_answer['body']]
        assert removed_answer['answer_id'] not in json.dumps(refreshed,ensure_ascii=False)
        original = '独立计算orders当前原表的记录数和amount均值。'
        main = _Main([('describe_dataset',_COUNT_ARGS)],_COUNT_FILTERS)
        reviewer = _Reviewer(original,_count_checks(20),('tool_search','describe_dataset'),prior_texts=(_COUNT_PROMPT,))
        loop.client,loop.auxiliary_llm_client = main,reviewer
        events = _events(http.post('/api/chat',json={'session_id':sid,'message':original}))
        loop, saved, answer = _answer(http,manager,sid,events)
        assert len(reviewer.authorization_requests)==len(reviewer.audit_requests)==1
    cold_result = _cold_refresh_answer(cfg,sid,saved,answer)
    assert any(m.get('answer_ref')==kept['answer_ref'] and m['content']==kept_answer['body']
               for m in cold_result['refresh']['messages'])
    assert kept_path.read_bytes()==kept_bytes
    _write(tmp_path,'rewind-same-name-source',old_identity=original_identity,actual_identity=actual_identity,
        kept=kept_answer,removed=removed_answer,final=answer,cold=cold_result,Provider=0)


@pytest.mark.parametrize('verb',['展示','报告','交付'])
def test_normal_allowed_sum_preserves_original_disclosure_limit_through_review_and_cold_answer(engine,tmp_path,verb):
    # The HTTP manager resumes an existing session only from its saved history.
    # Preserve this independent input before its first normal HTTP request.
    engine[0]._auto_save()
    original=f'读取orders，计算orders的amount合计，不要{verb}orders的原始明细。'
    main=_Main([('preview_data',{'name':'orders','n':12}),
        ('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})],
        [{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'sum','metric':'amount'}])
    limits=[{'source_ref':'orders','fields':None,'row_scope':None,'granularities':['aggregate']}]
    reviewer=_Reviewer(original,[_claim('amount合计','orders','sum',180,metric='amount')],
        ('tool_search','preview_data','describe_dataset'),output_limits=limits)
    app,manager=_app(main,reviewer)
    sid=engine[0].session_id
    with app.test_client() as http:
        events=_events(http.post('/api/chat',json={'session_id':sid,'message':original}))
        loop,saved,answer=_answer(http,manager,sid,events)
        assert len(reviewer.authorization_requests)==len(reviewer.audit_requests)==1
        assert answer['source_snapshot']['requirements'][0]['source_request']==original
        assert any(part.get('kind')=='request' and part.get('text')==original
                   for part in reviewer.audit_requests[0]['parts'].values())
        assert any(c['value']==180 and c.get('target',{}).get('statistic')=='sum' for c in answer['source_snapshot']['claims'])
        from data_agent.agent.publication.facts import load_receipt_result
        from data_agent.agent.context import use_agent_context
        preview,=[row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='preview_data']
        with use_agent_context(loop.context):
            result=load_receipt_result(session_id=sid,receipt_id=preview['id'])[2]
        assert result['rows']==12 and [row['amount'] for row in result['data']]==[10]*6+[20]*6
        assert reviewer.audit_requests[0]['current_disclosure']['output_limits']==limits
        from tests.support.component_drafts import model_product_slots
        assert main.public_views and not any(row['kind']=='claim' and row.get('target',{}).get('tool')=='preview_data'
            for row in model_product_slots(main.public_views[-1]).values())
        # No selected native preview table can disclose individual records.
        accepted_tables={row['ref'] for row in answer['render_trace'] if row.get('kind')=='claim' and row.get('disposition')=='accepted'}
        assert not any(table['id'] in accepted_tables and table.get('target',{}).get('tool')=='preview_data'
                       for table in answer['source_snapshot']['claims'])
    cold=_cold_refresh_answer(engine[1],sid,saved,answer)
    _write(tmp_path,'output-limit-'+verb,answer=answer,cold=cold,Provider=0)


from tests.support.execution_authorization import business_scope as scope
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import AppClient, declare_review_original
from tests.test_trusted_publication_semantics import engine as core_engine

@pytest.mark.parametrize('restriction', ['aggregate_only', 'field_subset'])
def test_current_result_cards_share_saved_disclosure_scope_without_hiding_computation(core_engine, tmp_path, restriction, monkeypatch):
    import hashlib
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.session.history import load_session
    from tests.test_native_business_contracts import PublicModel
    from tests.test_n2_multiturn_context import fixed_client
    loop, cfg = core_engine
    persist_original_data(loop, 'private_orders', pd.DataFrame({'person': ['Alice', 'Bob', 'Carol'], 'amount': [40, 50, 60]}))
    original = 'Compute the sum of amount. Keep person values private; the individual record table is not requested.'
    actions = [('preview_data', {'name': 'private_orders', 'n': 3}), ('describe_dataset', {'name': 'private_orders', 'record_count': False, 'sum_columns': ['amount']})]
    author = PublicModel(actions, batch_actions=False, product_filters=[{'kind': 'claim', 'tool': 'describe_dataset', 'dataset': 'private_orders', 'statistic': 'sum', 'metric': 'amount'}], authorization_permissions='all')
    author.content = original
    author.review_originals.add(original)
    allowed = scope(datasets=('private_orders',), operations=('inspection',))
    allowed['output_limits'] = [{'source_ref': 'private_orders', 'fields': None if restriction == 'aggregate_only' else ['amount'], 'row_scope': None, 'granularities': ['aggregate'] if restriction == 'aggregate_only' else ['aggregate', 'records', 'metadata']}]
    author.authorization_scope = allowed
    sdk = []
    loop.client = loop.auxiliary_llm_client = fixed_client(author, sdk)
    declare_review_original(loop, original=original)
    events = list(loop.stream_turn(original))
    assert not [event for event in events if event['type'] in {'error', 'suspended'}], events
    assert all((secret not in json.dumps(events, ensure_ascii=False) for secret in ('Alice', 'Bob', 'Carol')))
    state = loop.context.analysis_state
    preview, = [receipt for receipt in state.tool_receipts if receipt['tool_name'] == 'preview_data']
    computed, = [receipt for receipt in state.tool_receipts if receipt['tool_name'] == 'describe_dataset']
    with use_agent_context(loop.context):
        raw = load_receipt_result(session_id=loop.session_id, receipt_id=preview['id'])[2]
        raw_claims, _ = read_products(state, preview)
        public_claims, _, _ = read_products(state, preview, for_display=True)
    assert raw['data'] == [{'person': 'Alice', 'amount': 40}, {'person': 'Bob', 'amount': 50}, {'person': 'Carol', 'amount': 60}]
    assert raw_claims and (not public_claims)
    assert any((claim['value'] == 150 and claim['target'].get('statistic') == 'sum' for claim in read_products(state, computed)[0]))
    reference = deepcopy(state.accepted_answers[-1])
    answer = read_answer(loop.session_id, reference)
    root = next((req for req in state.answer_requirements if req.get('request_root') and req['original_text'] == original))
    private_path = cfg.sessions_resolved / loop.session_id / preview['detail_ref']['path']
    raw_sha = hashlib.sha256(private_path.read_bytes()).hexdigest()
    with use_agent_context(loop.context):
        warm = build_view(answer,'turn')[0]
    cold = load_analysis_state(loop.session_id)

    def cold_read():
        current = next((req for req in cold.answer_requirements if req['id'] == root['id']))
        return (build_view(read_answer(loop.session_id,reference),'turn')[0], read_products(cold, preview, for_display=True))
    cold_view, (cold_claims, _, _) = Context().run(cold_read)
    assert not cold_claims
    for view in (warm, cold_view):
        assert all((secret not in json.dumps(view, ensure_ascii=False) for secret in ('Alice', 'Bob', 'Carol')))
    assert '150' in answer['body'] and all((secret not in answer['body'] for secret in ('Alice', 'Bob', 'Carol')))
    saved = load_session(loop.session_id)
    from data_agent.session.public_messages import public_messages
    refreshed = public_messages(saved['messages'], loop.session_id)
    assert all((secret not in json.dumps(refreshed, ensure_ascii=False) for secret in ('Alice', 'Bob', 'Carol')))
    assert any((secret in json.dumps(saved['messages'], ensure_ascii=False) for secret in ('Alice', 'Bob', 'Carol')))
    reply = next((message for message in saved['messages'] if message.get('answer_ref') == reference))
    selected={row['ref'] for row in answer['render_trace']
              if row['kind']=='claim' and row['disposition']=='accepted'}
    total,=[claim for claim in answer['source_snapshot']['claims'] if claim['id'] in selected
            and claim['target'].get('statistic')=='sum' and claim['value']==150]
    assert {basis['receipt_id'] for basis in total['basis_refs']}=={computed['id']}
    private_ids={claim['id'] for claim in raw_claims}
    for view in (warm,cold_view):
        shown={claim['id'] for claim in view['claims']}
        assert total['id'] in shown and not private_ids.intersection(shown)
        assert preview['structured_result_sha256'] not in json.dumps(view)
    assert read_answer(loop.session_id, reference) == answer
    from data_agent.session.public_messages import public_artifacts
    from data_agent.agent.publication.answer_source import source_page
    from data_agent.web.app import create_app
    root = cfg.sessions_resolved / loop.session_id
    original_answer = root / reference['path']
    private_answer = original_answer.read_bytes()
    assert any((secret in private_answer.decode('utf-8') for secret in ('Alice', 'Bob', 'Carol')))
    assert 'source_snapshot' in json.loads(private_answer)
    public_reference = 'sessions/' + loop.session_id + '/' + reference['path']
    for artifacts in (public_artifacts(loop.session_id, context=loop.context), Context().run(lambda: public_artifacts(loop.session_id))):
        assert not any((row.get('type') == 'accepted_answer' or row.get('path') == public_reference for row in artifacts))
        assert all((secret not in json.dumps(artifacts, ensure_ascii=False) for secret in ('Alice', 'Bob', 'Carol')))
    pages = []
    offset = 0
    while True:
        page = source_page(loop.context, reference['path'], expected_sha256=reference['sha256'], source_answer=reference['answer_id'], scope='turn', offset=offset, max_chars=2000, limit=None)
        pages.append(page)
        if page['next_offset'] is None:
            break
        offset = page['next_offset']
    view_text = ''.join((page['content'] for page in pages))
    public_view = json.loads(view_text)
    assert public_view['body'] == answer['body'] and all((secret not in view_text for secret in ('Alice', 'Bob', 'Carol')))
    assert all((page['sha256'] == reference['sha256'].removeprefix('sha256:') for page in pages))
    assert pages[0]['view_sha256'] == 'sha256:' + hashlib.sha256(view_text.encode()).hexdigest()
    assert pages[0]['view_sha256'] != reference['sha256']
    from data_agent.agent.compact import write_transcript
    transcript = write_transcript(loop.session_id, saved['messages'])
    private_originals = [original_answer, private_path, transcript]
    private_bytes = {path: path.read_bytes() for path in private_originals}
    assert all((any((secret in raw.decode('utf-8') for secret in ('Alice', 'Bob', 'Carol'))) for raw in private_bytes.values()))
    manifest = root / 'artifacts.json'
    manifest_raw = manifest.read_bytes()
    records = json.loads(manifest_raw)
    with create_app().test_client() as http:
        for url in ('/api/artifacts/' + loop.session_id, '/api/sessions/' + loop.session_id + '/artifacts-list'):
            response = http.get(url)
            assert response.status_code == 200 and (not any((row.get('type') == 'accepted_answer' for row in response.get_json())))
            assert all((secret not in response.get_data(as_text=True) for secret in ('Alice', 'Bob', 'Carol')))
        import os
        for private_original in private_originals:
            exact = 'sessions/' + loop.session_id + '/' + private_original.relative_to(root).as_posix()
            aliases = [exact, 'sessions/' + loop.session_id + '/analyses/../' + private_original.relative_to(root).as_posix()]
            if os.name == 'nt':
                aliases.append(exact.upper())
            for alias in aliases:
                response = http.get('/api/files/' + alias)
                assert response.status_code == 403 and all((secret not in response.get_data(as_text=True) for secret in ('Alice', 'Bob', 'Carol')))
        from data_agent.session.history import register_artifact
        try:
            for private_original in (private_path, transcript):
                exact = 'sessions/' + loop.session_id + '/' + private_original.relative_to(root).as_posix()
                register_artifact(loop.session_id, exact, 'legacy_analysis_detail', 'Alice Bob Carol')
                assert http.get('/api/files/' + exact).status_code == 403
            for catalog in (public_artifacts(loop.session_id, context=loop.context), Context().run(lambda: public_artifacts(loop.session_id))):
                assert all((row.get('type') != 'legacy_analysis_detail' for row in catalog))
                assert all((secret not in json.dumps(catalog, ensure_ascii=False) for secret in ('Alice', 'Bob', 'Carol')))
        finally:
            manifest.write_bytes(manifest_raw)
        try:
            manifest.write_text(json.dumps([row for row in records if row.get('path') != public_reference]), encoding='utf-8')
            assert http.get('/api/files/' + public_reference).status_code == 403
            assert read_answer(loop.session_id, reference) == answer
        finally:
            manifest.write_bytes(manifest_raw)
    import io
    import data_agent.agent.repl as repl
    from rich.console import Console
    output = io.StringIO()
    monkeypatch.setattr(repl, 'console', Console(file=output, width=350, color_system=None))
    monkeypatch.setattr(repl, 'AgentLoop', lambda **kwargs: loop)
    monkeypatch.setattr(repl, 'list_sessions', lambda: [])
    commands = iter(['/artifacts', 'exit'])
    monkeypatch.setattr(repl, '_repl_input', lambda *args, **kwargs: next(commands))
    repl.run_repl()
    listing = output.getvalue()
    assert original_answer.name not in listing and all((secret not in listing for secret in ('Alice', 'Bob', 'Carol')))
    assert original_answer.read_bytes() == private_answer and manifest.read_bytes() == manifest_raw
    assert all((path.read_bytes() == raw for path, raw in private_bytes.items()))
    assert hashlib.sha256(private_path.read_bytes()).hexdigest() == raw_sha
    assert sum((request['purpose'] == 'execution_authorization' for request in sdk)) == 1
    c14 = next((request for request in sdk if request['purpose'] == 'execution_authorization'))
    assert [row['name'] for row in json.loads(c14['messages'][-1]['content'])['proposed_actions'].values()] == ['preview_data']
    (tmp_path / 'disclosure-originals.json').write_text(json.dumps({'sdk': sdk, 'answer': answer, 'warm': warm, 'cold': cold_view, 'private_sha256': raw_sha, 'expected_sum': 150}, ensure_ascii=False), encoding='utf-8')
