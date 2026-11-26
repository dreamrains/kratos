from tests.support.rendered_text import span_text
from tests.support.publication_runtime import expand_answer_references as _current_answer_references
from tests.support.component_drafts import component_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""Current single-review qualifications; filename preserves test identity.

v6 migration (P4): the model-authored quantity/professional/coverage
channels are retired; witnesses below exercise the live verdict protocol
(scoped_request + {command, decisions}) and the host-owned binding
guards. Shared author helpers emit only the current live verdict protocol.
"""
from copy import deepcopy
import json
from pathlib import Path

import pytest
from tests.test_trusted_publication_semantics import engine

from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
from data_agent.agent.publication.audit import review_frame
from tests.support.publication_runtime import reference_slots
from tests.support.audit_return import admit_review, review_parts
from data_agent.agent.publication.contracts import ContractError, digest, encode
from data_agent.agent.publication.live_review import quantity_atoms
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


def operands(q):
    catalog=part_reference_catalog(q,q['parts'][0])
    return {int(v['coordinate']['x']):key for key,v in catalog.items()
            if v['kind']=='quantity' and v.get('coordinate')}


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


@pytest.mark.parametrize('kind', ['table', 'scenario'])
def test_review_wire_preserves_original_observations_limits_and_full_window(kind):
    """Projection inputs confer no execution proof; all judgement fields survive."""
    from data_agent.agent.publication.live_review import scoped_request, review_view
    observation = {'source_rows':23, 'valid_rows':20, 'excluded_rows':3,
                   'excluded_nonfinite':2, 'excluded_missing':1}
    gap = {'status':'evidence_insufficient', 'reason':'零基线的百分比未知。'}
    window = {'periods': [{'start':f'2026-09-{day:02d}', 'end':f'2026-10-{day:02d}'}
                          for day in range(1, 7)]}
    assert len(encode(window)) > 128
    value = {'estimate':None, 'observation':observation, 'completion_gaps':[gap],
             'percentage_limitation':'基准为零，不报告百分比。'}
    if kind == 'scenario':
        value = [{'family':family, 'x':30, 'value':estimate, 'status':'scenario',
                  'validation':'unvalidated', 'observed_x_range':[1, 7],
                  'r_squared':fit, 'observation':deepcopy(observation),
                  'completion_gaps':[deepcopy(gap)], 'percentage_limitation':'零基线未知'}
                 for family, estimate, fit in [('power', .02, .98), ('logarithmic', None, None)]]
    q = request('仅解释当前观测与缺口，不作外推。', curve=False)
    q['claims'] = [{'id':'actual', 'label':'实际结果和适用范围', 'unit':None,
                    'value':deepcopy(value), 'scope':{'dataset':'original', 'time_scope':encode(window)},
                    'limitations':['排除项不补零；未验证外推。'],
                    'target':{'tool':'curve_fitting' if kind=='scenario' else 'compare_periods',
                              'business_product':{'kind':kind}}}]
    q['requirements'][0]['claim_ids'] = ['actual']
    q['parts'][0]['claim_refs'] = ['actual']
    q['answer_context'] = {'selected_products':[{'kind':'claim', 'ref':'actual'}]}
    original = deepcopy(q)
    wire = review_view(scoped_request(q))
    claim, = wire['claims']
    assert claim['range'] == window and claim['limitations']==['排除项不补零；未验证外推。']
    retained = claim['value']
    if kind == 'scenario':
        shared = {key:child for key,child in retained.items() if key!='families'}
        retained = [dict(shared, **family) for family in retained['families']]
    assert retained == value and q == original


@pytest.mark.parametrize('fault',['tool','fence','duplicate','identity','oversize','truncated','extra'])
def test_primary_json_return_has_no_recovery_or_secondary_channel(fault):
    q=scoped('咨询正文。',curve=False); value=document(q,[{'part_id':'p','disposition':'accept','reason':'Independent current segment verdict.'}])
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
    from data_agent.agent.publication.answer_references import compile_literal_references
    from data_agent.agent.publication.live_review import scoped_request
    q=request(text); refs=operands(q); start=text.index('约为')+2
    q['parts'][0].update(compile_literal_references(text,[{'start':start,'end':len(text)-1,
        'value':{'expression':{'op':'ratio','inputs':[{'ref':refs[7]},{'ref':refs[1]}]}}}],
        part_reference_catalog(q,q['parts'][0])))
    q=scoped_request(q); result,status=live_evaluate(q,{'p':'accept'})
    assert status=='reviewed' and result['p']['disposition']=='accept'
    proof=result['p']['host_bindings'][-1]['proof']
    assert proof['operation']=='ratio' and proof['actual_scale_verified'] is False
    assert proof['bindings'][0]['value_path']==[6,'y'] and proof['bindings'][0]['claim_id']=='curve'
    assert part_reference_catalog(q,q['parts'][0])[refs[7]]['coordinate']=={'x':7}
    assert q['claims'][0]['unit'] is None and q['parts'][0]['text']==text


@pytest.mark.parametrize('purpose',['knowledge','interpretation','limitation','conditional_action'])
def test_actual_accepted_m02_scale_error_cannot_hide_in_semantic_only(purpose):
    fixture=json.loads(Path('tests/fixtures/review-contract-20261104/originals.json').read_text(encoding='utf-8'))
    actual=next(span_text(fixture['records']['M02-turn1'], t) for t in fixture['records']['M02-turn1']['render_trace']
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
    coordinates=[p for p in roles if p['authority']=='coordinate_label_only_not_observed']
    assert {p['literal'] for p in coordinates}=={'D0','D30'}
    assert all(p['authority'] in {'coordinate_label_only_not_observed','label_only'} for p in roles)
    assert not any(p['status']=='host_bound' for p in result['p']['professional_proofs'])
    assert q['claims'][0]['value'][-1]['x']==7 and len(q['claims'][0]['value'])==7


def rule_context(*layers):
    values=[{'scope':scope,'source':source,'text':text,'sha256':digest(text)} for scope,source,text in layers]
    return {'layers':values,'sha256':digest(encode(values)),
            'prompt':'<project_rules>\n'+'\n---\n'.join(v['text'] for v in values)+'\n</project_rules>'}


def test_effective_rule_layers_are_identical_to_prompt_and_override_in_order(tmp_path):
    from data_agent.knowledge.rules import ProjectRules
    from data_agent.agent.publication.review_rules import rule_catalog
    rules=ProjectRules(tmp_path/'rules.md');rules.path.write_bytes(b'- significance_alpha: 0.05\n')
    snapshot=rules.prompt_snapshot()
    assert snapshot['prompt']==rules.get_rules_for_prompt()
    # The live owner's rule catalog carries the effective (session-overriding)
    # value in declared layer order; a global-only value never overrides it.
    q=scoped('项目统计约定的显著性水平为0.01。',curve=False)
    q['rule_context']=rule_context(('global','global.md','- significance_alpha: 0.05'),('session','session.md','- significance_alpha: 0.01'))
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
    q2['rule_context']=rule_context(('global','global.md','- significance_alpha: 0.05'),('session','session.md','- significance_alpha: 0.01'))
    assert rule_catalog(q2)['project_alpha']['value']==0.01  # order, not value match, decides
    result2,_=live_evaluate(q2,{'p':'accept'})
    assert result2['p']['issue']['code']=='audit_numeric_coverage'
    assert snapshot['layers'][0]['sha256']==digest('- significance_alpha: 0.05\n')


def test_rules_never_grant_source_unit_or_invented_reliability():
    # A statistical alpha cannot grant an observed series a factual scale:
    # the host leaves 55% unbound without a verified scale and rejects accept.
    q=scoped('原观测为55%。')
    q['rule_context']=rule_context(('global','rules.md','- significance_alpha: 0.05'))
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
    assert 'reference_catalog' not in view
    assert view['response_contract']=={'command':'submit_review','keys':['command','decisions'],
                                       'decision_slots':['part_0']}
    raw=document(q,[{'part_id':'p','disposition':'accept','reason':'Independent current segment verdict.'}])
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
    from data_agent.agent.publication.service import PublicationService
    from tests.test_trusted_publication_runtime import request as original_request,draft
    from data_agent.agent.publication.review_contract import decision_slots
    loop,_=engine
    original_request(loop,'说明所需字段和限制。',kind='knowledge')
    from data_agent.agent.request_context import ensure_request_root
    ensure_request_root(loop)
    snapshot=component_snapshot(loop)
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
            if part['kind']=='request':
                assert part['text']=='说明所需字段和限制。'
                verdicts[part['part_id']]=dict(disposition='accept',reason='The retained field requirement and limitation answer this original.')
                continue
            if part['kind']!='text':continue
            verdicts[part['part_id']]=(dict(disposition='reject',reason='No basis for optional advice.')
                if part['text']==bad else dict(disposition='accept',reason='Fields and limitation retained.'))
        return bind_review(q,document(q,[dict(part_id=pid,**v) for pid,v in verdicts.items()]))
    answer=compose_component(PublicationService(snapshot,auditor=reviewer), sections=_component_json.loads(encode(raw)).get('sections', [])).as_dict()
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
    from data_agent.agent.publication.service import PublicationService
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
        rules.path.write_bytes(b'- significance_alpha: 0.05\n')
        rules._session_knowledge_path(sid).parent.mkdir(parents=True,exist_ok=True)
        rules._session_knowledge_path(sid).write_text('- significance_alpha: 0.01\n',encoding='utf-8')
        monkeypatch.setattr('data_agent.knowledge.rules.get_project_rules',lambda:rules)
    class Main(_NativeProductModel):
        def chat(self,messages,system='',tools=None,**kw):
            self.actual_system=system
            response=super().chat(messages,system=system,tools=tools,**kw)
            if numeric_rule and response.tool_calls and response.tool_calls[0].name=='submit_answer':
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                ref, = [key for key,row in _current_answer_references(view).items() if row.get('rule_id')=='project_alpha']
                assert _current_answer_references(view)[ref]['value']==.01
                response.tool_calls[0].arguments['content'].append({'purpose':'knowledge','runs':[
                    {'text':'项目统计约定的显著性水平为'},{'ref':ref},{'text':'。'}]})
            return response
    main=Main(text,None,None,{},[],expected_root_kind='explanation',expected_result_available=True)
    reviewer=_NativeProductModel('',None,None,{},[],expected_root_kind='explanation',expected_result_available=True,authorization_permissions='none',review_original='什么是p值，如何正确解释？')
    reviewer.review_texts.update({text,'项目统计约定的显著性水平为0.01。'})
    app,_=_app(main,reviewer)
    with app.test_client() as http:
        events=_events(http.post('/api/chat',json={'session_id':sid,'message':'什么是p值，如何正确解释？'}))
        assert [v['status'] for k,v in events if k=='turn_end']==['completed']
        saved=[m for m in load_session(sid)['messages'] if m.get('answer_ref')][-1]
        answer=read_answer(sid,saved['answer_ref'])
        assert text in answer['body'] and all(o['status']=='answered' for o in answer['requirement_outcomes'])
        assert answer['source_snapshot']['claims']==[] and answer['artifact_refs']==[]
        assert not reviewer.authorization_requests and len(reviewer.audit_requests)==1
        context=requests[0]['rule_context']
        assert context['prompt'] in main.actual_system
        assert answer['review_context']['rule_context']==context
        if numeric_rule:
            assert '项目统计约定的显著性水平为0.01。' in answer['body'] and answer['issues']==[]
            bound=[binding for trace in answer['render_trace'] for binding in trace.get('host_bindings',[])
                   if binding['kind']=='rule']
            assert len(bound)==1 and bound[0]['proof']['rule']['source']['scope']=='session'
            assert bound[0]['proof']['rule']['source']['sha256']==digest('- significance_alpha: 0.01')
    _cold_refresh_export(cfg,sid,saved,answer)
    if numeric_rule:
        path=cfg.sessions_resolved/sid/saved['answer_ref']['path']; before=path.read_bytes()
        rules._session_knowledge_path(sid).write_text('- significance_alpha: 0.02\n',encoding='utf-8')
        assert read_answer(sid,saved['answer_ref'])==answer and path.read_bytes()==before


@pytest.mark.parametrize('object_value,session_value,expected,scope_name',[
    (None,None,.08,'global'),('.03',None,.03,'object'),('.03','.01',.01,'session'),
    ('.03','0',0.,'session'),('.03','1',1.,'session'),('.03','1e-2',.01,'session'),
    ('.03','NaN',None,None),('.03','true',None,None),('.03','-0.01',None,None),('.03','1.1',None,None)])
def test_significance_alpha_keeps_actual_layers_priority_and_invalid_override_without_default(tmp_path,monkeypatch,object_value,session_value,expected,scope_name):
    from data_agent.knowledge.rules import ProjectRules
    from data_agent.agent.publication.review_rules import rule_catalog,validate_rule_context
    from data_agent.agent.publication.contracts import ContractError
    rules=ProjectRules(tmp_path/'global.md')
    rules.path.write_text('- significance_alpha: 0.08\n',encoding='utf-8')
    obj=tmp_path/'object.md';session=tmp_path/'session.md'
    monkeypatch.setattr(rules,'_object_knowledge_path',lambda name:obj)
    monkeypatch.setattr(rules,'_session_knowledge_path',lambda sid:session)
    if object_value is not None:obj.write_text('- significance_alpha: '+object_value+'\n',encoding='utf-8')
    if session_value is not None:session.write_text('- significance_alpha: '+session_value+'\n',encoding='utf-8')
    originals={p:p.read_bytes() for p in (rules.path,obj,session) if p.exists()}
    snapshot=rules.prompt_snapshot(object_name='actual-object',session_id='actual-session')
    assert validate_rule_context(snapshot)==snapshot
    assert snapshot['prompt']==rules.get_rules_for_prompt(object_name='actual-object',session_id='actual-session')
    catalog=rule_catalog({'rule_context':snapshot})
    if expected is None:assert 'project_alpha' not in catalog
    else:
        rule=catalog['project_alpha'];assert rule['value']==expected and rule['source']['scope']==scope_name
        origin=rule['source'];start,end=rule['source_span'].values()
        assert origin['sha256']==digest(origin['text']) and origin['text'][start:end].startswith('- significance_alpha:')
    changed=deepcopy(snapshot);changed['layers'][-1]['text']+='changed'
    with pytest.raises(ContractError):validate_rule_context(changed)
    assert all(p.read_bytes()==raw for p,raw in originals.items())


def test_significance_alpha_unknown_keys_do_not_become_a_numeric_convention(tmp_path):
    from data_agent.knowledge.rules import ProjectRules
    from data_agent.agent.publication.review_rules import rule_catalog
    rules=ProjectRules(tmp_path/'rules.md')
    rules.path.write_text('- significance_alpha: .07\n- significance_alpha_typo: .01\n',encoding='utf-8')
    assert rule_catalog({'rule_context':rules.prompt_snapshot()})['project_alpha']['value']==.07
    rules.path.write_text('- unrelated: .01\n',encoding='utf-8');rules.load()
    assert 'project_alpha' not in rule_catalog({'rule_context':rules.prompt_snapshot()})
    missing=ProjectRules(tmp_path/'missing.md')
    assert rule_catalog({'rule_context':missing.prompt_snapshot()})['project_alpha']['value']==.05
    assert not missing.path.exists()
