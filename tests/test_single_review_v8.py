"""Current single-review qualifications; filename preserves test identity.

v6 migration (P4): the model-authored quantity/professional/coverage
channels are retired; witnesses below exercise the live verdict protocol
(scoped_request + {command, decisions}) and the host-owned binding
guards. Helpers at the top stay import-compatible for the remaining
sealed-replay suites until their own P4 migrations land.
"""
from copy import deepcopy
import json
from pathlib import Path

import pytest
from tests.test_trusted_publication_semantics import engine

from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA, review_frame
from tests.support.publication_runtime import reference_slots
from tests.support.audit_return import admit_review, review_parts
from data_agent.agent.publication.contracts import ContractError, digest, encode
from data_agent.agent.publication.review_contract import quantity_atoms
from data_agent.agent.publication.answer_references import part_reference_catalog
from data_agent.llm.client import Response, ToolCall, bind_request_purpose, bind_request_frame
from tests.support.audit_return import bind as bind_review
from tests.support.audit_return import document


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
    from tests.support.review_contract_author import live_verdict,segment_verdict
    assert live_verdict(q), 'Historical documents never execute current fixture verdicts.'
    return {'command':'submit_review','decisions':{key:segment_verdict(value) for key,value in decisions.items()}}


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


def rule_row(q,kind,ref,value,unit):
    # Retired-channel authoring helper kept only for pending importer files.
    from data_agent.agent.publication.numeric_literals import numeric_atoms
    tokens=[a['id'] for a in numeric_atoms(q['parts'][0]['text'])]
    quantity=({'token':tokens[0]} if len(tokens)==1 else {'tokens':tokens} if tokens else {'not_stated':True})
    return row(q,professional_checks=[{'kind':'action_threshold','quantity':quantity,
        'basis':{'kind':kind,'ref':ref},'asserted_as':'applicable_rule'}])


def scoped(text, **kwargs):
    """One live request through the real host preparation boundary."""
    from data_agent.agent.publication.live_review import scoped_request
    return scoped_request(request(text, **kwargs))


def live_evaluate(q, verdicts):
    """Author v6 segment verdicts; the host owns evidence and settlement."""
    calls = []
    def reviewer(actual):
        calls.append(deepcopy(actual))
        rows = [dict(part_id=part['part_id'], disposition=verdicts[part['part_id']])
                if isinstance(verdicts[part['part_id']], str)
                else dict(part_id=part['part_id'], **verdicts[part['part_id']])
                for part in actual['parts'] if part['part_id'] in verdicts]
        return bind_review(actual, document(actual, rows))
    result, status = review_parts(q, reviewer)
    assert len(calls) == 1
    return result, status


@pytest.mark.parametrize('fault',['tool','fence','duplicate','identity','oversize','truncated','extra'])
def test_primary_json_return_has_no_recovery_or_secondary_channel(fault):
    q=scoped('咨询正文。',curve=False); value=document(q,[dict(row(q),part_id='p')])
    frame=review_frame(q)
    with bind_request_purpose('publication_review'), bind_request_frame(frame):
        if fault=='tool':response=Response(tool_calls=[ToolCall('x','submit_review',value)])
        elif fault=='fence':response=Response(text='```json\n'+encode(value)+'\n```')
        elif fault=='duplicate':response=Response(text=encode(value)[:-1]+',"command":"submit_review"}')
        elif fault=='oversize':response=Response(text=' '*64001)
        elif fault=='truncated':response=Response(text=encode(value)[:-1])
        elif fault=='extra':value['fallback']=True;response=Response(text=encode(value))
        else:response=Response(text=encode(value))
    expected=review_frame(scoped('foreign request',curve=False)) if fault=='identity' else frame
    with pytest.raises(ContractError):admit_review(q,response,expected_frame=expected)


@pytest.mark.parametrize('text',['D7/D1约为18.2%。','D7/D1约为0.182。'])
def test_unknown_source_unit_keeps_dimensionless_ratio_and_literal_precision(text):
    q=scoped(text); result,status=live_evaluate(q,{'p':'accept'})
    assert status=='reviewed' and result['p']['disposition']=='accept'
    proof=result['p']['host_bindings'][-1]['proof']
    assert proof['operation']=='ratio' and proof['actual_scale_verified'] is False
    assert proof['bindings'][0]['coordinate']['x']==7
    assert q['claims'][0]['unit'] is None and q['parts'][0]['text']==text


@pytest.mark.parametrize('purpose',['knowledge','interpretation','limitation','conditional_action'])
def test_actual_accepted_m02_scale_error_cannot_hide_in_semantic_only(purpose):
    fixture=json.loads(Path('tests/fixtures/review-contract-20261104/originals.json').read_text(encoding='utf-8'))
    actual=next(t['rendered_text'] for t in fixture['records']['M02-turn1']['render_trace']
                if t['part_id']=='s8p0')
    assert '0.55=55%' in actual
    q=scoped(actual);q['parts'][0]['purpose']=purpose
    result,status=live_evaluate(q,{'p':'accept'})
    assert result['p']['disposition']=='unassessed'
    assert result['p']['issue']['code']=='audit_numeric_coverage' and status!='reviewed'
    assert q['parts'][0]['text']==actual


def test_future_coordinate_label_does_not_claim_an_observation_or_unit():
    q=scoped('D0与D30尚无实际观测。')
    result,status=live_evaluate(q,{'p':'accept'})
    assert status=='reviewed' and result['p']['disposition']=='accept'
    roles=[p for p in result['p']['professional_proofs'] if p['status']=='literal_bound']
    assert roles and all(p['authority']=='coordinate_label_only_not_observed' for p in roles)
    assert q['claims'][0]['value'][-1]['x']==7 and len(q['claims'][0]['value'])==7


def rule_context(*layers):
    values=[{'scope':scope,'source':source,'text':text,'sha256':digest(text)} for scope,source,text in layers]
    return {'layers':values,'sha256':digest(encode(values)),
            'prompt':'<project_rules>\n'+'\n---\n'.join(v['text'] for v in values)+'\n</project_rules>'}


def test_effective_rule_layers_are_identical_to_prompt_and_override_in_order(tmp_path):
    from data_agent.knowledge.rules import ProjectRules
    from data_agent.agent.publication.review_rules import rule_catalog
    rules=ProjectRules(tmp_path/'rules.md');rules.update('- 显著性阈值: 0.05\n')
    snapshot=rules.prompt_snapshot()
    assert snapshot['prompt']==rules.get_rules_for_prompt()
    # The live owner's rule catalog carries the effective (session-overriding)
    # value in declared layer order; a global-only value never overrides it.
    q=scoped('项目统计约定的显著性水平为0.01。',curve=False)
    q['rule_context']=rule_context(('global','global.md','- 显著性阈值: 0.05'),('session','session.md','- 显著性阈值: 0.01'))
    catalog=rule_catalog(q)
    assert catalog['project_alpha']['value']==0.01 and catalog['project_alpha']['source']['scope']=='session'
    from data_agent.agent.publication.answer_references import compile_runs
    refs = part_reference_catalog(q, q['parts'][0])
    ref = next(key for key, value in refs.items() if value.get('rule_id') == 'project_alpha')
    compiled = compile_runs([{'text': '项目统计约定的显著性水平为'}, {'ref': ref}, {'text': '。'}], refs)
    assert compiled['text'] == q['parts'][0]['text']
    q['parts'][0]['host_bindings'] = compiled['host_bindings']
    result,status=live_evaluate(q,{'p':'accept'})
    assert result['p']['disposition']=='accept' and status=='reviewed', result
    q2=scoped('项目统计约定的显著性水平为0.05。',curve=False)
    q2['rule_context']=rule_context(('global','global.md','- 显著性阈值: 0.05'),('session','session.md','- 显著性阈值: 0.01'))
    assert rule_catalog(q2)['project_alpha']['value']==0.01  # order, not value match, decides
    result2,_=live_evaluate(q2,{'p':'accept'})
    assert result2['p']['issue']['code']=='audit_numeric_coverage'
    assert snapshot['layers'][0]['sha256']==digest('- 显著性阈值: 0.05\n')


def test_rules_never_grant_source_unit_or_invented_reliability():
    # A statistical alpha cannot grant an observed series a factual scale:
    # the host leaves 55% unbound without a verified scale and rejects accept.
    q=scoped('原观测为55%。')
    q['rule_context']=rule_context(('global','rules.md','- 显著性阈值: 0.05'))
    result,status=live_evaluate(q,{'p':'accept'})
    assert status!='reviewed' and result['p']['issue']['code']=='audit_numeric_coverage'
    # An invented reliability reading stays the semantic judge's call: the
    # fixed author gaps it instead of the rule value blessing months.
    q2=scoped('至少3个自然月才可靠。',curve=False)
    q2['rule_context']=rule_context(('global','rules.md','- 比较: comparison_multiple_groups 2 distinct_groups'))
    result2,status2=live_evaluate(q2,{'p':{'disposition':'gap','reason':'组数必要条件不建立自然月可靠性。'}})
    assert result2['p']['disposition']=='reject' and q2['parts'][0]['text']=='至少3个自然月才可靠。'


def test_offered_current_view_and_envelope_are_the_same_one_shot_contract():
    from data_agent.agent.publication.live_review import INSTRUCTIONS, review_view
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from types import SimpleNamespace as NS
    q=scoped('纯咨询允许没有产品。',curve=False)
    view=review_view(q)
    assert not {'response_contract','reference_catalog'} & view.keys()
    raw=document(q,[dict(row(q),part_id='p')])
    calls=[]
    def transport(**kwargs):
        calls.append(kwargs)
        assert kwargs['response_format']=={'type':'json_object'} and 'tools' not in kwargs
        assert json.loads(kwargs['messages'][-1]['content'])['protocol']==view['protocol']
        return NS(choices=[NS(message=NS(content=encode(raw),tool_calls=[]),finish_reason='stop')])
    client=LLMClient(model_id='private/offline_contract',transport=transport,request_policy=ONE_SHOT,max_tokens=65536,timeout=600)
    frame=review_frame(q)
    with bind_request_purpose('publication_review'), bind_request_frame(frame):
        response=client.chat_once([{'role':'user','content':encode(view)}],system=INSTRUCTIONS,response_format={'type':'json_object'})
    bound=admit_review(q,response,expected_frame=frame)
    result,status=review_parts(q,lambda _:bound)
    assert len(calls)==1 and calls[0]['num_retries']==0 and calls[0]['max_tokens']==65536
    assert status=='reviewed' and result['p']['disposition']=='accept' and q['claims']==[]


def test_actual_publisher_retains_exact_accepted_unit_and_derives_only_necessary_support(engine):
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import PublicationService
    from tests.test_trusted_publication_runtime import request as original_request,draft
    from data_agent.agent.publication.audit import decision_slots
    from tests.support.publication_runtime import coverage_slots
    loop,_=engine
    original_request(loop,'说明所需字段和限制。',kind='knowledge')
    from data_agent.agent.publication.turns import ensure_request_root
    ensure_request_root(loop)
    snapshot=snapshot_for_turn(loop)
    raw=json.loads(draft(snapshot))
    good='字段需要用户标识；限制是仅作方案。'
    bad='缺乏依据的额外建议。'
    # The host splits the authored units before dispatch; each child segment
    # carries one verdict on the current wire.
    raw['sections'][0]['parts']=[{'kind':'text','purpose':'knowledge','text':good+bad,'claim_refs':[],
        'text_units':[{'start':0,'end':len(good)},{'start':len(good),'end':len(good)+len(bad)}]}]
    calls=[]
    def reviewer(q):
        calls.append(deepcopy(q))
        verdicts={}
        for slot,part in decision_slots(q).items():
            if part['kind']!='text':continue
            verdicts[part['part_id']]=(dict(disposition='reject',reason='No basis for optional advice.')
                if part['text']==bad else dict(disposition='accept',reason='Fields and limitation retained.'))
        return bind_review(q,document(q,[dict(part_id=pid,**v) for pid,v in verdicts.items()]))
    answer=PublicationService(snapshot,auditor=reviewer).publish(encode(raw)).as_dict()
    assert len(calls)==1 and good in answer['body'] and bad not in answer['body']
    texts=[t for t in answer['render_trace'] if t['kind']=='text']
    assert [t['disposition'] for t in texts]==['accepted','reject']
    accepted=[t for t in texts if t['disposition']=='accepted']
    assert all(t['text_origin']['parent_sha256']==digest(good+bad) for t in accepted)
    assert [t['text_origin']['start'] for t in accepted]==[0]
    assert accepted[0]['text_origin']['unit_sha256']==digest(good)
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert raw['sections'][0]['parts'][0]['text']==good+bad


@pytest.mark.parametrize('numeric_rule', [False,True])
def test_normal_http_consultation_has_no_products_and_shares_actual_rules_with_once_review(engine, monkeypatch, tmp_path, numeric_rule):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_shared_contract_normal_chains import _app,_events,_cold_refresh_export
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    _,cfg=engine
    from tests.support.publication_runtime import PublicationService
    requests=[];evaluate=PublicationService._evaluate_review
    def observe(service, request):
        requests.append(deepcopy(request))
        return evaluate(service, request)
    monkeypatch.setattr(PublicationService, '_evaluate_review', observe)
    text='p值是在原假设成立时，观察到当前或更极端结果的概率；不是原假设为真的概率。'
    sid='single_review_v8_consultation'
    if numeric_rule:
        from data_agent.knowledge.rules import ProjectRules
        from data_agent.tools import knowledge_tools
        rules=ProjectRules(tmp_path/'actual-project-rules.md')
        rules.update('- 显著性阈值: 0.05\n')
        rules.update_session_rules(sid,'- 显著性阈值: 0.01\n')
        original_instances=knowledge_tools.get_knowledge_instances
        def local_instances():
            _,library,memory=original_instances()
            return rules,library,memory
        monkeypatch.setattr(knowledge_tools,'get_knowledge_instances',local_instances)
    class Main(_NativeProductModel):
        def chat(self,messages,system='',tools=None,**kw):
            if system.startswith('回答通用数据分析咨询或普通寒暄。'):
                from data_agent.llm.client import Response
                assert messages[-1]['content'] == '什么是p值，如何正确解释？'
                # Exercise the original once-review path, rather than claiming
                # the separate consultation-isolation proof in this witness.
                return Response(text=encode({'answer':'', 'needs_analysis':True}))
            self.actual_system=system
            response=super().chat(messages,system=system,tools=tools,**kw)
            if numeric_rule and response.tool_calls and response.tool_calls[0].name=='submit_answer':
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                ref, = [key for key,row in view['answer_references'].items() if row.get('rule_id')=='project_alpha']
                assert view['answer_references'][ref]['value']==.01
                response.tool_calls[0].arguments['content'].append({'purpose':'knowledge','runs':[
                    {'text':'项目统计约定的显著性水平为'},{'ref':ref},{'text':'。'}]})
            return response
    main=Main(text,None,None,{},[],expected_root_kind='explanation',expected_result_available=True)
    reviewer=_NativeProductModel('',None,None,{},[],expected_root_kind='explanation',expected_result_available=True,authorization_permissions='none')
    app,_=_app(main,reviewer)
    with app.test_client() as http:
        events=_events(http.post('/api/chat',json={'session_id':sid,'message':'什么是p值，如何正确解释？'}))
        assert [v['status'] for k,v in events if k=='turn_end']==['completed']
        saved=[m for m in load_session(sid)['messages'] if m.get('answer_ref')][-1]
        answer=read_answer(sid,saved['answer_ref'])
        assert text in answer['body'] and all(o['status']=='answered' for o in answer['requirement_outcomes'])
        assert answer['source_snapshot']['claims']==[] and answer['artifact_refs']==[]
        assert len(reviewer.authorization_requests)==len(reviewer.audit_requests)==1
        context=requests[0]['rule_context']
        assert context['prompt'] in main.actual_system
        assert answer['review_context']['rule_context']==context
        if numeric_rule:
            assert '项目统计约定的显著性水平为0.01。' in answer['body'] and answer['issues']==[]
            bound=[binding for trace in answer['render_trace'] for binding in trace.get('host_bindings',[])
                   if binding['kind']=='rule']
            assert len(bound)==1 and bound[0]['proof']['rule']['source']['scope']=='session'
            assert bound[0]['proof']['rule']['source']['sha256']==digest('- 显著性阈值: 0.01')
    _cold_refresh_export(cfg,sid,saved,answer)
    if numeric_rule:
        path=cfg.sessions_resolved/sid/saved['answer_ref']['path']; before=path.read_bytes()
        rules.update_session_rules(sid,'- 显著性阈值: 0.02\n')
        assert read_answer(sid,saved['answer_ref'])==answer and path.read_bytes()==before
