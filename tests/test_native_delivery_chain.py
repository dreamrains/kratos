"""diag19 originals across discovery, publication and canonical request ownership."""
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import zipfile

import pytest
from jsonschema import Draft7Validator
from tests.test_trusted_publication_semantics import engine

ART = Path('artifacts/s5-native-diagnostic19-r1')

def original(name):
    manifest=json.loads((ART/'closed-run-manifest.json').read_text('utf-8'))
    with zipfile.ZipFile(ART/'closed-run-originals.zip') as archive:
        raw=archive.read(name)
    assert 'sha256:'+hashlib.sha256(raw).hexdigest()==manifest['files'][name]['sha256']
    return json.loads(raw)

def review19():
    request=original('provider-requests/0008-request.json')
    response=original('provider-requests/0008-response.json')
    return json.loads(request['messages'][-1]['content']),json.loads(response['choices'][0]['message']['tool_calls'][0]['function']['arguments'])

def original_main_response(number):
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from types import SimpleNamespace
    q=original(f'provider-requests/{number:04}-request.json')
    chunks=original(f'provider-requests/{number:04}-response.json')
    def obj(v):
        if isinstance(v,dict):return SimpleNamespace(**{k:obj(x) for k,x in v.items()})
        return [obj(x) for x in v] if isinstance(v,list) else v
    client=LLMClient(model_id='private/diag19-original',max_tokens=65536,
        transport=lambda **_:iter(obj(chunks)),request_policy=ONE_SHOT)
    return list(client.stream_chat_structured(messages=q['messages'][1:],system=q['messages'][0]['content'],
        tools=[t['function'] for t in q['tools']]))[-1].response

@pytest.mark.parametrize('number,expected',[(1,['describe_dataset','describe_dataset','tool_search']),
    (2,['tool_search','tool_search']),(3,['submit_answer']),(5,['describe_dataset','describe_dataset']),
    (6,[]),(7,['submit_answer'])])
def test_diag19_complete_original_main_responses_replay_through_sdk(number,expected):
    response=original_main_response(number)
    assert [c.name for c in response.tool_calls]==expected
    q=original(f'provider-requests/{number:04}-request.json')
    schemas={t['function']['name']:t['function']['parameters'] for t in q['tools']}
    for call in response.tool_calls:Draft7Validator(schemas[call.name]).validate(call.arguments)

@pytest.mark.parametrize('query,expected',[
    ('读取数据行明细 preview rows read_file','preview_data'),
    ('run_python python 执行计算','run_python'),
    ('preview head 查看前几行 数据预览','preview_data'),
    ('compare periods difference 比较','compare_periods'),
])
def test_original_and_cross_interface_search_queries_find_actual_capability(engine,query,expected):
    from data_agent.tools.registry import tool_search
    result=json.loads(tool_search(query))
    assert expected in [t['name'] for t in result['tools']]
    assert result['matches']==result['returned']==len(result['tools'])
    found=next(t for t in result['tools'] if t['name']==expected)
    assert set(found)=={'name','description','description_truncated','relevance'} and len(found['description'])<=200

def test_core_domain_operations_are_in_actual_first_sdk_view(engine):
    loop,_=engine
    loop._reset_turn_tracking()
    loop.messages.append(dict(role='user',content='检验当前orders数据。',request_id='native-first-view'))
    loop._prepare_analysis_turn('检验当前orders数据。')
    required={'preview_data','propose_hypotheses','record_evidence_record',
              'continue_analysis','replace_current_analysis_source','withdraw_current_analysis'}
    from data_agent.agent.execution_authorization import authorize_once
    from tests.support.execution_authorization import FixedAuthorizationClient
    front=FixedAuthorizationClient(permitted=required)
    previous_auxiliary=loop.auxiliary_llm_client
    try:
        loop.auxiliary_llm_client=front
        authorize_once(loop)
    finally:
        loop.auxiliary_llm_client=previous_auxiliary
    assert len(front.requests)==1
    assert front.requests[0]['current_request']['text']=='检验当前orders数据。'
    assert front.requests[0]['binding']['request_id']=='native-first-view'
    definitions={t['name']:t for t in loop._prepare_provider_request()['tools']}
    assert required<=definitions.keys()
    from data_agent.tools.registry import registry
    assert all(definitions[n]['parameters']==registry.get(n).argument_schema() for n in required)

def test_diag19_original_review_is_readonly_and_current_return_preserves_same_owner_fact():
    from data_agent.agent.publication.audit import AuditSubmission
    from data_agent.agent.publication.historical_audit import audit_tool_definition
    from tests.support.audit_return import review_parts
    from data_agent.agent.publication.contracts import digest,encode
    request,response=review19()
    assert list(Draft7Validator(audit_tool_definition(request)['parameters']).iter_errors(response))
    old,status=review_parts(request,lambda _:AuditSubmission(digest(encode(request)),encode(response)))
    assert status!='reviewed' and old['s4p0']['disposition']=='unassessed'
    from tests.support.audit_return import bind,document
    current=document(request,response['decisions'])
    Draft7Validator(audit_tool_definition(request)['parameters']).validate(current)
    decisions,status=review_parts(request,lambda _:bind(request,current))
    assert status=='reviewed' and all(v['disposition']=='accept' for v in decisions.values())
    assert 'c_8db5346c814d57a099d1dae0' in decisions['s4p0']['evidence_refs']

@pytest.mark.parametrize('ref',['foreign-session-fact','other-business-fact'])
def test_review_scope_does_not_become_all_visible_or_cross_business_evidence(ref):
    from data_agent.agent.publication.audit import AuditSubmission
    from tests.support.audit_return import review_parts
    from data_agent.agent.publication.contracts import digest,encode
    request,response=review19()
    if ref=='other-business-fact':
        claim=deepcopy(request['claims'][0]);claim['id']=ref;request['claims'].append(claim)
        req=deepcopy(request['requirements'][0]);req.update(id='other-task',claim_ids=[ref],context_claim_ids=[ref])
        request['requirements'].append(req)
    response['decisions'][0]['evidence_refs']=[ref]
    from tests.support.audit_return import bind,document
    current=document(request,response['decisions'])
    decisions,status=review_parts(request,lambda _:bind(request,current))
    assert decisions['s4p0']['disposition']=='unassessed'
    assert decisions['s4p0']['issue']['code']=='audit_evidence'
    assert decisions['s5p0']['disposition']=='accept'

def test_original_repeated_gap_is_host_body_and_new_publish_has_one_original_request_block():
    from data_agent.agent.publication.contracts import HostSnapshot,encode
    from tests.support.audit_return import HistoricalPublicationService as PublicationService
    from tests.test_s5_retained_publication import fixed_review
    state=original('sessions/c273ae2101fe/analysis_state.json')
    ref=state['accepted_answers'][-1]
    manifest=json.loads((ART/'closed-run-manifest.json').read_text('utf-8'))
    name=next(n for n in manifest['files'] if '/analyses/answer_' in n and original(n)['answer_id']==ref['answer_id'])
    old=original(name);host=HostSnapshot(encode(old['source_snapshot']))
    root=next(r for r in old['source_snapshot']['requirements'] if r.get('request_root'))
    assert old['body'].count(root['source_request']+'：')==3
    sections=[dict(requirement_ids=[r['id']],parts=[dict(kind='claim',ref=c) for c in r['claim_ids']])
              for r in old['source_snapshot']['requirements'] if not r['withdrawn']]
    answer=PublicationService(host,auditor=fixed_review([],coverage='reject')).publish(
        encode(dict(schema=CURRENT_ANSWER_SCHEMA,sections=sections))).as_dict()
    assert answer['source_snapshot']==old['source_snapshot']
    returned_requirements=answer['source_snapshot']['requirements']
    assert len(returned_requirements)==3 and {r['id'] for r in returned_requirements}=={r['id'] for r in old['source_snapshot']['requirements']}
    assert all(r['source_turn']==root['source_turn'] and r['source_request']==root['source_request'] for r in returned_requirements)
    root_gaps=[t for t in answer['render_trace'] if t['kind']=='gap' and t['ref']==root['id']]
    assert len(root_gaps)==1 and root_gaps[0]['requirement_ids']==[root['id']]
    assert root_gaps[0]['rendered_text']=='原请求：部分完成；原请求必要交付尚未核定。'
    assert answer['body'].count(root_gaps[0]['rendered_text'])==1
    assert all(o['status']=='partial' for o in answer['requirement_outcomes'])
    assert '| 记录数 | 3 条 |' in answer['body'] and '| amount：sum | 30（单位未知） |' in answer['body']
    gaps=[t for t in answer['render_trace'] if t['kind']=='gap']
    assert len(gaps)==3 and len({(t['start'],t['end']) for t in gaps})==1
    for t in gaps:assert answer['body'][t['start']:t['end']]==t['rendered_text']
    assert {o['requirement_id'] for o in answer['requirement_outcomes']}=={r['id'] for r in old['source_snapshot']['requirements']}

def test_original_domain_records_are_visible_to_main_and_original_once_review(engine):
    from tests.test_native_business_contracts import run,seed
    loop,_=engine;seed(loop)
    candidates=[dict(statement='amount存在变化',claim_type='descriptive',target_metrics=['amount'],decision_rule={'predicate':'changed'}),
                dict(statement='渠道造成变化',claim_type='causal',target_metrics=['amount'])]
    model,_=run(loop,'检验两种竞争假设，保留原版本关系。',[
        ('propose_hypotheses',dict(data='orders',candidates=candidates)),
        ('compare_periods',dict(name='orders',date_col='day',period_a='2026-09-01~2026-09-06',period_b='2026-09-07~2026-09-12',metrics='amount'))])
    req=next(r for r in model.audit_requests[-1]['requirements'] if r.get('request_root'))
    registered=loop.context.analysis_state.hypothesis_sets
    assert registered and req['business_context']['hypothesis_sets']==[
        {k:v[k] for k in ('id','dataset','sha256','source_data_identity')} for v in registered]
    assert req['business_context']['source_changes']==[]
