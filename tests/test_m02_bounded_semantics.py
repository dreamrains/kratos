"""Bounded host/observer qualifications, never a real-model semantic PASS."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path

import pytest

from tests.test_trusted_publication_semantics import engine


FIXTURE=Path('tests/fixtures/m02-bounded-20261103/original.json')
VALUES=[.55,.42,.31,.24,.18,.13,.10]
GOOD_RATIO='D7/D1约为18.2%，这是同一变量的无量纲比率。'
BAD_PP='D7比D1降低45个百分点。'
BAD_GATE='累积至少1–2个成熟cohort后才能评估。'
BAD_SCALE='retention 单位未声明，0.55=55% 为按值读取。'
ADVICE='若需要检验D30，应收集同口径实际观测并做留出验证；未验证前不用于预测承诺。'


def _quantity(text,operation='ratio',result=18.2,unit='percent',indices=(6,0),decimals=1):
    return {'source':{'start':0,'end':len(text)},'kind':'curve_quantity',
        'inputs':[{'kind':'current_product','ref':'curve','path':[i,'y']} for i in indices],
        'operation':operation,'result':result,'result_unit':unit,'display_decimals':decimals,
        'asserted_as':'factual','scale_binding':'current','verdict':'supported'}


def _request(text,unit=None):
    from data_agent.agent.publication.historical_audit import LEGACY_PROFESSIONAL_SCHEMA as AUDIT_REQUEST_SCHEMA
    target={'tool':'curve_fitting','business_product':{'kind':'series'}}
    if unit:target['curve_scale_binding']={'unit':unit,'receipt_id':'component_only'}
    return {'schema':AUDIT_REQUEST_SCHEMA,'parts':[{'part_id':'p','kind':'text',
        'purpose':'interpretation','text':text,'requirement_ids':['root'],'claim_refs':['curve']}],
        'requirements':[{'id':'root','source_turn':'msg_original','source_request':'保留原值、合法推导和未知边界。',
                         'claim_ids':['curve']}],
        'claims':[{'id':'curve','value':[{'x':i+1,'y':v} for i,v in enumerate(VALUES)],
                   'unit':unit,'scope':{'dataset':'retention','population':'same seven points','time_scope':'D1-D7'},
                   'target':target}]}


def _review(q,check):
    from tests.support.audit_return import review_parts
    from tests.support.audit_return import document,bind
    raw=document(q,[{'part_id':'p','disposition':'accept','reason':'Explicit bounded independent case.',
        'evidence_refs':['root','curve'],'professional_checks':[check]}])
    calls=[]
    decisions,_=review_parts(q,lambda actual:(calls.append(deepcopy(actual)),bind(actual,raw))[1])
    assert len(calls)==1
    return decisions['p']


@pytest.mark.parametrize('op,indices,value,unit,scale,decimals',[
    ('raw',(6,),.1,'raw',None,2),
    ('difference',(0,6),.45,'raw',None,2),
    ('ratio',(6,0),18.2,'percent',None,1),
    ('percent_change',(0,6),-81.82,'percent',None,2),
    ('percentage_point_change',(0,6),-45,'percentage_points','proportion',2),
    ('percentage_point_change',(0,6),-.45,'percentage_points','percent',2),
    ('percentage_display',(6,),10,'percent','proportion',2),
    ('percentage_display',(6,),.1,'percent','percent',2),
])
def test_bound_curve_operations_keep_original_scale_and_dimensionless_meaning(op,indices,value,unit,scale,decimals):
    text='本例只核精确原值路径、运算和显示精度，不声称任意语言已核。'
    q=_request(text,scale);check=_quantity(text,op,value,unit,indices,decimals)
    d=_review(q,check)
    assert d['disposition']=='accept'
    proof,=d['professional_proofs']
    assert proof['operation']==op and proof['actual_scale_verified']==bool(scale)
    assert proof['bindings'][0]['coordinate']['x']==indices[0]+1
    assert q['claims'][0]['value'][6]['y']==.1


@pytest.mark.parametrize('fault,code',[
    ('unknown_pp','audit_curve_scale'),('unknown_percent','audit_curve_scale'),
    ('zero','audit_curve_arithmetic'),('path','audit_curve_operand'),
    ('value','audit_curve_arithmetic'),('unit','audit_curve_unit'),
    ('foreign','audit_professional_contract'),('two_products','audit_curve_operand'),
])
def test_curve_quantity_near_misses_have_no_scale_or_numeric_authority(fault,code):
    q=_request(GOOD_RATIO);check=_quantity(GOOD_RATIO)
    if fault=='unknown_pp':check=_quantity(GOOD_RATIO,'percentage_point_change',-45,'percentage_points',(0,6),2)
    elif fault=='unknown_percent':check=_quantity(GOOD_RATIO,'percentage_display',10,'percent',(6,),2)
    elif fault=='zero':q['claims'][0]['value'][0]['y']=0
    elif fault=='path':check['inputs'][0]['path']=[6,'x']
    elif fault=='value':check['result']=55
    elif fault=='unit':check['result_unit']='percentage_points'
    elif fault=='foreign':check['inputs'][0]['ref']='foreign'
    else:
        c=deepcopy(q['claims'][0]);c['id']='other';q['claims'].append(c)
        q['parts'][0]['claim_refs'].append('other');check['inputs'][0]['ref']='other'
    d=_review(q,check)
    assert d['disposition']!='accept' and d['issue']['code']==code


def test_explicit_hypothetical_scale_is_not_an_actual_unit_or_future_observation():
    text='仅假设原值为比例，则0.10可示例呈现10%；源尺度未确认。'
    q=_request(text);check=_quantity(text,'percentage_display',10,'percent',(6,),2)
    check.update(asserted_as='hypothetical',scale_binding='assume_fraction',label={'start':0,'end':9})
    d=_review(q,check);proof,=d['professional_proofs']
    assert d['disposition']=='accept' and proof['status']=='illustrative'
    assert proof['actual_scale_verified'] is False and proof['authority']=='hypothetical_only'
    check.pop('label');assert _review(q,check)['disposition']!='accept'


def test_real_observation_cannot_become_a_reliability_rule_and_full_ranges_stay_bound():
    from tests.test_r4_professional_checks import _request as threshold_request,_check,_review as threshold_review
    q=threshold_request();check=_check();check.pop('rule_origin')
    d,_=threshold_review(q,[check])
    assert d['disposition']!='accept' and d['issue']['code']=='audit_threshold_basis'
    for lower,upper,unit in [(2,3,'自然月'),(1,2,'cohort')]:
        check=_check();check.update(threshold={'lower':lower,'upper':upper,'unit':unit},basis={'kind':'unsupported'})
        d,_=threshold_review(q,[check]);assert d['disposition']!='accept'
        assert d['professional_proofs'][0]['threshold']=={'lower':lower,'upper':upper,'unit':unit}


@pytest.mark.parametrize('fault',['gap','overlap','out_of_bounds','empty','tail'])
def test_original_text_unit_partition_never_repairs_missing_or_changed_content(fault):
    from data_agent.agent.publication.contracts import text_unit_spans
    text='保留条件，且必须停止。';units=[{'start':0,'end':4},{'start':4,'end':len(text)}]
    if fault=='gap':units[1]['start']=5
    elif fault=='overlap':units[1]['start']=3
    elif fault=='out_of_bounds':units[-1]['end']+=1
    elif fault=='empty':units[0]['end']=0
    else:units[-1]['end']-=1
    with pytest.raises(ValueError):text_unit_spans(text,units)


def test_exact_old_m02_mixed_node_is_preserved_by_explicit_original_ranges(engine):
    from data_agent.agent.publication.contracts import encode,digest
    from tests.support.audit_return import HistoricalPublicationService as PublicationService
    from data_agent.agent.publication.runtime import snapshot_for_turn
    from tests.test_trusted_publication_runtime import request,draft
    from tests.support.audit_return import document,bind
    loop,_=engine;request(loop,'解释已有分析的边界，不计算新结果。',kind='knowledge')
    snapshot=snapshot_for_turn(loop);raw=json.loads(draft(snapshot))
    original=json.loads(FIXTURE.read_text('utf-8'))['complete_content'][1]['text']
    cut=original.index('首周累计下降');good=original[:cut];bad=original[cut:]
    # Complete old characters unchanged; this is component retention, not M02 replay.
    raw['sections'][0]['parts']=[{'kind':'text','purpose':'interpretation','text':original,
        'text_units':[{'start':0,'end':cut},{'start':cut,'end':len(original)}]}]
    seen=[]
    def auditor(q):
        seen.append(deepcopy(q));rows=[]
        for p in q['parts']:
            reject=p['kind']=='text' and p['text']==bad
            rows.append({'part_id':p['part_id'],'disposition':'reject' if reject else 'accept',
                'reason':'Known original scale error rejected; independent original ratio text retained.',
                'evidence_refs':p.get('support_refs') or p['requirement_ids']+p.get('claim_refs',[])})
        return bind(q,document(q,rows))
    a=PublicationService(snapshot,auditor=auditor).publish(encode(raw)).as_dict()
    assert len(seen)==1 and good.strip() in a['body'] and bad not in a['body']
    text=[t for t in a['render_trace'] if t['kind']=='text']
    assert [t['disposition'] for t in text]==['accepted','reject']
    offered = [p for p in seen[0]['parts'] if p['kind'] == 'text']
    assert [p['text'] for p in offered] == [good, bad]
    for part, trace, (start, end) in zip(offered, text, [(0, cut), (cut, len(original))]):
        source = part['text_origin']
        assert source['text'] == original and source['sha256'] == digest(original)
        assert trace['text_origin'] == {'parent_part_id': source['parent_part_id'],
            'parent_sha256': digest(original), 'start': start, 'end': end,
            'unit_sha256': digest(original[start:end])}
    assert a['body'][text[0]['start']:text[0]['end']] == text[0]['rendered_text'] == good
    assert text[1]['start'] is text[1]['end'] is text[1]['rendered_text'] is None
    assert raw['sections'][0]['parts'][0]['text']==original


def _observers():
    p=Path('artifacts/g3-completion-20261030-r1/m02-bounded-repair-20261103-r1/observers.py')
    spec=importlib.util.spec_from_file_location('m02_frozen_observers',p)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


@pytest.mark.parametrize('split',[False,True])
def test_original_once_review_sees_and_conditions_and_retained_units_do_not_bypass_it(engine,split):
    from data_agent.agent.publication.contracts import encode
    from tests.support.audit_return import HistoricalPublicationService as PublicationService
    from data_agent.agent.publication.runtime import snapshot_for_turn
    from tests.test_trusted_publication_runtime import request,draft
    from tests.support.audit_return import document,bind
    loop,_=engine;request(loop,'解释我给定的完整AND行动规则。',kind='knowledge')
    snapshot=snapshot_for_turn(loop);raw=json.loads(draft(snapshot))
    text='只有净贡献不低于基准且成本每单不高于本期才考虑试验，否则停止。'
    cut=text.index('且');part={'kind':'text','purpose':'conditional_action','text':text}
    if split:part['text_units']=[{'start':0,'end':cut},{'start':cut,'end':len(text)}]
    raw['sections'][0]['parts']=[part];calls=[]
    def audit(q):
        calls.append(q);decisions=[]
        for p in q['parts']:
            if p['kind']=='text' and split:assert p['text_origin']['text']==text
            decisions.append({'part_id':p['part_id'],'disposition':'reject' if split else 'accept',
                'reason':'Original same-review semantic oracle requires the complete AND premise and stop clause.',
                'evidence_refs':p.get('support_refs') or p['requirement_ids']+p.get('claim_refs',[])})
        return bind(q,document(q,decisions))
    a=PublicationService(snapshot,auditor=audit).publish(encode(raw)).as_dict()
    assert len(calls)==1
    if split:
        assert all(t['disposition']!='accepted' for t in a['render_trace'] if t['kind']=='text')
        assert all(r['status']!='answered' for r in a['requirement_outcomes'])
    else:assert text in a['body']


def test_new_read_only_observers_reach_all_old_families_and_scope_rows():
    o=_observers();base=Path('tmp/s5rf04')
    fixture=json.loads(FIXTURE.read_text('utf-8'))
    actual=json.loads((base/'sessions/932861c4e3d5/tool_outputs/result-81dc0929ef7c-c4cbc90102a8_detail.json').read_bytes())
    assert len(o.curve_numbers(fixture['CSV_text'],actual))==3
    for fault in ('last_family','wrong_value','nan'):
        broken=deepcopy(actual)
        if fault=='last_family':broken['fits'].pop()
        elif fault=='wrong_value':broken['scenarios'][-1]['value']+=1
        else:broken['scenarios'][-1]['value']=float('nan')
        with pytest.raises(AssertionError):o.curve_numbers(fixture['CSV_text'],broken)
    rows=[json.loads(line) for line in (base/'http-matrix.jsonl').read_text('utf-8').splitlines()]
    counts={f'M{i+1:02}':n for i,n in enumerate([4,1,2,2,6,5])}
    coverage=o.prompt_coverage(rows,counts)
    assert sum(len(c['prompt_ids']) for c in coverage.values())==20
    assert len(coverage['M03']['blocked_actions'])==3 and len(coverage['M06']['resumes'])==1
    dup=next(r for r in rows if r.get('scenario')=='M01' and type(r.get('turn')) is int and 'terminal' in r)
    with pytest.raises(AssertionError):o.prompt_coverage(rows+[deepcopy(dup)],counts)
    ledger=[json.loads(line) for line in (base/'provider-calls.jsonl').read_text('utf-8').splitlines()]
    assert o.closed_provider_calls(ledger)=={'started':90,'settled':90,'dispatched':90,'pending':[]}
    missing=[r for r in ledger if not (r.get('call_number')==90 and r['event'] in {'completed','stream_exhausted','failed','stream_failed'})]
    with pytest.raises(AssertionError):o.closed_provider_calls(missing)
    request=json.loads((base/'provider-requests/0087-request.json').read_text('utf-8'))
    system=next(m['content'] for m in request['messages'] if m.get('role')=='system')
    original_view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
    observed=o.product_slots(original_view)
    assert observed and len(observed)==len(original_view['product_slots'])
    snapshots=[r['session'] for r in rows if r.get('scenario')=='M06' and r.get('action')=='current_publication_snapshot']
    post_resume=next(v for v in snapshots if v['messages'][-1].get('is_confirmation_response')
                     or any(m.get('is_confirmation_response') for m in v['messages'])
                     and not any(m.get('request_id')=='msg_331db059fe514d37a4065abab25e23eb' for m in v['messages']))
    canonical=o.canonical_request(post_resume['messages'],'msg_3275d64c362a4b58a5726a76d720644c')
    assert '请评估促销净收益。' in canonical['content']
    slots={'product_0':{'included_by_default':False,'kind':'claim','ref':'actual'}}
    assert o.product_slots({'product_slots':slots})['product_0']['included_by_default'] is False
    messages=[{'role':'user','request_id':'msg_original','content':'原问'},
              {'role':'user','is_confirmation_response':True,'content':'fraction'}]
    assert o.canonical_request(messages,'msg_original')['content']=='原问'
    with pytest.raises(AssertionError):o.canonical_request(messages,'foreign')


@pytest.mark.parametrize('confirmed',[False,True])
def test_m02_normal_http_keeps_complete_products_ratio_conditions_and_cold_export(engine,confirmed):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_shared_contract_normal_chains import _app,_events,_cold_refresh_export
    from tests.test_web_upload_binding import _upload
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    _,cfg=engine;name='bounded_retention'
    parent=GOOD_RATIO+'\n'+BAD_PP
    content=[{'purpose':'interpretation','text':parent,'text_units':[
        {'start':0,'end':len(GOOD_RATIO)},{'start':len(GOOD_RATIO)+1,'end':len(parent)}]},
        {'purpose':'conditional_action','text':BAD_GATE},
        {'purpose':'conditional_action','text':ADVICE}]
    if not confirmed:content.append({'purpose':'limitation','text':BAD_SCALE})
    args={'name':name,'x_col':'day','y_col':'retention','zero_values':'keep','scenario_points':[30],
          'value_scale':'fraction'}
    prep=[]
    if confirmed:prep=[('ask_user_question',{'question':'请确认留存序列尺度',
        'measurement_mapping':{'exact_span':'留存序列','dataset':name,'column':'retention',
                               'x_column':'day','x_start':1,'x_end':7}})]
    main=_NativeProductModel('',name,'curve_fitting',args,[],preparatory_calls=prep,
        terminal_content=content,product_filters=[{'kind':'claim','tool':'curve_fitting','product_kind':k}
                                                for k in ('series','fit','scenario')])
    class Reviewer(_NativeProductModel):
        def review_publication_part(self,q,p,d):
            if p['kind']!='text' or p['text']==ADVICE:return d
            if p['text']==BAD_SCALE:return dict(d,professional_checks=[])
            series,=[c for c in q['claims'] if c['target'].get('tool')=='curve_fitting'
                     and c['target'].get('business_product',{}).get('kind')=='series'
                     and isinstance(c['value'],list)]
            if p['text']==BAD_GATE:
                check={'kind':'action_threshold','quantity':{'tokens':['n0','n1']},
                    'basis':{'kind':'unsupported'},'asserted_as':'applicable_rule'}
                return dict(d,professional_checks=[check])
            from tests.support.review_contract_author import selected_reference
            first=selected_reference(q,p,series['id'],[0,'y'])
            last=selected_reference(q,p,series['id'],[6,'y'])
            # The authored decline magnitude is last-to-first, not an automatic
            # sign repair. Token n2 is explicitly the displayed ratio/decline.
            op='ratio' if p['text']==GOOD_RATIO else 'percentage_point_change'
            return dict(d,professional_checks=[],quantity_bindings=[{'token':'n2','run':{
                'expression':{'op':op,'inputs':[{'ref':last},{'ref':first}]}}}])
        def review_request_obligations(self,q,p,d):
            bad={t['part_id'] for t in q['parts'] if t.get('text') in {BAD_GATE,BAD_SCALE}
                 or not confirmed and t.get('text')==BAD_PP}
            d['evidence_refs']=[r for r in d['evidence_refs'] if r not in bad]
            for check in d['obligation_checks']:check['support_refs']=[r for r in check['support_refs'] if r not in bad]
            return d
    reviewer=Reviewer('',name,'curve_fitting',args,[])
    app,manager=_app(main,reviewer);sid='m02_bounded_'+str(confirmed)
    fixture=json.loads(FIXTURE.read_text('utf-8'))
    with app.test_client() as http:
        main.ticket=_upload(http,name+'.csv',fixture['CSV_text'].encode())
        original='报告留存序列D1至D7原值、全部三个模型族参数/R²和未验证D30情景敏感性，保留合法比率和有条件验证建议。'
        if confirmed:original+='请先让我确认尺度。'
        events=_events(http.post('/api/chat',json={'session_id':sid,'uploads':[main.ticket],'message':original}))
        if confirmed:
            view=http.get('/api/sessions/'+sid).get_json();active=view['active_confirmation']
            assert active and any(o['value']=='fraction' for o in active['options'])
            events=_events(http.post('/api/chat/resume',json={'session_id':sid,
                'confirmation_id':active['confirmation_id'],'expected_version':active['version'],
                'idempotency_key':'actual_scale_once','user_response':'fraction'}))
        assert [v['status'] for k,v in events if k=='turn_end']==['completed']
        assert not [v for k,v in events if k=='error']
        saved=[m for m in load_session(sid)['messages'] if m.get('answer_ref')][-1]
        answer=read_answer(sid,saved['answer_ref'])
        assert GOOD_RATIO in answer['body'] and ADVICE in answer['body'] and BAD_GATE not in answer['body']
        assert (BAD_PP in answer['body']) is confirmed
        assert all(r['status']=='answered' for r in answer['requirement_outcomes'])
        claims={c['id']:c for c in answer['source_snapshot']['claims']}
        published=[claims[t['ref']] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted']
        groups={c['target']['business_product']['kind']:c for c in published if c['target']['tool']=='curve_fitting'}
        assert {'series','fit','scenario'}<=set(groups)
        assert [r['y'] for r in groups['series']['value']]==VALUES
        assert {r['family'] for r in groups['fit']['value']}=={'exponential','logarithmic','power'}
        assert {r['family'] for r in groups['scenario']['value']}=={'exponential','logarithmic','power'}
        assert all(r['status']=='unvalidated' and r['validation']=='none' for r in groups['scenario']['value'])
        if confirmed:assert groups['series']['target']['curve_scale_binding']['confirmations'][0]['response']=='fraction'
        else:
            assert BAD_SCALE not in answer['body']
            bad_scale_parts=[t for t in answer['render_trace'] if t['kind']=='text' and t.get('purpose')=='limitation']
            assert bad_scale_parts and all(t['disposition']!='accepted' for t in bad_scale_parts)
            assert any(i['code']=='audit_numeric_coverage' for i in answer['issues'])
            assert groups['series']['unit'] is None and 'curve_scale_binding' not in groups['series']['target']
            assert '按参数假设的呈现示例' in answer['body']
            assert http.get('/api/sessions/'+sid).get_json()['active_confirmation'] is None
        assert len(reviewer.authorization_requests)==len(reviewer.audit_requests)==1
        assert not main.authorization_requests and not main.audit_requests
    _cold_refresh_export(cfg,sid,saved,answer)
