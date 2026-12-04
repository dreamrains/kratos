
from data_agent.session.history import committed_answer_refs
from tests.support.publication_inputs import persist_original_data
from tests.support.rendered_text import span_text
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.publication.snapshots import freeze_host_snapshot
from tests.support.component_drafts import component_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""Original diag11 wire envelopes, whole-answer ownership and dependency exits."""
from data_agent.agent.publication import accepted_answers as accepted_answer_owner
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from tests.test_trusted_publication_semantics import engine
from tests.support.markdown_emitter import markdown_from_typed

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
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_s5_method_parameters import _actual_frame
    from data_agent.tools.data_io import _record_trust_workflow
    loop, cfg = engine
    df = pd.DataFrame({'amount':[10]*12})
    persist_original_data(loop,'orders', df)
    loop.context.workspace.save_meta(loop.session_id)
    with use_agent_context(loop.context):
        _record_trust_workflow(session_id=loop.session_id, state=loop.context.analysis_state, dataset='orders',
            df=df, applied=[], needs_confirm=[], quality={}, interpretation_data={}, detail_path='')
    loop.client = LLMClient(model_id='private/m05-offline', max_tokens=4096, transport=M05Transport(original_calculation='计算当前记录数和amount总额'), request_policy=ONE_SHOT)
    loop.auxiliary_llm_client = loop.client.for_purpose()
    declare_review_original(loop,original='计算当前记录数和amount总额')
    loop.run_turn_structured('计算当前记录数和amount总额')
    loop._reset_turn_tracking()
    loop.messages.append({'role':'user','content':'按原答案给业务负责人改写','request_id':'rewrite'})
    loop._prepare_analysis_turn('按原答案给业务负责人改写')
    frame = _actual_frame(loop)
    view = json.loads(frame.view_json)
    baseline = view['reusable_answers'][0]
    saved = read_answer(loop.session_id, committed_answer_refs(loop.session_id)[-1])
    assert set(baseline) == {'answer_id', 'session_id', 'content_sha256',
                             'source_requirement_ids', 'original_requests'}
    complete = frame.answer_baseline(loop, 'answer_0')
    for key in ('answer_id', 'session_id', 'content_sha256'):
        assert baseline[key] == complete[key] == saved[key]
    for key in ('turn_id', 'requirement_outcomes', 'body'):
        assert complete[key] == saved[key]
    assert set(baseline['source_requirement_ids']) <= set(complete['source_requirement_ids'])
    if fault == 'source_changed':
        assert loop._active_request_frame is frame
        assert frame.answer_baseline(loop, 'answer_0', with_products=True)[0] == complete
    if fault == 'ambiguous':
        view['reusable_answers'].append(deepcopy(baseline))
    elif fault == 'other_session':
        view['reusable_answers'][0]['session_id'] = 'another-session'
    elif fault == 'tampered':
        ref = committed_answer_refs(loop.session_id)[0]
        path = cfg.sessions_resolved/loop.session_id/ref['path']
        path.write_bytes(path.read_bytes()+b' ')
    elif fault == 'source_changed':
        loop.prepare_for_bound_upload()
        from tests.support.source_units import external_source_write
        external_source_write(loop,'orders',pd.DataFrame({'amount':[999]}),restore=True)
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
    projected = deepcopy(messages)
    loop._repair_broken_tool_sequence(projected)
    assert loop.messages == messages
    assert projected[:4] == messages[:4]
    assert [m['tool_call_id'] for m in projected if m['role']=='tool'] == ['first','second']


def test_required_statistics_keep_their_meaning_without_model_restatement(engine):
    from tests.test_s5_typed_terminal import _computed, _submission
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from data_agent.agent.publication.service import PublicationService
    loop, _ = engine
    frame = _computed(loop)
    draft = prepare_terminal_draft(loop, _submission(frame))
    from tests.test_s5_retained_publication import fixed_review
    answer = PublicationService(loop.context.publication_read.snapshot,auditor=fixed_review([])).publish(draft).as_dict()
    from tests.support.rendered_text import has_number
    assert has_number(answer['body'],'记录数',12) and has_number(answer['body'],'amount：sum',120)
    assert '业务实体去重' in answer['body'] and '原始数值求和' in answer['body'] and '单位未知' in answer['body']
    assert not [n for n in answer['render_trace'] if n['kind']=='text']


@pytest.mark.parametrize('rewrite', [False, True])
def test_first_request_style_and_rewrite_have_distinct_baseline_requirements(engine, rewrite):
    from tests.support.publication_runtime import kernel_request_frame
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.llm.client import Response, ToolCall
    loop,_=engine
    frame=kernel_request_frame(loop,[], '当前答复保留原范围与限制。')
    from data_agent.agent.publication.turns import RequestFrame
    request=loop._prepare_provider_request()
    frame=RequestFrame.capture(loop,tools=request['tools'])
    loop._active_request_frame=frame
    before=deepcopy(loop.context.analysis_state.__dict__)
    payload={'source_answer':'answer_0','audience':'business','scope':'turn','content':[]} if rewrite else {
        'content':[{'purpose':'limitation','text':'当前答复保留原范围与限制。'}]}
    response=Response(text=markdown_from_typed(payload))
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
    from data_agent.agent.publication.service import PublicationService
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
    answer = compose_component(PublicationService(host, auditor=review), sections=_component_json.loads(encode({'schema':CURRENT_ANSWER_SCHEMA,
        'sections':[{'requirement_ids':['original'],'parts':[{'kind':'claim','ref':'rows'}]}]})).get('sections', [])).as_dict()
    assert len(seen)==1 and answer['requirement_outcomes'][0]['status']=='partial'
    assert '12' in answer['body'] and '120' not in answer['body']


def test_diag12_upgrade_rejection_keeps_independent_valid_delivery_on_normal_loop(engine,tmp_path):
    import pandas as pd
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.m05_transport import M05Transport, BUSINESS_CONTENT
    from data_agent.tools.data_io import _record_trust_workflow
    loop, _ = engine
    df = pd.DataFrame({'amount':[10]*12})
    persist_original_data(loop,'orders',df); loop.context.workspace.save_meta(loop.session_id)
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
                if part['kind']=='request':
                    # Independently check the actual retained first answer;
                    # the unsupported rewrite upgrade remains a gap.
                    upgrade=any('可直接作为对账与汇报口径' in p['text'] for p in view['parts'].values())
                    decisions[slot]={'disposition':'gap' if upgrade else 'accept',
                        'reason':'原记录数和原始求和有效；未核实的对账升级不能完成原问。'}
                elif part['kind']=='style':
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
    transport.original_calculation='计算当前记录数和amount总额'
    loop.client=LLMClient(model_id='private/m05-offline',max_tokens=4096,transport=transport,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()
    declare_review_original(loop,original='计算当前记录数和amount总额')
    loop.run_turn_structured('计算当前记录数和amount总额')
    first=read_answer(loop.session_id,committed_answer_refs(loop.session_id)[-1])
    declare_review_original(loop,original='给业务负责人改写，保留数字与限制')
    loop.run_turn_structured('给业务负责人改写，保留数字与限制')
    second=read_answer(loop.session_id,committed_answer_refs(loop.session_id)[-1])
    offers = [row for view in transport.main_views for row in view.get('reusable_answers', [])]
    assert offers and all(row['answer_id']==first['answer_id']
        and row['content_sha256']==first['content_sha256'] and 'body' not in row for row in offers)
    audit = transport.audit_requests[-1]
    (tmp_path/'diag12-current-observation.json').write_text(json.dumps({
        'main_views':transport.main_views,'audits':transport.audit_requests,'answer':second,
        'messages':loop.messages},ensure_ascii=False,indent=2),encoding='utf-8')
    assert any('可直接作为对账与汇报口径' in p['text'] for p in audit['parts'].values())
    style, = [p for p in audit['parts'].values() if p['kind']=='style']
    assert not style['sources'] and style['segments']
    assert {c['id'] for c in audit['claims']} == {ref for p in audit['parts'].values() if p['kind']=='text' for ref in p['sources']}
    assert first['body'] not in json.dumps(audit, ensure_ascii=False)
    assert any(t.get('reason') == '原答复没有核实业务实体去重和对账口径。' for t in second['render_trace'])
    assert '可直接作为对账与汇报口径' not in second['body']
    assert BUSINESS_CONTENT[2]['text'] in second['body']
    facts = [t for t in second['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted']
    assert len(facts) == 2 and len({(t['start'], t['end']) for t in facts}) == 1
    assert '12 条' in span_text(second, facts[0]) and '120（单位未知）' in span_text(second, facts[1])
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
    from data_agent.agent.publication.service import PublicationService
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
    host=freeze_host_snapshot(**{key: value for key, value in original('answer-2.json')['source_snapshot'].items() if key != 'schema'})
    sections=[{'requirement_ids':p['goal_refs'],'parts':[{'kind':'text',**{k:p[k] for k in ('purpose','text','claim_refs')}}]} for p in call.arguments['content']]
    result=compose_component(PublicationService(host), sections=_component_json.loads(encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':sections})).get('sections', [])).as_dict()
    assert any(i['code']=='unrequested_purpose' for i in result['issues'])
    # The historical knowledge-on-result mistake remains rejected, with no
    # automatic reassignment to style, selector, or another content purpose.
    assert call.arguments['content'][0]['purpose']=='knowledge'

@pytest.mark.parametrize('style_verdict',['accept','reject','unassessed'])
def test_style_whole_answer_review_is_required_without_duplicate_content_refs(style_verdict):
    from tests.test_trusted_publication_pipeline import claim,requirement,snapshot
    from data_agent.agent.publication.contracts import HostSnapshot,encode
    from data_agent.agent.publication.service import PublicationService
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
    from data_agent.agent.publication.answer_references import build_reference_catalog
    catalog=build_reference_catalog(host.as_dict()['claims'])
    ref, = [key for key,row in catalog.items() if row['kind']=='quantity' and row.get('claim_id')=='fact']
    raw=encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':['source'],
        'parts':[{'kind':'text','purpose':'interpretation','runs':[{'text':'当前快照为'},
            {'ref':ref},{'text':'，单位未知，不推断来源或用途。'}],'claim_refs':['fact']}]}]})
    service=PublicationService(host,auditor=auditor); answer=compose_component(service, sections=_component_json.loads(raw).get('sections', [])).as_dict()
    outcomes={o['requirement_id']:o['status'] for o in answer['requirement_outcomes']}
    assert outcomes=={'source':'answered','style':'answered' if style_verdict=='accept' else 'failed','extra':'failed'}
    assert '120' in answer['body']
    assert compose_component(service, sections=_component_json.loads(raw).get('sections', [])).as_dict()==answer and len(seen)==1

def test_original_misaccepted_sentences_reach_same_audit_with_actual_method_authority():
    from data_agent.agent.publication.contracts import HostSnapshot,encode
    from data_agent.agent.publication.service import PublicationService
    from tests.support.audit_return import bind
    answer=original('answer-2.json'); host=freeze_host_snapshot(**{key: value for key, value in answer['source_snapshot'].items() if key != 'schema'})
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
    result=compose_component(PublicationService(host,auditor=bounded_reject), sections=_component_json.loads(raw).get('sections', [])).as_dict()
    assert len(seen)==1 and '更接近测试或样本数据' not in result['body'] and '可直接作为对账基准数' not in result['body']
    assert any(c['value']==120 for c in result['source_snapshot']['claims'])

@pytest.mark.parametrize('scope',['turn','session'])
def test_style_purposes_are_not_four_independent_content_obligations(engine,scope):
    from tests.test_completed_business_continuation import completed_original
    from tests.support.publication_runtime import NativeRewriteModel
    from tests.support.review_observation import observed_turn
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine
    _,_,reference,original,raw=completed_original(loop,cfg)
    model=NativeRewriteModel(audience='business',scope=scope)
    loop.client=loop.auxiliary_llm_client=model
    result=observed_turn(loop,'请用业务负责人表达重述原答。')
    assert result.content
    current=read_answer(loop.session_id,committed_answer_refs(loop.session_id)[-1])
    style,=[r for r in loop.context.analysis_state.answer_requirements
        if r.get('presentation_role')=='style' and r.get('source_answer_id')==original['answer_id']]
    assert style['presentation_scope']==scope
    assert not style.get('necessary_deliveries') and not style.get('purposes')
    projected=next(r for r in current['source_snapshot']['requirements'] if r['id']==style['id'])
    assert not projected['open_purposes']
    assert not any(projected.get(key) for key in ('claim_ids','artifact_ids','effect_ids'))
    root=next(r for r in current['source_snapshot']['requirements']
        if r.get('request_root') and r['source_turn']==style['source_message_ref'])
    assert set(projected['context_claim_ids'])==set(root['context_claim_ids'])
    assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==raw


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


def test_public_cost_author_uses_complete_current_source_and_confirmation():
    import hashlib
    from data_agent.agent.publication.contracts import encode
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    directory=Path(__file__).parent/'fixtures'/'requirements-third-repair-20261101'
    cost_raw=(directory/'constructed-public-cost-view.json').read_bytes()
    assert hashlib.sha256(cost_raw).hexdigest()=='60ee3974e402c0257be917fd844e0f132767965f5293d5d4c0f7bd913d7fb9cb'
    cost=json.loads(cost_raw)
    assert cost['status'].startswith('CONSTRUCTED_PUBLIC_ADAPTER_INPUT_')
    # The immutable old fixture is historical data. Current task projections
    # carry the same actual scope; old AA requirements/confirmation lists alone
    # cannot supply it or grant execution.
    with pytest.raises(RuntimeError):
        ScriptedClient._original_cost_scope(cost['view'])
    expected={**deepcopy(cost['expected_task']),'necessary_scope':deepcopy(cost['expected_scope'])}
    cost_view={'business_tasks':{**deepcopy(cost['view']['business_tasks']),'tasks':[expected]}}
    cost_before=encode(cost_view)
    task,scope=ScriptedClient._original_cost_scope(cost_view)
    assert task==expected and encode(scope)==encode(cost['expected_scope'])
    assert encode(cost_view)==cost_before
    for fault in ('wrong_current_source','wrong_owner','unresolved_confirmation','duplicate_task',
                  'wrong_cost_value','withdrawn','wrong_origin','wrong_confirmation','missing_response'):
        changed=deepcopy(cost_view)
        target=changed['business_tasks']['tasks'][0]
        if fault=='wrong_current_source':changed['business_tasks']['sources']['ic_sales']['version_id']='foreign'
        elif fault=='wrong_owner':target['id']='foreign-owner'
        elif fault=='unresolved_confirmation':target.pop('necessary_scope')
        elif fault=='duplicate_task':changed['business_tasks']['tasks'].append(deepcopy(target))
        elif fault=='withdrawn':changed['business_tasks']['tasks']=[]
        elif fault=='wrong_origin':target['necessary_scope']['request_source']['source_message_ref']='foreign'
        elif fault=='wrong_confirmation':target['necessary_scope']['results'][0]['current_confirmation_id']='foreign'
        elif fault=='missing_response':target['necessary_scope']['response_id']=''
        else:target['necessary_scope']['results'][0]['meaning']='按7 天口径说明不相关的窗口'
        with pytest.raises(RuntimeError) as refused:
            ScriptedClient._original_cost_scope(changed)
        assert str(refused.value).startswith(('Original cost scope has no unique current public business/source.',
            'Original cost choice is absent, stale or outside the public current business/source.'))
