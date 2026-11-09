"""Current contract witnesses for the fourteen preserved original failures.

Original tests and assertions remain byte-identical and run separately. These
local authors establish structure and evidence boundaries, never semantics.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import traceback
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.audit_return import bind, document, review_parts
from tests.test_single_review_v8 import request, operands
from data_agent.agent.publication.contracts import encode, digest
from data_agent.agent.publication.live_review import scoped_request, review_view


def record(tmp_path, name, value):
    (tmp_path/(name+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str),'utf-8')


def explicit_verdicts(q):
    return document(q,[{'part_id':p['part_id'],'disposition':'accept',
        'reason':'Explicit local semantic vote; no natural acceptance claimed.'} for p in q['parts']])


def test_missing_original_vote_is_not_implicit_but_explicit_vote_closes_same_members(tmp_path):
    q=scoped_request(request('完整解释原问题并保留限制。',curve=False,root=True))
    raw=document(q,[{'part_id':'p','disposition':'accept','reason':'Original text-only author.'}])
    frozen=deepcopy(raw)
    assert set(raw)=={'command','decisions'} and set(raw['decisions'])=={'part_0'}
    rejected,status=review_parts(q,lambda actual:bind(actual,raw))
    assert status=='incomplete' and rejected['p']['disposition']=='accept'
    assert rejected['root']['disposition']!='accept'
    assert rejected['root']['issue']['code']=='audit_missing_decision'
    corrected=explicit_verdicts(q)
    accepted,status=review_parts(q,lambda actual:bind(actual,corrected))
    assert status=='reviewed' and accepted['root']['disposition']==accepted['p']['disposition']=='accept'
    assert all(c['support_refs']==['p'] for c in accepted['root']['obligation_checks'])
    assert raw==frozen
    record(tmp_path,'explicit-original-vote',dict(request=q,original=raw,rejected=rejected,corrected=corrected,accepted=accepted))


def ratio_request(text='D7/D1约为18.2%。'):
    from data_agent.agent.publication.answer_references import compile_runs,part_reference_catalog
    q=request(text)
    refs=operands(q)
    runs=[{'text':'D7/D1约为'},
        {'expression':{'op':'ratio','inputs':[{'ref':refs[7]},{'ref':refs[1]}]},
         'display':{'style':'percent','decimals':1}},{'text':'。'}]
    compiled=compile_runs(runs,part_reference_catalog(q,q['parts'][0]))
    assert compiled['text']==text and .1/.55==pytest.approx(.18181818181818)
    q['parts'][0]['host_bindings']=deepcopy(compiled['host_bindings'])
    return q,compiled


def test_compiled_quantity_survives_actual_scope_but_cannot_survive_discarded_input(tmp_path):
    q,compiled=ratio_request()
    before=deepcopy(q)
    lost=scoped_request(request(q['parts'][0]['text']))
    declined,status=review_parts(lost,lambda actual:bind(actual,explicit_verdicts(actual)))
    assert status=='incomplete' and declined['p']['issue']['code']=='audit_numeric_coverage'
    current=scoped_request(q)
    accepted,status=review_parts(current,lambda actual:bind(actual,explicit_verdicts(actual)))
    assert status=='reviewed' and accepted['p']['disposition']=='accept'
    assert accepted['p']['host_bindings']==compiled['host_bindings']
    assert accepted['p']['host_bindings'][-1]['literal']=='18.2%'
    assert q==before and q['claims'][0]['value'][6]['y']==.1
    record(tmp_path,'bindings-preserved-vs-discarded',dict(compiled=compiled,original_lost=lost,declined=declined,current=current,accepted=accepted))


@pytest.mark.parametrize('fault',['none','source_map','invented_kind','old_proof'])
def test_current_original_segment_replaces_retired_duties_without_accepting_old_fields(tmp_path,fault):
    from data_agent.agent.publication.audit import decision_slots,reference_slots
    q=scoped_request(dict(request('比较之前应先核对分组和观察口径。',curve=False,root=True),answer_context={'nodes':[]}))
    view=review_view(q)
    assert 'duties' not in view
    root_slot=next(slot for slot,p in decision_slots(q).items() if p.get('request_root'))
    assert view['parts'][root_slot]['text']=='说明所需字段和限制。'
    assert view['parts'][root_slot]['segments']==['part_0']
    raw=explicit_verdicts(q)
    if fault=='source_map':
        ref=next(slot for slot,identity in reference_slots(q).items() if identity=='r')
        raw['decisions']['part_0']['semantic_sources']={ref:True}
    elif fault=='old_proof':raw['decisions']['part_0']['professional_checks']=[]
    elif fault=='invented_kind':raw['coverage']={'request':{'outcomes':{'r0':{'kind':'limitation','outcome':'satisfied'}}}}
    before=deepcopy(raw)
    decisions,status=review_parts(q,lambda actual:bind(actual,raw))
    assert (status=='reviewed') is (fault=='none')
    assert (decisions['root']['disposition']=='accept') is (fault=='none')
    assert raw==before
    record(tmp_path,'current-original-'+fault,dict(request=q,view=view,raw=raw,decisions=decisions,status=status))


@pytest.mark.parametrize('complete',[True,False])
def test_original_unbound_ratio_is_refused_without_inventing_its_missing_binding(tmp_path,complete):
    from data_agent.agent.publication.answer_references import compile_runs,part_reference_catalog
    q=request('D1为0.55。D7与D1比值约18.2%。')
    refs=operands(q)
    compiled=compile_runs([{'text':'D1为'},{'ref':refs[1]},{'text':'。D7与D1比值约'},
        {'expression':{'op':'ratio','inputs':[{'ref':refs[7]},{'ref':refs[1]}]},
         'display':{'style':'percent','decimals':1}},{'text':'。'}],part_reference_catalog(q,q['parts'][0]))
    assert compiled['text']==q['parts'][0]['text']
    q['parts'][0]['host_bindings']=deepcopy(compiled['host_bindings'] if complete else compiled['host_bindings'][:1])
    q=scoped_request(q)
    before=deepcopy(q)
    decisions,status=review_parts(q,lambda actual:bind(actual,explicit_verdicts(actual)))
    assert (status=='reviewed') is complete
    if complete:
        assert decisions['p']['host_bindings'][-1]['proof']['operation']=='ratio'
        assert decisions['p']['host_bindings'][-1]['literal']=='18.2%'
    else:
        assert decisions['p']['issue']['code']=='audit_numeric_coverage'
        assert '18.2%' in review_view(q)['parts']['part_0']['host_issues']['literals']
        assert len(q['parts'][0]['host_bindings'])==1
    assert q==before
    record(tmp_path,'ratio-'+str(complete),dict(request=q,compiled=compiled,decisions=decisions,status=status))


@pytest.mark.parametrize('fault',['ambiguous','changed_source','outside_window','foreign_ids','aggregation'])
def test_original_chart_stimulus_reaches_producer_and_retains_independent_refusal(engine,tmp_path,monkeypatch,fault):
    from tests.test_n2_request_delivery import test_host_chart_binding_never_guesses_ambiguous_changed_or_foreign_evidence as original
    loop,cfg=engine
    source_probe={}
    if fault=='foreign_ids':
        original(engine,tmp_path,monkeypatch,fault)
        events=json.loads((tmp_path/'chart-guard-events.json').read_text('utf-8'))
        assert any(e.get('code')=='chart_validation' for e in events if e['type']=='error')
    else:
        # Observe the unchanged original failure, then independently reach its
        # still-required producer/source/no-write postconditions. No event is
        # relabelled and this does not mark the original assertion passed.
        with pytest.raises(AssertionError) as error:original(engine,tmp_path,monkeypatch,fault)
        frames=[frame for frame,_ in traceback.walk_tb(error.value.__traceback__)
                if frame.f_code.co_name==original.__name__]
        assert len(frames)==1
        local=frames[0].f_locals
        events=deepcopy(local['events'])
        issues=[e['issue'] for e in events if e['type']=='tool_issue' and e.get('name')=='create_chart']
        assert len(issues)==1 and issues[0]['code']=='chart_evidence_required'
        assert issues[0]['phase']=='proposal' and issues[0]['recoverability']=='correct_proposal'
        assert issues[0]['fault_scope']=='call' and issues[0]['path']==['evidence_ids']
        if fault=='changed_source':
            assert local['observed']['changed_source_declined']
            source_probe=deepcopy(local['observed'])
        assert any(m.get('name')=='create_chart' and m.get('tool_issue',{}).get('code')=='chart_evidence_required' for m in loop.messages)
    assert not [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='create_chart']
    assert not list((cfg.sessions_resolved/loop.session_id/'charts').glob('*.html'))
    record(tmp_path,'actual-chart-'+fault,dict(events=events,source_change_probe=source_probe,
        receipts=loop.context.analysis_state.tool_receipts))


def observe_original_review(monkeypatch,original,args,tmp_path):
    import tests.support.audit_return as support
    actual_review=support.review_parts
    calls=[]
    def observe(q,auditor):
        row={'request':deepcopy(q),'responses':[]}
        calls.append(row)
        def returned(actual):
            response=auditor(actual)
            row['responses'].append(json.loads(response.arguments))
            return response
        result,status=actual_review(q,returned)
        row.update(decisions=deepcopy(result),status=status)
        return result,status
    monkeypatch.setattr(support,'review_parts',observe)
    with pytest.raises(AssertionError):original(*args)
    assert calls
    record(tmp_path,'unchanged-original-review-failure',calls)
    return calls


def test_real_upload_continuation_reaches_hypothesis_guard_after_current_request_preparation(engine,tmp_path,monkeypatch):
    from tests.test_s5_abc_handoffs import test_real_bound_upload_continue_keeps_history_but_no_current_execution_relation as original
    from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA
    from data_agent.agent.publication.runtime import snapshot_for_turn
    calls=observe_original_review(monkeypatch,original,(engine,tmp_path),tmp_path)
    old=calls[-1]
    assert old['status']=='unavailable' and not old['responses']
    candidate=old['request']['parts'][0]
    assert old['decisions'][candidate['part_id']]['issue']['code']=='audit_request_version'
    loop,_=engine
    snapshot=snapshot_for_turn(loop).as_dict()
    q=deepcopy(old['request'])
    q.update(schema=AUDIT_REQUEST_SCHEMA,snapshot_digest=digest(encode(snapshot)),draft_digest=digest(encode(q['parts'])))
    q=scoped_request(q)
    for relation in ('supported','unresolved'):
        raw=document(q,[{'part_id':candidate['part_id'],'disposition':'accept','relation':relation,
            'limitations':[],'reason':'Explicit local hypothesis relation proposal.'}])
        decisions,status=review_parts(q,lambda actual:bind(actual,raw))
        if relation=='supported':
            assert status=='incomplete' and decisions[candidate['part_id']]['disposition']!='accept'
            assert decisions[candidate['part_id']]['issue']['code']=='audit_hypothesis_evidence'
        else:assert status=='reviewed' and decisions[candidate['part_id']]['relation']=='unresolved'
        record(tmp_path,'current-hypothesis-'+relation,dict(request=q,raw=raw,decisions=decisions,status=status))
    assert loop.context.analysis_state.analysis_plan is None and not loop.context.analysis_state.accepted_answers


def test_captured_real_q1_rules_examples_and_denials_keep_bytes_with_explicit_original_vote(tmp_path,monkeypatch):
    from tests.test_s5_r2_m01_feedback import test_r2_q1_original_wrong_level_is_rejected_and_same_checks_at_owner_are_valid as original,FIXTURE
    from data_agent.agent.publication.audit import decision_slots
    original_bytes={n:(FIXTURE/n).read_bytes() for n in ('q1-audit-request.json','q1-audit-arguments.json')}
    calls=observe_original_review(monkeypatch,original,(tmp_path,),tmp_path)
    assert len(calls)==2 and all(row['status']=='incomplete' for row in calls)
    assert calls[0]['request']==calls[1]['request']
    q=calls[-1]['request'];raw=calls[-1]['responses'][0]
    roots=[(slot,p) for slot,p in decision_slots(q).items() if p.get('request_root')]
    assert len(roots)==1
    slot,root=roots[0]
    assert root['text']=='什么是 p 值，如何正确解释？'
    assert slot not in raw['decisions']
    assert calls[-1]['decisions'][root['part_id']]['issue']['code']=='audit_missing_decision'
    current=deepcopy(raw)
    current['decisions'][slot]={'disposition':'accept','reason':'Explicit original coverage vote; examples remain labelled, denials retained.'}
    frozen=deepcopy(q)
    decisions,status=review_parts(q,lambda actual:bind(actual,current))
    assert status=='reviewed' and all(row['disposition']=='accept' for row in decisions.values())
    checks=decisions[root['part_id']]['obligation_checks']
    assert len(checks)==2 and all(c['kind']=='explanation' and c['outcome']=='satisfied' for c in checks)
    assert [c['source'] for c in checks]==[r['source'] for r in root['unsettled_ranges']]
    historical=json.loads(original_bytes['q1-audit-request.json'])
    historical_return=json.loads(original_bytes['q1-audit-arguments.json'])
    contents=[p for p in q['parts'] if p['kind']=='text']
    assert [p['text'] for p in contents]==[p['text'] for p in historical['parts'] if p['kind']=='text']
    assert q['claims']==historical['claims']==[]
    for part in contents:
        assert decisions[part['part_id']]['reason']==historical_return['decisions'][part['decision_slot']]['reason']
    assert q==frozen and all((FIXTURE/n).read_bytes()==data for n,data in original_bytes.items())
    record(tmp_path,'current-q1-complete',dict(request=q,raw=current,decisions=decisions,status=status))


@pytest.mark.parametrize('selected',[True,False])
def test_formal_cards_consume_actual_selection_and_do_not_promote_unselected_receipts(engine,tmp_path,selected):
    from tests.test_native_business_contracts import seed
    from tests.test_n2_request_delivery import DirectMain,RemainingReview
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.agent.trust_view import build_trust_view
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from data_agent.llm.client import Response
    loop,_=engine
    seed(loop)
    class SelectingMain(DirectMain):
        def chat(self,messages,system='',**kwargs):
            response=super().chat(messages,system=system,**kwargs)
            for call in response.tool_calls:
                if call.name=='submit_answer' and selected:
                    call.arguments['products']=[slot for slot,row in self.offered.items()
                        if row['kind']=='claim' and row.get('target',{}).get('statistic')=='rows']
                    assert call.arguments['products']
            return response
    class Review(RemainingReview):
        def chat(self,messages,system='',**kwargs):
            if system!=INSTRUCTIONS:return super().chat(messages,system=system,**kwargs)
            q=json.loads(messages[-1]['content']);self.wire.append(q)
            assert bool(q['products']) is selected
            return Response(text=encode({'command':'submit_review','decisions':{
                slot:{'disposition':'accept' if selected else 'gap','reason':'Actual selected original count present.' if selected else 'Requested count is not in retained composition.'}
                for slot in q['parts']}}))
    main=SelectingMain('describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']})
    reviewer=Review();loop.client,loop.auxiliary_llm_client=main,reviewer
    loop.run_turn_structured('只报告当前orders记录数。')
    assert len(reviewer.wire)==1
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    claims={c['id']:c for c in answer['source_snapshot']['claims']}
    published=[claims[t['ref']] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted']
    view=build_trust_view(loop.context.analysis_state,session_id=loop.session_id)
    cards={row['id']:row for row in view['workbench']['verified_conclusions']}
    if selected:
        assert published and {c['value'] for c in published}=={12}
        assert not view['workbench']['current_results']
        for claim in published:
            assert claim['id'] in cards
            card=cards[claim['id']]
            assert str(claim['value']) in card['summary']
            assert claim['scope']['dataset']=='orders'==card['dataset']
            assert card['answer_id']==answer['answer_id']
        assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    else:
        assert not published and not cards
        assert all(o['status']!='answered' for o in answer['requirement_outcomes'])
        assert any(r['tool_name']=='describe_dataset' for r in loop.context.analysis_state.tool_receipts)
    record(tmp_path,'formal-selection-'+str(selected),dict(answer=answer,view=view,review=reviewer.wire))


@pytest.mark.parametrize('member',['provider-requests/0011-response.json','provider-requests/0028-response.json'])
def test_sealed_real_sdk_review_json_is_replayed_once_without_repair_or_slot_remapping(tmp_path,member):
    from data_agent.agent.publication.audit import review_frame,admit_review
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from data_agent.llm.client import LLMClient,bind_request_frame,bind_request_purpose
    from data_agent.llm.request_policy import ONE_SHOT
    sealed=Path('artifacts/n2-natural-20261109-r1')
    manifest=json.loads((sealed/'run-members.json').read_text('utf-8'))[member]
    with ZipFile(sealed/'run-originals.zip') as archive:raw=archive.read(member)
    assert hashlib.sha256(raw).hexdigest()==manifest['sha256'] and len(raw)==manifest['bytes']
    captured=json.loads(raw)
    text=captured['choices'][0]['message']['content']
    original=json.loads(text);frozen=deepcopy(original)
    q=scoped_request(request('说明当前字段和观察边界。',curve=False,root=True))
    transports=[]
    def ns(value):
        if isinstance(value,dict):return SimpleNamespace(**{k:ns(v) for k,v in value.items()})
        return [ns(v) for v in value] if isinstance(value,list) else value
    def transport(**kwargs):
        assert kwargs['num_retries']==0 and not transports
        transports.append({key:deepcopy(kwargs[key]) for key in
            ('model','messages','timeout','num_retries','response_format') if key in kwargs})
        return ns(captured)
    client=LLMClient(model_id='private/local-sealed-review',api_key='local-offline-no-provider',
        transport=transport,request_policy=ONE_SHOT)
    def auditor(actual):
        frame=review_frame(actual)
        with bind_request_purpose('publication_review'),bind_request_frame(frame):
            response=client.chat_once([{'role':'user','content':encode(review_view(actual))}],
                system=INSTRUCTIONS,response_format={'type':'json_object'})
        assert response.text==text
        return admit_review(actual,response,expected_frame=frame)
    decisions,status=review_parts(q,auditor)
    assert len(transports)==1 and original==frozen
    assert status!='reviewed' and decisions['root']['disposition']!='accept'
    (tmp_path/'original-sdk-response.json').write_bytes(raw)
    record(tmp_path,'raw-sdk-replay',dict(member=member,current_request=q,original_response=original,decisions=decisions,status=status,transports=transports,
        boundary='Unchanged captured JSON on a separately named current local request; no semantic or full historic replay qualification.'))
