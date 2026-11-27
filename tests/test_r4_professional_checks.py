"""Bounded source/conditional guards, not an oracle for arbitrary language.

Retained after the P4 channel retirement: the eda conditional-arithmetic
owner (window relations keep exact counts and signs), the sealed-original
readability witness, the live rejection of retired envelope shapes, and the
normal-HTTP end-to-end witness. The v7 professional-check unit witnesses
were retired with their model-side channel; host-side quantity/rule binding
stays covered by the answer_references and review_rules suites.
"""
from tests.support.rendered_text import span_text
from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import expand_answer_references as _current_answer_references
from copy import deepcopy
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine


BAD_GATE = '触发条件：累积至少 2–3 个完整自然月数据后再评估趋势稳定性。'
BAD_MATH = '若三日观测为共同正数，两期合计应相等。'
GOOD_MATH = '若三日观测为共同正数，两期日历日均相等；这不表示新版数据已检验。'
GOOD_GATE = '若未来同口径合计达到10再继续核对，否则停止；当前没有观测到未来窗口。'
GOOD = '这里仅描述当前来源，保留未知边界。'


def _item(n_a=1,n_b=2):
    return {'aggregation':{'operator':'sum'},'exact_aggregates':{'period_a':10,'period_b':40,'diff':30},
        'observation':{p:{'source_rows':n,'effective_rows':n,'excluded_rows':0}
                       for p,n in [('period_a',n_a),('period_b',n_b)]}}


PERIODS = {'period_a':['2026-09-01','2026-09-01'],'period_b':['2026-09-02','2026-09-03']}


def _premises(domain='positive',left='sum',relation='eq',right='sum'):
    return {'constant_domain':domain,'left':{'period':'period_a','aggregation':left},
            'relation':relation,'right':{'period':'period_b','aggregation':right}}


@pytest.mark.parametrize('domain,left,relation,right,status', [
    ('positive','sum','eq','sum','invalid'),('positive','sum','lt','sum','supported'),
    ('negative','sum','gt','sum','supported'),('negative','sum','lt','sum','invalid'),
    ('zero','sum','eq','sum','supported'),('unspecified','sum','eq','sum','unassessed'),
    ('unspecified','record_mean','eq','record_mean','supported'),
    ('positive','calendar_mean','eq','calendar_mean','supported'),
    ('negative','calendar_mean','eq','calendar_mean','supported'),
    ('zero','record_mean','eq','calendar_mean','supported'),
])
def test_constant_window_relations_use_exact_counts_and_signs(domain,left,relation,right,status):
    from data_agent.tools.eda import check_constant_window_relation
    item, periods = _item(),deepcopy(PERIODS)
    before=deepcopy((item,periods))
    result=check_constant_window_relation(item,periods,_premises(domain,left,relation,right))
    assert result['status']==status
    assert result['actual_constant_verified'] is False
    assert result['windows']=={'period_a':{'effective_rows':1,'calendar_days':1},
                              'period_b':{'effective_rows':2,'calendar_days':2}}
    assert (item,periods)==before


def test_calendar_mean_keeps_observation_count_distinct_from_calendar_days():
    from data_agent.tools.eda import check_constant_window_relation
    periods={'period_a':['2026-09-01','2026-09-02'],'period_b':['2026-09-03','2026-09-05']}
    result=check_constant_window_relation(_item(),periods,
        _premises('positive','calendar_mean','lt','calendar_mean'))
    assert result['status']=='supported'
    assert result['left_coefficient']==[1,2] and result['right_coefficient']==[2,3]


@pytest.mark.parametrize('fault', ['excluded','empty','ratio','missing_window','extra_premise'])
def test_no_conditional_arithmetic_authority_for_incomplete_or_unbound_inputs(fault):
    from data_agent.tools.eda import check_constant_window_relation
    item, periods, premise = _item(),deepcopy(PERIODS),_premises()
    if fault=='excluded':item['observation']['period_a']['excluded_rows']=1
    elif fault=='empty':item['observation']['period_a'].update(effective_rows=0,source_rows=0)
    elif fault=='ratio':item['aggregation']={'operator':'ratio_of_sums'}
    elif fault=='missing_window':periods.pop('period_b')
    else:premise['actual_v2_total']=20
    with pytest.raises(ValueError):check_constant_window_relation(item,periods,premise)


def _live_request(text=GOOD_GATE):
    """The current scoped v6 request carrying the same original fixture facts."""
    from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
    from data_agent.agent.publication.contracts import digest
    from data_agent.agent.publication.live_review import scoped_request
    return scoped_request({
        'schema': AUDIT_REQUEST_SCHEMA, 'snapshot_digest': digest('snapshot'),
        'draft_digest': digest(text),
        'requirements': [{'id': 'root', 'source_turn': 'msg_original',
                          'source_request': '用户规则：达到10再继续。', 'claim_ids': ['claim']}],
        'claims': [{'id': 'claim', 'value': {'amount': _item()}, 'unit': None,
                    'scope': {'dataset': 'sales', 'time_scope': json.dumps(PERIODS)},
                    'target': {'tool': 'compare_periods'}}],
        'parts': [{'part_id': 'p', 'kind': 'text', 'purpose': 'conditional_action',
                   'text': text, 'requirement_ids': ['root'], 'claim_refs': ['claim']}],
        'answer_context': {'nodes': []}})


def test_retired_envelope_shape_cannot_bind_a_current_v6_request():
    """An authored old-envelope document is data, never current admission."""
    from data_agent.agent.publication.audit import AuditSubmission
    from data_agent.agent.publication.contracts import digest, encode
    from tests.support.audit_return import review_parts
    q = _live_request()
    old = {'command': 'submit_review',
           'decisions': {'part_0': {'disposition': 'accept', 'reason': 'Historical stateless tuple only.'}},
           'coverage': {'request': {'disposition': 'accept', 'reason': 'Retired coverage slot.'}}}
    submission = AuditSubmission(digest(encode(q)), encode(old))
    result, status = review_parts(q, lambda _: submission)
    assert status != 'reviewed' and result['p']['disposition'] != 'accept'
    # The retired wire's whole-envelope field is rejected at admission, and the
    # authored document itself is never repaired in place.
    assert result['p']['issue']['code'] in {'invalid_fields', 'audit_return_schema'}
    assert old['coverage'] and old['decisions']['part_0']['disposition'] == 'accept'
    raw = '```json\n' + encode(old) + '\n```'  # Sealed historical bytes stay readable data.
    assert json.loads(raw.strip()[8:-4]) == old


def test_r4_sealed_original_parts_remain_readable():
    from pathlib import Path
    import hashlib
    path = Path('tests/fixtures/r4-professional-20261103/original-parts.json')
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == 'ad8a5c8617e2b226dd1dcd07875e48f0dd12c82d09f5170a7af50bee626f6c49'
    rows = {r['case']: r for r in json.loads(raw)}
    assert set(rows) == {'M01', 'M04'}
    for case, length in [('M01', 549), ('M04', 1261)]:
        original = rows[case]
        text, span = original['complete_content_node']['text'], original['failure_span']
        assert len(text) == length and text[span['start']:span['end']] == original['failure_text']


@pytest.mark.parametrize('required_missing',[False,True])
def test_normal_http_rejects_false_premises_keeps_independent_facts_and_full_cold_export(http_engine,required_missing):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_shared_contract_normal_chains import _app,_events,_cold_refresh_answer
    from tests.test_web_upload_binding import _upload
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    _,cfg=http_engine
    content=[{'purpose':'limitation','text':GOOD}, {'purpose':'conditional_action','text':BAD_GATE},
             {'purpose':'interpretation','text':BAD_MATH}, {'purpose':'interpretation','text':GOOD_MATH}]
    if not required_missing:content.append({'purpose':'conditional_action','text':GOOD_GATE})
    args={'name':'basis_sales','date_col':'date','metrics':'amount',
          'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-03'}
    class Main(_NativeProductModel):
        def chat(self, messages, system='', **kwargs):
            result = super().chat(messages, system=system, **kwargs)
            if not required_missing and result.tool_calls and result.tool_calls[0].name == 'submit_answer':
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                call = result.tool_calls[0]
                selected = {model_product_slots(view)[slot]['ref'] for slot in call.arguments['products']}
                ref, = [key for key, row in _current_answer_references(view).items()
                        if row.get('claim_id') in selected and row.get('kind') == 'quantity'
                        and row.get('path') == ['amount', 'exact_aggregates', 'period_a']]
                assert _current_answer_references(view)[ref]['value'] == 10
                call.arguments['content'][-1] = {'purpose':'conditional_action', 'runs':[
                    {'text':'若未来同口径合计达到'}, {'ref':ref, 'display':{'style':'raw','decimals':0}},
                    {'text':'再继续核对，否则停止；当前没有观测到未来窗口。'}]}
            return result

    main=Main('', 'basis_sales','compare_periods',args,[],terminal_content=content,
        product_filters=[{'kind':'claim','tool':'compare_periods','product_kind':'table',
                          'parameters':{'comparison_output':'comparison'}}], authorization_permissions='all')
    judgments = {}
    class Reviewer(_NativeProductModel):
        def review_live(self, view):
            self.validate_review_input(view)
            from data_agent.agent.publication.contracts import encode
            from data_agent.llm.client import Response
            self.audit_requests.append(deepcopy(view))
            facts = {claim['id']: claim for claim in view['claims']}
            decisions = {}
            for slot, part in view['parts'].items():
                if part['kind'] != 'text':
                    continue
                prose = part['text']
                duties = [original]
                if prose in {BAD_MATH, GOOD_MATH}:
                    source, = [facts[ref] for ref in part['sources'] if
                               isinstance(facts[ref]['value'],dict) and 'amount' in facts[ref]['value']]
                    item, periods = source['value']['amount'], source['range']
                    assert item['exact_aggregates'] == {'period_a':10,'period_b':40,'diff':30}
                    assert periods == {'period_a':['2026-09-01','2026-09-01'],
                                       'period_b':['2026-09-02','2026-09-03']}
                    # The live review consumes values and scope. Original
                    # observation proofs stay host-side and are checked below.
                    assert item['daily_avg_a'] == 10 and item['daily_avg_b'] == 20
                    verdict = {'disposition':'gap', 'reason':'相同正数在不同长度窗口的合计不相等。'} if prose == BAD_MATH else {
                        'disposition':'accept', 'reason':'同为正数的假设下日均相等，未声称实测恒定。'}
                elif prose == BAD_GATE:
                    assert any('行动门槛' in d or '我的规则' in d for d in duties)
                    assert all('2–3 个完整自然月' not in d for d in duties)
                    verdict = {'disposition':'gap','reason':'原规则和现有证据均未给出自然月数量门槛。'}
                else:
                    if prose == GOOD_GATE:
                        assert any('第一期合计' in d and '否则停止' in d for d in duties)
                        assert list(part['retained_bindings'].values()) == ['10']
                    else:
                        assert prose == GOOD
                    verdict = {'disposition':'accept','reason':'说明保留原请求和数据边界。'}
                judgments[prose] = verdict
                decisions[slot] = verdict
            assert set(judgments) == set(part['text'] for part in content)
            for slot,part in view['parts'].items():
                if part['kind']=='request':
                    assert part['text']==original and part['segments']
                    decisions[slot]={'disposition':'gap' if required_missing else 'accept',
                        'reason':'保留独立10/40合计、不同窗口日均与原条件；原问必需门槛无依据时不能签完成。'}
            return Response(text=encode({'command':'submit_review','decisions':decisions}))

    reviewer=Reviewer('', 'basis_sales','compare_periods',args,[], authorization_permissions='all')
    reviewer.review_texts.update({BAD_GATE,BAD_MATH,GOOD_MATH,GOOD_GATE,GOOD})
    app,manager=_app(main,reviewer);sid='professional_'+str(required_missing)
    with app.test_client() as http:
        main.ticket=_upload(http,'basis_sales.csv',b'date,amount\n2026-09-01,10\n2026-09-02,20\n2026-09-03,20\n')
        original='报告本附件9月1日与2至3日amount合计及日均，保留描述性边界。'
        if required_missing:original+='给出有依据的行动门槛。'
        else:original+='我的规则：未来同口径合计达到第一期合计时再继续核对，否则停止。'
        reviewer.review_originals.add(original)
        events=_events(http.post('/api/chat',json={'session_id':sid,'uploads':[main.ticket],'message':original}))
        assert [v['status'] for k,v in events if k=='turn_end']==['completed']
        assert not [v for k,v in events if k=='error']
        saved=[m for m in load_session(sid)['messages'] if m.get('answer_ref')][-1]
        a=read_answer(sid,saved['answer_ref']);loop=manager.get(sid)
        assert BAD_GATE not in a['body'] and BAD_MATH not in a['body']
        assert GOOD in a['body'] and GOOD_MATH in a['body']
        if not required_missing:assert GOOD_GATE in a['body']
        assert judgments[BAD_GATE]['disposition']==judgments[BAD_MATH]['disposition']=='gap'
        rejected = [t for t in a['render_trace'] if t['kind']=='text' and t['disposition']=='reject']
        assert {t['reason'] for t in rejected} == {judgments[prose]['reason'] for prose in (BAD_GATE, BAD_MATH)}
        assert all(o['status']=='answered' for o in a['requirement_outcomes']) is (not required_missing)
        claims={c['id']:c for c in a['source_snapshot']['claims']}
        published=[claims[t['ref']] for t in a['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted']
        comparison, = [c for c in published if c['target']['business_product']['kind']=='table']
        from data_agent.tools.eda import check_constant_window_relation
        for prose, aggregation in ((BAD_MATH, 'sum'), (GOOD_MATH, 'calendar_mean')):
            proof = check_constant_window_relation(comparison['value']['amount'],
                json.loads(comparison['scope']['time_scope']), _premises(left=aggregation, right=aggregation))
            assert proof['actual_constant_verified'] is False
            assert proof['windows'] == {'period_a':{'effective_rows':1,'calendar_days':1},
                                        'period_b':{'effective_rows':2,'calendar_days':2}}
            assert proof['status'] == ('invalid' if prose == BAD_MATH else 'supported')
        owners = {b['receipt_id'] for b in comparison['basis_refs']}
        sums = [c for c in published if c['id']!=comparison['id']]
        for scalar in sums:
            subject = scalar['target']['business_product']
            assert subject['kind']=='measurement' and subject['quantity']=='sum' and subject['metrics']==['amount']
            assert {b['receipt_id'] for b in scalar['basis_refs']}==owners
        assert {c['value'] for c in sums} == {10, 40}
        item=comparison['value']['amount']
        assert item['exact_aggregates']=={'period_a':10,'period_b':40,'diff':30}
        assert item['daily_avg_a']==10 and item['daily_avg_b']==20
        math_trace=next(t for t in a['render_trace'] if span_text(a, t)==GOOD_MATH)
        assert math_trace['semantic_reviewed'] and not math_trace['professional_proofs']
        assert len(reviewer.authorization_requests)==len(reviewer.audit_requests)==1
        from data_agent.agent.publication.review_contract import PROTOCOL
        assert reviewer.audit_requests[0]['protocol']==PROTOCOL
        assert sum(r['tool_name']=='compare_periods' for r in loop.context.analysis_state.tool_receipts)==1
    _cold_refresh_answer(cfg,sid,saved,a)
