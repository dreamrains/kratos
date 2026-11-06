"""Current single-review qualifications; filename preserves test identity."""
from copy import deepcopy
import json
from pathlib import Path

import pytest
from tests.test_trusted_publication_semantics import engine

from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA, review_frame, reference_slots
from tests.support.audit_return import admit_review, review_parts
from data_agent.agent.publication.historical_audit import review_view
from data_agent.agent.publication.contracts import ContractError, digest, encode
from data_agent.agent.publication.review_contract import quantity_atoms
from data_agent.agent.publication.historical_review_contract import RETURN_SCHEMA
from data_agent.agent.publication.answer_references import part_reference_catalog
from data_agent.llm.client import Response, ToolCall, bind_request_purpose, bind_request_frame
from tests.support.audit_return import bind as bind_review


def request(text, *, curve=True, root=False):
    original='说明D1至D7原值及D30边界，保留合法解释。' if curve else '说明所需字段和限制。'
    q={'schema':AUDIT_REQUEST_SCHEMA,'snapshot_digest':digest('snapshot'), 'draft_digest':digest(text),
       'requirements':[{'id':'r','source_turn':'msg_original','source_request':original,'claim_ids':['curve'] if curve else []}],
       'claims':[{'id':'curve','label':'原七点','value':[{'x':i+1,'y':v} for i,v in enumerate([.55,.42,.31,.24,.18,.13,.1])],
                  'unit':None,'scope':{'dataset':'retention','population':'same seven points','time_scope':'D1-D7'},
                  'target':{'tool':'curve_fitting','business_product':{'kind':'series'}}}] if curve else [],
       'parts':[{'part_id':'p','kind':'text','purpose':'limitation','text':text,'requirement_ids':['r'],
                 'claim_refs':['curve'] if curve else []}]}
    if root:q['parts'].append({'part_id':'root','kind':'request','request_root':True,'source_turn':'msg_original',
        'text':original,'requirement_ids':['r'],'claim_refs':[],'support_refs':['p']})
    return q


def refs(q,*ids):
    return {slot:True for slot,ref in reference_slots(q).items() if ref in ids}


def row(q,**extra):
    return {'disposition':'accept','reason':'Explicit independent witness.', 'evidence_refs':refs(q,'r'),
            'professional_checks':[], **({'quantity_bindings':[]} if quantity_atoms(q,q['parts'][0]) else {}), **extra}


def envelope(q,decisions,coverage=None):
    from tests.support.review_contract_author import current_text_wire, current_coverage_wire
    from data_agent.agent.publication.audit import decision_slots, coverage_slots
    slots=decision_slots(q)
    from tests.support.review_contract_author import live_verdict, segment_verdict
    if live_verdict(q):
        return {'command':'submit_review','decisions':{
            key: segment_verdict(value) for key,value in decisions.items()}}
    authored={key:current_text_wire(q,slots[key],value) if key in slots and slots[key]['kind']=='text'
              else deepcopy(value) for key,value in decisions.items()}
    roots=coverage_slots(q)
    checked={key:current_coverage_wire(roots[key],value)
             for key,value in (coverage or {}).items()}
    return {'command':'submit_review','decisions':authored,'coverage':checked}


def evaluate(q,decisions,coverage=None):
    calls=[]
    def reviewer(actual):
        calls.append(deepcopy(actual))
        return bind_review(actual,envelope(actual,decisions,coverage))
    result,status=review_parts(q,reviewer)
    assert len(calls)==1 and calls[0]==q
    return result,status


def operands(q):
    catalog=part_reference_catalog(q,q['parts'][0])
    return {int(v['coordinate']['x']):key for key,v in catalog.items()
            if v['kind']=='quantity' and v.get('coordinate')}


def ratio_bindings(q):
    o=operands(q)
    # D1/D7 are host-bound labels, not model-authored observation proofs.
    # The independent .10/.55 ratio oracle and original precision stay fixed.
    return [{'token':'n2','run':{'expression':{'op':'ratio','inputs':[{'ref': o[7]},{'ref': o[1]}]}}}]


@pytest.mark.parametrize('fault',['tool','fence','duplicate','identity','oversize','truncated','extra'])
def test_primary_json_return_has_no_recovery_or_secondary_channel(fault):
    q=request('咨询正文。',curve=False); value=envelope(q,{'part_0':row(q)})
    frame=review_frame(q)
    with bind_request_purpose('publication_review'), bind_request_frame(frame):
        if fault=='tool':response=Response(tool_calls=[ToolCall('x','submit_review',value)])
        elif fault=='fence':response=Response(text='```json\n'+encode(value)+'\n```')
        elif fault=='duplicate':response=Response(text=encode(value)[:-1]+',"command":"submit_review"}')
        elif fault=='oversize':response=Response(text=' '*64001)
        elif fault=='truncated':response=Response(text=encode(value)[:-1])
        elif fault=='extra':value['fallback']=True;response=Response(text=encode(value))
        else:response=Response(text=encode(value))
    expected=review_frame(request('foreign request',curve=False)) if fault=='identity' else frame
    with pytest.raises(ContractError):admit_review(q,response,expected_frame=expected)



@pytest.mark.parametrize('text',['D7/D1约为18.2%。','D7/D1约为0.182。'])
def test_unknown_source_unit_keeps_dimensionless_ratio_and_literal_precision(text):
    q=request(text); result,status=evaluate(q,{'part_0':row(q,quantity_bindings=ratio_bindings(q))})
    assert status=='reviewed' and result['p']['disposition']=='accept'
    proofs=result['p']['professional_proofs']
    assert proofs[-1]['binding']['proof']['operation']=='ratio' and proofs[-1]['binding']['proof']['actual_scale_verified'] is False
    assert proofs[-1]['binding']['proof']['bindings'][0]['coordinate']['x']==7
    assert q['claims'][0]['unit'] is None and q['parts'][0]['text']==text


@pytest.mark.parametrize('purpose',['knowledge','interpretation','limitation','conditional_action'])
def test_actual_accepted_m02_scale_error_cannot_hide_in_semantic_only(purpose):
    fixture=json.loads(Path('tests/fixtures/review-contract-20261104/originals.json').read_text(encoding='utf-8'))
    actual=next(t['rendered_text'] for t in fixture['records']['M02-turn1']['render_trace']
                if t['part_id']=='s8p0')
    assert '0.55=55%' in actual
    q=request(actual);q['parts'][0]['purpose']=purpose
    result,status=evaluate(q,{'part_0':row(q)})
    assert result['p']['disposition']=='unassessed'
    assert result['p']['issue']['code']=='audit_numeric_coverage' and status!='reviewed'
    assert q['parts'][0]['text']==actual


@pytest.mark.parametrize('fault',['scale','duplicate','foreign','arity','coordinate_as_percent','extra_value_path'])
def test_quantity_near_misses_retain_original_numeric_and_scope_guards(fault):
    q=request('D7/D1约为18.2%。'); bindings=ratio_bindings(q)
    if fault=='scale':bindings[-1]['run']['expression']['op']='percentage_display';bindings[-1]['run']['expression']['inputs']=bindings[-1]['run']['expression']['inputs'][:1]
    elif fault=='duplicate':bindings.append(deepcopy(bindings[0]))
    elif fault=='foreign':bindings[-1]['run']['expression']['inputs']=[{'ref':'foreign'}]
    elif fault=='arity':bindings[-1]['run']['expression']['inputs']=bindings[-1]['run']['expression']['inputs'][:1]
    elif fault=='coordinate_as_percent':
        coordinate=next(k for k,v in part_reference_catalog(q,q['parts'][0]).items()
                        if v['kind']=='coordinate' and v['coordinate']['x']==1)
        bindings[-1]={'token':'n2','run':{'ref':coordinate}}
    else:bindings[-1]['path']=['value',6,'y']
    result,status=evaluate(q,{'part_0':row(q,quantity_bindings=bindings)})
    assert result['p']['disposition']!='accept' and status!='reviewed'
    assert q['claims'][0]['value'][6]['y']==.1 and q['claims'][0]['unit'] is None


def test_future_coordinate_label_does_not_claim_an_observation_or_unit():
    q=request('D0与D30尚无实际观测。')
    result,status=evaluate(q,{'part_0':row(q)})
    assert status=='reviewed' and result['p']['disposition']=='accept'
    assert all(p['authority']=='coordinate_label_only_not_observed' for p in result['p']['professional_proofs'])
    assert q['claims'][0]['value'][-1]['x']==7 and len(q['claims'][0]['value'])==7


def rule_context(*layers):
    values=[{'scope':scope,'source':source,'text':text,'sha256':digest(text)} for scope,source,text in layers]
    return {'layers':values,'sha256':digest(encode(values)),
            'prompt':'<project_rules>\n'+'\n---\n'.join(v['text'] for v in values)+'\n</project_rules>'}


def rule_row(q,kind,ref,value,unit):
    # Source identity is explicitly authored; the host reads any stated literal.
    # The retained arguments document the old independent rule oracle.
    from data_agent.agent.publication.numeric_literals import numeric_atoms
    tokens=[a['id'] for a in numeric_atoms(q['parts'][0]['text'])]
    quantity=({'token':tokens[0]} if len(tokens)==1 else {'tokens':tokens} if tokens else {'not_stated':True})
    return row(q,professional_checks=[{'kind':'action_threshold','quantity':quantity,
        'basis':{'kind':kind,'ref':ref},'asserted_as':'applicable_rule'}])


def test_effective_rule_layers_are_identical_to_prompt_and_override_in_order(tmp_path):
    from data_agent.knowledge.rules import ProjectRules
    rules=ProjectRules(tmp_path/'rules.md');rules.update('- 显著性阈值: 0.05\n')
    snapshot=rules.prompt_snapshot()
    assert snapshot['prompt']==rules.get_rules_for_prompt()
    q=request('项目统计约定的显著性水平为0.01。',curve=False)
    q['rule_context']=rule_context(('global','global.md','- 显著性阈值: 0.05'),('session','session.md','- 显著性阈值: 0.01'))
    result,status=evaluate(q,{'part_0':rule_row(q,'project_rule','project_alpha',.01,'alpha')})
    assert status=='reviewed' and result['p']['professional_proofs'][0]['binding']['rule']['source']['scope']=='session'
    q['parts'][0]['text']='项目统计约定的显著性水平为0.05。'
    result,_=evaluate(q,{'part_0':rule_row(q,'project_rule','project_alpha',.05,'alpha')})
    assert result['p']['disposition']!='accept'
    assert snapshot['layers'][0]['sha256']==digest('- 显著性阈值: 0.05\n')


@pytest.mark.parametrize('fault',['hash','prompt','unit_grant','invented_months'])
def test_rules_never_grant_source_unit_or_invented_reliability(fault):
    q=request('项目规则不提供业务单位或样本可靠性证明。',curve=False)
    q['rule_context']=rule_context(('global','rules.md','- 显著性阈值: 0.05'))
    r=rule_row(q,'project_rule','project_alpha',.05,'alpha')
    if fault=='hash':q['rule_context']['layers'][0]['text']='changed'
    elif fault=='prompt':q['rule_context']['prompt']='different actual prompt'
    elif fault=='unit_grant':
        # A statistical alpha cannot grant an observed series a factual scale.
        q=request('原观测为55%。')
        q['rule_context']=rule_context(('global','rules.md','- 显著性阈值: 0.05'))
        selected=operands(q)[1]
        r=row(q,quantity_bindings=[{'token':'n0','run':{'expression':{'op':'percentage_display','inputs':[{'ref':selected}]}}}])
    else:
        q['parts'][0]['text']='至少3个自然月才可靠。'
        r=rule_row(q,'method_condition','comparison_multiple_groups',3,'自然月')
    result,status=evaluate(q,{'part_0':r})
    assert status!='reviewed' and result['p']['disposition']!='accept'


@pytest.mark.parametrize('rule,value,unit',[('comparison_multiple_groups',2,'distinct_groups'),('pearson_nonzero_variance',0,'standard_deviation')])
def test_original_method_necessities_are_not_business_gates_or_sufficient_permissions(rule,value,unit):
    q=request('这是方法必要条件之一，不表示适用性充分，更不表示已经执行。',curve=False)
    result,status=evaluate(q,{'part_0':rule_row(q,'method_condition',rule,value,unit)})
    proof=result['p']['professional_proofs'][0]
    assert status=='reviewed' and proof['binding']['rule']['sufficient'] is False
    assert 'not permission' in proof['binding']['authority']
    assert q['claims']==[]


def split_document(q,*,required_bad=False,same_group=False):
    good='字段需要用户标识；限制是仅作方案。'
    units=[{'end_after':good,'group':0,**row(q)},
           {'end_after':None,'group':0 if same_group else 1,**row(q,disposition='reject',reason='No basis for optional advice.')}]
    check={'source':{'quote':q['parts'][1]['text']},'kind':'explanation','outcome':'satisfied',
        'support_refs':{},'support_units':[{'part':'part_0','unit':1 if required_bad else 0}], 'reason':'Original necessary fields and limits are actually retained.'}
    coverage={'request':{'disposition':'accept','reason':'Original obligation independently checked.', 'obligation_checks':[check]}}
    return {'part_0':{'units':units}},coverage


@pytest.mark.parametrize('required_bad,same_group',[(False,False),(True,False),(False,True)])
def test_exact_local_decisions_keep_independent_content_and_required_and_stop_conditions(required_bad,same_group):
    original='字段需要用户标识；限制是仅作方案。缺乏依据的额外建议。'
    q=request(original,curve=False,root=True);decisions,coverage=split_document(q,required_bad=required_bad,same_group=same_group)
    result,_=evaluate(q,decisions,coverage)
    units=result['p']['units']
    assert ''.join(u['text'] for u in units)==original
    assert all(u['text_origin']['parent_sha256']==digest(original) for u in units)
    assert result['root']['disposition']==('unassessed' if required_bad or same_group else 'accept')
    assert units[0]['decision']['disposition']==('unassessed' if same_group else 'accept')
    assert units[1]['decision']['disposition']=='reject'


@pytest.mark.parametrize('fault',['missing_anchor','ambiguous','tail','empty'])
def test_invalid_partition_does_not_rewrite_text_or_clear_an_independent_parent(fault):
    q=request('字段需要用户标识；限制是仅作方案。缺乏依据的额外建议。',curve=False,root=True)
    q['parts'].insert(1,{'part_id':'independent','kind':'text','purpose':'knowledge','text':'独立完整说明。',
                       'requirement_ids':['r'],'claim_refs':[]})
    decisions,coverage=split_document(request(q['parts'][0]['text'],curve=False,root=True))
    decisions['part_1']=row(q)
    if fault=='missing_anchor':decisions['part_0']['units'][0]['end_after']='不存在'
    elif fault=='ambiguous':q['parts'][0]['text']='字段需要用户标识；限制是仅作方案。'*2
    elif fault=='tail':decisions['part_0']['units']=decisions['part_0']['units'][:1]
    else:decisions['part_0']['units']=[]
    # No root success is asserted for this intentionally invalid proposal.
    coverage['request']['disposition']='unassessed';coverage['request']['obligation_checks']=[]
    result,status=evaluate(q,decisions,coverage)
    assert result['p']['disposition']!='accept' and status!='reviewed'
    assert result['independent']['disposition']=='accept'
    assert q['parts'][1]['text']=='独立完整说明。'


def test_offered_current_schema_and_envelope_are_the_same_one_shot_contract():
    from jsonschema import Draft7Validator
    from data_agent.agent.publication.historical_audit import json_review_schema
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from types import SimpleNamespace as NS
    q=request('纯咨询允许没有产品。',curve=False)
    schema=json_review_schema(q);Draft7Validator.check_schema(schema)
    raw=envelope(q,{'part_0':row(q)});Draft7Validator(schema).validate(raw)
    calls=[]
    def transport(**kwargs):
        calls.append(kwargs)
        assert kwargs['response_format']=={'type':'json_object'} and 'tools' not in kwargs
        assert json.loads(kwargs['messages'][-1]['content'])['response_contract']==schema
        return NS(choices=[NS(message=NS(content=encode(raw),tool_calls=[]),finish_reason='stop')])
    client=LLMClient(model_id='private/offline_contract',transport=transport,request_policy=ONE_SHOT,max_tokens=65536,timeout=600)
    frame=review_frame(q)
    with bind_request_purpose('publication_review'), bind_request_frame(frame):
        response=client.chat_once([{'role':'user','content':encode(review_view(q))}],response_format={'type':'json_object'})
    bound=admit_review(q,response,expected_frame=frame)
    result,status=review_parts(q,lambda _:bound)
    assert len(calls)==1 and calls[0]['num_retries']==0 and calls[0]['max_tokens']==65536
    assert status=='reviewed' and result['p']['disposition']=='accept' and q['claims']==[]


def test_actual_publisher_retains_exact_accepted_unit_and_derives_only_necessary_support(engine):
    from tests.support.audit_return import HistoricalPublicationService as PublicationService
    from data_agent.agent.publication.runtime import snapshot_for_turn
    from tests.test_trusted_publication_runtime import request as original_request,draft
    from data_agent.agent.publication.audit import decision_slots,coverage_slots
    loop,_=engine
    original_request(loop,'说明所需字段和限制。',kind='knowledge')
    from data_agent.agent.publication.turns import ensure_request_root
    ensure_request_root(loop)
    snapshot=snapshot_for_turn(loop)
    raw=json.loads(draft(snapshot))
    good='字段需要用户标识；限制是仅作方案。'
    bad='缺乏依据的额外建议。'
    raw['sections'][0]['parts']=[{'kind':'text','purpose':'knowledge','text':good+bad,'claim_refs':[]}]
    calls=[]
    def reviewer(q):
        calls.append(deepcopy(q))
        slot,part=next((slot,part) for slot,part in decision_slots(q).items() if part['kind']=='text')
        evidence=refs(q,*part['requirement_ids'])
        decisions={slot:{'units':[{'end_after':good,'group':0,**row(q,evidence_refs=evidence)},
                                 {'end_after':None,'group':1,**row(q,disposition='reject',evidence_refs=evidence)}]}}
        coverage={}
        for key,root in coverage_slots(q).items():
            coverage[key]={'disposition':'accept','reason':'Original fields and limitations are present.',
                'obligation_checks':[{'source':{'quote':root['text']},'kind':'explanation','outcome':'satisfied',
                    'support_refs':{},'support_units':[{'part':slot,'unit':0}],'reason':'Exact retained original text.'}]}
        return bind_review(q,envelope(q,decisions,coverage))
    answer=PublicationService(snapshot,auditor=reviewer).publish(encode(raw)).as_dict()
    assert len(calls)==1 and good in answer['body'] and bad not in answer['body']
    texts=[t for t in answer['render_trace'] if t['kind']=='text']
    assert [t['disposition'] for t in texts]==['accepted','reject']
    assert all(t['text_origin']['parent_sha256']==digest(good+bad) for t in texts)
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert raw['sections'][0]['parts'][0]['text']==good+bad


def test_normal_http_consultation_has_no_products_and_shares_actual_rules_with_once_review(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_shared_contract_normal_chains import _app,_events,_cold_refresh_export
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    _,cfg=engine
    text='p值是在原假设成立时，观察到当前或更极端结果的概率；不是原假设为真的概率。'
    class Main(_NativeProductModel):
        def chat(self,messages,system='',tools=None,**kw):
            self.actual_system=system
            return super().chat(messages,system=system,tools=tools,**kw)
    main=Main(text,None,None,{},[],expected_root_kind='explanation',expected_result_available=True)
    reviewer=_NativeProductModel('',None,None,{},[],expected_root_kind='explanation',expected_result_available=True,authorization_permissions='none')
    app,_=_app(main,reviewer)
    sid='single_review_v8_consultation'
    with app.test_client() as http:
        events=_events(http.post('/api/chat',json={'session_id':sid,'message':'什么是p值，如何正确解释？'}))
        assert [v['status'] for k,v in events if k=='turn_end']==['completed']
        saved=[m for m in load_session(sid)['messages'] if m.get('answer_ref')][-1]
        answer=read_answer(sid,saved['answer_ref'])
        assert text in answer['body'] and all(o['status']=='answered' for o in answer['requirement_outcomes'])
        assert answer['source_snapshot']['claims']==[] and answer['artifact_refs']==[]
        assert len(reviewer.authorization_requests)==len(reviewer.audit_requests)==1
        context=reviewer.audit_requests[0]['rule_context']
        assert context['prompt'] in main.actual_system
        assert answer['review_context']['rule_context']==context
    _cold_refresh_export(cfg,sid,saved,answer)
