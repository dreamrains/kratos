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
from decimal import Decimal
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
def test_m02_normal_http_keeps_complete_products_ratio_conditions_and_cold_answer(http_engine, tmp_path, confirmed):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_shared_contract_normal_chains import _app,_events,_cold_refresh_answer
    from tests.test_web_upload_binding import _upload
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    _,cfg=http_engine;name='bounded_retention'
    args={'name':name,'x_col':'day','y_col':'retention','zero_values':'keep','scenario_points':[30],
          'value_scale':'fraction'}
    prep=[]
    if confirmed:prep=[('ask_user_question',{'question':'请确认留存序列尺度',
        'measurement_mapping':{'exact_span':'留存序列','dataset':name,'column':'retention',
                               'x_column':'day','x_start':1,'x_end':7}})]
    class Main(_NativeProductModel):
        def chat(self, messages, system='', **kwargs):
            response = super().chat(messages, system=system, **kwargs)
            if response.tool_calls or '</accepted_answer_contract>\n' not in system:
                return response
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            refs = _current_answer_references(view)
            points = {}
            for index, value in ((0, .55), (6, .10)):
                key, = [k for k, row in refs.items() if row.get('kind') == 'quantity'
                        and row.get('path') == [index, 'y'] and row.get('value') == value]
                points[index] = key
            assert refs[points[0]]['claim_id'] == refs[points[6]]['claim_id']
            from tests.support.markdown_emitter import markdown_from_typed
            product_text = response.text
            operations = [('端点原值比', 'ratio', [points[6], points[0]])]
            if confirmed:
                operations.append(('已确认尺度的降幅', 'percentage_point_change', [points[6], points[0]]))
            proofs = [{'runs': [{'text': label + '：'}, {'expression': {'op': op, 'inputs': operands}}]}
                      for label, op, operands in operations]
            response.text = markdown_from_typed({'content': proofs}) + '\n\n' + product_text
            self.original_terminal = response.text
            return response

    # Separate ordinary Markdown paragraphs let the single review retain or
    # withhold each assertion against the same actual curve and source scale.
    content = [{'text': text} for text in [GOOD_RATIO, BAD_PP, BAD_GATE, ADVICE]]
    if not confirmed:
        content.append({'text': BAD_SCALE})
    main = Main('', name, 'curve_fitting', args, [], preparatory_calls=prep, terminal_content=content,
                product_filters=[{'kind':'claim','tool':'curve_fitting','product_kind':kind}
                                 for kind in ('series','fit','scenario')])

    class Reviewer(_NativeProductModel):
        def review_live(self, view):
            from data_agent.llm.client import Response
            self.audit_requests.append(deepcopy(view))
            (tmp_path / 'review-input.json').write_text(json.dumps(view, ensure_ascii=False), 'utf-8')
            series, = [c for c in view['claims'] if c['label'] == 'curve_fitting：points']
            assert [point['y'] for point in series['value']] == VALUES
            ratio = Decimal('0.10') / Decimal('0.55')
            decisions = {}
            for slot, part in view['parts'].items():
                keep = True
                if part['kind'] == 'request':
                    assert part['text'] == original
                elif part['kind'] == 'text':
                    prose = part['text']
                    keep = prose == GOOD_RATIO or prose == ADVICE or confirmed and prose == BAD_PP
                    if prose.startswith(('端点原值比', '已确认尺度的降幅')):
                        observed, = part['retained_bindings'].values()
                        keep = Decimal(observed) == (ratio if prose.startswith('端点原值比') else 45)
                    elif prose not in {GOOD_RATIO, BAD_PP, BAD_GATE, BAD_SCALE, ADVICE}:
                        raise AssertionError(prose)
                decisions[slot] = {'disposition': 'accept' if keep else 'gap',
                                   'reason': '按原七个观测、来源尺度和未验证情景分别核算。'}
            response = {'command': 'submit_review', 'decisions': decisions}
            (tmp_path / 'review-response.json').write_text(json.dumps(response, ensure_ascii=False), 'utf-8')
            return Response(text=json.dumps(response, ensure_ascii=False))
    reviewer = Reviewer('', name, 'curve_fitting', args, [])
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
        assert len(reviewer.audit_requests) == 1
        assert BAD_GATE in main.original_terminal and (BAD_SCALE in main.original_terminal) is not confirmed
        assert '端点原值比' in answer['body'] and ('已确认尺度的降幅' in answer['body']) is confirmed
        if confirmed:
            assert '已确认尺度的降幅：45' in answer['body']
        claims={c['id']:c for c in answer['source_snapshot']['claims']}
        published=[claims[t['ref']] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted']
        groups={c['target']['business_product']['kind']:c for c in published if c['target']['tool']=='curve_fitting'}
        assert {'series','fit','scenario'}<=set(groups)
        assert [r['y'] for r in groups['series']['value']]==VALUES
        declarations = {}
        series_id = groups['series']['id']
        for part in answer['render_trace']:
            for binding in part.get('host_bindings', ()):
                proof = binding['proof']
                if proof.get('authority') != 'declared_arithmetic_only':
                    continue
                declarations[proof['declared_expression']['op']] = binding['literal']
                assert part['mechanical_sources']['claims'] == [series_id]
                assert [(row['claim_id'], row['value_path'], row['value']) for row in proof['bindings']] == [
                    (series_id, [6, 'y'], VALUES[6]), (series_id, [0, 'y'], VALUES[0])]
        ratio = Decimal('0.10') / Decimal('0.55')
        assert Decimal(declarations.pop('ratio')) == ratio
        assert declarations == ({'percentage_point_change': '45'} if confirmed else {})
        assert {r['family'] for r in groups['fit']['value']}=={'exponential','logarithmic','power'}
        assert {r['family'] for r in groups['scenario']['value']}=={'exponential','logarithmic','power'}
        assert all(r['status']=='unvalidated' and r['validation']=='none' for r in groups['scenario']['value'])
        from data_agent.agent.context import use_agent_context
        from data_agent.agent.publication.facts import load_receipt_result
        loop = manager.get(sid)
        basis, = {c['basis_refs'][0]['receipt_id'] for c in groups.values()}
        with use_agent_context(loop.context):
            _, _, measured, _ = load_receipt_result(session_id=sid, receipt_id=basis)
        checks = _observers().curve_numbers(fixture['CSV_text'], measured)
        assert len(checks) == 3
        assert groups['fit']['value'] == measured['fits'] and groups['scenario']['value'] == measured['scenarios']
        if confirmed:assert groups['series']['target']['curve_scale_binding']['confirmations'][0]['response']=='fraction'
        else:
            assert BAD_SCALE not in answer['body']
            wire = reviewer.audit_requests[0]
            scale, = [slot for slot, part in wire['parts'].items() if part.get('text') == BAD_SCALE]
            decisions = json.loads((tmp_path / 'review-response.json').read_text('utf-8'))['decisions']
            assert decisions[scale]['disposition'] == 'gap'
            assert groups['series']['unit'] is None and 'curve_scale_binding' not in groups['series']['target']
            assert '按参数假设的呈现示例' in answer['body']
            assert http.get('/api/sessions/'+sid).get_json()['active_confirmation'] is None
    _cold_refresh_answer(cfg,sid,saved,answer)
