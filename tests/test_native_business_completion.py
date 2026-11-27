from tests.support.publication_runtime import declare_review_original
from data_agent.agent.publication.snapshots import freeze_host_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""Current business completion across SDK, Publisher and App.

Fixed review decisions test ownership and admission, never natural semantics.
"""
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from copy import deepcopy
import hashlib
import io
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine
from tests.test_trusted_publication_pipeline import claim, requirement, snapshot, draft, text_part, outcomes
from tests.support.audit_return import bind
from tests.test_publication_audit_view import host_reviews






def replacement_review(request):
    rows=[]
    for p in request['parts']:
        row=dict(part_id=p['part_id'],disposition='accept',reason='固定语义裁决：原请求要求同业务换源；正文数值正确。',
            evidence_refs=p.get('support_refs',p['claim_refs']+p['requirement_ids']))
        if p.get('request_root'):
            row['obligation_checks']=[{'source':{'start':0,'end':len(p['text'])},
                'kind':'operation','outcome':'satisfied','support_refs':p['support_refs'],'reason':'Fixed coverage; host checks the effect independently.'}]
        rows.append(row)
    from tests.support.audit_return import document
    return bind(request,document(request,rows))

def test_review_accept_cannot_complete_missing_source_transition(engine):
    from data_agent.agent.publication.service import PublicationService
    req=dict(requirement(claims=['total'],purposes=['interpretation']),request_root=True,
        source_request='同一业务改用v2并保留v1历史',business_context={
            'original_request':'同一业务改用v2并保留v1历史','current_request':'同一业务改用v2并保留v1历史',
            'effective_changes':[], 'prior_tasks':[{'original_request':'分析v1','source_message_ref':'old',
                'source_data_identities':{'v1':{'version_id':'old-version'}}}]})
    req['required_business_effects']=[{'action':'replace_current_analysis_source','arguments':{'data':'v1','replacement':'v2'},'owner_id':'original','source_message_ref':req['source_turn']}]
    child=deepcopy(req);child.pop('required_business_effects');child.update(id='computed',request_root=False,open_purposes=[]);child.pop('business_context')
    host=snapshot(requirements=[req,child],claims=[claim()])
    a=compose_component(PublicationService(host,auditor=replacement_review), sections=_component_json.loads(draft(host,[text_part('v2合计已核。',refs=['total'])])).get('sections', [])).as_dict()
    assert outcomes(a)['r1']['status']=='partial'
    assert outcomes(a)['computed']['status']=='answered'
    assert any(i['code']=='business_effect_missing' for i in a['issues']),a['issues']
    assert 'v2合计已核。' in a['body']

@pytest.mark.parametrize('fault',[None,'owner','request','parameters','citation'])
def test_business_completion_consumes_actual_owned_current_effect(engine,fault,host_reviews):
    import pandas as pd
    from tests.test_native_business_contracts import run,seed
    from data_agent.agent.request_requirements import require_business_effects
    from data_agent.agent.publication.contracts import ContractError
    loop,cfg=engine;seed(loop)
    run(loop,'原业务计算orders总额。',[('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})],
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'sum'}], authorization_permissions='all')
    path=cfg.workspace_resolved/'new.csv';path.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame({'amount':[10,10,10]}).to_csv(path,index=False)
    model,_=run(loop,'同一业务换成新表重新计算。',[
        ('load_data',{'source':str(path),'name':'orders_v2'}),
        ('replace_current_analysis_source',{'data':'orders','replacement':'orders_v2'}),
        ('describe_dataset',{'name':'orders_v2','record_count':False,'sum_columns':['amount']})], authorized_files=(path,),
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders_v2','statistic':'sum'},
                         {'kind':'effect','action':'replace_current_analysis_source'}],authorization_permissions='all')
    request=deepcopy(host_reviews[-1]);part=next(p for p in request['parts'] if p.get('text')=='同一业务换成新表重新计算。')
    # The closed typed source transition requires no open semantic decision.
    assert not model.audit_requests
    effect=next(e for e in request['answer_context']['effects'] if e['action']=='replace_current_analysis_source')
    requirement=next(r for r in request['requirements'] if r.get('required_business_effects'))
    expected=requirement['required_business_effects'][0]
    if fault=='owner':expected['owner_id']='other-business'
    if fault=='request':effect['details']['source_message_ref']='historical-request'
    if fault=='parameters':expected['arguments']['replacement']='another-table'
    effects=[] if fault=='citation' else [effect]  # unavailable to this publication
    if fault is None:require_business_effects(requirement,effects)
    else:
        with pytest.raises(ContractError,match='本轮同业务') as exc:require_business_effects(requirement,effects)
        assert exc.value.code=='business_effect_missing'
    # Independently accepting prose cannot bypass the actual typed obligation
    # in Publisher either. Reuse the genuine producer snapshot, not old diag20.
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.service import PublicationService
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    document=deepcopy(answer['source_snapshot'])
    root=next(r for r in document['requirements'] if r.get('required_business_effects'))
    root['required_business_effects']=deepcopy(requirement['required_business_effects'])
    document['effects']=[e for e in document['effects'] if e['action']!='replace_current_analysis_source']+deepcopy(effects)
    available={e['id'] for e in document['effects']}
    for record in document['requirements']:
        for key in ('effect_ids','product_effect_ids'):
            if key in record:record[key]=[ref for ref in record[key] if ref in available]
    # A separate legitimate current measurement is still useful if the original
    # operation is missing. It does not inherit the original business duty.
    selected=[t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted']
    child=deepcopy(root)
    for key in ('required_business_effects','business_context','business_request','product_claim_ids','product_effect_ids','display_product_refs'):child.pop(key,None)
    child.update(id='independent_actual_measurement',request_root=False,open_purposes=[],effect_ids=[],claim_ids=selected)
    document['requirements'].append(child)
    assert any(c['id'] in selected and c['value']==30 for c in document['claims'])
    sections=[{'requirement_ids':[root['id'],child['id']],'parts':[
        *[{'kind':'claim','ref':ref} for ref in selected],
        {'kind':'text','purpose':'interpretation','text':'当前新表结果已核，业务操作仍须独立结算。','claim_refs':selected}]}]
    if fault is None:
        sections.append({'requirement_ids':[root['id']],'parts':[{'kind':'effect','ref':e['id']} for e in document['effects']]})
    host=freeze_host_snapshot(**document)
    selections={('claim',ref):[root['id'],child['id']] for ref in selected}
    selections.update({('effect',e['id']):[root['id']] for e in document['effects']})
    composed=compose_component(PublicationService(host,auditor=replacement_review),sections=sections,selected=selections).as_dict()
    if fault is None:assert outcomes(composed)[root['id']]['status']=='answered', outcomes(composed)[root['id']]
    else:
        assert outcomes(composed)[root['id']]['status']=='partial'
        assert any(i['code']=='business_effect_missing' for i in composed['issues'])
    assert outcomes(composed)[child['id']]['status']=='answered'
    assert '30' in composed['body']


def test_read_new_source_then_replace_keeps_original_current_business(engine):
    import pandas as pd
    from tests.test_native_business_contracts import run,seed
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine;seed(loop)
    args={'name':'orders','record_count':False,'sum_columns':['amount']}
    run(loop,'独立业务B计算orders总额。',[('describe_dataset',args)],
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'sum'}], authorization_permissions='all')
    state=loop.context.analysis_state
    other=deepcopy(state.answer_requirements)
    run(loop,'当前业务A查看orders前三行并计算总额。',[
        ('preview_data',{'name':'orders','n':3}),('describe_dataset',args)],
        product_filters=[{'kind':'claim','tool':'preview_data','dataset':'orders','product_kind':'table'},
                         {'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'sum'}],
        review_originals=('独立业务B计算orders总额。',),authorization_permissions='all')
    owner=state.active_business_requirement_id
    prior_answer=read_answer(loop.session_id,state.accepted_answers[-1])
    path=cfg.workspace_resolved/'new.csv';path.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame({'amount':[10,10,10]}).to_csv(path,index=False)
    from tests.test_n2_multiturn_context import ReturnAuthor
    prompt='当前业务A改用新数据，先查看新表，再完成换源。'
    actions=[('continue_analysis',{}),
        ('load_data',{'source':str(path),'name':'orders_v2'}),
        ('preview_data',{'name':'orders_v2','n':3}),
        ('describe_dataset',dict(args,name='orders_v2')),
        ('replace_current_analysis_source',{'data':'orders','replacement':'orders_v2'}),
        ('preview_data',{'name':'orders_v2','n':3}),
        ('describe_dataset',dict(args,name='orders_v2'))]
    model=ReturnAuthor(prompt,actions,[name for name,_ in actions],[],
        select='当前业务A查看orders前三行并计算总额。')
    model.authorization_files=[{'path':str(path),'sha256':'sha256:'+hashlib.sha256(path.read_bytes()).hexdigest()}]
    model.review_originals.update(['独立业务B计算orders总额。','当前业务A查看orders前三行并计算总额。'])
    model.product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders_v2','statistic':'sum'},
        {'kind':'effect','action':'replace_current_analysis_source'}]
    loop.client=loop.auxiliary_llm_client=model
    declare_review_original(loop,original=prompt)
    result=loop.run_turn_structured(prompt)
    changed=next(r for r in state.answer_requirements if r['id']==owner)
    assert changed.get('business_changes'),result
    assert all(next(r for r in state.answer_requirements if r['id']==old['id'])==old for old in other)
    assert len(state.accepted_answers)==3,result
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(o['status'] in {'answered','withdrawn'} for o in answer['requirement_outcomes']),answer['requirement_outcomes']
    history=model.audit_requests[-1]['historical_delivery']
    assert not history, 'The replaced old source is readable history, not current review evidence.'
    assert read_answer(loop.session_id,state.accepted_answers[-2])==prior_answer
    assert prior_answer['source_snapshot']['data_identities']!=answer['source_snapshot']['data_identities']
    from data_agent.agent.execution_control import BudgetExceeded
    previews=[r for r in state.tool_receipts if r['tool_name']=='preview_data' and r['arguments']['name']=='orders_v2']
    assert previews
    duplicate=deepcopy(previews[-1]['arguments'])
    with pytest.raises(BudgetExceeded,match='Low-value duplicate'):
        loop.context.turn_state.ensure_can_call('preview_data',duplicate,source_version=loop._tool_source_version('preview_data',duplicate))



def test_current_original_m04_missing_source_transition_is_independently_refused(http_engine,tmp_path,monkeypatch,host_reviews):
    """Original questions/CSV, current SDK; omit only the same-business transition."""
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient,RunTrace
    from scripts.testing.run_p08_real_matrix import _write_fixtures
    from tests.test_unknown_first_answer_review import _sdk_transport
    from tests.test_s5_main_turn import _events
    from tests.support.execution_authorization import is_authorization_request,authorization_response
    from tests.support.sdk_roundtrip import observe_roundtrips,assert_valid_roundtrips
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.publication.accepted_answers import read_answer

    class MissingTransition(ScriptedClient):
        authorizations=[]
        reviews=[]
        omissions=[]
        def chat(self,messages,system='',tools=None,**kwargs):
            if is_authorization_request(tools):
                request=json.loads(messages[-1]['content'])
                assert request['current_request']['text'] in spec['prompts']
                self.authorizations.append(deepcopy(request))
                return authorization_response(request,permitted=(
                    'start_analysis','continue_analysis','load_data','reload_data','preview_data','propose_hypotheses',
                    'compare_periods','replace_current_analysis_source','tool_search'))
            if '</accepted_answer_contract>\n' in system:
                key=self._s2_key(next(m['content'] for m in reversed(messages) if m['role']=='user'))
                response=self._s2_next(key,messages,system,tools)
                for call in response.tool_calls:
                    if call.name=='replace_current_analysis_source':self.omissions.append(deepcopy(call.arguments))
                response.tool_calls=[c for c in response.tool_calls if c.name!='replace_current_analysis_source']
                return response
            return super().chat(messages,system=system,tools=tools,**kwargs)
        def _audit_response(self,request):
            second=any(p['kind']=='request' and p['text']==spec['prompts'][1] for p in request['parts'].values())
            if second:
                # Current admission has refused dependent analysis before its
                # producer; do not invent a v2 comparison to reach this vote.
                response=self._response(text='')
                verdict={'command':'submit_review','decisions':{slot:{'disposition':'gap',
                    'reason':'原问要求同业务换源；缺该操作及获准的新版本分析。'} for slot in request['parts']}}
            else:
                response=super()._audit_response(request)
                verdict=json.loads(response.text)
            for slot,part in request['parts'].items():
                if part['kind']=='request' and part['text']==spec['prompts'][1]:
                    assert self.omissions==[{'data':'M04-hyp-v1','replacement':'M04-hyp-v2'}]
                    verdict['decisions'][slot]={'disposition':'gap','reason':'独立原问判据：新表正确数值不证明同一业务已换源；必要业务替换未执行。'}
            self.reviews.append(deepcopy(request))
            response.text=json.dumps(verdict,ensure_ascii=False)
            return response
    model=MissingTransition(RunTrace(tmp_path))
    spec=model._s2_inputs()['M04']
    fixtures=tmp_path/'original-inputs';fixtures.mkdir();_write_fixtures(fixtures)
    transport,rows=observe_roundtrips(monkeypatch,_sdk_transport(model))
    client=LLMClient(model_id='private/m04-missing-transition',max_tokens=65536,transport=transport,request_policy=ONE_SHOT)
    manager=AgentManager(client_factory=lambda **_:client,auxiliary_client_factory=client.for_purpose)
    app=create_app();app.config['agent_manager']=manager
    sid='current_m04_missing_transition';answers=[]
    with app.test_client() as http:
        for n,(filename,prompt) in enumerate(zip(spec['fixtures'],spec['prompts']),1):
            raw=(fixtures/filename).read_bytes()
            assert hashlib.sha256(raw).hexdigest()=={
                'M04-hyp-v1.csv':'f4e08a4807168b1c0adea09ed4caeaa31661571bc3baa6460a7ef7c4a87d29b4',
                'M04-hyp-v2.csv':'397e67926b263a70188e4730208575a1e6c4567f5e93a2cb084c8e9da17dfea0'}[filename]
            ticket=http.post('/api/upload',data={'file':(io.BytesIO(raw),filename)},content_type='multipart/form-data').get_json()
            events=_events(http.post('/api/chat',json={'session_id':sid,'message':prompt,'uploads':[ticket]}))
            (tmp_path/f'missing-transition-{n}.json').write_text(json.dumps(events,ensure_ascii=False),'utf-8')
            loop=manager.get(sid);state=loop.context.analysis_state
            assert len(state.accepted_answers)==n,events[-5:]
            answers.append(read_answer(sid,state.accepted_answers[-1]))
            if n==1:
                assert all(o['status']=='answered' for o in answers[0]['requirement_outcomes'])
                oldref=deepcopy(state.accepted_answers[0])
                oldraw=(http_engine[1].sessions_resolved/sid/oldref['path']).read_bytes()
                old_owner=state.active_business_requirement_id
                old_business=deepcopy(next(r for r in state.answer_requirements if r['id']==old_owner))
    assert len(model.authorizations)<=2 and len(model.reviews)==2
    assert model.omissions==[{'data':'M04-hyp-v1','replacement':'M04-hyp-v2'}]
    assert not any(r['tool_name']=='replace_current_analysis_source' for r in state.tool_receipts)
    assert any(o['status']!='answered' for o in answers[1]['requirement_outcomes'])
    assert {p['text'] for p in model.reviews[-1]['parts'].values()
            if p['kind']=='request' and p.get('purpose')!='business_obligation'}==set(spec['prompts'])
    # Unchanged v1 and the current v2 original are both audited; typed duties
    # retain their own source positions rather than masquerading as originals.
    refusal=[value for kind,value in events if kind=='tool_issue']
    assert refusal and refusal[0]['code']=='business_source_binding' and refusal[0]['name']=='propose_hypotheses'
    assert not any(r['tool_name'] in {'compare_periods','propose_hypotheses'} and r['arguments'].get('name')=='M04-hyp-v2' for r in state.tool_receipts)
    # No previous business was admitted after the missing native transition.
    # This is first-refusal evidence, not proof of old-business audit coverage.
    assert host_reviews[-1]['requirements']
    assert (http_engine[1].sessions_resolved/sid/oldref['path']).read_bytes()==oldraw
    assert read_answer(sid,oldref)==answers[0]
    assert state.active_business_requirement_id==old_owner
    current_business=deepcopy(next(r for r in state.answer_requirements if r['id']==old_owner))
    continuation, = current_business.pop('continuation_refs')
    assert continuation['original_text']==spec['prompts'][1]
    assert continuation['source_message_ref']!=old_business['source_message_ref']
    assert current_business==old_business
    assert_valid_roundtrips(rows)
    (tmp_path/'actual-sdk-roundtrips.json').write_text(json.dumps(rows,ensure_ascii=False,default=str),'utf-8')


def test_explicit_independent_new_business_total30_keeps_old_business_and_answer(engine):
    import pandas as pd
    from tests.test_native_business_contracts import run,seed
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.web.agent_manager import AgentManager
    from contextvars import Context
    loop,cfg=engine;seed(loop)
    run(loop,'独立业务A：计算orders总额。',[('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})], authorization_permissions='all')
    state=loop.context.analysis_state
    old_owner=state.active_business_requirement_id
    old_business=deepcopy(next(r for r in state.answer_requirements if r['id']==old_owner))
    old_ref=deepcopy(state.accepted_answers[-1]);old=read_answer(loop.session_id,old_ref)
    old_path=cfg.sessions_resolved/loop.session_id/old_ref['path'];old_raw=old_path.read_bytes()
    path=cfg.workspace_resolved/'independent30.csv';path.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame({'date':pd.date_range('2026-09-01',periods=3),'amount':[10,10,10]}).to_csv(path,index=False)
    model,result=run(loop,'另建独立业务B：加载新文件并计算新表amount总额；保留业务A与旧答。',[
        ('load_data',{'source':str(path),'name':'independent30'}),
        ('start_analysis',{'datasets':['independent30']}),
        ('describe_dataset',{'name':'independent30','record_count':False,'sum_columns':['amount']})], authorized_files=(path,),review_originals=('独立业务A：计算orders总额。',),
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'independent30','statistic':'sum'}], authorization_permissions='all')
    assert len(state.accepted_answers)==2,result
    fresh=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in fresh['requirement_outcomes'])
    assert state.active_business_requirement_id!=old_owner
    assert next(r for r in state.answer_requirements if r['id']==old_owner)==old_business
    assert any(c['value']==30 and c['target'].get('dataset')=='independent30' for c in fresh['source_snapshot']['claims'])
    assert not any(r['tool_name']=='replace_current_analysis_source' for r in state.tool_receipts)
    assert old_path.read_bytes()==old_raw and read_answer(loop.session_id,old_ref)==old
    manager=AgentManager(client_factory=lambda **_:object(),auxiliary_client_factory=object)
    cold=Context().run(manager.get_or_create,session_id=loop.session_id)
    assert read_answer(loop.session_id,cold.context.analysis_state.accepted_answers[0])==old
    assert read_answer(loop.session_id,cold.context.analysis_state.accepted_answers[-1])==fresh
