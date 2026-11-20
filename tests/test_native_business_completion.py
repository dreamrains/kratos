from data_agent.agent.publication.snapshots import freeze_host_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""diag20 originals and business completion across SDK, publisher and App.

Fixed review decisions test ownership and admission, never natural semantics.
"""
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
import zipfile

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_trusted_publication_pipeline import claim, requirement, snapshot, draft, text_part, outcomes
from tests.support.audit_return import bind
from tests.test_publication_audit_view import host_reviews

ART=Path('artifacts/s5-native-diagnostic20-r1')

def original(name):
    manifest=json.loads((ART/'closed-run-manifest.json').read_text('utf-8'))
    with zipfile.ZipFile(ART/'closed-run-originals.zip') as z:raw=z.read(name)
    assert 'sha256:'+hashlib.sha256(raw).hexdigest()==manifest['files'][name]['sha256']
    return raw

def sdk_response(number):
    from data_agent.llm.client import LLMClient, _parse_response
    from data_agent.llm.request_policy import ONE_SHOT
    q=json.loads(original(f'provider-requests/{number:04}-request.json'))
    raw=json.loads(original(f'provider-requests/{number:04}-response.json'))
    def obj(v):
        if isinstance(v,dict):return SimpleNamespace(**{k:obj(x) for k,x in v.items()})
        return [obj(x) for x in v] if isinstance(v,list) else v
    if number in (6,12):return _parse_response(obj(raw))
    client=LLMClient(model_id='private/diag20-original',max_tokens=65536,
        transport=lambda **_:iter(obj(raw)),request_policy=ONE_SHOT)
    return list(client.stream_chat_structured(q['messages'][1:],system=q['messages'][0]['content'],
        tools=[t['function'] for t in q['tools']]))[-1].response

@pytest.mark.parametrize('number',range(1,13))
def test_complete_diag20_sdk_originals_replay(number):
    from jsonschema import Draft7Validator
    q=json.loads(original(f'provider-requests/{number:04}-request.json'))
    response=sdk_response(number)
    definitions={t['function']['name']:t['function']['parameters'] for t in q['tools']}
    for call in response.tool_calls:Draft7Validator(definitions[call.name]).validate(call.arguments)
    if number in (6,12):assert response.tool_calls[0].name=='submit_review'
    else:assert 'replace_current_analysis_source' not in [c.name for c in response.tool_calls]

def test_exact_diag20_publisher_original_cannot_sign_missing_business_contract():
    from data_agent.agent.publication.contracts import HostSnapshot, encode
    from data_agent.agent.publication.service import PublicationService
    old=json.loads(original('sessions/fc66f78b490c/analyses/answer_4941a05c3f47a205f2868fb5.json'))
    review=json.loads(json.loads(original('provider-requests/0012-request.json'))['messages'][-1]['content'])
    sections=[]
    for node in review['answer_context']['nodes']:
        sections.append({'requirement_ids':node['requirement_ids'],
            'parts':[{k:v for k,v in node.items() if k not in ('part_id','requirement_ids')}]})
    response=sdk_response(12)
    def original_review(request):
        from tests.support.audit_return import admit_review
        return admit_review(request,response)
    answer=compose_component(PublicationService(freeze_host_snapshot(**{key: value for key, value in old['source_snapshot'].items() if key != 'schema'}),auditor=original_review), sections=_component_json.loads(encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':sections})).get('sections', [])).as_dict()
    assert any(o['status']!='answered' for o in answer['requirement_outcomes'])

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
    run(loop,'原业务计算orders总额。',[('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})])
    path=cfg.workspace_resolved/'new.csv';path.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame({'amount':[10,10,10]}).to_csv(path,index=False)
    model,_=run(loop,'同一业务换成新表重新计算。',[
        ('load_data',{'source':str(path),'name':'orders_v2'}),
        ('replace_current_analysis_source',{'data':'orders','replacement':'orders_v2'}),
        ('describe_dataset',{'name':'orders_v2','record_count':False,'sum_columns':['amount']})])
    request=deepcopy(host_reviews[-1]);part=next(p for p in request['parts'] if p.get('text')=='同一业务换成新表重新计算。')
    from data_agent.agent.publication.review_contract import PROTOCOL
    assert model.audit_requests[-1]['protocol'] == PROTOCOL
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


def test_read_new_source_then_replace_keeps_original_current_business(engine):
    import pandas as pd
    from tests.test_native_business_contracts import run,seed
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine;seed(loop)
    args={'name':'orders','record_count':False,'sum_columns':['amount']}
    run(loop,'独立业务B计算orders总额。',[('describe_dataset',args)])
    state=loop.context.analysis_state
    other=deepcopy(state.answer_requirements)
    run(loop,'当前业务A查看orders前三行并计算总额。',[
        ('preview_data',{'name':'orders','n':3}),('describe_dataset',args)])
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
    loop.client=loop.auxiliary_llm_client=model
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

def test_actual_m04_original_two_turns_cannot_be_all_answered(engine,tmp_path):
    from data_agent.llm.client import StreamComplete
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient, RunTrace
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.accepted_answers import read_answer
    class Replay(ScriptedClient):
        mains=iter([1,2,3,4,5,7,8,9,10,11]);reviews=iter([6,12])
        def stream_chat_structured(self,messages,tools=None,system=None):
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(tools):
                yield StreamComplete(response=self.chat(messages,tools=tools,system=system));return
            yield StreamComplete(response=sdk_response(next(self.mains)))
        def chat(self,messages,tools=None,system=None):
            from tests.support.execution_authorization import is_authorization_request,authorization_response
            if is_authorization_request(tools):
                request=json.loads(messages[-1]['content'])
                assert request['current_request']['text'] in spec['prompts']
                from copy import deepcopy
                self.authorization_requests=getattr(self,'authorization_requests',[])+[deepcopy(request)]
                return authorization_response(request,permitted='all')
            return sdk_response(next(self.reviews))
    model=Replay(RunTrace(tmp_path));app=create_app()
    app.config['agent_manager']=AgentManager(client_factory=lambda **_:model,auxiliary_client_factory=lambda:model)
    f=json.loads(original('freeze.json'));spec=f['scenario_inputs']['M04'];sid='diag20_original_full'
    with app.test_client() as http:
        for n,(filename,prompt) in enumerate(zip(spec['fixtures'],spec['prompts']),1):
            raw=original('fixtures/'+filename)
            ticket=http.post('/api/upload',data={'file':(io.BytesIO(raw),filename)},content_type='multipart/form-data').get_json()
            result=http.post('/api/chat',json={'session_id':sid,'message':prompt,'uploads':[ticket]})
            text=result.get_data(as_text=True);(tmp_path/f'original-turn-{n}.sse').write_text(text,'utf-8')
            assert 'event: turn_end' in text,text[-1500:]
        state=load_analysis_state(sid)
        assert state.accepted_answers
        assert len(model.authorization_requests)==2
        assert not state.active_business_requirement_id
        assert not any(r.get('business_requirement_id') for r in state.answer_requirements)
        for reference in state.accepted_answers:
            answer=read_answer(sid,reference)
            assert any(o['status']!='answered' for o in answer['requirement_outcomes'])
            assert not any(r.get('business_context') for r in answer['source_snapshot']['requirements'])
