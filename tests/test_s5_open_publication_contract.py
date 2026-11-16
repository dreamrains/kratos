"""diag10 immutable counterexamples; SDK admission and original scope owners."""
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from tests.test_trusted_publication_semantics import engine

FIXTURE = Path('tests/fixtures/s5-refactor-diag10')


def original(number):
    manifest = json.loads((FIXTURE/'manifest.json').read_text('utf-8'))
    for name, sha in manifest['files'].items():
        assert 'sha256:'+hashlib.sha256((FIXTURE/name).read_bytes()).hexdigest() == sha
    return (json.loads((FIXTURE/f'audit-request-{number:02}.json').read_text('utf-8')),
            (FIXTURE/f'audit-response-{number:02}.txt').read_text('utf-8'))


def current_request(frozen):
    """Retain original bytes; the current author binds the explicit row count."""
    from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA
    from data_agent.agent.publication.answer_references import part_reference_catalog, verify_literal
    from data_agent.agent.publication.contracts import digest
    from data_agent.agent.publication.live_review import scoped_request
    request=deepcopy(frozen);request['schema']=AUDIT_REQUEST_SCHEMA
    for part in request['parts']:
        if part.get('kind')!='text' or '12 条观测' not in part['text']:
            continue
        catalog=part_reference_catalog(request,part)
        ref, = [key for key,row in catalog.items() if row['kind']=='quantity'
                and row['path']==[] and row['_claim']['label']=='记录数']
        assert part['text'].count('12 条观测')==1
        start=part['text'].index('12 条观测')
        binding=verify_literal({'ref':ref},catalog,'12',context_text=part['text'])
        binding.update(source={'start':start,'end':start+2},text_sha256=digest(part['text']))
        part['host_bindings']=[binding]
    return scoped_request(request)


@pytest.mark.parametrize('number,lengths,status', [(5,[732,626],'unavailable'),(7,[541,463],'incomplete')])
def test_diag10_exact_decisions_keep_length_rejection_and_part_location(number,lengths,status):
    from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA
    from data_agent.agent.publication.historical_documents import read_review_document
    from tests.support.audit_return import review_parts, admit_review
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.llm.client import Response, ToolCall
    from tests.support.audit_return import document, bind
    frozen, raw = original(number)
    old = read_review_document(raw)
    assert [len(d['reason']) for d in old['decisions']] == lengths
    with pytest.raises(ContractError) as historical:
        admit_review(frozen,Response(tool_calls=[ToolCall('replay','submit_review',old)]))
    assert historical.value.code=='audit_request_version'
    request=current_request(frozen)
    wire=document(request,old['decisions'])
    decisions, actual = review_parts(request,lambda q:bind(q,wire))
    assert actual == status
    for index,row in enumerate(old['decisions']):
        result = decisions[row['part_id']]
        if lengths[index] > 500:
            assert result['disposition']=='unassessed'
            assert result['issue']['code']=='invalid_text'
            assert result['issue']['path'][:2]==['decisions','part_'+str(index)]
            assert result['issue']['submitted_decision']['reason']==row['reason']
            assert request['parts'][index]['text']==frozen['parts'][index]['text']
        else:
            assert result['disposition']=='accept' and result['reason']==row['reason']
    # A former raw response cannot silently use the retired executable path.
    rejected, _ = review_parts(request,lambda _:raw)
    assert all(d['disposition']=='unassessed' for d in rejected.values())
    assert all(d['issue']['code']=='typed_audit_required' for d in rejected.values())
    assert original(number)[0]==frozen
    assert [p['text'] for p in request['parts']]==[p['text'] for p in frozen['parts']]


def test_actual_audit_sdk_schema_exposes_limits_and_host_binds_identity():
    from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA, review_frame
    from tests.support.audit_return import admit_review, review_parts
    from data_agent.agent.publication.live_review import review_view, INSTRUCTIONS
    from data_agent.llm.client import LLMClient, bind_request_frame, bind_request_purpose
    from data_agent.llm.request_policy import ONE_SHOT
    frozen,_=original(7);request=current_request(frozen)
    from tests.support.audit_return import document
    rows=[{'part_id':part['part_id'],'disposition':'accept','reason':'已定位当前证据。',
           'evidence_refs':part['requirement_ids']} for part in request['parts']]
    # This transport witness does not re-authorize the historical unbound
    # per-order arithmetic in the first paragraph. The original row-count
    # boundary remains a genuine positive with an explicit producer binding.
    rows[0]['disposition']='reject'
    row=rows[1]
    payload=document(request,rows)
    captured=[]
    def transport(**kwargs):
        captured.append(kwargs)
        assert kwargs['response_format']=={'type':'json_object'} and 'tools' not in kwargs
        view=json.loads(kwargs['messages'][-1]['content'])
        assert 'response_contract' not in view and view['parts']['part_1']['text']==frozen['parts'][1]['text']
        for field,value in [('reason','x'*501),('evidence_refs',['foreign']),('disposition','accepted')]:
            wrong=deepcopy(payload);wrong['decisions']['part_1'][field]=value
            refused,status=review_parts(request,lambda actual:bind(actual,wrong))
            assert status!='reviewed' and refused[row['part_id']]['disposition']=='unassessed'
        assert not {'snapshot_digest','draft_digest','request_digest','schema'} & payload.keys()
        return NS(choices=[NS(message=NS(content=json.dumps(payload),tool_calls=[]),finish_reason='stop')])
    client=LLMClient(model_id='private/m05-offline',max_tokens=4096,transport=transport,request_policy=ONE_SHOT)
    frame=review_frame(request)
    with bind_request_purpose('publication_review'),bind_request_frame(frame):
        response=client.chat_once([{'role':'user','content':json.dumps(review_view(request))}],system=INSTRUCTIONS,response_format={'type':'json_object'})
    submission=admit_review(request,response,expected_frame=frame)
    decisions,_=review_parts(request,lambda _:submission)
    assert decisions[row['part_id']]['disposition']=='accept' and len(captured)==1
    changed=deepcopy(request);changed['draft_digest']='sha256:changed'
    invalid,_=review_parts(changed,lambda _:submission)
    assert all(d['issue']['code']=='audit_identity' for d in invalid.values())


@pytest.mark.parametrize('fault',['text','mixed','duplicate_json','wrong_tool'])
def test_audit_channel_never_repairs_or_falls_back(fault):
    from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA, review_frame
    from tests.support.audit_return import admit_review, review_parts
    from data_agent.llm.client import Response,ToolCall,bind_request_frame,bind_request_purpose
    frozen,_=original(7);request=current_request(frozen)
    args='{"decisions":[],"decisions":[]}' if fault=='duplicate_json' else '{"decisions":[]}'
    call=ToolCall('a','other' if fault=='wrong_tool' else 'submit_review',{'decisions':[]},raw_arguments=args)
    frame=review_frame(request)
    with bind_request_purpose('publication_review'),bind_request_frame(frame):
        response=(Response(text=args) if fault in {'text','duplicate_json'} else
                  Response(text='',tool_calls=[call]*(2 if fault=='mixed' else 1)))
    result,status=review_parts(request,lambda _:admit_review(request,response,expected_frame=frame))
    expected={'text':'invalid_fields','duplicate_json':'duplicate_json_key',
              'mixed':'typed_audit_required','wrong_tool':'typed_audit_required'}[fault]
    assert status=='unavailable' and all(d['issue']['code']==expected for d in result.values())


def test_diag10_purpose_and_scope_rejection_are_still_explicit():
    from data_agent.agent.publication.contracts import HostSnapshot,encode
    from tests.support.publication_runtime import PublicationService
    answer=json.loads((FIXTURE/'answer-two.json').read_text('utf-8'))
    host=HostSnapshot(encode(answer['source_snapshot']))  # Historical scope replay, no fresh proof grant.
    active=host.as_dict()['requirements']
    source=next(r for r in active if not r['open_purposes'])
    style=next(r for r in active if 'conditional_action' in r['open_purposes'])
    date='c_defec8d30e73244014bb24d2'
    raw=encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[
        {'requirement_ids':[source['id']],'parts':[{'kind':'text','purpose':'knowledge','text':'旧错误目的仍拒绝。','claim_refs':[]}]},
        {'requirement_ids':[source['id'],style['id']],'parts':[{'kind':'text','purpose':'conditional_action','text':'旧未绑定日期引用仍拒绝。','claim_refs':[date]}]}]})
    result=PublicationService(host).publish(raw).as_dict()
    assert {i['code'] for i in result['issues']}=={'unrequested_purpose','unbound_text_claim'}
    assert source['context_claim_ids'] != style['context_claim_ids']


@pytest.mark.parametrize('relation',[True,False])
def test_explicit_presentation_reuse_inherits_only_original_verified_execution_context(relation):
    from tests.support.publication_runtime import bind_pre_root_requirements as bind_requirements
    from tests.test_trusted_publication_pipeline import claim
    source={'id':'r1','semantic_kind':'result','lifecycle_status':'active','business_scope':{'datasets':['orders']},
            'source_message_ref':'u1','source_data_identities':{},'necessary_deliveries':[]}
    style={'id':'r2','semantic_kind':'presentation','lifecycle_status':'active','business_scope':{},'source_message_ref':'u2'}
    if relation:
        style['context_sources']=[{k:deepcopy(source[k]) for k in ('business_scope','source_message_ref','source_data_identities')}|{'requirement_id':'r1'}]
    # A foreign execution on the same dataset is deliberately not an owned context.
    a=claim('owned');b=claim('foreign');b['basis_refs'][0]['receipt_id']='other'
    # Supply the original delivery projection, not inferred matches in this unit.
    # Empty required deliveries mean no execution authority and must never widen.
    bindings=bind_requirements(NS(answer_requirements=[source,style]),[a,b])
    assert not bindings['r2'].get('context_claim_ids')


@pytest.mark.parametrize('fault',[None,'no_relation','scope','version','withdrawn'])
def test_current_native_product_context_requires_explicit_unchanged_original_target(engine,fault):
    from tests.test_s5_typed_terminal import _computed
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import bind_pre_root_requirements as bind_requirements
    loop,_=engine
    _computed(loop)
    claims=snapshot_for_turn(loop).as_dict()['claims']
    # Root membership now follows the actual owned receipts. Preserve the
    # normal state instead of replacing it with a requirement-only namespace.
    state=deepcopy(loop.context.analysis_state)
    source=state.answer_requirements[0]
    assert source['request_root'] and state.tool_receipts
    relation={k:deepcopy(source[k]) for k in ('business_scope','source_message_ref','source_data_identities')}|{'requirement_id':source['id']}
    style={'id':'style','semantic_kind':'presentation','lifecycle_status':'active','business_scope':{},'source_message_ref':'next',
           'context_sources':[relation]}
    if fault=='no_relation':style.pop('context_sources')
    if fault=='scope':source['business_scope']['parameters']={'filter':'new'}
    if fault=='version':source['source_data_identities']={'M01-sales':{'version_id':'new','fingerprint':'new'}}
    if fault=='withdrawn':source['lifecycle_status']='withdrawn'
    foreign=deepcopy(claims[-1]);foreign['id']='other-execution'
    for ref in foreign['basis_refs']:ref['receipt_id']='other-receipt'
    state.answer_requirements.append(style)
    bindings=bind_requirements(state,claims+[foreign])
    context=bindings['style'].get('context_claim_ids',[])
    if fault is None:
        assert len(context)>2 and set(context)==set(bindings[source['id']]['context_claim_ids'])-{'other-execution'}
        assert 'other-execution' not in context
    else:
        assert not context
