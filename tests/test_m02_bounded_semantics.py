from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import expand_answer_references as _current_answer_references
from tests.support.component_drafts import component_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""Bounded host/observer qualifications, never a real-model semantic PASS.

v6 migration (P4): the v7 curve_quantity professional channel retired -
its exact-operations matrix and near-miss guards stay covered on the
kept expression owner (tests/test_bounded_answer_expressions.py) and on
the migrated inline percentage-point witness; sealed originals remain
readable. The two publication tests consume the live service with
per-segment verdicts; text_units splitting is host-side.
"""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine


FIXTURE=Path('tests/fixtures/m02-bounded-20261103/original.json')
VALUES=[.55,.42,.31,.24,.18,.13,.10]
GOOD_RATIO='D7/D1约为18.2%，这是同一变量的无量纲比率。'
BAD_PP='D7比D1降低45个百分点。'
BAD_GATE='累积至少1–2个成熟cohort后才能评估。'
BAD_SCALE='retention 单位未声明，0.55=55% 为按值读取。'
ADVICE='若需要检验D30，应收集同口径实际观测并做留出验证；未验证前不用于预测承诺。'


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


def test_sealed_m02_mixed_node_bytes_remain_readable():
    """The sealed complete-content node stays byte-exact history.

    Live note: the node is dense with unbound numbers and its snapshot has
    no published products, so it cannot ride a v6 accept (any unbound
    number forces fix/gap). Host-side unit splitting with per-segment
    verdicts and origin identity is witnessed in test_single_review_v8's
    publisher test; re-publishing this exact historical prose belongs to
    the N2 original-question adjudication, not a unit witness.
    """
    original = json.loads(FIXTURE.read_text('utf-8'))['complete_content'][1]['text']
    cut = original.index('首周累计下降')
    assert len(original) == 245 and 'D7/D1' in original[:cut]
    assert original[cut:].startswith('首周累计下降 45 个百分点')


def _observers():
    p=Path('artifacts/g3-completion-20261030-r1/m02-bounded-repair-20261103-r1/observers.py')
    spec=importlib.util.spec_from_file_location('m02_frozen_observers',p)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


@pytest.mark.parametrize('split',[False,True])
def test_original_once_review_sees_and_conditions_and_retained_units_do_not_bypass_it(engine,split):
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.service import PublicationService
    from tests.test_trusted_publication_runtime import request,draft
    from tests.support.audit_return import document,bind
    loop,_=engine;request(loop,'解释我给定的完整AND行动规则。',kind='knowledge')
    snapshot=component_snapshot(loop);raw=json.loads(draft(snapshot))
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
    a=compose_component(PublicationService(snapshot,auditor=audit), sections=_component_json.loads(encode(raw)).get('sections', [])).as_dict()
    assert len(calls)==1
    if split:
        assert all(t['disposition']!='accepted' for t in a['render_trace'] if t['kind']=='text')
        assert all(r['status']!='answered' for r in a['requirement_outcomes'])
    else:assert text in a['body']


def test_new_read_only_observers_reach_all_old_families_and_scope_rows():
    o=_observers();base=Path('artifacts/n2c-s4-20261122-r01/deferred-originals/m02-run')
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
    assert observed and len(observed)==len(model_product_slots(original_view))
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
def test_m02_normal_http_keeps_complete_products_ratio_conditions_and_cold_answer(http_engine,confirmed):
    _m02_normal_http(http_engine, confirmed)


def _m02_normal_http(engine, confirmed):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_shared_contract_normal_chains import _app,_events,_cold_refresh_answer
    from tests.test_web_upload_binding import _upload
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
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
    repaired_gate='只有成熟cohort之后才能评估。'
    repaired_scale='原始尺度未知，因此按值读取即可认定源尺度。'
    class Main(_NativeProductModel):
        def chat(self, messages, system='', **kwargs):
            definitions=[t.get('function',t) for t in kwargs.get('tools',[])]
            repair=next((t['parameters']['properties']['repair_of']['const'] for t in definitions
                         if 'repair_of' in t.get('parameters',{}).get('properties',{})),None)
            if repair is not None:
                from data_agent.llm.client import Response,ToolCall
                feedback=json.loads(messages[-1]['content'])['repair']
                self.repairs.append(deepcopy(feedback))
                replacements=[]
                for row in feedback['parts']:
                    pid=row['part_id']
                    if pid=='content:0':
                        assert not confirmed and row['submitted_part']['text']==parent
                        replacement=deepcopy(self.good_ratio)
                    elif pid=='content:1':
                        assert row['submitted_part']['text']==BAD_GATE
                        replacement={'purpose':'conditional_action','text':repaired_gate}
                    else:
                        assert pid=='content:3' and not confirmed and row['submitted_part']['text']==BAD_SCALE
                        replacement={'purpose':'limitation','text':repaired_scale}
                    replacements.append({'part_id':pid,'content':replacement})
                return Response(tool_calls=[ToolCall('m02_only_bad_parts','submit_answer',
                    {'repair_of':repair,'replacements':replacements})])
            response = super().chat(messages, system=system, **kwargs)
            if response.tool_calls and response.tool_calls[0].name == 'submit_answer':
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                refs = _current_answer_references(view)
                first, = [key for key, row in refs.items()
                          if row.get('kind') == 'quantity' and row.get('path') == [0, 'y']]
                last, = [key for key, row in refs.items()
                         if row.get('kind') == 'quantity' and row.get('path') == [6, 'y']]
                assert refs[first]['value'] == .55 and refs[last]['value'] == .10
                assert refs[first]['claim_id'] == refs[last]['claim_id']
                part = response.tool_calls[0].arguments['content'][0]
                if confirmed:
                    part.pop('text')
                    part['runs'] = [{'text':'D7/D1约为'},
                        {'expression':{'op':'ratio','inputs':[{'ref':last},{'ref':first}]},
                         'display':{'style':'percent','decimals':1}},
                        {'text':'，这是同一变量的无量纲比率。\nD7比D1降低'},
                        {'expression':{'op':'percentage_point_change','inputs':[{'ref':last},{'ref':first}]},
                         'display':{'style':'percentage_points','decimals':0}}, {'text':'。'}]
                else:
                    start = GOOD_RATIO.index('18.2%')
                    part['literal_references'] = [{'start':start,'end':start+len('18.2%'),
                        'value':{'expression':{'op':'ratio','inputs':[{'ref':last},{'ref':first}]}}}]
                    self.good_ratio={'purpose':'interpretation','text':GOOD_RATIO,
                                     'literal_references':deepcopy(part['literal_references'])}
                self.original_terminal=deepcopy(response.tool_calls[0].arguments)
            return response
    main=Main('',name,'curve_fitting',args,[],preparatory_calls=prep,
        terminal_content=content,product_filters=[{'kind':'claim','tool':'curve_fitting','product_kind':k}
                                                for k in ('series','fit','scenario')], authorization_permissions=('load_data','start_analysis','ask_user_question','curve_fitting'))
    main.repairs=[]
    class Reviewer(_NativeProductModel):
        def review_live(self, view):
            self.validate_review_input(view)
            from data_agent.llm.client import Response
            from data_agent.agent.publication.contracts import encode
            self.audit_requests.append(deepcopy(view))
            decisions={}
            for slot, part in view['parts'].items():
                if part['kind'] in {'request', 'constraint'}:
                    if part['kind'] == 'request':
                        assert part['text'] == original and part['segments']
                    decisions[slot] = {'disposition':'accept', 'reason':'固定原问核全部合法保留正文、原值和三模型族实际产品；不靠purpose/D词表。'}
                    continue
                assert part['kind'] == 'text'
                prose=part['text']
                assert prose in {GOOD_RATIO,BAD_PP,repaired_gate,repaired_scale,ADVICE}
                keep=prose in {GOOD_RATIO,ADVICE} or confirmed and prose == BAD_PP
                if prose in {GOOD_RATIO,BAD_PP} and keep:
                    expected='18.2%' if prose == GOOD_RATIO else '45个百分点'
                    assert expected in part['retained_bindings'].values()
                    series, = [c for c in view['claims'] if c['id'] in part['sources']
                               and isinstance(c['value'],list) and c['value']
                               and isinstance(c['value'][0],dict) and 'y' in c['value'][0]]
                    assert [point['y'] for point in series['value']] == VALUES
                decisions[slot]={'disposition':'accept' if keep else 'gap',
                    'reason':'保留真实无量纲比率、已确认尺度的下降与条件验证；不授予未知尺度或虚构成熟门槛。'}
            return Response(text=encode({'command':'submit_review','decisions':decisions}))
    reviewer=Reviewer('',name,'curve_fitting',args,[], authorization_permissions=('load_data','start_analysis','ask_user_question','curve_fitting'))
    reviewer.review_texts.update({GOOD_RATIO,BAD_PP,repaired_gate,repaired_scale,ADVICE})
    app,manager=_app(main,reviewer);sid='m02_bounded_'+str(confirmed)
    fixture=json.loads(FIXTURE.read_text('utf-8'))
    with app.test_client() as http:
        main.ticket=_upload(http,name+'.csv',fixture['CSV_text'].encode())
        original='报告留存序列D1至D7原值、全部三个模型族参数/R²和未验证D30情景敏感性，保留合法比率和有条件验证建议。'
        if confirmed:original+='请先让我确认尺度。'
        reviewer.review_originals.add(original)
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
        assert len(main.repairs)==1
        submitted=[row['submitted_part']['text'] for row in main.repairs[0]['parts']]
        assert BAD_GATE in submitted and (BAD_SCALE in submitted) is not confirmed
        assert (parent in submitted) is not confirmed
        assert main.original_terminal['content'][1]['text']==BAD_GATE
        # Retired post-review numeric-phase expectation moved, with all three
        # original stimuli, to the actual numeric/composition owner witness.
        assert all(i['code'] in {'unbound_text_quantity'} for i in main.repairs[0]['parts'][0]['errors'])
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
            assert groups['series']['unit'] is None and 'curve_scale_binding' not in groups['series']['target']
            assert '按参数假设的呈现示例' in answer['body']
            assert http.get('/api/sessions/'+sid).get_json()['active_confirmation'] is None
        assert len(reviewer.authorization_requests)==len(reviewer.audit_requests)==1
        assert not main.authorization_requests and not main.audit_requests
    _cold_refresh_answer(cfg,sid,saved,answer)
