"""Normal HTTP qualification chains with independent public-input reviewers.

These are deterministic contract witnesses, not natural semantic or browser
acceptance. The original 180/77 and adjacent numerical matrices remain required.
"""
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
from tests.test_trusted_publication_semantics import engine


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
                         product_filters=filters, necessary_scope_proposal=proposal)
        self.bind_new_business = False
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

    def __init__(self, original, checks, permitted, *, prior_texts=(), baseline=None):
        self.original = original
        self.checks = deepcopy(checks)
        self.permitted = tuple(permitted)
        self.prior_texts = tuple(prior_texts)
        self.baseline = baseline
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

    def _decisions(self, request):
        # Neither raw receipts/hidden basis fields nor a reference to _Main is
        # available here. The observer checks those separate contracts below.
        if not request.get("claims"):
            # A later replacement review may offer no new product; the exact
            # original answer remains authoritative without new numbers.
            parts = request.get("parts") or {}
            return [{"part_id": slot, "disposition": "accept",
                     "reason": "No new product is offered; the exact original answer remains authoritative."}
                    for slot in (parts if isinstance(parts, dict) else [p.get("part_id") for p in parts])]
        matched = []
        for expected in self.checks:
            values = [c for c in request["claims"]
                      if all(self._claim_target(c).get(k) == v for k, v in expected["target"].items())
                      and (expected["label"] is None or c["label"] == expected["label"])
                      and ("parameters" not in expected or self._claim_target(c).get("business_product", {}).get("parameters") == expected["parameters"])]
            assert len(values) == 1, ("Frozen expected claim unavailable", expected, values)
            actual = values[0]
            assert actual["value"] == expected["value"], ("Frozen value mismatch", expected, actual)
            if expected["value"] is not None and expected["outcome"] == "satisfied":
                assert not self._claim_target(actual).get("completion_gap"), ("Known result has a gap", actual)
            matched.append(actual)
        decisions = []
        known = {self.original, *self.prior_texts}
        parts = (list(request["parts"].items()) if isinstance(request["parts"], dict)
                 else [(part.get("part_id"), part) for part in request["parts"]])
        for part_id, part in parts:
            refs = [c["id"] for c in matched]
            offered_refs = part.get("support_refs", part.get("sources", []))
            assert set(refs) <= set(offered_refs), ("Actual offered support missing", part, refs)
            if part["kind"] == "style" and self.baseline is not None:
                assert part["text"] and part["text"] in self.original
                assert part["style"]["style"] == "plain" and part["style"]["scope"] == "turn"
                baselines = request["answer_context"]["answer_baselines"]
                assert len(baselines) == 1 and baselines[0]["body"] == self.baseline
                decisions.append({"part_id": part_id, "disposition": "accept",
                                  "reason": "Only the frozen turn style changes; exact public baseline and original numbers remain.",
                                  "evidence_refs": refs})
                continue
            assert (part.get("request_root") or part.get("kind") == "request") and part["text"] in known, (
                "Unexpected public review part", part)
            if self.baseline is not None and part["text"] == self.original:
                baselines = request["answer_context"]["answer_baselines"]
                assert len(baselines) == 1 and baselines[0]["body"] == self.baseline
                checks = [{"source": {"start": 0, "end": len(part["text"])},
                           "kind": "presentation", "outcome": "satisfied", "support_refs": refs,
                           "reason": "Exact public baseline retains the independently checked original values."}]
            else:
                checks = self._request_checks(request, part, matched)
                if self.baseline is not None:
                    refs = list(dict.fromkeys(ref for check in checks for ref in check["support_refs"]))
            missing = any(c["outcome"] == "missing" for c in checks)
            decisions.append({"part_id": part_id,
                              "disposition": "reject" if missing else "accept",
                              "reason": "All frozen obligations checked; incomplete results remain incomplete.",
                              "evidence_refs": refs, "obligation_checks": checks})
        assert decisions, "No actual original request was reviewed."
        return decisions

    def _request_checks(self, request, part, matched):
        checks = []
        for expected, actual in zip(self.checks, matched):
            # Each business obligation is independently authored from
            # the frozen original input, never inferred from products.
            start = part["text"].index(expected["span"])
            checks.append({"source": {"start": start, "end": start + len(expected["span"])},
                           "kind": "result", "outcome": expected["outcome"],
                           "support_refs": [actual["id"]],
                           "reason": "Frozen original input/value oracle; unknown is not zero."})
        return checks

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
            return authorization_response(request, permitted=self.permitted)
        assert is_publication_review(system), "Auxiliary author received an unexpected purpose."
        self.audit_requests.append(deepcopy(request))
        decisions = self._decisions(request)
        if any("parameters" in check for check in self.checks) and not isinstance(request.get("parts"), dict):
            _qualify_scope_author(self, request, decisions)
        return response(document(request, decisions))



def _qualify_scope_author(reviewer, request, decisions):
    """Counterexamples to this public-only oracle; no extra production review."""
    reversed_input = deepcopy(request)
    reversed_input['claims'].reverse()
    assert reviewer._decisions(reversed_input) == decisions
    qualified = ['claim_order']
    expected, = [c for c in reviewer.checks if 'parameters' in c]
    actual, = [c for c in request['claims'] if
        all(c['target'].get(k) == v for k, v in expected['target'].items())
        and c['target'].get('business_product', {}).get('parameters') == expected['parameters']]
    for fault in ('wrong_value', 'wrong_window', 'missing_support', 'duplicate_scope'):
        altered = deepcopy(request)
        selected = next(c for c in altered['claims'] if c['id'] == actual['id'])
        if fault == 'wrong_value': selected['value'] = 999
        elif fault == 'wrong_window': selected['target']['business_product']['parameters']['start_date'] = '2026-09-08'
        elif fault == 'missing_support':
            _parts = altered['parts'].values() if isinstance(altered['parts'], dict) else altered['parts']
            for part in _parts:
                key = 'support_refs' if 'support_refs' in part else 'sources'
                part[key] = [ref for ref in part.get(key, []) if ref != selected['id']]
        else:
            duplicate = deepcopy(selected)
            duplicate['id'] += '_duplicate_oracle_input'
            altered['claims'].append(duplicate)
        with pytest.raises((AssertionError, KeyError)):
            reviewer._decisions(altered)
        qualified.append(fault)
    reviewer.scope_sensitivity = qualified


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
            means=[view['product_slots'][slot] for slot in selected
                if view['product_slots'][slot]['kind']=='claim']
            assert len(means)==1,'Exactly one actual offered window product must be selected'
            target=means[0]['target']
            assert target['dataset']=='orders' and target['statistic']=='mean' and target['metric']=='amount'
            assert target['business_product']['parameters']==_AFTER_WINDOW['parameters']
        return super().chat(messages,system,tools,**kwargs)


def _check_window_mean(request):
    # Choose by the frozen method and scope before checking the result value.
    coarse = [c for c in request['claims'] if c['target'].get('statistic') == 'mean'
              and c['target'].get('metric') == 'amount' and c['target'].get('dataset') == 'orders']
    means = [c for c in coarse if c['target'].get('business_product', {}).get('parameters') == _AFTER_WINDOW['parameters']]
    assert len(means) == 1, 'The exact requested public window product is unavailable'
    mean = means[0]
    previous = {c['id'] for c in coarse if c['id'] != mean['id']}
    assert all(not previous.intersection(part['support_refs']) for part in request['parts']), (
        'Old full-table products cannot support this new window')
    assert mean['value'] == 30
    public_scope = mean['target']['source_scope']
    assert set(public_scope) == {'schema', 'source_dataset', 'child_dataset', 'parameters', 'subject_view',
                                 'date_column', 'lower', 'upper', 'inclusive_lower', 'inclusive_upper'}
    assert public_scope['source_dataset'] == 'orders' and public_scope['child_dataset'] == 'orders_last6'
    assert public_scope['subject_view'] == 'parent_window' and public_scope['parameters'] == _AFTER_WINDOW['parameters']
    assert public_scope['inclusive_lower'] is True and public_scope['inclusive_upper'] is True
    assert (public_scope['date_column'], public_scope['lower'], public_scope['upper']) == ('day', '2026-09-07', '2026-09-12')


def _rows_withdrawal_effect(request, window_prompt):
    owner, = [r for r in request['requirements'] if r.get('request_root') and r['source_request'] == _COUNT_PROMPT]
    window, = [r for r in request['requirements'] if r.get('request_root') and r['source_request'] == window_prompt]
    effects = [e for e in request['answer_context']['effects'] if e['action'] == 'withdraw_current_analysis'
               and e['arguments'] == {'scope': {'datasets': ['orders'], 'quantity': 'rows'}}]
    assert len(effects) == 1, 'Actual row withdrawal must be publicly reviewed as its own effect'
    effect = effects[0]
    assert effect['object']['kind'] == 'business_task'
    assert effect['object']['identity']['business_requirement_id'] == owner['id']
    assert effect['permission_scope'] == 'current_session_business'
    assert effect['details']['status'] == 'withdrawn' and not effect.get('completion_gap')
    assert effect['details']['source_message_ref'] == window['source_turn']
    return effect


class _WindowReviewer(_Reviewer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for check in self.checks:
            if check["target"].get("statistic") == "mean":
                check["parameters"] = deepcopy(_AFTER_WINDOW["parameters"])

    def _decisions(self,request):
        from data_agent.agent.publication.review_contract import PROTOCOL
        if request.get('protocol')==PROTOCOL:
            # Scoped verdict.v2 exposes the product values and effect, not the
            # internal window parameters; the answer's source_scope remains
            # the exact window witness in the assertions below.
            means=[c for c in request['claims'] if c.get('label')=='amount：mean' and c.get('dataset')=='orders']
            assert any(c.get('value')==30.0 for c in means), means
            assert any(c.get('label')=='记录数' and c.get('dataset')=='orders_last6' and c.get('value')==6
                       for c in request['claims']), request['claims']
            effect,=[p for p in request['products'].values() if p.get('kind')=='effect'
                     and p.get('action')=='withdraw_current_analysis']
            assert effect['arguments']=={'scope':{'datasets':['orders'],'quantity':'rows'}}
            saved=self.checks
            self.checks=[{k:v for k,v in check.items() if k!='parameters'} for check in saved]
            # The previous full-table mean (20) and the current window mean
            # (30) share the same public label; the frozen window check is 30.
            filtered={**request,'claims':[c for c in request['claims']
                      if not (c.get('label')=='amount：mean' and c.get('value')==20.0)]}
            try:return super()._decisions(filtered)
            finally:self.checks=saved
        _check_window_mean(request)
        effect = _rows_withdrawal_effect(request, self.original)
        decisions=super()._decisions(request)
        for part,decision in zip(request['parts'],decisions):
            if part['kind']!='request':continue
            amendments=part['business_task']['scope_amendments']
            assert len(amendments)==1 and amendments[0]['full_scope_confirmed'] is False
            assert amendments[0]['original']['original_text']==_COUNT_PROMPT
            assert amendments[0]['before']=={'datasets':['orders'],'metrics':['amount'],'quantity':'mean'}
            assert amendments[0]['after']==[{'meaning':'当前orders最后6天amount均值','scope':_AFTER_WINDOW}]
            if '记录数' in part['text']:
                assert effect['id'] in part['support_refs']
                start=part['text'].index('记录数')
                decision['obligation_checks'].append({'source':{'start':start,'end':start+3},
                    'kind':'operation','outcome':'satisfied','support_refs':[effect['id']],
                    'reason':'The original typed business transaction withdrew rows; no record-count result is invented.'})
                decision['evidence_refs'].append(effect['id'])
        return decisions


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
                                          history_answer_id=self.baseline_id)
        return super().chat(messages, system=system, tools=tools, **kwargs)

    def _decisions(self, request):
        from data_agent.agent.publication.review_contract import PROTOCOL
        if request.get('protocol') == PROTOCOL:
            mean, = [c for c in request['claims'] if c['label'] == 'amount：mean' and c['dataset'] == 'orders']
            assert mean['value'] == 30
            assert all(c['label'] != '记录数' for c in request['claims'])
            parts = request['parts']
            style, = [p['style'] for p in parts.values() if p['kind'] == 'style']
            assert style['source_answer_id'] == self.baseline_id
            assert [p['text'] for p in parts.values() if p['kind'] == 'request'] == [self.original]
            return [{'part_id': slot, 'disposition': 'accept',
                     'reason': 'The exact original window and the revised wording are preserved.'}
                    for slot in parts]
        _check_window_mean(request)
        originals = [p['text'] for p in request['parts'] if p.get('request_root') and p['text'] != self.original]
        assert sorted(originals) == sorted(self.prior_texts)
        return super()._decisions(request)

    def _request_checks(self, request, part, matched):
        mean, = matched
        effect = _rows_withdrawal_effect(request, self.window_prompt)
        baseline, = request['answer_context']['answer_baselines']
        assert baseline['answer_id'] == self.baseline_id and baseline['body'] == self.baseline
        assert {(p['kind'], p['ref']) for p in baseline['published_products']} == {
            ('claim', mean['id']), ('effect', effect['id'])}
        assert {mean['id'], effect['id']} <= set(part['support_refs'])

        # These are the two duties of the frozen original fixture. Locate their
        # original spans, then select the actual retained IDs offered for them.
        expected = {}
        for kind, quote in [('result', self.checks[0]['span']), ('operation', '记录数')]:
            start = part['text'].index(quote)
            expected[kind] = {'kind': kind, 'source': {'start': start, 'end': start + len(quote)}}
        origins = [{'kind': o['kind'], 'source': o['source']} for o in baseline['obligation_origins']
                   if o['requirement_id'] in part['requirement_ids'] and o['source_turn'] == part['source_turn']]
        catalog = part['obligation_catalog']
        for offered in (origins, part['retained_obligations'], list(catalog.values())):
            assert len(offered) == len(expected) and {o['kind']: o for o in offered} == expected

        support = {
            'result': (mean['id'], 'The selected original mean still has its checked current window and limits.'),
            'operation': (effect['id'], 'The same original row withdrawal still holds for its bound business and request.'),
        }
        return [{'obligation_id': identity, 'outcome': 'satisfied',
                 'support_refs': [support[anchor['kind']][0]], 'reason': support[anchor['kind']][1]}
                for identity, anchor in catalog.items()]


def _qualify_retained_rewrite_author(reviewer):
    request, = reviewer.audit_requests
    for fault in ('omitted_anchor', 'duplicate_anchor', 'reclassified_anchor', 'wrong_effect_scope',
                  'wrong_effect_owner', 'wrong_effect_source', 'foreign_effect_support'):
        altered = deepcopy(request)
        part = next(p for p in altered['parts'] if p.get('retained_obligations'))
        catalog = part['obligation_catalog']
        key = next(key for key, anchor in catalog.items() if anchor['kind'] == 'operation')
        effect = next(e for e in altered['answer_context']['effects'] if e['action'] == 'withdraw_current_analysis')
        if fault == 'omitted_anchor':
            del catalog[key]
        elif fault == 'duplicate_anchor':
            catalog['duplicate_anchor'] = deepcopy(catalog[key])
        elif fault == 'reclassified_anchor':
            catalog[key]['kind'] = 'result'
        elif fault == 'wrong_effect_scope':
            effect['arguments']['scope']['quantity'] = 'mean'
        elif fault == 'wrong_effect_owner':
            effect['object']['identity']['business_requirement_id'] = 'foreign_owner'
        elif fault == 'wrong_effect_source':
            effect['details']['source_message_ref'] = 'foreign_message'
        else:
            part['support_refs'].remove(effect['id'])
            part['support_refs'].append('foreign_effect')
        with pytest.raises(AssertionError):
            reviewer._decisions(altered)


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
        if material := view.get('rewrite_material'):
            offered = {tool.get('function', tool)['name'] for tool in tools}
            assert 'submit_answer' in offered and 'rewrite_answer' not in offered
            assert material['answer_id'] == baselines[0]['answer_id']
            assert material['scope'] == 'turn' and material['audience'] == 'plain'
            assert '30.0' in material['body'] and '2026-09-12' in material['body']
            return Response(tool_calls=[ToolCall('submit_exact_window_rewrite','submit_answer',{
                'content':[{'purpose':'interpretation','text':self.rewrite_text}]})])
        self.calls.append('rewrite_answer')
        return Response(tool_calls=[ToolCall('actual_exact_window_rewrite','rewrite_answer',{
            'source_answer':slots[0],'audience':'plain','scope':'turn'})])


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
            assert receipt["plan_id"] and receipt["step_id"] and receipt["data_identities"]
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
            assert effect["before"] == before and effect["receipt_id"] == receipt["id"]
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
    assert record["schema_version"] == 1 and record["status"] == "loaded"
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
    if loaded:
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
    else:
        # Host ingress legitimately precedes the model and has no ToolReceipt.
        # It is accepted only when the real ticket names this exact target.
        assert record["dataset_name"] == name
        assert info["upload_binding"] == {"_upload_id": ticket["upload_id"],
            "_original_filename": ticket["filename"], "_source_sha256": ticket["sha256"]}
        owner = {"route": "actual_host_ingestion", "record": record,
                 "record_sha256": hashlib.sha256(record_raw).hexdigest()}
    return {**owner, "source_path": str(path.resolve()), "source_sha256": hashlib.sha256(raw).hexdigest(),
            "metadata": info, "durable_rows": actual}


def _cold_refresh_export(cfg, sid, saved, answer):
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
                identities = {name: cold.context.workspace._publication_data_identity(name)
                              for name in answer["source_snapshot"]["data_identities"]}
                assert identities == answer["source_snapshot"]["data_identities"]
                matching = [m for m in refreshed["messages"] if m.get("answer_ref") == saved["answer_ref"]]
                assert len(matching) == 1 and matching[0]["content"] == answer["body"]
                result = http.post("/api/sessions/" + sid + "/export-reply", json={
                    "reply_id": saved["reply_id"], "content": answer["body"], "format": "markdown"})
                assert result.status_code == 200, result.get_json()
                exported = result.get_json()
                assert exported["status"] == "exported"
                download = http.get("/api/files/" + exported["artifact_path"])
                assert download.status_code == 200
                raw = download.get_data()
                assert raw == (cfg.sessions_resolved.parent / exported["artifact_path"]).read_bytes()
                text = raw.decode("utf-8").replace("\r\n", "\n")
                assert answer["body"].replace("\r\n", "\n") in text and answer["answer_id"] in text
                assert read_answer(sid, saved["answer_ref"]) == answer
        return {"refresh": refreshed, "export": exported, "export_sha256": hashlib.sha256(raw).hexdigest(),
                "cold_identities": identities}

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


def test_normal_upload_rows12_mean15_independent_review_cold_refresh_export(engine, tmp_path):
    from tests.test_n2_publication_simplification import ReceiptAuthor
    from tests.test_n2_request_delivery import RemainingReview

    _, cfg = engine
    dataset = "orders-v1"
    prompt = "分析 orders-v1.csv。统计 orders-v1.csv 的记录数和 amount 均值。说明统计范围。"
    note = "这些统计量的范围为当前上传的原表。"
    arguments = dict(_COUNT_ARGS, name=dataset)
    main = ReceiptAuthor([("start_analysis", {"datasets":[dataset]}), ("describe_dataset", arguments)],
        lambda product: product.get("target", {}).get("tool") == "describe_dataset"
        and product["target"].get("statistic") in {"rows", "mean"}
        and product["target"].get("metric") in {None, "amount"},
        [{"purpose":"interpretation", "text":note}])

    def check_public_inputs(request):
        parts = request["parts"]
        assert all(part.get("text") in {prompt, note} for part in parts.values()), parts
        assert any(part.get("text") == note for part in parts.values()), parts
        selected = {row["source"] for row in request["products"].values() if row["kind"] == "claim"}
        claims = [row for row in request["claims"] if row["id"] in selected]
        assert len(claims) == 2 and all(row.get("dataset") == dataset for row in claims), claims
        assert {row["label"]:row["value"] for row in claims} == {"记录数":12, "amount：mean":15}, claims

    class Review(RemainingReview):
        def chat(self, messages, system="", **kwargs):
            from data_agent.agent.publication.live_review import INSTRUCTIONS
            if system == INSTRUCTIONS:
                check_public_inputs(json.loads(messages[-1]["content"]))
            return super().chat(messages, system=system, **kwargs)

    reviewer = Review()
    app, manager = _app(main, reviewer)
    sid = "shared_normal_count"
    with app.test_client() as http:
        ticket = _upload(http, "orders-v1.csv")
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
    for fault in ("value", "missing_field", "unknown_part"):
        request = deepcopy(review)
        mean = next(c for c in request["claims"] if c["label"] == "amount：mean")
        if fault == "value":
            mean["value"] = 999
        elif fault == "missing_field":
            mean.pop("dataset")
        else:
            request["parts"]["foreign"] = {"text":"This part has no frozen oracle."}
        with pytest.raises(AssertionError) as rejected:
            check_public_inputs(request)
        faults.append({"fault": fault, "rejected": str(rejected.value)})
    _write(tmp_path, "rows12-mean15", events=events, answer=answer, originals=originals,
           calls={"authorization":reviewer.authorization_requests, "main":main.views, "review":reviewer.wire},
           author_faults=faults, cold=_cold_refresh_export(cfg, sid, saved, answer))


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
           cold=_cold_refresh_export(cfg, sid, saved, answer))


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
        [_claim('amount均值','orders','mean',30,metric='amount', parameters=_AFTER_WINDOW['parameters'])],('rewrite_answer',),
        prior_texts=(_COUNT_PROMPT,current,window_prompt),baseline=answer['body'],
        baseline_id=answer['answer_id'],window_prompt=window_prompt)
    loop.client,loop.auxiliary_llm_client=rewrite,rewrite_review
    with app.test_client() as http:
        rewritten_events=_events(http.post('/api/chat',json={'session_id':sid,'message':rewrite_prompt}))
        loop,rewritten_saved,rewritten=_answer(http,manager,sid,rewritten_events)
    assert all(o['status']=='answered' for o in rewritten['requirement_outcomes'])
    assert loop.context.analysis_state.tool_receipts==before_rewrite
    assert len(rewrite_review.authorization_requests) == len(rewrite_review.audit_requests) == 1
    assert sum(bool(view.get('rewrite_material')) for view in rewrite.public_views) == 1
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
        before_owner=before_owner,owner=owner,calls=[_calls(first,first_review,pre=0),_calls(main,reviewer),
            _calls(window_main,window_review),_calls(rewrite,rewrite_review)],originals=originals,
        window_originals=window_originals,child_identity=child_info['data_identity'],rewritten=rewritten,
        rewritten_events=rewritten_events,cold=_cold_refresh_export(cfg,sid,rewritten_saved,rewritten),
        named_window_change='Actual public original reference; one current real card; original rows withdrawn; exact last6mean30')


@pytest.mark.parametrize(('prompt','scope'), [
    ('请不要撤回 orders 的记录数，保留本业务原有义务。', {'datasets':['orders'],'quantity':'rows'}),
    ('请撤回 orders 的记录数。', {'datasets':['other'],'quantity':'rows'}),
    ('请撤回 orders 的 amount 合计。', {'datasets':['orders'],'metrics':['cost'],'quantity':'sum'}),
    ('不再要求全表记录数。', {'datasets':['orders'],'quantity':'rows',
                             'parameters':{'start_date':'2026-09-07','end_date':'2026-09-12'}}),
    ('请撤回 orders 的记录数，不要撤回 orders 的记录数。', {'datasets':['orders'],'quantity':'rows'}),
], ids=['preserve','wrong-source','wrong-metric','wrong-window','conflict'])
def test_withdrawal_requires_current_original_scope(engine, prompt, scope):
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
        denied = ReceiptAuthor([('withdraw_current_analysis', {'scope':scope})], lambda row:False)
        reviewer = RemainingReview()
        reviewer.authorization_permissions = 'all'
        loop.client, loop.auxiliary_llm_client = denied, reviewer
        _events(http.post('/api/chat', json={'session_id':session_id, 'message':prompt}))
    assert not any(r['tool_name'] == 'withdraw_current_analysis' for r in state.tool_receipts)
    assert next(r for r in state.answer_requirements if r['id'] == owner_id) == before
    assert not any(action['name'] == 'withdraw_current_analysis' for request in reviewer.authorization_requests
                   for action in request.get('proposed_actions', {}).values())
    assert read_answer(session_id, saved['answer_ref']) == answer
