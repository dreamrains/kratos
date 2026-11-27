"""Actual SDK/HTTP source veto for every declared structured question form.

Negative amendment/replacement shapes qualify the veto before historical
selection; they do not claim successful business amendment semantics.
"""
from data_agent.agent.confirmation import runtime as confirmation_runtime
from copy import deepcopy
import io
import json

import pytest

from data_agent.llm.client import LLMClient
from data_agent.llm.request_policy import ONE_SHOT
from data_agent.tools.registry import registry
from tests.test_shared_contract_normal_chains import engine as http_engine
from tests.test_shared_contract_normal_chains import _Main,_app,_events
from tests.test_n2_request_delivery import RemainingReview
from tests.test_unknown_first_answer_review import _sdk_transport


class QuestionMain(_Main):
    def __init__(self,form,wire):
        super().__init__([],[])
        self.form,self.wire=form,wire
        self.emitted=[]

    def chat(self,messages,system='',tools=None,**kwargs):
        response=super().chat(messages,system=system,tools=tools,**kwargs)
        for call in response.tool_calls:
            if call.name!='ask_user_question':continue
            ref=self.original_request_source['message_ref']
            scope={'datasets':['m06_promo'],'quantity':'sum','metrics':['amount']}
            result={'source_ref':ref,'meaning':'实际amount合计','scope':scope}
            key='measurement_mapping' if self.form=='mapping' else 'necessary_scope'
            payload={'exact_span':'销售额','dataset':'m06_promo','column':'amount'}
            if self.form=='fixed':payload={'results':[result],'explicit_limit_refs':[ref]}
            if self.form=='choices':
                other=deepcopy(result);other['scope']['quantity']='mean'
                payload={'choices':[{'value':'sum','label':'合计','results':[result],'explicit_limit_refs':[ref]},
                    {'value':'mean','label':'均值','results':[other],'explicit_limit_refs':[ref]}]}
            if self.form=='replaces':
                result['replaces']={'confirmation_id':'unselected_confirmation','scope':deepcopy(scope)}
                payload={'results':[result],'explicit_limit_refs':[ref]}
            if self.form=='amendment':
                payload={'schema':'necessary_scope_amendment.v1','amendments':[{
                    'original_ref':'unselected_original','source_ref':ref,'before':scope,
                    'after':[{'meaning':'实际amount合计','scope':deepcopy(scope)}]}],
                    'explicit_limit_refs':[ref]}
            call.arguments={'question':'请确认当前业务口径',key:(
                json.dumps(payload,ensure_ascii=False) if self.wire=='json' else payload)}
            assert not registry.get(call.name).argument_errors(call.arguments)
            self.emitted.append(deepcopy(call.arguments))
        return response


def _run(engine,monkeypatch,form,wire,*,prohibited, authorization_permissions='none'):
    import data_agent.agent.confirmation.runtime as runtime
    import data_agent.agent.confirmation.declared_measurements as declared_measurements
    author=QuestionMain(form,wire);review=RemainingReview(authorization_permissions=authorization_permissions)
    main_client=LLMClient(model_id='private/source-veto',max_tokens=65536,
        transport=_sdk_transport(author),request_policy=ONE_SHOT)
    auxiliary=LLMClient(model_id='private/source-veto',max_tokens=65536,
        transport=_sdk_transport(review),request_policy=ONE_SHOT)
    app,manager=_app(main_client,auxiliary)
    sid='structured_veto';constructors=[]
    for owner,name in ((declared_measurements,'build_measurement_mapping_candidate'),
                       (runtime,'build_necessary_scope_candidate'),(runtime,'build_scope_amendment_candidate')):
        original=getattr(owner,name)
        def observed(*a,_original=original,_name=name,**kw):
            constructors.append(_name)
            return _original(*a,**kw)
        monkeypatch.setattr(owner,name,observed)
    with app.test_client() as http:
        ticket=http.post('/api/upload',data={'file':(io.BytesIO(b'amount\n'+b'10\n'*12),'M06-promo.csv')},
            content_type='multipart/form-data').get_json()
        # The real input effect completes before this model proposes a card.
        # The author selects only the source exposed by the actual SDK view.
        author.ticket=ticket;author.dataset='m06_promo'
        author.actions=[('ask_user_question',{'question':'请确认当前业务口径'})]
        original='请将本附件加载为 m06_promo。销售额对应amount，请先确认映射再分析。'
        if prohibited:original+='不要分析本附件。'
        review.review_originals.add(original)
        events=_events(http.post('/api/chat',json={'session_id':sid,'uploads':[ticket],'message':original}))
    loop=manager.get(sid);state=loop.context.analysis_state
    loads=[r for r in state.tool_receipts if r['tool_name']=='load_data']
    assert len(loads)==1,events
    assert loads[0]['operation_binding']['input_file']['sha256']==ticket['sha256']
    actual=[json.loads(call['function']['arguments']) for m in loop.messages
        if m.get('role')=='assistant' for call in m.get('tool_calls',())
        if call['function']['name']=='ask_user_question']
    assert actual==author.emitted and len(actual)==1,events
    field='measurement_mapping' if form=='mapping' else 'necessary_scope'
    assert isinstance(actual[0][field],str if wire=='json' else dict)
    records=confirmation_runtime.confirmation_service(loop)._store(sid).load_records()
    return events,state,review,constructors,records


@pytest.mark.parametrize('form',['mapping','fixed','choices','replaces','amendment'])
@pytest.mark.parametrize('wire',['object','json'])
def test_declared_question_forms_cannot_decode_around_the_original_source_veto(http_engine,monkeypatch,form,wire):
    events,state,review,constructors,records=_run(http_engine,monkeypatch,form,wire,prohibited=True, authorization_permissions=('load_data',))
    assert not constructors and not records,events
    authorization, = review.authorization_requests
    assert authorization['current_request']['text'].endswith('不要分析本附件。')
    assert {row['name'] for row in authorization['proposed_actions'].values()}=={'load_data'}
    assert not any(r['tool_name']!='load_data' for r in state.tool_receipts)
    assert any(kind=='tool_issue' and row['code']=='execution_not_authorized' for kind,row in events)


@pytest.mark.parametrize('wire',['object','json'])
def test_unchanged_legal_mapping_reaches_the_original_card_and_one_c14(http_engine,monkeypatch,wire):
    events,_,review,constructors,records=_run(http_engine,monkeypatch,'mapping',wire,prohibited=False, authorization_permissions='all')
    assert len(review.authorization_requests)==1,events
    assert constructors==['build_measurement_mapping_candidate'],events
    assert len(records)==1 and next(iter(records.values())).source=='host_measurement_mapping.v1'
