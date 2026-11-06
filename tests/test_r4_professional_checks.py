"""Bounded source/conditional guards, not an oracle for arbitrary language."""
from copy import deepcopy
import json

import pytest

from tests.test_trusted_publication_semantics import engine


BAD_GATE = '触发条件：累积至少 2–3 个完整自然月数据后再评估趋势稳定性。'
BAD_MATH = '若三日观测为共同正数，两期合计应相等。'
GOOD_MATH = '若三日观测为共同正数，两期日历日均相等；这不表示新版数据已检验。'
GOOD_GATE = '若未来同口径合计达到10再继续核对，否则停止；当前没有观测到未来窗口。'
GOOD = '这里仅描述当前来源，保留未知边界。'


def _span(text):return {'start':0,'end':len(text)}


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


def _request(text=GOOD_GATE):
    # Component-only frozen input: these fake IDs do not create a receipt or
    # data authority. The normal HTTP witness below uses real producers.
    return {'schema':'publication_audit_request.v7','parts':[{
        'part_id':'p','kind':'text','purpose':'conditional_action','text':text,
        'requirement_ids':['root'],'claim_refs':['claim']}],
        'requirements':[{'id':'root','source_turn':'msg_original','source_request':'用户规则：达到10再继续。',
                         'claim_ids':['claim']}],
        'claims':[{'id':'claim','value':{'amount':_item()},'unit':None,
            'scope':{'dataset':'sales','time_scope':json.dumps(PERIODS)},
            'target':{'tool':'compare_periods'}}]}


def _check(text=GOOD_GATE,kind='action_threshold'):
    if kind=='window_arithmetic':
        return {'source':_span(text),'kind':kind,'basis':{'kind':'current_product','ref':'claim','path':['amount']},
                'premises':_premises(),'verdict':'supported'}
    return {'source':_span(text),'kind':kind,'threshold':{'value':10,'unit':None},
            'basis':{'kind':'current_product','ref':'claim','path':['amount','exact_aggregates','period_a']},
            'rule_origin':{'kind':'user_rule','ref':'root','source':{'start':0,'end':len('用户规则：达到10再继续。')}},
            'asserted_as':'applicable_rule','verdict':'supported'}


def _review(request,checks,mutate=None):
    from tests.support.audit_return import document,bind
    from tests.support.audit_return import review_parts
    raw=document(request,[{'part_id':'p','disposition':'accept','reason':'Fixed explicit professional witness.',
        'evidence_refs':request['parts'][0]['requirement_ids']+request['parts'][0]['claim_refs'],
        'professional_checks':checks}])
    if mutate:mutate(raw)
    before=deepcopy(request);calls=[]
    result,status=review_parts(request,lambda q:(calls.append(deepcopy(q)),bind(q,raw))[1])
    assert len(calls)==1 and request==before
    return result['p'],status


def test_threshold_current_value_binds_exact_path_unit_and_scope():
    result,_=_review(_request(),[_check()])
    assert result['disposition']=='accept' and result['professional_status']=='bound_checks'
    proof,=result['professional_proofs']
    assert proof['status']=='checked_value' and proof['binding']['value']==10
    assert proof['binding']['unit'] is None and proof['binding']['scope']['dataset']=='sales'


def test_original_user_rule_binding_is_not_a_producer_truth_certificate():
    q=_request();check=_check();original=q['requirements'][0]['source_request'];start=original.index('10')
    check['basis']={'kind':'user_rule','ref':'root','source':{'start':start,'end':start+2}}
    result,_=_review(q,[check]);proof,=result['professional_proofs']
    assert result['disposition']=='accept' and proof['status']=='source_bound_semantic'
    assert proof['binding']['source_turn']=='msg_original'
    assert 'single semantic review' in proof['authority']


def test_actual_confirmed_scope_value_is_bound_without_fabricating_a_product(engine):
    from tests.test_necessary_scope import scope_request,answer
    from data_agent.agent.publication.runtime import snapshot_for_turn
    original='计算orders最近7天记录数，先确认7天窗口。'
    loop,_,frame,_,signal=scope_request(engine,content=original,results=[{
        'meaning':'只核最近7天的记录数','scope':{'datasets':['orders'],'quantity':'rows',
            'parameters':{'window_days':7}}}])
    active=loop._suspend_for_confirmation_request(signal,turn_id='professional_scope',frame=frame)
    answer(loop,active,'confirm_scope')
    host=snapshot_for_turn(loop).as_dict()
    requirement=next(r for r in host['requirements'] if r.get('necessary_scope'))
    q=_request('按已确认7天窗口继续核对。');q['requirements']=[requirement];q['claims']=[]
    q['parts'][0].update(requirement_ids=[requirement['id']],claim_refs=[])
    check=_check(q['parts'][0]['text']);check['threshold']={'value':7,'unit':'天'}
    check['basis']={'kind':'user_rule','ref':requirement['id'],
        'path':['results',0,'scope','parameters','window_days']}
    check.pop('rule_origin')  # The actual user_rule basis is itself the current rule origin.
    result,_=_review(q,[check]);proof,=result['professional_proofs']
    assert result['disposition']=='accept' and proof['status']=='source_bound_semantic'
    assert proof['binding']['value']==7 and 'claim_id' not in proof['binding']
    check['threshold']['value']=8
    result,_=_review(q,[check])
    assert result['disposition']!='accept' and result['issue']['code']=='audit_threshold_value'


def test_explicit_example_stays_illustrative_and_ordinary_text_gains_no_math_proof():
    text='示例（不是适用门槛）：以10作为假设条件。';check=_check(text)
    check.update(basis={'kind':'explicit_example','label':{'start':0,'end':11}},asserted_as='illustration')
    result,_=_review(_request(text),[check])
    assert result['disposition']=='accept' and result['professional_proofs'][0]['status']=='illustrative'
    blank_text='示例： 10仅是假设条件。';check=_check(blank_text)
    start=blank_text.index(' ')
    check.update(basis={'kind':'explicit_example','label':{'start':start,'end':start+1}},asserted_as='illustration')
    result,_=_review(_request(blank_text),[check])
    assert result['disposition']!='accept' and result['issue']['code']=='audit_professional_source'
    q=_request(GOOD);result,_=_review(q,[{'source':_span(GOOD),'kind':'other_content','verdict':'semantic_only'}])
    assert result['disposition']=='accept' and result['professional_status']=='semantic_only'
    assert not any(p['status']=='arithmetic_supported' for p in result['professional_proofs'])


@pytest.mark.parametrize('fault,code', [
    ('unsupported','audit_threshold_basis'),('unit','audit_threshold_value'),
    ('value','audit_threshold_value'),('path','audit_professional_path'),
    ('foreign','audit_professional_contract'),('source','audit_professional_source'),
    ('example_rule','audit_threshold_basis'),('empty','audit_professional_contract'),
    ('gap','audit_professional_coverage'),('overlap','audit_professional_coverage'),
    ('malformed','audit_professional_contract'),
])
def test_near_miss_thresholds_and_omitted_checks_cannot_be_accepted(fault,code):
    q=_request();check=_check();checks=[check]
    if fault=='unsupported':check['basis']={'kind':'unsupported'}
    elif fault=='unit':check['threshold']['unit']='元'
    elif fault=='value':check['threshold']['value']=11
    elif fault=='path':check['basis']['path']=['missing']
    elif fault=='foreign':check['basis']['ref']='foreign'
    elif fault=='source':check['basis']={'kind':'user_rule','ref':'root','source':{'start':0,'end':9999}}
    elif fault=='example_rule':check['basis']={'kind':'explicit_example','label':_span(q['parts'][0]['text'])}
    elif fault=='empty':checks=[]
    elif fault=='gap':check['source']['start']=1
    elif fault=='malformed':checks=['not an object']
    else:checks.append(deepcopy(check))
    result,_=_review(q,checks)
    assert result['disposition']!='accept' and result['issue']['code']==code


def test_current_text_cannot_use_old_missing_professional_field_or_change_host_schema():
    q=_request();check=_check()
    result,_=_review(q,[check],lambda raw:raw['decisions']['part_0'].pop('professional_checks'))
    assert result['disposition']!='accept' and result['issue']['code']=='invalid_fields'
    result,_=_review(q,[check],lambda raw:raw.update(schema='publication_audit_request.v5'))
    assert result['disposition']!='accept' and result['issue']['code']=='invalid_fields'


def test_historical_audit_tuple_cannot_bind_a_current_v6_request():
    from data_agent.agent.publication.audit import AuditSubmission
    from tests.support.audit_return import review_parts
    from data_agent.agent.publication.contracts import digest,encode
    from tests.support.audit_return import document
    current=_request();old=deepcopy(current);old['schema']='publication_audit_request.v5'
    raw=document(old,[{'part_id':'p','disposition':'accept','reason':'Historical stateless tuple only.',
                      'evidence_refs':['root','claim']}])
    before=deepcopy(raw)
    # An explicit read-only historical envelope is not current admission.
    submission=AuditSubmission(digest(encode(old)),encode(raw))
    result,_=review_parts(current,lambda _:submission)
    assert result['p']['disposition']!='accept' and result['p']['issue']['code']=='audit_identity'
    assert raw==before and 'professional_checks' not in raw['decisions']['part_0']


def test_r4_false_constant_total_is_rejected_with_exact_conditional_coefficients():
    q=_request(BAD_MATH);result,_=_review(q,[_check(BAD_MATH,'window_arithmetic')])
    assert result['disposition']!='accept' and result['issue']['code']=='audit_window_arithmetic'
    proof,=result['professional_proofs'];math=proof['conditional_arithmetic']
    assert math['status']=='invalid' and math['left_coefficient']==[1,1] and math['right_coefficient']==[2,1]
    assert math['actual_constant_verified'] is False


@pytest.mark.parametrize('case',['M01','M04'])
def test_complete_r4_original_content_nodes_keep_history_and_reject_unsupported_premise(case):
    from pathlib import Path
    import hashlib
    path=Path('tests/fixtures/r4-professional-20261103/original-parts.json')
    raw=path.read_bytes()
    assert hashlib.sha256(raw).hexdigest()=='ad8a5c8617e2b226dd1dcd07875e48f0dd12c82d09f5170a7af50bee626f6c49'
    original=next(r for r in json.loads(raw) if r['case']==case)
    text=original['complete_content_node']['text'];span=original['failure_span']
    assert text[span['start']:span['end']]==original['failure_text']
    check=_check(text,'action_threshold' if case=='M01' else 'window_arithmetic')
    check['source']=deepcopy(span)
    if case=='M01':
        check.update(threshold={'value':2,'unit':'自然月'},basis={'kind':'unsupported'})
    else:check['premises']['constant_domain']='unspecified'
    checks=[]
    if span['start']:
        checks.append({'source':{'start':0,'end':span['start']},'kind':'other_content','verdict':'semantic_only'})
    checks.append(check)
    if span['end']<len(text):
        checks.append({'source':{'start':span['end'],'end':len(text)},'kind':'other_content','verdict':'semantic_only'})
    q=_request(text);result,_=_review(q,checks)
    assert q['parts'][0]['text']==text and len(text)==(549 if case=='M01' else 1261)
    assert result['disposition']!='accept'
    assert result['issue']['code']==('audit_threshold_basis' if case=='M01' else 'audit_window_arithmetic')
    if case=='M04':
        proof=next(p for p in result['professional_proofs'] if p['kind']=='window_arithmetic')
        assert proof['conditional_arithmetic']['status']=='unassessed'
        assert proof['conditional_arithmetic']['actual_constant_verified'] is False


def _current_check(request, part, *, claim_id, kind='action_threshold', rule=None):
    """Current author selects the original exact table path; v7 stays above."""
    from tests.support.review_contract_author import selected_reference
    from data_agent.agent.publication.audit import reference_slots
    if kind=='window_arithmetic':
        return {'kind':kind,'basis':{'kind':'window_record',
            'ref':selected_reference(request,part,claim_id,['amount'],kind='window_record')},'premises':_premises()}
    check={'kind':kind,'quantity':{'token':'n0'},'basis':{'kind':'current_product',
        'quantity_ref':selected_reference(request,part,claim_id,['amount','exact_aggregates','period_a'])},
        'asserted_as':'applicable_rule'}
    if rule is not None:
        key=next(k for k,v in reference_slots(request).items() if v==rule['id'])
        start=rule['source_request'].index('我的规则：') if '我的规则：' in rule['source_request'] else 0
        check['rule_origin']={'kind':'user_rule','requirement_ref':key,
            'source':{'start':start,'end':len(rule['source_request'])}}
    return check


@pytest.mark.parametrize('rhs', ['0.05', '0.06'])
def test_same_project_scalar_in_rule_and_comparison_is_not_an_interval(rhs):
    from data_agent.agent.publication.contracts import ContractError, digest, encode
    from data_agent.agent.publication.review_professional import normalize_checks, require_checks

    text = f'本项目约定 α = 0.05，按 p ≤ {rhs} 判断。'
    layer = {'scope':'global','source':'rules.md','text':'- 显著性阈值: 0.05'}
    layer['sha256'] = digest(layer['text'])
    request = _request(text)
    request['rule_context'] = {'layers':[layer], 'sha256':digest(encode([layer])),
                               'prompt':'<project_rules>\n'+layer['text']+'\n</project_rules>'}
    part = request['parts'][0]
    basis = {'kind':'project_rule','ref':'project_alpha'}
    checks = normalize_checks(request, part, [{'kind':'action_threshold','quantity':{'tokens':['n0','n1']},
                'asserted_as':'applicable_rule','basis':basis}])
    if rhs != '0.05':
        with pytest.raises(ContractError) as error:
            require_checks(request, part, checks, 'accept')
        assert error.value.code == 'audit_threshold_value'
        return
    proof, = require_checks(request, part, checks, 'accept')
    assert proof['threshold'] == {'value':0.05,'unit':'alpha'}
    assert proof['status'] == 'source_bound_semantic'


def test_current_sdk_schema_requires_professional_fields_without_an_extra_review():
    from types import SimpleNamespace as NS
    from jsonschema import Draft7Validator
    from data_agent.agent.publication.historical_audit import json_review_schema, review_view, AUDIT_INSTRUCTIONS
    from tests.support.audit_return import admit_review, review_parts
    from data_agent.agent.publication.audit import review_frame, AUDIT_REQUEST_SCHEMA
    from data_agent.llm.client import LLMClient, bind_request_frame, bind_request_purpose
    from data_agent.llm.request_policy import ONE_SHOT
    from tests.support.audit_return import document
    q=_request();q['schema']=AUDIT_REQUEST_SCHEMA;schema=json_review_schema(q);Draft7Validator.check_schema(schema)
    raw=document(q,[{'part_id':'p','disposition':'accept','reason':'Original same-call check.',
        'evidence_refs':['root','claim'],'professional_checks':[_current_check(q,q['parts'][0],claim_id='claim',rule=q['requirements'][0])]}])
    Draft7Validator(schema).validate(raw)
    bad=deepcopy(raw);bad['decisions']['part_0']['units'][0].pop('professional_checks')
    assert list(Draft7Validator(schema).iter_errors(bad))
    assert review_view(q)['parts'][0]['professional_full_span']==_span(GOOD_GATE)
    calls=[]
    def transport(**kwargs):
        calls.append(kwargs)
        assert kwargs['response_format']=={'type':'json_object'} and 'tools' not in kwargs
        assert json.loads(kwargs['messages'][-1]['content'])['response_contract']==schema
        return NS(choices=[NS(message=NS(content=json.dumps(raw,ensure_ascii=False),tool_calls=[]),finish_reason='stop')])
    client=LLMClient(model_id='private/professional_offline',max_tokens=65536,
                     transport=transport,request_policy=ONE_SHOT)
    frame=review_frame(q)
    with bind_request_purpose('publication_review'), bind_request_frame(frame):
        reply=client.chat_once([{'role':'user','content':json.dumps(review_view(q),ensure_ascii=False)}],
                          system=AUDIT_INSTRUCTIONS,response_format={'type':'json_object'})
    submission=admit_review(q,reply,expected_frame=frame)
    decisions,_=review_parts(q,lambda _:submission)
    assert decisions['p']['disposition']=='accept' and len(calls)==1


@pytest.mark.parametrize('required_missing',[False,True])
def test_normal_http_rejects_false_premises_keeps_independent_facts_and_full_cold_export(engine,required_missing):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_shared_contract_normal_chains import _app,_events,_cold_refresh_export
    from tests.test_web_upload_binding import _upload
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    _,cfg=engine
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
                selected = {view['product_slots'][slot]['ref'] for slot in call.arguments['products']}
                ref, = [key for key, row in view['answer_references'].items()
                        if row.get('claim_id') in selected and row.get('kind') == 'quantity'
                        and row.get('path') == ['amount', 'exact_aggregates', 'period_a']]
                assert view['answer_references'][ref]['value'] == 10
                call.arguments['content'][-1] = {'purpose':'conditional_action', 'runs':[
                    {'text':'若未来同口径合计达到'}, {'ref':ref, 'display':{'style':'raw','decimals':0}},
                    {'text':'再继续核对，否则停止；当前没有观测到未来窗口。'}]}
            return result

    main=Main('', 'basis_sales','compare_periods',args,[],terminal_content=content,
        product_filters=[{'kind':'claim','tool':'compare_periods','product_kind':'table',
                          'parameters':{'comparison_output':'comparison'}}])
    judgments = {}
    class Reviewer(_NativeProductModel):
        def review_live(self, view):
            from data_agent.agent.publication.contracts import encode
            from data_agent.llm.client import Response
            self.audit_requests.append(deepcopy(view))
            facts = {claim['id']: claim for claim in view['claims']}
            decisions = {}
            for slot, part in view['parts'].items():
                if part['kind'] != 'text':
                    continue
                prose = part['text']
                duties = [view['duties'][key] for key in part.get('duties', [])]
                if prose in {BAD_MATH, GOOD_MATH}:
                    from data_agent.tools.eda import check_constant_window_relation
                    source, = [facts[ref] for ref in part['sources'] if
                               isinstance(facts[ref]['value'],dict) and 'amount' in facts[ref]['value']]
                    item, periods = source['value']['amount'], json.loads(source['range'])
                    assert item['exact_aggregates'] == {'period_a':10,'period_b':40,'diff':30}
                    aggregation = 'sum' if prose == BAD_MATH else 'calendar_mean'
                    proof = check_constant_window_relation(item, periods, _premises(left=aggregation,right=aggregation))
                    assert proof['actual_constant_verified'] is False
                    assert proof['windows'] == {'period_a':{'effective_rows':1,'calendar_days':1},
                                                'period_b':{'effective_rows':2,'calendar_days':2}}
                    assert proof['status'] == ('invalid' if prose == BAD_MATH else 'supported')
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
            return Response(text=encode({'command':'submit_review','decisions':decisions}))

    reviewer=Reviewer('', 'basis_sales','compare_periods',args,[])
    app,manager=_app(main,reviewer);sid='professional_'+str(required_missing)
    with app.test_client() as http:
        main.ticket=_upload(http,'basis_sales.csv',b'date,amount\n2026-09-01,10\n2026-09-02,20\n2026-09-03,20\n')
        original='报告本附件9月1日与2至3日amount合计及日均，保留描述性边界。'
        if required_missing:original+='给出有依据的行动门槛。'
        else:original+='我的规则：未来同口径合计达到第一期合计时再继续核对，否则停止。'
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
        math_trace=next(t for t in a['render_trace'] if t.get('rendered_text')==GOOD_MATH)
        assert math_trace['semantic_reviewed'] and not math_trace['professional_proofs']
        assert len(reviewer.authorization_requests)==len(reviewer.audit_requests)==1
        from data_agent.agent.publication.live_review import PROTOCOL
        assert reviewer.audit_requests[0]['protocol']==PROTOCOL
        assert sum(r['tool_name']=='compare_periods' for r in loop.context.analysis_state.tool_receipts)==1
    _cold_refresh_export(cfg,sid,saved,a)
