"""Original diag11 wire envelopes, whole-answer ownership and dependency exits."""
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from tests.test_trusted_publication_semantics import engine

FIXTURE=Path('tests/fixtures/s5-refactor-diag11')

def original(name):
    manifest=json.loads((FIXTURE/'manifest.json').read_text('utf-8'))
    raw=(FIXTURE/name).read_bytes()
    assert 'sha256:'+hashlib.sha256(raw).hexdigest()==manifest['files'][name]
    return json.loads(raw)

def sdk(value):
    return NS(**{k:sdk(v) for k,v in value.items()}) if isinstance(value,dict) else [sdk(v) for v in value] if isinstance(value,list) else value

@pytest.mark.parametrize('number', range(1, 8))
def test_diag12_complete_original_sdk_responses_and_publication_boundary(number):
    from data_agent.llm.client import LLMClient, StreamComplete
    from data_agent.llm.request_policy import ONE_SHOT
    from tests.support.audit_return import admit_review, review_parts
    folder = Path('tests/fixtures/s5-refactor-diag12')
    manifest = json.loads((folder/'manifest.json').read_text('utf-8'))
    def read(name):
        raw = (folder/name).read_bytes()
        assert 'sha256:'+hashlib.sha256(raw).hexdigest() == manifest['files'][name]
        return json.loads(raw)
    wire, envelope = read(f'{number:04}-request.json'), read(f'{number:04}-response.json')
    seen = []
    def transport(**kwargs):
        seen.append(kwargs)
        assert kwargs['tools'] == wire['tools']
        return iter(sdk(envelope)) if isinstance(envelope, list) else sdk(envelope)
    client = LLMClient(model_id='private/diag12-offline', max_tokens=4096,
                       transport=transport, request_policy=ONE_SHOT)
    args = dict(system=wire['messages'][0]['content'], tools=[t['function'] for t in wire['tools']])
    if isinstance(envelope, list):
        response = next(e.response for e in client.stream_chat_structured(wire['messages'][1:], **args)
                        if isinstance(e, StreamComplete))
    else:
        response = client.chat(wire['messages'][1:], **args)
        request = json.loads(wire['messages'][-1]['content'])
        rows, status = review_parts(request, lambda _: admit_review(request, response))
        assert all(r['disposition']=='accept' for r in response.tool_calls[0].arguments['decisions'])
        assert status=='unavailable' and rows
        assert all(r['disposition']=='unassessed' for r in rows.values())
        # Keep the historical semantic misjudgment visible, never resign it.
        if number == 7:
            assert '可直接作为对账与汇报口径' in read('answer-2.json')['body']
            assert 'answer_baselines' not in request['answer_context']
    if number in (4, 6):
        assert response.tool_calls[0].name == 'submit_answer'
        body = read('answer-1.json' if number == 4 else 'answer-2.json')['body']
        assert len(response.tool_calls[0].arguments['content']) == 3
        assert all(p['text'] in body for p in response.tool_calls[0].arguments['content'])
    assert len(seen) == 1


@pytest.mark.parametrize('fault', ['ambiguous', 'other_goal', 'other_session', 'tampered', 'source_changed'])
def test_rewrite_baseline_requires_exact_offered_current_accepted_object(engine, fault):
    from dataclasses import replace
    import pandas as pd
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.contracts import ContractError, encode
    from tests.support.m05_transport import M05Transport
    from data_agent.agent.publication.runtime import read_answer
    from tests.test_s5_method_parameters import _actual_frame
    from data_agent.tools.data_io import _record_trust_workflow
    loop, cfg = engine
    df = pd.DataFrame({'amount':[10]*12})
    loop.context.workspace.add('orders', df)
    loop.context.workspace.save_meta(loop.session_id)
    with use_agent_context(loop.context):
        _record_trust_workflow(session_id=loop.session_id, state=loop.context.analysis_state, dataset='orders',
            df=df, applied=[], needs_confirm=[], quality={}, interpretation_data={}, detail_path='')
    loop.client = LLMClient(model_id='private/m05-offline', max_tokens=4096, transport=M05Transport(), request_policy=ONE_SHOT)
    loop.auxiliary_llm_client = loop.client.for_purpose()
    loop.run_turn_structured('计算当前记录数和amount总额')
    loop._reset_turn_tracking()
    loop.messages.append({'role':'user','content':'按原答案给业务负责人改写','request_id':'rewrite'})
    loop._prepare_analysis_turn('按原答案给业务负责人改写')
    frame = _actual_frame(loop)
    view = json.loads(frame.view_json)
    baseline = view['reusable_answers'][0]
    saved = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert 'body' not in baseline and 'published_products' not in baseline
    complete = frame.answer_baseline(loop, 'answer_0')
    for key in ('answer_id', 'turn_id', 'session_id', 'content_sha256', 'requirement_outcomes'):
        assert baseline[key] == complete[key] == saved[key]
    assert complete['body'] == saved['body']
    assert set(baseline['source_requirement_ids']) == set(complete['source_requirement_ids'])
    if fault == 'source_changed':
        assert loop._active_request_frame is frame
        assert frame.answer_baseline(loop, 'answer_0', with_products=True)[0] == complete
    if fault == 'ambiguous':
        view['reusable_answers'].append(deepcopy(baseline))
    elif fault == 'other_session':
        view['reusable_answers'][0]['session_id'] = 'another-session'
    elif fault == 'tampered':
        ref = loop.context.analysis_state.accepted_answers[0]
        path = cfg.sessions_resolved/loop.session_id/ref['path']
        path.write_bytes(path.read_bytes()+b' ')
    elif fault == 'source_changed':
        loop.prepare_for_bound_upload()
        assert not loop.context.workspace.add('orders', pd.DataFrame({'amount':[999]})).startswith('Error:')
    # Metadata-envelope faults keep their original exact layer. A real source
    # change must use the actual active frame, never a copied owner that would
    # fail request_frame before reaching the current-source fence.
    if fault != 'source_changed':
        frame = replace(frame, view_json=encode(view))
    with pytest.raises(ContractError) as rejected:
        frame.answer_baseline(loop, 'unoffered' if fault == 'other_goal' else 'answer_0',
            with_products=(fault == 'source_changed'))
    if fault == 'source_changed':
        assert rejected.value.code == 'stale_answer_baseline'
        assert isinstance(rejected.value.__cause__, ContractError)
        assert rejected.value.__cause__.code == 'stale_request_source'


def test_interleaved_host_context_cannot_duplicate_a_real_tool_result(engine):
    loop, _ = engine
    messages = [{'role':'assistant','tool_calls':[{'id':'first'}]},
        {'role':'system','content':'host-owned request context'},
        {'role':'tool','tool_call_id':'first','content':'{"ok":true}'},
        {'role':'user','content':'next request'},
        {'role':'assistant','tool_calls':[{'id':'second'}]}]
    loop.messages = deepcopy(messages)
    loop._repair_broken_tool_sequence()
    assert loop.messages[:4] == messages[:4]
    assert [m['tool_call_id'] for m in loop.messages if m['role']=='tool'] == ['first','second']


def test_required_statistics_keep_their_meaning_without_model_restatement(engine):
    from tests.test_s5_typed_terminal import _computed, _submission
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from data_agent.agent.publication.runtime import snapshot_for_turn
    from tests.support.audit_return import HistoricalPublicationService as PublicationService
    loop, _ = engine
    frame = _computed(loop)
    draft = prepare_terminal_draft(loop, _submission(frame))
    from tests.test_s5_retained_publication import fixed_review
    answer = PublicationService(snapshot_for_turn(loop),auditor=fixed_review([])).publish(draft).as_dict()
    from tests.support.rendered_text import has_number
    assert has_number(answer['body'],'记录数',12) and has_number(answer['body'],'amount：sum',120)
    assert '业务实体去重' in answer['body'] and '原始数值求和' in answer['body'] and '单位未知' in answer['body']
    assert not [n for n in answer['render_trace'] if n['kind']=='text']


@pytest.mark.parametrize('rewrite', [False, True])
def test_first_request_style_and_rewrite_have_distinct_baseline_requirements(engine, rewrite):
    from tests.test_s5_method_parameters import _prepare, _actual_frame
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.llm.client import Response, ToolCall
    loop,_=engine
    _prepare(loop);frame=_actual_frame(loop)
    before=deepcopy(loop.context.analysis_state.__dict__)
    payload={'source_answer':'answer_0','audience':'business','scope':'turn','content':[]} if rewrite else {
        'content':[{'purpose':'limitation','text':'当前答复保留原范围与限制。'}]}
    response=Response(tool_calls=[ToolCall('style','rewrite_answer' if rewrite else 'submit_answer',payload)])
    response.request_frame=frame
    if rewrite:
        with pytest.raises(ContractError):prepare_terminal_draft(loop,response)
        assert loop.context.analysis_state.__dict__==before
    else:
        candidate=prepare_terminal_draft(loop,response).as_dict()
        assert any(p.get('text')=='当前答复保留原范围与限制。' for s in candidate['sections'] for p in s['parts'])
        assert not any(r.get('source_answer_id') for r in loop.context.analysis_state.answer_requirements)


def test_original_request_coverage_cannot_be_defined_away_by_selected_deliveries():
    from tests.test_trusted_publication_pipeline import claim, requirement, snapshot
    from data_agent.agent.publication.contracts import encode
    from tests.support.audit_return import HistoricalPublicationService as PublicationService
    from tests.support.audit_return import bind
    original = '请交付记录数和amount总额。'
    req = {**requirement('original', claims=['rows']), 'source_request':original}
    host = snapshot(requirements=[req], claims=[claim('rows',value=12),claim('amount',value=120)])
    seen = []
    def review(request):
        seen.append(request)
        part = next(p for p in request['parts'] if p['kind']=='request')
        assert part['text'] == original
        assert [n['ref'] for n in request['answer_context']['nodes']] == ['rows']
        return bind(request, document(request,[{'part_id':part['part_id'],'disposition':'reject',
            'reason':'独立原请求oracle要求两个值；草案只交付记录数，未交付amount总额。','evidence_refs':['original']}]))
    answer = PublicationService(host, auditor=review).publish(encode({'schema':CURRENT_ANSWER_SCHEMA,
        'sections':[{'requirement_ids':['original'],'parts':[{'kind':'claim','ref':'rows'}]}]})).as_dict()
    assert len(seen)==1 and answer['requirement_outcomes'][0]['status']=='partial'
    assert '12' in answer['body'] and '120' not in answer['body']


def test_diag12_upgrade_rejection_keeps_independent_valid_delivery_on_normal_loop(engine):
    import pandas as pd
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.runtime import read_answer
    from tests.support.m05_transport import M05Transport, BUSINESS_CONTENT
    from data_agent.tools.data_io import _record_trust_workflow
    loop, _ = engine
    df = pd.DataFrame({'amount':[10]*12})
    loop.context.workspace.add('orders',df); loop.context.workspace.save_meta(loop.session_id)
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='orders',
        df=df,applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from tests.support.m05_transport import FIRST_CONTENT

    class Reviewer(M05Transport):
        def __call__(self, **kwargs):
            if kwargs['messages'][0]['content'] != INSTRUCTIONS:
                return super().__call__(**kwargs)
            assert kwargs.get('response_format') == {'type':'json_object'} and not kwargs.get('tools')
            view = json.loads(kwargs['messages'][-1]['content'])
            self.audit_requests.append(view)
            known = {part['text'] for part in FIRST_CONTENT + BUSINESS_CONTENT}
            decisions = {}
            for slot, part in view['parts'].items():
                if part['kind']=='style':
                    assert part['style']['style']=='business' and part['segments']
                    decisions[slot] = {'disposition':'gap','reason':'整份改写不能保留无依据的对账升级。'}
                elif part['text'] in known:
                    decisions[slot] = {'disposition':'accept','reason':'保留独立有效的描述和限制。'}
                else:
                    assert '可直接作为对账与汇报口径' in part['text']
                    decisions[slot] = {'disposition':'gap','reason':'原答复没有核实业务实体去重和对账口径。'}
            payload = json.dumps({'command':'submit_review','decisions':decisions}, ensure_ascii=False)
            return NS(choices=[NS(message=NS(content=payload, tool_calls=[]), finish_reason='stop')])

    transport=Reviewer(fault='diag12_upgrade')
    loop.client=LLMClient(model_id='private/m05-offline',max_tokens=4096,transport=transport,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()
    loop.run_turn_structured('计算当前记录数和amount总额')
    first=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    loop.run_turn_structured('给业务负责人改写，保留数字与限制')
    second=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    offer, = [row for view in transport.main_views for row in view.get('reusable_answers', [])]
    assert offer['answer_id'] == first['answer_id'] and offer['content_sha256'] == first['content_sha256']
    assert 'body' not in offer
    audit = transport.audit_requests[-1]
    assert any('可直接作为对账与汇报口径' in p['text'] for p in audit['parts'].values())
    assert first['body'] not in json.dumps(audit, ensure_ascii=False)
    assert any(t.get('reason') == '原答复没有核实业务实体去重和对账口径。' for t in second['render_trace'])
    assert '可直接作为对账与汇报口径' not in second['body']
    assert BUSINESS_CONTENT[2]['text'] in second['body']
    facts = [t for t in second['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted']
    assert len(facts) == 2 and len({(t['start'], t['end']) for t in facts}) == 1
    assert '12 条' in facts[0]['rendered_text'] and '120（单位未知）' in facts[1]['rendered_text']
    assert '业务实体去重' in second['body']
    assert any(o['status']!='answered' for o in second['requirement_outcomes'])
    assert len(transport.audit_requests)==2
    assert sum(r['tool_name']=='describe_dataset' for r in loop.context.analysis_state.tool_receipts)==1

@pytest.mark.parametrize('number,text_length',[(5,119),(7,0)])
def test_diag11_complete_sdk_response_typed_authority_and_original_verdicts(number,text_length):
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from tests.support.audit_return import admit_review, review_parts
    wire=original(f'{number:04}-request.json'); envelope=original(f'{number:04}-response.json')
    request=json.loads(wire['messages'][-1]['content'])
    seen=[]
    def transport(**kwargs):
        seen.append(kwargs)
        assert kwargs['tools']==wire['tools']
        return sdk(envelope)
    client=LLMClient(model_id='private/diag11-offline',max_tokens=4096,transport=transport,request_policy=ONE_SHOT)
    response=client.chat(wire['messages'][1:],system=wire['messages'][0]['content'],tools=[t['function'] for t in wire['tools']])
    assert len(response.text)==text_length
    rows,status=review_parts(request,lambda _:admit_review(request,response))
    assert all(r['disposition']=='accept' for r in response.tool_calls[0].arguments['decisions'])
    assert status=='unavailable' and rows and all(r['disposition']=='unassessed' for r in rows.values())
    assert len(seen)==1
    # Replaying the bad historical accept is mechanical evidence, never a
    # semantic endorsement of the original unsupported source/use sentences.
    if number==7:
        answer=original('answer-2.json')
        assert '更接近测试或样本数据' in answer['body'] and '可直接作为对账基准数' in answer['body']

def test_actual_client_rejects_invalid_schema_before_external_transport():
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from jsonschema.exceptions import SchemaError
    calls=[]
    client=LLMClient(model_id='private/offline',max_tokens=4096,transport=lambda **kw:calls.append(kw),request_policy=ONE_SHOT)
    with pytest.raises(SchemaError):
        client.chat([{'role':'user','content':'x'}],tools=[{'name':'broken','description':'x','parameters':{'type':'object','allOf':[]}}])
    assert not calls

def test_diag11_original_complete_main_stream_keeps_proposal_and_part_ownership():
    from data_agent.llm.client import LLMClient,StreamComplete
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.contracts import HostSnapshot,encode
    from tests.support.audit_return import HistoricalPublicationService as PublicationService
    from jsonschema import Draft7Validator
    wire=original('0006-request.json'); chunks=original('0006-response.json')
    client=LLMClient(model_id='private/diag11-offline',max_tokens=4096,
        transport=lambda **_:iter(sdk(chunks)),request_policy=ONE_SHOT)
    response=next(e.response for e in client.stream_chat_structured(wire['messages'][1:],
        system=wire['messages'][0]['content'],tools=[t['function'] for t in wire['tools']]) if isinstance(e,StreamComplete))
    call=response.tool_calls[0]
    assert len(response.tool_calls)==1 and call.name=='submit_answer'
    Draft7Validator(next(t['function']['parameters'] for t in wire['tools'] if t['function']['name']==call.name)).validate(call.arguments)
    source='rq_c686869be3f438251872'
    assert all(p['goal_refs']==[source] for p in call.arguments['content'])
    assert call.arguments['turn_proposal']['changes'][1]['presentation']['role']=='style'
    host=HostSnapshot(encode(original('answer-2.json')['source_snapshot']))
    sections=[{'requirement_ids':p['goal_refs'],'parts':[{'kind':'text',**{k:p[k] for k in ('purpose','text','claim_refs')}}]} for p in call.arguments['content']]
    result=PublicationService(host).publish(encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':sections})).as_dict()
    assert any(i['code']=='unrequested_purpose' for i in result['issues'])
    # The historical knowledge-on-result mistake remains rejected, with no
    # automatic reassignment to style, selector, or another content purpose.
    assert call.arguments['content'][0]['purpose']=='knowledge'

@pytest.mark.parametrize('style_verdict',['accept','reject','unassessed'])
def test_style_whole_answer_review_is_required_without_duplicate_content_refs(style_verdict):
    from tests.test_trusted_publication_pipeline import claim,requirement,snapshot
    from data_agent.agent.publication.contracts import HostSnapshot,encode
    from tests.support.audit_return import HistoricalPublicationService as PublicationService
    from tests.support.audit_return import bind
    source=requirement('source',claims=['fact'])
    style={**requirement('style'),'source_request':'改写给业务负责人，保留数字和限制',
        'context_claim_ids':['fact'],'answer_style':{'style':'business','scope':'turn','source_requirement_ids':['source']}}
    # An explicitly requested extra explanation remains an independent gap.
    extra=requirement('extra',purposes=['knowledge'])
    host=snapshot(mode='result_followup',requirements=[source,style,extra],claims=[claim('fact')],uses_result_context=True)
    seen=[]
    def auditor(request):
        seen.append(request)
        assert request['answer_context']['nodes'][0]['requirement_ids']==['source']
        return bind(request,document(request,[{'part_id':p['part_id'],'disposition':style_verdict if p['kind']=='style' else 'accept',
            'reason':'原一次裁决回放','evidence_refs':p.get('support_refs',p['requirement_ids'])} for p in request['parts']]))
    raw=encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':['source'],
        'parts':[{'kind':'text','purpose':'interpretation','text':'当前快照为120，单位未知，不推断来源或用途。','claim_refs':['fact']}]}]})
    service=PublicationService(host,auditor=auditor); answer=service.publish(raw).as_dict()
    outcomes={o['requirement_id']:o['status'] for o in answer['requirement_outcomes']}
    assert outcomes=={'source':'answered','style':'answered' if style_verdict=='accept' else 'failed','extra':'failed'}
    assert '120' in answer['body']
    assert service.publish(raw).as_dict()==answer and len(seen)==1

def test_original_misaccepted_sentences_reach_same_audit_with_actual_method_authority():
    from data_agent.agent.publication.contracts import HostSnapshot,encode
    from tests.support.audit_return import HistoricalPublicationService as PublicationService
    from tests.support.audit_return import bind
    answer=original('answer-2.json'); host=HostSnapshot(encode(answer['source_snapshot']))
    request=json.loads(original('0007-request.json')['messages'][-1]['content'])
    part=next(p for p in request['parts'] if '更接近测试或样本数据' in p['text'])
    seen=[]
    def bounded_reject(actual):
        seen.append(actual)
        assert all('target' in c for c in actual['claims'])
        assert any(c['target'].get('statistic')=='rows' for c in actual['claims'])
        assert actual['parts'][0]['text']==part['text']
        return bind(actual,document(actual,[{'part_id':p['part_id'],'disposition':'reject',
            'reason':'观测模式和快照算术不证明来源性质或对账用途；原独立oracle反例回放。',
            'evidence_refs':p['requirement_ids']} for p in actual['parts']]))
    raw=encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':part['requirement_ids'],
        'parts':[{k:part[k] for k in ('kind','purpose','text','claim_refs')}]}]})
    result=PublicationService(host,auditor=bounded_reject).publish(raw).as_dict()
    assert len(seen)==1 and '更接近测试或样本数据' not in result['body'] and '可直接作为对账基准数' not in result['body']
    assert any(c['value']==120 for c in result['source_snapshot']['claims'])

def test_style_purposes_are_not_four_independent_content_obligations(engine):
    from tests.test_s5_typed_terminal import _computed
    from data_agent.agent.publication.runtime import snapshot_for_turn
    from data_agent.agent.publication.requirements import bind_requirements
    loop,_=engine; _computed(loop)
    claims=snapshot_for_turn(loop).as_dict()['claims']
    source=deepcopy(loop.context.analysis_state.answer_requirements[0])
    style={'id':'style','semantic_kind':'presentation','presentation_role':'style','presentation_style':'business',
        'presentation_scope':'turn','lifecycle_status':'active','source_message_ref':'next','business_scope':{},
        'purposes':['knowledge','interpretation','limitation','conditional_action'],
        'context_sources':[{'requirement_id':source['id'],**{k:deepcopy(source.get(k,{})) for k in ('source_message_ref','business_scope','source_data_identities')}}]}
    bindings=bind_requirements(NS(answer_requirements=[source,style],
                                 tool_receipts=loop.context.analysis_state.tool_receipts),claims)
    assert not bindings['style'].get('open_purposes')
    assert set(bindings['style']['context_claim_ids'])==set(bindings[source['id']]['context_claim_ids'])

@pytest.mark.parametrize('status',['partial','failed','not_computed','evidence_insufficient','needs_confirmation'])
def test_driver_preserves_failed_score_without_inventing_a_dependency_stop(status):
    from tests.test_p08_http_matrix_driver import _driver
    driver=_driver(); answer=original('answer-1.json')
    answer['requirement_outcomes'][0]['status']=status
    result={'terminal':'completed','terminal_payload':{'reply_id':'reply','reply_content':answer['body']}}
    snapshot={'session':{'messages':[{'reply_id':'reply','answer_id':answer['answer_id']}]},'accepted_answers':{answer['answer_id']:answer}}
    score=driver._check_turn_publication(result,snapshot)
    assert score['status']=='failed' and score['unfinished']==[answer['requirement_outcomes'][0]['requirement_id']]
    assert driver._dependency_problem([],snapshot,{}) is None

from tests.support.audit_return import document


def test_actual_requirement_values_codec_and_public_cost_adapter_preserve_full_typed_values(monkeypatch):
    """Codec/public-adapter layer only; no current Frame, HTTP or model claim."""
    import hashlib
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.contracts import ContractError, encode
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    directory = Path(__file__).parent / 'fixtures' / 'requirements-third-repair-20261101'
    raw = (directory/'actual-reusable-55.json').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == 'bf31e5f2ba99a02630795339a6477b589ecd2e465a3c8b3cac709fce28b3464a'
    fixture = json.loads(raw)
    original = fixture['view']
    sid = original['reusable_answers'][0]['session_id']
    tag = 'same_payload_requirement_v1'
    original_encoded = encode(original)
    def pointers(view):
        return [(i,j,r) for i,b in enumerate(view['reusable_answers']) for j,r in enumerate(b['requirements'])
                if isinstance(r,dict) and set(r)=={tag}]
    def no_private_fallback(*args, **kwargs):
        raise AssertionError('A same-public-view codec/author cannot consult canonical answers or raw readers')
    with monkeypatch.context() as patch:
        patch.setattr(runtime,'answer_baselines',no_private_fallback)
        patch.setattr(runtime,'business_answer_baselines',no_private_fallback)
        patch.setattr(runtime,'read_answer',no_private_fallback)
        compact = runtime.compress_reusable_answer_requirements(original)
        restored = runtime.expand_reusable_answer_requirements(compact,session_id=sid)
        assert encode(original)==original_encoded
        assert len(original['reusable_answers'])==10 and sum(len(b['requirements']) for b in original['reusable_answers'])==55
        assert hashlib.sha256(encode(original['reusable_answers']).encode()).hexdigest()==fixture['expected']['canonical_reusable_answers_sha256']
        assert len(pointers(compact))==27
        assert sum(len(b['requirements']) for b in compact['reusable_answers'])-len(pointers(compact))==28
        assert encode(restored['reusable_answers'])==encode(original['reusable_answers'])
        for before, after in zip(original['reusable_answers'],restored['reusable_answers']):
            assert len(before['requirements'])==len(after['requirements'])
            assert [encode(r) for r in before['requirements']]==[encode(r) for r in after['requirements']]
            assert {k:v for k,v in before.items() if k!='requirements'}=={k:v for k,v in after.items() if k!='requirements'}
        assert {k:v for k,v in compact.items() if k not in {'reusable_answers','model_view_instruction'}}=={k:v for k,v in original.items() if k not in {'reusable_answers','model_view_instruction'}}
        assert encode(runtime.compress_reusable_answer_requirements(compact))==encode(compact)
        assert encode(runtime.expand_reusable_answer_requirements(restored,session_id=sid))==encode(restored)
        for i,j,reference in pointers(compact):
            owner=int(reference[tag]['source_answer'].removeprefix('answer_'))
            position=reference[tag]['requirement_index']
            assert owner<i and type(position) is int
            assert set(compact['reusable_answers'][owner]['requirements'][position])!={tag}
            assert encode(original['reusable_answers'][i]['requirements'][j])==encode(original['reusable_answers'][owner]['requirements'][position])

        singleton=deepcopy(original)
        singleton['reusable_answers']=singleton['reusable_answers'][:1]
        singleton['answer_slots']={'answer_0':singleton['reusable_answers'][0]['answer_id']}
        assert encode(runtime.compress_reusable_answer_requirements(singleton))==encode(singleton)
        assert encode(runtime.expand_reusable_answer_requirements(singleton,session_id=sid))==encode(singleton)
        # No schema is learned from this fixture: unknown complete literals stay
        # literal even when the unknown extra key has the reserved tag spelling.
        unknown=deepcopy(original)
        literal=deepcopy(unknown['reusable_answers'][0]['requirements'][0])
        literal[tag]={'source_answer':'answer_0','requirement_index':0}
        unknown['reusable_answers'][0]['requirements'][0]=deepcopy(literal)
        unknown['reusable_answers'][1]['requirements'][0]=deepcopy(literal)
        unknown_compact=runtime.compress_reusable_answer_requirements(unknown)
        assert unknown_compact['reusable_answers'][0]['requirements'][0]==literal
        assert unknown_compact['reusable_answers'][1]['requirements'][0]==literal
        assert encode(runtime.expand_reusable_answer_requirements(unknown_compact,session_id=sid)['reusable_answers'])==encode(unknown['reusable_answers'])
        unknown_outer=deepcopy(original);unknown_outer['reusable_answers'][0]['unknown_baseline_field']=True
        assert encode(runtime.compress_reusable_answer_requirements(unknown_outer))==encode(unknown_outer)
        assert encode(runtime.expand_reusable_answer_requirements(unknown_outer,session_id=sid))==encode(unknown_outer)
        typed=deepcopy(original)
        for index,value in enumerate((1,True,1.0)):
            requirement=deepcopy(original['reusable_answers'][0]['requirements'][0])
            requirement['gap']={'status':'not_computed','reason':'Controlled codec typed-value counterexample only','typed_value':value}
            typed['reusable_answers'][index]['requirements']=[requirement]
        typed_compact=runtime.compress_reusable_answer_requirements(typed)
        assert all(set(typed_compact['reusable_answers'][i]['requirements'][0])!={tag} for i in range(3))
        assert encode(runtime.expand_reusable_answer_requirements(typed_compact,session_id=sid)['reusable_answers'])==encode(typed['reusable_answers'])

        i,j,_=pointers(compact)[0]
        for fault in ('bool_index','float_index','negative_index','large_index','self','future','unknown_slot',
                      'leading_zero_slot','bool_slot','outer_extra','inner_extra','fake_id','chain',
                      'cross_session','cross_source','duplicate_answer','old_slot_catalogue'):
            changed=deepcopy(compact);reference=changed['reusable_answers'][i]['requirements'][j];pointer=reference[tag]
            owner=int(pointer['source_answer'].removeprefix('answer_'));position=pointer['requirement_index']
            if fault=='bool_index':pointer['requirement_index']=True
            elif fault=='float_index':pointer['requirement_index']=float(position)
            elif fault=='negative_index':pointer['requirement_index']=-1
            elif fault=='large_index':pointer['requirement_index']=len(changed['reusable_answers'][owner]['requirements'])
            elif fault=='self':pointer['source_answer']='answer_'+str(i)
            elif fault=='future':pointer['source_answer']='answer_'+str(len(changed['reusable_answers'])-1)
            elif fault=='unknown_slot':pointer['source_answer']='answer_99999'
            elif fault=='leading_zero_slot':pointer['source_answer']='answer_00'
            elif fault=='bool_slot':pointer['source_answer']=True
            elif fault=='outer_extra':reference['extra']=1
            elif fault=='inner_extra':pointer['extra']=1
            elif fault=='fake_id':reference['id']='fake-literal-missing-required8'
            elif fault=='chain':changed['reusable_answers'][owner]['requirements'][position]=deepcopy(reference)
            elif fault=='cross_session':changed['reusable_answers'][owner]['session_id']='foreign_session'
            elif fault=='cross_source':changed['reusable_answers'][owner]['data_identities']={'foreign_source':{'version_id':'foreign'}}
            elif fault=='duplicate_answer':changed['reusable_answers'][i]['answer_id']=changed['reusable_answers'][owner]['answer_id']
            else:changed['answer_slots'][pointer['source_answer']]='foreign_prior_request_answer'
            with pytest.raises(ContractError) as refused:
                runtime.expand_reusable_answer_requirements(changed,session_id=sid)
            assert refused.value.code=='stale_answer_baseline'
            assert refused.value.fault_scope=='turn' and refused.value.recoverability=='stop'

        cost_raw=(directory/'constructed-public-cost-view.json').read_bytes()
        assert hashlib.sha256(cost_raw).hexdigest()=='60ee3974e402c0257be917fd844e0f132767965f5293d5d4c0f7bd913d7fb9cb'
        cost=json.loads(cost_raw)
        assert cost['status'].startswith('CONSTRUCTED_PUBLIC_ADAPTER_INPUT_')
        cost_view=cost['view'];cost_before=encode(cost_view)
        cost_compact=runtime.compress_reusable_answer_requirements(cost_view)
        assert pointers(cost_compact), 'The actual two distinct public historical answers share one complete original scope requirement.'
        task,scope=ScriptedClient._original_cost_scope(cost_compact)
        assert task==cost['expected_task'] and encode(scope)==encode(cost['expected_scope'])
        assert encode(cost_view)==cost_before
        for fault in ('wrong_current_source','wrong_owner','unresolved_confirmation','duplicate_confirmation','wrong_cost_value','withdrawn','wrong_meaning'):
            changed=deepcopy(cost_view)
            cost_id=scope['confirmation_id']
            if fault=='wrong_current_source':changed['business_tasks']['sources']['ic_sales']['version_id']='foreign'
            elif fault=='wrong_owner':changed['business_tasks']['tasks'][0]['id']='foreign-owner'
            elif fault=='unresolved_confirmation':
                next(r for r in changed['confirmation_refs'] if r['confirmation_id']==cost_id)['status']='pending'
            elif fault=='duplicate_confirmation':
                changed['confirmation_refs'].append(deepcopy(next(r for r in changed['confirmation_refs'] if r['confirmation_id']==cost_id)))
            elif fault=='wrong_cost_value':
                next(r for r in changed['confirmation_refs'] if r['confirmation_id']==cost_id)['response']='7 天'
            else:
                for answer in changed['reusable_answers']:
                    for requirement in answer['requirements']:
                        if requirement['id']==task['id']:
                            if fault=='withdrawn':requirement['withdrawn']=True
                            else:requirement['necessary_scope']['results'][0]['meaning']='Different unconfirmed meaning'
            with pytest.raises(RuntimeError) as refused:
                ScriptedClient._original_cost_scope(runtime.compress_reusable_answer_requirements(changed))
            assert str(refused.value).startswith(('Original cost scope has no unique current public business/source.',
                'Original cost choice is absent, stale or outside the public current business/source.'))
